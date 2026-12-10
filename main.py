#!/usr/bin/env python
"""
main.py — Entry point for the PowerCopilot desktop application.

Usage:
    python main.py [path/to/circuit.dss]

If no .dss file is given, a file dialog prompts the user to select one.
A --selfcheck flag loads a circuit, builds the scene, prints a completeness
table to selfcheck.log, and exits with code 0 on success, non-zero on failure.
"""
from __future__ import annotations

import faulthandler
import os
import re as _re
import sys
import traceback
from datetime import datetime
from pathlib import Path

from PySide6.QtWidgets import QApplication, QMessageBox
from PySide6.QtGui import QFontDatabase
from PySide6.QtCore import QTimer
from PySide6.QtTest import QTest


def _log_path(name: str) -> Path:
    root = Path(os.environ.get("LOCALAPPDATA", Path.home()))
    path = root / "GridOrch" / "PowerCopilot" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def _crash_log_path() -> Path:
    return _log_path("crash.log")


#: How many per-session crash files are kept. The old single `crash.log` grew by
#: ~21,912 bytes per process that imports OpenDSS and was never rotated
#: (docs/investigations/qt_crash_triage.md §7), so it reached ~965 KB of one
#: benign first-chance exception with the single interesting line buried inside
#: it. Per-session files fix both the dilution and the unbounded growth.
CRASH_SESSION_FILES_KEPT = 10

#: Directory the crash handler writes into. Read through this so a test can point
#: it at a temporary directory; production never sets it and the value is the
#: user's real `%LOCALAPPDATA%\GridOrch\PowerCopilot`.
CRASH_DIR_ENV = "POWERCOPILOT_CRASH_DIR"


def _crash_dir() -> Path:
    override = os.environ.get(CRASH_DIR_ENV)
    if override:
        path = Path(override)
        path.mkdir(parents=True, exist_ok=True)
        return path
    return _crash_log_path().parent


def _git_revision() -> str:
    """The short git revision, or "unknown".

    Read from `.git` on disk rather than by shelling out to git: `git` may not
    be on PATH for a frozen build, the call must never raise, and a subprocess
    in a crash handler is a bad idea. "unknown" is the honest answer when the
    file is absent (a PyInstaller build, or a source copy without `.git`).
    """
    try:
        head = (Path(__file__).resolve().parent / ".git" / "HEAD").read_text(
            encoding="utf-8").strip()
        if head.startswith("ref: "):
            name = head[5:].strip()
            return (Path(__file__).resolve().parent / ".git" / name).read_text(
                encoding="utf-8").strip()[:12] or "unknown"
        return head[:12] or "unknown"
    except OSError:
        return "unknown"


def _session_crash_path() -> Path:
    """This process's own crash file, named so it sorts by time then by process.

    `crash.log` itself is left exactly as it is: it holds the triage evidence and
    nothing here truncates, moves or rewrites it.
    """
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    return _crash_dir() / f"crash-{stamp}-{os.getpid()}.log"


def _prune_crash_sessions(directory: Path, keep: int = CRASH_SESSION_FILES_KEPT) -> list[str]:
    """Delete all but the newest `keep` crash-<stamp>-<pid>.log files.

    Matching is on the exact name shape, so `crash.log`, `startup.log` and any
    dump in the same directory are never candidates.
    """
    pattern = _re.compile(r"^crash-\d{8}-\d{6}-\d+\.log$")
    sessions = sorted((p for p in directory.glob("crash-*.log") if pattern.match(p.name)),
                      key=lambda p: p.name, reverse=True)
    removed = []
    for stale in sessions[keep:]:
        stale.unlink()
        removed.append(stale.name)
    return removed


def _write_banner(path: Path) -> None:
    """The first lines of every session file: who, when, from where.

    Without this the crash files have no timestamps and no separators, which is
    precisely why correlating them with a session was impossible (triage §7 item
    2): `startup.log` happened to be timestamped, `crash.log` was not.
    """
    with path.open("a", encoding="utf-8") as stream:
        stream.write("=== PowerCopilot session ===\n")
        stream.write(f"time       {datetime.now().isoformat(timespec='seconds')}\n")
        stream.write(f"pid        {os.getpid()}\n")
        stream.write(f"argv       {sys.argv}\n")
        stream.write(f"frozen     {bool(getattr(sys, 'frozen', False))}\n")
        stream.write(f"python     {sys.version.split()[0]} ({sys.executable})\n")
        stream.write(f"git        {_git_revision()}\n")
        stream.write(f"platform   {sys.platform}\n")
        stream.write("=== end of banner ===\n")


def _startup_log(message: str) -> None:
    """Append a timestamped startup milestone to startup.log (best effort)."""
    try:
        path = _log_path("startup.log")
        if path.exists() and path.stat().st_size > 256_000:
            path.replace(path.with_name("startup.log.1"))
        with path.open("a", encoding="utf-8") as stream:
            stream.write(f"{datetime.now().isoformat(timespec='seconds')} {message}\n")
    except OSError:
        pass


def _install_crash_handler() -> None:
    log_path = _crash_log_path()
    _startup_log(f"startup: frozen={bool(getattr(sys, 'frozen', False))} argv={sys.argv[1:]}")
    # Per session, not one shared append-only file: see _prune_crash_sessions for
    # why. `crash.log` is still opened for the Python-level traceback below, so
    # nothing that used to be recorded is lost - the session file is where the
    # native stacks land, and it is bounded.
    session_path = _session_crash_path()
    _write_banner(session_path)
    _prune_crash_sessions(session_path.parent)
    fault_file = session_path.open("a", encoding="utf-8")
    faulthandler.enable(fault_file)

    def handle_exception(exc_type, exc_value, exc_traceback):
        if issubclass(exc_type, KeyboardInterrupt):
            sys.__excepthook__(exc_type, exc_value, exc_traceback)
            return
        with log_path.open("a", encoding="utf-8") as stream:
            traceback.print_exception(exc_type, exc_value, exc_traceback, file=stream)
        with session_path.open("a", encoding="utf-8") as stream:
            traceback.print_exception(exc_type, exc_value, exc_traceback, file=stream)
        app = QApplication.instance()
        # A modal dialog blocks until a human clicks it. That is right on the
        # owner's screen and fatal anywhere else: with no interactive desktop
        # (the offscreen platform the test suite uses) `QMessageBox.critical`
        # never returns, so one unhandled exception anywhere in the program
        # silently freezes it forever instead of failing. Show the box only
        # when there is a real window to show it on.
        if app is not None and app.platformName() != "offscreen":
            QMessageBox.critical(None, "PowerCopilot Error", f"Details were written to:\n{log_path}")

    sys.excepthook = handle_exception


# Enabled before the project modules are imported: those imports build Qt
# objects, and a failure there would otherwise be silent in the windowless
# executable, which has no console to report it.
_install_crash_handler()

try:
    from app.diagram_view import CircuitScene
    from core.loader import load_circuit
    from core.layout import resolve_coordinates
    from core.models import CircuitData
    from core.registry import all_class_names, get_drawable_classes
except Exception:
    _startup_log("startup: FAILED importing project modules")
    with _crash_log_path().open("a", encoding="utf-8") as stream:
        stream.write("\n--- startup import failure ---\n")
        traceback.print_exc(file=stream)
    raise

_startup_log("startup: project modules imported")


def _application_root() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def _sample_path() -> Path:
    root = _application_root()
    candidates = (
        root / "circuits" / "13Bus" / "IEEE13Bus_combined.dss",
        root / "_internal" / "circuits" / "13Bus" / "IEEE13Bus_combined.dss",
    )
    return next((path for path in candidates if path.exists()), candidates[0])


def _load_application_font() -> None:
    root = _application_root()
    candidates = (root / "assets" / "DejaVuSans.ttf", root / "_internal" / "assets" / "DejaVuSans.ttf")
    for path in candidates:
        if path.exists():
            QFontDatabase.addApplicationFont(str(path))
            return


def _parse_dss_decls(dss_path: Path) -> dict[str, list[str]]:
    """Parse a DSS file for 'New Class.Name' declarations (including redirects)."""
    text = dss_path.read_text(encoding="utf-8", errors="replace")
    base_dir = dss_path.parent
    result: dict[str, list[str]] = {}

    for ref in _re.findall(r'redirect\s+"?([^"\s]+\.dss)"?', text, _re.IGNORECASE):
        ref_path = base_dir / ref
        if ref_path.exists():
            sub = _parse_dss_decls(ref_path)
            for cls, names in sub.items():
                if cls not in result:
                    result[cls] = []
                for name in names:
                    if name not in result[cls]:
                        result[cls].append(name)

    all_text = text
    for ref in _re.findall(r'redirect\s+"?([^"\s]+\.dss)"?', text, _re.IGNORECASE):
        ref_path = base_dir / ref
        if ref_path.exists():
            all_text += "\n" + ref_path.read_text(encoding="utf-8", errors="replace")

    class_map = {
        "linecode": "LineCode",
        "regcontrol": "RegControl", "energymeter": "EnergyMeter",
        "pvsystem": "PVSystem", "cndata": "Cndata",
        "linecode": "LineCode", "xldgridcode": "XgdGridCode",
    }
    pattern = _re.compile(r'New\s+(\w+)\.(\w+)\s*', _re.IGNORECASE)
    for match in pattern.finditer(all_text):
        raw_cls = match.group(1).lower()
        cls = class_map.get(raw_cls, match.group(1).capitalize())
        inst = match.group(2).rstrip('_')
        result.setdefault(cls, [])
        if inst not in result[cls]:
            result[cls].append(inst)

    circuit_match = _re.search(r'(?:New|Edit)\s+circuit\.(\w+)', all_text, _re.IGNORECASE)
    if circuit_match:
        result.setdefault("Vsource", [])
        if circuit_match.group(1) not in result["Vsource"]:
            result["Vsource"].append(circuit_match.group(1))

    return result


def run_selfcheck(dss_path: str) -> int:
    """Load a circuit, print completeness table to log file, exit 0 on success."""
    log_path = Path("selfcheck.log")
    try:
        data = load_circuit(dss_path)
        coords = resolve_coordinates(data, Path(dss_path).parent)
        from app import window_settings
        from core.designer.importer import import_dss_path
        from core.designer.model import Circuit as DesignerCircuit
        from core.designer.schematic_adapter import resolve_layout_mode

        editor_model = DesignerCircuit.model_validate(
            import_dss_path(dss_path)["circuit"])
        requested_mode = window_settings.read(
            window_settings.LAYOUT_KEY, "schematic-tb")
        if requested_mode == "tree":
            requested_mode = "schematic-tb"
        editor_mode, _ = resolve_layout_mode(editor_model, requested_mode)
    except Exception as e:
        log_path.write_text(f"SELFCHECK FAILED: {e}\n", encoding="utf-8")
        print(f"SELFCHECK FAILED: {e}")
        return 1

    lines = []
    lines.append("=" * 60)
    lines.append("PowerCopilot Self-Check")
    lines.append("=" * 60)
    lines.append(f"Circuit: {Path(dss_path).name}")
    lines.append(f"Converged: {data.solution['converged']}")
    lines.append(f"Buses: {data.solution['num_buses']}")
    lines.append(f"Elements: {len(data.elements)}")
    lines.append(f"Classes: {data.classes_found}")
    lines.append(f"Editor layout mode: {editor_mode}")
    lines.append("")

    from core.registry import get_drawable_classes
    drawable = set(get_drawable_classes())
    decls = _parse_dss_decls(Path(dss_path))

    odss_counts: dict[str, int] = {}
    for cls in set(e.class_name for e in data.elements):
        odss_counts[cls] = len(data.elements_of(cls))

    try:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        app = QApplication.instance() or QApplication(sys.argv)
        scene = CircuitScene()
        scene.set_circuit(data, coords)
        from app.diagram_view import BusSymbol, LineSymbol, TransformerSymbol, RegControlSymbol
        from app.diagram_view import LineLabel as _LL  # noqa
        drawn_counts: dict[str, int] = {}
        for name, symbol in scene._symbols.items():
            if name.endswith(".label") or name.endswith(".connector"):
                continue
            elem = scene._item_to_element.get(symbol)
            if elem:
                cls = elem.class_name if hasattr(elem, "class_name") else "Bus"
                drawn_counts[cls] = drawn_counts.get(cls, 0) + 1
        if any(k.startswith("Bus.") for k in scene._symbols):
            drawn_counts["Bus"] = sum(1 for k in scene._symbols if k.startswith("Bus."))
    except Exception as e:
        lines.append(f"[WARN] Scene building failed: {e}")
        drawn_counts = {}

    lines.append("Completeness Table:")
    lines.append("-" * 70)
    lines.append(f"{'Class':<20} {'Raw DSS':>10} {'OpenDSS':>10} {'Drawn':>10} {'Missing':>10}")
    lines.append("-" * 70)

    all_classes = set(odss_counts.keys()) | set(drawn_counts.keys()) | (set(decls.keys()) & drawable)
    has_mismatch = False
    for cls in sorted(all_classes):
        raw = len(set(decls.get(cls, [])))
        odss = odss_counts.get(cls, 0)
        drawn = drawn_counts.get(cls, 0)
        missing = 0

        if cls == "Bus":
            raw = 0
            odss = len(data.buses)
        elif cls in drawable:
            if raw > 0 and odss == 0:
                missing = raw
            elif odss > drawn:
                missing = odss - drawn

        status = "OK"
        if cls != "Bus" and raw > 0 and odss != raw:
            status = "MISMATCH"
            has_mismatch = True
        if drawn != odss and cls != "Bus":
            status = "MISMATCH"
            has_mismatch = True
        if cls == "Bus" and drawn != odss:
            status = "MISMATCH"
            has_mismatch = True

        lines.append(f"{cls:<20} {raw:>10} {odss:>10} {drawn:>10} {missing:>10}  {status}")

    lines.append("-" * 70)
    lines.append(f"Total Load: {data.solution['total_load_kw']:.1f} kW")
    lines.append(f"Source Power: {data.solution['source_power_kw']:.1f} kW")
    lines.append(f"Losses: {data.solution['losses_kw']:.1f} kW")
    lines.append("")
    if data.definitions:
        lines.append("Definitions:")
        for cls, items in data.definitions.items():
            lines.append(f"  {cls}: {len(items)} items")
    lines.append("")

    report = "\n".join(lines) + "\n"
    log_path.write_text(report, encoding="utf-8")
    print(report, end="")

    if not data.solution["converged"] or has_mismatch:
        print("SELFCHECK: FAIL")
        return 1
    print("SELFCHECK: PASS")
    return 0


def main() -> int:
    args = sys.argv[1:]
    if args and args[0] == "--selfcheck":
        if len(args) < 2:
            print("Usage: main.py --selfcheck <path/to/circuit.dss>")
            return 1
        return run_selfcheck(args[1])

    screenshot_path = None
    if "--screenshot" in args:
        index = args.index("--screenshot")
        if index + 1 >= len(args):
            print("Usage: main.py [circuit.dss] --screenshot <output.png>")
            return 1
        screenshot_path = args[index + 1]
        del args[index:index + 2]
    if screenshot_path:
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication(sys.argv)
    _startup_log(f"startup: QApplication created (platform={app.platformName()})")
    _load_application_font()

    dss_path = args[0] if args else None

    from app.editor_window import EditorWindow
    window = EditorWindow()
    window.show()
    _startup_log("startup: main window shown")

    if dss_path:
        window._load_circuit(dss_path)
    if screenshot_path:
        def save_when_loaded():
            if dss_path and window._data is None:
                QTimer.singleShot(50, save_when_loaded)
                return
            if not window.export_screenshot(screenshot_path):
                print(f"Unable to save screenshot: {screenshot_path}", file=sys.stderr)
                app.exit(1)
                return
            app.exit(0)
        QTimer.singleShot(100, save_when_loaded)

    exit_code = app.exec()
    _startup_log(f"startup: event loop finished (exit={exit_code})")
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
