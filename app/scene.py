"""The drawing canvas - ROADMAP step 8.

`CircuitScene` replaces the bare `EditorScene` from step 6. It owns the symbols, the
grid snapping, selection, and the mouse gestures. The undo stack deliberately does
NOT live here: it lives on the window, because a scene that owned its own undo stack
would have to invent a lifetime for it, and the window is what knows when the edit is
over. The scene only *reports* gestures; the window turns them into commands.

Three things this file is careful about:

**Snapping happens on release, not on every mouse-move.** Snapping mid-drag makes a
symbol jump the moment it crosses a grid line, which reads as the canvas fighting the
user. Letting the drag run free and snapping once on drop is what the roadmap means by
"drag it around, it snaps".

**A drag of any number of symbols is one gesture.** Positions of everything selected
are captured at press time and compared on release; if anything changed, one command
goes on the stack. Selecting is not a gesture and never reaches the stack at all.

**Deleting and clearing keep the same item objects.** They are removed and re-added
rather than rebuilt, so anything holding a reference - a wire in step 9, a selection -
still points at the same object afterwards. The roadmap's falsification for this step
is "Delete leaves an orphan", and rebuilding is how orphans happen.
"""
from __future__ import annotations

import math

from PySide6.QtCore import QPoint, QPointF, QRectF, Qt, Signal, QTimer
from PySide6.QtGui import QBrush, QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QGraphicsItem, QGraphicsScene

from app import colors
from app.symbols import GRID_SPACING, SYMBOLS, SymbolItem, make_symbol
from core.designer.normalize import normalize_element_params


def snap(value: float, grid: float = GRID_SPACING) -> float:
    """Round to the nearest multiple of the grid.

    Rounding rather than flooring, so a point 4 units off lands on the line 4 units
    away rather than the one 6 units away - the user is dragging towards something,
    and the nearest line is what they meant.
    """
    return round(value / grid) * grid


def snap_point(point: QPointF, grid: float = GRID_SPACING) -> QPointF:
    return QPointF(snap(point.x(), grid), snap(point.y(), grid))


#: How close the pointer must be to a symbol for its blue connection dots to
#: appear, in scene units. The grid is `GRID_SPACING` = 10, and the symbols are
#: roughly 60-80 units across, so this reaches about half a symbol beyond its
#: own edge: near enough that the dots are there before the pointer arrives, far
#: enough that two symbols side by side do not both claim the pointer at once.
#:
#: Previously the dots appeared only when the pointer was INSIDE the symbol, which
#: is a hit test rather than a proximity: the user has to find the element
#: precisely to discover it can be connected at all. A radius matches how the
#: wire tool already works - `items_edge.TERMINAL_GRAB_RADIUS` is the same idea
#: for a single terminal.
SYMBOL_HINT_RADIUS = 34.0

#: Circle approximation of a manhattan distance, so the figures here and in
#: `items_edge.terminal_at` mean the same thing.
_SQRT2 = 1.4142


def _distance_to_rect(point: QPointF, rect: QRectF) -> float:
    """How far `point` is from the nearest edge of `rect`; 0 when inside it.

    Distance to the RECT rather than to its centre, so the halo around an element
    is the same width whichever shape it is drawn as. The symbols differ in size
    by an order of magnitude - a busbar is a long horizontal bar, a source is a
    circle - and a centre-based distance would give a big element a halo far
    wider than a small one's, so the same pointer position would light up
    different elements in different parts of the drawing.
    """
    dx = max(rect.left() - point.x(), 0.0, point.x() - rect.right())
    dy = max(rect.top() - point.y(), 0.0, point.y() - rect.bottom())
    return (dx + dy) / _SQRT2


#: Circuit-level data a drawing cannot show, copied from an imported file by
#: `to_circuit`. Without it an opened feeder compiles a script that names LineCodes
#: it never defines, and the engine refuses the whole script; its unmodelled
#: elements and its comments would disappear the same way.
CARRIED_FIELDS = ("name", "busNames", "base_frequency", "algorithm", "tolerance",
                  "max_iterations", "loadShapes", "tccCurves", "lineCodes",
                  "passthrough", "comments")


def drawn_terminal(item, model_handle: str | None) -> str:
    """The drawn terminal a model handle refers to - `MODEL_HANDLES`, backwards.

    `SymbolItem.MODEL_HANDLES` stays the only table; this reads it in the other
    direction, with the two cases where several drawn terminals share one handle
    spelled out:

    * **A busbar.** Every one of its terminals is the same electrical node, so the
      model's handle (`b0..bN` on import) says nothing about which to use. Its
      `tap` is chosen: a feeder meeting a bus bar partway along it is what a tap
      is, and every busbar terminal lands on the same bus either way.
    * **A source.** `neutral` is the reference node and cannot be wired, so it is
      never picked for a handle the file did name.

    A handle the symbol does not have at all falls back to its first usable
    terminal rather than raising: the connection still has to reach the symbol,
    and `load_circuit` reports what it did.
    """
    if item.kind == "busbar" and "tap" in item.terminal_names():
        return "tap"
    named = sorted(name for name in item.terminal_names()
                   if item.model_handle(name) == model_handle
                   and name not in item.UNWIREABLE)
    if named:
        return named[0]
    usable = sorted(name for name in item.terminal_names()
                    if name not in item.UNWIREABLE)
    return usable[0] if usable else item.terminal_names()[0]


# ---------------------------------------------------------------------------
# Power-flow arrow animation
# ---------------------------------------------------------------------------

_ARROWS_PER_WIRE = 3       # simultaneous arrows per wire
#: Chevron arm length in SCREEN pixels, not scene units. The first version
#: used 6 SCENE units, which is 1.5 px at the fit-to-window zoom an opened
#: feeder starts at (IEEE-13 fits at ~0.25) - the arrows animated, they were
#: just too small to see. Cosmetic pens are already constant pixels at every
#: zoom (`colors.circuit_pen`); this makes the shape match the stroke.
_FLOW_ARM_PX = 7.0
#: The chevron's pen is 2.5 px cosmetic, so its bounding pad has to cover
#: 1.25 px of overhang IN SCENE UNITS at the current zoom - hence a pad
#: derived from the same inverse scale as the arm, passed in by the scene.
_FLOW_PAD_PER_PX = 2.0
_TICK_MS        = 50       # timer interval (20 fps)
_DELTA          = 0.008    # phase advance per tick (full pass ≈ 6.25 s)


class _FlowArrow(QGraphicsItem):
    """A single animated blue chevron arrow that slides along a wire route.

    The route is a polyline (list of QPointF).  The arrow's *phase* (0–1)
    addresses a point on that total arc length so multi-segment L-routes
    are handled without any special casing.

    The chevron is sized in SCREEN pixels (via `set_metrics`, which the
    scene derives from the view's zoom), so it is the same size at the
    fit-to-window zoom an opened feeder starts at and at 400 % editing
    zoom - a fixed scene-unit size is one of those two and invisible or
    enormous at the other.
    """

    def __init__(self, segments: list[tuple[QPointF, QPointF, float]],
                 total_len: float, phase: float, arm: float, pad: float):
        """
        segments : list of (p1, p2, cumulative_end_fraction) for each
                   polyline segment, pre-computed once per wire.
        total_len: total polyline length (used for degenerate guard).
        phase    : initial phase in [0, 1).
        arm, pad : chevron arm length and bounding pad, both in SCENE units
                   (the caller converts screen pixels at the current zoom).
        """
        super().__init__()
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsSelectable, False)
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsMovable, False)
        self.setAcceptHoverEvents(False)
        self.setZValue(50)          # above wires (z=-1) and symbols (z varies)
        self._segments = segments
        self._total_len = total_len
        self._phase = phase
        self._angle_deg = 0.0
        self._arm = self._clamped_arm(arm)
        self._pad = pad
        self._done = False          # True once the chevron reaches the far end
        self._update_pos()

    def _clamped_arm(self, arm: float) -> float:
        """Never an arrow longer than a quarter of the route it rides: a
        stub wire would otherwise wear a chevron bigger than itself once
        the screen-pixel sizing scales it up at low zoom."""
        return max(0.5, min(arm, self._total_len * 0.25))

    def set_metrics(self, arm: float, pad: float) -> None:
        """Resize for the view's current zoom (scene units). Called when the
        animation starts and whenever the zoom changes mid-run."""
        arm = self._clamped_arm(arm)
        if arm == self._arm and pad == self._pad:
            return
        self.prepareGeometryChange()
        self._arm = arm
        self._pad = pad
        self.update()

    # --- geometry -----------------------------------------------------------

    def _update_pos(self) -> None:
        """Reposition the item along the polyline for the current phase."""
        self.prepareGeometryChange()
        if self._total_len < 1e-6 or not self._segments:
            return
        t = self._phase
        for p1, p2, end_frac in self._segments:
            if t <= end_frac + 1e-9:
                # How far into this segment?
                start_frac = end_frac - math.hypot(
                    p2.x() - p1.x(), p2.y() - p1.y()) / self._total_len
                seg_t = (t - start_frac) / max(end_frac - start_frac, 1e-9)
                seg_t = max(0.0, min(1.0, seg_t))
                x = p1.x() + seg_t * (p2.x() - p1.x())
                y = p1.y() + seg_t * (p2.y() - p1.y())
                self.setPos(QPointF(x, y))
                self._angle_deg = math.degrees(
                    math.atan2(p2.y() - p1.y(), p2.x() - p1.x()))
                self.setRotation(self._angle_deg)
                return
        # Fallback: place at end of last segment
        p1, p2, _ = self._segments[-1]
        self.setPos(p2)

    # --- QGraphicsItem API --------------------------------------------------

    def boundingRect(self) -> QRectF:
        # 1.1 covers the chevron's furthest corner (hypot(0.9, 0.55) ≈ 1.06
        # of the arm) under any rotation; `_pad` covers the cosmetic pen's
        # overhang at the current zoom, which scene units grow into as the
        # view zooms out.
        h = self._arm * 1.1 + self._pad
        return QRectF(-h, -h, h * 2, h * 2)

    def paint(self, painter: QPainter, option, widget=None) -> None:
        # SOLID, no fade. The first version of this chevron dimmed on a sine
        # lobe, so it vanished halfway down every wire and read as "the flow
        # stops here" - which is the opposite of what a solved feeder does.
        # Power travels the whole conductor to its load, so the chevron is
        # painted at full alpha for its entire trip and only disappears when
        # it reaches the far end (see `advance`).
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        h = self._arm
        left  = QPointF(-h * 0.9,  h * 0.55)
        right = QPointF(-h * 0.9, -h * 0.55)
        tip   = QPointF(0.0, 0.0)
        color = QColor(colors.FLOW_ARROW)   # copy: the token stays immutable
        pen = QPen(color, 2.5)
        pen.setCosmetic(True)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.setBrush(QBrush(Qt.BrushStyle.NoBrush))
        painter.drawLine(left, tip)
        painter.drawLine(right, tip)

    # --- animation step -----------------------------------------------------

    def advance(self, delta: float) -> None:
        """Move the chevron along its route by `delta` of the total length.

        The chevron walks the full route and, on reaching the far end, is
        removed from the scene rather than wrapped to the start. Wrapping is
        what the first version did, and it made every wire look like a loop:
        a chevron leaving the source and one arriving at the load at the same
        time, which reads as power going both ways. A chevron that disappears
        at the load says exactly what the solved circuit does - power leaves
        the source, travels the conductor, and is consumed at the load.

        `delta` is a fraction of the route per tick, so a short stub is
        traversed in a few ticks and a long feeder in many - the speed is
        proportional to length, which is what makes the flow feel like flow.
        """
        self._phase += delta
        if self._phase >= 1.0:
            self._done = True
            self.hide()
            return
        self._update_pos()
        self.update()


# ---------------------------------------------------------------------------

class CircuitScene(QGraphicsScene):
    """The canvas: grid, symbols, selection, and the gestures that change both."""

    #: A symbol was dropped, moved, or deleted. The window listens and pushes the
    #: matching undo command; the scene never touches the stack itself.
    gesture_add = Signal(object)
    # Before/after positions travel as lists of (item, QPointF) pairs, not dicts.
    # PySide6 cannot copy-convert a dict to a C++ type, so a Signal(dict, dict) fails
    # with "Cannot copy-convert (dict) to C++" and the move command never reaches the
    # stack. The failure is a stderr line, not an exception, which is why it would
    # otherwise have been easy to miss: the drag looks like it works and undoes nothing.
    gesture_move = Signal(list, list, list)
    gesture_delete = Signal(list)
    gesture_clear = Signal(list)
    gesture_delete_wires = Signal(list)
    gesture_connect = Signal(object, str, object, str, str)
    #: Emitted with a scene point on every pointer move, and with None when the
    #: pointer leaves the canvas. None means "not pointing at anything", which is what
    #: clears the blue dots. The VIEW emits it, not the scene: a QGraphicsScene has
    #: no leaveEvent, so these hooks belong on EditorView.
    hint_changed = Signal(object)

    #: Bus names changed after a wire was added or removed.
    buses_changed = Signal(dict)
    #: A wire is being drawn; carries (symbol, terminal) or (None, None) when idle.
    wire_preview_changed = Signal(object, str)

    WORLD = 200_000.0

    def __init__(self) -> None:
        super().__init__()
        self.setSceneRect(-self.WORLD / 2, -self.WORLD / 2, self.WORLD, self.WORLD)
        # The canvas is explicitly white. Without a background brush Qt fills with
        # nothing and the viewport's own background shows through, which is black on
        # this platform - the grid was being drawn on top of black.
        #
        # The colours and the pens themselves come from `app/colors.py`, which is the
        # ONE colour set (R14). `self._minor` and `self._major` are kept as attributes
        # because an existing test reads them by name; what they hold now is a dot pen
        # rather than a line pen.
        self.setBackgroundBrush(QColor(colors.CANVAS))
        self._minor = colors.dot_pen(colors.GRID_MINOR)
        self._major = colors.dot_pen(colors.GRID_MAJOR)
        self._next_id = 1
        # Populated at press time, consumed at release time. None means "not dragging".
        self._drag_before: dict | None = None
        # (symbol, terminal) while a wire is being drawn, else None.
        self._wire_start = None
        self.snap_enabled = True
        #: "wire" merges the two buses; "line" is an impedance element and does not.
        self.wire_type = "wire"
        #: Why the last connectivity call failed, if it did. Surfaced in the Message Log
        #: rather than swallowed - see connectivity_result.
        self.connectivity_error: str | None = None
        # Power-flow animation
        self._flow_arrows: list[_FlowArrow] = []
        self._flow_timer: QTimer | None = None
        #: 1 / the view's zoom while the animation runs; the chevrons are
        #: sized from it so they stay the same size on screen (see
        #: `_flow_view_inverse_scale`).
        self._flow_inv_scale: float = 1.0
        #: The whole `Circuit` an opened file became, kept for the circuit-level data
        #: a drawing cannot show (CARRIED_FIELDS). None on a hand-drawn canvas.
        self._library = None
        self.schematic_symbols_visible = False

    # --- symbols ------------------------------------------------------------

    def symbols(self) -> list[SymbolItem]:
        """Every symbol on the canvas, in insertion order."""
        return [item for item in self.items() if isinstance(item, SymbolItem)]

    def new_id(self, kind: str) -> str:
        """A fresh unique id, so two buses never share one.

        Step 9 will wire these ids together; two symbols sharing an id is the kind of
        bug that produces a diagram which looks right and solves wrong.
        """
        self._next_id += 1
        return f"n_{kind}_{self._next_id}"

    def create_symbol(self, kind: str, position: QPointF,
                      params: dict | None = None,
                      origin: str | None = None) -> SymbolItem:
        """Build a symbol, positioned. Does NOT add it; the undo command does that.

        Positioning here rather than at the call site: the first version returned an
        unpositioned item and the caller never set the position either, so every
        symbol landed on the origin no matter where it was dropped.

        `origin` is the normalize choke point's origin (PLAN section 3): "import"
        fills nothing (a .dss round-trip keeps exactly what the file held), "place"
        fills the canonical defaults (a fresh element the user is drawing). Left
        None it is inferred - non-empty params read as an import, empty as a place -
        which is right for `load_circuit` (import) and the palette drop (place). An
        AI-placed element is a PLACEMENT, not an import: it is a new element the
        user is adding to the drawing, so its callers pass origin="place" and get
        the same filled key set a palette drop would, instead of a bare dict.
        """
        if origin is None:
            origin = "import" if (params is not None and params) else "place"
        normed = normalize_element_params(kind, params or {}, origin=origin)
        item = make_symbol(self.new_id(kind), kind, normed)
        item.setPos(QPointF(position))
        return item

    def add_item(self, item: SymbolItem) -> None:  # type: ignore[override]
        item.setFlag(SymbolItem.GraphicsItemFlag.ItemIsMovable, True)
        super().addItem(item)
        self.refresh_scene_rect()

    def remove_item(self, item: SymbolItem) -> None:  # type: ignore[override]
        super().removeItem(item)
        self.refresh_scene_rect()

    def add_symbol(self, kind: str, position: QPointF) -> SymbolItem:
        """Create a symbol and report the gesture.

        The item is deliberately NOT added here. `QUndoStack.push()` calls the
        command's `redo()`, so the command is what puts it on the canvas; adding it
        here as well is how the first version ended up with three stacked copies of
        every symbol.
        """
        item = self.create_symbol(
            kind, snap_point(position) if self.snap_enabled else QPointF(position))
        self.gesture_add.emit(item)
        return item

    def selected_symbols(self) -> list[SymbolItem]:
        return [item for item in self.selectedItems() if isinstance(item, SymbolItem)]

    def delete_selected(self) -> None:
        """Delete the selection as one gesture, symbols AND wires.

        This used to look only at `selected_symbols()`, so a selected wire was silently
        ignored and the Delete key did nothing at all once you had clicked a wire rather
        than a symbol. Wires are as deletable as symbols, and a mixed selection goes as
        one gesture so a single Ctrl+Z puts the whole thing back.
        """
        symbols = self.selected_symbols()
        wires = self.selected_wires()
        if symbols:
            self.gesture_delete.emit(symbols)
        if wires:
            self.gesture_delete_wires.emit(wires)

    def clear_canvas(self) -> None:
        items = self.symbols()
        if items:
            self.gesture_clear.emit(items)

    # --- gestures -----------------------------------------------------------

    def mousePressEvent(self, event) -> None:
        super().mousePressEvent(event)
        # Capture where every selected symbol is *before* the drag starts. Only
        # symbols: a rubber-band selection has no positions to remember.
        selected = self.selected_symbols()
        if selected and event.button() == Qt.LeftButton:
            self._drag_before = {item: item.pos() for item in selected}
        else:
            self._drag_before = None

    def mouseReleaseEvent(self, event) -> None:
        super().mouseReleaseEvent(event)
        if self._drag_before is None or event.button() != Qt.LeftButton:
            self._drag_before = None
            return

        before = self._drag_before
        self._drag_before = None
        after = {item: item.pos() for item in before}

        if self.snap_enabled:
            for item in after:
                item.setPos(snap_point(item.pos()))
            # Re-read AFTER snapping. Capturing the positions before the snap and then
            # snapping the items leaves `after` holding the unsnapped values, so the
            # command's redo() puts the symbol back off the grid - undo and redo would
            # quietly undo the snapping that made the drag look right in the first
            # place. This was caught by a test that dragged to (103, 47) and then
            # asserted the undone symbol returned to (0, 0).
            after = {item: item.pos() for item in before}

        # Recompute after snapping: a drag that ended already on the grid, or that was
        # released without moving, must not push an empty command onto the stack.
        changed = {item: pos for item, pos in before.items() if after[item] != pos}
        if changed:
            self.gesture_move.emit(list(changed), list(before.items()),
                                   list(after.items()))
            # A move can change the circuit's bounding box (PHASE 1c).
            self.refresh_scene_rect()

    def keyPressEvent(self, event) -> None:
        if event.key() in (Qt.Key_Delete, Qt.Key_Backspace):
            self.delete_selected()
            event.accept()
            return
        super().keyPressEvent(event)

    # NOTE: `selectionChanged` is deliberately NOT overridden here. It is a Qt
    # *signal*, not a virtual method, and shadowing a signal with a Python method of
    # the same name silently does nothing - the scene kept selecting correctly and
    # nothing was ever told about it. Since step 8 that left the properties panel
    # permanently empty, and no test caught it, because those tests asserted on
    # `scene.selected_symbols()` directly rather than on anything the signal feeds.
    # The window connects to the real signal; see `_connect_scene_gestures`.

    # --- scene rect (PHASE 1c) ----------------------------------------------
    #
    # The scene rect is the circuit's own bounding box plus a margin, not a fixed
    # 200 000-unit square. That is what lets the view's scroll bars mean something
    # and what the view's pan clamp (`EditorView._content_visible_enough`) measures
    # against. `WORLD` stays as the empty-canvas default so a blank grid still pans.

    #: Margin around the drawn content, in scene units.
    SCENE_MARGIN = 100.0

    #: How much bigger than what is on screen the scene rect must stay, as a
    #: multiple of a view's viewport measured in scene units. See
    #: `_with_pan_room` for why a number is needed here at all.
    PAN_ROOM = 1.5

    def content_rect(self) -> QRectF:
        """The box around everything the user drew, chrome excluded.

        Only `SymbolItem` and `WireItem` are counted. The results overlay, the
        connection dots and the hover card are chrome, not content, and asking the
        scene for its own symbols and wires is how we avoid naming them here at all -
        a list of "items to ignore" was the fragile thing this replaces.
        """
        items = self.symbols() + self.wires()
        if not items:
            return QRectF()
        rect = items[0].sceneBoundingRect()
        for item in items[1:]:
            rect = rect.united(item.sceneBoundingRect())
        return rect

    def refresh_scene_rect(self) -> None:
        """Resize the scene rect to the content plus a margin.

        Called after anything that adds, removes or moves an item, and again by the
        view after a zoom or a resize. An empty canvas keeps the large default so
        the blank grid still pans.

        The box is also grown to `_with_pan_room` whenever the drawing no longer
        fills a view: without that, a circuit that has just been fitted is
        *unpannable* (PHASE 1c).

        Re-sizing the box must not move the picture. `QGraphicsView` re-derives
        where the viewport sits from the new rect, so a Fit - which changes the
        scale and then re-sizes the box underneath the view - landed a handful of
        pixels off centre for it. Each view is therefore put back exactly where it
        was, measured at the top-left corner so the correction cannot smuggle in a
        re-centring of its own, and an unchanged rect is left strictly alone rather
        than re-applied on every symbol move.
        """
        rect = self.content_rect()
        if rect.isEmpty():
            new = QRectF(-self.WORLD / 2, -self.WORLD / 2,
                         self.WORLD, self.WORLD)
        else:
            margin = self.SCENE_MARGIN
            new = self._with_pan_room(rect.adjusted(-margin, -margin,
                                                    margin, margin))
        if new == self.sceneRect():
            return
        views = self.views()
        corner = QPoint(0, 0)
        before = [view.mapToScene(corner) for view in views]
        self.setSceneRect(new)
        for view, wanted in zip(views, before):
            view.hold_point(QPointF(corner), wanted)

    def _with_pan_room(self, rect: QRectF) -> QRectF:
        """Grow `rect` until it holds what is on screen, plus room to pan.

        Two facts about `QGraphicsView` make both halves necessary:

        * A view whose scene rect already fits inside its viewport has no scroll
          bar range, and that pins it - `setValue`, `translate` and `centerOn` are
          all folded back into the pin, so the pan does nothing. That is what "fit
          then drag" did: fit shrinks the box to fit the screen exactly, and a
          fitted circuit could not be moved a pixel until the next zoom.
        * A view parked at the edge of a box that then *shrinks* is clamped by Qt.
          The box is re-measured on every zoom, so without the first half of this
          rule a notch could slide the drawing 85 px sideways under the cursor.

        So the box is the drawing, united with what each view is actually showing,
        then grown symmetrically to `PAN_ROOM` viewports wide and tall: room to
        pan, and never anywhere for that clamp to bite. With no view attached - a
        `CircuitScene` in a test, with nothing to pin against - the rect is
        returned unchanged.
        """
        for view in self.views():
            viewport = view.viewport()
            if viewport is None or viewport.width() <= 0 or viewport.height() <= 0:
                continue
            scale = view.transform().m11() or 1.0
            rect = rect.united(view.mapToScene(viewport.rect()).boundingRect())
            grow_w = max(0.0, viewport.width() / scale * self.PAN_ROOM - rect.width())
            grow_h = max(0.0, viewport.height() / scale * self.PAN_ROOM - rect.height())
            if grow_w or grow_h:
                rect = rect.adjusted(-grow_w / 2, -grow_h / 2, grow_w / 2, grow_h / 2)
        return rect

    # --- grid ---------------------------------------------------------------

    def drawBackground(self, painter: QPainter, rect: QRectF) -> None:  # noqa: N802
        """The grid: faint DOTS, drawn straight onto the background (U6, R3).

        Three deliberate changes from the step-6 version, all in service of R3's
        "the grid and the circuit must never be confused":

        * **Dots, not lines.** `drawLine` every 10 units put a hard grey stripe
          through the drawing, and a stripe is the same shape as a wire. A 1 px dot
          is not: no viewer reads a dotted field as circuitry. Measured at 1.26:1
          against the canvas against the circuit's 13.5:1, so they cannot be confused
          at any zoom.
        * **It fades out.** Below `GRID_FADE_ZOOM` (0.40) nothing is drawn at all.
          At that zoom a dot every 10 units is 4 px apart, which is a grey wash, and
          a wash behind a circuit is the failure R3 names. Absent is better than grey.
        * **No axes.** The old centre axes were two more full-width lines in a
          mid-grey, i.e. the most grid-like thing on the canvas and the most likely
          to be read as a wire. Nothing else draws them.

        Both tiers are `dot_pen`, which is cosmetic, so a dot is one screen pixel at
        every zoom. The loops walk the visible `rect` only, which is what keeps a
        city-scale view cheap: the cost is the number of dots on screen, not the
        number in the scene.
        """
        super().drawBackground(painter, rect)
        # The zoom is read off the PAINTER first and the view only as a fallback.
        # `painter.transform()` is what the dots are actually being drawn at, so it
        # cannot disagree with what the user sees. Reading the view alone meant a
        # scene rendered into an image - with no view attached - saw scale 1.0 and
        # drew the grid no matter how far "out" the render was, which is the exact
        # failure the fade exists to prevent.
        scale = painter.transform().m11()
        if not scale:
            views = self.views()
            scale = views[0].transform().m11() if views else 1.0
        if scale < colors.GRID_FADE_ZOOM:
            return

        # Snap the first dot ON the lattice, not at the rect's edge: the rect is a
        # viewport, so without this the dots slide as the view is panned.
        minor, major = colors.GRID_MINOR_STEP, colors.GRID_MAJOR_STEP
        left = rect.left() - (rect.left() % minor)
        top = rect.top() - (rect.top() % minor)

        major_left = left - (left % major)
        major_top = top - (top % major)

        painter.setPen(self._minor)
        minor_points = []
        x = left
        while x < rect.right():
            y = top
            # A point that lands on a major step is left to the major pass, so a
            # major dot is never overdrawn by a minor one sitting on top of it.
            while y < rect.bottom():
                if abs(y % major) > 1e-6 and abs(x % major) > 1e-6:
                    minor_points.append(QPointF(x, y))
                y += minor
            x += minor
        if minor_points:
            painter.drawPoints(minor_points)

        painter.setPen(self._major)
        major_points = []
        x = major_left
        while x < rect.right():
            major_points.append(QPointF(x, major_top))
            y = major_top
            while y < rect.bottom():
                major_points.append(QPointF(x, y))
                y += major
            x += major
        if major_points:
            painter.drawPoints(major_points)

    # --- wiring (step 9) ---------------------------------------------------
    #
    # Two rules keep this honest. A wire holds *references* to the two symbols, not
    # copies of their positions, so dragging a symbol drags its wires with it. And
    # nothing here decides what a bus is called: the scene reports that a connection
    # changed and `CircuitScene.bus_names()` asks `core.designer.connectivity`, which
    # already owns the union-find and the naming rules. Re-implementing that here
    # would be a second source of truth for the electrical model.

    def wires(self) -> list:
        from app.items_edge import WireItem

        return [item for item in self.items() if isinstance(item, WireItem)]

    def add_wire(self, wire) -> None:
        self.addItem(wire)
        self.refresh_scene_rect()

    def remove_wire(self, wire) -> None:
        self.removeItem(wire)
        self.refresh_scene_rect()

    def selected_wires(self) -> list:
        return [item for item in self.selectedItems()
                if type(item).__name__ == "WireItem"]

    def delete_selected_wires(self) -> None:
        items = self.selected_wires()
        if items:
            self.gesture_delete_wires.emit(items)

    # --- power-flow animation -----------------------------------------------

    def _flow_view_inverse_scale(self) -> float:
        """1 / the zoom of the view this scene is shown in (1.0 unbuilt or
        with no view yet). The chevrons are drawn at a constant SCREEN size,
        so every measurement that reaches the scene goes through this."""
        views = self.views()
        if not views:
            return 1.0
        scale = views[0].transform().m11()
        return 1.0 / abs(scale) if scale else 1.0

    def start_flow_animation(self, reversed_edges: dict | None = None) -> None:
        """Start animated blue arrows flowing along every wire.

        Called by EditorWindow after a successful solve.  Safe to call
        multiple times - clears any previous run first.

        `reversed_edges` maps edge id -> True when the solved power flow
        runs from the edge's TARGET end back to its SOURCE end - the verdict
        of `core.designer.flow_direction.edge_flow_reversed` - and that
        wire's route is walked the other way so the arrows travel the way
        the power actually flows (into a load, out of a source) instead of
        the way the file happened to list the connection. An edge the map
        does not name keeps the drawn direction, which is the whole
        behaviour when no verdict could be reached.

        Each chevron is SOLID for its whole trip and is removed when it
        reaches the far end, then respawned at the source: power leaves the
        source, travels the conductor, and is consumed at the load - so a
        chevron that disappears at the load says exactly that, and respawning
        keeps the stream going instead of the wire going dark after one
        traversal. The first version dimmed each chevron on a sine lobe, so
        it vanished halfway down every wire and read as "the flow stops
        here", which is the opposite of what a solved feeder does.
        """
        self.stop_flow_animation()
        reversed_edges = reversed_edges or {}
        self._flow_inv_scale = self._flow_view_inverse_scale()
        arm = _FLOW_ARM_PX * self._flow_inv_scale
        pad = _FLOW_PAD_PER_PX * self._flow_inv_scale

        for wire in self.wires():
            pts = wire.points()          # list[QPointF], scene coords
            if len(pts) < 2:
                continue
            if reversed_edges.get(wire.edge_id):
                # Same polyline, walked from the other end: the arrow's
                # rotation comes from each segment, so reversing the points
                # reverses the travel AND the chevrons' way of pointing.
                pts = list(reversed(pts))
            # Pre-compute cumulative fractions for each segment.
            total_len = sum(
                math.hypot(pts[i+1].x() - pts[i].x(),
                           pts[i+1].y() - pts[i].y())
                for i in range(len(pts) - 1)
            )
            if total_len < 10.0:         # skip degenerate stubs
                continue
            cumulative = 0.0
            segs: list[tuple[QPointF, QPointF, float]] = []
            for i in range(len(pts) - 1):
                seg_len = math.hypot(
                    pts[i+1].x() - pts[i].x(),
                    pts[i+1].y() - pts[i].y())
                cumulative += seg_len / total_len
                segs.append((pts[i], pts[i+1], cumulative))
            # Spawn N evenly-spaced arrows.
            for k in range(_ARROWS_PER_WIRE):
                arrow = _FlowArrow(segs, total_len, k / _ARROWS_PER_WIRE,
                                   arm, pad)
                self.addItem(arrow)
                self._flow_arrows.append(arrow)

        if not self._flow_arrows:
            return

        self._flow_timer = QTimer()
        self._flow_timer.setInterval(_TICK_MS)
        self._flow_timer.timeout.connect(self._tick_flow_animation)
        self._flow_timer.start()

    def stop_flow_animation(self) -> None:
        """Remove all flow arrows and stop the timer."""
        if self._flow_timer is not None:
            self._flow_timer.stop()
            self._flow_timer = None
        for arrow in self._flow_arrows:
            if arrow.scene() is self:
                self.removeItem(arrow)
        self._flow_arrows.clear()

    def _tick_flow_animation(self) -> None:
        # Re-derive the screen size first: the user may have zoomed since
        # the animation started, and an arrow sized for the old zoom would
        # be visibly wrong at the new one.
        inv = self._flow_view_inverse_scale()
        resized = abs(inv - self._flow_inv_scale) > 1e-6
        self._flow_inv_scale = inv
        finished = []
        for arrow in self._flow_arrows:
            if resized:
                arrow.set_metrics(_FLOW_ARM_PX * inv, _FLOW_PAD_PER_PX * inv)
            arrow.advance(_DELTA)
            if getattr(arrow, "_done", False):
                finished.append(arrow)
        # A chevron that reached the far end is consumed there. It is replaced
        # by a fresh one at the source so the flow keeps coming - removing it
        # without respawning would leave every wire dark after one traversal.
        for arrow in finished:
            if arrow.scene() is self:
                self.removeItem(arrow)
            self._flow_arrows.remove(arrow)
            spawn = _FlowArrow(arrow._segments, arrow._total_len, 0.0,
                               arrow._arm, arrow._pad)
            self.addItem(spawn)
            self._flow_arrows.append(spawn)

    def terminal_under(self, point: QPointF, radius: float = None):
        """The nearest wireable terminal to a scene point, or None.

        `radius` is in scene units and defaults to the zoom-independent floor, so a
        caller that has no view still behaves sensibly. `EditorView` passes
        `terminal_snap_radius(its scale)` - see `items_edge.terminal_snap_radius`
        for why the tolerance is defined in screen pixels.
        """
        from app.items_edge import terminal_at

        return terminal_at(self.symbols(), point, radius)

    def start_wire(self, symbol, terminal_name: str) -> None:
        """Begin a wire from a terminal. Cancels any wire already in progress."""
        if terminal_name in symbol.UNWIREABLE:
            return
        self._wire_start = (symbol, terminal_name)
        self.wire_preview_changed.emit(None, None)

    def cancel_wire(self) -> None:
        self._wire_start = None
        self.wire_preview_changed.emit(None, None)

    def symbol_position_changed(self, symbol: SymbolItem) -> None:
        """Drop fixed layout routes when an endpoint is manually moved."""
        for wire in self.wires():
            if wire.source is symbol or wire.target is symbol:
                wire.set_waypoints([])

    # --- the electrical model, read back ----------------------------------

    def to_circuit(self):
        """Build a designer `Circuit` from what is on the canvas.

        The bridge between the drawing and the model. Nodes come from the symbols,
        edges from the wires, and the one translation needed is the drawn terminal
        name -> the model's `t1`/`t2` handle, which `SymbolItem.model_handle` owns.
        """
        from core.designer.model import Circuit, CircuitEdge, CircuitNode, Position

        # Sorted by id, deliberately. `symbols()` returns scene items in Qt's
        # STACKING order, which changes when a canvas is rebuilt: `load_circuit`
        # adds items in model order but the overlays sit at their own depths, and
        # removing and re-adding (delete/undo, open) changes it again. A
        # `to_circuit()` that followed that order produced a script whose element
        # ORDER moved between two drawings that held identical data, so saving
        # and reopening a project changed the file byte for byte. The compiler
        # emits in list order, so the sort below is what makes the emitted script
        # a function of the drawing alone.
        #
        # `natural_key` so node10 follows node9 rather than node1: ids come from
        # the importer as `n1..n40`, and a plain string sort would put `n10`
        # between `n1` and `n2`.
        def natural_key(node_id: str):
            parts = []
            for chunk in str(node_id).replace("_", "0").split("0"):
                parts.append(chunk)
            # Mixed text/number ids cannot be compared uniformly; fall back to the
            # whole string, which is still deterministic.
            return tuple((0, int(p), "") if p.isdigit() else (1, 0, p) for p in parts)

        nodes, edges = [], []
        for symbol in sorted(self.symbols(), key=lambda s: natural_key(s.node_id)):
            position = symbol.pos()
            node_width = getattr(symbol, "bar_width", None)
            nodes.append(CircuitNode(
                id=symbol.node_id, type=symbol.kind,
                position=Position(x=position.x(), y=position.y()),
                width=node_width,
                height=(symbol.HEIGHT if node_width is not None else None),
                rotation=symbol.rotation(),
                params=dict(symbol.params)))
        for wire in sorted(self.wires(), key=lambda w: natural_key(w.edge_id)):
            edges.append(CircuitEdge(
                id=wire.edge_id, type=wire.edge_type,
                source=wire.source.node_id,
                sourceHandle=wire.source.model_handle(wire.source_terminal),
                target=wire.target.node_id,
                targetHandle=wire.target.model_handle(wire.target_terminal),
                # A line edge carries its own length and impedance. Without this the
                # compiler fell back to its defaults for every drawn line, so a
                # hand-built two-bus circuit could not reproduce the pre-registered
                # voltages at all - the numbers were unreachable from the canvas.
                params=dict(getattr(wire, "params", {}) or {}),
                waypoints=([Position(x=point.x(), y=point.y())
                            for point in wire.waypoints] or None)))
        circuit = Circuit(id="canvas", name="canvas", nodes=nodes, edges=edges)
        # What the canvas cannot show but the circuit needs; see CARRIED_FIELDS.
        if self._library is not None:
            for field in CARRIED_FIELDS:
                setattr(circuit, field, getattr(self._library, field))
        return circuit

    def forget_library(self) -> None:
        """Drop the circuit-level data an opened file brought with it.

        Called by `File > New`. A blank drawing has no conductor library, no
        unmodelled elements and no comments, and keeping the last opened feeder's
        would put them into the next drawing's script the moment a symbol was
        placed on it.
        """
        self._library = None

    def load_circuit(self, circuit, direction: str | None = None,
                     honour_file_positions: bool = True,
                     layout_mode: str | None = None,
                     from_project: bool = False) -> dict:
        """Replace the canvas with `circuit` - how a whole drawing arrives from outside.

        `File > Open` calls this and a future `Open Project` will too, so "a
        `Circuit` becomes a drawing" lives in exactly one place.

        Imported circuits use the selected layout mode. Auto schematic geometry
        comes from the Qt-free core adapter; validated file coordinates are kept.
        Saved projects bypass layout entirely. The canvas is replaced directly
        rather than through an undo command: the caller clears the undo stack,
        and an Open that could be undone back into the previous drawing would show
        a drawing nobody made.

        Returns what happened - counts, and every item the canvas could not
        represent, named - so the caller can put it in front of the user. Nothing
        is dropped quietly.
        """
        from app.items_edge import WireItem
        from core.designer.autolayout import autolayout

        layout_warnings: list[str] = []
        layout_result = None
        if from_project:
            placed = circuit.model_copy(deep=True)
            used_mode = "saved project positions"
        elif layout_mode is not None:
            from core.designer.schematic_adapter import (
                adapt_schematic,
                resolve_layout_mode,
            )

            used_mode, layout_warnings = resolve_layout_mode(circuit, layout_mode)
            if used_mode == "file":
                placed = autolayout(
                    circuit, direction=direction or "left-to-right", overwrite=False)
            else:
                orientation = "TB" if used_mode == "schematic-tb" else "LR"
                layout_result = adapt_schematic(circuit, orientation=orientation)
                placed = layout_result.circuit
                layout_warnings.extend(layout_result.warnings)
        else:
            placed = autolayout(circuit, direction=direction or "left-to-right",
                                overwrite=not honour_file_positions)
            used_mode = "legacy autolayout"
        self.schematic_symbols_visible = used_mode in ("schematic-tb", "schematic-lr")
        # Kept BEFORE the canvas is emptied: `to_circuit` reads it to rebuild the
        # circuit-level data the symbols cannot carry.
        self._library = circuit
        self.stop_flow_animation()
        self.cancel_wire()
        self.clearSelection()
        for wire in self.wires():
            self.remove_wire(wire)
        for item in self.symbols():
            self.remove_item(item)

        report: dict = {
            "symbols": 0,
            "wires": 0,
            "problems": [],
            "warnings": layout_warnings,
            "layout_mode": used_mode,
            "parallel": layout_result.layout.parallel if layout_result else [],
        }
        by_id = {}
        for node in placed.nodes:
            if node.position is None:
                report["problems"].append(
                    f"{node.id} ({node.type}) had no position and was not drawn")
                continue
            if node.type not in SYMBOLS:
                # A MEMBERSHIP check, not `except KeyError`. `create_symbol`
                # raises `KeyError` when the registry has no entry for a kind,
                # but it also raises `KeyError` from inside a symbol's own
                # constructor if a parameter it expects is missing - and the
                # catch-all reported that as "no shape for that kind yet", which
                # is a lie about the drawing and loses the real error. The
                # registry is the single source of truth for "is this kind
                # drawable", so it is what is asked.
                report["problems"].append(
                    f"{node.type} {node.params.get('name', node.id)} - no shape for "
                    "that kind yet, not drawn")
                continue
            item = self.create_symbol(node.type,
                                      QPointF(node.position.x, node.position.y),
                                      dict(node.params))
            if node.width is not None and hasattr(item, "set_layout_width"):
                item.set_layout_width(node.width)
            item.setRotation(node.rotation)
            # The file's own id, so a connection that names it still finds it.
            item.node_id = node.id
            self.add_item(item)
            by_id[node.id] = item
            report["symbols"] += 1

        for edge in placed.edges:
            source = by_id.get(edge.source)
            target = by_id.get(edge.target)
            if source is None or target is None:
                report["problems"].append(
                    f"connection {edge.id} ({edge.source} -> {edge.target}) - one end "
                    "is not on the canvas, not drawn")
                continue
            wire = WireItem(source, drawn_terminal(source, edge.sourceHandle),
                            target, drawn_terminal(target, edge.targetHandle),
                            edge_id=edge.id, edge_type=edge.type)
            wire.params = dict(edge.params)
            if edge.waypoints:
                wire.set_waypoints(
                    [QPointF(point.x, point.y) for point in edge.waypoints])
            self.add_wire(wire)
            report["wires"] += 1

        self.connectivity_changed()
        # The canvas changed shape; resize the scene rect to match (PHASE 1c).
        self.refresh_scene_rect()
        return report

    def bus_names(self) -> dict:
        """node id -> bus name, for every symbol with a named bus."""
        result = self.connectivity_result()
        return dict(result.node_buses) if result else {}

    def connectivity_changed(self) -> None:
        """Called after any wire is added or removed."""
        self.buses_changed.emit(self.bus_names())





































    def connectivity_result(self):
        """Bus names for the current drawing.

        Returns None *and records why* if the model rejects the drawing. The first
        version caught the exception and returned None, which produced an empty bus
        map with no explanation anywhere - a silent failure, the exact class of bug
        this step has already produced twice. `connectivity_error` carries the reason
        and the window puts it in the Message Log.
        """
        from core.designer.connectivity import synthesize

        try:
            return synthesize(self.to_circuit())
        except Exception as exc:
            # A half-finished connection must not take the editor down, but it must
            # say so. Step 13's validator is where model errors are meant to surface;
            # until then the Message Log is the only place a user would hear about it.
            self.connectivity_error = f"{type(exc).__name__}: {exc}"
            return None

    def connect_hints(self, scene_pos):
        """Blue dot positions for a pointer at `scene_pos`; [] when there are none.

        Two cases, in order:

        1. Near a symbol: one dot at each of its free terminals. "Near" is a
           RADIUS, not a hit test - see `SYMBOL_HINT_RADIUS`.
        2. Otherwise over a wire that still has a free end: ONE dot at the point on
           that wire nearest the pointer. Tapping a line is how you connect a second
           load to an existing feeder, so the dot slides along the line and shows
           exactly where a new connection will land.

        The second case is skipped for a wire with both ends used, which is the
        "already connected, do not offer me anything" rule.

        A symbol with no free terminals does NOT stop the search: the pointer may be
        over a fully wired symbol and over a usable wire at the same time, and
        returning early there would hide the wire dot behind an element that has
        nothing to offer.
        """
        near = self._nearest_symbol_with_free(scene_pos)
        if near is not None:
            free = sorted(near.free_terminals())
            return [near.mapToScene(near.terminal(name)) for name in free]
        for wire in self.wires():
            if not self._wire_has_free_end(wire):
                continue
            point = wire.nearest_point(scene_pos)
            if point is None:
                continue
            if self._on_a_wired_terminal(wire, point):
                # The pointer is on the wire's own end, which by definition is a
                # terminal that is already used. A dot there would invite the user to
                # connect something that is already connected, so this wire is
                # skipped and the next one gets a chance.
                continue
            return [point]
        return []

    def _nearest_symbol_with_free(self, scene_pos):
        """The nearest symbol within `SYMBOL_HINT_RADIUS` that has a free terminal.

        NEAREST wins rather than first-found, so two symbols in range give their
        dots to the one the pointer is actually closest to - the same rule
        `items_edge.terminal_at` uses for grabbing a terminal, and for the same
        reason: a search that returns whichever symbol it happened to reach first
        makes the dots jump between elements as the pointer moves along a row.

        Only symbols with somewhere to connect are considered. A symbol with every
        terminal wired is not a candidate at any distance, because offering its
        terminals would be offering a connection that cannot be made.

        The distance is to the symbol's bounding RECT in scene space, not to its
        centre: the symbols differ in size by an order of magnitude (a busbar is a
        long bar, a source is a circle), and a centre-based distance would make the
        halo around a big element far larger than around a small one.
        """
        best = None
        best_distance = SYMBOL_HINT_RADIUS
        for symbol in self.symbols():
            if not symbol.free_terminals():
                continue
            distance = _distance_to_rect(scene_pos, symbol.sceneBoundingRect())
            if distance <= best_distance:
                best = symbol
                best_distance = distance
        return best

    @staticmethod
    def _on_a_wired_terminal(wire, point, tolerance: float = 1.0) -> bool:
        """True if `point` is where this wire already meets one of its own ends."""
        for symbol, terminal in ((wire.source, wire.source_terminal),
                                 (wire.target, wire.target_terminal)):
            anchor = symbol.mapToScene(symbol.terminal(terminal))
            if (point - anchor).manhattanLength() <= tolerance:
                return True
        return False

    def _wire_has_free_end(self, wire) -> bool:
        """True when a wire could still take a new connection at one of its ends.

        The test is whether an END SYMBOL has a free terminal, not whether this
        particular wire used one. A busbar has three terminals and a wire landing on
        its right terminal leaves the tap free - and that free tap is exactly how a
        second load gets hung off an existing feeder, which is the case this dot
        exists for. Checking the wire's own terminals instead would mean the dot
        never appeared on a fully drawn circuit, which is every real one.
        """
        return bool(wire.source.free_terminals() or wire.target.free_terminals())

    def hover_readout(self, scene_pos):
        """(title, rows, anchor) for the pointer at `scene_pos`, or None.

        Solved data where we have it and drawn parameters where we do not. A bus shows
        its per-unit voltage only after a solve; before one it says so rather than
        showing a 1.0 that means nothing.
        """
        for symbol in self.symbols():
            if symbol.contains(symbol.mapFromScene(scene_pos)):
                return self._symbol_readout(symbol)
        for wire in self.wires():
            point = wire.nearest_point(scene_pos)
            if point is not None:
                return self._wire_readout(wire, point)
        return None

    def _symbol_readout(self, symbol):
        title = f"{symbol.kind}  {symbol.node_id}"
        rows = []
        voltages = self._bus_voltages()
        if symbol.kind == "busbar":
            pu = voltages.get(symbol.node_id)
            rows.append(f"Voltage   {pu:.4f} pu" if pu is not None
                        else "Voltage   not solved yet")
        # The terminal names, which are what a user is aiming at with a wire.
        free = symbol.free_terminals()
        rows.append("Terminals  " + (", ".join(symbol.terminal_names()) or "none"))
        if free:
            rows.append("Free       " + ", ".join(sorted(free)))
        rows.extend(self._param_rows(symbol.kind, symbol.params))
        return title, rows, symbol.scenePos() + symbol.boundingRect().topRight()

    def set_line_losses(self, losses: dict, id_to_dss: dict | None = None) -> None:
        """Store solved line losses for wire hover readouts."""
        self._line_losses = dict(losses or {})
        self._edge_id_to_dss = dict(id_to_dss or {})

    def _wire_readout(self, wire, point):
        title = "wire" if wire.edge_type == "wire" else "line"
        rows = ["A wire merges two buses." if wire.edge_type == "wire"
                else "A line between two buses.",
                f"{wire.source.node_id}.{wire.source_terminal}"
                f"  ->  {wire.target.node_id}.{wire.target_terminal}"]
        loss_entry = None
        if hasattr(self, "_line_losses") and self._line_losses:
            dss_name = getattr(self, "_edge_id_to_dss", {}).get(wire.edge_id)
            param_name = str(wire.params.get("name") or "").lower()
            if dss_name and dss_name in self._line_losses:
                loss_entry = self._line_losses[dss_name]
            elif param_name and f"line.{param_name}" in self._line_losses:
                loss_entry = self._line_losses[f"line.{param_name}"]
            elif param_name and param_name in self._line_losses:
                loss_entry = self._line_losses[param_name]
        if loss_entry:
            rows.append(f"Losses     {loss_entry['loss_kw']:.2f} kW / {loss_entry['loss_kvar']:.2f} kVAR")
        rows.extend(self._param_rows(None, wire.params))
        return title, rows, point + QPointF(8, -8)

    def _param_rows(self, kind, params, limit: int = 4):
        """Rows of real information, not just whatever happens to be set.

        Driven by the FIELD SCHEMA in app/properties.py rather than by the keys that
        happen to be in `params`. A freshly placed symbol has a nearly empty params
        dict, so listing its keys produced nothing and the card was a title with no
        body - which is what "it does not display anything except the name" was. The
        schema is the same list the properties dock edits, so the card and the dock can
        never disagree about which fields exist.
        """
        from app.properties import fields_for

        rows = []
        if kind is None:
            # A wire has no schema, so show whatever it carries.
            for key, value in list(params.items())[:limit]:
                rows.append(f"{key}   {value}")
            return rows
        for spec in fields_for(kind)[:limit]:
            value = params.get(spec.key, spec.default)
            if value is None:
                rows.append(f"{spec.label}   (not set)")
            else:
                unit = f" {spec.unit}" if spec.unit else ""
                shown = f"{value:g}" if isinstance(value, float) else str(value)
                rows.append(f"{spec.label}   {shown}{unit}")
        return rows

    def _bus_voltages(self) -> dict:
        """bus name -> the solved pu voltage, from the window's session."""
        getter = getattr(self, "voltage_lookup", None)
        return getter() if callable(getter) else {}

    def symbol_changed(self, symbol) -> None:
        """A symbol's parameters changed: re-derive the buses and refresh the script.

        Bus names and the compiled text are both downstream of the parameters, so a
        parameter edit has to re-run the same derivation a wire does. Emitting
        `buses_changed` is what makes an edit visible immediately in the bus labels.
        """
        symbol.update()
        self.connectivity_changed()
