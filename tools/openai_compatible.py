"""Shared OpenAI-compatible chat client for cloud providers.

Driven by a small ProviderConfig per provider. Groq and Mistral share the
request/retry/parse/error/usage logic; each provider contributes only its
config (label, base URL, model, key getter, rate-limit header, quirk flags).

Tool EXECUTION is untouched - it goes through tools/ollama_utils.execute_session_tool()
(AGENTS.md rule 1: one capability, one implementation).
"""

from __future__ import annotations

import json
import re
import string
import time
from dataclasses import dataclass
from typing import Any, Callable, Pattern

import httpx

_B62 = string.digits + string.ascii_letters  # 0-9a-zA-Z, 62 chars

#: A rate-limit wait up to this long is sat through and the SAME request is
#: sent again automatically. Only a wait beyond it is reported for a manual
#: resend: sleeping longer than a whole rate-limit window to save one turn is
#: worse than saying so.
RATE_LIMIT_MAX_WAIT_S = 15.0

#: Caps the reply length for BOTH rounds. Generated tokens are charged to the
#: same per-minute budget the request draws from, so an unneeded long answer is
#: what pushes a multi-step turn into a 429.
MAX_COMPLETION_TOKENS = 512

#: Timeout for the HTTP request.
TIMEOUT = 120.0

#: Only the API's own message is surfaced, truncated: a full body could contain
#: fields we have not anticipated, and error text is rendered into chat.
_MAX_ERROR_CHARS = 300

#: What a secret is replaced with. Deliberately not a fragment of the original.
_REDACTED = "<hidden>"

#: Name given to a tool message whose originating tool call cannot be resolved.
#: Some renderers (Groq's harmony) raise "Tools should have a name!" when the
#: name is absent, so something must be sent.
FALLBACK_TOOL_NAME = "tool"

# Phrase a provider uses when it rejects a generation because the model called a
# tool in a round with none available.
_TOOL_USE_TEXT = "Tool choice is none"
_TOOL_USE_CODE = "tool_use_failed"


@dataclass(frozen=True)
class ProviderConfig:
    """One provider's configuration for the shared OpenAI-compatible client."""

    label: str
    """Human-readable provider name, used in user-facing messages."""

    base_url: str
    """Chat completions endpoint."""

    model: str
    """Hardcoded model name; no model picker at this scope."""

    key_getter: Callable[[], str]
    """Returns the saved API key, or "" when none is saved."""

    # --- quirk flags (applied only when True, never mutating stored history) ---
    normalize_tool_call_ids: bool = False
    """Remap tool_call_ids to provider-valid shapes (Mistral: ^[a-zA-Z0-9]{9}$)."""

    fix_message_ordering: bool = False
    """Insert assistant bridges where the provider rejects adjacent turns."""

    # --- rate limiting ---
    rate_limit_header: str = "retry-after"
    """Header name for the wait-in-seconds hint on HTTP 429."""

    rate_limit_hint_re: Pattern[str] | None = None
    """Regex to extract wait seconds from the error body when the header is absent."""

    # --- redaction ---
    key_shaped_re: Pattern[str] | None = None
    """Regex for key-shaped tokens to redact in addition to the exact key."""

    # --- error messages ---
    error_404_hint: str | None = None
    """Format string appended to the 404 (retired model) message."""


def redact_secrets(
    text: str,
    api_key: str = "",
    key_shaped_re: Pattern[str] | None = None,
) -> str:
    """Return `text` with anything key-shaped replaced by a marker.

    Two rules:
      * the exact key we hold, replaced wherever it appears; and
      * ANY token shaped like a provider key, so a partial echo cannot slip past.
    """
    if not text:
        return text
    if api_key:
        text = text.replace(api_key, _REDACTED)
    if key_shaped_re is not None:
        text = key_shaped_re.sub(_REDACTED, text)
    return text


def _base62(n: int, width: int = 9) -> str:
    """Encode a non-negative integer in base62, zero-padded to `width` chars."""
    chars: list[str] = []
    while n > 0:
        n, r = divmod(n, 62)
        chars.append(_B62[r])
    return "".join(reversed(chars)).rjust(width, _B62[0])[:width]


def _build_messages_base(
    messages: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Normalize the dock's message list into OpenAI's exact chat shape.

    Role names are already the OpenAI ones. This fixes three mismatches:
      * function.arguments must be a JSON string; the dock stores a dict.
      * tool results must reference the tool_call they answer (matched BY ID).
      * every tool message must carry a non-empty "name".

    The name is resolved: the tool message's own tool_name wins, otherwise the
    name is looked up from the tool call it answers, and otherwise
    FALLBACK_TOOL_NAME is used.
    """
    out: list[dict[str, Any]] = []
    pending: list[str] = []
    call_names: dict[str, str] = {}
    counter = 0

    for message in messages or []:
        role = message.get("role")
        content = message.get("content") or ""

        if role == "assistant" and message.get("tool_calls"):
            calls = []
            for call in message["tool_calls"]:
                fn = call.get("function") or {}
                arguments = fn.get("arguments")
                if not isinstance(arguments, str):
                    arguments = json.dumps(arguments or {})
                call_id = call.get("id") or f"call_{counter}"
                counter += 1
                pending.append(call_id)
                call_names[call_id] = fn.get("name") or FALLBACK_TOOL_NAME
                calls.append(
                    {
                        "id": call_id,
                        "type": "function",
                        "function": {
                            "name": call_names[call_id],
                            "arguments": arguments,
                        },
                    }
                )
            out.append({"role": "assistant", "content": content, "tool_calls": calls})
            continue

        if role == "tool":
            call_id = message.get("tool_call_id")
            if not call_id:
                call_id = pending.pop(0) if pending else f"call_{counter}"
                counter += 1
            name = (
                message.get("tool_name")
                or call_names.get(call_id)
                or FALLBACK_TOOL_NAME
            )
            out.append(
                {
                    "role": "tool",
                    "tool_call_id": call_id,
                    "name": name,
                    "content": content,
                }
            )
            continue

        # system / user turns pass through untouched. An empty turn is dropped.
        if not content.strip():
            continue
        out.append({"role": role or "user", "content": content})

    return out


def _normalize_tool_call_ids(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Remap every assistant tool_call id to a distinct 9-char alphanumeric id.

    Mistral requires tool_call_ids matching ^[a-zA-Z0-9]{9}$ and rejects a
    request with 400 "Unexpected tool call id ... in tool results" (code 3230)
    when a tool result does not follow the assistant turn that asked for it.

    Numbering starts at one so the first id is "000000001" - never the
    all-zeros "000000000" Mistral treats as unexpected.

    The mapping is built from assistant tool_call ids only (the source of
    truth); tool messages whose id has no matching assistant call are orphans
    and are dropped, because a normalized id with no backing assistant call
    makes Mistral return 400 code 3230.  A tool message is also dropped when
    its id matches an earlier assistant call but not the assistant turn
    immediately before it: Mistral wants each answer right after its call.

    Applied only when the provider requires it.  Done as a post-processing
    transform on the outbound request only - the stored conversation history
    is never mutated.
    """
    # First pass: collect assistant tool_call ids (source of truth).
    assistant_call_ids: list[str] = []
    for message in messages:
        if message.get("role") == "assistant":
            for call in message.get("tool_calls") or []:
                call_id = call.get("id")
                if call_id:
                    assistant_call_ids.append(call_id)

    # Build mapping from assistant call ids only (sorted, sequential base62,
    # starting at one so "000000000" is never emitted).
    mapping: dict[str, str] = {}
    for i, raw_id in enumerate(sorted(set(assistant_call_ids)), start=1):
        mapping[raw_id] = _base62(i)

    # Second pass: normalize assistant call ids.  Keep a tool message only
    # when its id answers a call from the assistant turn immediately before
    # it (tracked in `pending`); every other tool message is an orphan and
    # is dropped.  When there are no assistant calls at all, every tool
    # message is an orphan - dropped.
    out: list[dict[str, Any]] = []
    pending: set[str] = set()
    for message in messages:
        m = dict(message)
        role = m.get("role")
        if role == "assistant":
            calls = []
            pending = set()
            for call in m.get("tool_calls") or []:
                c = dict(call)
                call_id = c.get("id")
                if call_id and call_id in mapping:
                    c["id"] = mapping[call_id]
                    pending.add(c["id"])
                calls.append(c)
            m["tool_calls"] = calls
            out.append(m)
        elif role == "tool":
            call_id = m.get("tool_call_id")
            if call_id and call_id in mapping:
                m["tool_call_id"] = mapping[call_id]
                call_id = m["tool_call_id"]
            if call_id in pending:
                pending.discard(call_id)
                out.append(m)
            # else: orphan tool message - dropped, it has no matching
            # assistant call in the turn immediately before it
        else:
            pending = set()
            out.append(m)

    return out


def _fix_message_ordering(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Insert an assistant bridge where a user message directly follows a tool message.

    Some providers reject the [tool, user] adjacency. A minimal assistant
    turn with empty content breaks the pattern without changing any other turn.
    Applied only to the outbound request; stored history is never mutated.
    """
    out: list[dict[str, Any]] = []
    for message in messages or []:
        if (
            out
            and out[-1].get("role") == "tool"
            and message.get("role") == "user"
        ):
            out.append({"role": "assistant", "content": ""})
        out.append(dict(message))
    return out


def _build_messages(
    messages: list[dict[str, Any]], config: ProviderConfig
) -> list[dict[str, Any]]:
    """Build OpenAI-compatible messages, then apply provider quirks."""
    out = _build_messages_base(messages)
    if config.normalize_tool_call_ids:
        out = _normalize_tool_call_ids(out)
    if config.fix_message_ordering:
        out = _fix_message_ordering(out)
    return out


def build_payload(
    messages: list[dict[str, Any]],
    tools_enabled: bool,
    api_key: str,
    config: ProviderConfig,
    *,
    tools: list[dict[str, Any]] | None = None,
    model: str | None = None,
) -> dict[str, Any]:
    """Build the JSON body for the provider's chat completions endpoint.

    api_key is accepted so the caller can fail fast before a request is
    attempted, but is deliberately NOT embedded in the body: authentication is
    by header (see call_openai_compatible).
    """
    if not api_key:
        raise GroqError(f"No {config.label} API key provided.")

    chat_messages = _build_messages(messages, config)
    if not chat_messages:
        raise GroqError(f"Cannot build a {config.label} request: no user or tool content.")

    model_name = model or config.model

    payload: dict[str, Any] = {
        "model": model_name,
        "messages": chat_messages,
        "max_completion_tokens": MAX_COMPLETION_TOKENS,
        "parallel_tool_calls": False,
    }

    if tools_enabled and tools:
        payload["tools"] = tools

    return payload


def parse_response(response_json: dict[str, Any]) -> tuple[str, list[dict[str, Any]]]:
    """Split a chat completion into (text, tool_calls).

    Returns the same {"name", "arguments"} shape the shared tool dispatch
    expects. function.arguments is decoded from a JSON string back into a dict.
    """
    choices = (response_json or {}).get("choices") or []
    if not choices:
        raise GroqError("The provider returned no choices in the response.")

    message = choices[0].get("message") or {}

    calls: list[dict[str, Any]] = []
    for call in message.get("tool_calls") or []:
        fn = call.get("function") or {}
        name = fn.get("name")
        if not name:
            raise GroqError(
                "A tool call has no function name, so the app cannot tell "
                "which circuit tool to run. The turn was stopped."
            )
        arguments = fn.get("arguments")
        if isinstance(arguments, str):
            try:
                arguments = json.loads(arguments) if arguments.strip() else {}
            except ValueError:
                arguments = {}
        calls.append({"name": name, "arguments": arguments or {}})

    return message.get("content") or "", calls


def _error_code(response: httpx.Response) -> str:
    """The provider's structured {"error": {"code": ...}} value, or "" when absent."""
    try:
        body = response.json()
    except Exception:
        return ""
    return str(((body or {}).get("error") or {}).get("code") or "").strip()


def _rate_limit_wait_seconds(response: httpx.Response, config: ProviderConfig) -> float:
    """Seconds the provider asked us to wait: the header, else the body hint.

    Returns 0.0 when neither can be read, so the caller retries immediately.
    """
    try:
        header = str(response.headers.get(config.rate_limit_header, "") or "").strip()
    except Exception:
        header = ""
    if header:
        try:
            return max(0.0, float(header))
        except ValueError:
            pass
    if config.rate_limit_hint_re is not None:
        try:
            message = str(((response.json() or {}).get("error") or {}).get("message") or "")
        except Exception:
            message = ""
        match = config.rate_limit_hint_re.search(message)
        if match:
            try:
                return max(0.0, float(match.group(1)))
            except ValueError:
                return 0.0
    return 0.0


def _rate_limit_message(wait_seconds: float, label: str) -> str:
    """A short, clean rate-limit sentence: no body, no organization id, no key."""
    if wait_seconds > 0:
        return (
            f"{label} per-minute token limit reached. Wait about "
            f"{int(round(wait_seconds))}s and resend."
        )
    return f"{label} per-minute token limit reached. Wait about a minute and resend."


def _error_summary(
    response: httpx.Response,
    api_key: str = "",
    config: ProviderConfig | None = None,
) -> str:
    """The provider's {"error": {"message": ...}} as a short, safe one-liner.

    The provider's body is redacted before anything else sees it.
    """
    message = ""
    try:
        body = response.json()
        message = ((body or {}).get("error") or {}).get("message") or ""
    except Exception:
        message = ""
    if not message:
        message = (response.text or "").strip()
    key_shaped_re = config.key_shaped_re if config is not None else None
    return redact_secrets(message[:_MAX_ERROR_CHARS], api_key, key_shaped_re) or (
        "no details returned")


def _plain_words(
    response: httpx.Response,
    summary: str,
    model: str,
    config: ProviderConfig,
) -> str | None:
    """A short, actionable sentence for the failures a user can actually fix.

    Returns None for anything not listed, so the caller falls back to the
    provider's own words.
    """
    status = response.status_code
    code = _error_code(response)
    label = config.label

    if status == 401:
        return (
            f"{label} rejected the API key (401). The saved key is wrong or has "
            f"been revoked. Enter a new one in Options > Edit AI API Key..."
        )
    if status == 404:
        hint = config.error_404_hint or (
            f"Change the {label} model constant to a model {label} currently "
            f"lists, then try again."
        )
        return (
            f"{label} does not know the model '{model}' any more (404). It may "
            f"have been retired. {hint}"
        )
    if status == 429:
        return _rate_limit_message(_rate_limit_wait_seconds(response, config), label)
    if status == 400 and code in ("invalid_request", "invalid_tools", "invalid_tool_schema"):
        return (
            f"{label} rejected the request as malformed (400): the model or its "
            f"tool descriptions were not accepted. Details: {summary}"
        )
    return None


def _as_int(value: Any) -> int | None:
    """Coerce a JSON scalar to int, or None when it is absent or unusable."""
    if isinstance(value, bool) or value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _usage_notice(body: Any, headers: Any, label: str = "Groq") -> str:
    """One line about what the request actually cost, or "" when unknowable."""
    usage = (body or {}).get("usage")
    if not isinstance(usage, dict):
        return ""

    prompt_tokens = _as_int(usage.get("prompt_tokens"))
    prompt_time = usage.get("prompt_time")
    details = usage.get("prompt_tokens_details")
    cached = (
        _as_int(details.get("cached_tokens"))
        if isinstance(details, dict)
        else None
    )

    try:
        remaining = headers.get("x-ratelimit-remaining-tokens")
    except Exception:
        remaining = None
    remaining = _as_int(remaining)

    parts: list[str] = []
    if prompt_tokens is not None:
        if cached is None:
            parts.append(f"{prompt_tokens} prompt tokens, no cache data")
        else:
            share = (
                int(round(100.0 * cached / prompt_tokens)) if prompt_tokens > 0 else 0
            )
            parts.append(f"{prompt_tokens} prompt tokens, {cached} cached ({share}%)")
    else:
        parts.append("token counts not reported")

    if isinstance(prompt_time, (int, float)) and not isinstance(prompt_time, bool):
        parts.append(f"{float(prompt_time) * 1000:.0f}ms prompt time")

    if remaining is not None:
        parts.append(f"{remaining} tokens left this minute")

    return f"{label} usage: " + ", ".join(parts)


def _message_skeleton(messages: list[dict[str, Any]]) -> str:
    """Redacted skeleton of outbound messages for error diagnostics.

    Includes only role, tool_call_id(s), and content length - never content
    text or keys. Safe to surface in error messages.
    """
    parts: list[str] = []
    for m in messages or []:
        role = m.get("role", "?")
        entry: dict[str, Any] = {"role": role}
        if role == "assistant":
            calls = m.get("tool_calls") or []
            entry["tool_call_ids"] = [c.get("id", "") for c in calls]
        elif role == "tool":
            entry["tool_call_id"] = m.get("tool_call_id", "")
        content = m.get("content") or ""
        entry["content_len"] = len(str(content))
        parts.append(json.dumps(entry, separators=(",", ":")))
    return "[" + ", ".join(parts) + "]"


class GroqError(RuntimeError):
    """A provider call failed. Carries a message safe to show the user."""


class GroqToolUseError(GroqError):
    """The provider rejected a generation because the model called a tool.

    A subclass, so every existing ``except GroqError`` keeps working.
    """


def call_openai_compatible(
    messages: list[dict[str, Any]],
    tools_enabled: bool,
    api_key: str,
    config: ProviderConfig,
    *,
    tools: list[dict[str, Any]] | None = None,
    model: str | None = None,
    timeout: float = TIMEOUT,
    on_status: Callable[[str], None] | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> tuple[str, list[dict[str, Any]]]:
    """One non-streaming chat completion -> (text, tool_calls).

    A 429 is retried ONCE, in place, when the wait is at most
    RATE_LIMIT_MAX_WAIT_S. on_status reports the wait; sleep is injectable so
    tests never actually wait.

    A successful reply additionally emits a one-line usage/cache report on the
    same on_status channel.
    """
    payload = build_payload(
        messages, tools_enabled, api_key, config, tools=tools, model=model
    )
    outbound_messages = payload.get("messages", [])
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {api_key}",
    }

    def _post() -> httpx.Response:
        return httpx.post(config.base_url, json=payload, headers=headers, timeout=timeout)

    try:
        response = _post()
        if response.status_code == 429:
            wait = _rate_limit_wait_seconds(response, config)
            if wait > RATE_LIMIT_MAX_WAIT_S:
                raise GroqError(_rate_limit_message(wait, config.label))
            if on_status is not None:
                on_status(
                    f"Rate limited by {config.label}, retrying in "
                    f"{int(round(wait))}s"
                )
            sleep(wait)
            response = _post()
            if response.status_code == 429:
                raise GroqError(
                    _rate_limit_message(
                        _rate_limit_wait_seconds(response, config), config.label
                    )
                )
    except httpx.ConnectError as exc:
        raise GroqError(f"Could not reach the {config.label} API (network error).") from exc
    except httpx.TimeoutException as exc:
        raise GroqError(f"{config.label} request timed out after {int(timeout)}s.") from exc
    except httpx.HTTPError as exc:
        raise GroqError(f"{config.label} request failed (network error).") from exc

    if response.status_code != 200:
        summary = _error_summary(response, api_key, config)
        if _error_code(response) == _TOOL_USE_CODE or _TOOL_USE_TEXT in summary:
            raise GroqToolUseError(
                redact_secrets(
                    f"{config.label} API error ({response.status_code}): {summary}",
                    api_key,
                    config.key_shaped_re,
                )
            )
        plain = _plain_words(response, summary, model or config.model, config)
        error_msg = plain or f"{config.label} API error ({response.status_code}): {summary}"
        # For Mistral 400s, include a redacted message skeleton (role + tool ids
        # + content length only - no content, no keys) so future failures are
        # diagnosable without live calls.
        if config.label == "Mistral" and response.status_code == 400:
            error_msg += (
                f" | outbound messages: {_message_skeleton(outbound_messages)}"
            )
        raise GroqError(
            redact_secrets(error_msg, api_key, config.key_shaped_re)
        )

    try:
        body = response.json()
    except Exception as exc:
        raise GroqError("Malformed response from the API.") from exc

    if on_status is not None:
        notice = _usage_notice(body, response.headers, config.label)
        if notice:
            on_status(notice)

    try:
        return parse_response(body)
    except GroqError:
        raise
    except Exception as exc:
        raise GroqError("Malformed response from the API.") from exc


# --- Mistral provider config -------------------------------------------------

# Hardcoded on purpose: no model picker at this scope.  Mistral's small model
# is the cheapest free-tier option with real tool-calling support.
MISTRAL_MODEL = "ministral-14b-2512"
MISTRAL_ENDPOINT = "https://api.mistral.ai/v1/chat/completions"


def _mistral_key_getter() -> str:
    """The saved Mistral key, or "" if none is saved.

    Imported lazily so tools/openai_compatible.py can be imported without
    app/ai_settings.py having a Mistral key getter yet.
    """
    from app.ai_settings import mistral_api_key  # noqa: PLC0415

    return mistral_api_key()


# Mistral API keys are alphanumeric; redact any key-shaped token in addition
# to the exact key we hold, so a partial or foreign key cannot slip through.
_MISTRAL_KEY_SHAPED = re.compile(r"[A-Za-z0-9]{20,}")

MISTRAL_CONFIG = ProviderConfig(
    label="Mistral",
    base_url=MISTRAL_ENDPOINT,
    model=MISTRAL_MODEL,
    key_getter=_mistral_key_getter,
    # Mistral requires tool_call_ids matching ^[a-zA-Z0-9]{9}$ and rejects a
    # user message directly after a tool message; both quirks are applied only
    # to the outbound request (never mutating stored history).
    normalize_tool_call_ids=True,
    fix_message_ordering=True,
    rate_limit_header="retry-after",
    key_shaped_re=_MISTRAL_KEY_SHAPED,
    error_404_hint=(
        "Change MISTRAL_MODEL near the top of tools/openai_compatible.py to a "
        "model Mistral currently lists, then try again."
    ),
)

