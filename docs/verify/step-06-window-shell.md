# ROADMAP step 6 - the window shell: verification guide

Written for a person who is **not** a developer. Run every command from the repo root
(`C:\Users\mfarh\Desktop\FirstPrototype`) in PowerShell, one at a time. Every command in this file
was run and observed by the writer before this guide was committed.

**What this step changed, in one sentence:** the program now opens a real editor window - menus,
toolbars, the System Manager / Properties / Message Log panels, and a gridded drawing canvas you
can pan and zoom - instead of the older read-only viewer.

> **Do not add `-q` to any pytest command below.** `pytest.ini` already sets `-q`, and a second one
> makes pytest `-qq`, which prints dots and **no summary line at all**.

> **The canvas is meant to be empty.** Nothing can be placed on it until step 8 and nothing can be
> wired until step 9. The greyed-out Bus / Source / Line / Load / Transformer / Capacitor buttons
> are correct. A button that looked clickable but did nothing would be the bug.

---

## Check A - the window opens, and you can see all of it

**Goal:** the shell really is a window with the expected parts, laid out as this guide describes.

**Do:** run the program with no arguments.

```
.\.venv\Scripts\python.exe main.py
```

**Expect** a window titled **PowerCopilot** containing, left to right:

1. A menu bar with **File, Edit, View, Study, Help**.
2. A toolbar with **Select** enabled and **Bus, Source, Line, Load, Transformer, Capacitor**
   greyed out.
3. A **System Manager** panel on the left, a **Properties** panel on the right, and a
   **Message Log** across the bottom. All three must be a sensible width with a line of grey
   text in them - an empty panel squeezed to a sliver is a failure, not a style.
4. A drawing canvas showing a pale grid, with the horizontal and vertical axes through the
   centre in a slightly darker grey.
5. A status bar along the bottom: a message on the left reading *Ready — the canvas is empty
   until a circuit is opened*, and on the right the word **Zoom**, a slider, and **100%**.

**If it differs:** if the window does not appear within about 10 seconds, stop and report. If the
side panels are thin strips, or the grid is missing, report that too - both were real bugs in
this step.

---

## Check B - the window pans and zooms

**Goal:** the canvas is not a static picture; it moves and scales, and the number in the corner
stays truthful.

**Do 1 -** put the mouse over the canvas, **press and hold the middle mouse button**, and drag.
The grid should follow your mouse.

**Do 2 -** hold **Ctrl** and roll the mouse wheel up. The grid should get bigger and the
percentage in the bottom right should grow.

**Do 3 -** drag the **Zoom** slider in the status bar all the way right, then all the way left.

**Expect:** the grid moves in step 1; zooms in step 2; and the slider and the percentage always
agree with what you see. At the far right the percentage should read about **1961%** (20x), and
at the far left about **5%** (one twentieth). Those two numbers are the zoom limits.

**Also confirm:** a **plain** mouse wheel with no Ctrl held does **not** zoom - it should scroll
instead. This is deliberate: on a long feeder the wheel means "move along the drawing", and
taking it for zoom would make a drawing awkward to read.

**If it differs:** if the percentage and the slider disagree with the grid, that is the bug the
slider-limit fix was about - report both numbers.

---

## Check C - the panels can be hidden, and the menus are honest

**Goal:** the View menu and the Message Log work, and menu items that do nothing yet say so
instead of pretending to.

**Do 1 -** open **View > Panels** and untick **System Manager**. **Only the left panel**
should vanish; the Properties panel on the right and the Message Log at the bottom must
stay exactly where they are. Tick it again and it should return.

Repeat for **Properties** and for **Message Log**, and each time check that the other
two are untouched. This is a bug that was found after the first release of this step:
all three checkboxes shared one handler that set all three panels at once, so hiding
one hid everything. If unticking any panel removes more than that panel, say so.

**Do 2 -** click **Study > Compile**.

**Do 3 -** click **Help > About**.

**Expect:** in step 1 the panel hides and returns. Steps 2 and 3 each add a line to the
**Message Log**:

- Compile -> `Compile and Solve arrive in step 11.`
- About -> `PowerCopilot — one-line editor, ROADMAP step 6 (window shell).`

Both messages also appear in the status bar at the bottom left.

**Why this is correct rather than unfinished:** an item that says which step will do the work
tells you the truth. Compile and Solve genuinely do not exist yet - they are step 11 - and undo
does not exist either, because there is nothing to undo until step 8 puts things on the canvas.
---

## Check D - the zoom limits, checked by hand

**Goal:** confirm the zoom range by arithmetic rather than by trusting the program. This check
does not use the program's own tests.

The slider travels 61 steps each way from the middle, and each step multiplies the scale by
1.05.

**Do:**

```
.\.venv\Scripts\python.exe -c "print('  1.05 ** 61  =', round(1.05**61, 2), ' (limit is 20)'); print('  1.05 ** -61 =', round(1.05**-61, 4), ' (limit is 0.05)')"
```

**Expect:**

```
  1.05 ** 61  = 19.61  (limit is 20)
  1.05 ** -61 = 0.051  (limit is 0.05)
```

So the slider's two end stops land on 19.61 and 0.051, which are the 20x and one-twentieth
limits to within rounding. That is why Check B's extremes read 1961% and 5%.

**If it differs:** the program is meant to stop at these limits. If the slider can be dragged to
a percentage far outside 5%-1961%, the fix that made the slider range derive from the limits has
been lost - report the extreme values.

---

## Check E - the whole test suite

**Do:**

```
.\.venv\Scripts\python.exe -m pytest
```

**Expect:** the last line reads

```
468 passed, 3 skipped in 19.35s
```

(the time varies). It was 434 passed / 3 skipped before this step, which added 34 tests.

**If it differs:** any failure means stop and report. Do not delete a test to make the suite green.

---

## Check F - the 13-bus reference circuit is untouched

**Goal:** prove the new window did not disturb the solver. This step changed only the window, so
the engineering numbers must be identical to every previous run.

**Do:**

```
.\.venv\Scripts\python.exe main.py --selfcheck circuits\13Bus\IEEE13Nodeckt.dss
```

**Expect:** `Buses: 16`, `Elements: 38`, `Total Load: 3466.0 kW`, `Losses: 112.4 kW`,
`SELFCHECK: PASS` - unchanged.

**If it differs:** stop. A window step must never move these numbers.

---

## Check G - the old viewer is still on disk, and the boundaries still hold

**Do 1** - the previous read-only viewer is kept, not deleted, because the owner is updating the
parts this step's window replaces:

```
Test-Path app\main_window.py
```

**Expect:** `True`.

**Do 2** - and `core/session.py` still knows nothing about the GUI:

```
Select-String -Path core\session.py -Pattern 'PySide6|fastapi|starlette'
```

**Expect:** **no output at all.**

**Do 3** - and the window does not reach into `mcp_server`, and the MCP server still has no
`print()`:

```
Select-String -Path app\editor_window.py -Pattern 'mcp_server'
Select-String -Path mcp_server\*.py -SimpleMatch -Pattern 'print('
```

**Expect:** **no output from either command.**

**If it differs:** stop and report. Any of these is a boundary break, not a cosmetic issue.

---

## What is deliberately NOT in this step

Recorded so a later reader does not mistake an omission for an oversight:

- **Nothing can be placed on the canvas.** That is step 8 (the palette and the symbols). The
  toolbar buttons are greyed for this reason.
- **Nothing can be wired.** Step 9.
- **Nothing can be undone.** Step 8. There is nothing to undo yet.
- **Opening a `.dss` does not draw it.** The importer exists (step 5) and the File > Open Circuit
  dialog opens, but wiring it to this window is step 13. The status bar says so plainly rather
  than showing a half-built circuit.
- **Compile and Solve do nothing.** Step 11.
- **The AI dock is not in this window.** The owner is updating that part separately, and step 5
  of this track deliberately left the AI subsystem untouched.