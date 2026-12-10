"""Tests for S09 tool profiles: `in_app` vs `standalone`.

The AI dock inside the GUI is the `in_app` surface: the editor loads
and solves the circuit on screen, so the model is never shown the
load/solve tools. The stdio MCP server (`python -m mcp_server`) is
`standalone`: external clients have no GUI to load or solve for them,
so they keep all of them. The split changes what the LLM is SHOWN -
every tool stays dispatchable through the one dispatcher
(`tools/ollama_utils.execute_session_tool`), which is what the GUI's
own tests already rely on.

S19 adds tool tiers: Ollama (local models) gets CORE_TOOLS only;
Groq gets all in_app tools. The test below checks the tiered behavior.
"""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from core.models import V_VIOLATION_HIGH, V_VIOLATION_LOW
from core.session import CircuitSession
from mcp_server.server import (
    PROFILE_IN_APP,
    PROFILE_STANDALONE,
    STANDALONE_ONLY_TOOLS,
    CORE_TOOLS,
    create_server,
)
from tools.ollama_utils import (
    SYSTEM_PROMPT,
    execute_session_tool,
    get_ollama_tools_for_session,
)

IEEE13_DSS = PROJECT_ROOT / "circuits" / "13Bus" / "IEEE13Nodeckt.dss"

#: The full in_app tool set (what the GUI shows and Groq gets): 13 tools.
IN_APP_TOOLS = (
    "add_capacitor",
    "add_der",
    "add_reactor",
    "find_buses",
    "find_elements",
    "inspect_bus",
    "inspect_element",
    "query_qsts_result",
    "remove_shunt",
    "run_fault_study",
    "run_skill",
    "set_regulator_tap",
    "trace_network",
)

#: Core tools for Ollama (S19 tiered profiles).
#: These are the essential read/skill tools that work in one round.


#: Core tools for Ollama (S19 tiered profiles).
#: These are the essential read/skill tools that work in one round.
CORE_TOOLS_LOCAL = CORE_TOOLS


def _registered(profile: str) -> list[str]:
    server = create_server(profile=profile)
    tools = asyncio.run(server.list_tools())
    return sorted(t.name for t in tools)


def test_in_app_profile_registers_none_of_the_four():
    """The dock's surface: the full in_app tool set, no load/solve."""
    assert len(IN_APP_TOOLS) == 13, IN_APP_TOOLS
    names = _registered(PROFILE_IN_APP)
    assert len(names) == 13, names
    assert names == sorted(IN_APP_TOOLS), names
    assert not set(names) & STANDALONE_ONLY_TOOLS


def test_standalone_profile_still_registers_the_four():
    """The stdio MCP server keeps the load/solve tools for external clients."""
    names = _registered(PROFILE_STANDALONE)
    assert len(names) == 18, names
    assert set(STANDALONE_ONLY_TOOLS) <= set(names)
    assert len(names) == len(IN_APP_TOOLS) + len(STANDALONE_ONLY_TOOLS)


def test_standalone_only_tools_is_exactly_the_retired_set():
    """One definition of the retired-from-in-app set; guards against drift."""
    assert STANDALONE_ONLY_TOOLS == frozenset({
        "load_circuit", "solve_powerflow",
        "get_all_bus_voltages", "load_solve_getvoltages",
        "mitigate_overvoltage",
    })


def test_dock_schema_source_offers_core_for_ollama():
    """Ollama gets core tools only (S19 tiered profiles).

    `get_ollama_tools_for_session` is the single source every provider
    schema builder reads (Ollama, Groq passes it through, Gemini
    reshapes it). Ollama gets CORE_TOOLS; Groq gets the full IN_APP_TOOLS.
    """
    schemas = get_ollama_tools_for_session(CircuitSession())
    names = {s["function"]["name"] for s in schemas}
    assert names == CORE_TOOLS_LOCAL, (names, CORE_TOOLS_LOCAL)
    # The fault tool is extended, never core: Ollama must not see it.
    assert "run_fault_study" not in CORE_TOOLS_LOCAL
    assert "run_fault_study" not in names


def test_dock_schema_source_offers_all_for_groq():
    """Groq gets the full in_app tool set (S19 tiered profiles).

    Regression: previously `get_ollama_tools_for_session` filtered to
    CORE_TOOLS for every provider, so the system prompt routed the model
    to `run_fault_study` but that tool was absent from the request —
    causing Groq's 400 "attempted to call tool 'run_fault_study' which
    was not in request.tools". Groq must now see all 13 in-app tools.
    """
    schemas = get_ollama_tools_for_session(CircuitSession(), provider="Groq")
    names = {s["function"]["name"] for s in schemas}
    assert names == set(IN_APP_TOOLS), (names, IN_APP_TOOLS)
    assert "run_fault_study" in names


def test_in_app_profile_registers_full_set():
    """The in-app MCP profile registers all IN_APP_TOOLS."""
    names = _registered(PROFILE_IN_APP)
    assert set(names) == set(IN_APP_TOOLS)


def test_system_prompt_names_none_of_the_four():
    """The system prompt must not tell the in-app model to call a retired tool."""
    for tool in STANDALONE_ONLY_TOOLS:
        assert tool not in SYSTEM_PROMPT, tool


def test_unknown_tool_error_names_the_in_app_surface():
    """The dispatcher's unknown-tool reply lists what the in-app model may call."""
    res = execute_session_tool(CircuitSession(), "no_such_tool", {})
    assert res["ok"] is False
    assert "no_such_tool" in res["error"]
    for tool in STANDALONE_ONLY_TOOLS:
        assert tool not in res["error"], tool
    for tool in IN_APP_TOOLS:
        assert tool in res["error"], tool


def test_in_app_ai_answers_a_bus_voltage_question_without_solving():
    """S09 done-when: "what is the voltage at 634?" via a read, no solve call.

    The circuit is loaded the way the editor loads it (one load_path
    with solve=True); the ANSWER itself comes from `inspect_bus` through
    the one dispatcher - a read-only tool that never re-solves. Before
    S09 this path did not exist: the dispatcher knew nothing about the
    read tools, so the model was shown a tool it could not actually
    call.
    """
    session = CircuitSession()
    session.load_path(IEEE13_DSS, solve=True)
    assert session.is_solved

    res = execute_session_tool(session, "inspect_bus", {"bus": "634"})
    assert res["ok"] is True, res
    data = res["data"]
    assert data["bus"] == "634"
    assert len(data["voltages_pu"]) == 3
    for pu in data["voltages_pu"]:
        assert V_VIOLATION_LOW <= pu <= V_VIOLATION_HIGH
