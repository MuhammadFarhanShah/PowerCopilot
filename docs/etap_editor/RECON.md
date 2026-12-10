# ETAP Property Editor Reconnaissance

## A. Storage
- **Origin 1 (Open .dss)**: `app/editor_window.py:2469` (`open_dss`) calls `core/designer/importer.py:49` (`import_dss_path`), creating `core/designer/model.py:40` `CircuitNode` (`id`, `type`, `params`) and `CircuitEdge`. Then `app/scene.py:605` (`load_circuit`) creates `app/symbols.py:225` `SymbolItem` with `symbol.params = dict(node.params)` (`app/symbols.py:399`) and `app/items_edge.py:80` `WireItem` with `wire.params`. Note: `core/loader.py:150` loads `.dss` into `core/models.py:71` `ElementInfo` (`properties: dict[str, str]`), but the editor canvas does not use `core/loader.py` (only the old viewer `app/main_window.py:202` and `CircuitSession` use it).
- **Origin 2 (Hand-drawn)**: `app/palette.py:52` drag/click -> `app/scene.py:215` (`add_symbol`) -> `make_symbol` (`app/symbols.py:1383`). Fresh item has `symbol.params = {}` (`app/symbols.py:399`). Edits via `app/properties.py:431` (`PropertiesPanel`) push `app/commands.py:232` `SetParam`, mutating `symbol.params[key]` (`app/commands.py:253`).
- **Origin 3 (AI-placed)**: In-memory mutation in `core/session.py:554-634` under `ENGINE_LOCK`. `app/editor_window.py:3268` (`_adopt_ai_change`): `_adopt_tap_change` (3350) updates `symbol.params["tapnum"]` / `["enabled"]`; `_adopt_reactor_change` (3380) / `_adopt_capacitor_change` (3419) calls `scene.create_symbol(kind, pos, params)` and pushes `AddSymbol` (`app/commands.py:22`) + `ConnectEdge` (169).
- **Divergences & Truth**: There is NO single model. 4 representations exist: (1) `SymbolItem.params` / `WireItem.params` dicts on canvas; (2) `core/designer/model.py:40` Pydantic `CircuitNode`/`CircuitEdge`; (3) `core/models.py:71` dataclass `ElementInfo.properties` (subclasses `LineInfo`/`TransformerInfo` in `core/models.py:89` are never instantiated by loader); (4) `core/builder/model.py` (`Bus`, `Line`, `Load` — unused by editor GUI). **Source of truth on canvas is `SymbolItem.params` and `WireItem.params`.**

## B. .dss Import
- **Completeness**: Import drops all properties not explicitly handled in `core/designer/importer.py`.
- **Passthrough**: `core/designer/passthrough.py:9` and `importer.py:348` preserve verbatim raw DSS lines for unsupported/unmodelled classes (`Monitor`, `EnergyMeter`, `CapControl`, etc.) into `circuit.passthrough`. Passthrough does NOT save unmodelled properties of supported elements.
- **IEEE13Nodeckt.dss Audit**:
  - `Transformer.Sub` (`IEEE13Nodeckt.dss:20`): kept in `params` (`importer.py:650`) -> `name`, `phases`, `windings` (list of dicts `[{'kv':115,'kva':5000,'conn':'delta'}, {'kv':4.16,'kva':5000,'conn':'wye'}]`), `xhl` (0.008), `pctloadloss` (0.001); dropped -> `%noloadloss`, `%imag`, `ppm_antifloat`, `bank`, `xfmrcode`, `normamps`, `emergamps`, all 50+ other OpenDSS props.
  - `Line.650632` (`IEEE13Nodeckt.dss:131`): kept in edge `params` (`importer.py:755`) -> `name`, `phases`, `length` (2000), `units` ('ft'), `linecode` ('mtx601'); dropped -> `normamps`, `emergamps`, `faultrate`, `ratings`, line matrix expansion.
  - `Load.671` (`IEEE13Nodeckt.dss:108`): kept in `params` (`importer.py:804`) -> `name`, `phases`, `kv` (4.16), `kw` (1155), `pf` (0.8682), `conn` ('delta'), `model` (1), `vminpu` (0.95), `phasing` ('ABC'); dropped -> `kvar` (converted to pf), `vmaxpu`, `cvrwatts`, `cvrvars`, `kwh`, `numcust`, `zipv`, `daily`, `yearly`.
  - `Capacitor.Cap1` (`IEEE13Nodeckt.dss:125`): kept in `params` (`importer.py:823`) -> `name`, `phases`, `kv` (4.16), `kvar` (600), `conn` ('wye'), `numsteps` (1); dropped -> `cmatrix`, `harm`, `states`, `normamps`, `emergamps`.
  - `RegControl.Reg1` (`IEEE13Nodeckt.dss:29`): absorbed into node `regulator` (`importer.py:613,675`) -> `name`, `phases`, `kv`, `kva`, `conn`, `xhl`, `pctloadloss`, `vreg` (122), `band` (2), `ptratio` (20), `ctprim` (700), `r` (3), `x` (9), `maxtapchange` (16); dropped -> RegControl separate identity, `winding` (forced 2), `delay`, `reversible`, `tapdelay`.

## C. AI Path
- AI mutations execute via MCP tools (`mcp_server/tools.py:715`) calling `core/session.py:554-634` under `ENGINE_LOCK`.
- Adoption into drawing: `app/editor_window.py:3268` (`_adopt_ai_change`) writes directly to canvas `SymbolItem.params` via `QUndoCommand`s (`SetParam`, `AddSymbol`, `ConnectEdge`).
- AI elements end up on canvas as identical `SymbolItem` instances. They carry only minimal params passed in the modification dict (`name`, `kv`, `kvar`, `phases`, `conn`, `tapnum`, `enabled`).
- AI snapshot: `app/ai_snapshot.py:46` takes `scene.to_circuit()` (`app/scene.py:540`) -> `core/designer/compiler.py:202` (`compile_circuit`) -> `_canvas/current.dss`.

## D. Manual Path
- Sequence: `app/palette.py:52` -> `app/scene.py:215` (`add_symbol`) -> `app/scene.py:194` (`create_symbol`) -> `app/symbols.py:1383` (`make_symbol`) -> `app/commands.py:22` (`AddSymbol`).
- Fresh symbol properties: `self.params = {}` (`app/symbols.py:399`). It holds no properties initially.
- Defaults defined in two places: (1) GUI field defaults in `app/properties.py:94-255` (`Field.default`); (2) compiler defaults in `core/designer/compiler.py:257-745` (e.g., `_num(p, "kw", 100.0)`).

## E. Property Inventory (21 Drawable Classes in `core/registry.py:68-121`)
| Class | Exists in OpenDSS | Stored by Program | Emitted to .dss | Shown in app/properties.py |
|---|:---:|:---:|:---:|:---:|
| **Transformer** | 57 | loader: 57; importer: 5 | 8 (`compiler.py:483`) | 10 (`app/properties.py:129`) |
| **Line** | 38 | loader: 38; importer: 5 | 7 (`compiler.py:576`) | 0 (no fields in `FIELDS`) |
| **Load** | 42 | loader: 42; importer: 9 | 7 (`compiler.py:692`) | 8 (`app/properties.py:114`) |
| **Vsource** | 35 | loader: 35; importer: 7 | 6 (`compiler.py:276`) | 9 (`app/properties.py:95`) |
| **Capacitor** | 21 | loader: 21; importer: 6 | 6 (`compiler.py:707`) | 6 (`app/properties.py:143`) |
| **Generator** | 48 | loader: 48; importer: 7 | 7 (`compiler.py:744`) | 8 (`app/properties.py:220`) |

- **Other 15 classes (OpenDSS count / UI field count / Gap)**: Storage (65/12/53), PVSystem (54/9/45), Relay (53/7/46), RegControl (35/10/25 in regulator), Reactor (27/5/22), Recloser (27/9/18), EnergyMeter (27/0/27), CapControl (26/0/26), GICLine (19/0/19), Isource (15/0/15), Sensor (15/0/15), GICSource (14/0/14), Fuse (13/5/8), SwtControl (11/0/11), Monitor (10/0/10).
- **UI vs Stored Value Divergences**:
  - `Transformer`: UI exposes flat `kv`/`kva` (`properties.py:131`), but OpenDSS and importer store arrays (`kvs`, `kVAs`, or `windings: list[dict]`). Importer transformers thus show default kV in UI. `%Z` and `X/R` in ETAP are derived: `%Z = sqrt(XHL^2 + %LoadLoss^2)`, `X/R = XHL / %LoadLoss`.
  - `Load`: OpenDSS accepts `kw` and `kvar`; importer converts `kvar` to `pf` (`importer.py:808`), dropping raw `kvar`.
  - `Line`: OpenDSS supports sequence impedances or LineCode; length has units (`ft`, `m`, `km`, `mi`); not in `FIELDS`.
  - `Capacitor`: `normamps` shown in `app/properties.py:147` is ignored by `compiler.py:707`.

## F. Existing GUI
- **Field Form**: `app/properties.py:44` (`Field` dataclass: `kind` number/int/text/choice/bool, `unit`, `min/max`, `show_if`). `widget_for` (263) creates Qt spinboxes/combos/lineedits/checkboxes. `_on_edited` (431) emits `changed(key, value)`. `EditorWindow._on_param_changed` (`app/editor_window.py:1388`) pushes `SetParam` to `undo_stack`.
- **Separation vs Extension**: `PropertiesPanel` (`properties.py:362`) is a single `QFormLayout` side panel. It lacks tabs, banners, group boxes, derived read-only fields, and footer navigation. A separate dialog engine in `app/` is needed.
- **`core/property_docs.py:44`**: Contains 150+ one-sentence descriptions for property names; used by `app/inspector.py:284` for tooltips.
- **Double-click hook**: Already hooked in `EditorView.mouseDoubleClickEvent` (`app/editor_window.py:795`) -> `item_double_clicked` signal (248) -> `EditorWindow._on_item_double_clicked` (1361), currently opening `_properties_dialog.show_for(item)`. Line items (`WireItem`) are currently ignored at line 1381 (`if not isinstance(item, SymbolItem): return`).

## G. Apply Path
- No generic "edit property X of element Y" exists in `core/session.py`.
- On canvas, property writes use `app/commands.py:232` `SetParam(scene, symbol, key, before, value)`. Multiple edits can be grouped under `undo_stack.beginMacro()` (`editor_window.py:3368`).
- Engine sync: `_on_param_changed` calls `EditorWindow.refresh_script()` (`app/editor_window.py:1398`), regenerating OpenDSS script via `compiler.py`. Engine in-memory state is recompiled on Study > Compile/Solve or AI turn. Disk `.dss` is never touched.

## H. Layer Check
- Proposal: Qt-free field definitions and validation/derived calculation in `core/`, dialog UI in `app/`.
- Rule checks:
  - `AGENTS.md` Rule 1: One capability in `core/`. Compliant.
  - `test_only_core_imports_opendssdirect` (`tests/test_engine_lock.py:386`): Dialog in `app/` will NOT import `opendssdirect`. Compliant.
  - `core/` Qt-freedom (`core/models.py:4`): Core field definitions must use dataclasses/pydantic, no PySide6 imports. Compliant.
  - `QUndoCommand` constraint: `QUndoCommand` subclasses MUST live in `app/commands.py` because they require PySide6.

## Open Decisions
1. **Modal vs Non-Modal**: Should the dialog be modal (`QDialog.exec()`, standard ETAP) or non-modal (`show()`, allowing simultaneous canvas inspection and avoid test-blocking)?
2. **Apply / Undo Granularity**: Should pressing OK push a single composite `QUndoCommand` macro for all edited fields, and Cancel revert unapplied field edits?
3. **Transformer Multi-Winding Model**: DSS and `importer.py` use per-winding dicts (`windings: list[dict]`), while `app/properties.py` has flat `kv`/`kva`. Should the core schema store structured winding arrays in `symbol.params`?
4. **Line / Edge Support**: Lines are drawn as `WireItem` edges with `wire.params` and omitted from `FIELDS`. Should Line get a full dialog tab set and double-click handler?
5. **Direct Engine Sync vs Compile-on-Demand**: Should dialog OK only write `symbol.params` on canvas (relying on `compile_circuit` before solve), or also execute live engine `Edit` commands when already solved?
6. **Preservation of Unmodelled Properties**: Should `symbol.params` retain an `extra_properties` dict for unmodelled properties from `.dss` import, or continue dropping them?
7. **Footer Navigation Scope**: Should Prev/Next footer arrows cycle through elements of the same class (e.g. all Transformers), or all elements across the circuit?
8. **Coexistence with Properties Dock/Dialog**: Should the ETAP editor replace `PropertiesDialog`/`PropertiesPanel` entirely, or keep `PropertiesPanel` as an auxiliary inspector?
