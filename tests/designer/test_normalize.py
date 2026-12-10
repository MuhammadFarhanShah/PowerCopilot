"""Tests for core/designer/normalize.py."""

import copy

import pytest

from core.designer.normalize import (
    KNOWN_PARAM_KEYS,
    normalize_element_params,
    sanitize_extra,
)


def test_idempotence_over_at_least_eight_inputs():
    """normalize_element_params must satisfy f(f(x)) == f(x) for all inputs and origins."""
    test_cases = [
        ("transformer", {}),
        ("transformer", {"kv": 115.0, "kva": 5000.0, "conn": "delta"}),
        ("transformer", {
            "name": "SubXfmr",
            "phases": 3,
            "windings": [
                {"kv": 115.0, "kva": 5000.0, "conn": "delta"},
                {"kv": 4.16, "kva": 5000.0, "conn": "wye"},
            ],
            "xhl": 5.0,
            "pctloadloss": 1.0,
        }),
        ("line", {"length": 2.5, "units": "km", "r1": 0.1, "x1": 0.4}),
        ("load", {"kw": 1200.0, "pf": 0.92, "conn": "wye"}),
        ("vsource", {"basekv": 115.0, "pu": 1.05, "mvasc3": 3000.0}),
        ("capacitor", {"kv": 12.47, "kvar": 900.0, "numsteps": 2}),
        ("generator", {"kv": 12.47, "kw": 1500.0, "model": 1}),
        ("transformer", {"name": "T1", "extra": {"%loadloss": "0.8", "sub": "yes"}}),
        ("line", {"extra": {"bad!comment": "val", "normamps": "400"}}),
    ]

    assert len(test_cases) >= 8

    for origin in ("place", "import", "ai"):
        for kind, raw in test_cases:
            first = normalize_element_params(kind, raw, origin=origin)
            second = normalize_element_params(kind, first, origin=origin)
            assert first == second, (
                f"Idempotence failed for {kind} with origin={origin}:\nFirst: {first}\nSecond: {second}"
            )


def test_no_input_mutation():
    """normalize_element_params must never mutate the input dictionary."""
    original = {
        "kv": 115.0,
        "kva": 5000.0,
        "conn": "delta",
        "extra": {"custom_tag": "val1"},
    }
    frozen_copy = copy.deepcopy(original)

    _ = normalize_element_params("transformer", original, origin="place")
    assert original == frozen_copy

    _ = normalize_element_params("transformer", original, origin="import")
    assert original == frozen_copy

    _ = normalize_element_params("transformer", original, origin="ai")
    assert original == frozen_copy


def test_legacy_flat_migrates_to_windings():
    """Legacy flat transformer parameters (kv/kva/conn) migrate to structured windings list."""
    flat = {
        "name": "OldT1",
        "kv": 13.8,
        "kva": 2500.0,
        "conn": "delta",
        "windings": 2,
    }
    normalized = normalize_element_params("transformer", flat, origin="import")

    assert "windings" in normalized
    assert isinstance(normalized["windings"], list)
    assert len(normalized["windings"]) == 2
    assert normalized["windings"][0] == {"kv": 13.8, "kva": 2500.0, "conn": "delta"}
    assert normalized["windings"][1] == {"kv": 13.8, "kva": 2500.0, "conn": "delta"}
    # Top-level flat keys must be cleaned up
    assert "kv" not in normalized
    assert "kva" not in normalized
    assert "conn" not in normalized


def test_origin_place_fills_while_import_and_ai_do_not():
    """origin='place' fills place_default values, whereas 'import' and 'ai' leave missing fields absent."""
    empty = {}

    placed = normalize_element_params("load", empty, origin="place")
    assert placed.get("kw") == 100.0
    assert placed.get("phases") == 3
    assert placed.get("conn") == "wye"

    imported = normalize_element_params("load", empty, origin="import")
    assert "kw" not in imported
    assert "phases" not in imported

    ai_placed = normalize_element_params("load", empty, origin="ai")
    assert "kw" not in ai_placed
    assert "phases" not in ai_placed


def test_sanitize_extra_rules():
    """sanitize_extra accepts valid extra properties and rejects invalid ones."""
    extra_input = {
        "%loadloss": "0.5",           # Valid: % allowed
        "custom_param": "valid_val",   # Valid: standard identifier
        "newline_val": "line1\nline2", # Invalid: contains newline
        "comment_val": "val!comment",  # Invalid: contains '!' comment marker
        "slash_comment": "val//x",     # Invalid: contains '//' comment marker
        "unbalanced_bracket": "[1, 2", # Invalid: unbalanced '['
        "balanced_bracket": "[1, 2]",  # Valid: balanced brackets
        "kw": "500",                   # Invalid: modelled key for load (modelled wins)
        "phases": "3",                 # Invalid: modelled key (modelled wins)
        "bad key name!": "val",        # Invalid: key contains spaces and !
    }

    clean, rejected = sanitize_extra(extra_input, kind="load")

    assert "%loadloss" in clean
    assert clean["%loadloss"] == "0.5"
    assert "custom_param" in clean
    assert "balanced_bracket" in clean

    assert "newline_val" in rejected
    assert "comment_val" in rejected
    assert "slash_comment" in rejected
    assert "unbalanced_bracket" in rejected
    assert "kw" in rejected
    assert "phases" in rejected
    assert "bad key name!" in rejected


def test_unknown_non_extra_keys_left_untouched():
    """Unknown non-extra top-level keys must not be stripped or modified."""
    params = {
        "name": "LoadX",
        "custom_app_metadata": {"x": 10, "y": 20},
        "drawn_color": "#123456",
    }
    normalized = normalize_element_params("load", params, origin="import")
    assert normalized.get("custom_app_metadata") == {"x": 10, "y": 20}
    assert normalized.get("drawn_color") == "#123456"


def test_dss_property_names_matches_fixture():
    """PROPERTY_NAMES data must match tests/designer/fixtures/dss_property_names.json."""
    import json
    from pathlib import Path
    from core.designer.dss_property_names import PROPERTY_NAMES, resolve_name

    fixture_path = Path(__file__).parent / "fixtures" / "dss_property_names.json"
    data = json.loads(fixture_path.read_text(encoding="utf-8"))

    for kind, props in data.items():
        assert PROPERTY_NAMES[kind.lower()] == tuple(props)

    assert resolve_name("transformer", "%loadloss") == "%LoadLoss"
    assert resolve_name("transformer", "%loadl") == "%LoadLoss"
    assert resolve_name("transformer", "nonexistent_prop") is None


def test_modelled_wins_non_live_field_survives():
    """A FieldDef with live=False (Sub) must survive into extra, while live fields and connectivity are rejected."""
    extra_input = {
        "Sub": "yes",                   # live=False on transformer -> survives!
        "%loadloss": "0.5",             # live=True on transformer -> rejected as modelled!
        "%NoLoadLoss": "0.1",           # live=True on transformer (Tier-3, piece 6a) -> rejected as modelled!
        "bus1": "SourceBus",            # CONNECTIVITY_PROPS -> rejected!
        "like": "other_xfmr",           # NEVER_EXTRA -> rejected!
    }

    clean, rejected = sanitize_extra(extra_input, kind="transformer")

    assert "Sub" in clean
    assert clean["Sub"] == "yes"

    assert "%loadloss" in rejected
    assert "modelled" in rejected["%loadloss"].lower()

    assert "%NoLoadLoss" in rejected
    assert "modelled" in rejected["%NoLoadLoss"].lower()

    assert "bus1" in rejected
    assert "connectivity" in rejected["bus1"].lower()

    assert "like" in rejected
    assert "directive" in rejected["like"].lower()
