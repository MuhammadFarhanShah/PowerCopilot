# Review: the AI-dock work in PowerCopilot (an attempt to break it)

Reviewed branch `feature/etap-style-editor`, the five commits
`485b402 803d62a dc30c66 7218b67 3a9ea67`, base `9f9a100`.
Reviewer read `AGENTS.md` and used its rules as the criteria. **Nothing in the
repo was changed, nothing was committed, the registry was not touched.** Every
probe script and every mutation plugin lives in `%TEMP%\aiprobe\`.

Read each finding as: what is wrong, how to see it, how bad it is.

---

## Step 1 — the numbers it claims

| Check | Claimed | What I actually got |
|---|---|---|
| `pytest` | 872 passed / 3 skipped | **872 passed, 3 skipped** (57s) — matches |
| `--selfcheck` | 16 buses / 38 elements / 3466.0 kW / 112.4 kW / PASS | **Buses 16, Elements 38, Total Load 3466.0 kW, Losses 112.4 kW, SELFCHECK: PASS** — matches |
| `tools/verify_hand_calc.py` | 0.960856 pu, match True | **LoadBus voltage = 0.960856 pu, match: True** — matches |
| smoke loop, windows, 5 runs | exit {0: 5}, 0 tracebacks | **exit codes: {0: 5} timeouts=0; non-0xe0465043 fatal exceptions: 0; tracebacks 0 in 0 of 5** — matches |
| smoke loop, offscreen (extra) | — | **exit {0: 3}, 0 fatals, 0 tracebacks** |
| `mcp_server` `print(` | prints nothing | **0 matches** |

Every headline number reproduces. Also live: `tools/groq_live_check.py` printed
all five PASS on my run (key found 56 chars, 11 models, model live, chat 0.6s,
tool round trip 2.0s → **16 buses / 0.9608 pu at bus 611**).

The floor is honest. The problems are below it.

---

## Findings, worst first

### 1. CONFIRMED — the status bar says "up to date" when the AI is reading the WRONG circuit

**What is wrong.** "AI view is up to date" is worked out by comparing how many
things are in the undo list (`undo_stack.count()`) with how many there were when
the snapshot was written. That number does not describe the drawing. Several
perfectly normal user actions leave the number unchanged while completely
replacing the circuit.

**How to see it.** Open the 13-bus, press F5 (status: "up to date"), then
**File > Open Circuit...** and pick `circuits\demo\two_bus_emitted.dss`.

```
CASE D: 13-bus compiled, then open the TWO-BUS demo
  count=0 index=0 panel==file:False
  status: AI view is up to date (snapshot 20:59:44).
  >>> STATUS IS WRONG
```

Same thing with **File > Open Project...** on a different project: status "up to
date", file on disk is the old circuit. The reason is
`app/editor_window.py:1636` and `:1758`: opening a file does
`self.undo_stack.clear()`, so the count drops to 0 — and 0 is exactly what it was
when the snapshot was made. Both cases read **count=0 index=0**.

Two more ways to get the same wrong answer, both measured:

* **Undo, then two new edits.** Take a snapshot at count 5, undo twice, place
  two symbols. Count is 5 again, so the bar says "up to date" — but the drawing
  is different text (`panel==file:False`).
* **Study > Circuit Settings, change 60 Hz to 50 Hz.** That path calls
  `refresh_script()` (which changes the panel) but pushes **no undo command**, so
  the count does not move. Status stays "up to date" while the panel text now
  says `defaultbasefrequency=50`.

**How bad is it.** High, and it is the one job this piece of code exists to do.
The report's own words for `app/ai_snapshot.py` are *"An AI that quietly sees
yesterday's circuit is worse than one that says it cannot see anything."* That is
exactly what happens after File > Open. The user asks the AI about the two-bus
circuit and gets confident numbers for the 13-bus one, with a green "up to date"
next to it.

**Fix idea.** Compare the *text*, not a counter. Keep the snapshot string you
wrote (or read the file back) and compare it with `script_view.toPlainText()`.
That is always right, it costs one string compare of a few KB on a status-bar
refresh, and it deletes a whole class of bug. If you must avoid keeping the text,
`undo_stack.index()` (the *position*, not the *count*) fixes the two Open cases
but **not** the base-frequency case — only the text compare fixes all of them.

### 2. CONFIRMED — the tests do not catch finding 1, even when the check is broken on purpose

**What is wrong.** I made `_is_drawing_dirty_since_snapshot` always return
"clean" (as if the check were deleted) and ran the whole suite.

```
$ pytest tests/ -p mutate --mutate alwaysfresh
[MUTATION M2] the AI-view dirty check now always says 'up to date'
FAILED tests/test_ai_dock_in_editor.py::test_an_edit_marks_the_view_out_of_date_and_a_refresh_clears_it
1 failed, 871 passed
```

**How to see it.** One test out of 872 notices. There is no test for "opened a
different file", none for "opened a different project", none for "changed the
base frequency", none for "undo then edit again".

**How bad is it.** High, because it means the four tests that claim to cover the
standing states cover one fifth of the behaviour. The tests are not lying, they
are just narrow — but the report presents them as "the user is never misled", and
they do not establish that.

### 3. CONFIRMED — a dry-run mitigation leaves a Reactor in the engine and never tells the user

**What is wrong.** `mitigate_overvoltage(apply=False)` is described everywhere as
side-effect free. It is not. When the winning strategy is the shunt reactor, the
code calls `session.ensure_reactor(...)`, which **creates a new element** in the
live engine. The revert function's own comment says it: *"Switch the tested
reactor back off (OpenDSS cannot delete it)."* The element stays. And because the
result carries `circuit_modified: False`, `app/ai_dock.py:244` never emits
`circuit_state_changed`, so the user is never told.

**How to see it.**

```
$ python probe_dryrun.py     # the no-regulator circuit from test_overvoltage_skill.py
dry run message: Dry run: add 225 kvar shunt reactor ovm_b1 at b1 would resolve b1;
                 the circuit was left unchanged.
circuit_modified: False
LIVE ENGINE element names after the dry run:
  ['Capacitor.c1', 'Line.l1', 'Line.l2', 'Load.lo1', 'Load.lo2',
   'Reactor.ovm_b1', 'Vsource.source']
reactor left behind: ['Reactor.ovm_b1']
```

Note the message says "the circuit was left unchanged" and it is wrong; a sibling
run reported the honest "changed by the trial and did not return exactly to its
baseline". The message flip-flops between runs.

**How bad is it.** Medium-high. The next Compile wipes it, and the voltages do
come back identical (I checked), so the user is not shown wrong numbers. But the
app now holds an element that is in no drawing and in no file, and the flag the
whole "tell the user" mechanism is built on is lying. If anyone later adds a "what
is loaded" list, this element appears from nowhere.

**Fix idea.** Treat "an element was added to the engine" as a modification, even
in a dry run — set `circuit_modified` when `ensure_reactor` ran, or reload the
circuit from the script after a dry run instead of leaving the trial behind.

### 4. CONFIRMED — an ordinary AI question is reported to the user as "the AI changed the engine"

**What is wrong.** `app/ai_dock.py:247` emits `circuit_state_changed` for
`load_circuit`, `load_solve_getvoltages` **and** `solve_powerflow`. The new
window's handler (`app/editor_window.py:2095`) treats that signal as "the AI
changed the circuit" and shows a **red** message: *"The engine no longer matches
the drawing. AI changes are not saved to the drawing."* But those three tools only
**load and solve**. Loading the snapshot of the very drawing on screen makes the
engine *more* in agreement with the drawing, not less.

**How to see it.** I stubbed Groq with a fake that calls `load_solve_getvoltages`
and then answers, in a real window with the 13-bus open and compiled.

```
(a) after an ordinary AI question that only LOADED and SOLVED:
    status: The engine no longer matches the drawing. AI changes are not saved...
    _ai_changed_engine = True
    badges stale? True
    log: The AI used 'load_solve_getvoltages', which changed the engine.
    >>> did the app accuse the AI of changing the engine? True
```

**How bad is it.** Medium-high, and it is a *first impression* problem: the very
first thing a new user does — type a question — puts a red warning in the status
bar and greys out every voltage badge. The message is also **sticky**: pressing
### 5. CONFIRMED — the "key never leaks" claim has holes (400 / 403 / 500)

**What is wrong.** The report says "no network, timeout, non-JSON, empty or
malformed-tool-call path leaks the key into a message or a traceback". The four
*mapped* statuses are safe. Everything else falls through to
`raise GroqError(f"Groq API error ({status}): {summary}")` at
`tools/groq_utils.py:594`, and `summary` is the provider's own body, truncated to
300 characters and otherwise unfiltered.

**How to see it.** I fed `call_groq` a fake response whose body contains the key:

```
500 LEAK | Groq API error (500): boom for key gsk_SECRET_abcdef
403 LEAK | Groq API error (403): forbidden key gsk_SECRET_abcdef
400 LEAK | Groq rejected the request as malformed (400): ... Details: bad tools for key gsk_...
401 clean
404 clean
429 clean
```

**How bad is it.** Medium as a real risk (Groq does not normally echo your key),
high as an honesty problem: the report states a guarantee in the present tense and
the code does not keep it. The test that claims to prove it
(`test_no_failure_ever_leaks_the_key`) only parametrizes 401/404/429/400/500 with
bodies that **happen not to contain the key** — it cannot fail.

**Fix idea.** Redact anything that looks like the key out of `summary` before it is
rendered — one `summary.replace(api_key, "<hidden>")` — and make the leak test put
the key *into* the fake body, which is the only version of that test that proves
anything.

### 6. CONFIRMED — a fresh window says "the AI cannot see your drawing", while the AI can, and does

**What is wrong.** The snapshot file is never deleted, and it is never marked with
the time or the circuit it came from. A new window starts with
`_ai_snapshot_at = None` and says "cannot see your drawing yet" — but the file from
the previous session is still sitting in the allowed root, and the system prompt
still tells the model to use `_canvas/current.dss`.

**How to see it.**

```
--- session 1: open the 13-bus and compile ---
snapshot on disk: True 5126 bytes

--- session 2: a FRESH window, nothing compiled ---
status bar says: The AI cannot see your drawing yet. Press Compile (F5) ...
snapshot file still on disk: True

And if the model calls load_solve_getvoltages on it:
  ok: True   bus_count: 16  element_count: 38  total_load_kw: 3466.0
```

**How bad is it.** Medium-high, and it is the mirror image of finding 1: there the
app says "current" when it is stale, here it says "nothing" when there is
something. Both mislead. The status bar is doing its job; the *file* is the
problem — nothing ties it to a session.

**Fix idea.** Delete the snapshot when a window opens (or write a one-line header
comment with the timestamp and compare it), and have the tool layer refuse a
snapshot that does not belong to the current window.

### 7. SUSPECTED (mechanism confirmed, damage not demonstrated) — the snapshot write is not atomic

**What is wrong.** `app/ai_snapshot.py:79` is a plain `write_text`. The file is
truncated and rewritten in place. A reader on another thread — which is exactly
what an AI tool call is — can read it while it is being written.

**How to see it.** A reader thread hammering the file while writing a 2.4 MB
snapshot:

```
full size 2448890; 280 reads; 2 read a PARTIAL file
partial sizes seen: [0]
```

**How bad is it.** Low for a normal circuit (the window is microseconds and the
panel is a few KB), but it is a real "AI reads half a circuit" and it is free to
fix.

**Fix idea.** Write to `current.dss.tmp` then `os.replace()`. That is atomic on
Windows and takes three lines.

**Two things about the snapshot that are FINE**, checked because they were asked
about: `newline=""` is correct — the bytes on disk are byte-for-byte the panel
text (`identical: True`, no CR), and the GUI feeds the engine the same text line by
line through `dss.Text.Command` while the AI makes OpenDSS read the file, so there
is no line-ending mismatch to worry about. The encoding is explicit `utf-8` on both
write and read.

### 8. SUGGESTION — the shared lock is per-call, so a long AI job is not atomic against the GUI

**What is wrong.** `core/engine_lock.py` is the right idea and the implementation
is correct as far as it goes. But it protects **one `session` call**. A tool like
`mitigate_overvoltage` takes the lock about thirty separate times, and between two
of those takes the GUI thread can compile a completely different circuit. Nothing
detects the swap.

**How to see it.** One AI dry run, with a second thread loading and solving the
two-bus demo in a loop; I tagged the engine's bus list at every measurement the AI
made:

```
measurements the AI made: 2
   engine buses at a measurement: b1|sourcebus|t1
   engine buses at a measurement: loadbus|sourcebus
>>> the AI made 2 measurements of ONE job and saw 2 different circuits.
```

**How bad is it.** Medium, and this is a **design** point rather than a bug. The
shared lock guarantees "not two threads inside the C library at once", which is what
OpenDSS needs. It does **not** guarantee "one AI operation sees one circuit", which
is what the *user* needs. The report presents Part A as "MET, every pre-registered
item", and by its own words it is — but the framing "one shared engine lock for both
OpenDSS doors" reads as more than it delivers.

**Fix idea.** Either take the lock once around a whole tool call at the dispatcher
level (`tools/ollama_utils.execute_session_tool`), or add a generation counter the
session bumps on every compile and the tools check.

### 9. SUGGESTION — holding the engine lock while waiting for the worker is a 5-minute freeze, not a crash

**What is wrong.** Nothing does it today, and `core/engine_lock.py` says so in
prose. But if it ever happens, the failure mode is bad: the caller waits on the
single worker, the worker waits on the lock the caller holds.

**How to see it.** I did it on purpose, with the timeout shrunk to 5 s:

```
[1] hold ENGINE_LOCK on this thread, then WAIT for the designer worker
    raised after 5.0s: EngineBusy: The solver is taking longer than this
    circuit allows — try a smaller circuit, or try again in a moment.
```

With the shipped `engine_result_timeout_s = 300.0`, that is **five minutes of a
frozen window** before the user gets a message about a smaller circuit, which is the
wrong sentence entirely. With `max_queued_engine_calls = None` there is no timeout at
all — my probe hung until I killed it.

**How bad is it.** Low today (nothing takes that path), but the safety net is weak
and its message is misleading.

**Fix idea.** A comment is not a guard. Either assert the lock is not held before
submitting, or give the wait a short timeout with a message that names the real
cause.

### 10. SUGGESTION — `dss_guard` is now nearly dead weight, but keep it

**What is wrong.** With `timed()` taking the shared lock, `dss_guard`'s own acquire
is a no-op re-entry on the worker thread. What is left is the GC suspend and the
FP-trap re-mask, which are still worth having.

**How to see it.** gc is off inside it and the lock is reported held, but the lock
was already held by `timed()`.

**How bad is it.** Very low. **Do not remove it** — removing it would change GC
### 11. VERIFIED CLEAN — an RLock is right here; a plain Lock would break things

This question came out clean and it is worth recording why. `core/session.py` has
31 lock-taking methods and several call another lock-taking method. I enumerated
them:

```
functions using `with self._lock`: 31
nesting, e.g.:
  get_compact_voltages -> get_data
  get_power_balance     -> get_data, get_element_results
  export_loaded_data    -> get_data
  load_and_solve        -> load_path, solve, get_data, get_compact_voltages
  compile_project       -> compile_script
  set_capacitor_state   -> _edit_shunt
  set_reactor_state     -> _edit_shunt
```

A plain `Lock` would self-deadlock on the first of those. **Keep the RLock.** One
caveat: `engine_lock_is_held()` reaches into `RLock._is_owned`, a private CPython
attribute. It works today and `RLock` is guaranteed to have it, but it is not a
public promise.

### 12. SUGGESTION — `engine_lock()` and `engine_lock_is_held()` are unused by production code

`core/engine_lock.py` offers three things: the lock object, an `engine_lock()`
context manager, and `engine_lock_is_held()`. Both helpers are used by **tests
only**. Production uses `ENGINE_LOCK` directly, in three places
(`core/session.py:158`, `core/designer/engine.py:132` and `:180`). Dead surface area
on a brand-new file. Either use `engine_lock()` in those sites (nicer to read) or
delete the helpers.

### 13. SUGGESTION — `__all_providers__` is a dead name

`app/ai_dock.py:77` defines `__all_providers__` and nothing reads it (grep across
the repo: one hit, the definition). `AGENTS.md` rule 4 forbids dead copies and
shims. Delete the line; the comment above it is worth keeping.

### 14. SUGGESTION — the key is in the Windows registry in plain text, and QSettings is a debatable store

**Where it is.** Confirmed by reading the registry (values never printed):
`HKCU\Software\GridOrch\PowerCopilot\apiKeys\groq` — 56 characters, **plain text,
no encryption**. Same under the old `GridOrch\CircuitViewer`. That is normal for
this class of app and is not a regression from this work. But `QSettings` is a
strange home for a secret: it is a general preferences store, it is wiped by "reset
app settings" in Windows, and it is synced by some roaming-profile setups. A small
OS keyring call, or a file under `%LOCALAPPDATA%` with a tight ACL, would be
better. **Report only** — do not change it in this pass.

The legacy-copy fallback itself is **correct**: it writes to the **new** name, and
`logger.info` interpolates only `provider`, `LEGACY_APP_NAME` and `APP_NAME`. The
value is never in that line. Good.

The tiny `app/main_window.py` diff is **correct**: the old window now calls the same
two helpers, so there is one implementation of "where a key lives".

### 15. CONFIRMED — no test uses a throwaway QSettings for the *new* store, so tests read the owner's real key

**What is wrong.** The old `MainWindow` tests stub `main_window.QSettings`, so they
are safe. The **new** editor path does not: `EditorWindow._mount_ai_dock` calls
`load_cloud_keys()` with no argument, which builds a real `QSettings`.

**How to see it.** I ran the suite with a spy `QSettings` that records accesses
(lengths only, never values):

```
===== 1066 accesses; 0 real writes =====
  READ/WRITE real store ('GridOrch', 'PowerCopilot')
  READ/WRITE real store ('GridOrch', 'CircuitViewer')
    value('apiKeys/gemini') -> set, length 53
    value('apiKeys/groq')   -> set, length 56
```

176 of those accesses are in `tests/test_ai_dock_in_editor.py` alone. **0 writes**
happened, because on this machine the new store is already populated so the
migration does not fire. On a machine where only the old name is populated,
**running the test suite would write the owner's real key into the real registry** —
I confirmed that path fires by simulating an empty new store:

```
writes the migration WOULD make to the real registry:
  ['PowerCopilot/apiKeys/gemini (value length 53)',
   'PowerCopilot/apiKeys/groq (value length 56)']
```

**How bad is it.** Medium. A test-hygiene bug with a real side effect on someone's
machine, and `tests/test_api_key_settings.py` explicitly claims *"QSettings is
stubbed throughout, so these tests never touch the real GridOrch/CircuitViewer
settings on the test machine"* — true of that file, false of the new one.

**Fix idea.** Have the `window` fixture in `tests/test_ai_dock_in_editor.py`
monkeypatch `app.ai_settings.QSettings` to the existing `_MemorySettings`, the same
way the old tests do.
suspension behaviour, which is the one thing it still does that nothing else does.
### 16. SUGGESTION — the "zero network calls" test is weaker than it looks, but the claim survives

**What is wrong.** `test_no_network_call_while_the_window_constructs_or_sits_idle`
stubs six attributes **on `ai_dock`**. A call from any other module, or through
`httpx` directly, would sail past.

**How to see it.** I replaced the stubs with a **program-wide** block — `socket.
connect`, `connect_ex`, `create_connection`, `getaddrinfo`, `gethostbyname`,
`http.client.connect`, `urllib.request.urlopen`, `httpx.post/get/Client/request`,
`requests` — then built the real window, showed it and sat idle 5 s.

```
building the window with the network blocked program-wide...
  built. calls so far: []
  after 5 s idle. calls: []
  RESULT: no network calls
```

**How bad as a test.** Low-medium. The stub list is the weak part; the claim itself
is **true**. Worth noting the block also caught something the stub-based test cannot
see: when I then pressed Send with a fake Groq key, the block fired
(`socket.connect(... 127.0.0.1 ...)`) — a turn *does* reach the network, which is
correct and expected, and is exactly what an attribute-stub test would have let
through silently.

**Fix idea.** Move the program-wide block into the test. It is 20 lines and it proves
the thing instead of a neighbour of the thing.

### 17. VERIFIED HONEST — the 5e-5 tolerance is real, not a bent test

I compared every bus. The AI value is **exactly** the GUI value rounded to 4 decimals,
16 out of 16:

```
bus      AI          GUI(full)             round(gui,4)   exact?
exactly equal to round(gui,4): 16/16;  not equal: 0
worst |AI - GUI| = 4.989801978716457e-05   tolerance claimed = 5e-5
```

And the rounding is deliberate in the source: `core/session.py
get_compact_voltages` ends with `round(bus_display_voltage(b), 4)`, in a function
whose docstring says *"for LLM consumption"*. The report's account of why 1e-9 was
unreachable is **correct and was written honestly**.

### 18. VERIFIED HONEST — closing the window mid-turn is safe

The 30-cycle test only builds and throws away windows, so I ran the harder case: a
fake-provider turn held open across `close()`.

```
turn in flight: True  worker running: True
closing the window now...
close() returned after 1.02s
worker still running after close? True
excepthook captured: nothing
still alive; process did not abort

=== 20 rounds of close-while-a-turn-is-in-flight ===
rounds done; excepthook captured: nothing
PROCESS STILL ALIVE at the end
```

`AIDock.closeEvent` cancels and waits 1000 ms, which the fake provider outlasts, so
the worker really is still running when `close()` returns — and nothing blew up, over
21 close-while-busy cycles. The teardown work holds.

### 19. VERIFIED — "ADAPT, NOT REWRITE" was kept

`git diff 9f9a100 HEAD` hunk headers show the changes are all where the report
says:

* `app/ai_dock.py` — 8 hunks, all in the constructor, the send preflight, or
  docstrings. `run()`, the round-2 guard and `_run_tool` are **untouched**.
* `tools/ollama_utils.py` — 2 hunks, both in `SYSTEM_PROMPT` and
  `build_session_context_message`. `execute_session_tool` is **byte-identical**.
* `tools/groq_utils.py` — 3 hunks: the nameless-tool-call error, the new
  `_plain_words`, and the 429 branch.
* `core/skills/overvoltage_mitigation.py` — not edited at all, as claimed.

No file changed by more than ~150 lines outside `app/`. **No rewrite.**

---

## Design problems worth revisiting (not bugs)

1. **The status bar is trying to be a truth machine with the wrong tool.** A
   counter cannot describe a drawing. Text comparison can. This is the decision I
   would revisit first — it also removes the need for `_ai_snapshot_stack_index`
   entirely.
2. **A snapshot file with no identity.** It has no session, no timestamp inside it,
   no circuit name. Findings 1 and 6 are both symptoms of that. One line of header,
   or a per-session path, fixes a whole family.
3. **Two meanings for "the engine changed".** Loading, solving and mutating are
   lumped into one signal, and only the third deserves the red warning. Split the
   signal, or split the wording.
4. **`mitigate_overvoltage` mutates the engine to *test* a fix.** Even a dry run
   writes to the engine, and OpenDSS cannot undo an element. A plan/apply split
   (already on the future-work list) is the real fix; until then, "dry run" is a
   promise the code cannot keep.
5. **The lock's guarantee is narrower than its name.** "One shared engine lock"
   reads as "the engine has one owner at a time". What it gives is "one thread
   inside the C library at a time". Both are useful; only one is what was built.

---

## "Verified live" — fair, or too strong?

I ran it and it passes, so the claim is **not fabricated**. But read literally,
"verified live" is doing more work than the evidence carries. What is **covered** by
the script: a real key, a real model, a real tool round trip against the snapshot,
judged on the tool result (16 buses, 0.9608 at 611). What is **not** covered by the
script **or** by any test:

* Nobody has typed a question **in the real window with a real key**. Every
  window-level Groq path in this repo runs against a fake provider. The gap
  between "the script's worker works" and "the user's window works" is exactly where
  finding 4 lives — the false red warning would show up on a human's first question
  and no test would catch it.
* The provider picker, the model picker and the Options key dialog have never been
  driven by a person against a live key.
* Nobody has watched what happens when Groq answers in **two** tool rounds, or when
  a rate limit hits during a real turn.
* `tools/groq_live_check.py` is a script the author wrote, run on one machine on one
  day. It is not in CI and cannot be.

**Verdict.** "Groq's tool path works, proven by a live check" is fair. "Verified
live" as a blanket on the feature is one step too strong. Suggest: **"live Groq
transport and one tool round trip verified by script; the in-window experience with
a real key is UNVERIFIED."** The report already says this in its "Still unknown"
section — the summary line above it is the part that oversells.

**The six `Qt6Gui.dll+0xc0000005` crashes.** Still unknown, as stated. Does this work
change the risk? Both directions, honestly:

* *Better:* the dock now stops its timer and joins its probe thread in `closeEvent`
  before Qt destroys anything, and my 21 close-while-busy cycles were clean.
* *Worse:* there is now one more QThread (the per-turn worker) and one more signal
  fan-out (`circuit_state_changed` -> window) alive during teardown, and
  `closeEvent` waits only 1000 ms, which my probe showed is not always enough.

The dock is a *smaller* teardown surface than before (no 1 s poll timer), so I lean
slightly better — but "still unknown" is the honest label, not "fixed".
  docstrings. `run()`, the round-2 guard and `_run_tool` are **untouched**.
* `tools/ollama_utils.py` — 2 hunks, both in `SYSTEM_PROMPT` and
  `build_session_context_message`. `execute_session_tool` is **byte-identical**.
* `tools/groq_utils.py` — 3 hunks: the nameless-tool-call error, the new
  `_plain_words`, and the 429 branch.
* `core/skills/overvoltage_mitigation.py` — not edited at all, as claimed.

No file changed by more than ~150 lines outside `app/`. **No rewrite.**

### 20. The ten edited tests: justified vs bent

| Edited test | Justified? |
|---|---|
| `test_window_has_the_four_expected_menu_titles` → five | **Yes.** The Options menu is a real, intended addition. |
| `test_model_selector_is_hidden_for_cloud_providers` retargeted Gemini→Groq | **Yes.** Gemini is now hidden; the rule (cloud hides the picker) is unchanged and still asserted. |
| `test_missing_key_reports_the_plain_error_and_points_at_options` retargeted to Groq | **Yes**, and it gained a `_reset_settings_store()` call it needed. |
| `test_ai_dock_model_selector.py` `_make_dock` + `_enable_ollama_for_test` | **Yes.** Ollama is off by default; these tests are about Ollama. The opt-in is in one named helper with a stated reason, and `monkeypatch` restores it. |
| `test_groq_worker.py::_make_dock` | **Yes**, same reason. |
| `test_gui_lifecycle.py` + `dock._populate_model_combo()` | **Yes.** The constructor no longer probes; the send preflight does. |
| `test_ai_dock_in_editor.py` tolerance 1e-9 → 5e-5 | **Yes, and it is stronger than what it replaced** — it also pins the rounding itself. See finding 17. |
| the four "standing states" tests | **They pass, but they only cover one of the five states** — see finding 2. Not bent, just thin. |

I found **no test that was bent to make new code pass**. Every edit is traceable to a
stated behaviour change, and the two largest ones are documented in place.

---

## Packaging (report only)

The snapshot lives at `<allowed root>/_canvas/current.dss`, and the allowed root
defaults to `<repo>/circuits` (`mcp_server/tools.py:17-22`). Packaged under
`C:\Program Files\...`, that folder is read-only for a normal user. I pointed the
writer at exactly that path:

```
SnapshotError: The AI's folder could not be created at
C:\Program Files\PowerCopilot\circuits\_canvas: [WinError 5] Access is denied.
Check that C:\Program Files\PowerCopilot\circuits exists and you can write to it.
```

**What breaks:** not a crash, and the message is honest and plain — that part is well
built. But the AI is then permanently blind, with no way to fix it from the UI, and
the root does not exist beside a built exe at all (already on the future-work list).
Suggested fix for step 15: put the canvas under
`%LOCALAPPDATA%\GridOrch\PowerCopilot\canvas` and have the sandbox accept that one
extra path, or set `CIRCUIT_ALLOWED_ROOT` at first run.

Also note `.gitignore` now ignores `circuits/_canvas/`, and `git status` is clean —
the snapshot is correctly treated as output, not source.

---

## The three things to fix first

1. **Make the AI-view check compare text, not a counter** (finding 1). Four
   measured user sequences get a wrong answer today, and one of them hands the AI a
   completely different circuit while the bar says "up to date". Then add the four
   missing tests (finding 2), because right now only 1 test in 872 notices when the
   check is broken.
2. **Stop calling a load-and-solve an engine change** (finding 4). The first thing a
   new user does puts a red "the AI changed the engine" warning on screen and greys
   every badge. Only `mitigate_overvoltage` with `circuit_modified` should do that;
   clear the flag on Solve, not only Compile.
3. **Make the key-leak guarantee real** (finding 5). Redact the key out of the
   provider's body before rendering it, and make the leak test put the key *into* the
   fake body so it can actually fail. Right now the guarantee is asserted in the
   report and not held by the code on 3 of 6 status codes.

Close behind: finding 3 (dry run leaves a Reactor and says nothing) and finding 6
(fresh window reads the previous session's circuit).

---

## What I could NOT check, and why

* **A real Groq turn in the real window with a real key.** I ran
  `tools/groq_live_check.py` (all five PASS) but did not type into the GUI with a
  live key, so I cannot say what a human sees on their first question. This is the
  single most important untested thing.
* **The six `Qt6Gui.dll+0xc0000005` crashes.** Reproducing them needs the owner's
  LocalDumps setup and a real interactive session. My 21 scripted close-while-busy
  cycles and 8 smoke-loop runs were clean, which is weak evidence, not proof.
* **Whether the registry writes during tests would actually corrupt anything.** I
  confirmed the migration code path fires and confirmed 0 writes happened *on this
  machine* (because the new store is already populated). I did not delete the
  registry to force the write, because the task said not to change it.
* **Whether the 5 s `EngineBusy` wait I triggered is reachable in production.** I
  built that scenario deliberately. I found no production path that holds the lock
  across a wait for the designer worker, so finding 9 stays "the safety net is weak"
  rather than "there is a hang".
* **Timing under real load.** The 0.039 s window-build claim and the 1.4-2.0 s tool
  timings are consistent with what I saw, but I ran the smoke loop 5+3 times, not
  the 40+40 the report claims, and I did not re-measure the window-build delta.