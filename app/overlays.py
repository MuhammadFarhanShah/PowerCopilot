"""The results overlay - ROADMAP step 11.

When a solve finishes, every bus gets a small badge showing its results: the
voltage of every phase in per unit, its angle, the current in each conductor
and the connected load's power, coloured by whether the bus is outside the
limits.

**The limits are imported, never written here.** `V_VIOLATION_LOW` and
`V_VIOLATION_HIGH` come from `core/models.py`, which is the one place they are
defined. A literal in this file would be a second source of truth: someone would
change the model constant, the badge would keep colouring against the old number,
and the drawing would quietly disagree with every other part of the program.

**The badge's COLOUR comes from `Bus.voltage_pu_display`, not a number chosen
here.** The model already decides which of min/avg/max is the interesting
number for that bus, and re-deciding that here is how an overlay ends up
disagreeing with the engine about the same circuit. The badge's TEXT is the
per-phase values the model read, laid out in columns; the colour is the model's
verdict on the bus.
"""
from __future__ import annotations

from dataclasses import dataclass
import math

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QBrush, QColor, QFont, QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import (
    QGraphicsItem,
    QGraphicsItemGroup,
    QStyleOptionGraphicsItem,
    QApplication,
)

from core.models import V_VIOLATION_HIGH, V_VIOLATION_LOW

# The ONE colour set (R14).
from app import colors

#: How far above the busbar the badge sits, in scene units. 10, not the 14
#: the first version used: a badge is a readout, not a decoration, and the
#: closer it sits to the bus the more it reads as that bus's number.
BADGE_OFFSET = 10.0

#: How far a badge may be dragged from its bus, in scene units. A badge is a
#: readout that belongs to a bus, so it is draggable for layout but not free:
#: beyond this box it stops reading as that bus's number and starts hiding the
#: drawing behind it. 60 is "medium" - a couple of bus spacings on the
#: normalised IEEE-13 canvas, enough to clear a neighbouring badge without
#: wandering off the feeder.
BADGE_DRAG_RANGE = 60.0

#: The font the badge text is painted in. ONE place, because the box the
#: badge paints is measured from this font's metrics: a second font, or a
#: different size, would let the text outgrow the box that holds it.
BADGE_FONT = QFont("DejaVu Sans", 6)

#: The space between the text and the edge of the badge, in scene units.
BADGE_PADDING = 4.0

#: Colours, re-exported from `app/colors.py` - the ONE colour set (R14). The names
#: here are kept because `tests/test_overlays.py` and the results code already use
#: them; what moved is where the value is DEFINED, which is the whole point.
OK_BRUSH = colors.BADGE_OK_BRUSH
OK_TEXT = colors.BADGE_OK_TEXT
WARN_BRUSH = colors.BADGE_WARN_BRUSH
WARN_TEXT = colors.BADGE_WARN_TEXT
#: A badge whose number no longer describes the loaded circuit. Deliberately dull:
#: it must read as "look again" rather than as a result.
STALE_BRUSH = colors.BADGE_STALE_BRUSH
STALE_TEXT = colors.BADGE_STALE_TEXT
BAD_BRUSH = colors.BADGE_BAD_BRUSH
BAD_TEXT = colors.BADGE_BAD_TEXT


def level_for(pu: float) -> str:
    """`"low"`, `"high"` or `"ok"`, judged by the shared limits."""
    if pu < V_VIOLATION_LOW:
        return "low"
    if pu > V_VIOLATION_HIGH:
        return "high"
    return "ok"


@dataclass(frozen=True)
class Badge:
    """One bus's solved results, and where to put them.

    **The badge shows every phase, not one number.** A solved feeder is
    unbalanced by nature - the IEEE-13's bus 671 sits at 0.9828 / 1.0403 /
    0.9649 pu - and a single number per bus hid exactly that. One column per
    bus node, one row per quantity:

    - ``V pu``   the solved voltage of the node, in per unit.
    - ``ang``    its angle, in degrees.
    - ``I A``    the current in that conductor at the bus: the biggest current
      flowing through it, which at a bus the feeder passes through is the
      feeder current.
    - ``load A`` the current of the load sitting on the bus. Shown only when
      the bus has a load, because "0 A" where there is no load is not data.
    - ``kW`` / ``kvar`` the connected load's power in that phase.

    The values come from the model, one list per bus node; this class only
    lays them out.
    """

    bus: str
    pu: float
    level: str
    x: float
    y: float
    #: The symbol this badge belongs to, or None. The badge is made a CHILD of it, so
    #: dragging the bus drags the voltage with it. Placing it at fixed scene coordinates
    #: left the number behind on the canvas when its bus was moved, which reads as the
    #: solved result belonging to wherever the bus used to be.
    anchor: object = None
    kw: float = 0.0
    kvar: float = 0.0
    angle: float = 0.0
    #: The bus node each column belongs to, e.g. (1, 2, 3) or (2, 3).
    nodes: tuple = ()
    voltages_pu: tuple = ()
    angles_deg: tuple = ()
    bus_currents_a: tuple = ()
    load_currents_a: tuple = ()
    kw_per_phase: tuple = ()
    kvar_per_phase: tuple = ()

    @property
    def rows(self) -> list[tuple[str, tuple, str]]:
        """The badge's rows: (label, values, format) for each quantity."""
        rows = [
            ("V pu", self.voltages_pu, "{:.4f}"),
            ("ang", self.angles_deg, "{:+.1f}"),
            ("I A", self.bus_currents_a, "{:.1f}"),
        ]
        # The load rows are left out where the bus has no load: three rows of
        # zeros read as "measured and found nothing", which is not what an
        # empty bus is.
        if self.kw != 0.0 or self.kvar != 0.0:
            rows.append(("load A", self.load_currents_a, "{:.1f}"))
            rows.append(("kW", self.kw_per_phase, "{:.1f}"))
            rows.append(("kvar", self.kvar_per_phase, "{:.1f}"))
        return rows

    @property
    def text(self) -> str:
        """The badge's text: a row per quantity, a column per bus node."""
        rows = self.rows
        if not rows:
            return ""
        columns = max(len(values) for _, values, _ in rows)
        if not columns:
            # A bus the solver said nothing about. An empty badge, not rows of
            # zeros: zeros are a measurement, and there was no measurement.
            return ""
        columns = max(len(values) for _, values, _ in rows)
        label_width = max(len(label) for label, _, _ in rows)
        widths = [0] * columns
        for _, values, fmt in rows:
            for i, value in enumerate(values):
                widths[i] = max(widths[i], len(fmt.format(value)))

        lines = []
        if columns > 1 and len(self.nodes) == columns:
            # The node numbers, so a column can be read as the phase it is
            # rather than as "the second number". A bus with nodes 2 and 3
            # would otherwise look like a bus with phases 1 and 2.
            cells = "  ".join(f"n{node}".rjust(widths[i])
                              for i, node in enumerate(self.nodes))
            lines.append(" " * label_width + "  " + cells)
        for label, values, fmt in rows:
            cells = "  ".join(fmt.format(value).rjust(widths[i])
                              for i, value in enumerate(values))
            lines.append(label.ljust(label_width) + "  " + cells)
        return "\n".join(lines)


def badges_for(buses, positions) -> list[Badge]:
    """One badge per bus that has somewhere to go.

    `positions` maps a bus name to its symbol (the busbar item). A bus with no
    symbol is skipped rather than dropped at the origin, which would stack every
    unplaced bus in one spot and read as a drawing fault that is not there.

    The badge's x/y are in the ANCHOR's local coordinates, and the badge is parented to
    that anchor, so it travels with the bus when the bus is dragged.
    """
    out: list[Badge] = []
    for bus in buses:
        if bus.name not in positions:
            continue
        anchor = positions[bus.name]
        pu = float(bus.voltage_pu_display)
        out.append(Badge(bus=bus.name, pu=pu, level=level_for(pu),
                         x=0.0, y=float(-BADGE_OFFSET), anchor=anchor,
                         kw=float(getattr(bus, "kw", 0.0)),
                         kvar=float(getattr(bus, "kvar", 0.0)),
                         angle=float(getattr(bus, "voltage_angle_deg", 0.0)),
                         nodes=tuple(getattr(bus, "phase_nodes", ()) or ()),
                         voltages_pu=tuple(getattr(bus, "voltage_pu_per_phase", ()) or ()),
                         angles_deg=tuple(getattr(bus, "voltage_angle_per_phase", ()) or ()),
                         bus_currents_a=tuple(getattr(bus, "bus_current_mag_per_phase", ()) or ()),
                         load_currents_a=tuple(getattr(bus, "load_current_mag_per_phase", ()) or ()),
                         kw_per_phase=tuple(getattr(bus, "kw_per_phase", ()) or ()),
                         kvar_per_phase=tuple(getattr(bus, "kvar_per_phase", ()) or ())))
    return out


def polyline_midpoint(points: list[QPointF]) -> tuple[QPointF, QPointF]:
    """Return (midpoint, perp_normal) for the polyline in scene coordinates."""
    if not points:
        return QPointF(0.0, 0.0), QPointF(0.0, -1.0)
    if len(points) == 1:
        return QPointF(points[0]), QPointF(0.0, -1.0)
    segs = []
    total_len = 0.0
    for a, b in zip(points, points[1:]):
        dx = b.x() - a.x()
        dy = b.y() - a.y()
        seg_len = math.hypot(dx, dy)
        if seg_len >= 1e-6:
            segs.append((a, b, dx, dy, seg_len))
            total_len += seg_len
    if not segs or total_len < 1e-6:
        return QPointF(points[0]), QPointF(0.0, -1.0)
    target = total_len / 2.0
    accum = 0.0
    for a, b, dx, dy, seg_len in segs:
        if accum + seg_len >= target:
            frac = (target - accum) / seg_len
            mid = QPointF(a.x() + dx * frac, a.y() + dy * frac)
            perp = QPointF(-dy / seg_len, dx / seg_len)
            return mid, perp
        accum += seg_len
    last_a, last_b, last_dx, last_dy, last_len = segs[-1]
    return QPointF(last_b), QPointF(-last_dy / last_len, last_dx / last_len)


class LineLossBadge(QGraphicsItem):
    """Pill showing line losses in kW and kVAR along a conductor."""

    def __init__(self, text: str, pos: QPointF, wire: object = None) -> None:
        super().__init__()
        self._text = text
        self._wire = wire
        self.setPos(pos)
        self.setZValue(59)
        self.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
        self._stale = False
        from PySide6.QtGui import QFontMetrics
        font = QFont("DejaVu Sans", 6)
        fm = QFontMetrics(font)
        self._width = max(80.0, fm.horizontalAdvance(self._text) + 12.0)
        self._height = 18.0

    @property
    def text(self) -> str:
        return self._text

    def boundingRect(self) -> QRectF:  # noqa: N802
        return QRectF(-self._width / 2.0, -self._height / 2.0, self._width, self._height)

    def set_stale(self, stale: bool) -> None:
        self._stale = bool(stale)
        self.update()

    def paint(self, painter, option, widget=None) -> None:  # noqa: N802
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        bg = colors.BADGE_STALE_BRUSH if self._stale else colors.CARD_FILL
        text_color = colors.BADGE_STALE_TEXT if self._stale else colors.TEXT
        painter.setBrush(QBrush(bg))
        painter.setPen(QPen(colors.BADGE_BORDER, 0.8))
        painter.drawRoundedRect(self.boundingRect(), 3, 3)
        painter.setPen(QPen(text_color))
        painter.setFont(QFont("DejaVu Sans", 6))
        painter.drawText(
            self.boundingRect(),
            int(Qt.AlignmentFlag.AlignCenter),
            self._text,
        )


class HoverCard(QGraphicsItem):
    """A small readout that follows the pointer and STAYS until the pointer leaves.

    Deliberately not a QToolTip. A tooltip has a timeout and vanishes on its own, which
    is wrong for a value a user is reading while comparing two elements. This is a scene
    item, so it lives exactly as long as the pointer is over its subject.
    """

    #: Tall enough for a title plus five rows; the card sizes itself to what it holds.
    HEIGHT = 20.0 + 15.0 * 5

    def __init__(self) -> None:
        super().__init__()
        self.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
        self.setZValue(120)
        self._title = ""
        self._lines: list[str] = []
        self._width = 0.0
        self._height = 0.0

    def set_content(self, title: str, lines) -> None:
        self._title = title
        self._lines = [str(line) for line in lines]
        widest = max([len(title)] + [len(line) for line in self._lines], default=8)
        self._width = max(110.0, widest * 7.2 + 18.0)
        # Rows, not the full HEIGHT. An empty card must occupy nothing: with a fixed
        # height it still painted its rounded rectangle after being hidden, and a blank
        # white box sat on the canvas forever - the "the hover card never goes away"
        # report.
        self._height = 18.0 + 15.0 * len(self._lines) if self._lines else 0.0
        self.prepareGeometryChange()
        self.setVisible(bool(self._lines))
        self.update()

    def content(self) -> tuple:
        return self._title, list(self._lines)

    def boundingRect(self) -> QRectF:  # noqa: N802 - Qt naming
        return QRectF(0, 0, self._width, self._height)

    def paint(self, painter, option, widget=None) -> None:  # noqa: N802 - Qt naming
        # Nothing to say means nothing drawn. Belt and braces with the zero height
        # above: a hidden card must not paint a rounded rectangle either.
        if not self._lines:
            return
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setBrush(QBrush(colors.CARD_FILL))
        painter.setPen(QPen(colors.BADGE_BORDER, 1.0))
        painter.drawRoundedRect(self.boundingRect(), 4, 4)
        painter.setFont(QFont("DejaVu Sans", 7, QFont.Weight.DemiBold))
        painter.setPen(QPen(colors.TEXT))
        painter.drawText(QRectF(8, 3, self._width, 14),
                         Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                         self._title)
        painter.setFont(QFont("DejaVu Sans", 7))
        painter.setPen(QPen(colors.BADGE_SUBTEXT))
        for row, line in enumerate(self._lines[:5]):
            painter.drawText(
                QRectF(8, 18 + row * 15, self._width, 14),
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, line)


class HoverOverlay(QGraphicsItemGroup):
    """Holds the one hover card.

    Repopulated on every pointer move. It clears over bare canvas and when the pointer
    leaves the canvas, which is what makes the card last exactly as long as the pointer
    rests on its subject.
    """

    def __init__(self) -> None:
        super().__init__()
        self.setZValue(120)
        self._card = HoverCard()
        self.addToGroup(self._card)
        self._showing = False

    def show_for(self, title: str, lines, at) -> None:
        self._card.set_content(title, lines)
        self._card.setPos(at)
        self._showing = True
        self._card.update()

    def hide_card(self) -> None:
        self._showing = False
        self._card.set_content("", [])
        self._card.update()

    def is_showing(self) -> bool:
        return self._showing and bool(self._card.content()[1])


def extremes(badges):
    """The lowest and highest badge, each as (bus, pu). (None, None) if empty."""
    if not badges:
        return None, None
    low = min(badges, key=lambda b: b.pu)
    high = max(badges, key=lambda b: b.pu)
    return (low.bus, low.pu), (high.bus, high.pu)


class _BadgeItem(QGraphicsItem):
    """The painted rectangle and text for one bus.

    Compact on purpose: a solved feeder carries a badge per bus and the
    drawing is mostly badges. The first version was 180 x 40 at font 7, which
    covered a quarter of the IEEE-13 canvas; this is 150 wide at font 6, which
    still reads at the fit-to-window zoom an opened feeder starts at.

    The HEIGHT follows the text: the badge is a table now - a row per
    quantity, a column per phase - so a bus with no load is three rows high
    and a bus with a load is six. A fixed height would either clip the table
    or leave a tall empty box under a short one.

    **Draggable, but not free.** A badge is a readout that belongs to a bus,
    so the user may nudge it for layout; it is not a decoration to park
    wherever. `mouseMoveEvent` drags it and `mouseReleaseEvent` commits the
    offset, and both clamp to `BADGE_DRAG_RANGE` from the anchor - the badge
    stays inside a box around its bus rather than roaming the canvas.
    """

    #: The narrowest a badge is, in scene units. Wider than its text on
    #: purpose: the badges sit in a row along the feeder and a ragged edge
    #: reads as a mistake.
    WIDTH = 150.0
    #: The shortest a badge is, in scene units: one row of text plus padding.
    HEIGHT = 20.0

    def __init__(self, badge: Badge) -> None:
        super().__init__()
        self.badge = badge
        # Accept left-button presses so the badge is grabbable, but not the
        # other buttons - a middle-click on a badge should not start a wire.
        self.setAcceptedMouseButtons(Qt.MouseButton.LeftButton)
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsMovable, False)
        self.setZValue(60)
        #: The box the text is painted in, in scene units. Measured from the
        #: same font that paints it, so the text can never be clipped.
        self._width, self._height = self._measure(badge.text)
        #: True while the pointer is down on this badge; the offset is only
        #: committed on release, so a cancelled drag leaves nothing behind.
        self._dragging = False
        self._drag_start: QPointF | None = None
        self._drag_offset: QPointF = QPointF(0.0, 0.0)
        #: True when the engine has moved on since this number was read (an AI
        #: tool changed it). The number is still shown - deleting it would hide
        #: what the last solve actually found - but greyed, so it cannot be read
        #: as the current answer.
        self._stale = False

    @staticmethod
    def _measure(text: str) -> tuple[float, float]:
        """The size of the box that holds `text`, in scene units."""
        metrics = QFontMetrics(BADGE_FONT)
        lines = text.split("\n") if text else [""]
        width = max((metrics.horizontalAdvance(line) for line in lines), default=0)
        height = metrics.height() * len(lines)
        return (max(_BadgeItem.WIDTH, width + 2 * BADGE_PADDING),
                max(_BadgeItem.HEIGHT, height + 2 * BADGE_PADDING))

    def committed_offset(self) -> QPointF:
        """The badge's offset from its bus, in the anchor's frame (0, 0 by default)."""
        return QPointF(self._drag_offset)

    def set_committed_offset(self, offset: QPointF) -> None:
        """Restore a previously committed offset (a solve re-lays badges out)."""
        self._drag_offset = QPointF(offset)
        self.setPos(self._drag_offset)

    def mousePressEvent(self, event) -> None:  # noqa: N802 - Qt naming
        # Only a left button starts a drag; anything else falls through to the
        # view, which is what wires and symbols want.
        if event.button() != Qt.MouseButton.LeftButton:
            super().mousePressEvent(event)
            return
        self._dragging = True
        # The grab point in the BADGE's own local frame. Everything else in
        # the drag is measured in that frame, because `setPos` is relative to
        # the anchor and the clamp is a box around the bus - mixing the two
        # frames is how a drag drifts off the screen.
        self._drag_start = self.mapFromScene(event.scenePos())
        event.accept()

    def mouseMoveEvent(self, event) -> None:  # noqa: N802 - Qt naming
        if not self._dragging or self._drag_start is None:
            super().mouseMoveEvent(event)
            return
        # The badge's new offset, clamped to the box around its bus.
        delta = self.mapFromScene(event.scenePos()) - self._drag_start
        raw = self._drag_offset + delta
        clamped = self._clamp(raw)
        self.setPos(clamped)
        event.accept()

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802 - Qt naming
        if not self._dragging:
            super().mouseReleaseEvent(event)
            return
        self._dragging = False
        self._drag_start = None
        # Commit the clamped position so the next solve rebuilds from here.
        self._drag_offset = QPointF(self.pos())
        event.accept()

    def _clamp(self, offset: QPointF) -> QPointF:
        """Keep the badge inside `BADGE_DRAG_RANGE` of its anchor, inclusive."""
        r = BADGE_DRAG_RANGE
        x = max(-r, min(r, offset.x()))
        y = max(-r, min(r, offset.y()))
        return QPointF(x, y)

    def set_stale(self, stale: bool) -> None:
        self._stale = bool(stale)
        self.update()

    def boundingRect(self) -> QRectF:  # noqa: N802 - Qt naming
        return QRectF(0, 0, self._width, self._height)

    def paint(self, painter, option, widget=None) -> None:  # noqa: N802 - Qt naming
        option = QStyleOptionGraphicsItem(option)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self.badge.level == "ok":
            brush, text = OK_BRUSH, OK_TEXT
        elif self.badge.level == "low":
            brush, text = BAD_BRUSH, BAD_TEXT
        else:
            brush, text = WARN_BRUSH, WARN_TEXT
        if self._stale:
            # Grey on grey: still readable, no longer claiming to be current.
            brush, text = STALE_BRUSH, STALE_TEXT
        painter.setBrush(QBrush(brush))
        painter.setPen(QPen(colors.BADGE_BORDER, 0.8))
        painter.drawRoundedRect(self.boundingRect(), 3, 3)
        painter.setPen(QPen(text))
        painter.setFont(BADGE_FONT)
        # PySide6 on this machine has neither Qt.AlignmentFlag.TextWordWrap nor
        # Qt.TextWrapMode.WordWrap (both are absent from Qt here). The badge text
        # already carries explicit \n line breaks, so plain AlignCenter is enough
        # and keeps drawText from crashing the QPainter on every solve.
        painter.drawText(
            self.boundingRect(),
            int(Qt.AlignmentFlag.AlignCenter),
            self.badge.text,
        )


class VoltageOverlay(QGraphicsItemGroup):
    """Every bus's voltage badge, as one group that can be replaced or cleared."""

    def __init__(self) -> None:
        super().__init__()
        self.setZValue(60)
        self._badges: list[Badge] = []
        #: Every painted badge item, wherever it is parented. Needed because an
        #: anchored badge is a child of its busbar, not of this group.
        self._items: list = []
        #: True when the badges describe an engine state that is no longer the one
        #: loaded (an AI tool changed it). Reset by the next `set_badges`.
        self._stale = False
        #: bus name -> the offset (in the anchor's frame) the user last dragged
        #: it to. Kept across solves so a re-layout honours a drag instead of
        #: snapping the badge back to its default spot.
        self._committed: dict[str, QPointF] = {}
        self._line_badges: list[LineLossBadge] = []

    def committed_offsets(self) -> dict[str, QPointF]:
        """bus name -> drag offset, for the editor to persist across solves."""
        return dict(self._committed)

    def badges(self) -> list[Badge]:
        return list(self._badges)

    def badge_items(self) -> list:
        """The painted badge items, in the order they were set."""
        return list(self._items)

    def line_loss_badges(self) -> list[LineLossBadge]:
        """The line loss badges on conductors."""
        return list(self._line_badges)

    def set_line_loss_badges(self, badges) -> None:
        """Replace the current line loss badges."""
        for item in self._line_badges:
            item.setParentItem(None)
            if item.scene():
                item.scene().removeItem(item)
        self._line_badges = list(badges)
        for item in self._line_badges:
            self.addToGroup(item)

    def set_badges(self, badges) -> None:
        self.clear_badges()
        # A fresh set of badges always describes the current engine, so whatever
        # made the previous set stale is over (see `set_stale`).
        self._stale = False
        self._badges = list(badges)
        for badge in self._badges:
            item = _BadgeItem(badge)
            if isinstance(badge.anchor, QGraphicsItem):
                # Parented to its busbar, NOT added to this group: an item has one
                # parent, and `addToGroup` would re-parent it straight back here and the
                # badge would stop travelling with its bus. The overlay therefore tracks
                # its own items in `_items` instead of relying on childItems().
                item.setParentItem(badge.anchor)
            else:
                # `addToGroup`, not `addItem`: QGraphicsItemGroup has no addItem.
                self.addToGroup(item)
            # The badge is placed in its ANCHOR's local frame, so (0, -OFFSET) sits
            # above the bus and travels with it. A previously committed drag offset
            # is restored so a re-layout honours it instead of snapping back.
            offset = self._committed.get(badge.bus)
            if offset is not None:
                item.set_committed_offset(QPointF(offset))
            else:
                item.setPos(badge.x, badge.y)
            self._items.append(item)

    def clear_badges(self) -> None:
        """Detach every badge, wherever it happens to be parented.

        Tracked in `_items` rather than found via `childItems()`, because an anchored
        badge belongs to its busbar and is not a child of this group - `childItems()`
        alone would leave it on the canvas forever.

        Committed drag offsets are KEPT: a recompile re-lays the drawing and the
        badges are rebuilt from `_committed`, so a drag survives a recompile
        rather than being silently dropped.
        """
        for item in self._items:
            # Capture the offset before detaching, so a recompile honours it.
            bus = getattr(item.badge, "bus", None)
            if bus is not None:
                self._committed[bus] = QPointF(item.committed_offset())
            item.setParentItem(None)
        self._items.clear()
        self._badges = []
        for item in self._line_badges:
            item.setParentItem(None)
            if item.scene():
                item.scene().removeItem(item)
        self._line_badges.clear()

    def set_stale(self, stale: bool) -> None:
        """Mark every badge as no longer describing the current engine.

        Used when an AI tool changes the engine (`mitigate_overvoltage` moves taps
        and switches a shunt in). The numbers on screen are then from a circuit
        that is no longer the one loaded, and reading them as current is exactly
        the mistake this prevents. Badges are greyed out, and the next real solve
        calls `set_badges`, which resets the flag - so a stale badge cannot outlive
        the solve that replaces it.
        """
        self._stale = bool(stale)
        for item in self._items:
            item.set_stale(self._stale)
        for item in self._line_badges:
            item.set_stale(self._stale)
        self.update()


#: The blue used for the hover dots. One colour, shared by the terminal dots and the
#: dot that slides along a free wire, so "this is a place you can connect" looks the
#: same wherever it appears. From the ONE colour set (R14).
CONNECT_BLUE = QColor(colors.CONNECT)


class ConnectDot(QGraphicsItem):
    """One small filled circle marking a place a connection can start or land."""

    RADIUS = 5.0

    def __init__(self) -> None:
        super().__init__()
        # No mouse events: a dot that could be clicked would steal the click the user
        # is aiming at the symbol behind it.
        self.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
        self.setZValue(80)

    def boundingRect(self) -> QRectF:  # noqa: N802 - Qt naming
        r = self.RADIUS + 2.0
        return QRectF(-r, -r, 2 * r, 2 * r)

    def paint(self, painter, option, widget=None) -> None:  # noqa: N802 - Qt naming
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(colors.CANVAS, 1.0))
        painter.setBrush(QBrush(CONNECT_BLUE))
        painter.drawEllipse(QPointF(0, 0), self.RADIUS, self.RADIUS)


class ConnectHintOverlay(QGraphicsItemGroup):
    """The blue dots: free terminals of a hovered symbol, or a point on a free wire.

    Empty by default and repopulated on every mouse move, so it costs nothing when
    the pointer is over bare canvas.
    """

    def __init__(self) -> None:
        super().__init__()
        self.setZValue(80)
        self._dots: list[QPointF] = []

    def dots(self) -> list[QPointF]:
        return list(self._dots)

    def set_points(self, points) -> None:
        for child in self.childItems():
            child.setParentItem(None)
        self._dots = [QPointF(p) for p in points]
        for point in self._dots:
            dot = ConnectDot()
            dot.setPos(point)
            self.addToGroup(dot)

    def clear_dots(self) -> None:
        self.set_points([])


# ---------------------------------------------------------------------------
# AI placement highlight — a pulsing red ring drawn around every element the
# AI has just added to the drawing.  One ring per symbol, parented to it so
# it travels when the user drags the element.  Cleared automatically when the
# window rebuilds its drawing (e.g. on the next Compile).
# ---------------------------------------------------------------------------

_AI_RING_COLOR = QColor(220, 50, 50)        # red
_AI_RING_RADIUS_BASE = 48.0                 # scene units
_AI_RING_STROKE = 3.5
_AI_PULSE_STEPS = 30                        # frames per half-cycle
_AI_PULSE_INTERVAL_MS = 50                  # ms per frame  (~20 fps)


class AIPlacementRing(QGraphicsItem):
    """An animated red ring drawn around a newly AI-placed symbol.

    Created by `AIPlacementOverlay.mark` and parented to the target symbol
    so it moves when the symbol is dragged.  The ring pulses gently between
    RADIUS_BASE and RADIUS_BASE+8 to attract the user's eye without being
    distracting after the first look.
    """

    RADIUS_BASE = _AI_RING_RADIUS_BASE
    RADIUS_EXTRA = 10.0     # how far it pulses beyond the base

    def __init__(self, parent: QGraphicsItem) -> None:
        super().__init__(parent)
        self.setZValue(90)
        # Non-interactive — clicking the ring must hit the symbol behind it.
        self.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
        self._phase = 0  # 0..2*PULSE_STEPS-1
        self._timer = QTimer()
        self._timer.setInterval(_AI_PULSE_INTERVAL_MS)
        self._timer.timeout.connect(self._tick)
        self._timer.start()

    def _tick(self) -> None:
        self._phase = (self._phase + 1) % (_AI_PULSE_STEPS * 2)
        self.update()

    def _radius(self) -> float:
        # Smooth sine pulse: 0→peak→0
        t = self._phase / (_AI_PULSE_STEPS * 2)  # 0..1
        return self.RADIUS_BASE + self.RADIUS_EXTRA * math.sin(math.pi * t)

    def boundingRect(self) -> QRectF:  # noqa: N802
        r = self.RADIUS_BASE + self.RADIUS_EXTRA + _AI_RING_STROKE + 2.0
        return QRectF(-r, -r, 2 * r, 2 * r)

    def paint(self, painter: QPainter, option, widget=None) -> None:  # noqa: N802
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = self._radius()
        alpha = int(180 + 60 * math.sin(math.pi * self._phase / (_AI_PULSE_STEPS * 2)))
        color = QColor(_AI_RING_COLOR)
        color.setAlpha(alpha)
        pen = QPen(color, _AI_RING_STROKE)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawEllipse(QPointF(0, 0), r, r)

    def stop(self) -> None:
        """Stop animation and detach.  Call before removing from scene."""
        self._timer.stop()


class AIPlacementOverlay:
    """Tracks every `AIPlacementRing` the window has added so they can all be
    removed at once when the drawing changes.

    Not a QGraphicsItem itself: the rings are children of their target symbols,
    so they live and die with those symbols rather than needing a separate group
    that the scene would have to manage.
    """

    def __init__(self) -> None:
        self._rings: list[AIPlacementRing] = []

    def mark(self, symbol: QGraphicsItem) -> AIPlacementRing:
        """Attach a new ring to `symbol` and track it."""
        ring = AIPlacementRing(symbol)
        self._rings.append(ring)
        return ring

    def clear(self) -> None:
        """Remove every ring from the scene and stop its timer."""
        for ring in self._rings:
            ring.stop()
            parent = ring.parentItem()
            ring.setParentItem(None)
            if ring.scene():
                ring.scene().removeItem(ring)
        self._rings.clear()

    def ring_count(self) -> int:
        return len(self._rings)
