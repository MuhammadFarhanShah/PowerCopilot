# Verify S15 — Voltage violation analysis as a skill (K2)

## Goal

Prove that `voltage_violation_analysis` classifies every voltage violation with the plan's
severity bands, names a rule-based root cause with evidence numbers, ranks real trial fixes,
leaves the circuit electrically unchanged (`mutates=false`), and is reachable only through
`run_skill`.

## Do

From the repo root:

```powershell
# 1. Independent hand check: raw engine numbers for the IEEE-13 rg60 violation
.\.venv\Scripts\python.exe -c "from core.session import CircuitSession; s=CircuitSession(); s.load_path(r'circuits\13Bus\IEEE13Nodeckt.dss'); s.solve(); d=s.get_data(); b=next(x for x in d.buses if x.name=='rg60'); print(f'rg60 max pu = {b.voltage_pu_max:.6f}'); print(f'deviation  = {b.voltage_pu_max - 1.05:.6f}')"

# 2. Independent hand check: the severity-band constants the skill must use
Select-String -Path core\models.py -Pattern 'V_SEVERITY'

# 3. The skill's tests
.\.venv\Scripts\python.exe -m pytest tests/test_voltage_violation_analysis.py -v

# 4. The circuit is electrically unchanged after a full run (mutates=false)
@'
from core.session import CircuitSession
from mcp_server import tools
s = CircuitSession()
s.load_path(r'circuits/13Bus/IEEE13Nodeckt.dss')
s.solve()
before = s.get_data()
bloss = before.solution['losses_kw']
bmin = min(b.voltage_pu_min for b in before.buses)
r = tools.run_skill(s, skill_id='voltage_violation_analysis', params={})
after = s.get_data()
aloss = after.solution['losses_kw']
amin = min(b.voltage_pu_min for b in after.buses)
print('ok:', r['ok'], '| circuit_identical:', r['data']['after']['circuit_identical'])
print('losses kW  before/after:', round(bloss, 4), '/', round(aloss, 4))
print('min pu     before/after:', round(bmin, 6), '/', round(amin, 6))
'@ | .\.venv\Scripts\python.exe -

# 5. The skill is registered behind run_skill (not a tool of its own)
.\.venv\Scripts\python.exe -c "from core.skills import get_registry; print(get_registry().skill_ids())"

# 6. The finish ritual
.\.venv\Scripts\python.exe -m pytest
.\.venv\Scripts\python.exe main.py --selfcheck circuits\13Bus\IEEE13Nodeckt.dss
Select-String -Path mcp_server\*.py -Pattern 'print\('
```


---

## Expect

1. **Hand check** — `rg60 max pu = 1.056050` and `deviation  = 0.006050` (±0.000001 pu
   between OpenDSS builds). Do the arithmetic yourself: 1.056050 is above the 1.05 limit,
   so it is an **overvoltage**; 0.00605 pu is **under 0.02**, so the plan's bands make it
   **minor**. The skill's report must say exactly that (`severity: "minor"`, limit `1.05`).

2. **Constants** — three lines, with no others matching:
   `V_SEVERITY_MINOR_PU = 0.02` ("deviation under 0.02 is minor"),
   `V_SEVERITY_MODERATE_PU = 0.03` ("deviation 0.02–0.03 is moderate"),
   `V_SEVERITY_SEVERE_PU = 0.03` ("deviation over 0.03 is severe").
   Hand-tiled: under 2% = minor, 2–3% = moderate, over 3% = severe — the plan's bands.

3. **Tests** — **14 passed**, 0 failed. They cover: the severity bands at their exact
   boundaries (hand-calculated), the IEEE-13 base case (exactly one violation: rg60,
   overvoltage, minor, cause `undetermined`, four ranked candidates, tap step ranks 1 and
   clears it), a synthetic 1.075 pu circuit (two violations, deviation 0.025 → **moderate**,
   six reactor candidates), circuit-unchanged, two consecutive runs byte-identical after a
   warm-up run (see note), unknown-bus hint, bus scoping, and the plain-words invalid-param
   error.

4. **Circuit unchanged** — `ok: True | circuit_identical: True`; `min pu before/after`
   identical to 6 decimals (0.960843 / 0.960843); `losses kW` differ by **no more than
   0.05 kW** (observed 112.3917 / 112.3915 — OpenDSS re-solve noise, documented in
   `core/skills/voltage_violation_analysis.py`, not a circuit change).

5. **Registry** — `['overvoltage_mitigation', 'voltage_violation_analysis']`. The skill is
   reached only through `run_skill`; it is not a tool name in either MCP profile (the guard
   test in `tests/test_run_skill_gateway.py` enforces this and runs in check 6).

6. **Finish ritual** — pytest: **3 failed, 1199 passed, 3 skipped**; the 3 failures are the
   pre-existing ones in `tests/test_engine_lock.py` (1) and `tests/test_open_dss.py` (2),
   listed in `docs/ai_redesign/FINDINGS.md#blockers` — nothing else may fail.
   Selfcheck: `Buses: 16`, `Elements: 38`, `Total Load: 3466.0 kW`, `Losses: 112.4 kW`,
   `SELFCHECK: PASS`. `Select-String` for `print(` in `mcp_server\*.py`: **no output**.

**Note on determinism:** the first run after loading settles OpenDSS into its stable
re-solve digits (a restore-and-re-solve differs from the original solve in the last digits —
the same property S05 documented for losses). The determinism test therefore does one
warm-up run and then asserts two byte-identical reports; that is the behaviour of check 3.

---

## If it differs

| What you see | What it means | What to paste back |
|---|---|---|
| Check 1 numbers differ by more than 0.000001 pu | The loaded circuit or the solve path changed. | The exact output plus `git status`. |
| Check 2 constants differ from the values shown | The ratified severity bands were edited — the skill's classifier must be re-checked against them. | The `Select-String` output. |
| Check 3 has failures or a different count | Registration, the params contract, or the trial/revert logic broke. | Full `-v` output for `tests/test_voltage_violation_analysis.py`. |
| Check 4 shows `circuit_identical: False`, a `min pu` change > 1e-4, or losses differing > 0.05 kW | A trial was not reverted; `mutates=false` is violated. | The full check-4 output plus the failing test. |
| Check 5 list is missing one of the two IDs or shows an extra one | Registry wiring in `core/skills/__init__.py` changed. | The printed list and `git diff core/skills/__init__.py`. |
| Full pytest shows **>3** failures | A regression was introduced elsewhere. | The first 5 failure tracebacks. |
| Selfcheck numbers differ | An unrelated change touched the circuit load path. | `git status` and `git diff --stat`. |
| `print(` matches in `mcp_server/*.py` | A stray `print()` would corrupt stdio JSON-RPC framing. | The exact file and line from `Select-String`. |