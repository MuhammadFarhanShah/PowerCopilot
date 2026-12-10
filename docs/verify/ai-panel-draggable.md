# Draggable AI panel (verification guide)

## Goal

Prove that the **AI Assistant** panel on the right of the window can now be
resized by dragging the divider next to it — dragged wider to read a long
answer, and dragged back narrower — where before the divider was frozen.

The bug: the dock had its width locked by setting **both** its minimum and its
maximum to the same number (`DOCK_WIDTH`, 230 px). When a dock's minimum equals
its maximum, Qt treats the width as fixed and the splitter handle between it and
the canvas does nothing. The header row also could not shrink (the provider and
model drop-downs insisted on their widest entry), so even after unlocking the
width the panel would have snapped back out.

## Do

All commands run from the repository root. If the window does not appear in the
interactive check, first run
`Remove-Item Env:\QT_QPA_PLATFORM -ErrorAction SilentlyContinue`.

**1. Automated proof (headless, no display needed).** These drive the same
`resizeDocks` call Qt's splitter uses when you drag the divider, so a green run
means the divider is live:

```powershell
.\.venv\Scripts\python.exe -m pytest tests/test_editor_window.py::test_the_ai_panel_can_be_dragged_wider_and_narrower tests/test_editor_window.py::test_the_ai_dock_is_docked_not_floating_and_not_tabbed tests/test_editor_window.py::test_palette_dock_is_separate_and_slim_ai_dock_is_wider -p no:cacheprovider
```

**2. Interactive proof.** Start the app on the bundled circuit:

```powershell
.\.venv\Scripts\python.exe main.py circuits\13Bus\IEEE13Nodeckt.dss
```

Move the mouse to the thin vertical line between the drawing canvas and the
**AI Assistant** panel until the cursor becomes a left-right resize arrow. Press
and drag it to the **right** (the AI panel gets wider, the canvas narrower),
then drag it back to the **left** (the AI panel narrows again). The panel should
follow the mouse in both directions and stop at a sensible narrow limit.

## Expect

- Step 1 prints `3 passed`.
- Step 2: the divider drags smoothly both ways. Widening the AI panel does not
  move or hide the slim **Symbols** palette to its left; narrowing it stops at
  the width the header needs (about 320 px at 100% display scaling on this
  machine — a little above the old 230 px floor, because the "Provider:" label,
  the provider drop-down and the "Clear" button need the room). The canvas
  resizes to take up the freed space.

Tolerance: the exact narrow-limit width varies with the Windows display scale
and the fonts installed, so it is asserted as a range (`>= DOCK_WIDTH`, 230),
not a fixed number.

## If it differs

- **Step 1 fails on "the splitter is still frozen":** the AI dock's width is
  locked again — `app/editor_window.py` `_make_ai_dock` must set a
  `setMinimumWidth` floor but must **not** call `setMaximumWidth`.
- **The panel snaps back to a wide size when you drag it narrow:** the header
  drop-downs are forcing the width. `app/ai_dock.py` must set both
  `_provider_combo` and `_model_combo` to
  `AdjustToMinimumContentsLengthWithIcon` with `setMinimumContentsLength(0)`.
- **The palette disappears or moves:** the palette/AI split order in
  `_make_system_dock` changed; paste the failing assertion text.
