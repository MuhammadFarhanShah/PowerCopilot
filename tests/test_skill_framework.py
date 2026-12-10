"""S06a - skill framework in Qt-free core."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

from core.skills.base import Skill, SkillReport
from core.skills.context import SkillContext
from core.skills.registry import SkillRegistry
from core.skills.runner import run_skill

REPO_ROOT = Path(__file__).resolve().parent.parent
IEEE13 = REPO_ROOT / "circuits" / "13Bus" / "IEEE13Nodeckt.dss"


@pytest.fixture(scope="module")
def registry() -> SkillRegistry:
    reg = SkillRegistry()
    yield reg
    SkillRegistry.__init__ = lambda self: None  # reset class-level state if any


class _NoopSkill(Skill):
    id = "noop"
    title = "No-op Skill"
    when_to_use = "For report shape tests only"
    mutates = False

    def run(self, ctx: SkillContext, params: dict[str, Any]) -> SkillReport:
        return SkillReport(
            steps=["measured", "computed"],
            before={"min_v": 1.0},
            after={"min_v": 1.0},
            actions=[{"type": "noop"}],
            verified=True,
            applied=False,
            recommendation="nothing to do",
            next_skill=None,
        )


class _DeterministicSkill(Skill):
    id = "deterministic"
    title = "Deterministic Skill"
    when_to_use = "Returns the same report every time"
    mutates = False

    def run(self, ctx: SkillContext, params: dict[str, Any]) -> SkillReport:
        return SkillReport(
            steps=["step_a", "step_b"],
            before={"x": params.get("seed", 0)},
            after={"x": params.get("seed", 0) + 1},
            actions=[{"seed": params.get("seed", 0)}],
            verified=True,
            applied=False,
            recommendation="deterministic",
            next_skill="none",
        )


class _TimeBudgetSkill(Skill):
    id = "time_budget"
    title = "Time Budget Skill"
    when_to_use = "Loops until the time budget is exhausted"
    mutates = False

    def run(self, ctx: SkillContext, params: dict[str, Any]) -> SkillReport:
        steps = []
        i = 0
        while ctx.remaining_budget() > 0:
            steps.append(f"iteration_{i}")
            i += 1
            if i >= 10000:
                break
        steps.append(f"stopped_after_{i}_iterations")
        return SkillReport(steps=steps, verified=True)


class _CancelableSkill(Skill):
    id = "cancelable"
    title = "Cancelable Skill"
    when_to_use = "Loops until cancelled"
    mutates = False

    def run(self, ctx: SkillContext, params: dict[str, Any]) -> SkillReport:
        steps = []
        i = 0
        while not ctx.cancelled():
            steps.append(f"iteration_{i}")
            i += 1
            if i >= 10000:
                break
        steps.append(f"cancelled_after_{i}_iterations")
        return SkillReport(steps=steps, verified=True)


class _FailingSkill(Skill):
    id = "failing"
    title = "Failing Skill"
    when_to_use = "Always raises after touching the session"
    mutates = True

    def run(self, ctx: SkillContext, params: dict[str, Any]) -> SkillReport:
        regs = ctx.session.list_regulators()
        if regs:
            original = regs[0]["tap"]
            ctx.session.set_regulator_taps({regs[0]["name"]: original + 1})
        raise ValueError("deliberate failure")


def test_report_shape() -> None:
    reg = SkillRegistry()
    reg.register(_NoopSkill)
    skill = reg.get("noop")
    ctx = SkillContext(session=None, checkpoint=lambda: None, revert=lambda t: None, commit=lambda t: None)
    report = run_skill(skill, ctx, {})
    assert report.steps == ["measured", "computed"]
    assert report.before == {"min_v": 1.0}
    assert report.after == {"min_v": 1.0}
    assert report.actions == [{"type": "noop"}]
    assert report.verified is True
    assert report.applied is False
    assert report.recommendation == "nothing to do"
    assert report.next_skill is None


def test_time_budget_stops_long_skill() -> None:
    reg = SkillRegistry()
    reg.register(_TimeBudgetSkill)
    skill = reg.get("time_budget")
    ctx = SkillContext(
        session=None,
        checkpoint=lambda: None,
        revert=lambda t: None,
        commit=lambda t: None,
        time_budget_s=0.01,
    )
    report = run_skill(skill, ctx, {})
    assert any("stopped_after" in s for s in report.steps)
    assert report.verified is True


def test_cancel_stops_skill() -> None:
    cancel_flag = {"stop": True}

    def cancelled() -> bool:
        return cancel_flag["stop"]

    reg = SkillRegistry()
    reg.register(_CancelableSkill)
    skill = reg.get("cancelable")
    ctx = SkillContext(
        session=None,
        checkpoint=lambda: None,
        revert=lambda t: None,
        commit=lambda t: None,
        cancelled=cancelled,
    )
    report = run_skill(skill, ctx, {})
    assert any("cancelled_after" in s for s in report.steps)
    assert report.verified is True


def test_exception_gives_error_and_revert() -> None:
    from core.session import CircuitSession

    session = CircuitSession()
    session.load_path(IEEE13, solve=True)
    regs = session.list_regulators()
    if not regs:
        pytest.skip("no regulators in circuit")
    name = regs[0]["name"]
    original_tap = regs[0]["tap"]

    reg = SkillRegistry()
    reg.register(_FailingSkill)
    skill = reg.get("failing")
    ctx = SkillContext(
        session=session,
        checkpoint=session.checkpoint,
        revert=session.revert,
        commit=session.commit,
    )
    report = run_skill(skill, ctx, {})

    assert report.verified is False
    assert report.applied is False
    assert "deliberate failure" in report.recommendation
    assert session.list_regulators()[0]["tap"] == original_tap


def test_two_runs_identical() -> None:
    reg = SkillRegistry()
    reg.register(_DeterministicSkill)
    skill = reg.get("deterministic")
    ctx1 = SkillContext(session=None, checkpoint=lambda: None, revert=lambda t: None, commit=lambda t: None)
    ctx2 = SkillContext(session=None, checkpoint=lambda: None, revert=lambda t: None, commit=lambda t: None)
    report1 = run_skill(skill, ctx1, {"seed": 42})
    report2 = run_skill(skill, ctx2, {"seed": 42})
    assert report1.steps == report2.steps
    assert report1.before == report2.before
    assert report1.after == report2.after
    assert report1.actions == report2.actions
    assert report1.recommendation == report2.recommendation
