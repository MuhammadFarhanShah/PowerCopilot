# New in this tree, not a port. The designer's equivalent is frontend/src/lib/layout.ts
# (JSX, dagre + elkjs), which is unusable here: this module has to be testable with
# no display and no browser.
"""Turn a circuit with no drawing coordinates into one that can be looked at.

Used when a ``.dss`` is opened and the file carried no coordinates of its own. The
13-bus happens to ship a ``IEEE13Node_BusXY.csv`` beside it; most files do not, and
a feeder that opens as a pile of symbols stacked at the origin is not a result.

**Layered left to right, because that is how a one-line diagram is read.** Columns
come from BFS distance along the drawn edges from the source, so a substation
transformer lands beside the source and the load it feeds further right. Within a
column, elements are ordered by id, never by insertion order, so the same drawing
always produces the same picture.

Three properties this module guarantees, each of them a test:

* **Deterministic.** No dict iteration order, no randomness, no dependence on which
  order the caller happened to build the nodes in.
* **Nothing overlaps.** Column pitch exceeds the widest symbol and row pitch
  exceeds the tallest, so two symbols can never share a rectangle.
* **Nothing is invented over an existing choice.** A node that already has a
  position keeps it; only the ones with none are placed. Someone who has dragged a
  symbol somewhere on purpose does not get overruled by a re-layout.
"""
from __future__ import annotations

from core.designer.connectivity import synthesize
from core.designer.grounding import position_ground_nodes
from core.designer.model import Circuit, CircuitNode, Position

#: Fallback symbol size when a node declares none, in scene units.
DEFAULT_SYMBOL_WIDTH = 80.0
DEFAULT_SYMBOL_HEIGHT = 40.0

#: Everything lands on this grid, so a laid-out drawing can still be dragged freely
#: and every symbol stays aligned with the others.
GRID = 10.0

#: Gap between one symbol and the next, horizontally and vertically.
PADDING = 60.0

#: Where a laid-out drawing starts. Negative so the source sits left of the origin
#: and the drawing grows into positive space, which is where a pan/zoom view
#: expects to find content.
ORIGIN = (-400.0, -300.0)


def _snap(value: float) -> float:
    """Round to the grid, exactly, so the same input always lands on the same dot."""
    return round(value / GRID) * GRID


def symbol_size(node: CircuitNode) -> tuple[float, float]:
    return (node.width or DEFAULT_SYMBOL_WIDTH, node.height or DEFAULT_SYMBOL_HEIGHT)


def _adjacency(circuit: Circuit) -> dict[str, set[str]]:
    """Undirected node-to-node neighbours, from the drawn edges.

    Built from the edges rather than from the synthesised bus names on purpose: a
    layout follows the *drawing*, and the drawing follows the user's wires,
    including ones that currently make an invalid circuit. Fixing a broken drawing
    should not require it to be electrically valid first.

    **Undirected, deliberately** (PHASE 2a). Following `source -> target` instead was
    measured and is worse, not better: the 13-bus is wired bus-to-bus, so a directed
    walk chains every bus into one long column and *more* edges climb (29 of 42)
    instead of fewer (23). What is left open is that those 23 climb, because a
    device and the bus feeding it land in the same layer and the layer is ordered by
    id. Closing that needs a bus-aware two-pass layout, not a different adjacency;
    see the Phase 2 section of the UX report.
    """
    neighbours: dict[str, set[str]] = {n.id: set() for n in circuit.nodes}
    node_types = {n.id: n.type for n in circuit.nodes}
    for edge in circuit.edges:
        if (node_types.get(edge.source) == "ground"
                or node_types.get(edge.target) == "ground"):
            continue
        if edge.source in neighbours and edge.target in neighbours:
            neighbours[edge.source].add(edge.target)
            neighbours[edge.target].add(edge.source)
    return neighbours


def assign_layers(circuit: Circuit) -> dict[str, int]:
    """Column index per node: BFS distance from a source, 0 for the sources.

    A node not reachable from any source gets its own column after the rest rather
    than being dropped or joined to column 0 — it still has to appear somewhere,
    and pretending it belongs with the source is how an orphan load ends up drawn
    on top of the substation.
    """
    neighbours = _adjacency(circuit)
    sources = sorted(n.id for n in circuit.nodes if n.type == "vsource")
    layers: dict[str, int] = {}
    frontier = list(sources)
    for src in frontier:
        layers[src] = 0
    depth = 0
    while frontier:
        depth += 1
        nxt: list[str] = []
        for node_id in frontier:
            for other in sorted(neighbours[node_id]):
                if other not in layers:
                    layers[other] = depth
                    nxt.append(other)
        frontier = nxt
    if len(layers) < len(neighbours):
        spare = (max(layers.values()) if layers else -1) + 1
        for node_id in sorted(neighbours):
            if node_id not in layers:
                layers[node_id] = spare
                spare += 1
    return layers


#: Which way the flow runs. The names are the layout, so a caller never has to
#: remember which letter is which.
LEFT_TO_RIGHT = "left-to-right"
TOP_DOWN = "top-down"


def autolayout(circuit: Circuit, direction: str = LEFT_TO_RIGHT,
               overwrite: bool = False) -> Circuit:
    """Return a copy of `circuit` with every unplaced node given a position.

    Pure: the input is not modified, because the caller may want to compare, undo,
    or throw the result away. A layout is a *view* decision, and a view function
    that edits the document behind the editor's back is a bug waiting for an undo
    stack to meet it.

    ``direction`` is `TOP_DOWN` or `LEFT_TO_RIGHT`. Both use the same layer order -
    BFS distance from the source - so a top-down drawing is the *same* tree read
    the other way: the source at the top, flow downward, siblings side by side.

    ``overwrite`` replaces positions the model already had. It is how the editor's
    "tree" layout ignores a file's own BusXY coordinates: those are a drawing, and
    "lay this out as a tree" means lay it out as a tree. Left off, a position that
    somebody chose is kept, which is what "from file coordinates" wants.
    """
    placed = circuit.model_copy(deep=True)
    layers = assign_layers(circuit)

    by_layer: dict[int, list[CircuitNode]] = {}
    for node in placed.nodes:
        if node.type == "ground":
            continue
        by_layer.setdefault(layers[node.id], []).append(node)

    vertical = direction == TOP_DOWN
    ordered = sorted(by_layer)
    along_start = ORIGIN[1] if vertical else ORIGIN[0]
    across_start = ORIGIN[0] if vertical else ORIGIN[1]
    across = across_start
    for index, layer in enumerate(ordered):
        column = sorted(by_layer[layer], key=lambda n: n.id)
        # A layer's advance must clear the widest symbol on BOTH sides of the gap:
        # the one just placed and the one about to be. Using only the current layer
        # puts a 240-wide busbar one narrow source to its left straight on top of it.
        # That is exactly what the full-schema sample does, and exactly what a
        # one-layer test of uniform symbols never sees.
        def depth(node: CircuitNode) -> float:
            return symbol_size(node)[1 if vertical else 0]

        deepest_here = max(depth(n) for n in column)
        deepest_next = 0.0
        if index + 1 < len(ordered):
            deepest_next = max(depth(n) for n in by_layer[ordered[index + 1]])
        along = along_start
        for node in column:
            if node.position is None or overwrite:
                x, y = (along, across) if vertical else (across, along)
                node.position = Position(x=_snap(x), y=_snap(y))
                # Waypoints belonged to the old geometry. Carried over, they would
                # draw wires that no longer meet anything.
                for edge in placed.edges:
                    if edge.waypoints and (edge.source == node.id or edge.target == node.id):
                        edge.waypoints = None
            along += depth(node) + PADDING
        across += max(deepest_here, deepest_next) + PADDING

    position_ground_nodes(placed)
    return placed


def collisions(circuit: Circuit) -> list[tuple[str, str]]:
    """Pairs of symbols whose rectangles overlap, by id, in a stable order.

    "No overlap" is a promise about the symbols `autolayout` **places**, not about
    every symbol in the file. A drawing that already has two symbols on the same
    point keeps them there, because overruling a position somebody chose is worse
    than an overlap - and the full-schema sample really does contain two such
    pairs. So the guarantee is reported rather than assumed, and the editor can
    halo the offenders instead of pretending the drawing is clean.
    """
    nodes = [n for n in circuit.nodes if n.position is not None]
    found: list[tuple[str, str]] = []
    for i, a in enumerate(nodes):
        aw, ah = symbol_size(a)
        for b in nodes[i + 1:]:
            bw, bh = symbol_size(b)
            if (abs(a.position.x - b.position.x) < (aw + bw) / 2.0
                    and abs(a.position.y - b.position.y) < (ah + bh) / 2.0):
                found.append((a.id, b.id) if a.id <= b.id else (b.id, a.id))
    return sorted(found)


def layout_issues(circuit: Circuit) -> list[str]:
    """Structural problems a caller should show before trusting this layout.

    Separate from `autolayout` so that laying out is still possible on a
    half-finished drawing — you wire up the pieces first, then let it tidy itself —
    while the caller can still ask what is wrong.
    """
    return [f"{i.severity}: {i.code}: {i.message}" for i in synthesize(circuit).issues]
    neighbours: dict[str, set[str]] = {n.id: set() for n in circuit.nodes}
    for edge in circuit.edges:
        if edge.source in neighbours and edge.target in neighbours:
            neighbours[edge.source].add(edge.target)
            neighbours[edge.target].add(edge.source)
    return neighbours
