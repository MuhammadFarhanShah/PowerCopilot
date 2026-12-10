"""An applied AI fix is written INTO the drawing, so Compile/Solve keep it.

The defect this pins: the skill changes only the live OpenDSS engine, Compile
reloads the engine FROM the drawing, and the drawing never contained the fix -
so pressing Compile (then Solve) silently threw every AI fix away and the
voltage went straight back to the violating number. The fix is the app writing
the skill's `modification` into the drawing as ordinary, undoable drawing data
(`EditorWindow._adopt_ai_change`), which the compiler emits again
(`tapnum` / `enabled` on a regcontrol, `enabled` on a capacitor).

The 13-bus numbers are the reference circuit, independent of the code under
test (`main.py --selfcheck` and `tools/verify_overvoltage_skill.py`): taps
reg1=8/reg2=5/reg3=8 take rg60 from 1.0560 to 1.0498 pu.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from app.editor_window import EditorWindow  # noqa: E402
from core.designer.compiler import compile_circuit  # noqa: E402
from core.designer.model import Circuit  # noqa: E402

THIRTEEN_BUS = "13Bus/IEEE13Nodeckt.dss"

#: The skill's tap result on the 13-bus, exactly as `modification` carries it.
TAP_FIX = {
    "type": "tap",
    "delta": -1,
    "taps": {"reg1": 8, "reg2": 5, "reg3": 8},
    "regulators_locked": ["reg1", "reg2", "reg3"],
}

#: rg60's maximum after the tap fix (reference: verify_overvoltage_skill).
FIXED_MAX_PU = 1.0498


@pytest.fixture(scope="module")
def app():
    instance = QApplication.instance() or QApplication([])
    yield instance
    instance.processEvents()


@pytest.fixture
def window(app, monkeypatch, tmp_path):
    monkeypatch.setenv("CIRCUIT_ALLOWED_ROOT", str(tmp_path))
    win = EditorWindow()
    win.show()
    app.processEvents()
    yield win
    win.close()
    win.deleteLater()
    app.processEvents()


@pytest.fixture
def drawn_13_bus(window, app):
    assert window.open_dss(str(PROJECT_ROOT / "circuits" / THIRTEEN_BUS))
    window.refresh_script()
    app.processEvents()
    return window


def _regulator(window, name):
    return next(s for s in window.scene.symbols()
                if s.kind == "regulator"
                and str(s.params.get("name") or "") == name)


def _capacitor(window, name):
    return next(s for s in window.scene.symbols()
                if s.kind == "capacitor"
                and str(s.params.get("name") or "") == name)


def _apply_fix_in_the_engine(window):
    """Mimic what the skill leaves behind: taps lowered, regulation off, solved."""
    session = window._ensure_session()
    if not session.is_loaded:
        # The editor's session loads on the first compile; the skill always
        # ran against an already-compiled circuit.
        window.compile()
    session.set_regulator_taps(TAP_FIX["taps"])
    session.set_regulator_enabled(TAP_FIX["regulators_locked"], False)
    session.solve()
    session.refresh_snapshot()


# ---------------------------------------------------------------------------
# The compiler must be able to express a fixed tap at all.
# ---------------------------------------------------------------------------

def _feeder_with_regulator(**extra) -> Circuit:
    nodes: list[dict] = [
        {"id": "src", "type": "vsource",
         "params": {"name": "SRC1", "basekv": 12.47, "pu": 1.0, "phases": 3,
                    "mvasc3": 2000, "mvasc1": 2100}},
        {"id": "b1", "type": "busbar", "params": {"name": "BUS-SRC", "basekv": 12.47}},
        {"id": "b2", "type": "busbar", "params": {"name": "BUS-END", "basekv": 12.47}},
        {"id": "reg", "type": "regulator",
         "params": {"name": "REG1", "phases": 3, "kv": 12.47, "kva": 5000,
                    "vreg": 122, "band": 2, "ptratio": 60, "ctprim": 300,
                    "r": 0, "x": 0, **extra}},
    ]
    edges: list[dict] = [
        {"id": "e1", "type": "wire", "source": "src", "sourceHandle": "t1",
         "target": "b1", "targetHandle": "b0"},
        {"id": "e2", "type": "wire", "source": "b1", "sourceHandle": "c0",
         "target": "reg", "targetHandle": "t1"},
        {"id": "e3", "type": "wire", "source": "reg", "sourceHandle": "t2",
         "target": "b2", "targetHandle": "b0"},
    ]
    return Circuit.model_validate({"name": "regtest", "nodes": nodes, "edges": edges})


def test_the_compiler_emits_a_drawn_tap_position_and_stand_down():
    """`tapnum` + `enabled=no` reach the `new regcontrol.` line - and ONLY then."""
    plain = "\n".join(compile_circuit(
        _feeder_with_regulator()).commands).lower()
    assert "tapnum" not in plain, "an untouched regulator must not gain a tap"
    assert "enabled=no" not in plain

    fixed = "\n".join(compile_circuit(
        _feeder_with_regulator(tapnum=8, enabled=False)).commands).lower()
    assert "new regcontrol.reg1" in fixed
    line = next(ln for ln in fixed.splitlines() if "new regcontrol.reg1" in ln)
    assert "tapnum=8" in line
    assert "enabled=no" in line


def test_the_compiler_emits_a_capacitor_the_drawing_switched_off():
    """A capacitor carried as off compiles out of service; a live one does not."""
    def _circuit(**cap_params):
        nodes = [
            {"id": "src", "type": "vsource",
             "params": {"name": "SRC1", "basekv": 12.47, "pu": 1.0, "phases": 3,
                        "mvasc3": 2000, "mvasc1": 2100}},
            {"id": "b1", "type": "busbar", "params": {"name": "BUS1", "basekv": 12.47}},
            {"id": "cap", "type": "capacitor",
             "params": {"name": "CAP1", "phases": 3, "kv": 12.47, "kvar": 600,
                        **cap_params}},
        ]
        edges = [
            {"id": "e1", "type": "wire", "source": "src", "sourceHandle": "t1",
             "target": "b1", "targetHandle": "b0"},
            {"id": "e2", "type": "wire", "source": "b1", "sourceHandle": "c0",
             "target": "cap", "targetHandle": "t1"},
        ]
        return Circuit.model_validate({"name": "captest", "nodes": nodes,
                                       "edges": edges})

    live = "\n".join(compile_circuit(_circuit()).commands).lower()
    assert "new capacitor.cap1" in live
    assert "enabled=no" not in live

    off = "\n".join(compile_circuit(_circuit(enabled=False)).commands).lower()
    cap_line = next(ln for ln in off.splitlines() if "new capacitor.cap1" in ln)
    assert "enabled=no" in cap_line


# ---------------------------------------------------------------------------
# The live GUI: skill report -> drawing -> compile -> the fix is still there.
# ---------------------------------------------------------------------------

def test_a_tap_fix_lands_in_the_drawing_and_survives_compile_and_solve(
        drawn_13_bus, app):
    window = drawn_13_bus
    _apply_fix_in_the_engine(window)
    assert window._ensure_session().get_compact_voltages()[
        "summary"]["max_pu"] == pytest.approx(FIXED_MAX_PU, abs=1e-3)

    dock = window._docks["ai"]
    dock._on_tool_executed(
        "run_skill",
        {},
        {"data": {
            "applied": True,
            "actions": [{"type": "modification", "detail": dict(TAP_FIX)}],
        }},
        "ok",
    )
    window._on_ai_circuit_state_changed("run_skill")
    app.processEvents()

    # 1. The drawing carries the fix, as ordinary parameters.
    for name, tap in TAP_FIX["taps"].items():
        symbol = _regulator(window, name)
        assert symbol.params.get("tapnum") == tap
        assert symbol.params.get("enabled") is False
    # 2. The script panel - what Compile sends - shows it.
    script = window.script_view.toPlainText().lower()
    assert "tapnum=8" in script and "tapnum=5" in script
    assert script.count("enabled=no") >= 3
    # 3. No warning state: engine and drawing agree again.
    assert window._ai_changed_engine is False
    assert window._overlay._stale is False
    # 4. The badge table shows the drawn circuit: three regulator taps on
    #    different phases make rg60 slightly unbalanced (1.0498 / 1.0311 / 1.0498),
    #    so the badge shows the worst (most-deviated) phase (1.0498), matching the engine-level max.
    assert window._solved_voltages["rg60"] == pytest.approx(
        1.049800383587052, abs=1e-6)
    assert window._ensure_session().get_compact_voltages()["summary"][
        "max_pu"] == pytest.approx(FIXED_MAX_PU, abs=1e-3)
    assert window._ensure_session().get_data().bus_by_name("rg60").voltage_pu_display == pytest.approx(
        1.049800383587052, abs=1e-6)

    # 5. Compile + Solve rebuild the drawn circuit: badges return to the
    #    drawn value (no spike back to the violating state), converged, 0 violations.
    window.compile()
    window.solve(quiet=True)
    app.processEvents()
    assert window._solved_voltages["rg60"] == pytest.approx(
        1.049800383587052, abs=1e-6)
    assert window._ensure_session().get_compact_voltages()["summary"][
        "max_pu"] == pytest.approx(FIXED_MAX_PU, abs=1e-3)
    assert window._ensure_session().get_compact_voltages()["summary"][
        "violation_count"] == 0
    assert window._ensure_session().get_compact_voltages()["summary"][
        "converged"] is True

    # 6. One undo removes the whole adoption.
    window.undo_stack.undo()
    app.processEvents()
    # Original IEEE-13 tapnum values: reg1=9, reg2=6, reg3=9
    original_tapnums = {"reg1": 9, "reg2": 6, "reg3": 9}
    for name in TAP_FIX["taps"]:
        assert _regulator(window, name).params.get("tapnum") == original_tapnums[name]
    assert "tapnum=8" not in window.script_view.toPlainText().lower()


def test_set_regulator_tap_tool_survives_compile_and_solve(drawn_13_bus, app):
    from mcp_server import tools

    window = drawn_13_bus
    window.compile()
    session = window._ensure_session()
    session.solve()
    args = {"regulator": "reg1", "tap": 8}
    result = tools.set_regulator_tap(session, **args)
    assert result["ok"] is True

    dock = window._docks["ai"]
    dock._on_tool_executed("set_regulator_tap", args, result, "ok")
    window._on_ai_circuit_state_changed("set_regulator_tap")
    app.processEvents()
    assert _regulator(window, "reg1").params.get("tapnum") == 8
    assert _regulator(window, "reg1").params.get("enabled") is False

    window.compile()
    window.solve(quiet=True)
    app.processEvents()
    regulator = next(
        item for item in session.list_regulators() if item["name"] == "reg1"
    )
    assert regulator["tap"] == 8
    assert regulator["enabled"] is False


def test_a_multi_capacitor_skill_keeps_the_real_bus_kv_after_compile(
        drawn_13_bus, app):
    window = drawn_13_bus
    window.compile()
    session = window._ensure_session()
    name = session.create_capacitor("671", 300.0)
    session.solve()
    session.refresh_snapshot()
    assert name == "ai_cap_1"

    dock = window._docks["ai"]
    dock._on_tool_executed(
        "run_skill",
        {},
        {"data": {
            "applied": True,
            "actions": [{"bus": "671", "kvar": 300.0}],
        }},
        "ok",
    )
    window._on_ai_circuit_state_changed("run_skill")
    app.processEvents()

    capacitor = _capacitor(window, "ai_cap_1")
    assert capacitor.params.get("kv") == pytest.approx(4.16, abs=0.01)

    window.compile()
    window.solve(quiet=True)
    app.processEvents()
    engine_cap = next(
        item for item in window._ensure_session().list_capacitors()
        if item["name"] == "ai_cap_1"
    )
    assert engine_cap["kv"] == pytest.approx(4.16, abs=0.01)
    assert engine_cap["kvar"] == pytest.approx(300.0)


def test_successful_non_mutating_tool_clears_the_previous_change_record(
        drawn_13_bus):
    dock = drawn_13_bus._docks["ai"]
    dock._last_ai_change = dict(TAP_FIX)

    dock._on_tool_executed(
        "run_skill",
        {},
        {"data": {"applied": False, "actions": []}},
        "ok",
    )

    assert dock.last_ai_change is None


def test_a_reactor_fix_is_placed_and_wired_on_the_drawing(drawn_13_bus, app):
    window = drawn_13_bus
    before = len(window.scene.wires())
    dock = window._docks["ai"]
    dock._last_ai_change = {
        "type": "reactor", "element": "ai_reactor_rg60", "bus": "rg60",
        "kv": 7.2052, "kvar": 300.0, "candidate_source": "ladder",
    }
    window._on_ai_circuit_state_changed("run_skill")
    app.processEvents()

    reactors = [s for s in window.scene.symbols() if s.kind == "reactor"]
    assert len(reactors) == 1
    assert reactors[0].params.get("name") == "ai_reactor_rg60"
    assert reactors[0].params.get("kvar") == 300.0
    assert len(window.scene.wires()) == before + 1, "the reactor must be wired in"
    script = window.script_view.toPlainText().lower()
    assert "new reactor.ai_reactor_rg60" in script
    assert "kvar=300" in script
    assert window._ai_changed_engine is False


def test_an_added_der_keeps_the_real_bus_kv_after_compile_solve(
        drawn_13_bus, app):
    from mcp_server import tools
    from app.ai_dock import extract_tool_change

    window = drawn_13_bus
    window.compile()
    session = window._ensure_session()
    session.solve()
    args = {"bus": "671", "kw": 100.0, "pf": 1.0}
    result = tools.add_der(session, **args)
    assert result["ok"] is True

    dock = window._docks["ai"]
    dock._on_tool_executed("add_der", args, result, "ok")
    window._on_ai_circuit_state_changed("add_der")
    app.processEvents()

    generator = next(
        symbol for symbol in window.scene.symbols()
        if symbol.kind == "generator"
        and symbol.params.get("name") == result["data"]["name"].split(".", 1)[1]
    )
    assert generator.params.get("kv") == pytest.approx(4.16, abs=0.01)

    window.compile()
    window.solve(quiet=True)
    app.processEvents()
    full_name = result["data"]["name"].lower()
    assert any(
        element.full_name.lower() == full_name
        for element in session.get_data().elements
    )
    assert any(
        full_name in line.lower() and "kv=4.16" in line.lower()
        for line in window.script_view.toPlainText().splitlines()
    )


def test_remove_shunt_tool_survives_compile_and_solve(drawn_13_bus, app):
    from mcp_server import tools

    window = drawn_13_bus
    window.compile()
    session = window._ensure_session()
    session.solve()
    result = tools.remove_shunt(session, "Capacitor.cap1")
    assert result["ok"] is True

    dock = window._docks["ai"]
    args = {"name": "Capacitor.cap1"}
    dock._on_tool_executed("remove_shunt", args, result, "ok")
    window._on_ai_circuit_state_changed("remove_shunt")
    app.processEvents()
    assert _capacitor(window, "cap1").params.get("enabled") is False

    window.compile()
    window.solve(quiet=True)
    app.processEvents()
    capacitor = next(
        item for item in session.list_capacitors() if item["name"] == "cap1"
    )
    assert capacitor["enabled"] is False


def test_der_hosting_skill_leaves_a_generator_on_the_drawing_not_a_capacitor(
        drawn_13_bus, app):
    """A `run_skill` der_hosting_capacity run must place the generator symbol.

    The skill leaves the DER applied on the engine and the drawing must
    mirror it.  Before the fix the adapter classified every action with a
    `bus` as a capacitor with kvar=0, so the next Compile silently replaced
    the real generator with a zero-size capacitor and the voltage went
    straight back to the pre-fix number.
    """
    from mcp_server import tools

    window = drawn_13_bus
    window.compile()
    session = window._ensure_session()
    session.solve()
    result = tools.run_skill(
        session, "der_hosting_capacity", {"bus": "675", "size_kw": 500.0}
    )
    assert result["ok"] is True
    assert result["data"]["applied"] is True

    engine_name = result["data"]["actions"][-1]["element"]
    dock = window._docks["ai"]
    dock._on_tool_executed("run_skill", {}, result, "ok")
    window._on_ai_circuit_state_changed("run_skill")
    app.processEvents()

    # A generator symbol, wired in, with the real kW - not a capacitor.
    generator = next(
        symbol for symbol in window.scene.symbols()
        if symbol.kind == "generator"
        and symbol.params.get("name") == engine_name
    )
    assert generator.params.get("kw") == pytest.approx(500.0)
    assert generator.params.get("kv") == pytest.approx(4.16, abs=0.01)
    assert not any(
        s.kind == "capacitor"
        and str(s.params.get("name") or "") == engine_name
        for s in window.scene.symbols()
    ), "the DER must not be drawn as a capacitor"

    # Compile/Solve keep the generator instead of replacing it.
    window.compile()
    window.solve(quiet=True)
    app.processEvents()
    assert any(
        e.class_name == "Generator" and e.name == engine_name
        for e in session.get_data().elements
    )
    assert any(
        f"new generator.{engine_name}".lower() in line.lower()
        and "kw=500" in line.lower()
        for line in window.script_view.toPlainText().splitlines()
    )


def test_a_capacitor_fix_updates_the_bank_on_the_drawing(drawn_13_bus, app):
    window = drawn_13_bus
    dock = window._docks["ai"]
    dock._last_ai_change = {
        "type": "capacitor", "element": "cap1", "kvar_before": 600.0,
        "kvar_after": 300.0, "enabled_after": True, "reduction_fraction": 0.5,
    }
    window._on_ai_circuit_state_changed("run_skill")
    app.processEvents()

    assert _capacitor(window, "cap1").params.get("kvar") == 300.0
    assert "kvar=300" in window.script_view.toPlainText().lower()
    assert window._ai_changed_engine is False


def test_a_capacitor_switched_off_compiles_as_off(drawn_13_bus, app):
    window = drawn_13_bus
    dock = window._docks["ai"]
    dock._last_ai_change = {
        "type": "capacitor", "element": "cap2", "kvar_before": 100.0,
        "kvar_after": 100.0, "enabled_after": False, "reduction_fraction": 1.0,
    }
    window._on_ai_circuit_state_changed("run_skill")
    app.processEvents()

    assert _capacitor(window, "cap2").params.get("enabled") is False
    line = next(ln for ln in window.script_view.toPlainText().lower().splitlines()
                if "new capacitor.cap2" in ln)
    assert "enabled=no" in line
    window.compile()
    window.solve(quiet=True)
    app.processEvents()
    cap = next(
        item for item in window._ensure_session().list_capacitors()
        if item["name"] == "cap2"
    )
    assert cap["enabled"] is False


def test_a_change_the_drawing_cannot_express_keeps_the_old_warning(
        drawn_13_bus, app):
    window = drawn_13_bus
    dock = window._docks["ai"]
    dock._last_ai_change = {"type": "something_else"}
    window._on_ai_circuit_state_changed("run_skill")
    app.processEvents()

    assert window._ai_changed_engine is True, (
        "an undrawable change must keep the honest engine-mismatch warning")
    assert window._overlay._stale is True


def test_a_non_skill_tool_name_refuses_to_write_the_drawing(
        drawn_13_bus, app):
    """The adapter only knows about the skill paths; anything else is refused
    before it can place one parameter or symbol into the drawing."""
    window = drawn_13_bus
    dock = window._docks["ai"]
    dock._last_ai_change = {
        "type": "tap", "delta": -1,
        "taps": {"reg1": 8, "reg2": 5, "reg3": 8},
        "regulators_locked": ["reg1", "reg2", "reg3"],
    }
    window._on_ai_circuit_state_changed("inspect_bus")
    app.processEvents()

    # Same as a real tap fix (engine change), but NOT written into the drawing.
    assert window._ai_changed_engine is True
    assert window._overlay._stale is True
    # Original IEEE-13 tapnum values should be unchanged
    original_tapnums = {"reg1": 9, "reg2": 6, "reg3": 9}
    for name in TAP_FIX["taps"]:
        assert _regulator(window, name).params.get("tapnum") == original_tapnums[name]
    assert "tapnum=8" not in window.script_view.toPlainText().lower()


def test_capacitor_placement_skill_immediately_updates_gui_voltage_badges(
        drawn_13_bus, app):
    """Running capacitor_placement_optimization with apply=True must immediately
    adopt the capacitor onto the diagram and update the on-screen voltage badges
    without requiring manual compile or solve."""
    from mcp_server import tools

    window = drawn_13_bus
    window.compile()
    window.solve(quiet=True)
    session = window._ensure_session()
    voltage_611_before = window._solved_voltages.get("611")
    assert voltage_611_before == pytest.approx(0.9608, abs=0.001)

    result = tools.run_skill(
        session, "capacitor_placement_optimization",
        {"apply": True, "max_banks": 1, "max_total_kvar": 600.0, "candidate_buses": ["611"]}
    )
    assert result["ok"] is True
    assert result["data"]["applied"] is True

    dock = window._docks["ai"]
    dock._on_tool_executed("run_skill", {}, result, "ok")
    window._on_ai_circuit_state_changed("run_skill")
    app.processEvents()

    # The new capacitor is placed on the canvas
    placed = [s for s in window.scene.symbols() if s.kind == "capacitor" and "ai_cap" in str(s.params.get("name") or "")]
    assert len(placed) == 1

    # Live GUI voltages are updated immediately without manual compile/solve
    voltage_611_after = window._solved_voltages.get("611")
    assert voltage_611_after > voltage_611_before
    assert voltage_611_after == pytest.approx(0.9949, abs=0.005)

    badge_611 = next(b for b in window._overlay._badges if b.bus == "611")
    assert badge_611.pu == pytest.approx(voltage_611_after, abs=0.0001)


# ---------------------------------------------------------------------------
# Regression: raw skill type strings and case-insensitive name matching
# ---------------------------------------------------------------------------

def test_adopt_tap_change_accepts_raw_skill_type_tap_adjustment(drawn_13_bus, app):
    """_adopt_ai_change must route 'tap_adjustment' (the raw STRATEGY_TAP constant)
    to _adopt_tap_change, not fall through to [].

    Reproduces the bug: skill emits type='tap_adjustment', editor expected
    type='tap', nothing was written to the drawing, compile reverted the fix.
    """
    window = drawn_13_bus
    window.compile()
    app.processEvents()

    # The raw overvoltage_mitigation modification dict — type NOT normalised.
    raw_change = {
        "type": "tap_adjustment",
        "delta": -1,
        "taps": {"reg1": 8, "reg2": 5, "reg3": 8},
        "regulators_locked": ["reg1", "reg2", "reg3"],
    }

    written = window._adopt_tap_change(raw_change)
    app.processEvents()

    # Must have written something — not the empty-list fallback.
    assert written, "raw 'tap_adjustment' type must be adopted into the drawing"
    assert _regulator(window, "reg1").params.get("tapnum") == 8


def test_adopt_tap_change_case_insensitive_regulator_names(drawn_13_bus, app):
    """Regulator names from the engine (lowercase) must match drawing symbols
    regardless of the case stored in the drawing's 'name' parameter.

    Reproduces the bug: _adopt_tap_change built a dict keyed by
    s.params['name'] exactly (e.g. 'Reg1') and looked up 'reg1' from the skill
    — the key was missing, the guard returned [], nothing was written.
    """
    window = drawn_13_bus
    window.compile()
    app.processEvents()

    # The tap dict uses UPPERCASE names (as if the engine returned them that way).
    uppercase_change = {
        "type": "tap",
        "delta": -1,
        "taps": {"REG1": 8, "REG2": 5, "REG3": 8},
        "regulators_locked": ["REG1", "REG2", "REG3"],
    }

    written = window._adopt_tap_change(uppercase_change)
    app.processEvents()

    assert written, "uppercase engine names must resolve to the drawing regulators"
    assert _regulator(window, "reg1").params.get("tapnum") == 8
    # Regulation must be disabled (locked).
    assert _regulator(window, "reg1").params.get("enabled") is False
