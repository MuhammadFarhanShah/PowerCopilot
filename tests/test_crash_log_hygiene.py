"""Per-session crash files, replacing the unbounded shared `crash.log`.

A single shared `crash.log` grew by ~21,912 bytes per process that imports
OpenDSS, was never rotated, carried no timestamps and no separator between runs -
so the one line that mattered (triage §4's teardown traceback) was buried in
352 copies of one benign first-chance exception. These tests pin the
replacement: one bounded, bannered file per session, with `crash.log` and
`startup.log` left exactly as they were.

`main` installs its crash handler at IMPORT time, so the override is set before
the import and the module is re-imported per test. The override is
`main.CRASH_DIR_ENV` - added in this step because no directory override existed
(`_log_path` only reads `LOCALAPPDATA`), and `tools/gui_smoke_loop.py` sets the
same variable so 40 harness runs leave nothing in the user's real log folder.
"""
from __future__ import annotations

import os
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent


def _fresh_main(monkeypatch, tmp_path):
    """Import `main` with the crash directory pointed at `tmp_path`."""
    import importlib

    monkeypatch.setenv("POWERCOPILOT_CRASH_DIR", str(tmp_path))
    sys.modules.pop("main", None)
    return importlib.import_module("main")


def test_a_session_file_is_named_for_its_time_and_process(monkeypatch, tmp_path):
    main = _fresh_main(monkeypatch, tmp_path)
    path = main._session_crash_path()
    assert path.parent == tmp_path
    assert path.name.startswith("crash-") and path.name.endswith(".log"), path.name
    date, clock, pid = path.name[len("crash-"):-len(".log")].split("-")
    assert len(date) == 8 and date.isdigit(), date
    assert len(clock) == 6 and clock.isdigit(), clock
    assert int(pid) == os.getpid()
    # Independent of the implementation: the stamp must be TODAY's date and this
    # hour, computed here rather than read back out of the name it checked.
    now = datetime.now()
    assert date == now.strftime("%Y%m%d"), (date, now.strftime("%Y%m%d"))
    assert clock[:2] == now.strftime("%H")


def test_the_banner_is_the_first_thing_in_every_session_file(monkeypatch, tmp_path):
    main = _fresh_main(monkeypatch, tmp_path)
    path = main._session_crash_path()
    main._write_banner(path)
    lines = path.read_text(encoding="utf-8").splitlines()
    assert lines[0] == "=== PowerCopilot session ==="
    assert lines[-1] == "=== end of banner ==="
    body = "\n".join(lines)
    for expected in ("time ", "argv ", "frozen ", "python ", "git ", "platform "):
        assert expected in body, expected
    assert sys.version.split()[0] in body, "the python version must be recorded"
    assert sys.platform in body
    assert str(os.getpid()) in body


def test_the_banner_names_the_revision_this_checkout_is_on(monkeypatch, tmp_path):
    main = _fresh_main(monkeypatch, tmp_path)
    revision = main._git_revision()
    assert revision == "unknown" or len(revision) == 12
    if revision == "unknown":
        pytest.skip("no .git beside main.py (frozen build or a source copy)")
    head = subprocess.run(["git", "rev-parse", "--short=12", "HEAD"],
                          cwd=str(REPO), capture_output=True, text=True)
    assert head.returncode == 0, head.stderr
    assert revision == head.stdout.strip()


def test_only_the_newest_ten_session_files_survive(monkeypatch, tmp_path):
    main = _fresh_main(monkeypatch, tmp_path)
    # Importing `main` runs the real crash handler, so this process's own
    # session file already exists in tmp_path and is the NEWEST one. That is
    # correct behaviour, and it is part of what is asserted below.
    mine = main._session_crash_path()
    assert mine.exists(), "importing main must write this session's own banner"
    made = []
    # 14 older, valid, strictly increasing stamps.
    for index in range(14):
        stamp = (datetime(2026, 1, 1, 0, 0, 0)
                 + timedelta(minutes=index)).strftime("%Y%m%d-%H%M%S")
        path = tmp_path / f"crash-{stamp}-{1000 + index}.log"
        path.write_text("x", encoding="utf-8")
        made.append(path)
    # Files that must survive regardless of age or shape.
    (tmp_path / "crash.log").write_text("evidence", encoding="utf-8")
    (tmp_path / "startup.log").write_text("startup", encoding="utf-8")
    (tmp_path / "python.exe.1234.dmp").write_bytes(b"dump")

    removed = main._prune_crash_sessions(tmp_path)

    surviving = sorted(p.name for p in tmp_path.iterdir())
    sessions = sorted(n for n in surviving if n.startswith("crash-2"))
    assert len(sessions) == main.CRASH_SESSION_FILES_KEPT == 10, surviving
    # The newest ten by name, which is the newest ten by time: this process's own
    # session file plus the nine most recent of the fourteen older ones.
    newest = sorted({mine.name} | {p.name for p in made}, reverse=True)[:10]
    assert sessions == sorted(newest), (sessions, sorted(newest))
    assert "crash.log" in surviving, "the shared evidence file is not a session file"
    assert "startup.log" in surviving
    assert "python.exe.1234.dmp" in surviving
    assert len(removed) == len(made) + 1 - main.CRASH_SESSION_FILES_KEPT == 5, removed


def test_a_real_fatal_signal_lands_in_the_session_file(tmp_path):
    """faulthandler's sink is the per-session file, proved in a real process.

    Not monkeypatched: `faulthandler.enable()` writes wherever it was pointed, so
    the only honest way to check is to raise a real fatal signal in a real
    process and look at which file the stack arrived in. A subprocess because
    faulthandler state is per-process, and because a deliberate segfault must not
    take the test runner with it.
    """
    script = (
        "import sys; sys.path.insert(0, %r)\n"
        "import faulthandler, main\n"
        "from pathlib import Path\n"
        "files = list(Path(%r).glob('crash-*.log'))\n"
        "assert len(files) == 1, files\n"
        "assert '=== PowerCopilot session ===' in files[0].read_text(errors='replace')\n"
        "print('SESSION', files[0].name, flush=True)\n"
        "faulthandler._sigsegv()\n" % (str(REPO), str(tmp_path))
    )
    env = dict(os.environ, POWERCOPILOT_CRASH_DIR=str(tmp_path))
    result = subprocess.run([sys.executable, "-c", script], cwd=str(REPO),
                            capture_output=True, text=True, env=env, timeout=60)
    assert "SESSION" in result.stdout, result.stderr[-800:]
    session_files = list(tmp_path.glob("crash-*.log"))
    assert len(session_files) == 1, session_files
    text = session_files[0].read_text(encoding="utf-8", errors="replace")
    banner_at = text.index("=== PowerCopilot session ===")
    stack_at = min(i for i in (text.find("Fatal Python error"),
                               text.find("Segmentation fault")) if i >= 0)
    assert banner_at < stack_at, "the banner must come before any stack"