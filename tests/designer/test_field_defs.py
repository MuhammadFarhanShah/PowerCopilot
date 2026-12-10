"""Tests for core/designer/field_defs.py."""

import json
from pathlib import Path

import pytest

from core.designer.field_defs import (
    FIELD_DEFS,
    TABS,
    FieldDef,
    effective_value,
    fields_for,
    get_path,
    set_path,
)

FIXTURE_PATH = Path(__file__).parent / "fixtures" / "dss_property_names.json"


def test_ids_unique_per_kind():
    """FieldDef IDs must be unique within each element kind."""
    for kind, defs in FIELD_DEFS.items():
        ids = [f.id for f in defs]
        duplicates = [x for x in ids if ids.count(x) > 1]
        assert len(ids) == len(set(ids)), f"Duplicate IDs in {kind}: {set(duplicates)}"


def test_each_dss_name_in_fixture_json():
    """Every non-empty dss_name must exist in OpenDSS AllPropertyNames fixture."""
    with open(FIXTURE_PATH, "r", encoding="utf-8") as f:
        fixture = json.load(f)

    kind_map = {
        "transformer": "Transformer",
        "line": "Line",
        "load": "Load",
        "vsource": "Vsource",
        "capacitor": "Capacitor",
        "generator": "Generator",
    }

    for kind, defs in FIELD_DEFS.items():
        dss_class = kind_map[kind]
        valid_props = {p.lower() for p in fixture[dss_class]}
        for f in defs:
            if f.dss_name:
                assert f.dss_name.lower() in valid_props, (
                    f"Field '{f.id}' on '{kind}' has dss_name '{f.dss_name}' "
                    f"which is not in {dss_class} properties fixture"
                )


def test_tab_order():
    """Tabs must match the declared order and Transformer must have the 5 standard tabs."""
    assert TABS["transformer"] == ("Info", "Rating", "Impedance", "Tap", "Other")

    for kind, defs in FIELD_DEFS.items():
        declared_tabs = TABS[kind]
        seen_tabs = []
        for f in defs:
            assert f.tab in declared_tabs, f"Field '{f.id}' has undeclared tab '{f.tab}'"
            if not seen_tabs or seen_tabs[-1] != f.tab:
                seen_tabs.append(f.tab)

        # Ensure tabs appear in declared relative order
        indices = [declared_tabs.index(t) for t in seen_tabs]
        assert indices == sorted(indices), f"Tabs out of order for {kind}: {seen_tabs}"


def test_fields_for_filters():
    """fields_for must filter by tab, max_tier, and live_only."""
    rating_fields = fields_for("transformer", tab="Rating")
    assert all(f.tab == "Rating" for f in rating_fields)
    assert any(f.id == "wdg0_kv" for f in rating_fields)

    tier1_fields = fields_for("transformer", max_tier=1)
    assert all(f.tier <= 1 for f in tier1_fields)
    assert not any(f.tier > 1 for f in tier1_fields)

    live_fields = fields_for("transformer", live_only=True)
    assert all(f.live for f in live_fields)
    assert any(f.id == "xhl" for f in live_fields)
    assert not any(f.id == "enabled" for f in live_fields)


def test_get_and_set_path_including_windings_1_kv():
    """get_path and set_path must navigate nested dictionaries and list indices copy-safely."""
    params = {
        "name": "T1",
        "windings": [
            {"kv": 115.0, "kva": 5000.0, "conn": "delta"},
            {"kv": 4.16, "kva": 5000.0, "conn": "wye"},
        ],
    }

    assert get_path(params, "name") == "T1"
    assert get_path(params, "windings.0.kv") == 115.0
    assert get_path(params, "windings.1.kv") == 4.16
    assert get_path(params, "windings.1.conn") == "wye"
    assert get_path(params, "windings.2.kv") is None
    assert get_path(params, "nonexistent.field") is None

    # Test set_path copy-safety
    updated = set_path(params, "windings.1.kv", 13.8)
    assert get_path(updated, "windings.1.kv") == 13.8
    # Original params must remain unchanged
    assert get_path(params, "windings.1.kv") == 4.16

    # Test setting path on empty dict
    fresh = set_path({}, "windings.0.kv", 24.9)
    assert get_path(fresh, "windings.0.kv") == 24.9


def test_every_live_true_field_has_code_citation_comment():
    """Every live=True field in field_defs.py must have citation comments to importer and compiler."""
    module_path = Path(__file__).resolve().parent.parent.parent / "core" / "designer" / "field_defs.py"
    with open(module_path, "r", encoding="utf-8") as f:
        lines = f.readlines()

    # Find each FieldDef instantiation and check live=True fields
    live_count = 0
    for i, line in enumerate(lines):
        if "live=True" in line:
            live_count += 1
            # Check comment on this line or nearby lines (within 2 lines)
            context = "".join(lines[max(0, i - 1):min(len(lines), i + 2)])
            assert "importer.py" in context and "compiler.py" in context, (
                f"Line {i + 1} with live=True missing importer.py/compiler.py citation comment:\n{context}"
            )
    assert live_count > 0, "No live=True fields found in field_defs.py"


def test_effective_value():
    """effective_value returns param value if present, otherwise OpenDSS default."""
    params = {"phases": 1, "windings": [{"kv": 66.4}]}
    # Present in params:
    assert effective_value("transformer", params, "phases") == 1
    assert effective_value("transformer", params, "wdg0_kv") == 66.4
    # Absent in params -> return OpenDSS default:
    assert effective_value("transformer", params, "xhl") == 8.0
    assert effective_value("transformer", params, "pctloadloss") == 0.5
