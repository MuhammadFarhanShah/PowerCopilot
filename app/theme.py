"""Fixed light appearance for the Circuit Viewer."""
from __future__ import annotations

from PySide6.QtGui import QColor, QFont, QPalette

BLACK = QColor("#000000")
SCENE_COLORS = {
    "background": QColor("#ffffff"), "grid": QColor("#dfe3ea"),
    "grid_major": QColor("#c3cbd6"), "text": BLACK,
    "text_halo": QColor("#ffffff"), "subtext": BLACK,
    "stem": QColor("#4a4a55"), "connector": QColor("#3d4450"),
    "label_background": QColor("#ffffff"), "label_border": QColor("#c3cbd6"),
    "selection": QColor("#b8860b"), "empty_hint": BLACK,
}


def scene_colors() -> dict[str, QColor]:
    return SCENE_COLORS


def text_color_on(background: QColor) -> QColor:
    """Use black for every diagram text label, regardless of fill color."""
    return BLACK


def _stylesheet() -> str:
    return """
QWidget, QMainWindow, QDialog, QDockWidget, QDockWidget::widget, QToolBar, QStatusBar,
QLabel, QCheckBox, QRadioButton, QGroupBox, QTreeWidget, QTableWidget,
QListWidget, QLineEdit, QTextEdit, QPlainTextEdit, QComboBox, QSpinBox,
QDoubleSpinBox, QPushButton, QToolButton, QMenuBar, QMenu, QTabWidget,
QTabBar, QHeaderView, QProgressBar, QScrollArea, QAbstractScrollArea {
    background-color: #ffffff;
    color: #000000;
}
QDockWidget::title, QMenuBar, QToolBar, QStatusBar { background-color: #ffffff; color: #000000; }
QMainWindow { background-color: #ffffff; }
QDockWidget { background-color: #ffffff; border: 1px solid #808080; }
QDockWidget::title { border: 1px solid #808080; border-bottom: 1px solid #505050; padding: 4px; }
QDockWidget::close-button, QDockWidget::float-button { border: 1px solid #808080; background: #ffffff; }
QToolBar { border: 1px solid #808080; spacing: 4px; }
QStatusBar { border-top: 1px solid #808080; }
QGroupBox { border: 1px solid #808080; margin-top: 8px; padding-top: 8px; }
QScrollArea, QAbstractScrollArea { border: 1px solid #808080; }
QLineEdit, QTextEdit, QPlainTextEdit, QTreeWidget, QTableWidget, QListWidget,
QComboBox, QSpinBox, QDoubleSpinBox, QPushButton, QToolButton, QScrollArea {
    background-color: #ffffff;
    color: #000000;
}
QAbstractItemView { background-color: #ffffff; color: #000000; border: 1px solid #808080; selection-background-color: #c7dcef; selection-color: #000000; }
QToolTip { background-color: #ffffff; color: #000000; border: 1px solid #808080; padding: 3px; }
QHeaderView::section { background-color: #e4e4ea; color: #000000; border: 0px; padding: 3px; }
QTabBar::tab { background: #e4e4ea; color: #000000; padding: 4px 10px; }
QTabBar::tab:selected { background: #c7dcef; color: #000000; }
QMenuBar::item:selected, QMenu::item:selected { background: #c7dcef; color: #000000; }
"""


def apply_theme(app) -> None:
    """Apply the only supported appearance: light background and black text."""
    palette = QPalette()
    palette.setColor(QPalette.ColorRole.Window, QColor("#ffffff"))
    palette.setColor(QPalette.ColorRole.WindowText, BLACK)
    palette.setColor(QPalette.ColorRole.Base, QColor("#ffffff"))
    palette.setColor(QPalette.ColorRole.AlternateBase, QColor("#ffffff"))
    palette.setColor(QPalette.ColorRole.Text, BLACK)
    palette.setColor(QPalette.ColorRole.Button, QColor("#ffffff"))
    palette.setColor(QPalette.ColorRole.ButtonText, BLACK)
    palette.setColor(QPalette.ColorRole.Highlight, QColor("#c7dcef"))
    palette.setColor(QPalette.ColorRole.HighlightedText, BLACK)
    palette.setColor(QPalette.ColorRole.ToolTipBase, QColor("#ffffff"))
    palette.setColor(QPalette.ColorRole.ToolTipText, BLACK)
    palette.setColor(QPalette.ColorRole.Link, QColor("#0000ee"))
    palette.setColor(QPalette.ColorRole.BrightText, BLACK)
    placeholder = getattr(QPalette.ColorRole, "PlaceholderText", None)
    if placeholder is not None:
        palette.setColor(placeholder, BLACK)
    for group in (QPalette.ColorGroup.Active, QPalette.ColorGroup.Inactive,
                  QPalette.ColorGroup.Disabled):
        palette.setColor(group, QPalette.ColorRole.WindowText, BLACK)
        palette.setColor(group, QPalette.ColorRole.Text, BLACK)
        palette.setColor(group, QPalette.ColorRole.ButtonText, BLACK)
        palette.setColor(group, QPalette.ColorRole.HighlightedText, BLACK)
    app.setPalette(palette)
    app.setStyleSheet(_stylesheet())
    app.setFont(QFont("DejaVu Sans", 9))
