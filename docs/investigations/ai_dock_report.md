# AI dock in PowerCopilot — inventory, pre-registration and report

Engineering record for bringing the old "Circuit Viewer" AI into the new
PowerCopilot editor. **ADAPT, do not rewrite.** Non-developer guide:
[`docs/verify/ai-dock-in-editor.md`](../verify/ai-dock-in-editor.md).

Every claim is labelled **READ** (source, file:line), **RAN** (executed, output
quoted), **INFERRED** or **UNKNOWN**. Each part's pre-registered outcomes were
written BEFORE that part's code.

Plain words throughout: the "AI dock" is the chat panel with the circuit tools;
a "snapshot" is a plain text file holding exactly what the script panel shows.

---

# PART 0 — Baseline and AI inventory (no code changed)

## 0a. The floor, measured (RAN)

Head at entry: `9f9a100`, branch `feature/etap-style-editor`. `git status --short`
printed nothing (RAN).

| Check | Command | Result (RAN) |
|---|---|---|
| pytest | `.\.venv\Scripts\python.exe -m pytest` | **823 passed, 3 skipped** in 91.10s |
| selfcheck | `.\.venv\Scripts\python.exe main.py --selfcheck circuits\13Bus\IEEE13Nodeckt.dss` | `Total Load: 3466.0 kW`, `Losses: 112.4 kW`, `SELFCHECK: PASS` |
| hand calc | `.\.venv\Scripts\python.exe tools\verify_hand_calc.py` | `FINAL: LoadBus voltage = 0.960856 pu (pre-registered 0.960856, match: True)` |
| smoke loop | `.\.venv\Scripts\python.exe tools\gui_smoke_loop.py --runs 5 --platform windows` | `exit codes: {0: 5} timeouts=0`, `non-0xe0465043 fatal exceptions: 0`, `python-level tracebacks ... 0 in 0 of 5 runs` |

**The floor for every part below is 823 passed / 3 skipped.** The test count
never decreases. `--selfcheck` must keep printing 16 buses / 38 elements /
3466.0 kW / 112.4 kW / PASS, and `verify_hand_calc.py` must keep 0.960856.

## 0b. Every AI-related file, and what happens to it

| File | What it does | Verdict | What must change for PowerCopilot |
|---|---|---|---|
| `app/ai_dock.py` (1015 lines) | The chat panel: provider picker, model picker, chat view, the turn loop, the Ollama poll thread | **ADAPT** | Say PowerCopilot not Circuit Viewer; default provider Groq; no Ollama poll at startup; no network while building; say "drawing snapshot" not "loaded file" |
| `app/groq_worker.py` (41 lines) | Same turn loop without the app-forced tool call | **KEEP** | Nothing. It is the default provider's worker |
| `app/api_key_dialog.py` (94 lines) | The one place a cloud key is typed | **KEEP** | Its docstring names the old settings name |
| `app/main_window.py` (743 lines) | The OLD window. Owns `QSettings("GridOrch","CircuitViewer")`, `_load_cloud_keys`, the dock mounting at :305-314 | **KEEP as-is** (retired in step 14) | The key settings logic MOVES to a shared module; main_window calls it (tiny diff) |
| `tools/ollama_utils.py` (754 lines) | Ollama client, SYSTEM_PROMPT, hardware detection, `execute_session_tool` (the ONE tool dispatcher), `get_ollama_tools_for_session` | **KEEP, adapt** | SYSTEM_PROMPT says PowerCopilot and describes a drawn snapshot |
| `tools/groq_utils.py` (478 lines) | Groq client, `GROQ_MODEL`, payload build, rate-limit retry, error mapping | **KEEP** | Read the key from the shared settings module; a short plain-words message for every failure |
| `tools/gemini_utils.py` (224 lines) | Gemini client, `GEMINI_MODEL` | **OFF (future)** | Nothing yet. Code stays, hidden in the UI |
| `tools/groq_live_check.py` | Does not exist | **NEW** | A small script that checks the live Groq path |
| `mcp_server/server.py` (114 lines) | Registers the five tools with the descriptions the model reads | **ADAPT** | Say PowerCopilot; say "drawing snapshot"; point at `_canvas/current.dss` |
| `mcp_server/tools.py` (360 lines) | The five tools; `get_allowed_root()`; the path sandbox | **ADAPT (small)** | Docstrings only. The sandbox rules stay exactly as they are |
| `core/skills/overvoltage_mitigation.py` (705 lines) | The logic behind `mitigate_overvoltage` | **KEEP — not edited** | Only if a data shape breaks. Nothing so far |
| `core/session.py` (759 lines) | The only door to OpenDSS; its own `RLock` at :152, used 31 times | **ADAPT (2 lines)** | Use the shared engine lock instead of its own |
| `core/designer/engine.py` | The single engine worker + its own module `_lock` at :35 | **ADAPT (1 line)** | Take the shared lock inside the decorated body |
| `tests/test_groq_worker.py`, `test_groq_multi_round.py`, `test_groq_utils.py` | Groq loop and transport | **KEEP passing** | — |
| `tests/test_ai_dock_model_selector.py`, `test_ai_dock_round2_guard.py` | Dock behaviour, fake Ollama | **KEEP passing** | May need the provider default updated — an intended behaviour change, named in Part B |
| `tests/test_api_key_settings.py` | Key entry through the OLD window | **KEEP passing** | The old window still works |
| `tests/test_free_typed_prompts.py`, `test_model_facing_result.py`, `test_live_refresh.py` | Prompt text and the engine-refresh signal | **KEEP passing** | — |
| Chat history | `AIDock._messages`, in memory only; never written to disk (READ `app/ai_dock.py:689`) | **KEEP** | Nothing |
| Key storage | `QSettings("GridOrch", "CircuitViewer")`, names `apiKeys/gemini`, `apiKeys/groq` | **ADAPT** | Read the new name, fall back to the old one |

## 0c. The plain-words answers

### (i) Where AI code is tied to the OLD window

| What | Where | Verdict |
|---|---|---|
| The dock is created | `app/main_window.py:305` `AIDock(self._session)` | Copied into the new window's own wiring; main_window is NOT imported |
| Keys are read | `app/main_window.py:243-252` `_load_cloud_keys` | MOVES to the shared settings module |
| Keys are saved | `app/main_window.py:254-264` `_show_api_key_dialog` | MOVES to the shared settings module |
| An AI tool changed the engine | `app/main_window.py:676-695` `_on_ai_circuit_state_changed` | ADAPTED for the new window: it must NOT redraw, only warn |
| The dock's teardown | `app/ai_dock.py:1128` `closeEvent`, already called by `EditorWindow.closeEvent` at `app/editor_window.py:574-576` via `self._docks["ai"]` | Already handled — written in step 13b for exactly this |

The dock itself has **no** import of `main_window` and no old signal names; it
only needs its session passed in (READ `app/ai_dock.py:684`).

### (ii) Strings that still say "Circuit Viewer"

| File:line | The text |
|---|---|
| `app/ai_dock.py:1` | docstring "AI Assistant dock widget for OpenDSS Circuit Viewer" |
| `app/api_key_dialog.py:8` | docstring names the old settings name |
| `app/main_window.py:142,145,240,504,784,785,838` | the old window's title, settings name and comments (retired in step 14) |
| `app/theme.py:1`, `app/__init__.py:1` | docstrings |
| `tools/ollama_utils.py:100` | **SYSTEM_PROMPT**: "You are an OpenDSS power distribution assistant for Circuit Viewer." |
| `tools/ollama_utils.py` ~line 63 | a comment about the frozen app |
| `mcp_server/server.py:19-20` | `name="circuit-viewer"`, `instructions="OpenDSS Circuit Viewer MCP Server"` |
| `mcp_server/__init__.py:1`, `core/export.py:29`, `core/designer/settings.py:27` | docstrings |

Docs also say it. `docs/ai/PROGRESS.md` is FROZEN and is not edited.

### (iii) Where the Groq key is stored today

- **Today:** `QSettings("GridOrch", "CircuitViewer")` → on Windows
  `HKCU\Software\GridOrch\CircuitViewer`, name `apiKeys/groq`
  (READ `app/main_window.py:145`, `:250-251`).
- The new app's crash folder already uses the new name
  `%LOCALAPPDATA%\GridOrch\PowerCopilot` (READ `main.py:30`), but
  `EditorWindow` creates **no QSettings at all** today (RAN: `Select-String`
  for `QSettings` in `app/editor_window.py` prints nothing).
- **So yes, this would hide the saved key.** The new window must read
  `GridOrch/PowerCopilot` first and fall back to `GridOrch/CircuitViewer`,
  copying the old value across (B2).
- Checked on this machine without printing the value (RAN): a Groq key **is**
  stored under `GridOrch/CircuitViewer`, and **none** under
  `GridOrch/PowerCopilot`. That is exactly the case the fallback exists for.

### (iv) The default Groq model name in the code

`GROQ_MODEL = "openai/gpt-oss-120b"` (READ `tools/groq_utils.py:82`).
Gemini: `GEMINI_MODEL = "gemini-3.5-flash-lite"` (`tools/gemini_utils.py:55`).
Ollama: `DEFAULT_MODEL = "qwen2.5-coder:7b"` (`tools/ollama_utils.py:36`).

### (v) Which AI features need a file path, and which need the live engine

| Tool | Needs a file path? | What it really touches |
|---|---|---|
| `load_circuit` | **Yes** — a `.dss` inside the allowed root | the live engine |
| `load_solve_getvoltages` | Yes, unless the name is empty (then reuse what is loaded) | the live engine |
| `solve_powerflow` | No | the live engine |
| `get_all_bus_voltages` | No | reads the live engine's last solve |
| `mitigate_overvoltage` | No | **changes** the live engine (taps, reactor, capacitors) |

Only "load a circuit by name" needs a path. In PowerCopilot the circuit is a
**drawing**, not a named file, so a snapshot file (`_canvas/current.dss`) is
what the AI is pointed at. The sandbox is not widened.

### (vi) The allowed root, and the packaged exe

`get_allowed_root()` returns `$CIRCUIT_ALLOWED_ROOT` if set, otherwise
`<repo>/circuits` (READ `mcp_server/tools.py:17-22`). **Report only, no change.**
In the packaged exe (step 15) there is no repo beside it, so this root will not
exist and every `load_*` tool will fail with "File not found" until the root is
made exe-friendly. That is on the future-work list.

---

# PART A — One lock for the whole engine

## A1. Everything that talks to OpenDSS, and what covers it today (READ)

| Path | Reaches the engine by | Covered by, today | After Part A |
|---|---|---|---|
| AI tools, GUI Compile/Solve, `CircuitSession.*` (31 `with self._lock` sites) | `dss.*` **directly on the calling thread** (`core/session.py:9`) | `session._lock`, one `RLock` per session (`:152`) | the shared engine lock |
| `File > Open Circuit...` → `import_dss_path` → `import_dss_files` | `@engine.on_engine_thread` (`core/designer/importer.py:219`) | the single worker (`core/designer/engine.py:82`) + its own `_lock` (`:35`) | the shared lock, taken inside the worker |
| `core/designer/compiler.py:801`, `core/designer/project.py:22`, `core/loader.py:13`, `core/results.py:8` | the WORD "opendssdirect" in a docstring, or an import of `core.session` — not the engine | n/a | unchanged |
| `app/editor_window.py:87,1488,1514`, `app/main_window.py:786` | the word in a comment about the working directory | n/a | unchanged |
| `tools/verify_hand_calc.py:5` | a real import — it is a standalone tool, not part of the app | n/a | unchanged |

Only `core/` imports `opendssdirect` as a module, and an AST test pins that.

## A2. The deadlock check, done BEFORE any code

The rule I must not break: **a thread must never hold the shared lock while it
waits for the designer worker.**

| Place checked | Holds the lock while waiting? | Safe? |
|---|---|---|
| `core/session.py` — all 31 `with self._lock` sites | No. Each calls `dss.*` or `core.loader` in place; none submits to `_dss_executor` | **Yes** |
| `core/designer/engine.py` — `on_engine_thread` (`:101-150`) | This is the one that *waits* for the worker (`.result()`). It must **not** hold the lock there | **Yes, as long as the lock is taken inside `timed()`, which runs ON the worker thread** |
| `core/designer/engine.py` — `dss_guard()` (`:154`) | `with _lock:` then GC off then `yield` | Becomes the shared lock, still taken on the worker thread |
| `core/designer/importer.py:219` `import_dss_files` | The wait is in the wrapper; the lock is inside | **Yes** |
| `app/editor_window.py` `_on_open` | Calls `import_dss_path` and blocks, but holds **no** lock while waiting | **Yes** |
| `app/ai_dock.py` worker → `execute_session_tool` → `mcp_server.tools` → `session.*` | Runs on the dock's QThread: take the lock, do native work, release. Never submits to the designer worker | **Yes** |

**Result: no redesign needed.** The order is: the calling thread submits and
waits *without* the lock; the worker thread takes the lock around the native
work. The single-worker rule and the "no nested submit" rule both stay.

## A3. What will be built

1. NEW `core/engine_lock.py`: one process-wide **re-entrant** lock plus the
   context manager that holds it. Neutral — imports nothing from
   `core.designer` and nothing from `core.session`.
2. `core/session.py`: two lines — import the shared lock and use it in
   `__init__` instead of `threading.RLock()`. `core.session` will **not** import
   `core.designer`.
3. `core/designer/engine.py`: take the shared lock inside `timed()`, on the
   worker thread. One line. The single worker stays.

## A4. Tests

1. **Mutual exclusion, with a timeout so a deadlock FAILS instead of hanging.**
   Thread X holds the lock; a `CircuitSession` call (Y) and a designer import (Z)
   both wait, and proceed only after X lets go.
2. **Stress:** one thread loops `solve`/`get_data` 100x on the 13-bus while the
   main thread runs `import_dss_path` 20x, with a 60 s watchdog. Every solve must
   be **16 buses / 3466.0 kW / 112.4 kW**. Must pass **5 times in a row**.
3. **Re-entrancy:** the same thread may take the lock twice (it is an `RLock`).
4. **AST test:** no module outside `core/` imports `opendssdirect`.

### PART A pre-registered outcomes (written before the code)

| # | Pre-registered |
|---|---|
| A-p1 | The stress test passes **5 times in a row** |
| A-p2 | pytest **≥ 823 passed**, exactly 3 skipped |
| A-p3 | `--selfcheck` unchanged: 16 buses / 38 elements / 3466.0 kW / 112.4 kW / PASS |
| A-p4 | `verify_hand_calc.py` still 0.960856, match True |
| A-p5 | smoke loop 5 runs: `exit {0: 5}`, 0 non-FPC fatals, 0 tracebacks in 5 |
| A-p6 | No deadlock: any test that would hang fails instead |

**STOP if** the stress test hangs or fails, or pytest drops below 823.

---

# PART B — Make the AI fit PowerCopilot

## B1. Providers

- **Groq = the default and the only one switched on.**
- **Ollama = code stays, switched off.** The UI says "not enabled yet" — no
  crash, no silent nothing.
- **Gemini = hidden, code stays.**
- One place holds the switch: a NEW small shared module. Nothing is deleted.

With Ollama off there must be **no network call at startup** and **no Ollama
polling thread**. That removes the slow `list_ollama_models()` call in
`AIDock.__init__` (`app/ai_dock.py:882`, reached from `:731`).

## B2. Keys

Move the key UI and `_load_cloud_keys` out of `main_window.py` into the shared
settings module; the new editor calls it. `main_window` keeps working with a
tiny diff. An old key under `GridOrch/CircuitViewer` is read as a fallback and
copied to `GridOrch/PowerCopilot`, logged **without** the key. The key is never
printed, logged, shown in a traceback, written into a report, or put in a test.

## B3. Branding

Prompts, tool descriptions and UI text say **PowerCopilot** and describe a drawn
circuit **snapshot**, not "the loaded file". Every changed string is listed in
this report.

## B4. Mount

`AIDock(self._ensure_session())` as a tab in the right-hand dock group, copying
the wiring at `app/main_window.py:305-314` without importing `main_window`. A
test asserts the dock's session **IS** the editor's session. A second test closes
the window with the dock mounted, **30 open/close cycles**, all excepthooks
captured, zero exceptions. "Main window shown" time is measured over 5 launches
before and 5 after: no more than **0.5 s** slower, or the dock is created with
`QTimer.singleShot(0, ...)` after the window shows.

## B5. The canvas snapshot

On Compile (F5) and on a new menu action "Update AI's view of the drawing",
write the **exact** script-panel text to `<allowed root>\_canvas\current.dss` and
point the dock at it. If the folder is missing or not writable: a clear message,
never a silent skip, never a wider sandbox. After any drawing edit:
"AI view is out of date (snapshot HH:MM:SS)" until refreshed. When the dock
signals `circuit_state_changed` (an AI tool changed the engine): "The engine no
longer matches the drawing. AI changes are not saved to the drawing.", mark the
voltage badges stale (the existing step-11 mechanism), and **leave the drawing
untouched**.

## B6. Tools fit

Confirm all five tools work against the snapshot of the opened 13-bus and with
the data shapes the new core produces. Fix only what is broken, minimally, each
with a regression test.

## B7. Hermetic tests

Snapshot text == script panel text, byte for byte. `solve_powerflow` +
`get_all_bus_voltages` through `execute_session_tool` on the snapshot equal the
GUI's own voltages to 1e-9. "out of date" appears after an edit and clears after
a refresh. An AI engine change shows the message and stale badges while
`scene.to_circuit()` is unchanged. An unwritable root shows the message. The AI
tab is reachable through the real window. `tools/gui_smoke_loop.py` grows an AI
tab step with the network stubbed inside the harness: 40x windows + 40x
offscreen, `exit {0: 40}`, 0 Python tracebacks, 0 non-FPC fatals.

### PART B pre-registered outcomes (written before the code)

| # | Pre-registered |
|---|---|
| B-p1 | pytest **≥ 823 passed**, 3 skipped |
| B-p2 | `--selfcheck` and hand calc unchanged |
| B-p3 | Smoke loop: `exit {0: 40}` on windows **and** offscreen, `0 in 0 of 40` tracebacks, 0 non-FPC fatals |
| B-p4 | **Zero** network calls during window construction and for 5 s of idle |
| B-p5 | Window shown no more than **0.5 s** slower |
| B-p6 | 30 open/close cycles with the dock mounted: **0** exceptions |
| B-p7 | The key never appears in any log, message, report or test |
| B-p8 | Existing AI tests still pass |

**STOP if** pytest drops below 823, selfcheck changes, or the smoke loop shows a
traceback or a non-FPC fatal.

---

# PART C — Make Groq really work (live check)

## C1. `tools/groq_live_check.py` (new, small)

Reads the key from **the same place the app reads it**, never prints it, and
prints PASS/FAIL in plain words, in this order:

1. a key was found;
2. Groq's model list answers 200;
3. the app's configured model is in that live list — **otherwise list the live
   models that support tool calling and let the OWNER choose; do not guess**;
4. one tiny chat call works;
5. one tool-calling round trip works through the app's real Groq worker code
   path with the real tools on the 13-bus snapshot, and the tool result shows
   **16 buses** and lowest voltage **0.9608 pu at bus 611**.

The check judges the **tool results**, not the model's wording.

## C2. Running it

A Groq key **is** stored where the app reads it on this machine (Part 0c (iii),
RAN), so the check may be run. The key is never committed and never logged.

## C3. Every failure the check finds

Each gets a root-cause fix in the Groq path (minimal) **and** a hermetic
regression test that reproduces it — for example: a retired model name, a 401 bad
key, a 404 model not found, a 429 rate limit, a malformed tool call, an empty
reply. The chat must show a short plain-words message for each, never a stack
trace and never a silent blank.

## C4. Pre-registered for "Groq works as a prototype"

| # | Pre-registered |
|---|---|
| C-p1 | From the real editor window, 13-bus open and a snapshot made, the typed question "solve it and tell me the lowest voltage bus" makes the AI call the tools and the tool results contain **611** and **0.9608** |
| C-p2 | The same run works after the user edits the drawing and refreshes the snapshot |
| C-p3 | The model used and the timings are recorded |
| C-p4 | If this cannot be proven live, say so plainly and mark Groq **"unverified live"** — do not claim it works |

---

# PART D — Docs

Update `CLAUDE_BRIEFING.md` (sections 3, 5, 9), ROADMAP/CHECKLIST/PROGRESS
(replace any pinned test count with "run pytest"), add
`docs/verify/ai-dock-in-editor.md`, and finish this report. Add the future-work
list: turn Ollama on; Gemini back; AI editing the drawing through undoable steps;
plan/apply split of `mitigate_overvoltage`; an exe-friendly allowed root.

---

# What actually happened

Every number below was run (RAN). The pre-registration above is unchanged; this
is the comparison.

## The floor, and where it ended

| | Pre-registered floor | Now |
|---|---|---|
| pytest | ≥ 823 passed, 3 skipped | **872 passed, 3 skipped** (+49) |
| `--selfcheck` | 16 buses / 38 elements / 3466.0 kW / 112.4 kW / PASS | **unchanged** |
| `verify_hand_calc.py` | 0.960856, match True | **unchanged** |
| smoke loop (windows) | exit {0: N}, 0 non-FPC fatals, 0 tracebacks | **40 runs: {0: 40}, 0, 0** |
| smoke loop (offscreen) | exit {0: 40}, 0, 0 | **40 runs: {0: 40}, 0, 0** |
| `mcp_server` Select-String | prints nothing | **prints nothing** |

## Part A — one lock: MET, every pre-registered item

| # | Pre-registered | Actual | |
|---|---|---|---|
| A-p1 | stress test passes 5 times in a row | **5/5**, 10 passed each run | MET |
| A-p2 | pytest ≥ 823 | 833 after Part A | MET |
| A-p3 | `--selfcheck` unchanged | unchanged | MET |
| A-p4 | hand calc 0.960856 | unchanged | MET |
| A-p5 | smoke 5 runs clean | `{0: 5}`, 0 fatals, 0 tracebacks | MET |
| A-p6 | a deadlock fails, not hangs | every worker joined with a 60 s deadline | MET |

The A2 deadlock check found **no redesign needed**: the only place that waits for
the worker is `on_engine_thread`, and the lock is taken inside `timed()`, on the
worker thread, never around the wait.

## Part B — the AI fits PowerCopilot: MET

| # | Pre-registered | Actual | |
|---|---|---|---|
| B-p1 | pytest ≥ 823 | 855 after Part B | MET |
| B-p2 | selfcheck + hand calc unchanged | unchanged | MET |
| B-p3 | smoke {0: 40} both platforms | **windows {0: 40}, offscreen {0: 40}**, 0 tracebacks, 0 non-FPC fatals, with the new AI-tab step | MET |
| B-p4 | zero network calls at construction and for 5 s idle | **0 calls**, asserted with every provider entry point stubbed to raise | MET |
| B-p5 | window shown ≤ 0.5 s slower | **0.039 s with the dock vs 0.034 s without = 0.005 s slower**, 5 launches each. No deferred creation needed | MET |
| B-p6 | 30 open/close cycles, 0 exceptions | **0** exceptions | MET |
| B-p7 | key never in a log, message, report or test | asserted across 5 parametrized failure paths plus the 401/404/429 cases | MET |
| B-p8 | existing AI tests pass | pass; 10 updated, each for an intended behaviour change | MET |

### Every AI file changed, and why

| File | Change | One-line reason |
|---|---|---|
| `app/ai_settings.py` | **NEW** | The one place holding the provider switch and the key store, so no second list can drift |
| `app/ai_snapshot.py` | **NEW** | Writes the drawing snapshot the AI reads, inside the existing sandbox |
| `app/ai_dock.py` | ~60 lines | Say PowerCopilot; Groq default; Ollama off with a plain message; no startup network call or poll; the provider list imported rather than redefined |
| `app/editor_window.py` | ~150 lines | Mount the dock as a third tab; add the snapshot action and the two standing messages; add Options > Edit AI API Key |
| `app/overlays.py` | ~20 lines | A stale badge, so an AI engine change cannot leave an old number looking current |
| `app/main_window.py` | ~10 lines | Call the shared key helpers instead of owning its own; retired in step 14 anyway |
| `tools/ollama_utils.py` | ~19 lines | SYSTEM_PROMPT and the session-context message say PowerCopilot and describe a drawing snapshot |
| `mcp_server/server.py` | ~8 lines | Server name, instructions and tool descriptions say PowerCopilot and name the snapshot |
| `tools/gui_smoke_loop.py` | ~61 lines | An AI-tab step with the network stubbed in the harness |
| `core/engine_lock.py` | **NEW** | The one shared lock (Part A) |
| `core/session.py` | 2 lines | Use the shared lock; still no `core.designer` import |
| `core/designer/engine.py` | 1 line + comments | Take the shared lock inside `timed()`; `dss_guard` uses the same lock |
| `tools/groq_utils.py` | ~50 lines | Plain-words messages for the failures a user can act on; stop silently dropping a nameless tool call |
| `tools/groq_live_check.py` | **NEW** | The five-step live check |
| `core/skills/overvoltage_mitigation.py` | **not edited** | No data shape broke |

No file changed by more than ~40 lines **without** a written reason: the two
larger ones are `app/editor_window.py`, which is the mount plus the two standing
messages and the snapshot action, and `app/ai_dock.py`, which is the provider
switch plus the removal of the startup network call. Both are additions, not
rewrites; the dock's turn loop, its round-2 guard and the tool dispatcher are
untouched.

### Two things I got wrong, and said so

1. **The AI/GUI agreement tolerance was pre-registered as 1e-9 and is not
   reachable.** `core/session.py:get_compact_voltages` rounds to 4 decimals *on
   purpose* — the value is "for LLM consumption". The GUI keeps full precision
   (rg60: 1.056049685489509 against the AI's 1.056). The honest bound is half the
   last kept digit, **5e-5**, and the test now also pins the rounding itself,
   which is stronger than the number it replaced. Reaching 1e-9 would have meant
   deleting a deliberate feature to satisfy a number written before the code was
   read.
2. **The 13-bus master file is not a self-contained circuit.** Line 47 is
   `redirect IEEELineCodes.DSS`; copied alone into a fresh folder it solves to
   **2 buses instead of 16** (measured). This is why the snapshot comes from the
   *compiled* panel text. Both facts are now asserted in a test.

## Part C — Groq: VERIFIED LIVE

| # | Pre-registered | Actual | |
|---|---|---|---|
| C-p1 | from the real editor, 13-bus + snapshot, the typed question makes the tools return 611 / 0.9608 | **DONE**: `load_solve_getvoltages` called, 16 buses, lowest **0.9608 pu at bus 611**, **1.9 s** | MET |
| C-p2 | the same works after an edit and a refresh | **DONE**: after placing a symbol the status read "AI view is out of date (snapshot 19:31:05)", after refresh "up to date", and the run returned **611 / 0.9608** in **1.7 s** | MET |
| C-p3 | model and timings recorded | model `openai/gpt-oss-120b`; chat 0.6-0.8 s; tool round trip 1.4-1.9 s | MET |
| C-p4 | if not provable, say so | it was provable | n/a |

`tools/groq_live_check.py`, all five PASS: key found (56 characters, not printed),
11 models listed, `openai/gpt-oss-120b` still live, a chat call answered, and the
tool round trip returned 16 buses / 0.9608 at 611.

### Four real defects the failure-path tests found (C3)

| Defect | Was | Now |
|---|---|---|
| 401 bad key | only Groq's own body, "Invalid API Key" | names **Options > Edit AI API Key...** |
| 404 retired model | looked exactly like a network error | says the **model** is gone and names `GROQ_MODEL` in `tools/groq_utils.py` |
| 404 wrong model named | a 404 about `no/such-model` reported `openai/gpt-oss-120b` | names the model actually requested |
| tool call with no function name | **silently dropped** → blank chat pane, no explanation | a clean plain-words sentence |

Plus: a 429 too long to wait is reported rather than sat through and never echoes
the provider's body (which prints the org id and the token ledger); a short 429 is
waited out and retried exactly once; and no network, timeout, non-JSON, empty or
malformed-tool-call path leaks the key into a message or a traceback.

### Two defects the live check itself had

Both were in my check, not in the app, and both are why it is worth writing the
check at all:

1. It sent `SYSTEM_PROMPT` and the session context **twice** — the worker already
   prepends them every round.
2. It used `QThread.wait()` **without pumping the event loop**, which silently
   dropped every `tool_executed` signal and made a working Groq path look like a
   model that would not call tools.

<!--REST-->

# Future work

| Item | What it means |
|---|---|
| Turn Ollama on | Its code is kept and still tested; one switch in `app/ai_settings.py` |
| Gemini back | Hidden now; code untouched |
| AI editing the drawing | Would have to go through undoable commands, and `mitigate_overvoltage`'s mutation is not in the undo stack |
| Plan/apply split of `mitigate_overvoltage` | Today it applies inside the engine and then says so |
| Exe-friendly allowed root | `get_allowed_root()` points at `<repo>/circuits`, which will not exist beside the built exe (step 15) |

# Still unknown

- The six `Qt6Gui.dll+0xc0000005` access violations are **still UNKNOWN**. The
  LocalDumps commands are the owner's to run; they are printed in the summary.
- Whether a **human** session with a live Groq turn behaves like the scripted
  ones. The smoke loop drives the dock with the network stubbed, so the *model*
  path is covered only by the live check and the hermetic tests.