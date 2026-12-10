"""What the AI can see right now: the five readiness states, and one short sentence.

The AI must always answer about the LATEST drawing, with no manual step. That needs
one decision made before every question, and this module is that decision. It is
pure: no Qt, no OpenDSS, no engine, no state of its own. Everything it knows arrives
as an argument, so there is exactly ONE implementation of "what can the AI see right
now" and it cannot drift from the window that asks it.

`app/ai_snapshot.py` is a different question - that one is about the snapshot FILE on
disk. This one is about the drawing in front of the user and the circuit the engine is
holding. One capability, one file (AGENTS.md rule 1).

Three callers, in this order:
  * `EditorWindow.before_turn()` - the gate: which state, and what do we do about it;
  * `EditorWindow._turn_context_sentence()` - the one sentence the model receives;
  * the status-bar indicator - which of the five short sentences to show.

The context sentence is deliberately cheap. It carries the circuit's own name, the bus
count and one state phrase - no circuit text, no voltages, no line definitions. The
model gets the detail from its own tools, which read the snapshot the app writes.
"""

from __future__ import annotations

from collections.abc import Sequence

#: Nothing is drawn at all. A question is still allowed; the sentence says so.
EMPTY = "empty"
#: The drawing has validator ERRORS, so it cannot be compiled. A question is blocked
#: and the problems are shown in plain words. Warnings never block (decision D3).
INVALID = "invalid"
#: The drawing's text is not what the AI's own copy holds, so the app compiles,
#: writes the snapshot and solves before the question goes out.
NEEDS_COMPILE = "needs_compile"
#: Compiled, and an AI tool has changed the engine since. The AI's fix is in the
#: engine and NOT in the drawing, so the app must NOT recompile - that would throw
#: the fix away silently.
READY_AI_MODIFIED = "ready_ai_modified"
#: Compiled, and nothing has touched the engine since. The cheap path: no compile,
#: no write, no solve, and no Message Log line at all.
READY = "ready"

#: The five states, in the order the checks run. `READY_AI_MODIFIED` is deliberately
#: before `READY`: the two mean the same drawing state and only the AI flag tells
#: them apart, so the more specific name has to be tested first.
STATE_ORDER = (EMPTY, INVALID, NEEDS_COMPILE, READY_AI_MODIFIED, READY)

#: Hard ceiling on the context sentence, in characters. Pre-registered, and pinned by
#: a test for every state. The owner asked for "one short sentence", so this is a
#: promise rather than a target: the sentence is trimmed to fit, never truncated
#: mid-word.
MAX_CONTEXT_CHARS = 400

# One plain phrase per state. Written for the model, not for the user: it says what
# the model may rely on, and nothing else. No circuit text, no electrical values.
_STATE_PHRASE = {
    EMPTY: "no circuit is drawn yet, so there is nothing to measure",
    INVALID: (
        "the drawing has problems that must be fixed before it can be measured, "
        "so nothing has been measured"
    ),
    NEEDS_COMPILE: (
        "the drawing is not compiled yet; the app compiles and solves it "
        "immediately before this answer, so the numbers below are fresh"
    ),
    READY: "the drawing is compiled and current",
    READY_AI_MODIFIED: (
        "the drawing is compiled and current, and the engine holds AI changes "
        "that are not in the drawing"
    ),
}

# What each state MEANS, in plain words. This is the tooltip text behind the short
# status-bar line, so the owner is never told "AI: drawing is behind the engine"
# with no explanation of what to do about it.
STATE_EXPLANATION = {
    EMPTY: "Nothing is drawn yet. Your next question is sent as it is.",
    INVALID: (
        "The drawing has errors, so it cannot be compiled. A question is not sent "
        "until they are fixed. Warnings are not errors and do not stop a question."
    ),
    NEEDS_COMPILE: (
        "Your drawing has changed since the AI's copy was taken. The app "
        "refreshes that copy by itself the moment you ask."
    ),
    READY: "The AI is looking at the drawing as it is now.",
    READY_AI_MODIFIED: (
        "An AI tool changed the engine after the drawing was compiled. The app "
        "keeps that change so your question is answered about it. Edit the "
        "drawing and the app compiles the drawing again, which discards it."
    ),
}


def readiness(
    *,
    script_text: str,
    compiled_text: str | None,
    ai_changed_engine: bool,
    problems: Sequence[str],
) -> str:
    """Which of the five states the drawing is in right now. Pure, and cheap.

    `problems` holds the validator's ERROR-severity messages only, already rendered
    as plain sentences by the caller. Warnings are not passed in and never block.

    `compiled_text` is the exact text last written to the AI's own file - the
    window's existing `_ai_snapshot_text` - and deliberately NOT "the text last
    compiled". Since F5 no longer publishes anything (decision D7) those are two
    different things, and keying on the snapshot is what keeps the automatic path
    honest about what the AI can actually read.

    The order of the checks is the whole contract. EMPTY and INVALID come first
    because nothing else is meaningful without a drawing to check. NEEDS_COMPILE
    comes before READY_AI_MODIFIED because a changed drawing is NEEDS_COMPILE no
    matter what an AI tool did earlier - recompiling is then the right thing, and
    the caller logs that the AI's change was discarded.
    """
    if not script_text.strip():
        return EMPTY
    if problems:
        return INVALID
    if compiled_text is None or compiled_text != script_text:
        return NEEDS_COMPILE
    if ai_changed_engine:
        return READY_AI_MODIFIED
    return READY


def turn_context_sentence(
    *,
    state: str,
    bus_count: int | None,
    circuit_name: str = "",
) -> str:
    """One short sentence for the model, at most MAX_CONTEXT_CHARS. Pure.

    Carries the circuit's own name, the bus count, and one state phrase. The bus
    count is the only number allowed, because the model needs it to tell a real
    answer from a stub; the name may of course contain its own digits. No circuit
    text and no electrical values ever appear here - the model's tools read those
    from the snapshot the app writes.

    A name long enough to push the sentence past the cap is dropped rather than
    truncated: the bus count and the state phrase are what the model actually needs,
    and half a circuit name is worse than none.
    """
    phrase = _STATE_PHRASE.get(state, _STATE_PHRASE[READY])
    name = circuit_name.strip()

    def build(include_name: bool) -> str:
        parts = []
        if include_name and name:
            parts.append(f"About the circuit '{name}':")
        if bus_count is not None:
            parts.append(f"it has {bus_count} buses;")
        parts.append(phrase + ".")
        return " ".join(parts)

    sentence = build(include_name=True)
    if len(sentence) <= MAX_CONTEXT_CHARS:
        return sentence
    # Too long only because of the name. Drop it and keep the two facts that matter.
    sentence = build(include_name=False)
    if len(sentence) <= MAX_CONTEXT_CHARS:
        return sentence
    # Unreachable with the wordings above, but the cap is a promise rather than a
    # hope: fall back to the phrase alone, and cut on a word boundary if even that
    # does not fit.
    trimmed = f"{phrase}."
    return trimmed[:MAX_CONTEXT_CHARS].rsplit(" ", 1)[0].rstrip(" ,;.") + "."