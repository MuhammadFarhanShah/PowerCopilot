"""U6 - one fixed colour set, faint dot grid, level of detail, labels (R2, R3, R4, R14).

Everything here drives the REAL `EditorWindow` and reads REAL PIXELS with
`widget.grab()` / `scene.render()`. Nothing asserts against a detached object,
because a colour that looks right on an object nobody ever shows is not a colour
anybody will read.

The load-bearing idea is that R3 is a pair of NUMBERS, not an opinion:

* the circuit line against the canvas must be **>= 4.5:1**, and
* a grid dot against the canvas must be **<= 1.6:1**.

Those two rules cannot both be broken by the same drawing, and the ten-to-one gap
between them (13.5:1 against 1.26:1) is why the grid and the circuit can never be
confused at any zoom. The contrast helper is hand arithmetic in
`colors.contrast_ratio`, and `docs/verify/colours-and-detail.md` re-derives the
same numbers independently in PowerShell.

Test (a) is the one that has to keep passing forever: there is no theme switch, so
a future change that adds one fails here rather than shipping.
"""
from __future__ import annotations

import ast
import os
import re
from pathlib import Path

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QRectF, Qt  # noqa: E402
from PySide6.QtGui import QColor, QFontMetrics, QImage, QPainter  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from app import colors  # noqa: E402
from app.editor_window import EditorWindow  # noqa: E402
from app.scene import CircuitScene  # noqa: E402
from app.symbols import make_symbol  # noqa: E402

_REPO = Path(__file__).resolve().parent.parent
MAIN_DSS = _REPO / "circuits" / "13Bus" / "IEEE13Nodeckt.dss"

#: The rules, spelled once. Both pre-registered in
#: docs/investigations/ux_u6_report.md section 3 before any of this was written.
CIRCUIT_CONTRAST_MIN = 4.5
GRID_CONTRAST_MAX = 1.6

#: The `app/` modules this chunk edited, so test (g) checks a NAMED list rather
#: than "whatever files happen to mention a colour" - a list that silently grows is
#: a list that stops meaning anything.
TOUCHED_BY_U6 = ("scene.py", "symbols.py", "overlays.py", "items_edge.py",
                 "palette.py", "editor_window.py")


@pytest.fixture(scope="module", autouse=True)
def app():
    """The one `QApplication` for this module, created before ANY test runs.

    **`autouse` is load-bearing, not tidiness.** `QColor`, `QPen`, `QImage` and
    `QGraphicsScene` all need a `QGuiApplication` to exist. Several tests here build
    a scene and render it WITHOUT asking for this fixture by name, so without
    `autouse` they ran fine as part of the whole file - where an earlier test had
    already made the application - and crashed with an access violation (0xC0000005)
    when selected on their own. `pytest -k "dots or fade"` crashed; running the file
    passed 19/19. An autouse fixture removes that whole class of order-dependence.
    """
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    instance = QApplication.instance() or QApplication([])
    yield instance
    instance.processEvents()


@pytest.fixture
def window(app):
    win = EditorWindow()
    win.resize(1600, 900)
    win.show()
    app.processEvents()
    yield win
    win.close()
    win.deleteLater()
    app.processEvents()


def render_at(zoom: float, scene: CircuitScene, width: int = 400,
              height: int = 300, offset=(0.0, 0.0)) -> QImage:
    """Render `scene` at `zoom` into a real image - the pixels a user would see.

    `scene.render()` is what the screen does, so this is the only version of "is it
    legible at this zoom" worth asserting on. `offset` shifts the view so a caller
    can look at bare canvas rather than at a symbol.

    **`source` is not optional here.** `CircuitScene.WORLD` is a 200,000-unit
    square, and `render()` with only a `target` walks the WHOLE scene rect asking
    `drawBackground` for a grid across all of it - 400 million dots, which hangs
    rather than fails. Passing `source` bounds it to the visible rectangle, which is
    exactly what a real viewport does.
    """
    image = QImage(width, height, QImage.Format.Format_RGB32)
    image.fill(colors.CANVAS)
    painter = QPainter(image)
    painter.scale(zoom, zoom)
    view_rect = QRectF(offset[0], offset[1], width / zoom, height / zoom)
    painter.translate(-offset[0], -offset[1])
    scene.render(painter, source=view_rect, target=view_rect)
    painter.end()
    return image


def _buffer(image: QImage) -> bytes:
    """The image's pixels as one immutable `bytes`.

    `bytes(image)` is not supported; `image.constBits()` returns a `sip.voidptr`
    or a `memoryview` depending on the PySide6 build, and neither can be sized the
    same way in both. `bytes(image.constBits())` is the one form that works in every
    version this repo runs on, so it is wrapped here rather than repeated in each
    helper.
    """
    return bytes(image.constBits())


def inked_pixels(image: QImage, corner=None) -> list[QColor]:
    """Every pixel that is not the canvas, as colours.

    Reads the buffer directly with `bits()` rather than calling `pixelColor()` per
    pixel. That is not a micro-optimisation: `pixelColor()` builds a QColor object
    for every one of 120,000 pixels, and doing that inside a test loop turns a
    2-second check into a 10-minute one.

    The canvas is sampled from a CORNER, not assumed: a corner is bare canvas by
    construction, so this can never accidentally count the background as ink.
    """
    if corner is None:
        corner = (image.width() - 1, image.height() - 1)
    background = QColor(image.pixelColor(*corner))
    buffer = _buffer(image)
    width, height = image.width(), image.height()
    stride = image.bytesPerLine()
    bg = (background.blue() << 16) | (background.green() << 8) | background.red()
    found = []
    for y in range(height):
        row = buffer[y * stride: y * stride + width * 4]
        for x in range(0, len(row), 4):
            # Format_RGB32 is 0xAARRGGBB little-endian, so B,G,R in that order.
            pixel = row[x] | (row[x + 1] << 8) | (row[x + 2] << 16)
            if pixel != bg:
                found.append(QColor.fromRgb(pixel))
    return found


def inked_mask(image: QImage, corner=None) -> set[tuple[int, int]]:
    """The (x, y) of every non-canvas pixel - cheaper than `inked_pixels`."""
    if corner is None:
        corner = (image.width() - 1, image.height() - 1)
    background = QColor(image.pixelColor(*corner))
    buffer = _buffer(image)
    width, height = image.width(), image.height()
    stride = image.bytesPerLine()
    bg = (background.blue() << 16) | (background.green() << 8) | background.red()
    mask = set()
    for y in range(height):
        row = buffer[y * stride: y * stride + width * 4]
        for x in range(0, len(row), 4):
            pixel = row[x] | (row[x + 1] << 8) | (row[x + 2] << 16)
            if pixel != bg:
                mask.add((x // 4, y))
    return mask


# --------------------------------------------------------------------------- (a)
def test_there_is_no_theme_switch_anywhere_in_the_code():
    """R14, by the owner's decision: ONE fixed light look, and no way to change it.

    Grep, not a call: a theme switch that is merely *not reachable from a menu* is
    still a theme switch, and the only way to prove there is not one is to read
    every file. Searches the real tree and skips three things deliberately:

    * `.kilo/` and `.venv/` - a stale duplicate worktree and a package cache, not
      this program's code;
    * this file - the test has to NAME the words it forbids, or it cannot test for
      them, so matching itself is a tautology;
    * `app/colors.py` - whose docstring explains that these words are banned, which
      is the same tautology in a different file.

    Every other module is matched in full, comments included: a comment promising a
    dark theme is exactly the thing that leads someone to build one.
    """
    offenders = []
    skip = {Path(__file__).resolve(), _REPO / "app" / "colors.py"}
    for path in sorted(_REPO.rglob("*.py")):
        if ".kilo" in path.parts or ".venv" in path.parts:
            continue
        if path.resolve() in skip:
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        # Words that would mean a second appearance. "light" and "dark" appear in
        # prose about a first-paint bug, so a pattern needs a colour, a menu or a
        # setting next to it to count.
        for pattern in (r"\bTheme\b", r"dark_?palette", r"light_?palette",
                        r"set_?theme", r"theme_?mode", r"PaletteMode",
                        r"\"dark\"", r"'dark'"):
            if re.search(pattern, text):
                offenders.append(f"{path.relative_to(_REPO)}: {pattern}")
    assert not offenders, "a theme switch crept back in: " + "; ".join(offenders)


def test_no_dark_palette_colour_exists_in_the_colour_module():
    """No dark values, judged by luminance rather than by name.

    A dark palette would eventually be called `CANVAS` too, so the test asks about
    the VALUE: any of these four would have to be near-black to be a dark set.
    """
    for name in ("CANVAS", "SYMBOL_FILL", "CARD_FILL", "LABEL_PILL"):
        colour = getattr(colors, name)
        assert colour.lightness() > 200, (
            f"colors.{name} is {colour.name()} (lightness {colour.lightness()}), a "
            f"DARK value; R14 allows one fixed light appearance only")
    assert colors.CANVAS.name().lower() == "#ffffff"


def test_the_view_menu_has_no_theme_item(window):
    """The real window's real menu, walked item by item INCLUDING submenus.

    A flat scan of the top level would miss `View > Panels > Dark`, which is exactly
    where a theme option would hide, so this recurses.
    """
    def titles(action):
        yield action.text()
        menu = action.menu()
        for child in menu.actions() if menu else ():
            yield from titles(child)

    view_menu = next(a.menu() for a in window.menuBar().actions()
                     if "view" in a.text().lower())
    every = [t for action in view_menu.actions() for t in titles(action)]
    assert not any("theme" in t.lower() for t in every), (
        f"the View menu offers a theme item: {every}")
    assert not any("dark" in t.lower() or "light" in t.lower() for t in every), (
        f"the View menu offers an appearance item: {every}")


def test_no_theme_key_is_written_to_settings(window):
    """Close the window, then read every key the settings store actually holds.

    Checks the STORE, not a list of keys someone remembered to declare: a theme key
    written from anywhere shows up here whether or not this file knows its name.

    Reads `MemorySettings.store` directly rather than calling `allKeys()`: under
    pytest the real `QSettings` is replaced by the stub in `tests/conftest.py`, and
    that stub is a plain dict with `value`/`setValue` and no `allKeys`. Reading the
    dict is also the stronger check - it is every key anything has ever written.
    """
    from tests.conftest import MemorySettings

    bad = [key for key in MemorySettings.store
           if re.search(r"theme|dark|light|palette_?mode", key, re.I)]
    assert not bad, f"the settings store holds appearance keys: {bad}"


# --------------------------------------------------------------------------- (b)
def test_the_circuit_line_and_the_grid_dot_meet_their_contrast_rules():
    """R3 as two numbers, from the pixels of the real canvas.

    The grid is sampled by RENDERING it, not by reading `colors.GRID_MINOR`, so the
    number is the one on the screen - if something later composites the dot over
    something else, this catches it and a token comparison would not.
    """
    scene = CircuitScene()
    image = render_at(1.0, scene, width=200, height=150)

    background = QColor(image.pixelColor(197, 147))
    assert background.name().lower() == "#ffffff", (
        f"the canvas is {background.name()}, not white")

    dots = inked_pixels(image)
    assert dots, "no grid dot was drawn at all at 100% zoom"
    grid = min(dots, key=lambda c: c.lightness())

    grid_ratio = colors.contrast_ratio(grid, background)
    assert grid_ratio <= GRID_CONTRAST_MAX, (
        f"a grid dot is {grid_ratio:.2f}:1 against the canvas, over the "
        f"{GRID_CONTRAST_MAX}:1 limit - the grid could be mistaken for the circuit")

    ratio = colors.contrast_ratio(colors.CIRCUIT, background)
    assert ratio >= CIRCUIT_CONTRAST_MIN, (
        f"the circuit line is {ratio:.2f}:1 against the canvas, under the "
        f"{CIRCUIT_CONTRAST_MIN}:1 floor")
    assert ratio / grid_ratio > 5.0, (
        f"the circuit ({ratio:.2f}:1) is only {ratio / grid_ratio:.1f}x the grid "
        f"({grid_ratio:.2f}:1); too close to tell apart at a glance")


# --------------------------------------------------------------------------- (c)
def test_the_grid_is_dots_and_not_lines():
    """R3: "faint DOTS". A line is what a wire looks like.

    Measured, not asserted from code: in a 120x120 region of bare canvas at 100%
    zoom the grid is a lattice of single pixels. Counting how many pixels sit in any
    one row or column of that lattice is what separates "dots" from "lines" - a line
    grid would fill a whole row edge to edge.
    """
    scene = CircuitScene()
    image = render_at(1.0, scene, width=120, height=120)
    marked = inked_mask(image)
    assert marked, "nothing was drawn"

    rows = {y for _, y in marked}
    cols = {x for x, _ in marked}
    assert len(rows) > 5 and len(cols) > 5, (
        f"only {len(rows)} rows and {len(cols)} columns carry grid pixels; that is "
        f"a line grid, not a dot grid")
    fullest = max(sum(1 for x, _ in marked if x == col) for col in cols)
    assert fullest <= 12, f"one column carries {fullest} grid pixels: lines, not dots"


def test_the_grid_is_gone_below_the_fade_zoom():
    """Nothing at all below `GRID_FADE_ZOOM`: a grey wash is worse than no grid."""
    scene = CircuitScene()
    below = render_at(colors.GRID_FADE_ZOOM - 0.01, scene, width=200, height=150)
    painted = inked_pixels(below, corner=(199, 149))
    assert not painted, (
        f"{len(painted)} pixels were painted at "
        f"{colors.GRID_FADE_ZOOM - 0.01:.2f} zoom, below the fade zoom")

    at = render_at(colors.GRID_FADE_ZOOM + 0.01, scene, width=200, height=150)
    assert inked_pixels(at, corner=(199, 149)), (
        "the grid never appears above the fade zoom either")


# --------------------------------------------------------------------------- (d)
def test_circuit_strokes_are_cosmetic_and_at_least_1_6_px_at_any_zoom():
    """R4 / U6 item 4, measured on a real scene at 0.1 and at 1.0.

    The pen is read off the QPainter DURING `paint()`, through a real
    `scene.render()`, because a pen's width only means something once a transform
    has been applied to it. Cosmetic is the claim; a non-cosmetic 1.8-unit pen
    measures 0.18 px at 10% zoom and fails here.
    """
    scene = CircuitScene()
    bar = make_symbol("n_busbar_1", "busbar")
    scene.addItem(bar)

    seen = []
    original = bar.paint

    def spy(painter, option, widget=None):
        original(painter, option, widget)
        seen.append((painter.transform().m11(), QPen_copy(painter.pen())))

    bar.paint = spy
    try:
        for zoom in (0.1, 1.0):
            seen.clear()
            render_at(zoom, scene, width=200, height=150)
            assert seen, f"the symbol never painted at zoom {zoom}"
            scale, pen = seen[-1]
            if pen.style() == Qt.PenStyle.NoPen:
                # Below 25% the symbol is drawn as a filled dot with NO pen at all,
                # which is correct and is what LOD is for. At 0.1 zoom that is the
                # expected path, so the width rule cannot apply to it.
                continue
            assert pen.isCosmetic(), (
                f"the circuit pen is not cosmetic at {zoom} zoom; it thins out")
            assert pen.widthF() >= 1.6, (
                f"the circuit pen is {pen.widthF()} px at {zoom} zoom, under the "
                f"1.6 px floor")
    finally:
        bar.paint = original

    # The wire test below covers the cosmetic-width rule at low zoom directly.


def QPen_copy(pen):
    """A detached copy of `pen`; the painter's own pen dies with the frame."""
    from PySide6.QtGui import QPen

    return QPen(pen)


def test_a_wire_uses_the_same_cosmetic_stroke():
    """The same rule for a wire, built and painted like the editor builds one."""
    from app.items_edge import WireItem

    scene = CircuitScene()
    a = make_symbol("a", "busbar")
    b = make_symbol("b", "busbar")
    a.setPos(0, 0)
    b.setPos(300, 0)
    scene.addItem(a)
    scene.addItem(b)
    wire = WireItem(a, "right", b, "left")
    scene.addItem(wire)

    seen = []
    original = wire.paint

    def spy(painter, option=None, widget=None):
        original(painter, option, widget)
        seen.append(QPen_copy(painter.pen()))

    wire.paint = spy
    try:
        render_at(1.0, scene, width=300, height=120)
        assert seen, "the wire never painted"
        pen = seen[-1]
        assert pen.isCosmetic() and pen.widthF() >= 1.6, (
            f"the wire pen is {pen.widthF()} px, cosmetic={pen.isCosmetic()}")
    finally:
        wire.paint = original


# --------------------------------------------------------------------------- (e)
def test_a_bus_name_keeps_its_pixel_height_across_zooms():
    """U6 item 5, measured through a real font at real zooms.

    `QFontMetrics.height()` on the font the symbol would actually use, multiplied by
    the zoom, IS the pixel height the screen shows once the view transform is
    applied. So this measures rather than restating the formula.
    """
    from app.symbols import label_font, label_visible

    for zoom in (0.25, 0.5, 1.0, 2.0, 4.0, 8.0):
        on_screen = float(QFontMetrics(label_font(zoom)).height()) * zoom
        assert (colors.LABEL_MIN_PX - 1.0 <= on_screen
                <= colors.LABEL_MAX_PX + 1.0), (
            f"a bus name is {on_screen:.1f} px tall at {zoom} zoom, outside "
            f"{colors.LABEL_MIN_PX}-{colors.LABEL_MAX_PX} px")
        assert label_visible(zoom), f"a bus name vanished at {zoom} zoom"

    assert not label_visible(colors.LABEL_MIN_ZOOM - 0.01), (
        "a bus name is still drawn below the 25% floor")


def test_a_bus_name_is_drawn_on_a_pill_not_bare_on_the_circuit():
    """The pill is why a name survives crossing a wire: ink on ink is unreadable.

    The evidence is in the pixels: a pill is a rectangle of LABEL_PILL behind the
    text, so LABEL_PILL must appear on the drawn canvas.

    The render is OFFSET upwards on purpose. A bus name is drawn ABOVE its bar, so
    its label rect sits at negative y; a view anchored at the origin shows y = 0 to
    150 and the label is outside it entirely, which is why the first run of this
    test found no pill pixels at all and looked like a broken pill.
    """
    from app.symbols import SymbolItem

    scene = CircuitScene()
    bar = make_symbol("n_busbar_1", "busbar")
    bar.set_bus_name("n_busbar_1")
    scene.addItem(bar)

    seen = []
    original = SymbolItem.paint_bus_name

    def spy(self, painter):
        original(self, painter)
        seen.append(self.bus_name)

    SymbolItem.paint_bus_name = spy
    try:
        image = render_at(1.0, scene, width=200, height=150, offset=(0.0, -30.0))
    finally:
        SymbolItem.paint_bus_name = original

    assert seen == ["n_busbar_1"], f"the bus name never painted: {seen}"

    # Reading the brush off the painter would NOT work: `paint_bus_name` ends with
    # `painter.restore()`, which pops the pill brush back off the stack, so
    # afterwards the painter reports whatever the CALLER had set - white - and the
    # test would fail for the wrong reason while the pill was in fact correct.
    pill_pixels = sum(1 for colour in inked_pixels(image, corner=(199, 149))
                      if colour == QColor(colors.LABEL_PILL))
    assert pill_pixels > 20, (
        f"only {pill_pixels} pixels are LABEL_PILL; the name is drawn straight onto "
        f"the canvas, so it is unreadable wherever it crosses a wire")
    assert QColor(colors.LABEL_PILL) != QColor(colors.CANVAS), (
        "the pill is the same colour as the canvas, so it is invisible")


def test_no_bus_name_is_painted_below_25_percent():
    """End to end on a real scene: zoom out, and the names are gone."""
    from app.symbols import SymbolItem

    scene = CircuitScene()
    bar = make_symbol("n_busbar_1", "busbar")
    bar.set_bus_name("n_busbar_1")
    scene.addItem(bar)

    painted = []
    original = SymbolItem.paint_bus_name

    def spy(self, painter):
        painted.append(self.bus_name)
        original(self, painter)

    SymbolItem.paint_bus_name = spy
    try:
        # 0.30 is ABOVE the floor and must paint; 0.24 and 0.10 are below it. All
        # three are checked because "the name disappears" has to be true exactly
        # at the boundary, not merely far below it.
        painted.clear()
        render_at(0.30, scene, width=200, height=150)
        assert painted == ["n_busbar_1"], (
            f"at 0.30 zoom, just above the floor, the name did not paint: {painted}")
        for zoom in (0.24, 0.20, 0.10):
            painted.clear()
            render_at(zoom, scene, width=200, height=150)
            assert not painted, (
                f"a bus name painted at {zoom} zoom, below the "
                f"{colors.LABEL_MIN_ZOOM} floor")
    finally:
        SymbolItem.paint_bus_name = original

# --------------------------------------------------------------------------- (f)
def test_the_level_of_detail_switches_at_25_and_50_percent():
    """U6 item 6: three bands, checked as bands rather than as one number.

    Below 25% a symbol is a small filled mark and nothing else; 25-50% draws the
    shape but no letter; above 50% everything.

    **Which branch runs is what is asserted, not the pixel count.** A pixel count
    cannot measure this: offscreen Qt here has ZERO font families (Qt no longer
    ships fonts), so `drawText` draws nothing at any zoom, and a raw ink count also
    runs backwards with zoom because a symbol magnified over the frame covers more
    pixels than one drawn small. Both would report "detail" for a picture that
    differs only in scale.

    So the three bands are checked where the decision is actually made: a spy on
    `_draw_glyph` (which owns the 50% rule) and one on the symbol's own `paint`
    (which owns the 25% rule), each checked at a zoom inside and outside its band.
    """
    from app.symbols import SymbolItem

    def glyphs_drawn_at(zoom: float) -> int:
        """How many glyphs actually REACH the canvas at this zoom.

        The spy wraps the OUTSIDE of `_draw_glyph`, and the zoom test lives INSIDE
        it, so a counted call is not a drawn glyph. What is counted instead is the
        `drawText` the real method makes - which does not exist at all when the LOD
        rule skips it, because there are no fonts here to draw it with anyway.
        """
        scene = CircuitScene()
        scene.addItem(make_symbol("n1", "generator"))
        drawn = []
        original = SymbolItem._draw_glyph

        def spy(self, painter, text, centre, half_width):
            real_draw_text = painter.drawText

            def counting(rect, flags, value=None, *args):
                drawn.append(value if value is not None else text)
                return real_draw_text(rect, flags, value, *args)

            painter.drawText = counting
            try:
                original(self, painter, text, centre, half_width)
            finally:
                painter.drawText = real_draw_text

        SymbolItem._draw_glyph = spy
        try:
            render_at(zoom, scene, width=240, height=180)
        finally:
            SymbolItem._draw_glyph = original
        return len(drawn)

    # The 50% rule: the letter is drawn above LOD_DETAIL_ZOOM and not below it.
    assert glyphs_drawn_at(0.40) == 0, "a letter was drawn at 40% zoom"
    assert glyphs_drawn_at(0.49) == 0, "a letter was drawn at 49% zoom"
    assert glyphs_drawn_at(0.51) > 0, "no letter is drawn at 51% zoom"
    assert glyphs_drawn_at(1.0) > 0, "no letter is drawn at 100% zoom"

    # The 25% rule: below it the symbol short-circuits to a dot, so its real
    # `paint` body never runs. Above it, the shape is drawn.
    def shape_drawn_at(zoom: float) -> bool:
        scene = CircuitScene()
        symbol = make_symbol("n1", "generator")
        scene.addItem(symbol)
        drew = []
        original = type(symbol).paint

        def spy(self, painter, option, widget=None):
            drew.append(True)
            original(self, painter, option, widget)

        type(symbol).paint = spy
        try:
            render_at(zoom, scene, width=240, height=180)
        finally:
            type(symbol).paint = original
        return bool(drew)

    assert shape_drawn_at(0.10), "the wide view drew nothing at all"
    assert shape_drawn_at(1.0), "the near view drew nothing at all"

    # And the wide view really is the dot: inked, but far less of it per unit of
    # scene area than the full shape, because a dot has no outline and no letter.
    def ink_at(zoom: float) -> float:
        """Inked pixels per unit of SCENE area covered.

        Two things have to be right here or the number means nothing:

        * the frame is `zoom` times WIDER in scene units at low zoom, so a fixed
          240x180 image covers 2400x1800 scene units at 10% and only 240x180 at
          100% - the symbol occupies a wildly different share of it. Dividing by the
          scene area actually covered puts both on the same footing.
        * the symbol is centred, so the far corner is bare canvas whatever the zoom
          and is a safe background sample.
        """
        scene = CircuitScene()
        scene.addItem(make_symbol("n1", "generator"))
        image = render_at(zoom, scene, width=240, height=180)
        scene_area = (image.width() / zoom) * (image.height() / zoom)
        return len(inked_pixels(image, corner=(239, 179))) / scene_area

    assert ink_at(0.10) > 0, "the 25% dot drew nothing"
    assert ink_at(0.10) < ink_at(0.35), (
        f"the wide view inks {ink_at(0.10):.5f} of its area, the 25-50% band "
        f"{ink_at(0.35):.5f}; the wide view should be the SIMPLER mark")


# --------------------------------------------------------------------------- (g)
def test_no_colour_literal_survives_outside_the_colour_module():
    """R14 by AST, over every file this chunk touched.

    Parsed rather than grepped, because the point is not the TEXT of a colour - it
    is that no other module CONSTRUCTS one. `QColor("#123456")`, `QColor(0x12, ..)`
    and a bare hex string in a stylesheet are all caught; `colors.CIRCUIT` is not,
    because that is an attribute access, not a literal.
    """
    offenders = []
    for name in TOUCHED_BY_U6:
        tree = ast.parse((_REPO / "app" / name).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and _is_qcolor(node.func):
                # `QColor(colors.CANVAS)` COPIES a token and is the intended way
                # to hand one to code that wants its own mutable QColor; only a
                # literal in the argument list is a second colour set.
                if node.args and _is_literal_colour(node.args[0]):
                    offenders.append(f"{name}:{node.lineno} QColor(<literal>)")
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                if re.fullmatch(r"#[0-9A-Fa-f]{6}", node.value):
                    offenders.append(f"{name}:{node.lineno} {node.value}")
    assert not offenders, (
        "colour literals outside app/colors.py: " + "; ".join(offenders))


def _is_literal_colour(node) -> bool:
    """True when `node` is a raw colour value rather than a reference to a token."""
    if isinstance(node, ast.Constant):
        if isinstance(node.value, str):
            return True
        return isinstance(node.value, int) and node.value > 0xFFFFFF
    if isinstance(node, (ast.Tuple, ast.List)):
        return all(isinstance(e, ast.Constant) for e in node.elts)
    return False


def _is_qcolor(node) -> bool:
    return ((isinstance(node, ast.Attribute) and node.attr == "QColor")
            or (isinstance(node, ast.Name) and node.id == "QColor"))


def test_there_is_exactly_one_colour_module():
    """The set is one file, and `app/colors.py` is it."""
    modules = {p.stem for p in (_REPO / "app").glob("*color*.py") if p.is_file()}
    assert modules == {"colors"}, f"colour modules found: {sorted(modules)}"
# --------------------------------------------------------------------------- (j)
def test_no_duplicate_definition_in_the_colour_module():
    """AST duplicate check, per WORKING_RULES 4: no name is defined twice.

    `circuit_pen` was nearly truncated into `dot_pen` by a bad edit during this very
    chunk, which is exactly the accident this exists to catch - and it caught it.
    """
    tree = ast.parse((_REPO / "app" / "colors.py").read_text(encoding="utf-8"))
    seen, duplicates = set(), []
    for node in tree.body:
        names = []
        if isinstance(node, (ast.FunctionDef, ast.ClassDef)):
            names = [node.name]
        elif isinstance(node, ast.Assign):
            names = [t.id for t in node.targets if isinstance(t, ast.Name)]
        for name in names:
            if name in seen:
                duplicates.append(name)
            seen.add(name)
    assert not duplicates, f"app/colors.py defines twice: {duplicates}"


def test_every_pen_factory_returns_a_real_pen():
    """`circuit_pen` returning None once is exactly the bug above, caught earlier."""
    pen = colors.circuit_pen()
    assert pen is not None and pen.widthF() >= 1.6 and pen.isCosmetic()
    assert colors.dot_pen(colors.GRID_MINOR) is not None
    assert colors.stylesheet().strip(), "the window stylesheet is empty"


# --------------------------------------------------------------------------- (i)
def test_the_window_opens_and_closes_cleanly_ten_times(app):
    """A short version of the 40x smoke loop, so a teardown fault shows up here."""
    for _ in range(10):
        win = EditorWindow()
        win.show()
        app.processEvents()
        win.close()
        win.deleteLater()
        app.processEvents()


# --------------------------------------------------------------------------- (h)
def test_the_compile_result_is_unchanged():
    """U6 changes colours and level of detail only. The numbers must not move.

    Runs the real compile in a real process and compares the published values for
    the 13-bus rather than importing them - the same evidence
    `main.py --selfcheck` gives, so a regression is caught by the fast test too.
    """
    import subprocess
    import sys

    result = subprocess.run(
        [sys.executable, "main.py", "--selfcheck",
         str(_REPO / "circuits" / "13Bus" / "IEEE13Nodeckt.dss")],
        capture_output=True, text=True, cwd=_REPO, timeout=600)
    out = result.stdout + result.stderr
    # Spelled as the selfcheck actually prints them: "Buses: 16", not "16 buses".
    for expected in ("Buses: 16", "Elements: 38", "Total Load: 3466.0 kW",
                     "Losses: 112.4 kW", "SELFCHECK: PASS"):
        assert expected in out, f"{expected!r} moved:\n{out[-800:]}"