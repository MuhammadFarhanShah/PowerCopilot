#!/usr/bin/env python
"""Check that the Groq path in PowerCopilot actually works, live.

Run it from the repo root:

    .\\.venv\\Scripts\\python.exe tools\\groq_live_check.py

It prints PASS or FAIL for five things, in plain words, and stops at the first
failure so the next step is obvious. It is a DIAGNOSTIC, not a test: it makes
real network calls and costs a little quota.

**The key is never printed.** It is read from exactly the place the app reads it
(`app/ai_settings.groq_api_key`), and only its presence is reported.

The last check is the one that matters: it runs the app's REAL Groq worker code
path, with the REAL circuit tools, against the 13-bus snapshot, and judges the
TOOL RESULTS - 16 buses, lowest voltage 0.9608 pu at bus 611 - not the model's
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

import httpx  # noqa: E402

from app.ai_settings import groq_api_key  # noqa: E402
from app.ai_snapshot import SNAPSHOT_REL_PATH, write_snapshot  # noqa: E402
from core.session import CircuitSession  # noqa: E402
from tools.groq_utils import GROQ_MODEL  # noqa: E402

MODELS_ENDPOINT = "https://api.groq.com/openai/v1/models"

#: The 13-bus reference numbers (from `main.py --selfcheck`), not from any AI output.
EXPECT_BUSES = 16
EXPECT_LOWEST_PU = 0.9608
EXPECT_LOWEST_BUS = "611"

#: Models known to support tool calling. Used only to EXPLAIN a failure - the
#: owner picks the replacement, this script never does.
KNOWN_TOOL_MODELS = ("openai/gpt-oss-120b", "openai/gpt-oss-20b",
                     "llama-3.3-70b-versatile")


def say(text: str) -> None:
    print(text, flush=True)


def passed(text: str) -> None:
    say(f"PASS  {text}")


def failed(text: str) -> None:
    say(f"FAIL  {text}")


def check_1_key() -> str | None:
    say("--- 1. Is a Groq API key saved? ---")
    key = groq_api_key()
    if not key:
        failed(
            "No key found. Open PowerCopilot, choose Options > Edit AI API Key..., "
            "paste your Groq key, and save. Then run this again."
        )
        return None
    # Length only. Never the value, never a prefix.
    passed(f"a key is saved ({len(key)} characters). The key itself is not shown.")
    return key


def check_2_model_list(key: str) -> list[str] | None:
    say("")
    say("--- 2. Can we reach Groq and list its models? ---")
    try:
        response = httpx.get(
            MODELS_ENDPOINT,
            headers={"Authorization": f"Bearer {key}"},
            timeout=30.0,
        )
    except httpx.ConnectError:
        failed("Could not reach Groq (network error). Is the internet up?")
        return None
    except httpx.TimeoutException:
        failed("Groq did not answer within 30s.")
        return None
    except httpx.HTTPError as exc:
        failed(f"Groq request failed ({type(exc).__name__}).")
        return None
    if response.status_code == 401:
        failed(
            "Groq rejected the key (401). The saved key is wrong or has been revoked. "
            "Enter it again in Options > Edit AI API Key..."
        )
        return None
    if response.status_code != 200:
        failed(f"Groq answered {response.status_code} instead of 200.")
        return None
    try:
        models = sorted(
            str(item.get("id", "")) for item in response.json().get("data", [])
        )
    except Exception:
        failed("Groq's answer could not be read as JSON.")
        return None
    passed(f"Groq listed {len(models)} models.")
    return [name for name in models if name]


def check_3_configured_model(models: list[str]) -> bool:
    say("")
    say("--- 3. Is the app's configured model still available? ---")
    say(f"      The app is configured to use: {GROQ_MODEL}")
    if GROQ_MODEL in models:
        passed(f"{GROQ_MODEL} is available.")
        return True
    # Do NOT pick a replacement. The owner chooses; guessing a model is exactly
    # the kind of silent substitution this report exists to prevent.
    say("")
    say(f"      {GROQ_MODEL} is NOT in the live list any more - it may have been retired.")
    say("")
    say("      Models Groq lists now that are known to support tool calling:")
    candidates = [name for name in models if name in KNOWN_TOOL_MODELS]
    if candidates:
        for name in candidates:
            say(f"        - {name}")
    else:
        say("        (none of the well-known tool-calling models are listed)")
    say("")
    say("      Every model Groq currently lists:")
    for name in models:
        say(f"        - {name}")
    say("")
    say("      To change the model, edit GROQ_MODEL near the top of")
    say("      tools/groq_utils.py and put the name you want there, then run this again.")
    return False


def check_4_chat(key: str) -> bool:
    say("")
    say("--- 4. Does a plain question get an answer? ---")
    from tools.groq_utils import call_groq

    started = time.perf_counter()
    try:
        text, _calls = call_groq(
            [
                {"role": "system", "content": "Answer in one short sentence."},
                {"role": "user", "content": "What is a per-unit voltage?"},
            ],
            False,
            key,
            model=GROQ_MODEL,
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


def check_5_tool_calling(key: str, app) -> bool:
    say("")
    say("--- 5. Does it call the circuit tools and get the right numbers? ---")
    say("      This runs the app's real Groq worker with the real tools, against")
    say("      the 13-bus snapshot. The TOOL RESULT is judged, not the wording.")

    # A snapshot of the 13-bus written to a TEMPORARY allowed root, so this check
    # never writes into the repository's circuits folder.
    root = Path(tempfile.mkdtemp(prefix="groq_live_check_"))
    snapshot_text, app = _compile_13_bus()
    if snapshot_text is None:
        failed("could not produce a snapshot of the 13-bus to test with")
        return False
    write_snapshot(root, snapshot_text)
    # The sandbox root is read per tool call, so this is set before any tool runs.
    os.environ["CIRCUIT_ALLOWED_ROOT"] = str(root)

    from app.groq_worker import GroqAssistantWorker
    from tools.ollama_utils import get_ollama_tools_for_session

    session = CircuitSession()
    worker = GroqAssistantWorker(
        session=session,
        # Only the USER turn. The worker prepends SYSTEM_PROMPT and the live
        # session context itself, every round (app/ai_dock.AIAssistantWorker.run),
        # so passing them here too would send each of them twice.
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
        tools_schema=get_ollama_tools_for_session(session, provider="Groq"),
        model=GROQ_MODEL,
        model_options={},
        launching=False,
        provider="Groq",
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
    """The QApplication, created once and kept alive for the whole check.

    Check 5 pumps this event loop to receive the worker's signals, and the window
    built for the snapshot needs one too, so it is made here rather than inside
    either step. It must NOT be garbage collected while anything else exists.
    """
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


def _compile_13_bus() -> tuple[str | None, object]:
    """The 13-bus as the editor compiles it, and the QApplication that owns it.

    The master file `circuits/13Bus/IEEE13Nodeckt.dss` is a wrapper: line 47 is
    `redirect IEEELineCodes.DSS`, and the line codes live in a companion file.
    Copied on its own into a fresh folder it solves to 2 buses instead of 16
    (measured), so the snapshot must be the editor's compiled text, which has the
    references already flattened into it.

    The QApplication is returned rather than discarded: a QApplication that is
    garbage collected while its window still exists aborts the process, and the
    same app must stay alive for the worker pump in check 5.
    """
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
    say("PowerCopilot - live Groq check")
    say("Reading the key from the same place the app reads it (QSettings")
    say("GridOrch/PowerCopilot, falling back to the old CircuitViewer settings).")
    say("The key is never printed.")
    say("")

    key = check_1_key()
    if key is None:
        return 1
    models = check_2_model_list(key)
    if not models:
        return 1
    if not check_3_configured_model(models):
        return 2
    if not check_4_chat(key):
        return 1
    if not check_5_tool_calling(key, _ensure_app()):
        return 1

    say("")
    say("ALL CHECKS PASSED. Groq works from PowerCopilot as a prototype.")
    return 0


if __name__ == "__main__":
    sys.exit(main())