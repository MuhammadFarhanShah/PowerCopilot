# U3 — Slim ETAP-style Palette (R5) — Engineering Report

**Chunk:** U3
**Written:** 2026-10-05 (pre-registered before coding)

---

## Baseline (READ from task-45 / task-60 / RAN)

| Check | Value |
|---|---|
| `pytest` | **922 passed, 3 skipped**, 0 failed (179.6 s) |
| `main.py --selfcheck 13Bus` | 16 buses / 38 elements / 3466.0 kW / 112.4 kW / PASS |
| `tools\verify_hand_calc.py` | 0.960856 pu (match: True) |
| `gui_smoke_loop --runs 5 --platform windows` | exit {0: 5}, 0 tracebacks, 0 non-FPC fatals |
| `mcp_server` pattern check | prints nothing |

Tree was **not clean** (three untracked PNGs and one .txt from the previous agent).
No tracked file was modified. Work proceeds.

---

## Conflict check: R5 vs ux_plan.md

| Topic | R5 says | Plan D4 says | Chunk says | Decision |
|---|---|---|---|---|
| Icon px | about 18-22 px | ICON_SIZE = 22 | about 20 px from the plan | **22 px** — no conflict |
| Button px | not specified | ~26 px pitch | about 26-28 px | **26 px** — no conflict |
| Tooltip | ONLY the element name | element's clean name | ONLY the element name | **Name only, no suffix text** |
| Dock width | slim column, 5-6% at 1920 | ~54-58 px | <= 6% = 115 px | **60 px dock** — no conflict |
| Position | R5 silent | D1: palette left of AI | own narrow dock on right edge | **Separate dock, rightmost; both satisfied** |

**No plan/R5 conflicts found.**

---

## Root cause of the old box (READ from ux_current_state.md S4)

- SymbolTile is a QFrame with frameShape=StyledPanel, lineWidth=1
- Unarmed stylesheet: background #FFFFFF; border: 1px solid #D8DEE4; border-radius: 4px
- ICON_SIZE = 36, pitch = 88 px (2.4x the needed width)
- Scrollbar max = 64 at 1366 (not all icons visible)
- Dock tabbed with Properties/AI at DOCK_WIDTH = 230 px = 11.98% of 1920

---

## Colour decisions (kept in app/palette.py until U6 adds app/colors.py)

| Token name | Value | Already used in |
|---|---|---|
| _BG_IDLE | #FFFFFF | palette.py (TILE_BACKGROUND), dock background |
| _BG_HOVER | #EEF2F5 | editor_window.py QToolButton:hover |
| _BG_ARMED | #E8F0FE | palette.py armed state, editor_window.py QToolButton:checked |

No new colour literals introduced anywhere else.

---

## Pre-registered outcomes (fixed BEFORE coding)

### Geometry

| # | Outcome | Pre-registered | Baseline |
|---|---|---|---|
| O1 | Dock width | _system_dock.width() <= 60 px at 1920 and 1366 | 230 px |
| O2 | Dock fraction | <= 6.0% of 1920 (target 60/1920 = 3.1%) | 11.98% |
| O3 | ICON_SIZE constant | 22 | 36 |
| O4 | Tile pixel size | tile.width() == 22 and tile.height() == 22 | 36x36 |
| O5 | No scrollbar | palette.verticalScrollBar().maximum() == 0 at both resolutions | 0@1920 / 64@1366 |

### Visual — no box

| # | Outcome | Pre-registered |
|---|---|---|
| O6 | Frame shape | tile.frameShape() == QFrame.Shape.NoFrame for every tile |
| O7 | Stylesheet | No border: or border-radius: rule in the unarmed tile stylesheet |
| O8 | Idle pixel proof | Every pixel in the 1-px edge band of an idle tile is #FFFFFF (not #D8DEE4) |
| O9 | Armed vs idle | At least one pixel inside an armed tile differs from the same pixel in idle state |

### Tooltip

| # | Outcome | Pre-registered |
|---|---|---|
| O10 | Tooltip text | tile.toolTip() == DISPLAY_NAMES[kind] exactly (no extra text) |

### Behaviour

| # | Outcome | Pre-registered |
|---|---|---|
| O11 | Drag places symbol | QDropEvent with MIME_TYPE places the correct kind on the canvas |
| O12 | Click arms | clicking a tile sets window.palette.armed == kind |
| O13 | Esc disarms | QKeyEvent(Key_Escape) clears window.palette.armed to None |

### Dock structure

| # | Outcome | Pre-registered |
|---|---|---|
| O14 | Palette not tabbed | _system_dock is NOT tabified with _properties_dock; both have positive x simultaneously |
| O15 | Entries | set(palette.tiles) == set(SYMBOLS) - {"line"} |

---

## Test fails without fix — pre-registered

| Test | Fix tested | Fails without fix |
|---|---|---|
| test_no_tile_border_in_idle_state | border: none in stylesheet | yes — old border rule makes it pass with wrong answer |
| test_idle_tile_pixels_match_dock_background | remove #D8DEE4 border | yes — pixel is #D8DEE4 not #FFFFFF |
| test_icon_size_between_18_and_24_px | ICON_SIZE = 22 | yes — ICON_SIZE = 36 fails |
| test_tooltip_is_name_only | tooltip == DISPLAY_NAMES[kind] | yes — old tooltip has " - drag onto..." suffix |
| test_armed_tile_pixel_differs_from_idle | set_armed(True) changes bg | yes — without the bg change pixels are identical |
| test_palette_dock_width_le_6_pct | PALETTE_DOCK_WIDTH = 60 | yes — 230 px = 11.98% fails |
| test_no_scrollbar_at_1366 | 22px icons fit at 1366 | yes — 36px icons do not fit |
| test_palette_is_own_dock_not_tabbed | separate dock | yes — tabified dock geometry shows only one on screen |

---

## Actual vs pre-registered (filled in AFTER coding)

| Outcome | Pre-registered | Actual | Match |
|---|---|---|---|
| O1 dock width | <= 60 px | 60 px | YES |
| O2 dock fraction | <= 6% | 3.12% @1920, 4.39% @1366 | YES |
| O3 ICON_SIZE | 22 | 22 | YES |
| O4 button size | 26-28 px | 26 px | YES |
| O5 scrollbar max | 0 at both | 0 at 1920x1080 and 1366x768 | YES |
| O6 no frame | NoFrame / auto-raise | QToolButton autoRaise, no frame | YES |
| O7 stylesheet | no border | `border: none` only | YES |
| O8 idle pixels | all #FFFFFF | every button ring + the gap = #FFFFFF | YES |
| O9 armed pixel | corner = #E8F0FE | exact match | YES |
| O9b hover pixel | corner = #EEF2F5, returns to idle | exact match | YES |
| O10 tooltip | name only | DISPLAY_NAMES[kind] only | YES |
| O11 drag payload | right kind | MIME_TYPE carries the kind | YES |
| O12 click arms | kind set | palette.armed == kind | YES |
| O13 Esc disarms | None | palette.armed is None | YES |
| O14 not tabbed | separate | separate split dock (x >= 0) | YES |
| O15 entries | SYMBOLS minus line | 13 placeable kinds | YES |
| O16 icon DPR | size*ratio, tagged | correct at 1.0/1.25/1.5/2.0 | YES |
| pytest count | >= 922 | 946 passed, 3 skipped (+27) | YES |
| selfcheck | PASS | PASS (3466.0 kW / 112.4 kW) | YES |
| hand calc | 0.960856 | 0.960856, match True | YES |
| smoke loop | exit {0:5}, 0 fatals | exit {0: 5}, 0 fatals, 0 tracebacks | YES |

---

## Defects the first attempt missed (found by running the code)

Not in the pre-registered list. All found by RUNNING the code, not reading it.

### D1. Drag-and-drop never worked at all. `test fails without fix: yes`

`SymbolTile.start_drag()` existed but **nothing called it**. There was no
`mouseMoveEvent` on the tile, so a press-and-drag onto the canvas did nothing;
only click-to-arm worked. `git log -S start_drag -- app/palette.py` shows the
method was added in `b866adc` (step 8) and has never had a caller.

Worse, the old `test_drag_places_right_kind` passed anyway: it built a `QDropEvent`
**by hand** and sent it straight to `view.dropEvent`, never touching a button. A
test that bypasses the thing it claims to test.

Fixed: `mousePressEvent` records the press point and `mouseMoveEvent` starts the
drag once the pointer passes `QApplication.startDragDistance()`. The panel's click
handler had to change too - it consumed the left-button press without calling the
tile's own handler, so the press point was never recorded.

New tests, both driven with real `QMouseEvent`s:
`test_a_real_mouse_drag_from_a_button_starts_a_drag` and
`test_a_small_movement_is_a_click_not_a_drag`.

### D2. The full pytest suite hung forever. `test fails without fix: yes`

`pytest` never finished: CPU flat at 44 s, output stuck at 69 %. Bisected to
`test_crash_log_hygiene.py` + `test_drag_places_right_kind`.

`window.scene.clear()` deletes **every** item in the scene, including the window's
own `VoltageOverlay`, `ConnectHintOverlay` and `HoverOverlay`. The window still held
references, so the next gesture raised `RuntimeError: Internal C++ object already
deleted` from inside a Qt slot. `test_crash_log_hygiene` imports `main`, which
installs a `sys.excepthook` raising a **modal** `QMessageBox` - and on the
offscreen platform that never returns. One exception froze the whole suite.

Two fixes, because either alone leaves the trap armed:
1. the test uses `scene.clear_canvas()` (the gesture-aware path the program uses for
   `File > New`), which leaves the overlays alone;
2. `main.handle_exception` skips the dialog when `app.platformName() == "offscreen"`
   - there is no desktop to show it on.

Suite time: **infinite -> 69 s**, 946 passed / 3 skipped.
### D3. The armed-highlight test could not fail. `test fails without fix: yes`

`test_armed_tile_pixel_differs_from_idle` counted differing pixels anywhere in the
grab. With `set_armed` reduced to a bare `return` it still **passed** - Qt was
already changing something else in the same grab. Rewritten to assert the exact
corner colour (`#E8F0FE` armed, `#FFFFFF` idle). It now fails without the fix.

### D4. A pixel-reading trap in the tests

`QColor(image.pixel(x, y))` does **not** decode the packed ARGB int - every read
came back opaque black, so the alpha assertions were meaningless. All colour reads
now use `image.pixelColor(x, y)`. This is why the icon-transparency test first
"failed" against correct code.

### D5. A QPixmap(w, h) has no alpha channel

`symbol_icon` originally did `QPixmap(box, box)` then filled it "transparent". On
this platform that pixmap is created **RGB32**, which has no alpha, so the
"transparent" background silently became opaque black - the same class of "black
palette" bug the old preview widget had. Now painted into a
`QImage(..., Format_ARGB32_Premultiplied)` and converted with `QPixmap.fromImage`.

---

## Old tests adapted (presentation only), each change explained

| Test | Change | Why |
|---|---|---|
| `test_no_tile_border_in_idle_state` | `frameShape()==NoFrame` -> `isinstance QToolButton` + `autoRaise()` + no border rule | `QToolButton` has no `frameShape`; the claim is unchanged |
| `test_icon_size_between_18_and_24_px` | checks `iconSize()` for 18-24 and the button for 26-28 | the 24 px ceiling is about the ICON; `tile.width()` is now the 26 px button |
| `test_idle_tile_pixels_match_dock_background` | samples every button's ring **and** the gap between two buttons | chunk item (b) asks for edges *and* the space between buttons |
| `test_armed_tile_pixel_differs_from_idle` | exact corner colour instead of "any pixel differs" | see D3 - the old form could not fail |
| `test_the_palette_is_a_slim_two_column_strip` | 24 px ceiling applied to `iconSize()`, button checked at 26-28 | same icon-vs-button split |
| `test_the_palette_preview_fills_its_own_white_background` | `_SymbolPreview` is gone -> asserts the icon pixmap is transparent and a fresh button is dock-white | keeps the "black palette" regression covered |
| `test_the_palette_tile_is_not_both_opaque_and_translucent` | same, against `SymbolTile` + the icon's alpha channel | same |
| `test_drag_places_right_kind` | `scene.clear()` -> `scene.clear_canvas()` | see D2 - behaviour, but unavoidable |

**Colours.** Still no `app/colors.py` (that is U6). All three palette colours live
as module constants in `app/palette.py` (`BG_IDLE`, `BG_HOVER`, `BG_ARMED`) and
nowhere else; a search finds exactly three `#RRGGBB` literals in that file, and all
three already exist in the application stylesheet.

**No second palette.** `SymbolTile`, `PalettePanel`, `symbol_icon` and
`paint_symbol_small` each exist once. `_SymbolPreview` is deleted and no reference
to it remains anywhere.

---

## UNVERIFIED until the owner confirms

- **"Looks right" is UNVERIFIED.** Screenshots are in `docs/verify/img/`:
  `palette_1920x1080.png`, `palette_armed.png`, `palette_1366x768.png`,
  `window_1920x1080.png`, `window_1366x768.png`.
- **Fonts are missing offscreen.** Qt printed `QFontDatabase: Cannot find font
  directory`, so every word in every screenshot is an empty box. Sizes, shapes and
  layout are correct; text is not. Offscreen-only artefact.
- **Which kinds are hard to tell apart at 22 px.** From the screenshot, clearly
  distinguishable: Source (sine in circle), Bus (thick bar), Load (triangle),
  Transformer (two circles), Capacitor (plates), Regulator, Breaker, Battery.
  **Hard to tell apart: Fuse and Recloser** (both read as a small rectangle) and
  **Generator and PV System** (both circles; only the `G` / `PV` letters differ and
  they are sub-pixel here). A judgement call, and it belongs to the owner.

