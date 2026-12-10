# Manual verification checklist

> **The plan of record is [`ROADMAP.md`](ROADMAP.md)** — 15 steps, each with its goal, files,
> pre-registered numbers, verify commands, *what you will see in the program*, and the condition
> that falsifies it. This file remains the PASS/PENDING tracker and the index of verification
> guides. The rows below are the original 14 steps of the pre-designer track, retained for history;
> from the designer adoption onward, follow ROADMAP.md's numbering. The historical AI log is
> `docs/ai/PROGRESS.md` (FROZEN).

**Roadmap status: steps 1-9 DONE.** Place, move, select, delete, undo, and now **wire** symbols
together - bus names are derived from what is connected.
The next step is [10 - properties](ROADMAP.md#step-10--properties): click a symbol and edit its parameters.
Note that step 5 changed a standing rule at the owner's decision: `core/designer/engine.py` and
`importer.py` now import `opendssdirect`, so that package is no longer engine-free. The app is
**PowerCopilot**.

Guides written: [`step-01-source-impedance`](verify/step-01-source-impedance.md),
[`step-02-results-extraction`](verify/step-02-results-extraction.md),
[`step-03-project-files`](verify/step-03-project-files.md),
[`step-04-autolayout`](verify/step-04-autolayout.md),
[`step-06-window-shell`](verify/step-06-window-shell.md),
[`step-07-symbols`](verify/step-07-symbols.md),
[`step-08-canvas-palette`](verify/step-08-canvas-palette.md),
[`step-09-wiring`](verify/step-09-wiring.md),
 [`step-10-properties`](verify/step-10-properties.md), [`step-13b-save-open-project`](verify/step-13b-save-open-project.md),
 [`ai-dock-in-editor`](verify/ai-dock-in-editor.md), [`step-23-wiredoubleclick`](verify/step-23-wiredoubleclick.md),
 [`step-24-per-phase-badge`](verify/step-24-per-phase-badge.md).
  Step 5 has no guide yet.
**UX track, chunk U3 — slim ETAP-style palette (R5). PASS, owner sign-off
pending.** Guide: [`palette`](verify/palette.md). Report:
[`ux_u3_report`](investigations/ux_u3_report.md). The palette is its own 64 px
dock on the right edge (3.33% of a 1920 window, 4.69% of 1366), two columns of
28 px auto-raise buttons around a 24 px icon, no border and no per-tile
background in the idle state, a light highlight on hover and a clear accent on the
armed tool, tooltips showing the element's name and nothing else, and no scroll bar
at either screen size. **"Looks right" is UNVERIFIED until the owner confirms** —
the automatic screenshots have no fonts, so every word in them is an empty box.

**Three real defects were found and fixed here, two of them serious:**
1. **Drag-and-drop never worked.** `SymbolTile.start_drag()` had no caller since
   step 8 (`b866adc`), so dragging a button onto the canvas did nothing; only
   click-to-arm worked. The old test passed anyway because it built a `QDropEvent`
   by hand and never touched a button.
2. **The whole test suite hung forever.** `scene.clear()` in a test deleted the
   window's own overlay items; the resulting `RuntimeError` reached `main`'s
   `sys.excepthook`, which raises a **modal** `QMessageBox` that never returns on
   the offscreen platform. Two full pytest runs froze at 69% before this was found.
   Suite time is now 69 s.
3. **The armed-highlight test could not fail** — it counted differing pixels
   anywhere in the grab, and passed with `set_armed` doing nothing at all. It now
   asserts the exact corner colour.

**UX track, chunk U4 — panel order, Drag/Select toggle, properties as a window.
PASS, owner sign-off pending.** Guide: [`palette`](verify/palette.md) (Checks A–I).
Report: [`ux_u4_report`](../investigations/ux_u4_report.md). The **AI Assistant is
now the rightmost panel** with the slim symbol palette directly to its left. The
`View > Panels` menu now offers exactly **Symbols, AI Assistant, OpenDSS script,
Message Log** — the AI got the checkbox the owner asked for, Properties lost its
entry because there is no Properties panel any more, and **OpenDSS script** got its
own entry when it was split out of the log's dock: the window now **opens with the
Message Log alone**, and the script is one tick away above it (Check I). A **Drag/Select** button sits at the front
of the existing top toolbar (one row, not two): the app **starts in Select**, where
a drag across empty grid draws a selection box and the pointer is a normal arrow;
click **Drag** and the same gesture pans with a hand cursor. **Properties are now a
window** opened by double-clicking an element, titled with that element's name.
Middle-drag, Space+drag, and dragging a symbol all still work in both modes.

**"Looks right" is UNVERIFIED until the owner confirms** — the automatic
screenshots have no fonts, so every word in them is an empty box.

**UX track, chunk U6 — one colour set, faint dot grid, level of detail, bus names.
PASS, owner sign-off pending.** Guide:
[`colours-and-detail`](verify/colours-and-detail.md) (Checks A–K).
Report: [`ux_u6_report`](../investigations/ux_u6_report.md).
There is now exactly **ONE** colour set, in `app/colors.py`, and nothing else in
`app/` names a colour — no theme switch, no dark palette, no `View > Theme` menu and
no saved theme setting (owner decision D3, requirement R14). The grid is **faint
DOTS**, not lines, and it disappears below 40% zoom rather than becoming a grey
wash. Every circuit stroke is **cosmetic** and 1.8 px, so lines stay the same
thickness at any zoom instead of thinning to nothing. Bus names are a constant
**9–14 screen pixels** tall (they were 5.7 px after Fit) on a subtle pill, and
nothing is drawn below 25% zoom. Below 25% a symbol is a plain dot of at least 3 px;
between 25% and 50% the shape draws but its letter does not; above 50% everything
draws. The contrast is two numbers: the circuit is **13.5:1** on the canvas and a
grid dot is **1.26:1**, so the two can never be confused.

**One blemish is reported, not fixed:** the AI Assistant panel is still dark navy
(`app/ai_dock.py:878`). That file is protected, so it needs the owner's decision.

**"Looks right" is UNVERIFIED until the owner confirms** — the screenshots have no
fonts installed, so every word is an empty box. Shapes, line weights, the dot grid
and the detail dots in them are real; the typography is not.

Suite, `--selfcheck`, hand calc and the smoke loop are all recorded in the U6
report; the suite count must never go down.

**Step 10 - properties dock.** PASS for the form, the undo steps and the live script
panel. Guide: `docs/verify/step-10-properties.md`. Two of that step's pre-registered
conditions are still open and are tracked in `docs/ROADMAP.md`: the validation halo
and Solve-disabling, and the per-validation-rule tests. Both depend on Solve existing,
which is step 11.

**Step 11 - compile, solve, results overlay.** PASS. Guide: [`step-11-solve`](verify/step-11-solve.md).
The 13-bus half of the roadmap's "You will see" needs ``File > Open`` (step 13), so it
is verified via ``--selfcheck`` rather than on screen.

**Step 13 - `File > Open` a `.dss` onto the canvas.** PASS. Guide:
[`step-13-open-dss`](verify/step-13-open-dss.md). The 13-bus opens to 40 symbols / 41
connections and solves to 16 buses / 38 elements / 3466.0 kW / 112.396 kW, matching
``--selfcheck`` with a worst per-bus delta of 1.57e-05 pu.

**Step 13b - `File > Save / Open Project`.** PASS. Guide:
[`step-13b-save-open-project`](verify/step-13b-save-open-project.md). Save is
``scene.to_circuit()`` → the step-3 serializer; Open Project is the step-3 loader
→ ``scene.load_circuit()``. Reopening the 13-bus gives the identical script text
byte for byte and solves to 16 buses / 38 elements / 3466.0 kW / 112.4 kW with
every bus within 1e-4 pu of the file-loaded result; the same holds for
``circuits\demo\two_bus_emitted.dss`` and for a hand-placed circuit (0.960856 pu,
the `verify_hand_calc.py` number). A corrupt or wrong-version file leaves the
canvas byte-identical. Unsaved state is Qt's own `QUndoStack` clean state, shown
as `[*]` in the title.
**Three real defects found and fixed at the root here:** scene stacking order
leaking into the emitted script (so a saved project was not byte-stable); a
`KeyError` from inside a symbol constructor being reported as "no shape" and
silently dropping the symbol; and relative paths breaking after any solve, which
`Path.resolve()` does *not* fix (it uses `Path.cwd()`, which `opendssdirect` has
already moved). The last closes an item the step-13 report left UNKNOWN.

**AI dock in the new editor - PASS.** Guide:
[`ai-dock-in-editor`](verify/ai-dock-in-editor.md). The blocker that stopped it is
gone: `CircuitSession` and `core/designer/engine.py` now share the one re-entrant
lock in `core/engine_lock.py` instead of holding two disjoint locks over one
process-wide OpenDSS singleton, and one AI tool call is now atomic (the
dispatcher holds that lock for the whole call). The dock is mounted as a third
right-hand tab on the editor's own session; the AI reads a snapshot of the drawing
written **inside** the existing sandbox, and whether that snapshot is current is
decided by comparing the snapshot **text** with the script panel, not by counting
undo entries; and an AI tool that leaves the engine different from the drawing
reports it instead of redrawing over the user's work. **Groq's live transport and
one tool round trip are verified by script** (`tools/groq_live_check.py`) — 16
buses, 0.9608 pu at bus 611. The **in-window experience with a real key is
UNVERIFIED** until the owner walks the hand-check list in the guide. Record:
`docs/investigations/ai_dock_report.md`; the review and its fixes are in
`docs/investigations/ai_dock_review.md` and `docs/investigations/ai_dock_fixes.md`.

**AI mutation persistence — automated PASS; real-key GUI check pending.**
Applied mutating skills and tools are adopted as ordinary drawing edits before
the AI reports completion, so a later Compile and Solve keeps the fix. Regulator
taps, shunt changes/placements, and DER placements are covered, including the
actual bus voltage for new devices. Guide:
[`ai-mutation-persistence`](verify/ai-mutation-persistence.md).

**Deliberately still future:** Ollama switched off (code kept), Gemini hidden
(code kept), the AI cannot edit the drawing, and the allowed circuits folder
does not yet work beside the packaged exe (step 15) — see 5b in
`ai_dock_fixes.md` for where the snapshot should live instead.

**S14 — `mitigate_overvoltage` is now a registered `Skill` (DONE).**
Verification guide: [`step-14-overvoltage-skill`](verify/step-14-overvoltage-skill.md).
The skill is reachable only through `run_skill`, never as a top-level tool; its
algorithm output is golden-equal to the old direct tool.

**S15 — `voltage_violation_analysis` skill K2 (DONE).**
Verification guide: [`step-15-voltage-violation-analysis`](verify/step-15-voltage-violation-analysis.md).
It classifies every violation (severity bands: minor under 2%, moderate 2–3%,
severe over 3%), names a rule-based root cause with evidence, trials tap /
capacitor / reactor / DER fixes on checkpoints and ranks them, and leaves the
circuit electrically unchanged (`mutates=false`, verified by fingerprint).

**S16 — `capacitor_placement_optimization` skill K3 (DONE).**
Verification guide: [`step-16-capacitor-placement`](verify/step-16-capacitor-placement.md).
PSO-based search with exhaustive enumeration for small spaces; standard bank sizes
(150, 300, 450, 600, 900, 1200, 1800 kvar); candidate buses by undervoltage then downstream load;
each candidate trialed checkpoint→apply_and_solve→revert; `next_skill` returns
`voltage_violation_analysis` when not verified.

**S17 — `daily_voltage_study` skill K4 + `query_qsts_result` tool T12 (DONE).**
Verification guide: [`step-17-daily-voltage-study`](verify/step-17-daily-voltage-study.md).
Time-series solve under the engine lock; 6 synthetic profiles in `profiles/`;
per-bus violation windows, worst bus/hour, energy/loss kWh; `mutates=false`
verified by fingerprint. T11 `assign_loadshape` dropped as an LLM tool (no voltage
change in snapshot mode) but its primitive retained.

**S18 — `der_hosting_capacity` skill K5 (DONE).**
Verification guide: [`docs/verify/step-18-der-hosting-capacity.md`](verify/step-18-der-hosting-capacity.md).
Impact mode + binary search, `mutates=True` — applies the evaluated DER on
success and reverts on cancel/error; thermal check at ceiling/answer/spot-check,
non-monotonic spot-check.

**S19 — System prompt, schemas, tool profiles (DONE).**
Verification guide: [`step-19-prompt-schemas`](verify/step-19-prompt-schemas.md).
`SYSTEM_PROMPT` rebuilt dynamically via `build_system_prompt()` injecting the live
skill catalog; tool tiers (core/extended); `CORE_TOOLS` (5) for Ollama, all 12
in-app tools for Groq; `docs/mcp_schemas.json` regenerated with `tier` field;
prompt size ~4.2 KB with catalog.

**S20 — Evaluation harness (DONE).**
Verification guide: [`step-20-eval-harness`](verify/step-20-eval-harness.md).
Offline admission tests (8 tests in `tests/test_s20_offline.py`); `tools/ai_routing_check.py`
manual routing diagnostic (15 prompts + number audit); golden IEEE-13 numbers
(16 buses/3466 kW/112.4 kW/0.9608 pu at 611 / 1 violation); guard test that no
skill ID is a top-level tool in either profile.

**S21 — Docs (DONE).**
Verification guide: [`step-21-docs`](verify/step-21-docs.md).
README.md AI section, ROADMAP.md, CHECKLIST.md, FINDINGS.md status table, and
AGENTS.md updated; two Admission Tests (§1.4) added to AGENTS.md.

**S22 — Export AI reports from the GUI (DONE).**
Verification guide: [`step-22-report-export`](verify/step-22-report-export.md).
`core/report_export.py` (Qt-free: `skill_report_to_json`,
`skill_report_to_html` — self-contained, inline CSS, every value
HTML-escaped — and `qsts_to_csv`); the AI dock keeps the last skill
report and emits `skill_report_stored`; File > Export gains "Last AI
report (HTML / JSON)" and "QSTS result (CSV)", disabled when there is
nothing to export. No LLM tool; no new dependency.

**Teardown crash - FIXED.** `EditorWindow.closeEvent` now stops the dock's threads,
disconnects the undo stack's signal by name (it was a lambda, which cannot be
disconnected), and clears the stack with signals blocked. The smoke loop goes
from **9 python tracebacks in 9 of 40 runs** to **0 in 0 of 40**, on both the real
Windows platform and offscreen, with exit codes `{0: 40}` and zero non-FPC
fatals. `main.py` now writes per-session `crash-<stamp>-<pid>.log` files with a
banner, newest 10 kept; `crash.log` and `startup.log` are untouched.
**Found and fixed in this step:** six element classes were imported but had no shape, so they
were logged as "not drawn" and then **dropped from the compiled script** - Solve reported
57.2 kW where the file gives 27.3 kW. Geometry ported from the OpenDSS Designer web app's
React nodes; ``NOTICE`` updated with the derivation and the full list of changes. Every
`NodeType` now has a symbol and a test asserts it. All 14 are also **placeable from the
palette** (was 6) and each has an editable properties form; the palette tiles live in a
scroll area so a growing palette cannot starve the Script/Log splitter. The cursor is an
open hand over bare canvas and left-drag there pans. **The hand is suppressed while a
tile is armed**, because a click with a tool in hand must PLACE - pan used to consume
that press and made placement impossible. The top Tools toolbar and the Help menu were
removed with their logic. Symbols and Properties are both on the RIGHT, slim, and
tabified into one group so they cannot overlap. Symbol lettering (`G`, `PV`, `51`) is
13pt bold.

|---|---|---|---|
| 0 | Recovery tag, audit, approved decisions, hygiene, docs split | **PASS** | `1d10a8f` / tag `pre-rebuild-2026-09-30` |
| 1 | Emitter: `core/builder/` model + deterministic DSS emitter — [verification guide](verify/step-01-emitter.md) | **PASS** | tag `step-1-pass` |
| 2 | Validator: the rules from the audit (no source, island, unconnected port, missing parameter, kV mismatch, duplicate names) — [verification guide](verify/step-02-validator.md) | **PASS** | tag `step-2-pass` |
| 3 | Compile from text: `CircuitSession` compiles a script string and a validated project, no file on disk (this step) — [verification guide](verify/step-03-compile.md) | PENDING | — |
| 4 | Full results extraction (per-phase V/angle, element currents/powers/losses, balance) **and `main.py --selfcheck` rewired through `CircuitSession`** with identical output | PENDING | — |
| 5 | Empty ETAP-style window shell (menus, toolbars, System Manager dock, Message Log dock, status bar, zoom slider) | PENDING | — |
| 6 | Palette + canvas (drag/drop, grid, snap, pan/zoom, move, delete, undo/redo) | PENDING | — |
| 7 | Tier 1 symbols (Source, Bus, Line, Load, Transformer, Capacitor, Generator) with ports and states | PENDING | — |
| 8 | Wiring (ports to buses, node lists, wire editing) | PENDING | — |
| 9 | Properties panel + live DSS Script panel | PENDING | — |
| 10 | Solve on a drawn circuit: Compile/Solve buttons, results overlay, tabbed tables | PENDING | — |
| 11 | `File > Open` a `.dss` in the new window (read-only rendering, BusCoords + auto fallback) | PENDING | — |
| 12 | Save/load project JSON + Export `.dss` | PENDING | — |
| 13 | Retire the old window + docs cleanup (`AGENTS.md`, `mcp_schemas.json` if needed, `PROJECT_HANDOFF.md`) | PENDING | — |

## Step 1 — Emitter (PASS)

### Pre-registered circuit — every value pinned BEFORE the emitter was written

| Item | Pinned value |
|---|---|
| Circuit name | `TwoBus` |
| Frequency | `Set DefaultBaseFrequency=60` |
| Voltage bases | `Set VoltageBases=[4.16]` + `CalcVoltageBases` (emitted after the elements) |
| Source (`Vsource.source`) | bus `SourceBus.1.2.3`, `basekV=4.16`, `pu=1.0`, `phases=3`, angle `0`, **explicit internal impedance** `R1=0.1 X1=0.5 R0=0.1 X0=0.5` Ω |
| Line (`Line.Line1`) | `SourceBus.1.2.3` → `LoadBus.1.2.3`, `phases=3`, `length=1.0`, `units=mi`, `r1=0.5 x1=0.8 r0=0.5 x0=0.8` Ω/mi → total series Z = 0.5 + j0.8 Ω, **no capacitance** (pure series) |
| Load (`Load.Load1`) | bus `LoadBus.1.2.3`, `phases=3`, `conn=wye`, **`model=1`** (constant power), `kv=4.16`, `kw=1000`, `kvar=0`, **`vminpu=0.8`** (explicit — OpenDSS's default 0.95 is too close to the expected 0.9609 to be safe), `vmaxpu=1.2` |

### Hand calculation (exact phasor, per phase — done before the emitter existed)

1. Source EMF, line-to-neutral: `E = 4160 / √3 = 2401.7766 V`.
2. Series impedance from E to the load bus: `Z = Z_source + Z_line = (0.1 + j0.5) + (0.5 + j0.8) = 0.6 + j1.3 Ω`.
3. Per-phase load (balanced 3-phase, `kvar=0`): `P = 1000/3 = 333333.33 W`, `Q = 0`.
4. Constant-power two-bus solution, `y = |V|²`:
   `y² − (E² − 2PR)·y + P²(R² + X²) = 0`
   - `E² = 5 768 533.3333`
   - `2PR = 2 × 333333.33 × 0.6 = 400 000.0` → `E² − 2PR = 5 368 533.3333`
   - `P²(R² + X²) = 1.1111111e11 × 2.05 = 2.2777778e11`
   - discriminant `= 5 368 533.3333² − 4 × 2.2777778e11 = 2.8821150151e13 − 9.1111111e11 = 2.7910039040e13`
   - `√discriminant = 5 282 995.3`
   - `y = (5 368 533.3333 + 5 282 995.3) / 2 = 5 325 764.3` → `|V| = 2307.7618 V` (LN)
   - the minus root gives `|V| = 206.9 V` (LN) — the physically meaningless low-voltage solution, rejected
5. Check by substitution: `I = 333333.33 / 2307.7618 = 144.4397 A`; `I·Z = 86.6638 + j187.7716 V`;
   `E_required = 2307.7618 + 86.6638 + j187.7716` → `|E_required| = 2401.7765 V = E` ✓ (angle +4.484°).
6. Per unit: `2307.7618 / 2401.7766 = ` **0.960856** (line-to-line 2307.7618 × √3 = **3997.16 V = 3.997 kV**).

### Pre-registered expected result

**Load-bus voltage = 0.9609 pu** (0.960856 exact), i.e. ≈ 3.997 kV line-to-line, at an angle of
about **−4.48°**. Tolerance **±1e-3 pu**. The load stays constant-power because 0.960856 > vminpu 0.8.
(Independent confirmation recorded, not used as the prediction: a scratch OpenDSS run of the emitted
script form before the emitter was written returned **0.960857 pu** at −4.484° — agreement with the
hand value to 1e-6 pu.)

### Manual verification — what the user does and what must be seen

```powershell
.\.venv\Scripts\python.exe tools\emit_demo.py
```

Expected: it prints the output path and writes `circuits\demo\two_bus_emitted.dss` (2 buses, 3
elements: 1 Vsource, 1 Line, 1 Load).

Then, in the **current** app: `File > Open` → `circuits\demo\two_bus_emitted.dss` → press **Solve**
→ click the **LoadBus** symbol → in the Inspector read **`Voltage (worst) pu`**.

Must see: toolbar status **Converged**; the diagram shows 2 buses (`SourceBus`, `LoadBus`) with one
line and one load between them; **`Voltage (worst) pu = 0.9609`** (accept 0.9599–0.9619);
`SourceBus` ≈ **0.9921 pu**; no error dialog. Note the app opens the file read-only — the `.dss` on
disk must be unchanged.

## Step 2 — Validator (PASS)

**Pre-registered before any code was written.** Every severity, code, message template, subject,
ordering rule and expected Issue list below is fixed in advance; `tests/test_validator.py` asserts
them verbatim. Files this step creates: `core/builder/validate.py`, `tools/validate_demo.py`,
`tests/test_validator.py`. Files it touches only to fix two now-stale docstring sentences (they say
validation is "the next step"): `core/builder/__init__.py`, `core/builder/emit.py`. No change to
emitter behavior, model behavior, session, GUI or MCP — nothing calls the validator yet except its
tests and the CLI helper.

### Contract

- `validate(project) -> list[Issue]`; `Issue(severity, code, message, subject)` is a frozen
  dataclass; `has_errors(issues) -> bool` is true iff any issue has severity `error`.
- **Never raises.** Argument that is not a `CircuitProject` → one `BAD_PROJECT` error, message
  `validate() needs a CircuitProject, got {type name}`, subject the type name. A malformed
  `CircuitProject` (e.g. a string in `project.buses`) → the issues collected so far plus one
  `BAD_PROJECT` error, message `could not read the project: {ExceptionType}: {message}` (exception
  text not pinned — it depends on the host), subject `project`.
- Severities: the strings `error` and `warning`.
- **Deterministic order:** rules evaluated in numeric order 1 → 11, their issues concatenated in
  that order; within a rule, model insertion order (buses in list order; source, then lines, then
  loads). Two calls on the same project return equal lists.
- Bus lookup is **case-sensitive exact**, identical to `emit.py`: every element that would make the
  emitter raise `unknown bus` is reported here as an Issue instead (the emitter itself stays
  unchanged and keeps raising).
- Case-insensitive duplicate detection (rules 4, 5) uses `str.casefold()`, mirroring OpenDSS.
- Numbers in messages are formatted like the emitter, `f"{float(v):.10g}"`; `None` or non-numeric
  values print via `repr` (e.g. `None`, `'abc'`).
- An element whose bus does not resolve (rule 2) is skipped by rules 3, 6, 8 and 9.
- kV comparisons are exact float inequality (no tolerance).

### Rules — exact code and message template (test circuits assert these verbatim)

| # | Sev | Code | Message template (worked example) | Subject | Fires when |
|---|---|---|---|---|---|
| 1 | error | `NO_SOURCE` | `project {name!r} has no source` → `project 'NoSource' has no source` | `project.name` | `project.source is None` |
| 2 | error | `UNKNOWN_BUS` | `{owner} names unknown bus {bus!r}; add it with add_bus() first`, owner = `the source` / `Line {name!r}` / `Load {name!r}` → `Line 'Line1' names unknown bus 'Ghost'; add it with add_bus() first` | `Source` / `Line {name!r}` / `Load {name!r}` | an element's bus name fails the case-sensitive exact lookup (same set of names emit.py refuses); order: source, lines, loads |
| 3 | error | `ISLAND` | `bus {name!r} is not reachable from the source` → `bus 'OrphanBus' is not reachable from the source` | `Bus {name!r}` | BFS from `source.bus` over lines whose **both** buses resolve; every bus not reached, insertion order; skipped entirely if no source or the source's bus does not exist |
| 4 | error | `DUPLICATE_BUS` | `duplicate bus name {name!r}; OpenDSS matches bus names case-insensitively` → `duplicate bus name 'loadbus'; OpenDSS matches bus names case-insensitively` | `Bus {name!r}` | a bus whose `casefold()` name was seen before; later occurrence flagged, insertion order |
| 5 | error | `DUPLICATE_ELEMENT` | `duplicate line name {name!r}; OpenDSS matches element names case-insensitively` (or `duplicate load name …`) → `duplicate line name 'LINE1'; OpenDSS matches element names case-insensitively` | `Line {name!r}` / `Load {name!r}` | later occurrence of a case-folded name within one class; lines then loads, insertion order |
| 6 | error | `BASE_KV_MISMATCH` | `Line {name!r} connects buses at different base kV ({kv1} vs {kv2}); use a Transformer, which is not available yet` → `Line 'Line1' connects buses at different base kV (4.16 vs 13.8); use a Transformer, which is not available yet` | `Line {name!r}` | a line's two resolved buses have different `base_kv`; insertion order; unresolved buses skipped |
| 7 | error | `INVALID_VALUE` | `{subject} {field} must be a positive number (got {value})` → `Line 'Line1' length must be a positive number (got 0)` | `Line {name!r}` / `Load {name!r}` | field is `None`, not an `int`/`float`, or `<= 0`. Fields checked: line `length`, `r1`, `x1` (in that order), then load `kw`, `kv`; lines before loads |
| 8 | error | `PHASE_MISMATCH` | 8a `bus {name!r} node list {nodes} does not fit its {phases} phases` → `bus 'LoadBus' node list (1, 4) does not fit its 3 phases`; 8b `{owner} has phases={p} but bus {bus!r} exposes nodes {nodes}` → `Line 'Line1' has phases=3 but bus 'LoadBus' exposes nodes (1, 4)` | 8a `Bus {name!r}`; 8b `Source` / `Line {name!r}` / `Load {name!r}` | 8a: a bus lists `nodes` outside `1..phases` (buses first, insertion order); 8b: element `phases != len(bus.node_numbers())` at a resolved bus (then source, lines, loads). `{nodes}` prints as `str(tuple)` |
| 9 | warning | `LOAD_KV_MISMATCH` | `Load {name!r} kv={load.kv} does not match bus {bus!r} base kV {bus.base_kv}` → `Load 'Load1' kv=13.2 does not match bus 'LoadBus' base kV 4.16` | `Load {name!r}` | a resolved load's `kv != bus.base_kv` (exact float); insertion order |
| 10 | warning | `NO_LOADS` | `project {name!r} has no loads` → `project 'NoLoads' has no loads` | `project.name` | `project.loads` is empty |
| 11 | error | `SELF_LOOP` | `Line {name!r} connects bus {bus1!r} to itself; a line needs two different buses` → `Line 'Line2' connects bus 'LoadBus' to itself; a line needs two different buses` | `Line {name!r}` | `line.bus1 == line.bus2` (exact, case-sensitive); insertion order |

**Rule 11 is the one rule added beyond the given list — listed separately as required:** a line
drawn from a bus back to the same bus passes rules 1–10 but is always a drawing mistake, so it gets
its own error. Nothing else was added. (`BAD_PROJECT` in the Contract is not a rule; it is the
never-raises guarantee.)

### Test circuits — definitions fixed in advance; each single-rule circuit triggers EXACTLY ONE rule

Shared parameter set unless a row says otherwise (same values as the step-1 circuit): source
`r1=0.1 x1=0.5 r0=0.1 x0=0.5 pu=1.0 phases=3`; line `r1=0.5 x1=0.8 r0=0.5 x0=0.8 length=1.0
units=mi phases=3`; load `kw=1000 kvar=0 vminpu=0.8 vmaxpu=1.2 phases=3`; buses `phases=3 nodes=()`.

**A. Circuits built by `tools/validate_demo.py` (the tests import them — one definition):**

| Circuit | Definition (plain words) | Expected Issue list, in order |
|---|---|---|
| `Valid` | `two_bus_project()` imported from `tools/emit_demo.py` — the pinned step-1 demo: SourceBus + LoadBus both 4.16 kV, source on SourceBus, one 1-mile line, one 1000 kW load at 4.16 kV on LoadBus | **`[]` — zero issues** |
| `NoSource` | SourceBus + LoadBus both 4.16 kV, line and load exactly as `Valid`, but **no source placed** | `[error NO_SOURCE "project 'NoSource' has no source" subject "NoSource"]` |
| `Island` | `Valid` plus a third bus **OrphanBus** (4.16 kV) that nothing is connected to | `[error ISLAND "bus 'OrphanBus' is not reachable from the source" subject "Bus 'OrphanBus'"]` |
| `KvMismatch` | SourceBus 4.16 kV + **LoadBus 13.8 kV**, source 4.16 kV on SourceBus, one line between them, load on LoadBus declared at **kv=13.8** | `[error BASE_KV_MISMATCH "Line 'Line1' connects buses at different base kV (4.16 vs 13.8); use a Transformer, which is not available yet" subject "Line 'Line1'"]` |
| `DuplicateName` | `Valid`, but the line is added **twice**: `Line1` and `LINE1`, both SourceBus→LoadBus with identical valid values | `[error DUPLICATE_ELEMENT "duplicate line name 'LINE1'; OpenDSS matches element names case-insensitively" subject "Line 'LINE1'"]` |
| `LoadKvWarning` | `Valid`, but the load is declared at **kv=13.2** while its bus LoadBus is 4.16 kV | `[warning LOAD_KV_MISMATCH "Load 'Load1' kv=13.2 does not match bus 'LoadBus' base kV 4.16" subject "Load 'Load1'"]` |

**B. Circuits built inside `tests/test_validator.py`:**

| Circuit | Definition (plain words) | Expected Issue list, in order |
|---|---|---|
| `UnknownBus` | `Valid`, but Line1 ends at bus **`Ghost`**, which was never added; a second line `Line2` SourceBus→LoadBus keeps every real bus reachable | `[error UNKNOWN_BUS "Line 'Line1' names unknown bus 'Ghost'; add it with add_bus() first" subject "Line 'Line1'"]` (the unchanged emitter still raises `ValueError` for the same project — pinned by the pre-existing step-1 test) |
| `DuplicateBus` | `Valid` plus a third bus spelled **`loadbus`** (lower case, 4.16 kV), and a second line `Line2` from `loadbus` to LoadBus so every bus stays connected | `[error DUPLICATE_BUS "duplicate bus name 'loadbus'; OpenDSS matches bus names case-insensitively" subject "Bus 'loadbus'"]` |
| `InvalidValue` | `Valid`, but Line1 has **length=0.0** and **r1=None**, and the load has **kw=-50.0** | three, in order: `[error INVALID_VALUE "Line 'Line1' length must be a positive number (got 0)" subject "Line 'Line1'"]`; `[error INVALID_VALUE "Line 'Line1' r1 must be a positive number (got None)" subject "Line 'Line1'"]`; `[error INVALID_VALUE "Load 'Load1' kw must be a positive number (got -50)" subject "Load 'Load1'"]` |
| `PhaseMismatch` | LoadBus declared with **phases=3 but nodes=(1, 4)** (node 4 cannot exist at a 3-phase bus), Line1 3-phase as usual, the load declared **phases=2** so it matches the 2 exposed nodes | two, in order: `[error PHASE_MISMATCH "bus 'LoadBus' node list (1, 4) does not fit its 3 phases" subject "Bus 'LoadBus'"]`; `[error PHASE_MISMATCH "Line 'Line1' has phases=3 but bus 'LoadBus' exposes nodes (1, 4)" subject "Line 'Line1'"]` |
| `NoLoads` | SourceBus + LoadBus 4.16 kV, source, one line — and **no load at all** | `[warning NO_LOADS "project 'NoLoads' has no loads" subject "NoLoads"]` |
| `SelfLoop` | `Valid` plus a second line `Line2` drawn **from LoadBus back to LoadBus** | `[error SELF_LOOP "Line 'Line2' connects bus 'LoadBus' to itself; a line needs two different buses" subject "Line 'Line2'"]` |

### Multi-problem circuit (`Messy`) — stable-order contract

Definition: buses in order `SourceBus` 4.16 kV, `LoadBus` 13.8 kV, `loadbus` 13.8 kV, `OrphanBus`
4.16 kV; source 4.16 kV at SourceBus; lines in order `Line1` SourceBus→LoadBus **with length=0**,
`LINE1` SourceBus→LoadBus with otherwise valid values, `Line2` SourceBus→**Ghost** (never added);
load `Load1` at LoadBus with **kv=4.16**, kw=1000.

`validate(messy)` returns exactly these **9 issues, in this order**, and a second call returns an
equal list:

1. `error UNKNOWN_BUS "Line 'Line2' names unknown bus 'Ghost'; add it with add_bus() first" subject "Line 'Line2'"`
2. `error ISLAND "bus 'loadbus' is not reachable from the source" subject "Bus 'loadbus'"`
3. `error ISLAND "bus 'OrphanBus' is not reachable from the source" subject "Bus 'OrphanBus'"`
4. `error DUPLICATE_BUS "duplicate bus name 'loadbus'; OpenDSS matches bus names case-insensitively" subject "Bus 'loadbus'"`
5. `error DUPLICATE_ELEMENT "duplicate line name 'LINE1'; OpenDSS matches element names case-insensitively" subject "Line 'LINE1'"`
6. `error BASE_KV_MISMATCH "Line 'Line1' connects buses at different base kV (4.16 vs 13.8); use a Transformer, which is not available yet" subject "Line 'Line1'"`
7. `error BASE_KV_MISMATCH "Line 'LINE1' connects buses at different base kV (4.16 vs 13.8); use a Transformer, which is not available yet" subject "Line 'LINE1'"`
8. `error INVALID_VALUE "Line 'Line1' length must be a positive number (got 0)" subject "Line 'Line1'"`
9. `warning LOAD_KV_MISMATCH "Load 'Load1' kv=4.16 does not match bus 'LoadBus' base kV 13.8" subject "Load 'Load1'"`

### Garbage input — the never-raises test (exact expectations)

- `validate(None)` → `[Issue("error", "BAD_PROJECT", "validate() needs a CircuitProject, got NoneType", "NoneType")]`
- `validate({})` → `[Issue("error", "BAD_PROJECT", "validate() needs a CircuitProject, got dict", "dict")]`
- `CircuitProject(name="Junk")` with the plain string `"junk"` appended to `project.buses` and a
  source set: returns without raising; every element is an `Issue`; the list contains a
  `BAD_PROJECT` error; `has_errors(...)` is True.

### Expected numbers (fixed now, before the code exists)

- `.\.venv\Scripts\python.exe -m pytest` → last line **`253 passed, 3 skipped`** (today's 238 + the
  15 new validator tests: 11 single-rule + valid-zero + stable-order + never-raises + `has_errors`).
- `.\.venv\Scripts\python.exe -m pytest tests\test_validator.py` → **`15 passed`**.
- Emitter on `Valid`: `.\.venv\Scripts\python.exe tools\emit_demo.py` → demo SHA-256
  `398DEAAE9F123C58E841ACC8C1337369724C0D8643D8222AF7D49E4FDDE8C786`, validator reports **zero**
  issues for `Valid`, `git status --short` empty afterwards.
- Sensitivity: changing `length=1.0` to `length=0` in `tools\emit_demo.py` adds **exactly one**
  issue — `error INVALID_VALUE "Line 'Line1' length must be a positive number (got 0)"` in the
  `Valid` section only; `git restore tools\emit_demo.py` leaves `git status --short` empty.
- `git hash-object circuits\13Bus\IEEE13Nodeckt.dss` → `9b820a45901017944b17bedac7d1edccbac5e731`.
- `Select-String -Path mcp_server\*.py -Pattern 'print('` → no output.

### Manual verification

Guide: `docs/verify/step-02-validator.md` (Goal / Do / Expect / If-it-differs, every command run
by the writer before reporting). Its predict-then-run check is the check independent of the code
under test: the broken circuits' definitions are listed first, expectations are written down from
the rules table above, and only then is `tools\validate_demo.py` run. Status stays `PENDING` until


## Step 3 — Compile from text (PENDING)

**Pre-registered before any session code was written.** Files this step touches: `core/session.py`
(extended, no new pipeline), `tools/verify_hand_calc.py` (optional `--kw`), `tools/show_result.py`
(the shared report formatter, smallest change stated in the report), `tools/compile_demo.py` (new),
`tests/test_compile.py` (new). Untouched: `core/loader.py`, `core/models.py`, `main.py`, the GUI,
the MCP tools — `load_path` and every current caller keep working exactly as they are.

### Measured BEFORE any code: does `Text.Command` handle the `~` continuation?

**Yes — no temp-file fallback is needed, and nothing is written to disk.** Feeding the emitted
script line by line through `dss.Text.Command(line)`: no error on any of the 13 lines, circuit name
`twobus`, elements `Vsource.source` / `Line.line1` / `Load.load1`, converged, **LoadBus 0.960857 pu
and SourceBus 0.992093 pu** — identical to compiling the same text as a file. Control experiment:
feeding the same lines but **skipping** the `~ angle=0 R1=0.1 X1=0.5 R0=0.1 X0=0.5` line gives
**SourceBus 0.999851 pu** instead — a different number, so the continuation line really is applied,
not silently dropped. (OpenDSS keeps the last command pending for a `~` line; feeding lines
separately is therefore exactly how a file is read.)

Error surface measured the same way: after each command `dss.Error.Description()` is the message and
`dss.Error.Number()` its code. `New Line.Broken notaprop=1 bus1=SourceBus.1.2.3 bus2=LoadBus.1.2.3`
gives exactly `Unknown parameter "notaprop" (value "1") for object "Line.broken"` (and creates the
element anyway — a partial circuit, which is why the error state below is defined explicitly).

### New API (exact signatures)

```python
@dataclass(frozen=True)
class CompileResult:
    ok: bool
    errors: list[str]
    warnings: list[str]


### `compile_script(text)` — exact behaviour, in order

1. Under the session lock: `dss.Basic.ClearAll()`, `dss.Basic.AllowChangeDir(True)`,
   `dss.Error.UseExceptions(False)` — the loader's discipline. **No `chdir`** (there is no file to
   change into) and **no file access of any kind**.
2. Feed `text.splitlines()` in order through `dss.Text.Command`. After each command read
   `dss.Error.Description()`; a non-empty description is an error, whitespace-collapsed to one
   line (`" ".join(description.split())`).
3. **Stop at the first error** (do not feed the remaining lines).
4. **On error — the documented state:** `ClearAll()` again (the engine ends holding an *empty*
   circuit, not a half-built one), then `circuit_data = None` (so `is_loaded` is False and
   `get_data()` raises `RuntimeError("No circuit is loaded")`), `dss_path = None`,
   `resolved_coordinates = {}`, `warnings = []`, `errors = [the message]`. Returns
   `CompileResult(ok=False, errors=[message], data=None, source="<script>")`.
   **Why:** the two alternatives are both worse. Keeping the old snapshot would show a diagram
   whose voltages no longer exist in the engine; keeping the half-compiled engine would let
   `solve()` report a network nobody drew. An empty engine plus an honestly empty session is the
   only state where `is_loaded`, `solve()` and the Message Log agree.
5. **On success:** `refresh_from_engine(CircuitData())` — the same function `load_path` uses —
   then `resolve_coordinates(data, Path.cwd(), dss_path=None)`, the same "No elements were
   loaded" warning when the element list is empty, `circuit_data`/`resolved_coordinates` stored,
   `warnings` = data warnings, `errors = []`, `dss_path = None` (there is no file behind it).
   Returns `CompileResult(ok=True, errors=[], data=<the snapshot>, source="<script>")`.

### `compile_project(project)` — exact behaviour, in order

1. `issues = validate(project)` — the validator from step 2, one implementation.
2. `errors` = the rendered error issues, `warnings` = the rendered warning issues.
3. **If any error: the engine is not touched at all.** No `ClearAll`, no command, no snapshot.
   The session keeps the previously compiled circuit live and solvable, and its own


### Pre-registered expected results

| Item | Expected (fixed now) |
|---|---|
| `compile_project(demo)` then `solve()` | **LoadBus 0.960857 pu ±1e-5** (angle −4.484005° ±0.001), **SourceBus 0.992093 pu ±1e-5**, converged, `total_load_kw` 1000.000, `losses_kw` 31.294315 ±0.001 — identical to the file-based result, which is itself within 1e-5 of the hand calculation 0.960856 |
| demo load at **2000 kW**, engine | **LoadBus 0.910089 pu ±1e-5** (measured in step 1 through the file path) |
| demo load at **2000 kW**, independent hand calculation | **0.910087 pu** — `tools/verify_hand_calc.py --kw 2000`, run and recorded *before* any session code; agrees with the engine to **2e-6 pu** (tolerance 1e-5) |
| invalid project (line `length=0`) after a good compile | exactly one error: ``[error] INVALID_VALUE: Line 'Line1' length must be a positive number (got 0) (subject: Line 'Line1')``; afterwards the demo is still live: `is_loaded` True and a fresh `solve()` still gives LoadBus 0.960857 pu |
| broken script (demo text + `New Line.Broken notaprop=1 bus1=SourceBus.1.2.3 bus2=LoadBus.1.2.3`) | one error, exactly `Unknown parameter "notaprop" (value "1") for object "Line.broken"`; afterwards `is_loaded` False, `get_data()` raises `RuntimeError`, `errors == [that message]`, engine holds 0 elements |
| files | neither method creates, reads, writes or deletes any file; working directory unchanged |
| `load_path(IEEE13Nodeckt.dss)` | 16 buses, **min 0.9608 pu at bus 611**, **max 1.0560 pu at bus rg60** (measured now, before the change) |

### Expected tests

`tests/test_compile.py` adds **9** tests (each pre-registered item above, plus: compile_project
gives the same script as the committed demo file, compiling twice in a row is stable, a
warning-only project still compiles, and the validator's error path does not change engine state).
Full suite expectation: **262 passed / 3 skipped** (253 + 9). Every test restores the shared
OpenDSS engine afterwards, like `tests/test_emitter.py` does.

### Manual verification

Guide: `docs/verify/step-03-compile.md` (Goal / Do / Expect / If-it-differs; checks A–G, every
command run by the writer before reporting; B is the check independent of the code under test —
the hand calculation). Status stays `PENDING` until the user replies PASS.

   `circuit_data`/`errors`/`warnings` attributes are **not** modified — the issues travel in the
   returned `CompileResult` only. Returns
   `CompileResult(ok=False, errors=[...], warnings=[...], data=None, source=f"project {name!r}")`.
4. Otherwise: `text = emit_script(project)` then `compile_script(text)`, with the validation
   warnings prepended to the result's warnings and `source` set to `project 'TwoBus'`. **Warnings
   never block a compile.** This is the single path the GUI will use later.

    data: CircuitData | None
    source: str          # "<script>" or "project 'TwoBus'"

CircuitSession.compile_script(text: str) -> CompileResult
CircuitSession.compile_project(project) -> CompileResult
```

An Issue is rendered exactly as `tools/validate_demo.py` renders it:
`[{severity}] {code}: {message} (subject: {subject})`.

the user replies PASS.

## Per-phase bus badge (PENDING)

The badge on the canvas is a table now: a row per quantity, a column per bus
node. It used to show ONE number per bus, which hid the thing a solved feeder
is most often asked about - how unbalanced it is.

| Quantity | Row on the badge | Where it comes from |
|---|---|---|
| voltage, per unit | `V pu` | `BusInfo.voltage_pu_per_phase`, the solved voltage of each node |
| voltage angle, degrees | `ang` | `BusInfo.voltage_angle_per_phase`, new: the angle paired with each voltage |
| current in the conductor, A | `I A` | `BusInfo.bus_current_mag_per_phase`, new: the LARGEST current in that conductor among the elements at the bus (the feeder current through it) |
| the load's current, A | `load A` | `BusInfo.load_current_mag_per_phase`, new: the current of the Load elements at the bus |
| the load's power | `kW`, `kvar` | `BusInfo.kw_per_phase` / `kvar_per_phase`, new: the connected load's power per node |

The columns are the bus's own NODES, named in the badge's header (`n1`, `n2`,
`n3`), so bus 645 - which has nodes 2 and 3 - shows two columns headed `n2`
and `n3` and not three. The badge's COLOUR is still the model's verdict
(`BusInfo.voltage_pu_display`); the text is the per-phase values.

**The load's rows are left out where the bus has no load**: three rows of
zeros read as "measured and found nothing", which is not what an empty bus is.

**One defect was found and fixed on the way.** The connected load's power was
counted over the load element's PHASES, and a one-phase delta has one phase
but two conductors - so `Load.646` (kW=230 in the file) was reported as
157.4 kW. It is now counted over the conductors, and reads 234.6 kW, which is
the declared 230 kW plus the 1.8 % the bus is above nominal.

### Pre-registered expected results (the combined IEEE-13)

| Item | Expected |
|---|---|
| bus 671, per phase | 0.9828 / 1.0403 / 0.9649 pu; angles -5.4 / -122.4 / +116.0 deg |
| bus 650, per phase | 0.9999 / 1.0000 / 0.9999 pu; feeder current 594.2 / 434.7 / 625.0 A; NO load rows |
| bus 634, per phase | kW 160.0 / 120.0 / 120.0 and kvar 110.0 / 90.0 / 90.0 - the values the .dss declares |
| bus 671, load current | 185.4 A per phase, against a hand calculation of 184.6 A (0.5 %, the bus is not at nominal kV) |
| bus 645 | two columns, headed `n2` and `n3` |
| selfcheck | `SELFCHECK: PASS`, 16 buses, 38 elements, 3466.0 kW, 112.4 kW losses - unchanged |

### Expected tests

`tests/test_per_phase_badge.py` adds **17** tests: the engine's per-node
numbers against the `.dss` source and against a hand calculation, the badge's
table (a column per phase, the columns named after the bus's nodes, the load
rows omitted where there is no load), the badge's box being big enough for its
text, the colour still coming from the model, and the inspector's per-node
rows.

The full suite is **13 failed, 1592 passed, 4 skipped**. All 13 failures are
pre-existing - they were reproduced with this work stashed - and none of them
is about the badge:

| count | test | why it fails |
|---|---|---|
| 8 | `tests/test_schematic_adapter.py` (one per circuit, TB and LR) | the importer's OpenDSS compile stops with "You Must Create a circuit first" |
| 3 | `tests/test_canvas_editing.py` (1), `tests/test_palette_ux.py` (2) | the palette's icon size and width are the new ones, the old assertions want the old ones |
| 1 | `tests/test_engine_lock.py` | it parses every file in the tree, and `docs/investigations/part1_core_recheck.py` has a syntax error |
| 1 | `tests/test_u6_colors.py` | a colour literal in `app/symbols.py` |

### Manual verification

Guide: [`step-24-per-phase-badge`](verify/step-24-per-phase-badge.md)
(Goal / Do / Expect / If-it-differs; every command run by the writer before
reporting; the check in step 4 of the guide is a hand calculation done in
PowerShell, not one of our own tests). Status stays `PENDING` until the user
replies PASS.
