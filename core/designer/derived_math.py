"""Pure mathematical calculations and transforms for power system parameters.

Qt-free and OpenDSS-free module implementing derived impedances, inverse edits,
full load amperes, Z base, and power factor / reactive power conversions.

Verified sources are documented in docs/etap_editor/VERIFIED.md.
"""

from __future__ import annotations

import math

CAP_RATIO = 99999.0


def impedance_from_rx(pct_r: float, pct_x: float) -> tuple[float, float, float]:
    """Calculate (%Z, X/R, R/X) from positive sequence %R and %X.

    Verified source:
    - docs/etap_editor/VERIFIED.md §a: %Z = sqrt(%R^2 + %X^2), X/R = %X/%R.
    - ETAP convention: both zero -> (0.0, 0.0, 99999.0).
    - When %R == 0 with %X > 0, X/R is capped at 99999.0.

    Returns:
        (pct_z, x_over_r, r_over_x)
    """
    if pct_r < 0.0 or pct_x < 0.0:
        raise ValueError("Impedance components cannot be negative")

    if pct_r == 0.0 and pct_x == 0.0:
        return (0.0, 0.0, CAP_RATIO)

    pct_z = math.sqrt(pct_r**2 + pct_x**2)

    if pct_r == 0.0:
        x_over_r = CAP_RATIO
        r_over_x = 0.0
    elif pct_x == 0.0:
        x_over_r = 0.0
        r_over_x = CAP_RATIO
    else:
        x_over_r = min(pct_x / pct_r, CAP_RATIO)
        r_over_x = min(pct_r / pct_x, CAP_RATIO)

    return (pct_z, x_over_r, r_over_x)


def apply_impedance_edit(
    edited: str,
    value: float,
    current_r: float,
    current_x: float,
) -> tuple[float, float]:
    """Calculate new (%R, %X) following ETAP-style inverse edit transforms.

    Verified source:
    - docs/etap_editor/VERIFIED.md §a and docs/etap_editor/PLAN.md §2.
    - Rules:
        * edit %Z keeps X/R ratio: %R = %Z / sqrt(1 + (X/R)^2), %X = %R * (X/R).
        * edit X/R keeps %Z: %R = %Z / sqrt(1 + (X/R)^2), %X = %R * (X/R).
        * edit R/X keeps %Z: %X = %Z / sqrt(1 + (R/X)^2), %R = %X * (R/X).
        * edit %X keeps %R: new_x = value, new_r = current_r.
        * edit %R keeps %X: new_r = value, new_x = current_x.

    Raises:
        ValueError: if value, current_r, or current_x is negative, or if field name is unknown.

    Returns:
        (new_r, new_x)
    """
    if value < 0.0 or current_r < 0.0 or current_x < 0.0:
        raise ValueError("Impedance values cannot be negative")

    key = edited.strip().lower()

    if key in {"%z", "pct_z", "z", "pctz"}:
        if current_r == 0.0 and current_x == 0.0:
            return (value, 0.0)
        if current_r == 0.0:
            return (0.0, value)
        ratio = current_x / current_r
        new_r = value / math.sqrt(1.0 + ratio**2)
        new_x = new_r * ratio
        return (new_r, new_x)

    if key in {"x_over_r", "xr", "x/r"}:
        current_z = math.sqrt(current_r**2 + current_x**2)
        if current_z == 0.0:
            return (0.0, 0.0)
        ratio = value
        new_r = current_z / math.sqrt(1.0 + ratio**2)
        new_x = new_r * ratio
        return (new_r, new_x)

    if key in {"r_over_x", "rx", "r/x"}:
        current_z = math.sqrt(current_r**2 + current_x**2)
        if current_z == 0.0:
            return (0.0, 0.0)
        rx = value
        new_x = current_z / math.sqrt(1.0 + rx**2)
        new_r = new_x * rx
        return (new_r, new_x)

    if key in {"%x", "pct_x", "x", "xhl"}:
        return (current_r, value)

    if key in {"%r", "pct_r", "r", "pctloadloss"}:
        return (value, current_x)

    raise ValueError(f"Unknown impedance field to edit: '{edited}'")


def full_load_amps(kva: float, kv: float, phases: int = 3) -> float:
    """Calculate full-load amperes per winding.

    Verified source:
    - docs/etap_editor/VERIFIED.md §d:
      3-phase: FLA = kVA / (sqrt(3) * kV)
      1-phase: FLA = kVA / kV
    """
    if kv <= 0.0:
        raise ValueError("kV must be positive")
    if kva < 0.0:
        raise ValueError("kVA cannot be negative")
    if kva == 0.0:
        return 0.0

    if phases == 3:
        return kva / (math.sqrt(3.0) * kv)
    return kva / kv


def z_base_mva(kva: float) -> float:
    """Convert kVA rating to base MVA.

    Verified source:
    - docs/etap_editor/VERIFIED.md §d and docs/etap_editor/PLAN.md §2: Z Base = kVA / 1000.
    """
    if kva < 0.0:
        raise ValueError("kVA cannot be negative")
    return kva / 1000.0


def kvar_from_pf(kw: float, pf: float) -> float:
    """Calculate reactive power (kvar) from real power (kW) and power factor.

    Verified source:
    - docs/etap_editor/VERIFIED.md §c: OpenDSS Load sign convention where:
      pf > 0 produces +kvar (lagging / inductive load, absorbs vars).
      pf < 0 produces -kvar (leading / capacitive load, injects vars).
      Formula: kvar = sign(pf) * kw * sqrt(1 - pf^2) / |pf|
    """
    if kw < 0.0:
        raise ValueError("kW cannot be negative")
    if pf == 0.0:
        raise ValueError("Power factor cannot be zero")
    if abs(pf) > 1.0:
        raise ValueError("Power factor magnitude cannot exceed 1.0")

    if abs(pf) == 1.0 or kw == 0.0:
        return 0.0

    tan_phi = math.sqrt(1.0 - pf**2) / abs(pf)
    kvar = kw * tan_phi
    return -kvar if pf < 0.0 else kvar


def pf_from_kvar(kw: float, kvar: float) -> float:
    """Calculate power factor from real power (kW) and reactive power (kvar).

    Verified source:
    - docs/etap_editor/VERIFIED.md §c: OpenDSS Load precedence where:
      pf = sign * kw / sqrt(kw^2 + kvar^2), positive for kvar >= 0, negative for kvar < 0.
    """
    if kw < 0.0:
        raise ValueError("kW cannot be negative")

    s = math.sqrt(kw**2 + kvar**2)
    if s == 0.0:
        return 1.0

    pf = kw / s
    return -pf if kvar < 0.0 else pf
