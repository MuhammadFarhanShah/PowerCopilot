#!/usr/bin/env python
"""tools/show_result.py — solve a .dss through CircuitSession and print full precision.

Check D of docs/verify/step-01-emitter.md. Loads the file through the existing
core.session.CircuitSession (the same service path the GUI and MCP tools use),
solves it, then prints every bus with per-phase voltage in volts and per-unit
plus the phase angle, all to 6 digits, followed by convergence and iteration
counts. Read-only: the .dss file on disk is never touched.

Usage:
    .\\.venv\\Scripts\\python.exe tools\\show_result.py circuits\\demo\\two_bus_emitted.dss
"""
from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from core.results import get_bus_results  # noqa: E402
from core.session import CircuitSession  # noqa: E402


def format_report(data, result: dict) -> str:
    """The shared solved-circuit report, used by show_result.py and compile_demo.py.

    One formatter, so a circuit compiled from text and the same circuit loaded from a
    file print identical numbers in identical formatting (docs/verify/step-03-compile.md,
    check A). Returns the block with no trailing newline; callers print it with end="".
    """
    lines = [
        f"converged: {result['converged']}   iterations: {result['iterations']}",
        f"total_load_kw: {result['total_load_kw']:.3f}   "
        f"losses_kw: {result['losses_kw']:.6f}",
        "",
    ]
    for bus in data.buses:
        raw = get_bus_results(bus.name)
        pu = list(raw.get("pu_vmag_angle") or [])
        va = list(raw.get("vmag_angle") or [])
        phases = len(pu) // 2
        lines.append(f"bus {bus.name}  base {bus.kv_base:.6f} kV  phases {phases}")
        for i in range(phases):
            volts = va[2 * i] if 2 * i < len(va) else float("nan")
            magnitude_pu = pu[2 * i]
            angle_deg = pu[2 * i + 1]
            lines.append(f"  phase {i + 1}: {volts:.6f} V   {magnitude_pu:.6f} pu   "
                         f"angle {angle_deg:.6f} deg")
        lines.append("")
    return "\n".join(lines) + "\n"


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("usage: tools/show_result.py <file.dss>")
        return 2
    path = Path(argv[1])

    session = CircuitSession()
    session.load_path(path)
    result = session.solve()
    data = session.get_data()

    print(f"file: {path}")
    print(format_report(data, result), end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
