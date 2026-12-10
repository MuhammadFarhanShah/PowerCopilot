"""Piece 6 - the capacitor dialog.

The exit check these tests pin: double-click Capacitor opens modal tabs;
OK pushes ONE SetParam macro for the changed keys; Cancel discards; the
Rating tab derives kvar-per-step (kvar / numsteps) and keeps it in step
when kvar is edited.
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
    """Place a capacitor and double-click it open, through the real handler."""
    item = window.scene.add_symbol("capacitor", QPointF(0, 0))
    app.processEvents()
    window._on_item_double_clicked(item)
    app.processEvents()
    return item, window._capacitor_dialog


# --- the door: double-click --------------------------------------------------


def test_double_click_opens_the_modal_tabs_not_the_plain_properties(window, app):
    item, dialog = _open(window, app)
    try:
        assert dialog.isVisible(), "the capacitor dialog did not open"
        assert dialog.isModal(), "the capacitor dialog is not modal"
        tabs = [dialog._tabs.tabText(i) for i in range(dialog._tabs.count())]
        assert tabs == ["General", "Rating"]
        assert not window._properties_dialog.isVisible(), (
            "the plain properties window opened for a capacitor as well")
        assert "capacitor" in dialog.windowTitle().lower()

        # ID is editable; Bus 1 and kvar-per-step are derived, shown but not
        # typed into.
        name = dialog.field_widget("name")
        assert name.isEnabled() and name.text() == item.params["name"]
        bus1 = dialog.field_widget("bus1")
        assert bus1 is not None and not bus1.isEnabled()
        kvperpstep = dialog.field_widget("kvperpstep")
        assert kvperpstep is not None and not kvperpstep.isEnabled()
        # kvar per Step = kvar / numsteps = 600 / 1 = 600
        assert kvperpstep.value() == pytest.approx(600.0)
    finally:
        dialog.reject()


# --- OK and Cancel -----------------------------------------------------------


def test_ok_pushes_exactly_one_undo_macro_and_undo_restores_everything(window,
                                                                       app):
    item, dialog = _open(window, app)
    original = copy.deepcopy(item.params)
    before = window.undo_stack.count()
    try:
        # Edits in two tabs: both must land in ONE macro.
        dialog.set_field("name", "CAP_A")
        dialog.set_field("kvar", 1000.0)
        # kvar-per-step tracks the edit live: 1000 / 1 = 1000
        assert dialog.field_widget("kvperpstep").value() == pytest.approx(1000.0)
        dialog.accept()
        app.processEvents()

        assert window.undo_stack.count() == before + 1, (
            "OK did not push exactly one macro")
        assert item.params["name"] == "CAP_A"
        assert item.params["kvar"] == pytest.approx(1000.0)
        # Untouched structure stays untouched.
        assert item.params["conn"] == original["conn"]
        assert item.params["numsteps"] == original["numsteps"]

        window.undo_stack.undo()
        app.processEvents()
        assert item.params == original, (
            "one undo did not restore the element exactly")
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
    dialog.set_field("kvar", 999.0)
    dialog.reject()
    app.processEvents()
    assert item.params == original, "Cancel wrote into the symbol"
    assert window.undo_stack.count() == before, "Cancel pushed an undo step"
    assert not dialog.isVisible()
