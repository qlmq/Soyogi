"""The list of fans and groups on the left: selecting, reordering, grouping and naming them."""

from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import QMimeData, QPoint, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QDrag, QPainter
from PySide6.QtWidgets import (
    QApplication,
    QGridLayout,
    QLabel,
    QMenu,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from soyogi import dialogs, texts, theme
from soyogi.backend import Reading
from soyogi.controller import Controller
from soyogi.curve import CurveSet
from soyogi.i18n import tr

ROW_HEIGHT = 28
MEMBER_INDENT = 24  # Indent of the line that shows an insertion inside a group
LINE_WIDTH = 2
MODE_WIDTH = 100  # Column that says fixed, curve etc.


@dataclass(frozen=True)
class Dragged:
    """What is being dragged: one fan or a whole group."""

    fan_id: str | None = None
    group: str | None = None


@dataclass(frozen=True)
class DropTarget:
    """What dropping here does.

    insert: place before or after `anchor` (at the bottom if None), in `group` (in none if None)
    join: add to the end of `group`
    pair: make a new group with the fan `anchor`
    """

    action: str
    group: str | None = None
    anchor: str | None = None
    after: bool = False


class FanList(QWidget):
    selected = Signal(str, object)  # Name and fans of the row to edit; "" and [] without any
    clicked = Signal()

    def __init__(self, controller: Controller) -> None:
        super().__init__()
        self.controller = controller
        self.shows_hidden = False
        self.rows: list[FanRow] = []
        self.area = FanArea([])
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.addWidget(self.area)

    # --- Rows ---

    def rebuild(self) -> None:
        controller, config, old = self.controller, self.controller.config, self.area
        fans = controller.ordered_fans() if self.shows_hidden else controller.visible_fans()
        members: dict[tuple[str, str], list[str]] = {}  # A group appears at its first fan
        for fan in fans:
            settings = config.fans[fan.id]
            is_single = settings.group is None or settings.hidden
            key = ("fan", fan.id) if is_single else ("group", settings.group)
            members.setdefault(key, []).append(fan.id)
        self.rows = []
        for (kind, key), fan_ids in members.items():
            if kind == "fan":
                self.rows.append(FanRow(self, fan_ids))
                continue
            self.rows.append(FanRow(self, fan_ids, group=key))
            if key in config.expanded:
                self.rows += [FanRow(self, [fan_id], parent_group=key) for fan_id in fan_ids]
        self.area = FanArea(self.rows)
        self._layout.replaceWidget(old, self.area)
        self.area.show()  # The layout would do this only later, and count it as empty until then
        old.hide()
        old.deleteLater()
        self.select(self._same_row(old.selected))

    def _same_row(self, old: FanRow | None) -> FanRow | None:
        """The row selected before a rebuild, or else one with the same fan, or the first."""
        if old is not None:
            for row in self.rows:
                if row.group == old.group and (row.group or row.fan_ids == old.fan_ids):
                    return row
            for row in self.rows:
                if old.fan_ids[0] in row.fan_ids:
                    return row
        return self.rows[0] if self.rows else None

    def select(self, row: FanRow | None) -> None:
        self.area.selected = row
        self.area.update()
        if row is None:
            self.selected.emit("", [])
        else:
            self.selected.emit(row.name.text(), row.fan_ids)

    def click(self, row: FanRow) -> None:
        self.select(row)
        self.clicked.emit()

    def reveal(self, fan_ids: list[str]) -> None:
        """Select a row with these fans, unless the selected one already has some of them."""
        current = self.area.selected
        if not fan_ids or current is None or set(fan_ids) & set(current.fan_ids):
            return
        rows = [row for row in self.rows if fan_ids[0] in row.fan_ids]
        if rows:
            self.select(next((row for row in rows if row.fan_ids == fan_ids), rows[0]))

    def show_targets(self) -> None:
        for row in self.rows:
            row.show_target()

    def show_readings(self) -> None:
        for row in self.rows:
            row.show_reading()

    # --- Dragging ---

    def drag(self, row: FanRow, position: QPoint) -> None:
        area = self.area
        drag = QDrag(area)
        data = QMimeData()
        data.setText(row.name.text())
        drag.setMimeData(data)
        drag.setPixmap(row.name.grab())
        drag.setHotSpot(position)
        dragged = Dragged(group=row.group) if row.group else Dragged(fan_id=row.fan_ids[0])
        area.dragged, area.dropped = dragged, None
        # If the last group is open, there is no room below it to drop on, so show a frame
        ends_in_group = area.rows[-1].is_member
        area.drop_out.setVisible(row.is_member or (row.group is None and ends_in_group))
        drag.exec(Qt.DropAction.MoveAction)
        area.dragged = None
        area.drop_out.hide()
        if area.dropped is not None:
            self.drop(dragged, area.dropped)

    def drop(self, dragged: Dragged, target: DropTarget) -> None:
        controller = self.controller
        if dragged.group is not None:
            controller.move_group(dragged.group, target.anchor, target.after)
        elif target.action == "join":
            controller.join_group(dragged.fan_id, target.group)
        elif target.action == "pair":
            suggested = dialogs.base_name(controller.config.fans[target.anchor].name)
            group = self._ask_group_name(tr("Create group"), suggested)
            if group is not None:
                controller.set_group([target.anchor], group)
                controller.join_group(dragged.fan_id, group)
        else:
            controller.move_fan(dragged.fan_id, target.group, target.anchor, target.after)

    # --- Menu ---

    def show_menu(self, row: FanRow, position: QPoint) -> None:
        controller, fan_id = self.controller, row.fan_ids[0]
        menu = QMenu(self)
        menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        if row.group is not None:
            fan_ids = controller.config.group_ids(row.group)
            menu.addAction(tr("Rename group..."), lambda: self.rename(row))
            menu.addAction(tr("Ungroup"), lambda: controller.set_group(fan_ids, None))
            menu.popup(position)
            return
        menu.addAction(tr("Rename..."), lambda: self.rename(row))
        if not row.is_hidden:
            if not row.is_member:
                menu.addAction(tr("Create group..."), lambda: self._create_group(fan_id))
            groups = [g for g in controller.config.groups() if g != row.parent_group]
            if groups:
                join = menu.addMenu(tr("Move to group"))
                for group in groups:
                    text = texts.escaped(group)
                    join.addAction(text, lambda g=group: controller.join_group(fan_id, g))
            if row.is_member:
                text = tr("Remove from the group")
                menu.addAction(text, lambda: controller.set_group([fan_id], None))
        menu.addSeparator()
        text = tr("Show") if row.is_hidden else tr("Hide")
        menu.addAction(text, lambda: controller.set_hidden(fan_id, not row.is_hidden))
        menu.popup(position)

    def rename(self, row: FanRow) -> None:
        if row.group is not None:
            new = self._ask_group_name(tr("Rename group"), row.group, own=row.group)
            if new is not None and new != row.group:
                self.controller.rename_group(row.group, new)
            return
        name = self.controller.config.fans[row.fan_ids[0]].name
        new = dialogs.ask_name(self.window(), tr("Rename fan"), tr("New name:"), name)
        if new is not None:
            self.controller.rename_fan(row.fan_ids[0], new)

    def _ask_group_name(self, title: str, suggested: str, own: str | None = None) -> str | None:
        """Asks for a name that no other group has. `own` is the group's current name."""
        name = dialogs.ask_name(self.window(), title, tr("Group name:"), suggested)
        while name != own and name in self.controller.config.groups():
            label = tr("\"{name}\" already exists. Another name:").format(name=name)
            name = dialogs.ask_name(self.window(), title, label, name)
        return name

    def _create_group(self, fan_id: str) -> None:
        controller, settings = self.controller, self.controller.config.fans
        fans = {
            f.id: settings[f.id].name
            for f in controller.visible_fans()
            if settings[f.id].group is None
        }
        dialog = dialogs.GroupDialog(self.window(), fans, fan_id, controller.config.groups())
        if dialog.exec():
            controller.create_group(dialog.group_name(), dialog.fan_ids(), like=fan_id)
        dialog.deleteLater()


class NameLabel(QLabel):
    """The name in a row. Drag it to reorder fans or move them between groups."""

    def __init__(self, row: FanRow, text: str) -> None:
        super().__init__(text)
        self._row = row
        self._pressed: QPoint | None = None
        self.setObjectName("member" if row.is_member else "name")
        self.setContentsMargins(12 if row.is_member else 0, 0, 0, 0)
        self.setMinimumHeight(ROW_HEIGHT)
        self.setToolTip(
            tr("Drag to reorder, double-click to rename, right-click for the menu")
            if row.group is not None
            else tr(
                "Drag to reorder or move to a group, double-click to rename, "
                "right-click for the menu"
            )
        )

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._pressed = event.position().toPoint()

    def mouseMoveEvent(self, event) -> None:
        if self._pressed is None:
            return
        moved = event.position().toPoint() - self._pressed
        if moved.manhattanLength() >= QApplication.startDragDistance():
            position, self._pressed = self._pressed, None
            self._row.fan_list.drag(self._row, position)

    def mouseReleaseEvent(self, _event) -> None:
        if self._pressed is not None:
            self._pressed = None
            self._row.fan_list.click(self._row)

    def mouseDoubleClickEvent(self, _event) -> None:
        self._row.fan_list.rename(self._row)

    def contextMenuEvent(self, event) -> None:
        self._row.fan_list.show_menu(self._row, event.globalPos())


class FanRow:
    """The row of one fan or one group."""

    def __init__(
        self,
        fan_list: FanList,
        fan_ids: list[str],
        group: str | None = None,
        parent_group: str | None = None,
    ) -> None:
        self.fan_list = fan_list
        self._controller = fan_list.controller
        self.fan_ids = fan_ids
        self.group = group  # Name of the group, if this is its header row
        self.parent_group = parent_group  # Name of the group, if this is a row inside an open one
        self.is_member = parent_group is not None
        settings = self._controller.config.fans[fan_ids[0]]
        self.is_hidden = group is None and settings.hidden
        self.is_expanded = group in self._controller.config.expanded

        self.name = NameLabel(self, group or settings.name)
        self.mode = QLabel()
        self.mode.setObjectName("mode")
        self.mode.setFixedWidth(MODE_WIDTH)
        # Keep the window width the same when values change
        self.percent = self._number_label("percent", "00–100%")
        self.actual = self._number_label("rpm", "0000–9999 rpm")
        self.show_target()
        self.show_reading()

    @staticmethod
    def _number_label(name: str, widest: str) -> QLabel:
        label = QLabel()
        label.setObjectName(name)
        label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        label.setFixedWidth(theme.text_width(label, widest))
        return label

    def add_to(self, grid: QGridLayout, row: int) -> None:
        grid.setRowMinimumHeight(row, ROW_HEIGHT)
        if self.group is not None:
            grid.addWidget(self._chevron(), row, 0)
        for column, widget in enumerate((self.name, self.mode, self.percent, self.actual), 1):
            grid.addWidget(widget, row, column)

    def _chevron(self) -> QToolButton:
        expanded = self.is_expanded
        chevron = QToolButton()
        chevron.setObjectName("chevron")
        chevron.setIcon(theme.icon("collapse" if expanded else "expand", theme.MUTED))
        chevron.setIconSize(QSize(10, 10))
        chevron.setFixedSize(16, 20)
        chevron.setToolTip(tr("Close the group") if expanded else tr("Open the group"))
        chevron.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        chevron.clicked.connect(lambda: self._controller.set_expanded(self.group, not expanded))
        return chevron

    def show_target(self) -> None:
        modes = [self._mode_text(fan_id) for fan_id in self.fan_ids]
        is_mixed = len(set(modes)) > 1
        text = tr("Mixed") if is_mixed else modes[0]
        metrics = self.mode.fontMetrics()
        self.mode.setText(metrics.elidedText(text, Qt.TextElideMode.ElideRight, MODE_WIDTH))
        self.mode.setToolTip(self._per_fan(modes) if is_mixed else text)
        self._show_percent()

    def _mode_text(self, fan_id: str) -> str:
        controller = self._controller
        target = controller.targets.get(fan_id)
        if isinstance(target, CurveSet):
            return " / ".join(map(controller.temp_label, target.temps)) or tr("No temperature")
        return texts.auto(controller.fans[fan_id].is_gpu) if target is None else tr("Fixed")

    def _per_fan(self, values: list[str]) -> str:
        """For a tooltip: a line for each fan."""
        fans = self._controller.config.fans
        return "\n".join(f"{fans[k].name}: {value}" for k, value in zip(self.fan_ids, values))

    def _show_percent(self) -> None:
        percents = []
        for fan_id in self.fan_ids:
            # If fixed, show the setting without waiting for the actual speed to catch up
            value = self._controller.targets.get(fan_id)
            if not isinstance(value, int):
                reading = self._controller.snapshot.fans.get(fan_id)
                value = None if reading is None else reading.percent
            if value is not None:
                percents.append(value)
        self.percent.setText(f"{texts.span(percents)}%")

    def show_reading(self) -> None:
        self._show_percent()
        controller = self._controller
        theme.set_property(self.mode, "warning", not controller.blind.isdisjoint(self.fan_ids))
        readings = [controller.snapshot.fans.get(fan_id) for fan_id in self.fan_ids]
        speeds = [r.rpm for r in readings if r is not None and r.rpm is not None]
        is_stuck = not controller.stuck.isdisjoint(self.fan_ids)
        rpm = f"⚠ {texts.number(max(speeds))}" if is_stuck and speeds else texts.span(speeds)
        self.actual.setText(f"{rpm} rpm")
        theme.set_property(self.actual, "warning", is_stuck)
        lines = []
        if is_stuck:
            lines.append(
                tr(
                    "The fan is not following its setting. "
                    "Check whether other fan control software is running."
                )
            )
        if len(self.fan_ids) > 1:
            lines.append(self._per_fan([_reading_text(reading) for reading in readings]))
        self.actual.setToolTip("\n".join(lines))


def _reading_text(reading: Reading | None) -> str:
    if reading is None:
        return texts.number(None)
    return f"{texts.number(reading.percent)}%, {texts.number(reading.rpm)} rpm"


class FanArea(QWidget):
    """The part with the rows, where dragged fans can be dropped. Replaced when the rows change."""

    def __init__(self, rows: list[FanRow]) -> None:
        super().__init__()
        self.setAcceptDrops(True)
        self.rows = rows
        self.selected: FanRow | None = None
        self.dragged: Dragged | None = None
        self.dropped: DropTarget | None = None
        self._highlight = QRect()
        self.drop_out = QLabel(tr("Out of the group, to the bottom"))
        self.drop_out.setObjectName("dropOut")
        self.drop_out.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.drop_out.setFixedHeight(ROW_HEIGHT)
        self.drop_out.hide()
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(4, 0, 6, 0)
        self.grid.setHorizontalSpacing(8)
        self.grid.setVerticalSpacing(0)
        # When many presets make the bar wide, the name column takes the extra space
        self.grid.setColumnStretch(1, 1)
        for i, row in enumerate(rows):
            row.add_to(self.grid, i)
        self.grid.addWidget(self.drop_out, len(rows), 0, 1, 5)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            return
        for i, row in enumerate(self.rows):
            if self.row_rect(i).contains(event.position().toPoint()):
                row.fan_list.click(row)
                return

    # --- Where to drop ---

    def target_at(self, position: QPoint) -> tuple[DropTarget, QRect] | None:
        """Where a drop here would go, if allowed, and the area to highlight."""
        if not self.drop_out.isHidden() and self.drop_out.geometry().contains(position):
            return DropTarget("insert"), self.drop_out.geometry()
        for i, row in enumerate(self.rows):
            rect = self.row_rect(i)
            if rect.contains(position):
                if self.dragged.group is not None:
                    return self._target_of_group(row, position.y())
                return self._target_of_fan(row, rect, position.y())
        return None

    def _target_of_group(self, row: FanRow, y: int) -> tuple[DropTarget, QRect] | None:
        group = row.group or row.parent_group
        if group == self.dragged.group:
            return None
        block = self._block_rect(row)
        return self._beside_block(row, block, after=y > block.center().y())

    def _target_of_fan(self, row: FanRow, rect: QRect, y: int) -> tuple[DropTarget, QRect] | None:
        fan_id = self.dragged.fan_id
        if row.group is None and row.fan_ids == [fan_id]:
            return None
        in_lower_half = y > rect.center().y()
        if row.parent_group is not None:
            target = DropTarget("insert", row.parent_group, row.fan_ids[0], in_lower_half)
            return target, self._line(rect, in_lower_half, indent=MEMBER_INDENT)
        at_middle = abs(y - rect.center().y()) <= rect.height() // 5
        if at_middle and not row.is_hidden:
            if row.group is None:
                return DropTarget("pair", anchor=row.fan_ids[0]), rect
            if fan_id in row.fan_ids:
                return None  # Already in this group
            return DropTarget("join", row.group), self._block_rect(row)
        if row.group is not None and in_lower_half and row.is_expanded:
            target = DropTarget("insert", row.group, row.fan_ids[0])
            return target, self._line(rect, True, indent=MEMBER_INDENT)
        return self._beside_block(row, rect, in_lower_half)

    def _beside_block(self, row: FanRow, rect: QRect, after: bool) -> tuple[DropTarget, QRect]:
        """Before or after the whole group, or the fan if it is on its own."""
        group = row.group or row.parent_group
        ids = row.fan_ids if group is None else row.fan_list.controller.config.group_ids(group)
        # The fans being moved cannot serve as the anchor
        ids = [fan_id for fan_id in ids if fan_id != self.dragged.fan_id] or ids
        target = DropTarget("insert", anchor=ids[-1] if after else ids[0], after=after)
        return target, self._line(rect, after)

    def _line(self, rect: QRect, below: bool, indent: int = 0) -> QRect:
        y = rect.bottom() + 1 if below else rect.top()
        y = min(max(y - LINE_WIDTH // 2, 0), self.height() - LINE_WIDTH)
        return QRect(indent, y, self.width() - indent, LINE_WIDTH)

    def _block_rect(self, row: FanRow) -> QRect:
        """The area of a group, including the rows inside if it is open."""
        group = row.group or row.parent_group
        block = QRect()
        for i, other in enumerate(self.rows):
            if other is row or (group and group in (other.group, other.parent_group)):
                block = block.united(self.row_rect(i))
        return block

    def row_rect(self, row: int) -> QRect:
        cells = self.grid.cellRect(row, 0)
        return QRect(0, cells.top(), self.width(), cells.height())

    # --- Events of a drag ---

    def dragEnterEvent(self, event) -> None:
        if self.dragged is not None:
            event.acceptProposedAction()

    def dragMoveEvent(self, event) -> None:
        found = self.target_at(event.position().toPoint())
        self.highlight(found[1] if found else QRect())
        if found:
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragLeaveEvent(self, _event) -> None:
        self.highlight(QRect())

    def dropEvent(self, event) -> None:
        found = self.target_at(event.position().toPoint())
        self.highlight(QRect())
        if found:
            # The rows are rebuilt only after the drag has ended (in FanList.drag)
            self.dropped = found[0]
            event.acceptProposedAction()

    def highlight(self, rect: QRect) -> None:
        if rect != self._highlight:
            self._highlight = rect
            self.update()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self.selected in self.rows:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(255, 255, 255, 23))
            rect = self.row_rect(self.rows.index(self.selected))
            painter.drawRoundedRect(QRectF(rect).adjusted(0, 1, 0, -1), 4, 4)
        if self._highlight.isNull():
            return
        color = QColor(theme.ACCENT)
        if self._highlight.height() <= LINE_WIDTH:
            painter.fillRect(self._highlight, color)
            return
        painter.setPen(color)
        color.setAlpha(60)
        painter.setBrush(color)
        painter.drawRoundedRect(QRectF(self._highlight).adjusted(0.5, 0.5, -0.5, -0.5), 6, 6)
