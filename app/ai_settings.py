"""Shared application settings: the provider switch and the cloud API keys.

**One place holds both.** The owner's decision for PowerCopilot is that Groq is
the provider that must work, Ollama stays in the code but is switched off, and
Gemini is hidden. That switch lives here and nowhere else, so no second list of
providers can drift from this one.

The old viewer kept its keys in `QSettings("GridOrch", "CircuitViewer")`. The new
editor is PowerCopilot, so it reads and writes
`QSettings("GridOrch", "PowerCopilot")` - and because a key the owner already
typed must not disappear when they move to the new program, a key found under the
OLD name is copied across once. That copy is logged by name only; the key value is
never logged, printed, or put in an exception message.

`app/main_window.py` (the old viewer, retired in step 14) imports these same
functions, so there is one implementation of "where a key lives" rather than two.
"""
from __future__ import annotations

import logging

from PySide6.QtCore import QSettings

logger = logging.getLogger(__name__)

#: Settings identity for PowerCopilot. Matches the crash folder main.py already
#: writes to (`%LOCALAPPDATA%\GridOrch\PowerCopilot`), so one name identifies the
#: program everywhere.
ORG_NAME = "GridOrch"
APP_NAME = "PowerCopilot"

#: The old viewer's settings identity. Read once as a fallback so a key the owner
#: already saved is not lost, then written into the new name.
LEGACY_APP_NAME = "CircuitViewer"

# --- the provider switch ------------------------------------------------------
# Groq is the provider that must work, so it is the default and the only one
# switched on. Ollama's code stays and is OFF: picking it says so plainly instead
# of failing silently. Mistral is added as a cloud fallback below Groq; Gemini
# is hidden for now and its code stays untouched.
PROVIDER_GROQ = "Groq"
PROVIDER_OLLAMA = "Ollama"
PROVIDER_GEMINI = "Gemini"
PROVIDER_MISTRAL = "Mistral"

#: What the dock offers, in the order it offers them.
PROVIDERS = (PROVIDER_GROQ, PROVIDER_MISTRAL, PROVIDER_OLLAMA)

#: The provider chosen when the user has not chosen one.
DEFAULT_PROVIDER = PROVIDER_GROQ

#: Not switched on yet. The text is shown in the UI exactly as written, so it
#: reads as a plain statement of fact rather than an error.
PROVIDER_NOT_ENABLED_TEXT = {
    PROVIDER_OLLAMA: (
        "Ollama is not enabled yet. PowerCopilot uses Groq. "
        "The Ollama code is still here and will be turned on later."
    ),
}

#: Providers the user cannot pick at the moment, with the reason. Gemini is
#: simply not offered; Ollama IS offered (so the choice is visible) and explains
#: itself when chosen. Mistral is offered (cloud fallback, enabled once a key is
#: saved).
HIDDEN_PROVIDERS = (PROVIDER_GEMINI,)

# --- key storage --------------------------------------------------------------
KEY_GEMINI = "apiKeys/gemini"
KEY_GROQ = "apiKeys/groq"
KEY_MISTRAL = "apiKeys/mistral"

#: Which settings key belongs to which provider.
PROVIDER_KEY_NAMES = {
    PROVIDER_GEMINI: KEY_GEMINI,
    PROVIDER_GROQ: KEY_GROQ,
    PROVIDER_MISTRAL: KEY_MISTRAL,
}


def _clean(value: object) -> str:
    return str(value or "").strip()


def load_cloud_keys(settings: QSettings | None = None) -> tuple[str, str, str]:
    """Return the saved (gemini, groq, mistral) keys, reading the legacy store as a fallback.

    Uses the plain value()/default form and coerces to str rather than
    QSettings' `type=` keyword, so this also works against the lightweight
    QSettings stand-in the GUI tests inject.

    A key found only under the old `CircuitViewer` name is written into the new
    `PowerCopilot` name so this is a one-time migration rather than a fallback
    re-read on every launch. The log line names the provider, never the value.
    """
    store = settings if settings is not None else QSettings(ORG_NAME, APP_NAME)
    legacy = QSettings(ORG_NAME, LEGACY_APP_NAME)

    keys: dict[str, str] = {}
    for provider, key_name in PROVIDER_KEY_NAMES.items():
        value = _clean(store.value(key_name, ""))
        if not value:
            old = _clean(legacy.value(key_name, ""))
            if old:
                store.setValue(key_name, old)
                # Names the provider and the settings it came from. The value is
                # never interpolated here, and never could be.
                logger.info(
                    "Copied the saved %s API key from the old %s settings to %s.",
                    provider, LEGACY_APP_NAME, APP_NAME,
                )
                value = old
        keys[provider] = value
    return keys[PROVIDER_GEMINI], keys[PROVIDER_GROQ], keys[PROVIDER_MISTRAL]


def save_cloud_keys(
    gemini_key: str, groq_key: str, mistral_key: str, settings: QSettings | None = None
) -> None:
    """Persist all three keys.

    Callers pass the returned values on only when the user accepted the dialog,
    so Cancel really discards. No logging: the values must not reach stdout or a
    log file.
    """
    store = settings if settings is not None else QSettings(ORG_NAME, APP_NAME)
    store.setValue(KEY_GEMINI, gemini_key)
    store.setValue(KEY_GROQ, groq_key)
    store.setValue(KEY_MISTRAL, mistral_key)


def groq_api_key(settings: QSettings | None = None) -> str:
    """The saved Groq key, or "" if none is saved.

    The one place a non-GUI caller (the live Groq check) reads the key, so the
    check reads it from exactly where the app does.
    """
    return load_cloud_keys(settings)[1]


def mistral_api_key(settings: QSettings | None = None) -> str:
    """The saved Mistral key, or "" if none is saved.

    Read by the shared OpenAI-compatible client for Mistral calls.
    """
    return load_cloud_keys(settings)[2]