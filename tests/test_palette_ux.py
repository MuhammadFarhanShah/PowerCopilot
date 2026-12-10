"""U3 palette UX tests (R5 slim rebuild).

Every test here drives the REAL window. Each section carries the requirement letter
from the chunk spec (a–j) and states whether the test fails without its fix.

Colour literals in this file must stay in sync with the class attributes on
`SymbolTile` in `app/palette.py` (where all palette colours live until U6).
"""
from __future__ import annotations

import ast
import os
import pathlib

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import Qt, QPoint, QPointF, QEvent  # noqa: E402
from PySide6.QtGui import QColor, QKeyEvent                # noqa: E402
from PySide6.QtWidgets import QApplication                 # noqa: E402

from app.palette import SymbolTile  # noqa: E402

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture(scope="module")
def app():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    instance = QApplication.instance() or QApplication([])
    yield instance
    instance.processEvents()


@pytest.fixture
def window(app):
    from app.editor_window import EditorWindow
    win = EditorWindow()
    win.show()
    app.processEvents()
    yield win
    win.close()
    win.deleteLater()
    app.processEvents()


# ---------------------------------------------------------------------------
# (a) No QFrame/QPushButton frame: every palette button is flat
#     test fails without fix: YES — old code used StyledPanel which draws a frame
# ---------------------------------------------------------------------------

def test_no_tile_border_in_idle_state(window, app):
    """(a) Every button is auto-raise and its stylesheet draws no border.

    The old tile was a QFrame with frameShape=StyledPanel, which painted the grey
    box the owner complained about. The button is now a QToolButton with autoRaise
    on (no frame, no bevel) plus a stylesheet whose only rules are background
    colours. Without either of those the box comes back.

    Presentation change from the previous version of this test: it asserted
    `frameShape() == NoFrame`, which no longer exists on a QToolButton. The claim
    being tested is identical - no frame and no border rule - and is now checked
    against the widget that actually draws it.
    """
    from PySide6.QtWidgets import QToolButton
    from app.palette import PALETTE_ORDER

    for kind in PALETTE_ORDER:
        tile = window.palette.tiles[kind]
        assert isinstance(tile, QToolButton), (
            f"{kind} tile is a {type(tile).__name__}, not a QToolButton")
        assert tile.autoRaise(), (
            f"{kind} tile has autoRaise off, so it draws a frame")
        ss = tile.styleSheet()
        assert "border: none" in ss, (
            f"{kind} tile stylesheet must state 'border: none': {ss!r}")
        # No rule anywhere in the sheet may draw a border other than `none`.
        for rule in ss.split("}"):
            if "border" in rule and "border: none" not in rule:
                raise AssertionError(
                    f"{kind} tile stylesheet draws a border: {rule!r}")
        assert "border-radius" not in ss, (
            f"{kind} tile stylesheet has border-radius (makes a box): {ss!r}")


# ---------------------------------------------------------------------------
# (b) PIXEL test: idle tile edges equal the dock background — no outline
#     test fails without fix: YES — old border pixel is #d8dee4, not #ffffff
# ---------------------------------------------------------------------------

def test_idle_tile_pixels_match_dock_background(window, app):
    """(b) Every sampled pixel of an idle button equals the dock background.

    This is the pixel proof of "no box". Two things are sampled:

    * the outer 1-px ring of every button - this is where a border would be;
    * the GAP between two neighbouring buttons - if each button drew its own
      background box, the gap would show it.

    Both must be the dock background, #FFFFFF. The old tile painted a 1 px
    `#D8DEE4` border and a white fill of its own, so the ring test fails without
    the fix.

    Sampled on the WHOLE palette rather than one button, so a button that is
    correct while its neighbour is not cannot pass.
    """
    from app.palette import BG_IDLE, PALETTE_ORDER

    window.palette.arm(None)          # nothing armed, nothing hovered
    app.processEvents()

    panel = window.palette
    image = panel.grab().toImage()
    # `pixelColor`, not `QColor(image.pixel(...))`: `pixel()` returns a packed ARGB
    # int and QColor(int) does not decode it, so every read back as opaque black.
    dock_bg = image.pixelColor(1, 1).name()
    assert dock_bg == BG_IDLE.name(), (
        f"the palette background is {dock_bg}, expected {BG_IDLE.name()}")

    # 1. The outer ring of every button.
    rings: list[tuple[int, int, int]] = []
    for kind in PALETTE_ORDER:
        tile = panel.tiles[kind]
        top_left = tile.mapTo(panel, QPoint(0, 0))
        for x in range(tile.width()):
            rings.append((kind, top_left.x() + x, top_left.y()))
            rings.append((kind, top_left.x() + x, top_left.y() + tile.height() - 1))
        for y in range(tile.height()):
            rings.append((kind, top_left.x(), top_left.y() + y))
            rings.append((kind, top_left.x() + tile.width() - 1, top_left.y() + y))

    wrong = [(k, x, y, image.pixelColor(x, y).name())
             for (k, x, y) in rings if image.pixelColor(x, y).name() != dock_bg]
    assert not wrong, (
        f"{len(wrong)} idle edge pixels are not the dock background "
        f"{dock_bg}; first 5 = {wrong[:5]}")

    # 2. The gap between the first two buttons, which sit side by side.
    first = panel.tiles[PALETTE_ORDER[0]]
    second = panel.tiles[PALETTE_ORDER[1]]
    left_x = first.mapTo(panel, QPoint(0, 0)).x() + first.width()
    right_x = second.mapTo(panel, QPoint(0, 0)).x()
    gap_bad = []
    for x in range(left_x, right_x):
        for y in range(first.mapTo(panel, QPoint(0, 0)).y(),
                       first.mapTo(panel, QPoint(0, 0)).y() + first.height()):
            name = image.pixelColor(x, y).name()
            if name != dock_bg:
                gap_bad.append((x, y, name))
    assert not gap_bad, (
        f"the {right_x - left_x} px gap between two idle buttons is not the dock "
        f"background; first 5 = {gap_bad[:5]}")


# ---------------------------------------------------------------------------
# (c) Icon size between 18 and 24 px
#     test fails without fix: YES — ICON_SIZE was 36 which is outside [18, 24]
# ---------------------------------------------------------------------------

def test_icon_size_between_18_and_24_px(window, app):
    """(c) The ICON is 18-24 px, and the button is 26-28 px around it.

    R5 sizes the icon ("about as wide as a mouse cursor, about 18-22 px") and the
    chunk sizes the button ("fixed small button size, about 26-28 px"). They are
    different things: the button carries the icon plus the 2 px of air on each
    side where the hover and armed highlights are visible. A 26 px icon inside a
    26 px button would leave the highlight nowhere to show.

    Presentation change: the old test asserted `tile.width() <= 24`, which is now
    the ICON's size, not the button's. The 18-24 window still applies - to the
    icon - and the button is checked separately against the 26-28 window.

    Fails without the fix: yes. ICON_SIZE was 36 px before U3, outside [18, 24].
    """
    from app.palette import BUTTON_SIZE, ICON_SIZE, PALETTE_ORDER

    assert 18 <= ICON_SIZE <= 24, (
        f"ICON_SIZE = {ICON_SIZE} is outside the 18-24 px window (R5)")
    assert 26 <= BUTTON_SIZE <= 28, (
        f"BUTTON_SIZE = {BUTTON_SIZE} is outside the 26-28 px window (chunk spec)")
    assert BUTTON_SIZE > ICON_SIZE, (
        "the button must be larger than the icon, or the highlight has nowhere "
        "to show")

    for kind in PALETTE_ORDER:
        tile = window.palette.tiles[kind]
        icon_w = tile.iconSize().width()
        icon_h = tile.iconSize().height()
        assert 18 <= icon_w <= 24, (
            f"{kind} icon width = {icon_w} px, not in [18, 24]")
        assert 18 <= icon_h <= 24, (
            f"{kind} icon height = {icon_h} px, not in [18, 24]")
        assert 26 <= tile.width() <= 28, (
            f"{kind} button width = {tile.width()} px, not in [26, 28]")
        assert 26 <= tile.height() <= 28, (
            f"{kind} button height = {tile.height()} px, not in [26, 28]")
        # The icon really is rendered, not an empty pixmap.
        assert not tile.icon().isNull(), f"{kind} has no icon at all"
        pixmap = tile.icon().pixmap(ICON_SIZE, ICON_SIZE)
        assert not pixmap.isNull(), f"{kind} icon has no pixmap"
        assert pixmap.width() == ICON_SIZE, (
            f"{kind} icon pixmap is {pixmap.width()} px, expected {ICON_SIZE}")


def test_icons_are_sharp_on_a_high_dpi_screen(window, app):
    """(c-DPR) The icon's source pixmap is allocated and tagged for the ratio.

    A 22 px pixmap with no device-pixel-ratio tag is assumed to be 1:1, so on a
    150% display Qt scales it up to 33 device pixels and the icon is visibly
    soft. The pixmap must be `size * ratio` device pixels AND carry that ratio,
    or Qt cannot know how big it really is.

    The check reads the pixmap `symbol_icon` put IN, not one pulled back out of
    the QIcon: `QIcon.pixmap()` re-renders through the icon engine and reports
    the ratio of the screen it asked, which would make this test pass no matter
    what `symbol_icon` did. That is why `symbol_icon` exposes `_source_pixmap`.

    Every ratio is checked explicitly, not just the live one, because the test
    machine usually sits at 1.0 and would never exercise the 1.5 path.
    """
    from app.palette import ICON_SIZE, PALETTE_ORDER, symbol_icon

    for ratio in (1.0, 1.25, 1.5, 2.0):
        for kind in PALETTE_ORDER:
            pixmap = symbol_icon(kind, ICON_SIZE, ratio)._source_pixmap
            assert pixmap.devicePixelRatio() == ratio, (
                f"{kind} at {ratio}x has devicePixelRatio "
                f"{pixmap.devicePixelRatio()}, so Qt will rescale it and blur it")
            expected = int(round(ICON_SIZE * ratio))
            assert pixmap.width() == expected, (
                f"{kind} at {ratio}x is {pixmap.width()} device px, expected "
                f"{expected} ({ICON_SIZE} logical px * {ratio})")
            # And something was actually drawn into it.
            image = pixmap.toImage()
            assert any(image.pixelColor(x, y).alpha() != 0
                       for x in range(image.width()) for y in range(image.height())), (
                f"{kind} at {ratio}x rendered an entirely empty pixmap")


# ---------------------------------------------------------------------------
# (d) Tooltip text == the element's name for EVERY entry (nothing else)
#     test fails without fix: YES — old tooltip was "Name - drag onto the canvas..."
# ---------------------------------------------------------------------------

def test_tooltip_is_name_only(window, app):
    """(d) Every tile's tooltip is exactly the display name, no extra text.

    The old tooltip was "{name} - drag onto the canvas, or click to arm it...".
    R5 says "Hovering shows ONLY the element's name as a tooltip." Nothing else.
    Without this fix the tooltip contains the dash and description, and == fails.
    """
    from app.palette import DISPLAY_NAMES, PALETTE_ORDER

    for kind in PALETTE_ORDER:
        tile = window.palette.tiles[kind]
        expected = DISPLAY_NAMES[kind]
        actual = tile.toolTip()
        assert actual == expected, (
            f"{kind} tooltip is {actual!r}, expected exactly {expected!r}")


# ---------------------------------------------------------------------------
# (b2) Hover gives a light highlight and the idle state gives none
#     test fails without fix: YES — with no :hover rule the pointer changes nothing
# ---------------------------------------------------------------------------

def test_hovering_a_button_lights_it_and_leaving_puts_it_back(window, app):
    """(b2) R5: "Highlight only on hover and for the armed tool."

    Hover is driven through Qt's own `:hover` rule, so it is checked by moving
    the real pointer over the button with a real QEnterEvent/QLeaveEvent rather
    than by calling a helper.

    Three states are compared: idle, hovered, and left-again. The hovered grab
    must differ from idle, and leaving must return the button to exactly the idle
    pixels - a highlight that sticks after the pointer has gone would be a bug the
    owner would notice immediately.
    """
    from app.palette import BG_HOVER, BG_IDLE, PALETTE_ORDER

    kind = PALETTE_ORDER[0]
    tile = window.palette.tiles[kind]

    window.palette.arm(None)
    app.processEvents()
    idle = tile.grab().toImage()

    enter = QEvent(QEvent.Type.Enter)
    app.sendEvent(tile, enter)
    app.processEvents()
    hovered = tile.grab().toImage()

    leave = QEvent(QEvent.Type.Leave)
    app.sendEvent(tile, leave)
    app.processEvents()
    after = tile.grab().toImage()

    def corner(image):
        return image.pixelColor(1, 1).name()

    assert corner(hovered) == BG_HOVER.name(), (
        f"the hovered corner is {corner(hovered)}, expected {BG_HOVER.name()} - "
        f"R5 asks for a light highlight on hover")
    assert corner(idle) == BG_IDLE.name(), (
        f"the idle corner is {corner(idle)}, expected {BG_IDLE.name()}")
    assert corner(after) == corner(idle), (
        f"after leaving, the corner is {corner(after)}, not the idle "
        f"{corner(idle)} - the highlight stuck")


# ---------------------------------------------------------------------------
# (e) Entries == set(SYMBOLS) minus the documented non-placeable kinds
#     test fails without fix: N/A — palette entries were already correct, just
#     verifying the relationship is maintained
# ---------------------------------------------------------------------------

def test_palette_entries_match_symbols_minus_line(window, app):
    """(e) The palette offers every drawable kind except 'line'.

    'line' is an edge, not a node — it cannot be dragged from the palette.
    All other SYMBOLS kinds must be present. This test has always passed, but
    it is explicitly re-verified here as part of the U3 acceptance suite.
    """
    from app.palette import PALETTE_ORDER
    from app.symbols import SYMBOLS

    assert set(PALETTE_ORDER) == set(SYMBOLS) - {"line"}, (
        f"Palette mismatch: in palette not in SYMBOLS: "
        f"{set(PALETTE_ORDER) - set(SYMBOLS)}, "
        f"in SYMBOLS not in palette: {set(SYMBOLS) - {'line'} - set(PALETTE_ORDER)}")

    assert set(window.palette.tiles.keys()) == set(PALETTE_ORDER), (
        "Tile dict keys do not match PALETTE_ORDER")


# ---------------------------------------------------------------------------
# (f) Dock width <= 6% at 1920 and no scroll bar at both 1366 and 1920
#     test fails without fix: YES — old dock was 230 px = 11.98% at 1920
# ---------------------------------------------------------------------------

def test_palette_dock_width_le_6_pct(window, app):
    """(f-width) Palette dock is at most 6% of a 1920-wide window.

    The old dock was 230 px (11.98%). PALETTE_DOCK_WIDTH = 60 gives 3.1%.
    Without this fix the dock is 230 px and the assertion fails.
    """
    from app.editor_window import PALETTE_DOCK_WIDTH

    # Test at 1920
    window.resize(1920, 1080)
    app.processEvents()
    dock_w = window._system_dock.width()
    win_w = window.width()
    pct = dock_w / win_w * 100
    assert pct <= 6.0, (
        f"Palette dock is {dock_w} px = {pct:.1f}% of {win_w} px window; must be <= 6%")
    assert PALETTE_DOCK_WIDTH <= 116, (  # 6% of 1920 = 115.2
        f"PALETTE_DOCK_WIDTH = {PALETTE_DOCK_WIDTH} exceeds 6% of 1920 px")


def test_no_scrollbar_at_both_resolutions(window, app):
    """(f-scroll) All palette entries visible without a scrollbar at 1920 and 1366.

    With ICON_SIZE = 36 and 4px spacing, 7 rows needed 280 px, which exceeded
    a 1366x768 window's available dock height and produced a scrollbar.
    With ICON_SIZE = 22 and 2px spacing, 7 rows need ~168 px — well within any
    modern display height. Without the fix the scroll maximum is 64 at 1366.
    """
    from app.palette import PalettePanel

    scroll = window.palette.findChild(
        __import__("PySide6.QtWidgets", fromlist=["QScrollArea"]).QScrollArea)

    for w, h in ((1920, 1080), (1366, 768)):
        window.resize(w, h)
        app.processEvents()
        vsb = window.palette.findChild(
            __import__("PySide6.QtWidgets",
                       fromlist=["QScrollBar"]).QScrollBar,
            options=Qt.FindChildOption.FindChildrenRecursively)
        # Grab the vertical scroll bar from the scroll area inside PalettePanel
        from PySide6.QtWidgets import QScrollArea
        sa = window.palette.findChild(QScrollArea)
        if sa:
            max_val = sa.verticalScrollBar().maximum()
            assert max_val == 0, (
                f"At {w}x{h}: palette scrollbar max = {max_val} (should be 0 — "
                f"all icons must be visible without scrolling)")


# ---------------------------------------------------------------------------
# (g) Drag places right kind; click arms; Esc disarms
#     test fails without fix: N/A for existing mechanism, YES for the drag test
# ---------------------------------------------------------------------------

def test_drag_places_right_kind(window, app):
    """(g) A drop event with the palette MIME type places the correct symbol.

    This exercises the full path: MIME_TYPE -> dropEvent -> add_symbol.

    The canvas is emptied with `scene.clear_canvas()`, NOT `QGraphicsScene.clear()`.
    `clear()` deletes EVERY item in the scene, and the scene's items include the
    window's own overlays - `VoltageOverlay`, `ConnectHintOverlay`,
    `HoverOverlay` - which the window still holds references to. The next gesture
    then raised `RuntimeError: Internal C++ object already deleted` from inside a
    Qt slot, and because `main` installs a `sys.excepthook` that raises a MODAL
    `QMessageBox`, that exception turned into an infinite hang: two full pytest
    runs froze here before it was found. `clear_canvas()` is the gesture-aware
    path the program itself uses for File > New, and it leaves the overlays alone.
    """
    from PySide6.QtCore import QMimeData
    from PySide6.QtGui import QDropEvent
    from app.palette import MIME_TYPE, PALETTE_ORDER

    for kind in PALETTE_ORDER[:3]:  # spot-check first three to keep test fast
        window.scene.clear_canvas()
        window.undo_stack.clear()
        app.processEvents()

        view = window.view
        centre = QPointF(view.viewport().rect().center())
        data = QMimeData()
        data.setData(MIME_TYPE, kind.encode("utf-8"))
        event = QDropEvent(centre, Qt.DropAction.CopyAction, data,
                           Qt.MouseButton.LeftButton,
                           Qt.KeyboardModifier.NoModifier)
        view.dropEvent(event)
        app.processEvents()

        syms = window.scene.symbols()
        assert len(syms) == 1, f"Expected 1 symbol after dropping {kind}, got {len(syms)}"
        assert syms[0].kind == kind, (
            f"Dropped {kind!r} but got {syms[0].kind!r}")


def test_a_real_mouse_drag_from_a_button_starts_a_drag(window, app):
    """(g) Press and move on a real button really does start a drag.

    This is the gesture R5 requires and the one that was missing. `start_drag`
    existed but NOTHING called it: there was no mouse-move handler on the tile, so
    dragging a button onto the canvas did nothing at all. Only click-to-arm
    worked, and `test_drag_places_right_kind` passed anyway because it built a
    QDropEvent by hand and never went near a button.

    So this drives the actual handlers with real QMouseEvents - press, then move
    past `QApplication.startDragDistance()` - and checks that a drag was built
    carrying THIS button's kind.

    The drag is inspected rather than completed: `QDrag.exec()` returns at once
    with IgnoreAction on the offscreen platform, so there is no drop to wait for.
    What is proved here is that the gesture starts a drag with the right payload;
    `test_drag_places_right_kind` proves that payload places the right symbol.
    Together they cover the whole path, and neither half can pass alone.

    Fails without the fix: yes. Without `mouseMoveEvent` no drag is ever created.
    """
    from PySide6.QtGui import QDrag, QMouseEvent
    from PySide6.QtWidgets import QApplication
    from app.palette import MIME_TYPE, PALETTE_ORDER

    built: list[QDrag] = []
    original_start = SymbolTile.start_drag

    def spy(self):
        drag = original_start(self)
        built.append(drag)
        return drag

    SymbolTile.start_drag = spy
    try:
        kind = PALETTE_ORDER[3]
        tile = window.palette.tiles[kind]
        centre = QPointF(tile.width() / 2, tile.height() / 2)

        press = QMouseEvent(QMouseEvent.Type.MouseButtonPress, centre,
                            Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton,
                            Qt.KeyboardModifier.NoModifier)
        tile.mousePressEvent(press)
        app.processEvents()
        assert not built, "the press alone must not start a drag"

        # Past Qt's own drag threshold, so this cannot be confused with a click.
        far = centre + QPointF(QApplication.startDragDistance() + 20, 0)
        move = QMouseEvent(QMouseEvent.Type.MouseMove, far,
                           Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton,
                           Qt.KeyboardModifier.NoModifier)
        tile.mouseMoveEvent(move)
        app.processEvents()
    finally:
        SymbolTile.start_drag = original_start

    assert len(built) == 1, (
        f"press-then-move on the {kind!r} button started {len(built)} drags; "
        f"a real drag needs exactly one")
    drag = built[0]
    payload = bytes(drag.mimeData().data(MIME_TYPE)).decode("utf-8")
    assert payload == kind, (
        f"dragging the {kind!r} button carried {payload!r}")
    assert not drag.pixmap().isNull(), (
        "the drag must carry a pixmap, or the cursor shows nothing under it")


def test_a_small_movement_is_a_click_not_a_drag(window, app):
    """(g-2) A press with a tiny wobble must still arm, not drag.

    The drag threshold has to be Qt's `startDragDistance`, not "any movement at
    all": a user clicking a 26 px button always moves the mouse a pixel or two,
    and treating that as a drag would make click-to-arm unusable.

    Fails without the fix: yes. With no threshold at all, this wobble starts a
    drag and the tool is never armed.
    """
    from PySide6.QtGui import QMouseEvent
    from PySide6.QtWidgets import QApplication
    from app.palette import PALETTE_ORDER

    built: list[object] = []
    original_start = SymbolTile.start_drag
    SymbolTile.start_drag = lambda self: built.append(self) or original_start(self)
    try:
        kind = PALETTE_ORDER[5]
        tile = window.palette.tiles[kind]
        centre = QPointF(tile.width() / 2, tile.height() / 2)

        press = QMouseEvent(QMouseEvent.Type.MouseButtonPress, centre,
                            Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton,
                            Qt.KeyboardModifier.NoModifier)
        tile.mousePressEvent(press)

        wobble = centre + QPointF(1, 1)   # 2 px: less than the threshold
        assert (wobble - centre).manhattanLength() < QApplication.startDragDistance()
        move = QMouseEvent(QMouseEvent.Type.MouseMove, wobble,
                           Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton,
                           Qt.KeyboardModifier.NoModifier)
        tile.mouseMoveEvent(move)
        app.processEvents()
    finally:
        SymbolTile.start_drag = original_start

    assert not built, (
        "a 2 px wobble started a drag; the threshold must be startDragDistance")
    assert window.palette.armed == kind, (
        f"the click did not arm the tool: armed={window.palette.armed!r}")


def test_click_arms_palette_tile(window, app):
    """(g) Clicking a tile sets palette.armed to that kind."""
    from PySide6.QtGui import QMouseEvent

    window._arm_tool(None)
    app.processEvents()

    kind = "busbar"
    tile = window.palette.tiles[kind]
    click = QMouseEvent(QMouseEvent.Type.MouseButtonPress, QPointF(1, 1),
                        Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton,
                        Qt.KeyboardModifier.NoModifier)
    tile.mousePressEvent(click)
    app.processEvents()
    assert window.palette.armed == kind, (
        f"Expected armed={kind!r}, got {window.palette.armed!r}")


def test_esc_disarms_palette(window, app):
    """(g) Pressing Escape clears palette.armed to None."""
    window._arm_tool("load")
    app.processEvents()
    assert window.palette.armed == "load"

    key_event = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Escape,
                          Qt.KeyboardModifier.NoModifier)
    window.keyPressEvent(key_event)
    app.processEvents()
    assert window.palette.armed is None, (
        f"Esc did not disarm; palette.armed = {window.palette.armed!r}")


# ---------------------------------------------------------------------------
# (h) Armed button is visibly different from idle (pixel compare)
#     test fails without fix: YES — without set_armed the bg is the same
# ---------------------------------------------------------------------------

def test_armed_tile_pixel_differs_from_idle(window, app):
    """(h) An armed button is visibly different from an idle one.

    Two things are checked, and the second is the one that matters:

    * the CORNER pixel - the one place on the button that is background and
      nothing else - is the idle colour when idle and the armed accent when armed;
    * a decent number of pixels differ between the two grabs.

    The corner check is what makes this test able to fail. An earlier version only
    counted differing pixels anywhere in the grab, and it PASSED with `set_armed`
      doing nothing at all, because Qt was already changing something else in the
    same grab (the focus/hover state). A test that cannot fail is not a test.

    Fails without the fix: yes. `set_armed` not calling `setChecked` leaves the
    corner at the idle colour.
    """
    from app.palette import BG_ARMED, BG_IDLE, PALETTE_ORDER

    kind = PALETTE_ORDER[0]
    tile = window.palette.tiles[kind]

    window.palette.arm(None)
    app.processEvents()
    idle_img = tile.grab().toImage()

    window.palette.arm(kind)
    app.processEvents()
    armed_img = tile.grab().toImage()

    window.palette.arm(None)
    app.processEvents()

    # 1. The corner: background only, so it must show the state colour exactly.
    idle_corner = idle_img.pixelColor(1, 1).name()
    armed_corner = armed_img.pixelColor(1, 1).name()
    assert idle_corner == BG_IDLE.name(), (
        f"idle corner is {idle_corner}, expected {BG_IDLE.name()}")
    assert armed_corner == BG_ARMED.name(), (
        f"armed corner is {armed_corner}, expected {BG_ARMED.name()} - an armed "
        f"button must be a clear accent highlight")

    # 2. And the whole button really did change, not just one pixel.
    w, h = idle_img.width(), idle_img.height()
    diffs = sum(
        1 for x in range(w) for y in range(h)
        if idle_img.pixel(x, y) != armed_img.pixel(x, y)
    )
    assert diffs > 50, (
        f"only {diffs} pixels differ between idle and armed; the highlight is "
        f"too small to see")


# ---------------------------------------------------------------------------
# (i) Palette dock is its own narrow dock, NOT tabbed with Properties/AI
#     test fails without fix: YES — old code tabified system with properties
# ---------------------------------------------------------------------------

def test_palette_is_own_dock_not_tabbed(window, app):
    """(i) The palette dock is not tabbed with the AI dock, and is slim.

    Old code: tabifyDockWidget(self._system_dock, self._properties_dock).
    After U3: the palette was its own strip to the right of a Properties/AI tab
    group. After U4 there is NO Properties dock at all - properties are a window -
    and the owner asked for the AI dock on the far right with the palette to its
    left. So the neighbour to compare against is now the AI dock, not Properties.

    Without the fix, the palette is either tabbed with the AI dock (so one of the
    two is parked off-screen) or is the rightmost panel instead.
    """
    window.resize(1920, 1080)
    app.processEvents()

    sys_g = window._system_dock.geometry()
    ai_g = window._docks["ai"].geometry()

    assert sys_g.x() >= 0, (
        f"Palette dock is off-screen at x={sys_g.x()} — it may be tabbed/hidden")
    assert ai_g.x() >= 0, (
        f"AI dock is off-screen at x={ai_g.x()}")

    # U4: the palette sits to the LEFT of the AI dock, and is slim.
    from app.editor_window import PALETTE_DOCK_WIDTH
    assert window._system_dock.width() <= PALETTE_DOCK_WIDTH, (
        f"Palette dock width = {window._system_dock.width()} > {PALETTE_DOCK_WIDTH}")
    assert ai_g.left() >= sys_g.right() - 2, (
        "the palette is not to the left of the AI dock")
    assert window._docks["ai"].width() > window._system_dock.width(), (
        "the AI dock should be wider than the slim palette strip")


# ---------------------------------------------------------------------------
# (j) AST duplicate-definition check on every file touched by U3
#     test fails without fix: would fail if a duplicate function is introduced
# ---------------------------------------------------------------------------

_TOUCHED_FILES = [
    pathlib.Path(__file__).resolve().parent.parent / "app" / "palette.py",
    pathlib.Path(__file__).resolve().parent.parent / "app" / "symbols.py",
    pathlib.Path(__file__).resolve().parent.parent / "app" / "editor_window.py",
    pathlib.Path(__file__).resolve().parent.parent / "main.py",
    pathlib.Path(__file__).resolve().parent / "test_palette_ux.py",
    pathlib.Path(__file__).resolve().parent / "test_canvas_editing.py",
    pathlib.Path(__file__).resolve().parent / "test_editor_window.py",
    pathlib.Path(__file__).resolve().parent / "test_overlays.py",
]


def _top_level_names(path: pathlib.Path) -> list[str]:
    """Return all top-level function and class names defined in path."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    return [node.name for node in ast.walk(tree)
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
            and node.col_offset == 0]


@pytest.mark.parametrize("path", _TOUCHED_FILES, ids=[p.name for p in _TOUCHED_FILES])
def test_no_duplicate_top_level_definitions(path):
    """(j) No function or class is defined twice at module level in any touched file.

    A duplicate means two implementations of the same thing, which violates
    AGENTS.md rule 1. Detected by AST so it cannot be fooled by a comment.
    """
    names = _top_level_names(path)
    seen: dict[str, int] = {}
    dupes: list[str] = []
    for name in names:
        seen[name] = seen.get(name, 0) + 1
        if seen[name] == 2:
            dupes.append(name)
    assert not dupes, (
        f"{path.name} has duplicate top-level definitions: {dupes}")
