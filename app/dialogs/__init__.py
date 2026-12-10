"""ETAP-style element dialogs (docs/etap_editor/PLAN.md, Piece 5+).

`ElementDialog` is the engine: one modal, tabbed form built from the
Qt-free schema in `core/designer/field_defs.py`. Per-class subclasses add
the class's own derived values and edit rules (see `transformer_dialog`).
"""
