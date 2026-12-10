"""One-line element summaries and editor class names - Piece 7.

Qt-free and OpenDSS-free. Two exports, both consumed by the element dialog
engine (`app/dialogs/element_dialog.py`):

- `summary_text(kind, params)` - the banner line under the tabs, e.g.
  ``5 MVA | 115/4.16 kV | delta-wye | %Z 5.1``. Every VALUE is read through
  `effective_value`, so the banner shows what will compile: the stored value
  when the element carries one, the OpenDSS default otherwise. The only
  reads that are not `effective_value` are structural - the transformer's
  winding count (a list length) and the fallback for a kind with no schema,
  where `effective_value` has nothing to answer from. `%Z` itself is stored
  nowhere; it is derived from the `%R`/`%X` the compiler emits, through the
  same `impedance_from_rx` the dialog uses.
- `class_name(kind, params)` - the ONE class-name table behind every window
  title ("2-Winding Transformer Editor - T1").
"""
from __future__ import annotations

from typing import Any

from core.designer.derived_math import impedance_from_rx
from core.designer.field_defs import effective_value

#: Window-title class names, one table in one place. The transformer is
#: special-cased in `class_name` because its name depends on the winding count.
CLASS_NAMES: dict[str, str] = {
    "transformer": "Transformer",
    "line": "Line",
    "load": "Load",
    "vsource": "Vsource",
    "capacitor": "Capacitor",
    "generator": "Generator",
}


def _num(value: Any) -> str:
    """Compact number text: 1155 -> '1155', 0.87 -> '0.87', 8.0156 -> '8.0156'."""
    try:
        return f"{float(value):.6g}"
    except (TypeError, ValueError):
        return str(value)


def _ratio(value: Any) -> str:
    """Like `_num`, but an integral ratio keeps its decimal: 1.0 -> '1.0'."""
    text = _num(value)
    if "." not in text and "e" not in text.lower():
        text += ".0"
    return text


def _value(kind: str, params: dict[str, Any] | None, field_id: str, fallback=None):
    """`effective_value`, tolerating a kind with no schema (returns None)."""
    value = effective_value(kind, params, field_id)
    return fallback if value is None else value


def _winding_count(params: dict[str, Any] | None) -> int:
    """2 or 3 - how many windings the transformer structurally carries."""
    windings = params.get("windings") if params else None
    if isinstance(windings, list) and len(windings) in (2, 3):
        return len(windings)
    return 2


def _transformer_summary(params: dict[str, Any]) -> str:
    count = _winding_count(params)
    kva = float(_value("transformer", params, "wdg0_kva", 0.0) or 0.0)
    rating = (f"{_num(kva / 1000.0)} MVA" if kva >= 1000.0
              else f"{_num(kva)} kVA")
    kvs = "/".join(_num(_value("transformer", params, f"wdg{i}_kv", ""))
                   for i in range(count))
    conns = "-".join(str(_value("transformer", params, f"wdg{i}_conn", ""))
                     for i in range(count))
    pct_r = float(_value("transformer", params, "pctloadloss", 0.0) or 0.0)
    pct_x = float(_value("transformer", params, "xhl", 0.0) or 0.0)
    try:
        pct_z = impedance_from_rx(pct_r, pct_x)[0]
    except (TypeError, ValueError):
        pct_z = 0.0
    return f"{rating} | {kvs} kV | {conns} | %Z {_num(pct_z)}"


def _load_summary(params: dict[str, Any]) -> str:
    return (f"{_num(_value('load', params, 'kw'))} kW | "
            f"{_ratio(_value('load', params, 'pf'))} pf | "
            f"{_num(_value('load', params, 'kv'))} kV | "
            f"{_value('load', params, 'conn')}")


def _capacitor_summary(params: dict[str, Any]) -> str:
    steps = int(_value("capacitor", params, "numsteps", 1) or 1)
    return (f"{_num(_value('capacitor', params, 'kvar'))} kvar | "
            f"{_num(_value('capacitor', params, 'kv'))} kV | "
            f"{_value('capacitor', params, 'conn')} | "
            f"{steps} step" + ("s" if steps != 1 else ""))


def _generator_summary(params: dict[str, Any]) -> str:
    return (f"{_num(_value('generator', params, 'kw'))} kW | "
            f"{_ratio(_value('generator', params, 'pf'))} pf | "
            f"{_num(_value('generator', params, 'kv'))} kV")


def _vsource_summary(params: dict[str, Any]) -> str:
    return (f"{_num(_value('vsource', params, 'basekv'))} kV | "
            f"{_ratio(_value('vsource', params, 'pu'))} pu | "
            f"{int(_value('vsource', params, 'phases', 3) or 3)} phase")


def _line_summary(params: dict[str, Any]) -> str:
    head = (f"{_num(_value('line', params, 'length'))} "
            f"{_value('line', params, 'units')}")
    linecode = str(_value("line", params, "linecode", "") or "").strip()
    if linecode:
        return f"{head} | linecode {linecode}"
    return (f"{head} | r1 {_num(_value('line', params, 'r1'))}"
            f" | x1 {_num(_value('line', params, 'x1'))}")


def _generic_summary(kind: str, params: dict[str, Any]) -> str:
    """Any class without its own summary: "<ID> | <phases> phase"."""
    name = _value(kind, params, "name", (params or {}).get("name") or "")
    phases = _value(kind, params, "phases",
                    (params or {}).get("phases") or 3)
    return f"{name} | {int(phases)} phase"


_SUMMARY = {
    "transformer": _transformer_summary,
    "load": _load_summary,
    "capacitor": _capacitor_summary,
    "generator": _generator_summary,
    "vsource": _vsource_summary,
    "line": _line_summary,
}


def summary_text(kind: str, params: dict[str, Any] | None) -> str:
    """One human-readable line for the dialog banner of `kind`.

    Built from `effective_value`, so it says what the compiler will see,
    not what happens to be typed in a box.
    """
    kind = (kind or "").lower()
    params = params or {}
    builder = _SUMMARY.get(kind)
    if builder is not None:
        return builder(params)
    return _generic_summary(kind, params)


def class_name(kind: str, params: dict[str, Any] | None) -> str:
    """The window-title class name: 'Load', '2-Winding Transformer', ..."""
    kind = (kind or "").lower()
    if kind == "transformer":
        return f"{_winding_count(params)}-Winding Transformer"
    if kind in CLASS_NAMES:
        return CLASS_NAMES[kind]
    return kind.capitalize() or "Element"
