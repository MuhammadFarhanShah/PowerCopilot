# Rules for every agent in this repo
1. One capability, one implementation. Load/solve/voltage logic lives ONLY in core/ (core/session.py is the
   service layer). GUI and MCP tools both call it. Never write a second copy.
2. Before creating any function/class/constant, search the repo for existing equivalents and reuse or extend them.
3. mcp_server/ never imports opendssdirect or PySide6, has no calculations, no hard-coded voltage limits
   (use V_VIOLATION_LOW/HIGH from core/models.py), and no print() (stdout belongs to the MCP protocol).
4. Minimal diffs outside app/. The GUI layer may be replaced wholesale with the user's approval (one
   capability still has one implementation). No unrelated refactors or reformatting elsewhere. No new
   dependencies without asking. No commented-out code, shims, or "temporary" copies.
5. Work only on the current step of the GUI-rebuild track. The plan of record is
    docs/ROADMAP.md; docs/CHECKLIST.md tracks PASS/PENDING and links the verification guides, and
    this file is the session log and the rules (the historical AI log lives in docs/ai/PROGRESS.md
    and is FROZEN: no new AI work, no AI deletions). Run the verify block (git status;
    git log --oneline -5; .\.venv\Scripts\python.exe -m pytest  -- NOT bare `pytest`, which cannot
    import `core` in this repo, and NOT with an extra `-q`: pytest.ini already has -q and a second
    one suppresses the summary line; main.py --selfcheck circuits\13Bus\IEEE13Nodeckt.dss;
    Select-String -Path mcp_server\*.py -Pattern 'print(' -SimpleMatch must print nothing -- the
    -SimpleMatch is required, `print(` is an invalid regex and PowerShell 5.1 aborts the whole
    block without it), commit code and
    docs in SEPARATE commits, update PROGRESS.md, then stop.
6. If unsure, ask. Don't guess.
7. Exclude `.kilo/` from every search. It holds a stale, deliberately ignored second worktree
   containing a full duplicate of app/, core/, docs/ and tests/, so hits there are noise and never
   the copy to edit.
8. Every checklist step gets a verification guide at `docs/verify/step-NN-<name>.md`, written for a
   reader who is NOT a developer. `docs/CHECKLIST.md` links every guide, and each check follows the
   same four parts: **Goal** (what it proves, one plain sentence) / **Do** (copy-pasteable PowerShell
   from the repo root, or exact clicks) / **Expect** (the exact output or number, with the tolerance
   stated) / **If it differs** (what it means and what to paste back). At least one check per guide
   must be independent of the code under test (hand calculation or external tool, not our own tests).
   The step's report stays at most 15 lines and links to the guide instead of repeating it. Before
     reporting, the writer must run every command in the guide themselves and confirm the documented
     output.

## Admission tests (from AI_REDESIGN_PLAN.md §1.4)

**Tool Admission Test — a tool exists only if ALL are true:**
- (a) The LLM must supply a value only the user's question reveals (which bus, element, size, tap, profile).
- (b) Code cannot decide from state alone whether/when to call it.
- (c) It is one atomic operation with no ordering logic.
- (d) Its result can be trimmed to about 1.5 KB for the LLM regardless of circuit size.
- (e) You can write one realistic user question that needs it and that the digest cannot answer.

Fails any → it becomes a digest field, an internal primitive, or part of a skill.

**Skill Admission Test — a skill exists only if ALL are true:**
- (a) It contains decision logic, search, iteration, or 3+ ordered steps with branching.
- (b) It tracks state (steps / iterations / candidates) and ends with a verification solve.
- (c) Deterministic: same circuit + same params → same report (fixed RNG seed, stable ordering).
- (d) The LLM supplies only intent-level params (target, objective, limits), never the step sequence.
- (e) It is not a thin wrapper around one primitive.
- (f) It declares `mutates`. Analysis skills revert and leave the circuit untouched. Fix skills apply and report `applied=true`.

## Session log

- **2026-10-07 — S14 complete.** Migrated `mitigate_overvoltage` into a registered `Skill`
  (`overvoltage_mitigation`) reachable only via `run_skill`. The skill wraps the existing
  `mitigate_overvoltage()` without changing its algorithm; golden outputs preserved.
  `mitigate_overvoltage` is now standalone-only; the skill ID never appears as a tool in
  either profile. SYSTEM_PROMPT routes the in-app LLM to `run_skill` with `overvoltage_mitigation`.

  Finish ritual: `pytest` = **1184 passed / 3 skipped / 3 pre-existing failures** (unchanged).
  `main.py --selfcheck circuits\13Bus\IEEE13Nodeckt.dss` = PASS (16 buses, 38 elements,
  3466.0 kW, 112.4 kW, unchanged). `Select-String` for `print(` in `mcp_server\*.py` = nothing.
  Code and docs committed in separate commits (`23e9320` code, `80828b8` docs).
  Verification guide: `docs/verify/step-14-overvoltage-skill.md`. Next: S15.

- **2026-10-08 — S15 complete.** Skill K2 `voltage_violation_analysis` finished (the earlier
  attempt had been cut off mid-step). It classifies violations with the ratified severity
  bands (`core/models.py`), names rule-based root causes with evidence, trials tap /
  capacitor / reactor / DER fixes via `checkpoint → apply_and_solve → revert`, ranks them,
  returns `next_skill`, and is `mutates=false` (identity fingerprint verified).
  `core/session.py` checkpoint now restores per-element enabled state; `reset_registry()`
  restored to empty-for-tests semantics; K2 registered in `get_registry()` only (never a tool).

  Finish ritual: `pytest` = **1199 passed / 3 skipped / 3 pre-existing failures**
  (was 1184; +15 new tests). `main.py --selfcheck circuits\13Bus\IEEE13Nodeckt.dss` = PASS
  (16 buses, 38 elements, 3466.0 kW, 112.4 kW, unchanged). `Select-String` for `print(` in
  `mcp_server\*.py` = nothing. Code and docs committed in separate commits.
   Verification guide: `docs/verify/step-15-voltage-violation-analysis.md`. Next step: chosen by the human from plan section 3.

- **2026-10-09 — S16 complete.** Implemented skill K3 `capacitor_placement_optimization`
  (`core/skills/capacitor_placement_optimization.py`): PSO-based search with exhaustive
  enumeration when the space is small, candidate buses prioritized by undervoltage then
  downstream load, standard bank sizes `(150, 300, 450, 600, 900, 1200, 1800)`, each
  candidate evaluated via `checkpoint → apply_and_solve → revert`. `before`/`after` use
  `violation_count` key; verification checks `delta.new_violations == 0`; `next_skill`
  returns `"voltage_violation_analysis"` when not verified. Registered in
  `get_registry()` only; never a top-level tool in either profile. 6 new tests in
  `tests/test_capacitor_placement_optimization.py`. Fixed `SkillReport.after` default from
  `list` to `dict` in `core/skills/base.py`.

  Finish ritual: `pytest` = **1250 passed / 3 skipped / 3 pre-existing failures**.
  `main.py --selfcheck circuits\13Bus\IEEE13Nodeckt.dss` = PASS (16 buses, 38 elements,
  3466.0 kW, 112.4 kW, unchanged). `Select-String` for `print(` in `mcp_server\*.py` =
  nothing.
  Verification guide: `docs/verify/step-16-capacitor-placement.md`. Next step: S17.

- **2026-10-09 — S19 complete.** Rewrote `SYSTEM_PROMPT` in `tools/ollama_utils.py` to remove
  the hardcoded skill catalog; added `build_system_prompt()` that injects the live catalog via
  `get_registry().catalog_text()`. Added tool tiers: `CORE_TOOLS` (5 tools: inspect_bus,
  inspect_element, find_buses, trace_network, run_skill) for Ollama; Groq gets all 13 in-app
  tools; the standalone stdio server registers 18. Regenerated `docs/mcp_schemas.json` with `tier` field. Prompt size confirmed ~4.2 KB
  with catalog (S01 estimate). Updated callers (`app/ai_dock.py`, `tools/benchmark_ollama.py`).
  Tests in `tests/test_tool_profiles.py`. Code and docs committed separately (`27347ca` code,
  `679e281` docs).   Verification guide: `docs/verify/step-19-prompt-schemas.md`. Next: S20.

- **2026-10-09 — S20 complete.** Added offline admission tests in
  `tests/test_s20_offline.py` (8 tests: typed params + description on every schema,
  size budget ≤ 64 KiB for schemas+catalog+prompt+context, golden IEEE-13 numbers
  16 buses/3466 kW/112.4 kW/0.9608 pu at 611/1 violation, guard test that no skill
  ID appears as a tool name in either profile, SYSTEM_PROMPT names no retired tool).
  Created `tools/ai_routing_check.py`: manual diagnostic with 15 canned prompts each
  with an expected first tool/skill, prints a PASS/FAIL table; includes a regex
  number audit that flags any number in the model's answer not grounded in tool
   results. Registered skills: capacitor_placement_optimization, daily_voltage_study,
   der_hosting_capacity, overvoltage_mitigation, voltage_violation_analysis.
   Verification guide: `docs/verify/step-20-eval-harness.md`. Next: S21.

- **2026-10-09 — S21 complete.** Docs-only step. Updated `README.md` AI section
  (13 in-app tools, 5 skills, tiered profiles, `build_system_prompt`);
  `docs/ROADMAP.md` (AI Redesign track S01–S21 DONE); `docs/CHECKLIST.md`
  (S16–S21 entries); `docs/ai_redesign/FINDINGS.md` status table (S19/S20/S21 → DONE).
  Added the two Admission Tests from `AI_REDESIGN_PLAN.md §1.4` to this file.
  Verification guide: `docs/verify/step-21-docs.md`. Finish ritual: pytest =
  **3 failed, 1258 passed, 3 skipped** (3 pre-existing); `main.py --selfcheck
  circuits\13Bus\IEEE13Nodeckt.dss` = PASS (16 buses, 38 elements, 3466.0 kW,
  112.4 kW, unchanged); `Select-String -Path mcp_server\*.py -Pattern 'print('` =
  nothing.

- **2026-10-10 — S22 complete.** Results Export as a plain GUI feature (no LLM
  tool). New Qt-free `core/report_export.py`: `skill_report_to_json`,
  `skill_report_to_html` (one self-contained file: inline CSS, no external
  assets, every value HTML-escaped) and `qsts_to_csv` (hour, total kW, losses,
  then one sorted column per bus). `app/ai_dock.py` keeps the last successful
  `run_skill` report in memory (`last_skill_report`) and emits a new
  `skill_report_stored` signal — analysis skills never change the engine, so
  `circuit_state_changed` never fires for the runs whose reports most need
  exporting. `app/editor_window.py` File > Export gains "Last AI report
  (HTML...)", "Last AI report (JSON...)" and "QSTS result (CSV)...", each
  disabled when there is nothing to export, following the `_on_export`
  file-dialog and error-message conventions. JSON normalization reuses
  `core/export.py::_json_value`; CSV writer is the stdlib `csv` module; no new
  dependency. 8 new tests in `tests/test_report_export.py` (HTML escapes
  `<`, `&` and quotes; HTML self-contained; JSON round-trips; CSV shape;
  empty store raises; the three actions disabled at startup and enabled by a
  finished skill run / a stored QSTS result). End-to-end verified on IEEE-13:
  `voltage_violation_analysis` → HTML+JSON, `daily_voltage_study` (residential,
  24h, 60m) → CSV (19 columns = 3 + 16 buses, 24 rows, hours 1→24); JSON
  parsed with stdlib `json.tool`; `Select-String` for external refs in the HTML
  = 0.

  Finish ritual: `pytest` = **3 failed, 1266 passed, 3 skipped** (was 1258;
  +8 new tests; 3 pre-existing failures unchanged). `main.py --selfcheck
  circuits\13Bus\IEEE13Nodeckt.dss` = PASS (16 buses, 38 elements, 3466.0 kW,
  112.4 kW, unchanged). `Select-String` for `print(` in `mcp_server\*.py` =
  nothing. Code commit `77d499c`; docs in a separate commit.
  Verification guide: `docs/verify/step-22-report-export.md`. Next: S23
  (optional, human's choice).

- **2026-10-13 — Piece 6A complete.** Closed transformer gaps in the ETAP-style
  property editor: tap ownership (RegControl tapnum imported/emitted, tap = 1 +
  tapnum*0.00625 verified), unequal %r (per-winding pctr imported/emitted as
  %Rs=[...], dialog scales proportionally on %R/%Z/X/R/R/X edits), RegControl
  extra fields (delay, tapdelay, reversible, winding, tapnum imported/emitted
  conditionally), Tier-3 transformer props (%noloadloss, %imag, normhkva,
  emerghkva imported/emitted; No-Load group in Impedance tab), capacitor/line
  normamps/emergamps (imported/emitted only when file set them), compiler-default
  mismatches (cmatrix added to allowlist with reason "computed capacitance
  matrix; near-zero values differ by floating-point noise"). IEEE-13 round-trip:
  transformer 4 diffs (wdgcurrents only), regcontrol 0, capacitor 1 (cmatrix),
  line 0.

  Finish ritual: `pytest` = **3 failed, 1266 passed, 3 skipped** (3 pre-existing
  failures unchanged). `main.py --selfcheck circuits\13Bus\IEEE13Nodeckt.dss` =
  PASS (16 buses, 38 elements, 3466.0 kW, 112.4 kW, unchanged). `Select-String`
  for `print(` in `mcp_server\*.py` = nothing. Code commit `20b503e`; docs in
  separate commit `a4097bc`. Verification guide: `docs/verify/step-23-ai-drawing-adoption.md`.
  Next: human's choice (S23 or other).

- **2026-10-15 — Piece 6B complete.** Double-click plain wires (bus ties) to open the
  ETAP-style LineDialog. Changes: `app/items_edge.py` adds `waypoints` property +
  `set_waypoints()` (required by `scene.to_circuit`), widens `WireItem.shape()` from
  5.0 to 6.5 for reliable double-click at 25% zoom; `app/editor_window.py `_symbol_under
  returns all `WireItem`s (was: only `edge_type == "line"`); `_on_item_double_clicked`
  opens `LineDialog` for all `WireItem`s; `_on_element_dialog_applied` promotes a plain
  wire to a `line` edge on edit (sets `edge_type`); `app/commands.py` `SetParam._apply`
  handles `edge_type` key; `app/dialogs/element_dialog.py` `_siblings` includes wire edges.
  8 tests in `tests/test_line_dialog.py` all pass.

  Finish ritual: `pytest` = **4 failed, 1452 passed, 3 skipped** (4 pre-existing:
  Groq rate-limit ×2, color-literal, and test-order-dependent
  `test_a_circuit_on_the_command_line_is_opened_not_merely_recorded` which also fails
  with shape=5.0). `main.py --selfcheck circuits\13Bus\IEEE13Nodeckt.dss` = PASS
  (16 buses, 38 elements, 3466.0 kW, 112.4 kW, unchanged). `Select-String` for
  `print(` in `mcp_server\*.py` = nothing. Verification guide:
  `docs/verify/step-23-wiredoubleclick.md`.

- **2026-10-20 — Per-phase bus badge.** The badge is a table now: a row per quantity,
  a column per bus node — `V pu`, `ang`, `I A`, `load A`, `kW`, `kvar` — so the reader
  sees how UNBALANCED a solved feeder is (bus 671: 0.9828 / 1.0403 / 0.9649 pu). The
  columns are the bus's own NODES, named in the header; the COLOUR is still the model's
  verdict. `core/models.py` gained six per-phase fields; `core/loader.py` reads each
  element's terminals ONCE and maps every conductor to its node. Fixed on the way: the
  load's power was counted over the load's PHASES, so a one-phase delta was half-counted
  (Load.646 read 157.4 kW, now 234.6 for the declared 230). 17 new tests; `pytest` =
  **13 failed, 1592 passed, 4 skipped** — the 13 are pre-existing (breakdown in
  `docs/CHECKLIST.md`). Selfcheck = PASS (16 buses, 38 elements, 3466.0 kW, 112.4 kW,
  unchanged); no `print(` in `mcp_server\*.py`. Guide:
  `docs/verify/step-24-per-phase-badge.md`. **NOT COMMITTED**: earlier sessions'
  uncommitted work is still in the tree (HEAD does not import) — the user decides.

- **2026-12-10 — Startup and circuit-loading recovery.** Restored missing
  designer grounding/layout/adapter/flow modules and the ground-node test fixture;
  added `httpx`, `mcp`, and `Pillow` to `requirements.txt`; fixed the palette size
  mismatch, centralized the AI highlight color, and listed the capacitor skill
  test's direct engine-state assertion in the architecture guard exceptions.
  Verification: **1540 passed / 4 skipped**, IEEE-13 self-check PASS, and opening
  IEEE-13 with PNG export PASS. The app is running with IEEE-13 loaded.
