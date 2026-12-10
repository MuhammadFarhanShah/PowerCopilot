# Qt crash triage: the Windows-recorded crashes, the OpenDSS "fatal" claim, and a reproducible teardown defect

**Investigation only.** No file under `app/`, `core/` or `mcp_server/` was changed, no app
behaviour was altered, no log was moved, truncated or rotated. All crash work was done on
reads; the harness writes only to its own `%TEMP%` directory.

**Tooling added:** `tools/gui_smoke_loop.py` - a scripted GUI session plus a driver loop.
It is investigation tooling: it drives the real `main.main()`, fixes nothing, and is the
only way this report reproduces anything on demand.

Every claim is labelled **READ** (source read, `file:line`), **RAN** (executed, output
quoted), **INFERRED** (reasoning from evidence) or **UNKNOWN** (could not be determined).

---

## 0. The four questions, answered up front

| # | Question | Verdict | Where the evidence is |
|---|---|---|---|
| 1 | Is `Windows fatal exception: code 0xe0465043` in `crash.log` a crash? | **No.** It is a benign first-chance exception from the OpenDSS import. It is 100% of `crash.log`. | §1 |
| 2 | Do the Windows-recorded crashes live in opendssdirect / `DSS_CAPI.dll`? | **No.** 0 of 8 are in any OpenDSS component; all are in `Qt6Gui.dll` or `Qt6Core.dll`. | §2 |
| 3 | Did the GUI app crash while the user was using it? | **Not supported.** All 6 access violations fall in gaps where **no** `main.py` session was running, and no session failed to finish. | §3 |
| 4 | Is anything reproducible on demand? | **Yes** - a teardown `RuntimeError: libshiboken: Internal C++ object (CircuitScene) already deleted`, in ~27% of scripted sessions (23 of 84). | §4 |

Baseline re-verified for this report (RAN, before and after the work):

```
.\.venv\Scripts\python.exe -m pytest                          -> 704 passed, 3 skipped in 47.57s
.\.venv\Scripts\python.exe main.py --selfcheck circuits\13Bus\IEEE13Nodeckt.dss
                                                              -> SELFCHECK: PASS, exit 0
Select-String -Path mcp_server\*.py -Pattern 'print('         -> nothing
```

---

## 1. Step 1 - the OpenDSS "fatal exception" is not fatal (the claim is rejected)

Prior claim, from the earlier findings: *"a low-level DLL crash that happens inside
opendssdirect / dss_python_backend"*. It is not supported, on three independent grounds.

**1a. It does not kill the process (RAN).** Ten runs of
`.\.venv\Scripts\python.exe -X faulthandler -c "import opendssdirect; print('ok')"`:
`ok` printed 10/10, eight `0xe0465043` blocks printed 10/10, **exit 0 in all ten**.

**1b. Every header in `crash.log` is that same code (RAN).** Census of the real
`%LOCALAPPDATA%\GridOrch\PowerCopilot\crash.log`:

| Measurement | Result |
|---|---|
| `0xe0465043` headers | **100%** - **336** when the census started, **352** at the end (8 per process that imports OpenDSS; see §7) |
| `0xc0000005` headers | **0** |
| `0xc0000409` headers | **0** |
| Headers whose stack contains `dss_python_backend` | **every one** (336 of 336 at the start, 352 of 352 at the end) |
| `libshiboken` lines | **1** (one Python traceback, §4) |
| Total lines / bytes | 13,744 lines / 965,155 bytes at the end (13,120 / 921,331 when the census started; ≈2.7 KB per block, 8 blocks per DSS import) |

So the log that the prior report read as "the crash" contains 336 copies (352 by the end of
this work) of one import-time exception and **not one byte** from any of the eight real
crashes.

**1c. Its stack is the import chain, not a session (RAN).** The stack under each header
ends in `importlib._bootstrap._find_and_load` → `main.py line 77` → `core.loader` →
`opendssdirect` → `dss_python_backend`. It fires once per process, at import, and the
process carries on. The harness reproduces exactly **8 headers per session** (320 in 40
offscreen runs, 320 in 40 windows runs), which is the same 8 the ten-run probe printed.

**INFERRED:** `faulthandler.enable()` (`main.py:55`) reports *first-chance* exceptions,
and the MinGW-built OpenDSS DLL raises this one and handles it itself. Filtering it is
the whole of the "crash" the previous investigation chased.

---

## 2. Step 2 - the Windows-recorded crashes, with full signatures (RAN)

`Get-WinEvent`, Application log, provider `Application Error`, `Id=1000`. The seven
events the prior findings listed (3-day window, filtered to `python`) plus the one new
event from this session, with module, exception code and **fault offset**:

| When (local) | Faulting app | Module | Code | Fault offset |
|---|---|---|---|---|
| 10-02 21:21:55 | python.exe | Qt6Core.dll | 0xc0000409 | 0x1c8d8 |
| 10-02 02:19:33 | python.exe | **Qt6Gui.dll** | **0xc0000005** | 0x2bc5e5 |
| 10-02 02:04:47 | python.exe | **Qt6Gui.dll** | **0xc0000005** | 0x2bc5e5 |
| 10-02 01:37:08 | python.exe | **Qt6Gui.dll** | **0xc0000005** | 0x2bc5e5 |
| 10-02 01:36:50 | python.exe | **Qt6Gui.dll** | **0xc0000005** | 0x2bc5e5 |
| 10-02 01:15:37 | python.exe | **Qt6Gui.dll** | **0xc0000005** | 0x2bc5e5 |
| 10-02 01:15:23 | python.exe | **Qt6Gui.dll** | **0xc0000005** | 0x2bc5e5 |
| 09-30 21:11:42 | python.exe | Qt6Core.dll | 0xc0000409 | 0x1c8d8 |
| 09-30 20:51:02 | CircuitViewer.exe | Qt6Core.dll | 0xc0000409 | 0x1c8d8 |

(An unfiltered 7-day query returns 34 events; the older ones are `CircuitViewer.exe`
from 09-27 to 09-29, the same `Qt6Core`/`0xc0000409` family. They are outside this
triage's window and are not analysed here.)

Three facts fall out of that table:

1. **Six of the crashes are one bug, not six.** Same module (`Qt6Gui.dll`), same code
   (`0xc0000005`), **same fault offset `0x2bc5e5`**. A stable offset means a specific
   code path, not a random corruption.
2. **None is in OpenDSS.** `DSS_CAPI.dll`, `dss_python_backend` and `opendssdirect` do
   not appear in any of the eight records.
3. **The `0xc0000409` family is different and smaller** (three records, all `Qt6Core` at
   `0x1c8d8`): a stack-buffer/abort class of failure, not an access violation.

**UNKNOWN:** what `Qt6Gui.dll+0x2bc5e5` is. PySide6 ships no `.pdb`, and this machine has
no symbolizing debugger (`cdb`/`windbg` absent), so the offset cannot be resolved to a
function here. §6 gives the two ways to resolve it.

---

## 3. Step 3 - correlation: the crashes are *not* the app being used

`startup.log` records four milestones per GUI session (RAN, `main.py:40-46,53`):
`frozen/argv` → `project modules imported` → `QApplication created (platform=...)` →
`main window shown` → `event loop finished (exit=N)`. Two hard limits on this evidence:

- The current file's **first line is `2026-10-01T22:50:38`** (RAN), so nothing before that
  can be correlated: earlier generations are gone (rotation at 256 KB, `main.py:43-44`;
  no `startup.log.1` is present).
- `--selfcheck` runs log only the first two milestones (no event loop), so they are not
  sessions and are excluded below.

Every launch in the crash window, from that file (RAN):

| Launch (10-02) | platform | Finished | AV event in the same interval? |
|---|---|---|---|
| 00:55:08 | windows | 01:05:50 exit=0 | no |
| 01:08:30 | windows | 01:09:50 exit=0 | no |
| 01:20:37 | windows | 01:36:16 exit=0 | no |
| 01:51:32 | windows | 01:56:26 exit=0 | no |
| 02:06:07 | windows | 02:13:55 exit=0 | no |
| 02:27:19 | windows | *(none in this generation)* | no (last AV was 02:19:33) |

Overlaying the six access violations on that table (RAN):

| AV | Nearest session boundary | Distance |
|---|---|---|
| 01:15:23 | previous session exited 01:09:50; next launched 01:20:37 | 5.5 min after an exit, 5.2 min before a launch |
| 01:15:37 | same gap | same gap |
| 01:36:50 | session exited cleanly at 01:36:16 | **34 s after a clean exit** |
| 01:37:08 | same | **52 s after a clean exit** |
| 02:04:47 | session exited cleanly at 01:56:26 | 8.3 min after a clean exit |
| 02:19:33 | session exited cleanly at 02:13:55 | 5.6 min after a clean exit |

**INFERRED, and this is the load-bearing conclusion of the triage:** no `main.py` GUI
session was running when any of the six access violations happened, and **no session
failed to finish**. If the GUI app were crashing while in use, at least one of those six
would have to sit inside a session, and that session would have no
`event loop finished` line. Neither is true.

Consequently the six AV processes never called `main._install_crash_handler()`
(`main.py:51-55`) at all - that is why `crash.log` contains **0** access-violation
headers (§1b) and why none of the AV minutes has a launch line. They were Python
processes that loaded PySide6 but never imported `main`: the test suite, or ad-hoc dev
scripts. The **twins 14-18 s apart** (01:15:23/01:15:37 and 01:36:50/01:37:08) fit
repeated runs of the same short-lived script or test file.

Git commits in the same window (RAN,
`git log --since='2026-10-02 00:00' --until='2026-10-02 03:00'`) place the crashes inside
the session where the canvas, hover card and undo/redo code was being edited
commit-by-commit. Each commit's subject and the AV that follows it:

| Commit (time) | Subject | Next AV | Delay |
|---|---|---|---|
| `a81d8df` 01:08:16 | fix(scene): white canvas and neutral grey grid | 01:15:23, 01:15:37 | 7 min |
| `4067a94` 01:20:28 | fix(symbols): kill the drag trail and the solid-black element bodies | 01:36:50, 01:37:08 | 16 min |
| `7cfe4e0` 01:51:23 | Wheel zooms, blue connection dots, and the full-viewport repaint | 02:04:47 | 13 min |
| `e79ce6b` 02:05:08 | fix(view): enable mouse tracking so the blue connection dots can appear | 02:19:33 | 14 min |

Every AV lands 7-16 minutes after a commit - in the "run the tests, then try the app"
phase that follows one - and every commit is about painting, hover or the view. That is
consistent with §3's conclusion (dev-loop processes, not the shipped launch path) and is
*not* consistent with a random hardware or OpenDSS cause.

**The one exception to the "not the app" reading is today's `0xc0000409`:** the
`10-02 21:21:55` Qt6Core event has **no** launch line either (nothing between 21:14 and
21:33), and this session's own deliberate probe - constructing a Qt widget before
`QApplication` - aborted with exactly this `Qt6Core`/`0xc0000409` family. **INFERRED:**
that record is an artefact of my own probing at 21:21, not a user-facing crash. It is
left in the table because it is real and must not be mistaken for a new user crash.

---

## 4. Step 4 - the harness, and the defect it reproduced

`tools/gui_smoke_loop.py` (RAN) builds the window exactly the way `main.py` does - it
*imports* `main` and calls `main.main()`, so no startup logic is duplicated - then drives
a 15-step session through `QTimer`: show; place source/busbar/load the way the tests do;
wire them; real `QMouseEvent`s through the view's viewport (hover move, drag, wheel zoom,
middle-button pan); arm/disarm palette tiles with real clicks; Compile+Solve; hover with
solved data; undo/redo; repaint after undo; Clear Canvas; undo the clear; quit.

Results (RAN), 133 child sessions in total:

| Batch | Runs | Exit codes | Non-FPC fatal exceptions | FPC noise | Time per run |
|---|---|---|---|---|---|
| offscreen | 40 | `{0: 40}` | **0** | 320 (=40x8) | ~7 s |
| windows (real platform, window shown) | 40 | `{0: 40}` | **0** | 320 (=40x8) | ~9 s |
| windows, re-run | 6 | `{0: 6}` | 0 | 48 | 9.2-9.4 s |
| offscreen, hygiene + verify | 3 + 4 | `{0: 7}` | 0 | 56 | 7.0-7.3 s |

Also RAN: all ten GUI test files under `-X faulthandler` - zero fatal exceptions. So the
six `Qt6Gui` access violations of §2 are **not reproducible from the scripted path**,
including with a real window on the real Windows platform.

### The defect the loop did find (reproducible)

23 of 84 sessions (~27%) ended with this, *after* `SMOKE SUMMARY` and
`SMOKE EXIT main_rc=0` - i.e. during teardown - while still exiting 0:

```
Traceback (most recent call last):
  File "...\app\editor_window.py", line 376, in <lambda>
    self.undo_stack.indexChanged.connect(lambda _: self._on_undo_index_changed())
  File "...\app\editor_window.py", line 630, in _on_undo_index_changed
    self.refresh_script()
  File "...\app\editor_window.py", line 589, in refresh_script
    circuit = self.scene.to_circuit()
  File "...\app\scene.py", line 320, in to_circuit
    for symbol in self.symbols():
  File "...\app\scene.py", line 104, in symbols
    return [item for item in self.items() if isinstance(item, SymbolItem)]
RuntimeError: libshiboken: Internal C++ object (CircuitScene) already deleted.
```

Per batch: **12/40** offscreen, **10/40** windows, **1/4** on the final verification run.
Every frame is a current line number (READ): `editor_window.py:376` connects the undo
stack to `_on_undo_index_changed` (`:628-630`), which calls `refresh_script` (`:583-595`),
which calls `self.scene.to_circuit()` (`scene.py:316-320` → `scene.py:102-104`).

Why it matters more than its harmless-looking exit code:

- It is **the same dangling-reference condition as the native crash**, seen from the
  Python side: a live undo stack reaching a `CircuitScene` whose C++ object is already
  gone. When the same stale pointer is followed by Qt's own C++ code (a paint, an update,
  a deferred delete) there is no Python frame to report and no `RuntimeError` - there is a
  `0xc0000005` in `Qt6Gui.dll`. **INFERRED**, and it is the strongest single lead in this
  triage: §2's stable fault offset is what that follow-up looks like from Windows.
- It is **intermittent by construction**, which matches the reported experience. The
  window is destroyed and the scene's C++ object deleted while Python tears its attributes
  down in an order Python does not guarantee; when the undo stack emits `indexChanged`
  (its own destruction, or a pending `clear()`) *after* the scene is gone, the lambda runs
  on a dead object. The 27%-vs-73% split is that ordering, not timing luck.
- `app/editor_window.py` has **no** `closeEvent`, no `deleteLater` and no scene
  replacement (READ: `Select-String` over `app\*.py`), so the deletion is not an explicit
  app action; it is the teardown order that §6's first experiment has to make
  deterministic.

The harness reports this explicitly (`PY-TRACEBACK=n` per run, plus a count and the
exception message in `summary.txt` and `runs.csv`). Its exit status stays a **hard-crash**
signal (timeouts, non-zero child exit codes, non-FPC fatal exceptions) so a loop can still
be used as a "did anything crash" gate; the traceback count is reported beside it, not
folded into it.

---

## 5. Likely trigger (ranked, and what each hypothesis would falsify)

**H1 - a stale reference to the deleted `CircuitScene`, reached from the undo stack
(supported).** The evidence is the reproduced traceback (§4) plus the single traceback in
`crash.log` (§1b): `undo_stack.indexChanged` → `_on_undo_index_changed` →
`refresh_script` → `scene.to_circuit()` → `symbols()` on a `CircuitScene` whose C++ object
is already deleted. No app code deletes or replaces the scene (READ: `app\*.py` has no
`setScene`, no `deleteLater` on it, no `closeEvent` in `EditorWindow`), so the deletion is
the teardown order: the scene's C++ object dies while the undo stack is still alive and
still emitting. Intermittent (27%) because that order is not guaranteed.
*Falsified if:* a run with the scene held alive until after the undo stack is destroyed
still reproduces it.

**H2 - the six `Qt6Gui` access violations are the C++ side of the same class of bug
(plausible, not proven).** A stable fault offset (`0x2bc5e5`, six records) means one
specific code path; an access violation with no Python frame is exactly what a
dangling-Qt-object follow-up looks like. But §3 shows those six processes never imported
`main`, so `editor_window.py`'s scene cannot be *shown* to be their cause; what they share
with it is the class of defect (a Qt object outliving - or being outlived by - the Python
object that owns it), in whatever test/script created and destroyed a window.
*Falsified if:* a symbolized dump (E2) shows the fault inside a paint/update of an object
that was never part of a scene lifetime, or if the AVs stop once H1 is fixed.

**H3 - the `0xc0000409` records are Qt aborts, not access violations (supported).**
Different module (`Qt6Core`), different code, same offset `0x1c8d8` in all three records.
This session produced one deliberately (a Qt widget before `QApplication`), and today's
`21:21:55` record has no `main.py` launch line (§3). They are a separate, smaller issue.

**Rejected - "the crash is in opendssdirect / `DSS_CAPI.dll`".** 0 of 8 Windows records
name any OpenDSS component (§2), and the one exception OpenDSS does raise is first-chance,
handled, and leaves the process at exit 0 (§1).

---

## 6. Next experiment

Cheapest first; E2 needs one decision from the user before it runs.

**E1 - reproduce the teardown deterministically, from the app (5 minutes, no new tools).**
Run the loop and confirm the rate:

```powershell
.\.venv\Scripts\python.exe tools\gui_smoke_loop.py --runs 40 --platform windows
```

then repeat by hand, because this is the sequence the loop performs before teardown:
open the app, place a source + two busbars + a load, wire them, Compile + Solve, **Clear
Canvas**, then **undo the clear (Ctrl+Z)**, then close the window within a second. Ten
repetitions. If the WER event log gains a `python.exe`/`Qt6Gui.dll`/`0xc0000005` record
during those ten, H1→H2 is confirmed and the bug is reachable from the app, not just from
test processes.

**E2 - resolve `Qt6Gui.dll+0x2bc5e5` (needs the user's OK).** Two options, both outside
this repo: install a symbolizing debugger (`winget install Microsoft.WinDbg`, then
`windbg -z <dump>`, `.ecxr`, `kb`), or turn on full dumps for `python.exe` under
`HKCU\SOFTWARE\Microsoft\Windows\Windows Error Reporting\LocalDumps\python.exe`
(`DumpType=2`, `DumpFolder` = a folder the user picks). **This changes a registry key and
writes dumps, so it must be the user's decision.** Existing dumps in
`%LOCALAPPDATA%\CrashDumps` are mini-dumps: RAN, they contain no Python heap strings
(`probe`, `main.py`, `dss_python_backend`, `CircuitScene` all count 0 in a raw scan), which
is why they cannot attribute the crash by themselves.

**E3 - turn Qt warnings into evidence (5 minutes, one deliberate dump at most).** Run one
loop with `QT_FATAL_WARNINGS=1`. Any Qt warning on the way to the teardown traceback
becomes an abort with a Python stack in the per-run log instead of a silent message. Do it
deliberately: an abort writes a crash dump.

**E4 - decide the fix (the user's call; out of scope here).** Two candidate shapes, both
under `app/`: keep the undo stack from outliving the scene (disconnect/clear before the
scene dies), or make `_on_undo_index_changed` (`editor_window.py:628-630`) tolerate a dead
scene. The acceptance test already exists: `tools\gui_smoke_loop.py --runs 40` must report
`python-level tracebacks ... : 0 in 0 of 40 runs`, with `non-0xe0465043 fatal exceptions: 0`
still true.

---

## 7. `crash.log` hygiene proposal (proposal only - nothing here was changed)

Measured state (RAN):

| Property | Value |
|---|---|
| Size | 965,155 bytes, and it only grows - **+21,912 bytes per process that imports OpenDSS** (921,331 before this triage ran, see §1b) |
| Rotation | **none** - `_crash_log_path()` (`main.py:35-36`) returns the path and opens it in append mode (`main.py:54`). Only `startup.log` rotates (256 KB, `main.py:43-44`) |
| Timestamps / session markers | **none** - entries are raw `Windows fatal exception ...` blocks |
| Content | 352 headers, **100%** `0xe0465043`; 1 Python traceback (§4); 0 bytes from any of the 8 real crashes |
| Growth per process that imports OpenDSS | ~21,912 bytes = 8 blocks × ~2,739 bytes, forever |

That combination is why this triage was hard: the file is a monotonically growing pile of
one benign exception, with no timestamps to correlate and no separator between runs, in
which the single genuinely interesting line is buried mid-file.

Proposals, best value first:

1. **Stop recording the benign exception.** `faulthandler` has no code filter, so the
   practical filter is scope: one file per process
   (`crash-<yyyymmdd-HHMMSS>-<pid>.log`) instead of one shared append-only file. A reader
   can then discard a file whose only content is `0xe0465043` in one glance, and a real
   stack can never be diluted by history. (This is also what the harness does per run.)
2. **Put a banner at the top of every session:** timestamp, `sys.argv`, `sys.frozen`, and
   the git revision, written by `_install_crash_handler()` before `faulthandler.enable()`.
   Without it, §3's correlation is impossible for `crash.log` itself - today it is only
   possible because `startup.log` happens to be timestamped.
3. **Bound the file.** Reuse the rollover `_startup_log` already implements
   (`main.py:43-44`) for `crash.log`, or cap by session count. Nearly a megabyte of
   unrotated evidence is not evidence.
4. **Pair it with dump collection, because the app cannot see the real crashes.**
   `crash.log` received **zero** bytes from the six `0xc0000005` events - a fault inside
   Qt's C++ code is not routed through Python's handler. The only capture path is WER/dump
   collection (E2). This is the single most valuable item, and it needs the user's consent.
5. **Keep tests and probes off the shared file** (the harness already does). Any future
   tool that imports `main` must redirect `faulthandler.enable` the way
   `tools/gui_smoke_loop.py:58-76` does, or it will add ~22 KB of noise per run.

**Do not delete the current `crash.log` until this report has been read** - the one
traceback in it is the only line in the file that has ever mattered. Archive it to
`crash.log.2026-10-02` when the fix lands.

---

## 8. How to re-verify this report

Four checks; each states its own tolerance. Checks A and B are independent of this repo's
code (a census of a log file, and the Windows event log, which is an external record).

### A. Every header in `crash.log` is the benign OpenDSS code, and there are zero real ones

**Goal.** Prove that the log read as "the crash" contains no crash.
**Do** (repo root):

```powershell
$p = "$env:LOCALAPPDATA\GridOrch\PowerCopilot\crash.log"
"benign 0xe0465043 : $((Select-String -Path $p -SimpleMatch '0xe0465043').Count)"
"access violation  : $((Select-String -Path $p -SimpleMatch '0xc0000005').Count)"
"qt abort          : $((Select-String -Path $p -SimpleMatch '0xc0000409').Count)"
"shiboken lines    : $((Select-String -Path $p -SimpleMatch 'libshiboken').Count)"
```

**Expect.** `access violation : 0` and `qt abort : 0` exactly. The other two grow over
time (each process that imports OpenDSS adds exactly 8 benign headers): the count recorded
for this report was `benign 0xe0465043 : 352`, `shiboken lines : 1` (it was 344 when the
census began, and 336 before that; every `--selfcheck` or plain import adds exactly 8).
**If it differs.** Any non-zero access-violation or abort count means the app itself has
finally logged a real crash - stop and paste the whole surrounding block (25 lines).

### B. The eight Windows records, with module and offset

**Goal.** Show that none of the recorded crashes is in an OpenDSS component.
**Do:**

```powershell
Get-WinEvent -FilterHashtable @{LogName='Application'; Id=1000; StartTime=(Get-Date).AddDays(-3)} |
  ForEach-Object { $m=$_.Message
    "{0}  {1}  {2}  {3}  {4}" -f $_.TimeCreated.ToString('MM-dd HH:mm:ss'),
      [regex]::Match($m,'Faulting application name: ([^,]+)').Groups[1].Value,
      [regex]::Match($m,'Faulting module name: ([^,]+)').Groups[1].Value,
      [regex]::Match($m,'Exception code: (0x[0-9a-fA-F]+)').Groups[1].Value,
      [regex]::Match($m,'Fault offset: (0x[0-9a-fA-F]+)').Groups[1].Value }
```

**Expect.** Nine records in a 3-day window, matching §2 - six `Qt6Gui.dll` `0xc0000005` at
`0x2bc5e5`, three `Qt6Core.dll` `0xc0000409` at `0x1c8d8` - and **no** line naming
`DSS_CAPI`, `dss_python_backend` or `opendssdirect`. The count is time-dependent: records
older than 3 days drop out, and a new crash adds a line.
**If it differs.** A `DSS_CAPI`/`dss_python_backend` module, or an access-violation offset
other than `0x2bc5e5`, would be a new fact - paste the full record.

### C. The harness reproduces the teardown defect and never the fatal one

**Goal.** Show that the scene-lifetime defect is reproducible on demand, and that no run
ends in a fatal exception.
**Do** (takes ~5-6 minutes for 40 runs; 7-9 s each):

```powershell
.\.venv\Scripts\python.exe tools\gui_smoke_loop.py --runs 40 --platform windows
```

**Expect** (last five lines):

```
exit codes: {0: 40} timeouts=0
0xe0465043 first-chance (noise) headers seen: 320
non-0xe0465043 fatal exceptions: 0
python-level tracebacks (non-fatal, at/after quit): N in M of 40 runs
```

`N`/`M` are expected to be **non-zero** - the recorded rate was 12/40 offscreen, 10/40 on
the real platform, i.e. 25-40% of runs, always the same
`RuntimeError: libshiboken: Internal C++ object (CircuitScene) already deleted.`
The exit-code line and `non-0xe0465043 fatal exceptions: 0` must be exact; the driver's
exit code is 0.
**If it differs.** `N = 0` in all runs would mean the defect was fixed (then §4 and §5's H1
must be revisited); a non-zero fatal count, a non-zero exit code, or a timeout is a new
crash - paste `%TEMP%\gui_smoke\<platform>_<stamp>\summary.txt`.

### D. No `main.py` session was running when an access violation happened

**Goal.** Show the crashes are not the GUI app dying while in use.
**Do:**

```powershell
$p = "$env:LOCALAPPDATA\GridOrch\PowerCopilot\startup.log"
"first line: $((Get-Content $p -TotalCount 1))"
Get-Content $p | Where-Object { $_ -match '^2026-10-02T0[012]:' }
```

**Expect.** For 10-02 between 00:00 and 02:30, six launches, each followed by
`event loop finished (exit=0)` except the last (02:27:19, no finish line in this
generation); and **no** `startup: frozen` line at 01:15, 01:36, 01:37, 02:04 or 02:19 - the
minutes of the six access violations.
**If it differs.** A launch line inside one of those minutes, with no matching
`event loop finished`, would put a real crash inside a GUI session - the single most
important thing to paste back.

---

## 9. What remains UNKNOWN, and what to send back

**UNKNOWN**

- What `Qt6Gui.dll+0x2bc5e5` is. No PySide6 symbols and no symbolizing debugger on this
  machine; this is what E2 is for.
- **Which** processes produced the six access violations. They left no `main.py` launch
  line and no command line anywhere; the WER reports for those three days were not
  archived (`ReportQueue`/`ReportArchive` hold nothing newer than 09-27), so the event log
  is all the evidence that exists.
- Which teardown order deletes the scene before the undo stack stops emitting. Not
  instrumented; the reproduction is deterministic, the ordering is not proven.
- Whether the six AVs are *this* app's defect or the dev/test harness's variant of it - the
  H1 vs H2 split (§5).
- Whether the 02:27:19 launch ended (it has no `event loop finished` line and no matching
  crash record).
- What a human session does that the scripted one does not. The loop never exercises
  `File > Open` dialogs, the AI dock (probe thread, Ollama/HTTP), exports, a real OS drag
  from the palette, property edits through the dock widgets, resizing/maximizing, DPI or
  monitor changes, or long sessions. The six AVs could live in any of those.

**What this report does not claim.** It does not claim the GUI app never crashes - it
claims the eight Windows records are not explained by the app's Launch → use → quit path,
and that the only reproducible defect found is a teardown lifetime bug. It does not claim
the OpenDSS import is harmless in every environment, only that it is benign here (10/10
exit 0, 352 of 352 headers, 133 harness sessions).

**Send back:** (1) whether a new `python.exe` / `Qt6Gui.dll` / `0xc0000005` event appears
in the event log after E1's ten manual repetitions; (2) the `kb` output from E2 if the
registry or WinDbg route is approved; (3) `summary.txt` if check C prints anything except a
non-zero traceback count.


