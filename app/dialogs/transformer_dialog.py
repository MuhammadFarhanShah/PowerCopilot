"""The transformer dialog: Tab 1-5 with live impedance derivation - Piece 5.

Built on `ElementDialog` (which supplies the tabs, groups and widgets from
`core/designer/field_defs.py`); this subclass adds only what the transformer
knows about itself:

- **Derived displays.** Winding count, the buses its terminals land on
  (passed in as `context={"buses": [...]}` by the window, because only the
  scene knows the wiring), full-load amperes per winding, Z base, and the
  `%Z` / `X/R` / `R/X` triple - all computed through `core/designer/derived_math.py`,
  never stored.
- **Impedance edit rules (PLAN section 2).** `%R` and `%X` are the stored
  truth (`pctloadloss`, `xhl`). Editing them re-derives `%Z`/`X/R`/`R/X`;
  editing `%Z`, `X/R` or `R/X` runs `apply_impedance_edit` - the ETAP
  inverse transform - and rewrites `%R`/`%X`, keeping the other quantity
  fixed (%Z edit keeps X/R, X/R edit keeps %Z, and so on). The refresh path
  blocks widget signals, so the loop cannot feed itself (PLAN section 7,
  risk 1).
"""
from __future__ import annotations

from core.designer.derived_math import (
    apply_impedance_edit,
    full_load_amps,
    impedance_from_rx,
    z_base_mva,
)
from core.designer.field_defs import FieldDef, effective_value, set_path

from app.dialogs.element_dialog import ElementDialog, _UNSET

#: field id -> the `apply_impedance_edit` keyword that field represents.
_IMPEDANCE_EDITS = {
    "pctz": "%z",
    "x_over_r": "x_over_r",
    "r_over_x": "r_over_x",
}

#: field id -> index into `context["buses"]`.
_BUS_FIELDS = {"bus1": 0, "bus2": 1, "bus3": 2}


class TransformerDialog(ElementDialog):
    """Modal tabs for one transformer."""

    def __init__(self, parent=None) -> None:
        super().__init__("transformer", parent)

    # -- derived displays --------------------------------------------------

    def display_value(self, fd: FieldDef):
        if fd.id in _BUS_FIELDS:
            buses = self._context.get("buses") or ()
            index = _BUS_FIELDS[fd.id]
            return buses[index] if index < len(buses) else ""
        if fd.id == "windings_count":
            windings = self._params.get("windings")
            return len(windings) if isinstance(windings, list) else 2
        if fd.id.endswith("_fla"):
            index = int(fd.id[3])  # "wdg0_fla" -> 0
            kva, kv = self._winding_rating(index)
            try:
                return full_load_amps(kva, kv, phases=int(self._phases()))
            except ValueError:
                return 0.0
        if fd.id == "z_base_mva":
            kva, _kv = self._winding_rating(0)
            try:
                return z_base_mva(kva)
            except ValueError:
                return 0.0
        if fd.id in ("pctz", "x_over_r", "r_over_x"):
            pct_r, pct_x = self._impedance()
            try:
                pct_z, x_over_r, r_over_x = impedance_from_rx(pct_r, pct_x)
            except ValueError:
                return fd.default
            return {"pctz": pct_z, "x_over_r": x_over_r,
                    "r_over_x": r_over_x}[fd.id]
        return _UNSET

    def _has_pctr(self) -> bool:
        """Check if transformer has per-winding %r (pctr) values."""
        windings = self._params.get("windings")
        return isinstance(windings, list) and all(
            isinstance(w, dict) and w.get("pctr") is not None for w in windings
        )

    # -- impedance edits ---------------------------------------------------

    def after_edit(self, fd: FieldDef, value) -> None:
        if fd.id not in _IMPEDANCE_EDITS and fd.id not in ("pctloadloss", "xhl"):
            return
        if fd.id in _IMPEDANCE_EDITS:
            if value is None:
                return  # a blanked derived box says nothing; keep %R/%X
            pct_r, pct_x = self._impedance()
            try:
                pct_r, pct_x = apply_impedance_edit(
                    _IMPEDANCE_EDITS[fd.id], float(value), pct_r, pct_x)
            except ValueError:
                return
            if self._has_pctr():
                self._scale_pctr(pct_r)
            else:
                self._params = set_path(self._params, "pctloadloss", pct_r)
                self._params = set_path(self._params, "xhl", pct_x)
        elif fd.id == "pctloadloss":
            # Direct edit of %R (pctloadloss) - scale pctr if present
            if self._has_pctr():
                self._scale_pctr(float(value))
            else:
                self._params = set_path(self._params, "pctloadloss", float(value))
        elif fd.id == "xhl":
            self._params = set_path(self._params, "xhl", float(value))

    # -- internals ---------------------------------------------------------

    def _phases(self) -> int:
        try:
            return int(self._params.get("phases") or 3)
        except (TypeError, ValueError):
            return 3

    def _winding_rating(self, index: int) -> tuple[float, float]:
        """(kVA, kV) of one winding, falling back to the field defaults."""
        windings = self._params.get("windings")
        winding = windings[index] if (isinstance(windings, list)
                                      and index < len(windings)) else {}
        kva = winding.get("kva") if isinstance(winding, dict) else None
        kv = winding.get("kv") if isinstance(winding, dict) else None
        if kva is None:
            kva = effective_value("transformer", self._params,
                                  f"wdg{index}_kva")
        if kv is None:
            kv = effective_value("transformer", self._params, f"wdg{index}_kv")
        try:
            return float(kva), float(kv)
        except (TypeError, ValueError):
            return 0.0, 0.0

    def _impedance(self) -> tuple[float, float]:
        """The stored pair (%R, %X) the whole impedance tab derives from.

        If per-winding %r (pctr) exists, %R is their sum. Otherwise use pctloadloss.
        """
        windings = self._params.get("windings")
        if isinstance(windings, list) and all(
            isinstance(w, dict) and w.get("pctr") is not None for w in windings
        ):
            pct_r = sum(float(w["pctr"]) for w in windings)
        else:
            pct_r = effective_value("transformer", self._params, "pctloadloss")
        pct_x = effective_value("transformer", self._params, "xhl")
        try:
            return float(pct_r or 0.0), float(pct_x or 0.0)
        except (TypeError, ValueError):
            return 0.0, 0.0

    def _scale_pctr(self, new_total_r: float) -> None:
        """Scale all winding pctr values proportionally to match new_total_r."""
        windings = self._params.get("windings")
        if not (isinstance(windings, list) and windings):
            return
        old_total = sum(
            float(w.get("pctr", 0.0)) for w in windings if isinstance(w, dict)
        )
        if old_total == 0.0:
            return
        factor = new_total_r / old_total
        for w in windings:
            if isinstance(w, dict) and w.get("pctr") is not None:
                w["pctr"] = round(w["pctr"] * factor, 9)
        # Also update pctloadloss to the new sum
        self._params = set_path(self._params, "pctloadloss", new_total_r)
