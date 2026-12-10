"""The load dialog: ETAP-style tabs with live pf/kvar/kW derivation.

Built on `ElementDialog` (which supplies the tabs, groups and widgets from
`core/designer/field_defs.py`); this subclass adds only what the load
knows about itself:

- **Derived displays.** kVA, full-load amps per phase - computed through
  `core/designer/derived_math.py`, never stored.
- **Power edit rules.** `pf`, `kvar`, and `kw` are interlinked: editing one
  re-derives the others, keeping the appropriate quantity fixed (pf edit keeps
  kW, kvar edit keeps kW, kW edit keeps pf).
"""

from __future__ import annotations

from core.designer.derived_math import (
    kvar_from_pf,
    pf_from_kvar,
)
from core.designer.field_defs import FieldDef, effective_value, set_path

from app.dialogs.element_dialog import ElementDialog, _UNSET


class LoadDialog(ElementDialog):
    """Modal tabs for one load."""

    def __init__(self, parent=None) -> None:
        super().__init__("load", parent)

    # -- derived displays --------------------------------------------------

    def display_value(self, fd: FieldDef):
        if fd.id == "kva":
            kw = self._params.get("kw", 0.0)
            pf = self._params.get("pf", 1.0)
            try:
                return abs(kw / pf) if pf != 0.0 else 0.0
            except (TypeError, ValueError, ZeroDivisionError):
                return 0.0
        if fd.id == "fla":
            kw = self._params.get("kw", 0.0)
            pf = self._params.get("pf", 1.0)
            kv = self._params.get("kv", 0.0)
            phases = self._params.get("phases", 3)
            if kv <= 0.0 or kw <= 0.0 or pf == 0.0:
                return 0.0
            try:
                kva = abs(kw / pf)
                if phases == 3:
                    return kva / (3**0.5 * kv)
                return kva / kv
            except (TypeError, ValueError, ZeroDivisionError):
                return 0.0
        return _UNSET

    # -- power edits -------------------------------------------------------

    def after_edit(self, fd: FieldDef, value) -> None:
        if fd.id not in ("pf", "kvar", "kw"):
            return

        if fd.id == "pf":
            if value is None or value == 0.0:
                return
            kw = self._params.get("kw", 0.0)
            try:
                new_kvar = kvar_from_pf(float(kw), float(value))
            except ValueError:
                return
            self._params = set_path(self._params, "kvar", new_kvar)

        elif fd.id == "kvar":
            kw = self._params.get("kw", 0.0)
            try:
                new_pf = pf_from_kvar(float(kw), float(value))
            except ValueError:
                return
            self._params = set_path(self._params, "pf", new_pf)

        elif fd.id == "kw":
            if value is None:
                return
            pf = self._params.get("pf", 1.0)
            try:
                new_kvar = kvar_from_pf(float(value), float(pf))
            except ValueError:
                return
            self._params = set_path(self._params, "kw", float(value))
            self._params = set_path(self._params, "kvar", new_kvar)

        self._refresh(exclude=fd.id)