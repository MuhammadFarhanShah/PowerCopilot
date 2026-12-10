"""Tests for the compact, model-facing view of a tool result (2026-09-29 Groq pass).

Why this exists: the Groq free tier allows 8K tokens per minute, and a
multi-round turn re-sends the whole conversation on EVERY round, so one tool
result is paid for once per remaining round.  A mitigate_overvoltage result is
dominated by `evaluation_trace` (every candidate tried, with its gate verdict)
and by two whole per-bus maps, none of which a summary needs.  So the model gets
a smaller COPY, derived in
core.skills.overvoltage_mitigation.model_facing_result, while the GUI/tool-call
panel keeps the full record - one result, two readers, ONE definition.

What these pin:
1. the compact copy drops only the bulky detail and keeps every field a
   narration needs, the persistence note included;
2. it is DERIVED by omission, not hand-maintained: a new small field flows
   through by itself and the source dict is never mutated;
3. every number in the compact copy equals the authoritative full result (the
   parity property - a narration built from it cannot contradict the record),
   and it is materially smaller, which is the whole point;
4. the dock sends the compact copy to the model and still emits AND returns the
   full one for the GUI.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

import app.ai_dock as ai_dock  # noqa: E402
from app.ai_dock import AIAssistantWorker  # noqa: E402
from core.session import CircuitSession  # noqa: E402
from core.skills import overvoltage_mitigation as ovm  # noqa: E402
from mcp_server import tools  # noqa: E402

CIRCUIT_RELPATH = "13Bus/IEEE13Nodeckt.dss"
CIRCUIT_PATH = str(PROJECT_ROOT / "circuits" / "13Bus" / "IEEE13Nodeckt.dss")

#: The keys the full record carries that the model must NOT receive wholesale.
BULKY_KEYS = ("evaluation_trace", "strategies")

#: The keys a narration actually reads.  Asserted present, not dropped.
NARRATION_KEYS = ("status", "message", "target_bus", "selected_strategy",
                  "modification", "circuit_modified", "applied")


def _applied_fix():
    """A real applied mitigation on the real 13-bus, and its full result."""
    session = CircuitSession()
    session.load_path(CIRCUIT_PATH, solve=False)
    session.solve()
    result = ovm.mitigate_overvoltage(session)
    assert result["status"] == ovm.STATUS_SUCCESS
    assert result["circuit_modified"] is True
    return result


def test_compact_copy_keeps_the_narration_and_drops_the_bulk():
    """Only the bulky detail is omitted; every field a summary reads survives."""
    full = _applied_fix()
    compact = ovm.model_facing_result(full)

    for key in NARRATION_KEYS:
        assert key in compact, f"{key} is not bulk: the model needs it"
    assert compact["persistence"] == full["persistence"]

    for key in BULKY_KEYS:
        assert key not in compact, f"{key} must not be re-sent on every round"

    for side in ("before", "after"):
        assert "buses" not in compact[side], "the per-bus map is 16+ entries of noise"
        for key in ("min_pu", "min_bus", "max_pu", "max_bus", "violation_count"):
            assert compact[side][key] == full[side][key]

    # The full record itself is untouched - that is what the GUI renders.
    assert "evaluation_trace" in full and "strategies" in full
    assert "buses" in full["before"] and "buses" in full["after"]


def test_compact_copy_is_parity_with_the_record_it_derives_from():
    """The narration numbers ARE the record's numbers, field by field.

    The correctness half of the trim: a smaller payload is worthless if it says
    something different.  Every value a model could quote is compared against the
    authoritative full result, and the concrete 13-bus numbers are pinned.
    """
    full = _applied_fix()
    compact = ovm.model_facing_result(full)

    assert compact["status"] == full["status"] == ovm.STATUS_SUCCESS
    assert compact["message"] == full["message"]
    assert compact["selected_strategy"] == full["selected_strategy"] == ovm.STRATEGY_TAP
    assert compact["modification"] == full["modification"]
    assert compact["target_bus"] == full["target_bus"] == "rg60"
    assert compact["circuit_modified"] is True
    assert compact["before"] == {k: v for k, v in full["before"].items() if k != "buses"}
    assert compact["after"] == {k: v for k, v in full["after"].items() if k != "buses"}

    # The narration a model can build from the compact copy alone.
    assert compact["modification"]["taps"] == {"reg1": 8, "reg2": 5, "reg3": 8}
    assert compact["before"]["max_pu"] == pytest.approx(1.0560, abs=1e-3)
    assert compact["before"]["violation_count"] == 1
    assert compact["after"]["max_pu"] <= ovm.V_VIOLATION_HIGH
    assert compact["after"]["violation_count"] == 0


def test_compact_copy_is_materially_smaller_than_the_record():
    """Byte evidence, on the real payload this change exists to shrink."""
    full = _applied_fix()
    compact = ovm.model_facing_result(full)

    full_bytes = len(json.dumps(full))
    compact_bytes = len(json.dumps(compact))
    assert compact_bytes * 2 < full_bytes, (
        "the model-facing copy must be materially smaller than the record: "
        f"{compact_bytes} vs {full_bytes} bytes"
    )


def test_compact_view_is_derived_so_a_new_small_field_flows_through():
    """Omission, not a second schema: there is nothing to keep in step by hand."""
    full = {
        "status": "x",
        "message": "y",
        "before": {"max_pu": 1.05, "buses": {"a": 1.0}},
        "after": {"max_pu": 1.04, "buses": {"a": 1.0}},
        "strategies": [{"strategy": "tap_adjustment"}],
        "evaluation_trace": [{"step": 1}],
    }
    full["a_field_added_later"] = "survives"

    compact = ovm.model_facing_result(full)

    assert compact["a_field_added_later"] == "survives", (
        "a new small field must reach the model without editing a second schema"
    )
    assert compact["before"] == {"max_pu": 1.05}
    assert compact["after"] == {"max_pu": 1.04}

    # The source is never mutated: the GUI's copy stays complete.
    assert full["evaluation_trace"] == [{"step": 1}]
    assert full["before"]["buses"] == {"a": 1.0}
    assert full["strategies"] == [{"strategy": "tap_adjustment"}]


def test_compact_view_of_a_dry_run_keeps_the_verification_fields():
    """A dry run says nothing was kept - that must survive the trim intact."""
    session = CircuitSession()
    session.load_path(CIRCUIT_PATH, solve=False)
    session.solve()

    result = ovm.mitigate_overvoltage(session, apply=False)
    compact = ovm.model_facing_result(result)

    assert compact["applied"] is False
    assert compact["circuit_modified"] is False
    assert compact["revert_verified"] is True
    assert compact["selected_strategy"] == ovm.STRATEGY_TAP
    assert "persistence" not in compact
    assert "evaluation_trace" not in compact
    assert compact["before"] == {k: v for k, v in result["before"].items() if k != "buses"}


def test_dock_sends_the_compact_copy_to_the_model_and_keeps_the_full_one(monkeypatch):
    """The dock's tool message is trimmed; the GUI signal and the return are not.

    Uses the REAL MCP envelope (tools.mitigate_overvoltage on the real 13-bus),
    so this cannot pass against a hand-written stand-in shape.
    """
    QApplication.instance() or QApplication([])
    session = CircuitSession()
    assert tools.load_circuit(session, CIRCUIT_RELPATH)["ok"] is True
    assert tools.solve_powerflow(session)["ok"] is True
    envelope = tools.mitigate_overvoltage(session)
    assert envelope["ok"] is True
    assert "evaluation_trace" in envelope["data"]

    worker = AIAssistantWorker(
        session=session,
        messages=[{"role": "user", "content": "fix the overvoltage problem"}],
        tools_schema=[],
    )
    emitted: list[dict] = []
    worker.tool_executed.connect(lambda name, args, res, ok: emitted.append(res))
    monkeypatch.setattr(ai_dock, "execute_session_tool", lambda s, name, args, **kw: envelope)

    worker._run_tool("mitigate_overvoltage", {})

    # What the model gets: the outcome, without the trace or the per-bus maps.
    message = worker._messages[-1]
    model_copy = json.loads(message["content"])
    assert message["role"] == "tool"
    assert message["tool_name"] == "mitigate_overvoltage"
    assert "evaluation_trace" not in model_copy["data"]
    assert "strategies" not in model_copy["data"]
    assert "buses" not in model_copy["data"]["before"]
    assert "buses" not in model_copy["data"]["after"]
    assert model_copy["data"]["persistence"]
    assert model_copy["data"]["message"] == envelope["data"]["message"]
    assert model_copy["hint"] == envelope["hint"]
    assert model_copy["units"] == envelope["units"]

    # What the GUI/tool-call panel gets: the full record, unchanged.
    assert emitted == [envelope]
    assert "evaluation_trace" in emitted[0]["data"]
    assert "buses" in emitted[0]["data"]["before"]
    assert "buses" in envelope["data"]["before"], "the trim must not mutate the record"


def test_other_tools_are_not_reshaped_by_the_compact_view():
    """One tool has bulk worth trimming; every other result is passed through."""
    QApplication.instance() or QApplication([])
    worker = AIAssistantWorker(
        session=CircuitSession(), messages=[], tools_schema=[],
    )

    voltages = {
        "ok": True,
        "data": {"summary": {"max_pu": 1.056}, "buses": {"rg60": 1.056}},
        "units": {"voltages": "per unit"},
        "error": None,
        "hint": None,
    }
    assert worker._model_facing_content("get_all_bus_voltages", voltages) == json.dumps(voltages)

    # The mitigation envelope with nothing loaded carries data=None; it must be
    # passed through rather than tripping over the compact view.
    failed = {
        "ok": False, "data": None, "units": {},
        "error": "No circuit is loaded", "hint": "Call load_circuit first.",
    }
    assert worker._model_facing_content("mitigate_overvoltage", failed) == json.dumps(failed)
