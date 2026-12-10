"""Shared desktop circuit session used by the GUI and future AI tools."""
from __future__ import annotations

import difflib
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable

import opendssdirect as dss

from core.layout import resolve_coordinates
from core.loader import (
    drain_engine_error,
    extract_solution_data,
    load_circuit,
    refresh_from_engine,
)
from core.profiles import get_profile_spec, list_profile_names
from core.models import (
    BusInfo,
    CircuitData,
    V_VIOLATION_HIGH,
    V_VIOLATION_LOW,
)
from core.property_docs import describe_property
from core.registry import get_table_columns
from core import engine_lock
from core.qsts_store import QstsResultStore
from core.builder.emit import emit_script
from core.builder.model import CircuitProject
from core.builder.validate import SEVERITY_ERROR, validate
from core.export import write_circuit_export

#: Smallest reactive scale (kvar) reported by get_reactive_scale_kvar(). Keeps a
#: very light circuit from collapsing the shunt-reactor candidate ladder to sizes
#: that are electrically meaningless (see core/skills/overvoltage_mitigation.py).
REACTIVE_SCALE_FLOOR_KVAR = 100.0

#: Classes where `CktElement.NormalAmps()` is the element's OWN current rating, so
#: max|I| / normal amps is a real loading percentage.
#:
#: Transformers are deliberately absent. `NormalAmps` there returns the FIRST
#: winding's rating while `Currents` spans both sides of a ratio, which is how
#: Transformer.sub came out at 2264% on the 13-bus. Per-winding loading needs each
#: winding's kVA from `dss.Transformers.Wdg(w)`, and this opendssdirect build's
#: `WdgCurrents()` returns the SAME current for every winding (measured: 625.03 A on
#: both the 115 kV and the 4.16 kV side of `sub`), so it cannot be used to size them.
#: ROADMAP step 11 raises this; until then a transformer reports None rather than a
#: number nobody can defend.
AMP_RATED_CLASSES = frozenset({
    "line", "reactor", "fuse", "recloser", "switch", "breaker",
})

#: Classes that dissipate real power because they have series resistance.
#:
#: `dss.CktElement.Losses()` cannot be trusted as "losses" for everything: on the
#: IEEE 13-bus it returns the power flowing through a Load or a Vsource (Load.671
#: reports 1_155_000 W, which is its 1155 kW demand) and only reports genuine
#: heating for series elements. Reading it blindly would report every load as a
#: 1155 kW loss, so it is only read for the classes where it means what it says.
SERIES_LOSS_CLASSES = frozenset({
    "line", "transformer", "reactor", "fuse", "recloser", "switch",
    "breaker", "indctor", "generic5",
})

#: How far the power balance may miss by, in kW, and still be called balanced.
#: Pre-registered in docs/ROADMAP.md step 2. The 13-bus closes to 0.003 kW on
#: terminal powers and misses by 11.34 kW on nameplate, so this tolerance tells the
#: two apart by a factor of 3800.
BALANCE_TOLERANCE_KW = 0.5

#: Fault resistance per phase (ohms) used by fault_study(): near-bolted, so the result matches textbook bolted-fault numbers.
FAULT_RESISTANCE_OHM = 0.0001


def _complex_pairs(values: Any) -> list[complex]:
    """Turn a flat [re, im, re, im, ...] engine array into complex numbers.

    A trailing odd element is dropped rather than raising: the engine returns one
    value per conductor per quantity, and a caller that miscounts conductors is a
    bug in the caller, not a reason to lose the whole results table.
    """
    if not values:
        return []
    usable = len(values) - (len(values) % 2)
    return [complex(float(values[i]), float(values[i + 1])) for i in range(0, usable, 2)]



def _safe(getter: Callable[[], Any], default: Any) -> Any:
    """Call an engine getter, returning default when it raises."""
    try:
        return getter()
    except Exception:
        return default


def _closest_matches(name: str, candidates: list[str], n: int = 3) -> list[str]:
    if not candidates:
        return []
    return difflib.get_close_matches(name, candidates, n=n, cutoff=0.6)



def classify_bus_voltage(bus: BusInfo | float) -> tuple[str, float] | None:
    """Return (violation_type, offending_pu) or None if within canonical limits."""
    if isinstance(bus, (int, float)):
        v = float(bus)
        if v < V_VIOLATION_LOW:
            return ("undervoltage", v)
        if v > V_VIOLATION_HIGH:
            return ("overvoltage", v)
        return None

    if bus.voltage_pu_min < V_VIOLATION_LOW:
        return ("undervoltage", bus.voltage_pu_min)
    if bus.voltage_pu_max > V_VIOLATION_HIGH:
        return ("overvoltage", bus.voltage_pu_max)
    return None


def get_voltage_violations(buses: list[BusInfo]) -> list[dict[str, Any]]:
    """Return all voltage violations for the given buses using canonical thresholds."""
    violations = []
    for bus in buses:
        res = classify_bus_voltage(bus)
        if res is not None:
            v_type, offending_pu = res
            violations.append({
                "bus": bus.name,
                "worst_pu": offending_pu,
                "violation_type": v_type,
            })
    return violations


def bus_display_voltage(bus: BusInfo) -> float:
    """Return the representative scalar voltage for a bus, never contradicting violations."""
    return bus.voltage_pu_display


@dataclass(frozen=True)
class CompileResult:
    """What happened when a script or a drawn project was compiled into the engine.

    ``ok`` is True only when the engine now holds the whole circuit AND the session snapshot was
    refreshed from it. On failure ``data`` is None and ``errors`` holds at least one clean
    one-line message. The exact session and engine state after a failure is pre-registered in
    docs/CHECKLIST.md (step 3) and must not drift.
    """

    ok: bool
    errors: list[str]
    warnings: list[str]
    data: CircuitData | None
    source: str


def _render_issue(issue) -> str:
    """Render an Issue the way tools/validate_demo.py renders it, for CompileResult text."""
    return f"[{issue.severity}] {issue.code}: {issue.message} (subject: {issue.subject})"

class CircuitSession:
    """Own the active DSS path, extracted data, coordinates, and solver access.

    The OpenDSS backend is process-global, so callers must perform solver work
    through this object. The lock serializes GUI-worker and AI-worker access.
    """

    def __init__(self) -> None:
        # The shared process-wide engine lock, not a private one. OpenDSS is a
        # process-wide singleton, and core/designer/engine.py reaches the same C
        # library; two private locks would not exclude each other, so an AI tool
        # call and a File > Open could both be inside it at once. See
        # core/engine_lock.py. This file deliberately imports nothing from
        # core.designer - the neutral lock is what keeps that true.
        self._lock = engine_lock.ENGINE_LOCK
        self.dss_path: str | None = None
        self._base_dss_path: str | None = None
        self.circuit_data: CircuitData | None = None
        self.resolved_coordinates: dict[str, tuple[float, float]] = {}
        self.warnings: list[str] = []
        self.errors: list[str] = []
        self.qsts_store = QstsResultStore()

    @property
    def is_loaded(self) -> bool:
        return self.circuit_data is not None

    @property
    def is_solved(self) -> bool:
        return bool(self.circuit_data and self.circuit_data.solution.get("converged"))

    def load_path(self, path: str | Path, solve: bool = False) -> CircuitData:
        """Load any DSS path through the existing generic core loader."""
        with self._lock:
            resolved = Path(path).resolve()
            data = load_circuit(resolved, solve=solve)
            coords = resolve_coordinates(data, resolved.parent, dss_path=resolved)
            is_new_base = self._base_dss_path != str(resolved)
            self.dss_path = str(resolved)
            self._base_dss_path = str(resolved)
            self.circuit_data = data
            self.resolved_coordinates = coords
            self.warnings = list(data.load_warnings)
            self.errors = list(data.property_errors)
            return data

    def solve(self) -> dict[str, Any]:
        """Solve the active OpenDSS state and return a compact result summary."""
        with self._lock:
            if not self.is_loaded or self.circuit_data is None:
                raise RuntimeError("No circuit is loaded")
            dss.Solution.Solve()
            extract_solution_data(self.circuit_data)
            converged = bool(self.circuit_data.solution.get("converged", False))
            iterations = int(dss.Solution.Iterations())
            return {
                "converged": converged,
                "iterations": iterations,
                "total_load_kw": self.circuit_data.solution.get("total_load_kw", 0.0),
                "losses_kw": self.circuit_data.solution.get("losses_kw", 0.0),
                "losses_kvar": self.circuit_data.solution.get("losses_kvar", 0.0),
            }

    def get_data(self) -> CircuitData:
        with self._lock:
            if self.circuit_data is None:
                raise RuntimeError("No circuit is loaded")
            return self.circuit_data

    def refresh_snapshot(self) -> CircuitData:
        """Re-extract the snapshot from the LIVE engine after an in-memory mutation.

        The AI dock calls this after a run_skill (overvoltage_mitigation) or
        mitigate_overvoltage changes taps, reactors or capacitors: element properties and the element list are
        otherwise only read at load time, so the GUI would keep showing
        load-time values. Engine memory only - the .dss file on disk is never
        touched, so a reload/reopen still shows the original circuit.
        """
        with self._lock:
            if self.circuit_data is None:
                raise RuntimeError("No circuit is loaded")
            return refresh_from_engine(self.circuit_data)

    def get_summary(self) -> dict[str, Any]:
        with self._lock:
            data = self.get_data()
            return {
                "source_path": self.dss_path,
                "converged": data.solution.get("converged", False),
                "bus_count": len(data.buses),
                "element_count": len(data.elements),
                "total_load_kw": data.solution.get("total_load_kw", 0.0),
                "losses_kw": data.solution.get("losses_kw", 0.0),
                "losses_kvar": data.solution.get("losses_kvar", 0.0),
                "classes": {name: len(data.elements_of(name))
                            for name in sorted(set(e.class_name for e in data.elements))},
            }

    def get_bus_voltage(self, bus: str) -> dict[str, Any]:
        with self._lock:
            data = self.get_data()
            match = data.bus_by_name(bus)
            if match is None:
                return {"ok": False, "hint": f"Unknown bus '{bus}'"}
            return {
                "ok": True,
                "data": {
                    "bus": match.name,
                    "kv_base": match.kv_base,
                    "voltages_pu": match.voltage_pu_per_phase,
                    "average_pu": match.voltage_pu_avg,
                    "worst_pu": bus_display_voltage(match),
                },
                "units": {"kv_base": "kilovolts", "voltages_pu": "per unit"},
                "hint": None,
            }

    def get_all_voltages(self) -> dict[str, Any]:
        with self._lock:
            data = self.get_data()
            if not data.buses:
                return {
                    "ok": True,
                    "data": {
                        "voltages": {},
                        "violations": [],
                        "violation_count": 0,
                    },
                    "units": {},
                    "hint": None,
                }
            voltages = {bus.name: bus_display_voltage(bus) for bus in data.buses}
            lowest_bus_obj = min(data.buses, key=lambda b: b.voltage_pu_min)
            highest_bus_obj = max(data.buses, key=lambda b: b.voltage_pu_max)
            violations = get_voltage_violations(data.buses)
            return {
                "ok": True,
                "data": {
                    "voltages": voltages,
                    "lowest_bus": lowest_bus_obj.name,
                    "lowest_pu": lowest_bus_obj.voltage_pu_min,
                    "highest_bus": highest_bus_obj.name,
                    "highest_pu": highest_bus_obj.voltage_pu_max,
                    "violations": violations,
                    "violation_count": len(violations),
                },
                "units": {
                    "voltages": "per unit",
                    "lowest_pu": "per unit",
                    "highest_pu": "per unit",
                },
                "hint": None,
            }

    def get_compact_voltages(self, max_buses: int = 50) -> dict[str, Any]:
        """Return a compact voltage summary and per-bus voltages for LLM consumption."""
        with self._lock:
            data = self.get_data()
            if not data.buses:
                return {
                    "summary": {
                        "converged": bool(data.solution.get("converged", False)),
                        "total_buses": 0,
                        "min_pu": 0.0,
                        "min_bus": "",
                        "max_pu": 0.0,
                        "max_bus": "",
                        "violation_count": 0,
                    },
                    "violations": [],
                    "buses": {},
                    "truncated": False,
                }

            violations = get_voltage_violations(data.buses)
            min_bus_obj = min(data.buses, key=lambda b: b.voltage_pu_min)
            max_bus_obj = max(data.buses, key=lambda b: b.voltage_pu_max)

            violating_bus_names = {v["bus"] for v in violations}
            violating_buses = [b for b in data.buses if b.name in violating_bus_names]
            normal_buses = [b for b in data.buses if b.name not in violating_bus_names]
            ordered_buses = violating_buses + normal_buses

            cap = max(0, max_buses)
            truncated = len(ordered_buses) > cap
            selected_buses = ordered_buses[:cap]
            bus_dict = {b.name: round(bus_display_voltage(b), 4) for b in selected_buses}

            compact_violations = [
                {
                    "bus": v["bus"],
                    "worst_pu": round(v["worst_pu"], 4),
                    "violation_type": v["violation_type"],
                }
                for v in violations
            ]

            return {
                "summary": {
                    "converged": bool(data.solution.get("converged", False)),
                    "total_buses": len(data.buses),
                    "min_pu": round(min_bus_obj.voltage_pu_min, 4),
                    "min_bus": min_bus_obj.name,
                    "max_pu": round(max_bus_obj.voltage_pu_max, 4),
                    "max_bus": max_bus_obj.name,
                    "violation_count": len(violations),
                },
                "violations": compact_violations,
                "buses": bus_dict,
                "truncated": truncated,
            }

    def load_and_solve(
        self,
        path: str | Path | None,
        max_buses: int = 50,
    ) -> tuple[bool, dict[str, Any]]:
        """Ensure circuit is loaded, solve power flow, and extract compact voltages.

        If path is None, use the already-loaded in-memory circuit; this is the
        editor's normal compile path, which deliberately has no source file.
        If a path is supplied and already loaded, reloading from disk is skipped
        to preserve any session modifications. Power flow solution and voltage
        extraction always run.

        Returns (reloaded, result_dict).
        """
        with self._lock:
            resolved = Path(path).resolve() if path is not None else None
            if resolved is None:
                if not self.is_loaded:
                    raise RuntimeError("No circuit is loaded")
                reloaded = False
            else:
                already_loaded = False
                if self.is_loaded and self.dss_path:
                    current_resolved = Path(self.dss_path).resolve()
                    try:
                        already_loaded = resolved.samefile(current_resolved)
                    except (FileNotFoundError, OSError):
                        already_loaded = str(resolved).lower() == str(current_resolved).lower()

                if already_loaded:
                    reloaded = False
                else:
                    self.load_path(resolved, solve=False)
                    reloaded = True

            data = self.get_data()
            solve_res = self.solve()
            converged = bool(solve_res.get("converged", False))
            iterations = int(solve_res.get("iterations", 0))
            total_load_kw = float(solve_res.get("total_load_kw", 0.0))
            losses_kw = float(solve_res.get("losses_kw", 0.0))
            losses_kvar = float(solve_res.get("losses_kvar", data.solution.get("losses_kvar", 0.0)))

            result: dict[str, Any] = {
                "stage_reached": "voltages" if converged else "solve",
                "reloaded": reloaded,
                "circuit_name": Path(
                    self.dss_path or str(resolved or "current drawing")
                ).name,
                "bus_count": len(data.buses) if data and data.buses else 0,
                "element_count": len(data.elements) if data and data.elements else 0,
                "converged": converged,
                "iterations": iterations,
                "total_load_kw": total_load_kw,
                "losses_kw": losses_kw,
                "losses_kvar": losses_kvar,
            }

            if not converged:
                return reloaded, result

            try:
                voltages_res = self.get_compact_voltages(max_buses=max_buses)
            except Exception as e:
                result["stage_reached"] = "voltages"
                result["error"] = f"Failed to read bus voltages: {e}"
                return reloaded, result

            summary = voltages_res.get("summary", {})
            result.update({
                "min_pu": summary.get("min_pu", 0.0),
                "min_bus": summary.get("min_bus", ""),
                "max_pu": summary.get("max_pu", 0.0),
                "max_bus": summary.get("max_bus", ""),
                "violation_count": summary.get("violation_count", 0),
                "violations": voltages_res.get("violations", []),
                "buses": voltages_res.get("buses", {}),
                "truncated": voltages_res.get("truncated", False),
            })
            return reloaded, result


    def export_loaded_data(self, path: str | Path) -> None:
        with self._lock:
            write_circuit_export(self.get_data(), path, self.dss_path or "",
                                 self.resolved_coordinates)

    def inspect_element(self, full_name: str) -> dict[str, Any]:
        with self._lock:
            data = self.get_data()
            element = next((item for item in data.elements
                            if item.full_name.lower() == full_name.lower()), None)
            if element is None:
                return {"ok": False, "data": None, "units": {},
                        "hint": f"Unknown element '{full_name}'"}
            return {"ok": True, "data": {"class_name": element.class_name,
                    "name": element.name, "full_name": element.full_name,
                    "buses": element.buses, "phases": element.phases,
                    "properties": element.properties}, "units": {}, "hint": None}

    def list_elements(self, class_name: str | None = None) -> dict[str, Any]:
        with self._lock:
            data = self.get_data()
            items = [element for element in data.elements
                     if class_name is None or element.class_name.lower() == class_name.lower()]
            return {"ok": True, "data": [{"full_name": item.full_name,
                    "class_name": item.class_name, "buses": item.buses,
                    "phases": item.phases} for item in items], "units": {}, "hint": None}

    def get_violations(self) -> dict[str, Any]:
        with self._lock:
            data = self.get_data()
            violations = get_voltage_violations(data.buses)
            return {
                "ok": True,
                "data": {"violations": violations, "count": len(violations)},
                "units": {"worst_pu": "per unit"},
                "hint": None,
            }

    # ------------------------------------------------------------------
    # Regulator and shunt-element state primitives
    # ------------------------------------------------------------------
    # Thin engine wrappers used by core/skills: read engine state, write engine
    # state. No engineering policy lives here (no limits, no strategy choices).

    def get_control_mode(self) -> int:
        """Return the raw OpenDSS solution control mode (0 = static, -1 = off)."""
        with self._lock:
            return int(dss.Solution.ControlMode())

    def set_control_mode(self, mode: int) -> None:
        """Restore a control mode previously captured with get_control_mode()."""
        with self._lock:
            dss.Solution.ControlMode(int(mode))

    def freeze_regulator_control(self) -> None:
        """Freeze every regulator tap until the control mode changes again.

        Uses the text command rather than Solution.ControlMode(-1) because only
        the text form is verified to hold taps across repeated solves.
        """
        with self._lock:
            dss.Text.Command("Set controlmode=off")

    def list_regulators(self) -> list[dict[str, Any]]:
        """Return live RegControl state, one dict per regulator.

        tap_min/tap_max are integer tap numbers derived from the controlled
        transformer (NumTaps, MinTap and MaxTap are ratios: 32 taps spanning
        0.9-1.1 is +-16 taps, matching IEEE 13-bus), so callers never need to
        know that convention.
        """
        with self._lock:
            regulators: list[dict[str, Any]] = []
            for name in dss.RegControls.AllNames():
                dss.RegControls.Name(name)
                transformer = str(dss.RegControls.Transformer())
                tap = int(dss.RegControls.TapNumber())
                dss.Transformers.Name(transformer)
                num_taps = int(_safe(dss.Transformers.NumTaps, 0) or 0)
                min_ratio = float(_safe(dss.Transformers.MinTap, 1.0) or 1.0)
                max_ratio = float(_safe(dss.Transformers.MaxTap, 1.0) or 1.0)
                step = (max_ratio - min_ratio) / num_taps if num_taps else 0.0
                tap_min = tap_max = 0
                if step:
                    tap_min = int(round((min_ratio - 1.0) / step))
                    tap_max = int(round((max_ratio - 1.0) / step))
                dss.Text.Command(f"? RegControl.{name}.enabled")
                enabled_flag = str(_safe(dss.Text.Result, "") or "").strip().lower()
                regulators.append({
                    "name": name,
                    "transformer": transformer,
                    "winding": int(_safe(dss.RegControls.Winding, 0) or 0),
                    "tap": tap,
                    "tap_min": tap_min,
                    "tap_max": tap_max,
                    "enabled": enabled_flag != "no",
                })
            return regulators

    def set_regulator_taps(self, taps: dict[str, int]) -> None:
        """Write absolute tap numbers, keyed by regulator name."""
        with self._lock:
            for name, tap in taps.items():
                dss.RegControls.Name(name)
                dss.RegControls.TapNumber(int(tap))

    def set_regulator_enabled(self, names: Iterable[str], enabled: bool) -> None:
        """Enable or disable regulators by name, without touching their taps."""
        with self._lock:
            flag = "yes" if enabled else "no"
            for name in names:
                dss.Text.Command(f"Edit RegControl.{name} enabled={flag}")

    def set_regulator_tap(self, regulator: str, tap: int) -> None:
        """Set an absolute tap number on one regulator, validating the range."""
        with self._lock:
            regs = self.list_regulators()
            match = next((r for r in regs if r["name"] == regulator), None)
            if match is None:
                raise ValueError(f"Unknown regulator '{regulator}'")
            if tap < match["tap_min"] or tap > match["tap_max"]:
                raise ValueError(
                    f"Tap {tap} out of range for {regulator}: "
                    f"allowed {match['tap_min']}..{match['tap_max']}"
                )
            self.set_regulator_taps({regulator: tap})

    def set_load_multiplier(self, multiplier: float) -> None:
        """Set the global load multiplier (LoadMult) for the circuit."""
        with self._lock:
            dss.Text.Command(f"Set LoadMult={float(multiplier)}")

    def list_capacitors(self) -> list[dict[str, Any]]:
        """Return live capacitor state read from the engine, not cached properties."""
        with self._lock:
            capacitors: list[dict[str, Any]] = []
            for name in dss.Capacitors.AllNames():
                dss.Capacitors.Name(name)
                buses = _safe(dss.CktElement.BusNames, [])
                capacitors.append({
                    "name": name,
                    "bus": buses[0] if buses else "",
                    "kvar": float(dss.Capacitors.kvar()),
                    "kv": float(dss.Capacitors.kV()),
                    "steps": int(_safe(dss.Capacitors.NumSteps, 1) or 1),
                    "states": [int(state) for state in (_safe(dss.Capacitors.States, []) or [])],
                    "enabled": bool(_safe(dss.CktElement.Enabled, False)),
                })
            return capacitors

    def set_capacitor_state(self, name: str, kvar: float | None = None,
                            enabled: bool | None = None) -> None:
        """Edit a capacitor's kvar and/or enabled state by name."""
        with self._lock:
            self._edit_shunt("Capacitor", name, kvar=kvar, enabled=enabled)

    def ensure_reactor(self, name: str, bus: str, kv: float, kvar: float,
                       enabled: bool = False) -> None:
        """Create a 3-phase shunt reactor if it does not exist yet.

        Leaves an existing element untouched, so repeated searches reuse one
        deterministic element name instead of accumulating copies. OpenDSS has no
        'Delete' command (verified: #302 Unknown Command), so a rejected shunt
        reactor is left behind disabled rather than removed.
        """
        with self._lock:
            if name in dss.Reactors.AllNames():
                return
            dss.Text.Command(
                f"New Reactor.{name} bus1={bus} phases=3 kv={float(kv)} "
                f"kvar={float(kvar)} enabled={'yes' if enabled else 'no'}"
            )

    def set_reactor_state(self, name: str, kvar: float | None = None,
                          enabled: bool | None = None) -> None:
        """Edit a shunt reactor's kvar and/or enabled state by name."""
        with self._lock:
            self._edit_shunt("Reactor", name, kvar=kvar, enabled=enabled)

    def set_generator_state(self, name: str, enabled: bool | None = None) -> None:
        """Edit a generator's enabled state by name."""
        with self._lock:
            if enabled is not None:
                dss.Text.Command(f"Edit Generator.{name} enabled={'yes' if enabled else 'no'}")

    def list_reactors(self) -> list[dict[str, Any]]:
        """Return live reactor state read from the engine, not cached properties."""
        with self._lock:
            reactors: list[dict[str, Any]] = []
            for name in dss.Reactors.AllNames():
                dss.Reactors.Name(name)
                buses = _safe(dss.CktElement.BusNames, [])
                reactors.append({
                    "name": name,
                    "bus": buses[0] if buses else "",
                    "kvar": float(_safe(dss.Reactors.kvar, 0.0) or 0.0),
                    "kv": float(_safe(dss.Reactors.kV, 0.0) or 0.0),
                    "enabled": bool(_safe(dss.CktElement.Enabled, False)),
                })
            return reactors

    def create_capacitor(
        self,
        bus: str,
        kvar: float,
        name: str | None = None,
        phases: int = 3,
        connection: str = "wye",
    ) -> str:
        """Create a new capacitor element in the engine (does not solve)."""
        with self._lock:
            data = self.get_data()
            bus_info = next((b for b in data.buses if b.name == bus), None)
            if bus_info is None:
                raise ValueError(f"Bus '{bus}' not found")
            kv = bus_info.kv_base
            if phases > 1:
                kv = round(kv * math.sqrt(3.0), 4)
            if name is None:
                existing = set(dss.Capacitors.AllNames())
                # Reuse a disabled ai_cap_* capacitor already in the engine so
                # the element list stays bounded across repeated calls (for
                # example per-candidate evaluations inside an optimization
                # skill). OpenDSS cannot delete, so otherwise every call leaves
                # another disabled capacitor behind and checkpoint/revert get
                # progressively slower.
                reused = None
                first_free = None
                for idx in range(1, len(existing) + 2):
                    candidate = f"ai_cap_{idx}"
                    if candidate in existing:
                        dss.Capacitors.Name(candidate)
                        if reused is None and not _safe(
                            dss.CktElement.Enabled, True
                        ):
                            reused = candidate
                    elif first_free is None:
                        first_free = candidate
                name = reused or first_free or f"ai_cap_{len(existing) + 1}"
            is_reused = name in set(dss.Capacitors.AllNames())
            if is_reused:
                dss.Capacitors.Name(name)
                dss.Text.Command(
                    f"Edit Capacitor.{name} bus1={bus} phases={phases} kv={kv} "
                    f"kvar={float(kvar)} conn={connection} enabled=yes"
                )
            else:
                dss.Text.Command(
                    f"New Capacitor.{name} bus1={bus} phases={phases} kv={kv} "
                    f"kvar={float(kvar)} conn={connection}"
                )
            dss.Circuit.SetActiveElement(f"Capacitor.{name}")
            dss.CktElement.Enabled(True)
            return name

    def create_generator(
        self,
        bus: str,
        kw: float,
        pf: float = 1.0,
        name: str | None = None,
        phases: int = 3,
        connection: str = "wye",
        model: int = 1,
    ) -> str:
        """Create a new Generator element in the engine (does not solve).

        An ``ai_``-prefixed name is chosen automatically when none is supplied,
        so repeated calls never accumulate copies. Uses model=1 (constant kW +
        pf, steady-state snapshot) rather than PVSystem: S02 found PVSystem
        kv/connection can only be read back through ``Properties`` (no
        iterator getters), the more fragile path for a what-if delta. kV and
        phases are derived from the bus base voltage. OpenDSS has no ``Delete``,
        so a rejected/removed generator is left behind disabled by the caller
        (the same contract ``ensure_reactor`` uses).
        """
        with self._lock:
            data = self.get_data()
            bus_info = next((b for b in data.buses if b.name == bus), None)
            if bus_info is None:
                raise ValueError(f"Bus '{bus}' not found")
            kv = bus_info.kv_base
            if phases > 1:
                kv = round(kv * math.sqrt(3.0), 4)
            if name is None:
                existing = set(dss.Generators.AllNames())
                idx = 1
                while f"ai_gen_{idx}" in existing:
                    idx += 1
                name = f"ai_gen_{idx}"
            dss.Text.Command(
                f"New Generator.{name} bus1={bus} phases={phases} conn={connection} "
                f"kv={kv} kw={float(kw)} pf={float(pf)} model={int(model)}"
            )
            return name

    def remove_shunt(self, name: str) -> dict[str, Any]:
        """Disable a shunt element by name (OpenDSS cannot delete)."""
        with self._lock:
            idx = _safe(lambda: dss.Circuit.SetActiveElement(name), -1)
            if idx < 0:
                raise ValueError(f"Element '{name}' not found")
            # Parse class from full name (format: "Class.name")
            cls = name.split(".", 1)[0] if "." in name else ""
            dss.CktElement.Enabled(False)
            return {"name": name, "class_name": cls, "action": "disabled"}

    def _edit_shunt(self, class_name: str, name: str, kvar: float | None,
                    enabled: bool | None) -> None:
        """Apply one Edit command to a Capacitor/Reactor element (no-op if empty)."""
        parts = []
        if kvar is not None:
            parts.append(f"kvar={float(kvar)}")
        if enabled is not None:
            parts.append(f"enabled={'yes' if enabled else 'no'}")
        if parts:
            dss.Text.Command(f"Edit {class_name}.{name} " + " ".join(parts))

    def get_reactive_scale_kvar(self) -> float:
        """Return a coarse reactive-power scale for the loaded circuit, in kvar.

        max(total load kvar, total capacitor kvar, REACTIVE_SCALE_FLOOR_KVAR) - an
        order-of-magnitude scale for bounding shunt-reactor candidate sizes, not a
        physical quantity.
        """
        with self._lock:
            load_kvar = 0.0
            for name in dss.Loads.AllNames():
                dss.Loads.Name(name)
                load_kvar += float(dss.Loads.kvar())
            cap_kvar = 0.0
            for name in dss.Capacitors.AllNames():
                dss.Capacitors.Name(name)
                cap_kvar += float(dss.Capacitors.kvar())
            return max(load_kvar, cap_kvar, REACTIVE_SCALE_FLOOR_KVAR)

    def assign_loadshape(self, profile: str, loads: Any) -> dict[str, Any]:
        """Assign a daily loadshape to the specified loads (S12 primitive).

        Creates the loadshape in the engine with an ``ai_`` prefix (same format
        as compiler emission: ``New LoadShape.<name> npts=24 minterval=60
        mult=(...)``) and sets ``daily=<shape>`` on the target loads, then
        re-solves. Voltages only change in time-series (``mode=daily``) solves;
        a plain powerflow (snapshot) solve ignores ``daily=``.

        Returns a dict with the resolved shape name, the list of assigned load
        names and a note.
        """
        with self._lock:
            if not self.is_loaded or self.circuit_data is None:
                raise RuntimeError("No circuit is loaded")
            if loads == "all" or (isinstance(loads, list) and len(loads) == 0):
                target_names = _safe(dss.Loads.AllNames, [])
            elif isinstance(loads, list):
                target_names = loads
            else:
                target_names = [loads]
            if not target_names:
                return {
                    "shape_name": None,
                    "assigned_loads": [],
                    "note": "no loads selected",
                }
            # Validate every target load exists before mutating anything.
            known = set(dss.Loads.AllNames())
            for name in target_names:
                if name not in known:
                    raise ValueError(f"Unknown load '{name}'")
            spec = get_profile_spec(profile)
            if spec is None:
                raise ValueError(
                    f"Unknown profile '{profile}'. Available profiles: "
                    f"{', '.join(sorted(list_profile_names()))}"
                )
            shape_name = f"ai_loadshape_{profile}"
            mult = " ".join(f"{v:.6g}" for v in spec.points)
            dss.Text.Command(
                f"New LoadShape.{shape_name} npts={len(spec.points)} "
                f"minterval={int(spec.intervalMin)} mult=({mult})"
            )
            for name in target_names:
                dss.Loads.Name(name)
                dss.Text.Command(f"Edit Load.{name} daily={shape_name}")
            self.solve()
            return {
                "shape_name": shape_name,
                "assigned_loads": target_names,
                "note": (
                    "Voltages only change under time-series mode (mode=daily); "
                    "snapshot powerflow solves ignore daily= (OpenDSS)."
                ),
            }

            return max(load_kvar, cap_kvar, REACTIVE_SCALE_FLOOR_KVAR)

    def terminal_powers(self) -> dict[str, list[complex]]:
        """Signed complex power (kW + j*kvar) INTO the element at each terminal.

        The engine-side half of the drawn power-flow direction: the GUI reads
        this after a solve and `core/designer/flow_direction.py` turns it into
        "which way does each drawn connection carry power". Positive at a
        terminal means power arrives from that terminal's bus and enters the
        element there; negative means the element pushes power out into that
        bus (a source's first terminal is negative, a load's is positive).
        Measured on the 13-bus: `vsource.source` is [-3567.05+0j, 0+0j] and
        `load.671` is [1155+207j ...].

        `CktElement.Powers()` lays its (kW, kvar) pairs out terminal by
        terminal, one pair per conductor SLOT of that terminal - including
        the zero-power padding slots for unused nodes - so the slice width is
        `len(pairs) // num_terminals`, NOT `NumPhases()`. The two differ in
        OPPOSITE directions on the 13-bus, and both were measured before
        this chose its slicing: `transformer.sub` declares 3 phases but has
        4 slots per terminal (a NumPhases slice reads only 3 and bleeds the
        other terminal's power in), while `transformer.reg1` declares 1
        phase but has 2 slots (a NumPhases slice lands on padding and
        reports the second terminal as 0 kW against a true -1251.83).

        Keyed by LOWERCASE full element name, matching the compiler's
        `element_map`. Elements whose powers cannot be read (controls,
        meters) are omitted rather than zero-filled: "no answer" and "no
        flow" are different claims.
        """
        with self._lock:
            self.get_data()  # raises if nothing is loaded, as every other reader does
            result: dict[str, list[complex]] = {}
            for full_name in _safe(dss.Circuit.AllElementNames, []):
                # SetActiveElement returns the element INDEX, so 0 is success;
                # an unknown name returns -1 and leaves the previous element active.
                if _safe(lambda name=full_name: dss.Circuit.SetActiveElement(name), -1) < 0:
                    continue
                terminals = int(_safe(dss.CktElement.NumTerminals, 0) or 0)
                pairs = _complex_pairs(_safe(dss.CktElement.Powers, []))
                if terminals < 1 or not pairs or len(pairs) % terminals:
                    continue
                slots = len(pairs) // terminals
                result[full_name.lower()] = [
                    sum(pairs[t * slots:(t + 1) * slots]) for t in range(terminals)
                ]
            return result

    def get_element_results(self, class_name: str | None = None,
                            drawing_ids: dict[str, str] | None = None) -> dict[str, Any]:
        """Per-element solved flow, loading and losses, read from the live engine.

        Read live rather than from the snapshot, because the snapshot is taken at
        load time and holds only element *properties*; these are results, and they
        are what changes when a tap moves or a capacitor is switched.

        ``drawing_ids`` is the compiler's ``element_map`` (OpenDSS ``full_name`` ->
        drawing node id). It is optional and passed in rather than looked up, so
        this module needs no knowledge of the drawing model: a circuit opened from
        a ``.dss`` has no drawing and simply gets no id.

        ``loading_pct`` is ``max |I| / normal amps``, the convention ETAP shows. It is
        ``None`` rather than 0 when the element declares no rating (loads and
        sources do not), because "unknown" and "unloaded" are different answers and
        the results table must not invent one.
        """
        with self._lock:
            self.get_data()  # raises if nothing is loaded, as every other reader does
            wanted = class_name.lower() if class_name else None
            results: list[dict[str, Any]] = []
            for full_name in _safe(dss.Circuit.AllElementNames, []):
                cls, _, name = full_name.partition(".")
                if wanted is not None and cls.lower() != wanted:
                    continue
                # SetActiveElement returns the element's INDEX, and the circuit's own
                # source is index 0 -- so 0 is a success, not a failure. A name the
                # engine does not know returns -1 and leaves the previous element
                # active, which is why this is checked at all.
                if _safe(lambda: dss.Circuit.SetActiveElement(full_name), -1) < 0:
                    continue
                currents = _complex_pairs(_safe(dss.CktElement.Currents, []))
                terminals = _complex_pairs(_safe(dss.CktElement.Powers, []))
                normal_amps = float(_safe(dss.CktElement.NormalAmps, 0.0) or 0.0)
                max_amps = max((abs(c) for c in currents), default=0.0)
                cls_lower = cls.lower()
                is_series = cls_lower in SERIES_LOSS_CLASSES
                # NET power = the sum over the element's terminals, which is what
                # conservation means: a load absorbs, a source delivers (negative), and
                # a two-terminal series element nets to its own losses. Verified on the
                # 13-bus: Vsource nets -3567.0538 kW and Transformer.sub nets 0.0323 kW,
                # exactly the 32.28 W the engine reports as that transformer's heating.
                #
                # dss.CktElement.TotalPowers() is deliberately NOT used for this: it
                # returns a per-circuit-phase figure (Vsource.source gives -1024.12, not
                # the -3567.05 the element actually moves), so reading it as a total is
                # how a results table ends up three times too small.
                net_kw = sum(p.real for p in terminals)
                net_kvar = sum(p.imag for p in terminals)
                row = {
                    "full_name": full_name,
                    "class_name": cls,
                    "name": name,
                    "buses": list(_safe(dss.CktElement.BusNames, []) or []),
                    "num_terminals": int(_safe(dss.CktElement.NumTerminals, 0) or 0),
                    "num_conductors": int(_safe(dss.CktElement.NumConductors, 0) or 0),
                    "phases": int(_safe(dss.CktElement.NumPhases, 0) or 0),
                    "net_kw": net_kw,
                    "net_kvar": net_kvar,
                    "terminal_kw": [p.real for p in terminals],
                    "terminal_kvar": [p.imag for p in terminals],
                    "currents_amps": [abs(c) for c in currents],
                    "max_current_amps": max_amps,
                    "normal_amps": normal_amps,
                    "loading_pct": (100.0 * max_amps / normal_amps
                                    if normal_amps > 0.0 and cls_lower in AMP_RATED_CLASSES
                                    else None),
                    # None, not 0.0: for a load or a source this engine call returns
                    # the power flowing, not a loss, and 0.0 would be a false claim.
                    "losses_w": (float(_safe(dss.CktElement.Losses, [0.0])[0] or 0.0)
                                 if is_series else None),
                }
                if drawing_ids is not None:
                    row["drawing_id"] = drawing_ids.get(full_name.lower())
                results.append(row)
            return {
                "ok": True,
                "data": results,
                "units": {
                    "net_kw": "kilowatts", "net_kvar": "kilovars-ar",
                    "currents_amps": "amps", "normal_amps": "amps",
                    "losses_w": "watts", "loading_pct": "percent",
                },
                "hint": None,
            }

    def line_losses(self) -> dict[str, dict[str, float]]:
        """Signed real (kW) and reactive (kvar) series losses for lines, keyed by name.

        Uses `dss.CktElement.Losses()` which returns [watts, vars] for series elements.
        For a Line element, this is the series I^2*R heating and I^2*X reactive loss.
        Keyed by lowercase full element name ('line.650632') and short name ('650632').
        """
        with self._lock:
            self.get_data()
            result: dict[str, dict[str, float]] = {}
            for full_name in _safe(dss.Circuit.AllElementNames, []):
                cls, _, name = full_name.partition(".")
                if cls.lower() != "line":
                    continue
                if _safe(lambda n=full_name: dss.Circuit.SetActiveElement(n), -1) < 0:
                    continue
                lw = _safe(dss.CktElement.Losses, [0.0, 0.0])
                if not lw or len(lw) < 2:
                    continue
                loss_kw = float(lw[0]) / 1000.0
                loss_kvar = float(lw[1]) / 1000.0
                entry = {"loss_kw": loss_kw, "loss_kvar": loss_kvar}
                result[full_name.lower()] = entry
                result[name.lower()] = entry
            return result

    def get_power_balance(self) -> dict[str, Any]:
        """Does the energy actually add up? Source = loads + losses, on TERMINAL powers.

        Terminal, not nameplate. On the IEEE 13-bus the difference is 11.3 kW: 11
        loads are constant-power so their terminal draw equals their nameplate, but
        two are constant-impedance and two use load model 5, and those draw LESS
        than nameplate at 0.96 pu. A balance checked with nameplate is off by
        11.3 kW and looks like a bug; on terminal powers it closes to under 0.01 kW.
        See tests/test_results_extraction.py.
        """
        with self._lock:
            self.get_data()
            source_kw = 0.0
            load_kw = 0.0
            for row in self.get_element_results()["data"]:
                cls = row["class_name"].lower()
                if cls == "vsource":
                    # A source delivering power reports it negative.
                    source_kw += -row["net_kw"]
                elif cls == "load":
                    load_kw += row["net_kw"]
            losses = _safe(dss.Circuit.Losses, [])
            losses_kw = float(losses[0]) / 1000.0 if len(losses) > 0 else 0.0
            residual = source_kw - (load_kw + losses_kw)
            return {
                "ok": True,
                "data": {
                    "source_kw": source_kw,
                    "load_kw": load_kw,
                    "losses_kw": losses_kw,
                    "residual_kw": residual,
                    "balanced": abs(residual) <= BALANCE_TOLERANCE_KW,
                    "tolerance_kw": BALANCE_TOLERANCE_KW,
                },
                "units": {"source_kw": "kilowatts", "load_kw": "kilowatts",
                          "losses_kw": "kilowatts", "residual_kw": "kilowatts"},
                "hint": None,
            }

    def get_bus_voltage_snapshot(self) -> dict[str, dict[str, float]]:
        """Return per-bus {min_pu, max_pu, kv_base} from the last extracted solve."""
        with self._lock:
            data = self.get_data()
            return {
                bus.name: {
                    "min_pu": bus.voltage_pu_min,
                    "max_pu": bus.voltage_pu_max,
                    "kv_base": bus.kv_base,
                }
                for bus in data.buses
            }

    def get_bus_thevenin_impedance(self, bus: str) -> dict[str, Any]:
        """Return the Thevenin impedance (R, X in ohms) seen at a bus.

        ZscRefresh() only refreshes the ACTIVE bus, so the bus is selected first;
        refreshing once and then querying other buses returns zeros for all but
        the active bus (verified on IEEE 13-bus: rg60 0.0016 ohm, 611 0.8565 ohm).
        """
        with self._lock:
            data = self.get_data()
            match = data.bus_by_name(bus)
            if match is None:
                return {"ok": False, "data": None, "units": {},
                        "hint": f"Unknown bus '{bus}'"}
            try:
                dss.Circuit.SetActiveBus(match.name)
                dss.Bus.ZscRefresh()
                values = [float(value) for value in dss.Bus.Zsc1()]
            except Exception as e:
                return {"ok": False, "data": None, "units": {},
                        "hint": f"Short-circuit impedance unavailable at '{bus}': {e}"}
            if len(values) < 2:
                return {"ok": False, "data": None, "units": {},
                        "hint": f"Short-circuit impedance incomplete at '{bus}'"}
            return {
                "ok": True,
                "data": {"bus": match.name, "r_ohm": values[0], "x_ohm": values[1]},
                "units": {"r_ohm": "ohms", "x_ohm": "ohms"},
                "hint": None,
            }

    def inspect_bus(self, bus: str) -> dict[str, Any]:
        with self._lock:
            data = self.get_data()
            match = data.bus_by_name(bus)
            if match is None:
                all_names = [b.name for b in data.buses]
                close = _closest_matches(bus, all_names, 3)
                hint = f"Unknown bus '{bus}'"
                if close:
                    hint += f". Did you mean: {', '.join(close)}?"
                return {"ok": False, "data": None, "units": {}, "hint": hint}

            connected = sorted({
                el.full_name
                for el in data.elements
                if bus in el.buses or any(b.split(".")[0] == bus for b in el.buses)
            })

            severity = None
            violation = classify_bus_voltage(match)
            if violation:
                severity = violation[0]

            voltages_kv = [round(match.kv_base * pu, 4) for pu in match.voltage_pu_per_phase]

            return {
                "ok": True,
                "data": {
                    "bus": match.name,
                    "kv_base": match.kv_base,
                    "voltages_pu": match.voltage_pu_per_phase,
                    "voltages_kv": voltages_kv,
                    "connected_elements": connected,
                    "violation_severity": severity,
                },
                "units": {
                    "kv_base": "kilovolts",
                    "voltages_pu": "per unit",
                    "voltages_kv": "kilovolts",
                },
                "hint": None,
            }

    def inspect_element(self, full_name: str) -> dict[str, Any]:
        with self._lock:
            data = self.get_data()
            element = next((item for item in data.elements
                            if item.full_name.lower() == full_name.lower()), None)
            if element is None:
                all_names = [el.full_name for el in data.elements]
                close = _closest_matches(full_name, all_names, 3)
                hint = f"Unknown element '{full_name}'"
                if close:
                    hint += f". Did you mean: {', '.join(close)}?"
                return {"ok": False, "data": None, "units": {}, "hint": hint}

            cls = element.class_name.lower()
            enabled = None
            p_kw = None
            q_kvar = None
            i_amps = None
            loading_pct = None
            tap_info = None
            kvar = None
            state = None

            try:
                if cls == "capacitor":
                    dss.Capacitors.Name(element.name)
                    enabled = bool(_safe(dss.CktElement.Enabled, False))
                    kvar = float(dss.Capacitors.kvar())
                    states = _safe(dss.Capacitors.States, [])
                    state = [int(s) for s in (states or [])]
                elif cls == "reactor":
                    dss.Reactors.Name(element.name)
                    enabled = bool(_safe(dss.CktElement.Enabled, False))
                    kvar = float(_safe(dss.Reactors.kvar, 0.0) or 0.0)
                    state = "enabled" if enabled else "disabled"
                elif cls == "regcontrol":
                    dss.RegControls.Name(element.name)
                    dss.Text.Command(f"? RegControl.{element.name}.enabled")
                    enabled_flag = str(_safe(dss.Text.Result, "") or "").strip().lower()
                    enabled = enabled_flag != "no"
                    tap_info = {
                        "transformer": str(dss.RegControls.Transformer()),
                        "tap": int(dss.RegControls.TapNumber()),
                    }
                else:
                    if _safe(lambda: dss.Circuit.SetActiveElement(element.full_name), -1) >= 0:
                        enabled = bool(_safe(dss.CktElement.Enabled, False))
                        currents = _complex_pairs(_safe(dss.CktElement.Currents, []))
                        terminals = _complex_pairs(_safe(dss.CktElement.Powers, []))
                        normal_amps = float(_safe(dss.CktElement.NormalAmps, 0.0) or 0.0)
                        max_amps = max((abs(c) for c in currents), default=0.0)
                        p_kw = sum(p.real for p in terminals)
                        q_kvar = sum(p.imag for p in terminals)
                        i_amps = [round(abs(c), 4) for c in currents]
                        if normal_amps > 0.0 and cls in AMP_RATED_CLASSES:
                            loading_pct = round(100.0 * max_amps / normal_amps, 2)
                        else:
                            loading_pct = None
            except Exception:
                pass

            key_props: dict[str, Any] = {}
            table_cols = [c.lower() for c in get_table_columns(element.class_name)]
            priority: list[tuple[str, Any, str]] = []
            rest: list[tuple[str, Any, str]] = []
            for prop_name, prop_value in element.properties.items():
                desc = describe_property(element.class_name, prop_name)
                if not desc:
                    continue
                entry = (prop_name, prop_value, desc)
                if prop_name.lower() in table_cols:
                    priority.append(entry)
                else:
                    rest.append(entry)

            limit = 8
            for prop_name, prop_value, desc in priority[:limit]:
                key_props[prop_name] = {"value": prop_value, "description": desc}
            remaining = limit - len(key_props)
            if remaining > 0:
                for prop_name, prop_value, desc in rest[:remaining]:
                    key_props[prop_name] = {"value": prop_value, "description": desc}

            truncated = len(priority) + len(rest) - len(key_props)

            result_data: dict[str, Any] = {
                "class_name": element.class_name,
                "name": element.name,
                "full_name": element.full_name,
                "buses": element.buses,
                "phases": element.phases,
                "enabled": enabled,
                "key_properties": key_props,
                "pq_i": {
                    "p_kw": p_kw,
                    "q_kvar": q_kvar,
                    "i_amps": i_amps,
                },
                "loading_pct": loading_pct,
            }
            if truncated > 0:
                result_data["key_properties_truncated"] = truncated
            if tap_info is not None:
                result_data["tap"] = tap_info
            if kvar is not None:
                result_data["kvar"] = kvar
            if state is not None:
                result_data["state"] = state

            return {
                "ok": True,
                "data": result_data,
                "units": {
                    "p_kw": "kilowatts",
                    "q_kvar": "kilovars",
                    "i_amps": "amps",
                    "loading_pct": "percent",
                    "tap": "integer tap position",
                    "kvar": "kilovars",
                },
                "hint": None,
            }

    def find_buses(
        self,
        min_pu: float | None = None,
        max_pu: float | None = None,
        base_kv: float | None = None,
        name_contains: str | None = None,
        limit: int = 20,
    ) -> dict[str, Any]:
        with self._lock:
            data = self.get_data()
            buses = list(data.buses)

            if min_pu is not None:
                buses = [b for b in buses if b.voltage_pu_min >= float(min_pu)]
            if max_pu is not None:
                buses = [b for b in buses if b.voltage_pu_max <= float(max_pu)]
            if base_kv is not None:
                target = float(base_kv)
                buses = [b for b in buses if abs(b.kv_base - target) < 0.001]
            if name_contains:
                needle = name_contains.lower()
                buses = [b for b in buses if needle in b.name.lower()]

            def _deviation(b: BusInfo) -> float:
                return max(abs(b.voltage_pu_min - 1.0), abs(b.voltage_pu_max - 1.0))

            buses.sort(key=_deviation, reverse=True)

            cap = min(max(1, int(limit)), 50)
            truncated = len(buses) > cap
            buses = buses[:cap]

            rows = []
            for b in buses:
                row: dict[str, Any] = {
                    "bus": b.name,
                    "min_pu": round(b.voltage_pu_min, 4),
                    "max_pu": round(b.voltage_pu_max, 4),
                    "kv_base": b.kv_base,
                }
                violation = classify_bus_voltage(b)
                if violation:
                    row["violation_type"] = violation[0]
                rows.append(row)

            return {
                "ok": True,
                "data": rows,
                "units": {
                    "min_pu": "per unit",
                    "max_pu": "per unit",
                    "kv_base": "kilovolts",
                },
                "hint": None,
                "truncated": truncated,
            }

    def find_elements(
        self,
        element_class: str | None = None,
        bus: str | None = None,
        name_contains: str | None = None,
        min_loading_pct: float | None = None,
        limit: int = 20,
    ) -> dict[str, Any]:
        with self._lock:
            data = self.get_data()
            elements = list(data.elements)

            if element_class:
                ec = element_class.lower()
                elements = [e for e in elements if e.class_name.lower() == ec]
            if bus:
                needle = bus.split(".")[0].lower()
                elements = [
                    e for e in elements
                    if any(b.split(".")[0].lower() == needle for b in e.buses)
                ]
            if name_contains:
                needle = name_contains.lower()
                elements = [e for e in elements if needle in e.full_name.lower()]

            results = self.get_element_results()
            loading_map: dict[str, float | None] = {}
            for row in results.get("data", []):
                loading_map[row["full_name"].lower()] = row.get("loading_pct")

            if min_loading_pct is not None:
                threshold = float(min_loading_pct)
                elements = [
                    e for e in elements
                    if loading_map.get(e.full_name.lower()) is not None
                    and loading_map[e.full_name.lower()] >= threshold
                ]

            def _sort_key(e: ElementInfo) -> tuple[float, str]:
                lp = loading_map.get(e.full_name.lower())
                return (lp if lp is not None else -1.0, e.full_name)

            elements.sort(key=_sort_key, reverse=True)

            cap = min(max(1, int(limit)), 50)
            truncated = len(elements) > cap
            elements = elements[:cap]

            rows = []
            for e in elements:
                row: dict[str, Any] = {
                    "full_name": e.full_name,
                    "class_name": e.class_name,
                    "buses": e.buses,
                }
                lp = loading_map.get(e.full_name.lower())
                if lp is not None:
                    row["loading_pct"] = round(lp, 2)
                rows.append(row)

            return {
                "ok": True,
                "data": rows,
                "units": {"loading_pct": "percent"},
                "hint": None,
                "truncated": truncated,
            }

    def trace_network(
        self,
        bus: str,
        mode: str,
        max_depth: int | None = None,
    ) -> dict[str, Any]:
        """Trace network connectivity from a bus.

        Modes: upstream, downstream, path_to_source, neighbors.
        Returns buses, elements, and total downstream kW/kvar.
        """
        with self._lock:
            data = self.get_data()
            match = data.bus_by_name(bus)
            if match is None:
                all_names = [b.name for b in data.buses]
                close = _closest_matches(bus, all_names, 3)
                hint = f"Unknown bus '{bus}'"
                if close:
                    hint += f". Did you mean: {', '.join(close)}?"
                return {"ok": False, "data": None, "units": {}, "hint": hint}

            adjacency: dict[str, list[tuple[str, dict]]] = {}
            shunt_elements: dict[str, list[dict]] = {}
            source_bus: str | None = None
            all_buses: set[str] = set()

            for full_name in _safe(dss.Circuit.AllElementNames, []):
                cls, _, _name = full_name.partition(".")
                if _safe(lambda: dss.Circuit.SetActiveElement(full_name), -1) < 0:
                    continue
                raw_buses = _safe(dss.CktElement.BusNames, [])
                if not raw_buses:
                    continue
                base_buses = [b.split(".")[0] for b in raw_buses]
                cls_lower = cls.lower()

                if cls_lower == "vsource":
                    source_bus = base_buses[0] if base_buses else None
                    continue

                all_buses.update(base_buses)
                net_kw = 0.0
                net_kvar = 0.0
                try:
                    terminals = _complex_pairs(_safe(dss.CktElement.Powers, []))
                    net_kw = sum(p.real for p in terminals)
                    net_kvar = sum(p.imag for p in terminals)
                except Exception:
                    pass

                elem_info = {
                    "full_name": full_name,
                    "class_name": cls,
                    "net_kw": net_kw,
                    "net_kvar": net_kvar,
                    "buses": raw_buses,
                }

                if len(base_buses) >= 2:
                    for i in range(len(base_buses) - 1):
                        b1, b2 = base_buses[i], base_buses[i + 1]
                        if b1 == b2:
                            continue
                        adjacency.setdefault(b1, []).append((b2, elem_info))
                        adjacency.setdefault(b2, []).append((b1, elem_info))
                elif len(base_buses) == 1:
                    shunt_elements.setdefault(base_buses[0], []).append(elem_info)

            if source_bus is None:
                return {
                    "ok": False,
                    "data": None,
                    "units": {},
                    "hint": "No voltage source found in the circuit.",
                    "warning": None,
                }

            edge_count = sum(len(v) for v in adjacency.values()) // 2
            vertex_count = len(adjacency)
            warning: str | None = None
            if vertex_count > 0 and self._graph_has_cycle(adjacency):
                warning = "Network is meshed (contains cycles); tracing is ambiguous."

            parent: dict[str, tuple[str | None, dict | None]] = {source_bus: (None, None)}
            stack = [source_bus]
            while stack:
                cur = stack.pop()
                for neighbor, elem in adjacency.get(cur, []):
                    if neighbor not in parent:
                        parent[neighbor] = (cur, elem)
                        stack.append(neighbor)

            if len(parent) < vertex_count:
                if warning is None:
                    warning = "Network has islands (disconnected buses)."

            mode_lower = mode.lower()
            if mode_lower == "path_to_source":
                visited_buses, visited_elements = self._trace_path(bus, parent, shunt_elements)
            elif mode_lower == "upstream":
                visited_buses, visited_elements = self._trace_path(bus, parent, shunt_elements)
            elif mode_lower == "downstream":
                visited_buses, visited_elements = self._trace_downstream(
                    bus, parent, adjacency, shunt_elements
                )
            elif mode_lower == "neighbors":
                depth = max_depth if max_depth is not None else 1
                visited_buses, visited_elements = self._trace_neighbors(
                    bus, adjacency, depth, shunt_elements
                )
            else:
                return {
                    "ok": False,
                    "data": None,
                    "units": {},
                    "hint": (
                        f"Unknown mode '{mode}'. "
                        "Use upstream, downstream, path_to_source, or neighbors."
                    ),
                    "warning": warning,
                }

            total_kw = sum(e.get("net_kw", 0.0) for e in visited_elements)
            total_kvar = sum(e.get("net_kvar", 0.0) for e in visited_elements)

            return {
                "ok": True,
                "data": {
                    "bus": bus,
                    "mode": mode_lower,
                    "buses": sorted(visited_buses),
                    "elements": visited_elements,
                    "downstream_kw": round(total_kw, 4),
                    "downstream_kvar": round(total_kvar, 4),
                    "warning": warning,
                },
                "units": {
                    "downstream_kw": "kilowatts",
                    "downstream_kvar": "kilovars",
                },
                "hint": None,
            }

    def _graph_has_cycle(
        self,
        adjacency: dict[str, list[tuple[str, dict]]],
    ) -> bool:
        visited: set[str] = set()
        stack: list[tuple[str, str | None]] = []
        for start in adjacency:
            if start in visited:
                continue
            stack.append((start, None))
            while stack:
                node, parent = stack.pop()
                if node in visited:
                    continue
                visited.add(node)
                for neighbor, _ in adjacency.get(node, []):
                    if neighbor == parent:
                        continue
                    if neighbor in visited:
                        return True
                    stack.append((neighbor, node))
        return False

    def _trace_path(
        self,
        start: str,
        parent: dict[str, tuple[str | None, dict | None]],
        shunt_elements: dict[str, list[dict]],
    ) -> tuple[list[str], list[dict]]:
        buses: list[str] = []
        elements: list[dict] = []
        cur = start
        while True:
            buses.append(cur)
            for elem in shunt_elements.get(cur, []):
                if elem not in elements:
                    elements.append(elem)
            entry = parent.get(cur)
            if entry is None or entry[0] is None:
                break
            elements.append(entry[1])
            cur = entry[0]
        return buses, elements

    def _trace_downstream(
        self,
        start: str,
        parent: dict[str, tuple[str | None, dict | None]],
        adjacency: dict[str, list[tuple[str, dict]]],
        shunt_elements: dict[str, list[dict]],
    ) -> tuple[list[str], list[dict]]:
        visited_buses: set[str] = set()
        visited_elements: list[dict] = []
        avoid = parent.get(start, (None, None))[0]

        stack = [start]
        while stack:
            bus = stack.pop()
            if bus in visited_buses:
                continue
            visited_buses.add(bus)
            for elem in shunt_elements.get(bus, []):
                if elem not in visited_elements:
                    visited_elements.append(elem)
            for neighbor, elem in adjacency.get(bus, []):
                if neighbor == avoid:
                    continue
                if neighbor not in visited_buses:
                    visited_elements.append(elem)
                    stack.append(neighbor)
        return sorted(visited_buses), visited_elements

    def _trace_neighbors(
        self,
        start: str,
        adjacency: dict[str, list[tuple[str, dict]]],
        max_depth: int,
        shunt_elements: dict[str, list[dict]],
    ) -> tuple[list[str], list[dict]]:
        visited_buses: set[str] = {start}
        visited_elements: list[dict] = []
        stack: list[tuple[str, int]] = [(start, 0)]
        while stack:
            bus, depth = stack.pop()
            for elem in shunt_elements.get(bus, []):
                if elem not in visited_elements:
                    visited_elements.append(elem)
            for neighbor, elem in adjacency.get(bus, []):
                if neighbor not in visited_buses:
                    visited_buses.add(neighbor)
                    visited_elements.append(elem)
                    if depth + 1 < max_depth:
                        stack.append((neighbor, depth + 1))
        return sorted(visited_buses), visited_elements

    # --- checkpoint / revert / apply_and_solve (AI redesign S05) -------------

    @dataclass(frozen=True)
    class _Checkpoint:
        regulators: list[dict[str, Any]]
        capacitors: list[dict[str, Any]]
        reactors: list[dict[str, Any]]
        control_mode: int
        element_names: frozenset[str]
        # Enabled state of every element at checkpoint time. Regulators,
        # capacitors and reactors are restored by their own primitives;
        # every other element (a generator, a line, a switch) is restored
        # here, so a what-if that disables one is revertible too.
        element_enabled: dict[str, bool] = field(default_factory=dict)
        # Daily loadshape assignment for each load (load.name -> daily shape name).
        load_daily: dict[str, str] = field(default_factory=dict)
        # Global load multiplier (LoadMult) for scenario scaling.
        load_mult: float = 1.0

    @dataclass(frozen=True)
    class _Delta:
        changed_items: list[dict[str, Any]]
        before: dict[str, float]
        after: dict[str, float]
        top_affected_buses: list[dict[str, float]]
        new_violations: list[dict[str, Any]]
        cleared_violations: list[dict[str, Any]]

    def _get_element_snapshot(self) -> dict[str, dict[str, Any]]:
        return {row["full_name"]: row for row in self.get_element_results()["data"]}

    def _snapshot_for_delta(self) -> dict[str, Any]:
        data = self.get_data()
        summary = self.get_compact_voltages().get("summary", {})
        violations = self.get_violations().get("data", {}).get("violations", [])
        return {
            "min_v": summary.get("min_pu", 0.0),
            "max_v": summary.get("max_pu", 0.0),
            "violation_count": summary.get("violation_count", 0),
            "losses_kw": data.solution.get("losses_kw", 0.0),
            "bus_voltages": {
                bus.name: {"min_pu": bus.voltage_pu_min, "max_pu": bus.voltage_pu_max}
                for bus in data.buses
            },
            "violations": violations,
            "elements": self._get_element_snapshot(),
        }

    def _build_delta(self, before: dict[str, Any], after: dict[str, Any]) -> _Delta:
        changed_items: list[dict[str, Any]] = []
        before_elems = before["elements"]
        after_elems = after["elements"]

        for name in sorted(set(before_elems) | set(after_elems)):
            if name not in before_elems:
                changed_items.append({"full_name": name, "change": "added"})
            elif name not in after_elems:
                changed_items.append({"full_name": name, "change": "removed"})
            else:
                b = before_elems[name]
                a = after_elems[name]
                diffs: dict[str, Any] = {}
                for key in ("net_kw", "net_kvar", "max_current_amps", "loading_pct"):
                    bv = b.get(key)
                    av = a.get(key)
                    if bv is None and av is None:
                        continue
                    if bv is None or av is None or abs(float(bv) - float(av)) > 1e-9:
                        diffs[key] = {"before": bv, "after": av}
                if diffs:
                    changed_items.append({"full_name": name, "change": "modified", "diffs": diffs})

        before_violations = {(v["bus"], v["violation_type"]): v for v in before["violations"]}
        after_violations = {(v["bus"], v["violation_type"]): v for v in after["violations"]}

        new_violations = [after_violations[k] for k in after_violations if k not in before_violations]
        cleared_violations = [before_violations[k] for k in before_violations if k not in after_violations]

        bus_deltas: list[tuple[float, str, float, float]] = []
        for name in sorted(set(before["bus_voltages"]) | set(after["bus_voltages"])):
            b = before["bus_voltages"].get(name, {"min_pu": 0.0, "max_pu": 0.0})
            a = after["bus_voltages"].get(name, {"min_pu": 0.0, "max_pu": 0.0})
            delta = max(abs(a["min_pu"] - b["min_pu"]), abs(a["max_pu"] - b["max_pu"]))
            bus_deltas.append((delta, name, b["min_pu"], a["min_pu"]))

        bus_deltas.sort(reverse=True)
        top_affected = [
            {"bus": name, "before_pu": b_min, "after_pu": a_min}
            for _, name, b_min, a_min in bus_deltas[:10]
        ]

        return self._Delta(
            changed_items=changed_items,
            before={"min_v": before["min_v"], "max_v": before["max_v"],
                    "violation_count": before["violation_count"],
                    "losses_kw": before["losses_kw"]},
            after={"min_v": after["min_v"], "max_v": after["max_v"],
                   "violation_count": after["violation_count"],
                   "losses_kw": after["losses_kw"]},
            top_affected_buses=top_affected,
            new_violations=new_violations,
            cleared_violations=cleared_violations,
        )

    def checkpoint(self) -> _Checkpoint:
        with self._lock:
            names = _safe(dss.Circuit.AllElementNames, [])
            element_enabled: dict[str, bool] = {}
            load_daily: dict[str, str] = {}
            for name in names:
                if _safe(lambda: dss.Circuit.SetActiveElement(name), -1) < 0:
                    continue
                element_enabled[name] = bool(_safe(dss.CktElement.Enabled, True))
                # Capture daily loadshape assignment for Load elements
                cls, _, elem_name = name.partition(".")
                if cls.lower() == "load":
                    dss.Loads.Name(elem_name)
                    daily_val = _safe(dss.Loads.Daily, "")
                    if daily_val:
                        load_daily[name] = daily_val
            # Capture current global load multiplier
            load_mult = float(_safe(lambda: dss.Text.Command("? LoadMult"), 1.0) or 1.0)
            return self._Checkpoint(
                regulators=self.list_regulators(),
                capacitors=self.list_capacitors(),
                reactors=self.list_reactors(),
                control_mode=self.get_control_mode(),
                element_names=frozenset(names),
                element_enabled=element_enabled,
                load_daily=load_daily,
                load_mult=load_mult,
            )

    def revert(self, token: _Checkpoint) -> None:
        with self._lock:
            current_names = set(_safe(dss.Circuit.AllElementNames, []))
            new_names = sorted(current_names - token.element_names)

            for reg in token.regulators:
                self.set_regulator_taps({reg["name"]: reg["tap"]})
                self.set_regulator_enabled([reg["name"]], reg["enabled"])

            for cap in token.capacitors:
                self.set_capacitor_state(cap["name"], kvar=cap["kvar"], enabled=cap["enabled"])

            for reactor in token.reactors:
                self.set_reactor_state(reactor["name"], kvar=reactor["kvar"], enabled=reactor["enabled"])

            for name, was_enabled in token.element_enabled.items():
                if _safe(lambda: dss.Circuit.SetActiveElement(name), -1) < 0:
                    continue
                dss.CktElement.Enabled(bool(was_enabled))

            # Restore daily loadshape assignments for Load elements
            # First, get all current loads
            current_load_names = set()
            for name in _safe(dss.Loads.AllNames, []):
                current_load_names.add(f"Load.{name}")
            
            # For loads that had a daily shape at checkpoint, restore it
            for name, daily_shape in token.load_daily.items():
                if _safe(lambda: dss.Circuit.SetActiveElement(name), -1) < 0:
                    continue
                cls, _, elem_name = name.partition(".")
                if cls.lower() == "load":
                    dss.Loads.Name(elem_name)
                    dss.Text.Command(f"Edit Load.{elem_name} daily={daily_shape}")
                    current_load_names.discard(name)
            
            # For loads that exist now but didn't have a daily shape at checkpoint, clear it
            for name in current_load_names:
                if _safe(lambda: dss.Circuit.SetActiveElement(name), -1) < 0:
                    continue
                cls, _, elem_name = name.partition(".")
                if cls.lower() == "load":
                    dss.Loads.Name(elem_name)
                    dss.Text.Command(f"Edit Load.{elem_name} daily=none")

            for name in new_names:
                dss.Circuit.SetActiveElement(name)
                dss.CktElement.Enabled(False)

            self.set_control_mode(token.control_mode)
            self.set_load_multiplier(token.load_mult)
            self.solve()

    def commit(self, token: _Checkpoint) -> None:
        return None

    def apply_and_solve(self, change: Callable[[], None]) -> _Delta:
        before = self._snapshot_for_delta()
        token = self.checkpoint()
        try:
            change()
            self.solve()
            after = self._snapshot_for_delta()
            return self._build_delta(before, after)
        except Exception:
            self.revert(token)
            raise

    def fault_study(self, bus: str, fault_type: str) -> dict[str, Any]:
        """Run a fault study at one bus under ENGINE_LOCK (G5).

        Builds the standard OpenDSS ``Fault`` element for ``fault_type`` (3ph,
        slg, ll or llg), solves the faulted circuit in snapshot mode and reads
        the per-phase fault current (kA) and the per-phase bus voltage during
        the fault (pu). OpenDSS cannot delete elements, so the fault is
        disabled again in ``finally``; the circuit is checkpointed before and
        reverted plus re-solved afterwards, so it is left exactly as found even
        when an error happens mid-way. The caller may already hold the lock.

        Returns {"ok": True, "data": {...}} or {"ok": False, "error", "hint"}.
        """
        valid_types = ("3ph", "slg", "ll", "llg")
        ftype = str(fault_type).strip().lower()
        if ftype not in valid_types:
            return {
                "ok": False,
                "error": f"'{fault_type}' is not a fault type this study can run.",
                "hint": "Fault types are: " + ", ".join(valid_types) + ".",
            }
        with self._lock:
            if not self.is_loaded or self.circuit_data is None:
                raise RuntimeError("No circuit is loaded")
            bus_name = str(bus).strip()
            bus_names = [b.name for b in self.circuit_data.buses]
            canonical = next(
                (n for n in bus_names if n.lower() == bus_name.lower()), None
            )
            if canonical is None:
                close = difflib.get_close_matches(bus_name, bus_names, n=1)
                return {
                    "ok": False,
                    "error": f"There is no bus called '{bus_name}' in this circuit.",
                    "hint": (
                        f"Did you mean '{close[0]}'?"
                        if close
                        else "Check the bus name against the circuit's bus list."
                    ),
                }
            bus_name = canonical
            if _safe(lambda: dss.Circuit.SetActiveBus(bus_name), -1) < 0:
                return {
                    "ok": False,
                    "error": f"The engine cannot find bus '{bus_name}'.",
                    "hint": "Reload the circuit and try again.",
                }
            nodes = [int(n) for n in _safe(dss.Bus.Nodes, [])]
            needed = {"3ph": 3, "ll": 2, "llg": 2, "slg": 1}[ftype]
            if len(nodes) < needed:
                return {
                    "ok": False,
                    "error": (
                        f"Bus '{bus_name}' has {len(nodes)} phase(s); a {ftype} "
                        f"fault needs {needed}."
                    ),
                    "hint": f"Pick a bus with at least {needed} phase(s).",
                }
            faulted = nodes[:needed]

            def phase_key(phase: int) -> str:
                return "abc"[phase - 1] if 1 <= phase <= 3 else str(phase)

            fault_full = f"Fault.ai_fault_{ftype}"
            node_spec = ".".join(str(n) for n in faulted)
            # Reuse the element from an earlier run of the same fault type:
            # OpenDSS has no Delete, only Disable.
            exists = (
                _safe(lambda: dss.Circuit.SetActiveElement(fault_full), -1) >= 0
            )
            verb = "Edit" if exists else "New"
            if ftype == "ll":
                # Line-to-line: the Fault's second terminal is reconnected from
                # ground to the other phase, so the resistance sits between them.
                fault_cmd = (
                    f"{verb} {fault_full} bus1={bus_name}.{faulted[0]} "
                    f"bus2={bus_name}.{faulted[1]} phases=2 r={FAULT_RESISTANCE_OHM}"
                )
            else:
                fault_cmd = (
                    f"{verb} {fault_full} bus1={bus_name}.{node_spec} "
                    f"phases={needed} r={FAULT_RESISTANCE_OHM}"
                )
            mode_before = int(_safe(dss.Solution.Mode, 0))
            token = self.checkpoint()
            try:
                # Same mutes as the designer's fault study: nothing that
                # operates acts on a faulted network; storage aborts
                # DSS-Extensions during a fault study.
                for cls_name, all_names in (
                    ("RegControl", dss.RegControls.AllNames),
                    ("Fuse", dss.Fuses.AllNames),
                    ("Recloser", dss.Reclosers.AllNames),
                    ("Relay", dss.Relays.AllNames),
                    ("Storage", dss.Storages.AllNames),
                ):
                    for name in _safe(all_names, []):
                        dss.Text.Command(f"disable {cls_name}.{name}")

                dss.Text.Command(fault_cmd)
                if _safe(lambda: dss.Circuit.SetActiveElement(fault_full), -1) < 0:
                    raise RuntimeError("the engine refused the fault command")
                # An Edit may be re-enabling a fault an earlier run disabled.
                dss.CktElement.Enabled(True)
                terminal_buses = [str(b) for b in _safe(dss.CktElement.BusNames, [])]
                if (
                    not terminal_buses
                    or terminal_buses[0].partition(".")[0].lower() != bus_name.lower()
                ):
                    raise RuntimeError(
                        f"the fault element is not connected to bus '{bus_name}'"
                    )

                dss.Text.Command("set mode=snapshot")
                dss.Text.Command("solve")
                if not bool(_safe(dss.Solution.Converged, True)):
                    raise RuntimeError(
                        "OpenDSS did not converge on the faulted circuit"
                    )

                # Per-phase fault current: each terminal's conductors are laid
                # out as NumPhases slots holding that terminal's bus-node list
                # in order (padded with unconnected zeros), so read them from
                # BusNames; NodeOrder does not line up for a two-terminal
                # line-to-line fault. Ground nodes carry no phase current.
                dss.Circuit.SetActiveElement(fault_full)
                magang = [float(v) for v in dss.CktElement.CurrentsMagAng()]
                nph = int(dss.CktElement.NumPhases())
                current_ka: dict[str, float] = {}
                terminals = [str(b) for b in dss.CktElement.BusNames()]
                for ti, spec in enumerate(terminals):
                    parts = spec.split(".")
                    if parts[0].lower() != bus_name.lower():
                        continue
                    for k, node in enumerate(parts[1:]):
                        if k >= nph:
                            break
                        if not node.isdigit() or int(node) == 0:
                            continue
                        idx = ti * nph + k
                        if 2 * idx + 1 < len(magang):
                            current_ka[phase_key(int(node))] = round(
                                magang[2 * idx] / 1000.0, 3
                            )

                # Per-phase bus voltage during the fault.
                dss.Circuit.SetActiveBus(bus_name)
                pu = [float(v) for v in dss.Bus.puVmagAngle()]
                voltage_pu: dict[str, float] = {}
                for j, phase in enumerate(int(n) for n in dss.Bus.Nodes()):
                    voltage_pu[phase_key(phase)] = round(pu[2 * j], 4)

                return {
                    "ok": True,
                    "data": {
                        "bus": bus_name,
                        "faultType": ftype,
                        "faultResistanceOhm": FAULT_RESISTANCE_OHM,
                        "faultCurrentKa": current_ka,
                        "busVoltagePu": voltage_pu,
                        "units": {
                            "faultCurrentKa": "kA",
                            "busVoltagePu": "pu",
                            "faultResistanceOhm": "ohm",
                        },
                    },
                }
            except Exception as exc:  # noqa: BLE001
                return {
                    "ok": False,
                    "error": f"Fault study failed: {exc}",
                    "hint": "The circuit was restored to its previous state.",
                }
            finally:
                # OpenDSS cannot delete elements: disable the fault instead,
                # then restore the solve mode; revert re-solves the circuit.
                if _safe(lambda: dss.Circuit.SetActiveElement(fault_full), -1) >= 0:
                    _safe(lambda: dss.CktElement.Enabled(False), None)
                _safe(lambda: dss.Text.Command(f"set mode={mode_before}"), None)
                # Use tight solver tolerance so the post-revert solution matches
                # the pre-fault solution to 1e-9 pu. The faulted solve leaves a
                # collapsed initial guess; without tight tolerance the revert's
                # solve converges to a "loose" solution ~3.7e-7 pu off.
                _safe(lambda: dss.Solution.Convergence(1e-9), None)
                _safe(lambda: dss.Text.Command("set maxiter=10000"), None)
                self.revert(token)
                self.solve()
                self.solve()
                _safe(lambda: dss.Solution.Convergence(0.0001), None)

    def solve_timeseries(self, mode: str = "daily", step_min: int = 60,
                         hours: int = 24) -> dict[str, Any]:
        """Run a daily/yearly time-series solve under ENGINE_LOCK (G5).

        Same command sequence as core/designer/engine.py::solve_timeseries(),
        driven directly on the live engine. The circuit is checkpointed before
        and reverted plus re-solved afterwards, so it is left exactly as found.

        Returns {"ok": True, "data": {...}} shaped like the engine's
        solve_timeseries() result.
        """
        with self._lock:
            if not self.is_loaded or self.circuit_data is None:
                raise RuntimeError("No circuit is loaded")
            token = self.checkpoint()
            try:
                hours_per_pass = 24 if mode == "daily" else 8760
                total = hours_per_pass * (60 // step_min)
                dss.Text.Command(f"set mode={mode}")
                dss.Text.Command(f"set stepsize={step_min}m")
                dss.Text.Command("set number=1")
                dss.Text.Command("set hour=0 sec=0")

                # Step-driven time-series loop.
                dss.Solution.Solve()
                hour = float(dss.Solution.DblHour())
                times = [round(hour, 4)]
                total_kw = [-float(dss.Circuit.TotalPower()[0])]  # negate: source injection is negative
                loss_kw = [float(dss.Circuit.Losses()[0]) / 1000.0]
                # Per-bus voltage at every step, so callers can detect
                # violation windows (first step, last step, duration).
                bus_voltages: dict[str, list[float]] = {}
                for bus in self.circuit_data.buses:
                    dss.Circuit.SetActiveBus(bus.name)
                    mags = dss.Bus.puVmagAngle()
                    phase_mags = [float(mags[i]) for i in range(0, len(mags), 2)]
                    bus_voltages[bus.name] = [min(phase_mags)] if phase_mags else [0.0]
                for step in range(1, total):
                    dss.Solution.Solve()
                    h = float(dss.Solution.DblHour())
                    times.append(round(h, 4))
                    total_kw.append(-float(dss.Circuit.TotalPower()[0]))  # negate: source injection is negative
                    loss_kw.append(float(dss.Circuit.Losses()[0]) / 1000.0)
                    for bus in self.circuit_data.buses:
                        dss.Circuit.SetActiveBus(bus.name)
                        mags = dss.Bus.puVmagAngle()
                        phase_mags = [float(mags[i]) for i in range(0, len(mags), 2)]
                        bus_voltages[bus.name].append(min(phase_mags) if phase_mags else 0.0)

                # Per-bus min/max voltage envelopes over the whole series.
                bus_vmin: dict[str, float] = {}
                bus_vmax: dict[str, float] = {}
                for bus in self.circuit_data.buses:
                    bus_vmin[bus.name] = min(bus_voltages[bus.name])
                    bus_vmax[bus.name] = max(bus_voltages[bus.name])

                # Whole-run summary. Energy is load power × time; losses are
                # loss power × time (both in kWh). Using sum(loss_kw) for
                # energy made energy == losses at hourly steps (dt_h = 1).
                energy_kwh = round(sum(total_kw) * step_min / 60.0, 1)
                losses_kwh = round(sum(loss_kw) * step_min / 60.0, 1)
                peak_idx = total_kw.index(max(total_kw))
                peak_kw = round(total_kw[peak_idx], 1)
                peak_hour = round(times[peak_idx], 2)
                # Profiles are hourly (S12). A step smaller than 60 min means the
                # per-hour multipliers were interpolated between hourly knots; flag
                # it so callers and reports can say so.
                interpolated = step_min != 60
                min_vpu = None
                min_v_value = float("inf")
                min_v_bus = None
                min_v_hour = times[0]
                max_vpu = None
                max_v_value = float("-inf")
                max_v_bus = None
                max_v_hour = times[0]
                for bus in self.circuit_data.buses:
                    if bus_vmin[bus.name] < min_v_value:
                        min_v_value = bus_vmin[bus.name]
                        min_v_bus = bus.name
                        min_v_hour = times[0]
                    if bus_vmax[bus.name] > max_v_value:
                        max_v_value = bus_vmax[bus.name]
                        max_v_bus = bus.name
                        max_v_hour = times[0]
                vmin_rec = (
                    {"bus": min_v_bus, "hour": min_v_hour, "value": min_v_value}
                    if min_v_bus
                    else None
                )
                vmax_rec = (
                    {"bus": max_v_bus, "hour": max_v_hour, "value": max_v_value}
                    if max_v_bus
                    else None
                )

                return {
                    "ok": True,
                    "data": {
                        "steps": total,
                        "time": times,
                        "totals": {"kw": total_kw, "lossKw": loss_kw},
                        "buses": {
                            bus.name: {
                                "vmin": bus_vmin[bus.name],
                                "vmax": bus_vmax[bus.name],
                            }
                            for bus in self.circuit_data.buses
                        },
                        "bus_voltages": bus_voltages,
                        "summary": {
                            "energyKwh": energy_kwh,
                            "lossesKwh": losses_kwh,
                            "peakKw": peak_kw,
                            "peakHour": peak_hour,
                            "minVpu": vmin_rec,
                            "maxVpu": vmax_rec,
                        },
                        "interpolated": interpolated,
                        "interpolated_note": (
                            "hourly profile interpolated to "
                            f"{step_min}-minute steps"
                            if interpolated
                            else None
                        ),
                        "nonConvergedSteps": [],
                        "issues": [],
                    },
                }
            except Exception as exc:  # noqa: BLE001
                return {"ok": False, "error": str(exc)}
            finally:
                self.revert(token)

            raise

    # --- compile from text (docs/CHECKLIST.md step 3) -------------------------

    def compile_script(self, text: str) -> CompileResult:
        """Compile a script STRING into the engine, in memory, with no file involved.

        Line by line through ``dss.Text.Command``, which is exactly how OpenDSS reads a file, so
        ``~`` continuation lines work (measured on the pinned demo: identical results with and
        without a file, and dropping the ``~`` line changes the source-bus voltage). Nothing is
        written to disk and the working directory is never changed - there is no file to change
        into.

        On the first OpenDSS error the feed stops, the engine is cleared again and the session is
        emptied, so the state after a failure is always "no circuit loaded" plus one message.
        Only errors this feed itself produces count: anything an earlier operation left unread is
        consumed first, because ``Error.Description()`` is clear-on-read and a leftover message
        would otherwise fail a script whose own commands all succeeded.
        """
        with self._lock:
            dss.Basic.ClearAll()
            dss.Basic.AllowChangeDir(True)
            dss.Error.UseExceptions(False)
            # Consume any error an EARLIER operation left unread before looking
            # for one of our own: `Error.Description()` is clear-on-read, so a
            # pending message from another file would otherwise be read after
            # this script's first command and fail a compile whose own commands
            # all succeeded (`core/loader.py::drain_engine_error` has the
            # measurements). From here on, every read is this script's own.
            drain_engine_error()
            error = ""
            for line in text.splitlines():
                dss.Text.Command(line)
                description = drain_engine_error()
                if description.strip():
                    error = " ".join(description.split())
                    break
            if error:
                dss.Basic.ClearAll()
                self.circuit_data = None
                self.dss_path = None
                self._base_dss_path = None
                self.resolved_coordinates = {}
                self.warnings = []
                self.errors = [error]
                return CompileResult(ok=False, errors=[error], warnings=[], data=None,
                                     source="<script>")
            warnings = self._adopt_engine_snapshot()
            return CompileResult(ok=True, errors=[], warnings=warnings,
                                 data=self.circuit_data, source="<script>")

    def compile_project(self, project: CircuitProject) -> CompileResult:
        """Validate, then emit, then compile - the single path the GUI will use later.

        Validation comes first and nothing is compiled when it reports an error, so a broken
        drawing cannot disturb the circuit the user already has loaded: the engine is not touched
        at all and the issues travel in the returned CompileResult. Warnings are reported but
        never block the compile.
        """
        with self._lock:
            issues = validate(project)
            rendered = [_render_issue(issue) for issue in issues]
            errors = [line for issue, line in zip(issues, rendered)
                      if issue.severity == SEVERITY_ERROR]
            warnings = [line for issue, line in zip(issues, rendered)
                        if issue.severity != SEVERITY_ERROR]
            if errors:
                return CompileResult(ok=False, errors=errors, warnings=warnings, data=None,
                                     source=f"project {project.name!r}")
            result = self.compile_script(emit_script(project))
            return CompileResult(ok=result.ok, errors=result.errors,
                                 warnings=warnings + result.warnings, data=result.data,
                                 source=f"project {project.name!r}")

    def _adopt_engine_snapshot(self) -> list[str]:
        """Snapshot the live engine exactly as load_path does, for the text-compile path."""
        data = refresh_from_engine(CircuitData())
        if not data.elements:
            data.load_warnings = [
                "No elements were loaded from the compiled text. The script may be incomplete "
                "(missing redirect/coordinates), so the diagram will be empty."
            ]
        self.circuit_data = data
        self.resolved_coordinates = resolve_coordinates(data, Path.cwd(), dss_path=None)
        self.dss_path = None
        self._base_dss_path = None
        self.warnings = list(data.load_warnings)
        self.errors = []
        return list(data.load_warnings)
