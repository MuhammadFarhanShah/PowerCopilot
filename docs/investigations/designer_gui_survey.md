# Read-only survey: OpenDSS Designer (rsparks3), for a native PySide6 port

**Status:** investigation only. No application code was written, ported, or refactored.
No commit was made. The only file created is this one.

## How to read this document

The designer was supplied as `opendss-designer-main.zip` in the repo root (`git status` shows it
untracked). It was extracted to a throwaway location **outside the repo**
(`%TEMP%\odD2\opendss-designer-main`); nothing in the project's `.venv` was installed into or
modified. Version read from its `pyproject.toml`: **0.6.0**, licence **AGPL-3.0-or-later**.

Every factual claim is tagged:

- **READ** - seen in the source at the cited `file:line`.
- **RAN** - observed by executing something (repo commands, or the designer's compiler in our venv).
- **INFERRED** - a conclusion drawn from READ evidence, stated as such.
- **UNKNOWN** - could not be determined; not guessed.

Designer citations are relative to `opendss-designer-main/` (e.g.
`src/opendss_designer/core/compiler.py:160`). Our citations are relative to the repo root
(e.g. `core/session.py:605`). `.kilo/` was excluded from every search (AGENTS.md rule 7).

---

## 1. EXECUTIVE SUMMARY

**What the designer is.** A React 19 + Vite browser app (`@xyflow/react` v12 "React Flow" canvas,
zustand store, zundo undo) backed by a FastAPI + OpenDSSDirect.py service (`pyproject.toml`,
`frontend/package.json`). You draw a one-line diagram; the drawing **is** the model. A Python
"compiler" turns the drawing JSON into ordered OpenDSS `Text` commands; the **same** command list
feeds both `/api/solve` and `.dss` export (`core/compiler.py:160`, `export_dss` at :734). A
`synthesize()` union-find step (`core/connectivity.py:72`) turns drawn wires/lines into OpenDSS bus
names. Solves are a full rebuild per request through a single locked engine thread
(`core/engine.py:396`). Import compiles a `.dss` with OpenDSS's own parser and reads the model back
(`core/importer.py:460`); the hierarchical auto-layout ("source on top, loads beneath their buses")
runs in the **frontend** (`frontend/src/lib/layout.ts:140`), not the backend - a small correction to
the README's implied architecture.

**What ports cleanly.** The entire backend logic is already Qt-free, headless, pure Python and
testable: circuit schema (`core/model.py`), connectivity, compiler, engine result extraction,
importer, phasing, protection, passthrough. Its 26 test files (~330 test functions) are an
acceptance spec we can lift almost verbatim. The symbol set is small and vector-only (SVG in React
components, no raster assets) - redrawable as `QPainter`/`QPainterPath`. Qt has direct analogues
for everything the frontend does: `QGraphicsScene/QGraphicsView` for the canvas, `QUndoStack` for
undo, `QAbstractItemModel` for the spreadsheet, `QPropertyEditor`-style panels for properties.
Verified locally (RAN): `QUndoStack`/`QUndoCommand` (QtGui), `QGraphicsView`/`QGraphicsScene`
(QtWidgets), `QSvgGenerator` (QtSvg) and `QGraphicsSvgItem` (QtSvgWidgets) all import in
PySide6 6.11.2 on Python 3.14.6. No new third-party dependency is needed.

**What is hard.** (a) The canvas interaction layer is React-Flow-specific and must be re-implemented
from scratch, not translated: sticky placement, drag-to-wire with refusal toasts, the grab/re-route
gesture, busbar resizing with handle re-homing, waypoint routing, marquee, copy/paste, rotation/flip.
(b) Our `CircuitSession` (`core/session.py`) exposes **no per-element loading, flow or loss** query -
the designer's headline overlay (loading pies, kW/kvar flow, losses) has no home in our current
service and would need a new `CircuitSession` method (proposal in C4). (c) Coverage gaps for *our*
feeders: the designer models no `Reactor`, `Monitor`, `EnergyMeter`, `Isource` or series capacitor
(`core/model.py:28-30`); those go to a "passthrough" bucket.

**Licence position.** The designer is **AGPL-3.0** (`LICENSE`); releases <=0.2.0 were MIT, 0.3.0+
AGPL (`NOTICE:33-37`). AGPL is a strong copyleft: a network-served *modified* version must publish
its source. An original, from-scratch Python/Qt re-implementation of the same *behaviour* (as planned
in the audit doc) is the safe path; **do not copy code, comments, or SVG markup verbatim**. Taking
short algorithm excerpts for understanding (as this report does) is fine.

**Top 5 risks.** 1. Scope: the designer is ~20k lines of frontend + ~5k backend; a "port" is a large
multi-step build. 2. The overlay/loading feature needs new `CircuitSession` surface (element
flows/losses) that does not exist today. 3. AGPL contamination if anyone pastes code rather than
re-implementing. 4. React-Flow behaviours (grab gesture, sticky placement, busbar handle pitch) have
no 1:1 Qt primitive and must be designed, not copied. 5. Reactor-class elements (our mitigation
skills create `Reactor`) are not representable natively by the designer model.

**Recommended first step.** Reuse the design already recorded in `docs/PROGRESS.md` step 2:
`core/builder/` (Qt-free model + ports + wires + deterministic DSS emitter + validator) with headless
tests, then feed it into the *existing* `CircuitSession.compile_script` (`core/session.py:605`).
Capture the designer's compiler output for our own circuits as golden fixtures and use **our**
13-bus hand-calculation (already in the step-1 guide) as the independent check. Do not start the Qt
canvas until the headless model/compiler step passes.

---

## PART A - Audit of OUR repo today

### A1. GUI files and what the "viewer" draws

**READ/RAN** - `Get-ChildItem app/*.py` line counts (RAN):

| File | Lines | One-line purpose |
|---|---:|---|
| `app/main_window.py` | 743 | `QMainWindow`: menus, toolbar, docks, status bar, load/solve worker threads |
| `app/diagram_view.py` | 1383 | The circuit viewer: `QGraphicsScene` (`CircuitScene`, :881) + `QGraphicsView` (`CircuitView`, :1530) + 18 symbol classes |
| `app/ai_dock.py` | 1015 | Local Ollama AI assistant dock (frozen - do not touch) |
| `app/inspector.py` | 306 | Property inspector dock (one element's raw properties) |
| `app/element_tree.py` | 190 | Element browser tree with per-element visibility checkboxes |
| `app/declutter.py` | 119 | Label-overlap avoidance for the diagram |
| `app/layers_dock.py` | 97 | Class-visibility toggles |
| `app/api_key_dialog.py` | 94 | API-key entry dialog |
| `app/search.py` | 80 | Element search dock |
| `app/theme.py` | 76 | Light/dark palette |
| `app/groq_worker.py` | 32 | Groq request worker (AI) |
| `app/__init__.py` | 1 | package marker |

**Main window construction** (READ, `app/main_window.py`): `class MainWindow(QMainWindow)` at :139;
`__init__` at :140 calls `_init_menus` (:177), `_init_view` (:166), `_init_docks` (:266),
`_init_toolbar` (:416), `_init_status_bar` (:438).

**What the viewer draws** (READ, `app/diagram_view.py`): `CircuitScene` (:881) is built from
`(CircuitData, coords)` and holds 18 read-only symbol classes - `BusSymbol` (:278), `LineSymbol`
(:345), `ConnectorLine` (:448), `TransformerSymbol` (:498), `LineLabel` (:609),
`LoadSymbolWithStem` (:650), `CapacitorSymbol` (:685), `RegControlBadge` (:696), `SourceSymbol`
(:729), `GeneratorSymbol` (:742), `PVSystemSymbol` (:758), `StorageSymbol` (:771), `FuseSymbol`
(:784), `ProtectionSymbol` (:795), `ReactorSymbol` (:805), `MonitorSymbol` (:816),
`EnergyMeterSymbol` (:832), `SwitchSymbol` (:849), `GenericSymbol` (:866). Per
`docs/investigations/2026-09-30-gui-audit.md:109-112`, these are `ItemIgnoresTransformations`
(fixed **pixel** size), have **no connection ports**, and the scene is **read-only** (no move,
delete, create, wire, snap, or undo). Today there is a *renderer* here, not an *editor*.

### A2. How the GUI calls `CircuitSession`

**READ** - the only engine access is through the session (the one-capability rule holds):

- `app/main_window.py:46-61` `CircuitLoader(QThread).run` -> `self._session.load_path(self._dss_path, solve=False)`, then reads `self._session.resolved_coordinates`.
- `app/main_window.py:64-79` `CircuitSolver(QThread).run` -> `self._session.solve()`, then `self._session.get_data()` and `resolved_coordinates`.
- `app/main_window.py:676` `_on_ai_circuit_state_changed` -> `self._session.refresh_snapshot()` (re-reads the live engine after a skill mutation).
- `app/main_window.py:705` `_refresh_from_session` re-pushes session data into the scene.

There is **no** GUI call to `compile_script` / `compile_project` yet - compile-from-text landed in
step 3 but is not wired into a window. (READ)

### A3. Where the AI dock attaches (the integration seam)

**READ** - `app/main_window.py:305-314`: `self._ai_dock = AIDock(self._session)`; cloud keys loaded
(:309); `circuit_state_changed` connected (:310);
`self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self._ai_dock)` (:312);
`self.tabifyDockWidget(self._inspector_dock, self._ai_dock)` (:313); `raise_()` (:314). It is one
entry in the View > Panels list (`_init_panel_menu`, :397-415).

**The seam a designer view must respect:** the editor belongs in the **central widget** (today
`self._view = CircuitView(...)`, `setCentralWidget` at :370), while the AI dock stays a right-side
tabbed `QDockWidget` exactly as now. A new editor view can replace the central widget wholesale
(AGENTS.md rule 4) **without touching `app/ai_dock.py`**; the only contact points are the shared
`CircuitSession` instance and the `circuit_state_changed` signal the dock already listens to.


### A4. What `CircuitSession` exposes today

**READ** - `Select-String '^ +def' core/session.py`:

| Method | Line | Returns |
|---|---:|---|
| `load_path(path, solve=False)` | 121 | `CircuitData` (file path only) |
| `solve()` | 136 | `{converged, iterations, total_load_kw, losses_kw}` |
| `get_data()` | 152 | `CircuitData` |
| `refresh_snapshot()` | 158 | re-extract from live engine |
| `get_summary()` | 172 | counts + loads |
| `get_bus_voltage(bus)` | 186 | one bus |
| `get_all_voltages()` | 205 | per-bus voltages (envelope) |
| `get_compact_voltages(max_buses=50)` | 242 | per-bus pu + violations |
| `load_and_solve(path, max_buses)` | 300 | load + compact voltages |
| `export_loaded_data(path)` | 373 | writes JSON |
| `inspect_element(full_name)` | 378 | one element: `buses`/`phases`/`properties` |
| `list_elements(class_name=None)` | 391 | `full_name`, `class_name`, `buses`, `phases` (no properties) |
| `get_violations()` | 400 | voltage violations only |
| `get_control_mode` / `set_control_mode` | 417/422 | engine control mode |
| `freeze_regulator_control()` | 427 | taps |
| `list_regulators()` | 436 | live RegControl state |
| `set_regulator_taps` / `set_regulator_enabled` | 472/479 | taps / enable |
| `list_capacitors` / `set_capacitor_state` | 486/502 | shunt state |
| `ensure_reactor` / `set_reactor_state` | 508/525 | reactor state |
| `get_reactive_scale_kvar()` | 542 | skill scale |
| `get_bus_voltage_snapshot()` | 560 | per-bus pu dict |
| `get_bus_thevenin_impedance(bus)` | 573 | source impedance |
| `compile_script(text)` | 605 | `CompileResult` - **load a circuit from a script STRING** |
| `compile_project(project)` | 642 | validate -> emit -> compile a `CircuitProject` |

**Answers to the specific questions (READ):**

- **Load from a script STRING (not only a path)?** **YES.** `compile_script(self, text)` (:605) runs
  the text line-by-line into the engine and `_adopt_engine_snapshot` (:665) rebuilds the `CircuitData`
  snapshot from the engine. `compile_project` (:642) validates + emits + compiles. `load_path` (:121)
  itself is path-only. Note `compile_project` already takes a `core/builder/model.py` `CircuitProject`
  - the Qt-free drawing model from step 2 - so the drawing -> script -> session path *already
  exists*; only the Qt layer is missing.
- **Per-element loading / flows (not just bus voltages)?** **NO.** `list_elements` (:391) returns
  names/buses/phases; `inspect_element` (:378) returns raw properties of *one* element; no
  kW/kvar/current/loading/loss getter exists anywhere. **MISSING** - the designer's headline overlay
  (B7/B8).
- **List elements with their buses and properties?** **PARTIAL.** buses via `list_elements` (no
  properties); properties via `inspect_element` (one at a time). No single "all elements + buses +
  properties" call.

### A5. Single source of truth for voltage limits

**READ** - `core/models.py:12-15`:

```
V_VIOLATION_LOW = 0.95
V_WARNING_LOW   = 0.98
V_WARNING_HIGH  = 1.02
V_VIOLATION_HIGH = 1.05
```

Consumed only from there: `core/session.py:16-17` (import), `:43-53` (`classify_bus_voltage`);
`core/models.py:42-53` (`BusInfo` colour/property logic); `app/diagram_view.py:28` (import),
`:1633-1635` (colouring). **The designer hardcodes the same 0.95/1.05 inside its engine**
(`core/engine.py:428-431`) and again in badge colour (`frontend/src/components/nodes/common.tsx:223`,
literal `0.95`/`1.05`). Our rule (AGENTS.md rule 3) is satisfied by `core/models.py`; a port must route
every threshold through `V_VIOLATION_LOW/HIGH`, not re-hardcode them.


### A6. Dependencies and the PySide6 / Python 3.14 question

**READ** - `requirements.txt`: `opendssdirect.py>=0.9.4`, `numpy>=2.0`, `networkx>=3.0`,
`plotly>=5.0`, `pytest>=8.0`, `PySide6>=6.5`. There is **no** `pyproject.toml` in the repo root
(only `requirements.txt`). `docs/PROGRESS.md:40` already records the intent to drop `plotly` and keep
`numpy` (step 4, pending).

**RAN** - installed versions in `.venv`: Python **3.14.6**, PySide6 **6.11.2**, opendssdirect
**0.9.4**, pydantic **2.13.5** (needed to run the designer's compiler, see B6). **RAN** - the exact
classes a port needs import cleanly:

```
from PySide6.QtGui import QUndoStack, QUndoCommand              # OK
from PySide6.QtWidgets import QGraphicsView, QGraphicsScene, QGraphicsItem  # OK
from PySide6.QtSvg import QSvgGenerator                         # OK
from PySide6.QtSvgWidgets import QGraphicsSvgItem               # OK  (QtSvgWidgets, not QtSvg)
```

New-dependency note: a native Qt port needs **no new third-party packages** - the canvas, undo stack,
tables and SVG support are all in the installed `PySide6` wheel. Auto-layout currently uses
`networkx` (`core/layout.py`), which is already a dependency.

Known-issue caveat: **UNKNOWN.** I did not check any upstream PySide6-6.11-on-3.14 bug tracker for
`QGraphicsView`/`QtSvg`/`QUndoStack`. What I *can* state (RAN) is that the modules import, and the
running app already uses `QGraphicsScene`/`QGraphicsView` (`app/diagram_view.py`) and `QSvgGenerator`
(`app/main_window.py:832`), so nothing is blocked at import time. Treat this as "imports are fine",
not as a clean bill of health for every rendering path - that needs a live render test.

### A7. Element classes actually present in `circuits/**/*.dss`

**RAN** - parsed every `New`/`Edit`/`Redirect`/`Compile` line in `IEEE13Bus_combined.dss`,
`IEEE13Nodeckt.dss`, `IEEELineCodes.DSS`, and `circuits\demo\two_bus_emitted.dss`:

| Class | Occurrences |
|---|---:|
| LineCode | 72 |
| Load | 31 |
| Line | 25 |
| Transformer | 10 |
| RegControl | 6 |
| Capacitor | 4 |
| Circuit (`New Circuit`, i.e. Vsource) | 3 |
| Redirect | 1 |

So the classes our shipped feeders exercise are: **Vsource, Bus, Line, LineCode, Load, Transformer,
RegControl, Capacitor**. **Absent from the files** but reachable at runtime: **Reactor** (created by
`core/skills/overvoltage_mitigation.py`), plus the wider class set the loader/registry understands
(`core/registry.py`, `README.md:130-132`: Monitor, EnergyMeter, Generator, PVSystem, Storage, Fuse,
Recloser, Relay, LoadShape, Isource). This feeds C3.


---

## PART B - The designer, surveyed

### B1. File inventory (READ - `Get-ChildItem -Recurse` + line counts)

Root of `opendss-designer-main/`. **Bold = carries the real logic**; plain = boilerplate/config/docs.

**Backend - `src/opendss_designer/`** (FastAPI service; the part worth porting):

| File | Lines | Role |
|---|---:|---|
| **core/compiler.py** | 705 | circuit JSON -> ordered OpenDSS Text commands (solve *and* export) |
| **core/engine.py** | 709 | engine thread; solve, extract buses/elements, time series, fault |
| **core/importer.py** | 767 | `.dss` -> Circuit by compiling then reading the model back |
| **core/protection.py** | 450 | time-current curve coordination study |
| **core/passthrough.py** | 235 | elements the diagram can't show, kept verbatim |
| **core/validate.py** | 400 | structural validation rules |
| **core/model.py** | 171 | pydantic schema (the JSON contract) |
| **core/connectivity.py** | 160 | union-find drawn-graph -> bus names |
| core/nrel.py / irradiance.py | 150 / 140 | optional load/weather fetch (network) |
| core/linecodes.py / phasing.py / samples.py / cache.py / ratelimit.py | 71/71/81/54/42 | helpers |
| api/routes.py | 315 | FastAPI endpoints |
| settings/middleware/context/server/cli/logging_config | 230/200/54/122/112/39 | app wiring, demo limits, hosting |
| config/linecodes.csv | 26 | preset conductors |
| samples/*.oneline.json | 28-8705 | 6 sample projects |

**Frontend - `frontend/src/`** (React; not portable, but defines behaviour):

| File | Lines | Role |
|---|---:|---|
| **store/circuitStore.ts** | 1025 | canonical model + mutations + undo (zundo) + copy/paste |
| **store/resultsStore.ts** | 158 | solve results, overlays, staleness, flashes |
| store/uiStore.ts / grabStore.ts | 143 / 177 | grid/theme/dialogs; the grab-reconnect gesture |
| **components/EditorCanvas.tsx** | 366 | React Flow canvas, placement, keys, waypoints |
| components/BottomPanel.tsx | 532 | spreadsheet tabs + fill handle |
| ShapesPanel/CurvesPanel/LineCodesPanel/GraphPanel | 648/222/337/400 | tables/plots |
| MenuBar.tsx / Toolbar.tsx / Palette.tsx | 306 / 115 / 232 | menu, toolbar, palette |
| PropertiesPanel.tsx | 190 | per-element property form |
| **components/nodes/*.tsx** | 36-272 | one SVG component per symbol |
| **components/edges/{Wire,Line}Edge.tsx + waypoints.tsx** | 37/84/94 | edge rendering + routing dots |
| **lib/fields.tsx** | 396 | per-type editable field definitions |
| **lib/layout.ts** | 493 | hierarchical auto-layout (dagre) |
| lib/elkLayout.ts | 280 | second layout engine (elkjs) |
| **lib/defaults.ts** | 95 | default params + node sizes |
| lib/graph/selection/arrange/edgeGeometry/splitLine/schema | 249/145/72/93/71/69 | pure logic |
| lib/*.test.ts (11 files) | 16-203 | vitest unit tests |
| index.css | 1345 | all symbol/edge/panel styling |

**Tests - `tests/`**: 26 pytest files + `ieee_feeders.py` + IEEE fixtures under
`tests/fixtures/ieee/{13,34,37,123}Bus/`. **Frontend e2e - `frontend/e2e/*.spec.ts`**: 20 Playwright
specs. **Docs** - 16 `docs/*.md` + `CHANGELOG.md` (468) + `FUTURE_IMPROVEMENTS.md` (410) +
`README.md` (80) + `SECURITY.md`. **No standalone `.svg` symbol assets** - every symbol is inline JSX
(RAN: `frontend/public/` holds only `favicon.svg`, `og-preview.png`, `robots.txt`).


### B2. Data model

**READ** - `src/opendss_designer/core/model.py` (pydantic), mirrored 1:1 by
`frontend/src/types/circuit.ts`.

- **Node types** (`model.py:28-30`): `vsource, busbar, transformer, load, breaker, capacitor,
  generator, pvsystem, storage, regulator, fuse, recloser, relay` (13). **Edge types** (`model.py:31`):
  `wire`, `line` (2).
- **`CircuitNode`** (`model.py:39-45`): `id:str`, `type:NodeType`, `position:{x,y}|null`,
  `width:float|null`, `height:float|null`, `params:dict[str,Any]` - an **open dict** validated only
  for fields the compiler needs, so the frontend can add fields without a schema change.
- **`CircuitEdge`** (`model.py:48-57`): `id`, `type` (default `"wire"`), `source`, `sourceHandle`,
  `target`, `targetHandle`, `params:dict`, `waypoints:[Position]|null` (routing cosmetics only).
- **`Circuit`** (`model.py:130-159`): `version:int=1`, `name`, `nodes`, `edges`,
  `busNames:dict[str,str]` (persisted implicit-junction names keyed by a group fingerprint),
  `loadShapes`, `tccCurves`, `lineCodes`, `passthrough`, `comments`. Structural ceilings at
  `model.py:17-26` (nodes <=100k, edges <=200k, shapes <=1k).
- **`Issue`** (`model.py:162-166`): `{severity: error|warning, code, message, nodeId?, edgeId?}`.
- **Terminals per element** (`NODE_TERMINALS`, `model.py:173-186`; `node_terminals`, :198-205):
  `vsource/load/capacitor/generator/pvsystem/storage` -> `[t1]`;
  `transformer/regulator/breaker/fuse/recloser/relay` -> `[t1, t2]`; a 3-winding transformer adds
  `t3`. **Busbars** have dynamic handles `b0..bN` (top row) and `c0..cN` (bottom row) but every
  handle is the *same* electrical bus (`connectivity.py:21` `BUSBAR_CANON_HANDLE`, :89-91). Handle
  count = `max(2, floor(width/20))` (`circuitStore.ts:325-327`).
- **Units**: kV, kVA, kW, kvar, MVA (short-circuit), A, `%` (reactance/loadloss), pu. Line `units` is
  in `{none, mi, kft, km, m, ft, in, cm}` (`compiler.py:41`); the UI offers the subset
  `{km, m, mi, kft, ft}` (`fields.tsx:80`).
- **Phases/ports**: stored as the engineer's letters `"A"/"BC"/"ABC"` in the `phasing` param, kept
  separate from the raw OpenDSS node suffix (`.1.2.3`) that the importer preserves in
  `busNodes/nodes1/nodes2` (`phasing.py`, module docstring :1-13). Defaults per type in
  `lib/defaults.ts:9-77`; symbol box sizes in `NODE_SIZE` (`defaults.ts:86-100`: vsource 40x60,
  busbar 240x14, transformer/regulator 40x80, relay 60x60, others 40x60) on a 20 px pitch
  (`defaults.ts:84`).
- **Project / save / export format**: the Circuit JSON *is* the project file (no wrapper).
  `SCHEMA_VERSION = 1` with a real migration seam (`lib/schema.ts:16`), `migrateCircuit` (:41) that
  rejects non-projects, and a **loud but non-fatal** warning when a file is from a newer format
  (`schema.ts:54-65`). `.dss` export is produced by `compiler.export_dss` (`compiler.py:734`),
  without solve directives, with a trailing `set mode=snapshot` / `solve` block (:756-758).
- **Name / ID rules**: ids are client-generated (`newId('n'|'e'|...)`); user names are sanitized for
  OpenDSS by `sanitize_name` (`connectivity.py:24` - lowercase, non `[a-z0-9_]` -> `_`). Two elements
  sanitizing to the same OpenDSS name is a hard error (`compiler.py:181-186`); duplicate bus names and
  merged-busbar name conflicts are hard errors too (`connectivity.py:139-151`).
- **Example of a small real circuit**: `samples/demo-substation.oneline.json` (28 lines, READ) - one
  `vsource`, one `busbar`, one `transformer`, one `line` edge, one `breaker` node and two `load`
  nodes; the object keys are exactly `{version, name, nodes:[{id,type,position,width,height,params}],
  edges:[{id,type,source,sourceHandle,target,targetHandle,params,waypoints}], busNames, loadShapes,
  tccCurves, lineCodes}`. Its RAN-compiled output is in B6. Bigger real examples:
  `samples/ieee-13-bus.oneline.json` (1659 lines), `-34-bus` (4120), `-37-bus` (2724), `-123-bus`
  (8705), `radial-feeder-der` (271).


### B3. Symbols (ANSI/IEEE one-line)

**READ** - all symbols are inline JSX `<svg>` inside `frontend/src/components/nodes/*.tsx`; **no
standalone `.svg` assets exist**. Styling classes (`.sym`, `.sym-fill`, `.sym-text`, `.term`, ...)
live in `index.css` (1345 lines). All symbols draw with `stroke/fill = currentColor` (the `--ink`
variable), so the phase overlay recolours a whole symbol by overriding one variable
(`common.tsx:238-244`). Box sizes are multiples of the 20 px pitch so terminals land on the 10 px
snap grid (`defaults.ts:79-100`).

**Shared mechanics** (`common.tsx`):

- `Terminal` (:25-74): a React Flow `<Handle>`; **drag from an occupied terminal moves that wire**
  instead of starting a second (`edgesAtTerminal(...).length === 1` -> grabbable), Alt-drag starts a
  new wire instead. Occupied terminals stay valid drop targets (`isConnectableEnd` stays on).
- `SymbolSvg` / `rotatedBox` / `rotatePosition` (:81-170): rotation `params.rotation` in
  {0,90,180,270} and flip `params.flip` - the SVG rotates inside a container that **swaps
  width/height at 90/270** so handles/labels stay attached; terminals are repositioned with
  `rotatePosition(Position, rot)` and `terminalPlacement(...)`. Busbars are excluded from rotation.
- `NodeLabel`: name under (or beside) the symbol; `beside` is used when the wire leaves the bottom.
- State/styling (`common.tsx:190-295`): `useNodeIssueClass` adds a halo on the offending element;
  `usePhaseInk` recolours by phase; badges - `VoltageBadge`/`VBadgeInner` (values <0.5 grey, <0.95
  blue, >1.05 red, else green - literals at `common.tsx:223`), `PhaseBadge`, `FaultBadge`,
  `PieBadge`, `ElementBadge`. Selected items and grabbed edges use `--accent`.

**Geometry per symbol** (READ; coordinates are in the component's own `viewBox`, y down):

| Symbol (file) | Box | Primitives (x,y,r) | Terminals | State variants |
|---|---|---|---|---|
| Source `VsourceNode.tsx` | 40x60 | circle (20,24,r14); sine `M12 24 q4 -8 8 0 q4 8 8 0`; stub (20,38)-(20,60) | t1 bottom (20,60) | - |
| Busbar `BusbarNode.tsx` | W x 14 | bar `.busbar-bar`; handles `b<i>` top at x=(i+0.5)*20,y=2; `c<i>` bottom at x=(i+0.5)*20, y=bottom | b0.. (top), c0.. (bottom) | stretchable (`NodeResizer`, min 60); `compact` hides the label |
| 2-wdg Transformer `TransformerNode.tsx` | 40x80 (60x80 with tertiary) | stub (20,0)-(20,16); circle (20,30,r14); circle (20,50,r14); stub (20,64)-(20,80); tertiary circle (42,40,r14) + stub (56,40)-(60,40) | t1 top (20,0), t2 bottom (20,80), t3 right (w,40) | tertiary optional |
| Regulator `RegulatorNode.tsx` | 40x80 | transformer circles + tap arrow: line (4,60)-(36,20), head `M36 20 L28 21 L33 26 Z` | t1 top, t2 bottom | sub-label `vreg +/-band/2 V` |
| Breaker `BreakerNode.tsx` | 40x60 | stub (20,0)-(20,20); square (10,20,20,20); stub (20,40)-(20,60) | t1 top, t2 bottom | **closed = filled square, open = outline**; double-click toggles; sub-label closed/OPEN |
| Fuse `ProtectionNodes.tsx:71-97` | 40x60 | rectangle (13,20,14,20) outline; closed = line (20,20)-(20,40); open = two stubs (20,20)-(20,27) and (20,33)-(20,40) | t1 top, t2 bottom | closed/OPEN |
| Recloser `ProtectionNodes.tsx:99-122` | 40x60 | circle (20,30,r11); closed = line (20,19)-(20,41); open = diagonal line (13,38)-(27,23) | t1 top, t2 bottom | closed/OPEN |
| Relay `ProtectionNodes.tsx:124-171` | 60x60 | breaker square (20,24,20,20); control circle (47,12,r11) with device no. "51"/"51N"; trip link `M47 23 V34 H40` | t1 top (30,0), t2 bottom (30,60) | ground unit set -> "51N" |
| Load `LoadNode.tsx` | 40x60 | line (20,0)-(20,30) + filled triangle (12,30)(28,30)(20,54) | t1 top | sub-label `kw kW` |
| Capacitor `CapacitorNode.tsx` | 40x60 | plates (8,24)-(32,24) and (8,32)-(32,32); stubs; ground bars (11,48)-(29,48), (14,53)-(26,53), (17,58)-(23,58) | t1 top | sub-label kvar |
| Generator `GeneratorNode.tsx` | 40x60 | circle (20,36,r16) + text "G"; stub (20,0)-(20,20) | t1 top | sub-label kW |
| PV `PVSystemNode.tsx` | 40x60 | circle (20,36,r16) + rays (2,12)-(8,20), (9,8)-(13,17) + text "PV" | t1 top | sub-label Pmpp |
| Storage `StorageNode.tsx` | 40x60 | stub + alternating plates (6,24)-(34,24), (13,30)-(27,30), (6,36)-(34,36), (13,42)-(27,42) | t1 top | sub-label kWh |

**Edges** (READ): `WireEdge.tsx` - thin (strokeWidth 1.6) `--ink` line; `LineEdge.tsx` - thick
(2.5) with a label renderer showing name, phase chip (only for <3-phase lines, `LineEdge.tsx:43`),
and result text/pie; selected/grabbed -> `--accent` dashed. Path from `waypoints.tsx:20-56`:
React-Flow `getSmoothStepPath` when no waypoints, else a straight polyline through the waypoints;
endpoints landing on a busbar handle are pulled to the bar centreline (`BAR_CENTER_Y = 7`,
`waypoints.tsx:9,24-27`). Waypoint drag snaps to 10 px; double-clicking a dot removes it.

Selection cue: selected edges show draggable `WaypointDots` (`waypoints.tsx:61-101`). Rotation/flip is
supported for every symbol except the busbar.


### B4. Canvas interactions

**READ** - mostly `frontend/src/components/EditorCanvas.tsx`, `store/circuitStore.ts`,
`store/grabStore.ts`, `lib/shortcuts.ts`.

- **Sticky palette placement**: the palette (or a letter key) sets `placementType`; a pane click drops
  the element and *stays* in placement mode (`EditorCanvas.tsx:171-177` `onPaneClick`;
  `circuitStore.ts:519-520` "Placement mode is sticky"). **Esc** clears placement, the busbar draft
  and any menu (`EditorCanvas.tsx:228-232`).
- **Busbar placement** is special: a transparent overlay captures a click-drag; a width under 40 px
  drops a default bar, otherwise `addBusbarAt` (`EditorCanvas.tsx:136-169`).
- **Drag-to-wire**: drag from a `Terminal`; a live connection is validated by
  `isValidConnection = validateConnection(conn) === null` (`EditorCanvas.tsx:69-70`). On drop,
  `onConnect` creates the edge (`circuitStore.ts:498-518`): the edge **kind** is
  `placementType ? 'wire' : connectMode` - i.e. while you are placing components, connections default
  to plain wire.
- **Wire vs Line choice** - **not a modal dialog**. It is a two-button palette toggle ("Drag to
  connect" -> **Wire** / **Line**) bound to keys **W / E** (`Palette.tsx:201-228`,
  `EditorCanvas.tsx:265-268`), stored as `connectMode`. The README's "choose Wire ... or Line" reads
  like a dialog; in the code it is this mode switch - a README-vs-code wording gap, not a missing
  feature (see C6).
- **Illegal connections and their exact refusal messages** (`circuitStore.ts:340-370`
  `validateConnection`, surfaced as a toast via `setFlash`):

  1. `Connection is missing an endpoint.`
  2. `An element cannot be connected to itself.`
  3. `Connection references a missing element.`
  4. `Two busbars cannot be joined by a plain wire — use a Line or a breaker between them.`
  5. `These terminals are already connected.`  (duplicate, in either direction, per handle)

  The backend adds three more connection-level errors during `synthesize`
  (`connectivity.py:103,141,148`): `dangling-edge`, `busbar-name-conflict`
  ("Busbars named X, Y are wired together; merged busbars must share one name."), and
  `duplicate-bus-name` ("Two separate buses resolve to the same name ..."). Full rule list in B9.
- **Stretchable busbars**: `NodeResizer` with `minWidth=60`, height locked to 14
  (`BusbarNode.tsx:36-46`); width snapped to the 20 px pitch (`snapBusbarWidth`,
  `circuitStore.ts:335-337`). Connection points are generated as `b<i>` on the **top** row
  (`left=(i+0.5)*20, top=2`) and `c<i>` on the **bottom** row (`bottom=-2`), for `i` in `0..count-1`,
  where `count = max(2, floor(w/20))` (`BusbarNode.tsx:55-76`, `circuitStore.ts:325-327`). On shrink,
  edges whose handle index no longer exists are **re-homed** to the last valid handle
  (`circuitStore.ts:651-671`).
- **Implicit junction buses**: when you wire elements directly together, `connectivity.synthesize`
  merges their terminals into one bus; an unnamed group is named from `Circuit.busNames[fingerprint]`
  or a fresh `bus_<n>` (`connectivity.py:155-173`).
- **Double-click a breaker** toggles `closed` (`BreakerNode.tsx:26-29`); the fuse/recloser/relay
  symbols toggle identically (`ProtectionNodes.tsx:49-52`).
- **Double-click a wire/line** adds a routing point at the click, on the currently-rendered polyline
  so the shape does not change (`EditorCanvas.tsx:197-204` -> `addEdgeWaypoint`,
  `circuitStore.ts:622-650`); **double-clicking a routing dot** removes it (`waypoints.tsx:93-96`).
- **Re-route an existing wire (the "grab" gesture)**: drag a terminal that already holds exactly one
  edge -> that edge's end follows the cursor instead of drawing a new one (`common.tsx:44-64` ->
  `store/grabStore.ts`); the unsplit edge *is* the drag preview (`waypoints.tsx:28-37`). Dropping on
  another terminal calls `reconnectEdgeEnd` (`circuitStore.ts:592-610`): same-node moves keep
  waypoints, cross-node moves drop them. Alt-drag forces a brand-new wire.
- **Grid snapping**: `snapToGrid` (UI store) with a **10 px** grid (`EditorCanvas.tsx:336-338`,
  `snapGrid=[10,10]`); positions snapped via `snapGrid`/`snapPosition` (`circuitStore.ts:329-331`).
  The dotted background is a 20 px grid (`EditorCanvas.tsx:347`).
- **Pan / zoom limits**: `panOnDrag={[1,2]}` (middle/right mouse), `minZoom=0.05`, `maxZoom=4`,
  wheel zoom on, `zoomOnDoubleClick=false` (`EditorCanvas.tsx:335-345`). `Controls` and a
  **`MiniMap pannable zoomable`** are shown (`EditorCanvas.tsx:348-349`).
- **Selection / multi-select / marquee**: `selectionOnDrag` with `SelectionMode.Partial` (a marquee
  picks anything it touches) (`EditorCanvas.tsx:333-334`); store helpers `selectOnly` /
  `selectMany` / `clearSelection` (`circuitStore.ts:678-697`). A multi-selection switches the
  properties panel to `BulkEditor` (`PropertiesPanel.tsx:79-81`).
- **Delete**: Delete **and** Backspace (`EditorCanvas.tsx:339` `deleteKeyCode`).
- **Copy / paste / duplicate**: Ctrl+C / Ctrl+V / Ctrl+D (`EditorCanvas.tsx:246-254`);
  `selectionClipboard` captures selected nodes plus edges whose **both** ends are selected
  (`circuitStore.ts:272-280`); paste re-ids, offsets and collision-renames (`circuitStore.ts:230-269`).
- **Undo / redo**: the zundo `temporal` middleware wraps the circuit store (`circuitStore.ts:461-463`);
  `undo()`/`redo()` are wrapped exports used by the toolbar and Ctrl+Z/Y (`EditorCanvas.tsx:239-245`).
  Granularity is **per gesture** - `beginGesture()`/`endGesture()` bracket a drag, a multi-node move,
  a busbar resize and one waypoint drag, so a whole drag is one undo step (`EditorCanvas.tsx:294-297,
  326-329`; `waypoints.tsx:68-77`; `BusbarNode.tsx:41-44`). Selection changes are **excluded** from
  history (the temporal partialize keeps only document slices; noted in `FUTURE_IMPROVEMENTS.md`
  M2 "selection changes excluded from history").


**Full keyboard shortcut list** (READ - `lib/shortcuts.ts:24-97`; handlers in
`EditorCanvas.tsx:206-275` and `store/uiStore.ts` / `lib/menus.ts`). `Mod` = Ctrl (Cmd on Mac):

| Keys | Action | Keys | Action |
|---|---|---|---|
| `Mod+O` / `Mod+Shift+O` | Open from browser / project file | `S` | Place source |
| `Mod+S` / `Mod+Shift+S` | Save / Save as | `B` | Place busbar (drag to size) |
| `Mod+Alt+S` | Save to file | `T` | Place transformer |
| `Mod+Z` / `Mod+Y` | Undo / Redo (also `Mod+Shift+Z`) | `V` | Place regulator |
| `Mod+X` / `Mod+C` / `Mod+V` | Cut / Copy / Paste | `K` | Place breaker |
| `Mod+D` | Duplicate | `F` / `O` / `Y` | Place fuse / recloser / relay |
| `Delete` / `Backspace` | Delete selection | `L` / `C` | Place load / capacitor |
| `Mod+A` / `Mod+Shift+A` | Select all / none | `G` / `P` / `A` | Place generator / PV / storage |
| `Mod+F` | Find element by name | `W` / `E` | Connect with wires / lines |
| `Mod+=` / `Mod+-` | Zoom in / out | `Esc` | Stop placing / close a menu |
| `Mod+Shift+H` | Fit whole circuit | `Alt+drag` | New wire from an occupied terminal |
| `R` | Rotate selection 90 deg | `Shift+H` / `Shift+V` | Flip horizontal / vertical |
| `Mod+Shift+L` | Clean up layout | Double-click | Add a routing point to a wire/line |
| `F5` | Solve | `?` | Shortcut list |

The Playwright specs assert much of the above; they are the *behavioural* spec to port against
(`frontend/e2e/*.spec.ts`, 20 files).


### B5. Connectivity (`core/connectivity.py`, 160 lines)

**READ** - `synthesize(circuit)` (:72) is a union-find over **terminals** (a `(node, handle)` pair,
key `"node:handle"`, `terminal_key` :31).

Step by step:

1. **Register terminals.** For each node: a busbar registers one canonical terminal
   `(id, "__bus__")`; every other node registers each handle from `node_terminals` (:78-83). Any
   handle on a busbar resolves to the canonical key (`endpoint`, :85-95), so a busbar is **one**
   electrical bus regardless of which of its many handles you use.
2. **Edges.** For each edge, resolve both endpoints by `(node, handle)`; a missing node yields a
   `dangling-edge` error (:100-106). `wire` edges `union(a, b)` (merge); `line` edges only **record**
   their two endpoints (they are series elements, so they do *not* merge) (:107-110).
3. **Groups.** Collect union-find roots -> member lists (:112-115).
4. **Deterministic naming in three passes** (:117-173), processing groups in order of their
   **fingerprint** = lexicographically smallest member key (`min(members)`, :124-125):
   - Pass 1 - groups containing busbars claim the busbar's (sanitized) name; two differently-named
     busbars in one group -> `busbar-name-conflict`; a name already taken -> `duplicate-bus-name`
     (:128-153).
   - Pass 2 - implicit groups claim their persisted `Circuit.busNames[fingerprint]` if still free,
     otherwise defer (:155-163).
   - Pass 3 - deferred groups get a fresh `bus_<n>`, skipping any name already used (:165-173).
5. **Outputs** (`ConnectivityResult`, :57-69): `terminal_bus` (terminal -> name), `node_buses`
   (ordered per terminal t1,t2,...), `line_buses` (edge -> (bus1,bus2)), the `bus_names` map to
   persist back, `issues`, and `all_buses` (sorted set).

**Pseudocode:**

```
dsu = DSU()
for n in nodes: register terminal(s)          # busbar -> one "__bus__" key
for e in edges:
    a = resolve(e.source, e.sourceHandle); b = resolve(e.target, e.targetHandle)
    if a is None or b is None: issue("dangling-edge"); continue
    if e.type == "wire": dsu.union(a, b)
    else: line_endpoints[e.id] = (a, b)
groups = group terminals by dsu.find()
fingerprint[root] = min(member keys)
order = sort(groups, by fingerprint)           # deterministic
pass1: busbar groups -> their name (conflicts -> issues)
pass2: implicit groups -> persisted busNames[fingerprint] if free
pass3: remaining -> "bus_<n>" skipping used names
terminal_bus[t] = name(dsu.find(t)); build node_buses / line_buses
```

**Phase / node handling** (`core/phasing.py`): the editor stores letters (`"A"/"BC"`); `nodes_for`
(:45) turns them into the `.1.2.3` suffix; `phasing_from_suffix` (:53) is the inverse, returning
`None` when the suffix says something letters cannot (a neutral `.0`, a repeat, a node >3), in which
case the importer keeps the raw text. Ground/neutral are *not* modelled as connections in the graph;
they survive as raw `busNodes/nodes1/nodes2` params (module docstring :8-13).

**Edge cases (READ/INFERRED):** islands and floating terminals are *not* handled here - they are
reported later by `validate.py` (`unconnected-terminal`, `island`). Cycles are handled naturally
(union-find is idempotent). A `wire` from a node to itself is refused in the frontend
(`validateConnection`), but the backend would simply union the key with itself (a no-op) -
**INFERRED** from the DSU code; there is no explicit self-edge guard in `connectivity.py`.
Determinism is guaranteed by the fingerprint ordering and the triple-pass naming (:117-125).


### B6. Compiler (`core/compiler.py`, 705 lines)

**READ/RAN.** Entry: `compile_circuit(circuit, shape_dir=None, export=False)` (`compiler.py:160`).
The **same** command list serves both paths: the engine calls
`compile_circuit(circuit, shape_dir=SHAPE_DIR)` (`engine.py:397`) and export calls
`compile_circuit(circuit, export=True)` (`compiler.py:737`). `shape_dir` only decides whether very
long loadshapes become CSV side files (`aux_files`) instead of inline (comment :163-168,
`MAX_INLINE_SHAPE_PTS = 288` at :30). **RAN** - I executed `compile_circuit` / `export_dss` in our
own venv (pydantic 2.13.5 was already present; the compiler does not import opendssdirect) against all
six shipped samples; every one compiled with **zero issues**:

| Sample | nodes | commands |
|---|---:|---:|
| demo-substation | 6 | 10 |
| radial-feeder-der | 8 | 15 |
| ieee-13-bus | 40 | 49 |
| ieee-37-bus | 74 | 81 |
| ieee-34-bus | 116 | 126 |
| ieee-123-bus | 244 | 253 |

**Order of emission** (why this order): definitions must exist before anything references them, and
`new circuit.<name>` must exist before *any* element (OpenDSS has no active circuit until it does):

1. `clear` (:212); `set defaultbasefrequency=60` (:213).
2. **Source(s)** (:216-237): the first becomes `new circuit.<name> ...` (name sanitized, :228);
   extras become `new vsource.<name> ...`.
3. **Loadshapes** (:242-260) - after `new circuit` (needs an active circuit) and before any load/PV
   that references one; inline `mult=(...)` or `mult=(file=...)` plus an `aux_files` entry above 288
   points.
4. **TCC curves** (:266-286): `new tcc_curve.<n> npts=... c_array=(...) t_array=(...)` - before any
   protective device names one; a name clashing with the 10 built-ins is an error.
5. **LineCodes** (:293-339): `new linecode.<n> nphases=... units=... rmatrix=[...|...] xmatrix=[...]`
   (or sequence `r1/x1/r0/x0`), optional `cmatrix`; before any line names one.
6. **Transformers** (:377-413), **Regulators** (:419-454), **Lines** (:456-494), **Breakers**
   (:496-507), **Fuses/Reclosers/Relays** (:546-590), **Loads** (:592-610), **Capacitors** (:612-627),
   **Generators** (:629-646), **PV** (:648-673), **Storage** (:675-703), then **passthrough**
   (:705-718), then voltage bases (:720-729).

**Representative emitted line per type** (RAN - from the demo and IEEE-13 samples):

```
new circuit.demo_substation basekv=115 pu=1 angle=0 phases=3 bus1=bus_3 mvasc3=2000 mvasc1=2100
new transformer.t1 phases=3 windings=2 buses=(bus_3, main_12kv) conns=(delta, wye) kvs=(115, 12.47) kvas=(10000, 10000) xhl=8 %loadloss=0.5
new transformer.reg1 phases=1 windings=2 buses=(650.1, rg60.1) conns=(wye, wye) kvs=(2.4, 2.4) kvas=(1666, 1666) xhl=0.01 %loadloss=0.01
new regcontrol.reg1 transformer=reg1 winding=2 vreg=122 band=2 ptratio=20 ctprim=700 R=3 X=9 maxtapchange=16
new line.671680 bus1=671.1.2.3 bus2=680.1.2.3 phases=3 linecode=mtx601 length=1000 units=ft normamps=400
new line.ln1 bus1=bus_1 bus2=bus_2 phases=3 r1=0.12 x1=0.38 r0=0.4 x0=1.2 length=0.8 units=km normamps=400
new line.brk1 bus1=main_12kv bus2=bus_1 phases=3 switch=yes normamps=600
new load.feeder_load bus1=bus_2 phases=3 conn=wye kv=12.47 kw=2000 pf=0.95 model=1 vminpu=0.85
new capacitor.<n>  bus1=<bus> phases=<1..3> conn=<wye|delta> kv=<..> kvar=<..> [numsteps=<..>]
new generator.<n>  bus1=<bus> phases=<1..3> conn=<wye|delta> kv=<..> kw=<..> pf=<..> model=<1|3> [vpu=<..>]
new pvsystem.<n>   bus1=<bus> phases=<1..3> conn=<wye|delta> kv=<..> kva=<..> pmpp=<..> pf=<..> irradiance=<..> temperature=25 %cutin=0.1 %cutout=0.1 effcurve=pv_eff_default p-tcurve=pv_pt_default
new storage.<n>    bus1=<bus> phases=<1..3> conn=<wye|delta> kv=<..> kwrated=<..> kwhrated=<..> %effcharge=<..> %effdischarge=<..> %reserve=<..> %stored=<..> dispmode=<follow|default>
new fuse.<n>     monitoredobj=line.<n> monitoredterm=1 switchedobj=line.<n> switchedterm=1 fusecurve=<tlink|klink> ratedcurrent=<..> delay=<..>
new recloser.<n> monitoredobj=line.<n> monitoredterm=1 switchedobj=line.<n> switchedterm=1 phasefast=<..> phasedelayed=<..> phasetrip=<..> groundtrip=<..> numfast=<..> shots=<..> delay=<..> [groundfast=.. grounddelayed=..]
new relay.<n>    monitoredobj=line.<n> monitoredterm=1 switchedobj=line.<n> switchedterm=1 type=current phasecurve=<..> phasetrip=<..> delay=<..> [groundcurve=.. groundtrip=..]
set voltagebases=[12.47, 115]
calcvoltagebases
```


**RAN** - the full emitted `.dss` for the demo sample (a reference fixture for C5 golden tests):

```
// demo-substation - exported by opendss-designer
// Compile this file with OpenDSS / OpenDSSDirect, then: solve

clear
set defaultbasefrequency=60
new circuit.demo_substation basekv=115 pu=1 angle=0 phases=3 bus1=bus_3 mvasc3=2000 mvasc1=2100
new transformer.t1 phases=3 windings=2 buses=(bus_3, main_12kv) conns=(delta, wye) kvs=(115, 12.47) kvas=(10000, 10000) xhl=8 %loadloss=0.5
new line.ln1 bus1=bus_1 bus2=bus_2 phases=3 r1=0.12 x1=0.38 r0=0.4 x0=1.2 length=0.8 units=km normamps=400
new line.brk1 bus1=main_12kv bus2=bus_1 phases=3 switch=yes normamps=600
new load.feeder_load bus1=bus_2 phases=3 conn=wye kv=12.47 kw=2000 pf=0.95 model=1 vminpu=0.85
new load.station_load bus1=main_12kv phases=3 conn=wye kv=12.47 kw=400 pf=0.9 model=1 vminpu=0.85
set voltagebases=[12.47, 115]
calcvoltagebases

set mode=snapshot
solve
```

- **Breaker / Switch / Fuse / Recloser / Relay -> OpenDSS**: each is a **`Line` with `switch=yes`** (the
  power element the diagram wires into and that results map to) plus, for the protective devices, a
  **control object** (`Fuse`/`Recloser`/`Relay`) watching it (`protective_switch` :513-525;
  `monitors()` :542-544). A plain breaker is `Line ... switch=yes normamps=...` with no control. An
  imported switch keeps its own impedance via `_switch_impedance` (:126-139), emitted only when the
  file supplied it. **No `Monitor` object is emitted for a plain breaker** - the `monitoredobj=` /
  `switchedobj=` pair belongs to the protective controls.
- **Open / closed state**: an open breaker emits `open line.<n> term=1` (:506-507). A blown fuse or
  open recloser/relay emits **`disable <ctrl>.<n>` then `open line.<n> term=1`**, in that order - the
  comment :527-536 explains the order is load-bearing (and that the obvious `action=open` variant
  aborts the Linux engine build of OpenDSS).
- **Regulators**: emitted as an **equal-ratio 2-winding transformer + its `RegControl`** under **one**
  name (:415-454); `ptratio` defaults to `kv*1000/sqrt(3) / 120` for 3-phase (:445-448).
- **Voltage bases**: every declared kV (source `basekv`, busbar `basekv`, every winding `kv`,
  load/cap/gen/pv/storage `kv`) is collected into `kv_bases` and emitted sorted as
  `set voltagebases=[...]` then `calcvoltagebases` (:720-729).
- **Solve settings**: the compiler emits none beyond `defaultbasefrequency`; the **engine** adds
  `set mode=snapshot` + `solve` (`engine.py:415-416`), and `export_dss` appends the same two lines
  plus a header/footer (`compiler.py:749-759`).
- **Name escaping**: `sanitize_name` (lowercase; non `[a-z0-9_]` -> `_`); a collision after
  sanitizing is a hard `duplicate-name` error (:181-186).


### B7. Engine (`core/engine.py`, 709 lines)

**READ.** The OpenDSS C library is a process-wide singleton, so **all** engine access runs on one
long-lived, pre-initialized thread (`_dss_executor = ThreadPoolExecutor(max_workers=1)`,
`engine.py:82-83`; every entry point decorated `@on_engine_thread`, :101). Each solve is a **full
rebuild** from the circuit JSON - no engine state persists between requests (module docstring :1-7).

**Snapshot solve** (`solve(circuit)`, :396):

1. `compile_circuit(circuit, shape_dir=SHAPE_DIR)` (:397); combine `limit_issues` + compile issues;
   if any `severity == "error"` -> return `{converged: False, ...}` without touching the engine
   (:399-401).
2. `_ensure_init()`, `_write_aux_files(compiled)`, `_run_commands(...)` build the circuit (:404-407).
3. `set mode=snapshot` then `solve` (:415-416); `converged = dss.Solution.Converged()`,
   `iterations = dss.Solution.Iterations()` (:417-418).
4. On success: extract buses + elements + total losses; else emit a `not-converged` error (:433-436).

**Per-bus voltages** (`_extract_buses`, :287-301): iterate `dss.Circuit.AllBusNames()`, `SetActiveBus`,
then `dss.Bus.puVmagAngle()` (a flat `[mag,ang,mag,ang,...]`, split into `vmags[0::2]` and angles
`[1::2]`), `dss.Bus.kVBase()` (line-to-neutral) and `dss.Bus.Nodes()`. Returns **per-phase pu**
magnitudes + angles, `vminPu`, `vmaxPu`, `kvBase`, `nodes`.

**Per-element loading / flow / losses** (`_extract_elements`, :304-346): for every element in
`element_map`, `dss.Circuit.SetActiveElement(full_name)`, then:

- `dss.CktElement.CurrentsMagAng()` -> terminal-1 phase amps `[0 : 2*nphases : 2]`;
- `dss.CktElement.Powers()` -> `kw = sum(powers[0::2])`, `kvar = sum(powers[1::2])` (terminal 1);
- `dss.CktElement.NumConductors()`, `dss.CktElement.NodeOrder()` (names each current by its phase);
- `loadingPct = 100 * max(t1_amps) / dss.CktElement.NormalAmps()`, with `overload` added when >= 100
  (:325-328);
- `lossKw`/`lossKvar` from `dss.CktElement.Losses()` **only for `line.` and `transformer.`** - for
  shunt elements `Losses()` is an injection, not a network loss (:329-333, :343-344).

Total losses come from `dss.Circuit.Losses()` (:425-426).

**Failure / non-convergence**: an issue is appended, `converged=False` is returned, and the frontend's
`Solve` button is disabled anyway while any error-severity issue exists (`Toolbar.tsx:26,62,66-67`).

Also present (same engine, not needed for a first port): `solve_timeseries` (:529, daily/yearly loop
with min/max envelope downsampling), `estimate_timeseries_cost` (:473), `fault_study` (:752,
`mode=faultstudy` -> per-bus Zsc1/Zsc0 and 3-phase/1-phase fault currents), and `_bus_distances`
(:353, shortest km from source, used by the voltage-profile plot).

**Duplicate vs. NEW relative to our `CircuitSession` (A4):**

- **DUPLICATE** (we already have, or will have after the in-flight rebuild): building a circuit from
  the drawing/script into the engine; `solve`; **per-bus pu voltages** (`get_compact_voltages`);
  per-bus min/max and violation flags (`get_violations`); regulator tap read/write.
- **NEW capability we lack today**: **per-element currents, kW/kvar power flow, `%loading` (with an
  `overload` flag) and per-element kW/kvar losses**, plus **total system losses** as a structured
  value. `CircuitSession.solve()` (:136) returns only a 4-key summary
  (`converged/iterations/total_load_kw/losses_kw`), and `list_elements`/`inspect_element` expose no
  flows. This is the one engine feature a designer overlay genuinely needs and that we must add to
  `CircuitSession` (proposal in C4).


### B8. Violations and overlays

**Thresholds** (READ):

- Undervoltage: `vminPu < 0.95`; Overvoltage: `vmaxPu > 1.05` - set **in the engine**
  (`core/engine.py:428-431`) and again as **literal colours** in the badge
  (`frontend/src/components/nodes/common.tsx:223`: `v < 0.95` blue, `v > 1.05` red, else green).
- Overload: `loadingPct >= 100` adds the `overload` flag (`core/engine.py:327`).

These are **hardcoded**, not configurable (no settings entry for them was found; the only
configurable colours are the *phases* overlay palette, `Dialogs.tsx` / `uiStore` `phasePalette`). Our
single source is `core/models.py:12-15` (`V_VIOLATION_LOW/HIGH`) - a port must use that, per AGENTS.md
rule 3.

**Overlay rendering** (READ):

- **Overlay modes** (`resultsStore.ts:7`): `voltage | loading | power | fault | phases | off`; selected
  from the toolbar (`Toolbar.tsx:104-116`).
- **Bus voltage labels**: `VoltageBadge`/`VBadgeInner` (`common.tsx:200-229`) - a pill with
  `v.toFixed(3) pu`, coloured by the thresholds above, naming the weakest phase on an unbalanced bus.
- **Loading**: `PieBadge`/`LoadingPie` - a pie whose colour comes from `loadingColor(pct)`
  (`lib/colorScale.ts`) plus `pct.toFixed(0)%` (`common.tsx:272-294`).
- **Power-flow labels**: `ElementBadge` shows `kw` under the power overlay (`common.tsx:290-291`);
  line edges show `kw / kvar` (`LineEdge.tsx:34-36`).
- **Line colouring**: by loading (`loadingColor`), by phase (`phaseColor`), or neutral under the power
  overlay (`LineEdge.tsx:20-38`).
- **Status-bar losses readout**: `StatusLine` in `BottomPanel.tsx:41-68` -
  `Converged in N iteration(s) - losses X.X kW`, dimmed when stale.

**Keying results back to nodes/edges** (READ): the solve result carries `nodeBuses` (node id -> ordered
bus names), `lineBuses` (edge id -> [b1,b2]) and `busNames`, all produced by `connectivity`
(`engine.py:446-448`). `busForNode` maps a node id -> its first bus (`resultsStore.ts:159-164`);
`elementForId` maps a diagram id -> the element result (`:166-172`); keys come from the compiler's
`element_map` (full OpenDSS name -> diagram id, `compiler.py:187`). A line edge finds its element by
`Object.values(result.elements).find(e => e.id === props.id)` (`LineEdge.tsx:17-19`).

**Cleared when the circuit changes** (READ): every store mutation calls `markStale()`
(`circuitStore.ts:486-618` passim), which sets `stale:true` and **nulls** `fault`, `timeseries`,
`tsIndex`, `scrubResult`, `tsError` and `protectionIssues` (`resultsStore.ts:129-131`). Overlays then
render dimmed (opacity 0.5 / 0.35) until re-solved; the phases overlay is *not* a solve result and is
refreshed by the validation pass instead (`resultsStore.ts:19-23`).


### B9. Validation - every live rule

**READ** - `core/validate.py` (plus `connectivity.py` issues, plus a small set copied from the
compiler). Live validation runs on a **debounced** circuit-change timer (`App.tsx:29-57`, 400 ms) and
via `/api/validate`; `phase_map` is shipped alongside for the phases overlay (`validate.py:250-256`).
A rule's `nodeId`/`edgeId` is what gets the halo (`BottomPanel.tsx:83-87`). **Solve is disabled while
any issue has `severity === "error"`** (`Toolbar.tsx:26,62`).

| # | Code | Sev | Trigger | Message | Subject |
|---|---|---|---|---|---|
| 1 | `limit-nodes` | error | nodes > plan cap | "This circuit has N elements; {plan} is limited to M..." (:206-211) | none |
| 2 | `limit-edges` | error | edges > cap | "...connections; {plan} is limited to M." (:212-216) | none |
| 3 | `limit-shapes` | error | shapes > cap | "...defines N shapes; {plan} is limited to M." (:217-221) | none |
| 4 | `limit-shape-points` | error | a shape > cap | "Loadshape 'X' has N points; ..." (:226-231) | none |
| 5 | `limit-total-shape-points` | error | sum of points > cap | "The shapes ... total N points; ..." (:232-236) | none |
| 6 | `duplicate-name` | error | two elements sanitize to one OpenDSS name (`compiler.py:183`, via `COMPILER_CHECKS`) | "Two elements share the OpenDSS name 'x.y'..." | node |
| 7 | `dangling-edge` | error | an edge endpoint names a missing node (`connectivity.py:103`) | (dangling edge) | edge |
| 8 | `busbar-name-conflict` | error | merged busbars have different names (`connectivity.py:141`) | "Busbars named X, Y are wired together; merged busbars must share one name." | node |
| 9 | `duplicate-bus-name` | error | two separate buses resolve to one name (`connectivity.py:148`) | "Two separate buses resolve to the same name 'n' ..." | node |
| 10 | `no-source` | error | no `vsource` (`validate.py:274`) | "Add a source (Vsource) to solve the circuit." | none |
| 11 | `unconnected-terminal` | error | a non-busbar terminal in no edge (:291-300) | "{Type} 'label' terminal tN is not connected." | node |
| 12 | `island` | warning | element not reachable from source (:302-338) | "'label' is not electrically connected to the source." | node |
| 13 | `phase-count-mismatch` | error | `phases` > pinned `phasing` letters (:133-138, :164-169) | "'label' is set to N phases but pinned to only K (A-B)." | node/edge |
| 14 | `phase-mismatch` | warning | element wants a phase its bus never carries (:145-156, :171-182) | "'label' connects to phase(s) X, which bus 'b' does not carry..." | node/edge |
| 15 | `missing-loadshape` | error | references an undefined shape (:349-354) | "'label' references loadshape 'X', which is not defined..." | node |
| 16 | `shape-kind-mismatch` | warning | e.g. a load follows an irradiance shape (:356-363) | "'label' (type) follows 'X', which is a Y shape, not a Z shape." | node |
| 17 | `empty-loadshape` | warning | a shape has <2 points (:364-368) | "Loadshape 'X' has fewer than 2 points." | none |
| 18 | `linecode-phases` | error | line `phases` != its code's `nphases` (:375-394) | "Line 'L' is N-phase but its line code 'C' is K-phase." | edge |
| 19 | `kv-mismatch` | warning | two elements on one bus declare kV differing >1% (:407-447) | "Bus 'b': 'A' declares X kV but 'B' declares Y kV." | node |

The `phase-mismatch` walk (`phases_available`, `validate.py:27-88`) relaxes outward from the sources
over wires, lines and 2-terminal devices; it skips buses it never reaches (islands are reported
separately, :288-291). A transformer re-establishes a fresh phase set on each winding (:58-65).

**Findings from other phases (not part of the debounced live set but shown in the same Problems
panel):** `protection.py` emits `pickup-above-fault`, `miscoordination`, `interrupting-duty` (all
warnings, :426,445,463) after a protection study; the engine emits `not-converged`, `solve-failed`,
`dss-error` (errors) and `passthrough` (warning, `engine.py:263,270,420,434`), and `passthrough.py:216`
emits `passthrough` warnings. The Problems list concatenates live issues and protection issues
(`BottomPanel.tsx:71-92`), and clicking a row selects (locates) the subject on the diagram.


### B10. Importer and auto-layout (`core/importer.py`, 767 lines)

**READ** - public entries `import_dss(text)` (:214) and `import_dss_files(files)` (:220). It does
**not** hand-parse; it compiles the file(s) with OpenDSS's own parser and reads the model back, so
continuations, abbreviations, `like=`, redirects and case all just work (module docstring :1-7).

**How a `.dss` is read back:**

1. **Sanitize every uploaded file** (`_sanitize_dss_text`, :137): rewrite every file reference to its
   **basename** (path-traversal cannot survive that), comment out script verbs
   (`save/export/show/plot/fileedit/cd/...`, `_FORBIDDEN` :99) and `set datapath/editor` / `dll`
   directives; a `redirect`/`compile`/`buscoords` target that was **not uploaded** is a hard
   `ImportFailure` (except `buscoords`/`latloncoords`, which are cosmetic - a warning) (:183-199).
2. **Find the main file** = the one containing `New Circuit` (`_find_main`, :87-94).
3. Write all files to a temp dir, `dss.Text.Command("clear")`, then
   `dss.Text.Command('compile "<tmp>/<main>"')` (:247-255). Multi-file selection works because all
   companions are placed in the same temp dir and the redirects resolve to basenames.
4. `_read_model_back(warnings)` (:460) walks the engine and builds `CircuitNode`/`CircuitEdge`.

**OpenDSSDirect calls used for read-back** (READ): typed iterators `dss.Vsources.First()/Next()` (:511),
`dss.RegControls.First()/Next()` (:535), `dss.Transformers.*` with `dss.Transformers.Wdg(w)`
(:551-612), `dss.Lines.First()/Next()` (:624), `dss.Loads.*` (:704), `dss.Capacitors.*` (:729),
`dss.Generators.*` (:748), `dss.PVsystems.*` (:766), `dss.Storages.*` (:791); definitions
`dss.LineCodes.*` (:428) and `dss.LoadShape.*` (:494); and, for classes the typed API skips when they
are disabled, **property queries** `dss.Text.Command("? <obj>.<prop>")` plus `dss.Text.Result()`
(`_prop`, :284), plus `dss.ActiveClass.AllNames()` for `tcc_curve` (:298) and
`dss.Fuses/Reclosers/Relays.AllNames()` (`_all_of_class`, :326-342) so a blown fuse still imports.

**OpenDSS element -> designer node/edge mapping** (READ in `_read_model_back`):

| OpenDSS object | Designer result |
|---|---|
| `Vsource` | `vsource` node, wired to a `busbar` (:521-530) |
| `Transformer` (2 or 3 windings) | `transformer` node; **if a `RegControl` acts on it -> `regulator`** (:578-609) |
| `Line` with `IsSwitch` | `breaker` node, or the protective device that switches it: `fuse`/`recloser`/`relay` derived from the control (`_read_protection` :345-401, :630-652) |
| `Line` (not a switch) | a `line` **edge** between two `busbar`s (:653-701) |
| `Load` | `load` node (:704-726) |
| `Capacitor` (shunt) | `capacitor` node (:729-745) |
| `Generator` | `generator` node (:748-763) |
| `PVSystem` | `pvsystem` node (:766-788) |
| `Storage` | `storage` node (:791-823) |
| `LineCode` | a `Circuit.lineCodes` entry (only ones a line uses, :422-441, :832-837) |
| `LoadShape` | a `Circuit.loadShapes` entry (:494-503) |
| `TCC_Curve` | a `Circuit.tccCurves` entry (user curves only, `_read_tcc_curves` :291-311) |
| each bus name | a `busbar` node, width 200, wired to the elements' terminals (`busbar_for` :474-481) |

**Unsupported classes**: every `dss.Circuit.AllElementNames()` whose prefix is not in
`SUPPORTED_PREFIXES` (:31-34) goes into the `unsupported` list (:826-828), and is then **kept
verbatim** in the circuit's `passthrough` (with the file's comments) rather than dropped
(`_keep_passthrough`, :269-281; `core/passthrough.py`). A 4+ winding transformer and a series
capacitor are reported unsupported. So the answer is **neither dropped nor fatal - a verbatim
passthrough entry that still runs in solves when safe and is re-exported.**

**Placement from the file**: `_apply_bus_coords` (:847-868) reads `Bus.X()/Y()` for buses with
`Coorddefined()`, normalizes into a 1800x1200 canvas (`_LAYOUT_W/_LAYOUT_H`, :37) and flips y (map ->
screen), snapped to 10 px. If fewer than two buses have coords, **no** positions are set and the
frontend auto-layouts.


**Hierarchical auto-layout** (`frontend/src/lib/layout.ts:140 autoLayout(circuit, {direction})`,
**dagre**; also called from `lib/fileActions.ts:232` right after an import, and from
"Arrange -> Clean up" via :338). It mutates the circuit in place.

Constants (`layout.ts:7-43`): `SLOT = 80` (horizontal pitch of hanging devices / spread devices),
`BUS_MARGIN = 20`, `MIN_BUS_W = 120`, `HANG_GAP = 40`, `HANG_ROW_H = HANG_GAP + load.h + 30 = 130`,
`COMPACT_BUS_W = 60`; dagre `nodesep=40`, `ranksep=60` (top-bottom) or `80` (left-right); all
positions snapped to a 10 px grid.

```
autoLayout(circuit, direction='TB'):
  dist = BFS hop-distance of every node from the nearest vsource
  oriented = each edge pointed the way power flows
             (lower dist -> higher; else t1 side upstream; shunts point down)
  hung  = shunt devices (load/cap/gen/pv/storage) each having exactly ONE busbar neighbour
  prepareNodes: clear rotation/flip/compact; LR -> series devices rotated 270;
                mark pass-through bars compact
  dagre pass 1 (only to learn above/below neighbours):
     graph rankdir=direction; node size = box (+ HANG_ROW_H if it has a hanging row)
     set edges = oriented minus hung edges; dagre.layout(); write positions
  sizeBusbars: width = snap(max(120, max(above,below,1)*80 + 40)); compact bar = 60
  dagre pass 2 (with real widths + hanging row height); write positions
  spreadDevicesBetweenBuses: series devices centred between their buses, fanned out
  centerSourcesAboveBuses: each vsource placed 120 px above its bus, centred
  separateOverlaps: any two boxes <20 px apart pushed right (hanging rows follow)
  arrangeBelowBusbars: lay hanging devices in one even row under the bar; route wires orthogonally
  assignUpwardHandles: connections arriving from above take the top-row handle nearest their x
```

A "pass-through" bar (two connections, nothing hanging - most buses on an imported feeder) is drawn
short and unlabelled (`isPassThrough`, `layout.ts:199-212`), with a `compact` checkbox to undo it. A
second engine (ELK, `lib/elkLayout.ts`) offers an alternative right-angle-routed layout.

**What is LOST on an import -> export round trip** (READ/INFERRED): the drawing geometry itself
(positions and busbar widths are re-derived), element **ordering** in the file, the original
`RegControl` **name** (it is re-emitted under the transformer's name, `importer.py:596-606`), and any
connection the letters cannot spell (kept only as raw `busNodes/nodes1/nodes2`, `phasing.py:8-13`).
What is **not** lost: unmodelled elements (monitors, energy meters, reactors, 4-winding
transformers, XY curves...) and file comments are preserved verbatim in `passthrough`/`comments` and
re-emitted (`compiler.py:705-718`, `export_dss` header/footer :734-760). `CHANGELOG.md` ("Nothing in
an imported file is lost any more") documents this as a deliberate fix.


### B11. Properties panel and spreadsheet

**READ** - field definitions live once in `frontend/src/lib/fields.tsx:39-207` (`FIELDS`), rendered by
both the properties panel and the spreadsheet via the shared `FieldInput` (`fields.tsx:343-410`).
`Field.kind` is one of `number | text | select | checkbox | loadshape | curve | phasing`; a `showIf`
hides a field conditionally (properties panel only, `fields.tsx:21-24`).

**Every editable field per type** (key - label (unit), kind; [enum options]):

| Type | Fields |
|---|---|
| `vsource` | name (text); basekv (kV); pu; angle (deg); phases [1,2,3]; phasing; mvasc3 (MVA); mvasc1 (MVA) |
| `busbar` | name; basekv (kV); compact (checkbox) |
| `load` | name; kv; kw; pf; phases; phasing; conn [wye,delta]; model [1,2,3,4,5]; loadshape (shape dropdown) |
| `breaker` | name; closed (checkbox); normamps (A); interruptingka (kA); phases; phasing |
| `line` | name; length; units [km,m,mi,kft,ft]; r1/x1/r0/x0 (ohm/unit, hidden when a line code is set); normamps (A); phases; phasing |
| `transformer` | name; phases [1,3]; phasing; xhl (%); xht/xlt (% - 3-winding only, `showIf`); pctloadloss (%); plus a winding list (kv/kva/conn per winding, add/remove tertiary) |
| `regulator` | name; phases [1,3]; phasing; kv; kva; conn; vreg (V, 120 base); band (V); ptratio; ctprim (A); r (V); x (V); maxtapchange |
| `fuse` | name; closed ("Intact"); ratedcurrent (A); fusecurve [tlink,klink]; delay (s); normamps (A); interruptingka (kA); phases; phasing |
| `recloser` | name; closed; phasetrip/groundtrip (A); phasefast/phasedelayed [a,d,tlink,klink]; groundfast/grounddelayed [same + none]; numfast; shots; delay (s); normamps; interruptingka; phases; phasing |
| `relay` | name; closed; phasetrip (A); phasecurve [mod_inv,very_inv,ext_inv,definite]; groundtrip (A); groundcurve [same + none]; delay (s); normamps; interruptingka; phases; phasing |
| `capacitor` | name; kv; kvar; phases; phasing; conn [wye,delta]; numsteps |
| `generator` | name; kv; kw; pf; phases; phasing; conn; model [1,3]; vpu (PV mode) |
| `pvsystem` | name; kv; kva; pmpp; pf; irradiance (pu); phases; phasing; conn; loadshape (irradiance kind) |
| `storage` | name; kv; kwrated; kwhrated; soc (%); reserve (%); effcharge/effdischarge (%); phases; phasing; conn; dispatch [follow,default]; loadshape (any kind); dischargetrigger; chargetrigger |

**Defaults** are in `lib/defaults.ts:9-77` (e.g. load `{kv:12.47, kw:1000, pf:0.95, phases:3,
conn:'wye', model:1}`; line `{length:1, units:'km', r1:0.12, x1:0.38, r0:0.4, x0:1.2, normamps:400,
phases:3}`). **Constraints / validation**: mostly client-side minimums (e.g. `numsteps` clamped 1..100
in the compiler, `phase_count` clamped 1..3 in `phasing.py:67-79`); all schema-level limits in
`model.py:17-26`; structural rules in B9. The `phasing` picker (`fields.tsx:291-310`) offers
`(default)/A/B/C/A-B/B-C/A-C/A-B-C` and shows an "(as imported)" option for a connection the letters
cannot spell.

**Element spreadsheet** (`BottomPanel.tsx:96-264`): one tab per type (Sources, Busbars, Transformers,
Regulators, Lines, Breakers, Fuses, Reclosers, Relays, Loads, Capacitors, Generators, PV systems,
Storage - `TYPE_TABS` :23-39). Columns are that type's `FIELDS` (a transformer adds flattened winding
columns `W1/W2/W3 kv|kVA|conn`, `fields.tsx:209-215`). Cells are editable; the **fill-down handle**
appears on the focused cell and drags a value through the rows (`startFill`, :135-168, "Excel-style").
A **filter bar** accepts `name`, `kw>100`, `kv=4.16`, `loadshape:day`, `phasing=B`
(`matchesFilter`, `lib/selection.ts:133-155`), with a **Select matching** button that turns the rows
into a canvas selection for bulk editing. Every cell commits through `updateNodeParams` /
`updateEdgeParams` (`BottomPanel.tsx:129-133`) - i.e. **the store remains the single source of truth**;
the table is a view.

**Bus-results table** (read-only, `BusesTable`, `BottomPanel.tsx:266-298`) - after a solve: columns
**Bus | kV base (LN) | V min (pu) | V max (pu) | Nodes | Status**, where Status shows the violation or
`ok`, dimmed when stale. The **Losses** tab (:300-357) lists series-element kW/kvar losses and % of
total with a **locate-on-diagram button** (`.bp-locate`, :326-335) that calls
`selectOnly('edge'|'node', id)`; the element tables carry the same button (:228-234).


### B12. State architecture

**READ** - four zustand stores; the circuit store is the canonical model.

- **`store/circuitStore.ts` (1025)** - the document: `nodes`, `edges`, `busNames`, `loadShapes`,
  `tccCurves`, `lineCodes`, `passthrough`, `comments`, plus editing state `placementType`,
  `connectMode`, `dirty`, `projectId`, and **every mutation** (`onNodesChange/onEdgesChange/onConnect/
  addNodeAt/addBusbarAt/updateNodeParams/setTransformerWindings/updateEdgeParams/reconnectEdgeEnd/
  setEdgeWaypoints/addEdgeWaypoint/setBusbarWidth/...`, :34-96). Undo is the zundo `temporal` wrapper
  (:461-463). Selection is stored on the nodes/edges (`selected`) but **excluded from history**.
- **`store/resultsStore.ts` (158)** - everything derived from a solve: `result`, `fault`, `stale`,
  `solving`, `overlay`, `issues`, `phases`, `protectionIssues`, `flash`, `autoSolve`, `analysisMode`,
  `tsIndex`/`scrubResult`, `timeseries`/`tsRunning`/`tsProgress`/`tsAbort`/`tsError`. Exports derived
  selectors: `activeResult` (:145), `activeStale` (:154), `busForNode` (:159), `elementForId` (:166).
- **`store/uiStore.ts` (143)** - grid on/off, snap, theme, dialog, panel open/closed, layout
  direction, linked file handle, phase palette (persisted prefs).
- **`store/grabStore.ts` (177)** - the transient re-route gesture (not document state).

**Derived data**: `toCircuitJSON`/`fromCircuitJSON` (`circuitStore.ts:393-459`) convert between the
live store and the wire format. Validation is a debounced effect in `App.tsx:22-58`
(`api.validate(toCircuitJSON(state))` -> `setIssues`/`setPhases`, and auto-solve on a clean circuit).
Solving is `lib/solve.ts`. Layout is applied by `applyLayout` after `autoLayout(...)`
(`fileActions.ts:338-357`).

**Persisted**: the circuit is autosaved to browser storage (IndexedDB via `lib/localStore.ts`,
`App.tsx:60-114`) and to a project library; UI prefs (grid, theme, panel sizes) go to `localStorage`.

**Qt translation implication (INFERRED, carried into C2)**: keep the same split - one **document
model** (the drawing) as the single source of truth, a **separate results structure**, and a thin UI
state (grid/snap/active dock). In Qt this becomes an item model for elements plus a results table
model, with `QGraphicsScene` rendering *from* the model and writing edits *back* to it, and
`QUndoStack` mirroring what zundo does. The web-only parts (browser autosave, `beforeunload` guard,
project library in IndexedDB) are replaced by normal Qt file save/open.

### B13. Tests, samples, docs

**READ** - 26 backend pytest files (test-function counts from `Select-String '^def test_'`). These are
the **acceptance spec** for a port:

| File | # | Pins |
|---|---:|---|
| `test_connectivity.py` | 10 | terminal->bus synthesis, bus naming, conflicts |
| `test_compiler.py` | 9 | emitted command text per element / ordering |
| `test_import_roundtrip.py` | 9 | `.dss` import then re-export fidelity |
| `test_phasing.py` | 19 | letters <-> node suffixes, defaults, round trip |
| `test_line_codes.py` / `test_linecodes.py` | 11 / 4 | line-code matrices vs sequence values |
| `test_tcc.py` | 30 | curve parsing, coordination, built-in curves |
| `test_protection.py` | 10 | fuse/recloser/relay study rules |
| `test_passthrough.py` | 9 | unmodelled elements kept + re-emitted |
| `test_regulator.py` / `test_three_winding.py` | 4 / 7 | regulator = transformer+RegControl; 3-winding |
| `test_ieee_feeders.py` + `ieee_feeders.py` | 7 | the IEEE 13/34/37/123 feeders import & solve |
| `test_timeseries.py` | 7 | daily/yearly loop, envelope |
| `test_analysis.py` | 3 | graph data prep |
| `test_schema_fixture.py` | 4 | JSON schema vs `types/circuit.ts` drift guard |
| `test_validate_kv.py` / `test_validate_shapes.py` | 3 / 3 | single validation rules |
| `test_solve_smoke.py` | 4 | end-to-end solve smoke |
| `test_worker_contract.py` | 16 | API/hosted-contract behaviour |
| `test_api_hardening.py` | 56 | hostile/malformed payloads |
| `test_engine_thread_fp.py` | 2 | engine-thread FP-trap quirk |
| `test_m5_spikes.py` / `test_nrel.py` / `test_irradiance.py` | 5/6/6 | DER + data-source spikes |
| `test_packaging.py` | 3 | wheel/static bundle |

**Frontend tests**: 11 vitest files (`lib/*.test.ts`, `store/*.test.ts`) + 20 Playwright e2e specs
(`frontend/e2e/*.spec.ts`) covering placement, wiring/reroute, waypoints, alignment, phasing, theme,
library, save-file, timeseries, TCC, split-line, cleanup and passthrough. **RAN** - I did not run
`pytest` or Playwright (that would need the designer's own dependency set); I *did* run the compiler
against all six samples (B6).

**Sample circuits shipped** (`src/opendss_designer/samples/`): `demo-substation`,
`radial-feeder-der`, `ieee-13-bus`, `ieee-37-bus`, `ieee-34-bus`, `ieee-123-bus` (`.oneline.json`);
`tests/fixtures/` also carries the raw IEEE `.dss` for the 13/34/37/123 buses plus
published-voltage CSVs.

**CHANGELOG.md** (468 lines) - key edge cases already fixed and worth porting deliberately: fill-down
/ bulk edits, split-line, "nothing in an imported file is lost" (passthrough), ground-fault
coordination, three-winding transformers, phase pinning (bug: breakers and devices hard-coded phase
A and islanded pinned laterals), and line labels only dimming under the loading/power overlays when
stale. **FUTURE_IMPROVEMENTS.md** (410 lines) - milestones M1 to M10; the **M10+ target: compete with
commercial distribution planning tools.** Known gaps called out: true LineCode round-trip (M7),
regulation/protection (M6), DER + time series (M5), hosted service.


### B14. Licence and dependencies

**Licence (READ `LICENSE`, `NOTICE`, `pyproject.toml`)** - in my own words:

- `LICENSE` is the **full text of the GNU Affero General Public License v3** (544 lines). The
  "Affero" part is the one that matters: AGPL was written for software used over a network. Unlike
  GPL, it adds an obligation that survives ordinary distribution - if you run a **modified** version
  and let **other people use it over a network**, you must offer those users the corresponding
  source of your modified version. Running an unmodified copy for yourself or your own organisation
  carries no such obligation.
- `NOTICE` (34 lines) is the author's plain-language statement: copyright **(C) 2026 Ryan Sparks**,
  AGPL-3.0-or-later; use for anything including commercial work at no cost; the one obligation is
  source availability to network users of a modified version; the intent is that the tool stays
  free and self-hostable, while a modified closed fork cannot be offered as a competing hosted
  service. It also records that **releases up to and including 0.2.0 were MIT** and that the change
  applies **from 0.3.0 onward**, and that "if the AGPL is genuinely incompatible with your situation,
  open an issue".
- `pyproject.toml` declares `license = { text = "AGPL-3.0-or-later" }`; `frontend/package.json`
  declares `"license": "AGPL-3.0-or-later"`.

**Position for us (INFERRED, and the reason this report quotes only short excerpts):** an original
Python/Qt implementation of the same behaviour is a different work and does not inherit the AGPL. The
risk is contamination - pasting their code, comments, or SVG markup into our tree. So: no verbatim
code, no copied comments, and the ANSI/IEEE symbol geometry in B3 is **specification** (which any
one-line standard defines) that we redraw ourselves with `QPainter`, exactly as the existing audit
doc already requires ("our own vector art - no ETAP or proprietary artwork is copied",
`docs/investigations/2026-09-30-gui-audit.md:290-292`).

**Backend dependencies** (`pyproject.toml`): `fastapi>=0.115`, `uvicorn[standard]>=0.30`,
`opendssdirect.py>=0.9`, `pydantic>=2.9`; dev: `pytest>=8`, `httpx`, `ruff`. For a **native** port
**only `opendssdirect.py` is relevant** - we already have it. FastAPI/uvicorn/pydantic are not needed
(our `core/builder` model is a plain dataclass, `core/builder/model.py`).

**Frontend dependencies** (`frontend/package.json`): `@dagrejs/dagre`, `@xyflow/react`,
`elkjs`, `react`, `react-dom`, `zundo`, `zustand`; dev: `@playwright/test`, `typescript`, `vite`,
`vitest`, `fake-indexeddb`. For a native port: `@xyflow/react`/`zustand`/`zundo` are replaced by
Qt; `@dagrejs/dagre` is the one genuine dependency question - we already have **networkx** in our
`.venv` for a different layout (`core/layout.py`), and dagre itself is a pure-JS port of the same
Sugiyama idea, so an auto-layout is reachable without adding anything.

**Third-party assets**: **none that matter**. There are no symbol, icon or font files to licence -
every symbol is original inline JSX (B3, B14 RAN above: `frontend/public/` holds only `favicon.svg`,
`og-preview.png`, `robots.txt`). `NOTICE:43-45` states the underlying engine (OpenDSS via
OpenDSSDirect.py and DSS-Python) carries permissive licences (BSD 3-Clause; OpenDSSDirect.py
copyright the Alliance for Sustainable Energy, LLC) and those are unaffected - which matches what we
already ship.


---

## PART C - Port assessment (proposals only, no code)

### C1. Feature matrix

| Feature | Where implemented | Qt equivalent | Verdict | Effort | Notes |
|---|---|---|---|---|---|
| Sticky click-and-place palette, Esc to stop | `Palette.tsx`, `EditorCanvas.tsx:171-177,228-232`, `circuitStore.ts:519-548` | Left `QToolBar`/`QListView` + a placement-mode flag on the view | PORT WITH CHANGES | S | Same state machine, no React |
| Drag-to-wire between terminals | `EditorCanvas.tsx:69-70`, `onConnect` `circuitStore.ts:498-518` | `QGraphicsItem` port hit-test + `mouseReleaseEvent` | PORT WITH CHANGES | M | No Qt primitive; needs port geometry + drag-target finding |
| Wire vs Line mode | `Palette.tsx:201-228`, keys W/E | Toolbar toggle button group | PORT AS-IS | S | Not a dialog (see C6) |
| Illegal-connection refusals + messages | `circuitStore.ts:340-370`, `connectivity.py:103,141,148` | Same predicate, `QMessageBox`/status-bar flash | PORT AS-IS | S | Message strings are ours to write; keep the 5 rules |
| Stretchable busbars, top/bottom handle rows | `BusbarNode.tsx`, `circuitStore.ts:325-337,651-671` | `QGraphicsItem` with resize handles; handles as child items | PORT WITH CHANGES | M | The 20 px pitch + handle re-homing is the fiddly part |
| Implicit junction buses + bus naming | `connectivity.py:72` | `core/builder/` connectivity | ALREADY IN OUR APP (planned) | S | Step 2 of `docs/PROGRESS.md` |
| Double-click breaker to open/close | `BreakerNode.tsx:26-29`, `ProtectionNodes.tsx:49-52` | `mouseDoubleClickEvent` on the item | PORT AS-IS | S | |
| Double-click edge to add/remove routing points | `EditorCanvas.tsx:197-204`, `waypoints.tsx:61-101` | `QGraphicsPathItem` + child waypoint items | PORT WITH CHANGES | M | |
| Grid snapping (10 px) | `EditorCanvas.tsx:336-338`, `circuitStore.ts:329-331` | Snap in the item's `itemChange`/move handlers | PORT AS-IS | S | |
| Pan / zoom, fit view | `EditorCanvas.tsx:335-345` | `QGraphicsView` | ALREADY IN OUR APP | S | `diagram_view.py` has pan/zoom/fit; needs bounds + a readout |
| Minimap | `EditorCanvas.tsx:349` | A small overview `QGraphicsView` inset | SKIP | S | Pure convenience; costs a second scene view |
| Selection / multi-select / marquee | React Flow; `circuitStore.ts:678-697` | `QGraphicsView` rubber band + flags | PORT AS-IS | S | |
| Delete | `EditorCanvas.tsx:339` | Delete/Backspace key | PORT AS-IS | S | |
| Copy / paste / duplicate | `circuitStore.ts:230-280`, `EditorCanvas.tsx:246-254` | Clipboard + collision-safe rename | PORT WITH CHANGES | M | |
| Undo/redo, per-gesture granularity | zundo `temporal` `circuitStore.ts:461-463` | `QUndoStack` + `QUndoCommand` subclasses | PORT AS-IS | M | Exclude selection, as the designer does |
| Rotate 90 deg / flip | `common.tsx:81-170`, `arrange.ts:71-78` | `QTransform` on the item | PORT WITH CHANGES | S | |
| Properties panel | `PropertiesPanel.tsx`, `lib/fields.tsx:39-207` | Property dock, QPropertyEditor-style | PORT WITH CHANGES | M | Field table is data-driven; port it as data |
| Live validation, halos, disable Solve | `validate.py`, `BottomPanel.tsx:70-94`, `Toolbar.tsx:26,62` | `core/builder/validate.py` + Problems dock | ALREADY IN OUR APP | M | 11 rules exist today (`core/builder/validate.py`, 255 lines) |
| Solve / auto-solve | `engine.py:396`, `Toolbar.tsx:54-87` | `CircuitSession` + `QAction` | ALREADY IN OUR APP | M | `compile_script`/`solve` exist |
| Bus-voltage overlay | `common.tsx:200-229` | Overlay child item on the scene | PORT WITH CHANGES | M | We already colour buses (`diagram_view.py:1633`) |

| **Element loading pies + %** | `engine.py:304-346`, `common.tsx:272-294` | Overlay item fed by a new session call | PORT WITH CHANGES | **L** | **Blocked on the `CircuitSession` proposal (C4)** |
| **Power-flow labels kW / kvar** | `common.tsx:284-295`, `LineEdge.tsx:34-36` | Same as above | PORT WITH CHANGES | M | Same blocker |
| Losses readout (status bar + Losses tab) | `BottomPanel.tsx:41-68,300-357` | Status bar + table | ALREADY IN OUR APP (partly) | S | We have `losses_kw`; per-element losses is the C4 item |
| Spreadsheet: element tabs, fill-down, locate | `BottomPanel.tsx:96-264` | `QTableView` + `QAbstractTableModel` | PORT WITH CHANGES | M | Fill-down handle is the extra work |
| Bus-results table | `BottomPanel.tsx:266-298` | Read-only `QTableView` | PORT WITH CHANGES | S | |
| Import `.dss` + hierarchical auto-layout | `importer.py:220`, `layout.ts:140` | `core/builder/` importer + layout | PORT WITH CHANGES | **L** | Our `core/layout.py` (networkx) is a different algorithm |
| Save/load project JSON | `circuitStore.ts:393-459`, `localStore.ts` | `QFileDialog` + our own JSON | PORT AS-IS | S | |
| Export runnable `.dss` | `compiler.py:734` | `CircuitSession` / `core/builder/emit.py` | ALREADY IN OUR APP (partly) | S | Step 2 emitter exists |
| Passthrough (unmodelled elements) | `passthrough.py`, `PassthroughPanel.tsx` | Verbatim text list in the project | PORT WITH CHANGES | M | Needed for a faithful round trip |
| Phases overlay + phase pinning | `validate.py:27-88`, `lib/phasing.ts` | Coloured symbols/wires | PORT WITH CHANGES | M | Big usability win for real feeders |
| Line-code library | `compiler.py:293-339`, `LineCodesPanel.tsx` | Table editor | PORT WITH CHANGES | M | |
| DER: PV / Storage / Generator | `PVSystemNode`, `StorageNode`, `GeneratorNode` | Symbols + fields | SKIP (v2) | M | Not in our shipped circuits (A7) |
| Time series + scrubber | `engine.py:529`, `TimeBar.tsx`, `TimeGraphPanel.tsx` | - | SKIP (v2) | L | Big surface, no MVP need |
| Fault-study overlay | `engine.py:752`, `FaultBadge` | Overlay badges | SKIP (v2) | M | |
| Protection study / TCC curves | `protection.py`, `CurvesPanel.tsx` | - | SKIP (v2) | L | |
| Loadshape editor | `ShapesPanel.tsx` (648) | - | SKIP (v2) | M | |
| Browser save (IndexedDB project library) | `localStore.ts`, `ProjectLibrary.tsx` | - | **SKIP** | S | Web-only; Qt files are better |
| Hosted docs / `beforeunload` guard | `docs/*`, `App.tsx:117-126` | - | **SKIP** | S | Web-only |
| Image export (SVG/PNG) | `exportDiagram.ts` (348) | `QSvgGenerator` | ALREADY IN OUR APP | S | `main_window.py:829` already does SVG |
| Menu bar + toolbar shell | `MenuBar.tsx` (306), `Toolbar.tsx` | `QMenuBar` / `QToolBar` | ALREADY IN OUR APP | S | `main_window.py:177,416` |

**Web-only features and why they are skipped:** the browser project library + IndexedDB autosave
(`localStore.ts`), the `beforeunload` "unsaved changes" guard, the hosted documentation site, the
demo/hosted-service plan limits (`settings.py`, `validate.py:187-237`), and the auto-solve debounce
tied to a web request. On a desktop these are replaced by ordinary `QFileDialog` save/open, a
modified flag, and a local QTimer. None of them carries engineering content.


### C2. Qt architecture proposal

**Canvas: `QGraphicsScene` / `QGraphicsView` with custom `QGraphicsItem` symbols — ACCEPT.**
Reasons: it is already half of our app (`app/diagram_view.py` has `CircuitScene`/`CircuitView`), it
gives scene hit-testing, rubber-band selection, item transforms (rotation/flip) and drag-and-drop for
free, and `QSvgGenerator` already works here. The designer needs per-symbol vector art with named
terminal anchors, which is exactly a `QGraphicsItem` whose `paint()` runs the geometry from B3 and
whose `boundingRect()`/`shape()` expose the ports.

**Rejected: QtWebEngine / embedded browser, and a web wrapper** - excluded by the brief, and it would
put the whole AGPL question in the wrong place.

**Rejected: `QQuick`/Qt Quick scene graph** (READ/RAN note: PySide6 6.11.2 ships `QtQuick`), because
our existing scene, our `declutter.py` label-avoidance and the `QSvgGenerator` export path are all
`QGraphicsScene`-based; moving to Quick buys animation smoothness we do not need.

**Undo: `QUndoStack` + `QUndoCommand` — ACCEPT.** The designer's granularity is "one gesture = one
undo step" (`beginGesture`/`endGesture`); in Qt that is exactly "one command pushed on
`mouseReleaseEvent`", with a drag coalescing its intermediate `mouseMoveEvent`s. Selection is not a
command, matching the designer's exclusion of selection from history.

**Tables: Model/View (`QTableView` + `QAbstractTableModel`) — ACCEPT.** This is a better fit than the
React table: edits go through `setData` into the document model (one source of truth, B11), and the
fill-down handle is a small delegate/`QAbstractItemView` mouse feature.

**Properties: a `QDockWidget` built like `QPropertyEditor`, but hand-rolled — ACCEPT (hand-rolled).**
`QPropertyEditor` is a **separate third-party package**, and AGENTS.md rule 4 forbids new dependencies
without asking. We build a `QFormLayout` of widgets driven by the same *data* structure the designer
uses (`lib/fields.tsx` `FIELDS` is a list of `{key,label,kind,options,unit,showIf}` records -
`fields.tsx:5-25`), which maps 1:1 onto a Qt property table. **Rejected: adding QPropertyEditor.**

**Proposed module split** (respects "no PySide6 in `core/`"):

Pure Python, headlessly testable under pytest (no Qt import anywhere in these):

| Module | Contents | Designer file it replaces |
|---|---|---|
| `core/builder/model.py` (exists) | the drawing document: elements, ports, wires | `core/model.py` + `types/circuit.ts` |
| `core/builder/connectivity.py` (new) | terminal -> bus union-find + naming | `core/connectivity.py` |
| `core/builder/emit.py` (exists) | deterministic DSS text emitter | `core/compiler.py` |
| `core/builder/phasing.py` (new) | letters <-> node suffixes | `core/phasing.py` |
| `core/builder/validate.py` (exists) | structural rules | `core/validate.py` |
| `core/builder/import_dss.py` (new) | compile a `.dss`, read the model back | `core/importer.py` |
| `core/builder/autolayout.py` (new) | hierarchical layout, pure geometry | `lib/layout.ts` |
| `core/builder/passthrough.py` (new) | verbatim unmodelled elements | `core/passthrough.py` |
| `core/builder/project.py` (new) | project JSON save/load + `SCHEMA_VERSION` | `types/circuit.ts` + `lib/schema.ts` |

Qt-only modules (all under `app/`, freely rewritten - AGENTS.md rule 4):

| Module | Contents | Designer file it replaces |
|---|---|---|
| `app/symbols.py` | one `QGraphicsItem` per element type, `paint()` from the B3 geometry | `components/nodes/*.tsx` |
| `app/scene.py` | `EditorScene` + `EditorView`: grid, snap, pan/zoom, marquee | `components/EditorCanvas.tsx` |
| `app/items_edge.py` | wire/line `QGraphicsPathItem` + waypoint items | `components/edges/*.tsx` |
| `app/palette.py` | component palette + placement mode | `components/Palette.tsx` |
| `app/properties.py` | field-table-driven property dock | `PropertiesPanel.tsx` + `lib/fields.tsx` |
| `app/tables.py` | element/bus/loss table models + views | `components/BottomPanel.tsx` |
| `app/overlays.py` | voltage/loading/flow badges and labels | `common.tsx` badges + `LoadingPie.tsx` |
| `app/commands.py` | one `QUndoCommand` per mutation | zundo + `grabStore.ts` |
| `app/problems.py` | validation results dock | `BottomPanel.tsx` `ProblemsTab` |

**What we reject from the designer outright:** the HTTP layer (`api/routes.py`, `middleware.py`,
`settings.py` demo limits), the zustand/zundo plumbing, the SSE time-series transport, and the
browser persistence. We keep the *behaviour*, not the machinery.


### C3. Coverage against our circuits

Using A7 (what is actually in `circuits/`) against the designer's node types
(`core/model.py:28-30`) and libraries:

| Class in our circuits | Designer can model it? | How |
|---|---|---|
| Vsource | **Yes** | `vsource` node (`model.py:174`) |
| Bus | **Yes** | `busbar` node |
| Line | **Yes** | `line` **edge** |
| LineCode | **Yes** | `Circuit.lineCodes` (`model.py:149-150`), emitted at `compiler.py:293-339` |
| Load | **Yes** | `load` node |
| Transformer | **Yes** | `transformer` node (2 or 3 windings) |
| **RegControl** | **Yes, indirectly** | imports as a `regulator` node = transformer + RegControl (`importer.py:578-609`), emitted at `compiler.py:419-454` |
| **Capacitor** | **Yes** | `capacitor` node |
| **Reactor** | **NO** | not a node type; goes to **passthrough** (verbatim text) |
| Generator | **Yes** (not in our files) | `generator` node |
| LoadShape | **Yes** | `Circuit.loadShapes` |
| Monitor / EnergyMeter / Isource | **NO** | passthrough |

**What we would have to extend, for IEEE 13-bus first:**

1. **Reactor** is the real gap for us, because `core/skills/overvoltage_mitigation.py` *creates*
   reactors at runtime. To display and edit a mitigated feeder we'd need a `reactor` node type (a
   `new reactor.<n> bus1=.. phases=.. kv=.. kvar=.. [r= x=]` emission) plus a symbol (a coil loop) -
   our audit doc already lists Reactor as a Tier 2 symbol with exactly that mapping
   (`docs/investigations/2026-09-30-gui-audit.md:282`). Without it, reactors stay in passthrough and
   are not clickable.
2. **RegControl as a first-class editable control.** The designer's `regulator` node is a *transformer
   with a control fused*, exposed as one element with `vreg/band/ptratio/ctprim/r/x/maxtapchange`
   (`fields.tsx:100-114`). Our skills write **taps on the controlled transformer** and toggle
   `RegControl.enabled`, so a diagram that shows a fused regulator can still be edited correctly -
   but the tap position itself is not a drawing property.
3. **Capacitor state** (`kvar`, on/off) is editable in the designer (`fields.tsx:156-164`), so skill
   capacitor changes are representable.
4. **IEEE 13-bus specifics** that round-trip fine today: 1-phase laterals on `phases` plus the
   `phasing` pin (`phasing.py`), line codes with `units=ft` and per-unit matrices, and single-phase
   wye loads whose kV is line-to-neutral (the compiler's `line_to_line` in `validate.py:407-409`
   handles that for the kV check).

**Round-trip loss implied by (1):** as long as reactors are passthrough, an import -> export preserves
them **textually** (so the `.dss` is still correct and re-solvable), but they are **not editable on the
diagram**, and any later edit to that region will not update them. A passthrough entry that references
something the editor deleted is emitted **commented out** (`compiler.py:163-168`). So: correctness is
preserved, interactivity is not. That is a defensible v1, provided it is stated in the UI.


### C4. Integration with `CircuitSession`

**The clean flow - one solver, no second engine:**

```
  drawing (core/builder model, Qt-free)
        |  core/builder/emit.py  ->  OpenDSS script text
        v
  CircuitSession.compile_project(project)   # core/session.py:642 - validate -> emit -> compile
        v
  CircuitSession.solve()                    # core/session.py:136
        v
  results (per-bus pu today; element flows = NEW call, below)
        v
  app/overlays.py  ->  badges / pies / labels on the QGraphicsScene
```

This keeps the AGENTS.md rule-1 single implementation: `CircuitSession` stays the only place that
touches the engine, and `core/builder` only produces text. `compile_project` (:642) already does
validate -> emit -> compile in one call, so the GUI needs **one** call, not a pipeline it assembles.
`compile_script` (:605) remains the path when we have raw text instead of a drawing.

**Proposed `CircuitSession` additions (proposals only - I have not modified the file):**

1. `get_element_results(class_name: str | None = None) -> dict` - per element: `full_name`, `buses`,
   `phases`, `kw`, `kvar`, per-phase `currents`, `norm_amps`, `loading_pct`, `overload`, and
   `loss_kw`/`loss_kvar` for **series elements only**. Implemented with `dss.Circuit.SetActiveElement`
   plus `CktElement.CurrentsMagAng/Powers/NormalAmps/NodeOrder/Losses`, mirroring `engine.py:304-346`
   and filtering losses to `line.`/`transformer.` as `engine.py:333` does. **Needed for:** loading
   pies, power-flow labels, the Losses table, and the loading colour scale.
2. `get_losses() -> dict` - `{kw, kvar}` from `dss.Circuit.Losses()`, so the status bar and the
   Losses table read one place. (`solve()` at :136 already returns a scalar `losses_kw`; this is the
   structured form.)
3. Probably **not** needed: per-phase bus voltages - our loader already produces
   `voltage_pu_per_phase` (`core/models.py:27`). **INFERRED; verify before adding anything.**

**Open questions (for the owner, not for me to decide):**

- Should an element result be keyed by OpenDSS `full_name` (as `engine.py:334` does) or by the
  drawing's element id? The designer solves this with a compiler `element_map`
  (`compiler.py:176-188`); we would need the equivalent mapping between `core/builder` ids and
  OpenDSS full names.
- **Live-session changes made by mitigation skills** (tap changes, reactor/capacitor state) currently
  live **only in the engine**: `refresh_snapshot()` (`core/session.py:158`) re-reads element
  properties, but the drawing is a separate document. The open question is whether a skill's change
  should be **pushed back into the drawing** (so the diagram shows the new tap) or only **read out of
  the session** (so the diagram shows a "modified by AI" badge). Pushing back would mean the AI layer
  mutating `core/builder`, which crosses the boundary this task froze.
- **Persistence caveat (from the handoff, and it matters for the diagram):** skill changes are
  **live-session-only** - the `.dss` on disk is never rewritten, so reopening the file shows the
  original circuit. If the diagram is bound to the drawing document, a "Save" after a skill run would
  silently discard the mitigation unless the drawing is explicitly updated. This needs a decision
  before we wire Save.


### C5. Phased plan

Each step is one prompt, one code commit, one docs commit (AGENTS.md rule 5; `docs/PROGRESS.md`).
Steps 1-4 are the **already-planned** `docs/PROGRESS.md` steps 2-3 restated against this survey, so
they are not duplicated; steps 5+ are the new designer work. **Note: this is a proposal - do not
start any of it without the owner's go-ahead.**

**Step 1 - drawing model + connectivity (Qt-free).**
Goal: terminal->bus synthesis with deterministic naming. Files: `core/builder/connectivity.py`,
`core/builder/phasing.py`, `tests/test_connectivity.py`. Pre-registered: our IEEE 13-bus model yields
**16 buses** (matching the selfcheck's 16, `docs/investigations/2026-09-30-gui-audit.md:47`), and
naming is stable across a re-run. Verify: `pytest` (the suite must not fall below 253 passed / 3
skipped), plus a headless test that permutes node order and asserts identical bus names. Falsified if
naming depends on insertion order.

**Step 2 - emitter golden tests (Qt-free).**
Goal: the emitted script for our 13-bus is byte-stable and electrically correct. Files:
`tests/test_emitter.py` additions, `tests/fixtures/golden/*.dss`. Pre-registered: emit -> compile ->
emit is byte-identical, and compiling the emitted script through `CircuitSession.compile_script`
reproduces the **step-1 hand calculation, 0.960856 pu at bus 611 (+/-1e-3)** and min 0.9608 /
max 1.056 pu. Verify: pytest + `main.py --selfcheck`. Independent check: the hand calculation, not our
own test. Falsified if the emitter and the viewer disagree about a bus voltage.

**Step 3 - compiler comparison against the designer (Qt-free, read-only reference).**
Goal: document where our emitter and the designer's differ, deliberately. Files: a single
`tools/compare_emit.py`-style script **or** just a table in the report (preferred: no new tool file
yet). Pre-registered: a list of intentional differences (e.g. we have no `mvasc3` default of 2000, no
passthrough, we emit `busNodes` where they use `phasing`). Verify: run the designer's compiler (it
imports pydantic only) on the same drawing and diff. **Falsified if an unexpected electrical
difference appears** - stop and report.

**Step 4 - results overlay data (needs the C4 proposal).**
Goal: per-element loading/flow/loss available from `CircuitSession`. Files: `core/session.py`
(edit), `tests/test_results_extraction.py`. Pre-registered: for the 13-bus, load 3466.0 kW, source
3567.2 kW, losses 112.4 kW (the numbers already in the audit doc), and
`abs(source - (loads + losses)) <= 0.5 kW` using **actual terminal powers**, not nameplate. Verify:
pytest; independent check: the hand calculation. Falsified if the power balance only closes using
nameplate.

**Step 5 - read-only symbol rendering (Qt).**
Goal: draw the Tier 1 symbols (source, bus, line, transformer, load, capacitor, generator) from the
B3 geometry on a `QGraphicsScene`. Files: `app/symbols.py`, `app/scene.py`. Pre-registered: an
offscreen render of the 13-bus matches the known bus count and draws 38 elements, with no
`ItemIgnoresTransformations` and every terminal on the 10 px grid. Verify:
`QT_QPA_PLATFORM=offscreen pytest` (the repo already does this, `README.md:94`) plus a
`tools/render_check.py` screenshot. Falsified if symbols drift off the grid or a label overlaps.

**Step 6 - place / wire / move / delete / undo (Qt).**
Goal: the core editing loop. Files: `app/scene.py`, `app/commands.py`, `app/palette.py`. Pre-registered:
the 5 illegal-connection refusals fire with their messages; a multi-node drag is **one** undo step;
selection is not in the undo stack. Verify: an offscreen Qt test driving synthetic mouse events, plus
the manual guide. Falsified if a drag produces N undo entries or a refused connection still creates an
edge.

**Step 7 - properties + validation halos (Qt).**
Goal: the field table drives a property dock, and validator issues halo elements and disable Solve.
Files: `app/properties.py`, `app/problems.py`. Pre-registered: one test per existing validator rule
(11 today), each triggering exactly one rule. Verify: pytest + the guide. Falsified if the property
dock edits a field the compiler ignores (silent data loss).

**Step 8 - results overlay on canvas (Qt).**
Goal: voltage badges, then loading pies and kW labels, fed by `CircuitSession`. Files:
`app/overlays.py`. Pre-registered: the 13-bus shows min 0.9608 pu at 611 and max 1.056 pu at rg60, and
the status-bar losses read 112.4 kW. Verify: offscreen render + the manual guide. Falsified if the
overlay's numbers differ from `--selfcheck` for the same circuit.

**Step 9 - spreadsheet view (Qt).**
Goal: `QTableView` element tables + bus-results table, edits flowing into the model. Files:
`app/tables.py`. Pre-registered: editing a cell in the table and editing the same field in the
property dock are indistinguishable in the model and produce one undo entry. Verify: offscreen Qt
test. Falsified if the table and the dock disagree after either edit.

**Step 10 (v2) - import `.dss` + auto-layout, save/load project JSON, export `.dss`.**
The heaviest item (`importer.py` 767 + `layout.ts` 493). Recommended only after step 9, because it
adds the most surface for the least daily value.

**Deliberately not in the plan:** minimap, time series, fault study, protection study, loadshape
editor, DER, the hosted-service size limits. See C1.


### C6. Risks and unknowns

**README claims that did not match the code (READ):**

1. "Drag-to-wire: ... choose **Wire** ... or **Line**" reads like a dialog; in the code it is a
   **palette toggle + W/E keys** (`Palette.tsx:201-228`). No dialog exists.
2. "Import existing `.dss` files ... with a hierarchical auto-layout" - the **importer does no
   layout**. It only copies `BusCoords` into positions (`importer.py:847-868`); the hierarchical
   layout is **frontend** code (`lib/layout.ts:140`). A Qt port must decide where that lives, and my
   proposal puts it in `core/builder/autolayout.py` so it stays testable.
3. The README's feature list is v1 and predates most of what is in the code (phases, regulators,
   protection, line codes, DER, time series, fault study). Anyone planning from the README alone
   would badly under-scope this.
4. "Live validation: ... errors disable Solve" is accurate, but the **demo/hosted size limits**
   (`validate.py:187-237`) are also injected as errors and have nothing to do with the drawing; a
   port must not inherit them.

**Risks:**

1. **Scope.** ~20k lines of frontend. The Qt work (C5 steps 5-9) is the bulk and is irreducible.
2. **AGPL contamination.** The single largest legal risk. Mitigated by re-implementation only, and by
   not reading their code into our files. `NOTICE` explicitly invites issues if the AGPL is
   incompatible with someone's situation - but that is the author's call, not ours.
3. **The loading/flow overlay depends on new `CircuitSession` API** (C4) that does not exist. Until
   step 4 lands, steps 5-6 are fine but step 8 is blocked.
4. **Reactor has no node type**, and our mitigation skills create reactors (C3). A mitigated feeder
   will render reactors as un-editable passthrough.
5. **Interaction re-implementation, not translation.** The grab gesture, sticky placement and busbar
   handle pitch have no Qt primitive; each is a design task, and each is a place to get it subtly
   wrong.
6. **Undo correctness** is the classic Qt graphics-editor bug source; the designer's per-gesture rule
   is the right model and must be enforced by a test, not by convention.
7. **Live-session vs. drawing divergence** (C4): skill changes never reach the file, so a diagram that
   claims to show the circuit can quietly disagree with what will be solved after a reload.

**What I could NOT determine (UNKNOWN - not guessed):**

- Whether PySide6 6.11.2 on Python 3.14 has any *known* rendering bug in `QGraphicsView`/`QtSvg`/
  `QUndoStack`. I verified imports only (RAN); I did not check an upstream tracker and did not run a
  live render test.
- Whether the designer's backend **test suite passes** as shipped. I ran the compiler (all six
  samples, zero issues) but not `pytest` or Playwright - that needs the designer's own dependency set,
  and I did not install anything.
- Whether the engine's **non-convergence** behaviour on our IEEE 13-bus through the designer's
  `not-converged` path matches ours. Our selfcheck converges; the designer's path was not executed.
- The **exact** Z-order/label-collision rules the designer uses at high zoom (it delegates to
  `index.css` plus `lib/edgeGeometry.ts`); I read the geometry helpers but did not trace every CSS
  rule.
- Whether `bus_<n>` implicit bus names are stable when a node is deleted and another added later -
  deterministic per call, but I found no test pinning renumbering across edits. **UNKNOWN.**

---

## OPEN QUESTIONS FOR THE OWNER

Decisions only you can make:

1. **AGPL stance.** Are you content with an original re-implementation (no copied code/comments/markup)
   and no use of the designer's code or assets in our tree? Or do you want the designer used as a
   *packaged dependency* instead? (This is the gating question for everything else.)
2. **Which element classes are Tier 1 for the first usable editor?** I propose source, bus, line,
   transformer, load, capacitor, generator, plus regulator (RegControl). Is **Reactor** Tier 1, given
   our mitigation skills create them, or Tier 2?
3. **Element-result keying** - OpenDSS `full_name`, or our own drawing id via a mapping (C4)?
4. **Live skill changes: push into the drawing, or read-only badge?** And therefore: what should
   "Save" do after a mitigation run (C4 persistence caveat)?
5. **Is the v2 surface in scope now or later?** (time series, fault study, protection study, loadshape
   editor, DER, minimap) - I have assumed later.
6. **Where the auto-layout lives**: `core/builder/autolayout.py` (Qt-free, testable, as I propose) or
   in the Qt layer?
7. **Symbol art**: redraw the B3 geometry ourselves with `QPainter` (as the existing audit doc
   requires), or take a second look at the audit doc's own symbol table if it differs from the
   designer's geometry?

