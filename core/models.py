"""
core/models.py — Plain dataclasses for circuit elements and results.

No Qt imports here. These are used by the loader and the GUI.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


V_VIOLATION_LOW = 0.95
V_WARNING_LOW = 0.98
V_WARNING_HIGH = 1.02
V_VIOLATION_HIGH = 1.05

#: Severity bands for a voltage violation, expressed as the deviation of the
#: offending per-unit value beyond the violated limit.
V_SEVERITY_MINOR_PU = 0.02    #: deviation under 0.02 is "minor"
V_SEVERITY_MODERATE_PU = 0.03 #: deviation 0.02–0.03 is "moderate"
V_SEVERITY_SEVERE_PU = 0.03   #: deviation over 0.03 is "severe"

#: Candidate tap step size for the what-if trials (one regulator step).
VVA_TAP_STEP = 1
#: Candidate capacitor / reactor sizes tried at a violating bus, in kvar.
VVA_CAPACITOR_KVARS = (100.0, 300.0, 600.0)
VVA_REACTOR_KVARS = (100.0, 300.0, 600.0)
#: Maximum number of ranked candidate fixes returned in the report.
VVA_MAX_CANDIDATES = 10


@dataclass
class BusInfo:
    name: str
    x: float = 0.0
    y: float = 0.0
    coorddefined: bool = False
    kv_base: float = 0.0
    num_nodes: int = 0
    nodes: list[int] = field(default_factory=list)
    #: The solved voltage at every bus node, in per unit.
    #:
    #: ONE ENTRY PER NODE, not per phase: a bus with nodes [2, 3] has two
    #: entries. For a three-phase bus (nodes 1, 2, 3) that is one per phase,
    #: which is why the field is named after the phase.
    voltage_pu_per_phase: list[float] = field(default_factory=list)
    #: The solved voltage ANGLE at every bus node, in degrees. Same length and
    #: same order as `voltage_pu_per_phase`.
    voltage_angle_per_phase: list[float] = field(default_factory=list)
    #: The bus node each entry of the per-phase lists belongs to, in the same
    #: order. A node the solver reported no voltage for is left out of the
    #: lists, so the node numbers are what line the columns up.
    phase_nodes: list[int] = field(default_factory=list)
    voltage_pu_avg: float = 1.0
    voltage_pu_worst: float = 1.0
    voltage_angle_deg: float = 0.0
    is_estimated: bool = False
    #: The CONNECTED LOAD's power, in kW and kvar: what the bus supplies to
    #: the Load elements sitting on it, not the net flow through it.
    kw: float = 0.0
    kvar: float = 0.0
    #: The connected load's power per bus node, in kW and kvar. Same length
    #: and order as `voltage_pu_per_phase`.
    kw_per_phase: list[float] = field(default_factory=list)
    kvar_per_phase: list[float] = field(default_factory=list)
    #: The current in every bus node, in amperes: the LARGEST current flowing
    #: in that conductor among the elements connected to the bus. At a bus the
    #: feeder passes through, that is the feeder current; at a bus with a load
    #: on it, it is whichever of the two is bigger.
    bus_current_mag_per_phase: list[float] = field(default_factory=list)
    #: The current of the connected load, per bus node, in amperes. Zero at a
    #: bus with no load on it.
    load_current_mag_per_phase: list[float] = field(default_factory=list)

    @property
    def voltage_pu_min(self) -> float:
        return min(self.voltage_pu_per_phase) if self.voltage_pu_per_phase else self.voltage_pu_worst

    @property
    def voltage_pu_max(self) -> float:
        return max(self.voltage_pu_per_phase) if self.voltage_pu_per_phase else self.voltage_pu_worst

    @property
    def voltage_pu_display(self) -> float:
        if self.voltage_pu_min < V_VIOLATION_LOW:
            return self.voltage_pu_min
        if self.voltage_pu_max > V_VIOLATION_HIGH:
            return self.voltage_pu_max
        return self.voltage_pu_worst

    def voltage_color(self) -> str:
        if self.voltage_pu_min < V_VIOLATION_LOW:
            return "#E74C3C"
        if self.voltage_pu_max > V_VIOLATION_HIGH:
            return "#F39C12"
        return "#27AE60"


@dataclass
class ElementInfo:
    class_name: str
    name: str
    full_name: str
    buses: list[str] = field(default_factory=list)
    bus1: str = ""
    bus2: str = ""
    phases: int = 3
    properties: dict[str, Any] = field(default_factory=dict)

    def base_buses(self) -> list[str]:
        return [b.split(".")[0] for b in self.buses]

    def primary_bus(self) -> str:
        return self.buses[0].split(".")[0] if self.buses else ""


@dataclass
class LineInfo(ElementInfo):
    length: float = 0.0
    units_code: int = 5
    linecode: str = ""
    is_switch: bool = False
    r1: float = 0
    x1: float = 0
    norm_amps: float = 0


@dataclass
class TransformerInfo(ElementInfo):
    num_windings: int = 2
    xhl: float = 0
    windings: list[dict] = field(default_factory=list)


@dataclass
class LoadInfo(ElementInfo):
    kw: float = 0
    kvar: float = 0
    kv: float = 0
    conn: str = "wye"
    pf: float = 0


@dataclass
class CapacitorInfo(ElementInfo):
    kvar: float = 0
    kv: float = 0


@dataclass
class SourceInfo(ElementInfo):
    kv: float = 0
    pu: float = 1.0


@dataclass
class RegControlInfo(ElementInfo):
    transformer: str = ""
    vreg: float = 0
    band: float = 0
    is_reversible: bool = False


@dataclass
class CircuitData:
    buses: list[BusInfo] = field(default_factory=list)
    elements: list[ElementInfo] = field(default_factory=list)
    buses_by_class: dict[str, list[Any]] = field(default_factory=dict)
    solution: dict[str, Any] = field(default_factory=dict)
    classes_found: list[str] = field(default_factory=list)
    property_errors: list[str] = field(default_factory=list)
    definitions: dict[str, list[ElementInfo]] = field(default_factory=dict)
    load_warnings: list[str] = field(default_factory=list)

    def elements_of(self, class_name: str) -> list[ElementInfo]:
        return [e for e in self.elements if e.class_name == class_name]

    def bus_by_name(self, name: str) -> BusInfo | None:
        for b in self.buses:
            if b.name == name or b.name.split(".")[0] == name:
                return b
        return None
