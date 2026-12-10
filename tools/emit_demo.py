#!/usr/bin/env python
"""tools/emit_demo.py — write the pre-registered 2-bus circuit as an OpenDSS script.

This file is the canonical definition of the circuit pinned in docs/CHECKLIST.md
step 1, and tests/test_emitter.py imports two_bus_project() from here, so the demo
the user opens and the circuit the tests assert on can never drift apart.

Pinned circuit: Vsource 4.16 kV / pu 1.0 with explicit internal impedance
R1=0.1 X1=0.5 ohm, one 1-mile line (r1=0.5 x1=0.8 ohm/mi, no capacitance) to
LoadBus, and a 1000 kW / 0 kvar constant-power load (model=1, vminpu=0.8).
Expected load-bus voltage: 0.9609 pu (0.960856 exact), tolerance 1e-3 pu.

Usage:
    .\\.venv\\Scripts\\python.exe tools\\emit_demo.py
    .\\.venv\\Scripts\\python.exe tools\\emit_demo.py out\\elsewhere.dss
"""
from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from core.builder.emit import emit_script  # noqa: E402
from core.builder.model import CircuitProject  # noqa: E402

DEFAULT_OUTPUT = PROJECT_ROOT / "circuits" / "demo" / "two_bus_emitted.dss"


def two_bus_project() -> CircuitProject:
    """The pre-registered 2-bus circuit: one source, one line, one load."""
    project = CircuitProject(name="TwoBus")
    project.add_bus("SourceBus", base_kv=4.16)
    project.add_bus("LoadBus", base_kv=4.16)
    project.set_source(bus="SourceBus", base_kv=4.16, r1=0.1, x1=0.5, r0=0.1, x0=0.5)
    project.add_line("Line1", bus1="SourceBus", bus2="LoadBus", r1=0.5, x1=0.8,
                     r0=0.5, x0=0.8, length=1.0, units="mi", normamps=600.0)
    project.add_load("Load1", bus="LoadBus", kv=4.16, kw=1000.0, kvar=0.0,
                     vminpu=0.8, vmaxpu=1.2)
    return project


def write_demo(output_path: Path = DEFAULT_OUTPUT) -> Path:
    """Write the emitted script to output_path and return the path written."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    # newline="\n" keeps LF on disk whatever the platform's text default is, so
    # the committed file does not depend on who generated it.
    output_path.write_text(emit_script(two_bus_project()), encoding="utf-8",
                           newline="\n")
    return output_path


def main(argv: list[str]) -> int:
    target = Path(argv[1]) if len(argv) > 1 else DEFAULT_OUTPUT
    path = write_demo(target)
    print(f"wrote {path}")
    print("expected LoadBus voltage: 0.9609 pu (0.960856 exact, tolerance 1e-3 pu)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
