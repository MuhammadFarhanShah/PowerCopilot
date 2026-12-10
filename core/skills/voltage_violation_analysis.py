"""Voltage violation analysis skill (K2): severity, root cause, ranked fixes.

Classifies every voltage violation on the circuit (how far beyond the
limit, and how severe that is), names a rule-based root cause per
violating bus with the evidence numbers behind it, then trials every
candidate fix (regulator tap step, capacitor, reactor, DER curtail) on
a checkpoint and ranks them by violations cleared, then losses.

Read-only by design (``mutates = False``): every trial runs through
``CircuitSession.apply_and_solve`` and is reverted, so the circuit is
electrically identical after the run. Regulator control is frozen for
the trials (``controlmode=off``) so a tap-step trial measures the tap
change itself instead of the regulator re-regulating it away; the
original control mode is restored afterwards.

The skill is reached only through the ``run_skill`` gateway; it is
never registered as a tool of its own.
"""
from __future__ import annotations

import difflib
from typing import Any

from pydantic import BaseModel, Field, ValidationError

from core.models import (
    V_VIOLATION_HIGH,
    V_VIOLATION_LOW,
    V_SEVERITY_MINOR_PU,
    V_SEVERITY_SEVERE_PU,
    VVA_CAPACITOR_KVARS,
    VVA_MAX_CANDIDATES,
    VVA_REACTOR_KVARS,
    VVA_TAP_STEP,
)
from core.session import CircuitSession, get_voltage_violations
from core.skills.base import Skill, SkillReport
from core.skills.context import SkillContext

#: Downstream load at or below this fraction of the circuit's total load
#: counts as "light" - a screening signal for overvoltage on a feeder
#: that is not carrying much power.
LIGHT_LOAD_FRACTION = 0.25

#: Downstream load at or above this fraction of the circuit's total load
#: counts as "heavy" - a screening signal for undervoltage.
HEAVY_LOAD_FRACTION = 0.5

#: Hop count from the source at or above which a bus counts as the end
#: of a long feeder (an undervoltage screening signal).
FAR_FROM_SOURCE_HOPS = 4

#: Prefix for the deterministic trial element names. OpenDSS cannot
#: delete elements, so a trial leaves its element behind disabled; the
#: fixed name keeps it electrically inert and lets the next run (and the
#: next trial of a different size) reuse the same element instead of
#: accumulating copies.
TRIAL_NAME_PREFIX = "vva_"

#: Per-unit tolerance for the per-bus voltage check in the
#: circuit-identity verification after all trials.
IDENTITY_TOLERANCE_PU = 1e-6

#: Relative tolerance for losses in the circuit-identity verification:
#: a restored solve can differ from the original solve in the last digits
#: even though no electrical state changed (measured on IEEE-13: about
#: 2e-4 kW on 112 kW).
IDENTITY_LOSSES_RTOL = 1e-4

# Root-cause labels (rule-based, deterministic order).
CAUSE_DER = "der_generation"
CAUSE_CAPACITOR = "capacitor_bank"
CAUSE_REGULATOR_LIMIT = "regulator_at_tap_limit"
CAUSE_LIGHT_LOAD = "light_load"
CAUSE_SOURCE = "source_voltage"
CAUSE_HEAVY_LOAD = "heavy_downstream_load"
CAUSE_CAPACITOR_DISABLED = "capacitor_disabled"
CAUSE_LONG_FEEDER = "long_feeder"
CAUSE_UNDETERMINED = "undetermined"

# Candidate-fix kinds.
FIX_TAP_STEP = "tap_step"
FIX_CAPACITOR_ADD = "capacitor_add"
FIX_CAPACITOR_ENERGIZE = "capacitor_energize"
FIX_CAPACITOR_SWITCH_OFF = "capacitor_switch_off"
FIX_REACTOR_ADD = "reactor_add"
FIX_REACTOR_SWITCH_OFF = "reactor_switch_off"
FIX_DER_CURTAIL = "der_curtail"

#: Engine element classes that are distributed energy resources. A DER
#: at a violating bus is screened as a cause and can be curtailed
#: (disabled) as a candidate fix; no partial-output primitive exists yet
#: (the S11 DER gap), so a curtail trial is a full curtailment.
DER_CLASSES = ("Generator", "PVSystem", "Storage")

#: Next-skill suggestions by violation kind (K3 places capacitors for
#: undervoltage; K1 mitigates overvoltage).
NEXT_SKILL_UNDERVOLTAGE = "capacitor_placement_optimization"
NEXT_SKILL_OVERVOLTAGE = "overvoltage_mitigation"


def classify_voltage_severity(deviation_pu: float) -> str:
    """Classify one violation's severity from its deviation beyond the limit.

    Cascade over the named constants in core/models.py: a deviation over
    V_SEVERITY_SEVERE_PU is "severe", a deviation at or above
    V_SEVERITY_MINOR_PU (the minor ceiling) is "moderate", and anything
    smaller is "minor" - the plan of record's bands (severe over 3%,
    moderate 2-3%, minor under 2%). The edge values live as named
    constants in core/models.py so the bands stay easy to change.
    """
    if deviation_pu > V_SEVERITY_SEVERE_PU:
        return "severe"
    if deviation_pu >= V_SEVERITY_MINOR_PU:
        return "moderate"
    return "minor"


def _root_cause(violation_kind: str, evidence: dict[str, Any]) -> str:
    """Pick one root-cause label from the five evidence items.

    The evidence set is the one the plan names: distance from source,
    downstream load, regulator at tap limit, capacitor state, DER
    present. The rules are evaluated in a fixed order so the same
    circuit always yields the same label.
    """
    if violation_kind == "overvoltage":
        if evidence["der_present"]:
            return CAUSE_DER
        if evidence["capacitor_at_bus_enabled"]:
            return CAUSE_CAPACITOR
        if evidence["regulator_at_tap_limit"]:
            return CAUSE_REGULATOR_LIMIT
        if evidence["downstream_kw"] <= LIGHT_LOAD_FRACTION * evidence["total_load_kw"]:
            return CAUSE_LIGHT_LOAD
        if not evidence["regulators_on_path"]:
            return CAUSE_SOURCE
        return CAUSE_UNDETERMINED

    if evidence["regulator_at_tap_limit"]:
        return CAUSE_REGULATOR_LIMIT
    if evidence["downstream_kw"] >= HEAVY_LOAD_FRACTION * evidence["total_load_kw"]:
        return CAUSE_HEAVY_LOAD
    if evidence["capacitor_at_bus_disabled"]:
        return CAUSE_CAPACITOR_DISABLED
    if evidence["distance_from_source"] >= FAR_FROM_SOURCE_HOPS:
        return CAUSE_LONG_FEEDER
    return CAUSE_UNDETERMINED


def _measure(session: CircuitSession) -> dict[str, Any]:
    """Snapshot the solved state: per-bus voltages, violations, losses."""
    data = session.get_data()
    return {
        "buses": data.buses,
        "violations": get_voltage_violations(data.buses),
        "losses_kw": float(data.solution.get("losses_kw", 0.0) or 0.0),
    }


def _summary(measurement: dict[str, Any]) -> dict[str, Any]:
    """Compact extremes + violations + losses, mirroring the MCP voltage summary keys."""
    buses = measurement["buses"]
    lowest = min(buses, key=lambda b: b.voltage_pu_min)
    highest = max(buses, key=lambda b: b.voltage_pu_max)
    return {
        "min_pu": round(lowest.voltage_pu_min, 6),
        "min_bus": lowest.name,
        "max_pu": round(highest.voltage_pu_max, 6),
        "max_bus": highest.name,
        "violation_count": len(measurement["violations"]),
        "violations": [
            {
                "bus": v["bus"],
                "worst_pu": round(v["worst_pu"], 6),
                "violation_type": v["violation_type"],
            }
            for v in measurement["violations"]
        ],
        "losses_kw": round(measurement["losses_kw"], 4),
    }


def _native(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Drop the skill's own trial shunts left behind by an earlier run.

    OpenDSS cannot delete elements, so a reverted trial leaves its
    capacitor or reactor behind, disabled. It is electrically absent but
    is not part of the user's circuit, so it must not show up as
    evidence or as a candidate fix - otherwise run 1 and run 2 of the
    same circuit would report different facts.
    """
    return [row for row in rows
            if not row["name"].startswith(TRIAL_NAME_PREFIX)]


def _gather_evidence(session: CircuitSession, bus: str) -> dict[str, Any]:
    """Read the five evidence items for one bus from the live engine."""
    data = session.get_data()
    total_load_kw = float(data.solution.get("total_load_kw", 0.0) or 0.0)

    path = session.trace_network(bus, "path_to_source")
    downstream = session.trace_network(bus, "downstream")
    path_data = path.get("data") or {}
    path_buses = path_data.get("buses") or []
    path_full_names = {e.get("full_name", "") for e in path_data.get("elements", [])}
    down_data = downstream.get("data") or {}

    regulators_on_path: list[dict[str, Any]] = []
    regulator_at_limit = False
    for reg in session.list_regulators():
        control_name = f"RegControl.{reg['name']}"
        transformer_name = f"Transformer.{reg['transformer']}"
        if control_name not in path_full_names and transformer_name not in path_full_names:
            continue
        at_limit = reg["tap"] >= reg["tap_max"] or reg["tap"] <= reg["tap_min"]
        regulators_on_path.append({
            "name": reg["name"],
            "tap": reg["tap"],
            "tap_min": reg["tap_min"],
            "tap_max": reg["tap_max"],
            "at_tap_limit": at_limit,
        })
        regulator_at_limit = regulator_at_limit or at_limit

    capacitors = [
        c for c in _native(session.list_capacitors())
        if (c.get("bus") or "").split(".")[0] == bus
    ]
    reactors = [
        r["name"] for r in _native(session.list_reactors())
        if (r.get("bus") or "").split(".")[0] == bus
    ]
    ders = [
        e for e in data.elements
        if e.class_name in DER_CLASSES
        and bus in [b.split(".")[0] for b in e.buses]
    ]

    return {
        "bus": bus,
        "distance_from_source": max(0, len(path_buses) - 1),
        "downstream_kw": round(float(down_data.get("downstream_kw", 0.0) or 0.0), 4),
        "downstream_kvar": round(float(down_data.get("downstream_kvar", 0.0) or 0.0), 4),
        "total_load_kw": total_load_kw,
        "regulators_on_path": regulators_on_path,
        "regulator_at_tap_limit": regulator_at_limit,
        "capacitors_at_bus": [
            {"name": c["name"], "kvar": c["kvar"], "enabled": c["enabled"]}
            for c in capacitors
        ],
        "capacitor_at_bus_enabled": any(c["enabled"] for c in capacitors),
        "capacitor_at_bus_disabled": any(not c["enabled"] for c in capacitors),
        "reactors_at_bus": reactors,
        "der_present": bool(ders),
        "ders_at_bus": [e.full_name for e in ders],
    }


def _analyze(session: CircuitSession, violations: list[dict[str, Any]]
             ) -> list[dict[str, Any]]:
    """Severity + rule-based root cause per violating bus, worst first."""
    root_causes: list[dict[str, Any]] = []
    for violation in violations:
        bus = violation["bus"]
        kind = violation["violation_type"]
        limit = V_VIOLATION_HIGH if kind == "overvoltage" else V_VIOLATION_LOW
        deviation = abs(violation["worst_pu"] - limit)
        evidence = _gather_evidence(session, bus)
        root_causes.append({
            "bus": bus,
            "violation_type": kind,
            "limit_pu": limit,
            "worst_pu": round(violation["worst_pu"], 6),
            "deviation_pu": round(deviation, 6),
            "severity": classify_voltage_severity(deviation),
            "cause": _root_cause(kind, evidence),
            "evidence": evidence,
        })
    root_causes.sort(key=lambda rc: (-rc["deviation_pu"], rc["bus"]))
    return root_causes


def _trial_element_name(kind: str, bus: str) -> str:
    """Deterministic element name for a trial shunt at a bus."""
    safe = "".join(ch if ch.isalnum() else "_" for ch in bus.lower())
    return f"{TRIAL_NAME_PREFIX}{kind}_{safe}"


def _ensure_capacitor(session: CircuitSession, name: str, bus: str,
                      kvar: float) -> None:
    """Create the trial capacitor, or re-size the existing one in place.

    Mirrors ensure_reactor: a fixed name so repeated trials (and repeated
    runs) reuse one element instead of accumulating copies.
    """
    existing = {c["name"] for c in session.list_capacitors()}
    if name in existing:
        session.set_capacitor_state(name, kvar=kvar, enabled=True)
        return
    session.create_capacitor(bus, kvar, name=name)


def _candidate_fixes(session: CircuitSession,
                     root_causes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Every candidate fix the skill knows how to trial, in a fixed order.

    Each candidate carries the zero-argument ``change`` closure that
    apply_and_solve will run. The uniform tap-step candidate is generated
    once per direction (not once per violating bus) because it acts on
    every regulator at once.
    """
    candidates: list[dict[str, Any]] = []
    regulators = session.list_regulators()
    over_buses = [rc["bus"] for rc in root_causes
                  if rc["violation_type"] == "overvoltage"]
    under_buses = [rc["bus"] for rc in root_causes
                   if rc["violation_type"] == "undervoltage"]

    if regulators and over_buses:
        room = min(r["tap"] - r["tap_min"] for r in regulators)
        if room >= VVA_TAP_STEP:
            taps = {r["name"]: r["tap"] - VVA_TAP_STEP for r in regulators}
            moved = ", ".join(
                f"{r['name']} {r['tap']}->{r['tap'] - VVA_TAP_STEP}"
                for r in regulators
            )
            candidates.append({
                "fix": FIX_TAP_STEP,
                "description": (
                    f"lower every regulator tap by {VVA_TAP_STEP} step ({moved})"
                ),
                "target_bus": None,
                "violation_kind": "overvoltage",
                "change": lambda taps=taps: session.set_regulator_taps(taps),
            })

    if regulators and under_buses:
        room = min(r["tap_max"] - r["tap"] for r in regulators)
        if room >= VVA_TAP_STEP:
            taps = {r["name"]: r["tap"] + VVA_TAP_STEP for r in regulators}
            moved = ", ".join(
                f"{r['name']} {r['tap']}->{r['tap'] + VVA_TAP_STEP}"
                for r in regulators
            )
            candidates.append({
                "fix": FIX_TAP_STEP,
                "description": (
                    f"raise every regulator tap by {VVA_TAP_STEP} step ({moved})"
                ),
                "target_bus": None,
                "violation_kind": "undervoltage",
                "change": lambda taps=taps: session.set_regulator_taps(taps),
            })

    for root_cause in root_causes:
        bus = root_cause["bus"]
        kind = root_cause["violation_type"]

        if kind == "overvoltage":
            for cap in (c for c in _native(session.list_capacitors())
                        if (c.get("bus") or "").split(".")[0] == bus
                        and c["enabled"]):
                name = cap["name"]
                candidates.append({
                    "fix": FIX_CAPACITOR_SWITCH_OFF,
                    "description": (
                        f"switch off capacitor {name} "
                        f"({cap['kvar']} kvar) at {bus}"
                    ),
                    "target_bus": bus,
                    "violation_kind": kind,
                    "change": lambda name=name: session.set_capacitor_state(
                        name, enabled=False),
                })

            for der in (e for e in session.get_data().elements
                        if e.class_name in DER_CLASSES
                        and bus in [b.split(".")[0] for b in e.buses]):
                full_name = der.full_name
                candidates.append({
                    "fix": FIX_DER_CURTAIL,
                    "description": (
                        f"curtail {full_name} at {bus} (disable it: "
                        "full curtailment - no partial-output "
                        "primitive exists yet)"
                    ),
                    "target_bus": bus,
                    "violation_kind": kind,
                    "change": lambda full_name=full_name: session.remove_shunt(full_name),
                })

            kv_ll = round(next(b for b in session.get_data().buses
                               if b.name == bus).kv_base * (3 ** 0.5), 4)
            reactor_name = _trial_element_name("reactor", bus)
            for kvar in VVA_REACTOR_KVARS:

                def change(
                        name: str = reactor_name,
                        kvar: float = kvar,
                        bus: str = bus,
                        kv_ll: float = kv_ll) -> None:
                    session.ensure_reactor(name, bus, kv_ll, kvar)
                    session.set_reactor_state(
                        name, kvar=kvar, enabled=True)

                candidates.append({
                    "fix": FIX_REACTOR_ADD,
                    "description": (
                        f"add {kvar:g} kvar shunt reactor "
                        f"{reactor_name} at {bus}"
                    ),
                    "target_bus": bus,
                    "violation_kind": kind,
                    "change": change,
                })
        else:
            for cap in (c for c in _native(session.list_capacitors())
                        if (c.get("bus") or "").split(".")[0] == bus
                        and not c["enabled"]):
                name = cap["name"]
                candidates.append({
                    "fix": FIX_CAPACITOR_ENERGIZE,
                    "description": (
                        f"energize capacitor {name} "
                        f"({cap['kvar']} kvar) at {bus}"
                    ),
                    "target_bus": bus,
                    "violation_kind": kind,
                    "change": lambda name=name: session.set_capacitor_state(
                        name, enabled=True),
                })

            for reactor in (r for r in _native(session.list_reactors())
                            if (r.get("bus") or "").split(".")[0] == bus
                            and r["enabled"]):
                name = reactor["name"]
                candidates.append({
                    "fix": FIX_REACTOR_SWITCH_OFF,
                    "description": (
                        f"switch off reactor {name} "
                        f"({reactor['kvar']} kvar) at {bus}"
                    ),
                    "target_bus": bus,
                    "violation_kind": kind,
                    "change": lambda name=name: session.set_reactor_state(
                        name, enabled=False),
                })

            capacitor_name = _trial_element_name("cap", bus)
            for kvar in VVA_CAPACITOR_KVARS:

                def change(
                        name: str = capacitor_name,
                        kvar: float = kvar,
                        bus: str = bus) -> None:
                    _ensure_capacitor(session, name, bus, kvar)

                candidates.append({
                    "fix": FIX_CAPACITOR_ADD,
                    "description": (
                        f"add {kvar:g} kvar capacitor "
                        f"{capacitor_name} at {bus}"
                    ),
                    "target_bus": bus,
                    "violation_kind": kind,
                    "change": change,
                })

    return candidates


def _trial_candidates(session: CircuitSession, ctx: SkillContext,
                      candidates: list[dict[str, Any]]
                      ) -> tuple[list[dict[str, Any]], str | None]:
    """Trial every candidate: checkpoint -> apply_and_solve -> revert."""
    results: list[dict[str, Any]] = []
    stopped: str | None = None
    total = len(candidates)
    for index, candidate in enumerate(candidates, start=1):
        if ctx.cancelled():
            stopped = f"cancelled after {index - 1} of {total} trials"
            break
        if ctx.remaining_budget() <= 0:
            stopped = f"time budget exhausted after {index - 1} of {total} trials"
            break
        token = ctx.checkpoint()
        delta = session.apply_and_solve(candidate["change"])
        session.revert(token)
        cleared = len(delta.cleared_violations)
        new = len(delta.new_violations)
        results.append({
            "fix": candidate["fix"],
            "description": candidate["description"],
            "target_bus": candidate["target_bus"],
            "violation_kind": candidate["violation_kind"],
            "violations_cleared": cleared,
            "new_violations": new,
            "net_violations_cleared": cleared - new,
            "violation_count_after": delta.after["violation_count"],
            "losses_kw_before": round(delta.before["losses_kw"], 4),
            "losses_kw_after": round(delta.after["losses_kw"], 4),
            "top_affected_buses": delta.top_affected_buses,
        })
        ctx.progress(f"trialed {index}/{total}: {candidate['description']}",
                     index / total if total else 1.0)
    return results, stopped


def _rank(results: list[dict[str, Any]], max_fixes: int
          ) -> list[dict[str, Any]]:
    """Rank by violations cleared, then losses, then description."""
    ranked = sorted(
        results,
        key=lambda r: (-r["net_violations_cleared"], r["losses_kw_after"],
                       r["description"]),
    )
    for position, row in enumerate(ranked, start=1):
        row["rank"] = position
    return ranked[:max(0, max_fixes)]


def _fingerprint(session: CircuitSession) -> tuple[Any, ...]:
    """Everything the circuit-identity check compares, as comparable data."""
    data = session.get_data()
    voltages = {
        b.name: (round(b.voltage_pu_min, 9), round(b.voltage_pu_max, 9))
        for b in data.buses
    }
    losses = float(data.solution.get("losses_kw", 0.0) or 0.0)
    regulators = sorted(
        (r["name"], r["tap"], r["enabled"]) for r in session.list_regulators()
    )
    capacitors = sorted(
        (c["name"], round(c["kvar"], 6), c["enabled"])
        for c in session.list_capacitors()
    )
    reactors = sorted(
        (r["name"], round(r["kvar"], 6), r["enabled"])
        for r in session.list_reactors()
    )
    return voltages, losses, regulators, capacitors, reactors


def _fingerprints_match(first: tuple[Any, ...],
                        second: tuple[Any, ...]) -> bool:
    """True when two fingerprints describe the same electrical circuit.

    Trial elements left behind disabled (OpenDSS cannot delete) are
    electrically inert, so the fingerprint compares voltages, losses,
    regulator taps and shunt states - not the raw element-name set.
    """
    voltages_a, losses_a, regs_a, caps_a, reactors_a = first
    voltages_b, losses_b, regs_b, caps_b, reactors_b = second
    if set(voltages_a) != set(voltages_b):
        return False
    for bus, (min_a, max_a) in voltages_a.items():
        min_b, max_b = voltages_b[bus]
        if abs(min_a - min_b) > IDENTITY_TOLERANCE_PU:
            return False
        if abs(max_a - max_b) > IDENTITY_TOLERANCE_PU:
            return False
    if abs(losses_a - losses_b) > IDENTITY_LOSSES_RTOL * max(1.0, abs(losses_b)):
        return False
    if regs_a != regs_b:
        return False
    return _shunts_match(caps_a, caps_b) and _shunts_match(reactors_a, reactors_b)


def _shunts_match(before_rows: list[tuple[Any, ...]],
                  after_rows: list[tuple[Any, ...]]) -> bool:
    """Every shunt from before is unchanged; leftover trial shunts are inert.

    OpenDSS cannot delete elements, so a trial shunt stays behind after
    the revert, disabled. It is electrically absent, so an extra row is
    accepted only while it is disabled; a shunt that existed before the
    run must match exactly (name, kvar, enabled).
    """
    before = {row[0]: row for row in before_rows}
    after = {row[0]: row for row in after_rows}
    for name, row in before.items():
        if after.get(name) != row:
            return False
    for name, row in after.items():
        if name not in before and row[2]:
            return False
    return True


class VoltageViolationAnalysisParams(BaseModel):
    """Intent-level parameters for the voltage violation analysis."""

    bus: str | None = Field(
        default=None,
        description=(
            "Restrict the analysis to one bus (base name, for example "
            "'rg60'). Omit to analyze every violating bus."
        ),
    )
    max_fixes: int = Field(
        default=VVA_MAX_CANDIDATES,
        ge=1,
        le=100,
        description="Maximum number of ranked candidate fixes in the report.",
    )


class VoltageViolationAnalysisSkill(Skill):
    """K2: classify violations, name root causes, rank fixes by trial."""

    id = "voltage_violation_analysis"
    title = "Voltage Violation Analysis"
    when_to_use = (
        "Explain every voltage violation on the circuit: how severe each "
        "one is, what is causing it, and which fix (regulator tap step, "
        "capacitor, reactor, or DER curtail) would clear the most "
        "violations for the least loss. Read-only: every candidate fix is "
        "trialed on a checkpoint and reverted, so the circuit is left "
        "untouched. Pass bus to analyze one bus only."
    )
    params_model = VoltageViolationAnalysisParams
    mutates = False

    def run(self, ctx: SkillContext, params: dict[str, Any]) -> SkillReport:
        try:
            args = VoltageViolationAnalysisParams(**params)
        except ValidationError as exc:
            detail = exc.errors()[0]
            field = ".".join(str(part) for part in detail["loc"]) or "params"
            raise ValueError(
                f"Invalid parameter '{field}': {detail['msg']}"
            ) from exc
        session = ctx.session

        ctx.progress("measuring baseline voltages", 0.0)
        baseline = _measure(session)
        violations = baseline["violations"]

        if args.bus:
            data = session.get_data()
            if data.bus_by_name(args.bus) is None:
                all_names = [b.name for b in data.buses]
                close = difflib.get_close_matches(args.bus, all_names,
                                                  n=3, cutoff=0.6)
                hint = f"Unknown bus '{args.bus}'"
                if close:
                    hint += f". Did you mean: {', '.join(close)}?"
                raise ValueError(hint)
            wanted = args.bus.split(".")[0]
            violations = [v for v in violations
                          if v["bus"].split(".")[0] == wanted]

        if not violations:
            total_buses = len(session.get_data().buses)
            where = f"at bus '{args.bus}'" if args.bus else f"on {total_buses} buses"
            steps = [
                f"no voltage violations {where}: every bus is within "
                f"{V_VIOLATION_LOW}-{V_VIOLATION_HIGH} pu",
            ]
            return SkillReport(
                steps=steps,
                before=_summary(baseline),
                after=_summary(_measure(session)),
                actions=[],
                verified=True,
                applied=False,
                recommendation=(
                    f"No voltage violations {where} (every bus is within "
                    f"{V_VIOLATION_LOW}-{V_VIOLATION_HIGH} pu); nothing to "
                    "rank."
                ),
                next_skill=None,
            )

        # Snapshot the circuit identity BEFORE freezing regulator
        # control: the trials must leave the circuit exactly as it
        # is now, and the restored control mode can re-regulate on
        # the final solve.
        baseline_fingerprint = _fingerprint(session)

        # Freeze regulator control for the trials: with regulation
        # live, a tap-step trial is re-regulated away before it can
        # be measured. The original mode is restored in the finally
        # block below.
        original_mode = session.get_control_mode()
        try:
            session.freeze_regulator_control()
            ctx.progress("analyzing root causes", 0.05)
            root_causes = _analyze(session, violations)
            candidates = _candidate_fixes(session, root_causes)
            ctx.progress(f"trialing {len(candidates)} candidate fixes", 0.1)
            results, stopped = _trial_candidates(session, ctx, candidates)
        finally:
            session.set_control_mode(original_mode)
            session.solve()

        final = _measure(session)
        verified = _fingerprints_match(baseline_fingerprint,
                                       _fingerprint(session))

        ranked = _rank(results, args.max_fixes)
        before = _summary(baseline)
        before["root_causes"] = root_causes
        before["buses"] = {
            b.name: {"min_pu": round(b.voltage_pu_min, 6),
                     "max_pu": round(b.voltage_pu_max, 6)}
            for b in baseline["buses"]
        }
        after = _summary(final)
        after["buses"] = {
            b.name: {"min_pu": round(b.voltage_pu_min, 6),
                     "max_pu": round(b.voltage_pu_max, 6)}
            for b in final["buses"]
        }
        after["circuit_identical"] = verified

        cause_list = ", ".join(
            f"{rc['bus']}={rc['cause']}" for rc in root_causes
        )
        steps = [
            f"measured {len(baseline['buses'])} buses: "
            f"{len(violations)} violation(s), losses "
            f"{before['losses_kw']} kW",
            f"root causes: {cause_list}",
            f"trialed {len(results)} candidate fix(es) with "
            "checkpoint -> apply_and_solve -> revert",
        ]
        if stopped:
            steps.append(f"stopped early: {stopped}")
        if ranked:
            steps.append(
                "ranked by violations cleared then losses; top fix: "
                f"{ranked[0]['description']}"
            )
        steps.append(f"circuit identical after the run: {verified}")

        worst = root_causes[0]
        violation_sentence = "; ".join(
            f"{rc['bus']} is {rc['deviation_pu']:.3f} pu beyond the "
            f"{rc['limit_pu']} pu limit ({rc['severity']} "
            f"{rc['violation_type']}, cause: {rc['cause']})"
            for rc in root_causes
        )
        if ranked:
            top = ranked[0]
            fix_sentence = (
                f"Best fix: {top['description']} - clears "
                f"{top['net_violations_cleared']} of {len(violations)} "
                f"violation(s), losses {top['losses_kw_before']} -> "
                f"{top['losses_kw_after']} kW."
            )
        else:
            fix_sentence = "No candidate fix was trialed."
        if stopped:
            fix_sentence += f" ({stopped}.)"
        recommendation = (
            f"{len(violations)} voltage violation(s): {violation_sentence}. "
            f"{fix_sentence} The circuit was left unchanged."
        )

        if any(rc["violation_type"] == "undervoltage" for rc in root_causes):
            next_skill = NEXT_SKILL_UNDERVOLTAGE
        elif any(rc["violation_type"] == "overvoltage" for rc in root_causes):
            next_skill = NEXT_SKILL_OVERVOLTAGE
        else:
            next_skill = None

        ctx.progress("complete", 1.0)
        return SkillReport(
            steps=steps,
            before=before,
            after=after,
            actions=ranked,
            verified=verified,
            applied=False,
            recommendation=recommendation,
            next_skill=next_skill,
        )
