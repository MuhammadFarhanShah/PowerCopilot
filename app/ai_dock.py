"""AI Assistant dock widget for PowerCopilot.

One chat panel that talks to a cloud model and calls the circuit tools directly
against the live CircuitSession on a background QThread, through the one shared
dispatcher `tools/ollama_utils.execute_session_tool()`.

Which providers are offered, and which is the default, live in
`app/settings_store.py` - one place, so the two can never drift. Groq is the
default and the only provider switched on; Ollama's code is still here but is
not enabled yet; Gemini is hidden and its code is untouched.
"""
from __future__ import annotations

import html
import json
import logging
import time
from collections.abc import Callable
from typing import Any, NamedTuple

import httpx
from PySide6.QtCore import Qt, QThread, QTimer, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QDockWidget,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from app.ai_settings import (
    DEFAULT_PROVIDER,
    HIDDEN_PROVIDERS,
    PROVIDERS,
    PROVIDER_GEMINI,
    PROVIDER_GROQ,
    PROVIDER_MISTRAL,
    PROVIDER_NOT_ENABLED_TEXT,
    PROVIDER_OLLAMA,
)
from core.session import CircuitSession
from core.skills import skill_report_to_model_facing
from core.skills.overvoltage_mitigation import model_facing_result
from tools.gemini_utils import GeminiError, call_gemini
from tools.groq_utils import GroqError, GroqToolUseError, call_groq
from tools.openai_compatible import MISTRAL_CONFIG, call_openai_compatible
from tools.ollama_utils import (
    DEFAULT_KEEP_ALIVE,
    DEFAULT_MODEL,
    DEFAULT_OLLAMA_URL,
    HTTP_TIMEOUT,
    MAX_TOOL_CALLS_PER_TURN,
    MAX_TOOL_ROUNDS,
    OLLAMA_LAUNCH_TIMEOUT,
    SYSTEM_PROMPT,
    build_system_prompt,
    TURN_TIME_BUDGET_S,
    build_chat_payload,
    build_session_context_message,
    check_ollama,
    default_model_options,
    detect_hardware,
    execute_session_tool,
    extract_tool_calls,
    get_ollama_tools_for_session,
    is_chitchat_only,
    is_definitional_question,
    launch_ollama,
    list_ollama_models,
    plan_grounding_call,
    wait_for_ollama,
)

# Provider names double as the selector's item text, so they are compared with
# == rather than carried as a separate enum. They are DEFINED once, in
# app/ai_settings.py, and re-exported here so the existing importers
# (`from app.ai_dock import PROVIDER_GROQ`) keep working and there is still one
# definition of what a provider is called.

# Status shown while the app is starting Ollama, as opposed to the ordinary
# "Waiting for model..." that means the server is already up and we are waiting
# on the inference round trip. The distinction matters to the user: the first one
# can take ~10-20s of cold start, the second is just generation.
STATUS_LAUNCHING = "Waiting for Model to Launch..."
STATUS_WAITING = "Waiting for model..."
# How often to re-check /api/tags while the selector still shows only the
# fallback model. Only active until real models are detected, then the timer is
# stopped entirely so a healthy session makes no extra requests.
MODEL_REFRESH_INTERVAL_MS = 1000

# Shared round-2 safety net, for ALL providers (Ollama, Gemini, Groq).  5g
# withdraws the tools for the second round so it can only answer in prose, but
# any provider's model can in principle ignore that - Groq's live 400
# (code: tool_use_failed) and the empty-answer trap it exposed made the risk
# concrete.  If the answering round comes back tool-call-shaped or empty, the
# worker retries ONCE with this instruction appended as an extra system turn.
# It is never persisted into the conversation - it exists only in the retry
# request.
ROUND2_NUDGE = (
    "Do not call any tools. Answer in plain prose using the information you "
    "already have, including the results of any tool calls you already made."
)
# Shown through the worker's ordinary error signal - the same display path
# every provider failure uses - when round 2 still yields no usable text after
# the nudge.  Provider-neutral on purpose, and it can never contain an API key.
#: The tools that only LOAD and SOLVE. They cannot mutate a circuit, but they can
#: bring in a different one, so the window still hears about them and decides
#: whether that deserves the red "the engine no longer matches the drawing".
_LOADING_TOOLS = ("load_circuit", "load_solve_getvoltages", "solve_powerflow")


class TurnBlocked(NamedTuple):
    """Why a question may not go out. `reason` is written for the user.

    A NamedTuple rather than a bare (bool, str): a pair is easy to read backwards,
    and one return type makes "no hook installed" and "hook allowed it" both just
    None.
    """

    reason: str


#: Called on the GUI thread with the typed question, BEFORE anything is sent.
#: Return None to let the turn go, or TurnBlocked(reason) to stop it. A block leaves
#: the typed question in the input box, so it can be sent again once fixed.
BeforeTurnHook = Callable[[str], "TurnBlocked | None"]

#: Called on the GUI thread once per turn, after before_turn allowed it. Returns one
#: short sentence for the model, which then replaces the long live-circuit paragraph.
#: With no hook installed that paragraph is used exactly as before.
TurnContextHook = Callable[[], str]

logger = logging.getLogger(__name__)

ROUND2_NO_ANSWER_ERROR = (
    "The model returned no answer after the tools were withdrawn, and a "
    "plain-prose retry returned no text either."
)

# Per-provider tool-loop policy.  ONE loop, one record of what each provider
# allows - not two agent loops (AGENTS.md rule 1).  The stop conditions below
# all end the same way: flip tools_offered to False, which routes the turn into
# the existing round-2 guard that performs the ending.
#
# Groq is allowed to keep calling tools because a live 400 proved the
# one-round cap blocked a CORRECT second call: asked to "fix the overvoltage",
# the model read the bus voltages and was about to call mitigate_overvoltage,
# and the withdrawn tools turned that into
#   400 "Tool choice is none, but model called a tool".
# Same session, "hi": the model called mitigate_overvoltage first, had a
# complete result, and answered cleanly.  So the cap punished work as hard as
# it punished looping.  Groq now gets tools until it stops asking for them, and
# the app only steps in on a lack of progress.  Ollama and Gemini keep
# MAX_TOOL_ROUNDS: 5g's one-round loop was calibrated on a local model that
# over-called until MAX_TOOL_CALLS and returned nothing, and leaving that path
# untouched is what makes this safe for the case that motivated the cap.
TOOL_LOOP_POLICY: dict[str, dict[str, Any]] = {
    PROVIDER_OLLAMA: {"multi_round": False},
    PROVIDER_GEMINI: {"multi_round": False},
    PROVIDER_GROQ: {
        "multi_round": True,
        "max_tool_calls": MAX_TOOL_CALLS_PER_TURN,
        "time_budget_s": TURN_TIME_BUDGET_S,
    },
    PROVIDER_MISTRAL: {
        "multi_round": True,
        "max_tool_calls": MAX_TOOL_CALLS_PER_TURN,
        "time_budget_s": TURN_TIME_BUDGET_S,
    },
}


def _call_signature(name: str, args: dict[str, Any]) -> str:
    """Stable identity of one tool call, for the repeat detector.

    Sorted keys so argument ORDER cannot disguise a repeat, and json.dumps with
    default=str so a non-JSON argument can never raise inside the loop.
    """
    return f"{name}:{json.dumps(args, sort_keys=True, default=str)}"


# Stand-in returned when a provider REFUSED to generate because the model asked
# for a tool in a tools-withdrawn round.  It carries no name and no arguments,
# and the round-2 guard discards every call it sees, so it can never reach
# _run_tool - its only job is to make "no usable answer" visible to the guard.
_REFUSED_TOOL_CALL: dict[str, Any] = {"name": "", "arguments": {}}


def extract_modification(data: dict[str, Any]) -> dict[str, Any] | None:
    """The structured `modification` a kept mutating change carries, or None.

    Both shapes are handled: `mitigate_overvoltage` puts `modification` at the
    top of its data, while a SkillReport-based skill reached through
    `run_skill` (overvoltage_mitigation) carries it as its own entry in
    `actions`. The window uses this to write the AI's fix into the drawing, so
    it reads the report the app already holds rather than anything the LLM
    says.
    """
    def _norm(m: dict[str, Any]) -> dict[str, Any]:
        norm = dict(m)
        t = str(norm.get("type") or "")
        if t == "tap_adjustment":
            norm["type"] = "tap"
        elif t == "shunt_reactor":
            norm["type"] = "reactor"
        elif t == "capacitor_reduction":
            norm["type"] = "capacitor"
        return norm

    if not isinstance(data, dict):
        return None
    direct = data.get("modification")
    if isinstance(direct, dict) and direct:
        return _norm(direct)
    for action in data.get("actions") or []:
        if isinstance(action, dict) and action.get("type") == "modification":
            detail = action.get("detail")
            if isinstance(detail, dict) and detail:
                return _norm(detail)
    return None


def extract_tool_change(
    name: str,
    args: dict[str, Any],
    data: dict[str, Any],
) -> dict[str, Any] | None:
    """The structured change record of an applied AI tool or skill, or None."""
    if name in ("run_skill", "mitigate_overvoltage"):
        mod = extract_modification(data)
        if mod:
            return mod
        if name == "run_skill" and data.get("applied"):
            actions = data.get("actions") or []
            # A placement action carries everything the drawing needs to
            # mirror the engine element exactly: its OpenDSS name, bus,
            # kind, kW and pf.  der_hosting_capacity emits one of these for
            # the generator it leaves applied.  Without it the adapter saw
            # only a `bus` in the actions list, classified the DER as a
            # capacitor with kvar=0, and the next Compile silently replaced
            # the real generator with a zero-size capacitor.
            placements = [
                {
                    "kind": str(a.get("kind") or "capacitor"),
                    "element": str(a.get("element") or ""),
                    "bus": str(a.get("bus") or ""),
                    "kw": float(a.get("kw") or 0.0),
                    "kvar": float(a.get("kvar") or 0.0),
                    "pf": float(a.get("pf") or 1.0),
                    "model": int(a.get("model") or 1),
                }
                for a in actions
                if isinstance(a, dict) and a.get("type") == "placement"
            ]
            if not placements:
                # Legacy shape (capacitor_placement_optimization): actions
                # carry bus + kvar and no type, and the element is auto-named
                # at adoption time.
                placements = [
                    {
                        "kind": "capacitor",
                        "element": "",
                        "bus": str(a.get("bus") or ""),
                        "kw": 0.0,
                        "kvar": float(a.get("kvar", 0.0)),
                        "pf": 1.0,
                        "model": 1,
                    }
                    for a in actions
                    if isinstance(a, dict) and a.get("bus")
                ]
            if placements:
                return {"type": "multi_placement", "placements": placements}
        return None

    if name == "add_capacitor":
        elem = ""
        for item in data.get("changed_items") or []:
            full = item.get("full_name", "")
            if "capacitor" in full.lower():
                elem = full.split(".", 1)[-1]
                break
        if not elem:
            elem = str(data.get("name", "")).split(".", 1)[-1]
        return {
            "type": "capacitor",
            "action": "add",
            "element": elem,
            "bus": str(args.get("bus", "")),
            "kvar": float(args.get("kvar", 0.0)),
        }

    if name == "add_reactor":
        full = str(data.get("name", ""))
        elem = full.split(".", 1)[-1] if "." in full else full
        return {
            "type": "reactor",
            "action": "add",
            "element": elem,
            "bus": str(args.get("bus", "")),
            "kvar": float(args.get("kvar", 0.0)),
        }

    if name == "add_der":
        full = str(data.get("name", ""))
        elem = full.split(".", 1)[-1] if "." in full else full
        return {
            "type": "generator",
            "action": "add",
            "element": elem,
            "bus": str(args.get("bus", "")),
            "kw": float(args.get("kw", 0.0)),
            "pf": float(args.get("pf", 1.0)),
        }

    if name == "set_regulator_tap":
        reg = str(args.get("regulator", ""))
        return {
            "type": "tap",
            "taps": {reg: int(args.get("tap", 0))},
            "regulators_locked": [reg],
        }

    if name == "remove_shunt":
        return {
            "type": "remove_shunt",
            "element": str(args.get("name", "")),
        }

    return None


class AIAssistantWorker(QThread):
    """Background worker for streaming Ollama interaction and tool calling."""

    status_changed = Signal(str)
    token_count_changed = Signal(int)
    tool_executed = Signal(str, dict, dict, str)
    circuit_state_changed = Signal(str)
    turn_completed = Signal(str, list)
    error = Signal(str)
    # A transient, non-error note for the chat transcript ("Rate limited by
    # Groq, retrying in 2s").  Separate from status_changed, which only drives
    # the status label, and from error, which marks the turn as failed.
    notice = Signal(str)

    def __init__(
        self,
        session: CircuitSession,
        messages: list[dict[str, Any]],
        tools_schema: list[dict[str, Any]],
        model: str = DEFAULT_MODEL,
        model_options: dict[str, Any] | None = None,
        launching: bool = False,
        provider: str = PROVIDER_OLLAMA,
        api_key: str = "",
        turn_context: str = "",
    ):
        super().__init__()
        self._session = session
        self._messages = list(messages)
        self._tools_schema = tools_schema
        self._model = model
        self._model_options = dict(model_options or {})
        self._is_cancelled = False
        # True only when this turn had to cold-start Ollama, so the first status
        # reads "Waiting for Model to Launch..." rather than the plain waiting text.
        self._launching = launching
        # Gemini is a scaffold: only "how we talk to the model" branches on this.
        # The key is held in memory for the life of the worker and never logged.
        self._provider = provider
        self._api_key = api_key
        # The APP's one short sentence about what the AI can see right now. Empty
        # (the default, and always so with no hook installed) keeps the long
        # live-circuit paragraph, so the dock behaves byte-for-byte as before.
        self._turn_context = turn_context

    def cancel(self):
        self._is_cancelled = True

    def _last_user_text(self) -> str:
        """The user's actual question for this turn (tool results are role 'tool')."""
        for message in reversed(self._messages):
            if message.get("role") == "user":
                return message.get("content", "") or ""
        return ""

    def _grounding_call(self) -> tuple[str, dict[str, Any]] | None:
        """The single tool call this app will make on the model's behalf, or None.

        5g: the decision is made in code because the models disagree - measured
        in docs/PROGRESS.md. Three ways to return None, each for a different
        reason, in strict order:
          1. pure chitchat ("hi") - nothing to ground; forcing a
              grounding call here cost ~4K tokens for no answer benefit.
              The model's own round-1 reply IS the answer.
          2. a definition was asked for - the model answers generically.
          3. no circuit is loaded and we refuse to invent a path.
        A message that carries BOTH a greeting and a real question is NOT case 1
        (is_chitchat_only is whole-message, not substring), so it still grounds.
        Removing case 1 removes only the app's forced call: round 1 still goes
        out with the full tool list, so a model-initiated call is untouched.
        """
        text = self._last_user_text()
        if not text or is_chitchat_only(text) or is_definitional_question(text):
            return None
        return plan_grounding_call(self._session)

    def _run_tool(self, name: str, args: dict[str, Any],
                  tool_call_id: str = "") -> dict[str, Any]:
        """Execute one tool, record it, and return the envelope.

        tool_call_id is the id the provider gave this call.  Recording it on the
        tool message is what lets _build_messages (Groq) match a result to the
        exact call that produced it across a multi-round turn, instead of by
        position.  Empty for a call the app made itself (5g grounding), where no
        provider call exists to reference.
        """
        loaded_before = self._session.dss_path
        self.status_changed.emit(f"Calling tool: {name}...")
        _policy = TOOL_LOOP_POLICY.get(
            self._provider, TOOL_LOOP_POLICY[PROVIDER_OLLAMA])
        _time_budget = float(_policy.get("time_budget_s", TURN_TIME_BUDGET_S))
        res = execute_session_tool(
            self._session, name, args,
            progress=self._skill_progress,
            cancelled=lambda: self._is_cancelled,
            time_budget_s=_time_budget,
        )
        self.tool_executed.emit(name, args, res, "ok" if res.get("ok") else "failed")
        if res.get("ok"):
            if name == "mitigate_overvoltage":
                self._after_mitigation(res)
            elif name == "run_skill":
                self._after_run_skill(res)
            elif name in ("add_capacitor", "add_reactor", "add_der", "set_regulator_tap", "remove_shunt"):
                self._session.refresh_snapshot()
                self.circuit_state_changed.emit(name)
            elif name in _LOADING_TOOLS:
                # load_circuit / load_solve_getvoltages / solve_powerflow cannot
                # mutate a circuit. The only way one can leave the engine holding
                # something the drawing does not describe is by loading a
                # DIFFERENT circuit, which is exactly a change of the loaded
                # path. Measuring before-and-after covers both shapes: a path
                # that changes (the AI brought in another file), and no path at
                # all (the GUI compiled from panel text, so there is nothing to
                # compare and nothing changed).
                #
                # Loading or re-solving the drawing on screen is therefore
                # silent, which is the case the review found was shouting.
                if self._session.dss_path != loaded_before:
                    self.circuit_state_changed.emit(name)
        tool_message: dict[str, Any] = {
            "role": "tool",
            "tool_name": name,
            "content": self._model_facing_content(name, res),
        }
        if tool_call_id:
            tool_message["tool_call_id"] = tool_call_id
        self._messages.append(tool_message)
        return res

    def _after_mitigation(self, res: dict[str, Any]) -> None:
        """Report or clean up after `mitigate_overvoltage`, whichever it needs.

        Three outcomes, and the user must be told the truth about each:

        * **The fix was kept** (`circuit_modified`). The engine really is
          different from the drawing. Re-extract so the GUI renders live values,
          then signal the window, which greys the badges and says so.
        * **A dry run that put everything back** (`revert_verified` True).
          Nothing to do and nothing to say.
        * **A dry run that did not** (`revert_verified` False). OpenDSS cannot
          delete an element, so the reactor strategy's revert can only switch the
          trial reactor off: the bus numbers come back to the baseline while the
          engine still holds something that is in no drawing and in no file. The
          user never asked for a change, so the engine is put back to the
          circuit it came from. If that cannot be done, the warning goes up
          instead, because the engine really is different from the drawing.

        The trigger is the skill's own `revert_verified`, which is a comparison
        against the measured baseline rather than an assumption.
        """
        data = res.get("data") or {}
        if data.get("circuit_modified"):
            self._session.refresh_snapshot()
            self.circuit_state_changed.emit("mitigate_overvoltage")
            return
        if data.get("revert_verified") is False:
            if self._restore_loaded_circuit():
                self.status_changed.emit(
                    "Dry run: the engine was put back to your circuit."
                )
            else:
                self._session.refresh_snapshot()
                self.circuit_state_changed.emit("mitigate_overvoltage")

    def _restore_loaded_circuit(self) -> bool:
        """Reload the circuit the session already had. True when the engine is back.

        The one way to undo an element OpenDSS will not delete: read the file the
        session loaded and compile it again, which starts from a clean engine.
        Returns False - never raises - when there is no file to go back to (the
        GUI compiled from panel text rather than loading a path), because the
        caller then has to warn the user instead.
        """
        path = self._session.dss_path
        if not path:
            return False
        try:
            self._session.load_path(path, solve=True)
        except Exception:  # noqa: BLE001 - the caller reports, never crashes
            logger.warning("Could not restore the engine after a dry run: %s",
                           type(Exception).__name__)
            return False
        return True

    def _after_run_skill(self, res: dict[str, Any]) -> None:
        """Refresh the GUI after a skill applied changes or a dry-run reverted bad.

        A skill that set ``applied=True`` has left the engine different from the
        drawing: re-extract so the GUI renders live values, then signal the
        window so it greys the badges and sets READY_AI_MODIFIED.

        A dry-run skill (applied=False) that set ``after.revert_verified=False``
        means the engine could not return exactly to baseline — the same edge
        case the overvoltage skill had as ``mitigate_overvoltage``.  Reload the
        circuit so the user is left with exactly what the drawing describes.
        If that is impossible (no path to reload), warn instead.
        """
        data = res.get("data") or {}
        if data.get("applied"):
            self._session.refresh_snapshot()
            self.circuit_state_changed.emit("run_skill")
            return
        if data.get("after", {}).get("revert_verified") is False:
            if self._restore_loaded_circuit():
                self.status_changed.emit(
                    "Dry run: the engine was put back to your circuit."
                )
            else:
                self._session.refresh_snapshot()
                self.circuit_state_changed.emit("run_skill")

    def _skill_progress(self, msg: str, frac: float) -> None:
        """Forward a running skill's progress to the dock's status label.

        Called from the worker thread while ENGINE_LOCK is held. Qt signals are
        queued across threads, so this is safe and the GUI stays responsive.
        """
        self.status_changed.emit(f"Skill: {msg}")

    def _model_facing_content(self, name: str, res: dict[str, Any]) -> str:
        """Serialise a tool result for the MODEL - not for the GUI.

        Every byte here is re-sent on every later round of the turn, and on the
        Groq free tier the whole request is charged to the same per-minute budget
        that decides whether the turn survives at all.  Only mitigate_overvoltage
        and run_skill carry results big enough to matter: mitigation holds every
        candidate tried plus two whole per-bus maps, and a SkillReport can carry
        many action entries.  The compact views are derived in core
        (model_facing_result / skill_report_to_model_facing) rather than
        re-listed here, so there is still ONE definition of each result.

        The GUI is unaffected: the tool-call panel renders the full `res` from
        tool_executed, and the caller still gets that same full dict back.
        """
        if name == "mitigate_overvoltage" and isinstance(res.get("data"), dict):
            res = {**res, "data": model_facing_result(res["data"])}
        elif name == "run_skill" and isinstance(res.get("data"), dict):
            res = {**res, "data": skill_report_to_model_facing(res["data"])}
        return json.dumps(res)

    def _ollama_round(
        self,
        effective_messages: list[dict[str, Any]],
        tools_offered: bool,
    ) -> tuple[str, list[dict[str, Any]]] | None:
        """One streaming /api/chat round -> (assistant text, tool calls).

        Returns None once an error has been emitted, which is the caller's
        signal to abandon the turn.
        """
        payload = build_chat_payload(
            messages=effective_messages,
            tools=self._tools_schema if tools_offered else [],
            model=self._model,
            stream=True,
            **self._model_options,
            keep_alive=DEFAULT_KEEP_ALIVE,
        )

        accumulated_content = ""
        token_count = 0
        native_tool_calls: list[dict[str, Any]] = []

        try:
            with httpx.Client(timeout=HTTP_TIMEOUT) as client:
                with client.stream("POST", f"{DEFAULT_OLLAMA_URL}/api/chat", json=payload) as resp:
                    if resp.status_code != 200:
                        err_body = resp.read().decode("utf-8", errors="replace")
                        self.error.emit(f"Ollama API error ({resp.status_code}): {err_body}")
                        return None

                    for line in resp.iter_lines():
                        if self._is_cancelled:
                            return None
                        if not line:
                            continue
                        try:
                            chunk = json.loads(line)
                        except Exception:
                            continue

                        msg = chunk.get("message", {})
                        token = msg.get("content", "")
                        if token:
                            accumulated_content += token
                            token_count += 1
                            self.token_count_changed.emit(token_count)
                            self.status_changed.emit(f"Generating... {token_count} tokens")

                        if msg.get("tool_calls"):
                            native_tool_calls.extend(msg["tool_calls"])

                        if chunk.get("done"):
                            if chunk.get("eval_count"):
                                token_count = chunk["eval_count"]
                                self.token_count_changed.emit(token_count)
                                self.status_changed.emit(f"Generating... {token_count} tokens")
                            break

        except httpx.ConnectError:
            self.error.emit(f"Ollama is not running or unreachable at {DEFAULT_OLLAMA_URL}.")
            return None
        except httpx.ReadTimeout:
            self.error.emit(f"Model request timed out after {int(HTTP_TIMEOUT)}s.")
            return None
        except Exception as exc:
            self.error.emit(f"Error communicating with Ollama: {exc}")
            return None

        if self._is_cancelled:
            return None

        # Check for tool calls
        full_msg = {
            "role": "assistant",
            "content": accumulated_content,
        }
        if native_tool_calls:
            full_msg["tool_calls"] = native_tool_calls

        # Report what the model actually produced, tools withdrawn or not:
        # run()'s shared round-2 safety net must be able to see a tool-call-
        # shaped reply to detect it.  The guard, not this transport, discards
        # stray calls so they can never execute.
        detected_calls = extract_tool_calls(full_msg)
        return accumulated_content, detected_calls

    def _cloud_round(
        self,
        effective_messages: list[dict[str, Any]],
        tools_offered: bool,
    ) -> tuple[str, list[dict[str, Any]]] | None:
        """One round against the selected cloud provider -> (text, tool calls).

        The counterpart of _ollama_round, returning the identical tuple so run()'s
        round-1/round-2 loop stays provider-agnostic.  Both cloud clients are
        called through the same two arguments (messages, tools_enabled) and
        return the same (text, calls) pair, so the only thing that differs
        between Gemini and Groq is the transport inside tools/*_utils.py - not
        anything here.

        tools_offered flows straight through as tools_enabled, which is what
        withdraws the tools for round 2 - both cloud providers express that
        identically, by omitting the "tools" field entirely (Gemini's original
        mechanism; Groq's tool_choice="none" was removed because Groq
        documents "none" as the DEFAULT when no functions are present, so
        omitting the field produced the same server-side state and the same
        live 400).  A GroqToolUseError in a tools-withdrawn round is the one
        exception: it means the model insisted on a tool there, so it is
        reported as the tool-shaped round it effectively is.  Failures otherwise reuse the existing error
        signal - the same chat display path Ollama errors already use - and
        the message never contains either API key.
        """
        try:
            if self._provider == PROVIDER_GEMINI:
                text, calls = call_gemini(
                    effective_messages,
                    tools_offered,
                    self._api_key,
                    tools=self._tools_schema,
                )
            elif self._provider == PROVIDER_MISTRAL:
                text, calls = call_openai_compatible(
                    effective_messages,
                    tools_offered,
                    self._api_key,
                    MISTRAL_CONFIG,
                    tools=self._tools_schema,
                    on_status=self._on_transport_notice,
                )
            else:
                text, calls = call_groq(
                    effective_messages,
                    tools_offered,
                    self._api_key,
                    tools=self._tools_schema,
                    on_status=self._on_transport_notice,
                )
        except GroqToolUseError as exc:
            # Groq rejected the generation because the model called a tool.
            # When the tools were legitimately withdrawn this is the
            # tool-shaped round, not a broken app: report it as such so the
            # round-2 guard retries with the nudge.  In round 1 the tools WERE
            # offered, so a tool_use_failed there is a genuine failure and must
            # still surface as an error.
            if not tools_offered:
                self.status_changed.emit("Done")
                return "", [_REFUSED_TOOL_CALL]
            self.error.emit(str(exc))
            return None
        except (GeminiError, GroqError) as exc:
            self.error.emit(str(exc))
            return None

        if self._is_cancelled:
            return None

        self.status_changed.emit("Done")
        # Calls are reported unconditionally, tools withdrawn or not: run()'s
        # shared round-2 safety net must be able to see a stray call in the
        # answering round (and it discards it, never this transport).
        return text, calls


    def _on_transport_notice(self, text: str) -> None:
        """Show a transport-level status line (a short rate-limit wait).

        Emits to BOTH the status label and the chat, so a multi-second pause
        is visible while it happens. A plain str, already free of the
        organization id and the raw body by construction in call_groq.
        """
        self.status_changed.emit(text)
        self.notice.emit(text)

    def _dispatch_round(
        self,
        effective_messages: list[dict[str, Any]],
        tools_offered: bool,
    ) -> tuple[str, list[dict[str, Any]]] | None:
        """One round through the selected transport - the only provider branch.

        Shared by the main loop and by the round-2 safety-net retry, so
        "call the model" has exactly one implementation (AGENTS.md rule 1).
        Returns None once the transport has emitted its own error or the turn
        was cancelled - the caller abandons the turn then.
        """
        if self._provider == PROVIDER_OLLAMA:
            return self._ollama_round(effective_messages, tools_offered)
        return self._cloud_round(effective_messages, tools_offered)

    def run(self):
        total_tool_calls = 0
        rounds = 0
        # 5g: the app decides whether to call and when to stop. The model gets
        # at most one tool-bearing round; the answering round has no tools at
        # all, so a model that loops (llama3.1:8b) physically cannot.
        tools_offered = True
        policy = TOOL_LOOP_POLICY.get(self._provider, TOOL_LOOP_POLICY[PROVIDER_OLLAMA])
        multi_round = bool(policy.get("multi_round"))
        max_tool_calls = int(policy.get("max_tool_calls", MAX_TOOL_CALLS_PER_TURN))
        time_budget_s = float(policy.get("time_budget_s", TURN_TIME_BUDGET_S))
        turn_started = time.monotonic()
        # The immediately PRECEDING call, for the consecutive-repeat detector.
        # Consecutive-only on purpose: a read -> fix -> re-read sequence is
        # legitimate progress and must stay allowed.  A cycle (A-B-A-B) is not
        # detected here; the call ceiling bounds it.  See docs/PROGRESS.md.
        previous_signature: str | None = None

        while (not self._is_cancelled) and (multi_round or rounds < MAX_TOOL_ROUNDS + 1):
            rounds += 1
            # Only the round that follows an auto-launch says "Launching"; the 5g
            # second round (tools withdrawn) is ordinary waiting.
            self.status_changed.emit(
                STATUS_LAUNCHING if self._launching else STATUS_WAITING
            )
            self._launching = False
            self.token_count_changed.emit(0)

            # Ensure system prompt is first message, then live session state.
            # build_session_context_message() is rebuilt every round trip so a
            # load/solve done by an earlier tool call is visible to the next one.
            # When the app installed a turn-context hook it supplies a ONE SHORT
            # SENTENCE instead, which costs a fraction of the tokens; with no hook
            # the long paragraph is used exactly as before, so nothing changes for
            # a caller that never opted in.
            context_message = (
                {"role": "system", "content": self._turn_context}
                if self._turn_context
                else build_session_context_message(self._session)
            )
            effective_messages: list[dict[str, Any]] = [
                {"role": "system", "content": build_system_prompt(self._session)},
                context_message,
            ]
            effective_messages.extend(self._messages)

            # Only the transport branches on the provider. The tool loop below,
            # the round-1/round-2 structure and the session dispatch are shared.
            outcome = self._dispatch_round(effective_messages, tools_offered)
            if outcome is None:
                return
            accumulated_content, detected_calls = outcome

            if not tools_offered:
                # Shared round-2 safety net (all providers): the answering
                # round must yield prose.  Tool-call-shaped output means the
                # model ignored the withdrawn tools; empty output is the
                # silent-empty-answer trap.  Retry once with an explicit
                # nudge, then fail loudly through the ordinary error path -
                # never append an empty answer.  Stray calls from this round
                # are discarded here: 5g allows at most one tool-bearing
                # round, so none of them may reach _run_tool.
                is_answer = bool(accumulated_content.strip()) and not detected_calls
                if not is_answer:
                    outcome = self._dispatch_round(
                        effective_messages
                        + [{"role": "system", "content": ROUND2_NUDGE}],
                        False,
                    )
                    if outcome is None:
                        return
                    accumulated_content, detected_calls = outcome
                    is_answer = (
                        bool(accumulated_content.strip()) and not detected_calls
                    )
                if not is_answer:
                    self.error.emit(ROUND2_NO_ANSWER_ERROR)
                    return
                self._messages.append(
                    {"role": "assistant", "content": accumulated_content}
                )
                self.status_changed.emit("Done")
                self.turn_completed.emit(accumulated_content, self._messages)
                return

            if not detected_calls:
                # 5g: the model may have answered without calling anything. If this
                # is a circuit question about a loaded circuit, that is exactly
                # the under-calling failure, so ground it here in code instead of
                # accepting a generic paragraph.
                grounding = self._grounding_call() if rounds == 1 else None
                if grounding is not None:
                    total_tool_calls += 1
                    grounding_name, grounding_args = grounding
                    self._messages.append({
                        "role": "assistant",
                        "content": accumulated_content
                        or "(retrieving circuit data before answering)",
                    })
                    self._run_tool(grounding_name, grounding_args)
                    if multi_round:
                        # The app grounded the turn, but the MODEL still has
                        # work to do: it has just been handed the voltages and
                        # may legitimately want to act on them (ask "fix the
                        # overvoltage" and the next call is
                        # mitigate_overvoltage).  Withdrawing here is exactly
                        # the 400 this policy exists to prevent.  Seeding the
                        # signature means a model that merely repeats this
                        # grounding call is still caught as stuck.
                        previous_signature = _call_signature(
                            grounding_name, grounding_args
                        )
                    else:
                        tools_offered = False
                    continue

                # Plain text final response
                self._messages.append({"role": "assistant", "content": accumulated_content})
                self.status_changed.emit("Done")
                self.turn_completed.emit(accumulated_content, self._messages)
                return

            # Format and record assistant's tool-call request.  The provider's
            # own call id is carried through onto each call so _run_tool can
            # pin the result to it - the Groq multi-round turn depends on that
            # match, and a synthetic id is fine for a provider that returned
            # none (Ollama) since nothing correlates by id there.
            formatted_tool_calls = [
                {
                    "id": c.get("id") or f"call_{total_tool_calls + i}",
                    "function": {"name": c["name"], "arguments": c["arguments"]},
                }
                for i, c in enumerate(detected_calls)
            ]
            self._messages.append({
                "role": "assistant",
                "content": accumulated_content,
                "tool_calls": formatted_tool_calls,
            })

            stop_reason: str | None = None
            for index, call in enumerate(detected_calls):
                if self._is_cancelled:
                    return
                total_tool_calls += 1
                signature = _call_signature(call["name"], call["arguments"])
                res = self._run_tool(
                    call["name"],
                    call["arguments"],
                    tool_call_id=formatted_tool_calls[index]["id"],
                )
                if multi_round and res.get("ok") is False:
                    # A failed tool will not fix itself; let the model narrate
                    # what happened instead of letting it retry into a loop.
                    stop_reason = "tool failure"
                    break
                if multi_round and signature == previous_signature:
                    # Same tool, same arguments, twice running: stuck.  This
                    # is the llama3.1:8b pathology, caught in one step.
                    stop_reason = "repeated identical call"
                    break
                previous_signature = signature
                if multi_round and total_tool_calls >= max_tool_calls:
                    stop_reason = "tool call ceiling"
                    break
                if multi_round and (time.monotonic() - turn_started) >= time_budget_s:
                    stop_reason = "time budget"
                    break

            if stop_reason is not None:
                # Withdrawing the tools routes the next round into the existing
                # guard, which nudges for prose and still produces a real
                # answer from the results collected so far.  Never a raw API
                # error, never a silent empty answer.
                self.status_changed.emit(f"Stopping tools: {stop_reason}")
                tools_offered = False
                continue

            # Single-round providers (Ollama, Gemini) end here by design: 5g's
            # tools-then-answer shape.  Multi-round providers keep the tools.
            if not multi_round:
                tools_offered = False

        if not self._is_cancelled and not any(
            m.get("role") == "assistant" and m.get("content")
            for m in self._messages[-1:]
        ):
            msg = "(No answer produced.)"
            self._messages.append({"role": "assistant", "content": msg})
            self.turn_completed.emit(msg, self._messages)
            self.status_changed.emit("Done")


class ModelRefreshWorker(QThread):
    """Background /api/tags probe for the dock's model selector.

    The dock polls once a second for as long as the selector still shows only
    DEFAULT_MODEL, i.e. exactly while Ollama is NOT reachable. That request
    blocks: with Ollama stopped, `localhost` resolves to both ::1 and 127.0.0.1
    and each refused connect costs ~2s, so one poll measured 4.1s. Running that
    on the GUI thread froze the whole window - the user saw clicks take 2-3s to
    land, and only while Ollama was down.

    Doing the I/O here and applying the result on the GUI thread removes the
    freeze without changing the polling behaviour. The models themselves still
    come from the one shared list_ollama_models() helper, and the combo is still
    filled by the one _apply_model_names() (AGENTS.md rule 1).

    Emits the model names; an unreachable server is an empty list, never an
    error, so a failed probe simply leaves the selector on the fallback.
    """

    detected = Signal(list)

    def __init__(self, parent=None):
        # Parented to the dock on purpose: an unparented QThread can be garbage
        # collected the instant the last reference goes away, which is how a
        # still-running probe turns into "QThread: Destroyed while thread is
        # still running". Owning it through the widget ties the two lifetimes
        # together; closeEvent() then joins it.
        super().__init__(parent)

    def run(self):
        try:
            names = list_ollama_models()
        except Exception:
            # Detection is best-effort here: the selector keeps DEFAULT_MODEL and
            # the next tick tries again, so a probe failure must not propagate.
            names = []
        self.detected.emit(list(names or []))


class AIDock(QDockWidget):
    """Dock widget hosting the local AI Assistant interface."""

    circuit_state_changed = Signal(str)
    # Emitted when a successful run_skill leaves a report in
    # `last_skill_report` (S22). The window re-enables the
    # File > Export entries from this - analysis skills do not
    # change the engine, so circuit_state_changed never fires
    # for the very runs whose reports most need exporting.
    skill_report_stored = Signal()

    def __init__(self, session: CircuitSession):
        super().__init__("AI Assistant")
        self.setObjectName("ai_dock")
        self._session = session
        self._messages: list[dict[str, Any]] = []
        self._tools_schema: list[dict[str, Any]] | None = None
        self._worker: AIAssistantWorker | None = None
        # The last successfully run skill's report (S22), as the
        # gateway returned it: a dict (asdict of the SkillReport, or
        # the study summary for daily_voltage_study). None until a
        # skill finishes, which is what keeps File > Export disabled.
        self._last_skill_report: dict[str, Any] | None = None
        # The structured change from the latest successful mutating tool or
        # skill, or None. The window writes it into the drawing - see
        # `EditorWindow._adopt_ai_change`.
        self._last_ai_change: dict[str, Any] | None = None
        # In-flight background /api/tags probe for the model selector. Held so
        # the teardown path can join it instead of leaving a thread running
        # against a destroyed widget.
        self._refresh_worker: ModelRefreshWorker | None = None
        # Optional pre-turn gate and per-turn context sentence, both installed by
        # the window that owns the drawing. None means "no opinion": the dock then
        # behaves exactly as it did before either hook existed.
        self._before_turn_hook: BeforeTurnHook | None = None
        self._turn_context_hook: TurnContextHook | None = None
        # Hardware-aware Ollama settings, derived once from this machine and
        # reused for every request (detect_hardware() memoizes its probes).
        hardware = detect_hardware()
        self._model_options = default_model_options(hardware)

        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(6)

        # Header bar with provider selector, model selector and clear button
        header_layout = QHBoxLayout()
        self._provider_label = QLabel("<b>Provider:</b>")
        self._provider_label.setStyleSheet("color: #aaaaaa; font-size: 11px;")
        # The list of providers, and the default, come from app/settings_store.py -
        # the ONE place the owner's provider decision lives. Gemini is not offered
        # (its code stays); Ollama is offered but reports itself as not enabled
        # yet if chosen. Deliberately NOT persisted, matching the model selector.
        self._provider_combo = QComboBox()
        self._provider_combo.setToolTip("Model provider (session only; not persisted)")
        self._provider_combo.addItems(list(PROVIDERS))
        self._provider_combo.setCurrentText(DEFAULT_PROVIDER)
        self._provider_combo.currentTextChanged.connect(self._on_provider_changed)

        # Cloud API keys are NOT edited here. They live in
        # Options -> Edit API Keys... (app/api_key_dialog.py) and persist across
        # restarts; this dock only holds the loaded values in memory, which
        # MainWindow pushes in via set_cloud_keys(). Keeping one owner for key
        # entry is what stops the two from drifting apart.
        self._cloud_keys: dict[str, str] = {}

        self._header_label = QLabel("<b>Model:</b>")
        self._header_label.setStyleSheet("color: #aaaaaa; font-size: 11px;")
        # Detect locally downloaded models via the shared /api/tags helper.
        # Empty (Ollama unreachable or zero models installed) keeps the
        # pre-selector behavior: DEFAULT_MODEL is offered and the send preflight
        # reports the usual error - no new failure handling is introduced here.
        self._model_combo = QComboBox()
        self._model_combo.setToolTip("Ollama model to use (session only; not persisted)")
        # NO network call here. This used to be `self._populate_model_combo()`,
        # a synchronous /api/tags fetch on the GUI thread during window
        # construction - measured at ~4.1s against a stopped Ollama, because
        # localhost resolves to both ::1 and 127.0.0.1 and each refused connect
        # costs ~2s. Ollama is not enabled yet (see app/settings_store.py), so
        # asking a server we are not going to use only made the window slow to
        # appear. The combo starts on DEFAULT_MODEL and is NOT polled; if Ollama
        # is ever switched on, `_populate_model_combo()` is the one place to call,
        # and it is still here. See `_on_send_clicked`, which populates the combo
        # on demand before an Ollama turn.
        self._model_combo.addItem(DEFAULT_MODEL)
        self._clear_btn = QPushButton("Clear")
        self._clear_btn.setToolTip("Clear conversation history")
        self._clear_btn.setMaximumWidth(60)
        self._clear_btn.clicked.connect(self._clear_conversation)
        header_layout.addWidget(self._provider_label)
        header_layout.addWidget(self._provider_combo)
        header_layout.addWidget(self._header_label)
        header_layout.addWidget(self._model_combo)
        header_layout.addStretch()
        header_layout.addWidget(self._clear_btn)
        layout.addLayout(header_layout)

        # Conversation view
        self._chat_view = QTextBrowser()
        self._chat_view.setOpenExternalLinks(True)
        self._chat_view.setStyleSheet(
            "QTextBrowser {"
            "  background-color: #1e1e2e;"
            "  color: #e0e0e0;"
            "  font-family: 'Segoe UI', sans-serif;"
            "  font-size: 12px;"
            "  border: 1px solid #3e3e4e;"
            "  border-radius: 4px;"
            "  padding: 6px;"
            "}"
        )
        layout.addWidget(self._chat_view, 1)

        # Real-time status indicator
        self._status_label = QLabel("Ready")
        self._status_label.setStyleSheet(
            "color: #88c0d0; font-size: 11px; font-weight: bold; padding: 2px 4px;"
        )
        layout.addWidget(self._status_label)

        # Input row
        input_layout = QHBoxLayout()
        self._prompt_input = QLineEdit()
        self._prompt_input.setPlaceholderText("Ask AI (e.g. load 13 bus feeder and solve)...")
        self._prompt_input.returnPressed.connect(self._on_send_clicked)
        input_layout.addWidget(self._prompt_input, 1)

        self._send_btn = QPushButton("Send")
        self._send_btn.setStyleSheet("font-weight: bold; padding: 4px 12px;")
        self._send_btn.clicked.connect(self._on_send_clicked)
        input_layout.addWidget(self._send_btn)

        layout.addLayout(input_layout)
        self.setWidget(content)

        # Apply the header's visibility for the provider that was just selected.
        # `setCurrentText` above fired `_on_provider_changed` while `_header_label`
        # did not exist yet, so the model selector was left showing for a cloud
        # default. Called once here, after every widget exists, so the visible
        # state always matches the selected provider from the first frame.
        self._on_provider_changed(self.selected_provider)

        # Automatic model refresh, NOT started. The timer object and its
        # connection are still created here, so _stop_model_refresh, closeEvent
        # and the background probe all keep working unchanged - but nothing turns
        # it on. It used to be started from the constructor, which meant a 1s
        # /api/tags poll for the whole life of the window whenever Ollama was
        # unreachable, and Ollama is deliberately not enabled yet
        # (app/ai_settings.py), so it was ALWAYS unreachable: every tick spent
        # seconds on two refused connects and spawned another probe thread.
        # `_populate_model_combo` and ModelRefreshWorker are still here for the
        # day Ollama is switched on - they are simply not called.
        self._model_refresh_timer = QTimer(self)
        self._model_refresh_timer.setInterval(MODEL_REFRESH_INTERVAL_MS)
        self._model_refresh_timer.timeout.connect(self._on_refresh_models)

        # Welcome message
        welcome = (
            f"<b>AI Assistant ready</b> with <code>{DEFAULT_PROVIDER}</code>.<br>"
            "The app refreshes the AI's copy of your drawing by itself when you "
            "ask a question, so there is nothing to press first. Ask it to solve "
            "the circuit, read bus voltages, or fix an overvoltage."
        )
        if hardware["notes"]:
            welcome += (
                "<br><span style='color: #e5c07b; font-size: 11px;'>"
                f"Hardware detection: {html.escape('; '.join(hardware['notes']))}"
                "</span>"
            )
        self._append_system_message(welcome)

    @property
    def selected_provider(self) -> str:
        """The provider chosen in the header selector (session only, not persisted)."""
        return self._provider_combo.currentText() or PROVIDER_OLLAMA

    @property
    def selected_model(self) -> str:
        """The Ollama model currently chosen in the header selector (session only).

        Falls back to DEFAULT_MODEL when the combo holds no text, which keeps
        the pre-selector behavior for callers that need a name even when nothing
        was ever selected (e.g. close-time unload in MainWindow.closeEvent).
        """
        return self._model_combo.currentText() or DEFAULT_MODEL

    def set_cloud_keys(self, gemini_key: str, groq_key: str, mistral_key: str = ""):
        """Load the persisted keys into the dock (called by MainWindow).

        This is the only way keys get into the dock now that the header no
        longer hosts key fields.  Values are held in memory only; the dock
        never writes them anywhere.
        """
        self._cloud_keys = {
            PROVIDER_GEMINI: (gemini_key or "").strip(),
            PROVIDER_GROQ: (groq_key or "").strip(),
            PROVIDER_MISTRAL: (mistral_key or "").strip(),
        }

    def set_before_turn_hook(self, hook: BeforeTurnHook | None) -> None:
        """Install (or clear, with None) the pre-turn gate. Optional.

        Called on the GUI thread with the typed question, before the input box is
        cleared and before anything reaches a provider. Returning TurnBlocked(reason)
        stops the turn, says the reason in the chat, and LEAVES the question in the
        box so it can be sent again once the drawing is fixed. Returning None - or
        installing no hook at all - lets the turn go exactly as before.
        """
        self._before_turn_hook = hook

    def set_turn_context_hook(self, hook: TurnContextHook | None) -> None:
        """Install (or clear, with None) the per-turn context sentence. Optional.

        The sentence the hook returns replaces the long live-circuit paragraph for
        this turn only. With no hook, the paragraph is sent exactly as it always was.
        """
        self._turn_context_hook = hook

    def _on_provider_changed(self, provider: str):
        """Show the Ollama model selector only for the local provider.

        Gemini and Groq each use one hardcoded cloud model (tools/gemini_utils.py,
        tools/groq_utils.py), so listing local qwen/llama models would be noise
        and implies a choice that does not exist.  The combo is only HIDDEN, never
        cleared: MainWindow.closeEvent() calls selected_model for the Ollama
        keep_alive unload, which must keep working regardless of the last
        provider used.
        """
        show_local_models = provider == PROVIDER_OLLAMA
        self._header_label.setVisible(show_local_models)
        self._model_combo.setVisible(show_local_models)

    def _api_key_for(self, provider: str) -> str:
        """The in-memory key for a cloud provider, or "" for Ollama."""
        return self._cloud_keys.get(provider, "")

    def _apply_model_names(self, model_names: list[str]) -> bool:
        """Fill the model selector from an already-fetched list; True if non-empty.

        The GUI-thread half of detection, shared by the constructor, the
        background probe and the send preflight so there is exactly one place
        that decides what the combo shows. Does no I/O, so it is safe to call
        from a slot. The user's current choice is preserved across a repopulate,
        so a late-arriving model list never silently changes their selection.
        """
        previous = self._model_combo.currentText()
        found = bool(model_names)
        self._model_combo.clear()
        self._model_combo.addItems(model_names or [DEFAULT_MODEL])

        if previous:
            index = self._model_combo.findText(previous)
            if index >= 0:
                self._model_combo.setCurrentIndex(index)
                return found

        default_index = self._model_combo.findText(DEFAULT_MODEL)
        self._model_combo.setCurrentIndex(default_index if default_index >= 0 else 0)
        return found

    def _populate_model_combo(self) -> bool:
        """Synchronous detection: fetch /api/tags on the calling thread, then fill.

        Only for call sites that are ALREADY off the GUI thread or that block
        anyway (the constructor, once, and the send preflight, where the input is
        deliberately disabled for a launch). The 1s poll must NOT use this - see
        ModelRefreshWorker.
        """
        return self._apply_model_names(list_ollama_models())

    def _start_model_refresh_if_needed(self) -> None:
        """Begin polling /api/tags, but only if the combo is still on the fallback."""
        if self._model_combo.count() <= 1 and not self._model_refresh_timer.isActive():
            self._model_refresh_timer.start()

    def _on_refresh_models(self) -> None:
        """Timer tick: probe /api/tags OFF the GUI thread, then adopt the result.

        This used to call _populate_model_combo() directly, which blocked the
        event loop for the whole 4.1s round trip and made the window feel frozen
        for the entire time Ollama was down. Only the fetch moves; the decision
        to stop polling is unchanged, and one probe at a time is enforced so a
        slow server cannot pile up overlapping requests.
        """
        if self._refresh_worker is not None and self._refresh_worker.isRunning():
            return
        self._refresh_worker = ModelRefreshWorker(self)
        self._refresh_worker.detected.connect(self._on_models_detected)
        self._refresh_worker.start()

    def _on_models_detected(self, model_names: list) -> None:
        """Apply a background probe's result, then stop polling once it succeeds."""
        if self._apply_model_names([str(n) for n in model_names]):
            self._model_refresh_timer.stop()

    def _append_user_message(self, text: str):
        escaped = html.escape(text)
        self._chat_view.append(
            f"<div style='margin-top: 8px; margin-bottom: 4px;'>"
            f"<span style='color: #81a1c1; font-weight: bold;'>User:</span> {escaped}"
            f"</div>"
        )
        self._scroll_to_bottom()

    def _append_assistant_message(self, text: str):
        escaped = html.escape(text).replace("\n", "<br>")
        self._chat_view.append(
            f"<div style='margin-top: 6px; margin-bottom: 10px; line-height: 1.4;'>"
            f"<span style='color: #a3be8c; font-weight: bold;'>AI Assistant:</span><br>{escaped}"
            f"</div>"
        )
        self._scroll_to_bottom()

    def _append_tool_call(self, name: str, args: dict[str, Any], ok_str: str):
        args_str = ", ".join(f"{k}={v!r}" for k, v in args.items())
        color = "#a3be8c" if ok_str == "ok" else "#bf616a"
        self._chat_view.append(
            f"<div style='font-family: Consolas, monospace; color: #d8dee9; font-size: 11px; margin: 2px 0 2px 10px;'>"
            f"-&gt; <b>{html.escape(name)}</b>({html.escape(args_str)}) "
            f"<span style='color: {color}; font-weight: bold;'>{ok_str}</span>"
            f"</div>"
        )
        self._scroll_to_bottom()

    def _append_system_message(self, text: str):
        self._chat_view.append(
            f"<div style='color: #888888; font-size: 11px; margin: 4px 0;'>"
            f"{text}</div>"
        )
        self._scroll_to_bottom()

    def _scroll_to_bottom(self):
        scrollbar = self._chat_view.verticalScrollBar()
        if scrollbar:
            scrollbar.setValue(scrollbar.maximum())

    def _clear_conversation(self):
        if self._worker and self._worker.isRunning():
            return
        self._messages.clear()
        self._chat_view.clear()
        self._status_label.setText("Ready")
        self._append_system_message("Conversation cleared.")

    def _on_send_clicked(self):
        text = self._prompt_input.text().strip()
        if not text:
            return
        if self._worker and self._worker.isRunning():
            return

        # A provider that is not switched on says so, in plain words, and the turn
        # stops here. This is checked BEFORE the key preflight and before any
        # network call: Ollama is deliberately not enabled yet, so choosing it must
        # produce one clear sentence - not a crash, and not a silent nothing while
        # the app waits on a server it will not use.
        if self.selected_provider in PROVIDER_NOT_ENABLED_TEXT:
            self._status_label.setText("Not enabled")
            self._append_system_message(
                "<span style='color: #e5c07b;'><b>Not enabled yet:</b> "
                f"{html.escape(PROVIDER_NOT_ENABLED_TEXT[self.selected_provider])}"
                "</span>"
            )
            return

        # Model chosen in the header selector; in-memory only (no persistence).
        model = self.selected_model
        provider = self.selected_provider
        launching = False

        if provider != PROVIDER_OLLAMA:
            # The Ollama preflight below is meaningless for a hosted provider, so
            # it is skipped entirely rather than adapted. A missing key is the
            # only preflight, reported through the existing Ollama-style error
            # display with no new UI. The key is read once here and passed to the
            # worker for the life of the turn; it is never logged or shown.
            if not self._api_key_for(provider):
                self._status_label.setText("Preflight error")
                self._append_system_message(
                    f"<span style='color: #bf616a;'><b>{provider} Error:</b> "
                    f"No {provider} API key saved. Use "
                    "<b>Options -&gt; Edit API Keys...</b> to add one.</span>"
                )
                return
        else:
            # Preflight check. On failure we no longer dead-end: a prompt is an
            # explicit request for a model answer, so start Ollama and carry on. This
            # also covers Ollama dying mid-session, not just "never reachable at
            # startup". Only a genuine launch failure reports the old error.
            # Ollama is off by default, so the constructor does not fetch the model
            # list any more. Now that the user has actually chosen Ollama, ask for
            # it - once, here, on the user's own action. This is the only place the
            # list is fetched on the send path, and it is why picking Ollama still
            # fills the selector with what is really installed.
            if self._model_combo.count() <= 1:
                self._populate_model_combo()
                model = self.selected_model
            ok, err_msg = check_ollama(DEFAULT_OLLAMA_URL, model)
            if not ok:
                launching = True
                self._status_label.setText(STATUS_LAUNCHING)
                self._set_input_enabled(False)
                started = launch_ollama(DEFAULT_OLLAMA_URL)
                if started:
                    started = wait_for_ollama(
                        DEFAULT_OLLAMA_URL, timeout=OLLAMA_LAUNCH_TIMEOUT
                    )
                if not started:
                    self._set_input_enabled(True)
                    self._status_label.setText("Preflight error")
                    self._append_system_message(
                        f"<span style='color: #bf616a;'><b>Ollama Error:</b> {html.escape(err_msg)}</span>"
                    )
                    return
                # Server is up: refresh the selector and re-run the model preflight,
                # because the model the user picked may only now be detectable.
                if self._populate_model_combo():
                    self._model_refresh_timer.stop()
                ok, err_msg = check_ollama(DEFAULT_OLLAMA_URL, self.selected_model)
                if not ok:
                    self._status_label.setText("Preflight error")
                    self._append_system_message(
                        f"<span style='color: #bf616a;'><b>Ollama Error:</b> {html.escape(err_msg)}</span>"
                    )
                    return
                model = self.selected_model

        if provider == PROVIDER_OLLAMA:
            self._set_input_enabled(False)

        # The app's own check of the drawing, before the question goes anywhere.
        # It runs HERE, on the GUI thread, before the input is cleared and before
        # the question is appended to _messages, so a block leaves the typed text
        # in the box (decision D8) and no provider is ever called. With no hook
        # installed neither call happens and the turn proceeds as it always did.
        turn_context = ""
        if self._before_turn_hook is not None:
            blocked = self._before_turn_hook(text)
            if blocked is not None:
                self._status_label.setText("Not sent")
                self._append_system_message(
                    "<span style='color: #bf616a;'><b>Not sent:</b> "
                    f"{html.escape(blocked.reason)}</span>"
                )
                return
        if self._turn_context_hook is not None:
            turn_context = self._turn_context_hook()

        self._prompt_input.clear()

        self._prompt_input.clear()

        self._append_user_message(text)
        self._messages.append({"role": "user", "content": text})

        # Lazy schema initialization directly from MCPServer
        if self._tools_schema is None:
            try:
                self._tools_schema = get_ollama_tools_for_session(self._session)
            except Exception as exc:
                self._append_system_message(
                    f"<span style='color: #bf616a;'><b>Schema Error:</b> Failed to load tool schemas: {exc}</span>"
                )
                self._set_input_enabled(True)
                return

        # Imported at call site, not at module top: app.groq_worker imports
        # AIAssistantWorker from THIS module, so a top-level import would be
        # circular.  Groq runs the same loop as everyone else - the subclass
        # only removes _grounding_call() (the app-forced tool call).
        from app.groq_worker import GroqAssistantWorker

        worker_cls = (
            GroqAssistantWorker if provider == PROVIDER_GROQ else AIAssistantWorker
        )
        self._worker = worker_cls(
            session=self._session,
            messages=self._messages,
            tools_schema=self._tools_schema,
            model=model,
            model_options=self._model_options,
            launching=launching,
            provider=provider,
            # Passed by value for the life of the turn only; the dock keeps no
            # other copy and closeEvent() clears both key fields.
            api_key=self._api_key_for(provider),
            # The app's one short sentence, or "" when no hook is installed - in
            # which case the worker sends the long paragraph exactly as before.
            turn_context=turn_context,
        )
        self._worker.status_changed.connect(self._on_status_changed)
        self._worker.tool_executed.connect(self._on_tool_executed)
        self._worker.circuit_state_changed.connect(self.circuit_state_changed)
        self._worker.turn_completed.connect(self._on_turn_completed)
        self._worker.error.connect(self._on_worker_error)
        self._worker.notice.connect(self._on_worker_notice)
        self._worker.finished.connect(self._on_worker_finished)
        self._worker.start()

    def _on_status_changed(self, text: str):
        self._status_label.setText(text)

    @property
    def last_skill_report(self) -> dict[str, Any] | None:
        """The last successfully run skill's report, or None (S22)."""
        return self._last_skill_report

    @property
    def last_ai_change(self) -> dict[str, Any] | None:
        """The structured change from the latest successful AI tool, or None.

        Replaced on every tool result, so a later read-only or failed call
        cannot leave a stale mutation for the window to adopt. The window
        writes supported changes into the drawing itself - see
        `EditorWindow._adopt_ai_change` - so they survive Compile and Solve.
        """
        return self._last_ai_change

    def _on_tool_executed(self, name: str, args: dict[str, Any], res: dict[str, Any], ok_str: str):
        self._append_tool_call(name, args, ok_str)
        # S22: keep the report of the last successful skill run so
        # File > Export can write it out. Only ok results count - a
        # skill that failed has no report worth exporting.
        if name == "run_skill" and ok_str == "ok":
            data = res.get("data")
            if isinstance(data, dict):
                self._last_skill_report = dict(data)
                self.skill_report_stored.emit()
        # The window writes an APPLIED change into the drawing, and the
        # structured modification is what it needs. Captured here, where the
        # result is in hand, BEFORE the worker's circuit_state_changed reaches
        # the window (tool_executed is emitted first, so the queued delivery
        # order guarantees this is set by the time the window asks).
        tool_data = res.get("data")
        self._last_ai_change = (
            extract_tool_change(name, args, tool_data)
            if ok_str == "ok" and isinstance(tool_data, dict)
            else None
        )

    def _on_turn_completed(self, answer: str, updated_messages: list):
        self._messages = updated_messages
        self._append_assistant_message(answer)

    def _on_worker_notice(self, text: str):
        """Show a transient worker notice in the chat without failing the turn."""
        self._append_system_message(html.escape(text))

    def _on_worker_error(self, err_msg: str):
        self._status_label.setText("Error")
        self._append_system_message(
            f"<span style='color: #bf616a;'><b>Error:</b> {html.escape(err_msg)}</span>"
        )

    def _on_worker_finished(self):
        self._set_input_enabled(True)
        self._prompt_input.setFocus()

    def _set_input_enabled(self, enabled: bool):
        self._prompt_input.setEnabled(enabled)
        self._send_btn.setEnabled(enabled)
        self._clear_btn.setEnabled(enabled)

    def _stop_model_refresh(self) -> None:
        """Stop the 1s poll and join any in-flight probe.

        Shared by closeEvent() and the destroyed handler, because
        QDockWidget.deleteLater() never runs closeEvent and would otherwise leave
        a QThread alive past the widget. Joining is required, not tidy-up: a
        QThread still running when its object is destroyed prints
        "QThread: Destroyed while thread is still running" and can abort the
        process. Against a stopped Ollama the probe can take ~4.1s, so the wait
        is generous; it is bounded and only ever paid at teardown.
        """
        self._model_refresh_timer.stop()
        worker = self._refresh_worker
        if worker is not None and worker.isRunning():
            worker.wait(5000)
        self._refresh_worker = None

    def __del__(self):
        # QDockWidget.deleteLater() never runs closeEvent, so closeEvent alone
        # cannot be relied on to join the probe. __del__ runs while the Python
        # attributes are still alive - unlike the `destroyed` signal, which Qt
        # emits after the C++ children are already gone and is therefore too
        # late to reach the timer or the thread. Guarded because __del__ also
        # runs on a partially built object if __init__ raised.
        try:
            self._stop_model_refresh()
        except Exception:
            # Interpreter shutdown, or a failure during __init__. There is
            # nothing useful to do here and raising in __del__ is ignored.
            pass

    def closeEvent(self, event):
        if self._worker and self._worker.isRunning():
            self._worker.cancel()
            self._worker.wait(1000)
        # The refresh timer is the dock's only always-running timer; stop it so it
        # cannot outlive the widget and keep hitting /api/tags after close, and
        # join the background probe for the same reason.
        self._stop_model_refresh()
        # Drop the in-memory copies (and the worker's) on close. The PERSISTED
        # keys in QSettings are deliberately left alone - they are the whole point
        # of Options -> Edit API Keys, and MainWindow reloads them next launch.
        self._cloud_keys = {}
        if self._worker is not None:
            self._worker._api_key = ""
        super().closeEvent(event)
