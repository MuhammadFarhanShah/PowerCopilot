# ROADMAP step 8 - canvas and palette: verification guide

Written for a person who is **not** a developer. Run every command from the repo root
(`C:\Users\mfarh\Desktop\FirstPrototype`) in PowerShell, one at a time. Every command in this file
was run and observed by the writer before this guide was committed.

**What this step changed, in one sentence:** you can now put symbols on the canvas, move
them around, select them, delete them, and undo any of it.

> **Do not add `-q` to any pytest command below.** `pytest.ini` already sets `-q`, and a second one
> makes pytest `-qq`, which prints dots and **no summary line at all**.

> **If the window does not appear**, something has left `QT_QPA_PLATFORM=offscreen` set, and Qt is
> drawing the window to an invisible buffer. Run `Remove-Item Env:\QT_QPA_PLATFORM -ErrorAction SilentlyContinue`
> first. Check `%LOCALAPPDATA%\GridOrch\PowerCopilot\startup.log`: the line
> `QApplication created (platform=...)` must say `windows`.

---

## Check A - place a symbol

**Goal:** the canvas accepts a symbol, and it lands on the grid.

**Do 1 -** run the program:

```
.\.venv\Scripts\pythonw.exe main.py
```

**Do 2 -** click **Bus** in the left **Symbols** panel. The tile turns blue.

**Do 3 -** click in the middle of the grid. A black bus bar appears with a blue
selection outline, the tile goes back to white, and the status bar says
`Placed busbar at (x, y)`.

**Do 4 -** drag the bus bar somewhere. Let go. It **snaps** so its centre sits on a grid
intersection, not exactly where your mouse was.

**Do 5 -** press **Ctrl+Z**. The bus disappears. Press **Ctrl+Z** again — the status bar
now says `Undo Add busbar`, and one more press does nothing because there is nothing
left to undo. Press **Ctrl+Y** to bring it back.

**Expect:** a symbol you can place, drag, snap, and undo. The **Edit** menu shows what
Undo will do by name (`Undo Add busbar`, `Undo Move 3 symbols`) rather than a generic
"Undo".

**If it differs:** if the tile stays blue after placing, a second click will drop a second
symbol. If a symbol lands off the grid intersections, snapping is broken. If Ctrl+Z does
nothing, the undo stack is not receiving the gesture.

---

## Check B - deleting several symbols is ONE undo step

**Goal:** the roadmap's headline promise. This is the single most important thing to
check by hand, because getting it wrong feels fine until you need it.

**Do 1 -** place four **Load** symbols, spaced apart.

**Do 2 -** hold **Shift** and click each of the four, so all four are selected.

**Do 3 -** press **Delete**. All four vanish.

**Do 4 -** press **Ctrl+Z** **once**.

**Expect:** all four come back. If you have to press Ctrl+Z four times, or if the first
few presses appear to do nothing, the step's promise is broken — report it.

**Why this matters:** with five symbols selected and deleted, a naive implementation
pushes five undo entries and a user has to press Ctrl+Z five times to get one back.
Selection itself must never be an undo step either: shift-clicking through symbols to
choose them should not fill the undo history.

**If it differs:** report whether the number of Ctrl+Z presses needed equals the number
of symbols deleted. That is the measurement.

---

## Check C - the two ways to place a symbol

**Goal:** both placement routes work, and they cannot fight each other.

**Do 1 -** drag a **Transformer** tile from the left panel onto the canvas. A transformer
appears where you dropped it.

**Do 2 -** click the **Capacitor** tile once, then click the canvas. A capacitor appears.

**Do 3 -** with no tile armed, drag a rubber-band selection across empty canvas. Nothing
new should appear. (Only a plain click with a tool armed places a symbol; a drag is a
drag.)

**Do 4 -** arm **Bus** with a click, then press **Escape** before clicking the canvas.
Nothing should be placed, and the tile should go back to white.

**Expect:** all four behave as described. Placing a symbol puts the tool away, so a
click meant for something else cannot drop an unwanted symbol.

**If it differs:** a rubber-band drag that leaves a stray symbol behind means the
click-versus-drag threshold is wrong.

---

## Check D - the numbers behind it, checked without the GUI

**Goal:** confirm the two promises in the program itself, with no window involved.

**Do:**

```
.\.venv\Scripts\python.exe -c "import os; os.environ['QT_QPA_PLATFORM']='offscreen'; from PySide6.QtWidgets import QApplication; from PySide6.QtCore import QPointF; a=QApplication([]); from app.editor_window import EditorWindow; w=EditorWindow(); w.show(); a.processEvents(); [w._arm_tool('load') or w._place_armed_symbol(QPointF(i*50,0)) for i in range(4)]; [s.setSelected(True) for s in w.scene.symbols()]; a.processEvents(); before=w.undo_stack.count(); w.scene.delete_selected(); print('  4 selected, then deleted -> undo entries added:', w.undo_stack.count()-before); print('  symbols left:', len(w.scene.symbols())); w.undo_stack.undo(); print('  after ONE undo, symbols back:', len(w.scene.symbols()))"
```

**Expect:**

```
  4 selected, then deleted -> undo entries added: 1
  symbols left: 0
  after ONE undo, symbols back: 4
```

The first line must be `1`. If it is `4`, the multi-delete is pushing one entry per
symbol.

---

## Check E - snapping, by hand

**Goal:** confirm the grid rule by arithmetic rather than by trusting the program.

Every symbol's connection points sit a whole number of grid steps from its centre. The
distances used are 10, 20, 30, 40 and 50 units, and one grid step is 10 units.

**Do:**

```
.\.venv\Scripts\python.exe -c "from app.scene import snap; [print(' ', v, 'snaps to', snap(v), '| on the grid:', snap(v) % 10 == 0) for v in (37, -23, 4, -4, 103, 15)]"
```

**Expect:**

```
  37 snaps to 40.0 | on the grid: True
  -23 snaps to -20.0 | on the grid: True
  4 snaps to 0.0 | on the grid: True
  -4 snaps to 0.0 | on the grid: True
  103 snaps to 100.0 | on the grid: True
  15 snaps to 20.0 | on the grid: True
```

(The `.0` is there because positions are stored as floating point. That is expected.)

**Why the awkward inputs matter:** 4 snaps to 0 and 15 snaps to 20 because the program
rounds to the *nearest* line, not down to the previous one. A user dragging towards a
position means the nearest line, and flooring makes symbols visibly lag the cursor.

---

## Check F - the whole test suite

**Do:**

```
.\.venv\Scripts\python.exe -m pytest
```

**Expect:** the last line reads

```
580 passed, 3 skipped in 92.72s
```

(the time varies). It was 531 passed / 3 skipped before this step, which added 49 tests.

**If it differs:** any failure means stop and report. Do not delete a test to make the suite green.

---

## Check G - the 13-bus reference circuit is untouched

**Goal:** prove the drawing layer changed no engineering.

**Do:**

```
.\.venv\Scripts\python.exe main.py --selfcheck circuits\13Bus\IEEE13Nodeckt.dss
```

**Expect:** `Buses: 16`, `Elements: 38`, `Total Load: 3466.0 kW`, `Losses: 112.4 kW`,
`SELFCHECK: PASS` — unchanged.

**If it differs:** stop. A drawing step must never move these numbers.

---

## Check H - the boundaries still hold

**Do 1** — the drawing layer must not need the solver or a web framework:

```
Select-String -Path app\palette.py,app\commands.py -Pattern 'opendssdirect|fastapi|starlette'
```

**Expect:** **no output at all.**

**Do 2** — and the designer model must still know nothing about the GUI:

```
Select-String -Path core\designer\model.py -Pattern 'PySide6'
```

**Expect:** **no output at all.**

**Do 3** — and there must be exactly one place that pushes an undo entry:

```
Select-String -Path app\editor_window.py -Pattern 'undo_stack.push'
```

**Expect: exactly four lines**, one per gesture — add, move, delete, and File > New. Any
other number means something is mutating the drawing outside the undo history, which
would be a change the user cannot take back.

**If it differs:** stop and report.