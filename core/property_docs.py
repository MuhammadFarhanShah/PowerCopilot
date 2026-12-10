"""
core/property_docs.py — One-sentence descriptions of OpenDSS element properties.

The inspector shows one row per property; this module supplies the short text
shown in the "Desc" column.

Design rules
------------
* Descriptions are keyed by property NAME, case-insensitive and ignoring spaces,
  underscores and hyphens, so the same attribute always shows the same sentence
  no matter which element class it appears on.
* ``CLASS_PROPERTY_DESCRIPTIONS`` holds the few names whose meaning genuinely
  depends on the class (kV, kVA, R, X, R1/X1, Model, Bus, ...) and wins over the
  generic map.
* ``PROPERTY_PATTERNS`` covers rows whose name is generated (for example the
  per-phase bus voltages) and would otherwise never match a fixed key.
* Wording follows the official OpenDSS property help so the sentence matches how
  the solver actually interprets the value.

No Qt imports: the module is importable by tests and by the frozen executable.
"""
from __future__ import annotations

import re

__all__ = [
    "PROPERTY_DESCRIPTIONS",
    "CLASS_PROPERTY_DESCRIPTIONS",
    "BUS_PROPERTY_DESCRIPTIONS",
    "PROPERTY_PATTERNS",
    "BUS_PROPERTY_PATTERNS",
    "normalise",
    "describe_property",
    "describe_bus_property",
]


def normalise(name: str) -> str:
    """Reduce a property name to its lookup key (case/space/underscore free)."""
    return re.sub(r"[\s_\-]+", "", str(name or "")).casefold()


#: Generic description per property name. Keys are matched through ``normalise``.
PROPERTY_DESCRIPTIONS: dict[str, str] = {
    # --- common element properties -------------------------------------------
    "Bus": "Bus the element connects to, optionally with the node list (for example 632.1.2.3).",
    "Bus1": "Bus and optional node list that the element's first terminal connects to.",
    "Bus2": "Bus and optional node list that the element's second terminal connects to.",
    "Buses": "Bus connection of every winding, given as one array in winding order.",
    "Phases": "Number of phases the element is modelled with.",
    "Conn": "Connection of the element: wye (LN) or delta (LL).",
    "Conns": "Connection type of every winding, given as one array in winding order.",
    "kV": "Nominal line-to-line voltage rating of the element in kV.",
    "kVs": "Rated voltage of every winding in kV, given as one array.",
    "kVA": "Rated apparent power of the element in kVA.",
    "kVAs": "Rated apparent power of every winding in kVA, given as one array.",
    "kW": "Active power of the element in kW.",
    "kvar": "Reactive power of the element in kvar.",
    "PF": "Power factor of the element; a negative value means leading.",
    "Model": "Model code that selects how the element behaves in the power flow.",
    "Status": "Run status of the element: Variable (multipliers apply), Fixed, or Exempt.",
    "Class": "User-defined integer used to group elements in reports; not used internally.",
    "Angle": "Phase angle of the first phase in degrees.",
    "Amps": "Magnitude of the injected current in amperes.",
    "Frequency": "Operating frequency of the source in Hz; defaults to the system base frequency.",
    "BaseFreq": "Base frequency in Hz that the element's impedance and rating values are defined at.",
    "Enabled": "Whether the element is enabled (Yes) or bypassed (No) in the power flow.",
    "Like": "Name of another element of the same class whose values are copied as defaults at creation.",
    "Daily": "Daily-mode LOADSHAPE name that scales the element in 24-hour simulations.",
    "Yearly": "Yearly-mode LOADSHAPE name that scales the element over the year; repeats the daily shape.",
    "Duty": "Dutycycle-mode LOADSHAPE name used when solving short duty-cycle intervals.",
    "Growth": "GrowthShape name that scales the element year by year.",
    "Spectrum": "Name of the harmonic spectrum applied to this element in harmonic solutions.",
    "R": "Series resistance of the element in ohms.",
    "X": "Series reactance of the element in ohms.",
    "Resistance": "Series resistance of the element in ohms.",
    "Reactance": "Series reactance of the element in ohms.",
    # --- cable / line construction data --------------------------------------
    "Length": "Physical length of the line, expressed in the units given by the Units property.",
    "Units": "Length units used by this line: none, mi, kft, km, m, ft, in, or cm.",
    "LineCode": "Name of a LineCode definition that supplies this line's impedance and capacitance matrices.",
    "LineType": "User-defined line type code (OH, UG, SWT_*, BUSBAR) used for reporting and graphics.",
    "Geometry": "Name of a LineGeometry definition that supplies conductor positions for line constants.",
    "Spacing": "Name of a LineSpacing definition used together with Wires for overhead line constants.",
    "Wires": "Array of WireData names for the conductors, used with Spacing for overhead line constants.",
    "EarthModel": "Earth-return model used for line constants: Carson, FullCarson, or Deri.",
    "rho": "Earth resistivity in ohm-metres used to compute the earth-return correction.",
    "Rg": "Carson earth-return resistance per unit length at base frequency.",
    "Xg": "Carson earth-return reactance per unit length at base frequency.",
    "CNCables": "Array of CNData concentric-neutral cable names used with Spacing for cable line constants.",
    "TSCables": "Array of TSData tape-shielded cable names used with Spacing for cable line constants.",
    "Switch": "Yes if the line is a switch: OpenDSS applies negligible impedance and the viewer draws a switch.",
    "is_open": "Whether this switch element is currently open at one of its terminals.",
    # --- line sequence and matrix impedances --------------------------------
    "R1": "Positive-sequence series resistance in ohms per unit length.",
    "X1": "Positive-sequence series reactance in ohms per unit length.",
    "R0": "Zero-sequence series resistance in ohms per unit length.",
    "X0": "Zero-sequence series reactance in ohms per unit length.",
    "C1": "Positive-sequence shunt capacitance in nF per unit length, the source of charging current.",
    "C0": "Zero-sequence shunt capacitance in nF per unit length.",
    "B1": "Alternate way to give the positive-sequence shunt susceptance in microsiemens per unit length.",
    "B0": "Alternate way to give the zero-sequence shunt susceptance in microsiemens per unit length.",
    "RMatrix": "Lower-triangle series resistance matrix in ohms per unit length for unbalanced line models.",
    "XMatrix": "Lower-triangle series reactance matrix in ohms per unit length for unbalanced line models.",
    "CMatrix": "Lower-triangle nodal capacitance matrix; microfarads for capacitors, nF per unit length for lines.",
    # --- ratings and reliability --------------------------------------------
    "NormAmps": "Normal continuous current rating in amperes, used for loading reports.",
    "EmergAmps": "Emergency (short-term) current rating in amperes, used for loading reports.",
    "Ratings": "Array of seasonal current ratings in amperes, used when Seasons is greater than one.",
    "Seasons": "Number of seasonal ratings supplied in the Ratings array.",
    "FaultRate": "Expected failures per year (per unit length for lines), used for reliability statistics.",
    "pctPerm": "Percentage of faults that become permanent rather than temporary, used for reliability statistics.",
    "Repair": "Average repair time in hours, used for reliability statistics.",
    # --- transformer ----------------------------------------------------------
    "Windings": "Number of windings (2 or 3) on the transformer, which is also its number of terminals.",
    "Wdg": "Number of the winding whose properties (Bus, Conn, kV, kVA, Tap, %R) are being set.",
    "Tap": "Per-unit tap position of the winding selected by the Wdg property.",
    "Taps": "Per-unit tap position of every winding, given as one array.",
    "%R": "Winding resistance as a percentage of the winding impedance base; half of the total for a 2-winding unit.",
    "%Rs": "Winding resistance in percent for every winding, given as one array.",
    "%LoadLoss": "Load (copper) loss at full load as a percentage of rated load, used to derive winding resistances.",
    "%NoLoadLoss": "No-load (core) loss at rated voltage as a percentage of rated load.",
    "%IMag": "Magnetising current as a percentage of rated winding current.",
    "XHL": "Leakage reactance between windings 1 and 2 in percent, on the kVA base of winding 1.",
    "XHT": "Leakage reactance between winding 1 and winding 3 in percent, on the kVA base of winding 1.",
    "XLT": "Leakage reactance between winding 2 and winding 3 in percent, on the kVA base of winding 1.",
    "X12": "Percent leakage reactance from winding 1 to winding 2; an alternative to XHL.",
    "X13": "Percent leakage reactance from winding 1 to winding 3; an alternative to XHT.",
    "X23": "Percent leakage reactance from winding 2 to winding 3; an alternative to XLT.",
    "XSCArray": "Percent leakage reactance between every pair of windings, given as one array.",
    "XRConst": "Yes if the X/R ratio is held constant when impedances are scaled for harmonic studies.",
    "RNeut": "Neutral resistance of each wye winding in ohms; a negative value leaves the neutral floating.",
    "XNeut": "Neutral reactance of each wye winding in ohms; may be positive or negative.",
    "Thermal": "Thermal time constant of the transformer in hours, typically about 2.",
    "n": "IEEE C57 thermal model exponent n, typically 0.8.",
    "m": "IEEE C57 thermal model exponent m, typically 0.9 to 1.0.",
    "FLRise": "Winding temperature rise above ambient at full load, in degrees C.",
    "HSRise": "Hot-spot temperature rise above ambient, in degrees C.",
    "NormHkVA": "Normal maximum kVA rating of winding 1, used for transformer loading reports.",
    "EmergHkVA": "Emergency (contingency) kVA rating of winding 1, used for loading reports.",
    "LeadLag": "Lead or lag of the delta winding relative to the wye winding (Lead, Lag, ANSI or Euro).",
    "Sub": "Yes if this transformer is flagged as a substation transformer for reports and plots.",
    "SubName": "Name of the substation this transformer belongs to, printed on plots.",
    "MaxTap": "Largest per-unit tap position allowed on the tap changer.",
    "MinTap": "Smallest per-unit tap position allowed on the tap changer.",
    "NumTaps": "Number of discrete tap positions available between MinTap and MaxTap.",
    "Bank": "Name of the regulator bank this transformer belongs to, so banked regulators move together.",
    "XfmrCode": "Name of an XfmrCode definition that supplies this transformer's impedance data.",
    "Core": "Core construction type (shell, 3-leg, 5-leg, 1-phase) used for GIC analysis.",
    "RDCOhms": "Winding DC resistance in ohms taken from the test report, used for GIC and loss studies.",
    "WdgCurrents": "Read-only currents in each winding, ordered by phase and then by winding number.",
    "ppm_Antifloat": "Parts per million of winding rating tied to ground so a floating winding stays referenced.",
    # --- regulator control ----------------------------------------------------
    "Transformer": "Name of the transformer whose winding this regulator control operates.",
    "Winding": "Number of the transformer winding that this control regulates.",
    "VReg": "Target regulated voltage in volts that the control tries to hold at the controlled winding.",
    "Band": "Voltage bandwidth in volts around VReg within which no tap change is made.",
    "PTRatio": "Ratio of the potential transformer that scales the regulated winding voltage down to control voltage.",
    "CTPrim": "Primary CT rating in amperes at which the line-drop compensator R and X settings apply.",
    "RevR": "Reverse-direction line-drop compensator R setting in volts.",
    "RevX": "Reverse-direction line-drop compensator X setting in volts.",
    "Delay": "Seconds the voltage must stay outside the band before the first tap change.",
    "TapDelay": "Seconds between successive tap changes after the first one.",
    "Reversible": "Yes if the control may also regulate when power flows in the reverse direction.",
    "RevVReg": "Target regulated voltage in volts used when regulating in the reverse direction.",
    "RevBand": "Voltage bandwidth in volts used when regulating in the reverse direction.",
    "RevThreshold": "Reverse power threshold in kW that triggers reverse-direction regulation.",
    "RevDelay": "Seconds the reverse power must exceed the threshold before the control reverses.",
    "RevNeutral": "Yes if the tap returns to neutral while regulating in reverse or in cogen mode.",
    "Rev_Z": "Reverse-direction Z setting for the Beckwith LDC_Z control option.",
    "LDC_Z": "Z setting for the Beckwith line-drop compensator option, in volts at rated control current.",
    "Cogen": "Yes to keep regulating forward with reduced settings when power reverses, as in cogeneration.",
    "TapWinding": "Number of the winding that carries the tap changer, if different from the Winding property.",
    "TapNum": "Index of the tap position the controlled winding is currently on.",
    "VLimit": "Voltage limit in volts below which tap support is suspended; zero disables the check.",
    "PTPhase": "Phase monitored by a multi-phase control, or MAX/MIN to span all phases.",
    "MaxTapChange": "Maximum number of tap steps allowed per control iteration in static control mode.",
    "InverseTime": "Yes to shorten the time delay in proportion to how far the voltage is outside the band.",
    "EventLog": "Yes to write regulator control actions to the event log.",
    "DebugTrace": "Yes to write a per-control trace file for every control iteration.",
    "RemotePTRatio": "PT ratio used to scale the remote controlled bus voltage down to control voltage.",
    "Reset": "Yes to force the regulator control back to its neutral reset state.",
    # --- load --------------------------------
    "VMinpu": "Lower per-unit voltage bound for which the load model applies; below it the load becomes constant impedance.",
    "VMaxpu": "Upper per-unit voltage bound for which the load model applies; above it the load becomes constant impedance.",
    "VMinNorm": "Per-unit voltage used as the normal lower limit when evaluating this load's service quality.",
    "VMinEmerg": "Per-unit voltage used as the emergency lower limit when evaluating this load's service quality.",
    "VLowpu": "Per-unit voltage below which the model switches to a constant-impedance (model 2) representation.",
    "XfkVA": "Rated kVA of the service transformer used to allocate this load from connected kVA.",
    "AllocationFactor": "Fraction of the connected transformer kVA allocated to this load when allocating by kVA.",
    "kWh": "Billed energy for the load during the billing period, used to derive average demand.",
    "kWhDays": "Length of the kWh billing period in days, used to compute average demand.",
    "CFactor": "Ratio of peak demand to average demand, used to convert billed kWh into peak kW.",
    "NumCust": "Number of customers served by this load.",
    "CVRWatts": "Percent reduction in active power per 1 percent voltage reduction, for Model 4 CVR studies.",
    "CVRVars": "Percent reduction in reactive power per 1 percent voltage reduction, for Model 4 CVR studies.",
    "CVRCurve": "LoadShape giving time-varying CVR watt and var factors instead of fixed CVRWatts and CVRVars.",
    "%Mean": "Mean value in percent used when randomly varying this load in Monte Carlo studies.",
    "%StdDev": "Standard deviation in percent used when randomly varying this load in Monte Carlo studies.",
    "ZIPV": "Seven ZIPV coefficients: three for real power, three for reactive power, and a per-unit cutoff voltage.",
    "%SeriesRL": "Percentage of the load represented as series R-L instead of parallel R-L in harmonic studies.",
    "RelWeight": "Relative weighting factor applied to this load in reliability calculations.",
    "puXHarm": "Per-unit series reactance of the load in harmonic studies, such as motor blocked-rotor reactance.",
    "XRHarm": "X/R ratio applied to the puXHarm series reactance in harmonic studies.",
    # --- capacitor ------------------------------------------------------------
    "NumSteps": "Number of independently switched steps in the capacitor bank.",
    "States": "Array of step states (1 = in service, 0 = out) that capacitor controls switch.",
    "Cuf": "Per-phase capacitance of each step in microfarads, used instead of kvar and kV.",
    "XL": "Per-phase series inductive reactance in ohms at base frequency, used when a step is a tuned filter.",
    "Harm": "Array of harmonic orders each capacitor step is tuned to; zero means the step is not a filter.",
    # --- voltage source -------------------------------------------------------
    "BasekV": "Base voltage of the source in kV (phase-phase, or phase-neutral for a 1-phase model).",
    "pu": "Per-unit value of the base voltage that the source is actually operating at.",
    "MVASC3": "Three-phase short-circuit capacity in MVA, used to derive the positive-sequence source impedance.",
    "MVASC1": "Single-phase short-circuit capacity in MVA, used to derive the zero-sequence source impedance.",
    "X1R1": "Positive-sequence X/R ratio of the source impedance.",
    "X0R0": "Zero-sequence X/R ratio of the source impedance.",
    "Isc3": "Three-phase short-circuit current in amperes, an alternative way to give the source impedance.",
    "Isc1": "Single-phase short-circuit current in amperes, an alternative way to give the source impedance.",
    "Z1": "Positive-sequence source impedance in ohms, entered as an [R X] pair.",
    "Z0": "Zero-sequence source impedance in ohms, entered as an [R X] pair.",
    "Z2": "Negative-sequence source impedance in ohms, entered as an [R X] pair.",
    "puZ1": "Per-unit positive-sequence source impedance on the BasekV and BaseMVA base, entered as an [R X] pair.",
    "puZ0": "Per-unit zero-sequence source impedance on the BasekV and BaseMVA base, entered as an [R X] pair.",
    "puZ2": "Per-unit negative-sequence source impedance on the BasekV and BaseMVA base, entered as an [R X] pair.",
    "BaseMVA": "Base MVA used to convert the per-unit source impedances puZ1, puZ0 and puZ2 into ohms.",
    "puZIdeal": "Very small per-unit impedance used by the Ideal source model, entered as an [R X] pair.",
    "ScanType": "Sequence held constant during harmonic solutions: positive, zero, or none.",
    "Sequence": "Symmetrical-component sequence whose phase angles are used in non-harmonic solutions.",
    # --- distributed generation and storage -----------------------------------
    "Pmpp": "Rated DC power of the PV array at standard test conditions, in kW.",
    "Vmppt": "DC voltage of the PV array at its maximum power point.",
    "Irrad": "Incident irradiance in kilowatts per square metre used by the PV model.",
    "Temperature": "Cell temperature in degrees C used to derate the PV array output.",
    "kWhrated": "Rated (nameplate) energy capacity of the storage device in kWh.",
    "%Stored": "State of charge of the storage device as a percentage of its rated kWh.",
    "%EffCharge": "Charging efficiency of the storage device, in percent.",
    "%EffDischarge": "Discharging efficiency of the storage device, in percent.",
    # --- protection, control and measurement ----------------------------------
    "Curve": "Name of the TCC curve that gives this device's trip time as a function of current.",
    "RatedCurrent": "Rated current of the protective device in amperes, used to scale its time-current curve.",
    "Shots": "Number of reclose attempts the recloser makes before locking out.",
    "RecloseIntervals": "Delays in seconds between successive reclosing attempts.",
    "MonitoredObj": "Name of the element that this relay monitors.",
    "MonitoredTerm": "Terminal number of the element that this relay monitors.",
    "Element": "Full name of the element that this monitor records.",
    "Terminal": "Terminal of the monitored element that the monitor samples.",
    "Mode": "Quantity the monitor records, for example voltage, current, power or tap.",
    "Action": "Action the switch control takes on its switch: open, close, or reset.",
    "Capacitor": "Name of the capacitor bank that this control switches.",
}


#: Class-specific wording for names whose meaning depends on the element class.
#: Keys are ``(class_name, property_name)``; values override the generic map.
CLASS_PROPERTY_DESCRIPTIONS: dict[tuple[str, str], str] = {
    ("Transformer", "Bus"): "Bus connection of the winding selected by the Wdg property.",
    ("Transformer", "Conn"): "Connection of the winding selected by Wdg: wye or star, delta, LN or LL.",
    ("Transformer", "kV"): "Rated voltage of the winding selected by Wdg, phase-phase for 2- and 3-phase windings.",
    ("Transformer", "kVA"): "Base kVA rating of the winding selected by Wdg; winding 1's rating defaults to the others.",
    ("Transformer", "Ratings"): "Array of seasonal kVA ratings, used when the Seasons property is greater than one.",
    ("RegControl", "Bus"): "Remote bus used as the controlled bus instead of the regulator winding and line-drop compensator.",
    ("RegControl", "R"): "Line-drop compensator R setting in volts, applied at the CTPrim current.",
    ("RegControl", "X"): "Line-drop compensator X setting in volts, applied at the CTPrim current.",
    ("RegControl", "Delay"): "Seconds the voltage must stay outside the band before the first tap change.",
    ("Load", "kV"): "Nominal 1.0 pu voltage of the load in kV; phase-phase for 2- and 3-phase, phase-neutral for wye.",
    ("Load", "kW"): "Total base active power demand of the load in kW.",
    ("Load", "kvar"): "Base reactive power demand of the load in kvar, an alternative to giving the power factor.",
    ("Load", "kVA"): "Base load given as kVA instead of kW and kvar, used together with the power factor.",
    ("Load", "PF"): "Load power factor; negative means leading, that is kW and kvar have opposite signs.",
    ("Load", "Model"): "Load voltage-dependence model: 1 constant P+jQ, 2 constant Z, 4 CVR, 8 ZIPV.",
    ("Load", "kWh"): "Billed energy for the load during the billing period, used to derive average demand.",
    ("Load", "RNeut"): "Neutral resistance of the wye load in ohms; a negative value leaves the neutral floating.",
    ("Load", "XNeut"): "Neutral reactance of the wye load in ohms; may be positive or negative.",
    ("Capacitor", "kV"): "Rated voltage of the capacitor in kV, phase-phase for 2- and 3-phase banks.",
    ("Capacitor", "kvar"): "Total bank kvar, or an array of kvar ratings when the bank has several steps.",
    ("Capacitor", "R"): "Series resistance in each phase of the capacitor in ohms, used for losses or filter tuning.",
    ("Capacitor", "CMatrix"): "Lower-triangle nodal capacitance matrix in microfarads for the capacitor bank.",
    ("Reactor", "kV"): "Rated voltage of the reactor in kV, phase-phase for 2- and 3-phase banks.",
    ("Reactor", "kvar"): "Total bank kvar, the reactive power the reactor draws when in service.",
    ("Reactor", "R"): "Series resistance in each phase of the reactor in ohms, used for losses or filter tuning.",
    ("Reactor", "CMatrix"): "Lower-triangle nodal capacitance matrix in microfarads for the reactor bank.",
    ("Line", "CMatrix"): "Lower-triangle shunt capacitance matrix in nF per unit length for unbalanced line models.",
    ("Line", "Switch"): "Yes if the line is a switch: OpenDSS applies negligible impedance and the viewer draws a switch.",
    ("Vsource", "Bus2"): "Second terminal of the source; defaults to Bus1 with all phases grounded (wye grounded).",
    ("Vsource", "Model"): "Source model: Thevenin uses the defined source impedances, Ideal uses a quasi-ideal source.",
    ("Vsource", "R1"): "Positive-sequence source resistance in ohms, an alternative way to give the source impedance.",
    ("Vsource", "X1"): "Positive-sequence source reactance in ohms, an alternative way to give the source impedance.",
    ("Vsource", "R0"): "Zero-sequence source resistance in ohms, an alternative way to give the source impedance.",
    ("Vsource", "X0"): "Zero-sequence source reactance in ohms, an alternative way to give the source impedance.",
    ("Generator", "Model"): "Generator model code selecting constant PQ, constant voltage, or machine behaviour.",
    ("Storage", "kWh"): "Energy currently stored in the device, in kWh.",
    ("SwtControl", "Switch"): "Name of the switch (line) element that this switch control operates.",
    ("SwtControl", "Delay"): "Seconds to wait before the switch control acts on its switch.",
    ("CapControl", "Element"): "Name of the capacitor element that this control switches.",
}


#: Descriptions for the rows of the Bus property table in the inspector.
BUS_PROPERTY_DESCRIPTIONS: dict[str, str] = {
    "Bus": "Name of the bus as defined in the circuit.",
    "X": "Horizontal coordinate of the bus used to draw the one-line diagram.",
    "Y": "Vertical coordinate of the bus used to draw the one-line diagram.",
    "Coordinate Defined": "Yes if the coordinates came from the circuit's BusCoords data instead of being generated.",
    "Estimated Position": "Yes if the plotted position came from the automatic layout rather than coordinate data.",
    "KV Base": "Nominal line-to-line base voltage of the bus in kV.",
    "Nodes": "Node numbers present at the bus, where 1, 2 and 3 are phases and 0 is neutral.",
    "Num Nodes": "Number of nodes (conductors) modelled at the bus.",
    "Voltage (avg) pu": "Average solved phase voltage at the bus, in per-unit of its base kV.",
    "Voltage (worst) pu": "Worst (most deviated) solved phase voltage at the bus, in per-unit of its base kV.",
    "Load (total) kW": "Total power drawn by the Load elements connected to the bus, in kW.",
    "Load (total) kvar": "Total reactive power drawn by the Load elements connected to the bus, in kvar.",
}


#: Fallback descriptions for property names that are generated rather than fixed.
PROPERTY_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"^R\d+$", re.IGNORECASE),
     "Series resistance of the numbered conductor or phase, in the same units as the other impedances."),
    (re.compile(r"^X\d+$", re.IGNORECASE),
     "Series reactance of the numbered conductor or phase, in the same units as the other impedances."),
    (re.compile(r"^C\d+$", re.IGNORECASE),
     "Shunt capacitance of the numbered conductor or phase."),
    (re.compile(r"^B\d+$", re.IGNORECASE),
     "Shunt susceptance of the numbered conductor or phase."),
]


#: Fallback descriptions for the generated rows of the Bus property table.
BUS_PROPERTY_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"^Voltage node \d+ pu$", re.IGNORECASE),
     "Solved voltage of this bus node, in per-unit of the bus base kV."),
    (re.compile(r"^Angle node \d+ deg$", re.IGNORECASE),
     "Solved voltage angle of this bus node, in degrees from the reference node."),
    (re.compile(r"^Current node \d+ A$", re.IGNORECASE),
     "Current in this bus node, in amperes: the largest current flowing in that "
     "conductor at the bus, which at a bus the feeder passes through is the "
     "feeder current."),
    (re.compile(r"^Load current node \d+ A$", re.IGNORECASE),
     "Current of the load connected to this bus node, in amperes. Zero where "
     "the bus has no load on it."),
    (re.compile(r"^Load node \d+ kW$", re.IGNORECASE),
     "Active power of the connected load in this bus node, in kW."),
    (re.compile(r"^Load node \d+ kvar$", re.IGNORECASE),
     "Reactive power of the connected load in this bus node, in kvar."),
]


_PROP_BY_NAME = {normalise(name): text for name, text in PROPERTY_DESCRIPTIONS.items()}
_CLASS_BY_NAME = {
    (normalise(class_name), normalise(prop_name)): text
    for (class_name, prop_name), text in CLASS_PROPERTY_DESCRIPTIONS.items()
}
_BUS_BY_NAME = {normalise(label): text for label, text in BUS_PROPERTY_DESCRIPTIONS.items()}


def describe_property(class_name: str, prop_name: str) -> str:
    """Return the one-sentence description of a property for an element class.

    The lookup is class-aware for the handful of ambiguous names and otherwise
    keyed purely by property name, so one attribute always reads the same.
    Returns an empty string when nothing is documented for that name.
    """
    key = normalise(prop_name)
    if not key:
        return ""
    override = _CLASS_BY_NAME.get((normalise(class_name), key))
    if override:
        return override
    text = _PROP_BY_NAME.get(key)
    if text:
        return text
    raw = str(prop_name).strip()
    for pattern, pattern_text in PROPERTY_PATTERNS:
        if pattern.match(raw):
            return pattern_text
    return ""


def describe_bus_property(label: str) -> str:
    """Return the one-sentence description of a row in the Bus property table."""
    key = normalise(label)
    if not key:
        return ""
    text = _BUS_BY_NAME.get(key)
    if text:
        return text
    raw = str(label).strip()
    for pattern, pattern_text in BUS_PROPERTY_PATTERNS:
        if pattern.match(raw):
            return pattern_text
    return ""

