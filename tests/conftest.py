r"""Whole-suite safety rails for the AI settings and the "no network" claim.

Two things the review found and this file makes structural rather than
per-test:

1. **No test may read or write the owner's real saved API key.** The key lives
   in QSettings, which on Windows is the registry at
   `HKCU\Software\GridOrch\PowerCopilot\apiKeys\groq`. Before this, building an
   `EditorWindow` in a test opened the real store: 1066 real accesses in one
   run, and on a machine where only the OLD settings name was populated, the
   legacy-key migration would have written the owner's key during `pytest`.
   The autouse fixture below points `app.ai_settings.QSettings` at an in-memory
   store for every test in the suite, so that cannot happen again.

2. **The "zero network calls while idle" test must be able to fail.** It used
   to stub six attributes on `ai_dock`, which a call from any other module would
   sail past. `network_is_blocked` blocks the whole program instead.
"""
from __future__ import annotations

import socket
import sys
import urllib.request
from http.client import HTTPConnection, HTTPSConnection
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


# ---------------------------------------------------------------------------
# 1. The settings store is a throwaway, for EVERY test.
# ---------------------------------------------------------------------------

class MemorySettings:
    """A QSettings stand-in that lives in this process and goes nowhere.

    Class-level on purpose: the behaviour under test is "a key saved now is
    still there next launch", which needs the store to outlive one object.
    """

    store: dict = {}
    opened: list[str] = []

    def __init__(self, *args, **kwargs):
        self._data = MemorySettings.store
        MemorySettings.opened.append(
            "/".join(str(a) for a in args[:2]) if args else "(no args)")

    def value(self, key, default=None):
        return self._data.get(key, default)

    def setValue(self, key, value):
        self._data[key] = value

    def sync(self):
        pass


class ExplodingSettings:
    """Stands in for the REAL store, so touching it fails the test loudly."""

    def __init__(self, *args, **kwargs):
        raise AssertionError(
            f"a test opened the REAL QSettings store {args!r}. The autouse "
            f"fixture in tests/conftest.py should have replaced it."
        )


@pytest.fixture
def real_store_stand_in(monkeypatch):
    """Make any attempt to open the real store raise, and return the class.

    Used by a test to prove the rail would notice if it were removed, rather
    than letting the program quietly go back to reading the owner's key.
    """
    import app.ai_settings as ai_settings

    monkeypatch.setattr(ai_settings, "QSettings", ExplodingSettings)
    return ExplodingSettings


@pytest.fixture
def memory_settings():
    """The in-memory settings class the session rail installed.

    Exposed as a fixture rather than imported, because `tests/designer/` has its
    own conftest and a bare `from conftest import ...` resolves to whichever one
    pytest picked.
    """
    return MemorySettings


@pytest.fixture(autouse=True, scope="session")
def _settings_store_is_throwaway():
    """Point every QSettings the app makes at an in-memory store.

    Autouse and SESSION-scoped, and the scope matters. A function-scoped
    autouse fixture does not run before a module-scoped one, and
    `tests/test_open_dss.py:bus13` is module-scoped and builds a window - so a
    function-scoped rail left the real store open six times per run. Monkeypatch
    is function-scoped and cannot do this, hence the manual save/restore.

    The real QSettings class is simply never reachable from here on: both places
    that build one - `app/ai_settings.py` (the new editor) and
    `app/main_window.py` (the retired viewer, at :146) - are replaced.

    Undo by hand at the end of the session, because leaving a stub behind would
    be exactly the kind of "temporary" copy `AGENTS.md` rule 4 forbids.
    """
    import app.ai_settings as ai_settings

    MemorySettings.store = {}
    MemorySettings.opened = []

    saved_settings = ai_settings.QSettings
    saved_main = getattr(sys.modules.get("app.main_window"), "QSettings", None)
    ai_settings.QSettings = MemorySettings
    main_window = sys.modules.get("app.main_window")
    if main_window is not None:
        main_window.QSettings = MemorySettings
    try:
        yield
    finally:
        ai_settings.QSettings = saved_settings
        if main_window is not None and saved_main is not None:
            main_window.QSettings = saved_main


# ---------------------------------------------------------------------------
# 2. A program-wide network block.
# ---------------------------------------------------------------------------

class NetworkBlocked(AssertionError):
    """A test tried to reach the network. Always a failure, never a timeout."""


def network_is_blocked(monkeypatch) -> list[str]:
    """Make ANY outbound connection a hard, obvious failure. Returns the log.

    Program-wide on purpose: the previous version stubbed six attributes on one
    module, so a call from anywhere else - a new module, `httpx` used directly -
    would have gone unnoticed. These are the seams Python actually offers.
    """
    attempts: list[str] = []

    def _block(what):
        def _raise(*args, **kwargs):
            attempts.append(f"{what}{args[:2]}")
            raise NetworkBlocked(
                f"the program tried to reach the network via {what}: {args[:2]}"
            )
        return _raise

    monkeypatch.setattr(socket.socket, "connect", _block("socket.connect"))
    monkeypatch.setattr(socket.socket, "connect_ex", _block("socket.connect_ex"))
    monkeypatch.setattr(socket, "create_connection", _block("create_connection"))
    monkeypatch.setattr(socket, "getaddrinfo", _block("getaddrinfo"))
    monkeypatch.setattr(socket, "gethostbyname", _block("gethostbyname"))
    monkeypatch.setattr(HTTPConnection, "connect", _block("http.client.connect"))
    monkeypatch.setattr(HTTPSConnection, "connect", _block("https.client.connect"))
    monkeypatch.setattr(urllib.request, "urlopen", _block("urllib.request.urlopen"))

    for name in ("httpx", "requests"):
        try:
            module = __import__(name)
        except ImportError:
            continue
        for attribute in ("post", "get", "request", "Client", "Session"):
            if hasattr(module, attribute):
                monkeypatch.setattr(
                    module, attribute, _block(f"{name}.{attribute}"),
                    raising=False)
    return attempts


@pytest.fixture
def blocked_network(monkeypatch) -> "NetworkBlock":
    """The program-wide network block, as a fixture.

    A fixture rather than an import because `tests/designer/` has its own
    conftest, so `from conftest import ...` resolves to whichever one pytest
    picked and fails on half the suite. It carries both the log and the
    exception type, so a test needs no import at all.
    """
    attempts = network_is_blocked(monkeypatch)
    return NetworkBlock(attempts, NetworkBlocked)


class NetworkBlock:
    """What `blocked_network` hands back: the log, and the error it raises."""

    def __init__(self, attempts: list[str], error: type[BaseException]):
        self.attempts = attempts
        self.error = error

    def __bool__(self) -> bool:
        return bool(self.attempts)

    def __iter__(self):
        return iter(self.attempts)