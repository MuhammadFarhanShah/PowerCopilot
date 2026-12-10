# Verify S20 — Evaluation harness

## Goal

Prove that the AI surface — tool schemas, system prompt, skill catalog, and
routing logic — is correctly wired and within a safe size budget, **without
requiring a live LLM**. Live routing is covered by the manual
`tools/ai_routing_check.py` diagnostic, which is separate and requires a Groq
key.

## Do

From the repo root:

```powershell
# 1. Offline admission tests — all 8 must pass
\.venv\Scripts\python.exe -m pytest tests/test_s20_offline.py -v

# 2. Independent hand check: the schemas file matches the live registration
\.venv\Scripts\python.exe -c "import asyncio,json; from mcp_server.server import create_server; s=create_server(profile='in_app'); t=asyncio.run(s.list_tools()); names=sorted(t.name for t in t); print(len(t), 'tools:', names)"

# 3. Independent hand check: every skill ID is absent from the tool list (guard test)
\.venv\Scripts\python.exe -c "from core.skills import get_registry; from mcp_server.server import create_server; import asyncio; ids=set(get_registry().skill_ids()); s=create_server(profile='in_app'); names={t.name for t in asyncio.run(s.list_tools())}; print('skill ids:', sorted(ids)); print('overlap:', ids & names)"

# 4. Golden IEEE-13 numbers (not from an AI output)
\.venv\Scripts\python.exe main.py --selfcheck circuits\13Bus\IEEE13Nodeckt.dss

# 5. Size budget — schemas + catalog + prompt + context
\.venv\Scripts\python.exe -c "
import asyncio, json
from mcp_server.server import create_server, PROFILE_IN_APP
from core.skills import get_registry
from tools.ollama_utils import SYSTEM_PROMPT, build_session_context_message
from core.session import CircuitSession
async def m():
    t=await create_server(profile=PROFILE_IN_APP).list_tools()
    sz=len(json.dumps([{'name':x.name,'desc':'','inputSchema':x.input_schema} for x in t]))
    cat=' '.join(get_registry().catalog_text())
    sp=SYSTEM_PROMPT; ctx=build_session_context_message(CircuitSession())['content']
    print(f'schemas={sz/1024:.1f}KiB catalog={len(cat)/1024:.1f}KiB prompt={len(sp)/1024:.1f}KiB ctx={len(ctx)/1024:.1f}KiB total={(sz+len(cat)+len(sp)+len(ctx))/1024:.1f}KiB')
asyncio.run(m())
"

# 6. The manual routing diagnostic (requires Groq key; NOT part of pytest)
\.venv\Scripts\python.exe tools\ai_routing_check.py

# 7. Finish ritual
\.venv\Scripts\python.exe -m pytest
Select-String -Path mcp_server\*.py -Pattern 'print\('
```

---

## Expect

1. **8 passed** — `tests/test_s20_offline.py` covers:
   - `test_in_app_schemas_have_typed_params_and_description`: all 12 in_app tools have typed params + description.
   - `test_standalone_schemas_have_typed_params_and_description`: same for the 17 standalone tools.
   - `test_prompt_surface_within_size_budget`: schemas + catalog + prompt + context ≤ 64 KiB.
   - `test_golden_ieee13_bus_count_and_loads`: 16 buses, 3466.0 kW load, 112.4 kW losses.
   - `test_golden_ieee13_lowest_voltage`: lowest is 0.9608 pu at bus 611.
   - `test_golden_ieee13_has_exactly_one_violation`: exactly 1 violation (rg60 overvoltage).
   - `test_guard_no_skill_id_is_a_top_level_tool`: no skill ID appears in the tool list of either profile.
   - `test_guard_system_prompt_does_not_name_retired_tools`: SYSTEM_PROMPT never names a STANDALONE_ONLY tool.

2. **Live registration** — 12 tools in the `in_app` profile.

3. **Guard test** — 5 skill IDs: `['capacitor_placement_optimization', 'daily_voltage_study',
   'der_hosting_capacity', 'overvoltage_mitigation', 'voltage_violation_analysis']`;
   overlap with tool names: `set()` (empty).

4. **Selfcheck** — `Buses: 16`, `Elements: 38`, `Total Load: 3466.0 kW`, `Losses: 112.4 kW`,
   `SELFCHECK: PASS`.

5. **Size budget** — `schemas=8.1KiB catalog=1.4KiB prompt=2.8KiB ctx=0.3KiB total=12.6KiB`,
   all well under the 64 KiB ceiling.

6. **Routing diagnostic** — 15 prompts, each matching its expected first tool/skill; the number
   audit finds zero ungrounded numbers in answers. (Requires a Groq API key; run manually.)

7. **Full pytest** — **3 failed, 1258 passed, 3 skipped** (was 1250 + 8 new S20 tests; the 3
   failures are the pre-existing ones in `test_engine_lock.py` and `test_open_dss.py`).
   `Select-String` for `print(` in `mcp_server\*.py`: no output.

---

## If it differs

| What you see | What it means | What to paste back |
|---|---|---|
| Check 1 has failures | A schema lost its type or description, or the size budget was exceeded by a new tool. | Full pytest output for the failing test. |
| Check 2 count ≠ 12 | A tool was added or removed from the in_app profile without updating the schemas or tests. | The printed tool list. |
| Check 3 is non-empty | A skill ID leaked into the tool list — the admission guard was broken. | The printed overlap set. |
| Check 4 numbers differ | A change to the circuit loading or power-flow path affected the golden results. | `git status` and `git diff --stat`. |
| Check 5 total > 64 KiB | A schema or the catalog grew too large; the prompt may exceed model limits. | The four component sizes from check 5. |
| Check 6 reports failures | The LLM routed to the wrong tool or produced an ungrounded number. | The relevant PASS/FAIL line from the diagnostic. |
| Full pytest shows **>3** failures | A regression was introduced. | The first 5 failure tracebacks. |
| `print(` matches in `mcp_server/*.py` | A stray `print()` would corrupt stdio JSON-RPC framing. | The exact file and line from `Select-String`. |
