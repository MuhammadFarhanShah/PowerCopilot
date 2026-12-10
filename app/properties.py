"""The properties dock - ROADMAP step 10.

Two things live here, and the second is the reason the file is shaped the way it is.

**A form.** `Field` records describe each editable value - label, kind, unit, the
options for a choice. They are data, not widgets, so the same list can build a Qt form
today and something else later.

**The list of fields is checked against the compiler, not trusted.** The failure this
step exists to prevent is a field the user can fill in that the compiler silently
ignores: the value looks saved, appears in the properties dock, and never reaches
OpenDSS. That is silent data loss, and it is invisible until a result is wrong.

So the schema below is data, and `tests/test_properties.py` asserts that **every key
in it is a key the compiler actually reads**, by reading `compiler.py` itself. Add a
field the compiler ignores and the suite goes red. That inverts the usual direction of
a test: rather than testing that the fields work, it tests that no field is a lie.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFormLayout,
    QLabel,
    QLineEdit,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

#: How wide a numeric field is. A double spin box defaults to a width that fits
#: absurd numbers, which pushes every other row off the dock.
SPIN_WIDTH = 110


@dataclass(frozen=True)
class Field:
    """One editable property.

    `kind` is "number", "int", "text" or "choice". `options` applies only to a
    choice. `unit` is shown as a suffix and is not part of the value.
    """

    key: str
    label: str
    kind: str = "number"
    unit: str = ""
    options: tuple[str, ...] = ()
    default: Any = None
    minimum: float | None = None
    maximum: float | None = None
    decimals: int = 4
    #: Show only when another field has one of these values. The designer uses the
    #: same idea; here it is what keeps a 4-terminal transformer from showing a
    #: field for a winding it does not have.
    show_if: tuple[str, tuple[Any, ...]] = ()

    def visible_for(self, params: dict) -> bool:
        if not self.show_if:
            return True
        for other, allowed in self.show_if:
            if params.get(other) not in allowed:
                return False
        return True


def _num(key, label, unit="", default=None, **kw) -> Field:
    return Field(key=key, label=label, kind="number", unit=unit, default=default, **kw)


def _choice(key, label, options, default=None, **kw) -> Field:
    return Field(key=key, label=label, kind="choice", options=tuple(options),
                 default=default, **kw)


#: Every editable field, per node type.
#:
#: One entry per kind the palette offers. Step 13 added the remaining seven kinds to
#: the palette, and this table was filled in for them at the same time: a tile that
#: can be dropped but cannot be edited is worse than no tile, because the user can
#: place it and then discover there is no way to change it.
#:
#: As with `load` above, every default here MUST match the compiler's, or the form
#: shows a number that never reaches OpenDSS. `tests/test_properties.py` checks each
#: field against the compiler, and the `closed` defaults must match the compiler's
#: own so an untouched breaker is not silently emitted open.
FIELDS: dict[str, tuple[Field, ...]] = {
    "vsource": (
        _num("basekv", "Base kV", "kV", 12.47, minimum=0.01),
        _num("pu", "Per unit", "", 1.0, minimum=0.01),
        _num("angle", "Angle", "deg", 0.0),
        Field(key="phases", label="Phases", kind="int", default=3, minimum=1, maximum=3),
        _num("mvasc3", "MVAsc3", "MVA", 2000.0, minimum=0.001),
        _num("mvasc1", "MVAsc1", "MVA", 2100.0, minimum=0.001),
        _num("r1", "Source r1", "ohm", None, minimum=0.0),
        _num("x1", "Source x1", "ohm", None, minimum=0.0),
        # NOTE: no "baseMVA" field. It looked like the natural partner to mvasc3 and
        # was in the first draft of this schema - and the compiler does not read it
        # (SOURCE_Z_KEYS is r1/x1/r0/x0), so it would have been a field the user could
        # fill in and OpenDSS would silently ignore. The test that checks every field
        # against the compiler found it on its first run.
        Field(key="name", label="Name", kind="text"),
    ),
    "busbar": (
        Field(key="name", label="Bus name", kind="text"),
    ),
    "load": (
        # The defaults here MUST match the compiler's, or the form shows a number
        # that never reaches OpenDSS: a fresh load read kw=500 in the dock while the
        # script said kw=100. The first draft had 500 and 0.88 here, and the only
        # reason it was caught is that the script panel shows the real output. Keep
        # these in step with `_num(p, "kw", 100.0)` and `_num(p, "pf", 0.95)`.
        _num("kw", "kW", "kW", 100.0, minimum=0.0),
        _num("kvar", "kvar", "kvar", 0.0),
        _num("kv", "kV", "kV", 12.47, minimum=0.01),
        Field(key="phases", label="Phases", kind="int", default=3, minimum=1, maximum=3),
        _num("pf", "Power factor", "", 0.95, minimum=0.0, maximum=1.0, decimals=3),
        _num("model", "Model code", "", 1, minimum=1, maximum=8, decimals=0),
        _num("vminpu", "Vminpu", "pu", 0.85, minimum=0.0, decimals=3),
        Field(key="loadshape", label="Load shape", kind="text"),
    ),
    "transformer": (
        Field(key="windings", label="Windings", kind="int", default=2, minimum=2, maximum=3),
        _num("kv", "kV", "kV", 12.47, minimum=0.01),
        _num("kva", "kVA", "kVA", 5000.0, minimum=0.001),
        _num("xhl", "XHL", "%", 6.0, minimum=0.0, decimals=3),
        _num("xht", "XHT", "%", 35.0, minimum=0.0, decimals=3,
             show_if=(("windings", (3,)),)),
        _num("xlt", "XLT", "%", 30.0, minimum=0.0, decimals=3,
             show_if=(("windings", (3,)),)),
        _num("normamps", "NormAmps", "A", None, minimum=0.0),
        _num("maxtapchange", "Max tap change", "", 10, minimum=0, decimals=2),
        Field(key="phases", label="Phases", kind="int", default=3, minimum=1, maximum=3),
        Field(key="name", label="Name", kind="text"),
    ),
    "capacitor": (
        _num("kv", "kV", "kV", 12.47, minimum=0.01),
        _num("kvar", "Total kvar", "kvar", 600.0, minimum=0.0),
        _num("numsteps", "Steps", "", 1, minimum=1, decimals=0),
        _num("normamps", "NormAmps", "A", None, minimum=0.0),
        Field(key="phases", label="Phases", kind="int", default=1, minimum=1, maximum=3),
        Field(key="name", label="Name", kind="text"),
    ),
    "reactor": (
        # Mirrors the capacitor: a shunt element with the same editable surface,
        # so the two look the same in the dock. `NumSteps` is omitted because
        # OpenDSS's Reactor class has no steps - it is one fixed bank.
        _num("kv", "kV", "kV", 12.47, minimum=0.01),
        _num("kvar", "Total kvar", "kvar", 600.0, minimum=0.0),
        _num("normamps", "NormAmps", "A", None, minimum=0.0),
        Field(key="phases", label="Phases", kind="int", default=3, minimum=1, maximum=3),
        Field(key="name", label="Name", kind="text"),
    ),
    "regulator": (
        _num("kv", "kV", "kV", 12.47, minimum=0.01),
        _num("kva", "kVA", "kVA", 5000.0, minimum=0.001),
        _num("xhl", "XHL", "%", 6.0, minimum=0.0, decimals=3),
        _num("maxtapchange", "Max tap change", "", 10, minimum=0, decimals=2),
        _num("vreg", "Target V", "pu", 1.02, minimum=0.0, maximum=2.0, decimals=3),
        _num("band", "Bandwidth", "pu", 0.02, minimum=0.0, decimals=3),
        _num("ptratio", "PT ratio", "", 100.0, minimum=0.001),
        _num("ctprim", "CT primary", "A", 300.0, minimum=0.001),
        _num("normamps", "NormAmps", "A", None, minimum=0.0),
        Field(key="phases", label="Phases", kind="int", default=1, minimum=1, maximum=3),
        Field(key="name", label="Name", kind="text"),
    ),
    # --- the seven kinds step 13 added to the palette -------------------------
    "breaker": (
        # `closed` defaults True because that is what the compiler reads
        # (`if not p.get("closed", True)`), so a breaker dropped and never edited
        # is emitted closed. An open switch is the exception, not the default.
        Field(key="closed", label="Closed", kind="bool", default=True),
        _num("normamps", "NormAmps", "A", 600.0, minimum=0.0),
        Field(key="phases", label="Phases", kind="int", default=3, minimum=1, maximum=3),
        Field(key="name", label="Name", kind="text"),
    ),
    "fuse": (
        Field(key="closed", label="Closed", kind="bool", default=True),
        _num("ratedcurrent", "Rated current", "A", 65.0, minimum=0.0),
        # Only the curves the compiler will accept; `curve_ref` falls back to
        # tlink for anything else, so offering more would be offering a choice
        # that silently does not apply.
        _choice("fusecurve", "Curve", ("tlink", "klink"), "tlink"),
        _num("delay", "Delay", "s", 0.0, minimum=0.0),
        Field(key="phases", label="Phases", kind="int", default=3, minimum=1, maximum=3),
        Field(key="name", label="Name", kind="text"),
    ),
    "recloser": (
        Field(key="closed", label="Closed", kind="bool", default=True),
        _num("phasetrip", "Phase trip", "A", 100.0, minimum=0.0),
        _num("groundtrip", "Ground trip", "A", 50.0, minimum=0.0),
        _choice("phasefast", "Fast curve", ("a", "d", "tlink", "klink"), "a"),
        _choice("phasedelayed", "Delayed curve", ("a", "d", "tlink", "klink"), "d"),
        _choice("groundfast", "Ground fast", ("none", "a", "d", "tlink", "klink"), "none"),
        _num("numfast", "Fast shots", "", 1, minimum=0, decimals=0),
        _num("shots", "Total shots", "", 4, minimum=0, decimals=0),
        _num("delay", "Delay", "s", 0.0, minimum=0.0),
        Field(key="phases", label="Phases", kind="int", default=3, minimum=1, maximum=3),
        Field(key="name", label="Name", kind="text"),
    ),
    "relay": (
        Field(key="closed", label="Closed", kind="bool", default=True),
        _num("phasetrip", "Phase trip", "A", 200.0, minimum=0.0),
        _num("groundtrip", "Ground trip", "A", 50.0, minimum=0.0),
        _choice("phasecurve", "Phase curve",
                ("mod_inv", "very_inv", "ext_inv", "definite"), "very_inv"),
        _choice("groundcurve", "Ground curve",
                ("mod_inv", "very_inv", "ext_inv", "definite"), "very_inv"),
        _num("delay", "Delay", "s", 0.0, minimum=0.0),
        Field(key="phases", label="Phases", kind="int", default=3, minimum=1, maximum=3),
        Field(key="name", label="Name", kind="text"),
    ),
    "generator": (
        _num("kv", "kV", "kV", 12.47, minimum=0.01),
        _num("kw", "kW", "kW", 1000.0, minimum=0.0),
        _num("pf", "Power factor", "", 1.0, minimum=0.0, maximum=1.0, decimals=3),
        _num("model", "Model code", "", 1, minimum=1, maximum=8, decimals=0),
        _choice("conn", "Connection", ("wye", "delta"), "wye"),
        _num("vpu", "Vpu", "pu", 1.02, minimum=0.0, decimals=3),
        Field(key="phases", label="Phases", kind="int", default=3, minimum=1, maximum=3),
        Field(key="name", label="Name", kind="text"),
    ),
    "pvsystem": (
        _num("kv", "kV", "kV", 12.47, minimum=0.01),
        _num("kva", "kVA rating", "kVA", 500.0, minimum=0.001),
        _num("pmpp", "Pmpp", "kW", 500.0, minimum=0.0),
        _num("pf", "Power factor", "", 1.0, minimum=0.0, maximum=1.0, decimals=3),
        _num("irradiance", "Irradiance", "pu", 1.0, minimum=0.0, decimals=3),
        _choice("conn", "Connection", ("wye", "delta"), "wye"),
        Field(key="loadshape", label="Load shape", kind="text"),
        Field(key="phases", label="Phases", kind="int", default=3, minimum=1, maximum=3),
        Field(key="name", label="Name", kind="text"),
    ),
    "storage": (
        _num("kv", "kV", "kV", 12.47, minimum=0.01),
        _num("kwrated", "kW rated", "kW", 250.0, minimum=0.001),
        _num("kwhrated", "kWh rated", "kWh", 1000.0, minimum=0.001),
        _num("effcharge", "Charge efficiency", "%", 95.0, minimum=0.0, maximum=100.0),
        _num("effdischarge", "Discharge efficiency", "%", 95.0, minimum=0.0, maximum=100.0),
        _num("reserve", "Reserve", "%", 20.0, minimum=0.0, maximum=100.0),
        _num("soc", "State of charge", "%", 50.0, minimum=0.0, maximum=100.0),
        _choice("dispatch", "Dispatch", ("follow", "default"), "follow"),
        _choice("conn", "Connection", ("wye", "delta"), "wye"),
        Field(key="loadshape", label="Load shape", kind="text"),
        Field(key="phases", label="Phases", kind="int", default=3, minimum=1, maximum=3),
        Field(key="name", label="Name", kind="text"),
    ),
}


def fields_for(kind: str) -> tuple[Field, ...]:
    """The editable fields for a node type. Empty for a type with no form yet."""
    return FIELDS.get(kind, ())


def widget_for(spec: Field) -> QWidget:
    """Build the editor widget for one field."""
    if spec.kind == "choice":
        widget = QComboBox()
        widget.addItems(list(spec.options))
        return widget
    if spec.kind == "bool":
        # A checkbox, not a number. `closed` is the one field in the whole form set
        # that is genuinely a state rather than a quantity, and a 0/1 spin box for
        # "is this switch shut" would be asking the user to know a convention.
        widget = QCheckBox()
        return widget
    if spec.kind == "int":
        widget = QSpinBox()
        widget.setRange(int(spec.minimum if spec.minimum is not None else -1_000_000),
                        int(spec.maximum if spec.maximum is not None else 1_000_000))
        widget.setFixedWidth(SPIN_WIDTH)
        return widget
    if spec.kind == "text":
        widget = QLineEdit()
        return widget
    widget = QDoubleSpinBox()
    widget.setDecimals(spec.decimals)
    # A wide default range, because a kV field that refuses 0.5 is a bug report.
    widget.setRange(spec.minimum if spec.minimum is not None else -1e12,
                    spec.maximum if spec.maximum is not None else 1e12)
    widget.setFixedWidth(SPIN_WIDTH)
    return widget


def edit_signal(widget: QWidget):
    """The signal that means "the user is done changing this field".

    There is no one signal that covers every widget, and reaching for the wrong
    one is a crash rather than a no-op. `editingFinished` belongs to `QLineEdit`
    and the spin boxes only: it fires when the user LEAVES a field they were
    typing in. A `QCheckBox` is toggled, not typed in, and a `QComboBox` is
    picked from, not typed in, so neither HAS that signal - connecting it raised
    `AttributeError: 'QCheckBox' object has no attribute 'editingFinished'` the
    moment a breaker, fuse, recloser, relay, generator, PV system or storage was
    selected. All three signals mean the same thing to `_on_edited`: a committed
    edit.

    A choice per WIDGET rather than a `kind` string, because the widget is what
    knows which signal it has, and `widget_for` is the only thing that decides.
    """
    if isinstance(widget, QCheckBox):
        return widget.toggled
    if isinstance(widget, QComboBox):
        return widget.currentIndexChanged
    return widget.editingFinished


def read_widget(spec: Field, widget: QWidget):
    """The value currently in a field's widget, or None if it is blank.

    A blank numeric box reads as None rather than 0, because "not set" and "set to
    zero" are different instructions to the compiler and conflating them is exactly
    the silent-data-loss failure this file is about.
    """
    if isinstance(widget, QCheckBox):
        return widget.isChecked()
    if isinstance(widget, QComboBox):
        return widget.currentText()
    if isinstance(widget, QLineEdit):
        text = widget.text().strip()
        return text or None
    if isinstance(widget, QSpinBox):
        return widget.value()
    if isinstance(widget, QDoubleSpinBox):
        # A spin box sitting exactly on its minimum with nothing typed means "unset".
        if spec.minimum is not None and widget.value() <= spec.minimum:
            return None
        return widget.value()
    return None


def write_widget(spec: Field, widget: QWidget, value) -> None:
    """Put a value into a field's widget, without emitting a change."""
    blocked = widget.blockSignals(True)
    try:
        if isinstance(widget, QComboBox):
            index = widget.findText(str(value))
            widget.setCurrentIndex(index if index >= 0 else 0)
        elif isinstance(widget, QLineEdit):
            widget.setText("" if value is None else str(value))
        elif isinstance(widget, QSpinBox):
            if isinstance(value, (list, tuple)):
                widget.setValue(len(value))
            elif value is not None:
                try:
                    widget.setValue(int(value))
                except (ValueError, TypeError):
                    widget.setValue(widget.minimum())
            else:
                widget.setValue(widget.minimum())
        elif isinstance(widget, QDoubleSpinBox):
            if value is None:
                widget.setValue(widget.minimum())
            else:
                widget.setValue(float(value))
        elif isinstance(widget, QCheckBox):
            widget.setChecked(bool(value))
    finally:
        widget.blockSignals(blocked)


class PropertiesPanel(QWidget):
    """A form for the selected symbol.

    Emits `changed(key, value)` for each edit. The window is what puts that on the
    undo stack - a property edit is a gesture like any other, and a form that pushed
    its own commands would have to invent a lifetime for the stack.
    """

    changed = Signal(str, object)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._form_host = QWidget(self)
        self._form = QFormLayout(self._form_host)
        self._form.setContentsMargins(8, 8, 8, 8)
        self._form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft)
        self._widgets: dict[str, QWidget] = {}
        self._specs: dict[str, Field] = {}
        self._symbol = None
        self._loading = False

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(self._form_host)

        self.setLayout(outer)

    def show_symbol(self, symbol) -> None:
        """Show one symbol's fields, or clear the form for a multi-selection."""
        self._symbol = symbol
        self._clear()
        if symbol is None:
            return
        specs = fields_for(symbol.kind)
        if not specs:
            label = QLabel(f"No editable fields for a {symbol.kind} yet.")
            label.setWordWrap(True)
            label.setStyleSheet("color: #5A6672;")
            self._form.addRow(label)
            return
        self._loading = True
        try:
            for spec in specs:
                if not spec.visible_for(symbol.params):
                    continue
                widget = widget_for(spec)
                write_widget(spec, widget, symbol.params.get(spec.key, spec.default))
                # `edit_signal`, not `widget.editingFinished`: see its docstring.
                # The leading `_value=None` swallows the argument a toggled or
                # currentIndexChanged signal carries, so `_on_edited` always gets
                # the same two arguments it did before.
                edit_signal(widget).connect(
                    lambda _value=None, s=spec, w=widget: self._on_edited(s, w))
                self._specs[spec.key] = spec
                self._widgets[spec.key] = widget
                label = f"{spec.label} ({spec.unit})" if spec.unit else spec.label
                self._form.addRow(label, widget)
        finally:
            self._loading = False

    def _clear(self) -> None:
        while self._form.count():
            item = self._form.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
        self._widgets.clear()
        self._specs.clear()

    def _on_edited(self, spec: Field, widget: QWidget) -> None:
        if self._loading or self._symbol is None:
            return
        self.changed.emit(spec.key, read_widget(spec, widget))

    def field_keys(self) -> tuple[str, ...]:
        return tuple(self._widgets)


class PropertiesDialog(QDialog):
    """A floating window holding a `PropertiesPanel` for one element.

    The owner's U4 change: properties are no longer a permanent side panel. They
    open when an element is double-clicked, as its own window, so the canvas gets
    the width back.

    **This class builds no form of its own.** It hosts the very same
    `PropertiesPanel` the side dock used to hold - the window owns that instance
    and moves it in and out here - so there is exactly one implementation of the
    field list, exactly one set of widgets, and the compiler-versus-schema test
    still covers the form that is actually shown. A second form written here
    would be a second thing to drift.

    Non-modal on purpose: `show()`, never `exec()`. A modal dialog blocks the
    canvas until it is dismissed, so you could not click another element while
    reading the first one's values, and every automated test that opened it would
    block forever - the exact trap `main.py`'s crash handler fell into offscreen.
    """

    def __init__(self, panel: PropertiesPanel,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Properties")
        self.setModal(False)
        self._panel = panel
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        # `addWidget` RE-PARENTS the panel, so the panel follows the dialog and a
        # second `show_for` cannot put one widget in two windows at once.
        layout.addWidget(panel)

    def show_for(self, symbol) -> None:
        """Fill the form for `symbol`, title the window after it, then show it.

        The panel is filled HERE, not left to the selection signal. It used to
        rely on the caller doing `symbol.setSelected(True)` afterwards and the
        scene's `selectionChanged` reaching `show_symbol` - and that fires
        nothing when the element is ALREADY selected, which is the normal case
        for a second double-click and for any element the user clicked first.
        The window then opened with a correct title and an empty body: the title
        said "Properties - vsource n_vsource_3" above a blank form, which reads
        as a broken dialog rather than as an empty one.

        Setting the form here makes the window's contents depend on the element
        it was opened for and on nothing else. `show_symbol` is idempotent, so
        the selection handler calling it as well is harmless.
        """
        self._panel.show_symbol(symbol)
        self.setWindowTitle(f"Properties - {symbol.kind} {symbol.node_id}")
        self.show()
        self.raise_()
        self.activateWindow()