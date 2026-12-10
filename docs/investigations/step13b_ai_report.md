# Step 13b + AI dock — pre-flight, pre-registration and report

Engineering record for four phases: (0) baseline, (1) the reproduced teardown
defect and crash-log hygiene, (2) step 13b Save/Open Project, (3) the AI dock in
the new editor. Non-developer guides:
[`docs/verify/step-13b-save-open-project.md`](../verify/step-13b-save-open-project.md),
[`docs/verify/ai-dock-in-editor.md`](../verify/ai-dock-in-editor.md).

Every claim is labelled **READ** (source, file:line), **RAN** (executed, output
quoted), **INFERRED** or **UNKNOWN**. Each phase's pre-registered outcomes were
written BEFORE that phase's code and are recorded below against what actually
happened.

---

# PHASE 0 — Baseline (no code changed)

Head at entry: `d267a06 docs: refresh CLAUDE_BRIEFING.md - step 13 done, 791
tests, and a request for next steps`, branch `feature/etap-style-editor`.
`git status --short` printed nothing (RAN).

| Check | Command | Result (RAN) |
|---|---|---|
| pytest (run A) | `.\.venv\Scripts\python.exe -m pytest --junitxml=%TEMP%\junit_p0_a.xml` | `791 passed, 3 skipped in 38.69s`; JUnit `tests=794 failures=0 errors=0 skipped=3` |
| pytest (run B) | same, `junit_p0_b.xml` | `791 passed, 3 skipped in 37.25s`; JUnit `tests=794 failures=0 errors=0 skipped=3` |
| selfcheck | `.\.venv\Scripts\python.exe main.py --selfcheck circuits\13Bus\IEEE13Nodeckt.dss` | `Total Load: 3466.0 kW`, `Losses: 112.4 kW`, `SELFCHECK: PASS` |
| hand calc | `.\.venv\Scripts\python.exe tools\verify_hand_calc.py` | `FINAL: LoadBus voltage = 0.960856 pu (pre-registered 0.960856, match: True)` |
| smoke, windows | `.\.venv\Scripts\python.exe tools\gui_smoke_loop.py --runs 40 --platform windows` | `exit codes: {0: 40} timeouts=0`, `non-0xe0465043 fatal exceptions: 0`, `python-level tracebacks: 9 in 9 of 40 runs`, all `RuntimeError: libshiboken: Internal C++ object (CircuitScene) already deleted.` |

**The floor is 791 passed / 3 skipped (794 collected), not the 791 the briefing
guessed at and not the 434 the ROADMAP's invariant line still prints.** Both runs
were byte-identical in counts, so the suite is not order-flaky and the floor
stands. The 9/40 traceback rate (22.5%) sits inside the triage's recorded
25-40% band (triage §4) and is the Phase-1 target.

---

# PHASE 1 — Teardown defect and crash-log hygiene

## 1.1 The defect, restated from evidence (READ)

The triage's §4 stack is still current: `app/editor_window.py:473` connects
`undo_stack.indexChanged` to a lambda that calls `_on_undo_index_changed`
(`:723-725`) → `refresh_script` (`:671-692`) → `scene.to_circuit()`
(`app/scene.py:352-385`) → `scene.symbols()`. The stack is a QObject child of the
window (`editor_window.py:458`), the scene is a plain Python attribute, and
`EditorWindow` has **no** `closeEvent`, **no** `deleteLater` and **no** signal
disconnect anywhere (READ: `Select-String -Path app\editor_window.py -Pattern
'QTimer|deleteLater|singleShot'` prints nothing). So at teardown Qt destroys the
stack, `QUndoStack::~QUndoStack` emits `indexChanged(-1)`, and the slot runs
against a `CircuitScene` whose C++ object is already gone.

## 1.2 Pre-registered outcomes (written before the code)

1. `tools\gui_smoke_loop.py --runs 40 --platform windows` → `exit codes: {0: 40}`
   and **`python-level tracebacks ... 0 in 0 of 40 runs`**.
2. `--runs 40 --platform offscreen` → the same: `{0: 40}`, `0 in 0 of 40`.
3. `non-0xe0465043 fatal exceptions: 0` in both loops; driver's own exit code 0.
4. pytest ≥ 791 passed, exactly 3 skipped, no regressions.
5. `--selfcheck` and `verify_hand_calc.py` byte-identical to Phase 0.
6. One per-session crash file named `crash-<yyyymmdd-HHMMSS>-<pid>.log`, banner
   first (timestamp, `sys.argv`, `sys.frozen`, python version, git revision or
   the literal `unknown`), newest 10 kept, `faulthandler` still enabled,
   `crash.log` and `startup.log` untouched.
7. The smoke loop writes nothing into `%LOCALAPPDATA%\GridOrch\PowerCopilot`.

If (1) or (2) misses, STOP and report the surviving stack — no guard, no
`except`, no tolerance change.

## 1.3 Actual vs. pre-registered

| Pre-registered | Actual (RAN) | Met |
|---|---|---|
| windows 40x: `{0: 40}`, `0 in 0 of 40` | `exit codes: {0: 40} timeouts=0`, `python-level tracebacks ... 0 in 0 of 40 runs`, `non-0xe0465043 fatal exceptions: 0` | **yes** (baseline 9 in 9) |
| offscreen 40x: same | identical: `{0: 40}`, `0 in 0 of 40`, non-FPC 0 | **yes** |
| pytest ≥ 791, 3 skipped | `802 passed, 3 skipped`; JUnit `tests=805 failures=0 errors=0 skipped=3`. Baseline 791 + 11 new | **yes** |
| selfcheck / hand calc unchanged | `SELFCHECK: PASS`, `3466.0 kW`, `112.4 kW`; `0.960856 pu, match: True` | **yes** |
| one session file, bannered, 10 kept | RAN: `crash-20261003-015059-8584.log`, banner names `argv ['main.py','--selfcheck',...]`, `git d267a06c6a8b`, `python 3.14.6` | **yes** |
| the harness writes nothing into `%LOCALAPPDATA%\GridOrch\PowerCopilot` | RAN: after both 40-run loops the directory holds `crash.log`, `startup.log` and ONE session file — and that one is from my own `--selfcheck` run at 01:50:59, not from any of the 80 harness runs | **yes** |

### What was done (READ of the diff)

`EditorWindow.closeEvent` (app/editor_window.py) in this order: set
`_closing`; close the AI dock if one is mounted (its `closeEvent` cancels the
turn, stops the 1 s `/api/tags` poll and joins the probe thread);
`undo_stack.indexChanged.disconnect(self._on_undo_stack_index_changed)`;
`blockSignals(True)`; `clear()`; then `super().closeEvent(event)`. The
connection at `__init__` changed from `lambda _: self._on_undo_index_changed()`
to the named slot, because a lambda cannot be disconnected by name and a
closure over `self` is precisely the reference that keeps the dying window
reachable.

**One narrow guard, reported as required:** `_on_undo_stack_index_changed` reads
`self._closing` and returns. It exists only to refuse a signal that was already
queued before the disconnect landed. `refresh_script` and `_on_undo_index_changed`
carry no new guard, and
`test_the_flag_guard_refuses_a_late_signal_but_refresh_script_stays_unguarded`
fails if a `RuntimeError` swallow or an `isValid()` check is ever added to them.

`_sync_actions`' existing `except RuntimeError` and `_on_scene_selection_changed`'s
were left in place (they pre-date this step and guard a different, already-known
shutdown race); their comments now say so and point at `closeEvent`.

### The six Qt6Gui access violations: UNKNOWN

**UNKNOWN, and deliberately not upgraded.** The triage's H1 calls this defect
"the same dangling-reference condition as the native crash, seen from the Python
side" and H2 assigns the six `0xc0000005` records to a different Qt lifetime bug
(triage §5). Fixing the Python-visible instance removes the evidence for H1 but
produces **no** evidence about H2: the fix is in `app/`, and triage §3 established
that none of the six crashing processes had a `main.py` session running. Nothing
observed in Phase 1 either confirms or refutes them. `Qt6Gui.dll+0x2bc5e5`
remains unsymbolized and unattributed.

### LocalDumps — the exact commands the owner would run, and why it needs approval

This **changes a registry key and writes full process dumps to disk**, so it is
the owner's decision, not mine. Per-user, so no elevation is needed:

```powershell
$key = 'HKCU:\SOFTWARE\Microsoft\Windows\Windows Error Reporting\LocalDumps\python.exe'
New-Item -Path $key -Force | Out-Null
New-ItemProperty -Path $key -Name 'DumpType'   -Value 2 -PropertyType DWord   -Force | Out-Null
New-ItemProperty -Path $key -Name 'DumpFolder' -Value "$env:LOCALAPPDATA\CrashDumps" -PropertyType String -Force | Out-Null
New-ItemProperty -Path $key -Name 'DumpCount'  -Value 10 -PropertyType DWord   -Force | Out-Null
```

`DumpType=2` is the **full** dump. `DumpType=1` is a mini-dump, which triage §6
E2 already rejected: the existing `%LOCALAPPDATA%\CrashDumps` mini-dumps contain
no Python heap strings (`probe`, `main.py`, `dss_python_backend`,
`CircuitScene` all count 0 in a raw scan) and so cannot attribute the fault.
`DumpCount=10` bounds it. To undo, remove the `...\LocalDumps\python.exe` key.
Resolve with WinDbg (`winget install Microsoft.WinDbg`, then `windbg -z <dump>`,
`.ecxr`, `kb`) or symbolize with `cdb`.

---

# PHASE 2 — Step 13b: `File > Save / Open Project` (JSON)

## 2.1 Pre-flight, measured before any code (RAN)

Measured by opening the 13-bus in the real window and dumping
`core.designer.project.project_to_dict(scene.to_circuit())`:

| Question | Answer (RAN) |
|---|---|
| Envelope | exactly `{"schemaVersion": 1, "circuit": {...}}` |
| Inner version | `circuit.version = 1`, carried verbatim and never interpreted (project.py:8-14) |
| Positions | YES — each node writes `{id, type, params, position, width, height}`; `position` is `{x,y}`, `width`/`height` null for an imported drawing |
| Edges | YES — `waypoints` (null here), `sourceHandle`, `targetHandle` |
| Passthrough | YES, `circuit.passthrough`; 0 for the 13-bus, populated for a file with a Monitor/Reactor |
| Line codes | YES, `circuit.lineCodes`, **7 entries** for the 13-bus — without them the compiled script names `mtx601` and the engine refuses it |
| TCC curves | YES, `circuit.tccCurves` (0 here) |
| Load shapes | YES, `circuit.loadShapes` (0 here) |
| Comments | YES, `circuit.comments`, **23 entries** for the 13-bus |
| `busNames` | YES (0 for the 13-bus) |
| Solver settings | YES: `base_frequency`, `algorithm`, `tolerance`, `max_iterations` |
| Field-for-field round trip | RAN: all 11 `CARRIED_FIELDS` compare `==` after `save_project` + `load_project`; 36,548 bytes |

**What is lost, by name:** nothing electrical. What is *not* in the project file
and never was: symbol pixel sizes (`width`/`height` are null — the shapes are
code), the layer/colour choices and the zoom/pan. None of them changes a number.

**One thing this pre-flight surfaced that Open Project depends on** (2c): the
engine `chdir`s into the circuit directory after a solve, so a *relative* path
handed to `open_dss` resolves against the wrong directory. The step-13 report
recorded that as UNKNOWN and unfixed; a second entry point would inherit it, so
step 13b fixes it.

## 2.2 Pre-registered outcomes (written before the code)

1. 13-bus: open_dss → Save → **new window** → Open Project: `to_circuit()` equals
   the saved `Circuit` field for field, **including positions and all
   `CARRIED_FIELDS`**, passthrough included.
2. Script-panel text **byte for byte identical** before save and after reopen.
3. After Compile+Solve on the reopened drawing: **16 buses, 38 elements, load
   3466.0 ±0.1 kW, losses 112.4 ±0.5 kW, every bus within 1e-4 pu** of the
   file-loaded result.
4. Same for `circuits\demo\two_bus_emitted.dss` **and** for a small circuit
   hand-placed through the real palette/scene gestures.
5. A corrupt or wrong-version file leaves the canvas **byte-identical** and shows
   a visible error.
6. Save marks clean; any edit marks dirty; undo back to the saved index marks
   clean again — using `QUndoStack`'s own **clean state**, not a hand-rolled flag.

If (1)-(3) miss: STOP, report the delta and the field responsible.

## 2.3 Actual vs. pre-registered

| Pre-registered | Actual | Met |
|---|---|---|
| (1) field-for-field round trip incl. positions and CARRIED_FIELDS | RAN `test_the_reopened_drawing_equals_the_saved_one_field_for_field`: two real windows, all 11 `CARRIED_FIELDS` `==`, positions equal node by node, nodes and edges equal **keyed by id** | **yes** |
| (2) script-panel text identical byte for byte | **NO on the first run — and that is the finding.** See below | fixed at the root |
| (3) reopened 13-bus solves to the selfcheck numbers | RAN: 16 buses, 38 elements, 3466.0 kW, 112.4 kW, worst per-bus delta ≤ 1e-4 pu against `core.loader.load_circuit` | **yes** |
| (4) same for the demo file and a hand-placed circuit | RAN: demo 2 buses / 1000.0 kW; hand-placed 4 symbols + 3 wires solves to **0.960856 pu** (the `tools/verify_hand_calc.py` number) and 31.294 kW | **yes** |
| (5) a bad file changes nothing | RAN, three shapes (corrupt JSON, `schemaVersion: 99`, a bare circuit document) plus a missing file: canvas byte-identical, undo count unchanged, error named in the log | **yes** |
| (6) clean/dirty from `QUndoStack` | RAN: edit dirties, `save_project` calls `setClean()`, a later edit dirties again, undo back to the saved index is clean. `window.isWindowModified()` follows, driven by `cleanChanged` | **yes** |

### Pre-registered (2) missed on the first run, and what it was

The first run failed with the two scripts differing by a few hundred characters.
**No field was lost.** `to_circuit()` walked `self.symbols()` and `self.wires()`,
and Qt returns scene items in **stacking order** — which changes when a canvas is
rebuilt, because `load_circuit` adds items in model order while the three
overlays sit at their own depths. So two canvases holding identical data emitted
the same elements in a different order, and `compile_circuit` emits in list
order. The responsible thing was **ordering, not data**, and it was fixed at the
root (`to_circuit()` now sorts by natural id order, so `n10` follows `n9`) rather
than by loosening the byte-for-byte assertion. Re-ran: identical.

### Two more real defects found while building this, both fixed at the root

1. **`_on_new` gained a modal dialog.** Adding the Save/Discard/Cancel prompt to
   `File > New` meant every scripted caller of `_on_new` — four tests and
   `tools/gui_smoke_loop.py`'s clear-canvas step — blocked on a real
   `QMessageBox.exec()`. Two full pytest runs hung before this showed up. Fixed by
   splitting the operation (`_on_new`, no prompt) from the menu item
   (`_on_new_asked`, prompts then calls it), so the harness and the tests keep
   working and a user still gets the prompt.
2. **Relative paths broke after a solve, and `Path.resolve()` did not fix it.**
   The first attempt resolved with `Path(path).resolve()` at entry — which is
   wrong, because `resolve()` uses `Path.cwd()`, and `opendssdirect` has by then
   moved the process working directory into the circuit's own directory. The test
   still failed. The fix is `STARTUP_CWD`, captured at import before anything can
   move it, and `_resolve_path()` resolving against that. This is the item the
   step-13 report recorded as UNKNOWN; it is now closed and tested.

Phase 2 totals: 802 → **823 passed, 3 skipped** (826 collected), 21 new tests.
`--selfcheck` and `verify_hand_calc.py` unchanged.

---

# PHASE 3 — AI dock in the new editor: **STOPPED**

## 3.1 The pre-flight, and why it stopped (READ)

The brief says: *"If the AI tool thread and the GUI can touch the OpenDSS engine
concurrently without the lock, STOP and report it — do not guess."* That is
exactly what the code says, so Phase 3 is reported here rather than built.

### How the dock is mounted today (READ)

`app/main_window.py:305-314` is the whole integration:

```
self._ai_dock = AIDock(self._session)          # the ONE shared CircuitSession
self._ai_dock.set_cloud_keys(*self._load_cloud_keys())
self._ai_dock.circuit_state_changed.connect(self._on_ai_circuit_state_changed)
self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self._ai_dock)
self.tabifyDockWidget(self._inspector_dock, self._ai_dock)
```

Mounting it in `EditorWindow` needs only the constructor argument, the cloud keys
and the `circuit_state_changed` connection. The dock owns its own threads:
`ModelRefreshWorker` (a 1 s `/api/tags` poll, `ai_dock.py:787`) started from the
constructor, and `AIAssistantWorker` per turn (`ai_dock.py:1047`), both stopped and
joined by `AIDock.closeEvent` (`ai_dock.py:1128`).

### The path sandbox (READ)

`mcp_server/tools.py:17-92`: `get_allowed_root()` returns `$CIRCUIT_ALLOWED_ROOT`
or `<repo>/circuits`; `resolve_and_validate_circuit_path()` requires the result to
be inside that root, to end `.dss`, and to exist. The brief's design — write the
emitted script to a snapshot file under the allowed root — fits exactly and needs
no AI-side change.

### The lock topology — this is the problem (READ)

There are **two independent serializations** over one process-wide OpenDSS
singleton, and they do not know about each other:

| Path | How it reaches the engine | Serialized by |
|---|---|---|
| AI tools, and the GUI's Compile/Solve | `CircuitSession` calls `dss.*` **directly on the calling thread** (`core/session.py:9`; 31 `with self._lock` sites; an `RLock` per session at `:152`) | `session._lock` |
| `File > Open Circuit...` | `import_dss_path` → `importer.import_dss_files` is `@engine.on_engine_thread` (`core/designer/importer.py:219`) | `core/designer/engine.py`: a **single-worker** `ThreadPoolExecutor` (`:82`) plus its **own** module `_lock` (`:35`) |

`core/session.py` never references the designer package (RAN:
`Select-String -Path core\session.py -Pattern 'designer'` → **0** hits). The two
locks are disjoint and both are held while native DSS code runs.

**The race, concretely.** Today every engine operation in the editor runs on the
GUI thread, so this is latent. The moment `AIDock` is mounted, its
`AIAssistantWorker` QThread calls
`tools/ollama_utils.execute_session_tool` → `mcp_server.tools` → `CircuitSession`
(`ai_dock.py:226`). Now:

1. the user clicks `File > Open Circuit...`; the GUI thread submits the import to
   the designer engine thread and **blocks waiting** for it, and
2. an AI turn is in flight on its worker thread inside `session.solve()`, holding
   `session._lock` and executing `dss.Solution.Solve()` **on that worker thread**,

while the designer engine thread is concurrently running `dss.Text.Command` for
the import. `session._lock` does not exclude the designer; the designer's lock and
single worker do not exclude the session. **Both are inside the non-thread-safe
DSS C library at the same time.**

The root of it: `core/session.py` is documented as "the ONLY door to OpenDSS",
and `core/designer/` is a second door with a separate lock.

### Why I did not fix it and carry on

The permitted change to `core/session.py` is additive-only, and every honest fix
needs a decision that is not mine to make:

- **Make `CircuitSession` take the designer's engine lock.** Correct, but it puts
  a `core.designer` dependency inside `core/session.py` — an inversion of the
  layering the repo's rules are built on — and would serialize every AI call
  behind a possibly 30 s import.
- **Make the designer's `on_engine_thread` funnel through `session._lock`.**
  Touches `core/designer/engine.py`, which several tests exercise directly, and
  risks the deadlock the decorator's own comment warns about ("Decorated
  functions must not call each other (single worker — a nested submit would
  deadlock)").
- **Serialize in the GUI**: wrap every editor engine call in the session lock. It
  works, but it silently makes a long solve block the AI and vice versa, and it
  leaves the hole open for anything else that imports later.

`AGENTS.md` rule 6: "If unsure, ask. Don't guess."

### What Phase 3 would have needed — specified, not guessed

1. **One engine lock, decided once.** Recommended: give `core/designer/engine.py`
   ownership of a single process-wide lock and have `CircuitSession` take it
   around every direct `dss.*` call — making the claim in its docstring true
   rather than aspirational. **Needs the owner's decision.**
2. Mount `AIDock(self._ensure_session())` as a third tab in the existing
   right-hand group, plus `set_cloud_keys` from a `QSettings` read and the
   `circuit_state_changed` connection. Shared-session identity is testable
   already.
3. `AIDock.__init__` makes a **synchronous `list_ollama_models()` call**
   (`ai_dock.py:882`) — a network round trip on the GUI thread during window
   construction. "The window must show before any provider probe finishes" is
   therefore **not satisfiable without editing `app/ai_dock.py`**, which this
   phase may not do. Either the rule is relaxed or the dock's authors defer it.
4. Snapshot: write `self.script_view.toPlainText()` to
   `<allowed_root>/_canvas/current.dss` on Compile and on an explicit action. The
   panel text is already the exact compiled output, so the snapshot cannot drift
   from what the user sees.
5. **Divergence detection (3d-ii) needs no `core/session.py` change at all** — the
   dock already emits `circuit_state_changed(name)` from the worker for
   `load_circuit`, `load_solve_getvoltages`, `solve_powerflow` and
   `mitigate_overvoltage` (`ai_dock.py:229-241`), so the GUI can react to an
   AI-driven engine change from that signal alone. Useful result to carry forward.

### Recommendations, out of scope here (unchanged from the brief)

Plan/apply split of `mitigate_overvoltage`; AI editing of the drawing via
structured `Circuit` edit ops in a Qt-free core module; a live Groq check; a
user-facing indicator of which provider is active.

### Phase 3 effect on the verify block

None of the pre-registered Phase-3 numbers were run, because no Phase-3 code
exists to run them. The Phase-1 smoke loops and test counts above stand as the
last measured state.