"""Qt-free auto-context digest for the AI layer.

``build_grid_digest`` collects a compact snapshot of the live circuit state from a
``CircuitSession``. ``format_digest`` turns that snapshot into a single string that
the AI receives every turn through the installed ``turn_context_hook``.
"""

from __future__ import annotations

from typing import Any

import opendssdirect as dss

from core import engine_lock
from core.layout import find_source_bus
from core.models import BusInfo, V_VIOLATION_HIGH, V_VIOLATION_LOW
from core.session import CircuitSession, get_voltage_violations


_CAP = 10
_VIOLATION_CAP = 10
_OVERLOADED_CAP = 5


def _safe(getter, default=None):
    try:
        return getter()
    except Exception:
        return default


def _sorted_violations(buses: list[BusInfo]) -> list[dict[str, Any]]:
    violations = get_voltage_violations(buses)
    limit = V_VIOLATION_LOW if V_VIOLATION_LOW < 1.0 else V_VIOLATION_HIGH
    violations.sort(key=lambda v: abs(v["worst_pu"] - limit), reverse=True)
    return violations[:_VIOLATION_CAP]


def build_grid_digest(
    session: CircuitSession,
    readiness_state: str | None = None,
) -> dict[str, Any]:
    if not session.is_loaded:
        return {
            "readiness": "empty",
            "bus_count": 0,
            "element_count": 0,
            "source_bus": None,
            "source_kv": None,
            "total_load_kw": 0.0,
            "total_load_kvar": 0.0,
            "losses_kw": 0.0,
            "min_voltage": None,
            "max_voltage": None,
            "violations": [],
            "violation_count": 0,
            "regulators": [],
            "regulator_count": 0,
            "capacitors": [],
            "capacitor_count": 0,
            "reactors": [],
            "reactor_count": 0,
            "der_total_kw": 0.0,
            "overloaded_elements": [],
            "overloaded_count": 0,
            "validation_warning_count": 0,
            "profile_in_use": None,
            "has_qsts_result": False,
        }

    data = session.get_data()
    summary = session.get_summary()

    bus_count = summary["bus_count"]
    element_count = summary["element_count"]
    total_load_kw = summary.get("total_load_kw", 0.0)
    losses_kw = summary.get("losses_kw", 0.0)
    total_load_kvar = data.solution.get("total_load_kvar", 0.0)

    source_bus = find_source_bus(data)
    source_kv = None
    with engine_lock.ENGINE_LOCK:
        dss.Vsources.First()
        if dss.Vsources.Name():
            source_kv = _safe(dss.Vsources.BasekV, None)

    min_voltage = None
    max_voltage = None
    if data.buses:
        min_bus_obj = min(data.buses, key=lambda b: b.voltage_pu_min)
        max_bus_obj = max(data.buses, key=lambda b: b.voltage_pu_max)
        min_voltage = {
            "pu": round(min_bus_obj.voltage_pu_min, 4),
            "bus": min_bus_obj.name,
            "phases": len(min_bus_obj.voltage_pu_per_phase),
        }
        max_voltage = {
            "pu": round(max_bus_obj.voltage_pu_max, 4),
            "bus": max_bus_obj.name,
            "phases": len(max_bus_obj.voltage_pu_per_phase),
        }

    violations = _sorted_violations(data.buses)
    violation_count = len(get_voltage_violations(data.buses))

    regulators = session.list_regulators()[:_CAP]
    regulator_count = len(session.list_regulators())

    capacitors_raw = session.list_capacitors()
    capacitor_count = len(capacitors_raw)
    capacitors = capacitors_raw[:_CAP]

    reactors: list[dict[str, Any]] = []
    reactor_count = 0
    with engine_lock.ENGINE_LOCK:
        names = _safe(dss.Reactors.AllNames, [])
        for name in names:
            dss.Reactors.Name(name)
            buses = _safe(dss.CktElement.BusNames, [])
            reactors.append({
                "name": name,
                "bus": buses[0] if buses else "",
                "kvar": float(_safe(dss.Reactors.kvar, 0.0) or 0.0),
                "enabled": bool(_safe(dss.CktElement.Enabled, False)),
            })
        reactor_count = len(reactors)
        reactors = reactors[:_CAP]

    der_total_kw = 0.0
    with engine_lock.ENGINE_LOCK:
        dss.Generators.First()
        while dss.Generators.Name():
            der_total_kw += float(_safe(dss.Generators.kW, 0.0) or 0.0)
            dss.Generators.Next()
        dss.PVsystems.First()
        while dss.PVsystems.Name():
            der_total_kw += float(_safe(dss.PVsystems.kW, 0.0) or 0.0)
            dss.PVsystems.Next()

    element_results = session.get_element_results()
    overloaded: list[dict[str, Any]] = []
    for row in element_results.get("data", []):
        lp = row.get("loading_pct")
        if lp is not None and lp > 100.0:
            overloaded.append({
                "name": row["full_name"],
                "class": row["class_name"],
                "loading_pct": round(lp, 1),
            })
    overloaded.sort(key=lambda x: x["loading_pct"], reverse=True)
    overloaded_count = len(overloaded)
    overloaded = overloaded[:_OVERLOADED_CAP]

    validation_warning_count = len(data.property_errors) + len(data.load_warnings)

    profile_in_use = None
    with engine_lock.ENGINE_LOCK:
        i = dss.Loads.First()
        while i:
            daily = dss.Properties.Value("daily").strip()
            if daily:
                profile_in_use = daily
                break
            i = dss.Loads.Next()

    has_qsts_result = False

    if readiness_state is None:
        if not session.is_loaded:
            readiness_state = "empty"
        elif not session.is_solved:
            readiness_state = "needs_solve"
        elif data.solution.get("converged"):
            readiness_state = "ready"
        else:
            readiness_state = "not_converged"

    return {
        "readiness": readiness_state,
        "bus_count": bus_count,
        "element_count": element_count,
        "source_bus": source_bus,
        "source_kv": source_kv,
        "total_load_kw": round(total_load_kw, 1),
        "total_load_kvar": round(total_load_kvar, 1),
        "losses_kw": round(losses_kw, 1),
        "min_voltage": min_voltage,
        "max_voltage": max_voltage,
        "violations": violations,
        "violation_count": violation_count,
        "regulators": regulators,
        "regulator_count": regulator_count,
        "capacitors": capacitors,
        "capacitor_count": capacitor_count,
        "reactors": reactors,
        "reactor_count": reactor_count,
        "der_total_kw": round(der_total_kw, 1),
        "overloaded_elements": overloaded,
        "overloaded_count": overloaded_count,
        "validation_warning_count": validation_warning_count,
        "profile_in_use": profile_in_use,
        "has_qsts_result": has_qsts_result,
    }


def format_digest(digest: dict[str, Any]) -> str:
    lines = ["Grid digest:"]

    lines.append(
        f"- State: {digest['readiness']}"
    )
    lines.append(
        f"- Buses: {digest['bus_count']} | Elements: {digest['element_count']}"
    )
    if digest["source_bus"] and digest["source_kv"] is not None:
        lines.append(
            f"- Source: {digest['source_bus']} @ {digest['source_kv']} kV"
        )
    else:
        lines.append("- Source: n/a")

    lines.append(
        f"- Load: {digest['total_load_kw']} kW / {digest['total_load_kvar']} kvar "
        f"| Losses: {digest['losses_kw']} kW"
    )

    if digest["min_voltage"] and digest["max_voltage"]:
        lines.append(
            f"- Voltage: min {digest['min_voltage']['pu']} pu at "
            f"{digest['min_voltage']['bus']}, "
            f"max {digest['max_voltage']['pu']} pu at "
            f"{digest['max_voltage']['bus']}"
        )
    else:
        lines.append("- Voltage: n/a")

    v = digest["violations"]
    if v:
        parts = [
            f"{x['bus']} {x['violation_type']} {x['worst_pu']} pu"
            for x in v
        ]
        suffix = ""
        if digest["violation_count"] > len(v):
            suffix = f" (+{digest['violation_count'] - len(v)} more)"
        lines.append(f"- Violations ({digest['violation_count']}): " + "; ".join(parts) + suffix)
    else:
        lines.append("- Violations (0): none")

    regs = digest["regulators"]
    if regs:
        parts = [
            f"{r['name']} tap={r['tap']} [{r['tap_min']},{r['tap_max']}]"
            for r in regs
        ]
        suffix = ""
        if digest["regulator_count"] > len(regs):
            suffix = f" (+{digest['regulator_count'] - len(regs)} more)"
        lines.append(f"- Regulators ({digest['regulator_count']}): " + ", ".join(parts) + suffix)
    else:
        lines.append("- Regulators (0): none")

    caps = digest["capacitors"]
    if caps:
        parts = [
            f"{c['name']} bus={c['bus']} {c['kvar']} kvar {'enabled' if c.get('enabled') else 'disabled'}"
            for c in caps
        ]
        suffix = ""
        if digest["capacitor_count"] > len(caps):
            suffix = f" (+{digest['capacitor_count'] - len(caps)} more)"
        lines.append(f"- Capacitors ({digest['capacitor_count']}): " + ", ".join(parts) + suffix)
    else:
        lines.append("- Capacitors (0): none")

    reacs = digest["reactors"]
    if reacs:
        parts = [
            f"{r['name']} bus={r.get('bus', 'n/a')} {r['kvar']} kvar {'enabled' if r.get('enabled') else 'disabled'}"
            for r in reacs
        ]
        suffix = ""
        if digest["reactor_count"] > len(reacs):
            suffix = f" (+{digest['reactor_count'] - len(reacs)} more)"
        lines.append(f"- Reactors ({digest['reactor_count']}): " + ", ".join(parts) + suffix)
    else:
        lines.append("- Reactors (0): none")

    lines.append(f"- DER total: {digest['der_total_kw']} kW")

    overloaded = digest["overloaded_elements"]
    if overloaded:
        parts = [
            f"{o['name']} {o['class']} {o['loading_pct']}%"
            for o in overloaded
        ]
        suffix = ""
        if digest["overloaded_count"] > len(overloaded):
            suffix = f" (+{digest['overloaded_count'] - len(overloaded)} more)"
        lines.append(f"- Overloaded ({digest['overloaded_count']}): " + ", ".join(parts) + suffix)
    else:
        lines.append("- Overloaded (0): none")

    lines.append(f"- Warnings: {digest['validation_warning_count']}")

    profile = digest["profile_in_use"]
    if profile:
        lines.append(f"- Profile: {profile}")
    else:
        lines.append("- Profile: none assigned")

    if digest["has_qsts_result"]:
        lines.append("- QSTS: stored")
    else:
        lines.append("- QSTS: no result stored")

    return "\n".join(lines)
