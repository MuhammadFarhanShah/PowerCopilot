"""Line codes: a conductor library that travels with the circuit.

Ported from opendss-designer tests/test_line_codes.py.

DROPPED (6 of 11), listed here rather than left to a silent skip. All six read a
.dss file back in, which is core/importer.py, not ported in this step:
  * test_export_import_keeps_the_matrix
  * test_import_reads_a_code_written_as_sequence_values_as_its_matrix
  * test_import_keeps_a_lines_own_sequence_values_and_capacitance
  * test_import_gives_a_matrix_line_a_code_of_its_own
  * test_import_shares_one_code_between_lines_on_the_same_geometry  (also needs engine.solve())
  * test_unused_codes_are_left_out_with_a_note
The five kept tests pin the emission and validation side, which is what the compiler owns.
"""
from __future__ import annotations

from core.designer.compiler import compile_circuit
from core.designer.model import Circuit, CircuitEdge, CircuitNode, LineCodeSpec
from core.designer.validate import validate

MTX601 = LineCodeSpec(
    nphases=3, units="mi",
    rmatrix=[[0.3465, 0.1560, 0.1580], [0.1560, 0.3375, 0.1535], [0.1580, 0.1535, 0.3414]],
    xmatrix=[[1.0179, 0.5017, 0.4236], [0.5017, 1.0478, 0.3849], [0.4236, 0.3849, 1.0348]],
    normamps=530, source="typed in")


def two_bus(line_params: dict, codes: dict[str, LineCodeSpec]) -> Circuit:
    return Circuit(
        name="lc",
        nodes=[
            CircuitNode(id="src", type="vsource",
                        params={"name": "src", "basekv": 4.16, "pu": 1.0, "phases": 3}),
            CircuitNode(id="ld", type="load",
                        params={"name": "ld", "kv": 4.16, "kw": 500, "pf": 0.9,
                                "phases": 3, "conn": "wye", "model": 1}),
        ],
        edges=[CircuitEdge(id="ln", type="line", source="src", sourceHandle="t1",
                           target="ld", targetHandle="t1", params=line_params)],
        lineCodes=codes)


def commands(circuit: Circuit) -> str:
    res = compile_circuit(circuit)
    assert not [i for i in res.issues if i.severity == "error"], res.issues
    return "\n".join(res.commands).lower()


def test_matrix_code_is_emitted_lower_triangular_and_referenced():
    c = two_bus({"name": "l1", "linecode": "mtx601", "length": 2000, "units": "ft",
                 "phases": 3}, {"mtx601": MTX601})
    text = commands(c)
    assert ("new linecode.mtx601 nphases=3 units=mi "
            "rmatrix=[0.3465 | 0.156 0.3375 | 0.158 0.1535 0.3414] "
            "xmatrix=[1.0179 | 0.5017 1.0478 | 0.4236 0.3849 1.0348] normamps=530") in text
    line = next(l for l in text.splitlines() if l.startswith("new line.l1 "))
    assert "linecode=mtx601" in line
    assert "r1=" not in line
    # The line's own rating is absent, so the code's applies: no default
    # warning and no normamps on the line.
    assert "normamps" not in line
    assert not [i for i in compile_circuit(c).issues if i.code == "default-rating"]


def test_sequence_code_emits_sequence_values():
    code = LineCodeSpec(nphases=3, units="km", r1=0.12, x1=0.38, r0=0.4, x0=1.2, c1=9.0, c0=3.0)
    text = commands(two_bus({"name": "l1", "linecode": "seq", "length": 1, "units": "km",
                             "phases": 3}, {"seq": code}))
    assert "new linecode.seq nphases=3 units=km r1=0.12 x1=0.38 r0=0.4 x0=1.2 c1=9 c0=3" in text


def test_a_code_name_the_circuit_does_not_hold_falls_back_to_the_line_values():
    """A conductor preset from linecodes.csv is also a `linecode` tag; its
    values are stamped on the line, so the line compiles from them."""
    text = commands(two_bus({"name": "l1", "linecode": "acsr_336", "r1": 0.19, "x1": 0.39,
                             "r0": 0.5, "x0": 1.3, "length": 1, "units": "km", "phases": 3,
                             "normamps": 530}, {}))
    assert "new linecode." not in text
    assert "r1=0.19 x1=0.39 r0=0.5 x0=1.3" in text


def test_incomplete_code_is_refused_not_emitted_with_defaults():
    bad = LineCodeSpec(nphases=3, units="km", rmatrix=[[0.1, 0.0], [0.0, 0.1]],
                       xmatrix=[[0.3, 0.0], [0.0, 0.3]])
    res = compile_circuit(two_bus({"name": "l1", "linecode": "bad", "phases": 3,
                                   "r1": 0.1, "x1": 0.3, "r0": 0.3, "x0": 0.9}, {"bad": bad}))
    assert [i for i in res.issues if i.code == "bad-linecode"]
    assert "new linecode." not in "\n".join(res.commands).lower()


def test_phase_count_mismatch_is_a_validation_error():
    c = two_bus({"name": "l1", "linecode": "mtx601", "phases": 1, "length": 1, "units": "mi"},
                {"mtx601": MTX601})
    codes = [i.code for i in validate(c)]
    assert "linecode-phases" in codes

