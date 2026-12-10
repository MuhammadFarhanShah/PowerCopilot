"""The one-line editor window — ROADMAP step 6, the shell.

An empty ETAP-style window: menu bar, toolbars, the System Manager and Message Log
docks, a status bar carrying a zoom slider, and a live gridded canvas you can pan
and zoom. Nothing can be placed on it yet — that is step 8 — and nothing can be
wired, which is step 9. This step is deliberately the boring part, and it exists so
that every step after it has somewhere to put things.

`app/main_window.py` is the older read-only viewer. It is left in place rather than
deleted: the owner is updating the parts this replaces, and a file that has to be
un-deleted to reconnect something is a worse problem than a file still here.
`main.py` routes to THIS window; nothing else changed.

Architecture follows the survey's accepted §C2: `QGraphicsScene` / `QGraphicsView`
with custom items, `QUndoStack` for undo, `QTableView` for tables, a hand-rolled
property dock. No new dependency.
"""
from __future__ import annotations

import html
import math
import time
from pathlib import Path

from PySide6.QtCore import QLineF, QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import (
    QAction, QActionGroup, QColor, QFont, QKeySequence, QPainter, QPen, QTransform,
    QUndoStack,
)
from PySide6.QtWidgets import (
    QDockWidget,
    QFileDialog,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QGraphicsView,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QSlider,
    QToolBar,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

# The ONE colour set (R14). Nothing in this file names a colour.
from app import colors
from app.commands import (
    AddSymbol,
    ClearCanvas,
    ConnectEdge,
    RelayoutSymbols,
    DeleteSymbols,
    DeleteWires,
    MoveSymbols,
    SetParam,
)
from app.items_edge import route
from app.palette import DISPLAY_NAMES, MIME_TYPE, PALETTE_ORDER, PalettePanel
from app.overlays import (AIPlacementOverlay, ConnectHintOverlay, HoverOverlay, VoltageOverlay, badges_for, extremes)
from app.dialogs.transformer_dialog import TransformerDialog
from app.dialogs.load_dialog import LoadDialog
from app.dialogs.capacitor_dialog import CapacitorDialog
from app.dialogs.generator_dialog import GeneratorDialog
from app.dialogs.vsource_dialog import VsourceDialog
from app.dialogs.line_dialog import LineDialog
from app.properties import PropertiesDialog, PropertiesPanel
from app.scene import CircuitScene
from app.symbols import SymbolItem
from app.items_edge import WireItem
from app.ai_dock import _LOADING_TOOLS, AIDock, TurnBlocked
from app.ai_settings import load_cloud_keys
from app.ai_sync import (
    EMPTY,
    INVALID,
    READY,
    READY_AI_MODIFIED,
    STATE_EXPLANATION,
    NEEDS_COMPILE,
    readiness,
    turn_context_sentence,
)
from core.ai_context import build_grid_digest, format_digest
from core.report_export import (
    qsts_to_csv,
    skill_report_to_html,
    skill_report_to_json,
)
from core.profiles import import_profile_csv
from app.ai_snapshot import (
    SNAPSHOT_REL_PATH,
    SnapshotError,
    discard_stale_snapshot,
    snapshot_path,
    write_snapshot,
)
from app.api_key_dialog import ApiKeyDialog
from app import window_settings
from core.designer.autolayout import TOP_DOWN, autolayout

#: Scene units between grid lines, before zoom. Ten keeps every symbol on the same
#: lattice the auto-layout snaps to, so a laid-out drawing and a hand-drawn one share
#: a grid rather than merely looking similar.
GRID_SPACING = 10.0

#: How far one step of the zoom slider moves. The slider runs -100..100, so the
#: scale is a power of ZOOM_STEP about 1.0, which makes zooming feel the same at
#: every level instead of accelerating oddly.
ZOOM_STEP = 1.05

#: Zoom limits, as a multiple. Below MIN_ZOOM the drawing is a smudge; above
#: MAX_ZOOM a single grid dot is a screenful. 2% and 800% are the limits the owner
#: asked for (PHASE 1a).
MIN_ZOOM = 0.02
MAX_ZOOM = 8.0

#: How far the slider travels, in steps, from unity to each limit.
#:
#: Derived rather than written down, so the slider and the limits are the same
#: fact computed from each other and cannot disagree. The two ends are NOT
#: symmetric: 800% is 43 steps up from 100% but 2% is 80 steps down, because the
#: scale is a power of ZOOM_STEP. Saying "±100" (the first draft) meant most of the
#: slider travelled somewhere the limits forbade.
SLIDER_MAX = int(round(math.log(MAX_ZOOM) / math.log(ZOOM_STEP)))   # 43
SLIDER_MIN = int(round(math.log(MIN_ZOOM) / math.log(ZOOM_STEP)))   # -80

#: PHASE 1a - the wheel. One notch is 120 angleDelta units and scales by 1.15;
#: a touchpad reports fractions of a notch (e.g. 30 -> 1.15 ** 0.25), so the zoom
#: is proportional to the gesture instead of a fixed hop per event.
WHEEL_ZOOM_BASE = 1.15

#: Multiplier applied to the wheel exponent. "Slow"/"Fast" are for people who
#: find the default too jumpy or too sluggish; the exact factors are arbitrary and
#: only relative to each other matter.
ZOOM_SPEEDS = {"Slow": 0.5, "Normal": 1.0, "Fast": 2.0}
DEFAULT_ZOOM_SPEED = "Normal"

#: How far one arrow-key press moves the view, in viewport pixels. Shift is
#: PAN_KEY_MULTIPLIER times that.
PAN_KEY_STEP = 40.0
PAN_KEY_MULTIPLIER = 4.0

#: Margin around the circuit's bounding box, in scene units, for the scene rect
#: (PHASE 1c) and for Fit (PHASE 1d, as a fraction below).
SCENE_MARGIN = 100.0
FIT_MARGIN = 0.05

#: Clamp for panning (PHASE 1c): at least this fraction of the circuit's box must
#: stay on screen, so a stray drag can never lose the drawing entirely - capped by
#: the viewport, because a zoomed-in view cannot show a fifth of a box it is inside.
MIN_VISIBLE_FRACTION = 0.2

#: The extent of the drawn world is now `CircuitScene.WORLD` - the scene that draws the
#: grid owns it, and a second copy here was free to drift.

#: The directory the process STARTED in, captured before anything can move it.
#:
#: `opendssdirect` changes the process working directory into the circuit's own
#: directory as soon as it loads one, so `Path("circuits/13Bus/x.dss").resolve()`
#: after a solve resolves against the wrong place - and `Path.cwd()` at the time
#: a File > Open arrives is no longer the directory the user launched from. A
#: relative path in this program has always meant "relative to where you ran the
#: program", so that is what it keeps meaning. See `EditorWindow._resolve_path`.
STARTUP_CWD = Path.cwd()

#: Width of the Properties / AI tab group on the right.
DOCK_WIDTH = 230

#: Width of the slim palette dock (R5 / U3). Two columns of 22 px icons with
#: 2 px spacing and 2 px margins each side = 2*22+2+4 = 50 px; add 10 px for
#: the QDockWidget chrome (title bar border) and the vertical scrollbar track.
#: 60 px = 3.1% of 1920, well inside the R8 5-6% target.
PALETTE_DOCK_WIDTH = 60

#: Height of the bottom strip the Message Log takes, in pixels. The owner asked for
#: a window that opens with the log and the canvas, not with the log eating a third
#: of the screen, so the number is fixed rather than left to Qt's share of whatever
#: size hints the panes happen to report. 180 px is 16.7% of a 1080 px window - the
#: 15-18% the plan asks for - and 20% of the 900 px default `resize()` above, which
#: is the strip the log had before it shared a dock with the script.
LOG_DOCK_HEIGHT = 180


#: The one short status line per readiness state (decision D1), and the colour
#: it is shown in. Both come from `app/ai_sync.py`, which owns the state names;
#: this table only maps a state to a sentence and a colour. Keeping it here
#: rather than inside the method means the status bar and the gate cannot
#: disagree about what any state says.
#:
#: The red engine-mismatch branch is KEPT VERBATIM from before this chunk -
#: it is on the owner's KEEP list, and `tests/test_ai_engine_warning.py` pins
#: its exact wording - so it is not reworded with the other three. Only the
#: ordinary snapshot states are reworded: the old wording named a menu action
#: and a keyboard step that no longer exist.
_STATUS_LINES: dict[str, tuple[str, str]] = {
    EMPTY: (
        "AI: nothing to see - the drawing has not been given to the AI yet",
        colors.AI_STATUS_PENDING.name(),
    ),
    INVALID: (
        "AI: drawing has problems - a question is not sent until they are fixed",
        colors.AI_STATUS_PENDING.name(),
    ),
    NEEDS_COMPILE: (
        "AI: will refresh when you ask",
        colors.AI_STATUS_PENDING.name(),
    ),
    READY: (
        "AI: up to date",
        colors.AI_STATUS_CURRENT.name(),
    ),
    READY_AI_MODIFIED: (
        "The engine no longer matches the drawing. "
        "AI changes are not saved to the drawing.",
        colors.AI_STATUS_ALERT.name(),
    ),
}


def zoom_for_slider(value: int) -> float:
    """Slider position to a scale factor.

    Positions beyond the slider's travel clamp to the end stop rather than
    extrapolating, so a stale value from anywhere still lands on a legal scale.
    """
    steps = max(SLIDER_MIN, min(SLIDER_MAX, value))
    return max(MIN_ZOOM, min(MAX_ZOOM, ZOOM_STEP ** steps))


class EditorView(QGraphicsView):
    """Pan with a drag on bare canvas or the middle button; zoom with the wheel
    or the status-bar slider.

    The pointer says which: an open hand over bare grid, the normal arrow over a
    symbol, a closed hand while the drag is actually happening. Left-dragging a
    symbol moves the symbol, so panning is only offered where there is nothing to
    move - which is also exactly where the hand is shown, and the press answers the
    same question the cursor answered.

    Also the drop target for the palette (step 8). It reports what the user did -
    dropped a symbol, clicked empty canvas - and lets the window decide, because the
    window owns the undo stack.
    """

    #: A palette drag was dropped here: (node kind, scene position).
    symbol_dropped = Signal(str, QPointF)
    #: The user left-clicked without dragging: (scene position).
    left_clicked_at = Signal(QPointF)
    #: U4: the user double-clicked something. Carries the item under the pointer,
    #: or None for bare canvas. The window opens the properties window from this,
    #: so the view reports WHAT was hit and the window decides what to do - the
    #: same division of labour as `symbol_dropped`.
    item_double_clicked = Signal(object)

    def __init__(self, scene: CircuitScene) -> None:
        super().__init__(scene)
        # Last pointer position in scene coordinates, for the pending-wire preview.
        # None until the pointer has moved; drawForeground falls back to the viewport
        # centre so a preview drawn before the first move still has somewhere to point.
        self._last_mouse_scene: QPointF | None = None
        # Full-viewport repaint. With Qt's default partial update, dragging a symbol
        # left copies of it behind along the path: the area it vacates is only
        # repainted if the item index still believes something covers it, and a symbol
        # mid-move does not. This is the documented remedy and costs nothing at the
        # size of a one-line diagram. It is also the square that appeared around a
        # symbol mid-drag: the same repaint bug, not a real selection frame.
        # Mouse tracking, or the blue connection dots never appear. Without it Qt only
        # delivers mouseMoveEvent while a button is HELD, so `hint_changed` fired only
        # during a drag and the terminal dots were invisible the rest of the time. The
        # dots are a hover affordance and need hover events.
        self.setMouseTracking(True)
        self.setViewportUpdateMode(QGraphicsView.ViewportUpdateMode.FullViewportUpdate)
        self.setRenderHint(QPainter.Antialiasing, True)
        self.setDragMode(QGraphicsView.RubberBandDrag)
        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.AnchorViewCenter)
        # PHASE 1c: the scroll bars now MATCH the scene rect, which is the circuit's
        # bounding box plus a margin (`CircuitScene.refresh_scene_rect`). They were
        # turned off before because the world was a fixed 200 000-unit square and the
        # bars could only ever sit at zero; with the rect sized to the drawing they
        # are a real readout of where the circuit sits.
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        # Arrow keys and Space reach the view only if it can take focus.
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._panning = False
        self._pan_origin = QPointF()
        self._press_pos = QPointF()
        self._was_drag = False
        #: PHASE 1b - Space is a momentary modifier: Space + left-drag pans, even
        #: over a symbol, where a plain left-drag would move the symbol.
        self._space_down = False
        #: PHASE 1a - the wheel exponent multiplier, set from the saved preference.
        self.zoom_speed = ZOOM_SPEEDS[DEFAULT_ZOOM_SPEED]
        #: The pointer in viewport coordinates, or None before it has moved. Kept
        #: alongside `_last_mouse_scene` because `itemAt` wants viewport points.
        self._last_mouse_view = None
        #: Whether a placement tool is in hand. False means the next click on bare
        #: canvas pans; True means it places a symbol, and the view must not take
        #: that click for itself. The window sets this from its own armed state;
        #: it is a plain attribute rather than a signal because a hover and a press
        #: both need it and neither should pay for a queued connection.
        self.tool_armed = False
        #: U4: DRAG mode when True, SELECT mode when False.
        #:
        #: The owner's top-bar toggle. SELECT is the default because it is what an
        #: editor is for: drag a symbol to move it, drag across bare canvas to
        #: rubber-band a selection, click to select. DRAG turns a left-drag
        #: anywhere into a pan of the view and shows the open hand.
        #:
        #: Before U4 this window had only DRAG behaviour, so left-dragging bare
        #: canvas always panned and the only way to select a region was to hold
        #: Space. A plain attribute, for the same reason as `tool_armed`: a hover
        #: and a press both read it, and neither should pay for a queued signal.
        #:
        #: The DEFAULT is deliberately False (SELECT). The owner was asked and
        #: chose it.
        self.drag_mode_canvas = False
        self.zoom_changed = None  # set by the window
        # (symbol, terminal) while a wire is being drawn, else None.
        self._preview_wire = None

    def set_preview_wire(self, wire) -> None:
        """Set or clear the in-progress wire, drawn as a dashed preview."""
        self._preview_wire = wire
        self.viewport().update()

    def drawForeground(self, painter: QPainter, rect: QRectF) -> None:  # noqa: N802
        """The wire being drawn, from its terminal to the mouse.

        Drawn in the foreground rather than as a scene item: it must take no part in
        hit testing, selection or the undo history, and it disappears the instant the
        click lands. An item would need adding and removing to say that.
        """
        super().drawForeground(painter, rect)
        if not self._preview_wire:
            return
        symbol, terminal = self._preview_wire
        start = symbol.mapToScene(symbol.terminal(terminal))
        # Cosmetic like every other circuit stroke (U6 item 4), dashed to say
        # "provisional" - the same colour family as `WIRE_PENDING`.
        pen = colors.circuit_pen(colors.WIRE_PENDING)
        pen.setStyle(Qt.DashLine)
        painter.setPen(pen)
        painter.setBrush(Qt.NoBrush)
        points = route(start, self.preview_end())
        for a, b in zip(points, points[1:]):
            painter.drawLine(QLineF(a, b))

    def preview_end(self) -> QPointF:
        """The scene point the rubber-band wire currently points at.

        The SNAP, not the raw pointer. The click lands on the nearest terminal, so a
        rubber band that stops at the pointer disagrees with the click about where
        the wire will go - and with a deliberately generous tolerance that gap is
        wide enough to be the difference between "it took my nearby click" and "it
        ignored it". Aiming the preview at the terminal the click will actually take
        is what makes the slack discoverable instead of surprising.

        A method rather than a line inside `drawForeground` so it can be asked
        directly: "where will this wire land?" is a question a test can check, and
        asserting on a painted path is not.
        """
        fallback = (self._last_mouse_scene
                    or self.mapToScene(self.viewport().rect().center()))
        snapped = self.terminal_under_pointer(self._last_mouse_view)
        return snapped[2] if snapped is not None else fallback

    #: Emitted with a scene point on every pointer move, and with None when the
    #: pointer leaves the canvas. The window listens and moves the blue dots.
    hint_changed = Signal(object)

    def leaveEvent(self, event) -> None:
        # The dots say "your pointer is here". Once it has left the canvas that is no
        # longer true, and stale dots read as "you can connect here" about a place
        # nobody is pointing at.
        self._reset_pan_cursor()
        super().leaveEvent(event)
        self.hint_changed.emit(None)

    # --- the drag cursor ------------------------------------------------------

    #: The cursor shown over bare grid: an open hand, which is the universal "you
    #: can pick this up and move it". On bare canvas the canvas itself is the thing
    #: that moves, so the hand is honest here in a way it would not be over a symbol.
    PAN_CURSOR = Qt.OpenHandCursor

    def _over_item(self, viewport_pos) -> bool:
        """True when something on the canvas is under `viewport_pos`.

        Deliberately asks `itemAt`, the same question a click asks, so the cursor
        and the press handler agree on what "empty" means. Two separate notions of
        empty would produce a hand over a symbol and vice versa.

        `QGraphicsView.itemAt` takes a point in **viewport** coordinates, not scene
        ones. Passing scene coordinates compiles, runs and silently returns None for
        every position - which is exactly what happened: the hand showed over
        symbols and left-dragging a symbol panned the canvas instead of moving it.
        `hoverMoveEvent` is therefore used to get the viewport point, rather than
        mapping the tracked scene point back.
        """
        if viewport_pos is None:
            return False
        return self.itemAt(QPointF(viewport_pos).toPoint()) is not None

    def _reset_pan_cursor(self) -> None:
        """Restore the cursor to what the pointer is actually over.

        Called on every move and on leaving the canvas, so the hand cannot be left
        behind over a symbol or after the pointer has gone. Unsetting rather than
        setting is what lets the arrow come back: an explicit `setCursor` would pin
        the shape and would need clearing again somewhere else.

        With a placement tool armed there is no hand at all: the next click drops a
        symbol, and a hand saying "you can drag me" would be telling the truth about
        the wrong thing. The normal cross arrow goes back, which is what a click-
        to-place tool has always used in this window.

        U4: the hand is also a promise about which MODE this is. In SELECT mode a
        left-drag on bare canvas rubber-bands a selection, it does not move the
        view, so showing the open hand there would be a lie. The hand appears only
        in DRAG mode, over BARE canvas, and while Space is held.
        """
        if self._panning or self._last_mouse_view is None:
            return
        over_item = self._over_item(self._last_mouse_view)
        if self.tool_armed or over_item or not self._canvas_drag_promises_pan():
            self.unsetCursor()
        elif self.isEnabled():
            self.setCursor(self.PAN_CURSOR)

    def _canvas_drag_promises_pan(self) -> bool:
        """True when a left-drag over BARE canvas would actually pan the view.

        One question, asked in one place, because three places need the same
        answer and disagreeing is how you get a hand over a place where dragging
        selects: the cursor (what the user is promised), the press handler (what
        the press actually does), and the tests. U4 added the mode condition here;
        the other two call this.

        Callers must have already excluded "over a symbol" - a drag on a symbol
        moves the symbol in BOTH modes, so the hand must not appear there even in
        DRAG mode. That exclusion is `_over_item`, and it is why this method takes
        no position argument.
        """
        if self._space_down:
            return True      # Space has always meant "pan", in either mode
        return bool(self.drag_mode_canvas)

    def keyPressEvent(self, event) -> None:  # noqa: N802 - Qt naming
        """PHASE 1b: Space arms a pan; the arrow keys pan on their own.

        Arrow keys move the view by a fixed number of screen pixels (Shift = 4x),
        so the drawing moves the same distance on screen at any zoom, which is what
        "nudge it over a bit" means.
        """
        key = event.key()
        if key == Qt.Key.Key_Space:
            self._space_down = True
            event.accept()
            return
        step = PAN_KEY_STEP * (PAN_KEY_MULTIPLIER
                               if event.modifiers() & Qt.KeyboardModifier.ShiftModifier
                               else 1.0)
        if key == Qt.Key.Key_Left:
            self.pan_by(step, 0)
        elif key == Qt.Key.Key_Right:
            self.pan_by(-step, 0)
        elif key == Qt.Key.Key_Up:
            self.pan_by(0, step)
        elif key == Qt.Key.Key_Down:
            self.pan_by(0, -step)
        else:
            super().keyPressEvent(event)
            return
        event.accept()

    def keyReleaseEvent(self, event) -> None:  # noqa: N802 - Qt naming
        if event.key() == Qt.Key.Key_Space:
            self._space_down = False
            event.accept()
            return
        super().keyReleaseEvent(event)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MiddleButton:
            self._begin_pan(event.position())
            event.accept()
            return
        if event.button() == Qt.LeftButton and self._space_down:
            # PHASE 1b: Space held means "pan", even over a symbol, where the left
            # button would otherwise move the symbol.
            self._begin_pan(event.position())
            event.accept()
            return
        if event.button() == Qt.LeftButton:
            self._press_pos = event.position()
            self._was_drag = False
            # Pressing on bare grid starts a pan ONLY in DRAG mode. Pressing on a
            # symbol does not: a press there is a selection or the start of a move,
            # and turning it into a pan is how a one-line editor eats clicks. The
            # cursor is the promise, so the press answers the same question the
            # cursor answered - which is why both go through
            # `_canvas_drag_promises_pan` rather than testing the mode separately.
            #
            # U4: in SELECT mode a left-drag on bare canvas falls through to Qt,
            # which rubber-bands a selection. That is the whole point of the toggle:
            # before it, dragging a box across a region you wanted to select panned
            # the canvas out from under you instead.
            #
            # The exception is when a placement tool is armed. With a tool in hand
            # the user's next click means PLACE, and panning on it would make
            # placement impossible: the pan consumes the press, so the click that
            # would have dropped the symbol never reaches `_on_canvas_click`. The
            # view is told which tool is armed via `tool_armed`, and it hands the
            # press straight back in that case - no pan, no hand cursor.
            #
            # The second exception is a press aimed at a TERMINAL. The Wire tool is
            # the default and `_arm_connection` deliberately clears `tool_armed`, so
            # without this a press beside a terminal on bare grid met the pan
            # conditions below: the pan ate the press, the release returned early
            # through the `_panning` branch, and `_on_canvas_click` never ran. The
            # symptom was "I have to click the terminal exactly" - the tolerance
            # existed and simply could not be used anywhere the pan could start.
            if (self.tool_armed is False
                    and not self._over_item(event.position())
                    and not self._near_a_wireable_terminal(event.position())
                    and self._canvas_drag_promises_pan()):
                self._begin_pan(event.position())
                event.accept()
                return
        super().mousePressEvent(event)

    def _begin_pan(self, pos: QPointF) -> None:
        self._panning = True
        self._pan_origin = pos
        self.setCursor(Qt.ClosedHandCursor)

    def mouseMoveEvent(self, event) -> None:
        """ONE mouseMoveEvent, doing all four jobs.

        This class used to define this method TWICE. Python keeps the second definition
        and silently discards the first, so the version that actually ran did the
        panning and the drag-vs-click test but NOT the two lines that make the pointer
        visible to the rest of the program:

            self._last_mouse_scene = self.mapToScene(...)
            self.hint_changed.emit(self._last_mouse_scene)

        That is why the blue connection dots never appeared, why the hover card never
        appeared, and why the pending-wire preview still aimed at the centre of the
        viewport. One shadowed method, three unrelated-looking symptoms, all fixed by
        having a single definition that does everything.
        """
        # Where the pointer is, always - including while panning, so the preview and
        # the dots follow the cursor during a pan too. Both forms are kept because
        # the two consumers need different ones: `_last_mouse_scene` is what the
        # dots and the hover card want, and `_last_mouse_view` is what `itemAt`
        # wants, because itemAt does not speak scene coordinates.
        self._last_mouse_scene = self.mapToScene(event.position().toPoint())
        self._last_mouse_view = QPointF(event.position())

        if self._panning:
            delta = event.position() - self._pan_origin
            self._pan_origin = event.position()
            self.pan_by(delta.x(), delta.y())
            event.accept()
            self.hint_changed.emit(self._last_mouse_scene)
            return
        # Nothing is pressed, so the pointer is only hovering: this is where the
        # hand appears over bare grid and the arrow returns over a symbol.
        if not event.buttons():
            self._reset_pan_cursor()
        # Anything that moved more than a few pixels is a drag, not a click. Without
        # this, releasing at the end of a rubber-band selection would also place the
        # armed symbol, which is maddening.
        if not self._was_drag and event.buttons() & Qt.LeftButton:
            if (event.position() - self._press_pos).manhattanLength() > 4:
                self._was_drag = True
        super().mouseMoveEvent(event)
        # The signal the blue dots and the hover card listen to.
        self.hint_changed.emit(self._last_mouse_scene)

    def pan_by(self, dx: float, dy: float) -> None:
        """Move the drawing by a drag measured in viewport pixels.

        The scroll bars do the moving. They are in device pixels, so a 10-pixel
        drag scrolls exactly 10 pixels at any zoom, and unlike `translate` - which
        Qt folds straight back into the scroll bars and cancels - the movement
        sticks. (That cancellation is why the pan read as working: the tests that
        pinned it drove a view whose scene had been garbage-collected, leaving the
        bars with no range at all, and in that one state `translate` is the only
        mechanism Qt will honour.)

        So the bars go first and the transform is the fallback: a view with nothing
        to scroll - no scene attached, or a scene rect the viewport already fills -
        still pans, because an axis the bars cannot move at all is paid for with
        `translate`. An axis whose bars *can* move is left alone: they stop at the
        end of the scene rect, and that end stop is the boundary of the world.

        `translate` adds the offset rather than subtracting it, so dragging right
        slides the paper right, which puts the scene point that was to the left of
        centre under the cursor. The remainder is in scene units, because a
        transform speaks scene units: 10 pixels at half zoom is 20 units.

        PHASE 1c: if the move would push the circuit more than
        `MIN_VISIBLE_FRACTION` off screen, it is undone - bars and transform both.
        However far the user drags, at least a fifth of the circuit's box stays in
        view.
        """
        scale = self.transform().m11() or 1.0
        bars = (self.horizontalScrollBar(), self.verticalScrollBar())
        parked = tuple(bar.value() for bar in bars)
        before_transform = QTransform(self.transform())
        centre = self.viewport().rect().center()
        before = self.mapToScene(centre)
        for bar, delta in zip(bars, (dx, dy)):
            # A bar with range is the real mechanism: it moves the view in device
            # pixels and stops at the end of the scene rect, which is as far as
            # there is anywhere to go. A bar with no range - minimum == maximum,
            # because no scene is attached or the rect already fits the viewport -
            # is a no-op, and its axis falls through to the transform below.
            if bar.minimum() != bar.maximum():
                bar.setValue(round(bar.value() - delta))
        after = self.mapToScene(centre)
        # Only an axis the bars could not move at all has anything still owed to
        # the view. A bar that is merely *at* its end stop has nothing to give on
        # purpose, and paying that with `translate` would push the view off the
        # scene rect into blank canvas.
        owed = QPointF((before.x() - after.x()) - dx / scale,
                       (before.y() - after.y()) - dy / scale)
        if bars[0].minimum() != bars[0].maximum():
            owed.setX(0.0)
        if bars[1].minimum() != bars[1].maximum():
            owed.setY(0.0)
        if owed.x() or owed.y():
            self.translate(-owed.x(), -owed.y())
        if not self._content_visible_enough():
            bars[0].setValue(parked[0])
            bars[1].setValue(parked[1])
            self.setTransform(before_transform)

    def _content_visible_enough(self, minimum: float = MIN_VISIBLE_FRACTION) -> bool:
        """True when at least `minimum` of the circuit's box is still on screen.

        The fraction is capped by what the screen can actually hold. Zoomed in, the
        box is far bigger than the viewport, so "a fifth of it" is more than the
        view could ever show: without the cap the clamp would reject every pan at
        400 %, freezing the drawing exactly where the user is working. The cap
        turns the rule into "the drawing still covers the view" there, which keeps
        the pan alive without ever letting it drift off into blank canvas.
        """
        scene = self.scene()
        rect = (scene.content_rect() if isinstance(scene, CircuitScene)
                else self.sceneRect())
        if rect.isEmpty():
            return True
        visible = self.mapToScene(self.viewport().rect()).boundingRect()
        overlap = rect.intersected(visible)
        if overlap.isEmpty():
            return False
        tolerance = 1e-6
        need_w = min(minimum * rect.width(), visible.width())
        need_h = min(minimum * rect.height(), visible.height())
        return (overlap.width() + tolerance >= need_w
                and overlap.height() + tolerance >= need_h)

    def _refresh_scene_rect(self) -> None:
        """Re-measure the scene rect for the scale and viewport we now have (PHASE 1c).

        `CircuitScene.refresh_scene_rect` sizes the box from the drawing, in scene
        units, but how much room that box needs to stay pannable depends on how big
        the viewport is and how far the view is zoomed in. So every zoom and every
        resize has to ask again, or the scroll bars keep describing a box the view
        has grown out of - and, after a Fit, a box that leaves nowhere to pan to.
        """
        scene = self.scene()
        if isinstance(scene, CircuitScene):
            scene.refresh_scene_rect()

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt naming
        super().resizeEvent(event)
        self._refresh_scene_rect()

    def hold_point(self, view_point: QPointF, scene_point: QPointF) -> None:
        """Put `scene_point` back under `view_point` in the viewport.

        Driven through the scroll bars, because they hold whole device pixels, so
        the correction lands within half a pixel. A bar with no range - the view is
        pinned, or has no scene - cannot be corrected at all and is left to Qt,
        which is holding the position itself.

        This is the one place that pays for a transform that moved the picture:
        the zoom (which must stay put under the cursor), and the scene rect being
        re-sized (which must not move anything at all).
        """
        got = self.mapToScene(view_point.toPoint())
        error = QPointF(scene_point) - got
        if error.x() == 0.0 and error.y() == 0.0:
            return
        scale = self.transform().m11() or 1.0
        for bar, missing in ((self.horizontalScrollBar(), error.x()),
                             (self.verticalScrollBar(), error.y())):
            if bar.minimum() == bar.maximum():
                continue
            bar.setValue(bar.value() + round(missing * scale))

    def center_on(self, point) -> None:
        """Put `point` at the middle of the viewport, to within a rounding step.

        `QGraphicsView.centerOn` is the mechanism, but it works in whole scroll-bar
        pixels and so lands *near* the mark rather than on it - measured at about
        a pixel out on a fitted 13-bus, which is the difference between "centres
        the circuit +/- 1 px" being true and being nearly true. `hold_point` pays
        that last fraction.
        """
        self.centerOn(point)
        self.hold_point(QPointF(self.viewport().rect().center()), QPointF(point))

    def _zoom_to(self, target: float, anchor: QPointF | None = None) -> bool:
        """Scale to `target`, holding `anchor` still. Whether the scale moved.

        The anchor defaults to the last pointer position, because that is what a
        zoom is *about*: the thing under the cursor must stay under the cursor.
        With no pointer ever seen - a test, a fresh window - the middle of the
        viewport is used instead, which is the same anchor Qt picks on its own.

        `AnchorUnderMouse` cannot be left to do this. It anchors on the last mouse
        event Qt was told about, and a wheel notch delivers no mouse move, so a
        notch left the drawing about 3.8 px away from under the cursor (measured
        on the 13-bus) - the drift a *manual* correction on top of Qt's anchor
        would only have doubled.
        """
        current = self.transform().m11() or 1.0
        target = max(MIN_ZOOM, min(MAX_ZOOM, target))
        moved = target != current
        if moved:
            hold = anchor if anchor is not None else self._last_mouse_view
            if hold is None:
                hold = QPointF(self.viewport().rect().center())
            held = self.mapToScene(hold.toPoint())
            self.scale(target / current, target / current)
            self.hold_point(hold, held)
        # Even when the scale did not move: `_fit` calls this straight after its own
        # `fitInView`, and the scene rect has to be re-measured for the transform
        # that fit left behind (PHASE 1c) - see `_refresh_scene_rect`.
        self._refresh_scene_rect()
        return moved

    def mouseReleaseEvent(self, event) -> None:
        if self._panning and event.button() in (Qt.MiddleButton, Qt.LeftButton):
            self._panning = False
            # Straight back to the hover cursor rather than to "no cursor", so the
            # hand is already correct again before the pointer has moved a pixel.
            self._reset_pan_cursor()
            event.accept()
            return
        super().mouseReleaseEvent(event)
        if event.button() != Qt.LeftButton or self._was_drag:
            return
        # A release that lands ON a symbol is never a placement. This one guard
        # is what makes double-click-to-open safe, and it was the duplication
        # bug: a double-click is press, release, dblclick, release, so the FIRST
        # release already emitted `left_clicked_at` before the window even heard
        # about the double-click. With a placement tool still in hand, that
        # release placed a second symbol directly on top of the one being
        # inspected, and the properties window then opened for the duplicate
        # rather than for what the user pointed at.
        #
        # Placing on top of an existing symbol is not a gesture anyone wants
        # anyway - a click there means "this element", and the press has already
        # selected it. Placement belongs on bare canvas.
        #
        # WIRING is the exception, and it is the whole point of this fix. A
        # terminal is not somewhere off the element: `tap` is the MIDDLE of a
        # busbar, `top` is inside a load's stem, `phase` is on the source circle.
        # So "the release landed on a symbol" is TRUE for most of the clicks that
        # ought to wire, and returning here discarded them - which is why wiring
        # appeared to demand a pixel-perfect click on the element's edge. A release
        # that snapped to a terminal is a wiring click and is emitted; only one
        # that snapped to nothing falls through to the placement guard.
        if (self._symbol_under(event.position()) is not None
                and self.terminal_under_pointer(event.position()) is None):
            return
        self.left_clicked_at.emit(self.mapToScene(event.position().toPoint()))

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802 - Qt naming
        """U4: report a double-click so the window can open the properties window.

        Reports the item under the pointer, or None on bare canvas. It never opens
        anything itself: the view does not know what a properties window is, and a
        view that opened dialogs would have to be told about them in a second
        place the moment anything changed.

        `itemAt` is asked with VIEWPORT coordinates, for the same reason
        `_over_item` is: passing scene coordinates returns None for every position
        and the double-click would silently do nothing.
        """
        if event.button() == Qt.LeftButton:
            # `_symbol_under`, not `itemAt`: see that method's docstring. This
            # used to hand the window whatever was on top, which was the blue
            # connection dots the moment the pointer was near a symbol, and
            # opening a properties window for a `ConnectDot` is an
            # `AttributeError: 'ConnectDot' object has no attribute 'kind'`.
            self.item_double_clicked.emit(self._symbol_under(event.position()))
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def _symbol_under(self, viewport_pos) -> SymbolItem | WireItem | None:
        """The topmost real SYMBOL or electrical LINE under a viewport point, or None.

        `itemAt` answers "what is the frontmost item of any kind here?", and the
        decorations all sit above the symbols: the blue connection dots at
        z=80, the hover card at z=120, the voltage badges at z=60, against the
        symbols' own z=0. `ConnectDot` sets `acceptedMouseButtons(NoButton)` so
        it cannot *steal a click*, but that only governs which item receives the
        event - `itemAt` still reports it, and `mouseDoubleClickEvent` is built
        entirely on `itemAt`. So a double-click on any symbol whose terminals were
        showing dots reported the dots, not the symbol.

        Filtering to `SymbolItem` (and `WireItem` for electrical lines) fixes it at
        the source and means the window is handed exactly the thing it needs to open
        an editor for. Plain wires (edge_type="wire") are excluded - they are bus
        ties with no electrical parameters and use the plain properties window.
        """
        if viewport_pos is None:
            return None
        # VIEWPORT coordinates, passed straight through. `QGraphicsView.items`
        # does not speak scene coordinates - mapping to the scene first looks
        # like it compiles, runs, and silently answers about the wrong place,
        # which is the identical trap `_over_item` documents for `itemAt`.
        for item in self.items(QPointF(viewport_pos).toPoint()):
            if isinstance(item, SymbolItem):
                return item
            if isinstance(item, WireItem):
                return item
        return None

    # --- wiring: how near a click must be to count as hitting a terminal -------

    def terminal_snap_radius(self) -> float:
        """The terminal grab radius in scene units at the CURRENT zoom.

        The one place the view's scale is turned into a wiring tolerance, so the
        press handler, the click handler and the wire preview cannot disagree about
        what "near that terminal" means. Without this the tolerance was a fixed 14
        scene units, which is 14 px at 100% but under 4 px at 25% - so the further
        out the user zoomed to see their whole feeder, the more exactly they had to
        click. It is the user's zoom, so the slack has to be the user's too.
        """
        from app.items_edge import terminal_snap_radius

        return terminal_snap_radius(abs(self.transform().m11()) or 1.0)

    def terminal_under_pointer(self, viewport_pos):
        """The terminal a click at this VIEWPORT point would snap to, or None.

        Viewport in, scene out, with the zoom-aware radius applied - the shape the
        press handler and `drawForeground` both need. Returns None for a bare point
        or a point over nothing wireable.
        """
        if viewport_pos is None:
            return None
        scene = self.scene()
        if not isinstance(scene, CircuitScene):
            return None
        return scene.terminal_under(self.mapToScene(QPointF(viewport_pos).toPoint()),
                                    self.terminal_snap_radius())

    def _near_a_wireable_terminal(self, viewport_pos) -> bool:
        """True when a press here is aiming at a terminal rather than at the canvas.

        The question the pan decision needs. A press that lands on a terminal -
        or within snapping distance of one - means "wire", and a pan started there
        swallows that click: the pan consumes the press, so `_on_canvas_click` never
        hears about it and the user gets nothing at all for pressing on a terminal.

        This is the fourth thing that has to agree with the others (with
        `terminal_snap_radius`, the release guard and the preview). It is asked of
        the SCENE's own terminal search rather than of a second, looser test, so
        "what a press here would connect to" has exactly one answer in the program.
        """
        return self.terminal_under_pointer(viewport_pos) is not None

    # --- placing symbols (step 8) ------------------------------------------

    def dragEnterEvent(self, event) -> None:  # noqa: N802 - Qt naming
        """Accept only our own palette drag.

        The mime-type check is what stops a .dss file dragged in from Explorer being
        interpreted as a symbol, and refusing here means the cursor already says "not
        allowed" before the user lets go, rather than after.
        """
        if event.mimeData().hasFormat(MIME_TYPE):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragMoveEvent(self, event) -> None:  # noqa: N802 - Qt naming
        if event.mimeData().hasFormat(MIME_TYPE):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event) -> None:  # noqa: N802 - Qt naming
        data = event.mimeData()
        if not data.hasFormat(MIME_TYPE):
            event.ignore()
            return
        kind = bytes(data.data(MIME_TYPE)).decode("utf-8")
        self.symbol_dropped.emit(kind, self.mapToScene(event.position().toPoint()))
        event.acceptProposedAction()

    def wheelEvent(self, event) -> None:
        """PHASE 1a: a proportional, cursor-anchored zoom, and a 1:1 touchpad pan.

        Three cases, in order:

        * **Any angle delta, or Ctrl** - zoom. The scale is multiplied by
          ``WHEEL_ZOOM_BASE ** (angleDelta / 120)``, so one notch (120) is 1.15 and a
          touchpad's 30 is 1.15 ** 0.25. The old code hopped a fixed 1.05 per event
          regardless of size, which is why a trackpad jumped. Ctrl always zooms so a
          mouse whose driver sends only pixel deltas can still zoom.
        * **A pixelDelta with no angle and no Ctrl** - a true trackpad pan, moved
          1:1: the drawing slides exactly as far as the fingers do.
        * **Nothing** - hand it to Qt.

        The zoom is anchored on the point the wheel event happened at, and held
        there by `_zoom_to` (`hold_point`): the event position is the anchor, not
        the view's own ``AnchorUnderMouse``, because a wheel notch carries no mouse
        move for Qt to anchor on and left the drawing about 3.8 px away from under
        the cursor. An earlier attempt *also* corrected on top of Qt's anchor, which
        could only have doubled the drift.
        """
        angle = event.angleDelta().y()
        pixel = event.pixelDelta()
        ctrl = bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier)

        if angle or ctrl:
            notches = angle / 120.0
            if notches == 0:
                # Ctrl with a pure touchpad event still has to do something.
                notches = 1.0 if pixel.y() >= 0 else -1.0
            self.zoom_by(math.pow(WHEEL_ZOOM_BASE, notches * self.zoom_speed),
                         event.position())
            event.accept()
            return

        if pixel.x() or pixel.y():
            self.pan_by(pixel.x(), pixel.y())
            event.accept()
            return

        super().wheelEvent(event)

    def zoom_by(self, factor: float, anchor: QPointF | None = None) -> None:
        """Multiply the scale by ``factor``, clamped, holding ``anchor`` still.

        One place does every zoom that has already been worked out as a factor, so
        the wheel, Zoom In/Out and any future gesture share the same clamp, the
        same anchor and the same "tell the slider" step.
        """
        if not self._zoom_to((self.transform().m11() or 1.0) * factor, anchor):
            return
        if self.zoom_changed is not None:
            self.zoom_changed(self.zoom_to_slider())

    def apply_zoom(self, steps: int) -> None:
        """Zoom by whole steps of ZOOM_STEP (the menu's Zoom In/Out)."""
        self.zoom_by(ZOOM_STEP ** steps)

    def set_zoom(self, scale: float, anchor: QPointF | None = None) -> None:
        """Jump straight to a scale factor, clamped to the zoom limits."""
        self._zoom_to(scale, anchor)

    def zoom_to_slider(self) -> int:
        """Where the slider must sit for the current scale, as a whole number.

        Rounded, and clamped to the slider's own range: the scale reached by
        ctrl+wheel is rarely an exact power of ZOOM_STEP, so a value a hair over
        SLIDER_MAX must not be handed to a slider that cannot hold it.
        """
        current = self.transform().m11() or 1.0
        if current <= MIN_ZOOM:
            return SLIDER_MIN
        if current >= MAX_ZOOM:
            return SLIDER_MAX
        steps = math.log(current) / math.log(ZOOM_STEP)
        return max(SLIDER_MIN, min(SLIDER_MAX, int(round(steps))))




class EditorWindow(QMainWindow):
    """The shell. Step 6 fills it; steps 7-13 make it work."""

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("PowerCopilot")
        self.resize(1400, 900)
        self.setStyleSheet(self._stylesheet())
        self._dss_path: str | None = None
        #: Where this drawing was last saved, or None. The step-13b equivalent of
        #: `_dss_path`: a project file is the canvas's own file, a `.dss` is a
        #: circuit it was imported from, and the title has to name the right one.
        self._project_path: Path | None = None
        self._data = None  # the loaded circuit, once step 13 sets it
        # Keyed by the same strings the View > Panels menu uses, so the menu can bind
        # a checkbox straight to its dock.
        self._docks: dict[str, QDockWidget] = {}
        #: Set the moment `closeEvent` starts. Read by `_on_undo_stack_index_changed`
        #: so a signal queued before teardown cannot reach the scene after it; see
        #: `closeEvent`.
        self._closing = False

        # The undo stack lives on the window, not the scene: the window knows when a
        # gesture has finished, and a stack owned by the scene would have to invent a
        # lifetime for itself. The scene reports gestures; the window makes commands.
        self.undo_stack = QUndoStack(self)
        self.undo_stack.setUndoLimit(200)

        # Armed at startup. This is a deliberate choice, not an oversight, and the wiring
        # tests encode it: four of them wire two symbols without arming anything first,
        # and the canvas is mostly wiring once there is anything on it. The bug report
        # that suggested disarming it would have broken all four.
        self._wire_tool_armed = True
        self.scene = CircuitScene()
        self.view = EditorView(self.scene)
        self.view.zoom_changed = self._on_zoom_changed
        # PHASE 1a: the wheel zoom speed, remembered between sessions. A value the
        # settings file no longer recognises falls back to the default.
        self._zoom_speed_name = window_settings.read(
            window_settings.ZOOM_SPEED_KEY, DEFAULT_ZOOM_SPEED)
        if self._zoom_speed_name not in ZOOM_SPEEDS:
            self._zoom_speed_name = DEFAULT_ZOOM_SPEED
        self.view.zoom_speed = ZOOM_SPEEDS[self._zoom_speed_name]
        self._layout_name = window_settings.read(
            window_settings.LAYOUT_KEY, "schematic-tb")
        if self._layout_name == "tree":
            self._layout_name = "schematic-tb"
        if self._layout_name not in ("file", "schematic-tb", "schematic-lr"):
            self._layout_name = "schematic-tb"
        self.setCentralWidget(self.view)
        self.view.setAcceptDrops(True)
        self.view.symbol_dropped.connect(self._on_symbol_dropped)
        self.view.left_clicked_at.connect(self._on_canvas_click)
        # U4: a double-click opens the properties window (there is no side panel).
        self.view.item_double_clicked.connect(self._on_item_double_clicked)
        # A NAMED slot, not a lambda. `closeEvent` has to be able to disconnect this
        # connection by name before Qt destroys the stack: a lambda can only be
        # disconnected by holding a reference to the identical object, and a
        # closure over `self` is exactly the reference that keeps the half-dead
        # window reachable. See `closeEvent`.
        self.undo_stack.indexChanged.connect(self._on_undo_stack_index_changed)
        self._connect_scene_gestures()
        # Qt's own modified flag, driven from the undo stack's clean state. The
        # `[*]` in the title bar is QMainWindow's, so there is no hand-rolled
        # dirty flag anywhere - see `_update_title`.
        self.undo_stack.cleanChanged.connect(self._update_title)

        # Docks before menus: the View > Panels menu binds each checkbox to the dock
        # it controls, so the docks have to exist first.
        self._solved_voltages: dict = {}
        #: The circuit's system base frequency, emitted as `set defaultbasefrequency=`.
        #: Whole-circuit rather than per-element, so it does not belong in the
        #: properties dock.
        self.base_frequency = 60.0
        self._session = None
        # --- the AI's view of the drawing (app/ai_snapshot.py) ---------------
        # The AI tools read a .dss path, so the drawing is handed to them as a
        # snapshot file inside the allowed root - the same sandbox the old viewer
        # used, never widened. `_ai_snapshot_at` is when it was last written, or
        # None when there is none; the AI view is "out of date" whenever the
        # drawing has been edited since then.
        self._ai_snapshot_at: str | None = None
        # The EXACT text written to the snapshot file, or None when there is no
        # snapshot. This - not the undo stack - is what "up to date" is worked
        # out from: the AI's view is current exactly when these two strings are
        # equal. A counter was tried first and was wrong in six measured ways
        # (opening a file clears the stack, a settings change never touches it,
        # undo-then-edit can land back on the same number); the text is the one
        # thing that actually describes the drawing.
        self._ai_snapshot_text: str | None = None
        # Set when an AI tool changed the engine (the dock's
        # `circuit_state_changed`). The engine and the drawing then disagree, and
        # the user is told so - the drawing is NOT redrawn from the engine, because
        # the drawing is the user's work and an AI fix is not in it.
        self._ai_changed_engine = False
        # The validator's ERROR messages, last refreshed by a question. This is the
        # ONLY place the validator runs - never on an edit, only on the Send path -
        # because the readiness decision is cheap and pure and must not pay for a
        # structural walk of the drawing every time the user types.
        self._ai_last_problems: list[str] = []
        # What the AI can currently see. Created HERE, before the docks, because
        # mounting the dock sets this text and the status bar is built later. A
        # label of its own rather than a line in the Message Log: it is a standing
        # state the user checks at a glance, not an event that happened once.
        self._ai_status_label = QLabel("")
        self._overlay = VoltageOverlay()
        # The badges live in the scene, not in a separate widget, so they move with
        # the symbols when the user pans, zooms or drags a bus.
        self.scene.addItem(self._overlay)
        # The blue connection dots. A second overlay because they answer a different
        # question: the voltage badges say what the solve found, the dots say what
        # the pointer can connect to right now.
        self._hints = ConnectHintOverlay()
        self.scene.addItem(self._hints)
        # The hover readout. Separate from the dots: the dots say "you can connect
        # here", this says "this is what this element is doing".
        self._hover = HoverOverlay()
        self.scene.addItem(self._hover)
        # Red pulsing rings that mark every element the AI has just placed.
        # Not a scene item: each ring is parented to its target symbol.
        # Cleared when the user edits the drawing (clear_overlay) so the
        # indicator is gone by the time the circuit looks different.
        self._ai_rings = AIPlacementOverlay()
        # The scene asks the window for solved voltages rather than holding a session
        # of its own.
        self.scene.voltage_lookup = self._voltage_lookup
        self.view.hint_changed.connect(self._on_hint_changed)
        self._init_docks()
        self._init_menus()
        self._init_view_toolbar()
        self._init_status_bar()
        self._update_title()
        self.log("Ready — click a symbol on the right, or drag it onto the canvas.")

    # --- teardown -----------------------------------------------------------
    #
    # This used not to exist, and its absence WAS the bug: `docs/investigations/
    # qt_crash_triage.md` §4 reproduced, in ~25% of scripted sessions, a
    # `RuntimeError: libshiboken: Internal C++ object (CircuitScene) already
    # deleted` raised from
    #     undo_stack.indexChanged -> _on_undo_index_changed -> refresh_script
    #     -> scene.to_circuit()
    # after the window was gone.
    #
    # The cause is ownership order, not a slow signal. `undo_stack` is a QObject
    # CHILD of the window (constructed with `QUndoStack(self)`), so Qt deletes it
    # as part of destroying the window, and `QUndoStack`'s destructor emits
    # `indexChanged(-1)` on the way out. The lambda connected at line 473 is
    # still connected at that moment, and by then the `CircuitScene` - a plain
    # Python attribute of the same window, whose C++ object has already gone -
    # is what the slot reaches for. A live stack calling a deleted scene is the
    # same dangling-reference shape as the native `0xc0000005` records, seen
    # from Python.
    #
    # So the fix is to make the lifetime explicit rather than to defend against
    # the symptom:
    #   1. the AI dock's workers and timers stop FIRST (it owns threads, and a
    #      thread must never outlive the window it calls into);
    #   2. the undo stack's connection to this window is severed and the stack is
    #      cleared with signals blocked, so neither the clear nor the destructor
    #      can reach a slot;
    #   3. only then does Qt destroy anything.
    # `_closing` is the flag the two live guards below read; it is set first so
    # that anything already queued and delivered during step 2 sees it.

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt naming
        if self._closing:
            super().closeEvent(event)
            return
        self._closing = True
        # 1. Threads and timers that call into this window go first and go
        #    completely: AIDock.closeEvent cancels its turn, stops the /api/tags
        #    poll and joins the probe thread; scene flow timer stops.
        self.scene.stop_flow_animation()
        ai_dock = self._docks.get("ai")
        if ai_dock is not None:
            ai_dock.close()
        # 2. Nothing may reach the scene through the undo stack any more. The
        #    disconnect is what the destructor honours; the blocked clear stops
        #    the indexChanged that `clear()` itself emits, which would otherwise
        #    call refresh_script once more for a drawing that is going away.
        stack = self.undo_stack
        try:
            stack.indexChanged.disconnect(self._on_undo_stack_index_changed)
        except (RuntimeError, TypeError):
            # Already disconnected, or the C++ stack is gone. Either way there is
            # nothing left to sever, and both cases mean the same thing.
            pass
        stack.blockSignals(True)
        stack.clear()
        super().closeEvent(event)

    # --- the undo stack ----------------------------------------------------
    #
    # The scene reports *what happened*; this is the only place that decides what goes
    # on the undo stack. Keeping the two apart is what makes "one gesture, one undo
    # step" checkable: there is exactly one push() per gesture, visible below.

    def _connect_scene_gestures(self) -> None:
        self.scene.gesture_add.connect(self._on_gesture_add)
        self.scene.gesture_move.connect(self._on_gesture_move)
        self.scene.gesture_delete.connect(self._on_gesture_delete)
        self.scene.gesture_delete_wires.connect(self._on_gesture_delete_wires)
        self.scene.gesture_connect.connect(self._on_gesture_connect)
        self.scene.buses_changed.connect(self._on_buses_changed)
        self.scene.wire_preview_changed.connect(self._on_wire_preview)
        self.scene.gesture_clear.connect(self._on_gesture_clear)
        # The scene's own selectionChanged signal, NOT a shadowing Python method:
        # overriding a Qt signal silently does nothing, which is what left the
        # properties panel empty from step 8 until step 10 needed it.
        self.scene.selectionChanged.connect(self._on_scene_selection_changed)

    def _on_gesture_add(self, item) -> None:
        # push() calls redo(), and redo() is what adds the item. Adding it here too
        # is what gave the first version three stacked copies of every symbol.
        self.undo_stack.push(AddSymbol(self.scene, item))
        self._hints.clear_dots()
        self.refresh_script()
        self.log(f"Placed {item.kind} at ({item.pos().x():.0f}, {item.pos().y():.0f})")

    def _on_symbol_dropped(self, kind: str, position: QPointF) -> None:
        """A palette tile was dragged onto the canvas: place it, then disarm.

        This was wired straight to `scene.add_symbol`, which placed the symbol and
        left everything else alone - including the armed tool. Pressing a tile
        arms it (`PalettePanel._make_click_handler`), so a press-then-drag left
        the tool in hand after the drop, and the user's NEXT click placed a
        second element instead of doing what they asked. The screenshot of the
        duplication bug is exactly that: one "Source armed", two "Placed" lines.

        Going through the window rather than straight to the scene is what puts
        the drop on the same footing as a click-to-place - one placement, and
        the tool is put away afterwards either way.
        """
        self.scene.add_symbol(kind, position)
        self._arm_tool(None)

    def _on_gesture_move(self, items: list, before: list, after: list) -> None:
        self.undo_stack.push(MoveSymbols(self.scene, items,
                                         dict(before), dict(after)))

    def _on_gesture_delete(self, items: list) -> None:
        self.clear_overlay()
        self.undo_stack.push(DeleteSymbols(self.scene, items))
        names = ", ".join(item.kind for item in items)
        self.log(f"Deleted {names}")

    def _on_gesture_clear(self, items: list) -> None:
        self.clear_overlay()
        self.undo_stack.push(ClearCanvas(self.scene, items))
        self.log(f"Cleared {len(items)} symbols")

    def _on_gesture_delete_wires(self, wires: list) -> None:
        self.undo_stack.push(DeleteWires(self.scene, wires))
        self.log(f"Deleted {len(wires)} wire(s)")

    def _on_gesture_connect(self, source, source_terminal, target, target_terminal,
                            edge_type: str) -> None:
        self.undo_stack.push(ConnectEdge(self.scene, source, source_terminal,
                                         target, target_terminal, edge_type))
        self.refresh_script()
        self.log(f"Wired {source.kind}.{source_terminal} to "
                 f"{target.kind}.{target_terminal}")

    def _on_buses_changed(self, buses: dict) -> None:
        """Bus names come from connectivity.py, never from here."""
        for symbol in self.scene.symbols():
            names = buses.get(symbol.node_id) or []
            symbol.set_bus_name(names[0] if names else None)
        if self.scene.connectivity_error:
            # Loudly. An empty bus map with no explanation is the failure mode this
            # step was written to avoid.
            self.log(f"Bus naming failed: {self.scene.connectivity_error}")
        else:
            self.log(f"{len(buses)} named bus connection(s) on the canvas")

    def _on_wire_preview(self, symbol, terminal: str) -> None:
        self.view.set_preview_wire(None if symbol is None else (symbol, terminal))
        self.view.viewport().update()

    # --- the wire tool ------------------------------------------------------

    def _arm_connection(self, armed: bool, kind: str = "wire") -> None:
        """Arm or disarm drawing a connection, and keep every indicator in step.

        The Wire tool is the default, because until it is used the canvas has nothing
        to do but place symbols, and a user who has just placed two of them expects
        the next thing to be joining them.

        `kind` is electrical, not cosmetic: a "wire" merges the two buses, a "line"
        is an OpenDSS object with its own impedance and does not.
        """
        self._wire_tool_armed = armed
        if not armed:
            return
        self.scene.wire_type = kind
        # Arming a connection tool puts the placement tool away, because the two
        # answer the same click differently. The view is told, so that with a tool
        # in hand a bare click places and without one it pans.
        self._arm_tool(None)
        self._wire_tool_armed = True
        self.log(f"{kind.capitalize()} tool: click one terminal, then another")

    def _on_canvas_click(self, scene_pos: QPointF) -> None:
        """A click with the Wire tool armed: start or finish a wire.

        Nearest-terminal wins within a generous radius, so the click need not be
        pixel-perfect on EITHER end - the same tolerance decides where a wire
        starts and where it lands, because both go through `scene.terminal_under`
        with the view's zoom-aware radius. The radius comes from the VIEW rather
        than from a constant here because the tolerance is defined in screen
        pixels: this method cannot know the zoom, and a scene-unit constant is
        what made nearby clicks unforgiving the moment the user zoomed out.

        Clicking the same terminal twice, or empty canvas, cancels: a wire a user
        cannot escape from is worse than no wire at all.
        """
        hit = (self.scene.terminal_under(scene_pos, self.view.terminal_snap_radius())
               if self._wire_tool_armed else None)
        if hit is not None:
            symbol, name, _ = hit
            if self.scene._wire_start is None:
                self.scene.start_wire(symbol, name)
                self.log(f"Wire started at {symbol.kind}.{name} "
                         f"- click the other terminal")
                return
            start_symbol, start_name = self.scene._wire_start
            if start_symbol is symbol:
                self.scene.cancel_wire()
                self.log("Wire cancelled" if start_name == name else "Cannot wire a symbol to itself")
                return
            self.scene.gesture_connect.emit(start_symbol, start_name, symbol, name,
                                            self.scene.wire_type)
            self.scene.cancel_wire()
            return
        if self._wire_tool_armed and self.scene._wire_start is not None:
            self.scene.cancel_wire()
            self.log("Wire cancelled")
            return
        self._place_armed_symbol(scene_pos)

    def _on_scene_selection_changed(self) -> None:
        """The scene's selection changed. Selection is NOT an undo step.

        U4: there is no side panel any more, so there is no selection LABEL to fill
        in either - the properties window names the element in its own title bar,
        opened by double-click. What is left here is keeping the open properties
        window in step with the selection, which is the thing that would otherwise
        silently edit the wrong element: if you opened a Load's properties, then
        clicked a Capacitor, the window still said "Load" and still wrote to the
        Load.

        A multi-selection shows no form: editing "kW" when three loads are selected
        is ambiguous, and quietly applying it to all three is worse than showing
        nothing. It says so instead.

        The RuntimeError is Qt delivering a queued selection change after the
        scene's C++ object is gone; `closeEvent` is what prevents the situation,
        and this only keeps the late delivery from raising on the way out.
        """
        try:
            items = self.scene.selected_symbols()
        except RuntimeError:
            return
        if len(items) == 1:
            self.properties.show_symbol(items[0])
            # Keep an OPEN window honest about which element it is showing.
            if self._properties_dialog.isVisible():
                self._properties_dialog.show_for(items[0])
        else:
            self.properties.show_symbol(None)
        self._sync_actions()

    def _on_item_double_clicked(self, item) -> None:
        """U4: a double-click opens the properties WINDOW for that element.

        This is the owner's replacement for the properties side panel: no panel
        sits there taking 230 px, and the form appears only when an element is
        actually being edited.

        A double-click on bare canvas opens nothing. Opening an empty form would
        put a window on screen that says nothing and still has to be dismissed.

        `item` is whatever `EditorView._symbol_under` found, which is a real
        symbol or None - the view filters the overlays out for us. This guard is
        kept anyway, and it is the guard that was MISSING: `show_for` reads
        `symbol.kind` on its first line, so being handed a `ConnectDot` or a
        `ConnectHintOverlay` raised
        `AttributeError: 'ConnectHintOverlay' object has no attribute 'kind'`
        and the global crash handler put a dialog on the owner's screen. Two
        layers, because the symptom is a dialog on someone's screen: the view
        does not report a non-symbol, and the window does not try to edit one.
        """
        if isinstance(item, WireItem):
            # Both line edges (edge_type=="line") and plain wires
            # (edge_type=="wire") open the LineDialog. A plain wire has no
            # impedance of its own; editing one promotes it to a line edge
            # in _on_element_dialog_applied so the compiler emits an
            # OpenDSS Line with the values the user set.
            self._line_dialog.edit(
                item, context=self._dialog_context(item))
            item.setSelected(True)
            return

        if not isinstance(item, SymbolItem):
            return
        if item.kind == "transformer":
            # Piece 5: the ETAP-style tabbed dialog owns transformers now;
            # every other class still opens the plain properties window
            # until Piece 6 gives it a dialog of its own.
            self._transformer_dialog.edit(
                item, context=self._dialog_context(item))
        elif item.kind == "load":
            self._load_dialog.edit(
                item, context=self._dialog_context(item))
        elif item.kind == "capacitor":
            self._capacitor_dialog.edit(
                item, context=self._dialog_context(item))
        elif item.kind == "generator":
            self._generator_dialog.edit(
                item, context=self._dialog_context(item))
        elif item.kind == "vsource":
            self._vsource_dialog.edit(
                item, context=self._dialog_context(item))
        else:
            self._properties_dialog.show_for(item)
        # Select it too, so the form is unambiguously about this element even if
        # the double-click was the first thing that touched it.
        item.setSelected(True)

    def _dialog_buses(self, symbol) -> list[str]:
        """The bus names a symbol's terminals land on, from live connectivity.

        Only the scene knows the wiring, which is why the dialog asks for it
        as `context` instead of trying to derive it from params.
        """
        result = self.scene.connectivity_result()
        if not result:
            return []
        return list(dict(result.node_buses).get(symbol.node_id, ()))

    def _dialog_context(self, item) -> dict:
        """What only the owner knows, as `context` for an ETAP dialog.

        The buses NOW, plus the callable that recomputes them: the footer's
        navigation re-asks for the next element's buses (Piece 7).
        """
        if isinstance(item, WireItem):
            return {"buses": self._wire_buses(item),
                    "buses_for": self._wire_buses}
        return {"buses": self._dialog_buses(item),
                "buses_for": self._dialog_buses}

    def _wire_buses(self, wire: WireItem) -> list[str]:
        """The bus names a wire's ends land on, from live connectivity."""
        result = self.scene.connectivity_result()
        if not result:
            return []
        buses = dict(result.node_buses)
        return [buses.get(wire.source.node_id, [""])[0] if wire.source.node_id in buses else "",
                buses.get(wire.target.node_id, [""])[0] if wire.target.node_id in buses else ""]

    def _on_element_dialog_applied(self, symbol, changes: dict) -> None:
        """One dialog OK is ONE undo step: a macro of `SetParam`, one per key.

        The dialog already grouped the edits at top-level params-key
        granularity, so `windings` travels as one entry with the whole list
        before/after - a single Ctrl+Z after OK puts the element back exactly
        as it was, and `refresh_script` shows the compiler's new text.
        """
        if not changes:
            return
        # Handle both SymbolItem and WireItem
        if isinstance(symbol, WireItem):
            kind = "line"
            name = str(symbol.params.get("name") or symbol.edge_id)
            # Promote a plain wire (bus-merge, no parameters) to a line
            # edge when the user edits it: a wire has nothing to edit, so
            # opening the LineDialog means the user wants a real line with
            # the impedance values they set.
            if symbol.edge_type == "wire":
                changes["edge_type"] = (symbol.edge_type, "line")
        else:
            kind = symbol.kind
            name = str(symbol.params.get("name") or symbol.node_id)
        self.undo_stack.beginMacro(f"Edit {kind} {name}")
        try:
            for key, (before, after) in changes.items():
                self.undo_stack.push(
                    SetParam(self.scene, symbol, key, before, after))
        finally:
            self.undo_stack.endMacro()
        self.refresh_script()
        for key, (_before, after) in changes.items():
            shown = "unset" if after is None else f"{after}"
            self.log(f"{symbol.kind}.{key} = {shown}")

    def _on_param_changed(self, key: str, value) -> None:
        """One field edit is one undo step, and refreshes the script immediately."""
        items = self.scene.selected_symbols()
        if len(items) != 1:
            return
        symbol = items[0]
        before = symbol.params.get(key)
        if before == value:
            return
        self.undo_stack.push(SetParam(self.scene, symbol, key, before, value))
        self.refresh_script()
        shown = "" if value is None else f" = {value}"
        self.log(f"{symbol.kind}.{key}{shown}")

    def refresh_script(self) -> None:
        """Show exactly the text `compile_circuit` produces, byte for byte.

        If the circuit cannot be compiled - no source, a half-finished connection -
        the reason goes in the panel rather than a blank box, because a blank panel
        looks like a working drawing with nothing in it.

        This is also where a drawing edit is noticed for the AI: `refresh_script`
        runs after every undoable gesture, so marking the AI's view out of date
        here catches every edit through ONE path rather than in each of the dozen
        places that can change the canvas.

        The AI check runs at the END, once the panel holds its new text. It
        compares that text with the snapshot, so marking it before the panel was
        updated would compare the OLD panel and could say "up to date" for a
        drawing that had just changed.
        """
        try:
            self._refresh_script_text()
        finally:
            self._mark_ai_view_out_of_date()

    def _refresh_script_text(self) -> None:
        """Put the compiled script in the panel. Every path, no AI bookkeeping."""
        from core.designer.compiler import compile_circuit

        circuit = self.scene.to_circuit()
        # Whole-circuit settings ride on the Circuit, so the compiler reads them from
        # the object it compiles rather than from a second source of truth.
        circuit.base_frequency = self.base_frequency
        if not circuit.nodes:
            self.script_view.setPlainText("")
            self._element_map = {}
            return
        try:
            compiled = compile_circuit(circuit)
            self._element_map = compiled.element_map
        except Exception as exc:
            self._element_map = {}
            self.script_view.setPlainText(f"# {type(exc).__name__}: {exc}")
            return
        self.script_view.setPlainText("\n".join(compiled.commands))

    def _sync_actions(self) -> None:
        """Keep the Edit menu honest: what Undo would do, and whether it can.

        The stack is destroyed as part of destroying the window, and a
        `indexChanged` emitted by its destructor can be delivered while this
        object's Python wrapper is already being torn down. `closeEvent`
        disconnects that signal first, so this is belt-and-braces for a delivery
        that was already queued; it is deliberately not a `refresh_script`
        guard.
        """
        stack = self.undo_stack
        if stack is None:
            return
        try:
            undo_text, redo_text = stack.undoText(), stack.redoText()
            can_undo, can_redo = stack.canUndo(), stack.canRedo()
        except RuntimeError:
            # Interpreter shutdown deletes the C++ stack before this window's Python
            # wrapper, and a queued indexChanged lands in between. Catching here is
            # the honest fix: there is no state left worth updating.
            return
        self._undo_action.setText("&Undo " + undo_text)
        self._redo_action.setText("&Redo " + redo_text)
        self._undo_action.setEnabled(can_undo)
        self._redo_action.setEnabled(can_redo)
        # The first edit after an Open ends the "this came from a file" note: the
        # canvas is the drawing now, so there is nothing left to warn about.
        if can_undo and self._origin_label.text():
            self._origin_label.setText("")
        self._delete_action.setEnabled(
            bool(self.scene.selected_symbols() or self.scene.selected_wires()))

    def _on_undo_stack_index_changed(self, index: int) -> None:
        """The one place `undo_stack.indexChanged` is allowed to arrive.

        Named rather than a lambda so `closeEvent` can disconnect it by name.
        The flag is the narrow, explicit second line of defence described in
        `closeEvent`: teardown severs the connection first, and this only
        refuses a signal that was already queued before it did. It is NOT a
        replacement for that - `refresh_script` itself stays unguarded.
        """
        if self._closing:
            return
        self._on_undo_index_changed()

    def _on_undo_index_changed(self) -> None:
        self._sync_actions()
        self.refresh_script()

    def _arm_tool(self, kind: str | None) -> None:
        """Arm a placement tool, keeping the palette and the toolbar in step.

        Three indicators show one fact - the palette tile, the toolbar button and the
        armed state - and they are updated together here. A tool armed from the toolbar
        is highlighted in the palette too, because a user who cannot see which tool is
        loaded has no way to know what their next click will do.
        """
        self.palette.arm(kind)
        # Tell the view. With a tool armed, a click on bare canvas places a symbol
        # instead of panning, and the drag-hand cursor is suppressed so it does not
        # advertise the wrong action. This is the one place that knows whether a
        # tool is armed, so it is the one place that tells the view.
        self.view.tool_armed = bool(kind)
        if kind:
            self.log(f"{DISPLAY_NAMES.get(kind, kind)} armed - click the canvas to place it")
        else:
            self.log(f"{len(self.scene.symbols())} symbols on the canvas")

    def _on_palette_tile(self, kind: str) -> None:
        self._arm_tool(kind or None)

    def _on_snap_toggled(self, enabled: bool) -> None:
        self.scene.snap_enabled = enabled
        self.log("Snapping to the grid is on" if enabled
                 else "Snapping is off - symbols land exactly where you drop them")

    def _place_armed_symbol(self, scene_pos: QPointF):
        """Place the armed tool at a canvas position, then put the tool away.

        Returns the symbol it made, so callers and tests never have to go looking for
        it. `scene.symbols()[-1]` is the *bottom* item, not the newest - Qt returns
        items in stacking order - so guessing by index quietly hands back the wrong
        object once more than one symbol is on the canvas.
        """
        if not self.palette.armed:
            return None
        item = self.scene.add_symbol(self.palette.armed, scene_pos)
        self._arm_tool(None)
        return item

    def keyPressEvent(self, event) -> None:  # noqa: N802 - Qt naming
        if event.key() == Qt.Key_Escape and self.palette.armed:
            self._arm_tool(None)
            event.accept()
            return
        super().keyPressEvent(event)
    # --- construction -------------------------------------------------------

    def _init_menus(self) -> None:
        bar = self.menuBar()

        file_menu = bar.addMenu("&File")
        file_menu.addAction("&New", self._on_new_asked)
        file_menu.addAction("&Open Circuit...", self._on_open)
        file_menu.addAction("Open &Project...", self._on_open_project)
        file_menu.addAction("Import load profile...", self._on_import_load_profile)
        file_menu.addSeparator()
        # Ctrl+S is the universal shortcut for save; it goes to Save Project, the
        # only thing in this menu that writes the drawing.
        self._save_project_action = file_menu.addAction(
            "&Save Project", self._on_save_project)
        self._save_project_action.setShortcut(QKeySequence.StandardKey.Save)
        file_menu.addAction("Save Project &As...", self._on_save_project_as)
        file_menu.addAction("&Export .dss...", self._on_export)
        # S22: the paper's Results Export category, as plain GUI
        # features. All three stay disabled until there is something
        # to export - a grey entry is the honest empty state, and a
        # click can never write an empty file.
        self._export_report_html_action = file_menu.addAction(
            "Last AI report (HTML...)", self._on_export_ai_report_html)
        self._export_report_json_action = file_menu.addAction(
            "Last AI report (JSON...)", self._on_export_ai_report_json)
        self._export_qsts_action = file_menu.addAction(
            "QSTS result (CSV)...", self._on_export_qsts_csv)
        self._export_report_html_action.setEnabled(False)
        self._export_report_json_action.setEnabled(False)
        self._export_qsts_action.setEnabled(False)
        file_menu.addSeparator()
        file_menu.addAction("E&xit", self.close)

        edit_menu = bar.addMenu("&Edit")
        # Real undo/redo now. The actions follow the stack, so their enabled state and
        # their labels ("Undo Add busbar") are always the truth rather than a guess.
        self._undo_action = edit_menu.addAction("&Undo", self.undo_stack.undo)
        self._undo_action.setShortcut(QKeySequence.StandardKey.Undo)
        self._undo_action.setEnabled(False)
        self._redo_action = edit_menu.addAction("&Redo", self.undo_stack.redo)
        self._redo_action.setShortcut(QKeySequence.StandardKey.Redo)
        self._redo_action.setEnabled(False)
        edit_menu.addSeparator()
        self._delete_action = edit_menu.addAction("&Delete", self.scene.delete_selected)
        self._delete_action.setShortcut(QKeySequence.StandardKey.Delete)
        self._delete_action.setEnabled(False)
        edit_menu.addSeparator()
        self.act_snap = edit_menu.addAction("Snap to &Grid")
        self.act_snap.setCheckable(True)
        self.act_snap.setChecked(True)
        self.act_snap.toggled.connect(self._on_snap_toggled)

        view_menu = bar.addMenu("&View")
        # PHASE 1d: the zoom commands. The wheel is still the primary zoom control;
        # these are the menu and toolbar equivalents. Fit carries both keys the owner
        # asked for: Home (the universal "fit") and Ctrl+0.
        self.zoom_in_action = view_menu.addAction(
            "Zoom &In", lambda: self.view.apply_zoom(1))
        self.zoom_out_action = view_menu.addAction(
            "Zoom &Out", lambda: self.view.apply_zoom(-1))
        self.zoom_fit_action = view_menu.addAction("&Fit to Window", self._fit)
        self.zoom_fit_action.setShortcuts([QKeySequence("Ctrl+0"),
                                           QKeySequence(Qt.Key.Key_Home)])
        self.zoom_100_action = view_menu.addAction("Zoom &100%", self.zoom_100)
        self.zoom_100_action.setShortcut(QKeySequence("Ctrl+1"))
        self.center_action = view_menu.addAction(
            "&Center on Circuit", self.center_on_circuit)
        self.zoom_selection_action = view_menu.addAction(
            "Zoom to &Selection", self.zoom_to_selection)
        view_menu.addSeparator()
        panels = view_menu.addMenu("&Panels")
        self._panel_actions = {}
        # Each checkbox is bound to its own dock, captured by default argument. The
        # previous version connected all three to one shared handler that looped over
        # every dock, so unticking "Message Log" set all three to that one value and
        # the other two panels vanished with it. Docks are built first in __init__ so
        # the lookup below always finds one.
        #
        # U4: "Properties" is GONE from this list - it is a window now, opened by
        # double-clicking an element, so there is no dock to hide. "AI Assistant" is
        # NEW here: the owner asked to be able to tick and untick it, where before
        # U4 the AI dock could only be reached by clicking its tab.
        #
        # The third number is whether the panel starts OPEN, and it is the dock's own
        # starting state rather than a second thing to keep in step: the script dock
        # is built hidden (`_stack_bottom_docks`), and this unticks its box to match.
        # The log and the two side panels start open, so all three of their boxes are
        # ticked. Getting one of these two lists wrong shows a ticked box next to a
        # panel that is not there, which is why the default lives with the dock.
        for key, title, shown in (("system", "Symbols", True),
                                  ("ai", "AI Assistant", True),
                                  ("script", "OpenDSS script", False),
                                  ("messages", "Message Log", True)):
            action = QAction(title, self, checkable=True, checked=shown)
            action.toggled.connect(
                lambda checked, k=key: self._toggle_panel(k, checked))
            panels.addAction(action)
            self._panel_actions[key] = action

        # A file-coordinate choice is validated by core before it is applied.
        layout_menu = view_menu.addMenu("&Layout")
        self._layout_group = QActionGroup(self)
        self._layout_group.setExclusive(True)
        self._layout_actions = {}
        for name, title in (
            ("file", "Use file coordinates"),
            ("schematic-tb", "Auto schematic (top-down)"),
            ("schematic-lr", "Auto schematic (left-right)"),
        ):
            action = QAction(title, self, checkable=True)
            action.setChecked(name == self._layout_name)
            action.triggered.connect(
                lambda _checked, n=name: self.set_layout_mode(n))
            self._layout_group.addAction(action)
            layout_menu.addAction(action)
            self._layout_actions[name] = action
        self.relayout_action = layout_menu.addAction(
            "&Re-layout", self.relayout)
        self.relayout_action.setToolTip(
            "Apply the selected layout to the whole drawing (one undo step)"
        )
        self._sync_relayout_action()

        study_menu = bar.addMenu("&Study")
        self.compile_and_solve_action = study_menu.addAction(
            "Compile and Solve", self.compile_and_solve)
        # No shortcut: the owner removed F5 deliberately, so Compile & Solve is a
        # menu gesture only. `compile_and_solve()` compiles then solves in one
        # gesture; if the compile fails, nothing is solved.
        # Decision D9: there is deliberately NO menu action that publishes the
        # AI's view of the drawing. The pre-turn gate refreshes the snapshot by
        # itself on Send, and a manual way back would undo that ("no manual
        # step" was the owner's whole point).
        self.overlay_action = study_menu.addAction("&Results Overlay", self.clear_overlay)
        self.overlay_action.setCheckable(True)
        self.overlay_action.setChecked(True)
        self.overlay_action.setEnabled(False)

        # Options exists for one item: the AI's API key. It is a setting rather
        # than a drawing action, and putting it under Study or File would imply it
        # changes the circuit. The key is entered here and nowhere else.
        options_menu = bar.addMenu("&Options")
        options_menu.addAction("Edit AI &API Key...", self._show_api_key_dialog)
        # PHASE 1a: how fast the wheel zooms, remembered between sessions.
        speed_menu = options_menu.addMenu("Zoom &speed")
        self._zoom_speed_group = QActionGroup(self)
        self._zoom_speed_group.setExclusive(True)
        for name in ("Slow", "Normal", "Fast"):
            action = QAction(name, self, checkable=True)
            action.setChecked(name == self._zoom_speed_name)
            action.triggered.connect(
                lambda _checked, n=name: self.set_zoom_speed(n))
            self._zoom_speed_group.addAction(action)
            speed_menu.addAction(action)

    def _toggle_panel(self, key: str, checked: bool) -> None:
        """Show or hide one panel, and make the tab active when showing it.

        `setVisible(True)` alone is not enough now that Symbols and Properties share
        one tab group: unticking and re-ticking "Properties" would bring the panel
        back hidden *behind* the currently raised tab, so the checkbox would be
        ticked and nothing would appear. Raising the dock after showing it is what
        makes the checkbox and the screen agree.
        """
        dock = self._docks[key]
        dock.setVisible(checked)
        if checked:
            dock.raise_()

    # --- appearance ---------------------------------------------------------
    #
    # A one-style white workspace, at the owner's request. Qt's default light palette
    # paints the menu bar, toolbar, dock title bars and status bar in light grey, which
    # against a white drawing canvas reads as a grey frame around the document rather
    # than as one continuous sheet. Only the chrome is touched here: the grid, the
    # symbols and the selection colours are drawn by `CircuitScene` and the symbols
    # themselves, and none of them are affected by this.
    #
    # The one deliberate exception is the armed palette tile, which stays blue - it has
    # to be the most visible thing in the panel for a user to know what their next
    # click will do.

    @staticmethod
    def _stylesheet() -> str:
        """The window's chrome, styled entirely from `app/colors.py`.

        Every colour used to be typed into this string, which made it a second
        colour set that no test could see and no one could change safely (R14). It
        is now built by `colors.stylesheet()`, so the canvas, the border, the text
        and the one accent are defined in exactly one place - and the CSS template
        lives beside the tokens it interpolates rather than 1600 lines away in the
        window.

        The comment about the properties form moved with it: the near-white spin
        boxes it describes are still a real bug it prevents.
        """
        return colors.stylesheet()

    # --- docks --------------------------------------------------------------
    #
    # Each panel is built by its own method and returns the dock, so the View > Panels
    # menu in _init_menus can bind a checkbox straight to the dock it controls.
    # Splitting them out is what fixes the bug where unticking one panel hid all three.

    def _make_system_dock(self) -> QDockWidget:
        """The slim palette dock (R5 / U3, order changed in U4).

        This is its OWN narrow dock, NOT tabbed with anything. U4 put the AI dock on
        the far right, so the layout is now:

            [canvas] | [Palette, 60 px] | [AI Assistant, 230 px]

        `_mount_ai_dock` must run first so that `splitDockWidget` has the AI dock to
        split the palette against - and splitting the palette to the LEFT of the AI
        dock is exactly what makes the AI dock the rightmost one.
        """
        dock = QDockWidget("Symbols", self)
        dock.setObjectName("dock-system")
        self.palette = PalettePanel()
        self.palette.tile_clicked.connect(self._on_palette_tile)
        dock.setWidget(self.palette)
        # FLOOR only — no ceiling. Setting both min and max to PALETTE_DOCK_WIDTH
        # froze the Qt splitter: the palette became a rigid segment, so grabbing the
        # divider between the palette and the AI panel did nothing (the AI panel could
        # not be dragged wider/narrower when the Symbols panel was open).
        # With only a floor the splitter stays live: when the owner drags the AI
        # divider, the canvas absorbs the change while the palette stays slim because
        # PalettePanel.setMinimumWidth (two icon columns = 58 px) means it will not
        # request more space than it needs.
        dock.setMinimumWidth(PALETTE_DOCK_WIDTH)
        self.addDockWidget(Qt.RightDockWidgetArea, dock)
        # U4: the palette goes to the LEFT of the AI dock, which is now the
        # rightmost panel. `splitDockWidget(first, second, Horizontal)` puts
        # `second` to the RIGHT of `first`, so the palette has to be `first`.
        # Getting these two the wrong way round is exactly what left the palette
        # on the far right before.
        self.splitDockWidget(dock, self._docks["ai"], Qt.Horizontal)
        # Pin the opening width to exactly PALETTE_DOCK_WIDTH without locking the
        # ceiling. resizeDocks is the same mechanism the splitter uses at runtime,
        # so this is the correct way to set a starting size on a live splitter.
        self.resizeDocks([dock], [PALETTE_DOCK_WIDTH], Qt.Horizontal)
        return dock

    def _make_properties_dialog(self) -> PropertiesDialog:
        """The properties WINDOW (U4), replacing the properties dock.

        The owner asked for properties to stop being a side panel and to open as a
        window on double-click. So there is no `QDockWidget` for them any more, and
        no `View > Panels` entry - a panel that is not there cannot be unticked.

        The `PropertiesPanel` itself is created here, once, and the dialog hosts it.
        `EditorWindow.properties` still points at that same object, so every
        existing test and every `changed` connection keeps working against the real
        form rather than a copy.
        """
        self.properties = PropertiesPanel()
        self.properties.changed.connect(self._on_param_changed)
        dialog = PropertiesDialog(self.properties, self)
        self._properties_dialog = dialog
        return dialog

    def _make_transformer_dialog(self) -> TransformerDialog:
        """The ETAP-style transformer dialog (docs/etap_editor/PLAN.md, Piece 5).

        Separate from the properties window on purpose: the tabs, the derived
        rows and the OK-is-one-undo-step contract live in `app/dialogs/`, and
        Piece 6 gives every other class its own dialog through this same
        route. Double-click is the only door: transformers stop opening the
        plain properties window the moment this exists.
        """
        dialog = TransformerDialog(self)
        dialog.applied.connect(self._on_element_dialog_applied)
        self._transformer_dialog = dialog
        return dialog

    def _make_load_dialog(self) -> LoadDialog:
        """The ETAP-style load dialog (Piece 6).

        Same contract as the transformer dialog: tabs, derived rows, and
        OK-is-one-undo-step. Double-click on a load symbol opens this dialog.
        """
        dialog = LoadDialog(self)
        dialog.applied.connect(self._on_element_dialog_applied)
        self._load_dialog = dialog
        return dialog

    def _make_capacitor_dialog(self) -> CapacitorDialog:
        """The ETAP-style capacitor dialog (Piece 6).

        Same contract as the transformer and load dialogs: tabs, derived rows,
        and OK-is-one-undo-step. Double-click on a capacitor symbol opens this
        dialog.
        """
        dialog = CapacitorDialog(self)
        dialog.applied.connect(self._on_element_dialog_applied)
        self._capacitor_dialog = dialog
        return dialog

    def _make_generator_dialog(self) -> GeneratorDialog:
        """The ETAP-style generator dialog (Piece 6).

        Same contract as the transformer and load dialogs: tabs, derived rows,
        and OK-is-one-undo-step. Double-click on a generator symbol opens this
        dialog.
        """
        dialog = GeneratorDialog(self)
        dialog.applied.connect(self._on_element_dialog_applied)
        self._generator_dialog = dialog
        return dialog

    def _make_vsource_dialog(self) -> VsourceDialog:
        """The ETAP-style Vsource dialog (Piece 6).

        Same contract: tabs, derived rows, and OK-is-one-undo-step.
        Double-click on a Vsource symbol opens this dialog.
        """
        dialog = VsourceDialog(self)
        dialog.applied.connect(self._on_element_dialog_applied)
        self._vsource_dialog = dialog
        return dialog

    def _make_line_dialog(self) -> LineDialog:
        """The ETAP-style Line dialog (Piece 6).

        Same contract: tabs, conditional impedance fields, and OK-is-one-undo-step.
        Double-click on a WireItem with edge_type="line" opens this dialog.
        """
        dialog = LineDialog(self)
        dialog.applied.connect(self._on_element_dialog_applied)
        self._line_dialog = dialog
        return dialog

    def _make_script_dock(self) -> QDockWidget:
        """Bottom, upper half: the compiled OpenDSS text.

        Its OWN dock, not half of a shared one. The two used to be a single dock
        holding a splitter, which put them behind ONE checkbox: unticking "Message
        Log" took the script away as well, and the script was open on every start
        whether the owner wanted it or not. Two docks means two checkboxes, and
        closing either one leaves the other exactly as it was.

        The script panel shows exactly what `compile_circuit` produces - the same
        string, byte for byte - so what the user reads is what OpenDSS will be fed. A
        paraphrased or prettified version would be a second, quietly different source
        of truth, which is the failure this step is about.

        The "Edit DSS Code" button lets the user edit the raw DSS text directly.
        Changes are applied by re-importing the DSS and redrawing the circuit.
        """
        dock = QDockWidget("OpenDSS script", self)
        dock.setObjectName("dock-script")

        # Toolbar for the script dock with the Edit button
        script_toolbar = QToolBar("Script Actions", self)
        script_toolbar.setObjectName("script-toolbar")
        script_toolbar.setIconSize(QSize(16, 16))

        self._edit_dss_action = QAction("Edit DSS Code", self)
        self._edit_dss_action.setCheckable(True)
        self._edit_dss_action.setToolTip("Toggle editing of the OpenDSS script. When checked, you can modify the DSS text directly. Uncheck to apply changes and reload the circuit.")
        self._edit_dss_action.toggled.connect(self._on_edit_dss_toggled)
        script_toolbar.addAction(self._edit_dss_action)

        # Apply button (only enabled when editing)
        self._apply_dss_action = QAction("Apply", self)
        self._apply_dss_action.setEnabled(False)
        self._apply_dss_action.setToolTip("Apply the edited DSS code and reload the circuit diagram.")
        self._apply_dss_action.triggered.connect(self._on_apply_dss)
        script_toolbar.addAction(self._apply_dss_action)

        # Revert button (only enabled when editing)
        self._revert_dss_action = QAction("Revert", self)
        self._revert_dss_action.setEnabled(False)
        self._revert_dss_action.setToolTip("Discard edits and restore the compiled script from the diagram.")
        self._revert_dss_action.triggered.connect(self._on_revert_dss)
        script_toolbar.addAction(self._revert_dss_action)

        # Store original script for revert
        self._original_script_text = ""

        # Script view with toolbar
        container = QWidget()
        layout = QVBoxLayout(container)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(script_toolbar)

        self.script_view = QPlainTextEdit()
        self.script_view.setReadOnly(True)
        self.script_view.setFont(QFont("DejaVu Sans Mono", 8))
        self.script_view.setPlaceholderText(
            "The compiled OpenDSS commands appear here as you draw.")
        # A real floor, so the script cannot be squeezed to a sliver.
        self.script_view.setMinimumHeight(110)
        layout.addWidget(self.script_view)

        dock.setWidget(container)
        self.addDockWidget(Qt.BottomDockWidgetArea, dock)
        return dock

    def _on_edit_dss_toggled(self, checked: bool) -> None:
        """Toggle DSS script editing mode."""
        if checked:
            # Enter edit mode: store original, make editable, enable Apply/Revert
            self._original_script_text = self.script_view.toPlainText()
            self.script_view.setReadOnly(False)
            self._apply_dss_action.setEnabled(True)
            self._revert_dss_action.setEnabled(True)
            self._edit_dss_action.setText("Editing...")
            self.log("Editing DSS script — click Apply to reload circuit, Revert to discard")
        else:
            # Exit edit mode without applying (user clicked the toggle again)
            self._exit_dss_edit_mode(apply=False)

    def _on_apply_dss(self) -> None:
        """Apply the edited DSS script and reload the circuit."""
        edited_script = self.script_view.toPlainText()
        if not edited_script.strip():
            self.log("Cannot apply: script is empty")
            return

        # Try to import the edited DSS
        from core.designer.importer import ImportFailure, import_dss

        try:
            imported = import_dss(edited_script)
        except ImportFailure as exc:
            self.log(f"Failed to import edited DSS: {exc}")
            QMessageBox.critical(self, "Import Failed",
                                 f"Could not import the edited DSS:\n{exc}")
            return

        # Successfully imported - now reload the circuit into the scene
        circuit_data = imported["circuit"]
        from core.designer.model import Circuit
        circuit = Circuit.model_validate(circuit_data)

        # Reset the scene and load the new circuit
        self.undo_stack.clear()
        report = self.scene.load_circuit(circuit, **self._layout_arguments())
        self._dss_path = None  # Edited script is not from a file
        self._data = circuit
        self._arm_tool(None)
        self.clear_overlay()
        self._solved_voltages = {}
        self.refresh_script()
        self._fit()

        self.log(f"Applied edited DSS: {report['symbols']} symbols, "
                 f"{report['wires']} connections")
        for warning in imported["warnings"]:
            self.log(f"Warning: {warning}")
        for note in report["problems"]:
            self.log(f"Not drawn: {note}")
        for name in imported["unsupported"]:
            self.log(f"Not modelled by the editor yet: {name}")
        for name in imported["passthrough"]:
            self.log(f"Kept in the script as it was, not drawn: {name}")

        self._origin_label.setText("from edited DSS — read-only until you edit")
        self._update_title()

        # Exit edit mode
        self._exit_dss_edit_mode(apply=True)

    def _on_revert_dss(self) -> None:
        """Revert to the original compiled script."""
        self.script_view.setPlainText(self._original_script_text)
        self._exit_dss_edit_mode(apply=False)
        self.log("Reverted to compiled script from diagram")

    def _exit_dss_edit_mode(self, apply: bool) -> None:
        """Exit DSS editing mode, updating UI state."""
        self.script_view.setReadOnly(True)
        self._apply_dss_action.setEnabled(False)
        self._revert_dss_action.setEnabled(False)
        self._edit_dss_action.blockSignals(True)
        self._edit_dss_action.setChecked(False)
        self._edit_dss_action.setText("Edit DSS Code")
        self._edit_dss_action.blockSignals(False)
        if not apply:
            # If not applying, restore original text (in case user edited but didn't apply)
            self.script_view.setPlainText(self._original_script_text)

    def _make_messages_dock(self) -> QDockWidget:
        """Bottom, lower half: the message log.

        This is the one that stays open. The script is something the owner asks to
        look at; the log is the standing answer to "what just happened", so it is
        what the window opens with.
        """
        dock = QDockWidget("Message Log", self)
        dock.setObjectName("dock-messages")
        log = QPlainTextEdit()
        log.setReadOnly(True)
        # Same reason the side docks have a floor: a dock body with no minimum width
        # is free to collapse, and the Message Log did exactly that.
        log.setMinimumWidth(190)
        log.setMinimumHeight(80)
        dock.setWidget(log)
        self._log_view = log
        self.addDockWidget(Qt.BottomDockWidgetArea, dock)
        return dock

    def _stack_bottom_docks(self) -> None:
        """Script above, log below, one draggable divider, script closed.

        `splitDockWidget(first, second, Vertical)` puts `second` UNDER `first`, so
        the script has to be `first` to keep the order the panes have always been
        in. It also keeps the draggable line the old QSplitter gave: a border
        cannot be pulled, and a dock separator can.

        The script then starts hidden (decision D2 in `docs/plan/ux_plan.md`):
        the window opens with the log and the canvas, and the script is one tick
        away in `View > Panels`. It is hidden through the dock, not through the
        checkbox, because the menu is built after the docks - a dock cannot be
        hidden by an action that does not exist yet.
        """
        self.splitDockWidget(self._script_dock, self._messages_dock, Qt.Vertical)
        self._script_dock.setVisible(False)
        # With the script closed the log is the whole bottom strip, and Qt's own
        # share of the height leaves it either a sliver or most of the window.
        # The split above is what divides the strip when the script is ticked.
        self.resizeDocks([self._messages_dock], [LOG_DOCK_HEIGHT], Qt.Vertical)

    def _init_docks(self) -> None:
        """Create the docks (U4 layout: AI rightmost, palette to its left).

        Creation order matters, and it is the reverse of U3's:

        1. AI dock — added to the right area FIRST, so it anchors the right-hand
           column at 230 px and becomes the rightmost panel.
        2. System (palette) dock — added to the right area, then
           `splitDockWidget` moves it to the LEFT of the AI dock. This gives the
           layout the owner asked for: canvas | Palette (60) | AI Assistant (230).
        3. Script dock, then messages dock — both in the bottom area, and then
           `_stack_bottom_docks` splits them against each other and closes the
           script. The log is the one left open; the script is a tick in
           `View > Panels`.

        The properties **dock** is gone (U4): properties are a window now, opened
        by double-clicking an element, so there is no dock to create here and no
        `View > Panels` entry to untick.
        """
        if not self._docks:
            self._docks["ai"] = self._make_ai_dock()
            self._system_dock = self._make_system_dock()   # splits left of the AI dock
            self._script_dock = self._make_script_dock()
            self._messages_dock = self._make_messages_dock()
            self._docks["system"] = self._system_dock
            self._docks["script"] = self._script_dock
            self._docks["messages"] = self._messages_dock
            self._stack_bottom_docks()
            # The properties window: created once, shown on double-click. Not a
            # dock, so it is not in `_docks` and the panels menu cannot reach it.
            self._make_properties_dialog()
            # Piece 5: the transformer's own tabbed dialog, same rules.
            self._make_transformer_dialog()
            # Piece 6: the load's own tabbed dialog.
            self._make_load_dialog()
            # Piece 6: the capacitor's own tabbed dialog.
            self._make_capacitor_dialog()
            # Piece 6: the generator's own tabbed dialog.
            self._make_generator_dialog()
            # Piece 6: the vsource's own tabbed dialog.
            self._make_vsource_dialog()
            # Piece 6: the line's own tabbed dialog.
            self._make_line_dialog()
        self._mount_ai_dock()

    def _make_ai_dock(self) -> QDockWidget:
        """Build the AI dock itself, without mounting it into the layout yet.

        Split out from `_mount_ai_dock` because U4 needs the dock to EXIST before
        the palette is built: `_make_system_dock` splits the palette against it,
        and `splitDockWidget` needs a real dock to split against. The keys and the
        engine wiring happen here; where it sits is `_init_docks`'s business.
        """
        dock = AIDock(self._ensure_session())
        gemini_key, groq_key, mistral_key = load_cloud_keys()
        dock.set_cloud_keys(gemini_key, groq_key, mistral_key)
        # An AI tool that changes the engine does NOT redraw the drawing. It sets
        # this flag instead, and the user is told what it means.
        dock.circuit_state_changed.connect(self._on_ai_circuit_state_changed)
        # The pre-turn gate and the one short sentence. Both run on the GUI
        # thread inside the dock's _on_send_clicked, before the input is
        # cleared and before anything reaches a provider. Installed HERE, next
        # to the one other thing the dock needs from this window, so they move
        # with the dock and cannot be forgotten when it is re-mounted.
        dock.set_before_turn_hook(self.before_turn)
        dock.set_turn_context_hook(self._turn_context_sentence)
        # S22: a finished skill run is what makes File > Export live.
        # Analysis skills never touch the engine, so this signal -
        # not circuit_state_changed - is the only event that fires
        # for the runs whose reports most need exporting.
        dock.skill_report_stored.connect(self._refresh_ai_export_actions)
        self.addDockWidget(Qt.RightDockWidgetArea, dock)
        # A width FLOOR, and deliberately NO ceiling. The old code pinned BOTH
        # minimum and maximum to DOCK_WIDTH, which froze Qt's splitter handle:
        # the owner could not drag the AI panel wider at all. Removing the
        # maximum makes the divider draggable, so the panel can be extended and
        # shrunk back. The floor stops it collapsing; the content's own minimum
        # (the Provider/Model selectors plus the Clear button) sits above it and
        # is the real lower limit, so no resizeDocks is needed to set the opening
        # width - Qt lays the dock out at its natural size and the owner drags.
        dock.setMinimumWidth(DOCK_WIDTH)
        return dock

    def _mount_ai_dock(self) -> None:
        """Finish the AI dock: show it, drop any stale snapshot, refresh its status.

        The wiring is copied from the old viewer (`app/main_window.py:305-314`)
        rather than imported from it: the old window is removed in step 14, and
        importing it would make the new editor depend on the code it replaces.

        U4: the AI dock is the RIGHTMOST panel and the palette sits to its left.
        U3 tabbed AI with Properties; Properties is now a window, so there is no
        tab group on the right at all any more:
            [canvas] | [Palette, 60 px] | [AI Assistant, 230 px]

        The keys come from `app/ai_settings.py`, which reads the new
        `PowerCopilot` settings and falls back to the old `CircuitViewer` ones, so
        a key the owner already saved is not lost. The values go straight into the
        dock and are never logged or shown.
        """
        dock = self._docks["ai"]
        # U3 left the AI tab unraised because it shared a tab group with Properties
        # and something had to be on top. There is no tab group now, so it raises
        # itself - a dock nobody has raised can come up behind the palette.
        dock.raise_()
        # A snapshot left by a PREVIOUS window belongs to a drawing nobody is
        # looking at any more. Deleting it here is what keeps the status bar's
        # "AI: nothing to see" state true: without this the file stayed
        # on disk, the model was still told to read it, and a fresh window could
        # be answered with yesterday's circuit (measured in the review).
        self._discard_stale_ai_snapshot()
        self._refresh_ai_view_status()

    def _discard_stale_ai_snapshot(self) -> None:
        """Delete a snapshot from an earlier session. A folder we cannot touch is
        reported in the ordinary plain words, never a crash: a read-only circuits
        folder (a packaged exe under Program Files) is a real case.
        """
        try:
            discard_stale_snapshot(self._allowed_root())
        except SnapshotError as exc:
            self.log(f"The AI cannot see your drawing: {exc}")

    # --- zoom ---------------------------------------------------------------

    def _on_zoom_changed(self, slider_value: int) -> None:
        """The canvas zoomed itself; put the slider and the label where it now is."""
        if self._zoom_slider.value() != slider_value:
            self._zoom_slider.blockSignals(True)
            self._zoom_slider.setValue(slider_value)
            self._zoom_slider.blockSignals(False)
        self._zoom_label.setText(f"{(self.view.transform().m11() or 1.0) * 100.0:.0f}%")

    def _on_slider_zoom(self, value: int) -> None:
        self.view.set_zoom(zoom_for_slider(value))
        self._on_zoom_changed(self.view.zoom_to_slider())

    def _init_view_toolbar(self) -> None:
        """A compact bar of the view commands, with tooltips (PHASE 1d).

        A NEW toolbar, not the removed place-a-symbol one: this carries only the
        zoom commands, reusing the very QActions the View menu already holds, so
        there is no second handler to drift from the first.

        U4: the Drag/Select toggle goes at the FRONT of this bar, so it sits in the
        top strip beside the menus where the owner asked for it. It is added to
        this EXISTING toolbar rather than a new one, because two toolbars would be
        two rows - and ETAP wastes three rows on exactly that, which R8 forbids.
        """
        bar = QToolBar("View", self)
        bar.setObjectName("view-toolbar")
        bar.setMovable(False)
        bar.addWidget(self._make_mode_button())
        bar.addSeparator()
        bar.addAction(self.zoom_fit_action)
        bar.addAction(self.zoom_100_action)
        bar.addAction(self.zoom_in_action)
        bar.addAction(self.zoom_out_action)
        bar.addAction(self.center_action)
        bar.addAction(self.zoom_selection_action)
        self.addToolBar(bar)
        self._view_toolbar = bar

    def _make_mode_button(self) -> QToolButton:
        """The Drag/Select toggle the owner asked for on the top bar.

        A real `QToolButton`, checkable, whose CHECKED state means DRAG. So:

        * checked   = DRAG  - left-drag anywhere pans, the pointer is an open hand;
        * unchecked = SELECT - left-drag rubber-bands a selection, the pointer is
          the normal arrow, and dragging a symbol moves it.

        Checked means DRAG so that the button reads the way the cursor does: ticked,
        you can drag the canvas.

        The button owns the label and the state; `set_drag_mode` owns what the view
        does. They are wired together here once, so the button and the canvas can
        never disagree - and a test that pokes the button is testing the same path
        a user's click takes.
        """
        button = QToolButton(self)
        button.setObjectName("mode-toggle")
        button.setCheckable(True)
        button.setText("Drag")
        button.setToolTip(
            "Drag: drag the canvas with the left button (the pointer becomes a "
            "hand).\nSelect: drag a box to select, drag symbols to move them.")
        # `toggled` carries the new state, so this does not need `isChecked()` and
        # cannot get the two out of step.
        button.toggled.connect(lambda checked: self.set_drag_mode(checked))
        self._mode_button = button
        return button

    def set_drag_mode(self, drag: bool) -> None:
        """Turn Drag mode (True) or Select mode (False) on or off.

        The view is told first, then the button, and the button is only set when it
        is NOT already in that state - setting it unconditionally would re-emit
        `toggled`, which would call this again. That round trip is harmless today
        and would not stay harmless.
        """
        self.view.drag_mode_canvas = bool(drag)
        # The cursor has to be recomputed now: switching modes changes what the
        # pointer is promising, and leaving the old shape up would be a lie in one
        # direction or the other.
        self.view._reset_pan_cursor()
        if self._mode_button.isChecked() != bool(drag):
            self._mode_button.setChecked(bool(drag))
        self.log("Drag mode - drag the canvas" if drag
                 else "Select mode - drag a box to select, drag symbols to move them")

    # --- layout (PHASE 2a) ---------------------------------------------------

    def set_layout_mode(self, name: str) -> None:
        """Select a layout mode and apply it immediately to an open drawing."""
        if name not in ("file", "schematic-tb", "schematic-lr"):
            return
        self._layout_name = name
        window_settings.write(window_settings.LAYOUT_KEY, name)
        for key, action in self._layout_actions.items():
            action.setChecked(key == name)
        title = {
            "file": "Use file coordinates",
            "schematic-tb": "Auto schematic (top-down)",
            "schematic-lr": "Auto schematic (left-right)",
        }[name]
        self.log(f"Layout selected: {title}")
        self._status_label.setText(f"Layout selected: {title}")
        if self.scene.symbols():
            self.relayout()

    def _layout_arguments(self, from_project: bool = False) -> dict:
        """Pass the selected import mode, or preserve saved project positions."""
        if from_project:
            return {"from_project": True}
        return {"layout_mode": self._layout_name}

    def _sync_relayout_action(self) -> None:
        """Re-layout needs a drawing; an empty canvas says so instead of failing."""
        self.relayout_action.setEnabled(bool(self.scene.symbols()))

    def relayout(self) -> None:
        """Apply the selected layout to the drawing as one undoable action."""
        if not self.scene.symbols():
            self.log("Nothing drawn to lay out")
            return
        from core.designer.schematic_adapter import (
            adapt_schematic,
            resolve_layout_mode,
        )

        source = (self._data if self._layout_name == "file" and self._data is not None
                  else self.scene.to_circuit())
        mode, warnings = resolve_layout_mode(source, self._layout_name)
        self.scene.schematic_symbols_visible = mode in ("schematic-tb", "schematic-lr")
        self.scene.update()
        if mode == "file":
            laid_out = autolayout(source, direction=TOP_DOWN, overwrite=False)
        else:
            orientation = "TB" if mode == "schematic-tb" else "LR"
            adaptation = adapt_schematic(source, orientation=orientation)
            laid_out = adaptation.circuit
            warnings.extend(adaptation.warnings)

        nodes = {node.id: node for node in laid_out.nodes}
        before = {
            item: {
                "position": QPointF(item.pos()),
                "rotation": item.rotation(),
                "width": getattr(item, "bar_width", None),
            }
            for item in self.scene.symbols()
        }
        after = {}
        for item in self.scene.symbols():
            node = nodes.get(item.node_id)
            if node is None or node.position is None:
                continue
            after[item] = {
                "position": QPointF(node.position.x, node.position.y),
                "rotation": node.rotation,
                "width": node.width,
            }
        before_waypoints = {
            wire: [QPointF(point) for point in wire.waypoints]
            for wire in self.scene.wires()
        }
        edge_waypoints = {edge.id: edge.waypoints for edge in laid_out.edges}
        after_waypoints = {
            wire: ([QPointF(point.x, point.y)
                    for point in edge_waypoints[wire.edge_id]]
                   if edge_waypoints.get(wire.edge_id) else [])
            for wire in self.scene.wires()
        }
        title = ("Use file coordinates" if mode == "file" else
                 "Auto schematic (top-down)" if mode == "schematic-tb" else
                 "Auto schematic (left-right)")
        if before == after and before_waypoints == after_waypoints:
            self.log(f"Layout already applied: {title}")
            for warning in warnings:
                self.log(f"Layout warning: {warning}")
            self._status_label.setText(f"Layout mode: {title}")
            return
        self.undo_stack.push(RelayoutSymbols(
            before, after, before_waypoints, after_waypoints))
        self._fit()
        self.log(f"Re-laid out: {title} (one undo step restores positions)")
        for warning in warnings:
            self.log(f"Layout warning: {warning}")
        self._status_label.setText(f"Layout mode: {title}")

    def set_zoom_speed(self, name: str) -> None:
        """The wheel zoom multiplier, remembered (PHASE 1a)."""
        if name not in ZOOM_SPEEDS:
            return
        self._zoom_speed_name = name
        self.view.zoom_speed = ZOOM_SPEEDS[name]
        window_settings.write(window_settings.ZOOM_SPEED_KEY, name)
        self.log(f"Zoom speed: {name}")

    def _fit(self) -> None:
        """Frame the whole circuit with a 5% margin (PHASE 1d).

        Fits the circuit's own box (`CircuitScene.content_rect`), not the scene:
        the scene also holds the results overlay and the connection dots, and
        counting those made a fit on an empty canvas frame a box that was not the
        drawing at all. Naming ``content_rect`` is also why this no longer has to
        know the overlay attributes by name.

        With nothing drawn it returns to 100%, which is what a user asking to fit
        an empty canvas means.
        """
        self.view.resetTransform()
        rect = self.scene.content_rect()
        if not rect.isEmpty():
            margin = max(rect.width(), rect.height()) * FIT_MARGIN
            self.view.fitInView(rect.adjusted(-margin, -margin, margin, margin),
                                Qt.KeepAspectRatio)
        self.view.set_zoom(self.view.transform().m11())
        if not rect.isEmpty():
            # `fitInView` lands within a pixel of the middle rather than on it: the
            # scroll bars hold whole device pixels and the rounding ends up in the
            # centring. `center_on` snaps the last fraction, which is what "centres
            # the circuit" has to mean (PHASE 1d).
            self.view.center_on(rect.center())
        self._on_zoom_changed(self.view.zoom_to_slider())

    def center_on_circuit(self) -> None:
        """Centre the circuit on screen without changing the zoom (PHASE 1d)."""
        rect = self.scene.content_rect()
        if rect.isEmpty():
            self.log("Nothing drawn to centre on")
            return
        self.view.center_on(rect.center())

    def zoom_to_selection(self) -> None:
        """Frame whatever is selected (PHASE 1d)."""
        items = self.scene.selected_symbols() + self.scene.selected_wires()
        if not items:
            self.log("Select something first, then Zoom to Selection")
            return
        rect = items[0].sceneBoundingRect()
        for item in items[1:]:
            rect = rect.united(item.sceneBoundingRect())
        margin = max(rect.width(), rect.height()) * FIT_MARGIN
        self.view.fitInView(rect.adjusted(-margin, -margin, margin, margin),
                            Qt.KeepAspectRatio)
        self.view.set_zoom(self.view.transform().m11())
        # Same final snap as `_fit`: fitInView rounds to whole pixels.
        self.view.center_on(rect.center())
        self._on_zoom_changed(self.view.zoom_to_slider())

    def zoom_100(self) -> None:
        """Back to 1:1, one scene unit per pixel (PHASE 1d)."""
        self.view.set_zoom(1.0)
        self._on_zoom_changed(self.view.zoom_to_slider())

    # --- logging -------------------------------------------------------------

    def log(self, message: str, *, error: bool = False) -> None:
        """One line to the status bar and the Message Log.

        `error=True` writes the line in RED in the log. That is the colour a
        compile that failed on the Send path gets (decision D10): the drawing
        could not be measured, so the question is blocked and the owner sees
        why in the same place every other message goes. The red comes from
        `app/colors.py::AI_STATUS_ALERT` - the one colour set (R14) - so no
        literal is introduced here.

        The message is escaped before it reaches `appendHtml`, so a validator
        sentence that happens to contain `<`, `>` or `&` is shown as text and
        never interpreted as markup.
        """
        self._status_label.setText(message)
        if getattr(self, "_log_view", None) is not None:
            if error:
                colour = colors.AI_STATUS_ALERT.name()
                self._log_view.appendHtml(
                    f"<span style='color: {colour};'>"
                    f"{html.escape(message)}</span>"
                )
            else:
                self._log_view.appendHtml(html.escape(message))

    def compile_and_solve(self) -> None:
        """Compile then solve, as one gesture (Study menu / toolbar).

        Study > Compile still works on its own; there is no keyboard shortcut
        for Compile or Solve (the owner removed F5 and F6), so Study > Solve or
        this gesture are the ways to solve by hand. It does NOT short-circuit:
        if the compile fails, nothing is solved, because solving a circuit that
        did not compile would report an answer for a circuit that is not the
        one on the screen.
        """
        before = self.undo_stack.count()
        self.compile()
        if not self._session or not self._session.is_loaded:
            return
        self.solve()
        if self.undo_stack.count() != before:
            # Nothing above pushes commands. This guards against a future edit quietly
            # making Solve undoable, which would be wrong.
            self.log("Note: Compile+Solve should not add undo entries")

    def _show_settings(self) -> None:
        """Circuit-wide settings - things that belong to the whole circuit, not to any
        one element.

        Only the system base frequency for now. It is emitted as
        `set defaultbasefrequency=` in the script, so changing it re-emits the script and
        the next Compile/Solve picks it up. There is no separate code path, which is the
        point: what you set here is what OpenDSS is told.
        """
        dialog = QDialog(self)
        dialog.setWindowTitle("Circuit settings")
        layout = QVBoxLayout(dialog)
        form = QFormLayout()
        frequency = QDoubleSpinBox()
        frequency.setDecimals(3)
        frequency.setRange(45.0, 70.0)
        frequency.setSingleStep(0.1)
        frequency.setValue(self.base_frequency)
        form.addRow("System base frequency (Hz)", frequency)
        layout.addLayout(form)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok
                                   | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        if dialog.exec():
            self.base_frequency = frequency.value()
            self.refresh_script()
            self.log(f"Base frequency set to {self.base_frequency:g} Hz")

    def _voltage_lookup(self) -> dict:
        """bus name -> solved pu voltage, or {} before a solve.

        The last solve's voltages are cached, so the hover card can read them without
        the scene knowing anything about a session.
        """
        return dict(getattr(self, "_solved_voltages", {}))

    def _on_hint_changed(self, scene_pos) -> None:
        """Move the blue dots, and show or hide the hover card.

        Both are driven from one signal and one place, so they can never disagree about
        where the pointer is.
        """
        if scene_pos is None:
            self._hints.clear_dots()
            self._hover.hide_card()
            return
        self._hints.set_points(self.scene.connect_hints(scene_pos))
        readout = self.scene.hover_readout(scene_pos)
        if readout is None:
            self._hover.hide_card()
        else:
            title, rows, anchor = readout
            self._hover.show_for(title, rows, anchor)

    def _bus_positions(self) -> dict:
        """Where each bus NAME sits on the canvas, for the voltage badges.

        Keyed by the name the compiler will give the bus, which `connectivity` owns
        (`scene.bus_names()`): a busbar's `Bus name` parameter when it has one, its
        node id when it does not. Keying by node id alone was right only while every
        busbar was unnamed, and every busbar of an imported feeder arrives carrying
        the file's real bus name.

        The value is the busbar ITEM, not a coordinate: the voltage badge is
        parented to it, so it travels with the bus when the bus is dragged. A bus
        with no busbar - one that only exists because two terminals were wired
        together - gets no badge rather than one parked at the origin.
        """
        names = self.scene.bus_names()
        out = {}
        for item in self.scene.symbols():
            if item.kind == "busbar":
                for bus in names.get(item.node_id) or []:
                    out[bus] = item
        return out

    def _ensure_session(self):
        if self._session is None:
            from core.session import CircuitSession

            self._session = CircuitSession()
        return self._session

    def compile(self) -> None:
        """Send the drawing to the engine as a script.

        The text compiled in step 10 is the text sent here - not a second
        compilation path - so what the user read in the script panel is what the
        engine gets.

        Compile compiles and nothing else. It no longer publishes the AI's view: that
        happens by itself on the Send path, when the drawing has actually
        changed. Writing it here would make the AI's copy match the drawing
        after a compile even when the drawing had not been asked about, which is
        the opposite of "the AI always answers about the latest drawing".
        """
        self.clear_overlay()
        script = self.script_view.toPlainText()
        if not script.strip():
            self.log("Nothing to compile: the canvas is empty")
            return
        result = self._ensure_session().compile_script(script)
        if not result.ok:
            for message in result.errors:
                self.log(f"Compile failed: {message}")
            self.log("Compile FAILED")
            return
        # The flag means "which circuit the engine holds". Compiling reloads
        # the engine FROM the drawing, so it now holds the drawing again -
        # whatever an AI tool did before is gone. Clearing here, on the manual
        # compile, is the one place the user can PROVE that.
        #
        # D6-a: show_results() no longer clears this flag. A solve runs power
        # flow on whatever is loaded; it does not reload the drawing. Clearing
        # it on a solve would erase an AI's fix on a Solve and then silently let
        # next question answer about the drawing instead. Neither path ever
        # rebuilds the drawing from the engine: the drawing is the user's work.
        if self._ai_changed_engine:
            self._ai_changed_engine = False
            self._refresh_ai_view_status()
        for warning in result.warnings:
            self.log(f"Warning: {warning}")
        # The session's CompileResult has no `commands` - that field belongs to the
        # designer's compiler result, a different class that shares the name. Count
        # what the engine reports rather than reaching for a field that is not there.
        data = result.data
        self.log(f"Compiled: {len(data.buses)} buses, {len(data.elements)} elements")

    def solve(self, *, quiet: bool = False) -> None:
        """Solve, then paint the answer on the drawing.

        Solving an already-compiled circuit is the normal path. Compiling first is
        allowed, because a user who drew something new and pressed Solve means it.

        `quiet=True` is the pre-turn gate (decision D2): the success lines belong
        to the gate's own single Message Log line, so they are suppressed here.
        Failure lines are still written - a non-converging solve is true on every
        question, not only on a manual one, and the owner should know.
        """
        if not self._session or not self._session.is_loaded:
            self.compile()
            if not self._session or not self._session.is_loaded:
                self.log("Solve FAILED: nothing compiled")
                return
        try:
            summary = self._session.solve()
        except Exception as exc:
            self.log(f"Solve FAILED: {exc}")
            return
        if not summary["converged"]:
            self.log(f"Solve did not converge after {summary['iterations']} iterations")
            return
        if not quiet:
            self.log(f"Load {summary['total_load_kw']:.1f} kW   "
                     f"Losses {summary['losses_kw']:.1f} kW / {summary.get('losses_kvar', 0.0):.1f} kVAR")
        self.show_results(quiet=quiet)

    def show_results(self, *, quiet: bool = False) -> None:
        """Put one voltage badge on every bus that has a place to put one.

        `quiet=True` (the pre-turn gate) paints the badges but writes no line:
        see `solve()`.

        D6-a: a solve runs power flow on whatever the engine holds, it does
        not reload the drawing, so it does NOT clear the AI-changed flag. The
        flag is cleared only when the engine is reloaded from the drawing
        (`compile()` / `_compile_for_question()`) or when the AI loads the
        snapshot (`_on_ai_circuit_state_changed`). If the flag is still set
        after a solve, the badges go grey here - the solve was of a circuit
        the drawing does not describe, and that must stay visible.
        """
        data = self._session.get_data()
        # Cached so the hover card can read a solved voltage without the scene needing
        # to know that a session exists.
        self._solved_voltages = {b.name: b.voltage_pu_display for b in data.buses}
        # The hover card asks for a voltage by NODE ID, and an imported busbar's node
        # id is not the name the engine knows its bus by. Aliased here, once per
        # solve, rather than on every pointer move.
        for symbol in self.scene.symbols():
            if symbol.kind == "busbar":
                pu = self._solved_voltages.get(str(symbol.params.get("name") or ""))
                if pu is not None:
                    self._solved_voltages[symbol.node_id] = pu
        badges = badges_for(data.buses, self._bus_positions())
        self._overlay.set_badges(badges)
        line_badges = self._build_line_loss_badges()
        self._overlay.set_line_loss_badges(line_badges)
        # set_badges() resets _stale=False (fresh numbers). Re-stale them when
        # the engine holds AI changes the drawing does not describe, so the
        # grey badges correctly reflect "this is not the drawing's circuit".
        self._overlay.set_stale(self._ai_changed_engine)
        self.overlay_action.setEnabled(bool(badges or line_badges))
        low, high = extremes(badges)
        if low and high and not quiet:
            self.log(f"Voltages: lowest {low[1]:.4f} pu at {low[0]}, "
                     f"highest {high[1]:.4f} pu at {high[0]}")
        self._start_flow_animation()

    def _build_line_loss_badges(self) -> list:
        """Create a LineLossBadge for every wire/line on canvas that has series losses."""
        if not self._session or not self._session.is_loaded:
            return []
        try:
            losses = self._session.line_losses()
        except Exception:
            return []
        if not losses:
            return []

        from app.overlays import LineLossBadge, polyline_midpoint
        from core.designer.compiler import compile_circuit

        circuit = self.scene.to_circuit()
        circuit.base_frequency = self.base_frequency

        element_map = getattr(self, "_element_map", None)
        if not element_map:
            try:
                compiled = compile_circuit(circuit)
                element_map = compiled.element_map
                self._element_map = element_map
            except Exception:
                element_map = {}

        id_to_dss = {ref_id: dss_name.lower() for dss_name, ref_id in element_map.items()}
        self.scene.set_line_losses(losses, id_to_dss)

        out = []
        for wire in self.scene.wires():
            dss_name = id_to_dss.get(wire.edge_id)
            param_name = str(wire.params.get("name") or "").lower()

            entry = None
            if dss_name and dss_name in losses:
                entry = losses[dss_name]
            elif param_name and f"line.{param_name}" in losses:
                entry = losses[f"line.{param_name}"]
            elif param_name and param_name in losses:
                entry = losses[param_name]

            if not entry:
                continue

            lkf = entry["loss_kw"]
            lkvf = entry["loss_kvar"]
            if abs(lkf) < 1e-6 and abs(lkvf) < 1e-6:
                continue

            text = f"{lkf:.2f} kW / {lkvf:.2f} kVAR"
            points = wire.points()
            mid, perp = polyline_midpoint(points)
            badge_pos = mid + perp * 12.0
            out.append(LineLossBadge(text, badge_pos, wire))

        return out

    def _start_flow_animation(self) -> None:
        """Start animated blue chevrons flowing along conductors after a successful solve."""
        if not self._session or not self._session.is_loaded:
            return
        from core.designer.compiler import compile_circuit
        from core.designer.flow_direction import edge_flow_reversed

        circuit = self.scene.to_circuit()
        circuit.base_frequency = self.base_frequency

        element_map = getattr(self, "_element_map", None)
        if not element_map:
            try:
                compiled = compile_circuit(circuit)
                element_map = compiled.element_map
                self._element_map = element_map
            except Exception:
                element_map = {}

        try:
            terminal_kw = self._session.terminal_powers()
        except Exception:
            terminal_kw = {}

        try:
            reversed_edges = edge_flow_reversed(circuit, terminal_kw, element_map)
        except Exception:
            reversed_edges = {}

        self.scene.start_flow_animation(reversed_edges)

    def clear_overlay(self) -> None:
        """Remove every badge and stop animated flow arrows.

        Called before any recompile and by New, because a badge showing the results
        of a circuit that is no longer on screen is a lie about what is loaded.
        """
        self._overlay.clear_badges()
        self._ai_rings.clear()
        self.scene.stop_flow_animation()
        self.scene.set_line_losses({})
        if hasattr(self, "overlay_action"):
            self.overlay_action.setEnabled(False)

    # --- File actions -------------------------------------------------------

    @staticmethod
    def _resolve_path(path: str | Path) -> str:
        """Absolute path for a file the user named, however they named it.

        Absolute paths pass through untouched. A relative one is resolved
        against `STARTUP_CWD`, NOT against `Path.cwd()`: `opendssdirect` moves
        the process working directory into the circuit's own directory as soon as
        it loads one, so after any solve `Path.cwd()` is somewhere the user never
        chose and a relative path silently names a different file - or no file.
        The step-13 report recorded this as an unexplained observation; here it
        is the thing that would corrupt an Open Project, so it is fixed rather
        than noted.
        """
        candidate = Path(path)
        if candidate.is_absolute():
            return str(candidate)
        return str((STARTUP_CWD / candidate).resolve())

    def open_dss(self, path: str) -> bool:
        """Import a `.dss` and draw it. True once the canvas holds the feeder.

        The one way a `.dss` file becomes a drawing. Reading - including the
        companion files a feeder references - belongs to
        `core/designer/importer.py`, and laying out and placing belongs to
        `CircuitScene.load_circuit`. What is left here is the reset, and it is
        deliberate: the undo stack, the badge overlay, the cached voltages and
        the selection all described the OLD drawing, and none of them may survive
        into this one.

        The path is made ABSOLUTE at entry, before anything reads it. The engine
        `chdir`s into the circuit's own directory after a solve
        (`opendssdirect`), so a relative path means a different file depending
        on what was solved last - the step-13 report recorded that as an
        unexplained observation and `File > Open` avoided it only by always
        passing an absolute path from a file dialog. A caller that did not
        (`main.py some.dss`, or a test) got whatever the current directory
        happened to be. Resolving here is the one place that can be sure.

        Nothing is solved, and no voltage is shown. The engine holds the FILE's
        circuit once the importer has run; Compile then Solve from the canvas is
        what replaces it with the drawing.
        """
        from core.designer.importer import ImportFailure, import_dss_path
        from core.designer.model import Circuit

        resolved = self._resolve_path(path)
        try:
            imported = import_dss_path(resolved)
        except ImportFailure as exc:
            # A refusal the user can act on, in the importer's own words, and the
            # canvas is left exactly as it was.
            self.log(f"Open failed: {exc}")
            return False
        circuit = Circuit.model_validate(imported["circuit"])

        self.undo_stack.clear()
        report = self.scene.load_circuit(circuit, **self._layout_arguments())
        self._dss_path = resolved
        self._data = circuit
        self._arm_tool(None)
        self.clear_overlay()
        self._solved_voltages = {}
        self.refresh_script()
        self._fit()

        self.log(f"Opened {Path(path).name}: {report['symbols']} symbols, "
                 f"{report['wires']} connections — read-only until you edit")
        self._status_label.setText(f"Layout mode: {report['layout_mode']}")
        self.log(f"Layout mode: {report['layout_mode']}")
        for warning in imported["warnings"]:
            self.log(f"Warning: {warning}")
        for warning in report["warnings"]:
            self.log(f"Layout warning: {warning}")
        for note in report["problems"]:
            self.log(f"Not drawn: {note}")
        for name in imported["unsupported"]:
            self.log(f"Not modelled by the editor yet: {name}")
        for name in imported["passthrough"]:
            self.log(f"Kept in the script as it was, not drawn: {name}")
        self._status_label.setText(f"Layout mode: {report['layout_mode']}")
        self._origin_label.setText(
            f"from file: {Path(path).name} — read-only until you edit")
        self._update_title()
        return True

    def _confirm_discard(self, action: str = "Opening a circuit file") -> str:
        """Ask what to do about an unsaved drawing. Returns "save"/"discard"/"cancel".

        Three buttons now that Save Project exists, which is why the wording is
        parameterised: the same question is asked by `File > New`,
        `File > Open Circuit...` and `File > Open Project...`, and the sentence has
        to name what is about to happen. Cancel is the default and the escape
        key, because losing work is the expensive mistake.

        "Save" then means save-as when the drawing has never been saved, which is
        what a user who pressed it expects. If that save is cancelled, so is the
        whole operation - otherwise Cancel on the file dialog would silently
        discard the drawing the prompt was protecting.

        The record of "has this been edited" is Qt's own clean state
        (`QUndoStack.isClean`), not a flag this window invents and can forget to
        update.
        """
        if self.undo_stack.isClean():
            return "discard"
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle("Unsaved changes")
        box.setText("The canvas has changes that are not saved.")
        box.setInformativeText(f"{action} will replace everything on the canvas.")
        save = box.addButton("Save", QMessageBox.ButtonRole.AcceptRole)
        discard = box.addButton("Discard", QMessageBox.ButtonRole.DestructiveRole)
        cancel = box.addButton("Cancel", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(cancel)
        box.exec()
        chosen = box.clickedButton()
        if chosen is save:
            return "save" if self.save_project() else "cancel"
        if chosen is cancel:
            return "cancel"
        return "discard"

    # --- Save / Open Project (step 13b) ---------------------------------------
    #
    # There is exactly ONE serializer and ONE loader in this program:
    # `core/designer/project.py`, written in step 3 and Qt-free. `to_circuit()` is
    # the single way a drawing becomes a model and it already carries
    # CARRIED_FIELDS; `scene.load_circuit()` is the single way a model becomes a
    # drawing. Neither is re-implemented here - a second serializer would be a
    # second answer to "what does a project file mean".

    def save_project(self, path: str | None = None) -> bool:
        """Write the drawing to a project file. True once it is on disk.

        Takes a path so a test can call it directly and `File > Save As...` can
        pass one; both go through the same code as `File > Save Project`. The
        drawing goes out as `scene.to_circuit()` and comes back through
        `scene.load_circuit()` unchanged, which is the whole contract.
        """
        from core.designer.project import save_project as write_project

        if path is None:
            suggested = (str(self._project_path) if self._project_path
                        else str(Path.home() / "drawing.circuit.json"))
            path, _ = QFileDialog.getSaveFileName(
                self, "Save Project", suggested, "Projects (*.circuit.json)")
            if not path:
                return False
        try:
            written = write_project(self.scene.to_circuit(), Path(path))
        except OSError as exc:
            self.log(f"Save FAILED: {exc}")
            return False
        self._project_path = written
        # Qt's own clean state, so undoing back to here marks it clean again.
        self.undo_stack.setClean()
        self._update_title()
        self.log(f"Saved {written.name} ({written.stat().st_size} bytes)")
        return True

    def open_project(self, path: str) -> bool:
        """Load a project file onto the canvas. True once it has.

        Goes through `core/designer/project.load_project` (step 3, the one
        loader) and `scene.load_circuit()` (the one "a Circuit becomes a
        drawing"). The file is read and refused BEFORE anything on the canvas is
        touched, so a corrupt or wrong-version project leaves the drawing exactly
        as it was - there is no half-open state to clean up.
        """
        from core.designer.project import ProjectError, load_project

        resolved = self._resolve_path(path)
        try:
            circuit = load_project(resolved)
        except ProjectError as exc:
            # The loader's own words: it names the file and says whether it is a
            # version this build cannot read or a file that is not a project.
            self.log(f"Open Project failed: {exc}")
            return False

        # The same reset as `open_dss`, for the same reason: the undo stack, the
        # badges and the cached voltages all described the OLD drawing.
        self.undo_stack.clear()
        report = self.scene.load_circuit(circuit, **self._layout_arguments(from_project=True))
        self._project_path = Path(resolved)
        self._dss_path = None
        self._data = circuit
        self._arm_tool(None)
        self.clear_overlay()
        self._solved_voltages = {}
        self.refresh_script()
        self._fit()

        self.log(f"Opened project {Path(resolved).name}: {report['symbols']} symbols, "
                 f"{report['wires']} connections")
        self._status_label.setText(f"Layout mode: {report['layout_mode']}")
        self.log(f"Layout mode: {report['layout_mode']}")
        for note in report["problems"]:
            self.log(f"Not drawn: {note}")
        self._status_label.setText(f"Layout mode: {report['layout_mode']}")
        # An Open Project is the canvas's own authority, so step 13's "read-only
        # until you edit" note does not apply: nothing here was imported.
        self._origin_label.setText(f"from project: {Path(resolved).name}")
        # Clean, because what is on the screen is what is in the file.
        self.undo_stack.setClean()
        self._update_title()
        return True

    def _update_title(self) -> None:
        """`<name> [*] - PowerCopilot`, with `[*]` from Qt's own clean state.

        `QMainWindow` draws the `[*]` marker itself and toggles it from
        `setWindowModified`, so there is no second definition of "unsaved"
        anywhere in this file and no flag to forget to update.
        """
        name = (self._project_path.name if self._project_path
                else (Path(self._dss_path).name if self._dss_path else "Untitled"))
        self.setWindowTitle(f"{name} - PowerCopilot")
        self.setWindowModified(not self.undo_stack.isClean())

    def _on_new(self) -> None:
        """Empty the canvas. NO confirmation - see `_on_new_asked`.

        This is the operation; the menu item is `_on_new_asked`, which asks
        first. The split is deliberate: `tools/gui_smoke_loop.py` and four test
        call sites use `_on_new` as "clear the canvas", and a modal box in front
        of them blocks the whole process rather than testing anything. A user
        never reaches this method directly - they reach the menu item.
        """
        # Routed through the undo stack so New is undoable. Clearing the scene
        # directly, as this used to, was the one action that destroyed a drawing
        # irrecoverably.
        self.scene.clear_canvas()
        # The conductor library, unmodelled elements and comments an opened file
        # brought belong to that file, not to a blank drawing.
        self.scene.forget_library()
        self._arm_tool(None)
        self._dss_path = None
        self._project_path = None
        self._data = None
        self._origin_label.setText("")
        # An empty stack IS Qt's clean state, so there is nothing to set: a new
        # drawing has nothing unsaved about it.
        self._update_title()

    def _on_new_asked(self) -> None:
        """File > New: ask about unsaved work, then `_on_new`."""
        if self._confirm_discard("A new drawing") == "cancel":
            self.log("New cancelled - the canvas was not changed")
            return
        self._on_new()

    def _on_open(self) -> None:
        """File > Open: pick a .dss, then draw it.

        The confirmation comes AFTER the file is picked, so cancelling it leaves
        the canvas exactly as it was and nothing has been read yet.
        """
        path, _ = QFileDialog.getOpenFileName(
            self, "Open Circuit", "", "OpenDSS circuits (*.dss *.DSS);;All files (*)")
        if not path:
            return
        if self._confirm_discard("Opening a circuit file") == "cancel":
            self.log("Open cancelled - the canvas was not changed")
            return
        self.open_dss(path)

    def _on_open_project(self) -> None:
        """File > Open Project: pick a `.circuit.json`, then draw it."""
        path, _ = QFileDialog.getOpenFileName(
            self, "Open Project", "", "Projects (*.circuit.json);;All files (*)")
        if not path:
            return
        if self._confirm_discard("Opening a project") == "cancel":
            self.log("Open Project cancelled - the canvas was not changed")
            return
        self.open_project(path)

    def _on_save_project(self) -> None:
        """File > Save Project: to the file this drawing came from, else Save As."""
        self.save_project(str(self._project_path) if self._project_path else None)

    def _on_save_project_as(self) -> None:
        """File > Save Project As...: always asks, even when there is a file."""
        self.save_project(None)

    def _on_import_load_profile(self) -> None:
        """File > Import load profile...: import a 24-hour CSV as a user profile.

        The CSV may have one column (hourly values) or two columns (hour, value).
        The imported profile appears in assign_loadshape / daily_voltage_study enums
        on the next turn. Built-in profiles are never overwritten.
        """
        path, _ = QFileDialog.getOpenFileName(
            self, "Import load profile", "",
            "CSV files (*.csv);;All files (*.*)")
        if not path:
            return
        src = Path(path)
        try:
            spec = import_profile_csv(src)
        except FileExistsError as exc:
            self.log(f"Import FAILED: {exc}")
            self._status_label.setText(f"Import FAILED: {exc}")
            return
        except (OSError, ValueError) as exc:
            self.log(f"Import FAILED: {exc}")
            self._status_label.setText(f"Import FAILED: {exc}")
            return
        self.log(f"Imported profile '{spec.points.__len__()} pts' as '{src.stem}'")
        self._status_label.setText(f"Imported profile '{src.stem}'")

    def _on_export(self) -> None:
        """Write the circuit to a .dss, and say exactly where it went.

        The path goes to the Message Log AND the status bar. A silent export is
        indistinguishable from one that failed, and "where did that file go" is the
        first question anybody asks after an export.

        Written beside the circuit:
          <name>.dss            the OpenDSS script, the same text the panel showed
          <name>.results.json   every solved value - per-bus pu, per-element kW/kvar,
                                and the load and loss totals
          <name>.results.txt    the same results as a readable table

        The results files are written only when the circuit has actually been solved. A
        results file with nothing in it is worse than no results file.
        """
        script = self.script_view.toPlainText()
        if not script.strip():
            self.log("Nothing to export: the canvas is empty")
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "Export OpenDSS circuit", "", "OpenDSS circuits (*.dss)")
        if not path:
            return
        target = Path(path)
        if target.suffix.lower() != ".dss":
            target = target.with_suffix(".dss")
        try:
            target.write_text(script + "\n", encoding="utf-8")
        except OSError as exc:
            self.log(f"Export FAILED: {exc}")
            self._status_label.setText(f"Export FAILED: {exc}")
            return

        self.log(f"Exported: {target}")
        self._status_label.setText(f"Exported: {target}")
        written = [str(target)]
        if self._session is not None and self._session.is_loaded:
            written += self._write_results(target)
        self.log(f"{len(written)} file(s): " + "; ".join(written))

    def _write_results(self, target: Path) -> list:
        """Write the solved results beside the circuit. Best effort by design."""
        import json

        try:
            data = self._session.get_data()
        except Exception as exc:
            self.log(f"Results not written: {exc}")
            return []
        try:
            payload = {
                "circuit": target.stem,
                "solution": dict(data.solution),
                "buses": [{"name": b.name, "kv_base": b.kv_base,
                           "voltage_pu_avg": b.voltage_pu_avg,
                           "voltage_pu_min": b.voltage_pu_min,
                           "voltage_pu_max": b.voltage_pu_max,
                           "is_estimated": b.is_estimated} for b in data.buses],
                "elements": [{"name": name, **values}
                             for name, values in
                             data.solution.get("elements", {}).items()],
            }
            json_path = target.with_suffix(".results.json")
            json_path.write_text(json.dumps(payload, indent=2, default=str),
                                 encoding="utf-8")

            lines = [f"Circuit: {target.stem}", "-" * 68,
                     f"{'BUS':<12}{'kV':>10}{'V pu avg':>12}{'V pu min':>12}{'V pu max':>12}"]
            for bus in data.buses:
                lines.append(f"{bus.name:<12}{bus.kv_base:>10g}"
                             f"{bus.voltage_pu_avg:>12.4f}"
                             f"{bus.voltage_pu_min:>12.4f}{bus.voltage_pu_max:>12.4f}")
            lines += ["-" * 68,
                      f"{'ELEMENT':<28}{'kW':>12}{'kvar':>12}"]
            # From solution["elements"], NOT from the ElementInfo objects: ElementInfo
            # has no kw/kvar attributes, and a getattr with a 0.0 default silently
            # printed a column of zeros that looked like a result.
            element_results = data.solution.get("elements", {})
            for name, values in element_results.items():
                lines.append(f"{name:<28}{values.get('kw', 0.0):>12.1f}"
                             f"{values.get('kvar', 0.0):>12.1f}")
            if not element_results:
                lines.append("(no element results - was the circuit solved?)")
            lines += ["-" * 68,
                      "Per-element losses are not reported: the engine's per-element",
                      "powers do not reconcile with the system loss, and a wrong",
                      "number that looks like data is worse than none."]
            lines += ["-" * 68,
                      f"Total load: {data.solution.get('total_load_kw', 0.0):.1f} kW",
                      f"Losses:     {data.solution.get('losses_kw', 0.0):.1f} kW",
                      f"Converged:  {data.solution.get('converged', False)}"]
            text_path = target.with_suffix(".results.txt")
            text_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
            return [str(json_path), str(text_path)]
        except Exception as exc:
            self.log(f"Results not written: {type(exc).__name__}: {exc}")
            return []

    # --- S22: export what the AI produced (no LLM involved) --------

    def _refresh_ai_export_actions(self) -> None:
        """Enable the File > Export entries exactly when there is something
        to export.

        Called when a skill run finishes (the dock's
        ``skill_report_stored``) - analysis skills leave the engine
        untouched, so this is the only event that fires for them.
        """
        dock = self._docks.get("ai")
        has_report = dock is not None and dock.last_skill_report is not None
        self._export_report_html_action.setEnabled(has_report)
        self._export_report_json_action.setEnabled(has_report)
        store = getattr(self._session, "qsts_store", None)
        self._export_qsts_action.setEnabled(
            store is not None and store.has_result)

    def _on_export_ai_report_html(self) -> None:
        """File > Export > Last AI report (HTML...)."""
        self._write_ai_report_export(
            "Export last AI report (HTML)", "ai_report.html",
            "HTML files (*.html);;All files (*.*)",
            skill_report_to_html, ".html")

    def _on_export_ai_report_json(self) -> None:
        """File > Export > Last AI report (JSON...)."""
        self._write_ai_report_export(
            "Export last AI report (JSON)", "ai_report.json",
            "JSON files (*.json);;All files (*.*)",
            skill_report_to_json, ".json")

    def _write_ai_report_export(self, title: str, default_name: str,
                              dialog_filter: str, render, suffix: str) -> None:
        """Write the dock's last skill report, and say where it went.

        Same conventions as ``_on_export``: the path goes to the Message
        Log AND the status bar, the suffix is forced so the file opens
        with the right program, and a failure is reported, never silent.
        """
        dock = self._docks.get("ai")
        report = dock.last_skill_report if dock is not None else None
        if report is None:
            self.log("Nothing to export: no AI skill report has run yet")
            return
        path, _ = QFileDialog.getSaveFileName(self, title, default_name,
                                            dialog_filter)
        if not path:
            return
        target = Path(path)
        if target.suffix.lower() != suffix:
            target = target.with_suffix(suffix)
        try:
            target.write_text(render(report), encoding="utf-8")
        except OSError as exc:
            self.log(f"Export FAILED: {exc}")
            self._status_label.setText(f"Export FAILED: {exc}")
            return
        self.log(f"Exported: {target}")
        self._status_label.setText(f"Exported: {target}")

    def _on_export_qsts_csv(self) -> None:
        """File > Export > QSTS result (CSV)...: the stored time series."""
        store = getattr(self._session, "qsts_store", None)
        if store is None or not store.has_result:
            self.log("Nothing to export: no QSTS result is stored")
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "Export QSTS result (CSV)", "qsts_result.csv",
            "CSV files (*.csv);;All files (*.*)")
        if not path:
            return
        target = Path(path)
        if target.suffix.lower() != ".csv":
            target = target.with_suffix(".csv")
        try:
            target.write_text(qsts_to_csv(store), encoding="utf-8")
        except (OSError, ValueError) as exc:
            self.log(f"Export FAILED: {exc}")
            self._status_label.setText(f"Export FAILED: {exc}")
            return
        self.log(f"Exported: {target}")
        self._status_label.setText(f"Exported: {target}")

    # --- kept so main.py's screenshot path still works ----------------------

    def _load_circuit(self, path: str) -> None:
        """Open the circuit named on the command line (`main.py some.dss`).

        Kept as the entry point `main.py` and `--screenshot` call. It does not ask
        for confirmation: at startup the canvas is empty, so there is nothing to
        lose. `--screenshot` waits for `_data`, which `open_dss` sets.
        """
        self.open_dss(path)

    def export_screenshot(self, path: str) -> bool:
        """Render the window to a PNG. Used by `main.py --screenshot`.

        `grab()` rather than `render()`: render() wants a paint device, not a
        painter, and grab() also gets the dock widgets and menu bar, which is the
        point of a screenshot of the shell.
        """
        return self.grab().save(path)

    def _show_api_key_dialog(self) -> None:
        """Options > Edit AI API Key... - the one place a key is typed.

        Read and saved through `app/ai_settings.py`, the same helpers the old
        viewer uses, so there is one implementation of "where a key lives" and a
        key saved in either program is found by both. The value is pushed into the
        mounted dock immediately, so the next question uses it without a restart.

        Nothing here logs or prints the key. It is passed by value into the dock's
        in-memory dict and nowhere else.
        """
        gemini_key, groq_key, mistral_key = load_cloud_keys()
        accepted, gemini_key, groq_key, mistral_key = ApiKeyDialog.edit_keys(
            self, gemini_key, groq_key, mistral_key
        )
        if not accepted:
            return
        from app.ai_settings import save_cloud_keys

        save_cloud_keys(gemini_key, groq_key, mistral_key)
        dock = self._docks.get("ai")
        if dock is not None:
            dock.set_cloud_keys(gemini_key, groq_key, mistral_key)
        self.log("AI API key saved.")

    def _allowed_root(self) -> Path:
        """The one directory the AI is allowed to read circuits from.

        Read through the AI tool layer's own helper rather than re-derived, so the
        GUI and the tools can never disagree about where the sandbox is.
        """
        from mcp_server.tools import get_allowed_root

        return get_allowed_root()

    # --- the pre-turn gate (app/ai_sync.py) -------------------------------
    #
    # These two run on the GUI thread inside the dock's _on_send_clicked, before
    # the input is cleared and before anything reaches a provider. They are the
    # ONLY place the readiness decision is made; nothing else calls readiness(),
    # so the five states cannot drift from the one caller.

    def before_turn(self, question: str) -> "TurnBlocked | None":
        """The gate. Return None to let the question go, or TurnBlocked(reason).

        The drawing is checked here and only here. Warnings are shown in the
        Message Log and never block; only ERROR-severity problems stop a question
        (decision D3), and the question stays in the box so it can be sent again
        (decision D8). A blocked turn costs nothing: no compile, no solve, no
        snapshot write, no provider call.

        When the drawing needs measuring the app compiles, writes the snapshot
        and solves BY ITSELF, so the model always answers about the latest drawing
        with no manual step. The compile and the solve run under the engine
        lock, because the AI's tool calls take it too and a question must never
        meet a half-loaded engine.
        """
        errors, warnings = self._validate_drawing()
        self._ai_last_problems = errors
        # The label has to show INVALID too, and only a Send decides that: an
        # edit never validates (design item 1), so this refresh is where the
        # cached problems become visible.
        self._refresh_ai_view_status()
        for warning in warnings:
            self.log(f"Warning: {warning}")
        state = readiness(
            script_text=self.script_view.toPlainText(),
            compiled_text=self._ai_snapshot_text,
            ai_changed_engine=self._ai_changed_engine,
            problems=errors,
        )
        if state == INVALID:
            # The chat carries the validator's OWN sentences (pre-registered A5),
            # so the owner reads which terminal is loose rather than only that
            # something is.
            return TurnBlocked(
                "The drawing has errors that must be fixed before it can be "
                "measured. " + " ".join(errors)
            )
        if state == NEEDS_COMPILE:
            # Read the flag BEFORE the refresh: the solve clears it, and this is
            # the one state where an earlier AI change is about to be thrown
            # away, so the discard has to be logged while it is still true.
            discarded = self._ai_changed_engine
            if not self._refresh_for_question():
                return TurnBlocked(
                    "The drawing could not be compiled. Fix the errors and ask "
                    "again."
                )
            if discarded:
                self.log("The AI's earlier changes were discarded: the drawing "
                         "was compiled again, so the engine now holds the "
                         "drawing, not the AI's fix.")
        return None

    def _refresh_for_question(self) -> bool:
        """Compile, write the snapshot and solve, for one question.

        Returns False when the compile failed - in which case nothing is
        solved, nothing is written and no provider is called, and the failure
        is already logged in red by `_compile_for_question` (decision D10).
        """
        from core.engine_lock import engine_lock

        with engine_lock():
            if not self._compile_for_question():
                return False
            if not self.update_ai_view():
                return False
            self.solve(quiet=True)
        # Decision D2: exactly one line, and only when the app refreshed by
        # itself. The READY path writes none at all.
        self.log("The AI's view of your drawing was refreshed.")
        return True

    def _compile_for_question(self) -> bool:
        """Compile the drawing for one question. Returns False on failure.

        Kept separate from `compile()` because the user's Compile must not solve and
        must not publish anything (decision D7). It is also silent on SUCCESS:
        the automatic refresh writes exactly one Message Log line (decision D2,
        pre-registered A14) and `_refresh_for_question` is the one that writes
        it - the compile warnings and the "Compiled: N buses" line a user sees
        after a manual Compile are deliberately not repeated here. Failures are loud and RED
        (decision D10), because the question is about to be blocked and the
        reason belongs in the Message Log.
        """
        script = self.script_view.toPlainText()
        if not script.strip():
            self.log("Nothing to compile: the canvas is empty", error=True)
            return False
        result = self._ensure_session().compile_script(script)
        if not result.ok:
            for message in result.errors:
                self.log(f"Compile failed: {message}", error=True)
            self.log("Compile FAILED", error=True)
            return False
        # D6-a: the engine was reloaded FROM the drawing, so it now holds the
        # drawing again. Whatever an AI tool did before is gone, and the flag
        # must be cleared here - not in show_results (D6-a), which a solve
        # reaches but a solve does not reload the drawing.
        if self._ai_changed_engine:
            self._ai_changed_engine = False
            self._refresh_ai_view_status()
        return True

    def _validate_drawing(self) -> tuple[list[str], list[str]]:
        """The validator's ERROR and WARNING messages, as plain sentences.

        Called from the Send path only - never from an edit, never from a status
        refresh. It builds the drawing's Circuit once and runs the same
        `core/designer/validate.py::validate()` the rest of the app would call
        (decision D4); there is no second validation path in this window, because
        the editor calls no validator today at all.

        Returns `(errors, warnings)`. Errors block a question; warnings are
        shown in the Message Log and never block it (decision D3).
        """
        try:
            circuit = self.scene.to_circuit()
        except Exception:
            return [], []
        try:
            from core.designer.validate import validate

            issues = validate(circuit)
        except Exception as exc:  # noqa: BLE001 - the gate must never raise
            return [f"Validation failed: {exc}"], []
        errors = [issue.message for issue in issues if issue.severity == "error"]
        warnings = [issue.message for issue in issues if issue.severity == "warning"]
        return errors, warnings

    def _turn_context_sentence(self) -> str:
        state = readiness(
            script_text=self.script_view.toPlainText(),
            compiled_text=self._ai_snapshot_text,
            ai_changed_engine=self._ai_changed_engine,
            problems=self._ai_last_problems,
        )
        if self._session is None or not self._session.is_loaded:
            return turn_context_sentence(
                state=state,
                bus_count=len(self.scene.bus_names()),
                circuit_name=self._circuit_name(),
            )
        digest = build_grid_digest(self._session, readiness_state=state)
        return format_digest(digest)

    def _circuit_name(self) -> str:
        """The drawing's own name, or empty. A path's basename, never the path."""
        if self._dss_path:
            return Path(self._dss_path).stem
        return self.scene.to_circuit().name or ""

    def update_ai_view(self) -> bool:
        """Write the script panel's text to the AI's snapshot file.

        Returns True when the snapshot was written. Called ONLY by the pre-turn
        gate, when the drawing has actually changed and needs measuring - never
        by Compile, never by a menu action (both were deleted: decision D7 and
        D9). The gate logs the D2 line itself, so this function writes the file
        and nothing else.

        The text is `script_view.toPlainText()` verbatim, which is already exactly
        what `compile_circuit` produced and exactly what Compile sends to the
        engine - so the AI cannot read a circuit the user did not compile.

        A folder that is missing or not writable is reported in plain words and
        returns False. It is never skipped silently: an AI that quietly kept
        reading yesterday's circuit would be worse than one that says it can see
        nothing.
        """
        try:
            root = self._allowed_root()
            text = self.script_view.toPlainText()
            write_snapshot(root, text)
        except SnapshotError as exc:
            # The message is written for someone who is not a programmer.
            self.log(f"The AI cannot see your drawing: {exc}")
            self._ai_snapshot_at = None
            self._ai_snapshot_text = None
            self._refresh_ai_view_status()
            return False
        self._ai_snapshot_at = time.strftime("%H:%M:%S")
        # The text itself, not a counter: see _ai_snapshot_text above.
        self._ai_snapshot_text = text
        self._refresh_ai_view_status()
        return True

    def _mark_ai_view_out_of_date(self) -> None:
        """The drawing changed, so the AI's snapshot no longer matches it.

        An edit also invalidates the cached validation: the validator never runs
        on an edit (design item 1), so the last Send's problems are stale the
        moment the drawing moves. Dropping them here keeps the status label
        honest - it says "will refresh when you ask" until the next Send
        re-validates, rather than repeating problems the user has since fixed.
        """
        self._ai_last_problems = []
        self._refresh_ai_view_status()

    def _refresh_ai_view_status(self) -> None:
        """Show what the AI can currently see, in one short sentence.

        Five states (decision D1), in plain words. The red engine-mismatch
        branch and the stale voltage badges are KEPT: an AI tool that changed
        the engine still has to be shown, and the badges still have to go grey
        while it stands. Only the three ordinary snapshot states are reworded -
        the old wording named a menu action and keyboard steps that no longer
        exist.

        The state is worked out with the SAME `readiness()` the gate uses, so
        the status bar and the gate can never disagree about what the AI can
        see. It is cheap: no validator, no engine call, just two string
        comparisons and one flag.
        """
        label = self._docks.get("ai")
        if label is None:
            return
        # The badges and the status line are two faces of ONE fact, so they are
        # synced here rather than at each call site. Before this, Compile
        # cleared the red sentence but left every badge grey, which is the
        # review's "sticky warning" in a different costume.
        self._overlay.set_stale(self._ai_changed_engine)
        state = readiness(
            script_text=self.script_view.toPlainText(),
            compiled_text=self._ai_snapshot_text,
            ai_changed_engine=self._ai_changed_engine,
            problems=self._ai_last_problems,
        )
        text, colour = _STATUS_LINES[state]
        self._ai_status_label.setText(text)
        self._ai_status_label.setToolTip(STATE_EXPLANATION[state])
        self._ai_status_label.setStyleSheet(f"color: {colour}; font-size: 11px;")

    def _on_ai_circuit_state_changed(self, tool_name: str) -> None:
        """An AI tool touched the engine. Say whether that MATTERS. Do NOT redraw.

        Two very different things arrive on this signal, and after the review
        they must not be reported the same way:

        * The AI LOADED and SOLVED - the normal case. If what it loaded is the
          snapshot of the drawing on screen, the engine now agrees with the
          drawing MORE than it did before. There is nothing to warn about. The
          old behaviour put a red "the engine no longer matches the drawing" on
          the user's very first question and greyed out every voltage badge,
          which was simply wrong.
        * The AI actually left the engine holding something the drawing does
          not describe - it moved regulator taps and switched a shunt in, or it
          loaded a different circuit. Then the message, the grey badges and the
          log line all apply.

        Applied mutating skills and tools (regulator taps, shunts, and DERs)
        really do change the circuit. The old viewer rebuilt its diagram from
        the engine, which in the new editor would silently overwrite the user's
        drawing with the AI's fix. Instead the fix is written INTO the drawing
        as ordinary drawing data (`_adopt_ai_change`): the user can see it,
        undo it, edit it, and Compile/Solve keep it, because from then on it IS
        part of the drawing. A change that cannot be described in the drawing
        keeps the old honest warning and the grey badges.
        """
        if tool_name in _LOADING_TOOLS and self._engine_holds_the_snapshot():
            # Normal: the AI measured the drawing the user is looking at.
            self._ai_changed_engine = False
            self._overlay.set_stale(False)
            self.log(
                f"The AI used '{tool_name}' and measured your drawing. "
                f"Nothing was changed."
            )
        else:
            written = self._adopt_ai_change(tool_name)
            if written:
                # The change is IN the drawing now, so engine and drawing
                # agree again: no warning, no grey badges, and the next
                # Compile or Solve works on the fixed circuit.
                self._ai_changed_engine = False
                self.refresh_script()
                self.log(
                    "The AI's fix is now part of your drawing: "
                    + "; ".join(written) + "."
                )
            else:
                self._ai_changed_engine = True
                self.log(
                    f"The AI used '{tool_name}', which changed the engine. "
                    "AI changes are not saved to the drawing."
                )
            # Repaint the voltage badges from the LIVE engine either way, so
            # the new numbers are on screen the moment the AI finishes instead
            # of staying at the pre-fix values until the next Solve.
            if self._session is not None and self._session.is_loaded:
                self.show_results(quiet=True)
        self._refresh_ai_view_status()

    def _adopt_ai_change(self, tool_name: str) -> list[str]:
        """Write the AI's kept change into the drawing itself. One undo step.

        The drawing is the single source of truth: Compile sends the drawing to
        the engine, so a fix that lives only in engine memory is gone the
        moment the user compiles. Rather than special-casing Compile, the fix
        is written INTO the drawing here - as parameters the compiler emits
        (`tapnum`, `enabled`, `kvar`) or as a new wired symbol - and from then
        on it survives Compile, Solve, Save Project and Export like any hand
        edit. The engine already holds the same change (the skill applied it
        and solved), so after this the two agree.

        Only structured changes returned by the current mutating tools and
        skills are adopted. Anything else returns [] and the caller keeps the
        honest "the engine changed but the drawing did not" warning. The
        change record comes from `AIDock.last_ai_change` - the app's own
        report, never the LLM's narration.

        Returns one short phrase per written change, for the Message Log.
        """
        mutating_tools = {
            "run_skill", "mitigate_overvoltage",
            "add_capacitor", "add_reactor", "add_der",
            "set_regulator_tap", "remove_shunt",
        }
        if tool_name not in mutating_tools:
            # Another tool type may have changed the engine; the kept record
            # is only maintained for mutating paths, so never guess from a
            # stale one.
            return []
        dock = self._docks.get("ai")
        change = dock.last_ai_change if dock is not None else None
        if not isinstance(change, dict) or not change:
            return []
        kind = str(change.get("type") or "")
        # Accept both the normalised names (from extract_modification) and the
        # raw skill constants (tap_adjustment / shunt_reactor / capacitor_reduction)
        # so a new code-path that skips normalisation still routes correctly.
        if kind in ("tap", "tap_adjustment"):
            return self._adopt_tap_change(change)
        if kind in ("reactor", "shunt_reactor"):
            return self._adopt_reactor_change(change)
        if kind in ("capacitor", "capacitor_reduction"):
            return self._adopt_capacitor_change(change)
        if kind in ("generator", "der", "pvsystem"):
            return self._adopt_generator_change(change)
        if kind == "multi_placement":
            return self._adopt_multi_placement(change)
        if kind == "remove_shunt":
            return self._adopt_remove_shunt(change)
        return []

    def _set_param_if_changed(self, symbol, key: str, value) -> bool:
        """One undoable parameter write, skipped when already equal."""
        before = symbol.params.get(key)
        if before == value:
            return False
        self.undo_stack.push(SetParam(self.scene, symbol, key, before, value))
        return True

    def _adopt_tap_change(self, change: dict) -> list[str]:
        """Tap fix: `tapnum` on each named regulator, regulation stood down.

        The skill locks the taps by disabling the RegControls so a later solve
        cannot re-regulate them away; the drawing carries the same two facts
        (`tapnum` + `enabled=no`), which the compiler emits on the
        `new regcontrol.` line. Any named regulator missing from the drawing
        => [] rather than a half-applied fix.
        """
        taps = change.get("taps") or {}
        locked = set(change.get("regulators_locked") or taps)
        # Case-insensitive lookup: OpenDSS element names from the engine are
        # usually lowercase (e.g. "reg1") while the drawing may store them in
        # any case ("Reg1", "REG1").  Build a lower-keyed alias map so a name
        # from the skill always resolves to the right canvas symbol.
        regulators_by_lower = {
            str(s.params.get("name") or "").lower(): s
            for s in self.scene.symbols() if s.kind == "regulator"
        }
        taps_lower = {k.lower(): v for k, v in taps.items()}
        locked_lower = {n.lower() for n in locked}
        if not taps_lower or any(name not in regulators_by_lower for name in taps_lower):
            return []
        written: list[str] = []
        self.undo_stack.beginMacro("Apply AI regulator fix")
        try:
            for name_lc, tap in sorted(taps_lower.items()):
                symbol = regulators_by_lower[name_lc]
                self._set_param_if_changed(symbol, "tapnum", int(tap))
                if name_lc in locked_lower:
                    self._set_param_if_changed(symbol, "enabled", False)
                written.append(f"{name_lc} tap {int(tap)}")
        finally:
            self.undo_stack.endMacro()
        return written

    def _ai_shunt_kv(self, kind: str, element: str, bus: str, change: dict) -> float:
        """The real kV for an AI-placed device, so place-fill cannot win.

        `create_capacitor` / `ensure_reactor` derive kV from the bus base voltage
        and the engine now holds that element, so the drawing must copy the SAME
        number - not the 12.47 place default. Generators use the same bus-derived
        line-to-line kV. For shunts, the live engine element is the authority;
        the change record's `kv` (a skill's reactor fix carries it) and, failing
        both, the bus base voltage, are the fallbacks.
        """
        session = self._session
        if session is not None and getattr(session, "is_loaded", False) and element:
            if kind in ("capacitor", "reactor"):
                lister = (session.list_capacitors if kind == "capacitor"
                          else session.list_reactors)
                match = next((e for e in lister()
                              if str(e.get("name") or "") == element), None)
                if match is not None and match.get("kv"):
                    return float(match["kv"])
        recorded = change.get("kv")
        if recorded:
            return float(recorded)
        if session is not None and getattr(session, "is_loaded", False) and bus:
            bus_info = next((b for b in session.get_data().buses
                             if b.name == bus), None)
            if bus_info is not None and bus_info.kv_base:
                return round(bus_info.kv_base * math.sqrt(3.0), 4)
        return 12.47

    def _adopt_reactor_change(self, change: dict) -> list[str]:
        """Reactor fix: place the shunt reactor on its bus and wire it in.

        phases=3 and wye mirror exactly what the skill created in the engine
        (`CircuitSession.ensure_reactor`), so the drawn element compiles back
        to the same circuit the engine already holds. The bus must be drawn
        and have a free terminal, else [].
        """
        element = str(change.get("element") or "")
        bus = str(change.get("bus") or "")
        # Case-insensitive bus and element name lookup.
        bus_positions = self._bus_positions()
        anchor = bus_positions.get(bus) or bus_positions.get(bus.lower())
        if anchor is None or not element:
            return []
        elem_lc = element.lower()
        if any(s.kind == "reactor"
               and str(s.params.get("name") or "").lower() == elem_lc
               for s in self.scene.symbols()):
            return []
        free = sorted(anchor.free_terminals())
        if not free:
            return []
        kvar = float(change.get("kvar") or 0.0)
        item = self.scene.create_symbol(
            "reactor", anchor.scenePos() + QPointF(60.0, 60.0),
            params={
                "name": element,
                "kv": self._ai_shunt_kv("reactor", element, bus, change),
                "kvar": kvar,
                "phases": 3,
                "conn": "wye",
            },
            origin="place")
        self.undo_stack.beginMacro("Apply AI reactor fix")
        try:
            self.undo_stack.push(AddSymbol(self.scene, item))
            self.undo_stack.push(ConnectEdge(self.scene, anchor, free[0],
                                             item, "top", "wire"))
        finally:
            self.undo_stack.endMacro()
        return [f"{element} = {kvar:g} kvar at bus {bus}"]

    def _adopt_capacitor_change(self, change: dict) -> list[str]:
        """Capacitor fix: new placement OR existing bank resize / switch-off.

        When `action` is 'add' the bank is brand-new: place a capacitor symbol
        beside its bus and wire it in (mirrors `_adopt_reactor_change`).  When
        there is no `action` key the bank already exists: only the parameters
        change (kvar or enabled), which is the old behaviour.
        """
        element = str(change.get("element") or "")
        if change.get("action") == "add":
            return self._place_new_shunt_symbol(
                kind="capacitor",
                element=element,
                bus=str(change.get("bus") or ""),
                params={
                    "name": element,
                    "kv": self._ai_shunt_kv(
                        "capacitor", element, str(change.get("bus") or ""), change),
                    "kvar": float(change.get("kvar") or 0.0),
                    "phases": 3,
                    "conn": "wye",
                },
                label=f"{element} = {float(change.get('kvar') or 0.0):g} kvar at bus {change.get('bus')}",
                macro_name="Apply AI capacitor placement",
            )
        # Existing capacitor: update parameters in place (case-insensitive match).
        elem_lc = element.lower()
        capacitor = next(
            (s for s in self.scene.symbols()
             if s.kind == "capacitor"
             and str(s.params.get("name") or "").lower() == elem_lc), None)
        if capacitor is None:
            return []
        self.undo_stack.beginMacro("Apply AI capacitor fix")
        try:
            if change.get("enabled_after") is False:
                self._set_param_if_changed(capacitor, "enabled", False)
                written = f"{element} switched off"
            else:
                kvar_after = float(change.get("kvar_after") or 0.0)
                self._set_param_if_changed(capacitor, "kvar", kvar_after)
                written = f"{element} = {kvar_after:g} kvar"
        finally:
            self.undo_stack.endMacro()
        return [written]

    def _adopt_generator_change(self, change: dict) -> list[str]:
        """Generator / DER fix: place a new generator symbol and wire it in.

        `add_der` always creates a brand-new element, so there is no 'update
        existing' branch here.  The symbol kind is 'generator' regardless of
        the DSS element type, matching how File > Open imports generators.
        """
        element = str(change.get("element") or "")
        kw = float(change.get("kw") or 0.0)
        pf = float(change.get("pf") or 1.0)
        bus = str(change.get("bus") or "")
        return self._place_new_shunt_symbol(
            kind="generator",
            element=element,
            bus=bus,
            params={
                "name": element,
                "kv": self._ai_shunt_kv("generator", element, bus, {}),
                "kw": kw,
                "pf": pf,
                "phases": 3,
                "conn": "wye",
            },
            label=f"{element} = {kw:g} kW pf={pf:g} at bus {bus}",
            macro_name="Apply AI generator placement",
        )

    def _adopt_multi_placement(self, change: dict) -> list[str]:
        """Multi-placement: every new shunt a `run_skill` left applied.

        Each placement carries the element's OpenDSS name when the skill
        knows it (der_hosting_capacity does — it reports the generator it
        created), so the drawing mirrors the engine name-for-name and the
        next Compile emits the same element.  Legacy placements from
        `capacitor_placement_optimization` carry only bus + kvar and are
        auto-named here, exactly as before.

        All placements are wrapped in one undo macro so the user can undo
        the whole AI fix in one step.
        """
        placements = change.get("placements") or []
        if not placements:
            return []
        written: list[str] = []
        self.undo_stack.beginMacro("Apply AI multi-placement")
        try:
            for p in placements:
                kind = str(p.get("kind") or "capacitor")
                bus = str(p.get("bus") or "")
                element = str(p.get("element") or "")
                if not element:
                    # Auto-name: find a slot that is not already on the drawing.
                    existing_names = {
                        str(s.params.get("name") or "")
                        for s in self.scene.symbols() if s.kind == kind
                    }
                    idx = 1
                    while f"ai_{kind[:3]}_{idx}" in existing_names:
                        idx += 1
                    element = f"ai_{kind[:3]}_{idx}"
                # A generator/PV placement carries kW + pf + model; a shunt
                # placement carries kvar.  Build the params the compiler
                # emits from, so Compile reproduces the engine element.
                if kind in ("generator", "pvsystem"):
                    kw = float(p.get("kw") or 0.0)
                    pf = float(p.get("pf") or 1.0)
                    model = int(p.get("model") or 1)
                    params = {
                        "name": element,
                        "kv": self._ai_shunt_kv(kind, element, bus, {}),
                        "kw": kw,
                        "pf": pf,
                        "phases": 3,
                        "conn": "wye",
                        "model": model,
                    }
                    label = f"{element} = {kw:g} kW pf={pf:g} at bus {bus}"
                else:
                    kvar = float(p.get("kvar") or 0.0)
                    params = {
                        "name": element,
                        "kv": self._ai_shunt_kv(kind, element, bus, {}),
                        "kvar": kvar,
                        "phases": 3,
                        "conn": "wye",
                    }
                    label = f"{element} = {kvar:g} kvar at bus {bus}"
                result = self._place_new_shunt_symbol(
                    kind=kind,
                    element=element,
                    bus=bus,
                    params=params,
                    label=label,
                    macro_name="",   # outer macro wraps all
                    _inside_macro=True,
                )
                written.extend(result)
        finally:
            self.undo_stack.endMacro()
        return written

    def _adopt_remove_shunt(self, change: dict) -> list[str]:
        """Remove-shunt fix: disable the named capacitor/reactor on the drawing.

        OpenDSS cannot delete elements, so the engine disables them; the drawing
        mirrors that by setting `enabled=False` on the symbol.  If the element
        is not on the drawing, return [] (the engine already holds the change).
        """
        element = str(change.get("element") or "")
        if not element:
            return []
        # Strip the leading "Capacitor." / "Reactor." prefix that remove_shunt
        # stores in the full element name (format: "Class.name").
        short = element.split(".", 1)[-1] if "." in element else element
        target = next(
            (s for s in self.scene.symbols()
             if s.kind in ("capacitor", "reactor")
             and str(s.params.get("name") or "") == short), None)
        if target is None:
            return []
        self.undo_stack.beginMacro("Apply AI remove-shunt fix")
        try:
            self._set_param_if_changed(target, "enabled", False)
        finally:
            self.undo_stack.endMacro()
        return [f"{short} disabled"]

    def _place_new_shunt_symbol(
        self,
        *,
        kind: str,
        element: str,
        bus: str,
        params: dict,
        label: str,
        macro_name: str,
        _inside_macro: bool = False,
    ) -> list[str]:
        """Place a new shunt symbol beside `bus`, wire it, and mark it red.

        Shared by `_adopt_capacitor_change` (action='add'),
        `_adopt_generator_change`, and `_adopt_multi_placement`.  The ring is
        added AFTER the undo macro so it is not itself undoable — it is purely
        cosmetic and lives only until the next `clear_overlay` / Compile.

        Returns one-element list with `label`, or [] when the bus is missing or
        already has no free terminals.
        """
        anchor = self._bus_positions().get(bus)
        if anchor is None or not element:
            return []
        # Don't place a duplicate if the symbol is already on the canvas.
        if any(s.kind == kind and str(s.params.get("name") or "") == element
               for s in self.scene.symbols()):
            return []
        free = sorted(anchor.free_terminals())
        if not free:
            return []

        # Position the new symbol offset from the busbar so it is immediately
        # visible without overlapping the bus label or existing devices.
        offset = QPointF(60.0, 60.0)
        # For generator/PV the terminal is at the top; shift down so the wire
        # goes UP to the bus.
        if kind in ("generator", "pvsystem"):
            offset = QPointF(60.0, 80.0)

        item = self.scene.create_symbol(
            kind, anchor.scenePos() + offset, params=params, origin="place"
        )

        if not _inside_macro and macro_name:
            self.undo_stack.beginMacro(macro_name)
        try:
            self.undo_stack.push(AddSymbol(self.scene, item))
            # Wire the element's primary terminal to the bus's first free port.
            # Capacitor/reactor: "top" terminal; generator: "out" terminal.
            elem_terminal = "out" if kind in ("generator", "pvsystem") else "top"
            if elem_terminal in item.terminals():
                self.undo_stack.push(
                    ConnectEdge(self.scene, anchor, free[0], item, elem_terminal, "wire")
                )
        finally:
            if not _inside_macro and macro_name:
                self.undo_stack.endMacro()

        # Red ring: purely cosmetic, cleared with the overlay (not undoable).
        self._ai_rings.mark(item)
        return [label]

    def _engine_holds_the_snapshot(self) -> bool:
        """True when the loaded engine IS the drawing on screen.

        One comparison of two paths: what the session loaded, and the snapshot
        file this window writes for the AI. `session.dss_path` is already the
        one record of "what is loaded" (READ core/session.py:181), so nothing
        new is invented here to keep in step with it.
        """
        path = getattr(self._session, "dss_path", None) if self._session else None
        if not path:
            return False
        try:
            return (Path(path).resolve()
                    == snapshot_path(self._allowed_root()).resolve())
        except OSError:
            return False

    def _init_status_bar(self) -> None:
        status = self.statusBar()
        self._status_label = QLabel("Ready")
        status.addWidget(self._status_label, 1)
        #: Where the drawing came from, when it came from a file - empty on a
        #: hand-drawn canvas. Step 13: an opened circuit is read-only until you edit
        #: it, and this label is the window saying so (cleared by the first edit).
        self._origin_label = QLabel("")
        self._origin_label.setStyleSheet("color: #5A6672;")
        status.addWidget(self._origin_label)
        # The AI's standing state. Added last so it sits after the running message
        # and before the permanent Zoom group.
        status.addWidget(self._ai_status_label)

        status.addPermanentWidget(QLabel("Zoom"))
        self._zoom_slider = QSlider(Qt.Horizontal)
        self._zoom_slider.setRange(SLIDER_MIN, SLIDER_MAX)
        self._zoom_slider.setFixedWidth(160)
        self._zoom_slider.setToolTip("Drag to zoom, or hold Ctrl and use the mouse wheel")
        self._zoom_slider.valueChanged.connect(self._on_slider_zoom)
        status.addPermanentWidget(self._zoom_slider)

        self._zoom_label = QLabel("100%")
        self._zoom_label.setMinimumWidth(48)
        status.addPermanentWidget(self._zoom_label)
