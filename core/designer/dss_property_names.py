"""Static OpenDSS property name metadata and resolution helpers.

Generated once from tests/designer/fixtures/dss_property_names.json.
No OpenDSS engine or Qt imports.
"""
from __future__ import annotations

# Canonical property names per class from tests/designer/fixtures/dss_property_names.json
PROPERTY_NAMES: dict[str, tuple[str, ...]] = {
    "transformer": (
        "Phases", "Windings", "Wdg", "Bus", "Conn", "kV", "kVA", "Tap",
        "%R", "RNeut", "XNeut", "Buses", "Conns", "kVs", "kVAs", "Taps",
        "XHL", "XHT", "XLT", "XSCArray", "Thermal", "n", "m", "FLRise",
        "HSRise", "%LoadLoss", "%NoLoadLoss", "NormHkVA", "EmergHkVA", "Sub",
        "MaxTap", "MinTap", "NumTaps", "SubName", "%IMag", "ppm_Antifloat",
        "%Rs", "Bank", "XfmrCode", "XRConst", "X12", "X13", "X23",
        "LeadLag", "WdgCurrents", "Core", "RDCOhms", "Seasons", "Ratings",
        "NormAmps", "EmergAmps", "FaultRate", "pctPerm", "Repair", "BaseFreq",
        "Enabled", "Like",
    ),
    "line": (
        "Bus1", "Bus2", "LineCode", "Length", "Phases", "R1", "X1", "R0",
        "X0", "C1", "C0", "RMatrix", "XMatrix", "CMatrix", "Switch", "Rg",
        "Xg", "rho", "Geometry", "Units", "Spacing", "Wires", "EarthModel",
        "CNCables", "TSCables", "B1", "B0", "Seasons", "Ratings", "LineType",
        "NormAmps", "EmergAmps", "FaultRate", "pctPerm", "Repair", "BaseFreq",
        "Enabled", "Like",
    ),
    "load": (
        "Phases", "Bus1", "kV", "kW", "PF", "Model", "Yearly", "Daily",
        "Duty", "Growth", "Conn", "kvar", "RNeut", "XNeut", "Status",
        "Class", "VMinpu", "VMaxpu", "VMinNorm", "VMinEmerg", "XfkVA",
        "AllocationFactor", "kVA", "%Mean", "%StdDev", "CVRWatts", "CVRVars",
        "kWh", "kWhDays", "CFactor", "CVRCurve", "NumCust", "ZIPV",
        "%SeriesRL", "RelWeight", "VLowpu", "puXHarm", "XRHarm", "Spectrum",
        "BaseFreq", "Enabled", "Like",
    ),
    "vsource": (
        "Bus1", "BasekV", "pu", "Angle", "Frequency", "Phases", "MVASC3",
        "MVASC1", "X1R1", "X0R0", "Isc3", "Isc1", "R1", "X1", "R0", "X0",
        "ScanType", "Sequence", "Bus2", "Z1", "Z0", "Z2", "puZ1", "puZ0",
        "puZ2", "BaseMVA", "Yearly", "Daily", "Duty", "Model", "puZIdeal",
        "Spectrum", "BaseFreq", "Enabled", "Like",
    ),
    "capacitor": (
        "Bus1", "Bus2", "Phases", "kvar", "kV", "Conn", "CMatrix", "Cuf",
        "R", "XL", "Harm", "NumSteps", "States", "NormAmps", "EmergAmps",
        "FaultRate", "pctPerm", "Repair", "BaseFreq", "Enabled", "Like",
    ),
    "generator": (
        "Phases", "Bus1", "kV", "kW", "PF", "kvar", "Model", "VMinpu",
        "VMaxpu", "Yearly", "Daily", "Duty", "DispMode", "DispValue", "Conn",
        "Status", "Class", "Vpu", "Maxkvar", "Minkvar", "PVFactor", "ForceOn",
        "kVA", "MVA", "Xd", "Xdp", "Xdpp", "H", "D", "UserModel", "UserData",
        "ShaftModel", "ShaftData", "DutyStart", "DebugTrace", "Balanced",
        "XRdp", "UseFuel", "FuelkWh", "%Fuel", "%Reserve", "Refuel",
        "DynamicEq", "DynOut", "Spectrum", "BaseFreq", "Enabled", "Like",
    ),
}

# Aliases for class kinds
_KIND_MAP: dict[str, str] = {
    "transformer": "transformer",
    "line": "line",
    "load": "load",
    "vsource": "vsource",
    "capacitor": "capacitor",
    "generator": "generator",
    "regulator": "transformer",
    "breaker": "line",
    "fuse": "line",
    "recloser": "line",
    "relay": "line",
}

# Bus and terminal properties managed solely by diagram connectivity
CONNECTIVITY_PROPS: frozenset[str] = frozenset({
    "bus1", "bus2", "bus3", "buses", "bus", "terminal", "element",
    "monitoredobj", "switchedobj",
})

# Copy directives that copy another element's configuration
NEVER_EXTRA: frozenset[str] = frozenset({
    "like",
})

# Properties whose value references another named OpenDSS object
REFERENCE_PROPS: frozenset[str] = frozenset({
    "daily", "yearly", "duty", "growth", "spectrum", "xfmrcode",
    "linecode", "spacing", "wires", "geometry", "cncables", "tscables",
    "earthmodel", "cvrcurve", "usermodel", "shaftmodel", "tcc_curve",
    "loadshape",
})

# Transformer order-dependent per-winding scalars (to be modelled in piece 4b)
PER_WINDING_PROPS: frozenset[str] = frozenset({
    "wdg", "tap", "mintap", "maxtap", "numtaps", "%r", "%resistance",
    "rneut", "xneut", "kv", "kva", "conn", "taps", "conns", "kvs", "kvas",
    "%rs", "rdcohms",
})


def resolve_name(kind: str, raw: str) -> str | None:
    """Resolve a raw property name to canonical casing for kind.

    First tries case-insensitive exact match.
    Then tries unique prefix match as allowed by OpenDSS.
    Returns canonical name if unambiguous, else None.
    """
    if not raw:
        return None
    canonical_kind = _KIND_MAP.get(kind.lower())
    if not canonical_kind:
        return None
    props = PROPERTY_NAMES.get(canonical_kind, ())
    raw_lower = raw.lower()

    # 1. Exact match (case-insensitive)
    for p in props:
        if p.lower() == raw_lower:
            return p

    # 2. Unique-prefix match (case-insensitive)
    matches = [p for p in props if p.lower().startswith(raw_lower)]
    if len(matches) == 1:
        return matches[0]

    return None
