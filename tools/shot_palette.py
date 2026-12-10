"""Save the palette and the whole window as PNGs for the owner to look at.

Not a test. Run by hand:
    .\\.venv\\Scripts\\python.exe tools\\shot_palette.py

Offscreen, so the sizes are exact but the FONTS ARE MISSING and every word comes
out as empty boxes (Qt prints "Cannot find font directory"). The shapes and the
layout are right; the text is not. That is why "looks right" stays UNVERIFIED
until the owner confirms on a real screen.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from PySide6.QtWidgets import QApplication  # noqa: E402

OUT = REPO / "docs" / "verify" / "img"


def main() -> int:
    from app.editor_window import EditorWindow
    from app.palette import PALETTE_ORDER

    OUT.mkdir(parents=True, exist_ok=True)
    app = QApplication.instance() or QApplication([])

    window = EditorWindow()
    window.resize(1920, 1080)
    window.show()
    app.processEvents()

    # The palette on its own, big enough to look at.
    window.palette.grab().save(str(OUT / "palette_1920x1080.png"))

    # Armed, so the accent highlight is visible in the picture.
    window.palette.arm(PALETTE_ORDER[3])
    app.processEvents()
    window.palette.grab().save(str(OUT / "palette_armed.png"))
    window.palette.arm(None)
    app.processEvents()

    window.grab().save(str(OUT / "window_1920x1080.png"))

    # U4: the properties WINDOW, opened by double-clicking an element.
    from PySide6.QtCore import QPointF
    load = window.scene.add_symbol("load", QPointF(-100, 0))
    app.processEvents()
    on_screen = window.view.mapFromScene(load.scenePos())
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QMouseEvent
    window.view.mouseDoubleClickEvent(QMouseEvent(
        QMouseEvent.Type.MouseButtonDblClick, QPointF(on_screen),
        Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier))
    app.processEvents()
    window.grab().save(str(OUT / "window_properties_open_1920x1080.png"))
    if window._properties_dialog.isVisible():
        window._properties_dialog.grab().save(
            str(OUT / "properties_window.png"))
        print("properties window title:",
              window._properties_dialog.windowTitle())
    else:
        print("properties window did NOT open")
    window._properties_dialog.close()
    app.processEvents()

    # U4: drag mode on, to show the hand-cursor state.
    window.set_drag_mode(True)
    app.processEvents()
    window.grab().save(str(OUT / "window_drag_mode_1920x1080.png"))
    print("drag mode after toggle:", window.view.drag_mode_canvas,
          "button checked:", window._mode_button.isChecked())
    window.set_drag_mode(False)
    app.processEvents()

    window.resize(1366, 768)
    app.processEvents()
    window.grab().save(str(OUT / "window_1366x768.png"))
    window.palette.grab().save(str(OUT / "palette_1366x768.png"))

    # The numbers the owner asked about, printed so they can be checked.
    for label, w, h in (("1920x1080", 1920, 1080), ("1366x768", 1366, 768)):
        window.resize(w, h)
        app.processEvents()
        scroller = window.palette.findChild(
            __import__("PySide6.QtWidgets", fromlist=["QScrollArea"]).QScrollArea)
        print(f"{label}: dock={window._system_dock.width()} px "
              f"({window._system_dock.width() / window.width() * 100:.2f}% of "
              f"{window.width()}), button={window.palette.tiles['load'].width()} px, "
              f"icon={window.palette.tiles['load'].iconSize().width()} px, "
              f"scroll max={scroller.verticalScrollBar().maximum()}")

    window.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())