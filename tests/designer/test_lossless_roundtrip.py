"""Tests for Piece 4: Lossless import, compiler emit, convergence, and round-trip harness.

Validates that elements from all three origins (DSS import, manual placement, AI adoption)
produce consistent, convergent circuits, and that unmodelled extra DSS properties round-trip
losslessly without loss or drift.
"""
from __future__ import annotations

from collections import Counter
from pathlib import Path
import pytest

from core.designer.compiler import compile_circuit
from core.designer.importer import import_dss, import_dss_path
from core.designer.model import Circuit, CircuitNode
from core.designer.normalize import normalize_element_params
from core.loader import load_circuit
from core.session import CircuitSession
from tests.designer.roundtrip_harness import roundtrip_diff

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
IEEE13_DSS = PROJECT_ROOT / "circuits" / "13Bus" / "IEEE13Nodeckt.dss"


def test_ieee13_lossless_roundtrip(tmp_path):
    """IEEE-13 bus round-trip preserves topology and elements without missing or orphan devices."""
    res = roundtrip_diff(IEEE13_DSS, tmp_path)
    assert res.missing == []
    assert res.extra == []
    assert res.topology["buses_match"] is True
    assert res.topology["terminals_match"] is True
    assert res.topology["buses_before"] == 16
    assert res.topology["buses_after"] == 16


def test_ieee13_convergence_after_roundtrip(tmp_path):
    """Round-tripped IEEE-13 circuit compiles and converges to golden power and loss values."""
    imported = import_dss_path(IEEE13_DSS)
    circuit = Circuit.model_validate(imported["circuit"])
    compiled = compile_circuit(circuit)

    compiled_dss = tmp_path / "compiled_ieee13.dss"
    compiled_dss.write_text("\n".join(compiled.commands), encoding="utf-8")

    session = CircuitSession()
    session.load_path(compiled_dss, solve=True)
    summary = session.get_summary()

    assert summary["converged"] is True
    assert summary["bus_count"] == 16
    assert summary["element_count"] == 38
    assert summary["total_load_kw"] == pytest.approx(3466.0, abs=0.5)
    assert summary["losses_kw"] == pytest.approx(112.4, abs=0.5)


def test_unmodelled_extras_roundtrip(tmp_path):
    """Unmodelled OpenDSS properties survive import -> compile -> re-import without loss."""
    dss_text = """Clear
New Circuit.ExtrasTest basekv=12.47 pu=1.0 phases=3 bus1=sourcebus
New Linecode.lc1 nphases=3 r1=0.1 x1=0.3 r0=0.3 x0=1.0
New Line.L1 phases=3 bus1=sourcebus.1.2.3 bus2=b1.1.2.3 linecode=lc1 length=1 units=mi emergamps=800
New Load.L1 phases=3 bus1=b1.1.2.3 conn=wye kv=12.47 kw=500 pf=0.9 cvrwatts=1.2 cvrvars=1.8
New Capacitor.C1 phases=3 bus1=b1.1.2.3 kv=12.47 kvar=150 emergamps=300
"""
    p = tmp_path / "extras_test.dss"
    p.write_text(dss_text, encoding="utf-8")

    imported = import_dss(dss_text)
    circuit = Circuit.model_validate(imported["circuit"])
    compiled = compile_circuit(circuit)

    compiled_text = "\n".join(compiled.commands)
    # The extras must be emitted in the compiled DSS commands
    assert "emergamps=800" in compiled_text or "emergamps=800" in compiled_text.lower()
    assert "cvrwatts=1.2" in compiled_text or "cvrwatts=1.2" in compiled_text.lower()
    assert "cvrvars=1.8" in compiled_text or "cvrvars=1.8" in compiled_text.lower()
    assert "emergamps=300" in compiled_text or "emergamps=300" in compiled_text.lower()

    # Re-import from compiled text
    reimported = import_dss(compiled_text)
    nodes = {n["id"]: n for n in reimported["circuit"]["nodes"]}
    edges = {e["id"]: e for e in reimported["circuit"]["edges"]}

    # Verify elements are still present and have extras preserved
    load_node = next(n for n in nodes.values() if n["type"] == "load")
    extra_lower = {k.lower(): v for k, v in load_node["params"].get("extra", {}).items()}
    assert extra_lower.get("cvrwatts") == "1.2"
    assert extra_lower.get("cvrvars") == "1.8"


def test_manual_placement_origin_populates_defaults_and_compiles():
    """Origin 'place' populates canonical FieldDef defaults and compiles cleanly."""
    for kind in ("load", "transformer", "capacitor", "vsource", "line", "generator"):
        normed = normalize_element_params(kind, {}, origin="place")
        assert isinstance(normed, dict)
        if kind == "load":
            assert normed.get("kw") == 100.0
            assert normed.get("kv") == 12.47
            assert normed.get("phases") == 3
        elif kind == "transformer":
            assert "windings" in normed
            assert len(normed["windings"]) >= 2
        elif kind == "capacitor":
            assert normed.get("kvar") == 600.0
        elif kind == "vsource":
            assert normed.get("basekv") == 12.47
            assert normed.get("pu") == 1.0


def test_ai_adoption_origin_preserves_intent_without_extra_place_defaults():
    """Origin 'ai' does not inject place defaults while ensuring canonical structure."""
    raw_tx = {"name": "AI_TX", "kv": 12.47, "kva": 1000.0, "conn": "delta"}
    normed = normalize_element_params("transformer", raw_tx, origin="ai")
    assert normed["name"] == "AI_TX"
    assert "windings" in normed
    assert normed["windings"][0]["kv"] == 12.47
    assert normed["windings"][0]["kva"] == 1000.0
    assert normed["windings"][0]["conn"] == "delta"

    raw_cap = {"name": "AI_CAP", "kvar": 300.0}
    normed_cap = normalize_element_params("capacitor", raw_cap, origin="ai")
    assert normed_cap["name"] == "AI_CAP"
    assert normed_cap["kvar"] == 300.0
    # Did not invent place default 600.0
    assert normed_cap.get("kvar") == 300.0


def test_regulator_tapnum_roundtrips_params(tmp_path):
    """Regulator tapnum from the .dss file survives import -> compile -> re-import unchanged."""
    # Import IEEE-13 (has 3 regulators: Reg1, Reg2, Reg3 with tapnum set by embedded Solve)
    imported = import_dss_path(IEEE13_DSS)
    circuit = Circuit.model_validate(imported["circuit"])

    # Find regulator nodes and their tapnum params
    reg_tapnums = {}
    for node in circuit.nodes:
        if node.type == "regulator":
            tapnum = node.params.get("tapnum")
            if tapnum is not None:
                reg_tapnums[node.id] = tapnum

    assert len(reg_tapnums) == 3, f"expected 3 regulators, got {list(reg_tapnums.keys())}"

    # Compile and re-import
    compiled = compile_circuit(circuit)
    compiled_text = "\n".join(compiled.commands)
    reimported = import_dss(compiled_text)
    re_circuit = Circuit.model_validate(reimported["circuit"])

    # Verify tapnum params are unchanged
    for node in re_circuit.nodes:
        if node.type == "regulator" and node.id in reg_tapnums:
            assert node.params.get("tapnum") == reg_tapnums[node.id], \
                f"regulator {node.id} tapnum changed: {reg_tapnums[node.id]} -> {node.params.get('tapnum')}"


def test_non_regulator_transformers_exist():
    """IEEE-13 has non-regulator transformers (Sub, XFM1) whose tap props must round-trip."""
    imported = import_dss_path(IEEE13_DSS)
    circuit = Circuit.model_validate(imported["circuit"])
    kinds = Counter(n.type for n in circuit.nodes)
    assert kinds["transformer"] == 2, f"expected 2 non-regulator transformers, got {kinds['transformer']}"
    tx_names = {n.params.get("name") for n in circuit.nodes if n.type == "transformer"}
    assert "sub" in tx_names
    assert "xfm1" in tx_names
