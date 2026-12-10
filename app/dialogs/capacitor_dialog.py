"""The capacitor dialog: ETAP-style tabs with live kvar-per-step derivation.

Built on `ElementDialog` (which supplies the tabs, groups and widgets from
`core/designer/field_defs.py`); this subclass adds only the one thing a
capacitor knows about itself that is not stored directly:

- **Derived display.** kvar per step, computed as kvar / numsteps through the
  dialog, never stored.
"""
from __future__ import annotations

from core.designer.field_defs import FieldDef

from app.dialogs.element_dialog import ElementDialog, _UNSET


class CapacitorDialog(ElementDialog):
    """Modal tabs for one capacitor bank."""

    def __init__(self, parent=None) -> None:
        super().__init__("capacitor", parent)

    def display_value(self, fd: FieldDef):
        if fd.id == "kvperpstep":
            kvar = self._params.get("kvar", 0.0)
            numsteps = self._params.get("numsteps", 1)
            try:
                return float(kvar) / float(numsteps)
            except (TypeError, ValueError, ZeroDivisionError):
                return 0.0
        return _UNSET
