"""Capacitor placement optimization skill: PSO-based search for best capacitor
locations and sizes to fix undervoltage and/or minimize losses.

Deterministic: fixed RNG seed, stable sort order, exhaustive enumeration when
the search space is small.
"""
from __future__ import annotations

import random
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, Field

from core.models import V_VIOLATION_HIGH, V_VIOLATION_LOW
from core.session import CircuitSession, get_voltage_violations
from core.skills.base import Skill, SkillReport
from core.skills.context import SkillContext


#: Standard capacitor bank sizes (kvar) tried by the search.
STANDARD_BANK_SIZES = (150, 300, 450, 600, 900, 1200, 1800)

#: RNG seed for deterministic PSO.
PSO_SEED = 42

#: Maximum candidate buses to consider (sorted by priority).
MAX_CANDIDATE_BUSES = 20

#: Maximum search space size for exhaustive enumeration.
EXHAUSTIVE_LIMIT = 500

#: PSO parameters.
PSO_PARTICLES = 12
PSO_ITERATIONS = 20
PSO_W = 0.7
PSO_C1 = 1.5
PSO_C2 = 1.5


class CapacitorPlacementParams(BaseModel):
    objective: str = Field(
        default="both",
        description="Objective: 'violations' (fix undervoltage), 'losses', or 'both'.",
    )
    max_total_kvar: float = Field(
        default=3000.0,
        ge=0.0,
        description="Maximum total capacitor kvar to place.",
    )
    max_banks: int = Field(
        default=3,
        ge=1,
        le=5,
        description="Maximum number of capacitor banks to place.",
    )
    candidate_buses: list[str] | None = Field(
        default=None,
        description="Optional explicit list of bus names to consider as candidates.",
    )
    apply: bool = Field(
        default=True,
        description="If False, dry run: evaluate and report best placement without keeping it.",
    )


@dataclass
class _Candidate:
    bus: str
    kvar: float
    idx: int

    def key(self) -> tuple[str, float]:
        return (self.bus, self.kvar)


@dataclass
class _Particle:
    position: list[float]
    velocity: list[float]
    best_position: list[float]
    best_fitness: float


def _select_candidate_buses(
    session: CircuitSession, explicit: list[str] | None
) -> list[str]:
    """Return candidate bus names for capacitor placement.

    Priority: buses with undervoltage violations first, then high downstream
    load buses. Excludes buses at or over the high voltage limit.
    """
    if explicit:
        data = session.get_data()
        valid = {b.name for b in data.buses}
        return [b for b in explicit if b in valid]

    data = session.get_data()
    violations = get_voltage_violations(data.buses)

    # Buses with undervoltage violations
    undervoltage_buses = [v["bus"] for v in violations if v["violation_type"] == "undervoltage"]

    # Downstream load for each bus (via trace_network logic)
    load_buses: list[tuple[str, float]] = []
    for bus_info in data.buses:
        if bus_info.voltage_pu_max >= V_VIOLATION_HIGH:
            continue  # exclude overvoltage buses
        if bus_info.name in undervoltage_buses:
            continue  # already prioritized
        try:
            result = session.trace_network(bus_info.name, "downstream")
            if result.get("ok") and result.get("data"):
                total_kw = result["data"].get("downstream_kw", 0.0)
                if total_kw > 0:
                    load_buses.append((bus_info.name, total_kw))
        except Exception:
            pass

    load_buses.sort(key=lambda x: x[1], reverse=True)
    load_bus_names = [b for b, _ in load_buses]

    # Combine: undervoltage first, then high load
    candidates = undervoltage_buses + load_bus_names
    return candidates[:MAX_CANDIDATE_BUSES]


def _build_search_space(
    candidate_buses: list[str], max_banks: int
) -> list[list[_Candidate]]:
    """Build the discrete search space: all combinations of up to max_banks
    (bus, kvar) pairs without repeating the same bus.
    """
    space: list[list[_Candidate]] = []

    def recurse(start: int, current: list[_Candidate]):
        if len(current) == max_banks:
            space.append(current[:])
            return
        for i in range(start, len(candidate_buses)):
            bus = candidate_buses[i]
            for kvar in STANDARD_BANK_SIZES:
                current.append(_Candidate(bus=bus, kvar=kvar, idx=len(space)))
                recurse(i + 1, current)
                current.pop()
        # Also allow stopping early (fewer than max_banks banks)
        if current:
            space.append(current[:])

    recurse(0, [])
    return space


def _evaluate_candidate(
    session: CircuitSession,
    ctx: SkillContext,
    placements: list[tuple[str, float]],
) -> tuple[float, dict[str, Any]]:
    """Evaluate a set of capacitor placements: return fitness and details.

    Uses checkpoint -> apply_and_solve -> revert to leave circuit unchanged.
    Fitness = violation penalty + overvoltage penalty + losses.
    Lower is better.
    """
    if ctx.cancelled():
        return float("inf"), {"cancelled": True}
    if ctx.remaining_budget() <= 0:
        return float("inf"), {"time_budget_exhausted": True}

    token = session.checkpoint()
    try:
        def _apply() -> None:
            for bus, kvar in placements:
                session.create_capacitor(bus, kvar)
        delta = session.apply_and_solve(_apply)

        data = session.get_data()
        violations = get_voltage_violations(data.buses)
        violation_count = len(violations)
        losses_kw = float(data.solution.get("losses_kw", 0.0) or 0.0)

        violation_penalty = violation_count * 1000.0

        overvoltage_penalty = 0.0
        for v in violations:
            if v["violation_type"] == "overvoltage":
                dev = v["worst_pu"] - V_VIOLATION_HIGH
                overvoltage_penalty += dev * dev * 10000.0

        loss_component = losses_kw * 0.1
        fitness = violation_penalty + overvoltage_penalty + loss_component

        details = {
            "violation_count": violation_count,
            "overvoltage_penalty": overvoltage_penalty,
            "losses_kw": losses_kw,
            "loss_component": loss_component,
        }
        return fitness, details
    finally:
        session.revert(token)


def _decode_position(position: list[float], search_space: list[list[_Candidate]]) -> list[tuple[str, float]]:
    """Decode a continuous PSO position to discrete placements."""
    if not search_space:
        return []
    idx = int(round(position[0])) % len(search_space)
    return [(c.bus, c.kvar) for c in search_space[idx]]


class CapacitorPlacementOptimizationSkill(Skill):
    id = "capacitor_placement_optimization"
    title = "Capacitor Placement Optimization"
    when_to_use = "Find optimal capacitor locations and sizes to fix undervoltage or minimize losses"
    params_model = CapacitorPlacementParams
    mutates = True

    def run(self, ctx: SkillContext, params: dict[str, Any]) -> SkillReport:
        session: CircuitSession = ctx.session
        p = CapacitorPlacementParams(**params)

        # Select candidate buses
        candidate_buses = _select_candidate_buses(session, p.candidate_buses)
        if not candidate_buses:
            return SkillReport(
                steps=["No candidate buses available for capacitor placement."],
                before={},
                after={},
                verified=False,
                applied=False,
                recommendation="No suitable buses found. Check voltage profile and load distribution.",
            )

        # Build search space
        search_space = _build_search_space(candidate_buses, p.max_banks)

        # Filter by max_total_kvar
        if p.max_total_kvar > 0:
            search_space = [
                combo for combo in search_space
                if sum(c.kvar for c in combo) <= p.max_total_kvar
            ]

        if not search_space:
            return SkillReport(
                steps=["Search space empty after max_total_kvar filter."],
                before={},
                after={},
                verified=False,
                applied=False,
                recommendation=f"No valid combinations under {p.max_total_kvar} kvar limit.",
            )

        # Baseline metrics
        data = session.get_data()
        violations = get_voltage_violations(data.buses)
        baseline_losses = data.solution.get("losses_kw", 0.0)
        baseline_violations = len(violations)
        baseline_violation_keys = {(v["bus"], v["violation_type"]) for v in violations}

        before = {
            "violation_count": baseline_violations,
            "losses_kw": round(baseline_losses, 2),
            "min_pu": round(min(b.voltage_pu_min for b in data.buses), 4),
            "max_pu": round(max(b.voltage_pu_max for b in data.buses), 4),
        }

        # Choose method: exhaustive or PSO
        method = "exhaustive" if len(search_space) <= EXHAUSTIVE_LIMIT else "pso"
        evaluations = 0
        best_fitness = float("inf")
        best_placements: list[tuple[str, float]] = []
        best_details: dict[str, Any] = {}
        history: list[dict[str, Any]] = []

        if method == "exhaustive":
            ctx.progress(f"Evaluating {len(search_space)} combinations exhaustively", 0.0)
            for i, combo in enumerate(search_space):
                if ctx.cancelled():
                    break
                if ctx.remaining_budget() <= 0:
                    break
                placements = [(c.bus, c.kvar) for c in combo]
                fitness, details = _evaluate_candidate(session, ctx, placements)
                evaluations += 1
                if fitness < best_fitness:
                    best_fitness = fitness
                    best_placements = placements
                    best_details = details
                history.append({"iteration": evaluations, "best_fitness": round(best_fitness, 2)})
                if evaluations % 50 == 0:
                    ctx.progress(f"Exhaustive: {evaluations}/{len(search_space)} evaluated", evaluations / len(search_space))
        else:
            # PSO
            random.seed(PSO_SEED)
            n_particles = min(PSO_PARTICLES, len(search_space))
            particles: list[_Particle] = []

            # Initialize particles
            for _ in range(n_particles):
                pos = [random.uniform(0, len(search_space) - 1)]
                vel = [random.uniform(-1, 1)]
                fitness, _ = _evaluate_candidate(session, ctx, _decode_position(pos, search_space))
                evaluations += 1
                particles.append(_Particle(
                    position=pos,
                    velocity=vel,
                    best_position=pos[:],
                    best_fitness=fitness,
                ))
                if fitness < best_fitness:
                    best_fitness = fitness
                    best_placements = _decode_position(pos, search_space)

            ctx.progress(f"PSO: {n_particles} particles, {PSO_ITERATIONS} iterations", 0.0)

            for iteration in range(PSO_ITERATIONS):
                if ctx.cancelled() or ctx.remaining_budget() <= 0:
                    break
                for particle in particles:
                    # Update velocity and position
                    r1 = random.random()
                    r2 = random.random()
                    new_vel = [
                        PSO_W * particle.velocity[0]
                        + PSO_C1 * r1 * (particle.best_position[0] - particle.position[0])
                        + PSO_C2 * r2 * (particles[0].best_position[0] - particle.position[0])
                    ]
                    new_pos = [particle.position[0] + new_vel[0]]

                    particle.velocity = new_vel
                    particle.position = new_pos

                    # Evaluate
                    placements = _decode_position(new_pos, search_space)
                    fitness, details = _evaluate_candidate(session, ctx, placements)
                    evaluations += 1

                    if fitness < particle.best_fitness:
                        particle.best_fitness = fitness
                        particle.best_position = new_pos[:]

                    if fitness < best_fitness:
                        best_fitness = fitness
                        best_placements = placements
                        best_details = details

                history.append({"iteration": evaluations, "best_fitness": round(best_fitness, 2)})
                ctx.progress(f"PSO iteration {iteration + 1}/{PSO_ITERATIONS}", (iteration + 1) / PSO_ITERATIONS)

        if not best_placements:
            return SkillReport(
                steps=[f"No valid placement found after {evaluations} evaluations."],
                before=before,
                after={},
                verified=False,
                applied=False,
                recommendation="Search completed but no improving placement found.",
            )

        # Verify the best placement by re-applying and checking.
        # Plan: checkpoint -> apply_and_solve -> revert (keep when applied).
        token = session.checkpoint()
        verified = False
        applied = False
        placed_elements: list[str] = []
        try:
            def _apply_best() -> None:
                for bus, kvar in best_placements:
                    elem_name = session.create_capacitor(bus, kvar)
                    placed_elements.append(elem_name)
            delta = session.apply_and_solve(_apply_best)

            after_violations = delta.after["violation_count"]
            after_losses = float(delta.after["losses_kw"] or 0.0)
            new_violation_count = len(delta.new_violations)
            after_min_pu = delta.after["min_v"]
            after_max_pu = delta.after["max_v"]

            # Plan: "confirm no new violations"
            verified = new_violation_count == 0
            applied = p.apply and verified

            after = {
                "violation_count": after_violations,
                "losses_kw": round(after_losses, 2),
                "min_pu": round(after_min_pu, 4),
                "max_pu": round(after_max_pu, 4),
            }

            steps = [
                f"Method: {method}",
                f"Evaluations: {evaluations}",
                f"Candidate buses: {len(candidate_buses)}",
                f"Best placement: {len(best_placements)} bank(s)",
            ]
            for bus, kvar in best_placements:
                steps.append(f"  {bus}: {kvar:.0f} kvar")
            steps.append(f"Before: {baseline_violations} violations, {baseline_losses:.1f} kW losses")
            steps.append(f"After:  {after_violations} violations, {after_losses:.1f} kW losses")
            if not verified:
                steps.append(f"New violations from placement: {new_violation_count}")

            if not verified:
                recommendation = (
                    f"Best candidate would introduce {new_violation_count} new "
                    "violation(s); not applied."
                )
            elif not applied:
                recommendation = f"Recommended: place {len(best_placements)} bank(s). Dry run (apply=false)."
            else:
                recommendation = f"Applied {len(best_placements)} capacitor bank(s). Circuit is now AI-modified."

            if applied and len(placed_elements) == len(best_placements):
                actions = [
                    {
                        "type": "placement",
                        "kind": "capacitor",
                        "element": elem,
                        "bus": bus,
                        "kvar": kvar,
                    }
                    for (bus, kvar), elem in zip(best_placements, placed_elements)
                ]
            else:
                actions = [{"bus": bus, "kvar": kvar} for bus, kvar in best_placements]

            return SkillReport(
                steps=steps,
                before=before,
                after=after,
                actions=actions,
                verified=verified,
                applied=applied,
                recommendation=recommendation,
                next_skill="voltage_violation_analysis" if not verified else None,
            )
        finally:
            if not (p.apply and verified):
                session.revert(token)


def skill_report_to_model_facing(report: SkillReport) -> dict[str, Any]:
    """Override to add skill-specific trimming."""
    from core.skills.base import skill_report_to_model_facing as base_trim
    return base_trim(report)