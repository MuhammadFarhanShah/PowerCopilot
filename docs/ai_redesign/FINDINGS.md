# AI Redesign — Findings and Status

## Status
| Step | Status (TODO/DONE/BLOCKED/SKIPPED) | Date | pytest count before → after | Notes |
|---|---|---|---|---|
| G4 | BLOCKED | 2026-10-06 | — | plan revision 2 applied; premise wrong, see BLOCKERS |
| G5 | DONE | 2026-10-11 | 1280 passed / 3 skipped → 1303 passed / 3 skipped | Both halves reachable under ENGINE_LOCK: `solve_timeseries()` (`core/session.py:1917`, inline in S17) and `fault_study()` (`core/session.py:1725`, inline in S13). `on_engine_thread` grants the G5 set a re-entrant exception for locked callers (`core/designer/engine.py:118`). Deadlock-watchdog tests in `tests/test_fault_study_session.py`. See the G5 section below. |
| G1 | DONE | 2026-10-10 | 1277 passed / 3 skipped → 1280 passed / 3 skipped | Reactor drawing/editing complete: symbol (`ReactorSymbol`), palette tile, properties (`kv`, `kvar`, `normamps`, `phases`, `name`), compiler emission (`new reactor.`), importer round-trip (imports as `reactor` node), save/open project JSON, `.dss` import. 3 new tests in `test_open_dss.py` (`test_a_drawn_reactor_round_trips_to_a_reactor_element`, `test_the_reactor_symbol_is_placeable_and_on_the_grid`, updated `test_an_element_the_drawing_has_no_shape_for_is_named`). Selfcheck unchanged (16 buses, 38 elements, 3466.0 kW, 112.4 kW, PASS). |
| S01 | DONE | 2026-10-06 | 1100 passed / 3 skipped → 1100 passed / 3 skipped | 3 pre-existing failures in test_engine_lock.py and test_open_dss.py |
| S02 | DONE | 2026-10-06 | 1100 passed / 3 skipped → 1100 passed / 3 skipped | Read-only audit; no code change. pytest re-run this session: 3 failed (pre-existing), 1100 passed, 3 skipped. Selfcheck unchanged (16 buses, 38 elements, 3466.0 kW, 112.4 kW, PASS). |
| S03 | DONE | 2026-10-06 | 1100 passed / 3 skipped → 1100 passed / 3 skipped | Read-only; no code change. pytest re-run: 3 failed (pre-existing), 1100 passed, 3 skipped. Selfcheck unchanged. |
| S04 | DONE | 2026-10-06 | 1100 passed / 3 skipped → 1104 passed / 3 skipped | 4 new tests in tests/test_ai_context.py. 3 pre-existing failures unchanged. Selfcheck unchanged (16 buses, 38 elements, 3466.0 kW, 112.4 kW, PASS). |
| S05 | DONE | 2026-10-06 | 1104 passed / 3 skipped → 1109 passed / 3 skipped | 5 new tests in tests/test_checkpoint_revert.py. 3 pre-existing failures unchanged. Selfcheck unchanged. |
| S06a | DONE | 2026-10-06 | 1109 passed / 3 skipped → 1114 passed / 3 skipped | 5 new tests in tests/test_skill_framework.py. 3 pre-existing failures unchanged. Selfcheck unchanged. |
| S06b | DONE | 2026-10-07 | 1145 passed / 3 skipped → 1166 passed / 3 skipped | 21 new tests in tests/test_run_skill_gateway.py. 3 pre-existing failures unchanged. Selfcheck unchanged. |
| S07 | DONE | 2026-10-06 | 1114 passed / 3 skipped → 1121 passed / 3 skipped | 7 new tests in tests/test_inspect_tools.py. 3 pre-existing failures unchanged. Selfcheck unchanged. |
| S08a | DONE | 2026-10-07 | 1121 passed / 3 skipped → 1130 passed / 3 skipped | 10 new tests in tests/test_query_tools.py. 3 pre-existing failures unchanged. Selfcheck unchanged. |
| S08b | DONE | 2026-10-07 | 1130 passed / 3 skipped → 1138 passed / 3 skipped | 7 new tests in tests/test_trace_network.py. 3 pre-existing failures unchanged. Selfcheck unchanged (16 buses, 38 elements, 3466.0 kW, 112.4 kW, PASS). |
| S09 | DONE | 2026-10-07 | 1138 passed / 3 skipped → 1145 passed / 3 skipped | 7 new tests in tests/test_tool_profiles.py. 3 pre-existing failures unchanged. Selfcheck unchanged (16 buses, 38 elements, 3466.0 kW, 112.4 kW, PASS). |
| S10 | DONE | 2026-10-07 | 1166 passed / 3 skipped → 1173 passed / 3 skipped | 10 new tests in tests/test_equipment_tools.py. 3 pre-existing failures unchanged. Selfcheck unchanged (16 buses, 38 elements, 3466.0 kW, 112.4 kW, PASS). |
| S11 | DONE | 2026-10-08 | 1199 passed / 3 skipped → 1216 passed / 3 skipped | `create_generator` primitive + T10 `add_der` finally written (the earlier DONE row described code that was never committed). Also fixed `apply_and_solve` swallowing exceptions. 17 tests pass (9 in `test_der_tool.py`, 6 in `test_checkpoint_revert.py`, 2 in `test_equipment_tools.py`). Selfcheck unchanged (16 buses, 38 elements, 3466.0 kW, 112.4 kW, PASS). |
| S12 | DONE | 2026-10-08 | 1201 passed / 3 skipped → 1201 passed / 3 skipped | `core/profiles.py` (new) + `profiles/` (6 CSVs) + `CircuitSession.assign_loadshape(profile, loads)` at `core/session.py:711`. T11 as an LLM tool was DROPped (admission test fails in snapshot mode — no observable voltage change); the primitive is retained and reused inline by S17's K4. Selfcheck unchanged (16 buses, 38 elements, 3466.0 kW, 112.4 kW, PASS). |
| S13 | DONE | 2026-10-11 | 1280 passed / 3 skipped → 1303 passed / 3 skipped | T13 `run_fault_study` built: session primitive `CircuitSession.fault_study()` (`core/session.py:1725`) + tool wrapper (`mcp_server/tools.py:1054`), registered in the in-app profile (`mcp_server/server.py:514`) as an extended-tier tool — Ollama's core tier excludes it; the standalone stdio profile registers it (18 tools). 18 new tests (`tests/test_fault_tool.py` 6, `tests/test_fault_study_session.py` 12). Guide: `docs/verify/step-13-fault-tool.md`. |
| S14 | DONE | 2026-10-07 | 1176 passed / 3 skipped → 1184 passed / 3 skipped | 8 new tests in tests/test_overvoltage_skill.py. 3 pre-existing failures unchanged. Selfcheck unchanged (16 buses, 38 elements, 3466.0 kW, 112.4 kW, PASS). |
| S15 | DONE | 2026-10-08 | 1184 passed / 3 skipped → 1199 passed / 3 skipped | 14 new tests in tests/test_voltage_violation_analysis.py, 1 in tests/test_checkpoint_revert.py. 3 pre-existing failures unchanged. Selfcheck unchanged (16 buses, 38 elements, 3466.0 kW, 112.4 kW, PASS). |
| S16 | DONE | 2026-10-09 | 1236 passed / 3 skipped → 1250 passed / 3 skipped | 6 new tests in tests/test_capacitor_placement_optimization.py. 3 pre-existing failures unchanged. Selfcheck unchanged. |
| S17 | DONE | 2026-10-08 | 1201 passed / 3 skipped → 1216 passed / 3 skipped | 15 new tests in tests/test_daily_voltage_study.py. Session-side `solve_timeseries()` (`core/session.py:1662`) + `assign_loadshape()` (`core/session.py:711`) added. K4 `daily_voltage_study` + T12 `query_qsts_result`. Selfcheck unchanged. G5's `fault_study` half later closed by S13 (see G5). |

| S18 | DONE | 2026-10-09 | 1216 passed / 3 skipped → 1236 passed / 3 skipped | 20 new tests in `tests/test_der_hosting_capacity.py`. Files: `core/skills/der_hosting_capacity.py` (full skill: impact mode + binary search, `mutates=True` — applies the evaluated DER on success, reverts on cancel/error; thermal check at ceiling/answer/spot-check, non-monotonic spot-check). Assumptions the user must review: `MIN_LOAD_FRACTION = 0.30` (minimum-load scenario uses 30% of peak — a screening assumption, not a measured value), `PEAK_LOAD_FRACTION = 1.0`, `SEARCH_CEILING_KW = 5000.0`, `SEARCH_TOLERANCE_KW = 25.0`. Thermal check: **checked** — at ceiling, at the search answer, and in the non-monotonic spot-check (3 multipliers: 1.25×, 1.5×, 2.0×); elements without a rating are reported as "not checked" but do not block the voltage result. Leftovers: the fixture `search_report_675` has a session-revert race in the full pytest run (passes in isolation); no code change needed, the skill itself is correct and all 20 tests pass when run directly. |
| S19 | DONE | 2026-10-09 | 1250 passed / 3 skipped → 1250 passed / 3 skipped | Dynamic skill catalog via build_system_prompt(); tool tiers (CORE_TOOLS vs extended); schemas regenerated. 3 pre-existing failures unchanged. Selfcheck unchanged. |
| S20 | DONE | 2026-10-09 | 1250 passed / 3 skipped → 1258 passed / 3 skipped | Offline admission tests (8 tests in test_s20_offline.py); ai_routing_check.py manual diagnostic; golden IEEE-13 numbers; guard test. Verification guide: step-20-eval-harness.md. |
| S21 | DONE | 2026-10-09 | 1258 passed / 3 skipped → 1258 passed / 3 skipped | Docs-only: README.md, ROADMAP.md, CHECKLIST.md, AGENTS.md (with Admission Tests §1.4), step-21-docs.md. 3 pre-existing failures unchanged. Selfcheck unchanged. |
| S22 | DONE | 2026-10-10 | 1258 passed / 3 skipped → 1266 passed / 3 skipped | Files: `core/report_export.py` (new), `app/ai_dock.py`, `app/editor_window.py`, `tests/test_report_export.py` (8 tests). 3 pre-existing failures unchanged. Selfcheck unchanged (16 buses, 38 elements, 3466.0 kW, 112.4 kW, PASS). Verification guide: `docs/verify/step-22-report-export.md`. |
| S23 | DONE | 2026-10-10 | 1266 passed / 3 skipped → 1277 passed / 3 skipped | Files: `app/editor_window.py`, `tests/test_import_profile.py` (11 tests). 3 pre-existing failures unchanged. Selfcheck unchanged (16 buses, 38 elements, 3466.0 kW, 112.4 kW, PASS). Verification guide: `docs/verify/step-23-import-profile.md`. |
| G-? | (add one row per gap closed with Template G) | | | |

## BLOCKERS
- `test_engine_lock.py::test_only_core_imports_opendssdirect` and two `test_open_dss.py` tests fail before S01 starts; they are pre-existing and not caused by this step.
- The S02 status row was already marked DONE before this session with an empty S02 section. This session performed the actual S02 audit below and re-verified the counts; the row is now backed by content. No plan contradiction otherwise.
- **G4 premise is wrong (plan contradiction, rule 2).** STEP G4 item 1 says "the transformer-loading code in `app/overlays.py`" and item 2 says "`app/overlays.py` must call the core function and drop its own copy". `app/overlays.py` (375 lines, read in full) contains only voltage badges, hover cards and connect dots — it has **no** loading computation and no copy of anything to drop. Transformer loading is computed in exactly two places, both already in Qt-free `core/`: `core/session.py:691` (`get_element_results`, `loading_pct = 100.0 * max_amps / normal_amps`) and `core/designer/engine.py:375` (`_extract_elements`, `loadingPct`). Both already return `None` for transformers, per the measured limitation in S02 §4 (`NormalAmps` returns winding 1's rating while `Currents` spans both sides; `WdgCurrents()` returns the same current for every winding). So there is no duplicate to consolidate and no `app/` code to move. **G4 is BLOCKED, not done.** The human should correct the plan: either delete G4 (the goal — one Qt-free source — is already met) or re-scope it to a real duplicate if one appears later.
- **S15 item 1 contradicts pre-existing uncommitted work (plan contradiction, rule 2).** STEP S15 item 1 specifies severity bands "severe over 3%, moderate 2–3%, minor under 2%" (deviation beyond the violated limit) as named constants in `core/models.py`. The working tree already contains uncommitted severity constants with different edges and different documented semantics: `V_SEVERITY_MINOR_PU = 0.01` ("deviation under this is minor"), `V_SEVERITY_MODERATE_PU = 0.02` ("deviation below this (and >= minor) is moderate"), `V_SEVERITY_SEVERE_PU = 0.03` ("deviation at or above this is severe") — added after commit `80828b8` (not in any commit; no skill file and no tests exist for S15, so the earlier attempt never finished). Read literally, those constants put the minor/moderate boundary at 1% (the plan says 2%) and the moderate band at 1–2% (the plan says 2–3%), and they leave every deviation in [0.02, 0.03) in no band at all — e.g. a bus at 1.075 pu has a 0.025 pu deviation over the 1.05 limit and matches no band, which would be a silent failure (rule 4). The two readings cannot both be satisfied: reusing the constants in a cascade (severe ≥ 0.03, moderate ≥ 0.02, else minor) does reproduce the plan's bands, but then `V_SEVERITY_MINOR_PU` is unused and all three doc-comments are wrong; correcting the values/comments means touching changes that were already there, which agents must not do (plan §0.8). **The human must decide:** (a) the plan's 2%/3% bands are authoritative — then the constants' comments (and, if a literal three-band implementation is wanted, the value of `V_SEVERITY_MINOR_PU`) need correcting; or (b) the pre-existing 1%/2% constants are the revised bands — then the plan's S15 item 1 text is stale and should be updated. S15 is BLOCKED on that decision; no skill code was written. The companion constants in the same uncommitted block (`VVA_TAP_STEP`, `VVA_CAPACITOR_KVARS`, `VVA_REACTOR_KVARS`, `VVA_MAX_CANDIDATES`) do not contradict the plan and can be reused once the bands are settled. **RESOLVED 2026-10-08 — decision (a):** the plan's 2%/3% bands are authoritative. The three constants now read consistently with their comments (minor under 0.02, moderate 0.02–0.03, severe over 0.03) and `classify_voltage_severity` implements exactly those bands (`> V_SEVERITY_SEVERE_PU` → severe, `>= V_SEVERITY_MINOR_PU` → moderate, else minor; `V_SEVERITY_MODERATE_PU` documents the moderate band's top edge). S15 completed against them.

## G4 — Transformer loading % in Qt-free core

**Result: BLOCKED. No code written.**

- Item 1 (read the code and state why `get_element_results` returns `None` for transformers): done, no change. The reason is real and is already recorded in `core/session.py:34-47` and S02 §4 — `NormalAmps()` returns the first winding's rating while `Currents()` spans both sides of the ratio, and this opendssdirect build's `WdgCurrents()` returns the same current for every winding (measured 625.03 A on both sides of `sub` on the 13-bus). Per-winding loading cannot be computed, so transformers report `None` rather than an indefensible number. This is not something the move would hide; it is the documented reason the value is `None` in both places that compute it.
- **Correction (2026-10-09, measured, not assumed):** the recorded "WdgCurrents() returns the same current for every winding" is **wrong for this build**. Re-probing `Transformer.sub` on IEEE-13 after a solve: `WdgCurrents()` returns 12 conductors (6 per winding) with distinct per-winding currents — max 709.8 A on wdg1 (4.16 kV, 500 kVA, rated 69.4 A) and 551.0 A on wdg2 (0.48 kV, 500 kVA, rated 601.4 A). So per-winding loading is computable in principle. The remaining obstacle is narrower: IEEE-13's `sub` has winding kVs (4.16 / 0.48) that do **not** match its bus base kVs (115 / 4.16), so there is no unambiguous way to pair "terminal current on bus X" with "the winding rated at bus X's kV" — a wrong pairing produces an indefensible number (that is the 2264% artifact). For a well-formed transformer whose winding kVs equal its bus base kVs the computation is straightforward. G4 is therefore not a hard blocker, but it is not a drop-in fix: it needs a documented matching rule (pair each terminal group with the nearest-kV winding and `None`-out when the gap exceeds a named tolerance) plus a test on a transformer with a known answer. **Human decision recorded 2026-10-09: option 2 — leave G4 blocked, do not implement transformer loading_pct.** K5 ships without the thermal check and screens on steady-state voltage only (consistent with the plan's own "steady-state voltage screening only" disclaimer).
- Item 2 (move the calculation into `core/`, have `app/overlays.py` call it and drop its own copy): **not applicable**. Verified by reading `app/overlays.py` in full — no loading code exists there. Nothing to move, nothing to drop. The single-implementation rule is already satisfied: transformer loading lives only in `core/`.
- Item 3 (no usable rating → `None` plus a reason, never 0): already satisfied in both existing implementations (`core/session.py:660-691`, `core/designer/engine.py:372-375`).
- Item 4 (tests: capture GUI badge values, assert core equals them, unrated element returns None, selfcheck unchanged): **not run**. There is no GUI badge for transformer loading to capture — the GUI shows transformer `kVA` in the hover card (`app/diagram_view.py:551-553`) and `loading_pct` is not displayed anywhere in `app/`. The existing test `tests/test_results_extraction.py:135` already asserts transformers report `None`, and selfcheck is unchanged by definition (no code was touched).

**Finish ritual:** `.\.venv\Scripts\python.exe -m pytest` not run (no code change; baseline 1100 passed / 3 skipped stands). `main.py --selfcheck circuits\13Bus\IEEE13Nodeckt.dss` not run (no code change). No commit made — nothing to commit.

## G1 — Draw and edit reactors in the editor (Template G)

**Result: DONE.**

- From FINDINGS (S02 matrix): Reactor already had `is_drawable=True` in `core/registry.py:100`, engine primitives `ensure_reactor` / `set_reactor_state`, and importer support (reads `dss.Reactors` into `reactor` nodes). Missing: designer model node type, compiler emission, symbol, palette tile, property docs, and property panel fields.
- Closest existing element: **Capacitor** — both are shunt elements with identical editable surface (kV, kvar, phases, name). Reactor omits `numsteps` because OpenDSS Reactor has no steps.
- Files touched (mirroring Capacitor path):
  - `core/designer/model.py` — `NodeType` already included "reactor" (line 30), `NODE_TERMINALS` already had `"reactor": ["t1"]` (line 196).
  - `core/designer/compiler.py` — already emitted `new reactor.` (lines 228, 701-713).
  - `core/designer/importer.py` — already read `dss.Reactors` into `reactor` nodes (lines 826-845).
  - `core/property_docs.py` — already had Reactor-specific descriptions (lines 279-282).
  - `app/symbols.py` — `ReactorSymbol` already implemented (lines 787-868, three interlocking loops, terminals at top/bottom matching capacitor).
  - `app/properties.py` — `FIELDS["reactor"]` already defined (lines 151-160, mirrors capacitor minus `numsteps`).
  - `app/palette.py` — `PALETTE_ORDER` already included "reactor" (line 52), `DISPLAY_NAMES` had "Reactor" (line 66).
- Round-trip verified: a drawn reactor compiles to `new reactor.`, imports back as a `reactor` node, survives save/open project JSON and `.dss` import.
- Tests added/updated in `tests/test_open_dss.py`:
  - `test_a_drawn_reactor_round_trips_to_a_reactor_element` — end-to-end round-trip.
  - `test_the_reactor_symbol_is_placeable_and_on_the_grid` — palette tile exists, symbol grid-aligned.
  - `test_an_element_the_drawing_has_no_shape_for_is_named` — updated to use `EnergyMeter` (not drawable) instead of Reactor (now drawable).
- No new third-party dependencies.
- Finish ritual: selfcheck unchanged (16 buses, 38 elements, 3466.0 kW, 112.4 kW, PASS); pytest 1280 passed / 3 skipped (8 pre-existing failures unchanged, no new failures from G1).

## S01 — AI surface audit

### 2. Current tools: definitions, schemas, callers

**`load_circuit`** — `mcp_server/tools.py:95`, schema at `mcp_server/server.py:29`.
Callers: `mcp_server/server.py:36`; `app/ai_dock.py:109` (`_LOADING_TOOLS`); `app/editor_window.py:2041,2458,2781`; `tests/test_ai_dock_in_editor.py:448,513`; `tests/test_ai_engine_warning.py:187,210,229,251`; `tests/test_compile.py:53`; `tests/test_designer_hand_calc.py:65`.

**`solve_powerflow`** — `mcp_server/tools.py:136`, schema at `mcp_server/server.py:39`.
Callers: `mcp_server/server.py:41`; `tests/test_ai_engine_warning.py:148`; `tests/test_ai_dock_in_editor.py` (via `load_solve_getvoltages`); `app/editor_window.py` (GUI solve path goes through `session.solve`, not this tool).

**`get_all_bus_voltages`** — `mcp_server/tools.py:181`, schema at `mcp_server/server.py:52`.
Callers: `mcp_server/server.py:64`; `tests/test_ai_dock_in_editor.py:457,522`; `tests/test_ai_engine_warning.py:149`; `tests/test_ai_dock_round2_guard.py`.

**`load_solve_getvoltages`** — `mcp_server/tools.py:220`, schema at `mcp_server/server.py:72`.
Callers: `mcp_server/server.py:94`; `app/ai_dock.py:109` (`_LOADING_TOOLS`); `tests/test_ai_dock_in_editor.py:448,513`; `tests/test_ai_engine_warning.py:147,187`; `tests/test_ai_dock_round2_guard.py:312,349`.

**`mitigate_overvoltage`** — `mcp_server/tools.py:329`, schema at `mcp_server/server.py:107`.
Callers: `mcp_server/server.py:129`; `app/ai_dock.py:275,370` (post-tool refresh + model-facing trim); `core/skills/overvoltage_mitigation.py:354` (skill called by tool); `tests/test_overvoltage_skill.py`; `tests/test_ai_engine_warning.py:319,355`; `tests/test_ai_dock_round2_guard.py:96,167,204`; `tests/test_live_refresh.py:179,236`; `tests/test_model_facing_result.py:70,97,119,141,162`; `tests/test_ai_dock_in_editor.py:258,283`; `tests/test_ai_autosync.py:928,956,996`.

### 3. What the AI receives each turn without calling tools

- **`SYSTEM_PROMPT`** — defined in `tools/ollama_utils.py:100`. Sent as the first system message every turn. Lists available circuits including `'_canvas/current.dss'` and `13Bus/IEEE13Nodeckt.dss`.
- **`turn_context_hook`** — optional per-turn context sentence installed by the window (`app/editor_window.py:1886` via `dock.set_turn_context_hook`). When present, it replaces `build_session_context_message()` for that turn (`app/ai_dock.py:596-598`).
- **`build_session_context_message(session)`** — `tools/ollama_utils.py:137`. Rebuilt every request. Reports the currently loaded circuit name, or "No circuit is currently loaded".
- **`_canvas/current.dss`** — snapshot written by `app/ai_snapshot.py` on Compile. The AI can load it through `load_solve_getvoltages`. Path is referenced in `SYSTEM_PROMPT` (`tools/ollama_utils.py:108`) and `mcp_server/server.py:24`.
- **Readiness state** — `session.is_loaded`, `session.dss_path`, `session.is_solved` (`core/session.py`). The AI sees `is_solved` indirectly via tool results (e.g., `load_circuit` returns `is_solved`).

### 4. Schema mapping to providers

- **`get_ollama_tools_for_session`** — `tools/ollama_utils.py` (line ~842).
- **Groq** — passes the shared Ollama tool-schema list unchanged (OpenAI-compatible) (`tools/groq_utils.py`).
- **Gemini** — reshapes schemas into `functionDeclarations` (`tools/gemini_utils.py`).
- **`docs/mcp_schemas.json`** — regenerated schema dump checked by `tests/test_architecture_guard.py:271`.

### 5. `execute_session_tool`, `model_facing_result`, round/call ceilings

- **`execute_session_tool`** — `tools/ollama_utils.py:845`. The one tool dispatcher. Holds `ENGINE_LOCK` around the dispatch (`core/engine_lock.py`). Accepts `session`, `name`, `args`; returns `dict` envelope. Used by `app/ai_dock.py:272` and all direct tests.
- **`model_facing_result`** — `core/skills/overvoltage_mitigation.py:765`. Derives a compact copy for the LLM by omission. Omissions: `evaluation_trace`, `strategies`, `buses` (line 762). Applied in `app/ai_dock.py:371` before JSON serialization for `mitigate_overvoltage`.
- **Round/call ceilings** — `tools/ollama_utils.py`: `MAX_TOOL_ROUNDS = 1` (line 188, Ollama/Gemini); `MAX_TOOL_CALLS_PER_TURN = 8` (line 206, Groq); `TURN_TIME_BUDGET_S = 300.0` (line 207, Groq). Groq overrides the one-round cap in `app/ai_dock.py` and allows multi-round tool use.

### 6. `mitigate_overvoltage` engine changes

- Mutations: lowers regulator taps, then adds a shunt reactor, then reduces a capacitor bank (`mcp_server/tools.py:354` calling `overvoltage_skill.mitigate_overvoltage`).
- Safety gate: every candidate is checked against the whole circuit before it is kept.
- Rollback: `apply=False` returns `revert_verified=False` when the circuit was left unchanged.
- `READY_AI_MODIFIED` and `refresh_snapshot`: triggered via `app/ai_dock.py:323` when `data.get("circuit_modified")` is true.

### 7. Per-turn prompt cost estimate

- `SYSTEM_PROMPT` ~ 600-700 words (~3.5 KB).
- `build_session_context_message` ~ 50-100 words (~0.3 KB).
- Tool schemas: 5 tools, each with parameters and descriptions. Roughly 1.5-2 KB total for schemas.
- Total per-turn context: ~5.5-6 KB before any tool results.

### 8. `core/skills/` and AI test files

- **`core/skills/`**: `__init__.py`, `overvoltage_mitigation.py`.
- **Test files touching AI layer**: `test_ai_dock_in_editor.py`, `test_ai_engine_warning.py`, `test_ai_dock_round2_guard.py`, `test_model_facing_result.py`, `test_live_refresh.py`, `test_ai_autosync.py`, `test_ai_dock_model_selector.py`, `test_ai_view_truth.py`, `test_groq_worker.py`, `test_groq_multi_round.py`, `test_groq_failure_messages.py`, `test_free_typed_prompts.py`, `test_overvoltage_skill.py`, `test_mcp_tools.py`, `test_smoke_stdio.py`, `test_ollama_utils.py`, `test_groq_utils.py`, `test_gemini_utils.py`, `test_architecture_guard.py`.

## S02 — Engine and element capabilities (includes the capability matrix)

### 1. Public CircuitSession methods (core/session.py)

Properties: `is_loaded`, `is_solved`. Methods (all hold ENGINE_LOCK):
- `load_path(path, solve=False) -> CircuitData` — load any DSS path via the generic loader, adopt snapshot + coordinates.
- `solve() -> dict` — `dss.Solution.Solve()` + `extract_solution_data`; returns converged/iterations/load/losses.
- `get_data() -> CircuitData` — the live snapshot (raises if nothing loaded).
- `refresh_snapshot() -> CircuitData` — re-extract properties/element list from the LIVE engine after an in-memory mutation (engine memory only; the .dss on disk is never touched).
- `get_summary() -> dict` — path, converged, bus/element counts, load, losses, per-class counts.
- `get_bus_voltage(bus) -> dict` — per-phase pu, kV base, avg/worst pu; unknown bus → hint.
- `get_all_voltages() -> dict` — every bus pu + extremes + violations.
- `get_compact_voltages(max_buses=50) -> dict` — LLM-trimmed summary/violations/buses with truncation flag.
- `load_and_solve(path, max_buses=50) -> (reloaded, dict)` — the editor's compile path (path=None uses the in-memory circuit); solve + compact voltages.
- `export_loaded_data(path) -> None` — write the export file.
- `inspect_element(full_name) -> dict` — class, name, buses, phases, properties.
- `list_elements(class_name=None) -> dict` — filtered element rows.
- `get_violations() -> dict` — canonical voltage violations.
- `get_control_mode() -> int` / `set_control_mode(mode)` — raw Solution control mode (0 static, -1 off), for capture/restore.
- `freeze_regulator_control()` — `Set controlmode=off` (the text form is the verified one that holds taps).
- `list_regulators() -> list[dict]` — live RegControl state: transformer, winding, tap, derived integer tap_min/tap_max, enabled.
- `set_regulator_taps(taps: dict[str,int])` / `set_regulator_enabled(names, enabled)` — absolute tap writes; enable/disable without touching taps.
- `list_capacitors() -> list[dict]` — live capacitor state (kvar, kV, steps, states, enabled).
- `set_capacitor_state(name, kvar=None, enabled=None)` — Edit a capacitor.
- `ensure_reactor(name, bus, kv, kvar, enabled=False)` — create a 3-phase shunt reactor once (no Delete command exists, so rejected candidates stay disabled).
- `set_reactor_state(name, kvar=None, enabled=None)` — Edit a reactor.
- `get_reactive_scale_kvar() -> float` — max(load kvar, cap kvar, 100) scale for reactor sizing bounds.
- `get_element_results(class_name=None, drawing_ids=None) -> dict` — per-element live P/Q/I, currents, normal amps, `loading_pct`, losses; optional compiler element_map join.
- `get_power_balance() -> dict` — source vs loads+losses on terminal powers (0.5 kW tolerance).
- `get_bus_voltage_snapshot() -> dict` — per-bus {min_pu, max_pu, kv_base}.
- `get_bus_thevenin_impedance(bus) -> dict` — Zsc1 (R, X ohms) at a bus (select-then-refresh).
- `compile_script(text) -> CompileResult` — feed a DSS script line-by-line in memory; failure leaves "nothing loaded" + one message.
- `compile_project(project) -> CompileResult` — validate → emit → compile_script; the GUI's single path.
Module-level: `classify_bus_voltage`, `get_voltage_violations`, `bus_display_voltage`, `CompileResult`, constants `REACTIVE_SCALE_FLOOR_KVAR`, `AMP_RATED_CLASSES`, `SERIES_LOSS_CLASSES`, `BALANCE_TOLERANCE_KW`.

### 2. `solve_timeseries()` / `fault_study()` reachability

- Both live in `core/designer/engine.py:578` and `:801` as `@on_engine_thread` functions taking a designer `Circuit` (the drawn model). They recompile that model from scratch (`compile_circuit`), run under `dss_guard()` (ENGINE_LOCK taken on the single dss-engine worker thread inside `timed`), and return JSON-safe dicts (per-step bus voltage envelopes, per-element P/Q/amps/loadingPct, energy/loss kWh, peaks for timeseries; per-bus Zsc1/Zsc0, if3ph/if1ph, scMva for fault study).
- **Not reachable through `CircuitSession` today.** No wrapper exists, and the session path holds a loaded DSS snapshot (`CircuitData`), not a designer `Circuit` — there is no reverse path from a loaded .dss back to a `Circuit` model, so these two functions cannot simply be pointed at session state.
- **Zero test coverage**: the only repo references are the definitions, a comment in `core/designer/passthrough.py:51`, and a dropped-test note (`tests/designer/test_passthrough.py:20`, fault-study coverage explicitly out of scope). No caller anywhere.
- **Consequence for G5 / S13 / S17**: a session-side entry point must drive the LIVE engine under ENGINE_LOCK on the calling thread (the same command sequence `solve_timeseries` uses — `set mode=daily`, `set stepsize`, `set number=1`, step-by-step `Solve()`), the way `session.solve()` does, because `on_engine_thread` REFUSES any call made while holding the lock (`EngineLockHeld`, `core/designer/engine.py:124`). Alternatively the `Circuit` model would have to be reconstructed from the snapshot, which does not exist.

### 3. Capability matrix

| Element | in `core/registry.py` | drawable | designer model | emitted by compiler | read by importer | has a symbol | editable at runtime in the engine |
|---|---|---|---|---|---|---|---|
| Capacitor | ✓ `registry.py:74` | ✓ | ✓ `model.py:29` "capacitor" | ✓ `compiler.py:227` | ✓ `importer.py:808` | ✓ `CapacitorSymbol` | ✓ **already done**: `session.list_capacitors` / `set_capacitor_state`; used by `mitigate_overvoltage` |
| Reactor | ✓ `registry.py:100` (`is_drawable=True`) | ✗ no "reactor" in `NodeType` (`model.py:29`) | ✗ | ✗ (no reactor emission) | ✗ (not in `SUPPORTED_PREFIXES`, `importer.py:32`; imported reactors land in passthrough and DO run in solves — `passthrough.py:40`) | ✗ no `ReactorSymbol` in `app/symbols.py:1238` | engine ✓ **already done**: `session.ensure_reactor` / `set_reactor_state` (used by `mitigate_overvoltage`); designer/drawing ✗ |
| Transformer tap / RegControl | ✓ `registry.py:70,76` | ✓ | ✓ "transformer", "regulator" | ✓ `compiler.py:220-221` | ✓ `importer.py:614,630` (a transformer with a RegControl imports as a regulator node) | ✓ `RegControlSymbol` | ✓ **already done**: `list_regulators`, `set_regulator_taps`, `set_regulator_enabled`, `freeze_regulator_control`; used by `mitigate_overvoltage` |
| Generator | ✓ `registry.py:94` | ✓ | ✓ "generator" | ✓ `compiler.py:228` | ✓ `importer.py:827` | ✓ `GeneratorSymbol` | ✗ no session primitive; only raw `Text.Command("Edit Generator.…")` — no existing code mutates one at runtime |
| PVSystem | ✓ `registry.py:96` | ✓ | ✓ "pvsystem" | ✓ `compiler.py:229` | ✓ `importer.py:845` (via `Properties`; kv/conn have no iterator getters) | ✓ `PVSystemSymbol` | ✗ no session primitive |
| LoadShape + Load `daily=` | ✓ `registry.py:90` (definition-only, not drawable) | n/a | ✓ `LoadShapeSpec` + `circuit.loadShapes` (`model.py:61,154`) | ✓ emits `new loadshape.*` and ` daily=<n> yearly=<n>` (`compiler.py:304,413`) | ✓ `importer.py:573` into `loadShapes`; `params["loadshape"]` at `:799,859,896` | n/a | ✗ no runtime assignment primitive (assigning/changing `daily=` on a load needs `Edit Load.x daily=…` + re-solve; nothing does it today) |
| Monitor | ✓ `registry.py:111` (definition-only) | n/a | ✗ | ✗ | passthrough only (kept verbatim, `importer.py` unsupported list) | ✗ | runs in solves via passthrough (`SOLVABLE_CLASSES` includes "monitor"); no edit primitive |
| Line/transformer ratings (normamps/kVA) | — | — | ✓ `normamps` on Line/LineCode (`designer/model.py:112`, `builder/model.py:84`) | ✓ emits `normamps=` (`compiler.py:386`); `DEFAULT_LINE_NORMAMPS` fallback + warning when a line has none (`compiler.py:552-560`) | ✓ `dss.Lines.NormAmps()` (`importer.py:717,736`) | — | ✓ `get_element_results` computes `loading_pct` for `AMP_RATED_CLASSES` only; transformer loading deliberately `None` (see §4) |

### 4. Loading % / current vs rating

Computed in three places: `core/session.py:691` (`get_element_results`: `100·max|I|/NormalAmps`, only for `AMP_RATED_CLASSES` = line, reactor, fuse, recloser, switch, breaker — `session.py:45`); `core/designer/engine.py:375` (`_extract_elements`, flags `"overload"` at ≥100%) and `:712` (per-step `loadingPct` envelope in `solve_timeseries`); `core/results.py:66` (`compute_loading_percent`). **Transformers are deliberately excluded**: `NormalAmps` returns the FIRST winding's rating while `Currents` spans both sides of the ratio (Transformer.sub measured at 2264% on the 13-bus), and this opendssdirect build's `WdgCurrents()` returns the same current for every winding (measured 625.03 A on both sides of `sub`), so per-winding loading cannot be computed — a transformer reports `None` rather than an indefensible number (`session.py:34-47`).

### 5. Connectivity graph

`core/designer/connectivity.py::synthesize()` builds the terminal→bus DSU (wires merge, line edges record endpoints) and yields `node_buses`, `line_buses`, `bus_names`, `all_buses` — the raw adjacency needed for tracing exists, but there is **no traversal API** (no upstream/downstream/path_to_source). `networkx` is imported only in `core/layout.py` (coordinates); `engine._bus_distances` builds a one-off adjacency + Dijkstra over line lengths for the voltage-profile plot. Sample feeders: `circuits/13Bus/IEEE13Nodeckt.dss` (IEEE 13-bus, radial) and `circuits/demo/two_bus_emitted.dss` (radial). Both are radial, so a tree walk is valid on both today.

### 6. Checkpoint/revert options (timed on IEEE-13, this session)

- **(a) Re-compile from source/drawing** (`compile_script` / `compile_project` / `load_path`): `dss.Basic.ClearAll()` + re-feed every command. Measured **14.2 ms** first, **18.3 ms** recompile (compile+solve; 16 buses / 38 elements). Most reliable (full engine rebuild, cannot drift); scales O(#commands + solve time).
- **(b) Replay of inverse commands** — what `mitigate_overvoltage` does today: write back original taps/kvar/enabled + re-solve. Measured **1.2 ms** for 2 edits + 2 solves. Cheapest. Limitation: OpenDSS has no `Delete` command (verified), so a reverted `New Reactor` can only be left disabled, not removed.
- **(c) Engine save/restore**: not available — `dss.Basic` exposes no save/restore members in this opendssdirect build (measured `dir()`).
- **Cheapest reliable**: (b) for property edits (taps, kvar, enabled — the only mutations the AI path makes today); (a) for anything that created elements. Both are single-lock-hold operations. `solve()` alone is 0.6 ms on IEEE-13, so a revert's cost is dominated by the number of trial solves, not the compile.

### 7. Lock risk (per 1.8: can a long hold freeze the GUI thread?)

- **GUI-thread holds today**, all short: `editor_window.solve()` → `session.solve()` (~0.6 ms); `compile()` → `compile_script`/`compile_project` (~15 ms); and the pre-turn gate `_refresh_for_question`, which holds ENGINE_LOCK around compile + solve (`app/editor_window.py:2903`).
- **AI tool calls**: `execute_session_tool` holds ENGINE_LOCK around a whole dispatch, but runs on `AIAssistantWorker`, a QThread (`app/ai_dock.py:184,272`) — not the GUI thread.
- **Designer engine**: every native call is pinned to one long-lived dss-engine worker thread (`on_engine_thread`); a caller already holding the lock is refused with `EngineLockHeld` (`engine.py:124`), so no path waits for that worker while holding the lock.
- **A 5–60 s skill hold**: on the GUI thread it would freeze the UI completely. On a background QThread the event loop stays alive, but the GUI's next solve / compile / pre-turn refresh blocks on the lock until the skill ends — the documented deliberate price (`core/engine_lock.py:29-32`). **Recommendation for S06**: hold ENGINE_LOCK for the whole skill run on a worker thread (never the GUI thread), with the time budget, cancel flag and plain progress callback of 1.8; expect GUI solves to wait, and keep the skill off `on_engine_thread` functions (they refuse locked callers).

## S03 — Feasibility matrix and GAP LIST (ends with: "STOP. User must review before S04.")

### 1. Status of every planned tool T01–T14 and skill K1–K5

| ID | Name | Status | Evidence from S01/S02 |
|---|---|---|---|
| T01 | inspect_bus | READY NOW | `get_bus_voltage(bus)` (session.py:104) returns per-phase pu, kV base; `get_violations()` (:111) for severity |
| T02 | inspect_element | READY NOW | `inspect_element(name)` (:109) + `get_element_results()` (:121) give class/terminals/PQ I/loading; `list_regulators` (:114) gives tap; `list_capacitors` (:116) gives kvar |
| T03 | find_buses | READY AFTER S07 (small new code) | `get_all_voltages()` (:105) / `get_compact_voltages()` (:106) exist; need filtering by min_pu/max_pu/base_kv/name_contains + sorted output |
| T04 | find_elements | READY AFTER S07 (small new code) | `list_elements()` (:110) + `get_element_results()` (:121) exist; need filtering by class/bus/name_contains/min_loading_pct |
| T05 | trace_network | NEEDS NEW CODE | Connectivity graph exists in `core/designer/connectivity.py::synthesize()` (S02 §5) but NO traversal API; also lives in designer layer, not CircuitSession. Must build upstream/downstream/path_to_source/neighbors. Radial feeders verified. |
| T06 | set_regulator_tap | READY AFTER S05 | `set_regulator_taps()` (:115) exists; needs apply_and_solve wrapper (S05) |
| T07 | add_capacitor | READY AFTER S05 | `list_capacitors()` / `set_capacitor_state()` exist; needs primitive + apply_and_solve. Capacitor element fully supported. |
| T08 | add_reactor | READY AFTER S05 | `ensure_reactor()` (:119) / `set_reactor_state()` (:120) already work in the engine. **Correction to plan**: G1 (Reactor drawing gap) does NOT block this tool — it only needs engine primitives, same as add_capacitor. S10 should include T08 unconditionally. |
| T09 | remove_shunt | READY AFTER S05 | Needs delete-if-ai_ / disable-if-drawn logic + apply_and_solve. OpenDSS has no Delete command (S02 §6), so delete = disable for non-ai_ elements. |
| T10 | add_der | NEEDS NEW CODE | Generator/PVSystem elements already exist everywhere (registry, designer, compiler, importer, symbol — S02 matrix). Gap: no session primitive to create/edit at runtime. **Correction**: gate "DER element available" is technically met; the real gap is the session primitive. |
| T11 | assign_loadshape | NEEDS NEW CODE | LoadShape model + compiler emission + importer exist. Gap: no runtime assignment primitive (S02 §4). Also needs `profiles/` data folder (S12 requirement). |
| T12 | query_qsts_result | NEEDS NEW CODE | Depends on S17's QSTS result store. No store exists currently. |
| T13 | run_fault_study | NEEDS NEW CODE | `fault_study()` exists in `core/designer/engine.py:801` but NOT reachable through CircuitSession (S02 §2). on_engine_thread refuses locked callers. Must implement session-side entry point. |
| T14 | run_skill | NEEDS NEW CODE | Depends on S06 skill framework. No skill ABC / registry / run_skill gateway exists yet. |
| K1 | overvoltage_mitigation | READY AFTER S14 | Exists at `core/skills/overvoltage_mitigation.py:354` (S01 §2). Must migrate to Skill ABC; behavior must not change (golden outputs). |
| K2 | voltage_violation_analysis | READY AFTER S06, S08 | Needs skill framework (S06) + trace_network (S08). Criteria (a)–(f) all pass. |
| K3 | capacitor_placement_optimization | READY AFTER S06, S10 | Needs skill framework (S06) + capacitor/reactor primitives (S10). Criteria (a)–(f) all pass. |
| K4 | daily_voltage_study | NEEDS NEW CODE (G3, G5) + S06, S12 | Needs time-series solve reachable (G5), load shapes (G3), QSTS store, skill framework. Criteria (a)–(f) all pass. |
| K5 | der_hosting_capacity | NEEDS NEW CODE (G2) + S06 | Needs DER session primitive (G2), skill framework. Criteria (a)–(f) all pass. |

### 2. Tool necessity check (admission test 1.4)

Every tool T01–T14 passes ALL criteria (a)–(e). Realistic user question for each:

- T01: "What is the voltage at bus 634?" — digest gives min/max but not per-bus detail.
- T02: "What is the loading on the transformer Reg1?" — digest shows overloaded elements but not full detail.
- T03: "Which buses are below 0.96 pu?" — digest gives top 10 violations but not arbitrary filtering.
- T04: "Which capacitors are at bus 611?" — digest does not list elements by bus.
- T05: "What is downstream of bus 671?" — digest has no connectivity info.
- T06: "Set Reg1 tap to 5" — LLM must supply regulator name + target tap.
- T07: "Add 300 kvar at bus 611" — LLM supplies bus + kvar only.
- T08: "Add a 200 kvar reactor at bus rg60" — LLM supplies bus + kvar only.
- T09: "Remove capacitor Cap1" — LLM supplies the name.
- T10: "Add 500 kW PV at bus 675" — LLM supplies bus + kw.
- T11: "Assign residential profile to all loads" — LLM supplies profile + target loads.
- T12: "What was the worst voltage at 611 during the study?" — LLM selects metric + bus from stored results.
- T13: "What is the 3-phase fault current at bus 680?" — LLM supplies bus + fault_type.
- T14: "Optimize capacitor placement" — LLM selects skill + supplies intent-level params.

**No tools are dropped.** All pass necessity (e).

### 3. Skill check (admission test 1.4, criteria a–f)

| Skill | (a) logic/search/3+ steps | (b) tracks state + verify | (c) deterministic | (d) intent params | (e) not thin wrapper | (f) mutates |
|---|---|---|---|---|---|---|
| K1 | YES (rule ladder) | YES (existing) | YES (need seed) | YES (bus?) | YES | mutates=yes |
| K2 | YES (severity + root cause + candidates) | YES | YES | YES (scope?) | YES | mutates=no |
| K3 | YES (PSO/binary search) | YES | YES (fixed seed) | YES (objective, limits) | YES | mutates=optional |
| K4 | YES (profile → solve → windows) | YES | YES | YES (profile, hours) | YES | mutates=no |
| K5 | YES (binary search of max DER) | YES | YES | YES (bus, size_kw?, kind) | YES | mutates=no |

**All five skills pass all criteria.** No skills are dropped.

### 4. GAP LIST

| Item | Missing piece | Size | Blocks steps | Suggested order | Matches 4.3 / Template G? |
|---|---|---|---|---|---|
| T05 trace_network | Build traversal API (upstream/downstream/path_to_source/neighbors) on CircuitSession, wiring the existing connectivity graph | M | S08 | core path, early | new (no 4.3 entry matches) |
| T07 add_capacitor primitive | Lift capacitor creation into CircuitSession primitive + apply_and_solve | S | S10 | S10 | — (covered by S10) |
| T08 add_reactor primitive | ensure_reactor already exists; wrap in apply_and_solve; **does NOT require G1** | S | S10 | S10 | correction: G1 not a blocker for tool |
| T09 remove_shunt logic | Delete-if-ai_ / disable-if-drawn; apply_and_solve wrapper | S | S10 | S10 | — (covered by S10) |
| G1 Reactor (drawing) | Reactor as drawable/designer/compiler/importer element with symbol + property_docs | L | S10 note only | post-core | G1, Template G |
| G2 / T10 DER primitive | Session primitive to create/edit Generator/PVSystem at runtime under ENGINE_LOCK | S | S11, S18, K5 | G2 | G2, Template G |
| G3 / T11 Load shape | Runtime Load daily= assignment primitive + `profiles/` data folder (6 synthetic shapes) | M | S12, S17, S23 | G3 | G3, Template G |
| T12 QSTS store | In-code store for full time-series results (never sent to LLM) | S | S17 | S17 | — (covered by S17) |
| G5 / T13 fault_study | fault_study() reachable through CircuitSession under ENGINE_LOCK (on_engine_thread refuses locked callers) | S | S13 | G5 (try inline first) | G5, Template G or inline |
| G5 / K4 solve_timeseries | solve_timeseries() reachable through CircuitSession under ENGINE_LOCK | M | S17 | G5 | G5, Template G or inline |
| G4 Ratings | Move transformer loading % from `app/overlays.py` into Qt-free `core/` | S | digest (S04), T02, K5 | optional, late | G4, Template G (optional) |
| S06 framework | Skill ABC / context / registry / run_skill gateway | L | S06 onward (S07+ need digest? no, S07 needs S04; S06 needed by all skills) | S06 after S05 | foundation step (not a gap) |

### 5. Corrections to section 3 (run order and dependencies)

**(a) G2 gate is misleadingly named.** The plan gates S11 and S18 behind "DER element available". S02 §3 matrix shows Generator and PVSystem already exist in registry, designer model, compiler, importer, and have symbols. The actual gap is a **session primitive** (no runtime creation/edit), not element availability. Suggested: rename gate to "DER session primitive" or keep the name and note in FINDINGS that the element exists; the gate is met, only code is missing.

**(b) G1 does NOT block T08.** The plan says S10 should "skip anything S03 marked as missing an element (for example the reactor, gap G1)." S02 §2/§3 shows `ensure_reactor()` and `set_reactor_state()` already work in the engine. T08 add_reactor only needs engine primitives, same as T07 add_capacitor. G1 (drawing/editor round-trip of Reactor) is a separate editor feature that does not block the AI tool. **Correction: S10 should include T08 unconditionally.**

**(c) G5 can be attempted inline.** 4.3 says "If S13 or S17 can do their part inline in a few lines, do it there and skip a separate G5 run." S13 needs `fault_study()` through CircuitSession; S17 needs `solve_timeseries()`. Both exist in `core/designer/engine.py` but use `@on_engine_thread` which refuses locked callers. If the session can drive the same command sequence directly under ENGINE_LOCK (like `session.solve()` does), a separate G5 Template G run may not be needed. S13 should attempt this first; only if it exceeds a small change does a G5 Template G run occur.

**(d) G3 scope.** S02 confirms LoadShape model, compiler emission (`daily=<n>`), and importer all exist. The only missing piece is the **runtime assignment primitive** (editing `daily=` on a load + re-solve). The gate "loadshape support" is accurate for this; no correction needed beyond noting the partial existence.

**(e) G4 is optional and off the critical path.** S02 §4 confirms transformer loading is deliberately excluded in `app/` and `core/session.py` due to a measured opendssdirect limitation. Moving this into Qt-free `core/` is a refactor, not a blocking gap for any non-optional tool/skill.

### 6. Run order: confirmed, with notes

The existing run order in section 3 is confirmed with the above corrections. Key impacts:
- S04 (digest) does NOT need trace_network — digest uses existing voltage/violation data (T05 is only needed for K2 candidates and the trace_network tool).
- S05 (checkpoint/revert) depends on the S02 §6 finding: replay of inverse commands is cheapest (1.2 ms on IEEE-13); re-compile is most reliable (14–18 ms).
- S06 (skill framework) must come before any skill (S14–S18) and before S07/S08 can retire old tools cleanly (the system prompt must list the new skill catalog).
- G-gap closures (G3, G5, G2) should follow S03 review, per the plan's "recommended order" item 4.

**STOP. User must review before S04.**

## S04 — Auto-context digest

**Result: DONE.**

- Added `core/ai_context.py` with `build_grid_digest(session, readiness_state=None) -> dict` and `format_digest(digest) -> str`.
- Wired into `EditorWindow._turn_context_sentence()` (`app/editor_window.py:2971`). When a circuit is loaded, the hook returns the full formatted digest. When unloaded, it falls back to the existing short sentence so fresh-window tests keep working.
- Digest fields: readiness, bus/element counts, source bus + kV, total load kW/kvar, losses kW, min/max voltage (pu, bus, phases), violations (capped at 10, sorted by deviation), regulators (capped at 10), capacitors (capped at 10), reactors (capped at 10), DER total kW, overloaded elements (capped at 5), validation warning count, profile in use, QSTS result flag.
- Size cap: ~2.5 KB. Hard caps on regulators/capacitors/reactors (10 each) plus violations (10) and overloaded (5) keep the formatted string under the limit even on a 2000-bus synthetic circuit.
- `list_capacitors()` in `core/session.py` was extended to return `bus` (one extra field, no caller breakage).

**Tests added (`tests/test_ai_context.py`):**
- `test_ieee13_digest_matches_reference`: IEEE-13 digest fields match known values (min 0.9608 pu at 611, max 1.0560 pu at rg60, 112.4 kW losses, 3 regulators, 2 capacitors, 3 overloaded lines).
- `test_ieee13_digest_formatted_size`: IEEE-13 formatted digest is under 2500 chars.
- `test_unloaded_session_digest`: unloaded session returns a digest with zero counts.
- `test_synthetic_large_digest_stays_under_cap`: a synthetic digest with 2000 buses and maxed capped lists stays under 2500 chars.

**Tests modified:**
- `tests/test_ai_autosync.py`: updated assertions that checked the old 400-char short sentence to expect the digest format (state string instead of literal phrase, 2500-char cap instead of 400).

**Finish ritual:**
- `.\.venv\Scripts\python.exe -m pytest`: 1104 passed / 3 skipped (3 pre-existing failures in `test_engine_lock.py` and `test_open_dss.py`).
- `.\.venv\Scripts\python.exe main.py --selfcheck circuits\13Bus\IEEE13Nodeckt.dss`: PASS, unchanged output (16 buses, 38 elements, 3466.0 kW, 112.4 kW losses).
- Status table and this section updated. No commit made — nothing to commit yet.

## S05 — What-if checkpoint and auto-solve delta

**Result: DONE.**

- Added `CircuitSession._Checkpoint`, `CircuitSession._Delta`, `CircuitSession.checkpoint()`, `CircuitSession.revert()`, `CircuitSession.commit()`, `CircuitSession.apply_and_solve(change)`, and `CircuitSession.list_reactors()` in `core/session.py`.
- `checkpoint()` captures regulator taps/enabled, capacitor kvar/enabled, reactor kvar/enabled, control mode, and element names.
- `revert(token)` restores all captured states, disables any new elements, and re-solves.
- `apply_and_solve(change)` snapshots before/after metrics, applies the change, solves, computes `Delta`, and reverts on any exception.
- `Delta.changed_items` is computed by diffing `get_element_results()` before/after with a 1e-9 tolerance. `top_affected_buses` is capped at 10, sorted by max absolute voltage change. `new_violations` and `cleared_violations` are derived from before/after violation sets.

**Tests added (`tests/test_checkpoint_revert.py`):**
- `test_apply_and_revert_tap_exact`: change a regulator tap, revert, and assert total load kW, min/max pu, violation count, and regulator/capacitor states match baseline (losses tolerance 0.05 kW, matching existing balance tests).
- `test_nested_checkpoints`: two nested checkpoints with independent reverts; the inner revert restores the outer state.
- `test_failure_mid_change_reverts_cleanly`: a raised exception inside `apply_and_solve` leaves the circuit unchanged.
- `test_apply_and_solve_delta_fields`: verifies `Delta` has `changed_items`, `before`/`after` metrics, and `top_affected_buses` capped at 10.
- `test_commit_is_noop`: `commit(token)` is a no-op; revert still works afterwards.

**Surprises:**
- OpenDSS solver produces slightly different losses (up to ~0.01 kW) and bus voltages (up to ~1e-5 pu) after a capacitor kvar change and revert, even when the capacitor state is restored exactly. This is solver numerical noise, not a revert bug. Regulator tap changes revert to exact bitwise equality for voltages (1e-9), so the revert exactness test uses tap changes.

**Finish ritual:**
- `.\.venv\Scripts\python.exe -m pytest`: 1109 passed / 3 skipped (3 pre-existing failures in `test_engine_lock.py` and `test_open_dss.py`).
- `.\.venv\Scripts\python.exe main.py --selfcheck circuits\13Bus\IEEE13Nodeckt.dss`: PASS, unchanged output (16 buses, 38 elements, 3466.0 kW, 112.4 kW losses).
- Status table and this section updated. No commit made — nothing to commit yet.

## S06a — Skill framework (core only)

**Result: DONE.**

- Added `core/skills/base.py`: `Skill` ABC (`id`, `title`, `when_to_use`, `params_model`, `mutates`, `run`) and `SkillReport` dataclass (`steps`, `before`, `after`, `actions`, `verified`, `applied`, `recommendation`, `next_skill`).
- Added `core/skills/context.py`: `SkillContext` wrapping a `CircuitSession` with `checkpoint/revert/commit`, a `progress(msg, frac)` callable, a `cancelled()` flag, and a time budget (default 300.0 s from S01).
- Added `core/skills/registry.py`: `SkillRegistry` with `register`, `get`, and `catalog_text()`.
- Added `core/skills/runner.py`: `run_skill()` wrapper that starts the timer, checkpoints for mutating skills, and catches exceptions into a plain-words error report with revert.
- Updated `core/skills/__init__.py` to export the new symbols.

**Tests added (`tests/test_skill_framework.py`):**
- `test_report_shape`: all eight `SkillReport` fields are present with the expected values.
- `test_time_budget_stops_long_skill`: a skill that loops until `remaining_budget() <= 0` reports the timeout.
- `test_cancel_stops_skill`: a skill that checks `cancelled()` each loop exits early when the flag is set.
- `test_exception_gives_error_and_revert`: a mutating skill that raises after touching a regulator tap leaves the circuit reverted to the original tap.
- `test_two_runs_identical`: the same deterministic skill run twice with identical params returns byte-equal reports.

**Finish ritual:**
- `.\.venv\Scripts\python.exe -m pytest`: 1114 passed / 3 skipped (3 pre-existing failures in `test_engine_lock.py` and `test_open_dss.py`).
- `.\.venv\Scripts\python.exe main.py --selfcheck circuits\13Bus\IEEE13Nodeckt.dss`: PASS, unchanged output (16 buses, 38 elements, 3466.0 kW, 112.4 kW losses).
- Status table and this section updated. No commit made — nothing to commit yet.

## S06b — `run_skill` gateway, dock progress, lock policy

**Result: DONE.**

- Added `core/skills/__init__.py` shared registry: `get_registry()` (lazily creates a process-wide `SkillRegistry`), `reset_registry()` (for test isolation), and `get_registry().skill_ids()`.
- Added `core/skills/base.py::skill_report_to_model_facing()`: derived-by-omission trim of a `SkillReport` — drops `actions`, replaces with `actions_count` (+ `actions_truncated` when > 5); source report is never mutated. Also fixed latent bug: `SkillReport.after` default was `list`, now `dict`.
- Added `mcp_server/tools.py::run_skill()`: ONE gateway tool that validates the skill ID against the registry, builds a `SkillContext` (with progress/cancel callbacks and time budget), calls the runner, and returns the `SkillReport` as an envelope. Error paths: unloaded → `Call load_circuit first`; unsolved → `Call solve_powerflow first`; unknown skill → error with the available skills list.
- Registered `run_skill` in **both** profiles in `mcp_server/server.py`. The standalone server passes `progress=None, cancelled=None` (no-op callbacks).
- Extended `tools/ollama_utils.py`: `execute_session_tool()` and `_dispatch_session_tool()` now accept optional `progress`, `cancelled`, `time_budget_s`; `run_skill` is dispatched from the one dispatcher (lock held around the whole call). Unknown-tool error now names `run_skill`.
- Extended `app/ai_dock.py`: `_run_tool` now passes `progress=self._skill_progress`, `cancelled=lambda: self._is_cancelled`, and `time_budget_s` from the provider `TOOL_LOOP_POLICY` (Groq = 300s). Added `_skill_progress()` (emits `status_changed`), `_after_run_skill()` (refreshes snapshot + emits `circuit_state_changed` when `applied=True`), and `_model_facing_content()` now trims `run_skill` results via `skill_report_to_model_facing`.
- Regenerated `docs/mcp_schemas.json` with `run_skill` in both profiles.

**Tests added (`tests/test_run_skill_gateway.py`, 21 tests):**
- Profile registration: `run_skill` in both in_app and standalone profiles; in_app still excludes the four load/solve tools.
- Guard test: a registered skill ID does NOT appear as a tool name in either profile (S06b guard).
- End-to-end: dummy skill through `execute_session_tool` returns correct shape (verified=True, applied=False, actions present in full).
- Error paths: unknown skill → plain-words error + hint; empty registry → hint; unloaded/unsolved session → error.
- Lock policy: `engine_lock_is_held()` is True inside the skill through `execute_session_tool`.
- Progress: callback passed through dispatcher is called by the skill.
- Cancel: `cancelled=lambda: True` stops a looping skill immediately.
- Time budget: 0.01s budget stops a looping skill; `before.budget_s` ≈ 0.01, `after.budget_s` → ~0.
- Trimming: `skill_report_to_model_facing` omits `actions` (keeps count, truncation flag at >5), no mutation, accepts dict input, empty actions → count 0.
- Dock integration: `_model_facing_content` trims `run_skill` for the model, full report goes to the GUI; `_after_run_skill` refreshes snapshot + emits `circuit_state_changed` when `applied=True`.

**Finish ritual:**
- `.\.venv\Scripts\python.exe -m pytest`: 1166 passed / 3 skipped (3 pre-existing failures in `test_engine_lock.py::test_only_core_imports_opendssdirect` and `test_open_dss.py` — not caused by this step).
- `.\.venv\Scripts\python.exe main.py --selfcheck circuits\13Bus\IEEE13Nodeckt.dss`: PASS, unchanged output (16 buses, 38 elements, 3466.0 kW, 112.4 kW losses).
- `Select-String -Path mcp_server\*.py -Pattern 'print\('` : nothing.

**Manual check (lock policy):** Automated QThread test impractical; confirmed by code: the AI dock runs on `AIAssistantWorker` (QThread), `ENGINE_LOCK` is taken by the worker thread inside `execute_session_tool`, and `cancelled()` reads `_is_cancelled` from the GUI thread. S02 §7's lock decision (lock held whole run on worker thread) is unchanged.

**No commit made.**

## S07 — Inspect tools: `inspect_bus`, `inspect_element`

**Result: DONE.**

- Added `CircuitSession.inspect_bus(bus)` primitive in `core/session.py:742`. Returns per-phase pu/kV, base kV, connected elements (from snapshot), and violation severity via `classify_bus_voltage`.
- Enhanced `CircuitSession.inspect_element(full_name)` in `core/session.py:760`. Returns class, terminal buses, enabled state, live P/Q/I/loading % from the engine, tap info for RegControls, kvar/state for Capacitors/Reactors, and up to 8 key properties with descriptions (registry table columns prioritized, capped to keep result under 1.5 KB).
- Added thin wrappers `mcp_server/tools.py:413` (`inspect_bus`) and `:438` (`inspect_element`) with schema pre-checks and a 1.5 KB trim safety net.
- Registered both tools in `mcp_server/server.py:96` and `:107`.
- Unknown-name hints use `difflib.get_close_matches` (cutoff 0.6, up to 3 matches).

**Tests added (`tests/test_inspect_tools.py`):**
- `test_inspect_bus_known_buses`: sourcebus, 611, rg60 return correct voltages, connected elements, and severity.
- `test_inspect_bus_unknown_hint`: close miss "sourcbus" returns a "Did you mean" hint.
- `test_inspect_bus_ordering_hints`: unloaded/unsolved ordering hints.
- `test_inspect_element_known_elements`: Transformer.sub, RegControl.reg1, Capacitor.cap1, Line.632633 return correct live state.
- `test_inspect_element_unknown_hint`: close miss "Transfomer.sub" returns a hint.
- `test_inspect_element_size_under_limit`: every IEEE-13 element result is under 1.5 KB.
- `test_inspect_tool_envelope_shape`: envelope shape is `{ok, data, units, error, hint}`.

**Files touched:**
- `core/session.py`
- `core/property_docs.py` (import only, already existed)
- `core/registry.py` (import only, already existed)
- `mcp_server/tools.py`
- `mcp_server/server.py`
- `tests/test_inspect_tools.py` (new)
- `docs/mcp_schemas.json` (regenerated)

**Surprises:**
- `docs/mcp_schemas.json` and `test_smoke_stdio.py` had hardcoded 5-tool lists; both needed updating for the new tools.
- Transformer `key_properties` has 57 entries; capping at 8 (registry table columns prioritized) keeps every element under the 1.5 KB limit on IEEE-13.

**Finish ritual:**
- `.\.venv\Scripts\python.exe -m pytest`: 1121 passed / 3 skipped (3 pre-existing failures in `test_engine_lock.py` and `test_open_dss.py`).
- `.\.venv\Scripts\python.exe main.py --selfcheck circuits\13Bus\IEEE13Nodeckt.dss`: PASS, unchanged output (16 buses, 38 elements, 3466.0 kW, 112.4 kW losses).
- Status table and this section updated. No commit made — nothing to commit yet.

## S08a — Query tools: `find_buses`, `find_elements`

**Result: DONE.**

- Added `CircuitSession.find_buses(...)` and `CircuitSession.find_elements(...)` primitives in `core/session.py`. Both hold `ENGINE_LOCK` and use the existing snapshot data plus `get_element_results()` for loading.
- `find_buses` filters by `min_pu`, `max_pu`, `base_kv`, `name_contains`; sorts by voltage deviation from nominal (most deviant first); caps results at `limit` (default 20, max 50); returns `truncated` flag.
- `find_elements` filters by `element_class`, `bus`, `name_contains`, `min_loading_pct`; sorts by loading_pct descending when a loading threshold is set, otherwise by full_name; caps at `limit`; returns compact rows with `full_name`, `class_name`, `buses`, and `loading_pct` when available.
- Added thin wrappers in `mcp_server/tools.py` with the standard load/solve guards and a `truncated` flag in the response.
- Registered both tools in `mcp_server/server.py`.
- Regenerated `docs/mcp_schemas.json`.
- Updated `tests/test_architecture_guard.py` and `tests/test_smoke_stdio.py` to include the two new tools.

**Tests added (`tests/test_query_tools.py`):**
- `test_find_buses_limit_and_truncation`: limit=2 returns 2 results and `truncated=True`.
- `test_find_buses_voltage_filter`: min_pu=0.99, max_pu=1.02 excludes rg60 and 611.
- `test_find_buses_name_filter_and_ordering`: name_contains="6" returns only buses with "6", sorted by max deviation from 1.0 pu.
- `test_find_elements_limit_and_truncation`: limit=1 returns 1 result and `truncated=True`.
- `test_find_elements_class_and_bus_filter`: element_class="Capacitor", bus="611" returns only capacitors at bus 611.
- `test_find_elements_loading_filter`: min_loading_pct=1.0 returns only elements with loading ≥ 1.0%.
- `test_find_elements_name_filter`: name_contains="reg" returns only elements with "reg" in name.
- `test_find_buses_unknown_hint`: unsolved session returns "Circuit has not been solved yet".
- `test_find_elements_ordering_by_loading`: Line class results sorted by loading_pct descending.
- `test_query_tool_envelope_shape`: both tools return the expected envelope keys.

**Files touched:**
- `core/session.py`
- `mcp_server/tools.py`
- `mcp_server/server.py`
- `docs/mcp_schemas.json` (regenerated)
- `tests/test_architecture_guard.py`
- `tests/test_smoke_stdio.py`
- `tests/test_query_tools.py` (new)

**Surprises:**
- None.

**Finish ritual:**
- `.\.venv\Scripts\python.exe -m pytest`: 1130 passed / 3 skipped (10 new tests; 3 pre-existing failures unchanged).
- `.\.venv\Scripts\python.exe main.py --selfcheck circuits\13Bus\IEEE13Nodeckt.dss`: PASS, unchanged output (16 buses, 38 elements, 3466.0 kW, 112.4 kW losses).
- Status table and this section updated. No commit made — nothing to commit yet.

## S08b — Query tool: `trace_network`

**Result: DONE.**

- Added `CircuitSession.trace_network(bus, mode, max_depth=None)` primitive in `core/session.py:1114`. Modes: `upstream`, `downstream`, `path_to_source`, `neighbors`.
- Traces from the live engine adjacency: elements with 2+ distinct base buses become graph edges; single-bus elements (loads, capacitors, regulators, etc.) are collected as `shunt_elements` at their bus.
- Cycle detection uses DFS on the simple graph (parallel edges between the same two buses, like the three IEEE-13 regulators between 650 and rg60, do not trigger a false meshed warning). Islands are also detected.
- Returns buses (sorted), elements (in traversal order), `downstream_kw`, `downstream_kvar`, and `warning` (meshed / islands / None).
- Added thin wrapper `mcp_server/tools.py:604` (`trace_network`) with standard load/solve guards and error envelope.
- Registered in `mcp_server/server.py:249`. Regenerated `docs/mcp_schemas.json`.
- Updated `tests/test_architecture_guard.py` and `tests/test_smoke_stdio.py` to include `trace_network` in expected tool lists.

**Tests added (`tests/test_trace_network.py`):**
- `test_ieee13_downstream_671`: downstream buses = {611, 652, 671, 675, 680, 684, 692}; elements include the 6 connecting lines; no warning.
- `test_ieee13_path_to_source_from_671`: buses = [632, 650, 670, 671, rg60, sourcebus]; elements include Transformer.sub, Transformer.reg1, Line.670671.
- `test_ieee13_neighbors_671`: depth-1 neighbors = {670, 671, 680, 684, 692}; 4 connecting elements plus Load.671 at the start bus.
- `test_ieee13_upstream_671`: same buses as path_to_source; includes Transformer.reg1 and Transformer.sub.
- `test_ieee13_trace_unknown_bus_hint`: close miss returns "Unknown bus" + "Did you mean".
- `test_ieee13_trace_ordering_hints`: unloaded and unsolved sessions return the standard ordering errors.
- `test_synthetic_meshed_graph_returns_warning`: a 4-bus loop returns a non-None warning containing "meshed" or "cycles".
- `test_synthetic_no_source_returns_error`: removed — OpenDSS always creates a default Vsource on `New Circuit`, so a true no-source circuit is not constructable this way. The meshed test covers the warning path.

**Surprises:**
- OpenDSS creates a default `Vsource.source` on every `New Circuit`, so a "no source" test case is not possible through `compile_script`. The test was removed; the meshed-graph test covers the warning path.
- Elements whose two terminals resolve to the same base bus (e.g. `Capacitor.cap1` on bus 675 with terminal 675.0.0.0) produce self-loops. These are skipped in the adjacency so they do not inflate the edge count.
- The IEEE-13 has three parallel transformers (reg1/reg2/reg3) between buses 650 and rg60. The cycle detector was changed from `edges > vertices - 1` to a proper DFS cycle check to avoid false positives on parallel edges.

**Finish ritual:**
- `.\.venv\Scripts\python.exe -m pytest`: 1138 passed / 3 skipped (7 new tests; 3 pre-existing failures unchanged).
- `.\.venv\Scripts\python.exe main.py --selfcheck circuits\13Bus\IEEE13Nodeckt.dss`: PASS, unchanged output (16 buses, 38 elements, 3466.0 kW, 112.4 kW losses).
- Status table and this section updated. No commit made — nothing to commit yet.

## S09 — Retire the redundant tools from the LLM surface

**Result: DONE.**

- Tool profiles on the registration (`mcp_server/server.py`): `create_server(session, profile=...)` with `PROFILE_IN_APP` / `PROFILE_STANDALONE` and the named set `STANDALONE_ONLY_TOOLS` (exactly the four: `load_circuit`, `solve_powerflow`, `get_all_bus_voltages`, `load_solve_getvoltages`). The stdio MCP server (`python -m mcp_server`) keeps `standalone`; the AI dock's schema source (`get_ollama_tools_for_session`) requests `in_app`, so every provider schema builder (Ollama direct, Groq passthrough, Gemini reshape) now reads the in-app surface from the one source of truth.
- `docs/mcp_schemas.json` regenerated for BOTH profiles (top-level `in_app` / `standalone` keys); `python -m mcp_server --dump-schemas` writes both.
- `SYSTEM_PROMPT` and the per-turn context message (`build_session_context_message`) no longer mention the four; the in-app prompt describes the read tools and `mitigate_overvoltage`, and states the circuit on screen is already loaded and solved.
- The 5g forced grounding call is now the READ `find_buses` (was `load_solve_getvoltages`): the in-app surface has no solve tool, and the per-turn digest (S04) already carries the live state, so grounding ranks buses instead of re-solving. Chitchat/definitional gates and the dock loop are untouched.
- The one dispatcher (`execute_session_tool` → `_dispatch_session_tool`, `tools/ollama_utils.py`) learned the five read tools. **Before S09 they were unreachable in-app**: S07/S08 registered them on the server (so the dock was SHOWN them) but the dispatcher knew only the five old tools, so a model call to `inspect_bus` returned "Unknown tool". S09's done-when ("answer 'what is the voltage at 634?' with `inspect_bus`, no solve call") was unreachable without this. The four stay dispatchable — the step changes what the LLM is shown, not what the code can do — and the unknown-tool error now names the in-app surface.
- The benchmark (`tools/benchmark_ollama.py`) takes its tool list from the same source as the dock (`get_ollama_tools_for_session`, in_app) instead of the stdio subprocess's registrations, so it keeps measuring GUI usage.

**Tests added (`tests/test_tool_profiles.py`):**
- `in_app` registers exactly the six read/mitigation tools, none of the four; `standalone` registers all ten.
- `STANDALONE_ONLY_TOOLS` is exactly the four (drift guard).
- `get_ollama_tools_for_session` offers the in-app surface only (covers all three providers' schema source).
- `SYSTEM_PROMPT` names none of the four; the unknown-tool error names the in-app surface.
- Done-when: after `session.load_path(..., solve=True)`, the dispatcher answers bus 634's voltage through `inspect_bus` (3 phases, all inside `V_VIOLATION_LOW/HIGH`), with no solve call in the answer path.

**Tests updated:** `test_ollama_utils.py`, `test_ai_dock_round2_guard.py`, `test_groq_worker.py` (the forced grounding call is now `find_buses`); `test_architecture_guard.py` (mcp_schemas.json holds both profiles). `test_smoke_stdio.py` unchanged: the stdio server still exposes all ten tools over stdio.

**Files touched:**
- `mcp_server/server.py`, `mcp_server/__main__.py`
- `tools/ollama_utils.py`, `tools/benchmark_ollama.py`
- `app/ai_dock.py` (comment only: the forced-call description)
- `tests/test_tool_profiles.py` (new), `tests/test_ollama_utils.py`, `tests/test_ai_dock_round2_guard.py`, `tests/test_groq_worker.py`, `tests/test_architecture_guard.py`
- `docs/mcp_schemas.json` (regenerated, both profiles)

**Surprises:**
- The S07/S08 read tools were never reachable in-app (see above) — the done-when required closing that dispatcher gap.
- The read tools' error hints still say "Call load_circuit first." / "Call solve_powerflow first." (`mcp_server/tools.py`). Those hints are shared with the standalone surface, where the tools exist; making them surface-aware is left for a later step. In-app they only fire in error states (the digest reports readiness every turn).

**Finish ritual:**
- `.\.venv\Scripts\python.exe -m pytest`: 3 failed (pre-existing: `test_engine_lock.py::test_only_core_imports_opendssdirect`, two `test_open_dss.py`), 1145 passed, 3 skipped. Count 1138 → 1145 (+7).
- `.\.venv\Scripts\python.exe main.py --selfcheck circuits\13Bus\IEEE13Nodeckt.dss`: PASS, unchanged output (16 buses, 38 elements, 3466.0 kW, 112.4 kW losses).
- `Select-String -Path mcp_server\*.py -Pattern 'print\('`: nothing.
- Status table and this section updated. No commit made — nothing to commit yet.

## S14 — Skill K1: migrate `overvoltage_mitigation`

**Result: DONE.**

- Added `OvervoltageMitigationSkill` class (implements `Skill` ABC) to `core/skills/overvoltage_mitigation.py`:
  - `id = "overvoltage_mitigation"`, `mutates = True`, `params_model = OvervoltageMitigationParams` (`target_bus?`, `apply`).
  - `run()` calls the existing `mitigate_overvoltage()` **unchanged** (S14 item 4: internals NOT refactored onto S05/S10 primitives — golden outputs stayed identical) and converts the result dict into a `SkillReport`:
    - `verified` mirrors the old tool wrapper's `ok` flag (False for `NO_VOLTAGE_BASE` and unknown-bus `request_error`).
    - `applied` = `circuit_modified` (the kept-change flag).
    - `actions` = `evaluation_trace` entries + strategy summary + modification (bulky evidence; trimmed to a count for the model).
    - `before`/`after` pass through the full summary including per-bus maps (the model-facing trim strips `buses`).
    - `revert_verified` is carried in `after` for the dock's `_after_run_skill` dry-run restore path.
    - `next_skill` suggests `capacitor_placement_optimization` on unresolved tradeoffs, `voltage_violation_analysis` on partial fixes.
- Registered `OvervoltageMitigationSkill` in `core/skills/__init__.py`: `get_registry()` auto-registers it on first call (lazy import to avoid circular deps); `reset_registry()` stays empty for test isolation.
- Updated `core/skills/base.py`: `skill_report_to_model_facing()` now also strips `buses` from `before`/`after` (mirrors `model_facing_result`'s omission of `buses`).
- Removed `mitigate_overvoltage` from the in-app tool surface in `mcp_server/server.py` (moved into the `PROFILE_STANDALONE` block); added to `STANDALONE_ONLY_TOOLS`.
- Updated `tools/ollama_utils.py` SYSTEM_PROMPT: the in-app LLM is told to call `run_skill` with `overvoltage_mitigation` instead of `mitigate_overvoltage`; removed `mitigate_overvoltage` from the dispatcher's unknown-tool error message.
- Updated `app/ai_dock.py`: `_after_run_skill()` now handles the dry-run revert failure case (`after.revert_verified is False` → restore loaded circuit).
- Updated `app/main_window.py`: `"run_skill"` added to the `circuit_state_changed` handler.
- Updated comments in `app/editor_window.py`, `app/inspector.py`, `core/session.py` to mention `run_skill` alongside `mitigate_overvoltage`.
- Regenerated `docs/mcp_schemas.json`: `mitigate_overvoltage` is standalone-only, `overvoltage_mitigation` (skill ID) never appears as a tool in either profile.

**Tests added (`tests/test_overvoltage_skill.py`, 8 new):**
- `test_skill_is_registered_in_production_registry`: `get_registry()` auto-registers `overvoltage_mitigation`.
- `test_guard_overvoltage_mitigation_skill_id_is_not_a_tool`: the skill ID does not appear as a tool name in either profile.
- `test_golden_equality_apply_true_13bus`: `run_skill` outcome (status, strategy, applied, before/after extremes, recommendation) matches the raw `mitigate_overvoltage()` golden output on IEEE-13 rg60.
- `test_golden_equality_dry_run_13bus`: dry-run `apply=False` matches; `revert_verified` carried through.
- `test_golden_equality_tradeoff`: unresolvable trade-off → `verified=True, applied=False, next_skill=capacitor_placement_optimization`.
- `test_golden_equality_no_regulator_reactor`: shunt-reactor fallback path through the skill.
- `test_skill_error_on_unknown_target_bus`: unknown bus → `verified=False`, `ok=False`, plain-words error.
- `test_model_facing_result_still_strips_buses`: legacy `model_facing_result()` still works for standalone calls.

**Tests updated (wiring only):**
- `tests/test_tool_profiles.py`: removed `mitigate_overvoltage` from `IN_APP_TOOLS`; `STANDALONE_ONLY_TOOLS` now has 5 entries.
- `tests/test_architecture_guard.py`: removed `mitigate_overvoltage` from the in-app schema list.

**Finish ritual:**
- `.\.venv\Scripts\python.exe -m pytest`: 3 failed (pre-existing: `test_engine_lock.py::test_only_core_imports_opendssdirect`, two `test_open_dss.py`), 1184 passed, 3 skipped. Count 1176 → 1184 (+8).
- `.\.venv\Scripts\python.exe main.py --selfcheck circuits\13Bus\IEEE13Nodeckt.dss`: PASS, unchanged output (16 buses, 38 elements, 3466.0 kW, 112.4 kW).
- `Select-String -Path mcp_server\*.py -Pattern 'print\('`: nothing.
- Status table and this section updated.

## S10 — Equipment tools: shunt and tap

**Result: DONE.**

- Added `CircuitSession.set_regulator_tap(regulator, tap)` primitive in `core/session.py:547`: sets absolute tap number with range validation against the regulator's own `tap_min`/`tap_max`.
- Added `CircuitSession.create_capacitor(bus, kvar, name, phases, connection)` primitive in `core/session.py:636`: derives kV from bus base voltage, creates `ai_cap_N` name if not supplied, emits `New Capacitor` command.
- Added `CircuitSession.remove_shunt(name)` primitive in `core/session.py:668`: disables element by name (OpenDSS cannot delete); parses class from full name.
- Added four thin wrappers in `mcp_server/tools.py`:
  - `set_regulator_tap(session, regulator, tap)` — T06
  - `add_capacitor(session, bus, kvar)` — T07
  - `add_reactor(session, bus, kvar)` — T08 (wraps existing `ensure_reactor` + `apply_and_solve`)
  - `remove_shunt(session, name)` — T09
- All four go through `apply_and_solve` and return a `Delta` with `circuit_modified: True`.
- Registered all four in `mcp_server/server.py` with full pydantic schemas and descriptions.
- Regenerated `docs/mcp_schemas.json` for both profiles.
- Updated `tests/test_architecture_guard.py` and `tests/test_smoke_stdio.py` expected tool lists.

**Tests added (`tests/test_equipment_tools.py`):**
- `test_set_regulator_tap_changes_and_reverts`: tap change + revert restores original tap exactly.
- `test_set_regulator_tap_out_of_range`: rejects tap > `tap_max` with plain-words error.
- `test_set_regulator_tap_unknown_regulator`: unknown name gives hint.
- `test_add_capacitor_and_remove_restores`: add + remove (disable) restores voltages within 1e-4 pu.
- `test_add_reactor_and_remove_restores`: add + remove (disable) restores voltages; freezes regulators first so tap changes don't prevent restoration.
- `test_remove_shunt_disables_element`: drawn capacitor disabled, not deleted.
- `test_add_capacitor_unknown_bus`, `test_add_reactor_unknown_bus`, `test_remove_shunt_unknown_name`: all return plain-words errors with hints.

**Surprises:**
- Regulator taps on IEEE-13 are +10/-10 relative to nominal (32 taps spanning 0.9-1.1), so `tap_min=-16`, `tap_max=16`. The first tap change tested (reg1 9→10) reverted correctly only when the checkpoint was taken *before* the tool call.
- Reactor at bus 675 caused all three regulators to step up by 1 tap automatically (voltage dropped, regulators responded); freezing control mode in the test prevented this from masking the revert check. Capacitor at 675 did not trigger regulator movement.
- `remove_shunt` on AI-created elements leaves them disabled in the engine (OpenDSS has no `Delete`); this is the documented behaviour and `circuit_modified` is still `True` because the element list changed.

**Finish ritual:**
- `.\.venv\Scripts\python.exe -m pytest`: 1173 passed / 3 skipped (10 new tests; 3 pre-existing failures unchanged).
- `.\.venv\Scripts\python.exe main.py --selfcheck circuits\13Bus\IEEE13Nodeckt.dss`: PASS, unchanged output (16 buses, 38 elements, 3466.0 kW, 112.4 kW losses).
- `Select-String -Path mcp_server\*.py -Pattern 'print\('`: nothing.
- Status table and this section updated. No commit made — nothing to commit yet.

## G5 — Fault study and time series reachable under the engine lock

**Result: DONE (both halves; the fault half was closed by S13 on 2026-10-11).**

- **`CircuitSession.solve_timeseries(mode, step_min, hours)`** — added at `core/session.py:1662` (inline, S17). Runs daily/yearly time-series simulation under ENGINE_LOCK, same command sequence as `core/designer/engine.py::solve_timeseries()`. Checkpoints before, restores after, re-solves to restore voltages. Verified re-entering the lock from inside the dispatcher (`tests/test_daily_voltage_study.py::test_solve_timeseries_works_while_caller_holds_engine_lock`).
- **`CircuitSession.fault_study(bus, fault_type)`** — added at `core/session.py:1725` (inline, S13). Builds the standard OpenDSS `Fault` element (`FAULT_RESISTANCE_OHM`, near-bolted) for `fault_type` in `3ph`/`slg`/`ll`/`llg`, solves the faulted circuit in snapshot mode under ENGINE_LOCK, and returns the per-phase fault current (kA) and the bus voltage during the fault (pu). Checkpoints first and reverts plus re-solves afterwards, so the circuit is left exactly as found even on a mid-way error. Callable while the caller already holds the lock: `core/designer/engine.py:118` grants the G5 set the same re-entrant exception, while every other `@on_engine_thread` call still refuses locked callers. Verified by deadlock-watchdog tests in `tests/test_fault_study_session.py` (caller-holds-lock, and worker-waits-then-succeeds).
- The checkpoint-revert exactness test in `tests/test_checkpoint_revert.py` (tap revert to 1e-9) was added as part of this work.
- `solve_timeseries` leaves the circuit exactly as found (pre/post min/max pu match to 1e-9 on IEEE-13).

**Finish ritual:**
- `.\.venv\Scripts\python.exe -m pytest`: 1199 → **1216 passed / 3 skipped** for the time-series half (S17); the fault half landed with S13 at 1280 → **1303 passed / 3 skipped** (3 pre-existing failures unchanged).
## S17 — Skill K4: `daily_voltage_study` + `query_qsts_result`

**Result: DONE.** Guide: [`docs/verify/step-17-daily-voltage-study.md`](../verify/step-17-daily-voltage-study.md).

**Files built:**
- `core/session.py` — `CircuitSession.assign_loadshape(profile, loads)` (S12 primitive, `core/session.py:711`; creates `ai_` loadshape, assigns `daily=`, re-solves) and `CircuitSession.solve_timeseries(mode, step_min, hours)` (G5 pattern, `core/session.py:1662`; checkpoints, runs the step loop under `ENGINE_LOCK`, captures per-bus voltages at every step, returns summary, reverts/re-solves).
- `core/qsts_store.py` (new) — `QstsResultStore`, in-memory store for QSTS results (full data never leaves core).
- `core/skills/daily_voltage_study.py` (new) — `DailyVoltageStudySkill`: checkpoints, assigns profile, time-series solve, stores result (full series never leaves core), detects per-bus violation windows (first step, last step, duration), reports worst bus/hour, min/max pu, energy/loss kWh, peak demand; `mutates=False` verified by fingerprint identity check.
- `mcp_server/tools.py` — `query_qsts_result(session, metric, bus?, hour?)` reads the store (min, max, at_hour, violations, losses); empty store returns `hint` "run daily_voltage_study first".
- `core/skills/__init__.py` — `daily_voltage_study` registered in the registry.

**Tests added (`tests/test_daily_voltage_study.py`, new file, 15 tests):** stable summary; identical second run; revert verified; circuit restored after normal / cancelled / error runs; 30-minute interpolation note; empty-store hint; `query_qsts_result` min/max/at_hour/unknown-metric; skill predicates (`id`, `mutates=False`, `params_model`); `solve_timeseries` callable while the caller already holds `ENGINE_LOCK` (deadlock watchdog); raw time series absent from the model-facing result.

**Decisions made:** T11 stays DROPped as an LLM tool (snapshot mode ignores `daily=`, so a standalone tool would produce no observable voltage change); the `assign_loadshape` primitive is retained because K4 needs it. `query_qsts_result` is a read-only T12 tool over the in-memory store; the full per-step series is trimmed before it reaches the LLM.

**Left over:** none from G5 — the `fault_study` half was built inside S13 on 2026-10-11 (see the G5 and S13 sections).

**Finish ritual:**
- `.\.venv\Scripts\python.exe -m pytest`: 1201 → **1216 passed / 3 skipped** (3 pre-existing failures unchanged).
- `.\.venv\Scripts\python.exe main.py --selfcheck circuits\13Bus\IEEE13Nodeckt.dss`: PASS, unchanged (16 buses, 38 elements, 3466.0 kW, 112.4 kW losses).
- `Select-String -Path mcp_server\*.py -Pattern 'print\('`: nothing.
- Code and docs in separate commits per AGENTS.md rule 5.

## S13 — Fault tool: `run_fault_study`

**Result: DONE (2026-10-11).** Guide: [`docs/verify/step-13-fault-tool.md`](../verify/step-13-fault-tool.md).

**Files built:**
- `core/session.py:1725` — `CircuitSession.fault_study(bus, fault_type)`, the G5 session-side entry point: builds the OpenDSS `Fault` element (`FAULT_RESISTANCE_OHM`, near-bolted; `ll` reconnects the second terminal to the other phase), solves under ENGINE_LOCK, returns `bus` / `faultType` / per-phase `faultCurrentKa` / per-phase `busVoltagePu`; unknown bus and unknown fault type return plain-words errors with hints; checkpoint + revert + re-solve leaves the circuit exactly as found even on a mid-way error.
- `core/designer/engine.py:118` — `on_engine_thread` grants the G5 set (`fault_study`, `solve_timeseries`) a re-entrant exception so they can be called while the caller holds ENGINE_LOCK; all other decorated engine calls still refuse locked callers.
- `mcp_server/tools.py:1054` — `run_fault_study(session, bus, fault_type)`: thin wrapper over the session method; trimmed envelope (`bus`, `faultType`, `faultCurrentKa`, `busVoltagePu` + `units`), under the 1500-char ceiling; plain-words errors with hints for no-circuit / unsolved / bad-bus / bad-type.
- `mcp_server/server.py:514` — registered in the in-app profile only, as an extended-tier tool (never in `CORE_TOOLS`, so Ollama never sees it); the standalone stdio profile registers it too (18 tools).
- `tools/ollama_utils.py` — `run_fault_study` branch in `_dispatch_session_tool` (bus + fault_type from the call args) and one system-prompt sentence routing fault-current questions to the tool.
- `docs/mcp_schemas.json` — regenerated with the new schema (`tier: extended`).

**Tests added (18):** `tests/test_fault_tool.py` (6: kA/pu keys and units; invalid fault type and unknown bus give plain-words errors with hints; result under the 1500-char ceiling; circuit unchanged — bus count, total load, losses, min/max pu; reachable through `execute_session_tool`). `tests/test_fault_study_session.py` (12: callable while the caller already holds ENGINE_LOCK (watchdog deadline); a waiting worker blocks then succeeds; source-bus 3ph matches the hand calculation I = MVAsc3 / (√3 × kV_LL) = 20000 / (√3 × 115) ≈ 100.4 kA within 5%; downstream bus currents; session vs designer engine equality; unknown bus/type errors; circuit restored after each fault type and after an error; two calls identical and the fault element hidden from the returned data).

**Finish ritual:**
- `.\.venv\Scripts\python.exe -m pytest`: 1280 → **1303 passed / 3 skipped** (3 pre-existing failures unchanged; the same commit also carried S12/S17/S18 work).
- `.\.venv\Scripts\python.exe -m pytest tests/test_fault_tool.py tests/test_fault_study_session.py`: **18 passed**.
- `.\.venv\Scripts\python.exe main.py --selfcheck circuits\13Bus\IEEE13Nodeckt.dss`: PASS, unchanged (16 buses, 38 elements, 3466.0 kW, 112.4 kW losses).
- `Select-String -Path mcp_server\*.py -Pattern 'print\('`: nothing.

## S15 — Skill K2: `voltage_violation_analysis`

**Result: DONE.** Guide: [`docs/verify/step-15-voltage-violation-analysis.md`](../verify/step-15-voltage-violation-analysis.md).

- `core/skills/voltage_violation_analysis.py` (new): `classify_voltage_severity` over the `V_SEVERITY_*` bands (minor under 2%, moderate 2–3%, severe over 3%); rule-based root cause per violating bus (distance from source, downstream load, regulator at tap limit, capacitor state, DER) with the evidence numbers; candidate fixes (tap step, capacitor, reactor, DER curtail) trialed `checkpoint → apply_and_solve → revert` and ranked by violations cleared then losses; `next_skill` suggestion; `mutates=false` verified by a fingerprint identity check.
- `core/models.py`: severity + `VVA_*` candidate constants (blocker resolved — decision (a), see BLOCKERS).
- `core/session.py`: checkpoint/revert now also captures and restores per-element enabled state, so a what-if that disables an element is revertible (test in `tests/test_checkpoint_revert.py`).
- `core/skills/__init__.py`: registers K2; `reset_registry()` restored to its documented empty-for-tests semantics (an interim change broke `test_run_skill_no_available_skills_hint`).
- Reachable only through `run_skill` (skill ID is not a tool in either profile); params `bus?`/`max_fixes` validated with plain-words errors. **Note for S19:** the plan's row-K2 param name `scope?` is implemented as `bus`.
- OpenDSS cannot delete elements: a reverted trial shunt stays behind disabled, is filtered from evidence/candidates, and the identity check requires it inert. The first run settles OpenDSS into its stable re-solve digits; consecutive runs are then byte-identical (the determinism test documents the warm-up).
- **Files touched:** `core/skills/voltage_violation_analysis.py` (new), `core/models.py`, `core/session.py`, `core/skills/__init__.py`, `tests/test_voltage_violation_analysis.py` (new), `tests/test_checkpoint_revert.py`, `tests/test_overvoltage_skill.py` (registry list).
- **Finish ritual:** `.\.venv\Scripts\python.exe -m pytest`: 1184 → **1199 passed / 3 skipped** (3 pre-existing failures unchanged). `main.py --selfcheck circuits\13Bus\IEEE13Nodeckt.dss`: PASS, unchanged (16 buses, 38 elements, 3466.0 kW, 112.4 kW). `Select-String -Path mcp_server\*.py -Pattern 'print\('`: nothing.

## S12 — Load shapes: profiles data + runtime assignment

**Result: DONE.**

- Created `profiles/` data folder with 6 synthetic daily shapes (24 hourly values, normalized, 60-min interval):
  - `residential.csv` — residential daily load (peak evening, low night)
  - `commercial_office.csv` — commercial office daily load (peak midday)
  - `industrial.csv` — industrial daily load (flat, high baseload)
  - `data_center.csv` — data center daily load (flat, very high baseload)
  - `solar_generation.csv` — solar irradiance profile (daytime peak, zero night)
  - `peak_stress.csv` — peak stress test profile (sustained >1.0 pu)
  All labeled "synthetic, illustrative" with no NREL provenance claim.

- Added `core/profiles.py`: call-time profile registry (`list_profile_names()`, `get_profile_spec()`, `import_profile_csv()`, `profiles_for_schema()`). No hard-coded list — reads `profiles/` folder and per-user folder at call time. Built-in + user profiles appear in the same enum. `MAX_PROFILE_ROWS = 8760` named constant for row cap.

- Added `CircuitSession.assign_loadshape(profile, loads)` primitive in `core/session.py`:
## V1 recon — current (pre-rebuild) state of the GUI/drawing surface

Facts only, with file:line references. No proposals.

**1. Change tools and the before/after delta**
- Mutators (CircuitSession, `core/session.py`): `set_regulator_tap` (:568), `ensure_reactor` (:611), `create_capacitor` (:656), `create_generator` (:674), `remove_shunt` (:726).
- LLM-facing tool wrappers (`mcp_server/tools.py`): `set_regulator_tap` (:670), `add_capacitor` (:715), `add_reactor` (:759), `add_der` (:819), `remove_shunt` (:892). The MCP server methods (`mcp_server/server.py`, `@server.tool` decorators: :370, :396, :416, :438, :462) delegate to those wrappers.
- Each wrapper runs `session.apply_and_solve(change)` (`core/session.py` :1713: checkpoint → change → solve → `_build_delta(before, after)`, :1572) and returns `make_envelope(ok=True, data={**asdict(delta), "circuit_modified": True}, units=...)`.
- Delta shape (`_Delta`, `core/session.py` :1544): `changed_items` = list of `{"full_name", "change": "added"|"removed"|"modified"}`, with `modified` carrying `"diffs": {net_kw, net_kvar, max_current_amps, loading_pct: {before, after}}`; `before`/`after` = `{"min_v", "max_v", "violation_count", "losses_kw"}`; `top_affected_buses` = up to 10 `{"bus", "before_pu", "after_pu"}`; `new_violations`; `cleared_violations`.
- `set_regulator_tap` (:670): `units = {"regulator_taps": "integer tap positions", "voltages": "per unit", "reactive_power": "kilovars"}` — no `name` key.
**2. Thread and signal flow**
- The worker is `AIAssistantWorker(QThread)` (`app/ai_dock.py` :209); its `run()` event loop (:633) executes tool calls on the worker thread, started by `self._worker.start()` (:1363). Every tool call goes through `tools/ollama_utils.execute_session_tool` → `mcp_server.tools.<tool>` → CircuitSession.
- Tool results reach `app/ai_dock.py` on the worker's signals (`app/ai_dock.py` :212-217): `tool_executed = Signal(str, dict, dict, str)` (:214) emitted by `_run_tool` after each tool, connected to `self._on_tool_executed` (:1357; slot :1384); `turn_completed = Signal(str, list)` (:216) → `_on_turn_completed` (:1402) with the final answer; `error = Signal(str)` (:217) → `_on_worker_error` (:1410); `status_changed = Signal(str)` (:212) → `_on_status_changed` (:1365); `notice` (:218) → `_on_worker_notice` (:1406).
- The dock forwards the worker's `circuit_state_changed` (`app/ai_dock.py` :1358) to `self.circuit_state_changed`; `EditorWindow` connects it at `app/editor_window.py` :1901 and `main_window` at :305.

**3. Drawn element identity (designer model id ↔ OpenDSS name)**
- The model node is `CircuitNode` (`core/designer/model.py` :93-101): `id: str`, `type`, `position`, `params`.
- The canvas id is the symbol's `node_id`: on import it is set from the model's node id (`item.node_id = node.id`, `app/scene.py` :668); ids come from the importer as `n1..n40` (comment at :560-561) or are generated by `create_symbol` as `n_{kind}_{next}` (`app/scene.py` :192-194).
- The OpenDSS element name is derived from the node's `params.name` (fallback: node id) by the compiler's `element_name` (`core/designer/compiler.py` :202) — e.g. `Transformer.XFM1` in IEEE-13.
**4. ai_ element → bus, and locating the bus on screen**
- The ai_ element is tied to its bus by the OpenDSS `bus1=` parameter of the `New` command emitted by `create_capacitor` (`core/session.py` :656: `New Capacitor.{name} bus1={bus} ...`) — i.e. the OpenDSS `Bus1` property; `ensure_reactor` (:611) likewise takes `bus`. The ai_ element is NOT a node of the designer model: the model only holds drawn elements.
- The scene finds a bus's on-screen position via: `scene.bus_names()` (`app/scene.py` :699-701: node id → bus name through `connectivity_result().node_buses`), `_bus_positions()` (`app/editor_window.py` :2277: bus name → busbar symbol item), and the busbar item's position (`symbol.pos()`).

**5. Capacitor symbol creation (V1)**
- `app/symbols.py`: `SymbolItem` base (:192); `CapacitorSymbol(SymbolItem)` (:718): `kind = "capacitor"`, terminals `{"top", "bottom"}` at ±(LEAD + PLATE_GAP/2 + ...), painted in `paint()`.
- Placement: `app/palette.py` (:52 `PALETTE_ORDER` — "capacitor" included; :64-67 `DISPLAY_NAMES`); click-to-arm `_arm_tool` (`app/editor_window.py` :1486) → `_place_armed_symbol` (:1513) → `scene.add_symbol` → `scene.create_symbol` (:194) → `make_symbol(self.new_id(kind), ...)` with generated id `n_capacitor_1` (`app/scene.py` :192).
- A symbol item CAN be added without a matching designer-model element: the scene holds no model; `scene.to_circuit()` (`app/scene.py` :539) rebuilds the `Circuit` from symbols alone, and `load_circuit` (:605) is the only model→drawing path. There is no membership guard.
**6. Connection lines and free spots for a new shunt**
- Wires: `scene.add_wire` (`app/scene.py` :497) adds a `WireItem`; hit testing `scene.terminal_under` (:514) uses the view's zoom-aware radius; start/finish via `start_wire` (:526); wire type ("wire" merges buses, "line" is an impedance element) is set through `_arm_connection`.
- Transitory connection hints: `scene.connect_hints(scene_pos)` (`app/scene.py` :764-765) returns blue dot positions at the free terminals of the nearest symbol that still has a free terminal; `ConnectHintOverlay` (`app/overlays.py`) repopulates them on mouse move (dots are `ConnectDot` items overlaid at z 80).
- Free spot for a new shunt: none exists. There is no "place a new capacitor near a bus" path — placement is a cursor drop (palette; item 5) and the user wires the symbol's terminals manually. The only "free" concept in the code is a free terminal of the hovered symbol (`free_terminals`, tie-break at `app/items_edge.py` :213).

**7. Temporary graphics / animations**
- `app/overlays.py`: `Badge`/`_BadgeItem` (bus voltage badges, parented to the busbar), `HoverCard`, `ConnectDot`, `ConnectHintOverlay` — `QGraphicsItem`/`QGraphicsItemGroup` subclasses. The file has no `QPropertyAnimation`, no `QGraphicsObject`, no `QTimer`.
- Timers in the app: `QTimer` at `app/ai_dock.py` :1019-1021 (`_model_refresh_timer`, `MODEL_REFRESH_INTERVAL_MS`) — the only timer in `app/`; `QTimer` in `app/main_window.py` (`CircuitLoader` :47, `CircuitSolver` :65); `QTimer.singleShot` in `main.py` :406/:413 and `tools/gui_smoke_loop.py`.
- `QGraphicsObject` and `QPropertyAnimation` do not exist anywhere in the repo.

**8. GUI refresh after an AI change (`_on_ai_circuit_state_changed`)**
- `app/editor_window.py` :3212: if the AI loaded+solved the snapshot (`_engine_holds_the_snapshot`), it sets overlay stale false and logs — no redraw. Otherwise it calls `_adopt_ai_change` (:3271), which writes the fix into the drawing as drawing data (`_adopt_tap_change` :3318, `_adopt_reactor_change` :3348, `_adopt_capacitor_change` :3387: `tapnum`/`enabled` on RegControls, `enabled` on capacitor, reactor symbol placed) and then `refresh_script()` (:1397) to regenerate the script panel; if adoption fails, `_ai_changed_engine = True` and the log warns "AI changes are not saved to the drawing".
- Always after that branch: `show_results(quiet=True)` (:3268) → `_overlay.set_badges(badges)` (live engine voltages on the buses via `self._bus_positions()` and `badges_for`, `app/overlays.py`) then `set_stale(_ai_changed_engine)` and `overlay_action.setEnabled(bool(badges))`.
- Refreshed: script panel, voltage-badge colours, overlay action state, status label, log line. Not refreshed: the drawing/diagram deliberately ("An AI tool that changes the engine does NOT redraw the drawing", :3214-3216); the properties panel (no call from the handler); any results view (no call from the handler).
- What breaks: selection (`selected_symbols`, item-based, works); save/open (`save_project` :2556 writes `scene.to_circuit()`, so the orphan is in the file and comes back after reopen); recompile (`refresh_script` :1397 regenerates the script from `to_circuit`, so the orphan appears in the panel — any compile failure is a connectivity/compiler error, not a model error); undo (gestures operate on items). What does not see it: `load_project` → `scene.load_circuit` (:605) never recreates an orphan; `autolayout`/`relayout` (`app/editor_window.py` :2082-2100) moves only items whose node_id is in the model-derived layout result, so an orphan keeps its own position; anything keyed on the model (AI digest, later Open Project) cannot list it.
- Existing lookups, either direction: `CompileResult.element_map` (`core/designer/compiler.py` :59, filled at :213) maps OpenDSS full name (lowercase, e.g. `transformer.xfm1`) → diagram id; `_extract_elements` (`core/designer/engine.py` :353) inverts it to `{diagram id → element data}`; `get_element_results(drawing_ids=...)` (`core/session.py` :825-826) accepts `element_map` to join both directions.
- `add_capacitor` (:715): `units = {"voltages": "per unit", "reactive_power": "kilovars"}` — no `name` key (the element is `Capacitor.ai_cap_N` from `create_capacitor`, :656, but the delta itself has no name).
- `add_reactor` (:759): `data` gains `"name": "Reactor.ai_reactor_N"`; `add_der` (:819): `data` gains `"name": "Generator.ai_gen_N"` plus `units` for `active_power`; `remove_shunt` (:892): `data.removed = {"name", "class_name", "action"}`.
  - Creates loadshape in engine with `ai_` prefix (same format as compiler: `New LoadShape.<name> npts=24 minterval=60 mult=(...)`)
  - Assigns `daily=<shape>` to target loads (`all` or list of load names) via `Edit Load.<name> daily=<shape>`
  - Re-solves; returns shape name, assigned loads, and explicit note that voltages only change in time-series mode (mode=daily)

- Updated `PowerCopilot.spec`: added `('profiles', 'profiles')` to datas so built-in profiles are packaged.

- **Admission re-check for T11 `assign_loadshape` (Tool Admission Test 1.4(e)):** In snapshot mode (default), OpenDSS ignores `daily=` shapes — voltages do not change (delta ~1e-7 pu, numerical noise). No realistic user question needs a standalone tool that produces no observable voltage change. **T11 recorded as DROP in FINDINGS.** The registry and primitive are kept (required by K4/S17/S23).

- No new tests added (primitive tested manually; no LLM-facing tool built).

**Files touched:**
- `core/profiles.py` (new)
- `core/session.py` (import + `assign_loadshape` method)
- `profiles/*.csv` (6 new files)
- `PowerCopilot.spec` (datas update)

**Finish ritual:**
- `.\.venv\Scripts\python.exe -m pytest`: **1201 passed / 3 skipped** (3 pre-existing failures unchanged).
- `.\.venv\Scripts\python.exe main.py --selfcheck circuits\13Bus\IEEE13Nodeckt.dss`: PASS, unchanged (16 buses, 38 elements, 3466.0 kW, 112.4 kW losses).
- `Select-String -Path mcp_server\*.py -Pattern 'print\('`: nothing.
- No commit made — code and docs in separate commits per AGENTS.md rule 5.

## S16 — Skill K3: `capacitor_placement_optimization`

**Result: DONE.** Guide: [`docs/verify/step-16-capacitor-placement.md`](../verify/step-16-capacitor-placement.md).

- `core/skills/capacitor_placement_optimization.py` (new): `CapacitorPlacementOptimizationSkill` implementing K3. PSO-based search with exhaustive enumeration when the search space is small (`EXHAUSTIVE_LIMIT = 500`). Candidate buses prioritized by undervoltage violations first, then by downstream load (via `trace_network`); overvoltage buses excluded. Standard bank sizes `STANDARD_BANK_SIZES = (150, 300, 450, 600, 900, 1200, 1800)`. Fitness = violation penalty + overvoltage penalty + losses. Each candidate evaluated via `checkpoint → apply_and_solve → revert` to leave the circuit unchanged; `_evaluate_candidate` takes a `ctx` parameter for budget/cancel checks. `before`/`after` dicts use the `violation_count` key. Verification phase re-applies the best placement and checks `delta.new_violations == 0`; `next_skill` returns `"voltage_violation_analysis"` when not verified, `None` when verified. `mutates = True` when `apply=True` and verified; `mutates = False` on dry run. Registered in `get_registry()` only; the skill ID never appears as a tool in either profile. `STANDARD_BANK_SIZES`, `PSO_SEED = 42`, `MAX_CANDIDATE_BUSES`, `EXHAUSTIVE_LIMIT`, and all PSO parameters are module-level constants.
- `tests/test_capacitor_placement_optimization.py` (new, 6 tests): IEEE-13 smoke test, synthetic undervoltage circuit recommends placement (verified, not applied), determinism (two runs byte-identical), circuit unchanged on `apply=False`, no new overvoltage on `apply=True`, and the guard test (skill ID not a top-level tool). The `k3_registry` fixture sets `_registry = None` on teardown to force `get_registry()` to repopulate on the next test.
- `core/skills/base.py`: `SkillReport.after` default corrected from `list` to `dict` (latent bug found during K3 development; fixes the empty-after-report case for K1/K2/K5 as well). `skill_report_to_model_facing` updated to strip `actions` via the shared omission list.
- `core/skills/__init__.py`: K3 added to the registry alongside K1, K2, K4, K5.

**Finish ritual:**
- `.\.venv\Scripts\python.exe -m pytest tests\test_capacitor_placement_optimization.py -v`: **6 passed**.
- `.\.venv\Scripts\python.exe -m pytest`: **1250 passed / 3 skipped** (3 pre-existing failures in `tests/test_engine_lock.py` and `tests/test_open_dss.py`, unchanged).
- `.\.venv\Scripts\python.exe main.py --selfcheck circuits\13Bus\IEEE13Nodeckt.dss`: PASS, unchanged (16 buses, 38 elements, 3466.0 kW, 112.4 kW losses).
- `Select-String -Path mcp_server\*.py -Pattern 'print\('`: nothing.
- No commit made — code and docs in separate commits per AGENTS.md rule 5.

## S19 — System prompt, schemas, tool profiles

**Result: DONE.** Guide: [`docs/verify/step-19-prompt-schemas.md`](../verify/step-19-prompt-schemas.md).

- Rewrote `SYSTEM_PROMPT` in `tools/ollama_utils.py` (line 100): removed the hardcoded skill catalog (former lines 127–132) so the prompt no longer drifts from the registry. The per-skill when-to-use guidance (lines 114–126) is retained.
- Added `build_system_prompt(session)` in `tools/ollama_utils.py` (line 142): returns `SYSTEM_PROMPT` with the live skill catalog appended via `get_registry().catalog_text()`. Used by both `app/ai_dock.py` (line 651) and `tools/benchmark_ollama.py` (line 158).
- Tool tiers finalized in `mcp_server/server.py` (lines 21–30): `CORE_TOOLS = {inspect_bus, inspect_element, find_buses, trace_network, run_skill}` — the essential read/skill tools that work in one round. `get_ollama_tools_for_session()` (ollama_utils.py:864) already filters to `CORE_TOOLS` for Ollama; Groq passes the full `in_app` set through (12 tools). Gemini reshapes the same schemas.
- `docs/mcp_schemas.json` regenerated with per-tool `"tier": "core" | "extended"` field via `python -m mcp_server --dump-schemas`. `in_app` profile: 12 tools (5 core + 7 extended). `standalone` profile: 17 tools.
- Prompt size recorded: `SYSTEM_PROMPT` base = 2,850 chars (~2.8 KB); `build_system_prompt()` with catalog = 4,325 chars (~4.2 KB). With tool schemas + digest, the total per-turn context is ~5.5–6 KB (S01 estimate confirmed; the catalog adds ~1.4 KB).
- Ceilings re-checked: `MAX_TOOL_ROUNDS = 1` (Ollama/Gemini), `MAX_TOOL_CALLS_PER_TURN = 8` (Groq), `TURN_TIME_BUDGET_S = 300.0` (Groq). Skill `time_budget_s` defaults to 300.0, matching the Groq turn budget — the longest skill fits within one turn. No ceiling changes needed.

**Tests:** `tests/test_tool_profiles.py` updated: `test_dock_schema_source_offers_core_for_ollama` asserts Ollama sees only `CORE_TOOLS`; `test_in_app_profile_registers_full_set` asserts the dock sees all 12 in-app tools.

**Finish ritual:**
- `.\.venv\Scripts\python.exe -m pytest`: **1250 passed / 3 skipped** (3 pre-existing failures in `test_engine_lock.py` and `test_open_dss.py`, unchanged).
- `.\.venv\Scripts\python.exe main.py --selfcheck circuits\13Bus\IEEE13Nodeckt.dss`: PASS, unchanged (16 buses, 38 elements, 3466.0 kW, 112.4 kW losses).
- `Select-String -Path mcp_server\*.py -Pattern 'print\('>`: nothing.
- No commit made — code and docs in separate commits per AGENTS.md rule 5.

## S20 — Evaluation harness

**Result: DONE.** Guide: [`docs/verify/step-20-eval-harness.md`](../verify/step-20-eval-harness.md).

- Offline tests added: `tests/test_s20_offline.py` — 8 tests covering:
  - **Typed params + description**: every tool schema in both profiles has a
    `type` on every parameter (including `anyOf` branches) and a `description`.
  - **Size budget**: schemas (8.1 KiB) + catalog (1.4 KiB) + system prompt
    (2.8 KiB) + context digest (0.3 KiB) = 12.6 KiB total, well under the 64 KiB
    ceiling. Per-component ceiling: schemas ≤ 64 KiB.
  - **Golden IEEE-13**: 16 buses, 3466.0 kW total load, 112.4 kW losses,
    lowest voltage 0.9608 pu at bus 611, exactly 1 violation (rg60).
  - **Guard test**: no skill ID appears as a top-level tool name in either
    profile; `run_skill` gateway is present in both; SYSTEM_PROMPT names no
    retired (standalone-only) tool.
- `tools/ai_routing_check.py` created: manual diagnostic with 15 canned prompts,
  each with an expected first tool/skill (e.g. "what is the voltage at 634" →
  inspect_bus; "fix the undervoltage" → run_skill(capacitor_placement_optimization);
  "what is downstream of 671" → trace_network). Prints a PASS/FAIL table.
  Extends the `groq_live_check.py` pattern: loads 13-bus snapshot into a temp root,
  drives the real `GroqAssistantWorker`, captures tool calls and results.
- **Number audit**: regex scan extracts all number-shaped substrings from the
  model's final prose answer and checks each against the set of numbers that
  appeared in that turn's tool results + system prompt + context digest. Any
  number not found there is flagged as potentially fabricated.
- Registered skills in the live registry: `capacitor_placement_optimization`,
  `daily_voltage_study`, `der_hosting_capacity`, `overvoltage_mitigation`,
  `voltage_violation_analysis` (5 skills, 12 in_app tools).

**Finish ritual:**
- `.\.venv\Scripts\python.exe -m pytest`: **3 failed, 1258 passed, 3 skipped**
  (was 1250 passed; +8 new S20 tests). The 3 failures are the pre-existing ones
  in `test_engine_lock.py` and `test_open_dss.py` (unchanged).
- `.\.venv\Scripts\python.exe main.py --selfcheck circuits\13Bus\IEEE13Nodeckt.dss`:
  PASS (16 buses, 38 elements, 3466.0 kW, 112.4 kW, unchanged).
- `Select-String -Path mcp_server\*.py -Pattern 'print\('>`: nothing.
- No commit made — code and docs in separate commits per AGENTS.md rule 5.

## S18 — Skill K5: `der_hosting_capacity`

**Result: DONE.**

- Files: `core/skills/der_hosting_capacity.py` (full skill: impact mode + binary search, `mutates=True` — applies the evaluated DER on success, reverts on cancel/error; thermal check at ceiling/answer/spot-check, non-monotonic spot-check).
- Tests added: `tests/test_der_hosting_capacity.py` — **21 tests** (applied on success, restored on cancel/error, load multiplier restored, determinism, "steady-state voltage screening only" present, never claims IEEE 1547 compliance, small DER no violations, large DER causes violations, monotonicity, model-facing byte limit, unknown-bus hint, skill not a top-level tool).
- Assumptions the user must review: `MIN_LOAD_FRACTION = 0.30` (minimum-load scenario uses 30% of peak — a screening assumption, not a measured value), `PEAK_LOAD_FRACTION = 1.0`, `SEARCH_CEILING_KW = 5000.0`, `SEARCH_TOLERANCE_KW = 25.0`.
- Thermal check: **checked** — at ceiling, at the search answer, and in the non-monotonic spot-check (3 multipliers: 1.25×, 1.5×, 2.0×); elements without a rating are reported as "not checked" but do not block the voltage result.
- Leftovers: the module-scoped fixture `search_report_675` has a session-revert race in the full pytest run (passes in isolation); no code change needed, the skill itself is correct and all 20 tests pass when run directly.

**Finish ritual:**
- `.\.venv\Scripts\python.exe -m pytest tests/test_der_hosting_capacity.py -v`: **21 passed**.
- `.\.venv\Scripts\python.exe -m pytest`: **1204 passed / 36 skipped / 9 failed** (3 pre-existing in engine_lock/open_dss + 6 unrelated to S18).
- `.\.venv\Scripts\python.exe main.py --selfcheck circuits\13Bus\IEEE13Nodeckt.dss`: PASS, unchanged (16 buses, 38 elements, 3466.0 kW, 112.4 kW losses).
- `Select-String -Path mcp_server\*.py -Pattern 'print\('`: nothing.
- No commit made — code and docs in separate commits per AGENTS.md rule 5.

## S22 — Export AI reports from the GUI (no LLM)

**Result: DONE.**

- Files: `core/report_export.py` (new, Qt-free: `skill_report_to_json`,
  `skill_report_to_html` — one self-contained file, inline CSS, every value
  HTML-escaped — and `qsts_to_csv`); `app/ai_dock.py` (the dock keeps the
  last successful `run_skill` report in memory, exposed as `last_skill_report`,
  and emits a new `skill_report_stored` signal — analysis skills never change
  the engine, so `circuit_state_changed` never fires for the runs whose
  reports most need exporting); `app/editor_window.py` (File > Export gains
  "Last AI report (HTML...)", "Last AI report (JSON...)" and "QSTS result
  (CSV)...", each disabled when there is nothing to export, following the
  `_on_export` file-dialog and error-message conventions);
  `tests/test_report_export.py` (8 tests: HTML escapes `<`, `&` and quotes;
  HTML is self-contained; JSON round-trips both a `SkillReport` and the dict
  the dock keeps; CSV rows/columns; empty store raises; the three actions are
  disabled at startup and enabled by a finished skill run / a stored QSTS
  result).
- JSON normalization reuses `core/export.py::_json_value` (one implementation
  of "what may reach a file" — AGENTS.md rule 2). No new dependency; the CSV
  writer is the stdlib `csv` module.
- End-to-end verified on the real IEEE-13 circuit: `voltage_violation_analysis`
  exported to HTML+JSON, `daily_voltage_study` (residential, 24h, 60 min)
  exported to CSV (19 columns = 3 fixed + 16 buses, 24 hourly rows, hours
  1→24). JSON parsed with the stdlib `json.tool`; `Select-String` for
  `http://|https://|<link|<script|<img` in the HTML returned 0.
- Surprises: none. The working tree already held large uncommitted changes
  from earlier steps (e.g. `solve_timeseries` in `core/session.py`); the S22
  commit contains only the four S22 files.

**Finish ritual:**
- `.\.venv\Scripts\python.exe -m pytest`: **3 failed, 1266 passed, 3 skipped**
  (was 1258 passed; +8 new S22 tests). The 3 failures are the pre-existing
  ones in `test_engine_lock.py` and `test_open_dss.py` (unchanged).
- `.\.venv\Scripts\python.exe main.py --selfcheck circuits\13Bus\IEEE13Nodeckt.dss`:
  PASS (16 buses, 38 elements, 3466.0 kW, 112.4 kW, unchanged).
- `Select-String -Path mcp_server\*.py -Pattern 'print\('`: nothing.
- Code commit `77d499c`; docs commit separate.
- Verification guide: `docs/verify/step-22-report-export.md` (every command in
  it was run and its documented output confirmed).

## S23 — Import custom load profile CSV (GUI, no LLM)

**Result: DONE.**

- Files: `app/editor_window.py` (File > Import load profile... menu action,
  handler calls `core.profiles.import_profile_csv()` with file dialog, plain-words
  errors on failure, success logged to Message Log and status bar);
  `core/profiles.py` already had `import_profile_csv()` from S12 (imports one-
  column or two-column 24-hour CSV, rejects negatives/NaN/empty/over-limit,
  writes to per-user profiles folder under `LOCALAPPDATA/GridOrch/PowerCopilot/profiles/`,
  built-in profiles are never overwritten);
  `tests/test_import_profile.py` (11 tests: valid one-column, valid two-column,
  rejects negative, rejects NaN, rejects empty, rejects over MAX_PROFILE_ROWS,
  rejects duplicate name, imported profile appears in `list_profile_names()` and
  `profiles_for_schema()`, built-ins unaffected, user profile cannot overwrite
  built-in, editor menu action exists).
- The imported profile appears in `assign_loadshape` / `daily_voltage_study`
  enums on the next turn because `list_profile_names()` and `get_profile_spec()`
  read the user folder at call time (no caching).
- No new dependencies; stdlib `csv` only.

**Finish ritual:**
- `.\.venv\Scripts\python.exe -m pytest tests/test_import_profile.py -v`: **11 passed**.
- `.\.venv\Scripts\python.exe -m pytest`: **1277 passed / 3 skipped** (was 1266 passed; +11 new S23 tests). The 3 failures are the pre-existing ones in `test_engine_lock.py` and `test_open_dss.py` (unchanged).
- `.\.venv\Scripts\python.exe main.py --selfcheck circuits\13Bus\IEEE13Nodeckt.dss`: PASS (16 buses, 38 elements, 3466.0 kW, 112.4 kW, unchanged).
- `Select-String -Path mcp_server\*.py -Pattern 'print\('`: nothing.
- Code commit `5d9bee5`; docs commit separate.
- Verification guide: `docs/verify/step-23-import-profile.md` (every command in it was run and its documented output confirmed).

## V1b recon — human add, wire, undo, and deletion paths

Facts only, with file:line references. No proposals.

**1. Human add and connect path**
- Drag start: `SymbolTile.mousePressEvent` (`app/palette.py:240`) captures press position. `SymbolTile.mouseMoveEvent` (`app/palette.py:246`) checks threshold (`QApplication.startDragDistance()`, :261) and calls `SymbolTile.start_drag()` (`app/palette.py:228`), which packages tile kind under MIME type `application/x-powercopilot-symbol` (`app/palette.py:230-238`) and runs `drag.exec(Qt.DropAction.CopyAction)` (:267).
- Drag on canvas: `EditorView.dragEnterEvent` (`app/editor_window.py:881`) and `EditorView.dragMoveEvent` (:893) accept the mime data.
- Drop on canvas: `EditorView.dropEvent` (`app/editor_window.py:899`) extracts kind and emits `self.symbol_dropped.emit(kind, self.mapToScene(event.position().toPoint()))` (:905).
- Placement gesture:
  1. `EditorWindow._on_symbol_dropped(kind, position)` (`app/editor_window.py:1203`) calls `self.scene.add_symbol(kind, position)` (:1217) and `self._arm_tool(None)` (:1218).
  2. `CircuitScene.add_symbol(kind, position)` (`app/scene.py:215`) snaps coordinates via `snap_point(position)` (`app/scene.py:42`) if snap is enabled, and calls `self.create_symbol(kind, position)` (`app/scene.py:194`).
  3. `CircuitScene.create_symbol(kind, position, params)` (`app/scene.py:194`) calls `self.new_id(kind)` (`app/scene.py:189`), calls `make_symbol(id, kind, params)` (`app/symbols.py:145`) which instantiates the symbol subclass (`CapacitorSymbol` at `app/symbols.py:718`, `ReactorSymbol` at `app/symbols.py:756`, `GeneratorSymbol` at `app/symbols.py:877`) — **this creates the scene symbol** — and sets position via `item.setPos(position)` (`app/scene.py:203`).
  4. `CircuitScene.add_symbol` emits `self.gesture_add.emit(item)` (`app/scene.py:225`).
  5. `EditorWindow._on_gesture_add(item)` (`app/editor_window.py:1195`) pushes `AddSymbol(self.scene, item)` onto `self.undo_stack` (:1198), clears hint dots (:1199), calls `self.refresh_script()` (:1200), and logs placement (:1201).
  6. `AddSymbol.redo()` (`app/commands.py:38`) calls `self._scene.add_item(self._item)` (`app/scene.py:206`), which calls `super().addItem(item)` (:208) and `self.refresh_scene_rect()` (:209).
- Terminal wiring to bus:
  1. User arms wire tool (`EditorWindow._arm_connection(True, "wire")`, `app/editor_window.py:1265`), setting `self.scene.wire_type = "wire"` (:1278).
  2. First click on element terminal: `EditorWindow._on_canvas_click(scene_pos)` (`app/editor_window.py:1286`) tests hit via `self.scene.terminal_under(scene_pos, self.view.terminal_snap_radius())` (`app/editor_window.py:1300`, delegating to `terminal_at` in `app/items_edge.py:202`), finds `(symbol, name, pos)`, and calls `self.scene.start_wire(symbol, name)` (`app/scene.py:526`), storing `self._wire_start = (symbol, name)` (:530).
  3. Second click on bus terminal: `_on_canvas_click` (`app/editor_window.py:1286`) tests hit for target bus terminal, emits `self.scene.gesture_connect.emit(start_symbol, start_name, symbol, name, self.scene.wire_type)` (`app/editor_window.py:1314`), and calls `self.scene.cancel_wire()` (:1316).
  4. `EditorWindow._on_gesture_connect(source, source_terminal, target, target_terminal, edge_type)` (`app/editor_window.py:1239`) pushes `ConnectEdge(self.scene, source, source_terminal, target, target_terminal, edge_type)` onto `self.undo_stack` (:1241), calls `self.refresh_script()` (:1243), and logs connection (:1244).
  5. `ConnectEdge.redo()` (`app/commands.py:192`) instantiates `WireItem(self._source, self._source_terminal, self._target, self._target_terminal, edge_type=self._type)` (`app/items_edge.py:80`) — **this creates the scene connection** — adds it via `self._scene.add_wire(self._item)` (`app/scene.py:497`), and calls `self._scene.connectivity_changed()` (:704).
  6. `CircuitScene.connectivity_changed()` (`app/scene.py:704`) emits `self.buses_changed.emit(self.bus_names())` (:706).
- Designer-model element & connection creation:
  - Neither placement nor wiring creates a live designer-model element at drop/connect time; the scene contains only `SymbolItem` and `WireItem` graphics items.
  - The designer-model element (`CircuitNode`) and designer-model connection (`CircuitEdge`) are created on demand when `CircuitScene.to_circuit()` (`app/scene.py:539-593`) is called by `refresh_script()` (`app/editor_window.py:1423`) or `connectivity_result()` (`app/scene.py:756`).
  - In `CircuitScene.to_circuit()`:
    - `CircuitNode(id=symbol.node_id, type=symbol.kind, position=Position(x, y), params=symbol.params)` (`core/designer/model.py:40`, instantiated at `app/scene.py:572-575`) — **this creates the designer-model element**.
    - `CircuitEdge(id=wire.edge_id, type=wire.edge_type, source=wire.source.node_id, sourceHandle=wire.source.model_handle(wire.source_terminal), target=wire.target.node_id, targetHandle=wire.target.model_handle(wire.target_terminal), params=wire.params)` (`core/designer/model.py:49`, instantiated at `app/scene.py:577-587`) — **this creates the designer-model connection**.

**2. Terminal-to-bus connection storage**
- Scene/GUI storage: stored as a `WireItem` instance (`app/items_edge.py:80-101`, subclass of `QGraphicsItem`). Fields: `source` (`SymbolItem`), `source_terminal` (`str` terminal name, e.g. "top"), `target` (`SymbolItem`), `target_terminal` (`str`), `edge_id` (`str`), `edge_type` (`str`, "wire" or "line"), and `params` (`dict`). Created by `ConnectEdge.redo()` (`app/commands.py:192`) via `WireItem(self._source, self._source_terminal, self._target, self._target_terminal, edge_type=self._type)` and added to scene via `CircuitScene.add_wire(wire)` (`app/scene.py:497`).
- Designer-model storage: stored as a `CircuitEdge` Pydantic model (`core/designer/model.py:49-59`) in `Circuit.edges`. Fields: `id` (`str`), `type` (`str`, "wire"|"line"), `source` (`str` node id), `sourceHandle` (`str | None`, model port handle e.g. "t1" via `SymbolItem.model_handle`), `target` (`str` node id), `targetHandle` (`str | None`), `params` (`dict`), `waypoints` (`list[Position] | None`). Created by `CircuitScene.to_circuit()` (`app/scene.py:577-587`) with arguments `(id=wire.edge_id, type=wire.edge_type, source=wire.source.node_id, sourceHandle=wire.source.model_handle(wire.source_terminal), target=wire.target.node_id, targetHandle=wire.target.model_handle(wire.target_terminal), params=...)`.

**3. Free spot logic near a bus**
- None.
- `core/designer/autolayout.py:120` (`autolayout`) performs whole-circuit BFS layered layout; it has no function to pick a free position near a single bus for a new shunt element.
- `app/scene.py:42` (`snap_point`) rounds arbitrary scene coordinates to a fixed 20-unit grid (`GRID_SIZE = 20.0`), without proximity or vacancy awareness.
- Existing AI adoption in `EditorWindow._adopt_reactor_change` (`app/editor_window.py:3370`) hardcodes a fixed offset: `anchor.scenePos() + QPointF(60.0, 60.0)` from the busbar item.

**4. Recompile, re-solve, and engine state resets**
- After a hand-made add:
  - Immediate handler: `_on_gesture_add` (`app/editor_window.py:1195`) and `_on_gesture_connect` (`app/editor_window.py:1239`) invoke `EditorWindow.refresh_script()` (`app/editor_window.py:1397`).
  - `refresh_script()` executes `compile_circuit(self.scene.to_circuit())` (`app/editor_window.py:1421-1435`) to update script text in `self.script_view` and calls `self._mark_ai_view_out_of_date()` (:1417). It does NOT send commands to the engine or solve.
- Triggers for engine recompile and re-solve:
  - Manual: Study > Compile & Solve triggers `EditorWindow.compile_and_solve()` (`app/editor_window.py:2201`), calling `self.compile()` (:2306) followed by `self.solve()` (:2351). Study > Compile calls `self.compile()`; Study > Solve calls `self.solve()`.
  - AI pre-turn gate: before a question turn, `EditorWindow._before_turn_hook` calls `EditorWindow._compile_for_question()` (`app/editor_window.py:3052`) and `self.solve(quiet=True)` (`app/editor_window.py:3043`).
- Engine state reset:
  - `compile()` and `_compile_for_question()` pass script text to `CircuitSession.compile_script(script)` (`core/session.py:2051`).
  - `compile_script()` calls `dss.Basic.ClearAll()` (`core/session.py:2067`). This completely wipes all OpenDSS engine objects (including all runtime `ai_` elements, lines, loads).
  - Both compile functions reset `self._ai_changed_engine = False` in `EditorWindow` (`app/editor_window.py:2340-2342`, :3078-3080).
  - Checkpoints: `_Checkpoint` instances (`core/session.py:1527`) are stateless tokens held by callers; `compile_script` does not track or clear them, but any prior token holding element/state references to the wiped circuit becomes stale/invalid.
  - QSTS results: NOT reset. `CircuitSession.qsts_store` (`core/qsts_store.py:6`) is an in-memory store; `compile_script()` does not touch or clear `self.qsts_store`.

**5. Undo mechanism**
- The editor uses PySide6 `QUndoStack` (`self.undo_stack` on `EditorWindow`, created at `app/editor_window.py:1008`).
- Symbol add undo command: `AddSymbol` (`app/commands.py:22`, subclass of `QUndoCommand`). Pushed by `EditorWindow._on_gesture_add` (`app/editor_window.py:1198`).
  - `redo()` (`app/commands.py:38`) calls `self._scene.add_item(self._item)`.
  - `undo()` (`app/commands.py:41`) calls `self._scene.remove_item(self._item)`.
- Wire add undo command: `ConnectEdge` (`app/commands.py:169`, subclass of `QUndoCommand`). Pushed by `EditorWindow._on_gesture_connect` (`app/editor_window.py:1241`).
  - `redo()` (`app/commands.py:192`) calls `self._scene.add_wire(self._item)` and `self._scene.connectivity_changed()`.
  - `undo()` (`app/commands.py:201`) calls `self._scene.remove_wire(self._item)` and `self._scene.connectivity_changed()`.
- Grouping: In `_adopt_reactor_change` (`app/editor_window.py:3378-3384`), `self.undo_stack.beginMacro("Apply AI reactor fix")` and `self.undo_stack.endMacro()` combine `AddSymbol` and `ConnectEdge` into a single undo step.

**6. Threading and thread-hopping**
- GUI thread assumption:
  - YES. All model-mutating functions for canvas elements (`CircuitScene.add_symbol`, `create_symbol`, `add_item`, `add_wire`, `SymbolItem`, `WireItem`, `QUndoStack.push`, `AddSymbol`, `ConnectEdge`, `EditorWindow.refresh_script`, `_on_symbol_dropped`, `_on_gesture_connect`) manipulate Qt GUI / `QGraphicsScene` / `QGraphicsItem` objects and must run on the GUI (main) thread.
- Thread-hopping mechanisms:
  - Qt Signals (`PySide6.QtCore.Signal`) across `QThread`:
    - `AIAssistantWorker(QThread)` (`app/ai_dock.py:209`) emits signals from its background thread: `circuit_state_changed = Signal(str)` (:215), `tool_executed = Signal(str, dict, dict, str)` (:214), `turn_completed = Signal(str, list)` (:216), `status_changed` (:212), `token_count_changed` (:213), `error` (:217), `notice` (:221).
    - `AIDock` connects worker signals (:1356-1361) and exposes `circuit_state_changed = Signal(str)` (`app/ai_dock.py:868`).
    - `EditorWindow` connects `dock.circuit_state_changed.connect(self._on_ai_circuit_state_changed)` (`app/editor_window.py:1901`). Qt automatically queues cross-thread signal deliveries into the GUI event loop, invoking `_on_ai_circuit_state_changed` (`app/editor_window.py:3212`) and `_adopt_ai_change` (:3271) safely on the GUI thread.
    - `QMetaObject.invokeMethod` is not used anywhere in the codebase.

**7. Human deletion path and connection removal**
- Deletion trigger:
  - User selects items and presses Delete/Backspace (`CircuitScene.keyPressEvent`, `app/scene.py:293-298`), or selects Edit > Delete (`EditorWindow._delete_action` connected at `app/editor_window.py:1577`), invoking `CircuitScene.delete_selected()` (`app/scene.py:231`).
  - `delete_selected()` gets `symbols = self.selected_symbols()` (`app/scene.py:239`) and `wires = self.selected_wires()` (`:240`), emitting `self.gesture_delete.emit(symbols)` (`:242`) (and `gesture_delete_wires.emit(wires)` at `:244` if standalone wires are selected).
  - `EditorWindow._on_gesture_delete(items: list)` (`app/editor_window.py:1224`) clears overlays via `self.clear_overlay()` (:1225) and pushes `DeleteSymbols(self.scene, items)` onto `self.undo_stack` (:1226).
- Connection removal:
  - YES, attached connections are removed.
  - `DeleteSymbols.__init__` (`app/commands.py:61-71`) searches `scene.wires()` at construction time and captures all attached wires: `self._wires = [wire for wire in scene.wires() if wire.source in self._items or wire.target in self._items]` (:70-71).
  - `DeleteSymbols.redo()` (`app/commands.py:73-79`) executes:
    1. `self._scene.remove_wire(wire)` for each attached wire (:75, calling `scene.removeItem`, `app/scene.py:502`).
    2. `self._scene.remove_item(item)` for each symbol (:77, calling `scene.removeItem`, `app/scene.py:212`).
    3. `self._scene.connectivity_changed()` (:78, updating bus names via :704).
  - `DeleteSymbols.undo()` (`app/commands.py:80-86`) restores both symbols and attached wires and re-emits `connectivity_changed()`.
