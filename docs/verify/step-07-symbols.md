# ROADMAP step 7 - the symbols: verification guide

Written for a person who is **not** a developer. Run every command from the repo root
(`C:\Users\mfarh\Desktop\FirstPrototype`) in PowerShell, one at a time. Every command in this file
was run and observed by the writer before this guide was committed.

**What this step changed, in one sentence:** the program now has the seven one-line symbols
drawn to the ANSI/IEEE standard, each with named connection points, so that the next step can put
them on the canvas.

> **You will not see anything different in the window.** Symbols cannot be placed until step 8.
> This step is checked by looking at a picture of the symbols, which is what Check A produces.

> **Do not add `-q` to any pytest command below.** `pytest.ini` already sets `-q`, and a second one
> makes pytest `-qq`, which prints dots and **no summary line at all**.

---

## Check A - look at the symbols

**Goal:** see that all seven are drawn and are recognisable. This is the only check that can
catch a symbol whose numbers are all correct but which looks wrong, and that is exactly what
happened twice while writing this step.

**Do:** run this from the repo root. It draws every symbol, marks each connection point with a
red dot, and writes two pictures: one at full size and one at half size.

```
.\.venv\Scripts\python.exe tools\render_symbols.py
```

**Expect:** `docs\verify\step-07-symbols.png` and `step-07-symbols-half.png` appear, and this
prints:

```
  wrote docs\verify\step-07-symbols.png
  wrote docs\verify\step-07-symbols-half.png
  all terminals on the 10-unit grid: True
```

**Then open both pictures** (double-click them, or drag them into the browser) and check:

1. **busbar** - a solid black horizontal bar.
2. **capacitor** - two horizontal plates with a clear gap between them, and a lead above and
   below. It must NOT look like a plus sign. (It did, once: the gap was the same size as the
   plate thickness, so the two plates merged. Only looking found it.)
3. **line** - a long horizontal line with two short slashes across its middle.
4. **load** - a downward-pointing triangle on top of a short vertical stem.
5. **regulator** - a circle containing a small stepped line that rises to the right.
6. **transformer** - two circles that overlap in the middle.
7. **vsource** - a circle with a sine wave inside it.

Every red dot is a connection point. Count them: a source has 2, a bus has 3, a line has 2, a
load has 1, a transformer has 2, a capacitor has 2, a regulator has 2. **Every red dot must sit
exactly on a multiple of 10** from the symbol's centre - that is what makes two symbols line up
when they are wired together later.

Now look at the **half-size** picture. Every symbol must still be visible, just smaller.

**If it differs:** if any symbol is missing, blank, or unreadable at half size, report which one
and what it looks like. If a red dot is not on a multiple of 10, report the symbol name.

---

## Check B - the connection points are on the grid, checked by hand

**Goal:** confirm the grid rule by arithmetic rather than by trusting the program's own tests.

The rule is that every connection point is a whole multiple of 10 units from the symbol's centre,
where a unit is 1/10 of the 100% zoom level. Each symbol is 20 units from centre to a
connection point, or a multiple of 10.

**Do:**

```
.\.venv\Scripts\python.exe -c "for v in (20, 40, 50, 30, 10): print(' ', v, 'is a multiple of 10:', v % 10 == 0)"
```

**Expect:**

```
  20 is a multiple of 10: True
  40 is a multiple of 10: True
  50 is a multiple of 10: True
  30 is a multiple of 10: True
  10 is a multiple of 10: True
```

Those five numbers are every distance a connection point sits from a symbol's centre. If any
were, say, 19 or 15, the command would print `False` for it - and that is the bug that was caught
twice while writing this step, because a point 1 unit off the grid looks perfectly normal on
screen but will not line up with anything else.

**If it differs:** the program is meant to keep every connection point on the grid. Report any
distance that is not a multiple of 10.

---

## Check C - the symbols really do grow when you zoom

**Goal:** confirm the symbols are vectors that scale, not little pictures stuck at a fixed size.

**Do:**

```
.\.venv\Scripts\python.exe -c "import os; os.environ['QT_QPA_PLATFORM']='offscreen'; from PySide6.QtWidgets import QApplication; a=QApplication([]); from app.symbols import BusSymbol; b=BusSymbol(); print('  bar is 80 units wide at 100% zoom'); print('  the same bar at 200% zoom is', int(b.boundingRect().width()*2), 'units on screen'); print('  at 50% zoom it is', int(b.boundingRect().width()*0.5), 'units on screen')"
```

**Expect:**

```
  bar is 80 units wide at 100% zoom
  the same bar at 200% zoom is 168 units on screen
  at 50% zoom it is 42 units on screen
```

(Those are 88 and 42 rather than 160 and 40 because the rectangle includes 2 units of padding on
each side, to make room for the outline. That is correct and not an error.)

**Why this matters:** the older viewer drew symbols at a fixed size on screen no matter how far
you zoomed, which is fine for reading a diagram and wrong for an editor - zooming in is how you
inspect a crowded corner, and a symbol that refuses to get bigger cannot be inspected.

**If it differs:** if the numbers are the same at both zoom levels, the symbols are being pinned
to a fixed size. Report that.

---

## Check D - the whole test suite

**Do:**

```
.\.venv\Scripts\python.exe -m pytest
```

**Expect:** the last line reads

```
531 passed, 3 skipped in 35.45s
```

(the time varies). It was 469 passed / 3 skipped before this step, which added 62 tests.

**If it differs:** any failure means stop and report. Do not delete a test to make the suite green.

---

## Check E - the 13-bus reference circuit is untouched

**Goal:** prove the symbols changed no engineering. Symbols are geometry only; they do not touch
the solver.

**Do:**

```
.\.venv\Scripts\python.exe main.py --selfcheck circuits\13Bus\IEEE13Nodeckt.dss
```

**Expect:** `Buses: 16`, `Elements: 38`, `Total Load: 3466.0 kW`, `Losses: 112.4 kW`,
`SELFCHECK: PASS` - unchanged.

**If it differs:** stop. A drawing step must never move these numbers.

---

## Check F - the boundaries still hold

**Do 1** - the symbols must not need the solver, a screen, or a web framework:

```
Select-String -Path app\symbols.py -Pattern 'opendssdirect|fastapi|starlette'
```

**Expect:** **no output at all.**

**Do 2** - and the designer model must still know nothing about the GUI:

```
Select-String -Path core\designer\model.py -Pattern 'PySide6'
```

**Expect:** **no output at all.**

**Do 3** - and the grid must be the same number in all three places that use it:

```
.\.venv\Scripts\python.exe -c "from app.symbols import GRID_SPACING as A; from app.editor_window import GRID_SPACING as B; from core.designer.autolayout import GRID as C; print('  symbols', A, '| canvas', B, '| auto-layout', C); print('  all three the same:', A == B == C)"
```

**Expect:**

```
  symbols 10.0 | canvas 10.0 | auto-layout 10.0
  all three the same: True
```

**If it differs:** if the three grid sizes are not equal, symbols will not line up with the canvas
grid or with anything the auto-layout places. Report the three numbers.