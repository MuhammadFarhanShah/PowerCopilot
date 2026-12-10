# ETAP Property Editor Implementation Plan

## 1. Carried-Property Sets
- **Transformer**: T1: `windings` (list: `kv`, `kva`, `conn`), `phases` [Carried/Emitted; migrate flat legacy]. T2: `xhl`, `%loadloss` [Carried/Emitted]; `xht`, `xlt` [Emitted 3-wdg]; `tap`, `mintap`, `maxtap`, `numtaps` [Need Import+Compiler]; absorbed regulator (`vreg`, `band`, `ptratio`, `ctprim`, `r`, `x`, `maxtapchange`, `tapnum`, `enabled`) [Carried/Emitted]. T3: `%noloadloss`, `%imag`, `normhkva`, `emerghkva`, `sub` [Need Import+Compiler].
- **Line**: T1: `phases`, `bus1`, `bus2`, `length`, `units` [Carried/Emitted]. T2: `linecode`, `r1`, `x1`, `r0`, `x0`, `c1`, `c0` [Carried/Emitted]. T3: `normamps` [Emitted]; `emergamps`, `rmatrix`, `xmatrix`, `cmatrix` [Need Import+Compiler].
- **Load**: T1: `phases`, `bus1`, `kv`, `kw`, `conn`, `model` [Carried/Emitted]. T2: `pf` [Carried/Emitted]; `kvar` [Need Import+Compiler fix]; `vminpu` [Carried/Emitted]; `vmaxpu` [Need Import+Compiler]. T3: `status`, `cvrwatts`, `cvrvars`, `kwh`, `daily`/`loadshape` [loadshape Carried/Emitted; rest Need Import+Compiler].
- **Vsource**: T1: `phases`, `bus1`, `basekv`, `pu`, `angle`, `frequency` [Carried/Emitted]. T2: `r1`, `x1`, `r0`, `x0`, `mvasc3`, `mvasc1` [Carried/Emitted]; `x1r1`, `x0r0` [Need Import+Compiler]. T3: `isc3`, `isc1`, `basemva` [Need Import+Compiler].
- **Capacitor**: T1: `phases`, `bus1`, `kv`, `kvar`, `conn` [Carried/Emitted]. T2: `numsteps` [Carried/Emitted]. T3: `normamps`, `emergamps`, `cuf`, `states` [Need Import+Compiler].
- **Generator**: T1: `phases`, `bus1`, `kv`, `kw`, `conn`, `model` [Carried/Emitted]. T2: `pf` [Carried/Emitted]; `kvar`, `vpu` [vpu Emitted for model 3; kvar Need Import+Compiler]. T3: `vminpu`, `vmaxpu`, `dispmode`, `daily` [Need Import+Compiler].

## 2. Transformer Template Mapping & Derived Math
- **Tab 1: Info**: Group `General`: ID (`name`, str), Phases (`phases`, int), Service (`enabled`, bool). Group `Windings`: Count (`windings` len, int 2-3).
- **Tab 2: Rating**: Group `Primary`: Rated kV (`windings[0].kv`, kV), Rated kVA (`windings[0].kva`, kVA), Conn (`windings[0].conn`, wye/delta). Group `Secondary`: Rated kV (`windings[1].kv`, kV), Rated kVA (`windings[1].kva`, kVA), Conn (`windings[1].conn`, wye/delta). Group `Tertiary` (if 3-wdg): Rated kV (`windings[2].kv`), Rated kVA (`windings[2].kva`), Conn (`windings[2].conn`).
- **Tab 3: Impedance**: Group `Positive Sequence`: `%R` = stored `pctloadloss` (%), `%X` = stored `xhl` (%). Derived: `%Z = sqrt(%R^2 + %X^2)`, `X/R = %X / %R`, `R/X = %R / %X`. Inverse edit transform: given `%Z` and `X/R` -> `%R = %Z / sqrt(1 + (X/R)^2)`, `%X = %R * (X/R)`, saving to `pctloadloss` and `xhl`. If 3-wdg: `xht`, `xlt` (%X). Group `No-Load`: `%noloadloss` (%), `%imag` (%). (Dropped: Zero row, Z Variation, Z Tolerance, Altitude, Ambient, MFR).
- **Tab 4: Tap / Regulation**: Group `Fixed Taps`: `tap` (pu), `mintap` (pu), `maxtap` (pu), `numtaps` (int). Group `RegControl` (absorbed): `vreg` (V), `band` (V), `ptratio`, `ctprim` (A), `r` (V), `x` (V), `maxtapchange`, `tapnum` (step), `enabled` (regulation on/off).
- **Tab 5: Other**: Group `Unmodelled Properties`: table of `params["extra"]` ({dss_name: raw_str}).

## 3. Ingestion Choke Point
- **Module + Signature**: `core/designer/normalize.py:normalize_element_params(kind: str, params: dict | None) -> dict`.
- **Contract**: Idempotent. (1) Migrates legacy flat shapes (e.g. transformer flat `kv`/`kva`/`conn` -> `windings: [...]`). (2) Fills missing defaults from canonical `FIELD_DEFS[kind]`. (3) Isolates unrecognised DSS properties into `params["extra"] = {k: v}` (modelled keys always win).
- **Exact 3 Call Sites**:
  1. Importer: `core/designer/importer.py` on node/edge creation before appending to circuit.
  2. Canvas placement: `app/scene.py:create_symbol` / `add_symbol` when dropping from palette.
  3. AI adoption: `app/editor_window.py` in `_adopt_reactor_change`, `_adopt_capacitor_change`, `_place_new_shunt_symbol`, `_adopt_tap_change`.

## 4. Lossless Import Audit
- `Load kvar -> pf`: FIX. Store both `kw` and `kvar`; compute `pf` only if `kvar` omitted. Compiler emits `kvar` or `pf` faithfully.
- `RegControl winding/delay/reversible/tapdelay`: FIX. Store in regulator params; compiler emits on `new regcontrol.` line.
- `Linecode matrix vs sequence`: ACCEPT. Geometry lines convert to synthetic `LineCodeSpec` with exact matrices; engine physics are identical.
- `Transformer %noloadloss / %imag / normhkva / emerghkva`: FIX. Retain in params; compiler emits on `new transformer.` line.
- `Line normamps / emergamps`: FIX. Store in params; compiler emits on `new line.` line.
- `Capacitor normamps / emergamps`: FIX. Retain in params; compiler emits on `new capacitor.` line.

## 5. Qt-Free FieldDef Schema
- **Schema**: In `core/designer/field_defs.py`:
  `FieldDef(id: str, label: str, kind: str, unit: str = "", min: float | None = None, max: float | None = None, choices: tuple[str, ...] = (), default: Any = None, tab: str = "General", group: str = "General", tier: int = 1, dss_name: str = "", read_only: bool = False, derived: bool = False, show_if: tuple = ())`.
- **Migration**: `core/designer/field_defs.py` becomes the single source of truth for definitions and defaults. `app/properties.py:Field` wraps or subclasses `FieldDef` for Qt widget generation. `FIELDS` in `app/properties.py` is dynamically generated from `FIELD_DEFS`.

## 6. Implementation Pieces (3-7)
- **Piece 3: Core Defs + Normalize + Derived Math**
  - Files: `core/designer/field_defs.py` (new), `core/designer/normalize.py` (new), `core/designer/derived_math.py` (new).
  - Tests added: `tests/designer/test_field_defs.py`, `tests/designer/test_normalize.py`, `tests/designer/test_derived_math.py`.
  - Likely breaks: None (all new modules).
  - Exit check: `pytest` passes; normalize idempotent; bidirectional `%Z`/`X/R` <-> `%loadloss`/`xhl` round-trips to <1e-6 error.
- **Piece 4: Convergence + Lossless Import + Compiler Emit + Round-Trip Tests**
  - Files: `core/designer/importer.py`, `core/designer/compiler.py`, `app/scene.py`, `app/editor_window.py`.
  - Tests added: `tests/designer/test_lossless_roundtrip.py` (verifies DSS import, manual placement, AI adoption).
  - Likely breaks: `tests/designer/test_importer.py`, `tests/designer/test_compiler.py` (compiler output formatting).
  - Exit check: `main.py --selfcheck circuits\13Bus\IEEE13Nodeckt.dss` PASS; all 3 origins compile losslessly; extra properties round-trip.
- **Piece 5: Dialog Engine + Transformer + Undo + Double-Click**
  - Files: `app/dialogs/element_dialog.py` (new), `app/dialogs/transformer_dialog.py` (new), `app/editor_window.py`, `app/commands.py`.
  - Tests added: `tests/test_transformer_dialog.py`.
  - Likely breaks: `tests/test_properties_dialog.py` (double-click opens new dialog).
  - Exit check: Double-click Transformer opens modal tabs; OK pushes 1 SetParam macro for changed keys; Cancel discards; impedance auto-derives.
- **Piece 6: Line / Load / Vsource / Capacitor / Generator**
  - Files: `app/dialogs/line_dialog.py`, `app/dialogs/load_dialog.py`, `app/dialogs/vsource_dialog.py`, `app/dialogs/shunt_dialog.py`, `app/dialogs/generator_dialog.py`, `app/items_edge.py`, `app/editor_window.py`.
  - Tests added: `tests/test_tier_elements_dialog.py`, `tests/test_wire_properties.py`.
  - Likely breaks: `tests/test_editor_window.py` (wire double-click handling).
  - Exit check: WireItem and Tier-1 element double-clicks open dialog; line sequence vs linecode switches; load kw/kvar/pf sync.
- **Piece 7: Remaining Classes + Footer + Banner**
  - Files: `app/dialogs/generic_dialog.py`, `app/dialogs/element_dialog.py` (banner/footer), `app/properties.py`.
  - Tests added: `tests/test_dialog_navigation.py`, `tests/test_remaining_elements_dialog.py`.
  - Likely breaks: `tests/test_properties.py` (sync with core definitions).
  - Exit check: Footer Prev/Next + ID picker cycle same-class elements; top banner shows ID/status/kV; all 21 classes open; dock uses shared defs.

## 7. Risks & Mitigations
1. **Circular signal loops in derived fields (%Z <-> X/R)**: Use `blockSignals(True)` during programmatic field updates with an active editing lock.
2. **Multi-winding schema mismatch (flat vs list)**: `normalize_element_params` unconditionally coerces legacy flat keys to `windings` list at all choke points.
3. **Invalid extra DSS properties breaking compiler**: Validate extra keys against regex `^[a-zA-Z0-9_\-]+$`; quote values; drop dangerous strings.
4. **Cancelled dialog leaving dirty canvas state**: Dialog edits a deep copy of params (`copy.deepcopy`); canvas is only modified on dialog `Accepted`.
5. **WireItem disambiguation (bus tie vs power line)**: Inspect `edge_type`; only edit electrical line properties when `edge_type == "line"`.
6. **RegControl divergence from Transformer**: Store regulator settings in transformer params dict; compiler emits both objects in one atomic block.
