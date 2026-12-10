# ROADMAP step 1 - the explicit source impedance, and the two mistakes around it.
#
# The ported tests do not cover this: core/designer/compiler.py gained the ability to emit
# a source's own r1/x1/r0/x0 instead of an MVA rating, which is a change to OUR tree, not
# a port of the designer's.
from core.designer.compiler import SOURCE_Z_KEYS, compile_circuit
from core.designer.model import Circuit, CircuitEdge, CircuitNode
from core.designer.validate import validate


def source_circuit(**source_params) -> Circuit:
    """Source -> busbar -> line -> busbar -> load: the smallest thing with a source."""
    params = {"name": "SRC", "basekv": 4.16, "pu": 1.0, "phases": 3}
    params.update(source_params)
    return Circuit.model_validate({
        "name": "ZTest",
        "nodes": [
            {"id": "src", "type": "vsource", "params": params},
            {"id": "bs", "type": "busbar", "params": {"name": "SourceBus", "basekv": 4.16}},
            {"id": "bl", "type": "busbar", "params": {"name": "LoadBus", "basekv": 4.16}},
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


def circuit_line(circuit: Circuit) -> str:
    """The `new circuit...` command, lowercased."""
    return next(c for c in compile_circuit(circuit).commands
                if c.lower().startswith("new circuit"))


def codes(issues) -> list[str]:
    return [i.code for i in issues]


# --- emission ---------------------------------------------------------------

def test_the_z_keys_are_known_in_emission_order():
    assert SOURCE_Z_KEYS == ("r1", "x1", "r0", "x0")


def test_an_explicit_impedance_is_emitted_on_the_circuit():
    line = circuit_line(source_circuit(r1=0.1, x1=0.5, r0=0.1, x0=0.5))
    assert "r1=0.1" in line and "x1=0.5" in line
    assert "r0=0.1" in line and "x0=0.5" in line


def test_an_explicit_impedance_replaces_the_mva_rating_rather_than_joining_it():
    """One source of truth. OpenDSS ignores the rating once r1/x1 are set, so emitting
    both would leave a reader unable to tell which number is in force."""
    line = circuit_line(source_circuit(r1=0.1, x1=0.5, r0=0.1, x0=0.5,
                                       mvasc3=2000, mvasc1=2100))
    assert "r1=0.1" in line
    assert "mvasc3" not in line and "mvasc1" not in line


def test_the_mva_rating_is_still_emitted_when_no_impedance_is_given():
    """The ported behaviour, unchanged for every drawing that relied on it."""
    line = circuit_line(source_circuit(mvasc3=2000, mvasc1=2100))
    assert "mvasc3=2000" in line and "mvasc1=2100" in line
    assert "r1=" not in line and "x1=" not in line


def test_zero_sequence_is_omitted_unless_given():
    """OpenDSS copies r1/x1 into r0/x0 when they are absent, which is what a balanced
    source wants; staying quiet keeps numbers nobody typed out of the file."""
    line = circuit_line(source_circuit(r1=0.1, x1=0.5))
    assert "r1=0.1" in line and "x1=0.5" in line
    assert "r0=" not in line and "x0=" not in line


def test_only_r1_and_x1_count_as_an_impedance():
    """r0/x0 alone describe a zero-sequence impedance with no positive-sequence one,
    which is not a source specification and must not switch the emitter over."""
    line = circuit_line(source_circuit(r0=0.1, x0=0.5, mvasc3=2000, mvasc1=2100))
    assert "mvasc3=2000" in line
    assert "r0=" not in line


def test_a_second_source_carries_its_own_impedance():
    """Extra sources are `new vsource.X`, not the circuit, and must be emitted the
    same way rather than inheriting the first source's spelling."""
    circuit = source_circuit(r1=0.1, x1=0.5, r0=0.1, x0=0.5)
    circuit.nodes.append(CircuitNode(
        id="src2", type="vsource",
        params={"name": "SRC2", "basekv": 4.16, "phases": 3,
                "r1": 0.2, "x1": 0.9, "r0": 0.2, "x0": 0.9}))
    circuit.edges.append(CircuitEdge(
        id="w3", type="wire", source="src2", sourceHandle="t1",
        target="bl", targetHandle="b3"))
    cmds = "\n".join(compile_circuit(circuit).commands).lower()
    assert "new vsource.src2" in cmds
    extra = cmds.split("new vsource.src2")[1].splitlines()[0]
    assert "r1=0.2" in extra and "x1=0.9" in extra
    assert "mvasc3" not in extra
# --- validation -------------------------------------------------------------

def test_a_half_stated_impedance_is_an_error():
    """r1 without x1 compiles fine and silently inherits the other half, which reads
    as a deliberate setting and is not one."""
    issues = validate(source_circuit(r1=0.1))
    assert "incomplete-source-impedance" in codes(issues)
    error = next(i for i in issues if i.code == "incomplete-source-impedance")
    assert error.severity == "error"
    assert error.nodeId == "src"
    assert "SRC" in error.message


def test_the_other_half_is_an_error_too():
    assert "incomplete-source-impedance" in codes(validate(source_circuit(x1=0.5)))


def test_a_half_stated_zero_sequence_is_also_an_error():
    assert "incomplete-source-impedance" in codes(
        validate(source_circuit(r1=0.1, x1=0.5, r0=0.1)))


def test_a_source_with_neither_impedance_nor_rating_warns():
    """It falls back to the compiler's 2000 MVA default, which is near-ideal, so the
    source bus reads 1.0000 pu and the voltage drop the overlay exists to show is
    gone. A warning, not an error: an ideal source is a legitimate modelling choice."""
    issues = validate(source_circuit())
    assert "source-impedance-defaulted" in codes(issues)
    warned = next(i for i in issues if i.code == "source-impedance-defaulted")
    assert warned.severity == "warning"
    assert warned.nodeId == "src"


def test_stating_the_mva_rating_is_enough_to_silence_that_warning():
    assert "source-impedance-defaulted" not in codes(
        validate(source_circuit(mvasc3=2000)))


def test_a_complete_impedance_says_nothing():
    issues = validate(source_circuit(r1=0.1, x1=0.5, r0=0.1, x0=0.5))
    assert not [c for c in codes(issues)
                if c in ("incomplete-source-impedance", "source-impedance-defaulted")]


def test_a_bare_zero_sequence_alone_does_not_silence_the_warning():
    """r0/x0 with no r1/x1 leaves the source still on the MVA default."""
    assert "source-impedance-defaulted" in codes(
        validate(source_circuit(r0=0.1, x0=0.5)))


def test_a_junk_value_reads_as_absent_rather_than_raising():
    """The validator must produce an Issue, never an exception, whatever the field
    holds -- a drawing is user input."""
    assert "source-impedance-defaulted" in codes(
        validate(source_circuit(r1="banana")))


def test_validation_is_a_separate_gate_from_emission():
    """The compiler emits and the validator judges; `CircuitSession.compile_project`
    runs the validator first and only then emits, so a drawing that trips the error
    is stopped before anything reaches the engine. Neither outcome stops
    `compile_circuit` itself from producing text -- that is the design, and asserting
    otherwise here would be asserting a second validation path that must not exist.
    """
    broken = source_circuit(r1=0.1)
    assert any(i.severity == "error" and i.code == "incomplete-source-impedance"
               for i in validate(broken))
    # Emitting still works; validation is what refuses to hand it over.
    assert circuit_line(broken)

    chosen = source_circuit()
    assert [i.severity for i in validate(chosen)
            if i.code == "source-impedance-defaulted"] == ["warning"]
    assert not [i for i in compile_circuit(chosen).issues if i.severity == "error"]