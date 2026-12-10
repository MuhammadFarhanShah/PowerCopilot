# Step 11 - Compile, Solve, and the results overlay

**Goal.** You draw a circuit, press Compile and Solve, and the voltages that appear
on the drawing are the ones a hand calculation says they should be.

---

## Check A - the whole overlay suite

**Goal.** Proves the badges, the script that is sent, and the clearing behaviour.

**Do.** From the repo root:

```powershell
.\.venv\Scripts\python.exe -m pytest tests\test_overlays.py
```

**Expect:** `18 passed`.

**If it differs:** paste the failing test name. A failure in
`test_the_drawn_two_bus_reproduces_the_hand_calculation` means the engine is no
longer answering the circuit you drew - read the printed number against the
pre-registered pair before changing anything.

---

## Check B - the drawn circuit matches the hand calculation

**Goal.** Proves the number on the badge is the engine's, not the overlay's guess.

**Do.**

```powershell
.\.venv\Scripts\python.exe -m pytest -k "two_bus or hand_calc"
```

**Expect:** `4 passed, 654 deselected`.

**If it differs:** a failure here is a real numerical disagreement, not a flaky test.

---

## Check C - the independent check (no code in common)

**Goal.** Proves the expected voltage without using this program at all.

**Do.**

```powershell
.\.venv\Scripts\python.exe tools\verify_hand_calc.py
```

**Expect** the last two lines:

```
SourceBus voltage       0.992093 pu   angle -1.704366 deg
FINAL: LoadBus voltage = 0.960856 pu (pre-registered 0.960856, match: True)
```

This tool does complex arithmetic by hand and imports nothing from `core/` or
`app/`. It is the only number in this step that is not produced by the same engine
the badge is measured against.

**If it differs:** the pre-registered pair in `docs/CHECKLIST.md` has moved. Do not
adjust the test to match - find out which one is wrong first.

---

## Check D - by hand: solve the two-bus circuit and read the badges

**Goal.** Proves the milestone on screen, by clicking.

**Do.**

1. Clear any inherited offscreen flag first, or no window appears:
   `Remove-Item Env:\QT_QPA_PLATFORM -ErrorAction SilentlyContinue`
2. Start the program: `.\.venv\Scripts\python.exe main.py`
3. Click **Source**, click the canvas. Click **Bus** twice, clicking twice more.
4. Click **Load**, click below the second bus.
5. With **Wire** armed: click bus 1's left terminal then the source's terminal.
6. Arm **Line** (the toolbar button, not the palette). Click bus 1's right terminal,
   then bus 2's left terminal.
7. With **Wire** armed: click bus 2's tap terminal, then the load's top terminal.
8. Click the source. Set **Base kV** to `4.16`, **Source r1** to `0.1`,
   **Source x1** to `0.5`.
9. Click the load. Set **kW** to `1000`, **kvar** to `0`, **kV** to `4.16`,
   **Power factor** to `1`, **Model code** to `1`.
10. Choose **Study > Compile**, then **Study > Solve** (no keyboard shortcuts —
    the owner removed them).

**Expect:** a badge reading `0.9921 pu*` over the first bus and `0.9609 pu*` over
the second, and the Message Log reading `Load 1000.0 kW   Losses 31.3 kW` and
`Voltages: lowest 0.9609 pu at ..., highest 0.9921 pu at ...`.

**If it differs:** getting **0.9341** on the load bus means **Power factor** is still
`0.95`, the dock's default. The hand calculation uses a pure resistance, so 0.95 is a
different circuit, not a bug. The `*` on each badge is normal: it marks a bus the
model treats as estimated.

---

## Check E - badges must not survive the circuit they described

**Goal.** Proves a stale result cannot sit on a changed drawing.

**Do.** With the solved two-bus on screen: select the source and press **Delete**.

**Expect:** both badges disappear immediately.

**If it differs:** run **Study > Compile** again - the overlay is cleared before
every recompile, so a second solve is always trustworthy. Report it either way: a badge
that outlives its circuit is the failure this step is most able to hide.

---

## Check F - nothing else broke

**Goal.** Proves steps 1-10 and the engine are untouched.

**Do.**

```powershell
.\.venv\Scripts\python.exe -m pytest
.\.venv\Scripts\python.exe main.py --selfcheck circuits\13Bus\IEEE13Nodeckt.dss
```

**Expect:** `655 passed, 3 skipped`, then `Buses: 16`, `Elements: 38`,
`Total Load: 3466.0 kW`, `Losses: 112.4 kW`, `SELFCHECK: PASS`.

**If it differs:** any other self-check number is a stop-and-report condition. Step 11
must not change the engine.