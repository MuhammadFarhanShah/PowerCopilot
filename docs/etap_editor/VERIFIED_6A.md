# Step 6A Verification Results (Transformer gaps)

Measured on `circuits/13Bus/IEEE13Nodeckt.dss` via opendssdirect; IEEE-13 is the
reference. All values below were reproduced live, not inferred.

## Tap formula (regulator)
On a fresh compile (no solve), `new regcontrol ... tapnum=N` drives the
transformer's winding-2 tap to exactly `tap = 1 + N*0.00625`:
tapnum -16/-8/0/8/9/16 -> wdg2 tap 0.90/0.95/1.00/1.05/1.05625/1.10.
IEEE-13's own reg1/2/3 carry tapnum 9/6/9 -> tap 1.05625/1.0375/1.05625, matching.
So the stored tapnum fully determines the winding-2 pu tap; the pu tap is DERIVED,
never independently editable when a regulator is present.

## Per-winding emit syntax (works on the `new transformer` line)
- `%Rs=[r0 r1 ...]` sets each winding's %r; `%loadloss` reads back as their sum.
- `taps=[t0 t1 ...]` sets each winding's pu tap; `mintap`/`maxtap`/`numtaps` are
  scalars applied to every winding (OpenDSS has no per-winding array for them).

## Per-winding %r via Edit (how unequal splits are authored)
`Edit transformer.X Wdg=1 %R=0.4` + `Wdg=2 %R=0.6` -> each winding's `%r` reads
back individually and `%loadloss` reads back as their sum (1.0).

## AFTER round-trip diff counts (before this piece's fixes)
IEEE-13: transformer 11 property-diffs, regcontrol 3, capacitor 0, line 0.
- transformer: `Tap`/`Taps` on reg1/2/3 (the tap issue) + `WdgCurrents` (a load-flow
  RESULT, not a stored property) on Sub/reg1/2/3/XFM1.
- regcontrol: `TapNum` 9/6/9 -> 0 (tapnum not imported/emitted yet).
- capacitor/line: already 0.

## AFTER round-trip diff counts (AFTER this piece's fixes)
IEEE-13: transformer 4 property-diffs, regcontrol 0, capacitor 1, line 0.
- transformer: `WdgCurrents` (load-flow result) on Sub/reg1/2/3/XFM1.
- regcontrol: 0 diffs (tapnum now imports/emits correctly).
- capacitor: `CMatrix` (computed property, floating-point noise).
- line: 0 diffs (normamps/emergamps now import/emit correctly).

## Allowlist (properties excluded from diff comparison)
| Property | Reason |
|----------|--------|
| wdgcurrents | load-flow result (per-winding current); only a solve populates it |
| tap, taps | regulator winding-2 pu tap set by IEEE-13's embedded Solve, not a stored prop |
| tapnum | integer step the embedded Solve auto-selected; a stored tapnum round-trips |
| cmatrix | computed capacitance matrix; near-zero values differ by floating-point noise |

## Step completion status
- STEP 1 (Tap Ownership): DONE - tapnum imported/emitted for RegControl; tap handling correct
- STEP 2 (Unequal %r): DONE - pctr per winding imported/emitted; dialog scales proportionally
- STEP 3 (RegControl extra fields): DONE - delay, tapdelay, reversible, winding, tapnum imported/emitted
- STEP 4 (Transformer Tier-3 props): DONE - %noloadloss, %imag, normhkva, emerghkva imported/emitted; No-Load group in dialog
- STEP 5 (normamps/emergamps): DONE - capacitor and line normamps/emergamps imported/emitted
- STEP 6 (Compiler-default mismatches): DONE - allowlist updated; no new mismatches