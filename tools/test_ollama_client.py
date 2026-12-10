"""Standalone diagnostic script connecting an Ollama model to the MCP server.

Uses native tool-calling over stdio with the OpenDSS MCP server.
Executes an agent loop: sends the prompt + tools to Ollama (/api/chat),
executes any tool calls requested by the model against the real MCP server,
feeds the tool results back, and repeats until a final natural-language answer
is produced.

Prints clean transcripts and logs timing/progress.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import Any

import httpx
from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

PYTHON_EXE = sys.executable
from tools.ollama_utils import (
    DEFAULT_KEEP_ALIVE,
    DEFAULT_MODEL,
    DEFAULT_OLLAMA_URL,
    HTTP_TIMEOUT,
    MAX_TOOL_CALLS,
    build_chat_payload,
    check_ollama as verify_ollama,
    convert_mcp_tool_to_ollama,
    default_model_options,
    detect_hardware,
    extract_tool_calls,
)

DEFAULT_PROMPT = (
    "Load the IEEE 13-bus circuit and tell me if there are any voltage violations."
)


def require_ollama(base_url: str, model_name: str) -> None:
    """CLI adapter over the shared check_ollama(): print the error and exit non-zero."""
    ok, err = verify_ollama(base_url, model_name)
    if not ok:
        print(f"Error: {err}", file=sys.stderr)
        sys.exit(1)



async def run_agent(model: str, user_prompt: str) -> None:
    """Run the tool-calling loop connecting Ollama and MCP server."""
    server_params = StdioServerParameters(
        command=PYTHON_EXE,
        args=["-m", "mcp_server"],
        cwd=str(PROJECT_ROOT),
    )

    print("=" * 80)
    print("Ollama <-> MCP Diagnostic Test Harness")
    print(f"Model: {model}")
    print(f"Prompt: {user_prompt}")
    print("=" * 80)
    print()
    model_options = default_model_options(detect_hardware())
    print(f"Model options: {model_options}")
    print(f"keep_alive: {DEFAULT_KEEP_ALIVE}")
    print()

    transcript_tool_events: list[dict[str, Any]] = []
    final_answer = ""

    async with stdio_client(server_params) as (read_stream, write_stream):
        async with ClientSession(read_stream, write_stream) as session:
            await session.initialize()

            # Query live tools directly from MCP server
            tool_list_result = await session.list_tools()
            live_tools = tool_list_result.tools
            ollama_tools = [convert_mcp_tool_to_ollama(t) for t in live_tools]

            print(f"Discovered {len(live_tools)} live tools from MCP server:")
            for t in live_tools:
                print(f"  - {t.name}: {t.description}")
            print()

            messages: list[dict[str, Any]] = [
                {"role": "user", "content": user_prompt}
            ]

            total_tool_calls = 0

            with httpx.Client(timeout=HTTP_TIMEOUT) as client:
                while True:
                    print(f"Waiting on model ({model})... (timeout={int(HTTP_TIMEOUT)}s)")
                    payload = build_chat_payload(
                        messages=messages,
                        tools=ollama_tools,
                        model=model,
                        stream=False,
                        **model_options,
                        keep_alive=DEFAULT_KEEP_ALIVE,
                    )

                    try:
                        resp = client.post(f"{DEFAULT_OLLAMA_URL}/api/chat", json=payload)
                        resp.raise_for_status()
                    except httpx.ReadTimeout:
                        print(f"Error: Model request timed out after {HTTP_TIMEOUT}s.", file=sys.stderr)
                        sys.exit(1)
                    except Exception as exc:
                        print(f"Error during Ollama API request: {exc}", file=sys.stderr)
                        sys.exit(1)

                    resp_data = resp.json()
                    resp_message = resp_data.get("message", {})
                    detected_calls = extract_tool_calls(resp_message)

                    if not detected_calls:
                        final_answer = resp_message.get("content") or ""
                        messages.append({"role": "assistant", "content": final_answer})
                        break

                    formatted_tool_calls = [
                        {"function": {"name": c["name"], "arguments": c["arguments"]}}
                        for c in detected_calls
                    ]
                    messages.append({
                        "role": "assistant",
                        "content": resp_message.get("content") or "",
                        "tool_calls": formatted_tool_calls,
                    })

                    for call in detected_calls:
                        total_tool_calls += 1
                        name = call["name"]
                        args = call["arguments"]

                        print(f"\n[Tool Call #{total_tool_calls}] -> {name}({json.dumps(args)})")

                        if total_tool_calls > MAX_TOOL_CALLS:
                            print(
                                f"Hit maximum tool call limit of {MAX_TOOL_CALLS}. Stopping loop.",
                                file=sys.stderr,
                            )
                            break

                        try:
                            mcp_result = await session.call_tool(name, args)
                            raw_result = (
                                mcp_result.content[0].text
                                if mcp_result.content
                                else "{}"
                            )
                        except Exception as exc:
                            raw_result = json.dumps({"ok": False, "error": str(exc)})

                        preview = f"{raw_result[:250]}..." if len(raw_result) > 250 else raw_result
                        print(f"[Tool Result #{total_tool_calls}] <- {preview}")

                        transcript_tool_events.append({
                            "call_id": total_tool_calls,
                            "name": name,
                            "arguments": args,
                            "result": raw_result,
                        })

                        messages.append({
                            "role": "tool",
                            "tool_name": name,
                            "content": raw_result,
                        })

                    if total_tool_calls >= MAX_TOOL_CALLS:
                        final_answer = "(Execution halted: reached maximum tool call limit)"
                        break

    print("\n" + "=" * 80)
    print("FINAL TRANSCRIPT")
    print("=" * 80)
    print(f"USER PROMPT:\n{user_prompt}\n")

    print(f"TOOL CALLS ({len(transcript_tool_events)} total):")
    if not transcript_tool_events:
        print("  (None)")
    else:
        for ev in transcript_tool_events:
            print(f"  Step {ev['call_id']}: {ev['name']}")
            print(f"    Arguments: {json.dumps(ev['arguments'])}")
            print(f"    Result:    {ev['result']}")
    print()

    print(f"FINAL MODEL ANSWER:\n{final_answer.strip()}")
    print("=" * 80)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Run Ollama native tool calling diagnostic test against the MCP server."
    )
    parser.add_argument(
        "prompt",
        nargs="?",
        default=DEFAULT_PROMPT,
        help=f"User prompt to send to the model (default: '{DEFAULT_PROMPT}')",
    )
    parser.add_argument(
        "--model",
        default=DEFAULT_MODEL,
        help=f"Ollama model name to use (default: '{DEFAULT_MODEL}')",
    )
    args = parser.parse_args()

    require_ollama(DEFAULT_OLLAMA_URL, args.model)
    asyncio.run(run_agent(args.model, args.prompt))


if __name__ == "__main__":
    main()

