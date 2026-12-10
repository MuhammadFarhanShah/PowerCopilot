"""Piece 6 - the load dialog.

The exit check these tests pin: double-click Load opens modal tabs;
OK pushes ONE SetParam macro for the changed keys; Cancel discards; the
power tab auto-derives kVA / FLA and runs the pf/kvar/kW inverse transform
when those are edited.
"""
from __future__ import annotations

import copy
import math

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
    """Place a load and double-click it open, through the real handler."""
    item = window.scene.add_symbol("load", QPointF(0, 0))
    app.processEvents()
    window._on_item_double_clicked(item)
    app.processEvents()
    return item, window._load_dialog


# --- the door: double-click ------------------------------------------------


def test_double_click_opens_the_modal_tabs_not_the_plain_properties(window, app):
    item, dialog = _open(window, app)
    try:
        assert dialog.isVisible(), "the load dialog did not open"
        assert dialog.isModal(), "the load dialog is not modal"
        tabs = [dialog._tabs.tabText(i) for i in range(dialog._tabs.count())]
        assert tabs == ["General", "Rating", "Other"]
        assert not window._properties_dialog.isVisible(), (
            "the plain properties window opened for a load as well")
        assert "load" in dialog.windowTitle().lower()
    finally:
        dialog.reject()


def test_the_rating_tab_shows_what_is_stored_and_what_is_derived(window, app):
    item, dialog = _open(window, app)
    try:
        name = dialog.field_widget("name")
        assert name.isEnabled() and name.text() == item.params["name"]
        # Bus is derived: shown, never typed into.
        bus1 = dialog.field_widget("bus1")
        assert bus1 is not None and not bus1.isEnabled()
        # kVA and FLA are derived
        kva = dialog.field_widget("kva")
        fla = dialog.field_widget("fla")
        assert kva is not None and not kva.isEnabled()
        assert fla is not None and not fla.isEnabled()
        # Initial values: kw=100, pf=0.95 -> kva = 100/0.95 = 105.26...
        assert kva.value() == pytest.approx(100.0 / 0.95, rel=1e-3)
        # FLA = kVA / (sqrt(3) * kV) = 105.26 / (1.732 * 12.47) = 4.88...
        assert fla.value() == pytest.approx(
            (100.0 / 0.95) / (math.sqrt(3) * 12.47), rel=1e-3)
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
        dialog.set_field("name", "LOAD_A")
        dialog.set_field("kw", 250.0)
        dialog.accept()
        app.processEvents()

        assert window.undo_stack.count() == before + 1, (
            "OK did not push exactly one macro")
        assert item.params["name"] == "LOAD_A"
        assert item.params["kw"] == pytest.approx(250.0)
        # kvar should be re-derived: 250 * tan(acos(0.95)) = 250 * 0.328... = 82.17
        assert item.params["kvar"] == pytest.approx(
            250.0 * math.sqrt(1 - 0.95**2) / 0.95, rel=1e-3)
        # Untouched structure is untouched.
        assert item.params["conn"] == original["conn"]
        assert item.params["model"] == original["model"]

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
    dialog.set_field("kw", 999.0)
    dialog.reject()
    app.processEvents()
    assert item.params == original, "Cancel wrote into the symbol"
    assert window.undo_stack.count() == before, "Cancel pushed an undo step"
    assert not dialog.isVisible()


# --- power derivation ------------------------------------------------------


def test_kva_and_fla_are_derived_from_kw_and_pf(window, app):
    item, dialog = _open(window, app)
    try:
        # Initial: kw=100, pf=0.95
        kva = dialog.field_widget("kva")
        fla = dialog.field_widget("fla")
        assert kva.value() == pytest.approx(100.0 / 0.95, rel=1e-3)
        assert fla.value() == pytest.approx(
            (100.0 / 0.95) / (math.sqrt(3) * 12.47), rel=1e-3)

        # Edit kw -> kVA and FLA update, kvar re-derived keeping pf
        dialog.set_field("kw", 200.0)
        assert kva.value() == pytest.approx(200.0 / 0.95, rel=1e-3)
        assert fla.value() == pytest.approx(
            (200.0 / 0.95) / (math.sqrt(3) * 12.47), rel=1e-3)

        # Edit pf -> kvar updates, kVA and FLA update
        dialog.set_field("pf", 0.88)
        assert kva.value() == pytest.approx(200.0 / 0.88, rel=1e-3)
        assert fla.value() == pytest.approx(
            (200.0 / 0.88) / (math.sqrt(3) * 12.47), rel=1e-3)

        # Edit kvar -> pf updates, kVA and FLA update
        dialog.set_field("kvar", 150.0)
        # pf = 200 / sqrt(200^2 + 150^2) = 200/250 = 0.8
        assert dialog.field_widget("pf").value() == pytest.approx(0.8, rel=1e-3)
        assert kva.value() == pytest.approx(250.0, rel=1e-3)
        assert fla.value() == pytest.approx(
            250.0 / (math.sqrt(3) * 12.47), rel=1e-3)
    finally:
        dialog.reject()


def test_editing_pf_keeps_kw_and_recalculates_kvar(window, app):
    item, dialog = _open(window, app)
    try:
        # Initial: kw=100, pf=0.88 -> kvar = 100 * tan(acos(0.88)) = 54.5
        dialog.set_field("pf", 1.0)  # Unity PF -> kvar = 0
        assert dialog.field_widget("kw").value() == pytest.approx(100.0)
        assert dialog.field_widget("kvar").value() == pytest.approx(0.0)

        dialog.set_field("pf", 0.5)  # kvar = 100 * tan(acos(0.5)) = 100 * 1.732 = 173.2
        assert dialog.field_widget("kw").value() == pytest.approx(100.0)
        assert dialog.field_widget("kvar").value() == pytest.approx(
            100.0 * math.sqrt(3), rel=1e-3)
    finally:
        dialog.reject()


def test_editing_kvar_keeps_kw_and_recalculates_pf(window, app):
    item, dialog = _open(window, app)
    try:
        # Initial: kw=100, pf=0.88
        dialog.set_field("kvar", 0.0)  # kvar=0 -> pf=1.0
        assert dialog.field_widget("kw").value() == pytest.approx(100.0)
        assert dialog.field_widget("pf").value() == pytest.approx(1.0)

        dialog.set_field("kvar", 100.0)  # kvar=kw -> pf = 1/sqrt(2) = 0.7071
        assert dialog.field_widget("kw").value() == pytest.approx(100.0)
        assert dialog.field_widget("pf").value() == pytest.approx(
            1.0 / math.sqrt(2), rel=1e-3)
    finally:
        dialog.reject()


def test_editing_kw_keeps_pf_and_recalculates_kvar(window, app):
    item, dialog = _open(window, app)
    try:
        # Initial: kw=100, pf=0.95 -> kvar = 100 * tan(acos(0.95)) = 32.87
        dialog.set_field("kw", 200.0)  # kw doubled, pf stays -> kvar doubles
        assert dialog.field_widget("pf").value() == pytest.approx(0.95)
        assert dialog.field_widget("kvar").value() == pytest.approx(
            200.0 * math.sqrt(1 - 0.95**2) / 0.95, rel=1e-3)
        # kVA = 200/0.95
        assert dialog.field_widget("kva").value() == pytest.approx(
            200.0 / 0.95, rel=1e-3)
    finally:
        dialog.reject()