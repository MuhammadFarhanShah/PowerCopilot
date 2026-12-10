#!/usr/bin/env python
"""tools/verify_hand_calc.py — independent hand calculation for the pinned 2-bus circuit.

Check C of docs/verify/step-01-emitter.md. Plain Python complex arithmetic ONLY:
no opendssdirect, no core/ imports, so these numbers cannot come from the code
under test. It reproduces the value pre-registered in docs/CHECKLIST.md step 1:
LoadBus = 0.960856 pu at -4.484 deg, SourceBus = 0.992093 pu.

Pinned circuit (docs/CHECKLIST.md step 1):
    Source  4.16 kV, pu=1.0, angle 0, internal impedance R1=0.1 X1=0.5 ohm
    Line    1.0 mi at r1=0.5 x1=0.8 ohm/mi, no capacitance -> Z = 0.5 + j0.8 ohm
    Load    1000 kW, 0 kvar, constant power (model=1), wye, 4.16 kV

Formulas (all per phase; the circuit is balanced, so one phase describes all):
    V_base_LN = V_LL / sqrt(3)                  line-to-neutral base voltage [V]
    S_base_ph = S_3PH / 3                       per-phase power base [VA]
    Z_base    = V_base_LN**2 / S_base_ph        base impedance [ohm]
                (algebraically identical to V_LL**2 / S_3PH)
    z         = Z_ohm / Z_base                  any impedance in per unit

    Constant-power two-bus solution, source EMF fixed at V_s = 1.0 + j0 pu:
        loop:   V_s = V_r + z * I
        load:   I   = conj(S) / conj(V_r)         S = 1 + j0 pu per phase
        multiplying the loop by conj(V_r) removes the division:
            conj(V_r) = |V_r|**2 + z * S
        write V_r = x + j*y and z * S = a + j*b:
            imaginary part:  -y = b        ->  y = -b
            real part:        x = x**2 + y**2 + a
                ->  x**2 - x + (y**2 + a) = 0
                ->  x = (1 + sqrt(1 - 4*(y**2 + a))) / 2
        ('+' is the physical high-voltage root; '-' is the rejected low-voltage root)

    I_amps = I_pu * S_base_ph / V_base_LN        per-unit current to amperes
    drop   = z * I_pu                           impedance drop in per unit
    Z_load = V_r / I                            load impedance at the solved voltage
"""
from __future__ import annotations

import cmath
import math
import sys

# --- pinned circuit values (volts / volt-amps / ohms), copied from the checklist
V_LL = 4160.0                 # line-to-line base voltage [V] (4.16 kV)
S_3PH = 1_000_000.0           # 3-phase apparent power base [VA] (1000 kW + j0 kvar)
Z_SRC = complex(0.1, 0.5)     # source internal impedance, positive sequence [ohm]
Z_LINE = complex(0.5, 0.8)    # line series impedance: 0.5 ohm/mi * 1.0 mi [ohm]
PRE_REGISTERED_PU = 0.960856  # docs/CHECKLIST.md step 1
DEFAULT_KW = 1000.0            # the pinned load; the default run stays byte-identical
#: step 3 (docs/CHECKLIST.md): hand-calculated 2000 kW value. The engine gives
#: 0.910089 for the same circuit, i.e. the two agree to 2e-6 pu.
PRE_REGISTERED_PU_BY_KW = {2000.0: 0.910087}


def _parse_kw(argv: list[str] | None) -> float:
    """Read an optional --kw <value>. Without it the output is byte-identical to before."""
    args = list(argv or [])
    if "--kw" not in args:
        return DEFAULT_KW
    index = args.index("--kw")
    if index + 1 >= len(args):
        raise SystemExit("usage: tools/verify_hand_calc.py [--kw <value>]")
    return float(args[index + 1])


def main(argv: list[str] | None = None) -> int:
    kw = _parse_kw(argv)
    s_3ph = kw * 1000.0
    expected = PRE_REGISTERED_PU_BY_KW.get(kw, PRE_REGISTERED_PU)
    # --- bases ---------------------------------------------------------------
    v_base_ln = V_LL / math.sqrt(3.0)          # V_base_LN = V_LL / sqrt(3)
    s_base_ph = s_3ph / 3.0                    # S_base_ph = S_3PH / 3
    z_base = v_base_ln ** 2 / s_base_ph        # Z_base = V_base_LN^2 / S_base_ph

    # --- impedances in ohm and pu -------------------------------------------
    z_line_pu = Z_LINE / z_base
    z_src_pu = Z_SRC / z_base
    z_total = Z_SRC + Z_LINE
    z_total_pu = z_total / z_base

    # --- constant-power solution --------------------------------------------
    s_pu = complex(1.0, 0.0)                   # per phase: S/S_base_ph = 1 pu
    zs = z_total_pu * s_pu                      # z * S
    y = -zs.imag                                # y = -Im(z*S)
    disc = 1.0 - 4.0 * (y * y + zs.real)        # discriminant of x^2 - x + (y^2+a) = 0
    x = (1.0 + math.sqrt(disc)) / 2.0           # physical high-voltage root
    v_r = complex(x, y)                         # load-bus voltage, pu

    # --- current, drops, source-bus voltage ---------------------------------
    i_pu = s_pu.conjugate() / v_r.conjugate()   # I = conj(S)/conj(V_r)
    i_amps = abs(i_pu) * s_base_ph / v_base_ln  # I_pu -> amperes
    drop_line = z_line_pu * i_pu                # line drop, pu
    drop_src = z_src_pu * i_pu                  # source-impedance drop, pu
    v_source_bus = v_r + drop_line              # SourceBus = load voltage + line drop
    e_check = v_r + z_total_pu * i_pu           # must come back to 1.0 + j0
    z_load = v_r / i_pu * z_base                # load impedance at solved voltage [ohm]

    load_mag = abs(v_r)
    load_ang = cmath.phase(v_r) * 180.0 / math.pi
    src_mag = abs(v_source_bus)
    src_ang = cmath.phase(v_source_bus) * 180.0 / math.pi

    print("--- bases ---")
    print(f"V_base_LN (V)           {v_base_ln:.6f}")
    print(f"S_base_3ph (VA)         {s_3ph:.6f}")
    print(f"S_base_ph (VA)          {s_base_ph:.6f}")
    print(f"Z_base (ohm)            {z_base:.6f}")
    print("--- impedances ---")
    print(f"Z_line (ohm)            {Z_LINE.real:.6f} + j{Z_LINE.imag:.6f}")
    print(f"Z_line (pu)             {z_line_pu.real:.6f} + j{z_line_pu.imag:.6f}")
    print(f"Z_source (ohm)          {Z_SRC.real:.6f} + j{Z_SRC.imag:.6f}")
    print(f"Z_source (pu)           {z_src_pu.real:.6f} + j{z_src_pu.imag:.6f}")
    print(f"Z_total (ohm)           {z_total.real:.6f} + j{z_total.imag:.6f}")
    print(f"z = Z_total/Z_base      {z_total_pu.real:.6f} + j{z_total_pu.imag:.6f}")
    print("--- constant-power solution ---")
    print(f"S per phase (pu)        {s_pu.real:.6f} + j{s_pu.imag:.6f}")
    print(f"y = -Im(z*S)            {y:.6f}")
    print(f"discriminant            {disc:.6f}")
    print(f"x (real part of V_r)    {x:.6f}")
    print(f"V_r (pu)                {v_r.real:.6f} + j{v_r.imag:.6f}")
    print(f"LoadBus voltage         {load_mag:.6f} pu   angle {load_ang:.6f} deg")
    print(f"LoadBus voltage (LN)    {load_mag * v_base_ln:.6f} V")
    print("--- current and drops ---")
    print(f"I (pu)                  {i_pu.real:.6f} + j{i_pu.imag:.6f}")
    print(f"I magnitude (A)         {i_amps:.6f}")
    print(f"line drop (pu)          {drop_line.real:.6f} + j{drop_line.imag:.6f}")
    print(f"line drop (V)           {abs(drop_line) * v_base_ln:.6f}")
    print(f"source drop (pu)        {drop_src.real:.6f} + j{drop_src.imag:.6f}")
    print(f"source drop (V)         {abs(drop_src) * v_base_ln:.6f}")
    print(f"SourceBus voltage       {src_mag:.6f} pu   angle {src_ang:.6f} deg")
    print(f"E check V_r+z*I (pu)    {e_check.real:.6f} + j{e_check.imag:.6f}")
    print("--- load impedance at the solved voltage ---")
    print(f"Z_load (ohm)            {z_load.real:.6f} + j{z_load.imag:.6f}")

    matches = round(load_mag, 6) == expected
    if kw == DEFAULT_KW:
        print(f"FINAL: LoadBus voltage = {load_mag:.6f} pu "
              f"(pre-registered {PRE_REGISTERED_PU:.6f}, match: {matches})")
    else:
        print(f"FINAL: LoadBus voltage = {load_mag:.6f} pu "
              f"(kw={kw:.1f}, pre-registered {expected:.6f}, match: {matches})")
    return 0 if matches else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
