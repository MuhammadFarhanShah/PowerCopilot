"""Piece 5.1 -- contrast test for the Transformer dialog under a forced dark palette.

A top-level QDialog whose widget classes bypass the app's global light theme
(apply_theme lives on EditorWindow). On a dark Windows palette the native
widgets paint dark text on dark background: labels, tabs and buttons are
unreadable. This test forces a dark palette, renders the real dialog, measures
the effective text vs background contrast per widget class, and must FAIL before
the fix and PASS after it, in BOTH a dark palette forced and the app default.

`tests/test_u6_colors.py` is not touched; its failure set stays identical.
"""

from __future__ import annotations

import os
import struct
from collections import Counter
from pathlib import Path

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QImage, QPalette
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDoubleSpinBox,
    QGroupBox,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QTabBar,
    QTableWidget,
    QWidget,
    QCheckBox,
    QStyleOption,
)

from app import colors
from app.dialogs.transformer_dialog import TransformerDialog

_REPO = Path(__file__).resolve().parent.parent

# The QApplication is a process-wide singleton shared with every other GUI test
# file in the session. Snapshot its incoming palette once so each scenario can
# restore it: the forced-dark class must not leak a dark palette into other
# files, and the default-palette class must genuinely start from the app default.
_default_palette: list[QPalette | None] = [None]


@pytest.fixture(scope="module")
def app():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    instance = QApplication.instance() or QApplication([])
    if _default_palette[0] is None:
        _default_palette[0] = QPalette(instance.palette())
    yield instance
    instance.setPalette(_default_palette[0])
    instance.processEvents()


def _forced_palette():
    pal = QPalette()
    dark = QColor("#121212")
    ink = QColor("#111111")
    for group in (QPalette.ColorGroup.Active, QPalette.ColorGroup.Inactive, QPalette.ColorGroup.Disabled):
        pal.setColor(group, QPalette.ColorRole.Window, dark)
        pal.setColor(group, QPalette.ColorRole.Base, dark)
        pal.setColor(group, QPalette.ColorRole.AlternateBase, dark)
        pal.setColor(group, QPalette.ColorRole.Text, ink)
        pal.setColor(group, QPalette.ColorRole.WindowText, ink)
        pal.setColor(group, QPalette.ColorRole.ButtonText, ink)
        pal.setColor(group, QPalette.ColorRole.Button, QColor("#222222"))
        pal.setColor(group, QPalette.ColorRole.Highlight, QColor("#FF9800"))
        pal.setColor(group, QPalette.ColorRole.HighlightedText, ink)
    pal.setColor(QPalette.ColorGroup.Active, QPalette.ColorRole.ToolTipBase, dark)
    pal.setColor(QPalette.ColorGroup.Active, QPalette.ColorRole.ToolTipText, ink)
    return pal


def _relative_luminance(r, g, b):
    def s(c):
        c /= 255.0
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    return 0.2126 * s(r) + 0.7152 * s(g) + 0.0722 * s(b)


def _effective(widget):
    """(fill, ink) the widget actually paints, sampled from a real render."""
    pm = widget.grab()
    img = pm.toImage()
    data = bytes(img.constBits())
    stride = img.bytesPerLine()
    width, height = img.width(), img.height()
    counter = Counter()
    ink = None
    ink_lum = 1e9
    for y in range(height):
        row = y * stride
        for x in range(0, width):
            # x is a PIXEL index; constBits is a BYTE buffer - stride and the
            # offset are bytes, so the pixel starts at row + x * 4. (Reading
            # row + x sampled only the first quarter of each row - it missed
            # centered text like the footer's "<<" glyphs entirely.)
            off = row + x * 4
            px = struct.unpack_from("<I", data, off)[0]
            r = (px >> 16) & 255
            g = (px >> 8) & 255
            b = px & 255
            counter[(r, g, b)] += 1
            lum = _relative_luminance(r, g, b)
            if lum < ink_lum:
                ink_lum = lum
                ink = QColor(r, g, b)
    fill = counter.most_common(1)[0][0]
    return QColor(*fill), ink or QColor("#000000")

def _contrast(fg, bg):
    return colors.contrast_ratio(fg, bg)


def _assert_readable(fg, bg, label, minimum):
    ratio = _contrast(fg, bg)
    assert ratio >= minimum, (
        f"{label}: text {fg.name()} on background {bg.name()} is "
        f"{ratio:.2f}:1 (need >= {minimum}:1)"
    )


def _build_dialog():
    dialog = TransformerDialog()
    dialog._rebuild()
    dialog.show()
    return dialog


class TestTransformerDialogContrast:
    """One class, two scenarios (dark-palette-forced / app default).

    Subclass ``dark = True`` to force a Windows-dark palette, which is the only
    mode that exposes the unreadable rendering.
    """

    dark = False

    @pytest.fixture(autouse=True)
    def _setup(self, app):
        self._dialog = _build_dialog()
        # Always reset to the app default first, then optionally force dark, so
        # ordering between scenarios (and other files) cannot leak a palette in.
        if _default_palette[0] is not None:
            app.setPalette(_default_palette[0])
        if self.dark:
            app.setPalette(_forced_palette())
        app.processEvents()

    def _check(self, widget, minimum, label):
        bg, fg = _effective(widget)
        _assert_readable(fg, bg, label, minimum)

    # -- the measured pairs ---------------------------------------------------

    def test_dialog_background_and_text(self):
        self._check(self._dialog, 4.5, "dialog")

    def test_tab_bar(self):
        self._check(self._dialog._tabs.tabBar(), 4.5, "QTabBar unselected")

    def test_tab_pane(self):
        self._check(self._dialog._tabs.widget(0), 4.5, "tab page")

    def test_group_boxes(self):
        for i, w in enumerate(self._dialog.findChildren(QGroupBox), 1):
            self._check(w, 4.5, f"QGroupBox #{i}")

    def test_field_labels(self):
        for i, w in enumerate(self._dialog.findChildren(QLabel), 1):
            self._check(w, 4.5, f"QLabel #{i}")

    def test_fields(self):
        for fd_id, widget in self._dialog._widgets.items():
            if widget is None:
                continue
            minimum = 3.0 if widget.isEnabled() is False else 4.5
            text = getattr(widget, "text", lambda: None)()
            if text is None or not str(text).strip():
                # an empty field carries no ink to be unreadable
                continue
            self._check(widget, minimum, f"field {fd_id}")

    def test_combo_box(self):
        for widget in self._dialog._widgets.values():
            if isinstance(widget, QComboBox):
                self._check(widget, 4.5, "QComboBox")
                return
        raise AssertionError("no QComboBox in dialog")

    def test_push_button(self):
        for pb in self._dialog.findChildren(QPushButton):
            self._check(pb, 4.5, f"QPushButton {pb.text()!r}")

    def test_check_box(self):
        for cb in self._dialog.findChildren(QCheckBox):
            if not (text := cb.text()).strip():
                continue
            self._check(cb, 4.5, f"QCheckBox {text!r}")


class TestContrastForcedPalette(TestTransformerDialogContrast):
    """FORCED DARK palette -- the failing mode before the fix."""

    dark = True


class TestContrastDefaultPalette(TestTransformerDialogContrast):
    """App default palette -- must stay readable after the fix too."""

    pass
