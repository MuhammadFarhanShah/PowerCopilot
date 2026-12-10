# Ported designer backend tests

Backend tests ported from [opendss-designer](https://github.com/rsparks3/opendss-designer)
v0.6.0, `tests/`, for the six modules in `core/designer/`. Each file names its designer
original in its docstring and lists every test it had to drop, with the reason. **No test
here is skipped silently** — a dropped test is a deleted test plus a written reason.

Run just this directory with `.venv\Scripts\pytest.exe tests\designer`.

## What was ported, and what was not

The designer's own suite collects 235 tests. Only the 11 files below cover the six modules
we took; the rest test code we deliberately did not take.

| designer test file | designer | ported | dropped |
|---|---|---|---|
| `test_compiler.py`      | 9  | 9  | 0 |
| `test_connectivity.py`  | 10 | 10 | 0 |
| `test_validate_kv.py`   | 3  | 3  | 0 |
| `test_validate_shapes.py` | 3 | 3 | 0 |
| `test_schema_fixture.py` | 4 | 4  | 0 |
| `test_phasing.py`       | 48 | 41 | 7 |
| `test_line_codes.py`    | 11 | 5  | 6 |
| `test_passthrough.py`   | 9  | 1  | 8 |
| `test_three_winding.py` | 7  | 5  | 2 |
| `test_regulator.py`     | 4  | 2  | 2 |
| `test_solve_smoke.py`   | 4  | 2  | 2 |
| **total**               | **112** | **85** | **27** |

## Why things were dropped

Three things the designer's tests lean on are not part of this port, by design:

- **`core/importer.py`** (`.dss` → circuit). Not ported. Every test that reads a `.dss`
  file back in was dropped, which is most of `test_passthrough.py` and `test_line_codes.py`.
- **`core/engine.py`** (`engine.solve`, `engine.fault_study`). Not ported; all engine access
  belongs to `CircuitSession` in `core/session.py`. Tests that assert on solved voltages or
  element results were dropped rather than rewritten, because rewriting them would be a new
  test of our solver, not a port of theirs.
- **The FastAPI layer** (`server.create_app`, `TestClient`). Out of scope for a library
  package. One route test was dropped.

## Whole files not ported, and why

| designer test file | n | why not |
|---|---|---|
| `test_protection.py`  | 10 | tests `core/protection.py`, not ported |
| `test_tcc.py`         | 30 | tests the TCC curve editor + `engine.solve()`; both out of scope |
| `test_api_hardening.py` | 56 | the HTTP layer (`test_api.py`, `test_worker.py`, `test_settings.py`) |
| `test_worker_contract.py` | 16 | the HTTP layer and `settings.py` |
| `test_import_roundtrip.py` | 9 | `core/importer.py` |
| `test_ieee_feeders.py` | 7 | needs `ieee_feeders.py` and `engine.solve()` |
| `test_linecodes.py`   | 4  | tests the bundled `linecodes.csv` preset library, not ported |
| `test_timeseries.py`  | 7  | needs `engine.py` and the HTTP server |
| `test_m5_spikes.py`   | 5  | needs `engine.solve()` |
| `test_analysis.py`    | 3  | frontend graph preparation |
| `test_irradiance.py`  | 6  | network irradiance fetchers, not ported |
| `test_nrel.py`        | 6  | network irradiance fetchers, not ported |
| `test_engine_thread_fp.py` | 2 | `engine.solve()` from a worker thread |
| `test_packaging.py`   | 3  | tests the designer's wheel and static-bundle layout |

## The independent check

`tests/test_designer_hand_calc.py` (outside this directory) is the one test that is not a
port. It draws the pre-registered two-bus circuit as a `core.designer` circuit, compiles it
with the ported compiler, runs the text through `CircuitSession.compile_script`, and asserts
the same hand-calculated values `tests/test_emitter.py` asserts for the old model — LoadBus
0.960856 pu, SourceBus 0.992093 pu, angle −4.484°, at the same 1e-3 pu / 0.05° tolerances.
