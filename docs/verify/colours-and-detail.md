# Verify: colours, dot grid, level of detail, bus names (U6)

Written for someone who is **not** a programmer. Copy a line, paste it into
PowerShell, read the `Expect` line. Every check below was run by the author of
this guide; the numbers in **Expect** are what it actually printed.

Work from the repo root (the folder holding `app`, `core`, `tests`).

`pytest` must be the one in the venv. Use this exact form:

```
.\.venv\Scripts\python.exe -m pytest
```

---

## Check A — there is no theme switch at all (R14)

**Goal.** Prove the editor has exactly one appearance and no way to change it.

**Do**

```powershell
.\.venv\Scripts\python.exe -m pytest tests\test_u6_colors.py -k "theme or dark" -p no:cacheprovider
```

**Expect**

```
4 passed
```

**If it differs.** If a test FAILS, something added a dark/light option, a `Theme`
menu item or a saved theme setting. That breaks the owner's decision. If 0 tests
are collected, the file is missing.

---

## Check B — the grid and the circuit can never be confused (R3)

**Goal.** Prove the numbers, by hand, with no help from this program.

WCAG contrast is `(lighter + 0.05) / (darker + 0.05)`, where each channel is
first turned into a fraction, and a channel above 0.03928 becomes
`((c + 0.055) / 1.055) ^ 2.4`.

```powershell
.\.venv\Scripts\python.exe -c "from app import colors as c; print('circuit', round(c.contrast_ratio(c.CIRCUIT, c.CANVAS),2)); print('accent ', round(c.contrast_ratio(c.ACCENT, c.CANVAS),2)); print('grid min', round(c.contrast_ratio(c.GRID_MINOR, c.CANVAS),2)); print('grid maj', round(c.contrast_ratio(c.GRID_MAJOR, c.CANVAS),2))"
```

**Expect** (exact to 2 decimals)

| Line | Value | Rule |
|---|---|---|
| circuit | **13.5** | at least 4.5 |
| accent | **4.57** | at least 4.5 |
| grid min | **1.26** | at most 1.6 |
| grid maj | **1.45** | at most 1.6 |

**Independent check, using no code from this program at all.** On a calculator,
enter the WCAG formula yourself for `#E5E5E5` against white. Every channel is
`229/255 = 0.898`, so each becomes `((0.898 + 0.055)/1.055)^2.4 = 0.7834`, and the
answer is `(1.0 + 0.05)/(0.7834 + 0.05) = 1.26`. That matches the line above, so
the number is arithmetic and not a bug in `colors.py`.

**If it differs.** A grid reading above 1.6 could be mistaken for a wire. A
circuit reading below 4.5 is too faint to read.
---

## Check C — one colour module, and nothing else names a colour (R14)

**Goal.** Prove every colour lives in `app/colors.py` and nowhere else.

**Do**

```powershell
.\.venv\Scripts\python.exe -m pytest tests\test_u6_colors.py -k "literal or one_colour" -p no:cacheprovider
Select-String -Path app\scene.py,app\symbols.py,app\overlays.py,app\items_edge.py,app\palette.py,app\editor_window.py -Pattern '"#[0-9A-Fa-f]{6}"'
```

**Expect**

- pytest: **2 passed**
- Select-String: **nothing at all**

**If it differs.** Any hex line it prints is a colour decided outside the one
module. Move it to `app/colors.py` as a named token and use the token.

---

## Check D — the grid is dots, and it goes away when zoomed out

**Goal.** Prove the grid is dots rather than lines, and that it disappears below
40% zoom.

**Do**

```powershell
.\.venv\Scripts\python.exe -m pytest tests\test_u6_colors.py -k "dots or fade" -p no:cacheprovider
```

**Expect**

```
2 passed
```

**What those two tests measure, in plain words.** The dots test looks at a
120x120 pixel patch of empty canvas at 100% zoom and counts how many different
rows and columns contain a grid pixel. Dots touch many rows AND many columns; a
grid of lines would fill one whole row edge to edge. The fade test renders the
canvas at 39% and at 41% zoom and counts non-white pixels: at 39% the answer is
**0**, at 41% the answer is **more than 0**.

**If it differs.** If the fade test says pixels were painted at 39%, the grid does
not go away and the zoomed-out view looks like a grey wash.

---

## Check E — lines stay the same thickness at any zoom (R4)

**Goal.** Prove a circuit line is at least 1.6 screen pixels wide and does not
thin out when zooming out.

**Do**

```powershell
.\.venv\Scripts\python.exe -c "from app import colors as c; p = c.circuit_pen(); print('width px', p.widthF()); print('cosmetic', p.isCosmetic())"
.\.venv\Scripts\python.exe -m pytest tests\test_u6_colors.py -k "cosmetic or wire" -p no:cacheprovider
```

**Expect**

```
width px 1.8
cosmetic True
2 passed
```

**If it differs.** A `width px` below 1.6 fails the floor. `cosmetic False` means
the lines scale with the drawing and disappear when zoomed out, which is the exact
defect this chunk fixes.
---

## Check F — bus names stay readable, and vanish when they cannot be read

**Goal.** Prove a bus name is 9-14 screen pixels tall at every zoom, and that
nothing is drawn below 25% zoom.

**Do**

```powershell
.\.venv\Scripts\python.exe -m pytest tests\test_u6_colors.py -k "bus_name or pixel_height" -p no:cacheprovider
```

**Expect**

```
3 passed
```

**Why 9-14 px.** Before this chunk a fitted 13-bus drew its bus names 5.7 px tall -
too small to read. Now the text is sized so its height **on screen** stays in
9-14 px whether you are at 8% or 400% zoom. The test multiplies the real font's
height by the real zoom, so it is a measurement, not a restatement of the formula.

**If it differs.** A name drawn below 25% zoom fills the view with unreadable grey
specks, which is the complaint R2 was raised about.

---

## Check G — the level of detail switches at the right zooms

**Goal.** Prove three drawing bands: a plain dot below 25%, no letters between
25% and 50%, full detail above 50%.

**Do**

```powershell
.\.venv\Scripts\python.exe -m pytest tests\test_u6_colors.py -k "level_of_detail or letter" -p no:cacheprovider
.\.venv\Scripts\python.exe -c "from app import colors as c; print('dot at or below', c.LOD_DOT_ZOOM); print('letter at or below', c.LOD_DETAIL_ZOOM); print('grid gone below', c.GRID_FADE_ZOOM)"
```

**Expect**

```
1 passed
dot at or below 0.25
letter at or below 0.5
grid gone below 0.4
```

**If it differs.** Those three numbers are the contract. If they change the drawing
behaviour changes with them, and the tests will name the band that broke.

---

## Check H — the compile answer did not move

**Goal.** Prove this chunk changed only how things look, never what they mean.

**Do**

```powershell
.\.venv\Scripts\python.exe main.py --selfcheck circuits\13Bus\IEEE13Nodeckt.dss
```

**Expect**

```
Buses: 16
Elements: 38
Total Load: 3466.0 kW
Losses: 112.4 kW
SELFCHECK: PASS
```

**If it differs.** Any of those five lines changing means the chunk touched the
electrical model, which it must not.

---

## Check I — the whole U6 file, and the whole suite

**Do**

```powershell
.\.venv\Scripts\python.exe -m pytest tests\test_u6_colors.py -p no:cacheprovider
.\.venv\Scripts\python.exe -m pytest
```

**Expect**

- U6 file: **19 passed**
- Whole suite: **1076 passed, 3 skipped**

**If it differs.** The whole-suite number must never go DOWN. New tests may raise
it. A failure anywhere is a real regression.

---

## Check J — look at it yourself (the part only you can do)

Open these two files and compare them against what you want:

- `docs/verify/img/u6_13bus_fit_1920x1080.png` - the 13-bus after Fit
- `docs/verify/img/u6_13bus_zoomed_out_1920x1080.png` - the same, zoomed well out

**Expect.** In the first: a white canvas, dark strong lines, faint dots you could
miss if you went looking for them, and no label you cannot read. In the second: no
grid at all and no text, but the circuit is still there as small clear dots.

**A warning that matters.** These pictures came from a machine whose Qt has **no
fonts installed**, so every WORD is drawn as an empty box. The shapes, the line
thickness, the dot grid and the level-of-detail dots are genuine. The typography
is not. **Whether it looks good is UNVERIFIED until you see it on your own screen.**

---

## Check K — the one known blemish, so you are not surprised

The AI Assistant panel on the right is **dark navy** while everything else is
light. That is a real inconsistency with the "one light look" decision.

It lives in `app/ai_dock.py`, which this repo's rules mark as a **protected file**
that must not be edited without your say-so. So it was left alone and reported
instead. Say the word and it will be changed.