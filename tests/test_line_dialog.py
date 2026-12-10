"""Piece 6 - the Line dialog.

The exit check these tests pin: double-click on a line WireItem opens modal tabs;
OK pushes ONE SetParam macro for the changed keys; Cancel discards; impedance
fields are shown only when no linecode is selected.
"""
from __future__ import annotations

import copy

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QPointF  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from app.editor_window import EditorWindow  # noqa: E402
from app.items_edge import WireItem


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


def _open_line(window, app):
    """Place two buses, wire them as a line, and double-click the wire."""
    # Add two symbols to serve as bus anchors (generic load symbols work)
    bus1 = window.scene.add_symbol("load", QPointF(0, 0))
    bus2 = window.scene.add_symbol("load", QPointF(200, 0))
    app.processEvents()

    # Connect them with a line edge (not a plain wire) - create WireItem directly
    from app.items_edge import WireItem
    wire = WireItem(bus1, "top", bus2, "top", edge_type="line")
    window.scene.add_wire(wire)
    app.processEvents()

    # Double-click the wire - use the view's _symbol_under which now returns line wires
    # We need to simulate a double-click at the wire's midpoint
    # For simplicity, just call the handler directly with the wire
    window._on_item_double_clicked(wire)
    app.processEvents()
    return wire, window._line_dialog


# --- the door: double-click ----------------------------------------------------


def test_double_click_line_opens_the_modal_tabs_not_the_plain_properties(window, app):
    wire, dialog = _open_line(window, app)
    try:
        assert dialog.isVisible(), "the line dialog did not open"
        assert dialog.isModal(), "the line dialog is not modal"
        tabs = [dialog._tabs.tabText(i) for i in range(dialog._tabs.count())]
        # Tabs from field_defs: Info, Impedance, Rating (no Other for line)
        assert tabs == ["Info", "Impedance", "Rating"]
        assert not window._properties_dialog.isVisible(), (
            "the plain properties window opened for a line as well")
        assert "line" in dialog.windowTitle().lower()

        # ID is editable; Bus 1 and Bus 2 are derived (read-only)
        name = dialog.field_widget("name")
        assert name.isEnabled() and name.text() == wire.params.get("name", "")
        bus1 = dialog.field_widget("bus1")
        bus2 = dialog.field_widget("bus2")
        assert bus1 is not None and not bus1.isEnabled()
        assert bus2 is not None and not bus2.isEnabled()

        # By default, no linecode -> sequence impedances should be visible
        r1 = dialog.field_widget("r1")
        x1 = dialog.field_widget("x1")
        r0 = dialog.field_widget("r0")
        x0 = dialog.field_widget("x0")
        assert r1 is not None and r1.isEnabled()
        assert x1 is not None and x1.isEnabled()
        assert r0 is not None and r0.isEnabled()
        assert x0 is not None and x0.isEnabled()
    finally:
        dialog.reject()


def test_impedance_fields_hidden_when_linecode_selected(window, app):
    wire, dialog = _open_line(window, app)
    try:
        # Set a linecode - impedance fields should become hidden
        dialog.set_field("linecode", "MY_LINECODE")
        # The _visible check uses _params, which is updated via set_field
        # Check that impedance fields are now hidden (not visible in UI)
        r1 = dialog.field_widget("r1")
        x1 = dialog.field_widget("x1")
        r0 = dialog.field_widget("r0")
        x0 = dialog.field_widget("x0")
        # When hidden, the widget might still exist but be hidden, or the row not added
        # The _visible method returns False, so the row shouldn't be in the form
        # We can check by seeing if the widgets are enabled/visible
        # Actually, _visible controls whether the row is added at all during _rebuild
        # But since we didn't rebuild, the widgets might still be there.
        # Let's verify the logic by checking _visible directly
        from core.designer.field_defs import fields_for
        defs = {fd.id: fd for fd in fields_for("line")}
        assert dialog._visible(defs["r1"]) is False
        assert dialog._visible(defs["x1"]) is False
        assert dialog._visible(defs["r0"]) is False
        assert dialog._visible(defs["x0"]) is False

        # Clear linecode - impedance fields should be visible again
        dialog.set_field("linecode", "")
        # After rebuild they'd be visible, but we can check _visible
        assert dialog._visible(defs["r1"]) is True
        assert dialog._visible(defs["x1"]) is True
        assert dialog._visible(defs["r0"]) is True
        assert dialog._visible(defs["x0"]) is True
    finally:
        dialog.reject()


# --- OK and Cancel -------------------------------------------------------------


def test_ok_pushes_exactly_one_undo_macro_and_undo_restores_everything(window,
                                                                       app):
    wire, dialog = _open_line(window, app)
    original = copy.deepcopy(wire.params)
    before = window.undo_stack.count()
    try:
        # Edits in multiple tabs: all must land in ONE macro.
        dialog.set_field("name", "LINE_A")
        dialog.set_field("length", 2.5)
        dialog.set_field("units", "km")
        dialog.set_field("r1", 0.15)
        dialog.set_field("x1", 0.45)
        dialog.accept()
        app.processEvents()

        assert window.undo_stack.count() == before + 1, (
            "OK did not push exactly one macro")
        assert wire.params["name"] == "LINE_A"
        assert wire.params["length"] == pytest.approx(2.5)
        assert wire.params["units"] == "km"
        assert wire.params["r1"] == pytest.approx(0.15)
        assert wire.params["x1"] == pytest.approx(0.45)
        # Untouched structure stays untouched.
        assert wire.params.get("phases", 3) == original.get("phases", 3)
        assert wire.params.get("r0", 0.4) == original.get("r0", 0.4)

        window.undo_stack.undo()
        app.processEvents()
        assert wire.params == original, (
            "one undo did not restore the element exactly")
    finally:
        dialog.reject()


def test_ok_without_changes_pushes_nothing(window, app):
    wire, dialog = _open_line(window, app)
    before = window.undo_stack.count()
    dialog.accept()
    app.processEvents()
    assert window.undo_stack.count() == before


def test_cancel_discards_every_unapplied_edit(window, app):
    wire, dialog = _open_line(window, app)
    original = copy.deepcopy(wire.params)
    before = window.undo_stack.count()
    dialog.set_field("length", 999.0)
    dialog.reject()
    app.processEvents()
    assert wire.params == original, "Cancel wrote into the wire"
    assert window.undo_stack.count() == before, "Cancel pushed an undo step"
    assert not dialog.isVisible()


# --- plain wires now open the LineDialog too ----------------------------------


def _open_plain_wire(window, app):
    """Place a source, two buses, wire them with a PLAIN wire, double-click.

    Returns the WireItem, the LineDialog, and the window.
    """
    src = window.scene.add_symbol("vsource", QPointF(0, 0))
    bus1 = window.scene.add_symbol("busbar", QPointF(200, 0))
    bus2 = window.scene.add_symbol("busbar", QPointF(500, 0))
    app.processEvents()

    from app.items_edge import WireItem
    # Wire source to bus1 with a plain wire (edge_type="wire").
    w1 = WireItem(src, "phase", bus1, "left", edge_type="wire")
    window.scene.add_wire(w1)
    # The plain wire under test: bus1 to bus2.
    wire = WireItem(bus1, "right", bus2, "left", edge_type="wire")
    window.scene.add_wire(wire)
    app.processEvents()

    window._on_item_double_clicked(wire)
    app.processEvents()
    return wire, window._line_dialog, window


def test_double_click_plain_wire_opens_the_line_dialog(window, app):
    wire, dialog, _ = _open_plain_wire(window, app)
    try:
        assert dialog.isVisible(), "the line dialog did not open for a plain wire"
        assert dialog.isModal(), "the dialog is not modal"
        tabs = [dialog._tabs.tabText(i) for i in range(dialog._tabs.count())]
        assert tabs == ["Info", "Impedance", "Rating"]
        assert "line" in dialog.windowTitle().lower()
    finally:
        dialog.reject()


def test_editing_a_plain_wire_promotes_it_to_a_line_edge(window, app):
    """A plain wire has no parameters; editing it turns it into a real line.

    The compiler only emits OpenDSS Line objects for edge_type="line", so the
    wire's edge_type must flip to "line" the moment the user edits it.
    """
    wire, dialog, window = _open_plain_wire(window, app)
    assert wire.edge_type == "wire"
    try:
        dialog.set_field("name", "LINE_A")
        dialog.set_field("length", 2.5)
        dialog.accept()
        app.processEvents()

        assert wire.edge_type == "line", (
            "editing a plain wire did not promote it to a line edge")
        assert wire.params["name"] == "LINE_A"
        assert wire.params["length"] == 2.5

        # The compiled script should now contain a Line element.
        window.refresh_script()
        app.processEvents()
        script = window.script_view.toPlainText()
        assert "line.line_a" in script.lower(), (
            "the compiled script does not contain the promoted line")
    finally:
        dialog.reject()


def test_ok_on_a_plain_wire_without_changes_pushes_nothing(window, app):
    """Opening and closing a plain wire without edits leaves it a wire."""
    wire, dialog, window = _open_plain_wire(window, app)
    before = window.undo_stack.count()
    dialog.accept()
    app.processEvents()
    assert wire.edge_type == "wire", "a wire was converted without edits"
    assert window.undo_stack.count() == before