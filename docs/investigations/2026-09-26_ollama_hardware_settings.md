# PHASE 1 — Investigation & Plan: hardware-aware Ollama performance settings

> Phase 1 was strictly read-only (investigation + plan). This file is the Phase 1 report verbatim,
> followed in Stage 5 by the actual measured A/B result and the settings that shipped.

## 0. Preflight (as requested, before anything else)

**Branch topology: CLEAN. I proceeded.**

| Check | Result |
|---|---|
| `git status` | clean working tree, no untracked files |
| HEAD | `27cfc26` on `feature/ai-performance` |
| Branches | `feature/ai-performance`* , `feature/ai-dock-local`, `feature/mcp-tools`, `master` (4 local, **no remote**) |

- **AI-dock work is present and fully merged:** `git log feature/ai-dock-local --not feature/ai-performance` returns **nothing**, and the merge commit `b5916b9` ("Merge feature/ai-dock-local: one shared Ollama client + tool-call parsing fix") is in `feature/ai-performance`'s history. No orphaned duplicate of the dock work exists.
- **Tool-call reliability fixes are present:** `64045af` (client wrapper), `5f27c61` (benchmark sends `SYSTEM_PROMPT`), `7fc2dba` (real circuit paths), `e7c7ae4` + `27cfc26` (investigation + PROGRESS), preceded by `8cfe904` (parsing investigation) and `a1b48f2` (benchmark harness).
- The only "duplicate history" in `git log --graph --all` is 9 refs under **`refs/cline/checkpoints/…`** (Cline's own checkpoint mechanism, e.g. `1790319914540_4biov/1`). These are not branches, do not appear in `git branch -v`, and carry no branch-level work. They are a tooling artifact, not a tangled branch — no action needed.
- `docs/PROJECT_HANDOFF.md` **does not exist** anywhere in the repo or the working tree (recursive `-Force` search), and there is no project-handoff document in this conversation's history.

**Disclosure (read-only scope):** to size the tool schemas I ran `.venv\Scripts\python.exe -m mcp_server --dump-schemas`. That entry point *writes* the tracked file `docs/mcp_schemas.json` (`mcp_server/__main__.py:28-31`). The regenerated content is **byte-identical** to HEAD (blob hash `d75c699c6e833315f531f200cfb51a5c2a64adfb` matches `HEAD:docs/mcp_schemas.json`; `git diff --stat` empty). Nothing was created, modified or deleted.

**Machine facts measured for this report** (cited where used):
- CPU: Intel **i5-13500H** — `NumberOfCores = 12`, `NumberOfLogicalProcessors = 16` (`Get-CimInstance Win32_Processor`).
- RAM: `TotalPhysicalMemory = 16802754560` B ≈ **15.6 GiB**; Ollama's own log agrees (`sched.go:618 msg="system memory" total="15.6 GiB" free="3.0–4.2 GiB"`).
- Python: **3.14.6**; `os.cpu_count() = 16`; `os.process_cpu_count() = 16`; `os.sched_getaffinity` **absent** on Windows.
- Ollama: **0.34.1**, model `qwen2.5-coder:7b` Q4_K_M, resident size `5062566870` B, `/api/ps` `context_length: 4096`.

---

## 1. Physical vs logical CPU core count

### 1a. Does the stdlib have a cross-platform physical-core API? — **No. Verified, not assumed.**

- `os.cpu_count()` → logical (16 here), `multiprocessing.cpu_count()` → same; `os.process_cpu_count()` (3.13+) → CPUs the process may use, still **logical** (16 here, no affinity API on Windows).
- psutil's own compatibility page is explicit: `psutil.cpu_count()` ↔ `os.cpu_count()` / `multiprocessing.cpu_count()` — *"Same as cpu_count(logical=True); **no support for physical cores (logical=False)**"* (psutil docs, "Stdlib equivalents" → CPU).
- There is **no** `os.*` call that distinguishes SMT siblings. Cross-platform physical detection requires either a C extension (psutil) or per-OS code.

### 1b. What already exists in this repo (must not be duplicated — AGENTS.md:2)

`tools/benchmark_ollama.py:40-62` **already implements** exactly this detection: `os.cpu_count()` for logical plus a PowerShell `Get-CimInstance Win32_Processor` subprocess for `NumberOfCores`, with `try/except: pass` (lines 56-57 — note: **silent**, no warning). It is benchmark-only and is never called by the GUI or by `build_chat_payload()`. This is the single existing implementation; per AGENTS.md rule 2 it should be *moved/imported*, not re-written.

### 1c. The decisive finding — Ollama is *already* not using all logical threads

From Ollama's own log on this machine (`%LOCALAPPDATA%\Ollama\server.log`, repeated identically on every load; 34 occurrences, only one distinct value):

```
cmn common_param: system_info: n_threads = 8 (n_threads_batch = 8) / 16 | CPU : SSE3 = 1 | ... AVX_VNNI = 1 ...
```

So today, with no `num_thread` set, Ollama picks **8 threads out of 16 logical / 12 physical** — i.e. the P-core hardware threads (4 P-cores × 2 SMT), *not* the logical count and *not* the 12 "physical cores" that `Win32_Processor` reports. This matches upstream: Ollama PR #6264 (merged Oct 2024, shipped 0.4.0) *"Set the default thread count to the number of performance cores detected on the system. Without this change, the new Go server winds up picking `runtime.NumCPU` from Go, which equates to logical processors, and **that results in thrashing on hyperthreading CPUs and poor CPU inference speed.**"* Also relevant: `OLLAMA_NUM_THREAD` has been reported ignored (ollama#10476), while per-request `options.num_thread` is the reliable path, and Threadripper-class non-SMT boxes got the wrong default (ollama#2496) — i.e. the auto-detection is *good but not universal*, which is exactly why we should **measure, not assume**.

### 1d. Options

| # | Option | How | New dep | Pros | Cons |
|---|---|---|---|---|---|
| **A** | Logical only, stdlib | `os.cpu_count()` (as today, `benchmark_ollama.py:41`) | no | trivial, cross-platform | SMT contention risk; *worse than doing nothing* given 1c |
| **B** | Windows subprocess (existing code) | `Get-CimInstance Win32_Processor` (`benchmark_ollama.py:44-49`) | no | already written & proven here; returns true 12 | Windows-only; ~0.3–0.8 s spawn; **can flash a console window** in the frozen GUI (`CircuitViewer.spec` `console=False`); no `creationflags` today |
| **C** | Windows ctypes | `kernel32.GetLogicalProcessorInformationEx(RelationProcessorCore, …)` | no (ctypes is stdlib) | fast, no subprocess, no console flash, returns 12 | ~40 lines of fiddly Win32 struct code to own; Windows-only |
| **D** | **psutil** | `psutil.cpu_count(logical=False)` + `virtual_memory()` | **yes** | one cross-platform line for **both** physical cores **and** RAM (which item 2 needs anyway) | AGENTS.md:7 forbids new deps without approval; PyInstaller spec/`requirements.txt` must be updated; adds a C extension to the bundle |
| **E** | Hand-rolled per-OS chain | Windows (B/C) + Linux `/sys/…/thread_siblings_list` + macOS `sysctl hw.physicalcpu` | no | genuinely cross-platform | 3 code paths; **two of them untestable on this machine**; highest maintenance cost for zero near-term value |
| **F** | **Detect-but-don't-override** | Report counts (reuse 1b); send **no** `num_thread`, let Ollama auto-tune | no | zero risk on unknown hardware; matches 1c; fewest lines | we don't control the thread count; can't fix a bad auto-detect (e.g. ollama#2496) without a measurement first |

### 1e. Recommendation for #1

**Recommendation: F as the shipped default, with C (or B) added only for *reporting*, and D held in reserve.**

1. Do **not** hard-set `num_thread` by default. Ollama already resolves a sensible physical/performance-core value (1c), and the only machine-specific number we could hardcode would be wrong somewhere else — which is the whole point of this task.
2. **Build the A/B measurement first** (§4b) on this machine: Ollama-auto (**8**, measured) vs **12** (`Win32_Processor` = physical) vs **16** (`os.cpu_count()` = logical). Only if an explicit value beats auto by a material margin (>10 % on `eval_tokens_per_sec` with no wall-clock regression) do we set it. This is the "test it empirically, don't assume from general knowledge" requirement.
3. If we do set it later: prefer **C (ctypes)** over **B (PowerShell)** because the frozen app is windowless (`CircuitViewer.spec`, `console=False`) and spawning PowerShell from it risks a console flash; use `subprocess.CREATE_NO_WINDOW` if B is kept.
4. **psutil (D) only after explicit approval** — and note it is unusually good value here: it is the *same* dependency that solves the RAM-tiering need in item 2. If only Windows matters (see 1f), D is not worth it.

**Detection contract (any option):** detect **once**, memoized at module level; every probe wrapped in `try/except`; on failure emit **one** `logging.warning` line and fall back — physical → `None` → treat as "unknown", logical → `os.cpu_count()` → `None` if that fails too. **Never raise**, never call `sys.exit`, never block a request. The `except Exception: pass` at `tools/benchmark_ollama.py:56-57` is the anti-pattern to replace (silent failure).

### 1f. **Answering your scope question plainly: near-term target is "other Windows machines", not Linux/macOS.**

Evidence, all in-repo: shipping path is `build_exe.bat` → `CircuitViewer.spec` (`console=False`, `icon=['assets/CircuitViewer.ico']`) → `dist/CircuitViewer/CircuitViewer.exe`; installer is `tools/install.ps1` and `tools/build-and-install.ps1` (PowerShell, `%LOCALAPPDATA%\Programs\CircuitViewer`, "Open With" `.dss` registry); `README.md:84-100` documents only that; logs go to `%LOCALAPPDATA%\GridOrch\CircuitViewer` (`main.py:28-32`); `requirements.txt` has no platform markers; there is **no** Mac/Linux build, packaging, or CI path anywhere. So: **do not build the Linux/macOS detectors (option E) now.** Windows-only detection + the guaranteed fallback covers the real near-term risk. I've put the scope confirmation in the open questions because you said you haven't decided.

---

## 2. `num_ctx` and `num_predict`

### 2a. What our prompts actually cost — measured, from committed reports

| Measurement | Tokens | Source |
|---|---|---|
| Round-1 prompt, **no** system message (user + 3 tool schemas) | **302** | `docs/benchmarks/20260925_175604_baseline.md:25` |
| Round-1 prompt **with** `SYSTEM_PROMPT` + user + 3 tools | **434** | `docs/benchmarks/20260926_163805_system_prompt_and_hint_fix.json:59` |
| Round-2 prompt (after assistant call + 3 tool results appended) | **1194** | same file, `:77` |
| Worst single request ever recorded (loop run, round 9 of 10) | **1250** | `docs/investigations/2026-09-26_benchmark_load_circuit_loop.md:63` |
| Longest **real final answer** (`eval_count`) | **101** | `…163805….json:80` (identical in all 3 runs) |
| Longest tool-call batch (`eval_count`) | **66** | `…163805….json:62` |

Derived sizes (cross-checked against measured character counts today):
- `SYSTEM_PROMPT` = 434 − 302 ≈ **132 tokens** (measured 601 chars, `tools/ollama_utils.py:36-45`).
- user prompt ≈ **15 tokens** ⇒ **3 tool schemas ≈ 285 tokens** (measured 1079 chars of JSON from the live server: `load_circuit` 409, `solve_powerflow` 229, `get_all_bus_voltages` 435 — `mcp_server/server.py:23-51`).
- A **4th** tool ≈ **+95 tokens** (average schema 360 chars) ⇒ 4-tool round-1 ≈ **530 tokens**.
- Retained history per GUI turn ≈ 66 (assistant calls) + 694 (3 tool results: 1194−434−66) + 101 (answer) ≈ **860 tokens** — and in the GUI this history is **never dropped between questions**: `app/ai_dock.py:348` appends each user message, `:381` overwrites `self._messages` with the grown history, and only the **Clear** button resets it (`:320-326`, button at `:226-229`).

### 2b. The math for a `num_ctx` **floor**

Turn *N*'s round‑1 prompt ≈ `449 + 860 × (N−1)` tokens:

| Question # in one session | Modelled round-1 prompt |
|---|---|
| 1 | ~450 |
| 3 | ~2 170 |
| **5** | **~3 890** |
| **6** | **~4 750** ← exceeds today's 4096 |
| 8 | ~6 470 |
| **10** | **~8 190** |

**This is the headline finding for item 2: at Ollama's default `num_ctx = 4096` (confirmed in every benchmark `memory_info.context_length` and in the current docs — *"By default, Ollama uses a context window size of 4096 tokens"*), the assistant starts silently dropping the front of the conversation from roughly the 6th question of a session** — and the **system prompt is message #1**, so it is among the first casualties. That is the *same failure class* as the two bugs you just spent two cycles fixing (`docs/investigations/2026-09-25_tool_call_parsing.md`, `2026-09-26_benchmark_load_circuit_loop.md`, whose root causes were an absent/incorrect system message and lost context). A 4096 default is therefore not a tuning knob here; it is a latent correctness bug.

**Proposed floor: `num_ctx = 8192`** where RAM allows, because:
- It is **2× Ollama's default** and **~4.5× the worst single request ever measured** (1250) and **~15×** the 4-tool round-1 (530).
- It covers **~10 full tool-calling turns** of this exact workload with a 50-bus listing each (table above); shorter turns (~300 tokens) last ~25 turns.
- Memory cost is affordable and computable from the model's *own* metadata in Ollama's log (`qwen2.block_count = 28`, `attention.head_count_kv = 4`, `embedding_length = 3584` ⇒ head_dim 128, `file_type = 15`/Q4_K_M, trained `context_length = 32768`):
  KV bytes/token = 2 × 28 layers × 4 kv-heads × 128 dim × 2 B = **114 688 B ≈ 112 KiB/token**
  → 4096 ctx ≈ **448 MiB**; 8192 ≈ **896 MiB**; delta **+448 MiB** on a 4.7 GiB resident model ⇒ ≈ **5.2 GiB** total. Fine on 15.6 GiB; **not** fine on 8 GiB (see §4d).

**Tradeoff you must accept with 8192 (do not miss this):** worst observed prompt-eval throughput is **~37 tok/s** (`…163805….json:60`, 434 tokens in 11.6 s; the same file shows up to 1470 tok/s when warm). An 8 192-token prompt at 37 tok/s costs **~221 s** of prompt eval alone, plus ~20 s to generate a 101-token answer — against `HTTP_TIMEOUT = 300.0` (`tools/ollama_utils.py:30`), which triggers a user-visible *"Model request timed out after 300s"* (`app/ai_dock.py:128-130`). **So raising `num_ctx` to 8192 requires raising `HTTP_TIMEOUT` to ~600 s**, or the fix for silent truncation becomes a timeout bug. This is a decision for you (open question 4).

### 2c. The math for a `num_predict` **cap**

- Longest **real, complete** answer ever produced: **101 tokens** (60 words, ~340 chars — `…163805….json:107`). Longest tool-call batch: **66 tokens**.
- A 4-tool batch ≈ **88 tokens**; a verbose answer over a 50-bus list might reach **~300–400 tokens**.
- **Proposed cap: `num_predict = 512`.** That is **5.1× the longest real answer**, ~5.8× a 4-call batch, and cannot truncate any answer this workload has ever produced.
- Timeout math: worst observed decode is **4.7 tok/s** (`docs/benchmarks/20260926_163221_system_prompt_fix.md:15`) ⇒ 512 tokens ≈ **109 s**, comfortably inside 300 s even with prompt eval. `num_predict = 1024` ≈ 218 s *before* prompt eval — that is where timeouts start. Ollama's documented default is `-1` = *"infinite generation"* (`docs.ollama.com/modelfile`: `num_predict … Default: 128, -1 = infinite generation, -2 = fill context`), which permits a runaway response to consume the entire context and the whole timeout budget.
- Secondary benefit: 512 ≪ 8192, so a rambling response can no longer crowd out conversation history — it is a cheap second line of defence behind the context floor.

---

## 3. `keep_alive` and app lifecycle

### 3a. Current state: nothing manages it

A repo-wide search for `keep_alive` returns **zero hits** across all 65 source/config files. Every caller sends a payload built by `build_chat_payload()` (`tools/ollama_utils.py:98-121`), whose dict contains only `model`, `messages`, `tools`, `stream`, `options{temperature, seed}` (`:112-121`) — call sites at `app/ai_dock.py:78-83`, `tools/benchmark_ollama.py:122-127`, `tools/test_ollama_client.py:96-101`. So we are entirely on Ollama's **5-minute idle default**.

**Cost of that, measured:** cold-load TTFT spikes to **23.85 s / 34.29 s / 35.28 s** (`docs/benchmarks/20260925_175604_baseline.md:22`, `…155515_tool_call_fix.md:22`, `…163221_system_prompt_fix.md:22`) versus **2.34–2.46 s** warm on every report (`…163805….md:33,45`). That is a **~32 s penalty** per reload. The default is corroborated in our own captured data: every `expires_at` in `docs/benchmarks/*.json` is ~5 minutes after its run (e.g. `…163805….json:102` `16:40:51` vs. report `16:38:05`) and in the docs (*"keep_alive: controls how long the model will stay loaded into memory following the request (default: 5m)"*).

### 3b. Ollama's current `keep_alive` options (verified against current docs, not assumed)

- Accepted values: a duration string (`"10m"`, `"24h"`), a number (seconds), a **negative** value (`-1` / `"-1m"`) = *"stay loaded indefinitely"*, or `0`/`"0m"` = *"unload the model immediately after generating a response"* (docs FAQ; PR #2146 description).
- **It is a top-level request field, not an `options` entry.** Ollama maintainer BruceMacD, on PR #2146: *"keep_alive should work with /api/chat too, it's a top-level parameter rather than an option."* Confirmed as added to `/api/generate`, `/api/chat` and the embedding endpoints by PR #2146. (Putting it inside `options` yields `msg="invalid option provided" option=keep_alive` — a real user-reported failure in that thread.)
- **It must be sent on *every* request.** PR #2146: *"subsequent calls … will change the load duration, so even if you called it once with a negative value and the next caller omits it, it will still only stay in memory for 5 minutes after the second call."*
- Server-wide override exists (`OLLAMA_KEEP_ALIVE`), and *"The keep_alive API parameter … will override the OLLAMA_KEEP_ALIVE setting."*
- Documented unload pattern: `POST /api/generate` (and the chat section's "Unload a model") with `{"model": "…", "keep_alive": 0}`; preload is the same with `keep_alive: -1`.

### 3c. Existing lifecycle hooks (searched, as asked)

| Hook | Location | What it does today |
|---|---|---|
| `MainWindow.closeEvent` | **`app/main_window.py:730-733`** | saves `windowSize`/`windowPos` to `QSettings`, then `super().closeEvent(event)`. **No Ollama interaction.** |
| `AIDock.closeEvent` | **`app/ai_dock.py:399-403`** | cancels + waits 1 s for the worker thread. Only fires if the dock itself is closed, **not** on app quit. |
| `main.py` | `main.py:295-296` (window shown), `:313` `app.exec()`, `:314` startup log after the loop | no `aboutToQuit` handler, no Ollama call |
| Dock ownership | `app/main_window.py:265-269` (`AIDock(self._session)`, tabified with the inspector) | `self._ai_dock` is reachable from `MainWindow.closeEvent` |

So a hook exists and is reachable — `app/main_window.py:730` is the right single owner (one place, per AGENTS.md rule 1). Nothing needs to be invented.

### 3d. Proposed policy and tradeoffs

**Recommendation: `keep_alive = "30m"` on every request while the GUI is open, plus a best-effort `keep_alive: 0` unload in `MainWindow.closeEvent`.**

| Policy | UX | RAM | Verdict |
|---|---|---|---|
| Ollama default (5 m) — *today* | pays a ~32 s reload whenever a user pauses >5 min | model released quickly | worst of both — **rejected** |
| `-1` (never unload) — your first suggestion | zero reload spikes ever | ~5.2 GiB pinned for the whole session, **including** if the user opens the app and asks nothing | viable, but see caution below |
| **`"30m"` + unload on close** — *recommended* | survives every realistic think-gap between questions; still self-cleans after a long idle (or a crash) | ~5.2 GiB leased only while in use, released on quit | **best balance** |
| `"0"` every request | reload every turn (~32 s) | minimal | rejected |

Caution supporting `"30m"` over `-1`: Ollama's log shows only **3.0–4.2 GiB free of 15.6 GiB** while the model is resident, and this app shares the machine with OpenDSS solve workloads. An indefinite lease is a real cost for the rest of the app on weaker machines (an 8 GB box has no headroom at all — §4d).

Tradeoffs to accept plainly:
- **Unload-on-close is best-effort, not a guarantee.** Qt does not run `closeEvent` on a hard kill (Task Manager, crash, power loss), so in those cases the model survives until the lease expires (~30 m). `OLLAMA_KEEP_ALIVE` is server-wide and we should not touch it (it would affect the user's other Ollama clients).
- **Wrong place to put it:** do **not** unload from `AIDock.closeEvent` (`app/ai_dock.py:399-403`) — that fires when the *dock* is hidden, which would throw away the warm model mid-session. `MainWindow.closeEvent` is the correct single owner.
- The unload call must be **fire-and-forget with a short timeout and full `try/except`** (Ollama may not be running, may be mid-generation), and must not block the GUI thread for long.

---

## 4. Where it lives, how it's tested, and graceful degradation

### 4a. One detection point, one settings dict

**Placement: extend `tools/ollama_utils.py`** (no new module). Reasons: it is already *the* single Ollama implementation for all three callers (`docs/PROGRESS.md:32-39`, `AGENTS.md:1`); it already owns every Ollama constant (`:25-30`) and the shared payload builder (`:98-121`); and `tools/` is deliberately **outside** the architecture guard's enforced scopes (`tests/test_architecture_guard.py:16-26` guards `mcp_server/`, `core/`, `app/`; the guard's `print()` and hardcoded-literal checks do not apply to `tools/`), so the settings builder can live there without tripping anything.

Proposed shape (names indicative, no code written):

- `detect_hardware() -> dict` — memoized at module level (runs **once**, never per request), returns e.g. `{"logical_cpus", "physical_cpus", "total_ram_bytes", "notes"}`; every probe individually `try/except`; on failure one `logging.getLogger(__name__).warning(...)` line (matching the existing logger idiom at `mcp_server/tools.py:13`) and a `None` value, never an exception.
- `default_model_options(hardware) -> dict` — pure function mapping hardware → `{"num_ctx", "num_predict", "num_thread"}`; pure means it is unit-testable without this machine's hardware (see 4d).
- `build_chat_payload(..., num_ctx=None, num_predict=None, num_thread=None, keep_alive=None)` — **optional, keyword-only**, and **keys are only emitted when not `None`**. Two hard constraints:
  1. `keep_alive` must go **top-level**, not inside `options` (§3b).
  2. Defaults must stay `None` so `payload["options"] == {"temperature":…, "seed":…}` stays true — otherwise `tests/test_ollama_utils.py:104-123` breaks. That test is our guard-rail that the builder stays a *pure builder*, not a policy engine.
- `unload_model(model, base_url)` — the `keep_alive: 0` call for `MainWindow.closeEvent`.

Callers then do `build_chat_payload(messages=…, tools=…, **settings)`: `app/ai_dock.py:78-83`, `tools/benchmark_ollama.py:122-127` (plus the new `--` flags), and `tools/test_ollama_client.py:96-101`. `tools/benchmark_ollama.py:40-62`'s `get_host_info()` should **import** the shared detector instead of keeping its own copy (AGENTS.md rule 2) — its report field `host_info` already lands in every JSON/MD (`:342-351`, `:369`) so the reports stay comparable.

Note: this phase's work is *not* the step recorded in `docs/PROGRESS.md:40-42` (that is the open 3-tool-vs-4th-tool circuit-listing decision). Per AGENTS.md:5 it needs to be entered as its own step there — see the file list.

### 4b. Empirical validation, reusing the existing harness (no new benchmark script)

Extend `tools/benchmark_ollama.py` in place:

1. Add CLI flags in `main()` (`:411-420`): `--num-thread`, `--num-ctx`, `--num-predict`, `--keep-alive`, threaded through `run_benchmark` (`:287-293`) → `run_benchmark_trial` (`:75-80`) → `build_chat_payload` (`:122-127`). Reuse `--label` for the arm name; the harness already writes `docs/benchmarks/<timestamp>_<label>.{json,md}` (`:353-360`, `:399-400`).
2. **Arm A: Ollama auto** (omit `num_thread`) — expected **8**, per the log.
   **Arm B: `num_thread = 12`** (physical, `Win32_Processor`).
   **Arm C: `num_thread = 16`** (`os.cpu_count()` = logical).
   3 runs each = 9 runs (the existing default `NUM_RUNS = 3`, `:37`), ~10–15 min total.
3. Compare the metrics already captured per round trip — `eval_tps`, `prompt_eval_tps`, `prompt_eval_count`, `eval_count`, `total_duration_ns`, `load_duration_ns` (`:146-161`, `:184-192`) — plus the aggregates already computed (`:334-339`): `eval_tokens_per_sec`, `wall_clock_time_s`, `time_to_first_token_s`.
4. **Two measurement traps to control for**, or the numbers will lie:
   - **Each arm's first run must be a warm-up** (or the first run discarded): `load_duration_ns` is captured (`:153`) and TTFT currently includes the ~32 s cold-load (`:120`, `:144`). Changing `num_thread`/`num_ctx` forces Ollama to reload the model, so arm N's run 1 would otherwise absorb the reload and dominate the arm's mean (this is visible today: means 39.07 s vs medians 35.16 s in `20260925_175604_baseline.md:13`).
   - Keep the model resident during an arm (`keep_alive` long) and force an unload **between** arms, so arms don't inherit each other's options.
5. The same flags validate the other two decisions for free: `--num-ctx 4096` vs `8192` (watch `prompt_eval_tps` and TTFT — this is the arm that decides open question 4), `--num-predict 512` (does any answer truncate?), and `--keep-alive 0` vs `30m` (quantifies the ~32 s reload penalty directly instead of inferring it from historical TTFT).

**Environment caveat (do not skip):** Ollama was **not running** when I checked (`ollama ps` returned an empty table) and the last load in `server.log` was `2026-09-26T16:28`. Arm-to-arm comparisons must be run back-to-back in one sitting, and this box showed only 3.0–4.2 GiB free while the model was resident — do not run the A/B while OpenDSS solves are running.

### 4c. Would it silently break on 4 cores / 8 GB? — walkthrough

Assume a 4-core/8-thread, 8 GiB Windows laptop:

| Step | Result | Why it's safe |
|---|---|---|
| `os.cpu_count()` | `8` (logical) | stdlib, always available |
| physical detect (ctypes/CIM) | `4` | Windows path works; if it fails → `None` + one warning line, never a crash |
| RAM detect | `8 GiB` < 12 GiB tier | no psutil ⇒ `None` ⇒ treated as "unknown ⇒ don't raise" |
| **`num_thread`** | **omitted ⇒ Ollama auto-tunes** | on a small CPU, Ollama's own core-count logic is better informed than a hardcoded guess; this is the key "degrade gracefully on hardware we haven't tested" property |
| **`num_ctx`** | **4096** (Ollama's default; we only ever *raise*, never lower) | model ≈ 4.7 GiB + 448 MiB KV ≈ **5.2 GiB resident on an 8 GiB box** — already tight; 8192 would add another ~450 MiB and risk paging. Declining to raise is *correct*, and identical to today's behaviour, so it cannot be a regression |
| **`num_predict`** | **512** | hardware-independent, and 512 tokens ≈ 109 s at this box's worst rate; on a ~2.5 tok/s 4-thread machine ≈ 205 s, still inside the 300 s `HTTP_TIMEOUT` |
| **`keep_alive`** | `"30m"`, unload on close | hardware-independent; the unload is exactly what an 8 GiB machine needs most |
| If Ollama isn't installed / isn't running | `check_ollama()` already returns `(False, msg)` and the dock shows the error (`app/ai_dock.py:336-342`) | pre-existing, unchanged |
| If detection itself throws | caught inside `detect_hardware()`; settings fall back to `{}` ⇒ payload is byte-identical to today's | **no behaviour change on failure** |

Verdict: **no silent breakage, and the failure mode is "behaves exactly like today".** One residual risk I will not paper over: on a weak CPU the *combination* of a large prompt plus a 512-token generation can approach `HTTP_TIMEOUT = 300 s` (`tools/ollama_utils.py:30`), because that constant is itself a machine-agnostic guess. On this box it is comfortable; on a 4-core box it is marginal. I'd rather flag it than tune it blind — it is open question 6.

### 4d. Determinism of the settings logic (unit-testable without hardware)

Because `default_model_options(hardware)` is pure, the 4c table becomes a test: pass `{"logical_cpus": 8, "physical_cpus": 4, "total_ram_bytes": 8 GiB}`, `{"logical_cpus": 16, "physical_cpus": 12, "total_ram_bytes": 15.6 GiB}` (this machine), `{"logical_cpus": None, "physical_cpus": None, "total_ram_bytes": None}` (all probes failed) and assert the three outputs. That is how we prove "degrades gracefully" without owning the hardware.

---

## Proposed module / file list

**New files:** none required. (Optional, repo-conventional additions: `docs/investigations/2026-09-XX_ollama_hardware_settings.md` recording the A/B evidence + the chosen defaults, following `docs/investigations/`; `tests/test_ollama_settings.py` for the pure tier/fallback table, following `tests/test_ollama_utils.py`'s style. The A/B reports themselves are written automatically by the harness.)

**Existing files touched:**

| File | Change | Reason |
|---|---|---|
| `tools/ollama_utils.py` | add memoized `detect_hardware()`, pure `default_model_options()`, `unload_model()`; add **optional, default-`None`** `num_ctx`/`num_predict`/`num_thread` in `options` and **top-level** `keep_alive` to `build_chat_payload` (`:98-121`) | single implementation of every Ollama concern (`AGENTS.md:1`, `docs/PROGRESS.md:38-39`) |
| `tools/benchmark_ollama.py` | delete the duplicated detection in `get_host_info()` (`:40-62`), import the shared one; add `--num-thread/--num-ctx/--num-predict/--keep-alive` to `main()` (`:411-420`) and thread them into the payload (`:122-127`) | prevents a second detection copy (`AGENTS.md:2`) and enables the A/B without a new script |
| `app/ai_dock.py` | pass the settings dict into the payload (`:78-83`); surface one line if detection degraded; use the shared unload helper if the dock-owned case applies | the real user path; keeps `SYSTEM_PROMPT`/payload usage representative (`docs/PROGRESS.md:35-37`) |
| `app/main_window.py` | best-effort Ollama unload in `closeEvent` (`:730-733`) | only app-lifecycle hook that exists; RAM hygiene (~5 GiB) |
| `tests/test_ollama_utils.py` | pin: keys omitted when `None` (keeps `:104-123` honest), `keep_alive` is top-level not in `options`, tier boundaries, and the all-probes-failed fallback | existing home for this module's contract |
| `docs/PROGRESS.md` | add this as the current step; record measured defaults | `AGENTS.md:5` (work only the current step; update at end of session) |
| `requirements.txt`, `CircuitViewer.spec` | **only if psutil is approved** | `AGENTS.md:7` — no new deps without asking |

**Deliberately not touched:** `mcp_server/*` (no reference to Ollama; and `AGENTS.md:3` forbids those imports there), `core/*`, `main.py`, `SYSTEM_PROMPT` (`tools/ollama_utils.py:36-45` — the 4-tool question is a separate open decision, `docs/PROGRESS.md:59-62`), `extract_tool_calls`/`raw_decode` (`docs/investigations/2026-09-25_tool_call_parsing.md:11-13`), and `tests/test_architecture_guard.py:225-255` (its "exactly 3 tools" assertion only matters if a 4th tool lands).

---

## Exact settings I'd recommend as defaults FOR THIS MACHINE (i5-13500H, 16 logical / 12 physical, 15.6 GiB)

| Setting | Value | Status |
|---|---|---|
| `num_thread` | **omit** (leave Ollama at its measured **8**) | *provisional* — set to **12** only if the §4b A/B beats auto by >10 %; **16 is expected to lose** (SMT contention, per ollama PR #6264's rationale) but must be measured, not assumed |
| `num_ctx` | **8192** | recommended; requires raising `HTTP_TIMEOUT` 300 s → **600 s** (`tools/ollama_utils.py:30`) to absorb the worst-case 221 s prompt eval; cost ≈ +448 MiB (5.2 GiB total) |
| `num_predict` | **512** | recommended (5.1× the longest real answer; ≤109 s worst-case generation) |
| `keep_alive` | **`"30m"` per request + `keep_alive: 0` unload on `closeEvent`** | recommended; kills the measured ~32 s reload spike, releases ~5.2 GiB on quit |
| `temperature` / `seed` | unchanged `0.0` / `42` (`tools/ollama_utils.py:27-28`) | do not touch — pinned for parsing reproducibility (`docs/PROGRESS.md:32-34`) |
| `MAX_TOOL_CALLS` | **10, unchanged** (`:29`) | the loop bug was fixed by context, not by this limit |
| `HTTP_TIMEOUT` | 300 → **600 s** on ≥8 GiB machines | consequence of the 8192 decision; see open question 4 |

## Open questions for you

1. **Scope (your explicit question):** I read the evidence as **near-term = other Windows machines** (exe/`install.ps1`/`%LOCALAPPDATA%`/no Linux-macOS build anywhere). Confirm, and confirm you want the Linux/macOS detectors **deferred**? If real cross-platform is a 6-month goal, that changes the psutil decision below.
2. **psutil — approve or not?** It is the only option that gives *physical cores **and** total RAM cross-platform in one line, and item 2 needs RAM anyway. Cost: one new dependency + `requirements.txt` + `CircuitViewer.spec`. My recommendation is **no** (Windows-only near-term, zero new deps per `AGENTS.md:7`), using ctypes on Windows and "don't override" as the fallback — but this is your call, and it is the single biggest fork in the plan.
3. **Is the tool list frozen at 3, or is the 4th tool (`list_available_circuits`) coming soon?** (`docs/PROGRESS.md:59-62` is still open.) It adds only ~95 tokens to round 1, so it does not change my 8192 floor — but if it lands, `tests/test_architecture_guard.py:248-250` and the `num_predict` batch estimate need revisiting.
4. **Do you accept the `num_ctx = 8192` consequence** — i.e. `HTTP_TIMEOUT` 300 → 600 s and +448 MiB RAM — or do you prefer to keep `num_ctx = 4096` and instead add history-trimming so a session cannot silently truncate? (Trimming is more code and risks dropping the `SYSTEM_PROMPT`; raising the context is simpler and is my recommendation.)
5. **`keep_alive` policy:** `"30m"` + unload-on-close (my recommendation), or `-1` (never unload for the whole session)? And is it acceptable for us to unload a model that another local app might be using, given `-1`/`OLLAMA_KEEP_ALIVE` are shared across all Ollama clients?
6. **`HTTP_TIMEOUT` on low-end hardware:** at 4 cores, 512 tokens ≈ 205 s + prompt eval can approach the 300 s limit. Do you want (a) a larger fixed timeout (600 s everywhere), (b) a `num_predict` that shrinks on low-core machines, or (c) accept the small risk and keep it hardware-independent? I deliberately have **not** picked one.
7. **`num_thread`:** given Ollama already chooses 8 here (measured, not guessed), do you want this project to *control* the thread count at all, or only *report* it? My plan defaults to report-only until the A/B proves otherwise.

**Nothing has been created, modified, or deleted.** Stopping here for your approval before any implementation.

---

## Stage 4 Result — A/B Benchmark

*Appended in Stage 5 (5b) after the Stage 4 run. Everything above this line is the verbatim Phase 1 record and was not edited.*

**Protocol actually run** (per §4b, on the same machine as §0 — i5-13500H, 12 physical / 16 logical, 15.6 GiB, background CPU ~13 %, no OpenDSS solve active; all three arms back-to-back in one sitting):

- Harness: `tools/benchmark_ollama.py` with its Stage 2 CLI flags (`--num-thread`, `--keep-alive`, `--unload-first`); Ollama 0.34.1, `qwen2.5-coder:7b`.
- Per arm: explicit **unload-first cold start → 1 untimed warm-up → 3 timed runs**, `--keep-alive 30m` so the model stayed resident within an arm, and an unload **between** arms so no arm inherits the previous arm's options — both §4b measurement traps controlled.
- Arms: **A = auto** (no `num_thread` sent; `server.log` shows Ollama chose **8 threads**), **B = `num_thread 12`** (physical), **C = `num_thread 16`** (logical).
- Structure identical across arms: 2 round trips, `load_circuit → solve_powerflow → get_all_bus_voltages`; run 1 pays the full tool-prompt TTFT (~14 s), runs 2–3 hit the prefix cache (~2.3 s). The harness passes only its CLI flags (it does not call `default_model_options()`), so all arms ran at Ollama's default `num_ctx` (4096) — the comparison isolates `num_thread` alone.
- Environment caveat: only ~2.5 GiB free RAM during the run drags absolute throughput into the 5.4–6.1 tok/s range; arms ran back-to-back under identical conditions, so the *relative* comparison stands even though absolute numbers are depressed.

**Results** (3 timed runs per arm):

| Arm | num_thread | Mean eval tok/s | Median | Mean wall | Mean eval vs A |
|---|---|---|---|---|---|
| A | auto → 8 | 5.8433 | 5.91 | 55.97 s | — |
| B | 12 (physical) | 5.8433 | 5.82 | 54.17 s | **+0.00 %** |
| C | 16 (logical) | 5.4267 | 5.43 | 57.40 s | **−7.1 %** |

**Verdict:** No arm clears the §4b bar (beat auto by **>10 %** on mean eval tok/s with no wall-clock regression). Arm B ties auto exactly on the mean (median −1.5 %, wall −3.2 % = noise on n=3); Arm C regresses on both eval (−7.1 %) and wall (+2.6 %), as the PR #6264 SMT-contention rationale predicted. → **Ship auto: `NUM_THREAD_OVERRIDE` stays `None`; no code change required.**

This **closes open question Q7 with a measured result**, not a re-assertion of the Phase 1 prediction — the prediction ("8 wins or ties; 16 loses") happened to hold, but it was tested on real runs rather than assumed from §1c.

**Full reports** (committed at `0a40ad4`): `docs/benchmarks/20260926_193100_numthread_ab_summary.md` plus per-arm `20260926_191342_numthread_auto.{json,md}`, `20260926_191922_numthread_12.{json,md}`, `20260926_192542_numthread_16.{json,md}`.

Q7 status: closed. Q1 (Windows-only scope), Q3 (4th circuit-listing tool), and Q6 (low-end/8GiB timeout behavior) remain open.
