"""Field definitions for power system elements in the ETAP-style property editor.

Qt-free and OpenDSS-free schema module defining canonical fields, tabs,
storage paths, defaults, and live status for the 6 primary circuit classes:
Transformer, Line, Load, Vsource, Capacitor, and Generator.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class FieldDef:
    """Canonical specification for an element property field."""
    id: str
    label: str
    kind: str  # "number" | "int" | "text" | "choice" | "bool"
    unit: str = ""
    min: float | None = None
    max: float | None = None
    choices: tuple[str, ...] = ()
    tab: str = "General"
    group: str = "General"
    tier: int = 1
    dss_name: str = ""
    path: str = ""
    default: Any = None
    place_default: Any = None
    read_only: bool = False
    derived: bool = False
    show_if: tuple = ()
    live: bool = False


def get_path(params: dict[str, Any] | None, path: str) -> Any:
    """Retrieve value from params using a dotted path with integer segments."""
    if not params or not path:
        return None
    curr: Any = params
    for seg in path.split("."):
        if isinstance(curr, dict):
            if seg not in curr:
                return None
            curr = curr[seg]
        elif isinstance(curr, (list, tuple)):
            try:
                idx = int(seg)
                if idx < 0 or idx >= len(curr):
                    return None
                curr = curr[idx]
            except (ValueError, IndexError):
                return None
        else:
            return None
    return curr


def set_path(params: dict[str, Any] | None, path: str, value: Any) -> dict[str, Any]:
    """Return a deep copy of params with the value set at the given path."""
    root = copy.deepcopy(params) if params is not None else {}
    if not path:
        return root

    parts = path.split(".")
    curr: Any = root
    for i, seg in enumerate(parts[:-1]):
        next_is_int = parts[i + 1].isdigit()
        if isinstance(curr, dict):
            if seg not in curr or not isinstance(curr[seg], (dict, list)):
                curr[seg] = [] if next_is_int else {}
            curr = curr[seg]
        elif isinstance(curr, list):
            idx = int(seg)
            while len(curr) <= idx:
                curr.append([] if next_is_int else {})
            curr = curr[idx]

    last = parts[-1]
    if isinstance(curr, dict):
        curr[last] = value
    elif isinstance(curr, list):
        idx = int(last)
        while len(curr) <= idx:
            curr.append(None)
        curr[idx] = value
    return root


# Tabs per class (ordered)
TABS: dict[str, tuple[str, ...]] = {
    "transformer": ("Info", "Rating", "Impedance", "Tap", "Other"),
    "line": ("Info", "Impedance", "Rating", "Other"),
    "load": ("General", "Rating", "Other"),
    "vsource": ("General", "Source", "Other"),
    "capacitor": ("General", "Rating", "Other"),
    "generator": ("General", "Rating", "Other"),
}

TRANSFORMER_FIELDS: tuple[FieldDef, ...] = (
    # Tab 1: Info
    FieldDef(
        id="name", label="ID", kind="text", tab="Info", group="General", tier=1,
        dss_name="", path="name", default="", place_default="Xfmr1",
        live=True,  # live: Carried in core/designer/importer.py:651, Emitted in core/designer/compiler.py:483
    ),
    FieldDef(
        id="phases", label="Phases", kind="int", min=1, max=3, tab="Info", group="General", tier=1,
        dss_name="Phases", path="phases", default=3, place_default=3,
        live=True,  # live: Carried in core/designer/importer.py:651, Emitted in core/designer/compiler.py:483
    ),
    FieldDef(
        id="enabled", label="Service", kind="bool", tab="Info", group="General", tier=1,
        dss_name="Enabled", path="enabled", default=True, place_default=True,
        live=False,
    ),
    FieldDef(
        id="windings_count", label="Windings", kind="int", min=2, max=3, tab="Info", group="Windings", tier=1,
        dss_name="Windings", path="", default=2, place_default=2, read_only=True, derived=True,
        live=False,
    ),
    FieldDef(
        id="bus1", label="Bus 1", kind="text", tab="Info", group="Windings", tier=1,
        dss_name="Buses", path="", default="", place_default="", read_only=True,
        live=False,  # Connection implied by wire connectivity (Step 0f)
    ),
    FieldDef(
        id="bus2", label="Bus 2", kind="text", tab="Info", group="Windings", tier=1,
        dss_name="Buses", path="", default="", place_default="", read_only=True,
        live=False,  # Connection implied by wire connectivity (Step 0f)
    ),
    FieldDef(
        id="bus3", label="Bus 3", kind="text", tab="Info", group="Windings", tier=1,
        dss_name="Buses", path="", default="", place_default="", read_only=True,
        show_if=(("windings_count", (3,)),), live=False,
    ),

    # Tab 2: Rating
    FieldDef(
        id="wdg0_kv", label="Primary kV", kind="number", unit="kV", min=0.01, tab="Rating", group="Primary", tier=1,
        dss_name="kVs", path="windings.0.kv", default=12.47, place_default=12.47,
        live=True,  # live: Carried in core/designer/importer.py:643, Emitted in core/designer/compiler.py:470
    ),
    FieldDef(
        id="wdg0_kva", label="Primary kVA", kind="number", unit="kVA", min=0.001, tab="Rating", group="Primary", tier=1,
        dss_name="kVAs", path="windings.0.kva", default=10000.0, place_default=5000.0,
        live=True,  # live: Carried in core/designer/importer.py:644, Emitted in core/designer/compiler.py:471
    ),
    FieldDef(
        id="wdg0_conn", label="Primary Conn", kind="choice", choices=("wye", "delta"), tab="Rating", group="Primary", tier=1,
        dss_name="Conns", path="windings.0.conn", default="wye", place_default="wye",
        live=True,  # live: Carried in core/designer/importer.py:645, Emitted in core/designer/compiler.py:469
    ),
    FieldDef(
        id="wdg0_fla", label="Primary FLA", kind="number", unit="A", tab="Rating", group="Primary", tier=1,
        dss_name="", path="", default=0.0, read_only=True, derived=True,
        live=False,
    ),
    FieldDef(
        id="wdg1_kv", label="Secondary kV", kind="number", unit="kV", min=0.01, tab="Rating", group="Secondary", tier=1,
        dss_name="kVs", path="windings.1.kv", default=12.47, place_default=12.47,
        live=True,  # live: Carried in core/designer/importer.py:643, Emitted in core/designer/compiler.py:470
    ),
    FieldDef(
        id="wdg1_kva", label="Secondary kVA", kind="number", unit="kVA", min=0.001, tab="Rating", group="Secondary", tier=1,
        dss_name="kVAs", path="windings.1.kva", default=10000.0, place_default=5000.0,
        live=True,  # live: Carried in core/designer/importer.py:644, Emitted in core/designer/compiler.py:471
    ),
    FieldDef(
        id="wdg1_conn", label="Secondary Conn", kind="choice", choices=("wye", "delta"), tab="Rating", group="Secondary", tier=1,
        dss_name="Conns", path="windings.1.conn", default="wye", place_default="wye",
        live=True,  # live: Carried in core/designer/importer.py:645, Emitted in core/designer/compiler.py:469
    ),
    FieldDef(
        id="wdg1_fla", label="Secondary FLA", kind="number", unit="A", tab="Rating", group="Secondary", tier=1,
        dss_name="", path="", default=0.0, read_only=True, derived=True,
        live=False,
    ),
    FieldDef(
        id="wdg2_kv", label="Tertiary kV", kind="number", unit="kV", min=0.01, tab="Rating", group="Tertiary", tier=1,
        dss_name="kVs", path="windings.2.kv", default=12.47, place_default=12.47,
        show_if=(("windings_count", (3,)),),
        live=True,  # live: Carried in core/designer/importer.py:643, Emitted in core/designer/compiler.py:470
    ),
    FieldDef(
        id="wdg2_kva", label="Tertiary kVA", kind="number", unit="kVA", min=0.001, tab="Rating", group="Tertiary", tier=1,
        dss_name="kVAs", path="windings.2.kva", default=10000.0, place_default=5000.0,
        show_if=(("windings_count", (3,)),),
        live=True,  # live: Carried in core/designer/importer.py:644, Emitted in core/designer/compiler.py:471
    ),
    FieldDef(
        id="wdg2_conn", label="Tertiary Conn", kind="choice", choices=("wye", "delta"), tab="Rating", group="Tertiary", tier=1,
        dss_name="Conns", path="windings.2.conn", default="wye", place_default="wye",
        show_if=(("windings_count", (3,)),),
        live=True,  # live: Carried in core/designer/importer.py:645, Emitted in core/designer/compiler.py:469
    ),
    FieldDef(
        id="wdg2_fla", label="Tertiary FLA", kind="number", unit="A", tab="Rating", group="Tertiary", tier=1,
        dss_name="", path="", default=0.0, read_only=True, derived=True,
        show_if=(("windings_count", (3,)),), live=False,
    ),
    FieldDef(
        id="z_base_mva", label="Z Base", kind="number", unit="MVA", tab="Rating", group="General", tier=1,
        dss_name="", path="", default=10.0, read_only=True, derived=True, live=False,
    ),

    # Tab 3: Impedance
    FieldDef(
        id="pctloadloss", label="%R (%LoadLoss)", kind="number", unit="%", min=0.0, tab="Impedance", group="Positive Sequence", tier=2,
        dss_name="%LoadLoss", path="pctloadloss", default=0.5, place_default=0.5,
        live=True,  # live: Carried in core/designer/importer.py:653, Emitted in core/designer/compiler.py:473
    ),
    FieldDef(
        id="xhl", label="%X (XHL)", kind="number", unit="%", min=0.0, tab="Impedance", group="Positive Sequence", tier=2,
        dss_name="XHL", path="xhl", default=8.0, place_default=6.0,
        live=True,  # live: Carried in core/designer/importer.py:652, Emitted in core/designer/compiler.py:472
    ),
    FieldDef(
        id="pctz", label="%Z", kind="number", unit="%", min=0.0, tab="Impedance", group="Positive Sequence", tier=2,
        dss_name="", path="", default=8.0156, derived=True, live=False,
    ),
    FieldDef(
        id="x_over_r", label="X/R", kind="number", min=0.0, tab="Impedance", group="Positive Sequence", tier=2,
        dss_name="", path="", default=16.0, derived=True, live=False,
    ),
    FieldDef(
        id="r_over_x", label="R/X", kind="number", min=0.0, tab="Impedance", group="Positive Sequence", tier=2,
        dss_name="", path="", default=0.0625, derived=True, live=False,
    ),
    FieldDef(
        id="xht", label="XHT", kind="number", unit="%", min=0.0, tab="Impedance", group="Positive Sequence", tier=2,
        dss_name="XHT", path="xht", default=8.0, place_default=35.0, show_if=(("windings_count", (3,)),),
        live=True,  # live: Carried in core/designer/importer.py:655, Emitted in core/designer/compiler.py:481
    ),
    FieldDef(
        id="xlt", label="XLT", kind="number", unit="%", min=0.0, tab="Impedance", group="Positive Sequence", tier=2,
        dss_name="XLT", path="xlt", default=8.0, place_default=30.0, show_if=(("windings_count", (3,)),),
        live=True,  # live: Carried in core/designer/importer.py:656, Emitted in core/designer/compiler.py:481
    ),
    FieldDef(
        id="pctnoloadloss", label="%NoLoadLoss", kind="number", unit="%", min=0.0, tab="Impedance", group="No-Load", tier=3,
        dss_name="%NoLoadLoss", path="pctnoloadloss", default=0.0, place_default=0.0,
        live=True,  # live: importer.py _read_tier3_props reads, compiler.py _emit_tier3_props emits (only when set)
    ),
    FieldDef(
        id="pctimag", label="%IMag", kind="number", unit="%", min=0.0, tab="Impedance", group="No-Load", tier=3,
        dss_name="%IMag", path="pctimag", default=0.0, place_default=0.0,
        live=True,  # live: importer.py _read_tier3_props reads, compiler.py _emit_tier3_props emits (only when set)
    ),

    # Tab 4: Tap. A plain transformer's tap is a stored per-winding pu value; a
    # regulator's winding-2 tap is driven by the RegControl's tapnum instead, so
    # these Fixed Taps are the editable set only for a transformer (Step 1).
    # place_default is None on purpose: a freshly drawn transformer must NOT grow
    # tap rows, matching the importer (which carries taps only when the file set
    # them off the 1.0 default), so the compiler emits no taps=[1, 1] noise.
    FieldDef(
        id="wdg0_tap", label="Wdg 1 Tap", kind="number", unit="pu", min=0.0, tab="Tap", group="Fixed Taps", tier=2,
        dss_name="Tap", path="windings.0.tap", default=1.0, place_default=None,
        live=True,  # live: importer.py _read_winding_taps reads, compiler.py _emit_winding_taps emits taps=[...]
    ),
    FieldDef(
        id="wdg1_tap", label="Wdg 2 Tap", kind="number", unit="pu", min=0.0, tab="Tap", group="Fixed Taps", tier=2,
        dss_name="Tap", path="windings.1.tap", default=1.0, place_default=None,
        live=True,  # live: importer.py _read_winding_taps reads, compiler.py _emit_winding_taps emits taps=[...]
    ),
    # mintap/maxtap/numtaps are per-winding in OpenDSS; the file sets them on
    # winding 1, so only the winding-0 rows are modelled, and none are place-filled.
    FieldDef(
        id="wdg0_mintap", label="Min Tap", kind="number", unit="pu", min=0.0, tab="Tap", group="Fixed Taps", tier=2,
        dss_name="MinTap", path="windings.0.mintap", default=0.9, place_default=None,
        live=True,  # live: importer.py _read_winding_taps, compiler.py _emit_winding_taps (wdg=1 before taps=)
    ),
    FieldDef(
        id="wdg0_maxtap", label="Max Tap", kind="number", unit="pu", min=0.0, tab="Tap", group="Fixed Taps", tier=2,
        dss_name="MaxTap", path="windings.0.maxtap", default=1.1, place_default=None,
        live=True,  # live: importer.py _read_winding_taps, compiler.py _emit_winding_taps (wdg=1 before taps=)
    ),
    FieldDef(
        id="wdg0_numtaps", label="Num Taps", kind="int", min=1, tab="Tap", group="Fixed Taps", tier=2,
        dss_name="NumTaps", path="windings.0.numtaps", default=32, place_default=None,
        live=True,  # live: importer.py _read_winding_taps, compiler.py _emit_winding_taps (wdg=1 before taps=)
    ),

    # Tab 5: Other
    FieldDef(
        id="normhkva", label="NormHkVA", kind="number", unit="kVA", min=0.0, tab="Other", group="Ratings", tier=3,
        dss_name="NormHkVA", path="normhkva", default=0.0, place_default=0.0,
        live=True,  # live: importer.py _read_tier3_props reads, compiler.py _emit_tier3_props emits (only when non-default)
    ),
    FieldDef(
        id="emerghkva", label="EmergHkVA", kind="number", unit="kVA", min=0.0, tab="Other", group="Ratings", tier=3,
        dss_name="EmergHkVA", path="emerghkva", default=0.0, place_default=0.0,
        live=True,  # live: importer.py _read_tier3_props reads, compiler.py _emit_tier3_props emits (only when non-default)
    ),
    FieldDef(
        id="sub", label="Substation", kind="bool", tab="Other", group="General", tier=3,
        dss_name="Sub", path="sub", default=False, place_default=False, live=False,
    ),
)

LINE_FIELDS: tuple[FieldDef, ...] = (
    FieldDef(
        id="name", label="ID", kind="text", tab="Info", group="General", tier=1,
        dss_name="", path="name", default="", place_default="Line1",
        live=True,  # live: Carried in core/designer/importer.py:740, Emitted in core/designer/compiler.py:542
    ),
    FieldDef(
        id="phases", label="Phases", kind="int", min=1, max=3, tab="Info", group="General", tier=1,
        dss_name="Phases", path="phases", default=3, place_default=3,
        live=True,  # live: Carried in core/designer/importer.py:744, Emitted in core/designer/compiler.py:543
    ),
    FieldDef(
        id="length", label="Length", kind="number", min=0.0, tab="Info", group="General", tier=1,
        dss_name="Length", path="length", default=1.0, place_default=1.0,
        live=True,  # live: Carried in core/designer/importer.py:743, Emitted in core/designer/compiler.py:548
    ),
    FieldDef(
        id="units", label="Units", kind="choice", choices=("km", "kft", "m", "ft", "mi", "none"), tab="Info", group="General", tier=1,
        dss_name="Units", path="units", default="km", place_default="km",
        live=True,  # live: Carried in core/designer/importer.py:742, Emitted in core/designer/compiler.py:549
    ),
    FieldDef(
        id="bus1", label="Bus 1", kind="text", tab="Info", group="General", tier=1,
        dss_name="Bus1", path="", default="", place_default="", read_only=True,
        live=False,  # Connection implied by wire connectivity (Step 0f)
    ),
    FieldDef(
        id="bus2", label="Bus 2", kind="text", tab="Info", group="General", tier=1,
        dss_name="Bus2", path="", default="", place_default="", read_only=True,
        live=False,  # Connection implied by wire connectivity (Step 0f)
    ),
    FieldDef(
        id="linecode", label="LineCode", kind="text", tab="Impedance", group="LineCode", tier=2,
        dss_name="LineCode", path="linecode", default="", place_default="",
        live=True,  # live: Carried in core/designer/importer.py:752, Emitted in core/designer/compiler.py:554
    ),
    FieldDef(
        id="r1", label="R1", kind="number", unit="ohm", min=0.0, tab="Impedance", group="Sequence", tier=2,
        dss_name="R1", path="r1", default=0.12, place_default=0.12,
        live=False,  # live=False: fixture roundtrip shows R1 differs (linecode expansion vs file)
    ),
    FieldDef(
        id="x1", label="X1", kind="number", unit="ohm", min=0.0, tab="Impedance", group="Sequence", tier=2,
        dss_name="X1", path="x1", default=0.38, place_default=0.38,
        live=False,  # live=False: fixture roundtrip shows X1 differs (linecode expansion vs file)
    ),
    FieldDef(
        id="r0", label="R0", kind="number", unit="ohm", min=0.0, tab="Impedance", group="Sequence", tier=2,
        dss_name="R0", path="r0", default=0.4, place_default=0.4,
        live=False,  # live=False: fixture roundtrip shows R0 differs (linecode expansion vs file)
    ),
    FieldDef(
        id="x0", label="X0", kind="number", unit="ohm", min=0.0, tab="Impedance", group="Sequence", tier=2,
        dss_name="X0", path="x0", default=1.2, place_default=1.2,
        live=False,  # live=False: fixture roundtrip shows X0 differs (linecode expansion vs file)
    ),
    FieldDef(
        id="c1", label="C1", kind="number", unit="nF", min=0.0, tab="Impedance", group="Sequence", tier=2,
        dss_name="C1", path="c1", default=0.0, place_default=0.0,
        live=False,  # live=False: fixture roundtrip shows C1 differs (linecode expansion vs file)
    ),
    FieldDef(
        id="c0", label="C0", kind="number", unit="nF", min=0.0, tab="Impedance", group="Sequence", tier=2,
        dss_name="C0", path="c0", default=0.0, place_default=0.0,
        live=False,  # live=False: fixture roundtrip shows C0 differs (linecode expansion vs file)
    ),
    FieldDef(
        id="normamps", label="NormAmps", kind="number", unit="A", min=0.0, tab="Rating", group="Ratings", tier=3,
        dss_name="NormAmps", path="normamps", default=400.0, place_default=400.0,
        live=False,  # Importer drops line normamps; compiler emits default fallback
    ),
    FieldDef(
        id="emergamps", label="EmergAmps", kind="number", unit="A", min=0.0, tab="Rating", group="Ratings", tier=3,
        dss_name="EmergAmps", path="emergamps", default=600.0, place_default=600.0,
        live=False,
    ),
)

LOAD_FIELDS: tuple[FieldDef, ...] = (
    FieldDef(
        id="name", label="ID", kind="text", tab="General", group="General", tier=1,
        dss_name="", path="name", default="", place_default="Load1",
        live=True,  # live: Carried in core/designer/importer.py:789, Emitted in core/designer/compiler.py:678
    ),
    FieldDef(
        id="phases", label="Phases", kind="int", min=1, max=3, tab="General", group="General", tier=1,
        dss_name="Phases", path="phases", default=3, place_default=3,
        live=True,  # live: Carried in core/designer/importer.py:792, Emitted in core/designer/compiler.py:679
    ),
    FieldDef(
        id="bus1", label="Bus 1", kind="text", tab="General", group="General", tier=1,
        dss_name="Bus1", path="", default="", place_default="", read_only=True,
        live=False,  # Connection implied by wire connectivity (Step 0f)
    ),
    FieldDef(
        id="kv", label="kV", kind="number", unit="kV", min=0.01, tab="Rating", group="Rating", tier=1,
        dss_name="kV", path="kv", default=12.47, place_default=12.47,
        live=True,  # live: Carried in core/designer/importer.py:789, Emitted in core/designer/compiler.py:682
    ),
    FieldDef(
        id="kw", label="kW", kind="number", unit="kW", min=0.0, tab="Rating", group="Power", tier=1,
        dss_name="kW", path="kw", default=100.0, place_default=100.0,
        live=True,  # live: Carried in core/designer/importer.py:789, Emitted in core/designer/compiler.py:683
    ),
    FieldDef(
        id="pf", label="Power Factor", kind="number", min=-1.0, max=1.0, tab="Rating", group="Power", tier=2,
        dss_name="PF", path="pf", default=0.88, place_default=0.95,
        live=True,  # live: Carried in core/designer/importer.py:790, Emitted in core/designer/compiler.py:684
    ),
    FieldDef(
        id="kvar", label="kvar", kind="number", unit="kvar", tab="Rating", group="Power", tier=2,
        dss_name="kvar", path="kvar", default=0.0, place_default=0.0,
        live=False,  # Dropped by importer in favour of pf; compiler currently emits kw+pf
    ),
    FieldDef(
        id="conn", label="Connection", kind="choice", choices=("wye", "delta"), tab="Rating", group="General", tier=1,
        dss_name="Conn", path="conn", default="wye", place_default="wye",
        live=True,  # live: Carried in core/designer/importer.py:791, Emitted in core/designer/compiler.py:685
    ),
    FieldDef(
        id="model", label="Model Code", kind="int", min=1, max=8, tab="Rating", group="Model", tier=1,
        dss_name="Model", path="model", default=1, place_default=1,
        live=True,  # live: Carried in core/designer/importer.py:793, Emitted in core/designer/compiler.py:686
    ),
    FieldDef(
        id="vminpu", label="Vminpu", kind="number", unit="pu", min=0.0, tab="Rating", group="Limits", tier=2,
        dss_name="Vminpu", path="vminpu", default=0.95, place_default=0.85,
        live=True,  # live: Carried in core/designer/importer.py:796, Emitted in core/designer/compiler.py:689
    ),
    FieldDef(
        id="vmaxpu", label="Vmaxpu", kind="number", unit="pu", min=0.0, tab="Rating", group="Limits", tier=2,
        dss_name="Vmaxpu", path="vmaxpu", default=1.05, place_default=1.05,
        live=False,
    ),
    FieldDef(
        id="kva", label="kVA", kind="number", unit="kVA", min=0.0, tab="Rating", group="Power", tier=1,
        dss_name="", path="", default=0.0, read_only=True, derived=True,
        live=False,
    ),
    FieldDef(
        id="fla", label="Full-Load Amps", kind="number", unit="A", min=0.0, tab="Rating", group="Power", tier=1,
        dss_name="", path="", default=0.0, read_only=True, derived=True,
        live=False,
    ),
    FieldDef(
        id="loadshape", label="Load Shape", kind="text", tab="Other", group="Profile", tier=3,
        dss_name="Daily", path="loadshape", default="", place_default="",
        live=True,  # live: Carried in core/designer/importer.py:799, Emitted in core/designer/compiler.py:694
    ),
)

#: The two spellings of a Vsource's short-circuit spec, as the dialog's
#: "Specify by" combo shows them. They describe the same fact, so a drawing
#: carries exactly one of them at a time (app/dialogs/vsource_dialog.py drops
#: the other set's keys when the choice changes).
VSOURCE_SPEC_MVA = "MVA short-circuit"
VSOURCE_SPEC_Z = "Impedance"

#: Which params each spelling states, keyed by the labels above.
VSOURCE_SPEC_KEYS: dict[str, tuple[str, ...]] = {
    VSOURCE_SPEC_MVA: ("mvasc3", "mvasc1"),
    VSOURCE_SPEC_Z: ("r1", "x1", "r0", "x0"),
}


def vsource_spec(params: dict[str, Any] | None) -> str:
    """Which short-circuit spec a Vsource states (derived, never stored).

    Any of mvasc3/mvasc1 means the MVA rating; failing that, any of
    r1/x1/r0/x0 means the explicit impedance; neither means the set the
    compiler emits by default (the MVA rating).
    """
    p = params or {}
    if any(p.get(k) is not None for k in VSOURCE_SPEC_KEYS[VSOURCE_SPEC_MVA]):
        return VSOURCE_SPEC_MVA
    if any(p.get(k) is not None for k in VSOURCE_SPEC_KEYS[VSOURCE_SPEC_Z]):
        return VSOURCE_SPEC_Z
    return VSOURCE_SPEC_MVA


VSOURCE_FIELDS: tuple[FieldDef, ...] = (
    FieldDef(
        id="name", label="ID", kind="text", tab="General", group="General", tier=1,
        dss_name="", path="name", default="", place_default="Source1",
        live=True,  # live: Carried in core/designer/importer.py:602, Emitted in core/designer/compiler.py:281
    ),
    FieldDef(
        id="phases", label="Phases", kind="int", min=1, max=3, tab="General", group="General", tier=1,
        dss_name="Phases", path="phases", default=3, place_default=3,
        live=True,  # live: Carried in core/designer/importer.py:603, Emitted in core/designer/compiler.py:259
    ),
    FieldDef(
        id="bus1", label="Bus 1", kind="text", tab="General", group="General", tier=1,
        dss_name="Bus1", path="", default="", place_default="", read_only=True,
        live=False,  # Connection implied by wire connectivity (Step 0f)
    ),
    FieldDef(
        id="basekv", label="Base kV", kind="number", unit="kV", min=0.01, tab="Source", group="Rating", tier=1,
        dss_name="BasekV", path="basekv", default=115.0, place_default=12.47,
        live=True,  # live: Carried in core/designer/importer.py:602, Emitted in core/designer/compiler.py:257
    ),
    FieldDef(
        id="pu", label="Per Unit", kind="number", unit="pu", min=0.01, tab="Source", group="Rating", tier=1,
        dss_name="pu", path="pu", default=1.0, place_default=1.0,
        live=True,  # live: Carried in core/designer/importer.py:603, Emitted in core/designer/compiler.py:258
    ),
    FieldDef(
        id="angle", label="Angle", kind="number", unit="deg", tab="Source", group="Rating", tier=1,
        dss_name="Angle", path="angle", default=0.0, place_default=0.0,
        live=True,  # live: Carried in core/designer/importer.py:604, Emitted in core/designer/compiler.py:260
    ),
    FieldDef(
        id="spec", label="Specify by", kind="choice",
        choices=(VSOURCE_SPEC_MVA, VSOURCE_SPEC_Z),
        tab="Source", group="Short Circuit", tier=1,
        dss_name="", path="", default=VSOURCE_SPEC_MVA,
        live=False,  # Derived from which set is present (vsource_spec); never stored
    ),
    FieldDef(
        id="mvasc3", label="MVAsc3", kind="number", unit="MVA", min=0.001, tab="Source", group="Short Circuit", tier=2,
        dss_name="MVAsc3", path="mvasc3", default=2000.0, place_default=2000.0,
        show_if=(("spec", (VSOURCE_SPEC_MVA,)),),
        live=True,  # live: Carried in core/designer/importer.py:605, Emitted in core/designer/compiler.py:272
    ),
    FieldDef(
        id="mvasc1", label="MVAsc1", kind="number", unit="MVA", min=0.001, tab="Source", group="Short Circuit", tier=2,
        dss_name="MVAsc1", path="mvasc1", default=2100.0, place_default=2100.0,
        show_if=(("spec", (VSOURCE_SPEC_MVA,)),),
        live=True,  # live: Carried in core/designer/importer.py:606, Emitted in core/designer/compiler.py:273
    ),
    FieldDef(
        id="r1", label="R1", kind="number", unit="ohm", min=0.0, tab="Source", group="Impedance", tier=2,
        dss_name="R1", path="r1", default=None, place_default=None,
        show_if=(("spec", (VSOURCE_SPEC_Z,)),),
        live=False,  # Importer converts explicit R1/X1 to MVAsc
    ),
    FieldDef(
        id="x1", label="X1", kind="number", unit="ohm", min=0.0, tab="Source", group="Impedance", tier=2,
        dss_name="X1", path="x1", default=None, place_default=None,
        show_if=(("spec", (VSOURCE_SPEC_Z,)),),
        live=False,  # Importer converts explicit R1/X1 to MVAsc
    ),
    FieldDef(
        id="r0", label="R0", kind="number", unit="ohm", min=0.0, tab="Source", group="Impedance", tier=2,
        dss_name="R0", path="r0", default=None, place_default=None,
        show_if=(("spec", (VSOURCE_SPEC_Z,)),), live=False,
    ),
    FieldDef(
        id="x0", label="X0", kind="number", unit="ohm", min=0.0, tab="Source", group="Impedance", tier=2,
        dss_name="X0", path="x0", default=None, place_default=None,
        show_if=(("spec", (VSOURCE_SPEC_Z,)),), live=False,
    ),
)

CAPACITOR_FIELDS: tuple[FieldDef, ...] = (
    FieldDef(
        id="name", label="ID", kind="text", tab="General", group="General", tier=1,
        dss_name="", path="name", default="", place_default="Cap1",
        live=True,  # live: Carried in core/designer/importer.py:814, Emitted in core/designer/compiler.py:698
    ),
    FieldDef(
        id="phases", label="Phases", kind="int", min=1, max=3, tab="General", group="General", tier=1,
        dss_name="Phases", path="phases", default=3, place_default=1,
        live=True,  # live: Carried in core/designer/importer.py:817, Emitted in core/designer/compiler.py:699
    ),
    FieldDef(
        id="enabled", label="Status", kind="bool", tab="General", group="General", tier=1,
        dss_name="Enabled", path="enabled", default=True, place_default=True,
        live=False,  # Emitted by compiler.py:876 only when False
    ),
    FieldDef(
        id="bus1", label="Bus 1", kind="text", tab="General", group="General", tier=1,
        dss_name="Bus1", path="", default="", place_default="", read_only=True,
        live=False,  # Connection implied by wire connectivity (Step 0f)
    ),
    FieldDef(
        id="kv", label="kV", kind="number", unit="kV", min=0.01, tab="Rating", group="Rating", tier=1,
        dss_name="kV", path="kv", default=12.47, place_default=12.47,
        live=True,  # live: Carried in core/designer/importer.py:814, Emitted in core/designer/compiler.py:702
    ),
    FieldDef(
        id="kvar", label="kvar", kind="number", unit="kvar", min=0.0, tab="Rating", group="Rating", tier=1,
        dss_name="kvar", path="kvar", default=1200.0, place_default=600.0,
        live=True,  # live: Carried in core/designer/importer.py:815, Emitted in core/designer/compiler.py:703
    ),
    FieldDef(
        id="conn", label="Connection", kind="choice", choices=("wye", "delta"), tab="Rating", group="Rating", tier=1,
        dss_name="Conn", path="conn", default="wye", place_default="wye",
        live=True,  # live: Carried in core/designer/importer.py:816, Emitted in core/designer/compiler.py:704
    ),
    FieldDef(
        id="numsteps", label="Num Steps", kind="int", min=1, tab="Rating", group="Steps", tier=2,
        dss_name="NumSteps", path="numsteps", default=1, place_default=1,
        live=True,  # live: Carried in core/designer/importer.py:818, Emitted in core/designer/compiler.py:705
    ),
    FieldDef(
        id="kvperpstep", label="kvar per Step", kind="number", unit="kvar", tab="Rating", group="Steps", tier=2,
        dss_name="", path="", default=0.0, read_only=True, derived=True,
        live=False,  # Derived: kvar / numsteps (compiler.py:856)
    ),
    FieldDef(
        id="normamps", label="NormAmps", kind="number", unit="A", min=0.0, tab="Rating", group="Ratings", tier=3,
        dss_name="NormAmps", path="normamps", default=None, place_default=None,
        live=False,  # Ignored by compiler.py:707
    ),
    FieldDef(
        id="emergamps", label="EmergAmps", kind="number", unit="A", min=0.0, tab="Rating", group="Ratings", tier=3,
        dss_name="EmergAmps", path="emergamps", default=None, place_default=None, live=False,
    ),
)

GENERATOR_FIELDS: tuple[FieldDef, ...] = (
    FieldDef(
        id="name", label="ID", kind="text", tab="General", group="General", tier=1,
        dss_name="", path="name", default="", place_default="Gen1",
        live=True,  # live: Carried in core/designer/importer.py:854, Emitted in core/designer/compiler.py:734
    ),
    FieldDef(
        id="phases", label="Phases", kind="int", min=1, max=3, tab="General", group="General", tier=1,
        dss_name="Phases", path="phases", default=3, place_default=3,
        live=True,  # live: Carried in core/designer/importer.py:856, Emitted in core/designer/compiler.py:735
    ),
    FieldDef(
        id="bus1", label="Bus 1", kind="text", tab="General", group="General", tier=1,
        dss_name="Bus1", path="", default="", place_default="", read_only=True,
        live=False,  # Connection implied by wire connectivity (Step 0f)
    ),
    FieldDef(
        id="kv", label="kV", kind="number", unit="kV", min=0.01, tab="Rating", group="Rating", tier=1,
        dss_name="kV", path="kv", default=12.47, place_default=12.47,
        live=True,  # live: Carried in core/designer/importer.py:854, Emitted in core/designer/compiler.py:738
    ),
    FieldDef(
        id="kw", label="kW", kind="number", unit="kW", min=0.0, tab="Rating", group="Power", tier=1,
        dss_name="kW", path="kw", default=1000.0, place_default=1000.0,
        live=True,  # live: Carried in core/designer/importer.py:855, Emitted in core/designer/compiler.py:739
    ),
    FieldDef(
        id="pf", label="Power Factor", kind="number", min=-1.0, max=1.0, tab="Rating", group="Power", tier=2,
        dss_name="PF", path="pf", default=1.0, place_default=1.0,
        live=True,  # live: Carried in core/designer/importer.py:855, Emitted in core/designer/compiler.py:740
    ),
    FieldDef(
        id="kvar", label="kvar", kind="number", unit="kvar", tab="Rating", group="Power", tier=2,
        dss_name="kvar", path="kvar", default=0.0, place_default=0.0, live=False,
    ),
    FieldDef(
        id="conn", label="Connection", kind="choice", choices=("wye", "delta"), tab="Rating", group="General", tier=1,
        dss_name="Conn", path="conn", default="wye", place_default="wye",
        live=False,  # Importer drops generator conn
    ),
    FieldDef(
        id="model", label="Model Code", kind="int", min=1, max=8, tab="Rating", group="Model", tier=1,
        dss_name="Model", path="model", default=1, place_default=1,
        live=True,  # live: Carried in core/designer/importer.py:857, Emitted in core/designer/compiler.py:742
    ),
    FieldDef(
        id="vpu", label="Vpu", kind="number", unit="pu", min=0.0, tab="Rating", group="Model", tier=2,
        dss_name="Vpu", path="vpu", default=1.0, place_default=1.02,
        show_if=(("model", (3,)),), live=False,
        # Emitted for model 3 only in compiler.py:909-911, not read by importer
    ),
    FieldDef(
        id="vminpu", label="Vminpu", kind="number", unit="pu", min=0.0, tab="Rating", group="Limits", tier=3,
        dss_name="Vminpu", path="vminpu", default=None, place_default=None,
        live=False,  # Emitted only when file sets it (compiler.py:915)
    ),
    FieldDef(
        id="vmaxpu", label="Vmaxpu", kind="number", unit="pu", min=0.0, tab="Rating", group="Limits", tier=3,
        dss_name="Vmaxpu", path="vmaxpu", default=None, place_default=None,
        live=False,  # Emitted only when file sets it (compiler.py:915)
    ),
)

FIELD_DEFS: dict[str, tuple[FieldDef, ...]] = {
    "transformer": TRANSFORMER_FIELDS,
    "line": LINE_FIELDS,
    "load": LOAD_FIELDS,
    "vsource": VSOURCE_FIELDS,
    "capacitor": CAPACITOR_FIELDS,
    "generator": GENERATOR_FIELDS,
}


def fields_for(
    kind: str,
    tab: str | None = None,
    max_tier: int = 3,
    live_only: bool = False,
) -> tuple[FieldDef, ...]:
    """Return filtered FieldDefs for the specified element kind."""
    defs = FIELD_DEFS.get(kind.lower(), ())
    result: list[FieldDef] = []
    for f in defs:
        if tab is not None and f.tab.lower() != tab.lower():
            continue
        if f.tier > max_tier:
            continue
        if live_only and not f.live:
            continue
        result.append(f)
    return tuple(result)


def effective_value(kind: str, params: dict[str, Any] | None, field_id: str) -> Any:
    """Return parameter value if present in params, else the OpenDSS default."""
    defs = FIELD_DEFS.get(kind.lower(), ())
    target: FieldDef | None = None
    for f in defs:
        if f.id == field_id:
            target = f
            break
    if target is None:
        return None

    if target.path:
        val = get_path(params, target.path)
        if val is not None:
            return val
    elif params and field_id in params:
        val = params[field_id]
        if val is not None:
            return val
    return target.default
