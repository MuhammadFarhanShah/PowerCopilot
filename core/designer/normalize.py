"""Parameter normalization for power system elements.

Qt-free and OpenDSS-free choke point ensuring schema consistency, legacy
migration (e.g. flat transformer parameters to structured windings), default
filling on placement, and sanitization of unmodelled extra DSS properties.
"""

from __future__ import annotations

import copy
import re
from typing import Any

from core.designer.field_defs import (
    FIELD_DEFS,
    FieldDef,
    get_path,
    set_path,
    vsource_spec,
)

EXTRA_NAME_REGEX = re.compile(r"^[A-Za-z0-9_%.\-]+$")

# Single authoritative list of known parameter keys used today by
# importer.py, compiler.py, and app/properties.py across the 6 supported classes.
KNOWN_PARAM_KEYS: dict[str, tuple[str, ...]] = {
    "transformer": (
        # app/properties.py:129-141; core/designer/compiler.py:450-485; importer.py:630-660
        "name", "phases", "windings", "xhl", "pctloadloss", "xht", "xlt",
        "normamps", "maxtapchange", "enabled", "pctnoloadloss", "pctimag",
        "normhkva", "emerghkva", "sub", "tap", "mintap", "maxtap", "numtaps",
        "kv", "kva", "conn", "busNodes", "phasing", "extra"
    ),
    "line": (
        # app/properties.py; core/designer/compiler.py:540-579; importer.py:740-775
        "name", "phases", "length", "units", "linecode", "r1", "x1", "r0", "x0",
        "c1", "c0", "normamps", "emergamps", "rmatrix", "xmatrix", "cmatrix",
        "nodes1", "nodes2", "phasing", "extra"
    ),
    "load": (
        # app/properties.py:114-128; core/designer/compiler.py:676-695; importer.py:782-805
        "name", "phases", "kv", "kw", "kvar", "pf", "conn", "model", "vminpu",
        "vmaxpu", "status", "cvrwatts", "cvrvars", "kwh", "daily", "loadshape",
        "busNodes", "phasing", "extra"
    ),
    "vsource": (
        # app/properties.py:95-110; core/designer/compiler.py:255-285; importer.py:589-609
        "name", "phases", "basekv", "pu", "angle", "frequency", "mvasc3", "mvasc1",
        "r1", "x1", "r0", "x0", "x1r1", "x0r0", "isc3", "isc1", "basemva",
        "busNodes", "phasing", "extra"
    ),
    "capacitor": (
        # app/properties.py:143-150; core/designer/compiler.py:696-716; importer.py:808-825
        "name", "phases", "kv", "kvar", "conn", "numsteps", "normamps",
        "emergamps", "cuf", "states", "enabled", "busNodes", "phasing", "extra"
    ),
    "generator": (
        # app/properties.py:220-229; core/designer/compiler.py:732-750; importer.py:848-864
        "name", "phases", "kv", "kw", "kvar", "pf", "conn", "model", "vpu",
        "vminpu", "vmaxpu", "dispmode", "daily", "busNodes", "phasing", "extra"
    ),
}


def _has_balanced_brackets_and_quotes(val: str) -> bool:
    """Verify that parentheses, square brackets, curly braces, and quotes are balanced."""
    stack: list[str] = []
    matching = {")": "(", "]": "[", "}": "{"}
    in_single_quote = False
    in_double_quote = False
    escape = False

    for ch in val:
        if escape:
            escape = False
            continue
        if ch == "\\":
            escape = True
            continue
        if ch == "'" and not in_double_quote:
            in_single_quote = not in_single_quote
            continue
        if ch == '"' and not in_single_quote:
            in_double_quote = not in_double_quote
            continue
        if in_single_quote or in_double_quote:
            continue
        if ch in "([{":
            stack.append(ch)
        elif ch in ")]}":
            if not stack or stack[-1] != matching[ch]:
                return False
            stack.pop()

    return len(stack) == 0 and not in_single_quote and not in_double_quote


from core.designer.dss_property_names import (
    CONNECTIVITY_PROPS,
    NEVER_EXTRA,
    resolve_name,
)


def sanitize_extra(
    extra: dict[str, Any] | None,
    kind: str = "",
) -> tuple[dict[str, str], dict[str, str]]:
    r"""Sanitize extra unmodelled OpenDSS properties.

    Rules:
    - name regex ^[A-Za-z0-9_%.\-]+$ (% must be allowed, e.g. %loadloss)
    - value must be str
    - no newline or control characters
    - no '!' or '//' comment markers
    - balanced brackets and quotes
    - reject CONNECTIVITY_PROPS and NEVER_EXTRA names (with reason)
    - drop extra as 'modelled' ONLY if its canonical name is:
      (1) the dss name of a key in KNOWN_PARAM_KEYS[kind], or
      (2) the dss_name of a FieldDef with live=True.
      A FieldDef with live=False must NOT block an extra.

    Returns (clean_dict, rejected_dict).
    """
    if not extra:
        return {}, {}

    kind_lower = kind.lower()

    # Collect non-live FieldDef DSS names so they do NOT block extras
    non_live_dss_names = {
        f.dss_name.lower()
        for f in FIELD_DEFS.get(kind_lower, ())
        if (not f.live) and f.dss_name
    }

    # Modelled DSS names: live FieldDefs only
    modelled_dss_names: set[str] = set()
    for f in FIELD_DEFS.get(kind_lower, ()):
        if f.live and f.dss_name:
            modelled_dss_names.add(f.dss_name.lower())

    for key in KNOWN_PARAM_KEYS.get(kind_lower, ()):
        if key == "extra":
            continue
        for f in FIELD_DEFS.get(kind_lower, ()):
            if f.id.lower() == key.lower():
                if f.live and f.dss_name:
                    modelled_dss_names.add(f.dss_name.lower())
                break

    clean: dict[str, str] = {}
    rejected: dict[str, str] = {}

    for k, v in extra.items():
        k_str = str(k).strip()

        # 1. Name regex
        if not EXTRA_NAME_REGEX.match(k_str):
            rejected[k_str] = f"invalid property name '{k_str}'"
            continue

        canonical = resolve_name(kind_lower, k_str)
        lookup_name = canonical.lower() if canonical else k_str.lower()

        # 2. Reject connectivity properties
        if lookup_name in CONNECTIVITY_PROPS or k_str.lower() in CONNECTIVITY_PROPS:
            rejected[k_str] = f"connectivity property '{k_str}'"
            continue

        # 3. Reject NEVER_EXTRA
        if lookup_name in NEVER_EXTRA or k_str.lower() in NEVER_EXTRA:
            rejected[k_str] = f"directive '{k_str}' cannot be extra"
            continue

        # 4. Modelled keys win (only if live)
        if lookup_name in modelled_dss_names:
            rejected[k_str] = f"modelled property '{k_str}'"
            continue

        # 5. Value must be str
        if not isinstance(v, str):
            rejected[k_str] = f"value must be string, got {type(v).__name__}"
            continue

        # 6. No newline or control chars
        if any(c in "\r\n" or (ord(c) < 32 and c != "\t") for c in v):
            rejected[k_str] = "value contains newline or control character"
            continue

        # 7. No comment markers
        if "!" in v or "//" in v:
            rejected[k_str] = "value contains comment marker"
            continue

        # 8. Balanced brackets/quotes
        if not _has_balanced_brackets_and_quotes(v):
            rejected[k_str] = "unbalanced brackets or quotes in value"
            continue

        # Keep canonical casing if resolved, otherwise keep original
        final_key = canonical if canonical else k_str
        clean[final_key] = v

    return clean, rejected


def normalize_element_params(
    kind: str,
    params: dict[str, Any] | None,
    *,
    origin: str = "place",
) -> dict[str, Any]:
    """Normalize element parameters according to origin ('place', 'import', 'ai').

    Idempotent: f(f(x)) == f(x). Always returns a new dict without mutating input.
    """
    if origin not in {"import", "place", "ai"}:
        raise ValueError(f"Unknown origin '{origin}', expected 'import', 'place', or 'ai'")

    res: dict[str, Any] = copy.deepcopy(params) if params is not None else {}
    kind_lower = kind.lower()

    # 1. Migrate legacy flat transformer kv/kva/conn -> windings list.
    # Legacy flat keys used today:
    # app/properties.py:129-141: kv, kva, conn, windings (int), xhl, xht, xlt, normamps, maxtapchange, phases, name
    # compiler.py:470-475: kv, kva, conn (inside windings list)
    if kind_lower == "transformer":
        windings = res.get("windings")
        if not isinstance(windings, list):
            nwdg = int(windings) if isinstance(windings, (int, float)) and int(windings) in (2, 3) else 2
            w0 = {
                "kv": res.pop("kv", 12.47),
                "kva": res.pop("kva", 5000.0),
                "conn": res.pop("conn", "wye"),
            }
            w1 = {
                "kv": res.pop("kv2", w0["kv"]),
                "kva": res.pop("kva2", w0["kva"]),
                "conn": res.pop("conn2", w0["conn"]),
            }
            wdg_list = [w0, w1]
            if nwdg == 3:
                w2 = {
                    "kv": res.pop("kv3", w0["kv"]),
                    "kva": res.pop("kva3", w0["kva"]),
                    "conn": res.pop("conn3", w0["conn"]),
                }
                wdg_list.append(w2)
            res["windings"] = wdg_list

    # 2. Fill defaults for origin == 'place' only. origin 'import' and 'ai' fill nothing.
    if origin == "place":
        field_defs = FIELD_DEFS.get(kind_lower, ())
        # A conditional field's defaults must not CREATE the condition they
        # depend on: filling wdg2_* for a fresh transformer used to append a
        # third winding, so every placed transformer silently became a
        # three-winding one. State is computed after the migration above and
        # never grows, because the guarded fields are exactly the ones that
        # would have grown it.
        state = dict(res)
        windings = res.get("windings")
        if isinstance(windings, list):
            # The one derived id show_if refers to (PLAN section 2).
            state["windings_count"] = len(windings)
        if kind_lower == "vsource":
            # The dialog's "Specify by" choice is derived, never stored;
            # derive it here too so a fresh source still gets the default
            # short-circuit set's keys (and only that set) filled.
            state["spec"] = vsource_spec(res)
        for f in field_defs:
            if not f.path or f.read_only or f.derived:
                continue
            if any(state.get(other) not in allowed
                   for other, allowed in f.show_if):
                continue
            current_val = get_path(res, f.path)
            if current_val is None:
                default_to_set = f.place_default if f.place_default is not None else f.default
                if default_to_set is not None:
                    res = set_path(res, f.path, default_to_set)

    # 3. Validate params['extra'] only if present; do NOT invent it.
    if "extra" in res:
        if isinstance(res["extra"], dict):
            clean_extra, _ = sanitize_extra(res["extra"], kind=kind_lower)
            res["extra"] = clean_extra
        else:
            res.pop("extra", None)

    return res
