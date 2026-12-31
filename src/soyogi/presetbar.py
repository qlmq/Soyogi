"""The presets in the title bar, and the buttons that save them."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QPoint, Qt
from PySide6.QtWidgets import QHBoxLayout, QMenu, QToolButton, QWidget

from soyogi import dialogs, theme
from soyogi.controller import Controller
from soyogi.frame import tool_button
from soyogi.i18n import tr
from soyogi.texts import escaped


class PresetBar(QWidget):
    def __init__(self, controller: Controller, flush: Callable[[], None]) -> None:
        """`flush` hands over changes that are still being edited."""
        super().__init__()
        self._controller = controller
        self._flush = flush
        self.buttons: dict[str, QToolButton] = {}
        self._presets = QHBoxLayout()
        self._presets.setSpacing(2)
        self.save_button = tool_button("save", tr("Save to the selected preset"))
        self.save_button.clicked.connect(self._overwrite)
        self.save_as_button = tool_button("add", tr("Save the current settings as a new preset"))
        self.save_as_button.clicked.connect(self._save_as)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)
        layout.addLayout(self._presets)
        layout.addWidget(self.save_button)
        layout.addWidget(self.save_as_button)
        self.rebuild()

    def rebuild(self) -> None:
        for button in self.buttons.values():
            self._presets.removeWidget(button)
            button.hide()
            button.deleteLater()
        self.buttons = {name: self._make_button(name) for name in self._controller.config.presets}
        for button in self.buttons.values():
            self._presets.addWidget(button)
        self.show_state()

    def _make_button(self, name: str) -> QToolButton:
        button = QToolButton()
        button.setObjectName("preset")
        button.setCheckable(True)
        button.setFixedHeight(28)
        # Keep the width the same when the mark for changes appears
        button.setMinimumWidth(theme.text_width(button, f"{name} *") + 24)
        button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        button.setToolTip(
            tr(
                "When selected, click again to return all changed fans to the saved settings\n"
                "Right-click to rename or delete"
            )
        )
        button.clicked.connect(lambda: self.select(name))
        button.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        button.customContextMenuRequested.connect(
            lambda position: self.show_menu(name, button.mapToGlobal(position))
        )
        return button

    def show_state(self) -> None:
        """Mark the selected preset, and whether the settings have been changed since."""
        active = self._controller.config.active
        modified = self._controller.is_modified()
        for name, button in self.buttons.items():
            button.setChecked(name == active)
            button.setText(escaped(f"{name} *" if name == active and modified else name))
        self.save_button.setEnabled(modified)
        self.save_as_button.setEnabled(self._controller.is_ready)

    def select(self, name: str) -> None:
        if self._controller.is_ready:
            self._flush()  # Undo can bring back even the last change after a reset
            self._controller.select_preset(name)
        self.show_state()  # Pressing the selected one does not deselect it

    def _overwrite(self) -> None:
        self._flush()
        if self._controller.config.active is not None:
            self._controller.save_preset(self._controller.config.active)

    def _save_as(self) -> None:
        name = dialogs.ask_name(self.window(), tr("Save preset"), tr("Preset name:"))
        if name is None:
            return
        if name in self._controller.config.presets and not dialogs.confirm(
            self.window(), tr("Overwrite \"{name}\"?").format(name=name)
        ):
            return
        self._flush()
        self._controller.save_preset(name)

    def show_menu(self, name: str, position: QPoint) -> None:
        menu = QMenu(self)
        menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        menu.addAction(tr("Rename..."), lambda: self._rename(name))
        menu.addAction(tr("Delete"), lambda: self._delete(name))
        menu.popup(position)

    def _rename(self, name: str) -> None:
        new = dialogs.ask_name(self.window(), tr("Rename preset"), tr("New name:"), name)
        if new is None or new == name:
            return
        if new in self._controller.config.presets:
            dialogs.warn(self.window(), tr("\"{name}\" already exists.").format(name=new))
            return
        self._controller.rename_preset(name, new)

    def _delete(self, name: str) -> None:
        if dialogs.confirm(self.window(), tr("Delete \"{name}\"?").format(name=name)):
            self._controller.delete_preset(name)
