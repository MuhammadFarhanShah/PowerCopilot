# Investigation: the `load_circuit` loop in the post-fix benchmark runs

- **Date**: 2026-09-26
- **Branch**: `feature/ai-performance` (HEAD `64045af` "test_ollama_client: rename the CLI wrapper to require_ollama")
- **Subject**: why every run in `docs/benchmarks/20260926_155515_tool_call_fix.md` still burned all
  `MAX_TOOL_CALLS` on `load_circuit`, and whether that matches Finding 5 of
  `docs/investigations/2026-09-25_tool_call_parsing.md`
- **Method**: read-only. No repo file was modified to gather this evidence; the capture probe lived in
  `%TEMP%` and is not committed.

## Finding 1 — the saved benchmark record cannot answer the question

The harness persists only per-round-trip timings and the *names* of the calls it detected
(`tools/benchmark_ollama.py:179-192`):

```python
round_trip_stat = {
    "round_trip": round_trip_idx,
    ...
    "tool_calls_detected": [c["name"] for c in detected_calls],
}
```

and the report dict (`:337-346`) stores timestamp/label/model/prompt/host/aggregates/runs — never
`messages`. So the JSON proves `load_circuit` was called 9 times but cannot show **with which argument**
or **what the tool replied**. Argument and response text are never written to disk.

## Finding 2 — direct capture (3 round trips)

A read-only probe (in `%TEMP%`, not committed) mirrored the harness exactly — same
`build_chat_payload` / `extract_tool_calls`, same MCP stdio client, same prompt, same pinned
`temperature=0`, `seed=42` — and printed what the harness discards:

```
ROUND TRIP 1
assistant content (verbatim):
'{"name": "load_circuit", "arguments": {"circuit_name": "13bus_feeder.dss"}}\n{"name": "get_all_bus_voltages", "arguments": {"max_buses": 50}}'
native message.tool_calls: []
load_circuit arguments: {"circuit_name": "13bus_feeder.dss"}
tool response:
{"ok": false, "data": null, "units": {},
 "error": "File not found: '13bus_feeder.dss'.",
 "hint": "Ensure the file exists inside 'C:\\Users\\mfarh\\Desktop\\FirstPrototype\\circuits'."}
get_all_bus_voltages response:
{"ok": false, "data": null, "units": {},
 "error": "No circuit is loaded", "hint": "Call load_circuit first."}

ROUND TRIP 2 — identical argument string, identical tool response
ROUND TRIP 3 — identical argument string, identical tool response
```

`load_circuit` **fails in every round** with `File not found`. It hits the "file does not exist" branch
(`mcp_server/tools.py:84-86`), never the "Access denied" branch (`:65-70`), so path-safety validation is
not implicated. The model re-sends the **same** wrong filename rather than varying its guess.

## Finding 3 — token arithmetic corroborating the remaining 6 round trips

The probe captured 3 of the saved run's 9 round trips. The saved JSON's own counters show rounds 2-9 were
byte-identical:

| | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 |
|---|---|---|---|---|---|---|---|---|---|
| `prompt_eval_count` | 302 | 487 | 596 | 705 | 814 | 923 | 1032 | 1141 | 1250 |
| delta | – | +185 | +109 | +109 | +109 | +109 | +109 | +109 | +109 |
| `eval_count` | 49 | 26 | 26 | 26 | 26 | 26 | 26 | 26 | 26 |

A constant +109 prompt delta and a constant 26-token completion across rounds 2-9 means the appended
assistant + tool messages were the same every round: same call, same response. 26 tokens matches the
single-line `{"name": "load_circuit", "arguments": {...}}` captured verbatim in Finding 2. Also: no
`solve_powerflow` call appears in any of the 3 runs, and the only `get_all_bus_voltages` is in round 1
(where the load had already failed) — a load that succeeded would have produced the
"Call 'solve_powerflow' next" hint. No load ever succeeded in the saved runs either.

## Finding 4 — why the model cannot recover

- The benchmark sent **no system message**: `tools/benchmark_ollama.py:105-107` was
  `messages = [{"role": "user", "content": prompt}]`. Contrast `app/ai_dock.py:83-87`, which prepends
  `SYSTEM_PROMPT`.
- **No tool lists circuits**: the model sees exactly `load_circuit`, `solve_powerflow`,
  `get_all_bus_voltages`.
- The error hint names the **absolute** allowed root but gives no valid relative example
  (`mcp_server/tools.py:84-86`), while the schema asks for a path relative to that root.
- The folder segment is **mandatory** — resolver behaviour, probed directly:

| `circuit_name` | result |
| :--- | :--- |
| `13bus_feeder.dss` / `13_bus_feeder.dss` / `13bus.dss` | `File not found` |
| `IEEE13Nodeckt.dss` (right filename, no folder) | `File not found` |
| `13Bus` | `Invalid file extension` |
| `13Bus/IEEE13Nodeckt.dss` | resolves |

At this commit only `circuits/13Bus/` holds `.dss` files (`IEEE13Nodeckt.dss`,
`IEEE13Bus_combined.dss`, `IEEELineCodes.DSS`).

## Finding 5 — the original Finding-5 theory is ruled out

`2026-09-25_tool_call_parsing.md` Finding 5 attributed the loop to the **success-path** hint emitted when
a circuit is "loaded and already converged" (`mcp_server/tools.py:121-127`), and claimed the model got a
tool failure from `get_all_bus_voltages` *after* a successful load, then re-interpreted "circuit loaded"
as its last successful action.

The captured data contradicts both halves:

1. `load_circuit` never succeeds (Findings 2 and 3), so the "already converged" hint is never emitted —
   that code path is unreachable in these runs.
2. `get_all_bus_voltages` did fail, but with `"No circuit is loaded"` — *because* the load had already
   failed, not after a successful one. It is never retried after round 1.

The loop is a **path-discovery failure, not a hint-wording failure**. Any fix targeting only the
success-path hint ("Do NOT call load_circuit again…") would not have changed this behaviour.

## Conclusion

Two independent defects, not one:

- **A.** `tools/benchmark_ollama.py` sent zero system context, unlike `app/ai_dock.py`, so the benchmark
  measured a structurally under-informed model and its numbers do not describe real GUI usage.
- **B.** `SYSTEM_PROMPT` itself listed two circuit paths that do not exist on disk
  (`'123Bus/IEEE123Master.dss'`, `'34Bus/ieee34Mod1.dss'`) — a live GUI bug, independent of the benchmark.

Status: diagnosis complete. Both defects and their benchmark verification are recorded in
`docs/PROGRESS.md`.
