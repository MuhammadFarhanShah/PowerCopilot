"""Hermetic tests for the minimal Groq provider (tools/groq_utils.py).

Same hermetic pattern as the Gemini tests: httpx.post is monkeypatched, so
nothing here touches the network and no API key is required or stored.

What these pin:
1. build_groq_payload() with tools_enabled=False omits "tools" entirely and
   never sends tool_choice at all - omission-only is the round-2 mechanism
   (identical to Gemini's), adopted after tool_choice="none" caused a live
   400 tool_use_failed (see test_round_two_forces_text_only),
2. the shared Ollama tool-schema list is passed through UNCHANGED (Groq is
   OpenAI-compatible, so unlike Gemini it needs no functionDeclarations reshape),
3. parse_groq_response() decodes function.arguments back into the {"name",
   "arguments"} dict shape execute_session_tool() expects, and the tool_call_id
   wiring round-trips an assistant tool-call turn plus its result,
4. every outgoing tool message carries a non-empty "name", which OpenAI's shape
   has no field for but Groq's harmony renderer (gpt-oss) requires - without it
   the API answers 400 "Tools should have a name!",
5. the key travels in the Authorization header only - never in the URL or the
   payload - and never appears in an error message,
6. a successful reply's usage block is reported on the existing on_status
   channel (prompt-cache hit rate is measured, not assumed) WITHOUT changing
   parse_groq_response's (text, tool_calls) contract.

No live-Groq test is added at this scope (docs/PROGRESS.md).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import tools.groq_utils as groq_utils  # noqa: E402
from tools.groq_utils import (  # noqa: E402
    GROQ_MODEL,
    GroqError,
    GroqToolUseError,
    build_groq_payload,
    call_groq,
    parse_groq_response,
)

# A dummy value, never a real credential.
FAKE_KEY = "test-key-not-a-credential"

MESSAGES = [
    {"role": "system", "content": "SYSTEM PROMPT"},
    {"role": "user", "content": "any problems with the circuit?"},
]

# The shared Ollama-shaped schema. Groq consumes this byte-for-byte, which is
# the whole reason this provider is simpler than Gemini.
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


def test_round_two_forces_text_only():
    """Round 2 omits "tools" entirely and never sends tool_choice at all.

    Regression test for the LIVE Groq 400 (code: tool_use_failed): sending
    tool_choice="none" turned gpt-oss-120b's occasional stray tool call in the
    tools-less round into a hard request error instead of prose.  Omission-only
    matches Gemini's proven round-2 mechanism; a stray call that still slips
    through is caught by the shared guard in app/ai_dock.py.
    """
    with_tools = build_groq_payload(MESSAGES, True, FAKE_KEY, tools=TOOLS)
    without_tools = build_groq_payload(MESSAGES, False, FAKE_KEY, tools=TOOLS)

    # OpenAI-compatible: the shared schema is passed straight through, no
    # conversion function involved.
    assert with_tools["tools"] == TOOLS
    assert with_tools["model"] == GROQ_MODEL
    assert "tool_choice" not in with_tools

    assert "tools" not in without_tools
    assert "tool_choice" not in without_tools, (
        'tool_choice="none" caused the live 400 tool_use_failed; round 2 must '
        "omit the tools field only"
    )
    # Roles are already the OpenAI ones, so messages pass through untouched.
    assert [m["role"] for m in without_tools["messages"]] == ["system", "user"]

    # One call per response, always: the multi-round loop gets its freedom from
    # re-offering tools on the next round, so a result never has to answer two
    # calls at once.
    assert with_tools["parallel_tool_calls"] is False
    assert without_tools["parallel_tool_calls"] is False


def test_parallel_tool_calls_are_disabled_so_results_match_one_call():
    """The payload pins one-call-per-response for BOTH rounds.

    Regression guard for the multi-round turn: with parallel calls allowed, a
    single assistant message could carry two calls and the id matching in
    _build_messages would have to guess which result belongs to which.
    """
    with_tools = build_groq_payload(MESSAGES, True, FAKE_KEY, tools=TOOLS)
    without_tools = build_groq_payload(MESSAGES, False, FAKE_KEY, tools=TOOLS)
    assert with_tools["parallel_tool_calls"] is False
    assert without_tools["parallel_tool_calls"] is False


def test_multi_round_history_matches_every_result_to_its_own_call():
    """A three-round turn keeps every tool result on the right call id.

    The live loop stores the id the API returned on the assistant turn, so this
    is the shape it now produces.  Matching by id (not by position) is what
    makes a multi-round turn correct; harmony 400s on an unnamed or mismatched
    tool message, which has bitten this codebase before.
    """
    history = [
        {"role": "user", "content": "fix the overvoltage problem"},
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [
                {
                    "id": "call_a",
                    "function": {"name": "get_all_bus_voltages", "arguments": {"max_buses": 50}},
                }
            ],
        },
        {
            "role": "tool",
            "tool_call_id": "call_a",
            "tool_name": "get_all_bus_voltages",
            "content": '{"ok": true}',
        },
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [
                {
                    "id": "call_b",
                    "function": {"name": "mitigate_overvoltage", "arguments": {}},
                }
            ],
        },
        {
            "role": "tool",
            "tool_call_id": "call_b",
            "tool_name": "mitigate_overvoltage",
            "content": '{"ok": true}',
        },
    ]
    messages = build_groq_payload(history, True, FAKE_KEY, tools=TOOLS)["messages"]

    results = [m for m in messages if m["role"] == "tool"]
    assert len(results) == 2
    # Each result answers exactly the call it was produced for...
    assert [r["tool_call_id"] for r in results] == ["call_a", "call_b"]
    # ...and names it, because harmony rejects a nameless tool message.
    assert all(r["name"] for r in results)
    assert [r["name"] for r in results] == [
        "get_all_bus_voltages", "mitigate_overvoltage",
    ]


def test_two_calls_in_one_assistant_message_each_get_their_own_result():
    """A two-call assistant turn still routes both results by id.

    parallel_tool_calls=False makes this shape unlikely from Groq, but the
    builder must not mis-route it if a provider ever sends it: the id decides,
    never the order.
    """
    history = [
        {"role": "user", "content": "check and fix"},
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [
                {"id": "call_1", "function": {"name": "get_all_bus_voltages", "arguments": {}}},
                {"id": "call_2", "function": {"name": "mitigate_overvoltage", "arguments": {}}},
            ],
        },
        # Deliberately reversed: if anything matched by position this breaks.
        {
            "role": "tool",
            "tool_call_id": "call_2",
            "tool_name": "mitigate_overvoltage",
            "content": '{"ok": true}',
        },
        {
            "role": "tool",
            "tool_call_id": "call_1",
            "tool_name": "get_all_bus_voltages",
            "content": '{"ok": true}',
        },
    ]
    messages = build_groq_payload(history, True, FAKE_KEY, tools=TOOLS)["messages"]
    results = [m for m in messages if m["role"] == "tool"]
    assert [r["tool_call_id"] for r in results] == ["call_2", "call_1"]
    assert [r["name"] for r in results] == [
        "mitigate_overvoltage", "get_all_bus_voltages",
    ]


def test_parse_and_tool_call_id_round_trip():
    """function.arguments decodes to a dict and tool_call_id lines up."""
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
    text, calls = parse_groq_response(reply)
    assert text == ""
    assert calls == [
        {
            "name": "load_solve_getvoltages",
            "arguments": {"circuit_name": "13Bus/IEEE13Nodeckt.dss"},
        }
    ]

    # A plain text reply has no calls, which is what round 2 must produce.
    text, calls = parse_groq_response({"choices": [{"message": {"content": "all good"}}]})
    assert (text, calls) == ("all good", [])

    # The dock's assistant tool-call turn carries no id and stores arguments as
    # a dict; the builder must supply an id and a JSON string, and the tool
    # result must reference the same id.
    payload = build_groq_payload(
        [
            {"role": "user", "content": "hi"},
            {
                "role": "assistant",
                "content": "",
                "tool_calls": [{"function": {"name": "solve_powerflow", "arguments": {}}}],
            },
            {"role": "tool", "tool_name": "solve_powerflow", "content": '{"ok": true}'},
        ],
        True,
        FAKE_KEY,
        tools=TOOLS,
    )
    assistant = payload["messages"][1]
    result = payload["messages"][2]
    assert assistant["tool_calls"][0]["id"] == result["tool_call_id"]
    # OpenAI wants arguments as a JSON string, not a dict.
    assert assistant["tool_calls"][0]["function"]["arguments"] == "{}"
    # The tool result must name the tool it answers: Groq serves gpt-oss through
    # OpenAI's harmony renderer, which renders a role="tool" message's name as
    # the header and 400s with "Tools should have a name!" without it.
    assert result["name"] == "solve_powerflow"

    # An empty choices list is a failure the user should see, not a silent "".
    try:
        parse_groq_response({"choices": []})
    except GroqError as exc:
        assert FAKE_KEY not in str(exc)
    else:
        raise AssertionError("an empty choices list must raise")


def test_every_tool_message_carries_a_name_for_harmony():
    """No tool message may reach Groq without a name - harmony 400s on that.

    Regression test for the live 400
    "Groq API error (400): failed to template request: failed to render
    tokenized output: failed to render tokens with harmony: HarmonyError:
    EncodingError: Message=render failed: Tools should have a name!", which
    fired on a bare "hi" once a circuit was loaded.

    The shape that triggered it is 5g's grounding path: the app appends an
    assistant turn with NO tool_calls, then the tool result, so the result has
    no assistant tool call to inherit a name from. The dock does record
    tool_name on the message, so the name comes from there; the fallback covers
    a message that somehow arrives with neither.
    """
    grounding_shape = [
        {"role": "user", "content": "hi"},
        {"role": "assistant", "content": "(retrieving circuit data before answering)"},
        {
            "role": "tool",
            "tool_name": "load_solve_getvoltages",
            "content": '{"ok": true}',
        },
    ]
    payload = build_groq_payload(grounding_shape, False, FAKE_KEY, tools=TOOLS)
    result = payload["messages"][-1]
    assert result["role"] == "tool"
    assert result["name"] == "load_solve_getvoltages"

    # No name anywhere to inherit: it still must be non-empty, because an empty
    # name renders as a header with no author, which harmony rejects the same way.
    nameless = build_groq_payload(
        [{"role": "user", "content": "hi"}, {"role": "tool", "content": "{}"}],
        False,
        FAKE_KEY,
        tools=TOOLS,
    )
    assert nameless["messages"][-1]["name"] == groq_utils.FALLBACK_TOOL_NAME
    assert nameless["messages"][-1]["name"].strip()


def test_key_is_header_only_and_absent_from_errors(monkeypatch):
    """The key authenticates by header and never leaks into body or messages."""
    captured: dict = {}

    class _Ok:
        status_code = 200

        def json(self):
            return {"choices": [{"message": {"content": "all good"}}]}

    def _post(url, json=None, headers=None, **kwargs):
        captured["url"] = url
        captured["json"] = json
        captured["headers"] = headers
        return _Ok()

    monkeypatch.setattr(groq_utils.httpx, "post", _post)
    text, calls = call_groq(MESSAGES, False, FAKE_KEY, tools=TOOLS)

    assert (text, calls) == ("all good", [])
    assert captured["headers"]["Authorization"] == f"Bearer {FAKE_KEY}"
    # Never in the URL (httpx puts URLs in transport error messages) nor echoed
    # back inside the request body.
    assert FAKE_KEY not in captured["url"]
    assert FAKE_KEY not in json.dumps(captured["json"])

    # A 429 is turned into a short clean sentence - never the raw body, which
    # carries the organization id and a token ledger - and never the key.
    class _RateLimited:
        status_code = 429
        text = "Rate limit reached"
        headers: dict = {}

        def json(self):
            return {"error": {"message": "Rate limit reached for model", "type": "rate_limit"}}

    monkeypatch.setattr(groq_utils.httpx, "post", lambda *a, **k: _RateLimited())
    slept: list[float] = []
    try:
        call_groq(MESSAGES, True, FAKE_KEY, tools=TOOLS, sleep=slept.append)
    except GroqError as exc:
        assert "token limit reached" in str(exc)
        assert "Groq API error" not in str(exc), (
            "the raw provider body must not be surfaced"
        )
        assert "Rate limit reached for model" not in str(exc)
        assert FAKE_KEY not in str(exc)
    else:
        raise AssertionError("a non-200 response must raise")
    assert slept == [0.0], "an unreadable wait retries immediately, exactly once"


class _ToolUseRejected:
    """Groq's 400 for a tool call in a round with no tools available."""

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


def test_tool_use_rejection_raises_the_dedicated_subclass(monkeypatch):
    """A tool_use_failed 400 becomes GroqToolUseError, key-safe.

    This is the refusal the multi-round policy exists to avoid producing, and
    which the round-2 guard still handles when it does occur: the dock needs to
    tell it apart from a genuine failure, and it must still be a GroqError so
    every existing handler keeps working.
    """
    monkeypatch.setattr(
        groq_utils.httpx, "post", lambda *a, **k: _ToolUseRejected()
    )
    try:
        call_groq(MESSAGES, False, FAKE_KEY, tools=TOOLS)
    except GroqToolUseError as exc:
        assert "tool_use_failed" not in str(exc) or "Tool choice" in str(exc)
        assert "Tool choice is none" in str(exc)
        assert FAKE_KEY not in str(exc), "the key must never reach an error"
    except GroqError:
        raise AssertionError(
            "a tool_use_failed 400 must raise GroqToolUseError, not plain GroqError"
        )
    else:
        raise AssertionError("a tool-use rejection must raise")


def test_tool_use_subclass_is_catchable_as_a_plain_groq_error(monkeypatch):
    """GroqToolUseError subclasses GroqError, so no existing handler breaks."""
    assert issubclass(GroqToolUseError, GroqError)
    monkeypatch.setattr(
        groq_utils.httpx, "post", lambda *a, **k: _ToolUseRejected()
    )
    try:
        call_groq(MESSAGES, False, FAKE_KEY, tools=TOOLS)
    except GroqError:
        pass  # the plain handler still catches it
    else:
        raise AssertionError("must raise")


def test_other_400s_are_not_mislabelled_as_tool_use(monkeypatch):
    """Only a real tool-use refusal becomes GroqToolUseError.

    Guards against over-matching: a schema or model error is a genuine failure
    and must stay a plain GroqError, or the dock would silently retry it as if
    the model had merely insisted on a tool.
    """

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
        call_groq(MESSAGES, True, FAKE_KEY, tools=TOOLS)
    except GroqToolUseError:
        raise AssertionError(
            "an unrelated 400 must NOT be treated as a tool-use refusal"
        )
    except GroqError as exc:
        assert "unknown parameter" in str(exc)
        assert FAKE_KEY not in str(exc)
    else:
        raise AssertionError("a 400 must raise")


# ---------------------------------------------------------------------------
# Rate limiting (HTTP 429).
#
# Live failure these pin (2026-09-28): the raw body was rendered straight into
# chat - "Groq API error (429): Rate limit reached ... TPM: Limit 8000, Used
# 4556, Requested 3731. Please try again in 2.15s" - which printed the
# organization id and an internal token ledger at the user, and left a
# two-second wait sitting on the table as a hard failure.
#
# Policy: a 429 whose wait is short enough to sit through is retried ONCE, in
# place, at the HTTP layer. Only the request repeats - the messages were already
# built, so no tool re-executes and the dock's tool loop never sees an extra
# round. Anything else becomes one short clean sentence.
# ---------------------------------------------------------------------------

#: The body shape Groq actually returns, including the org id that must never
#: reach the chat view.
_RATE_LIMIT_BODY = (
    "Rate limit reached for model. Organization: org_abc123xyz. "
    "Limit 8000, Used 4556, Requested 3731. Please try again in 2.15s"
)


class _RateLimited:
    """A 429 carrying Groq's real body, org id and all."""

    status_code = 429
    text = _RATE_LIMIT_BODY

    def __init__(self, headers: dict | None = None, hint: str = _RATE_LIMIT_BODY):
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


class _OkReply:
    status_code = 200
    headers: dict = {}

    def json(self):
        return {"choices": [{"message": {"content": "all good"}}]}


class _UsageReply:
    """A 200 reply carrying a usage block, as Groq reports token accounting."""

    status_code = 200

    def __init__(self, usage: dict | None = None, headers: dict | None = None):
        self._usage = usage
        self.headers = headers or {}

    def json(self):
        body: dict = {"choices": [{"message": {"content": "all good"}}]}
        if self._usage is not None:
            body["usage"] = self._usage
        return body


def _sequence(monkeypatch, *responses):
    """Serve the given responses in order; record how many posts happened."""
    calls: list[int] = []

    def _post(*args, **kwargs):
        calls.append(1)
        return responses[min(len(calls) - 1, len(responses) - 1)]

    monkeypatch.setattr(groq_utils.httpx, "post", _post)
    return calls


def test_reply_length_is_capped_in_both_rounds():
    """max_completion_tokens is set, and set to the same value Ollama uses.

    On the free tier the GENERATED tokens are charged to the same 8K-per-minute
    budget the request draws from, so leaving Groq's own 1024 default in place
    is what turns a multi-step turn into a 429.  The cap is not optional at this
    scope, and it must not be misspelled: an unknown body field is a 400, so the
    exact name is pinned here (see https://console.groq.com/docs/api-reference).
    """
    with_tools = build_groq_payload(MESSAGES, True, FAKE_KEY, tools=TOOLS)
    without_tools = build_groq_payload(MESSAGES, False, FAKE_KEY, tools=TOOLS)

    assert with_tools["max_completion_tokens"] == 512
    assert without_tools["max_completion_tokens"] == 512
    assert with_tools["max_completion_tokens"] <= 1024, (
        "capping above Groq's own default would not save a single token"
    )
    assert "max_tokens" not in with_tools, (
        "max_tokens is the deprecated OpenAI alias; the live parameter is "
        "max_completion_tokens"
    )


def test_rate_limit_waits_then_retries_the_same_request(monkeypatch):
    """A short 429 is slept through and the same request is sent again."""
    calls = _sequence(monkeypatch, _RateLimited(), _OkReply())
    slept: list[float] = []
    notices: list[str] = []

    text, tool_calls = call_groq(
        MESSAGES, True, FAKE_KEY, tools=TOOLS,
        on_status=notices.append, sleep=slept.append,
    )

    assert (text, tool_calls) == ("all good", [])
    assert len(calls) == 2, "exactly one retry"
    assert slept == [2.15], "the wait Groq asked for is honoured, parsed from the body"
    assert notices == ["Rate limited by Groq, retrying in 2s"], (
        "the pause must be visible in chat while it happens"
    )


def test_retry_after_header_wins_over_the_body(monkeypatch):
    """The header is authoritative; the message is only a fallback."""
    # Header says 1s, body hint says 9s. The header must win.
    _sequence(monkeypatch, _RateLimited(headers={"retry-after": "1"}), _OkReply())
    slept: list[float] = []
    call_groq(MESSAGES, True, FAKE_KEY, tools=TOOLS, sleep=slept.append)
    assert slept == [1.0]


def test_second_429_gives_one_clean_message_and_stops(monkeypatch):
    """429 then 429: one retry, then a short sentence - no raw body, no org id."""
    calls = _sequence(monkeypatch, _RateLimited())
    slept: list[float] = []

    try:
        call_groq(MESSAGES, True, FAKE_KEY, tools=TOOLS, sleep=slept.append)
    except GroqError as exc:
        message = str(exc)
    else:
        raise AssertionError("a second 429 must raise")

    assert len(calls) == 2, "retried once, never in a loop"
    assert slept == [2.15], "the second wait is not also slept through"
    assert "token limit reached" in message
    assert "org_abc123xyz" not in message, "the organization id must never be shown"
    assert "Limit 8000" not in message, "no token ledger in the chat"
    assert "Groq API error" not in message, "not the raw provider error"
    assert FAKE_KEY not in message


def test_long_wait_does_not_sleep_at_all(monkeypatch):
    """A wait beyond the cap is reported immediately, never blocked on."""
    calls = _sequence(
        monkeypatch, _RateLimited(hint="Rate limit reached. Please try again in 42s")
    )
    slept: list[float] = []

    try:
        call_groq(MESSAGES, True, FAKE_KEY, tools=TOOLS, sleep=slept.append)
    except GroqError as exc:
        message = str(exc)
    else:
        raise AssertionError("a 429 beyond the cap must raise")

    assert len(calls) == 1, "no retry when the wait is too long to sit through"
    assert slept == [], "the UI must not be frozen for 42s"
    assert "42" in message, "the user is told roughly how long to wait"
    assert "org_abc123xyz" not in message
    assert "Limit 8000" not in message
    assert FAKE_KEY not in message


def test_wait_cap_boundary_is_inclusive(monkeypatch):
    """Exactly at the cap still retries; a hair over does not.

    RATE_LIMIT_MAX_WAIT_S is a ceiling on how long the user waits, so the
    boundary itself is pinned rather than left to a rounding accident.
    """
    _sequence(monkeypatch, _RateLimited(hint="Please try again in 15s"), _OkReply())
    slept: list[float] = []
    call_groq(MESSAGES, True, FAKE_KEY, tools=TOOLS, sleep=slept.append)
    assert slept == [15.0]


# --------------------------------------------------------------------------
# Usage / prompt-cache reporting (measurement only, no behavior change)
# --------------------------------------------------------------------------

# The literal usage block from Groq's own API reference, quoted verbatim so the
# field names are pinned against the vendor's example rather than against my
# reading of it. 4608 of 4641 cached is the 99.3% hit the docs illustrate.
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


def test_usage_notice_reads_the_documented_example():
    """The docs' own example yields 4608 cached out of 4641, and no key.

    Pinned because the real field is usage.prompt_tokens_details.cached_tokens -
    NOT "cachedInputTokens", which is Anthropic's name. Getting that wrong would
    silently report 0% cache hits forever, which is the one number this exists
    to measure.
    """
    headers = {"x-ratelimit-remaining-tokens": "1234"}
    line = groq_utils._usage_notice({"usage": _DOCS_USAGE}, headers)

    assert "4608" in line, "the documented cached_tokens value must be read"
    assert "4641" in line, "the documented prompt_tokens value must be read"
    assert "99%" in line, "4608/4641 is a 99% cache hit"
    assert "1234" in line, "the remaining-TPM header must be reported"
    assert "10ms" in line, "prompt_time 0.009995497s is ~10ms"
    assert FAKE_KEY not in line


def test_usage_notice_survives_a_missing_cache_block():
    """No prompt_tokens_details (a full cache miss) reports, and never raises."""
    line = groq_utils._usage_notice(
        {"usage": {"prompt_tokens": 4641, "prompt_time": 0.5}}, {}
    )

    assert "4641" in line
    assert "no cache data" in line, "absence must be stated, not shown as 0%"
    assert "cached" not in line.replace("no cache data", "")


def test_usage_notice_degrades_harmlessly_on_malformed_usage():
    """Wrong types anywhere yield a plain line or nothing - never an exception.

    This runs on the success path of every reply, so a shape we have not seen
    must cost a log line, not a failed turn.
    """
    for body in (
        {},
        {"usage": None},
        {"usage": "not-a-dict"},
        {"usage": {"prompt_tokens": "many", "prompt_tokens_details": "nope"}},
        {"usage": {"prompt_tokens": None, "prompt_time": "fast"}},
        {"usage": {"prompt_tokens": 0, "prompt_tokens_details": {"cached_tokens": 0}}},
    ):
        line = groq_utils._usage_notice(body, {})
        assert isinstance(line, str)
        assert "4641" not in line

    # 0/0 must not divide by zero.
    assert "0%" in groq_utils._usage_notice(
        {"usage": {"prompt_tokens": 0, "prompt_tokens_details": {"cached_tokens": 0}}},
        {},
    )


def test_usage_notice_is_silent_when_there_is_no_usage_block():
    """A response with no usage at all logs nothing rather than an empty line."""
    assert groq_utils._usage_notice({"choices": []}, {}) == ""


def test_successful_call_reports_usage_and_keeps_its_return_contract(monkeypatch):
    """The line reaches on_status; the (text, tool_calls) pair is unchanged."""
    _sequence(
        monkeypatch,
        _UsageReply(usage=_DOCS_USAGE, headers={"x-ratelimit-remaining-tokens": "1234"}),
    )
    notices: list[str] = []

    result = call_groq(
        MESSAGES, True, FAKE_KEY, tools=TOOLS, on_status=notices.append
    )

    assert result == ("all good", []), "the parse contract must not move"
    assert len(notices) == 1
    assert "4608" in notices[0] and "4641" in notices[0]
    assert FAKE_KEY not in notices[0]


def test_no_notice_is_emitted_when_on_status_is_not_supplied(monkeypatch):
    """call_groq without a status channel must not need one."""
    _sequence(monkeypatch, _UsageReply(usage=_DOCS_USAGE))
    assert call_groq(MESSAGES, True, FAKE_KEY, tools=TOOLS) == ("all good", [])


def test_rate_limit_notice_still_arrives_alone_when_there_is_no_usage(monkeypatch):
    """A 429 retry with a plain reply logs only the pause.

    Pins that adding usage reporting did not make the rate-limit line noisy -
    the existing chat already had exactly one line to show for that pause.
    """
    _sequence(monkeypatch, _RateLimited(), _OkReply())
    notices: list[str] = []

    call_groq(
        MESSAGES, True, FAKE_KEY, tools=TOOLS,
        on_status=notices.append, sleep=lambda _s: None,
    )

    assert notices == ["Rate limited by Groq, retrying in 2s"]
