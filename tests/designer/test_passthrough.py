"""What a .dss import keeps that the diagram cannot show (core/passthrough.py):
elements of classes the editor does not model, and the file's comments.

Ported from opendss-designer tests/test_passthrough.py. The designer builds its
fixture by importing a .dss file through core/importer.py, so eight of its nine
tests exercise the importer, not passthrough.py. That module is not ported in
this step, so those eight are dropped; the one that drives passthrough.py
directly is kept verbatim.

DROPPED (8 of 9), listed here rather than left to a silent skip:
  * test_import_keeps_unmodelled_elements_in_file_order  - needs core/importer.py
  * test_import_keeps_comments_by_element               - needs core/importer.py
  * test_export_writes_both_back_and_reimports_the_same - needs core/importer.py
  * test_passthrough_runs_in_the_solve                  - needs core/importer.py (fixture)
                                                            and engine.solve()
  * test_a_stale_reference_is_left_out_with_a_warning_and_commented_out_on_export
                                                         - needs core/importer.py (fixture)
  * test_a_passthrough_the_engine_rejects_is_a_warning_not_a_failed_solve
                                                         - needs engine.solve()
  * test_fault_study_mutes_passthrough_controls         - needs engine.fault_study(),
                                                            explicitly out of scope
  * test_a_circuit_without_any_is_unchanged              - needs core/importer.py (fixture)
"""
from __future__ import annotations

from core.designer import passthrough
from core.designer.model import PassthroughSpec



def test_only_listed_classes_run_and_nothing_that_reads_a_file():
    entries = [
        PassthroughSpec(name="gicline.g", text="new gicline.g bus1=a bus2=b volts=10"),
        PassthroughSpec(name="xycurve.f", text="new xycurve.f csvfile=curve.csv"),
        PassthroughSpec(name="reactor.r", text="new reactor.r bus1=a kvar=10\nredirect evil.dss"),
        PassthroughSpec(name="monitor.x", text="new monitor.x element=line.l1\nedit load.ld1 kw=0"),
        PassthroughSpec(name="notnew", text="set mode=daily"),
        PassthroughSpec(name="reactor.ok", text="new reactor.ok bus1=a kvar=10"),
    ]
    checked, issues = passthrough.check(entries, {"line.l1", "load.ld1"}, {"a"})
    assert [c.solvable for c in checked] == [False, False, False, False, False, True]
    assert len(issues) == 5
    # Kept for export all the same, except that nothing here is stale.
    exported = passthrough.commands(checked, export=True)
    assert "new gicline.g bus1=a bus2=b volts=10" in exported
    assert passthrough.commands(checked, export=False) == ["new reactor.ok bus1=a kvar=10"]


