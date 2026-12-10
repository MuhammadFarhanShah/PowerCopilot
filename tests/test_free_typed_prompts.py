"""Opt-in LIVE tests for free-typed / ambiguous prompts (5g).

READ THIS BEFORE TRUSTING A GREEN SUITE
=======================================
These tests are SKIPPED unless POWERCP_LIVE_OLLAMA=1 is set. A normal
`pytest` run does NOT execute them. "71 passed" therefore does NOT mean the
AI dock was verified end-to-end - see docs/PROGRESS.md, which records the
free-typed-query bug this file guards against: the CI suite was green while
real user input produced a generic textbook answer with no tool call, because
every existing test and benchmark used a fully-specified prompt naming the
circuit explicitly.

Run them with:
    $env:POWERCP_LIVE_OLLAMA=1
    .venv\\Scripts\\pytest.exe tests\\test_free_typed_prompts.py -v

Each test costs a real LLM round trip (~30-90 s on this machine) and needs
Ollama running with the default model downloaded. They assert the model's
*behaviour*, not just the request payload.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from app.ai_dock import AIAssistantWorker  # noqa: E402
from core.session import CircuitSession  # noqa: E402
from tools.ollama_utils import (  # noqa: E402
    DEFAULT_MODEL,
    DEFAULT_OLLAMA_URL,
    check_ollama,
    get_ollama_tools_for_session,
)

pytestmark = pytest.mark.skipif(
    os.environ.get("POWERCP_LIVE_OLLAMA") != "1",
    reason="Live Ollama test: set POWERCP_LIVE_OLLAMA=1 to run (see module docstring).",
)

CIRCUIT_NAME = "13Bus/IEEE13Nodeckt.dss"


@pytest.fixture(scope="module")
def live_session():
    """A session with the 13-bus feeder LOADED, so deterministic grounding applies."""
    ok, err = check_ollama(DEFAULT_OLLAMA_URL, DEFAULT_MODEL)
    if not ok:
        pytest.skip(f"Ollama unavailable: {err}")
    QApplication.instance() or QApplication([])
    session = CircuitSession()
    session.load_path(PROJECT_ROOT / "circuits" / CIRCUIT_NAME, solve=False)
    return session


def _run_turn(live_session, history):
    """Drive the REAL AIAssistantWorker and return (tool names, final answer).

    This deliberately does not re-implement the orchestration: the whole point is
    to exercise app/ai_dock.py's 5g loop (one tool-bearing round, then prose).
    """
    worker = AIAssistantWorker(
        session=live_session,
        messages=list(history),
        tools_schema=get_ollama_tools_for_session(live_session),
        model=DEFAULT_MODEL,
        model_options={"num_ctx": 8192, "num_predict": 512},
    )
    called: list[str] = []
    answers: list[str] = []
    worker.tool_executed.connect(lambda name, args, res, ok: called.append(name))
    worker.turn_completed.connect(lambda answer, msgs: answers.append(answer))
    worker.run()  # synchronous: run() is a plain method on QThread
    return called, (answers[0] if answers else "")


def test_free_typed_violation_question_calls_a_tool(live_session):
    """REGRESSION for the reported bug.

    Exact conversation from manual GUI testing: "hi" -> greeting -> "what are
    the voltage violations". Before 5g the model produced a generic definition
    with no tool call. Now the app grounds the turn itself and the answer must
    carry the real circuit's finding.
    """
    history = [
        {"role": "user", "content": "hi"},
        {"role": "assistant", "content": "Hello! How can I assist you today?"},
        {"role": "user", "content": "what are the voltage violations"},
    ]
    called, content = _run_turn(live_session, history)
    assert called, (
        "no tool was called and no grounding happened - the free-typed question "
        f"regressed to a generic answer. Got: {content[:200]!r}"
    )
    assert content.strip(), "an answer must be produced"
    assert "rg60" in content, f"expected the real rg60 finding, got: {content[:300]!r}"


def test_definitional_question_does_not_call_a_tool(live_session):
    """A clearly definitional question must NOT trigger a tool call.

    The grounding rule must not make the assistant over-eager: explaining what a
    voltage violation *means* is a legitimate no-tool answer.
    """
    called, content = _run_turn(
        live_session,
        [{"role": "user", "content": "explain what a voltage violation is in general"}],
    )
    assert not called, f"definitional question should not call tools, called {called}"
    assert content.strip(), "expected a written explanation"


def test_bare_vague_problem_check_calls_a_tool(live_session):
    """A bare 'check for problems' with no named circuit should ground itself."""
    called, content = _run_turn(live_session, [{"role": "user", "content": "check for problems"}])
    assert called, (
        f"a bare problem-check should call a tool, got none. Content: {content[:200]!r}"
    )
    assert content.strip(), "an answer must be produced"
