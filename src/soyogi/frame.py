"""A window whose standard title bar is replaced with our own.

Only the title part is removed; the standard shadow and rounded corners of Windows stay.
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes

from PySide6.QtCore import QPoint, QSize, Qt
from PySide6.QtWidgets import QHBoxLayout, QLayout, QToolButton, QVBoxLayout, QWidget

from soyogi import theme
from soyogi.i18n import tr

HEIGHT = 40
WM_NCCALCSIZE = 0x0083
WM_NCHITTEST = 0x0084
HTCLIENT = 1
HTCAPTION = 2
SWP_FRAMECHANGED_ONLY = 0x0001 | 0x0002 | 0x0004 | 0x0010 | 0x0020

_user32 = ctypes.WinDLL("user32")
_user32.DefWindowProcW.argtypes = (
    wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM,
)  # fmt: skip
_user32.DefWindowProcW.restype = ctypes.c_ssize_t
_user32.SetWindowPos.argtypes = (
    wintypes.HWND, wintypes.HWND, *(ctypes.c_int,) * 4, wintypes.UINT,
)  # fmt: skip
_user32.ScreenToClient.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.POINT))


def tool_button(icon_name: str, tooltip: str) -> QToolButton:
    button = QToolButton()
    button.setIcon(theme.icon(icon_name))
    button.setIconSize(QSize(16, 16))
    button.setFixedSize(32, 28)
    button.setToolTip(tooltip)
    button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
    return button


class TitleBar(QWidget):
    """From the left: the logo, `content` (filled in by the caller) and the window buttons."""

    def __init__(self, window: QWidget) -> None:
        super().__init__(window)
        self.setObjectName("titleBar")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setFixedHeight(HEIGHT)
        self.logo = tool_button("app", tr("Menu"))
        self.logo.setIcon(theme.icon("app", theme.ACCENT))
        self.logo.setIconSize(QSize(18, 18))
        self.logo.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.content = QHBoxLayout()
        self.content.setSpacing(2)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(5, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.logo)
        layout.addSpacing(4)
        layout.addLayout(self.content, 1)
        layout.addSpacing(8)
        for name, tooltip, handler in (
            ("minimize", tr("Minimize"), window.showMinimized),
            ("close", tr("Close (keeps running in the tray)"), window.close),
        ):
            button = tool_button(name, tooltip)
            button.setObjectName("closeButton" if name == "close" else "windowButton")
            button.setIconSize(QSize(10, 10))
            button.setFixedSize(42, HEIGHT)
            button.clicked.connect(lambda _=False, h=handler: h())
            layout.addWidget(button)

    def is_draggable_at(self, position: QPoint) -> bool:
        return not isinstance(self.childAt(position), QToolButton)


class CompactWindow(QWidget):
    """A window that fits its contents exactly and cannot be resized."""

    def __init__(self) -> None:
        super().__init__(None, Qt.WindowType.Window)
        self.setWindowFlag(Qt.WindowType.WindowMaximizeButtonHint, False)
        self.setObjectName("window")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.title_bar = TitleBar(self)
        self.body = QVBoxLayout()
        self.body.setContentsMargins(14, 8, 14, 10)
        self.body.setSpacing(0)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.title_bar)
        layout.addLayout(self.body)
        layout.setSizeConstraint(QLayout.SizeConstraint.SetFixedSize)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        # Have the frame recalculated now that nativeEvent() is in effect
        _user32.SetWindowPos(int(self.winId()), None, 0, 0, 0, 0, SWP_FRAMECHANGED_ONLY)

    def nativeEvent(self, _event_type, message):
        msg = wintypes.MSG.from_address(int(message))
        if msg.message == WM_NCCALCSIZE and msg.wParam:
            # lParam starts with a rectangle: the whole window on entry, the client area on return
            rect = wintypes.RECT.from_address(msg.lParam)
            top = rect.top
            result = _user32.DefWindowProcW(msg.hWnd, msg.message, msg.wParam, msg.lParam)
            rect.top = top
            return True, result
        if msg.message == WM_NCHITTEST:
            point = wintypes.POINT(
                ctypes.c_short(msg.lParam & 0xFFFF).value,
                ctypes.c_short(msg.lParam >> 16 & 0xFFFF).value,
            )
            _user32.ScreenToClient(msg.hWnd, ctypes.byref(point))
            scale = self.devicePixelRatioF()
            position = QPoint(int(point.x / scale), int(point.y / scale))
            if self.title_bar.rect().contains(position):
                draggable = self.title_bar.is_draggable_at(position)
                return True, HTCAPTION if draggable else HTCLIENT
        return False, 0
