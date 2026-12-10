"""Tests for S11: T10 add_der (DER generator tool)."""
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


def test_add_der_creates_generator_and_returns_delta():
    session = _load_and_solve()
    before = session.get_compact_voltages().get("summary", {})

    res = tools.add_der(session, "675", 500.0)
    assert res["ok"] is True
    assert res["data"]["circuit_modified"] is True
    assert res["data"]["name"].startswith("Generator.ai_gen_")
    assert any(
        item.get("full_name") == res["data"]["name"]
        for item in res["data"].get("changed_items", [])
        if item.get("change") == "added"
    )

    # The generator is live in the engine. The cached snapshot is stale until
    # the GUI calls refresh_snapshot() (app/ai_dock.py:335), which is what the
    # circuit_modified flag triggers; mirror that here to read the live element.
    session.refresh_snapshot()
    gen = next(
        (e for e in session.get_data().elements
         if e.full_name == res["data"]["name"]),
        None,
    )
    assert gen is not None
    assert gen.class_name.lower() == "generator"

    # Removing it (disable) restores the original solution.
    res2 = tools.remove_shunt(session, res["data"]["name"])
    assert res2["ok"] is True
    assert res2["data"]["circuit_modified"] is True

    session.solve()
    restored = session.get_compact_voltages().get("summary", {})
    assert restored["min_pu"] == pytest.approx(before["min_pu"], abs=1e-4)
    assert restored["max_pu"] == pytest.approx(before["max_pu"], abs=1e-4)


def test_add_der_unknown_bus():
    session = _load_and_solve()
    res = tools.add_der(session, "no_such_bus", 100.0)
    assert res["ok"] is False
    assert "not found" in (res.get("error") or "")


def test_add_der_nonpositive_kw():
    session = _load_and_solve()
    res = tools.add_der(session, "675", 0.0)
    assert res["ok"] is False
    assert "positive" in (res.get("error") or "")

    res = tools.add_der(session, "675", -50.0)
    assert res["ok"] is False


def test_add_der_unloaded_session():
    session = CircuitSession()
    res = tools.add_der(session, "675", 100.0)
    assert res["ok"] is False
    assert "load_circuit" in (res.get("hint") or "")


def test_add_der_unsolved_session():
    session = CircuitSession()
    tools.load_circuit(session, "13Bus/IEEE13Nodeckt.dss")
    session.circuit_data.solution["converged"] = False
    assert session.is_solved is False
    res = tools.add_der(session, "675", 100.0)
    assert res["ok"] is False
    assert res["hint"] == "Call solve_powerflow first."


def test_add_der_overvoltage_on_weak_bus():
    """A large kW injection on a weak bus creates an overvoltage violation.

    Asserts on a computed case rather than a magic number: the delta must
    report at least one new violation and the max voltage must rise.
    """
    session = _load_and_solve()
    before = session.get_compact_voltages().get("summary", {})

    res = tools.add_der(session, "675", 2000.0)
    assert res["ok"] is True
    after = session.get_compact_voltages().get("summary", {})
    assert after["max_pu"] > before["max_pu"]
    assert res["data"]["new_violations"], (
        "expected at least one new overvoltage violation from a 2 MW injection"
    )

    # Clean up so the circuit is unchanged afterwards.
    tools.remove_shunt(session, res["data"]["name"])
    session.solve()


def test_add_der_marks_session_ai_modified():
    session = _load_and_solve()
    res = tools.add_der(session, "675", 100.0)
    assert res["ok"] is True
    # The tool's own envelope carries the mutation flag the GUI reads to
    # trigger READY_AI_MODIFIED and the snapshot refresh.
    assert res["data"]["circuit_modified"] is True
    # The generator is live in the engine. The cached snapshot is stale until the
    # GUI calls refresh_snapshot() (app/ai_dock.py:335), which is what the
    # circuit_modified flag triggers; mirror that here to read the live element.
    session.refresh_snapshot()
    assert any(
        e.full_name == res["data"]["name"]
        for e in session.get_data().elements
    )

    tools.remove_shunt(session, res["data"]["name"])
    session.solve()


def test_add_der_revert_is_exact():
    """apply_and_solve reverts on exception, leaving the circuit unchanged.

    OpenDSS cannot delete elements, so the reverted generator is left behind
    disabled rather than removed; the revert contract is that the live
    solution (voltages, losses) is unchanged and the element is off.
    """
    session = _load_and_solve()
    summary_before = session.get_compact_voltages().get("summary", {})

    def _boom():
        session.create_generator("675", 100.0)
        raise RuntimeError("simulated failure")

    with pytest.raises(RuntimeError):
        session.apply_and_solve(_boom)

    # OpenDSS cannot delete elements, so the reverted generator is left behind
    # disabled rather than removed. Confirm the engine state directly.
    import opendssdirect as dss
    assert "ai_gen_1" in dss.Generators.AllNames()
    dss.Generators.Name("ai_gen_1")
    assert dss.CktElement.Enabled() is False

    session.solve()
    summary_after = session.get_compact_voltages().get("summary", {})
    assert summary_after["min_pu"] == pytest.approx(summary_before["min_pu"], abs=1e-4)
    assert summary_after["max_pu"] == pytest.approx(summary_before["max_pu"], abs=1e-4)


def test_selfcheck_unchanged():
    session = _load_and_solve()
    summary = session.get_summary()
    assert summary["bus_count"] == 16
    assert summary["element_count"] == 38
    assert summary["total_load_kw"] == pytest.approx(3466.0, abs=0.1)
    assert summary["losses_kw"] == pytest.approx(112.4, abs=0.1)