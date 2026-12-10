"""Independent hand-calculation check for the ported designer backend.

tests/test_emitter.py proves the OLD by-name model (core/builder/) emits text that
solves to the voltage calculated by hand in docs/CHECKLIST.md step 1. This file
proves the NEW ported designer model (core/designer/) does the same, so the two
drawing models are held to the SAME independent number rather than to each other.

The circuit is the one tools/emit_demo.py defines: Vsource 4.16 kV / pu 1.0 with
explicit internal impedance R1=0.1 X1=0.5 ohm, one 1-mile line (r1=0.5 x1=0.8
ohm/mi, no capacitance) to LoadBus, and a 1000 kW / 0 kvar constant-power load
(model=1, vminpu=0.8).

Expected, hand-calculated, tolerance 1e-3 pu:
    LoadBus   0.960856 pu
    SourceBus 0.992093 pu
    LoadBus phase A angle -4.484 deg, B and C one and two rotations behind.

ROADMAP step 1 closed this gap: the source now states its impedance in the model
(SOURCE_IMPEDANCE below) and the compiler emits it, so nothing is appended by hand any
more. What the gap cost while it was open, kept because it is the number the second
test asserts against: without the impedance the source falls back to the compiler's
2000 MVA default, which is near-ideal, and LoadBus reads 0.968895 pu and SourceBus
0.999851 pu -- the main test would have missed by 0.008 pu, eight times the tolerance.
"""
from __future__ import annotations

from pathlib import Path

import opendssdirect as dss
import pytest

from core.designer.compiler import compile_circuit
from core.designer.model import Circuit
from core.loader import load_circuit
from core.session import CircuitSession

REPO_ROOT = Path(__file__).resolve().parent.parent
IEEE13_DSS = REPO_ROOT / "circuits" / "13Bus" / "IEEE13Nodeckt.dss"

#: Pre-registered in docs/CHECKLIST.md step 1, asserted by tests/test_emitter.py.
#: Repeated here verbatim rather than imported: if that file's numbers change,
#: these must be changed deliberately, not dragged along.
EXPECTED_LOAD_BUS_PU = 0.960856
EXPECTED_SOURCE_BUS_PU = 0.992093
EXPECTED_LOAD_BUS_ANGLE_DEG = -4.484
TOLERANCE_PU = 1e-3
TOLERANCE_DEG = 0.05

#: The checklist's source states its internal impedance explicitly, and ROADMAP step 1
#: gave the model somewhere to put it. This used to be appended to the compiled text
#: by hand, because the ported model had nowhere to say it.
SOURCE_IMPEDANCE = {"r1": 0.1, "x1": 0.5, "r0": 0.1, "x0": 0.5}


@pytest.fixture(autouse=True)
def restore_engine():
    """Leave the shared engine as the rest of the suite expects to find it.

    opendssdirect is process-global, so a test that compiles its own circuit must
    not leave that circuit in place for whatever runs next. Same fixture, same
    reason, as tests/test_emitter.py.
    """
    yield
    if IEEE13_DSS.exists():
        load_circuit(IEEE13_DSS)


def two_bus_circuit(source_extra: dict | None = None) -> Circuit:
    """The pre-registered 2-bus circuit, drawn the designer's way.

    Same electrical circuit as tools/emit_demo.py, expressed as terminals and
    edges instead of bus names: a source wired to a busbar, a line to a second
    busbar, and a load wired off it. The busbars are what give the buses their
    names -- the designer's connectivity pass derives every bus name from the
    terminals that meet there, so without them the buses would be ``bus_1`` and
    ``bus_2``.

    ``source_extra`` overrides the source's params. Passing ``{}`` for a source
    with no impedance and no MVA rating is how the second test below builds the
    near-ideal source it needs.
    """
    source_params = {"name": "SRC", "basekv": 4.16, "pu": 1.0, "phases": 3,
                     "mvasc3": 2000, "mvasc1": 2100}
    source_params.update(source_extra if source_extra is not None else SOURCE_IMPEDANCE)
    return Circuit.model_validate({
        "name": "TwoBus",
        "nodes": [
            {"id": "src", "type": "vsource", "params": source_params},
            {"id": "bs", "type": "busbar", "params": {
                "name": "SourceBus", "basekv": 4.16}},
            {"id": "bl", "type": "busbar", "params": {
                "name": "LoadBus", "basekv": 4.16}},
            {"id": "ld", "type": "load", "params": {
                "name": "LOAD1", "kv": 4.16, "kw": 1000, "pf": 1.0,
                "phases": 3, "conn": "wye", "model": 1, "vminpu": 0.8}},
        ],
        "edges": [
            {"id": "w1", "type": "wire", "source": "src", "sourceHandle": "t1",
             "target": "bs", "targetHandle": "b0"},
            {"id": "ln1", "type": "line", "source": "bs", "sourceHandle": "c0",
             "target": "bl", "targetHandle": "b0", "params": {
                 "name": "LINE1", "length": 1, "units": "mi",
                 "r1": 0.5, "x1": 0.8, "r0": 0.5, "x0": 0.8,
                 "normamps": 600, "phases": 3}},
            {"id": "w2", "type": "wire", "source": "bl", "sourceHandle": "c0",
             "target": "ld", "targetHandle": "t1"},
        ],
    })


def bus_voltages(bus_name: str) -> tuple[list[float], list[float]]:
    """Per-phase (magnitudes, angles) in pu and degrees at a bus."""
    dss.Circuit.SetActiveBus(bus_name)
    values = dss.Bus.puVmagAngle()
    magnitudes = [float(values[i]) for i in range(0, len(values), 2)]
    angles = [float(values[i]) for i in range(1, len(values), 2)]
    return magnitudes, angles



def test_the_ported_designer_model_solves_to_the_preregistered_voltage():
    """The designer's circuit solves to the hand-calculated voltage in the checklist.

    Compiled by core/designer/compiler.py and solved by the single solver in
    CircuitSession (core/session.py) -- core/designer/ itself never touches the
    engine.
    """
    circuit = two_bus_circuit()

    result = compile_circuit(circuit)
    assert not [i for i in result.issues if i.severity == "error"], \
        [(i.code, i.message) for i in result.issues]
    script = "\n".join(result.commands) + "\n"

    session = CircuitSession()
    compiled = session.compile_script(script)
    assert compiled.ok, compiled.errors
    assert dss.Error.Description() == ""
    session.solve()
    assert bool(dss.Solution.Converged()) is True

    elements = [name.lower() for name in dss.Circuit.AllElementNames()]
    assert "vsource.source" in elements
    assert "line.line1" in elements
    assert "load.load1" in elements

    load_magnitudes, load_angles = bus_voltages("LoadBus")
    assert len(load_magnitudes) == 3, "expected three phases at LoadBus"
    for magnitude in load_magnitudes:
        assert magnitude == pytest.approx(EXPECTED_LOAD_BUS_PU, abs=TOLERANCE_PU)

    # Phase A is the one derived by hand in the checklist; B and C are the same
    # phasor one and two positive-sequence rotations behind.
    assert load_angles[0] == pytest.approx(EXPECTED_LOAD_BUS_ANGLE_DEG, abs=TOLERANCE_DEG)
    assert load_angles[1] == pytest.approx(load_angles[0] - 120.0, abs=TOLERANCE_DEG)
    assert load_angles[2] == pytest.approx(load_angles[0] + 120.0, abs=TOLERANCE_DEG)

    source_magnitudes, _ = bus_voltages("SourceBus")
    assert len(source_magnitudes) == 3
    for magnitude in source_magnitudes:
        assert magnitude == pytest.approx(EXPECTED_SOURCE_BUS_PU, abs=TOLERANCE_PU)


def test_the_check_is_actually_sensitive_to_the_source_impedance():
    """Guard the guard: the numbers must depend on the hand-calculated circuit.

    A source that states no impedance and no MVA rating falls back to the
    compiler's 2000 MVA default, which is near-ideal: the load bus then sits at
    0.968895 pu -- 0.008 above the hand-calculated value, eight times the
    tolerance. This test builds exactly that source and asserts the main test
    WOULD fail on it. If it ever fails, the hand-calculation check above has
    stopped being able to fail and the whole file means nothing.
    """
    near_ideal = two_bus_circuit(source_extra={"mvasc3": None, "mvasc1": None})
    result = compile_circuit(near_ideal)
    session = CircuitSession()
    compiled = session.compile_script("\n".join(result.commands))
    assert compiled.ok, compiled.errors
    session.solve()
    assert bool(dss.Solution.Converged()) is True

    magnitudes, _ = bus_voltages("LoadBus")
    assert abs(magnitudes[0] - EXPECTED_LOAD_BUS_PU) > TOLERANCE_PU, (
        "the source impedance no longer changes the answer; the main test is no "
        "longer testing the hand calculation")
