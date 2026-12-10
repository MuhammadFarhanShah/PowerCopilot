"""SkillContext: the runtime services a skill is allowed to use."""
from __future__ import annotations

import time
from typing import Any, Callable


class SkillContext:
    def __init__(
        self,
        session: Any,
        checkpoint: Callable[[], Any],
        revert: Callable[[Any], None],
        commit: Callable[[Any], None],
        progress: Callable[[str, float], None] | None = None,
        cancelled: Callable[[], bool] | None = None,
        time_budget_s: float = 300.0,
    ):
        self.session = session
        self._checkpoint = checkpoint
        self._revert = revert
        self._commit = commit
        self.progress = progress or (lambda msg, frac: None)
        self.cancelled = cancelled or (lambda: False)
        self.time_budget_s = time_budget_s
        self._start: float | None = None

    def start_timer(self) -> None:
        self._start = time.monotonic()

    def remaining_budget(self) -> float:
        if self._start is None:
            return self.time_budget_s
        elapsed = time.monotonic() - self._start
        return max(0.0, self.time_budget_s - elapsed)

    def checkpoint(self) -> Any:
        return self._checkpoint()

    def revert(self, token: Any) -> None:
        self._revert(token)

    def commit(self, token: Any) -> None:
        self._commit(token)
