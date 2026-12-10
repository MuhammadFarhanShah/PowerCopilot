"""Tests for S10 equipment tools: T06 set_regulator_tap, T07 add_capacitor,
T08 add_reactor, T09 remove_shunt."""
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


def _load_and_solve():
    session = CircuitSession()
    tools.load_circuit(session, "13Bus/IEEE13Nodeckt.dss")
    tools.solve_powerflow(session)
    return session


def test_set_regulator_tap_changes_and_reverts():
    session = _load_and_solve()
    reg = next(r for r in session.list_regulators() if r["name"] == "reg1")
    original_tap = reg["tap"]

    # Checkpoint BEFORE the change
    token = session.checkpoint()
    
    res = tools.set_regulator_tap(session, "reg1", original_tap + 1)
    assert res["ok"] is True
    data = res["data"]
    assert data["circuit_modified"] is True
    assert data["changed_items"]

    session.revert(token)
    session.solve()

    regs = session.list_regulators()
    reg1 = next(r for r in regs if r["name"] == "reg1")
    assert reg1["tap"] == original_tap


def test_set_regulator_tap_out_of_range():
    session = _load_and_solve()
    res = tools.set_regulator_tap(session, "reg1", 17)
    assert res["ok"] is False
    assert "out of range" in (res.get("error") or "")


def test_set_regulator_tap_unknown_regulator():
    session = _load_and_solve()
    res = tools.set_regulator_tap(session, "no_such_reg", 5)
    assert res["ok"] is False
    assert "Unknown regulator" in (res.get("error") or "")


def test_add_capacitor_and_remove_restores():
    session = _load_and_solve()
    original_summary = session.get_compact_voltages().get("summary", {})

    res = tools.add_capacitor(session, "675", 300.0)
    assert res["ok"] is True
    assert res["data"]["circuit_modified"] is True
    assert any(
        item.get("full_name") and "capacitor" in item["full_name"].lower()
        for item in res["data"].get("changed_items", [])
    )

    added_name = next(
        item["full_name"] for item in res["data"]["changed_items"]
        if item.get("change") == "added"
    )

    res = tools.remove_shunt(session, added_name)
    assert res["ok"] is True
    assert res["data"]["circuit_modified"] is True

    session.solve()
    restored = session.get_compact_voltages().get("summary", {})
    assert restored["min_pu"] == pytest.approx(original_summary["min_pu"], abs=1e-4)
    assert restored["max_pu"] == pytest.approx(original_summary["max_pu"], abs=1e-4)


def test_add_reactor_and_remove_restores():
    session = _load_and_solve()
    # Freeze regulators so tap changes don't prevent voltage restoration
    session.freeze_regulator_control()
    original_summary = session.get_compact_voltages().get("summary", {})

    res = tools.add_reactor(session, "675", 200.0)
    assert res["ok"] is True
    assert res["data"]["circuit_modified"] is True
    assert res["data"].get("name", "").startswith("Reactor.ai_reactor_")

    added_name = res["data"]["name"]

    res = tools.remove_shunt(session, added_name)
    assert res["ok"] is True
    assert res["data"]["circuit_modified"] is True

    session.solve()
    restored = session.get_compact_voltages().get("summary", {})
    assert restored["min_pu"] == pytest.approx(original_summary["min_pu"], abs=1e-4)
    assert restored["max_pu"] == pytest.approx(original_summary["max_pu"], abs=1e-4)


def test_remove_shunt_disables_element():
    session = _load_and_solve()
    cap_name = "cap1"
    res = tools.remove_shunt(session, f"Capacitor.{cap_name}")
    assert res["ok"] is True
    assert res["data"]["circuit_modified"] is True
    removed = res["data"]["removed"]
    assert removed["class_name"] == "Capacitor"
    assert removed["action"] == "disabled"

    caps = session.list_capacitors()
    cap = next((c for c in caps if c["name"] == cap_name), None)
    assert cap is not None
    assert cap["enabled"] is False


def test_add_capacitor_unknown_bus():
    session = _load_and_solve()
    res = tools.add_capacitor(session, "no_such_bus", 100.0)
    assert res["ok"] is False
    assert "not found" in (res.get("error") or "")


def test_add_reactor_unknown_bus():
    session = _load_and_solve()
    res = tools.add_reactor(session, "no_such_bus", 100.0)
    assert res["ok"] is False
    assert "not found" in (res.get("error") or "")


def test_remove_shunt_unknown_name():
    session = _load_and_solve()
    res = tools.remove_shunt(session, "NoSuchElement.x")
    assert res["ok"] is False
    assert "not found" in (res.get("error") or "")


def test_selfcheck_unchanged():
    session = _load_and_solve()
    summary = session.get_summary()
    assert summary["bus_count"] == 16
    assert summary["element_count"] == 38
    assert summary["total_load_kw"] == pytest.approx(3466.0, abs=0.1)
    assert summary["losses_kw"] == pytest.approx(112.4, abs=0.1)
