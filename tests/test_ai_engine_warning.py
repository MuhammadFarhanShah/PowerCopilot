"""Warn in red only when the engine REALLY stopped matching the drawing.

Added after `docs/investigations/ai_dock_review.md` findings 3 and 4, which
measured:

* an ORDINARY question - "solve it and tell me the lowest voltage bus" - put a
  red "The engine no longer matches the drawing" on screen and greyed out every
  voltage badge, because `load_solve_getvoltages` was treated as a mutation;
* a mitigation DRY RUN left `Reactor.ovm_*` in the live engine, reported
  "the circuit was left unchanged", and raised no signal at all.

Real window, fake provider: no network, and the tools really run.
"""
from __future__ import annotations

import os
import shutil
import sys
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

import app.ai_dock as ai_dock  # noqa: E402
from app.ai_snapshot import SNAPSHOT_REL_PATH  # noqa: E402
from app.editor_window import EditorWindow  # noqa: E402
from tools.ollama_utils import execute_session_tool  # noqa: E402

THIRTEEN_BUS = "13Bus/IEEE13Nodeckt.dss"
TWO_BUS = "demo/two_bus_emitted.dss"
OTHER_CIRCUIT = "two_bus.dss"

#: A key that is obviously not a credential. It is never sent anywhere: the
#: provider is replaced below before any turn starts.
FAKE_KEY = "gsk_NOT_A_REAL_KEY_000000000000"

RED_TEXT = "no longer matches the drawing"


@pytest.fixture(scope="module")
def app():
    instance = QApplication.instance() or QApplication([])
    yield instance
    instance.processEvents()


@pytest.fixture
def root(monkeypatch, tmp_path):
    """A throwaway allowed root holding the 13-bus AND a different circuit.

    The AI tools may only name a .dss inside the allowed root - that is the
    sandbox, unchanged - so a test of "the AI loaded another circuit" has to put
    the other circuit inside the root, exactly as a user's own circuits folder
    would hold several.
    """
    monkeypatch.setenv("CIRCUIT_ALLOWED_ROOT", str(tmp_path))
    source = PROJECT_ROOT / "circuits" / TWO_BUS
    shutil.copyfile(source, tmp_path / "two_bus.dss")
    return tmp_path


@pytest.fixture
def window(app, monkeypatch, root):
    monkeypatch.setattr(ai_dock, "PROVIDER_NOT_ENABLED_TEXT",
                        ai_dock.PROVIDER_NOT_ENABLED_TEXT)
    win = EditorWindow()
    win.show()
    app.processEvents()
    yield win
    win.close()
    win.deleteLater()
    app.processEvents()


@pytest.fixture
def solved(window, app):
    """The 13-bus open, compiled and solved, with a fresh snapshot."""
    assert window.open_dss(str(PROJECT_ROOT / "circuits" / THIRTEEN_BUS))
    window.refresh_script()
    app.processEvents()
    window.compile()
    window.solve()
    app.processEvents()
    return window


def _fake_provider(tool_name, args_for_turn):
    """A Groq stand-in that makes one tool call and then answers.

    Replaces the transport only. The tool itself is the real one, so the test
    exercises the real dispatcher, the real engine and the real signal.
    """
    calls: list[str] = []

    def _call_groq(messages, tools_offered, api_key, **kwargs):
        if tools_offered:
            calls.append(tool_name)
            return ("", [{"name": tool_name, "arguments": args_for_turn}])
        return ("The lowest voltage is 0.9608 pu at bus 611.", [])
    _call_groq.calls = calls  # type: ignore[attr-defined]
    return _call_groq


def _ask(window, app, tool_name, args):
    """Type a question into the real dock and let the turn finish.

    Asserts the turn really ran. Without that, a test that only checks "no red
    warning" would pass on a turn that never started - which is exactly the
    vacuous test the review warned about.
    """
    provider = _fake_provider(tool_name, args)
    ai_dock.call_groq = provider
    dock = window._docks["ai"]
    dock.set_cloud_keys("", FAKE_KEY)
    dock._prompt_input.setText("solve it and tell me the lowest voltage bus")
    dock._on_send_clicked()
    assert dock._worker is not None, (
        f"the turn must actually start (dock status: "
        f"{dock._status_label.text()!r})"
    )
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.01)
        worker = dock._worker
        if worker is None or not worker.isRunning():
            break
    app.processEvents()
    assert provider.calls, (
        f"the tool {tool_name} must really have been called by the turn; "
        f"the chat said: {dock._chat_view.toPlainText()[-300:]!r}"
    )


# ---------------------------------------------------------------------------
# (a) An ordinary question must NOT accuse the AI.
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("tool,args", [
    ("load_solve_getvoltages", {"circuit_name": SNAPSHOT_REL_PATH}),
    ("solve_powerflow", {}),
    ("get_all_bus_voltages", {}),
])
def test_an_ordinary_question_is_not_reported_as_an_engine_change(
    solved, app, tool, args
):
    """The review's finding 4, measured: the first question a user ever types
    put a red warning on screen and greyed every badge.

    Loading and solving the SNAPSHOT of the drawing on screen makes the engine
    agree with the drawing more, not less. That must be silent.
    """
    _ask(solved, app, tool, args)
    app.processEvents()
    print("DEBUG tool:", tool, "dss_path:", solved._session.dss_path)
    print("DEBUG status label:", solved._docks["ai"]._status_label.text())
    print("DEBUG worker:", solved._docks["ai"]._worker)
    print("DEBUG chat:", solved._docks["ai"]._chat_view.toPlainText()[-300:])

    assert RED_TEXT not in solved._ai_status_label.text(), (
        f"{tool} on the drawing's own snapshot must not warn: "
        f"{solved._ai_status_label.text()!r}"
    )
    assert not solved._ai_changed_engine
    assert not solved._overlay._stale, "the voltage badges must stay current"
    assert solved._overlay.badge_items(), "and the badges must still be painted"


def test_the_badges_after_an_ordinary_question_are_the_current_ones(solved, app):
    """The three-badge test that passed by accident before.

    The old test only asserted that solving painted badges; it never checked
    they were the RIGHT badges, so the wrongly-greyed behaviour sailed through.
    This one paints them, asks a normal question, and checks every badge item.
    """
    solved.solve()
    app.processEvents()
    assert not solved._overlay._stale

    _ask(solved, app, "load_solve_getvoltages",
         {"circuit_name": SNAPSHOT_REL_PATH})
    app.processEvents()

    assert not solved._overlay._stale
    assert solved._overlay.badge_items()
    for item in solved._overlay.badge_items():
        assert not item._stale, "no badge may be greyed after a normal question"


# ---------------------------------------------------------------------------
# (b) Loading a DIFFERENT circuit IS worth a red warning.
# ---------------------------------------------------------------------------

def test_the_ai_loading_another_circuit_is_reported_and_leaves_the_drawing_alone(
    solved, app
):
    """The AI brought in a circuit the drawing does not describe.

    The user must be told, the badges must go stale, and - the promise the whole
    feature rests on - the drawing must not be rebuilt from the engine.
    """
    before = solved.scene.to_circuit().model_dump_json()
    _ask(solved, app, "load_circuit", {"circuit_name": OTHER_CIRCUIT})
    app.processEvents()
    print("DEBUG dss_path:", solved._session.dss_path)
    print("DEBUG chat:", solved._docks["ai"]._chat_view.toPlainText()[-400:])

    assert solved._ai_changed_engine, (
        "loading a different circuit must set the warning"
    )
    assert RED_TEXT in solved._ai_status_label.text()
    assert solved._overlay._stale, "the badges must go stale"
    assert all(item._stale for item in solved._overlay.badge_items())
    assert solved.scene.to_circuit().model_dump_json() == before, (
        "the AI must never rewrite the drawing"
    )


def test_compiling_clears_the_red_warning(solved, app):
    """(e) Compile puts the engine back in step with the drawing, so the red
    warning has to go with it."""
    _ask(solved, app, "load_circuit", {"circuit_name": OTHER_CIRCUIT})
    app.processEvents()
    assert RED_TEXT in solved._ai_status_label.text()

    solved.compile()
    app.processEvents()

    assert not solved._ai_changed_engine
    assert RED_TEXT not in solved._ai_status_label.text()
    assert not solved._overlay._stale


def test_solving_does_not_clear_the_red_warning(solved, app):
    """D6-a: a solve runs power flow on whatever the engine holds, it does
    not reload the drawing, so it must NOT clear the AI-changed flag. The
    engine still holds a circuit the drawing does not describe, so the red
    warning and stale badges must remain after a plain solve.

    Adapted: D6-a was a later owner decision that changed this exact behaviour.
    The old version asserted that `solve()` clears the flag - D6-a says it must
    not, because a solve does not reload the drawing.
    """
    _ask(solved, app, "load_circuit", {"circuit_name": OTHER_CIRCUIT})
    app.processEvents()
    assert RED_TEXT in solved._ai_status_label.text()

    solved.solve()
    app.processEvents()

    # D6-a: a plain solve must NOT clear the flag. The engine still holds
    # the circuit the AI loaded, not the drawing.
    assert solved._ai_changed_engine, (
        "a solve does not reload the drawing, so the flag must survive it (D6-a)")
    assert RED_TEXT in solved._ai_status_label.text(), (
        "the red warning must stay: the engine still holds a different circuit")
    assert solved._overlay._stale, (
        "the badges must stay grey: the solve was of the wrong circuit")


# ---------------------------------------------------------------------------
# (c) + (d) A mitigation DRY RUN must not leave anything behind, and must not
#        claim it left nothing behind when it did (the review's finding 3).
# ---------------------------------------------------------------------------

def _no_regulator_circuit() -> str:
    """The synthetic circuit from tests/test_overvoltage_skill.py.

    Read from that file rather than copied, so there is ONE copy of it in the
    repository: circuit B, capacitor-driven overvoltage with no regulator, which
    is the case where the mitigation has to fall back to a shunt reactor. Read
    (tests/test_overvoltage_skill.py:56).
    """
    source = (PROJECT_ROOT / "tests" / "test_overvoltage_skill.py").read_text(
        encoding="utf-8")
    start = source.index('SYNTH_NO_REGULATOR = """')
    start += len('SYNTH_NO_REGULATOR = """')
    return source[start:source.index('"""', start)]


def _engine_elements(session) -> set[str]:
    """Every element the LIVE ENGINE currently holds, by full name.

    `refresh_snapshot()` first: the session's element list is a snapshot taken at
    load time, so an element added by a dry run is invisible without it. Getting
    this wrong is what made the first version of the dry-run test vacuous.
    """
    session.refresh_snapshot()
    return {item["full_name"] for item in session.list_elements()["data"]}


def test_a_dry_run_never_claims_it_left_nothing_when_it_did(root):
    """The sentence and the flag must agree with the engine.

    OpenDSS cannot delete an element, so the reactor strategy's revert can only
    switch the trial reactor OFF. The old check compared bus VOLTAGES only, so a
    trial element that survived - with its voltages switched off - looked like a
    perfect revert, and the message said "the circuit was left unchanged" while
    the engine held an element that is in no drawing and in no file.
    """
    from core.session import CircuitSession
    from core.skills import overvoltage_mitigation as ovm

    script = root / "overvoltage.dss"
    script.write_text(_no_regulator_circuit(), encoding="utf-8")

    session = CircuitSession()
    session.load_path(str(script), solve=True)
    before = _engine_elements(session)
    assert not any(name.lower().startswith("reactor") for name in before)

    result = ovm.mitigate_overvoltage(session, apply=False)

    added = sorted(_engine_elements(session) - before)
    # The skill cannot undo an element OpenDSS will not delete, so the contract
    # is not "no element was added" - it is "if one was added, the result must
    # SAY so". Saying so is what lets the dock put the engine back.
    if added:
        assert result["revert_verified"] is False, (
            f"a dry run left {added} behind but claimed a clean revert: "
            f"{result['message']!r}"
        )
    assert "left unchanged" not in result["message"], (
        f"the message claims nothing changed while {added} were left behind: "
        f"{result['message']!r}"
    )
    assert result["circuit_modified"] is False


def test_the_dock_puts_the_engine_back_after_a_dirty_dry_run(window, app, root):
    """The dock's own clean-up, driven with a REAL dirty dry run.

    A trial element OpenDSS will not delete is the one thing a revert cannot
    undo, and the user never asked for a change - so the worker reloads the
    circuit it came from. If it cannot, the warning goes up instead. Either way
    the user is not left holding a circuit they did not ask for.
    """
    from app.ai_dock import AIAssistantWorker

    script = root / "overvoltage.dss"
    script.write_text(_no_regulator_circuit(), encoding="utf-8")

    worker = AIAssistantWorker(
        session=window._ensure_session(), messages=[], tools_schema=[])
    worker._session.load_path(str(script), solve=True)
    before = _engine_elements(worker._session)

    result = execute_session_tool(
        worker._session, "mitigate_overvoltage",
        {"target_bus": "b1", "apply": False})
    assert result["ok"], result
    data = result["data"]
    assert data["applied"] is False
    assert data["circuit_modified"] is False

    warned: list[str] = []
    worker.circuit_state_changed.connect(warned.append)

    worker._after_mitigation(result)
    app.processEvents()

    assert _engine_elements(worker._session) == before, (
        "after a dry run the engine must hold exactly what it held before: "
        f"{sorted(_engine_elements(worker._session) ^ before)}"
    )
    assert not warned, (
        "the engine was put back, so the user must NOT be told the AI changed it"
    )
    assert not window._ai_changed_engine
    assert not window._overlay._stale