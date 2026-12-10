"""Tests for MCP tools (load_circuit, solve_powerflow, get_all_bus_voltages)."""
import sys
from pathlib import Path
from unittest.mock import MagicMock

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import pytest
from core.models import BusInfo, CircuitData
from core.session import CircuitSession
from mcp_server import tools
from tools.emit_demo import two_bus_project

CIRCUIT_PATH = "13Bus/IEEE13Nodeckt.dss"


def test_solve_powerflow_unloaded():
    """solve_powerflow on unloaded session returns ok=False with ordering hint."""
    session = CircuitSession()
    res = tools.solve_powerflow(session)
    assert res["ok"] is False
    assert "No circuit is loaded" in res["error"]
    assert res["hint"] == "Call load_circuit first."


def test_solve_powerflow_success():
    """solve_powerflow on loaded circuit solves and returns convergence, power, units."""
    session = CircuitSession()
    load_res = tools.load_circuit(session, CIRCUIT_PATH)
    assert load_res["ok"] is True

    res = tools.solve_powerflow(session)
    assert res["ok"] is True
    assert res["data"]["converged"] is True
    assert res["data"]["iterations"] >= 1
    assert res["data"]["total_load_kw"] > 0
    assert res["data"]["losses_kw"] > 0
    assert res["units"]["total_load_kw"] == "kilowatts"
    assert res["units"]["losses_kw"] == "kilowatts"
    assert "Power flow converged" in res["hint"]


def test_solve_powerflow_not_converged():
    """solve_powerflow handles convergence failure gracefully."""
    session = CircuitSession()
    session.solve = MagicMock(return_value={
        "converged": False,
        "iterations": 150,
        "total_load_kw": 0.0,
        "losses_kw": 0.0,
    })
    res = tools.solve_powerflow(session)
    assert res["ok"] is False
    assert res["error"] == "Power flow did not converge"
    assert res["data"]["iterations"] == 150
    assert "re-solve" in res["hint"]


def test_get_all_bus_voltages_unloaded():
    """get_all_bus_voltages before circuit load returns ordering hint."""
    session = CircuitSession()
    res = tools.get_all_bus_voltages(session)
    assert res["ok"] is False
    assert res["error"] == "No circuit is loaded"
    assert res["hint"] == "Call load_circuit first."


def test_get_all_bus_voltages_loaded_not_solved():
    """get_all_bus_voltages when loaded but not converged returns ordering hint.

    Note: OpenDSS IEEE13Nodeckt.dss includes a solve command in the DSS script,
    so it converges upon load. We test the loaded-but-unsolved state by explicitly
    clearing the converged flag in the session data.
    """
    session = CircuitSession()
    tools.load_circuit(session, CIRCUIT_PATH)
    assert session.is_loaded is True

    # Manually mark as unsolved / unconverged
    session.circuit_data.solution["converged"] = False
    assert session.is_solved is False

    res = tools.get_all_bus_voltages(session)
    assert res["ok"] is False
    assert res["error"] == "Circuit has not been solved yet"
    assert res["hint"] == "Call solve_powerflow first."


def test_get_all_bus_voltages_success():
    """get_all_bus_voltages returns compact summary, violations, and per-bus voltages."""
    session = CircuitSession()
    tools.load_circuit(session, CIRCUIT_PATH)
    tools.solve_powerflow(session)

    res = tools.get_all_bus_voltages(session)
    assert res["ok"] is True
    data = res["data"]

    summary = data["summary"]
    assert summary["converged"] is True
    assert summary["total_buses"] == 16
    assert summary["min_pu"] == pytest.approx(0.9608, abs=1e-3)
    assert summary["min_bus"] == "611"
    assert summary["max_pu"] == pytest.approx(1.0560, abs=1e-3)
    assert summary["max_bus"] == "rg60"
    assert summary["violation_count"] == 1

    assert len(data["violations"]) == 1
    assert data["violations"][0]["bus"] == "rg60"
    assert data["violations"][0]["violation_type"] == "overvoltage"
    assert data["violations"][0]["worst_pu"] == pytest.approx(1.0560, abs=1e-3)
    assert data["buses"]["rg60"] == pytest.approx(1.0560, abs=1e-3)
    assert len(data["buses"]) == 16
    assert data["truncated"] is False
    assert res["units"]["voltages"] == "per unit"


def test_rg60_flagged_as_overvoltage_in_session_and_mcp():
    """rg60 is flagged as overvoltage through both get_violations() and get_all_bus_voltages."""
    session = CircuitSession()
    tools.load_circuit(session, CIRCUIT_PATH)
    tools.solve_powerflow(session)

    # 1. get_violations() check
    viol_res = session.get_violations()
    assert viol_res["ok"] is True
    assert viol_res["data"]["count"] == 1
    session_violations = viol_res["data"]["violations"]
    assert len(session_violations) == 1
    assert session_violations[0]["bus"] == "rg60"
    assert session_violations[0]["violation_type"] == "overvoltage"
    assert session_violations[0]["worst_pu"] == pytest.approx(1.0560, abs=1e-3)

    # 2. MCP get_all_bus_voltages tool check
    mcp_res = tools.get_all_bus_voltages(session)
    assert mcp_res["ok"] is True
    mcp_data = mcp_res["data"]
    assert mcp_data["summary"]["violation_count"] == 1
    assert mcp_data["summary"]["max_bus"] == "rg60"
    assert mcp_data["summary"]["max_pu"] == pytest.approx(1.0560, abs=1e-3)

    mcp_violations = mcp_data["violations"]
    assert len(mcp_violations) == 1
    assert mcp_violations[0]["bus"] == "rg60"
    assert mcp_violations[0]["violation_type"] == "overvoltage"
    assert mcp_violations[0]["worst_pu"] == pytest.approx(1.0560, abs=1e-3)
    assert mcp_data["buses"]["rg60"] == pytest.approx(1.0560, abs=1e-3)


def test_get_all_bus_voltages_truncation():
    """get_all_bus_voltages caps buses and sets truncated=True when max_buses < total."""
    session = CircuitSession()
    tools.load_circuit(session, CIRCUIT_PATH)
    tools.solve_powerflow(session)

    res = tools.get_all_bus_voltages(session, max_buses=3)
    assert res["ok"] is True
    assert len(res["data"]["buses"]) == 3
    assert res["data"]["truncated"] is True


def test_get_all_bus_voltages_violating_first():
    """Violating buses are listed first in the buses dictionary."""
    session = CircuitSession()
    # Create mock CircuitData with 1 violating bus and 2 normal buses
    bus_low = BusInfo(name="bus_undervolt", kv_base=4.16, voltage_pu_worst=0.92,
                      voltage_pu_avg=0.92, voltage_pu_per_phase=[0.92])
    bus_ok1 = BusInfo(name="bus_ok_1", kv_base=4.16, voltage_pu_worst=1.00,
                      voltage_pu_avg=1.00, voltage_pu_per_phase=[1.00])
    bus_ok2 = BusInfo(name="bus_ok_2", kv_base=4.16, voltage_pu_worst=1.01,
                      voltage_pu_avg=1.01, voltage_pu_per_phase=[1.01])

    circuit_data = CircuitData(
        buses=[bus_ok1, bus_low, bus_ok2],
        elements=[],
        solution={"converged": True, "num_buses": 3},
    )
    session.circuit_data = circuit_data

    res = tools.get_all_bus_voltages(session, max_buses=2)
    assert res["ok"] is True
    assert res["data"]["summary"]["violation_count"] == 1
    assert len(res["data"]["violations"]) == 1
    assert res["data"]["violations"][0]["bus"] == "bus_undervolt"

    bus_keys = list(res["data"]["buses"].keys())
    assert bus_keys[0] == "bus_undervolt"
    assert len(bus_keys) == 2
    assert res["data"]["truncated"] is True


# ---------------------------------------------------------------------------
# load_solve_getvoltages unit tests
# ---------------------------------------------------------------------------

def test_load_solve_getvoltages_fresh_load():
    """load_solve_getvoltages performs fresh load and reports reloaded=True."""
    session = CircuitSession()
    res = tools.load_solve_getvoltages(session, CIRCUIT_PATH)
    assert res["ok"] is True
    assert res["data"]["stage_reached"] == "voltages"
    assert res["data"]["reloaded"] is True
    assert res["data"]["circuit_name"] == "IEEE13Nodeckt.dss"
    assert res["data"]["bus_count"] == 16
    assert res["data"]["converged"] is True
    assert res["data"]["iterations"] >= 1
    assert "min_pu" in res["data"]
    assert "buses" in res["data"]
    assert res["hint"].startswith("Loaded new circuit 'IEEE13Nodeckt.dss'")


def test_load_solve_getvoltages_reuse_idempotency():
    """load_solve_getvoltages on already-loaded circuit reports reloaded=False.

    Note: state preservation on reuse is currently unverified beyond the
    reloaded flag itself, pending future tools that mutate circuit elements.
    """
    session = CircuitSession()
    res1 = tools.load_solve_getvoltages(session, CIRCUIT_PATH)
    assert res1["ok"] is True
    assert res1["data"]["reloaded"] is True

    res2 = tools.load_solve_getvoltages(session, CIRCUIT_PATH)
    assert res2["ok"] is True
    assert res2["data"]["reloaded"] is False
    assert res2["data"]["stage_reached"] == "voltages"
    assert "Reused already-loaded circuit 'IEEE13Nodeckt.dss'" in res2["hint"]
    assert "(prior modifications preserved)" in res2["hint"]


def test_load_solve_getvoltages_omitted_name_reuses_loaded_circuit():
    """5g: omitting circuit_name on a loaded session re-solves the loaded circuit.

    This is what lets the model call the combo tool when the user never named a
    circuit - previously impossible because circuit_name was mandatory.
    """
    session = CircuitSession()
    tools.load_circuit(session, CIRCUIT_PATH)

    res = tools.load_solve_getvoltages(session)  # no circuit_name
    assert res["ok"] is True, f"omitted-name reuse failed: {res}"
    assert res["data"]["reloaded"] is False, "load stage must be skipped, not re-run"
    assert res["data"]["stage_reached"] == "voltages"
    assert res["data"]["circuit_name"] == "IEEE13Nodeckt.dss"
    assert "Reused already-loaded circuit" in res["hint"]


def test_load_solve_getvoltages_omitted_name_reuses_in_memory_drawing():
    """The editor's compiled drawing has a live session but no DSS file path."""
    session = CircuitSession()
    compiled = session.compile_project(two_bus_project())
    assert compiled.ok is True, compiled.errors
    assert session.is_loaded is True
    assert session.dss_path is None

    res = tools.load_solve_getvoltages(session, max_buses=500)

    assert res["ok"] is True, f"the in-memory drawing could not be measured: {res}"
    assert res["data"]["reloaded"] is False
    assert res["data"]["stage_reached"] == "voltages"
    assert res["data"]["circuit_name"] == "current drawing"
    assert res["data"]["bus_count"] == 2
    assert res["data"]["converged"] is True
    assert res["data"]["buses"]
    assert "Reused already-loaded circuit" in res["hint"]


def test_load_solve_getvoltages_omitted_name_without_loaded_circuit_errors():
    """5g: omitting circuit_name with nothing loaded returns an actionable error."""
    session = CircuitSession()
    res = tools.load_solve_getvoltages(session)  # no circuit_name, empty session
    assert res["ok"] is False
    assert res["data"] == {"stage_reached": "load", "reloaded": False}
    assert "No circuit is currently loaded" in res["error"]
    assert "circuit_name" in res["hint"]


def test_load_solve_getvoltages_windows_path_normalization():
    """Path matching normalizes case and slashes so reload is correctly skipped."""
    session = CircuitSession()
    res1 = tools.load_solve_getvoltages(session, CIRCUIT_PATH)
    assert res1["ok"] is True

    # Same file, mixed case and backslashes
    res2 = tools.load_solve_getvoltages(session, "13bus\\ieee13nodeckt.dss")
    assert res2["ok"] is True
    assert res2["data"]["reloaded"] is False
    assert "Reused already-loaded circuit" in res2["hint"]


def test_load_solve_getvoltages_stage1_path_failure():
    """Stage 1 invalid path produces load-stage error envelope omitting solve/voltages."""
    session = CircuitSession()
    res = tools.load_solve_getvoltages(session, "13Bus/nonexistent_file.dss")
    assert res["ok"] is False
    assert res["data"] == {
        "stage_reached": "load",
        "reloaded": False,
    }
    assert "File not found" in res["error"]
    assert "converged" not in res["data"]
    assert "buses" not in res["data"]


def test_load_solve_getvoltages_stage2_non_convergence():
    """Stage 2 convergence failure returns solve-stage error envelope omitting voltages."""
    session = CircuitSession()
    # Pre-load so session has circuit loaded
    tools.load_circuit(session, CIRCUIT_PATH)

    session.solve = MagicMock(return_value={
        "converged": False,
        "iterations": 150,
        "total_load_kw": 0.0,
        "losses_kw": 0.0,
    })

    res = tools.load_solve_getvoltages(session, CIRCUIT_PATH)
    assert res["ok"] is False
    assert res["data"]["stage_reached"] == "solve"
    assert res["data"]["reloaded"] is False
    assert res["data"]["converged"] is False
    assert res["data"]["iterations"] == 150
    assert res["error"] == "Power flow did not converge"
    assert "did not converge after 150 iterations" in res["hint"]
    assert "min_pu" not in res["data"]
    assert "buses" not in res["data"]


def _live_tool_description(tool_name: str) -> str:
    """/api/tags-style live schema: the description the MCP server registers."""
    import asyncio

    from mcp_server.server import create_server

    server = create_server(CircuitSession())
    listed = asyncio.run(server.list_tools())
    return next(t.description for t in listed if t.name == tool_name)


def test_get_all_bus_voltages_description_points_at_the_summary_extremes():
    """The ambiguity fix is in the description the MODEL reads (docs-only, free).

    Live 2026-09-28: "highest bus voltage 1.0311 pu" was wrong for the circuit.
    The payload was fine (min 0.9608@611, max 1.056@rg60) - the per-bus `buses`
    map is one display value per bus, min or max by priority, labelled as
    neither, so ranking it is a coin toss.  `summary` is unambiguous, so the
    tool now says to read it instead of restructuring the map (a labelled-object
    shape would add ~150 tokens to every request - see docs/PROGRESS.md).
    """
    description = _live_tool_description("get_all_bus_voltages")

    assert "summary.max_pu" in description
    assert "summary.min_pu" in description
    assert "summary.max_bus" in description
    assert "summary.min_bus" in description
    assert "never answer a highest/lowest question by ranking it" in description


def test_description_change_does_not_alter_the_returned_data_shape():
    """A description edit is docs-only: the payload keeps its exact shape.

    Pins the decision not to restructure `buses` into labelled objects.  If the
    map ever changes shape, this fails and the token cost has to be re-justified
    rather than absorbed silently.
    """
    session = CircuitSession()
    tools.load_circuit(session, CIRCUIT_PATH)
    tools.solve_powerflow(session)

    res = tools.get_all_bus_voltages(session)

    assert set(res) == {"ok", "data", "units", "error", "hint"}
    assert set(res["data"]) == {"summary", "violations", "buses", "truncated"}
    assert set(res["data"]["summary"]) == {
        "converged", "total_buses", "min_pu", "min_bus", "max_pu", "max_bus",
        "violation_count",
    }
    # Still a flat name -> number map, NOT one labelled object per bus.
    assert res["data"]["buses"]["rg60"] == pytest.approx(1.0560, abs=1e-3)
    assert all(isinstance(value, float) for value in res["data"]["buses"].values())
