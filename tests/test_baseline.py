import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import pytest
from core.session import CircuitSession

CIRCUIT_PATH = PROJECT_ROOT / "circuits" / "13Bus" / "IEEE13Nodeckt.dss"

# Recorded baseline values from the unchanged codebase
EXPECTED_BUS_COUNT = 16
EXPECTED_MIN_PU = 0.960829688405442
EXPECTED_MAX_PU = 1.0560496847023186
EXPECTED_MIN_BUS = "611"
EXPECTED_MAX_BUS = "rg60"
VOLTAGE_TOLERANCE = 1e-4


def test_baseline_13bus_load():
    session = CircuitSession()
    data = session.load_path(CIRCUIT_PATH)

    # 1. Converged
    assert session.is_loaded is True
    assert session.is_solved is True
    assert data.solution.get("converged") is True

    # 2. Bus count
    assert len(data.buses) == EXPECTED_BUS_COUNT
    assert data.solution.get("num_buses") == EXPECTED_BUS_COUNT

    # 3. Min and max per-unit voltage
    voltage_info = session.get_all_voltages()
    assert voltage_info["ok"] is True
    vdata = voltage_info["data"]

    assert vdata["lowest_bus"] == EXPECTED_MIN_BUS
    assert vdata["lowest_pu"] == pytest.approx(EXPECTED_MIN_PU, abs=VOLTAGE_TOLERANCE)

    assert vdata["highest_bus"] == EXPECTED_MAX_BUS
    assert vdata["highest_pu"] == pytest.approx(EXPECTED_MAX_PU, abs=VOLTAGE_TOLERANCE)

    # Also assert directly from the circuit data bus objects
    bus_min_voltages = [b.voltage_pu_min for b in data.buses]
    bus_max_voltages = [b.voltage_pu_max for b in data.buses]
    assert min(bus_min_voltages) == pytest.approx(EXPECTED_MIN_PU, abs=VOLTAGE_TOLERANCE)
    assert max(bus_max_voltages) == pytest.approx(EXPECTED_MAX_PU, abs=VOLTAGE_TOLERANCE)


def test_baseline_13bus_solve():
    session = CircuitSession()
    session.load_path(CIRCUIT_PATH)
    solve_result = session.solve()

    # 1. Converged and solved status
    assert solve_result["converged"] is True
    assert session.is_loaded is True
    assert session.is_solved is True

    # 2. Bus count
    data = session.get_data()
    assert len(data.buses) == EXPECTED_BUS_COUNT
    assert data.solution.get("num_buses") == EXPECTED_BUS_COUNT

    # 3. Min and max per-unit voltage matching baseline
    voltage_info = session.get_all_voltages()
    assert voltage_info["ok"] is True
    vdata = voltage_info["data"]

    assert vdata["lowest_bus"] == EXPECTED_MIN_BUS
    assert vdata["lowest_pu"] == pytest.approx(EXPECTED_MIN_PU, abs=VOLTAGE_TOLERANCE)

    assert vdata["highest_bus"] == EXPECTED_MAX_BUS
    assert vdata["highest_pu"] == pytest.approx(EXPECTED_MAX_PU, abs=VOLTAGE_TOLERANCE)

    # Also assert directly from the circuit data bus objects
    bus_min_voltages = [b.voltage_pu_min for b in data.buses]
    bus_max_voltages = [b.voltage_pu_max for b in data.buses]
    assert min(bus_min_voltages) == pytest.approx(EXPECTED_MIN_PU, abs=VOLTAGE_TOLERANCE)
    assert max(bus_max_voltages) == pytest.approx(EXPECTED_MAX_PU, abs=VOLTAGE_TOLERANCE)


def test_solve_without_load_raises():
    session = CircuitSession()
    with pytest.raises(RuntimeError, match="No circuit is loaded"):
        session.solve()


def test_baseline_13bus_violations():
    session = CircuitSession()
    session.load_path(CIRCUIT_PATH)
    session.solve()
    violations_info = session.get_violations()
    assert violations_info["ok"] is True
    assert violations_info["data"]["count"] == 1
    violations = violations_info["data"]["violations"]
    assert len(violations) == 1
    assert violations[0]["bus"] == "rg60"
    assert violations[0]["violation_type"] == "overvoltage"
    assert violations[0]["worst_pu"] == pytest.approx(EXPECTED_MAX_PU, abs=VOLTAGE_TOLERANCE)

