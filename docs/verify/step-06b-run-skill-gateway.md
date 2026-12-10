# Verify S06b — `run_skill` gateway

## Goal

Prove that the single `run_skill` gateway tool is registered in both tool profiles, that a registered skill runs end-to-end through the dispatcher with progress and cancel callbacks and the ENGINE_LOCK held, and that no skill ID ever appears as a top-level tool name.

## Do

From the repo root:

```powershell
# 1. The tool exists in both profiles and the guard holds
.venv\Scripts\python.exe -m pytest tests/test_run_skill_gateway.py -v --tb=short

# 2. The finish ritual
.venv\Scripts\python.exe -m pytest
.venv\Scripts\python.exe main.py --selfcheck circuits\13Bus\IEEE13Nodeckt.dss
Select-String -Path mcp_server\*.py -Pattern 'print\('
```

---

## Expect

1. `tests/test_run_skill_gateway.py` — **21 passed**, 0 failed. Covers: `run_skill` in both profiles, the guard (no skill ID is a tool name), end-to-end execution, unknown-skill error, unloaded/unsolved circuit, lock held, progress callback called, cancel stops the loop, time budget stops a long skill, `skill_report_to_model_facing` trimming (omits actions, keeps count, no mutation), and dock integration (model gets trimmed copy; GUI gets full report; `applied=True` refreshes snapshot).

2. Full `pytest` run — **1166 passed / 3 skipped**. Three pre-existing failures are unrelated and listed in `docs/ai_redesign/FINDINGS.md#blockers`:
   - `tests/test_engine_lock.py::test_only_core_imports_opendssdirect`
   - `tests/test_open_dss.py::test_every_element_class_the_importer_reads_has_a_shape`
   - `tests/test_open_dss.py::test_the_drawn_answers_match_the_file_for_every_element_class`

3. Selfcheck — **SELFCHECK: PASS**, unchanged (16 buses, 38 elements, 3466.0 kW load, 112.4 kW losses).

4. `Select-String` for `print(` in `mcp_server\*.py` — **nothing**.

---

## If it differs

| What you see | What it means | What to paste back |
|---|---|---|
| `tests/test_run_skill_gateway.py` has failures | The `run_skill` tool is not registered, the dispatcher doesn't handle it, or the trimming function is wrong. | Full pytest `-v` output for that file. |
| Full `pytest` shows **>3** failures | A regression was introduced — likely the `execute_session_tool` signature change broke a mock. Check for `TypeError: ... got an unexpected keyword argument` in monkeypatched lambdas. | The first 20 lines of the failure traceback. |
| Selfcheck shows different bus/element/kW numbers | An unrelated code change affected the circuit load path. Verify git status includes only S06b files. | `git status` and `git diff --stat`. |
| `print(` matches in `mcp_server/*.py` | A stray `print()` was added to the MCP server, which corrupts the stdio JSON-RPC framing. | The exact file and line number from `Select-String`. |
