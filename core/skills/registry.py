"""Skill registry: register, look up, and emit the one-line catalog."""
from __future__ import annotations

from core.skills.base import Skill


class SkillRegistry:
    def __init__(self) -> None:
        self._skills: dict[str, type[Skill]] = {}

    def register(self, skill_cls: type[Skill]) -> None:
        if not skill_cls.id:
            raise ValueError(f"Skill {skill_cls.__name__} has empty id")
        self._skills[skill_cls.id] = skill_cls

    def get(self, skill_id: str) -> type[Skill]:
        try:
            return self._skills[skill_id]
        except KeyError:
            raise KeyError(
                f"Unknown skill '{skill_id}'. Available: {sorted(self._skills)}"
            )

    def catalog_text(self) -> list[str]:
        return [
            f"{skill_cls.id}: {skill_cls.title} \u2014 {skill_cls.when_to_use}"
            for skill_cls in self._skills.values()
        ]

    def skill_ids(self) -> list[str]:
        """Return sorted skill IDs registered with this registry."""
        return sorted(self._skills.keys())
