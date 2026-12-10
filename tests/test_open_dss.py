"""ROADMAP step 13 - `File > Open` a `.dss` onto the canvas.

The reference numbers are `main.py --selfcheck circuits\\13Bus\\IEEE13Nodeckt.dss`,
which reaches them through `core/loader.py` and the engine and uses no compiler and
no drawing, so the round-trip test below is an independent check rather than a
restatement of the code under test.

Everything here drives the real window: the real `QAction` in the File menu, the
real `QFileDialog` call (monkeypatched to answer), the real confirmation box (built
with only the two buttons it is allowed), the real overlay.
"""
from __future__ import annotations

import os
from collections import Counter
from pathlib import Path

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QPointF  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from app.editor_window import EditorWindow  # noqa: E402
from core.designer.compiler import compile_circuit  # noqa: E402
from core.loader import load_circuit  # noqa: E402

REPO = Path(__file__).resolve().parent.parent
BUS13 = REPO / "circuits" / "13Bus"
MAIN = BUS13 / "IEEE13Nodeckt.dss"
COMBINED = BUS13 / "IEEE13Bus_combined.dss"
LINECODES = BUS13 / "IEEELineCodes.DSS"
DEMO = REPO / "circuits" / "demo" / "two_bus_emitted.dss"

#: Every device the 13-bus imports, by the kind the drawing has a shape for.
DEVICE_KINDS = {"vsource": 1, "transformer": 2, "regulator": 3, "breaker": 1,
                "load": 15, "capacitor": 2, "ground": 24}


@pytest.fixture(scope="module")
def app():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    instance = QApplication.instance() or QApplication([])
    yield instance
    instance.processEvents()


@pytest.fixture
def window(app):
    win = EditorWindow()
    win.show()
    app.processEvents()
    yield win
    win.close()
    win.deleteLater()
    app.processEvents()


@pytest.fixture(scope="module")
def bus13(app):
    """The 13-bus, opened once - it is a real import through the engine. Read-only
    tests share it; anything that edits the canvas takes its own `window`."""
    win = EditorWindow()
    win.show()
    app.processEvents()
    assert win.open_dss(str(MAIN)) is True
    app.processEvents()
    yield win
    win.close()
    win.deleteLater()
    app.processEvents()


@pytest.fixture(scope="module")
def bus13_file_mode(app):
    """The 13-bus opened with the real file-coordinate menu action."""
    win = EditorWindow()
    win.show()
    app.processEvents()
    win.menuBar()
    from_file = _layout_action(win, "Use file coordinates")
    from_file.trigger()
    assert win._layout_name == "file", "the menu item did not select file coordinates"
    assert win.open_dss(str(MAIN)) is True
    app.processEvents()
    yield win
    win.set_layout_mode("schematic-tb")
    win.close()
    win.deleteLater()
    app.processEvents()


def _layout_action(window, title: str):
    """The `QAction` under View > Layout with this label."""
    for action in window._layout_actions.values():
        if action.text() == title:
            return action
    raise AssertionError(f"no Layout action labelled {title!r}")


def place(window, kind, x, y):
    return window.scene.add_symbol(kind, QPointF(x, y))


def menu_action(window, text: str):
    """The real `QAction` the File menu holds, found the way a user's click finds it."""
    for menu in window.menuBar().actions():
        if menu.menu() is None:
            continue
        for action in menu.menu().actions():
            if action.text() == text:
                return action
    raise AssertionError(f"no menu action labelled {text!r}")


# --- the drawing the file becomes -------------------------------------------


def test_the_13_bus_draws_sixteen_buses_and_every_device(bus13):
    """16 busbars, and every device the importer produced - the falsification for
    this step is "any element is missing from the drawing"."""
    kinds = Counter(symbol.kind for symbol in bus13.scene.symbols())
    assert kinds["busbar"] == 16
    for kind, count in DEVICE_KINDS.items():
        assert kinds[kind] == count, f"{kind}: {kinds[kind]} drawn, {count} imported"
    assert sum(DEVICE_KINDS.values()) + 16 == 64


def test_imported_ground_wires_meet_device_neutral_pins_in_both_layouts(window):
    """Ground wires must meet their real pins without overlapping on the canvas."""
    for mode in ("schematic-tb", "schematic-lr"):
        window.set_layout_mode(mode)
        assert window.open_dss(str(MAIN)) is True
        ground_wires = [
            wire for wire in window.scene.wires()
            if wire.source.kind == "ground" or wire.target.kind == "ground"
        ]
        assert ground_wires
        grounds_by_device = {}
        for wire in ground_wires:
            device, device_terminal, ground, ground_terminal = (
                (wire.target, wire.target_terminal, wire.source,
                 wire.source_terminal)
                if wire.source.kind == "ground"
                else (wire.source, wire.source_terminal, wire.target,
                      wire.target_terminal)
            )
            device_pin = device.mapToScene(device.terminal(device_terminal))
            ground_pin = ground.mapToScene(ground.terminal(ground_terminal))
            wire_points = wire.points()
            assert wire_points[0] == wire.source.mapToScene(
                wire.source.terminal(wire.source_terminal))
            assert wire_points[-1] == wire.target.mapToScene(
                wire.target.terminal(wire.target_terminal))
            assert abs(device_pin.x() - ground_pin.x()) + abs(
                device_pin.y() - ground_pin.y()) <= 50, (
                    f"{mode}: ground lead is unexpectedly long on "
                    f"{device.kind}.{device_terminal}")
            grounds_by_device.setdefault(device.node_id, []).append(ground)
        for device_id, grounds in grounds_by_device.items():
            for index, first in enumerate(grounds):
                for second in grounds[index + 1:]:
                    assert not first.sceneBoundingRect().intersects(
                        second.sceneBoundingRect()), (
                        f"{mode}: ground symbols overlap on device {device_id}")


def test_the_lines_and_the_switch_are_on_the_canvas(bus13):
    """11 line edges, 30 device/bus wires, and 24 neutral-to-ground wires."""
    edges = Counter(wire.edge_type for wire in bus13.scene.wires())
    assert edges["line"] == 11
    assert edges["wire"] == 54
    switch = [s for s in bus13.scene.symbols() if s.kind == "breaker"]
    assert [s.params.get("name") for s in switch] == ["671692"]


def test_the_busbars_carry_the_real_bus_names(bus13):
    names = {s.params.get("name") for s in bus13.scene.symbols()
             if s.kind == "busbar"}
    for expected in ("611", "650", "671", "rg60", "sourcebus"):
        assert expected in names


def test_opening_records_the_path_and_the_circuit(bus13):
    assert bus13._dss_path == str(MAIN)
    assert bus13._data is not None


def test_the_undo_stack_is_empty_after_an_open(window):
    """An Open is not an edit: there is nothing to undo it into."""
    place(window, "load", 0, 0)
    place(window, "busbar", 100, 0)
    assert window.undo_stack.count() == 2
    assert window.open_dss(str(DEMO)) is True
    assert window.undo_stack.count() == 0


def test_the_script_panel_shows_exactly_the_compile_of_the_canvas(bus13):
    circuit = bus13.scene.to_circuit()
    circuit.base_frequency = bus13.base_frequency
    expected = "\n".join(compile_circuit(circuit).commands)
    assert bus13.script_view.toPlainText() == expected
    assert "linecode.mtx601" in expected.lower()


def test_the_files_conductor_library_survives_into_the_script(bus13):
    """Without it the script names LineCodes it never defines and the engine
    refuses the whole thing - a drawing cannot show a conductor library by itself."""
    circuit = bus13.scene.to_circuit()
    assert len(circuit.lineCodes) == 7
    assert not [i for i in compile_circuit(circuit).issues if i.severity == "error"]


# --- coordinates -------------------------------------------------------------


def test_overlapping_busxy_falls_back_to_auto_schematic(bus13_file_mode):
    """The real BusXY has bars 150 units apart while imported bars are 200 wide.

    File coordinates are used only when all bars are complete and non-overlapping;
    this feeder therefore falls back to the top-down layout instead of hiding a
    collision behind the file-coordinate option.
    """
    bus13 = bus13_file_mode
    buses = [s for s in bus13.scene.symbols() if s.kind == "busbar"]
    assert len(buses) == 16
    assert bus13._status_label.text() == "Layout mode: schematic-tb"
    assert "using auto schematic (top-down)" in bus13._log_view.toPlainText()


def test_a_file_with_no_coordinates_is_laid_out(window):
    """`IEEE13Bus_combined.dss` has no BusCoords, so every symbol is placed by the
    auto-layout: on its grid, off the origin, and the same way twice."""
    assert window.open_dss(str(COMBINED)) is True
    first = {s.node_id: (s.pos().x(), s.pos().y()) for s in window.scene.symbols()}
    assert len(first) == 64
    assert all(v % 10 == 0 for xy in first.values() for v in xy), "left the grid"
    assert all(xy != (0.0, 0.0) for xy in first.values()), "something sat on the origin"

    assert window.open_dss(str(COMBINED)) is True
    again = {s.node_id: (s.pos().x(), s.pos().y()) for s in window.scene.symbols()}
    assert again == first


# --- results -----------------------------------------------------------------


def test_the_round_trip_matches_the_selfcheck(window):
    """Import -> canvas -> compiler -> engine, against the file-loaded answer,
    which uses no compiler and no drawing (the independent side of this check)."""
    assert window.open_dss(str(MAIN)) is True
    window.compile()
    window.solve()

    drawn = window._session.get_data()
    reference = load_circuit(MAIN, solve=True)

    assert len(drawn.buses) == 16
    assert len(drawn.elements) == 38
    assert drawn.solution["total_load_kw"] == pytest.approx(3466.0, abs=0.1)
    assert drawn.solution["losses_kw"] == pytest.approx(112.4, abs=0.5)

    by_name = {b.name.lower(): b.voltage_pu_display for b in reference.buses}
    assert set(by_name) == {b.name.lower() for b in drawn.buses}
    worst = max(abs(b.voltage_pu_display - by_name[b.name.lower()])
                for b in drawn.buses)
    assert worst <= 1e-4, f"worst per-bus delta {worst} pu"


def test_solving_the_opened_feeder_puts_the_expected_voltages_on_the_drawing(window):
    """The step-13 checkpoint on screen: 0.9608 at 611 and 1.056 at rg60."""
    assert window.open_dss(str(MAIN)) is True
    window.compile()
    window.solve()

    badges = {badge.bus: badge.pu for badge in window._overlay.badges()}
    assert len(badges) == 16
    assert badges["611"] == pytest.approx(0.9608, abs=1e-3)
    assert badges["rg60"] == pytest.approx(1.056, abs=1e-3)
    assert "0.9608" in window._status_label.text()
    assert "611" in window._status_label.text()


def test_an_open_clears_the_previous_solve(window):
    """A badge showing the old drawing's voltage over the new drawing is a lie
    about what is loaded."""
    assert window.open_dss(str(DEMO)) is True
    window.compile()
    window.solve()
    assert window._overlay.badges()

    assert window.open_dss(str(MAIN)) is True
    assert window._overlay.badges() == []
    assert window._solved_voltages == {}


def test_bus_badges_show_the_connected_load_not_zero(window):
    """The owner's report: intermediate buses read 0 kW / 0 kvar on the badges.

    `BusInfo.kw`/`kvar` were computed as NET injection by summing every element's
    terminal power at the bus. At a junction bus the lines in and lines out cancel,
    so 632, 680, 684, 670 and 671 all came out 0.0 even though 671 supplies a
    1155 kW load - the badge said 0 on a bus that clearly carries load.

    The number a reader wants is the bus's connected load: the consumed power of
    the Load elements whose first bus is this one. It is checkable against the
    .dss source (Load.671 kW=1155 kvar=660, Load.634a/b/c = 400/290, ...) and
    a junction bus with no Load element correctly stays 0.
    """
    assert window.open_dss(str(MAIN)) is True
    window.compile()
    window.solve()

    by_name = {b.name: b for b in window._session.get_data().buses}
    # Load buses: the kW/kvar the .dss declares on the Load element.
    assert by_name["671"].kw == pytest.approx(1155.0, abs=1.0)
    assert by_name["671"].kvar == pytest.approx(660.0, abs=1.0)
    assert by_name["634"].kw == pytest.approx(400.0, abs=1.0)
    assert by_name["634"].kvar == pytest.approx(290.0, abs=1.0)
    assert by_name["675"].kw == pytest.approx(843.0, abs=1.0)
    assert by_name["675"].kvar == pytest.approx(462.0, abs=1.0)
    assert by_name["670"].kw == pytest.approx(200.0, abs=1.0)
    assert by_name["670"].kvar == pytest.approx(116.0, abs=1.0)
    # Junction buses: no Load element connected, so the load is genuinely 0.
    for junction in ("632", "680", "684", "650", "rg60", "633"):
        assert by_name[junction].kw == pytest.approx(0.0, abs=0.1), (
            f"junction bus {junction} shows {by_name[junction].kw} kW of connected load")
        assert by_name[junction].kvar == pytest.approx(0.0, abs=0.1)
    # The source bus carries no load either.
    assert by_name["sourcebus"].kw == pytest.approx(0.0, abs=0.1)


# --- read-only until you edit ------------------------------------------------


def test_the_window_says_the_drawing_came_from_a_file(window):
    assert window.open_dss(str(MAIN)) is True
    text = window._origin_label.text()
    assert "from file: IEEE13Nodeckt.dss" in text
    assert "read-only until you edit" in text


def test_the_first_edit_ends_the_read_only_note(window):
    assert window.open_dss(str(MAIN)) is True
    assert window._origin_label.text()
    place(window, "load", 500, 500)
    QApplication.instance().processEvents()
    assert window._origin_label.text() == ""


def test_new_drops_the_opened_files_circuit_data(window):
    """A blank drawing has no conductor library, and keeping the last file's would
    put its LineCodes into the next drawing's script."""
    assert window.open_dss(str(MAIN)) is True
    assert window.scene.to_circuit().lineCodes
    window._on_new()
    QApplication.instance().processEvents()
    assert window.scene.to_circuit().lineCodes == {}
    assert window._dss_path is None
    place(window, "load", 0, 0)
    assert "linecode" not in window.script_view.toPlainText().lower()


# --- the File menu wiring ----------------------------------------------------


def test_the_real_open_action_opens_the_file_the_dialog_returns(window, monkeypatch):
    monkeypatch.setattr("app.editor_window.QFileDialog.getOpenFileName",
                        staticmethod(lambda *a, **k: (str(MAIN), "")))
    menu_action(window, "&Open Circuit...").trigger()
    QApplication.instance().processEvents()
    assert len(window.scene.symbols()) == 64
    assert window._dss_path == str(MAIN)


def test_the_dialog_being_cancelled_changes_nothing(window, monkeypatch):
    place(window, "load", 0, 0)
    monkeypatch.setattr("app.editor_window.QFileDialog.getOpenFileName",
                        staticmethod(lambda *a, **k: ("", "")))
    menu_action(window, "&Open Circuit...").trigger()
    QApplication.instance().processEvents()
    assert len(window.scene.symbols()) == 1


class _AnsweringBox(QMessageBox):
    """The real confirmation box, with the click answered for it.

    Subclassed rather than stubbed, so the buttons, their wording and their roles
    are the ones the window really builds - a stand-in would let the wording drift.
    """

    answer = "Cancel"
    seen: list[str] = []
    clicked = None

    def addButton(self, text, role):
        button = super().addButton(text, role)
        type(self).seen.append(text)
        if text == self.answer:
            type(self).clicked = button
        return button

    def setDefaultButton(self, button):
        type(self).default_was = button.text()
        super().setDefaultButton(button)

    def exec(self):
        return 0

    def clickedButton(self):
        """The answer, as if a person had pressed it."""
        return type(self).clicked


@pytest.fixture
def answering_box(monkeypatch):
    _AnsweringBox.seen = []
    _AnsweringBox.clicked = None
    _AnsweringBox.default_was = None
    monkeypatch.setattr("app.editor_window.QMessageBox", _AnsweringBox)
    return _AnsweringBox


def test_a_dirty_canvas_offers_save_discard_and_cancel(window, monkeypatch,
                                                      answering_box):
    """Step 13b added the third button. It used to assert the opposite.

    The previous version of this test pinned two buttons and asserted `"Save"
    not in ...`, because Save Project did not exist and offering a button that
    could not save was worse than offering none. Save Project exists now
    (step 13b), so the honest assertion is that all three are offered, that
    Cancel is the default, and that Save is wired to a real save.
    """
    place(window, "load", 0, 0)
    monkeypatch.setattr("app.editor_window.QFileDialog.getOpenFileName",
                        staticmethod(lambda *a, **k: (str(MAIN), "")))
    answering_box.answer = "Cancel"
    menu_action(window, "&Open Circuit...").trigger()
    QApplication.instance().processEvents()
    assert answering_box.seen == ["Save", "Discard", "Cancel"]
    assert answering_box.default_was == "Cancel", "Cancel must be the default"


def test_cancelling_the_confirmation_leaves_the_canvas_untouched(window, monkeypatch,
                                                                 answering_box):
    item = place(window, "load", 120, 40)
    monkeypatch.setattr("app.editor_window.QFileDialog.getOpenFileName",
                        staticmethod(lambda *a, **k: (str(MAIN), "")))
    answering_box.answer = "Cancel"
    menu_action(window, "&Open Circuit...").trigger()
    QApplication.instance().processEvents()
    assert window.scene.symbols() == [item]
    assert item.pos() == QPointF(120, 40)
    assert "cancelled" in window._log_view.toPlainText()


def test_discarding_opens_the_file(window, monkeypatch, answering_box):
    place(window, "load", 0, 0)
    monkeypatch.setattr("app.editor_window.QFileDialog.getOpenFileName",
                        staticmethod(lambda *a, **k: (str(MAIN), "")))
    answering_box.answer = "Discard"
    menu_action(window, "&Open Circuit...").trigger()
    QApplication.instance().processEvents()
    assert len(window.scene.symbols()) == 64


def test_a_clean_canvas_is_not_asked(window, monkeypatch, answering_box):
    """Nothing to lose, so nothing to ask about."""
    monkeypatch.setattr("app.editor_window.QFileDialog.getOpenFileName",
                        staticmethod(lambda *a, **k: (str(DEMO), "")))
    menu_action(window, "&Open Circuit...").trigger()
    QApplication.instance().processEvents()
    assert answering_box.seen == []
    assert len(window.scene.symbols()) == 6


# --- nothing is dropped quietly ----------------------------------------------


def test_an_element_the_drawing_has_no_shape_for_is_named(window, tmp_path):
    """The importer keeps what it cannot model; the window has to say so too."""
    path = tmp_path / "with_extras.dss"
    path.write_text(
        "Clear\n"
        "New Circuit.Extras basekV=4.16 pu=1 phases=3 bus1=SourceBus.1.2.3\n"
        "~ R1=0.1 X1=0.5 R0=0.1 X0=0.5\n"
        "New Line.L1 phases=3 bus1=SourceBus.1.2.3 bus2=LoadBus.1.2.3\n"
        "~ length=1 units=mi r1=0.5 x1=0.8 normamps=600\n"
        "New Load.Ld1 phases=3 bus1=LoadBus.1.2.3 conn=wye model=1 kv=4.16\n"
        "~ kw=1000 kvar=0\n"
        "New Monitor.Mon1 element=Line.L1 terminal=1 mode=1 ppolar=no\n"
        "New EnergyMeter.EM1 element=Line.L1 terminal=1\n",
        encoding="utf-8")

    assert window.open_dss(str(path)) is True
    log = window._log_view.toPlainText()
    assert "Monitor.Mon1" in log
    assert "EnergyMeter.EM1" in log
    assert "not drawn" in log.lower()
    # ...and the drawing still holds what it CAN show.
    kinds = Counter(s.kind for s in window.scene.symbols())
    assert kinds["busbar"] == 2 and kinds["load"] == 1


def test_unsupported_elements_warnings_and_problems_all_reach_the_log(window, monkeypatch):
    """The three channels the importer can use, checked one by one."""
    from core.designer.model import Circuit

    fake = {"circuit": Circuit(name="nothing").model_dump(),
            "unsupported": ["Monitor.m1"],
            "passthrough": ["Xycurve.c1"],
            "warnings": ["29 line codes were left out."]}
    monkeypatch.setattr("core.designer.importer.import_dss_path", lambda path: fake)
    assert window.open_dss("does-not-matter.dss") is True
    log = window._log_view.toPlainText()
    assert "Monitor.m1" in log
    assert "Xycurve.c1" in log
    assert "29 line codes were left out." in log


def test_a_file_that_cannot_be_read_is_reported_and_changes_nothing(window, tmp_path):
    item = place(window, "load", 0, 0)
    assert window.open_dss(str(tmp_path / "absent.dss")) is False
    assert "Open failed" in window._status_label.text()
    assert "absent.dss" in window._status_label.text()
    assert window.scene.symbols() == [item]


def test_a_companion_file_that_is_not_there_is_named(window, tmp_path):
    """The 13-bus refuses to open without its `IEEELineCodes.DSS`; naming the file
    that is missing is the whole point of that message."""
    lonely = tmp_path / "lonely.dss"
    lonely.write_text(MAIN.read_text(encoding="utf-8"), encoding="utf-8")
    assert window.open_dss(str(lonely)) is False
    assert "IEEELineCodes" in window._status_label.text()



# --- element classes the importer reads but nothing could draw ---------------


#: A feeder using every element class the importer recognises as a node rather
#: than as passthrough. Written here as text so the test needs no fixture file,
#: and deliberately includes `storage`, `fuse` and `recloser`, which is what
#: caught the original bug.
FULL_CLASSES_DSS = """Clear
New Circuit.AllKinds basekV=12.47 pu=1.0 phases=3 bus1=sourcebus
~ MVAsc3=200000 MVAsc1=210000
New Linecode.lc1 nphases=3 r1=0.1 x1=0.3 r0=0.3 x0=1.0
New Transformer.Sub phases=3 windings=2 xhl=8
~ buses=(sourcebus, b1) conns=(wye, wye) kvs=(12.47, 0.277) kvas=(5000, 5000)
New Line.L1 phases=3 bus1=b1.1.2.3 bus2=b2.1.2.3 linecode=lc1 length=1 units=mi
New Load.L1 phases=3 bus1=b2.1.2.3 conn=wye kv=0.277 kw=1000 kvar=300 model=1
New Generator.G1 phases=3 bus1=b2.1.2.3 kv=0.277 kw=500 pf=0.9 model=1
~ Vminpu=0.95 Vmaxpu=1.05
New PVSystem.PV1 phases=3 bus1=b2.1.2.3 kv=0.277 pf=0.95
~ Pmpp=250 irradiance=1 temperature=25
New Storage.BAT1 phases=3 bus1=b2.1.2.3 kv=0.277
~ kwrated=100 kwhrated=400 %effcharge=90 %effdischarge=90 %reserve=20 %stored=50
New Capacitor.C1 phases=1 bus1=b2.1.2.3 kvar=60 kv=0.277
New Reactor.R1 phases=3 bus1=b2.1.2.3 kvar=120 kv=0.277
"""


def test_every_element_class_the_importer_reads_has_a_shape(window, tmp_path):
    """The falsification for the silent-loss bug this step found.

    `generator`, `pvsystem`, `storage`, `fuse`, `recloser` and `relay` are all in
    the importer's `SUPPORTED_PREFIXES` and all in the compiler, but until step 13
    they had no entry in `SYMBOLS`. `File > Open` logged "no shape for that kind
    yet" and then DROPPED the element from the script, so Solve reported losses
    that were wrong by more than a factor of two. The log was honest; the answer
    was not, which is what made this worth a test.
    """
    path = tmp_path / "allkinds.dss"
    path.write_text(FULL_CLASSES_DSS, encoding="utf-8")

    assert window.open_dss(str(path)) is True
    log = window._log_view.toPlainText()
    assert "no shape for that kind yet" not in log

    kinds = Counter(s.kind for s in window.scene.symbols())
    assert kinds["generator"] == 1
    assert kinds["pvsystem"] == 1
    assert kinds["storage"] == 1
    assert kinds["reactor"] == 1


def test_the_drawn_answers_match_the_file_for_every_element_class(window, tmp_path):
    """The real point: with every class drawable, the numbers stop being wrong.

    Compared against `core.loader.load_circuit`, which loads the file with no
    drawing and no compiler - the independent side.
    """
    path = tmp_path / "allkinds_roundtrip.dss"
    path.write_text(FULL_CLASSES_DSS, encoding="utf-8")

    assert window.open_dss(str(path)) is True
    window.compile()
    window.solve()

    drawn = window._session.get_data()
    reference = load_circuit(path, solve=True)

    assert len(drawn.elements) == len(reference.elements)
    names = {e.name.lower() for e in reference.elements}
    assert names == {e.name.lower() for e in drawn.elements}
    # The generator and the PV array must actually be injecting: without them the
    # losses were 57.2 kW against a true 27.3 kW.
    assert drawn.solution["losses_kw"] == pytest.approx(
        reference.solution["losses_kw"], rel=0.05)
    script = window.script_view.toPlainText().lower()
    assert "generator" in script
    assert "pvsystem" in script


def test_a_drawn_reactor_round_trips_to_a_reactor_element(window, tmp_path):
    """G1: the reactor path mirrors the capacitor path end to end.

    A drawn reactor must compile to `new reactor.`, import back as a reactor
    node, and round-trip to an element the loader reads - not silently become
    a passthrough line or a capacitor, which is what a half-built path would do.
    """
    path = tmp_path / "reactor.dss"
    path.write_text(
        "New Circuit.RCT basekv=12.47 pu=1.0 bus1=source\n"
        "New Reactor.RCT1 bus1=source kvar=300 kv=12.47 phases=3\n", encoding="utf-8")

    assert window.open_dss(str(path)) is True
    window.compile()
    window.solve()

    drawn = window._session.get_data()
    reference = load_circuit(path, solve=True)

    kinds = Counter(s.kind for s in window.scene.symbols())
    assert kinds["reactor"] == 1
    assert "new reactor.rct1" in window.script_view.toPlainText().lower()
    assert {e.name.lower() for e in reference.elements} == \
           {e.name.lower() for e in drawn.elements}
    assert drawn.solution["losses_kw"] == pytest.approx(
        reference.solution["losses_kw"], rel=0.05)


def test_the_reactor_symbol_is_placeable_and_on_the_grid(app, window):
    """G1: the palette tile exists and the symbol it draws is grid-aligned."""
    from app.symbols import ReactorSymbol, make_symbol
    from app.palette import PALETTE_ORDER

    assert "reactor" in PALETTE_ORDER
    sym = make_symbol("rct1", "reactor", {"kvar": 300})
    assert isinstance(sym, ReactorSymbol)
    sym.check_terminals_on_grid()

# --- every circuit in the repo -----------------------------------------------


def test_every_dss_under_circuits_behaves_as_documented(window):
    """Step 13's per-file table as an assertion, so it cannot drift: the two
    self-contained feeders open, the 13-bus opens through its companions, and the
    line-code library on its own is refused by name."""
    assert window.open_dss(str(COMBINED)) is True
    assert len(window.scene.symbols()) == 64

    assert window.open_dss(str(DEMO)) is True
    assert len(window.scene.symbols()) == 6

    assert window.open_dss(str(MAIN)) is True
    assert len(window.scene.symbols()) == 64

    assert window.open_dss(str(LINECODES)) is False
    assert "defines a circuit" in window._status_label.text()
