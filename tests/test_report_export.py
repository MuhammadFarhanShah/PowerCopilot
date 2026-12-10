"""S22: export AI reports from the GUI (no LLM).

The three export functions are pure string transforms, so the
escaping and round-trip checks run without Qt. The empty-state
checks build the real EditorWindow offscreen, because "disabled
when there is nothing to export" is a property of the menu, not of
the transforms.
"""
from __future__ import annotations

import csv
import json
import os

import pytest

pytest.importorskip("PySide6")

from PySide6.QtWidgets import QApplication  # noqa: E402

from app.editor_window import EditorWindow  # noqa: E402
from core.qsts_store import QstsResultStore  # noqa: E402
from core.report_export import (  # noqa: E402
    qsts_to_csv,
    skill_report_to_html,
    skill_report_to_json,
)
from core.skills.base import SkillReport  # noqa: E402


@pytest.fixture(scope="module")
def app():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    instance = QApplication.instance() or QApplication([])
    yield instance
    instance.processEvents()


def _report() -> SkillReport:
    return SkillReport(
        steps=["checked bus 611", "trialed tap change"],
        before={"min_pu": 0.94, "violations": 2},
        after={"min_pu": 0.97, "violations": 0},
        actions=[{"kind": "tap", "element": "reg1", "tap": 1}],
        verified=True,
        applied=False,
        recommendation="Raise the regulator tap by 1.",
        next_skill="voltage_violation_analysis",
    )


def test_html_escapes_angle_brackets_ampersand_and_quotes():
    report = SkillReport(
        steps=["<b>bold</b> step"],
        before={"note": "a & b < c"},
        after={"note": 'he said "ok" & <left>'},
        actions=[{"what": "<script>alert('x')</script>"}],
        recommendation="<img src=\"x\">&'",
    )
    text = skill_report_to_html(report)
    # no raw markup survives...
    assert "<script>alert" not in text
    assert "<img" not in text
    assert "<b>bold</b>" not in text
    # ...every one of the three dangerous characters is escaped
    assert "&lt;b&gt;bold&lt;/b&gt;" in text
    assert "a &amp; b &lt; c" in text
    assert "&quot;ok&quot;" in text
    assert "&#x27;" in text  # the single quote


def test_html_is_one_self_contained_file():
    text = skill_report_to_html(_report())
    assert text.startswith("<!DOCTYPE html>")
    assert "<style>" in text and "</style>" in text
    assert "<link" not in text
    assert "http://" not in text and "https://" not in text
    assert "<script" not in text
    # the whole report is in the file
    assert "Raise the regulator tap by 1." in text
    assert "voltage_violation_analysis" in text
    assert "trialed tap change" in text


def test_json_round_trips_a_skill_report():
    data = json.loads(skill_report_to_json(_report()))
    assert data["steps"] == ["checked bus 611", "trialed tap change"]
    assert data["before"] == {"min_pu": 0.94, "violations": 2}
    assert data["after"] == {"min_pu": 0.97, "violations": 0}
    assert data["actions"] == [{"kind": "tap", "element": "reg1", "tap": 1}]
    assert data["verified"] is True
    assert data["applied"] is False
    assert data["recommendation"] == "Raise the regulator tap by 1."
    assert data["next_skill"] == "voltage_violation_analysis"


def test_json_accepts_the_dict_the_dock_keeps():
    payload = {"steps": [], "recommendation": "study done"}
    assert json.loads(skill_report_to_json(payload)) == payload


def _qsts_store() -> QstsResultStore:
    store = QstsResultStore()
    store.store(
        {
            "ok": True,
            "data": {
                "time": [0.0, 1.0],
                "totals": {"kw": [100.0, 150.0], "lossKw": [1.5, 2.0]},
                "bus_voltages": {"b2": [1.0, 0.99], "b1": [1.0, 1.01]},
            },
        },
        params={"profile": "default"},
    )
    return store


def test_qsts_csv_rows_and_columns():
    text = qsts_to_csv(_qsts_store())
    rows = list(csv.reader(text.strip().splitlines()))
    # bus columns are sorted, so the header is deterministic
    assert rows[0] == ["hour", "total_kw", "loss_kw", "b1", "b2"]
    assert rows[1] == ["0.0", "100.0", "1.5", "1.0", "1.0"]
    assert rows[2] == ["1.0", "150.0", "2.0", "1.01", "0.99"]


def test_qsts_csv_rejects_an_empty_store():
    with pytest.raises(ValueError):
        qsts_to_csv(QstsResultStore())


def test_export_actions_disabled_until_something_runs(app):
    win = EditorWindow()
    try:
        assert not win._export_report_html_action.isEnabled()
        assert not win._export_report_json_action.isEnabled()
        assert not win._export_qsts_action.isEnabled()
    finally:
        win.close()
        win.deleteLater()
        app.processEvents()


def test_a_finished_skill_run_enables_the_report_exports(app):
    win = EditorWindow()
    try:
        dock = win._docks["ai"]
        dock._on_tool_executed(
            "run_skill",
            {"skill_id": "voltage_violation_analysis"},
            {"ok": True,
             "data": {"steps": [], "recommendation": "done"}},
            "ok",
        )
        app.processEvents()
        assert dock.last_skill_report == {
            "steps": [], "recommendation": "done"}
        assert win._export_report_html_action.isEnabled()
        assert win._export_report_json_action.isEnabled()
        # no QSTS result was stored by that run, so the CSV entry
        # stays disabled: each entry answers to its own data.
        assert not win._export_qsts_action.isEnabled()

        win._session.qsts_store.store({"ok": True, "data": {}}, params={})
        dock.skill_report_stored.emit()
        app.processEvents()
        assert win._export_qsts_action.isEnabled()
    finally:
        win.close()
        win.deleteLater()
        app.processEvents()
