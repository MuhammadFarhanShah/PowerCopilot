"""Wires between terminals - ROADMAP step 9.

A `WireItem` draws one connection. It owns no electrical meaning of its own: whether
two terminals are the same bus is decided by `core/designer/connectivity.py`, which
already has the union-find and the naming rules. This file is only the drawing.

**Routing is orthogonal, not straight.** A one-line diagram is read by following lines
with the eye, and a straight line between two terminals at different heights crosses
whatever is between them. An L-shaped route - out from the terminal, then along, then
in - keeps wires readable and, more practically, keeps the *hit area* of a wire from
covering a neighbouring symbol's terminal. Straight-to-diagonal is used when the two
terminals are already level, because an L there would be a pointless jog.

**The endpoints are references, not copies.** A wire holds the two `SymbolItem`s and
the drawn terminal names, and asks them for their positions. That is what makes a
wire follow a symbol when it is dragged in step 8's editor, instead of being left
behind pointing at where the symbol used to be - the single most annoying failure a
diagram editor can have.
"""
from __future__ import annotations

from PySide6.QtCore import QLineF, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QGraphicsItem

# The ONE colour set (R14) and the ONE stroke width (R4).
from app import colors

#: The smallest terminal grab radius, in scene units, at any zoom. 14 is about one
#: and a half grid steps: below that, aiming at a terminal needs pixel precision.
#: This is the FLOOR, not the working radius - see `terminal_snap_radius`.
TERMINAL_GRAB_RADIUS = 14.0

#: How close a click must be to a terminal to count as hitting it, in SCREEN
#: pixels, and the reason the two constants above are not the same number.
#:
#: "Near" is something the eye judges on the screen, so the tolerance is measured
#: there and converted into scene units per zoom level. A fixed scene radius stops
#: being a proximity test the moment the user zooms out: 14 units is 14 px at 100%
#: but under 4 px at 25%, which is exactly the "I have to click the terminal
#: exactly" behaviour a proximity tolerance exists to remove.
#:
#: 24 px is a shade under a fingertip of slack - the pointer lands beside the
#: terminal and still connects - while staying well inside the gap between two
#: terminals of the same element, so nearest-wins still has an unambiguous answer.
TERMINAL_SNAP_PIXELS = 24.0

# The ONE colour set (R14). Wires draw in `CIRCUIT` like every symbol, so the
# circuit reads as one drawing; a selected wire takes `ACCENT`, the same accent as
# a selected symbol, so "what is selected" looks identical wherever it is.
WIRE_COLOR = QColor(colors.CIRCUIT)
WIRE_PENDING_COLOR = QColor(colors.WIRE_PENDING)


def terminal_snap_radius(scale: float = 1.0) -> float:
    """The terminal grab radius in scene units for a view scaled by `scale`.

    One function because three places need the same answer - the click test, the
    test that stops a press becoming a pan, and the wire preview - and three
    places answering it differently is how a preview stops matching what a click
    actually does. `TERMINAL_GRAB_RADIUS` is the floor, so zooming IN never
    collapses the radius below a grid-and-a-half and neighbouring terminals stay
    distinguishable.
    """
    return max(TERMINAL_GRAB_RADIUS, TERMINAL_SNAP_PIXELS / (scale or 1.0))


def route(start: QPointF, end: QPointF) -> list[QPointF]:
    """An orthogonal route from `start` to `end`.

    Level endpoints get a straight line. Otherwise an L: leave `start` vertically,
    turn at the end's height, and arrive horizontally - so the wire always meets a
    terminal from the side, which is how a one-line diagram reads.
    """
    if abs(start.y() - end.y()) < 1e-6:
        return [start, end]
    return [start, QPointF(start.x(), end.y()), end]


class WireItem(QGraphicsItem):
    """One wire between two symbol terminals."""

    def __init__(self, source, source_terminal: str, target, target_terminal: str,
                 edge_id: str = "", edge_type: str = "wire", parent=None):
        super().__init__(parent)
        self.source = source
        self.source_terminal = source_terminal
        self.target = target
        self.target_terminal = target_terminal
        self.edge_id = edge_id or f"e_{id(self):x}"
        self.edge_type = edge_type
        self.pending = False
        # Electrical parameters for a LINE edge: length, units, r1/x1/r0/x0. A plain
        # wire has none and keeps this empty, which is correct - a wire merges buses
        # and contributes no impedance.
        self.params: dict = {}
        self.waypoints: list[QPointF] = []
        # A wire must not steal clicks from the symbols at its ends, or selecting a
        # transformer to edit it becomes a game of hitting the exact line.
        self.setZValue(-1)
        self.setFlag(self.GraphicsItemFlag.ItemIsSelectable, True)
        self.update()

    @property
    def kind(self) -> str:
        """Return the element kind for undo/export purposes."""
        return "line" if self.edge_type == "line" else "wire"

    def route_points(self) -> list:
        """The polyline this wire is drawn as, in scene coordinates.

        The same points `paint` uses, so the hover dot can never sit somewhere the
        wire is not actually drawn.
        """
        return self.points()

    def nearest_point(self, scene_point, tolerance: float = 24.0):
        """The point on this wire's route closest to `scene_point`, or None.

        None when the pointer is further than `tolerance` (24 units) from every segment, so
        hovering near - but not on - a line does not light a dot up. Segments are
        measured rather than just the vertices: a routed wire is mostly long straight
        runs, and a dot that only snapped to corners would jump along it.
        """
        from PySide6.QtCore import QLineF

        points = self.route_points()
        best = None
        best_distance = tolerance
        for a, b in zip(points, points[1:]):
            candidate = _closest_on_segment(a, b, scene_point)
            distance = QLineF(candidate, scene_point).length()
            if distance <= best_distance:
                best_distance = distance
                best = candidate
        return best

    # --- geometry ----------------------------------------------------------

    def _ends(self) -> tuple[QPointF, QPointF]:
        return (self.source.mapToScene(self.source.terminal(self.source_terminal)),
                self.target.mapToScene(self.target.terminal(self.target_terminal)))

    def points(self) -> list[QPointF]:
        start, end = self._ends()
        if self.waypoints:
            return [start, *self.waypoints, end]
        return route(start, end)

    def set_waypoints(self, points) -> None:
        """Set cosmetic scene-coordinate routing points without changing connectivity."""
        updated = [QPointF(point) for point in points]
        if updated == self.waypoints:
            return
        self.prepareGeometryChange()
        self.waypoints = updated
        self.update()

    def boundingRect(self) -> QRectF:  # noqa: N802 - Qt naming
        points = self.points()
        xs = [point.x() for point in points]
        ys = [point.y() for point in points]
        rect = QRectF(min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys))
        # 6 units was sized for a 2.0-unit SCENE pen at 100% zoom. The pen is now
        # cosmetic and 1.8 SCREEN px, so at 10% zoom it covers 18 scene units and a
        # 6-unit pad would let Qt clip the stroke off at the wire's own edge. 20 is
        # the 10%-zoom requirement; the pad is invisible, a clipped wire is not.
        return rect.normalized().adjusted(-20, -20, 20, 20)

    def shape(self) -> QPainterPath:  # noqa: N802 - Qt naming
        """A clickable band along the route: 16 scene units wide, enough to
        double-click reliably at 25% zoom (4 px) without bleeding into a
        neighbouring terminal."""
        path = QPainterPath()
        points = self.points()
        for a, b in zip(points, points[1:]):
            band = QPainterPath()
            band.addPolygon(_thick_segment(a, b, 6.5))
            path = path.united(band)
        return path

    def paint(self, painter: QPainter, option, widget=None) -> None:
        # Cosmetic (U6 item 4): `STROKE_PX` is SCREEN pixels at every zoom, so a
        # wire stays 1.8 px at 10% zoom instead of collapsing to 0.2 px of grey.
        # The chunk's floor is 1.6; `colors.circuit_pen` owns that number.
        pen = colors.circuit_pen(
            colors.WIRE_PENDING if self.pending else colors.CIRCUIT)
        if option is not None and option.state & option.state.__class__.State_Selected:
            pen.setColor(colors.ACCENT)
        painter.setPen(pen)
        painter.setBrush(Qt.NoBrush)
        for a, b in zip(self.points(), self.points()[1:]):
            painter.drawLine(QLineF(a, b))


def _closest_on_segment(a, b, point) -> QPointF:
    """The point on segment a-b nearest to `point`.

    A plain projection clamped to the segment ends, so a pointer beyond an end gets
    that end rather than a point off in space - a dot that slid past the end of a wire
    would offer a connection where there is none.
    """
    dx = b.x() - a.x()
    dy = b.y() - a.y()
    length_squared = dx * dx + dy * dy
    if length_squared == 0:
        return QPointF(a)
    t = ((point.x() - a.x()) * dx + (point.y() - a.y()) * dy) / length_squared
    t = max(0.0, min(1.0, t))
    return QPointF(a.x() + t * dx, a.y() + t * dy)


def _thick_segment(a: QPointF, b: QPointF, half_width: float) -> list[QPointF]:
    """The four corners of a thick line segment, as a quad."""
    dx, dy = b.x() - a.x(), b.y() - a.y()
    length = (dx * dx + dy * dy) ** 0.5 or 1.0
    nx, ny = -dy / length * half_width, dx / length * half_width
    return [QPointF(a.x() + nx, a.y() + ny), QPointF(b.x() + nx, b.y() + ny),
            QPointF(b.x() - nx, b.y() - ny), QPointF(a.x() - nx, a.y() - ny)]


def terminal_at(symbols, point: QPointF, radius: float = None):
    """The nearest wireable terminal to a scene point, or None.

    Nearest-wins rather than first-found, so a click between two terminals snaps to
    the closer one instead of whichever the search happened to reach first.

    `radius` defaults to `TERMINAL_GRAB_RADIUS` so a caller with no view in hand
    still gets the floor; the view passes `terminal_snap_radius(its scale)` so the
    tolerance is the same number of pixels whatever the zoom.

    **An exact tie is broken towards the FREE terminal**, never towards a used one.
    A busbar's terminals are all the same electrical node, so choosing between two
    of them is arbitrary either way - but the blue dots are only ever drawn on free
    terminals (`free_terminals`), so landing on a used one when both were equally
    close would show the user a connection the dots never offered. Free is a
    TIE-BREAK and deliberately not an override of distance: if it outranked
    distance, a click on a fully wired bar would reach across and grab a
    NEIGHBOURING element's terminal, which is a far worse surprise than reusing an
    end of the bar the user actually clicked.
    """
    if radius is None:
        radius = TERMINAL_GRAB_RADIUS
    best = None
    best_distance = radius
    best_wired = True
    for symbol in symbols:
        free = symbol.free_terminals()
        for name, local in symbol.terminals().items():
            if name in symbol.UNWIREABLE:
                continue
            world = symbol.mapToScene(local)
            distance = QLineF(world, point).length()
            if distance > radius:
                continue
            wired = name not in free
            # Strictly nearer wins; equal distance is decided once, by free-ness,
            # so the result never depends on the order the scene happens to list
            # its symbols in.
            if (best is None or distance < best_distance - 1e-9
                    or (abs(distance - best_distance) <= 1e-9 and wired < best_wired)):
                best = (symbol, name, world)
                best_distance = distance
                best_wired = wired
    return best
