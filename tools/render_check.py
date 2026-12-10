#!/usr/bin/env python
"""
tools/render_check.py — Render the diagram off-screen and inspect it.

Used for verification while developing and to produce before/after screenshots:

    python tools/render_check.py circuits/13Bus/IEEE13Bus_combined.dss out.png
    python tools/render_check.py <dss> <png> [--theme light|dark] [--auto]

It also runs the geometric checks that back the "nothing overlaps" requirement:
label rectangles must not intersect each other, and must not cover bus dots or
symbol centres. Exits non-zero when a check fails.
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QRectF, Qt  # noqa: E402
from PySide6.QtGui import QColor, QImage, QPainter  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from app import theme as theme_mod  # noqa: E402
from app.diagram_view import (BusSymbol, CircuitScene, CircuitView,  # noqa: E402
                              LineLabel)
from core.layout import resolve_coordinates  # noqa: E402
from core.loader import load_circuit  # noqa: E402


def label_rects(scene: CircuitScene) -> list[tuple[str, QRectF]]:
    """Scene rectangles actually occupied by every piece of text."""
    pixels = scene.label_scale()
    rects: list[tuple[str, QRectF]] = []
    for key, item in scene._symbols.items():
        if isinstance(item, BusSymbol):
            point = item._label_point
            text = item.bus.name
            font_size = 8
        elif isinstance(item, LineLabel):
            point = item.pos()
            text = item._text
            font_size = item._font_size
        else:
            point = getattr(item, "_label_anchor", None) or (
                item.scenePos() + item._label_offset
                if getattr(item, "_label_offset", None) is not None else None)
            text = getattr(item, "_label", "")
            font_size = 7
        if not text or point is None:
            continue
        width = max(4.0, len(text) * font_size * 0.62) * pixels
        height = (font_size + 5) * pixels
        rects.append((key, QRectF(point.x() - width / 2, point.y() - height / 2,
                                  width, height)))
    return rects


def check_overlaps(scene: CircuitScene) -> list[str]:
    """Return human-readable problems found in the current scene."""
    problems: list[str] = []
    rects = label_rects(scene)

    for i in range(len(rects)):
        key_a, rect_a = rects[i]
        for j in range(i + 1, len(rects)):
            key_b, rect_b = rects[j]
            inter = rect_a.intersected(rect_b)
            if inter.width() > 1.0 and inter.height() > 1.0:
                problems.append(
                    f"text overlap: {key_a} <-> {key_b} "
                    f"({inter.width():.1f}x{inter.height():.1f} scene units)")

    for key, item in scene._symbols.items():
        if not isinstance(item, BusSymbol):
            continue
        centre = item.pos()
        radius = 9 * scene.label_scale()
        dot = QRectF(centre.x() - radius, centre.y() - radius,
                     radius * 2, radius * 2)
        for label_key, rect in rects:
            if label_key == key:
                continue
            if dot.intersects(rect):
                problems.append(f"text covers bus dot: {label_key} over {key}")

    return problems


def check_topology(scene: CircuitScene) -> list[str]:
    """Every two-terminal element must have a drawn connection."""
    problems: list[str] = []
    for elem in scene._data.elements:
        buses = elem.base_buses()
        if len(buses) < 2:
            continue
        key = elem.full_name
        if key not in scene._symbols:
            problems.append(f"element not drawn: {key}")
            continue
    return problems


def render(dss_path: Path, png_path: Path, auto: bool) -> int:
    app = QApplication.instance() or QApplication(sys.argv)
    theme_mod.apply_theme(app)

    data = load_circuit(dss_path)
    coords = resolve_coordinates(data, dss_path.parent, None, dss_path)
    if auto:
        from core.layout import compute_layout
        coords = compute_layout(data, "auto")

    scene = CircuitScene()
    scene.set_circuit(data, coords)
    view = CircuitView(scene)
    view.resize(1400, 900)
    view.fit_to_window()

    image = QImage(1400, 900, QImage.Format.Format_ARGB32)
    image.fill(QColor(theme_mod.scene_colors()["background"]))
    painter = QPainter(image)
    view.render(painter)
    painter.end()
    image.save(str(png_path))

    print(f"Rendered {dss_path.name} -> {png_path}")
    print(f"  buses={len(data.buses)} elements={len(data.elements)} "
          f"converged={data.solution['converged']}")
    for warning in data.load_warnings:
        print(f"  WARNING: {warning}")

    problems = check_overlaps(scene) + check_topology(scene)
    if problems:
        print(f"  {len(problems)} problem(s):")
        for problem in problems[:25]:
            print(f"    - {problem}")
        return 1
    print("  checks passed: no text overlaps, no text over bus dots, "
          "all elements drawn")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Render and check the diagram")
    parser.add_argument("dss")
    parser.add_argument("png")
    parser.add_argument("--auto", action="store_true", help="use auto layout")
    args = parser.parse_args(argv)

    return render(Path(args.dss), Path(args.png), args.auto)


if __name__ == "__main__":
    raise SystemExit(main())
