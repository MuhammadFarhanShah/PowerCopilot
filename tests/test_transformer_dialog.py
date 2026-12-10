"""Piece 5 - the transformer dialog (docs/etap_editor/PLAN.md).

The exit check these tests pin: double-click Transformer opens modal tabs;
OK pushes ONE SetParam macro for the changed keys; Cancel discards; the
impedance tab auto-derives %Z / X/R / R/X and runs the inverse transform
when those are edited instead.

The impedance numbers reuse the samples from `tests/designer/test_derived_math.py`
(%R=1, %X=5 -> %Z=5.09902, X/R=5, R/X=0.2), so the dialog and the core math
are checked against the same verified doc (docs/etap_editor/VERIFIED.md).
"""
from __future__ import annotations

import copy
import math
import os

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QPointF  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from app.editor_window import EditorWindow  # noqa: E402


@pytest.fixture(scope="module")
def app():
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
    """Place a transformer and double-click it open, through the real handler."""
    item = window.scene.add_symbol("transformer", QPointF(0, 0))
    app.processEvents()
    window._on_item_double_clicked(item)
    app.processEvents()
    return item, window._transformer_dialog


# --- the door: double-click ------------------------------------------------


def test_double_click_opens_the_modal_tabs_not_the_plain_properties(window, app):
    item, dialog = _open(window, app)
    try:
        assert dialog.isVisible(), "the transformer dialog did not open"
        assert dialog.isModal(), "the transformer dialog is not modal"
        tabs = [dialog._tabs.tabText(i) for i in range(dialog._tabs.count())]
        assert tabs == ["Info", "Rating", "Impedance", "Tap", "Other"]
        assert not window._properties_dialog.isVisible(), (
            "the plain properties window opened for a transformer as well")
        assert "transformer" in dialog.windowTitle().lower()
    finally:
        dialog.reject()


def test_the_info_tab_shows_what_is_stored_and_what_is_derived(window, app):
    item, dialog = _open(window, app)
    try:
        name = dialog.field_widget("name")
        assert name.isEnabled() and name.text() == item.params["name"]
        # Buses and winding count are derived: shown, never typed into.
        bus1 = dialog.field_widget("bus1")
        assert bus1 is not None and not bus1.isEnabled()
        assert dialog.field_widget("windings_count").value() == 2
        # A two-winding transformer has no Tertiary rows to show.
        assert dialog.field_widget("wdg2_kv") is None
        assert dialog.field_widget("bus3") is None
    finally:
        dialog.reject()


def test_a_three_winding_transformer_gains_its_tertiary_rows(window, app):
    item = window.scene.add_symbol("transformer", QPointF(0, 0))
    app.processEvents()
    two = {"kv": 12.47, "kva": 5000.0, "conn": "wye"}
    item.params["windings"] = [dict(two), dict(two),
                               {"kv": 4.16, "kva": 1500.0, "conn": "wye"}]
    window._on_item_double_clicked(item)
    app.processEvents()
    dialog = window._transformer_dialog
    try:
        assert dialog.field_widget("windings_count").value() == 3
        assert dialog.field_widget("wdg2_kv") is not None
        assert dialog.field_widget("xht") is not None  # 3-wdg impedance rows
    finally:
        dialog.reject()


# --- OK and Cancel ---------------------------------------------------------


def test_ok_pushes_exactly_one_undo_macro_and_undo_restores_everything(window,
                                                                      app):
    item, dialog = _open(window, app)
    original = copy.deepcopy(item.params)
    before = window.undo_stack.count()
    try:
        # Two edits in two different tabs: both must land in ONE macro.
        dialog.set_field("name", "SUB_A")
        dialog.set_field("pctloadloss", 1.25)
        dialog.accept()
        app.processEvents()

        assert window.undo_stack.count() == before + 1, (
            "OK did not push exactly one macro")
        assert item.params["name"] == "SUB_A"
        assert item.params["pctloadloss"] == pytest.approx(1.25)
        # Untouched structure is untouched.
        assert item.params["windings"] == original["windings"]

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
    dialog.set_field("xhl", 12.34)
    dialog.reject()
    app.processEvents()
    assert item.params == original, "Cancel wrote into the symbol"
    assert window.undo_stack.count() == before, "Cancel pushed an undo step"
    assert not dialog.isVisible()


# --- impedance derivation --------------------------------------------------


def test_percent_r_and_x_derive_percent_z_x_over_r_and_r_over_x(window, app):
    item, dialog = _open(window, app)
    try:
        dialog.set_field("pctloadloss", 1.0)
        dialog.set_field("xhl", 5.0)
        assert dialog.field_widget("pctz").value() == pytest.approx(
            math.hypot(1.0, 5.0), abs=1e-3)      # 5.09902
        assert dialog.field_widget("x_over_r").value() == pytest.approx(
            5.0, abs=1e-3)
        assert dialog.field_widget("r_over_x").value() == pytest.approx(
            0.2, abs=1e-3)
    finally:
        dialog.reject()


def test_editing_percent_z_keeps_x_over_r_and_rewrites_r_and_x(window, app):
    item, dialog = _open(window, app)
    try:
        dialog.set_field("pctloadloss", 1.0)
        dialog.set_field("xhl", 5.0)
        z = math.hypot(1.0, 5.0)
        dialog.set_field("pctz", 2.0 * z)  # double %Z at a fixed X/R

        assert dialog.field_widget("pctloadloss").value() == pytest.approx(
            2.0, abs=1e-3)
        assert dialog.field_widget("xhl").value() == pytest.approx(10.0,
                                                                  abs=1e-3)
        assert dialog.field_widget("x_over_r").value() == pytest.approx(
            5.0, abs=1e-3)

        dialog.accept()
        app.processEvents()
        assert item.params["pctloadloss"] == pytest.approx(2.0, abs=1e-3)
        assert item.params["xhl"] == pytest.approx(10.0, abs=1e-3)
    finally:
        dialog.reject()


def test_editing_x_over_r_keeps_percent_z(window, app):
    item, dialog = _open(window, app)
    try:
        dialog.set_field("pctloadloss", 1.0)
        dialog.set_field("xhl", 5.0)
        z = math.hypot(1.0, 5.0)
        dialog.set_field("x_over_r", 10.0)
        dialog.accept()
        app.processEvents()

        r = item.params["pctloadloss"]
        x = item.params["xhl"]
        assert math.hypot(r, x) == pytest.approx(z, rel=1e-4)
        assert x / r == pytest.approx(10.0, rel=1e-4)
    finally:
        dialog.reject()

