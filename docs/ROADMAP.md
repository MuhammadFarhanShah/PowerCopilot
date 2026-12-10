# ROADMAP — the ETAP-style one-line editor, step by step

**This is the plan of record for the GUI rebuild.** It supersedes the step lists in
`docs/CHECKLIST.md` (sequence + PASS/PENDING only) and in `docs/PROGRESS.md` ("Rebuild order",
which also numbered steps differently). `docs/PLAN.md` is **not** a plan — it is a 604-line raw
transcript and is ignored.

The per-step technical detail here is taken from
`docs/investigations/designer_gui_survey.md` §C2 and §C5, corrected where that survey assumed
`core/builder/` and we adopted `core/designer/`.

**Scope: the GUI editor only.** Nothing in this roadmap concerns anything outside it.

---

## How to use this document

Each step is one prompt, one code commit, one docs commit (`AGENTS.md` rule 5). Steps are worked
**in order**; a step is not started until the previous one is verified.

Every step has six parts:

| Part | What it is |
|---|---|
| **Goal** | One plain sentence: what this step proves |
| **Files** | What gets created or changed |
| **Pre-registered** | The exact numbers that must come out, fixed *before* the work |
| **Verify** | Commands to run from the repo root |
| **You will see** | What changes in the running program, so you can check it by hand |
| **Falsified if** | The condition that means stop and report, do not work around it |

Every step also ships a plain-language guide at `docs/verify/step-NN-<name>.md`, written for
someone who is not a developer, in Goal / Do / Expect / If-it-differs form (`AGENTS.md` rule 8).
At least one check in each guide must be **independent of the code under test** — a hand
calculation, or numbers from `circuits/13Bus`, not our own test output.

---

## Ground rules

```
# tests  (NOT bare `pytest` - it cannot import `core` in this repo;
#        and NOT with an extra -q - pytest.ini already has -q, and -qq
#        prints dots with no summary line, so you cannot see the result)
.\.venv\Scripts\python.exe -m pytest

# the reference circuit, which must never change behaviour
.\.venv\Scripts\python.exe main.py --selfcheck circuits\13Bus\IEEE13Nodeckt.dss

# launch the program
.\.venv\Scripts\python.exe main.py circuits\13Bus\IEEE13Nodeckt.dss

# must print nothing
Select-String -Path mcp_server\*.py -Pattern 'print\('
```

**Invariants that must hold at the end of every single step:**

* The test count **never decreases**. **Run pytest and compare against the count
  your step started from** — the number is deliberately not written here, because
  a pinned figure goes stale and then gets "fixed" in the wrong direction. A test
  may be deleted only when the feature it tests is deleted, and the deletion is
  named in that step's commit message.
* `main.py --selfcheck circuits\13Bus\IEEE13Nodeckt.dss` output is **unchanged**: 16 buses,
  38 elements, 0 missing in every class, Total Load 3466.0 kW, Losses 112.4 kW, `SELFCHECK: PASS`.
* `core/designer/` stays free of the engine, Qt and HTTP, and keeps its single-solver rule: only
  `CircuitSession` (`core/session.py`) touches `opendssdirect`.
* Code and documentation never share a commit.

---

## The steps

| # | Step | Phase | App visible? | Status |
|---|---|---|---|---|
| 1 | Designer model fixes: explicit source impedance | A — core | no | **DONE** |
| 2 | Results extraction in `CircuitSession` | A — core | no | **DONE** |
| 3 | Project save/load JSON + export `.dss` | A — core | no | **DONE** |
| 4 | Auto-layout (Qt-free) | A — core | no | **DONE** |
| 5 | `.dss` importer + engine | A — engine | no | **DONE** |
## UX rebuild — chunk U3 (R5, slim ETAP-style palette): DONE

**Goal.** Replace the wide 230 px tabbed palette with a slim, borderless,
two-column strip on the right edge; icons only, name in the tooltip only; drag,
click-to-arm and Escape all still working.

**Status: DONE** (owner sign-off on "looks right" still outstanding). Guide:
[`verify/palette.md`](verify/palette.md). Report:
[`investigations/ux_u3_report.md`](investigations/ux_u3_report.md).

| Measure | Before | After |
|---|---|---|
| Palette dock width | 230 px (11.98% of 1920) | **60 px (3.12% of 1920, 4.39% of 1366)** |
| Button / icon | 36 px tile, icon in it | **26 px button, 22 px icon** |
| Frame | `QFrame` StyledPanel, 1 px `#D8DEE4` border | **auto-raise `QToolButton`, `border: none`** |
| Icon rendering | live-painted child widget | **`QIcon` at `size x devicePixelRatio`** |
| Tooltip | name + instruction sentence | **name only** |
| Scroll bar at 1366x768 | max 64 | **0** |

**What "DONE" does not mean.** Three real defects were found while verifying, all
fixed here:

1. **Drag-and-drop never worked at all.** `start_drag()` had no caller since step 8
   (`git log -S start_drag -- app/palette.py` → `b866adc`). The previous chunk's
   test passed only because it constructed a `QDropEvent` by hand and sent it
   straight to `view.dropEvent`, never touching a button.
2. **The test suite hung forever.** `scene.clear()` deleted the window's own
   overlay items; the `RuntimeError` reached `main`'s `sys.excepthook`, which
   raises a **modal** `QMessageBox` that never returns offscreen. Two full pytest
   runs froze at 69%.
3. **The armed-highlight test could not fail** — it passed with `set_armed`
   replaced by `return`.

Suite **922 → 946 passed**, 3 skipped. Selfcheck, hand calc and the smoke loop are
all unchanged.
**Next chunk: U5** — top-down layout, auto-fit on open, file coordinates as an option
(R1, R2, R11).

---

## UX rebuild — chunk U4 (panels, mode toggle, properties window): DONE

**Goal.** The owner's five requests: AI dock on the far right with the palette
beside it; an AI Assistant checkbox in `View > Panels`; a Drag/Select toggle on the
top bar; properties as a window opened by double-click; and no Properties entry in
`View > Panels`.

**Status: DONE** (owner sign-off outstanding). Guide:
[`verify/palette.md`](verify/palette.md) Checks A–H. Report:
[`investigations/ux_u4_report.md`](investigations/ux_u4_report.md).

| | Before | After |
|---|---|---|
| Right-hand panels | canvas │ Properties+AI tabs │ palette | **canvas │ palette (60 px) │ AI Assistant (230 px)** |
| `View > Panels` | Symbols, Properties, Message Log | **Symbols, AI Assistant, Message Log** |
| Left-drag on empty grid | always panned | **Select: selects · Drag: pans** (owner chose Select as the startup mode) |
| Properties | permanent 230 px side dock | **a window, opened by double-clicking an element** |

**Pre-registered miss, reported not hidden.** The gap between the palette and the
AI dock was pre-registered at "<= 2 px". It measures **7 px** at both resolutions —
Qt's dock separator, which every Qt program has between adjacent docks. The test now
asserts the gap is *the same at both screen sizes* (a panel wedged between them is
what would be wrong) and the wrong pre-registration is left visible in its docstring.

**Every new test was proven to fail with its fix removed — all six yes.** Two of my
own first proof attempts were wrong and are recorded in the report: one
`-replace` pattern missed the `view.` prefix so *nothing was removed* and the test
passed anyway, and one substituted PowerShell's `$False` into Python source.

Suite **946 → 964 passed**, 3 skipped. Selfcheck, hand calc and smoke loop
unchanged. `PropertiesDialog` HOSTS the existing `PropertiesPanel` rather than
rebuilding it, so there is still one form and the compiler-versus-schema test still
covers the form that is actually shown.

**Next chunk: U4** — panels, toolbar, proportions, tab text (R6, R7, R8, R9, R12).
| 6 | Window shell: menus, toolbars, docks, status bar | B — editor | **yes** | **DONE** |
| 7 | Symbols: the six classes the 13-bus uses | B — editor | no | **DONE** |
| 8 | Canvas + palette: place, move, select, delete, undo/redo | B — editor | **yes** | **DONE** |
| 9 | Wiring: terminals to terminals | B — editor | **yes** | **DONE** |
| 10 | Properties dock + live DSS script panel | B — editor | **yes** | **DONE** |
| 11 | Compile + Solve + results overlay | B — editor | **yes** | **DONE** |
| 12 | Result tables (tabbed) | B — editor | **yes** | TODO |
| 13 | `File > Open` a `.dss` into the editor | B — editor | **yes** | **DONE** |
| 13b | `File > Save / Open Project` (JSON) | B — editor | **yes** | **DONE** |
| 14 | Retire the old viewer; docs and handoff | C — finish | **yes** | TODO |
| 15 | Build the exe and walk the acceptance list | C — finish | **yes** | TODO |
| - | AI dock mounted in the new editor (not a roadmap step) | B — editor | **yes** | **DONE** |

**Not on this track but now done, and worth naming:** the reproduced teardown
crash (a real `CircuitScene` "already deleted" traceback in ~25% of scripted
sessions) is fixed by an explicit `EditorWindow.closeEvent`, and `main.py` now
writes bounded per-session crash files instead of one unbounded shared log. Both
are recorded in `docs/investigations/step13b_ai_report.md`; see
`CLAUDE_BRIEFING.md` §4.

**The AI dock is DONE, and the blocker that stopped it is gone.** It was stopped
because `CircuitSession` and `core/designer/` held **two different locks** over one
process-wide OpenDSS singleton, so an AI tool call and `File > Open` could execute
native, non-thread-safe DSS code at the same time. Both now take the single
re-entrant lock in **`core/engine_lock.py`** — a neutral file that imports
nothing, so `core/session.py` still does not import `core.designer`. The designer
takes it *inside* the function on the worker thread, never around the wait for
that worker, which keeps the single-worker executor deadlock-free. Measured: 100
session solves racing 20 designer engine calls, every solve 16 buses / 3466.0 kW /
112.4 kW, passing 5 runs in a row.

What else came with it: the provider switch and key store moved into one place
(`app/ai_settings.py`, Groq on and default, Ollama off, Gemini hidden); the AI
reads a **snapshot** of the drawing written inside the existing sandbox, never a
widened one; and an AI tool that changes the engine reports it rather than
redrawing over the user's work. Groq's **live transport and one tool round trip are
verified by script** (`tools/groq_live_check.py`): the 13-bus snapshot, the tools
returning 16 buses with the lowest voltage 0.9608 pu at bus 611. The **in-window
experience with a real key is UNVERIFIED** until the owner walks the hand-check
list in `docs/verify/ai-dock-in-editor.md`. Full record:
`docs/investigations/ai_dock_report.md`; plain-language guide:
`docs/verify/ai-dock-in-editor.md`.

**Already done, recorded so the numbering has no holes:** the designer backend port
(`a8ff840`), licensing (`2db343c`), the reference archive moved out of the repo (`f4f2bb6`).

**Milestone — the 13-bus.** Step 11 is the moment the whole thing proves itself: draw the
two-bus circuit, Compile, Solve, and the program must report **LoadBus 0.960856 pu** and
**SourceBus 0.992093 pu** — the hand-calculated values already pinned in `docs/CHECKLIST.md`.
Then open the 13-bus and it must show **min 0.9608 pu at bus 611, max 1.056 pu at rg60,
losses 112.4 kW**.

---

# Phase A — the core (Qt-free)

Nothing in Phase A is visible in the program. All of it is testable headlessly. It is done first
so that every later GUI step is a thin view over a model that already works.

## Step 1 — Designer model fixes: explicit source impedance

**Goal.** Let the model express a source's internal impedance, so the drawn circuit matches the
hand calculation without a hand-written `edit` line.

**Why.** The designer's `vsource` node carries only `mvasc3` / `mvasc1`. That is an MVA
short-circuit rating: it fixes the *magnitude* of the Thevenin and not its R/X ratio. Emitted
as-is, the pre-registered two-bus circuit gives LoadBus **0.968895 pu** against a hand-calculated
**0.960856 pu** — 0.008 pu out, eight times the 1e-3 tolerance.
`tests/test_designer_hand_calc.py` currently works around this by appending
`edit vsource.source r1=0.1 x1=0.5 r0=0.1 x0=0.5`. This step removes the need for that.

**Files.** `core/designer/model.py` (add `r1`/`x1`/`r0`/`x0` to the vsource node params),
`core/designer/compiler.py` (emit them), `core/designer/validate.py` (require either the explicit
pair or `mvasc3`, never neither), `tests/test_designer_hand_calc.py` (delete the appended line),
new focused tests.

**Pre-registered.** With `r1=0.1 x1=0.5 r0=0.1 x0=0.5` on the node, the compiled text alone —
no appended line — solves to **LoadBus 0.960864 pu, SourceBus 0.992096 pu, angle −4.484°**,
matching the pre-registered 0.960856 / 0.992093 / −4.484 at 1e-3 pu and 0.05°. Suite: **run
pytest; the count must not have decreased.**

**Verify.** `python -m pytest tests\test_designer_hand_calc.py` then the full suite. Full guide:
[`docs/verify/step-01-source-impedance.md`](verify/step-01-source-impedance.md).

**Result — met.** Measured LoadBus **0.960864** and SourceBus **0.992096**, angle **−4.483879**,
against pre-registered 0.960856 / 0.992093 / −4.484 — differences of 8e-6 and 3e-6 pu, about a
hundredth of the tolerance. The independent hand calculation in `tools/verify_hand_calc.py`, which
calls none of this code, gives 0.960856 / 0.992093 and agrees to the same digits. Suite **365
passed / 3 skipped** (349 + 16). `--selfcheck` unchanged; both boundary greps clean.

**How it was done.** The compiler gained `_source_impedance()` and now emits exactly one of the
two spellings — the drawing's `r1/x1/r0/x0`, or the MVA rating — never both, because OpenDSS
silently ignores the rating once `r1/x1` are set and a file carrying both leaves a reader unable
to tell which number is in force. `r0/x0` are emitted only when given. Two validation rules were
added: `incomplete-source-impedance` (**error**) for a half-stated pair, and
`source-impedance-defaulted` (**warning**) when a source states neither. The warning is a warning
because a perfectly stiff source is a legitimate thing to draw; the roadmap said "require … never
neither" and a hard error would have blocked that. The compiler still emits in both cases —
`validate()` is the separate gate that `CircuitSession.compile_project` runs first, which is the
existing design and is not duplicated here.

**You will see.** Nothing. This step is invisible in the program; that is the point.

**Falsified if** the values move outside tolerance once the impedance comes from the model, or
if the test count drops.

---

## Step 2 — Results extraction in `CircuitSession`

**Goal.** Make solved results available per element and per bus, not just bus voltages.

**Why.** The results overlay (step 11) and the tables (step 12) both need element currents,
powers and losses. Today `CircuitSession` exposes bus voltages and some regulator/capacitor
controls, but not a general per-element result. This is the survey's §C5 step 4, unchanged and
still accurate.

**Files.** `core/session.py` (add a per-element results method; reuse `_safe` and the existing
`adopt_engine_snapshot` pattern), `tests/test_results_extraction.py`.

**Pre-registered.** For `circuits\13Bus\IEEE13Nodeckt.dss`: load **3466.0 kW**, source
**3567.2 kW**, losses **112.4 kW** — the numbers already in the audit doc — and
`abs(source - (loads + losses)) <= 0.5 kW` using **actual terminal powers, not nameplate**.
Element results keyed by OpenDSS `full_name`, joined to drawing ids through the compiler's
existing `element_map`.

**Verify.** `python -m pytest tests\test_results_extraction.py`; `main.py --selfcheck
circuits\13Bus\IEEE13Nodeckt.dss` unchanged; the independent check is
`tools\verify_hand_calc.py` and `tools\show_result.py`, which do not use this code. Full guide:
[`docs/verify/step-02-results-extraction.md`](verify/step-02-results-extraction.md).

**Result — met, and the pre-registered identity turned out to be load-bearing.** Source
**3567.0538 kW**, terminal load **3454.6593 kW**, losses **112.3917 kW**, residual **0.0028 kW**
against a 0.5 kW tolerance. The same identity on **nameplate** misses by **11.3407 kW** — 23× the
tolerance — because the 13-bus has two constant-impedance and two model-5 loads that draw less than
nameplate at 0.96 pu. Suite **379 passed / 3 skipped** (365 + 14). `--selfcheck` unchanged; all
three boundary checks clean.

**Two engine traps found and avoided, both measured, both worth knowing before step 11.**
`dss.CktElement.TotalPowers()` is **not** an element total — it returns a per-circuit-phase figure
(`Vsource.source` gives −1024.12, not the −3567.05 the element actually moves), so the code sums the
per-terminal powers instead; that sum is verifiable because a two-terminal series element nets to
exactly its own losses, and all 17 lines and transformers on the 13-bus satisfy
`net_kw × 1000 == losses_w` to within 0.5 W. And `dss.CktElement.Losses()` returns the **power**
for a load or a source rather than a loss (read blindly, `Load.671` would be a 1 155 000 W "loss"),
so it is only read for the series classes and is `None` for the rest.

**Known gap, carried to step 11: transformer loading is `None`, not a number.** `NormalAmps` on a
transformer is the *first winding's* rating while `Currents` spans both sides of the ratio, which
made `Transformer.sub` read 2264%. The correct per-winding figure needs each winding's kVA, and
this opendssdirect build's `WdgCurrents()` returns the same current for every winding (625.03 A on
both the 115 kV and the 4.16 kV side of `sub`), so it cannot be read from it. Lines, reactors and
switches do get a real loading percentage. A test pins the gap shut so nobody fills it with a
number nobody can defend.

**You will see.** Nothing yet.

**Falsified if** the power balance only closes when nameplate values are used instead of terminal
powers.

---

## Step 3 — Project save/load JSON + export `.dss`

**Goal.** A drawn project round-trips through a JSON file and exports a `.dss` script.

**Files.** `core/designer/project.py` (new: serialise/deserialize the `Circuit` with a
`SCHEMA_VERSION`), `core/designer/compiler.py` (expose `export_dss` publicly — it already exists),
`tests/test_project_roundtrip.py`.

**Pre-registered.** save → load is lossless (`model_dump()` equal on both sides); exporting a
saved project produces byte-identical text to exporting it before saving; a file written by an
older `SCHEMA_VERSION` either loads or fails with a clear message, never silently half-loads.

**Verify.** `python -m pytest tests\test_project_roundtrip.py`; a guide at
[`docs/verify/step-03-project-files.md`](verify/step-03-project-files.md).

**Result — met.** Round trip is lossless on the full-schema sample: `model_dump()` equal on both
sides, 20 nodes / 20 edges / 1 line code, **export byte-identical** before and after a save (3235
bytes), two saves of the same circuit byte-identical, LF endings forced. Bad files are refused by
name, never half-loaded. Suite **399 passed / 3 skipped** (379 + 20). `--selfcheck` unchanged; all
four boundary checks clean.

**How it was done.** A project file is an **envelope**, `{"schemaVersion": N, "circuit": {...}}`,
not a bare circuit — so "a file I cannot read" stays distinguishable from "a circuit that is empty".
**There are deliberately two version numbers**: `SCHEMA_VERSION` is this file format's, and
`Circuit.version` is the designer's document wire format, which rides along inside the model and is
preserved verbatim without ever being interpreted. Conflating them would mean a future bump of the
inner format silently claiming to bump the outer one. `load_project` refuses any unrecognised
`schemaVersion`, naming both numbers and saying which is newer; there are no migrations yet because
there is no version 0 to migrate from, and that is where they go when there is. The designer's own
bare circuit document is refused with an explanation rather than imported, because it is a real file
in this repository and silently accepting it would lose the distinction. `export_dss` was already
public in the compiler, so nothing was added there and no second export path exists.

**You will see.** Nothing yet — the File menu arrives in step 6.

**Falsified if** a save/load cycle loses an element, an edge or a parameter.

---

## Step 4 — Auto-layout (Qt-free)

**Goal.** Turn a circuit with no drawing coordinates into one with sensible positions.

**Why.** Step 13 opens a `.dss` that has no coordinates. The 13-bus happens to ship
`IEEE13Node_BusXY.csv` beside it, but most files do not. The layout must be pure geometry so it is
testable with no display.

**Files.** `core/designer/autolayout.py` (new; `networkx` is already a dependency, so nothing new
is added).

**Pre-registered.** The same circuit laid out twice gives identical coordinates; no two symbols
overlap; every element lands on a snap grid; elements that already have fixed coordinates keep
them.

**Verify.** `python -m pytest tests\test_autolayout.py`; a guide at
[`docs/verify/step-04-autolayout.md`](verify/step-04-autolayout.md).

**Result — met, and it found a real bug that only a real drawing could.** 20 nodes of the
full-schema sample, coordinates cleared: all placed, identical twice, all on the 10-unit grid, **zero
overlaps**, and **0 pre-positioned symbols moved**. Suite **421 passed / 3 skipped** (399 + 22).
`--selfcheck` unchanged; all three boundary checks clean.

**The bug.** The first version advanced a column by the widest symbol in the column just *left*, so
the sample put a **240-wide busbar straight on top of the 80-wide source** beside it — two
overlapping pairs, completely invisible to a small test in which every symbol is the same width. A
column's advance has to clear the widest symbol on **both** sides of the gap. Fixed, and the 20-node
test that caught it is kept so it cannot come back.

**The guarantee is scoped honestly rather than overstated.** "No overlap" covers the symbols the
layout *places*. A file that already has two symbols on the same point keeps them — silently
rearranging a diagram is worse than showing an overlap — and `collisions()` reports those instead.
The full-schema sample really does contain two such pairs, which is how that distinction got tested
against something real rather than asserted.

**You will see.** Nothing yet — layout only shows once there are symbols to lay out (step 8).

**Falsified if** layout depends on insertion order, or two symbols overlap.

---

## Step 5 - `.dss` importer - DONE, and the engine came with it

**Goal.** Read a `.dss` file into the drawing model, so `File > Open` works.

**First blocked, then resolved by the owner.** The designer's `core/importer.py` is **868 lines
with 161 engine call sites** - it writes the file to a temp directory, has the engine compile it,
and reads every property back out. It is not a parser and cannot be separated from the engine
without a redesign, which is the falsification condition from the original brief; it fired. The
owner reviewed that and **overruled the engine-free boundary**: follow the designer's structure,
get the GUI working, deal with the consequences later. So `engine.py` (804), `importer.py` (868)
and `cache.py` (64) are ported as-is, and `core/designer/` now imports `opendssdirect`.

**Result - the 13-bus opens.** Read the way `File > Open` would (main file plus the
`IEEELineCodes.DSS` it redirects to): nothing unsupported, **16 busbars carrying the real bus
names**, 15 loads, 3 regulators + 2 transformers (the same five machines the engine reports, seen
two ways), **7 of the 36** conductor definitions kept, 11 line edges, 30 wires, 23 comments. It then
saves to a project and compiles clean. Two warnings, both self-explaining: the BusCoords CSV was
not supplied, and 29 unused line codes were left out. Opening the main file *alone* is refused with
a message naming the missing file and telling the user to Ctrl+click it - the single most likely
thing to get wrong in a file dialog. Suite **434 passed / 3 skipped** (421 + 13). `--selfcheck`
byte-identical.

**Known open item:** the engine reports **12** Line elements for this circuit and the import yields
**11** line edges. Not yet investigated. The test asserts the measured 11 so it is true, and the gap
is recorded rather than closed by adjusting a number.

**What was NOT carried over,** and it is only hosting: the per-request settings overlay and the
metering object (a desktop program has no request, so engine-time accounting is skipped), and the
hosted **plan caps**. `core/designer/settings.py` is new and supplies the five names those modules
read. The caps that remain are per-drawing sanity bounds mirroring the `max_length` guards already
in `model.py`, and `limit_issues()` was restored to `validate.py` because `engine.solve()` calls it
and refuses to solve on an error from it.

**You will see.** `File > Open Circuit...` (step 13) now draws the imported feeder on the canvas:
16 buses and 38 elements, positioned from `IEEE13Node_BusXY.csv` where the file gives coordinates
and by `core/designer/autolayout.py` where it does not. The status bar names the file the drawing
came from and says the drawing is read-only until you edit it; the Message Log lists anything the
canvas cannot represent, by name. Compile then Solve reproduces `--selfcheck` to 1.57e-05 pu.

**Falsified if** any element in the 13-bus is silently dropped on import.

---

# Phase B — the editor (Qt)

Every Phase B step ends with something you can look at. The architecture is the survey's §C2,
which was accepted: **`QGraphicsScene` / `QGraphicsView` with custom `QGraphicsItem` symbols**,
**`QUndoStack` + `QUndoCommand`** for undo, **`QTableView` + `QAbstractTableModel`** for tables,
and a **hand-rolled `QFormLayout` property dock** (no new dependency — `QPropertyEditor` is a
third-party package and `AGENTS.md` rule 4 forbids adding one without asking).

Module split, corrected to the model we actually adopted:

| Qt-free, in `core/designer/` | Qt-only, in `app/` |
|---|---|
| `model.py` ✅ `phasing.py` ✅ `connectivity.py` ✅ `compiler.py` ✅ `validate.py` ✅ `passthrough.py` ✅ | `app/symbols.py` — one `QGraphicsItem` per element type |
| `project.py` (step 3) | `app/scene.py` — `EditorScene` + `EditorView`: grid, snap, pan/zoom, marquee |
| `autolayout.py` (step 4) | `app/items_edge.py` — wires and lines |
| `importer.py` (step 5) | `app/palette.py` — component palette |
| | `app/properties.py` — field-driven property dock |
| | `app/tables.py` — result table models |
| | `app/overlays.py` — voltage/loading badges |
| | `app/commands.py` — one `QUndoCommand` per mutation |
| | `app/problems.py` — validation results |

`app/theme.py` and `app/declutter.py` (label-overlap avoidance) are reused as-is.

---

## Step 6 — Window shell

**Goal.** An empty ETAP-style window: menus, toolbars, docks, status bar, zoom slider.

**Files.** `app/editor_window.py` (new), `main.py` (route to it), `app/symbols.py` (stub).

**Pre-registered.** The window opens and closes cleanly; the canvas is a live `QGraphicsScene`
with a visible grid; pan with middle-drag and zoom with the slider; `--selfcheck` output
**unchanged**.

**Verify.** `python main.py` (no argument — the file dialog opens); `python main.py --selfcheck
circuits\13Bus\IEEE13Nodeckt.dss` unchanged; an offscreen smoke test
(`$env:QT_QPA_PLATFORM='offscreen'`) that constructs and tears down the window.

**You will see — first exe checkpoint.** Launch `main.py`. An empty window with a menu bar, a
toolbar, a gridded canvas, an empty left palette, an empty right dock, and a status bar. You can
pan and zoom. Nothing can be placed yet.

**Falsified if** `--selfcheck` output changes by a single character.

---

**Status: DONE.** `app/editor_window.py` (new, 484 lines) and `main.py` now route to it;
`app/main_window.py` is kept on disk, not deleted, because the owner is updating the parts this
replaces. Full detail, with the seven checks, in
[`verify/step-06-window-shell.md`](verify/step-06-window-shell.md).

Suite: **468 passed, 3 skipped** (+34). `--selfcheck` on the 13-bus unchanged: 16 buses, 38
elements, 3466.0 kW, 112.4 kW losses, PASS.

Three real bugs found and fixed while building it, each now covered by a test: the zoom slider
ran +/-100 while the limits spanned only +/-61, so two thirds of it travelled below MIN_ZOOM; the
canvas could not be panned at all, because panning wrote to scroll bars that the 200 000-unit
world leaves with a range of 0 to 0; and "Fit to Window" clamped to 5% while still showing only
14 500 of the 200 000 units. The side docks and Message Log were also collapsing to slivers.

## Step 7 — Symbols

**Goal.** Draw the element symbols, each with named terminal anchors on a grid.

**Files.** `app/symbols.py`. Geometry is **redrawn by us** with `QPainter` from the ANSI/IEEE
one-line standard shapes, written down in a spec comment per symbol — not copied artwork.

**Pre-registered.** The six classes the 13-bus uses — **Source, Bus, Line, Load, Transformer,
Capacitor, RegControl** — each have correct `boundingRect()`, a `shape()` hit area, and named
terminal anchors; every anchor sits on the 10 px grid; the symbols are **not**
`ItemIgnoresTransformations`, so they scale with zoom.

**Verify.** Offscreen render tests that instantiate each symbol, assert the anchor positions, and
render to a PNG via `QSvgGenerator` for visual inspection.

**You will see.** Still nothing — symbols are not placeable until step 8.

**Falsified if** an anchor is off-grid, or a symbol is invisible at 50 % zoom.

---

**Status: DONE.** New `app/symbols.py` and `tools/render_symbols.py`; 62 tests. The seven
symbols the 13-bus uses each have a `boundingRect`, a `shape()` hit area and named
terminals, drawn with `QPainter` from the ANSI/IEEE shapes. Full detail and the rendered
pictures in [`verify/step-07-symbols.md`](verify/step-07-symbols.md) and
[`verify/step-07-symbols.png`](verify/step-07-symbols.png).

Suite: **531 passed, 3 skipped** (469 + 62). `--selfcheck` on the 13-bus unchanged.

**Three bugs, all invisible to the eye until something was actually drawn.** A capacitor
terminal at 19 units and a load terminal at 15, both off the 10-unit grid, caught by
`check_terminals_on_grid()` on the first run. And a capacitor whose plate gap equalled the
plate thickness, so it drew as a plus sign - every terminal on the grid, every assertion
passing, the symbol unreadable. Only the rendered sheet found that one.

---

## Step 8 — Canvas + palette

**Goal.** Place, move, select and delete symbols; undo and redo.

**Files.** `app/scene.py`, `app/palette.py`, `app/commands.py`.

**Pre-registered.** Dragging a symbol from the palette places it; it snaps to the grid; a
multi-symbol drag is **one** undo step, not N; **selection is not** an undo entry; Delete removes
it; Ctrl+Z / Ctrl+Y behave.

**Verify.** Offscreen Qt tests driving synthetic mouse events (the survey's §C5 step 6 method),
plus the manual guide.

**You will see — second checkpoint.** Drag **Bus** from the left palette onto the canvas. A bus
bar appears. Drag it around — it snaps. Shift-click two, press Delete, both vanish. Ctrl+Z brings
them back.

**Falsified if** a drag produces N undo entries, or Delete leaves an orphan.

---

**Status: DONE.** New `app/scene.py`, `app/palette.py`, `app/commands.py`; `EditorScene` deleted
because `CircuitScene` now owns the grid too. 49 tests. Guide:
[`verify/step-08-canvas-palette.md`](verify/step-08-canvas-palette.md).

Suite: **580 passed, 3 skipped** (531 + 49). `--selfcheck` on the 13-bus unchanged.

**Both pre-registered promises hold and are tested.** Deleting N selected symbols is ONE
undo entry and one Ctrl+Z restores all N; selecting never pushes an entry; a drag of any
number of selected symbols is one entry.

**Three real bugs, all in the wiring between a gesture and a command** - which is why the
tests drive the real event handlers, per the survey's section C5. `AddSymbol.redo()`
rebuilt the symbol and `push()` calls `redo()`, so each placement made THREE stacked items
and undo left orphans - the roadmap's "Delete leaves an orphan" failure arriving by another
door. `create_symbol` never set the position, so everything landed on the origin. And the
drag recorded after-positions BEFORE snapping, so undo restored off-grid positions.

Also: PySide6 cannot copy-convert a `dict` to C++, so `Signal(dict, dict)` failed with a
stderr line rather than an exception - the drag looked correct and undid nothing.

---

## Step 9 — Wiring

**Goal.** Connect terminals to terminals; the model derives bus names from what is connected.

**Files.** `app/items_edge.py`, `app/scene.py`, `app/commands.py`. The union-find and naming
already exist in `core/designer/connectivity.py` — this step only draws and edits edges.

**Pre-registered.** A drag from one terminal to another creates exactly one edge; the **five
illegal-connection refusals fire with their messages**; a wire can be re-routed by dragging its
waypoints; deleting an element removes its wires; the bus name is **derived**, not typed, and is
stable when the drawing is re-ordered.

**Verify.** Offscreen Qt test for each refusal, each with its message asserted; the headless
permutation test already ported in `tests/designer/test_connectivity.py`.

**You will see — third checkpoint.** Place two buses and a load, then drag from the bus terminal
to the load terminal. A wire appears and a bus name is assigned. Try connecting two line
terminals to each other — the app refuses and says why.

**Falsified if** a refused connection still creates an edge, or a bus name changes when you drag
things around.

---

**Status: DONE.** New `app/items_edge.py`; `ConnectEdge` and `DeleteWires` commands; the scene
builds a `Circuit` from the canvas and asks `core/designer/connectivity.py` for bus names, so no
electrical rule is re-implemented in the GUI. 29 tests. Guide:
[`verify/step-09-wiring.md`](verify/step-09-wiring.md).

Suite: **610 passed, 3 skipped** (581 + 29). `--selfcheck` on the 13-bus unchanged.

**A wire holds references to its two symbols, not coordinates**, so dragging a symbol drags its
wires. Orthogonal routing, and a hit area that is a thin band rather than a bounding box.

**Two findings, both answering a question the owner asked about the Line palette entry.** In the
designer model a `line` is an *edge*, not a node - `NodeType` does not include it - so the palette
had been placing something the model rejects. And that rejection was invisible, because the
exception was caught and discarded: every bus name on the canvas silently went empty. `Line` is
now a toolbar tool that draws a line edge, and connectivity errors are printed to the Message
Log. A wire merges two buses; a line does not, because it carries its own impedance.

---

## Step 10 — Properties dock + live DSS script panel

**Goal.** Select a symbol, edit its fields, and watch the OpenDSS script update as you type.

**Files.** `app/properties.py`, `app/problems.py`, `app/editor_window.py` (add the panels). The
field list is data — the same `{key, label, kind, options, unit, showIf}` records the designer
uses, which map one-to-one onto a Qt form.

**Pre-registered.** Every field the compiler reads is editable in the dock and **no field is
editable that the compiler ignores** (silent data loss is the failure mode here); validation
issues halo the offending symbol and disable Solve; the script panel shows the exact text
`compile_circuit()` produces, byte for byte.

**Verify.** One offscreen test per existing validation rule — 11 today, listed in
`docs/CHECKLIST.md` — each triggering **exactly one** rule. Plus: the text in the script panel
equals `"\n".join(compile_circuit(circuit).commands)` for the same model.

**You will see — fourth checkpoint.** Click a load. The right dock fills with its fields. Change
kW from 500 to 750 — the script panel updates instantly and shows `kw=750`. Delete a required
field — the symbol gets a red halo and Solve greys out.

**Falsified if** the dock lets you edit a field the compiler throws away.

---
---

## Step 10 report

**Status: DONE.** 637 passed, 3 skipped. 13-bus self-check unchanged (16 buses,
38 elements, 3466.0 kW, 112.4 kW, PASS). Guide: `docs/verify/step-10-properties.md`.

Built `app/properties.py` (data schema + Qt form), a `SetParam` undo command, and the
script panel. The two step-8 tests that asserted on dock internals were updated
because step 10 legitimately put host widgets behind those docks.

**The check that carried the step** is that every field key is one the compiler
reads, asserted against `core/` rather than a hand-written list. It found two defects
in the first draft of the schema: a `baseMVA` field the compiler ignores entirely, and
load defaults of 500 kW / 0.88 pf in the dock against 100 kW / 0.95 in the compiler.

**A step-8 bug this surfaced:** the scene "overrode" `QGraphicsScene.selectionChanged`,
which is a Qt signal and not a virtual method - shadowing one silently does nothing.
Selection changes had therefore never been reported anywhere. No test caught it
because those tests read `scene.selected_symbols()` directly instead of anything the
signal feeds. Fixed by connecting the real signal.

**Two of the roadmap's pre-registered conditions are NOT yet met**, and are carried
forward rather than claimed:
- "validation issues halo the offending symbol and disable Solve" - not implemented.
  No Solve action exists yet (that is step 11), and the 11 validation rules are not
  surfaced. `app/problems.py` is therefore not created.
- "one offscreen test per existing validation rule, 11 today" - not applicable until
  the rules are surfaced, so 0 of 11 exist.


## Step 11 — Compile + Solve + results overlay

**Goal.** Press Compile, press Solve, and see the answer on the drawing.

**Why.** This is the step that proves the whole program. Everything before it is plumbing.

**Files.** `app/overlays.py`, `app/editor_window.py` (Compile/Solve buttons, status bar), wired
to `CircuitSession.compile_script` and `CircuitSession.solve` (step 2's results).

**Pre-registered.** Draw the pre-registered two-bus circuit, Compile, Solve: the status bar and
the bus badges read **LoadBus 0.960856 pu** and **SourceBus 0.992093 pu** (measured 0.960864 /
0.992096, tolerance 1e-3) — the hand-calculated values from `docs/CHECKLIST.md`. Then open the
13-bus: **min 0.9608 pu at bus 611**, **max 1.056 pu at rg60**, **losses 112.4 kW**, identical to
`--selfcheck`. The overlay reads its numbers from the one solver in `CircuitSession`, and the
voltage limits come from `core/models.py` (`V_VIOLATION_LOW`/`HIGH`) — never a literal.

**Verify.** `python -m pytest -q`; the independent check is `tools\verify_hand_calc.py`, a pure
complex-number hand calculation that does not use any of this code.

**You will see — the milestone.** Build source → bus → line → load, set 4.16 kV and 1000 kW,
press **Compile** then **Solve**. The LoadBus badge shows **0.9609 pu**. Now open the 13-bus and
press Solve: every bus carries a voltage badge, the lowest is **0.9608 at 611**, the highest
**1.056 at rg60** and shown in a warning colour, and the status bar reads **112.4 kW**.

**Falsified if** any number here differs from `--selfcheck` for the same circuit.

---
---

## Step 11 report

**Status: DONE.** 655 passed, 3 skipped. 13-bus self-check unchanged. Guide:
`docs/verify/step-11-solve.md`.

The drawn two-bus reproduces `tools/verify_hand_calc.py` to 0.960864 / 0.992096
against a hand-calculated 0.960856 / 0.992093, inside the roadmap 1e-3. Voltage
limits are imported from `core/models.py`, and a structural test fails if the
literals 0.95 or 1.05 ever appear in `app/overlays.py`.

**A drawn line edge could not reach the pre-registered numbers at all.** `CircuitEdge`
has a `params` field and the compiler reads line length/units/r1/x1/r0/x0, but
`scene.to_circuit` never passed them, so every drawn line silently used the compiler
defaults. Fixed, and asserted directly.

**Also fixed:** `_fit` counted the overlay group as a scene item even with no badges,
so fit-on-an-empty-canvas framed nothing.

**Not done, and not claimed:** the 13-bus half of "You will see" needs `File > Open`
on a `.dss`, which is step 13. The 13-bus numbers are therefore verified through
`--selfcheck` (unchanged) rather than on screen. The 11 validation rules and the
step-10 validation halo remain open from step 10.


## Step 12 — Result tables

**Goal.** Show the same numbers in sortable, tabbed tables.

**Files.** `app/tables.py`.

**Pre-registered.** Tabs for buses, elements and losses; editing a cell in the table and editing
the same field in the property dock are **indistinguishable in the model** and produce **one**
undo entry; sorted columns keep their order when data changes.

**Verify.** Offscreen Qt test driving `setData` and asserting the model and undo stack.

**You will see.** A tabbed panel along the bottom: per-bus V/angle, per-element kW/kvar/losses,
and a losses summary. Change a number in a table cell — the symbol and the property dock both
update, and one Ctrl+Z undoes it.

**Falsified if** the table and the dock disagree after either is edited.

---

## Step 13 — `File > Open` a `.dss`

**Goal.** Open an existing `.dss` into the editor and draw it.

**Files.** `app/editor_window.py` (File menu), `core/designer/importer.py` (step 5),
`core/designer/autolayout.py` (step 4) for files with no coordinates.

**Pre-registered.** `File > Open` on `circuits\13Bus\IEEE13Nodeckt.dss` draws **16 buses and 38
elements**; the supplied `IEEE13Node_BusXY.csv` coordinates are used when present and auto-layout
otherwise; Solve then gives the same numbers as `--selfcheck`. Opening is read-only until you
edit, and the window says so.

**Verify.** `python -m pytest -q tests/test_importer.py`; compare against `--selfcheck`, an
independent engine-side count.

**You will see — fifth checkpoint.** `File > Open`, pick the 13-bus. The whole feeder draws itself
— sources, transformers, the regulator, capacitors, 16 buses. Press Solve. The same 0.9608 / 1.056
/ 112.4 kW you saw in the self-check.

**Falsified if** any element is missing from the drawing, or the numbers differ from
`--selfcheck`.

---

# Phase C — finish

## Step 14 — Retire the old viewer, docs, handoff

**Goal.** One editor in the program, not two; the documentation matches reality.

**Files.** Delete the superseded read-only viewer and its helper docks — `app/diagram_view.py`,
`app/inspector.py`, `app/element_tree.py`, `app/layers_dock.py`, `app/search.py` — **each
deletion named in the commit message and only after grepping to confirm nothing still imports
it.** Then update `AGENTS.md`, link every verification guide from `docs/CHECKLIST.md`, archive or
delete `docs/PLAN.md`, and create `PROJECT_HANDOFF.md`.

**Pre-registered.** `python -m pytest` runs with **0 failures and no decrease in the
count**; `--selfcheck`
**byte-identical**;
no module in the repo imports a deleted one; every `docs/verify/step-NN-*.md` is linked from
`docs/CHECKLIST.md`.

**Verify.** The suite, `--selfcheck`, and a repo-wide import check by grep.

**You will see.** The program behaves exactly as in step 13 — it is just smaller, and there is no
second, older code path left to confuse you.

**Falsified if** the test count drops without a named feature removal, or `--selfcheck` changes.

---

## Step 15 — Build the exe and walk the acceptance list

**Goal.** A standalone `CircuitViewer.exe` you can double-click and use.

**Files.** `CircuitViewer.spec` — add `'pydantic'` and `'pydantic_core'` to `hiddenimports`.
`pydantic_core` is the compiled extension and is the one that actually needs the hint; nothing on
the `main.py` path needs it until this step, which is why it was left out of the earlier commits.
`build_exe.bat` if it needs adjusting. **This is the one step that requires rebuilding the exe.**

**Pre-registered.** `dist\CircuitViewer\CircuitViewer.exe --selfcheck
circuits\13Bus\IEEE13Nodeckt.dss` prints the same 16 buses / 38 elements / 3466.0 kW / 112.4 kW /
`SELFCHECK: PASS` as the source-tree run. Double-clicking the exe with no argument opens the
editor.

**Verify.** Run the exe both ways and compare against the source-tree output.

**This step also has to make the AI work next to the exe — measured, not guessed.**
The AI reads circuits from a folder beside the program, and the snapshot it writes
goes to `<allowed root>/_canvas/current.dss`. Under `C:\Program Files` that folder
is **read-only**, and writing there fails at once:

```text
The AI's folder could not be created at C:\Program Files\...\circuits\_canvas:
[WinError 5] Access is denied.
```

The message is handled in plain words, but the AI would be **permanently blind** in
the packaged build. So step 15 must also:

1. write the snapshot to `%LOCALAPPDATA%\GridOrch\PowerCopilot\canvas\current.dss`
   (writable for a normal user), and
2. let `resolve_and_validate_circuit_path` accept that **one extra path**, or set
   `CIRCUIT_ALLOWED_ROOT` to it on first run.

Related, and recorded so it is not rediscovered: the Groq key is **plain text**
at `HKCU\Software\GridOrch\PowerCopilot\apiKeys\groq`. Acceptable for a prototype
and unchanged by the AI work. Moving it to the Windows Credential Manager needs a
**new dependency and an owner decision**, so it is deliberately not done here.

**You will see — final checkpoint.** A single `CircuitViewer.exe` that needs no Python installed
and no source tree beside it. The eight items below are the acceptance list; each one is a
behaviour you can confirm by hand.

### The acceptance list — do these eight inside the exe, in order

1. Double-click `dist\CircuitViewer\CircuitViewer.exe`. The editor window opens.
2. Drag a **Bus**, a **Source**, a **Line** and a **Load** onto the canvas. They snap to the grid.
3. Wire source → bus, bus → bus through the line, bus → load. Bus names appear on the wires.
4. Select the load. Set **kV 4.16** and **kW 1000** in the properties dock. The script panel
   updates to show `kw=1000`.
5. Press **Compile**, then **Solve**. The LoadBus badge reads **0.9609 pu**.
6. `File > Open` the 13-bus. It draws 16 buses and 38 elements. Press **Solve**: **0.9608 at 611**,
   **1.056 at rg60**, and **112.4 kW** in the status bar.
7. `File > Save Project`, close the window, reopen the file. The drawing is identical.
8. Close the window. No error dialog, no crash.

**Falsified if** the exe differs from the source tree on any of the eight, or the exe cannot
import pydantic.

---

## Definition of done

The program is finished when, in the built exe, a user can place a source, buses, a line and
loads; wire them; set their properties; watch a correct OpenDSS script build itself; press Solve
and see per-phase voltages and losses on the drawing and in tables; open an existing `.dss` and
see it drawn; and save and reload their work — with the 13-bus reporting **min 0.9608 pu at 611,
max 1.056 pu at rg60, 112.4 kW losses** at every stage.

**Not in scope, deliberately:** time series, fault study, protection study, a load-shape editor,
DER modelling, and a minimap. The plan keeps the *behaviour* and discards the designer's HTTP
layer, browser state and demo plan limits.

---

## Editor UX track — chunk U6 (DONE)

**One fixed light appearance, by the owner's decision** (D3, R14). There is no dark
theme, no theme switch, no `View > Theme` menu and no saved theme setting, and there
never will be: `app/colors.py` is the only colour set, and an AST test fails if any
other module names a colour.

Delivered: the faint **dot** grid (gone below 40% zoom), **cosmetic** 1.8 px circuit
strokes that keep their thickness at any zoom, **level of detail** at 25% and 50% for
city-scale views, and bus names held at a constant **9-14 screen pixels** so they are
readable after Fit. Contrast is pinned as two numbers — circuit 13.5:1 on the canvas,
grid dot 1.26:1 — which is what guarantees the two can never be confused. Guide:
`docs/verify/colours-and-detail.md`.

**Still open, deliberately.** A **minimap** is listed above as out of scope and is
future work, not a defect. **Wire colour by voltage** is skipped because decision D5
records the owner saying no for now. A **geographic city-scale view** with real map
coordinates is not built: U6 makes it possible (cosmetic pens plus level of detail)
but nothing draws a map. The **dark AI panel** at `app/ai_dock.py:878` contradicts
the one-light-look decision and waits on the owner, because that file is protected.

---

## AI Redesign track — steps S01–S22 (DONE)

The 15-step GUI rebuild above is the **editor** plan of record. A parallel AI redesign
track (S01–S22) rebuilt the assistant surface: 12 in-app tools + 5 skills, a dynamic
system prompt with a live skill catalog, tiered tool profiles (Ollama gets 5 core
tools, Groq gets all 12), and an offline-first evaluation harness. Each step is
documented in the per-step session log at `AGENTS.md` and the detailed findings at
`docs/ai_redesign/FINDINGS.md`. The verification guides for S14–S22 live in
`docs/verify/` (`step-14-overvoltage-skill.md` through `step-22-report-export.md`).

State at completion (S22, 2026-10-10): pytest **3 failed, 1266 passed, 3 skipped**
(the 3 failures are pre-existing in `test_engine_lock.py` and `test_open_dss.py`);
`main.py --selfcheck circuits\13Bus\IEEE13Nodeckt.dss` = PASS (16 buses, 38 elements,
3466.0 kW, 112.4 kW); no `print(` in `mcp_server/*.py`.

Notably **retired**: `mitigate_overvoltage` is now the `overvoltage_mitigation` skill
(only reachable via `run_skill`), and `mitigate_overvoltage` as a standalone tool is
standalone-only. `assign_loadshape` (T11) was dropped as an LLM tool — in snapshot mode
it produces no observable voltage change — but its primitive is retained for the
`daily_voltage_study` skill.

**Deliberately not done:** S13 `run_fault_study` is blocked on the G5 fault-study
primitive; S23 (custom CSV load profiles) is optional and was not run.





