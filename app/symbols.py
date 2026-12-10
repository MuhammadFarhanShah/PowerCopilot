"""ROADMAP step 7 - the element symbols.

Each symbol is a `QGraphicsItem` that knows three things: how big it is
(`boundingRect`), where it can be clicked (`shape`), and where its terminals are
(`terminals`). Step 8 places them; step 9 wires the terminals together. Nothing here
is placeable yet, and nothing here knows about OpenDSS - the symbols are geometry,
and `core/designer/model.py` decides what they mean.

**The shapes are drawn from the ANSI/IEEE one-line standard, redrawn with
`QPainter`.** No artwork is copied from anywhere; each class carries a comment
saying which standard shape it is and where its dimensions come from. The old
`app/diagram_view.py` drew some of these as cached pixmaps at a fixed screen size,
which is deliberately *not* repeated here: see "Zoom" below.

Two rules the rest of the editor relies on, and which the tests check:

**Terminals are named and sit on the 10-unit grid.** `GRID_SPACING` is the same
constant the canvas grid and the auto-layout use, so a symbol dropped anywhere lands
with its terminals still on the lattice. A terminal at (0, -7) would be a terminal
that could never coincide with another, because nothing else would ever be at 7.

**Symbols scale with zoom.** `ItemIgnoresTransformations` is deliberately NOT set.
The old viewer rasterised symbols to a pixmap and ignored the view transform, which
keeps a bus bar the same size on screen at every zoom level; that looks fine for a
read-only diagram and is wrong for an editor, where zooming in is how you inspect a
crowded corner, and a symbol that refuses to grow cannot be inspected. Symbols here
are vectors and grow with the canvas.

Every symbol is drawn centred on the origin, so positioning a symbol is positioning
its centre and the geometry never has to know where it is.
"""
from __future__ import annotations

import math
from typing import ClassVar

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QFont, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import QGraphicsItem, QStyleOptionGraphicsItem, QWidget

# The ONE colour set (R14) and the ONE stroke width. Everything below draws with a
# token from here; a literal in this file would be a second colour set.
from app import colors

# The one place that decides how many windings a transformer has. Imported, not
# reimplemented: a symbol that counted them itself could disagree with the
# compiler about whether a `t3` terminal exists. `core.designer.model` is pure
# pydantic and imports no engine, so this module stays headless.
from core.designer.model import winding_count

#: Must match `app.editor_window.GRID_SPACING` and `core.designer.autolayout.GRID`.
#: Duplicated as a literal rather than imported so this module can be used headless
#: and tested without constructing a window; the test asserts all three agree.
GRID_SPACING = 10.0

#: The ink every symbol is drawn in, and the one pen that draws it. Both come from
#: `app/colors.py`: the ONE colour set (R14) and the ONE stroke width. `INK` is kept
#: as a module name because `app/overlays.py` and the tests already import it.
INK = QColor(colors.CIRCUIT)

#: Half the pen width, added to every bounding rect. Qt requires boundingRect() to
#: include the stroke, and forgetting this is the classic cause of a symbol that
#: paints a line just outside its own selection rectangle.
#:
#: Wider than `colors.STROKE_PX / 2` on purpose. The pen is COSMETIC, so its real
#: width is fixed in device pixels, and the bounding rect is in SCENE units - which
#: means at 10% zoom a 1.8 screen-pixel stroke covers 18 scene units, and a padding
#: of 0.9 would let Qt clip the stroke off at the item's own edge. 4.0 units is a
#: cheap upper bound: the padding is invisible, and the clip is not.
PEN_HALF = 4.0


def _pen() -> QPen:
    """The single stroke used by every symbol.

    Cosmetic, so `STROKE_PX` is what the user sees at every zoom rather than 0.18 px
    at 10%. See `colors.circuit_pen` for why that is the point (R4).
    """
    return colors.circuit_pen(colors.CIRCUIT)


def paint_ground_glyph(painter: QPainter) -> None:
    """Draw the standard earth-ground bars from the symbol's neutral pin."""
    painter.save()
    painter.setPen(_pen())
    painter.drawLine(QPointF(0, -20), QPointF(0, 0))
    for y, half_width in ((0, 12), (6, 8), (12, 4)):
        painter.drawLine(QPointF(-half_width, y), QPointF(half_width, y))
    painter.restore()


def _lod_scale(painter: QPainter) -> float:
    """The zoom the user is actually looking at, read off the painter.

    `painter.transform()` at this point in `paint()` is the view's world transform,
    so its `m11` is the zoom factor. Reading the zoom from the painter rather than
    from a view the item does not own is what lets the level of detail follow what
    is on screen with nothing cached and nothing stale.

    Below `colors.LOD_DOT_ZOOM` (0.25) the answer is 0.0, which every LOD test
    compares with `<=`; a symbol drawing itself is a symbol drawing detail nobody can
    read, and at city scale that is the difference between a smooth pan and a stall.
    """
    return painter.transform().m11()


def _draw_simplified(painter: QPainter, half_width: float,
                     half_height: float) -> None:
    """What a symbol looks like below 25% zoom: a small filled dot or bar.

    A dot, not the real outline. Below 25% a 60-unit symbol is 15 px, its outline is
    1.8 px of it, and the inside is noise. One small mark per symbol keeps the
    circuit's SHAPE legible - where the buses and the loads are - which is the only
    thing a wide view can honestly show.

    **The radius is floored in SCREEN pixels, which is what makes this work at all.**
    A plain scene-unit radius is wrong here: a 40-unit symbol at 10% zoom is 4 px
    across, so a dot sized to fit inside it is under half a pixel and vanishes - the
    city view would show a blank canvas where the circuit is. Dividing the minimum
    pixel size by the zoom converts it to scene units, so the mark is always at
    least `MIN_DOT_PX` on screen while still shrinking relative to the symbol above
    25%.
    """
    zoom = _lod_scale(painter) or 1.0
    natural = min(max(half_width, half_height), 16.0) / 2.0
    radius = max(natural, MIN_DOT_PX / zoom)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QBrush(colors.CIRCUIT))
    painter.drawEllipse(QPointF(0, 0), radius, radius)


def _on_grid(*values: float) -> bool:
    """True when every value is a whole multiple of the grid."""
    return all(abs(v) % GRID_SPACING < 1e-6 for v in values)


#: Point size of the letter a symbol draws inside its own shape - `G` on a
#: generator, `PV` on an array, `51`/`51N` on a relay. Explicit because
#: `drawText` with no font set inherits whatever the painter happens to be
#: carrying, which is a 9-point application default and is far too small to read
#: inside a 64-unit circle on a one-line diagram.
SYMBOL_TEXT_POINTS = 13.0

#: The smallest a symbol's city-scale dot may be ON SCREEN, in pixels. Below 25%
#: zoom this is the ONLY thing drawn for a symbol, so it has to survive being the
#: whole representation: a dot sized purely in scene units shrinks out of existence
#: as the user zooms out and the city view ends up blank. See `_draw_simplified`.
MIN_DOT_PX = 3.0


def _text_pen() -> QPen:
    """The stroke for a symbol's own letter: the same ink, but heavier.

    A thin pen at a small size renders as a smudge; the letter is the whole point
    of a generator circle, so it is drawn like a label rather than like a line.
    """
    pen = _pen()
    pen.setWidthF(colors.STROKE_PX * 1.6)
    return pen


def label_font(scale: float) -> QFont:
    """The bus-name font for a view zoomed by `scale` (U6 item 5).

    **This is the fix for R2.** A bus name used to be drawn in the painter's
    inherited 9-point font and then scaled by the view, so at a 17.98% Fit its
    measured label box was 32.6 x 5.7 px - a smear. The size a viewer sees is
    `points * 96/72 * scale`, so dividing the points by the scale holds the SCREEN
    height still: the same name is the same height at 8% and at 400%.

    Clamped to `colors.LABEL_MIN_PX`..`LABEL_MAX_PX`. The clamp is not decoration -
    without a ceiling, zooming in to 800% turns every name into a billboard that
    hides the circuit it labels, and without a floor the point size goes sub-pixel
    and Qt snaps it away to nothing at about 3%.

    `scale` is passed rather than read from a view because a symbol has no view; the
    caller reads it off the painter with `_lod_scale`, which is the same number.
    """
    if scale <= 0:
        scale = 1.0
    # points such that points * 96/72 * scale lands between MIN_PX and MAX_PX.
    ideal_px = (colors.LABEL_MIN_PX + colors.LABEL_MAX_PX) / 2.0
    points = ideal_px * 72.0 / 96.0 / scale
    floor_points = colors.LABEL_MIN_PX * 72.0 / 96.0 / scale
    ceil_points = colors.LABEL_MAX_PX * 72.0 / 96.0 / scale
    return QFont("DejaVu Sans", int(round(max(floor_points,
                                              min(ceil_points, points)))),
                 QFont.Weight.DemiBold)


def label_visible(scale: float) -> bool:
    """Whether a bus name is drawn at this zoom (U6 item 5).

    Below 25% a name is 39 repetitions of unreadable grey on a fitted 13-bus. R2
    called the squeezed column of specks unreadable; the honest fix at that zoom is
    no names at all, and the full name the moment the user zooms in far enough to
    read it.
    """
    return scale >= colors.LABEL_MIN_ZOOM


class AIHighlightCircleItem(QGraphicsItem):
    """A red circle drawn around a newly AI-placed symbol."""

    def __init__(self, parent: QGraphicsItem) -> None:
        super().__init__(parent)
        self.setZValue(10.0)
        self.setAcceptedMouseButtons(Qt.MouseButton.NoButton)

    def boundingRect(self) -> QRectF:
        parent = self.parentItem()
        if parent is None:
            return QRectF()
        r = parent.boundingRect()
        radius = max(r.width(), r.height()) / 2.0 + 8.0
        return QRectF(-radius - 4.0, -radius - 4.0, 2 * radius + 8.0, 2 * radius + 8.0)

    def paint(self, painter: QPainter, option: QStyleOptionGraphicsItem,
              widget: QWidget | None = None) -> None:
        parent = self.parentItem()
        if parent is None:
            return
        r = parent.boundingRect()
        radius = max(r.width(), r.height()) / 2.0 + 8.0
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        pen = QPen(QColor(colors.AI_HIGHLIGHT_RING), 2.5)
        pen.setCosmetic(True)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawEllipse(QPointF(0, 0), radius, radius)
        painter.restore()


class SymbolItem(QGraphicsItem):
    """Base class: a named, grid-aligned, zoomable one-line symbol.

    Subclasses set `kind`, implement `paint`, and return a fixed `boundingRect` and
    a `terminals` mapping. This class handles the parts every symbol shares: the
    stroke colour, the selection flag, and the guarantee that terminals land on the
    grid - checked here rather than only in tests, so a new symbol cannot be added
    with a misaligned terminal and pass review.
    """

    #: Matches `core.designer.model.NodeType` for the kinds this step draws.
    kind: ClassVar[str] = ""

    #: Which `core.designer.model.NODE_TERMINALS` handle each *drawn* terminal is.
    #:
    #: The symbols name their terminals for the person reading the diagram - `hv` and
    #: `lv` on a transformer, `in` and `out` on a regulator - because "top" stops
    #: meaning anything the moment a circuit is drawn upside down. The model, which
    #: came from the OpenDSS Designer and is not ours to rename, uses `t1`, `t2`,
    #: `t3`. This table is the whole of the translation between the two, and step 9
    #: needs it to build a `Circuit` the connectivity layer will accept.
    #:
    #: Anything not listed falls back to `DEFAULT_HANDLE`, which is right for the many
    #: single-terminal devices. A busbar is the special case and lists nothing: all of
    #: a busbar's drawn terminals are the same electrical node, which is exactly what
    #: `connectivity.BUSBAR_CANON_HANDLE` exists to express.
    MODEL_HANDLES: ClassVar[dict[str, str]] = {}
    DEFAULT_HANDLE: ClassVar[str] = "t1"

    @classmethod
    def model_handle(cls, drawn_name: str) -> str:
        """The model handle a drawn terminal maps to."""
        return cls.MODEL_HANDLES.get(drawn_name, cls.DEFAULT_HANDLE)

    #: Drawn terminals that have no connectable electrical meaning. Groundable
    #: neutral terminals are deliberately not listed: they connect to GroundSymbol.
    UNWIREABLE: ClassVar[frozenset[str]] = frozenset()

    #: The bus name derived from what this symbol is wired to, drawn beside it.
    #: Empty until something is wired to it, and shown only on a busbar - that is
    #: where a reader of a one-line diagram looks for a node name.
    bus_name: str | None = None

    def set_bus_name(self, name: str | None) -> None:
        if name == self.bus_name:
            return
        self.bus_name = name
        self.update()

    def label_rect(self) -> QRectF:
        """Where the bus name is drawn, in symbol-local coordinates.

        Above the symbol and outside its bounding rect. The rect is not enlarged to
        fit it, deliberately: Qt uses boundingRect for culling and for repainting, and
        a label drawn outside it would be clipped or would force the whole scene to
        repaint whenever a name changed. Step 10 gives symbols a proper label item
        when there is a whole properties panel to hang it off.
        """
        width = 80.0
        height = 14.0
        # The BODY rect, not boundingRect(): a named busbar's bounding rect already
        # contains the label, so asking it here would recurse.
        rect = self._body_rect()
        return QRectF(rect.left(), rect.top() - height - 4, width, height)

    def _body_rect(self) -> QRectF:
        """The symbol's box, ignoring its label.

        `label_rect` and `boundingRect` both need this, and `label_rect` must NOT ask
        `boundingRect` for it: a named busbar's bounding rect already includes the
        label, so asking it where the label goes recurses until Python gives up.
        Overridden by the busbar, the only kind that shows a label.
        """
        return QRectF()

    def _with_label(self, rect: QRectF) -> QRectF:
        """Grow a bounding rect to also cover the bus-name label above it.

        Qt repaints, culls and invalidates an item using `boundingRect()`. The label
        used to be drawn OUTSIDE that rect, which meant dragging a busbar left a copy
        of its name at every intermediate mouse position - the "the symbol is being
        copied as I drag it" effect. An earlier version of this file did that on
        purpose, to avoid forcing a repaint when a name changed; the right answer is
        to carry the label in the bounding rect and let Qt invalidate properly.
        """
        if not self.bus_name or self.kind != "busbar":
            return rect
        return rect.united(self.label_rect())

    def _draw_glyph(self, painter: QPainter, text: str, centre: QPointF,
                    half_width: float) -> None:
        """Draw the letter a symbol wears, centred and legible.

        Shared so that `G`, `PV` and `51` are the same size and weight wherever
        they appear. Each symbol used `drawText` with no font, which silently
        inherited the painter's current font - the application default - and came out
        too small to read inside the shape it labels.

        Nothing is drawn below `colors.LOD_DETAIL_ZOOM` (0.50). Between 25% and 50%
        the shape is worth drawing but the letter inside it is a few pixels tall and
        smears into a grey blob that reads as dirt on the drawing rather than as a
        letter. That is LOD item 2, and it is why the check is here rather than at
        each call site: one place decides, so a new symbol cannot forget.
        """
        if _lod_scale(painter) <= colors.LOD_DETAIL_ZOOM:
            return
        painter.save()
        painter.setFont(QFont("DejaVu Sans", int(SYMBOL_TEXT_POINTS),
                              QFont.Weight.Bold))
        painter.setPen(_text_pen())
        painter.drawText(QRectF(centre.x() - half_width, centre.y() - 16.0,
                                2 * half_width, 32.0),
                         Qt.AlignCenter, text)
        painter.restore()

    def paint_bus_name(self, painter: QPainter) -> None:
        """The bus name, at a constant height in SCREEN pixels (U6 item 5).

        Three things make this legible where it was not (R2):

        * the font is scaled by 1/zoom, so the name is the same height on screen at
          every zoom - `label_font`;
        * it sits on a `colors.LABEL_PILL` background with a hairline of
          `colors.BORDER` around it, so a name crossing a wire is still readable and
          does not have to be guessed at;
        * nothing is drawn below `colors.LABEL_MIN_ZOOM` (0.25) - `label_visible`.

        The pill is drawn in SCENE units deliberately: it must scale with the symbol,
        because it is part of the drawing, not chrome. The TEXT inside it is the part
        that must not scale.
        """
        if not self.bus_name or self.kind != "busbar":
            return
        scale = _lod_scale(painter)
        if not label_visible(scale):
            return
        rect = self.label_rect()
        painter.save()
        # A pill, not a bare word: on a dense one-line diagram a name almost always
        # crosses something, and ink-on-ink is unreadable.
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(colors.LABEL_PILL))
        painter.drawRoundedRect(rect, 2.0, 2.0)
        painter.setFont(label_font(scale))
        painter.setPen(QPen(colors.TEXT))
        painter.drawText(rect, Qt.AlignLeft | Qt.AlignVCenter, self.bus_name)
        painter.restore()

    def _paint_lod_dot(self, painter: QPainter) -> bool:
        """Draw the wide-view stand-in and say whether it drew one (U6 item 6).

        Returns True below `colors.LOD_DOT_ZOOM` (0.25), so each `paint()` opens
        with `if self._paint_lod_dot(painter): return` - one line, and a new symbol
        gets level of detail by following the pattern rather than by remembering a
        threshold.

        The dot's size comes from this symbol's OWN `boundingRect()` rather than from
        a `WIDTH`/`HEIGHT` passed in, because not every symbol has those two
        attributes with those two names - a source is a `RADIUS`, a switch is a
        `REACH` - and asking each of them for its numbers is 12 chances to get one
        wrong. `boundingRect()` is the one thing every symbol already agrees on, and
        it includes the stroke, which is what should not vanish at city scale.
        """
        scene = self.scene()
        if scene is not None and getattr(scene, "schematic_symbols_visible", False):
            return False
        if _lod_scale(painter) > colors.LOD_DOT_ZOOM:
            return False
        rect = self.boundingRect()
        _draw_simplified(painter, rect.width() / 2.0, rect.height() / 2.0)
        return True

    def __init__(self, node_id: str = "", params: dict | None = None) -> None:
        super().__init__()
        self.node_id = node_id
        self.params = dict(params or {})
        self.setFlag(QGraphicsItem.ItemIsSelectable, True)
        self.setFlag(QGraphicsItem.ItemSendsGeometryChanges, True)
        self._ai_highlight: AIHighlightCircleItem | None = None
        if self.params.get("ai_placed"):
            self.mark_ai_placed()
        # ItemIgnoresTransformations is deliberately NOT set - see the module docstring.

    def mark_ai_placed(self) -> AIHighlightCircleItem:
        """Mark this symbol as AI-placed and attach the red circle highlight."""
        self.params["ai_placed"] = True
        if self._ai_highlight is None:
            self._ai_highlight = AIHighlightCircleItem(self)
        return self._ai_highlight

    def itemChange(self, change, value):  # noqa: N802 - Qt naming
        """Keep the scene rect tracking a symbol that has moved (PHASE 1c).

        `CircuitScene.mouseReleaseEvent` refreshes the scene rect after a mouse
        drag, but undoing or redoing a move, a scripted move and an edit from the
        properties panel all change a position without any mouse involved. The
        refresh belongs on the change itself rather than on the gesture, or the
        scroll bars and the pan clamp keep measuring a box the drawing has left.

        The scene is looked up by name rather than imported: `app.symbols` is
        imported *by* `app.scene`, so an import the other way would be circular.
        """
        result = super().itemChange(change, value)
        if change == QGraphicsItem.GraphicsItemChange.ItemPositionHasChanged:
            scene = self.scene()
            reroute = getattr(scene, "symbol_position_changed", None)
            if callable(reroute):
                reroute(self)
            refresh = getattr(scene, "refresh_scene_rect", None)
            if callable(refresh):
                refresh()
        return result

    # --- geometry subclasses must provide ----------------------------------

    def paint(self, painter: QPainter, option: QStyleOptionGraphicsItem,
              widget: QWidget | None = None) -> None:
        if self._paint_lod_dot(painter):
            return
        raise NotImplementedError

    def boundingRect(self) -> QRectF:  # noqa: N802 - Qt naming
        raise NotImplementedError

    def shape(self) -> QPainterPath:  # noqa: N802 - Qt naming
        raise NotImplementedError

    def terminals(self) -> dict[str, QPointF]:
        raise NotImplementedError

    # --- shared ------------------------------------------------------------

    def terminal(self, name: str) -> QPointF:
        """The scene-local position of one named terminal."""
        found = self.terminals()
        if name not in found:
            raise KeyError(f"{self.kind} has no terminal {name!r}; it has {sorted(found)}")
        return found[name]

    def terminal_names(self) -> tuple[str, ...]:
        return tuple(sorted(self.terminals()))

    def check_terminals_on_grid(self) -> None:
        """Raise if any terminal is off the 10-unit lattice.

        Called by every test and available to callers, because a terminal off the
        grid is the one mistake in this file that is invisible on screen and makes
        wiring in step 9 quietly fail to connect.
        """
        for name, point in self.terminals().items():
            if not _on_grid(point.x(), point.y()):
                raise AssertionError(
                    f"{self.kind}.{name} is at ({point.x()}, {point.y()}), "
                    f"which is not a multiple of {GRID_SPACING}")

    def free_terminals(self) -> set:
        """This symbol's terminals that no wire is using AND that may be wired.

        Drives the blue connection dots: a symbol whose terminals are all taken has
        nowhere left to connect, so offering its terminals again would be offering
        the user a connection that cannot be made. The list is found by asking the
        scene for the wires, because an item holds no reference to the wires attached
        to it and inventing one would be a second place to keep wiring state.

        **`UNWIREABLE` is subtracted here, not only where a terminal is grabbed.**
        `items_edge.terminal_at`, `scene.terminal_under` and `CircuitScene.start_wire`
        all refuse such a terminal, so a dot on one advertised a connection that
        clicking it could not make. Groundable neutral terminals are not listed in
        `UNWIREABLE`, so they can be connected to a ground symbol. Filtering at the
        single source fixes every consumer at once:
        `connect_hints`, `_nearest_symbol_with_free`, `_wire_has_free_end` and the
        hover readout all read this one list. The source neutral is both drawn and
        available for a real ground connection.
        """
        usable = set(self.terminal_names()) - set(self.UNWIREABLE)
        used = set()
        scene = self.scene()
        if scene is None:
            return usable
        for wire in scene.items():
            if getattr(wire, "edge_type", None) is None:
                continue
            if wire.source is self:
                used.add(wire.source_terminal)
            if wire.target is self:
                used.add(wire.target_terminal)
        return {name for name in usable if name not in used}

    @staticmethod
    def _boxed(width: float, height: float) -> QRectF:
        """A centred rect grown to cover the stroke."""
        return QRectF(-width / 2 - PEN_HALF, -height / 2 - PEN_HALF,
                      width + 2 * PEN_HALF, height + 2 * PEN_HALF)



class SourceSymbol(SymbolItem):
    """ANSI/IEEE: a circle with a sine wave inside it - the standard AC source.

    Radius 20, so the body spans -20..+20 and the terminals sit on the connection
    points of the circle at (0, -20) and (0, 20), not at its centre. That is what
    makes two sources wired together look joined rather than overlapping.

    Terminals are named for their electrical role - neutral and phase - not for the
    direction they happen to point. Step 9 needs the distinction, and a name like
    "top" stops meaning anything the moment a circuit is drawn the other way up.
    """

    kind = "vsource"

    MODEL_HANDLES = {"phase": "t1", "neutral": "neutral"}

    RADIUS = 20.0

    def boundingRect(self) -> QRectF:  # noqa: N802 - Qt naming
        return self._boxed(self.RADIUS * 2, self.RADIUS * 2)

    def shape(self) -> QPainterPath:  # noqa: N802 - Qt naming
        path = QPainterPath()
        path.addEllipse(QPointF(0, 0), self.RADIUS, self.RADIUS)
        return path

    def terminals(self) -> dict[str, QPointF]:
        return {"neutral": QPointF(0, -self.RADIUS), "phase": QPointF(0, self.RADIUS)}

    def paint(self, painter: QPainter, option: QStyleOptionGraphicsItem,
              widget: QWidget | None = None) -> None:
        if self._paint_lod_dot(painter):
            return
        painter.setPen(_pen())
        painter.setBrush(QBrush(Qt.NoBrush))
        painter.drawEllipse(QPointF(0, 0), self.RADIUS, self.RADIUS)
        # One and a half cycles of a sine, amplitude 8, spanning the circle's width.
        # Stepped rather than a real sine: a QPainterPath sine at this size is more
        # code and looks identical at every zoom the editor allows.
        painter.drawPolyline(QPolygonF([
            QPointF(-14 + i, 8 * math.sin(i / 28.0 * 3 * math.pi))
            for i in range(29)]))


class BusSymbol(SymbolItem):
    """A horizontal bar - the standard one-line bus.

    80 x 10, with terminals at both ends and one in the middle. The middle terminal
    is the reason a bus is not just a line: a feeder taps a bus partway along it, and
    a bar with only end terminals forces every tap to double back to an end.
    """

    kind = "busbar"

    #: Nothing listed on purpose: every drawn terminal of a busbar is the same
    #: electrical bus, which is what BUSBAR_CANON_HANDLE expresses downstream.

    WIDTH = 80.0
    HEIGHT = 10.0

    def __init__(self, node_id: str = "", params: dict | None = None) -> None:
        super().__init__(node_id, params)
        self.bar_width = self.WIDTH

    def set_layout_width(self, width: float) -> None:
        width = max(self.WIDTH, float(width))
        if width == self.bar_width:
            return
        self.prepareGeometryChange()
        self.bar_width = width
        self.update()

    def _body_rect(self) -> QRectF:
        # The bar itself, without the name label above it. `label_rect` and
        # `boundingRect` both start from this; neither may ask the other.
        return self._boxed(self.bar_width, self.HEIGHT)

    def boundingRect(self) -> QRectF:  # noqa: N802 - Qt naming
        # Carries the name label too, so dragging cannot leave copies of it behind.
        return self._with_label(self._boxed(self.bar_width, self.HEIGHT))

    def shape(self) -> QPainterPath:  # noqa: N802 - Qt naming
        path = QPainterPath()
        path.addRoundedRect(QRectF(-self.bar_width / 2, -self.HEIGHT / 2,
                                   self.bar_width, self.HEIGHT), 2, 2)
        return path

    def terminals(self) -> dict[str, QPointF]:
        return {
            "left": QPointF(-self.bar_width / 2, 0),
            "tap": QPointF(0, 0),
            "right": QPointF(self.bar_width / 2, 0),
        }

    def paint(self, painter: QPainter, option: QStyleOptionGraphicsItem,
              widget: QWidget | None = None) -> None:
        if self._paint_lod_dot(painter):
            return
        painter.setPen(_pen())
        # White fill, ink outline. The bar used to be filled solid with the ink,
        # which is a black block on a white canvas - the "the elements are black"
        # effect. An outlined bar is also the ANSI convention.
        painter.setBrush(QBrush(colors.SYMBOL_FILL))
        painter.drawRoundedRect(QRectF(-self.bar_width / 2, -self.HEIGHT / 2,
                                       self.bar_width, self.HEIGHT), 2, 2)
        # The derived bus name, drawn above the bar. Only a busbar shows one, because
        # that is where a reader of a one-line diagram looks for a node name.
        self.paint_bus_name(painter)


class LoadSymbol(SymbolItem):
    """ANSI: a downward-pointing triangle, the standard load.

    30 wide by 20 tall, apex at the bottom, terminal at the top edge (0, -10). The
    apex points down because a load draws power away from the bus, and the standard
    puts the connection on the flat edge. Getting that backwards is the mistake a
    first-time reader makes, so it is written down rather than left to be
    rediscovered.

    The body is 20 tall rather than the 30 it started at, purely so the top edge sits
    at exactly -10. A 30-tall body put the terminal at -15, off the grid, and
    `check_terminals_on_grid` caught it. The 20-unit stem above the triangle is part
    of the drawing and of the bounding rect, so the symbol is 40 tall in all while
    the terminal stays on the lattice.
    """

    kind = "load"

    MODEL_HANDLES = {"top": "t1", "neutral": "neutral"}

    WIDTH = 30.0
    HEIGHT = 20.0
    STEM = 20.0

    def boundingRect(self) -> QRectF:  # noqa: N802 - Qt naming
        return self._boxed(self.WIDTH, 80.0)

    def shape(self) -> QPainterPath:  # noqa: N802 - Qt naming
        path = QPainterPath()
        path.addPolygon(QPolygonF([QPointF(-self.WIDTH / 2, -self.HEIGHT / 2),
                                   QPointF(self.WIDTH / 2, -self.HEIGHT / 2),
                                   QPointF(0, self.HEIGHT / 2)]))
        path.closeSubpath()
        return path

    def terminals(self) -> dict[str, QPointF]:
        return {"top": QPointF(0, -self.HEIGHT / 2),
                "neutral": QPointF(0, 40.0)}

    def paint(self, painter: QPainter, option: QStyleOptionGraphicsItem,
              widget: QWidget | None = None) -> None:
        if self._paint_lod_dot(painter):
            return
        painter.setPen(_pen())
        painter.drawLine(QPointF(0, -self.HEIGHT / 2),
                         QPointF(0, -self.HEIGHT / 2 - self.STEM))
        painter.setBrush(QBrush(colors.SYMBOL_FILL))
        painter.drawPolygon(QPolygonF([QPointF(-self.WIDTH / 2, -self.HEIGHT / 2),
                                       QPointF(self.WIDTH / 2, -self.HEIGHT / 2),
                                       QPointF(0, self.HEIGHT / 2)]))
        painter.drawLine(QPointF(0, self.HEIGHT / 2), QPointF(0, 40.0))

class TransformerSymbol(SymbolItem):
    """ANSI: overlapping circles, one per winding - two windings is the standard
    two-winding transformer, a third circle is a tertiary.

    Circles of radius 20 centred 10 apart, so they overlap by three quarters of a
    diameter - a Venn-diagram look, which is what the owner asked for. The first version
    used centres 20 apart, a half-overlap, which reads as two circles leaning against
    each other rather than as one transformer wound together.

    The overlap is the whole point either way: two separate circles read as two
    unrelated devices, and the overlap says "these are one transformer". The centre
    distance is fixed at 10 so the terminals land at +/-30, on the 10-unit grid - 20 is
    about as far as the overlap can go while keeping them there, and going further
    would put `hv` and `lv` off the lattice, which step 9 would then fail to wire.

    Terminals are `hv` and `lv` on the circles' outer edges, not their centres, so a
    wire meets the symbol instead of entering it. A transformer also has a neutral on
    the low side in a real circuit; that is a step 10 property, not a drawn terminal
    here, because the model does not yet decide which windings have one.

    **The third circle, and the `tertiary` terminal, appear only when the element
    really has three windings.** `model.node_terminals` grows a `t3` handle for a
    three-winding transformer, so before this the canvas offered no way to wire it:
    the terminal existed in the model and in the validator's error message
    (`unconnected-terminal ... t3`) and nowhere a user could reach. The count comes
    from `model.winding_count`, the one place that decides it, so the drawing cannot
    disagree with the compiler about how many windings there are. A two-winding unit
    is untouched - same two circles, same two terminals, same geometry - so no
    existing drawing moves.
    """

    kind = "transformer"

    MODEL_HANDLES = {
        "hv": "t1", "lv": "t2", "tertiary": "t3",
        "neutral1": "neutral1", "neutral2": "neutral2",
        "neutral3": "neutral3",
    }

    RADIUS = 20.0
    OFFSET = 10.0
    #: Centre of the third circle, and the reach to its terminal, above the pair.
    #: -40/-60 keep `tertiary` on the 10-unit lattice, and 60 is far enough above the
    #: pair (whose tops are at -20) that the tertiary circle overlaps them instead of
    #: sitting detached, which would read as a separate device.
    TERTIARY_OFFSET = -40.0
    TERTIARY_REACH = 60.0

    def _windings(self) -> int:
        """How many windings this element has: 2, or 3 with a tertiary."""
        return winding_count(self.params)

    def boundingRect(self) -> QRectF:  # noqa: N802 - Qt naming
        span = 2 * (self.OFFSET + self.RADIUS)
        rect = self._boxed(span, span)
        if self._windings() >= 3:
            # Keep the origin centred while covering the tertiary neutral lead.
            # Its matching lower extent is empty space, but avoids shifting the
            # transformer's placement origin as the winding count changes.
            extent = 84.0
            rect = rect.united(QRectF(-self.RADIUS - 4, -extent,
                                      2 * self.RADIUS + 8, 2 * extent))
        return rect

    def shape(self) -> QPainterPath:  # noqa: N802 - Qt naming
        path = QPainterPath()
        path.addEllipse(QPointF(-self.OFFSET, 0), self.RADIUS, self.RADIUS)
        path.addEllipse(QPointF(self.OFFSET, 0), self.RADIUS, self.RADIUS)
        if self._windings() >= 3:
            path.addEllipse(QPointF(0, self.TERTIARY_OFFSET),
                            self.RADIUS, self.RADIUS)
            path.addRect(QRectF(-2.0, self.TERTIARY_OFFSET - self.TERTIARY_REACH,
                                4.0, self.TERTIARY_REACH - self.TERTIARY_OFFSET))
        return path

    def terminals(self) -> dict[str, QPointF]:
        reach = self.OFFSET + self.RADIUS
        found = {
            "hv": QPointF(-reach, 0), "lv": QPointF(reach, 0),
            "neutral1": QPointF(-self.OFFSET, 30.0),
            "neutral2": QPointF(self.OFFSET, 30.0),
        }
        if self._windings() >= 3:
            found["tertiary"] = QPointF(0, -self.TERTIARY_REACH)
            found["neutral3"] = QPointF(0, -80.0)
        return found

    def paint(self, painter: QPainter, option: QStyleOptionGraphicsItem,
              widget: QWidget | None = None) -> None:
        if self._paint_lod_dot(painter):
            return
        painter.setPen(_pen())
        painter.setBrush(QBrush(colors.SYMBOL_FILL))
        painter.drawEllipse(QPointF(-self.OFFSET, 0), self.RADIUS, self.RADIUS)
        painter.drawEllipse(QPointF(self.OFFSET, 0), self.RADIUS, self.RADIUS)
        if self._windings() >= 3:
            # The lead from the `tertiary` terminal down to its own circle, drawn
            # before the circle so the circle's outline closes over it, exactly as
            # the other symbols draw their leads.
            painter.drawLine(QPointF(0, -self.TERTIARY_REACH),
                             QPointF(0, self.TERTIARY_OFFSET - self.RADIUS))
            painter.drawEllipse(QPointF(0, self.TERTIARY_OFFSET),
                                self.RADIUS, self.RADIUS)
            painter.drawLine(QPointF(0, self.TERTIARY_OFFSET - self.RADIUS),
                             QPointF(0, -80.0))
        painter.drawLine(QPointF(-self.OFFSET, self.RADIUS),
                         QPointF(-self.OFFSET, 30.0))
        painter.drawLine(QPointF(self.OFFSET, self.RADIUS),
                         QPointF(self.OFFSET, 30.0))


class CapacitorSymbol(SymbolItem):
    """ANSI: two parallel plates, the standard capacitor.

    Geometry, from the outside in: a 13-unit lead, a 4-unit plate, a 10-unit gap
    between the plate centres, a 4-unit plate, a 13-unit lead. That puts the
    terminals exactly at (0, -20) and (0, 20), both on the 10-unit grid.

    The 10-unit gap between the plate centres is what makes it read as a capacitor
    rather than a plus sign. The first version used a 4-unit gap, which is the same
    as the plate thickness: the two plates merged into one bar and the symbol came out
    looking like a cross. Caught by rendering the sheet and looking at it, which is
    the reason the roadmap asks for a rendered PNG rather than only assertions - every
    number in this file was correct while the capacitor was unreadable.

    The first attempt used a 10-unit gap with a 4-unit plate and a 10-unit lead,
    which gave terminals at 19 units; a second attempt with a 4-unit gap and a
    12-unit lead gave 16. Both were off the grid and both were caught by
    `check_terminals_on_grid` rather than by looking at the drawing. That is the
    reason the check lives on the class and not only in the tests: a terminal one
    unit off the grid is invisible on screen, and would have surfaced in step 9 as
    a wire that silently refused to connect.

    The plates are drawn straddling the origin so the symbol is symmetric about its
    centre, which keeps a placed capacitor centred where the user dropped it.
    """

    kind = "capacitor"

    MODEL_HANDLES = {"top": "t1", "bottom": "neutral"}

    PLATE_WIDTH = 30.0
    PLATE_THICKNESS = 4.0
    PLATE_GAP = 10.0     # centre to centre
    LEAD = 13.0

    @property
    def _reach(self) -> float:
        """Distance from the origin to either terminal."""
        return self.LEAD + self.PLATE_GAP / 2 + self.PLATE_THICKNESS / 2

    def boundingRect(self) -> QRectF:  # noqa: N802 - Qt naming
        return self._boxed(self.PLATE_WIDTH, 2 * self._reach)

    def shape(self) -> QPainterPath:  # noqa: N802 - Qt naming
        path = QPainterPath()
        for y in (-self.PLATE_GAP / 2, self.PLATE_GAP / 2):
            path.addRoundedRect(
                QRectF(-self.PLATE_WIDTH / 2, y - self.PLATE_THICKNESS / 2,
                       self.PLATE_WIDTH, self.PLATE_THICKNESS), 1, 1)
        return path

    def terminals(self) -> dict[str, QPointF]:
        return {"top": QPointF(0, -self._reach), "bottom": QPointF(0, self._reach)}

    def paint(self, painter: QPainter, option: QStyleOptionGraphicsItem,
              widget: QWidget | None = None) -> None:
        if self._paint_lod_dot(painter):
            return
        painter.setPen(_pen())
        # White plates, ink outlines - not solid ink blocks. See BusSymbol.paint.
        painter.setBrush(QBrush(colors.SYMBOL_FILL))
        # Leads, from each terminal to the nearest plate.
        painter.drawLine(QPointF(0, -self._reach), QPointF(0, -self.PLATE_GAP / 2))
        painter.drawLine(QPointF(0, self.PLATE_GAP / 2), QPointF(0, self._reach))
        for y in (-self.PLATE_GAP / 2, self.PLATE_GAP / 2):
            painter.drawRoundedRect(
                QRectF(-self.PLATE_WIDTH / 2, y - self.PLATE_THICKNESS / 2,
                       self.PLATE_WIDTH, self.PLATE_THICKNESS), 1, 1)

class ReactorSymbol(SymbolItem):
    """ANSI: a coil of alternating loops between two leads - the standard
    inductor / shunt reactor.

    A reactor is the dual of a capacitor: where the capacitor's two plates face
    each other across a gap, a reactor's loops interlock. The first version drew
    it as a plain squiggly line, which at editor zoom read as a wire with a kink
    rather than as a device, so it is drawn as three distinct loops whose centres
    are on the 10-unit grid.

    Geometry, from the outside in: terminals at (0, -20) and (0, 20) - the same pair
    the capacitor uses, so a reactor dropped where a capacitor was keeps its wires
    connected. A 5-unit lead runs in from each terminal to the coil, which spans
    y = -15..+15 as three 10-unit loops centred at y = -10, 0 and +10, each bulging
    8 units to the side it faces. Every coordinate is a multiple of the 10-unit grid,
    which the base class checks rather than trusts.

    Odd loops bulge right and even loops bulge left, so the three read as
    interlocking rather than as circles stacked on one another.
    """

    kind = "reactor"

    MODEL_HANDLES = {"top": "t1", "bottom": "neutral"}

    LEAD = 5.0              # from a terminal to the first / last loop
    LOOP_SPACING = 10.0     # centre-to-centre of adjacent loops, along the axis
    LOOP_HALF = 5.0         # half-height of one loop, so LOOP_SPACING == 2*LOOP_HALF
    LOOP_WIDTH = 16.0       # full width of a loop, side to side
    NUM_LOOPS = 3

    @property
    def _coil_half(self) -> float:
        """Half the coil's vertical extent (centres span this, plus one half-loop)."""
        return self.LOOP_SPACING * self.NUM_LOOPS / 2

    @property
    def _reach(self) -> float:
        """Distance from the origin to either terminal."""
        return self._coil_half + self.LEAD

    def boundingRect(self) -> QRectF:  # noqa: N802 - Qt naming
        return self._boxed(self.LOOP_WIDTH, 2 * self._reach)

    def shape(self) -> QPainterPath:  # noqa: N802 - Qt naming
        path = QPainterPath()
        path.moveTo(0, -self._reach)
        path.lineTo(0, -self._coil_half)
        y = -self._coil_half + self.LOOP_HALF
        for i in range(self.NUM_LOOPS):
            # Odd loops bulge right, even loops bulge left, so the coil reads as
            # interlocking rather than as three circles on top of each other.
            sweep = 180.0 if i % 2 == 0 else -180.0
            rect = QRectF(-self.LOOP_WIDTH / 2, y - self.LOOP_HALF / 2,
                          self.LOOP_WIDTH, self.LOOP_HALF)
            path.arcTo(rect, 270.0, sweep)
            y += self.LOOP_SPACING
        path.lineTo(0, self._reach)
        return path

    def terminals(self) -> dict[str, QPointF]:
        return {"top": QPointF(0, -self._reach), "bottom": QPointF(0, self._reach)}

    def paint(self, painter: QPainter, option: QStyleOptionGraphicsItem,
              widget: QWidget | None = None) -> None:
        if self._paint_lod_dot(painter):
            return
        painter.setPen(_pen())
        painter.setBrush(QBrush(colors.SYMBOL_FILL))
        path = QPainterPath()
        path.moveTo(0, -self._reach)
        path.lineTo(0, -self._coil_half)
        y = -self._coil_half + self.LOOP_HALF
        for i in range(self.NUM_LOOPS):
            sweep = 180.0 if i % 2 == 0 else -180.0
            rect = QRectF(-self.LOOP_WIDTH / 2, y - self.LOOP_HALF / 2,
                          self.LOOP_WIDTH, self.LOOP_HALF)
            path.arcTo(rect, 270.0, sweep)
            y += self.LOOP_SPACING
        path.lineTo(0, self._reach)
        painter.drawPath(path)


class RegControlSymbol(SymbolItem):
    """ANSI: a circle with a stepped arrow through it - the standard voltage regulator.

    A circle of radius 20 with an arrow from lower-left to upper-right, which is the
    standard way of saying "this raises voltage downstream". The arrow is stepped
    rather than diagonal because the ANSI tap-changer glyph is a stepped line, and
    because a smooth diagonal inside a circle reads as a plain arrow at small sizes.

    `in` and `out` sit at (-30, 0) and (30, 0), on the circle's edge.
    """

    kind = "regulator"

    MODEL_HANDLES = {
        "in": "t1", "out": "t2",
        "neutral1": "neutral1", "neutral2": "neutral2",
    }

    RADIUS = 20.0
    REACH = 30.0

    def boundingRect(self) -> QRectF:  # noqa: N802 - Qt naming
        return self._boxed(self.REACH * 2, 100.0)

    def shape(self) -> QPainterPath:  # noqa: N802 - Qt naming
        path = QPainterPath()
        path.addEllipse(QPointF(0, 0), self.RADIUS, self.RADIUS)
        return path

    def terminals(self) -> dict[str, QPointF]:
        return {
            "in": QPointF(-self.REACH, 0), "out": QPointF(self.REACH, 0),
            "neutral1": QPointF(-10.0, 30.0),
            "neutral2": QPointF(10.0, 30.0),
        }

    def paint(self, painter: QPainter, option: QStyleOptionGraphicsItem,
              widget: QWidget | None = None) -> None:
        if self._paint_lod_dot(painter):
            return
        painter.setPen(_pen())
        painter.setBrush(QBrush(colors.SYMBOL_FILL))
        painter.drawEllipse(QPointF(0, 0), self.RADIUS, self.RADIUS)
        painter.drawLine(QPointF(-10.0, self.RADIUS), QPointF(-10.0, 30.0))
        painter.drawLine(QPointF(10.0, self.RADIUS), QPointF(10.0, 30.0))
        # Stepped tap-changer glyph: three risers from the lower-left to the upper-right.
        steps = [(-14, 8), (-6, 8), (-6, 0), (2, 0), (2, -8), (10, -8)]
        painter.drawPolyline(QPolygonF([QPointF(x, y) for x, y in steps]))
        # The arrow head, closed, so the direction is unambiguous.
        painter.setBrush(QBrush(INK))
        painter.setPen(Qt.NoPen)
        painter.drawPolygon(QPolygonF([QPointF(10, -8), QPointF(3, -11), QPointF(9, -3)]))


class LineSymbol(SymbolItem):
    """The ANSI line element: a plain line, distinguished by its length and by the
    double-slash tick that marks it as a line rather than a wire.

    Step 9 draws the wires; this is the *element* between two buses, so it is drawn
    as a symbol with its own terminals. The 100-unit length is what makes it readable
    at 100%: a line symbol as short as a bus half looks like a stray stroke.

    Terminals are `from` and `to` at the two ends. The tick marks are decoration
    inside the bounding rect and are not terminals - they carry no electrical
    meaning, and offering them as connection points would let a user wire to a
    decoration.
    """

    kind = "line"

    MODEL_HANDLES = {"from": "t1", "to": "t2"}

    LENGTH = 100.0

    def boundingRect(self) -> QRectF:  # noqa: N802 - Qt naming
        return self._boxed(self.LENGTH, 20.0)

    def shape(self) -> QPainterPath:  # noqa: N802 - Qt naming
        path = QPainterPath()
        path.addRect(QRectF(-self.LENGTH / 2, -10, self.LENGTH, 20))
        return path

    def terminals(self) -> dict[str, QPointF]:
        return {"from": QPointF(-self.LENGTH / 2, 0), "to": QPointF(self.LENGTH / 2, 0)}

    def paint(self, painter: QPainter, option: QStyleOptionGraphicsItem,
              widget: QWidget | None = None) -> None:
        if self._paint_lod_dot(painter):
            return
        painter.setPen(_pen())
        painter.drawLine(QPointF(-self.LENGTH / 2, 0), QPointF(self.LENGTH / 2, 0))
        # Two short slashes across the line, the standard "this is a line" mark.
        for x in (-10, 10):
            painter.drawLine(QPointF(x - 5, -7), QPointF(x + 5, 7))


class BreakerSymbol(SymbolItem):
    """ANSI: a switch - a hinged blade across the line.

    Added in step 13 because a `breaker` node is how the importer represents an
    OpenDSS line written `Switch=y` (READ: `core/designer/importer.py::_read_model_back`,
    "Lines: switches become breaker nodes"), and the 13-bus has exactly one: the
    tie `Line.671692`. Step 7 drew seven shapes and none of them was this, so
    without it the canvas could hold 39 of the imported 40 nodes - and because the
    canvas is what the script panel compiles, the switch would then be missing from
    the script too.

    The blade is drawn in line with the leads when the element is closed and hinged
    up when it is not, because the engine treats the two differently
    (`core/designer/engine.py` reads `closed`) and a diagram that draws both the
    same way hides that.

    Not in `app/palette.py`'s `PALETTE_ORDER`: that list is step 8's six
    hand-placeable tiles and its test pins the count. A breaker can arrive from a
    file today; offering it in the palette is a step-8 list change, recorded in
    `docs/investigations/step13_report.md` rather than taken here.
    """

    kind = "breaker"

    MODEL_HANDLES = {"in": "t1", "out": "t2"}

    #: Distance from the origin to either terminal, so both sit on the grid.
    REACH = 20.0
    #: Length of the blade, from its hinge to the far contact. Reaching the contact
    #: exactly is what makes a closed switch read as a solid bar.
    BLADE = 24.0
    #: How far the blade swings up when the switch is open.
    OPEN_ANGLE = 35.0
    #: Short stub from each terminal to the contact the blade lands on.
    LEAD = 8.0
    #: The hinge, drawn as a small filled circle the way a switch is usually drawn.
    HINGE = 3.0

    def boundingRect(self) -> QRectF:  # noqa: N802 - Qt naming
        return self._boxed(2 * self.REACH, 2 * self.REACH)

    def shape(self) -> QPainterPath:  # noqa: N802 - Qt naming
        # A filled box, not the strokes: a zero-area path is not clickable, and a
        # switch nobody can select is a switch nobody can edit.
        path = QPainterPath()
        path.addRect(self._boxed(2 * self.REACH, 2 * self.REACH))
        return path

    def terminals(self) -> dict[str, QPointF]:
        return {"in": QPointF(-self.REACH, 0), "out": QPointF(self.REACH, 0)}

    def paint(self, painter: QPainter, option: QStyleOptionGraphicsItem,
              widget: QWidget | None = None) -> None:
        if self._paint_lod_dot(painter):
            return
        painter.setPen(_pen())
        pivot = QPointF(-self.REACH + self.LEAD, 0)
        painter.drawLine(QPointF(-self.REACH, 0), pivot)
        painter.drawLine(QPointF(self.REACH, 0),
                         QPointF(self.REACH - self.LEAD, 0))
        closed = bool(self.params.get("closed", True))
        angle = math.radians(0.0 if closed else self.OPEN_ANGLE)
        painter.drawLine(pivot, QPointF(pivot.x() + self.BLADE * math.cos(angle),
                                        pivot.y() - self.BLADE * math.sin(angle)))
        # White fill, ink outline - not a solid ink dot. See BusSymbol.paint.
        painter.setBrush(QBrush(colors.SYMBOL_FILL))
        painter.drawEllipse(pivot, self.HINGE, self.HINGE)


class GeneratorSymbol(SymbolItem):
    """ANSI/IEEE: a circle lettered `G` - the standard synchronous machine.

    Geometry ported from the OpenDSS Designer web app's `GeneratorNode.tsx`
    (40x60 viewBox, circle r=16 at cy=36, lead from y=0 to y=20), scaled 2x so the
    circle becomes r=32 and the lead 40 long, both on this project's 10-unit grid.
    See NOTICE for the derivation.

    Added in step 13 because `generator.` is in `SUPPORTED_PREFIXES` and the
    compiler emits one, but there was no shape for it - so `File > Open` logged
    "no shape for that kind yet" and the element then vanished from the compiled
    script, silently changing the solved losses.
    """

    kind = "generator"

    MODEL_HANDLES = {"out": "t1", "neutral": "neutral"}

    #: Lead from the terminal down to the circle, and the circle's radius.
    REACH = 40.0
    RADIUS = 32.0

    def boundingRect(self) -> QRectF:  # noqa: N802 - Qt naming
        return self._boxed(2 * self.RADIUS, 120.0)

    def shape(self) -> QPainterPath:  # noqa: N802 - Qt naming
        path = QPainterPath()
        path.addRect(self._boxed(2 * self.RADIUS, 2 * self.REACH))
        return path

    def terminals(self) -> dict[str, QPointF]:
        return {"out": QPointF(0, -self.REACH),
                "neutral": QPointF(0, 60.0)}

    def paint(self, painter: QPainter, option: QStyleOptionGraphicsItem,
              widget: QWidget | None = None) -> None:
        if self._paint_lod_dot(painter):
            return
        painter.setPen(_pen())
        painter.setBrush(QBrush(colors.SYMBOL_FILL))
        painter.drawEllipse(QPointF(0, 0), self.RADIUS, self.RADIUS)
        painter.drawLine(QPointF(0, -self.REACH), QPointF(0, -self.RADIUS))
        painter.drawLine(QPointF(0, self.RADIUS), QPointF(0, 60.0))
        self._draw_glyph(painter, "G", QPointF(0, 0), self.RADIUS)


class PVSystemSymbol(SymbolItem):
    """A generator circle lettered `PV`, with sun rays - a solar PV array.

    Same circle and lead as `GeneratorSymbol`, plus the two short rays the web
    app's `PVSystemNode.tsx` draws striking the array, so a solar element cannot
    be mistaken for a rotating machine at a glance.
    """

    kind = "pvsystem"

    MODEL_HANDLES = {"out": "t1", "neutral": "neutral"}

    REACH = 40.0
    RADIUS = 32.0
    #: The two incoming rays, as (start, end), scaled 2x from the TSX.
    RAYS = ((QPointF(-36, -36), QPointF(-24, -20)),
            (QPointF(-22, -44), QPointF(-14, -26)))

    def boundingRect(self) -> QRectF:  # noqa: N802 - Qt naming
        # Taller and wider than the circle to hold the rays overhanging it.
        return self._boxed(2 * self.RADIUS + 16, 132.0)

    def shape(self) -> QPainterPath:  # noqa: N802 - Qt naming
        path = QPainterPath()
        path.addRect(self._boxed(2 * self.RADIUS + 16, 2 * self.REACH + 12))
        return path

    def terminals(self) -> dict[str, QPointF]:
        return {"out": QPointF(0, -self.REACH),
                "neutral": QPointF(0, 60.0)}

    def paint(self, painter: QPainter, option: QStyleOptionGraphicsItem,
              widget: QWidget | None = None) -> None:
        if self._paint_lod_dot(painter):
            return
        painter.setPen(_pen())
        painter.setBrush(QBrush(colors.SYMBOL_FILL))
        painter.drawEllipse(QPointF(0, 0), self.RADIUS, self.RADIUS)
        painter.drawLine(QPointF(0, -self.REACH), QPointF(0, -self.RADIUS))
        painter.drawLine(QPointF(0, self.RADIUS), QPointF(0, 60.0))
        for start, end in self.RAYS:
            painter.drawLine(start, end)
        self._draw_glyph(painter, "PV", QPointF(0, 0), self.RADIUS)


class StorageSymbol(SymbolItem):
    """ANSI/IEEE: alternating long and short horizontal plates - a battery cell.

    Geometry from `StorageNode.tsx`: five plates alternating full width and
    two-thirds width, scaled 2x and re-centred on the origin (the TSX hangs the
    stack below its top-left corner). The two alternating lengths are what make a
    battery read as a battery; a capacitor is two equal plates.
    """

    kind = "storage"

    MODEL_HANDLES = {"out": "t1", "neutral": "neutral"}

    REACH = 40.0
    #: Half-widths of the five plates, long/short alternating from the top.
    PLATES = (28.0, 14.0, 28.0, 14.0, 28.0)
    #: Vertical pitch between plates, and the gap between the lead and the stack.
    PITCH = 12.0
    STACK_TOP = 8.0

    def boundingRect(self) -> QRectF:  # noqa: N802 - Qt naming
        return self._boxed(2 * max(self.PLATES), 120.0)

    def shape(self) -> QPainterPath:  # noqa: N802 - Qt naming
        path = QPainterPath()
        path.addRect(self._boxed(2 * max(self.PLATES), 2 * self.REACH))
        return path

    def terminals(self) -> dict[str, QPointF]:
        return {"out": QPointF(0, -self.REACH),
                "neutral": QPointF(0, 60.0)}

    def paint(self, painter: QPainter, option: QStyleOptionGraphicsItem,
              widget: QWidget | None = None) -> None:
        if self._paint_lod_dot(painter):
            return
        painter.setPen(_pen())
        top = -self.REACH + self.STACK_TOP
        painter.drawLine(QPointF(0, -self.REACH), QPointF(0, top))
        bottom = top + self.PITCH * (len(self.PLATES) - 1)
        painter.drawLine(QPointF(0, bottom), QPointF(0, self.REACH))
        painter.drawLine(QPointF(0, self.REACH), QPointF(0, 60.0))
        for index, half in enumerate(self.PLATES):
            y = top + self.PITCH * index
            painter.drawLine(QPointF(-half, y), QPointF(half, y))


class ProtectiveSwitchSymbol(SymbolItem):
    """Shared body of the three protective devices: a switch the feeder wires
    into, plus whatever mark distinguishes it.

    The web app's `ProtectionNodes.tsx` draws these three through one
    `ProtectiveDevice` component because they differ only in the symbol inside
    the box - the switch, the trip setting and the open/closed behaviour are the
    same for all three. Modelled the same way here: one class holding the common
    geometry, three subclasses supplying `_mark`.

    The blade shows `closed` because the engine does: an open switch is a
    different circuit, and a diagram that draws both states alike hides it.
    """

    kind = ""

    MODEL_HANDLES = {"in": "t1", "out": "t2"}

    REACH = 40.0
    #: Half-height of the box the mark sits in.
    BOX_HALF = 20.0
    #: Half-gap left in the middle of the box when the switch is open.
    BLADE_GAP = 6.0

    def _box_half_width(self) -> float:
        return 20.0

    def _mark(self, painter: QPainter, closed: bool) -> None:
        raise NotImplementedError

    def _draw_blade(self, painter: QPainter, closed: bool) -> None:
        """The switch itself, in or out. Overridden where the mark replaces it."""
        if closed:
            painter.drawLine(QPointF(0, -self.BOX_HALF), QPointF(0, self.BOX_HALF))
        else:
            painter.drawLine(QPointF(0, -self.BOX_HALF),
                             QPointF(0, -self.BLADE_GAP))
            painter.drawLine(QPointF(0, self.BLADE_GAP),
                             QPointF(0, self.BOX_HALF))

    def boundingRect(self) -> QRectF:  # noqa: N802 - Qt naming
        return self._boxed(2 * self._box_half_width(), 2 * self.REACH)

    def shape(self) -> QPainterPath:  # noqa: N802 - Qt naming
        path = QPainterPath()
        path.addRect(self._boxed(2 * self._box_half_width(), 2 * self.REACH))
        return path

    def terminals(self) -> dict[str, QPointF]:
        return {"in": QPointF(0, -self.REACH), "out": QPointF(0, self.REACH)}

    def paint(self, painter: QPainter, option: QStyleOptionGraphicsItem,
              widget: QWidget | None = None) -> None:
        if self._paint_lod_dot(painter):
            return
        painter.setPen(_pen())
        painter.drawLine(QPointF(0, -self.REACH), QPointF(0, -self.BOX_HALF))
        painter.drawLine(QPointF(0, self.BOX_HALF), QPointF(0, self.REACH))
        self._mark(painter, bool(self.params.get("closed", True)))
        # Outlined last, so a mark drawn out to the box's edges cannot paint
        # over the outline it is supposed to sit inside.
        painter.setBrush(QBrush(colors.SYMBOL_FILL))
        painter.drawRect(QRectF(-self._box_half_width(), -self.BOX_HALF,
                                2 * self._box_half_width(), 2 * self.BOX_HALF))


class FuseSymbol(ProtectiveSwitchSymbol):
    """ANSI/IEEE: a rectangle with the element in it; a blown fuse shows a gap.

    `ProtectionNodes.tsx` draws a closed fuse as one line through the box and a
    blown one as two stubs with a gap between - the gap IS the blown state, so
    there is no separate mark to read.
    """

    kind = "fuse"

    def _mark(self, painter: QPainter, closed: bool) -> None:
        self._draw_blade(painter, closed)


class RecloserSymbol(ProtectiveSwitchSymbol):
    """A circle in the line, blade hinged off vertical when open.

    The circle is what separates a recloser from a plain breaker on a one-line:
    a recloser is a breaker that can reclose, and the ring is the convention for
    saying so.
    """

    kind = "recloser"

    #: The ring's radius, held inside the box (half-width and half-height 20).
    RING = 20.0

    def _mark(self, painter: QPainter, closed: bool) -> None:
        painter.drawEllipse(QPointF(0, 0), self.RING, self.RING)
        if closed:
            painter.drawLine(QPointF(0, -self.RING), QPointF(0, self.RING))
        else:
            painter.drawLine(QPointF(-14.0, 14.0), QPointF(14.0, -14.0))


class RelaySymbol(ProtectiveSwitchSymbol):
    """A breaker in the line with its relay beside it, linked by the trip path.

    Ported from `RelayNode.tsx`: the switch keeps its own box in the line and a
    separate circle sits to the right carrying the IEEE C37.2 device number - `51`
    for a phase overcurrent, `51N` once a ground unit is set - with a dashed trip
    link between them. Drawing the number rather than a generic "relay" is the
    point: it is the number a protection engineer reads first.
    """

    kind = "relay"

    #: Offset from the line's centre to the device-number circle.
    DEVICE_DX = 34.0
    DEVICE_DY = -36.0
    DEVICE_R = 22.0

    def _box_half_width(self) -> float:
        return 14.0

    def _device_number(self) -> str:
        ground = str(self.params.get("groundcurve", ""))
        return "51N" if ground and ground != "none" else "51"

    def _mark(self, painter: QPainter, closed: bool) -> None:
        self._draw_blade(painter, closed)

    def boundingRect(self) -> QRectF:  # noqa: N802 - Qt naming
        # The device circle sits right of the line, so the box must cover it.
        return self._boxed(2 * self._box_half_width() + 2 * self.DEVICE_DX,
                           2 * self.REACH)

    def shape(self) -> QPainterPath:  # noqa: N802 - Qt naming
        path = QPainterPath()
        path.addRect(self.boundingRect())
        return path

    def paint(self, painter: QPainter, option: QStyleOptionGraphicsItem,
              widget: QWidget | None = None) -> None:
        if self._paint_lod_dot(painter):
            return
        super().paint(painter, option, widget)
        centre = QPointF(self.DEVICE_DX, self.DEVICE_DY)
        painter.setPen(_pen())
        painter.setBrush(QBrush(colors.SYMBOL_FILL))
        painter.drawEllipse(centre, self.DEVICE_R, self.DEVICE_R)
        self._draw_glyph(painter, self._device_number(), centre, self.DEVICE_R)
        # The trip signal, dashed and orthogonal so it reads as a control link
        # rather than as part of the conductor.
        pen = _pen()
        pen.setStyle(Qt.DashLine)
        painter.setPen(pen)
        painter.drawLine(QPointF(self.DEVICE_DX, self.DEVICE_DY + self.DEVICE_R),
                         QPointF(self.DEVICE_DX, self.BOX_HALF))
        painter.drawLine(QPointF(self.DEVICE_DX, self.BOX_HALF),
                         QPointF(2 * self._box_half_width(), self.BOX_HALF))


class GroundSymbol(SymbolItem):
    """The standard earth-ground symbol, connected through its top terminal."""

    kind = "ground"
    MODEL_HANDLES = {"terminal": "t1"}

    def boundingRect(self) -> QRectF:  # noqa: N802 - Qt naming
        return self._boxed(32.0, 40.0)

    def shape(self) -> QPainterPath:  # noqa: N802 - Qt naming
        path = QPainterPath()
        path.addRect(QRectF(-16.0, -24.0, 32.0, 40.0))
        return path

    def terminals(self) -> dict[str, QPointF]:
        return {"terminal": QPointF(0, -20.0)}

    def paint(self, painter: QPainter, option: QStyleOptionGraphicsItem,
              widget: QWidget | None = None) -> None:
        paint_ground_glyph(painter)



#: Every symbol this step draws, keyed by the `type` in `core.designer.model.CircuitNode`.
#: Step 8 looks a kind up here to decide what dragging from the palette creates, so
#: the palette and the model cannot drift apart.
SYMBOLS: dict[str, type[SymbolItem]] = {
    SourceSymbol.kind: SourceSymbol,
    BusSymbol.kind: BusSymbol,
    LineSymbol.kind: LineSymbol,
    LoadSymbol.kind: LoadSymbol,
    TransformerSymbol.kind: TransformerSymbol,
    CapacitorSymbol.kind: CapacitorSymbol,
    ReactorSymbol.kind: ReactorSymbol,
    RegControlSymbol.kind: RegControlSymbol,
    BreakerSymbol.kind: BreakerSymbol,
    GeneratorSymbol.kind: GeneratorSymbol,
    PVSystemSymbol.kind: PVSystemSymbol,
    StorageSymbol.kind: StorageSymbol,
    FuseSymbol.kind: FuseSymbol,
    RecloserSymbol.kind: RecloserSymbol,
    RelaySymbol.kind: RelaySymbol,
    GroundSymbol.kind: GroundSymbol,
}


def make_symbol(node_id: str, kind: str, params: dict | None = None) -> SymbolItem:
    """Build the symbol for a node type.

    Raises KeyError naming the kind, rather than returning a generic box: a silently
    substituted placeholder is how a circuit ends up drawn with the wrong symbol and
    nobody noticing until the diagram is read.
    """
    try:
        cls = SYMBOLS[kind]
    except KeyError:
        raise KeyError(
            f"no symbol for node type {kind!r}; step 7 draws {sorted(SYMBOLS)}") from None
    return cls(node_id, params)


def paint_symbol_small(painter: QPainter, kind: str, box: int,
                       fit: float = 0.90) -> None:
    """Paint one symbol centred inside a `box` x `box` square, in logical pixels.

    This is the ONE place that knows how to make a symbol small. The palette's
    buttons render through it (`_SymbolIcon`), so the icon on a button and the
    symbol on the canvas are the same `paint()` call and cannot drift apart. A
    second, hand-drawn mini version of any symbol is exactly the duplication
    `AGENTS.md` rule 1 forbids.

    `fit` is the fraction of the square the symbol's own bounding rect fills. It
    leaves a little air so a stroke at the symbol's edge is not clipped by the
    button's own bounds.

    Device-pixel-ratio is NOT handled here: the caller's pixmap or widget already
    has it applied, and multiplying here as well would scale the icon twice.
    """
    symbol = SYMBOLS[kind]()
    rect = symbol.boundingRect()
    if rect.width() <= 0 or rect.height() <= 0:
        return
    scale = min(box / rect.width(), box / rect.height()) * fit
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.translate(box / 2, box / 2)
    painter.scale(scale, scale)
    symbol.paint(painter, None, None)
    painter.restore()
