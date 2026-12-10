from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

from core.models import V_VIOLATION_HIGH, V_VIOLATION_LOW
from core.profiles import get_profile_spec, list_profile_names
from core.session import CircuitSession
from core.skills.base import Skill, SkillReport
from core.skills.context import SkillContext

DEFAULT_PROFILES = list_profile_names()



def _detect_violation_windows(data: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Assign a violation window per bus.

    A window is the first and last step at which the bus voltage sits outside
    [V_VIOLATION_LOW, V_VIOLATION_HIGH] plus its duration in steps. Empty
    result dict when nothing violated.
    """
    windows: dict[str, dict[str, Any]] = {}
    bus_voltages = data.get("bus_voltages") or {}
    for bus, volts in bus_voltages.items():
        first = None
        last = None
        for idx, v in enumerate(volts):
            if v < V_VIOLATION_LOW or v > V_VIOLATION_HIGH:
                if first is None:
                    first = idx
                last = idx
        if first is not None:
            windows[bus] = {
                "first_step": first,
                "last_step": last,
                "duration": last - first + 1,
            }
    return windows


class DailyVoltageStudyParams(BaseModel):
    profile: str = Field(description="Load profile name to apply.")
    hours: int = Field(default=24, ge=1, le=8760)
    step_minutes: int = Field(default=60, ge=1, le=60)
    loads: Any = Field(default="all")
def _snapshot(session: CircuitSession) -> dict[str, Any]:
    data = session.get_data()
    summary = session.get_compact_voltages().get("summary", {})
    return {
        "min_pu": float(summary.get("min_pu", 0.0) or 0.0),
        "max_pu": float(summary.get("max_pu", 0.0) or 0.0),
        "violation_count": int(summary.get("violation_count", 0) or 0),
        "losses_kw": float(data.solution.get("losses_kw", 0.0) or 0.0),
    }


class DailyVoltageStudySkill(Skill):
    id = "daily_voltage_study"
    title = "Daily voltage study"
    when_to_use = "Run a 24h time-series study with a load profile and report violation windows, worst bus/hour, min/max voltage, energy, losses, and peak demand."
    params_model = DailyVoltageStudyParams
    mutates = False

    def run(self, ctx: SkillContext, params: Any) -> SkillReport:
        try:
            args = params if isinstance(params, DailyVoltageStudyParams) else DailyVoltageStudyParams.model_validate(params)
        except Exception as exc:
            return SkillReport(
                steps=[f"validation error: {exc}"],
                before={},
                after={},
                actions=[],
                verified=False,
                applied=False,
                recommendation=f"Invalid parameters: {exc}",
                next_skill=None,
            )

        if args.profile not in DEFAULT_PROFILES:
            return SkillReport(
                steps=["profile not found"],
                before={},
                after={},
                actions=[],
                verified=False,
                applied=False,
                recommendation=f"Unknown profile '{args.profile}'. Available: {', '.join(sorted(DEFAULT_PROFILES))}",
                next_skill=None,
            )

        session: CircuitSession = ctx.session
        steps: list[str] = []
        token = session.checkpoint()
        try:
            before = _snapshot(session)
            if ctx.cancelled():
                return SkillReport(
                    steps=steps + ["cancelled before start"],
                    before=before,
                    after=before,
                    actions=[],
                    verified=False,
                    applied=False,
                    recommendation="Daily voltage study cancelled before it started.",
                    next_skill=None,
                )
            loads = args.loads
            if loads == "all" or (isinstance(loads, list) and len(loads) == 0):
                session.assign_loadshape(args.profile, loads="all")
            else:
                session.assign_loadshape(args.profile, loads=loads)
            steps.append("profile assigned")
            qts = session.solve_timeseries(
                mode="daily",
                step_min=args.step_minutes,
                hours=args.hours,
            )
            if not qts.get("ok", False):
                error = qts.get("error", "time series failed")
                return SkillReport(
                    steps=steps + [f"solve_timeseries failed: {error}"],
                    before=before,
                    after=before,
                    actions=[],
                    verified=False,
                    applied=False,
                    recommendation=f"Time series failed: {error}",
                    next_skill=None,
                )
            data = qts.get("data", {})
            steps.append(f"solve_timeseries steps={data.get('steps', 0)}")
            session.qsts_store.store(
                dict(qts),
                params={
                    "profile": args.profile,
                    "hours": args.hours,
                    "step_minutes": args.step_minutes,
                    "loads": loads,
                },
            )
            summary = data.get("summary", {})
            min_rec = summary.get("minVpu", {})
            max_rec = summary.get("maxVpu", {})
            windows = _detect_violation_windows(data)
            steps.append("qsts stored")
            interp_note = data.get("interpolated_note")
            return SkillReport(
                steps=steps,
                before=before,
                after=data,
                actions=[],
                verified=True,
                applied=False,
                recommendation=(
                    f"Daily study (profile={args.profile}, {args.hours}h, {args.step_minutes}m). "
                    f"Worst bus {min_rec.get('bus')} at hour {min_rec.get('hour')} min {min_rec.get('value')} pu; "
                    f"max {max_rec.get('value')} pu at {max_rec.get('bus')} hour {max_rec.get('hour')}. "
                    f"Energy {summary.get('energyKwh')} kWh, losses {summary.get('lossesKwh')} kWh, peak {summary.get('peakKw')} kW at {summary.get('peakHour')}h."
                )
                + (f" {interp_note}." if interp_note else "")
                + (f" Violation windows: {windows}" if windows else ""),
                next_skill=None,
            )
        except Exception as exc:
            return SkillReport(
                steps=steps + [f"error: {exc}"],
                before=before if 'before' in locals() else {},
                after=before if 'before' in locals() else {},
                actions=[],
                verified=False,
                applied=False,
                recommendation=f"Daily voltage study failed: {exc}",
                next_skill=None,
            )
        finally:
            session.revert(token)