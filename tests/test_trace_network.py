"""Tests for S08b trace_network tool."""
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


def test_ieee13_downstream_671():
    session = CircuitSession()
    tools.load_circuit(session, "13Bus/IEEE13Nodeckt.dss")
    tools.solve_powerflow(session)

    res = tools.trace_network(session, "671", "downstream")
    assert res["ok"] is True
    data = res["data"]
    expected_buses = {"611", "652", "671", "675", "680", "684", "692"}
    assert set(data["buses"]) == expected_buses
    expected_elements = {
        "Line.671680", "Line.671684", "Line.684611",
        "Line.684652", "Line.671692", "Line.692675",
    }
    element_names = {e["full_name"] for e in data["elements"]}
    assert expected_elements.issubset(element_names)
    assert data["downstream_kw"] > 0
    assert data["warning"] is None


def test_ieee13_path_to_source_from_671():
    session = CircuitSession()
    tools.load_circuit(session, "13Bus/IEEE13Nodeckt.dss")
    tools.solve_powerflow(session)

    res = tools.trace_network(session, "671", "path_to_source")
    assert res["ok"] is True
    data = res["data"]
    assert data["buses"] == ["632", "650", "670", "671", "rg60", "sourcebus"]
    element_names = {e["full_name"] for e in data["elements"]}
    assert "Transformer.sub" in element_names
    assert "Transformer.reg1" in element_names
    assert "Line.670671" in element_names
    assert data["warning"] is None


def test_ieee13_neighbors_671():
    session = CircuitSession()
    tools.load_circuit(session, "13Bus/IEEE13Nodeckt.dss")
    tools.solve_powerflow(session)

    res = tools.trace_network(session, "671", "neighbors", max_depth=1)
    assert res["ok"] is True
    data = res["data"]
    assert set(data["buses"]) == {"670", "671", "680", "684", "692"}
    expected_elements = {
        "Line.670671", "Line.671680", "Line.671684", "Line.671692", "Load.671",
    }
    assert {e["full_name"] for e in data["elements"]} == expected_elements


def test_ieee13_upstream_671():
    session = CircuitSession()
    tools.load_circuit(session, "13Bus/IEEE13Nodeckt.dss")
    tools.solve_powerflow(session)

    res = tools.trace_network(session, "671", "upstream")
    assert res["ok"] is True
    data = res["data"]
    assert data["buses"] == ["632", "650", "670", "671", "rg60", "sourcebus"]
    assert any(e["full_name"] == "Transformer.reg1" for e in data["elements"])
    assert any(e["full_name"] == "Transformer.sub" for e in data["elements"])
    assert data["warning"] is None


def test_ieee13_trace_unknown_bus_hint():
    session = CircuitSession()
    tools.load_circuit(session, "13Bus/IEEE13Nodeckt.dss")
    tools.solve_powerflow(session)

    res = tools.trace_network(session, "sourcbus", "downstream")
    assert res["ok"] is False
    assert "Unknown bus" in res["error"]
    assert "Did you mean" in res["hint"]


def test_ieee13_trace_ordering_hints():
    session = CircuitSession()
    res = tools.trace_network(session, "634", "downstream")
    assert res["ok"] is False
    assert res["error"] == "No circuit is loaded"

    tools.load_circuit(session, "13Bus/IEEE13Nodeckt.dss")
    session.circuit_data.solution["converged"] = False
    assert session.is_solved is False

    res = tools.trace_network(session, "634", "downstream")
    assert res["ok"] is False
    assert res["error"] == "Circuit has not been solved yet"


def test_synthetic_meshed_graph_returns_warning():
    session = CircuitSession()
    session.compile_script(
        """
        Clear
        New Circuit.meshed bus1=Bus1
        New Line.l1 Bus1=Bus1 Bus2=Bus2 phases=3
        New Line.l2 Bus1=Bus2 Bus2=Bus3 phases=3
        New Line.l3 Bus1=Bus3 Bus2=Bus4 phases=3
        New Line.l4 Bus1=Bus4 Bus2=Bus1 phases=3
        Edit Vsource.source Bus1=Bus1 phases=3 basekV=12
        Set VoltageBases=[12]
        CalcVoltageBases
        Solve
        """
    )

    res = tools.trace_network(session, "bus2", "downstream")
    assert res["ok"] is True
    assert res["data"]["warning"] is not None
    assert "meshed" in res["data"]["warning"].lower() or "cycles" in res["data"]["warning"].lower()
