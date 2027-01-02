"""Colors, icons and the style sheet. Matches "VS Code Dark Modern" in RoomTerm."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPalette, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QApplication, QWidget

CHROME = "#181818"  # Title bar
BODY = "#1f1f1f"
POPUP = "#262626"
TEXT = "#cccccc"
MUTED = "#9d9d9d"
FAINT = "#5a5a5a"
BORDER = "#3c3c3c"
ACCENT = "#0078d4"
WARNING = "#e2a03f"
CURVES = [ACCENT, "#2ea98f", "#b180d7", "#d16969"]  # Colors of the curves a fan can have
HOVER = "rgba(255, 255, 255, 23)"
PRESSED = "rgba(255, 255, 255, 13)"

FONTS = ["Meiryo UI", "Segoe UI"]
FONT_SIZE = 9

# Style sheets can only refer to images as files
_CHECK = Path(__file__).with_name("check.svg").as_posix()
_CHEVRON = Path(__file__).with_name("chevron.svg").as_posix()

_BLADES = "".join(
    f'<path d="M8 7.2C5.6 6 5.4 2.6 8.2 1.4c2.3.6 2.5 3.8-.2 5.8Z" transform="rotate({a} 8 8)"/>'
    for a in (0, 90, 180, 270)
)
_LINE = 'fill="none" stroke="{c}" stroke-linecap="round" stroke-linejoin="round"'
_UNDO = "M5.6 3.2L2.6 6.2l3 3M2.9 6.2h6.5a3.4 3.4 0 0 1 0 6.8H6"
_ICONS = {
    "app": (16, f'<g fill="{{c}}">{_BLADES}</g>'),
    "save": (
        16,
        f'<g {_LINE} stroke-width="1.2">'
        '<path d="M2.5 3.5a1 1 0 0 1 1-1h7.6l2.4 2.4v7.6a1 1 0 0 1-1 1h-9a1 1 0 0 1-1-1Z"/>'
        '<path d="M5 2.7v3h5v-3M4.8 13.3V9h6.4v4.3"/></g>',
    ),
    "add": (16, f'<path {_LINE} stroke-width="1.3" d="M8 3.2v9.6M3.2 8h9.6"/>'),
    "expand": (10, f'<path {_LINE} stroke-width="1.2" d="M3.5 2l3 3-3 3"/>'),
    "collapse": (10, f'<path {_LINE} stroke-width="1.2" d="M2 3.5l3 3 3-3"/>'),
    "undo": (16, f'<path {_LINE} stroke-width="1.3" d="{_UNDO}"/>'),
    "redo": (
        16,
        f'<path {_LINE} stroke-width="1.3" transform="matrix(-1 0 0 1 16 0)" d="{_UNDO}"/>',
    ),
    "revert": (
        16,
        f'<path {_LINE} stroke-width="1.3" d="M3.4 5.6A5.2 5.2 0 1 1 2.8 8.6M3.2 2.4v3.4h3.4"/>',
    ),
    "panel": (
        16,
        f'<g {_LINE} stroke-width="1.2"><rect x="2" y="3" width="12" height="10" rx="1"/>'
        '<path d="M8.5 3v10"/></g>',
    ),
    # Shapes of a curve between two points
    "linear": (16, f'<path {_LINE} stroke-width="1.3" d="M2.5 13L13.5 3"/>'),
    "step": (16, f'<path {_LINE} stroke-width="1.3" d="M2.5 13h11V3"/>'),
    "slow-ends": (16, f'<path {_LINE} stroke-width="1.3" d="M2.5 13C8 13 8 3 13.5 3"/>'),
    "fast-start": (16, f'<path {_LINE} stroke-width="1.3" d="M2.5 13C4 5 7 3 13.5 3"/>'),
    "fast-end": (16, f'<path {_LINE} stroke-width="1.3" d="M2.5 13C9 13 12 11 13.5 3"/>'),
    "smooth": (
        16,
        f'<path {_LINE} stroke-width="1.3" d="M2 13.5C4.5 13.5 5 10.5 8 9S11.5 2.5 14 2.5"/>'
        '<circle cx="8" cy="9" r="1.9" fill="{c}"/>',
    ),
    "minimize": (10, f'<path {_LINE} d="M0.5 5.5h9"/>'),
    "close": (10, f'<path {_LINE} d="M0.5 0.5l9 9M9.5 0.5l-9 9"/>'),
}


def _pixmap(size: int, paint: Callable[[QPainter], None]) -> QPixmap:
    pixmap = QPixmap(QSize(size, size))
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    paint(painter)
    painter.end()
    return pixmap


def _drawing(name: str, color: str, size: int) -> QPixmap:
    box, body = _ICONS[name]
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {box} {box}">'
        f"{body.format(c=color)}</svg>"
    )
    return _pixmap(size, QSvgRenderer(svg.encode()).render)


def icon(name: str, color: str = TEXT) -> QIcon:
    result = QIcon()
    box = _ICONS[name][0]
    for scale in (1, 1.25, 1.5, 2, 3):
        size = round(box * scale)
        result.addPixmap(_drawing(name, color, size))
        result.addPixmap(_drawing(name, FAINT, size), QIcon.Mode.Disabled)
    return result


def dot_icon(color: str) -> QIcon:
    def paint(painter: QPainter) -> None:
        painter.setBrush(QColor(color))
        painter.drawEllipse(painter.viewport())

    result = QIcon()
    for size in (8, 10, 12, 16, 24):
        result.addPixmap(_pixmap(size, paint))
    return result


def app_icon() -> QIcon:
    """For the taskbar and tray. Blades on a colored disc, to stand out on light backgrounds too."""

    def paint(painter: QPainter) -> None:
        size = painter.viewport().width()
        painter.setBrush(QColor(ACCENT))
        painter.drawEllipse(painter.viewport())
        inner = round(size * 0.8)
        offset = (size - inner) // 2
        painter.drawPixmap(offset, offset, _drawing("app", "#ffffff", inner))

    result = QIcon()
    for size in (16, 20, 24, 32, 48, 64, 256):
        result.addPixmap(_pixmap(size, paint))
    return result


STYLE = f"""
#window {{ background: {BODY}; }}
#titleBar {{ background: {CHROME}; }}
#titleBar QToolButton {{ background: transparent; border: none; border-radius: 6px; }}
#titleBar QToolButton:hover {{ background: {HOVER}; }}
#titleBar QToolButton:checked {{ background: {HOVER}; }}
#titleBar QToolButton:pressed {{ background: {PRESSED}; }}
#titleBar QToolButton::menu-indicator {{ image: none; }}
#titleBar QToolButton#preset {{ color: {MUTED}; padding: 0 12px; }}
#titleBar QToolButton#preset:hover {{ color: {TEXT}; }}
#titleBar QToolButton#preset:checked {{ background: {ACCENT}; color: #ffffff; }}
#titleBar QToolButton#windowButton, #titleBar QToolButton#closeButton {{ border-radius: 0; }}
#titleBar QToolButton#closeButton:hover {{ background: #c42b1c; }}
#titleBar QToolButton#closeButton:pressed {{ background: #a3261a; }}
#titleBar QLabel {{ color: {MUTED}; }}
#message {{ color: {MUTED}; }}
#member {{ color: {MUTED}; }}
#chevron {{ background: transparent; border: none; border-radius: 4px; }}
#chevron:hover {{ background: {HOVER}; }}
#dropOut {{ color: {MUTED}; border: 1px dashed {FAINT}; border-radius: 6px; }}
#rpm, #temp {{ color: {MUTED}; }}
#rpm[warning="true"] {{ color: {WARNING}; }}
QLabel#mode {{ color: {MUTED}; }}
QLabel#mode[warning="true"], #hint[warning="true"] {{ color: {WARNING}; }}
#hint {{ color: {MUTED}; }}
#separator {{ background: {BORDER}; }}
QToolButton#mode, QToolButton#source {{
    background: transparent; border: none; border-radius: 4px; padding: 0 8px; color: {MUTED};
}}
QToolButton#mode:hover, QToolButton#source:hover {{ background: {HOVER}; color: {TEXT}; }}
QToolButton#mode:checked {{ background: {ACCENT}; color: #ffffff; }}
QToolButton#source {{ border: 1px solid transparent; padding: 3px 22px 3px 6px; }}
QToolButton#source:checked {{ background: {HOVER}; border-color: {FAINT}; color: {TEXT}; }}
QToolButton#source::menu-button {{ border: none; width: 18px; }}
QToolButton#source::menu-arrow {{ image: url("{_CHEVRON}"); width: 10px; height: 10px; }}
#hold {{
    background: {HOVER}; border: none; border-radius: 4px; padding: 3px 20px 3px 8px; color: {TEXT};
}}
#hold::menu-indicator {{
    image: url("{_CHEVRON}"); width: 10px; height: 10px;
    subcontrol-origin: padding; subcontrol-position: center right; right: 5px;
}}
#holding {{ color: {WARNING}; }}
#addCurve, #history {{ background: transparent; border: none; border-radius: 4px; }}
#addCurve:hover, #history:hover {{ background: {HOVER}; }}
QSpinBox {{
    background: {HOVER}; border: 1px solid transparent; border-radius: 4px;
    padding: 1px 4px; color: {TEXT}; selection-background-color: {ACCENT};
}}
QSpinBox:focus {{ background: {CHROME}; border-color: {ACCENT}; }}
QMenu::indicator {{ width: 14px; height: 14px; margin-left: 6px; }}
QMenu::indicator:non-exclusive {{ border: 1px solid {FAINT}; border-radius: 4px; }}
QMenu::indicator:non-exclusive:checked {{
    background: {ACCENT}; border-color: {ACCENT}; image: url("{_CHECK}");
}}
QMenu::icon {{ padding: 2px; margin-left: 6px; border-radius: 4px; }}
QMenu::icon:checked {{ background: {ACCENT}; }}
QMenu {{ background: {POPUP}; color: {TEXT}; border: 1px solid {BORDER}; padding: 4px; }}
QMenu::item {{ padding: 5px 20px 5px 12px; border-radius: 4px; }}
QMenu::item:selected {{ background: {HOVER}; }}
QMenu::item:disabled {{ color: {FAINT}; }}
QMenu::separator {{ height: 1px; background: {BORDER}; margin: 4px 8px; }}
QTreeWidget {{ background: {CHROME}; border: 1px solid {BORDER}; border-radius: 6px; outline: 0; }}
QTreeWidget::item {{ height: 24px; }}
QTreeWidget::indicator, QCheckBox::indicator {{
    width: 14px; height: 14px; border: 1px solid {FAINT}; border-radius: 4px;
}}
QTreeWidget::indicator:hover, QCheckBox::indicator:hover {{ border-color: {TEXT}; }}
QTreeWidget::indicator:checked, QCheckBox::indicator:checked {{
    background: {ACCENT}; border-color: {ACCENT}; image: url("{_CHECK}");
}}
QHeaderView::section {{ background: {CHROME}; color: {MUTED}; border: none; padding: 4px 6px; }}
QToolTip {{ background: {POPUP}; color: {TEXT}; border: 1px solid {BORDER}; padding: 3px 5px; }}
"""


def set_property(widget: QWidget, name: str, value: bool) -> None:
    """Change a property that the style sheet depends on, and update the look."""
    if widget.property(name) != value:
        widget.setProperty(name, value)
        widget.style().unpolish(widget)
        widget.style().polish(widget)


def text_width(widget: QWidget, text: str) -> int:
    """Room the widget needs to show the text."""
    widget.ensurePolished()
    return widget.fontMetrics().horizontalAdvance(text) + 2


def apply(app: QApplication) -> None:
    # Make dialogs and their standard title bars dark too
    app.styleHints().setColorScheme(Qt.ColorScheme.Dark)
    palette = QPalette()
    role = QPalette.ColorRole
    for color, roles in (
        (BODY, (role.Window,)),
        (POPUP, (role.Base, role.Button, role.ToolTipBase)),
        (TEXT, (role.WindowText, role.Text, role.ButtonText, role.ToolTipText)),
        (ACCENT, (role.Accent, role.Highlight, role.Link)),
        ("#ffffff", (role.HighlightedText,)),
    ):
        for each in roles:
            palette.setColor(each, QColor(color))
    app.setPalette(palette)
    font = QFont(app.font())
    font.setFamilies(FONTS)
    font.setPointSizeF(FONT_SIZE)
    app.setStyleSheet(STYLE)
    app.setFont(font)
    app.setWindowIcon(app_icon())
