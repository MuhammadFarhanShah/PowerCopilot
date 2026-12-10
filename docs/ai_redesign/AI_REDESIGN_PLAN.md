# PowerCopilot — AI Redesign Plan of Record

**Save as:** `docs/ai_redesign/AI_REDESIGN_PLAN.md` (agents READ this file, never edit it)
**Agents write to:** `docs/ai_redesign/FINDINGS.md` (status + results of every step)
**Basis:** `CLAUDE_REDESIGN_BRIEF.md` (2026-10-06) and the Grid-Orch paper (Liu, Dong, Lian, arXiv 2605.12728).
**Warning:** every statement about the *current* code comes from the brief and is **unverified** until steps S01–S03 confirm it. Facts in FINDINGS.md beat assumptions in this plan.
**Run order:** section 3 lists every step, its prerequisites and the recommended order. Candidate gaps (new elements / missing code) are in section 4.3.
**Revision 2 (after S01 to S03):** S06 is split into S06a/S06b and S08 into S08a/S08b. G4 and G5 are full steps. G2 and G3 turned out not to be element gaps and are built inside S11/S12. G1 (drawing reactors) is optional and blocks nothing. S12 must re-check whether T11 survives the Tool Admission Test.

---

## 0. HOW TO USE THIS DOCUMENT (for the human)

1. One step = one fresh agent chat. Do not chain steps in one chat.
2. Paste this kickoff prompt, changing only the step id:

```
Read AGENTS.md. Then open docs/ai_redesign/AI_REDESIGN_PLAN.md and read ONLY:
(1) the section "## 2. STANDING RULES",
(2) the section whose heading starts with "## STEP S04" (up to the next heading that starts with "## "), and
(3) the plan subsections named on that step's "Also read:" line (for example 1.5 or 4.2). Nothing else.
If docs/ai_redesign/FINDINGS.md exists, read its status table, its BLOCKERS section, and the entries of the steps listed under "Requires".
Do that one step only. Follow the finish ritual. Stop. Do not read or start any other step.
```

3. After each step: review the diff, commit code; commit the FINDINGS.md update as a **separate docs commit** (AGENTS.md rule).
4. S01–S03 are read-only. After S03, **stop and review the gap list** before any build step.
5. Some steps are conditional ("Gate"). If S03 says the gate is not met, the step is skipped and revisited after the gap is closed with a Template G run (section 4.1; candidate gaps are listed in 4.3). Gap closing uses its own kickoff prompt, given in 4.1, not the one above.
6. **You** pick the next step from section 3. Never let an agent choose or announce its own next step.
7. Steps S22 and S23 are optional GUI-only extras. If you want them, run them before S21 so the docs cover them.
8. Before the first build step, start from a clean tree: commit your own pending work (code and docs as separate commits), `git tag pre-ai-redesign`, then `git switch -c ai-redesign`, and write down the baseline pytest count. Agents never commit, and never touch changes that were already there.

---

## 1. DESIGN

### 1.1 The picture

```
User question
  │
  ├─ CODE, every turn, no LLM:  readiness → compile → solve → snapshot → AUTO-CONTEXT DIGEST
  ▼
LLM sees:  digest  +  14 tool schemas  +  skill catalog (one line per skill)
  │
  ├─ TOOL   → mcp_server/tools.py → CircuitSession primitive         (atomic; mutations auto-solve + return delta)
  │
  └─ run_skill → core/skills registry → core/skills/<skill>.py
                    → many CircuitSession primitives, one lock hold, checkpoint → verify → SkillReport
  ▼
Answer. Every number comes from an engine result, never from the LLM.
```

### 1.2 Principles

- **P1 Code does what code can do.** Anything with no user-dependent parameter runs automatically and lands in the digest. It is never a tool.
- **P2 The LLM chooses and parameterizes.** It never computes, never sequences risky workflows, never invents numbers.
- **P3 Tools are atoms, skills are workflows.** Different files, different LLM-facing surface, different return type (see 1.5).
- **P4 Every mutation auto-solves** and returns a small before/after delta. The LLM never calls "solve".
- **P5 Smaller surface wins.** Every tool must pass the Tool Admission Test; every skill the Skill Admission Test.

### 1.3 What code does automatically (never a tool)

| Action | Done by | When |
|---|---|---|
| Open / compile circuit | `EditorWindow`, `CircuitSession` | user action |
| Solve | `ai_sync.readiness()` auto-compile + solve | before every turn |
| Voltage / violation / loss summary | `build_grid_digest()` (S04) | before every turn and after every mutation |
| Snapshot `_canvas/current.dss` | `ai_snapshot` | before turn, after mutation |
| Re-solve after a change | `apply_and_solve()` (S05) | inside every mutating tool/skill |
| Export JSON / PNG / SVG / .dss | GUI menus | user action |
| Open feeder / circuit library | File > Open, `circuits/` | user action |
| Coordinates and layout | `core/layout.py` | on load |

### 1.4 Admission tests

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

### 1.5 Tools vs Skills — they must NOT look alike

| | Tool | Skill |
|---|---|---|
| Lives in | `mcp_server/tools.py` (thin wrapper over a primitive) | `core/skills/<name>.py` (a class) |
| What the LLM sees | its own function schema | ONE gateway tool `run_skill` + a one-line catalog entry in the system prompt |
| Granularity | 1 operation | workflow with search / iteration / verification |
| Params from LLM | precise engineering values (bus, kvar, tap) | intent (target bus, objective, limits) |
| Primitive calls | 1 | 5 to 600+ (e.g. PSO evaluations), all inside one lock hold |
| State | stateless | tracks steps; checkpoint then revert or commit |
| Returns | `Envelope {ok, data, units, error, hint}` | `SkillReport {steps, before, after, actions, verified, applied, recommendation, next_skill}` |
| Naming | `verb_noun` of one op (`add_capacitor`) | outcome name (`capacitor_placement_optimization`) |
| LLM role | extract arguments | select skill + extract intent |

Guard test (S06b): no skill id may ever appear as a top-level tool name. Today `mitigate_overvoltage` is a skill disguised as a tool — S14 fixes that.

### 1.6 Target inventory

```
PowerCopilot AI
├─ CODE-ONLY (no LLM involvement)
│    Core Circuit (load / solve / metadata) · Circuit Library · Results Export
│    Topology coordinates · Profile Library data
│
├─ TOOLS (14)
│    Inspect (5)            T01 inspect_bus   T02 inspect_element   T03 find_buses
│                           T04 find_elements T05 trace_network
│    Equipment (5)          Regulator/Tap: T06 set_regulator_tap
│                           Capacitor:     T07 add_capacitor
│                           Reactor:       T08 add_reactor
│                           Shunt (both):  T09 remove_shunt
│                           DER:           T10 add_der            [gap G2: built inside S11]      
│    Load shapes (1)        T11 assign_loadshape                  [gap G3: built inside S12; S12 re-checks admission]
│    Time-series (1)        T12 query_qsts_result                 (built with S17)
│    Fault (1)              T13 run_fault_study                   [needs step G5]
│    Skill Invocation (1)   T14 run_skill
│
└─ SKILLS (5)
     K1 overvoltage_mitigation            (exists; migrate)
     K2 voltage_violation_analysis        (read-only)
     K3 capacitor_placement_optimization  (PSO)
     K4 daily_voltage_study               (profile → QSTS → violation windows)
     K5 der_hosting_capacity              [needs S11]
```

**Tool parameters (LLM-facing):**

| ID | Tool | LLM supplies | Code derives |
|---|---|---|---|
| T01 | inspect_bus | `bus` | per-phase pu/kV, base kV, connected elements, violation flag |
| T02 | inspect_element | `name` | class, terminals, enabled, key props, P/Q/I, loading %, tap, kvar |
| T03 | find_buses | `min_pu?` `max_pu?` `base_kv?` `name_contains?` `limit` | sorted by deviation, capped |
| T04 | find_elements | `element_class?` `bus?` `name_contains?` `min_loading_pct?` `limit` | compact rows, capped |
| T05 | trace_network | `bus`, `mode` (upstream / downstream / path_to_source / neighbors), `max_depth?` | buses, elements, downstream kW/kvar totals; warns if meshed |
| T06 | set_regulator_tap | `regulator`, `tap` | limits from engine; delta |
| T07 | add_capacitor | `bus`, `kvar` | kV, phases, connection, unique `ai_` name; delta |
| T08 | add_reactor | `bus`, `kvar` | same as T07 |
| T09 | remove_shunt | `name` | delete if `ai_`-named, disable if drawn; delta |
| T10 | add_der | `bus`, `kw`, `pf?` | kV, phases, `ai_` name; delta |
| T11 | assign_loadshape | `profile` (enum), `loads` (`all` or names) | resolves profile; delta |
| T12 | query_qsts_result | `metric`, `bus?`, `hour?` | reads stored QSTS result |
| T13 | run_fault_study | `bus`, `fault_type` (3ph / slg / ll / llg) | per-phase fault current |
| T14 | run_skill | `skill` (enum from registry), `params` | the whole workflow |

**Skills:**

| ID | Skill | Why it is not a tool | LLM supplies | Mutates |
|---|---|---|---|---|
| K1 | overvoltage_mitigation | rule ladder (tap → reactor → capacitor reduction) under a safety gate | `bus?` | yes |
| K2 | voltage_violation_analysis | severity classes, root-cause rules (topology, downstream load, regulator state), candidate what-ifs ranked | `scope?` | no |
| K3 | capacitor_placement_optimization | PSO over (bus, kvar), constraints, verification | `objective`, `max_total_kvar`, `max_banks`, `apply` | optional |
| K4 | daily_voltage_study | assign profile → time-series solve → violation windows → worst case | `profile`, `hours`, `step_minutes` | no |
| K5 | der_hosting_capacity | binary search of max DER size under two load scenarios + limiting factor | `bus`, `size_kw?` | no |

K5 makes the paper's headline use case ("impact of 2 MW PV at bus 675") first-class. In the paper it is only a use case; as a skill it has real search logic.

### 1.7 Layering (keeps the repo invariants)

- **L0 Engine** — `opendssdirect`, touched only inside `CircuitSession` / designer engine.
- **L1 Primitives** — Qt-free typed functions on `CircuitSession` (or `core/ops/` if it grows too large): `add_shunt`, `set_tap`, `trace`, `checkpoint`, `revert`, `apply_and_solve`, ...
- **L2 Tools** — thin wrappers: schema + envelope + trimming (`mcp_server/tools.py`). No logic.
- **L3 Skills** — `core/skills/`. Call L1 directly (same code the tools wrap, so numbers are identical; avoids `core` importing `mcp_server`).
- **L4 Orchestration** — digest, skill catalog, system prompt, the single dispatcher `execute_session_tool`.

### 1.8 Decisions (change here if you disagree)

- **Mutation policy:** fix skills apply; analysis skills revert. Every applied change sets `READY_AI_MODIFIED` and refreshes the snapshot. The drawing stays the source of truth; recompiling it discards AI changes (confirm in S01).
- **Lock policy:** a skill holds `ENGINE_LOCK` for its whole run, with a time budget, a cancel flag, and a plain-callable progress callback (no Qt in core). S02/S06b must check that a long hold cannot freeze the GUI thread.
- **Determinism:** fixed seeds, stable sort order, named constants, no wall-clock-dependent results (a time budget may stop a search early, and the report must say so).
- **Tool profiles:** `in_app` (AI dock: no load/solve) vs `standalone` (stdio MCP for external clients, which have no GUI and DO need load/solve). Decided in S09.
- **Compact profile for local models:** tools get a `tier` (core / extended); Ollama gets core only. Proposed core: T01, T02, T03, T05, T14. Final call in S19 using `benchmark_ollama.py`.

---

## 2. STANDING RULES (read these in every step)

1. Do exactly ONE step. Do not start the next.
2. If reality contradicts this plan, STOP. Write it under BLOCKERS in FINDINGS.md. Do not improvise a workaround.
3. Repo invariants (AGENTS.md): `CircuitSession` is the only place that loads/solves; every engine touch holds `ENGINE_LOCK`; no Qt in `core/` and `mcp_server/`; no `opendssdirect` in `mcp_server/`; voltage limits come from `core/models.py` (`V_VIOLATION_LOW/HIGH`), never hard-coded; ONE dispatcher (`execute_session_tool`); `.kilo/` is ignored; code and docs in separate commits.
4. Every new tool/skill ships with tests, plain-words errors with a `hint`, no silent failures, and LLM-facing trimming through the existing `model_facing_result()` pattern (derived by omission).
5. No number reaches the LLM that did not come from an engine result. No circuit-specific numbers hard-coded. Tunable values live in named constants with a one-line comment.
6. No new third-party dependency without asking the user.
7. Apply the Tool / Skill Admission Tests (1.4). If something fails its test, do not build it; record why in FINDINGS.md.
8. **Finish ritual (code steps):**
   - Run `.\.venv\Scripts\python.exe -m pytest`. The test count must not decrease.
   - Run `.\.venv\Scripts\python.exe main.py --selfcheck circuits\13Bus\IEEE13Nodeckt.dss`. Output must be unchanged (16 buses, 38 elements, 3466.0 kW, 112.4 kW losses, PASS).
   - Update the status row and add a short section in FINDINGS.md: files touched, test counts before → after, surprises.
   - Do not commit code and docs together. Stop.
9. Never edit this plan file. A correction or contradiction goes under BLOCKERS in FINDINGS.md; the human updates the plan.

---

## STEP G1 — Draw and edit reactors in the editor (Template G, optional, last)

**Requires:** the S03 review (no other step)
**Also read:** 4.1 (Template G), 4.3 (row G1)
**Goal:** a Reactor is a drawn / designer / compiler / importer element with a symbol and
property docs, so the editor can show and edit one the way it shows a Capacitor. No tool or
skill needs this — `add_reactor` (T08) works on the engine alone. G1 is optional and blocks
nothing; it exists so the paper's "draw a reactor" use case is not a passthrough-only feature.

**Do:**
0. Housekeeping (FINDINGS.md only): mark G1 DONE, note the plan revision.
1. From FINDINGS (S02 matrix), state what already exists for a reactor and what is missing.
   Build only what is missing.
2. Pick the closest existing element (Capacitor) and state why.
3. List every file that path touches: `core/registry.py`, `core/designer/model.py`,
   `core/designer/compiler.py`, `core/designer/importer.py`, `core/designer/validate.py`,
   `app/symbols.py`, `app/properties.py`, `core/property_docs.py`, `app/palette.py`, tests.
4. Replicate the Capacitor path for Reactor. Mirror the existing element's tests.
5. Round-trip check: a drawn reactor survives save/open project JSON and `.dss` import.
   Test it.
6. Finish ritual: selfcheck unchanged, test count up, separate code and docs commits.
   Add a `G1` row and a short section to FINDINGS.md. Update the S03 gap list: item becomes
   READY, and name the steps it unblocks (none — it unblocks nothing).

**Don't:** add an LLM tool or skill. Change any value the GUI displays.

---

## 3. RUN ORDER AND DEPENDENCIES

**Global rule:** every build step also requires that the user has reviewed the S03 gap list (done). S01 to S03 are DONE as of plan revision 2.

| Phase | Step | Requires | What it delivers |
|---|---|---|---|
| A. Audit (DONE) | S01 | none | AI surface audit |
| | S02 | S01 | engine + element capability matrix |
| | S03 | S01, S02 | feasibility matrix + GAP LIST |
| B. Foundations | G4 | none | transformer loading % in Qt-free core (size S) |
| | S04 | S01 (G4 first is recommended) | auto-context digest, replaces 4 tools |
| | S05 | S02 | checkpoint / revert / auto-solve delta |
| | S06a | S05 | skill framework, core only, dummy-skill tests |
| C. Read tools | S07 | S04 | T01 `inspect_bus`, T02 `inspect_element` |
| | S08a | S07 | T03 `find_buses`, T04 `find_elements` |
| | S08b | S07 | T05 `trace_network` (new traversal API, size M) |
| | S09 | S07, S08a, S08b | retire the 4 redundant tools from the in-app surface; introduce tool profiles |
| | S06b | S06a, S09 | `run_skill` gateway, dock progress + Cancel, result trimming, lock policy |
| D. Equipment and core skills | S10 | S05 | T06 to T09, wrapping primitives that already exist |
| | S14 | S06b | K1 `overvoltage_mitigation` migrated |
| | S15 | S06a, S08b | K2 `voltage_violation_analysis` |
| | S16 | S06a, S10 | K3 `capacitor_placement_optimization` |
| E. Engine reach and gated items | G5 | S05 | fault study and time series callable under `ENGINE_LOCK` (size M) |
| | S13 | G5 | T13 `run_fault_study` |
| | S12 | S05 | profiles data + runtime `daily=` primitive; T11 only if it passes the admission re-check |
| | S11 | S05 | runtime Generator primitive + T10 `add_der` |
| | S17 | S06a, S12, G5 | K4 `daily_voltage_study` + T12 `query_qsts_result` |
| | S18 | S06a, S11 (G4 for the thermal check) | K5 `der_hosting_capacity` |
| F. Finish | S19 | S09 and every non-BLOCKED tool/skill step | system prompt, tiers, schemas |
| | S20 | S19 | evaluation harness |
| | S21 | S20 (and S22, S23 if chosen) | docs |
| Optional, GUI-only (run before S21) | S22 | S06b (S17 for QSTS export) | HTML/JSON report export |
| | S23 | S12 | custom load-profile CSV import |
| Optional, last | G1 | none | draw and edit reactors in the editor (size L, Template G). No tool or skill needs it. |

**Recommended order**

1. G4 (small, and the digest and `inspect_element` then see transformer loading from day one).
2. S04, S05, S06a.
3. S07, S08a, S08b, S09, S06b. S06b comes after S09 so that `run_skill` is registered into the tool profiles S09 introduces.
4. S10, S14, S15, S16.
5. G5, S13, S12, S11, S17, S18. G5 comes before S13 and S17 because the lock problem it solves affects both.
6. Optional S22, S23, then S19, S20, S21.
7. G1 only if you want reactors to be drawable.

The final tool count may be 13 instead of 14 if T11 fails the admission re-check in S12. Step ids are not renumbered beyond the a/b splits and the new G4/G5.

---

## STEP S01 — Audit the current AI surface (read-only)

**Requires:** nothing
**Also read:** 4.2 (FINDINGS skeleton)
**Goal:** record exactly how the AI layer works today. No code changes.

**Do:**
1. Create `docs/ai_redesign/FINDINGS.md` from the skeleton in section 4.2.
2. For each current tool (`load_circuit`, `solve_powerflow`, `get_all_bus_voltages`, `load_solve_getvoltages`, `mitigate_overvoltage`): where it is defined, where its schema is produced, and every caller (AI only? GUI? stdio MCP clients? tests?).
3. List exactly what the AI receives each turn without calling any tool (`SYSTEM_PROMPT`, `turn_context_hook`, `_canvas/current.dss`, readiness state). Give file:line.
4. Map how tool schemas reach each provider (`get_ollama_tools_for_session`, `groq_utils`, `gemini_utils`, `docs/mcp_schemas.json`). One source of truth or several?
5. Describe `execute_session_tool` (dispatch, lock use), `model_facing_result` (trimming), and the round/call ceilings.
6. Describe how `mitigate_overvoltage` changes the engine: what it mutates, how the whole-circuit safety gate works, whether it can roll back, how `READY_AI_MODIFIED` and `refresh_snapshot` get triggered.
7. Estimate per-turn prompt cost in characters: system prompt + tool schemas + context.
8. List everything in `core/skills/` and every test file that touches the AI layer (names and test counts).

**Don't:** edit code, tests, or any doc except FINDINGS.md.
**Done when:** FINDINGS.md has an S01 section (80 lines max) answering 2–8 with file:line references; status S01 = DONE.

---

## STEP S02 — Audit engine and element capabilities (read-only)

**Requires:** S01
**Also read:** 1.8 (lock policy)
**Goal:** know what the engine and element layer can already do. No code changes.

**Do:**
1. List every public `CircuitSession` method: signature plus one line.
2. In `core/designer/engine.py`: can `solve_timeseries()` and `fault_study()` be reached through `CircuitSession` under `ENGINE_LOCK` today? What do they return? Which tests cover them?
3. Build a capability matrix. Rows: Capacitor, Reactor, Transformer tap / RegControl, Generator, PVSystem, LoadShape + Load `daily=`, Monitor, line/transformer ratings (normamps/kVA). Columns: in `core/registry.py`? drawable? in designer model? emitted by compiler? read by importer? has a symbol? editable at runtime in the engine (and does existing code already do it)?
4. Where are loading % / current vs rating computed today, if anywhere?
5. Is there a usable connectivity graph (`core/designer/connectivity.py`, networkx) for upstream/downstream tracing? Are the sample feeders radial?
6. Checkpoint/revert options: what is the cheapest reliable way here (re-compile from the drawing? replay of commands? engine save/restore)? Time it on IEEE-13 and say how it scales.
7. Lock risk: which paths take `ENGINE_LOCK` on the GUI thread? Would a 5–60 s skill hold freeze the UI?

**Don't:** edit code, tests, or any doc except FINDINGS.md.
**Done when:** FINDINGS.md has an S02 section with the matrix and answers 2, 4–7; status S02 = DONE.

---

## STEP S03 — Feasibility matrix and gap list (read-only, then STOP)

**Requires:** S01, S02
**Also read:** 1.4 (admission tests), 1.6 (target inventory), 4.3 (candidate gaps)
**Goal:** classify every planned item and list exactly what is missing.

**Do:**
1. For every tool T01–T14 and skill K1–K5 in section 1.6, assign one status:
   `READY NOW` · `READY AFTER <step>` · `NEEDS NEW CODE (what)` · `NEEDS NEW ELEMENT (which)` · `DROP (why)`.
2. Tool necessity check: for each tool write the realistic user question that needs it and that the digest cannot answer. No such question → mark DROP.
3. Skill check: confirm criteria (a)–(f) of the Skill Admission Test (1.4) for each skill, or say which fails.
4. Write the GAP LIST as a table: item | missing piece | size (S/M/L) | blocks which steps | suggested order.
5. Confirm or correct the run order and dependencies in section 3 (S04–S23). For each gap, name the matching entry in 4.3 (or add a new one) and say whether Template G applies.
6. End the FINDINGS S03 section with: "STOP. User must review before S04."

**Don't:** implement anything.
**Done when:** S03 section complete; status S03 = DONE. Tell the user to review the gap list and stop.

---

## STEP G4 — Transformer loading % in Qt-free core

**Requires:** the S03 review (no other step)
**Also read:** 4.3 (row G4)
**Goal:** one Qt-free source of transformer loading %, so the digest (S04), `inspect_element` (S07) and K5 show the same number as the GUI badge.

**Do:**
0. Housekeeping (docs only, FINDINGS.md): make the status table match plan revision 2. Replace the S06 row with S06a and S06b, the S08 row with S08a and S08b, add rows G4 and G5, mark S01 to S03 DONE if they are not, and note "plan revision 2 applied".
1. Read FINDINGS S02 section 4 and the transformer-loading code in `app/overlays.py`. State why `get_element_results` returns `loading_pct = None` for transformers (S02 calls this deliberate) before changing anything. If the reason is a real limitation that the move would hide (for example a missing kVA rating or multi-winding behaviour), write it under BLOCKERS and stop.
2. Move the calculation into `core/` (no Qt) and have `CircuitSession.get_element_results` return it for transformers. `app/overlays.py` must call the core function and drop its own copy (single-implementation rule). Leave existing line loading alone. Thresholds stay named constants in one place.
3. An element with no usable rating returns `None` plus a reason, never 0.
4. Tests: capture the GUI badge values for the IEEE-13 transformers first, then assert the core value equals them; an unrated element returns None; selfcheck output unchanged.

**Don't:** change any value the GUI displays. Add an LLM tool.
**Done when:** the GUI badge and `get_element_results` agree through one function; finish ritual done.

---

## STEP S04 — Auto-context digest

**Requires:** S01, S03 (user reviewed). Running G4 first is recommended.
**Also read:** none
**Goal:** replace the four redundant tools with free, automatic context.

**Do:**
1. Check what `turn_context_hook` injects today. Reuse it; do not build a second channel.
2. Add `core/ai_context.py` (Qt-free): `build_grid_digest(session) -> dict` and `format_digest(dict) -> str`.
3. Digest content: readiness state; bus/element counts; source bus + kV; total load kW/kvar; losses kW; min and max voltage (pu, bus, phase); violations (bus, pu, severity) capped at 10 sorted by deviation plus "+N more"; regulators and tap positions; capacitors/reactors (name, bus, kvar, state); DER total if any; overloaded elements capped at 5 if ratings are known; validation warning count; profile in use; whether a QSTS result exists.
4. Hard size cap (about 2.5 KB). It must not grow with circuit size beyond the caps. Voltage limits and severity come from `core/models.py`.
5. Wire it into the existing hook. Rebuild it after every mutation.
6. Tests: IEEE-13 digest matches reference (min 0.9608 at 611, max 1.056 at rg60, 112.4 kW); a 2,000-bus synthetic digest stays under the cap.

**Don't:** remove any tool yet. Add any tool.
**Done when:** the AI receives the digest every turn; tests pass; finish ritual done.

---

## STEP S05 — What-if checkpoint and auto-solve delta

**Requires:** S02
**Also read:** none
**Goal:** one safe primitive for "change something, solve, report, maybe undo".

**Do:**
1. In `CircuitSession` (or `core/ops/`) add `checkpoint() -> token`, `revert(token)`, `commit(token)`, and `apply_and_solve(change) -> Delta`. Use the method S02 found cheapest and reliable. If `mitigate_overvoltage` already has rollback logic, lift it here instead of rewriting.
2. `Delta` (small): changed items; before and after {min_v, max_v, violation count, losses kW}; top 10 affected buses (before pu, after pu); new_violations; cleared_violations.
3. All of it holds `ENGINE_LOCK`. Any applied change marks the session AI-modified (feeds `READY_AI_MODIFIED`) and triggers the snapshot refresh.
4. Tests: apply then revert reproduces the original solution (voltages within 1e-9, selfcheck numbers unchanged); nested checkpoints; failure mid-change reverts cleanly.

**Don't:** add LLM-facing tools. Change selfcheck output.
**Done when:** tests prove revert is exact; finish ritual done.

---

## STEP S06a — Skill framework (core only)

**Requires:** S05
**Also read:** 1.5 (tools vs skills, `SkillReport`), 1.8 (lock policy, determinism)
**Goal:** the skill layer in Qt-free `core/`, structurally different from tools. No LLM, no GUI and no MCP in this step.

**Do:**
1. `core/skills/base.py`: `Skill` ABC with `id`, `title`, `when_to_use` (one line), `params_model` (pydantic), `mutates: bool`, `run(ctx, params) -> SkillReport`. `SkillReport` per section 1.5.
2. `core/skills/context.py`: `SkillContext` giving the skill the session primitives, `checkpoint/revert/commit`, `progress(msg, frac)` callable, `cancelled()` flag, and a time budget (default shorter than the provider turn budget, e.g. `TURN_TIME_BUDGET_S` = 300 s on Groq per the brief, so a skill finishes and reports before the turn is cut off; confirm the real value from S01). No Qt.
3. `core/skills/registry.py`: `register`, `get`, `catalog_text()` (one line per skill, injected into the system prompt later, in S19).
4. Tests with a dummy skill defined in `tests/`: report shape; the time budget stops a long skill and the report says so; cancel; exception gives a plain-words error and a revert; two runs give identical reports.

**Don't:** touch `mcp_server/`, `app/` or `tools/`. Migrate or move `core/skills/overvoltage_mitigation.py` (S14); put the new modules beside it.
**Done when:** a dummy skill runs through registry, context and report with tests green; finish ritual done.

---

## STEP S06b — `run_skill` gateway, dock progress, lock policy

**Requires:** S06a, S09
**Also read:** 1.5 (tools vs skills), 1.8 (lock policy, tool profiles)
**Goal:** the LLM reaches skills only through one gateway tool; the GUI shows progress and can cancel.

**Do:**
1. `mcp_server`: ONE tool `run_skill(skill, params)`; `skill` is an enum from the registry. Register it in both tool profiles from S09 (`in_app` and `standalone`; the standalone server passes a no-op progress callback). Skills are never registered individually.
2. The dispatcher passes the skill a progress callback. The dock shows progress and a Cancel button that sets the cancel flag. No Qt in `core/` or `mcp_server/`.
3. Add `model_facing_result` trimming for `SkillReport` (derived by omission; the full report stays for the GUI).
4. Apply the lock decision from S02: hold `ENGINE_LOCK` for the whole run unless S02 showed a GUI freeze risk; if so, implement the fallback it recommends. Test that the GUI thread is not blocked beyond the documented bound while a long dummy skill runs; if an automated GUI test is impractical, record a manual check in FINDINGS.
5. Tests: the dummy skill end to end through `run_skill` (schema enum, trimming, cancel, time budget), and the guard test "no skill id appears as a top-level tool name" in both profiles.

**Don't:** migrate `mitigate_overvoltage` (S14). Add a real skill.
**Done when:** a dummy skill runs end to end through `run_skill` with visible progress and a working Cancel; finish ritual done.

---

## STEP S07 — Inspect tools: `inspect_bus`, `inspect_element`

**Requires:** S04
**Also read:** 1.6 (rows T01, T02)
**Goal:** targeted read-only lookups that the digest cannot answer.

**Do:**
1. Implement T01 and T02 as primitives on `CircuitSession` (read the live solved state; no re-solve), then thin wrappers in `mcp_server/tools.py` with typed schemas and the envelope.
2. T01: per-phase pu and kV, base kV, connected elements, violation severity.
3. T02: class, terminal buses, enabled, key properties (use `core/registry.py` and `core/property_docs.py`), P/Q/I, loading % when a rating exists, tap for regulators, kvar and state for capacitors/reactors.
4. Unknown name → `hint` with up to 3 close matches (difflib). Result trimmed under 1.5 KB.
5. Tests including the unknown-name hint and IEEE-13 reference values.

**Don't:** touch the old four tools yet.
**Done when:** both tools return correct trimmed results; finish ritual done.

---

## STEP S08a — Query tools: `find_buses`, `find_elements`

**Requires:** S07
**Also read:** 1.6 (rows T03, T04)
**Goal:** filtered lookups the LLM cannot do reliably from a text dump.

**Do:**
1. T03 `find_buses` and T04 `find_elements`: filters per section 1.6, sorted, hard `limit` (default 20, max 50), response says if truncated.
2. Primitives on `CircuitSession` / `core/ops`; wrappers in `mcp_server/tools.py`.
3. Tests on IEEE-13: filter combinations, limit and truncation, unknown-name hint.

**Don't:** return unbounded lists. Build `trace_network` (S08b).
**Done when:** two tools pass tests; finish ritual done.

---

## STEP S08b — Query tool: `trace_network`

**Requires:** S07
**Also read:** 1.6 (row T05)
**Goal:** graph tracing the LLM cannot do from a text dump. S03 sized this as M because no traversal API exists yet.

**Do:**
1. Build the traversal on `CircuitSession` from the connectivity already in the repo (`core/designer/connectivity.py`, networkx). Modes: upstream, downstream, path_to_source, neighbors; optional `max_depth`. Return buses, elements, and total downstream kW/kvar. If the graph is meshed or has islands, return a `warning` rather than guessing.
2. Check it on circuits loaded from `.dss`, not only drawn ones. Passthrough elements that connect buses (for example imported reactors) must either appear in the graph or be reported as untraced.
3. Wrapper in `mcp_server/tools.py`; result capped and trimmed.
4. Tests on IEEE-13: downstream of 671 includes 680, 684, 675, 692, 611, 652 (confirm against the actual circuit before asserting); the regulator/transformer path to the source; unknown-bus hint; a synthetic meshed graph returns a warning.

**Don't:** return unbounded lists.
**Done when:** the tool passes tests; finish ritual done.

---

## STEP S09 — Retire the redundant tools from the LLM surface

**Requires:** S07, S08a, S08b (replacements exist)
**Also read:** 1.8 (tool profiles)
**Goal:** the AI dock no longer sees `load_circuit`, `solve_powerflow`, `get_all_bus_voltages`, `load_solve_getvoltages`.

**Do:**
1. Re-read the S01 caller list. Do NOT delete `CircuitSession` methods or anything the GUI uses. This step changes what the LLM is *shown*, not what the code *can do*.
2. Add a tool-profile concept to the registration: `in_app` and `standalone`. The AI dock uses `in_app` (without the four). The stdio MCP server (`python -m mcp_server`) keeps `standalone` including the four, because external MCP clients have no GUI to load or solve for them.
3. Remove all mention of the four from `SYSTEM_PROMPT` and from every provider schema builder. Regenerate `docs/mcp_schemas.json` for both profiles.
4. Tests: `in_app` exposes none of the four; `standalone` still exposes them; existing GUI paths still pass.

**Don't:** remove `mitigate_overvoltage` yet (S14).
**Done when:** the in-app AI answers "what is the voltage at 634?" using digest or `inspect_bus`, no solve call; finish ritual done.

---

## STEP S10 — Equipment tools: shunt and tap

**Requires:** S05
**Also read:** 1.6 (rows T06 to T09)
**Goal:** manual what-if control that returns a delta automatically.

**Do:**
1. T06 `set_regulator_tap(regulator, tap)`, T07 `add_capacitor(bus, kvar)`, T08 `add_reactor(bus, kvar)`, T09 `remove_shunt(name)`.
2. S02 found these `CircuitSession` primitives already exist and are used by `mitigate_overvoltage`: `list_capacitors`, `set_capacitor_state`, `ensure_reactor`, `set_reactor_state`, `list_regulators`, `set_regulator_taps`, `set_regulator_enabled`, `freeze_regulator_control`. Wrap them; do not re-implement. The new code is only: creating a capacitor, the `remove_shunt` delete/disable logic, and the `apply_and_solve` wiring.
3. The LLM supplies only bus and kvar. Code derives kV, phases, connection, and a unique `ai_`-prefixed name. Tap limits come from the regulator itself.
4. Every call goes through `apply_and_solve` and returns the `Delta`. `remove_shunt` deletes `ai_` elements and disables drawn ones. Reactors imported from a `.dss` live in passthrough and are not drawn: disable them with `set_reactor_state` and say so in the result; check that this works.
5. Plain-words errors with hints (unknown bus, tap out of range with the allowed range, kvar over the sanity cap, which is a named constant).
6. Tests: add then remove restores the original solution; tap out-of-range rejected; selfcheck unchanged.

**Don't:** add skills. Draw or edit reactors in the editor (optional gap G1; T08 works on the engine and does not need it).
**Done when:** four tools pass tests; finish ritual done.

---

## STEP S11 — DER tool: `add_der`

**Requires:** S05
**Also read:** 1.6 (row T10)
**Goal:** "what if I add X kW of PV at bus Y". Gate met per S02/S03: Generator and PVSystem are already supported in registry, designer model, compiler, importer and symbols. Only a runtime primitive is missing, and this step builds it (gap G2).

**Do:**
1. Add a `CircuitSession` primitive that creates and removes an `ai_`-named Generator at runtime under `ENGINE_LOCK` (today only raw `Text.Command` strings touch generators). Use a Generator at fixed kW and pf (steady-state snapshot), not PVSystem: S02 found PVSystem kv/connection can only be read through `Properties` (no iterator getters), which is the more fragile path.
2. T10 `add_der(bus, kw, pf?)` through `apply_and_solve`; code derives kV and phases.
3. Tests: add then remove restores the solution; overvoltage appears for a large kW on a weak bus (assert on a computed case, not a magic number); the element is engine-only and marks the session AI-modified.

**If the premise turns out wrong** (the primitive needs designer changes after all): record BLOCKED and use Template G (4.1).
**Done when:** tool passes tests; finish ritual done.

---

## STEP S12 — Load shapes: profiles data + runtime assignment

**Requires:** S05
**Also read:** 1.4 (Tool Admission Test), 1.6 (row T11)
**Goal:** give the paper's Profile Library a code-side home and a runtime way to assign a daily profile to loads. Gate met per S02/S03: `LoadShapeSpec`, compiler and importer already support load shapes. Missing are the runtime assignment and the profile data (gap G3).

**Do:**
1. `core/profiles.py` plus a `profiles/` data folder with 6 synthetic daily shapes (hourly, normalized): residential, commercial_office, industrial, data_center, solar_generation, peak_stress. Label them "synthetic, illustrative"; do NOT claim NREL provenance. Add the folder to `PowerCopilot.spec` datas. The profile registry must list profiles from the folder at call time (no hard-coded list) so S23 can add user profiles later.
2. Runtime primitive on `CircuitSession`: create the shape and set `daily=` on named loads under `ENGINE_LOCK`, then re-solve. Reuse the compiler's shape formatting so a runtime shape equals a compiled one.
3. **Admission re-check before building T11.** In a snapshot solve, standard OpenDSS ignores `daily=` shapes, so the delta of `assign_loadshape` may be empty. Confirm this in the engine. If it is empty and K4 (S17) assigns profiles itself and reverts, a standalone T11 fails Tool Admission Test (e): either write the realistic user question that needs it, or record DROP T11 in FINDINGS, keep the registry and the primitive (K4 and S23 need them) and skip item 4.
4. Only if T11 survives: `assign_loadshape(profile, loads)`; `profile` is an enum from the registry (names and one-line descriptions appear in the schema, so no "list profiles" tool is needed), `loads` is `all` or names. Through `apply_and_solve`; return the `Delta` and say plainly when voltages only change in a time-series study.
5. Tests: each profile loads; assigning to an unknown load gives a hint; revert restores; a profile file dropped into the folder appears in the registry without a code change.

**Don't:** build custom-CSV upload (S23). Build a "list profiles" tool.
**Done when:** profiles and primitive pass tests, and T11 is either built or recorded as DROP with a reason; finish ritual done.

---

## STEP G5 — Fault study and time series reachable under the engine lock

**Requires:** S05
**Also read:** 1.8 (lock policy), 4.3 (row G5)
**Goal:** `fault_study()` and `solve_timeseries()` can be called through `CircuitSession` by code that already holds `ENGINE_LOCK`: the tool dispatcher (`execute_session_tool`) now, skills later.

**Why this is its own step:** S02/S03 found that `on_engine_thread` refuses callers that already hold the lock, and every AI tool call and every skill holds it. Done carelessly this either deadlocks or breaks the GUI's own use of the designer engine.

**Do:**
1. From FINDINGS (S02 items 2 and 7), restate exactly what `on_engine_thread` refuses and why, and which GUI/designer paths rely on that refusal.
2. Write the chosen approach in FINDINGS before coding, with a short reason it is safe. Prefer running the same OpenDSS calls directly inside a `CircuitSession` method while the lock is held (the way the other session primitives work), leaving the designer worker path untouched for the GUI. Do not weaken the refusal for existing GUI callers. If the only workable approach releases and re-acquires the lock, say so and stop for the user's decision.
3. Add the two session methods. Fault: bus and fault type (3ph, slg, ll, llg); returns per-phase fault current (kA) and the bus voltage during the fault. Time series: hours and step minutes; returns the full result to code (S17 stores it; it is never sent to the LLM).
4. Both must leave the circuit exactly as found: fault object removed, solve mode and time settings restored. Prove it with the S05 checkpoint/revert.
5. Tests: callable from code holding `ENGINE_LOCK` (simulate the dispatcher); a worker thread calling while another holds the lock waits and then succeeds (use a timeout so a deadlock fails the test instead of hanging); results equal the designer engine's own numbers on IEEE-13; circuit unchanged afterwards.

**Don't:** add LLM tools (S13) or skills (S17). Change selfcheck output.
**Done when:** both calls work under the lock and no deadlock test fails; finish ritual done.

---

## STEP S13 — Fault tool: `run_fault_study`

**Requires:** G5
**Also read:** 1.6 (row T13)
**Goal:** expose the fault study as one atomic tool.

**Do:**
1. Confirm that G5's session method works when called from inside `execute_session_tool` (which holds `ENGINE_LOCK`). If it does not, stop and record it under BLOCKERS; do not redo G5 here.
2. T13 `run_fault_study(bus, fault_type)` with `fault_type` in 3ph, slg, ll, llg. Return per-phase fault current (kA) and the bus voltage during the fault. Trimmed.
3. Tests against a hand calculation (`tools/verify_hand_calc.py` style), IEEE-13 source bus plus one downstream bus.

**Don't:** build fault screening across all buses (possible later skill).
**Done when:** tool passes tests; finish ritual done.

---

## STEP S14 — Skill K1: migrate `overvoltage_mitigation`

**Requires:** S06b (S10 optional)
**Also read:** 1.5 (`SkillReport`), 1.8 (mutation policy)
**Goal:** the existing logic becomes a real skill. Behaviour must not change.

**Do:**
1. Before touching anything, capture golden outputs of the current function on 2 or 3 overvoltage cases (the IEEE-13 `rg60` case plus a modified one).
2. Wrap the existing logic as `core/skills/overvoltage_mitigation.py` implementing `Skill`. Return a `SkillReport` (steps taken, before/after, `applied=true`).
3. Remove `mitigate_overvoltage` from the in-app tool list; the LLM reaches it only through `run_skill`. Update `model_facing_result` and the system-prompt catalog.
4. Only refactor internals onto S05/S10 primitives if the golden outputs stay identical. Otherwise leave the algorithm alone.
5. Tests: golden equality; guard test still passes; old tests pass (wiring changes only).

**Done when:** golden outputs match before and after; finish ritual done.

---

## STEP S15 — Skill K2: `voltage_violation_analysis`

**Requires:** S06a, S08b
**Also read:** 1.4 (Skill Admission Test), 1.6 (row K2)
**Goal:** classify violations, find root causes, rank fixes by trial.

**Do:**
1. Severity bands as named constants in `core/models.py`: deviation beyond the violated limit, severe over 3%, moderate 2–3%, minor under 2% (the paper's bands; the exact meaning of "deviation" is my reading, so keep the constants easy to change).
2. Root cause per violating bus, rule-based: distance from source (via `trace_network` logic), downstream load, regulator at tap limit, capacitor state, DER present. Output a cause label plus the evidence numbers.
3. Candidate fixes (tap step, capacitor, reactor, DER curtail where it applies): trial each with `checkpoint → apply_and_solve → revert`, rank by violations cleared then losses.
4. Return a ranked list and a `next_skill` suggestion (`capacitor_placement_optimization` or `overvoltage_mitigation`). `mutates=false`; the circuit is untouched afterwards.
5. Tests: IEEE-13 base case (0.9608 at 611 is within limits, so assert on a modified case with a real violation); circuit identical after the run.

**Done when:** report is deterministic and the circuit is unchanged; finish ritual done.

---

## STEP S16 — Skill K3: `capacitor_placement_optimization`

**Requires:** S06a, S10
**Also read:** 1.6 (row K3), 1.8 (determinism)
**Goal:** the paper's PSO skill, deterministic and safe.

**Do:**
1. Params: `objective` (violations, losses, or both, default both), `max_total_kvar`, `max_banks`, `candidate_buses?`, `apply` (default true).
2. Steps: baseline from the digest; candidate bus selection (undervoltage or high downstream load; exclude buses at or over the high limit); standard bank sizes as a named list; PSO over (bus index, size index) for up to `max_banks`; fitness = violation penalty + overvoltage penalty + losses; fixed seed constant.
3. If the search space is under about 500 combinations, use exhaustive enumeration instead (exact and cheaper). Record which method ran.
4. Evaluate every candidate with `checkpoint → apply_and_solve → revert`. Respect the time budget and cancel flag; report if stopped early.
5. Verification: re-apply the best, solve, confirm no new violations. If `apply=false`, revert and return the recommendation only.
6. Report: method, evaluations, best-per-iteration history (compact), placements, before/after.
7. Tests: determinism (two runs identical); no new overvoltage; revert when `apply=false`.

**Don't:** add a PSO library. Use plain Python or numpy if already installed.
**Done when:** tests pass; finish ritual done.

---

## STEP S17 — Skill K4: `daily_voltage_study` + `query_qsts_result`

**Requires:** S06a, S12, G5
**Also read:** 1.6 (row K4 and T12)
**Goal:** the paper's 24-hour study as a skill, plus a drill-down tool.
**Precondition:** step G5 is done, so `solve_timeseries()` is callable through `CircuitSession` while `ENGINE_LOCK` is held. If it is not, STOP and record it under BLOCKERS.

**Do:**
1. Add a `QstsResultStore` in code (full time series stays in code, never sent to the LLM; the GUI can read it later).
2. Skill params: `profile` (enum), `hours` (default 24), `step_minutes` (default 60), `loads` (default all). Profiles are hourly (S12): for `step_minutes` other than 60, interpolate linearly and say so in the report. Steps: checkpoint → assign profile → `solve_timeseries()` → store → detect violation windows per bus (first step, last step, duration) → worst bus and hour → min/max voltage, energy and loss kWh, peak-demand hour → revert the load assignment. `mutates=false`.
3. T12 `query_qsts_result(metric, bus?, hour?)` reads the store (min, max, at_hour, violations, losses). Empty store → `hint`: "run daily_voltage_study first".
4. Tests: IEEE-13 residential profile produces a stable summary; second run identical; revert verified.

**Done when:** skill and tool pass tests; finish ritual done.

---

## STEP S18 — Skill K5: `der_hosting_capacity`

**Requires:** S06a, S11 (G4 for the thermal check)
**Also read:** 1.4 (Skill Admission Test), 1.6 (row K5)
**Goal:** answer "impact of X MW at bus Y" and "how much can bus Y host".

**Do:**
1. Params: `bus`, `size_kw?`, `kind` (default PV/generator). Two scenarios as named constants: minimum load (default 30% of peak; this is a screening assumption the user should review) and peak load. If a scenario is set through a global engine setting (for example the load multiplier), checkpoint/revert must restore it; test that.
2. With `size_kw`: impact mode. Report voltage change at the most affected buses, new violations, reverse power flow at the source if detectable.
3. Without `size_kw`: binary search for the largest DER kW with no voltage violation (and no thermal overload if ratings exist) in both scenarios; report the limiting bus/element and scenario. Search ceiling is a named constant. The search assumes violations only get worse as size grows, which regulators can break: after the search, spot-check three sizes above the answer; if any of them is violation-free, report the result as "approximate, non-monotonic" and say so.
4. Verify at the answer, then revert (`mutates=false`).
5. Tests: monotonic (a bigger DER never fixes a violation it caused); deterministic; circuit unchanged afterwards.

**Don't:** claim IEEE 1547 compliance. State "steady-state voltage screening only", as the paper does.
**Done when:** tests pass; finish ritual done.

---

## STEP S19 — System prompt, schemas, tool profiles

**Requires:** S09 and every tool/skill step that is not BLOCKED
**Also read:** 1.8 (tool profiles, compact profile)
**Goal:** the LLM gets a short, correct instruction set.

**Do:**
1. Rewrite `SYSTEM_PROMPT`: it already has the digest, so never ask to load or solve; numbers only from the digest or tool results; when to use a tool vs `run_skill`; after a mutation say what changed and that the circuit is now AI-modified; keep answers short.
2. Inject `catalog_text()` for skills. Do not repeat tool descriptions in the prompt (the schemas carry them).
3. Add a `tier` (core / extended) to each tool. Provider profile: Groq gets all; Ollama gets core only. Measure with `tools/benchmark_ollama.py` and adjust the tiers.
4. Regenerate `docs/mcp_schemas.json`. Record the final per-turn prompt size next to the S01 estimate.
5. Re-check the round and call ceilings from S01 (per the brief: `MAX_TOOL_ROUNDS` = 1 for Ollama/Gemini, `MAX_TOOL_CALLS_PER_TURN` = 8 and `TURN_TIME_BUDGET_S` = 300 for Groq) against the new surface. With Ollama's single round, a question must be answerable by one tool call or one `run_skill`; the longest skill time budget must fit inside the Groq turn budget. Change a ceiling only with a reason recorded in FINDINGS.md.

**Done when:** one source of truth for schemas; prompt size recorded; finish ritual done.

---

## STEP S20 — Evaluation harness

**Requires:** S19
**Also read:** 1.4 (admission tests)
**Goal:** prove the redesign behaves, without flaky live-LLM tests in pytest.

**Do:**
1. Offline tests: every tool schema has typed params and a description; a size budget test for schemas + catalog + digest; golden IEEE-13 numbers; the guard test.
2. `tools/ai_routing_check.py` (extend `groq_live_check.py`): about 15 canned prompts with the expected first tool/skill (for example "what is the voltage at 634" → `inspect_bus`, "fix the undervoltage" → `run_skill` with `capacitor_placement_optimization`, "what is downstream of 671" → `trace_network`). Prints a pass/fail table. Manual, not part of pytest.
3. Check that no answer contains a number absent from the tool results of that turn (simple regex audit on the canned run).

**Done when:** table produced; finish ritual done.

---

## STEP S21 — Docs

**Requires:** S20 (and S22, S23 if you chose to run them)
**Also read:** 1.4 (admission tests)
**Goal:** documentation matches the code.

**Do:**
1. Update `README.md` AI section (include S22/S23 if they were done), `docs/ROADMAP.md`, `docs/CHECKLIST.md`, and add a `docs/verify/` guide (Goal / Do / Expect / If-differs) for the new AI surface.
2. Add the two Admission Tests (1.4) to `AGENTS.md`.
3. Docs only, in its own commit.

**Done when:** docs consistent with FINDINGS.md.

---

## STEP S22 — Optional: export AI reports from the GUI (no LLM)

**Requires:** S06b (S17 for QSTS export)
**Also read:** 1.5 (`SkillReport`)
**Goal:** keep the paper's Results Export category as a plain GUI feature. The AI never calls it.

**Do:**
1. `core/report_export.py` (Qt-free): `skill_report_to_json(report)`, `skill_report_to_html(report)` (one self-contained file: inline CSS, no external assets, every value HTML-escaped) and, if the S17 store exists, `qsts_to_csv(store)`.
2. The dock keeps the last `SkillReport` in memory. Add File > Export entries "Last AI report (HTML / JSON)" and "QSTS result (CSV)"; each is disabled when there is nothing to export. Follow the file-dialog and error-message conventions of the existing export actions (`core/export.py`, `EditorWindow`).
3. Tests: HTML escapes `<`, `&` and quotes; JSON round-trips; the empty state disables the actions.

**Don't:** add an LLM tool. Add a dependency (plain string templates only).
**Done when:** a report from a real skill run opens as a standalone HTML file; finish ritual done.

---

## STEP S23 — Optional: import a custom load profile (GUI, no LLM)

**Requires:** S12
**Also read:** 1.6 (row T11)
**Goal:** the paper's "custom CSV" profile feature, without giving the LLM any file access.

**Do:**
1. In `core/profiles.py` add `import_profile_csv(path) -> ProfileSpec`: one column of 24 hourly values, or two columns (hour, value). Reject NaN, negatives, empty files and files over a row cap (named constant) with a plain-words error. Never evaluate anything from the file. Other resolutions are a later extension.
2. Store accepted profiles in a per-user folder, following the settings/keys folder convention found in S01/S02 (do not invent a new location). The S12 registry lists built-in plus user profiles at call time, so they appear in the `assign_loadshape` and `daily_voltage_study` enums on the next turn.
3. Add File > Import load profile… (file dialog, plain-words message on failure).
4. Tests: valid CSV in both layouts; malformed rows rejected with a hint; an imported profile appears in the enum; built-in profiles are unaffected; a user profile cannot overwrite a built-in name.

**Don't:** let the LLM pass a file path anywhere.
**Done when:** an imported profile can be assigned through the AI by name; finish ritual done.

---

## 4. TEMPLATES

### 4.1 Template G — close one gap end to end

**Use for element gaps**: something that must be drawn, saved, imported and shown in the editor. After S03 only G1 qualifies, and it is optional. G2 and G3 are built inside S11/S12, and G4/G5 are full steps. Keep this template for any new element gap that appears later. One gap = one fresh agent chat.

**Kickoff prompt** (replace `<GAP>` with an id from 4.3 or from the S03 gap list):

```
Read AGENTS.md. Then open docs/ai_redesign/AI_REDESIGN_PLAN.md and read ONLY:
(1) the section "## 2. STANDING RULES", and
(2) the section "### 4.1 Template G" and the row for <GAP> in "### 4.3".
Then read docs/ai_redesign/FINDINGS.md: the status table, BLOCKERS, the S02 capability matrix, and the S03 gap-list entry for <GAP>.
Close gap <GAP> only. Follow the finish ritual. Stop. Do not start any tool or skill step.
```

**Do:**
0. From FINDINGS (S02 matrix), state what already exists for `<GAP>` and what is missing. Build only what is missing.
1. Pick the closest existing element or code path (state which and why; the 4.3 row suggests one).
2. List every file that path touches. For an element: `core/registry.py`, designer model, compiler, importer, validate rules, `app/symbols.py`, palette, `app/properties.py`, `core/property_docs.py`, tests.
3. Replicate that path for `<GAP>`. Mirror the existing element's tests.
4. Round-trip check: a drawn instance must survive save/open project JSON and `.dss` import (`core/designer/project.py`, importer). Test it.
5. If it needs a new third-party dependency, STOP (rule 6).
6. Finish ritual: selfcheck unchanged, test count up, separate code and docs commits. Add a `G-<id>` row and a short section to FINDINGS.md. Update the S03 gap list: item becomes READY, and name the steps it unblocks.

**Don't:** add an LLM tool or skill in a gap step. The dependent tool or skill step does that.

### 4.2 FINDINGS.md skeleton (created by S01)

```
# AI Redesign — Findings and Status

## Status
| Step | Status (TODO/DONE/BLOCKED/SKIPPED) | Date | pytest count before → after | Notes |
|---|---|---|---|---|
| G4 | TODO | | | |
| G5 | TODO | | | |
| S01 | TODO | | | |
| S02 | TODO | | | |
| S03 | TODO | | | |
| S04 | TODO | | | |
| S05 | TODO | | | |
| S06a | TODO | | | |
| S06b | TODO | | | |
| S07 | TODO | | | |
| S08a | TODO | | | |
| S08b | TODO | | | |
| S09 | TODO | | | |
| S10 | TODO | | | |
| S11 | TODO | | | |
| S12 | TODO | | | |
| S13 | TODO (needs G5) | | | |
| S14 | TODO | | | |
| S15 | TODO | | | |
| S16 | TODO | | | |
| S17 | TODO (needs S12, G5) | | | |
| S18 | TODO (needs S11) | | | |
| S19 | TODO | | | |
| S20 | TODO | | | |
| S21 | TODO | | | |
| S22 | TODO (optional) | | | |
| S23 | TODO (optional) | | | |
| G1 | TODO (optional, last) | | | |

## BLOCKERS
(agents: contradictions with the plan go here, then stop)

## S01 — AI surface audit
## S02 — Engine and element capabilities (includes the capability matrix)
## S03 — Feasibility matrix and GAP LIST (ends with: "STOP. User must review before S04.")
(each later step adds its own section)
```

### 4.3 Gap catalogue (after S03; sizes from the S03 gap list)

| Gap | What it really is | Size | Handled by | Blocks |
|---|---|---|---|---|
| G1 Reactor drawing | Reactor as a drawn / designer / compiler / importer element with a symbol and property docs. There is no "reactor" node type, it is not in `SUPPORTED_PREFIXES`, and imported reactors land in passthrough (they still run in solves). The engine side is done (`ensure_reactor`, `set_reactor_state`). | L | Template G (4.1); closest path to copy: Capacitor. Optional, last. | nothing. It only lets users draw and edit reactors; T08 works without it. |
| G2 DER runtime primitive | Not an element gap: Generator and PVSystem are fully supported in registry, designer model, compiler, importer and symbols. Missing: a session primitive that creates/removes one at runtime under `ENGINE_LOCK`. | S | inside S11 | S11, S18 |
| G3 Load-shape runtime primitive + profile data | Not an element gap: `LoadShapeSpec`, compiler and importer support exist. Missing: a runtime `daily=` assignment primitive and the `profiles/` data. | M | inside S12 | S12, S17, S23 |
| G4 Transformer loading % in core | Line loading already comes from `get_element_results` (`AMP_RATED_CLASSES`). Transformer loading is `None` there (deliberate, see S02 section 4) and is computed in `app/overlays.py`. | S | step G4 | digest (S04), T02 (S07), K5 (S18) |
| G5 Fault study and time series under the lock | `fault_study()` and `solve_timeseries()` exist in the designer engine, but `on_engine_thread` refuses callers that already hold `ENGINE_LOCK`, and every AI tool call and skill holds it. | M | step G5 | S13, S17 |

---

## 5. APPENDIX — Grid-Orch paper (Table II) → PowerCopilot

| Paper category (tools) | Decision | Becomes |
|---|---|---|
| Core Circuit (6): load circuit, Newton-Raphson power flow, single-bus voltage, system-wide voltage, metadata | **Replaced by code**, slimmed | digest (load, solve, system voltages, metadata) + T01, T02 |
| LoadShape (6): create, edit, delete, assign | **Kept, merged 6 → 1** | T11 (create/edit/delete have no AI-worthy use; custom CSV is a GUI feature) |
| QSTS Simulation (4): run, voltage results, loss results | **Merged** | K4 runs it; results via T12 |
| Profile Library (3): browse, built-in, NREL, custom CSV | **Kept as data, not tools** | `profiles/` + enum on T11 (S12); custom CSV import is a GUI menu action (optional S23) |
| Results Export (2): CSV/JSON export, HTML report | **Not an AI tool** (GUI feature) | JSON/PNG/SVG/.dss export already exists in the GUI; optional S22 adds HTML/JSON report export of skill and QSTS results from a menu |
| Capacitor Mgmt (3) | **Kept, merged** | T07 + shared T09 |
| Reactor Mgmt (3) | **Kept, merged** | T08 + shared T09, engine-level through `ensure_reactor` / `set_reactor_state`; drawing a reactor is optional gap G1 |
| Regulator/Tap (3): read, adjust | **Kept, merged** | T06; reading taps via digest and T02 |
| Circuit Library (2) | **Not an AI tool** (File > Open, `circuits/`) | code-only. Bundling more feeders (for example the IEEE 123-bus) is data the user must supply; no step builds it |
| Topology (1): coordinates + connectivity | **Repurposed** | T05 (connectivity for reasoning); coordinates stay GUI-only |
| Skill Invocation (3): recommend, execute, monitor | **Kept, merged 3 → 1** | T14. Catalog in the system prompt replaces "recommend"; GUI progress/cancel replaces "monitor" |
| Skills (3): capacitor placement, violation analysis, overvoltage mitigation | **All kept** | K3, K2, K1 |
| *Not in paper* | **Added** | T13 `run_fault_study` (engine already has `fault_study()`), K4 and K5 (the paper's two use cases made first-class) |

Paper tool count 36 → target 14 tools + 5 skills. The count is a result of the Admission Tests, not a goal; S03 may shrink it further.
