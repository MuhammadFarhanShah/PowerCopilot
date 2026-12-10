"""Skill K5: DER hosting capacity — "how much can bus Y host".

    Placeholders for S18 step 3. The full skill does a binary search for the largest
    DER kW with no voltage violation under two load scenarios (minimum load and
    peak load) and, when ``size_kw`` is supplied, reports the impact of that
    injection. ``mutates=True``: a completed run leaves the evaluated DER applied
    on the live circuit (and reverts it on cancel or error), so run_skill
    checkpoints and the app's change adapter can write the same result into the
    drawing.

    State "steady-state voltage screening only"; this is not IEEE 1547 compliance.
    """
from __future__ import annotations

import difflib
import math
from typing import Any

from pydantic import BaseModel, Field, ValidationError

from core.models import V_VIOLATION_HIGH, V_VIOLATION_LOW
from core.session import CircuitSession
from core.skills.base import Skill, SkillReport
from core.skills.context import SkillContext
import opendssdirect as dss


def _unknown_bus_error(bus: str, data) -> str:
    """Plain-words error for an unknown bus, with a closest-match hint.

    Mirrors the K2 skill's behaviour: a near-miss like 'rg6' or '6750'
    names the bus the caller probably meant instead of leaving them to
    guess from a 16-bus list.
    """
    all_names = [b.name for b in data.buses]
    close = difflib.get_close_matches(bus, all_names, n=3, cutoff=0.6)
    hint = f"Unknown bus '{bus}'"
    if close:
        hint += f". Did you mean: {', '.join(close)}?"
    else:
        hint += f". Did you mean one of: {', '.join(all_names[:10])}?"
    return hint

#: Fraction of peak load used for the minimum-load scenario.
#:
#: This is a screening assumption, not a measured value: the user must review
#: it before trusting the hosting-capacity number it produces.
MIN_LOAD_FRACTION = 0.30

#: Fraction of peak load used for the peak-load scenario.
PEAK_LOAD_FRACTION = 1.0

#: Upper bound (kW) for the binary search. Larger DERs are not searched.
SEARCH_CEILING_KW = 5000.0

#: Convergence tolerance (kW) for the binary search.
SEARCH_TOLERANCE_KW = 25.0


class DerHostingCapacityParams(BaseModel):
    """Intent-level parameters for the DER hosting capacity skill."""

    bus: str = Field(
        description="Bus to evaluate the DER impact on (for example '675', '611').",
    )
    size_kw: float | None = Field(
        default=None,
        description=(
            "DER size in kW. Omit to run the binary search for the largest "
            "hostable size; supply it to report the impact of that exact size."
        ),
    )
    kind: str = Field(
        default="generator",
        description=(
            "DER kind: 'generator' (constant kW + pf model) or 'pv'. "
            "Defaults to 'generator'."
        ),
    )


class DerHostingCapacitySkill(Skill):
    """K5: DER hosting capacity and impact screening.

    Placeholder implementation. The full search (binary search over DER kW
    under a minimum-load and a peak-load scenario, with a non-monotonicity
    spot-check above the answer) is not yet wired up; this class exists so the
    skill is registered, reachable through ``run_skill``, and covered by the
    admission tests.
    """

    id = "der_hosting_capacity"
    title = "DER Hosting Capacity"
    when_to_use = (
        "Answer 'how much DER can this bus host' or 'what is the impact of "
        "X MW at bus Y'. Runs a binary search for the largest violation-free "
        "DER size under a minimum-load and a peak-load scenario, or reports "
        "the voltage impact of a supplied size. Steady-state voltage screening "
        "only — this is not IEEE 1547 compliance."
    )
    params_model = DerHostingCapacityParams
    mutates = True

    def run(self, ctx: SkillContext, params: dict[str, Any]) -> SkillReport:
        try:
            args = DerHostingCapacityParams(**params)
        except ValidationError as exc:
            detail = exc.errors()[0]
            field = ".".join(str(part) for part in detail["loc"]) or "params"
            raise ValueError(f"Invalid parameter '{field}': {detail['msg']}") from exc

        session: CircuitSession = ctx.session

        if args.size_kw is not None:
            return self._run_impact_mode(ctx, session, args)

        return self._run_search_mode(ctx, session, args)

    def _run_impact_mode(
        self,
        ctx: SkillContext,
        session: CircuitSession,
        args: DerHostingCapacityParams,
    ) -> SkillReport:
        """Run impact assessment for a given DER size at a bus."""
        ctx.start_timer()
        token = session.checkpoint()

        if ctx.cancelled():
            before = session.get_compact_voltages().get("summary", {})
            return SkillReport(
                steps=["impact: cancelled before start"],
                before=before,
                after=before,
                actions=[],
                verified=False,
                applied=False,
                recommendation="DER impact assessment cancelled before it started.",
                next_skill=None,
            )

        der_name = ""
        original_load_mult = 1.0
        original_mode = session.get_control_mode()

        try:
            data = session.get_data()
            bus_match = next((b for b in data.buses if b.name == args.bus), None)
            if bus_match is None:
                raise ValueError(_unknown_bus_error(args.bus, data))

            if args.kind == "pv":
                der_name = session.create_generator(
                    bus=args.bus,
                    kw=args.size_kw,
                    pf=1.0,
                    name=f"ai_der_pv_{args.bus}",
                    model=1,
                )
            else:
                der_name = session.create_generator(
                    bus=args.bus,
                    kw=args.size_kw,
                    pf=1.0,
                    name=f"ai_der_gen_{args.bus}",
                    model=1,
                )

            with session._lock:
                dss.Text.Command(f"Edit Generator.{der_name} kw={float(args.size_kw)}")

            # Disable the DER initially so we can measure baseline without it
            session.set_generator_state(der_name, enabled=False)
            session.freeze_regulator_control()

            scenarios = [
                ("minimum_load", MIN_LOAD_FRACTION),
                ("peak_load", PEAK_LOAD_FRACTION),
            ]

            scenario_results = []
            before_overall = session.get_compact_voltages().get("summary", {})

            for idx, (scenario_name, load_fraction) in enumerate(scenarios):
                if ctx.cancelled():
                    scenario_results.append({
                        "scenario": scenario_name,
                        "status": "cancelled",
                    })
                    break

                if ctx.remaining_budget() <= 0:
                    scenario_results.append({
                        "scenario": scenario_name,
                        "status": "time_budget_exhausted",
                    })
                    break

                ctx.progress(f"running {scenario_name} scenario", idx / len(scenarios))

                session.set_load_multiplier(load_fraction)
                session.solve()

                baseline_snapshot = self._measure_voltages(session)
                baseline_violations = session.get_violations().get("data", {}).get("violations", [])

                # Enable DER for impact assessment
                session.set_generator_state(der_name, enabled=True)
                session.set_load_multiplier(load_fraction)
                session.solve()

                after_snapshot = self._measure_voltages(session)
                after_violations = session.get_violations().get("data", {}).get("violations", [])

                # Disable DER for next scenario
                session.set_generator_state(der_name, enabled=False)

                voltage_changes = self._compute_voltage_changes(baseline_snapshot, after_snapshot)
                top_5_changes = voltage_changes[:5]

                new_violations = [
                    v for v in after_violations
                    if not any(
                        bv["bus"] == v["bus"] and bv["violation_type"] == v["violation_type"]
                        for bv in baseline_violations
                    )
                ]

                reverse_flow = self._detect_reverse_flow(session)

                scenario_results.append({
                    "scenario": scenario_name,
                    "load_fraction": load_fraction,
                    "baseline_summary": self._summarize_snapshot(baseline_snapshot, baseline_violations),
                    "after_summary": self._summarize_snapshot(after_snapshot, after_violations),
                    "top_5_voltage_changes": top_5_changes,
                    "new_violations": new_violations,
                    "reverse_power_flow_kw": reverse_flow,
                })

            ctx.progress("complete", 1.0)

            final_snapshot = session.get_compact_voltages().get("summary", {})
            steps = [
                f"impact assessment: {args.size_kw:.1f} kW {args.kind} at bus {args.bus}",
                "steady-state voltage screening only",
            ]
            for sr in scenario_results:
                if sr.get("status"):
                    steps.append(f"  {sr['scenario']}: {sr['status']}")
                else:
                    nv = len(sr["new_violations"])
                    rp = sr["reverse_power_flow_kw"]
                    rp_str = f"{rp:.1f} kW" if rp is not None else "not detected/unknown"
                    steps.append(
                        f"  {sr['scenario']} (load={sr['load_fraction']:.0%}): "
                        f"{nv} new violation(s), reverse flow {rp_str}"
                    )

            return SkillReport(
                steps=steps,
                before=before_overall,
                after=final_snapshot,
                actions=scenario_results + [self._placement_record(der_name, args)],
                verified=True,
                applied=True,
                recommendation=(
                    f"Steady-state voltage screening only: {args.size_kw:.1f} kW {args.kind} "
                    f"at bus {args.bus} assessed under minimum and peak load. "
                    "This is not IEEE 1547 compliance."
                ),
                next_skill=None,
            )

        except Exception as exc:
            return SkillReport(
                steps=[f"error: {exc}"],
                before={},
                after={},
                actions=[],
                verified=False,
                applied=False,
                recommendation=f"Impact assessment failed: {exc}",
                next_skill=None,
            )
        finally:
            if der_name:
                # Disable the generator element (OpenDSS has no Delete command)
                try:
                    session._edit_shunt("Generator", der_name, enabled=False)
                except Exception:
                    pass
            session.set_control_mode(original_mode)
            session.set_load_multiplier(1.0)
            session.revert(token)
            session.solve()

    def _run_search_mode(
        self,
        ctx: SkillContext,
        session: CircuitSession,
        args: DerHostingCapacityParams,
    ) -> SkillReport:
        """Binary search for the largest DER kW with no voltage violation in both scenarios."""
        ctx.start_timer()
        token = session.checkpoint()

        if ctx.cancelled():
            before = session.get_compact_voltages().get("summary", {})
            return SkillReport(
                steps=["search: cancelled before start"],
                before=before,
                after=before,
                actions=[],
                verified=False,
                applied=False,
                recommendation="DER hosting capacity search cancelled before it started.",
                next_skill=None,
            )

        der_name = ""
        original_mode = session.get_control_mode()
        scenarios = [
            ("minimum_load", MIN_LOAD_FRACTION),
            ("peak_load", PEAK_LOAD_FRACTION),
        ]

        try:
            data = session.get_data()
            bus_match = next((b for b in data.buses if b.name == args.bus), None)
            if bus_match is None:
                raise ValueError(_unknown_bus_error(args.bus, data))

            if args.kind == "pv":
                der_name = session.create_generator(
                    bus=args.bus,
                    kw=0.0,  # will be updated each iteration
                    pf=1.0,
                    name=f"ai_der_pv_{args.bus}",
                    model=1,
                )
            else:
                der_name = session.create_generator(
                    bus=args.bus,
                    kw=0.0,
                    pf=1.0,
                    name=f"ai_der_gen_{args.bus}",
                model=1,
            )

            session.freeze_regulator_control()

            # Check if ceiling itself has no violation
            ceiling_violations, ceiling_limiting = self._check_size(
                ctx, session, der_name, args.bus, SEARCH_CEILING_KW, scenarios
            )
            if not ceiling_violations:
                # No voltage violation even at ceiling - check thermal at ceiling
                thermal_violations, not_checked = self._check_thermal_loading(
                    ctx, session, der_name, args.bus, SEARCH_CEILING_KW, scenarios
                )

                # Non-monotonic check at ceiling (not applicable since at ceiling)
                non_monotonic = False
                non_mono_details = []

                before = session.get_compact_voltages().get("summary", {})
                session.revert(token)
                session.set_load_multiplier(1.0)
                session.solve()

                steps = [
                    f"search: DER hosting capacity at bus {args.bus} ({args.kind})",
                    f"ceiling {SEARCH_CEILING_KW:.0f} kW has no voltage violation in either scenario",
                    "result: >= ceiling, not limited by voltage",
                ]

                # Thermal check report
                if thermal_violations:
                    steps.append(f"THERMAL VIOLATIONS at ceiling: {len(thermal_violations)} element(s) exceed 100% loading")
                    for tv in thermal_violations:
                        steps.append(f"  {tv['element']} ({tv['scenario']}): {tv['loading_pct']:.1f}%")
                elif not_checked and len(not_checked) > 0:
                    elem_results = session.get_element_results()
                    has_any_loading_data = any(
                        row.get("loading_pct") is not None for row in elem_results.get("data", [])
                    )
                    if has_any_loading_data:
                        steps.append(f"thermal: no violations; {len(not_checked)} element(s) not checked (no rating)")
                        unique_not_checked = {}
                        for nc in not_checked:
                            unique_not_checked[nc['element']] = nc
                        for elem, info in list(unique_not_checked.items())[:10]:
                            steps.append(f"  not checked: {elem} (no rating)")
                        if len(unique_not_checked) > 10:
                            steps.append(f"  ... and {len(unique_not_checked) - 10} more")
                    else:
                        steps.append("thermal: not checked (no loading data available)")
                else:
                    steps.append("thermal: no violations")

                limited_by = "voltage"
                if thermal_violations:
                    limited_by = "voltage+thermal"

                return SkillReport(
                    steps=steps,
                    before=before,
                    after=before,
                    actions=[{
                        "mode": "search",
                        "bus": args.bus,
                        "kind": args.kind,
                        "hosting_capacity_kw": f">= {SEARCH_CEILING_KW:.0f}",
                        "limited_by": limited_by,
                        "limiting_scenario": None,
                        "limiting_bus": None,
                        "iterations": 1,
                        "time_budget_exhausted": False,
                        "thermal_violations": thermal_violations,
                        "thermal_not_checked_count": len(not_checked),
                        "non_monotonic": non_monotonic,
                        "non_monotonic_details": non_mono_details,
                    }],
                    verified=True,
                    applied=False,
                    recommendation=(
                        f"Steady-state voltage screening only: bus {args.bus} can host "
                        f">= {SEARCH_CEILING_KW:.0f} kW {args.kind} without voltage violations "
                        f"under minimum ({MIN_LOAD_FRACTION:.0%}) and peak ({PEAK_LOAD_FRACTION:.0%}) load. "
                        f"Thermal: {'violations found' if thermal_violations else 'no violations'}"
                        f"{' (some elements not checked)' if not_checked and not thermal_violations else ''}. "
                        "This is not IEEE 1547 compliance."
                    ),
                    next_skill=None,
                )

            # Binary search between 0 and ceiling
            low = 0.0
            high = SEARCH_CEILING_KW
            best_valid = 0.0
            best_valid_violations = None
            best_valid_limiting = None
            iterations = 0
            progress_counter = 0

            while high - low > SEARCH_TOLERANCE_KW:
                if ctx.cancelled():
                    return self._build_cancelled_report(ctx, session, token, args, scenarios,
                                                        best_valid, best_valid_limiting, iterations, True)

                if ctx.remaining_budget() <= 0:
                    return self._build_cancelled_report(ctx, session, token, args, scenarios,
                                                        best_valid, best_valid_limiting, iterations, False)

                mid = (low + high) / 2.0
                iterations += 1
                progress_counter += 1

                if progress_counter % 3 == 0:
                    ctx.progress(f"binary search iteration {iterations}", min(0.9, iterations * 0.05))

                violations, limiting = self._check_size(
                    ctx, session, der_name, args.bus, mid, scenarios
                )

                if not violations:
                    # Valid - try higher
                    best_valid = mid
                    best_valid_violations = violations
                    best_valid_limiting = limiting
                    low = mid
                else:
                    # Invalid - try lower
                    high = mid

            # Verify at the final answer
            final_violations, final_limiting = self._check_size(
                ctx, session, der_name, args.bus, best_valid, scenarios
            )

            # Find limiting scenario by checking just above the answer
            limiting_info = None
            if best_valid < SEARCH_CEILING_KW:
                check_kw = min(best_valid + SEARCH_TOLERANCE_KW, SEARCH_CEILING_KW)
                _, limiting_info = self._check_size(
                    ctx, session, der_name, args.bus, check_kw, scenarios
                )

            # Thermal check at the answer
            thermal_violations, not_checked = self._check_thermal_loading(
                ctx, session, der_name, args.bus, best_valid, scenarios
            )

            # Non-monotonic spot-check: test 3 sizes above the answer
            non_monotonic, non_mono_details = self._non_monotonic_spot_check(
                ctx, session, der_name, args.bus, best_valid, scenarios
            )

            before = session.get_compact_voltages().get("summary", {})
            session.revert(token)
            session.set_load_multiplier(1.0)
            session.solve()

            ctx.progress("complete", 1.0)

            limiting_scenario = limiting_info["scenario"] if limiting_info else None
            limiting_bus = limiting_info["bus"] if limiting_info else None

            steps = [
                f"search: DER hosting capacity at bus {args.bus} ({args.kind})",
                f"binary search between 0 and {SEARCH_CEILING_KW:.0f} kW, tolerance {SEARCH_TOLERANCE_KW:.1f} kW",
                f"iterations: {iterations}",
                f"result: {best_valid:.1f} kW",
            ]
            if limiting_scenario:
                steps.append(f"limiting scenario: {limiting_scenario}")
                steps.append(f"limiting bus: {limiting_bus}")
            else:
                steps.append("no limiting scenario found at answer (should not happen)")

            # Thermal check report
            if thermal_violations:
                steps.append(f"THERMAL VIOLATIONS at answer: {len(thermal_violations)} element(s) exceed 100% loading")
                for tv in thermal_violations:
                    steps.append(f"  {tv['element']} ({tv['scenario']}): {tv['loading_pct']:.1f}%")
            elif not_checked and len(not_checked) > 0:
                # Check if ANY element had loading data
                elem_results = session.get_element_results()
                has_any_loading_data = any(
                    row.get("loading_pct") is not None for row in elem_results.get("data", [])
                )
                if has_any_loading_data:
                    steps.append(f"thermal: no violations; {len(not_checked)} element(s) not checked (no rating)")
                    # List unique not-checked elements
                    unique_not_checked = {}
                    for nc in not_checked:
                        unique_not_checked[nc['element']] = nc
                    for elem, info in list(unique_not_checked.items())[:10]:  # limit to 10
                        steps.append(f"  not checked: {elem} (no rating)")
                    if len(unique_not_checked) > 10:
                        steps.append(f"  ... and {len(unique_not_checked) - 10} more")
                else:
                    steps.append("thermal: not checked (no loading data available)")
            else:
                steps.append("thermal: no violations")

            # Non-monotonic spot-check report
            if non_monotonic:
                steps.append("NON-MONOTONIC: spot-check above answer found violation-free size(s)")
                for d in non_mono_details:
                    if d["is_violation_free"]:
                        steps.append(
                            f"  {d['test_size_kw']:.1f} kW ({d['multiplier']:.2f}x) is violation-free — "
                            "regulators can break monotonicity assumption"
                        )
            else:
                steps.append("non-monotonic spot-check: no violation-free sizes found above answer")
                for d in non_mono_details:
                    steps.append(
                        f"  {d['test_size_kw']:.1f} kW ({d['multiplier']:.2f}x): "
                        f"{d['voltage_violations']} voltage + {d['thermal_violations']} thermal violation(s)"
                    )

            # Determine what limited the result
            limited_by = "voltage"
            if thermal_violations:
                limited_by = "voltage+thermal"
            if non_monotonic:
                limited_by += "+approximate"

            return SkillReport(
                steps=steps,
                before=before,
                after=before,
                actions=[
                    {
                        "mode": "search",
                        "bus": args.bus,
                        "kind": args.kind,
                        "hosting_capacity_kw": round(best_valid, 1),
                        "limited_by": limited_by,
                        "limiting_scenario": limiting_scenario,
                        "limiting_bus": limiting_bus,
                        "iterations": iterations,
                        "time_budget_exhausted": False,
                        "thermal_violations": thermal_violations,
                        "thermal_not_checked_count": len(not_checked),
                        "non_monotonic": non_monotonic,
                        "non_monotonic_details": non_mono_details,
                    },
                    self._placement_record(der_name, args, best_valid),
                ],
                verified=True,
                applied=True,
                recommendation=(
                    f"Steady-state voltage screening only: bus {args.bus} can host "
                    f"{best_valid:.1f} kW {args.kind} without voltage violations "
                    f"under minimum ({MIN_LOAD_FRACTION:.0%}) and peak ({PEAK_LOAD_FRACTION:.0%}) load. "
                    f"Limited by {limiting_scenario} scenario at bus {limiting_bus}. "
                    f"Thermal: {'violations found' if thermal_violations else 'no violations'}"
                    f"{' (some elements not checked)' if not_checked and not thermal_violations else ''}. "
                    f"Non-monotonic: {'yes' if non_monotonic else 'no'}. "
                    "This is not IEEE 1547 compliance."
                ),
                next_skill=None,
            )

        except Exception as exc:
            return SkillReport(
                steps=[f"error: {exc}"],
                before={},
                after={},
                actions=[],
                verified=False,
                applied=False,
                recommendation=f"Search failed: {exc}",
                next_skill=None,
            )
        finally:
            if der_name:
                try:
                    session._edit_shunt("Generator", der_name, enabled=False)
                except Exception:
                    pass
            session.set_control_mode(original_mode)
            session.set_load_multiplier(1.0)
            session.revert(token)
            session.solve()

    def _check_thermal_loading(
        self,
        ctx: SkillContext,
        session: CircuitSession,
        der_name: str,
        bus: str,
        size_kw: float,
        scenarios: list[tuple[str, float]],
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """Check thermal loading for all amp-rated elements at a given DER size.
        
        Returns (thermal_violations, not_checked_elements) where:
        - thermal_violations: elements exceeding 100% loading
        - not_checked_elements: elements with no rating (loading_pct is None)
        """
        with session._lock:
            dss.Text.Command(f"Edit Generator.{der_name} kw={float(size_kw)}")

        all_thermal_violations = []
        all_not_checked = []

        for scenario_name, load_fraction in scenarios:
            if ctx.cancelled() or ctx.remaining_budget() <= 0:
                break

            session.set_load_multiplier(load_fraction)
            session.solve()

            # Disable DER to get baseline
            session.set_generator_state(der_name, enabled=False)
            session.set_load_multiplier(load_fraction)
            session.solve()

            # Enable DER
            session.set_generator_state(der_name, enabled=True)
            session.set_load_multiplier(load_fraction)
            session.solve()

            # Disable for next scenario
            session.set_generator_state(der_name, enabled=False)

            # Get element results with loading_pct
            elem_results = session.get_element_results()
            for row in elem_results.get("data", []):
                loading_pct = row.get("loading_pct")
                full_name = row.get("full_name", "")
                class_name = row.get("class_name", "")
                name = row.get("name", "")
                elem_info = {
                    "scenario": scenario_name,
                    "element": full_name,
                    "class": class_name,
                    "name": name,
                    "loading_pct": loading_pct,
                }
                if loading_pct is None:
                    all_not_checked.append(elem_info)
                elif loading_pct > 100.0:
                    all_thermal_violations.append(elem_info)

        return all_thermal_violations, all_not_checked

    def _non_monotonic_spot_check(
        self,
        ctx: SkillContext,
        session: CircuitSession,
        der_name: str,
        bus: str,
        best_valid: float,
        scenarios: list[tuple[str, float]],
    ) -> tuple[bool, list[dict[str, Any]]]:
        """Test 3 sizes above the answer to check for non-monotonicity.
        
        Returns (is_non_monotonic, details) where details contains the test results.
        """
        if best_valid <= 0:
            return False, []

        multipliers = [1.25, 1.5, 2.0]
        test_sizes = [min(best_valid * m, SEARCH_CEILING_KW) for m in multipliers]
        # Remove duplicates and sizes <= best_valid
        test_sizes = sorted(set(s for s in test_sizes if s > best_valid))

        non_monotonic_details = []
        is_non_monotonic = False

        for test_kw in test_sizes:
            if ctx.cancelled() or ctx.remaining_budget() <= 0:
                break

            # Check voltage violations
            violations, _ = self._check_size(ctx, session, der_name, bus, test_kw, scenarios)
            # Check thermal violations
            thermal_violations, not_checked = self._check_thermal_loading(
                ctx, session, der_name, bus, test_kw, scenarios
            )

            all_violations = violations + thermal_violations
            is_violation_free = len(all_violations) == 0

            non_monotonic_details.append({
                "test_size_kw": round(test_kw, 1),
                "multiplier": round(test_kw / best_valid, 2),
                "voltage_violations": len(violations),
                "thermal_violations": len(thermal_violations),
                "not_checked_elements": len(not_checked),
                "is_violation_free": is_violation_free,
            })

            if is_violation_free:
                is_non_monotonic = True

        return is_non_monotonic, non_monotonic_details

    def _check_size(
        self,
        ctx: SkillContext,
        session: CircuitSession,
        der_name: str,
        bus: str,
        size_kw: float,
        scenarios: list[tuple[str, float]],
    ) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
        """Check if a given DER size has voltage violations in either scenario.
        
        Returns (all_violations, limiting_info) where limiting_info is the first
        violation encountered (scenario, bus, violation_type, worst_pu) or None if no violations.
        """
        # Update DER size via text command (OpenDSS has no generator kvar edit, use kw)
        with session._lock:
            dss.Text.Command(f"Edit Generator.{der_name} kw={float(size_kw)}")

        all_violations = []
        first_limiting = None

        for scenario_name, load_fraction in scenarios:
            if ctx.cancelled() or ctx.remaining_budget() <= 0:
                break

            session.set_load_multiplier(load_fraction)
            session.solve()

            # Disable DER to get baseline
            session.set_generator_state(der_name, enabled=False)
            session.set_load_multiplier(load_fraction)
            session.solve()
            baseline_violations = session.get_violations().get("data", {}).get("violations", [])

            # Enable DER
            session.set_generator_state(der_name, enabled=True)
            session.set_load_multiplier(load_fraction)
            session.solve()
            after_violations = session.get_violations().get("data", {}).get("violations", [])

            # Disable for next scenario
            session.set_generator_state(der_name, enabled=False)

            # Find new violations caused by the DER
            new_violations = [
                v for v in after_violations
                if not any(
                    bv["bus"] == v["bus"] and bv["violation_type"] == v["violation_type"]
                    for bv in baseline_violations
                )
            ]

            if new_violations and first_limiting is None:
                # First violation found - this is the limiting one
                worst = max(new_violations, key=lambda v: abs(v["worst_pu"] - 1.0))
                first_limiting = {
                    "scenario": scenario_name,
                    "bus": worst["bus"],
                    "violation_type": worst["violation_type"],
                    "worst_pu": worst["worst_pu"],
                }

            all_violations.extend(new_violations)

        return all_violations, first_limiting

    def _build_cancelled_report(
        self,
        ctx: SkillContext,
        session: CircuitSession,
        token,
        args: DerHostingCapacityParams,
        scenarios: list[tuple[str, float]],
        best_valid: float,
        best_valid_limiting: dict[str, Any] | None,
        iterations: int,
        cancelled: bool,
    ) -> SkillReport:
        """Build a report when search is cancelled or time budget exhausted."""
        session.revert(token)
        session.set_load_multiplier(1.0)
        session.solve()

        before = session.get_compact_voltages().get("summary", {})
        status = "cancelled" if cancelled else "time_budget_exhausted"

        limiting_scenario = best_valid_limiting["scenario"] if best_valid_limiting else None
        limiting_bus = best_valid_limiting["bus"] if best_valid_limiting else None

        steps = [
            f"search: DER hosting capacity at bus {args.bus} ({args.kind})",
            f"binary search between 0 and {SEARCH_CEILING_KW:.0f} kW, tolerance {SEARCH_TOLERANCE_KW:.1f} kW",
            f"iterations completed: {iterations}",
            f"stopped early: {status}",
            f"best valid so far: {best_valid:.1f} kW",
        ]
        if limiting_scenario:
            steps.append(f"limiting scenario: {limiting_scenario}")
            steps.append(f"limiting bus: {limiting_bus}")

        return SkillReport(
            steps=steps,
            before=before,
            after=before,
            actions=[{
                "mode": "search",
                "bus": args.bus,
                "kind": args.kind,
                "hosting_capacity_kw": round(best_valid, 1) if best_valid > 0 else "unknown (stopped early)",
                "limited_by": "voltage",
                "limiting_scenario": limiting_scenario,
                "limiting_bus": limiting_bus,
                "iterations": iterations,
                "time_budget_exhausted": not cancelled,
            }],
            verified=False,
            applied=False,
            recommendation=(
                f"Search {status}: best valid DER size found was {best_valid:.1f} kW "
                f"(limited by {limiting_scenario} at bus {limiting_bus}). "
                "Result may not be converged to full tolerance."
            ),
            next_skill=None,
        )

    def _measure_voltages(self, session: CircuitSession) -> dict[str, dict[str, float]]:
        """Return per-bus {min_pu, max_pu, kv_base} from the last solved state."""
        data = session.get_data()
        return {
            bus.name: {
                "min_pu": bus.voltage_pu_min,
                "max_pu": bus.voltage_pu_max,
                "kv_base": bus.kv_base,
            }
            for bus in data.buses
        }

    def _compute_voltage_changes(
        self,
        before: dict[str, dict[str, float]],
        after: dict[str, dict[str, float]],
    ) -> list[dict[str, Any]]:
        """Compute voltage changes and return sorted by max absolute change."""
        changes = []
        for bus_name in set(before.keys()) | set(after.keys()):
            b = before.get(bus_name, {"min_pu": 0.0, "max_pu": 0.0, "kv_base": 0.0})
            a = after.get(bus_name, {"min_pu": 0.0, "max_pu": 0.0, "kv_base": 0.0})
            min_delta = a["min_pu"] - b["min_pu"]
            max_delta = a["max_pu"] - b["max_pu"]
            max_abs_delta = max(abs(min_delta), abs(max_delta))
            changes.append({
                "bus": bus_name,
                "before_min_pu": round(b["min_pu"], 4),
                "before_max_pu": round(b["max_pu"], 4),
                "after_min_pu": round(a["min_pu"], 4),
                "after_max_pu": round(a["max_pu"], 4),
                "min_pu_change": round(min_delta, 4),
                "max_pu_change": round(max_delta, 4),
                "max_abs_change_pu": round(max_abs_delta, 4),
            })
        changes.sort(key=lambda x: x["max_abs_change_pu"], reverse=True)
        return changes

    def _summarize_snapshot(
        self,
        snapshot: dict[str, dict[str, float]],
        violations: list[dict[str, Any]],
    ) -> dict[str, Any]:
        """Create a compact summary from a voltage snapshot."""
        if not snapshot:
            return {
                "min_pu": 0.0, "min_bus": "", "max_pu": 0.0, "max_bus": "",
                "violation_count": 0, "violations": [],
            }
        low_name = min(snapshot, key=lambda n: snapshot[n]["min_pu"])
        high_name = max(snapshot, key=lambda n: snapshot[n]["max_pu"])
        return {
            "min_pu": round(snapshot[low_name]["min_pu"], 4),
            "min_bus": low_name,
            "max_pu": round(snapshot[high_name]["max_pu"], 4),
            "max_bus": high_name,
            "violation_count": len(violations),
            "violations": [
                {"bus": v["bus"], "worst_pu": round(v["worst_pu"], 4), "violation_type": v["violation_type"]}
                for v in violations
            ],
        }

    def _detect_reverse_flow(self, session: CircuitSession) -> float | None:
        """Detect reverse power flow at the source (VSource). Returns kW if detected."""
        try:
            results = session.get_element_results(class_name="vsource")
            for row in results.get("data", []):
                net_kw = row.get("net_kw")
                if net_kw is not None and net_kw > 0:
                    return round(net_kw, 1)
        except Exception:
            pass
        return None

    def _placement_record(
        self,
        der_name: str,
        args: "DerHostingCapacityParams",
        size_kw: float | None = None,
    ) -> dict[str, Any]:
        """The one record the drawing needs to mirror the engine's DER.

        The app's change adapter writes an applied skill result into the
        drawing as ordinary drawing data, so it can survive Compile.  To do
        that it needs the generator's OpenDSS name, its bus, its kW, and its
        pf — exactly what the engine now holds.  Returning it here (rather
        than letting the adapter guess from the search summary) is what keeps
        the next Compile from replacing the DER with a zero-size capacitor:
        the adapter previously saw only a `bus` and `kvar=0` in the actions
        list and classified the placement as a capacitor.

        `size_kw` defaults to the skill's own parameter (impact mode) and is
        overridden with the search answer in search mode.

        The symbol kind is always ``generator``: this skill creates a
        ``Generator`` element regardless of the requested DER kind (the
        ``kind`` param only chooses the ``ai_der_gen_`` / ``ai_der_pv_``
        name prefix), so a ``pvsystem`` symbol would compile to a different
        engine element and break the name-for-name mirror.  The requested
        DER kind is carried in ``der_kind`` for the label.
        """
        kw = float(size_kw) if size_kw is not None else float(args.size_kw or 0.0)
        return {
            "type": "placement",
            "element": der_name,
            "bus": args.bus,
            "kind": "generator",
            "kw": round(kw, 1),
            "pf": 1.0,
            "model": 1,
            "der_kind": args.kind,
        }