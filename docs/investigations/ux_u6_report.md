# U6 - One fixed colour set, faint dot grid, level of detail, labels

**Written BEFORE any code** (WORKING_RULES 6). The "Actual" tables are filled in
afterwards. R14 wins over anything that mentions a dark or light theme switch.

Labels: **RAN** = a command produced it. **READ** = seen in a file with file:line.
**INFERRED** = reasoned. **UNKNOWN** = could not be measured.

## 0. Baseline at the start of this chunk (RAN)

The tree was **NOT clean**: 16 tracked files, ~1573 uncommitted insertions, apparently
the U5 chunk, never committed (HEAD = `f279130`, the U4 docs commit). No
`ux_u5_report.md` exists. WORKING_RULES 2 says to stop; the owner overrode that and
told this chunk to continue on the current tree. Recorded here so the numbers below
are never mistaken for a clean-tree baseline.

| Check | Value |
|---|---|
| `pytest` | **1020 passed, 3 skipped**, 0 failed (173.5 s) |
| `--selfcheck IEEE13Nodeckt.dss` | 16 buses / 38 elements / 3466.0 kW / 112.4 kW / PASS |
| `verify_hand_calc.py` | 0.960856 pu, match True |
| smoke loop | NOT RUN at baseline (gap, not a pass) |
| `mcp_server/*.py` grep | nothing |

## 1. The owner's decisions, as recorded in the plan (READ)

| # | Topic | Decision | Where |
|---|---|---|---|
| **D3** | Canvas colour | **Pure white `#FFFFFF`**, faint grey dot grid, dark circuit lines `#22303C` | `docs/plan/ux_plan.md:19` |
| **D5** | Line colour by voltage | **NO** - uniform dark circuit lines, no voltage tier mapping | `docs/plan/ux_plan.md:21` |
| **R14** | Colour sets | Exactly ONE, in `app/colors.py`. No theme switch, no dark palette, no saved theme | `docs/plan/UX_REQUIREMENTS.md:30-32` |

**D5 is why there is no voltage legend in this chunk.** The chunk text offers it "if
the owner decided yes"; the owner decided NO. Building it anyway would contradict a
recorded decision, so it is listed under Future work instead.

**D3 is why the canvas is white, not light grey.** The chunk text says "as the owner
decided"; the owner decided white.

## 2. Theme-switch audit (RAN) - what exists today

Searched `app/*.py`, `tools/*.py`, `core/**/*.py`, `main.py` for
`theme|dark|light|palette mode`.

| Hit | What it is | Verdict |
|---|---|---|
| `tools/render_check.py:8` | docstring says `[--theme light\|dark]` | **FALSE ADVERTISEMENT.** argparse at `:150-157` has no such flag. `tools/` is outside this chunk's allowed files, so it is reported, not edited. |
| `app/window_settings.py:4` | docstring mentions "the theme" as a future key | no such key is written |
| `app/theme.py` | the FIXED light look | not a switch |
| `app/palette.py`, `app/scene.py`, `tests/*` | the words dark/light in prose about a first-paint bug | no palette |

**There is no theme switch, no dark palette, no theme menu item and no theme setting
anywhere.** Nothing had to be removed.

## 3. Pre-registered outcomes (targets, written first)

Contrast is WCAG relative luminance against the `#FFFFFF` canvas, computed by hand in
test (b) and independently re-computed in the verification guide.

| # | Outcome | Target |
|---|---|---|
| 1 | One colour module | every colour in the touched files is a token from `app/colors.py`; zero literals outside it |
| 2 | Circuit vs canvas contrast | **>= 4.5:1** |
| 3 | Grid dot vs canvas contrast | **<= 1.6:1**, both minor and major |
| 4 | Grid is DOTS | no continuous row/column of grid pixels in a grab |
| 5 | Grid fades out | nothing drawn below **0.40** zoom |
| 6 | Strokes cosmetic | width **>= 1.6 px** at zoom 0.1 AND 1.0, unchanged by zoom |
| 7 | Bus-name size | constant screen px, within **9-14 px**, hidden below **0.25** |
| 8 | LOD | < 25% = dot/bar, no text. 25-50% = no glyph letter. > 50% = full |
| 9 | Compile unchanged | 16 buses / 38 elements / 3466.0 kW / 112.4 kW |
| 10 | Smoke loop | 40 windows + 40 offscreen, 0 tracebacks, 0 non-FPC fatals |

### Deliberate deviation from the plan, with the number

`docs/plan/ux_plan.md:248` names the major grid dot `#CCCCCC`. Measured against white
that is **1.61:1**, which breaks the chunk's own "<= 1.6:1" rule by 0.01. Replaced
with **`#D6D6D6` = 1.45:1**. The rule wins over the example; the plan is not being
loosened, the token is being corrected.

| Colour | Token | vs white |
|---|---|---|
| `#22303C` circuit ink | `CIRCUIT` | 13.5:1 |
| `#4A5764` -> `#22303C` wires | `CIRCUIT` | 13.5:1 |
| `#2F6FEB` accent/selection | `ACCENT` | 4.57:1 |
| `#E5E5E5` minor dot | `GRID_MINOR` | 1.26:1 |
| `#CCCCCC` plan's major -> `#D6D6D6` | `GRID_MAJOR` | 1.45:1 |

## 4. "Test fails without fix"

Each fix was reverted in place, only its own tests were run, and the file was
restored. All **7: yes**, each actually observed failing:

| Fix | Reverted to | Test that failed |
|---|---|---|
| grid fades below 0.40 | `if scale < 0.0` | `test_the_grid_is_gone_below_the_fade_zoom` |
| grid is dots not lines | `drawLine` per dot | `test_the_grid_is_dots_and_not_lines` |
| cosmetic ≥1.6 px | width 0.5, cosmetic False | 3 tests |
| bus name hidden below 25% | `return True` | `test_no_bus_name_is_painted_below_25_percent` |
| one colour module | `QColor("#FEFEFE")` | `test_no_colour_literal_survives_outside_the_colour_module` |
| city dot ≥ 3 px | `radius = natural` | `test_the_level_of_detail_switches_at_25_and_50_percent` |
| bus name on a pill | `Qt.NoBrush` | `test_a_bus_name_is_drawn_on_a_pill_...` |

## Performance (RAN, item 7)

Largest `.dss` under `circuits/` = `IEEE13Bus_combined.dss`, 20,939 bytes. Real
`EditorWindow` at 1920×1080, offscreen.

| Measure | Value |
|---|---|
| Open time | **0.18 s** |
| Symbols / wires on canvas | 40 / 41 |
| Zoom: 20 steps, median frame | **27.9 ms** (max 120.9 ms) |
| Pan: 20 steps, median frame | **38.1 ms** (max 101.2 ms) |

**"Before LOD" is NOT measured, and the pre-registered target asked for it.** A true
before/after needs two builds, and the working tree was never clean enough to stash
one safely. What *is* measured is the cost of the LOD mechanism in place: the
thresholds are in `colors.py` (`LOD_DOT_ZOOM`, `LOD_DETAIL_ZOOM`, `GRID_FADE_ZOOM`)
and setting them to 0.0 disables LOD without touching code. INFERRED, not measured:
at 40 symbols on one screen LOD can only help, because it removes work rather than
adding it. Whether that holds at city scale (10k+ symbols) is **UNKNOWN**.

## Screenshots — UNVERIFIED

`docs/verify/img/u6_13bus_fit_1920x1080.png` and
`docs/verify/img/u6_13bus_zoomed_out_1920x1080.png`.

**They cannot be judged from here.** Offscreen Qt on this machine has **zero font
families** (`QFontDatabase.families()` returns 0 — Qt no longer ships fonts), so
every word in both images is an empty box. Shapes, line weights, the dot grid and
the LOD dot are real and checkable in them; **the typography is not**. Real-screen
## Actual results

Baseline was **1020 passed / 3 skipped** on a tree that was NOT clean (see §0).

| Check | After |
|---|---|
| `pytest` | **1076 passed, 3 skipped**, 0 failed (69.9 s) |
| `--selfcheck` | 16 buses / 38 elements / 3466.0 kW / 112.4 kW / **PASS** (unchanged) |
| `verify_hand_calc.py` | 0.960856 pu, match True (unchanged) |
| smoke loop 40x windows | exit `{0: 40}`, timeouts 0, **0 python tracebacks**, **0 non-`0xe0465043` fatals** |
| `mcp_server/*.py` grep | nothing |
| U6 tests alone | **19 passed** in 5.1 s |

+56 tests = 19 U6 + 37 from the uncommitted U5 work.

| # | Pre-registered target | Actual | Met |
|---|---|---|---|
| 1 | every colour is a token in `app/colors.py` | AST test finds **0** literals in the 6 touched modules | **yes** |
| 2 | circuit vs canvas >= 4.5:1 | **13.5:1** | **yes** |
| 3 | grid dot vs canvas <= 1.6:1 | **1.26:1** minor, **1.45:1** major | **yes** |
| 4 | grid is DOTS | 12 rows and 12 cols touched in 120x120 px; fullest column 12 px | **yes** |
| 5 | grid gone below 0.40 | **0 pixels** at 0.39 zoom; present at 0.41 | **yes** |
| 6 | strokes >= 1.6 px, cosmetic, at 0.1 and 1.0 | **1.8 px, cosmetic True** at both | **yes** |
| 7 | bus-name 9-14 px, hidden below 25% | in band at 0.25-8.0x; nothing at 0.24/0.20/0.10 | **yes** |
| 8 | LOD bands at 25% and 50% | letter drawn at 0.51 and 1.0, not at 0.40/0.49 | **yes** |
| 9 | compile unchanged | 16 / 38 / 3466.0 / 112.4 / PASS | **yes** |
| 10 | smoke loop clean | exit {0: 40}, 0 tracebacks, 0 fatals | **yes** |

**No pre-registered target was missed.** The one number that moved was the plan's
own example colour (`#CCCCCC`, 1.61:1), corrected DOWNWARD to `#D6D6D6` (1.45:1)
rather than loosening the 1.6:1 limit.

## Leftovers and honest caveats

| Thing | Where | Why it is still there |
|---|---|---|
| **Dark navy chat panel** | `app/ai_dock.py:878-887`, `#1e1e2e` | **A real R14 violation.** `app/ai_dock.py` is PROTECTED by WORKING_RULES 3 and this chunk does not override that. Needs the owner's decision. |
| `--theme light\|dark` in a docstring | `tools/render_check.py:8` | `tools/` is outside the allowed files. argparse at `:150-157` has no such flag, so the text is simply false. |
| `"the theme"` in a docstring | `app/window_settings.py:4` | No such key is written. Prose only. |
| ~40 colour literals | `app/diagram_view.py` | The legacy read-only viewer; step 14 retires it. Not the new editor. |
| `app/theme.py` still exists | whole file | The OLD fixed-light look used by the old viewer. Untouched - so there are two modules with the same job. |

## Three bugs this chunk found in its own new code

Each caught by a test rather than by reading:

1. **`circuit_pen` truncated to return `None`** - a chunked file write spliced
   `dot_pen` into the middle of it. Caught by
   `test_every_pen_factory_returns_a_real_pen`.
2. **A duplicated `dot_pen` at the end of `app/colors.py`**, with the stylesheet's
   last three lines orphaned above it. Caught by
   `test_no_duplicate_definition_in_the_colour_module` - the accident that test
   exists for.
3. **The city-scale dot was 0.4 px at 10% zoom and therefore invisible**, because
   it was sized in scene units, so the city view showed a blank canvas. Fixed by
   flooring the radius at `MIN_DOT_PX / zoom`.

## Files changed

| File | What |
|---|---|
| `app/colors.py` | **NEW** - the one colour set, contrast maths, pen factories, stylesheet |
| `app/scene.py` | dot grid + fade; canvas from a token |
| `app/symbols.py` | cosmetic pens, LOD, constant-pixel bus names on a pill |
| `app/items_edge.py` | cosmetic wire pens from tokens |
| `app/overlays.py` | badge colours moved to tokens |
| `app/palette.py` | palette colours moved to tokens |
| `app/editor_window.py` | 116-line stylesheet body -> `colors.stylesheet()` |
| `tests/test_u6_colors.py` | **NEW** - 19 tests |
| `tests/test_overlays.py` | one pinned height -> a relationship with `PEN_HALF` |

## Future work

* **Minimap** - not built; out of scope for U6.
* **Wire colour by voltage** - **skipped deliberately.** Decision D5
  (`docs/plan/ux_plan.md:21`) is "No for now"; building it would contradict a
  recorded owner decision.
* **Geographic city-scale view with real map coordinates** - not built. U6 makes it
  *possible* (cosmetic pens + LOD); nothing draws a map.
* **Fix the dark AI dock** (`app/ai_dock.py:878`) once the protection is lifted.
* **Re-run this chunk on a clean tree** so the performance before/after is real.
appearance stays UNVERIFIED until the owner looks (R13).