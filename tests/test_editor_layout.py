"""Imported circuits use the selected layout and Re-layout is undoable.

Driven through the real `EditorWindow` and the real menu actions, because a layout
that only works when a test writes the setting into the window is not a layout a
user can reach. Auto schematic positioning is provided by the Qt-free core adapter.
"""
from __future__ import annotations

import hashlib
import math
import os
from pathlib import Path

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QPointF  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from app.editor_window import EditorWindow  # noqa: E402
from app import window_settings  # noqa: E402

_REPO = Path(__file__).resolve().parent.parent
MAIN_DSS = _REPO / "circuits" / "13Bus" / "IEEE13Nodeckt.dss"


@pytest.fixture(scope="module")
def app():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    instance = QApplication.instance() or QApplication([])
    yield instance
    instance.processEvents()


@pytest.fixture
def tree13(app):
    """The 13-bus opened using top-down auto schematic."""
    win = EditorWindow()
    win.set_layout_mode("schematic-tb")
    win.show()
    app.processEvents()
    assert win.open_dss(str(MAIN_DSS)) is True
    app.processEvents()
    yield win
    win.set_layout_mode("schematic-tb")
    win.close()
    win.deleteLater()
    app.processEvents()


def positions(window):
    return {item.node_id: (item.scenePos().x(), item.scenePos().y())
            for item in window.scene.symbols()}


def layout_state(window):
    return {
        item.node_id: (
            item.scenePos().x(),
            item.scenePos().y(),
            item.rotation(),
            getattr(item, "bar_width", None),
        )
        for item in window.scene.symbols()
    }


def _segment_crosses_open_busbar(a, b, bus) -> bool:
    width = getattr(bus, "bar_width", 80.0)
    height = 10.0
    if round(bus.rotation() / 90) % 2:
        width, height = height, width
    left, right = bus.scenePos().x() - width / 2, bus.scenePos().x() + width / 2
    top, bottom = bus.scenePos().y() - height / 2, bus.scenePos().y() + height / 2
    if math.isclose(a.x(), b.x(), abs_tol=1e-6):
        return left < a.x() < right and max(min(a.y(), b.y()), top) < min(
            max(a.y(), b.y()), bottom)
    if math.isclose(a.y(), b.y(), abs_tol=1e-6):
        return top < a.y() < bottom and max(min(a.x(), b.x()), left) < min(
            max(a.x(), b.x()), right)
    return False


def test_the_source_is_at_the_top_and_nothing_is_above_it(tree13):
    """A one-line diagram that flows downward starts at the source.

    Strictly smaller than every other node's y: "at the top" and "at the top by
    accident, tied with a load" are different drawings.
    """
    at = positions(tree13)
    source = [item for item in tree13.scene.symbols() if item.kind == "vsource"]
    assert len(source) == 1, "the 13-bus has exactly one source"
    source_y = at[source[0].node_id][1]
    ground_ids = {
        item.node_id for item in tree13.scene.symbols() if item.kind == "ground"
    }
    others = [y for node, (_, y) in at.items()
              if node != source[0].node_id and node not in ground_ids]
    assert source_y < min(others), (
        f"source y={source_y} is not above every other node (min {min(others)})")


def test_every_load_sits_below_the_bus_it_is_fed_from(tree13):
    """The rule a reader actually uses: the load hangs under its bus."""
    at = positions(tree13)
    above = []
    for load in tree13.scene.symbols():
        if load.kind != "load":
            continue
        feeds = [wire.source for wire in tree13.scene.wires()
                 if wire.target is load and wire.source.kind == "busbar"]
        for bus in feeds:
            if at[load.node_id][1] <= at[bus.node_id][1]:
                above.append((load.node_id, bus.node_id))
    assert above == [], f"loads not below their bus: {above}"
    assert any(load.kind == "load" for load in tree13.scene.symbols())


def test_no_long_wire_crosses_a_foreign_busbar(tree13):
    """Long means over two 100-unit bus-row pitches in the adapter's scene scale.

    Open bar interiors are crossings; touching a boundary is not. Endpoint bars
    are excluded because a connection is supposed to terminate on its own bar.
    """
    busbars = [item for item in tree13.scene.symbols() if item.kind == "busbar"]
    crossings = []
    for wire in tree13.scene.wires():
        points = wire.route_points()
        length = sum(math.hypot(b.x() - a.x(), b.y() - a.y())
                     for a, b in zip(points, points[1:]))
        if length <= 200:
            continue
        for bus in busbars:
            if bus is wire.source or bus is wire.target:
                continue
            if any(_segment_crosses_open_busbar(a, b, bus)
                   for a, b in zip(points, points[1:])):
                crossings.append((wire.edge_id, bus.params.get("name"), length))
    assert crossings == []


def test_layout_modes_are_remembered_and_the_menu_is_the_way_to_change_them(app):
    win = EditorWindow()
    win.show()
    app.processEvents()
    try:
        top_down = win._layout_actions["schematic-tb"]
        left_right = win._layout_actions["schematic-lr"]
        from_file = win._layout_actions["file"]
        assert top_down.isChecked(), "a fresh window opens on top-down schematic"
        from_file.trigger()
        assert not top_down.isChecked() and from_file.isChecked()
        assert window_settings.read(window_settings.LAYOUT_KEY) == "file"
        # A second window reads the same choice back - that is what "remembered" is.
        other = EditorWindow()
        other.show()
        app.processEvents()
        assert other._layout_name == "file"
        assert not other._layout_actions["schematic-tb"].isChecked()
        assert not other._layout_actions["schematic-lr"].isChecked()
        left_right.trigger()
        assert left_right.isChecked()
        assert other._layout_name == "file"
        other.set_layout_mode("schematic-lr")
        other.close()
    finally:
        win.set_layout_mode("schematic-tb")
        win.close()
        win.deleteLater()
        app.processEvents()


def test_selecting_layout_repositions_open_circuit_immediately(tree13):
    before = positions(tree13)
    undo_depth = tree13.undo_stack.count()

    tree13._layout_actions["schematic-lr"].trigger()

    assert tree13._layout_name == "schematic-lr"
    assert tree13._status_label.text() == "Layout mode: Auto schematic (left-right)"
    assert tree13.undo_stack.count() == undo_depth + 1
    assert positions(tree13) != before

    tree13.undo_stack.undo()
    assert positions(tree13) == before

    tree13._layout_actions["schematic-lr"].trigger()
    left_right = positions(tree13)
    tree13._layout_actions["schematic-tb"].trigger()
    assert tree13._layout_name == "schematic-tb"
    assert tree13._status_label.text() == "Layout mode: Auto schematic (top-down)"
    assert positions(tree13) != left_right


def test_re_layout_is_one_undo_step_that_puts_everything_back(tree13):
    """The whole drawing and its routes return in one undo, not forty.

    A symbol is nudged first, because on a canvas that is already a tree the
    re-layout is a no-op - and "nothing moved" is the correct answer there, not a
    failure of the command.
    """
    nudged = tree13.scene.symbols()[0]
    nudged.setPos(nudged.scenePos() + QPointF(37, -23))
    before = positions(tree13)
    before_routes = {
        wire.edge_id: [(point.x(), point.y()) for point in wire.waypoints]
        for wire in tree13.scene.wires()
    }
    depth = tree13.undo_stack.count()

    tree13.relayout()

    after = positions(tree13)
    assert after != before, "Re-layout did not move the nudged symbol back"
    assert tree13.undo_stack.count() == depth + 1, "more than one undo entry"
    assert tree13.undo_stack.undoText().startswith("Re-layout")

    tree13.undo_stack.undo()
    assert positions(tree13) == before, "one undo did not put every symbol back"
    assert {
        wire.edge_id: [(point.x(), point.y()) for point in wire.waypoints]
        for wire in tree13.scene.wires()
    } == before_routes, "one undo did not restore every wire route"


def test_opening_a_saved_project_keeps_its_positions(app, tree13, tmp_path):
    tree13.set_layout_mode("schematic-lr")
    tree13.relayout()
    tree13.scene.symbols()[0].setPos(QPointF(1234, 567))
    expected = layout_state(tree13)
    path = tmp_path / "schematic.circuit.json"
    assert tree13.save_project(str(path))

    restored = EditorWindow()
    try:
        assert restored.open_project(str(path))
        assert layout_state(restored) == expected
    finally:
        restored.close()
        restored.deleteLater()
        app.processEvents()


def test_re_layout_on_an_empty_canvas_says_so_instead_of_failing(app):
    win = EditorWindow()
    win.show()
    app.processEvents()
    try:
        win.relayout()
        assert "Nothing drawn" in win._log_view.toPlainText()
    finally:
        win.close()
        win.deleteLater()
        app.processEvents()


def test_opening_and_re_laying_out_never_touches_the_file_on_disk(tree13):
    """The `.dss` on disk is the user's. Opening reads it; re-layout cannot."""
    before = hashlib.sha256(MAIN_DSS.read_bytes()).hexdigest()
    tree13.relayout()
    tree13.undo_stack.undo()
    tree13.relayout()
    after = hashlib.sha256(MAIN_DSS.read_bytes()).hexdigest()
    assert after == before, "the circuit file on disk was modified"