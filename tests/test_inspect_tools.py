"""Tests for S07 inspect tools: inspect_bus and inspect_element."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from core.session import CircuitSession
from mcp_server import tools

IEEE13_DSS = PROJECT_ROOT / "circuits" / "13Bus" / "IEEE13Nodeckt.dss"


def test_inspect_bus_known_buses():
    session = CircuitSession()
    tools.load_circuit(session, "13Bus/IEEE13Nodeckt.dss")
    tools.solve_powerflow(session)

    res = tools.inspect_bus(session, "sourcebus")
    assert res["ok"] is True
    data = res["data"]
    assert data["bus"] == "sourcebus"
    assert len(data["voltages_pu"]) == 3
    assert len(data["voltages_kv"]) == 3
    assert data["kv_base"] == pytest.approx(66.395, abs=0.01)
    assert data["connected_elements"]
    assert data["violation_severity"] is None

    res = tools.inspect_bus(session, "611")
    assert res["ok"] is True
    data = res["data"]
    assert data["bus"] == "611"
    assert data["voltages_pu"][0] == pytest.approx(0.9608, abs=1e-3)
    assert data["violation_severity"] is None

    res = tools.inspect_bus(session, "rg60")
    assert res["ok"] is True
    data = res["data"]
    assert data["violation_severity"] == "overvoltage"


def test_inspect_bus_unknown_hint():
    session = CircuitSession()
    tools.load_circuit(session, "13Bus/IEEE13Nodeckt.dss")
    tools.solve_powerflow(session)

    res = tools.inspect_bus(session, "sourcbus")
    assert res["ok"] is False
    assert "Unknown bus" in res["error"]
    assert "Did you mean" in res["hint"]


def test_inspect_bus_ordering_hints():
    session = CircuitSession()
    res = tools.inspect_bus(session, "634")
    assert res["ok"] is False
    assert res["error"] == "No circuit is loaded"
    assert res["hint"] == "Call load_circuit first."

    tools.load_circuit(session, "13Bus/IEEE13Nodeckt.dss")
    session.circuit_data.solution["converged"] = False
    assert session.is_solved is False

    res = tools.inspect_bus(session, "634")
    assert res["ok"] is False
    assert res["error"] == "Circuit has not been solved yet"
    assert res["hint"] == "Call solve_powerflow first."


def test_inspect_element_known_elements():
    session = CircuitSession()
    tools.load_circuit(session, "13Bus/IEEE13Nodeckt.dss")
    tools.solve_powerflow(session)

    res = tools.inspect_element(session, "Transformer.sub")
    assert res["ok"] is True
    data = res["data"]
    assert data["class_name"] == "Transformer"
    assert data["enabled"] is True
    assert data["loading_pct"] is None
    assert data.get("tap") is None
    assert data.get("kvar") is None
    assert data["pq_i"]["p_kw"] == pytest.approx(0.032, abs=0.01)

    res = tools.inspect_element(session, "RegControl.reg1")
    assert res["ok"] is True
    data = res["data"]
    assert data["class_name"] == "RegControl"
    assert data["enabled"] is True
    assert data["tap"] == {"transformer": "reg1", "tap": 9}
    assert data.get("kvar") is None

    res = tools.inspect_element(session, "Capacitor.cap1")
    assert res["ok"] is True
    data = res["data"]
    assert data["class_name"] == "Capacitor"
    assert data["enabled"] is True
    assert data["kvar"] == 600.0
    assert data["state"] == [1]

    res = tools.inspect_element(session, "Line.632633")
    assert res["ok"] is True
    data = res["data"]
    assert data["class_name"] == "Line"
    assert data["enabled"] is True
    assert data["loading_pct"] == pytest.approx(20.47, abs=0.1)
    assert data["pq_i"]["p_kw"] == pytest.approx(0.824, abs=0.01)


def test_inspect_element_unknown_hint():
    session = CircuitSession()
    tools.load_circuit(session, "13Bus/IEEE13Nodeckt.dss")
    tools.solve_powerflow(session)

    res = tools.inspect_element(session, "Transfomer.sub")
    assert res["ok"] is False
    assert "Unknown element" in res["error"]
    assert "Did you mean" in res["hint"]


def test_inspect_element_size_under_limit():
    session = CircuitSession()
    tools.load_circuit(session, "13Bus/IEEE13Nodeckt.dss")
    tools.solve_powerflow(session)

    for name in ["Transformer.sub", "RegControl.reg1", "Capacitor.cap1", "Line.632633"]:
        res = tools.inspect_element(session, name)
        assert res["ok"] is True
        payload = pytest.approx(len(str(res["data"]).encode("utf-8")), abs=1536)
        assert len(str(res["data"]).encode("utf-8")) <= 1536


def test_inspect_tool_envelope_shape():
    session = CircuitSession()
    tools.load_circuit(session, "13Bus/IEEE13Nodeckt.dss")
    tools.solve_powerflow(session)

    res = tools.inspect_bus(session, "634")
    assert set(res) == {"ok", "data", "units", "error", "hint"}
    assert res["ok"] is True
    assert "kv_base" in res["units"]

    res = tools.inspect_element(session, "Capacitor.cap1")
    assert set(res) == {"ok", "data", "units", "error", "hint"}
    assert res["ok"] is True
    assert res["hint"] is None
