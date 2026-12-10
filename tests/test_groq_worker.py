"""Offscreen tests for the Groq-only worker: shared loop, no forced tool call.

Background (docs/PROGRESS.md).  AIAssistantWorker._grounding_call() is 5g's
anti-under-calling countermeasure: with a circuit loaded, if round 1 returns
prose the app injects a grounding read (find_buses) ITSELF.  That is what
produced the "how is the weather there" bug - a tool call the model never
made, and an apology for it, because the call was made in code, not by the
model.  Since S09 the forced call is a READ: the in-app surface has no
load/solve tools to force.

app/groq_worker.py removes exactly that one thing for Groq and nothing else;
Ollama and Gemini keep the countermeasure because under-calling was measured on
local models, while Groq's documented failure is the OPPOSITE (a bare "hi"
made the model call mitigate_overvoltage first, on its own - see the
TOOL_LOOP_POLICY comment in app/ai_dock.py).

What these pin:
1. Groq + loaded circuit + a non-chitchat prompt: NO forced call, one round,
   the model's prose is the answer, and round 1 still OFFERS the tools (so a
   model-initiated call would be unaffected),
2. Ollama, the SAME prompt and session: the forced call still happens - the
   countermeasure the local model needs is untouched,
3. the dock builds GroqAssistantWorker for the Groq provider and the plain
   AIAssistantWorker for Ollama, so the split actually ships - a correct
   subclass the dock never picks would be dead code.

run() is called synchronously and _dispatch_round is scripted (same idiom as
tests/test_groq_multi_round.py), so nothing reaches a provider or a real API
key; the dock tests stub QThread.start so no thread or HTTP request exists.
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

import app.ai_dock as ai_dock  # noqa: E402
from app.ai_dock import (  # noqa: E402
    PROVIDER_GROQ,
    PROVIDER_OLLAMA,
    AIDock,
    AIAssistantWorker,
)
from app.groq_worker import GroqAssistantWorker  # noqa: E402
from core.session import CircuitSession  # noqa: E402
from tools.ollama_utils import DEFAULT_MODEL  # noqa: E402

FAKE_GROQ = "groq-key-not-a-credential"
# A prompt that is NOT chitchat and NOT definitional: is_chitchat_only() returns
# False for it (live repro in docs/PROGRESS.md), so the base class would force
# a grounding read (find_buses).  It is the reported bug verbatim.
WEATHER_PROMPT = "how is the weather there"
WEATHER_PROSE = ("It is sunny and mild today.", [])
# What Ollama does with the same prompt instead: ground, then answer.
GROUNDED_REPLY = ("The weather here is sunny; meanwhile 3 buses are overvoltage.", [])


class _SessionStub:
    """A session that reports a loaded circuit - just enough for the grounding gate.

    Same double idiom as tests/test_ai_dock_round2_guard.py: only is_loaded
    and dss_path are read (build_session_context_message() deliberately does
    not read is_solved - see its docstring on prompt-cache stability), and no
    real .dss exists because _run_tool is always stubbed.
    """

    is_loaded = True
    is_solved = True
    dss_path = "circuits/13Bus/IEEE13Bus_combined.dss"


def _worker(cls, provider: str) -> AIAssistantWorker:
    return cls(
        session=_SessionStub(),
        messages=[{"role": "user", "content": WEATHER_PROMPT}],
        tools_schema=[
            {
                "type": "function",
                "function": {
                    "name": "find_buses",
                    "description": "Find buses.",
                    "parameters": {"type": "object", "properties": {}},
                },
            }
        ],
        provider=provider,
        api_key=FAKE_GROQ if provider != PROVIDER_OLLAMA else "",
    )


def _stub_tools(worker: AIAssistantWorker) -> list[str]:
    """Replace _run_tool with a recorder so no real tool ever executes."""
    executed: list[str] = []

    def _fake_run_tool(name, args, tool_call_id=""):
        executed.append(name)
        return {"ok": True}

    worker._run_tool = _fake_run_tool
    return executed


def _script(
    worker: AIAssistantWorker, outcomes: list[tuple[str, list[dict]]]
) -> list[tuple[list[dict], bool]]:
    """Replace _dispatch_round with a script of (text, calls) outcomes."""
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


def test_groq_never_forces_a_tool_call_for_a_loaded_circuit():
    """The bug, fixed: weather prompt + loaded circuit -> zero forced calls.

    One round only: the model's own prose is the answer.  tools_offered=True is
    the assertion that keeps this narrow - only the app's forced call is gone;
    the full tool list still ships in round 1.
    """
    QApplication.instance() or QApplication([])
    worker = _worker(GroqAssistantWorker, PROVIDER_GROQ)
    executed = _stub_tools(worker)
    dispatched = _script(worker, [WEATHER_PROSE])
    completed, errors = _run(worker)

    assert errors == []
    assert [a for a, _ in completed] == [WEATHER_PROSE[0]]
    assert executed == [], "Groq must never have a tool call forced for it"
    assert len(dispatched) == 1, "no grounding round: prose ends the turn"
    assert dispatched[0][1] is True, "round 1 must still offer the tools"


def test_ollama_still_forces_the_grounding_call_for_the_same_prompt():
    """The countermeasure Groq dropped stays for Ollama, byte-for-byte.

    Same prompt, same loaded session, base class: the app grounds in code,
    withdraws the tools (5g single-round policy), and the answer follows.
    """
    QApplication.instance() or QApplication([])
    worker = _worker(AIAssistantWorker, PROVIDER_OLLAMA)
    executed = _stub_tools(worker)
    dispatched = _script(worker, [WEATHER_PROSE, GROUNDED_REPLY])
    completed, errors = _run(worker)

    assert errors == []
    assert [a for a, _ in completed] == [GROUNDED_REPLY[0]]
    assert executed == ["find_buses"], "Ollama must still ground"
    assert len(dispatched) == 2, "ground then answer"
    assert dispatched[0][1] is True, "round 1 offered the tools"
    assert dispatched[1][1] is False, "the answering round has no tools (5g)"


def _make_dock(monkeypatch) -> AIDock:
    """A dock whose send path can run offline end to end.

    Ollama is off by default since Part B, so the tests that exercise the Ollama
    worker have to lift that guard as well as select the provider. Patching it
    here rather than per-test keeps the "these are the retained-but-disabled
    Ollama paths" intent in one place.
    """
    monkeypatch.setattr(ai_dock, "PROVIDER_NOT_ENABLED_TEXT", {}, raising=True)
    monkeypatch.setattr(ai_dock, "list_ollama_models", lambda *a, **k: [DEFAULT_MODEL])
    monkeypatch.setattr(ai_dock, "check_ollama", lambda *a, **k: (True, ""))
    # Selecting the class must not start a real thread (which would reach a
    # provider).  GroqAssistantWorker inherits start from AIAssistantWorker, so
    # this one patch covers both classes; monkeypatch restores the original
    # method_descriptor afterwards.
    monkeypatch.setattr(ai_dock.AIAssistantWorker, "start", lambda self: None)
    return AIDock(CircuitSession())


def test_dock_builds_the_groq_worker_for_the_groq_provider(monkeypatch):
    """The subclass is what actually ships for Groq - not just dead code."""
    app = QApplication.instance() or QApplication([])
    dock = _make_dock(monkeypatch)
    try:
        dock.set_cloud_keys("", FAKE_GROQ)
        dock._provider_combo.setCurrentText(PROVIDER_GROQ)
        dock._prompt_input.setText(WEATHER_PROMPT)
        dock._on_send_clicked()

        assert dock._worker is not None, "send must have created the worker"
        assert isinstance(dock._worker, GroqAssistantWorker)
        assert dock._worker._provider == PROVIDER_GROQ
    finally:
        dock.deleteLater()
        app.processEvents()


def test_dock_keeps_the_plain_worker_for_ollama(monkeypatch):
    """Ollama keeps the base class with the forced-call countermeasure intact."""
    app = QApplication.instance() or QApplication([])
    dock = _make_dock(monkeypatch)
    try:
        dock._provider_combo.setCurrentText(PROVIDER_OLLAMA)
        dock._prompt_input.setText(WEATHER_PROMPT)
        dock._on_send_clicked()

        assert dock._worker is not None, "send must have created the worker"
        assert type(dock._worker) is AIAssistantWorker, (
            "Ollama must NOT run the Groq subclass - it needs the forced call"
        )
    finally:
        dock.deleteLater()
        app.processEvents()


