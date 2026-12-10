#!/usr/bin/env python
"""tools/compile_demo.py — compile a DRAWN project in memory (no file) and print its voltages.

Checks A/C/D of docs/verify/step-03-compile.md. It builds the same pinned demo project that
tools/emit_demo.py writes to circuits/demo/two_bus_emitted.dss, hands it to
CircuitSession.compile_project() (validate -> emit -> compile in memory), solves, and prints the
report through the SAME formatter as tools/show_result.py, so loading the file and compiling the
project produce comparable text.

Usage:
    .\\.venv\\Scripts\\python.exe tools\\compile_demo.py
    .\\.venv\\Scripts\\python.exe tools\\compile_demo.py --kw 2000
    .\\.venv\\Scripts\\python.exe tools\\compile_demo.py --broken
"""
from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from core.builder.model import CircuitProject  # noqa: E402
from core.session import CircuitSession  # noqa: E402
from tools.emit_demo import two_bus_project  # noqa: E402
from tools.show_result import format_report  # noqa: E402

#: The pinned demo's load, in kW.
DEFAULT_KW = 1000.0


def demo_project(kw: float = DEFAULT_KW) -> CircuitProject:
    """The pinned demo with the load scaled, built through the public model API only."""
    project = two_bus_project()
    project.loads[0].kw = kw
    return project


def broken_project() -> CircuitProject:
    """The demo with the line's length set to zero: exactly one INVALID_VALUE error."""
    project = two_bus_project()
    project.lines[0].length = 0.0
    return project


def _solve_and_print(session: CircuitSession) -> None:
    result = session.solve()
    print(format_report(session.get_data(), result), end="")


def main(argv: list[str]) -> int:
    args = argv[1:]
    kw = DEFAULT_KW
    if "--kw" in args:
        kw = float(args[args.index("--kw") + 1])
    broken = "--broken" in args

    session = CircuitSession()
    result = session.compile_project(demo_project(kw))
    if not result.ok:
        print(f"compile rejected ({result.source}):")
        for line in result.errors:
            print(f"  {line}")
        return 1
    print(f"project: {result.source}  (compiled from text, load {kw:.1f} kW)")
    _solve_and_print(session)

    if broken:
        print("--- now compiling an INVALID project (line length 0) ---")
        rejected = session.compile_project(broken_project())
        for line in rejected.errors:
            print(f"compile rejected: {line}")
        print(f"engine untouched by the rejected compile: {rejected.data is None} "
              f"(circuit still live: {session.is_loaded})")
        print("--- voltages after the rejected compile (must be unchanged) ---")
        _solve_and_print(session)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
