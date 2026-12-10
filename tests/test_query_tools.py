"""Tests for S08a query tools: find_buses and find_elements."""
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


def test_find_buses_limit_and_truncation():
    session = CircuitSession()
    tools.load_circuit(session, "13Bus/IEEE13Nodeckt.dss")
    tools.solve_powerflow(session)

    res = tools.find_buses(session, limit=2)
    assert res["ok"] is True
    assert len(res["data"]) == 2
    assert res["truncated"] is True

    res = tools.find_buses(session, limit=50)
    assert res["ok"] is True
    assert len(res["data"]) <= 50


def test_find_buses_voltage_filter():
    session = CircuitSession()
    tools.load_circuit(session, "13Bus/IEEE13Nodeckt.dss")
    tools.solve_powerflow(session)

    res = tools.find_buses(session, min_pu=0.99, max_pu=1.02)
    assert res["ok"] is True
    names = [r["bus"] for r in res["data"]]
    assert "rg60" not in names
    assert "611" not in names


def test_find_buses_name_filter_and_ordering():
    session = CircuitSession()
    tools.load_circuit(session, "13Bus/IEEE13Nodeckt.dss")
    tools.solve_powerflow(session)

    res = tools.find_buses(session, name_contains="6")
    assert res["ok"] is True
    assert all("6" in r["bus"] for r in res["data"])

    deviations = [max(abs(r["min_pu"] - 1.0), abs(r["max_pu"] - 1.0)) for r in res["data"]]
    assert deviations == sorted(deviations, reverse=True)


def test_find_elements_limit_and_truncation():
    session = CircuitSession()
    tools.load_circuit(session, "13Bus/IEEE13Nodeckt.dss")
    tools.solve_powerflow(session)

    res = tools.find_elements(session, element_class="Line", limit=1)
    assert res["ok"] is True
    assert len(res["data"]) == 1
    assert res["truncated"] is True


def test_find_elements_class_and_bus_filter():
    session = CircuitSession()
    tools.load_circuit(session, "13Bus/IEEE13Nodeckt.dss")
    tools.solve_powerflow(session)

    res = tools.find_elements(session, element_class="Capacitor", bus="611")
    assert res["ok"] is True
    assert all(r["class_name"] == "Capacitor" for r in res["data"])
    assert all("611" in r["buses"][0] for r in res["data"])


def test_find_elements_loading_filter():
    session = CircuitSession()
    tools.load_circuit(session, "13Bus/IEEE13Nodeckt.dss")
    tools.solve_powerflow(session)

    res = tools.find_elements(session, min_loading_pct=1.0)
    assert res["ok"] is True
    for r in res["data"]:
        lp = r.get("loading_pct")
        if lp is not None:
            assert lp >= 1.0


def test_find_elements_name_filter():
    session = CircuitSession()
    tools.load_circuit(session, "13Bus/IEEE13Nodeckt.dss")
    tools.solve_powerflow(session)

    res = tools.find_elements(session, name_contains="reg")
    assert res["ok"] is True
    assert all("reg" in r["full_name"].lower() for r in res["data"])


def test_find_buses_unknown_hint():
    session = CircuitSession()
    tools.load_circuit(session, "13Bus/IEEE13Nodeckt.dss")
    session.circuit_data.solution["converged"] = False

    res = tools.find_buses(session)
    assert res["ok"] is False
    assert res["error"] == "Circuit has not been solved yet"


def test_find_elements_ordering_by_loading():
    session = CircuitSession()
    tools.load_circuit(session, "13Bus/IEEE13Nodeckt.dss")
    tools.solve_powerflow(session)

    res = tools.find_elements(session, element_class="Line", limit=50)
    assert res["ok"] is True
    loadings = [r.get("loading_pct", -1.0) for r in res["data"]]
    assert loadings == sorted(loadings, reverse=True)


def test_query_tool_envelope_shape():
    session = CircuitSession()
    tools.load_circuit(session, "13Bus/IEEE13Nodeckt.dss")
    tools.solve_powerflow(session)

    res = tools.find_buses(session, limit=1)
    assert set(res) == {"ok", "data", "units", "error", "hint", "truncated"}
    assert res["ok"] is True
    assert res["hint"] is None

    res = tools.find_elements(session, element_class="Line", limit=1)
    assert set(res) == {"ok", "data", "units", "error", "hint", "truncated"}
    assert res["ok"] is True
    assert res["hint"] is None
