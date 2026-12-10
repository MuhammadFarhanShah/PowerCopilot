# Verify S16 — Capacitor placement optimization as a skill (K3)

## Goal

Prove that `capacitor_placement_optimization` is a registered `Skill` reachable only
through `run_skill` (never a top-level tool), that it deterministically finds a
capacitor placement that fixes the undervoltage baseline on a synthetic circuit,
that a dry run leaves the circuit electrically unchanged, that an applied run
introduces no new overvoltage violations, and that the skill's `next_skill`
suggestion points to `voltage_violation_analysis` when placement is not verified.

## Do

From the repo root:

```powershell
# 1. Independent hand check: the IEEE-13 voltage violations (no skill code)
\.venv\Scripts\python.exe -c "import json; from core.session import CircuitSession, get_voltage_violations; s=CircuitSession(); s.load_path(r'circuits\13Bus\IEEE13Nodeckt.dss'); s.solve(); d=s.get_data(); vs=get_voltage_violations(d.buses); print(json.dumps(vs, indent=2))"

# 2. Independent hand check: the candidate bank-size constant the search uses
Select-String -Path core\skills\capacitor_placement_optimization.py -Pattern 'STANDARD_BANK_SIZES'

# 3. The skill's tests
\.venv\Scripts\python.exe -m pytest tests\test_capacitor_placement_optimization.py -v

# 4. The skill is registered behind run_skill (not a top-level tool)
\.venv\Scripts\python.exe -c "from core.skills import get_registry; r=get_registry(); print(r.skill_ids())"

# 5. The skill is NOT a tool name in either MCP profile
\.venv\Scripts\python.exe -c "import asyncio; from mcp_server.server import create_server; server=create_server(); tools=[t.name for t in asyncio.run(server.list_tools())]; print('run_skill' in tools, 'capacitor_placement_optimization' in tools)"

# 6. Dry-run on IEEE-13 does not change the circuit
\.venv\Scripts\python.exe -c "from core.session import CircuitSession; from mcp_server import tools; s=CircuitSession(); s.load_path(r'circuits\13Bus\IEEE13Nodeckt.dss'); s.solve(); before=s.get_compact_voltages()['summary']; tools.run_skill(s, skill_id='capacitor_placement_optimization', params={'apply': False, 'max_banks': 1, 'max_total_kvar': 300.0}); after=s.get_compact_voltages()['summary']; print('circuit_unchanged:', before==after)"

# 7. The finish ritual
\.venv\Scripts\python.exe -m pytest
\.venv\Scripts\python.exe main.py --selfcheck circuits\13Bus\IEEE13Nodeckt.dss
Select-String -Path mcp_server\*.py -Pattern 'print\('
```

---

## Expect

1. **Hand check** — one violation: `rg60` overvoltage at `1.056050` pu (above the
   `1.05` high-voltage limit). This is an independent fact from the engine, not from
   K3: `get_voltage_violations` reads raw bus pUs against `V_VIOLATION_HIGH = 1.05`
   from `core/models.py`. The K3 `before` report's `violation_count` must equal 1.

2. **Constant** — `STANDARD_BANK_SIZES = (150, 300, 450, 600, 900, 1200, 1800)` — the
   discrete kvar candidates the exhaustive/PSO search tries.

3. **Tests** — **6 passed**, 0 failed. They cover:
   - `test_k3_handles_the_loaded_undervoltage_baseline` — IEEE-13 dry run, `before.violation_count > 0`, `applied = False`.
   - `test_k3_recommends_placement_for_undervoltage` — synthetic undervoltage circuit, `verified = True`, `applied = False`, at least one action, no new violations.
   - `test_k3_determinism` — two runs with identical params produce byte-identical reports.
   - `test_k3_revert_when_apply_false` — `get_compact_voltages` returns the same summary before and after a dry run.
   - `test_k3_no_new_overvoltage_when_applied` — `apply = True` on the synthetic circuit, `verified = True`, `applied = True`, and no bus exceeds `1.05` pu afterwards.
   - `test_k3_skill_not_a_top_level_tool` — the skill ID does not appear in the MCP tool list; `run_skill` does.

4. **Registry** — `['capacitor_placement_optimization', 'daily_voltage_study', 'der_hosting_capacity', 'overvoltage_mitigation', 'voltage_violation_analysis']`. K3 is reached only through `run_skill`.

5. **Profile check** — `(True, False)`: `run_skill` is a tool in the server's tool list; `capacitor_placement_optimization` is **not**.

6. **Circuit unchanged** — `circuit_unchanged: True`; `min_pu` and `max_pu` identical before/after the dry run.

7. **Finish ritual** — `pytest`: **3 failed, 1250 passed, 3 skipped**; the 3 failures are the
   pre-existing ones in `tests/test_engine_lock.py` and `tests/test_open_dss.py`
   documented in `docs/ai_redesign/FINDINGS.md#blockers` — nothing else may fail.
   Selfcheck: `Buses: 16`, `Elements: 38`, `Total Load: 3466.0 kW`,
   `Losses: 112.4 kW`, `SELFCHECK: PASS`.
   `Select-String` for `print(` in `mcp_server\*.py`: **no output**.

---

## If it differs

| What you see | What it means | What to paste back |
|---|---|---|
| Check 1 shows a different violation count or different bus | The loaded circuit or the violation thresholds changed. | The exact output plus `git status`. |
| Check 3 has failures | The skill's search, checkpoint/revert logic, or params contract broke. | Full `-v` output for `tests/test_capacitor_placement_optimization.py`. |
| Check 4 is missing `capacitor_placement_optimization` | The skill was not registered in `core/skills/__init__.py`. | The printed list and `git diff core/skills/__init__.py`. |
| Check 5 shows `True` for the skill ID as a tool | The skill was registered as a top-level tool instead of being behind `run_skill`. | The MCP tool list output. |
| Check 6 shows `circuit_unchanged: False` | The dry-run revert failed; the skill mutated the circuit when it should not have. | The full check-6 output plus the failing test. |
| Full `pytest` shows **>3** failures | A regression was introduced elsewhere. | The first 5 failure tracebacks. |
| Selfcheck numbers differ | An unrelated change touched the circuit load path. | `git status` and `git diff --stat`. |
| `print(` matches in `mcp_server/*.py` | A stray `print()` would corrupt stdio JSON-RPC framing. | The exact file and line from `Select-String`. |
