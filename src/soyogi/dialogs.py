"""Dialogs: questions, making a group and choosing the temperatures to show."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from soyogi import APP_NAME
from soyogi.backend import Temp
from soyogi.config import TempSettings
from soyogi.controller import Controller
from soyogi.i18n import tr
from soyogi.texts import escaped, number

TITLE_TEMPS = 3  # Up to this many temperatures go in the title bar


def ask_name(parent: QWidget, title: str, label: str, current: str = "") -> str | None:
    """None if it was cancelled or left empty."""
    name, ok = QInputDialog.getText(parent, title, label, text=current)
    return name.strip() or None if ok else None


def confirm(parent: QWidget, text: str) -> bool:
    return QMessageBox.question(parent, APP_NAME, text) == QMessageBox.StandardButton.Yes


def warn(parent: QWidget, text: str) -> None:
    QMessageBox.warning(parent, APP_NAME, text)


def base_name(name: str) -> str:
    """The "Chassis Fan" part of "Chassis Fan 1". Suggested as a group name."""
    return name.rstrip(" 0123456789") or name


class GroupDialog(QDialog):
    """Asks for a group's name and the fans to put in it."""

    def __init__(
        self, parent: QWidget | None, fans: dict[str, str], first: str, used_names: list[str]
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("Create group"))
        self._used_names = used_names
        base = base_name(fans[first])
        self._name = QLineEdit(base)
        self._name.selectAll()
        self._boxes: dict[str, QCheckBox] = {}
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(tr("Group name:")))
        layout.addWidget(self._name)
        layout.addWidget(QLabel(tr("Fans in the group:")))
        for fan_id, name in fans.items():
            box = QCheckBox(escaped(name))
            # Preselect names that differ only in the number, like "Chassis Fan 1" and "... 2"
            box.setChecked(fan_id == first or base_name(name) == base)
            box.toggled.connect(self._validate)
            layout.addWidget(box)
            self._boxes[fan_id] = box
        buttons, self._ok = _buttons(self)
        layout.addWidget(buttons)
        self._name.textChanged.connect(self._validate)
        self._validate()

    def _validate(self) -> None:
        name = self.group_name()
        self._ok.setEnabled(bool(name and self.fan_ids()) and name not in self._used_names)

    def group_name(self) -> str:
        return self._name.text().strip()

    def fan_ids(self) -> list[str]:
        return [fan_id for fan_id, box in self._boxes.items() if box.isChecked()]


class TempDialog(QDialog):
    """Chooses the temperatures to show."""

    def __init__(self, parent: QWidget | None, controller: Controller) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("Temperatures to show"))
        self.resize(520, 520)
        self._shown = {t.id: t.label for t in controller.config.temps or ()}
        self._labels = controller.config.temp_labels
        self._items: dict[str, QTreeWidgetItem] = {}
        self._status = QLabel(tr("Looking for temperature sensors..."))
        self._status.setWordWrap(True)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels([tr("Sensor"), tr("Now"), tr("Name to show")])
        self.tree.setIndentation(12)
        self.tree.setEditTriggers(QTreeWidget.EditTrigger.NoEditTriggers)
        self.tree.itemDoubleClicked.connect(self._edit_label)
        buttons, self._ok = _buttons(self)
        self._ok.setEnabled(False)
        layout = QVBoxLayout(self)
        layout.addWidget(self.tree)
        layout.addWidget(self._status)
        layout.addWidget(buttons)
        controller.temps_listed.connect(self._fill)
        controller.request_temps()

    def _fill(self, temps: list[tuple[Temp, float]], error: str) -> None:
        if self._items:
            return
        if error:
            self._status.setText(tr("Could not get the temperatures: {error}").format(error=error))
            return
        # Names chosen before are kept, even while the temperature is not shown
        entries = [
            (t.source, t.name, t.id, self._labels.get(t.id, t.label), value) for t, value in temps
        ]
        # Keep removed disks etc. in the list, so that the selection does not vanish by itself
        found = {temp.id for temp, _ in temps}
        entries += [
            (tr("Not readable now"), label, temp_id, label, None)
            for temp_id, label in self._shown.items()
            if temp_id not in found
        ]
        sources: dict[str, QTreeWidgetItem] = {}
        for source, name, temp_id, label, value in entries:
            if source not in sources:
                sources[source] = QTreeWidgetItem(self.tree, [source])
                sources[source].setFirstColumnSpanned(True)
                sources[source].setExpanded(True)
            now = number(value) if value is None else f"{number(value)}°"
            item = QTreeWidgetItem(sources[source], [name, now, label])
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsEditable)
            checked = temp_id in self._shown
            item.setCheckState(0, Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
            self._items[temp_id] = item
        self.tree.resizeColumnToContents(0)
        self.tree.resizeColumnToContents(1)
        text = tr("Double-click a name to change it. {count} or more are placed below the fans.")
        self._status.setText(text.format(count=TITLE_TEMPS + 1))
        self._ok.setEnabled(True)

    def _edit_label(self, item: QTreeWidgetItem, column: int) -> None:
        if column == 2 and item.parent() is not None:
            self.tree.editItem(item, column)

    def selected(self) -> list[TempSettings]:
        return [
            TempSettings(temp_id, item.text(2).strip() or item.text(0))
            for temp_id, item in self._items.items()
            if item.checkState(0) == Qt.CheckState.Checked
        ]


def _buttons(dialog: QDialog) -> tuple[QDialogButtonBox, QWidget]:
    """OK and Cancel, and the OK button on its own."""
    ok, cancel = QDialogButtonBox.StandardButton.Ok, QDialogButtonBox.StandardButton.Cancel
    buttons = QDialogButtonBox(ok | cancel)
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    return buttons, buttons.button(ok)
