"""S06b — the run_skill gateway: registration, dispatch, progress, cancel, guard.

Verifies that skills are reachable ONLY through the single run_skill tool, that
the dispatcher passes progress/cancel callbacks and the time budget, that the
ENGINE_LOCK is held for the whole run, and that SkillReport is trimmed for the
model while the full report stays for the GUI.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest
from unittest.mock import MagicMock

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from core.engine_lock import engine_lock_is_held
from core.session import CircuitSession
from core.skills import (
    Skill,
    SkillReport,
    get_registry,
    reset_registry,
    skill_report_to_model_facing,
)
from core.skills.context import SkillContext
from mcp_server.server import (
    PROFILE_IN_APP,
    PROFILE_STANDALONE,
    create_server,
)
from tools.ollama_utils import execute_session_tool

IEEE13 = PROJECT_ROOT / "circuits" / "13Bus" / "IEEE13Nodeckt.dss"


# ---------------------------------------------------------------------------
# Dummy skills for testing
# ---------------------------------------------------------------------------

class _DummySkill(Skill):
    id = "dummy_test_skill"
    title = "Dummy Test Skill"
    when_to_use = "For S06b gateway tests only"
    mutates = False

    def run(self, ctx: SkillContext, params: dict) -> SkillReport:
        target = params.get("message", "done")
        if params.get("progress"):
            ctx.progress(target, 0.5)
        check_lock = params.get("check_lock", False)
        lock_held = engine_lock_is_held() if check_lock else None
        return SkillReport(
            steps=[target],
            before={"lock_held_inside_skill": lock_held},
            after={"lock_held_inside_skill": lock_held},
            actions=[{"type": "noop", "detail": "no-op"}],
            verified=True,
            applied=False,
            recommendation="nothing to do",
        )


class _CancelableSkill(Skill):
    id = "cancelable_test_skill"
    title = "Cancelable Test Skill"
    when_to_use = "Loops until cancelled"
    mutates = False

    def run(self, ctx: SkillContext, params: dict) -> SkillReport:
        steps = []
        i = 0
        while not ctx.cancelled():
            steps.append(f"iteration_{i}")
            i += 1
            if i >= 10000:
                break
        steps.append(f"cancelled_after_{i}_iterations")
        return SkillReport(steps=steps, verified=True)


class _TimeBudgetSkill(Skill):
    id = "time_budget_test_skill"
    title = "Time Budget Test Skill"
    when_to_use = "Loops until the time budget is exhausted"
    mutates = False

    def run(self, ctx: SkillContext, params: dict) -> SkillReport:
        start = ctx.remaining_budget()
        steps = [f"running_with_{start:.3f}s_remaining"]
        i = 0
        while ctx.remaining_budget() > 0:
            i += 1
            if i >= 10000:
                break
        steps.append(f"stopped_after_{i}_iterations")
        return SkillReport(
            steps=steps,
            before={"budget_s": start},
            after={"budget_s": ctx.remaining_budget()},
            verified=True,
        )


class _ProgressSkill(Skill):
    id = "progress_test_skill"
    title = "Progress Test Skill"
    when_to_use = "Reports progress to the dock"
    mutates = False

    def run(self, ctx: SkillContext, params: dict) -> SkillReport:
        ctx.progress("starting", 0.0)
        ctx.progress("halfway", 0.5)
        ctx.progress("done", 1.0)
        return SkillReport(steps=["progressed"], verified=True)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def ieee13_session() -> CircuitSession:
    session = CircuitSession()
    session.load_path(IEEE13, solve=False)
    session.solve()
    return session


@pytest.fixture
def clean_registry():
    """Provide a fresh registry for each test, reset afterward."""
    reg = reset_registry()
    yield reg
    reset_registry()


# ---------------------------------------------------------------------------
# Profile registration tests
# ---------------------------------------------------------------------------

def _registered_names(profile: str) -> list[str]:
    import asyncio
    server = create_server(profile=profile)
    tools_list = asyncio.run(server.list_tools())
    return sorted(t.name for t in tools_list)


def test_run_skill_registered_in_in_app_profile():
    assert "run_skill" in _registered_names(PROFILE_IN_APP)


def test_run_skill_registered_in_standalone_profile():
    assert "run_skill" in _registered_names(PROFILE_STANDALONE)


def test_in_app_profile_still_excludes_the_four():
    names = _registered_names(PROFILE_IN_APP)
    assert not {"load_circuit", "solve_powerflow",
                "get_all_bus_voltages", "load_solve_getvoltages"} & set(names)


# ---------------------------------------------------------------------------
# Guard test: no skill ID appears as a top-level tool name
# ---------------------------------------------------------------------------

def test_guard_no_skill_id_appears_as_top_level_tool(clean_registry):
    """S06b guard test: a registered skill ID must NOT become a tool name.

    The plan (1.5) says "a skill disguised as a tool" is the defect S14 fixes;
    this test enforces that, starting now, no skill ID can sneak in as a tool.
    """
    clean_registry.register(_DummySkill)
    skill_id = _DummySkill.id

    for profile in (PROFILE_IN_APP, PROFILE_STANDALONE):
        names = _registered_names(profile)
        assert skill_id not in names, (
            f"Guard failed: skill '{skill_id}' appears as a top-level tool "
            f"in {profile} profile"
        )
        assert "run_skill" in names


# ---------------------------------------------------------------------------
# End-to-end dispatch tests
# ---------------------------------------------------------------------------

def test_run_skill_dummy_skill_end_to_end(ieee13_session, clean_registry):
    """A dummy skill runs end-to-end through execute_session_tool."""
    clean_registry.register(_DummySkill)

    res = execute_session_tool(
        ieee13_session, "run_skill",
        {"skill": "dummy_test_skill", "params": {"message": "hello"}},
    )
    assert res["ok"] is True, res
    data = res["data"]
    assert data["applied"] is False
    assert data["verified"] is True
    assert data["steps"] == ["hello"]
    assert data["actions"] == [{"type": "noop", "detail": "no-op"}]


def test_run_skill_unknown_skill_returns_error(ieee13_session, clean_registry):
    """An unknown skill ID returns a plain-words error with a hint."""
    res = execute_session_tool(
        ieee13_session, "run_skill",
        {"skill": "nonexistent_skill", "params": {}},
    )
    assert res["ok"] is False
    assert "nonexistent_skill" in res["error"]
    assert res["hint"] is not None


def test_run_skill_no_available_skills_hint(ieee13_session, clean_registry):
    """When no skills are registered, the hint says so explicitly."""
    res = execute_session_tool(
        ieee13_session, "run_skill",
        {"skill": "anything", "params": {}},
    )
    assert res["ok"] is False
    assert "currently registered" in res["hint"]


def test_run_skill_requires_loaded_circuit():
    """run_skill refuses when no circuit is loaded."""
    session = CircuitSession()
    res = execute_session_tool(
        session, "run_skill", {"skill": "dummy", "params": {}},
    )
    assert res["ok"] is False
    assert "No circuit is loaded" in res["error"]


def test_run_skill_requires_solved_circuit():
    """run_skill refuses when the circuit is loaded but not solved."""
    session = MagicMock(spec=CircuitSession)
    session.is_loaded = True
    session.is_solved = False
    res = execute_session_tool(
        session, "run_skill", {"skill": "dummy", "params": {}},
    )
    assert res["ok"] is False
    assert "not been solved" in res["error"]


# ---------------------------------------------------------------------------
# Lock policy: ENGINE_LOCK is held during the skill
# ---------------------------------------------------------------------------

def test_run_skill_holds_engine_lock(ieee13_session, clean_registry):
    """The skill runs inside ENGINE_LOCK — engine_lock_is_held() is True inside."""
    clean_registry.register(_DummySkill)

    res = execute_session_tool(
        ieee13_session, "run_skill",
        {"skill": "dummy_test_skill", "params": {"check_lock": True}},
    )
    assert res["ok"] is True
    assert res["data"]["before"]["lock_held_inside_skill"] is True
    assert res["data"]["after"]["lock_held_inside_skill"] is True


# ---------------------------------------------------------------------------
# Progress callback
# ---------------------------------------------------------------------------

def test_run_skill_progress_callback_called(ieee13_session, clean_registry):
    """The dispatcher passes the progress callback through to the skill."""
    clean_registry.register(_ProgressSkill)

    calls: list[tuple[str, float]] = []

    def cb(msg: str, frac: float) -> None:
        calls.append((msg, frac))

    res = execute_session_tool(
        ieee13_session, "run_skill",
        {"skill": "progress_test_skill", "params": {}},
        progress=cb,
    )
    assert res["ok"] is True
    assert calls == [("starting", 0.0), ("halfway", 0.5), ("done", 1.0)]


# ---------------------------------------------------------------------------
# Cancel
# ---------------------------------------------------------------------------

def test_run_skill_cancel_stops_skill(ieee13_session, clean_registry):
    """A pre-set cancel flag stops the skill immediately through run_skill."""
    clean_registry.register(_CancelableSkill)

    res = execute_session_tool(
        ieee13_session, "run_skill",
        {"skill": "cancelable_test_skill", "params": {}},
        cancelled=lambda: True,
    )
    assert res["ok"] is True
    data = res["data"]
    assert any("cancelled_after" in s for s in data["steps"])
    # The cancel flag was True from the start, so the loop body never ran.
    assert len(data["steps"]) == 1


# ---------------------------------------------------------------------------
# Time budget
# ---------------------------------------------------------------------------

def test_run_skill_time_budget_stops_long_skill(ieee13_session, clean_registry):
    """A short time budget stops the looping skill."""
    clean_registry.register(_TimeBudgetSkill)

    res = execute_session_tool(
        ieee13_session, "run_skill",
        {"skill": "time_budget_test_skill", "params": {}},
        time_budget_s=0.01,
    )
    assert res["ok"] is True
    data = res["data"]
    assert any("stopped_after" in s for s in data["steps"])


def test_run_skill_time_budget_field_records_zero(ieee13_session, clean_registry):
    """The time-budget skill's after dict records the remaining budget (0)."""
    clean_registry.register(_TimeBudgetSkill)

    res = execute_session_tool(
        ieee13_session, "run_skill",
        {"skill": "time_budget_test_skill", "params": {}},
        time_budget_s=0.01,
    )
    data = res["data"]
    assert "budget_s" in data["before"]
    assert data["before"]["budget_s"] == pytest.approx(0.01, abs=0.001)
    assert data["after"]["budget_s"] < 0.01


# ---------------------------------------------------------------------------
# Model-facing trimming
# ---------------------------------------------------------------------------

def test_skill_report_to_model_facing_omits_actions():
    """actions are omitted (replaced by a count); everything else is kept."""
    report = SkillReport(
        steps=["a", "b"],
        before={"x": 1},
        after={"x": 2},
        actions=[{"t": "1"}, {"t": "2"}, {"t": "3"}],
        verified=True,
        applied=False,
        recommendation="ok",
        next_skill="other",
    )
    trimmed = skill_report_to_model_facing(report)
    assert "actions" not in trimmed
    assert trimmed["actions_count"] == 3
    assert "actions_truncated" not in trimmed
    assert trimmed["steps"] == ["a", "b"]
    assert trimmed["before"] == {"x": 1}
    assert trimmed["after"] == {"x": 2}
    assert trimmed["verified"] is True
    assert trimmed["applied"] is False
    assert trimmed["recommendation"] == "ok"
    assert trimmed["next_skill"] == "other"


def test_skill_report_to_model_facing_truncates_many_actions():
    """More than the cap of actions gets a truncation flag."""
    actions = [{"i": i} for i in range(10)]
    report = SkillReport(steps=["x"], actions=actions, verified=True)
    trimmed = skill_report_to_model_facing(report)
    assert "actions" not in trimmed
    assert trimmed["actions_count"] == 10
    assert trimmed["actions_truncated"] is True


def test_skill_report_to_model_facing_no_mutation():
    """The original report is untouched by the trim."""
    report = SkillReport(
        steps=["a"],
        actions=[{"t": "1"}],
        verified=True,
    )
    _ = skill_report_to_model_facing(report)
    assert len(report.actions) == 1
    assert report.actions[0] == {"t": "1"}


def test_skill_report_to_model_facing_accepts_dict():
    """The function also accepts a plain dict (asdict(SkillReport))."""
    report_dict = {
        "steps": ["a"],
        "before": {"x": 1},
        "after": {"x": 2},
        "actions": [{"t": "1"}],
        "verified": True,
        "applied": False,
        "recommendation": "ok",
        "next_skill": None,
    }
    trimmed = skill_report_to_model_facing(report_dict)
    assert "actions" not in trimmed
    assert trimmed["actions_count"] == 1
    assert trimmed["before"] == {"x": 1}


def test_skill_report_to_model_facing_no_actions():
    """When there are zero actions, actions_count is 0 and no truncation flag."""
    report = SkillReport(steps=["x"], verified=True, applied=False)
    trimmed = skill_report_to_model_facing(report)
    assert "actions" not in trimmed
    assert trimmed["actions_count"] == 0
    assert "actions_truncated" not in trimmed


# ---------------------------------------------------------------------------
# Dock integration: model-facing content trims run_skill, full goes to GUI
# ---------------------------------------------------------------------------

def test_dock_model_facing_content_trims_run_skill(ieee13_session, clean_registry, monkeypatch):
    """The dock sends a trimmed SkillReport to the model, full report to the GUI."""
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])

    clean_registry.register(_DummySkill)

    from app import ai_dock as ai_dock_mod

    full = execute_session_tool(
        ieee13_session, "run_skill",
        {"skill": "dummy_test_skill", "params": {"message": "test"}},
    )
    assert full["ok"] is True
    assert "actions" in full["data"], "full report must carry actions"

    def _stub(session, name, args, **kw):
        return full

    monkeypatch.setattr(ai_dock_mod, "execute_session_tool", _stub)

    worker = ai_dock_mod.AIAssistantWorker(
        session=ieee13_session,
        messages=[{"role": "user", "content": "run a test skill"}],
        tools_schema=[],
    )
    emitted: list[dict] = []
    worker.tool_executed.connect(lambda name, args, res, ok: emitted.append(res))

    worker._run_tool("run_skill", {"skill": "dummy_test_skill", "params": {}})

    message = worker._messages[-1]
    model_copy = json.loads(message["content"])
    assert message["role"] == "tool"
    assert message["tool_name"] == "run_skill"
    assert "actions" not in model_copy["data"], "model must not see the actions list"
    assert model_copy["data"]["actions_count"] == 1
    assert model_copy["data"]["verified"] is True

    # The GUI/tool-call panel gets the full report, unchanged.
    assert emitted == [full]
    assert "actions" in emitted[0]["data"]


def test_dock_after_run_skill_refreshes_on_applied(ieee13_session, clean_registry, monkeypatch):
    """When a skill returns applied=True, the dock emits circuit_state_changed."""
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])

    clean_registry.register(_DummySkill)

    from app import ai_dock as ai_dock_mod

    mutated_res = {
        "ok": True,
        "data": {
            "steps": ["change"],
            "before": {},
            "after": {},
            "actions": [{"type": "tap"}],
            "verified": True,
            "applied": True,
            "recommendation": "applied",
            "next_skill": None,
        },
        "units": {},
        "error": None,
        "hint": "changes applied",
    }

    monkeypatch.setattr(ai_dock_mod, "execute_session_tool",
                        lambda *a, **kw: mutated_res)

    worker = ai_dock_mod.AIAssistantWorker(
        session=ieee13_session,
        messages=[{"role": "user", "content": "apply a mutation"}],
        tools_schema=[],
    )
    events: list[str] = []
    worker.circuit_state_changed.connect(events.append)

    worker._run_tool("run_skill", {"skill": "dummy_test_skill", "params": {}})
    assert events == ["run_skill"], f"expected circuit_state_changed, got {events}"
