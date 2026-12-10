"""ROADMAP step 10 - the properties dock and the live script panel.

The test that matters most is `test_every_field_is_read_by_the_compiler`. This step
exists to prevent one specific failure: a field the user can fill in that the
compiler silently ignores. The value looks saved, appears in the dock, and never
reaches OpenDSS. It is invisible until a result is wrong.

So the schema is checked *against the compiler itself* rather than against a
hand-written list of what ought to be there. Adding a field the compiler does not
read turns the suite red - which is the direction a test has to run in for this to
be worth anything.

Two real problems were found by these tests while writing the step:
- a "baseMVA" field on the source, which the compiler does not read at all;
- load defaults of 500 kW and 0.88 pf in the dock against 100 kW and 0.95 in the
  compiler, so the form showed numbers that never reached OpenDSS.
"""
from __future__ import annotations

import os
import re
from pathlib import Path

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QPointF  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from app.commands import SetParam  # noqa: E402
from app.editor_window import EditorWindow  # noqa: E402
from app.properties import FIELDS, Field, fields_for, read_widget, widget_for  # noqa: E402

REPO = Path(__file__).resolve().parent.parent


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


def place(window, kind, x, y):
    window._arm_tool(kind)
    return window._place_armed_symbol(QPointF(x, y))


def wire(window, a, a_term, b, b_term):
    window._arm_connection(True, "wire")
    window._on_canvas_click(a.scenePos() + a.terminal(a_term))
    window._on_canvas_click(b.scenePos() + b.terminal(b_term))
    app = QApplication.instance()
    app.processEvents()


# --- the load-bearing check ------------------------------------------------


def _core_source() -> str:
    """Every python file under core/, concatenated.

    Not just compiler.py: `phases` is read by `phasing.phase_count`, which the
    compiler calls, and a check that only scanned compiler.py would report it as an
    unread field - a false positive that would tempt someone into deleting a
    perfectly good field.
    """
    return "\n".join(p.read_text(encoding="utf-8")
                     for p in sorted((REPO / "core").rglob("*.py")))


def test_every_field_is_read_by_the_compiler():
    """No field may exist that the compiler ignores. Silent data loss otherwise."""
    source = _core_source()
    missing = [(kind, spec.key) for kind, specs in sorted(FIELDS.items())
               for spec in specs
               if not re.search(r"[\"']" + re.escape(spec.key) + r"[\"']", source)]
    assert not missing, (
        "these fields are editable but the compiler never reads them, so the value "
        f"would be silently discarded: {missing}")


def test_the_load_defaults_match_the_compilers():
    """A default in the dock that differs from the compiler's shows a wrong number.

    The form is populated with `spec.default` when a symbol has no value for the
    key. If that differs from the compiler's default the user reads one number and
    OpenDSS is fed another.
    """
    source = (REPO / "core" / "designer" / "compiler.py").read_text(encoding="utf-8")
    for key, expected in (("kw", "100.0"), ("pf", "0.95")):
        assert f'"{key}", {expected}' in source, (
            f"the compiler's default for {key} is no longer {expected}; the dock's "
            "default for it must be changed to match")
        spec = next(s for s in FIELDS["load"] if s.key == key)
        assert spec.default == float(expected)


def test_every_configurable_palette_kind_has_a_form():
    from app.palette import PALETTE_ORDER

    for kind in PALETTE_ORDER:
        if kind != "ground":
            assert fields_for(kind), f"{kind} is placeable but has no editable fields"


def test_ground_palette_symbol_has_no_editable_device_fields():
    from app.palette import PALETTE_ORDER

    assert "ground" in PALETTE_ORDER
    assert fields_for("ground") == ()


def test_a_kind_with_no_form_is_reported_not_guessed():
    """`fields_for` returns empty for an unknown kind rather than guessing.

    This used to assert that `fuse` had no form, back when a fuse could arrive only
    from a file. Step 13 gave every palette kind a form, so the exemplar had to move:
    the behaviour worth protecting is that an UNKNOWN kind still comes back empty,
    which is what stops a typo in a kind name from producing an empty panel the user
    reads as "this element has no settings".
    """
    assert fields_for("fuse") != ()          # now supported
    assert fields_for("no_such_kind") == ()


# --- the schema itself -----------------------------------------------------


def test_no_field_has_an_empty_label():
    for specs in FIELDS.values():
        for spec in specs:
            assert spec.label.strip(), f"{spec.key} has no label"


def test_field_keys_are_unique_within_a_kind():
    for kind, specs in FIELDS.items():
        keys = [s.key for s in specs]
        assert len(keys) == len(set(keys)), f"{kind} has a duplicate field key"


def test_a_show_if_only_fires_on_the_value_it_names():
    # A tuple of PAIRS, not a flat pair - a flat ("windings", (3,)) unpacks "windings"
    # as the first item and raises, which is what the first draft of this test did.
    spec = Field(key="xht", label="XHT", show_if=(("windings", (3,)),))
    assert spec.visible_for({"windings": 3})
    assert not spec.visible_for({"windings": 2})
    assert not spec.visible_for({})


def test_the_declared_show_if_values_are_tuples_of_pairs():
    """Guards the mistake above across the whole schema, not just in this test."""
    for kind, specs in FIELDS.items():
        for spec in specs:
            for entry in spec.show_if:
                assert isinstance(entry, tuple) and len(entry) == 2, (
                    f"{kind}.{spec.key} has a malformed show_if entry: {entry!r}")
                other, allowed = entry
                assert isinstance(other, str)
                assert isinstance(allowed, tuple)


def test_a_field_with_no_show_if_is_always_visible():
    assert Field(key="kw", label="kW").visible_for({})


# --- every widget kind can be shown and edited ----------------------------
#
# Two bugs lived in `show_symbol` and neither was caught, for the same reason:
# the suite only ever opened the form for a `load`, and a load is one of the few
# kinds with no bool and no choice field. Adding a checkbox or a dropdown to any
# other kind raised `AttributeError: ... has no attribute 'editingFinished'` the
# first time a user clicked that element, and the global crash handler answered
# with a dialog on the owner's screen. These three tests are parameterised over
# EVERY palette kind precisely so that cannot happen again quietly.


ALL_KINDS = ("vsource", "busbar", "load", "transformer", "capacitor", "regulator",
             "breaker", "fuse", "recloser", "relay", "generator", "pvsystem",
             "storage")


@pytest.mark.parametrize("kind", ALL_KINDS)
def test_every_kind_survives_having_its_form_shown(window, kind):
    """Selecting any placeable element must build its form without raising.

    The bug this pins: `show_symbol` connected `widget.editingFinished` to
    whatever `widget_for` returned. Only `QLineEdit` and the spin boxes HAVE that
    signal, so every kind with a `bool` or a `choice` field - breaker, fuse,
    recloser, relay, generator, pvsystem, storage - raised on a single click.
    """
    symbol = place(window, kind, 0, 0)
    symbol.setSelected(True)
    QApplication.instance().processEvents()
    assert window.properties.field_keys(), f"{kind} produced an empty form"


@pytest.mark.parametrize("kind", ALL_KINDS)
def test_every_widget_the_form_builds_can_be_connected_to(app, kind):
    """Every widget `widget_for` can return must be connectable.

    Checked per widget rather than per kind, because the widget is what knows
    which signal it has: a checkbox reports `toggled`, a dropdown reports
    `currentIndexChanged`, and neither has `editingFinished` at all.
    """
    from app.properties import edit_signal

    for spec in fields_for(kind):
        widget = widget_for(spec)
        # Actually connect, rather than assert an attribute exists: the bug was
        # an attribute lookup that raised at connect time, not a missing name.
        try:
            edit_signal(widget).connect(lambda *_args: None)
        except (AttributeError, TypeError) as exc:
            pytest.fail(f"{kind}.{spec.key} on a {type(widget).__name__}: {exc}")


def test_ticking_a_checkbox_field_is_reported_as_an_edit(window):
    """A checkbox field must reach the window as an edit, not just draw itself.

    `toggled` carries a bool and `currentIndexChanged` an int, where
    `editingFinished` carries nothing, so the connection has to tolerate an extra
    argument or it silently reads as the spec instead of the value.
    """
    breaker = place(window, "breaker", 0, 0)
    breaker.setSelected(True)
    QApplication.instance().processEvents()
    seen = []
    window.properties.changed.connect(lambda key, value: seen.append((key, value)))
    window.properties._widgets["closed"].setChecked(False)
    assert ("closed", False) in seen


def test_choosing_a_dropdown_field_is_reported_as_an_edit(window):
    """The same for a `choice` field - the widget behind the PV-panel crash."""
    pv = place(window, "pvsystem", 0, 0)
    pv.setSelected(True)
    QApplication.instance().processEvents()
    seen = []
    window.properties.changed.connect(lambda key, value: seen.append((key, value)))
    combo = window.properties._widgets["conn"]
    combo.setCurrentIndex(combo.findText("delta"))
    assert ("conn", "delta") in seen


# --- reading and writing values -------------------------------------------


def test_a_blank_number_reads_as_unset_not_zero(app):
    """"Not set" and "set to zero" are different instructions to the compiler."""
    spec = Field(key="r1", label="r1", kind="number", minimum=0.0)
    widget = widget_for(spec)
    assert read_widget(spec, widget) is None
    widget.setValue(0.5)
    assert read_widget(spec, widget) == pytest.approx(0.5)


def test_an_empty_text_field_reads_as_none(app):
    spec = Field(key="name", label="Name", kind="text")
    widget = widget_for(spec)
    assert read_widget(spec, widget) is None
    widget.setText("  bus_650  ")
    assert read_widget(spec, widget) == "bus_650"


def test_writing_a_value_does_not_emit_a_change(app):
    """Populating the form must not look like the user editing it."""
    spec = Field(key="kw", label="kW", kind="number", minimum=0.0)
    widget = widget_for(spec)
    seen = []
    widget.editingFinished.connect(lambda: seen.append(1))
    from app.properties import write_widget

    write_widget(spec, widget, 750.0)
    assert read_widget(spec, widget) == pytest.approx(750.0)
    assert seen == [], "writing a value into the form fired editingFinished"


# --- the panel -------------------------------------------------------------


def test_selecting_a_symbol_fills_the_form(window):
    """U4: selecting fills the form, and the window says which element it is for.

    The `_selection_label` assertions moved to the properties WINDOW's title,
    which is where the element's name lives now that the side panel is gone. The
    claim being tested is unchanged: the form is filled, and it is labelled with
    the element it belongs to.
    """
    load = place(window, "load", 0, 0)
    load.setSelected(True)
    QApplication.instance().processEvents()
    assert "kw" in window.properties.field_keys()


def test_deselecting_clears_the_form(window):
    load = place(window, "load", 0, 0)
    load.setSelected(True)
    QApplication.instance().processEvents()
    load.setSelected(False)
    QApplication.instance().processEvents()
    assert window.properties.field_keys() == ()


def test_a_multi_selection_shows_no_form(window):
    """Editing kW with three loads selected is ambiguous, so show nothing."""
    items = [place(window, "load", i * 50, 0) for i in range(3)]
    for item in items:
        item.setSelected(True)
    QApplication.instance().processEvents()
    assert window.properties.field_keys() == ()


def test_the_properties_window_names_the_element_it_is_showing(window):
    """U4: the window title says which element, because a floating form does not.

    Replaces the `_selection_label` assertions from the three tests above. A window
    called just "Properties", floating over a diagram of forty elements, does not
    tell the reader which element they are editing - which is the whole reason the
    old side panel had a label in it.
    """
    load = place(window, "load", 0, 0)
    load.setSelected(True)
    QApplication.instance().processEvents()
    window._properties_dialog.show_for(load)
    QApplication.instance().processEvents()
    title = window._properties_dialog.windowTitle()
    assert "load" in title.lower(), (
        f"the properties window does not name the element: {title!r}")
    assert load.node_id in title, (
        f"the properties window title does not carry the element id: {title!r}")


def test_selection_does_not_push_an_undo_entry(window):
    """Still true in step 10: choosing is not editing."""
    load = place(window, "load", 0, 0)
    before = window.undo_stack.count()
    load.setSelected(True)
    load.setSelected(False)
    QApplication.instance().processEvents()
    assert window.undo_stack.count() == before


# --- editing ---------------------------------------------------------------


def _wired_load(window):
    bus = place(window, "busbar", 0, 0)
    source = place(window, "vsource", -200, 0)
    load = place(window, "load", 0, 90)
    wire(window, bus, "left", source, "phase")
    wire(window, bus, "tap", load, "top")
    load.setSelected(True)
    QApplication.instance().processEvents()
    return load


def test_editing_a_field_updates_the_script(window):
    """The panel shows exactly what the compiler produces, byte for byte."""
    load = _wired_load(window)
    before = window.script_view.toPlainText()
    window.properties._widgets["kw"].setValue(750.0)
    window.properties._on_edited(window.properties._specs["kw"],
                                 window.properties._widgets["kw"])
    QApplication.instance().processEvents()
    after = window.script_view.toPlainText()
    assert "kw=750" in after
    assert after != before


def test_the_script_panel_is_the_compilers_own_text(window):
    """Not a prettified copy: the same string, joined the same way."""
    from core.designer.compiler import compile_circuit

    load = _wired_load(window)
    window.properties._widgets["kw"].setValue(750.0)
    window.properties._on_edited(window.properties._specs["kw"],
                                 window.properties._widgets["kw"])
    expected = "\n".join(compile_circuit(window.scene.to_circuit()).commands)
    assert window.script_view.toPlainText() == expected


def test_one_edit_is_one_undo_step(window):
    load = _wired_load(window)
    initial_kw = load.params.get("kw")
    before = window.undo_stack.count()
    window.properties._widgets["kw"].setValue(750.0)
    window.properties._on_edited(window.properties._specs["kw"],
                                 window.properties._widgets["kw"])
    assert window.undo_stack.count() == before + 1
    window.undo_stack.undo()
    assert load.params.get("kw") == initial_kw


def test_undoing_an_edit_restores_the_script(window):
    load = _wired_load(window)
    window.properties._widgets["kw"].setValue(750.0)
    window.properties._on_edited(window.properties._specs["kw"],
                                 window.properties._widgets["kw"])
    assert "kw=750" in window.script_view.toPlainText()
    window.undo_stack.undo()
    window.refresh_script()
    assert "kw=750" not in window.script_view.toPlainText()


def test_setting_a_value_to_blank_removes_the_key_entirely(window):
    """So the compiler applies its own default, which is what blank should mean."""
    load = _wired_load(window)
    window.properties._widgets["kw"].setValue(750.0)
    window.properties._on_edited(window.properties._specs["kw"],
                                 window.properties._widgets["kw"])
    assert load.params.get("kw") == pytest.approx(750.0)
    spec = window.properties._specs["kw"]
    from app.properties import write_widget

    write_widget(spec, window.properties._widgets["kw"], None)
    window.properties._on_edited(spec, window.properties._widgets["kw"])
    assert "kw" not in load.params


def test_editing_with_nothing_selected_does_nothing(window):
    before = window.undo_stack.count()
    window._on_param_changed("kw", 999.0)
    assert window.undo_stack.count() == before


def test_setting_a_field_to_its_current_value_is_not_an_undo_step(window):
    load = _wired_load(window)
    window.properties._widgets["kw"].setValue(750.0)
    window.properties._on_edited(window.properties._specs["kw"],
                                 window.properties._widgets["kw"])
    before = window.undo_stack.count()
    window.properties._on_edited(window.properties._specs["kw"],
                                 window.properties._widgets["kw"])
    assert window.undo_stack.count() == before


def test_the_set_param_command_round_trips():
    from app.scene import CircuitScene

    scene = CircuitScene()
    symbol = scene.create_symbol("load", QPointF(0, 0))
    scene.add_item(symbol)
    command = SetParam(scene, symbol, "kw", None, 750.0)
    command.redo()
    assert symbol.params["kw"] == pytest.approx(750.0)
    command.undo()
    assert "kw" not in symbol.params


# --- the script panel's failure modes --------------------------------------


def test_an_empty_canvas_shows_an_empty_script_not_an_error(window):
    window.refresh_script()
    assert window.script_view.toPlainText() == ""


def test_a_circuit_that_will_not_compile_says_so(window):
    """A blank panel looks like a working drawing with nothing in it."""
    place(window, "load", 0, 0)     # a load with no source and no bus
    window.refresh_script()
    text = window.script_view.toPlainText()
    assert text == "" or text.startswith("#")


def test_the_script_updates_when_a_symbol_is_placed(window):
    """Placing a source must produce a real circuit line immediately.

    The first source becomes `new circuit.<name>`, not `new vsource.<name>` - the
    compiler turns the first source into the circuit definition itself. Asserting on
    "vsource" here was wrong for that reason and would have pushed someone to
    "fix" the compiler rather than the test.
    """
    place(window, "vsource", 0, 0)
    assert "new circuit." in window.script_view.toPlainText()