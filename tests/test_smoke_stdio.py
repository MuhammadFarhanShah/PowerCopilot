"""Smoke test: spawn `python -m mcp_server` over stdio and exercise the tools.

Uses the mcp client SDK (mcp 2.x) over stdio transport.  A protocol failure
caused by stray stdout output from the server will make this test fail because
the JSON-RPC framing will be corrupted.

The server subprocess is always cleaned up via the async context manager;
a hard timeout prevents the test from hanging.

API verified by inspecting the mcp package (not written from memory):
- stdio_client(StdioServerParameters(...)) -> AsyncGenerator[(read, write)]
- ClientSession(read, write) -> async context manager
- session.initialize() -> InitializeResult
- session.list_tools() -> ListToolsResult  (has .tools: list[Tool], each has .name)
- session.call_tool(name, args) -> CallToolResult  (has .content: list[TextContent])
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import pytest
import anyio
from mcp.client.stdio import stdio_client, StdioServerParameters
from mcp import ClientSession

# Path to the Python interpreter inside our venv
PYTHON = sys.executable

# Relative path inside the allowed circuits directory
CIRCUIT_13BUS = "13Bus/IEEE13Nodeckt.dss"

# Maximum seconds the entire test may take
STDIO_TIMEOUT = 60.0


async def _run_smoke() -> None:
    """Async body of the smoke test.

    stdio_client is an async context manager that spawns the subprocess and
    cleans it up on exit, even if an assertion fails.
    """
    server_params = StdioServerParameters(
        command=PYTHON,
        args=["-m", "mcp_server"],
        cwd=str(PROJECT_ROOT),
    )

    async with stdio_client(server_params) as (read_stream, write_stream):
        async with ClientSession(read_stream, write_stream) as session:
            await session.initialize()

            # --- list_tools: expect exactly the seven tool names ---
            # Over stdio, list_tools() returns a ListToolsResult with .tools attribute
            list_result = await session.list_tools()
            tool_names = sorted(t.name for t in list_result.tools)
            assert tool_names == sorted(
                ["add_capacitor", "add_der", "add_reactor", "find_buses", "find_elements",
                 "get_all_bus_voltages", "inspect_bus", "inspect_element",
                 "load_circuit", "load_solve_getvoltages", "mitigate_overvoltage",
                 "query_qsts_result",
                 "remove_shunt", "run_fault_study", "run_skill", "set_regulator_tap", "solve_powerflow",
                 "trace_network"]
            ), f"Unexpected tools: {tool_names}"

            # --- get_all_bus_voltages BEFORE load: expect ok=False + 'load_circuit' hint ---
            result = await session.call_tool("get_all_bus_voltages", {})
            assert result.content, "get_all_bus_voltages returned empty content"
            raw_text = result.content[0].text
            payload = json.loads(raw_text)
            assert payload["ok"] is False, (
                f"Expected ok=False before load, got: {payload}"
            )
            hint = payload.get("hint") or ""
            assert "load_circuit" in hint, (
                f"Expected 'load_circuit' in hint, got: {hint!r}"
            )

            # --- load_circuit ---
            result = await session.call_tool(
                "load_circuit", {"circuit_name": CIRCUIT_13BUS}
            )
            assert result.content
            payload = json.loads(result.content[0].text)
            assert payload["ok"] is True, f"load_circuit failed: {payload}"

            # --- solve_powerflow ---
            result = await session.call_tool("solve_powerflow", {})
            assert result.content
            payload = json.loads(result.content[0].text)
            assert payload["ok"] is True, f"solve_powerflow failed: {payload}"
            assert payload["data"]["converged"] is True

            # --- get_all_bus_voltages ---
            result = await session.call_tool("get_all_bus_voltages", {})
            assert result.content
            payload = json.loads(result.content[0].text)
            assert payload["ok"] is True, f"get_all_bus_voltages failed: {payload}"
            summary = payload["data"]["summary"]
            assert summary["total_buses"] == 16
            assert summary["converged"] is True

            # --- load_solve_getvoltages (circuit already loaded, tests reuse) ---
            result = await session.call_tool(
                "load_solve_getvoltages", {"circuit_name": CIRCUIT_13BUS}
            )
            assert result.content
            payload = json.loads(result.content[0].text)
            assert payload["ok"] is True, f"load_solve_getvoltages failed: {payload}"
            data = payload["data"]
            assert data["bus_count"] == 16
            assert data["converged"] is True
            assert data["stage_reached"] == "voltages"
            assert data["reloaded"] is False



def test_stdio_smoke():
    """Full stdio round-trip: list_tools, pre-load error, load, solve, voltages."""

    async def _body():
        with anyio.move_on_after(STDIO_TIMEOUT) as cancel_scope:
            await _run_smoke()
        if cancel_scope.cancelled_caught:
            pytest.fail(
                f"MCP stdio smoke test timed out after {STDIO_TIMEOUT}s"
            )

    anyio.run(_body)
