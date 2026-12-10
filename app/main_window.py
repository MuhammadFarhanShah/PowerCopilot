"""
app/main_window.py — Main application window with menus, docks, and toolbar.

Fixes:
- Checkable Layout menu (Geographic/Auto) that actually switches
- File > Load Bus Coordinates enabled after loading
- Recent files saved
- Summary dock (counts, total load, source, losses)
- Messages dock for OpenDSS errors
- Ctrl+F focuses Search
- Cursor coordinates in status bar
- Empty state instead of modal dialog at startup
- Drag-drop support
"""
from __future__ import annotations

from pathlib import Path
from PySide6.QtWidgets import (
    QMainWindow, QDockWidget, QVBoxLayout, QWidget,
    QToolBar, QFileDialog, QMessageBox, QHBoxLayout, QLabel,
    QProgressBar, QTextEdit, QTreeWidget, QTreeWidgetItem,
)
from PySide6.QtCore import Qt, Signal, QSettings, QThread
from PySide6.QtGui import QAction, QActionGroup, QFont, QKeySequence

from core.loader import load_circuit
from core.layout import resolve_coordinates, load_busxy_csv
from core.models import CircuitData, ElementInfo, BusInfo
from core.registry import all_class_names, get_category
from core.results import compute_voltage_violations
from core.export import write_circuit_export
from core.session import CircuitSession

from app.diagram_view import CircuitScene, CircuitView
from app.api_key_dialog import ApiKeyDialog
from app.layers_dock import LayersDock
from app.element_tree import ElementTreeDock
from app.inspector import InspectorDock
from app.search import SearchDock
from app.ai_dock import AIDock
from app.ai_settings import load_cloud_keys, save_cloud_keys
from app.theme import apply_theme
from tools.ollama_utils import unload_model
import math


class CircuitLoader(QThread):
    finished = Signal(object, dict)
    error = Signal(str)

    def __init__(self, dss_path: str, session: CircuitSession):
        super().__init__()
        self._dss_path = dss_path
        self._session = session

    def run(self):
        try:
            data = self._session.load_path(self._dss_path, solve=False)
            coord_dict = dict(self._session.resolved_coordinates)
            self.finished.emit(data, coord_dict)
        except Exception as e:
            self.error.emit(str(e))


class CircuitSolver(QThread):
    finished = Signal(object, dict)
    error = Signal(str)

    def __init__(self, session: CircuitSession):
        super().__init__()
        self._session = session

    def run(self):
        try:
            self._session.solve()
            data = self._session.get_data()
            coord_dict = dict(self._session.resolved_coordinates)
            self.finished.emit(data, coord_dict)
        except Exception as e:
            self.error.emit(str(e))


class SummaryDock(QDockWidget):
    def __init__(self):
        super().__init__("Summary")
        self.setObjectName("summary_dock")
        content = QWidget()
        layout = QVBoxLayout(content)

        self._title = QLabel("Circuit Summary")
        self._title.setStyleSheet("font-size: 14px; font-weight: bold; margin-bottom: 8px;")
        layout.addWidget(self._title)

        self._summary_label = QLabel("No circuit loaded")
        layout.addWidget(self._summary_label)
        layout.addStretch()
        self.setWidget(content)

    def update_summary(self, data: CircuitData):
        violations = compute_voltage_violations(data)
        est_count = sum(1 for b in data.buses if b.is_estimated)
        lines = []
        lines.append(f"Buses: {len(data.buses)}")
        lines.append(f"Elements: {len(data.elements)}")
        lines.append(f"Converged: {data.solution['converged']}")
        lines.append(f"Total Load: {data.solution['total_load_kw']:.1f} kW")
        lines.append(f"Source Power: {abs(data.solution['source_power_kw']):.1f} kW")
        lines.append(f"Losses: {data.solution['losses_kw']:.1f} kW / {data.solution.get('losses_kvar', 0.0):.1f} kVAR")
        lines.append(f"Voltage violations: {len(violations)}")
        lines.append(f"Estimated buses: {est_count}")
        for cls in sorted(data.classes_found):
            lines.append(f"  {cls}: {len(data.elements_of(cls))}")
        self._summary_label.setText("\n".join(lines))


class MessagesDock(QDockWidget):
    def __init__(self):
        super().__init__("Messages")
        self.setObjectName("messages_dock")
        content = QWidget()
        layout = QVBoxLayout(content)

        self._title = QLabel("Messages")
        self._title.setStyleSheet("font-size: 14px; font-weight: bold; margin-bottom: 8px;")
        layout.addWidget(self._title)

        self._log = QTextEdit()
        self._log.setReadOnly(True)
        self._log.setFont(QFont("Consolas", 8))
        layout.addWidget(self._log)
        self.setWidget(content)

    def add_message(self, text: str):
        self._log.append(text)

    def clear(self):
        self._log.clear()


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Circuit Viewer - [no file]")
        self.resize(1400, 800)

        self._settings = QSettings("GridOrch", "CircuitViewer")
        self._session = CircuitSession()
        self._data: CircuitData | None = None
        self._coords: dict[str, tuple] = {}
        self._dss_path: str | None = None
        self._layout_mode = "geographic"
        self._recent_files: list[str] = []

        self._init_menus()
        self._init_view()
        self._init_docks()
        self._init_toolbar()
        self._init_status_bar()

        self._scene.element_selected.connect(self._on_element_selected)
        self._scene.layer_visibility_changed.connect(self._on_layer_visibility_changed)
        self._view.set_cursor_callback(self._on_cursor_pos)

        self._load_recent_files()
        self._restore_geometry()

    def _init_view(self):
        self._scene = CircuitScene()
        self._view = CircuitView(self._scene)
        self.setCentralWidget(self._view)
        self._view.setAcceptDrops(True)
        # Ensure viewport adopts the application palette (fixes light-mode text)
        self._view.viewport().setAutoFillBackground(True)
        # Set a default scene rect so the blank grid is visible
        self._scene.setSceneRect(-500, -500, 2000, 2000)
        self._view.resetTransform()

    def _init_menus(self):
        menubar = self.menuBar()

        file_menu = menubar.addMenu("&File")
        open_action = file_menu.addAction("&Open .dss...", self._open_file)
        open_action.setShortcut(QKeySequence("Ctrl+O"))
        file_menu.addAction("Open Sample", self._open_sample)

        self._busxy_action = file_menu.addAction("Load Bus &Coordinates...", self._load_bus_coords)
        self._busxy_action.setEnabled(False)
        self._export_data_action = file_menu.addAction("Export Loaded Data...", self._export_loaded_data)
        self._export_data_action.setEnabled(False)

        self._recent_menu = file_menu.addMenu("Open Re&cently")
        self._update_recent_menu()

        file_menu.addSeparator()
        exit_action = file_menu.addAction("&Exit", self.close)
        exit_action.setShortcut(QKeySequence("Ctrl+Q"))

        view_menu = menubar.addMenu("&View")
        self._layout_group = QActionGroup(self)
        self._layout_group.setExclusive(True)
        geo_action = self._layout_group.addAction("Geographic")
        geo_action.setCheckable(True)
        geo_action.setChecked(True)
        geo_action.toggled.connect(lambda checked, m="geographic": self._set_layout(m))
        auto_action = self._layout_group.addAction("Auto Schematic")
        auto_action.setCheckable(True)
        auto_action.toggled.connect(lambda checked, m="auto": self._set_layout(m))

        self._layout_menu = view_menu.addMenu("&Layout")
        self._layout_menu.addAction(geo_action)
        self._layout_menu.addAction(auto_action)

        self._panels_menu = view_menu.addMenu("&Panels")

        view_menu.addSeparator()
        reset_action = view_menu.addAction("Reset Window Layout", self._reset_layout)
        reset_action.setToolTip("Reset all dock panels to their default positions")
        view_menu.addSeparator()
        fit_action = view_menu.addAction("Fit to Window", self._fit_to_window)
        fit_action.setShortcut(QKeySequence.StandardKey.Find)

        solve_menu = menubar.addMenu("&Solve")
        self._resesh_action = solve_menu.addAction("&Solve", self._resolove)
        self._resesh_action.setEnabled(False)

        # Cloud API keys are owned here, not in the AI dock (Option A): the dock
        # has no key fields, so this dialog is the single entry point.
        options_menu = menubar.addMenu("&Options")
        keys_action = options_menu.addAction("Edit &API Keys...", self._show_api_key_dialog)
        keys_action.setToolTip(
            "Enter or clear the Gemini and Groq API keys. Keys are saved on this "
            "computer so you only enter them once."
        )
        keys_action.setShortcut(QKeySequence("Ctrl+K"))

        help_menu = menubar.addMenu("&Help")
        help_menu.addAction("A&bout", self._show_about)

    # --- API key persistence ---------------------------------------------------
    # Where the keys live is decided ONCE, in app/ai_settings.py, and shared with
    # the PowerCopilot editor. This window used to own that itself under the old
    # `GridOrch/CircuitViewer` settings name; it now calls the same helpers, so a
    # key the owner enters here is readable from the new editor and vice versa.
    # The keys are never logged, printed, or written into the source tree.

    def _load_cloud_keys(self) -> tuple[str, str, str]:
        """Read the persisted (gemini, groq, mistral) keys. See app/ai_settings.py."""
        return load_cloud_keys(self._settings)

    def _show_api_key_dialog(self):
        """Options -> Edit API Keys...  Persist on Save, push into the dock."""
        gemini, groq, mistral = self._load_cloud_keys()
        accepted, gemini, groq, mistral = ApiKeyDialog.edit_keys(
            self, gemini, groq, mistral
        )
        if not accepted:
            return
        save_cloud_keys(gemini, groq, mistral, self._settings)
        # Apply immediately so the very next prompt uses the new key without a
        # restart. No logging: the values must not reach stdout or a log file.
        self._ai_dock.set_cloud_keys(gemini, groq, mistral)

    def _init_docks(self):
        self._layers_dock = LayersDock()
        self._layers_dock.layer_toggled.connect(self._on_layer_toggled)
        self._layers_dock.toggle_all.connect(self._on_toggle_all_layers)
        self._layers_dock.filter_mode_changed.connect(self._on_layers_filter_toggle)
        self._apply_dock_border(self._layers_dock)
        self.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, self._layers_dock)

        self._tree_dock = ElementTreeDock()
        self._tree_dock.element_selected.connect(self._on_element_selected_from_tree)
        self._tree_dock.element_toggled.connect(self._on_element_toggled)
        self._apply_dock_border(self._tree_dock)
        self.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, self._tree_dock)
        self._tree_dock.setVisible(False)

        self._inspector_dock = InspectorDock()
        self._apply_dock_border(self._inspector_dock)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self._inspector_dock)

        self._search_dock = SearchDock()
        self._search_dock.element_found.connect(self._on_element_found)
        self._apply_dock_border(self._search_dock)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self._search_dock)
        self._search_dock.setVisible(False)

        self._summary_dock = SummaryDock()
        self._apply_dock_border(self._summary_dock)
        self.addDockWidget(Qt.DockWidgetArea.BottomDockWidgetArea, self._summary_dock)
        self._summary_dock.setVisible(False)

        self._messages_dock = MessagesDock()
        self._apply_dock_border(self._messages_dock)
        self.addDockWidget(Qt.DockWidgetArea.BottomDockWidgetArea, self._messages_dock)
        self._messages_dock.setVisible(False)

        # Tab the bottom docks together
        self.tabifyDockWidget(self._summary_dock, self._messages_dock)
        self._summary_dock.raise_()

        self._ai_dock = AIDock(self._session)
        # Load persisted cloud keys straight into the dock. This is what makes a
        # key "enter once": the dialog is the only place they are typed, and they
        # are available on every launch without re-pasting.
        self._ai_dock.set_cloud_keys(*self._load_cloud_keys())
        self._ai_dock.circuit_state_changed.connect(self._on_ai_circuit_state_changed)
        self._apply_dock_border(self._ai_dock)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self._ai_dock)
        self.tabifyDockWidget(self._inspector_dock, self._ai_dock)
        self._ai_dock.raise_()

        self._init_panel_menu()

    @staticmethod
    def _apply_dock_border(dock: QDockWidget):
        """Add a visible border/outline and styled title bar for a dock widget."""
        dock.setStyleSheet(
            "QDockWidget {"
            "  border: 2px solid #555555;"
            "  border-radius: 4px;"
            "}"
            "QDockWidget:title {"
            "  background-color: #2d2d3d;"
            "  color: #ffffff;"
            "  padding-left: 6px;"
            "  padding-top: 2px;"
            "  padding-bottom: 2px;"
            "  border-bottom: 1px solid #444444;"
            "}"
            "QDockWidget QToolButton {"
            "  background: transparent;"
            "  border: none;"
            "  padding: 2px;"
            "  margin-left: 2px;"
            "}"
            "QDockWidget QToolButton:hover {"
            "  background: rgba(255,255,255,0.1);"
            "  border-radius: 3px;"
            "}"
        )
        MainWindow._set_dock_button_icons(dock)

    @staticmethod
    def _set_dock_button_icons(dock: QDockWidget):
        """Ensure dock title bar buttons show black-colored icons."""
        from PySide6.QtGui import QIcon, QPixmap, QPainter, QColor
        from PySide6.QtCore import QSize
        from PySide6.QtWidgets import QToolButton, QStyle

        def _make_black_pixmap(closed: bool) -> QPixmap:
            pix = QPixmap(16, 16)
            pix.fill(QColor("transparent"))
            p = QPainter(pix)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setPen(QColor("#000000"))
            p.setBrush(QColor("#000000"))
            if closed:
                # Close (X) icon
                p.drawLine(3, 3, 13, 13)
                p.drawLine(13, 3, 3, 13)
            else:
                # Float (pop-out) icon
                p.drawRect(3, 3, 10, 8)
                p.drawRect(8, 2, 8, 8)
            p.end()
            return pix

        title_bar = dock.titleBarWidget()
        if title_bar is None:
            return

        close_icon = QIcon(_make_black_pixmap(closed=True))
        float_icon = QIcon(_make_black_pixmap(closed=False))

        for btn in title_bar.findChildren(QToolButton):
            btn.setText("")
            # Determine button type from the QStyle standard pixmap
            if btn.style().standardIcon(QStyle.StandardPixmap.SP_TitleBarCloseButton).cacheKey() == \
               btn.icon().cacheKey():
                btn.setIcon(close_icon)
            elif btn.style().standardIcon(QStyle.StandardPixmap.SP_TitleBarNormalButton).cacheKey() == \
                 btn.icon().cacheKey():
                btn.setIcon(float_icon)
            elif btn.style().standardIcon(QStyle.StandardPixmap.SP_TitleBarFloatButton).cacheKey() == \
                 btn.icon().cacheKey():
                btn.setIcon(float_icon)
            else:
                # Default: set close icon if it looks like a close button
                btn.setIcon(close_icon)
            btn.setIconSize(QSize(16, 16))

    def _init_panel_menu(self):
        panels = (
            ("Layers", self._layers_dock),
            ("Elements", self._tree_dock),
            ("Inspector", self._inspector_dock),
            ("Search", self._search_dock),
            ("Summary", self._summary_dock),
            ("Messages", self._messages_dock),
            ("AI Assistant", self._ai_dock),
        )
        self._panel_actions = []
        for title, dock in panels:
            action = self._panels_menu.addAction(title)
            action.setCheckable(True)
            action.setChecked(dock.isVisible())
            action.triggered.connect(lambda checked, panel=dock: panel.setVisible(checked))
            dock.visibilityChanged.connect(action.setChecked)
            self._panel_actions.append(action)

    def _init_toolbar(self):
        toolbar = QToolBar()
        toolbar.setMovable(True)

        fit_action = QAction("Fit", self)
        fit_action.triggered.connect(self._view.fit_to_window)
        toolbar.addAction(fit_action)

        self._solve_action = QAction("Solve", self)
        self._solve_action.setEnabled(False)
        self._solve_action.triggered.connect(self._solve_circuit)
        toolbar.addAction(self._solve_action)

        self._solve_status = QLabel("Not solved")
        toolbar.addWidget(self._solve_status)
        toolbar.addSeparator()

        self._coord_label = QLabel("X: -- Y: --")
        toolbar.addWidget(self._coord_label)

        self.addToolBar(toolbar)

    def _init_status_bar(self):
        self._status = self.statusBar()
        self._status.showMessage("Ready")

        self._progress = QProgressBar()
        self._progress.setMaximumWidth(200)
        self._progress.setVisible(False)
        self._status.addPermanentWidget(self._progress)

        self._coord_status = QLabel("Pos: --")
        self._status.addPermanentWidget(self._coord_status)

        self._solve_status_bar = QLabel("Not solved")
        self._status.addPermanentWidget(self._solve_status_bar)

        self._est_status = QLabel("Est: --")
        self._status.addPermanentWidget(self._est_status)

    def _restore_geometry(self):
        size = self._settings.value("windowSize")
        if size:
            self.resize(size)
        pos = self._settings.value("windowPos")
        if pos:
            self.move(pos)
        apply_theme(self)

    def _open_file(self):
        last_dir = self._settings.value("lastDir", str(Path.home()))
        path, _ = QFileDialog.getOpenFileName(
            self, "Open Circuit File", last_dir,
            "OpenDSS Files (*.dss);;All Files (*.*)"
        )
        if path:
            self._load_circuit(str(Path(path)))

    def _open_sample(self):
        import sys
        root = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent.parent
        sample_candidates = (
            root / "circuits" / "13Bus" / "IEEE13Bus_combined.dss",
            root / "_internal" / "circuits" / "13Bus" / "IEEE13Bus_combined.dss",
        )
        sample = next((path for path in sample_candidates if path.exists()), sample_candidates[0])
        if sample.exists():
            self._load_circuit(str(sample))
            self._add_to_recent(str(sample))
        else:
            QMessageBox.warning(self, "Sample Not Found", f"Could not find the bundled sample circuit:\n{sample}")

    def _load_circuit(self, dss_path: str):
        self._dss_path = dss_path
        self._status.showMessage(f"Loading {Path(dss_path).name}...")
        self._progress.setVisible(True)
        self._progress.setRange(0, 0)

        self._loader = CircuitLoader(dss_path, self._session)
        self._loader.finished.connect(self._on_circuit_loaded)
        self._loader.error.connect(self._on_load_error)
        self._loader.start()

    def _on_circuit_loaded(self, data: CircuitData, coords: dict):
        self._data = data
        self._coords = coords
        self._progress.setVisible(False)

        self.setWindowTitle(f"Circuit Viewer - {Path(self._dss_path).name}")
        self._status.showMessage(f"Loaded {Path(self._dss_path).name}", 3000)
        self._solve_status.setText("Not solved")
        self._solve_status_bar.setText("Not solved")
        self._solve_status_bar.setStyleSheet("color: #000000;")
        self._solve_action.setEnabled(True)
        self._resesh_action.setEnabled(True)
        self._export_data_action.setEnabled(True)

        self._scene.set_circuit(data, coords)
        self._view.fit_to_window()

        element_classes = sorted(set(e.class_name for e in data.elements))
        all_layers = element_classes + ["Bus", "Switch"]
        display_names = {cls: _friendly_name(cls) for cls in all_layers}

        counts: dict[str, int] = {}
        for cls in element_classes:
            counts[cls] = len(data.elements_of(cls))
        counts["Bus"] = len(data.buses)
        counts["Switch"] = sum(
            1 for e in data.elements
            if e.properties.get("Switch", "").lower() in ("yes", "1", "true")
        )

        self._layers_dock.update_layers(all_layers, display_names, counts)

        self._tree_dock.set_data(data)
        self._inspector_dock.set_data(data)
        self._search_dock.set_data(data)
        self._summary_dock.update_summary(data)

        self._update_estimated_count()
        self._update_recent_menu()
        self._settings.setValue("lastDir", str(Path(self._dss_path).parent))
        self._busxy_action.setEnabled(True)

    def _on_load_error(self, error_msg: str):
        self._progress.setVisible(False)
        self._messages_dock.add_message(f"[ERROR] {error_msg}")
        QMessageBox.critical(self, "Load Error",
                             f"Failed to load circuit:\n{error_msg}")
        self._status.showMessage("Load failed", 5000)

    def _on_element_selected(self, elem):
        self._inspector_dock.show_element(elem)
        self._coord_status.setText(f"Selected: {getattr(elem, 'full_name', getattr(elem, 'name', ''))}")

    def _on_element_selected_from_tree(self, elem):
        self._view.center_on_element(elem)
        self._inspector_dock.show_element(elem)

    def _on_element_toggled(self, name: str, visible: bool):
        if "." in name:
            self._scene.set_element_visible(name, visible)
        else:
            self._scene.toggle_class(name, visible)

    def _on_layers_filter_toggle(self, mode: str):
        if mode == "manual":
            # Filter is off — show all layers on the diagram
            self._scene.set_layer_visibility_all(True)
        else:
            # Filter is on — hide layers not checked in the tree
            pass

    def _on_layer_toggled(self, class_name: str, visible: bool):
        self._scene.toggle_class(class_name, visible)

    def _on_toggle_all_layers(self, visible: bool):
        self._scene.set_layer_visibility_all(visible)
        self._layers_dock.set_all_visible(visible)

    def _on_layer_visibility_changed(self, class_name: str, visible: bool):
        if self._layers_dock:
            self._layers_dock.set_layer_visible(class_name, visible)

    def _on_element_found(self, elem):
        self._view.centerOn(self._scene.center_on_element(elem))
        self._inspector_dock.show_element(elem)
        self._search_dock.select_element(elem)

    def _on_cursor_pos(self, x: float, y: float):
        self._coord_status.setText(f"Scene: {x:.1f}, {y:.1f}")

    def _update_estimated_count(self):
        if self._data:
            est_count = sum(1 for b in self._data.buses if b.is_estimated)
            total = len(self._data.buses)
            self._est_status.setText(f"Est: {est_count}/{total}")

    def _load_bus_coords(self):
        if not self._data:
            return
        path, _ = QFileDialog.getOpenFileName(
            self, "Load Bus Coordinates", "",
            "CSV Files (*.csv);;All Files (*.*)"
        )
        if path:
            busxy = load_busxy_csv(path)
            self._coords.update(busxy)
            self._scene.set_circuit(self._data, self._coords)
            self._view.fit_to_window()
            self.statusBar().showMessage(f"Loaded {len(busxy)} coordinates", 3000)
            self._update_estimated_count()

    def _export_loaded_data(self):
        if not self._data:
            return
        default_name = f"{Path(self._dss_path).stem}_loaded_data.json"
        path, _ = QFileDialog.getSaveFileName(
            self, "Export Loaded Feeder Data", default_name,
            "JSON files (*.json);;All files (*.*)"
        )
        if not path:
            return
        try:
            write_circuit_export(self._data, path, self._dss_path, self._coords)
        except Exception as exc:
            QMessageBox.critical(self, "Export Failed", f"Could not export loaded data:\n{exc}")
            return
        self._status.showMessage(f"Exported loaded feeder data to {Path(path).name}", 5000)

    def _set_layout(self, mode: str):
        if not self._data:
            return
        from core.layout import compute_layout
        if mode == "geographic":
            self._coords = compute_layout(self._data, "geographic", Path(self._dss_path).parent)
            self._status.showMessage("Using Geographic layout", 2000)
        else:
            self._coords = compute_layout(self._data, "auto")
            self._status.showMessage("Using Auto layout", 2000)
        self._scene.set_circuit(self._data, self._coords)
        self._view.fit_to_window()
        self._update_estimated_count()

    def _resolove(self):
        self._solve_circuit()

    def _solve_circuit(self):
        if not self._dss_path or not self._session.is_loaded:
            return
        self._status.showMessage("Solving...")
        self._solve_action.setEnabled(False)
        self._solve_status.setText("Solving...")
        self._solve_status_bar.setText("Solving...")
        self._solve_status_bar.setStyleSheet("color: #000000;")

        self._solve_thread = CircuitSolver(self._session)
        self._solve_thread.finished.connect(self._on_circuit_solved)
        self._solve_thread.error.connect(self._on_solve_error)
        self._solve_thread.start()

    def _on_circuit_solved(self, data: CircuitData, coords: dict):
        self._data = data
        self._coords = coords
        self._solve_action.setEnabled(True)
        self._update_solve_labels(data)
        self._scene.set_circuit(data, coords)
        self._summary_dock.update_summary(data)
        self._status.showMessage("Solve complete", 3000)
        # Start the animated power-flow arrows after a successful solve.
        self._scene.start_flow_animation()

    def _on_solve_error(self, error_msg: str):
        self._solve_action.setEnabled(True)
        self._solve_status.setText("Solve failed")
        self._solve_status_bar.setText("SOLVE FAILED")
        self._solve_status_bar.setStyleSheet("color: #E74C3C;")
        self._messages_dock.add_message(f"[SOLVE ERROR] {error_msg}")
        QMessageBox.critical(self, "Solve Error", f"Failed to solve circuit:\n{error_msg}")
        self._status.showMessage("Solve failed", 5000)

    def _on_ai_circuit_state_changed(self, tool_name: str):
        if not self._session.is_loaded:
            return
        data = self._session.get_data()
        coords = dict(self._session.resolved_coordinates)
        if tool_name in ("load_circuit", "load_solve_getvoltages"):
            # The combo tool loads too - it was missing here, so an AI-driven
            # load never refreshed the diagram/tree (pre-existing gap).
            self._dss_path = self._session.dss_path
            self._on_circuit_loaded(data, coords)
            if self._session.is_solved:
                self._on_circuit_solved(data, coords)
        elif tool_name in ("solve_powerflow", "mitigate_overvoltage", "run_skill"):
            # One render path for every post-tool refresh: scene, tree,
            # inspector (which re-shows the selected element from fresh
            # data), search, summary and the solve-status labels. fit=False
            # keeps the user's zoom - a value change should not re-frame the
            # view. The worker has already refreshed the snapshot for a
            # mitigation, so get_data() above is live.
            self._refresh_from_session(fit=False)

    def _update_solve_labels(self, data: CircuitData):
        converged = data.solution.get("converged", False)
        self._solve_status.setText("Converged" if converged else "Did not converge")
        self._solve_status_bar.setText("Converged" if converged else "NOT CONVERGED")
        self._solve_status_bar.setStyleSheet(
            "color: #27AE60;" if converged else "color: #E74C3C;"
        )

    def _refresh_from_session(self, fit: bool = True):
        if not self._session.is_loaded:
            return
        self._data = self._session.get_data()
        self._coords = dict(self._session.resolved_coordinates)
        self._update_solve_labels(self._data)
        self._scene.set_circuit(self._data, self._coords)
        if fit:
            self._view.fit_to_window()
        self._tree_dock.set_data(self._data)
        self._inspector_dock.set_data(self._data)
        self._search_dock.set_data(self._data)
        self._summary_dock.update_summary(self._data)
        if self._session.is_solved:
            self._scene.start_flow_animation()

    def _reset_layout(self):
        """Reset all dock panels to default positions and make them visible."""
        self.removeDockWidget(self._layers_dock)
        self.removeDockWidget(self._tree_dock)
        self.removeDockWidget(self._inspector_dock)
        self.removeDockWidget(self._search_dock)
        self.removeDockWidget(self._summary_dock)
        self.removeDockWidget(self._messages_dock)
        self.removeDockWidget(self._ai_dock)

        self._layers_dock.setFloating(False)
        self._tree_dock.setFloating(False)
        self._inspector_dock.setFloating(False)
        self._search_dock.setFloating(False)
        self._summary_dock.setFloating(False)
        self._messages_dock.setFloating(False)
        self._ai_dock.setFloating(False)

        self.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, self._layers_dock)
        self.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, self._tree_dock)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self._inspector_dock)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self._search_dock)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self._ai_dock)
        self.tabifyDockWidget(self._inspector_dock, self._ai_dock)
        self._ai_dock.raise_()
        self.addDockWidget(Qt.DockWidgetArea.BottomDockWidgetArea, self._summary_dock)
        self.addDockWidget(Qt.DockWidgetArea.BottomDockWidgetArea, self._messages_dock)
        self.tabifyDockWidget(self._summary_dock, self._messages_dock)
        self._summary_dock.raise_()

        for dock, action in zip(
            [self._layers_dock, self._tree_dock, self._inspector_dock, self._search_dock,
             self._summary_dock, self._messages_dock, self._ai_dock],
            self._panel_actions
        ):
            dock.setVisible(True)
            action.setChecked(True)

        self.statusBar().showMessage("Window layout reset", 2000)

    def _fit_to_window(self):
        self._view.fit_to_window()

    def _update_recent_menu(self):
        self._recent_menu.clear()
        for path in self._recent_files[:10]:
            action = self._recent_menu.addAction(Path(path).name)
            action.setToolTip(path)
            action.triggered.connect(lambda _, p=path: self._load_circuit(p))

    def _load_recent_files(self):
        self._recent_files = self._settings.value("recentFiles", [])
        if isinstance(self._recent_files, str):
            self._recent_files = [self._recent_files] if self._recent_files else []

    def _add_to_recent(self, path: str):
        if path in self._recent_files:
            self._recent_files.remove(path)
        self._recent_files.insert(0, path)
        self._recent_files = self._recent_files[:10]
        self._settings.setValue("recentFiles", self._recent_files)
        self._update_recent_menu()

    def _show_about(self):
        QMessageBox.about(self, "About",
                          "Circuit Viewer\n"
                          "A desktop OpenDSS circuit viewer built with PySide6.\n\n"
                          "Uses opendssdirect.py to load and solve circuits.\n"
                          "Drag-and-drop .dss files onto the window to open them.")

    def closeEvent(self, event):
        self._settings.setValue("windowSize", self.size())
        self._settings.setValue("windowPos", self.pos())
        # The only app-shutdown hook: nothing else in the codebase closes this
        # window (_reset_layout() only re-parents docks, main.py has no quit()).
        # Best-effort release of the resident Ollama model - whatever the dock's
        # selector currently holds (DEFAULT_MODEL only if nothing was ever
        # selected), so the model actually in use is the one unloaded. Since 5d
        # added the selector, unloading a hardcoded name would leave the real
        # resident model until its keep_alive lease expires. unload_model() is
        # fire-and-forget by contract - full try/except and a 3 s
        # LIFECYCLE_TIMEOUT live in tools/ollama_utils.py - so a dead or busy
        # Ollama cannot delay quit. A hard kill skips this path and the model
        # expires on its keep_alive lease instead.
        unload_model(self._ai_dock.selected_model)
        super().closeEvent(event)

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            url = event.mimeData().urls()[0]
            if url.toLocalFile().endswith(".dss"):
                event.acceptProposedAction()

    def dropEvent(self, event):
        urls = event.mimeData().urls()
        if urls:
            path = urls[0].toLocalFile()
            if path.endswith(".dss"):
                self._load_circuit(path)
                self._add_to_recent(path)

    def export_screenshot(self, path: str) -> bool:
        """Export current view as a PNG screenshot."""
        try:
            from PySide6.QtGui import QPixmap
            pixmap = self._view.grab()
            return pixmap.save(path, "PNG")
        except Exception:
            return False

    def export_svg(self, path: str) -> bool:
        """Export current scene as an SVG file."""
        try:
            from PySide6.QtSvg import QSvgGenerator
            from PySide6.QtGui import QPainter
            generator = QSvgGenerator()
            generator.setFileName(path)
            generator.setSize(self._view.viewport().size())
            generator.setViewBox(self._view.scene().sceneRect())
            generator.setTitle("Circuit Viewer Export")
            p = QPainter(generator)
            self._view.scene().render(p)
            p.end()
            return True
        except Exception:
            return False


def _friendly_name(cls: str) -> str:
    names = {
        "Bus": "Buses",
        "Switch": "Switches",
        "Line": "Lines",
        "Transformer": "Transformers",
        "Load": "Loads",
        "Capacitor": "Capacitors",
        "RegControl": "Regulators",
        "Vsource": "Voltage Sources",
        "Isource": "Current Sources",
        "Generator": "Generators",
        "PVSystem": "PV Systems",
        "Storage": "Storage",
        "Reactor": "Reactors",
        "Fuse": "Fuses",
        "Recloser": "Reclosers",
        "Relay": "Relays",
        "EnergyMeter": "Energy Meters",
        "Monitor": "Monitors",
    }
    return names.get(cls, cls + "s")
