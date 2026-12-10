# Verification Guide — Slim ETAP-style Palette (R5 / U3)

Written for a person who is **not** a developer. Run every command from the
repository root (`C:\Users\mfarh\Desktop\FirstPrototype`) in PowerShell, one at a
time. **Every command in this guide was run and its output confirmed before this
guide was written.**

**What this step changed, in one sentence:** the symbol palette is a slim,
borderless two-column strip on the far right of the window, each button shows only
the symbol, hovering shows only the element's name, and you can now really drag a
symbol onto the canvas.

---

## Check A — The 13-Bus reference circuit is untouched (independent check)

**Goal:** the circuit numbers have not moved. This check does not use our own test
code, so it is an outside opinion on the change.

**Do:**
```powershell
.\.venv\Scripts\python.exe main.py --selfcheck circuits\13Bus\IEEE13Nodeckt.dss
```

**Expect:**
```
Buses: 16
Elements: 38
Total Load: 3466.0 kW
Losses: 112.4 kW
SELFCHECK: PASS
```

**If it differs:** the palette is only a picture — it cannot change a power
result. Anything different means something deeper was touched. Stop and report it.

---

## Check B — The whole test suite finishes

**Goal:** every automated check still passes, and the run actually ends.

**Do:**
```powershell
.\.venv\Scripts\python.exe -m pytest
```

**Expect:** the last line reads
```
946 passed, 3 skipped
```
and the command returns to the prompt in **about 70-120 seconds**.

**If it differs:**
* **It never finishes and the percentages stop moving.** That is the hang this
  step fixed. Press Ctrl+C and report it — this is the most important thing to
  report.
* **A test fails.** Copy the failing test's name and its message.
* **The count is much lower.** New tests were added, so the number should never go
  *down*.

---

## Check C — No box around the icons, measured in pixels

**Goal:** prove the buttons really have no outline and no background of their own,
by looking at the actual pixels rather than trusting the code.

**Do:**
```powershell
.\.venv\Scripts\python.exe -m pytest tests\test_palette_ux.py -k "no_tile_border or pixels_match_dock or hovering_a_button" -v
```

**Expect:**
```
3 passed
```

**If it differs:**
* *"must state 'border: none'"* — a border rule came back in the button's styling.
* *"idle edge pixels are not the dock background"* — a box is being drawn.
* *"after leaving, the corner is ... the highlight stuck"* — a hover highlight is
  not being cleared when the mouse moves away.

---

## Check D — The icons are the right size and sharp

**Goal:** each icon is 18-24 px inside a 26-28 px button, and stays sharp on a
high-DPI screen.

**Do:**
```powershell
.\.venv\Scripts\python.exe -m pytest tests\test_palette_ux.py -k "icon_size or high_dpi" -v
```

**Expect:**
```
2 passed
```

**If it differs:**
* *"ICON_SIZE = ... is outside the 18-24 px window"* — the icons are the wrong size.
* *"has devicePixelRatio ... so Qt will rescale it and blur it"* — the icons will
  look soft on a high-DPI monitor. This one matters on a laptop.

---

## Check E — The tooltip says only the element's name

**Goal:** hovering shows the name and nothing else — no instructions, no shortcuts.

**Do:**
```powershell
.\.venv\Scripts\python.exe -m pytest tests\test_palette_ux.py -k "tooltip_is_name_only" -v
```

**Expect:**
```
1 passed
```

**If it differs:** the message quotes the tooltip that was found. Anything longer
than a single word like `Transformer` is wrong.

---

## Check F — The strip is slim, and everything fits without scrolling

**Goal:** the palette takes at most 6% of the window's width, and every icon is
visible at both screen sizes with no scroll bar.

**Do:**
```powershell
.\.venv\Scripts\python.exe tools\shot_palette.py
```

**Expect** these two lines (the numbers, not the pictures):
```
**1920x1080: dock=64 px (3.33% of 1920), button=28 px, icon=24 px, scroll max=0
1366x768: dock=64 px (4.69% of 1366), button=28 px, icon=24 px, scroll max=0
```
---

## Check G — Drag, click-to-arm and Escape

**Goal:** the three ways of using the palette all work.

**Do:**
```powershell
.\.venv\Scripts\python.exe -m pytest tests\test_palette_ux.py -k "drag or click_arms or small_movement or esc_disarms or armed_tile_pixel" -v
```

**Expect:**
```
6 passed
```

**If it differs:**
* *"started 0 drags"* — dragging from a button is broken again.
* *"a 2 px wobble started a drag"* — ordinary clicks are being mistaken for
  drags, so arming would feel unreliable.

---

## Check H — Look at it yourself (the owner's judgement)

**Goal:** the pictures in `docs\verify\img\` are what the owner judges. **This
cannot be verified by any automated test** — see the note below.

**Do:**
1. Open these five files in any image viewer:
   * `docs\verify\img\palette_1920x1080.png` — the strip on its own
   * `docs\verify\img\palette_armed.png` — one button armed (light blue)
   * `docs\verify\img\palette_1366x768.png` — the strip at the small screen size
   * `docs\verify\img\window_1920x1080.png` — the whole window
   * `docs\verify\img\window_1366x768.png` — the whole window, small screen
2. For a true picture with readable words, start the program instead:
```powershell
.\.venv\Scripts\python.exe main.py
```
3. In the program: hover an icon (the tooltip should show one word, e.g.
   `Transformer`), click it (a light blue highlight appears), press **Escape**
   (the highlight goes), then drag **Bus** onto the grid canvas.

**Expect:** a narrow strip of small dark symbols on white, no boxes, no labels, no
scroll bar, one light-blue highlight on the armed tool.

> **Important — these pictures were taken with no fonts available.** Qt could not
> find a font folder in the automated environment, so **every word in the
> automatic screenshots is drawn as an empty box**. The shapes, sizes and layout
> are correct; only the text is missing. That is why running `main.py` yourself is
> the real check. Whether it *looks right* is **UNVERIFIED until you say so**.

**Two known weak spots at 24 px** (reported from the screenshot, your call):
**Fuse and Recloser** both read as a small rectangle, and **Generator and PV
System** are both circles differing only by letters too small to read at this size.
Their tooltips tell them apart, but if you want them told apart *by shape*, say so
and it can be changed.

**If it differs:** tell us which of the five pictures and what you expected
instead.

---

# U4 — Panels, top-bar mode toggle, properties as a window

Written for a person who is **not** a developer. Run every command from the
repository root (`C:\Users\mfarh\Desktop\FirstPrototype`) in PowerShell, one at a
time. **Every command in this guide was run and its output confirmed before this
guide was written.**

**What this step changed, in one sentence:** the AI Assistant panel is now on the
far right with the symbol palette beside it, a **Drag/Select** button was added to
the top bar, and the Properties panel became a small window that opens when you
double-click an element.

---

## Check A — The circuit numbers have not moved (independent check)

**Goal:** the power results are untouched. This check does not use our own test
code, so it is an outside opinion on the change.

**Do:**
```powershell
.\.venv\Scripts\python.exe main.py --selfcheck circuits\13Bus\IEEE13Nodeckt.dss
```

**Expect:**
```
Buses: 16
Elements: 38
Total Load: 3466.0 kW
Losses: 112.4 kW
SELFCHECK: PASS
```

**If it differs:** panels, buttons and windows cannot change a power result.
Anything different means something deeper was touched — stop and report it.

---

## Check B — The whole test suite still passes

**Goal:** every automated check passes and the run ends.

**Do:**
```powershell
.\.venv\Scripts\python.exe -m pytest
```

**Expect:** the last line reads
```
964 passed, 3 skipped
```
in about **two and a half minutes**.

**If it differs:** copy the failing test's name and message. The count should never
go *down* — new checks were added.

---

## Check C — The panel positions, by measurement

**Goal:** the AI Assistant really is the rightmost panel, the palette is
immediately to its left, and there is no Properties panel.

**Do:**
```powershell
.\.venv\Scripts\python.exe -m pytest tests/test_editor_window.py -k "rightmost or palette_sits_left or no_properties_dock or panels_menu" -v
```

**Expect:**
```
4 passed
```

**If it differs:**
* *"is not right of the palette's"* — the two panels are the wrong way round.
* *"gap changes with the window size"* — something has appeared between them.
* *"the properties dock still exists"* — the old side panel has come back.

---

## Check D — The Drag/Select button

**Goal:** the toggle is on the top bar, starts in Select, and really changes what
dragging does.

**Do:**
```powershell
.\.venv\Scripts\python.exe -m pytest tests/test_editor_window.py -k "mode_button or select_mode or drag_mode or arrow_in_select" -v
```

**Expect:**
```
6 passed
```

**If it differs:**
* *"should start in SELECT mode"* — the app is starting in the wrong mode.
* *"the canvas moved ... px in SELECT mode"* — Select mode is panning when it
  should be selecting.
* *"still shows the open hand over bare canvas"* — the pointer is promising a pan
  where a selection is what happens.
---

## Check E — The Properties window

**Goal:** double-clicking an element opens a window with its fields; double-clicking
empty space opens nothing.

**Do:**
```powershell
.\.venv\Scripts\python.exe -m pytest tests/test_editor_window.py -k "double_click or properties_window or undo_step" -v
```

**Expect:**
```
5 passed
```

**If it differs:**
* *"did not open the properties window"* — double-click is not reaching it.
* *"opened the properties window"* on empty space — it opens when it should not.
* *"pushed ... undo steps"* — one change must be one undo step, so Ctrl+Z works.

---

## Check F — Everything still works together

**Goal:** the drawing itself has not broken. Includes a check that uses **our own
math** (the 13-bus hand calculation in `tools/verify_hand_calc.py`), so it is not
just the program agreeing with itself.

**Do:**
```powershell
.\.venv\Scripts\python.exe tools\verify_hand_calc.py
```

**Expect:** the last line reads
```
FINAL: LoadBus voltage = 0.960856 pu (pre-registered 0.960856, match: True)
```

**If it differs:** the expected voltage is written into the script itself, so a
mismatch means something real changed. Report it.

---

## Check G — The GUI starts, closes and repeats cleanly

**Goal:** five real launches of the program, no crash and no leftover error window.

**Do:**
```powershell
.\.venv\Scripts\python.exe tools\gui_smoke_loop.py --runs 5 --platform windows
```

**Expect:**
```
exit codes: {0: 5} timeouts=0
non-0xe0465043 fatal exceptions: 0
python-level tracebacks (non-fatal, at/after quit): 0 in 0 of 5 runs
```

**If it differs:** a non-zero exit code, a timeout, or any traceback is a real
problem — paste the lines back.

---

## Check H — Try it yourself (the owner's judgement)

**Goal:** the five changes feel right. **No automated test can judge this.**

**Do:**
```powershell
.\.venv\Scripts\python.exe main.py
```

Then, in order:

1. **Look at the right edge.** The narrow strip of symbols (palette) is on the
   **left**, and the wide **AI Assistant** panel is on the **far right**.
2. **Look at `View > Panels`.** It should now offer exactly four: **Symbols**,
   **AI Assistant**, **OpenDSS script**, **Message Log**. There should be **no
   "Properties"** — try ticking and unticking **AI Assistant** and watch the
   right-hand panel come and go.
3. **Look at the top bar**, beside the menus, at the left of the button row: there
   is a **Drag** button, and it is **not** pressed (the app starts in Select mode).
4. **Drag across empty grid.** Nothing should move; you should draw a selection
   box, and the pointer stays a normal arrow.
5. **Click the Drag button** so it is pressed. Drag across empty grid again: the
   whole drawing moves, and the pointer becomes a **hand**.
6. **Drag a symbol** in either mode — it moves, and the canvas does not pan.
7. **Double-click a symbol.** A small window opens, titled like
   `Properties - load ...`, showing that element's fields. Change a value and press
   **Ctrl+Z** — it goes back in one step.
8. **Double-click empty grid.** Nothing opens.
9. Close the properties window and carry on drawing — the canvas still works.
10. **Look at the bottom of the window before touching anything.** There is one
    panel down there, titled **Message Log**. There is **no OpenDSS script** panel
    — not a collapsed one, not a tab behind the log: it is closed.
11. **Tick `View > Panels > OpenDSS script`.** The script appears directly **above**
    the log, showing the OpenDSS text. **Message Log is still there**, below it,
    and still ticking messages in.
12. **Drag the line between the two panels.** It moves, and both panes stay open.
13. **Untick `OpenDSS script`.** Only the script goes; the log stays exactly where
    it was and keeps its height. Draw or compile something and it still logs.

> **The automatic screenshots have no fonts**, so every *word* in them is an empty
> box. Sizes, shapes and layout are correct; text is not. Pictures to look at:
> `docs\verify\img\window_1920x1080.png`, `window_drag_mode_1920x1080.png`,
> `window_properties_open_1920x1080.png`, `properties_window.png`.

**If it differs:** tell us which step, and what you saw instead.

---

## Check I — The script panel is closed at startup, and its own tick

**Goal:** the window opens with the **Message Log** and nothing else at the
bottom, and **OpenDSS script** is a separate tick in `View > Panels` that opens and
closes the script on its own. Steps 10–13 of Check H are the same thing done by
hand; this one is the machine-checked version.

**Do:**
```powershell
.\.venv\Scripts\python.exe -m pytest tests\test_editor_window.py tests\test_overlays.py -k "script_checkbox or script_and_the_log or divider_between or opens_with_the_log" -v
```

**Expect:**
```
5 passed
```

**If it differs:**
* *"the OpenDSS script panel is open by default again"* — the script dock is
  starting visible, which is the thing this change removed.
* *"the script box is ticked while the script dock is closed"* — the menu disagrees
  with the screen.
* *"unticking the script closed the log as well"* — the two panes are sharing one
  dock again, so a single tick is doing two jobs.
* *"the script is not above the log any more"* — the panes swapped places.

Read them as: the strip is 60 pixels wide (well under the 6% limit), the buttons
are 26 px, the icons 22 px, and `scroll max=0` means **no icon is hidden**.

**If it differs:**
* a percentage above 6% — the strip is too wide;
* `scroll max` above 0 — some icons need scrolling, which R5 forbids;
* it printed a traceback instead — paste it back.
