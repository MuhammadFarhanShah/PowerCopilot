"""Every way the Groq path can fail, and the plain-words message for each.

The live check (tools/groq_live_check.py) found the happy path works: the model
calls `load_solve_getvoltages` and the result is 16 buses with the lowest voltage
0.9608 pu at bus 611. These tests cover the OTHER outcomes, so that when one of
them happens live the user reads a sentence rather than a stack trace or a blank.

The failures pinned here, each with the HTTP shape that produces it:

| What went wrong | Status | What the user must see |
|---|---|---|
| bad or revoked key | 401 | the key is wrong, and where to enter a new one |
| model retired / unknown | 404 | the configured model is gone, and which line to edit |
| rate limited | 429 | wait and resend, without echoing the provider's body |
| malformed tool call | 400 | the model sent something unusable (not a key problem) |
| empty reply | 200, no text, no calls | a plain "no answer" sentence |
| not a provider | 200, not JSON | "Malformed response" |

No network: `httpx.post` is monkeypatched throughout, the same pattern as
tests/test_groq_utils.py.
"""
from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import pytest  # noqa: E402

import tools.groq_utils as groq_utils  # noqa: E402
from tools.groq_utils import GROQ_MODEL, GroqError, call_groq  # noqa: E402

FAKE_KEY = "gsk_fake_key_for_tests_never_sent_anywhere"


class _Response:
    """The minimum an httpx.Response needs to be read by call_groq."""

    def __init__(self, status_code: int, body: dict | None = None,
                 headers: dict | None = None) -> None:
        self.status_code = status_code
        self._body = body if body is not None else {}
        self.headers = headers or {}
        self.text = ""

    def json(self) -> dict:
        return self._body


def _post_returning(response: _Response):
    def _post(*args, **kwargs):
        return response
    return _post


def _chat() -> list[dict]:
    return [{"role": "user", "content": "hello"}]


def _no_sleep(seconds: float) -> None:
    """Stand-in for `time.sleep`, so a test never actually waits.

    `call_groq` takes `sleep` as an injectable parameter for exactly this, and its
    default is bound at import time - so patching `time.sleep` afterwards would
    NOT be seen. The parameter is the seam the code already provides.
    """


# ---------------------------------------------------------------------------
# 401 - the key is wrong or revoked.
# ---------------------------------------------------------------------------

def test_a_bad_key_says_the_key_is_wrong_and_where_to_fix_it(monkeypatch):
    """The single most likely first-run failure, and the most confusing if the
    message is just the provider's own body."""
    monkeypatch.setattr(
        groq_utils.httpx, "post",
        _post_returning(_Response(401, {"error": {
            "message": "Invalid API Key", "code": "invalid_api_key"}})),
    )
    with pytest.raises(GroqError) as caught:
        call_groq(_chat(), False, FAKE_KEY)
    message = str(caught.value)
    assert "401" in message
    assert "API key" in message or "API Key" in message
    # The message must tell the user what to DO, not only what happened.
    assert "Edit AI API Key" in message
    assert FAKE_KEY not in message, "the key must never appear in an error"


# ---------------------------------------------------------------------------
# 404 - the configured model has been retired, or never existed.
# ---------------------------------------------------------------------------

def test_a_retired_model_says_so_and_names_the_setting(monkeypatch):
    """A retired model looks like a network problem unless the message says
    otherwise. The user has to be told which line to edit."""
    monkeypatch.setattr(
        groq_utils.httpx, "post",
        _post_returning(_Response(404, {"error": {
            "message": "The model `openai/gpt-oss-120b` has been decommissioned",
            "code": "model_decommissioned"}})),
    )
    with pytest.raises(GroqError) as caught:
        call_groq(_chat(), False, FAKE_KEY)
    message = str(caught.value)
    assert "404" in message
    assert "GROQ_MODEL" in message, (
        "the message must name the constant to change"
    )
    assert "groq_utils.py" in message
    assert FAKE_KEY not in message


def test_an_unknown_model_name_says_the_model_is_not_available(monkeypatch):
    """A name Groq has never heard of is a different problem from a retired one,
    and the two need different actions."""
    monkeypatch.setattr(
        groq_utils.httpx, "post",
        _post_returning(_Response(404, {"error": {
            "message": "The model `no/such-model` does not exist",
            "code": "model_not_found"}})),
    )
    with pytest.raises(GroqError) as caught:
        call_groq(_chat(), False, FAKE_KEY, model="no/such-model")
    message = str(caught.value)
    assert "no/such-model" in message
    assert "GROQ_MODEL" in message
    assert FAKE_KEY not in message


# ---------------------------------------------------------------------------
# 429 - rate limited.
# ---------------------------------------------------------------------------

def test_a_rate_limit_that_is_too_long_to_wait_says_wait_a_moment(monkeypatch):
    """A wait longer than the policy allows must NOT freeze the UI. The message
    says to resend, and must not echo the provider's body: that text names the
    organization and prints the token ledger."""
    slept: list[float] = []
    body = {"error": {
        "message": ("Rate limit reached for tokens per min. Limit 12000, "
                    "requested 5000. Please try again in 45s. org id: org_abc123"),
        "code": "rate_limit_exceeded"}}
    response = _Response(429, body, headers={"retry-after": "45"})
    monkeypatch.setattr(
        groq_utils.httpx, "post", _post_returning(response)
    )
    with pytest.raises(GroqError) as caught:
        call_groq(_chat(), False, FAKE_KEY, sleep=lambda s: slept.append(s))
    message = str(caught.value)
    assert "limit reached" in message.lower()
    assert "resend" in message.lower()
    assert "org_abc123" not in message, (
        "the provider's body must not be echoed into the chat"
    )
    assert not slept, "a 45s wait must be reported, not sat through"


def test_a_short_rate_limit_is_waited_out_and_retried_once(monkeypatch):
    """The other half of the policy: a short wait IS worth sitting through, and
    the retry must happen exactly once."""
    responses = [
        _Response(429, {"error": {"message": "try again in 2s"}},
                  headers={"retry-after": "2"}),
        _Response(200, {"choices": [{"message": {
            "role": "assistant", "content": "here you go"}}]}),
    ]
    calls: list[int] = []

    def _post(*args, **kwargs):
        calls.append(1)
        return responses[min(len(calls) - 1, len(responses) - 1)]

    slept: list[float] = []
    monkeypatch.setattr(groq_utils.httpx, "post", _post)
    text, tool_calls = call_groq(_chat(), False, FAKE_KEY, sleep=lambda s: slept.append(s))
    assert "here you go" in text
    assert tool_calls == []
    assert len(calls) == 2, "exactly one retry"
    assert slept == [2.0], "it waited the time Groq asked for"
    assert FAKE_KEY not in text


# ---------------------------------------------------------------------------
# 400 - a malformed tool call.
# ---------------------------------------------------------------------------

def test_a_malformed_tool_call_is_not_reported_as_a_key_problem(monkeypatch):
    """The model sent something the app cannot use. That is the model's fault,
    not the user's, and the message should not blame the key."""
    monkeypatch.setattr(
        groq_utils.httpx, "post",
        _post_returning(_Response(400, {"error": {
            "message": "Invalid `tools[0].function.parameters`: not valid JSON",
            "code": "invalid_request"}})),
    )
    with pytest.raises(GroqError) as caught:
        call_groq(_chat(), True, FAKE_KEY)
    message = str(caught.value)
    assert "400" in message
    assert "API key" not in message.lower(), (
        "a malformed request must not be reported as a key problem"
    )
    assert FAKE_KEY not in message


def test_a_tool_call_with_no_function_name_is_reported_not_crashed(monkeypatch):
    """A response shaped like a tool call but missing its function name must
    become a clean error, never a KeyError out of the turn."""
    monkeypatch.setattr(
        groq_utils.httpx, "post",
        _post_returning(_Response(200, {"choices": [{"message": {
            "role": "assistant", "content": None,
            "tool_calls": [{"id": "call_1", "type": "function"}]}}]})),
    )
    with pytest.raises(GroqError) as caught:
        call_groq(_chat(), True, FAKE_KEY)
    assert "tool" in str(caught.value).lower()


# ---------------------------------------------------------------------------
# 200 but empty.
# ---------------------------------------------------------------------------

def test_an_empty_reply_leaves_a_sentence_not_a_blank_pane(monkeypatch):
    """A 200 with neither text nor tool calls is the silent-blank trap. The turn
    loop turns this into a message, so that constant is pinned here."""
    monkeypatch.setattr(
        groq_utils.httpx, "post",
        _post_returning(_Response(200, {"choices": [{"message": {
            "role": "assistant", "content": ""}}]})),
    )
    text, tool_calls = call_groq(_chat(), True, FAKE_KEY)
    assert text == ""
    assert tool_calls == []
    from app.ai_dock import ROUND2_NO_ANSWER_ERROR
    assert "no answer" in ROUND2_NO_ANSWER_ERROR.lower()
    assert "{" not in ROUND2_NO_ANSWER_ERROR, "no raw JSON in a user message"


def test_a_response_that_is_not_json_says_so(monkeypatch):
    """A proxy or captive portal answering 200 with HTML must not crash."""
    class _NotJson(_Response):
        def json(self) -> dict:
            raise ValueError("not json")

    monkeypatch.setattr(groq_utils.httpx, "post", _post_returning(_NotJson(200)))
    with pytest.raises(GroqError) as caught:
        call_groq(_chat(), False, FAKE_KEY)
    assert "Malformed" in str(caught.value)
    assert FAKE_KEY not in str(caught.value)


# ---------------------------------------------------------------------------
# Network failures.
# ---------------------------------------------------------------------------

def test_no_internet_says_it_could_not_reach_groq(monkeypatch):
    import httpx

    def _boom(*args, **kwargs):
        raise httpx.ConnectError("no route to host")

    monkeypatch.setattr(groq_utils.httpx, "post", _boom)
    with pytest.raises(GroqError) as caught:
        call_groq(_chat(), False, FAKE_KEY)
    assert "could not reach" in str(caught.value).lower()
    assert FAKE_KEY not in str(caught.value)


def test_a_timeout_says_how_long_it_waited(monkeypatch):
    import httpx

    def _boom(*args, **kwargs):
        raise httpx.TimeoutException("too slow")

    monkeypatch.setattr(groq_utils.httpx, "post", _boom)
    with pytest.raises(GroqError) as caught:
        call_groq(_chat(), False, FAKE_KEY, timeout=12.0)
    assert "timed out" in str(caught.value).lower()
    assert "12" in str(caught.value)


# ---------------------------------------------------------------------------
# The one guarantee that spans all of them.
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("status,body,headers", [
    (401, {"error": {"message": f"Invalid API Key: {FAKE_KEY}"}}, {}),
    (404, {"error": {"message": f"model retired, key {FAKE_KEY}"}}, {}),
    (429, {"error": {"message": f"rate limit for {FAKE_KEY}"}},
     {"retry-after": "45"}),
    (400, {"error": {"message": f"bad tools for {FAKE_KEY}",
                     "code": "invalid_request"}}, {}),
    (403, {"error": {"message": f"forbidden, key {FAKE_KEY}"}}, {}),
    (500, {"error": {"message": f"server error, key {FAKE_KEY}"}}, {}),
])
def test_no_failure_ever_leaks_the_key(monkeypatch, status, body, headers):
    """The one invariant across every failure above: the key never appears.

    The fake provider body now CONTAINS the key, which is the only version of
    this test that can fail. The old one fed bodies that happened not to contain
    it, so it asserted nothing - the review found 400, 403 and 500 echoing a key
    straight into the chat view.

    A `gsk_` lookalike is in the body too, so a partial or foreign key cannot
    slip past the exact-match rule.
    """
    lookalike = "gsk_NOTOURKEY_but_the_same_shape"
    body = _deep_replace_key(body, FAKE_KEY, lookalike)
    monkeypatch.setattr(
        groq_utils.httpx, "post",
        _post_returning(_Response(status, body, headers)),
    )
    with pytest.raises(GroqError) as caught:
        call_groq(_chat(), False, FAKE_KEY, sleep=_no_sleep)
    rendered = str(caught.value)
    cause = caught.value.__cause__
    if cause is not None:
        rendered += " " + repr(cause)
    assert FAKE_KEY not in rendered, f"the key leaked in the {status} path"
    assert lookalike not in rendered, (
        f"a key-shaped token leaked in the {status} path"
    )
    # 401 and 404 are answered from our own plain-words sentence, which never
    # includes the provider body at all, so there is nothing to redact and
    # nothing to mark. Every status that DOES surface the body must show the
    # marker, so a reader can tell something was removed.
    surfaces_the_body = status in (400, 403, 500)
    if surfaces_the_body:
        assert "<hidden>" in rendered, (
            f"the {status} message surfaces the provider body, so it must say a "
            f"secret was hidden: {rendered!r}"
        )


def _deep_replace_key(value, old: str, new: str):
    """Replace `old` with `new` anywhere in a nested structure."""
    if isinstance(value, str):
        return value.replace(old, new)
    if isinstance(value, dict):
        return {k: _deep_replace_key(v, old, new) for k, v in value.items()}
    if isinstance(value, list):
        return [_deep_replace_key(v, old, new) for v in value]
    return value


def test_redact_secrets_covers_the_exact_key_and_any_key_shaped_token():
    """The two rules, stated as tests, because either alone is insufficient."""
    key = "gsk_exact_key_value_123"
    assert groq_utils.redact_secrets(f"boom {key}", key) == "boom <hidden>"
    # A key we do NOT hold, e.g. from another environment, must go too.
    assert groq_utils.redact_secrets("boom gsk_someone_elses", key) == (
        "boom <hidden>")
    # Ordinary text is untouched.
    assert groq_utils.redact_secrets("nothing secret here", key) == (
        "nothing secret here")
    assert groq_utils.redact_secrets("", key) == ""


def test_a_key_never_reaches_the_chat_view_the_log_records_or_stdout(
    monkeypatch, capsys
):
    """End to end, through the real dock: the key must not surface anywhere.

    The unit test above covers the message. This one covers the places a message
    can escape to: the chat widget, a logging record, and stdout/stderr - which
    is why the review asked for all three.
    """
    import logging
    import os

    import app.ai_dock as ai_dock
    from PySide6.QtWidgets import QApplication

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    QApplication.instance() or QApplication([])

    records: list[logging.LogRecord] = []

    class _Capture(logging.Handler):
        def emit(self, record):
            records.append(record)

    root_logger = logging.getLogger()
    handler = _Capture()
    root_logger.addHandler(handler)
    old_level = root_logger.level
    root_logger.setLevel(logging.DEBUG)
    try:
        monkeypatch.setattr(
            groq_utils.httpx, "post",
            _post_returning(_Response(
                500, {"error": {"message": f"boom, key {FAKE_KEY}"}})),
        )
        from core.session import CircuitSession

        dock = ai_dock.AIDock(CircuitSession())
        messages: list[str] = []
        worker = ai_dock.AIAssistantWorker(
            session=dock._session, messages=[], tools_schema=[],
            provider=ai_dock.PROVIDER_GROQ, api_key=FAKE_KEY,
        )
        worker.error.connect(messages.append)
        try:
            worker._cloud_round([{"role": "user", "content": "hi"}], False)
        except Exception:  # noqa: BLE001 - the message is what matters
            pass

        chat = dock._chat_view.toPlainText()
        captured = capsys.readouterr()
        logged = " ".join(record.getMessage() for record in records)
    finally:
        root_logger.removeHandler(handler)
        root_logger.setLevel(old_level)

    assert FAKE_KEY not in chat, "the key reached the chat view"
    assert FAKE_KEY not in " ".join(messages), "the key reached an error signal"
    assert FAKE_KEY not in logged, "the key reached a log record"
    assert FAKE_KEY not in captured.out, "the key reached stdout"
    assert FAKE_KEY not in captured.err, "the key reached stderr"


def test_the_configured_model_is_a_real_name():
    """A guard against the failure this whole file exists for: the configured
    model being quietly retired. tools/groq_live_check.py checks that against the
    LIVE list; this pins only that the constant is set and shaped like a name."""
    assert GROQ_MODEL
    assert "/" in GROQ_MODEL, "Groq model names are namespaced, e.g. openai/gpt-oss-120b"
    assert " " not in GROQ_MODEL