"""The main window, and the tray icon."""

from __future__ import annotations

import os

from PySide6.QtGui import QAction, QActionGroup
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMenu,
    QSystemTrayIcon,
    QVBoxLayout,
    QWidget,
)

from soyogi import APP_NAME, dialogs, i18n, texts, theme, winutil
from soyogi.controller import Controller
from soyogi.editor import Editor
from soyogi.fanlist import FanList
from soyogi.frame import CompactWindow, tool_button
from soyogi.i18n import tr
from soyogi.presetbar import PresetBar


class MainWindow(CompactWindow):
    def __init__(self, controller: Controller, can_autostart: bool = True) -> None:
        super().__init__()
        self.controller = controller
        self.launch_args: list[str] = []  # Arguments to pass on when restarting
        self._quitting = False
        self._hint_shown = False
        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(theme.app_icon())

        self.editor = Editor(controller)
        self.fan_list = FanList(controller)
        self.presets = PresetBar(controller, self.editor.flush)
        self._make_title_bar()
        self._make_body()
        self.title_bar.logo.setMenu(self._make_menu(can_autostart))
        self.tray = QSystemTrayIcon(self.windowIcon(), self)
        self.tray_menu = QMenu()
        self.tray.setContextMenu(self.tray_menu)
        self.tray.activated.connect(self._on_tray)
        self.tray.show()

        self.fan_list.selected.connect(self.editor.edit)
        self.fan_list.clicked.connect(lambda: self.set_editor_open(True))
        self.editor.restored.connect(self.fan_list.reveal)
        self.editor.temps_requested.connect(self.choose_temps)
        controller.ready.connect(self.rebuild_fans)
        controller.fans_changed.connect(self.rebuild_fans)
        controller.updated.connect(self.show_readings)
        controller.targets_changed.connect(self.show_targets)
        controller.presets_changed.connect(self.rebuild_presets)
        controller.temps_changed.connect(self.rebuild_temps)
        controller.problem.connect(self._show_problem)
        self.rebuild_presets()
        self.rebuild_fans()

    def _make_title_bar(self) -> None:
        """Presets on the left, temperatures and the button of the edit pane on the right."""
        self.title_temps = QHBoxLayout()
        self.title_temps.setSpacing(12)
        self.editor_button = tool_button("panel", tr("Show or hide the edit pane"))
        self.editor_button.setCheckable(True)
        self.editor_button.setChecked(self.controller.config.editor_open)
        self.editor_button.clicked.connect(self.set_editor_open)
        content = self.title_bar.content
        content.addWidget(self.presets)
        content.addSpacing(24)
        content.addStretch()
        content.addLayout(self.title_temps)
        content.addSpacing(8)
        content.addWidget(self.editor_button)

    def _make_body(self) -> None:
        self.message = QLabel(tr("Looking for fans..."))
        self.message.setObjectName("message")
        self.message.setWordWrap(True)
        self.message.setMinimumWidth(320)
        self.temp_area = QWidget()
        self.temp_grid = QGridLayout(self.temp_area)
        self.temp_grid.setContentsMargins(0, 8, 0, 0)
        self.temp_grid.setHorizontalSpacing(12)
        self.temp_grid.setVerticalSpacing(4)
        self.temp_labels: list[QLabel] = []
        left = QVBoxLayout()
        left.setSpacing(0)
        for widget in (self.message, self.fan_list, self.temp_area):
            left.addWidget(widget)
        left.addStretch()

        separator = QFrame()
        separator.setObjectName("separator")
        separator.setFixedWidth(1)
        self.editor_area = QWidget()
        right = QHBoxLayout(self.editor_area)
        right.setContentsMargins(12, 0, 0, 0)
        right.setSpacing(12)
        right.addWidget(separator)
        right.addWidget(self.editor)
        self.editor_area.hide()  # Shown once the fans have been found

        columns = QHBoxLayout()
        columns.setSpacing(0)
        columns.addLayout(left, 1)
        columns.addWidget(self.editor_area)
        self.body.addLayout(columns)

    def _make_menu(self, can_autostart: bool) -> QMenu:
        menu = QMenu(self)
        self.show_hidden = menu.addAction(tr("Show hidden fans"))
        self.show_hidden.setCheckable(True)
        self.show_hidden.toggled.connect(self.rebuild_fans)
        self.autostart = menu.addAction(tr("Start when signing in to Windows"))
        self.autostart.setCheckable(True)
        self.autostart.setEnabled(can_autostart)
        self.autostart.setChecked(can_autostart and winutil.task_exists())
        self.autostart.triggered.connect(self._set_autostart)
        menu.addAction(tr("Choose temperatures to show..."), self.choose_temps)
        languages = menu.addMenu(tr("Language"))
        group = QActionGroup(languages)
        for code, name in i18n.languages().items():
            action = QAction(name, group, checkable=True)
            action.setChecked(code == self.controller.config.language)
            action.triggered.connect(lambda _=False, c=code: self._set_language(c))
            languages.addAction(action)
        menu.addSeparator()
        self._add_exits(menu)
        return menu

    def _add_exits(self, menu: QMenu) -> None:
        menu.addAction(tr("Restart"), self.restart)
        menu.addAction(tr("Quit (returns the fans to their original control)"), self.quit)

    # --- Updating the display ---

    def rebuild_fans(self) -> None:
        controller = self.controller
        if not controller.is_ready:
            if controller.error:
                self.message.setText(controller.error)
            return
        self.fan_list.shows_hidden = self.show_hidden.isChecked()
        self.fan_list.rebuild()
        has_fans = bool(self.fan_list.rows)
        has_board = any(not fan.is_gpu for fan in controller.fans.values())
        self.message.setText(
            tr("No controllable fans were found.")
            if has_board
            else tr(
                "No motherboard fans were found. Check the PawnIO driver and administrator rights."
            )
        )
        self.message.setVisible(not has_fans or not has_board)
        self.editor_area.setVisible(has_fans and controller.config.editor_open)
        self.rebuild_temps()

    def rebuild_temps(self) -> None:
        for label in self.temp_labels:
            label.hide()
            label.deleteLater()
        temps = self.controller.temps()
        in_title = len(temps) <= dialogs.TITLE_TEMPS
        self.temp_labels = [QLabel() for _ in temps]
        widths = []
        for label, (name, _) in zip(self.temp_labels, temps):
            label.setObjectName("temp")
            label.setParent(self.title_bar if in_title else self.temp_area)
            widths.append(theme.text_width(label, f"{name} 000°"))
        if in_title:
            for label, width in zip(self.temp_labels, widths):
                label.setFixedWidth(width)
                self.title_temps.addWidget(label)
        else:
            width, gap = max(widths), self.temp_grid.horizontalSpacing()
            columns = max(1, (self.fan_list.sizeHint().width() + gap) // (width + gap))
            for i, label in enumerate(self.temp_labels):
                label.setFixedWidth(width)
                self.temp_grid.addWidget(label, i // columns, i % columns)
        for label in self.temp_labels:
            label.show()
        self.temp_area.setVisible(not in_title)
        self.show_targets()  # These mention the names too
        self.show_readings()

    def rebuild_presets(self) -> None:
        self.presets.rebuild()
        self.tray_menu.clear()
        group = QActionGroup(self.tray_menu)
        for name in self.controller.config.presets:
            action = QAction(texts.escaped(name), group, checkable=True)
            action.setChecked(name == self.controller.config.active)
            action.triggered.connect(lambda _=False, n=name: self.presets.select(n))
            self.tray_menu.addAction(action)
        self.tray_menu.addSeparator()
        self.tray_menu.addAction(tr("Open the window"), self.show_window)
        self._add_exits(self.tray_menu)
        self.editor.show_history()

    def show_targets(self) -> None:
        self.fan_list.show_targets()
        self.editor.show_target()
        self.presets.show_state()

    def show_readings(self) -> None:
        self.fan_list.show_readings()
        self.editor.show_reading()
        temps = [f"{name} {texts.number(value)}°" for name, value in self.controller.temps()]
        for label, text in zip(self.temp_labels, temps):
            label.setText(text)
        preset = self.controller.config.active or tr("No preset")
        self.tray.setToolTip("\n".join([f"{APP_NAME}: {preset}", *temps[:5]]))

    def _show_problem(self, text: str) -> None:
        self.tray.showMessage(APP_NAME, text, QSystemTrayIcon.MessageIcon.Warning)

    # --- Actions ---

    def set_editor_open(self, is_open: bool) -> None:
        self.controller.set_editor_open(is_open)
        self.editor_button.setChecked(is_open)
        self.editor_area.setVisible(is_open and bool(self.fan_list.rows))

    def choose_temps(self) -> None:
        dialog = dialogs.TempDialog(self, self.controller)
        if dialog.exec():
            self.controller.set_temps(dialog.selected())
        dialog.deleteLater()

    def _set_language(self, code: str) -> None:
        if code == self.controller.config.language:
            return
        self.controller.set_language(code)
        text = tr("The language changes when Soyogi is started again. Restart now?")
        if dialogs.confirm(self, text):
            self.restart()

    def _set_autostart(self, enabled: bool) -> None:
        if not (winutil.create_task() if enabled else winutil.delete_task()):
            dialogs.warn(self, tr("Could not change whether to start at sign-in."))
        self.autostart.setChecked(winutil.task_exists())

    # --- Window and tray ---

    def _on_tray(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            self.show_window()

    def show_window(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def closeEvent(self, event) -> None:
        if self._quitting or not self.tray.isVisible():
            super().closeEvent(event)
            return
        event.ignore()
        self.hide()
        if not self._hint_shown:
            self._hint_shown = True
            self.tray.showMessage(APP_NAME, tr("Soyogi keeps running in the tray."))

    def restart(self) -> None:
        """Start a new process and quit. The new one waits for this one to exit before it begins."""
        args = ["--replace", str(os.getpid()), *self.launch_args]
        if self.isVisible():
            args.append(f"--position={self.x()},{self.y()}")
        else:
            args.append("--tray")
        winutil.launch_app(args)
        self.quit()

    def quit(self) -> None:
        self.editor.flush()
        self._quitting = True
        self.tray.hide()
        QApplication.quit()
