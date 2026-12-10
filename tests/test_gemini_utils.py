"""Hermetic tests for the minimal Gemini provider (tools/gemini_utils.py).

Same hermetic pattern as the 5d model-selector tests: httpx.post is monkeypatched,
so nothing here touches the network and no API key is required or stored.

What these pin:
1. build_gemini_payload() with tools_enabled=False omits "tools" entirely - the
   mechanism that forces a text-only round 2 in place of Ollama's tools=[],
2. with tools enabled, the SHARED Ollama tool schemas are translated into
   Gemini's functionDeclarations shape rather than redefined,
3. parse_gemini_response() returns the same {"name", "arguments"} tool-call shape
   tools/ollama_utils.extract_tool_calls() produces, so the dock loop is
   provider-agnostic,
4. the API key travels in the x-goog-api-key header only - never in the URL or
   the payload body - and never appears in an error message.

No live-Gemini test is added at this scope (docs/PROGRESS.md).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import tools.gemini_utils as gemini_utils  # noqa: E402
from tools.gemini_utils import (  # noqa: E402
    GEMINI_MODEL,
    GeminiError,
    build_gemini_payload,
    call_gemini,
    parse_gemini_response,
)

# A dummy value, never a real credential.
FAKE_KEY = "test-key-not-a-credential"

# A realistic message list in the dock's own shape (system + session context +
# user), plus the shared Ollama-shaped tool schema.
MESSAGES = [
    {"role": "system", "content": "SYSTEM PROMPT"},
    {"role": "system", "content": "A circuit is currently loaded."},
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


def test_tools_are_omitted_when_disabled():
    """tools_enabled=False must drop the field, not send an empty list."""
    with_tools = build_gemini_payload(MESSAGES, True, FAKE_KEY, tools=TOOLS)
    without_tools = build_gemini_payload(MESSAGES, False, FAKE_KEY, tools=TOOLS)

    assert "tools" in with_tools
    assert "tools" not in without_tools, (
        "round 2 relies on the tools field being absent, not empty"
    )

    # The system turns are hoisted into systemInstruction; only user content
    # remains in contents, because Gemini's role enum has no "system".
    assert without_tools["systemInstruction"]["parts"][0]["text"].startswith("SYSTEM PROMPT")
    assert [c["role"] for c in without_tools["contents"]] == ["user"]
    assert without_tools["contents"][0]["parts"][0]["text"] == "any problems with the circuit?"

    declarations = with_tools["tools"][0]["functionDeclarations"]
    assert declarations[0]["name"] == "load_solve_getvoltages"
    assert declarations[0]["description"] == "Load, solve and get voltages."


def test_parse_returns_the_shared_tool_call_shape():
    """A functionCall becomes the {"name", "arguments"} list the loop expects."""
    reply = {
        "candidates": [
            {
                "content": {
                    "parts": [
                        {
                            "functionCall": {
                                "name": "load_solve_getvoltages",
                                "args": {"circuit_name": "13Bus/IEEE13Nodeckt.dss"},
                            }
                        }
                    ]
                }
            }
        ]
    }
    text, calls = parse_gemini_response(reply)
    assert text == ""
    assert calls == [
        {
            "name": "load_solve_getvoltages",
            "arguments": {"circuit_name": "13Bus/IEEE13Nodeckt.dss"},
        }
    ]

    # A plain text reply has no calls, which is what round 2 must produce.
    text, calls = parse_gemini_response(
        {"candidates": [{"content": {"parts": [{"text": "No problems found."}]}}]}
    )
    assert (text, calls) == ("No problems found.", [])

    # A blocked/empty reply is a failure the user should see, not a silent "".
    try:
        parse_gemini_response({"candidates": []})
    except GeminiError as exc:
        assert FAKE_KEY not in str(exc)
    else:
        raise AssertionError("an empty candidate list must raise")


def test_call_gemini_sends_the_key_in_the_header_only(monkeypatch):
    """The key authenticates by header; it must not appear in URL or payload."""
    captured: dict = {}

    class _FakeResponse:
        status_code = 200

        def json(self):
            return {"candidates": [{"content": {"parts": [{"text": "all good"}]}}]}

    def _post(url, json=None, headers=None, **kwargs):
        captured["url"] = url
        captured["json"] = json
        captured["headers"] = headers
        return _FakeResponse()

    monkeypatch.setattr(gemini_utils.httpx, "post", _post)

    text, calls = call_gemini(MESSAGES, False, FAKE_KEY, tools=TOOLS)

    assert (text, calls) == ("all good", [])
    assert GEMINI_MODEL in captured["url"]
    assert captured["headers"]["x-goog-api-key"] == FAKE_KEY
    # The key must not be in the URL (httpx puts URLs in error messages) and
    # must not be echoed back inside the request body.
    assert FAKE_KEY not in captured["url"]
    assert FAKE_KEY not in json.dumps(captured["json"])
    assert "tools" not in captured["json"]


def test_error_message_never_contains_the_key(monkeypatch):
    """A failing call reports a plain message, with the key nowhere in it."""

    class _FailingResponse:
        status_code = 400
        text = "API key not valid"

        def json(self):
            return {
                "error": {
                    "code": 400,
                    "message": "API key not valid",
                    "status": "INVALID_ARGUMENT",
                }
            }

    monkeypatch.setattr(gemini_utils.httpx, "post", lambda *a, **k: _FailingResponse())

    try:
        call_gemini(MESSAGES, True, FAKE_KEY, tools=TOOLS)
    except GeminiError as exc:
        assert "Gemini API error (400)" in str(exc)
        assert FAKE_KEY not in str(exc)
    else:
        raise AssertionError("a non-200 response must raise")
