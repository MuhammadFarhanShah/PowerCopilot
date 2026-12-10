"""core/builder/model.py — Qt-free model of a drawn one-line circuit.

Tier 1 components only for now: Bus, Source, Line, Load. Nothing here imports Qt,
OpenDSS or the filesystem: the model is plain data, so it can be produced by the
canvas, by a saved project file, or by a test, and it can be reasoned about
without an engine.

Cross-references are BY NAME (a Line names its two buses, a Load names its bus).
That is how OpenDSS addresses buses, how a drawing will serialize to project
JSON, and it keeps exactly one implementation of "which bus is this element
attached to?" — the one in emit.py.

Electrical fields that change the answer (impedances, kV, vminpu) are REQUIRED,
never defaulted: a missing value must be a construction error, not a silent
OpenDSS default the user never chose.
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Bus:
    """A node bar: a name, a base kV, and the phases present at it."""

    name: str
    base_kv: float
    phases: int = 3
    #: Node numbers used in terminal lists. Empty means "all phases", i.e. 1..phases.
    nodes: tuple[int, ...] = ()

    def node_numbers(self) -> tuple[int, ...]:
        """Node numbers for this bus, defaulting to every phase in order."""
        if self.nodes:
            return tuple(self.nodes)
        return tuple(range(1, self.phases + 1))

    def terminal(self) -> str:
        """OpenDSS terminal text for this bus, for example ``LoadBus.1.2.3``."""
        return f"{self.name}." + ".".join(str(node) for node in self.node_numbers())


@dataclass
class Source:
    """The circuit's voltage source (OpenDSS ``Vsource.source``).

    There is deliberately no ``name``: OpenDSS's ``New Circuit.<name>`` command
    creates exactly one source, always called ``source``. ``r1``/``x1`` (and
    ``r0``/``x0``) are the source's internal impedance in ohms, per phase, so the
    short-circuit strength is stated explicitly instead of left to ``MVAsc3``.
    """

    bus: str
    base_kv: float
    r1: float
    x1: float
    r0: float
    x0: float
    pu: float = 1.0
    phases: int = 3
    angle_deg: float = 0.0


@dataclass
class Line:
    """A series line or cable between two buses (OpenDSS ``Line``).

    ``r1``/``x1``/``r0``/``x0`` are per unit length in ``units`` and the total is
    ``value * length``, which is OpenDSS's own convention for a line that carries
    its impedances directly instead of a ``LineCode``. There is no capacitance in
    Tier 1, so a line is a pure series impedance.
    """

    name: str
    bus1: str
    bus2: str
    r1: float
    x1: float
    r0: float
    x0: float
    length: float
    units: str = "mi"
    phases: int = 3
    normamps: float | None = None


@dataclass
class Load:
    """A lumped load at one bus (OpenDSS ``Load``).

    ``model`` and ``vminpu`` are explicit because they decide the answer: model 1
    is constant power, and ``vminpu`` is where the load is allowed to stop
    behaving as constant power (OpenDSS's own default of 0.95 sits dangerously
    close to ordinary distribution voltages).
    """

    name: str
    bus: str
    kv: float
    kw: float
    kvar: float
    vminpu: float
    vmaxpu: float
    phases: int = 3
    conn: str = "wye"
    model: int = 1


@dataclass
class CircuitProject:
    """A whole drawn circuit: its buses, its source, its lines and its loads.

    Bus order and component order are INSERTION order and are meaningful: the
    emitter walks them in that order, so the same construction sequence always
    produces the same script text.
    """

    name: str
    base_frequency: float = 60.0
    buses: list[Bus] = field(default_factory=list)
    source: Source | None = None
    lines: list[Line] = field(default_factory=list)
    loads: list[Load] = field(default_factory=list)

    def add_bus(self, name: str, base_kv: float, phases: int = 3,
                nodes: tuple[int, ...] = ()) -> Bus:
        """Add a bus and return it. A duplicate name is a construction error."""
        if self.bus_by_name(name) is not None:
            raise ValueError(f"duplicate bus name {name!r}")
        bus = Bus(name=name, base_kv=base_kv, phases=phases, nodes=nodes)
        self.buses.append(bus)
        return bus

    def bus_by_name(self, name: str) -> Bus | None:
        """Return the bus with this exact name, or None."""
        for bus in self.buses:
            if bus.name == name:
                return bus
        return None

    def set_source(self, bus: str, base_kv: float, r1: float, x1: float,
                   r0: float, x0: float, pu: float = 1.0, phases: int = 3,
                   angle_deg: float = 0.0) -> Source:
        """Set the circuit's one voltage source."""
        if self.source is not None:
            raise ValueError(
                "this circuit already has a source; OpenDSS's New Circuit command "
                "creates exactly one Vsource, so replace it explicitly instead"
            )
        self.source = Source(bus=bus, base_kv=base_kv, r1=r1, x1=x1, r0=r0, x0=x0,
                             pu=pu, phases=phases, angle_deg=angle_deg)
        return self.source

    def add_line(self, name: str, bus1: str, bus2: str, r1: float, x1: float,
                 r0: float, x0: float, length: float, units: str = "mi",
                 phases: int = 3, normamps: float | None = None) -> Line:
        """Add a line and return it."""
        line = Line(name=name, bus1=bus1, bus2=bus2, r1=r1, x1=x1, r0=r0, x0=x0,
                    length=length, units=units, phases=phases, normamps=normamps)
        self.lines.append(line)
        return line

    def add_load(self, name: str, bus: str, kv: float, kw: float, kvar: float,
                 vminpu: float, vmaxpu: float, phases: int = 3, conn: str = "wye",
                 model: int = 1) -> Load:
        """Add a lumped load and return it."""
        load = Load(name=name, bus=bus, kv=kv, kw=kw, kvar=kvar, vminpu=vminpu,
                    vmaxpu=vmaxpu, phases=phases, conn=conn, model=model)
        self.loads.append(load)
        return load
