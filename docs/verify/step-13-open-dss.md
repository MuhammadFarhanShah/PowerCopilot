# Step 13 - File > Open a `.dss` onto the canvas

**Goal.** You pick an OpenDSS circuit file, and the window draws it - every bus and every
device - with the same electrical numbers the file itself produces.

You do not need to be a developer for this one. Checks A to E are commands you paste; Check F
is a few clicks. Check D proves the expected counts without using this program at all.

---

## Check A - the whole step-13 test suite

**Goal.** Proves the feature still works after any change to it.

**Do.** From the repo root:

```powershell
.\.venv\Scripts\python.exe -m pytest tests\test_open_dss.py
```

**Expect:** `29 passed`.

**If it differs:** paste the failing test name. A failure in
`test_the_round_trip_matches_the_selfcheck` means the drawing no longer reproduces the file's
own numbers - stop and read `docs/investigations/step13_report.md` §f before changing anything.
A failure in `test_the_drawn_answers_match_the_file_for_every_element_class` means an element
class is being dropped again, which changes the power numbers without saying so - that is the
worst failure mode in this step and is checked first.

---

## Check B - the drawing matches the numbers the file gives

**Goal.** Proves every bus and every element is on the canvas, and that the power numbers are
the ones OpenDSS itself reports for that file.

**Do.**

```powershell
.\.venv\Scripts\python.exe -m pytest -k "open_dss or round_trip or 13_bus or element_class"
```

**Expect:** `35 passed, 754 deselected`.

What it checks, pre-registered before this step was written:

| What | Expected | Tolerance |
|---|---|---|
| Buses | 16 | exact |
| Elements | 38 | exact |
| Total load | 3466.0 kW | +/- 0.1 |
| Losses | 112.4 kW | +/- 0.5 |
| Every bus voltage | same as loading the file directly | 1e-4 pu |

The measured worst difference is **1.57e-05 pu** (at bus 646), about six times smaller than the
1e-4 allowed.

**If it differs:** this is a real numerical disagreement, not a flaky test. Paste the printed
worst delta together with the test name.

---

## Check C - nothing else broke

**Goal.** Proves the rest of the editor is untouched by this step.

**Do.**

```powershell
.\.venv\Scripts\python.exe -m pytest tests\test_open_dss.py tests\test_symbols.py tests\test_importer.py
```

**Expect:** `152 passed`.

```powershell
.\.venv\Scripts\python.exe -m pytest tests\test_editor_window.py
```


## Check D - the independent count, using no code from this project

**Goal.** Proves 16 buses and 38 elements come from the *file itself*, rather than from this
program agreeing with itself.

**Do.** Paste these three lines. They only read the text of the circuit file with PowerShell's
own matching; nothing from this repository is involved.

```powershell
$t = (Get-Content 'circuits\13Bus\IEEE13Nodeckt.dss') -join "`n"
$b = [regex]::Matches($t,'(?i)bus(?:[12])?\s*=\s*([A-Za-z0-9]+)') | ForEach-Object { $_.Groups[1].Value } | Sort-Object -Unique
"buses: $($b.Count)"; $b -join ', '
$e = ([regex]::Matches($t,'(?i)\bnew\s+(line|transformer|load|capacitor|regcontrol)\.\w+') | Measure-Object).Count
"elements: $($e+1)  (the +1 is the Vsource the Circuit statement creates)"
```

**Expect:**

```
buses: 16
611, 632, 633, 634, 645, 646, 650, 652, 670, 671, 675, 680, 684, 692, RG60, SourceBus
elements: 38  (the +1 is the Vsource the Circuit statement creates)
```

**If it differs:** these two numbers must equal what Check E prints. If they do not, the *file*
changed, not this step - open the file and look for a removed `New ...` line or a renamed bus.

---

## Check E - the reference numbers, from the engine loading the file directly

**Goal.** Proves the same numbers come out when the file is loaded with no drawing at all.

**Do.**

```powershell
.\.venv\Scripts\python.exe main.py --selfcheck circuits\13Bus\IEEE13Nodeckt.dss
```

**Expect** these four lines somewhere in the output:

```
Buses: 16
Elements: 38
Total Load: 3466.0 kW
Losses: 112.4 kW
```

and the last line to read:

```
SELFCHECK: PASS
```

**If it differs:** this step is falsified. Every element must appear in the drawing and the
numbers must match. Do not widen the tolerances in `tests/test_open_dss.py`; report the delta.

---

## Check F - by hand, in the window

**Goal.** Proves the visible behaviour: the file is drawn, the window says where it came from,
and nothing is shown that has not been solved.

**Do.**

1. Start the editor: `.\.venv\Scripts\python.exe main.py`
2. Click **File > Open Circuit...**, choose `circuits\13Bus\IEEE13Nodeckt.dss`, click **Open**.
3. Look at the drawing, then at the **bottom right** of the window.

**Expect:**

- A one-line drawing of 16 buses (bar symbols) and the devices between them, laid out from the
  file's own `IEEE13Node_BusXY.csv` coordinates - **not** a scattered pile in the corner.
- The status bar reads exactly:
  `from file: IEEE13Nodeckt.dss — read-only until you edit`
- The Message Log lists `40 symbols, 41 connections`.
- **No voltage numbers anywhere.** Nothing has been solved yet, so no voltage is shown.
- Press **Ctrl+Z**: nothing happens. Opening a file is not an undoable edit.

4. Now drag one busbar a little.

**Expect:** the "read-only until you edit" note disappears the moment you move something - the
drawing is yours now. To get voltages back, press **Compile** then **Solve**; the badges appear
and the status bar shows the voltage.

5. Move the pointer over **bare canvas**, away from any symbol.

**Expect:**

- The pointer becomes an **open hand** - the same hand you see on a palette tile.
- Dragging with the left button now **pans the canvas**, the way dragging a page
  in a document does. (The middle button still pans too.)
- Moving the pointer **onto a symbol** puts the normal arrow back, and left-dragging
  the symbol **moves the symbol** rather than panning. This is deliberate: panning
  over a symbol would swallow every click on the drawing.

**If it differs:** a hand that stays up while the pointer is on a symbol means the
hit test is reading scene coordinates as if they were viewport ones - a real bug that
was there once and is worth reporting.

6. Look at the **right-hand panel**, and click the **Symbols** / **Properties** tabs.

**Expect:**

- Both panels are on the **right**, narrow (about a sixth of the window), sharing one
  tab bar. Click **Properties** and you get the settings form; click **Symbols** and you
  get the palette. They share the space, so **they can never overlap** - there is only
  room for one at a time.
- **Symbols** lists 13 tiles - Source, Bus, Load, Transformer, Capacitor, Regulator,
  Breaker, Fuse, Recloser, Relay, Generator, PV System, Battery. The panel scrolls,
  because the list is taller than the panel.
- Letters inside symbols (`G` on a generator, `PV` on an array, `51` on a relay) are
  clearly readable.
- There is **no toolbar** across the top, only the menu bar (File, Edit, View, Study)
  - no Help menu either.

7. Click a tile such as **Load**, then move the pointer onto empty canvas.

**Expect:** the pointer is **not** a hand while a tile is loaded in your hand - the next
click places. Click the canvas and the symbol appears. Then move the pointer to empty
canvas again: the **open hand** returns, and dragging now pans. The hand only appears
when a click would pan.

**If it differs:** a hand that stays up while a tile is armed, or a click that pans
instead of placing, is the bug that shipped once already - report it. Two panels
drawn on top of each other means the tab group is broken.

8. Click **File > Open Circuit...**, and cancel in the file dialog.

**Expect:** the drawing is untouched. (With a *clean* canvas nothing is confirmed at all; if you
have edited something, you first get a small box offering exactly two buttons, **Discard** and
**Cancel**, with Cancel as the default. There is no **Save** button, because saving a project
does not exist yet.)

**If it differs:** a voltage visible before Solve is a lie about what is loaded; a "Save" button
is a promise the program does not keep. Report which one you saw.

---

## Check G - the whole test suite still passes

**Goal.** Proves nothing anywhere else regressed.

**Do.**

```powershell
.\.venv\Scripts\python.exe -m pytest
```

**Expect:** `791 passed, 3 skipped`.

**If it differs:** the number of passed tests must never go *down*. Paste the failure names.

---

## Check H - the independent hand calculation is unaffected

**Goal.** Proves the engine's arithmetic is untouched by this step.

**Do.**

```powershell
.\.venv\Scripts\python.exe tools\verify_hand_calc.py
```

**Expect** the last line:

```
FINAL: LoadBus voltage = 0.960856 pu (pre-registered 0.960856, match: True)
```

This tool does complex arithmetic by hand and imports nothing from `core/` or `app/`, so it is a
genuinely independent answer.

**If it differs:** stop - the engine's numbers have moved.

**Expect:** `45 passed` (the warnings are pre-existing and unrelated).

**If it differs:** `test_symbols.py` failing usually means a symbol kind was added to the
palette by mistake - the breaker added in this step must stay out of the palette list.

---
