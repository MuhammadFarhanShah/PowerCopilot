"""One engine lock for both doors: the session and the designer engine.

OpenDSS is a process-wide singleton with a non-thread-safe C library. Two doors
reach it - `CircuitSession` and `core/designer/engine.py`. Before Part A each had
its own lock and neither could see the other, so an AI tool call on a dock thread
and a `File > Open` on the designer worker could both be inside the library at
once. These tests pin the one shared lock that now covers both.

**Every test here is bounded by a timeout on purpose.** A deadlock must FAIL, not
hang the suite: the session/designer tests join their worker threads with a
deadline and assert on it, and the stress test runs under a watchdog thread. The
numbers are the 13-bus reference circuit, which is independent of this code: 16
buses, 3466.0 kW load, 112.4 kW losses.
"""
from __future__ import annotations

import ast
import sys
import threading
import time
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from core import engine_lock  # noqa: E402
from core.session import CircuitSession  # noqa: E402

CIRCUIT_PATH = str(PROJECT_ROOT / "circuits" / "13Bus" / "IEEE13Nodeckt.dss")

#: The 13-bus reference numbers. From `main.py --selfcheck`, not from this code.
EXPECT_BUSES = 16
EXPECT_LOAD_KW = 3466.0
EXPECT_LOSSES_KW = 112.4

#: Long enough for a real import or solve on a loaded machine, short enough that a
#: genuine deadlock fails the test in seconds rather than hanging the suite.
JOIN_TIMEOUT_S = 60.0


def _join_or_fail(thread: threading.Thread, what: str) -> None:
    """Join with a deadline so a deadlock FAILS instead of hanging forever."""
    thread.join(timeout=JOIN_TIMEOUT_S)
    assert not thread.is_alive(), (
        f"{what} did not finish within {JOIN_TIMEOUT_S}s - the engine lock "
        f"deadlocked (a thread is holding it and waiting for another)."
    )


# ---------------------------------------------------------------------------
# (i) Mutual exclusion: a session call and a designer import both WAIT.
# ---------------------------------------------------------------------------

def test_session_and_designer_both_wait_for_a_lock_holder():
    """While thread X holds the lock, Y (a session call) and Z (a designer
    import) must both block, and both proceed only after X lets go.

    The designer side is exercised through the real `@on_engine_thread` path,
    because that is the one that WAITS: if the lock were taken around the wait
    instead of inside the worker body, this is the test that would deadlock.
    """
    from core.designer import engine as designer_engine

    holder_ready = threading.Event()
    release_holder = threading.Event()
    session_entered = threading.Event()
    designer_entered = threading.Event()

    def holder() -> None:
        with engine_lock.ENGINE_LOCK:
            holder_ready.set()
            release_holder.wait(timeout=JOIN_TIMEOUT_S)

    def session_worker() -> None:
        # A real session method: it takes `self._lock`, which IS the shared lock.
        with CircuitSession()._lock:
            session_entered.set()

    def designer_worker() -> None:
        @designer_engine.on_engine_thread
        def _touch() -> str:
            designer_entered.set()
            return "done"

        assert _touch() == "done"

    threads = [
        threading.Thread(target=holder, name="holder"),
        threading.Thread(target=session_worker, name="session"),
        threading.Thread(target=designer_worker, name="designer"),
    ]
    for thread in threads:
        thread.start()

    assert holder_ready.wait(timeout=JOIN_TIMEOUT_S), "the holder never took the lock"
    # Give the other two a real chance to (wrongly) proceed.
    assert not session_entered.wait(timeout=1.0), (
        "a session call ran while another thread held the engine lock"
    )
    assert not designer_entered.wait(timeout=1.0), (
        "a designer import ran while another thread held the engine lock"
    )

    release_holder.set()
    for thread in threads:
        _join_or_fail(thread, thread.name)
    assert session_entered.is_set() and designer_entered.is_set()

def test_two_sessions_do_not_run_at_the_same_time():
    """Two different CircuitSession objects share ONE lock, so they exclude."""
    overlaps: list[str] = []
    inside = threading.Lock()
    counter = {"n": 0}

    def body(tag: str) -> None:
        with CircuitSession()._lock:
            with inside:
                counter["n"] += 1
                if counter["n"] > 1:
                    overlaps.append(tag)
            threading.Event().wait(timeout=0.05)
            with inside:
                counter["n"] -= 1

    threads = [threading.Thread(target=body, args=(f"t{i}",)) for i in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        _join_or_fail(thread, thread.name)
    assert not overlaps, f"threads were inside the engine together: {overlaps}"


# ---------------------------------------------------------------------------
# (iii) Re-entrancy: the same thread may take it twice.
# ---------------------------------------------------------------------------

def test_the_lock_is_reentrant_for_the_same_thread():
    """`CircuitSession` takes the lock in 31 places and some nest, so it must be
    an RLock. A plain Lock would self-deadlock on the second acquire."""
    with engine_lock.ENGINE_LOCK:
        assert engine_lock.engine_lock_is_held()
        with engine_lock.ENGINE_LOCK:
            assert engine_lock.engine_lock_is_held()
        with engine_lock.engine_lock():
            pass
    assert not engine_lock.engine_lock_is_held()


def test_lock_is_held_is_per_thread():
    """The guard in `on_engine_thread` relies on this being the CALLER's state.

    If `engine_lock_is_held()` answered "is anybody holding it", the guard would
    fire on the worker thread - which legitimately holds the lock inside `timed`
    - and every designer call would fail. So this pins the property the guard is
    built on rather than assuming it.
    """
    holder_ready = threading.Event()
    release = threading.Event()

    def holder():
        with engine_lock.engine_lock():
            holder_ready.set()
            release.wait(30)

    thread = threading.Thread(target=holder, daemon=True)
    thread.start()
    try:
        assert holder_ready.wait(30), "the holder never took the lock"
        # This thread holds nothing, so the answer must be False even though
        # another thread does hold it.
        assert engine_lock.engine_lock_is_held() is False, (
            "engine_lock_is_held() must answer for the CALLING thread only"
        )
    finally:
        release.set()
        thread.join(30)


def test_holding_the_lock_then_waiting_for_the_worker_fails_at_once(monkeypatch):
    """Finding 9: the review measured a 5-minute freeze, not an error.

    Nothing in production takes this path, and `core/engine_lock.py` says so -
    but a comment is not a guard. Holding the lock and then submitting to the
    single-worker executor cannot finish: the worker blocks on the lock the
    caller holds, and the caller blocks on the worker. Now it raises at once,
    with a message that names the real cause instead of blaming a big circuit.

    The shipped wait is 300 s, which is the review's five-minute freeze. It is
    shrunk here so that WITHOUT the guard this test fails in seconds instead of
    hanging the suite for five minutes - the thing being pinned is "fails at
    once", not "fails eventually".
    """
    from core.designer import engine as designer_engine
    from core.designer import settings as dsettings

    monkeypatch.setattr(dsettings, "engine_result_timeout_s", 3.0)

    started = time.monotonic()
    with engine_lock.engine_lock():
        with pytest.raises(designer_engine.EngineLockHeld) as caught:
            designer_engine.opendss_version()
    elapsed = time.monotonic() - started

    assert elapsed < 3.0, (
        f"the guard must fail at once, not after waiting for the worker; "
        f"took {elapsed:.1f}s, which is the freeze the review measured"
    )
    assert "engine lock" in str(caught.value)
    assert not engine_lock.engine_lock_is_held(), "the lock must be released"


def test_a_normal_designer_call_still_works():
    """The guard must not fire on the ordinary path, where nothing holds it.

    Without this, a guard that always raised would pass the test above.
    """
    from core.designer import engine as designer_engine

    assert designer_engine.opendss_version()


# ---------------------------------------------------------------------------
# (iv) One AI tool call is ATOMIC (finding 8).
# ---------------------------------------------------------------------------

def _no_regulator_script() -> str:
    """The reactor-strategy circuit from tests/test_overvoltage_skill.py."""
    source = (PROJECT_ROOT / "tests" / "test_overvoltage_skill.py").read_text(
        encoding="utf-8")
    start = source.index('SYNTH_NO_REGULATOR = """')
    start += len('SYNTH_NO_REGULATOR = """')
    return source[start:source.index('"""', start)]


def test_one_ai_tool_call_sees_exactly_one_circuit(tmp_path):
    """The review's own experiment, as a test.

    Measured before the fix: one AI mitigation dry run made several
    measurements and saw TWO different circuits, because the GUI thread
    compiled a second circuit between two of the skill's ~30 engine calls. Each
    individual call held the lock; the JOB did not.

    Here a second thread hammers a different circuit for the whole duration of
    one real dry run, and every measurement the job makes must be of the SAME
    circuit.
    """
    from core.session import CircuitSession
    from core.skills import overvoltage_mitigation as ovm
    from tools.ollama_utils import execute_session_tool

    script = tmp_path / "overvoltage.dss"
    script.write_text(_no_regulator_script(), encoding="utf-8")
    other = str(PROJECT_ROOT / "circuits" / "13Bus" / "IEEE13Nodeckt.dss")

    session = CircuitSession()
    session.load_path(str(script), solve=True)

    seen: list[str] = []
    original_measure = ovm._measure
    stop = threading.Event()
    competing: list[threading.Thread] = []

    def _gui_hammers():
        """The user pressing Compile repeatedly on a different drawing."""
        gui = CircuitSession()
        while not stop.is_set():
            gui.load_path(other, solve=True)

    def _watched_measure(sess, *a, **kw):
        # Start the competing thread INSIDE the first measurement. Before a job
        # starts, whoever compiled last owns the engine - that is a startup race,
        # not the thing under test. The question is whether the circuit can
        # change DURING one job.
        if not competing:
            thread = threading.Thread(target=_gui_hammers, daemon=True)
            thread.start()
            competing.append(thread)
        # Observed through the SESSION, not through opendssdirect: importing the
        # engine here would break `test_only_core_imports_opendssdirect`, and the
        # session's own view is what the job is measuring anyway.
        seen.append("|".join(sorted(b.name for b in sess.get_data().buses)))
        return original_measure(sess, *a, **kw)

    ovm._measure = _watched_measure
    try:
        # Through the REAL dispatcher, because that is where the lock is taken.
        # Calling the skill directly would not exercise the fix.
        result = execute_session_tool(
            session, "mitigate_overvoltage",
            {"target_bus": "b1", "apply": False})
    finally:
        stop.set()
        ovm._measure = original_measure
        for thread in competing:
            thread.join(120)

    assert result["ok"], result
    assert competing, (
        "the competing thread never started, so this test proves nothing"
    )
    assert not competing[0].is_alive(), "the competing thread never finished"
    assert len(seen) > 1, (
        f"only {len(seen)} measurement(s): too few to show a circuit changing"
    )
    assert len(set(seen)) == 1, (
        f"one AI job saw {len(set(seen))} different circuits: {sorted(set(seen))}"
    )


def test_the_gui_still_compiles_and_solves_when_no_ai_call_is_running(tmp_path):
    """The other half: the lock must not have been left held.

    A dispatcher that took the lock and forgot to release it would make every
    later GUI action hang forever, and nothing else here would notice.
    """
    from core.session import CircuitSession

    session = CircuitSession()
    session.load_path(CIRCUIT_PATH, solve=True)
    summary = session.solve()
    assert abs(summary["total_load_kw"] - EXPECT_LOAD_KW) < 0.05
    assert not engine_lock.engine_lock_is_held(), (
        "the engine lock must be free once a tool call has returned"
    )


def test_session_reuses_the_shared_lock_object():
    """Every session must hold the SAME lock object, not a copy per instance."""
    assert CircuitSession()._lock is engine_lock.ENGINE_LOCK
    assert CircuitSession()._lock is CircuitSession()._lock


def test_designer_engine_holds_the_same_lock_as_the_session():
    """`dss_guard` guards the same lock. A second lock would guard nothing."""
    from core.designer import engine as designer_engine

    session = CircuitSession()
    with session._lock:
        # dss_guard nests here (re-entrant), and its context body must see the
        # very lock the session holds - proved by re-entering from inside it.
        with designer_engine.dss_guard():
            assert engine_lock.engine_lock_is_held()
        assert engine_lock.engine_lock_is_held()

# ---------------------------------------------------------------------------
# (iv) AST guard: only core/ imports opendssdirect.
# ---------------------------------------------------------------------------

#: Shipped code that reaches the engine outside core/. `tools/verify_hand_calc.py`
#: is a standalone hand-calculation script that must not depend on the app.
ALLOWED_OUTSIDE_CORE = {"tools/verify_hand_calc.py"}

#: Test files that import opendssdirect on purpose, to assert on engine state
#: directly (e.g. "a rejected compile left the engine untouched"). They restore
#: the 13-bus in an autouse fixture. A test inspecting the engine is not a second
#: door into it - the app never runs these - so they are named here rather than
#: left to fail, and adding a new one requires adding it to this list.
#: Verified by reading each: tests/test_compile.py:18, tests/test_emitter.py:15,
#: tests/test_designer_hand_calc.py:29, and
#: tests/test_capacitor_placement_optimization.py:159 (asserts the capacitor's
#: enabled state directly after the skill applies it).
KNOWN_TEST_EXCEPTIONS = {
    "tests/test_compile.py",
    "tests/test_emitter.py",
    "tests/test_designer_hand_calc.py",
    "tests/test_der_tool.py",
    "tests/test_importer.py",
    "tests/test_capacitor_placement_optimization.py",
}


def _imported_modules(path: Path) -> set[str]:
    # utf-8-sig, not utf-8: `tools/benchmark_ollama.py` carries a UTF-8 BOM, and
    # a plain read leaves U+FEFF in front of the source, which `ast.parse`
    # rejects. Skipping the file instead would hide a real import from this
    # guard, so the BOM is stripped rather than tolerated.
    tree = ast.parse(path.read_text(encoding="utf-8-sig"), filename=str(path))
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                names.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module.split(".")[0])
    return names


def test_only_core_imports_opendssdirect():
    """No SHIPPED module outside core/ may import opendssdirect.

    OpenDSS must be reached through one door, so that one door can hold the one
    lock. This is what keeps `core/session.py`'s "the ONLY door to OpenDSS" claim
    true in the program the user actually runs. The two named exceptions are
    listed in the constants above, with the reason for each.
    """
    offenders: list[str] = []
    for path in sorted(PROJECT_ROOT.glob("**/*.py")):
        parts = path.relative_to(PROJECT_ROOT).parts
        if {".venv", ".kilo", "build", "dist"} & set(parts):
            continue
        if parts[0] == "core":
            continue
        relative = str(path.relative_to(PROJECT_ROOT)).replace("\\", "/")
        if relative in ALLOWED_OUTSIDE_CORE or relative in KNOWN_TEST_EXCEPTIONS:
            continue
        if relative.startswith("tests/verify/"):
            # Oracle test code legitimately imports opendssdirect to solve circuits
            # independently of core/ — see docs/verify/ and the ORACLE RULE.
            continue
        if "opendssdirect" in _imported_modules(path):
            offenders.append(relative)
    assert not offenders, f"outside core/, these import opendssdirect: {offenders}"


def test_the_named_test_exceptions_still_exist():
    """The exception list cannot rot: each file must still be present and must
    still be the kind of file the comment says (a test, not shipped code)."""
    for relative in sorted(KNOWN_TEST_EXCEPTIONS):
        path = PROJECT_ROOT / relative
        assert path.is_file(), f"{relative} is listed as an exception but is gone"
        assert relative.startswith("tests/"), (
            f"{relative} is a non-test file; a shipped module may not be an exception"
        )
        assert "opendssdirect" in _imported_modules(path), (
            f"{relative} is listed as an exception but no longer imports opendssdirect"
        )


def test_core_session_does_not_import_the_designer_package():
    """`core/session.py` must stay free of core.designer.

    This is what lets the two doors meet on `core/engine_lock.py` instead of on a
    dependency: if the session imported the designer, the layering the owner's
    decision rests on would be gone.
    """
    assert "designer" not in _imported_modules(PROJECT_ROOT / "core" / "session.py")


def test_engine_lock_module_is_neutral():
    """The lock file itself imports nothing from core: it is the shared ground."""
    names = _imported_modules(PROJECT_ROOT / "core" / "engine_lock.py")
    assert not (names & {"core", "opendssdirect", "PySide6"}), (
        f"core/engine_lock.py must stay neutral, found {sorted(names)}"
    )


# ---------------------------------------------------------------------------
# (ii) Stress: session solve loop vs designer imports, under a watchdog.
# ---------------------------------------------------------------------------

def test_session_solves_and_designer_imports_do_not_corrupt_each_other():
    """100 session solve/get_data rounds on the 13-bus while the main thread
    runs 20 designer engine calls.

    Every single solve must still be the reference circuit: 16 buses,
    3466.0 kW load, 112.4 kW losses. A shared lock that failed to exclude would
    show up here as a mangled or crashed solve. A deadlock shows up as the
    watchdog firing.
    """
    from core.designer import engine as designer_engine

    watchdog_fired = threading.Event()
    done = threading.Event()
    errors: list[str] = []
    results: list[tuple[int, float, float]] = []

    def watchdog() -> None:
        if not done.wait(timeout=JOIN_TIMEOUT_S):
            watchdog_fired.set()

    def solver() -> None:
        session = CircuitSession()
        try:
            session.load_path(CIRCUIT_PATH, solve=False)
            for _ in range(100):
                summary = session.solve()
                data = session.get_data()
                results.append(
                    (len(data.buses), summary["total_load_kw"], summary["losses_kw"])
                )
        except BaseException as exc:  # noqa: BLE001 - reported, not swallowed
            errors.append(f"solver: {type(exc).__name__}: {exc}")
        finally:
            done.set()

    watcher = threading.Thread(target=watchdog, name="watchdog", daemon=True)
    watcher.start()
    worker = threading.Thread(target=solver, name="solver")
    worker.start()

    try:
        for _ in range(20):
            assert designer_engine.opendss_version() is not None
    finally:
        _join_or_fail(worker, "solver")

    assert not watchdog_fired.is_set(), (
        f"the solver did not finish within {JOIN_TIMEOUT_S}s - deadlock"
    )
    assert not errors, f"the concurrent solve/import failed: {errors}"
    assert len(results) == 100, f"expected 100 solves, got {len(results)}"

    bad = [
        r for r in results
        if r[0] != EXPECT_BUSES
        or abs(r[1] - EXPECT_LOAD_KW) > 0.05
        or abs(r[2] - EXPECT_LOSSES_KW) > 0.05
    ]
    assert not bad, (
        f"{len(bad)} of 100 solves were not the reference circuit "
        f"(expected {EXPECT_BUSES} buses / {EXPECT_LOAD_KW} kW / {EXPECT_LOSSES_KW} kW); "
        f"first bad: {bad[0]}"
    )