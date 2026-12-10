#!/usr/bin/env python
"""tools/validate_demo.py — show what the validator says about one good and five broken circuits.

Every circuit is printed in plain words FIRST, then the validator's messages. Use it to predict
before you run: read the definitions, write down the messages you expect from the rules table in
docs/CHECKLIST.md (step 2), then run this file and compare.

The valid circuit is the step-1 demo imported from tools/emit_demo.py, so the circuit the user
opens, the emitter demo and the validator demo are one single definition. The broken circuits are
built here from the same parameter values, NOT from two_bus_project(), so editing the demo project
(for the guide's sensitivity check) can only change the first section.

Usage:
    .\\.venv\\Scripts\\python.exe tools\\validate_demo.py
"""
from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from core.builder.model import CircuitProject  # noqa: E402
from core.builder.validate import validate  # noqa: E402
from tools.emit_demo import two_bus_project  # noqa: E402


def _add_source(project: CircuitProject, bus: str, base_kv: float) -> None:
    project.set_source(bus=bus, base_kv=base_kv, r1=0.1, x1=0.5, r0=0.1, x0=0.5)


def _add_line(project: CircuitProject, name: str, bus1: str, bus2: str, **overrides) -> None:
    values = {"r1": 0.5, "x1": 0.8, "r0": 0.5, "x0": 0.8, "length": 1.0,
              "units": "mi", "phases": 3}
    values.update(overrides)
    project.add_line(name, bus1=bus1, bus2=bus2, **values)


def _add_load(project: CircuitProject, kv: float = 4.16, phases: int = 3) -> None:
    project.add_load("Load1", bus="LoadBus", kv=kv, kw=1000.0, kvar=0.0,
                     vminpu=0.8, vmaxpu=1.2, phases=phases)


def no_source_project() -> CircuitProject:
    """Rule 1: the same line and load as the demo, but no source was ever placed."""
    project = CircuitProject(name="NoSource")
    project.add_bus("SourceBus", base_kv=4.16)
    project.add_bus("LoadBus", base_kv=4.16)
    _add_line(project, "Line1", "SourceBus", "LoadBus")
    _add_load(project)
    return project


def island_project() -> CircuitProject:
    """Rule 3: a third bus that nothing is connected to."""
    project = CircuitProject(name="Island")
    project.add_bus("SourceBus", base_kv=4.16)
    project.add_bus("LoadBus", base_kv=4.16)
    project.add_bus("OrphanBus", base_kv=4.16)
    _add_source(project, "SourceBus", 4.16)
    _add_line(project, "Line1", "SourceBus", "LoadBus")
    _add_load(project)
    return project


def kv_mismatch_project() -> CircuitProject:
    """Rule 6: the line joins a 4.16 kV bus to a 13.8 kV bus."""
    project = CircuitProject(name="KvMismatch")
    project.add_bus("SourceBus", base_kv=4.16)
    project.add_bus("LoadBus", base_kv=13.8)
    _add_source(project, "SourceBus", 4.16)
    _add_line(project, "Line1", "SourceBus", "LoadBus")
    _add_load(project, kv=13.8)
    return project


def duplicate_name_project() -> CircuitProject:
    """Rule 5: the same line drawn twice under names OpenDSS cannot tell apart."""
    project = CircuitProject(name="DuplicateName")
    project.add_bus("SourceBus", base_kv=4.16)
    project.add_bus("LoadBus", base_kv=4.16)
    _add_source(project, "SourceBus", 4.16)
    _add_line(project, "Line1", "SourceBus", "LoadBus")
    _add_line(project, "LINE1", "SourceBus", "LoadBus")
    _add_load(project)
    return project


def load_kv_warning_project() -> CircuitProject:
    """Rule 9 (warning): the load is declared at 13.2 kV on a 4.16 kV bus."""
    project = CircuitProject(name="LoadKvWarning")
    project.add_bus("SourceBus", base_kv=4.16)
    project.add_bus("LoadBus", base_kv=4.16)
    _add_source(project, "SourceBus", 4.16)
    _add_line(project, "Line1", "SourceBus", "LoadBus")
    _add_load(project, kv=13.2)
    return project


#: (label, plain-words definition, builder) in print order.
CIRCUITS = (
    ("Valid", "the step-1 demo: SourceBus and LoadBus, both 4.16 kV; a 4.16 kV source on "
              "SourceBus; one 1-mile line from SourceBus to LoadBus; one 1000 kW load at "
              "4.16 kV on LoadBus", two_bus_project),
    ("NoSource", "SourceBus and LoadBus, both 4.16 kV; the same 1-mile line and the same "
                 "1000 kW load at 4.16 kV on LoadBus; NO source anywhere", no_source_project),
    ("Island", "the demo, plus a third bus OrphanBus (4.16 kV) that nothing is connected to",
     island_project),
    ("KvMismatch", "SourceBus 4.16 kV with the source; LoadBus 13.8 kV; one 1-mile line "
                   "joining them; one 1000 kW load declared at 13.8 kV on LoadBus",
     kv_mismatch_project),
    ("DuplicateName", "the demo, but the line is added twice: Line1 and LINE1, both from "
                      "SourceBus to LoadBus with identical values", duplicate_name_project),
    ("LoadKvWarning", "the demo, but the load is declared at 13.2 kV while its bus LoadBus "
                      "is 4.16 kV", load_kv_warning_project),
)


def main(argv: list[str]) -> int:
    total = len(CIRCUITS)
    for index, (label, words, builder) in enumerate(CIRCUITS, start=1):
        project = builder()
        issues = validate(project)
        print(f"=== {index}/{total} {label} ===")
        print(f"Definition: {words}")
        if not issues:
            print("Issues: none")
        else:
            print(f"Issues ({len(issues)}):")
            for issue in issues:
                print(f"  [{issue.severity}] {issue.code}: {issue.message} "
                      f"(subject: {issue.subject})")
        print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
