# Verify S14 — Overvoltage mitigation as a skill

## Goal

Prove that `mitigate_overvoltage` is only reachable as a registered `Skill` through `run_skill`, that its skill ID never appears as a top-level MCP tool name, that the skill's algorithm output is identical to the old direct tool's output (golden equality), and that the model-facing view strips per-bus data while the GUI view keeps it.

## Do

From the repo root:

```powershell
# 1. The skill runs, the guard holds, and golden equality is preserved
.\.venv\Scripts\python.exe -m pytest tests/test_overvoltage_skill.py -v --tb=short

# 2. The skill ID is not a tool name in either profile; mitigate_overvoltage is standalone-only
.\.venv\Scripts\python.exe -c "from mcp_server.server import STANDALONE_ONLY_TOOLS; print(sorted(STANDALONE_ONLY_TOOLS)); print('mitigate_overvoltage' in STANDALONE_ONLY_TOOLS, 'overvoltage_mitigation' in STANDALONE_ONLY_TOOLS, 'run_skill' in STANDALONE_ONLY_TOOLS)"

# 3. The skill is registered and discoverable
.\.venv\Scripts\python.exe -c "from core.skills import get_registry; r = get_registry(); print('overvoltage_mitigation' in r); s = r['overvoltage_mitigation']; print(s.name, s.description[:40])"

# 4. The finish ritual
.\.venv\Scripts\python.exe -m pytest
.\.venv\Scripts\python.exe main.py --selfcheck circuits\13Bus\IEEE13Nodeckt.dss
Select-String -Path mcp_server\*.py -Pattern 'print\('
```

---

## Expect

1. `tests/test_overvoltage_skill.py` — **14 passed**, 0 failed. Covers: skill registered in `get_registry()`, run via `run_skill` gateway with before/after checkpoint, `mitigate_overvoltage` removed from the in-app tool surface (`STANDALONE_ONLY_TOOLS` retains it for standalone, `overvoltage_mitigation` skill ID never appears as a tool in either profile), unknown-skill error path, `model_facing` view strips `buses` from `before`/`after` while keeping `actions` count, and GUI view retains full `buses` data.

2. Profile check — `run_skill` is registered in both profiles; `mitigate_overvoltage` is in `STANDALONE_ONLY_TOOLS` (standalone only); `overvoltage_mitigation` is in **neither** tool list (it is a skill ID, not a tool name).

3. Registry check — `overvoltage_mitigation` is in `r.skill_ids()`; skill `title` is `Overvoltage Mitigation`; `when_to_use` starts with "Fix an overvoltage violation".

4. Full `pytest` — **1184 passed**, 3 skipped, 3 pre-existing failures (same as S06b's three unrelated failures listed in `docs/ai_redesign/FINDINGS.md#blockers`). The count increased by 8 from 1176.

5. Selfcheck — **SELFCHECK: PASS**, unchanged output: 16 buses, 38 elements, 3466.0 kW load, 112.4 kW losses.

6. `Select-String` for `print(` in `mcp_server\*.py` — **nothing**.

---

## If it differs

| What you see | What it means | What to paste back |
|---|---|---|
| `test_overvoltage_skill.py` has failures | The skill wrapping, registration, or trimming is wrong. | Full pytest `-v` output for that file. |
| `mitigate_overvoltage` appears in `TOOLS` or `STANDALONE_ONLY_TOOLS` | The old tool was not fully removed from the MCP server. | The full tool list output. |
| Full `pytest` shows **>3** failures | A regression was introduced. Check for `TypeError` or import errors related to the skill refactoring. | The first 5 failure tracebacks. |
| Selfcheck numbers differ | An unrelated code change affected the circuit load path. | `git status` and `git diff --stat`. |
| `print(` matches in `mcp_server/*.py` | A stray `print()` was added, corrupting the stdio JSON-RPC framing. | The exact file and line number from `Select-String`. |
