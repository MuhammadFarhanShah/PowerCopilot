"""Tests for core/ai_context.py — S04 auto-context digest."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from core.ai_context import build_grid_digest, format_digest
from core.session import CircuitSession

IEEE13_DSS = PROJECT_ROOT / "circuits" / "13Bus" / "IEEE13Nodeckt.dss"

EXPECTED_MIN_PU = 0.960829688405442
EXPECTED_MAX_PU = 1.0560496847023186
EXPECTED_MIN_BUS = "611"
EXPECTED_MAX_BUS = "rg60"


def test_ieee13_digest_matches_reference():
    session = CircuitSession()
    session.load_path(IEEE13_DSS)
    session.solve()

    digest = build_grid_digest(session)

    assert digest["readiness"] == "ready"
    assert digest["bus_count"] == 16
    assert digest["element_count"] == 38
    assert digest["source_bus"] == "sourcebus"
    assert digest["source_kv"] == 115.0
    assert digest["total_load_kw"] == pytest.approx(3466.0, abs=0.1)
    assert digest["total_load_kvar"] == pytest.approx(2102.0, abs=0.1)
    assert digest["losses_kw"] == pytest.approx(112.4, abs=0.1)

    assert digest["min_voltage"]["pu"] == pytest.approx(EXPECTED_MIN_PU, abs=1e-4)
    assert digest["min_voltage"]["bus"] == EXPECTED_MIN_BUS
    assert digest["max_voltage"]["pu"] == pytest.approx(EXPECTED_MAX_PU, abs=1e-4)
    assert digest["max_voltage"]["bus"] == EXPECTED_MAX_BUS

    assert digest["violation_count"] == 1
    assert len(digest["violations"]) == 1
    assert digest["violations"][0]["bus"] == "rg60"
    assert digest["violations"][0]["violation_type"] == "overvoltage"

    assert digest["regulator_count"] == 3
    assert len(digest["regulators"]) == 3
    reg_names = [r["name"] for r in digest["regulators"]]
    assert "reg1" in reg_names

    assert digest["capacitor_count"] == 2
    assert len(digest["capacitors"]) == 2
    cap_names = [c["name"] for c in digest["capacitors"]]
    assert "cap1" in cap_names

    assert digest["reactor_count"] == 0
    assert digest["der_total_kw"] == 0.0

    assert digest["overloaded_count"] == 3
    assert len(digest["overloaded_elements"]) == 3
    assert digest["overloaded_elements"][0]["loading_pct"] > 100.0

    assert digest["validation_warning_count"] == 0
    assert digest["profile_in_use"] is None
    assert digest["has_qsts_result"] is False


def test_ieee13_digest_formatted_size():
    session = CircuitSession()
    session.load_path(IEEE13_DSS)
    session.solve()

    digest = build_grid_digest(session)
    text = format_digest(digest)

    assert len(text) <= 2500, f"digest is {len(text)} chars, cap is 2500"


def test_unloaded_session_digest():
    session = CircuitSession()
    digest = build_grid_digest(session)

    assert digest["readiness"] == "empty"
    assert digest["bus_count"] == 0
    assert digest["element_count"] == 0
    assert digest["source_bus"] is None
    assert digest["source_kv"] is None

    text = format_digest(digest)
    assert "empty" in text
    assert "Buses: 0" in text


def test_synthetic_large_digest_stays_under_cap():
    digest = {
        "readiness": "ready",
        "bus_count": 2000,
        "element_count": 5000,
        "source_bus": "sourcebus",
        "source_kv": 138.0,
        "total_load_kw": 50000.0,
        "total_load_kvar": 20000.0,
        "losses_kw": 500.0,
        "min_voltage": {"pu": 0.9500, "bus": "bus1", "phases": 3},
        "max_voltage": {"pu": 1.0500, "bus": "bus2", "phases": 3},
        "violations": [
            {"bus": f"bus{i}", "worst_pu": 0.94 - i * 0.0001, "violation_type": "undervoltage"}
            for i in range(10)
        ],
        "violation_count": 500,
        "regulators": [
            {"name": f"reg{i}", "tap": i % 32 - 16, "tap_min": -16, "tap_max": 16}
            for i in range(10)
        ],
        "regulator_count": 200,
        "capacitors": [
            {"name": f"cap{i}", "bus": f"bus{i}", "kvar": 300.0, "enabled": True}
            for i in range(10)
        ],
        "capacitor_count": 200,
        "reactors": [
            {"name": f"reactor{i}", "bus": f"bus{i}", "kvar": 200.0, "enabled": False}
            for i in range(10)
        ],
        "reactor_count": 200,
        "der_total_kw": 5000.0,
        "overloaded_elements": [
            {"name": f"Line.line{i}", "class": "line", "loading_pct": 150.0 + i}
            for i in range(5)
        ],
        "overloaded_count": 50,
        "validation_warning_count": 10,
        "profile_in_use": None,
        "has_qsts_result": False,
    }

    text = format_digest(digest)
    assert len(text) <= 2500, f"large digest is {len(text)} chars, cap is 2500"
