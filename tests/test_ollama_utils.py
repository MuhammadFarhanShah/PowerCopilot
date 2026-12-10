"""Unit tests for the shared Ollama helpers in tools/ollama_utils.py.

Pins the tool-call parsing layers - in particular the raw_decode() fallback that
qwen2.5-coder:7b needs when it emits bare JSON instead of <tool_call> tags - and
the pinned sampling parameters of the shared /api/chat payload builder.
See docs/investigations/2026-09-25_tool_call_parsing.md.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import pytest

from tools import ollama_utils
from tools.ollama_utils import (
    DEFAULT_MODEL,
    DEFAULT_SEED,
    DEFAULT_TEMPERATURE,
    build_chat_payload,
    build_session_context_message,
    check_ollama,
    extract_tool_calls,
    is_chitchat_only,
    is_definitional_question,
    launch_ollama,
    list_ollama_models,
    plan_grounding_call,
    wait_for_ollama,
)
from core.session import CircuitSession

# Raw content shapes recorded verbatim in the investigation document.
COMPACT_CONTENT = (
    '{"name": "load_circuit", "arguments": {"circuit_name": "13Bus/IEEE13Nodeckt.dss"}}\n'
    '{"name": "solve_powerflow", "arguments": {}}\n'
    '{"name": "get_all_bus_voltages", "arguments": {"max_buses": 50}}\n'
)

PRETTY_CONTENT = """{
  "name": "load_circuit",
  "arguments": {
    "circuit_name": "13Bus/IEEE13Nodeckt.dss"
  }
}

{
  "name": "solve_powerflow",
  "arguments": {}
}

{
  "name": "get_all_bus_voltages",
  "arguments": {
    "max_buses": 50
  }
}
"""

# Trial S-1: streaming cut the third object off mid-flight.
TRUNCATED_CONTENT = (
    '{"name": "load_circuit", "arguments": {"circuit_name": "13Bus/IEEE13Nodeckt.dss"}}\n'
    '{"name": "solve_powerflow", "arguments": {}}\n'
    '{"name": "get_all_bus_voltages", "arguments": {'
)

EXPECTED_NAMES = ["load_circuit", "solve_powerflow", "get_all_bus_voltages"]


def test_extract_tool_calls_compact_multi_object():
    """Three newline-delimited compact objects - the shape seen in 9 of 10 trials."""
    calls = extract_tool_calls({"role": "assistant", "content": COMPACT_CONTENT})
    assert [c["name"] for c in calls] == EXPECTED_NAMES
    assert calls[2]["arguments"] == {"max_buses": 50}


def test_extract_tool_calls_pretty_printed_multi_object():
    """Pretty-printed objects (trial NS-2): only the raw_decode() fallback reads these."""
    calls = extract_tool_calls({"role": "assistant", "content": PRETTY_CONTENT})
    assert [c["name"] for c in calls] == EXPECTED_NAMES
    assert calls[0]["arguments"] == {"circuit_name": "13Bus/IEEE13Nodeckt.dss"}


def test_extract_tool_calls_truncated_tail_is_skipped():
    """An incomplete trailing object yields the complete calls only, not an exception."""
    calls = extract_tool_calls({"role": "assistant", "content": TRUNCATED_CONTENT})
    assert [c["name"] for c in calls] == EXPECTED_NAMES[:2]


def test_extract_tool_calls_native_tool_calls_still_preferred():
    """Layer 1 is unchanged: native tool_calls win over the content fallback."""
    calls = extract_tool_calls({
        "role": "assistant",
        "content": COMPACT_CONTENT,
        "tool_calls": [{"function": {"name": "solve_powerflow", "arguments": {"a": 1}}}],
    })
    assert calls == [{"name": "solve_powerflow", "arguments": {"a": 1}}]


def test_extract_tool_calls_tagged_xml_still_parsed():
    """Layer 2 is unchanged: <tool_call> wrapped objects are parsed."""
    content = '<tool_call>\n{"name": "solve_powerflow", "arguments": {}}\n</tool_call>'
    calls = extract_tool_calls({"role": "assistant", "content": content})
    assert calls == [{"name": "solve_powerflow", "arguments": {}}]


def test_extract_tool_calls_no_calls():
    """Plain prose and empty content produce no calls."""
    assert extract_tool_calls({"role": "assistant", "content": ""}) == []
    assert extract_tool_calls({"role": "assistant", "content": "No tool needed."}) == []


def test_build_chat_payload_pins_temperature_and_seed():
    """The shared builder always sends the pinned sampling options."""
    messages = [{"role": "user", "content": "hi"}]
    payload = build_chat_payload(messages=messages, tools=[], model="qwen2.5-coder:7b")
    assert payload["model"] == "qwen2.5-coder:7b"
    assert payload["messages"] == messages
    assert payload["tools"] == []
    assert payload["stream"] is True
    assert payload["options"] == {"temperature": DEFAULT_TEMPERATURE, "seed": DEFAULT_SEED}
    assert DEFAULT_TEMPERATURE == 0.0
    assert DEFAULT_SEED == 42


def test_build_chat_payload_overrides_are_honoured():
    """Callers may override stream/temperature/seed explicitly."""


class _FakeTagsResponse:
    """Minimal stand-in for httpx.Response from GET /api/tags."""

    def __init__(self, payload):
        self._payload = payload

    def raise_for_status(self):
        return None

    def json(self):
        return self._payload


def test_list_ollama_models_returns_detected_names(monkeypatch):
    """list_ollama_models() reads the same /api/tags payload check_ollama() uses."""
    monkeypatch.setattr(
        ollama_utils.httpx,
        "get",
        lambda url, timeout=None: _FakeTagsResponse(
            {"models": [{"name": "llama3.2:latest"}, {"name": DEFAULT_MODEL}]}
        ),
    )
    assert list_ollama_models() == ["llama3.2:latest", DEFAULT_MODEL]
    # check_ollama() shares this single request and still matches from it.
    assert check_ollama() == (True, "")


def test_list_ollama_models_returns_empty_when_ollama_unreachable(monkeypatch):
    """Unreachable Ollama: [] for the caller, but check_ollama keeps its message."""
    def _unreachable(url, timeout=None):
        raise ollama_utils.httpx.ConnectError("connection refused")

    monkeypatch.setattr(ollama_utils.httpx, "get", _unreachable)
    assert list_ollama_models() == []
    ok, err = check_ollama()
    assert ok is False
    assert "not running or unreachable" in err

    payload = build_chat_payload(
        messages=[], tools=[], stream=False, temperature=0.7, seed=7
    )
    assert payload["stream"] is False
    assert payload["options"] == {"temperature": 0.7, "seed": 7}


# --- Auto-launch (GUI-only, never actually spawns anything in tests) -----------
# These pin the contract app/ai_dock.py depends on. No test here starts a real
# process: find_ollama_executable is stubbed to a fake path and subprocess.Popen
# is monkeypatched, so the suite stays hermetic.


def test_launch_ollama_is_a_noop_when_already_running(monkeypatch):
    """Ollama already answering: return True and never spawn (the common case)."""
    monkeypatch.setattr(
        ollama_utils.httpx,
        "get",
        lambda url, timeout=None: _FakeTagsResponse(
            {"models": [{"name": DEFAULT_MODEL}]}
        ),
    )

    def _boom(*a, **k):
        raise AssertionError("must not spawn when Ollama is already up")

    monkeypatch.setattr(ollama_utils.subprocess, "Popen", _boom)
    assert launch_ollama() is True


def test_launch_ollama_spawns_when_unreachable(monkeypatch):
    """Unreachable Ollama: spawn the executable and report success."""
    def _unreachable(url, timeout=None):
        raise ollama_utils.httpx.ConnectError("connection refused")

    monkeypatch.setattr(ollama_utils.httpx, "get", _unreachable)
    fake_exe = Path("C:/fake/ollama app.exe")
    monkeypatch.setattr(ollama_utils, "find_ollama_executable", lambda: fake_exe)

    calls = []
    monkeypatch.setattr(ollama_utils.subprocess, "Popen", lambda *a, **k: calls.append((a, k)))

    assert launch_ollama() is True
    assert len(calls) == 1
    args, kwargs = calls[0]
    # Path() normalizes separators, so compare against the same Path, not a literal.
    assert args[0] == [str(fake_exe)]
    # No console window in the frozen (console=False) build.
    if os.name == "nt":
        assert kwargs["creationflags"] == (
            ollama_utils._CREATE_NO_WINDOW | ollama_utils._DETACHED_PROCESS
        )
    else:
        assert kwargs["start_new_session"] is True


def test_launch_ollama_returns_false_when_not_installed(monkeypatch):
    """No executable anywhere: report failure so the caller can tell the user."""
    def _unreachable(url, timeout=None):
        raise ollama_utils.httpx.ConnectError("connection refused")

    monkeypatch.setattr(ollama_utils.httpx, "get", _unreachable)
    monkeypatch.setattr(ollama_utils, "find_ollama_executable", lambda: None)

    def _boom(*a, **k):
        raise AssertionError("must not spawn when Ollama is not installed")

    monkeypatch.setattr(ollama_utils.subprocess, "Popen", _boom)
    assert launch_ollama() is False


def test_launch_ollama_never_raises_when_spawn_fails(monkeypatch):
    """A spawn error (permissions, race with uninstall) is reported, not raised."""
    def _unreachable(url, timeout=None):
        raise ollama_utils.httpx.ConnectError("connection refused")

    monkeypatch.setattr(ollama_utils.httpx, "get", _unreachable)
    monkeypatch.setattr(
        ollama_utils, "find_ollama_executable", lambda: Path("C:/fake/ollama app.exe")
    )

    def _raises(*a, **k):
        raise OSError("access denied")

    monkeypatch.setattr(ollama_utils.subprocess, "Popen", _raises)
    assert launch_ollama() is False


def test_wait_for_ollama_returns_true_once_reachable(monkeypatch):
    """Poll loop succeeds as soon as /api/tags answers, without a real sleep."""
    monkeypatch.setattr(ollama_utils, "OLLAMA_POLL_INTERVAL", 0)
    attempts = {"n": 0}

    def _eventually_up(url, timeout=None):
        attempts["n"] += 1
        if attempts["n"] < 3:
            raise ollama_utils.httpx.ConnectError("connection refused")
        return _FakeTagsResponse({"models": [{"name": DEFAULT_MODEL}]})

    monkeypatch.setattr(ollama_utils.httpx, "get", _eventually_up)
    assert wait_for_ollama(timeout=5.0) is True
    assert attempts["n"] == 3


def test_wait_for_ollama_times_out_cleanly(monkeypatch):
    """Never raises on timeout; returns False so the caller can report the error."""
    monkeypatch.setattr(ollama_utils, "OLLAMA_POLL_INTERVAL", 0)

    def _unreachable(url, timeout=None):
        raise ollama_utils.httpx.ConnectError("connection refused")

    monkeypatch.setattr(ollama_utils.httpx, "get", _unreachable)
    assert wait_for_ollama(timeout=0.0) is False


def test_find_ollama_executable_prefers_tray_app(tmp_path, monkeypatch):
    """The tray app wins over the CLI, and a missing install returns None."""
    base = tmp_path / "Programs" / "Ollama"
    base.mkdir(parents=True)
    (base / "ollama.exe").write_text("cli", encoding="utf-8")
    (base / "ollama app.exe").write_text("tray", encoding="utf-8")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setattr(ollama_utils.shutil, "which", lambda name: None)

    assert ollama_utils.find_ollama_executable() == base / "ollama app.exe"

    # With no install at all, and nothing on PATH, the caller gets None.
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "empty"))
    monkeypatch.setattr(ollama_utils.shutil, "which", lambda name: None)
    assert ollama_utils.find_ollama_executable() is None



# --- 5g deterministic orchestration --------------------------------------------
# These pin the decision logic that replaced the LLM's own "should I call a tool"
# judgement. The marker list is the documented heuristic of 5g, and the
# regression case below ("what are the voltage violations" must NOT be treated as
# definitional) is pinned because an earlier draft got that wrong.

@pytest.mark.parametrize("text", [
    "explain what a voltage violation is in general",
    "what does an overvoltage mean?",
    "define voltage drop",
    "difference between undervoltage and overvoltage",
])
def test_definitional_questions_are_detected(text):
    assert is_definitional_question(text) is True


@pytest.mark.parametrize("text", [
    # The exact free-typed case from manual GUI testing - must ground, not define.
    "what are the voltage violations",
    "what is the voltage at bus 611",
    "check for problems",
    "any problems with the circuit?",
    "hi",
])
def test_data_questions_are_not_definitional(text):
    assert is_definitional_question(text) is False


def test_grounding_call_is_none_without_a_loaded_circuit():
    """Nothing to ground with: we never invent a circuit path."""
    assert plan_grounding_call(CircuitSession()) is None


def test_grounding_call_reads_buses_when_loaded(tmp_path):
    """With a circuit loaded, ground with a READ, never a solve.

    S09 retired the load/solve tools from the in-app surface, so the
    forced grounding call ranks buses (find_buses, read-only) instead
    of re-solving the circuit.
    """
    dss = _write_temp_circuit(tmp_path, "GroundingFeeder.dss")
    session = CircuitSession()
    session.load_path(dss, solve=False)

    name, args = plan_grounding_call(session)
    assert name == "find_buses"
    assert args == {}, "no arguments: every bus, ranked by deviation"



# --- chitchat gate: skip the forced grounding call for pure greetings ----------
# The whole point of this block is the ADVERSARIAL side.  Skipping a genuine
# greeting saves ~4K tokens of forced load_solve_getvoltages per "hi"; skipping
# a message that carries a real question alongside a greeting silently
# reproduces the 5g bug with nothing visibly wrong.  So every positive case is
# matched on the WHOLE message and every negative case proves a greeting is not
# enough to disarm the gate.

@pytest.mark.parametrize("text", [
    "hi",
    "hello",
    "hey",
    "howdy",
    "hi there",
    "hey there",
    "hello there",
    "good morning",
    "good afternoon",
    "good evening",
    "thanks",
    "thank you",
    "thx",
    "bye",
    "bye bye",
    "goodbye",
    "see you",
    "see you later",
    "later",
    "ok",
    "okay",
])
def test_pure_greetings_are_chitchat_only(text):
    """A bare greeting, thanks, or sign-off has nothing to ground."""
    assert is_chitchat_only(text) is True


@pytest.mark.parametrize("text", [
    # THE regression case: contains "hi" but must still ground.
    "hi, are there violations",
    "hi. what is the voltage at bus 611",
    "hey can you check the circuit",
    "hello, what's the status",
    "thanks, now check for violations",
    "ok, run the power flow",
    "okay so what are the voltage violations",
    "bye - wait, are there problems first",
    "good morning, explain the tap positions",
])
def test_greeting_plus_real_content_is_not_chitchat(text):
    """A greeting glued to real content must NOT skip the grounding call.

    This is the case that would make the whole feature a regression: a
    substring test would match "hi" in all of the above and never ground.
    """
    assert is_chitchat_only(text) is False


@pytest.mark.parametrize("text", [
    # Short, conversational, but not a greeting - the default is always ground.
    "yes",
    "no",
    "sure",
    "hmm",
    "why",
    "please",
    "help",
    # Ordinary data questions.
    "what are the voltage violations",
    "what is the voltage at bus 611",
    "check for problems",
    "fix the overvoltage and then tell me results",
])
def test_non_greetings_are_not_chitchat(text):
    """Answers and requests are not greetings: only the approved list skips."""
    assert is_chitchat_only(text) is False


@pytest.mark.parametrize("variant", [
    "hi",
    "HI",
    "Hi",
    "  hi  ",
    "hi!",
    "hi?",
    "hi.",
    "hi,",
    "(hi)",
    "hi!!!",
])
def test_greeting_normalization_variants_all_match(variant):
    """Case, whitespace, and punctuation are normalized away - meaning is not."""
    assert is_chitchat_only(variant) is True


@pytest.mark.parametrize("text", ["", "   ", "!!!", " . ", "\t\n"])
def test_empty_or_punctuation_only_is_never_chitchat(text):
    """Normalizing to "" must never count as chitchat - the bias is to ground."""
    assert is_chitchat_only(text) is False


def test_chitchat_normalization_is_a_fixed_point():
    """Every entry normalizes to itself, so an entry can never be un-matchable."""
    from tools.ollama_utils import _CHITCHAT_ONLY, _normalize_chitchat
    assert _CHITCHAT_ONLY, "the list must never become empty"
    for entry in _CHITCHAT_ONLY:
        assert _normalize_chitchat(entry) == entry, entry
        assert is_chitchat_only(entry) is True


def test_chitchat_and_definitional_lists_are_disjoint():
    """No chitchat entry may also read as a definitional question.

    Pins the ordering assumption in _grounding_call: is_chitchat_only runs
    first.  Today the two never both fire - if a future entry added here did
    contain a definitional marker, this fails before it can change behaviour.
    """
    from tools.ollama_utils import _CHITCHAT_ONLY
    for entry in _CHITCHAT_ONLY:
        assert is_definitional_question(entry) is False, entry



# --- 5g: live session-state grounding -----------------------------------------
# These pin the *mechanism* (state is injected, read from the session, with no
# hardcoded circuit list). They cannot catch the model-behaviour bug itself -
# that is what tests/test_free_typed_prompts.py (opt-in, live) is for.

_MINIMAL_DSS = """
New Circuit.SyntheticFeeder
Vsource.source bus1=1 kV=12.96 pu=1.0 baseMVA=100
~ Model=Constant Load1 bus1=1 kW=500 kvar=0
Set Voltagebases=[12.96]
Buscoords bus1=(0, 0)
"""


def _write_temp_circuit(tmp_path, name: str):
    """A minimal .dss with a caller-chosen file name (5g forbids hardcoding)."""
    path = tmp_path / name
    path.write_text(_MINIMAL_DSS, encoding="utf-8")
    return path


def test_session_context_reports_not_loaded():
    """An empty session names no circuit and tells the model not to answer generically."""
    msg = build_session_context_message(CircuitSession())
    assert msg["role"] == "system"
    assert "No circuit is currently loaded" in msg["content"]
    assert "do not answer" in msg["content"].lower()


def test_session_context_reports_loaded_circuit_name(tmp_path):
    """The circuit name comes from the session, so any circuit name works.

    Deliberately not the 13-bus feeder: if someone hardcoded the SYSTEM_PROMPT
    circuit list into this function, this test fails.
    """
    dss = _write_temp_circuit(tmp_path, "WidgetFeeder_LongName.dss")
    session = CircuitSession()
    session.load_path(dss, solve=False)

    content = build_session_context_message(session)["content"]
    assert "WidgetFeeder_LongName.dss" in content
    assert "IEEE13" not in content


def test_session_context_is_identical_solved_or_not(tmp_path):
    """The message must not vary with solved state - it is a cache measure.

    This message is injected near the front of the list, so it sits in the
    provider's cached prefix; any per-state variation invalidates the whole
    prefix for no benefit, since tool results already carry solved state
    (mcp_server/tools.py returns ok=False for an unsolved circuit). Both
    branches below must therefore produce byte-identical content. A hardcoded
    "solved" is the failure this guards against.
    """
    dss = _write_temp_circuit(tmp_path, "AnotherFeeder.dss")
    unsolved = CircuitSession()
    unsolved.load_path(dss, solve=False)
    solved = CircuitSession()
    solved.load_path(dss, solve=True)

    unsolved_content = build_session_context_message(unsolved)["content"]
    solved_content = build_session_context_message(solved)["content"]
    assert unsolved_content == solved_content
    assert "solved" not in solved_content.lower()
    assert "not yet solved" not in solved_content
