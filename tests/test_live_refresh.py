"""Hermetic tests for the live in-memory circuit refresh (GUI shows mutations).

Covers the pipeline that makes an in-memory engine mutation visible in the GUI,
without ever touching the .dss file on disk:
1. CircuitSession.refresh_snapshot() re-extracts element properties and
   structure from the LIVE engine after a mutation, while the file on disk
   stays byte-identical (the in-memory-only contract),
2. AIAssistantWorker._run_tool signals circuit_state_changed for every
   state-changing tool - including load_solve_getvoltages, which was missing
   (pre-existing gap) - and re-extracts only when mitigate_overvoltage
   actually modified the circuit,
3. InspectorDock.set_data re-shows the selected element from fresh data, so
   the properties table updates without a re-click,
4. ElementTreeDock.set_data preserves the user's show/hide choices across
   refreshes (brand-new elements default to visible),
5. MainWindow._on_ai_circuit_state_changed re-renders the inspector/tree for
   a mitigation, which is the live user story: change the tap, see the value.

Uses a small synthetic regulator circuit calibrated like
tests/test_overvoltage_skill.py's; nothing touches the network.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

# Same headless idiom as main.py and the other GUI tests.
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

import app.ai_dock as ai_dock  # noqa: E402
import app.main_window as main_window  # noqa: E402
from app.ai_dock import AIAssistantWorker  # noqa: E402
from app.element_tree import ElementTreeDock  # noqa: E402
from app.inspector import InspectorDock  # noqa: E402
from core.session import CircuitSession  # noqa: E402
from tools.ollama_utils import DEFAULT_MODEL  # noqa: E402

#: One-bus regulated synthetic circuit: a transformer + RegControl feeds a
#: single load. After a static solve the regulator sits near tap 9 (vreg 127
#: on a 2400 V base drives it up), so tap-1 stays well inside MinTap/MaxTap.
SYNTH_REG = """Clear
New Circuit.SynthR basekv=4.16 pu=1.03 phases=3 MVAsc3=2000 MVAsc1=2200
New Linecode.lc1 nphases=3 r1=0.4 x1=0.7 r0=1.2 x0=2.1 units=km normamps=400
New Line.lfeed bus1=sourcebus bus2=r1 linecode=lc1 length=0.6
New Transformer.reg phases=3 windings=2 xhl=0.02 wdg=1 bus=r1 conn=wye kv=2.4 kva=5000 %loadloss=0.2 wdg=2 bus=r2 conn=wye kv=2.4 kva=5000 %loadloss=0.2
New RegControl.rc1 transformer=reg winding=2 vreg=127 band=2 ptratio=20 ctprim=700
New Load.lo1 bus1=r2.1.2.3 phases=3 conn=delta kv=4.16 kw=150 pf=0.9 model=1
Set VoltageBases=[4.16]
CalcVoltageBases
Set controlmode=static
"""


def _write(tmp_path: Path, name: str, text: str) -> str:
    path = tmp_path / f"{name}.dss"
    path.write_text(text, encoding="utf-8")
    return str(path)


def _load_solved(path: str) -> CircuitSession:
    session = CircuitSession()
    session.load_path(path, solve=False)
    session.solve()
    return session


def _elem(data, class_name: str, name: str):
    return next(
        e for e in data.elements
        if e.class_name == class_name and e.name == name
    )


def _table_value(insp: InspectorDock, key: str) -> str | None:
    """The Value cell of the properties table row named ``key``."""
    table = insp._props_table
    for row in range(table.rowCount()):
        item = table.item(row, 0)
        if item is not None and item.text() == key:
            value_item = table.item(row, 1)
            return value_item.text() if value_item is not None else None
    return None


def test_refresh_snapshot_sees_mutation_but_never_touches_the_disk(tmp_path):
    """Live values reappear in the snapshot; the .dss file stays identical."""
    path = _write(tmp_path, "LiveSynth", SYNTH_REG)
    disk_before = Path(path).read_bytes()
    session = _load_solved(path)

    snap0 = session.refresh_snapshot()
    tap_before = _elem(snap0, "RegControl", "rc1").properties.get("TapNum", "")

    regs = session.list_regulators()
    assert regs, "the synthetic circuit must expose a regulator"
    session.set_regulator_taps({regs[0]["name"]: regs[0]["tap"] - 1})
    session.ensure_reactor("synth_reactor", "r2", 4.16, 100.0, enabled=True)

    snap1 = session.refresh_snapshot()
    tap_after = _elem(snap1, "RegControl", "rc1").properties.get("TapNum", "")
    assert tap_after != tap_before, (
        "the refreshed snapshot must show the live tap, not the load-time one"
    )
    reactors = [e for e in snap1.elements if e.class_name == "Reactor"]
    assert any(e.name == "synth_reactor" for e in reactors), (
        "an element added in memory must appear after a refresh"
    )
    assert "Reactor" in snap1.classes_found
    # In-memory only: the file on disk is byte-for-byte unchanged.
    assert Path(path).read_bytes() == disk_before


class _StubSession:
    """Just enough session for _run_tool's refresh call, with a recorder.

    `dss_path` is here because the worker now reads it: a load or solve tool can
    only change the engine by bringing in a DIFFERENT circuit, and that is
    detected by comparing the loaded path before and after the call. The real
    CircuitSession always has the attribute, so the stub must too.
    """

    def __init__(self):
        self.refreshed = 0
        self.dss_path = None

    def refresh_snapshot(self):
        self.refreshed += 1
        return None

    def list_elements(self):
        return {"ok": True, "data": [], "units": {}, "hint": None}


def test_worker_signals_every_state_changing_tool(monkeypatch):
    """A tool signals only when it really left the engine different.

    Retargeted by the review fix. The old version asserted that
    `load_solve_getvoltages` and `solve_powerflow` ALWAYS signalled, which is
    what put a red "the engine no longer matches the drawing" on screen for the
    user's very first, ordinary question. The rule now is:

    * `mitigate_overvoltage` with `circuit_modified` -> signal, and re-extract;
    * a LOADING tool -> signal only when the circuit it loaded is a DIFFERENT
      one, which is a change of the session's loaded path;
    * a read-only tool, a failed tool, or a clean dry run -> never.
    """
    QApplication.instance() or QApplication([])
    session = _StubSession()
    worker = AIAssistantWorker(
        session=session,
        messages=[{"role": "user", "content": "hi"}],
        tools_schema=[],
    )
    events: list[str] = []
    worker.circuit_state_changed.connect(events.append)

    envelopes = {
        "mitigate_overvoltage": {"ok": True, "data": {"circuit_modified": True}},
        "load_solve_getvoltages": {"ok": True, "data": {}},
        "solve_powerflow": {"ok": True, "data": {}},
        "get_all_bus_voltages": {"ok": True, "data": {}},
        "load_circuit": {"ok": False, "error": "boom"},
    }

    def _tool(_session, name, _args, **kw):
        # A successful load leaves the session pointing at a file, which is what
        # the real loader does.
        if name in ("load_solve_getvoltages", "solve_powerflow", "load_circuit"):
            _session.dss_path = r"C:\somewhere\circuits\circuit.dss"
        return envelopes[name]

    monkeypatch.setattr(ai_dock, "execute_session_tool", _tool)

    worker._run_tool("mitigate_overvoltage", {})
    assert events == ["mitigate_overvoltage"]
    assert session.refreshed == 1, "a real modification must re-extract"

    worker._run_tool("load_solve_getvoltages", {})
    assert events == ["mitigate_overvoltage", "load_solve_getvoltages"], (
        "loading a DIFFERENT circuit must signal, combo tool included"
    )
    assert session.refreshed == 1, "load/solve refresh through their own path"

    # Solving the circuit that is ALREADY loaded changes nothing, so it is
    # silent. This is the case the review measured as a false alarm.
    worker._run_tool("solve_powerflow", {})
    assert len(events) == 2, (
        "re-solving the circuit already loaded must be silent; "
        f"got {events}"
    )

    # Read-only tool: never signals.
    worker._run_tool("get_all_bus_voltages", {})
    assert len(events) == 2

    # Dry run that reverted exactly: ok, but nothing modified -> no signal.
    envelopes["mitigate_overvoltage"] = {
        "ok": True,
        "data": {"circuit_modified": False, "revert_verified": True},
    }
    worker._run_tool("mitigate_overvoltage", {})
    assert len(events) == 2
    assert session.refreshed == 1

    # Failed tool: never signals.
    worker._run_tool("load_circuit", {})
    assert len(events) == 2


def test_re_measuring_the_same_circuit_does_not_signal(monkeypatch):
    """The half of the rule the first test cannot see.

    Loading the SAME circuit again - which is what happens when the AI measures
    the drawing the user is already looking at - must not signal. Without this
    the "only when the circuit changed" half of the contract is untested, and an
    implementation that always signals would pass the test above.
    """
    QApplication.instance() or QApplication([])
    session = _StubSession()
    session.dss_path = r"C:\somewhere\circuits\current.dss"
    worker = AIAssistantWorker(
        session=session,
        messages=[{"role": "user", "content": "hi"}],
        tools_schema=[],
    )
    events: list[str] = []
    worker.circuit_state_changed.connect(events.append)
    monkeypatch.setattr(
        ai_dock, "execute_session_tool",
        lambda s, name, args, **kw: {"ok": True, "data": {}},
    )

    worker._run_tool("load_solve_getvoltages", {})
    worker._run_tool("solve_powerflow", {})

    assert events == [], (
        "measuring the circuit that is already loaded must be silent; "
        f"got {events}"
    )


def test_inspector_table_updates_after_a_live_refresh(tmp_path):
    """Re-selecting is not required: set_data re-shows the fresh values."""
    QApplication.instance() or QApplication([])
    session = _load_solved(_write(tmp_path, "InspSynth", SYNTH_REG))
    session.refresh_snapshot()
    data = session.get_data()

    transformer = _elem(data, "Transformer", "reg")
    insp = InspectorDock()
    try:
        insp.show_element(transformer)
        taps_before = _table_value(insp, "Taps")
        assert taps_before is not None, "Taps is a default-visible row"

        regs = session.list_regulators()
        session.set_regulator_taps({regs[0]["name"]: regs[0]["tap"] - 1})
        fresh = session.refresh_snapshot()

        insp.set_data(fresh)
        assert insp._current_element is not transformer, (
            "the selection must be re-shown from the fresh snapshot"
        )
        assert insp._current_element.full_name == transformer.full_name
        taps_after = _table_value(insp, "Taps")
        fresh_tf = _elem(fresh, "Transformer", "reg")
        assert taps_after == fresh_tf.properties.get("Taps", "")
        assert taps_after != taps_before, (
            "the table must show the live tap, not the load-time one"
        )
    finally:
        insp.deleteLater()
        QApplication.processEvents()


def test_tree_refresh_preserves_show_hide_choices(tmp_path):
    """A refresh must not re-check elements the user hid; new ones show."""
    QApplication.instance() or QApplication([])
    session = _load_solved(_write(tmp_path, "TreeSynth", SYNTH_REG))
    tree = ElementTreeDock()
    try:
        tree.set_data(session.refresh_snapshot())
        target = "Load.lo1"
        assert target in tree._element_visibility
        tree._element_visibility[target] = False

        session.ensure_reactor("synth_reactor", "r2", 4.16, 100.0, enabled=True)
        tree.set_data(session.refresh_snapshot())

        assert tree._element_visibility[target] is False, (
            "the user's hide choice must survive a refresh"
        )
        assert tree._element_visibility.get("Reactor.synth_reactor") is True, (
            "a brand-new element defaults to visible"
        )
    finally:
        tree.deleteLater()
        QApplication.processEvents()


def test_mitigation_handler_updates_inspector_and_tree(monkeypatch, tmp_path):
    """The live user story: change a tap in memory, the GUI shows it."""
    from test_api_key_settings import _MemorySettings, _reset_settings_store

    QApplication.instance() or QApplication([])
    _reset_settings_store()
    monkeypatch.setattr(main_window, "QSettings", _MemorySettings)
    monkeypatch.setattr(ai_dock, "list_ollama_models", lambda *a, **k: [DEFAULT_MODEL])

    window = main_window.MainWindow()
    try:
        session = window._session
        session.load_path(_write(tmp_path, "WinSynth", SYNTH_REG), solve=False)
        session.solve()
        session.refresh_snapshot()
        window._dss_path = session.dss_path  # the file-open path sets this too
        window._on_circuit_loaded(
            session.get_data(), dict(session.resolved_coordinates)
        )

        transformer = _elem(session.get_data(), "Transformer", "reg")
        window._inspector_dock.show_element(transformer)
        taps_before = _table_value(window._inspector_dock, "Taps")

        # Simulate exactly what the worker does after mitigate_overvoltage:
        # mutate engine memory, re-extract, then emit the signal.
        regs = session.list_regulators()
        session.set_regulator_taps({regs[0]["name"]: regs[0]["tap"] - 1})
        session.refresh_snapshot()
        window._on_ai_circuit_state_changed("mitigate_overvoltage")

        taps_after = _table_value(window._inspector_dock, "Taps")
        assert taps_after is not None and taps_after != taps_before, (
            "the inspector must show the new tap without a re-click"
        )
        assert window._inspector_dock._current_element is not transformer
        assert window._tree_dock._data is session.get_data()
        assert window._inspector_dock._data is session.get_data()
    finally:
        window.deleteLater()
        QApplication.processEvents()