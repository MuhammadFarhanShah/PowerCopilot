"""Compile-from-text tests — docs/CHECKLIST.md step 3 (pre-registered).

Nine tests, one per pre-registered item: the compiled project equals the file-loaded script,
the pre-registered voltages at 1000 kW and 2000 kW, an invalid project that never touches the
engine, a broken script that comes back as one clean message with a documented empty state, no
file written, compiling twice being stable, a warning-only project still compiling, the IEEE
13-bus file path being unchanged, and the engine being untouched by a rejected compile.

opendssdirect is process-global, so every test puts the IEEE 13-bus circuit back afterwards, the
same way tests/test_emitter.py does.
"""
from __future__ import annotations

import os
import tempfile
from pathlib import Path

import opendssdirect as dss
import pytest

from core.builder.emit import emit_script
from core.loader import load_circuit
from core.results import get_bus_results
from core.session import CircuitSession
from tools.compile_demo import broken_project, demo_project
from tools.emit_demo import two_bus_project
from tools.validate_demo import load_kv_warning_project

REPO_ROOT = Path(__file__).resolve().parent.parent
DEMO_DSS = REPO_ROOT / "circuits" / "demo" / "two_bus_emitted.dss"
IEEE13_DSS = REPO_ROOT / "circuits" / "13Bus" / "IEEE13Nodeckt.dss"

#: Pre-registered in docs/CHECKLIST.md step 3.
EXPECTED_LOAD_BUS_PU_1000KW = 0.960857
EXPECTED_SOURCE_BUS_PU_1000KW = 0.992093
EXPECTED_LOAD_BUS_PU_2000KW = 0.910089       # engine; the hand calculation gives 0.910087
EXPECTED_LOAD_BUS_ANGLE_1000KW = -4.484005
TOLERANCE_PU = 1e-5

#: The one line that makes OpenDSS reject the demo script, with its measured message.
BROKEN_SCRIPT_LINE = "New Line.Broken notaprop=1 bus1=SourceBus.1.2.3 bus2=LoadBus.1.2.3"
EXPECTED_BROKEN_MESSAGE = ('Unknown parameter "notaprop" (value "1") for object "Line.broken"')

EXPECTED_INVALID_ERROR = ("[error] INVALID_VALUE: Line 'Line1' length must be a positive "
                          "number (got 0) (subject: Line 'Line1')")


@pytest.fixture(autouse=True)
def restore_engine():
    """Leave the shared engine as the rest of the suite expects to find it."""
    yield
    if IEEE13_DSS.exists():
        load_circuit(IEEE13_DSS)


def _pu(session: CircuitSession, bus: str) -> list[float]:
    """Per-phase voltage magnitudes in pu at a bus, from the live engine."""
    dss.Circuit.SetActiveBus(bus)
    values = [float(value) for value in dss.Bus.puVmagAngle()]
    return values[0::2]



def test_compile_project_matches_the_file_loaded_script():
    """compile_project(demo) emits exactly the committed demo file and solves it identically."""
    assert emit_script(two_bus_project()) == DEMO_DSS.read_text(encoding="utf-8")

    session = CircuitSession()
    session.load_path(DEMO_DSS)
    session.solve()
    from_file = _pu(session, "LoadBus")

    result = session.compile_project(two_bus_project())
    assert result.ok is True
    assert result.errors == []
    assert result.source == "project 'TwoBus'"
    assert result.data is session.get_data()
    session.solve()

    assert _pu(session, "LoadBus") == pytest.approx(from_file, abs=1e-6)
    for magnitude in _pu(session, "LoadBus"):
        assert magnitude == pytest.approx(EXPECTED_LOAD_BUS_PU_1000KW, abs=TOLERANCE_PU)
    for magnitude in _pu(session, "SourceBus"):
        assert magnitude == pytest.approx(EXPECTED_SOURCE_BUS_PU_1000KW, abs=TOLERANCE_PU)


def test_compile_project_at_2000_kw_gives_the_pre_registered_voltage():
    """Doubling the load drops LoadBus to 0.910089 pu, fixed before this code existed."""
    session = CircuitSession()
    assert session.compile_project(demo_project(2000.0)).ok is True
    session.solve()
    for magnitude in _pu(session, "LoadBus"):
        assert magnitude == pytest.approx(EXPECTED_LOAD_BUS_PU_2000KW, abs=TOLERANCE_PU)


def test_invalid_project_returns_exactly_one_error_and_leaves_the_circuit_live():
    """A rejected project is refused BEFORE the engine is touched, so the demo keeps solving."""
    session = CircuitSession()
    assert session.compile_project(two_bus_project()).ok is True
    session.solve()

    result = session.compile_project(broken_project())
    assert result.ok is False
    assert result.errors == [EXPECTED_INVALID_ERROR]
    assert result.data is None
    assert session.is_loaded is True

    session.solve()
    for magnitude in _pu(session, "LoadBus"):
        assert magnitude == pytest.approx(EXPECTED_LOAD_BUS_PU_1000KW, abs=TOLERANCE_PU)
    dss.Circuit.SetActiveBus("LoadBus")
    angles = [float(value) for value in dss.Bus.puVmagAngle()][1::2]
    assert angles[0] == pytest.approx(EXPECTED_LOAD_BUS_ANGLE_1000KW, abs=0.01)


def test_broken_script_returns_a_clean_message_and_an_empty_session():
    """An OpenDSS error is one line, never a traceback, and leaves a defined empty state."""
    session = CircuitSession()
    text = emit_script(two_bus_project()) + BROKEN_SCRIPT_LINE + "\n"
    result = session.compile_script(text)

    assert result.ok is False
    assert result.errors == [EXPECTED_BROKEN_MESSAGE]
    assert result.data is None
    assert session.is_loaded is False
    assert session.errors == [EXPECTED_BROKEN_MESSAGE]
    assert session.warnings == []
    assert list(dss.Circuit.AllElementNames()) == []
    with pytest.raises(RuntimeError, match="No circuit is loaded"):
        session.get_data()
    with pytest.raises(RuntimeError, match="No circuit is loaded"):
        session.solve()


def test_a_stale_unread_engine_error_cannot_fail_a_good_compile():
    """`dss.Error.Description()` is clear-on-read, so an error nobody read is still
    there for the NEXT caller to find - and that caller must not report it as its own.

    The repro this pins: a `.dss` file OpenDSS rejects was opened (the importer used
    to leave the engine's error unread), then Compile was pressed on a script whose
    own every command succeeds. The compile read the leftover message after its first
    command and failed, so nothing the user made could be compiled or solved - while
    files from `circuits/`, which never make the engine error, worked every time.
    """
    dss.Error.UseExceptions(False)
    dss.Text.Command("clear")
    dss.Text.Command(BROKEN_SCRIPT_LINE)   # fails, and nobody reads the message
    # Still pending. Number() reports the code (and resets the CODE to zero) but
    # does NOT consume the description - measured - so this assertion does not
    # repair the state it is asserting on.
    assert dss.Error.Number() != 0, "the fixture left no error pending"

    session = CircuitSession()
    result = session.compile_script(emit_script(two_bus_project()))

    assert result.ok is True, result.errors
    assert result.errors == []
    assert session.is_loaded is True
    assert session.get_data() is not None


def test_compile_script_writes_no_file(tmp_path, monkeypatch):
    """No temp file, no output file, no working-directory change — text only, in memory."""
    monkeypatch.chdir(tmp_path)
    cwd_before = os.getcwd()
    files_before = sorted(path.name for path in tmp_path.iterdir())
    temp_dir = Path(tempfile.gettempdir())
    temp_before = sorted(path.name for path in temp_dir.iterdir())

    session = CircuitSession()
    assert session.compile_project(two_bus_project()).ok is True

    assert os.getcwd() == cwd_before
    assert sorted(path.name for path in tmp_path.iterdir()) == files_before
    assert sorted(path.name for path in temp_dir.iterdir()) == temp_before


def test_compiling_twice_in_a_row_is_stable():
    """The same project compiled twice gives the same circuit and the same numbers."""
    session = CircuitSession()
    first = session.compile_project(two_bus_project())
    first_names = sorted(dss.Circuit.AllElementNames())
    first_summary = session.solve()
    first_pu = _pu(session, "LoadBus")
    first_losses = first_summary["losses_kw"]

    second = session.compile_project(two_bus_project())
    assert second.ok is True
    assert sorted(dss.Circuit.AllElementNames()) == first_names
    # Losses are re-converged by the solver, so they agree to the solver tolerance, not to the
    # last digit; the per-unit voltages do agree to 1e-6 (checked below).
    assert session.solve()["losses_kw"] == pytest.approx(first_losses, abs=1e-3)
    for magnitude in _pu(session, "LoadBus"):
        assert magnitude == pytest.approx(first_pu[0], abs=1e-6)
    assert first.warnings == second.warnings



def test_warning_only_project_still_compiles():
    """Warnings are reported but never block the compile."""
    session = CircuitSession()
    result = session.compile_project(load_kv_warning_project())
    assert result.ok is True
    assert result.errors == []
    assert result.warnings == [
        "[warning] LOAD_KV_MISMATCH: Load 'Load1' kv=13.2 does not match bus 'LoadBus' "
        "base kV 4.16 (subject: Load 'Load1')"]
    assert len(list(dss.Circuit.AllElementNames())) == 3


def test_validation_failure_does_not_touch_the_engine():
    """Not one element changes in the engine when the validator refuses a project."""
    session = CircuitSession()
    assert session.compile_project(two_bus_project()).ok is True
    snapshot = session.circuit_data
    before = sorted(dss.Circuit.AllElementNames())
    before_name = dss.Circuit.Name()

    assert session.compile_project(broken_project()).ok is False

    assert sorted(dss.Circuit.AllElementNames()) == before
    assert dss.Circuit.Name() == before_name
    assert session.circuit_data is snapshot
    assert session.errors == []


def test_load_path_on_ieee13_still_reports_the_pre_registered_extremes():
    """The file path this step did not touch still gives 0.9608 at 611 and 1.0560 at rg60."""
    session = CircuitSession()
    session.load_path(IEEE13_DSS)
    session.solve()
    data = session.get_data()
    assert len(data.buses) == 16

    lowest = min(data.buses, key=lambda bus: bus.voltage_pu_min)
    highest = max(data.buses, key=lambda bus: bus.voltage_pu_max)
    assert lowest.name.lower() == "611"
    assert highest.name.lower() == "rg60"
    assert lowest.voltage_pu_min == pytest.approx(0.9608, abs=1e-4)
    assert highest.voltage_pu_max == pytest.approx(1.0560, abs=1e-4)
