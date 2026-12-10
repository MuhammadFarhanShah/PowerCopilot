"""Live verification report for the overvoltage mitigation skill.

Runs the real MCP tool path (load_circuit -> solve_powerflow -> mitigate_overvoltage)
against a real circuit and prints what the skill decided and why:

  1. baseline voltages and violations
  2. a dry run (apply=false) that must leave the circuit exactly as it was
  3. the applied run: every candidate, its gate verdict, and the kept change
  4. a later independent solve, to prove the applied change survives

Exit code 0 only when the run is coherent: the dry run reverts exactly, the applied
run removes the violation without creating another one, and the fix persists.

Usage:
    .venv\\Scripts\\python.exe tools\\verify_overvoltage_skill.py
    .venv\\Scripts\\python.exe tools\\verify_overvoltage_skill.py --circuit 13Bus/IEEE13Bus_combined.dss
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from core.models import V_VIOLATION_HIGH, V_VIOLATION_LOW
from core.session import CircuitSession
from core.skills import overvoltage_mitigation as ovm
from mcp_server import tools

DEFAULT_CIRCUIT = "13Bus/IEEE13Nodeckt.dss"
RULE = "-" * 78


def _print_state(label: str, summary: dict[str, Any],
                 violations: list[dict[str, Any]]) -> None:
    print(f"{label:<11} min {summary['min_pu']:.4f} pu @ {summary['min_bus']:<8} "
          f"max {summary['max_pu']:.4f} pu @ {summary['max_bus']:<8} "
          f"violations {summary['violation_count']}")
    for item in violations:
        print(f"{'':<11} -> {item['bus']}: {item['violation_type']} at "
              f"{item['worst_pu']:.4f} pu")


def _print_trace(trace: list[dict[str, Any]]) -> None:
    print(f"{'step':>4}  {'strategy':<20} {'status':<14} {'max':>7} {'min':>7}  reason")
    for entry in trace:
        reason = (entry["rejection_reason"] or "").replace("\n", " ")
        if len(reason) > 96:
            reason = reason[:93] + "..."
        print(f"{entry['step']:>4}  {entry['strategy']:<20} {entry['status']:<14} "
              f"{entry.get('max_pu', 0.0):>7.4f} {entry.get('min_pu', 0.0):>7.4f}  {reason}")
        for note in entry.get("notes", []):
            print(f"{'':>4}  note: {note}")


def _print_strategies(rows: list[dict[str, Any]]) -> None:
    for row in rows:
        print(f"  {row['strategy']:<20} {row['outcome']:<14} "
              f"candidates={row['candidates_evaluated']}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--circuit", default=DEFAULT_CIRCUIT,
                        help=("circuit path under the circuits directory "
                              f"(default: {DEFAULT_CIRCUIT})"))
    parser.add_argument("--target-bus", default="",
                        help="bus to fix (default: the bus with the worst overvoltage)")
    args = parser.parse_args()

    session = CircuitSession()
    print(RULE)
    print(f"Overvoltage mitigation verification: {args.circuit}")
    print(RULE)

    loaded = tools.load_circuit(session, args.circuit)
    if not loaded["ok"]:
        print(f"FAILED to load circuit: {loaded['error']}")
        return 1
    solved = tools.solve_powerflow(session)
    if not solved["ok"]:
        print(f"FAILED to solve circuit: {solved['error']}")
        return 1

    compact = session.get_compact_voltages()
    before = compact["summary"]
    _print_state("Baseline", before, compact["violations"])
    if before["violation_count"] == 0:
        print("Nothing to mitigate: this circuit has no voltage violation.")
        return 0

    print(f"\n{RULE}\nDry run (apply=false)\n{RULE}")
    dry = tools.mitigate_overvoltage(session, target_bus=args.target_bus, apply=False)
    dry_data = dry["data"]
    print(f"status            : {dry_data['status']}")
    print(f"selected strategy : {dry_data['selected_strategy']}")
    print(f"modification      : {dry_data['modification']}")
    print(f"revert_verified   : {dry_data['revert_verified']}")
    dry_compact = session.get_compact_voltages()
    dry_state = dry_compact["summary"]
    dry_ok = (
        dry_data["revert_verified"] is True
        and dry_data["circuit_modified"] is False
        and dry_state["max_pu"] == before["max_pu"]
        and dry_state["min_pu"] == before["min_pu"]
    )
    _print_state("After dry", dry_state, dry_compact["violations"])

    print(f"\n{RULE}\nApplied run (apply=true)\n{RULE}")
    applied = tools.mitigate_overvoltage(session, target_bus=args.target_bus, apply=True)
    data = applied["data"]
    _print_trace(data["evaluation_trace"])
    print()
    _print_strategies(data["strategies"])
    print(f"\nstatus            : {data['status']}")
    print(f"message           : {data['message']}")
    print(f"selected strategy : {data['selected_strategy']}")
    print(f"modification      : {data['modification']}")
    print(f"circuit_modified  : {data['circuit_modified']}")
    if data["selected_strategy"] == ovm.STRATEGY_TAP:
        print("regulators        : " + ", ".join(
            f"{reg['name']} tap={reg['tap']} enabled={reg['enabled']}"
            for reg in session.list_regulators()))
    _print_state("After", data["after"], data["after"]["violations"])

    print(f"\n{RULE}\nPersistence after a later independent solve\n{RULE}")
    tools.solve_powerflow(session)
    later_compact = session.get_compact_voltages()
    later = later_compact["summary"]
    _print_state("Later", later, later_compact["violations"])

    after = data["after"]
    applied_ok = (
        applied["ok"] is True
        and data["status"] == ovm.STATUS_SUCCESS
        and data["circuit_modified"] is True
        and after["violation_count"] == 0
        and after["max_pu"] <= V_VIOLATION_HIGH
        and after["min_pu"] >= V_VIOLATION_LOW
    )
    persists_ok = (
        later["violation_count"] == 0
        and later["max_pu"] == after["max_pu"]
        and later["min_pu"] == after["min_pu"]
    )

    print(f"\n{RULE}")
    print(f"dry run reverted exactly            : {'PASS' if dry_ok else 'FAIL'}")
    print(f"applied fix removed all violations  : {'PASS' if applied_ok else 'FAIL'}")
    print(f"voltage result                      : {before['violation_count']} -> "
          f"{after['violation_count']} violations, max {before['max_pu']:.4f} -> "
          f"{after['max_pu']:.4f} pu at {after['max_bus']}, min {before['min_pu']:.4f} -> "
          f"{after['min_pu']:.4f} pu at {after['min_bus']}")
    print(f"fix persists across a later solve   : {'PASS' if persists_ok else 'FAIL'}")
    print(RULE)
    return 0 if (dry_ok and applied_ok and persists_ok) else 1


if __name__ == "__main__":
    sys.exit(main())