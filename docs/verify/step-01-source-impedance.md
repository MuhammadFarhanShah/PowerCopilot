# ROADMAP step 1 — explicit source impedance: verification guide

Written for a person who is **not** a developer. Run every command from the repo root
(`C:\Users\mfarh\Desktop\FirstPrototype`) in PowerShell, one at a time. Every command in this file
was run and observed by the writer before this guide was committed, and the outputs quoted below
are exactly what it produced.

> **About the file name.** The three older guides in this folder — `step-01-emitter.md`,
> `step-02-validator.md`, `step-03-compile.md` — belong to the superseded pre-designer track and
> keep their numbers. This file and its successors are numbered by **`docs/ROADMAP.md`**, which
> is the plan of record.

**What this step changed, in one sentence:** a source can now say what its own internal
resistance and reactance are, instead of only being able to say how many MVA it is worth.

---

## Check A — the hand-calculated number still comes out (the important one)

**Goal:** prove the drawn circuit still solves to the voltage that was calculated by hand and
written down in advance.

**Do:**

```
.\.venv\Scripts\python.exe -m pytest tests\test_designer_hand_calc.py -v
```

**Expect:** **2 passed.** The two tests are
`test_the_ported_designer_model_solves_to_the_preregistered_voltage` and
`test_the_check_is_actually_sensitive_to_the_source_impedance`.

**If it differs:** if the first fails, the solved voltage has moved. Run check B and write down the
number it prints. Do not adjust an expected value to make a test pass.

---

## Check B — the independent hand calculation (**independent of the program**)

**Goal:** recompute the answer with arithmetic, not with the program, and confirm the two agree.

This is the check that does not test the code under test. It makes no call into
`core/designer/`; it is the complex-number calculation recorded in `docs/CHECKLIST.md`.

**Do:**

```
.\.venv\Scripts\python.exe tools\verify_hand_calc.py
```

**Expect:** the last line reads

```
FINAL: LoadBus voltage = 0.960856 pu (pre-registered 0.960856, match: True)
```

with these a few lines above it:

```
LoadBus voltage         0.960856 pu   angle -4.483988 deg
SourceBus voltage       0.992093 pu   angle -1.704366 deg
```

**If it differs:** this file uses none of the code this step changed, so a different answer means
the arithmetic itself changed. Look for an unexpected edit to `tools\verify_hand_calc.py`.

**Comparing the two:** the program reads LoadBus **0.960864 pu** and SourceBus **0.992096 pu**
(check C). The hand calculation reads **0.960856** and **0.992093**. The differences are
0.000008 and 0.000003 pu — about a hundredth of the allowed 0.001 pu.

---

## Check C — the emitted script carries the impedance, and no MVA number

**Goal:** see the OpenDSS text the compiler actually produces for a source that states its
impedance.

**Do:**

```
.\.venv\Scripts\python.exe -c "from tests.test_source_impedance import source_circuit, circuit_line; print(circuit_line(source_circuit(r1=0.1,x1=0.5,r0=0.1,x0=0.5)))"
```

**Expect:** one line ending in the four impedance values, with **no** `mvasc` anywhere in it:

```
new circuit.ztest basekv=4.16 pu=1 angle=0 phases=3 bus1=sourcebus r1=0.1 x1=0.5 r0=0.1 x0=0.5
```

**If it differs:** if `mvasc3=2000` appears instead, the impedance is being ignored and this step
has not taken effect.

---

## Check D — the two mistakes are caught

**Goal:** a half-stated impedance is refused; a source that says nothing is warned about.

**Do 1** — a source giving `r1` but not `x1`:

```
.\.venv\Scripts\python.exe -c "from tests.test_source_impedance import source_circuit; from core.designer.validate import validate; [print(i.severity, '|', i.code, '|', i.message) for i in validate(source_circuit(r1=0.1))]"
```

**Expect:**

```
error | incomplete-source-impedance | Source 'SRC' states only one of r1 and x1; give both or neither, or the missing half is inherited silently.
```

**Do 2** — a source stating neither impedance nor MVA rating:

```
.\.venv\Scripts\python.exe -c "from tests.test_source_impedance import source_circuit; from core.designer.validate import validate; [print(i.severity, '|', i.code) for i in validate(source_circuit())]"
```

**Expect:**

```
---

## Check E — the whole test suite

**Do:**

```
.\.venv\Scripts\python.exe -m pytest
```

**Expect:** the last line reads

```
365 passed, 3 skipped in 21.92s
```

(the time varies). **365 passed is right; the count must never fall.** It was 349 passed / 3
skipped before this step, which added 16 new tests.

> **Do not add `-q` to this command.** The repository's `pytest.ini` already contains `-q`, and a
> second one makes pytest `-qq`, which prints dots and **no summary line at all**. That is why this
> guide shows the plain command.

**If it differs:** any failure means stop and report. Do not delete a test to make the suite green
— a test may only be removed together with the feature it tests.

---

## Check F — the 13-bus reference circuit is untouched

**Goal:** prove this step changed nothing about the existing 13-bus behaviour.

**Do:**

```
.\.venv\Scripts\python.exe main.py --selfcheck circuits\13Bus\IEEE13Nodeckt.dss
```

**Expect:** `Buses: 16`, `Elements: 38`, `Total Load: 3466.0 kW`, `Losses: 112.4 kW`, and the
final line `SELFCHECK: PASS`. These must be identical to every previous run.

**If it differs:** this step was meant to touch only a source's own impedance, and the 13-bus uses
none. Any change here means something outside this step's files was edited.

---

## Check G — the package boundaries still hold

**Do 1** — nothing in `core/designer/` may import the engine, Qt or a web framework:

```
Select-String -Path core\designer\*.py -Pattern '^\s*(import|from)\s+(opendssdirect|PySide6|fastapi|starlette)'
```

**Expect:** **no output at all.**

**Do 2** — and there may be no voltage limits in there either:

```
Select-String -Path core\designer\*.py -Pattern 'undervoltage|overvoltage|V_VIOLATION'
```

**Expect:** **no output at all.**

**Do 3** — the two known, harmless hits:

```
Select-String -Path core\designer\*.py -Pattern "opendssdirect|PySide6|fastapi|starlette|0\.95|1\.05"
```

**Expect:** exactly **two** lines, both pre-existing and both harmless — `compiler.py`'s default
load power factor of `0.95`, and the word `OpenDSSDirect` inside a comment written into the
generated `.dss`.

**If it differs:** anything else appearing here is a boundary break, not a cosmetic issue. Stop
and report.
warning | source-impedance-defaulted
```

**If it differs:** the first must be an **error**, because half an impedance blocks solving — it is
a mistake. The second is deliberately only a **warning**, because a perfectly stiff source is a
legitimate thing to draw.