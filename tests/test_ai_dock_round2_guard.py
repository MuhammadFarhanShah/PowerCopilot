"""Hermetic tests for the shared round-2 safety net in AIAssistantWorker.run().

The guard is provider-agnostic by design (AGENTS.md rule 1: one
implementation): any provider's model can reply tool-call-shaped or empty in
the round where the tools were withdrawn.  What these pin:
1. the Ollama happy path is a NO-OP for the guard - round 2 with prose
   completes after exactly two dispatches, no nudge message, no error (with
   tools=[] Ollama structurally cannot return a tool call, 5g's finding),
2. a tool-call-shaped round 2 is retried exactly once with ROUND2_NUDGE and
   the recovered prose becomes the answer (and the nudge is never persisted
   into the conversation),
3. a second tool-call-shaped or empty reply raises ROUND2_NO_ANSWER_ERROR
   through the ordinary error signal - never an empty turn_completed - and
   the provider API key never appears in it,
4. an empty round 2 without tool calls takes the same guard path (the
   silent-empty-answer trap this guard exists to close).

A second concern lives in _grounding_call(), which these tests also pin with a
loaded circuit: whether the app forces a tool call for the user's message.  A
pure greeting must not ("hi" used to cost ~4K tokens of forced grounding); a
greeting carrying a real question must still, or the saving becomes a silent 5g
regression.  Since S09 the forced call is the read-only find_buses - the
in-app surface has no load/solve tools to force.

run() is called synchronously (it is a plain method on QThread, same idiom as
tests/test_free_typed_prompts.py) and _dispatch_round is scripted, so nothing
touches the network, Ollama, or any real API key.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

# Same headless idiom as main.py and the other GUI tests, so plain `pytest`
# can construct Qt objects without a display.
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

from app.ai_dock import (  # noqa: E402
    PROVIDER_GROQ,
    PROVIDER_OLLAMA,
    ROUND2_NUDGE,
    ROUND2_NO_ANSWER_ERROR,
    AIAssistantWorker,
)
from core.session import CircuitSession  # noqa: E402

# A dummy value, never a real credential.
FAKE_KEY = "test-key-not-a-credential"

STRAY_CALL = {"name": "mitigate_overvoltage", "arguments": {}}
USER_PROMPT = "fix the overvoltage and then tell me results"
ROUND1_REPLY = ("", [STRAY_CALL])
ROUND2_PROSE = ("Mitigation complete: peak bus voltage 1.051 pu -> 1.042 pu.", [])


class _SessionStub:
    """A session that reports a loaded circuit - just enough for the grounding gate.

    Only two attributes are read by the code under test: plan_grounding_call()
    reads is_loaded, build_session_context_message() reads is_loaded and
    dss_path (it deliberately does NOT read is_solved - see its docstring on
    prompt-cache stability; the is_solved below is kept only as a realistic
    stand-in).  No real .dss is needed because _stub_tools means no tool ever
    executes.  Same double idiom as tests/test_live_refresh.py's _StubSession,
    and it avoids duplicating _MINIMAL_DSS into a second test module.
    """

    is_loaded = True
    is_solved = True
    dss_path = "circuits/13Bus/IEEE13Bus_combined.dss"


def _worker(
    provider: str = PROVIDER_OLLAMA,
    prompt: str = USER_PROMPT,
    session: CircuitSession | None = None,
) -> AIAssistantWorker:
    """A worker shaped like the dock's, for a turn that already has history.

    prompt/session default to the original shape (one user turn, no circuit),
    so every pre-existing call site is unchanged.
    """
    return AIAssistantWorker(
        session=CircuitSession() if session is None else session,
        messages=[{"role": "user", "content": prompt}],
        tools_schema=[
            {
                "type": "function",
                "function": {
                    "name": "mitigate_overvoltage",
                    "description": "Mitigate an overvoltage.",
                    "parameters": {"type": "object", "properties": {}},
                },
            }
        ],
        provider=provider,
        api_key=FAKE_KEY if provider != PROVIDER_OLLAMA else "",
    )


def _stub_tools(worker: AIAssistantWorker) -> list[str]:
    """Replace _run_tool with a recorder so no real tool ever executes.

    Accepts tool_call_id because the loop now pins each result to the id the
    provider returned - part of what these tests cover.
    """
    executed: list[str] = []

    def _fake_run_tool(name, args, tool_call_id=""):
        executed.append(name)
        return {"ok": True}

    worker._run_tool = _fake_run_tool
    return executed


def _script(
    worker: AIAssistantWorker, outcomes: list[tuple[str, list[dict]]]
) -> list[tuple[list[dict], bool]]:
    """Replace _dispatch_round with a script of (text, calls) outcomes.

    Records every (messages, tools_offered) dispatch so tests can assert on
    dispatch count and nudge placement.
    """
    dispatched: list[tuple[list[dict], bool]] = []

    def _fake_dispatch(messages, tools_offered):
        dispatched.append(([dict(m) for m in messages], tools_offered))
        return outcomes.pop(0)

    worker._dispatch_round = _fake_dispatch
    return dispatched


def _run(worker: AIAssistantWorker) -> tuple[list[tuple[str, list]], list[str]]:
    """run() synchronously; return ((answer, messages) list, error list)."""
    completed: list[tuple[str, list]] = []
    errors: list[str] = []
    worker.turn_completed.connect(lambda ans, msgs: completed.append((ans, list(msgs))))
    worker.error.connect(errors.append)
    worker.run()
    return completed, errors


def test_ollama_round_two_prose_is_a_guard_noop():
    """Ollama's normal round 2: exactly two dispatches, no nudge, no error."""
    QApplication.instance() or QApplication([])
    worker = _worker(provider=PROVIDER_OLLAMA)
    executed = _stub_tools(worker)
    dispatched = _script(worker, [ROUND1_REPLY, ROUND2_PROSE])
    completed, errors = _run(worker)

    assert errors == []
    assert [ans for ans, _ in completed] == [ROUND2_PROSE[0]]
    assert len(dispatched) == 2, "the guard must not fire a third round"
    # Round 2 went out with the tools withdrawn and no nudge anywhere in it.
    messages_r2, tools_offered_r2 = dispatched[1]
    assert tools_offered_r2 is False
    assert all(ROUND2_NUDGE not in (m.get("content") or "") for m in messages_r2)
    # Only the round-1 tool ever executed (guard blocks stray round-2 calls).
    assert executed == ["mitigate_overvoltage"]


def test_tool_shaped_round_two_retries_once_with_nudge():
    """A tool-call-shaped round 2 gets one nudged retry, then the prose wins.

    Runs on the single-round (Ollama) policy because that is what still routes
    a tool-shaped round into the guard: with Groq's multi-round policy the tools
    are not withdrawn, so the model simply gets to call the tool again. The
    guard itself is provider-agnostic and this still covers it.
    """
    QApplication.instance() or QApplication([])
    worker = _worker(provider=PROVIDER_OLLAMA)
    executed = _stub_tools(worker)
    dispatched = _script(
        worker,
        [
            ROUND1_REPLY,
            ("", [STRAY_CALL]),  # round 2: model ignored the withdrawn tools
            ("Recovered prose: overvoltage fixed.", []),
        ],
    )
    completed, errors = _run(worker)

    assert errors == []
    assert [ans for ans, _ in completed] == ["Recovered prose: overvoltage fixed."]
    assert len(dispatched) == 3, "exactly one retry beyond the two normal rounds"
    assert dispatched[1][1] is False and dispatched[2][1] is False
    nudge_turns = [
        m
        for m in dispatched[2][0]
        if m.get("role") == "system" and (m.get("content") or "") == ROUND2_NUDGE
    ]
    assert len(nudge_turns) == 1, "the retry must append ROUND2_NUDGE exactly once"
    # The nudge exists only in the retry request, never in the conversation.
    assert all(ROUND2_NUDGE not in (m.get("content") or "") for m in completed[0][1])
    # Stray round-2 calls must never execute - one tool-bearing round, 5g.
    assert executed == ["mitigate_overvoltage"]


def test_still_no_text_after_nudge_raises_provider_agnostic_error():
    """Two tool-shaped rounds in a row: a loud error, no empty answer, no key.

    Single-round (Ollama) policy for the same reason as the test above, with the
    fake key attached directly so the key-safety assertion still means something
    on a provider that does not use an API key.
    """
    QApplication.instance() or QApplication([])
    worker = _worker(provider=PROVIDER_OLLAMA)
    worker._api_key = FAKE_KEY
    _stub_tools(worker)
    dispatched = _script(
        worker,
        [
            ROUND1_REPLY,
            ("", [STRAY_CALL]),  # round 2: tool-shaped
            ("", []),            # nudged retry: still nothing
        ],
    )
    completed, errors = _run(worker)

    assert completed == [], "a failed round 2 must not emit turn_completed"
    assert errors == [ROUND2_NO_ANSWER_ERROR]
    assert FAKE_KEY not in errors[0], "the provider key must never be in an error"
    assert len(dispatched) == 3, "exactly one retry, then the error"


def test_empty_round_two_without_calls_takes_the_same_guard_path():
    """Empty round-2 content (no tool calls at all) is retried, not appended."""
    QApplication.instance() or QApplication([])
    worker = _worker(provider=PROVIDER_OLLAMA)
    _stub_tools(worker)
    dispatched = _script(
        worker,
        [
            ROUND1_REPLY,
            ("   ", []),  # empty-ish: the silent-empty trap
            ("Recovered after nudge.", []),
        ],
    )
    completed, errors = _run(worker)

    assert errors == []
    assert [ans for ans, _ in completed] == ["Recovered after nudge."]
    assert len(dispatched) == 3
    assert dispatched[1][1] is False


# --- chitchat gate at the worker level ----------------------------------------
# _grounding_call() is the ONLY place that turns a user message into the app's
# forced tool call, so these three pin its three branches with a circuit
# "loaded".  The one that matters most is the second: a greeting carrying a real
# question must still ground, or the token saving has become a silent 5g
# regression.

GREETING = "hi"
GREETING_PROSE = ("Hello! How can I help with your circuit today?", [])
VIOLATION_QUESTION = "hi, are there voltage violations"
QUESTION_ROUND1 = ("Let me check the feeder.", [])
QUESTION_ROUND2 = ("3 buses are outside the +-5% band (611, 634, rg60).", [])
DEFINITIONAL = "explain what a voltage violation is in general"
DEFINITIONAL_PROSE = (
    "A voltage violation is a bus voltage outside the permitted band.",
    [],
)


def test_pure_greeting_does_not_force_a_grounding_call():
    """Bare "hi", circuit loaded: no forced call, tools still offered in round 1.

    This is the ~4K-token saving.  Exactly one round: the model's own greeting
    reply becomes the answer, and nothing is executed.  The tools_offered=True
    assertion is what keeps this from being misread as the tools disappearing -
    only the app's forced call is removed.
    """
    QApplication.instance() or QApplication([])
    worker = _worker(
        prompt=GREETING, session=_SessionStub()
    )
    executed = _stub_tools(worker)
    dispatched = _script(worker, [GREETING_PROSE])
    completed, errors = _run(worker)

    assert errors == []
    assert [ans for ans, _ in completed] == [GREETING_PROSE[0]]
    assert executed == [], "no tool may execute for a pure greeting"
    assert len(dispatched) == 1, "skipping grounding must end the turn in round 1"
    assert dispatched[0][1] is True, "round 1 must still offer the tools"


def test_greeting_with_a_real_question_still_forces_the_grounding_call():
    """THE adversarial case: "hi, are there voltage violations" still grounds.

    is_chitchat_only is whole-message, not substring, so the question part
    disarms the skip.  Grounding runs (the read-only find_buses), withdraws the
    tools (single-round policy), and the turn answers from the returned data.
    """
    QApplication.instance() or QApplication([])
    worker = _worker(prompt=VIOLATION_QUESTION, session=_SessionStub())
    executed = _stub_tools(worker)
    dispatched = _script(worker, [QUESTION_ROUND1, QUESTION_ROUND2])
    completed, errors = _run(worker)

    assert errors == []
    assert [ans for ans, _ in completed] == [QUESTION_ROUND2[0]]
    assert executed == ["find_buses"], "the question must still ground"
    assert len(dispatched) == 2, "ground then answer"
    assert dispatched[0][1] is True, "round 1 offered the tools"
    assert dispatched[1][1] is False, "the answering round has no tools (5g)"


def test_definitional_question_still_skips_grounding_with_a_loaded_circuit():
    """Branch 2 is untouched: a definition request never forces a tool call."""
    QApplication.instance() or QApplication([])
    worker = _worker(prompt=DEFINITIONAL, session=_SessionStub())
    executed = _stub_tools(worker)
    dispatched = _script(worker, [DEFINITIONAL_PROSE])
    completed, errors = _run(worker)

    assert errors == []
    assert [ans for ans, _ in completed] == [DEFINITIONAL_PROSE[0]]
    assert executed == []
    assert len(dispatched) == 1
    assert dispatched[0][1] is True


def test_grounded_turn_is_unaffected_when_nothing_skips():
    """Control: with a circuit loaded, an ordinary data question still grounds.

    Guards against the chitchat gate having been wired in front of the
    definitional check in a way that swallows real questions.
    """
    QApplication.instance() or QApplication([])
    worker = _worker(
        prompt="what are the voltage violations", session=_SessionStub()
    )
    executed = _stub_tools(worker)
    _script(worker, [QUESTION_ROUND1, QUESTION_ROUND2])
    completed, errors = _run(worker)

    assert errors == []
    assert len(completed) == 1
    assert executed == ["find_buses"]