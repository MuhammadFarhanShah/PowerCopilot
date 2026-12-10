# U1 — What the editor really looks like and does today

Investigation only. **No code was changed.** Every number below was measured on the
**real** `EditorWindow` with `QT_QPA_PLATFORM=offscreen`, 13-bus
`circuits\13Bus\IEEE13Nodeckt.dss` opened and then Fitted, at 1920x1080 and 1366x768,
by throwaway scripts in `%TEMP%` (never committed).

Labels: **RAN** = a command in this session produced it. **READ** = seen in a file with
`file:line`. **INFERRED** = reasoned, not measured. **UNKNOWN** = could not be measured.

## 0. Baseline at the start of this chunk (RAN)

| Check | Value |
|---|---|
| `pytest` | **922 passed, 3 skipped**, 0 failed (173.8 s) |
| `main.py --selfcheck circuits\13Bus\IEEE13Nodeckt.dss` | 16 buses / 38 elements / 3466.0 kW / 112.4 kW / `SELFCHECK: PASS` |
| `tools\verify_hand_calc.py` | `FINAL: LoadBus voltage = 0.960856 pu (match: True)` |
| `tools\gui_smoke_loop.py --runs 5 --platform windows` | exit codes `{0: 5}`, timeouts 0, python-level tracebacks **0 in 0 of 5**, non-`0xe0465043` fatals **0** |

**The tree was not clean at the start.** `git status --short` showed two *untracked*
items left by the previous (interrupted) agent: `docs/investigations/img/` (three PNGs)
and `docs/investigations/task_a_editor_ux_status.txt`. **No tracked file was modified**,
so nothing measured here rests on an unknown change. I left both untracked and committed
only my own report and my own screenshots.

**Fonts are missing offscreen.** Qt printed `QFontDatabase: Cannot find font directory`,
so every word in the screenshots is drawn as empty boxes. Sizes are right, shapes are
wrong. Offscreen-only artefact — see §9.

---

## 1. WHAT CHANGED since `7a7a966` (READ, `git log --stat 7a7a966..HEAD`)

Six commits, one line each in plain words.

| Commit | One line | Touches |
|---|---|---|
| `7c256e6` | Palette tiles went from one column of 142x50 labelled tiles to two columns of 36 px squares, name moved into the tooltip | **R5** (partly) |
| `d787a1b` | Paperwork only, no code (Phase 2a numbers + handoff) | — |
| `f949c1d` | `autolayout` grew a direction + overwrite flag; `View > Layout > Tree / From file coordinates` + `Re-layout (tree)` | **R1** |
| `627350d` | Removed a `getattr`, widened a duplicate-method test. No behaviour change | — |
| `7af316b` | Paperwork only (Phase 1 numbers + session log) | — |
## 2. The R-table — R1 to R13

| R | Status | Evidence |
|---|---|---|
| **R1** top-to-bottom by default, file coords an option, `.dss` untouched | **PARTIAL** | RAN: source `y = -400.0` and **all 39 other nodes below it**, so the source IS the top-most node (both resolutions). But **23 of 41 edges still climb** (child above parent). The option exists and is remembered: `View > Layout > Tree (top-down) / From file coordinates` (`app/editor_window.py:1281-1292`, `app/window_settings.py:21`). The `.dss` is never opened for writing on this path (READ `app/editor_window.py:2078`). |
| **R2** legible after Fit | **NOT DONE** | RAN after Fit: a bus name's label box is **32.6 x 5.7 px** at 1920x1080 and **14.4 x 2.5 px** at 1366x768. A Load symbol is **13.9 x 17.9 px** and **6.1 x 7.9 px**. Text 5.7 px tall is not readable. See `img/ux_u1_window_1920x1080.png`: a narrow column of specks. |
| **R3** dark theme default, light optional; grid = faint dots | **NOT DONE** | READ `app/theme.py:1` "Fixed light appearance"; `app/editor_window.py:1363-1481` white on white; `app/scene.py:122` white background brush. The grid is **lines, not dots**: `app/scene.py:384-399` `painter.drawLine(...)`. |
| **R4** fast and clear far out, simplified symbols, cosmetic pens | **NOT DONE** | RAN: symbol pen `#22303c` width **2.0**, `isCosmetic() == False` (`app/symbols.py:56-61`); the letter inside a symbol is width **3.0**, not cosmetic (`app/symbols.py:77-85`). No level of detail: `ItemIgnoresTransformations` is deliberately **not** set (`app/symbols.py:211`) and a grep for `lod` / `LevelOfDetail` in `app\` finds nothing. Only the grid pens are cosmetic (`app/scene.py:125-126`, RAN). No performance probe was run in this chunk. |
| **R5** ETAP palette: slim right column, 2 columns of ~18-22 px icons, **no box**, no text label, name only as tooltip | **PARTIAL — the box is still there** | RAN: 13 tiles, `PALETTE_COLUMNS = 2`, `ICON_SIZE = 36` (`app/palette.py:83,87`). No text labels (RAN); tooltip on every tile (RAN, `app/palette.py:106`). Icons all visible at 1920x1080 (RAN `palette_vscroll_max == 0`) but **not** at 1366x768 (RAN `palette_vscroll_max == 64`). Icon is **36 px, not 18-22 px**. **The box is drawn — §4.** Drag, click-to-arm and Esc still work (RAN `pal.arm('busbar')` then `pal.cancel()` -> `armed is None`; `tool_cancelled` at `app/palette.py:194`). |
| **R6** Message Log and OpenDSS Script are two separate panels | **NOT DONE** | RAN: **one** bottom dock titled `"OpenDSS script / Message Log"` (`app/editor_window.py:1553`) holding a vertical `QSplitter` (`:1578`). One `View > Panels` tick controls both, so one button closes both. |
| **R7** a View tick per panel + "Reset window layout", layout remembered | **NOT DONE** | RAN: `View > Panels` has exactly **3** items — System Manager, Properties, Message Log (`app/editor_window.py:1268-1274`). **No** tick for AI Assistant, OpenDSS Script, Toolbar or Status Bar, and **no** "Reset window layout". Grep for `saveState` / `restoreState` in `app\*.py` returns **nothing**: the layout is not remembered between runs. |
| **R8** ETAP proportions | **NOT DONE** | RAN — the table in §3. Palette strip **11.98 %** of width (asked 5-6 %), bottom panel **39.4 %** of height at 1920 and **55.5 %** at 1366 (asked ~17 %), side dock **230 px = 11.98 %** (asked 16-22 %), canvas **52.0 %** of height at 1920 (asked >= 60 %). One toolbar row exists (RAN 31 px): that one is met. |
| **R9** dock tab texts never cut | **NOT DONE** | RAN: three tabs share a 230 px dock, so the tab bar gives each **84 px**; natural text widths are `Symbols 84`, `Properties 120`, `AI Assistant 144` px. Two of three are wider than their slot, so Qt elides them. All three need **408 px**. Screenshot shows three truncated tabs. |
| **R10** navigation under control | **DONE** | RAN, both resolutions: delta 120 -> **x1.150000** exactly; delta 30 -> **x1.035558** (= 1.15^0.25), proportional, not binary. The point under the cursor after a notch moves **0.25 px** at 1920 and **0.35 / 0.40 px** at 1366. A **10 px** left-drag on bare canvas moves the drawing **exactly 10.0 px**. The circuit could **not** be panned off screen: 60 consecutive 250 px pans never emptied the overlap with its box. All four commands exist in the View menu **and** the toolbar: Fit to Window (`Home`, `Ctrl+0`), Center on Circuit, Zoom to Selection, Zoom 100 % (`Ctrl+1`) (`app/editor_window.py:1247-1259`, `:1709-1726`). |
| **R11** opening a circuit fits it | **DONE** | READ `app/editor_window.py:2123` — `open_dss` calls `self._fit()`. RAN: the fit ran and the drawing is centred. |
| **R12** "29 line codes ... left out" is information, not a warning | **NOT DONE** | READ `core/designer/importer.py:900-901` still does `warnings.append(f"{len(unused)} line code{plural} no line uses were left out ...")`; `app/editor_window.py:2128` logs each as `f"Warning: {warning}"`. No information channel exists. |
| **R13** screenshots for the owner to judge | **PARTIAL** | Six PNGs in `docs/investigations/img/` (§7). **There is no dark theme to shoot**, so only light exists. "Looks good" stays **UNVERIFIED** until the owner says so. |

**Counts: DONE 2** (R10, R11) · **PARTIAL 3** (R1, R5, R13) · **NOT DONE 8** (R2, R3, R4,
R6, R7, R8, R9, R12).

---
| `c003196` | Wheel zoom around the cursor, 1:1 pan through the scroll bars, scene rect that follows the drawing, `View` zoom commands | **R10**, **R11** |

**No commit touched R2, R3, R4, R6, R7, R8, R9, R12.** R13 got screenshots only as a
side effect. That matches the owner's report: the drag/scroll drift is fixed, and
almost nothing else is.

---
## 3. MEASUREMENTS (RAN, both resolutions, after Fit)

Sizes in px; percentages are of the **whole window**. The 13-bus was opened through the
same method `File > Open Circuit...` calls (`app/editor_window.py:2317` -> `open_dss`),
then Fitted.

| What | 1920x1080 | 1366x768 | R8 asked |
|---|---|---|---|
| Canvas (the QGraphicsView viewport) | 1672 x 562 | 1118 x 250 | >= 68 % w, >= 60 % h |
| Canvas as % of window | **87.08 % w / 52.04 % h** | **81.84 % w / 32.55 % h** | — |
| Palette panel (`PalettePanel`) | 230 x 532 | 230 x 220 | — |
| Palette panel as % of window width | **11.98 %** | **16.84 %** | 5-6 % |
| Symbols dock (the whole tab group) | 230 x 554 at (1690, 48) | 230 x 242 at (1136, 48) | — |
| Symbols dock % of width | **11.98 %** | **16.84 %** | side panel 16-22 % |
| Properties dock | 230 x 68 at **(-730, -568)** — parked off screen | same | — |
| AI Assistant dock | 230 x 480 at **(-730, -980)** — parked off screen | same | — |
| Bottom dock (script + log) | 1920 x 426 at (0, 632) | 1366 x 426 at (0, 320) | ~17 % h |
| Bottom dock as % of window height | **39.44 %** | **55.47 %** | 15-18 % |
| Toolbar | 31 px tall, full width (1 row) | 31 px tall | one slim row |
| Status bar / menu bar | 22 px / 17 px | 22 px / 17 px | — |
| **Zoom after Fit** | **40.78 %** | **17.98 %** | R2 legible |

The three right-hand docks are one **tab group**, so only one is on screen; the other
two report a position of x = -730, i.e. Qt has parked them off screen. Their 230x480
and 230x68 sizes are stale geometry for tabs that are not showing.

**The bottom dock is why the canvas is short.** It asks for **426 px** and gets it at
both window heights (RAN: `sizeHint()` = 256x426, `minimumSizeHint()` = 196x236). Its
splitter holds two `QPlainTextEdit`s whose `sizeHint` height is **192 px each** (RAN),
with floors of 110 and 80 (`app/editor_window.py:1569`, `:1586`). At a 768-px window
that single panel eats 55 % of the height and leaves the canvas 250 px, which is why
Fit only reaches 18 %.

| Circuit facts (identical at both sizes — RAN) | Value |
|---|---|
| Nodes / wires | **40 / 41** |
| Circuit bounding box, scene units | **678 x 1244** at (-342, -422) |
| Scene rect, scene units | 6150 x 2067 at 1920; 9329 x 2086 at 1366 |
| Circuit on screen after Fit | 276 x 507 px at 1920; **122 x 224 px** at 1366 |
| Fit fills the limiting side | 16.5 % at 1920 (height-limited) / 10.9 % at 1366 |
| One bus name on screen | **32.6 x 5.7 px** at 1920 · **14.4 x 2.5 px** at 1366 |
| One symbol on screen (Load, 34x44 units) | **13.9 x 17.9 px** at 1920 · **6.1 x 7.9 px** at 1366 |
| Busbar body on screen (84x32 units) | 34.3 x 13.1 px at 1920 · 15.1 x 5.8 px at 1366 |
| Horizontal scroll bar (min, max, page) | -1255, -415, 1668 at 1920; -840, -277, 1114 at 1366 |
| Vertical scroll bar (min, max, page) | -340, -59, 562 at 1920; -152, -27, 250 at 1366 |

**Layout direction.** Source `y = -400.0`; all **39 of 39** other nodes sit below it, so
the source is genuinely the top-most node. Loads and capacitors sit at y = 400, 500,
600, 700, 800 — a clean ladder below their buses. But **23 of 41 edges still climb**
(target above parent), at both resolutions. INFERRED cause, matching the earlier report:
layers come from a BFS over *undirected* neighbours, so a device and the bus feeding it
can share a layer (`core/designer/autolayout.py`).

**Grid draw method and contrast.** `CircuitScene.drawBackground` (`app/scene.py:372-405`)
draws **straight lines** with `painter.drawLine`: minor every `GRID_SPACING` = 10 scene
units above 0.25 scale, major every 50, then the two axes. Measured pens:

| Pen | Colour | Width | Cosmetic? |
|---|---|---|---|
| grid minor (`app/scene.py:125`) | `#d4d4d4` | 0.0 -> 1 px | **yes** |
| grid major (`app/scene.py:126`) | `#a8a8a8` | 0.0 -> 1 px | **yes** |
| axes (`app/scene.py:403`) | `#909090` | 0.0 -> 1 px | yes |
| circuit symbol ink (`app/symbols.py:56-61`) | `#22303c` | **2.0 scene units** | **no** |
| symbol letter (`app/symbols.py:77-85`) | `#22303c` | **3.0 scene units** | **no** |
| wires (`app/items_edge.py:124`) | `WIRE_COLOR` / `WIRE_PENDING_COLOR` | 2.0 | no |

Grid and circuit do not get confused **today**, but only because the circuit strokes are
thick and dark. Two problems: the grid is lines where R3 asks for dots, and the circuit
pens are **not cosmetic**, so at 18 % zoom a 2.0-unit pen is 0.36 px on screen — a large
part of why the drawing is a grey smear in the screenshot.

---
## 4. PALETTE ROOT CAUSE — why there is still a box

Widget tree, dumped live from the real window (RAN). `frameShape=6` is
`QFrame.StyledPanel`, `frameShadow=16` is `QFrame.Sunken`.

**One tile** (`SymbolTile`, `app/palette.py:90`):

```
SymbolTile      obj='symbol-tile'  size=36x36  hint=38x38
                min=36x36  max=36x36  (fixed, setFixedSize(ICON_SIZE, ICON_SIZE))
                frameShape=6 (StyledPanel)  frameShadow=16 (Sunken)  lineWidth=1
                layout=QVBoxLayout  margins=0,0,0,0  spacing=0
                styleSheet="QFrame#symbol-tile { background: #FFFFFF;
                            border: 1px solid #D8DEE4; border-radius: 4px; }"
  _SymbolPreview  pos=1,1  size=36x36  min=36x36 max=36x36  (no text, no style sheet)
```

**The container** (`PalettePanel`, `app/palette.py:188`):

```
PalettePanel    size=230x532  hint=84x284  min width=88 (2*36 + 16)  max=16777215
                layout=QVBoxLayout margins=0,0,0,0 spacing=0
                styleSheet="background: #FFFFFF;"
  QScrollArea   size=230x532  frameShape=0 (NoFrame)  frameShadow=48 (Plain)
    viewport    230x532
      QWidget (body)  layout=QGridLayout  margins=4,4,4,4  spacing=4
                    styleSheet="background: #FFFFFF;"
        13 x SymbolTile 36x36 at x in {52, 140}, y in {4, 44, 84, ...}
```

**Which widget draws the box: the per-tile stylesheet in `SymbolTile.set_armed`.**
`app/palette.py:126-128` sets, for the *unarmed* state,
`border: 1px solid #D8DEE4; border-radius: 4px; background: #FFFFFF;` — and
`set_armed(False)` runs from `__init__` (`app/palette.py:117`), so **every tile carries
the border from the moment it is built**. The armed state uses the same rule with
`border: 1px solid #2F6FEB` on `#E8F0FE` (`app/palette.py:122-124`).

Pixel proof from `PalettePanel.grab()` (RAN). Row 0 of the tile, and column 0:

| Offset | 0 | 1 | 2 | 3 | 4 | 5 |
|---|---|---|---|---|---|---|
| top row | `#ffffff` | `#ffffff` | `#f0f2f4` | `#dce1e7` | `#d8dee4` | `#d8dee4` |
| left column | `#ffffff` | `#ffffff` | `#f0f2f4` | `#dce1e7` | `#d8dee4` | `#d8dee4` |

`#d8dee4` is the box the owner is describing. The 1 px border plus the 4 px radius makes
it a rounded rectangle, and the `_SymbolPreview` child paints opaque `#FFFFFF` right up
to it (`app/palette.py:167`, `:176`), so it reads as a solid tile, not a hairline.

**Two other rules draw lines**, though neither is the visible box:
`setFrameShape(QFrame.StyledPanel)` at `app/palette.py:104` (QFrame's own frame, normally
overridden by the stylesheet rule), and `QToolButton { border: 1px solid transparent }`
in `app/editor_window.py:1391` (tool buttons, not these frames). The panel and the
scroller are both `NoFrame`, so they add nothing.

**How many pixels each tile occupies.** The tile widget is **36 x 36 px**. Its pitch is
**88 px across and 40 px down** (RAN, from positions x in {52, 140}, y in {4, 44, 84,
...}). The 88-px pitch is the real waste: two 36-px tiles need 76 px plus 4 px of
margin, yet they are spread across a 230-px dock because the grid stretches to fill it.
So each icon sits in an **88 x 40 px cell — about 2.4 times** the width the icon needs.
`ICON_SIZE = 36` (`app/palette.py:83`) is also above the owner's "about as wide as a
mouse cursor (18-22 px)".

**Where the symbol icon is painted, and by which code.** `_SymbolPreview.paintEvent`
(`app/palette.py:173-185`): it fills the widget with `TILE_BACKGROUND`, then
`symbol = SYMBOLS[self.kind]()`, computes `scale = min(w/rect.w(), h/rect.h()) * 0.85`,
translates to the centre, scales, and calls **`symbol.paint(painter, None, None)`**. The
icon is the real symbol's own `paint()` — the same code the canvas calls.

**Can the SAME symbol class render small? Yes — it already does, and RAN proved it
twice.** (1) The palette is already scaling real symbols into 36 px tiles.
(2) I painted `SYMBOLS["load"]()` into a bare 24 x 24 `QImage` with no widget and it
drew correctly. The only obstacle is the fixed 2.0-unit stroke (`app/symbols.py:56-61`):
at 18 px a Load's 34-unit width is scaled by ~0.45, so its stroke lands near 0.9 px.
Cosmetic pens are what R4 wants and they do not exist yet.

## 5. PANELS (RAN + READ)

**Script and Message Log: ONE dock, not two.** A single `QDockWidget` titled
`"OpenDSS script / Message Log"` in the **bottom** area (`app/editor_window.py:1541-1598`).
Inside it: a title `QLabel`, then a vertical `QSplitter` (`:1578`) holding the read-only
`script_view` on top and the read-only `log` (`self._log_view`) below, with
`setSizes([220, 110])` and stretch 3:1 (`:1590-1592`). RAN: splitter children report
`sizeHint` heights of 192 px each, floors 110 and 80.

**Why one button closes both.** Because they are the same dock. `View > Panels` binds its
"Message Log" checkbox straight to that dock (`app/editor_window.py:1268-1274` ->
`_toggle_panel` at `:1336-1348`, which calls `dock.setVisible(checked)`), so unticking it
hides the script and the log together. **R6 is not met.**

**The right-hand side is one tab group of three**: Symbols, Properties, AI Assistant.
`tabifyDockWidget(self._system_dock, self._properties_dock)` (`app/editor_window.py:1622`)
and `tabifyDockWidget(self._system_dock, dock)` for the AI dock (`:1671`). RAN: Symbols is
on screen at x=1690; Properties and AI report x = **-730**, i.e. parked off screen behind
the palette. All three share `DOCK_WIDTH = 230` (`app/editor_window.py:149`), pinned by
both `setMinimumWidth` and `setMaximumWidth` (`:1511-1512`, `:1536-1537`, `:1668-1669`).

**Every View menu item that exists** (RAN, walked the real menu):

| Item | What it does |
|---|---|
| Zoom In / Zoom Out | `view.apply_zoom(+/-1)` |
| **Fit to Window** | `_fit`; keys `Home` and `Ctrl+0` |
| Zoom 100% | `zoom_100`; key `Ctrl+1` |
| **Center on Circuit** | `center_on_circuit`, keeps the zoom |
| **Zoom to Selection** | `zoom_to_selection` |
| --- | separator |
| **Panels >** | 3 checkable items only: **System Manager**, **Properties**, **Message Log** |
| **Layout >** | Tree (top-down) / From file coordinates / Re-layout (tree) |

Each of the three panel ticks hides exactly its own dock (System Manager -> the Symbols
dock, Properties -> the Properties dock, Message Log -> the combined bottom dock).
**There is no tick for AI Assistant, OpenDSS Script, Toolbar or Status Bar, and no
"Reset window layout"** — so R7's list is missing four panels plus the reset, and the
palette tick is called "System Manager" rather than "Palette".

**saveState / restoreState: not used.** A grep for `saveState` and `restoreState` across
`app\*.py` returns **no match**. `app/window_settings.py` holds only two keys,
`view/zoomSpeed` (`:17`) and `view/layoutMode` (`:21`). So the panel sizes, the splitter
position and which panels were open are **forgotten between runs** (RAN/READ).

**The widths that cut the tab text.** RAN from the live tab bar: geometry (1690, 602)
230 x 24, three tabs, each **84 px** wide. Natural text widths with the window font:
`Symbols 84`, `Properties 120`, `AI Assistant 144` px; adding the stylesheet's
`padding: 4px 10px` gives 104 / 140 / 164 px. So:

| Tab | Needs | Gets | Result |
|---|---|---|---|
| Symbols | 104 px | 84 px | elided |
| Properties | 140 px | 84 px | elided |
| AI Assistant | 164 px | 84 px | elided |
| **All three at once** | **408 px** | **230 px** | — |

The dock would have to be **408 px** wide for R9 to hold as it stands; below about
**164 px** even one tab ("AI Assistant") is cut. The screenshot shows all three truncated.
The cheapest real fix is not width — it is fewer tabs sharing the strip: R6's "two
separate panels" work would move the script and the log to their own docks and take two
tabs out of this group.

---

## 6. NAVIGATION (RAN with real `QWheelEvent` / `QMouseEvent`)

Same numbers at both resolutions, which is the point: nothing here depends on the window
size.

| Check | Result |
|---|---|
| One wheel notch, `angleDelta` 120 | scale **1.000000 -> 1.150000**, factor **x1.150000** exactly |
| `angleDelta` 30 (a trackpad) | scale **1.000000 -> 1.035558**, factor **x1.035558** = 1.15^0.25 |
| Is it proportional? | **Yes** — `WHEEL_ZOOM_BASE ** (angle/120) * zoom_speed`, `zoom_speed = 1.0` (`app/editor_window.py:667-673`). Not the old fixed 1.05 per event. |
| Point under the cursor after a notch | drift **0.22 x 0.09 scene units = 0.25 x 0.10 px** at 1920x1080; **0.30 x -0.35 units = 0.35 x 0.40 px** at 1366x768 |
| A 10 px left-drag on bare canvas | content moves **exactly 10.0 px** (24.52 scene units at 40.8 % zoom, 55.63 units at 18.0 % zoom) — 1:1 at any zoom |
| `pixelDelta` 10, no angle, no Ctrl | scroll bar moves **-10** — a true 1:1 trackpad pan |
| Scroll-bar range after Fit (1920) | h: **-1255 .. -415**, page 1668 · v: **-340 .. -59**, page 562 |
| Scroll-bar range after Fit (1366) | h: **-840 .. -277**, page 1114 · v: **-152 .. -27**, page 250 |
| Can the circuit be panned completely off screen? | **No.** 60 consecutive `pan_by(-250, -250)` pans never emptied the overlap with the circuit's box (`_content_visible_enough`, `app/editor_window.py:494-517`, floor `MIN_VISIBLE_FRACTION = 0.2` capped by the viewport, `:127`) |
| Fit / Center / Zoom to Selection / Zoom 100% | **All four exist**, in the View menu *and* the one-row toolbar, each reusing the same `QAction` (`app/editor_window.py:1247-1259`, `:1709-1726`) |

**R10 is met, with the caveat that "under control" was verified as numbers only.** How the
wheel *feels* on the owner's machine is UNVERIFIED.

---

## 7. SCREENSHOTS (RAN, `widget.grab()`)

Written to `docs/investigations/img/`:

| File | What |
|---|---|
| `ux_u1_window_1920x1080.png` | the whole window, 13-bus after Fit |
| `ux_u1_window_1366x768.png` | the whole window at the small size |
| `ux_u1_palette_1920x1080.png` | `PalettePanel` alone |
| `ux_u1_palette_1366x768.png` | `PalettePanel` alone |
| `ux_u1_palette_dock_1920x1080.png` | the Symbols dock, so the tab bar is visible |
| `ux_u1_palette_dock_1366x768.png` | the Symbols dock |

**There is no dark theme, so only light was shot.** R3 asks for dark by default; until
that exists there is nothing to photograph.

**Read the fonts with care.** Qt could not find a font directory offscreen
(`QFontDatabase: Cannot find font directory`), so every word renders as an empty box.
The letter *sizes* and *positions* in these PNGs are correct; the letter *shapes* are not,
and will differ from the owner's screen. Also, the window's own size is the frame size —
the numbers in §3 are what the canvas actually got.

The three pre-existing PNGs (`window_1920x1080_fit.png`, `palette_panel_1920x1080.png`,
`palette_dock_1920x1080.png`) were already untracked in `img/` when this chunk started
and belong to the previous agent. They are **not** committed here.

---

## 8. COLOURS AND SIZES — scattered, not one place (RAN)

**There is no single source of truth.** Four independent places carry colours:

| Where | What | File:line |
|---|---|---|
| `app/theme.py` | `SCENE_COLORS` (background, grid, grid_major, text, stem, connector, label colours, selection) and a full `_stylesheet()`. Header says "Fixed light appearance" | `:7-14`, `:26-56` |
| `app/editor_window.py` | a **second, separate** stylesheet, `EditorWindow._stylesheet()` — 38 hex literals across 39 lines, overriding the app stylesheet | `:1363-1481` |
| `app/palette.py` | 5 hex literals: `#E8F0FE`, `#2F6FEB`, `#D8DEE4`, `#FFFFFF` (twice) | `:123-128`, `:171`, `:199`, `:222` |
| `app/scene.py` | 3 raw `QColor(0x..)` literals for the grid pens and the background | `:122`, `:125-126`, `:403` |
| `app/symbols.py` | `INK = QColor("#22303C")` plus stroke widths | `:48`, `:56-61` |
| `app/items_edge.py` | wire colours | `:124` |

**Pen widths and cosmetic-ness (RAN):**

| Pen | Width | Cosmetic? |
|---|---|---|
| grid minor, grid major, axes | 0.0 (Qt draws 1 px) | **yes** |
| symbol outline | **2.0 scene units** | **no** |
| symbol letter | **3.0 scene units** | **no** |
| wires | 2.0 scene units | **no** |
| armed tile border | 1 px screen | n/a (style sheet) |

So **only the grid uses cosmetic pens.** Everything that is actually the circuit scales
with the zoom, which at a 17.98 % Fit means a 2.0-unit pen becomes 0.36 px and the whole
drawing greys out. That is R4's "cosmetic pens", and it is not done.

**Sizes that matter:** `ICON_SIZE = 36` and `PALETTE_COLUMNS = 2` (`app/palette.py:83,87`);
`DOCK_WIDTH = 230` (`app/editor_window.py:149`); `SCENE_MARGIN = 100`, `FIT_MARGIN = 0.05`,
`MIN_VISIBLE_FRACTION = 0.2`, `GRID_SPACING = 10` (`app/editor_window.py:121-127`,
`app/symbols.py:44`). Autolayout constants `GRID = 10`, `PADDING = 60`, default symbol
80x40 (`core/designer/autolayout.py`).

---

## 9. Things I could not measure, and why

1. **How it looks and feels on the owner's screen.** Everything here is offscreen. Font
   rendering failed outright (`QFontDatabase: Cannot find font directory`), so the
   screenshots show empty boxes where words should be. Text size on a real display, and
   the *feel* of the wheel, a drag and a Fit, are UNVERIFIED.
2. **Dark theme.** There is no dark theme in the program, so it cannot be measured or
   photographed. R3 has nothing to compare against yet.
3. **The three parked docks' real sizes.** Properties and AI Assistant report geometry at
   x = -730 because Qt has them off screen behind the palette. Their on-screen widths are
   UNKNOWN until they are raised.
4. **Whether the pan clamp feels right.** "The circuit cannot be lost" is proven as a
   number (60 pans, never empty). Whether the clamp stops *too early* and annoys a real
   user is UNVERIFIED.
5. **Performance at city scale.** No frame-time or open-time probe was run in this chunk
   (R4 asks for numbers only). UNKNOWN.
6. **Whether `restoreState` would even work.** It is not called today. Whether Qt's tab
   group would restore correctly at all is UNKNOWN until someone tries it.
7. **Other `.dss` files.** Only the 13-bus was opened. Whether the top-down layout and the
   23 climbing edges behave the same on a different feeder is UNKNOWN.
8. **The owner's own ETAP reference measurements.** The 5-6 % and 17 % targets in R8 come
   from a screenshot, not from a tool. I compared against the numbers in
   `docs/plan/UX_REQUIREMENTS.md` as written.

---

## 10. What this investigation did NOT do

No code was changed, no test was written, no requirement was attempted. This chunk only
measures and reports. The two things the owner complained about are both confirmed as
still true, with the cause named:

* **The palette box** is one stylesheet rule: `app/palette.py:126-128` gives every
  unarmed tile `border: 1px solid #D8DEE4; border-radius: 4px`, and it is applied from
  `__init__` (`:117`). Measured in the pixels as `#d8dee4` on the tile's top row and left
  column.
* **"Nothing else"** is accurate for the panel work. Of R1-R13: **DONE 2, PARTIAL 3,
  NOT DONE 8**. No commit since `7a7a966` touched R2, R3, R4, R6, R7, R8, R9 or R12.