# Plan: the AI always answers about the latest drawing (auto-sync)

**PLAN ONLY. No code was written for this chunk.** This file is the plan; the
next chunk builds it.

The owner's wish, in plain words:

| # | The wish | How the plan meets it |
|---|---|---|
| W1 | The AI must always answer about the **latest** drawing | The app refreshes the AI's copy itself, at the moment the user asks |
| W2 | **No manual step** | The menu action "Update AI's view of the drawing" is deleted |
| W3 | **Cheaply** (few tokens) | One short sentence, at most 400 characters, instead of a paragraph of circuit text |
| W4 | The AI must not be asked to **compile** | The AI has no compile tool today and will still have none |
| W5 | The AI must not worry about things the **program can check itself** | A Qt-free readiness check decides before anything is sent |

---

## 0. DECISIONS TAKEN (answered by the owner, 2026-10-05)

These are settled. They are written into the plan below in the places they
change, and they are **not** re-opened.

| # | Decision | What the owner chose | What it changes in this plan |
|---|---|---|---|
| **D1** | The two unnamed status-bar sentences | **Shorter, plainer wording**: `AI: nothing to see` and `AI: drawing is behind the engine` | §7 |
| **D2** | Does the app say it compiled by itself? | **One Message Log line.** Silent otherwise | §3b, §8 |
| **D3** | Do validator **warnings** block a question? | **No. Errors only block.** Warnings are listed and the question still goes | §3a |
| **D4** | Which validator? | **`core/designer/validate.py::validate(circuit)`** - the designer validator. No bridge is written | §3a |
| **D5** | The long live-circuit paragraph | **Replaced** by the one short sentence. It stays as the fallback when no hook is installed | §3c, §3d |
| **D6** | After the automatic compile, also **Solve**? | **YES. Also Solve automatically.** (This is the owner's change, against the plan's recommendation.) | §3b, §5, §8, §13 |
| **D7** | Does **F5** still refresh the AI's copy? | **NO. Remove it completely.** All AI updating and auto-sync is automatic and **not available manually to the user** at all | §3b, §5, §6, §8, §13 |
| **D8** | A blocked question | **Kept in the box**, so you fix the drawing and press Send again | §3d |
| **D9** | A replacement for the deleted menu action? | **No. Deleted, nothing replaces it** | §6 |
| **D10** | A compile that fails on Send | **Shown in the Message Log in RED, like an Error** | §5, §6 |

Three of these are **bigger than the plan asked for** and are spelled out in
§13: D6 (auto-Solve), D7 (F5 no longer writes anything), and D10 (the Message
Log gains colour). Two new decisions fell out of them and are listed in §13 as
**D11** and **D12**.

---

## 1. Baseline, measured (RAN)

The tree was **not clean** at the start of this chunk. The modified files belong
to the editor UX track (`docs/investigations/task_a_editor_ux_status.txt`), not
to this plan. WORKING_RULES §2 says stop; this plan is documentation only and
touches none of those files, so the work went ahead and the fact is recorded
here.

| Check | Command | Result (RAN) |
|---|---|---|
| pytest | `.\.venv\Scripts\python.exe -m pytest` | **1020 passed, 3 skipped**, 78.94 s |
| selfcheck | `.\.venv\Scripts\python.exe main.py --selfcheck circuits\13Bus\IEEE13Nodeckt.dss` | 16 buses / 38 elements / 3466.0 kW / 112.4 kW / **PASS** |
| hand calc | `.\.venv\Scripts\python.exe tools\verify_hand_calc.py` | 0.960856 pu, **match: True** |
| smoke loop | `.\.venv\Scripts\python.exe tools\gui_smoke_loop.py --runs 5 --platform windows` | **exit {0: 5}**, timeouts 0, 0 non-FPC fatals, 0 tracebacks in 5 |
| mcp_server scan | `Select-String -Path mcp_server\*.py -Pattern 'opendssdirect\|PySide6\|print\(\|0\.95\|1\.05'` | **nothing** |

**The floor for the build chunk is 1020 passed / 3 skipped.** The test count
never goes down.

---

## 2. What the code looks like TODAY (READ)

**Line numbers below were re-read on 2026-10-05, after the UX track had already
moved `app/editor_window.py` from 3007 to 2907 lines.** That file is being
edited by another session right now, so treat every number here as a *pointer
taken on a moving target*: the names never drift, the numbers do. The build
chunk must re-locate each name before editing.

### 2a. How a turn starts

| Step | Where | What happens |
|---|---|---|
| 1 | `app/ai_dock.py:1060` `_on_send_clicked` | Reads the typed question |
| 2 | `:1062-1063` | Empty question -> return |
| 3 | `:1064-1065` | A turn already running -> return |
| 4 | `:1072-1079` | Ollama chosen -> "Not enabled yet", return |
| 5 | `:1092-1099` | Cloud provider with no key -> preflight error, return |
| 6 | `:1146-1149` | Input cleared, question shown, question appended to `_messages` |
| 7 | `:1152-1160` | Tool schemas loaded once |
| 8 | `:1166-1182` | Worker built and started |

**There is no readiness check anywhere on this path today.** The user is asked to
press F5 first, and the app trusts that they did.

### 2b. What goes into the system prompt

| What | Where | Size today |
|---|---|---|
| `SYSTEM_PROMPT` | `tools/ollama_utils.py:100-134` | fixed text; already names `_canvas/current.dss` at `:108` |
| Live circuit context | `tools/ollama_utils.py:137-177` `build_session_context_message` | 2 paragraphs, rebuilt **every round** |
| Where they are injected | `app/ai_dock.py:563-567` | `[SYSTEM_PROMPT, build_session_context_message(session)] + history` |

The live-circuit paragraph is about 300 characters when nothing is loaded and
about 170 when a circuit is loaded. It names the loaded file, nothing else.

### 2c. The AI tools the model has

Five, and **none of them compiles** (READ `tools/ollama_utils.py:871-900`):

`load_circuit`, `load_solve_getvoltages`, `solve_powerflow`,
`get_all_bus_voltages`, `mitigate_overvoltage`.

So W4 is already true and must stay true. Nothing in this plan adds a tool.

### 2d. Compile (F5) and the snapshot

| Step | Where | What happens |
|---|---|---|
| F5 key | `app/editor_window.py:1586-1587` | `Study > Compile`, shortcut F5 |
| Compile | `:2204-2231` `compile()` | Empty panel -> log and return; else `_ensure_session().compile_script(script)`; on failure log `:2219-2220` and return; **then `update_ai_view(quiet=True)` at `:2224`** |
| Engine call | `core/session.py:784-819` `compile_script` | Line by line through `dss.Text.Command`; **no file is written** |
| Snapshot write | `app/editor_window.py:2731-2767` `update_ai_view` | Writes `script_view.toPlainText()` to `<allowed root>/_canvas/current.dss`, then sets `_ai_snapshot_at` (`:2757`), `_ai_snapshot_text` (`:2759`), clears `_ai_changed_engine` (`:2760`) |
| The write itself | `app/ai_snapshot.py:101-148` `write_snapshot` | Temp file in the same folder, then `os.replace`, with a 2 s retry loop for Windows (`:74-98`) |

So the "F5 code path" the design names is `EditorWindow.compile()` at
`app/editor_window.py:2204`, and the auto-sync calls that same method.
**Under D7 the link at `:2224` is removed**, so F5 stops writing the snapshot -
see §13.

### 2e. The "is the AI's view current?" check

| What | Where | Notes |
|---|---|---|
| The text it compares | `app/editor_window.py:2823-2825` `_is_drawing_dirty_since_snapshot` | `script_view.toPlainText() != self._ai_snapshot_text` |
| What it compares against | `:1024` `_ai_snapshot_text` | The exact text last **written to the snapshot** |
| Called from | `:2769-2771` `_mark_ai_view_out_of_date` <- `:1359` `refresh_script`'s `finally` | One path, after every undoable gesture |

**A drawing edit is already cheap**: it runs the pure emitter
(`core.designer.compiler.compile_circuit`) to fill the script panel, then one
string compare. It does **not** touch the engine, does **not** write a file and
does **not** call the AI. Design item (1) is therefore already met today; the
plan keeps it and adds a test that pins it.

### 2f. The "AI changed the engine" flag

| What | Where |
|---|---|
| The flag | `app/editor_window.py:1029` `_ai_changed_engine` |
| Set when | `:2827-2864` `_on_ai_circuit_state_changed` |
| The signal it comes from | `app/ai_dock.py:758` `AIDock.circuit_state_changed` <- `:167` worker signal |
| Connected at | `app/editor_window.py:1832` in `_make_ai_dock` |
| Cleared by | `:2760` (a snapshot write) and `:2265-2267` (`show_results`, i.e. Solve) |
| What the dock counts as a change | `app/ai_dock.py:242-262`: `mitigate_overvoltage`, or a loading tool whose `session.dss_path` moved |

### 2g. The standing messages

| Text | Where |
|---|---|
| "The engine no longer matches the drawing. AI changes are not saved to the drawing." | `app/editor_window.py:2792-2793` (**red**, stays) |
| "The AI cannot see your drawing yet. Press Compile (F5) or Study > Update AI's view of the drawing." | `:2796-2797` (**orange**, to be removed) |
| "AI view is out of date (snapshot HH:MM:SS). Press Compile (F5) to refresh it." | `:2800-2801` (to be replaced by the short indicator) |
| "AI view is up to date (snapshot HH:MM:SS)." | `:2804` (to be replaced by the short indicator) |
| The menu action | `:1591-1596` `self.ai_view_action`, **to be deleted** |
| The dock's welcome line, which names that menu action | `app/ai_dock.py:893-898` (**must be reworded**) |
| The label itself | created `:1034`, added to the status bar `:2895` |

### 2h. The Message Log has no colour today

| What | Where | Note |
|---|---|---|
| `log()` | `app/editor_window.py:2095-2099` | Sets the status label text, then `_log_view.appendPlainText(message)` |
| The log widget | `:1754-1761` | A **read-only `QPlainTextEdit`** - `appendPlainText` cannot colour anything |

So **D10 needs a small new capability**: a keyword on `log()` and an HTML append
with `html.escape`, so a message cannot be broken by a `<` in an OpenDSS error.
`QPlainTextEdit.appendHtml` exists, so the widget does not change.

---

## 3. The design, checked against the code

The design is the owner's and does not change. Two places needed a small
correction, both recorded here rather than silently applied.

### 3a. The five readiness states

| State | Plain meaning |
|---|---|
| `EMPTY` | Nothing is drawn |
| `INVALID` | The drawing has errors (validator problems) |
| `NEEDS_COMPILE` | The drawing text is not what the AI's copy holds |
| `READY` | Compiled, and nothing has touched the engine since |
| `READY_AI_MODIFIED` | Compiled, and an AI tool changed the engine since |

**Correction 1 — the check order.** The owner listed the states with `READY`
before `READY_AI_MODIFIED`. In code the order must be

```
EMPTY -> INVALID -> NEEDS_COMPILE -> READY_AI_MODIFIED -> READY
```

because `READY` and `READY_AI_MODIFIED` are both "compiled and unchanged", and
only the AI flag tells them apart. The five states are exactly the owner's five;
only the order inside the `if` chain differs.

**Correction 2 — which validator.** The chunk named "the existing 11 validator
rules". Those are `core/builder/validate.py:279` `validate(project)`, and they
need a `CircuitProject`. **The canvas cannot produce one**: `scene.to_circuit()`
(`app/scene.py:496`) returns a `core.designer.model.Circuit`, and nothing in the
repo converts between the two models (READ: `CircuitProject` appears only in
`core/session.py:821`, `tools/*_demo.py` and `tests/test_validator.py`).

So the plan uses the **designer's** validator, `core/designer/validate.py:310`
`validate(circuit)`. Reasons, all checkable:

* it is already the one validator for a `Circuit`, which is what the canvas
  gives (READ `core/designer/validate.py:11`, the only import of `Circuit`);
* it is **Qt-free and OpenDSS-free**: its imports are `core.designer.compiler`,
  `core.designer.connectivity`, `core.designer.model`, `core.designer.phasing`
  (READ `:9-12`; RAN `python -c "import core.designer.validate"` ->
  `PySide6 in sys.modules: False`, `opendssdirect in sys.modules: False`);
* it is a PURE function of the model, so it can be called from the readiness
  path without an engine;
* its messages are already written for a person: *"Add a source (Vsource) to
  solve the circuit."* (`:327`), *"Load 'l1' terminal t2 is not connected."*
  (`:351`), *"'l1' references loadshape 'daily', which is not defined in this
  circuit."* (`:404`);
* it covers the same ground the 11 rules do - no source, unconnected terminal,
  island, duplicate name, bad value, phase mismatch, self loop - under its own
  codes (`no-source`, `unconnected-terminal`, `duplicate-bus-name`,
  `duplicate-name`, `dangling-edge`, `phase-count-mismatch`, ...).

**Only `severity == "error"` blocks** (decision **D3**). Warnings (`island`,
`kv-mismatch`, `shape-kind-mismatch`, `empty-loadshape`) are shown to the user and
the question still goes out.

**A second validator is not added** (decision **D4**). Writing a bridge from
`Circuit` to `CircuitProject` would be a second implementation of the same
capability (AGENTS.md rule 1), and nothing needs it.

### 3b. Before each question

| State | What the app does |
|---|---|
| `EMPTY` | **Allow.** The context sentence says there is no circuit. No compile, no write, no solve |
| `INVALID` | **Block.** The problems are shown in the chat in plain words. **The provider is never called, so no tokens are spent** |
| `NEEDS_COMPILE` | Run `EditorWindow.compile()` - the F5 path. Then write the snapshot. Then **Solve** (decision **D6**). Then allow. If the compile fails, **block with the plain error, in red in the Message Log** (decision **D10**) |
| `READY` | Allow. No recompile, no write, no solve |
| `READY_AI_MODIFIED`, drawing unchanged | Allow **without recompiling and without solving** - a recompile would throw away the AI's own fix, and `show_results()` would clear the flag that protects it (see §13, D6-a). The context sentence says the engine holds AI changes that are not in the drawing |
| `READY_AI_MODIFIED`, drawing changed | That is `NEEDS_COMPILE` (the text differs), so it compiles, solves and logs that the AI's earlier changes were discarded |

Note the last row: it is reached through `NEEDS_COMPILE`, so the window checks
`_ai_changed_engine` inside that branch to decide whether to log the discard
line. No sixth state is needed.

Two things are said once and once only:

* **One Message Log line when the app refreshes by itself** (decision **D2**):
  *"The AI's view of your drawing was refreshed (HH:MM:SS)."*
* **Nothing at all** on the `READY` path. Silence is the point: a question that
  needed no work produces no log noise.

### 3c. The two optional hooks on the dock

The dock gets **two** hooks and nothing else. `ai_dock.py` stays PROTECTED
(AGENTS.md rule 3) with the smallest possible diff.

```python
# --- app/ai_dock.py, module level, next to _LOADING_TOOLS (:108) ---

class TurnBlocked(NamedTuple):
    """Why a question may not go out. `reason` is written for the user."""
    reason: str

#: Called on the GUI thread with the typed question, BEFORE anything is sent.
#: Return None to let the turn go, or TurnBlocked(reason) to stop it.
BeforeTurnHook = Callable[[str], "TurnBlocked | None"]

#: Called on the GUI thread once per turn, after before_turn allowed it.
#: Returns one short sentence for the model. Never raises in normal use.
TurnContextHook = Callable[[], str]
```

```python
# --- app/ai_dock.py, on AIDock, next to set_cloud_keys (:922) ---

def set_before_turn_hook(self, hook: BeforeTurnHook | None) -> None:
    """Install (or clear, with None) the pre-turn gate. Optional."""

def set_turn_context_hook(self, hook: TurnContextHook | None) -> None:
    """Install (or clear, with None) the per-turn context sentence. Optional."""
```

```python
# --- app/ai_dock.py, on AIAssistantWorker.__init__ (:175), a keyword arg ---
turn_context: str = ""
```

Why a `NamedTuple` and not `tuple[bool, str]`: a bare pair is easy to read
backwards, and one return type means the "no hook" case and the "allow" case
are both just `None`.

**With no hook set the behaviour is identical, and it is provable**: the dock
calls no gate, builds no extra message, and `run()` keeps injecting
`build_session_context_message(session)` exactly as it does today. Test **T10**
asserts the provider received that exact string.

### 3d. Where the two hooks are called

Both are called from `_on_send_clicked`, **before** the input is cleared and
before the question is appended to `_messages`. A block therefore leaves the
typed question in the box for the user to fix and send again.

```python
# app/ai_dock.py:1146, immediately BEFORE the existing `self._prompt_input.clear()`
if self._before_turn_hook is not None:
    blocked = self._before_turn_hook(text)
    if blocked is not None:
        self._status_label.setText("Not sent")
        self._append_system_message(
            "<span style='color: #bf616a;'><b>Not sent:</b> "
            f"{html.escape(blocked.reason)}</span>")
        return
turn_context = ""
if self._turn_context_hook is not None:
    turn_context = self._turn_context_hook()
```

And in the worker, `app/ai_dock.py:563-567` becomes:

```python
effective_messages: list[dict[str, Any]] = [{"role": "system", "content": SYSTEM_PROMPT}]
if self._turn_context:
    # The APP's one short sentence replaces the long live-circuit paragraph.
    # The full paragraph is still there when no hook is installed, so the dock
    # is byte-identical with no hook.
    effective_messages.append({"role": "system", "content": self._turn_context})
else:
    effective_messages.append(build_session_context_message(self._session))
effective_messages.extend(self._messages)
```

`app/groq_worker.py` needs **no change**: `GroqAssistantWorker` only overrides
`_grounding_call` (READ `:33-41`), so it inherits the context injection.

### 3e. The readiness function: a new Qt-free module

`app/ai_sync.py`, about 90 lines, importing only `collections.abc`. It owns the
five state names, `readiness()`, `turn_context_sentence()` and the 400-character
cap. It is the **only** implementation of "what can the AI see right now".

```python
EMPTY = "empty"
INVALID = "invalid"
NEEDS_COMPILE = "needs_compile"
READY = "ready"
READY_AI_MODIFIED = "ready_ai_modified"

#: The context sentence never exceeds this. Pre-registered, and pinned by a test.
MAX_CONTEXT_CHARS = 400


def readiness(
    *,
    script_text: str,
    compiled_text: str | None,
    ai_changed_engine: bool,
    problems: Sequence[str],
) -> str:
    """Which of the five states the drawing is in right now. Pure, no Qt.

    `problems` holds the validator's ERROR-severity messages only, already
    rendered as plain sentences by the caller. `compiled_text` is the exact text
    last written to the AI's own file (the app's existing `_ai_snapshot_text`) -
    deliberately NOT "the text last compiled", which after D7 is a different
    thing.
    """


def turn_context_sentence(*, state: str, bus_count: int | None) -> str:
    """One short sentence, at most MAX_CONTEXT_CHARS, for the model.

    No circuit text, no voltage numbers. The only number allowed is the bus
    count, because the model needs it to tell a real answer from a stub.
    """
```

A new module rather than a second home in `app/ai_snapshot.py`: that file is
about the snapshot **file** on disk; this is about the drawing and the engine.
One capability, one file.

---

## 4. Where the two facts live (reuse, no second tracker)

| Fact | Lives in | Reused as | Not duplicated |
|---|---|---|---|
| "the text of the last **published** copy" | `EditorWindow._ai_snapshot_text` (`app/editor_window.py:1024`) | the `compiled_text` argument of `readiness()` | no new string is stored anywhere |
| "the drawing text differs" | `_is_drawing_dirty_since_snapshot()` (`:2810-2825`) | the `NEEDS_COMPILE` test, unchanged | the undo-count check stays gone |
| "an AI tool changed the engine" | `EditorWindow._ai_changed_engine` (`:1029`) | the `READY_AI_MODIFIED` test | no counter, no flag on `CircuitSession` |
| "what is loaded" | `session.dss_path` (`core/session.py:159`) | already used by `_engine_holds_the_snapshot()` (`:2866`) | untouched |

Note the first row's wording: after **D7** this field means "the text last
written to the AI's file", **not** "the text last compiled". That is deliberate,
and it is what keeps the automatic path honest - see §6's last note.

**The validator problems are the one new piece of state**, and they are cached in
one attribute, `_ai_last_problems`, refreshed on the Send path only. They are
**never** recomputed on an edit, because an edit must stay cheap (design
item 1).

---

## 5. Every place that changes

| File | What changes | Roughly how much |
|---|---|---|
| `app/ai_sync.py` | **NEW.** The five states, `readiness()`, `turn_context_sentence()`, `MAX_CONTEXT_CHARS`. Qt-free | ~90 lines |
| `app/ai_dock.py` | `TurnBlocked` + the two hook type aliases; two setters; two `self._*_hook = None` in `__init__`; the gate call in `_on_send_clicked`; `turn_context` kwarg on `AIAssistantWorker.__init__`; the `run()` injection at `:563-567`; the welcome line at `:893-898` reworded so it stops naming the deleted menu action and stops telling you to press F5 | ~40 lines, all additions |
| `app/editor_window.py` | `_ai_last_problems`; `_send_gate(question)` -> `TurnBlocked \| None`; `_turn_context_sentence()`; `before_turn()` (compile + snapshot + solve, or the block); rewire `_refresh_ai_view_status` to the short indicator; `log(message, *, error=False)` so the Message Log can show **red** (D10); install both hooks in `_make_ai_dock` next to `:1832`; **delete** `ai_view_action` (`:1591-1596`); **delete** `self.update_ai_view(quiet=True)` from `compile()` (`:2224`, D7); log `compile()`'s two failure lines with `error=True` (`:2219-2220`, D10) | ~90 lines |
| `tests/test_ai_autosync.py` | **NEW.** The test list in §9 | ~520 lines |
| `tests/test_ai_dock_in_editor.py` | 4 assertion sites reworded, and **one test inverted** (`:177` asserted that compiling refreshes the snapshot - D7 makes the opposite true) | 5 lines |
| `tests/test_ai_view_truth.py` | 2 assertion sites reworded (`:263`, `:364`) | 2 lines |
| `tools/gui_smoke_loop.py:423` | the harness calls `window.update_ai_view()`; it must stop, because nothing manual remains | 1 line |
| `tests/test_teardown_lifetime.py` | extend the AST guard for the new `EditorWindow` methods (`:172`) | 1 line |
| `docs/verify/ai-dock-in-editor.md` | rewrite sections 4, 5 and the hand-check list | docs commit |
| `docs/investigations/ai_autosync_report.md` | **NEW.** The pre-registered outcomes, then actual vs pre-registered | docs commit |

### 5a. What the three owner changes do to the existing code

**D7 - F5 no longer publishes anything.** `app/editor_window.py:2224`
(`self.update_ai_view(quiet=True)`) is deleted from `compile()`. `compile()`
becomes exactly what its name says: send the panel text to the engine.
`update_ai_view()` keeps its name and its body, but it now has **no menu entry
and no other caller** - only the automatic gate calls it. Its `quiet` parameter
becomes always-true and can be dropped, which is a small signature change; the
seven test call sites that use it become the automatic path instead.

**D6 - the gate solves too.** After `compile()` and the snapshot write, the gate
calls `self.solve()` (`app/editor_window.py:2233`). Two consequences the build
chunk must handle:

* `solve()` reaches `show_results()`, and `show_results()` **clears
  `_ai_changed_engine`** at `:2265-2267`. In the `NEEDS_COMPILE` branch that is
  harmless, because the compile has just made the engine match the drawing
  anyway. In the `READY_AI_MODIFIED` branch it would be **harmful**, so the gate
  does **not** solve there (§3b, §13 D6-a).
* `solve()` writes its own Message Log lines, including "Solve did not converge
  after N iterations" (`:2250`). A drawing that will not converge therefore says
  so on **every** question, not only when the user presses F6. Recorded as a
  known consequence, not a defect.

**D10 - the Message Log gains colour.** `log()` at `:2095-2099` gains a keyword
argument, and the failure lines at `:2219-2220` pass it:

```python
def log(self, message: str, *, error: bool = False) -> None:
    """One line to the status bar and the Message Log.

    `error=True` paints the Message Log line red, the same #bf616a the chat and
    the status bar already use. The text is HTML-escaped before it goes in,
    because an OpenDSS error can contain a `<` and appendHtml would eat the rest
    of the line.
    """
```

`QPlainTextEdit.appendHtml` is used for the coloured case; the plain
`appendPlainText` stays for every existing caller, so no other log line changes
appearance. **No new widget and no new dependency.**

**Nothing else changes.** In particular these stay untouched:
`core/session.py`, `core/engine_lock.py`, `core/designer/*`, `core/builder/*`,
`mcp_server/*`, `tools/ollama_utils.py`, `tools/groq_utils.py`,
`app/overlays.py`, `app/groq_worker.py`, `app/ai_snapshot.py`,
`app/ai_settings.py`.

`tools/ollama_utils.py` is PROTECTED and needs **no edit at all**: the snapshot
path is already in `SYSTEM_PROMPT` (`:108`), so replacing the long paragraph with
one short sentence loses no instruction.

---

## 6. What is removed and what stays

### Removed

| Removed | Where | Why |
|---|---|---|
| The menu action "Update AI's &view of the drawing" | `app/editor_window.py:1591-1596` | W2 and D9. The app refreshes on its own now, and nothing replaces it |
| **The F5 -> snapshot link** | `app/editor_window.py:2224` | **D7.** Nothing about the AI is available manually, so Compile no longer writes the AI's copy |
| The orange "The AI cannot see your drawing yet. Press Compile (F5) or Study > Update AI's view of the drawing." | `:2796-2797` | It tells the user to do the step this chunk removes, and it names the deleted menu action |
| The welcome line naming that menu action and telling you to press F5 | `app/ai_dock.py:893-898` | Same reason. Reworded to "the app refreshes your drawing's copy by itself when you ask" |
| The "AI view is out of date (snapshot HH:MM:SS). Press Compile (F5) to refresh it." wording | `:2800-2801` | Replaced by the short indicator |
| The "AI view is up to date (snapshot HH:MM:SS)." wording | `:2804` | Replaced by the short indicator |

### Stays exactly as it is

| Kept | Where |
|---|---|
| The red "The engine no longer matches the drawing. AI changes are not saved to the drawing." | `app/editor_window.py:2792-2793` |
| The grey stale voltage badges, driven by `_overlay.set_stale()` | `:2790`, `:2852`, `:2859` |
| `Study > Compile` and its F5 shortcut - **it still compiles**, it just no longer publishes | `:1586-1587` |
| `Study > Solve` and F6 - still a button the user presses | `:1597-1598` |
| The snapshot file, its atomic write, its sandbox, the stale-snapshot delete at window open | `app/ai_snapshot.py`, `:1866` |
| The Message Log lines that name which AI tool changed the engine | `:2853-2863` |
| The `circuit_state_changed` signal and everything hanging off it | `app/ai_dock.py:167`, `:758` |

### One consequence of D7 worth saying out loud

After D7, **pressing F5 and then asking a question compiles twice**: once because
you pressed F5, and once because the AI's copy is now behind. That is not a bug
- F5's job is to get voltages on the drawing, and the AI's copy is the automatic
path's job - and keying "needs a compile" off the snapshot text (rather than off
"the text last compiled") is what keeps the two from lying to each other. The
cost is one extra compile, which the 13-bus does in tens of milliseconds.

---

## 7. The status-bar indicator

One label, the existing `_ai_status_label` (`app/editor_window.py:1034`, added
at `:2895`), holding one short line. Three of the five wordings are the owner's
original; the other two are the **shorter, plainer** pair the owner chose
(decision **D1**).

| State | Text | Colour |
|---|---|---|
| `READY` | `AI: up to date` | `#88c0d0` (the existing calm blue) |
| `NEEDS_COMPILE` | `AI: will refresh when you ask` | `#e5c07b` (the existing amber) |
| `INVALID` | `AI: drawing has problems` | `#bf616a` (the existing red) |
| `EMPTY` | `AI: nothing to see` | `#e5c07b` (**D1**) |
| `READY_AI_MODIFIED` | `AI: drawing is behind the engine` | `#bf616a` (**D1**) |

The **tooltip carries the long form**, so nothing is lost: the error detail for
`INVALID`, and the snapshot time for `READY`. The five existing tests that read
`"up to date"` out of `text()` keep passing, because `AI: up to date` still
contains that substring (§9).

**Cost:** `_refresh_ai_view_status` recomputes only the string compare and reuses
`_ai_last_problems`. It does **not** run the validator. An edit therefore stays
as cheap as it is today (design item 1).

---

## 8. Pre-registered numbers

Written BEFORE the code. If one is missed, the miss is reported, never the
tolerance loosened (WORKING_RULES §5).

| # | Pre-registered |
|---|---|
| **A1** | **50 edits -> 0 engine compiles, 0 solves, 0 snapshot writes, 0 provider calls** |
| **A2** | First question after an edit -> **exactly 1** engine compile, **exactly 1** solve, **exactly 1** snapshot write, **exactly 1** provider call |
| **A3** | Second question with no edit in between -> **0** compiles, **0** solves, **0** snapshot writes, **1** provider call |
| **A4** | The context sentence is **at most 400 characters**, in **every** state, with **no circuit text** and **no number except the bus count** |
| **A5** | `INVALID` -> **0** provider calls, **0** engine compiles, **0** solves, and the problems appear in the chat as plain sentences |
| **A6** | A compile that fails -> **0** provider calls, **0** solves, **0** snapshot writes, and the Message Log line is **red** |
| **A7** | `READY_AI_MODIFIED` with an unchanged drawing -> **0** compiles, **0** solves, **1** provider call |
| **A8** | `READY_AI_MODIFIED` with a changed drawing -> **exactly 1** compile, **exactly 1** solve, and the Message Log says the AI's earlier changes were discarded |
| **A9** | With **no** hook installed, the provider receives `build_session_context_message(session)["content"]` **byte for byte**, and the turn starts |
| **A10** | `Select-String` over `app\*.py` for "Update AI's view of the drawing" and "cannot see your drawing yet" -> **0 matches** |
| **A11** | The red engine-mismatch message and the stale badges still appear after a real AI change (the existing `tests/test_ai_engine_warning.py` passes untouched) |
| **A12** | pytest **>= 1020 passed**, exactly 3 skipped |
| **A13** | `--selfcheck` unchanged: 16 buses / 38 elements / 3466.0 kW / 112.4 kW / PASS |
| **A14** | `verify_hand_calc.py` still 0.960856, match True |
| **A15** | smoke loop 5 runs windows: exit {0: 5}, 0 non-FPC fatals, 0 tracebacks |
| **A16** | `mcp_server` scan for `opendssdirect\|PySide6\|print(\|0\.95\|1\.05` prints **nothing** |
| **A17** | Window shown is **no more than 0.5 s slower** than without the hooks (the existing B-p5 measure) |
| **A18** | **D7:** pressing **F5 on its own writes the snapshot 0 times** and calls the provider 0 times - it compiles and nothing else |
| **A19** | **D2:** the automatic refresh writes **exactly one** Message Log line, and the `READY` path writes **none** |
| **A20** | **D6:** the `READY` and `READY_AI_MODIFIED` paths solve **0** times; only `NEEDS_COMPILE` solves |
| **A21** | **D10:** the failure line in the Message Log is red (`#bf616a`), and an OpenDSS error containing `<` is **escaped**, not truncated |

**How the counts are taken** (this matters; the obvious spies do not work):

| Counted | Spied at | Why not the obvious place |
|---|---|---|
| engine compiles | `CircuitSession.compile_script` (class attribute) | `EditorWindow.compile` calls it through the instance, so a class-level patch sees every call |
| solves | `CircuitSession.solve` (class attribute) | `EditorWindow.solve` calls it through the instance |
| snapshot writes | **`app.editor_window.write_snapshot`** | `editor_window` does `from app.ai_snapshot import write_snapshot` (`:65-71`), so the name is **already bound**. Patching `app.ai_snapshot.write_snapshot` would **not** be seen - a spy that silently counts zero |
| provider calls | `app.ai_dock.call_groq` | the pattern already used by `tests/test_ai_engine_warning.py:119` |
| Message Log colour | `window._log_view.toHtml()` | the only place a colour can be read back |

"Engine compiles" means `compile_script`. The **pure emitter**
(`core.designer.compiler.compile_circuit`) still runs on every edit, because the
script panel has to be filled. That is not an engine compile and no file moves.

---

## 9. The test list

Every test drives the **real `EditorWindow`** with real `QMouseEvent` /
`QKeyEvent` / `QAction`, a **fake provider**, and **no network**
(`tests/conftest.py::blocked_network`, plus the `call_groq` swap). Every test
records **"fails without fix"**: the fix is undone, the test is shown failing,
the fix is restored.

| # | Test | Fails without the fix because |
|---|---|---|
| **T1** | 50 real edits (place and drag) -> 0 engine compiles, 0 solves, 0 snapshot writes, 0 provider calls | a call to `update_ai_view` or `compile` anywhere on the edit path makes a count non-zero |
| **T2** | 13-bus open, **F5**, one edit, then Send -> exactly 1 compile, 1 solve, 1 snapshot write, 1 provider call | with no gate, the count is 0/0/0/1; with a gate that skips the solve it is 1/0/1/1 |
| **T3** | Send again with no edit -> 0 compiles, 0 solves, 0 snapshot writes, 1 provider call | a gate that recompiles unconditionally gives 1/1/1/1 |
| **T4** | A fresh window with nothing drawn: Send is allowed, 0 compiles, 0 solves, 1 provider call, context says there is no circuit | with EMPTY blocked, no worker starts |
| **T5** | A drawing with an unconnected load and no source: Send is blocked, the chat shows the validator's own sentences, **0** provider calls, 0 compiles, 0 solves | without the INVALID branch the turn goes out |
| **T5b** | The **same** drawing plus only a **warning**-level problem (an island): the question still goes out, and the warning is shown | with D3 implemented as "any issue blocks", no worker starts |
| **T6** | `compile_script` stubbed to fail: Send is blocked, **0** provider calls, **0** solves, **0** snapshot writes, and the Message Log line is **red** (`#bf616a` in `_log_view.toHtml()`) | without the failure branch the turn goes out against a stale engine |
| **T6b** | A stubbed OpenDSS error containing `<circuit>` and `&`: the red line shows the **whole** message, uncut | plain `appendHtml` without escaping truncates at the `<` |
| **T7** | Real AI change (`mitigate_overvoltage`, apply, real engine), then Send with no edit -> **0** compiles, **0** solves, 1 provider call, context mentions the AI change | a readiness function that ignores `_ai_changed_engine` recompiles and the count is 1 |
| **T8** | Same, then one edit, then Send -> exactly 1 compile, exactly 1 solve, and the Message Log says the AI's earlier changes were discarded | without the discard line the log is silent about it |
| **T9** | For all five states: `len(turn_context_sentence(...)) <= 400`, no newline, no `New Circuit` / `Line.` / `Load.` / `Transformer` / `Vsource`, and **no digit at all once the bus count is removed** | any wording with the circuit text or a voltage in it fails |
| **T10** | No hook installed: Send starts a turn and the provider's `messages` contain `build_session_context_message(session)["content"]` **byte for byte** | if the hook path were unconditional the paragraph would be missing |
| **T11** | A source scan of `app\*.py`: 0 hits for "Update AI's view of the drawing", for "cannot see your drawing yet", and for "Press Compile (F5)" | with the action, the orange message, or the welcome line still in the file, the scan finds them |
| **T12** | The status label reads the **D1** string in each of the five states, including `AI: nothing to see` and `AI: drawing is behind the engine` | with the old three-branch wording the strings do not match |
| **T13** | A real AI change still shows the red engine-mismatch text and greys the badges | a rewired `_refresh_ai_view_status` drops the red branch |
| **T14** | The AST guard finds every new `EditorWindow` method | a new method not added to the list makes the AST test fail |
| **T15** | Close the window with a turn in flight **after** a gated Send (fake provider slower than the 1000 ms `closeEvent` wait): no exception, no hang | a gate that blocks on the worker deadlocks the teardown |
| **T16** | The full verify block: pytest >= 1020/3, selfcheck, hand calc, smoke loop 5, mcp_server scan | any of these move |
| **T17** | The validator the gate uses really does report the two obvious mistakes on a canvas drawing (unconnected terminal, no source) | otherwise T5 could pass for the wrong reason |
| **T18** | The gate is called on the **GUI thread** (assert `QThread.currentThread()` inside it) | a hook that touched a widget from the worker would be a latent crash |
| **T19** | **D7:** F5 alone -> 1 compile, **0** snapshot writes, 0 provider calls; and the status bar reads `AI: will refresh when you ask` | with `:2224` still in `compile()`, the write count is 1 |
| **T20** | **D2:** the automatic refresh writes exactly one Message Log line, and a second question with no edit writes **none** | a gate that logs on every turn gives 2 lines after two questions |
| **T21** | **D8:** a blocked question leaves the typed text in the input box | clearing the box loses it |

**Tests to adapt, and why it is justified** (WORKING_RULES §4, no bent tests):

| File:line | Today | Becomes | Justified because |
|---|---|---|---|
| `tests/test_ai_dock_in_editor.py:177` `test_compiling_also_refreshes_the_snapshot` | asserts compiling writes the snapshot | **inverted**: compiling does **not** write it, and the next question does | **D7**. The behaviour it pins is exactly what the owner reversed, so keeping it would be lying |
| `tests/test_ai_dock_in_editor.py:196` | `"cannot see your drawing" in text` | the D1 `EMPTY` string `AI: nothing to see` | the EMPTY wording changes by decision |
| `tests/test_ai_dock_in_editor.py:205`, `:221` | `"up to date" in text` | **unchanged** | `"AI: up to date"` still contains the substring |
| `tests/test_ai_dock_in_editor.py:369-370` | `"cannot see your drawing" in _status_label` / `_ai_status_label` | the D1 `EMPTY` string | same reason as `:196` |
| `tests/test_ai_view_truth.py:79` `_current()` | `"up to date" in text` | **unchanged** | same substring reason |
| `tests/test_ai_view_truth.py:263`, `:364` | `"cannot see your drawing"` | the D1 `EMPTY` string | same reason as `:196` |
| `tools/gui_smoke_loop.py:423` | the harness presses `update_ai_view()` | the step goes; the smoke loop instead drives one gated Send | **D7/D9**: nothing manual is left to press |
| `tests/test_ai_engine_warning.py` (whole file) | - | **unchanged** | A11: the red path must not move |

The **truthfulness** every one of those tests pins is preserved; five assertions
change their expected words, and one test is deliberately inverted because the
owner reversed the behaviour it names.

---

## 10. Risks

| # | Risk | Why it is real | What the plan does about it |
|---|---|---|---|
| **1** | **Deadlock with the engine lock.** The gate compiles on the GUI thread, and `compile_script` takes `ENGINE_LOCK` (`core/session.py:158`) | An AI tool holds the same lock for its whole call (`tools/ollama_utils.py:867`) | The gate runs **after** the worker-running guard (`app/ai_dock.py:1064-1065`), so no AI turn is in flight. The worker never waits on the GUI, and `compile_script` never waits on the designer worker, so there is no cycle. **T15** proves it with the turn deliberately left running |
| **2** | **A compile triggered by Send while an AI tool runs.** | A cancelled turn's worker can still be alive: `closeEvent` waits only 1000 ms (`:1255`) | The guard at `:1064` uses `isRunning()`. The gate never starts a second worker. The cost is a **GUI freeze for one compile** on the 13-bus (tens of ms), stated rather than hidden |
| **3** | **The UX chunks moved the docks.** U4 split `_make_ai_dock` from `_mount_ai_dock` and made the AI dock the rightmost panel | The hook wiring has to land where it survives re-mounting | Both hooks are installed in **`_make_ai_dock`**, next to the existing `circuit_state_changed.connect` at `:1832`, which is the one place the dock is built once and never rebuilt. `saveState`/`restoreState` only hide docks; they do not rebuild them |
| **4** | **Validation on the Send path costs something.** `validate()` runs `synthesize()` and `compile_circuit()` | Two extra walks of the model per question | Measured in the build chunk and recorded; the cost is on Send only, never on an edit. If it is more than 50 ms on the 13-bus, that number goes in the report |
| **5** | **The long context paragraph was doing a job.** `build_session_context_message` is rebuilt each round "so a load in an earlier tool call is visible to the next one" (`tools/ollama_utils.py:141-144`) | Replacing it with one fixed sentence loses that | The tool **result** already carries `circuit_name`, `bus_count`, `is_solved` (`mcp_server/tools.py:112-120`), and `SYSTEM_PROMPT` already names `_canvas/current.dss`. **T10** pins that the paragraph is intact when no hook is set, so the fallback is the status quo |
| **6** | **The AI is told "the AI is behind" and may then solve against something not in the drawing** | That is the truth, and the owner asked for it | The sentence says so in plain words. The tools still work: the engine really does hold those changes |
| **7** | **A second source of truth about "what is loaded"** | Easy to add by accident | §4 lists every reused field. The new module holds **no state** - it is a pure function of four arguments |
| **8** | **The seven `Qt6Gui.dll+0xc0000005` crashes** are still UNKNOWN | The AI work neither fixes nor worsens them | Nothing new runs at teardown. The review's 21 close-while-busy cycles and 40+40 smoke runs were clean; **T15** adds one more shape of that cycle |
| **9** | **D6 makes the first question compile AND solve, both on the GUI thread under the engine lock** | A solve on a very large circuit can take a long time, and the GUI cannot be redrawn while it holds the lock | Measured on the 13-bus and recorded. The gate runs only on `NEEDS_COMPILE`, never on `READY`, so the cost is once per edit session and not per question |
| **10** | **D10 puts an OpenDSS error into `appendHtml`** | An OpenDSS error can contain `<` or `&`; unescaped, `appendHtml` would eat the rest of the line - and an error message is exactly when the whole message matters | `html.escape` before the append. **T6b** feeds an error containing `<circuit>` and asserts the whole message survives |
| **11** | **D7 leaves `update_ai_view()` with no user-facing entry point** | Easy to "helpfully" wire a shortcut back in later, which would undo D7 | The source scan **T11** fails on "Update AI's view of the drawing", and `AGENTS.md` rule 4 forbids reintroducing a second way to do one thing |

---

## 11. The decisions, as taken

Answered by the owner on 2026-10-05. **Settled. Not re-opened.**

| # | Question | Answered |
|---|---|---|
| **D1** | The two unnamed status-bar sentences | Shorter and plainer: `AI: nothing to see`, `AI: drawing is behind the engine` |
| **D2** | Say it when the app refreshes by itself? | One Message Log line |
| **D3** | Do warnings block a question? | No - errors only |
| **D4** | Which validator? | `core/designer/validate.py::validate(circuit)`; no bridge written |
| **D5** | The long live-circuit paragraph | Replaced; kept as the no-hook fallback |
| **D6** | Also Solve after the automatic compile? | **Yes** |
| **D7** | Does F5 still refresh the AI's copy? | **No - removed completely. All AI updating is automatic, with nothing manual left for the user** |
| **D8** | A blocked question | Kept in the box |
| **D9** | A replacement for the deleted menu action? | No |
| **D10** | A compile that fails | Message Log, **in red, like an Error** |

---

## 12. Two NEW decisions that fell out of D6 and D7

Neither existed when the first ten were asked. Both are **recommended for
approval**, and both are small enough to decide in one line.

### D6-a. Does a plain Solve (F6) still clear the "the AI changed the engine" flag?

**The problem.** `show_results()` clears `_ai_changed_engine` on **every** solve
(`app/editor_window.py:2265-2267`). Its comment says a solve the user asked for
"makes the engine match what is on screen" - true for a solve of the drawing,
**false** for a solve of a circuit the AI has already fixed, because that fix is
in the engine and **not** in the drawing. So:

| Sequence | Today | With auto-sync as planned |
|---|---|---|
| AI applies a fix, then the user presses **F6** | flag cleared | flag cleared, so the **next question recompiles and throws the AI's fix away**, and says nothing about it |
| AI applies a fix, then the user just asks a question | flag cleared by the tool's own path | `READY_AI_MODIFIED`, **no recompile**, the fix survives |

The second row is the owner's wish. The first row would quietly undo it, and the
user would see no warning.

**Recommended:** clear the flag on a solve **only when the engine holds the
drawing's own snapshot**, which is the same test `_engine_holds_the_snapshot()`
(`:2866`) already makes. A solve of anything else leaves the flag standing.
One extra condition on one line, and it makes F6 agree with the automatic path.

### D7-a. After D7, does a manual F6 (Solve) with a stale AI copy still warn?

**The problem.** With D7, F5 does not publish anything, so a user who presses F5
and then F6 gets voltages on the drawing while the AI's copy is still behind.
The automatic path fixes that on the next question, so it is not a wrong answer -
but the status bar says `AI: will refresh when you ask`, which is now the only
thing telling them.

**Recommended:** no new warning. The short indicator is the warning, it is always
visible, and it is exactly the sentence that describes this state. Adding a
second one would be noise.

---

## 13. What D6, D7 and D10 cost, said plainly

| Consequence | Is it a problem? |
|---|---|
| **D6:** a non-converging drawing now logs "Solve did not converge after N iterations" (`:2250`) on **every** question, not only on F6 | No. It is true every time, and the user should know |
| **D6:** asking a question now paints voltage badges on the drawing, because `solve()` calls `show_results()` | Worth knowing. It is the same thing F6 does, and it is what you asked for |
| **D6:** the first question on a big circuit is now compile **and** solve, both on the GUI thread holding the engine lock | The GUI waits. 13-bus: tens of milliseconds. A very large circuit: longer. See risk 4 in §10 |
| **D7:** pressing F5 and then asking a question compiles **twice** | No. One is your F5, one is the automatic path. Keying "needs a compile" off the snapshot text rather than off "last compiled" is what keeps them honest |
| **D7:** `update_ai_view()` loses its menu entry and its only other caller | It becomes an internal method of the automatic path. Its seven test call sites become the automatic path too |
| **D10:** `log()` gains a keyword and the failure lines go red | No. Every other log line is byte-identical |

---

## 14. What is UNVERIFIED or UNKNOWN

| Item | Label |
|---|---|
| Every line number in §2 | **READ** on 2026-10-05, **after** the UX track had already moved `app/editor_window.py` from 3007 to 2907 lines. That file is being edited by another session right now, so the numbers are a pointer on a moving target. The names never drift |
| The 1020/3 floor, selfcheck, hand calc, smoke loop, mcp_server scan | **RAN** on this machine, this session, with the dirty tree |
| The claim that `core/designer/validate.py` is Qt-free and OpenDSS-free | **RAN** (import check). Its behaviour on a canvas-built `Circuit` is **UNVERIFIED** until **T17** |
| The cost of `validate()` on the 13-bus | **UNKNOWN** until measured in the build chunk |
| With D6, the cost of compile **plus** solve on the GUI thread | **UNKNOWN** until measured. It goes in the report |
| D6-a and D7-a (§12) | **NOT YET DECIDED.** Both have a recommended answer and neither is built until they are |
| Whether a human's first question in the real window behaves like the scripted ones | **UNVERIFIED** - unchanged from the review; it needs your hand-check, and `docs/verify/ai-dock-in-editor.md` §9 is the list |
| The seven `Qt6Gui.dll+0xc0000005` crashes | **UNKNOWN**, unchanged |
| "Looks right" to you | **UNVERIFIED** until you say so |