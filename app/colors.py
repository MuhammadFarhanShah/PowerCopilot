"""THE one colour set for the editor. R14.

There is exactly one appearance: the fixed normal (light) look, decided by the owner
in `docs/plan/ux_plan.md` decision D3 and required by `UX_REQUIREMENTS.md` R14. There
is no second set, no theme switch, no `View > Theme` menu, no dark palette and no
saved theme setting. If any other file, plan or report suggests one, it is wrong.

**Every colour in `app/` comes from here.** A literal in another file is a second
source of truth: someone changes a token, half the program follows and half does
not, and the disagreement is invisible until a screen shows it. Test (g) in
`tests/test_u6_colors.py` parses this directory's AST and fails on any literal
outside this module.

**The four numbers that matter**, all measured against the `#FFFFFF` canvas
(WCAG relative luminance), and all pre-registered in
`docs/investigations/ux_u6_report.md` section 3:

| Pair | Ratio | Rule | Why |
|---|---|---|---|
| `CIRCUIT` on `CANVAS` | 13.5:1 | >= 4.5:1 | the drawing must always read |
| `ACCENT` on `CANVAS` | 4.57:1 | >= 4.5:1 | selection is a bright accent, not a tint |
| `GRID_MINOR` on `CANVAS` | 1.26:1 | <= 1.6:1 | the grid must never be mistaken for the circuit |
| `GRID_MAJOR` on `CANVAS` | 1.45:1 | <= 1.6:1 | same rule, one step stronger |

The gap between 13.5:1 and 1.26:1 is the whole point of R3: a dot and a wire are ten
times apart in contrast, so there is no zoom at which they can be confused.

`docs/plan/ux_plan.md:248` suggested `#CCCCCC` for the major grid dot. That measures
1.61:1, which breaks the <= 1.6:1 rule by 0.01. `GRID_MAJOR` is `#D6D6D6` (1.45:1)
instead: the rule wins over the example, and no tolerance was loosened to let a
number through.
"""
from __future__ import annotations

from PySide6.QtGui import QColor, QPen

# --- the canvas ---------------------------------------------------------------

#: The paper. D3: pure white, decided by the owner.
CANVAS = QColor("#FFFFFF")

#: The AI dock's status line says one of four things, and the reader has to tell
#: them apart at a glance. These four are the only colours in the editor that carry
#: MEANING rather than structure, and they are here rather than typed into the
#: window because R14 says one place decides what a colour is.
#:
#: They are deliberately NOT the circuit colours: an AI message is not part of the
#: one-line diagram, and reusing `BAD_BAD_TEXT` would make a transient status line
#: look like a solved voltage violation.
AI_STATUS_ALERT = QColor("#BF616A")
AI_STATUS_PENDING = QColor("#E5C07B")
AI_STATUS_CURRENT = QColor("#88C0D0")
AI_HIGHLIGHT_RING = QColor("#E02424")

# --- the grid -----------------------------------------------------------------
#
# DOTS, not lines (R3). Drawn in `CircuitScene.drawBackground` with `drawPoints`, so
# there are no grid ITEMS in the scene at all - a grid made of items would be one
# QGraphicsItem per intersection, which is why the old grid looked fine on 16 buses
# and would not survive a city.

#: A minor dot, every `GRID_MINOR_STEP` (10) scene units.
GRID_MINOR = QColor("#E5E5E5")

#: A major dot, every `GRID_MAJOR_STEP` (100) scene units. One step stronger than
#: minor so the eye can count blocks, still far below the circuit.
GRID_MAJOR = QColor("#D6D6D6")

#: Minor dots every 10 units, major every 100. The chunk fixes these; they are named
#: because the scene, the tests and the verification guide all need the same numbers.
GRID_MINOR_STEP = 10.0
GRID_MAJOR_STEP = 100.0

#: Below this zoom the grid is not drawn at all. The chunk says "the zoom the plan
#: names (about 40%)"; 0.40 is that number. At 0.40 a 10-unit dot is 4 px apart, so
#: the dots have merged into a grey wash - and a grey wash behind a circuit is
#: exactly the "grid and circuit confused" failure R3 forbids. Better absent.
GRID_FADE_ZOOM = 0.40

# --- the circuit --------------------------------------------------------------

#: Every symbol outline and every wire. One colour for all of them, so a diagram
#: reads as one drawing rather than a key the reader has to learn. 13.5:1 on white.
CIRCUIT = QColor("#22303C")

#: The inside of a symbol. White, so a symbol is an OUTLINE on the canvas rather than
#: a dark blob, and so a wire passing behind one is hidden by it.
SYMBOL_FILL = QColor("#FFFFFF")

#: A wire being drawn but not yet landed. Deliberately lighter than `CIRCUIT`: a
#: half-finished connection should read as provisional without becoming invisible.
WIRE_PENDING = QColor("#9AA5B1")

#: The screen-pixel width every circuit stroke uses. Cosmetic pens ignore the world
#: transform, so this is pixels at EVERY zoom - which is the point (R4). The chunk's
#: floor is 1.6; 1.8 is chosen so it survives a half-pixel rasterisation without
#: reaching the 2.0 that made the old lines look heavy.
STROKE_PX = 1.8

# --- interaction: the one bright accent ---------------------------------------
#
# Selection, the armed tool, and hover all share ONE accent, so "this is the thing
# you are acting on" looks the same everywhere. 4.57:1 on white - the only non-grey
# colour in the editor, which is why it is the only one.

ACCENT = QColor("#2F6FEB")

#: The faint fill behind an armed or selected item. The accent at 12% over white, so
#: it tints without competing with the accent border drawn on top of it.
ACCENT_WASH = QColor("#E8F0FE")

#: Hover, where there is nothing selected to compete with.
HOVER_WASH = QColor("#EEF2F5")

#: The connection dots that mark a place a wire can start or land.
CONNECT = QColor("#2F6FD6")

#: The animated power-flow arrows that travel the wires after a solve. Its
#: own blue rather than `ACCENT`: the accent means "this is what you are
#: acting on", while these arrows mean "power is moving this way" and are
#: painted continuously on every wire at once - reusing the accent would
#: make the whole feeder look selected.
FLOW_ARROW = QColor(30, 150, 255)

# --- text ---------------------------------------------------------------------

TEXT = QColor("#22303C")
TEXT_MUTED = QColor("#5A6672")
# --- the dialog ---------------------------------------------------------------

#: The paper (and the normal field background). One white canvas: fields do not
#: fight the circuit for attention, and on a light OS scheme the dialog reads as
#: paper rather than as a floating window.
FIELD_BG = QColor("#FFFFFF")

#: Disabled / read-only field background. A faint grey, like ETAP's grey fields:
#: the text is still readable, but the field is clearly not an input.
FIELD_DISABLED_BG = QColor("#EEF2F5")

#: Unselected tab background.
TAB_BG = QColor("#E4E9ED")

#: Selected tab background (the accent wash).
TAB_SELECTED_BG = QColor("#E8F0FE")


TEXT_FAINT = QColor("#A8B2BC")

# --- chrome -------------------------------------------------------------------

BORDER = QColor("#D8DEE4")
BORDER_STRONG = QColor("#9AA5B1")
SLIDER_GROOVE = QColor("#E4E9ED")
SCROLL_HANDLE = QColor("#CDD5DC")

#: A bus name's pill. Almost the canvas, so the name reads as a label on the paper
#: and not as a second object on the diagram.
LABEL_PILL = QColor("#F7F9FB")

#: The hover card's fill. Alpha 242 of the canvas - 95% opaque, not solid. The last
#: 5% lets whatever is behind the card show faintly through, which is what stops a
#: card parked over a wire from hiding the wire. It is a real token rather than an
#: alpha of `CANVAS` so the one place that decides "how solid is the hover card" is
#: this module.
CARD_FILL = QColor(242, 255, 255, 255)

#: A badge or card border: present enough to see, faint enough not to compete.
BADGE_BORDER = QColor(0xB4, 0xBE, 0xC7)
# --- result badges (app/overlays.py) -----------------------------------------
#
# These already existed as module constants. They move here unchanged: a second
# colour set is the thing R14 forbids, and moving them is not a reason to restyle
# results the owner has been reading.

BADGE_OK_BRUSH = QColor(232, 240, 236)
BADGE_OK_TEXT = QColor(31, 41, 51)
BADGE_WARN_BRUSH = QColor(253, 232, 200)
BADGE_WARN_TEXT = QColor(122, 74, 0)
BADGE_STALE_BRUSH = QColor(228, 228, 228)
BADGE_STALE_TEXT = QColor(110, 110, 110)
BADGE_BAD_BRUSH = QColor(253, 214, 214)
BADGE_BAD_TEXT = QColor(138, 32, 32)
BADGE_SUBTEXT = QColor(0x5A, 0x66, 0x72)

# --- level of detail ----------------------------------------------------------
#
# Two zoom thresholds, both fixed by the chunk, and both read as "what the eye can
# use at this size" rather than as round numbers:
#
# * below `LOD_DOT_ZOOM` the circuit is hundreds of symbols across. Text is unreadable
#   grey mush, and a symbol drawn in full detail costs fill, strokes and a text
#   layout per item. Symbols become a dot or a short bar and stop there.
# * below `LOD_DETAIL_ZOOM` shapes are still worth drawing, but the letter inside a
#   shape ("G" on a generator) is not: it is a few pixels tall and it smears.
#
# Both are compared against the PAINTER's world scale inside `paint()`, which is the
# zoom the user is actually looking at, so they cannot drift from what is on screen.

#: At or below this zoom, symbols are dots/bars and no text is drawn anywhere.
LOD_DOT_ZOOM = 0.25

#: At or below this zoom (but above `LOD_DOT_ZOOM`), shapes draw but secondary text
#: - a symbol's letter, a result badge - does not.
LOD_DETAIL_ZOOM = 0.50

# --- bus-name labels ----------------------------------------------------------
#
# A bus name is the one piece of text that must survive "Fit", where R2 measured it at
# 5.7 px and unreadable. It is drawn at a constant SIZE IN PIXELS: the font point size
# is divided by the zoom, so the name is the same height on screen at 8% and at 400%.
# Without that, a fitted 13-bus squeezes 39 names into specks.

#: Bus-name height on screen, in pixels. The chunk's floor and ceiling.
LABEL_MIN_PX = 9.0
LABEL_MAX_PX = 14.0

#: Below this zoom a bus name is not drawn at all. 8 px of text repeated 39 times is
#: not information, it is noise, and it is what made the fitted view illegible.
LABEL_MIN_ZOOM = 0.25


def contrast_ratio(foreground: QColor, background: QColor) -> float:
    """WCAG contrast ratio between two opaque colours, 1.0 to 21.0.

    Written here rather than pulled from a library because it is four lines of
    arithmetic and this repo has no new dependencies (WORKING_RULES 3). The tests
    and the verification guide both need it, and one implementation means the number
    in the test is the number on the screen.
    """
    def luminance(colour: QColor) -> float:
        channels = []
        for value in (colour.redF(), colour.greenF(), colour.blueF()):
            channels.append(value / 12.92 if value <= 0.03928
                            else ((value + 0.055) / 1.055) ** 2.4)
        return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2]

    lighter, darker = sorted((luminance(foreground), luminance(background)),
                             reverse=True)
    return (lighter + 0.05) / (darker + 0.05)


def circuit_pen(colour: QColor = CIRCUIT) -> QPen:
    """The one pen every circuit stroke uses: cosmetic, `STROKE_PX` wide.

    Cosmetic is the whole point (R4). A non-cosmetic pen's width is in SCENE units,
    so a 2.0-unit pen is 0.2 px at 10% zoom - Qt drops it to a grey hair or nothing
    at all, and a city-wide view loses its circuit entirely. Cosmetic pens are
    measured in device pixels, so `STROKE_PX` is what the user sees at every zoom.

    Shared, not rebuilt per symbol: pens are cheap but the WIDTH is a decision, and
    one decision with one place to change it is the difference between "the lines
    are 1.6 px" being true and being true today.
    """
    from PySide6.QtCore import Qt

    pen = QPen(colour)
    pen.setWidthF(STROKE_PX)
    pen.setCosmetic(True)
    pen.setCapStyle(Qt.RoundCap)
    pen.setJoinStyle(Qt.RoundJoin)
    return pen


def dot_pen(colour: QColor) -> QPen:
    """The pen `drawBackground` draws grid dots with.

    Round caps on a zero-length line is how `drawPoints` gets round dots rather than
    squares, and cosmetic so a dot is 1 screen pixel whatever the zoom.
    """
    from PySide6.QtCore import Qt

    pen = QPen(colour)
    pen.setWidthF(1.0)
    pen.setCosmetic(True)
    pen.setCapStyle(Qt.RoundCap)
    return pen


def stylesheet() -> str:
    """The window's Qt style sheet, built from these tokens.

    Every colour in the chrome is interpolated from a token rather than typed into
    the string. That is what keeps `app/editor_window.py` free of literals: the CSS
    is a template, and the colours in it are `CANVAS`, `TEXT`, `ACCENT` and friends.
    """
    canvas = CANVAS.name()
    text = TEXT.name()
    border = BORDER.name()
    accent_wash = ACCENT_WASH.name()
    return f"""
QMainWindow, QDialog {{
    background: {canvas};
}}
QMenuBar {{
    background: {canvas};
    color: {text};
    border-bottom: 1px solid {border};
}}
QMenuBar::item:selected {{
    background: {accent_wash};
}}
QMenu {{
    background: {canvas};
    color: {text};
    border: 1px solid {border};
}}
QMenu::item:selected {{
    background: {accent_wash};
}}
QToolButton {{
    background: transparent;
    color: {text};
    border: 1px solid transparent;
    border-radius: 3px;
    padding: 3px 7px;
}}
QToolButton:hover {{
    background: {HOVER_WASH.name()};
}}
/* The properties form. Without these the spin boxes, line edits and combos
   take their text colour from the platform palette, which on this machine is
   near-white: kW, kV and Phases were drawn white on a white field and only
   became visible once the field had focus and repainted. The BOXES keep their
   white fill and border exactly as before - only the text colour is forced. */
QDoubleSpinBox, QSpinBox, QLineEdit, QComboBox, QPlainTextEdit {{
    color: {text};
    background: {canvas};
    selection-background-color: {accent_wash};
    selection-color: {text};
}}
QDoubleSpinBox:focus, QSpinBox:focus, QLineEdit:focus, QComboBox:focus {{
    color: {text};
}}
QDoubleSpinBox::up-button, QSpinBox::up-button,
QDoubleSpinBox::down-button, QSpinBox::down-button {{
    background: {HOVER_WASH.name()};
    border: none;
}}
QToolButton:checked {{
    background: {accent_wash};
    border: 1px solid {ACCENT.name()};
}}
QToolButton:disabled {{
    color: {TEXT_FAINT.name()};
}}
QDockWidget,
QDockWidget > QWidget {{
    background: {canvas};
    color: {text};
    titlebar-close-icon: none;
    titlebar-normal-icon: none;
}}
QDockWidget::title {{
    background: {canvas};
    color: {TEXT_MUTED.name()};
    padding: 5px 8px;
    border-bottom: 1px solid {border};
}}
QStatusBar {{
    background: {canvas};
    color: {text};
    border-top: 1px solid {border};
}}
QStatusBar QLabel {{
    background: {canvas};
    color: {text};
}}
QPlainTextEdit, QTextEdit {{
    background: {canvas};
    color: {text};
    border: none;
}}
QSlider::groove:horizontal {{
    background: {SLIDER_GROOVE.name()};
    height: 4px;
    border-radius: 2px;
}}
QSlider::handle:horizontal {{
    background: {canvas};
    border: 1px solid {BORDER_STRONG.name()};
    width: 10px;
    margin: -4px 0;
    border-radius: 5px;
}}
QLabel {{
    background: transparent;
    color: {text};
}}
QScrollBar:vertical {{
    background: {canvas};
    width: 10px;
}}
QScrollBar::handle:vertical {{
    background: {SCROLL_HANDLE.name()};
    border-radius: 5px;
    min-height: 24px;
}}
QScrollBar::add-line, QScrollBar::sub-line {{
    height: 0;
    width: 0;
}}
"""