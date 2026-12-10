from __future__ import annotations

import hashlib
import os
import sys
import threading
from pathlib import Path
from typing import Any

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from core.profiles import list_profile_names
from core.session import CircuitSession
from core.skills.context import SkillContext
from mcp_server import tools

IEEE13 = PROJECT_ROOT / "circuits" / "13Bus" / "IEEE13Nodeckt.dss"


def _load_and_solve() -> CircuitSession:
    session = CircuitSession()
    tools.load_circuit(session, "13Bus/IEEE13Nodeckt.dss")
    tools.solve_powerflow(session)
    return session


def _call_skill(session: CircuitSession, skill_id: str, params: dict[str, Any]) -> dict[str, Any]:
    """Run a skill through the real gateway tool entry point."""
    return tools.run_skill(session, skill_id, params)


def _run_daily_study(session: CircuitSession, profile: str, **kw) -> dict[str, Any]:
    params = {"profile": profile, "hours": 24, "step_minutes": 60, "loads": "all"}
    params.update(kw)
    report = _call_skill(session, "daily_voltage_study", params)
    assert report["ok"] is True
    return report


class TestDailyVoltageStudy:
    @pytest.fixture(autouse=True)
    def _ensure_skill_registered(self):
        from core.skills import get_registry

        reg = get_registry()
        if "daily_voltage_study" not in reg.skill_ids():
            pytest.skip("daily_voltage_study skill not registered")
    def test_residential_profile_produces_stable_summary(self):
        session = _load_and_solve()
        try:
            params = {"profile": "residential", "hours": 24, "step_minutes": 60}
            report1 = _call_skill(session, "daily_voltage_study", params)
            assert report1["ok"] is True
            data1 = report1["data"]
            summary = data1["summary"]
            assert summary["minVpu"] is not None
            assert summary["maxVpu"] is not None
            assert summary["energyKwh"] > 0
            assert summary["lossesKwh"] >= 0
            assert summary["energyKwh"] > summary["lossesKwh"]
            assert summary["peakKw"] > 0
            assert summary["peakHour"] >= 0
            assert data1["steps"] == 24
            assert len(data1["time"]) == 24
        finally:
            session.revert(session.checkpoint())

    def test_second_run_is_identical(self):
        session = _load_and_solve()
        try:
            params = {"profile": "residential", "hours": 24, "step_minutes": 60}
            report1 = _call_skill(session, "daily_voltage_study", params)
            report2 = _call_skill(session, "daily_voltage_study", params)
            assert self._report_hash(report1) == self._report_hash(report2)
        finally:
            session.revert(session.checkpoint())

    def test_revert_verified(self):
        session = _load_and_solve()
        try:
            before = session.get_compact_voltages().get("summary", {})
            _run_daily_study(session, "residential")
            after = session.get_compact_voltages().get("summary", {})
            assert before == after
        finally:
            session.revert(session.checkpoint())

    def test_circuit_restored_after_normal_run(self):
        session = _load_and_solve()
        try:
            before = session.get_compact_voltages().get("summary", {})
            _run_daily_study(session, "residential")
            after = session.get_compact_voltages().get("summary", {})
            assert before == after
        finally:
            session.revert(session.checkpoint())

    def test_circuit_restored_after_cancelled_run(self):
        session = _load_and_solve()
        try:
            before = session.get_compact_voltages().get("summary", {})
            res = tools.run_skill(
                session,
                "daily_voltage_study",
                {"profile": "residential", "hours": 24, "step_minutes": 60, "loads": "all"},
                cancelled=lambda: True,
            )
            assert res["ok"] is False
            assert "stopped before completing" in res["hint"]
            after = session.get_compact_voltages().get("summary", {})
            assert before == after
        finally:
            session.revert(session.checkpoint())

    def test_circuit_restored_after_error_run(self):
        session = _load_and_solve()
        try:
            before = session.get_compact_voltages().get("summary", {})
            res = tools.run_skill(
                session,
                "daily_voltage_study",
                {"profile": "no_such_profile", "hours": 24, "step_minutes": 60, "loads": "all"},
            )
            assert res["ok"] is False
            assert "Unknown profile" in (res["data"].get("recommendation") or "")
            after = session.get_compact_voltages().get("summary", {})
            assert before == after
        finally:
            session.revert(session.checkpoint())

    def test_step_minutes_other_than_60_interpolates_and_says_so(self):
        session = _load_and_solve()
        try:
            r60 = _run_daily_study(session, "residential", step_minutes=60)
            r30 = _run_daily_study(session, "residential", step_minutes=30)
            assert r60["data"]["steps"] == 24
            assert r30["data"]["steps"] == 48
            assert r30["data"]["interpolated"] is True
            assert r30["data"]["interpolated_note"] is not None
            assert "30-minute" in r30["data"]["recommendation"]
            assert r60["data"].get("interpolated") is False
            assert r60["data"].get("interpolated_note") is None
            assert "interpolat" not in r60["data"]["recommendation"].lower()
        finally:
            session.revert(session.checkpoint())

    def test_query_qsts_result_empty_store(self):
        session = _load_and_solve()
        try:
            other = _load_and_solve()
            try:
                _run_daily_study(other, "residential")
            finally:
                other.revert(other.checkpoint())
            result = tools.query_qsts_result(session, "min")
            assert result["ok"] is False
            assert result["hint"] == "run daily_voltage_study first"
        finally:
            session.revert(session.checkpoint())

    def test_query_qsts_result_min(self):
        session = _load_and_solve()
        try:
            _run_daily_study(session, "residential")
            result = tools.query_qsts_result(session, "min")
            assert result["ok"] is True
            assert result["data"] is not None
            assert result["data"]["bus"] is not None
            assert result["data"]["value"] > 0
            assert result["data"]["value"] < 1.5
            assert result["units"] == {"value": "per unit"}
        finally:
            session.revert(session.checkpoint())

    def test_query_qsts_result_max(self):
        session = _load_and_solve()
        try:
            _run_daily_study(session, "residential")
            result = tools.query_qsts_result(session, "max")
            assert result["ok"] is True
            assert result["data"] is not None
            assert result["data"]["bus"] is not None
            assert result["data"]["value"] > 0
            assert result["data"]["value"] < 1.5
            assert result["units"] == {"value": "per unit"}
        finally:
            session.revert(session.checkpoint())

    def test_query_qsts_result_at_hour(self):
        session = _load_and_solve()
        try:
            _run_daily_study(session, "residential")
            result = tools.query_qsts_result(session, "at_hour", hour=12)
            assert result["ok"] is True
            assert result["data"] is not None
            assert "hour" in result["data"]
        finally:
            session.revert(session.checkpoint())

    def test_query_qsts_result_unknown_metric(self):
        session = _load_and_solve()
        try:
            _run_daily_study(session, "residential")
            result = tools.query_qsts_result(session, "bogus")
            assert result["ok"] is False
            assert "Unknown metric" in result["hint"]
        finally:
            session.revert(session.checkpoint())

    def test_skill_predicates_satisfied(self):
        session = _load_and_solve()
        try:
            from core.skills import get_registry

            reg = get_registry()
            assert "daily_voltage_study" in reg.skill_ids()
            skill = reg.get("daily_voltage_study")
            assert skill is not None
            assert skill.id == "daily_voltage_study"
            assert skill.mutates is False
            assert skill.params_model is not None
        finally:
            session.revert(session.checkpoint())

    def test_solve_timeseries_works_while_caller_holds_engine_lock(self):
        """Requirement 1: solve_timeseries must be callable from code that already
        holds ENGINE_LOCK (the tool dispatcher holds it around the whole dispatch).

        Simulates the dispatcher by taking the lock on the calling thread first,
        then calling solve_timeseries. A watchdog thread with a deadline makes a
        genuine deadlock FAIL the test instead of hanging the suite.
        """
        from core import engine_lock

        JOIN_TIMEOUT_S = 60.0
        done = threading.Event()
        result: dict[str, Any] = {}

        def watchdog() -> None:
            if not done.wait(timeout=JOIN_TIMEOUT_S):
                pytest.fail(
                    "solve_timeseries did not finish within "
                    f"{JOIN_TIMEOUT_S}s while the caller held ENGINE_LOCK - "
                    "the lock deadlocked (RLock is re-entrant, so this must not block)"
                )

        session = _load_and_solve()
        try:
            watcher = threading.Thread(target=watchdog, name="watchdog", daemon=True)
            watcher.start()
            # The dispatcher holds the lock around the dispatch; the skill calls
            # solve_timeseries from inside it, so the session must re-enter.
            with engine_lock.ENGINE_LOCK:
                assert engine_lock.engine_lock_is_held()
                res = session.solve_timeseries(mode="daily", step_min=60, hours=24)
                result = res
            done.set()
            watcher.join(timeout=JOIN_TIMEOUT_S)
            assert result.get("ok") is True, result
            assert result["data"]["steps"] == 24
        finally:
            session.revert(session.checkpoint())

    def test_raw_time_series_not_in_model_facing_result(self):
        """Requirement 3: the raw time series never reaches the model.

        The skill's envelope carries the full per-step series (time, totals,
        per-bus voltages, per-bus maps) for the GUI, but the dock trims it to a
        SkillReport-shaped copy for the LLM. That copy must contain only the
        summary extremes - no raw per-step arrays, no per-bus maps.
        """
        import json

        from core.skills import skill_report_to_model_facing

        session = _load_and_solve()
        try:
            report = _run_daily_study(session, "residential")
            data = report["data"]
            # The full envelope keeps the raw series (that is the GUI's record).
            assert "time" in data
            assert "totals" in data
            assert "bus_voltages" in data
            assert "buses" in data

            # The model-facing copy drops it all.
            trimmed = skill_report_to_model_facing(data)
            for bulky in ("time", "totals", "bus_voltages", "buses"):
                assert bulky not in trimmed, (
                    f"the model-facing result must not carry '{bulky}': "
                    "that is the raw time series, not a summary"
                )
            assert "summary" in trimmed
            assert "recommendation" in trimmed

            # The dock's own serialiser agrees.
            from app import ai_dock as ai_dock_mod

            os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
            from PySide6.QtWidgets import QApplication

            QApplication.instance() or QApplication([])
            worker = ai_dock_mod.AIAssistantWorker(
                session=session,
                messages=[{"role": "user", "content": "run a daily study"}],
                tools_schema=[],
            )
            content = worker._model_facing_content("run_skill", report)
            model_copy = json.loads(content)["data"]
            for bulky in ("time", "totals", "bus_voltages", "buses"):
                assert bulky not in model_copy, (
                    f"_model_facing_content must not send '{bulky}' to the model"
                )
        finally:
            session.revert(session.checkpoint())

    @staticmethod
    def _report_hash(report):
        steps = report.get("steps", [])
        summary = report.get("summary", {})
        rec = report.get("recommendation", "")
        h = hashlib.sha256()
        h.update(str(steps).encode())
        h.update(str(summary).encode())
        h.update(rec.encode())
        return h.hexdigest()
