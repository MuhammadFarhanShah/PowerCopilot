# Verify: Double-click plain wires to open the ETAP-style LineDialog

## Goal

Confirm that a double-click on a manually-drawn plain wire (bus tie) opens the ETAP-style LineDialog, and that editing it through that dialog promotes the wire to a line edge with impedance values.

## Do

```powershell
# 1. Confirm the feature is wired up in code
Select-String -Path app/items_edge.py -Pattern 'def set_waypoints|def waypoints|def shape'
Select-String -Path app/editor_window.py -Pattern 'def _symbol_under|def _on_item_double_clicked|def _on_element_dialog_applied'
Select-String -Path app/commands.py -Pattern 'edge_type'
Select-String -Path app/dialogs/element_dialog.py -Pattern 'edge_type.*=.*"wire"'

# 2. Run the targeted tests
.\.venv\Scripts\python.exe -m pytest tests/test_line_dialog.py

# 3. Confirm IEEE-13 still compiles unchanged
.\.venv\Scripts\python.exe main.py --selfcheck circuits\13Bus\IEEE13Nodeckt.dss
```

## Expect

- Step 1: each pattern prints at least one match (the symbols, methods, and `edge_type` handling exist).
- Step 2: `8 passed` (the original 5 tests plus 3 new ones).
- Step 3: `SELFCHECK: PASS`, 16 buses, 38 elements, 3466.0 kW total load, 112.4 kW losses.

## If it differs

- **Fewer pattern matches** — a method was renamed or moved; re-read the file and update this guide.
- **Tests fail** — check if the `WireItem.shape()` width (currently 6.5) is too large and interfering with `test_ai_view_truth`; revert to 5.0 if so.
- **SELFCHECK mismatch** — the wire→line promotion logic changes how OpenDSS Lines compile; verify `app/items_edge.py` `shape()` and `boundingRect()` are correct.

### Independent check

Open IEEE13 in OpenDSS directly:

```dss
cd circuits\13Bus
.\IEEETest.dss
```

The IEEE-13 test circuit should report the same bus and element counts (16 buses, 38 elements) regardless of our GUI changes — this validates that the wire→line promotion is a no-op for circuits with no plain wires.
