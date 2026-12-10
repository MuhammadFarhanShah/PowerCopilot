# ROADMAP step 2 — solved results and the power balance: verification guide

Written for a person who is **not** a developer. Run every command from the repo root
(`C:\Users\mfarh\Desktop\FirstPrototype`) in PowerShell, one at a time. Every command in this file
was run and observed by the writer before this guide was committed, and the outputs quoted below
are exactly what it produced.

**What this step changed, in one sentence:** the program can now read, for every element, how much
power passes through it, how much current it carries and how loaded it is — and it can check that
the energy adds up.

> **Do not add `-q` to any pytest command below.** `pytest.ini` already sets `-q`, and a second one
> makes pytest `-qq`, which prints dots and **no summary line at all**.

---

## Check A — the energy adds up

**Goal:** prove the solved circuit conserves energy — what the source delivers equals what the
loads take plus what the network loses.

**Do:**

```
.\.venv\Scripts\python.exe -c "from core.session import CircuitSession; s=CircuitSession(); s.load_path('circuits/13Bus/IEEE13Nodeckt.dss', solve=True); d=s.get_power_balance()['data']; [print('  %-12s %10.4f kW' % (k,d[k])) for k in ('source_kw','load_kw','losses_kw','residual_kw')]; print('  balanced:', d['balanced'], '(tolerance', d['tolerance_kw'], 'kW)')"
```

**Expect:**

```
  source_kw     3567.0538 kW
  load_kw       3454.6593 kW
  losses_kw      112.3917 kW
  residual_kw      0.0028 kW
  balanced: True (tolerance 0.5 kW)
```

The source delivers 3567.05; the loads take 3454.66; the network loses 112.39; what is left over
is 0.0028 kW — three watts, out of three and a half megawatts.

**If it differs:** `balanced` must read `True`. If it reads `False`, write down the four numbers and
stop; do not change the tolerance until it passes.

---

## Check B — the independent reference (**independent of this step's code**)

**Goal:** confirm the 13-bus still reports what it always did.

`main.py --selfcheck` reaches its numbers through `core/loader.py`, which is a different code path
and does not call anything added by this step.

**Do:**

```
.\.venv\Scripts\python.exe main.py --selfcheck circuits\13Bus\IEEE13Nodeckt.dss
```

**Expect:** `Buses: 16`, `Elements: 38`, `Total Load: 3466.0 kW`, `Losses: 112.4 kW`,
`SELFCHECK: PASS` — byte-identical to every previous run.

**How the two agree:** the self-check's **Losses: 112.4 kW** and this step's `losses_kw 112.3917`
are the same number measured twice. The self-check's **Total Load: 3466.0 kW** is *nameplate*, and
check C explains why that is not the number the balance uses.

**If it differs:** this step was supposed to add readers, not change behaviour. Any change here
means something outside this step's files was edited.

---

## Check C — why the balance uses terminal powers, not nameplate

**Goal:** show the trap this step exists to avoid.

**Do:**

```
.\.venv\Scripts\python.exe -c "from core.session import CircuitSession; s=CircuitSession(); d=s.load_path('circuits/13Bus/IEEE13Nodeckt.dss', solve=True); b=s.get_power_balance()['data']; n=d.solution['total_load_kw']; print('  nameplate load kW   %10.4f' % n); print('  terminal load kW   %10.4f' % b['load_kw']); print('  difference         %10.4f  <- 23x the 0.5 kW tolerance' % (n-b['load_kw']))"
```

**Expect:**

```
  nameplate load kW    3466.0000
  terminal load kW    3454.6593
  difference            11.3407  <- 23x the 0.5 kW tolerance
```

**What it means.** Most of the 13-bus's loads hold a constant power, so what they really draw
equals their nameplate. But two of them hold a constant *impedance* and two use load model 5, and
those draw **less** than their nameplate once the voltage is at 0.96 pu instead of 1.0. Add those
up by nameplate and the books are out by 11.34 kW — twenty-three times the tolerance — while every
individual number still looks perfectly reasonable. Add them up by what they actually drew and it
closes to three watts.

**If it differs:** the difference must be positive and near 11.34. If it were 0, every load would be
constant-power and the distinction would no longer be being tested.

---

## Check D — the numbers are internally consistent

**Goal:** prove the per-element figures are not each invented on their own.

A two-terminal element takes power in on one side and gives almost all of it back on the other, so
what it *keeps* is its own heating. Add up its terminal powers and you must get its losses. If that
holds for all 17 lines and transformers at once, the powers, the currents and the losses are all
describing the same solution rather than three unrelated tables.

**Do:**

```
.\.venv\Scripts\python.exe -c "from core.session import CircuitSession; s=CircuitSession(); s.load_path('circuits/13Bus/IEEE13Nodeckt.dss', solve=True); rows=[r for r in s.get_element_results()['data'] if r['losses_w'] is not None]; print('  series elements checked:', len(rows)); print('  all satisfy net_kw*1000 == losses_w:', all(abs(r['net_kw']*1000-r['losses_w'])<0.5 for r in rows))"
```

**Expect:**

```
  series elements checked: 17
  all satisfy net_kw*1000 == losses_w: True
```

**If it differs:** `False` means the power figures and the loss figures have come apart. Stop and
report — do not loosen the 0.5 in that command.


---

## Check E — the whole test suite

**Do:**

```
.\.venv\Scripts\python.exe -m pytest
```

**Expect:** the last line reads

```
379 passed, 3 skipped in 21.63s
```

(the time varies). It was 365 passed / 3 skipped before this step, which added 14 tests.

**If it differs:** any failure means stop and report. Do not delete a test to make the suite green.

---

## Check F — the boundaries still hold

**Do 1** — nothing in `core/designer/` may import the engine, Qt or a web framework:

```
Select-String -Path core\designer\*.py -Pattern '^\s*(import|from)\s+(opendssdirect|PySide6|fastapi|starlette)'
```

**Expect:** **no output at all.**

**Do 2** — and there may be no voltage limits there:

```
Select-String -Path core\designer\*.py -Pattern 'undervoltage|overvoltage|V_VIOLATION'
```

**Expect:** **no output at all.**

**Do 3** — `core/session.py` is the one module allowed to talk to the engine, but never to the GUI:

```
Select-String -Path core\session.py -Pattern 'PySide6|fastapi|starlette'
```

**Expect:** **no output at all.** (`opendssdirect` is correct and expected in that file.)

**If it differs:** check 3 finding `PySide6` means the engine layer has started to know about the
GUI, which breaks the one-way dependency the whole design rests on. Stop and report.