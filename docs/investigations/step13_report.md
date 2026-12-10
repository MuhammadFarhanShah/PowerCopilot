# Step 13 — `File > Open` a `.dss` — pre-flight and report

Every claim is labelled **READ** (source, file:line), **RAN** (I executed it, output quoted)
or **INFERRED**. The non-developer verification guide is
[`docs/verify/step-13-open-dss.md`](../verify/step-13-open-dss.md); this file is the
engineering record. Baseline before any change (RAN): **704 passed / 3 skipped**,
`--selfcheck` = 16 buses / 38 elements / 3466.0 kW / 112.4 kW / PASS, hand calc 0.960856 pu.

## a) The importer: what it takes, what it gives back

- **The file is `core/designer/importer.py`, not `import_dss.py`** as the roadmap's step-5
  table says (READ: `Get-ChildItem core\designer` → `importer.py`, 868 lines). The entry
  point is `import_dss_files(files: list[dict])` (READ: importer.py:220), where each dict is
  `{"name": str, "text": str}` — **text, not a path**, so something has to read the files.
  `import_dss(text)` (importer.py:214) is the single-file wrapper.
- **It loads the engine.** `import_dss_files` is `@engine.on_engine_thread` (importer.py:219),
  writes the files to a temp dir, runs `compile` there and reads the model back through
  the API (`_read_model_back`, importer.py:460). It is not a parser.
- **What it returns** (READ: importer.py:843): `{"circuit": <Circuit>.model_dump(),
  "unsupported": [names], "warnings": [str]}`. `_keep_passthrough` (importer.py:269) moves
  every *unmodelled* element out of `unsupported` into the circuit's `passthrough` list and
  adds `result["passthrough"] = [names]`. RAN: a file with `New Monitor.Mon1` and
  `New Reactor.Rx1` gives `unsupported: []`, `passthrough: ['Monitor.Mon1', 'Reactor.Rx1']`
  — so **both** keys have to be reported, or those two names are lost.
- **Companion files are the caller's job.** `_sanitize_dss_text` (importer.py:137) rewrites
  every `redirect`/`BusCoords`/`csvfile` reference to its basename and *refuses the whole
  import* if a referenced file was not supplied (RAN: opening `IEEE13Nodeckt.dss` alone →
  `ImportFailure: This file references other files that were not selected: IEEELineCodes.DSS`).
  `File > Open` therefore has to gather them; see the finding in §e.
- **BusXY**: when the CSV is supplied the engine has the coordinates (`BusCoords` line kept),
  and `_apply_bus_coords` (importer.py:847) positions **busbars only**, normalized into
  1800×1200 and snapped to the 10-unit grid. Every other node is left `position=None`
  (READ: importer.py:479/521/785 — `CircuitNode(...)` with no position) and is the
  auto-layout's business.

## b) Populating the canvas from a Circuit

**Nothing exists.** READ: `app/scene.py` has `to_circuit()` (scene.py:310) and no inverse;
`Get-ChildItem`/grep for `load_circuit|from_circuit|setScene` in `app/` finds only the old
read-only viewer's own `_build_scene` (a different model, retired in step 14). So the new
`CircuitScene.load_circuit(circuit)` **is** the core of this step and is the single place a
future `Open Project` will use: it places what the model says, runs
`core/designer/autolayout.autolayout` for anything the model left unpositioned (the only
layout rule in the project), and reports what it could not represent.

## c) "Read-only until you edit, and the window says so"

Interpretation: the drawing that arrives from a file is a **copy** of that file's state, and
until the user changes something the canvas is not the authority — the file is. The window
says so in the **status bar**, always visible, in the form
`from file: IEEE13Nodeckt.dss — read-only until you edit`, and the Message Log carries the
counts. The note is **cleared by the first edit** (the first entry on the undo stack), because
from that moment the canvas *is* the drawing and there is nothing left to warn about. No
"Save?" is offered anywhere, because Save Project is step 13b and does not exist yet.

## d) Pre-registered outcomes, with numbers (from the measurements below)

| # | Claim | Number |
|---|---|---|
| 1 | 13-bus opens and draws | 16 busbars, 24 device symbols, 11 line edges, 30 wires = 40 nodes / 41 edges |
| 2 | Nothing silently dropped | `unsupported == []`; the one switch line arrives as a `breaker` node (step 5, importer.py:616) |
| 3 | BusXY used when present | `634` → scene (1200, 450), `611` → (0, 900) — CSV × 3, y flipped (CSV 15 rows) |
| 4 | Auto-layout when absent | all 40 nodes positioned, on the 10-grid, identical on a second run |
| 5 | Round trip through `to_circuit` | 16 buses / 38 elements, load 3466.0 ±0.1 kW, losses 112.396 ±0.5 kW, worst bus delta ≤1e-4 pu |
| 6 | Read-only until edited | label set on open, empty after one edit; badges cleared on open |

RAN (probe, `%TEMP%`, before any change): import → compile → engine gives
`converged True, load 3466.0, losses 112.396, buses 16, elements 38`; the file-loaded
reference is `3466.0 / 112.392 / 16 / 38`; **worst per-bus delta 1.5736e-05 pu at 646**.

## e) Finding: the switch has no shape to be drawn as

RAN: the 13-bus imports as 40 nodes; `breaker` (the `Switch=y` line 671692, params
`{closed, normamps, r1…}`) is one of them, and `app/symbols.py` has **seven** kinds —
`assert set(SYMBOLS) == EXPECTED` with no `breaker` (READ: tests/test_symbols.py:37,57).
Without a shape the canvas can hold 39 of 40 nodes, and because the canvas is what
`to_circuit()` compiles, the script would lose the switch → the round trip would report 37
elements instead of 38. The smallest change that keeps the model whole is one new symbol
class (`BreakerSymbol`, ANSI switch: a bar with a hinged blade) registered in `SYMBOLS`.
The palette keeps its six placeable tiles — `PALETTE_ORDER` is step 8's hand-placement list
and its test pins `len(PALETTE_ORDER) == 6` (READ: tests/test_canvas_editing.py:111) — so a
breaker can be *opened* but not yet *dropped from the palette*. Reported, not hidden.

## f) Pre-registered vs actual

| # | Pre-registered | Actual | Verdict |
|---|---|---|---|
| 1 | 16 busbars + 38 elements drawn, 41 connections | `sym=40 wire=41 bus=16 el=38` (RAN, per-file probe) | **MET** |
| 2 | Nothing silently dropped | `unsupported == []`; unsupported names, `passthrough`, warnings and undrawn nodes all reach the log by name (tests/test_open_dss.py:380, :405) | **MET** |
| 3 | BusXY used when present, auto-layout otherwise | tests/test_open_dss.py:154, :180 | **MET** |
| 4 | Round trip = `--selfcheck` | 16/38, load 3466.0, losses **112.396** vs selfcheck 112.4, worst bus delta **1.5736e-05 pu** (limit 1e-4) | **MET** |
| 5 | Read-only until you edit, window says so | status-bar label, cleared by the first edit; badges cleared on open (tests/test_open_dss.py:233, :249, :256) | **MET** |

No tolerance was loosened and the importer was not patched to force a match: the 1.57e-05 pu
delta is inherent to recompiling a solved circuit from the drawing and is far inside the
pre-registered 1e-4.

**Step count changed, and why (RAN):** `--selfcheck` counts 38 *engine* elements, which
includes the `Vsource` the `Circuit` statement creates. The canvas draws **40 symbols**
(16 busbars + 24 devices) and 41 wires, because the 12 `New Line` statements include one
`Switch=y` line that the importer turns into a single `breaker` node. Hand count of the file
(`Get-Content` + regex, no code in common): 37 `New <element>` lines + 1 Vsource = 38 elements,
16 distinct bus names — both equal to `--selfcheck`.

## g) Per-file behaviour for every `.dss` under `circuits/` (RAN)

| File | Result | Detail |
|---|---|---|
| `13Bus\IEEE13Nodeckt.dss` | imported cleanly | 40 sym / 41 wire, 16 buses, 38 elements, 3466.0 kW, 112.396 kW — via `IEEELineCodes.DSS` + `IEEE13Node_BusXY.csv` |
| `13Bus\IEEE13Bus_combined.dss` | imported cleanly | identical numbers; self-contained (no redirect to resolve) |
| `demo\two_bus_emitted.dss` | imported cleanly | 4 sym / 3 wire, 2 buses, 3 elements, 1000.0 kW, 31.387 kW |
| `13Bus\IEEELineCodes.DSS` | **failed (refused, by name)** | `None of the selected files defines a circuit (no 'New Circuit.' statement)` — correct: it is a line-code library, not a feeder |

Nothing was fixed to achieve this; the refusal is the importer's own message, surfaced in the
status bar. Documented as an assertion in tests/test_open_dss.py:441 so the table cannot drift.

## h) Three defects found on the way (all fixed)

- **Six element classes were silently dropped, and the *numbers* were wrong.** The importer's
  `SUPPORTED_PREFIXES` (importer.py:33) and `core/designer/compiler.py:219-230` both knew 13
  element types; `app/symbols.py` `SYMBOLS` drew only 8. `generator`, `pvsystem`, `storage`,
  `fuse`, `recloser` and `relay` therefore imported, were logged as "no shape for that kind
  yet, not drawn" — and then **vanished from the compiled script**, because the log is not the
  script. RAN on a purpose-built feeder: the drawing solved to 8 elements and
  **57.246 kW** where the file itself gives 10 elements and **27.321 kW** — a 110% error in
  losses, reported without complaint. This is worse than a missing symbol, because the user
  is told the truth in the log and given a wrong number on the screen.
  The geometry was not invented: the OpenDSS Designer **web app** already drew all six as React
  components (`frontend/src/components/nodes/{GeneratorNode,PVSystemNode,StorageNode,
  ProtectionNodes}.tsx`), ported at 2x scale and re-centred on the origin, with terminals on
  the 10-unit grid. `NOTICE` records the derivation and the complete list of changes, and no
  longer claims all of `app/` is original work. Two regression tests pin it
  (tests/test_open_dss.py, `-k element_class`); both were **verified to fail** with
  `GeneratorSymbol` removed from `SYMBOLS`, so the test is not vacuous.
  Every `NodeType` in `core/designer/model.py` now has a symbol, asserted by a test.
- **`SymbolItem.paint` was defined twice** in `app/symbols.py` — the classic silent-last-wins
  bug this repo has hit three times. Both copies raised `NotImplementedError`, so it was
  harmless, but it was dead code. Found by generalising the existing AST guard from one method
  on one class to **every method of every class in `app/`**
  (tests/test_architecture_guard.py:189). The old guard passed only because it was narrow.
  The same guard immediately caught a **second** instance I introduced while porting: an
  orphaned `RecloserSymbol._mark` fragment left inside `RelaySymbol`, which would have
  silently overridden the relay's own mark.
- **Companion files were nobody's job.** `import_dss_files` takes *text*, refuses a missing
  `redirect`, and the user can only pick one file, so opening the 13-bus alone failed. Added
  `importer.import_dss_path` (importer.py:300) to gather the files a feeder names from its own
  directory, following redirects transitively. A named-but-absent companion is still left for
  the importer to report **by name** (tests/test_open_dss.py:429).

## i) Will a `.dss` from somewhere else load? (measured, not assumed)

RAN against the IEEE test feeders already on this machine, in
`Desktop\reference\opendss-designer-main\tests\fixtures\ieee\` — files this project has never
been built or tuned against, so they are a fair proxy for "someone else's circuit":

| File | Result | Detail |
|---|---|---|
| `13Bus/IEEE13Nodeckt.dss` | clean | 40 sym / 41 wire, 16 buses, 38 elements, 3466.0 kW, 112.396 kW |
| `34Bus/ieee34Mod1.dss` | clean | 116 sym / 119 wire, 37 buses, 117 elements, 1769.0 kW, 273.507 kW |
| `37Bus/ieee37.dss` | clean | 74 sym / 75 wire, 39 buses, 73 elements, 2457.0 kW, 152.357 kW |
| `123Bus/IEEE123Master.dss` | clean | 244 sym / 246 wire, 132 buses, 237 elements, 3490.0 kW, 95.977 kW |

**Zero elements dropped in all four**, and the only log line in each is a warning about unused
line-code definitions (harmless: a library defines codes no line happens to use). So the honest
answer is: a standard IEEE feeder from another source opens and solves without intervention.

**Where it would not be clean:** any element class outside `SUPPORTED_PREFIXES` (importer.py:33).
`reactor`, `wire`, `monitor`, `energymeter`, `upfc`, `escontrol`, `invcontrol`, `swt` and others
are handled correctly but by the **passthrough** path — kept verbatim in the compiled script and
listed in the log, never drawn. That is lossless for the numbers (the test above proves
`Reactor.R1`, `Monitor.M1` and `EnergyMeter.EM1` all survive into the script) but those elements
are invisible on the canvas. A third-party file using one of them heavily will show a diagram
with holes in it and correct numbers — the log is the only place that says so.

## j) UNKNOWN / not done

- **`Open Project` / `Save Project` are step 13b** — still placeholder text (changed from
  "step 13" to "step 13b" so it no longer points at this step).
- **`breaker`, `generator`, `pvsystem`, `storage`, `fuse`, `recloser` and `relay` are still not
  in the palette.** They now all load from a file and are all drawable, but cannot be dropped by
  hand; `PALETTE_ORDER` is step 8's list and its test pins the count of six (READ:
  tests/test_canvas_editing.py:111). Deliberately not changed here.
- **Routing waypoints are dropped, with a count.** A file whose connections carry routing is
  logged once per open ("N connection(s) carry routing waypoints … not drawn") but the
  waypoints themselves are not drawn.
- **UNKNOWN:** whether the engine's CWD change after a solve (`opendssdirect` chdir's into the
  circuit directory) affects a relative path passed to `open_dss`. Observed only in a probe
  that reused relative paths across opens; `File > Open` always supplies absolute paths, so
  this was not investigated further and is **not** claimed as fixed.
- **UNKNOWN:** no file from a real commercial tool (PowerCopilot/GridOrch, ETAP, CYME) was
  available on this machine to test — the search found only log files, no `.dss`. The IEEE
  feeders above are the only evidence for "someone else's file".

