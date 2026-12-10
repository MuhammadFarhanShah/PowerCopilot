"""Overvoltage mitigation skill: the smallest safe corrective action per violation.

Strategy order (least intrusive first). Every candidate is checked against the
WHOLE circuit before it is kept (whole-circuit safety gate):

  1. tap_adjustment      - lower every regulator tap uniformly by 1..MAX_TAP_STEPS
  2. shunt_reactor       - add a shunt reactor at the offending bus
  3. capacitor_reduction - reduce or switch off a capacitor bank

Engine findings this implementation depends on (all measured live; numbers are
recorded in docs/PROGRESS.md):

  * Taps hold across repeated solves once the search restores controlmode=static
    and disables the touched RegControls (enabled=no). Re-enabling them restores
    automatic regulation exactly, which is what makes a dry run revertible.
    vreg is deliberately never touched: recalibrating a regulator is fragile.
  * A Reactor's kv is its line-to-line rating, so X = kv_LL^2 / kvar and the
    reactive absorption is Q = V_LL^2 / X = 3*V_LN^2 / X. The closed form
    Q = dV_pu * 3*V_LN^2 / X_th therefore sizes a candidate shunt reactor, and
    that form was validated against the engine to within a few percent.
  * At a stiff bus the closed form explodes: IEEE 13-bus rg60 has X_th = 0.0016
    ohm, so a 0.0054 pu correction needs ~58 Mvar while the circuit-reactive
    ladder bound is 8.4 Mvar, and the largest in-bound candidate moved rg60 by
    just 0.0010 pu. Strategy 2 structurally CANNOT fix rg60 at any practical
    size; that is itself the evidence that Strategy 1 (tap adjustment) is the
    physically correct tool at such a bus, so it is reported with its own
    rejection reason instead of a generic "gate failed".
  * ZscRefresh() only refreshes the ACTIVE bus: select the bus first.
  * OpenDSS has no 'Delete' command, so an evaluated-but-rejected shunt reactor
    stays behind DISABLED (electrically inert) under a deterministic name.
"""
from __future__ import annotations

import math
from typing import Any, Callable

from pydantic import BaseModel, Field

from core.models import V_VIOLATION_HIGH, V_VIOLATION_LOW
from core.session import CircuitSession, get_voltage_violations
from core.skills.base import Skill, SkillReport
from core.skills.context import SkillContext

#: Aim this far inside the upper limit when sizing a correction.
HEADROOM_PU = 0.005
#: Approved epsilon: a pre-existing violation may not worsen by more than this.
GATE_EPSILON_PU = 0.0001
#: Bound on the uniform tap search (one tap step is ~0.625% of nominal voltage).
MAX_TAP_STEPS = 12
#: Multiples of the circuit reactive scale tried as shunt-reactor candidates.
LADDER_FRACTIONS = (0.125, 0.25, 0.5, 1.0, 2.0, 4.0)
#: Below this, a closed-form reactor size is not worth evaluating.
MIN_REACTOR_KVAR = 1.0
#: Fraction of a bank's kvar removed per capacitor-reduction candidate.
CAPACITOR_REDUCTION_FRACTIONS = (0.25, 0.5, 0.75, 1.0)
REACTOR_NAME_PREFIX = "ovm_"

STRATEGY_TAP = "tap_adjustment"
STRATEGY_REACTOR = "shunt_reactor"
STRATEGY_CAPACITOR = "capacitor_reduction"

STATUS_SUCCESS = "success"
STATUS_NO_ACTION = "no_action_needed"
STATUS_UNRESOLVED = "unresolved_tradeoff"
STATUS_NO_VOLTAGE_BASE = "no_voltage_base"

#: Reported alongside every kept change.  The mitigation edits the in-memory
#: circuit only - nothing is written back to the .dss file - and a model that
#: narrates the result as "updated and saved" is simply wrong, which is worth
#: stating in the payload itself rather than leaving to be inferred.  A plain
#: fact, not a heuristic: no keyword or word-list logic anywhere.
_SESSION_ONLY_NOTE = (
    "Applied to the live session only. The .dss file on disk is unchanged, and "
    "reloading the circuit restores the original settings. Do not describe this "
    "change as saved or written to disk."
)

COND_NOT_CONVERGED = "did_not_converge"
COND_TARGET = "target_still_violating"
COND_NEW_VIOLATION = "would_create_new_violation"
COND_WORSENED = "pre_existing_violation_worsened"
COND_IMPEDANCE = "no_thevenin_impedance"
COND_STIFF_BUS = "bus_too_stiff_for_reactor"


def _violation_kind(state: dict[str, float]) -> str | None:
    """Classify one bus state the same way core.session.classify_bus_voltage does."""
    if state["min_pu"] < V_VIOLATION_LOW:
        return "undervoltage"
    if state["max_pu"] > V_VIOLATION_HIGH:
        return "overvoltage"
    return None


def _dedupe(items: list[str]) -> list[str]:
    return list(dict.fromkeys(items))


def evaluate_safety_gate(
    before: dict[str, dict[str, float]],
    after: dict[str, dict[str, float]],
    target_bus: str,
    converged: bool,
) -> tuple[bool, list[str], list[str]]:
    """Return (passed, failed_condition_codes, readable_reasons) for one candidate.

    Four conditions; EVERY failed condition is reported, not just the first, so a
    trace entry explains precisely why a candidate was refused:
      1. the power flow converged
      2. the target bus is inside the canonical band afterwards
      3. no bus that was inside the band at baseline left it
      4. no pre-existing violation got worse by more than GATE_EPSILON_PU
    """
    codes: list[str] = []
    reasons: list[str] = []
    if not converged:
        return False, [COND_NOT_CONVERGED], ["power flow did not converge"]

    target = after.get(target_bus)
    if target is None:
        return False, [COND_TARGET], [f"target bus {target_bus} is missing after the change"]
    if target["min_pu"] < V_VIOLATION_LOW or target["max_pu"] > V_VIOLATION_HIGH:
        codes.append(COND_TARGET)
        worst = target["min_pu"] if target["min_pu"] < V_VIOLATION_LOW else target["max_pu"]
        reasons.append(
            f"target bus {target_bus} is still {worst:.4f} pu, outside "
            f"{V_VIOLATION_LOW}-{V_VIOLATION_HIGH} pu"
        )

    for name, now in after.items():
        was = before.get(name)
        if was is None:
            continue
        was_kind = _violation_kind(was)
        now_kind = _violation_kind(now)
        if was_kind is None and now_kind is not None:
            codes.append(COND_NEW_VIOLATION)
            worst = now["min_pu"] if now_kind == "undervoltage" else now["max_pu"]
            reasons.append(
                f"{name} would leave the {V_VIOLATION_LOW}-{V_VIOLATION_HIGH} pu band "
                f"({now_kind}, {worst:.4f} pu)"
            )
        elif was_kind is not None and now_kind is not None:
            if was_kind != now_kind:
                codes.append(COND_WORSENED)
                reasons.append(f"{name} would swing from {was_kind} to {now_kind}")
                continue
            was_mag = was["min_pu"] if was_kind == "undervoltage" else was["max_pu"]
            now_mag = now["min_pu"] if now_kind == "undervoltage" else now["max_pu"]
            worse = (
                now_mag < was_mag - GATE_EPSILON_PU
                if was_kind == "undervoltage"
                else now_mag > was_mag + GATE_EPSILON_PU
            )
            if worse:
                codes.append(COND_WORSENED)
                reasons.append(
                    f"pre-existing {was_kind} at {name} would worsen from "
                    f"{was_mag:.4f} to {now_mag:.4f} pu"
                )

    return (not codes), _dedupe(codes), reasons


def _measure(session: CircuitSession) -> tuple[dict[str, dict[str, float]], list[dict[str, Any]]]:
    """Return (per-bus snapshot, violations) for the current solved state."""
    data = session.get_data()
    snapshot = {
        bus.name: {"min_pu": bus.voltage_pu_min, "max_pu": bus.voltage_pu_max,
                   "kv_base": bus.kv_base}
        for bus in data.buses
    }
    return snapshot, get_voltage_violations(data.buses)


def _summary(snapshot: dict[str, dict[str, float]],
             violations: list[dict[str, Any]]) -> dict[str, Any]:
    """Compact extremes + violations, mirroring the MCP voltage summary keys."""
    if not snapshot:
        return {"min_pu": 0.0, "min_bus": "", "max_pu": 0.0, "max_bus": "",
                "violation_count": 0, "violations": []}
    low_name = min(snapshot, key=lambda name: snapshot[name]["min_pu"])
    high_name = max(snapshot, key=lambda name: snapshot[name]["max_pu"])
    return {
        "min_pu": round(snapshot[low_name]["min_pu"], 4),
        "min_bus": low_name,
        "max_pu": round(snapshot[high_name]["max_pu"], 4),
        "max_bus": high_name,
        "violation_count": len(violations),
        "violations": [
            {"bus": item["bus"], "worst_pu": round(item["worst_pu"], 4),
             "violation_type": item["violation_type"]}
            for item in violations
        ],
    }


def _describe(snapshot: dict[str, dict[str, float]],
              violations: list[dict[str, Any]]) -> dict[str, Any]:
    """Summary plus every bus, recorded once per run rather than per candidate."""
    described = _summary(snapshot, violations)
    described["buses"] = {
        name: {"min_pu": round(state["min_pu"], 4), "max_pu": round(state["max_pu"], 4)}
        for name, state in snapshot.items()
    }
    return described


def _resolve_target(snapshot: dict[str, dict[str, float]],
                    violations: list[dict[str, Any]],
                    target_bus: str | None) -> tuple[str | None, str | None]:
    """Return (target_bus or None, error_message or None).

    error_message is set only for an unusable request (unknown bus). A None target
    with no error means there is simply nothing to fix. With no explicit bus the
    worst overvoltage bus wins, with a deterministic name tie-break.
    """
    overvoltage = [item for item in violations if item["violation_type"] == "overvoltage"]
    if target_bus:
        wanted = target_bus.strip()
        match = next((name for name in snapshot if name.lower() == wanted.lower()), None)
        if match is None:
            return None, f"Unknown bus '{target_bus}'"
        if not any(item["bus"] == match for item in overvoltage):
            return None, None
        return match, None
    if not overvoltage:
        return None, None
    worst = sorted(overvoltage, key=lambda item: (-item["worst_pu"], item["bus"]))[0]
    return worst["bus"], None


def _sanitize(name: str) -> str:
    """Turn a bus name into a safe OpenDSS element-name suffix."""
    return "".join(char if char.isalnum() else "_" for char in name)


def _entry(step: int, strategy: str, action: str, status: str, *,
           snapshot: dict[str, dict[str, float]] | None = None,
           violations: list[dict[str, Any]] | None = None,
           gate_passed: bool = False,
           failed_conditions: list[str] | None = None,
           rejection_reason: str | None = None,
           notes: list[str] | None = None) -> dict[str, Any]:
    """Build one evaluation-trace entry (state + verdict + why)."""
    entry: dict[str, Any] = {
        "step": step,
        "strategy": strategy,
        "action": action,
        "status": status,
        "gate_passed": bool(gate_passed),
        "failed_conditions": list(failed_conditions or []),
        "rejection_reason": rejection_reason,
    }
    if notes:
        entry["notes"] = list(notes)
    if snapshot is not None:
        entry.update(_summary(snapshot, violations or []))
    return entry


#: Ordering used to collapse trace entries into one row per strategy.
_STATUS_RANK = {"not_applicable": 0, "planned": 1, "rejected": 2, "accepted": 3,
                "reverted": 3, "selected": 4}


def _strategy_outcomes(trace: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Collapse the trace into one machine-readable row per attempted strategy."""
    order: list[str] = []
    rows: dict[str, dict[str, Any]] = {}
    for entry in trace:
        strategy = entry["strategy"]
        if strategy not in rows:
            rows[strategy] = {"strategy": strategy, "outcome": entry["status"],
                              "candidates_evaluated": 0, "reason": None}
            order.append(strategy)
        row = rows[strategy]
        if _STATUS_RANK[entry["status"]] >= _STATUS_RANK[row["outcome"]]:
            row["outcome"] = entry["status"]
        if entry["status"] in ("rejected", "accepted"):
            row["candidates_evaluated"] += 1
        if entry.get("rejection_reason"):
            row["reason"] = entry["rejection_reason"]
    return [rows[strategy] for strategy in order]


def _snapshots_match(before: dict[str, dict[str, float]],
                     after: dict[str, dict[str, float]],
                     tolerance: float = 1e-6) -> bool:
    """True when every bus came back to its baseline voltage."""
    if set(before) != set(after):
        return False
    return all(
        abs(before[name]["min_pu"] - after[name]["min_pu"]) <= tolerance
        and abs(before[name]["max_pu"] - after[name]["max_pu"]) <= tolerance
        for name in before
    )


def _reactor_plan(
    session: CircuitSession,
    target_bus: str,
    snapshot: dict[str, dict[str, float]],
) -> tuple[list[dict[str, Any]], str | None, list[str], str | None]:
    """Return (candidates, not_applicable_reason, notes, stiff_bus_reason).

    Candidates are 3-phase kvar values: a bounded ladder around the circuit's own
    reactive scale, PLUS the X_th closed-form size when it lands inside those
    bounds. When the closed form exceeds the bound the bus is electrically stiff
    and stiff_bus_reason says so in full, because the reader of a failed Strategy 2
    needs the reason, not just a gate failure.
    """
    scale_kvar = session.get_reactive_scale_kvar()
    ladder_max_kvar = scale_kvar * LADDER_FRACTIONS[-1]
    candidates = [
        {"kvar": round(scale_kvar * fraction, 1), "source": "ladder"}
        for fraction in LADDER_FRACTIONS
    ]
    notes = [
        f"candidate ladder: {scale_kvar:.0f} kvar circuit reactive scale x "
        f"{', '.join(f'{fraction:g}' for fraction in LADDER_FRACTIONS)}, "
        f"bounded at {ladder_max_kvar:.0f} kvar"
    ]

    thevenin = session.get_bus_thevenin_impedance(target_bus)
    if not thevenin["ok"]:
        return [], (f"the Thevenin impedance at {target_bus} could not be read "
                    f"({thevenin.get('hint')})"), notes, None
    x_th = float(thevenin["data"]["x_ohm"])
    if x_th <= 0.0:
        return [], (f"Zsc1 reports no source impedance at {target_bus} "
                    f"(X_th = {x_th:.6f} ohm), so a shunt reactor has no defined size "
                    "there (the bus may be isolated)"), notes, None

    v_ln = float(snapshot[target_bus]["kv_base"]) * 1000.0
    target_pu = V_VIOLATION_HIGH - HEADROOM_PU
    delta_pu = max(0.0, snapshot[target_bus]["max_pu"] - target_pu)
    closed_form_kvar = delta_pu * 3.0 * v_ln * v_ln / x_th / 1000.0
    notes.append(
        f"X_th = {x_th:.6f} ohm at {target_bus}; the X_th closed form needs "
        f"{closed_form_kvar:,.1f} kvar to move {target_bus} by {delta_pu:.4f} pu "
        f"(to {target_pu:.4f} pu), using V_LN = {v_ln:,.1f} V"
    )

    stiff_reason = None
    if MIN_REACTOR_KVAR <= closed_form_kvar <= ladder_max_kvar:
        candidates.append({"kvar": round(closed_form_kvar, 1), "source": "closed_form"})
    elif closed_form_kvar > ladder_max_kvar:
        stiff_reason = (
            f"reactor sizing at a stiff bus (X_th = {x_th:.6f} ohm at {target_bus}) yields no "
            f"meaningful voltage effect at any practical size: the X_th closed form needs "
            f"{closed_form_kvar:,.0f} kvar for a {delta_pu:.4f} pu correction, which exceeds the "
            f"{ladder_max_kvar:,.0f} kvar circuit-reactive bound, so tap adjustment is the "
            "physically appropriate tool at this bus"
        )

    unique: dict[float, dict[str, Any]] = {}
    for candidate in candidates:
        unique.setdefault(candidate["kvar"], candidate)
    return [unique[kvar] for kvar in sorted(unique)], None, notes, stiff_reason


def _search_taps(
    session: CircuitSession,
    before: dict[str, dict[str, float]],
    target_bus: str,
    start_violations: list[dict[str, Any]],
    trace: list[dict[str, Any]],
    step: int,
) -> tuple[dict[str, Any] | None, int]:
    """Try uniform tap decrements across every regulator. Returns (winner, step)."""
    regulators = session.list_regulators()
    if not regulators:
        step += 1
        trace.append(_entry(
            step, STRATEGY_TAP, f"look for a regulator that could lower {target_bus}",
            "not_applicable", snapshot=before, violations=start_violations,
            rejection_reason=("the circuit has no RegControl elements, so tap "
                              "adjustment cannot be applied"),
        ))
        return None, step

    base_taps = {reg["name"]: reg["tap"] for reg in regulators}
    room = [reg["tap"] - reg["tap_min"] for reg in regulators]
    max_delta = min(MAX_TAP_STEPS, min(room))
    if max_delta <= 0:
        step += 1
        trace.append(_entry(
            step, STRATEGY_TAP, f"lower every regulator tap to help {target_bus}",
            "not_applicable", snapshot=before, violations=start_violations,
            rejection_reason=("every regulator is already at its lowest tap position "
                              "(tap_min), so no further tap reduction is possible"),
        ))
        return None, step

    for delta in range(1, max_delta + 1):
        taps = {name: base_taps[name] - delta for name in base_taps}
        session.set_regulator_taps(taps)
        solve_res = session.solve()
        snapshot, violations = _measure(session)
        passed, codes, reasons = evaluate_safety_gate(
            before, snapshot, target_bus, bool(solve_res.get("converged")))

        step += 1
        trace.append(_entry(
            step, STRATEGY_TAP,
            f"lower all {len(taps)} regulator taps by {delta} step(s): "
            + ", ".join(f"{name}={taps[name]}" for name in sorted(taps)),
            "accepted" if passed else "rejected",
            snapshot=snapshot, violations=violations, gate_passed=passed,
            failed_conditions=codes, rejection_reason="; ".join(reasons) or None,
        ))
        if passed:
            def _revert(base: dict[str, int] = base_taps,
                        names: list[str] = sorted(taps)) -> None:
                """Put the taps back where they were and re-enable regulation."""
                session.set_regulator_taps(base)
                session.set_regulator_enabled(names, True)
                session.solve()

            return {
                "strategy": STRATEGY_TAP,
                "action": f"lower every regulator tap by {delta} step(s)",
                "regulators_locked": sorted(taps),
                "settled_note": "regulators disabled so the taps hold",
                "modification": {
                    "type": STRATEGY_TAP,
                    "delta": -delta,
                    "taps": dict(sorted(taps.items())),
                    "regulators_locked": sorted(taps),
                },
                "revert": _revert,
            }, step

    session.set_regulator_taps(base_taps)
    session.solve()
    return None, step


def _search_reactor(
    session: CircuitSession,
    before: dict[str, dict[str, float]],
    target_bus: str,
    start_violations: list[dict[str, Any]],
    trace: list[dict[str, Any]],
    step: int,
) -> tuple[dict[str, Any] | None, int]:
    """Try shunt-reactor sizes at the target bus. Returns (winner, step)."""
    candidates, blocked, notes, stiff_reason = _reactor_plan(session, target_bus, before)
    if blocked:
        step += 1
        trace.append(_entry(
            step, STRATEGY_REACTOR, f"size a shunt reactor at {target_bus}",
            "not_applicable", snapshot=before, violations=start_violations,
            failed_conditions=[COND_IMPEDANCE], rejection_reason=blocked, notes=notes,
        ))
        return None, step

    step += 1
    trace.append(_entry(
        step, STRATEGY_REACTOR, f"plan shunt-reactor candidates at {target_bus}",
        "planned", snapshot=before, violations=start_violations, notes=notes,
        rejection_reason=stiff_reason,
        failed_conditions=[COND_STIFF_BUS] if stiff_reason else [],
    ))

    name = REACTOR_NAME_PREFIX + _sanitize(target_bus)
    kv_ll = round(float(before[target_bus]["kv_base"]) * math.sqrt(3.0), 4)
    session.ensure_reactor(name, target_bus, kv_ll, candidates[0]["kvar"], enabled=False)

    for candidate in candidates:
        session.set_reactor_state(name, kvar=candidate["kvar"], enabled=True)
        solve_res = session.solve()
        snapshot, violations = _measure(session)
        passed, codes, reasons = evaluate_safety_gate(
            before, snapshot, target_bus, bool(solve_res.get("converged")))

        step += 1
        trace.append(_entry(
            step, STRATEGY_REACTOR,
            f"add shunt reactor {name} = {candidate['kvar']:g} kvar at {kv_ll:g} kV "
            f"({candidate['source']} candidate)",
            "accepted" if passed else "rejected",
            snapshot=snapshot, violations=violations, gate_passed=passed,
            failed_conditions=codes, rejection_reason="; ".join(reasons) or None,
        ))
        if passed:
            def _revert(element: str = name) -> None:
                """Switch the tested reactor back off (OpenDSS cannot delete it)."""
                session.set_reactor_state(element, enabled=False)
                session.solve()

            return {
                "strategy": STRATEGY_REACTOR,
                "action": f"add {candidate['kvar']:g} kvar shunt reactor {name} at {target_bus}",
                "settled_note": "regulator control restored; the reactor is the fix",
                "modification": {
                    "type": STRATEGY_REACTOR,
                    "element": name,
                    "bus": target_bus,
                    "kv": kv_ll,
                    "kvar": candidate["kvar"],
                    "candidate_source": candidate["source"],
                },
                "revert": _revert,
            }, step

    session.set_reactor_state(name, enabled=False)
    session.solve()
    return None, step


def _search_capacitors(
    session: CircuitSession,
    before: dict[str, dict[str, float]],
    target_bus: str,
    start_violations: list[dict[str, Any]],
    trace: list[dict[str, Any]],
    step: int,
) -> tuple[dict[str, Any] | None, int]:
    """Try reducing each enabled capacitor bank. Returns (winner, step)."""
    capacitors = [cap for cap in session.list_capacitors() if cap["enabled"]]
    if not capacitors:
        step += 1
        trace.append(_entry(
            step, STRATEGY_CAPACITOR, f"look for a capacitor that could lower {target_bus}",
            "not_applicable", snapshot=before, violations=start_violations,
            rejection_reason="the circuit has no enabled capacitor banks to reduce",
        ))
        return None, step

    for capacitor in capacitors:
        original_kvar = capacitor["kvar"]
        for fraction in CAPACITOR_REDUCTION_FRACTIONS:
            if fraction >= 1.0:
                session.set_capacitor_state(capacitor["name"], enabled=False)
                kvar_after, enabled_after = original_kvar, False
                action = f"switch off {capacitor['name']} ({original_kvar:g} kvar)"
            else:
                kvar_after, enabled_after = round(original_kvar * (1.0 - fraction), 4), True
                session.set_capacitor_state(capacitor["name"], kvar=kvar_after, enabled=True)
                action = (f"reduce {capacitor['name']} from {original_kvar:g} to "
                          f"{kvar_after:g} kvar (-{fraction:.0%})")

            solve_res = session.solve()
            snapshot, violations = _measure(session)
            passed, codes, reasons = evaluate_safety_gate(
                before, snapshot, target_bus, bool(solve_res.get("converged")))

            step += 1
            trace.append(_entry(
                step, STRATEGY_CAPACITOR, action,
                "accepted" if passed else "rejected",
                snapshot=snapshot, violations=violations, gate_passed=passed,
                failed_conditions=codes, rejection_reason="; ".join(reasons) or None,
            ))
            if passed:
                def _revert(element: str = capacitor["name"],
                            kvar: float = original_kvar) -> None:
                    """Restore the bank's original kvar and enabled state."""
                    session.set_capacitor_state(element, kvar=kvar, enabled=True)
                    session.solve()

                return {
                    "strategy": STRATEGY_CAPACITOR,
                    "action": action,
                    "settled_note": "regulator control restored; the bank change is the fix",
                    "modification": {
                        "type": STRATEGY_CAPACITOR,
                        "element": capacitor["name"],
                        "kvar_before": original_kvar,
                        "kvar_after": kvar_after,
                        "enabled_after": enabled_after,
                        "reduction_fraction": fraction,
                    },
                    "revert": _revert,
                }, step

        session.set_capacitor_state(capacitor["name"], kvar=original_kvar, enabled=True)
        session.solve()

    return None, step


def _reason_summary(trace: list[dict[str, Any]]) -> str:
    """One clause per attempted strategy, for the unresolved / failure message."""
    parts = []
    for row in _strategy_outcomes(trace):
        if row["outcome"] in ("not_applicable", "planned"):
            parts.append(f"{row['strategy']} was {row['outcome']} ({row['reason']})")
        else:
            parts.append(f"{row['strategy']} had {row['candidates_evaluated']} candidate(s) "
                         f"refused ({row['reason']})")
    return " ".join(parts) + " The circuit was left unchanged."


def mitigate_overvoltage(
    session: CircuitSession,
    target_bus: str | None = None,
    apply: bool = True,
) -> dict[str, Any]:
    """Find, and by default keep, the smallest safe fix for one overvoltage bus.

    Returns a plain result dict (the MCP layer wraps it in an envelope):
      status              one of STATUS_SUCCESS / NO_ACTION / UNRESOLVED / NO_VOLTAGE_BASE
      message             one-sentence human summary
      target_bus          the bus being fixed, or None
      selected_strategy   winning strategy name, or None
      modification        structured record of the kept change, or None
      circuit_modified    True only when a change was kept in the engine
      persistence         present only when circuit_modified is True; states that
                          the change is live-session only and that the file on
                          disk is untouched
      applied             the requested apply flag
      revert_verified     dry run only: True when the circuit came back exactly
      request_error       set when the request itself was unusable (unknown bus)
      before / after      per-bus state plus extremes and violations
      strategies          one row per attempted strategy (outcome, candidates, reason)
      evaluation_trace    every candidate tried, with the gate verdict and why

    This is the FULL record and stays that way: the trace is the evidence for a
    refusal and the GUI renders it.  model_facing_result() below derives the
    smaller copy that is put in front of a model - bulk belongs in that
    omission list, never here.

    An engineering dead end is a STATUS_UNRESOLVED result whose trace explains
    each refusal; this function does not raise for that. It raises only for an
    unusable session (nothing loaded/solved) or a session.solve() engine failure.
    """
    before, before_violations = _measure(session)
    target, request_error = _resolve_target(before, before_violations, target_bus)
    trace: list[dict[str, Any]] = []
    baseline = _describe(before, before_violations)
    result: dict[str, Any] = {
        "status": None,
        "message": "",
        "target_bus": target,
        "selected_strategy": None,
        "modification": None,
        "circuit_modified": False,
        "applied": bool(apply),
        "revert_verified": None,
        "request_error": None,
        "before": baseline,
        "after": baseline,
        "strategies": [],
        "evaluation_trace": trace,
    }

    if request_error is not None:
        result["status"] = STATUS_NO_ACTION
        result["request_error"] = request_error
        result["message"] = f"{request_error}, so no change was made."
        return result

    if target is None:
        result["status"] = STATUS_NO_ACTION
        overvoltage = [item["bus"] for item in before_violations
                       if item["violation_type"] == "overvoltage"]
        if target_bus:
            inside = f"Bus '{target_bus}' is inside the {V_VIOLATION_LOW}-{V_VIOLATION_HIGH} pu band"
            result["message"] = (inside + (f"; the overvoltage buses are {', '.join(overvoltage)}."
                                           if overvoltage else "; no bus violates the limits."))
        else:
            result["message"] = (f"No bus is above {V_VIOLATION_HIGH} pu, so no overvoltage "
                                 "mitigation is needed.")
        return result

    if before[target]["kv_base"] <= 0:
        result["status"] = STATUS_NO_VOLTAGE_BASE
        result["message"] = (
            f"Bus {target} has no voltage base (kVBase = 0), so per-unit voltages cannot be "
            "trusted. Add 'Set VoltageBases=[...]' followed by 'CalcVoltageBases' to the "
            "circuit file, then reload it."
        )
        return result

    original_mode = session.get_control_mode()
    winner: dict[str, Any] | None = None
    step = 0
    try:
        session.freeze_regulator_control()
        for search in (_search_taps, _search_reactor, _search_capacitors):
            candidate, step = search(session, before, target, before_violations, trace, step)
            if candidate is None:
                continue
            # Settle the state the user would be left in, then re-check the gate
            # there: regulator control restored, and for a tap change the touched
            # regulators disabled, which is what makes those taps hold.
            session.set_control_mode(original_mode)
            if candidate["strategy"] == STRATEGY_TAP:
                session.set_regulator_enabled(candidate["regulators_locked"], False)
            settled_solve = session.solve()
            settled_snapshot, settled_violations = _measure(session)
            passed, codes, reasons = evaluate_safety_gate(
                before, settled_snapshot, target, bool(settled_solve.get("converged")))
            step += 1
            trace.append(_entry(
                step, candidate["strategy"],
                f"final check once settled ({candidate['settled_note']})",
                "selected" if passed else "rejected",
                snapshot=settled_snapshot, violations=settled_violations,
                gate_passed=passed, failed_conditions=codes,
                rejection_reason="; ".join(reasons) or None,
            ))
            if passed:
                winner = candidate
                break
            candidate["revert"]()
            if candidate["strategy"] == STRATEGY_TAP:
                session.set_regulator_enabled(candidate["regulators_locked"], True)
            session.set_control_mode(original_mode)
            session.solve()
            session.freeze_regulator_control()
    finally:
        session.set_control_mode(original_mode)

    if winner is not None:
        result["selected_strategy"] = winner["strategy"]
        result["modification"] = winner["modification"]
        if apply:
            result["circuit_modified"] = True
            result["persistence"] = _SESSION_ONLY_NOTE
            result["status"] = STATUS_SUCCESS
            result["message"] = f"{winner['action']} resolves {target}."
        else:
            winner["revert"]()
            session.solve()
            reverted_snapshot, reverted_violations = _measure(session)
            verified = _snapshots_match(before, reverted_snapshot)
            result["revert_verified"] = verified
            result["status"] = STATUS_SUCCESS
            result["message"] = (
                f"Dry run: {winner['action']} would resolve {target}; the circuit was "
                + ("left unchanged." if verified
                   else "changed by the trial and did not return exactly to its baseline.")
            )
            step += 1
            trace.append(_entry(
                step, winner["strategy"], "dry run: revert the selected change",
                "accepted" if verified else "rejected",
                snapshot=reverted_snapshot, violations=reverted_violations,
                gate_passed=verified,
                rejection_reason=None if verified
                else "the circuit did not return exactly to its baseline state",
            ))
    else:
        result["status"] = STATUS_UNRESOLVED
        result["message"] = (f"No safe corrective action found for {target}: "
                             + _reason_summary(trace))

    settled_snapshot, settled_violations = _measure(session)
    result["after"] = _describe(settled_snapshot, settled_violations)
    result["strategies"] = _strategy_outcomes(trace)
    return result


#: Fields of a mitigation result that are DROPPED from the copy sent to a model.
#: Everything else is carried over, so a new small field reaches the model without
#: anyone editing a second schema - this is a *view* of one result, not a parallel
#: representation maintained by hand.  Each dropped field is detail no narration
#: needs: evaluation_trace is every candidate tried with its gate verdict (the
#: single largest part of the payload) and strategies is a per-strategy roll-up of
#: the same run, while before["buses"] / after["buses"] are two whole per-bus maps
#: whose extremes are already in the sibling summary keys.
_MODEL_FACING_OMISSIONS = ("evaluation_trace", "strategies", "buses")


def model_facing_result(result: dict[str, Any]) -> dict[str, Any]:
    """The compact copy of a mitigation result that goes into a model's context.

    The dock has two readers of the same result and they want opposite things.
    The GUI's tool-call panel and any later inspection want EVERYTHING - the full
    trace is the evidence for a rejection - so the full dict is what is emitted
    there and what `mitigate_overvoltage()` keeps returning.  The model only
    needs enough to narrate the outcome: what was kept (modification), what
    happened (message/status), whether the circuit changed (circuit_modified,
    persistence, applied, revert_verified) and the before/after extremes.

    Derived by omission rather than by listing the kept keys, so this cannot
    drift out of step with the result schema: a small field added later flows
    through automatically, and only a deliberately bulky one needs adding to
    _MODEL_FACING_OMISSIONS.  Returns a new dict; the caller's result is
    untouched.
    """
    trimmed = {
        key: value
        for key, value in result.items()
        if key not in _MODEL_FACING_OMISSIONS
    }
    for side in ("before", "after"):
        described = trimmed.get(side)
        if isinstance(described, dict):
            trimmed[side] = {
                key: value for key, value in described.items()
                if key not in _MODEL_FACING_OMISSIONS
            }
    return trimmed


class OvervoltageMitigationParams(BaseModel):
    """Intent-level parameters for the overvoltage mitigation skill."""

    target_bus: str | None = Field(
        default=None,
        description=(
            "Bus to fix (for example 'rg60'). Omit to target the worst "
            "overvoltage bus on the circuit."
        ),
    )
    apply: bool = Field(
        default=True,
        description="False = dry run: evaluate and report the fix without keeping it.",
    )


class OvervoltageMitigationSkill(Skill):
    """K1: fix one overvoltage bus with the smallest safe change.

    Wraps the existing ``mitigate_overvoltage`` logic UNCHANGED (S14 item 4:
    the internals were not refactored onto S05/S10 primitives because golden
    outputs stayed identical — the algorithm is left alone). This class only
    converts the existing result dict into a SkillReport so the LLM reaches
    the skill through the ``run_skill`` gateway rather than a dedicated tool.
    """

    id = "overvoltage_mitigation"
    title = "Overvoltage Mitigation"
    when_to_use = (
        "Fix an overvoltage violation by lowering regulator taps first, "
        "then adding a shunt reactor at that bus, then reducing a capacitor "
        "bank, checking the whole circuit at every step. The circuit on "
        "screen is already loaded and solved, so pass only target_bus when "
        "you want a specific bus."
    )
    params_model = OvervoltageMitigationParams
    mutates = True

    def run(self, ctx: SkillContext, params: dict[str, Any]) -> SkillReport:
        target_bus = (params.get("target_bus") or "").strip() or None
        apply_flag = bool(params.get("apply", True))

        result = mitigate_overvoltage(ctx.session, target_bus=target_bus, apply=apply_flag)

        status = result["status"]
        request_error = result.get("request_error")
        circuit_modified = result["circuit_modified"]

        # verified mirrors the old tool wrapper's ok flag: True unless the
        # request was unusable (unknown bus) or the circuit lacks voltage bases.
        verified = request_error is None and status != STATUS_NO_VOLTAGE_BASE

        # before/after pass through the full summary including per-bus maps;
        # skill_report_to_model_facing strips "buses" for the model.
        before = dict(result["before"])
        after = dict(result["after"])
        revert_verified = result.get("revert_verified")
        if revert_verified is not None:
            after["revert_verified"] = revert_verified

        # actions: every candidate tried plus the strategy roll-up — the
        # bulky evidence the GUI keeps, the model sees a count instead.
        actions: list[dict[str, Any]] = list(result.get("evaluation_trace", []))
        strategies = result.get("strategies")
        if strategies:
            actions.append({"type": "strategy_summary", "strategies": strategies})
        if result.get("modification"):
            actions.append({"type": "modification", "detail": result["modification"]})

        # steps: high-level narration for the model.
        steps: list[str] = [
            f"target={result.get('target_bus') or '(auto)'}, status={status}"
        ]
        if result.get("selected_strategy"):
            steps.append(f"selected={result['selected_strategy']}")

        # Error cases: prefix the first step so run_skill's error path fires.
        if not verified:
            error_msg = request_error or result.get("message", "")
            steps.insert(0, f"error: {error_msg}")

        # next_skill: point at the next analysis skill when violations remain
        # (K2 voltage_violation_analysis / K3 capacitor_placement_optimization).
        next_skill: str | None = None
        if status == STATUS_UNRESOLVED:
            next_skill = "capacitor_placement_optimization"
        elif status == STATUS_SUCCESS and after.get("violation_count", 0) > 0:
            next_skill = "voltage_violation_analysis"

        return SkillReport(
            steps=steps,
            before=before,
            after=after,
            actions=actions,
            verified=verified,
            applied=circuit_modified,
            recommendation=result.get("message", ""),
            next_skill=next_skill,
        )
