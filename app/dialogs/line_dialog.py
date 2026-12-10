"""The Line dialog: ETAP-style tabs with conditional impedance fields.

Built on `ElementDialog` (which supplies the tabs, groups and widgets from
`core/designer/field_defs.py`); this subclass adds conditional visibility:
sequence impedance fields (r1/x1/r0/x0/c1/c0) are shown only when the
element carries explicit impedances (no linecode selected). When a linecode
is selected, the impedance fields are hidden and only the linecode name is
shown.
"""

from __future__ import annotations

from core.designer.field_defs import FieldDef

from app.dialogs.element_dialog import ElementDialog


class LineDialog(ElementDialog):
    """Modal tabs for one Line (electrical line, not a plain wire)."""

    def __init__(self, parent=None) -> None:
        super().__init__("line", parent)

    def _visible(self, fd: FieldDef) -> bool:
        """Hide sequence impedance fields when a linecode is selected."""
        if fd.id in ("r1", "x1", "r0", "x0", "c1", "c0"):
            linecode = self._params.get("linecode", "")
            # Hide if linecode is set (non-empty string)
            if linecode:
                return False
        return super()._visible(fd)