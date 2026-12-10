"""Structural smoke tests, ported from opendss-designer tests/test_solve_smoke.py.

DROPPED (2 of 4), listed here rather than left to a silent skip:
  * test_solve_converges        - needs engine.solve() (core/designer/engine.py, not ported;
                                   engine access is CircuitSession's job, core/session.py)
  * test_open_breaker_dead_ends_load - same reason
Both are deliberately NOT rewritten against CircuitSession in this step: doing so would be a new
test of the solver, not a port of a designer test, and the equivalent ground truth is already
covered by tests/test_compile.py and tests/test_designer_hand_calc.py.
"""
from core.designer.validate import validate


def test_validate_clean(substation_circuit):
    issues = validate(substation_circuit)
    assert not [i for i in issues if i.severity == "error"], issues


def test_validate_flags_unconnected():
    from core.designer.model import Circuit, CircuitNode
    c = Circuit(nodes=[CircuitNode(id="s", type="vsource", params={"basekv": 12.47}),
                       CircuitNode(id="l", type="load", params={"kv": 12.47})])
    issues = validate(c)
    assert any(i.code == "unconnected-terminal" for i in issues)
