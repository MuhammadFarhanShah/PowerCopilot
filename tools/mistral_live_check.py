#!/usr/bin/env python
"""Check that the Mistral path in PowerCopilot actually works, live.

Run it from the repo root:

    .\\.venv\\Scripts\\python.exe tools\\mistral_live_check.py

It is opt-in: it only runs when POWERCP_LIVE_MISTRAL=1 is set in the
environment AND the Mistral key is present in QSettings. It makes real network
calls and costs a little Mistral quota, so it must never be run by CI.

It prints PASS or FAIL for five things, in plain words, and stops at the first
failure so the next step is obvious. It is a DIAGNOSTIC, not a test.

**The key is never printed.** It is read from exactly the place the app reads it
(`app/ai_settings.mistral_api_key`), and only its presence is reported.

The last check runs the app's real shared OpenAI-compatible client path,
driven by MISTRAL_CONFIG, against the 13-bus snapshot, and judges the TOOL
RESULTS - 16 buses, lowest voltage 0.9608 pu at bus 611 - not the model's
wording. A model that says the right thing without calling a tool has not
worked; one that calls the tools and gets those numbers has.
"""
from __future__ import annotations

import os
import sys
import tempfile
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

if not os.environ.get("POWERCP_LIVE_MISTRAL"):
    print("Skipping: set POWERCP_LIVE_MISTRAL=1 to run the live Mistral check.")
    sys.exit(0)

import httpx  # noqa: E402

from app.ai_settings import mistral_api_key  # noqa: E402
from app.ai_snapshot import SNAPSHOT_REL_PATH, write_snapshot  # noqa: E402
from core.session import CircuitSession  # noqa: E402
from tools.openai_compatible import (  # noqa: E402
    MISTRAL_CONFIG,
    MISTRAL_MODEL,
    call_openai_compatible,
)

CHAT_ENDPOINT = "https://api.mistral.ai/v1/chat/completions"

#: The 13-bus reference numbers (from `main.py --selfcheck`), not from any AI output.
EXPECT_BUSES = 16
EXPECT_LOWEST_PU = 0.9608
EXPECT_LOWEST_BUS = "611"


def say(text: str) -> None:
    print(text, flush=True)


def passed(text: str) -> None:
    say(f"PASS  {text}")


def failed(text: str) -> None:
    say(f"FAIL  {text}")


def check_1_key() -> str | None:
    say("--- 1. Is a Mistral API key saved? ---")
    key = mistral_api_key()
    if not key:
        failed(
            "No key found. Open PowerCopilot, choose Options > Edit AI API Key..., "
            "paste your Mistral key, and save. Then run this again."
        )
        return None
    # Length only. Never the value, never a prefix.
    passed(f"a key is saved ({len(key)} characters). The key itself is not shown.")
    return key


def check_2_chat(key: str) -> bool:
    say("")
    say("--- 2. Can we reach Mistral and get an answer? ---")
    from tools.openai_compatible import build_payload

    started = time.perf_counter()
    try:
        text, _calls = call_openai_compatible(
            [
                {"role": "system", "content": "Answer in one short sentence."},
                {"role": "user", "content": "What is a per-unit voltage?"},
            ],
            False,
            key,
            MISTRAL_CONFIG,
            tools=None,
        )
    except Exception as exc:
        failed(f"The chat call failed: {type(exc).__name__}: {exc}")
        return False
    elapsed = time.perf_counter() - started
    if not (text or "").strip():
        failed(f"The model replied with nothing ({elapsed:.1f}s).")
        return False
    passed(f"the model answered in {elapsed:.1f}s ({len(text.strip())} characters).")
    return True


def check_3_tool_calling(key: str, app) -> bool:
    say("")
    say("--- 3. Does it call the circuit tools and get the right numbers? ---")
    say("      This runs the app's real shared client with Mistral's config, against")
    say("      the 13-bus snapshot. The TOOL RESULT is judged, not the wording.")

    # A snapshot of the 13-bus written to a TEMPORARY allowed root, so this check
    # never writes into the repository's circuits folder.
    root = Path(tempfile.mkdtemp(prefix="mistral_live_check_"))
    snapshot_text, app = _compile_13_bus()
    if snapshot_text is None:
        failed("could not produce a snapshot of the 13-bus to test with")
        return False
    write_snapshot(root, snapshot_text)
    # The sandbox root is read per tool call, so this is set before any tool runs.
    os.environ["CIRCUIT_ALLOWED_ROOT"] = str(root)

    from app.ai_dock import AIAssistantWorker  # noqa: E402
    from tools.ollama_utils import get_ollama_tools_for_session  # noqa: E402

    session = CircuitSession()
    worker = AIAssistantWorker(
        session=session,
        messages=[
            {
                "role": "user",
                "content": (
                    "Load the circuit snapshot at "
                    f"'{SNAPSHOT_REL_PATH}', solve it, and tell me the lowest "
                    "voltage bus. Use the tools."
                ),
            },
        ],
        tools_schema=get_ollama_tools_for_session(session, provider="Mistral"),
        model=MISTRAL_MODEL,
        model_options={},
        launching=False,
        provider="Mistral",
        api_key=key,
    )

    tool_results: list[tuple[str, dict]] = []
    errors: list[str] = []
    worker.tool_executed.connect(
        lambda name, args, res, ok: tool_results.append((name, res))
    )
    worker.error.connect(errors.append)

    started = time.perf_counter()
    worker.start()
    # `QThread.wait()` blocks this thread, and the worker's signals are delivered
    # on the thread that OWNS the worker - this one - through the Qt event loop.
    # Waiting without pumping the loop therefore drops every tool_executed signal
    # on the floor, which is exactly what this check exists to catch. So the loop
    # is pumped until the worker finishes or the deadline passes.
    deadline = time.monotonic() + 180.0
    while worker.isRunning() and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.01)
    app.processEvents()
    elapsed = time.perf_counter() - started
    if worker.isRunning():
        worker.terminate()
        failed("the worker did not finish within 180s.")
        return False
    if errors:
        failed(f"the turn reported an error: {errors[0]}")
        return False
    if not tool_results:
        failed(
            "the model answered without calling any tool, so nothing was measured. "
            "This is the under-calling failure the tool-loop policy exists to catch."
        )
        return False

    say(f"      the model called: {', '.join(name for name, _ in tool_results)}")

    # Judge the TOOL RESULTS: 16 buses, and 611 lowest at 0.9608 pu.
    saw_voltages = False
    for name, result in tool_results:
        payload = result.get("data") if isinstance(result, dict) else None
        if not isinstance(payload, dict):
            continue
        buses = payload.get("buses")
        if not isinstance(buses, dict) or not buses:
            continue
        saw_voltages = True
        say(f"      {name} returned {len(buses)} buses")
        if len(buses) != EXPECT_BUSES:
            failed(f"expected {EXPECT_BUSES} buses, the tool returned {len(buses)}")
            return False
        lowest_bus = min(buses, key=lambda b: buses[b])
        lowest = buses[lowest_bus]
        say(f"      lowest voltage: {lowest} pu at bus {lowest_bus}")
        if lowest_bus != EXPECT_LOWEST_BUS:
            failed(
                f"expected the lowest bus to be {EXPECT_LOWEST_BUS}, got {lowest_bus}"
            )
            return False
        if abs(lowest - float(EXPECT_LOWEST_PU)) > 5e-4:
            failed(
                f"expected {EXPECT_LOWEST_PU} pu at {EXPECT_LOWEST_BUS}, got {lowest}"
            )
            return False
    if not saw_voltages:
        failed("no tool returned bus voltages, so the numbers could not be checked.")
        return False

    passed(f"the tools returned the 13-bus correctly, in {elapsed:.1f}s.")
    return True


def _ensure_app():
    """The QApplication, created once and kept alive for the whole check."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


def _compile_13_bus() -> tuple[str | None, object]:
    """The 13-bus as the editor compiles it, and the QApplication that owns it."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    from app.editor_window import EditorWindow

    window = EditorWindow()
    try:
        opened = window.open_dss(
            str(PROJECT_ROOT / "circuits" / "13Bus" / "IEEE13Nodeckt.dss")
        )
        if not opened:
            return None, app
        window.refresh_script()
        return window.script_view.toPlainText(), app
    finally:
        window.close()
        window.deleteLater()
        app.processEvents()


def main() -> int:
    say("PowerCopilot - live Mistral check")
    say("Reading the key from the same place the app reads it (QSettings")
    say("GridOrch/PowerCopilot, falling back to the old CircuitViewer settings).")
    say("The key is never printed.")
    say("")

    key = check_1_key()
    if key is None:
        return 1
    if not check_2_chat(key):
        return 1
    if not check_3_tool_calling(key, _ensure_app()):
        return 1

    say("")
    say("ALL CHECKS PASSED. Mistral works from PowerCopilot as a cloud fallback.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
