"""ROADMAP step 7 - the element symbols.

The load-bearing test is the grid one, and it exists because it caught two real
bugs while this step was being written: a capacitor terminal at 19 units and a load
terminal at 15 units, neither a multiple of the 10-unit grid. Both were invisible on
screen and both would have become wires in step 9 that refused to connect.

The rest is structural: a correct bounding rect, a hit area inside it, and symbols
that scale with zoom rather than being pinned to a screen size.
"""
from __future__ import annotations

import os

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QPointF, QRectF  # noqa: E402
from PySide6.QtGui import QImage, QPainter  # noqa: E402
from PySide6.QtWidgets import QApplication, QGraphicsScene  # noqa: E402

from app.symbols import (  # noqa: E402
    GRID_SPACING,
    SYMBOLS,
    BusSymbol,
    CapacitorSymbol,
    LineSymbol,
    LoadSymbol,
    RegControlSymbol,
    SourceSymbol,
    SymbolItem,
    TransformerSymbol,
    make_symbol,
)

#: Every kind the canvas can draw: the seven step 7 made, the `breaker` step 13
#: added for a `Switch=y` line, and the six it then added for the element classes
#: the importer read but nothing could draw. Those six were not a cosmetic gap:
#: a `generator` or `pvsystem` with no shape was logged as "not drawn" and then
#: vanished from the compiled script, so the solved losses were wrong.
EXPECTED = {"vsource", "busbar", "line", "load", "transformer", "capacitor",
            "reactor",
            "regulator", "breaker", "generator", "pvsystem", "storage",
            "fuse", "recloser", "relay", "ground"}


@pytest.fixture(scope="module", autouse=True)
def app():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    instance = QApplication.instance() or QApplication([])
    yield instance
    instance.processEvents()


@pytest.fixture(params=sorted(EXPECTED))
def symbol(request):
    return SYMBOLS[request.param]()


# --- the registry ---------------------------------------------------------


def test_every_kind_the_editor_draws_has_a_symbol():
    assert set(SYMBOLS) == EXPECTED


def test_every_symbol_declares_the_kind_it_is_registered_under():
    for kind, cls in SYMBOLS.items():
        assert cls.kind == kind, f"{cls.__name__} is registered as {kind!r}"


def test_make_symbol_builds_the_right_class():
    for kind, cls in SYMBOLS.items():
        assert isinstance(make_symbol("n1", kind), cls)


@pytest.mark.parametrize("kind", ["transformer", "regulator", "breaker", "capacitor"])
def test_schematic_mode_keeps_real_symbol_paint_at_wide_zoom(kind):
    scene = QGraphicsScene()
    scene.schematic_symbols_visible = True
    symbol = make_symbol(f"n_{kind}", kind)
    scene.addItem(symbol)
    image = QImage(100, 100, QImage.Format.Format_ARGB32)
    painter = QPainter(image)
    painter.scale(0.1, 0.1)

    try:
        assert symbol._paint_lod_dot(painter) is False
    finally:
        painter.end()


# --- a three-winding transformer has a terminal a user can reach -----------


def test_a_two_winding_transformer_has_two_phase_and_two_groundable_terminals():
    two = TransformerSymbol()
    assert sorted(two.terminals()) == ["hv", "lv", "neutral1", "neutral2"]
    assert two.terminal("hv") == QPointF(-30.0, 0.0)
    assert two.terminal("lv") == QPointF(30.0, 0.0)
    assert two.terminal("neutral1") == QPointF(-10.0, 30.0)
    assert two.terminal("neutral2") == QPointF(10.0, 30.0)
    # Two circles only: the shape's bounding box is the two-circle pair.
    shape_rect = two.shape().boundingRect()
    assert shape_rect.height() == pytest.approx(2 * two.RADIUS, abs=6.0)


def test_a_three_winding_transformer_grows_a_tertiary_on_the_grid():
    """The gap: `node_terminals` grew a `t3` and the canvas had nowhere to put it.

    `model.node_terminals` returns `["t1", "t2", "t3"]` for a three-winding
    transformer and the validator names `t3` in its unconnected-terminal error, so a
    user was told to connect a terminal the canvas never drew.
    """
    three = TransformerSymbol("", {"windings": 3})
    assert sorted(three.terminals()) == [
        "hv", "lv", "neutral1", "neutral2", "neutral3", "tertiary"]
    three.check_terminals_on_grid()          # off-grid is the classic silent failure
    assert three.terminal("tertiary") == QPointF(0.0, -60.0)


def test_the_tertiary_maps_to_the_handle_the_compiler_expects():
    """t3, not t1: a wiring bug here is a silent mis-connection, not a drawing error."""
    three = TransformerSymbol("", {"windings": 3})
    assert three.model_handle("tertiary") == "t3"
    assert three.model_handle("hv") == "t1"
    assert three.model_handle("lv") == "t2"


def test_the_tertiary_appears_above_and_does_not_move_hv_or_lv():
    """`hv` and `lv` keep their coordinates, so adding a tertiary shifts nothing."""
    two = TransformerSymbol("", {"windings": 2})
    three = TransformerSymbol("", {"windings": 3})
    for name in ("hv", "lv"):
        assert three.terminal(name) == two.terminal(name), (
            f"{name} moved when a tertiary was added")


def test_the_tertiary_is_inside_the_bounding_rect():
    """A terminal outside its own bounding rect cannot be clicked or wired reliably."""
    for params in ({"windings": 2}, {"windings": 3}):
        t = TransformerSymbol("", params)
        rect = t.boundingRect()
        for name, point in t.terminals().items():
            assert rect.contains(point), (
                f"transformer {name} at {point.toTuple()} is outside {rect}")


def test_ground_symbol_has_a_grid_aligned_top_terminal():
    ground = make_symbol("g1", "ground")
    ground.check_terminals_on_grid()
    assert ground.model_handle("terminal") == "t1"
    assert ground.terminal("terminal") == QPointF(0.0, -20.0)
    assert ground.boundingRect().contains(ground.terminal("terminal"))


def test_the_winding_count_the_symbol_draws_is_the_one_the_model_expects():
    """One capability, one implementation.

    The symbol asks `model.winding_count` rather than counting `params` itself, so
    the drawing cannot disagree with the compiler about whether a third winding
    exists. Both spellings of `windings` are checked because the properties panel
    writes an integer and the importer writes a list of dicts.
    """
    from core.designer.model import CircuitNode, node_terminals

    for spelling in (2, 3, [{"kv": 1}, {"kv": 2}, {"kv": 3}]):
        params = {"windings": spelling}
        symbol = TransformerSymbol("", params)
        node = CircuitNode(id="xf", type="transformer", params=params)
        drawn_handles = {
            symbol.model_handle(name) for name in symbol.terminals()
        }
        assert set(node_terminals(node)) <= drawn_handles, (
            f"windings={spelling!r}: the canvas exposes {drawn_handles}, "
            f"the model requires {node_terminals(node)}")

def test_make_symbol_keeps_the_id_and_params():
    s = make_symbol("bus_650", "busbar", {"kv": 12.47})
    assert s.node_id == "bus_650"
    assert s.params == {"kv": 12.47}


def test_make_symbol_names_an_unknown_kind_rather_than_substituting():
    """A wrong symbol drawn silently is worse than a loud failure."""
    with pytest.raises(KeyError) as excinfo:
        make_symbol("x", "dynamo")
    assert "dynamo" in str(excinfo.value)


# --- the grid, which is the whole point -----------------------------------


def test_every_terminal_sits_on_the_grid(symbol):
    symbol.check_terminals_on_grid()


def test_terminals_are_reachable_by_name(symbol):
    for name, point in symbol.terminals().items():
        assert symbol.terminal(name) == point


def test_an_unknown_terminal_name_is_refused_with_a_helpful_message(symbol):
    with pytest.raises(KeyError) as excinfo:
        symbol.terminal("nope")
    assert "nope" in str(excinfo.value)
    # The message lists what is available, so a step 9 bug is debuggable from the error.
    assert "top" in str(excinfo.value) or "in" in str(excinfo.value)


def test_terminal_names_are_reported_sorted():
    assert list(BusSymbol().terminal_names()) == ["left", "right", "tap"]


# --- geometry -------------------------------------------------------------


def test_bounding_rect_covers_the_hit_shape(symbol):
    """Qt needs boundingRect to contain the drawn stroke, or selection is clipped."""
    assert symbol.boundingRect().contains(symbol.shape().boundingRect())


def test_bounding_rect_includes_room_for_the_stroke():
    """The rect must be larger than the symbol, not exactly the symbol."""
    s = BusSymbol()
    assert s.boundingRect().width() > BusSymbol.WIDTH
    assert s.boundingRect().height() > BusSymbol.HEIGHT


def test_every_symbol_is_centred_on_the_origin(symbol):
    """A symbol placed by its centre must have its centre at the origin."""
    rect = symbol.boundingRect()
    assert abs(rect.center().x()) < 1e-6
    assert abs(rect.center().y()) < 1e-6


def test_the_hit_shape_is_not_empty(symbol):
    assert not symbol.shape().isEmpty()


def test_symbols_scale_with_zoom():
    """No ItemIgnoresTransformations: a vector symbol, inspectable when zoomed in.

    The old viewer pinned symbols to a fixed screen size, which is wrong for an
    editor - zooming in is how you inspect a crowded corner.
    """
    for cls in SYMBOLS.values():
        item = cls()
        ignores = item.flags() & SymbolItem.GraphicsItemFlag.ItemIgnoresTransformations
        assert not ignores, f"{cls.__name__} is pinned to a fixed screen size"


def test_symbols_are_selectable():
    for cls in SYMBOLS.values():
        assert cls().flags() & SymbolItem.GraphicsItemFlag.ItemIsSelectable


# --- per-symbol geometry, spelled out so a change is visible in a diff -----


def test_source_terminals_are_on_the_circle_not_its_centre():
    s = SourceSymbol()
    assert s.terminal("neutral") == QPointF(0, -SourceSymbol.RADIUS)
    assert s.terminal("phase") == QPointF(0, SourceSymbol.RADIUS)


def test_bus_has_a_middle_tap_as_well_as_two_ends():
    """A feeder taps a bus partway along; end terminals alone force it to double back."""
    s = BusSymbol()
    assert s.terminal("left") == QPointF(-40, 0)
    assert s.terminal("tap") == QPointF(0, 0)
    assert s.terminal("right") == QPointF(40, 0)


def test_line_terminals_are_its_two_ends():
    s = LineSymbol()
    assert s.terminal("from") == QPointF(-50, 0)
    assert s.terminal("to") == QPointF(50, 0)


def test_transformer_terminals_are_outside_the_two_circles():
    """Terminals are at +/-30 since the circles were pulled into a Venn overlap.

    They were at +/-40 when the centres were 20 apart. The overlap is now three
    quarters of a diameter, which is what the owner asked for, and the centre
    distance of 10 is what keeps the terminals on the 10-unit grid at 30.
    """
    s = TransformerSymbol()
    assert s.terminal("hv") == QPointF(-30, 0)
    assert s.terminal("lv") == QPointF(30, 0)


def test_the_transformer_circles_really_do_overlap():
    """A Venn look means an overlap, so assert the geometry rather than the picture."""
    s = TransformerSymbol()
    # Two circles of radius R with centres D apart overlap when D < 2R.
    assert s.OFFSET < 2 * s.RADIUS
    # And the lens is more than half a diameter deep, which is what separates this
    # from the earlier half-overlap version that read as two leaning circles.
    assert (2 * s.RADIUS - s.OFFSET) > s.RADIUS


def test_regulator_terminals_are_named_for_its_role():
    s = RegControlSymbol()
    assert s.terminal("in") == QPointF(-30, 0)
    assert s.terminal("out") == QPointF(30, 0)


def test_load_has_a_phase_terminal_and_a_groundable_neutral():
    s = LoadSymbol()
    assert s.terminal("top") == QPointF(0, -10)
    assert s.terminal("neutral") == QPointF(0, 40)
    assert s.model_handle("neutral") == "neutral"


def test_capacitor_plates_are_far_enough_apart_to_read():
    """The gap must exceed the plate thickness, or the symbol is a plus sign.

    The first version had a 4-unit gap and a 4-unit plate: every assertion still
    passed and the symbol came out as a cross. Only looking at the render caught it.
    """
    s = CapacitorSymbol()
    assert s.PLATE_GAP > s.PLATE_THICKNESS * 2
    assert s.terminal("top") == QPointF(0, -20)
    assert s.terminal("bottom") == QPointF(0, 20)


# --- rendering, because every number above was right while the capacitor
# --- was unreadable -------------------------------------------------------


def _render(cls, scale=1.0) -> "QImage":
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QColor, QImage, QPainter

    item = cls()
    rect = item.boundingRect()
    pad = 4
    image = QImage(int(rect.width() * scale) + 2 * pad,
                   int(rect.height() * scale) + 2 * pad, QImage.Format_RGB32)
    image.fill(QColor("white"))
    painter = QPainter(image)
    painter.setRenderHint(QPainter.Antialiasing, True)
    painter.scale(scale, scale)
    painter.translate(-rect.left() + pad / scale, -rect.top() + pad / scale)
    item.paint(painter, None, None)
    painter.setPen(Qt.NoPen)
    painter.end()
    return image


def test_every_symbol_draws_something_visible(app, tmp_path):
    """Rendered and counted, not eyeballed: a blank render is a silent failure."""
    for kind, cls in sorted(SYMBOLS.items()):
        image = _render(cls)
        colours = image.convertToFormat(image.format()).pixelColor(0, 0)
        assert colours is not None
        # Count non-white pixels: a symbol that painted nothing is all white.
        dark = sum(1 for x in range(0, image.width(), 2)
                   for y in range(0, image.height(), 2)
                   if image.pixelColor(x, y).lightness() < 200)
        assert dark > 20, f"{kind} rendered blank"
        image.save(str(tmp_path / f"{kind}.png"))


def test_every_symbol_survives_half_zoom(app):
    """The roadmap's 50%-zoom falsification: still visible, just smaller."""
    for kind, cls in sorted(SYMBOLS.items()):
        image = _render(cls, scale=0.5)
        dark = sum(1 for x in range(image.width())
                   for y in range(image.height())
                   if image.pixelColor(x, y).lightness() < 200)
        assert dark > 5, f"{kind} is invisible at 50% zoom"


def test_painting_twice_gives_the_same_picture(app):
    """A symbol that accumulates state between paints is a caching bug waiting."""
    for cls in SYMBOLS.values():
        first = _render(cls)
        second = _render(cls)
        assert first == second, f"{cls.__name__} renders differently on a second pass"

def test_the_grid_matches_the_canvas_and_the_auto_layout():
    """Three modules must agree on the lattice, or a placed symbol will not line up.

    app/symbols.py repeats the constant as a literal so it can be imported without a
    window; this test is what stops that duplication from drifting.
    """
    from app.editor_window import GRID_SPACING as CANVAS_GRID
    from core.designer.autolayout import GRID as LAYOUT_GRID

    assert GRID_SPACING == CANVAS_GRID
    assert GRID_SPACING == LAYOUT_GRID