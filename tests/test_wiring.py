"""ROADMAP step 9 - wiring.

The electrical meaning is not tested here. `core/designer/connectivity.py` already
has the union-find and the naming rules and has its own tests; what is tested here is
that the *drawing* wires up correctly and that the bus names shown on the canvas are
the ones connectivity actually derived, rather than something the GUI invented.

The two promises worth stating: a wire is ONE undo step, and a wire holds a reference
to its two symbols so dragging one drags the wire with it. The second is the one that
is easy to get wrong and obvious the moment it is.
"""
from __future__ import annotations

import os

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QPointF  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from app.commands import ConnectEdge, DeleteWires  # noqa: E402
from app.editor_window import EditorWindow  # noqa: E402
from app.items_edge import TERMINAL_GRAB_RADIUS, WireItem, route, terminal_at  # noqa: E402
from app.scene import CircuitScene  # noqa: E402
from app.symbols import SYMBOLS  # noqa: E402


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
    window._arm_tool(kind)
    return window._place_armed_symbol(QPointF(x, y))


def connect(window, a, a_term, b, b_term):
    """Wire two terminals the way the Wire tool does."""
    window._on_canvas_click(a.scenePos() + a.terminal(a_term))
    window._on_canvas_click(b.scenePos() + b.terminal(b_term))
    app = QApplication.instance()
    app.processEvents()


# --- nearby clicks, not pixel-perfect ones ---------------------------------
#
# The owner's complaint: clicking a terminal has to be exact, and a click NEAR one
# should connect instead - at both ends of the wire, for every element, a source to
# a bus included.
#
# These drive the real view handlers rather than calling `_on_canvas_click`, because
# the bug lived in the view: a release that landed ON a symbol was discarded before
# the window heard about it, and a press near a terminal became a pan. Calling the
# window's slot bypasses both, which is how the earlier wiring tests passed while the
# feature did not work for a human clicking on the canvas.


def _click_scene(window, scene_point, offset=None):
    """A real press+release at a point NEAR `scene_point`, through the view.

    `offset` is how far from the terminal the pointer lands. Zero is the
    pixel-perfect click that always worked; anything else is the case being fixed.
    """
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QMouseEvent

    app = QApplication.instance()
    view = window.view
    view.resize(900, 700)
    app.processEvents()
    at = QPointF(view.mapFromScene(scene_point + (offset or QPointF(0, 0))))
    for kind, buttons in (
            (QMouseEvent.Type.MouseButtonPress, Qt.MouseButton.NoButton),
            (QMouseEvent.Type.MouseButtonRelease, Qt.MouseButton.LeftButton)):
        event = QMouseEvent(kind, at, Qt.MouseButton.LeftButton, buttons,
                            Qt.KeyboardModifier.NoModifier)
        if kind == QMouseEvent.Type.MouseButtonPress:
            view.mousePressEvent(event)
        else:
            view.mouseReleaseEvent(event)
        app.processEvents()
    return at


def test_a_click_beside_a_terminal_wires_it_instead_of_being_ignored(window):
    """The bug. 12 units from the terminal, not 12 on it: it must still connect.

    12 units is inside even the OLD 14-unit grab radius, so the tolerance was wide
    enough already and it still did nothing - because the release landed inside the
    busbar and `mouseReleaseEvent` returned before emitting `left_clicked_at`. That
    is the "I have to click it exactly" report, and it is why the fix had to be in
    the release guard and not only in the radius.
    """
    from app.items_edge import TERMINAL_SNAP_PIXELS

    assert TERMINAL_SNAP_PIXELS > 12, (
        "this test is meant to sit well inside the snap radius")

    bus = place(window, "busbar", 0, 0)
    load = place(window, "load", 0, 200)
    app = QApplication.instance()

    _click_scene(window, bus.scenePos() + bus.terminal("tap"), QPointF(12, 0))
    _click_scene(window, load.scenePos() + load.terminal("top"), QPointF(0, -12))
    app.processEvents()

    assert len(window.scene.wires()) == 1, (
        "a click 12 units from each terminal did not wire them; a nearby click has "
        "to connect, not just an exact one")
    wire = window.scene.wires()[0]
    assert (wire.source, wire.source_terminal) == (bus, "tap")
    assert (wire.target, wire.target_terminal) == (load, "top")


def test_a_nearby_click_still_works_when_zoomed_out(window):
    """The same slop in scene units is a different slop on screen.

    Zooming out to see a whole feeder is exactly when a user aims from further
    away, so the tolerance has to be a number of PIXELS: 12 units is 12 px at 100%
    but 3 px at 25%. This is the case that says the radius must follow the zoom.
    """
    bus = place(window, "busbar", 0, 0)
    load = place(window, "load", 0, 200)
    app = QApplication.instance()
    window.view.resize(900, 700)
    window.view.resetTransform()
    window.view.scale(0.25, 0.25)
    app.processEvents()
    assert abs(window.view.transform().m11() - 0.25) < 1e-6

    _click_scene(window, bus.scenePos() + bus.terminal("tap"), QPointF(12, 0))
    _click_scene(window, load.scenePos() + load.terminal("top"), QPointF(0, -12))
    app.processEvents()

    assert len(window.scene.wires()) == 1, (
        "a nearby click stopped working once the user zoomed out to see the whole "
        "drawing")


def test_a_nearby_click_on_a_source_connects_it_to_a_bus(window):
    """The case the owner named: source to bus, neither click exact.

    A source's `phase` terminal sits ON its circle and a busbar's `tap` in the
    MIDDLE of the bar, so the two most natural places to click are both inside the
    artwork - the places the release guard used to throw away.
    """
    source = place(window, "vsource", -200, 0)
    bus = place(window, "busbar", 0, 0)
    app = QApplication.instance()
    window.view.resize(900, 700)
    app.processEvents()

    _click_scene(window, source.scenePos() + source.terminal("phase"), QPointF(0, 8))
    _click_scene(window, bus.scenePos() + bus.terminal("tap"), QPointF(-8, 4))
    app.processEvents()

    assert len(window.scene.wires()) == 1
    wire = window.scene.wires()[0]
    assert (wire.source, wire.source_terminal) == (source, "phase")
    assert (wire.target, wire.target_terminal) == (bus, "tap")
    assert window.scene.bus_names()[source.node_id] == window.scene.bus_names()[bus.node_id], (
        "a nearby click made a wire that does not actually merge the two buses")


def test_a_click_beside_a_terminal_does_not_start_a_pan(window):
    """In Drag mode a press near a terminal used to pan, and the click vanished.

    The Wire tool is the default and it clears `tool_armed`, so a press on BARE
    GRID within reach of a terminal met the pan conditions, the pan consumed the
    press, and the release returned early through the `_panning` branch. Nothing
    was wired and the canvas had moved: the tolerance could not be used anywhere a
    pan could start.

    The press is deliberately on bare grid, a few units past the bar's right-hand
    terminal and clear of its shape. A press ON the bar is blocked by the "over an
    item" test instead, which would make this pass with the fix removed - and a
    test that cannot fail is worse than no test.
    """
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QMouseEvent

    bus = place(window, "busbar", 0, 0)
    app = QApplication.instance()
    view = window.view
    view.resize(900, 700)
    window.set_drag_mode(True)
    app.processEvents()

    target = bus.scenePos() + bus.terminal("right") + QPointF(6, 0)
    away = QPointF(view.mapFromScene(target))
    assert view._over_item(away) is False, (
        "this test needs bare grid: a press on the bar is blocked by the 'over an "
        "item' test and would prove nothing")
    assert view.terminal_under_pointer(away) is not None, (
        "this test needs a press within snapping distance of a terminal")

    press = QMouseEvent(QMouseEvent.Type.MouseButtonPress, away,
                        Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton,
                        Qt.KeyboardModifier.NoModifier)
    view.mousePressEvent(press)
    app.processEvents()
    assert not view._panning, (
        "a press aimed at a terminal started a pan, and a pan eats the wiring click")

    # And the same press must actually go on to wire, which is the point: the pan
    # was not merely suppressed, the click was delivered.
    release = QMouseEvent(QMouseEvent.Type.MouseButtonRelease, away,
                          Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton,
                          Qt.KeyboardModifier.NoModifier)
    view.mouseReleaseEvent(release)
    app.processEvents()
    assert window.scene._wire_start is not None, (
        "the press no longer pans, but the release still wired nothing - the click "
        "has to be delivered, not merely un-panned")
    window.set_drag_mode(False)


def test_the_snap_radius_grows_as_the_view_zooms_out(window):
    """The tolerance is measured on screen, so it has to be read off the transform."""
    from app.items_edge import TERMINAL_GRAB_RADIUS

    view = window.view
    view.resetTransform()
    near = view.terminal_snap_radius()
    view.scale(0.25, 0.25)
    far = view.terminal_snap_radius()
    assert far > near, (
        "zooming out did not widen the snap radius, so nearby clicks get harder "
        "exactly when the user is looking at more of the drawing")
    # And never below the floor, or two terminals of one element become ambiguous.
    view.scale(8.0, 8.0)
    assert view.terminal_snap_radius() >= TERMINAL_GRAB_RADIUS


def test_a_click_far_from_every_terminal_still_wires_nothing(window):
    """Generous is not unlimited: empty canvas far from everything stays empty."""
    from app.items_edge import TERMINAL_SNAP_PIXELS

    place(window, "busbar", 0, 0)
    place(window, "load", 0, 200)
    app = QApplication.instance()
    window.view.resize(900, 700)
    app.processEvents()

    _click_scene(window, QPointF(3000, 3000))
    app.processEvents()
    assert window.scene._wire_start is None, (
        "a click in the middle of empty canvas started a wire; the snap has to "
        f"stay a radius, not a blanket (it is {TERMINAL_SNAP_PIXELS:.0f} px)")
    assert len(window.scene.wires()) == 0


def test_the_wire_preview_points_at_the_terminal_the_click_will_take(window):
    """The slack has to be VISIBLE, or "it took my nearby click" is a happy accident.

    With a generous tolerance the pointer and the wire's landing point are up to
    24 px apart on screen. A rubber band that stopped at the pointer would disagree
    with the click about where the wire goes, so the user cannot tell what they are
    about to connect until after they have clicked. The preview aims at the terminal
    the click will actually take, which is what makes the tolerance discoverable.
    """
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QMouseEvent

    bus = place(window, "busbar", 0, 0)
    app = QApplication.instance()
    view = window.view
    view.resize(900, 700)
    app.processEvents()

    view.set_preview_wire((bus, "tap"))
    nearby = QPointF(view.mapFromScene(bus.scenePos() + QPointF(12, 6)))
    move = QMouseEvent(QMouseEvent.Type.MouseMove, nearby,
                       Qt.MouseButton.NoButton, Qt.MouseButton.NoButton,
                       Qt.KeyboardModifier.NoModifier)
    view.mouseMoveEvent(move)
    app.processEvents()

    assert view.preview_end() == bus.scenePos() + bus.terminal("tap"), (
        "the rubber band stopped at the pointer instead of at the terminal the "
        "click will take, so it does not show what is about to be wired")
    # And the pointer really was somewhere else, or this test proves nothing.
    assert view._last_mouse_scene != bus.scenePos() + bus.terminal("tap")

    # Far from any terminal it falls back to the pointer, which is the old
    # behaviour and the right one: nothing is being snapped to.
    away = QPointF(view.mapFromScene(QPointF(3000, 3000)))
    move = QMouseEvent(QMouseEvent.Type.MouseMove, away,
                       Qt.MouseButton.NoButton, Qt.MouseButton.NoButton,
                       Qt.KeyboardModifier.NoModifier)
    view.mouseMoveEvent(move)
    app.processEvents()
    assert view.preview_end() == QPointF(3000, 3000), (
        "with nothing to snap to, the preview must follow the pointer as before")


def test_an_exact_tie_is_broken_towards_the_free_terminal(window):
    """Free beats nearer ONLY as a tie-break, and the tie is real here.

    Free-first as an outright override would be worse than the problem it solves:
    every terminal of a fully wired busbar is used, so a click on that bar would
    reach across and grab a NEIGHBOURING element's terminal. Distance stays the
    primary rule; free-ness decides only when two terminals are equally close,
    which is what stops the answer depending on the order the scene happens to
    list its symbols in.
    """
    bus = place(window, "busbar", 0, 0)
    load = place(window, "load", 0, 200)
    app = QApplication.instance()
    window.view.resize(900, 700)
    app.processEvents()
    connect(window, bus, "right", load, "top")
    assert len(window.scene.wires()) == 1
    assert "right" not in bus.free_terminals(), "the fixture did not take `right`"

    # Dead between `tap` (x=0, free) and `right` (x=40, used): 20 units from each,
    # computed from the terminals rather than typed in, so it survives a redraw.
    midpoint = QPointF((bus.terminal("tap").x() + bus.terminal("right").x()) / 2.0, 0)
    _click_scene(window, bus.scenePos() + midpoint)
    app.processEvents()

    started = window.scene._wire_start
    assert started is not None, "the click between the two terminals wired nothing"
    assert started[1] == "tap", (
        f"an exact tie landed on {started[1]!r}; the free end should win it")

    # And the same point once `tap` is ALSO taken must fall back rather than refuse.
    # The bar's third terminal (`left`) stays free, so this also proves the
    # tie-break never turns into a rule that rejects wired terminals: a fully
    # wired element is still clickable, it just prefers whichever end is nearer.
    window.scene.cancel_wire()
    connect(window, bus, "tap", place(window, "load", 0, 400), "top")
    assert "tap" not in bus.free_terminals(), "the fixture did not take `tap`"
    _click_scene(window, bus.scenePos() + midpoint)
    app.processEvents()
    started = window.scene._wire_start
    assert started is not None, (
        "with `tap` taken, a click between `tap` and `right` wired nothing at all")
    # Both are wired now and both are 20 away, so WHICH one is arbitrary - the
    # busbar's terminals are one electrical node. What matters is that a click on
    # a fully wired element is still offered something: the tie-break is a
    # preference between candidates, never a filter that refuses used terminals.
    assert started[1] in ("tap", "right"), (
        f"the click landed on {started[1]!r}, which is neither of the two terminals "
        "it was aimed between")


# --- routing --------------------------------------------------------------


def test_level_terminals_get_a_straight_line():
    """An L between two level terminals would be a pointless jog."""
    points = route(QPointF(0, 0), QPointF(100, 0))
    assert len(points) == 2


def test_uneven_terminals_get_an_orthogonal_route():
    points = route(QPointF(0, 0), QPointF(100, 60))
    assert len(points) == 3
    # Every leg is axis-aligned: a diagonal leg is what makes a one-line diagram
    # unreadable, because the eye cannot tell what it crosses.
    for a, b in zip(points, points[1:]):
        assert a.x() == b.x() or a.y() == b.y()


def test_the_route_starts_and_ends_where_asked():
    start, end = QPointF(-30, 0), QPointF(40, 70)
    points = route(start, end)
    assert points[0] == start
    assert points[-1] == end


# --- terminal picking -----------------------------------------------------


def test_terminal_under_finds_a_terminal_the_click_is_on(window):
    a = place(window, "busbar", 0, 0)
    assert window.scene.terminal_under(a.scenePos() + a.terminal("tap"))[1] == "tap"


def test_terminal_under_returns_nothing_out_in_the_middle_of_nothing(window):
    place(window, "busbar", 0, 0)
    assert window.scene.terminal_under(QPointF(3000, 3000)) is None


def test_the_nearest_terminal_wins(window):
    """Not the first one found - the closest one, so a click is never ambiguous."""
    a = place(window, "busbar", 0, 0)
    left = a.scenePos() + a.terminal("left")
    right = a.scenePos() + a.terminal("right")
    # A click 3 units from `right` and 77 from `left` must pick `right`.
    near_right = right - QPointF(3, 0)
    assert window.scene.terminal_under(near_right)[1] == "right"


def test_a_source_neutral_is_offered_for_grounding(window):
    """A source neutral is a real terminal that can connect to ground."""
    a = place(window, "vsource", 0, 0)
    neutral = a.scenePos() + a.terminal("neutral")
    assert "neutral" not in a.UNWIREABLE
    assert window.scene.terminal_under(neutral)[1] == "neutral"
    assert window.scene.terminal_under(a.scenePos() + a.terminal("phase")) is not None


def test_palette_ground_wires_to_delta_neutral_as_an_electrical_connection(window):
    from core.designer.compiler import compile_circuit

    source = place(window, "vsource", -100, 0)
    bus = place(window, "busbar", -100, 100)
    capacitor = place(window, "capacitor", 0, 0)
    capacitor.params.update({"conn": "delta", "phases": 3})
    ground = place(window, "ground", 40, 40)

    connect(window, source, "phase", bus, "tap")
    connect(window, bus, "right", capacitor, "top")
    connect(window, capacitor, "bottom", ground, "terminal")
    circuit = window.scene.to_circuit()
    result = compile_circuit(circuit)

    assert any(edge.sourceHandle == "neutral" and edge.targetHandle == "t1"
               for edge in circuit.edges)
    assert f"{capacitor.node_id}:neutral" in result.connectivity.grounded_terminals
    capacitor_command = next(
        command for command in result.commands
        if command.lower().startswith("new capacitor.")
    )
    assert "conn=wye" in capacitor_command.lower()


def test_the_grab_radius_is_bigger_than_one_grid_step(window):
    """A radius under the grid spacing could not be aimed at without pixel precision."""
    assert TERMINAL_GRAB_RADIUS >= 10


# --- drawing a wire -------------------------------------------------------


def test_two_clicks_make_one_wire(window):
    a = place(window, "vsource", -200, 0)
    b = place(window, "busbar", 0, 0)
    connect(window, a, "phase", b, "left")
    assert len(window.scene.wires()) == 1


def test_a_wire_is_one_undo_step(window):
    a = place(window, "vsource", -200, 0)
    b = place(window, "busbar", 0, 0)
    before = window.undo_stack.count()
    connect(window, a, "phase", b, "left")
    assert window.undo_stack.count() == before + 1
    window.undo_stack.undo()
    assert len(window.scene.wires()) == 0
    window.undo_stack.redo()
    assert len(window.scene.wires()) == 1


def test_the_undo_name_says_what_was_wired(window):
    a = place(window, "vsource", -200, 0)
    b = place(window, "busbar", 0, 0)
    connect(window, a, "phase", b, "left")
    assert "vsource" in window.undo_stack.undoText()
    assert "busbar" in window.undo_stack.undoText()


def test_clicking_the_same_terminal_twice_cancels(window):
    a = place(window, "busbar", 0, 0)
    window._on_canvas_click(a.scenePos() + a.terminal("left"))
    window._on_canvas_click(a.scenePos() + a.terminal("left"))
    assert len(window.scene.wires()) == 0


@pytest.mark.parametrize("kind", ["vsource", "busbar", "load", "transformer",
                                  "capacitor", "reactor", "regulator", "breaker",
                                  "generator", "pvsystem", "storage", "fuse",
                                  "recloser", "relay"])
def test_a_symbol_cannot_be_wired_to_its_own_terminal(window, kind):
    """hv->lv, phase->neutral, in->out: every palette element with two or more
    terminals refuses a wire from one of its terminals to another of its own."""
    symbol = place(window, kind, 0, 0)
    names = symbol.terminal_names()
    if len(names) < 2:
        pytest.skip(f"{kind} has only one terminal")
    before = len(window.scene.wires())
    connect(window, symbol, names[0], symbol, names[1])
    assert len(window.scene.wires()) == before


def test_clicking_empty_canvas_cancels_a_half_drawn_wire(window):
    a = place(window, "busbar", 0, 0)
    b = place(window, "load", 200, 0)
    window._on_canvas_click(a.scenePos() + a.terminal("left"))
    assert window.scene._wire_start is not None
    window._on_canvas_click(QPointF(5000, 5000))
    assert window.scene._wire_start is None
    assert len(window.scene.wires()) == 0


def test_deleting_a_wire_is_one_undo_step(window):
    a = place(window, "busbar", 0, 0)
    b = place(window, "load", 200, 0)
    connect(window, a, "left", b, "top")
    before = window.undo_stack.count()
    window.undo_stack.push(DeleteWires(window.scene, window.scene.wires()))
    assert window.undo_stack.count() == before + 1
    assert len(window.scene.wires()) == 0
    window.undo_stack.undo()
    assert len(window.scene.wires()) == 1


# --- a wire follows its symbols ------------------------------------------


def test_dragging_a_symbol_drags_its_wire(window):
    """The whole reason a wire holds references rather than coordinates."""
    a = place(window, "busbar", 0, 0)
    b = place(window, "load", 200, 0)
    connect(window, a, "left", b, "top")
    wire = window.scene.wires()[0]
    expected = wire.points()

    b.setPos(QPointF(200, 120))
    moved = wire.points()
    assert moved[0] == expected[0], "the bus end must not move"
    assert moved[-1] != expected[-1], "the load end must have followed the load"
    assert moved[-1] == b.scenePos() + b.terminal("top")


def test_a_wire_reports_a_usable_bounding_rect_after_a_move(window):
    a = place(window, "busbar", 0, 0)
    b = place(window, "load", 200, 0)
    connect(window, a, "left", b, "top")
    wire = window.scene.wires()[0]
    b.setPos(QPointF(-300, -250))
    rect = wire.boundingRect()
    assert rect.contains(wire.points()[0])
    assert rect.contains(wire.points()[-1])


def test_a_wire_hit_area_is_a_thin_band_not_a_box(window):
    """A wire covering a neighbouring terminal makes selecting that symbol a gamble."""
    a = place(window, "busbar", 0, 0)
    b = place(window, "load", 200, 0)
    connect(window, a, "left", b, "top")
    wire = window.scene.wires()[0]
    assert not wire.shape().isEmpty()
    # The hit area hugs the route: its own bounding box is a sliver of the area a
    # naive full-rectangle hit area would claim.
    band = wire.shape().boundingRect()
    assert band.height() < 20, f"hit area is {band.height()} tall, not a band"
    # And a point well off the route is not in it.
    start = wire.points()[0]
    assert not wire.shape().contains(QPointF(start.x(), start.y() + 40))


# --- bus naming -----------------------------------------------------------


def test_wiring_derives_a_bus_name_from_connectivity(window):
    """The name on the canvas must be the one connectivity.py derived."""
    a = place(window, "vsource", -200, 0)
    b = place(window, "busbar", 0, 0)
    assert b.bus_name is None, "an unwired busbar has no bus"
    connect(window, a, "phase", b, "left")
    result = window.scene.connectivity_result()
    assert b.bus_name == result.node_buses[b.node_id][0]


def test_two_symbols_on_one_wire_share_a_bus(window):
    a = place(window, "vsource", -200, 0)
    b = place(window, "busbar", 0, 0)
    c = place(window, "load", 0, 80)
    connect(window, a, "phase", b, "left")
    connect(window, b, "tap", c, "top")
    buses = window.scene.bus_names()
    assert buses[a.node_id] == buses[c.node_id], "a wire merges the two buses"


def test_a_busbars_own_terminals_are_already_one_bus(window):
    """Left, tap and right of a busbar are the same electrical node without a wire."""
    b = place(window, "busbar", 0, 0)
    c = place(window, "load", 0, 80)
    connect(window, b, "left", c, "top")
    buses = window.scene.bus_names()
    assert buses[b.node_id] == buses[c.node_id]
    # And tapping on the far side is the same bus.
    d = place(window, "load", 0, -80)
    connect(window, b, "right", d, "top")
    assert window.scene.bus_names()[d.node_id] == buses[b.node_id]


def test_undoing_a_wire_undoes_the_bus_it_merged(window):
    a = place(window, "vsource", -200, 0)
    b = place(window, "busbar", 0, 0)
    connect(window, a, "phase", b, "left")
    merged = window.scene.bus_names()
    assert merged[a.node_id] == merged[b.node_id]
    window.undo_stack.undo()
    after = window.scene.bus_names()
    assert after[a.node_id] != after[b.node_id], (
        "undoing the wire must re-derive the buses, not leave them merged")


# --- the drawn name -> the model's handle ---------------------------------


@pytest.mark.parametrize("kind,expected", [
    ("transformer", {"hv": "t1", "lv": "t2"}),
    ("regulator", {"in": "t1", "out": "t2"}),
    ("capacitor", {"top": "t1", "bottom": "neutral"}),
    ("line", {"from": "t1", "to": "t2"}),
])
def test_drawn_terminal_names_map_to_model_handles(kind, expected):
    """The symbols name terminals for a reader; the model uses t1/t2."""
    cls = SYMBOLS[kind]
    for drawn, handle in expected.items():
        assert cls.model_handle(drawn) == handle


def test_an_unlisted_terminal_falls_back_to_t1():
    assert SYMBOLS["load"].model_handle("top") == "t1"


def test_the_circuit_built_from_the_canvas_uses_model_handles(window):
    """The bridge to connectivity.py must emit handles the model recognises."""
    a = place(window, "transformer", 0, 0)
    b = place(window, "load", 200, 0)
    connect(window, a, "lv", b, "top")
    circuit = window.scene.to_circuit()
    edge = circuit.edges[0]
    assert edge.sourceHandle == "t2", "lv must reach the model as t2"
    assert edge.targetHandle == "t1"


def test_a_wire_merges_and_a_line_does_not(window):
    """The one electrical difference between the two edge types.

    A *wire* is pure connectivity; a *line* is an OpenDSS Line object with its own
    impedance, so its two ends stay on separate buses.
    """
    a = place(window, "busbar", 0, 0)
    b = place(window, "load", 0, 80)
    connect(window, a, "left", b, "top")
    assert window.scene.bus_names()[a.node_id] == window.scene.bus_names()[b.node_id]

    window._on_new()
    window.undo_stack.clear()
    c = place(window, "busbar", 0, 0)
    d = place(window, "load", 0, 80)
    window.scene.wire_type = "line"
    connect(window, c, "left", d, "top")
    assert window.scene.bus_names()[c.node_id] != window.scene.bus_names()[d.node_id]
    window.scene.wire_type = "wire"


# --- the command in isolation --------------------------------------------


def test_connect_edge_command_round_trips():
    scene = CircuitScene()
    a = scene.create_symbol("busbar", QPointF(0, 0))
    scene.add_item(a)
    b = scene.create_symbol("load", QPointF(200, 0))
    scene.add_item(b)
    command = ConnectEdge(scene, a, "left", b, "top")
    command.redo()
    assert len(scene.wires()) == 1
    command.undo()
    assert len(scene.wires()) == 0
    command.redo()
    assert len(scene.wires()) == 1
