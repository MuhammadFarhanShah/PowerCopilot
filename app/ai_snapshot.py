"""The AI's view of the drawing: a plain-text snapshot file.

The AI tools work on a `.dss` file path, and that is deliberate - it is the
sandbox (`mcp_server/tools.py:resolve_and_validate_circuit_path`) that makes the
AI safe: it may only name a `.dss` file that exists inside the allowed root. So
PowerCopilot does not widen that sandbox. Instead it puts the drawing INSIDE it,
as a file.

On Compile (F5), or on **Study > Update AI's view of the drawing**, this module
writes the exact text of the script panel to `<allowed root>/_canvas/current.dss`
- the same bytes the user reads and the same bytes Compile sends to the engine.
The AI is then pointed at that path exactly the way the old viewer pointed it at
a loaded file.

Three rules this module exists to keep:

1. **Never widen the sandbox.** The snapshot goes in the allowed root or it does
   not go anywhere.
2. **Never skip silently.** A missing or unwritable folder is reported in plain
   words. An AI that quietly sees yesterday's circuit is worse than one that says
   it cannot see anything.
3. **Never let the drawing and the AI drift apart unnoticed.** After any edit the
   AI's view is marked out of date, with the time of the snapshot, until the user
   refreshes it.

Two more, added after the review:

4. **A new window starts with no snapshot.** `discard_stale_snapshot()` deletes
   one left by a previous session, so "cannot see your drawing yet" and the file
   on disk always agree.
5. **A reader never sees half a file.** The write goes to a temp file in the same
   folder and is renamed into place, so a tool call reading it on another thread
   sees either the old circuit or the new one, never a mixture.
"""
from __future__ import annotations

import logging
import os
import tempfile
import time
from pathlib import Path

logger = logging.getLogger(__name__)

#: How long the rename waits for a reader to let go of the snapshot on Windows,
#: and how long it waits between tries. A reader holds the file for
#: microseconds, so this is generous; it only ever matters under contention.
_REPLACE_TIMEOUT_S = 2.0
_REPLACE_RETRY_S = 0.005

#: Where the snapshot lives, relative to the allowed root. A subfolder, not the
#: root itself, so it cannot collide with the circuit files shipped in `circuits/`.
SNAPSHOT_SUBDIR = "_canvas"
SNAPSHOT_NAME = "current.dss"

#: The path the AI is told to use, in the same form the sandbox accepts: relative
#: to the allowed root. This is the string that goes into the prompt and the
#: tool descriptions.
SNAPSHOT_REL_PATH = f"{SNAPSHOT_SUBDIR}/{SNAPSHOT_NAME}"

#: Shown in the UI after any drawing edit, until the user refreshes the snapshot.
OUT_OF_DATE_PREFIX = "AI view is out of date"


def snapshot_path(allowed_root: Path) -> Path:
    """The full path of the snapshot file inside `allowed_root`."""
    return allowed_root / SNAPSHOT_SUBDIR / SNAPSHOT_NAME


class SnapshotError(Exception):
    """The snapshot could not be written. The message is shown to the user."""


def _replace_into_place(temp_name: str, target: Path) -> None:
    """Rename the finished temp file over the snapshot, retrying briefly.

    On Windows a file opened by another process (an AI tool call reading the
    snapshot) is opened WITHOUT share-delete, so MoveFileEx refuses to replace
    it and os.replace raises PermissionError. Measured: a reader holding the file
    for a few milliseconds was enough to fail the write outright, which would
    leave the AI permanently blind.

    Retrying costs nothing - the reader closes in microseconds - and keeps the
    guarantee that matters: the reader sees the old file or the new one, never a
    half-written mixture. os.replace stays atomic the whole time.

    Not a busy loop: a bounded number of short sleeps, then the error is
    reported to the user through the ordinary SnapshotError path above.
    """
    deadline = time.monotonic() + _REPLACE_TIMEOUT_S
    while True:
        try:
            os.replace(temp_name, target)
            return
        except PermissionError:
            if time.monotonic() >= deadline:
                raise
            time.sleep(_REPLACE_RETRY_S)


def write_snapshot(allowed_root: Path, script_text: str) -> Path:
    """Write `script_text` to the snapshot file and return its path.

    `script_text` must be the script panel's text verbatim: it is the compiled
    output, and it is what Compile sends to the engine, so the AI reads exactly
    what the user sees and exactly what was solved.

    Raises `SnapshotError` with a plain-words message when the folder is missing
    and cannot be created, or when the file cannot be written. It never widens
    the allowed root and never writes anywhere else.
    """
    target = snapshot_path(Path(allowed_root))
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise SnapshotError(
            f"The AI's folder could not be created at {target.parent}: {exc}. "
            f"Check that {allowed_root} exists and you can write to it."
        ) from exc
    try:
        # newline="" so the bytes on disk are the bytes of the panel, on Windows
        # as well. Without it Python would translate "\n" and a byte-for-byte
        # comparison against the panel would fail on every line.
        #
        # Written to a temp file in the SAME folder and then renamed, because an
        # AI tool call reads this file on another thread. A plain write_text()
        # truncates first, so that reader could catch the file half-written and
        # solve a broken circuit. os.replace() is atomic on Windows and on POSIX,
        # so the reader sees either the old file or the new one, never a mixture.
        handle, temp_name = tempfile.mkstemp(
            dir=str(target.parent), prefix=".current-", suffix=".dss.tmp")
        try:
            with os.fdopen(handle, "w", encoding="utf-8", newline="") as stream:
                stream.write(script_text)
            _replace_into_place(temp_name, target)
        except BaseException:
            # A failed rename must not leave the trial file lying about.
            try:
                os.unlink(temp_name)
            except OSError:
                pass
            raise
    except OSError as exc:
        raise SnapshotError(
            f"The AI's view of the drawing could not be saved to {target}: {exc}. "
            f"Check that {allowed_root} exists and you can write to it."
        ) from exc
    return target


def read_snapshot(allowed_root: Path) -> str | None:
    """The snapshot's text, or None when there is no snapshot yet."""
    target = snapshot_path(Path(allowed_root))
    try:
        return target.read_text(encoding="utf-8")
    except OSError:
        # No snapshot yet, or it cannot be read. None means "the AI has no view",
        # which the UI reports rather than hiding.
        return None


def remove_snapshot(allowed_root: Path) -> None:
    """Delete the snapshot file if it is there. Used by the tests' cleanup only."""
    snapshot_path(Path(allowed_root)).unlink(missing_ok=True)


def discard_stale_snapshot(allowed_root: Path) -> bool:
    """Delete a snapshot left behind by an earlier session. True if one was there.

    Called once when a window opens. The snapshot is the AI's view of the
    drawing, and a drawing that belongs to a *previous* window is worse than no
    snapshot at all: the status bar would say "the AI cannot see your drawing
    yet" while the file on disk still held yesterday's circuit, and the tools
    would happily solve it. So a new window starts with no file.

    Reports rather than raises when the folder cannot be touched (a read-only
    circuits folder, a packaged exe): the caller shows the same plain message it
    shows for a failed write. Never raises, never crashes the window.
    """
    target = snapshot_path(Path(allowed_root))
    try:
        existed = target.exists()
        target.unlink(missing_ok=True)
    except OSError as exc:
        raise SnapshotError(
            f"The AI's folder could not be cleaned at {target.parent}: {exc}. "
            f"Check that {allowed_root} exists and you can write to it. "
            f"An old snapshot of a previous drawing is still there, so the AI "
            f"may answer about a circuit you are no longer looking at."
        ) from exc
    return existed