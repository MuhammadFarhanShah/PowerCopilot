"""
app/diagram_view.py — QGraphicsView/Scene for circuit diagram.

Fixes applied:
- Scale normalization: coordinates normalized into scene space (largest extent = 1000 units)
- Y-axis flip: north/up = up (negate original Y)
- Screen-pixel drawing: ItemIgnoresTransformations + cosmetic pens
- Tight hit-testing: custom shape() for every symbol
- Transformator at midpoint, RegControls attached to transformers
- Loads fan out on short stems with phase letters
- Right-click context menu (no Qt.TransformMode crash)
- Line labels with units, hover tooltips
- Persistent hover tooltips (stay visible while hovering)
"""
from __future__ import annotations

import math
from PySide6.QtCore import Qt, Signal, QPointF, QRectF, QPoint, QRect, QLineF, QTimer
from PySide6.QtGui import (
    QPainter, QPen, QColor, QBrush, QFont, QFontMetrics,
    QTransform, QPainterPath, QAction, QPalette,
)
from PySide6.QtWidgets import (
    QGraphicsView, QGraphicsScene, QGraphicsItem, QGraphicsLineItem,
    QMenu, QGraphicsPathItem, QGraphicsTextItem, QLabel,
)

from core.models import CircuitData, ElementInfo, BusInfo, V_VIOLATION_LOW, V_VIOLATION_HIGH
from core.units import get_length_unit_name, length_to_meters, LENGTH_UNITS

from app import theme as theme_mod
from app.declutter import (
    BUS_LABEL_OFFSETS, SYMBOL_LABEL_OFFSETS,
    LabelPlacer, offset_candidates, text_rect,
)


SCREEN_R = 8
SCREEN_LABEL_OFFSET_Y = -14
SCREEN_FONT_SIZE = 7
LABEL_FONT_SIZE = 7

#: Classes drawn as a polygon in the diagram (their node for the auto-layout).
NETWORK_CLASSES = ("Line", "Transformer", "Reactor")


class _PersistentTooltip(QLabel):
    """A tooltip that stays visible while the cursor is over the item.

    Uses the application's light appearance: black text on an opaque white
    box with a grey border. The background must be painted opaque, otherwise
    the black-on-white theme would leave the text invisible.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowFlags(Qt.ToolTip | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.setAutoFillBackground(True)
        palette = self.palette()
        palette.setColor(QPalette.ColorRole.Window, QColor("#ffffff"))
        palette.setColor(QPalette.ColorRole.WindowText, QColor("#000000"))
        palette.setColor(QPalette.ColorRole.Base, QColor("#ffffff"))
        palette.setColor(QPalette.ColorRole.Text, QColor("#000000"))
        palette.setColor(QPalette.ColorRole.ToolTipBase, QColor("#ffffff"))
        palette.setColor(QPalette.ColorRole.ToolTipText, QColor("#000000"))
        self.setPalette(palette)
        self.setStyleSheet("""
            QLabel {
                background-color: #ffffff;
                color: #000000;
                border: 1px solid #808080;
                border-radius: 4px;
                padding: 4px 8px;
                font-family: 'DejaVu Sans', 'Segoe UI', sans-serif;
                font-size: 11pt;
            }
        """)
        self.setAlignment(Qt.AlignLeft | Qt.AlignTop)
        self.setWordWrap(True)
        self.setMinimumWidth(200)
        self.setMaximumWidth(400)
        self.hide()

    def show_at(self, pos: QPoint, text: str):
        """Show tooltip at global screen position."""
        self.setText(text)
        self.adjustSize()
        # Position slightly offset from cursor
        self.move(pos + QPoint(15, 15))
        self.show()
        self.raise_()

    def hide_tooltip(self):
        self.hide()


# Single global tooltip instance, created lazily on first hover.
# A QWidget must never be constructed at import time: importing this module
# happens before QApplication exists, and Qt aborts the process when a widget
# is built without an application instance.
_PERSISTENT_TOOLTIP: _PersistentTooltip | None = None


def persistent_tooltip() -> _PersistentTooltip | None:
    """Return the shared tooltip widget, creating it on first use."""
    global _PERSISTENT_TOOLTIP
    if _PERSISTENT_TOOLTIP is None:
        from PySide6.QtWidgets import QApplication
        if QApplication.instance() is None:
            return None
        _PERSISTENT_TOOLTIP = _PersistentTooltip()
    return _PERSISTENT_TOOLTIP


def _show_persistent_tooltip(pos: QPoint, text: str):
    tip = persistent_tooltip()
    if tip is not None:
        tip.show_at(pos, text)


def _hide_persistent_tooltip():
    if _PERSISTENT_TOOLTIP is not None:
        _PERSISTENT_TOOLTIP.hide_tooltip()


def colors() -> dict:
    """Current diagram colours (see app/theme.py)."""
    return theme_mod.scene_colors()


def label_font(bold: bool = False) -> QFont:
    font = QFont("DejaVu Sans", LABEL_FONT_SIZE)
    font.setBold(bold)
    return font


def draw_text_with_halo(painter, x: float, y: float, text: str,
                        color: QColor, font: QFont) -> None:
    """Draw text with a halo in the background colour so it stays readable.

    The halo (outline) means labels remain legible even where they cross a line
    or a symbol, which is what kept light mode unreadable before.
    """
    halo_color = colors()["text_halo"]
    painter.setFont(font)
    for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1)):
        painter.setPen(QPen(halo_color))
        painter.drawText(QPointF(x + dx, y + dy), text)
    painter.setPen(QPen(color))
    painter.drawText(QPointF(x, y), text)



def screen_pos(parent: QGraphicsItem, offset: QPointF) -> QPointF:
    """Return offset in parent's scene coords, adjusted for screen-pixel size."""
    if parent is None:
        return offset
    item_screen_pos = parent.mapToScene(offset)
    scene_parent_pos = parent.scenePos()
    diff = item_screen_pos - scene_parent_pos
    return diff


class _ScreenPixmapItem(QGraphicsItem):
    """Base class for symbols that must render at a fixed pixel size regardless of zoom."""

    def __init__(self):
        super().__init__()
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsSelectable, True)
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsMovable, False)
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIgnoresTransformations, True)
        self.highlighted = False
        self._label = ""
        self._size = 10
        self._tooltip_text = ""
        self._label_offset = None      # scene-space offset chosen by the declutter pass
        self._label_anchor = None      # scene-space absolute anchor (if provided)
        self.setAcceptHoverEvents(True)

    def set_label(self, text: str):
        self._label = text
        self.update()

    def set_label_position(self, anchor: QPointF | None, offset: QPointF | None):
        """Set where the label is painted (declutter-chosen, absolute or relative)."""
        self._label_anchor = anchor
        self._label_offset = offset
        self.update()

    def _label_point(self) -> QPointF | None:
        """Return the absolute scene position of the label, or None for default."""
        if self._label_anchor is not None:
            return self._label_anchor
        if self._label_offset is not None:
            return self.scenePos() + self._label_offset
        return None

    def set_size(self, size: float):
        self._size = size
        self.update()

    def set_tooltip(self, text: str):
        self._tooltip_text = text

    def _pixel_pos(self) -> QPointF:
        return QPointF(0, 0)

    def boundingRect(self) -> QRectF:
        margin = max(self._size + 10, len(self._label) * 4 + 10, 20)
        return QRectF(-margin, -margin, margin * 2, margin * 2)

    def shape(self) -> QPainterPath:
        path = QPainterPath()
        s = self._size
        path.addEllipse(QRectF(-s, -s, s * 2, s * 2))
        return path

    def paint(self, painter, option, widget):
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self.highlighted:
            painter.setPen(QPen(colors()["selection"], 2))
            painter.drawRect(self.boundingRect())
        self.draw_symbol(painter)
        if self._label:
            point = self._label_point()
            font = label_font()
            metrics = QFontMetrics(font)
            if point is None:
                # Default: just outside the symbol, offset to the side.
                x = self._size / 2 + 2
                y = -self._size / 2 - 2
            else:
                x = point.x() - metrics.horizontalAdvance(self._label) / 2.0
                y = point.y() + metrics.height() / 2.0 - 2.0
            draw_text_with_halo(painter, x, y, self._label,
                                colors()["text"], font)


    def hoverEnterEvent(self, event):
        if self._tooltip_text:
            from PySide6.QtGui import QCursor
            _show_persistent_tooltip(QCursor.pos(), self._tooltip_text)
        super().hoverEnterEvent(event)

    def hoverLeaveEvent(self, event):
        _hide_persistent_tooltip()
        super().hoverLeaveEvent(event)

    def draw_symbol(self, painter):
        pass


class _SceneItem(QGraphicsItem):
    """Base class for items positioned in scene coordinates (buses, lines, labels)."""

    def __init__(self):
        super().__init__()
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsSelectable, True)
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsMovable, False)
        self.highlighted = False
        self._tooltip_text = ""
        self.setAcceptHoverEvents(True)

    def set_tooltip(self, text: str):
        self._tooltip_text = text

    def hoverEnterEvent(self, event):
        if self._tooltip_text:
            from PySide6.QtGui import QCursor
            _show_persistent_tooltip(QCursor.pos(), self._tooltip_text)
        super().hoverEnterEvent(event)

    def hoverLeaveEvent(self, event):
        _hide_persistent_tooltip()
        super().hoverLeaveEvent(event)


class BusSymbol(_SceneItem):
    """Bus symbol: a dot with a name label placed clear of other labels."""

    def __init__(self, bus: BusInfo, scene_pos: QPointF):
        super().__init__()
        self.bus = bus
        self.setPos(scene_pos)
        self.setZValue(10)
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIgnoresTransformations, True)
        self.highlighted = False
        self._label_point: QPointF | None = None
        self._pixel_label = 6.0  # scene units per screen pixel (set by the scene)

    def set_label_point(self, point: QPointF | None) -> None:
        """Set the absolute scene position of the name label (declutter-chosen)."""
        self._label_point = point
        self.prepareGeometryChange()
        self.update()

    def set_pixel_scale(self, scale: float) -> None:
        """Tell the symbol how many scene units one screen pixel is."""
        self._pixel_label = max(scale, 1e-6)
        self.prepareGeometryChange()

    def _label_offset(self) -> QPointF:
        """Screen-pixel offset of the label from the dot centre."""
        if self._label_point is None:
            return QPointF(SCREEN_R + 4, -2)
        return (self._label_point - self.pos()) * self._pixel_label

    def boundingRect(self) -> QRectF:
        s = SCREEN_R
        halo = s + 3
        name_w = len(self.bus.name) * 5 + 4
        offset = self._label_offset()
        text_x, text_y, text_h = offset.x(), offset.y(), 12
        left = min(-halo, text_x - 2)
        right = max(halo, text_x + name_w)
        top = min(-halo, text_y - text_h)
        bottom = max(halo, text_y + text_h)
        return QRectF(left - 2, top - 2, (right - left) + 4, (bottom - top) + 4)

    def shape(self) -> QPainterPath:
        path = QPainterPath()
        path.addEllipse(QRectF(-SCREEN_R, -SCREEN_R, SCREEN_R * 2, SCREEN_R * 2))
        return path

    def paint(self, painter, option, widget=None):
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        s = SCREEN_R
        color = QColor(self.bus.voltage_color())
        pen = QPen(color, 1)
        pen.setCosmetic(True)
        painter.setPen(pen)
        painter.setBrush(QBrush(color))
        painter.drawEllipse(QPointF(0, 0), s, s)

        if self.highlighted:
            painter.setPen(QPen(colors()["selection"], 2))
            painter.drawEllipse(QPointF(0, 0), s + 3, s + 3)

        offset = self._label_offset()
        draw_text_with_halo(painter, offset.x(), offset.y(), self.bus.name,
                            colors()["text"], QFont("DejaVu Sans", 8))



class LineSymbol(_SceneItem):
    """Line symbol: colored by phase count, switch symbol for switches.

    Parallel lines between the same bus pair are shifted perpendicular to the
    connection by ``offset`` so they never sit exactly on top of each other.
    """

    def __init__(self, elem: ElementInfo, coords: dict[str, QPointF],
                 offset: QPointF | None = None):
        super().__init__()
        self.elem = elem
        self._coords = coords
        self._offset = offset or QPointF(0.0, 0.0)
        self._line = QLineF()

        buses = elem.base_buses()
        if len(buses) >= 2 and buses[0] in self._coords and buses[1] in self._coords:
            p1 = coords[buses[0]] + self._offset
            p2 = coords[buses[1]] + self._offset
            self._line = QLineF(p1, p2)
        elif len(buses) >= 1 and buses[0] in self._coords:
            p1 = coords[buses[0]]
            self._line = QLineF(p1, p1)
        else:
            self._line = QLineF()

        self._is_switch = elem.properties.get("Switch", "").lower() in ("yes", "1", "true")
        self._is_open = elem.properties.get("is_open", "False").lower() in ("true", "yes", "1")
        self._midpoint = QPointF(
            (self._line.x1() + self._line.x2()) / 2,
            (self._line.y1() + self._line.y2()) / 2,
        )

        phases = elem.phases
        if self._is_switch:
            color = QColor("#F39C12")
            pen = QPen(color, 2, Qt.PenStyle.DotLine)
        else:
            color = phase_color(phases)
            pen = QPen(color, max(1, min(4, phases)))
        pen.setCosmetic(True)
        self._pen = pen
        self._color = color

        units_val = elem.properties.get("Units", "")
        length_val = elem.properties.get("Length", "")
        unit_name = "?"
        length_m = 0.0
        if length_val:
            try:
                length = float(length_val)
                if units_val.isdigit():
                    unit_name = get_length_unit_name(int(units_val))
                    length_m = length_to_meters(int(units_val), length)
                elif units_val:
                    unit_name = units_val
            except (ValueError, TypeError):
                pass

        self._label_text = f"{length_val} {unit_name}" if length_val else ""
        self._length_m = length_m

        self._tooltip_text = (
            f"{elem.name}\nBuses: {buses[0] if buses else '?'} → "
            f"{buses[1] if len(buses) > 1 else '?'}\nPhases: {phases}\n"
            f"Length: {self._label_text}"
        )


    def paint(self, painter, option, widget):
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if not self._line.isNull():
            painter.setPen(self._pen)
            painter.drawLine(self._line)

            if self._is_switch:
                mx = (self._line.x1() + self._line.x2()) / 2
                my = (self._line.y1() + self._line.y2()) / 2
                gap_color = QColor("#E74C3C") if self._is_open else QColor("#27AE60")
                painter.setBrush(QBrush(gap_color))
                painter.setPen(QPen(gap_color, 1))
                painter.drawEllipse(QPointF(mx, my), 4, 4)

            if self.highlighted:
                highlight_pen = QPen(colors()["selection"], 4, Qt.PenStyle.DashLine)
                highlight_pen.setCosmetic(True)
                painter.setPen(highlight_pen)
                offset = 6
                painter.drawLine(self._line.x1(), self._line.y1() + offset,
                                 self._line.x2(), self._line.y2() + offset)

    def boundingRect(self) -> QRectF:
        if self._line.isNull():
            return QRectF()
        margin = max(self._pen.width(), 4) + 4
        return QRectF(
            min(self._line.x1(), self._line.x2()) - margin,
            min(self._line.y1(), self._line.y2()) - margin,
            abs(self._line.dx()) + margin * 2,
            abs(self._line.dy()) + margin * 2,
        )


class ConnectorLine(_SceneItem):
    """A plain conductor drawn between two buses for a two-terminal element.

    Transformers, reactors, fuses, reclosers etc. are connections too: without
    them the diagram looks disconnected (this is what made the source bus and
    the regulator transformers appear to float with no lines from SourceBus).
    The element's own symbol is drawn on top of this line.
    """

    def __init__(self, elem: ElementInfo, coords: dict[str, QPointF],
                 offset: QPointF | None = None):
        super().__init__()
        self.elem = elem
        self._offset = offset or QPointF(0.0, 0.0)
        self._line = QLineF()
        buses = elem.base_buses()
        if len(buses) >= 2 and buses[0] in coords and buses[1] in coords:
            self._line = QLineF(coords[buses[0]] + self._offset,
                                coords[buses[1]] + self._offset)
        self.setZValue(1)
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsSelectable, False)

    def boundingRect(self) -> QRectF:
        if self._line.isNull():
            return QRectF()
        margin = 4.0
        return QRectF(
            min(self._line.x1(), self._line.x2()) - margin,
            min(self._line.y1(), self._line.y2()) - margin,
            abs(self._line.dx()) + margin * 2,
            abs(self._line.dy()) + margin * 2,
        )

    def shape(self) -> QPainterPath:
        path = QPainterPath()
        if not self._line.isNull():
            path.moveTo(self._line.p1())
            path.lineTo(self._line.p2())
        return path

    def paint(self, painter, option, widget):
        if self._line.isNull():
            return
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        pen = QPen(colors()["connector"], 1, Qt.PenStyle.SolidLine)
        pen.setCosmetic(True)
        painter.setPen(pen)
        painter.drawLine(self._line)


class TransformerSymbol(_ScreenPixmapItem):
    """Two-circle transformer symbol at midpoint (three circles for 3-winding).

    For parallel transformers (same bus pair), pass an index to offset
    perpendicular to the connection line, so each is individually selectable.
    """

    def __init__(self, elem: ElementInfo, coords: dict[str, QPointF], group_index: int = 0,
                 total_in_group: int = 1, offset: QPointF | None = None):
        super().__init__()
        self.elem = elem
        self._coords = coords
        self._group_index = group_index
        self._total_in_group = total_in_group
        self._extra_offset = offset or QPointF(0.0, 0.0)


        buses = elem.base_buses()
        self._p1 = QPointF(0, 0)
        self._p2 = QPointF(0, 0)
        self._mid = QPointF(0, 0)

        if len(buses) >= 2 and buses[0] in coords and buses[1] in coords:
            self._p1 = coords[buses[0]]
            self._p2 = coords[buses[1]]
            self._mid = QPointF((self._p1.x() + self._p2.x()) / 2, (self._p1.y() + self._p2.y()) / 2)

        self._circle_r = 10

        self._offset_x = 0.0
        self._offset_y = 0.0
        if total_in_group > 1:
            dx = self._p2.x() - self._p1.x()
            dy = self._p2.y() - self._p1.y()
            length = math.hypot(dx, dy)
            if length > 1e-6:
                nx = -dy / length
                ny = dx / length
            else:
                nx, ny = 0.0, 1.0
            spacing = 22.0
            self._offset_x = nx * spacing * (group_index - (total_in_group - 1) / 2)
            self._offset_y = ny * spacing * (group_index - (total_in_group - 1) / 2)

        self.setPos(QPointF(self._mid.x() + self._offset_x + self._extra_offset.x(),
                            self._mid.y() + self._offset_y + self._extra_offset.y()))

        phase = self._extract_phase(buses)
        self._phase_label = phase

        self._is_switch = elem.properties.get("Switch", "").lower() in ("yes", "1", "true")

        kv = elem.properties.get("kV", "")
        kva = elem.properties.get("kVA", "")
        bus_str = ", ".join(buses)
        self._tooltip_text = f"{elem.name}\nBuses: {bus_str}\nKV: {kv}\nkVA: {kva}\nPhase: {phase}"

    def _extract_phase(self, buses: list[str]) -> str:
        full_buses = self.elem.buses
        for b in full_buses:
            parts = b.split(".")
            if len(parts) > 1:
                ph = parts[1]
                if ph.isdigit():
                    return f".{ph}"
                return f".{ph}"
        if len(buses) > 0:
            return ""
        return ""

    def boundingRect(self) -> QRectF:
        r = self._circle_r + 10
        if self._total_in_group > 1 and self._offset_x != 0:
            r = max(r, abs(self._offset_x) + self._circle_r + 10)
        return QRectF(-r, -r, r * 2, r * 2)

    def shape(self) -> QPainterPath:
        path = QPainterPath()
        r = self._circle_r + 4
        path.addEllipse(QRectF(-r, -r, r * 2, r * 2))
        return path

    def paint(self, painter, option, widget):
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        pen = QPen(QColor("#8E44AD"), 2)
        pen.setCosmetic(True)
        painter.setPen(pen)

        num_windings = min(getattr(self.elem, "num_windings", 2) or 2, 3)
        if num_windings >= 3:
            for i in range(3):
                angle = i * 2 * math.pi / 3
                r = self._circle_r + 6
                cx = r * math.cos(angle)
                cy = r * math.sin(angle)
                painter.drawEllipse(QPointF(cx, cy), self._circle_r, self._circle_r)
                painter.drawLine(0, 0, cx, cy)
        else:
            painter.drawEllipse(QPointF(-self._circle_r * 0.4, 0), self._circle_r, self._circle_r)
            painter.drawEllipse(QPointF(self._circle_r * 0.4, 0), self._circle_r, self._circle_r)

        if self._phase_label:
            painter.setFont(QFont("DejaVu Sans", 7))
            fm = QFontMetrics(QFont("DejaVu Sans", 7))
            w = fm.horizontalAdvance(self._phase_label)
            draw_text_with_halo(painter, -w / 2, self._circle_r + 12,
                                self._phase_label, colors()["subtext"],
                                QFont("DejaVu Sans", 7))



class LineLabel(_SceneItem):
    """Text label drawn at scene position (midpoint of a line), rendered in screen pixels."""

    def __init__(self, text: str, position: QPointF):
        super().__init__()
        self._text = text
        self.setPos(position)
        self.setZValue(100)
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsSelectable, False)
        self._font_size = 8

    def boundingRect(self) -> QRectF:
        fm = QFontMetrics(QFont("DejaVu Sans", self._font_size))
        w = fm.horizontalAdvance(self._text)
        h = fm.height()
        return QRectF(-w / 2 - 4, -h / 2 - 2, w + 8, h + 4)

    def shape(self) -> QPainterPath:
        return QPainterPath()

    def paint(self, painter, option, widget):
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        font = QFont("DejaVu Sans", self._font_size)
        metrics = QFontMetrics(font)
        w = metrics.horizontalAdvance(self._text)
        draw_text_with_halo(painter, -w / 2, metrics.height() / 2, self._text,
                            colors()["text"], font)



class _CircuitSymbol(_ScreenPixmapItem):
    """Base class for screen-pixel element symbols (loads, caps, etc.)."""

    def __init__(self, elem: ElementInfo, label_prefix: str = ""):
        super().__init__()
        self.elem = elem
        self._size = 12
        prefix = label_prefix if label_prefix else ""
        self.set_label(f"{prefix}{elem.name}")


class LoadSymbolWithStem(_ScreenPixmapItem):
    """Load with a stem line and phase-letter annotation."""

    def __init__(self, elem: ElementInfo):
        super().__init__()
        self.elem = elem
        self._size = 14
        self.set_label(elem.name)
        self._stem_dir = -math.pi / 2  # default: point up

    def draw_symbol(self, painter):
        s = self._size
        stem_pen = QPen(colors()["stem"], 1)
        stem_pen.setCosmetic(True)
        painter.setPen(stem_pen)
        # Draw stem toward the bus center
        sx = math.cos(self._stem_dir) * s * 0.8
        sy = math.sin(self._stem_dir) * s * 0.8
        painter.drawLine(0, 0, sx, sy)
        sym_pen = QPen(QColor("#E74C32"), 2)
        sym_pen.setCosmetic(True)
        painter.setPen(sym_pen)
        painter.setBrush(QBrush(QColor("#E74C32")))
        painter.drawLine(-s / 2, s / 2, 0, -s / 2)
        painter.drawLine(0, -s / 2, s / 2, s / 2)
        phases = getattr(self.elem, "phases", 3)
        phase_letters = "ABC"[:phases]
        conn = self.elem.properties.get("Conn", self.elem.properties.get("conn", ""))
        conn_symbol = "Δ" if "delta" in str(conn).lower() else "Y"
        draw_text_with_halo(painter, s / 2 + 2, -s * 1.2 - 1,
                            f"{phase_letters}{conn_symbol}",
                            colors()["subtext"], QFont("DejaVu Sans", 5))



class CapacitorSymbol(_CircuitSymbol):
    def draw_symbol(self, painter):
        s = self._size
        pen = QPen(QColor("#27AE60"), 2)
        pen.setCosmetic(True)
        painter.setPen(pen)
        painter.drawLine(-s / 2, 0, s / 2, 0)
        painter.drawLine(-s / 3, -s / 3, -s / 3, s / 3)
        painter.drawLine(s / 3, -s / 3, s / 3, s / 3)


class RegControlBadge(_ScreenPixmapItem):
    """Small badge attached to a transformer symbol, labeled with phase."""

    def __init__(self, elem: ElementInfo, phase_label: str = ""):
        super().__init__()
        self.elem = elem
        self._size = 10
        self._phase_label = phase_label

        if phase_label:
            self.set_label(f"{elem.name} {phase_label}")
        else:
            self.set_label(elem.name)

        trans_name = elem.properties.get("transformer", "")
        vreg = elem.properties.get("VReg", "")
        self._tooltip_text = f"RegControl: {elem.name}\nTransformer: {trans_name}\nVReg: {vreg}"

    def draw_symbol(self, painter):
        s = self._size
        pen = QPen(QColor("#F39C12"), 2)
        pen.setCosmetic(True)
        painter.setPen(pen)
        painter.setBrush(QBrush(QColor("#F39C12")))
        points = [QPointF(-s / 2, s / 2), QPointF(0, -s / 2), QPointF(s / 2, s / 2)]
        painter.drawPolygon(points)

        if self._phase_label:
            draw_text_with_halo(painter, s + 3, -2, self._phase_label,
                                colors()["subtext"], QFont("DejaVu Sans", 6))



class SourceSymbol(_CircuitSymbol):
    def draw_symbol(self, painter):
        s = self._size
        pen = QPen(QColor("#F1C40F"), 2)
        pen.setCosmetic(True)
        painter.setPen(pen)
        painter.setBrush(QBrush(QColor("#F1C40F")))
        painter.drawEllipse(QPointF(0, 0), s / 2, s / 2)
        painter.setPen(QPen(theme_mod.text_color_on(QColor("#F1C40F")), 1))
        painter.drawLine(-s / 3, 0, s / 3, 0)
        painter.drawLine(0, -s / 3, 0, s / 3)


class GeneratorSymbol(_CircuitSymbol):
    def __init__(self, elem: ElementInfo):
        super().__init__(elem, "GEN:")

    def draw_symbol(self, painter):
        s = self._size
        pen = QPen(QColor("#9B59B6"), 2)
        pen.setCosmetic(True)
        painter.setPen(pen)
        painter.setBrush(QBrush(QColor("#9B59B6")))
        painter.drawEllipse(QPointF(0, 0), s / 2, s / 2)
        painter.setPen(QPen(theme_mod.text_color_on(QColor("#9B59B6")), 1))
        painter.drawLine(-s / 3, -s / 3, s / 3, s / 3)
        painter.drawLine(-s / 3, s / 3, s / 3, -s / 3)


class PVSystemSymbol(_CircuitSymbol):
    def __init__(self, elem: ElementInfo):
        super().__init__(elem, "PV:")

    def draw_symbol(self, painter):
        s = self._size
        pen = QPen(QColor("#F39C12"), 2)
        pen.setCosmetic(True)
        painter.setPen(pen)
        painter.setBrush(QBrush(QColor("#F39C12")))
        painter.drawRect(-s / 2, -s / 2, s, s)


class StorageSymbol(_CircuitSymbol):
    def __init__(self, elem: ElementInfo):
        super().__init__(elem, "ST:")

    def draw_symbol(self, painter):
        s = self._size
        pen = QPen(QColor("#1ABC9C"), 2)
        pen.setCosmetic(True)
        painter.setPen(pen)
        painter.setBrush(QBrush(QColor("#1ABC9C")))
        painter.drawEllipse(QPointF(0, 0), s / 2, s / 2)


class FuseSymbol(_CircuitSymbol):
    def draw_symbol(self, painter):
        s = self._size
        pen = QPen(QColor("#E74C32"), 2)
        pen.setCosmetic(True)
        painter.setPen(pen)
        painter.drawLine(-s / 2, 0, -s / 4, s / 3)
        painter.drawLine(-s / 4, -s / 3, s / 4, s / 3)
        painter.drawLine(s / 4, -s / 3, s / 2, 0)


class ProtectionSymbol(_CircuitSymbol):
    def draw_symbol(self, painter):
        s = self._size
        pen = QPen(QColor("#9B59B6"), 2)
        pen.setCosmetic(True)
        painter.setPen(pen)
        painter.drawLine(-s / 2, -s / 2, s / 2, s / 2)
        painter.drawLine(-s / 2, s / 2, s / 2, -s / 2)


class ReactorSymbol(_CircuitSymbol):
    def draw_symbol(self, painter):
        s = self._size
        pen = QPen(QColor("#95A5A6"), 2)
        pen.setCosmetic(True)
        painter.setPen(pen)
        painter.drawLine(-s / 2, 0, -s / 4, s / 3)
        painter.drawLine(-s / 4, s / 3, s / 4, -s / 3)
        painter.drawLine(s / 4, -s / 3, s / 2, 0)


class MonitorSymbol(_CircuitSymbol):
    def __init__(self, elem: ElementInfo):
        super().__init__(elem, "MON:")

    def draw_symbol(self, painter):
        s = self._size
        pen = QPen(QColor("#3498DB"), 2)
        pen.setCosmetic(True)
        painter.setPen(pen)
        painter.setBrush(QBrush(QColor("#3498DB")))
        painter.drawEllipse(QPointF(0, 0), s / 2, s / 2)
        painter.setPen(QPen(theme_mod.text_color_on(QColor("#3498DB")), 1))
        painter.drawLine(0, -s / 3, 0, s / 3)
        painter.drawLine(-s / 3, 0, s / 3, 0)


class EnergyMeterSymbol(_CircuitSymbol):
    def __init__(self, elem: ElementInfo):
        super().__init__(elem, "MTR:")

    def draw_symbol(self, painter):
        s = self._size
        pen = QPen(QColor("#2ECC71"), 2)
        pen.setCosmetic(True)
        painter.setPen(pen)
        painter.setBrush(QBrush(QColor("#2ECC71")))
        painter.drawEllipse(QPointF(0, 0), s / 2, s / 2)
        inner = theme_mod.text_color_on(QColor("#2ECC71"))
        painter.setPen(QPen(inner, 1))
        painter.setFont(QFont("DejaVu Sans", 5))
        painter.drawText(QRectF(-s / 2, -3, s, 6), Qt.AlignmentFlag.AlignCenter, "E")


class SwitchSymbol(_ScreenPixmapItem):
    def __init__(self, elem: ElementInfo):
        super().__init__()
        self.elem = elem
        self._size = 14
        self.set_label(elem.name)

    def draw_symbol(self, painter):
        s = self._size
        pen = QPen(QColor("#F39C12"), 2)
        pen.setCosmetic(True)
        painter.setPen(pen)
        painter.drawLine(-s / 2, 0, s / 2, 0)
        painter.setBrush(QBrush(QColor("#E74C3C")))
        painter.drawEllipse(QPointF(0, 0), 4, 4)


class GenericSymbol(_ScreenPixmapItem):
    def __init__(self, elem: ElementInfo):
        super().__init__()
        self.elem = elem
        self._size = 10
        self.set_label(elem.name)

    def draw_symbol(self, painter):
        s = self._size
        pen = QPen(QColor("#95A5A6"), 2)
        pen.setCosmetic(True)
        painter.setPen(pen)
        painter.drawRect(-s / 2, -s / 2, s, s)


# ---------------------------------------------------------------------------
# Power-flow arrow animation
# ---------------------------------------------------------------------------

#: How many arrows slide along each line simultaneously.
_ARROWS_PER_LINE = 3

#: Arrow half-size in scene units (the two chevron arms are this long).
_ARROW_HALF = 8.0

#: Fraction of the line length each arrow occupies for its fade window.
_FADE_WIDTH = 0.35


class PowerFlowArrow(QGraphicsItem):
    """A single blue chevron arrow sliding along a scene-space line segment.

    The arrow is drawn in scene coordinates (NOT screen-pixel cosmetic) so it
    scales naturally when the user zooms.  Alpha fades in/out so the arrow
    appears to emerge from nothing, travel along the line, and dissolve—giving
    the impression of continuous power flow without any abrupt edge.
    """

    #: Z-value: above lines (Z_LINE=2) but below labels (Z_LABEL=100).
    Z_ARROW = 5

    def __init__(self, p1: QPointF, p2: QPointF, phase: float, parent=None):
        """Create an arrow.

        Parameters
        ----------
        p1, p2:
            Start and end of the line segment (scene coordinates).
        phase:
            Initial phase in [0, 1).  Each of the *N* arrows on a line
            starts at phase ``i/N`` so they are evenly spaced.
        """
        super().__init__(parent)
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsSelectable, False)
        self.setFlag(QGraphicsItem.GraphicsItemFlag.ItemIsMovable, False)
        self.setAcceptHoverEvents(False)
        self.setZValue(self.Z_ARROW)

        self._p1 = p1
        self._p2 = p2
        self._phase = phase          # 0.0 – 1.0 (wraps)
        self._alpha = 0              # 0 – 255
        self._update_geometry()

    # ---------------------------------------------------------------- geometry

    def _update_geometry(self) -> None:
        """Recalculate arrow position from current phase."""
        self.prepareGeometryChange()
        dx = self._p2.x() - self._p1.x()
        dy = self._p2.y() - self._p1.y()
        length = math.hypot(dx, dy)
        self._length = length
        if length < 1e-6:
            self._pos = QPointF(self._p1)
            self._angle_deg = 0.0
            return
        # Travel direction unit vector
        ux, uy = dx / length, dy / length
        # Perpendicular unit vector (left-pointing normal)
        px, py = -uy, ux
        # Scene position of the arrow tip
        t = self._phase
        tip = QPointF(self._p1.x() + t * dx, self._p1.y() + t * dy)
        self._pos = tip
        self._ux, self._uy = ux, uy
        self._px, self._py = px, py
        self._angle_deg = math.degrees(math.atan2(dy, dx))
        self.setPos(tip)

    # ---------------------------------------------------------------- QGraphicsItem API

    def boundingRect(self) -> QRectF:
        h = _ARROW_HALF + 4
        return QRectF(-h, -h, h * 2, h * 2)

    def paint(self, painter: QPainter, option, widget=None) -> None:
        if self._alpha <= 0 or self._length < 1e-6:
            return
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        # Build the chevron in local (item) coordinates.
        # The item is placed at the tip; the chevron points in +X (travel
        # direction) in local space, then we rotate via setRotation.
        h = _ARROW_HALF
        # Two arms of the chevron: back-left and back-right.
        arm_len = h * 0.9
        wing_spread = h * 0.55
        # arm endpoints (local coords, tip at origin, travel = +X)
        left  = QPointF(-arm_len,  wing_spread)
        right = QPointF(-arm_len, -wing_spread)
        tip   = QPointF(0.0, 0.0)

        blue = QColor(40, 160, 255, self._alpha)
        pen = QPen(blue, 2.5)
        pen.setCosmetic(True)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawLine(left, tip)
        painter.drawLine(right, tip)

    # ---------------------------------------------------------------- animation step

    def advance(self, delta: float) -> None:
        """Move the arrow by *delta* (fraction of line length) and update alpha."""
        self._phase = (self._phase + delta) % 1.0
        # Sine-based fade: full alpha in the centre of the arrow's travel
        # window, zero at the boundaries.
        fade = math.sin(math.pi * self._phase) ** 1.5   # sharper rise/fall
        self._alpha = int(200 * fade)
        self._update_geometry()
        self.setRotation(self._angle_deg)
        self.update()


class CircuitScene(QGraphicsScene):
    element_selected = Signal(object)
    layer_visibility_changed = Signal(str, bool)

    #: Z values keep the drawing order stable and readable.
    Z_CONNECTOR = 1
    Z_LINE = 2
    Z_SYMBOL = 6
    Z_BUS = 10
    Z_BADGE = 20
    Z_LABEL = 100

    def __init__(self, parent=None):
        super().__init__(parent)
        self._data: CircuitData | None = None
        self._coords: dict[str, QPointF] = {}
        self._symbols: dict[str, QGraphicsItem] = {}
        self._item_to_element: dict[QGraphicsItem, ElementInfo | BusInfo] = {}
        self._visible_classes: dict[str, bool] = {}
        self._element_visibility: dict[str, bool] = {}
        self._class_of_key: dict[str, str] = {}
        self._related: dict[str, list[str]] = {}
        self._placer = LabelPlacer()
        self._scale_factor: float = 1.0
        self._x_offset: float = 0.0
        self._y_offset: float = 0.0
        # Power-flow animation state
        self._flow_arrows: list[PowerFlowArrow] = []
        self._flow_timer: QTimer | None = None

    # ------------------------------------------------------------------ helpers
    @staticmethod
    def class_key(elem_or_class) -> str:
        """Visibility key for an element.

        Switches are Lines with ``Switch=Yes``; they get their own layer so the
        "Switches" checkbox can hide them without hiding every line.
        """
        cls = getattr(elem_or_class, "class_name", elem_or_class)
        props = getattr(elem_or_class, "properties", None)
        if cls == "Line" and props:
            if str(props.get("Switch", "")).lower() in ("yes", "1", "true"):
                return "Switch"
        return cls

    def label_scale(self) -> float:
        """Scene units per screen pixel (labels are drawn at fixed pixel size)."""
        if self._scale_factor <= 0:
            return 1.0
        return 1.0 / self._scale_factor

    @staticmethod
    def _perp_offset(p1: QPointF, p2: QPointF, distance: float) -> QPointF:
        """Return a vector ``distance`` long, perpendicular to p1->p2."""
        dx = p2.x() - p1.x()
        dy = p2.y() - p1.y()
        length = math.hypot(dx, dy)
        if length < 1e-9:
            return QPointF(0.0, distance)
        return QPointF(-dy / length * distance, dx / length * distance)

    def _group_offsets(self) -> dict[str, QPointF]:
        """Perpendicular offset for every element that shares a bus pair.

        Without this, parallel elements (three single-phase regulator
        transformers, or several lines between the same buses) are drawn exactly
        on top of each other.
        """
        groups: dict[tuple, list[ElementInfo]] = {}
        for elem in self._data.elements:
            if elem.class_name not in NETWORK_CLASSES:
                continue
            buses = elem.base_buses()
            if len(buses) < 2:
                continue
            if buses[0] not in self._coords or buses[1] not in self._coords:
                continue
            groups.setdefault(tuple(sorted(buses[:2])), []).append(elem)

        spacing = max(7.0, 9.0 / max(self._scale_factor, 1e-6))
        offsets: dict[str, QPointF] = {}
        for elems in groups.values():
            total = len(elems)
            if total < 2:
                continue
            for i, elem in enumerate(elems):
                buses = elem.base_buses()
                shift = (i - (total - 1) / 2.0) * spacing
                offsets[elem.full_name] = self._perp_offset(
                    self._coords[buses[0]], self._coords[buses[1]], shift)
        return offsets

    def _register_relation(self, key: str, related_key: str | None) -> None:
        if related_key:
            self._related.setdefault(key, []).append(related_key)

    def _remember_key(self, item: QGraphicsItem, key: str,
                      elem: ElementInfo | BusInfo | None) -> None:
        self._symbols[key] = item
        if elem is not None:
            self._item_to_element[item] = elem
            self._class_of_key[key] = self.class_key(elem)

    def set_circuit(self, data: CircuitData, coords: dict[str, tuple]):
        self._data = data
        self._coords = {}
        for k, v in coords.items():
            self._coords[k] = QPointF(v[0], v[1])
        self._normalize_coords()
        self._build_scene()


    def _normalize_coords(self):
        """Normalize original coordinates into scene space.
        - Y axis flipped (north/up = up, so negate Y)
        - Uniform scale so largest extent = 1000
        """
        if not self._coords:
            self._scale_factor = 1.0
            self._x_offset = 0.0
            self._y_offset = 0.0
            return

        xs = [p.x() for p in self._coords.values()]
        ys = [p.y() for p in self._coords.values()]
        min_x, max_x = min(xs), max(xs)
        min_y, max_y = min(ys), max(ys)

        width = max_x - min_x
        height = max_y - min_y
        extent = max(width, height)
        if extent < 1e-10:
            extent = 1.0
        self._scale_factor = 1000.0 / extent

        self._x_offset = 0
        self._y_offset = 0

        normalized = {}
        for name, p in self._coords.items():
            nx = (p.x() - min_x) * self._scale_factor
            ny = (max_y - p.y()) * self._scale_factor
            normalized[name] = QPointF(nx, ny)
        self._coords = normalized

    def _build_scene(self):
        self.stop_flow_animation()
        self.clear()
        self._symbols.clear()
        self._item_to_element.clear()
        self._class_of_key.clear()
        self._related.clear()
        self._placer = LabelPlacer()

        if not self._data:
            return

        pixels = self.label_scale()
        offsets = self._group_offsets()

        # 1) connectors for every two-terminal element, drawn first (underneath)
        self._draw_connectors(offsets)

        # 2) real lines (their own coloured symbol) on top of the connectors
        for elem in self._data.elements:
            if elem.class_name == "Line":
                self._draw_line(elem, offsets.get(elem.full_name))

        # 3) transformers and regulators
        self._draw_transformers(offsets)

        # 4) bus dots
        for bus in self._data.buses:
            base = bus.name.split(".")[0]
            if base in self._coords:
                item = BusSymbol(bus, self._coords[base])
                item.set_pixel_scale(pixels)
                item.set_tooltip(
                    f"Bus: {bus.name}\nVoltage: {bus.voltage_pu_display:.4f} pu\n"
                    f"Nodes: {','.join(str(n) for n in bus.nodes)}\n"
                    f"Estimated: {bus.is_estimated}")
                self.addItem(item)
                self._remember_key(item, f"Bus.{bus.name}", bus)

        # 5) remaining elements, fanned out around their primary bus
        self._draw_attachments(offsets, pixels)

        # 6) text: placed last so it can avoid every symbol that exists
        self._place_labels(pixels)

    # ------------------------------------------------------------------ flow animation

    def start_flow_animation(self) -> None:
        """Spawn animated blue arrows on every line/connector after a solve."""
        self.stop_flow_animation()  # clear any previous run first

        # Collect (p1, p2) pairs for all line and connector scene items.
        segments: list[tuple[QPointF, QPointF]] = []
        for item in self.items():
            if isinstance(item, LineSymbol):
                line = item._line
                if not line.isNull():
                    segments.append((line.p1(), line.p2()))
            elif isinstance(item, ConnectorLine):
                line = item._line
                if not line.isNull():
                    segments.append((line.p1(), line.p2()))

        # Create N evenly-phased arrows per segment.
        n = _ARROWS_PER_LINE
        for p1, p2 in segments:
            length = math.hypot(p2.x() - p1.x(), p2.y() - p1.y())
            if length < 10.0:   # skip degenerate stubs
                continue
            for i in range(n):
                arrow = PowerFlowArrow(p1, p2, i / n)
                arrow.setRotation(math.degrees(math.atan2(
                    p2.y() - p1.y(), p2.x() - p1.x())))
                self.addItem(arrow)
                self._flow_arrows.append(arrow)

        if not self._flow_arrows:
            return

        # Timer fires every 50 ms (20 fps — smooth without being heavy).
        self._flow_timer = QTimer()
        self._flow_timer.setInterval(50)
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
        """Advance every arrow by one step (called by the QTimer)."""
        # delta = fraction of line length to move per tick.
        # 0.008 per 50ms → full traversal ~6.25 s → nice leisurely flow.
        delta = 0.008
        for arrow in self._flow_arrows:
            arrow.advance(delta)

    def _draw_connectors(self, offsets: dict[str, QPointF]) -> None:
        """Draw a visible conductor for every two-terminal element.

        OpenDSS connections are mostly transformers in real feeders; without this
        the diagram shows floating symbols and no path from the source bus.
        """
        for elem in self._data.elements:
            if elem.class_name not in NETWORK_CLASSES:
                continue
            buses = elem.base_buses()
            if len(buses) < 2:
                continue
            if buses[0] not in self._coords or buses[1] not in self._coords:
                continue
            connector = ConnectorLine(elem, self._coords,
                                      offsets.get(elem.full_name))
            self.addItem(connector)
            self._remember_key(connector, f"{elem.full_name}.connector", elem)
            # The connector is not clickable; hiding it must follow its element.
            self._class_of_key[f"{elem.full_name}.connector"] = "__connector__"

    def _draw_attachments(self, offsets: dict[str, QPointF], pixels: float) -> None:
        """Draw non-network elements fanned out around their primary bus."""
        grouped_by_bus: dict[str, list] = {}
        for elem in self._data.elements:
            if elem.class_name in ("Line", "Transformer", "RegControl"):
                continue
            buses = elem.base_buses()
            if not buses:
                continue
            grouped_by_bus.setdefault(buses[0], []).append(elem)

        for bus_name, elems in grouped_by_bus.items():
            if bus_name not in self._coords:
                continue
            pos = self._coords[bus_name]
            n = len(elems)
            for i, elem in enumerate(elems):
                angle = -math.pi / 2 + i * (2 * math.pi / max(1, n))
                # Radius scales with the element count so symbols never stack.
                radius = (0.0 if n == 1
                          else (16.0 + 6.0 * n) * pixels)
                offset_pos = QPointF(pos.x() + math.cos(angle) * radius,
                                     pos.y() + math.sin(angle) * radius)
                symbol = self._create_symbol(elem, offset_pos, pos, angle, i)
                if symbol is None:
                    continue
                symbol.setZValue(self.Z_SYMBOL)
                self.addItem(symbol)
                self._remember_key(symbol, elem.full_name, elem)

    def _create_symbol(self, elem: ElementInfo, pos: QPointF, bus_center: QPointF,
                       angle: float, index: int) -> QGraphicsItem | None:
        """Create a screen-pixel symbol for an element, positioned near its bus."""
        cls = elem.class_name

        if cls == "Load":
            symbol = LoadSymbolWithStem(elem)
            symbol._stem_dir = angle  # points back toward the bus
            kv = elem.properties.get("kV", "")
            kw = elem.properties.get("kW", "")
            kvar = elem.properties.get("kvar", "")
            phases = elem.properties.get("phases", str(elem.phases))
            symbol.set_tooltip(f"Load: {elem.name}\nBus: {elem.bus1}\n"
                               f"kW: {kw} kvar: {kvar}\nKV: {kv}\nPhases: {phases}")
        elif cls == "Capacitor":
            symbol = CapacitorSymbol(elem)
            kvar = elem.properties.get("kVAR", "")
            symbol.set_tooltip(f"Capacitor: {elem.name}\nBus: {elem.bus1}\nkVAR: {kvar}")
        elif cls in ("Vsource", "Isource"):
            symbol = SourceSymbol(elem)
            kv = elem.properties.get("kV", "")
            symbol.set_tooltip(f"Source: {elem.name}\nBus: {elem.bus1}\nKV: {kv}")
        elif cls == "Generator":
            symbol = GeneratorSymbol(elem)
        elif cls == "PVSystem":
            symbol = PVSystemSymbol(elem)
        elif cls == "Storage":
            symbol = StorageSymbol(elem)
        elif cls == "Fuse":
            symbol = FuseSymbol(elem)
        elif cls in ("Recloser", "Relay"):
            symbol = ProtectionSymbol(elem)
        elif cls == "Reactor":
            symbol = ReactorSymbol(elem)
        elif cls == "Monitor":
            symbol = MonitorSymbol(elem)
        elif cls == "EnergyMeter":
            symbol = EnergyMeterSymbol(elem)
        elif cls == "Switch":
            symbol = SwitchSymbol(elem)
        else:
            symbol = GenericSymbol(elem)

        symbol.setPos(pos)
        return symbol

        if cls == "Load":
            symbol = LoadSymbolWithStem(elem)
            symbol._stem_dir = angle  # store angle for stem drawing
            kv = elem.properties.get("kV", "")
            kw = elem.properties.get("kW", "")
            kvar = elem.properties.get("kvar", "")
            phases = elem.properties.get("phases", str(elem.phases))
            symbol.set_tooltip(f"Load: {elem.name}\nBus: {elem.bus1}\nkW: {kw} kvar: {kvar}\nKV: {kv}\nPhases: {phases}")
        elif cls == "Capacitor":
            symbol = CapacitorSymbol(elem)
            kvar = elem.properties.get("kVAR", "")
            symbol.set_tooltip(f"Capacitor: {elem.name}\nBus: {elem.bus1}\nkVAR: {kvar}")
        elif cls in ("Vsource", "Isource"):
            symbol = SourceSymbol(elem)
            kv = elem.properties.get("kV", "")
            symbol.set_tooltip(f"Source: {elem.name}\nBus: {elem.bus1}\nKV: {kv}")
        elif cls == "Generator":
            symbol = GeneratorSymbol(elem)
        elif cls == "PVSystem":
            symbol = PVSystemSymbol(elem)
        elif cls == "Storage":
            symbol = StorageSymbol(elem)
        elif cls == "Fuse":
            symbol = FuseSymbol(elem)
        elif cls in ("Recloser", "Relay"):
            symbol = ProtectionSymbol(elem)
        elif cls == "Reactor":
            symbol = ReactorSymbol(elem)
        elif cls == "Monitor":
            symbol = MonitorSymbol(elem)
        elif cls == "EnergyMeter":
            symbol = EnergyMeterSymbol(elem)
        elif cls == "Switch":
            symbol = SwitchSymbol(elem)
        else:
            symbol = GenericSymbol(elem)

    def _draw_line(self, elem: ElementInfo, offset: QPointF | None = None):
        buses = elem.base_buses()
        if len(buses) < 2:
            return
        if buses[0] not in self._coords or buses[1] not in self._coords:
            return

        symbol = LineSymbol(elem, self._coords, offset)
        symbol.setZValue(self.Z_LINE)
        self.addItem(symbol)
        self._remember_key(symbol, elem.full_name, elem)

    def _draw_transformers(self, offsets: dict[str, QPointF]):
        """Draw transformers and anchor their regulator controls."""
        transformers = [e for e in self._data.elements if e.class_name == "Transformer"]


        groups: dict[tuple, list] = {}
        for elem in transformers:
            buses = elem.base_buses()
            if len(buses) < 2 or buses[0] not in self._coords or buses[1] not in self._coords:
                continue
            key = tuple(sorted(buses[:2]))
            if key not in groups:
                groups[key] = []
            groups[key].append(elem)

        for key, elems in groups.items():
            total = len(elems)
            for i, elem in enumerate(elems):
                symbol = TransformerSymbol(elem, self._coords,
                                           group_index=i, total_in_group=total,
                                           offset=offsets.get(elem.full_name))
                symbol.setZValue(self.Z_SYMBOL)
                self.addItem(symbol)
                self._remember_key(symbol, elem.full_name, elem)

        for elem in self._data.elements:
            if elem.class_name != "RegControl":
                continue
            trans_name = elem.properties.get("transformer",
                                             elem.properties.get("Transformer", ""))
            trans_elem = next((e for e in transformers if e.name == trans_name), None)
            if trans_elem:
                phase = self._extract_phase(trans_elem.buses)
            else:
                phase = self._extract_phase(elem.buses)

            trans_symbol = self._symbols.get(f"Transformer.{trans_name}")

            badge = RegControlBadge(elem, phase_label=phase)
            if trans_symbol is not None:
                # Sit beside the transformer symbol instead of exactly on it.
                badge.setPos(QPointF(trans_symbol.pos().x(),
                                     trans_symbol.pos().y() - 14.0))
            elif trans_elem and len(trans_elem.base_buses()) >= 2:
                b1, b2 = trans_elem.base_buses()[0], trans_elem.base_buses()[1]
                if b1 in self._coords and b2 in self._coords:
                    p1, p2 = self._coords[b1], self._coords[b2]
                    badge.setPos(QPointF((p1.x() + p2.x()) / 2,
                                         (p1.y() + p2.y()) / 2 - 14.0))
            badge.setZValue(self.Z_BADGE)
            self.addItem(badge)
            self._remember_key(badge, elem.full_name, elem)
            if trans_elem is not None:
                self._register_relation(elem.full_name, trans_elem.full_name)

    @staticmethod
    def _extract_phase(buses: list[str]) -> str:
        for b in buses:
            parts = b.split(".")
            if len(parts) > 1:
                return f".{parts[1]}"
        return ""

    def _place_labels(self, pixels: float) -> None:
        """Place every text label through the declutter pass.

        Order matters: bus names first (they are the most important), then line
        labels. Each label reserves its rectangle, so later labels are pushed to
        a clear spot instead of stacking on top of an existing one.
        """
        self._reserve_symbol_rects(pixels)

        # 1) bus names
        for key, item in list(self._symbols.items()):
            if not key.startswith("Bus."):
                continue
            anchor = item.pos()
            candidates = offset_candidates(anchor,
                                           [(dx * pixels, dy * pixels)
                                            for dx, dy in BUS_LABEL_OFFSETS])
            point, _rect = self._placer.place(item.bus.name, candidates)
            item.set_label_point(point)

        # 2) line / transformer length labels, offset perpendicular to the line
        for elem in self._data.elements:
            if elem.class_name not in ("Line", "Transformer"):
                continue
            buses = elem.base_buses()
            if len(buses) < 2 or buses[0] not in self._coords or buses[1] not in self._coords:
                continue

            p1 = self._coords[buses[0]]
            p2 = self._coords[buses[1]]
            mid = QPointF((p1.x() + p2.x()) / 2, (p1.y() + p2.y()) / 2)
            perp = self._perp_offset(p1, p2, 1.0)

            is_switch = elem.properties.get("Switch", "").lower() in ("yes", "1", "true")
            is_open = elem.properties.get("is_open", "False").lower() in ("true", "yes", "1")

            if is_switch:
                label_text = f"switch ({'open' if is_open else 'closed'})"
            else:
                length_val = elem.properties.get("Length", "")
                units_val = elem.properties.get("Units", "")
                if length_val:
                    unit_name = (get_length_unit_name(int(units_val))
                                 if units_val.isdigit() else (units_val or "ft"))
                    label_text = f"{length_val} {unit_name}"
                else:
                    label_text = ""

            # Add loss label if we have element results
            loss_label = ""
            try:
                sol = getattr(self._data, "solution", {}) or {}
                elem_res = sol.get("elements", {}) or {}
                er = (elem_res.get(elem.full_name)
                      or elem_res.get(elem.full_name.lower())
                      or elem_res.get(elem.name)
                      or elem_res.get(elem.name.lower()))
                if er:
                    lk = er.get("loss_kw") or er.get("losses_kw") or er.get("kw")
                    lkv = er.get("loss_kvar") or er.get("losses_kvar") or er.get("kvar")
                    lkf = float(lk) if lk is not None else 0.0
                    lkvf = float(lkv) if lkv is not None else 0.0
                    if abs(lkf) > 1e-9 or abs(lkvf) > 1e-9:
                        loss_label = f"{lkf:.2f} kW / {lkvf:.2f} kVAR"
            except Exception:
                loss_label = ""

            if not label_text and not loss_label:
                continue
            if label_text:
                candidates = []
                for distance in (10.0, -10.0, 17.0, -17.0, 24.0, -24.0):
                    candidates.append(mid + perp * (distance * pixels))
                candidates.extend(offset_candidates(
                    mid, [(dx * pixels, dy * pixels)
                          for dx, dy in SYMBOL_LABEL_OFFSETS[:4]]))

                point, _rect = self._placer.place(label_text, candidates)
                label = LineLabel(label_text, point)
                label.setZValue(self.Z_LABEL)
                self.addItem(label)
                self._symbols[f"{elem.full_name}.label"] = label
                self._class_of_key[f"{elem.full_name}.label"] = self.class_key(elem)
                self._register_relation(f"{elem.full_name}.label", elem.full_name)
            if loss_label:
                candidates_l = []
                for distance in (34.0, -34.0, 44.0, -44.0, 26.0, -26.0):
                    candidates_l.append(mid + perp * (distance * pixels))
                candidates_l.extend(offset_candidates(
                    mid, [(dx * pixels, dy * pixels)
                          for dx, dy in SYMBOL_LABEL_OFFSETS[2:6]]))
                point_l, _rect_l = self._placer.place(loss_label, candidates_l)
                label_l = LineLabel(loss_label, point_l)
                label_l.setZValue(self.Z_LABEL)
                self.addItem(label_l)
                self._symbols[f"{elem.full_name}.label.loss"] = label_l
                self._class_of_key[f"{elem.full_name}.label.loss"] = self.class_key(elem)
                self._register_relation(f"{elem.full_name}.label.loss", elem.full_name)

        # 3) element symbol labels (loads, capacitors, sources, ...)
        for key, item in list(self._symbols.items()):
            if key.endswith(".label") or key.endswith(".connector"):
                continue
            if key.startswith("Bus.") or not hasattr(item, "set_label_position"):
                continue
            if not getattr(item, "_label", ""):
                continue
            anchor = item.scenePos()
            candidates = offset_candidates(
                anchor,
                [(dx * pixels, dy * pixels) for dx, dy in SYMBOL_LABEL_OFFSETS])
            point, _rect = self._placer.place(item._label, candidates)
            item.set_label_position(point, None)

    def _reserve_symbol_rects(self, pixels: float) -> None:
        """Reserve space for bus dots, badges and element symbols."""
        for key, item in self._symbols.items():
            if key.endswith(".label") or key.endswith(".connector"):
                continue
            if isinstance(item, BusSymbol):
                radius = SCREEN_R * pixels
                self._placer.reserve(QRectF(item.pos().x() - radius,
                                            item.pos().y() - radius,
                                            radius * 2, radius * 2))
            elif isinstance(item, RegControlBadge):
                radius = item._size * pixels
                self._placer.reserve(QRectF(item.scenePos().x() - radius,
                                            item.scenePos().y() - radius,
                                            radius * 2, radius * 2))
            else:
                size = getattr(item, "_size", 10) * pixels
                center = item.scenePos()
                self._placer.reserve(QRectF(center.x() - size, center.y() - size,
                                            size * 2, size * 2))
            # Keep the label clear of the transformer circles as well.
            if isinstance(item, TransformerSymbol):
                radius = (item._circle_r + 4) * pixels
                center = item.scenePos()
                self._placer.reserve(QRectF(center.x() - radius, center.y() - radius,
                                            radius * 2, radius * 2))

    def mousePressEvent(self, event):
        scene_pos = event.scenePos()
        for item in self.items(scene_pos):
            if item in self._item_to_element:
                elem = self._item_to_element[item]
                self.element_selected.emit(elem)
                break
        super().mousePressEvent(event)

    # ------------------------------------------------------------- visibility
    def class_keys(self) -> list[str]:
        """All visibility keys present in the scene (sorted, Buses first)."""
        keys = set(self._class_of_key.values())
        keys.discard("__connector__")
        ordered = sorted(keys)
        ordered.sort(key=lambda k: (k != "Bus", k))
        return ordered

    def class_counts(self) -> dict[str, int]:
        """Number of *elements* per visibility key (not counting label items)."""
        counts: dict[str, int] = {}
        for key, cls in self._class_of_key.items():
            if key.endswith(".label") or cls == "__connector__":
                continue
            counts[cls] = counts.get(cls, 0) + 1
        return counts

    def element_keys(self) -> dict[str, list[str]]:
        """Map each class key to the element keys under it."""
        grouped: dict[str, list[str]] = {}
        for key, cls in self._class_of_key.items():
            if key.endswith(".label") or key.endswith(".connector"):
                continue
            if cls == "__connector__":
                continue
            grouped.setdefault(cls, []).append(key)
        for keys in grouped.values():
            keys.sort()
        return grouped

    def _items_of(self, key: str) -> list[QGraphicsItem]:
        """The item plus everything that must follow it (labels, connectors)."""
        items = []
        base = self._symbols.get(key)
        if base is not None:
            items.append(base)
        label = self._symbols.get(f"{key}.label")
        if label is not None:
            items.append(label)
        connector = self._symbols.get(f"{key}.connector")
        if connector is not None:
            items.append(connector)
        return items

    def is_class_visible(self, class_key: str) -> bool:
        return self._visible_classes.get(class_key, True)

    def is_element_visible(self, key: str) -> bool:
        return self._element_visibility.get(key, True)

    def set_class_visible(self, class_key: str, visible: bool,
                          emit: bool = True) -> None:
        """Show/hide every element of a class (Bus, Line, Switch, Load, ...)."""
        self._visible_classes[class_key] = visible
        for key, cls in self._class_of_key.items():
            if cls != class_key:
                continue
            if key.endswith(".label") or key.endswith(".connector"):
                continue
            self._element_visibility[key] = visible
            for item in self._items_of(key):
                item.setVisible(visible)
        if emit:
            self.layer_visibility_changed.emit(class_key, visible)

    def toggle_class(self, class_name: str, visible: bool):
        """Backwards-compatible alias for :meth:`set_class_visible`."""
        self.set_class_visible(class_name, visible)

    def set_element_visible(self, key: str, visible: bool,
                            emit: bool = True) -> None:
        """Show/hide exactly one element (and its label + connector)."""
        self._element_visibility[key] = visible
        for item in self._items_of(key):
            item.setVisible(visible)
        # Related items (e.g. a regulator badge attached to a transformer) follow
        # the element they belong to only when the class itself is hidden.
        cls = self._class_of_key.get(key)
        if emit and cls:
            self.layer_visibility_changed.emit(key, visible)

    def set_layer_visibility_all(self, visible: bool) -> None:
        for class_key in self.class_keys():
            if class_key == "Bus" and not visible:
                # Buses stay visible: hiding them hides the whole topology.
                continue
            self.set_class_visible(class_key, visible, emit=False)
        self.layer_visibility_changed.emit("*", visible)

    def element_visibility_snapshot(self) -> dict[str, bool]:
        return dict(self._element_visibility)

    def apply_visibility_snapshot(self, snapshot: dict[str, bool]) -> None:
        for key, visible in snapshot.items():
            if key in self._class_of_key:
                self.set_element_visible(key, visible, emit=False)


    def fit_to_view(self):
        if self.items():
            rect = self.itemsBoundingRect()
            self.setSceneRect(rect)
            self.update()

    def center_on_element(self, elem: ElementInfo | BusInfo):
        """Center the view on an element and highlight it. Returns scene pos."""
        name = elem.full_name if hasattr(elem, "full_name") else f"Bus.{elem.name}"
        symbol = self._symbols.get(name)
        if symbol:
            self.clear_highlight()
            symbol.highlighted = True
            symbol.update()
            return symbol.scenePos()
        return QPointF(0, 0)

    def get_symbol(self, full_name: str) -> QGraphicsItem | None:
        return self._symbols.get(full_name)

    def highlight_element(self, full_name: str, highlighted: bool = True):
        symbol = self._symbols.get(full_name)
        if symbol:
            self.clear_highlight()
            symbol.highlighted = highlighted
            symbol.update()

    def clear_highlight(self):
        for symbol in self._symbols.values():
            if hasattr(symbol, "highlighted"):
                symbol.highlighted = False
                symbol.update()

    def clear_selection(self):
        for item in self.selectedItems():
            item.setSelected(False)


class CircuitView(QGraphicsView):
    def __init__(self, scene: CircuitScene, parent=None):
        super().__init__(scene, parent)
        self.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.ViewportAnchor.AnchorViewCenter)
        self.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        self.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
        self.setAcceptDrops(True)
        self._coord_callback = None

    def drawBackground(self, painter, rect):
        painter.save()
        palette = colors()
        painter.setBrush(QBrush(palette["background"]))
        painter.setPen(QPen(Qt.PenStyle.NoPen))
        painter.drawRect(rect)

        grid_pen = QPen(palette["grid"], 0, Qt.PenStyle.DotLine)
        grid_pen.setCosmetic(True)
        painter.setPen(grid_pen)
        scene_rect = self.sceneRect()
        grid_size = 50
        x = scene_rect.x() / grid_size * grid_size
        while x <= scene_rect.right():
            painter.drawLine(x, scene_rect.top(), x, scene_rect.bottom())
            x += grid_size
        y = scene_rect.y() / grid_size * grid_size
        while y <= scene_rect.bottom():
            painter.drawLine(scene_rect.left(), y, scene_rect.right(), y)
            y += grid_size

        # Friendly hint on the blank startup grid
        if not self.scene().items():
            painter.setPen(QPen(palette["empty_hint"]))
            painter.setFont(QFont("DejaVu Sans", 11))
            painter.drawText(rect, Qt.AlignmentFlag.AlignCenter,
                             "No circuit loaded\n\n"
                             "File ▸ Open…  (Ctrl+O)  or  File ▸ Open Sample")
        painter.restore()

    def set_cursor_callback(self, callback):
        self._coord_callback = callback

    def wheelEvent(self, event):
        zoom_in = event.angleDelta().y() > 0
        zoom_factor = 1.25 if zoom_in else 0.8
        self.scale(zoom_factor, zoom_factor)

    def fit_to_window(self):
        if self.scene().items():
            self.fitInView(self.scene().itemsBoundingRect(), Qt.AspectRatioMode.KeepAspectRatio)
        else:
            self.setSceneRect(-500, -500, 2000, 2000)
            self.resetTransform()
            self.scale(1.0, 1.0)

    def center_on_element(self, elem):
        scene_pos = self.scene().center_on_element(elem)
        self.centerOn(scene_pos)

    def mouseMoveEvent(self, event):
        scene_pos = self.mapToScene(event.pos())
        if self._coord_callback:
            self._coord_callback(scene_pos.x(), scene_pos.y())
        super().mouseMoveEvent(event)

    def contextMenuEvent(self, event):
        item = self.scene().itemAt(self.mapToScene(event.pos()), QTransform())
        if item and hasattr(self.scene(), "_item_to_element") and item in self.scene()._item_to_element:
            elem = self.scene()._item_to_element[item]
            menu = QMenu()
            name = elem.full_name if hasattr(elem, "full_name") else elem.name
            menu.addAction(name)
            menu.addSeparator()
            copy_action = QAction("Copy name", self)
            copy_action.triggered.connect(lambda: self._copy_name(elem))
            menu.addAction(copy_action)
            menu.exec(event.globalPos())
        else:
            super().contextMenuEvent(event)

    def _copy_name(self, elem):
        from PySide6.QtGui import QClipboard
        from PySide6.QtWidgets import QApplication
        cb = QApplication.clipboard()
        name = elem.full_name if hasattr(elem, "full_name") else elem.name
        cb.setText(name)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_F:
            self.fit_to_window()
        super().keyPressEvent(event)


def phase_color(phases: int) -> QColor:
    colors = {1: QColor("#3498DB"), 2: QColor("#9B59B6"), 3: QColor("#7F8C8D")}
    return colors.get(phases, QColor("#7F8C8D"))


def bus_color(voltage_pu: float) -> str:
    if voltage_pu < V_VIOLATION_LOW:
        return "#E74C3C"
    if voltage_pu > V_VIOLATION_HIGH:
        return "#F39C12"
    return "#27AE60"


# Backwards-compatible aliases
ScreenItem = _ScreenPixmapItem
RegControlSymbol = RegControlBadge
