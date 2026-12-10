"""The palette of placeable symbols - ROADMAP step 8, R5 slim rebuild (U3).

Lives in its own narrow dock on the right edge. Two ways to place a symbol:

**Drag** a tile onto the canvas. The tile's drag data carries only the node kind,
so the scene builds the symbol itself and the palette never touches the drawing.

**Click** a tile to arm it, then click the canvas. The armed tile is highlighted,
and Escape or a right-click puts the tool away.

Every button shows the real symbol, drawn by `symbol_icon` through the same
`paint()` the canvas uses. An icon drawn as text, or as a separate hand-made
miniature, would be a second drawing of the symbol set, free to drift from the
first - which is the class of bug this project has already been bitten by.
"""
from __future__ import annotations

from PySide6.QtCore import QMimeData, QPoint, QSize, Qt, Signal
from PySide6.QtGui import QColor, QDrag, QIcon, QImage, QPainter, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QGridLayout,
    QScrollArea,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from app.symbols import paint_symbol_small

#: The mime type carries the node kind. Namespaced so a drop from anywhere else -
#: a file manager, a browser - is refused rather than half-interpreted.
MIME_TYPE = "application/x-powercopilot-symbol"

#: The node kinds offered, in the order a one-line diagram is read.
#:
#: "line" is deliberately NOT here. In the designer model a line is an *edge*
#: (`EdgeType`), not a node - `NodeType` does not include it - because a Line is an
#: OpenDSS object carrying its own impedance, which is exactly why its two ends stay
#: on separate buses. The first version offered it as a placeable symbol; the model
#: then rejected the whole circuit, and because connectivity errors were being
#: swallowed, every bus name on the canvas silently went empty. It is now the Line
#: *tool* in the toolbar, which draws a line edge between two terminals.
#:
#: `breaker`, `generator`, `pvsystem`, `storage`, `fuse`, `recloser` and `relay`
#: were all drawable from step 13 but absent from here, because they could only
#: arrive from a file. That made the editor read as though it supported eight
#: devices when it supports fifteen: an opened feeder was full of symbols the
#: palette could not produce, and nothing on screen said so. A symbol that can be
#: drawn should be placeable.
PALETTE_ORDER = ("vsource", "busbar", "load", "transformer", "capacitor", "reactor",
                 "regulator",
                 "breaker", "fuse", "recloser", "relay", "generator", "pvsystem",
                 "storage", "ground")

#: What the tiles call the nodes. The model's own type names are for the code; a
#: user reading a one-line diagram wants "Source", not "vsource".
DISPLAY_NAMES = {
    "vsource": "Source",
    "busbar": "Bus",
    "line": "Line",
    "load": "Load",
    "transformer": "Transformer",
    "capacitor": "Capacitor",
    "reactor": "Reactor",
    "regulator": "Regulator",
    "breaker": "Breaker",
    "fuse": "Fuse",
    "recloser": "Recloser",
    "relay": "Relay",
    "generator": "Generator",
    "pvsystem": "PV System",
    "storage": "Battery",
    "ground": "Ground",
}


#: The icon's edge, in logical pixels. This is the DRAWING, not the button: the
#: button is a little larger (see `BUTTON_SIZE`) so the hover and armed
#: highlights have somewhere to show.
ICON_SIZE = 22

#: The button's edge, in logical pixels. R5 asks for a fixed 26-28 px button;
#: 26 px holds the 22 px icon plus 2 px of air on each side for the highlight.
BUTTON_SIZE = 26

#: Buttons per row.  Two columns is what makes the panel a slim strip.
PALETTE_COLUMNS = 2


# --- the palette's colours ----------------------------------------------------
#
# From `app/colors.py`, the ONE colour set (R14). The names stay here because the
# palette stylesheet and `tests/test_palette_ux.py` already use them; what U6 moved
# is where the VALUE is defined. `BG_ARMED` is deliberately the accent wash rather
# than a second blue: the armed tile must be the most visible thing in the panel,
# and the only bright colour in the editor is `colors.ACCENT`.
from app import colors

#: Fully transparent. The icon is painted onto an ARGB image that must start with
#: NOTHING in it: this is the alpha-0 of the palette, not a colour of its own, and it
#: is the value whose wrongness produced the "black tile" bug - an opaque black fill
#: on a format with no alpha channel reads as a dark box behind every icon.
TRANSPARENT = QColor(0, 0, 0, 0)

BG_IDLE = QColor(colors.CANVAS)
BG_HOVER = QColor(colors.HOVER_WASH)
BG_ARMED = QColor(colors.ACCENT_WASH)

#: The button's stylesheet, written once. `border: none` is explicit because the
#: application stylesheet gives every QToolButton a 1 px transparent border, and
#: a transparent border still reserves space and can show through as a hairline on
#: some styles. Flat buttons have no frame and no auto-raise bevel either way, so
#: the only thing that can draw a box here is this rule - and it draws none.
BUTTON_STYLESHEET = f"""
QToolButton#symbol-tile {{
    background: {BG_IDLE.name()};
    border: none;
}}
QToolButton#symbol-tile:hover {{
    background: {BG_HOVER.name()};
}}
QToolButton#symbol-tile:checked {{
    background: {BG_ARMED.name()};
}}
"""


def symbol_icon(kind: str, size: int = ICON_SIZE,
                ratio: float | None = None) -> QIcon:
    """Render `kind` into a QIcon at `size` logical pixels, sharp at any screen.

    The pixmap is allocated at `size * ratio` device pixels and tagged with that
    ratio, which is what Qt requires for a high-DPI icon: an untagged pixmap is
    assumed to be 1:1 and gets blurred when Qt scales it up on a 150% display.

    The drawing is `paint_symbol_small` - the same call the canvas uses - so an
    icon can never show a Load that differs from the Load that gets placed.
    """
    if ratio is None:
        ratio = float(QApplication.primaryScreen().devicePixelRatio()) \
            if QApplication.primaryScreen() is not None else 1.0
    box = max(1, int(round(size * ratio)))
    # An ARGB image, NOT a bare QPixmap: a QPixmap(w, h) is created in RGB32 on
    # this platform, which has NO alpha channel at all, so a "transparent"
    # background silently becomes opaque black and the icon carries a dark box
    # into the button - the same class of "black palette" bug the old preview
    # widget had. QImage with an explicit ARGB format keeps the alpha, and
    # `fromImage` preserves it into the pixmap.
    image = QImage(box, box, QImage.Format.Format_ARGB32_Premultiplied)
    image.setDevicePixelRatio(ratio)
    image.fill(TRANSPARENT)
    painter = QPainter(image)
    paint_symbol_small(painter, kind, size)
    painter.end()
    pixmap = QPixmap.fromImage(image)
    pixmap.setDevicePixelRatio(ratio)
    icon = QIcon(pixmap)
    # Keep the exact pixmap that went in. `QIcon.pixmap()` re-renders through the
    # icon engine and reports the ratio of whatever screen it was asked about, so
    # a test checking `icon.pixmap(...)` would pass no matter what happened here.
    # The high-DPI test reads this instead.
    icon._source_pixmap = pixmap
    return icon


class SymbolTile(QToolButton):
    """One placeable symbol: a flat icon button, the drag source, and the arm target.

    Why a `QToolButton` and not a framed box:

    * **Auto-raise.** An auto-raise tool button draws no frame, no bevel and no
      sunken edge until the pointer is over it, so there is nothing left for a
      theme to draw a box with. The old `QFrame` had to be told `NoFrame`
      explicitly, and a single later style change could put the box back.
    * **The icon is a `QIcon`.** `symbol_icon` renders the real symbol through
      `paint_symbol_small` - the same `paint()` the canvas calls - into a pixmap
      allocated at `size * devicePixelRatio` and tagged with that ratio. So the
       icon is sharp on a high-DPI screen instead of a 24 px bitmap stretched to 36
      device pixels, and it cannot drift from the placed symbol.
    * **No text.** `setText("")` plus the icon means the button shows the symbol
      and nothing else. The name lives in the tooltip (R5).
    * **Armed state is `setChecked`.** Qt draws `:checked` from the same
      stylesheet rule for every tile, so arming is one call and cannot leave two
      tiles styled by different code paths.
    """

    def __init__(self, kind: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.kind = kind
        self.setObjectName("symbol-tile")
        # Auto-raise: a QToolButton with autoRaise on draws no frame and no bevel
        # until the pointer is actually over it, so there is no box in the idle
        # state for any platform style to draw. (QToolButton has no `setFlat` -
        # that is QPushButton. Auto-raise is the equivalent switch here.)
        self.setAutoRaise(True)
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        # Tooltip = name ONLY (R5: "Hovering shows ONLY the element's name").
        self.setToolTip(DISPLAY_NAMES[kind])
        self.setText("")
        self.setIcon(symbol_icon(kind, ICON_SIZE))
        self.setIconSize(QSize(ICON_SIZE, ICON_SIZE))
        # Fixed size: a palette whose buttons resize with the dock stops being the
        # slim strip R5 asks for.
        self.setFixedSize(BUTTON_SIZE, BUTTON_SIZE)
        # Checkable so `setChecked` is what "armed" means. Not auto-exclusive:
        # `PalettePanel` owns the armed state and clears the others itself.
        self.setCheckable(True)
        self.setAutoExclusive(False)
        self.setStyleSheet(BUTTON_STYLESHEET)
        # Where the press started, so a MOVE can be told apart from a click.
        self._press_pos: QPoint | None = None

    # --- armed state -----------------------------------------------------------

    def set_armed(self, armed: bool) -> None:
        """Highlight an armed tile so the user can see the tool is loaded.

        `setChecked` is the whole mechanism: the stylesheet paints `:checked` in
        the accent colour, so there is no second code path that could style an
        armed tile differently from the one the tests look at.
        """
        self.setChecked(armed)

    # --- drag ------------------------------------------------------------------

    def start_drag(self) -> QDrag:
        """Begin a drag carrying this tile's kind. The scene builds the symbol."""
        data = QMimeData()
        data.setData(MIME_TYPE, self.kind.encode("utf-8"))
        drag = QDrag(self)
        drag.setMimeData(data)
        # The pixmap is the symbol alone, so the cursor under the mouse shows what
        # is being placed rather than a rectangle of the whole button.
        drag.setPixmap(self.icon().pixmap(ICON_SIZE, ICON_SIZE))
        drag.setHotSpot(QPoint(ICON_SIZE // 2, ICON_SIZE // 2))
        return drag

    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt naming
        """Record where the press began; the move handler decides drag vs click."""
        if event.button() == Qt.MouseButton.LeftButton:
            self._press_pos = event.position().toPoint()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802 - Qt naming
        """Start a real drag once the pointer has moved far enough to mean one.

        This is the gesture R5 requires and the thing that was missing: without it
        `start_drag` was dead code, so dragging a tile onto the canvas did nothing
        at all and only click-to-arm worked. The threshold is Qt's own
        `startDragDistance()`, so a slightly shaky click still counts as a click.
        """
        if self._press_pos is None:
            super().mouseMoveEvent(event)
            return
        if not (event.buttons() & Qt.MouseButton.LeftButton):
            super().mouseMoveEvent(event)
            return
        moved = event.position().toPoint() - self._press_pos
        if moved.manhattanLength() < QApplication.startDragDistance():
            super().mouseMoveEvent(event)
            return
        # One drag per press. Clearing the anchor stops a second move event from
        # starting a second drag while the first is still running.
        self._press_pos = None
        self.start_drag().exec(Qt.DropAction.CopyAction)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802 - Qt naming
        self._press_pos = None
        super().mouseReleaseEvent(event)


class PalettePanel(QWidget):
    """The list of placeable symbols, plus the armed-tool state."""

    #: A tile was clicked. The window arms the tool.
    tile_clicked = Signal(str)
    #: Escape or right-click: put the tool away.
    tool_cancelled = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(f"background: {BG_IDLE.name()};")
        self.armed: str | None = None
        self.tiles: dict[str, SymbolTile] = {}

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # The tiles live in a scroll area. Thirteen tiles are taller than the dock,
        # and a dock that cannot scroll does not shrink its contents - it demands
        # every one of them, and takes the height out of the splitter. A list of
        # placeable symbols grows whenever an element class is added, so the scroll
        # area is what keeps the rest of the window working as the palette grows.
        scroller = QScrollArea()
        scroller.setWidgetResizable(True)
        scroller.setFrameShape(QFrame.Shape.NoFrame)
        scroller.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        body = QWidget()
        body.setStyleSheet(f"background: {BG_IDLE.name()};")
        inner = QGridLayout(body)
        # 2 px margins and 2 px spacing. Two 26-px buttons plus the spacing and the
        # margins need 58 px, which fits the 60-px dock with room for the scrollbar
        # track; the spacing also stops the armed highlight of one button from
        # touching its neighbour.
        inner.setContentsMargins(2, 2, 2, 2)
        inner.setSpacing(2)

        for index, kind in enumerate(PALETTE_ORDER):
            tile = SymbolTile(kind)
            tile.mousePressEvent = self._make_click_handler(kind, tile.mousePressEvent)
            self.tiles[kind] = tile
            inner.addWidget(tile, index // PALETTE_COLUMNS,
                            index % PALETTE_COLUMNS)

        inner.setRowStretch(inner.rowCount(), 1)
        scroller.setWidget(body)
        outer.addWidget(scroller, 1)
        # Minimum width: exactly what two columns of buttons need, so the panel
        # never demands more than the slim dock can give.
        self.setMinimumWidth(PALETTE_COLUMNS * BUTTON_SIZE + 6)

    def _make_click_handler(self, kind: str, original):
        """Arm on press, but let the tile's own press handler run first.

        `original` is `SymbolTile.mousePressEvent`, which records where the press
        began. Skipping it on the left button - as this handler used to - meant
        `_press_pos` stayed None, so `mouseMoveEvent` could never start a drag and
        `start_drag` was dead code. Calling it first is what makes click-to-arm and
        drag-from-the-same-button coexist: this handler arms, the tile drags.
        """
        def handler(event):
            original(event)
            if event.button() == Qt.MouseButton.LeftButton:
                self.armed = kind if self.armed != kind else None
                self.refresh_armed()
                self.tile_clicked.emit(self.armed or "")
        return handler

    def arm(self, kind: str | None) -> None:
        self.armed = kind
        self.refresh_armed()

    def cancel(self) -> None:
        if self.armed is not None:
            self.armed = None
            self.refresh_armed()
            self.tool_cancelled.emit()

    def refresh_armed(self) -> None:
        for kind, tile in self.tiles.items():
            tile.set_armed(kind == self.armed)