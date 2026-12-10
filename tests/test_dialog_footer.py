"""Piece 7 - summary banner, window title, and footer navigation.

The exit checks, part A: the one-line banner under the tabs follows every
field edit (and shows the WORKING, not yet saved, values); the window title
reads "<Class name> Editor - <ID>". Part B: << / ID dropdown / >> commit the
edits made so far as ONE undo macro and re-open the target element in the
same window; Cancel afterwards throws away only the edits made since the
last navigation.
"""
from __future__ import annotations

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


_DIALOG_FOR = {
    "load": lambda win: win._load_dialog,
    "transformer": lambda win: win._transformer_dialog,
}


def _place(window, app, kind, name, x):
    """Drop one named element of `kind` on the canvas (never undo-recorded)."""
    item = window.scene.add_symbol(kind, QPointF(x, 0))
    item.params["name"] = name
    app.processEvents()
    return item


def _open(window, app, item):
    """Double-click `item` open through the real handler; return its dialog."""
    window._on_item_double_clicked(item)
    app.processEvents()
    dialog = _DIALOG_FOR[item.kind](window)
    assert dialog.isVisible(), f"{item.kind} dialog did not open"
    return dialog


# --- Part A: banner + title -------------------------------------------------


def test_the_banner_follows_every_field_edit(window, app):
    item = _place(window, app, "load", "671", 0)
    dialog = _open(window, app, item)
    try:
        assert "100 kW" in dialog._banner.text(), dialog._banner.text()
        dialog.set_field("kw", 200.0)
        assert "200 kW" in dialog._banner.text(), (
            "the banner did not follow the edit")
        # The banner reads the WORKING copy, so the un-saved edit shows while
        # the symbol on the canvas is still untouched.
        assert item.params["kw"] == pytest.approx(100.0)
    finally:
        dialog.reject()


def test_window_title_is_class_editor_dash_id(window, app):
    load = _place(window, app, "load", "671", 0)
    dialog = _open(window, app, load)
    try:
        assert dialog.windowTitle() == "Load Editor - 671"
    finally:
        dialog.reject()

    xfmr = _place(window, app, "transformer", "T1", 200)
    tdialog = _open(window, app, xfmr)
    try:
        assert tdialog.windowTitle() == "2-Winding Transformer Editor - T1"
    finally:
        tdialog.reject()

    # A third winding changes the CLASS name, not just the contents.
    windings = [dict(w) for w in xfmr.params.get("windings", [])]
    while len(windings) < 3:
        windings.append({"kv": 4.16, "kva": 5000.0, "conn": "wye"})
    xfmr.params["windings"] = windings
    window._on_item_double_clicked(xfmr)
    app.processEvents()
    try:
        assert tdialog.windowTitle() == "3-Winding Transformer Editor - T1"
    finally:
        tdialog.reject()



# --- Part B: footer navigation ----------------------------------------------


def test_next_commits_the_edits_so_far_as_one_macro(window, app):
    a = _place(window, app, "load", "LOAD_A", 0)
    b = _place(window, app, "load", "LOAD_B", 120)
    dialog = _open(window, app, a)
    before = window.undo_stack.count()
    try:
        dialog.set_field("kw", 250.0)
        dialog._nav_next.click()
        app.processEvents()

        assert window.undo_stack.count() == before + 1, (
            "navigation did not push exactly one macro")
        assert a.params["kw"] == pytest.approx(250.0), (
            "the edits made before moving were not committed")
        assert dialog._symbol is b, ">> did not move to the next load"
        assert dialog.windowTitle() == "Load Editor - LOAD_B"
        assert dialog.field_widget("kw").value() == pytest.approx(
            b.params["kw"]), "the dialog is not showing the target element"
    finally:
        dialog.reject()


def test_cancel_after_navigating_discards_only_the_later_edits(window, app):
    a = _place(window, app, "load", "LOAD_A", 0)
    b = _place(window, app, "load", "LOAD_B", 120)
    original_b = b.params["kw"]
    dialog = _open(window, app, a)
    before = window.undo_stack.count()
    try:
        dialog.set_field("kw", 250.0)          # edit on LOAD_A
        dialog._nav_next.click()               # committed as one macro
        app.processEvents()
        assert window.undo_stack.count() == before + 1

        dialog.set_field("kw", 777.0)          # edit made AFTER navigation
        dialog.reject()
        app.processEvents()

        assert window.undo_stack.count() == before + 1, (
            "Cancel pushed a second macro")
        assert a.params["kw"] == pytest.approx(250.0), (
            "Cancel undid the edits committed by navigation")
        assert b.params["kw"] == pytest.approx(original_b), (
            "Cancel kept the edits made after navigation")
    finally:
        if dialog.isVisible():
            dialog.reject()


def test_id_dropdown_selection_jumps_to_that_element(window, app):
    a = _place(window, app, "load", "LOAD_A", 0)
    b = _place(window, app, "load", "LOAD_B", 120)
    dialog = _open(window, app, a)
    try:
        assert dialog._nav_ids.findText("LOAD_A") == 0
        index = dialog._nav_ids.findText("LOAD_B")
        assert index >= 0, "the footer dropdown does not list both loads"
        dialog._nav_ids.setCurrentIndex(index)
        app.processEvents()
        assert dialog._symbol is b
        assert dialog.windowTitle() == "Load Editor - LOAD_B"
        assert dialog.field_widget("kw").value() == pytest.approx(
            b.params["kw"])
    finally:
        dialog.reject()
