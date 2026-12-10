# Verification guide — AI panel draggable when Symbols panel is open

## Goal
Prove that the divider between the Symbols palette and the AI Assistant panel can
be grabbed and dragged even when the Symbols panel is visible, and that the palette
stays slim while the canvas absorbs the change.

---

## Do

### Automated check (copy-paste from the repo root)

```powershell
# 1. The specific test that drives resizeDocks with Symbols open
.\.venv\Scripts\python.exe -m pytest tests/test_editor_window.py -k "ai_panel or palette" -v

# 2. The palette dock now has a floor but NO ceiling
.\.venv\Scripts\python.exe -m pytest tests/test_editor_window.py::test_the_docks_start_at_their_target_widths -v
```

### Interactive check

1. `python main.py circuits\13Bus\IEEE13Nodeckt.dss`
2. Confirm the Symbols palette is visible (narrow, ~60 px, on the left of the AI panel).
3. Hover the mouse on the thin vertical divider **between the Symbols palette and the
   AI Assistant panel** — the cursor should change to a horizontal resize arrow (left-right).
4. Click and drag the divider ~200 px to the right.
   **Expect:** the AI panel grows wider; the Symbols palette stays at ~60 px; the
   canvas shrinks to give the room.
5. Drag the divider back to its original position (~200 px from the right edge).
   **Expect:** the AI panel shrinks back; everything returns to the starting layout.
6. Close the Symbols panel via `View > Panels > Symbols`, then re-open it.
   **Expect:** the palette reappears at its slim width and the divider is still live.

---

## Expect

### Automated
```
PASSED tests/test_editor_window.py::test_the_ai_panel_can_be_dragged_wider_and_narrower
PASSED tests/test_editor_window.py::test_the_docks_start_at_their_target_widths
... (all selected tests green)
```

### Interactive
- Divider cursor changes on hover, confirming the splitter handle is live.
- Palette width stays approximately 60 px throughout (its content only needs 58 px).
- Canvas width changes to compensate; the AI panel does NOT jump.

---

## If it differs

| Symptom | Meaning | What to paste back |
|---|---|---|
| Cursor does NOT change on the divider | The palette dock still has `setMaximumWidth` equal to its minimum, freezing the splitter | Run `git diff app/editor_window.py` and verify the `setMaximumWidth(PALETTE_DOCK_WIDTH)` line was removed |
| Palette expands to fill the window | `setMinimumWidth` was also removed, or the PalettePanel widget sizeHint is unbounded | Check `palette.py:325` still has `self.setMinimumWidth(PALETTE_COLUMNS * BUTTON_SIZE + 6)` |
| Test failures on `maximumWidth == PALETTE_DOCK_WIDTH` | Old assertion not updated | Check `tests/test_editor_window.py` line ~233 was changed from `== PALETTE_DOCK_WIDTH` to `> PALETTE_DOCK_WIDTH` |

---

## Independent check (no Python required)

Open Windows Task Manager > Performance > CPU while dragging the divider.
The drag should be smooth (less than 5% CPU spike) and the layout should respond in
real time, which is only possible if Qt's splitter is live (a frozen splitter
produces no CPU activity and no visual change at all).
