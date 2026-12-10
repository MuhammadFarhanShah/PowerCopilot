# ROADMAP step 9 - wiring: verification guide

Written for a person who is **not** a developer. Run commands from the repo root in
PowerShell, one at a time. Every command here was run and observed before this guide
was committed.

**What this step changed, in one sentence:** you can now connect one symbol's terminal
to another's, and the program works out which symbols are on the same electrical bus
and names them.

> **If the window does not appear**, `Remove-Item Env:\QT_QPA_PLATFORM -ErrorAction SilentlyContinue`
> first, and check that `%LOCALAPPDATA%\GridOrch\PowerCopilot\startup.log` says `platform=windows`.

> **Do not add `-q` to pytest.** `pytest.ini` already sets it; a second `-q` suppresses the summary.

---

## Check A - draw a wire

**Goal:** the Wire tool connects two terminals, and the diagram is readable.

**Do 1 -** run `.\.venv\Scripts\pythonw.exe main.py`. Note the **Wire** button in the
toolbar is already selected (blue).

**Do 2 -** place a **Source** and a **Bus** apart on the canvas.

**Do 3 -** click the small dot on the **right** of the bus bar, then click the dot at
the **bottom** of the source. A grey line appears between them. The status bar says
`Wired busbar.left to vsource.phase`.

**Do 4 -** now click the **middle** dot of the same bus, then the dot on a **Load**
below it. A second wire appears.

**Do 5 -** place a **Transformer** to the right and wire the bus's right-hand dot to
its left-hand dot.

**Expect:** three wires and a recognisable one-line diagram. The wires are **right-angled**,
not diagonal, and they meet the symbols at their connection points. Each busbar shows a
name above it (something like `n_busbar_3`) - that is the bus the program worked out.

**If it differs:** if a wire is diagonal or floats away from a symbol, the routing is
wrong. If the busbars have no name, read the Message Log before anything else - see
Check C.

---

## Check B - a wire is ONE undo step, and it follows its symbol

**Goal:** the two promises that make the editor trustworthy.

**Do 1 -** press **Ctrl+Z** once. One wire disappears. Press it again: the next wire
disappears. One press, one wire.

**Do 2 -** press **Ctrl+Y** twice to put both back.

**Do 3 -** **drag the Load symbol** somewhere else. Its wire must come with it, and
the bus end must stay put.

**Do 4 -** now click the Load's wire and press **Delete**. Press **Ctrl+Z** once - the
wire comes back, still attached to the Load where it is now.

**Expect:** exactly one Ctrl+Z per wire, and a wire that never detaches from a symbol
it is attached to. A wire left behind pointing at where a symbol used to be is the
failure to watch for here.

---

## Check C - a wire and a line are NOT the same

**Goal:** the one electrical difference, which is the point of the Line tool.

**Do 1 -** wire a **Bus** to a **Load** with the **Wire** tool. Then click a third
symbol's terminal and check the Message Log: the bus name count goes up, and the load
is now on the *same* bus as the busbar.

**Do 2 -** press **File > New**, then place a **Bus** and a **Load**.

**Do 3 -** click the **Line** button in the toolbar, then connect the bus to the load
the same way.

**Expect:** the two symbols are on **different** buses. That is correct and not a bug:
a *wire* is pure connectivity and merges the two buses, while a *line* is an OpenDSS
Line object with its own impedance, so its two ends stay separate. `Line` is a toolbar
tool rather than a palette tile for exactly this reason - in the circuit model a line
is a connection, not a thing you place.

**If it differs:** if a Line merged the buses, the toolbar button is not switching the
edge type.

---

## Check D - the numbers behind it, with no window

**Goal:** confirm bus naming is real arithmetic, not a label that always appears.

**Do:**

```
.\.venv\Scripts\python.exe -c "import os; os.environ['QT_QPA_PLATFORM']='offscreen'; from PySide6.QtWidgets import QApplication; from PySide6.QtCore import QPointF; a=QApplication([]); from app.editor_window import EditorWindow; w=EditorWindow(); w.show(); a.processEvents(); b=w._arm_tool('busbar') or w._place_armed_symbol(QPointF(0,0)); c=w._arm_tool('load') or w._place_armed_symbol(QPointF(0,80)); w._arm_connection(True,'wire'); w._on_canvas_click(b.scenePos()+b.terminal('left')); w._on_canvas_click(c.scenePos()+c.terminal('top')); a.processEvents(); n=w.scene.bus_names(); print('  wires:', len(w.scene.wires()), '| error:', w.scene.connectivity_error); print('  busbar name:', b.bus_name); print('  same bus for both:', n[b.node_id]==n[c.node_id]); w.undo_stack.undo(); n2=w.scene.bus_names(); print('  after undo, still merged:', n2[b.node_id]==n2[c.node_id])"
```

**Expect:**

```
  wires: 1 | error: None
  busbar name: n_busbar_2
  same bus for both: True
  after undo, still merged: False
```

The last line must be `False`: undoing the wire must re-derive the buses, not leave a
stale name behind.

---

## Check E - the whole test suite

**Do:** `.\.venv\Scripts\python.exe -m pytest`

**Expect:** the last line reads

```
610 passed, 3 skipped in 43.85s
```

(the time varies). It was 581 passed / 3 skipped before this step, which added 29 tests.

**If it differs:** any failure means stop and report. Do not delete a test to make the suite green.

---

## Check F - the 13-bus reference circuit is untouched

**Do:** `.\.venv\Scripts\python.exe main.py --selfcheck circuits\13Bus\IEEE13Nodeckt.dss`

**Expect:** `Buses: 16`, `Elements: 38`, `Total Load: 3466.0 kW`, `Losses: 112.4 kW`,
`SELFCHECK: PASS` - unchanged.

---

## Check G - the electrical rules are not re-implemented in the GUI

**Do 1** - the drawing layer must not compute buses itself; it asks the model:

```
Select-String -Path app\scene.py -Pattern '_DSU|class _DSU|def union'
```

**Expect:** **no output at all.**

**Do 2** - and it must be reading the model that already exists:

```
Select-String -Path app\scene.py -Pattern 'from core.designer.connectivity import synthesize'
```

**Expect:** **exactly one line.** Two implementations of "which symbols share a bus"
is the failure this file is structured to prevent. (This check earns its place: an
earlier draft of `app/scene.py` carried the method twice, and the dead copy was the
one that silently swallowed errors.)

**If it differs:** stop and report.