"""AI auto-sync: the readiness module, the dock's hooks, and the editor's gate.

Three steps, in the order they were built:

1. `app/ai_sync.py` - the five states IN THEIR CHECK ORDER, and the
   400-character cap on the context sentence. The module itself is pure: no
   Qt, no OpenDSS, no state (sections 1-3);
2. the dock's two optional hooks - with no hook the provider still gets the
   long paragraph byte for byte, a block costs nothing and keeps the
   question, and the one sentence really reaches the Groq request
   (section 4);
3. the editor's wiring - the REAL gate on the REAL Send path: the same
   validator the app would call and never on an edit, warnings listed but
   never blocking, errors carrying their own sentences into the chat, the
   red failure line, the pre-registered counts (A1/A2/A3/A13), the one-line
   automatic refresh (A14), and the deletions D7/D9 plus the removed F6
   (sections 5-6).

Each test was shown FAILING with the behaviour it pins removed, and the fix
restored. The results are recorded in docs/investigations/ai_autosync_report.md.
"""
from __future__ import annotations

import os
import subprocess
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
from app.editor_window import EditorWindow  # noqa: E402
from app.ai_sync import (  # noqa: E402
    EMPTY,
    INVALID,
    MAX_CONTEXT_CHARS,
    NEEDS_COMPILE,
    READY,
    READY_AI_MODIFIED,
    STATE_EXPLANATION,
    STATE_ORDER,
    readiness,
    turn_context_sentence,
)

#: A drawing's script text. Never put circuit text in a context sentence, so this is
#: only ever an INPUT to readiness(), never an expectation about the sentence.
DRAWING_TEXT = (
    "New Circuit.thecircuit basekv=12.96 phases=3\n"
    "New Line.code1 l1 b1 b2 units=length\n"
)

#: The owner's own circuit. The name contains digits, which is why the rule is "digits
#: only for the bus count and inside the circuit's own name", not "no digits at all".
OWNER_CIRCUIT_NAME = "ieee13nodeckt"
OWNER_BUS_COUNT = 16


# ---------------------------------------------------------------------------
# 1. The five states, and the order they are checked in.
# ---------------------------------------------------------------------------

def test_there_are_exactly_five_states_and_ready_ai_modified_comes_first():
    """The owner's five states, and the one ordering rule that must hold.

    `READY` and `READY_AI_MODIFIED` mean the same drawing state - compiled and
    unchanged - and only the AI flag tells them apart. Testing `READY` first would
    make the AI flag invisible and silently recompile over the AI's own fix.
    """
    assert set(STATE_ORDER) == {
        EMPTY, INVALID, NEEDS_COMPILE, READY, READY_AI_MODIFIED,
    }
    assert STATE_ORDER.index(READY_AI_MODIFIED) < STATE_ORDER.index(READY)
    # NEEDS_COMPILE is reached before either, so a changed drawing is NEEDS_COMPILE
    # no matter what an AI tool did earlier.
    assert STATE_ORDER.index(NEEDS_COMPILE) < STATE_ORDER.index(READY_AI_MODIFIED)
    # And a drawing is checked for being empty and for being invalid before either.
    assert STATE_ORDER.index(EMPTY) < STATE_ORDER.index(INVALID)
    assert STATE_ORDER.index(INVALID) < STATE_ORDER.index(NEEDS_COMPILE)


def test_nothing_drawn_is_empty_and_the_context_says_there_is_no_circuit():
    """A fresh window must let a question through and tell the model there is nothing."""
    state = readiness(
        script_text="   \n  ",
        compiled_text=None,
        ai_changed_engine=False,
        problems=[],
    )
    assert state == EMPTY
    sentence = turn_context_sentence(state=state, bus_count=None)
    assert "no circuit" in sentence
    assert "buses" not in sentence


def test_errors_block_and_the_context_says_the_drawing_has_problems():
    """The validator's plain sentences are the state, not a separate flag."""
    problems = ["Add a source (Vsource) to solve the circuit."]
    state = readiness(
        script_text=DRAWING_TEXT,
        compiled_text=None,
        ai_changed_engine=False,
        problems=problems,
    )
    assert state == INVALID
    assert "problems" in turn_context_sentence(state=state, bus_count=3)


def test_an_empty_drawing_is_empty_even_if_the_validator_complains():
    """A blank canvas has no source, so the validator says so.

    The validator is right and the state is still EMPTY: there is nothing drawn to
    fix yet, and the owner must not be told their blank canvas has errors.
    """
    state = readiness(
        script_text="",
        compiled_text=None,
        ai_changed_engine=False,
        problems=["Add a source (Vsource) to solve the circuit."],
    )
    assert state == EMPTY


def test_a_drawing_never_compiled_needs_a_compile():
    state = readiness(
        script_text=DRAWING_TEXT,
        compiled_text=None,
        ai_changed_engine=False,
        problems=[],
    )
    assert state == NEEDS_COMPILE


def test_a_changed_drawing_needs_a_compile():
    """The whole AI's-copy check: this string compare IS the freshness test."""
    state = readiness(
        script_text=DRAWING_TEXT,
        compiled_text=DRAWING_TEXT + "New Load.c1 bus1=b1 kW=100\n",
        ai_changed_engine=False,
        problems=[],
    )
    assert state == NEEDS_COMPILE


def test_a_changed_drawing_needs_a_compile_even_after_an_ai_change():
    """NEEDS_COMPILE is reached first, so the caller knows to log the discard.

    If READY_AI_MODIFIED were tested earlier, an edit after an AI fix would answer
    about the engine and quietly never tell the user their AI change was dropped.
    """
    state = readiness(
        script_text=DRAWING_TEXT,
        compiled_text=DRAWING_TEXT + "extra\n",
        ai_changed_engine=True,
        problems=[],
    )
    assert state == NEEDS_COMPILE


def test_an_unchanged_compiled_drawing_is_ready():
    state = readiness(
        script_text=DRAWING_TEXT,
        compiled_text=DRAWING_TEXT,
        ai_changed_engine=False,
        problems=[],
    )
    assert state == READY


def test_an_ai_change_on_an_unchanged_drawing_is_ready_ai_modified():
    """The state that protects the AI's fix from a pointless recompile."""
    state = readiness(
        script_text=DRAWING_TEXT,
        compiled_text=DRAWING_TEXT,
        ai_changed_engine=True,
        problems=[],
    )
    assert state == READY_AI_MODIFIED
    assert "AI changes" in turn_context_sentence(state=state, bus_count=3)


def test_an_error_beats_an_ai_change():
    """A drawing that cannot be compiled is blocked however the engine got there."""
    state = readiness(
        script_text=DRAWING_TEXT,
        compiled_text=DRAWING_TEXT,
        ai_changed_engine=True,
        problems=["Load 'l1' terminal t2 is not connected."],
    )
    assert state == INVALID


# ---------------------------------------------------------------------------
# 2. The context sentence: short, and carrying no circuit detail.
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("state", list(STATE_ORDER))
def test_every_state_fits_the_pre_registered_cap(state):
    """400 characters, every state, including with a name and a bus count."""
    sentence = turn_context_sentence(
        state=state, bus_count=OWNER_BUS_COUNT, circuit_name=OWNER_CIRCUIT_NAME,
    )
    assert len(sentence) <= MAX_CONTEXT_CHARS, sentence
    assert "\n" not in sentence


@pytest.mark.parametrize("state", list(STATE_ORDER))
def test_the_sentence_never_carries_circuit_text(state):
    """No line, load, transformer or source text may leak into the context.

    This is the promise that makes the sentence cheap: the model reads detail from
    its own tools, not from a second copy of the circuit in the prompt.
    """
    sentence = turn_context_sentence(
        state=state, bus_count=OWNER_BUS_COUNT, circuit_name=OWNER_CIRCUIT_NAME,
    )
    for forbidden in ("New Circuit", "Line.", "Load.", "Transformer", "Vsource",
                      "basekv", "phases", "New "):
        assert forbidden not in sentence, (
            f"{forbidden!r} leaked into the context sentence: {sentence!r}")
    assert "0.96" not in sentence, "no voltage may appear in the context sentence"
    assert "pu" not in sentence.lower()


def test_the_only_digits_are_the_bus_count_and_the_circuit_name():
    """Remove the two allowed digits and there must be nothing left.

    A silent voltage or an element count in this sentence is exactly the cost the
    owner asked to avoid, and it is invisible to a length check.
    """
    sentence = turn_context_sentence(
        state=READY, bus_count=OWNER_BUS_COUNT, circuit_name=OWNER_CIRCUIT_NAME,
    )
    assert f"{OWNER_BUS_COUNT} buses" in sentence
    without_allowed = sentence.replace(str(OWNER_BUS_COUNT), "").replace(
        OWNER_CIRCUIT_NAME, "")
    assert not any(character.isdigit() for character in without_allowed), sentence


def test_no_bus_count_means_no_buses_phrase():
    """A circuit with nothing in it says so without inventing a count."""
    sentence = turn_context_sentence(state=EMPTY, bus_count=None)
    assert "buses" not in sentence
    assert len(sentence) <= MAX_CONTEXT_CHARS


def test_a_very_long_circuit_name_is_dropped_rather_than_truncated():
    """Half a circuit name is worse than none, and the cap is a promise.

    The bus count and the state phrase are what the model needs; the name is a
    nicety. A pathological name must not push the sentence over 400 characters.
    """
    sentence = turn_context_sentence(
        state=READY,
        bus_count=OWNER_BUS_COUNT,
        circuit_name="a" * 900,
    )
    assert len(sentence) <= MAX_CONTEXT_CHARS
    assert f"{OWNER_BUS_COUNT} buses" in sentence
    assert "aaa" not in sentence


def test_the_owner_circuit_name_survives_when_it_fits():
    """The name is optional, not dropped by default - the owner's own is short."""
    sentence = turn_context_sentence(
        state=READY, bus_count=OWNER_BUS_COUNT, circuit_name=OWNER_CIRCUIT_NAME,
    )
    assert OWNER_CIRCUIT_NAME in sentence


# ---------------------------------------------------------------------------
# 3. The module stays pure: no Qt, no OpenDSS, no engine.
# ---------------------------------------------------------------------------

def test_the_module_imports_no_qt_and_no_opendss():
    """Measured in a subprocess, because this test process has both already loaded.

    The readiness decision runs after every edit. If it could pull in PySide6 or
    OpenDSS, "an edit stays cheap" would be an unfalsifiable claim.
    """
    script = (
        "import sys; import app.ai_sync; "
        "print('PySide6' in sys.modules, 'opendssdirect' in sys.modules)"
    )
    env = {**os.environ, "PYTHONPATH": str(PROJECT_ROOT)}
    result = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True, text=True, cwd=str(PROJECT_ROOT), env=env,
        timeout=120,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "False False", result.stdout


def test_every_state_has_an_explanation_for_the_tooltip():
    """The short status line is never the whole story, so each state explains itself."""
    for state in STATE_ORDER:
        explanation = STATE_EXPLANATION[state]
        assert explanation and len(explanation) > 20
        assert "\n" not in explanation


def test_the_status_label_reads_the_d1_string_in_each_state():
    """T12: the D1 wording, one short sentence per state, with a colour."""
    from app.editor_window import _STATUS_LINES
    for state in STATE_ORDER:
        text, colour = _STATUS_LINES[state]
        assert text, f"{state} has no status text"
        assert colour, f"{state} has no colour"
    # The D1 wording, pinned to the owner's exact strings:
    assert "nothing to see" in _STATUS_LINES[EMPTY][0]
    assert "drawing has problems" in _STATUS_LINES[INVALID][0]
    assert "will refresh when you ask" in _STATUS_LINES[NEEDS_COMPILE][0]
    assert _STATUS_LINES[READY][0] == "AI: up to date"
    assert "no longer matches the drawing" in _STATUS_LINES[READY_AI_MODIFIED][0]


# ---------------------------------------------------------------------------
# 4. The two optional hooks on the dock.
#
# These drive the REAL dock through the REAL send path with a fake provider: no
# network, no key. They pin the three promises the hooks come with - no hook means
# byte-identical behaviour, a block costs nothing and keeps the question, and the
# one short sentence really reaches the Groq request.
# ---------------------------------------------------------------------------

#: Obviously not a credential. Never sent anywhere: call_groq is replaced first.
FAKE_KEY = "gsk_NOT_A_REAL_KEY_000000000000"

ONE_SENTENCE = (
    "About the circuit 'ieee13nodeckt': it has 16 buses; "
    "the drawing is compiled and current."
)


@pytest.fixture(scope="module")
def app():
    instance = QApplication.instance() or QApplication([])
    yield instance
    instance.processEvents()


@pytest.fixture
def dock(app, monkeypatch, tmp_path):
    """A real EditorWindow's real AI dock, with a throwaway snapshot root.

    The editor installs the window's own gate and context hook when it builds
    the dock (pinned by the test above). Every test below that wants a
    DIFFERENT hook replaces them explicitly, and the "no hook" tests clear
    both first, so they all start from a known state.
    """
    monkeypatch.setenv("CIRCUIT_ALLOWED_ROOT", str(tmp_path))
    win = EditorWindow()
    win.show()
    app.processEvents()
    yield win._docks["ai"]
    win.close()
    win.deleteLater()
    app.processEvents()


def _recording_groq(monkeypatch, box):
    """Replace the transport and record every messages list it is handed.

    The real Groq worker subclass is used, so this exercises the actual live
    provider path: only the HTTP call is faked.
    """
    def _call_groq(messages, tools_offered, api_key, **kwargs):
        box.append(list(messages))
        return ("Bus 611 is lowest at 0.9608 pu.", [])
    monkeypatch.setattr(ai_dock, "call_groq", _call_groq)
    return _call_groq


def _send(dock, question):
    dock.set_cloud_keys("", FAKE_KEY)
    dock._prompt_input.setText(question)
    dock._on_send_clicked()


def _wait_for_turn(dock, app):
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.01)
        worker = dock._worker
        if worker is None or not worker.isRunning():
            break
    app.processEvents()


def test_the_dock_holds_the_window_s_own_hooks_and_no_opinion_of_its_own(dock):
    """The gate and the context sentence are the WINDOW's, not the dock's.

    The dock starts with neither attribute set, and the editor installs its own
    bound methods. So the dock holds no opinion of its own: a dock built without
    a window would behave byte-for-byte as before, and a dock built with one
    answers to that window's drawing - never to a second copy of the decision.
    """
    window = dock.parent()
    assert window is not None
    # Bound methods compare by identity with `is` only when they are the SAME
    # object, and `AIDock` stores its parent through Qt's parenting, so the
    # editor's bound method arrives here as a fresh wrapper each time. `==`
    # compares the underlying function AND the instance, which is the promise
    # this test exists to pin: the dock holds the WINDOW's decision, not its
    # own - so a dock built without a window would behave byte-for-byte as
    # before, and a dock built with one answers to that window's drawing.
    assert dock._before_turn_hook == window.before_turn
    assert dock._turn_context_hook == window._turn_context_sentence
    assert dock._before_turn_hook != dock._turn_context_hook


def test_the_dock_starts_with_no_hook_when_no_window_installs_one(dock, app,
                                                                   monkeypatch):
    """The default is None, so the dock is byte-identical without an editor.

    Staged by clearing the hooks the editor installed and running a turn: the
    request must carry the long live-circuit paragraph, exactly as before this
    chunk existed. This is the opt-in promise - the dock never rewrites the
    context on its own, only when a window asks it to.
    """
    from tools.ollama_utils import build_session_context_message

    dock.set_before_turn_hook(None)
    dock.set_turn_context_hook(None)
    assert dock._before_turn_hook is None
    assert dock._turn_context_hook is None

    box: list[list[dict]] = []
    _recording_groq(monkeypatch, box)
    expected = build_session_context_message(dock._session)["content"]

    _send(dock, "what is on the drawing?")
    _wait_for_turn(dock, app)

    assert box, "the fake provider must have been called"
    sent = [m["content"] for m in box[0]]
    assert expected in sent, (
        "with no hook the live-circuit paragraph must be sent unchanged")
    assert ONE_SENTENCE not in sent


def test_with_no_hook_the_provider_gets_the_long_paragraph_byte_for_byte(dock, app,
                                                                       monkeypatch):
    """The promise that makes the hooks safe to add: opt-in, never opt-out.

    With no hook the request must still carry `build_session_context_message()`
    exactly - not a rewritten version, not a shortened one, not a missing one.
    The hooks are cleared first because the editor installs its own: this test
    is about the dock's DEFAULT, not about the editor's wiring.
    """
    from tools.ollama_utils import build_session_context_message

    dock.set_before_turn_hook(None)
    dock.set_turn_context_hook(None)

    box: list[list[dict]] = []
    _recording_groq(monkeypatch, box)

    expected = build_session_context_message(dock._session)["content"]
    _send(dock, "what is on the drawing?")
    assert dock._worker is not None, "the turn must actually start with no hook"
    _wait_for_turn(dock, app)

    assert box, "the fake provider must have been called"
    sent = [m["content"] for m in box[0]]
    assert expected in sent, (
        "with no hook the live-circuit paragraph must be sent unchanged")
    assert ONE_SENTENCE not in sent


def test_a_hook_can_be_cleared_again_and_behaviour_returns(dock, app, monkeypatch):
    """set_*_hook(None) is the documented way out, so it has to really work."""
    from tools.ollama_utils import build_session_context_message

    box: list[list[dict]] = []
    _recording_groq(monkeypatch, box)
    expected = build_session_context_message(dock._session)["content"]

    dock.set_turn_context_hook(lambda: ONE_SENTENCE)
    dock.set_turn_context_hook(None)

    _send(dock, "what is on the drawing?")
    _wait_for_turn(dock, app)

    sent = [m["content"] for m in box[0]]
    assert expected in sent, "clearing the hook must restore the old behaviour"
    assert ONE_SENTENCE not in sent


def test_the_short_sentence_reaches_the_groq_request(dock, app, monkeypatch):
    """The one that matters: the context has to arrive, not merely be computed.

    Groq is the provider that is live. The worker used here is the real
    GroqAssistantWorker, and the messages handed to the fake transport are the ones
    that would have gone over the wire.
    """
    box: list[list[dict]] = []
    _recording_groq(monkeypatch, box)

    dock.set_turn_context_hook(lambda: ONE_SENTENCE)
    _send(dock, "what is on the drawing?")
    assert dock._worker is not None
    _wait_for_turn(dock, app)

    assert box, "the fake provider must have been called"
    sent = [m["content"] for m in box[0]]
    assert ONE_SENTENCE in sent, (
        f"the one-sentence context never reached the Groq request: {sent!r}")
    assert sent[1] == ONE_SENTENCE, "it must be the live-circuit message's place"


def test_the_short_sentence_survives_the_groq_payload_builder(dock, app, monkeypatch):
    """The transport normalizes messages; the sentence must not be eaten by it.

    `_build_messages` drops empty-looking turns and rewrites tool turns, so a
    sentence that reached the worker could still be lost on the way to the wire.
    The messages really captured from the worker are therefore put through the REAL
    Groq payload builder, not a hand-built stand-in.
    """
    from tools.groq_utils import build_groq_payload

    box: list[list[dict]] = []
    _recording_groq(monkeypatch, box)
    dock.set_turn_context_hook(lambda: ONE_SENTENCE)

    _send(dock, "what is on the drawing?")
    _wait_for_turn(dock, app)
    assert box, "the fake provider must have been called"

    payload = build_groq_payload(box[0], True, FAKE_KEY)
    sent = [m.get("content") for m in payload["messages"]]
    assert ONE_SENTENCE in sent, (
        f"the sentence was lost on the way to the Groq request: {sent!r}")


def test_the_gate_runs_before_the_context_hook_and_before_the_input_is_cleared(
        dock, app, monkeypatch):
    """Order is the contract: a blocked turn must never compute a context sentence,
    and the question must still be readable in the box while the gate is deciding."""
    order: list[str] = []
    dock.set_before_turn_hook(lambda text: order.append("gate") or None)
    dock.set_turn_context_hook(
        lambda: order.append("context") or ONE_SENTENCE)

    box: list[list[dict]] = []
    _recording_groq(monkeypatch, box)

    _send(dock, "what is on the drawing?")
    _wait_for_turn(dock, app)

    assert order == ["gate", "context"], order


def test_a_blocked_question_is_never_sent_and_stays_in_the_box(dock, app, monkeypatch):
    """Decision D8, and the reason a block is free: no provider call at all.

    A block must also not swallow the question - the owner fixes the drawing and
    presses Send again, so losing the text would be a second, quieter failure.
    """
    from app.ai_dock import TurnBlocked

    box: list[list[dict]] = []
    _recording_groq(monkeypatch, box)
    context_calls: list[int] = []

    dock.set_before_turn_hook(
        lambda text: TurnBlocked("The drawing has errors. Fix them and ask again."))
    dock.set_turn_context_hook(lambda: context_calls.append(1) or ONE_SENTENCE)

    _send(dock, "why is bus nine low?")
    app.processEvents()

    assert not box, "a blocked turn must never reach the provider"
    assert dock._worker is None, "no worker may be started for a blocked turn"
    assert not context_calls, "a blocked turn must not compute a context sentence"
    assert dock._prompt_input.text() == "why is bus nine low?", (
        "a blocked question must stay in the box for the owner to send again")
    chat = dock._chat_view.toPlainText()
    assert "Not sent" in chat, f"the chat must say why: {chat[-300:]!r}"
    assert "drawing has errors" in chat


def test_a_blocked_reason_is_escaped_not_executed(dock, app, monkeypatch):
    """A reason can carry a validator message, and a message can carry a `<`."""
    from app.ai_dock import TurnBlocked

    box: list[list[dict]] = []
    _recording_groq(monkeypatch, box)
    dock.set_before_turn_hook(
        lambda text: TurnBlocked("load <b>bus9</b> & line <circuit> is bad"))

    _send(dock, "why?")
    app.processEvents()

    html_text = dock._chat_view.toHtml()
    assert "&lt;b&gt;bus9&lt;/b&gt;" in html_text, (
        f"the reason must be escaped before it reaches appendHtml: {html_text[-400:]!r}")
    assert "<b>bus9</b>" not in html_text


def test_the_gate_runs_on_the_gui_thread(dock, app, monkeypatch):
    """The gate compiles on the GUI thread; it must know that, not guess."""
    from PySide6.QtCore import QThread

    box: list[list[dict]] = []
    _recording_groq(monkeypatch, box)
    seen: list[int] = []

    def _gate(text):
        seen.append(int(QThread.currentThread() is app.thread()))
        return None

    dock.set_before_turn_hook(_gate)
    _send(dock, "what is on the drawing?")
    _wait_for_turn(dock, app)

    assert seen == [1], "the gate must run on the GUI thread, once"


def test_the_welcome_text_names_no_manual_step_and_no_deleted_menu_action(dock):
    """The dock must not tell the user to press a step this chunk removed.

    Decision D9 deletes the "Update AI's view of the drawing" menu action and
    decision D7 takes the F5 link away, so any text still naming either is a
    manual step the owner can no longer perform.
    """
    text = dock._chat_view.toPlainText()
    assert "Update AI's view of the drawing" not in text, (
        f"the welcome text still names the deleted menu action: {text[-300:]!r}")
    assert "press Compile (F5)" not in text
    assert "F5" not in text, (
        f"the welcome text still tells the user to press F5: {text[-300:]!r}")


def test_an_empty_question_is_never_gated(dock, app, monkeypatch):
    """Nothing typed means nothing to send, so the gate is not asked."""
    from app.ai_dock import TurnBlocked

    box: list[list[dict]] = []
    _recording_groq(monkeypatch, box)
    asked: list[str] = []
    dock.set_before_turn_hook(lambda text: asked.append(text) or TurnBlocked("no"))

    dock.set_cloud_keys("", FAKE_KEY)
    dock._prompt_input.setText("   ")
    dock._on_send_clicked()
    app.processEvents()

    assert asked == [], "an empty box must not reach the gate"
    assert not box


# ---------------------------------------------------------------------------
# 5. The pre-turn gate, driven through the REAL editor's own hooks.
#
# Steps 1 and 2 proved the pure module and the dock's hook surface. These
# drive the window's REAL `before_turn` / `_turn_context_sentence` (the ones
# `_make_ai_dock` installs) through the real Send path: the validator, the
# block, the red failure line, the log-line counts and the deletions. No
# network anywhere: the transport is always replaced before the Send.
# ---------------------------------------------------------------------------

THIRTEEN_BUS = "13Bus/IEEE13Nodeckt.dss"


def _open_13_bus(window, app):
    """Open the reference circuit onto the canvas. Writes NO snapshot (D7)."""
    assert window.open_dss(str(PROJECT_ROOT / "circuits" / THIRTEEN_BUS))
    window.refresh_script()
    app.processEvents()


def _install_counters(monkeypatch) -> dict:
    """Spy on the four things the pre-registered counts are about.

    The obvious spies do not work: `editor_window` does
    `from app.ai_snapshot import write_snapshot`, so patching
    `app.ai_snapshot.write_snapshot` would count ZERO - the name is already
    bound in the editor module, so that is where it is patched. The report's
    count table records all four places.
    """
    import app.editor_window as ew
    from core.session import CircuitSession

    counters: dict = {"compile": 0, "solve": 0, "write": 0, "provider": 0,
                      "messages": []}
    orig_compile = CircuitSession.compile_script
    orig_solve = CircuitSession.solve
    orig_write = ew.write_snapshot

    def _compile(self, *args, **kwargs):
        counters["compile"] += 1
        return orig_compile(self, *args, **kwargs)

    def _solve(self, *args, **kwargs):
        counters["solve"] += 1
        return orig_solve(self, *args, **kwargs)

    def _write(*args, **kwargs):
        counters["write"] += 1
        return orig_write(*args, **kwargs)

    def _provider(messages, tools_offered, api_key, **kwargs):
        counters["provider"] += 1
        counters["messages"].append(list(messages))
        return ("Bus 611 is lowest at 0.9608 pu.", [])

    monkeypatch.setattr(CircuitSession, "compile_script", _compile)
    monkeypatch.setattr(CircuitSession, "solve", _solve)
    monkeypatch.setattr(ew, "write_snapshot", _write)
    monkeypatch.setattr(ai_dock, "call_groq", _provider)
    return counters


def _counts(counters) -> tuple:
    """The four pre-registered numbers as one comparable tuple."""
    return (counters["compile"], counters["solve"], counters["write"],
            counters["provider"])


def test_the_gate_runs_the_same_validator_the_app_would_use(dock, app,
                                                            monkeypatch):
    """A16 / decision D4: ONE validator, and it is `validate(circuit)`.

    Staged by replacing the function with one that records what it is handed.
    The drawing's own `Circuit` must arrive - not a dict, not a script string,
    and not a second, hand-coded check - and the question must still go out.
    """
    import core.designer.validate as validate_module
    from core.designer.model import Circuit

    seen: list[Circuit] = []

    def _record(circuit):
        seen.append(circuit)
        return []

    monkeypatch.setattr(validate_module, "validate", _record)
    box: list[list[dict]] = []
    _recording_groq(monkeypatch, box)

    _send(dock, "what is on the drawing?")
    _wait_for_turn(dock, app)

    assert seen, "the gate must call validate() before the question goes"
    assert isinstance(seen[0], Circuit), f"got {type(seen[0])!r}"
    assert box, "and the question must still go out"


def test_the_validator_never_runs_on_an_edit(dock, app, monkeypatch):
    """Design item 1: an edit stays cheap. Only Send validates."""
    import core.designer.validate as validate_module
    from PySide6.QtCore import QPointF

    calls: list[int] = []
    monkeypatch.setattr(validate_module, "validate",
                        lambda circuit: (calls.append(1) or []))

    window = dock.parent()
    window._arm_tool("load")
    window._place_armed_symbol(QPointF(400, 300))
    app.processEvents()

    assert calls == [], f"the validator must not run on an edit: {calls}"


def test_warnings_do_not_block_and_are_listed_in_the_message_log(dock, app,
                                                                 monkeypatch):
    """A15 / decision D3 / T5b: a warning is listed, and the question goes.

    Staged with a real warning-severity `Issue` (an island is the plan's own
    example): the turn must reach the provider, and the warning must appear
    where every other message goes - the Message Log.
    """
    import core.designer.validate as validate_module
    from core.designer.model import Issue

    def _warn(circuit):
        return [Issue(severity="warning", code="island",
                      message="Part of the drawing is not fed by any source.")]

    monkeypatch.setattr(validate_module, "validate", _warn)
    box: list[list[dict]] = []
    _recording_groq(monkeypatch, box)

    _send(dock, "what is on the drawing?")
    _wait_for_turn(dock, app)

    assert box, "a warning must never block the question"
    log = dock.parent()._log_view.toPlainText()
    assert "Warning: Part of the drawing is not fed by any source." in log, (
        f"the warning must be listed in the Message Log: {log[-300:]!r}")


def test_errors_block_and_the_chat_carries_the_validators_own_sentences(
        dock, app, monkeypatch):
    """A5 / T5 (second half of T17): the REAL validator's own words.

    Nothing is staged except the provider. The 13-bus is valid; one load
    dropped on empty canvas space is not, and `validate()` says which
    terminal is loose. The chat must carry that sentence, the question must
    stay in the box, and a blocked turn writes nothing.
    """
    from PySide6.QtCore import QPointF

    window = dock.parent()
    _open_13_bus(window, app)
    window._arm_tool("load")
    window._place_armed_symbol(QPointF(500, 400))
    app.processEvents()

    box: list[list[dict]] = []
    _recording_groq(monkeypatch, box)
    _send(dock, "why is bus nine low?")
    app.processEvents()

    assert not box, "an invalid drawing must not reach the provider"
    assert dock._worker is None, "no turn may start for an invalid drawing"
    assert dock._prompt_input.text() == "why is bus nine low?", (
        "the blocked question must stay in the box (D8 / A19)")
    chat = dock._chat_view.toPlainText()
    assert "Not sent" in chat, f"the chat must say why: {chat[-300:]!r}"
    assert "terminal t1 is not connected" in chat, (
        f"the validator's own sentence must reach the chat: {chat[-300:]!r}")
    assert "Load" in chat, f"the sentence must name the symbol: {chat[-300:]!r}"
    assert "drawing has problems" in window._ai_status_label.text(), (
        f"the status bar must show INVALID while it stands: "
        f"{window._ai_status_label.text()!r}")
    assert window._ai_snapshot_text is None, (
        "a blocked turn costs nothing: no snapshot write (A5)")


def test_a_vsource_alone_is_blocked_by_the_real_validator(dock, app,
                                                           monkeypatch):
    """T17 (first half): a source with nothing on it - the validator's words,
    not a rule written into the gate."""
    from PySide6.QtCore import QPointF

    window = dock.parent()
    window._arm_tool("vsource")
    window._place_armed_symbol(QPointF(0, 0))
    app.processEvents()

    box: list[list[dict]] = []
    _recording_groq(monkeypatch, box)
    _send(dock, "solve it")
    app.processEvents()

    assert not box and dock._worker is None
    chat = dock._chat_view.toPlainText()
    assert "terminal t1 is not connected" in chat, f"{chat[-300:]!r}"
    assert "Vsource" in chat, f"the sentence must name the symbol: {chat[-300:]!r}"


def test_a_failed_compile_blocks_the_turn_logs_in_red_and_keeps_whole_error(
        dock, app, monkeypatch):
    """A6 + A21 / T6 + T6b: the failure branch of the gate, in one pass.

    A stubbed OpenDSS error carries `<circuit>` and `&` - exactly what a plain
    `appendHtml` would eat. The whole message must survive as readable text,
    written in the one red the colour set owns (D10), with 0 solves, 0
    snapshot writes and 0 provider calls (A6).
    """
    from types import SimpleNamespace

    from core.session import CircuitSession
    import app.colors as colors

    window = dock.parent()
    _open_13_bus(window, app)
    counters = _install_counters(monkeypatch)

    def _fail(self, script, **kwargs):
        return SimpleNamespace(ok=False, warnings=[], data=None,
                               errors=["<circuit> & line 5: element not found"])

    monkeypatch.setattr(CircuitSession, "compile_script", _fail)
    _send(dock, "why is bus nine low?")
    app.processEvents()

    assert dock._worker is None, "a failed compile must stop the turn"
    assert counters["solve"] == 0, f"and nothing may be solved: {counters}"
    assert counters["write"] == 0, "and nothing may be written"
    assert counters["provider"] == 0, "and nothing may be sent"
    assert window._ai_snapshot_text is None, "A6: 0 snapshot writes"
    assert dock._prompt_input.text() == "why is bus nine low?", (
        "the question stays in the box (D8)")
    assert "could not be compiled" in dock._chat_view.toPlainText()

    log = window._log_view
    html = log.document().toHtml()
    assert colors.AI_STATUS_ALERT.name().lower() in html.lower(), (
        f"the failure line must be red (D10): {html[-300:]!r}")
    assert "&lt;circuit&gt;" in html, (
        f"the message must be escaped, not interpreted (A21): {html[-300:]!r}")
    plain = log.toPlainText()
    assert "<circuit> & line 5: element not found" in plain, (
        f"the WHOLE message must show as text (T6b): {plain[-300:]!r}")


def test_an_ai_change_is_kept_and_the_next_question_does_not_recompile(
        dock, app, monkeypatch):
    """A7 / T7: READY_AI_MODIFIED, drawing untouched -> 0/0/0 + 1 call.

    The AI's fix must survive the next question: no recompile may throw it
    away, and the context sentence must TELL the model the engine holds AI
    changes that are not in the drawing.
    """
    window = dock.parent()
    _open_13_bus(window, app)
    counters = _install_counters(monkeypatch)

    _send(dock, "what is on the drawing?")
    _wait_for_turn(dock, app)
    assert _counts(counters) == (1, 1, 1, 1), (
        f"the first question refreshes once: {_counts(counters)}")

    window._on_ai_circuit_state_changed("mitigate_overvoltage")
    app.processEvents()
    assert window._ai_changed_engine, "the AI change must be flagged"
    counters.update(compile=0, solve=0, write=0, provider=0)

    _send(dock, "and the lowest voltage bus?")
    _wait_for_turn(dock, app)

    assert _counts(counters) == (0, 0, 0, 1), (
        f"an AI change must be KEPT - no recompile over the fix: "
        f"{_counts(counters)}")
    sent = [m["content"] for m in counters["messages"][-1]]
    assert "ready_ai_modified" in sent[1], (
        f"the context must say so: {sent[1]!r}")
    assert len(sent[1]) <= 2500


def test_an_edit_after_an_ai_change_recompiles_and_says_it_was_discarded(
        dock, app, monkeypatch):
    """A9 / T8: 1 compile, 1 solve, 1 write, 1 call - and the Message Log
    SAYS the AI's earlier changes were discarded. Losing a fix in silence is
    exactly the failure this feature exists to prevent."""
    window = dock.parent()
    _open_13_bus(window, app)
    counters = _install_counters(monkeypatch)

    _send(dock, "what is on the drawing?")
    _wait_for_turn(dock, app)
    window._on_ai_circuit_state_changed("mitigate_overvoltage")
    assert window._ai_changed_engine
    counters.update(compile=0, solve=0, write=0, provider=0)

    # One real edit: the system frequency rewrites the panel text WITHOUT
    # pushing an undo command (the review's fourth case) - only the text
    # compare can see it, and the gate must.
    window.base_frequency = 50.0
    window.refresh_script()
    app.processEvents()

    _send(dock, "does the engine match my drawing now?")
    _wait_for_turn(dock, app)

    assert _counts(counters) == (1, 1, 1, 1), f"{_counts(counters)}"
    log = window._log_view.toPlainText()
    assert "discarded" in log, (
        f"the discard must be said out loud: {log[-300:]!r}")
    assert not window._ai_changed_engine, (
        "the recompile made the engine the drawing's again")


def test_a_solve_after_an_ai_change_keeps_the_flag_and_avoids_recompile(
        dock, app, monkeypatch):
    """D6-a: a plain solve must NOT clear _ai_changed_engine.

    Pre-registered: 'READY_AI_MODIFIED then F6 -> flag still set,
    next question 0 compiles.' F6 is gone (D7/D9), so Study > Solve or F7
    stand in; the point is that a solve does not reload the drawing, so the
    flag - which means 'the engine holds something the drawing does not
    describe' - must survive it.
    """
    window = dock.parent()
    _open_13_bus(window, app)
    counters = _install_counters(monkeypatch)

    _send(dock, "what is on the drawing?")
    _wait_for_turn(dock, app)
    assert _counts(counters) == (1, 1, 1, 1)

    window._on_ai_circuit_state_changed("mitigate_overvoltage")
    assert window._ai_changed_engine, "the AI change must be flagged"

    window.solve()
    app.processEvents()

    assert window._ai_changed_engine, (
        "a plain solve must not clear the flag (D6-a)")

    counters.update(compile=0, solve=0, write=0, provider=0)
    _send(dock, "and the lowest voltage bus?")
    _wait_for_turn(dock, app)

    assert _counts(counters) == (0, 0, 0, 1), (
        f"the flag survived the solve, so the next question must not "
        f"recompile: {_counts(counters)}")


def test_the_automatic_refresh_writes_exactly_one_line_and_ready_writes_none(
        dock, app, monkeypatch):
    """A14 / D2 / T20: one line when the app refreshes BY ITSELF, none after.

    Measured on the Message Log itself: the first Send compiles, writes,
    solves and announces it - in exactly one line. The second Send with no
    edit is the READY path and must add nothing at all.
    """
    window = dock.parent()
    _open_13_bus(window, app)
    box: list[list[dict]] = []
    _recording_groq(monkeypatch, box)
    log = window._log_view

    before = len(log.toPlainText().splitlines())
    _send(dock, "what is on the drawing?")
    _wait_for_turn(dock, app)
    after_first = log.toPlainText().splitlines()
    assert len(after_first) - before == 1, (
        f"exactly one line for the automatic refresh (A14): "
        f"{after_first[before:]!r}")
    assert after_first[-1] == "The AI's view of your drawing was refreshed."

    _send(dock, "and the lowest voltage bus?")
    _wait_for_turn(dock, app)
    assert len(log.toPlainText().splitlines()) == len(after_first), (
        "the READY path must write no line at all (A14)")


def test_f6_is_gone_and_the_study_menu_can_still_solve(dock):
    """The owner's decision: remove F6 entirely - nothing may bind it.

    F6 used to be Study > Solve's shortcut and F5 Study > Compile's; the owner
    removed both, so no action anywhere may carry either key again. The menu
    entries themselves stay - the automatic path (Send) is the way to get an
    answer now, and Compile/Solve remain available as plain gestures.
    """
    from PySide6.QtGui import QAction

    window = dock.parent()
    bound = [action.shortcut().toString()
             for action in window.findChildren(QAction)
             if not action.shortcut().isEmpty()]
    assert "F6" not in bound, f"F6 is bound again: {bound}"
    assert "F5" not in bound, f"F5 is bound again: {bound}"
    assert window.compile_and_solve_action.shortcut().isEmpty(), (
        "Study > Compile & Solve must keep no shortcut")
    texts = [a.text() for a in window.findChildren(QAction)]
    assert any("Solve" in text for text in texts), (
        "the Study > Compile & Solve menu entry itself must stay")


def test_no_menu_action_publishes_the_ai_view_any_more(dock):
    """D9: the manual action is deleted and NOTHING replaces it."""
    from PySide6.QtGui import QAction

    window = dock.parent()
    texts = [a.text() for a in window.findChildren(QAction)]
    offenders = [text for text in texts if "Update AI" in text]
    assert not offenders, f"the deleted action is back: {offenders}"


def test_nothing_manual_is_left_in_the_app_sources():
    """A12 / T11 / T20: a source scan of `app/*.py` for the deleted strings.

    Two documented hits in `app/ai_snapshot.py` are allowed BY LINE, because
    that file is on the DO NOT TOUCH list: its module docstring names the old
    menu action (line 9) and the old standing message (line 29), exactly as
    the report records. Every other hit - in the files this chunk owns
    included - must be zero, or a manual step the owner can no longer perform
    is still being advertised in the source.
    """
    deleted = ("Update AI's view of the drawing", "cannot see your drawing yet",
               "Press Compile (F5)")
    allowed = {("ai_snapshot.py", 9), ("ai_snapshot.py", 29)}
    hits = []
    for path in sorted((PROJECT_ROOT / "app").glob("*.py")):
        for number, line in enumerate(
                path.read_text(encoding="utf-8").splitlines(), 1):
            for phrase in deleted:
                if phrase in line:
                    hits.append((path.name, number, phrase))
    stray = [hit for hit in hits if (hit[0], hit[1]) not in allowed]
    assert not stray, f"deleted strings are still advertised in app/: {stray}"


def test_the_window_own_one_sentence_reaches_the_groq_request(dock, app,
                                                              monkeypatch):
    """A11 for the REAL installed hook - nothing fake is set here.

    The dock carries `_turn_context_sentence` straight from `_make_ai_dock`,
    and THAT is what the Groq worker must receive: the window's own sentence,
    at the long paragraph's old place in the messages, under the cap.
    """
    window = dock.parent()
    box: list[list[dict]] = []
    _recording_groq(monkeypatch, box)
    assert dock._turn_context_hook == window._turn_context_sentence, (
        "this test is only honest with the window's own hook installed")

    _send(dock, "what is on the drawing?")
    _wait_for_turn(dock, app)

    assert box, "the turn must have run"
    sent = [m["content"] for m in box[0]]
    assert sent[1] == window._turn_context_sentence(), (
        f"the request must carry the window's own sentence: {sent[1]!r}")
    assert len(sent[1]) <= MAX_CONTEXT_CHARS
    assert "no circuit is drawn yet" in sent[1], (
        f"a fresh window is EMPTY: {sent[1]!r}")


# ---------------------------------------------------------------------------
# 6. The pre-registered counts (A1, A2, A3, A13), and the lock under them.
# ---------------------------------------------------------------------------

def test_fifty_edits_touch_nothing_at_all(dock, app, monkeypatch):
    """A1 / T1: 50 real edits -> 0 compiles, 0 solves, 0 writes, 0 calls.

    Every edit is the real gesture path (arm the tool, place the symbol), and
    all five places are spied BEFORE the first one. The readiness decision is
    not on the edit path at all: `app/ai_sync.py` holds no state and nothing
    calls it from `refresh_script`.
    """
    from PySide6.QtCore import QPointF

    window = dock.parent()
    counters = _install_counters(monkeypatch)

    for i in range(50):
        window._arm_tool("load")
        window._place_armed_symbol(
            QPointF(200 + (i % 10) * 60, 200 + (i // 10) * 50))
        app.processEvents()

    assert window.undo_stack.count() == 50, (
        f"every edit must really have happened: {window.undo_stack.count()}")
    assert _counts(counters) == (0, 0, 0, 0), (
        f"an edit must touch nothing: {_counts(counters)}")


def test_the_first_question_after_an_edit_does_one_of_each(dock, app,
                                                           monkeypatch):
    """A2 / T2: one edit, then Send -> exactly 1/1/1/1.

    The edit is the base-frequency change: it rewrites the panel text WITHOUT
    pushing an undo command (the review's fourth case), so only the text
    compare can see it - and the gate must.
    """
    window = dock.parent()
    _open_13_bus(window, app)
    window.base_frequency = 50.0
    window.refresh_script()
    app.processEvents()
    assert "defaultbasefrequency=50" in window.script_view.toPlainText().lower()

    counters = _install_counters(monkeypatch)
    _send(dock, "what is on the drawing?")
    _wait_for_turn(dock, app)

    assert _counts(counters) == (1, 1, 1, 1), (
        f"the first question after an edit must refresh exactly once: "
        f"{_counts(counters)}")


def test_the_second_question_with_no_edit_is_free(dock, app, monkeypatch):
    """A3 / T3: after the first refresh, the next Send with no edit is
    0 compiles, 0 solves, 0 writes - and exactly one more provider call."""
    window = dock.parent()
    _open_13_bus(window, app)
    counters = _install_counters(monkeypatch)

    _send(dock, "what is on the drawing?")
    _wait_for_turn(dock, app)
    assert _counts(counters) == (1, 1, 1, 1), (
        f"the first question sets the baseline: {_counts(counters)}")
    counters.update(compile=0, solve=0, write=0, provider=0)

    _send(dock, "and the lowest voltage bus?")
    _wait_for_turn(dock, app)

    assert _counts(counters) == (0, 0, 0, 1), (
        f"a second question with no edit must be free: {_counts(counters)}")


def test_compile_still_publishes_nothing(dock, app, monkeypatch):
    """A13 / D7 / T19: Compile on its own -> 1 compile, 0 writes, 0 calls.

    The user gesture (Study > Compile; no keyboard shortcut since the owner
    removed F5) is untouched except that it no longer writes the AI's
    copy: nothing manual publishes that any more.
    """
    window = dock.parent()
    _open_13_bus(window, app)
    counters = _install_counters(monkeypatch)

    window.compile()
    app.processEvents()

    assert _counts(counters) == (1, 0, 0, 0), (
        f"Compile must compile and nothing else: {_counts(counters)}")
    assert window._ai_snapshot_text is None, (
        "no snapshot was ever written by Compile (D7)")


def test_twenty_refresh_cycles_under_the_engine_lock_all_finish(dock, app,
                                                                monkeypatch):
    """Plan risk 6: the gate's compile+solve shares the engine lock.

    20 real edit -> Send cycles, each bounded by the same 30-second watchdog
    every other test here uses: a lock problem would MISS the deadline and
    fail the assertions, not hang the suite. Every round must refresh and
    reach the provider exactly once.
    """
    window = dock.parent()
    _open_13_bus(window, app)
    counters = _install_counters(monkeypatch)

    for round_number in range(20):
        window.base_frequency = 50.0 + round_number
        window.refresh_script()
        _send(dock, f"round {round_number}: what is on the drawing?")
        _wait_for_turn(dock, app)

    assert _counts(counters) == (20, 20, 20, 20), (
        f"every round must refresh and reach the provider once: "
        f"{_counts(counters)}")


def test_closing_the_window_while_a_turn_is_in_flight_is_safe(dock, app,
                                                               monkeypatch):
    """T15: closing the window while a turn is running cancels the worker
    without crashing or leaving a thread behind.

    The provider blocks on an event so the worker is still in flight when the
    window closes; closeEvent cancels and joins it, then we release the event so
    the thread can exit. The test passes if we get here without a crash and the
    worker thread has finished.
    """
    import threading

    release = threading.Event()

    def _blocking(messages, tools_offered, api_key, **kwargs):
        release.wait(timeout=10)
        return ("Done.", [])

    monkeypatch.setattr(ai_dock, "call_groq", _blocking)

    _send(dock, "what is on the drawing?")
    worker = dock._worker
    assert worker is not None
    assert worker.isRunning(), "the turn must be in flight"

    window = dock.parent()
    window.close()
    app.processEvents()
    release.set()
    time.sleep(0.5)
    app.processEvents()
    assert not worker.isRunning(), (
        "the worker must not outlive the window")




