# Verify S19 — System prompt, schemas, tool profiles

## Goal

Prove that the LLM receives a short, correct system prompt with a dynamic skill
catalog, that Ollama gets only the core tool tier while Groq gets all in-app
tools, that `docs/mcp_schemas.json` reflects the current surface, and that the
prompt size is within the original S01 estimate.

## Do

From the repo root:

```powershell
# 1. Independent hand check: the core tool set
\.venv\Scripts\python.exe -c "from mcp_server.server import CORE_TOOLS; print(sorted(CORE_TOOLS))"

# 2. Independent hand check: skill catalog is dynamic (not hardcoded in SYSTEM_PROMPT)
\.venv\Scripts\python.exe -c "from tools.ollama_utils import SYSTEM_PROMPT, build_system_prompt; sp=build_system_prompt(); print('catalog present:', 'Available skills' in sp); print('run_skill mentioned:', 'run_skill' in sp); print('SYSTEM_PROMPT no catalog:', 'Available skills' not in SYSTEM_PROMPT)"

# 3. Ollama sees only core tools; dock sees all in-app tools
\.venv\Scripts\python.exe -c "from core.session import CircuitSession; from tools.ollama_utils import get_ollama_tools_for_session; n={s['function']['name'] for s in get_ollama_tools_for_session(CircuitSession())}; print(sorted(n))"

# 4. The test suite for tool profiles
\.venv\Scripts\python.exe -m pytest tests/test_tool_profiles.py -v

# 5. The schemas file has a tier field for every tool
\.venv\Scripts\python.exe -c "import json; d=json.load(open(r'docs/mcp_schemas.json')); print('profiles:', list(d.keys())); [print(f'  {p}: {len(d[p])} tools, {sum(1 for t in d[p] if t[\"tier\"]==\"core\")} core') for p in d]"

# 6. The finish ritual
\.venv\Scripts\python.exe -m pytest
\.venv\Scripts\python.exe main.py --selfcheck circuits\13Bus\IEEE13Nodeckt.dss
Select-String -Path mcp_server\*.py -Pattern 'print\('
```

---

## Expect

1. **Core tools** — `['find_buses', 'inspect_bus', 'inspect_element', 'run_skill', 'trace_network']`
   (5 core tools, matching the plan's §1.8: read tools + run_skill).

2. **Dynamic catalog** — `catalog present: True`, `run_skill mentioned: True`,
   `SYSTEM_PROMPT no catalog: True`. The hardcoded skill list has been removed
   from `SYSTEM_PROMPT`; `build_system_prompt()` injects it at call time from
   `get_registry().catalog_text()`.

3. **Ollama core filter** — `['find_buses', 'inspect_bus', 'inspect_element',
   'run_skill', 'trace_network']` — exactly the 5 core tools.

4. **Tests** — **8 passed** (the tool_profiles tests: in_app has no retired tools,
   standalone has all 17, STANDALONE_ONLY_TOOLS drift-guard, Ollama tier filter,
   in_app full set, SYSTEM_PROMPT has no retired tool names, unknown-tool error
   names the in-app surface, and the done-when: "what is the voltage at 634?" via
   inspect_bus without a solve call).

5. **Schemas** — two profiles: `in_app` (12 tools, 5 core), `standalone` (17 tools,
   5 core). Every tool has a `"tier": "core"` or `"tier": "extended"` field.

6. **Finish ritual** — `pytest`: **3 failed, 1250 passed, 3 skipped**; the 3 failures
   are the pre-existing ones in `tests/test_engine_lock.py` and `tests/test_open_dss.py`
   (documented in `docs/ai_redesign/FINDINGS.md#blockers`). Selfcheck:
   `Buses: 16`, `Elements: 38`, `Total Load: 3466.0 kW`, `Losses: 112.4 kW`,
   `SELFCHECK: PASS`. `Select-String` for `print(` in `mcp_server\*.py`:
   **no output**.

---

## If it differs

| What you see | What it means | What to paste back |
|---|---|---|
| Check 1 list differs | The tier definitions in `mcp_server/server.py` were edited. | The printed list and `git diff mcp_server/server.py`. |
| Check 2 shows `catalog present: False` | The hardcoded catalog was not removed or `build_system_prompt` stopped injecting it. | The check-2 output. |
| Check 3 has more or fewer than 5 tools | `get_ollama_tools_for_session` or `CORE_TOOLS` changed. | The printed tool list. |
| Check 4 has failures | The tier/profile contract broke. | Full pytest `-v` output for `test_tool_profiles.py`. |
| Check 5 lacks `tier` fields or tool counts differ | Schemas not regenerated after a tool change. | The check-5 output. |
| Full `pytest` shows **>3** failures | A regression was introduced. | The first 5 failure tracebacks. |
| Selfcheck numbers differ | An unrelated change touched the circuit load path. | `git status` and `git diff --stat`. |
| `print(` matches in `mcp_server/*.py` | A stray `print()` would corrupt stdio JSON-RPC framing. | The exact file and line from `Select-String`. |
