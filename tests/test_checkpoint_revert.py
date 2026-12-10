"""S05 - checkpoint/revert/commit/apply_and_solve."""
from __future__ import annotations

from pathlib import Path

import pytest

from core.session import CircuitSession

REPO_ROOT = Path(__file__).resolve().parent.parent
IEEE13 = REPO_ROOT / "circuits" / "13Bus" / "IEEE13Nodeckt.dss"


@pytest.fixture(scope="module")
def solved() -> CircuitSession:
    session = CircuitSession()
    session.load_path(IEEE13, solve=True)
    return session


def _snapshot(session: CircuitSession) -> dict:
    data = session.get_data()
    summary = session.get_compact_voltages().get("summary", {})
    return {
        "total_load_kw": data.solution.get("total_load_kw", 0.0),
        "losses_kw": data.solution.get("losses_kw", 0.0),
        "min_pu": summary.get("min_pu", 0.0),
        "max_pu": summary.get("max_pu", 0.0),
        "violation_count": summary.get("violation_count", 0),
        "regulators": session.list_regulators(),
        "capacitors": session.list_capacitors(),
    }


def test_apply_and_revert_tap_exact(solved: CircuitSession):
    before = _snapshot(solved)
    regs = solved.list_regulators()
    if not regs:
        pytest.skip("no regulators in circuit")
    name = regs[0]["name"]
    original_tap = regs[0]["tap"]
    new_tap = original_tap + 1
    token = solved.checkpoint()
    try:
        delta = solved.apply_and_solve(lambda: solved.set_regulator_taps({name: new_tap}))
        assert delta.changed_items
        solved.revert(token)
        after = _snapshot(solved)
        assert after["total_load_kw"] == pytest.approx(before["total_load_kw"], abs=1e-9)
        assert after["losses_kw"] == pytest.approx(before["losses_kw"], abs=0.05)
        assert after["min_pu"] == pytest.approx(before["min_pu"], abs=1e-9)
        assert after["max_pu"] == pytest.approx(before["max_pu"], abs=1e-9)
        assert after["violation_count"] == before["violation_count"]
        assert after["regulators"] == before["regulators"]
        assert after["capacitors"] == before["capacitors"]
    finally:
        solved.set_regulator_taps({name: original_tap})
        solved.solve()


def test_nested_checkpoints(solved: CircuitSession):
    regs = solved.list_regulators()
    if not regs:
        pytest.skip("no regulators")
    name = regs[0]["name"]
    original_tap = regs[0]["tap"]
    token1 = solved.checkpoint()
    try:
        delta1 = solved.apply_and_solve(
            lambda: solved.set_regulator_taps({name: original_tap + 1})
        )
        token2 = solved.checkpoint()
        try:
            delta2 = solved.apply_and_solve(
                lambda: solved.set_regulator_taps({name: original_tap + 2})
            )
            assert delta2.changed_items
            solved.revert(token2)
            after2 = solved.get_compact_voltages()["summary"]
            assert after2["min_pu"] == pytest.approx(delta1.after["min_v"], abs=1e-6)
        finally:
            solved.revert(token1)
    finally:
        solved.set_regulator_taps({name: original_tap})
        solved.solve()


def test_failure_mid_change_reverts_cleanly(solved: CircuitSession):
    before = _snapshot(solved)

    def bad_change():
        raise ValueError("intentional failure")

    with pytest.raises(ValueError):
        solved.apply_and_solve(bad_change)

    after = _snapshot(solved)
    assert after["total_load_kw"] == pytest.approx(before["total_load_kw"], abs=1e-9)
    assert after["losses_kw"] == pytest.approx(before["losses_kw"], abs=0.05)
    assert after["min_pu"] == pytest.approx(before["min_pu"], abs=1e-9)
    assert after["max_pu"] == pytest.approx(before["max_pu"], abs=1e-9)
    assert after["violation_count"] == before["violation_count"]


def test_apply_and_solve_delta_fields(solved: CircuitSession):
    regs = solved.list_regulators()
    if not regs:
        pytest.skip("no regulators")
    name = regs[0]["name"]
    original_tap = regs[0]["tap"]
    token = solved.checkpoint()
    try:
        delta = solved.apply_and_solve(
            lambda: solved.set_regulator_taps({name: original_tap + 1})
        )
        assert isinstance(delta.changed_items, list)
        assert "min_v" in delta.before and "min_v" in delta.after
        assert "losses_kw" in delta.before and "losses_kw" in delta.after
        assert len(delta.top_affected_buses) <= 10
        solved.revert(token)
    finally:
        solved.set_regulator_taps({name: original_tap})
        solved.solve()


def test_commit_is_noop(solved: CircuitSession):
    token = solved.checkpoint()
    solved.commit(token)
    data = solved.get_data()
    assert data.buses
    solved.revert(token)
    data_after = solved.get_data()
    assert data_after.buses


def test_revert_restores_disabled_element(solved: CircuitSession):
    """S15: checkpoint/revert restores the enabled state of any element.

    The voltage-violation-analysis skill's DER-curtail trial disables an
    element that is not a shunt (capacitor and regulator state is
    restored by their own primitives), so the generic element-enabled
    capture added in S15 must bring it back. total_load_kw proves the
    load really left the circuit and came back.
    """
    before_kw = solved.get_data().solution.get("total_load_kw", 0.0)
    data = solved.get_data()
    target = next(e.full_name for e in data.elements if e.class_name == "Load")
    token = solved.checkpoint()
    try:
        info = solved.remove_shunt(target)
        assert info["action"] == "disabled"
        solved.solve()
        disabled_kw = solved.get_data().solution.get("total_load_kw", 0.0)
        assert disabled_kw < before_kw  # the load really left the circuit

        solved.revert(token)
        solved.solve()
        restored_kw = solved.get_data().solution.get("total_load_kw", 0.0)
        assert restored_kw == pytest.approx(before_kw, abs=1e-9)
    finally:
        solved.revert(token)
        solved.solve()
