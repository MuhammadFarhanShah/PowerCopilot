"""Uniform response envelope for MCP tools."""
from __future__ import annotations

from typing import Any


def make_envelope(
    ok: bool,
    data: Any = None,
    units: dict[str, str] | None = None,
    error: str | None = None,
    hint: str | None = None,
) -> dict[str, Any]:
    """Build a standard response envelope {ok, data, units, error, hint}."""
    return {
        "ok": ok,
        "data": data,
        "units": units if units is not None else {},
        "error": error,
        "hint": hint,
    }
