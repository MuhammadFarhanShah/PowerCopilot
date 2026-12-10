"""Draw every symbol to a PNG so a human can look at them.

Used by docs/verify/step-07-symbols.md, Check A. A test can assert that a symbol
painted *something*; only a picture shows whether the something is a capacitor or a
plus sign, which is how the capacitor bug in step 7 was actually found.

Run from the repo root:

    .\\.venv\\Scripts\\python.exe tools\\render_symbols.py

Writes docs/verify/step-07-symbols.png and step-07-symbols-half.png. Connection
points are drawn as red dots, so the grid rule can be checked by eye.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QRectF  # noqa: E402
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtGui import (  # noqa: E402
    QBrush, QColor, QFont, QFontDatabase, QImage, QPainter, QPen,
)
from PySide6.QtWidgets import QApplication  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.symbols import SYMBOLS  # noqa: E402

OUT_DIR = Path(__file__).resolve().parent.parent / "docs" / "verify"
COLUMNS = 4
CELL = 220
PAD = 10


def _sheet(scale: float, path: Path) -> bool:
    """Draw every symbol in a grid, each labelled, at the given scale."""
    kinds = sorted(SYMBOLS)
    rows = (len(kinds) + COLUMNS - 1) // COLUMNS
    image = QImage(int(COLUMNS * CELL * scale), int(rows * CELL * scale),
                   QImage.Format_RGB32)
    image.fill(QColor("white"))
    painter = QPainter(image)
    painter.setRenderHint(QPainter.Antialiasing, True)
    painter.setFont(QFont("DejaVu Sans", 9))
    painter.scale(scale, scale)

    for index, kind in enumerate(kinds):
        symbol = SYMBOLS[kind]()
        row, column = divmod(index, COLUMNS)
        centre_x = column * CELL + CELL / 2
        centre_y = row * CELL + CELL / 2

        # A faint frame and crosshair, so a connection point sitting off the lattice
        # is obvious by eye rather than needing the numbers.
        painter.setPen(QColor("#E8ECEF"))
        painter.drawRect(QRectF(column * CELL + 2, row * CELL + 2, CELL - 4, CELL - 4))
        painter.setPen(QColor("#F0C0C0"))
        painter.drawLine(int(centre_x), int(row * CELL + 4),
                         int(centre_x), int((row + 1) * CELL - 4))
        painter.drawLine(int(column * CELL + 4), int(centre_y),
                         int((column + 1) * CELL - 4), int(centre_y))

        painter.save()
        painter.translate(centre_x, centre_y)
        symbol.paint(painter, None, None)
        painter.restore()

        # setBrush persists between symbols, and the busbar's paint() leaves the
        # brush set to solid ink - so the dots below were filling whole cells red.
        # Reset to NoBrush first, every cell, and keep the dots stroke-only.
        # A white halo under each dot. The busbar is solid black, so a red dot
        # sitting on it was invisible - which is the one symbol whose connection
        # points most need checking. White first, red on top, visible on anything.
        #
        # The same translate as the symbol above: the dots are in symbol-local
        # coordinates, and drawing them after restore() put every one of them at the
        # image origin, stacked in the top-left corner.
        painter.save()
        painter.translate(centre_x, centre_y)
        for point in symbol.terminals().values():
            painter.setPen(QPen(QColor("#FFFFFF"), 4))
            painter.setBrush(Qt.NoBrush)
            painter.drawEllipse(point, 5, 5)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QBrush(QColor("#D22B2B")))
            painter.drawEllipse(point, 3, 3)
        painter.restore()
        painter.setBrush(Qt.NoBrush)

        label = f"{kind}  ({len(symbol.terminals())} terminals)"
        painter.setPen(QColor("#22303C"))
        painter.drawText(QRectF(column * CELL + 8, (row + 1) * CELL - 26, CELL - 16, 20),
                         0x0084, painter.fontMetrics().elidedText(
                             label, Qt.ElideRight, CELL - 16))

    painter.end()
    return image.save(str(path))


def main() -> int:
    QApplication.instance() or QApplication(sys.argv)
    # The offscreen platform ships no fonts, so without this every label is a row of
    # empty boxes and the sheet is unreadable. Same font main.py loads at startup.
    font_path = Path(__file__).resolve().parent.parent / "assets" / "DejaVuSans.ttf"
    if font_path.exists():
        QFontDatabase.addApplicationFont(str(font_path))
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    for scale, name in ((1.0, "step-07-symbols.png"), (0.5, "step-07-symbols-half.png")):
        path = OUT_DIR / name
        ok = _sheet(scale, path)
        print(f"  wrote {path.relative_to(Path.cwd())}" if ok else f"  FAILED {path}")
        if not ok:
            return 1

    on_grid = True
    for kind, cls in sorted(SYMBOLS.items()):
        try:
            cls().check_terminals_on_grid()
        except AssertionError as exc:
            on_grid = False
            print(f"  OFF-GRID: {exc}")
    print(f"  all terminals on the 10-unit grid: {on_grid}")
    return 0 if on_grid else 1


if __name__ == "__main__":
    raise SystemExit(main())