"""Skill base types: the Skill ABC, SkillReport, and model-facing trimming."""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import asdict, dataclass, field
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from core.skills.context import SkillContext


#: Fields of a SkillReport that may carry too much detail for the LLM.
#: Everything else is carried over unchanged, so a new small field reaches the
#: model automatically (derived by omission, not hand-maintained).
#:
#: `actions` is the bulky action list (kept as a count). `time`, `totals` and
#: `bus_voltages` are the RAW per-step time series a daily_voltage_study result
#: carries: 24+ arrays of per-bus voltages, which a summary does not need and
#: which must never reach the model (requirement 3). `buses` is the per-bus map,
#: stripped from before/after below.
_MODEL_FACING_OMISSIONS = ("actions", "time", "totals", "bus_voltages", "buses")

#: Hard cap on the number of action entries kept in the trimmed view.
_MAX_TRIMMED_ACTIONS = 5

#: Hard cap on the JSON size (bytes) of the model-facing view of any
#: SkillReport.  The model re-reads this on every round of a turn and on
#: the Groq free tier the whole request charges the per-minute budget that
#: decides whether the turn survives at all, so a skill whose compact view
#: balloons (per-bus tables, long step lists) must be caught here rather
#: than at the call site.  The full report is still carried for the GUI;
#: only the copy that reaches the model is bounded.
#:
#: 4 KiB is generous enough for the outcome (steps, before/after extremes,
#: recommendation) of every current skill and tight enough that a new
#: skill leaking a per-bus map or a long narration fails loudly.
MAX_MODEL_FACING_BYTES = 4096


@dataclass
class SkillReport:
    steps: list[str] = field(default_factory=list)
    before: dict[str, Any] = field(default_factory=dict)
    after: dict[str, Any] = field(default_factory=dict)
    actions: list[dict[str, Any]] = field(default_factory=list)
    verified: bool = False
    applied: bool = False
    recommendation: str = ""
    next_skill: str | None = None


def skill_report_to_model_facing(report: SkillReport | dict[str, Any]) -> dict[str, Any]:
    """Compact copy of a SkillReport for the LLM, derived by omission.

    The GUI keeps the full report (every action is evidence); the model only
    needs the outcome: what changed (applied/verified), the before/after
    extremes, and the recommendation. The bulky ``actions`` list is dropped and
    replaced by a count (plus a truncation flag when capped). Returns a new
    dict; the caller's report is untouched.
    """
    if isinstance(report, SkillReport):
        data = asdict(report)
    else:
        data = dict(report)
    trimmed = {k: v for k, v in data.items() if k not in _MODEL_FACING_OMISSIONS}
    actions = data.get("actions")
    if actions is not None:
        count = len(actions)
        trimmed["actions_count"] = count
        if count > _MAX_TRIMMED_ACTIONS:
            trimmed["actions_truncated"] = True
    else:
        trimmed["actions_count"] = 0
    # Strip bulky per-bus maps from before/after (mirrors model_facing_result
    # for the overvoltage skill: extremes are already in sibling summary keys).
    for side in ("before", "after"):
        described = trimmed.get(side)
        if isinstance(described, dict):
            trimmed[side] = {
                key: value for key, value in described.items() if key != "buses"
            }
    return trimmed


class Skill(ABC):
    id: str = ""
    title: str = ""
    when_to_use: str = ""
    params_model: type | None = None
    mutates: bool = False

    @abstractmethod
    def run(self, ctx: SkillContext, params: dict[str, Any]) -> SkillReport:
        ...
