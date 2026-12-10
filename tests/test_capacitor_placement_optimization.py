"""Tests for the capacitor placement optimization skill (K3)."""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from core.session import CircuitSession, get_voltage_violations
from core.skills import reset_registry
from core.skills.capacitor_placement_optimization import (
    CapacitorPlacementOptimizationSkill,
)
from mcp_server import tools

CIRCUIT_PATH = str(PROJECT_ROOT / "circuits" / "13Bus" / "IEEE13Nodeckt.dss")

UNDERVOLTAGE_DSS = """\
Clear
New Circuit.UV basekv=4.16 pu=1.0 phases=3 MVAsc3=2000 MVAsc1=2200
New Linecode.lc1 nphases=3 r1=0.4 x1=0.7 r0=1.2 x0=2.1 units=km normamps=400
New Line.l1 bus1=sourcebus bus2=b1 linecode=lc1 length=2.0
New Load.L1 bus1=b1.1.2.3 phases=3 conn=wye kv=4.16 kw=700 pf=0.9 model=1
Set VoltageBases=[4.16]
CalcVoltageBases
"""


@pytest.fixture
def k3_registry():
    registry = reset_registry()
    registry.register(CapacitorPlacementOptimizationSkill)
    yield registry
    # Restore: set to None so get_registry() repopulates on next call,
    # otherwise the global is left as an empty SkillRegistry and later
    # tests that rely on the production registry (e.g. der_hosting_capacity)
    # would fail to find their skills.
    import core.skills as skills_mod
    skills_mod._registry = None


def _load_solved(path: str) -> CircuitSession:
    session = CircuitSession()
    session.load_path(path)
    session.solve()
    return session


def _run_k3(session: CircuitSession, **params: Any) -> dict[str, Any]:
    return tools.run_skill(
        session,
        skill_id="capacitor_placement_optimization",
        params=params,
    )


class TestK3CapacitorPlacement:
    # --- Smoke test on the real IEEE-13 circuit ---

    def test_k3_handles_the_loaded_undervoltage_baseline(self, k3_registry):
        """K3 runs on IEEE-13 and reports the circuit's violations."""
        session = _load_solved(CIRCUIT_PATH)
        report = _run_k3(session, apply=False, max_banks=1, max_total_kvar=300.0)
        assert report["ok"] is True, report
        data = report["data"]
        assert data["applied"] is False
        assert data["before"]["violation_count"] > 0

    # --- Tests required by S16 item 7 ---

    def test_k3_recommends_placement_for_undervoltage(self, k3_registry, tmp_path):
        """K3 finds a capacitor placement that clears the undervoltage violation."""
        dss_path = tmp_path / "undervoltage.dss"
        dss_path.write_text(UNDERVOLTAGE_DSS, encoding="utf-8")
        session = _load_solved(str(dss_path))

        report = _run_k3(
            session,
            objective="both",
            max_total_kvar=900.0,
            max_banks=1,
            apply=False,
        )
        assert report["ok"] is True, report
        data = report["data"]
        assert data["verified"] is True
        assert data["applied"] is False
        assert data["before"]["violation_count"] > 0
        assert data["actions"], "should recommend at least one placement"
        assert data["recommendation"]

    def test_k3_determinism(self, k3_registry, tmp_path):
        """Two runs with the same params produce identical reports."""
        dss_path = tmp_path / "undervoltage.dss"
        dss_path.write_text(UNDERVOLTAGE_DSS, encoding="utf-8")
        session = _load_solved(str(dss_path))

        params = {"objective": "both", "max_total_kvar": 900.0, "max_banks": 1, "apply": False}
        report1 = _run_k3(session, **params)
        session.revert(session.checkpoint())
        report2 = _run_k3(session, **params)

        assert report1 == report2, "K3 must be deterministic"

    def test_k3_revert_when_apply_false(self, k3_registry, tmp_path):
        """When apply=false, the circuit is left unchanged."""
        dss_path = tmp_path / "undervoltage.dss"
        dss_path.write_text(UNDERVOLTAGE_DSS, encoding="utf-8")
        session = _load_solved(str(dss_path))

        before = session.get_compact_voltages().get("summary", {})
        report = _run_k3(
            session,
            objective="both",
            max_total_kvar=900.0,
            max_banks=1,
            apply=False,
        )
        assert report["ok"] is True
        after = session.get_compact_voltages().get("summary", {})
        assert before == after, "circuit must be unchanged after apply=false"

    def test_k3_no_new_overvoltage_when_applied(self, k3_registry, tmp_path):
        """When apply=true, the placement does not introduce new overvoltage."""
        dss_path = tmp_path / "undervoltage.dss"
        dss_path.write_text(UNDERVOLTAGE_DSS, encoding="utf-8")
        session = _load_solved(str(dss_path))

        token = session.checkpoint()
        try:
            report = _run_k3(
                session,
                objective="both",
                max_total_kvar=600.0,
                max_banks=1,
                apply=True,
            )
            assert report["ok"] is True
            assert report["data"]["verified"] is True
            assert report["data"]["applied"] is True
            data = session.get_data()
            violations = get_voltage_violations(data.buses)
            overvoltage = [
                v for v in violations if v["violation_type"] == "overvoltage"
            ]
            assert not overvoltage, (
                f"unexpected overvoltage violations: {overvoltage}"
            )
        finally:
            session.revert(token)

    def test_k3_applied_capacitors_are_enabled_and_update_voltages(self, k3_registry):
        """When apply=true, placed capacitors are enabled in OpenDSS and bus voltages improve immediately."""
        import opendssdirect as dss

        session = _load_solved(CIRCUIT_PATH)
        data_before = session.get_data()
        bus_611_before = next(b for b in data_before.buses if b.name == "611").voltage_pu_min

        token = session.checkpoint()
        try:
            report = _run_k3(
                session,
                objective="both",
                max_banks=1,
                max_total_kvar=600.0,
                candidate_buses=["611"],
                apply=True,
            )
            assert report["ok"] is True
            assert report["data"]["applied"] is True
            actions = report["data"]["actions"]
            assert actions, "should have placement actions"

            # Check that each placed capacitor exists and is ENABLED in OpenDSS
            for action in actions:
                elem_name = action.get("element") or "ai_cap_1"
                dss.Circuit.SetActiveElement(f"Capacitor.{elem_name}")
                assert dss.CktElement.Enabled() is True, f"Capacitor.{elem_name} should be enabled"

            # Check that live engine voltages are refreshed and improved
            session.refresh_snapshot()
            data_after = session.get_data()
            bus_611_after = next(b for b in data_after.buses if b.name == "611").voltage_pu_min
            assert bus_611_after > bus_611_before
        finally:
            session.revert(token)

    def test_k3_skill_not_a_top_level_tool(self):
        """The skill is reachable only through run_skill, never as a top-level tool."""
        from mcp_server.server import create_server
        import asyncio

        server = create_server()
        tool_names = {t.name for t in asyncio.run(server.list_tools())}
        assert "capacitor_placement_optimization" not in tool_names, (
            "capacitor_placement_optimization must not appear as a top-level tool name"
        )
        assert "run_skill" in tool_names, "run_skill gateway must exist"

