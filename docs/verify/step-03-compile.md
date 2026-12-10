# Step 3 — Compile from text: verification guide

Written for a person who is **not** a developer. Run every command from the repo root
(`C:\Users\mfarh\Desktop\FirstPrototype`) in PowerShell, one at a time. Every command in this file
was run and observed by the writer before the guide was committed, and the outputs below are
exactly what you should see (only timings may vary). Check **B** is independent of the code under
test: it compares against a hand calculation that imports no OpenDSS and no project code.

Each check has four parts:

- **Goal** — what the check proves, in one plain sentence.
- **Do** — the exact PowerShell command (copy-paste).
- **Expect** — the exact output or number, with the tolerance stated.
- **If it differs** — what it means and what to paste back to the AI.

**What this step added:** `CircuitSession.compile_project()` and `CircuitSession.compile_script()`
compile a drawn circuit — or any OpenDSS script text — **in memory, without writing a single
file**, using the validator from step 2 and the emitter from step 1.

---

## A. The same circuit, compiled from text vs loaded from a file

**Goal:** prove a drawn circuit compiled in memory produces exactly the same numbers as the same
circuit loaded from its `.dss` file.

**Why there is no temporary file at all** (measured before this code was written): the emitted
script contains a `~` continuation line (the source's impedance on the line after `New Circuit.`).
Feeding the 13 lines one by one through OpenDSS's text interface applies that continuation
correctly — the numbers are identical to loading the file, and **dropping** the `~` line visibly
changes the answer (SourceBus 0.999851 pu instead of 0.992093 pu). So the in-memory path needs no
file, no temp directory and no working-directory change.

**Do — in this order:**

```powershell
$a = .\.venv\Scripts\python.exe tools\show_result.py circuits\demo\two_bus_emitted.dss
```

```powershell
$b = .\.venv\Scripts\python.exe tools\compile_demo.py
```

```powershell
Compare-Object $a $b
```

**Expect:** `Compare-Object` prints exactly this table and nothing else:

```text
InputObject                                                     SideIndicator
-----------                                                     -------------
project: project 'TwoBus'  (compiled from text, load 1000.0 kW) =>
file: circuits\demo\two_bus_emitted.dss                         <=
```

Those are the **only** two lines that differ — the provenance line (one tool loaded a file, the
other compiled a project). Every number line below it is identical: `converged: True`,
`total_load_kw: 1000.000`, `losses_kw: 31.294315`, SourceBus **0.992093 pu** on all three phases,
LoadBus **0.960857 pu** at **-4.484005 deg**. To ask for a strict "no differences" answer, run
`Compare-Object ($a | Select-Object -Skip 1) ($b | Select-Object -Skip 1)` — it prints nothing.

**If it differs:** paste both `$a` and `$b` in full. Any extra line is a real divergence between
the file path and the text path.



---

## B. The independent number (this check does not use the project's own code)

**Goal:** prove the compiled voltage is right by comparing it with a hand calculation written
from formulas — no OpenDSS, no project imports.

**Do — four commands:**

```powershell
.\.venv\Scripts\python.exe tools\verify_hand_calc.py
```

```powershell
.\.venv\Scripts\python.exe tools\compile_demo.py
```

```powershell
.\.venv\Scripts\python.exe tools\verify_hand_calc.py --kw 2000
```

```powershell
.\.venv\Scripts\python.exe tools\compile_demo.py --kw 2000
```

**Expect:**

| Run | Hand calculation | Engine (compiled from text) | Agreement |
|---|---|---|---|
| 1000 kW | `FINAL: LoadBus voltage = 0.960856 pu (pre-registered 0.960856, match: True)` | `bus loadbus … phase 1: 2307.764529 V   0.960857 pu   angle -4.484005 deg` | **1e-6 pu** |
| 2000 kW | `FINAL: LoadBus voltage = 0.910087 pu (kw=2000.0, pre-registered 0.910087, match: True)` | `bus loadbus … phase 1: 2185.830202 V   0.910089 pu   angle -9.502069 deg` | **2e-6 pu** |

Tolerance **1e-5 pu** on both. The 2000 kW hand-calculation number (0.910087 pu) was recorded in
`docs/CHECKLIST.md` **before** any of this code was written, so it is a prediction, not a fit.
Read the physics if you want to sanity-check the direction: doubling the load doubles the current
through the unchanged line and source impedance, so the load-bus voltage must **drop**
(0.960857 → 0.910089 pu, about -0.05). If it went up, something is wrong.

**If it differs:** paste all four outputs. A disagreement larger than 1e-5 pu means the compiled
circuit is not the circuit the hand calculation describes — stop and report.

---

## C. A project that fails validation — the good circuit must survive

**Goal:** prove a broken drawing is refused **before** anything is compiled, so the circuit you
already have stays loaded and solvable.

**Do:**

```powershell
.\.venv\Scripts\python.exe tools\compile_demo.py --broken
```

**Expect:** the first block is the normal report (LoadBus 0.960857 pu), then:

```text
--- now compiling an INVALID project (line length 0) ---
compile rejected: [error] INVALID_VALUE: Line 'Line1' length must be a positive number (got 0) (subject: Line 'Line1')
engine untouched by the rejected compile: True (circuit still live: True)
--- voltages after the rejected compile (must be unchanged) ---
```

followed by a second full report in which **every per-unit voltage is unchanged**
(SourceBus 0.992093 pu, LoadBus 0.960857 pu on all three phases, both at the 6th digit).

One honest caveat: `losses_kw` in the second block reads **31.294338** instead of 31.294315, and
the volts/angles may move in the 5th–6th decimal (2307.764486 V, -4.484007 deg). That is the power


---

## D. A script OpenDSS rejects — a clean message and a defined state

**Goal:** prove a compile error comes back as one readable line (never a traceback) and leaves the
session in the state that was written down in advance.

**Do — copy this whole block (it feeds a deliberately broken script to the compiler):**

```powershell
@'
from core.builder.emit import emit_script
from core.session import CircuitSession
from tools.emit_demo import two_bus_project
s = CircuitSession()
bad = emit_script(two_bus_project()) + "New Line.Broken notaprop=1 bus1=SourceBus.1.2.3 bus2=LoadBus.1.2.3\n"
r = s.compile_script(bad)
print("ok:", r.ok)
print("errors:", r.errors)
print("is_loaded:", s.is_loaded)
print("session.errors:", s.errors)
try:
    s.get_data()
except RuntimeError as exc:
    print("get_data ->", exc)
'@ | .\.venv\Scripts\python.exe -
```

**Expect:** exactly this, five lines, no traceback:

```text
ok: False
errors: ['Unknown parameter "notaprop" (value "1") for object "Line.broken"']
is_loaded: False
session.errors: ['Unknown parameter "notaprop" (value "1") for object "Line.broken"']
get_data -> No circuit is loaded
```

**The state after a failed compile, stated in advance** (also in `docs/CHECKLIST.md` step 3): the
engine is cleared again and holds an **empty** circuit, the session reports **no circuit loaded**,
and the one-line OpenDSS message is kept in `session.errors`. The previous circuit is deliberately
*not* kept: a diagram whose voltages no longer exist in the engine would be worse than an honest
empty state.

**If it differs:** paste the whole output. A traceback, a different message, or `is_loaded: True`
are all bugs.

---

## E. Nothing is written to disk

**Goal:** prove compiling from text touches no file — not in the repo, not in the temp directory.

**Do — in this order:**

```powershell
$before = (Get-ChildItem $env:TEMP -File).Count
.\.venv\Scripts\python.exe tools\compile_demo.py | Out-Null
$after = (Get-ChildItem $env:TEMP -File).Count
"temp files before: $before  after: $after"
```

```powershell
git status --short
```

**Expect:** `temp files before: 341  after: 341` — **the same number** (the exact count depends on
your machine; what matters is that it does not change; a difference of ±1 from another program
running at the same time is not this step's doing). `git status --short` prints **nothing**: no new
file, no modified file.

**If it differs:** paste both outputs. A changed temp count plus a file appearing in the repo means


---

## F. Regression — nothing that already worked broke

### F1. Full test suite

**Do:** `.\.venv\Scripts\python.exe -m pytest`

**Expect:** last line **`262 passed, 3 skipped in <seconds>`** — 253 from before this step plus the
9 new ones; the test count must never go down. Do not add `-q` (`pytest.ini` already has it).

**If it differs:** paste the last 15 lines.

### F2. Only the new tests

**Do:** `.\.venv\Scripts\python.exe -m pytest tests\test_compile.py`

**Expect:** last line `9 passed in <seconds>`.

**If it differs:** paste all output.

### F3. The application's own self-check

**Do:** `.\.venv\Scripts\python.exe main.py --selfcheck circuits\13Bus\IEEE13Nodeckt.dss`

**Expect:** the usual table and the last line **`SELFCHECK: PASS`** (the two `QFontDatabase` lines
about missing fonts are normal on this machine and appear in every step's guide).

**If it differs:** paste the whole output.

### F4. The reference circuit file is untouched

**Do:** `git hash-object circuits\13Bus\IEEE13Nodeckt.dss`

**Expect:** `9b820a45901017944b17bedac7d1edccbac5e731` — exact match, zero tolerance.

**If it differs:** paste `git status --short circuits/13Bus/`.

### F5. The 13-bus file path still reports the same extremes

**Goal:** prove `load_path` (which this step did not change) still loads and solves the reference
circuit to the values fixed in advance: **min 0.9608 pu at bus 611, max 1.0560 pu at rg60**.

**Do — copy this whole block:**

```powershell
@'
from core.session import CircuitSession
s = CircuitSession()
s.load_path(r"circuits\13Bus\IEEE13Nodeckt.dss")
s.solve()
d = s.get_data()
lo = min(d.buses, key=lambda b: b.voltage_pu_min)
hi = max(d.buses, key=lambda b: b.voltage_pu_max)
print(f"buses: {len(d.buses)}")
print(f"min: {lo.name} {lo.voltage_pu_min:.4f}")
print(f"max: {hi.name} {hi.voltage_pu_max:.4f}")
'@ | .\.venv\Scripts\python.exe -
```

**Expect:**

```text
buses: 16
min: 611 0.9608
max: rg60 1.0560
```

Tolerance **0.0001 pu** on both numbers (they are printed to 4 decimals).

**If it differs:** paste the whole output plus the F1 line.

### F6. The three step-3 commits, in the right order

**Do:** `git log --oneline -5`

**Expect:** the newest three lines are the guide commit, then the code, then the pre-registration:

```text
<hash> docs: record the step-3 report and verification guide   (this guide's commit)
<hash> feat(session): compile a script string or a validated project in memory
<hash> docs: pre-register the step-3 compile-from-text behaviour and expected numbers
<hash> docs: mark checklist step 2 PASS, re-plan the remaining steps, and log it
<hash> docs: pre-register the step-2 validator rules, test circuits and expected numbers
```

The code commit is `6dcaebc`, 5 files, 460 insertions / 27 deletions
(`core/session.py` +103, `tests/test_compile.py` 213, `tools/compile_demo.py` 82, plus the
formatter extraction in `tools/show_result.py` and `--kw` in `tools/verify_hand_calc.py`).

**If it differs:** paste the whole `git log --oneline -5`.

---

## G. What step 3 does NOT do yet (out of scope)

- **No full results extraction.** `get_data()` still returns the existing summary snapshot;
  per-phase currents, element powers and loss breakdowns are checklist **step 4**.
- **`main.py --selfcheck` still uses the old path** — it is rewired through `CircuitSession` in
  **step 4**, not here.
- **No GUI.** Nothing in `app/` calls `compile_project` yet; the ETAP-style window, palette,
  canvas, symbols, wiring, properties/live-script panels and solve-on-drawing are steps 5–10.
- **No MCP tool** exposes the validator, the emitter or the compile path yet.
- **The validator and emitter are still not called by the application** — only by their own tests
  and the `tools/` helpers. Step 3 added the one place that will call them, and nothing calls it.
- **Only Tier 1 components** (Source, Bus, Line, Load); no transformers, capacitors or generators,
  so a kV step change still reports "use a Transformer, which is not available yet".
- **No save/load of drawn projects** (step 12) and no undo/redo (step 6).

something was written — report it before any PASS.

flow solver re-converging from a warm start, not a changed circuit — the per-unit values, which are
what the circuit means, are identical. Tolerances: per-unit values exact to 1e-6, losses within
0.001 kW, volts/angles within 5e-5 V / 1e-5 deg.

**If it differs:** paste the whole output. Two or more errors, or a changed per-unit voltage, means
the rejected project still reached the engine — that is a real bug, report it.
