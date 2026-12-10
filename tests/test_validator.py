"""Validator tests — docs/CHECKLIST.md step 2 (pre-registered before the validator was written).

One test per rule, each asserting that the whole Issue list equals exactly that rule's issues, so
a rule test also proves nothing else fired. The pinned demo circuit returns zero issues, a
deliberately messy project returns all nine of its issues in the pre-registered order, and garbage
input never raises.

The circuits that the user's manual guide uses (the demo plus five broken ones) are imported from
tools/validate_demo.py, so the demo the user reads and the circuits asserted here are one single
definition.
"""
from __future__ import annotations

from core.builder.model import CircuitProject
from core.builder.validate import Issue, has_errors, validate
from tools.emit_demo import two_bus_project
from tools.validate_demo import (
    duplicate_name_project,
    island_project,
    kv_mismatch_project,
    load_kv_warning_project,
    no_source_project,
)

# --- the shared parameter set (same values as the step-1 circuit), used by the test-only circuits


def _valid_like(name: str) -> CircuitProject:
    """The demo's shape: SourceBus and LoadBus at 4.16 kV, a source, one line, one load."""
    project = CircuitProject(name=name)
    project.add_bus("SourceBus", base_kv=4.16)
    project.add_bus("LoadBus", base_kv=4.16)
    project.set_source(bus="SourceBus", base_kv=4.16, r1=0.1, x1=0.5, r0=0.1, x0=0.5)
    project.add_line("Line1", bus1="SourceBus", bus2="LoadBus", r1=0.5, x1=0.8, r0=0.5,
                     x0=0.8, length=1.0, units="mi", phases=3)
    project.add_load("Load1", bus="LoadBus", kv=4.16, kw=1000.0, kvar=0.0, vminpu=0.8,
                     vmaxpu=1.2)
    return project


def _unknown_bus_project() -> CircuitProject:
    project = _valid_like("UnknownBus")
    project.lines[0].bus2 = "Ghost"
    project.add_line("Line2", bus1="SourceBus", bus2="LoadBus", r1=0.5, x1=0.8, r0=0.5,
                     x0=0.8, length=1.0, units="mi", phases=3)
    return project


def _duplicate_bus_project() -> CircuitProject:
    project = _valid_like("DuplicateBus")
    project.add_bus("loadbus", base_kv=4.16)
    project.add_line("Line2", bus1="loadbus", bus2="LoadBus", r1=0.5, x1=0.8, r0=0.5, x0=0.8,
                     length=1.0, units="mi", phases=3)
    return project


def _invalid_value_project() -> CircuitProject:
    project = _valid_like("InvalidValue")
    project.lines[0].length = 0.0
    project.lines[0].r1 = None
    project.loads[0].kw = -50.0
    return project


def _phase_mismatch_project() -> CircuitProject:
    project = CircuitProject(name="PhaseMismatch")
    project.add_bus("SourceBus", base_kv=4.16)
    project.add_bus("LoadBus", base_kv=4.16, phases=3, nodes=(1, 4))
    project.set_source(bus="SourceBus", base_kv=4.16, r1=0.1, x1=0.5, r0=0.1, x0=0.5)
    project.add_line("Line1", bus1="SourceBus", bus2="LoadBus", r1=0.5, x1=0.8, r0=0.5,
                     x0=0.8, length=1.0, units="mi", phases=3)
    project.add_load("Load1", bus="LoadBus", kv=4.16, kw=1000.0, kvar=0.0, vminpu=0.8,
                     vmaxpu=1.2, phases=2)
    return project


def _no_loads_project() -> CircuitProject:
    project = _valid_like("NoLoads")
    project.loads.clear()
    return project


def _self_loop_project() -> CircuitProject:
    project = _valid_like("SelfLoop")
    project.add_line("Line2", bus1="LoadBus", bus2="LoadBus", r1=0.5, x1=0.8, r0=0.5, x0=0.8,
                     length=1.0, units="mi", phases=3)
    return project


def _messy_project() -> CircuitProject:
    project = CircuitProject(name="Messy")
    project.add_bus("SourceBus", base_kv=4.16)
    project.add_bus("LoadBus", base_kv=13.8)
    project.add_bus("loadbus", base_kv=13.8)
    project.add_bus("OrphanBus", base_kv=4.16)
    project.set_source(bus="SourceBus", base_kv=4.16, r1=0.1, x1=0.5, r0=0.1, x0=0.5)
    project.add_line("Line1", bus1="SourceBus", bus2="LoadBus", r1=0.5, x1=0.8, r0=0.5,
                     x0=0.8, length=0.0, units="mi", phases=3)
    project.add_line("LINE1", bus1="SourceBus", bus2="LoadBus", r1=0.5, x1=0.8, r0=0.5,
                     x0=0.8, length=1.0, units="mi", phases=3)
    project.add_line("Line2", bus1="SourceBus", bus2="Ghost", r1=0.5, x1=0.8, r0=0.5,
                     x0=0.8, length=1.0, units="mi", phases=3)
    project.add_load("Load1", bus="LoadBus", kv=4.16, kw=1000.0, kvar=0.0, vminpu=0.8,
                     vmaxpu=1.2)
    return project



# --- the expected issues, pre-registered in docs/CHECKLIST.md step 2


def _error(code: str, message: str, subject: str) -> Issue:
    return Issue("error", code, message, subject)


def _warning(code: str, message: str, subject: str) -> Issue:
    return Issue("warning", code, message, subject)


MESSY_EXPECTED = [
    _error("UNKNOWN_BUS",
           "Line 'Line2' names unknown bus 'Ghost'; add it with add_bus() first", "Line 'Line2'"),
    _error("ISLAND", "bus 'loadbus' is not reachable from the source", "Bus 'loadbus'"),
    _error("ISLAND", "bus 'OrphanBus' is not reachable from the source", "Bus 'OrphanBus'"),
    _error("DUPLICATE_BUS",
           "duplicate bus name 'loadbus'; OpenDSS matches bus names case-insensitively",
           "Bus 'loadbus'"),
    _error("DUPLICATE_ELEMENT",
           "duplicate line name 'LINE1'; OpenDSS matches element names case-insensitively",
           "Line 'LINE1'"),
    _error("BASE_KV_MISMATCH",
           "Line 'Line1' connects buses at different base kV (4.16 vs 13.8); use a Transformer, "
           "which is not available yet", "Line 'Line1'"),
    _error("BASE_KV_MISMATCH",
           "Line 'LINE1' connects buses at different base kV (4.16 vs 13.8); use a Transformer, "
           "which is not available yet", "Line 'LINE1'"),
    _error("INVALID_VALUE", "Line 'Line1' length must be a positive number (got 0)",
           "Line 'Line1'"),
    _warning("LOAD_KV_MISMATCH",
             "Load 'Load1' kv=4.16 does not match bus 'LoadBus' base kV 13.8", "Load 'Load1'"),
]


# --- the tests


def test_valid_demo_has_zero_issues():
    """The pinned step-1 circuit is electrically and structurally sound."""
    assert validate(two_bus_project()) == []
    assert has_errors(validate(two_bus_project())) is False


def test_rule1_no_source():
    assert validate(no_source_project()) == [
        _error("NO_SOURCE", "project 'NoSource' has no source", "NoSource")]


def test_rule2_unknown_bus():
    assert validate(_unknown_bus_project()) == [
        _error("UNKNOWN_BUS",
               "Line 'Line1' names unknown bus 'Ghost'; add it with add_bus() first",
               "Line 'Line1'")]


def test_rule3_island():
    assert validate(island_project()) == [
        _error("ISLAND", "bus 'OrphanBus' is not reachable from the source", "Bus 'OrphanBus'")]


def test_rule4_duplicate_bus_name():
    assert validate(_duplicate_bus_project()) == [
        _error("DUPLICATE_BUS",
               "duplicate bus name 'loadbus'; OpenDSS matches bus names case-insensitively",
               "Bus 'loadbus'")]


def test_rule5_duplicate_element_name():
    assert validate(duplicate_name_project()) == [
        _error("DUPLICATE_ELEMENT",
               "duplicate line name 'LINE1'; OpenDSS matches element names case-insensitively",
               "Line 'LINE1'")]


def test_rule6_line_base_kv_mismatch():
    assert validate(kv_mismatch_project()) == [
        _error("BASE_KV_MISMATCH",
               "Line 'Line1' connects buses at different base kV (4.16 vs 13.8); use a "
               "Transformer, which is not available yet", "Line 'Line1'")]


def test_rule7_invalid_values():
    assert validate(_invalid_value_project()) == [
        _error("INVALID_VALUE", "Line 'Line1' length must be a positive number (got 0)",
               "Line 'Line1'"),
        _error("INVALID_VALUE", "Line 'Line1' r1 must be a positive number (got None)",
               "Line 'Line1'"),
        _error("INVALID_VALUE", "Load 'Load1' kw must be a positive number (got -50)",
               "Load 'Load1'")]


def test_rule8_phase_mismatch():
    assert validate(_phase_mismatch_project()) == [
        _error("PHASE_MISMATCH", "bus 'LoadBus' node list (1, 4) does not fit its 3 phases",
               "Bus 'LoadBus'"),
        _error("PHASE_MISMATCH",
               "Line 'Line1' has phases=3 but bus 'LoadBus' exposes nodes (1, 4)",
               "Line 'Line1'")]


def test_rule9_load_kv_mismatch_is_a_warning():
    issues = validate(load_kv_warning_project())
    assert issues == [
        _warning("LOAD_KV_MISMATCH",
                 "Load 'Load1' kv=13.2 does not match bus 'LoadBus' base kV 4.16", "Load 'Load1'")]
    assert has_errors(issues) is False


def test_rule10_no_loads_is_a_warning():
    issues = validate(_no_loads_project())
    assert issues == [_warning("NO_LOADS", "project 'NoLoads' has no loads", "NoLoads")]
    assert has_errors(issues) is False


def test_rule11_self_loop():
    assert validate(_self_loop_project()) == [
        _error("SELF_LOOP",
               "Line 'Line2' connects bus 'LoadBus' to itself; a line needs two different buses",
               "Line 'Line2'")]


def test_messy_project_reports_every_issue_in_the_pre_registered_order():
    messy = _messy_project()
    issues = validate(messy)
    assert issues == MESSY_EXPECTED
    assert validate(messy) == issues, "the order must be deterministic across calls"


def test_validate_never_raises_on_garbage_input():
    assert validate(None) == [
        _error("BAD_PROJECT", "validate() needs a CircuitProject, got NoneType", "NoneType")]
    assert validate({}) == [
        _error("BAD_PROJECT", "validate() needs a CircuitProject, got dict", "dict")]
    junk = CircuitProject(name="Junk")
    junk.buses.append("junk")
    junk.set_source(bus="SourceBus", base_kv=4.16, r1=0.1, x1=0.5, r0=0.1, x0=0.5)
    issues = validate(junk)
    assert all(isinstance(issue, Issue) for issue in issues)
    assert any(issue.code == "BAD_PROJECT" for issue in issues)
    assert has_errors(issues) is True


def test_has_errors_distinguishes_errors_from_warnings():
    assert has_errors([]) is False
    assert has_errors(validate(_no_loads_project())) is False
    assert has_errors(validate(no_source_project())) is True
