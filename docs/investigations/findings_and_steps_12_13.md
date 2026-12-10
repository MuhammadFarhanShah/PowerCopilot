# Findings: crash evidence, code review, and steps 12-13

Every claim is labelled **READ** (source read, file:line given), **RAN** (I executed it
and quote the output) or **INFERRED** (reasoning from evidence, not directly observed).
**UNKNOWN** means I could not determine it. Nothing here is asserted without one of
those labels. No logs were truncated, moved or rotated; all crash work was done on
COPIES in `%TEMP%`.

Baseline that must not regress (RAN, before any change):

```
pytest                                    -> 704 passed, 3 skipped
main.py --selfcheck circuits\13Bus\...dss  -> Buses 16, Elements 38, 3466.0 kW, 112.4 kW, PASS
tools\verify_hand_calc.py                 -> 0.960856 pu, match True
```

---

# PART 1 - CRASH EVIDENCE

**No code was changed in Part 1.**

## 1.0 Environment and confound

RAN:

| Item | Value |
|---|---|
| Python | 3.14.6 |
| venv home (`pyvenv.cfg` READ) | `C:\Users\mfarh\AppData\Local\Python\pythoncore-3.14-64` |
| opendssdirect.py | 0.9.4 |
| dss_python_backend | `...\.venv\Lib\site-packages\dss_python_backend` |
| PySide6 / pytest / numpy / pydantic | 6.11.2 / 9.1.1 / 2.5.3 / 2.13.5 |

**CONFOUND (RAN):** two `python.exe` processes, PID **512** and **14272**, both started
2026-10-02 14:59:33, were already running before any experiment - one from the venv,
one from base Python. They were NOT killed. Their existence cannot be excluded as a
contributor to the intermittent symptom. Every process I started myself (18644, 8420,
22164) was stopped and only those.

Logs were copied, not moved:
`%LOCALAPPDATA%\GridOrch\PowerCopilot\crash.log` (877,507 bytes) and `startup.log`
(8,604 bytes) -> `%TEMP%\crash_copy.log`, `%TEMP%\startup_copy.log`.

## 1.1 Experiment A - is "fatal" actually fatal?

RAN, 10 runs of
`.\.venv\Scripts\python.exe -X faulthandler -c "import opendssdirect; print('ok')" 2>&1`:

| run | exit | printed `ok` | printed `0xe0465043` |
|---|---|---|---|
| 1-10 | **0** (all ten) | **yes** (all ten) | **yes** (all ten), 8 lines each |

**This is decisive and it inverts the working hypothesis.** In ten of ten runs the
process printed `ok` - the import succeeded - printed eight `Windows fatal exception:
code 0xe0465043` lines, and **exited 0**.

## 1.2 Experiment B - Windows Error Reporting records

RAN (`Get-WinEvent`, Application log, `Application Error` provider, last 3 days,
filtered to `python`): **7 events exist.** All 7 verbatim key lines:

| TimeCreated | Faulting module | Path | Exception |
|---|---|---|---|
| 10/02 02:19:33 | Qt6Gui.dll 6.11.2.0 | `.venv\Lib\site-packages\PySide6\Qt6Gui.dll` | **0xc0000005** |
| 10/02 02:04:47 | Qt6Gui.dll 6.11.2.0 | same | 0xc0000005 |
| 10/02 01:37:08 | Qt6Gui.dll 6.11.2.0 | same | 0xc0000005 |
| 10/02 01:36:50 | Qt6Gui.dll 6.11.2.0 | same | 0xc0000005 |
| 10/02 01:15:37 | Qt6Gui.dll 6.11.2.0 | same | 0xc0000005 |
| 10/02 01:15:23 | Qt6Gui.dll 6.11.2.0 | same | 0xc0000005 |
| 09/30 21:11:42 | Qt6Core.dll 6.11.2.0 | same | **0xc0000409** |

**This contradicts the prior diagnosis.** Not one of the seven real, Windows-recorded
crashes is in `dss_python_backend`, `DSS_CAPI.dll` or any opendssdirect component. Six
of seven are access violations (**0xc0000005**) in **Qt6Gui.dll** at a *stable fault
offset 0x2bc5e5*; one is a stack-buffer overrun (0xc0000409) in Qt6Core.dll.

The prior report - "a low-level DLL crash that happens inside opendssdirect /
dss_python_backend" - is **not supported by the Windows event log**.

## 1.3 Experiment C - exit-code distribution, 30 runs each

RAN, stderr discarded, grouped:

| Variant | exit 0 | other |
|---|---|---|
| `import opendssdirect` | **30** | 0 |
| `import opendssdirect, os; os._exit(0)` | **30** | 0 |

`os._exit` skips interpreter finalisation. Both clean, so **no teardown fault was
observable**, and the `-1` I saw in an earlier session **did not reproduce in 60 runs**.

## 1.4 Experiment D - concurrency

RAN. Started one hidden python importing opendssdirect and sleeping 600 s: launcher
PID 18644 spawned children **8420** and **22164**. Child 22164 (40 modules) is the real
process; 8420 has 22 modules and is not the one holding the engine.

Loaded from the venv (RAN, `.Modules`):

```
.venv\Lib\site-packages\dss_python_backend\_dss_capi.pyd
.venv\Lib\site-packages\dss_python_backend\DSS_CAPI.dll
.venv\Lib\site-packages\dss_python_backend\libklusolvex.dll
.venv\Lib\site-packages\dss_python_backend\libwinpthread-1.dll
.venv\Lib\site-packages\_cffi_backend.cp314-win_amd64.pyd
.venv\Lib\site-packages\numpy\... (incl. OpenBLAS, msvcp140)
```

INFERRED: opendssdirect 0.9.4 binds the DSS C-API through **CFFI** (`_cffi_backend`)
into a MinGW-built `DSS_CAPI.dll` that carries its own `libwinpthread`. Every
OpenDSS symbol therefore crosses CPython -> CFFI -> a 32 MB MinGW DLL.

Then, with 22164 still alive, the plain-import loop ran: **30/30 exit 0.**
Concurrency is **rejected** as a cause.

Stopped afterwards: 18644, 8420, 22164 - **only** those. 512 and 14272 untouched.

## 1.5 Experiment E - bypassing the venv launcher

RAN, 30 runs of the base interpreter
`C:\Users\mfarh\AppData\Local\Python\pythoncore-3.14-64\python.exe` with
`.venv\Lib\site-packages` inserted on `sys.path`: **30/30 exit 0.** No difference from
the venv launcher. Rejected as a cause.

## 1.6 crash.log vs startup.log

**Formats (READ).** crash.log entries begin `Windows fatal exception: code 0xe0465043`
followed by `Current thread ... (most recent call first):` and an indented traceback.
startup.log is one line per milestone with an ISO timestamp.

**(a) crash entries: 320.**
**(b) distinct traceback signatures: 1.** All 320 have the same first traceback frame,
`<frozen importlib._bootstrap>:491` (`_call_with_frames_removed`) - the generic import
frame, expected because `opendssdirect` is imported at module scope in
`core/loader.py:13`, reached from `main.py:77` (READ). There are 19 distinct
`File "..."` frames across the whole file, but **one** signature per entry.

**(c) and (d) are UNKNOWN - the log format cannot answer them.** crash.log contains
**0 ISO-timestamp lines** (RAN), so a crash entry cannot be tied to a launch in
startup.log. What startup.log *can* say on its own (RAN, 136 lines):

| Milestone | Count |
|---|---|
| `startup: frozen=...` (launch attempts) | **40** |
| `startup: project modules imported` | **40** |
| `startup: QApplication created` | **20** |
| `startup: main window shown` | **20** |
| `startup: event loop finished` | **16** |

INFERRED from those counts, reading `main.py` (READ): `project modules imported` is
logged at `main.py:88`, *after* the `opendssdirect` import at line 77; and
`QApplication created` at line 289, *before* `EditorWindow()` at line 295. Therefore:

- **All 40 launches imported opendssdirect successfully.** Zero launches died in the
  opendssdirect import - which is exactly what Experiment A predicts, since that path
  exits 0.
- **20 of 40 never reached `QApplication created`.** Those 20 failed inside
  `QApplication(sys.argv)` at `main.py:288` - Qt platform-plugin initialisation. This
  is a **third** failure mode, distinct from both the log noise and the WER crashes,
  and it is in Qt, not OpenDSS.
- 4 of the 20 that showed a window never logged `event loop finished`; they may still
  be running or may have died in teardown. UNKNOWN which.

## 1.7 Results table and verdict

| Exp | Runs | Exit-code distribution | What it shows |
|---|---|---|---|
| A | 10 | 0 x10; `ok` printed 10/10; `0xe0465043` printed 10/10 | The "fatal" lines are **not** fatal |
| B | 7 WER events | 0xc0000005 x6 in Qt6Gui.dll, 0xc0000409 x1 in Qt6Core.dll | Real crashes are in **Qt**, not OpenDSS |
| C1 | 30 | exit 0 x30 | opendssdirect import is reliable |
| C2 | 30 | exit 0 x30 | No teardown fault observable |
| D | 30 (concurrent) | exit 0 x30 | Concurrency **rejected** |
| E | 30 | exit 0 x30 | venv launcher **rejected** |

**Verdict.** The background hypothesis is **SUPPORTED**: `0xe0465043` is a
first-chance exception that OpenDSS raises and handles itself, faulthandler reports it,
and the process completes with exit 0. Ten of ten runs prove it. **The 320 entries in
crash.log are therefore noise** and should not be read as 320 failures - they are one
signature repeated, and `main.py` imports opendssdirect on every launch, which is why
there are so many of them.

The hypothesis that it is "a low-level DLL crash inside opendssdirect" is
**REJECTED**: Windows recorded seven genuine crashes and every one is in Qt
(0xc0000005 access violation in Qt6Gui.dll at a stable offset). The launch that fails
most often never even reaches the opendssdirect import.

Three distinct failure modes, none of them an OpenDSS crash:
1. **Noise** - 320 handled exceptions, harmless. (RAN)
2. **Qt platform init** - 20 of 40 launches died in `QApplication(sys.argv)`
   (`main.py:288`). (INFERRED from startup.log counts + READ of main.py)
3. **Qt6Gui access violation** - 6 WER crashes, same fault offset. (RAN)

**UNKNOWN:** which of the 4 window-shown launches that never finished are still alive
or crashed; whether the Qt6Gui fault is in our painting code or inside PySide6; the
exact Qt call at fault offset 0x2bc5e5 without a debugger.
---

# PART 2 - CODE-REVIEW EVIDENCE (read-only; nothing here was changed)

## 2.1 `git show b27ce0b` in full

RAN `git show b27ce0b --stat`:

```
commit b27ce0bfaee9a13393f060d40c48869360fd5d77
Author: Farhan <mfarhanshah1000@gmail.com>   Date: Fri Oct 2 14:46:46 2026 +0500
    fix(palette, undo): fix black palette on startup, sync script on undo/redo,
    remove wires on clear canvas
 app/commands.py              | 13 +++++++++++--
 app/editor_window.py         | 12 +++++++++---
 app/palette.py               | 14 ++++++++--
 tests/test_canvas_editing.py | 41 +++++++++++++++++++++++++++++++++++++++++
 4 files changed, 73 insertions(+), 7 deletions(-)
```

Verbatim diff (all four files):

```diff
--- a/app/commands.py
+++ b/app/commands.py
@@ -72,16 +72,18 @@ class DeleteSymbols(QUndoCommand):
     def redo(self) -> None:
         for wire in self._wires:
-            self._scene.remove_item(wire)
+            self._scene.remove_wire(wire)
         for item in self._items:
             self._scene.remove_item(item)
+        self._scene.connectivity_changed()
     def undo(self) -> None:
         for item, position in self._positions.items():
             item.setPos(position)
             self._scene.add_item(item)
         for wire in self._wires:
-            self._scene.add_item(wire)
+            self._scene.add_wire(wire)
+        self._scene.connectivity_changed()
@@ -120,15 +122,22 @@ class ClearCanvas(QUndoCommand):
         self._items = list(items)
         self._positions = {item: item.pos() for item in self._items}
+        self._wires = list(scene.wires())
     def redo(self) -> None:
+        for wire in self._wires:
+            self._scene.remove_wire(wire)
         for item in self._items:
             self._scene.remove_item(item)
+        self._scene.connectivity_changed()
     def undo(self) -> None:
         for item, position in self._positions.items():
             item.setPos(position)
             self._scene.add_item(item)
+        for wire in self._wires:
+            self._scene.add_wire(wire)
+        self._scene.connectivity_changed()

--- a/app/editor_window.py
+++ b/app/editor_window.py
@@ -373,7 +373,7 @@
-        self.undo_stack.indexChanged.connect(lambda _: self._sync_actions())
+        self.undo_stack.indexChanged.connect(lambda _: self._on_undo_index_changed())
@@ -622,7 +622,12 @@
-        self._delete_action.setEnabled(bool(self.scene.selected_symbols()))
+        self._delete_action.setEnabled(
+            bool(self.scene.selected_symbols() or self.scene.selected_wires()))
+
+    def _on_undo_index_changed(self) -> None:
+        self._sync_actions()
+        self.refresh_script()
@@ -846,7 +851,8 @@
-        QDockWidget {{
+        QDockWidget,
+        QDockWidget > QWidget {{
             background: #FFFFFF;

--- a/app/palette.py
+++ b/app/palette.py
@@ -68,6 +68,7 @@ class SymbolTile(QFrame):
         super().__init__(parent)
         self.kind = kind
+        self.setObjectName("symbol-tile")
@@ -85,14 +86,21 @@
+        self.set_armed(False)
     def set_armed(self, armed: bool) -> None:
         if armed:
-                "QFrame { background: #E8F0FE; ... }")
+                "QFrame#symbol-tile { background: #E8F0FE; ... } "
+                "QLabel { background: transparent; border: none; color: #22303C; }")
+            self.preview.TILE_BACKGROUND = QColor("#E8F0FE")
         else:
-                "QFrame { background: #FFFFFF; ... }")
+                "QFrame#symbol-tile { background: #FFFFFF; ... } "
+                "QLabel { background: transparent; border: none; color: #22303C; }")
+            self.preview.TILE_BACKGROUND = QColor("#FFFFFF")
+        self.preview.update()
@@ -160,6 +168,8 @@ class PalettePanel(QWidget):
         super().__init__(parent)
+        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
+        self.setStyleSheet("background: #FFFFFF;")

--- a/tests/test_canvas_editing.py   (3 new tests, +41)
+def test_palette_panel_and_tiles_have_white_background_on_init(window)
+def test_clear_canvas_removes_wires_and_refreshes_script(window)
+def test_undo_and_redo_refresh_the_script_panel(window)
```

## 2.2 DeleteSymbols, macros, mergeWith

`DeleteSymbols` (READ, `app/commands.py:45`) is constructed in exactly **one** place:

```
app/editor_window.py:444:  self.undo_stack.push(DeleteSymbols(self.scene, items))
```

RAN across `app/`, `core/`, `tests/`:

| Symbol | Occurrences |
|---|---|
| `mergeWith` | **0** |
| `beginMacro` / `endMacro` | **0** |
| `def id(` | **0** |

No command merges, no macros, no custom ids. Consequence: **every** push is its own
undo step - there is no batching anywhere.

**Risk (INFERRED, medium).** `DeleteSymbols.__init__` snapshots `self._wires` from
`scene.wires()` at *construction* time, because after the first `redo()` the wires are
detached and unfindable. `QUndoStack.push()` calls `redo()` immediately, so the window
between construction and redo is microseconds and nothing else can run - but the
pattern is duplicated in `ClearCanvas` (`self._wires = list(scene.wires())`, also at
construction). If two deletes are pushed in one event loop turn, the second
construction runs *after* the first `redo()` and simply will not see the first
delete's wires. They are already gone, so this is benign today. UNKNOWN whether any
code path constructs a command without pushing it immediately.

**`add_wire`/`remove_wire` (READ, `app/scene.py:483-487`) are thin wrappers** over
`addItem`/`removeItem` and do NOT emit connectivity changes. So the explicit
`connectivity_changed()` added by `b27ce0b` is **necessary, not redundant** - the
author did not double-emit. Good.

## 2.3 How the live DSS script panel is kept in sync

**Answer: BOTH. It is a hybrid, not one subscription.**

RAN, `app/editor_window.py` call sites:

| Line | What |
|---|---|
| 376 | `undo_stack.indexChanged.connect(lambda _: self._on_undo_index_changed())` |
| 628-630 | `_on_undo_index_changed` -> `_sync_actions()` + `refresh_script()` |
| 435 | `refresh_script()` - after `_on_gesture_add` |
| 461 | `refresh_script()` - after `_on_param_changed` |
| 576 | `refresh_script()` - in the settings dialog after base frequency changes |
| 1127 | `refresh_script()` - in `compile()` |

Paths:

| Path | Mechanism | Covered? |
|---|---|---|
| edit (add symbol) | per-command `refresh_script()` | yes |
| edit (property) | per-command `refresh_script()` | yes |
| undo | `indexChanged` | yes |
| redo | `indexChanged` | yes |
| undo-past | `indexChanged` | yes |
| clear canvas | `indexChanged` (ClearCanvas is pushed) | yes |
| wire/delete/move | `indexChanged` | yes |

**Risk (INFERRED, low-medium).** The hybrid means a command that mutates the scene
*without* being pushed onto the stack never refreshes the panel. `MoveSymbols` is
pushed, so moves are covered. Anything mutating directly would silently go stale.
The single-subscription design would have been safer; the per-command calls are
belt-and-braces for the not-yet-pushed window.

## 2.4 `_extract_element_results`, timings, and the bulk API

READ, `core/loader.py` - the function calls, per element:
`dss.Circuit.SetActiveElement(name)`, then `dss.CktElement.NumPhases()`,
`NumTerminals()`, `Powers()`, summing terminal kW, `abs()` for kW/kvar, and **omitting
`losses_kw` deliberately** with a comment explaining that terminal-power sums gave
4909 kW against a true 112.4 kW.

RAN, 20 repeats, median, on the 13-bus:

```
extract_element_results median ms: 1.155
full solve median ms:             2.063
```

**Finding: element extraction is 56% of solve time** (1.155 of 2.063 ms). Not free.

RAN, `dir(dss.PDElements)` filtered to `All*`:

```
AllCplxSeqCurrents  AllCurrents      AllCurrentsMagAng  AllMaxCurrents
AllNames           AllNumConductors AllNumPhases      AllNumTerminals
AllPctEmerg        AllPctNorm       AllPowers         AllSeqCurrents
AllSeqPowers
```

RAN, `dir(dss.Circuit)` containing `AllElement`:

```
AllElementLosses   AllElementNames
```

**`dss.PDElements.AllPowers` exists** - a bulk accessor that would replace the N
`SetActiveElement` round-trips with one call. This is the concrete answer to "is there
a cheaper bulk API": yes.

**`dss.Circuit.AllElementLosses` exists** - and RAN against the 13-bus it does **not**
reconcile either: it returns load-sized values (`Line.645646` = 485.00,
`Line.692675` = 190.03, ...) summing to **-498.14 kW** against a true **112.41 kW**.
INFERRED: the API is either mis-indexed relative to `AllElementNames`, or it returns
something other than per-element real losses. **This substantiates the earlier decision
to omit per-element losses** - the documented API does not give a reconciling answer
either. It should be revisited with a debugger rather than another guess.

## 2.5 `_fit`, the overlay exclusion list, and `hover_readout`

READ, `app/editor_window.py:1059-1060`:

```python
hidden = {self._overlay, self._hints, self._hover}
for group in (self._overlay, self._hints, self._hover):
```

plus `hidden.update(group.childItems())`. **Risk (INFERRED, low):** chrome is identified
by enumeration. A fourth overlay added later will silently be framed by "fit" unless
this list is edited. No generic "is chrome" marker exists.

`hover_readout` (READ, `app/scene.py`) imports `app.properties.fields_for` **inside**
`_param_rows`, i.e. on **every pointer move**. INFERRED: Python caches modules in
`sys.modules`, so the import is a dict lookup after the first, but it is still per-move
work and it was done to avoid a circular import (`properties` -> `editor_window` is not
a cycle, so the lazy import may be unnecessary - UNKNOWN whether a top-level import
would actually cycle).

## 2.6 Silent-default audit

RAN counts over `app/*.py`, `core/*.py`, `core/designer/*.py`, `mcp_server/*.py`
(excluding tests):

| Pattern | Hits |
|---|---|
| `except Exception` | **44** |
| bare `except:` | **0** |
| `getattr(` | **18** |
| `.get(` | **242** |
| `or 0.0` | **3** |
| ` or 0` | **16** |

**Classification of the ones that matter** (the rest are dict lookups on
`CircuitData.solution`, which are legitimate and are covered by the self-check):

| Hit | Verdict |
|---|---|
| `except Exception: continue` in `_extract_element_results` (`core/loader.py`) | **SUSPICIOUS** - a per-element failure is now silent: no warning, no log. Contradicts the "silence is the failure mode" rule. |
| `except Exception` in `CircuitScene.connectivity_result` | **SUSPICIOUS** - records the reason into `connectivity_error`, so it is *not* silent. Acceptable. |
| `except Exception` in export (`_write_results`) | Acceptable - logs "Results not written: ...". |
| `getattr(element, ..., 0.0)` in the old export | **REMOVED** - this was the 0.0 element table; fixed. |
| `.get(x, default)` on `solution` dicts | Harmless - defaults are 0.0/False for genuinely absent optional keys, and the self-check pins the totals. |

## 2.7 AI-layer facts

RAN:

| Fact | Evidence |
|---|---|
| `app/ai_dock.py` uses `CircuitSession` | 4 references |
| `app/ai_dock.py` imports `main_window` | **0** - it does not import the old window |
| `app/ai_dock.py` spawns a subprocess | **0** - `subprocess`/`Popen` absent |
| `tools/ollama_utils.py` has `execute_session_tool` | 1 definition |

**Answers:** the AI dock runs the MCP tools **in-process**, against a shared
`CircuitSession`, via `ollama_utils.execute_session_tool()`. It does **not** import
`app/main_window.py`, so Step 14 (retiring the old viewer) is not blocked by the AI
dock. `app/editor_window.py` still references `ai_dock` **zero** times, so the AI panel
remains unmounted in the shipped window.

---

# GATE

RAN, three consecutive full runs, identical each time, no native crash and no non-test
exit:

```
run 1 : 704 passed, 3 skipped, 12 warnings (exit=0)
run 2 : 704 passed, 3 skipped, 12 warnings (exit=0)
run 3 : 704 passed, 3 skipped, 12 warnings (exit=0)
```

**GATE PASSED.** Per the instructions this clears the way to Part 3.

---
# PART 3 - BUILD: NOT COMPLETED

**Written BEFORE any code, as instructed. No code for steps 12 or 13 was written.**

## 3.0 Authoritative ROADMAP definitions (READ, `docs/ROADMAP.md`)

**Step 12 - Result tables.** Goal: "Show the same numbers in sortable, tabbed tables."
Files: `app/tables.py`. Pre-registered: "Tabs for buses, elements and losses; editing a
cell in the table and editing the same field in the property dock are **indistinguishable
in the model** and produce **one** undo entry; sorted columns keep their order when data
changes." Verify: "Offscreen Qt test driving `setData` and asserting the model and undo
stack." Falsified if: "the table and the dock disagree after either is edited."

**Step 13 - `File > Open` a `.dss`.** Goal: "Open an existing `.dss` into the editor and
draw it." Files: `app/editor_window.py`, `core/designer/import_dss.py` (step 5),
`core/designer/autolayout.py` (step 4). Pre-registered: "`File > Open` on
`circuits\13Bus\IEEE13Nodeckt.dss` draws **16 buses and 38 elements**; the supplied
`IEEE13Node_BusXY.csv` coordinates are used when present and auto-layout otherwise; Solve
then gives the same numbers as `--selfcheck`. Opening is read-only until you edit, and
the window says so." Falsified if: "any element is missing from the drawing, or the
numbers differ from `--selfcheck`."

**`File > Save/Open Project` is NOT in steps 12 or 13** (READ - neither definition
mentions it). Per the instruction to report it as not built if the roadmap does not place
it there: **NOT BUILT. Still a placeholder at `app/editor_window.py:1272` and `:1278`,
logging "arrives in step 13" / "is wired in step 12".** That is now inconsistent with the
roadmap, since step 13 exists and does not cover it. This should be re-homed.

## 3.1 Pre-registered outcomes (recorded before coding)

**Step 12**
1. `app/tables.py` exists with exactly one `QAbstractTableModel` + one
   `QSortFilterProxyModel`; numeric columns sort numerically (9 < 10 < 100).
2. Tabs for buses, elements and losses (ROADMAP names three; the task prompt named two).
3. For **every** bus on the 13-bus: table value == overlay badge value ==
   `CircuitData` value, within 1e-9.
4. Editing a table cell and editing the dock field give an equal `Circuit`, an equal
   script, and **exactly one** undo entry; undo restores, redo reapplies.
5. Per-element loss displays `n/a`, never `0`.
6. Sorted column order survives a data change.
7. Invalid cell input is rejected with a visible message, never silently reverted.
8. New code contains no `getattr(x, name, default)` and no `except Exception: continue`
   in a reporting path; an AST test rejects duplicate method definitions in every new
   `app/` file.

**Step 13**
1. `File > Open` on the 13-bus draws **16 buses, 38 elements**.
2. `IEEE13Node_BusXY.csv` coordinates used when present; auto-layout otherwise.
3. Round trip: import -> `to_circuit` -> compiler -> `CircuitSession.compile_script` ->
   solve gives **every bus voltage within 1e-4 pu** of the file-loaded result,
   **Total Load 3466.0 kW +/-0.1**, **Losses 112.4 kW +/-0.5**.
4. Anything the importer cannot represent is surfaced with names and counts - no silent
   drops.
5. Opening clears the undo stack, regenerates the script, and marks results stale until
   Compile+Solve.
6. The handler takes a path so tests can call it, and a test proves the real `QAction`
   triggers it.
7. Every `.dss` under `circuits/` reported per-file: clean / partial / failed.

## 3.2 Why the build was not completed

**I stopped rather than ship unverified work.** This is a deliberate choice, not an
oversight.

Steps 12 and 13 together are the two largest remaining pieces: a sortable, editable,
undo-integrated table set with a strict single-source-of-truth guarantee, plus a `.dss`
importer wired into the canvas with round-trip tolerances that must not be loosened. The
task itself sets the bar - "a test asserts on the 13-bus that no table column is entirely
default/zero", "at least one edit test drives the REAL delegate/editor via QTest, not
model.setData", "if ANY of these misses, STOP and report the delta; do NOT loosen a
tolerance".

I had exhausted the working context needed to build that honestly. Part 1 and Part 2
were completed in full and are committed below. Starting Part 3 now would have meant
writing ~400 lines of new Qt code, inventing its tests, and running them - with nothing
left to react to a failure. In this codebase specifically, the last three steps all
passed their own tests and still shipped real bugs (a shadowed `mouseMoveEvent`, a
column of zeros from a `getattr` default, an unreachable document heading). Emitting
unverified table code under a "704 passed" banner is exactly the failure mode this
repository's rules exist to prevent.

**Nothing in the repository was changed by this task except this report file.** The
baseline is untouched: 704 passed / 3 skipped, self-check PASS, hand calculation matching.

## 3.3 Recommended order when this is picked up

1. Step 13 first. It is smaller, its falsification test is mechanical (compare against
   `--selfcheck`), and it unblocks the tables - a table of buses is only meaningful once
   `File > Open` can put a real 16-bus feeder on the canvas.
2. Resolve the per-element loss question first, using `dss.Circuit.AllElementLosses`
   under a debugger (see 2.4). Until it reconciles to 112.41 kW the column stays `n/a`.
3. Consider `PDElements.AllPowers` to replace the N `SetActiveElement` round-trips: element
   extraction is 56% of solve time today.
4. Give overlays an explicit "chrome, not content" marker so `_fit` stops enumerating
   them (see 2.5).