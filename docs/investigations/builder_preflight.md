# Pre-flight: `core/builder/` before the GUI editor build

**Status:** investigation only. No code was modified, no dependency added, nothing committed.
The only file created is this one.

Read first: `AGENTS.md`, `docs/PROGRESS.md`, `docs/investigations/2026-09-30-gui-audit.md`,
`docs/investigations/designer_gui_survey.md`. Claims are tagged **READ** (seen in source at the
cited `file:line`), **RAN** (executed), **INFERRED**, or **UNKNOWN**. `.kilo/` excluded throughout.

## Headline

The survey proposed building `core/builder/connectivity.py` and `core/builder/phasing.py`. **Both are
the wrong next step, and building them now would be wasted work.** `core/builder/model.py` is
already a *complete, tested* by-name element model with no terminals, no ports, no wires and no
implicit junctions - so union-find over terminals has nothing to operate on. The real blocker to the
IEEE 13-bus is that the model has **four element types** (Bus, Source, Line, Load) and identifies a
bus by **name alone**. Details, and the re-scoped Step 1, in section 7.

---

## 1. Audit of `core/builder/`

### 1.1 Files (RAN: `(Get-Content f).Count`)

| File | Lines | Purpose |
|---|---:|---|
| `core/builder/__init__.py` | 7 | Docstring only; calls the package "the Qt-free side of the one-line editor (model + emitter + validator)" (:1) |
| `core/builder/model.py` | 170 | Plain dataclasses: `Bus`, `Source`, `Line`, `Load`, `CircuitProject` |
| `core/builder/emit.py` | 137 | `emit_script(project)` - pure, deterministic OpenDSS text |
| `core/builder/validate.py` | 307 | `validate(project)` - 11 rules, never raises |

There is **no** `connectivity.py`, `phasing.py`, `import_dss.py`, `autolayout.py`, `passthrough.py`
or `project.py` in the package. (RAN: directory listing.)

### 1.2 Element types the model supports

Exactly **four**, plus the project container (READ):

| Type | Lines | Notes |
|---|---:|---|
| `Bus` | 22-40 | `name`, `base_kv`, `phases=3`, `nodes=()` |
| `Source` | 43-61 | exactly one per project; no name by design (:46-50) |
| `Line` | 64-84 | series line, `bus1`/`bus2`, inline sequence impedance only |
| `Load` | 87-106 | one bus; `kv`/`kw`/`kvar`/`vminpu`/`vmaxpu`/`phases`/`conn`/`model` |
| `CircuitProject` | 109-170 | `buses`, `source`, `lines`, `loads` + `add_*` helpers |

**Not present: Transformer, Capacitor, Generator, Regulator/RegControl, Switch/Breaker, Fuse,
Recloser, Relay, Reactor, PVSystem, Storage, LineCode, LoadShape.** The docstring says
"Tier 1 components only for now: Bus, Source, Line, Load" (`model.py:3`). So even the audit doc's
Tier 1 (`docs/investigations/2026-09-30-gui-audit.md:49-50`: Source, Bus, Line, Load, **Transformer**,
Capacitor, Generator) is only **four of seven** done.

### 1.3 Ports / terminals - there are none (READ)

`model.py:8-11` states the design outright: *"Cross-references are BY NAME (a Line names its two
buses, a Load names its bus)... it keeps exactly one implementation of 'which bus is this element
attached to?' - the one in emit.py."*

There is no `Port`, `Terminal`, `Node` or `Handle` class. The only terminal logic is
`Bus.terminal()` (`model.py:38-40`), which formats `f"{self.name}." + ".".join(nodes)` from
`Bus.node_numbers()` (`:32-36`, empty `nodes` meaning `1..phases`).

### 1.4 Wires and Line-edges - neither exists (READ)

`Line` is an **object with two bus-name strings**, held in `CircuitProject.lines` (`model.py:73-84`,
`:120`). There is no edge list, no `wire` type, and no implicit-junction concept: a connection can
only name a bus that was explicitly added. This is the opposite of the designer's model, where
`wire` edges merge terminals and `line` edges are series elements (survey B5).

### 1.5 How phases are represented (READ)

Phases live on **buses as an OpenDSS node list**, not on elements as A/B/C letters:

- `Bus.phases: int = 3` and `Bus.nodes: tuple[int, ...] = ()`; empty means `1..phases`
  (`model.py:28-30`, `:32-36`).
- `Source.phases` (:60), `Line.phases` (:83), `Load.phases` + `Load.conn` (:104-105).
- The node list is what reaches OpenDSS, via `Bus.terminal()` (:38-40).

Two consequences (INFERRED from the above): there is **no per-element phase pin** (the designer's
`phasing` letters), and **one bus name has exactly one node list for the whole project**.

### 1.6 Bus naming - no union-find, no auto-naming (READ)

- Names are supplied by the caller: `add_bus(name, base_kv, phases, nodes)` (`model.py:125-132`);
  a duplicate raises `ValueError` at construction (`:128-129`).
- `bus_by_name` is a **linear, exact, case-sensitive** scan (`model.py:134-139`).
- **No union-find, no fingerprinting, no `bus_<n>` counter, no implicit-junction naming anywhere in
  `model.py` or `emit.py`.** I read both files in full; `emit.py` only resolves a name it is given
  and raises `ValueError` for an unknown one (`emit.py:39-46`).

This is consistent and deliberate, not a gap in the sense the survey assumed: naming is delegated to
the user/canvas, and the designer's *reason* for union-find (wires must merge terminals) does not
arise here.

**Case-sensitivity wart (READ):** `bus_by_name` is case-sensitive (`model.py:137`) while rule 4 is
case-**insensitive** (`validate.py:172-181`). `add_bus("LoadBus")` plus `add_bus("loadbus")` is
caught by rule 4, and an element naming `"loadbus"` resolves to the second object - consistent, but
the two lookups answer different questions.

### 1.7 What `emit.py` writes per element type (RAN)

Real output, from the committed demo file `circuits/demo/two_bus_emitted.dss`, which
`tests/test_emitter.py:153-157` pins to be byte-equal to `emit_script(two_bus_project())`:

```
! TwoBus - generated by core/builder/emit.py from the drawn circuit. Do not edit by hand.
Clear
Set DefaultBaseFrequency=60

New Circuit.TwoBus basekV=4.16 pu=1 phases=3 bus1=SourceBus.1.2.3
~ angle=0 R1=0.1 X1=0.5 R0=0.1 X0=0.5
New Line.Line1 phases=3 bus1=SourceBus.1.2.3 bus2=LoadBus.1.2.3 length=1 units=mi r1=0.5 x1=0.8 r0=0.5 x0=0.8 normamps=600
New Load.Load1 phases=3 bus1=LoadBus.1.2.3 conn=wye model=1 kv=4.16 kw=1000 kvar=0 vminpu=0.8 vmaxpu=1.2

Set VoltageBases=[4.16]
CalcVoltageBases

Solve
```

One real line per type:

| Type | Emitted (template at) |
|---|---|
| Source | `New Circuit.TwoBus basekV=4.16 pu=1 phases=3 bus1=SourceBus.1.2.3` then `~ angle=0 R1=0.1 X1=0.5 R0=0.1 X0=0.5` (`emit.py:55-58`) |
| Line | `New Line.Line1 phases=3 bus1=SourceBus.1.2.3 bus2=LoadBus.1.2.3 length=1 units=mi r1=0.5 x1=0.8 r0=0.5 x0=0.8 normamps=600` (`emit.py:67-81`) |
| Load | `New Load.Load1 phases=3 bus1=LoadBus.1.2.3 conn=wye model=1 kv=4.16 kw=1000 kvar=0 vminpu=0.8 vmaxpu=1.2` (`emit.py:89-100`) |

Structural properties any change must preserve (READ): order is source -> lines -> loads, each list
in insertion order (`emit.py:126-128`); every number goes through one `_num` formatter at 10
significant digits with a `.` decimal (`emit.py:30-36`) - that is what makes emission byte-stable and
locale-independent; `normamps` only when set (`emit.py:79-80`); `Set VoltageBases`/`CalcVoltageBases`
from distinct bus base kV in first-seen order (`emit.py:105-111`, `:130-134`); a trailing `Solve` is
always emitted (`emit.py:136`); the header is deliberately timestamp-free (`emit.py:24-27`).

### 1.8 How `compile_project` calls them (READ, `core/session.py:642-663`)

```
with self._lock:
    issues   = validate(project)                                          # :651
    rendered = [_render_issue(i) for i in issues]                        # :652
    errors   = [l for i,l in zip(issues, rendered) if i.severity == SEVERITY_ERROR]   # :653-654
    warnings = [l for i,l in zip(issues, rendered) if i.severity != SEVERITY_ERROR]   # :655-656
    if errors:
        return CompileResult(ok=False, errors=errors, warnings=warnings,
                             data=None, source=f"project {project.name!r}")           # :657-659
    result = self.compile_script(emit_script(project))                    # :660
    return CompileResult(ok=result.ok, ..., warnings=warnings + result.warnings, ...) # :661-663
```

Two properties that matter and are already tested: validation runs **first**, and on failure the
engine is **not touched at all** (`session.py:645-648`); warnings never block the compile
(`:645-648`). `compile_project` takes a `core.builder.model.CircuitProject` directly
(`session.py:642`, imported at `:20`).

### 1.9 The 11 validator rules (READ, `core/builder/validate.py`)

The table is in the module docstring (`validate.py:13-27`); rule 11 is flagged as the one addition
beyond the original list (`:29-31`). Rules run in numeric order, each walking insertion order, for
determinism (`:30-31`, `:291-302`).

| # | Code | Sev | Trigger | Message | Lines |
|---|---|---|---|---|---|
| 1 | `NO_SOURCE` | error | `project.source is None` | "project 'X' has no source" | 114-118 |
| 2 | `UNKNOWN_BUS` | error | an element names a bus not in `buses` | "Line 'L' names unknown bus 'G'; add it with add_bus() first" | 121-138 |
| 3 | `ISLAND` | error | a bus not reachable from the source over lines (BFS) | "bus 'B' is not reachable from the source" | 141-169 |
| 4 | `DUPLICATE_BUS` | error | two bus names equal case-insensitively | "duplicate bus name 'x'; OpenDSS matches bus names case-insensitively" | 172-181 |
| 5 | `DUPLICATE_ELEMENT` | error | duplicate line or load name, case-insensitive | "duplicate line name 'X'; ..." | 184-195 |
| 6 | `BASE_KV_MISMATCH` | error | a line joins buses at different `base_kv` | "Line 'L' connects buses at different base kV (A vs B); use a Transformer, **which is not available yet**" | 198-210 |
| 7 | `INVALID_VALUE` | error | line `length`/`r1`/`x1` or load `kw`/`kv` missing, non-numeric, zero or negative | "Line 'L' length must be a positive number (got 0)" | 213-220 (field lists 44-46, predicate 83-87) |
| 8 | `PHASE_MISMATCH` | error | (8a) bus node list not within `1..phases`; (8b) element `phases` != the bus's exposed node count | "bus 'B' node list (1, 4) does not fit its 3 phases" / "Line 'L' has phases=3 but bus 'B' exposes nodes (1, 4)" | 223-248 |
| 9 | `LOAD_KV_MISMATCH` | warning | `load.kv != bus.base_kv` | "Load 'L' kv=13.2 does not match bus 'B' base kV 4.16" | 251-260 |
| 10 | `NO_LOADS` | warning | `project.loads` empty | "project 'X' has no loads" | 263-267 |
| 11 | `SELF_LOOP` | error | `line.bus1 == line.bus2` | "Line 'L' connects bus 'B' to itself; a line needs two different buses" | 270-276 |

Two safety nets, not numbered rules: `BAD_PROJECT` when the argument is not a `CircuitProject`
(`:286-289`), and `BAD_PROJECT` when any rule raises (`:303-306`). `validate` **never raises**
(`:3-8`); `has_errors` separates errors from warnings (`:64-66`).


---

## 2. Tests covering `core/builder` and `compile_project`

### 2.1 Files (RAN: `(Get-Content f).Count`; test counts from `Select-String '^def test_'`)

| File | Lines | Tests | What it pins |
|---|---:|---:|---|
| `tests/test_emitter.py` | 167 | 5 | Emitter behaviour |
| `tests/test_validator.py` | 255 | 15 | All 11 rules + order + never-raises |
| `tests/test_compile.py` | 213 | 9 | `compile_project` / `compile_script` through `CircuitSession` |
| `tests/test_parity.py` | 214 | 12 | GUI path vs MCP path on the 13-bus (not builder, but the load/solve contract) |

Fixture projects are **not** in `tests/`: they live in `tools/emit_demo.py` (64 lines),
`tools/validate_demo.py` (140), `tools/compile_demo.py` (82), and are imported by the tests
(`test_emitter.py:21`, `test_validator.py:16-23`, `test_compile.py:25-27`). The tests deliberately
share one definition with the demo the user reads (`test_emitter.py:7-8`).

**`test_emitter.py` (5):**

1. `:75-82` emission is byte-identical across calls and processes; no `\r`; ends with `\n`.
2. `:85-110` the emitted script compiles and solves to the **hand-calculated** values
   `EXPECTED_LOAD_BUS_PU = 0.960856` and `EXPECTED_SOURCE_BUS_PU = 0.992093` (:28-29), and the three
   phase angles are `-4.484 deg` and its +/-120 rotations (:104-107). This is the independent
   hand-calculation check.
3. `:113-150` node lists and phases reach OpenDSS unchanged, on a 3-phase **and** a 1-phase circuit
   (`"phases=1 bus1=SourceBus.1"`).
4. `:153-157` the committed `circuits/demo/two_bus_emitted.dss` is exactly what the emitter produces.
5. `:160-167` an element naming an unknown bus raises `ValueError` - the emitter never invents a bus.

**`test_validator.py` (15):** one test per rule, each asserting the **whole** Issue list equals
exactly that rule's issues (so a rule test also proves nothing else fired) - `:170-228`; plus the
pinned demo returns zero issues, the nine-issue "messy" project returns issues in the pre-registered
order and is stable across calls (`:231-235`), garbage input (`None`, `{}`, a project with a string
in `buses`) never raises and yields `BAD_PROJECT` (`:238-249`), and `has_errors` separates errors
from warnings (`:252-255`).

**`test_compile.py` (9, pre-registered in `docs/CHECKLIST.md` step 3):** the compiled project equals
the committed demo file *and* solves identically to loading that file (`:64-84`); the pre-registered
voltages at 1000 kW and at 2000 kW (`:87+`, constants `:34-38`); an invalid project never touches the
engine (`:184-197`); a broken script returns one clean message with the documented empty state
(`:40-42`); no file is written anywhere and the working directory is unchanged (`:135-148`); compiling
twice is stable (`:151-168`); a warning-only project still compiles (`:172-181`); and the untouched
file path still gives 0.9608 pu at bus 611 and 1.0560 pu at rg60 (`:200-213`).

### 2.2 Full suite (RAN)

```
$ .\.venv\Scripts\python.exe -m pytest --junitxml=%TEMP%\pt.xml
tests=265 failures=0 errors=0 skipped=3 time=16.832
```

**265 tests, 0 failures, 0 errors, 3 skipped -> 262 passed / 3 skipped**, ~16.8 s. The 3 skips are
the opt-in live-Ollama tests (skipped by default, `README.md:97-102`). This is the floor the project's
own rule sets: the test count must not decrease
(`docs/investigations/2026-09-30-gui-audit.md:52-53`).

Note for the next agent: the `pytest` summary line does not survive capture in this PowerShell
environment (`pytest.ini` sets `addopts = -q`; the trailing `N passed` line is swallowed). I read the
counts out of a JUnit XML written to `%TEMP%`, not out of the console.


---

## 3. Can the model represent the IEEE 13-bus today? **No.**

Assessed from `circuits/13Bus/IEEE13Nodeckt.dss` (172 lines, READ) against `core/builder/model.py`.
**No code was written to determine this.**

### 3.1 Constructs with no model support

| Construct in the 13-bus | Lines | Why the model cannot hold it |
|---|---|---|
| **Bus identity `(name, nodes)`** | 108-122, 131-141 | **The fundamental blocker.** One `Bus` has one `nodes` tuple (`model.py:30`). The feeder needs bus `675` on nodes `(1,)` for `675a`, `(2,)` for `675b`, `(3,)` for `675c`, **and** `(1,2,3)` for the 3-phase `Line.692675` and `Cap1`; likewise `650.1/650.2/650.3` and `rg60.x` for the three regulators. A single object per name cannot express this. |
| **Transformer** (5 units) | 20-22, 27, 31, 35, 41-43 | No `Transformer` type. `Sub` 115/4.16, `XFM1` 4.16/0.48, `Reg1-3` 1-phase 2.4 kV. It is also the only legal way to change voltage - rule 6 literally says "use a Transformer, which is not available yet" (`validate.py:208-209`). |
| **RegControl** (3) | 29, 33, 37 | No type. `vreg=122 band=2 ptratio=20 ctprim=700 R=3 X=9`. |
| **LineCode** (7: mtx601-607) | 51-70, 96-104 | No `LineCode` type, and `Line` has no `linecode=` field at all (`model.py:65-84`). All 11 lines reference a code (`:131-141`). |
| **Capacitance** | 96-104 | `Line` has no `c1`/`c0` and no `cmatrix`; the docstring says "There is no capacitance in Tier 1, so a line is a pure series impedance" (`model.py:70-72`). `mtx606`/`mtx607` carry a `Cmatrix`. |
| **Capacitor** (2) | 125-126 | No type. `Cap1` 3-phase 600 kvar, `Cap2` 1-phase 100 kvar. |
| **Switch** (`Line.671692`) | 145 | No type. `Switch=y` plus `r1/r0/x1/x0/c1/c0`; the emitter never writes `switch=`. |
| **`MVAsc3`/`MVAsc1`** | 12 | Our `Source` states the source impedance explicitly instead (`model.py:46-50`, emitted at `emit.py:57-58`). Derivable, but the file's own form is not representable. |
| **BusCoords** | 150 | The model has **no position field at all** - nothing in `model.py` stores x/y. |
| **`redirect` of a companion file** | 47 | `IEEELineCodes.DSS` is a separate file; the emitter only ever produces one self-contained script (`emit.py:114-137`). |

### 3.2 What *is* representable today

`Load` largely is: `kW`, `kvar`, `kV`, `Phases`, `Conn=Delta|Wye` and `Model=1|2|5` all map onto
`Load` fields, and the emitter writes `model=` verbatim (`emit.py:94`). Two caveats:
`vminpu`/`vmaxpu` are **required** in `add_load` (`model.py:163-165`) and the 13-bus loads do not
state them, so values would have to be chosen; and `Load.646` is `Phases=1 Conn=Delta` (`:113`),
which `Load.conn` can hold as a string but which rule 8 judges against the bus node count.

`Line` structure is representable only if each impedance is inlined (`r1`/`x1`/`r0`/`x0` + `length` +
`units`) and the line code is first expanded to sequence values - lossy for these codes, because
they are given as **lower-triangle R/X matrices** (`:51-70`) whose off-diagonal mutual coupling does
not survive conversion to `r1/x1/r0/x0`.

**Bottom line:** the 13-bus needs, at minimum, a bus-identity change, a Transformer, a LineCode with
capacitance, a Capacitor, a Switch and a RegControl - and the bus-identity change is the one
everything else sits on top of.


---

## 4. `core/layout.py` - what it does, and extend vs. new

### 4.1 What it is (READ, 324 lines)

| Function | Line | Role |
|---|---:|---|
| `load_busxy_csv` | 24 | read a BusXY CSV into `{bus: (x, y)}` |
| `load_embedded_busxy` | 58 | pull `!@BUSXY` out of a combined `.dss` |
| `build_bus_graph` | 91 | `nx.Graph` of base buses from `CircuitData` |
| `find_source_bus` | 104 | pick the root bus |
| `_collect_provided_coords` | 119 | geographic coordinates from any available source |
| `_auto_layout` | 169 | **layered tree layout**: BFS depth -> X axis, same-depth nodes spread on Y (`nx.bfs_tree` 214/216, `nx.shortest_path_length` 221) |
| `compute_layout` | 262 | `mode="geographic"` (provided coords, auto for the remainder, :285-298) or `mode="auto"`; also mutates `b.x/b.y` on the data (:300-304) |
| `resolve_coordinates` | 309 | chooses geographic if any bus has coords, else auto (:320-324) |

**Inputs:** a `core.models.CircuitData` (buses + element topology) plus optional paths. **Outputs:**
`dict[base_bus_name, (x, y)]` - **bus positions only, keyed by base bus**. Uses `networkx`
(import at :19), already a dependency (`requirements.txt:3`).

**Callers (RAN grep, excluding `.kilo`):** `core/session.py:11,126,674`; `app/main_window.py:27,603,
630,632,635`; `tools/render_check.py:33,115,117,118`; `main.py:79,168`.

### 4.2 Could it supply initial positions for an imported drawing? **No.**

Four reasons (READ + INFERRED):

1. **Wrong input type.** It consumes `CircuitData` extracted from the engine by `core/loader.py`. An
   imported *drawing* has a `CircuitProject`; converting one into `CircuitData` would mean building a
   throwaway model just to get coordinates back.
2. **Wrong output shape.** It returns one position per **base bus**. An editor needs a position per
   **symbol** - and, for a real feeder, per symbol *and* per routing decision: busbar width and
   handle positions, shunts hung under a bar, series devices centred between two bars, waypoints,
   rotation. None of that exists here.
3. **Coupled to the viewer.** `compute_layout` mutates the caller's data (`b.x`, `b.y`, `b.is_estimated`,
   :300-304) and is called from the session's load path (`session.py:126`). Reusing it in the builder
   would make the Qt-free drawing layer depend on the engine-extraction data model, or the viewer
   depend on the drawing model - both against the "one implementation, many callers" intent in
   `AGENTS.md:1-2`.
4. **No symbol awareness.** It knows buses and edges only.

### 4.3 Recommendation: **new module, do not extend `core/layout.py`**

Add `core/builder/autolayout.py`, a pure function
`auto_layout(project: CircuitProject) -> dict[element_key, (x, y)]`.

Reasons: (a) the survey's C2 already places autolayout in the Qt-free tier for exactly this reason;
(b) `core/layout.py`'s contract is *bus resolution for a loaded model*, a genuinely different
capability that the viewer still needs and that the editor does not; (c) keeping the new one pure
makes it pytest-testable with no engine and no Qt, which the current one is not (it needs
`CircuitData`).

Two things worth **reusing rather than re-inventing** (INFERRED):

- The **BFS-from-source depth** idea, and `networkx` generally, are already here and already a
  dependency - the new module can use `nx.bfs_tree` exactly as `layout.py:214` does.
- The **geographic-first hybrid** (`compute_layout:285-298`): use `BusCoords` when the file has them,
  fall back to auto for what is missing. For import this is the behaviour we want (the 13-bus ships
  `IEEE13Node_BusXY.csv`, `IEEE13Nodeckt.dss:150`), and it is already proven.


---

## 5. Survey gap check - which "new" modules are actually new

Restating the survey's proposed new modules against what is really in the tree (section 1 and 4):

| Survey's "new" module | Status | Evidence |
|---|---|---|
| `core/builder/connectivity.py` | **Truly new, AND not needed for the current model.** There is nothing for it to do: no terminals, no ports, no wires, no implicit junctions (`model.py:8-11`, section 1.3-1.4). It becomes necessary **only if** we adopt a terminal/edge model - which is a decision, not a given. | section 1.3, 1.4, 1.6 |
| `core/builder/phasing.py` | **Partly present, but not the same thing.** `Bus.nodes` + `node_numbers()` (`model.py:29-36`) already express OpenDSS node lists, which is what reaches the engine. The survey's module is an A/B/C *letter* layer with a different job (a user-facing phase picker). There is also **no phase-count clamp** anywhere in our model. | `model.py:29-36`; no clamp found in `model.py`/`emit.py` |
| `core/builder/import_dss.py` | **Truly new.** Nothing reads a `.dss` into a drawing; `core/loader.py` extracts a `CircuitData` for the viewer, which is a different output. | section 1.2 |
| `core/builder/autolayout.py` | **Truly new.** `core/layout.py` is bus-only and `CircuitData`-coupled (section 4.2). | section 4.2, 4.3 |
| `core/builder/passthrough.py` | **Truly new.** No equivalent anywhere; the concept does not exist in our model. | section 1.2 |
| `core/builder/project.py` (JSON save/load + schema version) | **Truly new, and more urgent than the survey implied.** `model.py` is bare dataclasses with **no `to_dict`/`from_dict` and no version field**; nothing in the tree serialises a project. | `model.py:22-170` (no serialisation); no hits for a schema/version field |

**The gap the survey missed entirely (the most important line in this table):** the survey assumed
`core/builder/model.py` was empty scaffolding to be replaced by the designer's node/port/edge
schema. It is not - it is a finished, tested, by-name model. Adopting the designer's shape would
**replace** the model, not extend it, and would invalidate `tests/test_emitter.py` (5),
`tests/test_validator.py` (15) and `tests/test_compile.py` (9) - 29 of the 265 tests. The project's
own rule (`docs/investigations/2026-09-30-gui-audit.md:52-53`) allows a test deletion only when its
subject is removed, named in the commit message. So this is a **decision with a cost**, and it should
be taken deliberately rather than by accident inside a "add connectivity.py" step.

---

## 6. Repo hygiene

### 6.1 Was the zip ever committed? **No.** (RAN)

```
$ git log --all --oneline -- opendss-designer-main.zip
(empty)
```

No commit on any ref has ever touched it. It exists only as an untracked working-tree file.

### 6.2 Any designer/React contamination in tracked code? **No.** (RAN)

`git grep -n -i -I -e <pattern> -- . ':(exclude).kilo'` over the **tracked** tree, for
`opendss_designer`, `rsparks3`, `React Flow`, `xyflow`, `Xyflow`, `@xyflow`:

| Pattern | Hits |
|---|---|
| `opendss_designer` | no hits |
| `rsparks3` | no hits |
| `React Flow` | no hits |
| `xyflow` | no hits |
| `Xyflow` | no hits |
| `@xyflow` | no hits |

The tracked tree is clean. Nothing in `core/`, `app/`, `tests/`, `tools/`, `mcp_server/`, `docs/` or
`circuits/` references the designer package, the author, or React Flow.

### 6.3 Recommendation - NOT performed

Current `.gitignore` (READ, 7 lines): `.venv/`, `__pycache__/`, `.pytest_cache/`, `build/`, `dist/`,
`.kilo/`, `selfcheck.log`. The zip is **not** ignored, which is why it shows up in `git status`.

Recommended, for the owner to approve:

1. **Move the zip out of the repo** to a reference location, e.g.
   `%USERPROFILE%\Downloads\opendss-designer-main.zip` or a sibling folder. The extracted copy this
   survey read is already at `%TEMP%\odD2\opendss-designer-main`, so nothing in the repo is needed
   for future reference.
2. **Add one line to `.gitignore`**: `opendss-designer-main.zip` - a literal name, not a `*.zip`
   wildcard (the repo legitimately contains no zip today, but a broad pattern would silently swallow
   a future user asset).
3. If the zip is *meant* to be part of the project record instead, the alternative is to commit it
   deliberately in its own commit with a note. **Recommendation: do not** - 6.2 shows the tree is
   currently free of it, and a 10 MB+ vendored archive in the history is a permanent liability for no
   benefit (the survey's findings live in the report, not in the archive).

I have not moved the file and have not edited `.gitignore`.


---

## 7. Step 1, re-scoped

The survey's Step 1 was "drawing model + connectivity" with files
`core/builder/connectivity.py`, `core/builder/phasing.py`, `tests/test_connectivity.py`, and a
pre-registered outcome of "16 buses, naming stable across a re-run".

**The audit contradicts all of that** (section 1.3, 1.4, 1.6): there are no terminals to union-find,
and the "16 buses" number is a property of loading the *file*, not of a drawn project.

### 7.1 Proposed Step 1 - bus identity `(name, nodes)` + Transformer

**Goal.** Make the model able to say what the 13-bus actually says: the same bus *name* reached on
different node sets, and a change of voltage level. Nothing else changes.

**Scope (exact).**

| Item | Detail |
|---|---|
| Files to change | `core/builder/model.py`, `core/builder/emit.py`, `core/builder/validate.py` |
| Files to add | `tests/test_bus_identity.py`, `tests/test_transformer.py` |
| Files to **not** touch | `core/session.py`, `mcp_server/`, `tools/`, `app/`, `circuits/**` |
| `model.py` | let several `Bus` objects share a name when their `nodes` differ; add `node_key` = `(name, nodes)`; add `bus_by_key`; keep `bus_by_name` working for the existing single-node-set case so nothing else changes; **do not** remove `add_bus`'s duplicate-name guard, add an explicit opt-in instead |
| `model.py` | add a `Transformer` dataclass: `name`, windings (`kv`, `kva`, `conn` each), `phases`, `xhl`, `pct_loadloss`, and an `add_transformer` helper on `CircuitProject` |
| `emit.py` | emit `New Transformer.<name> phases=.. windings=N buses=(..) conns=(..) kvs=(..) kvas=(..) xhl=.. %loadloss=..` **after** the source and **before** lines, keeping the existing `_num` formatter and the insertion-order contract (`emit.py:126-128` unchanged in spirit) |
| `validate.py` | re-point rule 6 at transformers (a transformer is now the legal way to change kV) and make rules 2/3/8 resolve buses by `node_key`; rules 1, 4, 5, 7, 9, 10, 11 keep their current meaning and message text |
| Docs | one docs-only commit, per `AGENTS.md:5` |

**Pre-registered expected outcome** (state these *before* writing the code):

1. The existing suite still passes: **265 tests, 3 skipped, 0 failures**, with **no existing test
   modified or deleted** - specifically `tests/test_emitter.py` (5), `tests/test_validator.py` (15)
   and `tests/test_compile.py` (9) are untouched, because their fixtures use a single node set per bus.
2. `emit_script` on the existing two-bus demo is **byte-identical** to today's
   `circuits/demo/two_bus_emitted.dss` (the check `test_emitter.py:153-157` already makes).
3. A new sub-model of the 13-bus - `SourceBus` -> `Sub` (115/4.16) -> `650` -> `Line.650632` ->
   `632` - emits a script that compiles with **no OpenDSS error** and solves.
4. That sub-model's voltage at `632` matches a **hand calculation** recorded in the step's checklist
   doc before the code is written, to **+/-1e-3 pu**. The independent check must be arithmetic, not
   another of our own tests.
5. Two `Bus` objects named `650` with `nodes=(1,)` and `nodes=(2,)` are allowed; two with the *same*
   `nodes` are still rejected.
6. The new tests raise the total to **>= 269** (265 + >= 4 new).

**Falsification condition - stop and report if any of these happen:**

- any existing test in `test_emitter.py` / `test_validator.py` / `test_compile.py` has to change, or
  the total drops below 265;
- `emit_script(two_bus_project())` is no longer byte-identical to the committed demo file;
- the emitted 13-bus sub-model raises an OpenDSS error, or its `632` voltage misses the hand
  calculation by more than 1e-3 pu;
- the bus-identity change forces `bus_by_name` callers (i.e. `emit.py:39-46`, `validate.py:121-138`)
  to guess which of several same-named buses was meant.

**Why this and not the survey's version.** Connectivity and phasing are the right modules for a
*terminal-based* model. We do not have one, and choosing to get one is a larger decision than a
single step (section 5). Bus identity plus a transformer is the smallest change that converts "the
model cannot express a real feeder" into "it can express the backbone of one", and it keeps the 262
passing tests as the safety net the next, riskier step will need.

### 7.2 Steps after it (outline only, not proposed for approval)

| Step | Content | Depends on |
|---|---|---|
| 2 | `LineCode` + capacitance on `Line` (`linecode=`, `c1`/`c0`) | 1 |
| 3 | `Capacitor`, `Switch`/breaker | 1 |
| 4 | `Regulator` = transformer + `RegControl` | 1 |
| 5 | results extraction in `CircuitSession` (the C4 proposal) - **needs your approval to edit `core/session.py`** | 1 |
| 6 | `core/builder/autolayout.py` (section 4.3) | 1 |
| 7 | Qt layer: symbols, scene, palette, properties, overlays, tables | 1-4 |

---

## 8. Decisions this pre-flight surfaces

1. **Keep the by-name model, or adopt the designer's terminal/edge model?** Everything in sections
   3, 5 and 7 follows from this. Keeping it: the 262 tests survive, Step 1 is small. Adopting the
   designer's: a better fit for drawn wires, but 29 tests change and the emitter/validator are
   rewritten.
2. **Approve the re-scoped Step 1** (section 7.1) or redirect it.
3. **Approve editing `core/session.py`** for element loading/flows (the survey C4 proposal) - out of
   scope for this task, and nothing in Step 1 needs it.
4. **Approve the two hygiene actions** in section 6.3 (move the zip; add the `.gitignore` line).

