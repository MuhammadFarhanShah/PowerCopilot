# Verify S18 — DER hosting capacity as a skill (K5)

## Goal

Prove that `der_hosting_capacity` answers both "what is the impact of X kW at bus Y"
and "how much can bus Y host" by running a binary search for the largest violation-free
DER size under minimum-load (30% of peak) and peak-load (100%) scenarios, reports the
limiting bus and scenario, states "steady-state voltage screening only" (not IEEE 1547
compliance), handles unknown buses with a plain-words hint, leaves the circuit
unchanged on cancelled or failed runs and leaves the evaluated DER applied on
success (`mutates=true`), and is reachable only through `run_skill`.

## Do

From the repo root:

```powershell
# 1. Hand check: raw engine numbers for bus 675 at base load
.\.venv\Scripts\python.exe -c "from core.session import CircuitSession; s=CircuitSession(); s.load_path(r'circuits\13Bus\IEEE13Nodeckt.dss'); s.solve(); d=s.get_data(); b=next(x for x in d.buses if x.name=='675'); print(f'675 min pu = {b.voltage_pu_min:.6f}'); print(f'675 max pu = {b.voltage_pu_max:.6f}')"

# 2. The skill's constants (assumptions the user must review)
Select-String -Path core\skills\der_hosting_capacity.py -Pattern 'MIN_LOAD_FRACTION|PEAK_LOAD_FRACTION|SEARCH_CEILING_KW|SEARCH_TOLERANCE_KW'

# 3. Try the four AI dock prompts (launch GUI, load IEEE-13, solve, then type each):
#    a) "What is the impact of 2 MW solar at bus 675?"
#    b) "How much DER can bus 675 host?"
#    c) "How much DER can bus 611 host?"
#    d) "How much DER can bus 9999 host?"  (expect plain-words error with hint)

# 4. The skill's tests
.\.venv\Scripts\python.exe -m pytest tests/test_der_hosting_capacity.py -v

# 5. Circuit state after a full run (`mutates=true`: DER applied on success)
@'
from core.session import CircuitSession
from mcp_server import tools
s = CircuitSession()
s.load_path(r'circuits/13Bus/IEEE13Nodeckt.dss')
s.solve()
bmin = s.get_bus_voltage('675')['data']['worst_pu']
r = tools.run_skill(s, skill_id='der_hosting_capacity', params={'bus': '675'})
s.refresh_snapshot()
amin = s.get_bus_voltage('675')['data']['worst_pu']
der = any(e.class_name == 'Generator' and e.name == 'ai_der_gen_675'
          for e in s.get_data().elements_of('Generator'))
print('ok:', r['ok'], '| applied:', r['data'].get('applied'), '| der connected:', der)
print('bus 675 worst pu before/after:', round(bmin, 6), '/', round(amin, 6))
'@ | .\.venv\Scripts\python.exe -

# 6. Skill registered behind run_skill (not a tool of its own)
.\.venv\Scripts\python.exe -c "from core.skills import get_registry; print(get_registry().skill_ids())"

# 7. Finish ritual
.\.venv\Scripts\python.exe -m pytest
.\.venv\Scripts\python.exe main.py --selfcheck circuits\13Bus\IEEE13Nodeckt.dss
Select-String -Path mcp_server\*.py -Pattern 'print\('
```

## Expect

1. **Hand check** — Bus 675 base voltages: `min pu ≈ 0.997xxx`, `max pu ≈ 1.035xxx` (exact
   values depend on OpenDSS build). No violations at base.

2. **Constants** — Four lines: `MIN_LOAD_FRACTION = 0.30` (user must review), `PEAK_LOAD_FRACTION = 1.0`,
   `SEARCH_CEILING_KW = 5000.0`, `SEARCH_TOLERANCE_KW = 25.0`.

3. **AI dock prompts — correct answer must:**
   - (a) Report impact of 2000 kW at bus 675, list new violations/reverse flow, include **"steady-state voltage screening only"**.
   - (b) Return numeric hosting capacity (e.g., "1425.0 kW"), name **limiting scenario** and **limiting bus**, include **"steady-state voltage screening only"**.
   - (c) Same for bus 611.
   - (d) Plain-words error: "Unknown bus '9999'. Did you mean: 675, 611, ...?" — circuit unchanged.

4. **Tests** — **21 passed**, 0 failed. Covers: DER applied on success, restored on cancel/error,
   load multiplier restored, determinism, "steady-state voltage screening only" present,
   never claims IEEE 1547, small DER no violations, large DER causes violations, monotonicity,
   model-facing byte limit, unknown-bus hint, skill not top-level tool.

5. **Circuit changed on success** — `ok: True`; `applied: True`; `der connected: True`; bus 675
   worst pu differs before/after (the tested DER stays connected). A cancelled or failed run
   leaves the circuit electrically unchanged.

6. **Registry** — Includes `'der_hosting_capacity'`. Skill reached only through `run_skill`.

7. **Finish ritual** — pytest: **3 failed, 1204 passed, 36 skipped** (3 pre-existing in engine_lock/open_dss).
   Selfcheck: `Buses: 16`, `Elements: 38`, `Total Load: 3466.0 kW`, `Losses: 112.4 kW`, `SELFCHECK: PASS`.
   `Select-String` for `print(` in `mcp_server\*.py`: **no output**.

## If it differs

| What you see | What it means | What to paste back |
|---|---|---|
| Check 1 numbers differ significantly | Circuit or solve path changed. | Exact output plus `git status`. |
| Check 2 constants differ | Screening assumptions edited — re-check search logic. | `Select-String` output. |
| Answer lacks "steady-state voltage screening only" | Disclaimer dropped; scope misrepresented. | AI dock response text. |
| Answer lacks limiting bus/scenario | Binary search didn't record limiting violation. | AI dock response text. |
| Unknown bus gives no plain-words hint | `_unknown_bus_error` not used. | AI dock response text. |
| Check 4 failures or wrong count | Registration/params/revert logic broke. | Full `-v` output for `test_der_hosting_capacity.py`. |
| Check 5: `applied` is not `True` or the DER generator is not connected | Mutate behavior not wired; `mutates=true` violated. | Full check-5 output plus `git diff core/skills/der_hosting_capacity.py`. |
| Check 6 missing `der_hosting_capacity` | Registry wiring changed. | Printed list + `git diff core/skills/__init__.py`. |
| Full pytest >3 failures beyond pre-existing | Regression elsewhere. | First 5 failure tracebacks. |
| Selfcheck numbers differ | Unrelated change touched circuit load path. | `git status` and `git diff --stat`. |
| `print(` matches in `mcp_server/*.py` | Stray `print()` corrupts JSON-RPC. | Exact file and line from `Select-String`. |