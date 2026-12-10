"""Tests for the voltage violation analysis skill (K2).

Covers the severity bands, the IEEE-13 base case (its single rg60
overvoltage), a synthetic circuit whose violation is hand-calculable,
the ranked trial fixes, circuit identity after the run, determinism
across consecutive runs, and the plain-words error paths.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import pytest

from core.session import CircuitSession
from core.skills import reset_registry
from core.skills.voltage_violation_analysis import (
    TRIAL_NAME_PREFIX,
    VoltageViolationAnalysisSkill,
    classify_voltage_severity,
)
from mcp_server import tools

CIRCUIT_PATH = str(PROJECT_ROOT / "circuits" / "13Bus" / "IEEE13Nodeckt.dss")

#: A two-bus circuit whose source sits at 1.075 pu with no load: no
#: current flows, so every bus is at 1.075 pu. Hand calculation of the
#: deviation beyond the 1.05 limit: 1.075 - 1.05 = 0.025 pu, which is a
#: real violation in the moderate band (2-3%) per the plan of record.
VIOLATION_DSS = """\
Clear
New Circuit.Violation basekv=4.16 pu=1.075 phases=3 MVAsc3=2000 MVAsc1=2200
New Linecode.lc1 nphases=3 r1=0.4 x1=0.7 r0=1.2 x0=2.1 units=km normamps=400
New Line.l1 bus1=sourcebus bus2=b1 linecode=lc1 length=1.0
Set VoltageBases=[4.16]
CalcVoltageBases
"""


@pytest.fixture
def vva_registry():
    """Register only the K2 skill for this test, then restore isolation."""
    registry = reset_registry()
    registry.register(VoltageViolationAnalysisSkill)
    yield registry
    reset_registry()


def _load_solved(path: str) -> CircuitSession:
    session = CircuitSession()
    session.load_path(path)
    session.solve()
    return session


def _circuit_state(session: CircuitSession) -> dict:
    """Electrical identity of the circuit, minus the skill's own leftovers.

    OpenDSS cannot delete elements, so a reverted trial leaves its shunt
    behind, disabled; the trial-prefixed rows are filtered out the same
    way the skill filters them. Everything else must be unchanged.
    """
    data = session.get_data()
    summary = session.get_compact_voltages().get("summary", {})
    native = lambda rows: [
        r for r in rows if not r["name"].startswith(TRIAL_NAME_PREFIX)
    ]
    return {
        "min_pu": summary.get("min_pu", 0.0),
        "max_pu": summary.get("max_pu", 0.0),
        "losses_kw": data.solution.get("losses_kw", 0.0),
        "violation_count": summary.get("violation_count", 0),
        "regulators": session.list_regulators(),
        "capacitors": native(session.list_capacitors()),
        "reactors": native(session.list_reactors()),
    }


def _assert_same_circuit(before: dict, after: dict) -> None:
    """The two snapshots describe the same circuit within engine noise."""
    assert after["min_pu"] == pytest.approx(before["min_pu"], abs=1e-4)
    assert after["max_pu"] == pytest.approx(before["max_pu"], abs=1e-4)
    assert after["losses_kw"] == pytest.approx(before["losses_kw"], abs=0.05)
    assert after["violation_count"] == before["violation_count"]
    assert after["regulators"] == before["regulators"]
    assert after["capacitors"] == before["capacitors"]
    assert after["reactors"] == before["reactors"]


@pytest.mark.parametrize(
    "deviation,expected",
    [
        # Hand calculation from the plan's bands: minor under 2%,
        # moderate 2-3%, severe over 3% of deviation beyond the limit.
        (0.005, "minor"),
        (0.0199, "minor"),
        (0.02, "moderate"),
        (0.025, "moderate"),
        (0.03, "moderate"),
        (0.0301, "severe"),
        (0.06, "severe"),
    ],
)
def test_severity_bands_match_plan(deviation: float, expected: str):
    """The named constants in core/models.py tile the three bands exactly."""
    assert classify_voltage_severity(deviation) == expected


def test_base_case_reports_single_rg60_violation(vva_registry):
    """IEEE-13 base: exactly one violation (rg60 at ~1.056 pu, overvoltage)."""
    session = _load_solved(CIRCUIT_PATH)
    report = tools.run_skill(
        session, skill_id="voltage_violation_analysis", params={},
    )
    assert report["ok"] is True, report
    data = report["data"]
    assert data["verified"] is True
    assert data["applied"] is False

    assert data["before"]["violation_count"] == 1
    violation = data["before"]["violations"][0]
    assert violation["bus"] == "rg60"
    assert violation["violation_type"] == "overvoltage"
    assert violation["worst_pu"] == pytest.approx(1.056, abs=1e-3)

    root_cause = data["before"]["root_causes"][0]
    assert root_cause["bus"] == "rg60"
    assert root_cause["limit_pu"] == 1.05
    assert root_cause["deviation_pu"] == pytest.approx(0.006, abs=1e-3)
    # 0.006 pu < 0.02 pu -> minor band.
    assert root_cause["severity"] == "minor"
    assert root_cause["cause"] == "undetermined"
    evidence = root_cause["evidence"]
    assert evidence["distance_from_source"] == 2
    assert evidence["regulator_at_tap_limit"] is False
    assert evidence["der_present"] is False
    assert evidence["capacitor_at_bus_enabled"] is False
    assert len(evidence["regulators_on_path"]) == 3

    # Four candidates: one uniform tap step plus three reactor sizes.
    assert len(data["actions"]) == 4
    top = data["actions"][0]
    assert top["rank"] == 1
    assert top["fix"] == "tap_step"
    assert top["net_violations_cleared"] == 1

    assert data["after"]["violation_count"] == 1
    assert data["after"]["circuit_identical"] is True
    assert data["next_skill"] == "overvoltage_mitigation"


def test_base_case_leaves_circuit_unchanged(vva_registry):
    """Mutates=false: the circuit is electrically identical after the run."""
    session = _load_solved(CIRCUIT_PATH)
    before = _circuit_state(session)
    report = tools.run_skill(
        session, skill_id="voltage_violation_analysis", params={},
    )
    assert report["ok"] is True, report
    _assert_same_circuit(before, _circuit_state(session))


def test_modified_case_with_real_violation(tmp_path, vva_registry):
    """A hand-built circuit at 1.075 pu: moderate violations, ranked fixes."""
    dss_path = tmp_path / "violation.dss"
    dss_path.write_text(VIOLATION_DSS, encoding="utf-8")
    session = _load_solved(str(dss_path))

    report = tools.run_skill(
        session, skill_id="voltage_violation_analysis", params={},
    )
    assert report["ok"] is True, report
    data = report["data"]
    assert data["verified"] is True
    assert data["applied"] is False

    # No load, no drop: sourcebus and b1 both sit at 1.075 pu.
    assert data["before"]["violation_count"] == 2
    buses = {v["bus"] for v in data["before"]["violations"]}
    assert buses == {"b1", "sourcebus"}
    for root_cause in data["before"]["root_causes"]:
        assert root_cause["worst_pu"] == pytest.approx(1.075, abs=1e-3)
        assert root_cause["deviation_pu"] == pytest.approx(0.025, abs=1e-3)
        # 0.025 pu sits in the 2-3% band -> moderate.
        assert root_cause["severity"] == "moderate"
        # Zero load: the light-load rule fires before any other.
        assert root_cause["cause"] == "light_load"

    # No regulators here: three reactor sizes per violating bus.
    assert len(data["actions"]) == 6
    assert {a["fix"] for a in data["actions"]} == {"reactor_add"}
    assert {a["target_bus"] for a in data["actions"]} == {"b1", "sourcebus"}
    assert [a["rank"] for a in data["actions"]] == [1, 2, 3, 4, 5, 6]

    assert data["after"]["circuit_identical"] is True
    assert data["next_skill"] == "overvoltage_mitigation"


def test_two_runs_after_warmup_are_byte_identical(vva_registry):
    """Same circuit + same params -> same report (plan 1.4c).

    The first run re-solves the circuit through the trial/revert cycle
    and the engine settles into its stable re-solve digits (documented
    OpenDSS behaviour: a restore-and-re-solve differs from the original
    solve in the last digits). From then on consecutive reports are
    byte-identical.
    """
    session = _load_solved(CIRCUIT_PATH)
    tools.run_skill(session, skill_id="voltage_violation_analysis", params={})
    first = tools.run_skill(
        session, skill_id="voltage_violation_analysis", params={},
    )
    second = tools.run_skill(
        session, skill_id="voltage_violation_analysis", params={},
    )
    assert first["ok"] is True and second["ok"] is True
    assert json.dumps(first["data"], sort_keys=True) == json.dumps(
        second["data"], sort_keys=True
    )


def test_unknown_bus_returns_plain_words_hint(vva_registry):
    """A near-miss bus name gets an Unknown bus error with a suggestion."""
    session = _load_solved(CIRCUIT_PATH)
    report = tools.run_skill(
        session, skill_id="voltage_violation_analysis",
        params={"bus": "rg6"},
    )
    assert report["ok"] is False
    assert "Unknown bus 'rg6'" in report["error"]
    assert "rg60" in report["error"]


def test_bus_scope_with_no_violation_returns_early(vva_registry):
    """Scoping to a clean bus reports no violations and changes nothing."""
    session = _load_solved(CIRCUIT_PATH)
    report = tools.run_skill(
        session, skill_id="voltage_violation_analysis",
        params={"bus": "671"},
    )
    assert report["ok"] is True, report
    data = report["data"]
    assert "at bus '671'" in data["steps"][0]
    assert data["actions"] == []
    assert data["applied"] is False


def test_invalid_param_gives_plain_words_error(vva_registry):
    """A parameter outside its declared bounds fails loudly, not silently."""
    session = _load_solved(CIRCUIT_PATH)
    report = tools.run_skill(
        session, skill_id="voltage_violation_analysis",
        params={"max_fixes": 0},
    )
    assert report["ok"] is False
    assert "Invalid parameter 'max_fixes'" in report["error"]
