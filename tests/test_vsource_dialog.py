"""Piece 6 - the Vsource dialog.

The exit check these tests pin: double-click Vsource opens modal tabs;
OK pushes ONE SetParam macro for the changed keys; Cancel discards.
"""
from __future__ import annotations

import copy

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QPointF  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from app.editor_window import EditorWindow  # noqa: E402


@pytest.fixture(scope="module")
def app():
    import os
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    instance = QApplication.instance() or QApplication([])
    yield instance
    instance.processEvents()


@pytest.fixture
def window(app):
    win = EditorWindow()
    win.show()
    app.processEvents()
    yield win
    win.close()
    app.processEvents()


def _open(window, app):
    """Place a vsource and double-click it open, through the real handler."""
    item = window.scene.add_symbol("vsource", QPointF(0, 0))
    app.processEvents()
    window._on_item_double_clicked(item)
    app.processEvents()
    return item, window._vsource_dialog


# --- the door: double-click ----------------------------------------------------


def test_double_click_opens_the_modal_tabs_not_the_plain_properties(window, app):
    item, dialog = _open(window, app)
    try:
        assert dialog.isVisible(), "the vsource dialog did not open"
        assert dialog.isModal(), "the vsource dialog is not modal"
        tabs = [dialog._tabs.tabText(i) for i in range(dialog._tabs.count())]
        assert tabs == ["General", "Source"]
        assert not window._properties_dialog.isVisible(), (
            "the plain properties window opened for a vsource as well")
        assert "vsource" in dialog.windowTitle().lower()

        # ID is editable; Bus 1 is derived (read-only)
        name = dialog.field_widget("name")
        assert name.isEnabled() and name.text() == item.params["name"]
        bus1 = dialog.field_widget("bus1")
        assert bus1 is not None and not bus1.isEnabled()
    finally:
        dialog.reject()


# --- OK and Cancel -------------------------------------------------------------


def test_ok_pushes_exactly_one_undo_macro_and_undo_restores_everything(window,
                                                                       app):
    item, dialog = _open(window, app)
    original = copy.deepcopy(item.params)
    before = window.undo_stack.count()
    try:
        # Edits in two tabs: both must land in ONE macro.
        dialog.set_field("name", "SRC_A")
        dialog.set_field("basekv", 138.0)
        dialog.set_field("pu", 1.02)
        dialog.accept()
        app.processEvents()

        assert window.undo_stack.count() == before + 1, (
            "OK did not push exactly one macro")
        assert item.params["name"] == "SRC_A"
        assert item.params["basekv"] == pytest.approx(138.0)
        assert item.params["pu"] == pytest.approx(1.02)
        # Untouched structure stays untouched.
        assert item.params["phases"] == original["phases"]
        assert item.params["angle"] == original["angle"]

        window.undo_stack.undo()
        app.processEvents()
        assert item.params == original, (
            "one undo did not restore the element exactly")
    finally:
        dialog.reject()


# --- one short-circuit spec at a time ------------------------------------------


def _reopen(window, app, item):
    """Rebind the dialog to `item` after its params were rewritten by a test."""
    window._on_item_double_clicked(item)
    app.processEvents()
    return window._vsource_dialog


def test_only_the_chosen_short_circuit_spec_is_shown(window, app):
    """An MVA-spec source shows mvasc fields only; an impedance-spec source
    shows r1/x1 fields only. The hidden set's widgets are not built at all."""
    item, dialog = _open(window, app)
    try:
        assert dialog.field_widget("spec") is not None
        assert dialog.field_widget("mvasc3") is not None
        assert dialog.field_widget("mvasc1") is not None
        assert dialog.field_widget("r1") is None, "an MVA-spec source showed R1"
        assert dialog.field_widget("x1") is None, "an MVA-spec source showed X1"
        dialog.reject()
        app.processEvents()

        # An impedance-spec source: only r1/x1/r0/x0 in the params.
        for key in ("mvasc3", "mvasc1"):
            item.params.pop(key, None)
        item.params.update({"r1": 0.1, "x1": 0.5})
        dialog = _reopen(window, app, item)
        assert dialog.field_widget("r1") is not None
        assert dialog.field_widget("x1") is not None
        assert dialog.field_widget("mvasc3") is None, (
            "an impedance-spec source showed MVAsc3")
        assert dialog.field_widget("mvasc1") is None, (
            "an impedance-spec source showed MVAsc1")
    finally:
        dialog.reject()


def test_switching_the_spec_is_one_macro_and_undo_restores_the_old_keys(window,
                                                                       app):
    """Switching Specify-by removes the other set's keys; OK lands as ONE
    macro and one undo puts the removed keys back exactly."""
    item, dialog = _open(window, app)
    original = copy.deepcopy(item.params)
    before = window.undo_stack.count()
    try:
        assert "mvasc3" in item.params, "the fixture source is not MVA-spec"
        dialog.set_field("spec", "Impedance")
        dialog.accept()
        app.processEvents()

        assert window.undo_stack.count() == before + 1, (
            "switching the spec did not land as exactly one macro")
        assert "mvasc3" not in item.params and "mvasc1" not in item.params, (
            "the MVA keys survived a switch to Impedance")

        window.undo_stack.undo()
        app.processEvents()
        assert item.params == original, (
            "one undo did not restore the removed keys exactly")
    finally:
        dialog.reject()


def test_after_switching_to_mva_the_compiled_script_has_only_the_mva_set(window,
                                                                        app):
    """Switch to MVA, edit MVAsc3, OK: the compiled circuit carries mvasc3
    and no r1/x1 anywhere."""
    item, dialog = _open(window, app)
    try:
        # Start from an impedance-spec source.
        for key in ("mvasc3", "mvasc1"):
            item.params.pop(key, None)
        item.params.update({"r1": 0.1, "x1": 0.5, "r0": 0.1, "x0": 0.5})
        dialog = _reopen(window, app, item)

        dialog.set_field("spec", "MVA short-circuit")
        dialog.set_field("mvasc3", 1500.0)
        dialog.accept()
        app.processEvents()

        assert item.params["mvasc3"] == pytest.approx(1500.0)
        assert not any(k in item.params for k in ("r1", "x1", "r0", "x0")), (
            "the impedance keys survived a switch to MVA")

        from core.designer.compiler import compile_circuit

        line = next(c.lower() for c in compile_circuit(
            window.scene.to_circuit()).commands
            if c.lower().startswith("new circuit"))
        assert "mvasc3=1500" in line
        assert "r1=" not in line and "x1=" not in line
        assert "r0=" not in line and "x0=" not in line
    finally:
        dialog.reject()


def test_ok_without_changes_pushes_nothing(window, app):
    item, dialog = _open(window, app)
    before = window.undo_stack.count()
    dialog.accept()
    app.processEvents()
    assert window.undo_stack.count() == before


def test_cancel_discards_every_unapplied_edit(window, app):
    item, dialog = _open(window, app)
    original = copy.deepcopy(item.params)
    before = window.undo_stack.count()
    dialog.set_field("basekv", 999.0)
    dialog.reject()
    app.processEvents()
    assert item.params == original, "Cancel wrote into the symbol"
    assert window.undo_stack.count() == before, "Cancel pushed an undo step"
    assert not dialog.isVisible()