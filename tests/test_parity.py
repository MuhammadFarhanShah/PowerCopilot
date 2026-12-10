"""Parity test: GUI service path vs MCP tool path must yield identical numbers.

Runs on circuits/13Bus/IEEE13Nodeckt.dss using two separate CircuitSession
instances so the MCP tool path cannot accidentally read from the GUI session.
"""
from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import pytest
from core.session import CircuitSession
from mcp_server import tools

CIRCUIT_RELPATH = "13Bus/IEEE13Nodeckt.dss"
CIRCUIT_PATH = str(PROJECT_ROOT / "circuits" / CIRCUIT_RELPATH)


@pytest.fixture(scope="module")
def gui_session():
    """GUI-equivalent service path: load_path -> solve -> get_data."""
    session = CircuitSession()
    session.load_path(CIRCUIT_PATH, solve=False)
    session.solve()
    return session


@pytest.fixture(scope="module")
def mcp_session():
    """MCP tool path: load_circuit -> solve_powerflow -> get_all_bus_voltages."""
    session = CircuitSession()
    res = tools.load_circuit(session, CIRCUIT_RELPATH)
    assert res["ok"] is True, f"MCP load_circuit failed: {res}"
    res = tools.solve_powerflow(session)
    assert res["ok"] is True, f"MCP solve_powerflow failed: {res}"
    return session


@pytest.fixture(scope="module")
def gui_data(gui_session):
    return gui_session.get_data()


@pytest.fixture(scope="module")
def mcp_voltages(mcp_session):
    res = tools.get_all_bus_voltages(mcp_session)
    assert res["ok"] is True, f"MCP get_all_bus_voltages failed: {res}"
    return res["data"]


# ---------------------------------------------------------------------------
# Convergence and topology
# ---------------------------------------------------------------------------

def test_both_converged(gui_session, mcp_session):
    assert gui_session.is_solved is True
    assert mcp_session.is_solved is True


def test_bus_count(gui_data, mcp_voltages):
    assert len(gui_data.buses) == 16
    assert mcp_voltages["summary"]["total_buses"] == 16


# ---------------------------------------------------------------------------
# Voltage extremes
# ---------------------------------------------------------------------------

def test_min_pu(gui_data, mcp_voltages):
    gui_min = round(min(b.voltage_pu_min for b in gui_data.buses), 4)
    mcp_min = mcp_voltages["summary"]["min_pu"]
    assert gui_min == pytest.approx(0.9608, abs=1e-3), f"GUI min_pu unexpected: {gui_min}"
    assert mcp_min == pytest.approx(0.9608, abs=1e-3), f"MCP min_pu unexpected: {mcp_min}"
    assert gui_min == pytest.approx(mcp_min, abs=1e-4)


def test_min_bus(gui_data, mcp_voltages):
    gui_min_bus = min(gui_data.buses, key=lambda b: b.voltage_pu_min).name
    mcp_min_bus = mcp_voltages["summary"]["min_bus"]
    assert gui_min_bus == "611"
    assert mcp_min_bus == "611"


def test_max_pu(gui_data, mcp_voltages):
    gui_max = round(max(b.voltage_pu_max for b in gui_data.buses), 4)
    mcp_max = mcp_voltages["summary"]["max_pu"]
    assert gui_max == pytest.approx(1.0560, abs=1e-3), f"GUI max_pu unexpected: {gui_max}"
    assert mcp_max == pytest.approx(1.0560, abs=1e-3), f"MCP max_pu unexpected: {mcp_max}"
    assert gui_max == pytest.approx(mcp_max, abs=1e-4)


def test_max_bus(gui_data, mcp_voltages):
    gui_max_bus = max(gui_data.buses, key=lambda b: b.voltage_pu_max).name
    mcp_max_bus = mcp_voltages["summary"]["max_bus"]
    assert gui_max_bus == "rg60"
    assert mcp_max_bus == "rg60"


# ---------------------------------------------------------------------------
# Violations
# ---------------------------------------------------------------------------

def test_violation_count(gui_session, mcp_voltages):
    gui_violations = gui_session.get_violations()
    assert gui_violations["ok"] is True
    assert gui_violations["data"]["count"] == 1
    assert mcp_voltages["summary"]["violation_count"] == 1


def test_violation_bus(gui_session, mcp_voltages):
    gui_viol_bus = gui_session.get_violations()["data"]["violations"][0]["bus"]
    mcp_viol_bus = mcp_voltages["violations"][0]["bus"]
    assert gui_viol_bus == "rg60"
    assert mcp_viol_bus == "rg60"


def test_violation_type(gui_session, mcp_voltages):
    gui_type = gui_session.get_violations()["data"]["violations"][0]["violation_type"]
    mcp_type = mcp_voltages["violations"][0]["violation_type"]
    assert gui_type == "overvoltage"
    assert mcp_type == "overvoltage"


# ---------------------------------------------------------------------------
# Per-bus voltage parity (rounded to 4 decimals)
# ---------------------------------------------------------------------------

def test_per_bus_pu_parity(gui_data, mcp_voltages):
    """All 16 buses must have identical per-unit voltage (rounded to 4 dp)."""
    from core.session import bus_display_voltage

    gui_map = {b.name: round(bus_display_voltage(b), 4) for b in gui_data.buses}
    mcp_map = mcp_voltages["buses"]

    assert set(gui_map.keys()) == set(mcp_map.keys()), (
        f"Bus name sets differ: GUI-only={set(gui_map)-set(mcp_map)}, "
        f"MCP-only={set(mcp_map)-set(gui_map)}"
    )
    mismatches = {
        bus: (gui_map[bus], mcp_map[bus])
        for bus in gui_map
        if abs(gui_map[bus] - mcp_map[bus]) > 1e-4
    }
    assert not mismatches, f"Per-bus pu mismatch (GUI vs MCP): {mismatches}"


# ---------------------------------------------------------------------------
# Solution summary parity
# ---------------------------------------------------------------------------

def test_total_load_parity(gui_data, mcp_session):
    gui_load = gui_data.solution.get("total_load_kw", 0.0)
    mcp_solve_res = tools.solve_powerflow(mcp_session)
    mcp_load = mcp_solve_res["data"]["total_load_kw"]
    assert gui_load == pytest.approx(mcp_load, rel=1e-3), (
        f"total_load_kw mismatch: GUI={gui_load}, MCP={mcp_load}"
    )


def test_losses_parity(gui_data, mcp_session):
    gui_losses = gui_data.solution.get("losses_kw", 0.0)
    mcp_solve_res = tools.solve_powerflow(mcp_session)
    mcp_losses = mcp_solve_res["data"]["losses_kw"]
    assert gui_losses == pytest.approx(mcp_losses, rel=1e-2), (
        f"losses_kw mismatch: GUI={gui_losses}, MCP={mcp_losses}"
    )


# ---------------------------------------------------------------------------
# load_solve_getvoltages parity (3-way: GUI vs atomic MCP vs combined tool)
# ---------------------------------------------------------------------------

@pytest.fixture(scope="module")
def combo_session():
    """Combined tool path: load_solve_getvoltages on a separate CircuitSession."""
    session = CircuitSession()
    res = tools.load_solve_getvoltages(session, CIRCUIT_RELPATH)
    assert res["ok"] is True, f"MCP load_solve_getvoltages failed: {res}"
    return session, res["data"]


def test_load_solve_getvoltages_parity(gui_data, mcp_session, mcp_voltages, combo_session):
    _, combo_data = combo_session

    # Convergence & topology
    assert combo_data["converged"] is True
    assert combo_data["bus_count"] == len(gui_data.buses)
    assert combo_data["bus_count"] == mcp_voltages["summary"]["total_buses"]

    # Extremes
    assert combo_data["min_pu"] == pytest.approx(mcp_voltages["summary"]["min_pu"], abs=1e-4)
    assert combo_data["min_bus"] == mcp_voltages["summary"]["min_bus"]
    assert combo_data["max_pu"] == pytest.approx(mcp_voltages["summary"]["max_pu"], abs=1e-4)
    assert combo_data["max_bus"] == mcp_voltages["summary"]["max_bus"]

    # Violations
    assert combo_data["violation_count"] == mcp_voltages["summary"]["violation_count"]
    assert len(combo_data["violations"]) == len(mcp_voltages["violations"])
    if combo_data["violations"]:
        assert combo_data["violations"][0]["bus"] == mcp_voltages["violations"][0]["bus"]
        assert combo_data["violations"][0]["violation_type"] == mcp_voltages["violations"][0]["violation_type"]

    # Per-bus voltages
    assert combo_data["buses"] == mcp_voltages["buses"]

    # Power & losses
    mcp_solve_res = tools.solve_powerflow(mcp_session)
    assert combo_data["total_load_kw"] == pytest.approx(mcp_solve_res["data"]["total_load_kw"], rel=1e-3)
    assert combo_data["losses_kw"] == pytest.approx(mcp_solve_res["data"]["losses_kw"], rel=1e-2)

