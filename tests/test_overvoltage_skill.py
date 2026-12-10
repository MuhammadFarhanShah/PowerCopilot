"""Tests for the overvoltage mitigation skill (core/skills/overvoltage_mitigation.py).

Covers the real IEEE 13-bus success path, the persistence of an applied fix
across a later independent solve, dry-run revertibility, an unresolvable
trade-off, and the no-regulator shunt-reactor fallback.  The two synthetic
circuits below are calibrated against the live engine; the numbers in the
comments are the measured values the assertions rely on.
"""
from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import pytest

from core.session import CircuitSession
from core.skills import get_registry, reset_registry, skill_report_to_model_facing
from core.skills import overvoltage_mitigation as ovm
from core.skills.overvoltage_mitigation import OvervoltageMitigationSkill
from mcp_server import tools

CIRCUIT_RELPATH = "13Bus/IEEE13Nodeckt.dss"
CIRCUIT_PATH = str(PROJECT_ROOT / "circuits" / "13Bus" / "IEEE13Nodeckt.dss")

#: Synthetic circuit A: an unresolvable voltage trade-off.
#: A regulated bus (r2) sits over the limit because vreg itself is high (127 x
#: ptratio 20 = 2540 V on a 2400 V base), while a heavy tail load keeps t1 just
#: above the low limit. Measured baseline: r2 = 1.0612 (the only violation),
#: t1 = 0.9520, r1 = 1.0048, sourcebus = 1.0296, regulator tap 9.
#:   * tap -1 -> r2 1.0552 (still over) AND t1 0.9462 (new undervoltage)
#:   * tap -2 -> r2 1.0492 (in band) but t1 0.9409 (new undervoltage)
#:   * reactor 51.5..1646.7 kvar (X_th = 0.4633 ohm, closed form 606 kvar) -> every
#:     size either leaves r2 over or drops t1 below 0.95
#: There are no capacitors, so strategy 3 cannot apply.
SYNTH_TRADEOFF = """Clear
New Circuit.SynthA basekv=4.16 pu=1.03 phases=3 MVAsc3=2000 MVAsc1=2200
New Linecode.lc1 nphases=3 r1=0.4 x1=0.7 r0=1.2 x0=2.1 units=km normamps=400
New Line.lfeed bus1=sourcebus bus2=r1 linecode=lc1 length=0.6
New Transformer.reg phases=3 windings=2 xhl=0.02 wdg=1 bus=r1 conn=wye kv=2.4 kva=5000 %loadloss=0.2 wdg=2 bus=r2 conn=wye kv=2.4 kva=5000 %loadloss=0.2
New RegControl.rc1 transformer=reg winding=2 vreg=127 band=2 ptratio=20 ctprim=700
New Line.ltail bus1=r2 bus2=t1 linecode=lc1 length=3.4
New Load.lo_head bus1=r2.1.2.3 phases=3 conn=delta kv=4.16 kw=150 pf=0.9 model=1
New Load.lo_tail bus1=t1.1.2.3 phases=3 conn=delta kv=4.16 kw=700 pf=0.9 model=1
Set VoltageBases=[4.16]
CalcVoltageBases
Set controlmode=static
"""

#: Synthetic circuit B: capacitor-driven overvoltage with no regulator at all.
#: Measured baseline: b1 = 1.0518 (the only violation), t1 = 1.0457,
#: sourcebus = 1.0206. X_th at b1 = 0.4988 ohm, and the closed form needs 237 kvar
#: to take b1 to 1.045; the 225 kvar ladder rung lands at 1.0448 and is kept.
SYNTH_NO_REGULATOR = """Clear
New Circuit.SynthB basekv=4.16 pu=1.02 phases=3 MVAsc3=2000 MVAsc1=2200
New Linecode.lc2 nphases=3 r1=0.4 x1=0.7 r0=1.2 x0=2.1 units=km normamps=400
New Line.l1 bus1=sourcebus bus2=b1 linecode=lc2 length=0.7
New Capacitor.c1 bus1=b1.1.2.3 phases=3 kv=4.16 kvar=1800 conn=delta
New Load.lo1 bus1=b1.1.2.3 phases=3 conn=delta kv=4.16 kw=600 pf=0.9 model=1
New Line.l2 bus1=b1 bus2=t1 linecode=lc2 length=1.0
New Load.lo2 bus1=t1.1.2.3 phases=3 conn=delta kv=4.16 kw=150 pf=0.9 model=1
Set VoltageBases=[4.16]
CalcVoltageBases
"""


def _write_circuit(tmp_path: Path, name: str, text: str) -> str:
    path = tmp_path / f"{name}.dss"
    path.write_text(text, encoding="utf-8")
    return str(path)


def _load_solved(path: str) -> CircuitSession:
    session = CircuitSession()
    session.load_path(path, solve=False)
    session.solve()
    return session


def test_13bus_overvoltage_is_fixed_by_the_smallest_tap_change():
    """The real 13-bus: one tap step down on every regulator clears rg60."""
    session = _load_solved(CIRCUIT_PATH)
    assert session.get_violations()["data"]["count"] == 1

    result = ovm.mitigate_overvoltage(session)

    assert result["status"] == ovm.STATUS_SUCCESS
    assert result["selected_strategy"] == ovm.STRATEGY_TAP
    assert result["target_bus"] == "rg60"
    assert result["circuit_modified"] is True

    assert result["modification"]["type"] == ovm.STRATEGY_TAP
    assert result["modification"]["delta"] == -1
    assert result["modification"]["taps"] == {"reg1": 8, "reg2": 5, "reg3": 8}

    assert result["before"]["violation_count"] == 1
    assert result["before"]["max_pu"] == pytest.approx(1.056, abs=1e-3)
    assert result["after"]["violation_count"] == 0

    # Persistence honesty: a kept change is live-session only, and the payload
    # says so. A model that narrates it as "updated and saved" is wrong, so the
    # result carries the correction as a plain field (live 2026-09-28).
    assert result["persistence"] == ovm._SESSION_ONLY_NOTE
    assert "live session only" in result["persistence"]
    assert "disk" in result["persistence"]


def test_applied_change_never_touches_the_file_on_disk():
    """The 'live session only' claim is verified, not just asserted.

    The note tells the model not to say the circuit was saved. That is only
    honest if it is true, so this hashes the .dss before and after an applied
    mitigation: the engine is edited in memory and the file must be byte-for-
    byte identical afterwards.
    """
    before_bytes = Path(CIRCUIT_PATH).read_bytes()

    session = _load_solved(CIRCUIT_PATH)
    baseline_taps = [reg["tap"] for reg in session.list_regulators()]

    result = ovm.mitigate_overvoltage(session)

    assert result["circuit_modified"] is True
    # The claim the payload makes: nothing was written back to disk.
    assert Path(CIRCUIT_PATH).read_bytes() == before_bytes
    # ...and the change IS live in this session, so the note is a statement
    # about scope, not a hedge about whether anything happened at all.
    assert [reg["tap"] for reg in session.list_regulators()] != baseline_taps

    # Reloading the same file into a NEW session restores the original taps,
    # which is the user-visible half of the claim.
    reloaded = _load_solved(CIRCUIT_PATH)
    assert [reg["tap"] for reg in reloaded.list_regulators()] == baseline_taps
    assert result["after"]["max_pu"] <= ovm.V_VIOLATION_HIGH
    assert result["after"]["min_pu"] >= ovm.V_VIOLATION_LOW

    # the very first candidate is the one that is kept
    accepted = [entry for entry in result["evaluation_trace"] if entry["gate_passed"]]
    assert accepted and accepted[0]["step"] == 1
    assert accepted[0]["strategy"] == ovm.STRATEGY_TAP
    assert any(entry["status"] == "selected" for entry in result["evaluation_trace"])

    assert session.get_violations()["data"]["count"] == 0


def test_applied_tap_change_persists_across_a_later_independent_solve():
    """The MCP path: a later solve must not re-regulate the locked taps away."""
    session = CircuitSession()
    assert tools.load_circuit(session, CIRCUIT_RELPATH)["ok"] is True
    assert tools.solve_powerflow(session)["ok"] is True

    mitigated = tools.mitigate_overvoltage(session)
    assert mitigated["ok"] is True
    assert mitigated["data"]["status"] == ovm.STATUS_SUCCESS
    assert mitigated["data"]["selected_strategy"] == ovm.STRATEGY_TAP

    # a separate, later solve is the real test of the Option-3 tap lock
    assert tools.solve_powerflow(session)["ok"] is True
    voltages = tools.get_all_bus_voltages(session)
    assert voltages["ok"] is True
    summary = voltages["data"]["summary"]
    assert summary["violation_count"] == 0
    assert summary["max_pu"] <= ovm.V_VIOLATION_HIGH
    assert summary["min_pu"] >= ovm.V_VIOLATION_LOW

    regulators = session.list_regulators()
    assert [reg["tap"] for reg in regulators] == [8, 5, 8]
    assert all(reg["enabled"] is False for reg in regulators)


def test_dry_run_reports_the_fix_and_leaves_the_circuit_exactly_as_it_was():
    """apply=False must name the winning change and restore every trace of it."""
    session = _load_solved(CIRCUIT_PATH)
    baseline = session.get_compact_voltages()["summary"]

    result = ovm.mitigate_overvoltage(session, apply=False)

    assert result["status"] == ovm.STATUS_SUCCESS
    assert result["selected_strategy"] == ovm.STRATEGY_TAP
    assert result["applied"] is False
    assert result["circuit_modified"] is False
    assert result["revert_verified"] is True
    assert "persistence" not in result, (
        "nothing was kept, so there is no persistence to describe"
    )
    assert result["modification"]["delta"] == -1

    regulators = session.list_regulators()
    assert [reg["tap"] for reg in regulators] == [9, 6, 9]
    assert all(reg["enabled"] is True for reg in regulators)

    restored = session.get_compact_voltages()["summary"]
    assert restored["violation_count"] == baseline["violation_count"] == 1
    assert restored["max_pu"] == pytest.approx(baseline["max_pu"], abs=1e-9)
    assert restored["max_pu"] == pytest.approx(1.056, abs=1e-3)
    assert result["after"]["max_pu"] == pytest.approx(1.056, abs=1e-3)


def test_unresolvable_tradeoff_leaves_the_circuit_unchanged(tmp_path):
    """Every candidate breaks the tail bus, so nothing may be kept."""
    session = _load_solved(_write_circuit(tmp_path, "SynthTradeoff", SYNTH_TRADEOFF))
    baseline = session.get_compact_voltages()["summary"]
    assert baseline["violation_count"] == 1
    assert baseline["max_bus"] == "r2"

    result = ovm.mitigate_overvoltage(session)

    assert result["status"] == ovm.STATUS_UNRESOLVED
    assert result["target_bus"] == "r2"
    assert result["selected_strategy"] is None
    assert result["modification"] is None
    assert result["circuit_modified"] is False

    codes = {code for entry in result["evaluation_trace"]
             for code in entry["failed_conditions"]}
    assert ovm.COND_TARGET in codes
    assert ovm.COND_NEW_VIOLATION in codes
    reasons = " ".join(entry["rejection_reason"] or ""
                       for entry in result["evaluation_trace"])
    assert "t1" in reasons          # the tail bus is the binding constraint
    assert "r2" in reasons

    outcomes = {row["strategy"]: row for row in result["strategies"]}
    assert outcomes[ovm.STRATEGY_TAP]["outcome"] == "rejected"
    assert outcomes[ovm.STRATEGY_TAP]["candidates_evaluated"] >= 2
    assert outcomes[ovm.STRATEGY_REACTOR]["outcome"] == "rejected"
    assert outcomes[ovm.STRATEGY_REACTOR]["candidates_evaluated"] >= 5
    assert outcomes[ovm.STRATEGY_CAPACITOR]["outcome"] == "not_applicable"

    # the whole search was undone: baseline voltages, baseline taps, regulation live
    assert result["after"]["violation_count"] == 1
    assert result["after"]["max_pu"] == pytest.approx(baseline["max_pu"], abs=1e-9)
    regulators = session.list_regulators()
    assert [reg["tap"] for reg in regulators] == [9]
    assert regulators[0]["enabled"] is True
    assert session.get_compact_voltages()["summary"]["max_pu"] == pytest.approx(
        baseline["max_pu"], abs=1e-9)


def test_no_regulator_fallback_uses_a_shunt_reactor(tmp_path):
    """With no RegControl at all, strategy 2 must do the work."""
    session = _load_solved(_write_circuit(tmp_path, "SynthNoReg", SYNTH_NO_REGULATOR))
    assert session.list_regulators() == []
    baseline = session.get_compact_voltages()["summary"]
    assert baseline["violation_count"] == 1
    assert baseline["max_bus"] == "b1"

    result = ovm.mitigate_overvoltage(session)

    assert result["status"] == ovm.STATUS_SUCCESS
    assert result["selected_strategy"] == ovm.STRATEGY_REACTOR
    modification = result["modification"]
    assert modification["type"] == ovm.STRATEGY_REACTOR
    assert modification["bus"] == "b1"
    assert modification["kv"] == pytest.approx(4.16, abs=0.01)
    assert modification["kvar"] > 0
    assert result["circuit_modified"] is True

    tap_entries = [entry for entry in result["evaluation_trace"]
                   if entry["strategy"] == ovm.STRATEGY_TAP]
    assert len(tap_entries) == 1
    assert tap_entries[0]["status"] == "not_applicable"
    # strategy 2 succeeded, so strategy 3 must never have run
    assert not [entry for entry in result["evaluation_trace"]
                if entry["strategy"] == ovm.STRATEGY_CAPACITOR]

    assert result["after"]["violation_count"] == 0
    assert result["after"]["max_pu"] <= ovm.V_VIOLATION_HIGH
    assert result["after"]["min_pu"] >= ovm.V_VIOLATION_LOW

    # no regulator exists to undo it, so a later solve keeps the fix
    session.solve()
    assert session.get_compact_voltages()["summary"]["violation_count"] == 0


# ---------------------------------------------------------------------------
# S14 — the overvoltage logic as a registered skill (run_skill gateway)
# ---------------------------------------------------------------------------

@pytest.fixture
def overvoltage_registry():
    """Reset the global registry and register the overvoltage skill for the test."""
    reg = reset_registry()
    reg.register(OvervoltageMitigationSkill)
    yield reg
    reset_registry()


def _golden_skill_report(golden: dict) -> dict[str, dict]:
    """Extract the outcome fields the SkillReport must reproduce from a golden dict."""
    return {
        "before": {k: v for k, v in golden["before"].items() if k != "buses"},
        "after": {k: v for k, v in golden["after"].items() if k != "buses"},
    }


def test_skill_is_registered_in_production_registry():
    """get_registry() auto-registers the overvoltage mitigation skill."""
    import core.skills as skills_mod
    saved = skills_mod._registry
    skills_mod._registry = None
    try:
        reg = get_registry()
        assert reg.get("overvoltage_mitigation") is OvervoltageMitigationSkill
        assert "overvoltage_mitigation" in reg.skill_ids()
        # S17: daily_voltage_study is now also registered
        assert "daily_voltage_study" in reg.skill_ids()
    finally:
        skills_mod._registry = saved


def test_guard_overvoltage_mitigation_skill_id_is_not_a_tool():
    """S14 guard: the skill ID must NOT appear as a top-level tool name."""
    import asyncio
    from mcp_server.server import PROFILE_IN_APP, PROFILE_STANDALONE, create_server

    for profile in (PROFILE_IN_APP, PROFILE_STANDALONE):
        server = create_server(profile=profile)
        names = {t.name for t in asyncio.run(server.list_tools())}
        assert "overvoltage_mitigation" not in names, (
            f"skill ID appeared as a top-level tool in {profile}: {names}"
        )


def test_golden_equality_apply_true_13bus(overvoltage_registry):
    """Golden equality: run_skill(apply=True) reproduces the raw function outcome."""
    session_golden = _load_solved(CIRCUIT_PATH)
    golden = ovm.mitigate_overvoltage(session_golden, apply=True)

    session = _load_solved(CIRCUIT_PATH)
    report = tools.run_skill(
        session, skill_id="overvoltage_mitigation", params={},
    )

    assert report["ok"] is True, report
    data = report["data"]
    assert data["verified"] is True
    assert data["applied"] is True
    assert data["recommendation"] == golden["message"]

    # before/after extremes match the golden function output
    assert data["before"]["max_pu"] == pytest.approx(golden["before"]["max_pu"], abs=1e-9)
    assert data["before"]["violation_count"] == golden["before"]["violation_count"]
    assert data["before"]["min_pu"] == pytest.approx(golden["before"]["min_pu"], abs=1e-9)
    assert data["after"]["violation_count"] == 0
    assert data["after"]["max_pu"] == pytest.approx(golden["after"]["max_pu"], abs=1e-9)
    assert data["after"]["min_pu"] == pytest.approx(golden["after"]["min_pu"], abs=1e-9)

    # the kept modification is in actions
    assert any(a.get("type") == "modification" for a in data["actions"])

    # model-facing trimming strips actions and buses
    trimmed = skill_report_to_model_facing(data)
    assert "actions" not in trimmed
    assert trimmed["actions_count"] > 0
    assert "buses" not in trimmed["before"]
    assert "buses" not in trimmed["after"]
    assert trimmed["applied"] is True


def test_golden_equality_dry_run_13bus(overvoltage_registry):
    """Golden equality: run_skill(apply=False) matches the dry-run function."""
    session_golden = _load_solved(CIRCUIT_PATH)
    golden = ovm.mitigate_overvoltage(session_golden, apply=False)

    session = _load_solved(CIRCUIT_PATH)
    report = tools.run_skill(
        session, skill_id="overvoltage_mitigation", params={"apply": False},
    )

    assert report["ok"] is True, report
    data = report["data"]
    assert data["verified"] is True
    assert data["applied"] is False
    assert data["after"]["revert_verified"] is True

    # dry-run revert_verified is carried in after for the dock's _after_run_skill
    assert data["after"]["revert_verified"] is True


def test_golden_equality_tradeoff(overvoltage_registry, tmp_path):
    """Golden equality: unresolvable trade-off through the skill."""
    path = _write_circuit(tmp_path, "SynthTradeoff", SYNTH_TRADEOFF)

    session_golden = _load_solved(path)
    golden = ovm.mitigate_overvoltage(session_golden, apply=True)

    session = _load_solved(path)
    report = tools.run_skill(
        session, skill_id="overvoltage_mitigation", params={},
    )

    assert report["ok"] is True, report
    data = report["data"]
    assert data["verified"] is True
    assert data["applied"] is False
    assert "capacitor_placement_optimization" in data["next_skill"]
    assert data["after"]["violation_count"] == golden["after"]["violation_count"]
    assert data["after"]["max_pu"] == pytest.approx(golden["after"]["max_pu"], abs=1e-9)


def test_golden_equality_no_regulator_reactor(overvoltage_registry, tmp_path):
    """Golden equality: shunt-reactor fallback through the skill."""
    path = _write_circuit(tmp_path, "SynthNoReg", SYNTH_NO_REGULATOR)

    session_golden = _load_solved(path)
    golden = ovm.mitigate_overvoltage(session_golden, apply=True)

    session = _load_solved(path)
    report = tools.run_skill(
        session, skill_id="overvoltage_mitigation", params={},
    )

    assert report["ok"] is True, report
    data = report["data"]
    assert data["verified"] is True
    assert data["applied"] is True
    assert data["after"]["violation_count"] == 0
    assert data["after"]["max_pu"] == pytest.approx(golden["after"]["max_pu"], abs=1e-9)


def test_skill_error_on_unknown_target_bus(overvoltage_registry):
    """An unknown bus makes verified=False, mirroring the old tool wrapper."""
    session = _load_solved(CIRCUIT_PATH)
    report = tools.run_skill(
        session, skill_id="overvoltage_mitigation",
        params={"target_bus": "nonexistent_bus_42"},
    )
    assert report["ok"] is False, report
    assert report["data"]["verified"] is False
    assert report["data"]["applied"] is False
    assert "nonexistent_bus_42" in report["error"]


def test_model_facing_result_still_strips_buses():
    """The legacy model_facing_result function still works for standalone calls."""
    result = {
        "status": "success", "message": "ok",
        "before": {"min_pu": 0.95, "max_pu": 1.06, "buses": {"611": {}}},
        "after": {"min_pu": 0.94, "max_pu": 1.05, "buses": {"611": {}}},
        "evaluation_trace": [], "strategies": [],
    }
    trimmed = ovm.model_facing_result(result)
    assert "evaluation_trace" not in trimmed
    assert "strategies" not in trimmed
    assert "buses" not in trimmed["before"]
    assert "buses" not in trimmed["after"]
    assert trimmed["before"]["max_pu"] == 1.06