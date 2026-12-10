"""ROADMAP step 4 - auto-layout, Qt-free.

The module promises exactly three things, each with a test here: the same drawing
always lays out the same way, nothing it places overlaps, and nothing is placed
over a position somebody chose. Everything else is detail.

Note the middle one is scoped honestly: "no overlap" covers the symbols the layout
*places*. A file that already has symbols overlapping keeps them, and
`collisions()` reports them - which the full-schema sample really needs, since it
ships several such pairs (the overlap test below pins the exact list).
"""
from __future__ import annotations

import itertools
import json
from pathlib import Path

from core.designer.autolayout import (
    DEFAULT_SYMBOL_HEIGHT,
    DEFAULT_SYMBOL_WIDTH,
    GRID,
    PADDING,
    assign_layers,
    autolayout,
    collisions,
    layout_issues,
    symbol_size,
)
from core.designer.model import Circuit, CircuitNode, Position


def chain() -> Circuit:
    """source -> bus -> line -> bus -> load, nothing positioned. The smallest thing
    with more than one column and more than one node."""
    return Circuit.model_validate({
        "name": "chain",
        "nodes": [
            {"id": "src", "type": "vsource",
             "params": {"name": "SRC", "basekv": 4.16, "phases": 3, "r1": 0.1, "x1": 0.5}},
            {"id": "bs", "type": "busbar", "params": {"name": "BUS1", "basekv": 4.16}},
            {"id": "bl", "type": "busbar", "params": {"name": "BUS2", "basekv": 4.16}},
            {"id": "ld", "type": "load",
             "params": {"name": "L1", "kv": 4.16, "kw": 1000, "pf": 1.0, "phases": 3}},
        ],
        "edges": [
            {"id": "w1", "type": "wire", "source": "src", "sourceHandle": "t1",
             "target": "bs", "targetHandle": "b0"},
            {"id": "ln1", "type": "line", "source": "bs", "sourceHandle": "c0",
             "target": "bl", "targetHandle": "b0",
             "params": {"name": "LINE1", "length": 1, "units": "mi",
                        "r1": 0.5, "x1": 0.8, "r0": 0.5, "x0": 0.8, "phases": 3}},
            {"id": "w2", "type": "wire", "source": "bl", "sourceHandle": "c0",
             "target": "ld", "targetHandle": "t1"},
        ],
    })


def positions(circuit: Circuit) -> dict[str, tuple[float, float]]:
    return {n.id: (n.position.x, n.position.y) for n in circuit.nodes}


def star() -> Circuit:
    """One source feeding four loads: everything lands in a single column."""
    return Circuit.model_validate({
        "name": "star",
        "nodes": [
            {"id": "src", "type": "vsource",
             "params": {"name": "SRC", "basekv": 4.16, "phases": 3, "r1": 0.1, "x1": 0.5}},
        ] + [{"id": n, "type": "load",
              "params": {"name": n.upper(), "kv": 4.16, "kw": 1, "pf": 1, "phases": 3}}
             for n in "abcd"],
        "edges": [
            {"id": f"e{i}", "type": "wire", "source": "src", "sourceHandle": "t1",
             "target": n, "targetHandle": "t1"}
            for i, n in enumerate("abcd", start=1)
        ],
    })


def overlaps(a, b) -> bool:
    aw, ah = symbol_size(a)
    bw, bh = symbol_size(b)
    return (abs(a.position.x - b.position.x) < (aw + bw) / 2.0
            and abs(a.position.y - b.position.y) < (ah + bh) / 2.0)


# --- determinism ------------------------------------------------------------

def test_the_same_drawing_lays_out_the_same_way_twice():
    assert positions(autolayout(chain())) == positions(autolayout(chain()))


def test_node_order_does_not_change_the_result():
    """The property worth testing: a drawing rebuilt from a file, or re-sorted by an
    undo, must not draw differently for no reason."""
    original = chain()
    shuffled = original.model_copy(deep=True)
    shuffled.nodes.reverse()
    shuffled.edges.reverse()
    assert positions(autolayout(shuffled)) == positions(autolayout(original))


def test_repeated_runs_are_identical():
    circuit = chain()
    runs = [positions(autolayout(circuit)) for _ in range(5)]
    assert all(run == runs[0] for run in runs)


# --- layers -----------------------------------------------------------------

def test_the_source_is_in_the_first_column_and_the_load_the_last():
    layers = assign_layers(chain())
    assert layers == {"src": 0, "bs": 1, "bl": 2, "ld": 3}


def test_columns_increase_to_the_right():
    """A one-line diagram is read left to right, so this is not cosmetic."""
    xs = positions(autolayout(chain()))
    assert xs["src"][0] < xs["bs"][0] < xs["bl"][0] < xs["ld"][0]


def test_a_node_with_no_path_from_a_source_still_gets_placed():
    """An orphan load must not vanish, and must not be drawn on the substation."""
    circuit = chain()
    circuit.nodes.append(CircuitNode(
        id="orphan", type="load",
        params={"name": "ORPH", "kv": 4.16, "kw": 1, "pf": 1, "phases": 3}))
    spots = positions(autolayout(circuit))
    assert spots["orphan"] != spots["src"]
    assert assign_layers(circuit)["orphan"] > assign_layers(circuit)["ld"]


# --- the grid ---------------------------------------------------------------

def test_every_symbol_lands_on_the_grid():
    for node in autolayout(chain()).nodes:
        assert node.position.x % GRID == 0, node.id
        assert node.position.y % GRID == 0, node.id


# --- no overlap -------------------------------------------------------------

def test_no_two_symbols_overlap():
    nodes = autolayout(chain()).nodes
    for a, b in itertools.combinations(nodes, 2):
        assert not overlaps(a, b), f"{a.id} overlaps {b.id}"


def test_several_nodes_in_one_column_do_not_overlap():
    """The column case, where a naive layout puts everything at one y."""
    placed = autolayout(star())
    loads = [n for n in placed.nodes if n.type == "load"]
    assert len({n.position.y for n in loads}) == 4, "four loads, four rows"
    for a, b in itertools.combinations(placed.nodes, 2):
        assert not overlaps(a, b), f"{a.id} overlaps {b.id}"


def test_a_wide_symbol_pushes_its_column_apart():
    """A transformer is far wider than a load; sharing a pitch with a load would put
    the next column inside it. The wide symbol has to be a middle one - a wide symbol
    in the last column has nothing to push away from."""
    circuit = chain()
    next(n for n in circuit.nodes if n.id == "bl").width = 400.0
    spots = positions(autolayout(circuit))
    assert spots["ld"][0] - spots["bl"][0] >= 400.0 + PADDING - 1e-6


# --- existing choices are respected -----------------------------------------

def test_a_node_that_already_has_a_position_keeps_it():
    circuit = chain()
    next(n for n in circuit.nodes if n.id == "bl").position = Position(x=1234.0, y=-77.0)
    spots = positions(autolayout(circuit))
    assert spots["bl"] == (1234.0, -77.0)
    assert spots["src"] != (1234.0, -77.0)


def test_a_fully_placed_drawing_is_returned_untouched():
    circuit = autolayout(chain())
    assert positions(autolayout(circuit)) == positions(circuit)


def test_the_input_is_not_modified():
    """A view function that edits the document is a bug waiting for an undo stack."""
    circuit = chain()
    autolayout(circuit)
    assert all(n.position is None for n in circuit.nodes)


def test_waypoints_belonging_to_moved_nodes_are_dropped():
    """Carried over, they would draw wires that no longer meet anything."""
    circuit = chain()
    circuit.edges[1].waypoints = [Position(x=0.0, y=0.0), Position(x=50.0, y=50.0)]
    assert autolayout(circuit).edges[1].waypoints is None


# --- reporting --------------------------------------------------------------

def test_structural_problems_are_available_without_blocking_the_layout():
    """You wire a circuit up in stages and let it tidy itself; the problems list says
    what is still missing and the layout works anyway."""
    circuit = chain()
    circuit.nodes = [n for n in circuit.nodes if n.id != "src"]
    assert layout_issues(circuit), "a circuit with no source must report something"
    assert all(n.position is not None for n in autolayout(circuit).nodes)



def test_an_empty_circuit_does_not_explode():
    empty = Circuit(name="nothing")
    assert positions(autolayout(empty)) == {}
    assert assign_layers(empty) == {}


# --- the guarantee, at the size of a real drawing ---------------------------

FIXTURE = Path(__file__).parent / "designer" / "fixtures" / "full-circuit.oneline.json"


def unpositioned() -> Circuit:
    """The full-schema sample with every coordinate cleared: nodes of every kind,
    which is where a layout has to survive contact with a real drawing."""
    circuit = Circuit.model_validate(
        json.loads(FIXTURE.read_text(encoding="utf-8")))
    for node in circuit.nodes:
        node.position = None
    for edge in circuit.edges:
        edge.waypoints = None
    return circuit


def test_every_real_node_gets_placed_without_overlapping():
    circuit = unpositioned()
    placed = autolayout(circuit)
    assert len(placed.nodes) == len(circuit.nodes)
    assert all(n.position is not None for n in placed.nodes)
    assert collisions(placed) == []


def test_real_nodes_land_on_the_grid_and_stay_deterministic():
    circuit = unpositioned()
    first, second = autolayout(circuit), autolayout(circuit)
    assert positions(first) == positions(second)
    for node in first.nodes:
        assert node.position.x % GRID == 0 and node.position.y % GRID == 0, node.id


def test_overlaps_that_arrive_with_the_file_are_reported_not_silently_kept():
    """The guarantee is about the symbols the layout places, and this is why.

    The full-schema sample is a hand-made diagram that already ships overlaps:
    two pairs of symbols share a coordinate, and the reactor n_rct sits close
    enough to its two neighbours to overlap them as well. The layout must not
    move any of them - overruling a position somebody chose is worse than an
    overlap - so it reports them instead, and claiming "no overlap" over the
    whole file would be a lie.
    """
    sample = Circuit.model_validate(
        json.loads(FIXTURE.read_text(encoding="utf-8")))
    placed = autolayout(sample)
    before = positions(sample)
    assert collisions(placed) == [
        ("n_brk", "n_rct"), ("n_fuse", "n_stg"),
        ("n_gen", "n_rct"), ("n_pv", "n_reg"),
    ]
    assert positions(placed) == before, "no pre-positioned symbol may be moved"


def test_a_clean_drawing_reports_no_collisions():
    assert collisions(autolayout(unpositioned())) == []

def test_a_sound_circuit_reports_nothing():
    assert layout_issues(chain()) == []


def test_the_default_symbol_size_is_used_when_a_node_declares_none():
    node = chain().nodes[0]
    assert node.width is None and node.height is None
    assert symbol_size(node) == (DEFAULT_SYMBOL_WIDTH, DEFAULT_SYMBOL_HEIGHT)

