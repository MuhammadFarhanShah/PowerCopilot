"""
core/registry.py — Element class registry.

Maps OpenDSS class names to their extractor functions, symbol types, and
table column definitions. Adding a new element type means adding one entry
here, not editing scattered files.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Literal


@dataclass
class ElementSpec:
    class_name: str
    display_name: str
    category: str  # "network", "source", "load", "capability", "protection", "control", "measurement", "definition"
    symbol_type: str  # symbol key used by app/symbols.py
    table_columns: list[str] = field(default_factory=list)
    is_drawable: bool = True  # False for definition-only classes (LineCode, etc.)
    extra_properties: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class SchematicClassification:
    """Qt-free physical role used to project editor elements into a bus graph."""

    role: Literal[
        "bus", "source", "branch", "branch_or_shunt", "wire", "shunt",
        "control", "measurement", "unsupported",
    ]
    branch_kind: str | None = None
    terminal_axis: Literal["horizontal", "vertical"] | None = None


REGISTRY: dict[str, ElementSpec] = {}

# OpenDSS class names and the editor model kinds share this classification table.
# Controls and measurements are not electrical branches; they remain in the model
# but do not become graph edges. ``reactor`` is decided from its connected buses.
SCHEMATIC_CLASSIFICATIONS: dict[str, SchematicClassification] = {
    "line": SchematicClassification("wire"),
    "transformer": SchematicClassification("branch", "transformer", "horizontal"),
    "load": SchematicClassification("shunt"),
    "capacitor": SchematicClassification("shunt"),
    "regcontrol": SchematicClassification("control"),
    "vsource": SchematicClassification("source"),
    "isource": SchematicClassification("source"),
    "generator": SchematicClassification("shunt"),
    "pvsystem": SchematicClassification("shunt"),
    "storage": SchematicClassification("shunt"),
    "reactor": SchematicClassification(
        "branch_or_shunt", "reactor", "vertical"),
    "fuse": SchematicClassification("branch", "fuse", "horizontal"),
    "recloser": SchematicClassification("branch", "recloser", "horizontal"),
    "relay": SchematicClassification("control"),
    "energymeter": SchematicClassification("measurement"),
    "monitor": SchematicClassification("measurement"),
    "sensor": SchematicClassification("measurement"),
    "swtcontrol": SchematicClassification("control"),
    "capcontrol": SchematicClassification("control"),
    "gicsource": SchematicClassification("source"),
    "gic": SchematicClassification("unsupported"),
    # Designer node kinds and the synthetic busbar.
    "busbar": SchematicClassification("bus"),
    "regulator": SchematicClassification("branch", "regulator", "horizontal"),
    "breaker": SchematicClassification("branch", "breaker", "horizontal"),
}


def register(spec: ElementSpec) -> None:
    REGISTRY[spec.class_name] = spec


def get_spec(class_name: str) -> ElementSpec | None:
    return REGISTRY.get(class_name)


def get_schematic_classification(kind: str) -> SchematicClassification | None:
    """Return the topology role for an OpenDSS class or designer node kind."""
    return SCHEMATIC_CLASSIFICATIONS.get(kind.lower())


def get_all_specs() -> list[ElementSpec]:
    return list(REGISTRY.values())


def get_drawable_classes() -> list[str]:
    return [s.class_name for s in REGISTRY.values() if s.is_drawable]


def get_definition_classes() -> list[str]:
    return [s.class_name for s in REGISTRY.values() if not s.is_drawable]


def get_category(class_name: str) -> str:
    spec = REGISTRY.get(class_name)
    return spec.category if spec else "other"


def get_symbol_type(class_name: str) -> str:
    spec = REGISTRY.get(class_name)
    return spec.symbol_type if spec else "generic"


def get_table_columns(class_name: str) -> list[str]:
    spec = REGISTRY.get(class_name)
    return spec.table_columns if spec else ["name", "buses"]


def all_class_names() -> list[str]:
    return list(REGISTRY.keys())


def _register_defaults():
    register(ElementSpec("Line", "Lines", "network", "line",
        table_columns=["name", "bus1", "bus2", "phases", "length_m", "linecode", "is_switch"]))
    register(ElementSpec("Transformer", "Transformers", "network", "transformer",
        table_columns=["name", "num_windings", "buses", "xhl_pct", "r_pct"]))
    register(ElementSpec("Load", "Loads", "load", "load",
        table_columns=["name", "bus", "kw", "kvar", "kv", "pf", "conn"]))
    register(ElementSpec("Capacitor", "Capacitors", "capability", "capacitor",
        table_columns=["name", "bus", "kvar", "kv"]))
    register(ElementSpec("RegControl", "RegControls", "control", "regcontrol",
        table_columns=["name", "transformer", "winding", "vreg", "band", "ptratio"]))
    register(ElementSpec("Vsource", "Voltage Sources", "source", "vsource",
        table_columns=["name", "bus", "kv", "pu", "angle"]))
    register(ElementSpec("Isource", "Current Sources", "source", "isource",
        table_columns=["name", "bus", "amps", "angle"]))
    register(ElementSpec("LineCode", "Line Codes", "definition", "linecode", is_drawable=False,
        table_columns=["name", "nphases", "r1", "x1", "units"]))
    register(ElementSpec("LineGeometry", "Line Geometries", "definition", "linegeometry", is_drawable=False,
        table_columns=["name", "nconds"]))
    register(ElementSpec("WireData", "Wire Data", "definition", "wiredata", is_drawable=False,
        table_columns=["name", "diameter", "r_AC", "GMR"]))
    register(ElementSpec("XfmrCode", "Transformer Codes", "definition", "xfmrcode", is_drawable=False,
        table_columns=["name"]))
    register(ElementSpec("LoadShape", "Load Shapes", "definition", "loadshape", is_drawable=False,
        table_columns=["name", "npts", "interval"]))
    register(ElementSpec("TCC_Curve", "TCC Curves", "definition", "tcccurve", is_drawable=False,
        table_columns=["name", "npts"]))
    register(ElementSpec("Generator", "Generators", "source", "generator",
        table_columns=["name", "bus", "kw", "kv"]))
    register(ElementSpec("PVSystem", "PV Systems", "source", "pvsystem",
        table_columns=["name", "bus", "kw", "kv"]))
    register(ElementSpec("Storage", "Storage", "source", "storage",
        table_columns=["name", "bus", "kw", "kv"]))
    register(ElementSpec("Reactor", "Reactors", "capability", "reactor",
        table_columns=["name", "bus1", "bus2", "ohm"]))
    register(ElementSpec("Fuse", "Fuses", "protection", "fuse",
        table_columns=["name", "bus1", "bus2", "ratedcurrent"]))
    register(ElementSpec("Recloser", "Reclosers", "protection", "recloser",
        table_columns=["name", "bus1", "bus2"]))
    register(ElementSpec("Relay", "Relays", "protection", "relay",
        table_columns=["name"]))
    register(ElementSpec("EnergyMeter", "Energy Meters", "measurement", "energymeter",
        table_columns=["name", "bus1", "kv"]))
    register(ElementSpec("Monitor", "Monitors", "measurement", "monitor",
        table_columns=["name"]))
    register(ElementSpec("Sensor", "Sensors", "measurement", "sensor",
        table_columns=["name"]))
    register(ElementSpec("SwtControl", "Switch Controls", "control", "swtcontrol",
        table_columns=["name", "switch", "action"]))
    register(ElementSpec("CapControl", "Capacitor Controls", "control", "capcontrol",
        table_columns=["name", "capacitor"]))
    register(ElementSpec("GICSource", "GIC Sources", "source", "gicsource",
        table_columns=["name", "bus", "kv"]))
    register(ElementSpec("GIC", "GIC Elements", "network", "gic",
        table_columns=["name"]))


_register_defaults()
