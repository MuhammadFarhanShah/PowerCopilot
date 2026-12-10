"""Determine the direction of solved power flow along drawn connections."""
from __future__ import annotations

from core.designer.connectivity import (
    BUSBAR_CANON_HANDLE,
    ConnectivityResult,
    synthesize,
    terminal_key,
)
from core.designer.model import Circuit, CircuitEdge, CircuitNode

FLOW_MIN_KW = 0.5


def _direction_sign(power: complex) -> int:
    """Return +1 into the element, -1 out, or 0 below the flow deadband."""
    if abs(power.real) >= FLOW_MIN_KW:
        return 1 if power.real > 0 else -1
    if abs(power.imag) >= FLOW_MIN_KW:
        return 1 if power.imag > 0 else -1
    return 0


def _element_names_by_id(element_map: dict[str, str]) -> dict[str, list[str]]:
    by_id: dict[str, list[str]] = {}
    for full_name, diagram_id in sorted(element_map.items()):
        by_id.setdefault(diagram_id, []).append(full_name)
    return by_id


def _best_name(
    names: list[str] | None,
    terminal_kw: dict[str, list[complex]],
    terminals_needed: int = 1,
) -> str | None:
    best: str | None = None
    for full_name in names or ():
        powers = terminal_kw.get(full_name)
        if not powers or len(powers) < terminals_needed:
            continue
        if best is None or len(powers) > len(terminal_kw[best]):
            best = full_name
    return best


def _endpoint_terminal_index(
    conn: ConnectivityResult,
    node: CircuitNode,
    handle: str | None,
) -> int | None:
    if node.type == "busbar":
        key = terminal_key(node.id, BUSBAR_CANON_HANDLE)
    else:
        key = terminal_key(node.id, handle or "t1")
    if key in conn.grounded_terminals:
        return None
    buses = conn.node_buses.get(node.id, [])
    bus = conn.terminal_bus.get(key)
    if bus is None or bus not in buses:
        return None
    return buses.index(bus)


def _terminal_power_at(
    conn: ConnectivityResult,
    node: CircuitNode | None,
    handle: str | None,
    by_id: dict[str, list[str]],
    terminal_kw: dict[str, list[complex]],
    index: int | None = None,
) -> complex | None:
    if node is None or node.type in ("busbar", "ground"):
        return None
    key = terminal_key(node.id, handle or "t1")
    if key in conn.grounded_terminals:
        return None
    buses = conn.node_buses.get(node.id, [])
    bus = conn.terminal_bus.get(key)
    if bus is None or bus not in buses:
        return None
    terminal_index = _endpoint_terminal_index(conn, node, handle) if index is None else index
    if terminal_index is None:
        return None
    full_name = _best_name(
        by_id.get(node.id), terminal_kw, terminals_needed=terminal_index + 1)
    if full_name is None:
        return None
    powers = terminal_kw[full_name]
    return powers[terminal_index] if terminal_index < len(powers) else None


def _endpoint_sign(
    edge: CircuitEdge,
    source_end: bool,
    nodes: dict[str, CircuitNode],
    by_id: dict[str, list[str]],
    terminal_kw: dict[str, list[complex]],
    conn: ConnectivityResult,
) -> int | None:
    node_id = edge.source if source_end else edge.target
    node = nodes.get(node_id)
    handle = edge.sourceHandle if source_end else edge.targetHandle
    power = _terminal_power_at(conn, node, handle, by_id, terminal_kw)
    if power is None:
        return None
    return _direction_sign(power) or None


def _line_verdict(
    edge: CircuitEdge,
    nodes: dict[str, CircuitNode],
    by_id: dict[str, list[str]],
    terminal_kw: dict[str, list[complex]],
    conn: ConnectivityResult,
) -> bool | None:
    source_node = nodes.get(edge.source)
    target_node = nodes.get(edge.target)
    source_is_load = source_node is not None and source_node.type == "load"
    target_is_load = target_node is not None and target_node.type == "load"
    if target_is_load and not source_is_load:
        return False
    if source_is_load and not target_is_load:
        return True

    if not conn.line_buses.get(edge.id):
        return None
    full_name = _best_name(by_id.get(edge.id), terminal_kw)
    if full_name is None:
        return None
    sign = _direction_sign(terminal_kw[full_name][0])
    return None if sign == 0 else sign < 0


def _wire_verdict(
    edge: CircuitEdge,
    nodes: dict[str, CircuitNode],
    by_id: dict[str, list[str]],
    terminal_kw: dict[str, list[complex]],
    conn: ConnectivityResult,
) -> bool | None:
    source_node = nodes.get(edge.source)
    target_node = nodes.get(edge.target)
    source_is_load = source_node is not None and source_node.type == "load"
    target_is_load = target_node is not None and target_node.type == "load"
    if target_is_load and not source_is_load:
        return False
    if source_is_load and not target_is_load:
        return True

    source_sign = _endpoint_sign(edge, True, nodes, by_id, terminal_kw, conn)
    target_sign = _endpoint_sign(edge, False, nodes, by_id, terminal_kw, conn)
    if source_sign is None and target_sign is None:
        return None
    if target_sign is None:
        return source_sign > 0
    if source_sign is None:
        return target_sign < 0
    if source_sign < 0 < target_sign:
        return False
    if source_sign > 0 > target_sign:
        return True
    return None


def edge_terminal_power(
    edge: CircuitEdge,
    nodes: dict[str, CircuitNode],
    by_id: dict[str, list[str]],
    terminal_kw: dict[str, list[complex]],
    conn: ConnectivityResult,
) -> complex | None:
    """Return the complex power carried by a line or wire, if measurable."""
    if edge.type == "line":
        return _terminal_power_at(
            conn, nodes.get(edge.source), edge.sourceHandle, by_id, terminal_kw, index=0)
    source = _terminal_power_at(
        conn, nodes.get(edge.source), edge.sourceHandle, by_id, terminal_kw)
    target = _terminal_power_at(
        conn, nodes.get(edge.target), edge.targetHandle, by_id, terminal_kw)
    if source is None:
        return target
    if target is None:
        return source
    return source if abs(source) >= abs(target) else target


def edge_flow_reversed(
    circuit: Circuit,
    terminal_kw: dict[str, list[complex]],
    element_map: dict[str, str] | None = None,
    conn: ConnectivityResult | None = None,
) -> dict[str, bool]:
    """Return edge IDs whose solved flow runs against the drawn direction."""
    element_map = element_map or {}
    if not terminal_kw or not element_map:
        return {edge.id: False for edge in circuit.edges}
    if conn is None:
        conn = synthesize(circuit)
    nodes = {node.id: node for node in circuit.nodes}
    by_id = _element_names_by_id(element_map)
    verdicts: dict[str, bool] = {}
    for edge in circuit.edges:
        if edge.type == "line":
            verdict = _line_verdict(edge, nodes, by_id, terminal_kw, conn)
        else:
            verdict = _wire_verdict(edge, nodes, by_id, terminal_kw, conn)
        verdicts[edge.id] = verdict is True
    return verdicts
