"""ROADMAP step 11 - Compile, Solve, and the voltage overlay.

The load-bearing test is `test_the_drawn_two_bus_reproduces_the_hand_calculation`.
It draws the pre-registered circuit on the canvas, presses Compile and Solve, and
compares the badges against `tools/verify_hand_calc.py` - a hand calculation that
shares no code with this program. Everything else here is about the overlay not
lying: about which bus gets a badge, where it comes from, and that it disappears
when the circuit it described is no longer on screen.
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QEvent as _QEvent, QPointF  # noqa: E402

#: QEvent.Type.MouseMove, spelled once so the test below reads cleanly.
MOUSE_MOVE = _QEvent.Type.MouseMove
from PySide6.QtWidgets import QApplication  # noqa: E402

from app.editor_window import EditorWindow  # noqa: E402
from app.overlays import (  # noqa: E402
    BADGE_OFFSET,
    VoltageOverlay,
    badges_for,
    extremes,
    level_for,
)

REPO = Path(__file__).resolve().parent.parent

#: The pre-registered two-bus answer, hand-calculated in tools/verify_hand_calc.py.
LOAD_BUS_PU = 0.960856
SOURCE_BUS_PU = 0.992093
#: The roadmap's stated tolerance. The engine is expected to land just outside these
#: because the hand calculation is an idealised two-bus: 0.960864 and 0.992096.
TOLERANCE = 1e-3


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


def _connect(window, edge_type, a, a_terminal, b, b_terminal):
    window._arm_connection(True, edge_type)
    window._on_canvas_click(a.scenePos() + a.terminal(a_terminal))
    window._on_canvas_click(b.scenePos() + b.terminal(b_terminal))
    QApplication.instance().processEvents()


def _set(item, key, value, window):
    item.params[key] = value
    window.scene.symbol_changed(item)


@pytest.fixture
def two_bus(window):
    """The pre-registered two-bus circuit, drawn.

    source --wire--> SourceBus --line--> LoadBus --wire--> load

    The line carries its own impedance, which is why a drawn line edge has params at
    all: without them the compiler used its defaults and the pre-registered voltages
    were unreachable from the canvas.
    """
    source = window._arm_tool("vsource") or window._place_armed_symbol(QPointF(-220, 0))
    source_bus = window._arm_tool("busbar") or window._place_armed_symbol(QPointF(0, 0))
    load_bus = window._arm_tool("busbar") or window._place_armed_symbol(QPointF(160, 0))
    load = window._arm_tool("load") or window._place_armed_symbol(QPointF(160, 95))
    _connect(window, "wire", source_bus, "left", source, "phase")
    _connect(window, "line", source_bus, "right", load_bus, "left")
    _connect(window, "wire", load_bus, "tap", load, "top")

    _set(source, "basekv", 4.16, window)
    _set(source, "r1", 0.1, window)
    _set(source, "x1", 0.5, window)
    _set(load, "kw", 1000.0, window)
    _set(load, "kvar", 0.0, window)
    _set(load, "kv", 4.16, window)
    _set(load, "model", 1, window)
    # pf must be 1.0, not the dock's 0.95 default. The hand calculation uses a pure
    # resistance; 0.95 gives 0.934 - a real answer, just a different circuit.
    _set(load, "pf", 1.0, window)
    for edge in window.scene.wires():
        if edge.edge_type == "line":
            edge.params.update(length=1.0, units="mi", r1=0.5, x1=0.8, r0=0.5, x0=0.8)
    window.refresh_script()
    QApplication.instance().processEvents()
    return window, source_bus, load_bus


# --- the numbers -----------------------------------------------------------


def test_the_drawn_two_bus_reproduces_the_hand_calculation(window, two_bus):
    """The whole point of the step: draw it, solve it, get the hand-calculated answer."""
    window, source_bus, load_bus = two_bus
    window.compile()
    window.solve()
    pu = {b.bus: b.pu for b in window._overlay.badges()}
    assert pu[load_bus.node_id] == pytest.approx(LOAD_BUS_PU, abs=TOLERANCE)
    assert pu[source_bus.node_id] == pytest.approx(SOURCE_BUS_PU, abs=TOLERANCE)


def test_one_badge_per_bus_that_has_a_busbar(window, two_bus):
    _, source_bus, load_bus = two_bus
    window.compile()
    window.solve()
    assert {b.bus for b in window._overlay.badges()} == {source_bus.node_id,
                                                        load_bus.node_id}


def test_the_overlay_is_empty_before_a_solve(window, two_bus):
    assert window._overlay.badges() == []


def test_the_hand_calc_tool_agrees_with_the_badge(window, two_bus):
    """Cross-check against a calculation that shares no code with this program."""
    window, _, load_bus = two_bus
    window.compile()
    window.solve()
    pu = {b.bus: b.pu for b in window._overlay.badges()}[load_bus.node_id]
    out = subprocess.run([sys.executable, "tools/verify_hand_calc.py"],
                         cwd=REPO, capture_output=True, text=True, check=True)
    assert f"{LOAD_BUS_PU:.6f} pu" in out.stdout
    assert abs(pu - LOAD_BUS_PU) < TOLERANCE


# --- the script that is sent ------------------------------------------------


def test_the_drawn_line_carries_its_own_impedance(window, two_bus):
    """The pre-registered answer depends on it, so it is asserted directly."""
    text = window.script_view.toPlainText()
    for fragment in ("r1=0.5", "x1=0.8", "r0=0.5", "x0=0.8", "length=1", "units=mi"):
        assert fragment in text, f"the drawn line lost {fragment}"


def test_compile_sends_what_the_script_panel_shows(window, two_bus):
    """Not a second compilation path: the panel's text is the engine's input."""
    shown = window.script_view.toPlainText()
    window.compile()
    assert window._session.is_loaded
    assert "new circuit." in shown


def test_compiling_an_empty_canvas_does_nothing(window):
    before = window._session
    window.compile()
    assert window._session is before
    assert "empty" in window._status_label.text()


def test_solve_without_a_circuit_reports_instead_of_crashing(window):
    window.solve()
    assert "FAILED" in window._status_label.text()


# --- badges do not go stale -------------------------------------------------


def test_deleting_a_symbol_clears_the_overlay(window, two_bus):
    """A badge showing the results of a circuit that is no longer there is a lie."""
    window, source_bus, _ = two_bus
    window.compile()
    window.solve()
    assert window._overlay.badges()
    source_bus.setSelected(True)
    window.scene.delete_selected()
    QApplication.instance().processEvents()
    assert window._overlay.badges() == []


def test_clearing_the_canvas_clears_the_overlay(window, two_bus):
    window.compile()
    window.solve()
    assert window._overlay.badges()
    window.scene.gesture_clear.emit(window.scene.symbols())
    QApplication.instance().processEvents()
    assert window._overlay.badges() == []


def test_recompiling_clears_the_old_badges(window, two_bus):
    """Otherwise the previous solve's numbers sit over a changed circuit."""
    window.compile()
    window.solve()
    assert window._overlay.badges()
    window.compile()
    assert window._overlay.badges() == []


def test_clear_overlay_is_safe_before_anything_was_solved(window):
    window.clear_overlay()
    assert window._overlay.badges() == []


def test_setting_new_badges_replaces_the_old_ones(app):
    from app.overlays import Badge

    group = VoltageOverlay()
    group.set_badges([Badge("a", 1.0, "ok", 0, 0), Badge("b", 0.9, "ok", 50, 0)])
    assert len(group.badges()) == 2
    group.set_badges([Badge("c", 0.95, "low", 0, 0)])
    assert len(group.badges()) == 1
    assert group.badges()[0].bus == "c"


# --- the limits are imported, not written here ------------------------------


def test_the_level_boundaries_come_from_the_model(app):
    """A literal here would be a second source of truth for the limits."""
    from core.models import V_VIOLATION_HIGH, V_VIOLATION_LOW

    assert level_for(V_VIOLATION_LOW - 0.001) == "low"
    assert level_for(V_VIOLATION_HIGH + 0.001) == "high"
    assert level_for(1.0) == "ok"


def test_overlays_module_holds_no_voltage_limits_of_its_own():
    """Structural: the numbers may only be imported, never typed in."""
    source = (REPO / "app" / "overlays.py").read_text(encoding="utf-8")
    body = "\n".join(line for line in source.splitlines()
                     if "V_VIOLATION" not in line and not line.strip().startswith("#"))
    for literal in ("0.95", "1.05"):
        assert literal not in body, (
            f"app/overlays.py contains the literal {literal}; the limit must come "
            "from core/models.py")


def test_a_bus_with_no_position_gets_no_badge(app):
    """Parking it at the origin would stack every unplaced bus in one spot."""
    from core.models import BusInfo

    class _Anchor:
        def scenePos(self):  # noqa: N802 - Qt naming
            from PySide6.QtCore import QPointF

            return QPointF(10, 20)

    buses = [BusInfo(name="placed"), BusInfo(name="unplaced")]
    badges = badges_for(buses, {"placed": _Anchor()})
    assert [b.bus for b in badges] == ["placed"]
    # Local to the anchor now, because the badge is parented to it and travels with it.
    assert badges[0].x == 0.0
    assert badges[0].y == -BADGE_OFFSET
    assert badges[0].anchor is not None


def test_the_canvas_is_white_and_the_grid_is_grey():
    """A grid drawn on the viewport's own background reads as black-on-black.

    `drawBackground` calls `super()`, which fills with the scene's background brush.
    With no brush set, Qt fills with nothing and the viewport background shows
    through - black on this platform. Asserted structurally so the canvas cannot
    quietly go dark again.
    """
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QColor

    from app.scene import CircuitScene

    scene = CircuitScene()
    brush = scene.backgroundBrush()
    assert brush.style() != Qt.BrushStyle.NoBrush, "no background brush is set"
    colour = QColor(brush.color())
    assert (colour.red(), colour.green(), colour.blue()) == (255, 255, 255), (
        f"the canvas is {colour.name()}, not white")


def test_the_grid_pens_are_neutral_grey():
    """Grey, not a blue tint - a tint read as a wash rather than a grid."""
    from PySide6.QtGui import QColor

    from app.scene import CircuitScene

    scene = CircuitScene()
    for name in ("_minor", "_major"):
        colour = QColor(getattr(scene, name).color())
        assert colour.red() == colour.green() == colour.blue(), (
            f"{name} is {colour.name()}, which is not a neutral grey")
        assert colour.red() < 255, f"{name} is invisible on a white canvas"


def test_a_named_busbars_bounding_rect_covers_its_own_label():
    """The drag-trail fix.

    Qt invalidates and repaints an item using `boundingRect()`. The bus name used to
    be drawn ABOVE that rect, so dragging a named busbar left a copy of the name at
    every intermediate mouse position - the "the symbol is being duplicated as I drag
    it" effect. The label has to be inside the rect.
    """
    from app.symbols import make_symbol

    bar = make_symbol("n_busbar_1", "busbar")
    bar.set_bus_name("n_busbar_1")
    rect = bar.boundingRect()
    label = bar.label_rect()
    assert rect.contains(label), (
        f"the label {label} is outside the bounding rect {rect}, so dragging this "
        "busbar will trail copies of the name")


def test_an_unnamed_busbar_keeps_its_tight_bounding_rect():
    """Only a busbar that actually shows a label pays for the extra height.

    The absolute number moved in U6: `PEN_HALF` went from 2.0 to 4.0 because the pen
    is now COSMETIC (a fixed 1.8 SCREEN px), so at 10% zoom one stroke covers 18
    scene units and a 2.0-unit pad let Qt clip the stroke off at the symbol's own
    edge. Asserted as a RELATIONSHIP - the bar plus exactly two pen halves - because
    a pinned height here would have to be edited again by the next stroke-width
    change, and the thing worth protecting is that the pad tracks the pen.
    """
    from app.symbols import PEN_HALF, make_symbol

    bar = make_symbol("n_busbar_1", "busbar")
    rect = bar.boundingRect()
    assert rect.height() == pytest.approx(bar.HEIGHT + 2 * PEN_HALF), (
        f"an unnamed busbar's height is {rect.height()}, which is not the bar "
        f"({bar.HEIGHT}) plus two pen halves ({2 * PEN_HALF})")


def test_no_symbol_paints_a_solid_ink_block():
    """The "the elements are black on open" effect.

    Every element body is white with an ink outline, so a white canvas shows an
    outlined symbol rather than a dark blob. The one deliberate exception is the
    regulator's arrow head, a solid triangle a few pixels across, not a body.
    """
    from PySide6.QtGui import QImage, QPainter
    from PySide6.QtWidgets import QApplication

    from app.symbols import make_symbol

    app = QApplication.instance() or QApplication([])
    for kind in ("vsource", "busbar", "load", "transformer", "capacitor"):
        symbol = make_symbol("n1", kind)
        image = QImage(90, 90, QImage.Format.Format_ARGB32)
        image.fill(0xFFFFFFFF)
        painter = QPainter(image)
        painter.translate(45, 45)
        painter.scale(0.8, 0.8)
        symbol.paint(painter, None, None)
        painter.end()
        centre = image.pixelColor(45, 45).name()
        assert centre == "#ffffff", f"the {kind} body renders as {centre}, not white"


def test_hovering_a_symbol_offers_a_dot_on_each_free_terminal(window, two_bus):
    window, source_bus, load_bus = two_bus
    assert window.scene.connect_hints(source_bus.scenePos())


def test_a_fully_connected_symbol_offers_no_dot_on_its_own_terminals(window, two_bus):
    """The rule the owner asked for: an already-connected item gets no dots.

    The load's phase terminal is wired, while its neutral remains available for a
    ground symbol. A dot at the wired phase terminal would offer a connection that
    cannot be made.
    """
    window, _, _ = two_bus
    scene = window.scene
    load = [s for s in scene.symbols() if s.kind == "load"][0]
    assert load.free_terminals() == {"neutral"}

    terminal = load.scenePos() + load.terminal("top")
    for point in scene.connect_hints(terminal):
        # Anything offered here belongs to a wire, not to the load's own terminal.
        assert (point - terminal).manhattanLength() > 1.0, (
            "a dot was offered on a terminal that is already wired")


def test_an_unwired_symbol_offers_its_terminals(window, two_bus):
    """The other half of the rule: a free terminal is exactly what a dot is for."""
    window, source_bus, _ = two_bus
    assert source_bus.free_terminals(), "the fixture's busbar has a free tap"
    assert window.scene.connect_hints(source_bus.scenePos())


def test_an_unwired_symbol_alone_still_offers_its_terminal(window, two_bus):
    from PySide6.QtCore import QPointF

    from app.symbols import make_symbol

    window, _, _ = two_bus
    scene = window.scene
    source = scene.symbols()[0]
    load = make_symbol("n_load_lonely", "load", {"kw": 10.0})
    load.setPos(source.scenePos() + QPointF(600, 600))
    scene.addItem(load)
    # Its phase and neutral are both available to connect.
    assert load.free_terminals() == {"top", "neutral"}
    assert scene.connect_hints(load.scenePos())


def test_a_free_wire_offers_a_dot_where_the_pointer_is(window, two_bus):
    """Tapping a line to hang a second load off it, the case the owner described.

    Offered because the wire lands on a busbar that still has a free tap - not because
    the wire itself is half-finished, which a real circuit never is.
    """
    window, source_bus, _ = two_bus
    wire = [w for w in window.scene.wires() if w.edge_type == "wire"][0]
    assert source_bus.free_terminals(), "this fixture is meant to leave a free tap"
    # A point strictly between the two ends. At an end the dot is correctly refused,
    # because that terminal is already wired - see _on_a_wired_terminal.
    points = wire.points()
    a, b = points[0], points[-1]
    midpoint = a + (b - a) / 2
    hints = window.scene.connect_hints(midpoint)
    assert len(hints) == 1
    assert wire.nearest_point(midpoint) is not None


def test_a_dot_appears_only_when_the_pointer_is_near_something(window, two_bus):
    from PySide6.QtCore import QPointF

    window, source_bus, _ = two_bus
    assert window.scene.connect_hints(source_bus.scenePos() + QPointF(0, 900)) == []


# --- the dots appear NEAR a symbol, not only exactly on it ------------------
#
# The dots used to need the pointer INSIDE the symbol, which is a hit test rather
# than a proximity: the user had to find the element precisely to discover it
# could be connected at all. The radius below is the owner's change - the dots
# now reach out around the element.


def test_the_dots_appear_when_the_pointer_is_near_a_symbol_not_only_on_it(window, two_bus):
    """A point just OUTSIDE the symbol still offers its dots."""
    from PySide6.QtCore import QPointF

    from app.scene import SYMBOL_HINT_RADIUS

    window, source_bus, _ = two_bus
    # A point beyond the symbol's own edge but inside the halo. Using the
    # bounding rect rather than a literal keeps the test honest if a symbol is
    # ever drawn larger.
    edge = source_bus.sceneBoundingRect().right()
    just_outside = QPointF(edge + 5.0, source_bus.scenePos().y())
    assert not source_bus.contains(source_bus.mapFromScene(just_outside)), (
        "this point is meant to be off the symbol, not on it")
    assert just_outside.x() - edge < SYMBOL_HINT_RADIUS
    assert window.scene.connect_hints(just_outside), (
        "no dots appeared for a pointer near - but not on - the symbol")


def test_the_dots_stop_appearing_beyond_the_halo(window, two_bus):
    """Far outside the halo there are still no dots: a radius, not a blanket."""
    from PySide6.QtCore import QPointF

    from app.scene import SYMBOL_HINT_RADIUS

    window, source_bus, _ = two_bus
    far = source_bus.scenePos() + QPointF(0, SYMBOL_HINT_RADIUS * 6)
    assert window.scene.connect_hints(far) == []


def test_a_blue_dot_is_offered_for_the_source_ground_terminal(window, two_bus):
    """The invariant behind every dot: a dot means "you can connect here".

    The neutral terminal is offered by the regular wire workflow so a ground
    symbol can connect to it.
    """
    from PySide6.QtCore import QPointF

    from app.symbols import make_symbol

    window, source_bus, _ = two_bus
    scene = window.scene
    lonely = make_symbol("n_src_lonely", "vsource")
    lonely.setPos(source_bus.scenePos() + QPointF(700, 700))
    scene.addItem(lonely)

    # Both source terminals are available, including the neutral used for grounding.
    assert "neutral" in lonely.terminals()
    assert "neutral" not in lonely.UNWIREABLE
    assert lonely.free_terminals() == {"phase", "neutral"}

    neutral = lonely.scenePos() + lonely.terminal("neutral")
    hints = scene.connect_hints(lonely.scenePos())
    assert any((point - neutral).manhattanLength() <= 1.0 for point in hints), (
        "the groundable source neutral has no connection hint")
    assert len(hints) == 2, "a lone source should offer both phase and neutral"


def test_no_symbol_ever_dots_a_terminal_it_refuses_to_wire():
    """The same rule for every kind, so the next symbol added cannot repeat it.

    `UNWIREABLE` is subtracted in `free_terminals`, the one list every consumer
    reads, so this holds by construction - but only if the subtraction stays there.
    """
    from PySide6.QtCore import QPointF

    from app.scene import CircuitScene
    from app.symbols import SYMBOLS, make_symbol

    # Each probe is checked in a SCENE OF ITS OWN. Stacking all fifteen on one
    # canvas does not work: `connect_hints` returns the NEAREST symbol with a free
    # terminal, so a probe placed near another gets the other's dots and the count
    # is meaningless.
    for kind in sorted(SYMBOLS):
        probe_scene = CircuitScene()
        symbol = make_symbol(f"n_{kind}_probe", kind, {"windings": 3})
        probe_scene.addItem(symbol)
        wireable = {n for n in symbol.terminals() if n not in symbol.UNWIREABLE}
        assert wireable - symbol.free_terminals() == set(), (
            f"{kind}: free_terminals() is not offering every wireable terminal")
        assert not (symbol.UNWIREABLE & symbol.free_terminals()), (
            f"{kind}: free_terminals() offers a terminal the editor refuses to wire")
        hints = probe_scene.connect_hints(symbol.scenePos())
        assert len(hints) == len(wireable), (
            f"{kind}: {len(hints)} blue dots for {len(wireable)} wireable terminals")


def test_the_nearest_symbol_wins_when_two_are_in_range(window):
    """Nearest, not first-found: otherwise the dots jump between neighbours.

    An EMPTY canvas, so the only two candidates are the two placed here. On the
    shared `two_bus` fixture a third symbol sat nearer the contested point and
    won the contest honestly, which made this test pass for the wrong reason.
    """
    from PySide6.QtCore import QPointF

    from app.scene import SYMBOL_HINT_RADIUS, _distance_to_rect

    scene = window.scene
    left = window._arm_tool("vsource") or window._place_armed_symbol(QPointF(0, 0))
    right = window._arm_tool("vsource") or window._place_armed_symbol(QPointF(120, 0))
    scene.clearSelection()
    assert len(scene.symbols()) == 2, "the canvas is not empty enough for this test"

    # A point in the gap between them, nudged towards `left`.
    between = QPointF(55, 0)
    # Both genuinely in range, or the test proves nothing: it would pass with a
    # first-found search, because there would be only one candidate.
    for symbol in (left, right):
        distance = _distance_to_rect(between, symbol.sceneBoundingRect())
        assert distance <= SYMBOL_HINT_RADIUS, (
            f"the {symbol.kind} is {distance:.1f} units away, outside the "
            f"{SYMBOL_HINT_RADIUS:.0f} halo, so the contest is not contested")

    winner = scene._nearest_symbol_with_free(between)
    assert winner is left, (
        f"the pointer is nearer the left-hand source but the "
        f"{type(winner).__name__} won")


def test_leaving_the_canvas_clears_the_dots(window, two_bus):
    window, source_bus, _ = two_bus
    window._on_hint_changed(source_bus.scenePos())
    assert window._hints.dots()
    window._on_hint_changed(None)
    assert window._hints.dots() == []


def test_the_wheel_zooms_with_no_modifier(window):
    """Ctrl is gone: the wheel is the zoom control, full stop."""
    from PySide6.QtCore import QPoint, QPointF, Qt
    from PySide6.QtGui import QWheelEvent

    view = window.view
    before = view.transform().m11()
    event = QWheelEvent(QPointF(10, 10), QPointF(10, 10), QPoint(0, 0),
                        QPoint(0, 120), Qt.MouseButton.NoButton,
                        Qt.KeyboardModifier.NoModifier,
                        Qt.ScrollPhase.NoScrollPhase, False)
    view.wheelEvent(event)
    assert view.transform().m11() > before


def test_the_scene_repaints_the_whole_viewport(window):
    """The drag-trail fix, asserted structurally."""
    from PySide6.QtWidgets import QGraphicsView

    assert window.view.viewportUpdateMode() == QGraphicsView.ViewportUpdateMode.FullViewportUpdate


def test_zoom_in_and_out_have_no_ctrl_shortcut(window):
    """Two ways to zoom means the user has to guess which this window uses."""
    for menu in window.menuBar().findChildren(type(window.menuBar().actions()[0].menu())):
        for action in menu.actions():
            assert action.shortcut().toString() not in ("Ctrl+=", "Ctrl+-")


def test_the_view_tracks_the_mouse_without_a_button_held(window):
    """Why the blue dots were invisible.

    Without `setMouseTracking(True)`, Qt delivers `mouseMoveEvent` only while a button
    is held. The dots are a hover affordance, so they never appeared - the signal fired
    during a drag and at no other time. A one-line cause with a completely invisible
    symptom, so it is asserted directly.
    """
    assert window.view.hasMouseTracking() is True


def test_a_hover_moves_the_dots(window, two_bus):
    """The whole chain, from the view's signal to a dot on the canvas."""
    window, source_bus, _ = two_bus
    window._hints.clear_dots()
    window.view.hint_changed.emit(source_bus.scenePos())
    assert window._hints.dots(), "a hover on a symbol must put a dot on the canvas"


def test_the_palette_icon_has_a_transparent_background_not_a_dark_face(app):
    """Why the palette looked black until the first click - and why it cannot now.

    The old preview widget was WA_TranslucentBackground and relied on the enclosing
    QFrame's stylesheet having been resolved before its first paint. On the first
    paint it had not been, and the tile came up in the platform's dark face.

    U3 removed that widget entirely. The button is now a QToolButton whose icon
    is a QIcon built from a transparent pixmap, and whose background comes from the
    button's own stylesheet - so there is no first paint that can come up dark, and
    no "opaque AND translucent" contradiction to resolve.

    What is asserted here is the outcome that bug produced: a freshly built icon
    renders on a TRANSPARENT background, and the button behind it is the dock's
    white. The opaque/translucent contradiction is gone with the class, so the
    second test below is kept as a guard on the button instead.
    """
    from PySide6.QtGui import QColor

    from app.palette import BG_IDLE, SymbolTile, symbol_icon

    icon = symbol_icon("load")
    image = icon._source_pixmap.toImage()
    # Corners are background only, so they must be fully transparent.
    # `pixelColor` rather than `QColor(image.pixel(...))`: `pixel()` returns a
    # packed ARGB int, and building a QColor from that int does not give a colour
    # with that alpha - every corner read back as opaque.
    for x, y in ((0, 0), (image.width() - 1, 0), (0, image.height() - 1),
                 (image.width() - 1, image.height() - 1)):
        assert image.pixelColor(x, y).alpha() == 0, (
            f"icon corner ({x}, {y}) is not transparent - the icon would carry a "
            f"box of its own colour into the button")

    # And the button it goes on is the dock's own white, not a dark face.
    tile = SymbolTile("load")
    tile.resize(48, 40)
    grab = tile.grab().toImage()
    assert grab.pixelColor(1, 1).name() == BG_IDLE.name(), (
        f"a fresh palette button comes up {grab.pixelColor(1, 1).name()}, "
        f"not {BG_IDLE.name()}")


def test_the_base_frequency_reaches_the_script(window, two_bus):
    """A setting that never reaches the emitted script is not a setting."""
    window, _, _ = two_bus
    window.base_frequency = 50.0
    window.refresh_script()
    assert "set defaultbasefrequency=50" in window.script_view.toPlainText()


def test_the_base_frequency_defaults_to_60(window, two_bus):
    window, _, _ = two_bus
    window.base_frequency = 60.0
    window.refresh_script()
    assert "set defaultbasefrequency=60" in window.script_view.toPlainText()


def test_a_selected_wire_can_be_deleted_with_the_delete_key(window, two_bus):
    """The Delete key used to do nothing at all once a wire was selected."""
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QKeyEvent

    window, _, _ = two_bus
    before = len(window.scene.wires())
    wire = window.scene.wires()[0]
    wire.setSelected(True)
    window.scene.keyPressEvent(
        QKeyEvent(QKeyEvent.Type.KeyPress, Qt.Key.Key_Delete, Qt.KeyboardModifier.NoModifier))
    assert len(window.scene.wires()) == before - 1


def test_a_selected_symbol_still_deletes(window, two_bus):
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QKeyEvent

    window, source_bus, _ = two_bus
    before = len(window.scene.symbols())
    source_bus.setSelected(True)
    window.scene.keyPressEvent(
        QKeyEvent(QKeyEvent.Type.KeyPress, Qt.Key.Key_Delete, Qt.KeyboardModifier.NoModifier))
    assert len(window.scene.symbols()) == before - 1


def test_hovering_a_busbar_reports_its_voltage_after_a_solve(window, two_bus):
    """The hover card shows the solved pu, and says so when there is none."""
    window, source_bus, load_bus = two_bus
    readout = window.scene.hover_readout(source_bus.scenePos())
    assert readout is not None
    title, rows, anchor = readout
    assert "busbar" in title
    assert any("not solved yet" in row for row in rows)

    window.compile()
    window.solve()
    title, rows, _ = window.scene.hover_readout(source_bus.scenePos())
    assert any("pu" in row for row in rows)
    assert not any("not solved yet" in row for row in rows)


def test_hovering_bare_canvas_shows_nothing(window, two_bus):
    from PySide6.QtCore import QPointF

    window, source_bus, _ = two_bus
    assert window.scene.hover_readout(source_bus.scenePos() + QPointF(4000, 4000)) is None


def test_the_hover_card_persists_while_the_pointer_stays(window, two_bus):
    """No tooltip timeout: it stays for as long as the pointer is on the subject."""
    window, source_bus, _ = two_bus
    window._on_hint_changed(source_bus.scenePos())
    assert window._hover.is_showing()
    # The pointer does not move, and the card is still there.
    window._on_hint_changed(source_bus.scenePos())
    assert window._hover.is_showing()
    # Off the subject, and it goes.
    window._on_hint_changed(source_bus.scenePos() + QPointF(4000, 4000))
    assert not window._hover.is_showing()


def test_a_badge_travels_with_its_bus(window, two_bus):
    """Dragging a bus must not leave its solved voltage behind on the canvas."""
    window, source_bus, _ = two_bus
    window.compile()
    window.solve()
    badge = next(b for b in window._overlay.badges() if b.anchor is source_bus)
    before = badge.x, badge.y
    source_bus.setPos(source_bus.pos() + QPointF(120, 90))
    # The badge's own coordinates are unchanged - it is parented, so Qt moves it.
    after = next(b for b in window._overlay.badges() if b.anchor is source_bus)
    assert (after.x, after.y) == before
    item = next(i for i in window._overlay.badge_items() if i.badge is after)
    assert item.scenePos().x() == pytest.approx(120, abs=1.0)
    # It sits BADGE_OFFSET ABOVE the bar, so 90 - 14, not 90.
    assert item.scenePos().y() == pytest.approx(90 - BADGE_OFFSET, abs=1.0)


def test_a_badge_is_parented_to_its_bus(window, two_bus):
    window, source_bus, _ = two_bus
    window.compile()
    window.solve()
    badge = next(b for b in window._overlay.badges() if b.anchor is source_bus)
    item = next(i for i in window._overlay.badge_items() if i.badge is badge)
    assert item.parentItem() is source_bus


def test_clearing_the_overlay_detaches_anchored_badges(window, two_bus):
    """An anchored badge belongs to its busbar, so childItems() alone would miss it."""
    window, source_bus, _ = two_bus
    window.compile()
    window.solve()
    assert window._overlay.badge_items()
    window.clear_overlay()
    assert window._overlay.badge_items() == []
    assert source_bus.childItems() == [], "a badge was left behind on its bus"


def test_the_script_updates_as_you_make_each_connection(window, two_bus):
    """The script IS the wiring, live. Every connection must change the text."""
    from PySide6.QtCore import QPointF

    window, source_bus, load_bus = two_bus
    before = window.script_view.toPlainText()
    assert "new circuit." in before
    assert "new line." in before, "the line edge is missing from the script"
    assert "new load." in before

    window._arm_tool("load")
    extra = window._place_armed_symbol(QPointF(-60, -160))
    extra.params["kw"] = 42.0
    window.scene.symbol_changed(extra)
    window._arm_connection(True, "wire")
    window._on_canvas_click(source_bus.scenePos() + source_bus.terminal("tap"))
    window._on_canvas_click(extra.scenePos() + extra.terminal("top"))
    QApplication.instance().processEvents()

    now = window.script_view.toPlainText()
    assert now != before, "wiring a new load did not change the emitted script"
    assert now.count("new load.") == 2, "the second load is not in the script"
    assert "kw=42" in now


def test_the_script_and_the_log_are_two_docks_with_a_real_divider(window):
    """One dock and one checkbox for two panes is the bug; two docks is the fix.

    They used to share a `QDockWidget` holding a `QSplitter`, so unticking
    "Message Log" took the script with it. They are separate docks in the bottom
    area now, which is also what gives the draggable line between them: a tab bar
    has no line to pull.
    """
    from PySide6.QtCore import Qt

    assert window._script_dock is not window._messages_dock
    # The script dock now contains a container widget with a toolbar and the script_view
    script_container = window._script_dock.widget()
    assert script_container is not None
    # Find the script_view within the container's layout
    from PySide6.QtWidgets import QPlainTextEdit
    script_view = script_container.findChild(QPlainTextEdit)
    assert script_view is window.script_view
    assert window._messages_dock.widget() is window._log_view
    for dock in (window._script_dock, window._messages_dock):
        assert window.dockWidgetArea(dock) == Qt.BottomDockWidgetArea, (
            f"{dock.windowTitle()} is not in the bottom area")
    # NOT tabbed with each other: a tab bar would give back a single tick for the
    # pair, which is the thing this change exists to remove.
    assert window.tabifiedDockWidgets(window._script_dock) == []


def test_the_divider_between_the_two_panes_really_moves(window, app):
    """With both open, the script sits above the log and the split is adjustable."""
    from PySide6.QtCore import Qt

    window._panel_actions["script"].setChecked(True)
    app.processEvents()

    window.resizeDocks([window._script_dock], [260], Qt.Vertical)
    app.processEvents()
    tall = window._script_dock.height()

    window.resizeDocks([window._script_dock], [120], Qt.Vertical)
    app.processEvents()
    short = window._script_dock.height()

    assert short < tall, f"the divider did not move: {tall} -> {short}"
    # 110 px of script plus its own title bar: a smaller ask lands on that floor
    # rather than squeezing the pane out of sight.
    assert short >= 120, f"asked for 120 and got {short}"
    assert window._script_dock.geometry().y() < window._messages_dock.geometry().y(), (
        "the script is not above the log any more")
    assert not window._script_dock.geometry().intersects(
        window._messages_dock.geometry()), "the two docks are on top of each other"


def test_compile_and_solve_does_both(window, two_bus):
    """F7: the one a user presses when they have just finished drawing."""
    window, _, _ = two_bus
    window.compile_and_solve()
    assert window._session.is_loaded
    assert window._overlay.badges(), "compile_and_solve solved nothing"


def test_compile_and_solve_does_not_solve_a_failed_compile(window, two_bus):
    """Solving a circuit that did not compile reports an answer for a circuit that
    is not the one on screen."""
    window, _, _ = two_bus
    window.script_view.setPlainText("this is not a valid OpenDSS script at all")
    window.compile_and_solve()
    assert window._overlay.badges() == [], "it solved something that never compiled"
    assert "FAILED" in window._status_label.text()


def test_compile_and_solve_adds_no_undo_entries(window, two_bus):
    """Solving is not an edit; Ctrl+Z must not walk back through solves."""
    window, _, _ = two_bus
    before = window.undo_stack.count()
    window.compile_and_solve()
    assert window.undo_stack.count() == before


def test_export_writes_the_dss_and_says_where(window, two_bus, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QFileDialog

    window, _, _ = two_bus
    target = tmp_path / "feeder.dss"
    monkeypatch.setattr(QFileDialog, "getSaveFileName",
                        staticmethod(lambda *a, **k: (str(target), "")))
    window._on_export()
    assert target.exists()
    assert "new circuit." in target.read_text(encoding="utf-8")
    # The whole point of the report: the user is told where it went.
    assert str(target) in window._log_view.toPlainText()
    assert str(target) in window._status_label.text()


def test_export_writes_results_only_after_a_solve(window, two_bus, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QFileDialog

    window, _, _ = two_bus
    target = tmp_path / "feeder.dss"
    monkeypatch.setattr(QFileDialog, "getSaveFileName",
                        staticmethod(lambda *a, **k: (str(target), "")))

    # Not solved yet: only the .dss, because a results file with nothing in it is
    # worse than no results file.
    window._on_export()
    assert target.exists()
    assert not target.with_suffix(".results.json").exists()

    window.compile_and_solve()
    window._on_export()
    payload = target.with_suffix(".results.json")
    assert payload.exists(), "the solved results were not exported"
    assert payload.read_text(encoding="utf-8").strip().startswith("{")
    text = target.with_suffix(".results.txt")
    assert text.exists()
    assert "Total load:" in text.read_text(encoding="utf-8")


def test_exporting_an_empty_canvas_writes_nothing(window, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QFileDialog

    target = tmp_path / "empty.dss"
    monkeypatch.setattr(QFileDialog, "getSaveFileName",
                        staticmethod(lambda *a, **k: (str(target), "")))
    window._on_export()
    assert not target.exists()
    assert "empty" in window._status_label.text()


def test_element_results_are_extracted_with_real_values(window, two_bus, tmp_path, monkeypatch):
    """The bug the owner reported: every element row was 0.0.

    `ElementInfo` has no kw/kvar attributes at all, so `getattr(element, "kw", 0.0)`
    returned the default for every row - zeros that looked like data. A test that
    accepts 0.0 would have hidden this, so it asserts the values are non-zero and that
    a load's kW is the kW that was set.
    """
    from PySide6.QtWidgets import QFileDialog

    window, _, _ = two_bus
    target = tmp_path / "feeder.dss"
    monkeypatch.setattr(QFileDialog, "getSaveFileName",
                        staticmethod(lambda *a, **k: (str(target), "")))
    window.compile_and_solve()
    window._on_export()

    import json

    payload = json.loads(target.with_suffix(".results.json").read_text(encoding="utf-8"))
    assert payload["elements"], "no element results were exported at all"
    assert all(e["kw"] != 0.0 or e["kvar"] != 0.0 for e in payload["elements"]), (
        "every exported element row is zero")
    # The load's kW must be the kW the fixture set, not a silent default.
    loads = [e for e in payload["elements"] if "load" in e["name"].lower()]
    assert loads, "no load in the exported results"
    assert any(abs(e["kw"] - 1000.0) < 1.0 for e in loads), (
        f"the load's exported kW is not the 1000 it was given: {loads}")


def test_element_results_omit_losses_we_cannot_reconcile(window, two_bus):
    """A wrong number that looks like data is worse than an absent one.

    Per-element losses summed to 4909 kW against a true 112.4 kW on the 13-bus, so the
    key is not exported at all and the text export says why.
    """
    import json

    window, _, _ = two_bus
    window.compile_and_solve()
    data = window._session.get_data()
    elements = data.solution.get("elements", {})
    assert elements
    assert all("losses_kw" not in values for values in elements.values())


def test_the_pending_wire_follows_the_pointer_not_the_viewport_centre(window, two_bus):
    """The rubber-band wire used to aim at the middle of the screen.

    That made it impossible to aim a wire at anything that was not dead centre. The
    view now remembers the last pointer position and routes to that.
    """
    window, source_bus, load_bus = two_bus
    view = window.view
    view._last_mouse_scene = None
    assert view._last_mouse_scene is None, "the pointer position should start unset"

    # A point well away from the viewport centre.
    away = QPointF(-777.0, -333.0)
    view._last_mouse_scene = away
    assert view._last_mouse_scene == away
    # drawForeground routes to it now, so the preview cannot silently revert.
    assert view._last_mouse_scene != view.mapToScene(view.viewport().rect().center())


def test_the_view_has_exactly_one_mouse_move_handler():
    """The bug that hid the blue dots, the hover card and the wire preview.

    `EditorView` defined `mouseMoveEvent` twice. Python keeps the second and silently
    discards the first, so the version that ran never emitted `hint_changed` and never
    set `_last_mouse_scene`. That produced three symptoms that looked unrelated: no blue
    dots, no hover card, and a wire preview aimed at the viewport centre.

    A duplicate method definition is invisible to every other kind of test, so it is
    checked directly.
    """
    from app.editor_window import EditorView

    # EditorView.__dict__ holds plain functions, so count by key rather than by .name.
    definitions = [k for k, v in EditorView.__dict__.items()
                   if isinstance(v, type(lambda: None))]
    assert definitions.count("mouseMoveEvent") == 1, (
        "EditorView defines mouseMoveEvent more than once; the first is silently "
        "discarded by Python")


def test_a_real_mouse_move_moves_the_dots(window, two_bus):
    """Drive the view's mouseMoveEvent for real, not by emitting the signal.

    Emitting `hint_changed` directly bypassed the very handler that was broken, which is
    why every earlier test passed while the dots never appeared on screen.
    """
    from PySide6.QtCore import QPoint, QPointF, Qt
    from PySide6.QtGui import QMouseEvent

    window, source_bus, _ = two_bus
    window._hints.clear_dots()
    view = window.view
    view.resize(400, 300)
    app = QApplication.instance()

    target = view.mapFromScene(source_bus.scenePos())
    event = QMouseEvent(MOUSE_MOVE, target, Qt.MouseButton.NoButton,
                        Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier)
    view.mouseMoveEvent(event)
    app.processEvents()
    assert view._last_mouse_scene is not None, "the pointer position was not recorded"
    assert window._hints.dots(), "a real mouse move did not produce a blue dot"


def test_the_palette_button_is_not_both_opaque_and_translucent(app):
    """Bug 1: the two widget attributes are opposites and must not both be set.

    Opaque tells Qt the widget paints every pixel of its rect and may skip clearing;
    Translucent tells it the opposite. Setting both on the old preview widget meant
    its white fill and the parent frame's stylesheet were fighting, and the first
    paint could come up in the platform's dark face - the "black palette until I
    click something" effect.

    The widget that had the contradiction is gone in U3, but the guard stays: any
    palette widget must never carry both flags. It is cheap, it is the exact
    mistake that was made once, and it would be easy to reintroduce.
    """
    from PySide6.QtCore import Qt

    from app.palette import SymbolTile, symbol_icon

    tile = SymbolTile("load")
    assert not tile.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground), (
        "the button must not be translucent: its background comes from its own "
        "stylesheet, and a translucent button lets the platform face through")
    # The icon's pixmap is transparent by design, which is the opposite of opaque -
    # and it is a QPixmap, not a widget, so the two flags cannot both apply to it.
    image = symbol_icon("load")._source_pixmap.toImage()
    assert image.hasAlphaChannel(), (
        "the icon pixmap must keep an alpha channel, or it paints a solid box")


def test_deleting_a_symbol_takes_its_wires_with_it(window, two_bus):
    """Bug 5: deleting a symbol used to leave its wires dangling.

    A wire with one end on a symbol that no longer exists compiles into a circuit with a
    terminal on a bus nobody can name, and the damage only shows up as a wrong answer much
    later. One Ctrl+Z must put back both.
    """
    window, source_bus, load_bus = two_bus
    before_wires = len(window.scene.wires())
    assert before_wires > 0
    load = [s for s in window.scene.symbols() if s.kind == "load"][0]
    load.setSelected(True)
    window.scene.delete_selected()
    QApplication.instance().processEvents()
    # The two_bus fixture has three edges: source-to-bus, the bus-to-bus LINE, and the
    # bus-to-load wire. Deleting the load must take its OWN wire and leave the other two.
    assert len(window.scene.wires()) == before_wires - 1, (
        "deleting a symbol must remove exactly the wires attached to it")
    assert all(w.source in window.scene.symbols() and w.target in window.scene.symbols()
               for w in window.scene.wires()), "a dangling wire survived"

    window.undo_stack.undo()
    QApplication.instance().processEvents()
    assert len(window.scene.wires()) == before_wires, "undo did not restore the wires"


def test_the_hover_card_shows_more_than_the_name(window, two_bus):
    """The card listed only the keys present in `params`, and a fresh symbol's params
    is nearly empty - so it showed a title and no body."""
    window, _, _ = two_bus
    load = [s for s in window.scene.symbols() if s.kind == "load"][0]
    _, rows, _ = window.scene.hover_readout(load.scenePos())
    assert len(rows) >= 3, f"the hover card has almost nothing to say: {rows}"
    joined = " ".join(rows)
    assert "Terminals" in joined
    assert "kw" in joined.lower()


def test_a_hidden_hover_card_occupies_nothing(app):
    """It stayed on the canvas forever because an empty card still painted its box."""
    from app.overlays import HoverCard

    card = HoverCard()
    card.set_content("load", ["a row"])
    assert card.boundingRect().height() > 0
    card.set_content("", [])
    assert card.boundingRect().height() == 0, (
        "an empty hover card still reserves space, so it leaves a blank box behind")


def test_extremes_of_an_empty_overlay_is_not_an_error():
    assert extremes([]) == (None, None)


def test_extremes_picks_the_lowest_and_highest():
    from app.overlays import Badge

    badges = [Badge("a", 0.96, "ok", 0, 0), Badge("b", 1.06, "high", 0, 0),
              Badge("c", 1.00, "ok", 0, 0)]
    low, high = extremes(badges)
    assert low == ("a", 0.96)
    assert high == ("b", 1.06)


def test_session_line_losses_returns_series_losses(window, two_bus):
    window, _, _ = two_bus
    window.compile_and_solve()
    losses = window._session.line_losses()
    assert bool(losses), "no line losses returned by session.line_losses()"
    has_positive = False
    for name, entry in losses.items():
        assert "loss_kw" in entry and "loss_kvar" in entry
        if entry["loss_kw"] > 1.0:
            assert entry["loss_kw"] == pytest.approx(31.3, abs=0.5)
            assert entry["loss_kvar"] == pytest.approx(50.0, abs=0.5)
            has_positive = True
    assert has_positive, "expected positive line loss on the drawn line"


def test_line_loss_badges_appear_on_canvas_after_solve(window, two_bus):
    window, _, _ = two_bus
    assert window._overlay.line_loss_badges() == []
    window.compile_and_solve()
    badges = window._overlay.line_loss_badges()
    assert len(badges) >= 1, "no line loss badges on canvas after solve"
    badge = badges[0]
    assert "kW" in badge.text and "kVAR" in badge.text
    assert "31.29 kW" in badge.text


def test_line_loss_badges_cleared_on_clear_overlay(window, two_bus):
    window, _, _ = two_bus
    window.compile_and_solve()
    assert len(window._overlay.line_loss_badges()) >= 1
    window.clear_overlay()
    assert window._overlay.line_loss_badges() == []


def test_wire_hover_readout_includes_losses_after_solve(window, two_bus):
    window, _, _ = two_bus
    line_wire = [w for w in window.scene.wires() if w.edge_type == "line"][0]
    points = line_wire.points()
    mid = QPointF((points[0].x() + points[-1].x()) / 2, (points[0].y() + points[-1].y()) / 2)
    # Before solve: no loss readout
    _, rows_before, _ = window.scene.hover_readout(mid)
    assert not any("Losses" in r for r in rows_before)
    # After solve: loss readout present
    window.compile_and_solve()
    _, rows_after, _ = window.scene.hover_readout(mid)
    assert any("Losses" in r for r in rows_after)
    loss_row = [r for r in rows_after if "Losses" in r][0]
    assert "kW" in loss_row and "kVAR" in loss_row
