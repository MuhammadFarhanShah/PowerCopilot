# UX Implementation Plan (Chunks U3 to U7)

This document is the plan of record for the editor user experience rebuild. It translates requirements **R1** to **R14** into five small, verifiable build chunks.

**R14 is absolute:** there is ONE fixed normal (light) colour set in one module, `app/colors.py`. No dark palette, no Light/Dark option, no `View > Theme` menu, no saved theme setting. If any other text in this plan mentions a theme switch or dark mode, that text is wrong and **R14** wins.

Each chunk is a single session, one or more commits, and is independently tested.

---

## 1. Confirmed Decisions by the Owner

The owner confirmed the design decisions for the editor:

| # | Topic | Owner Decision | Implementation Design |
|---|---|---|---|
| **D1** | **Dock Layout & Properties** | **AI Dock rightmost; Palette to the left of AI Dock; Properties as a popup window on double-click** | AI Dock is docked on the far right edge (`RightDockWidgetArea`). The slim Elements Palette dock sits directly to its left (between canvas and AI Dock). The docked Properties panel is replaced by a popup properties dialog: double-clicking any element on the canvas opens a dialog to view and edit its properties. |
| **D2** | **OpenDSS Script Panel Visibility** | **Hidden by default** | OpenDSS Script is its own dock, hidden at startup. It can be opened anytime from `View > Panels > OpenDSS Script`. Message Log remains visible at the bottom (15-18% height). |
| **D3** | **Theme** | **Only Light theme; delete all ideas of dark theme** | Strictly light theme. Pure white canvas (`#FFFFFF`), faint grey dot grid, dark circuit lines (`#22303C`). No dark palette, no dark theme code, no theme toggle menu. |
| **D4** | **Palette Icon Size** | **22 px** | `ICON_SIZE = 22`. 22x22 px icons in 2 columns with 2 px spacing inside a ~54-58 px wide slim dock. |
| **D5** | **Line Colouring by Voltage** | **No for now** | Uniform crisp dark circuit lines (`#22303C`). No voltage-tier colour mapping. |
| **D6** | **Palette Container Type** | **Dedicated slim `QDockWidget`** | Dedicated `QDockWidget` for the palette, locked to slim width (~54-58 px), placed to the left of the AI Dock. |

---

## 2. Order of Work and Rationale

The chunks run in this order: **U3 &rarr; U4 &rarr; U5 &rarr; U6 &rarr; U7**.

1. **U3 (Slim Palette):** Fixes the visual bug the owner noticed first (the grey tile box) and shrinks the palette from 230 px to ~56 px. It touches only `app/palette.py` and its tests, keeping the diff small and safe.
2. **U4 (Panels, Toolbar, Proportions, Tab Text):** Restructures window docks, splits Script and Message Log, frees vertical canvas space, adds View ticks, and adds `saveState`/`restoreState`. This fixes the canvas height so layout fitting in U5 has a large viewport.
3. **U5 (Top-Down Layout, Auto-Fit, Options):** Replaces the climbing edges in `autolayout.py` with clean top-to-bottom hierarchy, adds auto-fit on load, and keeps file coordinates as an option.
4. **U6 (Colours, Grid, Level of Detail, Labels):** Sets the one fixed light colour set, switches grid lines to faint dots, and adds cosmetic pens so lines and symbols stay crisp when zoomed out.
5. **U7 (Navigation Gaps, Screenshots, Owner Acceptance):** Verifies 1:1 drag and proportional zoom, exports 13-bus screenshots in the one fixed theme, and presents the completed work for owner sign-off.

---

## 3. Chunk U3: Slim Palette (R5)

### Goal
Replace the wide 230 px palette with a slim 2-column strip (~56 px wide). Remove all tile boxes and frames. Paint icons directly from the existing symbol classes at 22 px size. Show element names only in tooltips.

### Files Expected to Touch
- `app/palette.py:80-87` (set `ICON_SIZE = 22`, pitch, padding)
- `app/palette.py:100-130` (`SymbolTile` widget styling: remove `#D8DEE4` border, use transparent background for unarmed tiles, flat highlight for hover/armed)
- `app/palette.py:145-186` (`_SymbolPreview` scaling to 22 px using the same symbol classes)
- `app/palette.py:200-242` (`PalettePanel` layout margins, spacing, and minimum width)
- `tests/test_canvas_editing.py:129-145` (update tile size assertions)
- `tests/test_palette_ux.py` (new test file for pixel grabs and hover events)

### Design in Plain Words
- **No Box Around Tiles:** Remove `border: 1px solid #D8DEE4;` and `background: #FFFFFF;` from unarmed `SymbolTile`. Set unarmed background to `transparent` and border to `none`.
- **Hover and Armed States:** When armed, show a flat subtle accent background (`#2F6FEB` with 15% opacity or `#E8F0FE`). When hovered, show a faint highlight (`#F0F4F8`). No raised 3D bevels, no sunken frames (`setFrameShape(QFrame.Shape.NoFrame)`).
- **Icons from Same Symbol Classes:** `_SymbolPreview.paintEvent` keeps calling `SYMBOLS[kind]().paint(painter, None, None)` (READ `app/palette.py:178-184`). It scales the symbol to fit the 22x22 px bounding square.
- **Size and Proportions:** `ICON_SIZE = 22`. Two columns of 22 px with 2 px spacing and 4 px panel margins need a panel width of `2 * 22 + 2 + 8 = 54 px`.
- **Tooltip Only:** No text labels. Tooltip displays the element's clean name (e.g., `Load`, `Transformer`, `Capacitor`).

### Numbered Pre-Registered Outcomes
1. **Palette Width:** `PalettePanel.width() <= 60 px` at both 1920x1080 and 1366x768 (target: 52-58 px; <= 3.2% of 1920 width, <= 4.4% of 1366 width; baseline was 230 px / 11.98%).
2. **Icon Size:** `SymbolTile` fixed size is 22 x 22 px (pitch <= 26 px; baseline was 36 x 36 px with 88 px pitch).
3. **No Unarmed Box:** Pixel grab on an unarmed tile shows 0 pixels with border colour `#D8DEE4`. Border is 100% transparent/matching panel background.
4. **All 13 Icons Visible Without Scrolling:** Vertical scroll bar range is `0` (`maximum() == 0`) at both 1920x1080 and 1366x768 window sizes (13 icons in 2 columns = 7 rows; 7 * 26 px = 182 px height, easily fitting laptops).
5. **Tool Arm and Disarm:** Clicking a tile arms it; clicking canvas or pressing `Esc` disarms it. Tooltip contains element display name.

### Tests
- **Real Event Tests:** Simulate click on `SymbolTile("load")`, verify `panel.armed == "load"`. Send `QKeyEvent(Key_Escape)` to window, verify `panel.armed is None`.
- **Pixel Grab Test (`widget.grab()`):** Grab unarmed tile image; check row 0, column 0, and corners; assert no grey border pixels (`#D8DEE4`). Grab armed tile; assert accent highlight is painted.
- **Geometry Test:** Assert `palette.width() <= 60` and `palette.verticalScrollBar().maximum() == 0` at 1366x768.

### What Would Falsify Each Outcome
- Outcome 1 is falsified if `PalettePanel.width() > 60 px`.
- Outcome 2 is falsified if tile width or height is not 22 px.
- Outcome 3 is falsified if any pixel in the unarmed tile border matches `#D8DEE4`.
- Outcome 4 is falsified if `verticalScrollBar().maximum() > 0` at 1366x768.
- Outcome 5 is falsified if `Esc` fails to clear `panel.armed`.

### Existing Tests to Adapt
- `tests/test_canvas_editing.py:132`: checks `ICON_SIZE <= 44`. Lowering to 22 passes automatically. Tile size checks `<= 44` also pass.
- `tests/test_editor_window.py:214`: checks `DOCK_WIDTH == 230`. Once palette dock is separated from properties dock, update assertion so palette dock width is `<= 60 px`.

### Risks
- At 22 px, complex symbols with thick 2.0-unit strokes could fill in. Solution: use cosmetic pens with 1.2 px minimum stroke when rendering preview.

---

## 4. Chunk U4: Panels, View Ticks, Proportions, Double-Click Properties (R6-R9, R12)

### Goal
Separate Message Log and OpenDSS Script into two distinct `QDockWidget`s, with OpenDSS Script hidden by default. Place AI Dock on the rightmost edge and the slim Elements Palette dock directly to the left of the AI Dock. Replace the docked Properties panel with an edit popup window triggered by double-clicking any element on the canvas. Free up vertical canvas height so Message Log takes ~15-18% of window height. Add complete View menu tick marks and "Reset window layout". Persist layout with `saveState()`/`restoreState()`. Convert line code count from warning to info.

### Files Expected to Touch
- `app/editor_window.py:140-155` (constants for dock proportions and default sizes)
- `app/editor_window.py:1260-1275` (View > Panels actions for all items + Reset action)
- `app/editor_window.py:1336-1350` (`_toggle_panel` handler for independent docks)
- `app/editor_window.py:1540-1675` (split bottom dock into two separate `QDockWidget`s: `self._script_dock` [hidden by default] and `self._messages_dock`; place `self._ai_dock` rightmost and `self._palette_dock` to its left; wire element double-click to open `ElementPropertiesDialog`)
- `app/editor_window.py:2125-2135` (log unused line codes as informational, not as warning)
- `app/window_settings.py:1-40` (add window state serialization via `saveState` and `restoreState`)
- `app/properties_dialog.py` (new dialog wrapping the existing `PropertyEditor` form for editing element properties on double click)
- `core/designer/importer.py:895-905` (mark unused definitions as info)
- `tests/test_editor_window.py:214-260, 355-375` (adapt dock counts, positions, and popup tests)

### Design in Plain Words
- **Separate Bottom Docks (R6, D2):**
  - Create `self._script_dock = QDockWidget("OpenDSS Script", self)` holding `self.script_view`. Starts **hidden by default** (decision D2).
  - Create `self._messages_dock = QDockWidget("Message Log", self)` holding `self._log_view`. Visible by default, height ~15-18% of window (~160-180 px at 1080p).
  - Closing or unchecking one dock never alters the other.
- **Right Docks Arrangement (D1, D6):**
  - **AI Dock:** Mounted at the rightmost position (`addDockWidget(Qt.RightDockWidgetArea, self._ai_dock)`).
  - **Elements Palette Dock:** Dedicated slim `QDockWidget` mounted directly to the left of the AI Dock (`splitDockWidget(self._ai_dock, self._palette_dock, Qt.Horizontal)` or docked adjacent). Width clamped to ~54-58 px.
- **Double-Click Properties Popup (D1):**
  - Remove the permanent docked Properties panel from the main window.
  - Connect double-click on any placed canvas symbol (`mouseDoubleClickEvent` on symbol items) to an `open_properties_dialog(node)` slot on `EditorWindow`.
  - The dialog hosts the existing `PropertyEditor` form (`app/properties.py`), allowing full inspection and edits with Save/Cancel, then updates the circuit model.
- **No Dock Tab Truncation (R9):**
  - Because Properties is no longer a dock sharing a 230 px group with the AI dock, neither dock is forced into a shared tab bar. Tab text truncation is eliminated completely by design.
- **View Menu Ticks and Reset (R7):**
  - Add checkable `QAction`s in `View > Panels`:
    1. Palette
    2. AI Assistant
    3. OpenDSS Script (unchecked by default)
    4. Message Log (checked by default)
    5. Toolbar
    6. Status Bar
  - Add action `Reset Window Layout` that restores the standard proportions and dock positions.
  - In `EditorWindow.closeEvent`, call `settings.setValue("window/state", self.saveState())`. In `_init_docks`, call `self.restoreState(settings.value("window/state"))`.
- **Information vs Warning (R12):**
  - Change `"warnings"` in importer to only include genuine errors/unsupported elements. Unused line codes are logged as `Info: 29 line codes no line uses were left out...`.

### Numbered Pre-Registered Outcomes
1. **Separate Docks:** `script_dock.close()` leaves `messages_dock.isVisible() == True`. At startup, `script_dock.isVisible() == False` and `messages_dock.isVisible() == True`.
2. **Dock Positions:** AI Dock is at the right edge; Palette Dock is adjacent to its left (between canvas and AI Dock).
3. **Double-Click Opens Properties:** Double-clicking a placed Load or Busbar symbol creates and displays `ElementPropertiesDialog` populated with that element's parameters.
4. **Bottom Panel Height:** Message Log dock height is between 15% and 18% of window height (160 to 195 px at 1920x1080; baseline was 426 px / 39.4%).
5. **Canvas Proportion:** Canvas height >= 65% of window height at 1920x1080 (>= 702 px; baseline was 562 px / 52.0%).
6. **View Actions Count:** `View > Panels` contains the 6 panel toggles + 1 `Reset Window Layout` action.
7. **Layout Persistence:** Closing a panel, destroying `EditorWindow`, and creating a new `EditorWindow` leaves that panel closed. "Reset Window Layout" restores all defaults.
8. **Clean Log:** Opening `IEEE13Nodeckt.dss` outputs 0 lines starting with `Warning: 29 line codes`.

### Tests
- **Dock Independence & Default State:** Assert `messages_dock.isVisible() is True` and `script_dock.isVisible() is False` at startup. Show script dock, then hide it; assert message dock stays visible.
- **Dock Arrangement Test:** Assert `palette_dock.geometry().right() <= ai_dock.geometry().left() + 2` when both are visible.
- **Double-Click Properties Test:** Simulate `QGraphicsSceneMouseEvent` (double-click) on a symbol item; assert `ElementPropertiesDialog` is shown with that symbol's ID.
- **Persistence Test:** Mutate dock geometry/visibility, save state, instantiate new window, verify restored state matches. Trigger reset action, verify defaults restored.
- **Log Verification:** Open 13-bus; check log contents for `Warning: 29 line codes` (must be absent).

### What Would Falsify Each Outcome
- Outcome 1: Script dock starts visible, or hiding script dock hides message dock.
- Outcome 2: Palette dock appears to the right of AI dock.
- Outcome 3: Double-clicking an element does not open a dialog.
- Outcome 4: Message Log height > 195 px or < 150 px at 1080p.
- Outcome 5: Canvas height < 65% of window height.
- Outcome 6: `View > Panels` missing panel checkboxes.
- Outcome 7: A hidden panel reopens after window restart without reset being clicked.
- Outcome 8: Any line in Message Log starts with `Warning: 29 line codes`.

### Existing Tests to Adapt
- `tests/test_editor_window.py:357` (`test_window_has_three_docks_and_they_all_start_shown`): adapt to assert separate `Palette`, `AI Assistant`, and `Message Log` docks start shown, while `OpenDSS Script` starts hidden.
- `tests/test_editor_window.py:214` (`test_the_two_right_panels_are_tabbed_and_the_same_slim_width`): replace tabbed assertions with separate AI Dock rightmost and Palette dock to its left.
- `tests/test_properties.py`: ensure tests test the properties editor logic via the dialog.

### Risks
- Floating or child dialogs in automated test environments can block test execution if modal. Solution: ensure tests use `open()` / `show()` or mock dialog execution rather than blocking `exec()`.

---

## 5. Chunk U5: Top-Down Layout, Auto-Fit, File Coordinates Option (R1, R2, R11)

### Goal
Fix top-down autolayout so the drawing flows naturally from substation source at the top down to loads at the bottom. Eliminate climbing edges. Automatically fit the diagram to the window on file open. Keep map coordinates (`IEEE13Node_BusXY.csv`) as an explicit option.

### Files Expected to Touch
- `core/designer/autolayout.py:55-115` (`assign_layers`: bus-aware two-pass layering so buses and children don't fight)
- `core/designer/autolayout.py:120-178` (`autolayout`: top-down coordinate assignment with source at top, loads below)
- `core/designer/autolayout.py:180-205` (`collisions`: verify 0 overlapping boxes)
- `app/editor_window.py:1280-1298` (`View > Layout` menu actions)
- `app/editor_window.py:2120-2130` (`open_dss` calling `_fit()` on load)
- `tests/test_autolayout.py` (new and updated layout tests)

### Design in Plain Words
- **Two-Pass Bus-Aware Hierarchy:**
  - Pass 1: Walk the electrical tree from sources down through buses. A bus's layer is strictly greater than the bus feeding it.
  - Pass 2: Branch elements (lines, transformers) sit between their two buses. Shunt elements (loads, capacitors, generators) are placed directly below their connected bus on subsequent sub-ranks.
  - Result: Every directed power edge goes downward (`target.y >= source.y`). Climbing edges drop from 23 to 0.
- **Top-Down Coordinate Mapping:**
  - `y` axis = downstream depth (source at `y = -400`, subsequent layers at increasing positive `y`).
  - `x` axis = lateral sibling spread (siblings centred under their parent bus).
- **Auto-Fit on Open (R11):**
  - When `open_dss()` completes, calculate the scene bounding rect of all placed items, add 5% margin, and call `view.fitInView(rect, Qt.AspectRatioMode.KeepAspectRatio)`.
- **File Coordinates Option (R1):**
  - `View > Layout > Tree (top-down)` (default) vs `View > Layout > From file coordinates`.
  - Selecting "From file coordinates" applies `IEEE13Node_BusXY.csv` without modifying the `.dss` file.

### Numbered Pre-Registered Outcomes
1. **Source at Top:** Source symbol `y` coordinate is the minimum `y` across all symbols in the diagram.
2. **Zero Climbing Edges:** In top-down tree mode, 0 of 41 edges have `target.y < source.y - 1.0` (down from 23 climbing edges; 100% downward or horizontal flow).
3. **Zero Collisions:** `collisions(circuit)` returns `0` overlapping pairs.
4. **Legible Zoom After Fit:** Zoom factor after auto-fit on 1920x1080 (with U4 canvas height >= 700 px) is >= 42% (circuit bounding box fills >= 60% of canvas height).
5. **Legible Text Size:** Bus name text bounding box on screen after Fit is at least 38 x 8 px (readable without manual zoom-in; baseline was 32.6 x 5.7 px).
6. **File Coordinates Intact:** Toggling to "From file coordinates" reproduces the BusXY positions exactly; `.dss` file on disk remains completely unmodified.

### Tests
- **Edge Direction Test:** Iterate over all edges in laid-out 13-bus; assert `target.position.y >= source.position.y` for all downward branches.
- **Collision Test:** Run `collisions(laid_out_circuit)`; assert `len(collisions) == 0`.
- **Fit Zoom Test:** Open 13-bus in 1920x1080 window; assert `view.transform().m11() >= 0.42`.
- **File Integrity Test:** Check SHA256 of `circuits/13Bus/IEEE13Nodeckt.dss` before and after layout changes; assert identical hash.

### What Would Falsify Each Outcome
- Outcome 1: Any bus or load has a `y` coordinate smaller than the source.
- Outcome 2: Any edge has child `y` significantly above parent `y`.
- Outcome 3: `collisions()` returns one or more overlapping pairs.
- Outcome 4: Post-fit scale is < 0.42 on a 1920x1080 window.
- Outcome 5: Bus name height on screen is < 7 px.
- Outcome 6: SHA256 hash of `IEEE13Nodeckt.dss` changes.

### Existing Tests to Adapt
- Tests in `tests/test_editor_window.py` that check specific hard-coded node coordinates will need their expected positions updated to the new top-down coordinates.

### Risks
- Wide feeders with many parallel branches could become excessively wide horizontally. Solution: clamp horizontal pitch and wrap secondary feeders if width exceeds aspect ratio bounds.

---

## 6. Chunk U6: Colours, Grid, Level of Detail, Labels (R2-R4)

### Goal
Define the ONE fixed normal (light) colour set in `app/colors.py`. Replace distracting solid grid lines with faint dots. Introduce cosmetic pens and Level of Detail (LOD) so symbols and wires remain crisp and legible at any zoom level. There is no theme switch.

### Files Expected to Touch
- `app/colors.py` (new module: the one fixed colour set - canvas, grid, circuit, selection, panels, text)
- `app/editor_window.py:1360-1485` (import the colours from `app/colors.py` and apply them to the window stylesheet)
- `app/scene.py:115-135` (background brush, dot pen definitions)
- `app/scene.py:372-406` (`drawBackground`: draw faint dots instead of lines)
- `app/symbols.py:45-90` (cosmetic stroke pens with minimum 1.2 px width; LOD text culling)
- `app/items_edge.py:120-140` (cosmetic wire pens)
- `tests/test_theme_and_grid.py` (new pixel grab tests for colours and grid)

### Design in Plain Words
- **One Fixed Light Colour Set (R3, R14):**
  - Canvas background: `#FFFFFF` (decision D3).
  - Grid dots: faint grey (minor `#E5E5E5`, major `#CCCCCC`).
  - Circuit symbols and wires: dark and high contrast (`#22303C`).
  - Panels/Docks: white or very light grey, dark text (`#1F1F1F`), light borders.
  - Selection: a bright accent colour (`#2F6FEB` electric blue or `#FFD700` gold).
  - All of these live in `app/colors.py`. Nothing else hard-codes a colour. No `View > Theme` menu, no dark palette, no saved theme setting.
- **Faint Dot Grid (R3):**
  - In `CircuitScene.drawBackground`, replace `painter.drawLine` with `painter.drawPoints`.
  - Dots are spaced every `GRID_SPACING = 10` units.
  - Minor dots: `#E5E5E5`. Major dots (every 50 units): `#CCCCCC`.
  - Contrast rule: the grid is MUCH weaker than the circuit lines, so grid and circuit can never be mixed up.
- **Cosmetic Pens (R4):**
  - Set `pen.setCosmetic(True)` on symbol outlines and wire items.
  - A cosmetic pen maintains a constant screen pixel thickness (e.g., 1.5 to 2.0 px) regardless of zoom scale, preventing lines from becoming invisible hairpins at low zoom.
- **Level of Detail (LOD) (R4):**
  - In `paint()` methods for symbols, labels, and text: if `painter.transform().m11() < 0.30`, suppress tiny secondary text (like ratings, phases) and render clean simplified glyphs.

### Numbered Pre-Registered Outcomes
1. **One Fixed Light Look:** `scene.backgroundBrush().color().name().lower() == "#ffffff"`. The canvas is light and there is no way to change it.
2. **Grid is Dots, Not Lines:** Pixel grab of a 100x100 empty canvas region shows isolated single-pixel dots; no continuous row or column of line pixels.
3. **Grid Much Weaker Than Circuit:** In pixel grab, the grid dots are faint and the circuit wires are dark, so the two can never be confused.
4. **Cosmetic Wire Width:** At 15% zoom, wire screen width is >= 1.2 px (measured via pixel grab across a wire; baseline was 0.36 px / washed out).
5. **No Theme Anywhere:** The `View` menu has no theme item and no theme setting is saved between runs.

### Tests
- **Pixel Test (Grid Dots):** Grab 50x50 canvas pixels. Count non-background pixels. Dots produce discrete points (count <= 25), whereas lines would produce continuous strokes (count >= 100).
- **Pixel Test (Grid vs Circuit):** Grab background pixel, grid dot pixel, and wire pixel; assert the wire is clearly darker than the dots, so grid and circuit are never mixed up.
- **No Theme Test:** Assert the `View` menu has no theme item and that no theme setting is written to the saved settings.

### What Would Falsify Each Outcome
- Outcome 1: Window does not start with a light, fixed background.
- Outcome 2: Continuous horizontal or vertical lines are found in canvas grab.
- Outcome 3: Grid dots are as strong as, or stronger than, the circuit lines.
- Outcome 4: Wire width on screen falls below 1.0 px at low zoom.
- Outcome 5: A theme menu item or a saved theme setting exists anywhere.

### Existing Tests to Adapt
- Tests asserting `QColor("#FFFFFF")` or `QColor(0xFF, 0xFF, 0xFF)` on canvas background or dock styles must be pointed at the one fixed colour set in `app/colors.py`.

### Risks
- `drawPoints` in a tight loop across a huge scene rect could be slow. Solution: compute visible viewport bounds and only draw dots inside the visible viewport rectangle.

---

## 7. Chunk U7: Navigation Gaps and Acceptance (R10, R13)

### Goal
Verify and polish all navigation behaviors (proportional zoom, touchpad 1:1 pan, circuit boundary clamp). Export high-resolution screenshots of the 13-bus in the one fixed theme. Compile the final acceptance report for owner sign-off.

### Files Expected to Touch
- `app/editor_window.py:650-700` (fine-tune wheel and touchpad gesture response)
- `tools/export_ux_screenshots.py` (script to generate clean screenshots in the one fixed theme)
- `docs/investigations/img/` (save verified PNG screenshots)
- `tests/test_editor_window.py:540-800` (expand navigation tests)

### Design in Plain Words
- **Proportional Wheel Zoom:** Zoom factor per 120-unit wheel step remains exactly 1.15x. Trackpad smooth scrolls use exponential scaling (`1.15 ** (delta / 120)`), verified with zero cursor drift.
- **1:1 Canvas Pan:** Bare canvas dragging with left mouse button or middle click moves the canvas exactly 1.0 screen pixel per 1.0 pixel of mouse movement.
- **Circuit Clamp:** Viewport panning clamps before the circuit can ever be lost off screen (at least 20% of the circuit stays within view).
- **Zoom Shortcut Actions:** `Home` / `Ctrl+0` (Fit to Window), `Ctrl+1` (100%), Center on Circuit, and Zoom to Selection all verified.
- **Visual Artifacts:** Run screenshot export on the 13-bus diagram in the one fixed theme at 1920x1080 and 1366x768.

### Numbered Pre-Registered Outcomes
1. **Cursor Drift:** Mouse wheel zoom around point (x, y) keeps point under cursor within <= 0.5 px drift.
2. **Pan Ratio:** A 50 px mouse drag moves canvas scroll by exactly 50 px (ratio 1.000 +- 0.001).
3. **No Lost Circuit:** Circuit cannot be panned beyond view bounds; overlap check is never empty after 100 rapid pan events.
4. **All 4 Navigation Shortcuts Operational:** Real `QTest.keyClick` triggers Fit, 100%, Center, and Selection zooms.
5. **Screenshots Exported:** 2 clean PNG screenshots saved to `docs/investigations/img/` (1920x1080 and 1366x768, in the one fixed theme).

### Tests
- **Drift Test:** Send wheel event at specific scene point; map point to view coordinates before and after; assert delta <= 0.5 px.
- **Pan Test:** Simulate mouse press, move by 50 px, release; assert viewport offset changed by 50 px.
- **Offscreen Clamp Test:** Loop 100 extreme pans in each direction; assert `_content_visible_enough()` returns True.
- **Screenshot Verification:** Check that output PNG files exist, have non-zero size, and have correct dimensions.

### What Would Falsify Each Outcome
- Outcome 1: Drift > 0.5 px after wheel zoom.
- Outcome 2: Dragging moves canvas by anything other than 1:1 screen pixels.
- Outcome 3: Panning leaves canvas completely empty.
- Outcome 4: Any navigation keyboard shortcut fails to fire its handler.
- Outcome 5: Screenshot files are missing or blank.

### Existing Tests to Adapt
- None; builds on existing passing tests from `test_editor_window.py:540-800`.

### Risks
- Font rendering on headless Linux/Windows CI environments can produce blank glyphs. Solution: test on real Windows display environment for the final screenshot artifact.

---

## 8. Requirements-to-Test Mapping Table

Every owner requirement (R1 through R14) maps directly to concrete tests that will prove it:

| Requirement | Description | Target Chunk | Proving Test Function / Verification Method |
|---|---|---|---|
| **R1** | Top-to-bottom layout default; file coords option; .dss untouched | U5 | `test_autolayout_direction_top_to_bottom`, `test_autolayout_source_at_top`, `test_dss_file_hash_unchanged` |
| **R2** | Legible after Fit (bus names, symbols, details readable) | U4, U5 | `test_fit_zoom_exceeds_threshold`, `test_bus_name_label_screen_size_after_fit` |
| **R3** | One fixed normal (light) theme, no option to change it; faint dot grid much weaker than the circuit; dark thick cosmetic circuit lines; bright selection | U6 | test: the View menu has no theme item and no theme setting is saved; `test_grid_drawn_as_dots_not_lines`, `test_grid_weaker_than_circuit`, `test_one_fixed_light_canvas` |
| **R4** | Cosmetic pens, simplified symbols, LOD when zoomed out | U6 | `test_cosmetic_pens_prevent_subpixel_collapse`, `test_lod_suppresses_subtext_at_low_zoom` |
| **R5** | ETAP slim palette (2 cols, 18-22 px, no tile box, tooltip only, Esc disarm) | U3 | `test_palette_width_slim`, `test_tile_size_22px`, `test_unarmed_tile_has_no_box_border`, `test_esc_disarms` |
| **R6** | Message Log & OpenDSS Script are 2 separate docks (Script hidden by default) | U4 | `test_script_and_message_docks_are_separate`, `test_script_dock_hidden_by_default`, `test_closing_script_leaves_log_open` |
| **R7** | View ticks for all panel items + Reset layout; layout remembered | U4 | `test_view_menu_has_all_panel_actions`, `test_reset_window_layout`, `test_save_and_restore_dock_state` |
| **R8** | Proportions: canvas >= 65%, palette <= 6%, log 15-18%, 1 toolbar row | U3, U4 | `test_window_proportions_at_1080p`, `test_toolbar_is_single_row` |
| **R9** | Double-click properties popup; AI rightmost, Palette to its left (no dock tab cutoff) | U4 | `test_double_click_opens_properties_dialog`, `test_dock_arrangement_ai_rightmost_palette_left` |
| **R10** | Navigation: proportional zoom, 1:1 pan, circuit cannot be lost | U7 | `test_wheel_zoom_proportional_and_drift_free`, `test_drag_pan_1_to_1`, `test_circuit_cannot_be_panned_offscreen` |
| **R11** | Opening circuit fits it automatically | U5 | `test_open_circuit_triggers_fit` |
| **R12** | Information is not shown as warning (unused line codes) | U4 | `test_unused_line_codes_logged_as_info_not_warning` |
| **R13** | Visual judging by owner; screenshots saved; marked UNVERIFIED until approved | U7 | `test_export_screenshots_exist`, owner sign-off in verification log |
| **R14** | Exactly one colour set in one module `app/colors.py`; no theme switch, no dark palette, no theme setting | U6 | test: the View menu has no theme item and no theme setting is saved; `test_single_colour_module_exists` |

---
