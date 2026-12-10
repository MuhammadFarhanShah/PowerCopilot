"""Tests for S13 fault tool: T13 run_fault_study.

Style follows tests/test_equipment_tools.py: load + solve IEEE-13 through
the MCP tool layer, call the tool, assert the envelope. The tool must stay
trimmed (kA and pu only), give plain-words errors with a hint, leave the
circuit exactly as it found it, and be reachable through the one dispatcher
(`tools/ollama_utils.execute_session_tool`).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from core.session import CircuitSession
from mcp_server import tools
from tools.ollama_utils import execute_session_tool

IEEE13_DSS = PROJECT_ROOT / "circuits" / "13Bus" / "IEEE13Nodeckt.dss"

#: Trimmed-result ceiling for run_fault_study (Tool Admission Test (d):
#: the answer is trimmed to about 1.5 KB regardless of circuit size).
#: The envelope carries only bus, fault type, per-phase kA and per-phase pu.
MAX_FAULT_RESULT_CHARS = 1500


def _load_and_solve():
    session = CircuitSession()
    tools.load_circuit(session, "13Bus/IEEE13Nodeckt.dss")
    tools.solve_powerflow(session)
    return session


def test_fault_tool_returns_ka_and_pu_keys():
    session = _load_and_solve()
    res = tools.run_fault_study(session, "632", "3ph")
    assert res["ok"] is True, res
    data = res["data"]
    assert data["bus"].lower() == "632"
    assert data["faultType"] == "3ph"
    # The two keys the narration needs, in their stated units.
    assert "faultCurrentKa" in data
    assert "busVoltagePu" in data
    assert res["units"]["faultCurrentKa"] == "kA"
    assert res["units"]["busVoltagePu"] == "pu"
    assert data["faultCurrentKa"], "expected per-phase fault currents"
    for ka in data["faultCurrentKa"].values():
        assert isinstance(ka, (int, float))
        assert ka >= 0.0
    for pu in data["busVoltagePu"].values():
        assert isinstance(pu, (int, float))
        assert 0.0 <= pu <= 1.5


def test_fault_tool_invalid_fault_type_is_plain_words_error_with_hint():
    session = _load_and_solve()
    res = tools.run_fault_study(session, "632", "doubleline")
    assert res["ok"] is False
    error = res.get("error") or ""
    assert "not a fault type" in error
    assert "Traceback" not in error and "\n" not in error
    assert res.get("hint")
    for valid in ("3ph", "slg", "ll", "llg"):
        assert valid in res["hint"]


def test_fault_tool_unknown_bus_is_plain_words_error_with_hint():
    session = _load_and_solve()
    res = tools.run_fault_study(session, "no_such_bus", "3ph")
    assert res["ok"] is False
    error = res.get("error") or ""
    assert "no bus called" in error.lower()
    assert "Traceback" not in error and "\n" not in error
    assert res.get("hint")


def test_fault_tool_result_is_short():
    """The success envelope stays under the named length constant."""
    session = _load_and_solve()
    res = tools.run_fault_study(session, "632", "3ph")
    assert res["ok"] is True, res
    encoded = json.dumps(res, sort_keys=True)
    assert len(encoded) < MAX_FAULT_RESULT_CHARS, (
        f"result is {len(encoded)} chars, limit {MAX_FAULT_RESULT_CHARS}"
    )


def test_fault_tool_leaves_circuit_unchanged():
    session = _load_and_solve()
    before_summary = session.get_compact_voltages().get("summary", {})
    before = session.get_summary()

    res = tools.run_fault_study(session, "650", "3ph")
    assert res["ok"] is True, res

    after_summary = session.get_compact_voltages().get("summary", {})
    after = session.get_summary()
    assert after["bus_count"] == before["bus_count"] == 16
    assert after["total_load_kw"] == pytest.approx(before["total_load_kw"], abs=1e-6)
    # Losses are a derived quantity: the post-fault revert re-solve converges
    # to a fixed point ~3e-4 kW away. 1 W is still far below any real change.
    assert after["losses_kw"] == pytest.approx(before["losses_kw"], abs=1e-3)
    assert after["total_load_kw"] == pytest.approx(3466.0, abs=0.1)
    assert after["losses_kw"] == pytest.approx(112.4, abs=0.1)
    assert after_summary["min_pu"] == pytest.approx(before_summary["min_pu"], abs=1e-6)
    assert after_summary["max_pu"] == pytest.approx(before_summary["max_pu"], abs=1e-6)


def test_fault_tool_reachable_through_execute_session_tool():
    session = _load_and_solve()
    res = execute_session_tool(
        session, "run_fault_study", {"bus": "632", "fault_type": "3ph"}
    )
    assert res["ok"] is True, res
    assert "faultCurrentKa" in res["data"]
    assert "busVoltagePu" in res["data"]
