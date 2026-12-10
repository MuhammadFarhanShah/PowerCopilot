"""Offscreen tests for the 5d model selector in the AI dock.

Pins three cheap behaviors of the GUI model picker:
1. the combobox populates from the shared list_ollama_models() detection,
2. default selection is DEFAULT_MODEL when present, else the first detected
   model (and DEFAULT_MODEL alone when nothing was detected),
3. the selected name is the one sent in the outgoing /api/chat payload.

Persistence across restarts and "selected model no longer exists" fallback are
explicitly out of scope for 5d (docs/PROGRESS.md) and are not tested here.
Uses the same offscreen idiom as tests/test_gui_lifecycle.py.
"""
from __future__ import annotations

import gc
import os
import sys
import threading
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

# Same headless idiom as main.py and tools/render_check.py, so plain `pytest`
# can construct the GUI without a display.
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

import app.ai_dock as ai_dock  # noqa: E402
from app.ai_dock import AIDock  # noqa: E402
from app.ai_dock import PROVIDER_OLLAMA  # noqa: E402
from core.session import CircuitSession  # noqa: E402
from tools.ollama_utils import DEFAULT_MODEL  # noqa: E402


def _enable_ollama_for_test(monkeypatch, dock: AIDock) -> None:
    """Select Ollama AND lift the "not enabled yet" guard for this dock.

    Part B switched Ollama off: choosing it now produces one plain sentence and no
    turn (`ai_dock.PROVIDER_NOT_ENABLED_TEXT`). That is the intended behaviour, and
    `tests/test_ai_dock_in_editor.py` pins it.

    These tests are about the Ollama code that is KEPT for the day it is switched on
    - the selector, the auto-launch, the streaming send. So they patch the guard out
    rather than pretending the provider is on: monkeypatch restores it afterwards,
    so no test can leak the change into another one. If Ollama is ever enabled for
    real, these tests still describe the path they cover.
    """
    monkeypatch.setattr(
        ai_dock, "PROVIDER_NOT_ENABLED_TEXT", {}, raising=True
    )
    dock._provider_combo.setCurrentText(PROVIDER_OLLAMA)


def _make_dock(monkeypatch, detected: list[str]) -> AIDock:
    """A dock with Ollama switched ON, the way it behaved before Part B.

    Ollama is now the OFF-by-default provider (app/ai_settings.py), so these tests
    - which are all about Ollama's model selector and its auto-launch - have to ask
    for it explicitly. `_make_dock` is where they ask, so the intent is stated once
    instead of in every test.

    The opt-in pops `detected` from one `list_ollama_models()` call. Part B removed
    the call from the constructor (it was a ~4.1s GUI-thread freeze against a
    stopped Ollama, and Ollama is off by default), so it is made here instead -
    which is exactly what the Ollama send preflight does before a turn.
    """
    monkeypatch.setattr(
        ai_dock, "PROVIDER_NOT_ENABLED_TEXT", {}, raising=True
    )
    monkeypatch.setattr(ai_dock, "list_ollama_models", lambda *a, **k: list(detected))
    dock = AIDock(CircuitSession())
    dock._provider_combo.setCurrentText(PROVIDER_OLLAMA)
    dock._populate_model_combo()
    return dock


def _combo_items(dock: AIDock) -> list[str]:
    combo = dock._model_combo
    return [combo.itemText(i) for i in range(combo.count())]


def _settle_probe(dock: AIDock, app, timeout_ms: int = 5000) -> None:
    """Wait for the background /api/tags probe and deliver its queued result.

    The 1s poll now runs its fetch on a worker thread (it used to block the GUI
    thread for ~4.1s whenever Ollama was down), so a tick's effect on the combo
    arrives via a queued signal. Tests must let the event loop run before
    asserting, exactly as the real app does.
    """
    worker = dock._refresh_worker
    assert worker is not None, "a tick must have started a probe"
    assert worker.wait(timeout_ms), "the probe thread must finish"
    # wait() returns once run() is done; the emitted signal is still queued, so
    # pump the loop to deliver it to _on_models_detected.
    app.processEvents()


def test_selector_populates_from_detected_models(monkeypatch):
    """The combobox lists exactly what detection returned, defaulting to DEFAULT_MODEL."""
    app = QApplication.instance() or QApplication([])
    dock = _make_dock(monkeypatch, ["llama3.2:latest", DEFAULT_MODEL, "mistral:7b"])
    try:
        assert _combo_items(dock) == ["llama3.2:latest", DEFAULT_MODEL, "mistral:7b"]
        assert dock._model_combo.currentText() == DEFAULT_MODEL
    finally:
        dock.deleteLater()
        app.processEvents()


def test_selector_defaults_to_first_model_when_default_absent(monkeypatch):
    """DEFAULT_MODEL not installed: the first detected model is selected instead."""
    app = QApplication.instance() or QApplication([])
    dock = _make_dock(monkeypatch, ["llama3.2:latest", "mistral:7b"])
    try:
        assert dock._model_combo.currentText() == "llama3.2:latest"
    finally:
        dock.deleteLater()
        app.processEvents()


def test_selector_keeps_historical_default_when_nothing_detected(monkeypatch):
    """Ollama unreachable / zero models: pre-selector behavior (DEFAULT_MODEL) preserved."""
    app = QApplication.instance() or QApplication([])
    dock = _make_dock(monkeypatch, [])
    try:
        assert _combo_items(dock) == [DEFAULT_MODEL]
        assert dock._model_combo.currentText() == DEFAULT_MODEL
    finally:
        dock.deleteLater()
        app.processEvents()


def test_selected_model_flows_into_chat_payload(monkeypatch):
    """The combo selection is the model name in the outgoing /api/chat payload."""
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(
        ai_dock, "list_ollama_models", lambda *a, **k: ["llama3.2:latest", DEFAULT_MODEL]
    )
    monkeypatch.setattr(ai_dock, "check_ollama", lambda *a, **k: (True, ""))

    captured: list[dict] = []

    class _FakeStream:
        status_code = 200

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def iter_lines(self):
            yield '{"message": {"content": "ok"}, "done": true, "eval_count": 1}'

    class _FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def stream(self, method, url, json=None, **kwargs):
            captured.append(json)
            return _FakeStream()

    monkeypatch.setattr(ai_dock.httpx, "Client", _FakeClient)

    dock = AIDock(CircuitSession())
    try:
        # Ollama off by default (Part B): these tests are about the Ollama send
        # path, so they enable it explicitly.
        _enable_ollama_for_test(monkeypatch, dock)
        # The combo starts holding only DEFAULT_MODEL (Part B: no constructor
        # probe), so fill it the way the send preflight does before choosing.
        dock._populate_model_combo()
        dock._model_combo.setCurrentText("llama3.2:latest")
        dock._prompt_input.setText("hello")
        dock._on_send_clicked()

        worker = dock._worker
        assert worker is not None, "send must have created the worker"
        assert worker.wait(5000), "worker thread must finish"
        assert captured, "the chat request must have been sent"
        assert captured[0]["model"] == "llama3.2:latest"
    finally:
        dock.deleteLater()
        app.processEvents()


# --- Automatic refresh (no button) + auto-launch on first prompt ---------------
# The bug these pin: with Ollama not running at construction, the combo held only
# DEFAULT_MODEL and stayed that way forever, and the first prompt dead-ended on
# "Ollama is not running". Refresh re-queries; auto-launch starts the server.


def test_refresh_adopts_models_that_appear_later(monkeypatch):
    """Ollama comes up after the dock: the combo repopulates without a button.

    Part B changed WHEN this starts, not WHETHER it works. The constructor no
    longer probes (that cost ~4.1s on the GUI thread against a stopped Ollama, and
    Ollama is now off by default), so the poll is started explicitly here - by the
    same `_start_model_refresh_if_needed` the Ollama send path uses.
    """
    app = QApplication.instance() or QApplication([])
    # Queued detections: one still-empty tick, then the models. Part B removed the
    # constructor's call, so there is one entry fewer to feed.
    detected: list[list[str]] = [[], ["llama3.2:latest", DEFAULT_MODEL, "mistral:7b"]]
    monkeypatch.setattr(ai_dock, "list_ollama_models", lambda *a, **k: list(detected.pop(0) or []))

    dock = AIDock(CircuitSession())
    try:
        assert _combo_items(dock) == [DEFAULT_MODEL], "starts on the fallback"
        assert not dock._model_refresh_timer.isActive(), (
            "Part B: nothing polls at construction any more"
        )

        dock._provider_combo.setCurrentText(PROVIDER_OLLAMA)
        dock._start_model_refresh_if_needed()
        assert dock._model_refresh_timer.isActive(), "must poll once asked to"

        # First tick: still nothing detected, so keep polling.
        dock._on_refresh_models()
        _settle_probe(dock, app)
        assert dock._model_refresh_timer.isActive()

        # Second tick: models appear -> adopt them and stop polling for good.
        dock._on_refresh_models()
        _settle_probe(dock, app)
        assert _combo_items(dock) == ["llama3.2:latest", DEFAULT_MODEL, "mistral:7b"]
        assert not dock._model_refresh_timer.isActive(), "must stop once models load"
    finally:
        dock.deleteLater()
        app.processEvents()


def test_refresh_tick_does_not_block_the_gui_thread(monkeypatch):
    """The regression this pins: a poll tick must not stall the event loop.

    Live cause: with Ollama stopped, one /api/tags probe measured 4.1s (localhost
    resolves to ::1 and 127.0.0.1 and each refused connect cost ~2s). The tick
    called it on the GUI thread, so the window was frozen ~4s out of every 5 and
    clicks took 2-3s to land. The fetch must therefore happen off the GUI thread,
    and the tick must return immediately.
    """
    import time

    app = QApplication.instance() or QApplication([])
    release = threading.Event()

    def _slow_probe(*a, **k):
        # Stand in for the real 4.1s round trip, but stay well inside the test
        # timeout: the point is that the SLOWNESS is on the worker, not the loop.
        release.wait(timeout=3.0)
        return []

    monkeypatch.setattr(ai_dock, "list_ollama_models", _slow_probe)
    dock = AIDock(CircuitSession())
    try:
        # Let the constructor's own synchronous probe return immediately.
        release.set()
        release.clear()

        t0 = time.perf_counter()
        dock._on_refresh_models()
        elapsed = time.perf_counter() - t0

        assert elapsed < 0.5, (
            "the tick returned in %.3fs: it is doing the HTTP probe on the GUI "
            "thread, which is the freeze this fix removes" % elapsed
        )
        assert dock._refresh_worker is not None and dock._refresh_worker.isRunning(), (
            "the slow probe must still be running on the worker thread"
        )
        # The GUI thread is still responsive while that probe is in flight.
        assert app.processEvents() is None

        release.set()
        _settle_probe(dock, app)
    finally:
        release.set()
        dock.close()
        dock.deleteLater()
        app.processEvents()


def test_refresh_is_inactive_when_models_already_available(monkeypatch):
    """Healthy startup: nothing polls, because Part B polls nothing at all."""
    app = QApplication.instance() or QApplication([])
    dock = _make_dock(monkeypatch, ["llama3.2:latest", DEFAULT_MODEL])
    try:
        assert not dock._model_refresh_timer.isActive(), (
            "no polling when the model list is already populated"
        )
    finally:
        dock.deleteLater()
        app.processEvents()


def test_the_constructor_makes_no_network_call(monkeypatch):
    """Part B: building the dock must not touch the network.

    The constructor used to call `list_ollama_models()` synchronously - measured at
    ~4.1s against a stopped Ollama, on the GUI thread, during window construction.
    Ollama is off by default now, so the constructor must not ask a server it will
    not use. This is the same property the window-level test in
    tests/test_ai_dock_in_editor.py checks with the whole window; here it is
    pinned at the dock, where the call used to be.
    """
    app = QApplication.instance() or QApplication([])
    calls: list[int] = []

    def _forbidden(*a, **k):
        calls.append(1)
        raise AssertionError(
            "the AIDock constructor must not make a network call"
        )

    monkeypatch.setattr(ai_dock, "list_ollama_models", _forbidden)
    monkeypatch.setattr(ai_dock, "check_ollama", _forbidden)
    dock = AIDock(CircuitSession())
    try:
        assert not calls, "the constructor probed the network"
        assert not dock._model_refresh_timer.isActive(), (
            "the constructor must not start a polling thread"
        )
    finally:
        dock.deleteLater()
        app.processEvents()


def test_refresh_preserves_user_selection(monkeypatch):
    """A late model list must not silently change what the user had selected."""
    app = QApplication.instance() or QApplication([])
    dock = _make_dock(monkeypatch, ["llama3.2:latest"])
    try:
        dock._model_combo.setCurrentText("llama3.2:latest")
        monkeypatch.setattr(
            ai_dock, "list_ollama_models", lambda *a, **k: ["llama3.2:latest", "mistral:7b"]
        )
        assert dock._populate_model_combo() is True
        assert _combo_items(dock) == ["llama3.2:latest", "mistral:7b"]
        assert dock._model_combo.currentText() == "llama3.2:latest", "selection preserved"
    finally:
        dock.deleteLater()
        app.processEvents()


def _fake_stream_client(captured: list[dict]):
    """Build a stub httpx.Client whose stream() records the request payload."""

    class _FakeStream:
        status_code = 200

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def iter_lines(self):
            yield '{"message": {"content": "ok"}, "done": true, "eval_count": 1}'

    class _FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def stream(self, method, url, json=None, **kwargs):
            captured.append(json)
            return _FakeStream()

    return _FakeClient


def test_send_launches_ollama_and_still_answers(monkeypatch):
    """First prompt with Ollama down: start it, then answer the question."""
    app = QApplication.instance() or QApplication([])
    checks = {"n": 0}

    def _check(*a, **k):
        checks["n"] += 1
        if checks["n"] == 1:
            return False, "Ollama is not running or unreachable at http://x."
        return True, ""

    monkeypatch.setattr(ai_dock, "check_ollama", _check)
    launched: list[bool] = []
    monkeypatch.setattr(ai_dock, "launch_ollama", lambda *a, **k: launched.append(True) or True)
    waited: list[float] = []
    monkeypatch.setattr(
        ai_dock, "wait_for_ollama", lambda base_url, timeout=None: waited.append(timeout) or True
    )
    # Before the launch nothing is detectable; afterwards more models are.
    models = {"calls": 0}

    def _models(*a, **k):
        models["calls"] += 1
        return [DEFAULT_MODEL] if models["calls"] == 1 else [DEFAULT_MODEL, "llama3.2:latest"]

    monkeypatch.setattr(ai_dock, "list_ollama_models", _models)
    monkeypatch.setattr(ai_dock, "get_ollama_tools_for_session", lambda session, provider="Ollama": [])

    captured: list[dict] = []
    monkeypatch.setattr(ai_dock.httpx, "Client", _fake_stream_client(captured))

    dock = AIDock(CircuitSession())
    try:
        # Ollama off by default (Part B): enable it explicitly for this Ollama test.
        _enable_ollama_for_test(monkeypatch, dock)
        dock._prompt_input.setText("what are the voltage violations")
        dock._on_send_clicked()

        assert launched, "Ollama must be launched when the preflight fails"
        assert waited, "must wait for the server to become reachable"
        assert dock._worker is not None, "the turn must continue, not dead-end"
        assert dock._worker.wait(5000)
        assert captured, "the answer request must actually be sent"
    finally:
        dock.deleteLater()
        app.processEvents()


def test_send_reports_error_when_ollama_cannot_be_launched(monkeypatch):
    """Genuine launch failure keeps the old, actionable error (no false promise)."""
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(ai_dock, "list_ollama_models", lambda *a, **k: [])
    monkeypatch.setattr(
        ai_dock,
        "check_ollama",
        lambda *a, **k: (False, "Ollama is not running or unreachable at http://x."),
    )
    monkeypatch.setattr(ai_dock, "launch_ollama", lambda *a, **k: False)

    dock = AIDock(CircuitSession())
    try:
        # Ollama off by default (Part B): enable it explicitly for this Ollama test.
        _enable_ollama_for_test(monkeypatch, dock)
        dock._prompt_input.setText("hello")
        dock._on_send_clicked()

        assert dock._worker is None, "must not start a worker when launch failed"
        assert dock._status_label.text() == "Preflight error"
        assert "Ollama is not running" in dock._chat_view.toPlainText()
        assert dock._prompt_input.isEnabled(), "input must be re-enabled"
    finally:
        dock.deleteLater()
        app.processEvents()


def test_delete_later_joins_the_probe_thread(monkeypatch):
    """A dock destroyed WITHOUT closeEvent must not leak a running QThread.

    QDockWidget.deleteLater() never runs closeEvent, so the teardown guarantee
    cannot live there alone: a still-running probe would outlive the widget and
    abort the process with "QThread: Destroyed while thread is still running".
    That warning appeared in full-suite runs, where one test's leftover dock
    timer fired inside a later test's processEvents().

    The assertion is that the teardown path RAN, not that the worker's C++ object
    is still queryable: once __del__ has joined the thread, Qt has deleted the
    C++ side and touching worker.isRunning() raises "Internal C++ object already
    deleted". Probing that is itself the proof the thread did not outlive it.
    """
    app = QApplication.instance() or QApplication([])
    release = threading.Event()
    release.set()  # let the constructor's own probe return immediately

    monkeypatch.setattr(
        ai_dock, "list_ollama_models", lambda *a, **k: (release.wait(2.0), [])[1]
    )
    dock = AIDock(CircuitSession())
    # Ollama off by default (Part B): the poll is what this test is about, so it
    # is started explicitly - the teardown guarantees are unchanged by Part B.
    dock._start_model_refresh_if_needed()
    assert dock._model_refresh_timer.isActive()

    # Start a probe that is still running at teardown, then destroy the dock
    # WITHOUT ever calling close() - the deleteLater() path.
    release.clear()
    dock._on_refresh_models()
    worker = dock._refresh_worker
    assert worker is not None and worker.isRunning()

    calls: list[str] = []
    original = ai_dock.AIDock._stop_model_refresh

    def _traced(self):
        calls.append("stopped")
        return original(self)

    monkeypatch.setattr(ai_dock.AIDock, "_stop_model_refresh", _traced)

    del dock  # drop the last strong reference
    app.processEvents()  # deliver the deferred delete
    gc.collect()
    app.processEvents()

    assert "stopped" in calls, (
        "the dock was destroyed without running _stop_model_refresh, so the "
        "probe thread was never joined"
    )
    try:
        still_running = worker.isRunning()
    except RuntimeError:
        # The C++ worker is gone, which is the strongest form of the guarantee:
        # __del__ joined it and Qt then destroyed it.
        still_running = False
    assert not still_running, (
        "the probe was still running when the dock was destroyed: the thread "
        "outlived the widget and would abort the process at teardown"
    )


def test_close_stops_the_refresh_timer(monkeypatch):
    """The timer must not outlive the widget and keep polling /api/tags."""
    app = QApplication.instance() or QApplication([])
    dock = _make_dock(monkeypatch, [])
    try:
        # Ollama off by default (Part B): start the poll explicitly, since that is
        # what this teardown guarantee protects.
        dock._start_model_refresh_if_needed()
        assert dock._model_refresh_timer.isActive()
        dock.close()
        assert not dock._model_refresh_timer.isActive(), "closeEvent must stop the timer"
    finally:
        dock.deleteLater()
        app.processEvents()
