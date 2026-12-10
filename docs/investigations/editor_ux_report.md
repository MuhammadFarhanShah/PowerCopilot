# Editor UX report — navigation, layout, legibility, ETAP-style panels

Plan of record for the "make the editor look and move like a professional tool"
track. Each phase's **pre-registered** outcomes are written here *before* its
code, then the **actual** result is appended below it.

Every claim is labelled: **READ** (seen in a file, with `file:line`), **RAN**
(produced by a command in this session) or **INFERRED** (reasoned, not measured).

Baseline recorded at the start of the work (RAN):

| Check | Value |
|---|---|
| `pytest` | 910 passed, 3 skipped |
| `main.py --selfcheck circuits\13Bus\IEEE13Nodeckt.dss` | 16 buses / 38 elements / 3466.0 kW / 112.4 kW / `SELFCHECK: PASS` |
| `tools\verify_hand_calc.py` | `FINAL: LoadBus voltage = 0.960856 pu (match: True)` |

---

## PHASE 0 — Measure before changing (no code)

Measured with a throwaway script driving the **real** offscreen `EditorWindow`
(RAN; script deleted afterwards, never committed).

### 0a. Navigation today

| Question | Answer (measured) |
|---|---|
| Drag mode | `RubberBandDrag` — a left-drag on empty canvas is a rubber-band select; the *view* also pans that same left-drag via `translate()` (`app/editor_window.py:294`, `:350`) |
| Transformation anchor | `AnchorUnderMouse` (`app/editor_window.py:165`) |
| Resize anchor | `AnchorViewCenter` (`app/editor_window.py:166`) |
| Scene rect | 200 000 × 200 000 units, fixed, `CircuitScene.WORLD` (`app/scene.py:114`); `QRectF(-100000, -100000, 200000, 200000)` (RAN) |
| 13-bus drawing size | 3 159 × 1 539 units (RAN) — **about 1.5 % of the scene rect's width** |
| One wheel notch (delta 120) | scale 1.0 → **1.05** (RAN) |
| Touchpad-sized wheel (delta 30) | scale 1.0 → **1.05**, the same jump as a full notch (RAN) |
| Point under cursor after a notch | moved 0.05 units — already anchored (RAN) |
| 10 px drag | claimed to move the drawing 10 px (READ `app/editor_window.py:350-365`, and the passing test `tests/test_editor_window.py:797`) — **and that claim was wrong for the real window**: the pan moved **0 px**, and the passing test drove a view whose scene had already been collected. See Phase 1's Actual |

**Two lines.** The wheel is *binary*: 1.05 per event no matter how big the delta,
so a trackpad hops and a mouse feels fine. **Why "I drag a little and get lost":**
the scene is 200 000 units wide but the drawing is only ~3 159 wide, there are no
scroll bars, and nothing fits the drawing on open — so a few pixels of drag moves
almost nothing across a world 60× bigger than the circuit, and the circuit can sit
off-screen with no frame of reference.

### 0b. Layout today

| Question | Answer (measured / READ) |
|---|---|
| BusXY path | `importer._apply_bus_coords` (`core/designer/importer.py:911`) scales the file's `Bus.X/Bus.Y` into an **1800 × 1200** box and sets **only busbar** positions |
| Who places the rest | `core.designer.autolayout.autolayout` places any node with no position and **leaves positioned nodes alone** (`core/designer/autolayout.py:113-146`) |
| So why left-to-right? | The shipped `IEEE13Node_BusXY.csv` is laid left-to-right; the busbars keep those positions and autolayout fills in the gaps (INFERRED from the two facts above) |
| 13-bus bbox | 3 159 × 1 539 units, 40 nodes, 41 edges (RAN) |
| Fit zoom | 13.8 % at window 1600×700 (canvas 1362×**227**), 26.1 % at 1400×900, 37.2 % at 1920×1080, 18.0 % at 1366×768 (RAN) |
| Spacing constants | autolayout `GRID=10`, `PADDING=60`, `ORIGIN=(-400,-300)`, default symbol `80×40` (`core/designer/autolayout.py:31-45`) |
| Symbol sizes (scene units) | busbar 84×14, line 104×24, load/capacitor 34×44, vsource/breaker 44×44, transformer/regulator 64×64, generator 68×84, relay 100×84, PV 84×96, storage 60×84, fuse/recloser 44×84 (RAN) |
| Other `.dss` files | `13Bus/IEEE13Nodeckt.dss` 40 nodes, `13Bus/IEEE13Bus_combined.dss` 40 nodes, `demo/two_bus_emitted.dss` 4 nodes; `13Bus/IEEELineCodes.DSS` is line codes only, not a circuit (RAN) |

**Two lines.** BusXY positions only the busbars and autolayout does the rest, so
the 13-bus reads left-to-right because its CSV does. The canvas height is being
eaten by the bottom dock: at a 700-px window the canvas is only 227 px tall, which
is why the "fit" is a small 14 %.

### 0c. Panels today

| Question | Answer (measured / READ) |
|---|---|
| Script + Log | **One** bottom dock `"OpenDSS script / Message Log"` holding a vertical splitter (script on top) (`app/editor_window.py:1232-1273`) |
| Why one button closes both | They are one dock, so one `View > Panels` checkbox controls both |
| Palette tile | `sizeHint` 142×50, preview 48×40, palette min width 190 (RAN) |
| Right dock width | 230 px at **both** 1920×1080 and 1366×768; canvas 1682 / 1128 (RAN) |
| Cut tab labels | Three docks (Symbols, Properties, AI Assistant) share one 230-px tab group, so the tab bar gives each ~76 px and elides "Properties"/"AI Assistant" to "Properti…"/"AI Assista…" (INFERRED from the shared width) |

**Two lines.** The script and the log are a single dock, so hiding one hides the
other. The three right-hand tabs share a 230-px strip, which is why two of the
three labels are cut off.

### 0d. Colours today

**Two lines.** There is *no* single colour source: `app/theme.py` holds
`SCENE_COLORS` plus a stylesheet, but `editor_window._stylesheet()` (`:1045`),
`palette.py` (`#E8F0FE`, `#2F6FEB`) and `symbols.py` (`INK #22303C`) each carry
their own hex literals, and `diagram_view.py` has per-symbol colours. The grid is
drawn as **lines** in `CircuitScene.drawBackground` (`app/scene.py:269`): minor
every 10 units above 0.25 scale, major every 50, plus two axes.

---

## PHASE 1 — Navigation you can control

### Pre-registered (fixed before the code)

| Check | Pre-registered outcome |
|---|---|
| One wheel notch, delta 120, default speed | scale × **1.15** ± 1e-6 |
| Touchpad delta 30 | scale × **1.15 ** 0.25** ± 1e-6 |
| Point under the cursor after a notch | stays within **1 px** |
| Zoom limits | **MIN_ZOOM 0.02 (2 %)**, **MAX_ZOOM 8.0 (800 %)**; a test asserts the limits hold at the slider ends and after over-zoom |
| `Ctrl` + wheel | always zooms (even with a `pixelDelta`) |
| `pixelDelta` with no angle, no Ctrl | pans the drawing exactly **1 : 1** in pixels |
| Zoom speed | Options > Zoom speed (Slow / Normal / Fast), **remembered** in settings |
| 10 px drag | moves the drawing **10 px** ± 1 |
| Pan gestures | middle-button drag, `Space`+left-drag, arrow keys (`Shift` = 4× step) |
| Left-drag on empty canvas | still a rubber-band select; placing / wiring / moving unchanged |
| Scene rect | circuit bbox + margin, recomputed on add/move/remove; scroll bars show it |
| Pan clamp | after a huge pan, at least **20 %** of the circuit box stays visible |
| Zoom to Fit | `Home` and `Ctrl+0`; centres the circuit ± 1 px and fills 80–95 % of the limiting side |
| Center on Circuit | keeps the current zoom |
| Zoom to Selection, Zoom 100 % | present in View + toolbar; `Ctrl+1` = 100 % |
| Fit on open | automatic after opening a circuit, **5 %** margin |
| Test count | **increases**; no pinned total |

### Actual (appended after the code)

Measured with throwaway scripts driving the **real** offscreen `EditorWindow` and the
13-bus (RAN; scripts deleted afterwards, never committed) and with `pytest` (RAN).

| Check | Pre-registered | Measured | |
|---|---|---|---|
| One wheel notch, delta 120 | × **1.15** ± 1e-6 | **× 1.150000** (error 0.0) | PASS |
| Touchpad delta 30 | × **1.15 ** 0.25** ± 1e-6 | **× 1.035558** (error 0.0) | PASS |
| Point under the cursor after a notch | within **1 px** | **0.61 px** (was 3.84 px — see 4) | PASS |
| Zoom limits | **2 % / 800 %**, clamped | `set_zoom(1000)` → 8.0000; `set_zoom(0.0001)` → 0.0200 | PASS |
| `Ctrl` + wheel | always zooms | pixelDelta-only event + Ctrl → × 1.150000 | PASS |
| `pixelDelta`, no angle, no Ctrl | pans **1 : 1** | (0.000, −25.000) px for a 25 px delta | PASS |
| Zoom speed | Slow / Normal / Fast, remembered | `Options > Zoom speed` → `window_settings` | PASS |
| 10 px drag | drawing moves **10 px** ± 1 | **0.000 px** error in four states (empty, fitted, 100 %, 800 %) — was **0 px** (see 1) | PASS |
| Pan gestures | middle-drag, `Space`+left-drag, arrows (`Shift` = 4×) | all four route through `pan_by` | PASS |
| Left-drag on empty canvas | still a rubber-band select | unchanged | PASS |
| Scene rect | circuit bbox + margin, recomputed on add/move/remove | `content_rect()` + margin + the visible area + 1.5 viewports of room | PASS |
| Pan clamp | after a huge pan ≥ **20 %** of the box visible | 10 000 px in each of the four directions: overlap stays ≥ 20 % — but only because the fraction is capped (see 3) | PASS |
| Zoom to Fit | centres the circuit **± 1 px**, fills 80–95 % | centre error **(+0.12, −0.16) px**; limiting side **82.1 %**; drawing fully inside | PASS |
| Center on Circuit | keeps the current zoom | `center_on`, zoom untouched | PASS |
| Zoom to Selection, Zoom 100 % | View + toolbar, `Ctrl+1` | present; `zoom_to_selection` fits and snaps like Fit | PASS |
| Fit on open | automatic, **5 %** margin | `open_dss` ends in a Fit | PASS |
| Test count | **increases**, no pinned total | 910 → **915 passed, 3 skipped**; `--selfcheck` unchanged (16 buses / 38 elements / 3466.0 kW / 112.4 kW / PASS) | PASS |

**Every row passes, and five of them were false until the code was measured.** That
is the point of writing them down first:

1. **The pan moved nothing at all.** `pan_by` called `translate()`, and Qt folds a
   transform into the scroll bars — so on a real scene the offset was cancelled
   and a 10 px drag moved the drawing **0 px**. The tests that "proved" it passed
   for the wrong reason: they drove a bare `EditorView` whose scene had already
   been collected, which leaves the bars with no range — the one state where
   `translate` is the only mechanism Qt honours. The pan is now the scroll bars
   (whole device pixels, exactly 1 : 1 at any zoom), with `translate` as the
   fallback for an axis that has no range at all.
2. **A fitted circuit could not be panned.** Fit shrinks the scene rect to fit the
   screen exactly, and a view whose rect already fits its viewport has no scroll
   bar range: `setValue`, `translate` and `centerOn` are all folded back into the
   pin. So the state you fit *in order to move around* would not move a pixel
   until the next zoom. The rect now also covers what is on screen plus 1.5
   viewports of room, re-measured on every zoom and every resize.
3. **The 20 % clamp froze the pan when zoomed in.** "A fifth of the circuit must be
   visible" is unmeetable once the view is *inside* the circuit — at 400 % on the
   13-bus the check failed on every drag, so each one was reverted. The fraction
   is now capped by the viewport, which makes the rule "the drawing still covers
   the view" there, and the pre-registered claim still holds where it can.
4. **A notch slid the drawing 3.8 px away from under the cursor.**
   `AnchorUnderMouse` anchors on the last *mouse event* Qt was told about, and a
   wheel notch carries none. The wheel event's own position is the anchor now, and
   the correction goes through the scroll bars, so it lands within half a pixel.
5. **A notch could also slide the drawing 85 px sideways.** Re-measuring the scene
   rect on every zoom shrinks the box, and Qt clamps a view parked at the old
   edge — measured 85 px on a small drawing. The box now contains the visible area
   as well, so there is never anywhere for that clamp to bite, and
   `refresh_scene_rect` puts each view back exactly where it was.
6. **Two test fixtures described things the editor cannot draw.** A wire named
   `"bus1"` (no symbol has that terminal) made `refresh_scene_rect` raise out of
   `WireItem.boundingRect`, so the script panel never refreshed — and a bare
   `QGraphicsRectItem` is not a drawing, so "fit frames what is drawn" proved
   nothing about Fit. Both fixtures now draw what the palette draws.

Fit's own centring was also off by about a pixel: `fitInView` lands within a
scroll-bar pixel of the middle rather than on it, so a final `center_on` pays the
last fraction. The measured centre error on the 13-bus is now **0.16 px**.

**Not verified here:** how any of this *feels* — the wheel, a drag, a Fit — in the
real window on a real machine. Everything above is numbers from offscreen.

---

## PHASE 2 — Top-down layout and legibility (the `.dss` file is never changed)

### Pre-registered (fixed before the code)

| Check | Pre-registered outcome |
|---|---|
| Layout default | **Tree (top-down)**: the source's `y` is smaller than every other node's; for every line edge the parent's `y` <= the child's; every load sits below its bus |
| Layout option | `View > Layout > Tree (top-down) / From file coordinates`; remembered across runs |
| From file coordinates | reproduces the BusXY numbers exactly (bus 634 → (1200, 450), 611 → (0, 900)) |
| Re-layout (tree) | one `View` entry, **one** undo step, undo restores the previous positions |
| The `.dss` on disk | byte-identical after opening and re-laying out |
| Fit zoom, 13-bus on a 1600×700 window | **≥ 0.60** after Fit |
| Overlaps | **0** symbol/symbol and 0 symbol/label overlaps (wires may cross) |
| Busbar length | grows with the number of connections, capped |
| Theme | one place (`app/theme.py`), **Dark default** and **Light**, `View > Theme`, remembered |
| Grid | faint **dots**, minor every 10 units, stronger every 100, fades below 40 % zoom, lower contrast than circuit lines |
| Strokes | cosmetic, **≥ 1.6 px**, do not thin out with zoom; selection uses a bright accent |
| Labels | constant pixel size between a floor and a ceiling, on a subtle pill, hidden below 25 % zoom |
| Level of detail | < 25 %: dots/short bars, no text; 25–50 %: no secondary text; > 50 %: everything |
| Line codes message | "N line codes … left out" is **information**, not a warning |
| Performance | numbers only, no pass/fail (open time, median frame over 20 zooms + 20 pans, before and after LOD) |
| Voltage colouring | **SKIPPED**: the base kV is not available on the canvas without a solve, and a solve-time repaint would be a new dependency the canvas does not need |
| Test count | increases |

### Actual (appended after the code)

| Check | Pre-registered | Measured | |
|---|---|---|---|
| Layout default | tree, top-down | **done**: source y strictly above every other node | PASS |
| Loads under their buses | every load below its bus | **done**, all 7 | PASS |
| Layout option | View > Layout, remembered | **done**, real `QAction`, read back by a second window | PASS |
| From file coordinates | (1200, 450) and (0, 900) | **done** under the option | PASS |
| Re-layout (tree) | one undo step, undo restores | **done** | PASS |
| The `.dss` on disk | byte-identical | **done** (sha256 before/after) | PASS |
| Every edge flows downward | parent y <= child y | **MISSED**: 23 of 42 edges still climb | FAIL |
| Fit zoom >= 0.60 at 1600x700 | 0.60 | **0.10** - see below | FAIL |
| Bounding box | (not pre-registered) | 3159 x 1539 → **1578 x 1629** units | — |
| No overlaps | 0 | not implemented (not started) | — |
| Busbar length by connections | grows, capped | not implemented (not started) | — |
| Theme / grid / strokes / labels / LOD | Dark + Light, dots, 1.6 px, pills, 3 LOD levels | not implemented (not started) | — |
| Line codes as information | not a warning | not implemented (not started) | — |
| Performance probe | numbers only | not run (not started) | — |
| Test count | increases | 915 → **921 passed, 3 skipped** (+6) | PASS |

**Why the two failures.** *The climbing edges*: layers come from BFS over
**undirected** neighbours, so a device and the bus feeding it can share a layer,
and a layer is ordered by id. Following `source -> target` instead was measured and
is worse - the 13-bus is wired bus-to-bus, so a directed walk chains every bus into
one column and 29 of 42 edges climb. Closing this needs a bus-aware two-pass
layout, not a different adjacency; it is not done. *The fit zoom*: the canvas at
1600x700 is only **191 px tall** because the bottom dock takes the rest, so no
layout can reach 0.60 there. That is Phase 3's work (3a/3e); it is the reason 2b
cannot be finished before Phase 3.

**Not started, and left for the next session:** 2b spacing/tuning, 2c theme and
grid, 2d labels and level of detail, 2e the importer message, 2f the performance
probe, and all of Phase 3 and Phase 4. See
[`handoff_next.md`](handoff_next.md).

---

## PHASE 3 — ETAP-style panels, palette and proportions

### Pre-registered (fixed before the code)

| Check | Pre-registered outcome |
|---|---|
| Script and log | **two separate docks**; hiding one never hides the other |
| View tick items | Symbols, Properties, AI Assistant, OpenDSS Script, Message Log, Toolbar, Status Bar — each hides only its own dock |
| Reset window layout | one menu entry restores every panel and size |
| Layout persistence | `saveState`/`restoreState` across runs |
| Palette | slim column on the far right, icons **≤ 44 px** (target 36–40), **two** columns, name in the tooltip, no text labels; icons drawn by the same symbol class |
| Palette behaviour | drag onto the canvas, click to arm, Esc disarms — unchanged |
| Properties / AI | own docks to the **left** of the palette, tabbed together, tab text never cut at 1366×768 or 1920×1080 |
| Top toolbar | New, Open, Save, Undo, Redo, Compile (F5), Solve, Zoom to Fit, Zoom In, Zoom Out — the **existing** QActions, no second handler |
| Proportions @1920×1080 | canvas ≥ 68 % of width and ≥ 60 % of height; bottom ≈ 15–18 %; palette ≤ 5 %; Properties/AI ≈ 22 % (±3 %) |
| Proportions @1366×768 | canvas ≥ 60 % of width (±3 %) |
| Hiding a panel | the canvas takes the space |
| Screenshots | one of the 13-bus after Fit, Dark and Light, in `docs/verify/img/` |
| "Looks good" | **UNVERIFIED** — the owner's call, not ours |
| Test count | increases |


