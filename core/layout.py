"""
core/layout.py — Coordinate resolution and layout computation for circuit buses.

Priority:
1. OpenDSS Bus.X/Bus.Y (when Coorddefined=True)
2. External BusXY CSV (case-insensitive, phase suffixes stripped)
3. Auto schematic layout (layered tree from source bus)

No Qt imports here.
"""
from __future__ import annotations

import csv
import math
import re
from pathlib import Path
from typing import Any

import networkx as nx

from core.models import BusInfo, CircuitData


def load_busxy_csv(csv_path: str | Path) -> dict[str, tuple[float, float]]:
    """Parse a BusXY CSV file (no header: BusName, X, Y).

    Names are matched case-insensitively and phase suffixes are stripped.
    """
    coords: dict[str, tuple[float, float]] = {}
    csv_path = Path(csv_path)
    if not csv_path.exists():
        return coords

    with open(csv_path, newline="") as f:
        reader = csv.reader(f)
        for row in reader:
            if len(row) < 3:
                continue
            bus_name = row[0].strip().lower()
            base_name = bus_name.split(".")[0]
            try:
                x = float(row[1])
                y = float(row[2])
            except ValueError:
                continue
            if base_name not in coords:
                coords[base_name] = (x, y)
            coords[bus_name] = (x, y)
    return coords


#: Embedded coordinate marker written by tools/combine_dss.py.
EMBEDDED_COORD_PREFIX = "!@BUSXY"
_EMBEDDED_COORD_RE = re.compile(
    r"^\s*!@BUSXY\s+(\S+)\s+([-\d.eE+]+)\s+([-\d.eE+]+)\s*$")


def load_embedded_busxy(dss_path: str | Path) -> dict[str, tuple[float, float]]:
    """Read coordinates embedded in a combined .dss file.

    Combined circuits carry ``!@BUSXY <name> <x> <y>`` lines, which OpenDSS
    ignores as comments. Returns ``{}`` when the file has no such block.
    """
    coords: dict[str, tuple[float, float]] = {}
    dss_path = Path(dss_path)
    if not dss_path.exists():
        return coords

    try:
        text = dss_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return coords

    for line in text.splitlines():
        match = _EMBEDDED_COORD_RE.match(line)
        if not match:
            continue
        bus_name = match.group(1).strip().lower()
        try:
            x = float(match.group(2))
            y = float(match.group(3))
        except ValueError:
            continue
        base_name = bus_name.split(".")[0]
        coords.setdefault(base_name, (x, y))
        coords[bus_name] = (x, y)
    return coords



def build_bus_graph(data: CircuitData) -> nx.Graph:
    """Build a connectivity graph of base-bus names from all elements."""
    G = nx.Graph()

    for elem in data.elements:
        base_buses = elem.base_buses()
        if len(base_buses) >= 2:
            for i in range(len(base_buses) - 1):
                G.add_edge(base_buses[i], base_buses[i + 1], element=elem.full_name)

    return G


def find_source_bus(data: CircuitData) -> str | None:
    """Find the source bus (from Vsource or the circuit's source bus)."""
    for elem in data.elements:
        if elem.class_name in ("Vsource", "Isource") and elem.buses:
            return elem.buses[0].split(".")[0]

    for bus in data.buses:
        if "source" in bus.name.lower():
            return bus.name.split(".")[0]

    if data.buses:
        return data.buses[0].name.split(".")[0]
    return None


def _collect_provided_coords(
    data: CircuitData,
    circuit_dir: str | Path,
    busxy_path: str | Path | None = None,
    dss_path: str | Path | None = None,
) -> dict[str, tuple[float, float]]:
    """Collect coordinates from OpenDSS + embedded block + external CSV."""
    all_base_buses = set()
    for b in data.buses:
        all_base_buses.add(b.name.split(".")[0])

    coords: dict[str, tuple[float, float]] = {}

    for b in data.buses:
        base = b.name.split(".")[0]
        if b.coorddefined and base not in coords:
            coords[base] = (b.x, b.y)

    busxy: dict[str, tuple[float, float]] = {}
    if busxy_path:
        busxy = load_busxy_csv(busxy_path)
    else:
        # Combined circuits carry their coordinates inside the .dss itself.
        if dss_path is not None:
            busxy = load_embedded_busxy(dss_path)
        if not busxy:
            circuit_dir = Path(circuit_dir)
            for csv_name in ["BusXY.csv", "busxy.csv",
                             "IEEE13Node_BusXY.csv", "Buscoords.csv"]:
                csv_path = circuit_dir / csv_name
                if csv_path.exists():
                    busxy = load_busxy_csv(csv_path)
                    break


    for bus_name in all_base_buses:
        if bus_name in coords:
            continue
        if bus_name.lower() in busxy:
            coords[bus_name] = busxy[bus_name.lower()]
        elif bus_name in busxy:
            coords[bus_name] = busxy[bus_name]

    source_bus = find_source_bus(data)
    if source_bus and source_bus not in coords:
        coords[source_bus] = (0.0, 0.0)

    return coords


def _auto_layout(
    data: CircuitData,
) -> dict[str, tuple[float, float]]:
    """Layered tree layout from the source bus.

    Uses BFS to assign each bus a depth (X axis). Nodes at the same depth
    are distributed vertically with proper spacing. Does NOT mutate the
    input data's bus coordinates.

    Args:
        data: CircuitData (only the graph structure is read).

    Returns:
        {base_bus_name: (x, y)} for every base bus.
    """
    all_base_buses: list[str] = []
    seen: set[str] = set()
    for b in data.buses:
        base = b.name.split(".")[0]
        if base not in seen:
            seen.add(base)
            all_base_buses.append(base)

    bus_graph = build_bus_graph(data)

    if not bus_graph.number_of_edges() and len(all_base_buses) <= 1:
        coords: dict[str, tuple[float, float]] = {}
        for i, base in enumerate(all_base_buses):
            coords[base] = (float(i * 120), 0.0)
        return coords

    source_bus = find_source_bus(data)
    if not source_bus:
        if all_base_buses:
            source_bus = sorted(all_base_buses)[0]
        else:
            return {}

    if source_bus not in bus_graph:
        bus_graph.add_node(source_bus)

    H_SPACING = 160.0
    V_SPACING = 60.0

    try:
        bfs_tree = nx.bfs_tree(bus_graph, source_bus)
    except nx.NetworkXError:
        bfs_tree = nx.bfs_tree(bus_graph, sorted(bus_graph.nodes())[0])

    levels: dict[int, list[str]] = {}
    for node in bfs_tree.nodes():
        try:
            depth = nx.shortest_path_length(bus_graph, source_bus, node)
        except nx.NetworkXError:
            depth = 0
        levels.setdefault(depth, []).append(node)

    max_depth = max(levels.keys(), default=0)

    coords: dict[str, tuple[float, float]] = {}

    for depth, nodes_at_depth in levels.items():
        x = depth * H_SPACING

        subtrees = []
        for node in nodes_at_depth:
            children = list(bfs_tree.successors(node))
            child_count = len(children)

            subtree_width = max(1, child_count) * V_SPACING
            subtrees.append((node, children, child_count, subtree_width))

        y_offset = 0.0
        parent_y_start = -sum(s[3] for s in subtrees) / 2.0

        for node, children, child_count, subtree_width in subtrees:
            parent_y = parent_y_start + y_offset + subtree_width / 2.0
            coords[node] = (x, parent_y)
            y_offset += subtree_width

        if depth == max_depth or depth == 0:
            total_height = sum(s[3] for s in subtrees)
            if len(nodes_at_depth) == 1 and len(subtrees) == 1:
                node, children, child_count, sw = subtrees[0]
                coords[node] = (x, 0.0)

    for base in all_base_buses:
        if base not in coords:
            coords[base] = (max_depth * H_SPACING, 0.0)

    return coords


def compute_layout(
    data: CircuitData,
    mode: str = "geographic",
    circuit_dir: str | Path | None = None,
    busxy_path: str | Path | None = None,
    dss_path: str | Path | None = None,
) -> dict[str, tuple[float, float]]:
    """Compute coordinates for every base bus.

    Args:
        data: CircuitData from loader.
        mode: "geographic" (OpenDSS + embedded + CSV) or "auto" (layered tree).
        circuit_dir: Directory for auto BusXY CSV search.
        busxy_path: Optional explicit path to a BusXY CSV.
        dss_path: Optional path to the .dss file (embedded coordinates).

    Returns:
        {base_bus_name: (x, y)} for every base bus.
    """
    if mode == "auto":
        coords = _auto_layout(data)
        return coords

    coords = _collect_provided_coords(data, circuit_dir or ".", busxy_path,
                                      dss_path)


    all_base_buses = set()
    for b in data.buses:
        all_base_buses.add(b.name.split(".")[0])

    remaining = [b for b in all_base_buses if b not in coords]
    if remaining:
        auto_coords = _auto_layout(data)
        for base in remaining:
            if base in auto_coords:
                coords[base] = auto_coords[base]

    for b in data.buses:
        base = b.name.split(".")[0]
        if base in coords:
            b.x, b.y = coords[base]
            b.is_estimated = not b.coorddefined

    return coords


def resolve_coordinates(
    data: CircuitData,
    circuit_dir: str | Path,
    busxy_path: str | Path | None = None,
    dss_path: str | Path | None = None,
) -> dict[str, tuple[float, float]]:
    """Resolve coordinates for every bus (backward-compatible alias).

    Uses geographic mode if any bus has Coorddefined=True, otherwise auto.
    ``dss_path`` enables reading coordinates embedded in a combined .dss file.
    """
    has_coords = any(b.coorddefined for b in data.buses)
    if not has_coords and busxy_path is None and dss_path is not None:
        has_coords = bool(load_embedded_busxy(dss_path))
    mode = "geographic" if has_coords else "auto"
    return compute_layout(data, mode, circuit_dir, busxy_path, dss_path)
