"""
app/search.py — Search bar with autocomplete over all elements and buses.
"""
from __future__ import annotations

from PySide6.QtWidgets import (
    QDockWidget, QWidget, QVBoxLayout, QLabel,
    QLineEdit, QPushButton, QListWidget, QListWidgetItem, QCompleter,
)
from PySide6.QtCore import Signal, Qt
from PySide6.QtWidgets import (
    QDockWidget, QWidget, QVBoxLayout, QLabel,
    QLineEdit, QPushButton, QListWidget, QListWidgetItem,
)

from core.models import CircuitData


class SearchDock(QDockWidget):
    element_found = Signal(object)

    def __init__(self):
        super().__init__("Search")
        self.setObjectName("search_dock")
        self._data: CircuitData | None = None
        self._all_names: list[str] = []
        self._all_items: list = []

        content = QWidget()
        layout = QVBoxLayout(content)

        self._title = QLabel("Search")
        self._title.setStyleSheet("font-size: 14px; font-weight: bold; margin-bottom: 8px;")
        layout.addWidget(self._title)

        self._search_box = QLineEdit()
        self._search_box.setPlaceholderText("Search elements and buses...")
        self._search_box.textChanged.connect(self._on_text_changed)
        layout.addWidget(self._search_box)

        self._results_list = QListWidget()
        self._results_list.itemClicked.connect(self._on_result_clicked)
        layout.addWidget(self._results_list)

        self._search_btn = QPushButton("Clear")
        self._search_btn.clicked.connect(self._clear)
        layout.addWidget(self._search_btn)

        self.setWidget(content)

    def set_data(self, data: CircuitData):
        self._data = data
        self._all_names = []
        self._all_items = []

        for bus in data.buses:
            self._all_names.append(bus.name)
            self._all_items.append(("bus", bus.name, bus))

        for elem in data.elements:
            self._all_names.append(elem.full_name)
            self._all_items.append(("elem", elem.full_name, elem))

        self._results_list.clear()
        self._update_completer()

    def _update_completer(self):
        completer = QCompleter(self._all_names)
        completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self._search_box.setCompleter(completer)

    def _on_text_changed(self, text: str):
        self._results_list.clear()
        if len(text) < 2:
            return

        text_lower = text.lower()
        for kind, name, obj in self._all_items:
            if text_lower in name.lower():
                item = QListWidgetItem(name)
                item.setData(Qt.ItemDataRole.UserRole, (kind, obj))
                self._results_list.addItem(item)

    def _on_result_clicked(self, item: QListWidgetItem):
        data = item.data(Qt.ItemDataRole.UserRole)
        if data:
            kind, obj = data
            self.element_found.emit(obj)

    def _clear(self):
        self._search_box.clear()
        self._results_list.clear()

    def select_element(self, elem: ElementInfo | BusInfo):
        """Highlight an element in the search results (e.g. from diagram click)."""
        target_name = elem.full_name if hasattr(elem, 'full_name') else elem.name
        for i in range(self._results_list.count()):
            item = self._results_list.item(i)
            if item.data(Qt.ItemDataRole.UserRole) and item.data(Qt.ItemDataRole.UserRole)[1].name == target_name:
                self._results_list.setCurrentItem(item)
                break
