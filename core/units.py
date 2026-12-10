"""
core/units.py — OpenDSS length and connection unit constants.

OpenDSS length units (from the LineCode/Line Units property):
    0 = none
    1 = mi  (miles)
    2 = kft (thousands of feet)
    3 = km
    4 = m   (meters)
    5 = ft  (feet)
    6 = in  (inches)
    7 = cm
    8 = mm

Connection types:
    0 = wye (Y)
    1 = delta
"""

LENGTH_UNITS = {
    0: ("none", 1.0),
    1: ("mi", 1609.344),
    2: ("kft", 304.8),
    3: ("km", 1000.0),
    4: ("m", 1.0),
    5: ("ft", 0.3048),
    6: ("in", 0.0254),
    7: ("cm", 0.01),
    8: ("mm", 0.001),
}

CONN_NAMES = {0: "wye", 1: "delta"}

CONN_DISPLAY = {0: "Wye (Y)", 1: "Delta"}


def get_length_unit_name(code: int) -> str:
    return LENGTH_UNITS.get(code, ("unknown", 1.0))[0]


def length_to_meters(code: int, length: float) -> float:
    """Convert a length in the given unit to meters."""
    _, factor = LENGTH_UNITS.get(code, (1, 1.0))
    return length * factor
