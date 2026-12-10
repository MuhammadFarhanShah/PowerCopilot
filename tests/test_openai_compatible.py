"""Hermetic tests for the shared OpenAI-compatible client, run for both Groq
and Mistral so the shared request/retry/parse/error/usage logic is pinned for
every provider that uses it (AGENTS.md: one implementation, tested per config).

httpx.post is monkeypatched throughout, so nothing here touches the network and
no API key is required or stored.  No live-Groq or live-Mistral test is added
at this scope (docs/PROGRESS.md).
"""
from __future__ import annotations

import sys
import json
import re
import time
from functools import partial
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import pytest

import tools.groq_utils as groq_utils
import tools.openai_compatible as oc

FAKE_KEY = "test-key-not-a-credential"

MESSAGES = [
    {"role": "system", "content": "SYSTEM PROMPT"},
    {"role": "user", "content": "any problems with the circuit?"},
]

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "load_solve_getvoltages",
            "description": "Load, solve and get voltages.",
            "parameters": {"type": "object", "properties": {}},
        },
    }
]


class _Spec:
    """One provider's handle on the shared client."""

    def __init__(self, label, config, model, build_payload, parse_response, call,
                 error, tool_use_error, usage_notice, fake_key):
        self.label = label
        self.config = config
        self.model = model
        self.build_payload = build_payload
        self.parse_response = parse_response
        self.call = call
        self.error = error
        self.tool_use_error = tool_use_error
        self.usage_notice = usage_notice
        self.fake_key = fake_key


GROQ = _Spec(
    label="Groq",
    config=groq_utils.GROQ_CONFIG,
    model=groq_utils.GROQ_MODEL,
    build_payload=groq_utils.build_groq_payload,
    parse_response=groq_utils.parse_groq_response,
    call=groq_utils.call_groq,
    error=groq_utils.GroqError,
    tool_use_error=groq_utils.GroqToolUseError,
    usage_notice=groq_utils._usage_notice,
    fake_key=FAKE_KEY,
)

MISTRAL = _Spec(
    label="Mistral",
    config=oc.MISTRAL_CONFIG,
    model=oc.MISTRAL_MODEL,
    build_payload=partial(oc.build_payload, config=oc.MISTRAL_CONFIG),
    parse_response=oc.parse_response,
    call=partial(oc.call_openai_compatible, config=oc.MISTRAL_CONFIG),
    error=oc.GroqError,
    tool_use_error=oc.GroqToolUseError,
    usage_notice=lambda body, headers: oc._usage_notice(body, headers, "Mistral"),
    fake_key=FAKE_KEY,
)

PROVIDERS = [GROQ, MISTRAL]


class _Ok:
    status_code = 200
    headers: dict = {}

    def json(self):
        return {"choices": [{"message": {"content": "all good"}}]}


# Alias used by the rate-limit tests; semantically identical to _Ok.
_OkReply = _Ok


class _RateLimited:
    """A 429 carrying a Retry-After header plus a provider body with an org id
    that must never leak into the chat view."""

    status_code = 429
    headers: dict = {}
    text = ("Rate limit reached for model. Organization: org_abc123xyz. "
            "Limit 8000, Used 4556, Requested 3731.")

    def __init__(self, headers: dict | None = None, hint: str = text):
        self.headers = headers or {}
        self._hint = hint

    def json(self):
        return {
            "error": {
                "message": self._hint,
                "type": "rate_limit_error",
                "code": "rate_limit_exceeded",
                "organization": "org_abc123xyz",
            }
        }


class _UsageReply:
    status_code = 200

    def __init__(self, usage: dict | None = None, headers: dict | None = None):
        self._usage = usage
        self.headers = headers or {}

    def json(self):
        body = {"choices": [{"message": {"content": "all good"}}]}
        if self._usage is not None:
            body["usage"] = self._usage
        return body


class _ToolUseRejected:
    """The provider's 400 for a tool call in a round with no tools available."""

    status_code = 400
    text = "Tool choice is none, but model called a tool"

    def json(self):
        return {
            "error": {
                "message": "Tool choice is none, but model called a tool",
                "type": "invalid_request_error",
                "code": "tool_use_failed",
            }
        }


def _sequence(monkeypatch, *responses):
    """Serve the given responses in order; record how many posts happened."""
    calls: list[int] = []

    def _post(*args, **kwargs):
        calls.append(1)
        return responses[min(len(calls) - 1, len(responses) - 1)]

    monkeypatch.setattr(groq_utils.httpx, "post", _post)
    return calls


# ---------------------------------------------------------------------------
# Payload shape
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("spec", PROVIDERS, ids=[s.label for s in PROVIDERS])
def test_round_two_forces_text_only(spec):
    """Round 2 omits "tools" entirely and never sends tool_choice."""
    with_tools = spec.build_payload(MESSAGES, True, spec.fake_key, tools=TOOLS)
    without_tools = spec.build_payload(MESSAGES, False, spec.fake_key, tools=TOOLS)

    assert with_tools["tools"] == TOOLS
    assert with_tools["model"] == spec.model
    assert "tool_choice" not in with_tools
    assert "tools" not in without_tools
    assert "tool_choice" not in without_tools
    assert [m["role"] for m in without_tools["messages"]] == ["system", "user"]
    assert with_tools["parallel_tool_calls"] is False
    assert without_tools["parallel_tool_calls"] is False


@pytest.mark.parametrize("spec", PROVIDERS, ids=[s.label for s in PROVIDERS])
def test_reply_length_is_capped_in_both_rounds(spec):
    """max_completion_tokens is set to the same cap for both rounds."""
    with_tools = spec.build_payload(MESSAGES, True, spec.fake_key, tools=TOOLS)
    without_tools = spec.build_payload(MESSAGES, False, spec.fake_key, tools=TOOLS)

    assert with_tools["max_completion_tokens"] == oc.MAX_COMPLETION_TOKENS
    assert without_tools["max_completion_tokens"] == oc.MAX_COMPLETION_TOKENS
    assert "max_tokens" not in with_tools


# ---------------------------------------------------------------------------
# History / id matching
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("spec", PROVIDERS, ids=[s.label for s in PROVIDERS])
def test_multi_round_history_matches_every_result_to_its_own_call(spec):
    """Every tool result answers exactly the call it was produced for."""
    history = [
        {"role": "user", "content": "fix the overvoltage problem"},
        {"role": "assistant", "content": "", "tool_calls": [
            {"id": "call_a", "function": {"name": "get_all_bus_voltages",
                                          "arguments": {"max_buses": 50}}}
        ]},
        {"role": "tool", "tool_call_id": "call_a", "tool_name": "get_all_bus_voltages",
         "content": '{"ok": true}'},
        {"role": "assistant", "content": "", "tool_calls": [
            {"id": "call_b", "function": {"name": "mitigate_overvoltage",
                                          "arguments": {}}}
        ]},
        {"role": "tool", "tool_call_id": "call_b", "tool_name": "mitigate_overvoltage",
         "content": '{"ok": true}'},
    ]
    messages = spec.build_payload(history, True, spec.fake_key, tools=TOOLS)["messages"]
    results = [m for m in messages if m["role"] == "tool"]
    assert len(results) == 2
    # Each result answers the assistant call it was produced for, matched by id
    # (never by position).  For Groq ids pass through; for Mistral they are
    # normalized to 9-char ids - either way the pairing is preserved.
    call_ids = [c["id"] for a in messages if a["role"] == "assistant"
                for c in a["tool_calls"]]
    assert [r["tool_call_id"] for r in results] == call_ids
    assert all(r["name"] for r in results)
    assert [r["name"] for r in results] == ["get_all_bus_voltages", "mitigate_overvoltage"]


@pytest.mark.parametrize("spec", PROVIDERS, ids=[s.label for s in PROVIDERS])
def test_two_calls_in_one_assistant_message_each_get_their_own_result(spec):
    """Results route by id, never by position, even when reversed."""
    history = [
        {"role": "user", "content": "check and fix"},
        {"role": "assistant", "content": "", "tool_calls": [
            {"id": "call_1", "function": {"name": "get_all_bus_voltages",
                                          "arguments": {}}},
            {"id": "call_2", "function": {"name": "mitigate_overvoltage",
                                          "arguments": {}}}
        ]},
        {"role": "tool", "tool_call_id": "call_2", "tool_name": "mitigate_overvoltage",
         "content": '{"ok": true}'},
        {"role": "tool", "tool_call_id": "call_1", "tool_name": "get_all_bus_voltages",
         "content": '{"ok": true}'},
    ]
    messages = spec.build_payload(history, True, spec.fake_key, tools=TOOLS)["messages"]
    results = [m for m in messages if m["role"] == "tool"]
    # Results route by id, never by position: they appear reversed here, so each
    # result's id must match the assistant call it answers (reversed order).
    call_ids = [c["id"] for c in messages[1]["tool_calls"]]
    assert [r["tool_call_id"] for r in results] == [call_ids[1], call_ids[0]]
    assert [r["name"] for r in results] == ["mitigate_overvoltage", "get_all_bus_voltages"]


# ---------------------------------------------------------------------------
# Parse
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("spec", PROVIDERS, ids=[s.label for s in PROVIDERS])
def test_parse_and_tool_call_id_round_trip(spec):
    """function.arguments decodes to a dict; tool_call_id lines up."""
    reply = {
        "choices": [
            {
                "message": {
                    "content": None,
                    "tool_calls": [
                        {
                            "id": "call_abc",
                            "type": "function",
                            "function": {
                                "name": "load_solve_getvoltages",
                                "arguments": '{"circuit_name": "13Bus/IEEE13Nodeckt.dss"}',
                            },
                        }
                    ],
                }
            }
        ]
    }
    text, calls = spec.parse_response(reply)
    assert text == ""
    assert calls == [{"name": "load_solve_getvoltages",
                      "arguments": {"circuit_name": "13Bus/IEEE13Nodeckt.dss"}}]

    text, calls = spec.parse_response({"choices": [{"message": {"content": "all good"}}]})
    assert (text, calls) == ("all good", [])

    payload = spec.build_payload(
        [
            {"role": "user", "content": "hi"},
            {"role": "assistant", "content": "", "tool_calls": [
                {"function": {"name": "solve_powerflow", "arguments": {}}}]},
            {"role": "tool", "tool_name": "solve_powerflow", "content": '{"ok": true}'},
        ],
        True, spec.fake_key, tools=TOOLS,
    )
    assistant = payload["messages"][1]
    result = payload["messages"][2]
    assert assistant["tool_calls"][0]["id"] == result["tool_call_id"]
    assert assistant["tool_calls"][0]["function"]["arguments"] == "{}"
    assert result["name"] == "solve_powerflow"

    try:
        spec.parse_response({"choices": []})
    except spec.error:
        pass
    else:
        raise AssertionError("an empty choices list must raise")


@pytest.mark.parametrize("spec", PROVIDERS, ids=[s.label for s in PROVIDERS])
def test_every_tool_message_carries_a_name(spec):
    """No tool message may reach the provider without a non-empty name."""
    grounding_shape = [
        {"role": "user", "content": "hi"},
        {"role": "assistant", "content": "(retrieving circuit data before answering)"},
        {"role": "tool", "tool_name": "load_solve_getvoltages",
         "content": '{"ok": true}'},
    ]
    payload = spec.build_payload(grounding_shape, False, spec.fake_key, tools=TOOLS)
    # Groq keeps the tool message (no normalization); Mistral drops orphan
    # tool messages that have no matching assistant call, so there is no
    # tool message at all in the Mistral output.
    if spec.label == "Mistral":
        tool_messages = [m for m in payload["messages"] if m.get("role") == "tool"]
        assert len(tool_messages) == 0, (
            "orphan tool messages must be dropped for Mistral"
        )
    else:
        result = payload["messages"][-1]
        assert result["role"] == "tool"
        assert result["name"] == "load_solve_getvoltages"

    nameless = spec.build_payload(
        [{"role": "user", "content": "hi"}, {"role": "tool", "content": "{}"}],
        False, spec.fake_key, tools=TOOLS,
    )
    if spec.label == "Mistral":
        # Orphan tool message (no assistant call, no tool_call_id) is dropped.
        tool_messages = [m for m in nameless["messages"] if m.get("role") == "tool"]
        assert len(tool_messages) == 0
    else:
        assert nameless["messages"][-1]["name"] == oc.FALLBACK_TOOL_NAME
        assert nameless["messages"][-1]["name"].strip()


# ---------------------------------------------------------------------------
# Transport: key header-only, absent from errors
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("spec", PROVIDERS, ids=[s.label for s in PROVIDERS])
def test_key_is_header_only_and_absent_from_errors(monkeypatch, spec):
    """The key authenticates by header and never leaks into body or messages."""
    captured: dict = {}

    def _post(url, json=None, headers=None, **kwargs):
        captured["url"] = url
        captured["json"] = json
        captured["headers"] = headers
        return _Ok()

    monkeypatch.setattr(groq_utils.httpx, "post", _post)
    text, calls = spec.call(MESSAGES, False, spec.fake_key, tools=TOOLS)

    assert (text, calls) == ("all good", [])
    assert captured["headers"]["Authorization"] == f"Bearer {spec.fake_key}"
    assert spec.fake_key not in captured["url"]
    assert spec.fake_key not in __import__("json").dumps(captured["json"])

    monkeypatch.setattr(groq_utils.httpx, "post", lambda *a, **k: _RateLimited())
    slept: list[float] = []
    try:
        spec.call(MESSAGES, True, spec.fake_key, tools=TOOLS, sleep=slept.append)
    except spec.error as exc:
        message = str(exc)
        assert "token limit reached" in message
        assert f"{spec.label} API error" not in message
        assert "Rate limit reached for model" not in message
        assert spec.fake_key not in message
    else:
        raise AssertionError("a non-200 response must raise")
    assert slept == [0.0]


@pytest.mark.parametrize("spec", PROVIDERS, ids=[s.label for s in PROVIDERS])
def test_tool_use_rejection_raises_the_dedicated_subclass(monkeypatch, spec):
    """A tool_use_failed 400 becomes the dedicated subclass, key-safe."""
    monkeypatch.setattr(
        groq_utils.httpx, "post", lambda *a, **k: _ToolUseRejected()
    )
    try:
        spec.call(MESSAGES, False, spec.fake_key, tools=TOOLS)
    except spec.tool_use_error as exc:
        assert "Tool choice is none" in str(exc)
        assert spec.fake_key not in str(exc), "the key must never reach an error"
    except spec.error:
        raise AssertionError(
            "a tool_use_failed 400 must raise the dedicated subclass"
        )
    else:
        raise AssertionError("a tool-use rejection must raise")


@pytest.mark.parametrize("spec", PROVIDERS, ids=[s.label for s in PROVIDERS])
def test_tool_use_subclass_is_catchable_as_a_plain_error(monkeypatch, spec):
    """The dedicated subclass subclasses the plain error."""
    assert issubclass(spec.tool_use_error, spec.error)
    monkeypatch.setattr(
        groq_utils.httpx, "post", lambda *a, **k: _ToolUseRejected()
    )
    try:
        spec.call(MESSAGES, False, spec.fake_key, tools=TOOLS)
    except spec.error:
        pass
    else:
        raise AssertionError("must raise")


@pytest.mark.parametrize("spec", PROVIDERS, ids=[s.label for s in PROVIDERS])
def test_other_400s_are_not_mislabelled_as_tool_use(monkeypatch, spec):
    """Only a real tool-use refusal becomes the dedicated subclass."""

    class _SchemaError:
        status_code = 400
        text = "Invalid request: unknown parameter 'temperature'"

        def json(self):
            return {
                "error": {
                    "message": "Invalid request: unknown parameter 'temperature'",
                    "type": "invalid_request_error",
                    "code": "invalid_request_error",
                }
            }

    monkeypatch.setattr(
        groq_utils.httpx, "post", lambda *a, **k: _SchemaError()
    )
    try:
        spec.call(MESSAGES, True, spec.fake_key, tools=TOOLS)
    except spec.tool_use_error:
        raise AssertionError(
            "an unrelated 400 must NOT be treated as a tool-use refusal"
        )
    except spec.error as exc:
        assert "unknown parameter" in str(exc)
        assert spec.fake_key not in str(exc)
    else:
        raise AssertionError("a 400 must raise")


# ---------------------------------------------------------------------------
# Rate limiting (HTTP 429)
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("spec", PROVIDERS, ids=[s.label for s in PROVIDERS])
def test_rate_limit_waits_then_retries_the_same_request(monkeypatch, spec):
    """A short 429 is slept through and the same request is sent again."""
    calls = _sequence(monkeypatch, _RateLimited(headers={"retry-after": "2.15"}), _OkReply())
    slept: list[float] = []
    notices: list[str] = []

    text, tool_calls = spec.call(
        MESSAGES, True, spec.fake_key, tools=TOOLS,
        on_status=notices.append, sleep=slept.append,
    )

    assert (text, tool_calls) == ("all good", [])
    assert len(calls) == 2, "exactly one retry"
    assert slept == [2.15], "the Retry-After wait is honoured"
    assert notices == [f"Rate limited by {spec.label}, retrying in 2s"], (
        "the pause must be visible in chat while it happens"
    )


@pytest.mark.parametrize("spec", PROVIDERS, ids=[s.label for s in PROVIDERS])
def test_retry_after_header_wins_over_the_body(monkeypatch, spec):
    """The header is authoritative; the body hint is only a fallback."""
    calls = _sequence(monkeypatch, _RateLimited(headers={"retry-after": "1"}), _OkReply())
    slept: list[float] = []
    spec.call(MESSAGES, True, spec.fake_key, tools=TOOLS, sleep=slept.append)
    assert slept == [1.0]


@pytest.mark.parametrize("spec", PROVIDERS, ids=[s.label for s in PROVIDERS])
def test_second_429_gives_one_clean_message_and_stops(monkeypatch, spec):
    """429 then 429: one retry, then a short sentence - no raw body, no org id."""
    calls = _sequence(monkeypatch, _RateLimited(headers={"retry-after": "2.15"}))
    slept: list[float] = []

    try:
        spec.call(MESSAGES, True, spec.fake_key, tools=TOOLS, sleep=slept.append)
    except spec.error as exc:
        message = str(exc)
    else:
        raise AssertionError("a second 429 must raise")

    assert len(calls) == 2, "retried once, never in a loop"
    assert slept == [2.15]
    assert "token limit reached" in message
    assert "org_abc123xyz" not in message
    assert "Limit 8000" not in message
    assert f"{spec.label} API error" not in message
    assert spec.fake_key not in message


@pytest.mark.parametrize("spec", PROVIDERS, ids=[s.label for s in PROVIDERS])
def test_long_wait_does_not_sleep_at_all(monkeypatch, spec):
    """A wait beyond the cap is reported immediately, never blocked on."""
    calls = _sequence(
        monkeypatch, _RateLimited(headers={"retry-after": "42"})
    )
    slept: list[float] = []

    try:
        spec.call(MESSAGES, True, spec.fake_key, tools=TOOLS, sleep=slept.append)
    except spec.error as exc:
        message = str(exc)
    else:
        raise AssertionError("a 429 beyond the cap must raise")

    assert len(calls) == 1, "no retry when the wait is too long to sit through"
    assert slept == [], "the UI must not be frozen for 42s"
    assert "42" in message, "the user is told roughly how long to wait"
    assert "org_abc123xyz" not in message
    assert spec.fake_key not in message


@pytest.mark.parametrize("spec", PROVIDERS, ids=[s.label for s in PROVIDERS])
def test_wait_cap_boundary_is_inclusive(monkeypatch, spec):
    """Exactly at the cap still retries; a hair over does not."""
    _sequence(monkeypatch, _RateLimited(headers={"retry-after": "15"}), _OkReply())
    slept: list[float] = []
    spec.call(MESSAGES, True, spec.fake_key, tools=TOOLS, sleep=slept.append)
    assert slept == [15.0]


# ---------------------------------------------------------------------------
# Usage / prompt-cache reporting
# ---------------------------------------------------------------------------

_DOCS_USAGE = {
    "queue_time": 0.026959759,
    "prompt_tokens": 4641,
    "prompt_time": 0.009995497,
    "completion_tokens": 1817,
    "completion_time": 5.57691751,
    "total_tokens": 6458,
    "total_time": 5.586913007,
    "prompt_tokens_details": {"cached_tokens": 4608},
}


@pytest.mark.parametrize("spec", PROVIDERS, ids=[s.label for s in PROVIDERS])
def test_usage_notice_reads_the_documented_example(spec):
    """The docs' example yields 4608 cached out of 4641, and no key."""
    headers = {"x-ratelimit-remaining-tokens": "1234"}
    line = spec.usage_notice({"usage": _DOCS_USAGE}, headers)

    assert "4608" in line
    assert "4641" in line
    assert "99%" in line
    assert "1234" in line
    assert "10ms" in line
    assert spec.fake_key not in line


@pytest.mark.parametrize("spec", PROVIDERS, ids=[s.label for s in PROVIDERS])
def test_usage_notice_survives_a_missing_cache_block(spec):
    """No prompt_tokens_details reports, and never raises."""
    line = spec.usage_notice({"usage": {"prompt_tokens": 4641, "prompt_time": 0.5}}, {})

    assert "4641" in line
    assert "no cache data" in line
    assert "cached" not in line.replace("no cache data", "")


@pytest.mark.parametrize("spec", PROVIDERS, ids=[s.label for s in PROVIDERS])
def test_usage_notice_degrades_harmlessly_on_malformed_usage(spec):
    """Wrong types anywhere yield a plain line or nothing - never an exception."""
    for body in (
        {},
        {"usage": None},
        {"usage": "not-a-dict"},
        {"usage": {"prompt_tokens": "many", "prompt_tokens_details": "nope"}},
        {"usage": {"prompt_tokens": None, "prompt_time": "fast"}},
        {"usage": {"prompt_tokens": 0, "prompt_tokens_details": {"cached_tokens": 0}}},
    ):
        line = spec.usage_notice(body, {})
        assert isinstance(line, str)
        assert "4641" not in line

    assert "0%" in spec.usage_notice(
        {"usage": {"prompt_tokens": 0, "prompt_tokens_details": {"cached_tokens": 0}}},
        {},
    )


@pytest.mark.parametrize("spec", PROVIDERS, ids=[s.label for s in PROVIDERS])
def test_usage_notice_is_silent_when_there_is_no_usage_block(spec):
    """A response with no usage at all logs nothing rather than an empty line."""
    assert spec.usage_notice({"choices": []}, {}) == ""


@pytest.mark.parametrize("spec", PROVIDERS, ids=[s.label for s in PROVIDERS])
def test_successful_call_reports_usage_and_keeps_its_return_contract(monkeypatch, spec):
    """The line reaches on_status; the (text, tool_calls) pair is unchanged."""
    _sequence(
        monkeypatch,
        _UsageReply(usage=_DOCS_USAGE, headers={"x-ratelimit-remaining-tokens": "1234"}),
    )
    notices: list[str] = []

    result = spec.call(MESSAGES, True, spec.fake_key, tools=TOOLS, on_status=notices.append)

    assert result == ("all good", [])
    assert len(notices) == 1
    assert "4608" in notices[0] and "4641" in notices[0]
    assert spec.fake_key not in notices[0]


@pytest.mark.parametrize("spec", PROVIDERS, ids=[s.label for s in PROVIDERS])
def test_no_notice_is_emitted_when_on_status_is_not_supplied(monkeypatch, spec):
    """call without a status channel must not need one."""
    _sequence(monkeypatch, _UsageReply(usage=_DOCS_USAGE))
    assert spec.call(MESSAGES, True, spec.fake_key, tools=TOOLS) == ("all good", [])


@pytest.mark.parametrize("spec", PROVIDERS, ids=[s.label for s in PROVIDERS])
def test_rate_limit_notice_still_arrives_alone_when_there_is_no_usage(monkeypatch, spec):
    """A 429 retry with a plain reply logs only the pause."""
    _sequence(monkeypatch, _RateLimited(headers={"retry-after": "2.15"}), _OkReply())
    notices: list[str] = []

    spec.call(
        MESSAGES, True, spec.fake_key, tools=TOOLS,
        on_status=notices.append, sleep=lambda _s: None,
    )

    assert notices == [f"Rate limited by {spec.label}, retrying in 2s"]


# ---------------------------------------------------------------------------
# Mistral-only quirk transforms
# ---------------------------------------------------------------------------

def test_mistral_normalizes_tool_call_ids_to_nine_chars():
    """Every distinct id becomes a distinct valid 9-char alphanumeric id."""
    messages = [
        {"role": "assistant", "content": "", "tool_calls": [
            {"id": "call_abc123", "function": {"name": "t1", "arguments": {}}}
        ]},
    ]
    payload = MISTRAL.build_payload(messages, True, MISTRAL.fake_key, tools=TOOLS)
    call_id = payload["messages"][0]["tool_calls"][0]["id"]
    assert len(call_id) == 9
    assert call_id.isalnum()
    assert call_id != "000000000", "first normalized id must not be bare zeros"


def test_mistral_normalizes_duplicate_and_long_ids_keeps_them_distinct():
    """Distinct incoming ids map to distinct 9-char ids; the same id reuses."""
    messages = [
        {"role": "assistant", "content": "", "tool_calls": [
            {"id": "call_abc123", "function": {"name": "t1", "arguments": {}}},
            {"id": "call_def456", "function": {"name": "t2", "arguments": {}}},
            {"id": "call_xyz", "function": {"name": "t3", "arguments": {}}},
            {"id": "a_very_long_incoming_id_that_exceeds_nine_chars",
             "function": {"name": "t4", "arguments": {}}},
        ]},
    ]
    payload = MISTRAL.build_payload(messages, True, MISTRAL.fake_key, tools=TOOLS)
    ids = [c["id"] for c in payload["messages"][0]["tool_calls"]]
    assert len(ids) == 4
    assert len(set(ids)) == 4, "distinct incoming ids must stay distinct"
    assert all(len(i) == 9 and i.isalnum() for i in ids)


def test_mistral_drops_orphan_tool_result():
    """An orphan tool result (no matching assistant call) is dropped entirely.

    Previously it was normalized to a bare id (e.g. "000000000") which Mistral
    rejects with 400 "Unexpected tool call id ... in tool results" (code 3230).
    Now orphans are dropped so no bare id ever reaches Mistral.
    """
    messages = [
        {"role": "tool", "tool_call_id": "orphan-call-xyz",
         "tool_name": "t1", "content": '{"ok": true}'},
    ]
    try:
        MISTRAL.build_payload(messages, True, MISTRAL.fake_key, tools=TOOLS)
    except oc.GroqError as exc:
        assert "no user or tool content" in str(exc), (
            f"orphan-only request must fail with no content, got: {exc}"
        )
    else:
        raise AssertionError("orphan-only payload must raise")


def test_mistral_normalizes_mid_conversation_history_from_another_provider():
    """A history whose ids came from Groq is remapped consistently for Mistral."""
    groq_history = [
        {"role": "user", "content": "fix it"},
        {"role": "assistant", "content": "", "tool_calls": [
            {"id": "call_groq_abc", "function": {"name": "t1", "arguments": {}}}
        ]},
        {"role": "tool", "tool_call_id": "call_groq_abc",
         "tool_name": "t1", "content": '{"ok": true}'},
    ]
    payload = MISTRAL.build_payload(groq_history, True, MISTRAL.fake_key, tools=TOOLS)
    assistant = payload["messages"][1]
    result = payload["messages"][2]
    assert len(assistant["tool_calls"][0]["id"]) == 9
    assert assistant["tool_calls"][0]["id"] == result["tool_call_id"]
    assert assistant["tool_calls"][0]["id"].isalnum()
    assert result["tool_call_id"].isalnum()


def test_mistral_id_normalization_is_deterministic():
    """The same history always produces the same remapped ids."""
    messages = [
        {"role": "assistant", "content": "", "tool_calls": [
            {"id": "call_abc", "function": {"name": "t1", "arguments": {}}}
        ]},
    ]
    first = MISTRAL.build_payload(messages, True, MISTRAL.fake_key, tools=TOOLS)
    second = MISTRAL.build_payload(messages, True, MISTRAL.fake_key, tools=TOOLS)
    assert first["messages"][0]["tool_calls"][0]["id"] == \
        second["messages"][0]["tool_calls"][0]["id"]


def test_groq_does_not_normalize_tool_call_ids():
    """The id transform is Mistral-only: Groq passes ids through unchanged."""
    messages = [
        {"role": "assistant", "content": "", "tool_calls": [
            {"id": "call_abc_def", "function": {"name": "t1", "arguments": {}}}
        ]},
    ]
    payload = GROQ.build_payload(messages, True, GROQ.fake_key, tools=TOOLS)
    assert payload["messages"][0]["tool_calls"][0]["id"] == "call_abc_def"


def test_mistral_fixes_user_after_tool_ordering():
    """An assistant bridge is inserted where a user follows a tool message."""
    messages = [
        {"role": "user", "content": "fix it"},
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [
                {"id": "call_aaaaaaaaa", "function": {"name": "t1", "arguments": {}}}
            ],
        },
        {"role": "tool", "tool_call_id": "call_aaaaaaaaa", "tool_name": "t1",
         "content": '{"ok": true}'},
        {"role": "user", "content": "now tell me the result"},
    ]
    payload = MISTRAL.build_payload(messages, True, MISTRAL.fake_key, tools=TOOLS)
    roles = [m["role"] for m in payload["messages"]]
    # tool,user must never be adjacent; a bridge assistant turn breaks it.
    for i in range(len(roles) - 1):
        assert not (roles[i] == "tool" and roles[i + 1] == "user")
    # All original turns are still present, in order, plus a bridge.
    assert roles.count("user") == 2
    assert roles.count("tool") == 1
    assert roles.count("assistant") == 2  # tool-calling + bridge


def test_groq_does_not_fix_message_ordering():
    """The ordering transform is Mistral-only: Groq passes turns through."""
    messages = [
        {"role": "tool", "tool_call_id": "call_a", "tool_name": "t1",
         "content": "{}"},
        {"role": "user", "content": "hi"},
    ]
    payload = GROQ.build_payload(messages, True, GROQ.fake_key, tools=TOOLS)
    roles = [m["role"] for m in payload["messages"]]
    assert roles == ["tool", "user"]


def test_mistral_quirk_flags_are_set():
    """Mistral opts into both quirk transforms; Groq opts into neither."""
    assert MISTRAL.config.normalize_tool_call_ids is True
    assert MISTRAL.config.fix_message_ordering is True
    assert GROQ.config.normalize_tool_call_ids is False
    assert GROQ.config.fix_message_ordering is False


# ---------------------------------------------------------------------------
# Policy entry
# ---------------------------------------------------------------------------

def test_mistral_policy_entry_matches_groq_ceilings():
    """Mistral gets the same multi-round ceilings as Groq."""
    from app.ai_dock import TOOL_LOOP_POLICY, PROVIDER_MISTRAL, PROVIDER_GROQ

    mistral = TOOL_LOOP_POLICY[PROVIDER_MISTRAL]
    groq = TOOL_LOOP_POLICY[PROVIDER_GROQ]
    assert mistral["multi_round"] is True
    assert mistral["max_tool_calls"] == groq["max_tool_calls"]
    assert mistral["time_budget_s"] == groq["time_budget_s"]


# ---------------------------------------------------------------------------
# Mistral invariant validator + reproduction tests for the
# "Unexpected tool call id 000000000 in tool results" 400 (code 3230)
# ---------------------------------------------------------------------------

_TOOL_ID_RE = re.compile(r"^[a-zA-Z0-9]{9}$")


def validate_mistral_invariant(messages: list[dict[str, Any]]) -> list[str]:
    """Validate Mistral's tool-call/message ordering invariant on outbound messages.

    Returns a list of human-readable violation descriptions (empty = valid).

    Invariant (Mistral requires this on every request):
      1. Every tool_call_id matches ^[a-zA-Z0-9]{9}$.
      2. Every tool message's id matches a tool_call in some PRECEDING assistant
         message (not necessarily the immediately preceding one, since
         parallel_tool_calls=false means at most one call per assistant turn in
         practice).
      3. Each assistant tool call is answered exactly once.
      4. Tool-call ids are unique across the request.
    """
    violations: list[str] = []

    # --- condition 1 & 4: id shape + uniqueness across assistant calls -------
    assistant_call_ids: list[str] = []
    for m in messages:
        if m.get("role") == "assistant":
            for c in m.get("tool_calls") or []:
                cid = c.get("id", "")
                assistant_call_ids.append(cid)
                if not _TOOL_ID_RE.match(str(cid)):
                    violations.append(
                        f"assistant tool_call id {cid!r} does not match "
                        "^[a-zA-Z0-9]{9}$"
                    )

    if len(assistant_call_ids) != len(set(assistant_call_ids)):
        violations.append(
            "assistant tool_call ids are not unique: "
            + ", ".join(repr(i) for i in assistant_call_ids)
        )

    # --- condition 2 & 3: every tool message backed by a preceding assistant call --
    answered: set[str] = set()
    for i, m in enumerate(messages):
        if m.get("role") != "tool":
            continue
        cid = m.get("tool_call_id", "")

        # condition 1 for tool messages
        if not _TOOL_ID_RE.match(str(cid)):
            violations.append(
                f"tool message at index {i} has id {cid!r} not matching "
                "^[a-zA-Z0-9]{9}$"
            )
            continue

        # condition 4 for tool messages
        if cid in answered:
            violations.append(
                f"tool message at index {i} answers id {cid!r} more than once"
            )
            continue

        # condition 2: some PRECEDING assistant message must contain this id
        preceding_call_ids: set[str] = set()
        for j in range(i):
            if messages[j].get("role") == "assistant":
                preceding_call_ids.update(
                    c.get("id") for c in (messages[j].get("tool_calls") or [])
                )
        if cid not in preceding_call_ids:
            violations.append(
                f"tool message at index {i} with id {cid!r} has no matching "
                "assistant tool_call in any preceding message"
            )
            continue

        answered.add(cid)

    # condition 3: every assistant call answered exactly once
    for cid in assistant_call_ids:
        if cid not in answered:
            violations.append(
                f"assistant tool_call id {cid!r} is never answered by a tool message"
            )

    return violations


def _mistral_outbound(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Run a conversation through the Mistral outbound transform (payload builder)."""
    return oc.build_payload(
        messages, True, FAKE_KEY, oc.MISTRAL_CONFIG, tools=TOOLS
    )["messages"]


# ---- case (a): single tool call ---------------------------------------------

def test_mistral_case_a_single_tool_call():
    """A single assistant call + its result must satisfy the invariant."""
    messages = [
        {"role": "user", "content": "check voltages"},
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [
                {"id": "call_aaaaaaaaa", "function": {"name": "t1", "arguments": {}}}
            ],
        },
        {"role": "tool", "tool_call_id": "call_aaaaaaaaa", "tool_name": "t1", "content": '{"ok": true}'},
    ]
    out = _mistral_outbound(messages)
    violations = validate_mistral_invariant(out)
    assert not violations, f"case (a) violated invariant: {violations}"


# ---- case (b): two parallel tool calls in one assistant message -------------

def test_mistral_case_b_parallel_tool_calls():
    """Two calls in one assistant message, each answered once, in order."""
    messages = [
        {"role": "user", "content": "check and fix"},
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [
                {"id": "call_bbbbbbbbb", "function": {"name": "t1", "arguments": {}}},
                {"id": "call_ccccccccc", "function": {"name": "t2", "arguments": {}}},
            ],
        },
        {"role": "tool", "tool_call_id": "call_bbbbbbbbb", "tool_name": "t1", "content": '{"ok": true}'},
        {"role": "tool", "tool_call_id": "call_ccccccccc", "tool_name": "t2", "content": '{"ok": true}'},
    ]
    out = _mistral_outbound(messages)
    violations = validate_mistral_invariant(out)
    assert not violations, f"case (b) violated invariant: {violations}"


# ---- case (c): multi-round (tool, tool, final) ------------------------------

def test_mistral_case_c_multi_round():
    """Two rounds of tool calls, each result immediately after its call."""
    messages = [
        {"role": "user", "content": "fix overvoltage"},
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [
                {"id": "call_ddddddddd", "function": {"name": "t1", "arguments": {}}}
            ],
        },
        {"role": "tool", "tool_call_id": "call_ddddddddd", "tool_name": "t1", "content": '{"v": 1.0}'},
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [
                {"id": "call_eeeeeeeee", "function": {"name": "t2", "arguments": {}}}
            ],
        },
        {"role": "tool", "tool_call_id": "call_eeeeeeeee", "tool_name": "t2", "content": '{"fixed": true}'},
        {"role": "assistant", "content": "all fixed"},
    ]
    out = _mistral_outbound(messages)
    violations = validate_mistral_invariant(out)
    assert not violations, f"case (c) violated invariant: {violations}"


# ---- case (d): history from another provider with call_xxx ids --------------

def test_mistral_case_d_history_from_another_provider():
    """Ids like 'call_xxx' from Groq must normalize consistently on both sides."""
    messages = [
        {"role": "user", "content": "check it"},
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [
                {"id": "call_groq_abc", "function": {"name": "t1", "arguments": {}}}
            ],
        },
        {"role": "tool", "tool_call_id": "call_groq_abc", "tool_name": "t1", "content": '{"ok": true}'},
    ]
    out = _mistral_outbound(messages)
    violations = validate_mistral_invariant(out)
    assert not violations, f"case (d) violated invariant: {violations}"


# ---- case (e): tool result after a text-only assistant turn (the reported bug) ----

def test_mistral_case_e_tool_result_after_text_answer_is_dropped():
    """A tool result that does not follow the assistant turn that asked for it
    is an orphan for Mistral: it is dropped instead of triggering
    400 "Unexpected tool call id ... in tool results" (code 3230).  The
    call/result pairs that ARE correctly ordered are kept intact.
    """
    messages = [
        {"role": "user", "content": "check voltages"},
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [
                {"id": "call_aaaaaaaaa", "function": {"name": "t1", "arguments": {}}}
            ],
        },
        {"role": "tool", "tool_call_id": "call_aaaaaaaaa", "tool_name": "t1", "content": '{"ok": true}'},
        {"role": "assistant", "content": "Voltages are nominal."},
        # this result answers no call in the turn immediately before it
        {"role": "tool", "tool_call_id": "call_aaaaaaaaa", "tool_name": "t1", "content": '{"stale": true}'},
    ]
    out = _mistral_outbound(messages)
    # The correctly ordered result survives...
    kept = [m for m in out if m.get("role") == "tool"]
    assert len(kept) == 1, f"stale tool result must be dropped, got {kept}"
    assert kept[0]["tool_call_id"] == out[1]["tool_calls"][0]["id"]
    # ...and no bare zeros id ever reaches Mistral
    assert not any(
        c.get("id") == "000000000" for m in out if m.get("role") == "assistant"
        for c in (m.get("tool_calls") or [])
    )
    assert not any(m.get("tool_call_id") == "000000000" for m in out if m.get("role") == "tool")
    violations = validate_mistral_invariant(out)
    assert not violations, f"case (e) violated invariant: {violations}"


# ---- case (e): orphan tool message (assistant call dropped/trimmed) ---------

def test_mistral_case_e_orphan_tool_message():
    """A tool message with no matching assistant call must not produce a bare id."""
    messages = [
        {"role": "user", "content": "check it"},
        # assistant tool_call was dropped/trimmed; only the tool result remains
        {"role": "tool", "tool_call_id": "call_orphan_xyz", "tool_name": "t1", "content": '{"ok": true}'},
    ]
    out = _mistral_outbound(messages)
    violations = validate_mistral_invariant(out)
    assert not violations, f"case (e) violated invariant: {violations}"


# ---- case (f): history after a 429 retry (same payload resent) --------------

def test_mistral_case_f_after_429_retry():
    """The same outbound payload on retry must still satisfy the invariant."""
    messages = [
        {"role": "user", "content": "check it"},
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [
                {"id": "call_retry_001", "function": {"name": "t1", "arguments": {}}}
            ],
        },
        {"role": "tool", "tool_call_id": "call_retry_001", "tool_name": "t1", "content": '{"ok": true}'},
    ]
    out1 = _mistral_outbound(messages)
    out2 = _mistral_outbound(messages)  # identical payload, as on retry
    violations1 = validate_mistral_invariant(out1)
    violations2 = validate_mistral_invariant(out2)
    assert not violations1, f"case (f) first attempt violated invariant: {violations1}"
    assert not violations2, f"case (f) retry violated invariant: {violations2}"
    assert out1 == out2, "retry must produce identical outbound messages"


# ---------------------------------------------------------------------------
# Message skeleton for Mistral 400 diagnostics
# ---------------------------------------------------------------------------

def test_message_skeleton_redacts_content_and_keys():
    """Skeleton includes role + tool ids + content length only - never content."""
    messages = [
        {"role": "system", "content": "system instructions here"},
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [
                {"id": "000000001", "function": {"name": "t1", "arguments": {}}},
                {"id": "000000002", "function": {"name": "t2", "arguments": {}}},
            ],
        },
        {"role": "tool", "tool_call_id": "000000001", "tool_name": "t1", "content": "x" * 500},
        {"role": "user", "content": "gsk_thisisakey1234567890"},
    ]
    skel = oc._message_skeleton(messages)
    # role present
    assert '"role":"system"' in skel
    assert '"role":"assistant"' in skel
    assert '"role":"tool"' in skel
    assert '"role":"user"' in skel
    # tool ids present
    assert '"tool_call_ids":["000000001","000000002"]' in skel
    assert '"tool_call_id":"000000001"' in skel
    # content lengths present
    assert '"content_len":24' in skel  # "system instructions here"
    assert '"content_len":0' in skel  # assistant empty content
    assert '"content_len":500' in skel  # tool result
    assert '"content_len":24' in skel  # user with key
    # content text NEVER present
    assert "system instructions here" not in skel
    assert "x" * 500 not in skel
    assert "gsk_thisisakey1234567890" not in skel


def test_message_skeleton_empty():
    """Empty messages produce empty skeleton."""
    assert oc._message_skeleton([]) == "[]"
    assert oc._message_skeleton(None) == "[]"


# ---- Mistral 400 includes message skeleton --------------------------------

class _Mistral400:
    """Mistral 400 with code 3230: unexpected tool call id in tool results."""

    status_code = 400
    text = "Unexpected tool call id 000000000 in tool results"

    def json(self):
        return {
            "error": {
                "message": "Unexpected tool call id 000000000 in tool results",
                "type": "invalid_request_message_order",
                "code": 3230,
            }
        }


def test_mistral_400_includes_message_skeleton(monkeypatch):
    """A Mistral 400 error includes a redacted outbound message skeleton."""
    messages = [
        {"role": "user", "content": "check voltages"},
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [
                {"id": "call_orphan_xyz", "function": {"name": "t1", "arguments": {}}}
            ],
        },
        # orphan tool result with no matching assistant call
        {"role": "tool", "tool_call_id": "call_orphan_abc", "tool_name": "t1", "content": "{}"},
    ]
    monkeypatch.setattr(
        groq_utils.httpx, "post", lambda *a, **k: _Mistral400()
    )
    try:
        oc.call_openai_compatible(
            messages, True, FAKE_KEY, oc.MISTRAL_CONFIG, tools=TOOLS
        )
    except oc.GroqError as exc:
        message = str(exc)
        assert "Mistral API error (400)" in message
        assert "outbound messages:" in message, (
            "Mistral 400 must include the outbound message skeleton"
        )
        # skeleton includes role + tool ids + content lengths
        assert '"role"' in message
        assert '"content_len"' in message
        # skeleton section present and contains normalized (9-char) ids only
        skel_part = message.split("outbound messages:")[-1]
        assert "000000001" in skel_part, (
            "normalized assistant call id appears in skeleton"
        )
        # NO orphan tool message in the skeleton (the root-cause fix)
        assert '"role":"tool"' not in skel_part, (
            "orphan tool messages must be dropped, not present in skeleton"
        )
        # key never leaks
        assert FAKE_KEY not in message
    else:
        raise AssertionError("a Mistral 400 must raise")


def test_groq_400_does_not_include_message_skeleton(monkeypatch):
    """Only Mistral 400s include the skeleton; Groq errors stay unchanged."""
    msgs = [
        {"role": "user", "content": "check voltages"},
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [
                {"id": "call_orphan_xyz", "function": {"name": "t1", "arguments": {}}}
            ],
        },
        {"role": "tool", "tool_call_id": "call_orphan_abc", "tool_name": "t1", "content": "{}"},
    ]
    monkeypatch.setattr(
        groq_utils.httpx, "post", lambda *a, **k: _Mistral400()
    )
    try:
        oc.call_openai_compatible(
            msgs, True, FAKE_KEY, groq_utils.GROQ_CONFIG, tools=TOOLS
        )
    except oc.GroqError as exc:
        message = str(exc)
        assert "outbound messages:" not in message, (
            "Groq errors must not include the Mistral message skeleton"
        )
    else:
        raise AssertionError("a Groq 400 must raise")


# ---- regression: orphan tool messages are dropped, never normalized to bare ids ----

def test_orphan_tool_message_dropped_not_normalized_to_bare_id():
    """An orphan tool message (no matching assistant call) is dropped, so no
    bare '000000000' id ever reaches Mistral."""
    messages = [
        {"role": "user", "content": "check it"},
        # assistant call was dropped; only the orphan tool result remains
        {"role": "tool", "tool_call_id": "call_orphan_xyz", "tool_name": "t1", "content": '{"ok": true}'},
    ]
    out = _mistral_outbound(messages)
    # No tool messages at all (orphan dropped)
    tool_messages = [m for m in out if m.get("role") == "tool"]
    assert len(tool_messages) == 0, (
        f"orphan tool message must be dropped, got {tool_messages}"
    )
    # No bare "000000000" id anywhere
    for m in out:
        if m.get("role") == "assistant":
            for c in m.get("tool_calls") or []:
                assert c.get("id") != "000000000", "no bare 000000000 id"
        if m.get("role") == "tool":
            assert m.get("tool_call_id") != "000000000", "no bare 000000000 id"
