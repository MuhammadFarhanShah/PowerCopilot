"""
core/loader.py — Generic OpenDSS circuit loader.

Loads any .dss file, extracts ALL elements and their properties,
and returns structured CircuitData. No Qt imports.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import opendssdirect as dss

from core.models import (
    BusInfo,
    CircuitData,
    ElementInfo,
)
from core.units import LENGTH_UNITS, CONN_NAMES, get_length_unit_name, length_to_meters


def _safe(func, default=None):
    try:
        return func()
    except Exception:
        return default


def drain_engine_error() -> str:
    """Read — and so CONSUME — any engine error an earlier call left unread.

    `dss.Error.Description()` is the message of the last error, and reading it
    is what clears it: the same call twice returns the message, then `""`
    (measured; `dss.Error.Number()` behaves the same way, returning the code and
    resetting itself to zero). Neither `dss.Text.Command("clear")` nor
    `dss.Basic.ClearAll()`, and no command that SUCCEEDED, resets either of them.

    So an error nobody read stays pending, and the next piece of code to check
    the engine sees it - which is how a compile whose own every command
    succeeded failed with a message belonging to a different file on a
    different line, and the owner could not compile or solve anything they had
    drawn while files from `circuits/` (which never make the engine error)
    worked every time.

    The discipline this helper exists to enforce: an operation that CHECKS for
    an error drains first and reads after its own work, so what it reports is
    always its own. Returns the pending description, `""` when there was none.
    """
    description = _safe(dss.Error.Description, "") or ""
    _safe(dss.Error.Number, 0)
    return description


def _get_property_values(class_name: str, inst_name: str) -> dict[str, str]:
    """Get all property name=value pairs for an element via CktElement API.

    Uses CktElement.AllPropertyNames() and the Text query result to get
    values reliably.
    """
    props = {}
    elem_full = f"{class_name}.{inst_name}"

    dss.Circuit.SetActiveElement(elem_full)
    prop_names = _safe(dss.CktElement.AllPropertyNames, [])

    for prop_name in prop_names:
        try:
            dss.Text.Command(f"? {elem_full}.{prop_name}")
            val = _safe(dss.Text.Result, "")
            props[prop_name] = str(val).strip() if val else ""
        except Exception:
            props[prop_name] = ""

    return props


def _parse_bus_phases(bus_name: str) -> list[str]:
    parts = str(bus_name).split(".")
    if len(parts) >= 2:
        return list(parts[1:])
    return []


def _strip_phase_suffix(bus_name: str) -> str:
    return bus_name.split(".")[0]


#: Commands whose arguments are other files OpenDSS must be able to find.
_EXTERNAL_FILE_PATTERN = re.compile(
    r'^\s*(redirect|compile|buscoords|buscoordsfile)\s+"?([^"\s]+)"?\s*$',
    re.IGNORECASE | re.MULTILINE,
)


def check_external_references(dss_path: str | Path) -> list[str]:
    """Return warnings for ``redirect``/``BusCoords`` targets that are missing.

    A missing redirect or coordinate file makes an otherwise valid circuit load
    as an empty grid with a "did not converge" status, which is very confusing.
    Callers should surface these strings to the user.
    """
    dss_path = Path(dss_path)
    warnings: list[str] = []
    if not dss_path.exists():
        return [f"Circuit file not found: {dss_path}"]

    try:
        text = dss_path.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        return [f"Could not read {dss_path.name}: {exc}"]

    base_dir = dss_path.parent
    for match in _EXTERNAL_FILE_PATTERN.finditer(text):
        command = match.group(1).lower()
        target = match.group(2).strip().strip('"')
        if target.lower().startswith(("http:", "https:")):
            continue
        candidate = Path(target)
        if not candidate.is_absolute():
            candidate = base_dir / candidate
        if not candidate.exists():
            kind = "line-code/library file" if command == "redirect" else "bus coordinate file"
            warnings.append(
                f"{dss_path.name} refers to the missing {kind} '{target}'. "
                f"Open a circuit file that contains everything, or copy "
                f"'{target}' next to {dss_path.name}."
            )
    return warnings


def refresh_from_engine(data: CircuitData) -> CircuitData:
    """Re-extract buses, solution, elements and definitions from the LIVE engine.

    Reads the current OpenDSS in-memory state only: no compile, no file
    access, so in-memory edits (regulator taps, added reactors, capacitor
    changes) show up in the returned snapshot while the .dss on disk stays
    untouched. This is the single implementation of "snapshot from engine" -
    load_circuit() calls it after compiling, and
    CircuitSession.refresh_snapshot() calls it after a mutation.
    """
    extract_solution_data(data)
    data.elements = _extract_all_elements()
    data.definitions = _extract_definitions()
    data.classes_found = sorted(set(e.class_name for e in data.elements))
    data.property_errors = []
    return data


def load_circuit(dss_path: str | Path, solve: bool = False) -> CircuitData:
    """Load an OpenDSS circuit file.

    Args:
        dss_path: Path to the .dss file. Can be any circuit.
        solve: If True, run the power flow solver after loading.

    Returns:
        CircuitData with all elements, buses, and solution info. Load problems
        are reported through ``CircuitData.load_warnings``.
    """
    dss_path = str(Path(dss_path).resolve())
    dss_dir = str(Path(dss_path).parent)

    warnings: list[str] = check_external_references(dss_path)

    import os
    saved_cwd = os.getcwd()
    try:
        os.chdir(dss_dir)
        dss.Basic.ClearAll()
        dss.Basic.AllowChangeDir(True)
        dss.Error.UseExceptions(False)
        # Anything an earlier call left unread belongs to that call, not to this
        # file; consume it so the read below reports only THIS compile's error.
        drain_engine_error()
        dss.Text.Command(f'compile "{dss_path}"')

        compile_error = drain_engine_error()
        if compile_error:
            warnings.append(f"OpenDSS reported: {compile_error}")

        if solve:
            if not dss.Solution.Converged():
                dss.Text.Command("Set MaxIter=10000")
            try:
                dss.Solution.Solve()
            except Exception:
                pass

        data = refresh_from_engine(CircuitData())
        if not data.elements:
            warnings.append(
                f"No elements were loaded from {Path(dss_path).name}. "
                "The file may be incomplete (missing redirect/coordinates), "
                "so the diagram will be empty."
            )
        data.load_warnings = warnings
    finally:
        os.chdir(saved_cwd)

    return data


def extract_solution_data(circuit_data: CircuitData | None = None) -> tuple[list[BusInfo], dict[str, Any]]:
    """Extract current bus voltages and solution info from OpenDSS engine.

    If circuit_data is provided, updates circuit_data.buses and circuit_data.solution in place.
    Returns (buses, solution).
    """
    buses = _extract_buses()
    solution = _extract_solution()
    solution["elements"] = _extract_element_results()
    if circuit_data is not None:
        circuit_data.buses = buses
        circuit_data.solution = solution
    return buses, solution


def _extract_element_results() -> dict:
    """Per-element kW, kvar and losses, keyed by full element name.

    This did not exist. `extract_solution_data` only ever read bus voltages and the
    system-wide totals, so there was no element-level result anywhere in the program -
    which is why the export's element table printed 0.0 down both columns while the
    totals below it were correct. A `getattr(element, "kw", 0.0)` against an
    `ElementInfo`, which has no such attribute, produces exactly that: zeros that look
    like data.

    `CktElement.Powers()` returns kW/kvar per conductor per terminal. Summing the even
    entries of each terminal's slice gives that terminal's kW. Terminal 1 is power
    INTO the element; the rest are power out, so `in - sum(out)` is the loss. A
    one-terminal element (a load) has no output and therefore no loss, which is right:
    the loss lives in the lines and transformers upstream of it.
    """
    results: dict[str, dict] = {}
    try:
        names = dss.Circuit.AllElementNames()
    except Exception:
        return results
    for name in names:
        try:
            dss.Circuit.SetActiveElement(name)
            # These are METHODS on ICktElement, not properties. Passing the bound
            # method itself to _safe returned the method, not a value, and every
            # element silently came out zero - the same symptom as the missing
            # attribute, from a completely different cause.
            phases = int(dss.CktElement.NumPhases()) or 3
            terminals = int(dss.CktElement.NumTerminals()) or 1
            powers = [float(p) for p in (dss.CktElement.Powers() or [])]
        except Exception:
            continue
        if not powers:
            continue
        per_terminal: list[float] = []
        per_terminal_var: list[float] = []
        for t in range(terminals):
            chunk = powers[t * 2 * phases:(t + 1) * 2 * phases]
            per_terminal.append(sum(chunk[0::2]))
            per_terminal_var.append(sum(chunk[1::2]))
        kw = abs(per_terminal[0]) if per_terminal else 0.0
        kvar = abs(per_terminal_var[0]) if per_terminal_var else 0.0
        # NO per-element loss. Summing terminal powers yields a plausible-looking number
        # that does not reconcile: 4909 kW summed across the 13-bus against a true system
        # loss of 112.4 kW, because each transformer winding reports its own
        # through-power and the sum is not its iron-and-copper loss. A wrong number that
        # looks like data is worse than an absent one, so the key is omitted and the
        # export prints the system loss once, from what the engine reports.
        results[str(name)] = {"kw": kw, "kvar": kvar}
    return results


class _ElementTerminals:
    """One element's terminals, read once.

    The bus results need every element's terminal currents, and the engine
    hands them out one element at a time. Reading them per bus would call the
    engine once per (bus, element) pair - sixteen times over on the IEEE-13 -
    so they are read here, once, and the bus loop scans the list.

    `conductors` is how many conductors each terminal has, which is NOT always
    the element's phase count: a wye winding adds a neutral, a delta one does
    not, and a one-phase delta between two nodes has two conductors and one
    phase. The engine's flat arrays are laid out terminal by terminal with
    that many conductors each, so the count is what turns a flat array back
    into "this conductor, on that node".
    """

    __slots__ = ("name", "is_load", "bus_specs", "nphases", "conductors",
                 "powers", "currents")

    def __init__(self, name, is_load, bus_specs, nphases, conductors, powers, currents):
        self.name = name
        self.is_load = is_load
        self.bus_specs = bus_specs
        self.nphases = nphases
        self.conductors = conductors
        self.powers = powers
        self.currents = currents

    def terminal_nodes(self, index: int) -> list[int]:
        """The bus nodes this terminal's conductors sit on, in conductor order.

        A bus spec reads "bus.3.2" when the terminal connects to node 3 first
        and node 2 second, so the order in the spec is the order the
        conductors come back in. A spec with no node list at all ("bus")
        connects to nodes 1..n.
        """
        parts = str(self.bus_specs[index]).split(".")
        nodes = []
        for part in parts[1:]:
            try:
                nodes.append(int(float(part)))
            except Exception:
                pass
        if not nodes:
            return list(range(1, self.nphases + 1))
        return nodes


def _element_terminals() -> list[_ElementTerminals]:
    """Every element's terminals, with its solved powers and currents."""
    out: list[_ElementTerminals] = []
    for name in dss.Circuit.AllElementNames():
        try:
            dss.Circuit.SetActiveElement(name)
            specs = [str(b) for b in _safe(dss.CktElement.BusNames, [])]
            nphases = int(_safe(dss.CktElement.NumPhases, 0) or 0)
            currents = [float(c) for c in _safe(dss.CktElement.Currents, [])]
            powers = [float(p) for p in _safe(dss.CktElement.Powers, [])]
        except Exception:
            continue
        conductors = 0
        if specs and nphases > 0 and len(currents) >= 2 * len(specs):
            conductors = len(currents) // (2 * len(specs))
        out.append(_ElementTerminals(
            name=name,
            is_load=str(name).lower().startswith("load."),
            bus_specs=specs,
            nphases=nphases,
            conductors=conductors,
            powers=powers,
            currents=currents,
        ))
    return out


def _extract_buses() -> list[BusInfo]:
    """Extract all buses with coordinates and voltage results."""
    bus_names = dss.Circuit.AllBusNames()
    elements = _element_terminals()
    buses = []

    for bus_name in bus_names:
        dss.Circuit.SetActiveBus(bus_name)
        x = _safe(dss.Bus.X, 0.0)
        y = _safe(dss.Bus.Y, 0.0)
        coord_def = bool(_safe(dss.Bus.Coorddefined, False))
        kv_base = _safe(dss.Bus.kVBase, 0)
        num_nodes = _safe(dss.Bus.NumNodes, 0)
        nodes = _safe(dss.Bus.Nodes, [])
        nodes = [int(n) for n in nodes] if nodes else []

        v_mag_angle = _safe(dss.Bus.puVmagAngle, [])
        # The voltage of every bus node, with its angle. `puVmagAngle` pairs
        # magnitude and angle per node, so the two are read together: a node
        # whose magnitude is zero (no solution for it) is left out of BOTH
        # lists, and `phase_nodes` says which node each entry belongs to.
        node_ids = list(nodes) or list(range(1, len(v_mag_angle) // 2 + 1))
        v_pu_per_phase: list[float] = []
        v_angle_per_phase: list[float] = []
        phase_nodes: list[int] = []
        for j, node in enumerate(node_ids):
            if 2 * j + 1 >= len(v_mag_angle):
                break
            magnitude = float(v_mag_angle[2 * j])
            if not magnitude:
                continue
            v_pu_per_phase.append(magnitude)
            v_angle_per_phase.append(float(v_mag_angle[2 * j + 1]))
            phase_nodes.append(node)

        v_pu_avg = sum(v_pu_per_phase) / len(v_pu_per_phase) if v_pu_per_phase else 0.0
        v_pu_worst = max(v_pu_per_phase, key=lambda v: abs(v - 1.0)) if v_pu_per_phase else v_pu_avg

        # The angle of the first node (the reference), in degrees. The badge
        # shows the angle of every node next to its voltage; this is the one
        # that is 0.0 at the slack by construction, and the one the older
        # single-number readout used.
        v_angle_deg = v_angle_per_phase[0] if v_angle_per_phase else 0.0

        # Bus load = the power CONSUMED by the Load elements attached to it.
        #
        # This is NOT net injection, and the difference is exactly the bug the owner
        # reported: summing every element's terminal power at a bus gives the net
        # flow, which is zero at every junction bus (632, 680, 684, 670, 671...).
        # A junction bus has lines in and lines out whose powers cancel, so the
        # badge read 0 kW / 0 kvar on buses that clearly carry load downstream.
        #
        # "Connected load" is the load the bus supplies: the consumed power of the
        # Load elements whose first bus is this one. It is what the .dss declares
        # (Load.671 kW=1155 kvar=660, Load.634a/b/c = 400/290, ...) and what a
        # reader expects to see, so it is checkable against the source. A junction
        # bus with no Load element correctly shows 0.
        #
        # Everything below is per BUS NODE, because that is the level the engine
        # reports at: a load on "634.1" is on node 1, one on "634.2" on node 2, and
        # a delta load on "646.2.3" is on nodes 2 and 3. Keying by node is what
        # keeps the phases apart on a bus whose phases are not alike.
        load_kw: dict[int, float] = {}
        load_kvar: dict[int, float] = {}
        load_current: dict[int, complex] = {}
        bus_current: dict[int, float] = {}
        for element in elements:
            for t, spec in enumerate(element.bus_specs):
                if str(spec).split(".")[0] != bus_name:
                    continue
                if element.conductors <= 0:
                    continue
                term_nodes = element.terminal_nodes(t)
                for c, node in enumerate(term_nodes[:element.conductors]):
                    # Node 0 is a neutral and nodes above 3 are not a phase of
                    # this bus, so neither is a column in the readout.
                    if node < 1 or node > 3:
                        continue
                    idx = 2 * (t * element.conductors + c)
                    if idx + 1 >= len(element.currents):
                        break
                    current = complex(element.currents[idx], element.currents[idx + 1])
                    magnitude = abs(current)
                    # The bus current is the LARGEST current in that conductor:
                    # the feeder passes through the bus and the load hangs off
                    # it, and only one of them is the bigger flow.
                    if magnitude > bus_current.get(node, 0.0):
                        bus_current[node] = magnitude
                    if not element.is_load:
                        continue
                    # Powers() reports power INTO the element, and for a Load
                    # that is the power it consumes: positive, already in the
                    # right direction for "what this bus supplies".
                    if idx + 1 < len(element.powers):
                        load_kw[node] = load_kw.get(node, 0.0) + element.powers[idx]
                        load_kvar[node] = load_kvar.get(node, 0.0) + element.powers[idx + 1]
                    # The load's current in that conductor. Two loads on the same
                    # node add as phasors, so they are summed before the
                    # magnitude is taken.
                    load_current[node] = load_current.get(node, 0j) + current

        kw_inj = sum(load_kw.values())
        kvar_inj = sum(load_kvar.values())

        buses.append(BusInfo(
            name=bus_name,
            x=x, y=y,
            coorddefined=coord_def,
            kv_base=kv_base,
            num_nodes=num_nodes,
            nodes=nodes,
            voltage_pu_per_phase=v_pu_per_phase,
            voltage_angle_per_phase=v_angle_per_phase,
            phase_nodes=phase_nodes,
            voltage_pu_avg=v_pu_avg,
            voltage_pu_worst=v_pu_worst,
            voltage_angle_deg=v_angle_deg,
            is_estimated=not coord_def,
            kw=kw_inj,
            kvar=kvar_inj,
            kw_per_phase=[load_kw.get(node, 0.0) for node in phase_nodes],
            kvar_per_phase=[load_kvar.get(node, 0.0) for node in phase_nodes],
            bus_current_mag_per_phase=[bus_current.get(node, 0.0) for node in phase_nodes],
            load_current_mag_per_phase=[abs(load_current.get(node, 0j)) for node in phase_nodes],
        ))

    return buses


def _extract_all_elements() -> list[ElementInfo]:
    """Extract ALL elements from the circuit using circuit.AllElementNames()."""
    elements = []
    all_names = dss.Circuit.AllElementNames()

    for elem_name in all_names:
        if "." not in elem_name:
            continue

        parts = elem_name.split(".")
        class_name = parts[0]
        inst_name = parts[1]

        dss.Circuit.SetActiveElement(elem_name)
        buses = _safe(dss.CktElement.BusNames, [])
        bus1 = buses[0] if buses else ""
        bus2 = buses[1] if len(buses) > 1 else bus1

        phases_elem = _safe(dss.CktElement.NumPhases, 3) if hasattr(dss.CktElement, "NumPhases") else 3

        props = _get_property_values(class_name, inst_name)

        if class_name == "Line":
            is_switch = props.get("Switch", "").lower() in ("yes", "true", "1")
            if is_switch:
                terminals = _safe(dss.CktElement.NumTerminals, 1)
                is_open = False
                for t in range(1, terminals + 1):
                    if _safe(lambda t=t: dss.CktElement.IsOpen(t, 1), False):
                        is_open = True
                        break
                props["is_open"] = str(is_open)

        elem = ElementInfo(
            class_name=class_name,
            name=inst_name,
            full_name=elem_name,
            buses=buses,
            bus1=bus1,
            bus2=bus2,
            phases=phases_elem,
            properties=props,
        )

        elements.append(elem)

    return elements


def _extract_definitions() -> dict[str, list[ElementInfo]]:
    """Extract definition objects (LineCode, LoadShape, etc.) not in AllElementNames."""
    definitions: dict[str, list[ElementInfo]] = {}

    dss_classes = [
        ("LineCode", dss.LineCodes, ["r1", "x1", "r0", "x0", "units", "nphases"]),
        ("LoadShape", dss.LoadShape, ["npts", "interval", "pmult"]),
    ]

    for cls_name, dss_obj, _props in dss_classes:
        try:
            count = _safe(dss_obj.Count, 0)
            names = _safe(dss_obj.AllNames, [])
            items = []
            for inst_name in names:
                try:
                    dss_obj.Name(inst_name)
                except Exception:
                    pass
                items.append(ElementInfo(
                    class_name=cls_name,
                    name=inst_name,
                    full_name=f"{cls_name}.{inst_name}",
                    buses=[],
                    bus1="",
                    bus2="",
                    phases=3,
                    properties={},
                ))
            if items:
                definitions[cls_name] = items
        except Exception:
            pass

    return definitions


def _extract_solution() -> dict[str, Any]:
    conv = dss.Solution.Converged()
    total_power = dss.Circuit.TotalPower()
    losses = dss.Circuit.Losses()

    total_load_kw = 0
    total_load_kvar = 0
    c = dss.Loads.First()
    while c:
        total_load_kw += _safe(dss.Loads.kW, 0)
        total_load_kvar += _safe(dss.Loads.kvar, 0)
        c = dss.Loads.Next()

    return {
        "converged": bool(conv),
        "source_power_kw": -total_power[0] if len(total_power) > 0 else 0,
        "source_power_kvar": -total_power[1] if len(total_power) > 1 else 0,
        "total_load_kw": total_load_kw,
        "total_load_kvar": total_load_kvar,
        "losses_kw": (losses[0] / 1000.0) if len(losses) > 0 else 0,
        "losses_kvar": (losses[1] / 1000.0) if len(losses) > 1 else 0,
        "num_buses": dss.Circuit.NumBuses(),
        "num_nodes": dss.Circuit.NumNodes(),
        "load_count": dss.Loads.Count(),
        "line_count": dss.Lines.Count(),
        "transformer_count": dss.Transformers.Count(),
        "capacitor_count": dss.Capacitors.Count(),
        "regcontrol_count": dss.RegControls.Count(),
        "vsource_count": dss.Vsources.Count(),
        "linecode_count": dss.LineCodes.Count(),
    }
