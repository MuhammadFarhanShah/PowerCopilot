"""Hermetic tests for Groq's MULTI-ROUND tool loop and its stop conditions.

Background (docs/PROGRESS.md).  The app used to withdraw the tools after ONE
tool-bearing round for every provider.  That cap stopped a looping model
(llama3.1:8b called until MAX_TOOL_CALLS and returned nothing) but it also
blocked a CORRECT second call: a live Groq turn asked to "fix the overvoltage",
the model read the bus voltages, was about to call mitigate_overvoltage - the
right next step - and the withdrawn tools turned that into a 400
("Tool choice is none, but model called a tool").  So the cap punished work as
hard as it punished looping.

Groq now keeps the tools until the model stops asking for them.  The app only
steps in on a LACK OF PROGRESS:

  * the immediately PRECEDING call repeated the same tool AND arguments
    (consecutive only, so read -> fix -> re-read stays allowed),
  * a tool returned ok=False,
  * 8 calls, or 5 minutes - liveness floors, not budgets.

Each of those flips the existing tools-withdrawn flag, so the turn ends through
the same round-2 guard every provider already used.

What these pin:
1. the happy path: read -> fix -> prose in ONE turn, tools offered every round,
2. the consecutive-repeat stop, and that a non-consecutive repeat is allowed,
3. the tool-failure stop, the call ceiling and the time ceiling,
4. a failing final round still ends in ROUND2_NO_ANSWER_ERROR, never a raw
   provider string and never a silent empty answer,
5. Ollama and Gemini are UNCHANGED: one tool round, then tools withdrawn.

No network: _dispatch_round is scripted, so these tests never reach a provider.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

import app.ai_dock as ai_dock  # noqa: E402
from app.ai_dock import (  # noqa: E402
    PROVIDER_GEMINI,
    PROVIDER_GROQ,
    PROVIDER_OLLAMA,
    ROUND2_NO_ANSWER_ERROR,
    TOOL_LOOP_POLICY,
    AIAssistantWorker,
)
from app.groq_worker import GroqAssistantWorker  # noqa: E402
from core.session import CircuitSession  # noqa: E402

FAKE_KEY = "test-key-not-a-credential"
USER_PROMPT = "fix the overvoltage problem"


def _worker(provider: str) -> AIAssistantWorker:
    # A real (unloaded) session: the loop builds a live session-context message
    # every round, and an unloaded session is a valid state that simply tells
    # the model no circuit is loaded.  _run_tool is stubbed, so no tool ever
    # runs against it.
    #
    # Class choice mirrors the dock exactly (app/ai_dock.py _on_send_clicked):
    # Groq runs GroqAssistantWorker, everyone else runs AIAssistantWorker.
    cls = GroqAssistantWorker if provider == PROVIDER_GROQ else AIAssistantWorker
    return cls(
        session=CircuitSession(),
        messages=[{"role": "user", "content": USER_PROMPT}],
        tools_schema=[{"type": "function", "function": {"name": "x"}}],
        provider=provider,
        api_key=FAKE_KEY,
    )


def _stub_tools(worker: AIAssistantWorker, ok: bool = True) -> list[tuple[str, str]]:
    """Record executed calls; ok=False makes every tool report failure."""
    executed: list[tuple[str, str]] = []

    def _fake_run_tool(name, args, tool_call_id=""):
        executed.append((name, tool_call_id))
        return {"ok": ok}

    worker._run_tool = _fake_run_tool
    return executed


def _script(worker: AIAssistantWorker, outcomes: list):
    """Script the model: each entry is (text, calls) for one round."""
    dispatched: list[tuple[list[dict], bool]] = []

    def _fake_dispatch(messages, tools_offered):
        dispatched.append(([dict(m) for m in messages], tools_offered))
        return outcomes.pop(0)

    worker._dispatch_round = _fake_dispatch
    return dispatched


def _run(worker: AIAssistantWorker) -> tuple[list[tuple[str, list]], list[str]]:
    completed: list[tuple[str, list]] = []
    errors: list[str] = []
    worker.turn_completed.connect(lambda a, m: completed.append((a, list(m))))
    worker.error.connect(errors.append)
    worker.run()
    return completed, errors


def _call(name: str, **arguments) -> dict:
    return {"name": name, "arguments": arguments, "id": f"id_{name}"}


def test_policy_record_gives_groq_multi_round_and_leaves_others_alone():
    """One loop, one policy record: only Groq may keep calling tools."""
    assert TOOL_LOOP_POLICY[PROVIDER_GROQ]["multi_round"] is True
    assert TOOL_LOOP_POLICY[PROVIDER_OLLAMA]["multi_round"] is False
    assert TOOL_LOOP_POLICY[PROVIDER_GEMINI]["multi_round"] is False
    # The liveness floors are recorded, and are floors rather than a work cap.
    assert TOOL_LOOP_POLICY[PROVIDER_GROQ]["max_tool_calls"] >= 4
    assert TOOL_LOOP_POLICY[PROVIDER_GROQ]["time_budget_s"] > 0


def test_read_then_fix_then_prose_completes_in_one_turn():
    """The reported bug: two tools in one turn, prose answer, no error."""
    QApplication.instance() or QApplication([])
    worker = _worker(PROVIDER_GROQ)
    executed = _stub_tools(worker)
    dispatched = _script(
        worker,
        [
            ("", [_call("get_all_bus_voltages")]),
            ("", [_call("mitigate_overvoltage")]),
            ("Fixed: rg60 is now 1.0498 pu.", []),
        ],
    )
    completed, errors = _run(worker)

    assert errors == []
    assert [a for a, _ in completed] == ["Fixed: rg60 is now 1.0498 pu."]
    assert [name for name, _ in executed] == [
        "get_all_bus_voltages", "mitigate_overvoltage",
    ]
    # Tools were offered on BOTH tool rounds - the whole point of the change.
    assert dispatched[0][1] is True
    assert dispatched[1][1] is True
    # Each result is pinned to the id the provider returned for that call.
    assert [call_id for _, call_id in executed] == [
        "id_get_all_bus_voltages", "id_mitigate_overvoltage",
    ]


def test_repeated_identical_call_stops_the_tools():
    """Same tool, same args, twice running = stuck (llama3.1:8b's pathology)."""
    QApplication.instance() or QApplication([])
    worker = _worker(PROVIDER_GROQ)
    executed = _stub_tools(worker)
    dispatched = _script(
        worker,
        [
            ("", [_call("get_all_bus_voltages")]),
            ("", [_call("get_all_bus_voltages")]),   # identical repeat
            ("rg60 is at 1.056 pu.", []),            # tools now withdrawn
        ],
    )
    completed, errors = _run(worker)

    assert errors == []
    assert [a for a, _ in completed] == ["rg60 is at 1.056 pu."]
    # The repeated call is executed once, then the loop stops; the third round
    # is the tools-withdrawn round that produced the answer.
    assert len(dispatched) == 3
    assert dispatched[2][1] is False, "the stop must withdraw the tools"


def test_same_tool_different_arguments_is_progress_and_is_allowed():
    """read -> fix -> re-read to verify must NOT trip the repeat detector."""
    QApplication.instance() or QApplication([])
    worker = _worker(PROVIDER_GROQ)
    executed = _stub_tools(worker)
    dispatched = _script(
        worker,
        [
            ("", [_call("get_all_bus_voltages", max_buses=50)]),
            ("", [_call("mitigate_overvoltage")]),
            ("", [_call("get_all_bus_voltages", max_buses=10)]),  # different args
            ("Done, verified at 1.0498 pu.", []),
        ],
    )
    completed, errors = _run(worker)

    assert errors == []
    assert [a for a, _ in completed] == ["Done, verified at 1.0498 pu."]
    assert len(executed) == 3, "all three calls are legitimate progress"
    assert len(dispatched) == 4
    assert dispatched[3][1] is True, "tools stay on through read -> fix -> verify"


def test_failed_tool_stops_the_tools():
    """ok=False withdraws the tools so the model can narrate instead of looping."""
    QApplication.instance() or QApplication([])
    worker = _worker(PROVIDER_GROQ)
    executed = _stub_tools(worker, ok=False)
    dispatched = _script(
        worker,
        [
            ("", [_call("load_circuit", circuit_name="nope.dss")]),
            ("I could not load that circuit.", []),
        ],
    )
    completed, errors = _run(worker)

    assert errors == []
    assert [a for a, _ in completed] == ["I could not load that circuit."]
    assert len(executed) == 1
    assert dispatched[1][1] is False


def test_call_ceiling_stops_the_tools_and_still_answers():
    """8 distinct calls is the liveness floor; the turn still produces prose."""
    QApplication.instance() or QApplication([])
    worker = _worker(PROVIDER_GROQ)
    executed = _stub_tools(worker)
    ceiling = TOOL_LOOP_POLICY[PROVIDER_GROQ]["max_tool_calls"]
    dispatched = _script(
        worker,
        [("", [_call("get_all_bus_voltages", max_buses=n)]) for n in range(ceiling)]
        + [("Here is what I found.", [])],
    )
    completed, errors = _run(worker)

    assert errors == []
    assert [a for a, _ in completed] == ["Here is what I found."]
    assert len(executed) == ceiling
    assert dispatched[-1][1] is False, "the ceiling must withdraw the tools"


def test_time_budget_stops_the_tools(monkeypatch):
    """The wall-clock floor withdraws the tools and still yields an answer."""
    QApplication.instance() or QApplication([])
    worker = _worker(PROVIDER_GROQ)
    _stub_tools(worker)
    clock = {"t": 0.0}
    monkeypatch.setattr(ai_dock.time, "monotonic", lambda: clock["t"])

    def _fake_dispatch(messages, tools_offered):
        # Each round burns more than the whole budget once the first call ran.
        clock["t"] += 60.0
        if tools_offered:
            return "", [_call("get_all_bus_voltages", max_buses=int(clock["t"]))]
        return "Out of time; here is what I have.", []

    dispatched: list[bool] = []

    def _recording_dispatch(messages, tools_offered):
        dispatched.append(tools_offered)
        return _fake_dispatch(messages, tools_offered)

    worker._dispatch_round = _recording_dispatch
    completed, errors = _run(worker)

    assert errors == []
    assert [a for a, _ in completed] == ["Out of time; here is what I have."]
    assert dispatched[-1] is False, "the time floor must withdraw the tools"


def test_stopped_turn_never_leaks_a_raw_provider_string():
    """Every stopping path ends in prose or the clean error, never a raw error."""
    QApplication.instance() or QApplication([])
    worker = _worker(PROVIDER_GROQ)
    _stub_tools(worker)
    # Repeat -> tools withdrawn -> the model returns nothing usable at all.
    _script(
        worker,
        [
            ("", [_call("get_all_bus_voltages")]),
            ("", [_call("get_all_bus_voltages")]),
            ("", []),        # tools withdrawn, empty
            ("", []),        # nudged retry, still empty
        ],
    )
    completed, errors = _run(worker)

    assert completed == []
    assert errors == [ROUND2_NO_ANSWER_ERROR]
    assert "400" not in errors[0] and "Tool choice" not in errors[0]


def test_ollama_loop_is_unchanged_one_tool_round_then_withdrawn():
    """Regression: the 5g one-round shape still holds for Ollama."""
    QApplication.instance() or QApplication([])
    worker = _worker(PROVIDER_OLLAMA)
    executed = _stub_tools(worker)
    dispatched = _script(
        worker,
        [
            ("", [_call("mitigate_overvoltage")]),
            ("Fixed.", []),
        ],
    )
    completed, errors = _run(worker)

    assert errors == []
    assert [a for a, _ in completed] == ["Fixed."]
    assert len(executed) == 1
    assert dispatched[0][1] is True
    assert dispatched[1][1] is False, "Ollama must still withdraw after one round"


def test_gemini_loop_is_unchanged():
    """Regression: Gemini keeps the single-round policy for now."""
    QApplication.instance() or QApplication([])
    worker = _worker(PROVIDER_GEMINI)
    executed = _stub_tools(worker)
    dispatched = _script(
        worker,
        [
            ("", [_call("get_all_bus_voltages")]),
            ("Here are the voltages.", []),
        ],
    )
    completed, errors = _run(worker)

    assert errors == []
    assert len(executed) == 1
    assert dispatched[1][1] is False