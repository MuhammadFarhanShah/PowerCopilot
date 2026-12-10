"""Ground-terminal semantics shared by import, connectivity, and compilation."""
from __future__ import annotations

from math import cos, radians, sin

from core.designer.model import Circuit, CircuitNode, Position, winding_count

GROUND_TERMINALS: dict[str, tuple[str, ...]] = {
    "vsource": ("neutral",),
    "load": ("neutral",),
    "capacitor": ("neutral",),
    "reactor": ("neutral",),
    "generator": ("neutral",),
    "pvsystem": ("neutral",),
    "storage": ("neutral",),
    "transformer": ("neutral1", "neutral2", "neutral3"),
    "regulator": ("neutral1", "neutral2"),
}


def ground_terminals(node: CircuitNode) -> tuple[str, ...]:
    """Neutral handles a device can connect to the global ground reference."""
    handles = GROUND_TERMINALS.get(node.type, ())
    if node.type == "transformer":
        return handles[:winding_count(node.params)]
    return handles


def imported_ground_terminals(node: CircuitNode) -> list[str]:
    """Return neutral handles OpenDSS models as grounded in an imported element."""
    if node.type == "vsource":
        return ["neutral"]

    if node.type in ("transformer", "regulator"):
        windings = node.params.get("windings")
        if node.type == "transformer" and isinstance(windings, list):
            connections = [str(w.get("conn", "wye")).lower()
                           if isinstance(w, dict) else "wye"
                           for w in windings]
        else:
            connections = [str(node.params.get("conn", "wye")).lower()] * (
                2 if node.type == "regulator" else winding_count(node.params))
        bus_nodes = node.params.get("busNodes")
        grounded = []
        for index, connection in enumerate(connections):
            suffix = (bus_nodes[index] if isinstance(bus_nodes, list)
                      and index < len(bus_nodes) else None)
            if connection == "wye" and not _has_explicit_ungrounded_neutral(
                    suffix, int(node.params.get("phases", 3) or 3)):
                grounded.append(f"neutral{index + 1}")
        return grounded

    if node.type in ("load", "capacitor", "reactor", "generator",
                     "pvsystem", "storage"):
        if str(node.params.get("conn", "wye")).lower() != "wye":
            return []
        if _has_explicit_ungrounded_neutral(
                node.params.get("busNodes"),
                int(node.params.get("phases", 3) or 3)):
            return []
        return ["neutral"]
    return []


def _has_explicit_ungrounded_neutral(suffix, phases: int) -> bool:
    if not isinstance(suffix, str):
        return False
    nodes = suffix.strip().lstrip(".").split(".")
    if len(nodes) <= phases:
        return False
    try:
        return int(nodes[phases]) != 0
    except ValueError:
        return False


def ground_position(node: CircuitNode, handle: str) -> tuple[float, float]:
    """Ground symbol origin offset from its connected device's origin."""
    offsets = {
        "vsource": {"neutral": (0.0, -40.0)},
        "load": {"neutral": (0.0, 60.0)},
        "capacitor": {"neutral": (0.0, 40.0)},
        "reactor": {"neutral": (0.0, 40.0)},
        "generator": {"neutral": (0.0, 80.0)},
        "pvsystem": {"neutral": (0.0, 80.0)},
        "storage": {"neutral": (0.0, 80.0)},
        "transformer": {
            "neutral1": (-40.0, 50.0),
            "neutral2": (40.0, 50.0),
            "neutral3": (0.0, -100.0),
        },
        "regulator": {
            "neutral1": (-40.0, 50.0),
            "neutral2": (40.0, 50.0),
        },
    }
    return offsets.get(node.type, {}).get(handle, (0.0, 60.0))


def ground_rotation(node: CircuitNode, handle: str) -> float:
    return node.rotation + (180.0 if (node.type == "vsource"
                                      or handle == "neutral3") else 0.0)


def position_ground_nodes(circuit: Circuit) -> None:
    """Place ground symbols beside their neutral pins after the circuit layout."""
    by_id = {node.id: node for node in circuit.nodes}
    for edge in circuit.edges:
        source = by_id.get(edge.source)
        target = by_id.get(edge.target)
        if source is None or target is None:
            continue
        if source.type == "ground":
            ground, device = source, target
            handle = edge.targetHandle or "t1"
        elif target.type == "ground":
            ground, device = target, source
            handle = edge.sourceHandle or "t1"
        else:
            continue
        if device.position is None:
            continue
        dx, dy = ground_position(device, handle)
        angle = radians(device.rotation)
        rotated_dx = dx * cos(angle) - dy * sin(angle)
        rotated_dy = dx * sin(angle) + dy * cos(angle)
        ground.position = Position(x=device.position.x + rotated_dx,
                                   y=device.position.y + rotated_dy)
        ground.rotation = ground_rotation(device, handle)
