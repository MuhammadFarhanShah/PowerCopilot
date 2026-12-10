"""Editor-window preferences: view and layout settings, not circuit data.

One small key/value store for the things that belong to the window rather than to
the drawing - the wheel zoom speed (PHASE 1a), and later the theme, the layout mode
and the panel layout (PHASES 2 and 3). It deliberately reads and writes through
`app.ai_settings.QSettings` instead of importing `QSettings` itself: the test suite
replaces that one name with an in-memory store
(`tests/conftest.py::_settings_store_is_throwaway`), so routing every window
preference through it keeps `pytest` from ever touching the owner's real registry
key.
"""
from __future__ import annotations

from app import ai_settings

#: The wheel zoom speed ("Slow" / "Normal" / "Fast"). See `app.editor_window`.
ZOOM_SPEED_KEY = "view/zoomSpeed"

#: How a drawing is laid out: `core.designer.autolayout.TOP_DOWN` or
#: `LEFT_TO_RIGHT`, and whether a file's own coordinates are honoured (PHASE 2a).
LAYOUT_KEY = "view/layoutMode"


def _store() -> ai_settings.QSettings:
    return ai_settings.QSettings(ai_settings.ORG_NAME, ai_settings.APP_NAME)


def read(key: str, default=None):
    """The saved value for `key`, or `default` when there is none."""
    return _store().value(key, default)


def write(key: str, value) -> None:
    """Remember `value` under `key`."""
    store = _store()
    store.setValue(key, value)
    store.sync()
