# AI Skills — plain-language guide

**What a skill is.** A skill is one automated job the AI can run on your loaded
power circuit — for example, "find every voltage problem" or "add capacitors to
fix low voltage." All five skills live in `core/skills/` and are run through a
single gateway called `run_skill`. None of them is a standalone button or tool;
the AI picks the right skill and runs it for you.

**Two types:**

- **Read-only skills** study the circuit and leave it exactly as it was.
- **Fix skills** can change the circuit, but only after testing every change
  safely (trial → check → keep or undo). They have a dry-run mode that tests
  without changing anything.

---

## The five skills

### 1. Overvoltage Mitigation — "voltage is too high; fix it"
Finds a bus where voltage is above the safe limit and fixes it with the smallest
change possible, trying in order: adjust regulator taps → add a shunt reactor →
turn down or switch off a capacitor. Every fix is safety-checked against the
whole circuit before it is kept.

- **You give:** which bus to fix (optional — the AI picks the worst one if you
  don't say), and whether to apply the change (default: yes).
- **Changes circuit?** Yes — but dry-run mode tests without changing anything.
- **You get:** what was changed, before/after voltages, whether it succeeded,
  and what to try next if it could not fully fix the problem.

### 2. Voltage Violation Analysis — "where are the voltage problems?"
Scans the whole circuit, lists every voltage violation (too high or too low),
names a likely cause for each one (for example: heavy load at the end of a long
line, a capacitor turned off, solar feeding power backward), tries out possible
fixes, and ranks them by how well they work.

- **You give:** one bus to focus on (optional), maximum number of fixes to try
  (1–100).
- **Changes circuit?** No. Every trial is undone afterward; the circuit is
  identical before and after.
- **You get:** a ranked list of fixes, how many violations each clears,
  before/after losses, and which skill to use next.

### 3. Capacitor Placement Optimization — "where should capacitors go?"
Picks the best places and sizes for capacitor banks to fix low voltage and/or
cut power losses. It compares many combinations of location × standard sizes
(150–1800 kVAR) and keeps the best one.

- **You give:** goal (fix violations / cut losses / both), total kVAR budget,
  maximum number of banks, which buses to consider (optional), apply or not.
- **Changes circuit?** Yes — dry-run mode available.
- **You get:** recommended locations and sizes, before/after violation counts
  and losses, and whether the fix was verified.

### 4. Daily Voltage Study — "how does voltage behave over 24 hours?"
Runs the circuit hour-by-hour using a load profile (for example, a residential
day), then reports when and where voltage goes out of bounds, the worst bus and
hour, min/max voltage, energy, losses, and peak demand.

- **You give:** load profile name, number of hours (default 24), step in
  minutes (default 60), which loads to include (optional).
- **Changes circuit?** No. The circuit is restored to its original state after
  the study.
- **You get:** violation windows, worst bus/hour, summary statistics, and a
  stored result you can export.

### 5. DER Hosting Capacity — "how much solar can this bus take?"
Answers how much generator or solar power can connect at a bus before voltage
problems start. It tests small and large sizes (up to 5000 kW) at light and
peak load, checks for violations and overloaded equipment, and reports the
largest safe size.

- **You give:** the bus (required), a size to test in kW (optional — if left
  out, the AI searches for the max), generator or solar.
- **Changes circuit?** Yes — the tested DER is left connected on a successful run; cancelled or failed runs are undone.
- **You get:** max safe size in kW, what limits it (voltage or equipment
  loading), the worst bus, and whether bigger sizes behave unpredictably.

---

## Quick reference

| Skill | What it does | Changes circuit? | Dry-run? |
|---|---|---|---|
| Overvoltage Mitigation | Fixes one high-voltage problem | Yes | Yes |
| Voltage Violation Analysis | Finds all voltage problems + fixes | No | N/A |
| Capacitor Placement | Best capacitor spots and sizes | Yes | Yes |
| Daily Voltage Study | 24-hour voltage behavior | No | N/A |
| DER Hosting Capacity | Max safe solar/generator at a bus | Yes | N/A |

---

## How it works, in one sentence

You load a circuit, the AI chooses a skill, `run_skill` runs it safely (fix
skills test changes first and undo anything that fails), and you get a plain
result you can act on or export.
