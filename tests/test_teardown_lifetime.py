"""Phase 1a - the teardown defect, and its explicit fix.

The defect these tests pin is `docs/investigations/qt_crash_triage.md` §4: at
window teardown `undo_stack.indexChanged` reached
`_on_undo_index_changed -> refresh_script -> scene.to_circuit()` after the
`CircuitScene`'s C++ object was gone, and about a quarter of scripted sessions
ended with `RuntimeError: libshiboken: Internal C++ object (CircuitScene)
already deleted`.

The tests drive the REAL `EditorWindow` with a real non-empty undo stack and
real signals - never a detached stand-in - and capture exceptions through
`sys.excepthook`, `sys.unraisablehook` and `threading.excepthook`, which is how
Python reports an exception that escapes a Qt slot.
"""
from __future__ import annotations

import ast
import inspect
import os
import sys
import threading
from pathlib import Path

import pytest

pytest.importorskip("PySide6")

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPointF  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from app.editor_window import EditorWindow  # noqa: E402

REPO = Path(__file__).resolve().parent.parent

#: How many open/close cycles the loop test runs. The pre-registered defect rate
#: was ~25% of scripted sessions, so a handful of cycles would pass by luck; 30
#: makes a recurrence of the same failure very unlikely and still finishes fast.
TEARDOWN_CYCLES = 30


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def _place(window: EditorWindow, kind: str, x: float, y: float):
    window._arm_tool(kind)
    return window._place_armed_symbol(QPointF(x, y))


def _populated_window(app) -> EditorWindow:
    """A window with a NON-EMPTY undo stack, as the failing sessions had."""
    window = EditorWindow()
    window.show()
    app.processEvents()
    source = _place(window, "vsource", -220, 0)
    bus = _place(window, "busbar", 0, 0)
    _place(window, "load", 160, 95)
    assert window.undo_stack.count() == 3, (
        f"the stack under test must not be empty: {window.undo_stack.count()}")
    assert source is not None and bus is not None
    window.refresh_script()
    return window
# --- the defect itself ------------------------------------------------------


def test_teardown_captures_nothing_over_thirty_cycles(app, monkeypatch):
    """Close and destroy a real window 30 times; assert zero captured exceptions.

    A real window, a real stack with three commands on it, real Qt signals, and
    every way Python can report an exception that escaped a slot captured and
    asserted on. This is the acceptance test the triage's E4 asked for.
    """
    captured: list[str] = []

    def _excepthook(exc_type, exc, tb):
        captured.append(f"excepthook: {exc_type.__name__}: {exc}")

    def _unraisablehook(unraisable):
        captured.append(
            f"unraisablehook: {unraisable.exc_type.__name__}: {unraisable.exc_value}")

    def _threading_hook(args):
        captured.append(f"threading.excepthook: {args.exc_type.__name__}: {args.exc_value}")

    monkeypatch.setattr(sys, "excepthook", _excepthook)
    monkeypatch.setattr(sys, "unraisablehook", _unraisablehook)
    monkeypatch.setattr(threading, "excepthook", _threading_hook)

    for cycle in range(TEARDOWN_CYCLES):
        window = _populated_window(app)
        window.close()
        window.deleteLater()
        app.processEvents()
        # Anything queued lands here rather than at the next construction.
        app.processEvents()
        if captured:
            pytest.fail(f"cycle {cycle} captured {len(captured)} exception(s): "
                        f"{captured[:3]}")
    assert captured == [], f"teardown raised: {captured[:5]}"


def test_close_event_leaves_no_slot_from_the_stack_to_the_window(app):
    """After closeEvent the undo stack has no receiver left on this window.

    Checked by behaviour rather than by counting receivers: PySide6 reports
    `receivers("indexChanged()") == 0` even for a live Python connection, so it
    cannot see this at all. The proof that the CONNECTION is gone - rather than
    merely muted by the `_closing` flag - is that a signal delivered after close
    does nothing even with the flag put back.
    """
    window = _populated_window(app)
    window.close()
    assert window._closing is True
    # And the stack is empty, so the clear at teardown cannot trigger a refresh.
    assert window.undo_stack.count() == 0

    calls: list[int] = []
    original = window.refresh_script
    window.refresh_script = lambda: calls.append(1)
    window._closing = False          # the flag must NOT be what stops this
    try:
        window.undo_stack.indexChanged.emit(0)
    finally:
        window.refresh_script = original
        window._closing = True
    assert calls == [], "the connection itself must be severed, not just muted"
    window.deleteLater()
    app.processEvents()
# --- the narrow guard, and what it is not -----------------------------------


def test_the_flag_guard_refuses_a_late_signal_but_refresh_script_stays_unguarded():
    """No teardown-defence may be hidden inside these two methods.

    `refresh_script` is allowed its long-standing `except Exception` around
    `compile_circuit` - that one predates this step and puts the compiler's
    complaint IN the panel, which is the opposite of hiding anything. What it may
    not have is a guard aimed at a deleted object: a `RuntimeError` swallow or an
    `isValid()` check. Those would hide this defect class rather than fix it, and
    the only way to keep that honest is to fail if someone adds one.
    """
    refresh = inspect.getsource(EditorWindow.refresh_script)
    assert "isValid" not in refresh, "refresh_script must not check for a dead object"
    assert "RuntimeError" not in refresh, (
        "refresh_script must not swallow the shiboken teardown error")
    index_changed = inspect.getsource(EditorWindow._on_undo_index_changed)
    assert "except" not in index_changed
    assert "RuntimeError" not in index_changed
    # The single narrow guard, and it is in the named slot only.
    assert "self._closing" in inspect.getsource(EditorWindow._on_undo_stack_index_changed)


def test_a_late_signal_is_refused_because_the_window_is_closing(app):
    """The flag is read, not decorative: with `_closing` set, the slot does nothing."""
    window = _populated_window(app)
    calls: list[int] = []
    original = window.refresh_script
    window.refresh_script = lambda: calls.append(window.undo_stack.count())
    window._closing = True
    try:
        window.undo_stack.indexChanged.emit(0)
    finally:
        window.refresh_script = original
    assert calls == [], "a signal after teardown must not reach the scene"
    window.deleteLater()
    app.processEvents()


def test_the_ast_guard_finds_every_new_editor_window_method():
    """The AST duplicate-definition guard scans `app/`; prove it sees ours.

    `tests/test_architecture_guard.py` walks every class in every `app/*.py` for
    a name defined twice. That test would pass vacuously if the parser stopped
    seeing this file, so this reuses its parse and asserts on the names.

    Both classes the window's view work lives in are listed, including the methods
    Phase 1 added: a new method that silently duplicated an old one is the whole
    failure this guard exists for, so the guard has to keep seeing the new names.
    """
    tree = ast.parse((REPO / "app" / "editor_window.py").read_text(encoding="utf-8"))
    classes = {node.name: node for node in tree.body if isinstance(node, ast.ClassDef)}
    for class_name, required in (
        ("EditorWindow", {"closeEvent", "_on_undo_stack_index_changed", "_fit",
                          "before_turn", "_turn_context_sentence"}),
        ("EditorView", {"pan_by", "center_on", "hold_point", "_zoom_to",
                        "_content_visible_enough", "resizeEvent"}),
    ):
        editor = classes[class_name]
        names = [child.name for child in editor.body if isinstance(child, ast.FunctionDef)]
        assert set(names).issuperset(required), (
            f"{class_name} lost a method the duplicate guard must see")
        assert len(names) == len(set(names)), "a duplicate method would slip through"


def test_the_stack_connection_is_by_name_not_a_lambda():
    """A lambda cannot be disconnected by name; a slot can.

    This is the change that makes the test above possible at all, checked
    structurally because the failure it prevents is invisible at runtime:
    `QObject.disconnect` raises `TypeError` on a lambda nobody else holds.
    """
    source = inspect.getsource(EditorWindow.__init__)
    assert "indexChanged.connect(self._on_undo_stack_index_changed)" in source
    assert "indexChanged.connect(lambda" not in source
    assert hasattr(EditorWindow, "_on_undo_stack_index_changed")