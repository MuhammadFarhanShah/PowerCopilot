"""An AI-placed shunt is drawn at the bus's REAL kV, never the 12.47 default.

The defect this pins: `add_capacitor` / `add_reactor` create the element in the
engine at the bus's real kV (bus 671 of IEEE-13 is 4.16 kV line-to-line), but the
change record the dock keeps for those tools carries no `kv`. The adopt path
(`_adopt_capacitor_change` / `_adopt_reactor_change`) therefore let
`create_symbol(origin="place")` fill the capacitor/reactor `kv` place-default of
12.47 - so the canvas showed, and Compile sent, the wrong kV.

The fix (`EditorWindow._ai_shunt_kv`) reads the real kV back from the engine -
the one place `create_capacitor` / `ensure_reactor` wrote it - and passes it
explicitly into the symbol params, so place-fill can never override it.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from app.editor_window import EditorWindow  # noqa: E402

THIRTEEN_BUS = "13Bus/IEEE13Nodeckt.dss"


@pytest.fixture(scope="module")
def app():
    instance = QApplication.instance() or QApplication([])
    yield instance
    instance.processEvents()


@pytest.fixture
def window(app, monkeypatch, tmp_path):
    monkeypatch.setenv("CIRCUIT_ALLOWED_ROOT", str(tmp_path))
    win = EditorWindow()
    win.show()
    app.processEvents()
    yield win
    win.close()
    win.deleteLater()
    app.processEvents()


@pytest.fixture
def drawn_13_bus(window, app):
    assert window.open_dss(str(PROJECT_ROOT / "circuits" / THIRTEEN_BUS))
    window.refresh_script()
    app.processEvents()
    return window


def _capacitor(window, name):
    return next(s for s in window.scene.symbols()
                if s.kind == "capacitor"
                and str(s.params.get("name") or "") == name)


def _reactor(window, name):
    return next(s for s in window.scene.symbols()
                if s.kind == "reactor"
                and str(s.params.get("name") or "") == name)


def test_an_added_capacitor_is_drawn_at_the_bus_kv_not_the_1247_default(
        drawn_13_bus, app):
    from mcp_server import tools
    from app.ai_dock import extract_tool_change

    window = drawn_13_bus
    session = window._ensure_session()
    if not session.is_loaded:
        window.compile()
    session.solve()

    # The REAL add_capacitor tool: it creates Capacitor.ai_cap_1 at bus 671's
    # 4.16 kV and returns a delta with no kV on it.
    res = tools.add_capacitor(session, "671", 300.0)
    assert res["ok"] is True

    # The record the dock actually keeps for this tool - it carries NO kv, so
    # the adopt path cannot take the value from here.
    change = extract_tool_change(
        "add_capacitor", {"bus": "671", "kvar": 300.0}, res["data"])
    assert change["type"] == "capacitor" and change["action"] == "add"
    assert "kv" not in change, "the tool's change record carries no kV"

    dock = window._docks["ai"]
    dock._on_tool_executed(
        "add_capacitor", {"bus": "671", "kvar": 300.0}, res, "ok")
    window._on_ai_circuit_state_changed("add_capacitor")
    app.processEvents()

    cap = _capacitor(window, change["element"])
    assert cap.params.get("kv") == pytest.approx(4.16, abs=0.01), (
        "the drawn capacitor must carry the bus kV, not the 12.47 place default")

    # Compiling the canvas sends that same kV to the engine.
    line = next(ln for ln in window.script_view.toPlainText().lower().splitlines()
                if f"new capacitor.{change['element']}" in ln)
    assert "kv=4.16" in line
    assert window._ai_changed_engine is False
    window.compile()
    window.solve(quiet=True)
    compiled_cap = next(
        item for item in session.list_capacitors()
        if item["name"] == change["element"]
    )
    assert compiled_cap["kv"] == pytest.approx(4.16, abs=0.01)
    assert compiled_cap["kvar"] == pytest.approx(300.0)


def test_an_added_reactor_is_drawn_at_the_bus_kv_not_the_1247_default(
        drawn_13_bus, app):
    """add_reactor shares the adopt path, so it gets the same real-kV fix."""
    from mcp_server import tools
    from app.ai_dock import extract_tool_change

    window = drawn_13_bus
    session = window._ensure_session()
    if not session.is_loaded:
        window.compile()
    # Freeze regulators so tap changes do not interfere with the placement.
    session.freeze_regulator_control()
    session.solve()

    res = tools.add_reactor(session, "671", 200.0)
    assert res["ok"] is True

    change = extract_tool_change(
        "add_reactor", {"bus": "671", "kvar": 200.0}, res["data"])
    assert change["type"] == "reactor" and change["action"] == "add"
    assert "kv" not in change, "the tool's change record carries no kV"

    dock = window._docks["ai"]
    dock._on_tool_executed(
        "add_reactor", {"bus": "671", "kvar": 200.0}, res, "ok")
    window._on_ai_circuit_state_changed("add_reactor")
    app.processEvents()

    rct = _reactor(window, change["element"])
    assert rct.params.get("kv") == pytest.approx(4.16, abs=0.01), (
        "the drawn reactor must carry the bus kV, not the 12.47 place default")

    line = next(ln for ln in window.script_view.toPlainText().lower().splitlines()
                if f"new reactor.{change['element']}" in ln)
    assert "kv=4.16" in line
    assert window._ai_changed_engine is False
    window.compile()
    window.solve(quiet=True)
    compiled_reactor = next(
        item for item in session.list_reactors()
        if item["name"] == change["element"]
    )
    assert compiled_reactor["kv"] == pytest.approx(4.16, abs=0.01)
    assert compiled_reactor["kvar"] == pytest.approx(200.0)
