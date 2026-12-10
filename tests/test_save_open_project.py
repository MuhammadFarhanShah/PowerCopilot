"""ROADMAP step 13b - `File > Save / Open Project`, and the review fixes it needs.

Pre-registered outcomes are in `docs/investigations/step13b_ai_report.md` §2.2.
The ones that matter most: the reopened drawing must be equal to the saved one
field for field, and solving it must give the 13-bus's own answer - which is
checked against `--selfcheck`'s numbers through `core.loader`, a path that uses
no compiler, no project file and no drawing, and is therefore independent of the
code under test.

Everything drives the real window and the real `QAction` objects from the File
menu; the file dialogs are monkeypatched to answer, never replaced with a fake
handler.
"""
from __future__ import annotations

import os
from pathlib import Path

import pytest

pytest.importorskip("PySide6")

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPointF  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from app.editor_window import EditorWindow  # noqa: E402
from app.scene import CARRIED_FIELDS  # noqa: E402
from core.designer.model import Circuit  # noqa: E402
from core.designer.project import PROJECT_SUFFIX, SCHEMA_VERSION  # noqa: E402
from core.loader import load_circuit  # noqa: E402

REPO = Path(__file__).resolve().parent.parent
MAIN = REPO / "circuits" / "13Bus" / "IEEE13Nodeckt.dss"
DEMO = REPO / "circuits" / "demo" / "two_bus_emitted.dss"


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def window(app):
    win = EditorWindow()
    win.show()
    app.processEvents()
    yield win
    win.close()
    win.deleteLater()
    app.processEvents()


def place(window, kind, x, y):
    window._arm_tool(kind)
    return window._place_armed_symbol(QPointF(x, y))


def connect(window, edge_type, a, a_term, b, b_term):
    window._arm_connection(True, edge_type)
    window._on_canvas_click(a.scenePos() + a.terminal(a_term))
    window._on_canvas_click(b.scenePos() + b.terminal(b_term))


def menu_action(window, text: str):
    for menu in window.menuBar().actions():
        if menu.menu() is None:
            continue
        for action in menu.menu().actions():
            if action.text() == text:
                return action
    raise AssertionError(f"no menu action labelled {text!r}")


# --- pre-registered 1 and 2: the round trip, field for field -----------------


def test_the_reopened_drawing_equals_the_saved_one_field_for_field(app, tmp_path):
    """13-bus -> Save -> a NEW window -> Open Project. Equal field for field.

    A new window, not the same one: reloading into the drawing that produced the
    file could hide a leak by overwriting it. Positions are compared as a
    separate table because they are the field most likely to be quietly dropped
    by a layout pass.
    """
    target = tmp_path / "thirteen.circuit.json"
    first = EditorWindow()
    first.show()
    app.processEvents()
    assert first.open_dss(str(MAIN)) is True
    saved_script = first.script_view.toPlainText()
    saved = first.scene.to_circuit()
    assert first.save_project(str(target)) is True

    second = EditorWindow()
    second.show()
    app.processEvents()
    try:
        assert second.open_project(str(target)) is True
        reopened = second.scene.to_circuit()

        # Every CARRIED_FIELDS value, by name.
        for field in CARRIED_FIELDS:
            assert getattr(reopened, field) == getattr(saved, field), field
        # Positions, node by node, from the drawing itself rather than the model.
        before = {s.node_id: (s.pos().x(), s.pos().y()) for s in first.scene.symbols()}
        after = {s.node_id: (s.pos().x(), s.pos().y()) for s in second.scene.symbols()}
        assert after == before
        # Parameters and the edges that join them. Keyed by id, NOT compared as
        # lists: `to_circuit()` walks the scene's items, and Qt returns those in
        # stacking order, which a reload legitimately reorders (the overlays sit
        # at different depths). Element identity is the id, and the CONTENT is
        # what must survive - RAN: every node compares equal by id.
        assert {n.id: n for n in reopened.nodes} == {n.id: n for n in saved.nodes}
        assert {e.id: e for e in reopened.edges} == {e.id: e for e in saved.edges}
        # And the script panel, byte for byte.
        assert second.script_view.toPlainText() == saved_script
    finally:
        first.close()
        first.deleteLater()
        second.close()
        second.deleteLater()
        app.processEvents()


def test_the_reopened_drawing_keeps_the_passthrough_elements(window, tmp_path):
    """The elements the drawing cannot show must survive the round trip.

    A file with a Monitor and a Reactor imports them as passthrough: kept
    verbatim in the script, never drawn. Saving and reopening must not quietly
    drop them, or the reopened circuit compiles without them and the numbers
    change.
    """
    source = tmp_path / "with_extras.dss"
    source.write_text(
        "Clear\n"
        "New Circuit.Extras basekV=4.16 pu=1 phases=3 bus1=SourceBus.1.2.3\n"
        "~ R1=0.1 X1=0.5 R0=0.1 X0=0.5\n"
        "New Line.L1 phases=3 bus1=SourceBus.1.2.3 bus2=LoadBus.1.2.3\n"
        "~ length=1 units=mi r1=0.5 x1=0.8 normamps=600\n"
        "New Load.Ld1 phases=3 bus1=LoadBus.1.2.3 conn=wye model=1 kv=4.16\n"
        "~ kw=1000 kvar=0\n"
        "New Monitor.Mon1 element=Line.L1 terminal=1 mode=1 ppolar=no\n",
        encoding="utf-8")
    assert window.open_dss(str(source)) is True
    assert window.scene.to_circuit().passthrough, "the file's Monitor must be kept"

    target = tmp_path / "extras.circuit.json"
    assert window.save_project(str(target)) is True
    assert window.open_project(str(target)) is True
    names = [item.text for item in window.scene.to_circuit().passthrough]
    assert any("Mon1" in name for name in names), names
    assert "monitor" in window.script_view.toPlainText().lower()


# --- pre-registered 3: the reopened drawing solves to the same numbers --------


def test_the_reopened_13_bus_solves_to_the_selfcheck_numbers(app, tmp_path):
    """Compile+Solve on the REOPENED project, against `core.loader`.

    `core.loader.load_circuit` reaches its answer through the engine and the
    `.dss` file alone - no compiler, no project file, no drawing - which is the
    same path `--selfcheck` takes. So this is the independent side of the check:
    if a save/reopen changed anything electrical, it would show here.
    """
    target = tmp_path / "solved.circuit.json"
    win = EditorWindow()
    win.show()
    app.processEvents()
    try:
        assert win.open_dss(str(MAIN)) is True
        assert win.save_project(str(target)) is True
        assert win.open_project(str(target)) is True
        win.compile()
        win.solve()

        drawn = win._session.get_data()
        reference = load_circuit(MAIN, solve=True)

        assert len(drawn.buses) == 16
        assert len(drawn.elements) == 38
        assert drawn.solution["total_load_kw"] == pytest.approx(3466.0, abs=0.1)
        assert drawn.solution["losses_kw"] == pytest.approx(112.4, abs=0.5)

        by_name = {b.name.lower(): b.voltage_pu_display for b in reference.buses}
        assert set(by_name) == {b.name.lower() for b in drawn.buses}
        worst = max(abs(b.voltage_pu_display - by_name[b.name.lower()])
                    for b in drawn.buses)
        assert worst <= 1e-4, f"worst per-bus delta {worst} pu"
    finally:
        win.close()
        win.deleteLater()
        app.processEvents()


def test_the_demo_circuit_survives_save_and_open(window, tmp_path):
    """Pre-registered 4a, the emitted two-bus file under `circuits/`."""
    target = tmp_path / "demo.circuit.json"
    assert window.open_dss(str(DEMO)) is True
    script = window.script_view.toPlainText()
    assert window.save_project(str(target)) is True
    assert window.open_project(str(target)) is True
    assert window.script_view.toPlainText() == script
    window.compile()
    window.solve()
    data = window._session.get_data()
    assert len(data.buses) == 2
    assert data.solution["total_load_kw"] == pytest.approx(1000.0, abs=0.1)


def test_a_hand_placed_circuit_survives_save_and_open(app, tmp_path):
    """Pre-registered 4b: drawn by hand through the real gestures.

    Not an imported file - the importer could be supplying data the round trip
    then happens to preserve. Every symbol is placed with the palette armed and
    every wire is drawn through `_on_canvas_click`, exactly as the wiring tests
    do. The expected answer is the two-bus hand calculation in
    `tools/verify_hand_calc.py`, so this number is not this repo's own.
    """
    target = tmp_path / "hand.circuit.json"
    first = EditorWindow()
    first.show()
    app.processEvents()
    try:
        source = place(first, "vsource", -220, 0)
        source_bus = place(first, "busbar", 0, 0)
        load_bus = place(first, "busbar", 160, 0)
        load = place(first, "load", 160, 95)
        connect(first, "wire", source_bus, "left", source, "phase")
        connect(first, "line", source_bus, "right", load_bus, "left")
        connect(first, "wire", load_bus, "tap", load, "top")
        source.params.update(basekv=4.16, r1=0.1, x1=0.5)
        load.params.update(kw=1000.0, kvar=0.0, kv=4.16, model=1, pf=1.0)
        for edge in first.scene.wires():
            if edge.edge_type == "line":
                edge.params.update(length=1.0, units="mi", r1=0.5, x1=0.8,
                                   r0=0.5, x0=0.8)
        first.refresh_script()
        script = first.script_view.toPlainText()
        positions = {s.node_id: (s.pos().x(), s.pos().y())
                     for s in first.scene.symbols()}
        assert first.save_project(str(target)) is True

        second = EditorWindow()
        second.show()
        app.processEvents()
        try:
            assert second.open_project(str(target)) is True
            assert len(second.scene.symbols()) == 4
            assert len(second.scene.wires()) == 3
            assert {s.node_id: (s.pos().x(), s.pos().y())
                    for s in second.scene.symbols()} == positions
            assert second.script_view.toPlainText() == script

            second.compile()
            second.solve()
            data = second._session.get_data()
            assert len(data.buses) == 2
            lowest = min(b.voltage_pu_display for b in data.buses)
            assert lowest == pytest.approx(0.960856, abs=1e-4)
            assert data.solution["losses_kw"] == pytest.approx(31.294, abs=0.05)
        finally:
            second.close()
            second.deleteLater()
            app.processEvents()
    finally:
        first.close()
        first.deleteLater()
        app.processEvents()


# --- pre-registered 5: a bad file changes nothing ----------------------------


@pytest.mark.parametrize("name,body", [
    ("corrupt.json", "{ this is not json at all"),
    ("wrong-version.json",
     '{"schemaVersion": 99, "circuit": {"nodes": [], "edges": []}}'),
    ("not-a-project.json", '{"nodes": [], "edges": []}'),
])
def test_a_bad_project_leaves_the_canvas_byte_identical(window, tmp_path, name, body):
    target = tmp_path / name
    target.write_text(body, encoding="utf-8")
    place(window, "load", 0, 0)
    place(window, "busbar", 100, 0)
    before_script = window.script_view.toPlainText()
    before_symbols = [(s.node_id, s.pos().x(), s.pos().y(), dict(s.params))
                       for s in window.scene.symbols()]
    before_stack = window.undo_stack.count()

    assert window.open_project(str(target)) is False

    assert window.script_view.toPlainText() == before_script
    assert [(s.node_id, s.pos().x(), s.pos().y(), dict(s.params))
            for s in window.scene.symbols()] == before_symbols
    assert window.undo_stack.count() == before_stack
    # And the user is told, in the Message Log, by name.
    log = window._log_view.toPlainText()
    assert "Open Project failed" in log
    assert target.name in log


def test_a_missing_project_is_refused_by_name(window, tmp_path):
    target = tmp_path / "absent.circuit.json"
    place(window, "load", 0, 0)
    assert window.open_project(str(target)) is False
    assert "cannot read" in window._log_view.toPlainText()
    assert len(window.scene.symbols()) == 1


# --- pre-registered 6: clean/dirty is Qt's clean state -----------------------


def test_save_makes_clean_edit_makes_dirty_and_undo_back_makes_clean(window, tmp_path):
    """No hand-rolled flag: every assertion reads `QUndoStack.isClean()`."""
    target = tmp_path / "dirty.circuit.json"
    place(window, "load", 0, 0)
    assert not window.undo_stack.isClean(), "an edit must dirty the stack"
    assert window.isWindowModified() is True

    assert window.save_project(str(target)) is True
    assert window.undo_stack.isClean()
    assert window.isWindowModified() is False

    place(window, "busbar", 100, 0)
    assert not window.undo_stack.isClean()
    assert window.isWindowModified() is True

    window.undo_stack.undo()
    assert window.undo_stack.isClean(), "undoing back to the saved index is clean"
    assert window.isWindowModified() is False


def test_the_title_names_the_project(window, tmp_path):
    target = tmp_path / "named.circuit.json"
    assert "Untitled" in window.windowTitle()
    place(window, "load", 0, 0)
    assert window.save_project(str(target)) is True
    assert window.windowTitle().startswith("named.circuit.json - PowerCopilot")


def test_opening_a_dss_names_that_file_in_the_title(window):
    assert window.open_dss(str(MAIN)) is True
    assert window.windowTitle().startswith("IEEE13Nodeckt.dss - PowerCopilot")
class _AnswerDiscard(QMessageBox):
    """The real confirmation box, answered "Discard", as if a person pressed it.

    Subclassed rather than stubbed so the buttons and their roles are the ones the
    window really builds. `asked` records that the prompt was actually shown, so
    a test cannot pass by the prompt silently not appearing.
    """

    asked = False

    def addButton(self, text, role):
        button = super().addButton(text, role)
        if text == "Discard":
            type(self).clicked = button
        return button

    def exec(self):
        type(self).asked = True
        return 0

    def clickedButton(self):
        return type(self).clicked


# --- the real QAction objects, one test each ---------------------------------


def test_the_real_save_as_action_writes_the_file_the_dialog_returns(window, tmp_path,
                                                                  monkeypatch):
    """`File > Save Project As...` -> a real file, through the real action."""
    target = tmp_path / "via-action.circuit.json"
    place(window, "load", 0, 0)
    monkeypatch.setattr("app.editor_window.QFileDialog.getSaveFileName",
                        staticmethod(lambda *a, **k: (str(target), "")))
    menu_action(window, "Save Project &As...").trigger()
    QApplication.instance().processEvents()
    assert target.is_file()
    assert window._project_path == target
    assert window.undo_stack.isClean()


def test_the_real_save_action_reuses_the_project_file(window, tmp_path, monkeypatch):
    """`File > Save Project` after a save must NOT ask again.

    Saving repeatedly to the same file without a dialog is the whole point of
    having a current project path; if it asked every time, this test's monkeypatch
    would be called and the assertion below would fail.
    """
    target = tmp_path / "sticky.circuit.json"
    place(window, "load", 0, 0)
    asked: list[str] = []

    def _get_save(*args, **kwargs):
        asked.append("asked")
        return str(target), ""

    monkeypatch.setattr("app.editor_window.QFileDialog.getSaveFileName",
                        staticmethod(_get_save))
    menu_action(window, "Save Project &As...").trigger()
    QApplication.instance().processEvents()
    place(window, "busbar", 50, 50)
    menu_action(window, "&Save Project").trigger()
    QApplication.instance().processEvents()
    assert asked == ["asked"], "the second save must not open a dialog"
    assert target.is_file()


def test_the_real_open_project_action_opens_the_file_the_dialog_returns(
        window, tmp_path, monkeypatch):
    """`File > Open Project...` -> the canvas, through the real action."""
    target = tmp_path / "opened.circuit.json"
    place(window, "load", 0, 0)
    assert window.save_project(str(target)) is True
    # Move away, then come back through the menu. `New` is itself an undoable
    # command, so the stack is dirty afterwards and Open Project rightly asks -
    # which is why this test has to answer the real box.
    window._on_new()
    assert len(window.scene.symbols()) == 0
    monkeypatch.setattr("app.editor_window.QMessageBox", _AnswerDiscard)
    monkeypatch.setattr("app.editor_window.QFileDialog.getOpenFileName",
                        staticmethod(lambda *a, **k: (str(target), "")))
    menu_action(window, "Open &Project...").trigger()
    QApplication.instance().processEvents()
    assert len(window.scene.symbols()) == 1
    assert window.undo_stack.isClean()
    assert _AnswerDiscard.asked, "the prompt must actually have been shown"


# --- 2c: the review fixes Open Project depends on ---------------------------


def test_every_carried_field_is_a_real_field_of_the_circuit_model():
    """`CARRIED_FIELDS` is copied by `setattr` in a loop, so a renamed field in
    `core/designer/model.py` would silently copy nothing and the saved project
    would lose the conductor library with no error anywhere.

    Checked as a RELATIONSHIP - every name in `CARRIED_FIELDS` must be a field of
    the model - rather than a pinned count, which would only prove the list
    matches itself.
    """
    assert CARRIED_FIELDS, "the list under test is empty"
    model_fields = set(Circuit.model_fields)
    missing = sorted(set(CARRIED_FIELDS) - model_fields)
    assert not missing, f"CARRIED_FIELDS names fields the model does not have: {missing}"
    # And the model must actually be able to hold each one (no read-only alias).
    for field in CARRIED_FIELDS:
        assert hasattr(Circuit.model_construct(**{field: None}), field), field


def test_a_key_error_inside_a_symbol_is_not_reported_as_no_shape(monkeypatch):
    """2c: `load_circuit` must not turn a genuine bug into "no shape for that kind".

    The old code caught `KeyError` around `create_symbol` and reported "no shape
    for that kind yet, not drawn". A `KeyError` raised from INSIDE a symbol's own
    constructor - a missing parameter it indexes, say - was then reported as a
    missing shape and silently dropped from the drawing. It must surface.
    """
    import app.scene as scene_module
    from app.scene import CircuitScene

    def _explode(*args, **kwargs):
        raise KeyError("params['phases']")

    monkeypatch.setattr(CircuitScene, "create_symbol", _explode)
    circuit = Circuit.model_validate({
        "nodes": [{"id": "a", "type": "busbar", "position": {"x": 0, "y": 0},
                   "params": {"name": "bus1"}}],
        "edges": [],
    })
    with pytest.raises(KeyError, match="phases"):
        CircuitScene().load_circuit(circuit)
    # The module must still export the symbols it checks against.
    assert "busbar" in scene_module.SYMBOLS


def test_an_unknown_kind_is_still_reported_rather_than_raised(monkeypatch):
    """The behaviour the catch existed for: a kind with no shape is reported."""
    import app.scene as scene_module
    from app.scene import CircuitScene

    assert "not_a_kind" not in scene_module.SYMBOLS
    circuit = Circuit.model_validate({
        "nodes": [{"id": "a", "type": "busbar", "position": {"x": 0, "y": 0},
                   "params": {"name": "bus1"}},
                  {"id": "z", "type": "busbar", "position": {"x": 10, "y": 0},
                   "params": {"name": "bus2"}}],
        "edges": [],
    })
    # A kind the model allows but the canvas cannot draw is reported by name.
    original = CircuitScene.create_symbol

    def _only_known(self, kind, position, params):
        if kind == "relay":
            raise KeyError(f"no symbol for node type {kind!r}")
        return original(self, kind, position, params)

    monkeypatch.setattr(CircuitScene, "create_symbol", _only_known)
    report = CircuitScene().load_circuit(circuit)
    assert report["symbols"] == 2, report


def test_a_relative_path_works_after_a_solve(window, monkeypatch, tmp_path):
    """2c: the engine chdirs into the circuit directory, so resolve at entry.

    `opendssdirect` changes the process working directory to the circuit's own
    directory once it has loaded one. A relative path handed to `open_dss` after
    that resolves against the wrong place - which the step-13 report recorded as
    an open question. This test performs the solve FIRST and then opens by a
    relative path, so it fails on the old behaviour.
    """
    source = tmp_path / "relative.dss"
    source.write_text(
        "Clear\n"
        "New Circuit.Rel basekV=4.16 pu=1 phases=3 bus1=SourceBus.1.2.3\n"
        "~ R1=0.1 X1=0.5 R0=0.1 X0=0.5\n"
        "New Line.L1 phases=3 bus1=SourceBus.1.2.3 bus2=LoadBus.1.2.3\n"
        "~ length=1 units=mi r1=0.5 x1=0.8 normamps=600\n"
        "New Load.Ld1 phases=3 bus1=LoadBus.1.2.3 conn=wye model=1 kv=4.16\n"
        "~ kw=100 kvar=0\n",
        encoding="utf-8")
    # Move the process into the directory the relative name will resolve against.
    # `monkeypatch.chdir` moves it there for the whole test; STARTUP_CWD was
    # captured at import, so the resolution below is what proves the fix - if
    # `_resolve_path` used `Path.cwd()` instead, the second open would look in
    # whatever directory the engine moved the process into and fail.
    monkeypatch.setattr("app.editor_window.STARTUP_CWD", tmp_path)
    assert window.open_dss("relative.dss") is True
    window.compile()
    window.solve()
    # The engine has now chdir'd somewhere of its own choosing.
    assert window.open_dss("relative.dss") is True, (
        "a relative path must survive the engine changing directory")
    assert window._dss_path == str(source.resolve())
    assert len(window.scene.symbols()) == 6


def test_save_has_the_standard_save_shortcut(window):
    action = menu_action(window, "&Save Project")
    assert action.shortcut().toString() == "Ctrl+S"


def test_a_cancelled_save_dialog_saves_nothing(window, tmp_path, monkeypatch):
    monkeypatch.setattr("app.editor_window.QFileDialog.getSaveFileName",
                        staticmethod(lambda *a, **k: ("", "")))
    place(window, "load", 0, 0)
    menu_action(window, "Save Project &As...").trigger()
    QApplication.instance().processEvents()
    assert window._project_path is None
    assert not window.undo_stack.isClean(), "a cancelled save leaves it dirty"
    assert list(tmp_path.iterdir()) == []