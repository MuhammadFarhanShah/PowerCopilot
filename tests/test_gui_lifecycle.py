"""Offscreen lifecycle test pinning the Stage 3 shutdown invariant.

unload_model() must fire exactly once when MainWindow.closeEvent runs (the only
app-shutdown hook in the codebase) and zero times when only the AI dock is
closed/hidden - hiding the dock mid-session must not throw away the warm model.
See docs/investigations/2026-09-26_ollama_hardware_settings.md (Stage 3).

Also pins the 5d follow-up: close-time unload must use the model currently
selected in the dock's combobox (AIDock.selected_model), falling back to
DEFAULT_MODEL only when nothing was ever selected.

README.md, .vscode/{launch,tasks}.json and build_exe.bat previously referenced a
tests/data/ directory and a tests/test_gui_offscreen.py suite that exist neither
in the working tree nor anywhere in this branch's git history; those references
now point at the real circuits/13Bus/ paths and this test.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

# Same headless idiom as main.py and tools/render_check.py, so plain `pytest`
# can construct the GUI without a display.
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

import app.ai_dock as ai_dock  # noqa: E402
import app.main_window as main_window  # noqa: E402
from app.main_window import MainWindow  # noqa: E402
from tools.ollama_utils import DEFAULT_MODEL  # noqa: E402


class _MemorySettings:
    """QSettings stand-in so the test never touches the user's real
    GridOrch/CircuitViewer settings (closeEvent writes windowSize/windowPos)."""

    def __init__(self, *args, **kwargs):
        self._data: dict = {}

    def setValue(self, key, value):
        self._data[key] = value

    def value(self, key, default=None):
        return self._data.get(key, default)


def test_unload_model_fires_once_on_window_close_and_not_on_dock_close(monkeypatch):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(main_window, "QSettings", _MemorySettings)
    # Deterministic combo content so the untouched default selection is known:
    # close must unload DEFAULT_MODEL when the user never changed the selector.
    monkeypatch.setattr(
        ai_dock, "list_ollama_models", lambda *a, **k: [DEFAULT_MODEL, "llama3.2:latest"]
    )

    unload_calls: list[tuple] = []
    monkeypatch.setattr(
        main_window, "unload_model", lambda *args, **kwargs: unload_calls.append((args, kwargs))
    )

    window = MainWindow()
    try:
        window.show()
        assert unload_calls == [], "startup must not unload the model"

        # Closing/hiding only the dock (AIDock.closeEvent path) is mid-session.
        window._ai_dock.close()
        assert not window._ai_dock.isVisible()
        assert unload_calls == [], "closing the AI dock must not unload the model"

        # The genuine shutdown path: exactly one unload, of the default model.
        window.close()
        assert len(unload_calls) == 1, (
            f"window close must call unload_model exactly once, got {len(unload_calls)}"
        )
        assert unload_calls[0][0] == (DEFAULT_MODEL,), (
            f"with no selection change, close must unload DEFAULT_MODEL, got {unload_calls[0][0]!r}"
        )
    finally:
        window.deleteLater()
        app.processEvents()


def test_unload_model_uses_selected_model_on_window_close(monkeypatch):
    """5d follow-up: close-time unload must release the SELECTED model.

    Unloading a hardcoded DEFAULT_MODEL when the user chose a different model
    would leave the actually-resident model in Ollama until its keep_alive
    lease expires, defeating Stage 3's unload-on-close.
    """
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(main_window, "QSettings", _MemorySettings)
    monkeypatch.setattr(
        ai_dock, "list_ollama_models", lambda *a, **k: ["llama3.2:latest", DEFAULT_MODEL]
    )

    unload_calls: list[tuple] = []
    monkeypatch.setattr(
        main_window, "unload_model", lambda *args, **kwargs: unload_calls.append((args, kwargs))
    )

    window = MainWindow()
    try:
        window.show()
        window._ai_dock._populate_model_combo()
        # Part B: the dock no longer probes /api/tags in its constructor, so the
        # combo starts with DEFAULT_MODEL only and the model under test has to be
        # fetched first. The send preflight does exactly this before an Ollama turn.
        window._ai_dock._model_combo.setCurrentText("llama3.2:latest")
        assert window._ai_dock.selected_model == "llama3.2:latest"

        window.close()
        assert len(unload_calls) == 1, (
            f"window close must call unload_model exactly once, got {len(unload_calls)}"
        )
        assert unload_calls[0][0] == ("llama3.2:latest",), (
            f"close must unload the selected model, got {unload_calls[0][0]!r}"
        )
    finally:
        window.deleteLater()
        app.processEvents()
