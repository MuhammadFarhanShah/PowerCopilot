"""
app/layers_dock.py — Layer visibility control dock widget.

Added: Buses and Switches layers, counts in labels, Show All / Hide All,
filter mode ("manual" / "filter to diagram").
"""
from __future__ import annotations

from PySide6.QtWidgets import (
    QDockWidget, QWidget, QVBoxLayout, QCheckBox, QPushButton,
    QLabel, QScrollArea, QHBoxLayout,
)
from PySide6.QtCore import Signal


class LayersDock(QDockWidget):
    layer_toggled = Signal(str, bool)
    toggle_all = Signal(bool)
    filter_mode_changed = Signal(str)

    def __init__(self):
        super().__init__("Layers")
        self.setObjectName("layers_dock")
        self._checkboxes: dict[str, QCheckBox] = {}
        self._all_visible = True
        self.apply_filter_to_diagram = True

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)

        self._content = QWidget()
        layout = QVBoxLayout(self._content)

        self._title = QLabel("Layers")
        self._title.setStyleSheet("font-size: 14px; font-weight: bold; margin-bottom: 8px;")
        layout.addWidget(self._title)

        self._filter_checkbox = QCheckBox("Filter diagram by layers")
        self._filter_checkbox.setChecked(True)
        self._filter_checkbox.toggled.connect(self._on_filter_toggled)
        layout.addWidget(self._filter_checkbox)

        layout.addStretch()

        self._show_all_btn = QPushButton("Show All")
        self._hide_all_btn = QPushButton("Hide All")
        btn_layout = QHBoxLayout()
        btn_layout.addWidget(self._show_all_btn)
        btn_layout.addWidget(self._hide_all_btn)
        layout.addLayout(btn_layout)
        self._show_all_btn.clicked.connect(self._show_all)
        self._hide_all_btn.clicked.connect(self._hide_all)

        self._layer_layout = QVBoxLayout()
        layout.addLayout(self._layer_layout)
        layout.addStretch()

        scroll.setWidget(self._content)
        main_layout = QVBoxLayout(self)
        main_layout.addWidget(scroll)
        self.setWidget(scroll)

    def update_layers(self, class_names: list[str], display_names: dict[str, str], counts: dict[str, int] | None = None):
        for name in self._checkboxes:
            self._checkboxes[name].deleteLater()
        self._checkboxes.clear()
        self._layer_layout.removeAllWidget() if hasattr(self._layer_layout, 'removeAllWidget') else None

        counts = counts or {}
        for cls in class_names:
            cb = QCheckBox(display_names.get(cls, cls))
            count = counts.get(cls, 0)
            cb.setText(f"{display_names.get(cls, cls)} ({count})")
            cb.setChecked(True)
            cb.toggled.connect(lambda checked, c=cls: self._on_layer_toggled(c, checked))
            self._layer_layout.addWidget(cb)
            self._checkboxes[cls] = cb

        self._all_visible = True

    def set_layer_visible(self, class_name: str, visible: bool):
        if class_name in self._checkboxes:
            self._checkboxes[class_name].blockSignals(True)
            self._checkboxes[class_name].setChecked(visible)
            self._checkboxes[class_name].blockSignals(False)

    def set_layer_count(self, class_name: str, count: int):
        if class_name in self._checkboxes:
            cb = self._checkboxes[class_name]
            base_name = cb.text().split("(")[0].strip()
            cb.setText(f"{base_name} ({count})")

    def _on_layer_toggled(self, class_name: str, visible: bool):
        self.layer_toggled.emit(class_name, visible)

    def _on_filter_toggled(self, checked: bool):
        self.apply_filter_to_diagram = checked
        self.filter_mode_changed.emit("filter" if checked else "manual")

    def _show_all(self):
        self._all_visible = True
        self.toggle_all.emit(True)
        for cb in self._checkboxes.values():
            cb.blockSignals(True)
            cb.setChecked(True)
            cb.blockSignals(False)

    def _hide_all(self):
        self._all_visible = False
        self.toggle_all.emit(False)
        for cb in self._checkboxes.values():
            cb.blockSignals(True)
            cb.setChecked(False)
            cb.blockSignals(False)

    def set_all_visible(self, visible: bool):
        for cb in self._checkboxes.values():
            cb.blockSignals(True)
            cb.setChecked(visible)
            cb.blockSignals(False)
