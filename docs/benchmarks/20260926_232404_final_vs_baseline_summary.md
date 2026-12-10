# 5f — Final before/after: everything shipped (arm C) vs the reliability baseline (arms A/A′/B)

- **Timestamp**: `20260926_232404` (arm C ran `20260926_232006`–`23:50`)
- **Question**: how does the current shipped state — 5b hardware-tuned options + 5e
  `load_solve_getvoltages` + current shared `SYSTEM_PROMPT` — compare against the §5.10-era
  reliability-fixed baseline, on the model every prior report used?
- **Pre-registration**: expectations, escalation thresholds (58 s / 50 s), and the round-trip
  discriminator were fixed in writing *before* arm C ran (two review rounds). This report reads the
  result against them; nothing was adjusted after seeing the number.
- **Arms A/A′/B are cited from existing reports, not re-run** (their `SYSTEM_PROMPT` no longer exists
  in the tree — 5e rewrote it — so they are not reproducible from current code; all were measured on
  this same machine, same day).

## Results table

| Arm | State measured | Report | n | Wall mean (s) | median | min | max | TTFT mean (s) | eval tok/s mean | RT | Tool sequence | warm-up | keep_alive | num_ctx/num_predict |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **A** | reliability fixes (FIX A) | `20260926_163221` | 3 | 68.506 | 55.586 | 55.338 | 94.594 | 13.363 | 5.173 | 2 | 3 atomic | none | — | Ollama defaults (4096/—) |
| **A′** | reliability fixes (FIX A+B) — **the baseline** | `20260926_163805` | 3 | **63.367** | 62.398 | 59.141 | 68.563 | 6.163 | 5.123 | 2 | 3 atomic | none | — | Ollama defaults (4096/—) |
| **B** | 5b options only (pre-5e) | `20260926_204126_post5b_hardware` | 3 | **64.244** | 60.351 | 57.999 | 74.383 | 7.523 | 5.470 | 2 | 3 atomic | 1 | 30m | 8192 / 512 |
| **C** | **everything shipped (5b+5e+current prompt)** | `20260926_232006_post5e_shipped` | 3 | **82.358** | 76.234 | 74.293 | 96.547 | 9.627 | 3.057 | **2** | **`load_solve_getvoltages`** | 1 | 30m | 8192 / 512 |

C deltas: vs B **+18.1 s (+28 %)**, vs A′ **+19.0 s (+30 %)**, vs A **+13.9 s (+20 %)** — and
eval throughput 3.06 tok/s vs 5.12–5.47 historically (−40 %/−44 %).

## Which pre-registered branch fired

1. **Escalation rule → `mean ≥ ~58 s` branch → done at n=3.** Mean 82.36 s; the ambiguous
   50–58 s window and the <50 s win window were both unreachable once runs 1–2 landed at
   96.5/74.3 s. **No extra runs were taken; arms A/A′/B remain n=3 (not re-runnable).**
2. **Round-trip discriminator → RT=2 branch → headline prediction applies.** All 3 runs measured
   exactly 2 LLM round trips (arms A/A′/B also measured 2). **No LLM invocation was eliminated** —
   only the number of tool-call decision points within the turn went down (3 tool calls → 1).
   Per the pre-registered wording: **5e's contribution is a reliability / tool-selection-complexity
   improvement, NOT a latency improvement.** Wall-clock is not meaningfully faster (it is nominally
   slower, see environment caveat) — "5e didn't move wall-clock" was the pre-approved acceptable
   outcome and is reported plainly.
3. **Hard correctness gate → FINDING (report, don't fold in).** All 3 runs correctly state
   max 1.056 pu @ rg60, exactly 1 overvoltage violation, total load 3466 kW, losses 112.39 kW,
   converged — and state **no false fact**. But all 3 runs **omit min 0.9608 pu @ bus 611**, which
   every historical atomic-path answer included. Per the pre-registered rule this is a
   **reliability finding (answer completeness on the combo path)**, and arm C's wall numbers above
   are reported flagged as gated rather than as a clean performance win. Not a code bug (expected
   tool sequence, no crash, the combo envelope carries `min_pu`/`min_bus`) — so no inline fix; if a
   follow-up wants to chase *why* the combo-path answers drop that element, that is a new
   investigate-and-propose step.
   **RESOLVED as a non-defect, finding CLOSED (2026-09-27):** docs/investigations/2026-09-27_5f_gate_finding.md
   followed this up and found the gate itself was mis-specified. The prompt asked about *violations*,
   and `min_pu = 0.9608` is inside the 0.95–1.05 acceptable band, so bus 611 is not a violation; the
   combo payload carries the value at top level (flatter than the atomic path's nested `data.summary`),
   and the 5g live gate asserts only `rg60`. Arm C's answers are complete and correct for the question
   asked. Read this finding as "the gate required an element the user did not ask for", not as a
   combo-path regression. **Decision: Option A, reclassify and close — no code change.** The wall-clock
   numbers above stand as reported; this finding no longer gates them.


## Protocol (arm C)

`tools/benchmark_ollama.py --label post5e_shipped --model qwen2.5-coder:7b --runs 3 --num-ctx 8192
--num-predict 512 --keep-alive 30m --warmup 1 --unload-first` — i.e. byte-for-byte this machine's
shipped `default_model_options()` output (the harness passes only CLI flags by design), live
stdio-MCP tool list (4 tools), shared `SYSTEM_PROMPT`. 1 untimed warm-up absorbed the cold load
(load 29.5 s / 156.4 s total / 463 eval tokens — itself evidence of the depressed machine state).

## Caveats

- **Environment (dominant):** arm C ran 23:20–23:50 at eval ≈ 3.0 tok/s vs 5.1–5.5 in every prior
  arm — the machine was in its slowest observed state (RAM pressure likely, as in the Stage 4
  note). This inflates arm C's wall-clock and is why the +28 % must **not** be read as "5e made
  things slower"; the defensible claim is only the pre-registered one: **no evidence of a latency
  win**, in any reading of the data.
- **Warm-up asymmetry:** arms A/A′ ran without the warm-up feature (run 1 paid cold-load TTFT);
  B/C ran with 1 warm-up. Medians are shown alongside means for this reason.
- **Prompt grew:** arm C prompt-eval = 1702 tokens vs 1628 in A′/B (+74 tokens/turn for the 4th
  tool schema + expanded guidance) — negligible vs the throughput effect.
- **Spread honesty check (as directed):** arm C's observed spread came out **wider** than the bands
  assumed: range 22.3 s (74.3–96.5, sd ≈ 12.3 s) vs A′ 9.4 s and B 16.4 s — this arm behaved
  noisier than the historical data the 58/50 s thresholds were built on. Recorded as an honesty
  note only; **the pre-registered bands were not revised.**

## Resolutions this report owns

- **Round-trip question:** "2 round trips → 1" is **false as a chat-request claim** — measured
  chat requests = 2 before (A/A′/B) and 2 after (C). The true collapse is **3 tool calls → 1 per
  turn** ("2 tool decisions → 1" in the pre-registered phrasing: the model no longer has to choose
  among three atomic tools). PROGRESS.md wording corrected accordingly.
- **Missing smoke file:** `docs/benchmarks/20260926_220909_smoke_5e.md`, once cited by PROGRESS as
  the 5e evidence, was an **ad-hoc artifact deliberately removed** — not lost data. The reference is
  reworded rather than re-cited; the first durable, committed measurement of the 5e path is
  `20260926_232006_post5e_shipped.{json,md}` (commit `99f19bd`) plus this summary.

## Bottom line

Shipped state = same 2 round trips, one tool instead of three, violation facts correct 3/3 (the one
"omitted" ground-truth element is not a violation and was not asked for — see the RESOLVED note on
finding 3 above), wall-clock **not improved** — 5e bought decision simplicity and robustness, not
latency. Test suite untouched: 71 passing.
