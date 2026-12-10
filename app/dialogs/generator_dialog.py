"""The generator dialog: ETAP-style tabs with live pf/kvar/kW derivation.

Built on `ElementDialog` (which supplies the tabs, groups and widgets from
`core/designer/field_defs.py`); this subclass adds only what a generator
knows about itself:

- **Power edit rules.** Same interlocking as the load: editing pf
  re-derives kvar (keeping kW), editing kvar re-derives pf (keeping kW),
  editing kW re-derives kvar (keeping pf). The compiler emits `pf`, so
  kvar is a transient editor value, not a stored command.
- **Model-gated visibility.** Vpu only applies to model 3 (constant-V),
  so changing the model rebuilds the form so the field appears / hides.
"""

from __future__ import annotations

from core.designer.derived_math import (
    kvar_from_pf,
    pf_from_kvar,
)
from core.designer.field_defs import FieldDef, set_path

from app.dialogs.element_dialog import ElementDialog


class GeneratorDialog(ElementDialog):
    """Modal tabs for one generator."""

    def __init__(self, parent=None) -> None:
        super().__init__("generator", parent)

    # -- power edits (same interlocking as the load dialog) -------------------

    def after_edit(self, fd: FieldDef, value) -> None:
        if fd.id in ("pf", "kvar", "kw"):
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
        elif fd.id == "model":
            # Vpu only appears for model 3: rebuild so show_if re-evaluates.
            self._rebuild()
