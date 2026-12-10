# Verify: AI circuit changes survive Compile and Solve

## Goal

Confirm that an applied AI fix becomes part of the drawing and remains there after the GUI recompiles and solves it.

## Check 1 — Apply a fix in the GUI

### Goal

Prove that an AI-applied circuit change remains in the drawing after Compile and Solve.

### Do

1. Open `circuits\13Bus\IEEE13Nodeckt.dss` in PowerCopilot.
2. In the AI Assistant, select Groq and ask: `Fix the overvoltage at bus rg60 and apply the fix.`
3. Wait for the AI to report that its fix is part of the drawing.
4. Choose **Study > Compile**, then **Study > Solve**.
5. Inspect the OpenDSS script panel and the bus-voltage results.

### Expect

- The message log says `The AI's fix is now part of your drawing`.
- After Compile and Solve, the script still contains regulator taps `reg1=8`, `reg2=5`, and `reg3=8` and has those controls disabled.
- The 13-bus result converges with 0 voltage violations and a maximum voltage of about **1.0498 pu** (±0.001 pu).

### If it differs

- If the AI reports a dry run, ask it to apply the fix before compiling.
- If the message says the AI change was not saved to the drawing, copy that message and the skill report.
- If Compile or Solve restores the old violating voltage, copy the script lines for the three RegControls and the bus-voltage results.

## Check 2 — Regression tests

### Goal

Prove that mutating skills and tools persist their represented changes through a fresh compile and solve.

### Do

From the repository root, run:

```powershell
.\.venv\Scripts\python.exe -m pytest tests\test_ai_drawing_adoption.py tests\test_ai_shunt_kv.py tests\test_ai_dock_in_editor.py
```

### Expect

The command exits successfully and reports **34 passed**.

### If it differs

Copy the full failing test name and traceback; do not treat a failing persistence check as a successful AI fix.

## Check 3 — Independent tap calculation

### Goal

Check the physical tap ratios independently of PowerCopilot and its tests.

### Do

In PowerShell, calculate the tap ratios from the standard IEEE-13 regulator step of 0.00625:

```powershell
$tapPositions = @(8, 5, 8)
$tapPositions | ForEach-Object { "{0:F5}" -f (1 + $_ * 0.00625) }
```

### Expect

PowerShell prints:

```text
1.05000
1.03125
1.05000
```

These are the ratios represented by `reg1=8`, `reg2=5`, and `reg3=8`; the manual calculation does not use PowerCopilot or its tests.

### If it differs

Check that the tap positions were entered as `8, 5, 8` and that PowerShell used a decimal point in `0.00625`.
