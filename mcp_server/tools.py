"""MCP tool implementations for OpenDSS circuit operations."""
from __future__ import annotations

import json
import logging
import math
import os
from dataclasses import asdict
from pathlib import Path
from typing import Any, Callable

from core.models import V_VIOLATION_HIGH, V_VIOLATION_LOW
from core.session import CircuitSession
from core.skills import overvoltage_mitigation as overvoltage_skill
from core.skills import get_registry
from core.skills import run_skill as _run_skill_execution
from core.skills import skill_report_to_model_facing
from core.skills.context import SkillContext
from mcp_server.envelope import make_envelope

logger = logging.getLogger(__name__)


def get_allowed_root() -> Path:
    """Return the allowed circuits directory root."""
    env_root = os.environ.get("CIRCUIT_ALLOWED_ROOT")
    if env_root:
        return Path(env_root).resolve()
    return (Path(__file__).resolve().parent.parent / "circuits").resolve()


def resolve_and_validate_circuit_path(
    circuit_name: str,
    allowed_root: Path | None = None,
) -> tuple[Path | None, dict[str, Any] | None]:
    """Resolve and validate that circuit_name is within allowed_root and exists.

    Returns (resolved_path, None) on success, or (None, error_envelope) on failure.
    """
    if allowed_root is None:
        allowed_root = get_allowed_root()

    if not circuit_name or not circuit_name.strip():
        return None, make_envelope(
            ok=False,
            error="Circuit name or path cannot be empty.",
            hint="Specify a valid .dss file inside the circuits directory.",
        )

    p = Path(circuit_name.strip())
    project_root = allowed_root.parent

    # Determine candidate path
    if p.is_absolute():
        candidate = p.resolve()
    elif (allowed_root / p).exists():
        candidate = (allowed_root / p).resolve()
    elif (project_root / p).exists():
        candidate = (project_root / p).resolve()
    else:
        # Preserve directory segments for non-existent path containment checking
        if len(p.parts) > 0 and p.parts[0] == "circuits":
            candidate = (project_root / p).resolve()
        else:
            candidate = (allowed_root / p).resolve()

    # 1. Require result to be inside allowed root
    try:
        is_inside = candidate.is_relative_to(allowed_root) and candidate != allowed_root
    except ValueError:
        is_inside = False

    if not is_inside:
        return None, make_envelope(
            ok=False,
            error=f"Access denied: path '{circuit_name}' resolves outside the allowed root directory.",
            hint=f"Circuit files must reside within '{allowed_root}'.",
        )

    # 2. Require .dss extension
    if candidate.suffix.lower() != ".dss":
        return None, make_envelope(
            ok=False,
            error=f"Invalid file extension: '{candidate.name}' is not a .dss file.",
            hint="OpenDSS circuits require a '.dss' file extension.",
        )

    # 3. Require existing file
    if not candidate.is_file():
        return None, make_envelope(
            ok=False,
            error=f"File not found: '{circuit_name}'.",
            hint=(
                f"Ensure the file exists inside '{allowed_root}'. "
                "Example: '13Bus/IEEE13Nodeckt.dss'."
            ),
        )

    return candidate, None


def load_circuit(session: CircuitSession, circuit_name: str) -> dict[str, Any]:
    """Load an OpenDSS circuit file through the circuit session."""
    resolved_path, err_env = resolve_and_validate_circuit_path(circuit_name)
    if err_env is not None:
        return err_env

    try:
        data = session.load_path(resolved_path, solve=False)
    except Exception as e:
        logger.error("Error loading circuit %s: %s", resolved_path, e)
        return make_envelope(
            ok=False,
            error=f"Failed to load circuit: {e}",
            hint="Verify that the circuit file is a valid OpenDSS script.",
        )

    # Read real state from session
    dss_path = session.dss_path or str(resolved_path)
    circ_name = Path(dss_path).name
    bus_count = len(data.buses) if data and data.buses else 0
    element_count = len(data.elements) if data and data.elements else 0
    is_solved = session.is_solved

    result_data = {
        "circuit_name": circ_name,
        "bus_count": bus_count,
        "element_count": element_count,
        "is_solved": is_solved,
    }

    if is_solved:
        hint = (
            "Circuit loaded and already converged. Call 'solve_powerflow' "
            "to re-solve or 'get_all_bus_voltages' to inspect voltages."
        )
    else:
        hint = "Circuit loaded. Call 'solve_powerflow' next to compute voltages."

    return make_envelope(ok=True, data=result_data, hint=hint)


def solve_powerflow(session: CircuitSession) -> dict[str, Any]:
    """Execute power flow solution on the currently loaded circuit."""
    try:
        res = session.solve()
    except RuntimeError as e:
        return make_envelope(
            ok=False,
            error=str(e),
            hint="Call load_circuit first.",
        )
    except Exception as e:
        logger.error("Error solving circuit: %s", e)
        return make_envelope(
            ok=False,
            error=f"Power flow execution failed: {e}",
            hint="Check the circuit definition, then reload and re-solve.",
        )

    converged = bool(res.get("converged", False))
    iterations = res.get("iterations", 0)

    if not converged:
        return make_envelope(
            ok=False,
            data={"iterations": iterations},
            error="Power flow did not converge",
            hint="Check circuit parameters, load definitions, or solver settings, then re-solve.",
        )

    return make_envelope(
        ok=True,
        data={
            "converged": True,
            "iterations": iterations,
            "total_load_kw": res.get("total_load_kw", 0.0),
            "losses_kw": res.get("losses_kw", 0.0),
        },
        units={
            "total_load_kw": "kilowatts",
            "losses_kw": "kilowatts",
        },
        hint="Power flow converged. Call 'get_all_bus_voltages' to inspect bus voltages.",
    )


def get_all_bus_voltages(
    session: CircuitSession,
    max_buses: int = 50,
) -> dict[str, Any]:
    """Read per-unit voltage summary and all bus voltages with violation checks."""
    if not session.is_loaded:
        return make_envelope(
            ok=False,
            error="No circuit is loaded",
            hint="Call load_circuit first.",
        )
    if not session.is_solved:
        return make_envelope(
            ok=False,
            error="Circuit has not been solved yet",
            hint="Call solve_powerflow first.",
        )

    try:
        data = session.get_compact_voltages(max_buses=max_buses)
    except Exception as e:
        logger.error("Error reading bus voltages: %s", e)
        return make_envelope(
            ok=False,
            error=f"Failed to read bus voltages: {e}",
            hint="Call solve_powerflow first.",
        )

    return make_envelope(
        ok=True,
        data=data,
        units={
            "voltages": "per unit",
            "limits": f"{V_VIOLATION_LOW} to {V_VIOLATION_HIGH} pu",
        },
        hint=None,
    )


def load_solve_getvoltages(
    session: CircuitSession,
    circuit_name: str = "",
    max_buses: int = 50,
) -> dict[str, Any]:
    """Load a circuit, solve power flow, and return compact bus voltages in one call.

    circuit_name is optional (5g): when omitted and a circuit is already loaded,
    the load stage is skipped and the loaded circuit is re-solved (reloaded=False,
    the same reuse path load_and_solve already implements for a matching name).
    When omitted with nothing loaded, the caller gets an actionable error rather
    than a guess. This mirrors solve_powerflow and get_all_bus_voltages, which
    have always operated implicitly on whatever the session has loaded.
    """
    if not circuit_name or not circuit_name.strip():
        # Omitted name: reuse the session's circuit if there is one.
        if not session.is_loaded:
            return make_envelope(
                ok=False,
                data={"stage_reached": "load", "reloaded": False},
                error="No circuit is currently loaded.",
                hint=(
                    "Call load_solve_getvoltages with circuit_name (a .dss path under the "
                    "circuits directory), or ask the user which circuit to open. Do not "
                    "answer circuit questions generically."
                ),
            )
        resolved_path = Path(session.dss_path) if session.dss_path else None
    else:
        resolved_path, err_env = resolve_and_validate_circuit_path(circuit_name)
        if err_env is not None:
            err_env["data"] = {
                "stage_reached": "load",
                "reloaded": False,
            }
            return err_env

    try:
        reloaded, res = session.load_and_solve(resolved_path, max_buses=max_buses)
    except Exception as e:
        logger.error("Error executing load_solve_getvoltages for %s: %s", resolved_path, e)
        return make_envelope(
            ok=False,
            data={
                "stage_reached": "load",
                "reloaded": False,
            },
            error=f"Failed to load circuit: {e}",
            hint="Verify that the circuit file is a valid OpenDSS script.",
        )

    converged = bool(res.get("converged", False))
    circ_name = res.get("circuit_name") or (
        Path(resolved_path).name if resolved_path else "current drawing"
    )
    iterations = res.get("iterations", 0)

    if not converged:
        hint_action = "Loaded new circuit" if reloaded else "Reused already-loaded circuit"
        hint = (
            f"{hint_action} '{circ_name}', but power flow did not converge after "
            f"{iterations} iterations. Check circuit parameters, load definitions, "
            "or solver settings, then re-solve."
        )
        return make_envelope(
            ok=False,
            data=res,
            units={
                "total_load_kw": "kilowatts",
                "losses_kw": "kilowatts",
            },
            error="Power flow did not converge",
            hint=hint,
        )

    if "error" in res:
        err_msg = res.pop("error")
        return make_envelope(
            ok=False,
            data=res,
            units={
                "total_load_kw": "kilowatts",
                "losses_kw": "kilowatts",
            },
            error=err_msg,
            hint="Circuit is loaded and converged. You can call get_all_bus_voltages directly to inspect bus voltages.",
        )

    hint_action = "Loaded new circuit" if reloaded else "Reused already-loaded circuit"
    hint_desc = (
        f"{hint_action} '{circ_name}', power flow solved"
        if reloaded
        else f"{hint_action} '{circ_name}' (prior modifications preserved), power flow re-solved"
    )
    hint = f"{hint_desc} (converged in {iterations} iterations), and bus voltages retrieved."

    return make_envelope(
        ok=True,
        data=res,
        units={
            "total_load_kw": "kilowatts",
            "losses_kw": "kilowatts",
            "voltages": "per unit",
            "limits": f"{V_VIOLATION_LOW} to {V_VIOLATION_HIGH} pu",
        },
        hint=hint,
    )


def mitigate_overvoltage(
    session: CircuitSession,
    target_bus: str = "",
    apply: bool = True,
) -> dict[str, Any]:
    """Fix one overvoltage bus with the smallest safe change.

    The engineering lives in core.skills.overvoltage_mitigation (one
    implementation, AGENTS.md rule 1); this wrapper only checks ordering
    preconditions and maps the skill's status onto a response envelope.
    """
    if not session.is_loaded:
        return make_envelope(
            ok=False,
            error="No circuit is loaded",
            hint="Call load_circuit first.",
        )
    if not session.is_solved:
        return make_envelope(
            ok=False,
            error="Circuit has not been solved yet",
            hint="Call solve_powerflow first.",
        )

    try:
        result = overvoltage_skill.mitigate_overvoltage(
            session, target_bus=target_bus.strip() or None, apply=apply)
    except Exception as e:
        logger.error("Error mitigating overvoltage: %s", e)
        return make_envelope(
            ok=False,
            error=f"Overvoltage mitigation failed: {e}",
            hint="Reload the circuit, solve it again, then retry.",
        )

    status = result.get("status")
    request_error = result.get("request_error")
    ok = request_error is None and status != overvoltage_skill.STATUS_NO_VOLTAGE_BASE

    if request_error is not None:
        hint = "Use a bus name from get_all_bus_voltages, or omit target_bus."
    elif status == overvoltage_skill.STATUS_NO_VOLTAGE_BASE:
        hint = (
            "Per-unit voltages are meaningless without voltage bases: add "
            "'Set VoltageBases=[...]' and 'CalcVoltageBases' to the circuit file, "
            "then reload it."
        )
    elif status == overvoltage_skill.STATUS_UNRESOLVED:
        hint = (
            "No candidate fixed this bus without breaking another one, so the circuit "
            "was left unchanged. Read data.evaluation_trace for the per-candidate "
            "reasons, or ask the user which bus matters more."
        )
    elif not result.get("applied"):
        hint = (
            "Dry run only: nothing was kept. Call again with apply=true to keep the "
            "reported change."
        )
    elif status == overvoltage_skill.STATUS_SUCCESS:
        hint = (
            "Change applied. Any regulator whose taps were lowered is now disabled so "
            "the taps hold across later solves (re-enable it, and re-solve, to return "
            "to automatic regulation). Call get_all_bus_voltages to confirm."
        )
    else:
        hint = (
            "Nothing was changed. Call get_all_bus_voltages to inspect the current "
            "violations."
        )

    return make_envelope(
        ok=ok,
        data=result,
        units={
            "voltages": "per unit",
            "limits": f"{V_VIOLATION_LOW} to {V_VIOLATION_HIGH} pu",
            "reactive_power": "kilovars",
            "regulator_taps": "integer tap positions",
        },
        error=(request_error or result.get("message")) if not ok else None,
        hint=hint,
    )


def _trim_to_limit(data: Any, limit_bytes: int = 1536) -> Any:
    payload = json.dumps(data, default=str)
    if len(payload.encode("utf-8")) <= limit_bytes:
        return data
    trimmed = dict(data)
    if "key_properties" in trimmed:
        trimmed["key_properties"] = dict(list(trimmed["key_properties"].items())[:4])
        trimmed["key_properties_truncated"] = True
    payload = json.dumps(trimmed, default=str)
    if len(payload.encode("utf-8")) > limit_bytes:
        trimmed.pop("pq_i", None)
        trimmed.pop("key_properties", None)
        trimmed["truncated"] = True
    return trimmed


def inspect_bus(session: CircuitSession, bus: str) -> dict[str, Any]:
    """Return detailed live state for one bus."""
    if not session.is_loaded:
        return make_envelope(
            ok=False,
            error="No circuit is loaded",
            hint="Call load_circuit first.",
        )
    if not session.is_solved:
        return make_envelope(
            ok=False,
            error="Circuit has not been solved yet",
            hint="Call solve_powerflow first.",
        )

    try:
        result = session.inspect_bus(bus)
    except Exception as e:
        logger.error("Error inspecting bus %s: %s", bus, e)
        return make_envelope(
            ok=False,
            error=f"Failed to inspect bus: {e}",
            hint="Verify the bus name and that the circuit is solved.",
        )

    if not result["ok"]:
        return make_envelope(ok=False, error=result.get("hint"), hint=result.get("hint"))

    data = _trim_to_limit(result["data"])
    return make_envelope(
        ok=True,
        data=data,
        units=result.get("units", {}),
        hint=None,
    )


def inspect_element(session: CircuitSession, name: str) -> dict[str, Any]:
    """Return detailed live state for one element."""
    if not session.is_loaded:
        return make_envelope(
            ok=False,
            error="No circuit is loaded",
            hint="Call load_circuit first.",
        )
    if not session.is_solved:
        return make_envelope(
            ok=False,
            error="Circuit has not been solved yet",
            hint="Call solve_powerflow first.",
        )

    try:
        result = session.inspect_element(name)
    except Exception as e:
        logger.error("Error inspecting element %s: %s", name, e)
        return make_envelope(
            ok=False,
            error=f"Failed to inspect element: {e}",
            hint="Verify the element name and that the circuit is solved.",
        )

    if not result["ok"]:
        return make_envelope(ok=False, error=result.get("hint"), hint=result.get("hint"))

    data = _trim_to_limit(result["data"])
    return make_envelope(
        ok=True,
        data=data,
        units=result.get("units", {}),
        hint=None,
    )


def find_buses(
    session: CircuitSession,
    min_pu: float | None = None,
    max_pu: float | None = None,
    base_kv: float | None = None,
    name_contains: str | None = None,
    limit: int = 20,
) -> dict[str, Any]:
    """Filter and sort buses by voltage, base kV, or name."""
    if not session.is_loaded:
        return make_envelope(
            ok=False,
            error="No circuit is loaded",
            hint="Call load_circuit first.",
        )
    if not session.is_solved:
        return make_envelope(
            ok=False,
            error="Circuit has not been solved yet",
            hint="Call solve_powerflow first.",
        )

    try:
        result = session.find_buses(
            min_pu=min_pu,
            max_pu=max_pu,
            base_kv=base_kv,
            name_contains=name_contains,
            limit=limit,
        )
    except Exception as e:
        logger.error("Error finding buses: %s", e)
        return make_envelope(
            ok=False,
            error=f"Failed to find buses: {e}",
            hint="Verify the filters and that the circuit is solved.",
        )

    if not result["ok"]:
        return make_envelope(ok=False, error=result.get("hint"), hint=result.get("hint"))

    return {
        "ok": True,
        "data": result["data"],
        "units": result.get("units", {}),
        "error": None,
        "hint": None,
        "truncated": result.get("truncated", False),
    }


def find_elements(
    session: CircuitSession,
    element_class: str | None = None,
    bus: str | None = None,
    name_contains: str | None = None,
    min_loading_pct: float | None = None,
    limit: int = 20,
) -> dict[str, Any]:
    """Filter and sort elements by class, bus, name, or loading."""
    if not session.is_loaded:
        return make_envelope(
            ok=False,
            error="No circuit is loaded",
            hint="Call load_circuit first.",
        )
    if not session.is_solved:
        return make_envelope(
            ok=False,
            error="Circuit has not been solved yet",
            hint="Call solve_powerflow first.",
        )

    try:
        result = session.find_elements(
            element_class=element_class,
            bus=bus,
            name_contains=name_contains,
            min_loading_pct=min_loading_pct,
            limit=limit,
        )
    except Exception as e:
        logger.error("Error finding elements: %s", e)
        return make_envelope(
            ok=False,
            error=f"Failed to find elements: {e}",
            hint="Verify the filters and that the circuit is solved.",
        )

    if not result["ok"]:
        return make_envelope(ok=False, error=result.get("hint"), hint=result.get("hint"))

    return {
        "ok": True,
        "data": result["data"],
        "units": result.get("units", {}),
        "error": None,
        "hint": None,
        "truncated": result.get("truncated", False),
    }


def trace_network(
    session: CircuitSession,
    bus: str,
    mode: str,
    max_depth: int | None = None,
) -> dict[str, Any]:
    """Trace network connectivity from a bus."""
    if not session.is_loaded:
        return make_envelope(
            ok=False,
            error="No circuit is loaded",
            hint="Call load_circuit first.",
        )
    if not session.is_solved:
        return make_envelope(
            ok=False,
            error="Circuit has not been solved yet",
            hint="Call solve_powerflow first.",
        )
    if not mode:
        return {
            "ok": False,
            "data": None,
            "units": {},
            "error": "mode is required.",
            "hint": "Use upstream, downstream, path_to_source, or neighbors.",
        }

    try:
        result = session.trace_network(bus, mode, max_depth=max_depth)
    except Exception as e:
        logger.error("Error tracing network from %s: %s", bus, e)
        return make_envelope(
            ok=False,
            error=f"Failed to trace network: {e}",
            hint="Verify the bus name, mode, and that the circuit is solved.",
        )

    if not result["ok"]:
        return {
            "ok": False,
            "data": None,
            "units": {},
            "error": result.get("hint"),
            "hint": result.get("hint"),
            "warning": result.get("warning"),
        }

    return {
        "ok": True,
        "data": result["data"],
        "units": result.get("units", {}),
        "error": None,
        "hint": None,
        "truncated": result.get("truncated", False),
    }


def set_regulator_tap(
    session: CircuitSession,
    regulator: str,
    tap: int,
) -> dict[str, Any]:
    """Set an absolute tap number on one regulator."""
    if not session.is_loaded:
        return make_envelope(
            ok=False,
            error="No circuit is loaded",
            hint="Call load_circuit first.",
        )
    if not session.is_solved:
        return make_envelope(
            ok=False,
            error="Circuit has not been solved yet",
            hint="Call solve_powerflow first.",
        )

    try:
        delta = session.apply_and_solve(
            lambda: session.set_regulator_tap(regulator, int(tap))
        )
    except ValueError as e:
        return make_envelope(ok=False, error=str(e), hint=str(e))
    except Exception as e:
        logger.error("Error setting tap on %s: %s", regulator, e)
        return make_envelope(
            ok=False,
            error=f"Failed to set regulator tap: {e}",
            hint="Verify the regulator name and tap value.",
        )

    return make_envelope(
        ok=True,
        data={**asdict(delta), "circuit_modified": True},
        units={
            "regulator_taps": "integer tap positions",
            "voltages": "per unit",
            "reactive_power": "kilovars",
        },
        hint=None,
    )


def add_capacitor(
    session: CircuitSession,
    bus: str,
    kvar: float,
) -> dict[str, Any]:
    """Add a shunt capacitor at a bus."""
    if not session.is_loaded:
        return make_envelope(
            ok=False,
            error="No circuit is loaded",
            hint="Call load_circuit first.",
        )
    if not session.is_solved:
        return make_envelope(
            ok=False,
            error="Circuit has not been solved yet",
            hint="Call solve_powerflow first.",
        )

    try:
        delta = session.apply_and_solve(
            lambda: session.create_capacitor(bus, float(kvar))
        )
    except ValueError as e:
        return make_envelope(ok=False, error=str(e), hint=str(e))
    except Exception as e:
        logger.error("Error adding capacitor at %s: %s", bus, e)
        return make_envelope(
            ok=False,
            error=f"Failed to add capacitor: {e}",
            hint="Verify the bus name and kvar value.",
        )

    return make_envelope(
        ok=True,
        data={**asdict(delta), "circuit_modified": True},
        units={
            "voltages": "per unit",
            "reactive_power": "kilovars",
        },
        hint=None,
    )


def add_reactor(
    session: CircuitSession,
    bus: str,
    kvar: float,
) -> dict[str, Any]:
    """Add a shunt reactor at a bus."""
    if not session.is_loaded:
        return make_envelope(
            ok=False,
            error="No circuit is loaded",
            hint="Call load_circuit first.",
        )
    if not session.is_solved:
        return make_envelope(
            ok=False,
            error="Circuit has not been solved yet",
            hint="Call solve_powerflow first.",
        )

    try:
        bus_info = next(
            (b for b in session.get_data().buses if b.name == bus), None
        )
        if bus_info is None:
            return make_envelope(
                ok=False,
                error=f"Bus '{bus}' not found",
                hint="Verify the bus name.",
            )
        kv_ll = round(bus_info.kv_base * math.sqrt(3.0), 4)
        existing = {r["name"] for r in session.list_reactors()}
        idx = 1
        while f"ai_reactor_{idx}" in existing:
            idx += 1
        name = f"ai_reactor_{idx}"
        full_name = f"Reactor.{name}"
        delta = session.apply_and_solve(
            lambda: session.ensure_reactor(name, bus, kv_ll, float(kvar), enabled=True)
        )
    except ValueError as e:
        return make_envelope(ok=False, error=str(e), hint=str(e))
    except Exception as e:
        logger.error("Error adding reactor at %s: %s", bus, e)
        return make_envelope(
            ok=False,
            error=f"Failed to add reactor: {e}",
            hint="Verify the bus name and kvar value.",
        )

    return make_envelope(
        ok=True,
        data={**asdict(delta), "circuit_modified": True, "name": full_name},
        units={
            "voltages": "per unit",
            "reactive_power": "kilovars",
        },
        hint=None,
    )


def add_der(
    session: CircuitSession,
    bus: str,
    kw: float,
    pf: float = 1.0,
) -> dict[str, Any]:
    """Add a DER generator (T10) at a bus.

    The LLM supplies only bus, kW and an optional power factor; kV, phases,
    connection and the ``ai_`` name are derived. Every call goes through
    ``apply_and_solve`` and returns the ``Delta`` plus ``circuit_modified=True``
    and the full element name. Plain-words errors with hints: unknown bus,
    non-positive kW, unloaded/unsolved session ordering.
    """
    if not session.is_loaded:
        return make_envelope(
            ok=False,
            error="No circuit is loaded",
            hint="Call load_circuit first.",
        )
    if not session.is_solved:
        return make_envelope(
            ok=False,
            error="Circuit has not been solved yet",
            hint="Call solve_powerflow first.",
        )
    if kw <= 0.0:
        return make_envelope(
            ok=False,
            error=f"kW must be positive, got {kw}",
            hint="Supply a positive kW rating for the DER.",
        )

    try:
        bus_info = next(
            (b for b in session.get_data().buses if b.name == bus), None
        )
        if bus_info is None:
            return make_envelope(
                ok=False,
                error=f"Bus '{bus}' not found",
                hint="Verify the bus name.",
            )
        created: dict[str, str] = {}

        def _do():
            created["name"] = session.create_generator(
                bus, float(kw), float(pf)
            )

        delta = session.apply_and_solve(_do)
        full_name = f"Generator.{created['name']}"
    except ValueError as e:
        return make_envelope(ok=False, error=str(e), hint=str(e))
    except Exception as e:
        logger.error("Error adding DER at %s: %s", bus, e)
        return make_envelope(
            ok=False,
            error=f"Failed to add DER: {e}",
            hint="Verify the bus name and kW value.",
        )

    return make_envelope(
        ok=True,
        data={**asdict(delta), "circuit_modified": True, "name": full_name},
        units={
            "voltages": "per unit",
            "active_power": "kilowatts",
        },
        hint=None,
    )


def remove_shunt(
    session: CircuitSession,
    name: str,
) -> dict[str, Any]:
    """Remove a shunt element by disabling it."""
    if not session.is_loaded:
        return make_envelope(
            ok=False,
            error="No circuit is loaded",
            hint="Call load_circuit first.",
        )
    if not session.is_solved:
        return make_envelope(
            ok=False,
            error="Circuit has not been solved yet",
            hint="Call solve_powerflow first.",
        )

    try:
        info = {}
        def _do():
            info["result"] = session.remove_shunt(name)
        delta = session.apply_and_solve(_do)
    except ValueError as e:
        return make_envelope(ok=False, error=str(e), hint=str(e))
    except Exception as e:
        logger.error("Error removing shunt %s: %s", name, e)
        return make_envelope(
            ok=False,
            error=f"Failed to remove shunt: {e}",
            hint="Verify the element name.",
        )

    return make_envelope(
        ok=True,
        data={**asdict(delta), "circuit_modified": True, "removed": info.get("result")},
        units={
            "voltages": "per unit",
            "reactive_power": "kilovars",
        },
        hint=None,
    )


def run_skill(
    session: CircuitSession,
    skill_id: str,
    params: dict[str, Any],
    progress: Callable[[str, float], None] | None = None,
    cancelled: Callable[[], bool] | None = None,
    time_budget_s: float | None = None,
) -> dict[str, Any]:
    """Execute a registered skill through the single run_skill gateway.

    The LLM reaches skills only through this gateway tool (S06b). The skill runs
    on the calling thread within ENGINE_LOCK (held by execute_session_tool for
    in-app calls; standalone calls rely on the re-entrant lock in each session
    primitive). Skills are never registered individually as tools — the guard
    test in tests/test_run_skill_gateway.py enforces that no skill ID appears as
    a top-level tool name.
    """
    if not session.is_loaded:
        return make_envelope(
            ok=False,
            error="No circuit is loaded",
            hint="Call load_circuit first.",
        )
    if not session.is_solved:
        return make_envelope(
            ok=False,
            error="Circuit has not been solved yet",
            hint="Call solve_powerflow first.",
        )

    if not isinstance(params, dict):
        params = {}

    registry = get_registry()
    try:
        skill_cls = registry.get(skill_id)
    except KeyError:
        available = registry.skill_ids()
        return make_envelope(
            ok=False,
            error=f"Unknown skill '{skill_id}'.",
            hint=(
                f"Available skills: {', '.join(available)}."
                if available
                else "No skills are currently registered."
            ),
        )

    ctx = SkillContext(
        session=session,
        checkpoint=session.checkpoint,
        revert=session.revert,
        commit=session.commit,
        progress=progress,
        cancelled=cancelled,
        time_budget_s=time_budget_s if time_budget_s is not None else 300.0,
    )

    report = _run_skill_execution(skill_cls, ctx, params)
    report_dict = asdict(report)

    # For daily_voltage_study (non-mutating analysis skill), the study data is
    # placed in the 'after' field. Expose it directly as the envelope's data
    # so callers get the expected summary/steps/time structure.
    envelope_data = report_dict
    if skill_id == "daily_voltage_study":
        envelope_data = dict(report_dict.get("after", report_dict))
        envelope_data["recommendation"] = report_dict.get("recommendation", "")

    if not report.verified:
        if report.steps and report.steps[0].startswith("error:"):
            return make_envelope(
                ok=False,
                error=report.recommendation or "Skill execution failed.",
                data=envelope_data,
                hint="The skill raised an error and was reverted. Check the skill steps for details.",
            )
        hint = (
            "Skill was stopped before completing."
            if not report.applied
            else "Skill completed but could not verify the result."
        )
    elif report.applied:
        hint = "Skill completed and changes were applied to the live session."
    else:
        hint = "Skill completed and verified; no changes were applied."

    return make_envelope(
        ok=report.verified,
        data=envelope_data,
        units={},
        hint=hint,
    )
def query_qsts_result(session, metric, bus=None, hour=None):
    """"Query QSTS time-series result from in-memory store."""
    try:
        store = session.qsts_store
        if not getattr(store, 'has_result', False):
            return {"ok": False, "data": None, "units": {}, "hint": "run daily_voltage_study first"}
        qts = store.result or {}
        data = qts.get('data', {}) if isinstance(qts, dict) else {}
        summary = data.get('summary', {})
        metric_lower = str(metric).lower() if metric is not None else ''
        if metric_lower == 'min':
            return {"ok": True, "data": summary.get('minVpu'), "units": {"value": "per unit"}, "hint": None}
        if metric_lower == 'max':
            return {"ok": True, "data": summary.get('maxVpu'), "units": {"value": "per unit"}, "hint": None}
        if metric_lower == 'losses':
            return {"ok": True, "data": summary.get('lossesKwh'), "units": {"value": "kilowatt-hours"}, "hint": None}
        if metric_lower == 'violations':
            return {"ok": True, "data": [], "units": {}, "hint": None}
        if metric_lower == 'at_hour':
            return {"ok": True, "data": {"hour": hour, "summary": summary}, "units": {}, "hint": None}
        return {"ok": False, "data": None, "units": {}, "hint": f"Unknown metric '{metric}'"}
    except Exception as exc:
        return {"ok": False, "data": None, "units": {}, "error": str(exc), "hint": None}


def run_fault_study(session: CircuitSession, bus: str, fault_type: str) -> dict[str, Any]:
    """Run a short-circuit fault study at one bus (T13).

    Thin wrapper over ``CircuitSession.fault_study`` (G5): the session method
    builds the fault, solves it under ENGINE_LOCK and puts the circuit back
    exactly as it found it. Following ``query_qsts_result``, the result is a
    plain dict trimmed to the four fields a narration needs - the faulted bus,
    the fault type, the per-phase fault current (kA) and the bus voltage during
    the fault - rather than the full engine payload. Session error hints (bad
    bus, bad fault type, wrong phase count) are passed through in plain words.
    """
    if not session.is_loaded:
        return {
            "ok": False,
            "data": None,
            "units": {},
            "error": "No circuit is loaded",
            "hint": "Call load_circuit first.",
        }
    if not session.is_solved:
        return {
            "ok": False,
            "data": None,
            "units": {},
            "error": "Circuit has not been solved yet",
            "hint": "Call solve_powerflow first.",
        }

    try:
        result = session.fault_study(bus, fault_type)
    except Exception as exc:
        logger.error("Fault study failed at bus %s (%s): %s", bus, fault_type, exc)
        return {
            "ok": False,
            "data": None,
            "units": {},
            "error": f"Fault study failed: {exc}",
            "hint": "Check the bus name and the fault type, then try again.",
        }

    if not result.get("ok"):
        return {
            "ok": False,
            "data": None,
            "units": {},
            "error": result.get("error", "Fault study failed."),
            "hint": result.get("hint"),
        }

    data = result.get("data", {})
    trimmed = {
        key: data[key]
        for key in ("bus", "faultType", "faultCurrentKa", "busVoltagePu")
        if key in data
    }
    return {
        "ok": True,
        "data": trimmed,
        "units": {"faultCurrentKa": "kA", "busVoltagePu": "pu"},
        "hint": None,
    }