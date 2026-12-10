"""Circuit skills: multi-step engineering actions over a CircuitSession."""
from core.skills.base import Skill, SkillReport, skill_report_to_model_facing
from core.skills.context import SkillContext
from core.skills.registry import SkillRegistry
from core.skills.runner import run_skill

__all__ = [
    "Skill",
    "SkillReport",
    "SkillContext",
    "SkillRegistry",
    "run_skill",
    "get_registry",
    "reset_registry",
    "skill_report_to_model_facing",
]

#: App-level skill registry, populated at startup. Lazily created so a bare
#: ``from core.skills import get_registry`` never needs to happen before any
#: skill module is imported. Tests call ``reset_registry`` to isolate state.
_registry: SkillRegistry | None = None


def get_registry() -> SkillRegistry:
    """Return the process-wide skill registry (creating it on first call)."""
    global _registry
    if _registry is None:
        _registry = SkillRegistry()
        from core.skills.overvoltage_mitigation import OvervoltageMitigationSkill
        _registry.register(OvervoltageMitigationSkill)
        from core.skills.voltage_violation_analysis import (
            VoltageViolationAnalysisSkill,
        )

        _registry.register(VoltageViolationAnalysisSkill)
        from core.skills.capacitor_placement_optimization import (
            CapacitorPlacementOptimizationSkill,
        )

        _registry.register(CapacitorPlacementOptimizationSkill)
        from core.skills.daily_voltage_study import DailyVoltageStudySkill
        _registry.register(DailyVoltageStudySkill)
        from core.skills.der_hosting_capacity import DerHostingCapacitySkill
        _registry.register(DerHostingCapacitySkill)
    return _registry


def reset_registry() -> SkillRegistry:
    """Replace the app registry with a fresh empty one (for tests)."""
    global _registry
    _registry = SkillRegistry()
    return _registry
