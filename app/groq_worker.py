"""Groq-specific AI worker: the shared turn loop minus the forced grounding call.

The Groq turn is otherwise IDENTICAL to AIAssistantWorker's - same multi-round
loop, same TOOL_LOOP_POLICY stop conditions, same tool_call_id matching, same
round-2 guard, same transport (tools/groq_utils.py).  The one thing removed is
_grounding_call(): with a circuit loaded, the base class injects
load_solve_getvoltages whenever round 1 comes back as plain prose.  That forced
call hit prompts that never asked for one ("how is the weather there") and made
the model apologise for a call it had not made.

Why Groq only: the forced call is 5g's anti-under-calling countermeasure,
measured on local models that answer generic prose instead of calling (see
docs/PROGRESS.md).  Groq's documented failure is the OPPOSITE - see the
TOOL_LOOP_POLICY comment in app/ai_dock.py: a bare "hi" made the model call
mitigate_overvoltage first, on its own.  So Groq needs no forcing, while
Ollama and Gemini keep the base class (and its safety net) untouched.

The removal is narrow: returning None is the base contract's "nothing to
ground", which makes run() fall through to the plain-text path, so the turn
ends with the model's own prose after round 1.  Round 1 still goes out with the
full tool list - a MODEL-initiated call is unaffected.
"""
from __future__ import annotations

from typing import Any

from app.ai_dock import AIAssistantWorker


class GroqAssistantWorker(AIAssistantWorker):
    """The Groq turn: AIAssistantWorker that never calls a tool for the model."""

    def _grounding_call(self) -> tuple[str, dict[str, Any]] | None:
        """No app-forced tool call: for Groq the model itself decides to call.

        Always None, i.e. the base class's "nothing to ground" outcome, for a
        different reason than the base's three branches: the provider decides,
        not the message.  See the module docstring for why that is safe here
        and only here.
        """
        return None
