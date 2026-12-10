"""Map the designer's circuit model to the Qt-free bus schematic layout."""
from __future__ import annotations

from dataclasses import dataclass
from math import hypot, isfinite

from core.designer.model import Circuit, CircuitEdge, CircuitNode, Position
from core.designer.grounding import position_ground_nodes
from core.layout_schematic import Branch, Layout, Shunt, Spacing, layout_schematic
from core.registry import get_schematic_classification

GRID = 10.0


@dataclass
class SchematicAdapterResult:
    circuit: Circuit
    layout: Layout
    warnings: list[str]


def file_coordinates_are_usable(circuit: Circuit) -> bool:
    """Whether the stored bus coordinates form a complete, non-overlapping drawing."""
    buses = [
        node for node in circuit.nodes
        if (classification := get_schematic_classification(node.type)) is not None
        and classification.role == "bus"
    ]
    if not buses or any(node.position is None for node in buses):
        return False
    rectangles = []
    for node in buses:
        assert node.position is not None
        x, y = node.position.x, node.position.y
        width = node.width or 80.0
        height = node.height or 10.0
        if not all(isfinite(value) for value in (x, y, width, height)):
            return False
        if width <= 0 or height <= 0:
            return False
        if round(node.rotation / 90) % 2:
            width, height = height, width
        rectangles.append((x - width / 2, x + width / 2,
                           y - height / 2, y + height / 2))
    for index, (left, right, top, bottom) in enumerate(rectangles):
        for other_left, other_right, other_top, other_bottom in rectangles[index + 1:]:
            if (left < other_right and other_left < right
                    and top < other_bottom and other_top < bottom):
                return False
    return True


def resolve_layout_mode(circuit: Circuit, requested: str) -> tuple[str, list[str]]:
    """Validate the requested import layout and return the mode the core will use."""
    if requested in ("schematic-tb", "schematic-lr"):
        return requested, []
    if requested == "file":
        if file_coordinates_are_usable(circuit):
            return "file", []
        return "schematic-tb", [
            "File coordinates are missing, degenerate, or overlap bus bars; "
            "using auto schematic (top-down)."
        ]
    raise ValueError(f"unknown layout mode {requested!r}")


def _snap(value: float) -> float:
    return round(value / GRID) * GRID


def _edge_buses(
    node_id: str,
    edges: list[CircuitEdge],
    bus_ids: set[str],
) -> list[tuple[CircuitEdge, str]]:
    found = []
    for edge in edges:
        if edge.type != "wire":
            continue
        if edge.source == node_id and edge.target in bus_ids:
            found.append((edge, edge.target))
        elif edge.target == node_id and edge.source in bus_ids:
            found.append((edge, edge.source))
    return found


def _midpoint(points: list[tuple[float, float]]) -> tuple[float, float]:
    lengths = [hypot(b[0] - a[0], b[1] - a[1])
               for a, b in zip(points, points[1:])]
    total = sum(lengths)
    if not total:
        return points[0]
    remaining = total / 2
    for a, b, length in zip(points, points[1:], lengths):
        if remaining <= length:
            fraction = remaining / length if length else 0
            return (a[0] + (b[0] - a[0]) * fraction,
                    a[1] + (b[1] - a[1]) * fraction)
        remaining -= length
    return points[-1]


def _offset_route(
    points: list[tuple[float, float]],
    offset: float,
    orientation: str,
) -> list[tuple[float, float]]:
    if not offset:
        return list(points)
    return [(x + offset, y) if orientation == "TB" else (x, y + offset)
            for x, y in points]


def adapt_schematic(
    circuit: Circuit,
    orientation: str = "TB",
    spacing: Spacing = Spacing(x=120.0, y=100.0, symbol_extra=0.8,
                               shunt_pitch=1.2, bar_pad=0.5,
                               component_gap=2.0),
) -> SchematicAdapterResult:
    """Return a positioned copy, with warnings for topology the bus tree cannot model.

    This function only translates the existing model to and from
    ``layout_schematic``. It does not implement a second layout algorithm.
    """
    if orientation not in ("TB", "LR"):
        raise ValueError("orientation must be 'TB' or 'LR'")

    placed = circuit.model_copy(deep=True)
    warnings: list[str] = []
    bus_nodes = {
        node.id: node for node in placed.nodes
        if (classification := get_schematic_classification(node.type)) is not None
        and classification.role == "bus"
    }
    bus_names = {node_id: str(node.params.get("name") or node_id)
                 for node_id, node in bus_nodes.items()}
    bus_ids = set(bus_nodes)
    branches: list[Branch] = []
    shunts: list[Shunt] = []
    sources: list[str] = []
    branch_nodes: dict[str, tuple[CircuitNode, list[tuple[CircuitEdge, str]], str]] = {}
    shunt_nodes: dict[str, tuple[CircuitNode, str]] = {}
    source_nodes: dict[str, tuple[CircuitNode, str]] = {}
    line_edges: dict[str, CircuitEdge] = {}

    for edge in placed.edges:
        if edge.type not in ("wire", "line"):
            warnings.append(f"connection {edge.id}: unknown edge type {edge.type!r}")
            continue
        if edge.type == "line" and edge.source in bus_ids and edge.target in bus_ids:
            a, b = edge.source, edge.target
            branches.append(Branch(edge.id, a, b, "line"))
            line_edges[edge.id] = edge
        elif edge.type == "wire" and edge.source in bus_ids and edge.target in bus_ids:
            branches.append(Branch(edge.id, edge.source, edge.target, "line"))
            line_edges[edge.id] = edge

    for node in placed.nodes:
        if node.id in bus_ids or node.type == "ground":
            continue
        classification = get_schematic_classification(node.type)
        if classification is None:
            warnings.append(f"node {node.id} ({node.type}): unclassified kind")
            continue
        attached = _edge_buses(node.id, placed.edges, bus_ids)
        attached_buses = [bus_id for _, bus_id in attached]

        role = classification.role
        if role == "source":
            if attached_buses:
                source_nodes[node.id] = (node, attached_buses[0])
                sources.append(attached_buses[0])
                if len(attached_buses) > 1:
                    warnings.append(
                        f"source {node.id}: expected one bus, found {len(attached_buses)}")
            else:
                warnings.append(f"source {node.id}: no connected bus")
        elif role == "branch_or_shunt":
            role = "branch" if len(attached_buses) >= 2 else "shunt"

        if role == "branch":
            if len(attached_buses) != 2:
                warnings.append(
                    f"branch {node.id} ({node.type}): expected two bus connections, "
                    f"found {len(attached_buses)}")
                continue
            a, b = attached_buses
            branch_nodes[node.id] = (node, attached, classification.branch_kind or node.type)
            branches.append(Branch(node.id, a, b, classification.branch_kind or node.type))
        elif role == "shunt":
            if len(attached_buses) != 1:
                warnings.append(
                    f"shunt {node.id} ({node.type}): expected one bus connection, "
                    f"found {len(attached_buses)}")
                continue
            bus_id = attached_buses[0]
            shunt_nodes[node.id] = (node, bus_id)
            shunts.append(Shunt(node.id, bus_id, node.type))
        elif role in ("control", "measurement", "unsupported"):
            if role == "unsupported":
                warnings.append(f"node {node.id} ({node.type}): unsupported schematic kind")
            elif attached_buses:
                warnings.append(
                    f"node {node.id} ({node.type}): non-conducting control/measurement "
                    "is not a layout branch")
        elif role not in ("bus", "wire", "source"):
            warnings.append(f"node {node.id} ({node.type}): unsupported role {role!r}")

    layout = layout_schematic(
        [bus_names[bus_id] for bus_id in bus_nodes],
        [Branch(branch.id, bus_names.get(branch.a, branch.a),
                bus_names.get(branch.b, branch.b), branch.kind)
         for branch in branches],
        [Shunt(shunt.id, bus_names.get(shunt.bus, shunt.bus), shunt.kind)
         for shunt in shunts],
        [bus_names.get(bus_id, bus_id) for bus_id in sources],
        orientation=orientation,
        spacing=spacing,
    )
    warnings.extend(layout.warnings)

    def bus_center(bus_id: str) -> tuple[float, float]:
        place = layout.buses[bus_names[bus_id]]
        if orientation == "TB":
            return (_snap((place.bar_start + place.bar_end) / 2), _snap(place.y))
        return (_snap(place.x), _snap((place.bar_start + place.bar_end) / 2))

    bus_parallel_extra: dict[str, float] = {}
    branches_by_id = {branch.id: branch for branch in branches}
    for group in layout.parallel:
        extra = 2 * abs((len(group) - 1) / 2 * 50.0)
        for branch_id in group:
            branch = branches_by_id.get(branch_id)
            if branch is not None:
                for bus_id in (branch.a, branch.b):
                    bus_parallel_extra[bus_id] = max(
                        bus_parallel_extra.get(bus_id, 0.0), extra)

    for bus_id, node in bus_nodes.items():
        place = layout.buses[bus_names[bus_id]]
        width = max(
            80.0,
            _snap(place.bar_end - place.bar_start + bus_parallel_extra.get(bus_id, 0.0)),
        )
        if orientation == "TB":
            x, y, rotation = _snap((place.bar_start + place.bar_end) / 2), _snap(place.y), 0.0
        else:
            x, y, rotation = _snap(place.x), _snap((place.bar_start + place.bar_end) / 2), 90.0
        node.position = Position(x=x, y=y)
        node.width = width
        node.rotation = rotation

    parallel_offsets: dict[str, float] = {}
    for group in layout.parallel:
        for index, branch_id in enumerate(group):
            parallel_offsets[branch_id] = (index - (len(group) - 1) / 2) * 50.0

    for branch_id, (node, _, branch_kind) in branch_nodes.items():
        route = layout.routes.get(branch_id)
        if route is None:
            same_bus = next((bus_id for _, bus_id in branch_nodes[branch_id][1]
                             if bus_id in bus_ids), None)
            if same_bus is not None:
                bx, by = bus_center(same_bus)
                node.position = Position(
                    x=_snap(bx + (70 if orientation == "TB" else 0)),
                    y=_snap(by + (0 if orientation == "TB" else 70)))
            warnings.append(f"branch {branch_id}: no schematic route (self-loop or tie)")
            continue
        route = _offset_route(route, parallel_offsets.get(branch_id, 0.0), orientation)
        x, y = _midpoint(route)
        node.position = Position(x=_snap(x), y=_snap(y))
        node.rotation = _branch_rotation(branch_kind, orientation, route)

    for node_id, (node, bus_id) in shunt_nodes.items():
        slot = layout.shunts.get(node_id)
        if slot is None:
            warnings.append(f"shunt {node_id}: no schematic position")
            continue
        x, y = slot
        if orientation == "TB":
            node.position = Position(x=_snap(x), y=_snap(y + 70.0))
            node.rotation = 0.0
        else:
            node.position = Position(x=_snap(x + 70.0), y=_snap(y))
            node.rotation = -90.0

    for node_id, (node, bus_id) in source_nodes.items():
        place = layout.buses[bus_names[bus_id]]
        x, y = bus_center(bus_id)
        if orientation == "TB":
            node.position = Position(x=x, y=_snap(place.y - 80.0))
            node.rotation = 0.0
        else:
            node.position = Position(x=_snap(place.x - 80.0), y=y)
            node.rotation = -90.0

    # A direct Line is an electrical edge whose wire route can use the computed
    # orthogonal path. Keep the edge and its endpoints; only its cosmetic points move.
    for branch_id, edge in line_edges.items():
        route = layout.routes.get(branch_id)
        if route is None:
            warnings.append(f"line {branch_id}: no schematic route")
            continue
        route = _offset_route(route, parallel_offsets.get(branch_id, 0.0), orientation)
        a_id, b_id = edge.source, edge.target
        if a_id in bus_ids and b_id in bus_ids:
            a_center, b_center = bus_center(a_id), bus_center(b_id)
            waypoints = [a_center, *route, b_center]
            edge.waypoints = [
                Position(x=_snap(x), y=_snap(y)) for x, y in waypoints[1:-1]
            ]

    if layout.ties:
        warnings.append("schematic contains tie branches: " + ", ".join(layout.ties))
    position_ground_nodes(placed)
    return SchematicAdapterResult(placed, layout, warnings)


def _branch_rotation(
    kind: str,
    orientation: str,
    route: list[tuple[float, float]],
) -> float:
    classification = get_schematic_classification(kind)
    if classification is None or classification.terminal_axis is None:
        return 0.0
    vertical_route = abs(route[-1][1] - route[0][1]) >= abs(route[-1][0] - route[0][0])
    terminal_vertical = classification.terminal_axis == "vertical"
    if vertical_route == terminal_vertical:
        return 0.0
    return 90.0
