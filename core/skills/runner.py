"""Thin runner that wraps a skill call with checkpoint/revert and error handling."""
from __future__ import annotations

from typing import Any

from core.skills.base import Skill, SkillReport
from core.skills.context import SkillContext


def run_skill(
    skill_cls: type[Skill],
    ctx: SkillContext,
    params: dict[str, Any],
) -> SkillReport:
    ctx.start_timer()
    token = ctx.checkpoint() if skill_cls.mutates else None
    try:
        skill = skill_cls()
        report = skill.run(ctx, params)
        return report
    except Exception as exc:
        if skill_cls.mutates and token is not None:
            ctx.revert(token)
        return SkillReport(
            steps=[f"error: {exc}"],
            verified=False,
            applied=False,
            recommendation=f"Skill failed: {exc}",
        )
