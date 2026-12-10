# Step 0 Engine Verification Results

## a. Transformer 2-Winding Impedance (%loadloss, %r, xhl, %Z, X/R)
- `%loadloss=1.0, xhl=5.0`: OpenDSS splits %loadloss equally into `%r=0.5` per winding (`wdg=1 %r=0.5, wdg=2 %r=0.5`).
- Unequal %r: `wdg=1 %r=0.4, wdg=2 %r=0.6` yields total `%loadloss=1.0` (sum of per-winding %r).
- `%Z = sqrt(xhl^2 + %loadloss^2) = sqrt(5^2 + 1^2) = 5.09902%` and `X/R = xhl/%loadloss = 5.0/1.0 = 5.0` hold exactly.

## b. Transformer Taps & Regulator Conflict
- `tap`, `mintap`, `maxtap`, `numtaps` are per-winding properties in OpenDSS (`wdg=N` or `taps=[...]` array).
- `compiler.py:483` emits no tap properties for standard `transformer` elements.
- `compiler.py:522-538` emits `regcontrol.{name}` hardcoding `winding=2` with integer step `tapnum` (-16..+16).
- Conflict: On `regcontrol`, tap position is an integer step `tapnum` on winding 2 (`tap = 1.0 + tapnum * 0.00625`), whereas OpenDSS `transformer` stores per-winding float pu taps (`tap=1.05`). Editing transformer winding 2 pu tap vs regcontrol `tapnum` creates dual conflicting representations of the same tap.

## c. Load PF vs kVAR Sign Convention & Precedence
- Sign convention: `pf > 0` (e.g. 0.85) produces `+kvar` (619.74 kvar, lagging/inductive); `pf < 0` produces `-kvar` (-619.74 kvar, leading/capacitive).
- Precedence: When `kw`, `pf`, and `kvar` are specified, `kvar` takes precedence over `pf`. OpenDSS computes PF from `kw` and `kvar` (`kw / sqrt(kw^2 + kvar^2)`), overriding `pf`.

## d. Full Load Amps (FLA)
- 3-phase: `FLA = kVA / (sqrt(3) * kV)`. For 5000 kVA, 115 kV wdg 1: `FLA = 25.1022 A` (OpenDSS `NormAmps=27.6124 A` = 1.1 * FLA).
- 1-phase: `FLA = kVA / kV`. For 100 kVA, 66.4 kV wdg 1: `FLA = 1.5060 A` (OpenDSS `NormAmps=1.6566 A` = 1.1 * FLA).

## e. Real Property Names
- Extracted via engine `AllPropertyNames()` into `tests/designer/fixtures/dss_property_names.json`.
- Transformer: 57, Line: 38, Load: 42, Vsource: 35, Capacitor: 21, Generator: 48 properties.

## f. Bus Storage vs Connectivity
- `bus1`/`bus2` are NOT stored in `SymbolItem.params` or `WireItem.params`.
- Connectivity synthesis: `core/designer/connectivity.py:73-192` computes `node_buses` and `line_buses` via DSU.
- `compiler.py:261, 457, 544` reads `conn.node_buses[n.id]` and `conn.line_buses[e.id]`.
- `app/scene.py:570-587` builds `CircuitNode`/`CircuitEdge` without `bus1`/`bus2` in `params`.
- `app/properties.py:95-255` has no `bus1`/`bus2` in `FIELDS`.
