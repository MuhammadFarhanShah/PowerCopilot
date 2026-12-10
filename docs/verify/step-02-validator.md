# Step 2 — Validator: verification guide

Written for a person who is **not** a developer. Run every command from the repo root
(`C:\Users\mfarh\Desktop\FirstPrototype`) in PowerShell, one at a time. Every command in this file
was run and observed by the writer before the guide was committed, and the outputs below are
exactly what you should see (only timings may vary). Check **A** is independent of the project's
own tests: you derive the expected messages yourself, from the written rules, before any code runs.
Checks B–D are the emitter check, the sensitivity check and the repo-state facts.

Each check has four parts:

- **Goal** — what the check proves, in one plain sentence.
- **Do** — the exact PowerShell command (copy-paste) or the exact clicks.
- **Expect** — the exact output or number, with the tolerance stated.
- **If it differs** — what it means and what to paste back to the AI.

**What a validator is:** it reads a drawn circuit and lists what is wrong with it, without touching
anything. Each message has a **severity** — `error` (the circuit cannot be solved as drawn) or
`warning` (unusual but survivable) — and a short **code** (the rule's name).

---

## A. Predict first, then run the validator

**Goal:** prove the validator's messages are exactly what the written rules demand, by deriving
them yourself before you see any output.

### A1. The eleven rules in plain words

| Code | Severity | Fires when |
|---|---|---|
| `NO_SOURCE` | error | the circuit has no source (the grid feed) |
| `UNKNOWN_BUS` | error | an element is wired to a bus that does not exist |
| `ISLAND` | error | a bus cannot be reached from the source through lines |
| `DUPLICATE_BUS` | error | two buses whose names differ only in capital letters |
| `DUPLICATE_ELEMENT` | error | two lines (or two loads) with names that differ only in capital letters |
| `BASE_KV_MISMATCH` | error | a line joins buses at different voltage levels (needs a Transformer, not available yet) |
| `INVALID_VALUE` | error | a required number is missing, zero or negative (line `length`, `r1`, `x1`; load `kw`, `kv`) |
| `PHASE_MISMATCH` | error | an element's phase count does not match the nodes its bus offers, or a bus lists a node that cannot exist |
| `LOAD_KV_MISMATCH` | **warning** | a load is declared at a different kV than its bus |
| `NO_LOADS` | **warning** | the circuit has no loads at all |
| `SELF_LOOP` | error | a line is drawn from a bus back to that same bus |

### A2. The six circuits the tool prints — write down your predictions FIRST

Do not run anything yet. Read each definition and write down what you expect the tool to print,
using the rules above:

| # | Circuit | Definition in plain words |
|---|---|---|
| 1 | `Valid` | the step-1 demo: SourceBus and LoadBus, both 4.16 kV; a 4.16 kV source on SourceBus; one 1-mile line from SourceBus to LoadBus; one 1000 kW load at 4.16 kV on LoadBus |
| 2 | `NoSource` | SourceBus and LoadBus, both 4.16 kV; the same 1-mile line and the same 1000 kW load at 4.16 kV on LoadBus; **NO source anywhere** |
| 3 | `Island` | the demo, plus a third bus **OrphanBus** (4.16 kV) that nothing is connected to |
| 4 | `KvMismatch` | SourceBus 4.16 kV with the source; **LoadBus 13.8 kV**; one 1-mile line joining them; one 1000 kW load declared at **13.8 kV** on LoadBus |
| 5 | `DuplicateName` | the demo, but the line is added **twice**: `Line1` and `LINE1`, both from SourceBus to LoadBus with identical values |
| 6 | `LoadKvWarning` | the demo, but the load is declared at **13.2 kV** while its bus LoadBus is 4.16 kV |

**Prediction worksheet** (fill in before running): #1 ______ issues · #2 ______ issues ·
#3 ______ issues · #4 ______ issues · #5 ______ issues · #6 ______ issues, and the last one is an
error or a warning?

Two rules of thumb: a **bus nothing is connected to** is still a bus and still gets checked (that
is why `Valid` can have three buses without any warning about the load count changing); and a
**warning does not stop the circuit**, it just points at something odd.



### A3. Now run the tool and compare

**Do:**

```powershell
.\.venv\Scripts\python.exe tools\validate_demo.py
```

**Expect** — exactly this output (blank lines between circuits are part of it):

```text
=== 1/6 Valid ===
Definition: the step-1 demo: SourceBus and LoadBus, both 4.16 kV; a 4.16 kV source on SourceBus; one 1-mile line from SourceBus to LoadBus; one 1000 kW load at 4.16 kV on LoadBus
Issues: none

=== 2/6 NoSource ===
Definition: SourceBus and LoadBus, both 4.16 kV; the same 1-mile line and the same 1000 kW load at 4.16 kV on LoadBus; NO source anywhere
Issues (1):
  [error] NO_SOURCE: project 'NoSource' has no source (subject: NoSource)

=== 3/6 Island ===
Definition: the demo, plus a third bus OrphanBus (4.16 kV) that nothing is connected to
Issues (1):
  [error] ISLAND: bus 'OrphanBus' is not reachable from the source (subject: Bus 'OrphanBus')

=== 4/6 KvMismatch ===
Definition: SourceBus 4.16 kV with the source; LoadBus 13.8 kV; one 1-mile line joining them; one 1000 kW load declared at 13.8 kV on LoadBus
Issues (1):
  [error] BASE_KV_MISMATCH: Line 'Line1' connects buses at different base kV (4.16 vs 13.8); use a Transformer, which is not available yet (subject: Line 'Line1')

=== 5/6 DuplicateName ===
Definition: the demo, but the line is added twice: Line1 and LINE1, both from SourceBus to LoadBus with identical values
Issues (1):
  [error] DUPLICATE_ELEMENT: duplicate line name 'LINE1'; OpenDSS matches element names case-insensitively (subject: Line 'LINE1')

=== 6/6 LoadKvWarning ===
Definition: the demo, but the load is declared at 13.2 kV while its bus LoadBus is 4.16 kV
Issues (1):
  [warning] LOAD_KV_MISMATCH: Load 'Load1' kv=13.2 does not match bus 'LoadBus' base kV 4.16 (subject: Load 'Load1')

```

**What each line means:** `=== n/6 Name ===` is the circuit being shown; the `Definition:` line is
the circuit in words; `Issues: none` means nothing is wrong; `Issues (N):` is followed by one line
per problem, formatted `[severity] CODE: message (subject: which thing)`. Exact match, zero
tolerance on the counts (1 issue each for circuits 2–6, none for circuit 1) and on the words.

**If it differs:** paste (a) your predictions from A2 and (b) the whole output. If a circuit shows
more issues than you predicted, the extra message is a rule you did not apply; if it shows fewer,
the validator is missing something. Both must be resolved before a PASS.

---

## B. The emitter is untouched, and the valid circuit really has no issues

**Goal:** prove that adding the validator changed nothing about the emitted script — the pinned
demo file is regenerated byte for byte and stays clean in git.

**Do — in this order:**

```powershell
.\.venv\Scripts\python.exe tools\emit_demo.py
```

```powershell
(Get-FileHash circuits\demo\two_bus_emitted.dss -Algorithm SHA256).Hash
```

```powershell
git status --short
```

**Expect:** the first command prints `wrote C:\Users\mfarh\Desktop\FirstPrototype\circuits\demo\two_bus_emitted.dss`
and `expected LoadBus voltage: 0.9609 pu (0.960856 exact, tolerance 1e-3 pu)`; the second prints

```text
398DEAAE9F123C58E841ACC8C1337369724C0D8643D8222AF7D49E4FDDE8C786
```

(exact match — the same hash as in step 1, tolerance zero); the third prints **nothing**. The
validator's verdict for this circuit is the `Issues: none` line of check A (the validator reads
the same `two_bus_project()` the emitter emits — one definition, two readers).

**If it differs:** paste all three outputs. A different hash means the emitted script changed,
which this step must never do; a non-empty `git status` means the regenerated file differs from
the committed one.



---

## C. Sensitivity — one value changed, exactly one new error

**Goal:** prove the validator is really reading the circuit (not returning a fixed list): change
one single value in the valid circuit and watch exactly one error appear, then restore a clean repo.

**Which value and why:** the demo's line is **1 mile** long (`length=1.0`). A line of **0 miles**
is not a line, so rule 7 (`INVALID_VALUE`) must fire on that field — and on nothing else, because
every other value in that circuit is valid and a 0-mile line is still connected, still named
uniquely and still at a matching voltage.

**Do — strictly in this order, one command at a time:**

1. Change the line's length from 1.0 to 0:

```powershell
(Get-Content tools\emit_demo.py) -replace 'length=1\.0','length=0' | Set-Content -Encoding UTF8 tools\emit_demo.py
```

2. Run the validator demo again:

```powershell
.\.venv\Scripts\python.exe tools\validate_demo.py
```

3. Restore the file:

```powershell
git restore tools\emit_demo.py
```

4. Prove the repo is clean again:

```powershell
git status --short
```

5. Confirm the error is gone:

```powershell
.\.venv\Scripts\python.exe tools\validate_demo.py
```

**Expect:** step 2 prints circuits 2–6 **character for character as in check A**, and circuit 1 as

```text
=== 1/6 Valid ===
Definition: the step-1 demo: SourceBus and LoadBus, both 4.16 kV; a 4.16 kV source on SourceBus; one 1-mile line from SourceBus to LoadBus; one 1000 kW load at 4.16 kV on LoadBus
Issues (1):
  [error] INVALID_VALUE: Line 'Line1' length must be a positive number (got 0) (subject: Line 'Line1')
```

i.e. **exactly one new error**, the `Valid` section changes from `Issues: none` to `Issues (1)`,
and nothing else in the output moves. Step 4 must print **nothing**. Step 5 prints circuit 1 as
`Issues: none` again, byte for byte as in check A.

Note: step 1 rewrites the file with Windows line endings; that is harmless and `git restore` puts
the committed bytes back.

**If it differs:** paste the output of steps 2, 4 and 5, plus `git status --short`. More than one
new issue means a rule fires that this change should not touch; no new issue means the validator
is not reading that value at all.

---

## D. Tests and repo state

### D1. Full test suite

**Goal:** the project's own suite passes with the validator in place (A–C do not depend on it).

**Do:**

```powershell
.\.venv\Scripts\python.exe -m pytest
```

**Expect:** the last line is `253 passed, 3 skipped in <seconds>` — exactly **253 passed and
3 skipped** (238 from before this step + 15 new validator tests; the time varies; nothing else may
fail). Do **not** add your own `-q`: `pytest.ini` already supplies it, and a second `-q` hides this
summary line.

**If it differs:** paste the last 15 lines of output.

### D2. Only the validator tests

**Goal:** isolate the fifteen tests this step added.

**Do:**

```powershell
.\.venv\Scripts\python.exe -m pytest tests\test_validator.py
```

**Expect:** last line `15 passed in <seconds>` — exactly **15 passed**, 0 failed, 0 skipped.

**If it differs:** paste all output.

### D3. Working tree is clean

**Goal:** nothing is half-done or accidentally modified.

**Do:** `git status --short`

**Expect:** no output at all (a clean tree). **If it differs:** paste the lines — each one is an
uncommitted change.

### D4. The reference IEEE 13-bus circuit is untouched

**Goal:** the baseline circuit that anchors the project was not modified by this step.

**Do:**

```powershell
git hash-object circuits\13Bus\IEEE13Nodeckt.dss
```

**Expect:** `9b820a45901017944b17bedac7d1edccbac5e731` — exact match, zero tolerance. This is git's
own object hash, **not** `Get-FileHash` (that is SHA-256 and would always be different).

**If it differs:** paste `git status --short circuits/13Bus/` and
`git log --oneline -3 -- circuits/13Bus/IEEE13Nodeckt.dss`.

### D5. The three step-2 commits, in the right order

**Goal:** prove code and docs were committed separately and the pre-registration came first.

**Do:**

```powershell
git log --oneline -5
```

**Expect:** the top three lines, newest first:

```text
<hash> docs: record the step-2 report and verification guide   (this guide's commit)
<hash> feat(builder): add the Qt-free validator for the one-line diagram
<hash> docs: pre-register the step-2 validator rules, test circuits and expected numbers
<hash> docs: mark checklist step 1 PASS after the user's manual verification
<hash> docs(verify): add check B2 (line endings stay LF) to the step-1 guide
```

The two step-2 commits must start `feat(builder):` and `docs:` respectively, with the
pre-registration **before** the code (it was written from the rules table, not from the code).
The validator commit is `d174271`, 5 files, 708 insertions, 5 deletions
(`core/builder/validate.py` 307, `tests/test_validator.py` 255, `tools/validate_demo.py` 140, plus
two docstring sentences in `core/builder/__init__.py` and `core/builder/emit.py`).

**If it differs:** paste the whole `git log --oneline -5` output.

### D6. No stray `print(` in the MCP server layer

**Goal:** the MCP protocol's stdout is still untouched by this step.

**Do:**

```powershell
Select-String -Path mcp_server\*.py -SimpleMatch -Pattern 'print('
```

**Expect:** no output. (The `-SimpleMatch` switch is required: without it PowerShell reads `(` as
the start of a regex group and errors out. The verify block in `AGENTS.md` / `docs/PROGRESS.md`
still shows the old form; this has been reported, not fixed.)

**If it differs:** paste the matching lines.


---

## What step 2 does NOT do yet (out of scope)

- **Nothing calls the validator.** It is a library (`core/builder/validate.py`), its own tests and
  the CLI helper `tools\validate_demo.py`. The GUI, the MCP tools, `CircuitSession` and
  `main.py --selfcheck` do not use it yet — wiring it into the drawing flow is later work.
- **No session compile.** `CircuitSession` still loads `.dss` files the old way; `--selfcheck` is
  not rewired (that is checklist step 3).
- **No GUI.** No palette, canvas, symbols, properties panel or error list — steps 4–9.
- **No transformers, capacitors or generators.** Only Tier 1 (Source, Bus, Line, Load) exists; that
  is exactly why rule 6's message tells you to use a Transformer "which is not available yet".
- **The validator never changes the circuit.** It reports; it does not repair, rename or delete.
  Errors do not stop the emitter — you can still emit a broken circuit on purpose.
- **The demo `.dss` is not regenerated differently.** `tools\emit_demo.py` output is byte-identical
  to the committed file (check B).


