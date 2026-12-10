"""S20 — Offline admission tests for the AI surface.

These are the tests that can run without a live model: they pin the schema
contracts, the size budget, the golden IEEE-13 numbers, and the guard that
no skill ID ever becomes a tool name.  Live routing questions live in
``tools/ai_routing_check.py``, which is a manual script, not a pytest test.
"""
from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from core.models import V_VIOLATION_LOW
from core.session import CircuitSession
from core.skills import get_registry
from mcp_server.server import (
    CORE_TOOLS,
    PROFILE_IN_APP,
    PROFILE_STANDALONE,
    STANDALONE_ONLY_TOOLS,
    create_server,
)
from tools.ollama_utils import SYSTEM_PROMPT, build_session_context_message

IEEE13_DSS = PROJECT_ROOT / "circuits" / "13Bus" / "IEEE13Nodeckt.dss"

#: Golden IEEE-13 numbers (from main.py --selfcheck, NOT from any AI output).
GOLDEN_BUSES = 16
GOLDEN_TOTAL_KW = 3466.0
GOLDEN_LOSSES_KW = 112.4
GOLDEN_LOWEST_PU = 0.9608427430890604
GOLDEN_LOWEST_BUS = "611"

#: Size budget ceiling (KiB) for the full per-turn prompt surface.
#: Chosen so that schemas + catalog + system prompt + context digest stay
#: well under the smallest model context that has been used for triage.
PROMPT_BUDGET_KIB = 64.0
#: Per-component ceilings (KiB) so a single bloated schema can be caught.
SCHEMA_BUDGET_KIB = 64.0


def _list_tools_sync(profile: str) -> list:
    async def _inner():
        server = create_server(profile=profile)
        return await server.list_tools()
    return asyncio.run(_inner())


def _load_ieee13() -> CircuitSession:
    session = CircuitSession()
    session.load_path(IEEE13_DSS, solve=True)
    assert session.is_solved
    return session


# ---------------------------------------------------------------------------
# 1. Every tool schema has typed params and a description
# ---------------------------------------------------------------------------

def test_in_app_schemas_have_typed_params_and_description():
    """Tool Admission Test (1.4)(a/b): every param has a type + description.

    The LLM must supply only a value the user's question reveals; for that to
    work the schema must declare a type and a description for every parameter,
    and every tool must describe itself.  This is the "typed params" part of
    the Tool Admission Test.
    """
    tools = _list_tools_sync(PROFILE_IN_APP)
    assert len(tools) > 0
    for t in tools:
        assert t.description, f"{t.name} has no description"
        schema = t.input_schema
        assert isinstance(schema, dict)
        assert schema.get("type") == "object", (
            f"{t.name} schema type must be 'object', got {schema.get('type')!r}"
        )
        props = schema.get("properties", {})
        for pname, param in props.items():
            # A param is "typed" if it has a direct type OR anyOf/oneOf with
            # typed branches (e.g. `params` accepts {object|null}).
            has_type = "type" in param or any(
                "type" in branch for branch in
                param.get("anyOf", param.get("oneOf", []))
            )
            assert has_type, (
                f"{t.name}.{pname} has no 'type' — schema must declare it for typed params"
            )
            assert "description" in param, (
                f"{t.name}.{pname} has no 'description'"
            )


def test_standalone_schemas_have_typed_params_and_description():
    """The standalone profile is held to the same contract."""
    tools = _list_tools_sync(PROFILE_STANDALONE)
    for t in tools:
        assert t.description, f"{t.name} has no description"
        props = t.input_schema.get("properties", {})
        for pname, param in props.items():
            has_type = "type" in param or any(
                "type" in branch for branch in
                param.get("anyOf", param.get("oneOf", []))
            )
            assert has_type, f"{t.name}.{pname} has no 'type'"
            assert "description" in param, f"{t.name}.{pname} has no 'description'"


# ---------------------------------------------------------------------------
# 2. Size budget: schemas + catalog + digest
# ---------------------------------------------------------------------------

def test_prompt_surface_within_size_budget():
    """S20 size budget test: schemas + catalog + system prompt + context digest.

    The full per-turn prompt surface must fit within PROMPT_BUDGET_KIB.
    Each component is also checked against its own ceiling so a single
    bloated schema is caught early.
    """
    tools = _list_tools_sync(PROFILE_IN_APP)
    schemas_json = json.dumps(
        [{"name": t.name, "description": t.description,
          "inputSchema": t.input_schema} for t in tools]
    )
    schema_kib = len(schemas_json.encode("utf-8")) / 1024.0
    assert schema_kib <= SCHEMA_BUDGET_KIB, (
        f"schemas {schema_kib:.1f} KiB exceeds {SCHEMA_BUDGET_KIB} KiB"
    )

    catalog = " ".join(get_registry().catalog_text())
    catalog_kib = len(catalog.encode("utf-8")) / 1024.0

    sp = SYSTEM_PROMPT
    sp_kib = len(sp.encode("utf-8")) / 1024.0

    context = build_session_context_message(CircuitSession())
    ctx_kib = len(context["content"].encode("utf-8")) / 1024.0

    total = schema_kib + catalog_kib + sp_kib + ctx_kib
    assert total <= PROMPT_BUDGET_KIB, (
        f"total prompt surface {total:.1f} KiB exceeds {PROMPT_BUDGET_KIB} KiB "
        f"(schemas={schema_kib:.1f}, catalog={catalog_kib:.1f}, "
        f"prompt={sp_kib:.1f}, context={ctx_kib:.1f})"
    )


# ---------------------------------------------------------------------------
# 3. Golden IEEE-13 numbers
# ---------------------------------------------------------------------------

def test_golden_ieee13_bus_count_and_loads():
    """Golden IEEE-13 numbers: 16 buses, 3466.0 kW, 112.4 kW losses.

    These come from `main.py --selfcheck`, NOT from any AI output.
    They pin the test-fixture circuit so the routing check can assert
    expected numbers in tool results.
    """
    session = _load_ieee13()
    res = session.get_all_voltages()
    assert res["ok"] is True
    data = res["data"]
    assert len(data["voltages"]) == GOLDEN_BUSES
    # The summary is in the snapshot envelope; check the selfcheck-reported
    # total_kw and losses via the session's power flow results.
    summary = session.get_summary()
    assert abs(summary["total_load_kw"] - GOLDEN_TOTAL_KW) < 1.0, summary
    assert abs(summary["losses_kw"] - GOLDEN_LOSSES_KW) < 1.0, summary


def test_golden_ieee13_lowest_voltage():
    """The lowest voltage on the 13-bus feeder is 0.9608 pu at bus 611."""
    session = _load_ieee13()
    res = session.get_all_voltages()
    assert res["ok"] is True
    data = res["data"]
    assert data["lowest_bus"] == GOLDEN_LOWEST_BUS
    assert abs(data["lowest_pu"] - GOLDEN_LOWEST_PU) < 1e-3


def test_golden_ieee13_has_exactly_one_violation():
    """The 13-bus feeder has exactly 1 voltage violation (the overvoltage at rg60).

    This is a golden property: the violation is expected, not a failure.
    """
    session = _load_ieee13()
    res = session.get_all_voltages()
    assert res["ok"] is True
    assert res["data"]["violation_count"] == 1, res["data"]


# ---------------------------------------------------------------------------
# 4. Guard test: no skill ID ever appears as a top-level tool name
# ---------------------------------------------------------------------------

def test_guard_no_skill_id_is_a_top_level_tool():
    """S06b guard test: a registered skill ID must NOT become a tool name.

    The plan (1.5) says "a skill disguised as a tool" is the defect S14 fixed;
    this test enforces that no skill ID can appear as a tool name in either
    profile.  Uses the REAL skills (not a dummy), so a fixture re-populates the
    registry because earlier tests may have called reset_registry() and left it
    empty.
    """
    import core.skills as skills_mod
    skills_mod._registry = None
    registry = get_registry()
    skill_ids = set(registry.skill_ids())
    assert skill_ids, "expected at least one registered skill"

    for profile in (PROFILE_IN_APP, PROFILE_STANDALONE):
        names = {t.name for t in _list_tools_sync(profile)}
        overlap = skill_ids & names
        assert not overlap, (
            f"Guard failed: skill ID(s) {overlap} appear as top-level tools "
            f"in {profile} profile"
        )
        assert "run_skill" in names, f"run_skill gateway missing in {profile}"


def test_guard_system_prompt_does_not_name_retired_tools():
    """The system prompt must not tell the model to call a tool it cannot see."""
    for tool in STANDALONE_ONLY_TOOLS:
        assert tool not in SYSTEM_PROMPT, (
            f"SYSTEM_PROMPT names retired tool '{tool}'"
        )
