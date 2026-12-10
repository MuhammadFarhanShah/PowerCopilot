"""Standalone benchmark script for Ollama performance baseline."""
from __future__ import annotations

import argparse
import asyncio
import json
import statistics
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx
from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from core.session import CircuitSession
from tools.ollama_utils import (
    DEFAULT_MODEL,
    DEFAULT_OLLAMA_URL,
    HTTP_TIMEOUT,
    MAX_TOOL_CALLS,
    SYSTEM_PROMPT,
    build_system_prompt,
    build_chat_payload,
    build_session_context_message,
    check_ollama,
    detect_hardware,
    extract_tool_calls,
    get_ollama_tools_for_session,
)

BENCHMARK_PROMPT = "Load the 13 bus feeder and tell me about voltage violations"
NUM_RUNS = 3


def get_host_info() -> dict[str, Any]:
    """Host facts for the report, from the shared detector in tools/ollama_utils.

    Physical core count and RAM come from detect_hardware() (Win32 ctypes, no
    PowerShell subprocess); the old duplicated CIM probe lived here.
    """
    hardware = detect_hardware()
    note = (
        "Logical CPU count via os.cpu_count(); physical core count and total RAM "
        "via the shared detect_hardware() Win32 ctypes probe (no subprocess)."
    )
    if hardware["notes"]:
        note = f"{note} Notes: {'; '.join(hardware['notes'])}."
    return {
        "logical_cpus": hardware["logical_cpus"],
        "physical_cpus": hardware["physical_cpus"],
        "total_ram_bytes": hardware["total_ram_bytes"],
        "note": note,
    }


def get_ollama_ps(base_url: str = DEFAULT_OLLAMA_URL) -> list[dict[str, Any]]:
    try:
        resp = httpx.get(f"{base_url}/api/ps", timeout=5.0)
        if resp.status_code == 200:
            return resp.json().get("models", [])
    except Exception:
        pass
    return []


def warm_up(
    prompt: str,
    model: str,
    base_url: str = DEFAULT_OLLAMA_URL,
    model_options: dict[str, Any] | None = None,
    keep_alive: str | int | None = None,
) -> dict[str, Any]:
    """Untimed request that loads the model with this arm's settings.

    Ollama reloads the model whenever num_thread/num_ctx change, and that reload
    otherwise lands as a multi-second load_duration / TTFT spike on the first
    measured run. One warm-up request absorbs it, so every timed run starts warm;
    its Ollama stats are returned so the evidence stays in the report.
    """
    payload = build_chat_payload(
        messages=[{"role": "user", "content": prompt}],
        tools=[],
        model=model,
        stream=False,
        **(model_options or {}),
        keep_alive=keep_alive,
    )
    with httpx.Client(timeout=HTTP_TIMEOUT) as client:
        resp = client.post(f"{base_url}/api/chat", json=payload)
        resp.raise_for_status()
        data = resp.json()

    load_ns = data.get("load_duration")
    total_ns = data.get("total_duration")
    return {
        "load_duration_s": round(load_ns / 1e9, 3) if load_ns else None,
        "total_duration_s": round(total_ns / 1e9, 3) if total_ns else None,
        "prompt_eval_count": data.get("prompt_eval_count"),
        "eval_count": data.get("eval_count"),
    }


async def run_benchmark_trial(
    run_idx: int,
    prompt: str,
    model: str,
    base_url: str = DEFAULT_OLLAMA_URL,
    model_options: dict[str, Any] | None = None,
    keep_alive: str | int | None = None,
) -> dict[str, Any]:
    server_params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "mcp_server"],
        cwd=str(PROJECT_ROOT),
    )

    round_trips: list[dict[str, Any]] = []
    tool_sequence: list[str] = []
    total_tool_calls = 0
    first_token_time: float | None = None
    final_answer = ""

    # Wall clock runs from the first /api/chat request to the final answer;
    # MCP server spawn happens before the loop and is excluded.
    t_wall_start: float | None = None
    t_wall_end: float | None = None

    async with stdio_client(server_params) as (read_stream, write_stream):
        async with ClientSession(read_stream, write_stream) as session:
            await session.initialize()

            # The dock sends SYSTEM_PROMPT as the first message (see
            # app/ai_dock.py); the benchmark must do the same or it measures a
            # model that has no idea which circuits exist. It then sends the
            # same live-state grounding message (5g).
            #
            # The tool list comes from the same source as the dock
            # (get_ollama_tools_for_session, the in_app profile), not from
            # this subprocess's own registrations: the stdio server is the
            # standalone surface, and the benchmark measures GUI usage.
            #
            # Scope note: the state message is built at trial start only. Each
            # trial spawns a fresh MCP server subprocess, so "no circuit loaded"
            # is accurate there; the CircuitSession lives in that subprocess and
            # its mid-conversation state is not visible from this process, so the
            # harness does not mirror it (that would duplicate the state the dock
            # reads directly). Mid-conversation drift is covered by the dock path
            # and tests/test_free_typed_prompts.py instead.
            ollama_tools = get_ollama_tools_for_session(CircuitSession())
            messages: list[dict[str, Any]] = [
                {"role": "system", "content": build_system_prompt()},
                build_session_context_message(CircuitSession()),
                {"role": "user", "content": prompt},
            ]

            with httpx.Client(timeout=HTTP_TIMEOUT) as client:
                while True:
                    round_trip_idx = len(round_trips) + 1
                    t_req_start = time.perf_counter()
                    if t_wall_start is None:
                        t_wall_start = t_req_start
                    round_first_token_time: float | None = None

                    payload = build_chat_payload(
                        messages=messages,
                        tools=ollama_tools,
                        model=model,
                        stream=True,
                        **(model_options or {}),
                        keep_alive=keep_alive,
                    )

                    chunks = []
                    with client.stream("POST", f"{base_url}/api/chat", json=payload) as resp:
                        resp.raise_for_status()
                        for line in resp.iter_lines():
                            if not line:
                                continue
                            if round_first_token_time is None:
                                round_first_token_time = time.perf_counter()
                                if first_token_time is None:
                                    first_token_time = round_first_token_time
                            chunk = json.loads(line)
                            chunks.append(chunk)

                    t_req_end = time.perf_counter()
                    req_wall_duration = t_req_end - t_req_start
                    ttft = (round_first_token_time - t_req_start) if round_first_token_time else None

                    last_chunk = chunks[-1] if chunks else {}

                    total_duration_ns = last_chunk.get("total_duration")
                    eval_count = last_chunk.get("eval_count")
                    eval_duration_ns = last_chunk.get("eval_duration")
                    prompt_eval_count = last_chunk.get("prompt_eval_count")
                    prompt_eval_duration_ns = last_chunk.get("prompt_eval_duration")
                    load_duration_ns = last_chunk.get("load_duration")

                    eval_tps = None
                    if eval_count and eval_duration_ns and eval_duration_ns > 0:
                        eval_tps = eval_count / (eval_duration_ns / 1e9)

                    prompt_eval_tps = None
                    if prompt_eval_count and prompt_eval_duration_ns and prompt_eval_duration_ns > 0:
                        prompt_eval_tps = prompt_eval_count / (prompt_eval_duration_ns / 1e9)

                    full_content = "".join(
                        c.get("message", {}).get("content", "")
                        for c in chunks
                    )

                    all_tool_calls: list[dict[str, Any]] = []
                    for c in chunks:
                        msg = c.get("message", {})
                        tc = msg.get("tool_calls")
                        if tc and isinstance(tc, list):
                            all_tool_calls.extend(tc)

                    assembled_message: dict[str, Any] = {
                        "role": "assistant",
                        "content": full_content,
                    }
                    if all_tool_calls:
                        assembled_message["tool_calls"] = all_tool_calls

                    detected_calls = extract_tool_calls(assembled_message)

                    round_trip_stat = {
                        "round_trip": round_trip_idx,
                        "wall_duration_s": round(req_wall_duration, 4),
                        "time_to_first_token_s": round(ttft, 4) if ttft is not None else None,
                        "total_duration_ns": total_duration_ns,
                        "load_duration_ns": load_duration_ns,
                        "prompt_eval_count": prompt_eval_count,
                        "prompt_eval_duration_ns": prompt_eval_duration_ns,
                        "prompt_eval_tps": round(prompt_eval_tps, 2) if prompt_eval_tps else None,
                        "eval_count": eval_count,
                        "eval_duration_ns": eval_duration_ns,
                        "eval_tps": round(eval_tps, 2) if eval_tps else None,
                        "tool_calls_detected": [c["name"] for c in detected_calls],
                    }
                    round_trips.append(round_trip_stat)

                    if not detected_calls:
                        final_answer = full_content
                        messages.append({"role": "assistant", "content": full_content})
                        break

                    formatted_tool_calls = [
                        {"function": {"name": c["name"], "arguments": c["arguments"]}}
                        for c in detected_calls
                    ]
                    messages.append({
                        "role": "assistant",
                        "content": full_content,
                        "tool_calls": formatted_tool_calls,
                    })

                    for call in detected_calls:
                        total_tool_calls += 1
                        name = call["name"]
                        args = call["arguments"]
                        tool_sequence.append(name)

                        try:
                            mcp_result = await session.call_tool(name, args)
                            raw_result = (
                                mcp_result.content[0].text
                                if mcp_result.content
                                else "{}"
                            )
                        except Exception as exc:
                            raw_result = json.dumps({"ok": False, "error": str(exc)})

                        messages.append({
                            "role": "tool",
                            "tool_name": name,
                            "content": raw_result,
                        })

                    if total_tool_calls >= MAX_TOOL_CALLS:
                        final_answer = "(Execution halted: reached maximum tool call limit)"
                        break

                t_wall_end = time.perf_counter()

    assert t_wall_start is not None and t_wall_end is not None
    total_wall_clock_time = t_wall_end - t_wall_start
    overall_ttft = (first_token_time - t_wall_start) if first_token_time else None

    # Ollama reported memory usage
    memory_info = get_ollama_ps(base_url)

    total_eval_tokens = sum(r["eval_count"] or 0 for r in round_trips)
    total_eval_duration_ns = sum(r["eval_duration_ns"] or 0 for r in round_trips)
    total_prompt_tokens = sum(r["prompt_eval_count"] or 0 for r in round_trips)
    total_prompt_duration_ns = sum(r["prompt_eval_duration_ns"] or 0 for r in round_trips)

    overall_eval_tps = (
        round(total_eval_tokens / (total_eval_duration_ns / 1e9), 2)
        if total_eval_duration_ns > 0
        else None
    )

    return {
        "run_index": run_idx,
        "wall_clock_time_s": round(total_wall_clock_time, 4),
        "time_to_first_token_s": round(overall_ttft, 4) if overall_ttft is not None else None,
        "round_trip_count": len(round_trips),
        "tool_sequence": tool_sequence,
        "total_eval_tokens": total_eval_tokens,
        "total_prompt_tokens": total_prompt_tokens,
        "ollama_eval_tokens_per_sec": overall_eval_tps,
        "round_trips": round_trips,
        "memory_info": memory_info,
        "final_answer": final_answer,
    }


def compute_aggregate_stats(values: list[float]) -> dict[str, float]:
    if not values:
        return {"mean": 0.0, "median": 0.0, "min": 0.0, "max": 0.0}
    return {
        "mean": round(statistics.mean(values), 4),
        "median": round(statistics.median(values), 4),
        "min": round(min(values), 4),
        "max": round(max(values), 4),
    }


async def run_benchmark(
    prompt: str = BENCHMARK_PROMPT,
    model: str = DEFAULT_MODEL,
    num_runs: int = NUM_RUNS,
    base_url: str = DEFAULT_OLLAMA_URL,
    label: str = "baseline",
    model_options: dict[str, Any] | None = None,
    keep_alive: str | int | None = None,
    warmup: int = 1,
    unload_first: bool = False,
) -> dict[str, Any]:
    ok, err = check_ollama(base_url, model)
    if not ok:
        print(f"Error: {err}", file=sys.stderr)
        sys.exit(1)

    host_info = get_host_info()
    model_options = dict(model_options or {})
    runs = []
    warmup_runs: list[dict[str, Any]] = []

    ram_bytes = host_info.get("total_ram_bytes")
    ram_txt = f"{ram_bytes / (1 << 30):.0f} GiB" if ram_bytes else "unknown"
    print("=" * 80)
    print("OLLAMA PERFORMANCE BENCHMARK HARNESS")
    print(f"Model: {model}")
    print(f"Prompt: {prompt}")
    print(f"Repetitions: {num_runs}")
    print(f"Label: {label}")
    print(
        f"Host: Logical CPUs={host_info['logical_cpus']}, "
        f"Physical Cores={host_info['physical_cpus']}, RAM={ram_txt}"
    )
    print(f"Model options: {model_options or 'none (Ollama auto-detects)'}")
    print(f"keep_alive: {keep_alive!r}")
    print(f"Warm-up requests (excluded from stats): {warmup}")
    print("=" * 80)
    print()

    if unload_first:
        print("Unloading model first so this arm starts from a cold load...")
        unload_model(model, base_url)
        print()

    for i in range(1, max(warmup, 0) + 1):
        print(f"--- Warm-up {i}/{warmup} (not measured) ---")
        stats = warm_up(prompt, model, base_url, model_options, keep_alive)
        warmup_runs.append(stats)
        print(f"Warm-up complete: {stats}")
        print()

    for i in range(1, num_runs + 1):
        print(f"--- Running Trial {i}/{num_runs} ---")
        run_data = await run_benchmark_trial(
            i, prompt, model, base_url, model_options, keep_alive
        )
        runs.append(run_data)
        print(
            f"Run {i} complete: Wall={run_data['wall_clock_time_s']}s, "
            f"TTFT={run_data['time_to_first_token_s']}s, "
            f"RoundTrips={run_data['round_trip_count']}, "
            f"EvalTPS={run_data['ollama_eval_tokens_per_sec']}, "
            f"Tools={run_data['tool_sequence']}"
        )
        print()

    wall_times = [r["wall_clock_time_s"] for r in runs]
    ttft_times = [r["time_to_first_token_s"] for r in runs if r["time_to_first_token_s"] is not None]
    tokens_per_sec = [
        r["ollama_eval_tokens_per_sec"]
        for r in runs
        if r["ollama_eval_tokens_per_sec"] is not None
    ]
    round_trips = [float(r["round_trip_count"]) for r in runs]

    aggregates = {
        "wall_clock_time_s": compute_aggregate_stats(wall_times),
        "time_to_first_token_s": compute_aggregate_stats(ttft_times),
        "eval_tokens_per_sec": compute_aggregate_stats(tokens_per_sec),
        "round_trip_count": compute_aggregate_stats(round_trips),
    }

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    report = {
        "timestamp": timestamp,
        "label": label,
        "model": model,
        "prompt": prompt,
        "num_runs": num_runs,
        "host_info": host_info,
        "model_options": model_options,
        "keep_alive": keep_alive,
        "warmup_excluded": warmup_runs,
        "aggregates": aggregates,
        "runs": runs,
    }

    out_dir = PROJECT_ROOT / "docs" / "benchmarks"
    out_dir.mkdir(parents=True, exist_ok=True)
    report_json_path = out_dir / f"{timestamp}_{label}.json"
    report_md_path = out_dir / f"{timestamp}_{label}.md"

    with open(report_json_path, "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2)

    # Format Markdown summary
    md_lines = [
        f"# Ollama Performance Benchmark: {label}",
        f"",
        f"- **Timestamp**: `{timestamp}`",
        f"- **Model**: `{model}`",
        f"- **Prompt**: `{prompt}`",
        f"- **Repetitions**: {num_runs}",
        f"- **Host Info**: Logical CPUs: {host_info['logical_cpus']}, Physical Cores: {host_info['physical_cpus']}, RAM: {ram_txt}",
        f"- **Model Options**: `{json.dumps(model_options) if model_options else 'none (Ollama auto-detects)'}`",
        f"- **keep_alive**: `{keep_alive!r}`",
        f"- **Warm-up requests (excluded from stats)**: {len(warmup_runs)}",
        f"",
        f"## Aggregate Statistics",
        f"",
        f"| Metric | Mean | Median | Min | Max |",
        f"| :--- | :--- | :--- | :--- | :--- |",
        f"| Wall-clock Time (s) | {aggregates['wall_clock_time_s']['mean']} | {aggregates['wall_clock_time_s']['median']} | {aggregates['wall_clock_time_s']['min']} | {aggregates['wall_clock_time_s']['max']} |",
        f"| Time to First Token (s) | {aggregates['time_to_first_token_s']['mean']} | {aggregates['time_to_first_token_s']['median']} | {aggregates['time_to_first_token_s']['min']} | {aggregates['time_to_first_token_s']['max']} |",
        f"| Eval Tokens / sec | {aggregates['eval_tokens_per_sec']['mean']} | {aggregates['eval_tokens_per_sec']['median']} | {aggregates['eval_tokens_per_sec']['min']} | {aggregates['eval_tokens_per_sec']['max']} |",
        f"| LLM Round Trips | {aggregates['round_trip_count']['mean']} | {aggregates['round_trip_count']['median']} | {aggregates['round_trip_count']['min']} | {aggregates['round_trip_count']['max']} |",
        f"",
        f"## Individual Run Details",
        f"",
    ]

    for r in runs:
        md_lines.extend([
            f"### Run {r['run_index']}",
            f"- **Wall-clock Time**: {r['wall_clock_time_s']} s",
            f"- **Time to First Token**: {r['time_to_first_token_s']} s",
            f"- **Round Trips**: {r['round_trip_count']}",
            f"- **Tool Sequence**: `{r['tool_sequence']}`",
            f"- **Ollama Eval Speed**: {r['ollama_eval_tokens_per_sec']} tokens/s (Eval Tokens: {r['total_eval_tokens']}, Prompt Tokens: {r['total_prompt_tokens']})",
            f"- **Memory Usage**: {json.dumps(r['memory_info'])}",
            f"",
            f"**Final Answer**:",
            f"> {r['final_answer'].strip()}",
            f"",
        ])

    with open(report_md_path, "w", encoding="utf-8") as f:
        f.write("\n".join(md_lines) + "\n")

    print("=" * 80)
    print("BENCHMARK COMPLETED")
    print(f"JSON Report: {report_json_path}")
    print(f"Markdown Report: {report_md_path}")
    print("=" * 80)

    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="Ollama baseline benchmark tool.")
    parser.add_argument("--prompt", default=BENCHMARK_PROMPT, help="Prompt to test.")
    parser.add_argument("--model", default=DEFAULT_MODEL, help="Model name.")
    parser.add_argument("--runs", type=int, default=NUM_RUNS, help="Number of repetitions.")
    parser.add_argument(
        "--label",
        default="baseline",
        help="Label used in the report filename and title (default: 'baseline').",
    )
    parser.add_argument(
        "--num-thread",
        type=int,
        default=None,
        help="Ollama num_thread; omit to let Ollama auto-detect.",
    )
    parser.add_argument(
        "--num-ctx",
        type=int,
        default=None,
        help="Ollama num_ctx; omit to use Ollama's own default.",
    )
    parser.add_argument(
        "--num-predict",
        type=int,
        default=None,
        help="Ollama num_predict; omit to let Ollama decide.",
    )
    parser.add_argument(
        "--keep-alive",
        default=None,
        help='Ollama keep_alive, e.g. "30m", 0 or -1; omit to use Ollama\'s 5m default.',
    )
    parser.add_argument(
        "--warmup",
        type=int,
        default=1,
        help="Untimed warm-up requests before the measured runs (default: 1).",
    )
    parser.add_argument(
        "--unload-first",
        action="store_true",
        help="Unload the model before starting so this arm begins from a cold load.",
    )
    args = parser.parse_args()

    model_options = {
        key: value
        for key, value in (
            ("num_thread", args.num_thread),
            ("num_ctx", args.num_ctx),
            ("num_predict", args.num_predict),
        )
        if value is not None
    }

    asyncio.run(
        run_benchmark(
            prompt=args.prompt,
            model=args.model,
            num_runs=args.runs,
            label=args.label,
            model_options=model_options,
            keep_alive=args.keep_alive,
            warmup=args.warmup,
            unload_first=args.unload_first,
        )
    )


if __name__ == "__main__":
    main()
