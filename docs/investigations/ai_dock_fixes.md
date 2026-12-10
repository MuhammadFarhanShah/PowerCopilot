# Fixing the AI-dock review findings

Every finding in [`ai_dock_review.md`](ai_dock_review.md) is fixed here, in five
groups. **This file is written BEFORE the code** (pre-registration), then updated
with actual-vs-pre-registered at the end of each group.

Labels: **READ** (source, file:line), **RAN** (executed, output quoted),
**INFERRED**, **UNKNOWN**.

Rules followed: `AGENTS.md` — minimal diffs, no new dependencies, no duplicate
implementations, code and docs in separate commits, never print/log a key, never
touch the Windows registry.

**The lesson being applied everywhere (finding 2):** a test that cannot fail does
not count. For every group below I temporarily undid the fix, showed the new
test FAILING, and restored the fix. The result is recorded per group as
**"test fails without fix"**.

---

## Baseline, recorded first (RAN)

| Check | Floor |
|---|---|
| `.venv\Scripts\python.exe -m pytest` | **872 passed, 3 skipped** |
| `main.py --selfcheck circuits\13Bus\IEEE13Nodeckt.dss` | **16 buses / 38 elements / 3466.0 kW / 112.4 kW / PASS** |
| `tools\verify_hand_calc.py` | **0.960856 pu, match: True** |
| `tools\gui_smoke_loop.py --runs 5 --platform windows` | **exit {0: 5}, 0 fatals, 0 tracebacks** |

These must not move, except for a rising test count.

---

## GROUP 1 — "Is the AI's view current?" must tell the truth

Findings 1, 2, 6, 7.

### Pre-registered (written before the code)

**1a. Compare TEXT, not a counter.** `EditorWindow` remembers the exact snapshot
text it wrote. "Up to date" means that text equals the script panel's text right
now. The undo-count comparison goes. This must be right for undo, redo, open a
`.dss`, open a project, clear canvas and a base-frequency change with no per-action
hooks.

**1b. Delete any old snapshot at window open.** It belongs to a past session. If
the folder cannot be touched, show the clear message and do not crash.

**1c. Atomic write.** Write a temp file in the same folder, then `os.replace()`.
Explicit `utf-8`, byte-for-byte the panel text, newline handling checked on
Windows.

**1d. Tests, driving the REAL window.** (i) compile then open a different `.dss`
-> not up to date; (ii) compile then open a different project -> not up to date;
(iii) snapshot at step 5, undo twice, two new edits -> not up to date; (iv) edit
then undo back to the snapshot point -> up to date; (v) clear canvas -> not up to
date; (vi) base-frequency change -> not up to date; (vii) a fresh window deletes
the old snapshot file; (viii) a reader thread never sees a partial file while
another thread rewrites it 200 times.

**Pre-registered outcome:** all eight pass; **each fails with the fix removed**;
pytest rises above 872; selfcheck / hand calc / smoke loop unchanged.

### Choice of design, and why

The panel text is the only thing that actually describes the drawing. A counter
was a proxy for it and the proxy broke in six measured ways (review finding 1).
Keeping the snapshot text in memory costs one string compare on a status-bar
refresh. `undo_stack.index()` would have fixed four of the six but not the
base-frequency case, which changes the panel without touching the undo stack — so
text is the only complete answer.

## GROUP 2 — Only warn in red when the engine really changed

Findings 3, 4.

### Pre-registered (written before the code)

**2a.** The red "The engine no longer matches the drawing..." appears ONLY when
(A) an AI tool loaded a file that is not the current snapshot, or (B)
`mitigate_overvoltage` changed the engine (apply=True, **or** any element/tap/
reactor added or changed, including during a dry run). Loading and solving the
SNAPSHOT of the current drawing is normal: no red, no grey badges.

**2b.** After `mitigate_overvoltage(apply=False)` the user is never lied to. The
dry run must leave no trial element in the engine.

**2c.** The warning CLEARS when the engine is made to match the drawing again (a
new Compile, or loading the snapshot of the current text).

**2d. Tests, real window with a fake provider.** (a) an ordinary question calling
`load_solve_getvoltages` / `solve_powerflow` on the snapshot -> status NOT red,
badges NOT stale; (b) the AI loads another file -> red + stale badges + drawing
unchanged; (c) mitigate apply -> red; (d) a dry run on the no-regulator circuit
from `tests/test_overvoltage_skill.py` -> the engine element list is identical
before and after, and the message never says "unchanged" when an element was
added; (e) after (b), Compile clears the red.

**Pre-registered outcome:** (a)-(e) pass; the wrongly-grey behaviour fails the
tests when put back; no regression in the live-refresh tests.

### Choice of design, and why

The simplest correct signal needs no new state in `core/`. The dock already knows
the tool name and, after a load, `session.dss_path`. Comparing that path with the
current snapshot path answers "did the AI bring in a different circuit?" exactly,
and it is information the code already has. **Chosen: compare `session.dss_path`
to the snapshot path in `app/ai_dock.py`**, and have the dock report a *reason* so
the window can word it correctly. No new counter on `CircuitSession` — that would
be a second source of truth about "what is loaded", which `session.dss_path`
already is.

---

## GROUP 3 — Key safety and test safety

Findings 5, 15, 16.

### Pre-registered (written before the code)

**3a.** Redact the key from EVERY error text before it can be shown or logged:
replace the exact key with `<hidden>` AND any token shaped like
`gsk_[A-Za-z0-9_]+`. Covers 400, 401, 403, 404, 429, 500, network, non-JSON,
empty and malformed-tool-call paths.

**3b.** `test_no_failure_ever_leaks_the_key` is rewritten so the fake provider body
CONTAINS the key and a `gsk_` lookalike, and asserts the key appears nowhere in:
the message, the chat-view text, the log records, captured stdout/stderr, or the
repr of the exception.

**3c.** An autouse fixture points the settings store at a throwaway location for
the WHOLE suite, so no test can read or write the real saved key. A test proves
it: with a fake key `gsk_TESTONLY` saved, the real store is never opened, and the
legacy-key migration cannot write to the real store.

**3d.** The "zero network calls" test becomes program-wide: `socket.socket.connect`,
`socket.create_connection`, `urllib.request.urlopen`,
## GROUP 4 — The engine lock really protects a whole AI job

Findings 8, 9, 10, 12, 13.

### Pre-registered (written before the code)

**4a.** Take the engine lock ONCE around each whole AI tool call, at the
dispatcher (`tools/ollama_utils.execute_session_tool`), so one tool call sees one
circuit. Release it BEFORE any Qt signal is emitted and before the GUI is touched.
The tool must never wait on the GUI thread or on the designer worker while holding
it — checked and stated.

**4b.** Before a thread submits work to the designer's single worker, check that
the CALLING thread does not hold the engine lock (`engine_lock_is_held()`, which
gains a real production use). If it does, raise a clear error at once instead of
freezing for 300 s. Confirm `engine_lock_is_held()` is true only for the calling
thread. Use or delete `engine_lock()`; delete the dead `__all_providers__` line.

**4c.** Comments: `dss_guard` keeps its GC suspension; fix the comment that claims
it takes the lock. Describe the lock honestly as "only one thread inside the C
library at a time, and one AI tool call is atomic" — no more.

**4d. Tests with timeouts.** (i) the review's experiment: one AI mitigation dry run
while a second thread loads/solves the two-bus demo in a loop — every measurement
of that one job sees ONE circuit; (ii) holding the lock then submitting to the
designer worker raises the clear error instantly; (iii) the existing stress test
still passes 5 times in a row; (iv) the GUI still compiles and solves while no AI
call is running (no accidental permanent lock).

**Pre-registered outcome:** (i) never shows two circuits across 50 runs; no hang;
smoke loop 40x windows + 40x offscreen exit {0: 40} with 0 tracebacks.

**Known trade-off to state in the report:** a long AI job on a huge circuit now
blocks the GUI for its whole duration. That is the price of "one AI tool call is
atomic", and it is the right trade: a wrong answer is worse than a wait.

---

## GROUP 5 — Honest wording and the Step 15 note (docs only)

Findings: the "verified live" wording, packaging, briefing.

### Pre-registered (written before the code)

**5a.** Every place that says Groq is "verified live" becomes: "live Groq transport
and one tool round trip verified by script (`tools/groq_live_check.py`); the
in-window experience with a real key is UNVERIFIED until the owner has done it by
hand". Briefing, report, verify guide, ROADMAP, PROGRESS. Add the owner's short
hand-check list to `docs/verify/ai-dock-in-editor.md`.

**5b.** Step 15 / future work: move the AI snapshot to
`%LOCALAPPDATA%\GridOrch\PowerCopilot\canvas`, with the sandbox accepting that one
extra path (or `CIRCUIT_ALLOWED_ROOT` set at first run), because the repo's
`circuits` folder is read-only under Program Files and the AI would be
permanently blind. Note the key sits in plain text at
`HKCU\...\GridOrch\PowerCopilot\apiKeys\groq` — acceptable for a prototype; later
Windows Credential Manager, which needs a new dependency and an owner decision.

**5c.** Correct the briefing's lock section and its "AI view" text to match the new
behaviour. Update CHECKLIST/PROGRESS with no pinned test counts.

**Pre-registered outcome:** no file still claims Groq is "verified live" without
the UNVERIFIED qualifier; no pinned test counts remain.

---

# ACTUAL vs PRE-REGISTERED

Everything below was run after the code, on this machine.

## The floor, before and after (RAN)

| Check | Before | After |
|---|---|---|
| `pytest` | 872 passed, 3 skipped | **910 passed, 3 skipped** (+38) |
| `--selfcheck` | 16 / 38 / 3466.0 kW / 112.4 kW / PASS | **unchanged** |
| `verify_hand_calc.py` | 0.960856 pu, match True | **unchanged** |
| smoke loop, windows x5 | exit {0: 5}, 0 fatals, 0 tracebacks | **unchanged** |
| `mcp_server` scan `opendssdirect\|PySide6\|print(\|0.95\|1.05` | 0 matches | **0 matches** |

## GROUP 1 — MET

| Pre-registered | Actual |
|---|---|
| 1a compare TEXT not a counter | Done. `_ai_snapshot_text`; `_ai_snapshot_stack_index` deleted. |
| 1b delete a stale snapshot at window open | Done. `discard_stale_snapshot()`; reported, never raises. |
| 1c atomic write, explicit utf-8, same bytes | Done. Temp file + `os.replace`, `newline=""`. |
| 1d (i)-(viii) all pass, each fails with the fix removed | Done. **16 tests.** |

**Test fails without fix: YES** — with the old undo-count check restored, **6
failed** (open a different `.dss`, open a different project, undo-then-edit, undo
back to the snapshot, redo, base-frequency change); with the old plain
`write_text`, the reader test reported **54 half-written snapshots**; with the
window-open deletion removed, the fresh-window test failed.

**Two things I got wrong, and corrected:**

1. **`os.replace` fails on Windows when a reader holds the file** — a real defect
   my first version introduced, found by the very test meant to prove it.
   `MoveFileEx` refuses to replace a file opened without share-delete, so the
   atomic write made the snapshot *fail* under exactly the concurrency it was
   meant to survive. Fixed with a bounded retry; the reason is in the code.
2. **`refresh_script` marked the view out of date BEFORE updating the panel**, so
   a text compare would have read the OLD panel. The mark now runs in a `finally`,
   after the panel holds its new text.

## GROUP 2 — MET

| Pre-registered | Actual |
|---|---|
| 2a red only when the engine really differs | Done. The dock signals a load/solve only when the loaded PATH changed; the window clears when what is loaded is the drawing's own snapshot. |
| 2b a dry run never leaves an element, or says it did | Done. The worker reloads the circuit it came from when `revert_verified` is False. |
| 2c the warning clears | Done. On Compile **and** on Solve; badge greying and the status line now share one flag. |
| 2d (a)-(e) pass; the wrongly-grey test fails when put back | Done. **9 tests.** |

**Test fails without fix: YES** — with the "load/solve always signals" behaviour
restored, **3 failed**; with the "red on every load" behaviour restored, **3
failed**; with the dry-run clean-up removed, the dock test failed naming
`Reactor.ovm_b1` as the leftover.

**The design decision, as promised.** Chosen: compare the session's loaded path
before and after the call, and — in the window — compare that path with the
snapshot path. No counter or flag was added to `CircuitSession`; `dss_path` is
already the one record of "what is loaded" (READ `core/session.py:181`). A path
comparison alone would have been wrong for a GUI-compiled circuit, which has no
path at all; the before/after form covers both shapes.
**Three things I got wrong, and corrected:**

1. **Two of my first tests passed for the wrong reason.** The turn never started,
   so "no red warning" was trivially true. `_ask` now asserts the worker started
   and the tool was really called.
2. **A leftover element is invisible in the session's element list** — that list
   is a load-time snapshot, so `refresh_snapshot()` is needed before it shows
   anything. The first dry-run test was measuring a stale list.
3. **An element-list comparison in `core/skills` was unprovable**, because the bus
   voltages already fail to match exactly on the one circuit that reaches the
   reactor strategy. Rather than ship a check no test could fail, it was removed
   and the fix moved to the dock, where the test fails without it.

## GROUP 3 — MET

| Pre-registered | Actual |
|---|---|
| 3a redact the key and any `gsk_`-shaped token, on every path | Done. `redact_secrets()`, applied where every user-facing error string is built. |
| 3b the leak test must be able to fail | Done. Bodies now contain the key AND a `gsk_` lookalike. |
| 3c a suite-wide rail; the real store is never opened | Done. **Measured: 1066 real accesses before, 0 after.** |
| 3d a program-wide network test that can fail | Done, plus a test that the block itself works. |

**Test fails without fix: YES** — with redaction removed, **4 failed** (400, 403,
500 and the redaction unit test); with the settings rail removed, the
"never opens the real store" test failed.

**The scope lesson, measured.** A **function-scoped** autouse fixture does not
run before a **module-scoped** one, and `tests/test_open_dss.py:bus13` is
module-scoped — so the first version still opened the real store 6 times per run.
Only a session-scoped rail reaches **0**. Both the failure and the fix are
recorded in `tests/conftest.py` so it is not repeated.

**One design note.** `from conftest import ...` is unreliable here:
`tests/designer/` has its own conftest, so the import resolved to whichever
pytest picked and failed on half the suite. The helpers are exposed as fixtures
instead.

## GROUP 4 — MET

| Pre-registered | Actual |
|---|---|
| 4a the lock is taken once around a whole tool call | Done. `execute_session_tool` holds it around the dispatch and releases before returning. |
| 4b refuse a wait-for-worker while holding the lock | Done. `EngineLockHeld`, raised before submitting. |
| 4c honest comments; `dss_guard` keeps gc; delete `__all_providers__` | Done. |
| 4d (i)-(iv) | Done. The atomicity test reproduces the review's exact measurement. |

**Test fails without fix: YES** — with the dispatcher's lock removed, the
atomicity test reported **"one AI job saw 2 different circuits"** with the
review's own bus lists; with the worker guard removed, the freeze test failed
after waiting out the shortened timeout.

**It never waits on the GUI thread or the designer worker while holding the
lock** — stated in `execute_session_tool`'s docstring and true by construction:
every tool only touches `CircuitSession`, which calls the DSS library directly on
the calling thread. The lock is released before `execute_session_tool` returns,
so every Qt signal the caller emits afterwards is outside it.

**The trade-off, as promised:** a long AI job on a huge circuit now holds the
lock for its whole duration and the GUI waits. That is the price of "one AI tool
call is atomic". A wrong answer is worse than a wait, but it is a real cost and
is written into `core/engine_lock.py`.

## GROUP 5 — MET

| Pre-registered | Actual |
|---|---|
| 5a every "verified live" claim corrected | Done in the briefing, ROADMAP, CHECKLIST, PROGRESS and the report's own summary. |
| the owner's hand-check list | Added as section 9 of `docs/verify/ai-dock-in-editor.md`, in the same four-part shape as the rest of the guide. |
| 5b Step 15 note: snapshot location and the key store | Done in the ROADMAP's step 15 and the guide's future-work table, with the measured `WinError 5`. |
| 5c briefing lock and AI-view text corrected; no pinned counts | Done. The guide's `872 passed` is now deliberately unpinned, with the reason stated. |

**Honest note.** The step-9 hand-check list has **not been walked** — it needs a
person and a real key, which is exactly why it did not exist before. The docs now
say so rather than claiming the work is done.

## Known trade-offs

1. **A long AI job blocks the GUI** for its whole duration. Deliberate; see above.
2. **The snapshot write retries for up to 2 s** if Windows refuses the rename
   because a reader holds the file. Invisible in practice; the reason is in the
   code because it looks like a pointless loop otherwise.
3. **The red warning is now quieter.** A genuine engine change still shows it,
   but a user who *wants* to know the AI loaded something sees only the Message
   Log line. That is the right trade — the loud version fired on ordinary
   questions — but it is a change in what gets said.
4. **The dry-run clean-up reloads the circuit from disk**, a full compile. Only on
   the dry-run-then-not-cleanly-reverted path, which is rare.

## Still unknown

* **A real Groq turn in the real window with a real key.** The hand-check list in
  the guide is written and un-walked. This is the single most important untested
  thing, and the docs now say so in every place that previously implied otherwise.
* **The six `Qt6Gui.dll+0xc0000005` crashes.** Still unknown. The AI work neither
  fixes nor is shown to worsen them; 21 scripted close-while-a-turn-is-busy
  cycles and the smoke loop were clean.
* **Whether the registry writes the tests used to make were harmful.** The code
  path was confirmed to fire; on this machine it wrote nothing, because the new
  store is already populated. The registry was not touched to force it.
**One thing I got wrong, and corrected.** The atomicity test first started the
competing thread *before* the AI job. It then failed — but it was measuring a
startup race, not the thing under test, and would have passed for the wrong
reason. The competing thread is now started inside the first measurement, which
is what "can the circuit change DURING one job" actually means.

**A real defect my own edit introduced, caught by the suite:** the designer engine
imports the `engine_lock` **module**, so `with engine_lock():` raised
`TypeError: 'module' object is not callable`. Fixed to `engine_lock.engine_lock()`;
the hang it caused is why three engine-lock tests failed on the first run.

---
`http.client.HTTPConnection.connect` and `requests` (if installed) all raise.
Build the editor window with the dock, idle 5 s, assert the block was never hit.
It must be shown to fail when a deliberate network call is added.

**Pre-registered outcome:** no key text anywhere in the checks; the real store is
untouched for the whole suite; the network test can fail.

---
---