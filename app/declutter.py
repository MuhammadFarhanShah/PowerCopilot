"""
app/declutter.py — Label/annotation placement helpers that avoid overlaps.

The diagram must never stack text on top of text, symbols or bus dots. Every
label goes through a :class:`LabelPlacer`, which keeps a registry of rectangles
that are already occupied and searches a list of candidate positions around the
anchor for the first one that does not collide. If every candidate collides, the
one with the smallest overlap is used (offset to the side) rather than the one
directly on top of whatever is already there.

All coordinates are scene units. Callers must pass rectangles that already
account for the current view scale (see ``CircuitScene.label_scale``), because
labels are painted at a fixed pixel size.
"""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF
from PySide6.QtGui import QFont, QFontMetricsF


DEFAULT_FONT_SIZE = 8


def text_rect(text: str, center: QPointF, font_size: int = DEFAULT_FONT_SIZE,
              padding: float = 2.0) -> QRectF:
    """Return the scene-space rectangle a label would occupy when centred.

    Text is painted with ``ItemIgnoresTransformations``, so its pixel size is
    constant; the caller scales the rectangle into scene units.
    """
    if not text:
        return QRectF()
    metrics = QFontMetricsF(QFont("DejaVu Sans", font_size))
    width = metrics.horizontalAdvance(text)
    height = metrics.height()
    return QRectF(center.x() - width / 2.0, center.y() - height / 2.0,
                  width, height).adjusted(-padding, -padding, padding, padding)


def _grow(rect: QRectF, amount: float) -> QRectF:
    return QRectF(rect.x() - amount, rect.y() - amount,
                  rect.width() + amount * 2, rect.height() + amount * 2)


class LabelPlacer:
    """Owns the occupied-space registry for one scene build."""

    def __init__(self, margin: float = 2.0):
        self._occupied: list[QRectF] = []
        self._margin = margin

    # -- registry ---------------------------------------------------------
    def reserve(self, rect: QRectF) -> QRectF:
        """Mark a rectangle (symbol bounds, marker, ...) as occupied."""
        if rect.isValid() and not rect.isEmpty():
            self._occupied.append(rect)
        return rect

    def reserve_all(self, rects) -> None:
        for rect in rects:
            if rect is not None:
                self.reserve(rect)

    @property
    def occupied(self) -> list[QRectF]:
        return list(self._occupied)

    def overlaps(self, rect: QRectF) -> bool:
        for other in self._occupied:
            if other.intersects(rect):
                return True
        return False

    def _overlap_area(self, rect: QRectF) -> float:
        total = 0.0
        for other in self._occupied:
            inter = other.intersected(rect)
            if not inter.isEmpty():
                total += inter.width() * inter.height()
        return total

    # -- placement --------------------------------------------------------
    def place(self, text: str, candidates, font_size: int = DEFAULT_FONT_SIZE,
              padding: float = 2.0) -> tuple[QPointF, QRectF]:
        """Pick the first collision-free candidate anchor for ``text``.

        Args:
            text: label text.
            candidates: iterable of anchor points, best first.
            font_size: label font size (pixels).
            padding: extra padding around the text rectangle.

        Returns:
            ``(anchor, rect)`` — the chosen anchor and its occupied rectangle.
        """
        points = [p for p in candidates if p is not None]
        if not points:
            point = QPointF(0.0, 0.0)
            rect = text_rect(text, point, font_size, padding)
            return point, self.reserve(rect)
        if not text:
            return points[0], QRectF()

        best_point = points[0]
        best_rect = text_rect(text, best_point, font_size, padding)
        best_cost = self._overlap_area(best_rect)

        for point in points[1:]:
            rect = text_rect(text, point, font_size, padding)
            cost = self._overlap_area(rect)
            if cost <= 0.0:
                return point, self.reserve(rect)
            if cost < best_cost:
                best_point, best_rect, best_cost = point, rect, cost

        return best_point, self.reserve(best_rect)


def radial_candidates(anchor: QPointF, distance: float, start_deg: float = -90.0,
                      count: int = 8) -> list[QPointF]:
    """Return candidate anchors evenly spread on a circle around ``anchor``."""
    import math

    points: list[QPointF] = []
    for i in range(count):
        angle = math.radians(start_deg + i * (360.0 / count))
        points.append(QPointF(anchor.x() + math.cos(angle) * distance,
                              anchor.y() + math.sin(angle) * distance))
    return points


def offset_candidates(anchor: QPointF, offsets) -> list[QPointF]:
    """Return candidate anchors from ``(dx, dy)`` offset pairs, in order."""
    return [QPointF(anchor.x() + dx, anchor.y() + dy) for dx, dy in offsets]


#: Standard offsets tried for short element labels attached to a symbol.
SYMBOL_LABEL_OFFSETS = (
    (0.0, -16.0), (16.0, 0.0), (0.0, 16.0), (-16.0, 0.0),
    (14.0, -14.0), (-14.0, -14.0), (14.0, 14.0), (-14.0, 14.0),
    (0.0, -26.0), (26.0, 0.0), (0.0, 26.0), (-26.0, 0.0),
)

#: Offsets tried for bus name labels (prefer beside the dot, never on top).
BUS_LABEL_OFFSETS = (
    (14.0, -8.0), (14.0, 8.0), (-14.0, -8.0), (-14.0, 8.0),
    (0.0, -18.0), (0.0, 18.0), (22.0, -14.0), (22.0, 14.0),
    (-22.0, -14.0), (-22.0, 14.0),
)

#: Perpendicular offsets tried for line mid-point labels.
LINE_LABEL_DISTANCES = (10.0, -10.0, 18.0, -18.0, 26.0, -26.0)
