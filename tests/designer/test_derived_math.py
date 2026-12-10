"""Tests for core/designer/derived_math.py."""

import math
import pytest

from core.designer.derived_math import (
    apply_impedance_edit,
    full_load_amps,
    impedance_from_rx,
    kvar_from_pf,
    pf_from_kvar,
    z_base_mva,
)


def test_impedance_from_rx_and_etap_defaults():
    """impedance_from_rx computes %Z, X/R, and R/X with ETAP capped ratios."""
    # Both zero -> (0, 0, 99999) per ETAP convention
    z, xr, rx = impedance_from_rx(0.0, 0.0)
    assert z == 0.0
    assert xr == 0.0
    assert rx == 99999.0

    # %R == 0 with %X > 0 -> X/R capped at 99999.0
    z, xr, rx = impedance_from_rx(0.0, 6.0)
    assert z == 6.0
    assert xr == 99999.0
    assert rx == 0.0

    # %X == 0 with %R > 0 -> R/X capped at 99999.0
    z, xr, rx = impedance_from_rx(2.0, 0.0)
    assert z == 2.0
    assert xr == 0.0
    assert rx == 99999.0

    # Reject negative values
    with pytest.raises(ValueError):
        impedance_from_rx(-1.0, 5.0)
    with pytest.raises(ValueError):
        impedance_from_rx(1.0, -5.0)


def test_round_trip_all_five_edit_types():
    """All 5 impedance edit types round trip to relative tolerance < 1e-9."""
    r0 = 0.5
    x0 = 5.0
    z0 = math.sqrt(r0**2 + x0**2)
    xr0 = x0 / r0
    rx0 = r0 / x0

    # 1. Edit %Z keeps X/R
    target_z = 8.5
    r1, x1 = apply_impedance_edit("%z", target_z, r0, x0)
    assert abs(x1 / r1 - xr0) < 1e-9
    r_rt, x_rt = apply_impedance_edit("%z", z0, r1, x1)
    assert abs(r_rt - r0) / r0 < 1e-9
    assert abs(x_rt - x0) / x0 < 1e-9

    # 2. Edit X/R keeps %Z
    target_xr = 20.0
    r1, x1 = apply_impedance_edit("x_over_r", target_xr, r0, x0)
    z1 = math.sqrt(r1**2 + x1**2)
    assert abs(z1 - z0) / z0 < 1e-9
    r_rt, x_rt = apply_impedance_edit("x_over_r", xr0, r1, x1)
    assert abs(r_rt - r0) / r0 < 1e-9
    assert abs(x_rt - x0) / x0 < 1e-9

    # 3. Edit R/X keeps %Z
    target_rx = 0.04
    r1, x1 = apply_impedance_edit("r_over_x", target_rx, r0, x0)
    z1 = math.sqrt(r1**2 + x1**2)
    assert abs(z1 - z0) / z0 < 1e-9
    r_rt, x_rt = apply_impedance_edit("r_over_x", rx0, r1, x1)
    assert abs(r_rt - r0) / r0 < 1e-9
    assert abs(x_rt - x0) / x0 < 1e-9

    # 4. Edit %X keeps %R
    target_x = 7.2
    r1, x1 = apply_impedance_edit("%x", target_x, r0, x0)
    assert r1 == r0
    assert x1 == target_x
    r_rt, x_rt = apply_impedance_edit("%x", x0, r1, x1)
    assert r_rt == r0
    assert abs(x_rt - x0) < 1e-9

    # 5. Edit %R keeps %X
    target_r = 1.1
    r1, x1 = apply_impedance_edit("%r", target_r, r0, x0)
    assert r1 == target_r
    assert x1 == x0
    r_rt, x_rt = apply_impedance_edit("%r", r0, r1, x1)
    assert abs(r_rt - r0) < 1e-9
    assert x_rt == x0


def test_samples_from_verified_doc():
    """Numeric samples copied from docs/etap_editor/VERIFIED.md measurements."""
    # Step 0a: %loadloss=1.0, xhl=5.0
    pct_z, xr, rx = impedance_from_rx(1.0, 5.0)
    assert abs(pct_z - 5.09902) < 1e-4
    assert abs(xr - 5.0) < 1e-9
    assert abs(rx - 0.2) < 1e-9

    # Step 0c: kw=1000, pf=0.85 -> kvar=619.744
    kvar_pos = kvar_from_pf(1000.0, 0.85)
    assert abs(kvar_pos - 619.744338) < 1e-3
    pf_pos = pf_from_kvar(1000.0, kvar_pos)
    assert abs(pf_pos - 0.85) < 1e-9

    # Step 0c: kw=1000, pf=-0.85 -> kvar=-619.744
    kvar_neg = kvar_from_pf(1000.0, -0.85)
    assert abs(kvar_neg - (-619.744338)) < 1e-3
    pf_neg = pf_from_kvar(1000.0, kvar_neg)
    assert abs(pf_neg - (-0.85)) < 1e-9

    # Step 0c precedence: kw=1000, kvar=300 -> PF=0.957826
    pf_precedence = pf_from_kvar(1000.0, 300.0)
    assert abs(pf_precedence - 0.957826) < 1e-5

    # Step 0d: 3ph 5000 kVA, 115 kV -> FLA=25.1022 A
    fla_3ph = full_load_amps(5000.0, 115.0, phases=3)
    assert abs(fla_3ph - 25.1022) < 1e-3

    # Step 0d: 1ph 100 kVA, 66.4 kV -> FLA=1.5060 A
    fla_1ph = full_load_amps(100.0, 66.4, phases=1)
    assert abs(fla_1ph - 1.5060) < 1e-3

    # Z Base: 5000 kVA -> 5.0 MVA
    assert z_base_mva(5000.0) == 5.0


def test_edge_cases_and_error_handling():
    """Test boundary conditions, zero inputs, and domain errors."""
    assert full_load_amps(0.0, 12.47, phases=3) == 0.0
    with pytest.raises(ValueError):
        full_load_amps(1000.0, 0.0, phases=3)
    with pytest.raises(ValueError):
        full_load_amps(-100.0, 12.47, phases=3)

    assert kvar_from_pf(1000.0, 1.0) == 0.0
    assert kvar_from_pf(0.0, 0.85) == 0.0
    with pytest.raises(ValueError):
        kvar_from_pf(1000.0, 0.0)
    with pytest.raises(ValueError):
        kvar_from_pf(1000.0, 1.5)

    assert pf_from_kvar(0.0, 0.0) == 1.0
    with pytest.raises(ValueError):
        pf_from_kvar(-100.0, 50.0)

    # Edit unknown field
    with pytest.raises(ValueError):
        apply_impedance_edit("invalid_field", 5.0, 1.0, 2.0)
    # Edit with negative value
    with pytest.raises(ValueError):
        apply_impedance_edit("%z", -5.0, 1.0, 2.0)
