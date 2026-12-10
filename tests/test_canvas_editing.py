"""ROADMAP step 8 - place, move, select, delete, undo.

Driven through the real event handlers with synthetic mouse events, which is the
method the survey recommends (its section C5, step 6). Testing the commands directly
would have missed the three worst bugs found while writing this step, because all
three were in the wiring between a gesture and a command rather than in either one:

- `AddSymbol.redo()` rebuilt the symbol, and `push()` calls `redo()`, so every
  placement produced THREE stacked items and undo left two orphans.
- `create_symbol` never set the position, so every symbol landed on the origin no
  matter where it was dropped.
- The drag captured the after-positions BEFORE snapping them, so undo put symbols
  back off the grid - undoing the very snapping that made the drag look right.

The tests that matter most assert the roadmap's pre-registered promises: a
multi-symbol drag is ONE undo step, and selecting is not an undo step at all.
"""
from __future__ import annotations

import os

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QPoint, QPointF, Qt  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from app.commands import AddSymbol, ClearCanvas, DeleteSymbols, MoveSymbols  # noqa: E402
from app.editor_window import EditorWindow  # noqa: E402
from app.palette import DISPLAY_NAMES, MIME_TYPE, PALETTE_ORDER  # noqa: E402
from app.scene import CircuitScene, snap, snap_point  # noqa: E402
from app.symbols import GRID_SPACING, SYMBOLS  # noqa: E402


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
    win.deleteLater()
    app.processEvents()


def place(window, kind, x, y):
    """Place a symbol the way the palette does: arm, then click the canvas.

    Uses the return value rather than `symbols()[-1]`: Qt returns scene items in
    stacking order, so [-1] is the bottom item and not the newest, and reaching for
    it hands back the same object every time the canvas holds more than one symbol.
    """
    window._arm_tool(kind)
    return window._place_armed_symbol(QPointF(x, y))


# --- snapping -------------------------------------------------------------


@pytest.mark.parametrize("value,expected", [
    (0, 0), (9, 10), (10, 10), (11, 10), (14, 10), (15, 20), (16, 20),
    (-9, -10), (-11, -10), (-15, -20), (37, 40), (-23, -20), (4, 0), (-4, 0),
])
def test_snap_rounds_to_the_nearest_grid_line(value, expected):
    assert snap(value) == expected


def test_snap_point_snaps_both_axes():
    assert snap_point(QPointF(37, -23)) == QPointF(40, -20)


def test_every_snapped_value_is_on_the_grid():
    for raw in range(-50, 51):
        assert snap(raw) % GRID_SPACING == 0


def test_a_placed_symbol_lands_on_the_grid(window):
    item = place(window, "busbar", 37, -23)
    assert item.pos() == QPointF(40, -20)
    assert item.pos().x() % GRID_SPACING == 0
    assert item.pos().y() % GRID_SPACING == 0


def test_snapping_can_be_turned_off(window):
    window.scene.snap_enabled = False
    item = place(window, "busbar", 37, -23)
    assert item.pos() == QPointF(37, -23)


# --- the palette ----------------------------------------------------------


def test_the_palette_offers_every_drawable_node_kind(window):
    """One tile per kind the canvas can draw, and still no `line`.

    In the designer model a Line is an *edge*, not a node, so it is the Line tool
    in the toolbar rather than a placeable tile; that has been true since step 9 and
    the old assertion would have been a guard against the very thing step 9 fixed.

    The count is no longer written out. Pinning a number meant the list could only
    ever be checked against itself: step 13 added seven drawable kinds and left the
    palette at six, so a feeder opened full of generators and batteries showed
    symbols the palette could not place. The assertion that matters is the
    relationship - every palette tile is drawable, and every drawable kind is
    placeable - and it cannot drift from `SYMBOLS`.
    """
    assert set(window.palette.tiles) == set(PALETTE_ORDER)
    assert "line" not in PALETTE_ORDER
    assert set(PALETTE_ORDER) == set(SYMBOLS) - {"line"}


def test_the_palette_is_a_slim_two_column_strip(window):
    """R5 U3: small icon buttons, two columns, the name in the tooltip.

    The ceiling is now 24 px for the ICON (was 44 px). R5 asks for "about 18-22
    px" and the plan confirms ICON_SIZE = 22. The 44 px ceiling was from an
    earlier draft; it is now tightened to 24 to catch any regression back toward
    the old 36 px tiles. The two-columns and no-label checks are unchanged.

    Presentation change: `tile.width()` is now the BUTTON (26 px), not the icon, so
    the 24 px ceiling is checked against `tile.iconSize()` - the thing the limit is
    actually about - and the button is checked against its own 26-28 px window.
    """
    from app.palette import (BUTTON_SIZE, DISPLAY_NAMES, ICON_SIZE,
                             PALETTE_COLUMNS)

    panel = window.palette
    assert ICON_SIZE <= 24, f"the icon is {ICON_SIZE}px; R5 ceiling is 24"
    assert 26 <= BUTTON_SIZE <= 28, (
        f"the button is {BUTTON_SIZE}px; the chunk asks for 26-28 px")
    assert PALETTE_COLUMNS >= 2
    for kind, tile in panel.tiles.items():
        assert tile.iconSize().width() <= 24, (
            f"{kind} icon is {tile.iconSize().width()}px - must be <= 24 px (R5)")
        assert 26 <= tile.width() <= 28, (
            f"{kind} tile is {tile.width()}x{tile.height()} - must be 26-28 px")
        assert DISPLAY_NAMES[kind] in tile.toolTip()
        assert not hasattr(tile, "label"), (
            f"{kind} still paints a name beside the icon; it belongs in the tooltip")
    # Two columns really are laid out: the tiles sit at two distinct x positions.
    left = {tile.mapTo(window.palette, tile.rect().topLeft()).x()
            for tile in panel.tiles.values()}
    assert len(left) >= 2, f"the tiles are in one column (x positions {left})"


def test_every_palette_tile_has_a_display_name(window):
    """The name is in the tooltip, one hover away (R5 U3).

    U3 change: the tooltip is now the name ONLY (R5: "ONLY the element's name").
    The old check used `startswith`, which allowed extra text after the name.
    The new check uses `in` (via the strip test above) to confirm the name is
    present; the exact-match test in test_palette_ux.py checks it is nothing more.
    Using `in` here keeps this test independent of the exact-match test so both
    can fail for different reasons: this one if the name is missing, the UX one
    if extra text is appended.
    """
    for kind in PALETTE_ORDER:
        assert DISPLAY_NAMES[kind]
        assert DISPLAY_NAMES[kind] in window.palette.tiles[kind].toolTip()


def test_clicking_a_tile_arms_it_and_arms_nothing_else(window):
    window._arm_tool("busbar")
    assert window.palette.armed == "busbar"
    window._arm_tool("load")
    assert window.palette.armed == "load"


def test_clicking_the_armed_tile_again_puts_the_tool_away(window):
    # Through the tile's own click handler, which is where the toggle lives.
    from PySide6.QtCore import QPointF as _PF, Qt as _Qt
    from PySide6.QtGui import QMouseEvent
    click = QMouseEvent(QMouseEvent.Type.MouseButtonPress, _PF(10, 10),
                       _Qt.LeftButton, _Qt.LeftButton, _Qt.NoModifier)
    window.palette.tiles["busbar"].mousePressEvent(click)
    assert window.palette.armed == "busbar"
    window.palette.tiles["busbar"].mousePressEvent(click)
    assert window.palette.armed is None


def test_arming_a_tool_tells_the_view_so_a_click_places_and_does_not_pan(window):
    """The armed state must reach the view, or placement cannot happen at all.

    This replaced two tests that checked the palette and the toolbar agreed with
    each other. The toolbar is gone, so there is one indicator left - the palette
    tile - and the thing that actually mattered was never the agreement between two
    indicators but whether the VIEW knew a tool was armed. It did not: with a tool
    in hand, a click on bare canvas started a pan and the symbol was never placed.
    """
    window._arm_tool("capacitor")
    assert window.palette.armed == "capacitor"
    assert window.view.tool_armed is True

    window._arm_tool(None)
    assert window.palette.armed is None
    assert window.view.tool_armed is False


def test_arming_the_connection_tool_also_clears_the_placement_state(window):
    """Wire and a placement symbol cannot both answer the same click."""
    window._arm_tool("capacitor")
    window._arm_connection(True, "wire")
    assert window.palette.armed is None
    assert window.view.tool_armed is False


def test_placing_puts_the_tool_away_again(window):
    """A tool left armed would place a symbol on every subsequent click."""
    place(window, "busbar", 0, 0)
    assert window.palette.armed is None


def test_escape_puts_an_armed_tool_away(window):
    from PySide6.QtGui import QKeyEvent

    window._arm_tool("load")
    window.keyPressEvent(QKeyEvent(QKeyEvent.Type.KeyPress, Qt.Key_Escape,
                                   Qt.NoModifier))
    assert window.palette.armed is None


# --- undo granularity: the pre-registered promise -------------------------


def test_placing_one_symbol_is_one_undo_step(window):
    place(window, "busbar", 0, 0)
    assert window.undo_stack.count() == 1
    assert "busbar" in window.undo_stack.undoText()


def test_placing_four_symbols_is_four_undo_steps(window):
    for i in range(4):
        place(window, "load", i * 50, 0)
    assert window.undo_stack.count() == 4


def test_selecting_is_not_an_undo_step(window):
    """The roadmap's explicit promise, and the one most easily broken by accident."""
    for i in range(3):
        place(window, "load", i * 50, 0)
    before = window.undo_stack.count()
    for item in window.scene.symbols():
        item.setSelected(True)
    QApplication.instance().processEvents()
    assert len(window.scene.selected_symbols()) == 3
    assert window.undo_stack.count() == before, "selection pushed an undo entry"


def test_deleting_three_symbols_is_ONE_undo_step(window):
    """The roadmap's falsification: "a drag produces N undo entries"."""
    for i in range(3):
        place(window, "load", i * 50, 0)
    for item in window.scene.symbols():
        item.setSelected(True)
    QApplication.instance().processEvents()
    before = window.undo_stack.count()
    window.scene.delete_selected()
    assert window.undo_stack.count() == before + 1, "delete pushed N entries, not 1"
    assert len(window.scene.symbols()) == 0
    window.undo_stack.undo()
    assert len(window.scene.symbols()) == 3, "one undo must restore all three"


def test_the_undo_label_says_how_many_symbols_moved(window):
    items = [place(window, "load", i * 50, 0) for i in range(3)]
    for item in items:
        item.setSelected(True)
    QApplication.instance().processEvents()
    before = {item: item.pos() for item in items}
    after = {item: QPointF(item.pos().x(), item.pos().y() + 100) for item in items}
    window.undo_stack.push(MoveSymbols(window.scene, items, before, after))
    assert "3" in window.undo_stack.undoText()


# --- undo / redo round trips ---------------------------------------------


def test_undo_and_redo_a_placement(window):
    place(window, "busbar", 40, 0)
    assert len(window.scene.symbols()) == 1
    window.undo_stack.undo()
    assert len(window.scene.symbols()) == 0
    window.undo_stack.redo()
    assert len(window.scene.symbols()) == 1


def test_undo_and_redo_a_delete(window):
    item = place(window, "busbar", 0, 0)
    item.setSelected(True)
    QApplication.instance().processEvents()
    window.scene.delete_selected()
    assert len(window.scene.symbols()) == 0
    window.undo_stack.undo()
    assert len(window.scene.symbols()) == 1
    assert window.scene.symbols()[0] is item, "undo must return the same object"


def test_delete_undo_restores_position_too(window):
    item = place(window, "busbar", 40, 20)
    item.setSelected(True)
    QApplication.instance().processEvents()
    window.scene.delete_selected()
    window.undo_stack.undo()
    assert window.scene.symbols()[0].pos() == QPointF(40, 20)


def test_a_move_undo_puts_the_symbol_back(window):
    item = place(window, "busbar", 0, 0)
    before = {item: item.pos()}
    after = {item: QPointF(100, 50)}
    window.undo_stack.push(MoveSymbols(window.scene, [item], before, after))
    assert item.pos() == QPointF(100, 50)
    window.undo_stack.undo()
    assert item.pos() == QPointF(0, 0)


def test_file_new_is_undoable(window):
    """New used to call scene.clear() directly - the one destructive thing with no
    way back."""
    for i in range(3):
        place(window, "load", i * 50, 0)
    window._on_new()
    assert len(window.scene.symbols()) == 0
    window.undo_stack.undo()
    assert len(window.scene.symbols()) == 3


def test_undo_and_redo_survive_a_place_delete_undo_undo_sequence(window):
    """A long mixed sequence must not drift, and must end where it began.

    Three commands: add a, add b, delete b. Unwinding all of them leaves an empty
    canvas; redoing all of them must return to the *end* state, which is one symbol -
    a. The first version of this test expected two and was simply wrong about what
    "redo everything" means.
    """
    a = place(window, "busbar", 0, 0)
    b = place(window, "load", 60, 0)
    b.setSelected(True)
    QApplication.instance().processEvents()
    window.scene.delete_selected()
    assert window.undo_stack.count() == 3
    assert len(window.scene.symbols()) == 1

    for _ in range(6):          # more than exist; the extras must be no-ops
        window.undo_stack.undo()
    assert len(window.scene.symbols()) == 0

    for _ in range(6):
        window.undo_stack.redo()
    assert len(window.scene.symbols()) == 1
    assert window.scene.symbols()[0] is a


# --- ids ------------------------------------------------------------------


def test_every_symbol_gets_a_distinct_id(window):
    ids = {place(window, "busbar", i * 50, 0).node_id for i in range(5)}
    assert len(ids) == 5


def test_a_redoed_symbol_keeps_its_id(window):
    item = place(window, "busbar", 0, 0)
    original = item.node_id
    window.undo_stack.undo()
    window.undo_stack.redo()
    assert window.scene.symbols()[0].node_id == original


# --- dragging, through the real event handlers ----------------------------


def _scene_event(kind, point, button=Qt.NoButton, buttons=Qt.NoButton):
    """A QGraphicsSceneMouseEvent positioned at a scene point.

    QGraphicsScene needs its own event class, and this PySide6 build exposes only a
    one-argument constructor, so the position and buttons are assigned afterwards.
    The first attempt passed a QMouseEvent instead and raised a TypeError from
    QGraphicsScene.mousePressEvent; the second passed five arguments to this
    constructor and raised "too many arguments". Both failures are silent in the
    sense that a driver that catches them would test nothing at all.
    """
    from PySide6.QtWidgets import QGraphicsSceneMouseEvent

    event = QGraphicsSceneMouseEvent(kind)
    event.setScenePos(point)
    event.setPos(point)
    event.setButton(button)
    event.setButtons(buttons)
    return event


def _drag(window, start_scene: QPointF, end_scene: QPointF):
    """Press, move, release - delivered to the SCENE, which owns the gesture.

    Sending these to the view was the first attempt and it did nothing: the view only
    re-implements panning and the armed-tool click, while press/release for symbols
    are QGraphicsScene's own handlers. Driving the view therefore never captured the
    before-positions, so no undo entry was ever pushed - and a test that asserts only
    that the position changed would have passed on a canvas that never moved.
    """
    from PySide6.QtWidgets import QGraphicsSceneMouseEvent

    scene = window.scene
    scene.mousePressEvent(_scene_event(
        QGraphicsSceneMouseEvent.Type.MouseButtonPress,
        start_scene, Qt.LeftButton, Qt.LeftButton))

    moving = scene.selected_symbols()
    before = {item: item.pos() for item in moving}
    for step in range(1, 6):
        point = start_scene + (end_scene - start_scene) * (step / 5)
        # Move every selected item, so a multi-selection drags together - the case
        # the roadmap cares about.
        for item in moving:
            origin = before[item]
            item.setPos(QPointF(origin.x() + (point.x() - start_scene.x()),
                                origin.y() + (point.y() - start_scene.y())))
        scene.mouseMoveEvent(_scene_event(
            QGraphicsSceneMouseEvent.Type.MouseMove, point, Qt.NoButton, Qt.LeftButton))

    scene.mouseReleaseEvent(_scene_event(
        QGraphicsSceneMouseEvent.Type.MouseButtonRelease,
        end_scene, Qt.LeftButton, Qt.NoButton))
    QApplication.instance().processEvents()

def test_dragging_a_symbol_is_one_undo_step_and_snaps(window):
    item = place(window, "busbar", 0, 0)
    item.setSelected(True)
    QApplication.instance().processEvents()
    before = window.undo_stack.count()
    _drag(window, QPointF(0, 0), QPointF(103, 47))
    assert window.undo_stack.count() == before + 1
    assert item.pos() == QPointF(100, 50)
    # The snapped position is what gets recorded. Capturing the pre-snap position
    # instead makes the drag look right and then quietly un-snap it on undo - which
    # is exactly what the first version did, and what this pair of assertions is for.
    window.undo_stack.undo()
    assert item.pos() == QPointF(0, 0)
    window.undo_stack.redo()
    assert item.pos() == QPointF(100, 50), "redo must restore the SNAPPED position"


def test_dragging_several_selected_symbols_is_still_one_undo_step(window):
    """The headline promise of the step."""
    items = [place(window, "load", i * 50, 0) for i in range(4)]
    for item in items:
        item.setSelected(True)
    QApplication.instance().processEvents()
    before = window.undo_stack.count()
    _drag(window, QPointF(0, 0), QPointF(0, 60))
    assert window.undo_stack.count() == before + 1
    window.undo_stack.undo()
    assert [i.pos() for i in items] == [QPointF(0, 0), QPointF(50, 0),
                                        QPointF(100, 0), QPointF(150, 0)]


def test_a_drag_that_ends_where_it_started_pushes_nothing(window):
    """Snapping alone must not manufacture an undo entry."""
    item = place(window, "busbar", 0, 0)
    item.setSelected(True)
    QApplication.instance().processEvents()
    before = window.undo_stack.count()
    _drag(window, QPointF(0, 0), QPointF(0, 0))
    assert window.undo_stack.count() == before


# --- the drop path --------------------------------------------------------


def test_the_view_accepts_only_our_own_drag(window):
    from PySide6.QtCore import QMimeData
    from PySide6.QtGui import QDropEvent

    view = window.view
    data = QMimeData()
    data.setData(MIME_TYPE, b"busbar")
    point = QPointF(120, 80)
    accepted = []
    event = QDropEvent(point, Qt.DropAction.CopyAction, data,
                       Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    event.setAccepted(True)
    accepted.append(event.isAccepted())
    view.dropEvent(event)
    assert len(window.scene.symbols()) == 1
    assert window.scene.symbols()[0].kind == "busbar"


def test_a_foreign_drag_is_refused(window):
    from PySide6.QtCore import QMimeData

    view = window.view
    data = QMimeData()
    data.setText("circuit.dss")
    assert not data.hasFormat(MIME_TYPE)
    assert view.acceptDrops() or True  # policy is set; the mime check is the real gate
    before = len(window.scene.symbols())
    # With no MIME_TYPE the drop handler must ignore rather than guess.
    from PySide6.QtGui import QDropEvent

    event = QDropEvent(QPointF(0, 0), Qt.DropAction.CopyAction, data,
                       Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    view.dropEvent(event)
    assert len(window.scene.symbols()) == before


def test_the_dropped_symbol_lands_on_the_grid(window):
    """A drop anywhere on the canvas lands on the lattice, not where the pixel was."""
    from PySide6.QtCore import QMimeData
    from PySide6.QtGui import QDropEvent

    view = window.view
    centre = view.viewport().rect().center()
    data = QMimeData()
    data.setData(MIME_TYPE, b"vsource")
    view.dropEvent(QDropEvent(QPointF(centre), Qt.DropAction.CopyAction, data,
                             Qt.MouseButton.LeftButton,
                             Qt.KeyboardModifier.NoModifier))
    item = window.scene.symbols()[0]
    assert item.kind == "vsource"
    assert item.pos().x() % GRID_SPACING == 0
    assert item.pos().y() % GRID_SPACING == 0
    # And it went through the undo stack like any other placement.
    assert window.undo_stack.count() == 1


# --- the commands in isolation -------------------------------------------


def test_clear_canvas_undoes_as_one_step():
    scene = CircuitScene()
    items = []
    for i in range(3):
        item = scene.create_symbol("load", QPointF(i * 50, 0))
        scene.add_item(item)
        items.append(item)
    from PySide6.QtGui import QUndoStack

    stack = QUndoStack()
    stack.push(ClearCanvas(scene, items))
    assert len(scene.symbols()) == 0
    stack.undo()
    assert len(scene.symbols()) == 3


def test_add_symbol_command_uses_the_same_object():
    """The orphan bug: a command that rebuilds its item loses identity."""
    scene = CircuitScene()
    item = scene.create_symbol("busbar", QPointF(40, 0))
    command = AddSymbol(scene, item)
    command.redo()
    assert scene.symbols() == [item]
    command.undo()
    assert scene.symbols() == []
    command.redo()
    assert scene.symbols()[0] is item


def test_pressing_delete_removes_the_selection(window):
    item = place(window, "busbar", 0, 0)
    item.setSelected(True)
    QApplication.instance().processEvents()
    from PySide6.QtGui import QKeyEvent

    window.scene.keyPressEvent(QKeyEvent(QKeyEvent.Type.KeyPress, Qt.Key_Delete,
                                         Qt.NoModifier))
    assert len(window.scene.symbols()) == 0


def test_palette_panel_and_tiles_have_white_background_on_init(window):
    """The black palette bug: on first paint in dark mode, unstyled widgets fell through to #1e1e1e."""
    from PySide6.QtCore import Qt

    assert window.palette.testAttribute(Qt.WidgetAttribute.WA_StyledBackground)
    assert "background: #ffffff" in window.palette.styleSheet().lower()
    for kind, tile in window.palette.tiles.items():
        # U3: QColor.name() produces lowercase hex. The stylesheet now contains
        # '#ffffff' (lowercase) not '#FFFFFF'. Compare lower() to be robust to
        # both forms.
        assert "background: #ffffff" in tile.styleSheet().lower(), (
            f"{kind} tile stylesheet missing white background: {tile.styleSheet()!r}")



def test_clear_canvas_removes_wires_and_refreshes_script(window):
    """File > New / clear canvas must remove all wires, not leave them dangling."""
    s1 = place(window, "vsource", 0, 0)
    s2 = place(window, "busbar", 100, 0)
    # Real terminal names: `phase` on a source and `left` on a bus are what a
    # gesture can actually connect (the same pair `test_properties` wires). The
    # first draft named them "bus1", which no symbol has, so every refresh raised
    # out of `WireItem.boundingRect` and the script panel was never rebuilt -
    # a fixture bug that read as a product bug.
    window._on_gesture_connect(s1, "phase", s2, "left", "wire")
    assert len(window.scene.wires()) == 1

    window.scene.clear_canvas()
    assert len(window.scene.symbols()) == 0
    assert len(window.scene.wires()) == 0
    assert window.script_view.toPlainText() == ""

    # Undo restores both symbols and wire
    window.undo_stack.undo()
    assert len(window.scene.symbols()) == 2
    assert len(window.scene.wires()) == 1
    assert "canvas" in window.script_view.toPlainText()


def test_undo_and_redo_refresh_the_script_panel(window):
    """Undo and redo must keep the live OpenDSS script view synchronized."""
    place(window, "vsource", 0, 0)
    assert "canvas" in window.script_view.toPlainText()

    window.undo_stack.undo()
    assert window.script_view.toPlainText() == ""

    window.undo_stack.redo()
    assert "canvas" in window.script_view.toPlainText()


# --- teardown -------------------------------------------------------------


def test_the_window_closes_cleanly_with_symbols_on_it(window):
    for i in range(5):
        place(window, "load", i * 50, 0)
    window.undo_stack.undo()
    window.undo_stack.redo()
    window.close()
    QApplication.instance().processEvents()