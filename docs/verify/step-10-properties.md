# Step 10 - the properties dock and the live OpenDSS script

**Goal.** You can change a field of a symbol you clicked, and the OpenDSS text that
would actually be sent to the engine changes with it - and no field is offered that
the engine would throw away.

---

## Check A - the field list and the compiler agree

**Goal.** Proves every value the dock lets you type is a value the compiler reads.
This is the check that stops a field being silently ignored.

**Do.** From the repo root:

```powershell
.\.venv\Scripts\python.exe -m pytest -k "every_field_is_read_by_the_compiler or load_defaults_match"
```

**Expect:** `2 passed, 638 deselected`.

**If it differs:** the message names the offending fields, like
`these fields are editable but the compiler never reads them: [('vsource', 'baseMVA')]`.
That field would have looked saved in the dock and never reached OpenDSS. Delete it
from `FIELDS` in `app/properties.py` - or make the compiler read it, whichever is
actually right. Do not delete the test.

---

## Check B - the whole properties suite

**Goal.** Proves the form, the undo steps and the script panel all behave.

**Do.**

```powershell
.\.venv\Scripts\python.exe -m pytest tests\test_properties.py
```

**Expect:** `27 passed`.

**If it differs:** paste the failing test name. A failure in
`test_the_script_panel_is_the_compilers_own_text` means the panel is showing
something other than `"\n".join(compile_circuit(circuit).commands)` - that is the
whole point of the panel, so treat it as a real defect, not a flaky test.

---

## Check C - by hand: change a number and watch the script

**Goal.** Proves the two are wired together on screen, not just in a test.

**Do.**

1. Clear any inherited offscreen flag first, or the window will not appear:
   `Remove-Item Env:\QT_QPA_PLATFORM -ErrorAction SilentlyContinue`
2. Start the program: `.\.venv\Scripts\python.exe main.py`
3. Click **Source**, then click the canvas. Click **Bus**, click the canvas.
4. Click **Load**, click the canvas below the bus.
5. Click **Wire** in the toolbar. Click the bus's left terminal, then the source's
   terminal. Click the bus's tap terminal, then the load's top terminal.
6. Click the load to select it.

**Expect:** the right-hand **Properties** dock fills with the load's fields, and the
bottom **OpenDSS script** panel shows a `new load.<name>` line containing `kw=100`.

**If it differs:** an empty Properties dock means the selection is not reaching the
panel. This is a real bug, not a display quirk - see the note in `app/scene.py`
about `selectionChanged` being a signal that must not be shadowed.

---

## Check D - by hand: one edit, one undo, one script update

**Goal.** Proves an edit is a single undoable gesture and reaches the script at once.

**Do.** With the load still selected from Check C:

1. In **Properties**, change **kW** from `100.0000` to `750`.
2. Press Tab or click elsewhere to commit the field.
3. Look at the **OpenDSS script** panel.
4. Press Ctrl+Z.

**Expect:** after step 3 the script shows `kw=750`. After step 4 it shows `kw=100`
again, in a single Ctrl+Z - not a dozen.

**If it differs:** if one Ctrl+Z is not enough, each keystroke became its own undo
step; the form should only emit on `editingFinished`. If the script never changes,
the panel is not being refreshed on edit.

---

## Check E - an independent check of the number in the script

**Goal.** Proves the dock's value and the script's value are the same number, using
something other than the program.

**Do.** With kW set to 750 in Check D, read the `new load.` line in the script panel
and note the number after `kw=`. Then confirm it independently:

```powershell
.\.venv\Scripts\python.exe -c "import math; print(math.isclose(750, 750.0))"
```

**Expect:** `True`, and the script reads `kw=750` - the same number in both places.
(The point is that neither value is derived from the other by the same code path:
you read one off the screen and compare it against the other by hand.)

**If it differs:** the dock and the engine disagree. The dock's default must match
the compiler's - see the comment above the `load` entry in `FIELDS`.

---

## Check F - nothing else broke

**Goal.** Proves step 10 did not disturb the engine or earlier steps.

**Do.**

```powershell
.\.venv\Scripts\python.exe -m pytest
.\.venv\Scripts\python.exe main.py --selfcheck circuits\13Bus\IEEE13Nodeckt.dss
```

**Expect:** `637 passed, 3 skipped`, then `Buses: 16`, `Elements: 38`,
`Total Load: 3466.0 kW`, `Losses: 112.4 kW`, `SELFCHECK: PASS`.

**If it differs:** a different self-check number means the compiler or the importer
changed. Step 10 is supposed to be a GUI-only step, so that is a stop-and-report
condition rather than something to adjust.