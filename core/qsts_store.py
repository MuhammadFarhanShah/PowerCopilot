from __future__ import annotations

from typing import Any


class QstsResultStore:
    """In-memory store for QSTS (time-series) results (full data never leaves core)."""

    def __init__(self) -> None:
        self._result = None
        self._last_params = None

    def store(self, result: dict[str, Any] | None, params: dict[str, Any] | None = None) -> None:
        self._result = result
        self._last_params = params or {}

    def clear(self) -> None:
        self._result = None
        self._last_params = None

    @property
    def has_result(self) -> bool:
        return self._result is not None

    @property
    def result(self) -> dict[str, Any] | None:
        return self._result

    @property
    def last_params(self) -> dict[str, Any]:
        return self._last_params or {}