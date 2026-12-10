#!/usr/bin/env python
"""Scripted GUI smoke session and driver loop - crash-triage tooling.

Investigation aid for docs/investigations/qt_crash_triage.md. Two modes in one file:

  python tools\\gui_smoke_loop.py --runs 40 --platform offscreen
      Driver: launches the child mode N times, records exit codes, and scans each
      run's faulthandler output for `Windows fatal exception` headers whose code is
      NOT 0xe0465043 (the benign first-chance OpenDSS exception). It also counts
      Python-level tracebacks, which do not crash the session (PySide6 passes them to
      sys.excepthook) but are reported because the teardown one it found is a real
      dangling-reference defect.

  python tools\\gui_smoke_loop.py --child        (internal: one scripted session)
      Child: builds the window exactly the way main.py does - it *imports* main and
      calls main.main(); no startup logic is duplicated - then drives a scripted
      session through QTimer: show, place source/line/load the way the tests do,
      wire them, real QMouseEvents through the view's viewport (move/press/release,
      wheel, middle-button pan), arm/disarm palette tiles, Compile+Solve,
      undo/redo, Clear Canvas, undo, quit.

faulthandler is enabled on a PER-RUN file before any project module is imported,
and main._install_crash_handler's own faulthandler.enable is redirected to that
same per-run file, so harness runs do not contaminate the real
%LOCALAPPDATA%\\GridOrch\\PowerCopilot\\crash.log (which is evidence and is never
written by this tool). main.py's per-session crash file is redirected too, via the
POWERCOPILOT_CRASH_DIR override (main.CRASH_DIR_ENV), into this run's own
directory - see _run_one.

This is investigation tooling only: it changes no app/ behaviour and fixes nothing.
"""
from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
import time
import traceback
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]

#: The benign first-chance exception OpenDSS raises and handles itself.
FPC_CODE = 0xE0465043
_FATAL_RE = re.compile(r"Windows fatal exception: code (0x[0-9a-fA-F]+)")


# --------------------------------------------------------------------------
# Child: one scripted session
# --------------------------------------------------------------------------
def _child() -> int:
    fh_path = Path(os.environ["GUI_SMOKE_FH"])
    fh = fh_path.open("a", encoding="utf-8", buffering=1)

    # Enable faulthandler FIRST, on the per-run file, so a hard crash anywhere -
    # including inside the PySide6 import that main.py performs at module scope -
    # leaves its Python stack in this file instead of nowhere at all.
    import faulthandler

    faulthandler.enable(fh)
    _orig_enable = faulthandler.enable

    def _redirect_enable(file=None, **kwargs):  # noqa: ANN001 - mirrors faulthandler.enable
        # main._install_crash_handler calls faulthandler.enable(crash.log); redirect
        # that call to the per-run file. No main.py code is changed.
        return _orig_enable(fh)

    faulthandler.enable = _redirect_enable
    if str(REPO_ROOT) not in sys.path:
        sys.path.insert(0, str(REPO_ROOT))
    sys.argv = ["main.py"]  # a plain GUI launch: no args, so main() takes its GUI path
    try:
        import main as _main
    except BaseException:
        faulthandler.enable = _orig_enable
        traceback.print_exc(file=fh)
        fh.write("SMOKE FAIL import main\n")
        return 3
    faulthandler.enable = _orig_enable
    _orig_enable(fh)

    from PySide6.QtWidgets import QApplication

    # Replace main's excepthook (which writes to the real crash.log and pops a
    # modal QMessageBox that would hang the child) with one that records to the
    # per-run file and exits 3.
    def _hook(exc_type, exc, tb):  # noqa: ANN001
        traceback.print_exception(exc_type, exc, tb, file=fh)
        fh.write("SMOKE FAIL unhandled exception\n")
        app = QApplication.instance()
        if app is not None:
            from PySide6.QtCore import QTimer

            QTimer.singleShot(0, lambda: app.exit(3))
        else:
            fh.flush()
            os._exit(3)

    sys.excepthook = _hook

    # Reuse main.main() entirely: it creates QApplication, logs the startup
    # milestones, loads the font, builds EditorWindow, shows it and runs the event
    # loop. We only substitute the window class so the scripted session can start
    # when the event loop begins.
    import app.editor_window as _ew

    # --- the AI provider, stubbed BEFORE the window is built ----------------
    # The AI dock is part of the editor now, so every scripted session constructs
    # it. Nothing here may reach the network: the loop is a crash-triage tool that
    # must be reproducible and offline. Each stub records the call and returns a
    # harmless value, so a regression that reintroduces a startup probe shows up
    # as a failed assert in _step_ai_tab rather than as a 4s stall or a hang.
    import app.ai_dock as _ai_dock

    _network_calls: list[str] = []

    def _offline(name):
        def _stub(*args, **kwargs):
            _network_calls.append(name)
            return [] if name == "list_ollama_models" else (True, "")
        return _stub

    for _name in ("list_ollama_models", "check_ollama", "launch_ollama",
                  "wait_for_ollama"):
        setattr(_ai_dock, _name, _offline(_name))

    # The snapshot goes to a per-run temporary root, so a scripted session never
    # writes into the repository's circuits folder. This is the same documented
    # override the tests use; the root sits beside this run's faulthandler file,
    # which the harness already creates per run.
    _canvas_root = fh_path.parent / "canvas"
    os.environ["CIRCUIT_ALLOWED_ROOT"] = str(_canvas_root)

    from PySide6.QtCore import QTimer

    _OrigWindow = _ew.EditorWindow

    def _factory(*args, **kwargs):
        window = _OrigWindow(*args, **kwargs)
        QTimer.singleShot(0, lambda: _drive(window, fh))
        return window

    _ew.EditorWindow = _factory
    rc = _main.main()
    fh.write(f"SMOKE EXIT main_rc={rc}\n")
    return rc


# --- session helpers -------------------------------------------------------
def _place(window, kind: str, x: float, y: float):
    """Place a symbol the way the tests do (tests/test_canvas_editing.py:55)."""
    from PySide6.QtCore import QPointF

    window._arm_tool(kind)
    return window._place_armed_symbol(QPointF(x, y))


def _connect(window, edge_type: str, a, a_term: str, b, b_term: str) -> None:
    """Wire two terminals the way tests/test_overlays.py:65 does."""
    window._arm_connection(True, edge_type)
    window._on_canvas_click(a.scenePos() + a.terminal(a_term))
    window._on_canvas_click(b.scenePos() + b.terminal(b_term))


def _set_param(item, key: str, value) -> None:
    item.params[key] = value


def _app_process() -> None:
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance()
    if app is not None:
        app.processEvents()


def _vp_pos(view, scene_pos):
    """Scene position -> viewport pixel, so events land where the user would click."""
    return view.viewport().mapFrom(view, view.mapFromScene(scene_pos))


def _send(view, etype, local_pos, button, buttons) -> None:
    """Deliver a real QMouseEvent to the view's viewport.

    Uses the constructor with an explicit global position (the one QTest uses):
    the legacy 5-argument constructor reaches the scene but the press is then
    NOT accepted by the item under it, so no mouse grab is established and
    nothing drags. Verified against the scene's own handlers.
    """
    from PySide6.QtCore import QPointF, QPoint, Qt
    from PySide6.QtGui import QMouseEvent
    from PySide6.QtWidgets import QApplication

    viewport = view.viewport()
    pos = QPointF(local_pos)
    global_pos = viewport.mapToGlobal(QPoint(int(pos.x()), int(pos.y())))
    event = QMouseEvent(etype, pos, QPointF(global_pos), button, buttons, Qt.NoModifier)
    QApplication.sendEvent(viewport, event)


def _move(view, scene_pos) -> None:
    """A hover move over a scene position, through the viewport."""
    from PySide6.QtCore import QEvent, Qt

    _send(view, QEvent.Type.MouseMove, _vp_pos(view, scene_pos),
          Qt.NoButton, Qt.NoButton)


def _click(view, scene_pos) -> None:
    """Press+release with no movement: the view treats it as a click."""
    from PySide6.QtCore import QEvent, Qt

    pos = _vp_pos(view, scene_pos)
    _send(view, QEvent.Type.MouseButtonPress, pos, Qt.LeftButton, Qt.LeftButton)
    _send(view, QEvent.Type.MouseButtonRelease, pos, Qt.LeftButton, Qt.NoButton)


# --- session steps ---------------------------------------------------------
def _step_show(window, fh) -> None:
    window.show()
    window.raise_()
    window.activateWindow()
    _app_process()


def _step_place(window, fh) -> None:
    source = _place(window, "vsource", -220, 0)
    source_bus = _place(window, "busbar", 0, 0)
    load_bus = _place(window, "busbar", 160, 0)
    load = _place(window, "load", 160, 95)
    assert all((source, source_bus, load_bus, load)), "placement returned None"
    window._smoke_items = (source, source_bus, load_bus, load)
    _app_process()


def _step_wire(window, fh) -> None:
    source, source_bus, load_bus, load = window._smoke_items
    # source --wire--> SourceBus --line--> LoadBus --wire--> load
    _connect(window, "wire", source_bus, "left", source, "phase")
    _connect(window, "line", source_bus, "right", load_bus, "left")
    _connect(window, "wire", load_bus, "tap", load, "top")
    assert len(window.scene.wires()) == 3, f"wires={len(window.scene.wires())}"
    _set_param(source, "basekv", 4.16)
    _set_param(source, "r1", 0.1)
    _set_param(source, "x1", 0.5)
    _set_param(load, "kw", 1000.0)
    _set_param(load, "kvar", 0.0)
    _set_param(load, "kv", 4.16)
    _set_param(load, "model", 1)
    _set_param(load, "pf", 1.0)
    for edge in window.scene.wires():
        if edge.edge_type == "line":
            edge.params.update(length=1.0, units="mi", r1=0.5, x1=0.8, r0=0.5, x0=0.8)
    window.refresh_script()
    _app_process()


def _step_hover_paint(window, fh) -> None:
    """Real mouse moves so the connection dots and the hover card paint."""
    from PySide6.QtCore import QPointF

    source, source_bus, load_bus, load = window._smoke_items
    view = window.view
    _move(view, source.scenePos())
    _app_process()
    assert window._hover.is_showing(), "hover card did not show over the source"
    _move(view, load_bus.scenePos())
    _app_process()
    _move(view, QPointF(0, -150))  # empty canvas: card must hide
    _app_process()
    assert not window._hover.is_showing(), "hover card did not hide over empty canvas"
    _move(view, source_bus.scenePos())
    _app_process()


def _step_drag(window, fh) -> None:
    """Press-drag-release on a symbol - the gesture the drag-trail fixes targeted."""
    from PySide6.QtCore import QEvent, QPoint, Qt

    load = window._smoke_items[3]
    view = window.view
    start = load.scenePos()
    pos = _vp_pos(view, start)
    _send(view, QEvent.Type.MouseButtonPress, pos, Qt.LeftButton, Qt.LeftButton)
    for step in range(1, 5):
        _send(view, QEvent.Type.MouseMove, pos + QPoint(8 * step, 8 * step),
              Qt.NoButton, Qt.LeftButton)
        _app_process()
    _send(view, QEvent.Type.MouseButtonRelease, pos + QPoint(32, 32),
          Qt.LeftButton, Qt.NoButton)
    _app_process()
    assert load.scenePos() != start, "drag did not move the symbol"


def _step_wheel(window, fh) -> None:
    from PySide6.QtCore import QEvent, QPointF, QPoint, Qt
    from PySide6.QtGui import QWheelEvent
    from PySide6.QtWidgets import QApplication

    view = window.view
    centre = QPointF(view.viewport().rect().center())
    from PySide6.QtCore import Qt as _Qt

    for angle in (120, -120):
        event = QWheelEvent(centre, centre, QPoint(0, 0), QPoint(0, angle), Qt.NoButton,
                            Qt.NoModifier, _Qt.ScrollPhase.ScrollUpdate, False)
        QApplication.sendEvent(view.viewport(), event)
        _app_process()


def _step_pan(window, fh) -> None:
    from PySide6.QtCore import QEvent, QPoint, Qt

    view = window.view
    centre = QPoint(view.viewport().rect().center())
    _send(view, QEvent.Type.MouseButtonPress, centre, Qt.MiddleButton, Qt.MiddleButton)
    _send(view, QEvent.Type.MouseMove, centre + QPoint(40, 20), Qt.NoButton, Qt.MiddleButton)
    _app_process()
    _send(view, QEvent.Type.MouseButtonRelease, centre + QPoint(40, 20),
          Qt.MiddleButton, Qt.NoButton)
    _app_process()


def _step_palette(window, fh) -> None:
    """Arm/disarm tiles with real clicks; place one symbol with a real canvas click."""
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtTest import QTest

    tile = window.palette.tiles["capacitor"]
    QTest.mousePress(tile, Qt.LeftButton)
    QTest.mouseRelease(tile, Qt.LeftButton)
    assert window.palette.armed == "capacitor", f"armed={window.palette.armed!r}"
    count_before = len(window.scene.symbols())
    _click(window.view, QPointF(300, -200))  # empty canvas -> places the armed tool
    _app_process()
    assert len(window.scene.symbols()) == count_before + 1, "real click did not place"
    assert window.palette.armed is None, "tool did not disarm after placing"
    # The click-placed capacitor sits on empty canvas with nothing attached.
    # The pre-turn gate (auto-sync) runs the REAL validator on Send, and an
    # unconnected terminal is an ERROR that BLOCKS the question - which would
    # stop this loop from ever exercising the automatic refresh in the AI
    # step. The placement is what this step pins; undoing it is one more real
    # gesture on the same stack, and the drawing stays valid for every step
    # after this one.
    window.undo_stack.undo()
    _app_process()
    assert len(window.scene.symbols()) == count_before, "undo did not remove it"
    bus_tile = window.palette.tiles["busbar"]
    QTest.mousePress(bus_tile, Qt.LeftButton)
    QTest.mouseRelease(bus_tile, Qt.LeftButton)
    assert window.palette.armed == "busbar"
    QTest.mousePress(bus_tile, Qt.LeftButton)
    QTest.mouseRelease(bus_tile, Qt.LeftButton)
    assert window.palette.armed is None, "second tile click did not disarm"
    _app_process()


def _step_compile_solve(window, fh) -> None:
    window.compile_and_solve()
    _app_process()
    assert window._session is not None and window._session.is_loaded, "compile did not load"
    assert len(window._overlay.badges()) >= 1, "solve produced no voltage badges"


def _step_hover_solved(window, fh) -> None:
    """Hover again so the card and badges paint with solved data."""
    _move(window.view, window._smoke_items[1].scenePos())
    _app_process()
    assert window._hover.is_showing(), "hover card did not show after solve"
    _move(window.view, window._smoke_items[3].scenePos())
    _app_process()


def _step_undo_redo(window, fh) -> None:
    for _ in range(2):
        window.undo_stack.undo()
        _app_process()
    for _ in range(2):
        window.undo_stack.redo()
        _app_process()


def _step_paint_after_undo(window, fh) -> None:
    from PySide6.QtCore import QPointF

    _move(window.view, QPointF(0, -150))
    _move(window.view, window._smoke_items[0].scenePos())
    _app_process()


def _step_clear_canvas(window, fh) -> None:
    window._on_new()  # File > New, the undoable Clear Canvas
    _app_process()
    assert len(window.scene.symbols()) == 0, "clear canvas left symbols"


def _step_undo_clear(window, fh) -> None:
    window.undo_stack.undo()
    _app_process()
    assert len(window.scene.symbols()) >= 4, "undo did not restore the drawing"
    _move(window.view, window._smoke_items[1].scenePos())
    _app_process()


def _step_ai_tab(window, fh) -> None:
    """Open the AI tab and refresh the AI's view of the drawing.

    The network is stubbed INSIDE the harness, before the window is built, so the
    scripted session can drive the real dock without ever reaching a provider. The
    point of the step is that the mounted dock, its status line and the snapshot
    all work inside a real show/close cycle - the same cycle the teardown fix is
    about - and that no probe thread or timer outlives the window.
    """
    dock = window._docks["ai"]
    assert dock is not None, "the AI tab must be mounted in the editor"
    dock.raise_()
    _app_process()

    # A provider question must not reach the network: Ollama is off by default and
    # must say so in one line rather than hang or silently do nothing.
    dock._provider_combo.setCurrentText("Ollama")
    dock._prompt_input.setText("what are the voltage violations?")
    dock._on_send_clicked()
    _app_process()
    assert dock._worker is None, "a disabled provider must not start a turn"
    assert "not enabled yet" in dock._chat_view.toPlainText()
    dock._provider_combo.setCurrentText("Groq")
    _app_process()

    # The snapshot the AI reads, and the standing states.
    #
    # Decision D7: nothing manual is left to press. There used to be a manual
    # `update_ai_view()` here, because the user had to publish the drawing
    # themselves. The app now does it on the Send path, so the smoke loop
    # drives the real gate instead: one question, which compiles, writes the
    # snapshot and solves by itself. That exercises the same code the owner's
    # hand check will, and it proves the auto path works inside a real
    # show/close cycle. The provider is stubbed in-process, so waiting costs
    # milliseconds - but the worker is a THREAD, and closing the window while
    # it runs is the teardown crash this loop exists to catch, so the step
    # waits for the turn to finish before the loop moves on.
    dock._prompt_input.setText("what is on the drawing?")
    dock._on_send_clicked()
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        _app_process()
        time.sleep(0.01)
        worker = dock._worker
        if worker is None or not worker.isRunning():
            break
    _app_process()
    assert window._ai_snapshot_text is not None, (
        "the gate must have written the snapshot by itself")
    assert "up to date" in window._ai_status_label.text(), (
        f"after a question the AI's view must be current: "
        f"{window._ai_status_label.text()!r}"
    )
    fh.write(f"SMOKE AI status={window._ai_status_label.text()!r}\n")


def _step_quit(window, fh) -> None:
    fh.write(f"SMOKE SUMMARY symbols={len(window.scene.symbols())} "
             f"wires={len(window.scene.wires())} undo={window.undo_stack.count()} "
             f"badges={len(window._overlay.badges())} "
             f"ai={window._ai_status_label.text()!r} "
             f"status={window._status_label.text()!r}\n")
    window.close()
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance()
    if app is not None:
        app.exit(0)


#: (name, step, delay-in-ms before the next step)
_STEPS = (
    ("show", _step_show, 300),
    ("place", _step_place, 250),
    ("wire", _step_wire, 250),
    ("hover_paint", _step_hover_paint, 200),
    ("drag", _step_drag, 200),
    ("wheel", _step_wheel, 200),
    ("pan", _step_pan, 200),
    ("palette", _step_palette, 250),
    ("compile_solve", _step_compile_solve, 700),
    ("hover_solved", _step_hover_solved, 200),
    ("undo_redo", _step_undo_redo, 250),
    ("paint_after_undo", _step_paint_after_undo, 150),
    ("clear_canvas", _step_clear_canvas, 250),
    ("undo_clear", _step_undo_clear, 200),
    ("ai_tab", _step_ai_tab, 250),
    ("quit", _step_quit, 0),
)


def _drive(window, fh) -> None:
    """Run the scripted session step by step through QTimer.singleShot."""
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance()
    state = {"index": 0}

    def _next() -> None:
        index = state["index"]
        if index >= len(_STEPS):
            app.exit(0)
            return
        name, step, delay = _STEPS[index]
        state["index"] = index + 1
        fh.write(f"SMOKE STEP {index:02d} {name}\n")
        try:
            step(window, fh)
        except BaseException:
            traceback.print_exc(file=fh)
            fh.write(f"SMOKE FAIL step={index:02d} {name}\n")
            app.exit(3)
            return
        QTimer.singleShot(delay, _next)

    _next()


# --------------------------------------------------------------------------
# Driver: launch the child N times and record what happened
# --------------------------------------------------------------------------
def _scan(path: Path) -> list[dict]:
    """Return every non-FPC `Windows fatal exception` with its following stack."""
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    lines = text.splitlines()
    hits = []
    for i, line in enumerate(lines):
        match = _FATAL_RE.search(line)
        if match and int(match.group(1), 16) != FPC_CODE:
            hits.append({
                "file": str(path),
                "code": match.group(1),
                "stack": lines[i + 1:i + 26],
            })
    return hits


def _count_fpc(path: Path) -> int:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return 0
    return sum(1 for m in _FATAL_RE.finditer(text) if int(m.group(1), 16) == FPC_CODE)


def _tracebacks(path: Path) -> list[str]:
    """Return the exception line of every Python-level traceback in `path`.

    These are not crashes. PySide6 hands an exception that escapes a slot to
    sys.excepthook, so the session keeps running and the exit code stays 0 - which
    is exactly why they must be counted explicitly. The one this tool found
    (`RuntimeError: libshiboken: Internal C++ object (CircuitScene) already
    deleted`) is the same dangling-reference condition as the native crash, seen
    from the Python side, and it reproduces in roughly a quarter of sessions.
    """
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    found = []
    for index, line in enumerate(lines):
        if not line.startswith("Traceback (most recent call last)"):
            continue
        # Frames are indented; the first flush-left line after them is the
        # exception itself ("RuntimeError: ...").
        for following in lines[index + 1:]:
            if following and not following[0].isspace():
                found.append(following.strip())
                break
    return found


def _last_marker(path: Path) -> str:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return "?"
    markers = [line for line in text.splitlines()
               if line.startswith(("SMOKE STEP", "SMOKE FAIL", "SMOKE SUMMARY"))]
    return markers[-1] if markers else "no markers"


def _run_one(index: int, platform: str, outdir: Path, timeout: float) -> dict:
    fh_path = outdir / f"run_{index:03d}.fh.log"
    err_path = outdir / f"run_{index:03d}.stderr.log"
    env = dict(os.environ)
    env["GUI_SMOKE_FH"] = str(fh_path)
    # main.py's crash handler writes a per-session file into the user's real
    # %LOCALAPPDATA%\GridOrch\PowerCopilot unless told otherwise; 40 runs would
    # leave 40 crash-<stamp>-<pid>.log files there. The override is
    # main.CRASH_DIR_ENV, so the harness and the app agree on one name.
    crash_dir = outdir / "crash_sessions"
    crash_dir.mkdir(parents=True, exist_ok=True)
    env["POWERCOPILOT_CRASH_DIR"] = str(crash_dir)
    if platform == "offscreen":
        env["QT_QPA_PLATFORM"] = "offscreen"
    else:
        env.pop("QT_QPA_PLATFORM", None)  # real "windows" platform, autodetected

    started = time.time()
    with err_path.open("w", encoding="utf-8") as err_file:
        proc = subprocess.Popen(
            [sys.executable, str(Path(__file__).resolve()), "--child"],
            cwd=str(REPO_ROOT), env=env,
            stdout=subprocess.DEVNULL, stderr=err_file,
        )
        timed_out = False
        try:
            returncode: int | None = proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
            returncode = None
            timed_out = True
    duration = time.time() - started

    hits = _scan(fh_path) + _scan(err_path)
    tracebacks = _tracebacks(fh_path) + _tracebacks(err_path)
    return {
        "index": index,
        "returncode": returncode,
        "timed_out": timed_out,
        "duration": round(duration, 1),
        "non_fpc": hits,
        "fpc_noise": _count_fpc(fh_path) + _count_fpc(err_path),
        "tracebacks": tracebacks,
        "exception": tracebacks[-1] if tracebacks else "",
        "last_marker": _last_marker(fh_path),
        "fh": str(fh_path),
        "stderr": str(err_path),
    }


def _driver(args: argparse.Namespace) -> int:
    stamp = time.strftime("%Y%m%d-%H%M%S")
    outdir = Path(args.outdir) if args.outdir else (
        Path(os.environ.get("TEMP", ".")) / "gui_smoke" / f"{args.platform}_{stamp}")
    outdir.mkdir(parents=True, exist_ok=True)

    print(f"gui_smoke_loop: {args.runs} runs, platform={args.platform}, outdir={outdir}")
    records = []
    for index in range(1, args.runs + 1):
        record = _run_one(index, args.platform, outdir, args.timeout)
        records.append(record)
        flag = ""
        if record["timed_out"]:
            flag = " TIMEOUT"
        elif record["returncode"] != 0:
            flag = f" rc={record['returncode']} ({record['last_marker']})"
        if record["non_fpc"]:
            flag += f" NON-FPC={len(record['non_fpc'])}"
        if record["tracebacks"]:
            flag += f" PY-TRACEBACK={len(record['tracebacks'])}"
        print(f"  {index:03d}{'.' * max(1, 20 - len(str(index)))} "
              f"{record['duration']:>5.1f}s{flag}", flush=True)

    rc_hist: dict[int, int] = {}
    timeouts = 0
    all_hits: list[tuple[int, dict]] = []
    fpc_total = 0
    for record in records:
        if record["timed_out"]:
            timeouts += 1
        else:
            rc = record["returncode"]
            rc_hist[rc] = rc_hist.get(rc, 0) + 1
        all_hits.extend((record["index"], hit) for hit in record["non_fpc"])
        fpc_total += record["fpc_noise"]

    lines = [
        f"platform={args.platform} runs={args.runs}",
        f"exit codes: {dict(sorted(rc_hist.items(), key=lambda kv: str(kv[0])))} "
        f"timeouts={timeouts}",
        f"0xe0465043 first-chance (noise) headers seen: {fpc_total}",
        f"non-0xe0465043 fatal exceptions: {len(all_hits)}",
        f"python-level tracebacks (non-fatal, at/after quit): "
        f"{sum(len(r['tracebacks']) for r in records)} in "
        f"{sum(1 for r in records if r['tracebacks'])} of {args.runs} runs",
        f"outdir: {outdir}",
    ]
    for index, hit in all_hits:
        lines.append(f"run {index:03d}: {hit['code']} in {hit['file']}")
        lines.extend("    " + line for line in hit["stack"][:25])
    for record in records:
        for message in record["tracebacks"]:
            lines.append(f"run {record['index']:03d}: {message}")
    summary = "\n".join(lines)
    (outdir / "summary.txt").write_text(summary + "\n", encoding="utf-8")
    with (outdir / "runs.csv").open("w", encoding="utf-8") as csv_file:
        csv_file.write("run,returncode,timed_out,seconds,non_fpc,fpc_noise,tracebacks,"
                       "exception,last_marker\n")
        for record in records:
            csv_file.write(
                f"{record['index']},{record['returncode']},{record['timed_out']},"
                f"{record['duration']},{len(record['non_fpc'])},"
                f"{record['fpc_noise']},{len(record['tracebacks'])},"
                f"\"{record['exception']}\",{record['last_marker']}\n")
    print(summary)
    # Exit status stays a hard-crash signal only: timeouts, non-zero child exit codes
    # and non-FPC fatal exceptions. Python-level tracebacks are reported separately,
    # because the teardown one reproduces in a quarter of runs by design of the bug
    # under investigation - folding it in would make every loop report failure.
    clean = (not all_hits and timeouts == 0 and rc_hist.get(0, 0) == args.runs)
    return 0 if clean else 1


def main() -> int:
    parser = argparse.ArgumentParser(description="GUI smoke loop (crash triage)")
    parser.add_argument("--child", action="store_true", help="internal: run one session")
    parser.add_argument("--runs", type=int, default=40)
    parser.add_argument("--platform", choices=("windows", "offscreen"), default="offscreen")
    parser.add_argument("--outdir", default=None)
    parser.add_argument("--timeout", type=float, default=90.0)
    args = parser.parse_args()
    if args.child:
        return _child()
    return _driver(args)


if __name__ == "__main__":
    sys.exit(main())

