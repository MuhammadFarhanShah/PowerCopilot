"""Offscreen tests for persistent cloud API keys (Options -> Edit API Keys).

Pins the behaviour that replaced the old inline key fields in the AI dock
header (Option A):

1. the Provider selector is present and the Model selector is VISIBLE only for
   Ollama - cloud providers hide it because each has one hardcoded model,
2. saving through the dialog persists both keys and pushes them into the dock,
   so a key is entered once and survives a restart,
3. cancelling the dialog discards the edit and changes nothing,
4. a cloud provider with no saved key reports the existing plain error and
   points at the Options menu, without leaking any key.

QSettings is stubbed throughout, so these tests never touch the real
GridOrch/CircuitViewer settings on the test machine. Uses the same offscreen
idiom as tests/test_gui_lifecycle.py.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

import app.ai_dock as ai_dock  # noqa: E402
import app.main_window as main_window  # noqa: E402
from app.ai_dock import (  # noqa: E402
    PROVIDER_GEMINI,
    PROVIDER_GROQ,
    PROVIDER_MISTRAL,
    PROVIDER_OLLAMA,
    AIDock,
)
from core.session import CircuitSession  # noqa: E402
from tools.ollama_utils import DEFAULT_MODEL  # noqa: E402

FAKE_GEMINI = "gemini-key-not-a-credential"
FAKE_GROQ = "groq-key-not-a-credential"
FAKE_MISTRAL = "mistral-key-not-a-credential"


class _MemorySettings:
    """QSettings stand-in so tests never touch the real user settings.

    The store is class-level on purpose: a real QSettings outlives any single
    object, and the "enter once, survives a restart" behaviour depends on that.
    A per-instance dict would silently make a fresh window start empty.
    """

    store: dict = {}

    def __init__(self, *args, **kwargs):
        self._data = _MemorySettings.store

    def setValue(self, key, value):
        self._data[key] = value

    def value(self, key, default=None):
        return self._data.get(key, default)


def _reset_settings_store():
    _MemorySettings.store = {}


def _dock(monkeypatch) -> AIDock:
    monkeypatch.setattr(ai_dock, "list_ollama_models", lambda *a, **k: [DEFAULT_MODEL])
    # Part B: Ollama is offered but NOT the default - Groq is. These tests are
    # about the key/menu behaviour of the default cloud provider, so they start
    # from the real default rather than forcing Ollama on.
    return AIDock(CircuitSession())


def _window(monkeypatch):
    monkeypatch.setattr(main_window, "QSettings", _MemorySettings)
    monkeypatch.setattr(ai_dock, "list_ollama_models", lambda *a, **k: [DEFAULT_MODEL])
    return main_window.MainWindow()


def test_model_selector_is_hidden_for_cloud_providers(monkeypatch):
    """The local model dropdown appears for Ollama and disappears for Groq.

    Part B changed the picker, not this rule. Gemini is hidden entirely
    (app/ai_settings.PROVIDERS offers Groq and Ollama only), so this covers the
    providers a user can actually choose. Gemini's own code and its
    model-selector behaviour are untouched.
    """
    app = QApplication.instance() or QApplication([])
    dock = _dock(monkeypatch)
    try:
        dock.show()
        # Groq is the default (Part B), so the local model picker starts hidden.
        assert not dock._header_label.isVisibleTo(dock)
        assert not dock._model_combo.isVisibleTo(dock)

        # Mistral is also a cloud provider and hides the local model picker.
        dock._provider_combo.setCurrentText(PROVIDER_MISTRAL)
        assert not dock._header_label.isVisibleTo(dock)
        assert not dock._model_combo.isVisibleTo(dock)

        # Choosing Ollama shows both.
        dock._provider_combo.setCurrentText(PROVIDER_OLLAMA)
        assert dock._header_label.isVisibleTo(dock)
        assert dock._model_combo.isVisibleTo(dock)

        for cloud in (PROVIDER_GROQ, PROVIDER_MISTRAL):
            dock._provider_combo.setCurrentText(cloud)
            assert not dock._header_label.isVisibleTo(dock), f"{cloud} must hide the Model label"
            assert not dock._model_combo.isVisibleTo(dock), f"{cloud} must hide the Model combo"

        # ...and it comes back for Ollama.
        dock._provider_combo.setCurrentText(PROVIDER_OLLAMA)
        assert dock._model_combo.isVisibleTo(dock)
        # Hiding must never clear the selection: close-time Ollama unload reads
        # selected_model() and would break if the combo were emptied.
        assert dock.selected_model == DEFAULT_MODEL
    finally:
        dock.deleteLater()
        app.processEvents()


def test_saved_keys_reach_the_dock_and_survive_a_reload(monkeypatch):
    """Enter-once behaviour: save via the dialog, then a fresh window has them."""
    app = QApplication.instance() or QApplication([])
    _reset_settings_store()
    window = _window(monkeypatch)
    try:
        # Simulate Options -> Edit API Keys... accepting the dialog.
        monkeypatch.setattr(
            main_window.ApiKeyDialog,
            "edit_keys",
            staticmethod(
                lambda parent, g="", q="", m="": (True, FAKE_GEMINI, FAKE_GROQ, FAKE_MISTRAL)
            ),
        )
        window._show_api_key_dialog()

        # Persisted in settings...
        assert window._settings.value("apiKeys/gemini") == FAKE_GEMINI
        assert window._settings.value("apiKeys/groq") == FAKE_GROQ
        assert window._settings.value("apiKeys/mistral") == FAKE_MISTRAL
        # ...and pushed into the live dock, one provider each, never crossed.
        assert window._ai_dock._api_key_for(PROVIDER_GEMINI) == FAKE_GEMINI
        assert window._ai_dock._api_key_for(PROVIDER_GROQ) == FAKE_GROQ
        assert window._ai_dock._api_key_for(PROVIDER_MISTRAL) == FAKE_MISTRAL
        assert window._ai_dock._api_key_for(PROVIDER_OLLAMA) == ""

        # A brand new window reading the same settings starts with the keys
        # already available - this is the "enter once" requirement.
        window2 = _window(monkeypatch)
        try:
            assert window2._ai_dock._api_key_for(PROVIDER_GEMINI) == FAKE_GEMINI
            assert window2._ai_dock._api_key_for(PROVIDER_GROQ) == FAKE_GROQ
            assert window2._ai_dock._api_key_for(PROVIDER_MISTRAL) == FAKE_MISTRAL
        finally:
            window2.deleteLater()
    finally:
        window.deleteLater()
        app.processEvents()


def test_cancelled_dialog_changes_nothing(monkeypatch):
    """Cancel must not persist, and must not disturb the loaded keys."""
    app = QApplication.instance() or QApplication([])
    _reset_settings_store()
    window = _window(monkeypatch)
    try:
        window._settings.setValue("apiKeys/gemini", FAKE_GEMINI)
        window._ai_dock.set_cloud_keys(FAKE_GEMINI, "", "")

        monkeypatch.setattr(
            main_window.ApiKeyDialog,
            "edit_keys",
            staticmethod(
                lambda parent, g="", q="", m="": (False, "typed-but-discarded", "x", "y")
            ),
        )
        window._show_api_key_dialog()

        assert window._settings.value("apiKeys/gemini") == FAKE_GEMINI
        assert window._ai_dock._api_key_for(PROVIDER_GEMINI) == FAKE_GEMINI
    finally:
        window.deleteLater()
        app.processEvents()


def test_missing_key_reports_the_plain_error_and_points_at_options(monkeypatch):
    """No saved key -> the plain error, naming the menu, leaking nothing.

    Retargeted from Gemini to Groq by Part B: Groq is now the DEFAULT provider,
    so "no key" is the error a user will actually meet first, and it is the one
    this test must keep honest. The message is unchanged in shape.
    """
    app = QApplication.instance() or QApplication([])
    _reset_settings_store()
    dock = _dock(monkeypatch)
    try:
        assert dock.selected_provider == PROVIDER_GROQ, "Groq is the default"
        dock._prompt_input.setText("any problems with the circuit?")
        dock._on_send_clicked()

        assert dock._worker is None, "must not start a worker without a key"
        text = dock._chat_view.toPlainText()
        assert "No Groq API key saved" in text
        assert "Edit API Keys" in text, "the error must point at the API key menu"
        assert FAKE_GEMINI not in text
        assert FAKE_GROQ not in text
    finally:
        dock.deleteLater()
        app.processEvents()

