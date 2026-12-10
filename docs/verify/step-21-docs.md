# Verify S21 — Docs

## Goal

Prove that the documentation matches the code: the README AI section, ROADMAP.md,
CHECKLIST.md, FINDINGS.md status table, and AGENTS.md all reflect the S14–S20 work,
and the two Admission Tests (1.4) are present in AGENTS.md.

## Do

From the repo root:

```powershell
# 1. README mentions the AI surface correctly
Select-String -Path README.md -Pattern "run_skill"
Select-String -Path README.md -Pattern "build_system_prompt"
Select-String -Path README.md -Pattern "CORE_TOOLS"
Select-String -Path README.md -Pattern "12 in-app"

# 2. ROADMAP.md notes the AI redesign track as DONE
Select-String -Path docs\ROADMAP.md -Pattern "AI Redesign track"

# 3. CHECKLIST.md lists S16 through S21
Select-String -Path docs\CHECKLIST.md -Pattern "S21 — Docs"

# 4. FINDINGS.md status table marks S19, S20, S21 DONE
Select-String -Path docs\ai_redesign\FINDINGS.md -Pattern "^\| S19 \| DONE|^\| S20 \| DONE|^\| S21 \| DONE"

# 5. AGENTS.md has the S21 session log entry
Select-String -Path AGENTS.md -Pattern "S21 complete"

# 6. AGENTS.md contains both Admission Tests (1.4)
Select-String -Path AGENTS.md -Pattern "Tool Admission Test|Skill Admission Test"

# 7. No skill ID appears as a top-level tool in either profile (independent guard)
\.venv\Scripts\python.exe -c "from core.skills import get_registry; from mcp_server.server import create_server; import asyncio; ids=set(get_registry().skill_ids()); s=create_server(profile='in_app'); names={t.name for t in asyncio.run(s.list_tools())}; print('overlap:', ids & names)"

# 8. Finish ritual — test count unchanged from S20
\.venv\Scripts\python.exe -m pytest
Select-String -Path mcp_server\*.py -Pattern "print\("
```

## Expect

1. README matches: "run_skill", "build_system_prompt", "CORE_TOOLS", and "12 in-app"
   each appear once.
2. ROADMAP line: `**AI Redesign track — steps S01–S21 (DONE)**`.
3. CHECKLIST line: `**S21 — Docs (DONE).**`
4. FINDINGS status table: S19, S20, and S21 all show `DONE`.
5. AGENTS session log: `**2026-10-09 — S21 complete.**` present.
6. AGENTS contains both the "Tool Admission Test" and the "Skill Admission Test"
   blocks verbatim from `docs/ai_redesign/AI_REDESIGN_PLAN.md §1.4`.
7. Overlap: `set()` (no skill ID is a tool).
8. pytest: **3 failed, 1258 passed, 3 skipped** (the 3 failures are pre-existing in
   `test_engine_lock.py` and `test_open_dss.py`, unchanged). `print(` scan: nothing.

## If it differs

| What you see | What it means | What to paste back |
|---|---|---|
| Check 1 missing a term | README AI section was not updated. | The missing term. |
| Check 2/3/5 missing | A doc file was not updated; AGENTS log entry absent. | Which match failed. |
| Check 4 shows S20/S21 not DONE | FINDINGS status table is stale. | The stale rows. |
| Check 6 missing a test | An Admission Test block was not added to AGENTS.md. | Which one is missing. |
| Check 7 non-empty | A skill ID leaked as a tool name. | The overlap set. |
| Check 8 test count changed | A regression; undo the docs commit and re-check. | The pytest summary line. |
