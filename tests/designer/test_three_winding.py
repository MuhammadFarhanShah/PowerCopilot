"""Three-winding transformers: a third entry in `windings` is a third terminal."""
"""Three-winding transformers: a third terminal, two more leakage reactances.

Ported from opendss-designer tests/test_three_winding.py.

DROPPED (2 of 7), listed here rather than left to a silent skip:
  * test_tertiary_bus_is_energized_at_its_own_voltage - needs engine.solve(); the engine is not
    ported and all engine access belongs to CircuitSession (core/session.py)
  * test_three_windings_survive_export_and_import   - needs core/importer.py (not ported) and
    engine.solve()
The five kept tests pin the terminal list, the emitted text and the validator, all of which are
ported code.
"""
from core.designer.compiler import compile_circuit, export_dss
from core.designer.connectivity import synthesize
from core.designer.model import Circuit, node_terminals
from core.designer.validate import validate


# A 115 kV source feeding a substation transformer with a 12.47 kV secondary
# and a 4.16 kV tertiary, a load on each low-side bus. `wire_tertiary=False`
# leaves t3 in the air, which the validator has to notice.
def _substation(windings: int = 3, wire_tertiary: bool = True,
                tertiary_load_pin: str | None = None,
                integer_windings: bool = False) -> Circuit:
    wdgs = [
        {"kv": 115, "kva": 10000, "conn": "delta"},
        {"kv": 12.47, "kva": 10000, "conn": "wye"},
        {"kv": 4.16, "kva": 5000, "conn": "wye"},
    ][:windings]
    # `integer_windings=True` writes the SPELLING the editor's properties panel
    # produces (`windings=3` as a plain int) instead of the list of dicts. Both must
    # compile to the same command; see
    # test_a_transformer_configured_with_an_integer_reaches_the_dss_text.
    xf_params = {"name": "T1", "phases": 3, "xhl": 8.0, "xht": 12.0, "xlt": 6.0,
                 "pctloadloss": 0.5, "windings": wdgs}
    if integer_windings:
        xf_params["windings"] = windings
    nodes: list[dict] = [
        {"id": "src", "type": "vsource",
         "params": {"name": "SRC1", "basekv": 115, "pu": 1.0, "phases": 3,
                    "mvasc3": 2000, "mvasc1": 2100}},
        {"id": "bhv", "type": "busbar", "params": {"name": "BUS-HV", "basekv": 115}},
        {"id": "bmv", "type": "busbar", "params": {"name": "BUS-MV", "basekv": 12.47}},
        {"id": "xf", "type": "transformer", "params": xf_params},
        {"id": "ldmv", "type": "load",
         "params": {"name": "LOAD-MV", "kv": 12.47, "kw": 3000, "pf": 0.95,
                    "phases": 3, "conn": "wye", "model": 1}},
    ]
    edges: list[dict] = [
        {"id": "e1", "type": "wire", "source": "src", "sourceHandle": "t1",
         "target": "bhv", "targetHandle": "b0"},
        {"id": "e2", "type": "wire", "source": "bhv", "sourceHandle": "c0",
         "target": "xf", "targetHandle": "t1"},
        {"id": "e3", "type": "wire", "source": "xf", "sourceHandle": "t2",
         "target": "bmv", "targetHandle": "b0"},
        {"id": "e4", "type": "wire", "source": "bmv", "sourceHandle": "c0",
         "target": "ldmv", "targetHandle": "t1"},
    ]
    if windings == 3 and wire_tertiary:
        nodes.append({"id": "blv", "type": "busbar",
                      "params": {"name": "BUS-LV", "basekv": 4.16}})
        nodes.append({"id": "ldlv", "type": "load",
                      "params": {"name": "LOAD-LV", "kv": 4.16, "kw": 1500, "pf": 0.9,
                                 "phases": 1 if tertiary_load_pin else 3,
                                 "conn": "wye", "model": 1,
                                 **({"phasing": tertiary_load_pin} if tertiary_load_pin else {})}})
        edges.append({"id": "e5", "type": "wire", "source": "xf", "sourceHandle": "t3",
                      "target": "blv", "targetHandle": "b0"})
        edges.append({"id": "e6", "type": "wire", "source": "blv", "sourceHandle": "c0",
                      "target": "ldlv", "targetHandle": "t1"})
    return Circuit.model_validate({"name": "threewdg", "nodes": nodes, "edges": edges})


def test_terminal_list_follows_the_winding_count():
    three = next(n for n in _substation(3).nodes if n.type == "transformer")
    two = next(n for n in _substation(2).nodes if n.type == "transformer")
    assert node_terminals(three) == ["t1", "t2", "t3"]
    assert node_terminals(two) == ["t1", "t2"]
    assert synthesize(_substation(3)).node_buses["xf"] == ["bus_hv", "bus_mv", "bus_lv"]


def test_three_windings_reach_the_dss_text():
    joined = "\n".join(compile_circuit(_substation(3)).commands).lower()
    assert ("new transformer.t1 phases=3 windings=3 buses=(bus_hv, bus_mv, bus_lv) "
            "conns=(delta, wye, wye) kvs=(115, 12.47, 4.16) kvas=(10000, 10000, 5000) "
            "xhl=8 %loadloss=0.5 xht=12 xlt=6") in joined
    assert "set voltagebases=[4.16, 12.47, 115]" in joined


def test_two_windings_compile_as_before():
    """No tertiary, no extra reactances -- a circuit drawn before this must
    produce the same command it always did."""
    joined = "\n".join(compile_circuit(_substation(2)).commands).lower()
    assert "windings=2 buses=(bus_hv, bus_mv)" in joined
    assert "xht" not in joined and "xlt" not in joined


def test_unwired_tertiary_is_reported_and_a_two_winding_unit_has_no_t3():
    issues = validate(_substation(3, wire_tertiary=False))
    assert any(i.code == "unconnected-terminal" and "t3" in i.message for i in issues)
    issues = validate(_substation(2))
    assert not any("t3" in i.message for i in issues)


def test_phases_start_fresh_on_the_tertiary():
    """A load pinned to C on the tertiary bus is fine: every winding hands
    its bus all the phases the transformer has, the same as the secondary."""
    issues = validate(_substation(3, tertiary_load_pin="C"))
    assert not [i for i in issues if i.severity == "error"], issues
    assert not any(i.code == "phase-mismatch" for i in issues), issues
def test_winding_count_understands_both_spellings_of_windings():
    """The GUI writes an int, the importer writes a list. Both must mean 3.

    `app/properties.py` declares `windings` as `kind="int", minimum=2, maximum=3`,
    so an element configured in the editor carried `windings=3` as an integer. Only
    the list spelling was understood: `node_terminals` called that element two
    windings (no `t3`, no unconnected-terminal error) while the same integer reached
    the compiler and raised `TypeError: object of type 'int' has no len()` there.
    """
    from core.designer.model import CircuitNode, winding_count

    three_list = [{"kv": 115}, {"kv": 12.47}, {"kv": 4.16}]
    for value in (3, three_list):
        assert winding_count({"windings": value}) == 3, value
        node = CircuitNode(id="xf", type="transformer", params={"windings": value})
        assert node_terminals(node) == ["t1", "t2", "t3"], value
    for value in (2, [{"kv": 115}, {"kv": 12.47}]):
        assert winding_count({"windings": value}) == 2, value
        node = CircuitNode(id="xf", type="transformer", params={"windings": value})
        assert node_terminals(node) == ["t1", "t2"], value
    # Nothing, a nonsense value, or a bool is two windings - never a crash.
    for value in (None, {}, "3", True, 0, 1):
        assert winding_count({"windings": value}) == 2, value
    assert winding_count({}) == 2


def test_a_transformer_configured_with_an_integer_reaches_the_dss_text():
    """The crash itself, pinned. `compile_circuit` iterates `windings`, so the
    integer had to be expanded into the list of winding dicts before this."""
    joined = "\n".join(
        compile_circuit(_substation(3, integer_windings=True)).commands).lower()
    assert "windings=3" in joined
    assert "xht=" in joined and "xlt=" in joined

