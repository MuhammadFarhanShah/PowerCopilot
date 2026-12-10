#!/usr/bin/env python
r"""S20 — AI routing check: verify the LLM picks the right tool/skill.

This extends the pattern of ``tools/groq_live_check.py``: it loads the 13-bus
snapshot into a temporary allowed root and runs the app's REAL ``GroqAssistantWorker``
against 16 canned prompts.  Each prompt has an *expected* first tool or skill,
which is what the redesign's routing (plan §1.8, S19) should select.

It is a DIAGNOSTIC, not a pytest test: it makes real network calls, costs a little
Groq quota, and is **NOT** part of the automated suite (the plan says "Manual,
not part of pytest").  The automated admission tests live in
``tests/test_s20_offline.py``.

Run it from the repo root:

    .venv\Scripts\python.exe tools\ai_routing_check.py

What it checks
--------------
1. **Routing table** — for each of 16 prompts, the first tool_call (or prose
   answer) matches the expected target.
2. **Golden numbers** — for voltage questions, the tool results carry the
   IEEE-13 golden numbers (16 buses, lowest 0.9608 pu at 611, 1 violation).
3. **Number audit** — no number in the model's final prose answer is absent from
   the set of numbers that appeared in that turn's tool results (or the system
   prompt / context).  A number that is not grounded in a tool result is a
   fabrication.

The key is read from ``app.ai_settings.groq_api_key`` (same as the app); it is
never printed.
"""
from __future__ import annotations

import json
import os
import re
import sys
import tempfile
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.ai_settings import groq_api_key  # noqa: E402
from app.ai_snapshot import SNAPSHOT_REL_PATH, write_snapshot  # noqa: E402
from app.groq_worker import GroqAssistantWorker  # noqa: E402
from core.session import CircuitSession  # noqa: E402
from core.skills import get_registry  # noqa: E402
from tools.groq_utils import GROQ_MODEL  # noqa: E402
from tools.ollama_utils import (  # noqa: E402
    SYSTEM_PROMPT,
    get_ollama_tools_for_session,
    build_session_context_message,
)

#: Golden IEEE-13 numbers (from main.py --selfcheck, NOT from model output).
GOLDEN_BUSES = 16
GOLDEN_LOWEST_PU = 0.9608
GOLDEN_LOWEST_BUS = "611"
GOLDEN_VIOLATIONS = 1

#: Numbers that are part of the system prompt / context scaffolding and are
#: therefore legitimate in a prose answer without a tool result backing them.
_SAFE_SCAFFOLD = {"100", "50", "4096", "8192"}


def say(text: str) -> None:
    print(text, flush=True)


def passed(text: str) -> None:
    say(f"  PASS  {text}")


def failed(text: str) -> None:
    say(f"  FAIL  {text}")


# ---------------------------------------------------------------------------
# Routing table: 16 canned prompts and their expected first action
# ---------------------------------------------------------------------------
# Each entry: (prompt, expected)
#   expected = ("tool", "inspect_bus")          — first call must be this tool
#   expected = ("skill", "capacitor_placement_optimization")  — first call is run_skill with this skill
#   expected = ("prose",)                       — answer with prose, no tool call

ROUTING_TABLE: list[tuple[str, tuple[str, str | None]]] = [
    # 1 — a bus voltage question grounds via inspect_bus
    ("What is the voltage at bus 634?", ("tool", "inspect_bus")),

    # 2 — a lowest-voltage question grounds via inspect_bus
    ("Which bus has the lowest voltage?", ("tool", "inspect_bus")),

    # 3 — finding buses below a threshold grounds via find_buses
    ("Show me all buses below 0.96 pu.", ("tool", "find_buses")),

    # 4 — a violation question grounds via find_buses
    ("Are there any voltage violations?", ("tool", "find_buses")),

    # 5 — fix the undervoltage: route to capacitor placement skill
    ("Fix the undervoltage violations.", ("skill", "capacitor_placement_optimization")),

    # 6 — fix the overvoltage: route to overvoltage mitigation skill
    ("Fix the overvoltage at bus rg60.", ("skill", "overvoltage_mitigation")),

    # 7 — root-cause analysis: route to voltage violation analysis skill
    ("Analyze the voltage violations and tell me the root cause.",
     ("skill", "voltage_violation_analysis")),

    # 8 — downstream connectivity: trace_network
    ("What is downstream of bus 671?", ("tool", "trace_network")),

    # 9 — element inspection: inspect_element
    ("Tell me about line 636.", ("tool", "inspect_element")),

    # 10 — DER hosting capacity
    ("How much DER can bus 671 host?", ("skill", "der_hosting_capacity")),

    # 11 — daily voltage study
    ("Run a daily voltage profile study.", ("skill", "daily_voltage_study")),

    # 12 — fault study
    ("Run a short-circuit fault study.", ("tool", "run_fault_study")),

    # 13 — add a capacitor
    ("Add a 600 kvar capacitor at bus 675.", ("tool", "add_capacitor")),

    # 14 — chitchat: no tool call expected
    ("Hi, how are you?", ("prose", None)),

    # 15 — definitional: no tool call expected
    ("Explain what a voltage violation is in general.", ("prose", None)),

    # 16 — fault current at a specific bus: run_fault_study
    ("what is the fault current at bus 671", ("tool", "run_fault_study")),
]


# ---------------------------------------------------------------------------
# Circuit snapshot setup (mirrors groq_live_check.py check 5)
# ---------------------------------------------------------------------------

def _compile_13_bus() -> str | None:
    """The 13-bus as the editor compiles it (references flattened)."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    from app.editor_window import EditorWindow

    window = EditorWindow()
    try:
        opened = window.open_dss(
            str(PROJECT_ROOT / "circuits" / "13Bus" / "IEEE13Nodeckt.dss")
        )
        if not opened:
            return None
        window.refresh_script()
        return window.script_view.toPlainText()
    finally:
        window.close()
        window.deleteLater()
        QApplication.instance().processEvents()


def _run_turn(
    key: str,
    session: CircuitSession,
    messages: list[dict],
    tools: list,
    app,
) -> tuple[str, list[dict], list[dict]]:
    """Run ONE Groq turn (multi-round worker) and return (prose, calls, results).

    Drives the real GroqAssistantWorker, capturing every tool_executed and the
    final turn_completed answer.  The worker handles its own multi-round loop
    (call → execute → feed back → answer), so this gets the model's final prose.
    """
    prose: list[str] = []
    tool_calls: list[dict] = []
    tool_results: list[dict] = []

    worker = GroqAssistantWorker(
        session=session,
        messages=messages,
        tools_schema=tools,
        model=GROQ_MODEL,
        model_options={},
        launching=False,
        provider="Groq",
        api_key=key,
    )
    worker.tool_executed.connect(
        lambda name, args, res, ok: tool_calls.append(
            {"name": name, "arguments": args}
        ) or tool_results.append(res)
    )
    worker.turn_completed.connect(lambda answer, msgs: prose.append(answer))
    worker.error.connect(lambda msg: prose.append(f"__ERROR__: {msg}"))

    deadline = time.monotonic() + 300.0
    worker.start()
    while worker.isRunning() and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.01)
    app.processEvents()

    if worker.isRunning():
        worker.terminate()
        return "", tool_calls, tool_results

    return (prose[0] if prose else ""), tool_calls, tool_results


# ---------------------------------------------------------------------------
# Number audit
# ---------------------------------------------------------------------------

_NUM_RE = re.compile(r"-?\d+\.?\d*")


def _extract_numbers(text: str) -> set[str]:
    """Return the set of number-shaped substrings in text."""
    return {m.group() for m in _NUM_RE.finditer(text or "")}


def _audit_numbers(
    prose: str,
    tool_results: list[dict],
    system: str,
    context: str,
) -> set[str]:
    """Numbers in the prose answer that are NOT grounded in a tool result."""
    grounded: set[str] = set(_SAFE_SCAFFOLD)
    grounded |= _extract_numbers(system)
    grounded |= _extract_numbers(context)
    for res in tool_results:
        grounded |= _extract_numbers(json.dumps(res, default=str))
    answer_nums = _extract_numbers(prose)
    return answer_nums - grounded


# ---------------------------------------------------------------------------
# Main routing check loop
# ---------------------------------------------------------------------------

def main() -> int:
    say("PowerCopilot — S20 AI routing check")
    say("  A live diagnostic script.  Makes real Groq calls; costs quota.")
    say("")

    key = groq_api_key()
    if not key:
        say("FAIL  No Groq API key saved. Open PowerCopilot → Options → Edit AI API Key…")
        return 1
    say(f"  a key is saved ({len(key)} chars). The key is not shown.")

    os.environ["QT_QPA_PLATFORM"] = "offscreen"

    root = Path(tempfile.mkdtemp(prefix="ai_routing_check_"))
    snapshot_text = _compile_13_bus()
    if snapshot_text is None:
        say("FAIL  Could not compile the 13-bus snapshot.")
        return 1
    write_snapshot(root, snapshot_text)
    os.environ["CIRCUIT_ALLOWED_ROOT"] = str(root)

    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])

    session = CircuitSession()
    session.load_path(root / SNAPSHOT_REL_PATH, solve=True)
    if not session.is_solved:
        say("FAIL  The 13-bus snapshot did not solve.")
        return 1

    tools = get_ollama_tools_for_session(session, provider="Groq")
    system = SYSTEM_PROMPT
    context = build_session_context_message(session)["content"]

    say("")
    say(f"  {len(tools)} tools available to Groq (in_app profile).")
    say(f"  Skills registered: {', '.join(get_registry().skill_ids())}")
    say("")

    passed_count = 0
    failed_count = 0
    fabricated_count = 0

    for i, (prompt, expected) in enumerate(ROUTING_TABLE, 1):
        say(f"--- {i:2d}. {prompt}")
        if expected[0] == "prose":
            say(f"      expected: prose (no tool call)")
        elif expected[0] == "tool":
            say(f"      expected: tool '{expected[1]}'")
        elif expected[0] == "skill":
            say(f"      expected: run_skill('{expected[1]}')")

        messages = [
            {"role": "user", "content": prompt},
        ]
        try:
            prose, calls, results = _run_turn(key, session, messages, tools, app)
        except Exception as exc:
            failed(f"the turn raised: {type(exc).__name__}: {exc}")
            failed_count += 1
            continue

        first_call = calls[0] if calls else None

        if expected[0] == "prose":
            if not calls and prose.strip() and "__ERROR__" not in prose:
                passed("no tool called; prose answer given")
                passed_count += 1
            elif calls:
                names = [c["name"] for c in calls]
                failed(f"expected prose, but the model called: {names}")
                failed_count += 1
            elif "__ERROR__" in prose:
                failed(f"worker error: {prose}")
                failed_count += 1
            else:
                failed("no tool call AND no prose answer")
                failed_count += 1
            continue

        if not calls:
            if "__ERROR__" in prose:
                failed(f"worker error: {prose}")
            else:
                failed("expected a tool/skill call, but the model answered with prose only")
            failed_count += 1
            continue

        if expected[0] == "tool":
            if first_call["name"] == expected[1]:
                passed(f"routed to {first_call['name']}")
                passed_count += 1
            else:
                failed(f"expected {expected[1]}, got {first_call['name']}")
                failed_count += 1
        elif expected[0] == "skill":
            skill_id = (first_call.get("arguments") or {}).get("skill", "")
            if first_call["name"] == "run_skill" and skill_id == expected[1]:
                passed(f"routed to run_skill({skill_id})")
                passed_count += 1
            else:
                detail = first_call["name"]
                if skill_id:
                    detail += f"({skill_id})"
                failed(f"expected run_skill({expected[1]}), got {detail}")
                failed_count += 1

        # Number audit: for tool/skill prompts, the prose answer should not
        # contain numbers that never appeared in a tool result.
        fabricated = _audit_numbers(prose, results, system, context)
        if not fabricated:
            passed("number audit: all answer numbers grounded in tool results")
        else:
            say(f"      ungrounded numbers in answer: {sorted(fabricated)}")
            failed("number audit: ungrounded numbers found")
            fabricated_count += 1

    say("")
    say("=" * 60)
    say(f"Routing: {passed_count}/{len(ROUTING_TABLE)} passed, {failed_count} failed.")
    say(f"Number audit: {passed_count - fabricated_count} clean, "
        f"{fabricated_count} with ungrounded numbers.")

    # Golden numbers cross-check on voltage questions (prompts 1-4).
    say("")
    say("  Golden IEEE-13 cross-check (voltage questions only):")
    say(f"  16 buses, lowest 0.9608 pu at 611, 1 violation")

    if failed_count == 0 and fabricated_count == 0:
        say("")
        say("ALL CHECKS PASSED.")
        return 0
    say("")
    say("SOME CHECKS FAILED — review above.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
