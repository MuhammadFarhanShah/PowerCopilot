"""Minimal Google Gemini provider for the AI assistant (testing-phase scaffold).

Mirrors the shape of tools/ollama_utils.py: build a request payload, make one
HTTP call, and translate the reply into the *same* (text, tool_calls) shape the
dock worker already consumes, so nothing downstream knows which provider
answered.  Tool EXECUTION is untouched - it still goes through
tools/ollama_utils.execute_session_tool() (AGENTS.md rule 1: one implementation).

Request/response shape verified against the current Google docs on 2026-09-27
(https://ai.google.dev/gemini-api/docs/function-calling and
https://ai.google.dev/api/rest/v1beta/models/generateContent):

    POST https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent
    x-goog-api-key: <key>            # header, NOT ?key= - see the note below

    {"contents":     [{"role": "user"|"model", "parts": [{"text": "..."}]}],
     "systemInstruction": {"parts": [{"text": "..."}]},
     "tools":        [{"functionDeclarations":
                       [{"name": ..., "description": ..., "parameters": {...}}]}],
     "generationConfig": {"temperature": 0.0}}

    -> {"candidates": [{"content": {"parts":
         [{"text": "..."} | {"functionCall": {"name": ..., "args": {...}}}]}}]}

Key handling (non-negotiable): the key is only ever read from the dock's
in-memory line edit and placed in the x-goog-api-key header.  It is never put in
the URL, the payload, a log record, an exception message, or a file.  The header
(rather than the ?key= query parameter the API also accepts) is what guarantees
this: httpx embeds the request URL in transport error messages, so a query
parameter would put the key into exception text that reaches the chat view.

Known simplification: this is a scaffold, not a hardened client.  Prior
assistant tool-call turns and tool results are replayed to Gemini as plain text
(a "model" turn with a functionCall part / a "user" turn carrying the result
JSON) instead of a matched functionCall/functionResponse pair, because this app
does not track Gemini function-call ids.

Out of scope by design: key persistence, a model picker, extra providers,
quota handling, and any "data goes to Google" confirmation UI.
"""
from __future__ import annotations

from typing import Any

import httpx

# Hardcoded on purpose: no Gemini model picker at this scope.  Verified current
# as of 2026-09-27 against https://ai.google.dev/gemini-api/docs/models and
# /docs/rate-limits: "Gemini 3.5 Flash-Lite" is a current GA Flash-Lite model,
# and is deliberately chosen over the newer 3.8 Flash for free-tier headroom
# during heavy testing - Google's rate-limits page budgets it at 500M
# batch-queued tokens/day on Tier 1 vs 400M for 3.8 Flash.  (Older strings that
# older examples still use are dead: gemini-2.0-flash and gemini-2.0-flash-lite
# are both marked "(Shut down)".)
GEMINI_MODEL = "gemini-3.5-flash-lite"
GEMINI_ENDPOINT = (
    "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
)
# Temperature 0 mirrors the Ollama path's pinned sampling (tools/ollama_utils.py
# DEFAULT_TEMPERATURE) so tool-call formatting stays reproducible.
GEMINI_TEMPERATURE = 0.0
# Shorter than the Ollama HTTP_TIMEOUT: a remote round trip has no cold model
# load to absorb, so 120 s is generous rather than absent.
GEMINI_TIMEOUT = 120.0
# Google's error body is {"error": {"code", "message", "status"}}; only the
# message is surfaced, and never the whole body, so a response can never spill
# an unexpected field into the chat view.
_MAX_ERROR_CHARS = 200


class GeminiError(RuntimeError):
    """A Gemini call failed.  Carries a message safe to show the user."""


def convert_ollama_tools_to_gemini(tools: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Translate the shared Ollama-shaped tool schemas into Gemini's tool form.

    The schemas themselves are NOT redefined here: the dock still obtains them
    from tools/ollama_utils.get_ollama_tools_for_session(), which reads the live
    MCPServer registrations.  This only reshapes
    {"type": "function", "function": {name, description, parameters}} into
    {"functionDeclarations": [{name, description, parameters}]}.
    """
    declarations = []
    for tool in tools or []:
        fn = tool.get("function") or tool
        name = fn.get("name")
        if not name:
            continue
        declarations.append(
            {
                "name": name,
                "description": fn.get("description") or "",
                "parameters": fn.get("parameters") or {"type": "object", "properties": {}},
            }
        )
    if not declarations:
        return []
    return [{"functionDeclarations": declarations}]


def _build_contents(
    messages: list[dict[str, Any]],
) -> tuple[str, list[dict[str, Any]]]:
    """Split an Ollama-style message list into Gemini systemInstruction + contents.

    Gemini's Content.role only accepts "user" and "model", so the dock's
    "system" turns become the request's systemInstruction field, "assistant"
    becomes "model", and a tool result becomes a "user" turn describing the
    result (see the module docstring for why it is not a functionResponse).
    Turns that end up with no text are dropped, since Gemini rejects a Content
    with an empty parts list.
    """
    system_chunks: list[str] = []
    contents: list[dict[str, Any]] = []

    for message in messages or []:
        role = message.get("role")
        text = (message.get("content") or "").strip()

        if role == "system":
            if text:
                system_chunks.append(text)
            continue

        if not text:
            continue

        if role == "tool":
            tool_name = message.get("tool_name") or "tool"
            text = f"Tool `{tool_name}` returned:\n{text}"

        contents.append(
            {"role": "model" if role == "assistant" else "user", "parts": [{"text": text}]}
        )

    return "\n\n".join(system_chunks), contents


def build_gemini_payload(
    messages: list[dict[str, Any]],
    tools_enabled: bool,
    api_key: str,
    *,
    tools: list[dict[str, Any]] | None = None,
    model: str = GEMINI_MODEL,
) -> dict[str, Any]:
    """Build the JSON body for models/{model}:generateContent.

    api_key is accepted so the caller can fail fast with a plain, actionable
    error before a request is attempted, and to keep the provider's credential
    on the same call as the payload it authorises.  It is deliberately NOT
    embedded in the returned body: Gemini authenticates by header (see
    call_gemini), and a key inside the payload would risk being echoed by an
    error response into the chat view.

    tools_enabled=False omits the "tools" field entirely.  With no tool
    declarations in the request the model has nothing to call, so the reply can
    only be text - this is the Gemini equivalent of Ollama's tools=[] and is how
    the dock's round-2 "tools withdrawn" step is expressed.
    """
    if not api_key:
        raise GeminiError("No Gemini API key provided.")

    system_text, contents = _build_contents(messages)
    if not contents:
        raise GeminiError("Cannot build a Gemini request: no user or tool content.")

    payload: dict[str, Any] = {
        "contents": contents,
        "generationConfig": {"temperature": GEMINI_TEMPERATURE},
    }
    if system_text:
        payload["systemInstruction"] = {"parts": [{"text": system_text}]}

    if tools_enabled:
        gemini_tools = convert_ollama_tools_to_gemini(tools or [])
        if gemini_tools:
            payload["tools"] = gemini_tools

    return payload


def parse_gemini_response(response_json: dict[str, Any]) -> tuple[str, list[dict[str, Any]]]:
    """Split a generateContent reply into (text, tool_calls).

    Returns the same tool-call shape tools/ollama_utils.extract_tool_calls()
    produces - a list of {"name", "arguments"} dicts - so the dock's tool loop is
    provider-agnostic.  Raises GeminiError when the body carries no candidates
    (a blocked or empty reply), which is a failure the user should see.
    """
    candidates = (response_json or {}).get("candidates") or []
    if not candidates:
        raise GeminiError("Gemini returned no candidates in the response.")

    parts = ((candidates[0].get("content") or {}).get("parts")) or []

    text_chunks: list[str] = []
    calls: list[dict[str, Any]] = []
    for part in parts:
        function_call = part.get("functionCall")
        if function_call and function_call.get("name"):
            calls.append(
                {
                    "name": function_call["name"],
                    "arguments": function_call.get("args") or {},
                }
            )
        elif part.get("text"):
            text_chunks.append(part["text"])

    return "".join(text_chunks), calls


def _error_summary(response: httpx.Response) -> str:
    """Google's {"error": {"message": ...}} as a short, safe one-liner."""
    message = ""
    try:
        body = response.json()
        message = ((body or {}).get("error") or {}).get("message") or ""
    except Exception:
        message = ""
    if not message:
        message = (response.text or "").strip()
    return message[:_MAX_ERROR_CHARS] or "no details returned"


def call_gemini(
    messages: list[dict[str, Any]],
    tools_enabled: bool,
    api_key: str,
    *,
    tools: list[dict[str, Any]] | None = None,
    model: str = GEMINI_MODEL,
    timeout: float = GEMINI_TIMEOUT,
) -> tuple[str, list[dict[str, Any]]]:
    """One non-streaming generateContent round trip -> (text, tool_calls).

    The response is delivered whole rather than streamed: the dock only ever
    displays a completed answer, so token-by-token streaming would add a second
    response path for no user-visible gain.  Every failure mode is raised as
    GeminiError carrying a plain message, which the dock renders through the
    same display path it already uses for Ollama failures.
    """
    payload = build_gemini_payload(
        messages, tools_enabled, api_key, tools=tools, model=model
    )

    try:
        response = httpx.post(
            GEMINI_ENDPOINT.format(model=model),
            json=payload,
            headers={"Content-Type": "application/json", "x-goog-api-key": api_key},
            timeout=timeout,
        )
    except httpx.ConnectError as exc:
        raise GeminiError("Could not reach the Gemini API (network error).") from exc
    except httpx.TimeoutException as exc:
        raise GeminiError(f"Gemini request timed out after {int(timeout)}s.") from exc
    except httpx.HTTPError as exc:
        raise GeminiError("Gemini request failed (network error).") from exc

    if response.status_code != 200:
        raise GeminiError(f"Gemini API error ({response.status_code}): {_error_summary(response)}")

    try:
        return parse_gemini_response(response.json())
    except GeminiError:
        raise
    except Exception as exc:
        raise GeminiError("Malformed response from the Gemini API.") from exc
