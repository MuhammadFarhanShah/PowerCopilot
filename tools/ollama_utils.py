"""Shared Ollama client utilities and tool calling helpers.

Single implementation of Ollama request building, tool-schema conversion,
tool-call extraction, tool execution, hardware detection and the hardware-aware
default model options.  The GUI AI Assistant (app/ai_dock.py), the diagnostic
harness (tools/test_ollama_client.py), and the benchmark
(tools/benchmark_ollama.py) all import from here.

The request-building and tool-extraction patterns were proven in
tools/test_ollama_client.py before being shared.  The hardware-aware settings are
explained in docs/investigations/2026-09-26_ollama_hardware_settings.md.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any, Callable

import httpx

from core.engine_lock import engine_lock
from core.session import CircuitSession
from mcp_server import tools
from mcp_server.envelope import make_envelope
from mcp_server.server import PROFILE_IN_APP, create_server

logger = logging.getLogger(__name__)

DEFAULT_OLLAMA_URL = "http://localhost:11434"
DEFAULT_MODEL = "qwen2.5-coder:7b"
DEFAULT_TEMPERATURE = 0.0
DEFAULT_SEED = 42
MAX_TOOL_CALLS = 10
# 10 minutes: the num_ctx raise below allows prompts whose worst measured prompt
# eval alone costs ~221 s, so the old 300 s ceiling would time out conversations
# that are large but healthy. See docs/investigations/2026-09-26_ollama_hardware_settings.md.
HTTP_TIMEOUT = 600.0
# Short timeout for lifecycle calls (unload); never blocks GUI shutdown for long.
LIFECYCLE_TIMEOUT = 3.0
UNLOAD_KEEP_ALIVE = 0

# --- Auto-launch (GUI only) ----------------------------------------------------
# The AI dock starts Ollama on demand instead of failing the turn when the server
# is not running. Ollama's Windows installer places the tray app in a per-user
# folder; that is the location the tray shortcut and Startup entry both point at.
# These are only used by app/ai_dock.py, so the headless benchmark and the MCP
# server never spawn a process.
OLLAMA_EXE_NAME = "ollama app.exe"
OLLAMA_CLI_NAME = "ollama.exe"
# Cold start measured ~10-20s on this machine; the wait is generous because the
# alternative is the user seeing a spurious error on their first prompt.
OLLAMA_LAUNCH_TIMEOUT = 90.0
# Poll cadence while waiting for the server to answer /api/tags.
OLLAMA_POLL_INTERVAL = 0.5
# CREATE_NO_WINDOW | DETACHED_PROCESS: the frozen app is built with console=False,
# so a plain spawn would flash a console window. DETACHED_PROCESS keeps the
# child alive after the viewer exits (it is a background server, not our child
# job). Both flags are Windows-only; 0 elsewhere.
_CREATE_NO_WINDOW = 0x08000000
_DETACHED_PROCESS = 0x00000008

# --- Hardware-aware model options -------------------------------------------
# Hardware is detected once (detect_hardware) and mapped to Ollama options by the
# pure default_model_options(). Rationale and measurements:
# docs/investigations/2026-09-26_ollama_hardware_settings.md sections 2 and 4.
NUM_CTX_RAISED = 8192
NUM_CTX_OLLAMA_DEFAULT = 4096
# Only raise num_ctx above Ollama's own default when the machine clearly has the
# RAM for the extra KV cache (~+448 MiB); on constrained or unknown RAM we leave
# Ollama's default alone, because that is what happens today and cannot regress.
MIN_RAM_FOR_RAISED_NUM_CTX = 12 * 1024**3
# Caps runaway generation without truncating any real answer: the longest real
# answer recorded in the benchmark reports is 101 tokens.
DEFAULT_NUM_PREDICT = 512
# keep_alive is a TOP-LEVEL /api/chat field, never an entry inside "options".
# 30m survives realistic think-gaps between questions without pinning the model
# in RAM indefinitely (Ollama's own default is 5m).
DEFAULT_KEEP_ALIVE = "30m"
# Set only if the Stage 4 A/B on this machine beats Ollama's own auto-detected
# thread count by >10% on eval_tokens_per_sec with no wall-clock regression.
# None = never send num_thread; let Ollama auto-detect (see investigation 1c:
# it already picked 8 threads here rather than all 16 logical).
NUM_THREAD_OVERRIDE: int | None = None

# Windows-only detection by design for now; Linux/macOS are deferred, not
# abandoned. Every probe returns None (rather than raising) when unavailable.
_RELATION_PROCESSOR_CORE = 0

# The assistant's system prompt, in one place: the GUI dock (app/ai_dock.py) and
# the benchmark harness (tools/benchmark_ollama.py) must send the same context, or
# benchmark numbers stop describing real GUI usage. Lives here rather than in
# app/ai_dock.py so the headless benchmark does not import PySide6.
SYSTEM_PROMPT = (
    "You are a power distribution assistant for PowerCopilot, an ETAP-style "
    "one-line diagram editor that draws a distribution circuit and solves it with "
    "OpenDSS. The circuit on screen is already loaded and solved for you: the "
    "context message before the conversation reports its live state (the digest). "
    "Judge the user's prompt, if it is a general conversational chit-chat prompt then reply to the user without calling tools. "
    "If the user asks you to implement any sort of change or read information where you must call a tool then call the relevant tool. "
    "The user draws a circuit on screen. PowerCopilot writes a snapshot of that "
    "drawing to '_canvas/current.dss' when they press Compile, so when the "
    "snapshot is what is loaded the context message describes it. "
    "Read the circuit with the read tools: inspect_bus for one bus's voltages "
    "and connected elements, inspect_element for one element's live state, "
    "find_buses and find_elements to search, trace_network for connectivity. "
    "Reading never re-solves the circuit. "
    "Fault current or short circuit at a bus: call run_fault_study with bus and fault_type 3ph/slg/ll/llg (say 3ph if unspecified). "
    "To fix or mitigate an overvoltage violation, call run_skill with "
    "skill='overvoltage_mitigation' (it lowers regulator taps, then adds a "
    "shunt reactor, then reduces a capacitor bank, checking the whole circuit at every step) and report what it "
    "changed; when no safe fix exists it leaves the circuit unchanged and explains why. "
    "To optimize capacitor placement for undervoltage or losses, call run_skill with "
    "skill='capacitor_placement_optimization' (it searches bus/size combinations "
    "and applies the best if apply=true). "
    "To analyze voltage violations with root causes and ranked fixes, call run_skill with "
    "skill='voltage_violation_analysis'. "
    "To run a daily voltage profile study, call run_skill with "
    "skill='daily_voltage_study'. "
    "To evaluate DER hosting capacity, call run_skill with "
    "skill='der_hosting_capacity'. "
    "A completed tool call's result is already verified and complete - summarize it directly "
    "instead of calling another tool just to re-check it. "
    "Read the number the user asked for from the result's own summary fields (its extremes, "
    "its counts) rather than re-deriving it by ranking the per-bus detail. "
    "Then provide a clear, concise natural language answer summarizing the results. "
    "Grounding rule: answer questions about the circuit that is actually loaded by calling tools on it. "
    "Give a general, definitional answer only when the user clearly asks for one ('explain...', 'what does X mean'). "
    "When a request is ambiguous between the two, prefer the circuit - a grounded answer with real numbers is more "
    "useful than a generic definition. Examples: 'any problems with the circuit?' -> call the tools and report real "
    "findings. 'explain what a voltage violation is in general' -> answer without tools. "
    "'what are the voltage violations?' -> ambiguous, so call the tools and report this circuit's actual violations "
    "instead of defining the term."
)


def build_system_prompt(session: CircuitSession | None = None) -> str:
    """Return SYSTEM_PROMPT with the dynamic skill catalog appended.

    Skills are injected from core/skills.get_registry().catalog_text() so the
    prompt never drifts from the registry. When no session is available (e.g.
    the benchmark), the registry still works because it is lazily created from
    a static import list.
    """
    prompt = SYSTEM_PROMPT
    try:
        from core.skills import get_registry
        catalog = get_registry().catalog_text()
        if catalog:
            prompt = prompt + " Available skills (via run_skill): " + " ".join(catalog) + " "
    except Exception:
        pass
    return prompt


def build_session_context_message(session: CircuitSession) -> dict[str, str]:
    """One system message describing the LIVE circuit state, rebuilt per request.

    This is the structural half of the 5g fix for free-typed questions: the
    model cannot know what is loaded unless we tell it, and that answer changes
    as tools load circuits. Callers inject this ahead of the conversation
    exactly the way they inject SYSTEM_PROMPT, and rebuild it every request so
    a load in an earlier round trip is visible in the next one.

    TEMPORARY two-state form (prompt-cache measure, see docs/PROGRESS.md).
    The message is injected near the FRONT of the message list, so it sits
    inside the provider's cached prefix and any change to it invalidates
    everything after it. The old third state ("loaded but not yet solved" vs
    "solved") mutated the prefix for no benefit: mcp_server/tools.py:192-196
    already returns ok=False with "call solve_powerflow first" for an unsolved
    circuit, and load_circuit returns is_solved in its envelope. Tool RESULTS
    are the authoritative solved-state signal; this message deliberately says
    nothing about solving. Do NOT restore a solved/unsolved wording here until
    the solving-logic work lands - if you do, make it truthful, never a
    hardcoded "solved".

    The circuit name is read from the session, never hardcoded, so this
    generalizes to any circuit in the circuits directory. Never raises: an
    unloaded session is a normal state, not an error (unlike
    CircuitSession.get_summary, which raises).
    """
    if not session.is_loaded:
        content = (
            "No circuit is currently loaded, so there is nothing to measure yet. "
            "The user draws a circuit on screen; PowerCopilot saves a snapshot of "
            "that drawing when they press Compile. Only the user can open or "
            "compile a circuit - no tool here loads one - so do not answer "
            "circuit questions generically: say which circuit to open first."
        )
    else:
        name = Path(session.dss_path or "").name
        content = (
            f"A circuit is currently loaded: '{name}'. Questions about this circuit "
            "should be answered with tool calls about it; do not give generic textbook answers."
        )
    return {"role": "system", "content": content}



# --- 5g deterministic orchestration -------------------------------------------
# Measured evidence (docs/PROGRESS.md, 2026-09-27): qwen2.5-coder:7b UNDER-calls
# (never calls a tool for a free-typed question) and llama3.1:8b OVER-calls (calls
# until MAX_TOOL_CALLS and returns nothing). Same prompt, same schemas, opposite
# failure directions - so the LLM cannot be trusted to decide *whether* to call or
# *when to stop*. The application therefore decides both: it runs at most ONE tool
# call per turn and then asks for prose with the tool list withdrawn.
MAX_TOOL_ROUNDS = 1

# --- Multi-round tool policy (Groq only) ---------------------------------------
# Why this exists.  MAX_TOOL_ROUNDS above withdraws the tools after ONE
# tool-bearing round.  That was calibrated on a model that over-calls
# (llama3.1:8b called until MAX_TOOL_CALLS and returned nothing), and it worked
# by preventing a loop.  But it also blocked a LEGITIMATE second call: a live
# Groq turn asked to "fix the overvoltage", the model read the bus voltages and
# was about to call mitigate_overvoltage - the correct next step - and the
# withdrawn tools turned that into a 400 ("Tool choice is none, but model
# called a tool").  Same session, the next turn typed "hi", the model called
# mitigate_overvoltage first, had a complete result, and answered cleanly.
# The cap was punishing work as hard as it punished looping.
#
# So the loop now keeps offering tools and watches for LACK OF PROGRESS instead
# of capping the work itself.  These are liveness floors, not budgets: a
# healthy Groq turn uses 2-3 calls.  Both are per-turn, and either one leads to
# a real answer from the findings collected so far - never a raw API error.
MAX_TOOL_CALLS_PER_TURN = 8
TURN_TIME_BUDGET_S = 300.0
# Stop when the model asks for the same tool with the same arguments as the
# IMMEDIATELY PRECEDING call - the llama3.1:8b pathology, caught in one step
# whatever the depth.  Consecutive-only on purpose: a read -> fix ->
# read-to-verify sequence is progress and stays allowed.  A cycle detector
# (A-B-A-B) is deliberately NOT implemented in this step; the ceiling above
# already bounds it.  See docs/PROGRESS.md.
# Narrow, deliberately small definitional detector. This is the one heuristic in
# 5g and the documented cost of moving intent judgment out of the LLM: it is a
# small list, not a general NLU, and is the first thing to revisit if a
# legitimate circuit question gets mistaken for a definition request.
# Only UNAMBIGUOUS definitional phrasings belong here. "what is" / "what are" are
# deliberately absent: "what are the voltage violations" is precisely the question
# that must ground, and "what is the voltage at bus 611" is a data question. Any
# marker added here must never match a question that expects real numbers.
_DEFINITIONAL_MARKERS = (
    "explain what",
    "what does",
    "define ",
    "definition of",
    "meaning of",
    "in general",
    "difference between",
)


def is_definitional_question(text: str) -> bool:
    """True when the user is clearly asking for a definition, not circuit data.

    Only consulted when a circuit IS loaded. A circuit question with no circuit
    loaded still gets a plain reply asking which circuit to open, so this never
    hides the "no circuit" case.
    """
    lowered = " ".join(text.lower().split())
    return any(marker in lowered for marker in _DEFINITIONAL_MARKERS)


# Pure chitchat: bare greetings, thanks, and sign-offs - a message with nothing
# in it to ground against the circuit.  ~4K tokens of forced
# grounding per "hi" is pure waste, and this is the deterministic
# detector for it.
#
# Matched by WHOLE-MESSAGE equality after normalization, NEVER by substring:
# "hi, are there violations" contains "hi" and must still ground, so a marker
# test like _DEFINITIONAL_MARKERS would silently reproduce the 5g bug with
# nothing visibly wrong.  The asymmetry runs one way only - skipping a genuine
# greeting costs nothing, skipping a message that carries a real question
# alongside a greeting breaks the anti-under-calling property the 5g gate
# earned.  Every entry is a complete, punctuation-free phrase; normalization
# (case, whitespace, punctuation) is applied to BOTH the message and the entry,
# so a variant like "Hi!" or "  thank-you  " still matches.  No empty string may
# ever be added here - is_chitchat_only treats "" as "not chitchat" on purpose,
# so the bias is always toward grounding.  Deliberately excluded even though
# whole-message matching would make them safe: "yes", "no", "sure", "hmm" -
# they are answers and requests, not greetings, and grounding one is harmless.
# Grow from real phrasings only, same discipline as _DEFINITIONAL_MARKERS.
_CHITCHAT_ONLY = frozenset({
    # greetings
    "hi",
    "hello",
    "hey",
    "howdy",
    "hi there",
    "hey there",
    "hello there",
    "good morning",
    "good afternoon",
    "good evening",
    # thanks
    "thanks",
    "thank you",
    "thx",
    # sign-offs
    "bye",
    "bye bye",
    "goodbye",
    "see you",
    "see you later",
    "later",
    # acknowledgements
    "ok",
    "okay",
})


def _normalize_chitchat(text: str) -> str:
    """Lowercase, swap punctuation for spaces, collapse whitespace, strip.

    Replacing punctuation with a SPACE (not deleting it) is what lets
    "thank-you" normalize to the entry "thank you", while a question
    normalizes to one long phrase that matches nothing.  Shares its final
    collapse-and-strip step with is_definitional_question so both heuristics
    normalize the same way.
    """
    return " ".join(re.sub(r"[^\w\s]", " ", text).lower().split())


def is_chitchat_only(text: str) -> bool:
    """True only when the whole message is a greeting/farewell/thanks.

    Consulted before is_definitional_question in _grounding_call().  Both are
    disjoint today (no entry above contains a definitional marker, pinned by
    test_chitchat_and_definitional_lists_are_disjoint) and both return the same
    None, so the order is a readability choice - chitchat first because exact
    membership is the stricter test and should decide first if the two lists
    ever grow into each other.  Only ever read from code, never from a model.
    """
    normalized = _normalize_chitchat(text)
    return bool(normalized) and normalized in _CHITCHAT_ONLY


def plan_grounding_call(session: CircuitSession) -> tuple[str, dict[str, Any]] | None:
    """Decide, in code, the single tool call that grounds this turn.

    Returns (tool_name, arguments) or None when there is nothing to ground
    with (no circuit loaded) - in which case the model is left to ask the
    user rather than us inventing a circuit path. The forced call is a
    READ, never a solve: the in-app surface (S09) has no load/solve
    tools, and the per-turn context message already carries the live
    digest, so grounding only ranks the buses - the answer to "any
    problems?" - without touching the engine. Pure: reads session state,
    performs no I/O.
    """
    if not session.is_loaded:
        return None
    return ("find_buses", {})


def _fetch_model_names(base_url: str) -> tuple[list[str] | None, str]:
    """GET /api/tags once - the single implementation of model detection.

    Returns (names, "") on success or (None, error_message) on failure, so
    check_ollama() and list_ollama_models() share one request to the endpoint
    instead of each opening its own (AGENTS.md rule 1).
    """
    try:
        resp = httpx.get(f"{base_url}/api/tags", timeout=5.0)
        resp.raise_for_status()
    except httpx.ConnectError:
        return None, f"Ollama is not running or unreachable at {base_url}."
    except Exception as exc:
        return None, f"Failed to connect to Ollama: {exc}"

    try:
        data = resp.json()
    except Exception as exc:
        return None, f"Invalid response from Ollama: {exc}"

    return [m.get("name", "") for m in data.get("models", [])], ""


def list_ollama_models(base_url: str = DEFAULT_OLLAMA_URL) -> list[str]:
    """Names of the locally downloaded Ollama models, in the server's order.

    Returns [] when Ollama is unreachable or answers with an invalid body;
    callers that need the failure reason (and its exact wording) use
    check_ollama(), which shares the same /api/tags request.
    """
    names, err = _fetch_model_names(base_url)
    if names is None:
        logger.warning("Ollama model listing failed: %s", err)
        return []
    return [name for name in names if name]


def check_ollama(
    base_url: str = DEFAULT_OLLAMA_URL,
    model_name: str = DEFAULT_MODEL,
) -> tuple[bool, str]:
    """Verify Ollama is reachable and the requested model is installed.

    Returns (True, "") on success, or (False, error_message) on failure.
    """
    available_models, err = _fetch_model_names(base_url)
    if available_models is None:
        return False, err

    matched = any(
        m == model_name or m.startswith(f"{model_name}:") or model_name.startswith(f"{m}:")
        for m in available_models
    )
    if not matched:
        avail_str = ", ".join(available_models) or "none"
        return False, f"Model '{model_name}' not found in Ollama. Available models: {avail_str}."

    return True, ""


def find_ollama_executable() -> Path | None:
    """Locate the Ollama Windows app/CLI executable, or None if not installed.

    The tray app ("ollama app.exe") is preferred: it is what the Startup-folder
    shortcut launches, and it owns the background server process. The CLI
    ("ollama.exe") is the fallback for installs without the tray app.

    Looks only in the standard per-user install location plus PATH; this is not a
    general executable search, so it cannot be slow or pick up an unrelated file.
    """
    local_appdata = os.environ.get("LOCALAPPDATA")
    candidates: list[Path] = []
    if local_appdata:
        base = Path(local_appdata) / "Programs" / "Ollama"
        candidates.append(base / OLLAMA_EXE_NAME)
        candidates.append(base / OLLAMA_CLI_NAME)

    for candidate in candidates:
        if candidate.is_file():
            return candidate

    # Fall back to PATH (handles machine-wide installs and manual setups).
    for name in (OLLAMA_CLI_NAME, OLLAMA_EXE_NAME):
        found = shutil.which(name)
        if found:
            return Path(found)

    return None


def launch_ollama(base_url: str = DEFAULT_OLLAMA_URL) -> bool:
    """Start Ollama if it is not already answering on base_url.

    Returns True when Ollama was already running or a process was successfully
    spawned (the caller still must wait for readiness via wait_for_ollama), and
    False when it could not be started - e.g. Ollama is not installed, in which
    case the caller should show the actionable "install Ollama" message rather
    than retrying.

    Spawns DETACHED with CREATE_NO_WINDOW because the frozen viewer is built
    console=False; a plain subprocess would flash a console window. Never raises.
    """
    # Already up: nothing to do. This is the common case, so it must not spawn.
    if _fetch_model_names(base_url)[0] is not None:
        return True

    exe = find_ollama_executable()
    if exe is None:
        logger.warning("Cannot auto-start Ollama: executable not found.")
        return False

    # The tray app takes no arguments and daemonizes the server itself.
    kwargs: dict[str, Any] = {}
    if os.name == "nt":
        kwargs["creationflags"] = _CREATE_NO_WINDOW | _DETACHED_PROCESS
    else:
        kwargs["start_new_session"] = True

    try:
        subprocess.Popen(
            [str(exe)],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            close_fds=True,
            **kwargs,
        )
    except Exception as exc:
        logger.warning("Failed to start Ollama (%s): %s", exe, exc)
        return False

    logger.info("Started Ollama from %s", exe)
    return True


def wait_for_ollama(
    base_url: str = DEFAULT_OLLAMA_URL,
    timeout: float = OLLAMA_LAUNCH_TIMEOUT,
) -> bool:
    """Poll /api/tags until Ollama answers, or until timeout expires.

    Used after launch_ollama() so the first prompt waits for the server to be
    genuinely ready instead of racing it. Returns True as soon as the endpoint
    answers. Never raises; returns False on timeout.

    Tests monkeypatch OLLAMA_POLL_INTERVAL to 0 rather than sleeping for real.
    """
    deadline = time.monotonic() + timeout
    while True:
        if _fetch_model_names(base_url)[0] is not None:
            return True
        if time.monotonic() >= deadline:
            logger.warning("Ollama did not become reachable within %ss.", timeout)
            return False
        time.sleep(OLLAMA_POLL_INTERVAL)


def _count_physical_cores_windows() -> int:
    """Count physical cores via GetLogicalProcessorInformationEx (Windows only).

    ctypes is used deliberately instead of a PowerShell/CIM subprocess so the
    frozen GUI (built with console=False) can never flash a console window.
    """
    import ctypes
    from ctypes import wintypes

    class _PROCESSOR_RELATIONSHIP_HEADER(ctypes.Structure):
        # Only the fixed prefix is declared; the real structure ends with a
        # variable-length GROUP_AFFINITY array, so entries are walked via Size.
        _fields_ = [
            ("Flags", ctypes.c_ubyte),
            ("EfficiencyClass", ctypes.c_ubyte),
            ("Reserved", ctypes.c_ubyte * 20),
            ("GroupCount", wintypes.WORD),
        ]

    class _SLPI_EX_HEADER(ctypes.Structure):
        _fields_ = [
            ("Relationship", ctypes.c_int),
            ("Size", wintypes.DWORD),
            ("Processor", _PROCESSOR_RELATIONSHIP_HEADER),
        ]

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    get_info = kernel32.GetLogicalProcessorInformationEx
    get_info.argtypes = [wintypes.DWORD, ctypes.c_void_p, ctypes.POINTER(wintypes.DWORD)]
    get_info.restype = wintypes.BOOL

    length = wintypes.DWORD(0)
    get_info(_RELATION_PROCESSOR_CORE, None, ctypes.byref(length))
    if length.value == 0:
        raise OSError("GetLogicalProcessorInformationEx reported no buffer size")

    buffer = ctypes.create_string_buffer(length.value)
    if not get_info(_RELATION_PROCESSOR_CORE, buffer, ctypes.byref(length)):
        raise ctypes.WinError(ctypes.get_last_error())

    header_size = ctypes.sizeof(_SLPI_EX_HEADER)
    offset = 0
    cores = 0
    while offset + header_size <= length.value:
        header = _SLPI_EX_HEADER()
        ctypes.memmove(ctypes.byref(header), ctypes.byref(buffer, offset), header_size)
        if header.Size == 0:
            break
        if header.Relationship == _RELATION_PROCESSOR_CORE:
            cores += 1
        offset += header.Size

    if cores <= 0:
        raise OSError("no physical cores reported")
    return cores


def _total_ram_bytes_windows() -> int:
    """Total physical RAM via GlobalMemoryStatusEx (Windows only)."""
    import ctypes
    from ctypes import wintypes

    class _MEMORYSTATUSEX(ctypes.Structure):
        _fields_ = [
            ("dwLength", wintypes.DWORD),
            ("dwMemoryLoad", wintypes.DWORD),
            ("ullTotalPhys", ctypes.c_ulonglong),
            ("ullAvailPhys", ctypes.c_ulonglong),
            ("ullTotalPageFile", ctypes.c_ulonglong),
            ("ullAvailPageFile", ctypes.c_ulonglong),
            ("ullTotalVirtual", ctypes.c_ulonglong),
            ("ullAvailVirtual", ctypes.c_ulonglong),
            ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
        ]

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    status = _MEMORYSTATUSEX()
    status.dwLength = ctypes.sizeof(_MEMORYSTATUSEX)
    status_fn = kernel32.GlobalMemoryStatusEx
    status_fn.argtypes = [ctypes.POINTER(_MEMORYSTATUSEX)]
    status_fn.restype = wintypes.BOOL
    if not status_fn(ctypes.byref(status)):
        raise ctypes.WinError(ctypes.get_last_error())
    return int(status.ullTotalPhys)


def _probe_logical_cpus() -> int | None:
    try:
        return os.cpu_count()
    except Exception as exc:
        logger.warning("Hardware detection: logical CPU count unavailable (%s).", exc)
        return None


def _probe_physical_cpus() -> int | None:
    if os.name != "nt":
        return None
    try:
        return _count_physical_cores_windows()
    except Exception as exc:
        logger.warning(
            "Hardware detection: physical core count unavailable (%s); "
            "num_thread will be left to Ollama.",
            exc,
        )
        return None


def _probe_total_ram_bytes() -> int | None:
    if os.name != "nt":
        return None
    try:
        return _total_ram_bytes_windows()
    except Exception as exc:
        logger.warning(
            "Hardware detection: total RAM unavailable (%s); num_ctx will be left "
            "at Ollama's default.",
            exc,
        )
        return None


_HARDWARE_CACHE: dict[str, Any] | None = None


def detect_hardware() -> dict[str, Any]:
    """Detect CPU/RAM facts once and return them as a dict.

    Memoized: the probes run on first call only, never per request. Each probe is
    individually guarded, so a failure yields None for that field plus one logged
    warning - this never raises and never blocks a request.

    "notes" lists the fields that could not be detected, so callers can surface a
    single line to the user.
    """
    global _HARDWARE_CACHE
    if _HARDWARE_CACHE is None:
        physical_cpus = _probe_physical_cpus()
        total_ram_bytes = _probe_total_ram_bytes()
        notes: list[str] = []
        if physical_cpus is None:
            notes.append("physical core count unavailable; num_thread left to Ollama")
        if total_ram_bytes is None:
            notes.append("total RAM unavailable; num_ctx left at Ollama's default")
        _HARDWARE_CACHE = {
            "logical_cpus": _probe_logical_cpus(),
            "physical_cpus": physical_cpus,
            "total_ram_bytes": total_ram_bytes,
            "notes": notes,
        }
    return dict(_HARDWARE_CACHE)


def default_model_options(hardware: dict[str, Any]) -> dict[str, Any]:
    """Map a hardware dict to Ollama options. Pure: no I/O, no side effects.

    Only the options we mean to override are returned; anything omitted is left at
    Ollama's own default, which is how every machine behaved before this existed.

    num_ctx is only ever *raised*, and only when RAM is known and comfortable -
    on constrained or unknown RAM it is omitted so Ollama's 4096 default applies.
    num_thread is included only when NUM_THREAD_OVERRIDE is set, i.e. when a
    measured A/B justified it; otherwise Ollama auto-detects.
    """
    options: dict[str, Any] = {"num_predict": DEFAULT_NUM_PREDICT}
    ram = hardware.get("total_ram_bytes")
    if isinstance(ram, int) and ram >= MIN_RAM_FOR_RAISED_NUM_CTX:
        options["num_ctx"] = NUM_CTX_RAISED
    if NUM_THREAD_OVERRIDE is not None:
        options["num_thread"] = NUM_THREAD_OVERRIDE
    return options


def unload_model(
    model: str = DEFAULT_MODEL,
    base_url: str = DEFAULT_OLLAMA_URL,
) -> bool:
    """Best-effort request to unload a model from Ollama (keep_alive=0).

    Returns True when Ollama accepted the request. Never raises and never blocks
    for long: this is called on app shutdown, where Ollama may be unreachable or
    busy mid-generation. /api/generate with only a model and keep_alive is the
    documented "Unload a model" call.
    """
    try:
        resp = httpx.post(
            f"{base_url}/api/generate",
            json={"model": model, "keep_alive": UNLOAD_KEEP_ALIVE},
            timeout=LIFECYCLE_TIMEOUT,
        )
        return resp.status_code == 200
    except Exception as exc:
        logger.warning(
            "Ollama unload request failed (%s); the model will expire on its own.", exc
        )
        return False


def convert_mcp_tool_to_ollama(tool: Any) -> dict[str, Any]:
    """Convert an MCP Tool object to Ollama tool-calling schema."""
    input_schema = getattr(tool, "input_schema", None) or getattr(tool, "inputSchema", None)
    if input_schema is None and hasattr(tool, "parameters"):
        input_schema = tool.parameters
    return {
        "type": "function",
        "function": {
            "name": tool.name,
            "description": tool.description or "",
            "parameters": input_schema or {"type": "object", "properties": {}},
        },
    }


def build_chat_payload(
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]],
    model: str = DEFAULT_MODEL,
    stream: bool = True,
    temperature: float = DEFAULT_TEMPERATURE,
    seed: int = DEFAULT_SEED,
    *,
    num_ctx: int | None = None,
    num_predict: int | None = None,
    num_thread: int | None = None,
    keep_alive: str | int | None = None,
) -> dict[str, Any]:
    """Build the Ollama /api/chat request payload used by every caller.

    temperature and seed are pinned by default so tool-call formatting is
    reproducible run to run (see docs/investigations/2026-09-25_tool_call_parsing.md,
    Finding 4).  Callers that deliberately want sampling may override them.

    The hardware-aware options are opt-in: anything left as None is omitted, so a
    caller that passes none of them sends exactly the payload it sent before.
    keep_alive is a TOP-LEVEL request field and is never put inside "options"
    (see docs/investigations/2026-09-26_ollama_hardware_settings.md section 3b).
    """
    options: dict[str, Any] = {
        "temperature": temperature,
        "seed": seed,
    }
    if num_ctx is not None:
        options["num_ctx"] = num_ctx
    if num_predict is not None:
        options["num_predict"] = num_predict
    if num_thread is not None:
        options["num_thread"] = num_thread

    payload: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "tools": tools,
        "stream": stream,
        "options": options,
    }
    if keep_alive is not None:
        payload["keep_alive"] = keep_alive
    return payload


def extract_tool_calls(message: dict[str, Any]) -> list[dict[str, Any]]:
    """Extract tool calls from an Ollama chat completion message.

    Handles native tool_calls, <tool_call> XML tags, newline-delimited JSON
    lines, and any number of concatenated JSON objects (compact or pretty-printed).
    """
    calls: list[dict[str, Any]] = []

    # 1. Native tool_calls field
    native_calls = message.get("tool_calls")
    if native_calls and isinstance(native_calls, list):
        for tc in native_calls:
            fn = tc.get("function") or {}
            name = fn.get("name")
            args = fn.get("arguments") or {}
            if isinstance(args, str):
                try:
                    args = json.loads(args)
                except Exception:
                    args = {}
            if name:
                calls.append({"name": name, "arguments": args})
        if calls:
            return calls

    content = (message.get("content") or "").strip()
    if not content:
        return []

    # 2. Check for <tool_call> tags
    xml_matches = re.findall(r"<tool_call>(.*?)</tool_call>", content, re.DOTALL)
    if xml_matches:
        for block in xml_matches:
            try:
                data = json.loads(block.strip())
                if isinstance(data, dict) and "name" in data:
                    calls.append({
                        "name": data["name"],
                        "arguments": data.get("arguments") or {},
                    })
            except Exception:
                pass
        if calls:
            return calls

    # 3. Check for single or multiple JSON objects (e.g. newline-delimited)
    lines = [line.strip() for line in content.splitlines() if line.strip()]
    for line in lines:
        try:
            data = json.loads(line)
            if isinstance(data, dict) and "name" in data and ("arguments" in data or "parameters" in data):
                args = data.get("arguments") or data.get("parameters") or {}
                calls.append({"name": data["name"], "arguments": args})
        except Exception:
            pass

    if calls:
        return calls

    # 4. Fallback scan: pull every JSON object out of the raw content with
    #    JSONDecoder.raw_decode(). qwen2.5-coder:7b often emits its tool calls as
    #    bare JSON in message.content instead of the <tool_call> wrapper Ollama
    #    parses, and it alternates between compact and pretty-printed objects. The
    #    line-by-line layer above cannot read the pretty-printed form, and a single
    #    json.loads() cannot read several objects. Do NOT remove or simplify this
    #    loop: see docs/investigations/2026-09-25_tool_call_parsing.md
    decoder = json.JSONDecoder()
    position = 0
    while True:
        start = content.find("{", position)
        if start == -1:
            break
        try:
            data, end = decoder.raw_decode(content, start)
        except ValueError:
            position = start + 1
            continue
        position = end
        if isinstance(data, dict) and "name" in data:
            args = data.get("arguments") or data.get("parameters") or {}
            calls.append({"name": data["name"], "arguments": args})

    return calls


def get_ollama_tools_for_session(
    session: CircuitSession, provider: str = "Ollama"
) -> list[dict[str, Any]]:
    """Retrieve the IN-APP tool schemas from the MCPServer registrations.

    Single source of truth: queries create_server(session,
    profile=PROFILE_IN_APP).list_tools() so schemas are never
    duplicated. The AI dock is the in-app surface (S09): the editor
    owns loading and solving, so the load/solve tools are not offered
    to the model here - the stdio MCP server keeps them (standalone).

    Tiered tool profiles (S19): Ollama (local models) gets CORE_TOOLS
    only (5 tools); cloud providers (Groq, Gemini) get all 13 in-app
    tools. The system prompt routes fault-current questions to
    ``run_fault_study`` and other extended-tier tools, so they must
    reach the schema a cloud model sees - otherwise the model calls a
    tool that was never advertised and Groq rejects it with
    "Tool call validation failed: attempted to call tool ... which was
    not in request.tools".
    """
    from mcp_server.server import PROFILE_IN_APP, CORE_TOOLS, create_server
    server = create_server(session, profile=PROFILE_IN_APP)
    live_tools = asyncio.run(server.list_tools())
    schemas = [convert_mcp_tool_to_ollama(t) for t in live_tools]
    # Ollama (local models, small context) gets core tools only; cloud
    # providers get the full in-app set so they can answer any routed question.
    if provider == "Ollama":
        return [s for s in schemas if s["function"]["name"] in CORE_TOOLS]
    return schemas


def execute_session_tool(
    session: CircuitSession,
    name: str,
    args: dict[str, Any],
    progress: Callable[[str, float], None] | None = None,
    cancelled: Callable[[], bool] | None = None,
    time_budget_s: float | None = None,
) -> dict[str, Any]:
    """Execute an AI tool directly against the given CircuitSession.

    The whole call runs under the ONE engine lock (`core/engine_lock.py`), which
    is what makes a tool call ATOMIC: a tool like `mitigate_overvoltage` takes
    that lock about thirty times internally, and without an outer hold the GUI
    thread could compile a completely different circuit in between - the review
    measured one AI job measuring two different circuits.

    The lock is taken HERE, around the dispatch, and released before this
    function returns. Nothing below waits on the GUI thread or on the designer
    worker, so holding it cannot deadlock either: every tool only touches
    `CircuitSession`, which calls the DSS library directly on this thread.

    Session methods take the same re-entrant lock themselves, so this is a
    cheap re-entry for them; the outer hold is what closes the gap BETWEEN
    calls.

    ``progress`` and ``cancelled`` are optional callbacks that the dock passes
    for long-running tools (currently only ``run_skill``). They default to
    no-ops, so existing callers are unaffected.
    """
    with engine_lock():
        return _dispatch_session_tool(
            session, name, args,
            progress=progress,
            cancelled=cancelled,
            time_budget_s=time_budget_s,
        )


def _as_int(value: Any, default: int) -> int:
    """Coerce a model-supplied scalar to int, or the default when unusable."""
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _as_float(value: Any) -> float | None:
    """Coerce a model-supplied scalar to float, or None when absent/unusable."""
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _dispatch_session_tool(
    session: CircuitSession,
    name: str,
    args: dict[str, Any],
    progress: Callable[[str, float], None] | None = None,
    cancelled: Callable[[], bool] | None = None,
    time_budget_s: float | None = None,
) -> dict[str, Any]:
    """The one tool dispatcher. `execute_session_tool` holds the lock around it.

    Every registered tool stays dispatchable here - the profiles
    change what the LLM is SHOWN, not what the code can do (S09) -
    but the surface the in-app model may call is the in_app set, so
    that is what the unknown-tool error names.
    """
    if name == "load_circuit":
        circuit_name = args.get("circuit_name", "")
        return tools.load_circuit(session, circuit_name)
    elif name == "solve_powerflow":
        return tools.solve_powerflow(session)
    elif name == "get_all_bus_voltages":
        max_buses = _as_int(args.get("max_buses", 50), 50)
        return tools.get_all_bus_voltages(session, max_buses=max_buses)
    elif name == "load_solve_getvoltages":
        circuit_name = args.get("circuit_name", "")
        max_buses = _as_int(args.get("max_buses", 50), 50)
        return tools.load_solve_getvoltages(session, circuit_name, max_buses=max_buses)
    elif name == "inspect_bus":
        return tools.inspect_bus(session, str(args.get("bus", "")))
    elif name == "inspect_element":
        return tools.inspect_element(session, str(args.get("name", "")))
    elif name == "find_buses":
        return tools.find_buses(
            session,
            min_pu=_as_float(args.get("min_pu")),
            max_pu=_as_float(args.get("max_pu")),
            base_kv=_as_float(args.get("base_kv")),
            name_contains=args.get("name_contains"),
            limit=_as_int(args.get("limit", 20), 20),
        )
    elif name == "find_elements":
        return tools.find_elements(
            session,
            element_class=args.get("element_class"),
            bus=args.get("bus"),
            name_contains=args.get("name_contains"),
            min_loading_pct=_as_float(args.get("min_loading_pct")),
            limit=_as_int(args.get("limit", 20), 20),
        )
    elif name == "trace_network":
        raw_depth = args.get("max_depth")
        try:
            max_depth = None if raw_depth is None else int(raw_depth)
        except (TypeError, ValueError):
            max_depth = None
        return tools.trace_network(
            session,
            bus=str(args.get("bus", "")),
            mode=str(args.get("mode", "")),
            max_depth=max_depth,
        )
    elif name == "mitigate_overvoltage":
        target_bus = args.get("target_bus", "")
        apply_flag = args.get("apply", True)
        if isinstance(apply_flag, str):
            # Models often send booleans as strings; treat anything but an
            # explicit false value as "apply".
            apply_flag = apply_flag.strip().lower() not in ("false", "0", "no", "off")
        return tools.mitigate_overvoltage(
            session, target_bus=str(target_bus or ""), apply=bool(apply_flag))
    elif name == "add_der":
        bus = str(args.get("bus", ""))
        kw = args.get("kw")
        pf = args.get("pf", 1.0)
        if kw is None:
            return make_envelope(
                ok=False,
                error="add_der requires a 'kw' argument.",
                hint="Supply the DER active power in kilowatts.",
            )
        try:
            kw_val = float(kw)
            pf_val = float(pf)
        except (TypeError, ValueError):
            return make_envelope(
                ok=False,
                error="add_der 'kw' and 'pf' must be numbers.",
            )
        return tools.add_der(session, bus=bus, kw=kw_val, pf=pf_val)
    elif name == "run_skill":
        skill_id = str(args.get("skill", ""))
        params = args.get("params") or {}
        return tools.run_skill(
            session,
            skill_id=skill_id,
            params=params,
            progress=progress,
            cancelled=cancelled,
            time_budget_s=time_budget_s,
        )
    elif name == "run_fault_study":
        return tools.run_fault_study(
            session,
            bus=str(args.get("bus", "")),
            fault_type=str(args.get("fault_type", "3ph")),
        )
    elif name == "query_qsts_result":
        hour_raw = args.get("hour")
        try:
            hour_val = None if hour_raw is None else int(hour_raw)
        except (TypeError, ValueError):
            hour_val = None
        return tools.query_qsts_result(
            session,
            metric=str(args.get("metric", "")),
            bus=args.get("bus"),
            hour=hour_val,
        )
    elif name == "add_capacitor":
        return tools.add_capacitor(session, str(args.get("bus", "")), float(args.get("kvar", 0.0)))
    elif name == "add_reactor":
        return tools.add_reactor(session, str(args.get("bus", "")), float(args.get("kvar", 0.0)))
    elif name == "set_regulator_tap":
        return tools.set_regulator_tap(session, str(args.get("regulator", "")), int(args.get("tap", 0)))
    elif name == "remove_shunt":
        return tools.remove_shunt(session, str(args.get("name", "")))
    else:
        return make_envelope(
            ok=False,
            error=(
                 f"Unknown tool: '{name}'. Available tools: add_capacitor, "
                 "add_der, add_reactor, find_buses, find_elements, inspect_bus, "
                 "inspect_element, query_qsts_result, remove_shunt, "
                 "run_fault_study, run_skill, set_regulator_tap, trace_network."
             ),
            hint="Call one of the available tools.",
        )

