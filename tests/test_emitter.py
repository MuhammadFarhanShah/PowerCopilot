"""Emitter tests — docs/CHECKLIST.md step 1.

Three things must hold: the same circuit emits byte-identical text, the emitted
script really solves in OpenDSS to the hand-calculated voltage, and node lists
and phases come out right on both a 3-phase and a 1-phase circuit.

The circuit itself is imported from tools/emit_demo.py, so the demo the user
opens and the circuit asserted here are one single definition.
"""
from __future__ import annotations

import os
from pathlib import Path

import opendssdirect as dss
import pytest

from core.builder.emit import emit_script
from core.builder.model import CircuitProject
from core.loader import load_circuit
from tools.emit_demo import two_bus_project

REPO_ROOT = Path(__file__).resolve().parent.parent
DEMO_DSS = REPO_ROOT / "circuits" / "demo" / "two_bus_emitted.dss"
IEEE13_DSS = REPO_ROOT / "circuits" / "13Bus" / "IEEE13Nodeckt.dss"

#: Hand calculation, docs/CHECKLIST.md step 1 (exact value 0.960856 pu).
EXPECTED_LOAD_BUS_PU = 0.960856
EXPECTED_SOURCE_BUS_PU = 0.992093
EXPECTED_LOAD_BUS_ANGLE_DEG = -4.484
TOLERANCE_PU = 1e-3


@pytest.fixture(autouse=True)
def restore_engine():
    """Leave the shared engine as the rest of the suite expects to find it.

    opendssdirect is process-global, so a test that compiles its own circuit must
    not leave that circuit in place for whatever runs next.
    """
    yield
    if IEEE13_DSS.exists():
        load_circuit(IEEE13_DSS)


def compile_script(script: str, directory: Path) -> None:
    """Compile script text the way the application compiles a file."""
    path = directory / "script.dss"
    path.write_text(script, encoding="utf-8", newline="\n")
    saved_cwd = os.getcwd()
    try:
        os.chdir(directory)
        dss.Basic.ClearAll()
        dss.Basic.AllowChangeDir(True)
        dss.Error.UseExceptions(False)
        dss.Text.Command(f'compile "{path}"')
    finally:
        os.chdir(saved_cwd)


def bus_magnitudes_pu(bus_name: str) -> list[float]:
    """Per-phase per-unit voltage magnitudes at a bus."""
    dss.Circuit.SetActiveBus(bus_name)
    values = dss.Bus.puVmagAngle()
    return [float(values[index]) for index in range(0, len(values), 2)]


def bus_angles_deg(bus_name: str) -> list[float]:
    """Per-phase voltage angles in degrees at a bus."""
    dss.Circuit.SetActiveBus(bus_name)
    values = dss.Bus.puVmagAngle()
    return [float(values[index]) for index in range(1, len(values), 2)]


def test_emitting_twice_is_byte_identical():
    """The text depends only on the model, never on when it was emitted."""
    project = two_bus_project()
    assert emit_script(project) == emit_script(project)
    assert emit_script(project) == emit_script(two_bus_project())
    text = emit_script(project)
    assert "\r" not in text
    assert text.endswith("\n")


def test_emitted_script_solves_to_the_preregistered_voltage(tmp_path):
    """The 2-bus circuit solves to the voltage calculated by hand in the checklist."""
    compile_script(emit_script(two_bus_project()), tmp_path)
    assert dss.Error.Description() == ""
    dss.Solution.Solve()
    assert bool(dss.Solution.Converged()) is True

    elements = [name.lower() for name in dss.Circuit.AllElementNames()]
    assert "vsource.source" in elements
    assert "line.line1" in elements
    assert "load.load1" in elements

    load_bus = bus_magnitudes_pu("LoadBus")
    assert len(load_bus) == 3, "expected three phases at LoadBus"
    for magnitude in load_bus:
        assert magnitude == pytest.approx(EXPECTED_LOAD_BUS_PU, abs=TOLERANCE_PU)

    # Phase A is the one derived by hand in the checklist; B and C are the same
    # phasor one and two positive-sequence rotations behind.
    angles = bus_angles_deg("LoadBus")
    assert angles[0] == pytest.approx(EXPECTED_LOAD_BUS_ANGLE_DEG, abs=0.05)
    assert angles[1] == pytest.approx(angles[0] - 120.0, abs=0.05)
    assert angles[2] == pytest.approx(angles[0] + 120.0, abs=0.05)

    for magnitude in bus_magnitudes_pu("SourceBus"):
        assert magnitude == pytest.approx(EXPECTED_SOURCE_BUS_PU, abs=TOLERANCE_PU)


def test_node_lists_and_phases_are_emitted(tmp_path):
    """Terminals carry their node lists, and phases reach OpenDSS unchanged."""
    script = emit_script(two_bus_project())
    assert "bus1=SourceBus.1.2.3" in script
    assert "bus2=LoadBus.1.2.3" in script
    assert "phases=3" in script

    compile_script(script, tmp_path)
    dss.Solution.Solve()
    dss.Circuit.SetActiveElement("Line.Line1")
    assert int(dss.CktElement.NumPhases()) == 3
    assert [name.lower() for name in dss.CktElement.BusNames()] == [
        "sourcebus.1.2.3", "loadbus.1.2.3"]
    dss.Circuit.SetActiveElement("Load.Load1")
    assert int(dss.CktElement.NumPhases()) == 3

    # A single-phase circuit, where the node list is one node and matters most.
    single = CircuitProject(name="OnePh")
    single.add_bus("SourceBus", base_kv=2.4, phases=1)
    single.add_bus("LoadBus", base_kv=2.4, phases=1)
    single.set_source(bus="SourceBus", base_kv=2.4, r1=0.1, x1=0.5, r0=0.1, x0=0.5,
                      phases=1)
    single.add_line("Line1", "SourceBus", "LoadBus", r1=0.5, x1=0.8, r0=0.5, x0=0.8,
                    length=1.0, phases=1)
    single.add_load("Load1", bus="LoadBus", kv=2.4, kw=100.0, kvar=0.0, vminpu=0.8,
                    vmaxpu=1.2, phases=1)
    text = emit_script(single)
    assert "phases=1 bus1=SourceBus.1" in text
    assert "bus2=LoadBus.1" in text

    compile_script(text, tmp_path)
    dss.Solution.Solve()
    dss.Circuit.SetActiveElement("Line.Line1")
    assert int(dss.CktElement.NumPhases()) == 1
    assert [name.lower() for name in dss.CktElement.BusNames()] == [
        "sourcebus.1", "loadbus.1"]
    dss.Circuit.SetActiveElement("Load.Load1")
    assert [name.lower() for name in dss.CktElement.BusNames()] == ["loadbus.1"]


def test_demo_file_matches_the_emitter():
    """The committed demo file is exactly what the emitter produces today."""
    assert DEMO_DSS.exists(), "generate it with tools/emit_demo.py"
    on_disk = DEMO_DSS.read_bytes().decode("utf-8").replace("\r\n", "\n")
    assert on_disk == emit_script(two_bus_project())


def test_element_naming_an_unknown_bus_is_an_error():
    """The emitter never invents a bus for an element it cannot resolve."""
    project = CircuitProject(name="Broken")
    project.add_bus("SourceBus", base_kv=4.16)
    project.add_line("Line1", "SourceBus", "Missing", r1=0.5, x1=0.8, r0=0.5, x0=0.8,
                     length=1.0)
    with pytest.raises(ValueError, match="unknown bus 'Missing'"):
        emit_script(project)
