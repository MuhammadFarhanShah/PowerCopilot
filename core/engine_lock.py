"""The one process-wide lock around the OpenDSS engine.

OpenDSS is a process-wide singleton: one circuit at a time, and its C library is
not thread-safe.  Two doors reach it - `CircuitSession` (which calls `dss.*`
directly on the calling thread) and `core/designer/engine.py` (which pins every
native call to one worker thread).  Before this module each door had its own
lock, and the two locks did not know about each other, so an AI tool call and a
`File > Open` could both be inside the C library at the same moment.

This file is the ONE lock both doors take.  It deliberately imports nothing: not
`core.session`, not `core.designer`, not OpenDSS.  It is the neutral ground the
two doors meet on, which is what keeps `core/session.py` free of any dependency
on the designer package.

**Why re-entrant.** `CircuitSession` takes the lock in 31 places, and several of
them call a method that takes it again (e.g. `load_and_solve` -> `solve`).  It was
an `RLock` for that reason and stays one, so this is an adaptation rather than a
behaviour change.  `dss_guard()` in the designer engine holds it across a
`yield`, which also requires re-entrancy.

**What the lock actually guarantees - no more than this.** Two things:

1. Only one thread at a time is inside the OpenDSS C library, whichever door it
   came in by: `CircuitSession`, the designer worker, or a whole AI tool call.
2. One AI tool call is **atomic**. `execute_session_tool` holds the lock around
   the dispatch, so a tool that takes the lock many times internally cannot have
   a different circuit compiled underneath it between two of its own steps.

It does **not** make a long job cheap, and it does **not** keep the GUI
responsive while one runs: a big AI job on a big circuit holds the lock for its
whole duration and the GUI waits. That is the deliberate price of (2) - a wrong
answer is worse than a wait - and it is a trade-off to revisit if it is felt.

**Who takes it, and when.** A caller takes it around native work it performs
*itself*.  A caller that WAITS for the designer worker (`on_engine_thread`, and so
`import_dss_files` and therefore `File > Open`) must take it **inside** the
function body, on the worker thread, never around the wait - holding it across the
wait would deadlock a single-worker executor against the thread that must feed it.
`core/designer/engine.py:timed` is the one place that does this, and
`on_engine_thread` now REFUSES such a call rather than waiting out the 300-second
timeout.
"""
from __future__ import annotations

import threading
from contextlib import contextmanager
from collections.abc import Iterator

#: The single engine lock. Re-entrant, so the same thread may take it twice.
ENGINE_LOCK = threading.RLock()


@contextmanager
def engine_lock() -> Iterator[None]:
    """Hold the one engine lock for the duration of the block.

    Thin wrapper over `ENGINE_LOCK` so callers read the same way everywhere and
    so there is exactly one thing named "the engine lock" to find. Used by
    production in `core/designer/engine.py` and by the AI tool dispatcher
    `tools/ollama_utils.execute_session_tool`, which holds it around a WHOLE tool
    call so one call cannot see two circuits.
    """
    with ENGINE_LOCK:
        yield


def engine_lock_is_held() -> bool:
    """True when the CALLING thread already holds the engine lock.

    This is what makes the "do not wait for the worker while holding the lock"
    guard in `core/designer/engine.py` correct: it must report the CALLER's state
    and nobody else's, or the guard would fire on the worker thread (which
    legitimately holds the lock inside `timed`) instead of on the buggy caller.

    `RLock._is_owned()` is per-owner - that is the whole point of an RLock over a
    Lock - so this answers for the current thread only. The test
    `tests/test_engine_lock.py::test_lock_is_held_is_per_thread` pins that, so
    the property cannot be assumed.
    """
    return ENGINE_LOCK._is_owned()  # type: ignore[attr-defined]