"""Minimal Groq provider for the AI assistant (testing-phase scaffold).

Delegates all OpenAI-compatible request/retry/parse/error/usage logic to the
shared client in tools/openai_compatible.py, driven by the GROQ_CONFIG below.
Groq contributes only its config: label, base URL, model constant, key getter,
rate-limit header, and redaction pattern.

The public surface (call_groq, build_groq_payload, parse_groq_response,
GroqError, GroqToolUseError, GROQ_MODEL, ...) is unchanged so every existing
Groq test passes unmodified.

Request/response shape verified against Groq's live docs on 2026-09-27
(https://console.groq.com/docs/api-reference, /docs/models, /docs/tool-use,
/docs/rate-limits):

    POST https://api.groq.com/openai/v1/chat/completions
    Authorization: Bearer <key>
    {"model": ..., "messages": [...], "tools": [...]}

    -> {"choices": [{"message": {"content": "...",
                                  "tool_calls": [{"id": "...",
                                                  "function": {"name": "...",
                                                               "arguments": "{...}"}}]}}]}

Tool EXECUTION is untouched - it goes through tools/ollama_utils.execute_session_tool()
(AGENTS.md rule 1).

Key handling (non-negotiable): the key is only ever read from the dock's
in-memory line edit and placed in the Authorization header.  It is never put in
the URL, the payload, a log record, an exception message, or a file.

Out of scope by design: key persistence and a model picker, and any
"data goes to a third party" confirmation UI.
"""
from __future__ import annotations

import httpx
import re
import time
from typing import Any, Callable

from tools.openai_compatible import (  # noqa: E402
    GroqError,
    GroqToolUseError,
    RATE_LIMIT_MAX_WAIT_S,
    TIMEOUT,
    MAX_COMPLETION_TOKENS,
    _MAX_ERROR_CHARS,
    _as_int,
    _error_code,
    _error_summary,
    _plain_words,
    _rate_limit_message,
    _rate_limit_wait_seconds,
    _usage_notice,
    build_payload,
    call_openai_compatible,
    parse_response,
    redact_secrets as _redact_secrets,
)

# Hardcoded on purpose: no model picker at this scope.  Verified 2026-09-27
# against https://console.groq.com/docs/models and /docs/rate-limits.
# openai/gpt-oss-120b is a *Production* model with real tool-calling support and
# is the strongest free-tier option: 30 RPM / 1K requests-per-day / 8K TPM /
# 200K tokens-per-day.  The obvious alternative, llama-3.3-70b-versatile, is
# listed as Enterprise with "Contact Sales" rate limits and does not appear in
# the free-plan table at all, so it would not be usable for this testing pass.
GROQ_MODEL = "openai/gpt-oss-120b"
GROQ_ENDPOINT = "https://api.groq.com/openai/v1/chat/completions"
# Deliberately NOT sending temperature. The Ollama path pins temperature=0 for
# reproducibility, but gpt-oss is a hybrid reasoning model whose hosted
# deployments commonly reject sampling parameters other than the default, and
# sending one risks a 400 on a parameter we do not need. Reproducibility is not
# worth an unverifiable failure mode at scaffold scope.
GROQ_TIMEOUT = 120.0
# Caps the reply length, and is NOT optional at this scope: unset, Groq applies
# its own 1024 default, and on the free tier the generated tokens are charged to
# the same 8K-per-minute budget the request itself draws from - so an unneeded
# long answer is what pushes a multi-step turn into a 429.  512 matches
# tools/ollama_utils.DEFAULT_NUM_PREDICT, so both providers cap the same and the
# longest real answer recorded in the benchmark (101 tokens) is nowhere near it.
# Groq's parameter name is max_completion_tokens (max_tokens is the deprecated
# OpenAI alias, see https://console.groq.com/docs/api-reference).
GROQ_MAX_COMPLETION_TOKENS = 512
RATE_LIMIT_MAX_WAIT_S = 15.0

# Name given to a tool message whose originating tool call cannot be resolved.
# Harmony renders a role="tool" message's name as its header and raises
# "Tools should have a name!" when it is absent, so something must be sent.
FALLBACK_TOOL_NAME = "tool"

#: What a secret is replaced with. Deliberately not a fragment of the original,
#: so nothing downstream can recover it by accident.
_REDACTED = "<hidden>"

#: A token that looks like a Groq key. Used to catch the case where the provider
#: echoes something key-shaped back that is not the exact string we hold - a
#: truncated key, a key from another environment, or one embedded in a URL.
_KEY_SHAPED = re.compile(r"gsk_[A-Za-z0-9_]+")


GROQ_CONFIG = None  # set below, after the exception classes exist


def _groq_key_getter() -> str:
    """The saved Groq key, or "" if none is saved."""
    from app.ai_settings import groq_api_key  # noqa: PLC0415

    return groq_api_key()


GROQ_CONFIG = None  # placeholder; assigned at module end


def _build_groq_config() -> Any:
    from tools.openai_compatible import ProviderConfig

    return ProviderConfig(
        label="Groq",
        base_url=GROQ_ENDPOINT,
        model=GROQ_MODEL,
        key_getter=_groq_key_getter,
        rate_limit_header="retry-after",
        rate_limit_hint_re=re.compile(r"try again in\s+([0-9]+(?:\.[0-9]+)?)\s*s", re.IGNORECASE),
        key_shaped_re=_KEY_SHAPED,
        error_404_hint=(
            "Change GROQ_MODEL near the top of tools/groq_utils.py to a model "
            "Groq currently lists, then try again."
        ),
    )


GROQ_CONFIG = _build_groq_config()


def redact_secrets(text: str, api_key: str = "") -> str:
    """Return `text` with anything key-shaped replaced by a marker.

    The ONE place a key is stripped before it can reach a chat message, a log
    record, a traceback or stdout. Every user-facing error string goes through
    it.

    Two rules, because either alone is insufficient:
      * the exact key we hold, replaced wherever it appears; and
      * ANY token shaped like `gsk_...`, so a partial echo cannot slip past.
    """
    return _redact_secrets(text, api_key, _KEY_SHAPED)


def build_groq_payload(
    messages: list[dict[str, Any]],
    tools_enabled: bool,
    api_key: str,
    *,
    tools: list[dict[str, Any]] | None = None,
    model: str = GROQ_MODEL,
) -> dict[str, Any]:
    """Build the JSON body for /openai/v1/chat/completions.

    api_key is accepted so the caller can fail fast with a plain error before a
    request is attempted, but is deliberately NOT embedded in the body: Groq
    authenticates by header (see call_groq), and a key inside the payload could
    be echoed back by an error response into the chat view.

    tools_enabled=False is the round-2 "withdraw the tools" switch: the tools
    array is omitted entirely, which is exactly how the Gemini payload
    expresses it (tools/gemini_utils.build_gemini_payload) - one mechanism for
    both cloud providers.  tool_choice is deliberately NEVER sent: sending
    tool_choice="none" here used to be described as a stronger guarantee, but
    live testing showed it turns the model's occasional stray tool call in the
    tools-less round into a hard 400 (code: tool_use_failed) instead of prose.
    A stray call that still slips through is caught by the provider-agnostic
    round-2 guard in app/ai_dock.AIAssistantWorker.run().
    """
    return build_payload(
        messages, tools_enabled, api_key, GROQ_CONFIG, tools=tools, model=model
    )


def parse_groq_response(response_json: dict[str, Any]) -> tuple[str, list[dict[str, Any]]]:
    """Split a chat completion into (text, tool_calls).

    Returns the same {"name", "arguments"} shape tools/ollama_utils
    .extract_tool_calls() produces, so the dock's tool loop is provider-agnostic.
    Groq returns function.arguments as a JSON string, so it is decoded back into
    the dict the shared execute_session_tool() dispatch expects.
    """
    return parse_response(response_json)


def call_groq(
    messages: list[dict[str, Any]],
    tools_enabled: bool,
    api_key: str,
    *,
    tools: list[dict[str, Any]] | None = None,
    model: str = GROQ_MODEL,
    timeout: float = GROQ_TIMEOUT,
    on_status: Callable[[str], None] | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> tuple[str, list[dict[str, Any]]]:
    """One non-streaming chat completion -> (text, tool_calls).

    Non-streaming for the same reason as the Gemini client: the dock only ever
    shows a finished answer, so streaming would add a second response path for
    no gain. Every failure becomes a GroqError carrying a plain message, which
    the dock renders through the same display path used for Ollama failures.

    A 429 is retried ONCE, in place, when the wait Groq asked for is at most
    RATE_LIMIT_MAX_WAIT_S. Only the HTTP request is repeated: the messages are
    already built, so no tool is re-executed and the caller's loop never sees a
    second round - which is what keeps a rate limit from being counted as a
    tool failure. on_status reports the wait so the dock can show it; sleep is
    injectable so the tests never actually wait.

    A successful reply additionally emits a one-line usage/cache report on the
    same on_status channel, so the prompt-cache hit rate can be measured from
    real use instead of assumed (see _usage_notice). It is emitted only when the
    response carries a usage block, and it can never affect the returned
    (text, tool_calls) pair.
    """
    return call_openai_compatible(
        messages,
        tools_enabled,
        api_key,
        GROQ_CONFIG,
        tools=tools,
        model=model,
        timeout=timeout,
        on_status=on_status,
        sleep=sleep,
    )


# Module-level aliases kept for backward compatibility with existing tests and
# callers that reach into groq_utils for shared helpers.
_error_code = _error_code
_rate_limit_wait_seconds = _rate_limit_wait_seconds
_rate_limit_message = _rate_limit_message
_error_summary = _error_summary
_plain_words = _plain_words
_as_int = _as_int
_usage_notice = _usage_notice
