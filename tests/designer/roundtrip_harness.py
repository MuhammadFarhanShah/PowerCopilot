"""Harness for testing lossless round-trip import and compile against OpenDSS.

Compares OpenDSS element properties before and after:
original file -> load_circuit -> import_dss_path -> compile_circuit -> load_circuit -> diff.
"""
from __future__ import annotations

import math
import re
from pathlib import Path
from typing import Any

from core.designer.compiler import compile_circuit
from core.designer.importer import import_dss_path
from core.designer.model import Circuit
from core.loader import load_circuit

EXCLUDED_BUS_PROPS = frozenset({
    "bus1", "bus2", "bus3", "buses", "bus"
})

#: Properties that are LOAD-FLOW RESULTS, not stored .dss properties. IEEE-13
#: embeds a `Solve` (line 149) that auto-taps its regulators, so the original
#: reads back solved taps / winding currents while the round-trip (compiled, not
#: solved) holds the pre-solve values. These are not import/compile gaps: a
#: stored tapnum (AI fix / hand edit) round-trips exactly (VERIFIED_6A). Reason
#: per entry is on ALLOWLIST_REASON.
#:
#: tap/taps/tapnum are only allowlisted for transformers that have a RegControl
#: (i.e., regulators). Non-regulator transformers' tap properties must round-trip.
#: cmatrix is compared with absolute tolerance 1e-9 (near-zero values differ by FP noise).
ALLOWLISTED_PROPS = frozenset({
    "wdgcurrents",  # per-winding load current, only populated by a solve
})

#: One-line reason per allowlisted property, for the report.
ALLOWLIST_REASON = {
    "wdgcurrents": "load-flow result (per-winding current); only a solve populates it",
}


def _parse_val(s: Any) -> Any:
    """Parse a string property value into float, list of floats, or normalized string."""
    if not isinstance(s, str):
        return s
    s = s.strip()
    if not s:
        return ""
    try:
        return float(s)
    except ValueError:
        pass

    # Try array of numbers: clean parentheses, brackets, commas, pipes, quotes
    cleaned = re.sub(r'[\[\]\(\)\|,\"]', ' ', s).strip()
    tokens = cleaned.split()
    if tokens:
        try:
            return [float(t) for t in tokens]
        except ValueError:
            pass

    return s.strip().lower()


def _is_prop_equal(v1: Any, v2: Any) -> bool:
    """Compare two property values numerically (rel 1e-9) or case-insensitively."""
    p1, p2 = _parse_val(v1), _parse_val(v2)
    if isinstance(p1, float) and isinstance(p2, float):
        return math.isclose(p1, p2, rel_tol=1e-9, abs_tol=1e-9)
    if isinstance(p1, list) and isinstance(p2, list) and len(p1) == len(p2):
        return all(math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-9) for a, b in zip(p1, p2))
    return str(p1).strip().lower() == str(p2).strip().lower()


class RoundtripDiffResult(dict):
    """Dictionary mapping element_full_name -> {prop: (before, after)}.

    Also carries metadata: missing_elements, extra_elements, topology.
    """

    def __init__(
        self,
        diffs: dict[str, dict[str, tuple[str, str]]],
        missing_elements: list[str],
        extra_elements: list[str],
        topology: dict[str, Any],
    ) -> None:
        super().__init__(diffs)
        self.missing_elements = missing_elements
        self.extra_elements = extra_elements
        self.topology = topology

    @property
    def missing(self) -> list[str]:
        return self.missing_elements

    @property
    def extra(self) -> list[str]:
        return self.extra_elements


def roundtrip_diff(
    dss_path: str | Path,
    tmp_path: str | Path,
    *,
    excluded_props: frozenset[str] = EXCLUDED_BUS_PROPS,
) -> RoundtripDiffResult:
    """Run round-trip diff between original file and compiled round-trip file.

    1. load_circuit(original) -> record ElementInfo.properties
    2. import_dss_path(dss_path) -> compile_circuit -> write script to tmp_path
    3. load_circuit(script) -> record ElementInfo.properties
    4. compare properties numerically (rel 1e-9) and strings case-insensitively.

    `excluded_props` (bus wiring) and `ALLOWLISTED_PROPS` (load-flow results,
    see ALLOWLIST_REASON) are both skipped, so a clean circuit diffs to zero.
    """
    orig_path = Path(dss_path)
    tmp_dir = Path(tmp_path)
    tmp_dir.mkdir(parents=True, exist_ok=True)

    c_orig = load_circuit(orig_path, solve=False)
    orig_elems = {e.full_name.lower(): e for e in c_orig.elements}

    # Identify transformers that have a RegControl (regulators).
    # Only for these, tap/taps/tapnum are load-flow results and may differ.
    regulated_transformers: set[str] = set()
    for e in c_orig.elements:
        if e.class_name.lower() == "regcontrol":
            # RegControl has a 'transformer' property naming the transformer it controls
            tx_name = e.properties.get("transformer", "").strip()
            if tx_name:
                regulated_transformers.add(f"transformer.{tx_name}".lower())

    imported = import_dss_path(orig_path)
    circuit_obj = Circuit.model_validate(imported["circuit"])
    compiled = compile_circuit(circuit_obj)

    # Write compiled script
    script_text = "\n".join(compiled.commands) + "\n"
    compiled_file = tmp_dir / f"rt_{orig_path.name}"
    compiled_file.write_text(script_text, encoding="utf-8")

    # If any aux files were produced, write them beside compiled_file
    for aux_name, aux_text in compiled.aux_files.items():
        (tmp_dir / aux_name).write_text(aux_text, encoding="utf-8")

    c_rt = load_circuit(compiled_file, solve=False)
    rt_elems = {e.full_name.lower(): e for e in c_rt.elements}

    diffs: dict[str, dict[str, tuple[str, str]]] = {}
    for name, e_orig in orig_elems.items():
        if name not in rt_elems:
            continue
        e_rt = rt_elems[name]
        p_orig = e_orig.properties
        p_rt = e_rt.properties
        all_props = set(p_orig.keys()) | set(p_rt.keys())

        elem_diff: dict[str, tuple[str, str]] = {}
        for p in all_props:
            p_lower = p.lower()
            if p_lower in EXCLUDED_BUS_PROPS | ALLOWLISTED_PROPS:
                continue
            # tap/taps/tapnum are only allowlisted for transformers with RegControl
            if p_lower in {"tap", "taps", "tapnum"} and name not in regulated_transformers:
                pass  # do not skip; must round-trip for non-regulator transformers
            elif p_lower in {"tap", "taps", "tapnum"} and name in regulated_transformers:
                continue  # skip for regulators
            v_orig = p_orig.get(p, "")
            v_rt = p_rt.get(p, "")
            if not _is_prop_equal(v_orig, v_rt):
                elem_diff[p] = (v_orig, v_rt)
        if elem_diff:
            diffs[name] = elem_diff

    missing = sorted(set(orig_elems) - set(rt_elems))
    extra = sorted(set(rt_elems) - set(orig_elems))

    topology = {
        "buses_before": len(c_orig.buses),
        "buses_after": len(c_rt.buses),
        "buses_match": len(c_orig.buses) == len(c_rt.buses),
        "terminals_match": all(
            len(orig_elems[name].buses) == len(rt_elems[name].buses)
            for name in orig_elems
            if name in rt_elems
        ),
    }

    return RoundtripDiffResult(diffs, missing, extra, topology)
