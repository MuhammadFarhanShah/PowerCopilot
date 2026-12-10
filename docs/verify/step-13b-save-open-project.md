# Step 13b — Save and Open Project, checked by hand

You do not need to know anything about Python to run this. Everything below was
run by the person who wrote it, and the numbers are what it actually printed.

If a number here does not match what you get, read **If it differs** at the bottom
of each check before changing anything.

---

## Check A — Save the 13-bus and open it in a fresh window

**Goal.** Prove that what you save and reopen is the same drawing, and that it
still solves to the same numbers.

**Do.** In PowerShell:

```powershell
$t = Join-Path $env:TEMP 'v13b'
Remove-Item $t -Recurse -Force -ErrorAction SilentlyContinue
New-Item -ItemType Directory -Force -Path $t | Out-Null
$t
```

Note the path it prints, then:

```powershell
.\.venv\Scripts\python.exe -c "import sys,os; sys.path.insert(0,'.'); from PySide6.QtWidgets import QApplication; app=QApplication([]); from app.editor_window import EditorWindow; P=os.path.join('REPLACE_WITH_TEMP_PATH','demo.circuit.json'); w=EditorWindow(); w.show(); print('open ok:', w.open_dss(os.path.join('circuits','13Bus','IEEE13Nodeckt.dss'))); print('symbols', len(w.scene.symbols()), 'wires', len(w.scene.wires())); print('saved:', w.save_project(P), os.path.getsize(P), 'bytes'); before=w.script_view.toPlainText(); w2=EditorWindow(); w2.show(); print('opened:', w2.open_project(P)); print('script identical:', w2.script_view.toPlainText()==before); print('symbols2', len(w2.scene.symbols())); w2.compile(); w2.solve(); d=w2._session.get_data(); print('buses', len(d.buses), 'elements', len(d.elements)); print('load %.1f kW  losses %.1f kW' % (d.solution['total_load_kw'], d.solution['losses_kw'])); print('title:', w2.windowTitle()); print('clean:', w2.undo_stack.isClean())"
```

Replace `REPLACE_WITH_TEMP_PATH` with the path the first block printed (use
**backslashes doubled**, e.g. `C:\\Users\\you\\AppData\\Local\\Temp\\v13b`).

**Expect.** Exactly this, line for line:

```
open ok: True
symbols 40 wires 41
saved: True 36542 bytes
opened: True
script identical: True
symbols2 40
buses 16 elements 32
load 3466.0 kW  losses 112.4 kW
title: demo.circuit.json - PowerCopilot
clean: True
```

The byte count may differ by a few bytes. `script identical: True` may **not**.

**If it differs.**
- `open ok: False` — the circuit file could not be read. Paste the Message Log line.
- `script identical: False` — the reopened drawing produced a *different OpenDSS
  script*. That is the exact bug this step exists to prevent. Paste the output.
- Different `buses`/`elements`/`load`/`losses` — the drawing changed meaning across
  a save. Paste the output; do not "fix" it by loosening anything.
---

## Check B — the same thing through the menus, with your own hands

**Goal.** Prove the buttons a person actually clicks do what their names say.

**Do.**

```powershell
.\.venv\Scripts\python.exe main.py circuits\13Bus\IEEE13Nodeckt.dss
```

1. Wait for the feeder to draw.
2. Look at the title bar. It should read **`IEEE13Nodeckt.dss - PowerCopilot`**.
3. Choose **Study > Compile**. The Message Log should say
   `Compiled: 16 buses, 32 elements`.
4. Drag one symbol a short distance. The title bar should now show an **asterisk**:
   `IEEE13Nodeckt.dss* - PowerCopilot`. That asterisk means "unsaved changes".
5. Press **Ctrl+Z**. The asterisk should disappear again.
6. **File > Save Project As...**, save to your Desktop as `my-feeder.circuit.json`.
   The title should become `my-feeder.circuit.json - PowerCopilot`, with **no**
   asterisk.
7. **File > Open Project...**, pick some other file, then reopen
   `my-feeder.circuit.json`. The drawing must come back identical.

**Expect.** Each step behaves as written, and step 4's asterisk appears and
disappears exactly as described.

**If it differs.** If the asterisk never appears, the window is not tracking
edits — paste the Message Log and the title's exact text. If **Save Project
As...** is missing from the File menu, you are running an older copy.

---

## Check C — the unsaved-changes question

**Goal.** Prove you are asked before unsaved work is thrown away, and that you
can save instead of losing it.

**Do.** With the program from check B open, change the canvas (drag a symbol),
then choose **File > Open Project...** and pick any file.

**Expect.** A box titled **"Unsaved changes"** with exactly three buttons:
**Save**, **Discard**, **Cancel**. **Cancel** has the focus outline. Choosing
**Cancel** leaves the drawing exactly as it was, and the Message Log says
`Open Project cancelled - the canvas was not changed`.

**If it differs.** Only two buttons, or no box at all, means the prompt is the old
one — you are running an older copy. Paste what you saw.

---

## Check D — a broken project file must not touch your drawing

**Goal.** Prove that a file the program cannot read is refused cleanly instead of
half-loading and damaging what is on screen.

**Do.**

```powershell
notepad "$env:TEMP\v13b\broken.circuit.json"
```
---

## Check E — the independent check: does the feeder still give the right numbers?

**Goal.** Confirm the answer PowerCopilot produces is the answer the circuit file
itself produces. **This check does not use PowerCopilot's saving code at all.**

**Do.**

```powershell
.\.venv\Scripts\python.exe main.py --selfcheck circuits\13Bus\IEEE13Nodeckt.dss
```

**Expect.** These lines, unchanged from the very first build of this program:

```
Total Load: 3466.0 kW
Losses: 112.4 kW
SELFCHECK: PASS
```

**If it differs.** Any difference at all means the electrical model moved, which
step 13b must never do. Stop and paste the whole output.

---

## Check F — the one number computed by hand

**Goal.** Check one voltage against arithmetic worked out outside this program,
with no OpenDSS and no PowerCopilot code involved.

**Do.**

```powershell
.\.venv\Scripts\python.exe tools\verify_hand_calc.py
```

**Expect.** The last line reads:

```
FINAL: LoadBus voltage = 0.960256 pu (pre-registered 0.960256, match: True)
```

**If it differs.** `match: False` means the engine's answer has moved away from the
arithmetic. Paste the whole output.

---

## Check G — the whole test suite

**Goal.** Prove nothing anywhere else broke.

**Do.**

```powershell
.\.venv\Scripts\python.exe -m pytest
```

**Expect.** The last line is:

```
823 passed, 3 skipped
```

The number of passing tests must **never go down** unless a feature was removed on
purpose.

**If it differs.** Paste the names of the failing tests.

Type `{ this is not json` , save, and close Notepad. Then in the program choose
**File > Open Project...** and pick that file.

**Expect.** The drawing is **completely unchanged**, and the Message Log contains
a line beginning `Open Project failed:` that names `broken.circuit.json`.

**If it differs.** If anything on the canvas moved, or half the feeder vanished,
that is a real bug — paste the Message Log and describe the canvas before and
after.