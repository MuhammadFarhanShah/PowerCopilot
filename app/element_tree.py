"""
app/element_tree.py — Element browser tree with checkboxes and filtering.

Fixes:
- Per-element checkboxes now toggle diagram visibility
- Class nodes are tri-state (Qt6 ItemIsAutoTristate)
- Phase/kV filters work on tree items
- "Apply filter to diagram" checkbox
"""
from __future__ import annotations

from PySide6.QtWidgets import (
    QDockWidget, QWidget, QVBoxLayout, QTreeWidget, QTreeWidgetItem,
    QCheckBox, QLineEdit, QLabel, QComboBox, QHBoxLayout,
)
from PySide6.QtCore import Signal, Qt
from PySide6.QtGui import QFont

from core.models import CircuitData, ElementInfo, BusInfo


class ElementTreeDock(QDockWidget):
    element_selected = Signal(object)
    element_toggled = Signal(str, bool)
    filter_changed = Signal(str)

    def __init__(self):
        super().__init__("Elements")
        self.setObjectName("element_tree_dock")
        self._data: CircuitData | None = None
        self._apply_filter_to_diagram = True
        self._element_visibility: dict[str, bool] = {}

        content = QWidget()
        layout = QVBoxLayout(content)

        self._title = QLabel("Elements")
        self._title.setStyleSheet("font-size: 14px; font-weight: bold; margin-bottom: 8px;")
        layout.addWidget(self._title)

        self._filter_box = QLineEdit()
        self._filter_box.setPlaceholderText("Filter elements...")
        self._filter_box.textChanged.connect(self._on_filter_changed)
        layout.addWidget(self._filter_box)

        filter_row = QHBoxLayout()
        self._phase_filter = QComboBox()
        self._phase_filter.addItems(["All phases", "Phase A", "Phase B", "Phase C", "Single phase"])
        self._phase_filter.currentIndexChanged.connect(self._on_filter_changed)
        filter_row.addWidget(QLabel("Phase:"))
        filter_row.addWidget(self._phase_filter)

        self._apply_filter_cb = QCheckBox("Apply to diagram")
        self._apply_filter_cb.setChecked(True)
        self._apply_filter_cb.toggled.connect(self._on_apply_filter_toggled)
        filter_row.addWidget(self._apply_filter_cb)
        filter_row.addStretch()
        layout.addLayout(filter_row)

        self._tree = QTreeWidget()
        self._tree.setHeaderHidden(True)
        self._tree.itemClicked.connect(self._on_item_clicked)
        self._tree.itemChanged.connect(self._on_item_changed)
        layout.addWidget(self._tree)

        self.setWidget(content)

    def set_data(self, data: CircuitData):
        # Keep the user's show/hide choices across refreshes (the AI dock now
        # re-renders after every state-changing tool); brand-new elements
        # default to visible.
        previous = dict(self._element_visibility)
        self._data = data
        self._element_visibility.clear()
        self._rebuild_tree(previous)

    def _rebuild_tree(self, previous: dict[str, bool] | None = None):
        self._tree.clear()
        if not self._data:
            return
        previous = previous or {}

        self._tree.blockSignals(True)
        self._tree.itemClicked.disconnect()
        self._tree.itemChanged.disconnect()

        for elem in self._data.elements:
            self._element_visibility[elem.full_name] = previous.get(
                elem.full_name, True
            )

        for cls in sorted(set(e.class_name for e in self._data.elements)):
            elems = self._data.elements_of(cls)
            if not elems:
                continue
            class_item = QTreeWidgetItem([cls])
            class_item.setFlags(class_item.flags() |
                                Qt.ItemFlag.ItemIsAutoTristate |
                                Qt.ItemFlag.ItemIsUserCheckable)
            class_item.setData(0, Qt.ItemDataRole.UserRole, ("class", cls))
            class_item.setExpanded(True)

            for elem in sorted(elems, key=lambda e: e.name):
                elem_item = QTreeWidgetItem([elem.name])
                elem_item.setFlags(elem_item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                elem_item.setCheckState(
                    0,
                    Qt.CheckState.Checked
                    if self._element_visibility[elem.full_name]
                    else Qt.CheckState.Unchecked,
                )
                elem_item.setData(0, Qt.ItemDataRole.UserRole, ("element", elem.full_name))
                class_item.addChild(elem_item)

            states = [self._element_visibility[e.full_name] for e in elems]
            class_item.setCheckState(
                0,
                Qt.CheckState.Checked if all(states)
                else Qt.CheckState.Unchecked if not any(states)
                else Qt.CheckState.PartiallyChecked,
            )
            self._tree.addTopLevelItem(class_item)

        self._tree.blockSignals(False)
        self._tree.itemClicked.connect(self._on_item_clicked)
        self._tree.itemChanged.connect(self._on_item_changed)

    def _on_filter_changed(self):
        pattern = self._filter_box.text().lower()
        phase_idx = self._phase_filter.currentIndex()

        for i in range(self._tree.topLevelItemCount()):
            cls_item = self._tree.topLevelItem(i)
            cls_visible = False

            for j in range(cls_item.childCount()):
                elem_item = cls_item.child(j)
                elem_data = elem_item.data(0, Qt.ItemDataRole.UserRole)
                if elem_data is None:
                    continue
                kind, value = elem_data
                elem = next((e for e in self._data.elements if e.full_name == value), None)

                name_match = pattern in elem.name.lower() if elem and pattern else True
                phase_match = True
                if phase_idx > 0 and elem:
                    if phase_idx == 1:
                        phase_match = ".1" in elem.bus1 or elem.phases >= 3
                    elif phase_idx == 2:
                        phase_match = ".2" in elem.bus1 or elem.phases >= 3
                    elif phase_idx == 3:
                        phase_match = ".3" in elem.bus1 or elem.phases >= 3
                    elif phase_idx == 4:
                        phase_match = elem.phases == 1

                visible = name_match and phase_match
                elem_item.setHidden(not visible)
                if visible:
                    cls_visible = True

            cls_item.setHidden(not cls_visible)

        self.filter_changed.emit(pattern)

    def _on_item_changed(self, item: QTreeWidgetItem, column: int):
        data = item.data(0, Qt.ItemDataRole.UserRole)
        if not data:
            return
        kind, value = data
        if kind == "element":
            visible = item.checkState(0) == Qt.CheckState.Checked
            self._element_visibility[value] = visible
            self.element_toggled.emit(value, visible)
            if self._apply_filter_cb.isChecked():
                self._update_diagram_from_tree()
        elif kind == "class":
            visible = item.checkState(0) == Qt.CheckState.Checked
            self._propagate_class_state(value, visible)

    def _propagate_class_state(self, class_name: str, visible: bool):
        for elem in self._data.elements_of(class_name):
            self.element_toggled.emit(elem.full_name, visible)
            self._element_visibility[elem.full_name] = visible
            if self._apply_filter_cb.isChecked():
                self._update_diagram_from_tree()

    def _on_apply_filter_toggled(self, checked: bool):
        self._apply_filter_to_diagram = checked
        if checked:
            self._update_diagram_from_tree()

    def _on_item_clicked(self, item, column):
        data = item.data(0, Qt.ItemDataRole.UserRole)
        if data:
            kind, value = data
            if kind == "element":
                elem = next((e for e in self._data.elements if e.full_name == value), None)
                if elem:
                    self.element_selected.emit(elem)
            elif kind == "class":
                state = item.checkState(0)
                if state == Qt.CheckState.Checked:
                    item.setCheckState(0, Qt.CheckState.Unchecked)
                else:
                    item.setCheckState(0, Qt.CheckState.Checked)

    def _update_diagram_from_tree(self):
        for cls in set(e.class_name for e in self._data.elements):
            all_visible = all(self._element_visibility.get(e.full_name, True)
                              for e in self._data.elements_of(cls))
            if not all_visible:
                self.element_toggled.emit(cls, False)

    def select_element(self, elem: ElementInfo | BusInfo):
        """Find and select an element in the tree."""
        target_name = elem.full_name if hasattr(elem, 'full_name') else elem.name
        for i in range(self._tree.topLevelItemCount()):
            cls_item = self._tree.topLevelItem(i)
            for j in range(cls_item.childCount()):
                elem_item = cls_item.child(j)
                data = elem_item.data(0, Qt.ItemDataRole.UserRole)
                if data and data[1] == target_name:
                    self._tree.setCurrentItem(elem_item)
                    return
