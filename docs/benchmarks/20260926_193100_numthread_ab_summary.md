# Ollama num_thread A/B (Stage 4): ship auto, no override

- **Timestamp**: `20260926_193100`
- **Question**: does a per-request `num_thread` override beat Ollama's auto-tuned thread count?
  Locked-in bar (`docs/investigations/2026-09-26_ollama_hardware_settings.md` §4b): an arm must beat
  Arm A's mean eval tokens/sec by **>10 % with no wall-clock regression**, or we ship auto.
- **Model**: `qwen2.5-coder:7b` (Q4_K_M, 7.6 B, resident 5062566870 B, context 4096)
- **Prompt**: `Load the 13 bus feeder and tell me about voltage violations`
- **Protocol**: per arm — 1 untimed warm-up (absorbs the cold load / parameter-change reload), then
  3 timed runs (`NUM_RUNS=3`); `--unload-first` at every arm start so no arm inherits another arm's
  loaded state; identical `--keep-alive 30m` in all arms (the shipped per-request setting); arms run
  back-to-back in one sitting (2026-09-26, ~19:13–19:31), no OpenDSS solve or other CPU-heavy task
  running (background CPU ~13 %, two idle IDE language servers only).
- **Host**: i5-13500H, 16 logical / 12 physical cores, 15.6 GiB RAM — confirmed by the shared
  `detect_hardware()` (16802754560 B, Win32 ctypes probe) in every report's `host_info`.
  **Ollama auto = 8 threads** (P-core hardware threads, from `%LOCALAPPDATA%\Ollama\server.log`).
- **Arms** (full harness reports, this directory):
  - Arm A — Ollama auto: `20260926_191342_numthread_auto.{json,md}` (`model_options: {}`)
  - Arm B — `--num-thread 12` (physical): `20260926_191922_numthread_12.{json,md}`
  - Arm C — `--num-thread 16` (logical): `20260926_192542_numthread_16.{json,md}`

## Results

| Arm | num_thread | eval tok/s mean | median | wall mean (s) | wall median (s) | mean eval vs A |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| A | auto (= 8) | 5.8433 | 5.91 | 55.97 | 51.37 | — |
| B | 12 (physical) | 5.8433 | 5.82 | 54.17 | 51.42 | **+0.00 %** |
| C | 16 (logical) | 5.4267 | 5.43 | 57.40 | 53.63 | **−7.1 %** |

Per-run eval tok/s: A 5.70 / 5.91 / 5.92 → mean 5.8433, median 5.91 ·
B 6.07 / 5.82 / 5.64 → mean 5.8433, median 5.82 · C 5.45 / 5.43 / 5.40 → mean 5.4267, median 5.43

Every run in every arm: 2 round trips, tool sequence `load_circuit → solve_powerflow →
get_all_bus_voltages`, same final answer content. Run 1 of each arm pays the full tool-prompt
evaluation (TTFT ~14 s); runs 2–3 hit the prompt prefix cache (TTFT ~2.3 s) — identical structure
across arms, so the comparison is fair. Warm-ups (excluded): A load 12.6 s / 89.1 s total,
B 10.1 s / 85.7 s, C 13.3 s / 101.1 s.
Scope note: the harness passes only its CLI flags (it does not call `default_model_options()`), so
all three arms ran at Ollama's own `num_ctx` (4096) and `num_predict` defaults — the comparison
isolates `num_thread` alone. The GUI's shipped options on this machine are `num_ctx=8192`,
`num_predict=512` (see `docs/PROGRESS.md`).

## Decision

**No arm clears the bar. Ship auto; do not override `num_thread`.**

- **Arm B (12)**: mean eval tok/s *exactly equal* to Arm A (+0.00 %; medians 5.82 vs 5.91, i.e.
  −1.5 %). Wall mean −3.2 % is noise-level on n=3. The bar is >10 % — B misses it by a wide margin.
- **Arm C (16)**: −7.1 % mean eval and +2.6 % wall-clock — a regression on both counts, as the
  investigation predicted (SMT/E-core contention; ollama PR #6264 rationale).
- This confirms Ollama's own auto-detect (8 P-core threads) is already good on this hardware, and
  the fallback design (`NUM_THREAD_OVERRIDE = None` in Stage 2) degrades correctly: **no code change
  is required by this benchmark.**

Environment caveat (do not over-read absolute numbers): the machine had only ~2.5 GiB free RAM with
the pagefile in use during the run, which drags absolute eval tok/s into the 5.4–6.1 range. Because
the three arms ran back-to-back under identical conditions, the *relative* comparison stands.
