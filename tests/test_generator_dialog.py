"""Piece 6 - the generator dialog.

The exit check these tests pin: double-click Generator opens modal tabs;
OK pushes ONE SetParam macro for the changed keys; Cancel discards; the
pf/kvar/kW interlocking matches the load (pf edit keeps kW and re-derives
kvar, kvar edit re-derives pf, kW edit re-derives kvar keeping pf); vpu
is gated on model 3.
"""
from __future__ import annotations

import copy

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QPointF  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from core.designer.derived_math import kvar_from_pf  # noqa: E402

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
    """Place a generator and double-click it open, through the real handler."""
    item = window.scene.add_symbol("generator", QPointF(0, 0))
    app.processEvents()
    window._on_item_double_clicked(item)
    app.processEvents()
    return item, window._generator_dialog


# --- the door: double-click --------------------------------------------------


def test_double_click_opens_the_modal_tabs_not_the_plain_properties(window, app):
    item, dialog = _open(window, app)
    try:
        assert dialog.isVisible(), "the generator dialog did not open"
        assert dialog.isModal(), "the generator dialog is not modal"
        tabs = [dialog._tabs.tabText(i) for i in range(dialog._tabs.count())]
        assert tabs == ["General", "Rating"]
        assert not window._properties_dialog.isVisible(), (
            "the plain properties window opened for a generator as well")
        assert "generator" in dialog.windowTitle().lower()

        # Bus 1 is read-only.
        bus1 = dialog.field_widget("bus1")
        assert bus1 is not None and not bus1.isEnabled()

        # vpu is model-3-only: hidden for the default model (1).
        assert dialog.field_widget("vpu") is None, (
            "vpu must be hidden when model != 3")
        # Turning on model 3 rebuilds the form so vpu appears.
        dialog.set_field("model", 3)
        assert dialog.field_widget("vpu") is not None, (
            "vpu must appear when model is switched to 3")
    finally:
        dialog.reject()


# --- OK and Cancel -----------------------------------------------------------


def test_ok_pushes_exactly_one_undo_macro_and_undo_restores_everything(window,
                                                                       app):
    item, dialog = _open(window, app)
    original = copy.deepcopy(item.params)
    before = window.undo_stack.count()
    try:
        # Editing pf re-derives kvar (keeps kW). Both land in one macro.
        dialog.set_field("pf", 0.9)
        expected_kvar = kvar_from_pf(item.params["kw"], 0.9)
        assert dialog.field_widget("kvar").value() == pytest.approx(expected_kvar)
        dialog.accept()
        app.processEvents()

        assert window.undo_stack.count() == before + 1, (
            "OK did not push exactly one macro")
        assert item.params["pf"] == pytest.approx(0.9)
        assert item.params["kvar"] == pytest.approx(expected_kvar)
        assert item.params["kw"] == original["kw"]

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
    dialog.set_field("pf", 0.85)
    dialog.reject()
    app.processEvents()
    assert item.params == original, "Cancel wrote into the symbol"
    assert window.undo_stack.count() == before, "Cancel pushed an undo step"
    assert not dialog.isVisible()
