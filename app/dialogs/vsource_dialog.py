"""The Vsource dialog: ETAP-style tabs with ONE short-circuit spec at a time.

Built on `ElementDialog` (which supplies the tabs, groups and widgets from
`core/designer/field_defs.py`); this subclass adds the "Specify by" choice
at the top of the Short Circuit group. A Vsource's two short-circuit
spellings - the MVA rating (mvasc3/mvasc1) and the explicit impedance
(r1/x1/r0/x0) - describe the same fact, so the dialog shows exactly one of
them, and switching the choice drops the other set's keys from the working
copy: OK then removes them (SetParam with a None value) and the compiler
only ever receives one set. The choice is derived from the params
(`vsource_spec`), never stored in them.
"""

from __future__ import annotations

from core.designer.field_defs import (
    VSOURCE_SPEC_KEYS,
    VSOURCE_SPEC_MVA,
    VSOURCE_SPEC_Z,
    FieldDef,
    vsource_spec,
)

from app.dialogs.element_dialog import ElementDialog, _UNSET


class VsourceDialog(ElementDialog):
    """Modal tabs for one Vsource."""

    def __init__(self, parent=None) -> None:
        super().__init__("vsource", parent)
        # The user's current "Specify by" pick for THIS dialog session:
        # derived from the params on open, overridden once they touch the
        # combo - after switching to Impedance the params alone can no
        # longer say which set the user means. Never stored in params.
        self._spec: str | None = None

    def _bind(self, symbol, context: dict | None = None) -> None:
        self._spec = None
        super()._bind(symbol, context)

    def display_value(self, fd: FieldDef):
        if fd.id == "spec":
            return (self._spec if self._spec is not None
                    else vsource_spec(self._params))
        return _UNSET

    def after_edit(self, fd: FieldDef, value) -> None:
        if fd.id != "spec" or value not in VSOURCE_SPEC_KEYS:
            return
        self._spec = value
        other = VSOURCE_SPEC_Z if value == VSOURCE_SPEC_MVA else VSOURCE_SPEC_MVA
        for key in VSOURCE_SPEC_KEYS[other]:
            self._params.pop(key, None)
        # Rebuild so show_if re-evaluates (same pattern as the model-gated
        # Vpu in the generator dialog).
        self._rebuild()