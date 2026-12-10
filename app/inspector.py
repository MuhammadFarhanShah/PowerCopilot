"""
app/inspector.py — Property inspector dock showing element properties and results.

Fixes:
- Per-terminal per-phase results (current magnitude/angle, power, voltage)
- Sorting disabled during population
- Show/Hide internal OpenDSS properties
- "Desc" column: one-sentence description of every property/bus row
  (see core/property_docs.py; the same attribute always reads the same)
"""
from __future__ import annotations

from PySide6.QtWidgets import (
    QDockWidget, QWidget, QVBoxLayout, QTableWidget, QTableWidgetItem,
    QLabel, QFormLayout, QCheckBox, QHeaderView,
)
from PySide6.QtCore import Qt
from PySide6.QtGui import QFont

from core.models import CircuitData, ElementInfo, BusInfo
from core.property_docs import describe_bus_property, describe_property
from core.results import get_per_element_results, get_bus_results


# User-relevant properties per element class (always shown).
# Everything else is considered "hidden" (OpenDSS internal/computed).
USER_RELEVANT_PROPS: dict[str, set[str]] = {
    "Vsource": {
        "BasekV", "Bus1", "Bus2", "Angle", "MVASC3", "MVASC1",
        "X1R1", "X0R0", "Phases", "pu", "Frequency", "Model",
    },
    "Transformer": {
        "Phases", "Windings", "Wdg", "Bus", "Conn", "Conns",
        "kV", "kVs", "kVA", "kVAs", "Tap", "Taps",
        "%R", "%Rs", "%LoadLoss", "%NoLoadLoss",
        "XHL", "XHT", "XLT", "X12", "X13", "X23",
        "RNeut", "XNeut", "Bank", "XfmrCode",
        "Core", "Thermal", "LeadLag", "Sub", "SubName",
        "MaxTap", "MinTap", "NumTaps",
    },
    "RegControl": {
        "Transformer", "Winding", "VReg", "Band",
        "PTRatio", "CTPrim", "R", "X",
        "Delay", "Reversible", "RevVReg", "RevBand",
        "TapDelay", "TapWinding", "VLimit", "PTPhase",
        "MaxTapChange", "InverseTime", "RemotePTRatio",
        "RevThreshold", "RevDelay", "RevNeutral",
        "LDC_Z", "Rev_Z", "Cogen", "EventLog", "DebugTrace",
    },
    "Load": {
        "Bus1", "Phases", "Conn", "kV", "kW", "kvar", "PF",
        "Model", "Status", "Class", "VMinpu", "VMaxpu",
        "kVA", "AllocationFactor", "CVRWatts", "CVRVars",
        "Daily", "Duty", "Yearly", "Growth", "Spectrum",
    },
    "Capacitor": {
        "Bus1", "Bus2", "Phases", "Conn", "kV", "kvar",
        "NumSteps", "States",
    },
    "Line": {
        "Bus1", "Bus2", "LineCode", "Length", "Units",
        "Phases", "R1", "X1", "R0", "X0", "C1", "C0",
        "RMatrix", "XMatrix", "CMatrix",
        "Switch", "Geometry", "Spacing", "Wires",
        "EarthModel", "LineType", "NormAmps", "EmergAmps",
        "Ratings", "Rg", "Xg", "rho",
    },
    "Switch": {
        "Bus1", "Bus2", "Phases", "R1", "X1", "R0", "X0",
    },
    "Reactor": {
        "Bus1", "Bus2", "Phases", "Conn", "kV", "kvar",
        "R", "X",
    },
    "Generator": {
        "Bus1", "Phases", "Conn", "kV", "kW", "PF",
        "Model", "Status",
    },
    "PVSystem": {
        "Bus1", "Phases", "Conn", "kV", "kW", "PF",
        "kva", "Pmpp", "Vmppt", "Irrad", "Temperature",
    },
    "Storage": {
        "Bus1", "Phases", "Conn", "kV", "kW", "kWh",
        "kWhrated", "%Stored", "%EffCharge", "%EffDischarge",
    },
    "Fuse": {
        "Bus1", "Bus2", "Phases", "Curve", "RatedCurrent",
    },
    "Recloser": {
        "Bus1", "Bus2", "Phases", "Curve", "RatedCurrent",
        "Shots", "RecloseIntervals",
    },
    "Relay": {
        "Bus1", "Bus2", "Phases", "MonitoredObj", "MonitoredTerm",
    },
    "EnergyMeter": {
        "Bus1", "Phases",
    },
    "Monitor": {
        "Element", "Terminal", "Mode",
    },
    "Isource": {
        "Bus1", "Phases", "Conn", "Amps", "Angle",
    },
}


def _is_user_relevant(class_name: str, prop_name: str) -> bool:
    """Check if a property is user-relevant for the given element class."""
    relevant = USER_RELEVANT_PROPS.get(class_name)
    if relevant is None:
        # Unknown class: show common ones, hide the rest
        common = {"Bus1", "Bus2", "Phases", "Conn", "kV", "kW", "kvar", "PF", "Model", "Status"}
        return prop_name in common
    return prop_name in relevant


class InspectorDock(QDockWidget):
    def __init__(self):
        super().__init__("Inspector")
        self.setObjectName("inspector_dock")
        self._data: CircuitData | None = None
        self._current_element = None
        self._show_hidden = False

        content = QWidget()
        layout = QVBoxLayout(content)

        self._title = QLabel("Inspector")
        self._title.setStyleSheet("font-size: 14px; font-weight: bold; margin-bottom: 8px;")
        layout.addWidget(self._title)

        self._name_label = QLabel("-")
        self._name_label.setStyleSheet("font-weight: bold; color: #000000;")
        layout.addWidget(self._name_label)

        self._class_label = QLabel("-")
        self._class_label.setStyleSheet("font-size: 10px; color: #000000;")
        layout.addWidget(self._class_label)

        self._coords_label = QLabel("-")
        self._coords_label.setStyleSheet("font-size: 10px; color: #000000;")
        layout.addWidget(self._coords_label)

        # Show Hidden checkbox
        self._show_hidden_cb = QCheckBox("Show Hidden (OpenDSS internal)")
        self._show_hidden_cb.setChecked(False)
        self._show_hidden_cb.toggled.connect(self._on_show_hidden_toggled)
        layout.addWidget(self._show_hidden_cb)

        layout.addLayout(QFormLayout())

        self._props_table = QTableWidget()
        self._props_table.setColumnCount(3)
        self._props_table.setHorizontalHeaderLabels(["Property", "Value", "Desc"])
        self._props_table.setAlternatingRowColors(True)
        self._props_table.setSortingEnabled(False)
        self._props_table.setWordWrap(False)
        header = self._props_table.horizontalHeader()
        header.setMinimumSectionSize(90)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        layout.addWidget(QLabel("Properties"))
        layout.addWidget(self._props_table)

        self._results_title = QLabel("Results")
        self._results_title.setStyleSheet("font-size: 11px; font-weight: bold; margin-top: 8px;")
        layout.addWidget(self._results_title)

        self._results_table = QTableWidget()
        self._results_table.setColumnCount(4)
        self._results_table.setHorizontalHeaderLabels(["Terminal", "Phase", "Value", "Angle"])
        self._results_table.setAlternatingRowColors(True)
        self._results_table.setWordWrap(False)
        self._results_table.setSortingEnabled(False)
        header2 = self._results_table.horizontalHeader()
        header2.setStretchLastSection(True)
        layout.addWidget(self._results_table)

        layout.addStretch()
        self.setWidget(content)

    def set_data(self, data: CircuitData):
        self._data = data
        # Re-show the selected element/bus from the FRESH data so an
        # in-memory mutation (e.g. run_skill/overvoltage_mitigation changing a regulator
        # tap) updates the table without a re-click - the old object was a
        # load-time snapshot. If it vanished from the snapshot, clear.
        if self._current_element is None:
            return
        fresh = None
        if isinstance(self._current_element, BusInfo):
            fresh = next(
                (b for b in data.buses if b.name == self._current_element.name),
                None,
            )
        else:
            fresh = next(
                (e for e in data.elements
                 if e.full_name == self._current_element.full_name),
                None,
            )
        if fresh is not None:
            self.show_element(fresh)
        else:
            self.clear()

    def show_element(self, elem: ElementInfo | BusInfo):
        self._current_element = elem
        if isinstance(elem, BusInfo):
            self._name_label.setText(elem.name)
            self._class_label.setText("Bus")
            self._coords_label.setText(f"X: {elem.x:.4f}, Y: {elem.y:.4f} | "
                                        f"Estimated: {'Yes' if elem.is_estimated else 'No'}")
            self._populate_bus_properties(elem)
        else:
            self._name_label.setText(elem.full_name)
            self._class_label.setText(elem.class_name)
            self._coords_label.setText(f"Bus1: {elem.bus1} | Bus2: {elem.bus2}")
            self._populate_element_properties(elem)

    def _on_show_hidden_toggled(self, checked: bool):
        self._show_hidden = checked
        if self._current_element is not None:
            if isinstance(self._current_element, BusInfo):
                self._populate_bus_properties(self._current_element)
            else:
                self._populate_element_properties(self._current_element)

    def _fill_props_table(self, rows: list[tuple[str, str, str]]) -> None:
        """Populate the properties table with (Property, Value, Desc) rows."""
        self._props_table.setSortingEnabled(False)
        self._props_table.setRowCount(len(rows))
        for i, (key, value, desc) in enumerate(rows):
            self._props_table.setItem(i, 0, QTableWidgetItem(key))
            self._props_table.setItem(i, 1, QTableWidgetItem(value))
            desc_item = QTableWidgetItem(desc)
            if desc:
                desc_item.setToolTip(desc)
            self._props_table.setItem(i, 2, desc_item)
        self._props_table.setSortingEnabled(False)

    def _populate_bus_properties(self, bus: BusInfo):
        props = [
            ("Bus", bus.name),
            ("X", f"{bus.x:.4f}"),
            ("Y", f"{bus.y:.4f}"),
            ("Coordinate Defined", "Yes" if bus.coorddefined else "No"),
            ("Estimated Position", "Yes" if bus.is_estimated else "No"),
            ("KV Base", f"{bus.kv_base:.2f}" if bus.kv_base else "N/A"),
            ("Nodes", ", ".join(str(n) for n in bus.nodes)),
            ("Num Nodes", str(bus.num_nodes)),
            ("Voltage (avg) pu", f"{bus.voltage_pu_avg:.4f}"),
            ("Voltage (worst) pu", f"{bus.voltage_pu_display:.4f}"),
            ("Load (total) kW", f"{bus.kw:.1f}"),
            ("Load (total) kvar", f"{bus.kvar:.1f}"),
        ]
        # The per-node rows. A bus's results are per NODE, and the node number
        # is what says which phase a number belongs to: bus 645 has nodes 2
        # and 3, so its two columns are phases B and C, not A and B.
        nodes = list(getattr(bus, "phase_nodes", ()) or ())
        for i, v in enumerate(bus.voltage_pu_per_phase):
            node = nodes[i] if i < len(nodes) else i + 1
            props.append((f"Voltage node {node} pu", f"{v:.4f}"))
        for i, angle in enumerate(getattr(bus, "voltage_angle_per_phase", ()) or ()):
            node = nodes[i] if i < len(nodes) else i + 1
            props.append((f"Angle node {node} deg", f"{angle:.1f}"))
        for i, current in enumerate(getattr(bus, "bus_current_mag_per_phase", ()) or ()):
            node = nodes[i] if i < len(nodes) else i + 1
            props.append((f"Current node {node} A", f"{current:.1f}"))
        for i, current in enumerate(getattr(bus, "load_current_mag_per_phase", ()) or ()):
            node = nodes[i] if i < len(nodes) else i + 1
            props.append((f"Load current node {node} A", f"{current:.1f}"))
        for i, kw in enumerate(getattr(bus, "kw_per_phase", ()) or ()):
            node = nodes[i] if i < len(nodes) else i + 1
            props.append((f"Load node {node} kW", f"{kw:.1f}"))
        for i, kvar in enumerate(getattr(bus, "kvar_per_phase", ()) or ()):
            node = nodes[i] if i < len(nodes) else i + 1
            props.append((f"Load node {node} kvar", f"{kvar:.1f}"))

        rows = [(key, str(val), describe_bus_property(key)) for key, val in props]
        self._fill_props_table(rows)

        self._results_table.setRowCount(0)

    def _populate_element_properties(self, elem: ElementInfo):
        all_props = sorted(elem.properties.items())
        if self._show_hidden:
            filtered = all_props
        else:
            filtered = [(k, v) for k, v in all_props if _is_user_relevant(elem.class_name, k)]

        rows = []
        for key, val in filtered:
            display_val = str(val)
            if len(display_val) > 80:
                display_val = display_val[:77] + "..."
            rows.append((key, display_val, describe_property(elem.class_name, key)))
        self._fill_props_table(rows)

        try:
            results = get_per_element_results(elem.full_name)
            result_rows = []
            currents = results.get("currents", [])
            powers = results.get("powers", [])
            voltages = results.get("voltages", [])

            if currents and powers:
                # `currents` and `powers` are FLAT complex pairs: real at 2k, imaginary
                # at 2k+1. A terminal with N phases occupies 2*N entries, so terminal t
                # / phase p sits at 2 * (t * N + p).
                #
                # Two things were wrong here. `len(currents) // 2` counted CONDUCTORS
                # and called them terminals. And the row guard `p == 0 or p ==
                # num_phases` can never satisfy its second half, because p runs
                # 0..N-1 - so only Phase 1 was ever shown for a multi-phase element.
                num_phases = elem.phases if elem.phases > 0 else 3
                terminals = len(currents) // (2 * num_phases)
                for t in range(max(terminals, 0)):
                    for p in range(num_phases):
                        idx = 2 * (t * num_phases + p)
                        if idx + 1 >= len(currents):
                            continue
                        try:
                            mag = math.hypot(currents[idx], currents[idx + 1])
                            angle = math.degrees(math.atan2(currents[idx + 1], currents[idx]))
                            p_kw = powers[idx] if idx < len(powers) else 0.0
                            result_rows.append((f"T{t+1}", f"Phase {p+1}",
                                                f"{mag:.2f} A / {p_kw:.1f} kW", f"{angle:.1f} deg"))
                        except (IndexError, ValueError, TypeError):
                            continue

            if not result_rows:
                if currents:
                    for i in range(0, len(currents) - 1, 2):
                        mag = math.sqrt(currents[i] ** 2 + currents[i + 1] ** 2)
                        angle = math.degrees(math.atan2(currents[i + 1], currents[i]))
                        result_rows.append((f"Term {(i//2)+1}", f"P{(i//2)+1}", f"{mag:.2f} A", f"{angle:.1f}°"))
                if powers:
                    for i in range(0, len(powers) - 1, 2):
                        term = (i // 2) + 1
                        phase_idx = i // 2
                        result_rows.append((f"T{term}", f"P{phase_idx+1}",
                                              f"{powers[i]:.1f} kW", f"{powers[i+1]:.1f} kvar"))

            self._results_table.setRowCount(len(result_rows))
            for i, (term, phase, val, angle) in enumerate(result_rows):
                self._results_table.setItem(i, 0, QTableWidgetItem(term))
                self._results_table.setItem(i, 1, QTableWidgetItem(phase))
                self._results_table.setItem(i, 2, QTableWidgetItem(val))
                self._results_table.setItem(i, 3, QTableWidgetItem(str(angle)))
        except Exception:
            self._results_table.setRowCount(0)

    def clear(self):
        self._current_element = None
        self._name_label.setText("-")
        self._class_label.setText("-")
        self._coords_label.setText("-")
        self._props_table.setRowCount(0)
        self._results_table.setRowCount(0)


import math
