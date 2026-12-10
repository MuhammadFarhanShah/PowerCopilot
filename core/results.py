"""
core/results.py — Power flow results extraction and analysis.
"""
from __future__ import annotations

from typing import Any

import opendssdirect as dss


def _safe(func, default=None):
    try:
        return func()
    except Exception:
        return default


def get_per_element_results(full_name: str) -> dict[str, Any]:
    """Get current/voltage/power results for a circuit element."""
    results = {}
    dss.Circuit.SetActiveElement(full_name)
    results["currents"] = _safe(dss.CktElement.Currents, [])
    results["voltages"] = _safe(dss.CktElement.Voltages, [])
    results["powers"] = _safe(dss.CktElement.Powers, [])
    results["losses"] = _safe(dss.CktElement.Losses, [])

    seq_currents = _safe(dss.CktElement.SeqCurrents, [])
    seq_powers = _safe(dss.CktElement.SeqPowers, [])
    seq_voltages = _safe(dss.CktElement.SeqVoltages, [])
    results["seq_currents"] = seq_currents
    results["seq_powers"] = seq_powers
    results["seq_voltages"] = seq_voltages

    return results


def get_bus_results(bus_name: str) -> dict[str, Any]:
    """Get voltage results for a bus."""
    dss.Circuit.SetActiveBus(bus_name)
    return {
        "pu_vmag_angle": _safe(dss.Bus.puVmagAngle, []),
        "vmag_angle": _safe(dss.Bus.VMagAngle, []),
        "voltages": _safe(dss.Bus.Voltages, []),
        "seq_voltages": _safe(dss.Bus.SeqVoltages, []),
        "line_list": _safe(dss.Bus.LineList, []),
        "load_list": _safe(dss.Bus.LoadList, []),
    }


from core.session import get_voltage_violations


def compute_voltage_violations(data) -> list[dict]:
    """Find buses with voltage outside canonical limits."""
    raw_violations = get_voltage_violations(data.buses)
    violations = []
    for v in raw_violations:
        violations.append({
            "bus": v["bus"],
            "voltage_pu": v["worst_pu"],
            "severity": "low" if v["violation_type"] == "undervoltage" else "high",
        })
    return violations


def compute_loading_percent(elem_full: str, norm_amps: float) -> float | None:
    """Compute loading percentage for a line."""
    dss.Circuit.SetActiveElement(elem_full)
    currents = _safe(dss.CktElement.Currents, [])
    if not currents or not norm_amps or norm_amps <= 0:
        return None

    max_current = 0
    for i in range(0, len(currents) - 1, 2):
        mag = math.sqrt(currents[i] ** 2 + currents[i + 1] ** 2)
        max_current = max(max_current, mag)

    return (max_current / norm_amps) * 100.0 if max_current > 0 else None


import math
