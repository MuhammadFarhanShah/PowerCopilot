"""Schematic one-line layout: turns ANY bus/branch graph into a readable diagram.

Pure Python. No Qt, no opendssdirect, no knowledge of any particular circuit.
Input is a graph; output is coordinates. It is meant to sit beside
``core/layout.py`` (which resolves stored coordinates) and to be used when
stored coordinates are missing, geographic, or the user asks for a schematic.

Conventions (the ones utility one-line diagrams share):
  * A bus is a bar. Branches (lines, transformers, switches) join bars.
  * Shunt devices (loads, capacitors, generators) are NOT graph nodes: they
    hang off their bus bar as short stubs.
  * The source is at the top; power flows down; every bus is below its parent.
  * The main feeder (trunk) runs straight; laterals leave it to either side.
  * Branches between the same two buses (e.g. three single-phase regulators)
    are one edge in the layout and are reported in ``Layout.parallel``.
  * Loops / normally-open ties are not in the tree; they are reported in
    ``Layout.ties`` and routed separately.

Algorithm: Dijkstra spanning tree from the source -> heavy-child trunk ->
subtree widths -> slot assignment (subtrees never share a column, so bars
cannot overlap) -> orthogonal routes. O(N log N), deterministic.
"""
from __future__ import annotations

import heapq
from dataclasses import dataclass, field
from typing import Iterable, Sequence

SYMBOL_KINDS = frozenset(
    {"transformer", "regulator", "switch", "fuse", "recloser", "breaker", "reactor"}
)
SWITCH_KINDS = frozenset({"switch", "fuse", "recloser", "breaker"})


@dataclass(frozen=True)
class Branch:
    id: str
    a: str
    b: str
    kind: str = "line"


@dataclass(frozen=True)
class Shunt:
    id: str
    bus: str
    kind: str = "load"


@dataclass(frozen=True)
class Spacing:
    """Pixel spacing. ``*_units`` fields are in column/row units."""

    x: float = 90.0
    y: float = 70.0
    symbol_extra: float = 0.6
    shunt_pitch: float = 0.6
    bar_pad: float = 0.3
    component_gap: float = 1.5


@dataclass
class BusPlace:
    x: float
    y: float
    bar_start: float
    bar_end: float


@dataclass
class Layout:
    orientation: str
    buses: dict[str, BusPlace] = field(default_factory=dict)
    routes: dict[str, list[tuple[float, float]]] = field(default_factory=dict)
    shunts: dict[str, tuple[float, float]] = field(default_factory=dict)
    ties: list[str] = field(default_factory=list)
    parallel: list[list[str]] = field(default_factory=list)
    roots: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def layout_schematic(
    buses: Iterable[str],
    branches: Sequence[Branch],
    shunts: Sequence[Shunt] = (),
    sources: Sequence[str] = (),
    orientation: str = "TB",
    spacing: Spacing = Spacing(),
) -> Layout:
    if orientation not in ("TB", "LR"):
        raise ValueError("orientation must be 'TB' or 'LR'")
    out = Layout(orientation=orientation)
    names = set(buses)

    groups: dict[frozenset, list[Branch]] = {}
    for branch in sorted(branches, key=lambda item: item.id):
        if branch.a == branch.b:
            out.warnings.append(
                f"branch {branch.id}: both ends on bus {branch.a}; ignored")
            continue
        for name in (branch.a, branch.b):
            if name not in names:
                names.add(name)
                out.warnings.append(
                    f"branch {branch.id}: unknown bus {name}; added")
        groups.setdefault(frozenset((branch.a, branch.b)), []).append(branch)
    for members in groups.values():
        if len(members) > 1:
            out.parallel.append([member.id for member in members])

    adj: dict[str, list[tuple[str, frozenset]]] = {name: [] for name in names}
    for key in groups:
        u, v = sorted(key)
        adj[u].append((v, key))
        adj[v].append((u, key))
    for name in adj:
        adj[name].sort(key=lambda item: item[0])

    shunts_at: dict[str, list[Shunt]] = {name: [] for name in names}
    for shunt in sorted(shunts, key=lambda item: item.id):
        if shunt.bus not in shunts_at:
            out.warnings.append(
                f"shunt {shunt.id}: unknown bus {shunt.bus}; skipped")
            continue
        shunts_at[shunt.bus].append(shunt)

    def edge_cost(key: frozenset) -> float:
        return min(1.0 + (0.5 if item.kind in SWITCH_KINDS else 0.0)
                   for item in groups[key])

    def has_symbol(key: frozenset) -> bool:
        return any(item.kind in SYMBOL_KINDS for item in groups[key])

    seen: set[str] = set()
    components: list[list[str]] = []
    for name in sorted(names):
        if name in seen:
            continue
        stack, component = [name], []
        seen.add(name)
        while stack:
            u = stack.pop()
            component.append(u)
            for v, _ in adj[u]:
                if v not in seen:
                    seen.add(v)
                    stack.append(v)
        components.append(sorted(component))
    source_rank = {source: index for index, source in enumerate(sources)}
    components.sort(
        key=lambda component: (
            min((source_rank[bus] for bus in component if bus in source_rank),
                default=len(source_rank)),
            -len(component),
            component[0],
        )
    )

    ux: dict[str, float] = {}
    uy: dict[str, float] = {}
    ext: dict[str, tuple[float, float]] = {}
    shunt_ux: dict[str, float] = {}
    tree_edges: dict[str, tuple[str, str, frozenset]] = {}
    tie_keys: list[frozenset] = []
    x_cursor = 0.0
    pad, pitch = spacing.bar_pad, spacing.shunt_pitch

    for component in components:
        in_source = [bus for bus in component if bus in source_rank]
        if in_source:
            root = min(in_source, key=lambda bus: source_rank[bus])
        else:
            root = sorted(component, key=lambda bus: (-len(adj[bus]), bus))[0]
            out.warnings.append(
                f"no source in island starting at {component[0]}; root guessed as {root}"
            )
        out.roots.append(root)

        distances = {root: 0.0}
        parent: dict[str, tuple[str, frozenset]] = {}
        order: list[str] = []
        queue = [(0.0, root)]
        done: set[str] = set()
        while queue:
            distance, u = heapq.heappop(queue)
            if u in done:
                continue
            done.add(u)
            order.append(u)
            for v, key in adj[u]:
                candidate = distance + edge_cost(key)
                if v not in done and candidate < distances.get(v, float("inf")) - 1e-12:
                    distances[v] = candidate
                    parent[v] = (u, key)
                    heapq.heappush(queue, (candidate, v))

        children: dict[str, list[str]] = {bus: [] for bus in component}
        used_keys = set()
        for child, (parent_bus, key) in parent.items():
            children[parent_bus].append(child)
            used_keys.add(key)
            tree_edges[child] = (parent_bus, child, key)
        for child_list in children.values():
            child_list.sort()
        for u in component:
            for v, key in adj[u]:
                if key not in used_keys and key not in tie_keys:
                    tie_keys.append(key)

        weight: dict[str, float] = {}
        heavy: dict[str, str] = {}
        width: dict[str, float] = {}
        for u in reversed(order):
            child_list = children[u]
            shunt_count = len(shunts_at[u])
            weight[u] = 1 + shunt_count + sum(weight[child] for child in child_list)
            if child_list:
                heavy[u] = max(child_list, key=lambda child: weight[child])
                width[u] = sum(width[child] for child in child_list) + pitch * shunt_count
            else:
                width[u] = max(1.0, pitch * shunt_count)

        interval = {root: (x_cursor, x_cursor + width[root])}
        slot_end: dict[str, float] = {}
        for u in order:
            low, high = interval[u]
            child_list = children[u]
            cursor = low
            if child_list:
                light_children = sorted(
                    (child for child in child_list if child != heavy[u]),
                    key=lambda child: (-weight[child], child),
                )
                left, right = [], []
                for index, child in enumerate(light_children):
                    (left if index % 2 == 0 else right).append(child)
                for child in list(reversed(left)) + [heavy[u]] + right:
                    interval[child] = (cursor, cursor + width[child])
                    cursor += width[child]
            slot_end[u] = cursor
        for u in reversed(order):
            if u in heavy:
                ux[u] = ux[heavy[u]]
            else:
                low, high = interval[u]
                ux[u] = (low + high) / 2
        uy[root] = 0.0
        for u in order:
            if u in tree_edges:
                parent_bus, _, key = tree_edges[u]
                uy[u] = uy[parent_bus] + 1.0 + (
                    spacing.symbol_extra if has_symbol(key) else 0.0)

        for u in component:
            attached_shunts = shunts_at[u]
            positions = [ux[u]] + [ux[child] for child in children[u]]
            if attached_shunts:
                if children[u]:
                    base = slot_end[u]
                    shunt_positions = [
                        base + (index + 0.5) * pitch
                        for index in range(len(attached_shunts))
                    ]
                else:
                    shunt_positions = [
                        ux[u] + (index - (len(attached_shunts) - 1) / 2) * pitch
                        for index in range(len(attached_shunts))
                    ]
                for shunt, x in zip(attached_shunts, shunt_positions):
                    shunt_ux[shunt.id] = x
                positions += shunt_positions
            ext[u] = (min(positions) - pad, max(positions) + pad)

        x_cursor += width[root] + spacing.component_gap

    def point(x_unit: float, y_unit: float) -> tuple[float, float]:
        px, py = x_unit * spacing.x, y_unit * spacing.y
        return (px, py) if orientation == "TB" else (py, px)

    for bus in names:
        start, end = ext[bus]
        x, y = point(ux[bus], uy[bus])
        bar_start, bar_end = start * spacing.x, end * spacing.x
        out.buses[bus] = BusPlace(x, y, bar_start, bar_end)

    for bus, attached_shunts in shunts_at.items():
        for shunt in attached_shunts:
            out.shunts[shunt.id] = point(shunt_ux[shunt.id], uy[bus])

    for child, (parent_bus, _, key) in tree_edges.items():
        points = [point(ux[child], uy[parent_bus]), point(ux[child], uy[child])]
        for branch in groups[key]:
            out.routes[branch.id] = points if branch.a == parent_bus else list(reversed(points))

    lane_offset = 0.5
    for key in tie_keys:
        u, v = sorted(key)
        lane = max(uy[u], uy[v]) + lane_offset
        x_u = ext[u][1] if ux[v] > ux[u] else ext[u][0]
        x_v = ext[v][1] if ux[u] > ux[v] else ext[v][0]
        points = [point(x_u, uy[u]), point(x_u, lane),
                  point(x_v, lane), point(x_v, uy[v])]
        for branch in groups[key]:
            out.routes[branch.id] = points if branch.a == u else list(reversed(points))
            out.ties.append(branch.id)
    out.ties.sort()
    return out
