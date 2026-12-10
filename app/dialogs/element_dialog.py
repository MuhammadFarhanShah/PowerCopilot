"""The dialog engine behind the ETAP-style element editor - Piece 5.

One `ElementDialog` builds a modal, tabbed form for one element kind straight
from `core/designer/field_defs.py`: tabs in `TABS` order, a group box per
`group`, one row per `FieldDef`. The widgets are the SAME widgets the old
properties panel uses (`app.properties.widget_for` and friends), so there is
still exactly one implementation of "spin box for a number".

Three contracts the rest of the track relies on:

- **Cancel really discards.** Every edit lands on a deep copy of
  `symbol.params` (`set_path` copies). The canvas is only touched through the
  `applied` signal, which fires in `accept()` - a rejected dialog leaves the
  symbol byte-identical.
- **OK is one gesture.** `applied` carries `{root_key: (before, after)}` at
  top-level params-key granularity (an edit of `windings.0.kv` is one
  `windings` entry, whole list before/after), so the owner can push them
  under one `beginMacro`/`endMacro`: one undo step per confirmation.
- **Derived values are shown, never stored.** A `FieldDef` with no `path` is
  display-only; a subclass supplies it through `display_value` (return
  `_UNSET` to fall back to params/default) and reacts to edits through
  `after_edit`. That is how `%Z` / `X/R` / FLA / bus names stay in step with
  the stored fields without ever entering `symbol.params`.
"""
from __future__ import annotations

import copy
from typing import Any

from PySide6.QtCore import Signal
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QTabWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from core.designer.field_defs import (
    FIELD_DEFS,
    TABS,
    FieldDef,
    effective_value,
    set_path,
)
from core.designer.normalize import sanitize_extra
from core.designer.summary import class_name, summary_text
from app.properties import Field, edit_signal, read_widget, widget_for, write_widget

from app import colors

#: Returned by the `display_value` hook to mean "no opinion - use the stored
#: value or the field's default".
_UNSET = object()


def dialog_stylesheet() -> str:
    """One light stylesheet for the whole element-dialog chain.

    Applied to `ElementDialog` (so every subclass inherits it; no per-class
    styling anywhere else). Covers the dialog chrome plus every widget the
    engine paints in the tabs. For readability in a dark OS scheme the text is
    always drawn light on a light surface: QDialog, QTabWidget/QTabBar
    (selected, unselected, hover), QGroupBox title, QLabel, QLineEdit,
    QAbstractSpinBox, QComboBox (popup included), QCheckBox, QTableWidget and
    QPushButton (normal, default, disabled). Read-only / disabled fields use a
    faint grey background so white-on-white cannot hide them.
    """
    canvas = colors.CANVAS.name()
    text = colors.TEXT.name()
    border = colors.BORDER.name()
    field_bg = colors.FIELD_BG.name()
    field_disabled_bg = colors.FIELD_DISABLED_BG.name()
    tab_bg = colors.TAB_BG.name()
    tab_selected_bg = colors.TAB_SELECTED_BG.name()
    accent_wash = colors.ACCENT_WASH.name()
    hover_wash = colors.HOVER_WASH.name()
    faint = colors.TEXT_FAINT.name()
    slider_groove = colors.SLIDER_GROOVE.name()
    accent = colors.ACCENT.name()
    return f"""
QDialog {{
    background: {canvas};
    color: {text};
}}
QWidget#tabPage {{
    background: {canvas};
}}
QTabWidget {{
    background: {canvas};
    color: {text};
}}
QTabBar::tab {{
    background: {tab_bg};
    color: {text};
    padding: 6px 12px;
    border: 1px solid {border};
    border-bottom: none;
    border-top-left-radius: 4px;
    border-top-right-radius: 4px;
}}
QTabBar::tab:!selected {{
    background: {tab_bg};
    color: {text};
}}
QTabBar::tab:selected {{
    background: {tab_selected_bg};
    color: {text};
    border-bottom: 1px solid {canvas};
}}
QTabBar::tab:hover {{
    background: {hover_wash};
    color: {text};
}}
QGroupBox {{
    background: {canvas};
    color: {text};
    border: 1px solid {border};
    margin-top: 12px;
    padding-top: 8px;
}}
QGroupBox::title {{
    color: {text};
    background: {canvas};
    subcontrol-origin: margin;
    subcontrol-position: top left;
    padding: 2px 6px;
}}
QLabel {{
    background: {canvas};
    color: {text};
}}
QLabel#summaryBanner {{
    background: {tab_bg};
    color: {text};
    border: 1px solid {border};
    padding: 4px 8px;
}}
QLineEdit, QAbstractSpinBox {{
    background: {field_bg};
    color: {text};
    border: 1px solid {border};
    selection-background-color: {accent_wash};
    selection-color: {text};
}}
QLineEdit:disabled, QAbstractSpinBox:disabled {{
    background: {field_disabled_bg};
    color: {text};
}}
QComboBox {{
    background: {field_bg};
    color: {text};
    border: 1px solid {border};
    selection-background-color: {accent_wash};
    selection-color: {text};
}}
QComboBox QAbstractItemView {{
    background: {field_bg};
    color: {text};
    border: 1px solid {border};
    selection-background-color: {accent_wash};
    selection-color: {text};
}}
QCheckBox {{
    background: {field_bg};
    color: {text};
}}
QCheckBox::indicator {{
    background: {field_bg};
    border: 1px solid {border};
}}
QTableWidget {{
    background: {field_bg};
    color: {text};
    border: 1px solid {border};
    gridline-color: {border};
    selection-background-color: {accent_wash};
    selection-color: {text};
}}
QPushButton {{
    background: {field_bg};
    color: {text};
    border: 1px solid {border};
    border-radius: 4px;
    padding: 6px 14px;
}}
QPushButton:hover {{
    background: {accent_wash};
}}
QPushButton:default {{
    border: 2px solid {accent};
}}
QPushButton:disabled {{
    color: {faint};
    background: {slider_groove};
}}
"""


def _spec_of(fd: FieldDef) -> Field:
    """Adapt a `FieldDef` to the panel's `Field`, which owns the widgets."""
    return Field(key=fd.id, label=fd.label, kind=fd.kind, unit=fd.unit,
                 options=tuple(fd.choices), default=fd.default,
                 minimum=fd.min, maximum=fd.max)


def _lookup(params: dict, path: str) -> tuple[bool, Any]:
    """(present, value) for a dotted path.

    `get_path` collapses "key absent" and "key present but None" into None,
    and the dialog must keep them apart: a field the user deliberately
    cleared must stay blank when another field triggers a refresh, not snap
    back to its default.
    """
    if not path:
        return False, None
    curr: Any = params
    for seg in path.split("."):
        if isinstance(curr, dict):
            if seg not in curr:
                return False, None
            curr = curr[seg]
        elif isinstance(curr, (list, tuple)) and seg.isdigit():
            idx = int(seg)
            if idx >= len(curr):
                return False, None
            curr = curr[idx]
        else:
            return False, None
    return True, curr


class ElementDialog(QDialog):
    """A modal, tabbed property dialog for one element kind."""

    #: (symbol, {root_key: (before, after)}) - emitted once, by `accept`.
    applied = Signal(object, object)

    def _apply_dialog_theme(self) -> None:
        """Light dialog palette + stylesheet, inherited by every subclass."""
        pal = QPalette()
        pal.setColor(QPalette.ColorRole.Window, colors.CANVAS)
        pal.setColor(QPalette.ColorRole.WindowText, colors.TEXT)
        pal.setColor(QPalette.ColorRole.Base, colors.CANVAS)
        pal.setColor(QPalette.ColorRole.AlternateBase, colors.CANVAS)
        pal.setColor(QPalette.ColorRole.Text, colors.TEXT)
        pal.setColor(QPalette.ColorRole.Button, colors.CANVAS)
        pal.setColor(QPalette.ColorRole.ButtonText, colors.TEXT)
        pal.setColor(QPalette.ColorRole.Highlight, colors.ACCENT_WASH)
        pal.setColor(QPalette.ColorRole.HighlightedText, colors.TEXT)
        pal.setColor(QPalette.ColorRole.ToolTipBase, colors.CANVAS)
        pal.setColor(QPalette.ColorRole.ToolTipText, colors.TEXT)
        pal.setColor(QPalette.ColorRole.Link, colors.ACCENT)
        for group in (QPalette.ColorGroup.Active, QPalette.ColorGroup.Inactive,
                       QPalette.ColorGroup.Disabled):
            pal.setColor(group, QPalette.ColorRole.WindowText, colors.TEXT)
            pal.setColor(group, QPalette.ColorRole.Text, colors.TEXT)
            pal.setColor(group, QPalette.ColorRole.ButtonText, colors.TEXT)
            pal.setColor(group, QPalette.ColorRole.HighlightedText, colors.TEXT)
        self.setPalette(pal)
        self.setStyleSheet(dialog_stylesheet())


    def __init__(self, kind: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._apply_dialog_theme()
        self._kind = kind.lower()
        self._symbol = None
        self._original: dict[str, Any] = {}
        self._params: dict[str, Any] = {}
        self._context: dict[str, Any] = {}
        self._state: dict[str, Any] = {}
        self._loading = False
        self._defs: dict[str, FieldDef] = {}
        self._specs: dict[str, Field] = {}
        self._widgets: dict[str, QWidget] = {}
        self._extras: QTableWidget | None = None

        self.setModal(True)
        self.setWindowTitle(f"{class_name(self._kind, {})} Editor")

        outer = QVBoxLayout(self)
        self._tabs = QTabWidget()
        outer.addWidget(self._tabs)
        # The ETAP-style one-line banner: what this element will compile to,
        # rebuilt from the WORKING params after every edit (Piece 7).
        self._banner = QLabel()
        self._banner.setObjectName("summaryBanner")
        outer.addWidget(self._banner)
        # Footer: [<<] [ID dropdown] [>>] on the left, OK/Cancel on the right.
        # Navigation commits like OK (see `_navigate_to`); OK and Cancel keep
        # their usual Enter / Esc behaviour (QDialogButtonBox is untouched).
        footer = QHBoxLayout()
        self._nav_prev = QPushButton("<<")
        self._nav_prev.setToolTip("Previous element of this class")
        self._nav_next = QPushButton(">>")
        self._nav_next.setToolTip("Next element of this class")
        self._nav_ids = QComboBox()
        self._nav_ids.setToolTip("Jump to another element of this class")
        self._nav_prev.clicked.connect(lambda: self._step(-1))
        self._nav_next.clicked.connect(lambda: self._step(1))
        self._nav_ids.currentIndexChanged.connect(self._on_nav_ids)
        footer.addWidget(self._nav_prev)
        footer.addWidget(self._nav_ids)
        footer.addWidget(self._nav_next)
        footer.addStretch(1)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok
            | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        footer.addWidget(buttons)
        outer.addLayout(footer)
        self.resize(460, 560)

    # -- lifecycle ---------------------------------------------------------

    def edit(self, symbol, *, context: dict | None = None) -> None:
        """Fill the dialog for `symbol` from a deep copy, then open modally.

        `context` carries what only the owner can know - for a transformer,
        the bus names its terminals land on (`{"buses": [...]}`). Reopening
        for another element discards the previous working copy, which is
        Cancel's semantics applied early.
        """
        self._bind(symbol, context)
        self.open()

    def _bind(self, symbol, context: dict | None) -> None:
        """Point the dialog at `symbol`: fresh working copy, rebuilt tabs,
        then that element's title and banner. Window geometry is untouched,
        so re-binding keeps the dialog exactly where it is (footer nav)."""
        self._symbol = symbol
        self._original = copy.deepcopy(symbol.params)
        self._params = copy.deepcopy(symbol.params)
        self._context = dict(context or {})
        self._rebuild()
        self._update_title()
        self._sync_nav()

    def _update_title(self) -> None:
        """`<Class name> Editor - <ID>`, e.g. "Load Editor - 671".

        The class names live in ONE table: `core/designer/summary.CLASS_NAMES`.
        """
        self.setWindowTitle(
            f"{class_name(self._kind, self._params)} Editor - "
            f"{self._element_name(self._symbol, self._params)}")

    def _update_banner(self) -> None:
        """One line from `core/designer/summary` - the values that compile."""
        self._banner.setText(summary_text(self._kind, self._params))

    @staticmethod
    def _element_name(symbol, params: dict | None = None) -> str:
        """The element's ID: `params["name"]` (or the working copy of it),
        falling back to the canvas id (`node_id` / `edge_id`)."""
        if params is None:
            params = getattr(symbol, "params", None)
        name = params.get("name") if isinstance(params, dict) else None
        if name:
            return str(name)
        return str(getattr(symbol, "node_id", "")
                   or getattr(symbol, "edge_id", "") or "")

    def _commit(self) -> None:
        """Emit `applied` for the working copy - the OK gesture itself, also
        used by footer navigation. Nothing is pushed when nothing changed."""
        if self._symbol is None:
            return
        self._clean_extra()
        changes = self.collect_changes()
        if changes:
            self.applied.emit(self._symbol, changes)

    def accept(self) -> None:
        """Apply: commit the working copy once, close."""
        self._commit()
        super().accept()

    def reject(self) -> None:
        """Discard: the working copy dies with the dialog state."""
        self._symbol = None
        self._original = {}
        self._params = {}
        self._context = {}
        super().reject()

    # -- footer navigation --------------------------------------------------

    def _siblings(self) -> list:
        """Every element of this class on the canvas, sorted by ID.

        This is the footer's list (dropdown and << / >>). A symbol that is
        not on a scene - a dialog built directly by a test - is its own list.
        """
        if self._symbol is None:
            return []
        scene = self._symbol.scene()
        if scene is None:
            return [self._symbol]
        items = scene.items()
        if self._kind == "line":
            # A line element is a WireItem (edge_type "line" or "wire" —
            # a plain wire is promoted to a line when edited). A SymbolItem
            # with kind "line" is the ANSI symbol the plain window edits,
            # so it must not appear in this dialog's navigation.
            matches = [i for i in items
                       if getattr(i, "edge_type", None) in ("line", "wire")]
        else:
            matches = [i for i in items
                       if getattr(i, "kind", None) == self._kind
                       and isinstance(getattr(i, "params", None), dict)]
        if all(i is not self._symbol for i in matches):
            matches.append(self._symbol)
        return sorted(matches, key=self._element_name)

    def _sync_nav(self) -> None:
        """Rebuild the footer dropdown and point it at the edited element."""
        combo = self._nav_ids
        current = self._symbol
        index = -1
        combo.blockSignals(True)
        try:
            combo.clear()
            for i, item in enumerate(self._siblings()):
                combo.addItem(self._element_name(item))
                if item is current:
                    index = i
            if index >= 0:
                combo.setCurrentIndex(index)
        finally:
            combo.blockSignals(False)

    def _on_nav_ids(self, index: int) -> None:
        """The user picked an ID: jump to that element (signals are blocked
        during `_sync_nav`, so any emission here is a real pick)."""
        if index < 0:
            return
        siblings = self._siblings()
        if index < len(siblings):
            self._navigate_to(siblings[index])

    def _step(self, delta: int) -> None:
        """<< / >> : previous / next same-class element, wrap-around."""
        siblings = self._siblings()
        if len(siblings) < 2:
            return
        index = 0
        for i, item in enumerate(siblings):
            if item is self._symbol:
                index = i
                break
        self._navigate_to(siblings[(index + delta) % len(siblings)])

    def _navigate_to(self, symbol) -> None:
        """Show `symbol` in this window after committing the current edits.

        Navigating COMMITS exactly like OK - one `applied` macro, nothing
        pushed when unchanged - and re-baselines `_original` on the target,
        so a Cancel afterwards discards only the edits made SINCE the last
        navigation. The window is not moved; only the content is rebuilt.
        """
        if symbol is None or symbol is self._symbol:
            return
        self._commit()
        context = dict(self._context)
        buses_for = context.get("buses_for")
        if callable(buses_for):
            # Only the owner knows the wiring: re-ask for the new element.
            context["buses"] = list(buses_for(symbol) or ())
        self._bind(symbol, context)

    # -- hooks for subclasses ---------------------------------------------

    def display_value(self, fd: FieldDef):
        """What to SHOW for `fd`; `_UNSET` defers to stored value/default."""
        return _UNSET

    def after_edit(self, fd: FieldDef, value) -> None:
        """Called after one field's edit landed in the working copy."""

    # -- building ----------------------------------------------------------

    def _rebuild(self) -> None:
        """(Re)draw every tab from the schema and the current working copy."""
        self._loading = True
        try:
            self._defs.clear()
            self._specs.clear()
            self._widgets.clear()
            self._extras = None
            while self._tabs.count():
                page = self._tabs.widget(0)
                self._tabs.removeTab(0)
                if page is not None:
                    page.deleteLater()

            defs = FIELD_DEFS.get(self._kind, ())
            # Visibility state: params plus every derived display, so a
            # show_if on a derived id (windings_count) can be answered.
            self._state = dict(self._params)
            for fd in defs:
                self._state[fd.id] = self._display(fd)

            order = list(TABS.get(self._kind, ()))
            for fd in defs:  # any tab the ordered table forgot
                if fd.tab not in order:
                    order.append(fd.tab)

            for tab in order:
                tab_defs = [fd for fd in defs if fd.tab == tab]
                if not tab_defs:
                    continue
                page = QWidget()
                # Named so the stylesheet can paint the exposed page area the
                # same light canvas as everything else (a forced dark app
                # palette otherwise re-darkens it).
                page.setObjectName("tabPage")
                page_layout = QVBoxLayout(page)
                for group in dict.fromkeys(fd.group for fd in tab_defs):
                    group_defs = [fd for fd in tab_defs if fd.group == group]
                    box = QGroupBox(group)
                    form = QFormLayout(box)
                    for fd in group_defs:
                        if not self._visible(fd):
                            continue
                        self._add_row(form, fd)
                    if form.rowCount():
                        page_layout.addWidget(box)
                if tab.lower() == "other":
                    page_layout.addWidget(self._extras_group())
                page_layout.addStretch(1)
                self._tabs.addTab(page, tab)
        finally:
            self._loading = False
        self._update_banner()

    def _visible(self, fd: FieldDef) -> bool:
        for other, allowed in fd.show_if:
            if self._state.get(other) not in allowed:
                return False
        return True

    def _add_row(self, form: QFormLayout, fd: FieldDef) -> None:
        spec = _spec_of(fd)
        widget = widget_for(spec)
        write_widget(spec, widget, self._display(fd))
        self._defs[fd.id] = fd
        self._specs[fd.id] = spec
        self._widgets[fd.id] = widget
        if fd.read_only:
            # Derived rows the user cannot type into (a bus name, an FLA)
            # are shown, not hidden - a dialog that hides what it knows is
            # less useful than one that says it.
            widget.setEnabled(False)
        else:
            # `edit_signal`, not a widget-specific signal: same reasoning
            # as `PropertiesPanel._on_edited`.
            edit_signal(widget).connect(
                lambda _value=None, fd=fd, w=widget: self._on_field_edited(fd, w))
        label = f"{fd.label} ({fd.unit})" if fd.unit else fd.label
        form.addRow(label, widget)

    def _extras_group(self) -> QGroupBox:
        """The `params["extra"]` table (PLAN section 2, Tab 5)."""
        box = QGroupBox("Unmodelled Properties")
        layout = QHBoxLayout(box)
        table = QTableWidget(0, 2)
        table.setHorizontalHeaderLabels(["Property", "Value"])
        table.horizontalHeader().setSectionResizeMode(
            0, QHeaderView.ResizeMode.ResizeToContents)
        table.horizontalHeader().setSectionResizeMode(
            1, QHeaderView.ResizeMode.Stretch)
        extra = self._params.get("extra")
        if isinstance(extra, dict):
            table.setRowCount(len(extra))
            for row, (key, value) in enumerate(extra.items()):
                table.setItem(row, 0, QTableWidgetItem(str(key)))
                table.setItem(row, 1, QTableWidgetItem(str(value)))
        table.cellChanged.connect(self._on_extra_changed)
        layout.addWidget(table)
        self._extras = table
        return box

    # -- editing -----------------------------------------------------------

    def _display(self, fd: FieldDef):
        value = self.display_value(fd)
        if value is not _UNSET:
            return value
        if fd.path:
            present, stored = _lookup(self._params, fd.path)
            if present:
                return stored  # may be None: a cleared field stays blank
            return fd.default
        return effective_value(self._kind, self._params, fd.id)

    def _on_field_edited(self, fd: FieldDef, widget: QWidget) -> None:
        if self._loading or self._symbol is None:
            return
        spec = self._specs[fd.id]
        value = read_widget(spec, widget)
        if fd.path:
            self._params = set_path(self._params, fd.path, value)
        self.after_edit(fd, value)
        self._refresh(exclude=fd.id)
        self._update_banner()
        if fd.id == "name":
            self._update_title()
            self._sync_nav()

    def _refresh(self, exclude: str | None = None) -> None:
        """Rewrite every widget from the working copy (all but the edited one).

        `write_widget` blocks signals, so a programmatic write can never look
        like a second edit - the %Z <-> %R/%X loop PLAN section 7 warns about.
        """
        self._loading = True
        try:
            for fd_id, widget in self._widgets.items():
                if fd_id == exclude:
                    continue
                write_widget(self._specs[fd_id], widget,
                             self._display(self._defs[fd_id]))
        finally:
            self._loading = False

    def _on_extra_changed(self, _row: int, _column: int) -> None:
        if self._loading:
            return
        table = self._extras
        if table is None:
            return
        extra: dict[str, str] = {}
        for row in range(table.rowCount()):
            key_item = table.item(row, 0)
            value_item = table.item(row, 1)
            key = key_item.text().strip() if key_item else ""
            value = value_item.text().strip() if value_item else ""
            if key:
                extra[key] = value
        if extra:
            self._params["extra"] = extra
        else:
            self._params.pop("extra", None)

    def _clean_extra(self) -> None:
        """Validate the extras dict through the same choke point imports use."""
        extra = self._params.get("extra")
        if not isinstance(extra, dict):
            self._params.pop("extra", None)
            return
        clean, _rejected = sanitize_extra(extra, kind=self._kind)
        if clean:
            self._params["extra"] = clean
        else:
            self._params.pop("extra", None)

    # -- results -----------------------------------------------------------

    def collect_changes(self) -> dict[str, tuple[Any, Any]]:
        """{root_key: (before, after)} for every top-level key that changed.

        Top-level granularity on purpose: `SetParam` writes `params[key]`, so
        an edit anywhere inside `windings` travels as one `windings` entry
        carrying the whole list - one undo restores the whole structure.
        """
        changes: dict[str, tuple[Any, Any]] = {}
        for fd in FIELD_DEFS.get(self._kind, ()):
            if not fd.path or fd.read_only:
                continue
            root = fd.path.split(".", 1)[0]
            if root in changes:
                continue
            before = self._original.get(root)
            after = self._params.get(root)
            if before != after:
                changes[root] = (before, after)
        if self._original.get("extra") != self._params.get("extra"):
            changes["extra"] = (self._original.get("extra"),
                                self._params.get("extra"))
        return changes

    def field_widget(self, field_id: str) -> QWidget | None:
        """The widget behind a field id (tests and future footer nav)."""
        return self._widgets.get(field_id)

    def set_field(self, field_id: str, value) -> None:
        """Programmatic edit: the exact path a user's edit takes."""
        fd = self._defs.get(field_id)
        widget = self._widgets.get(field_id)
        if fd is None or widget is None or fd.read_only:
            return
        write_widget(self._specs[field_id], widget, value)
        self._on_field_edited(fd, widget)


