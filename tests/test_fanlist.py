import itertools

import pytest
from helpers import (
    CHASSIS,
    CPU,
    EMPTY,
    GPU,
    GPU2,
    LINE,
    PUMP,
    SSD,
    apply,
    header_of,
    make_window,
    one,
    row_of,
    wait_until,
)
from PySide6.QtCore import QMimeData, QPoint, QPointF, Qt
from PySide6.QtGui import QDrag, QDragMoveEvent, QDropEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMenu

from soyogi import dialogs
from soyogi.config import Config
from soyogi.dialogs import GroupDialog
from soyogi.fanlist import Dragged, DropTarget


class Dropper:
    """Send the same events as a real drag to a row."""

    def __init__(self, window):
        self.window = window

    def drop(self, dragged, on_row=None, at="middle"):
        """If on_row is None, drop on the frame at the bottom."""
        if isinstance(dragged, str):
            dragged = Dragged(fan_id=dragged)
        area = self.window.fan_list.area
        area.dragged = dragged
        area.dropped = None
        area.drop_out.setVisible(on_row is None)
        area.show()
        area.adjustSize()
        area.grid.activate()
        if on_row is None:
            rect = area.drop_out.geometry()
        else:
            rect = area.row_rect(area.rows.index(on_row))
        y = {"top": rect.top() + 2, "middle": rect.center().y(), "bottom": rect.bottom() - 2}[at]
        point = QPointF(rect.center().x(), y)
        args = (Qt.DropAction.MoveAction, QMimeData(), Qt.MouseButton.LeftButton)
        move = QDragMoveEvent(point, *args, Qt.KeyboardModifier(0))
        area.dragMoveEvent(move)
        area.dropEvent(QDropEvent(point, *args, Qt.KeyboardModifier(0)))
        area.dragged = None
        if area.dropped is not None:
            self.window.fan_list.drop(dragged, area.dropped)
        return move.isAccepted()


def shown(window):
    """The rows as shown: groups by name, fans inside as "> name"."""
    return [("> " if r.is_member else "") + r.name.text() for r in window.fan_list.rows]


def member_of(window, fan_id):
    return next(r for r in window.fan_list.rows if r.is_member and r.fan_ids == [fan_id])


def menu_of(window, row):
    """The actions of the row's menu by their texts, with those of submenus."""
    window.fan_list.show_menu(row, QPoint())
    menu = QApplication.activePopupWidget()
    found = {}
    for action in menu.actions():
        for each in action.menu().actions() if action.menu() else [action]:
            found[each.text()] = each
    menu.close()
    return found


def test_group_moves_fans_together(make):
    controller, backend = make()
    window = make_window(controller)
    controller.set_group([CPU, PUMP], "Cooling")
    row = row_of(window, CPU, PUMP)
    assert row.name.text() == "Cooling"
    window.fan_list.click(row)
    window.editor.modes[int].click()
    window.editor.spin.setValue(70)
    wait_until(lambda: backend.values[CPU] == backend.values[PUMP] == 70)
    window.editor.spin.setValue(30)  # Each fan keeps its own minimum
    wait_until(lambda: (backend.values[CPU], backend.values[PUMP]) == (30, 50))


def test_drag_reorders_fans_and_groups(make):
    controller, backend = make()
    window = make_window(controller)
    dropper = Dropper(window)
    names = ["Chassis Fan 1", "CPU Fan", "Chassis Fan 2", "AIO Pump", "GPU Fan 1", "GPU Fan 2"]
    assert shown(window) == names

    # Reorder single fans, without touching the speeds
    dropper.drop(PUMP, row_of(window, CHASSIS), "top")
    dropper.drop(CHASSIS, row_of(window, CPU), "bottom")
    assert shown(window)[:4] == ["AIO Pump", "CPU Fan", "Chassis Fan 1", "Chassis Fan 2"]
    assert backend.writes == [] and controller.config.groups() == []

    # A whole group to the top
    controller.set_group([GPU, GPU2], "GPU")
    controller.set_expanded("GPU", True)
    dropper.drop(Dragged(group="GPU"), row_of(window, PUMP), "top")
    names = ["AIO Pump", "CPU Fan", "Chassis Fan 1", "Chassis Fan 2"]
    assert shown(window) == ["GPU", "> GPU Fan 1", "> GPU Fan 2", *names]

    # Reorder inside a group, and add at any position in it
    dropper.drop(GPU2, member_of(window, GPU), "top")
    dropper.drop(CPU, member_of(window, GPU), "top")
    assert shown(window)[:4] == ["GPU", "> GPU Fan 2", "> CPU Fan", "> GPU Fan 1"]
    dropper.drop(PUMP, header_of(window, "GPU"), "bottom")  # Below an open header comes first
    assert shown(window)[1] == "> AIO Pump"

    # Out of the group, to above it
    dropper.drop(PUMP, header_of(window, "GPU"), "top")
    assert shown(window)[:2] == ["AIO Pump", "GPU"]

    # Below a closed group is outside of it
    controller.set_expanded("GPU", False)
    dropper.drop(CHASSIS, header_of(window, "GPU"), "bottom")
    assert shown(window) == ["AIO Pump", "GPU", "Chassis Fan 1", "Chassis Fan 2"]
    assert not dropper.drop(Dragged(group="GPU"), header_of(window, "GPU"), "top")

    # The order is saved and the same after a restart
    controller.shutdown()
    again, _ = make()
    assert shown(make_window(again)) == ["AIO Pump", "GPU", "Chassis Fan 1", "Chassis Fan 2"]


def test_only_member_can_leave_its_group(make):
    controller, _ = make()
    controller.set_group([CPU], "A")
    controller.set_expanded("A", True)
    window = make_window(controller)
    Dropper(window).drop(CPU, header_of(window, "A"), "top")
    assert shown(window)[:3] == ["Chassis Fan 1", "CPU Fan", "Chassis Fan 2"]


def test_no_drop_loses_or_repeats_a_fan(make):
    controller, _ = make()
    controller.set_group([CPU, PUMP], "A")
    controller.set_expanded("A", True)
    window = make_window(controller)
    dropper = Dropper(window)
    fans = sorted(controller.config.fans)
    for fan_id, index, at in itertools.product((CPU, PUMP, CHASSIS), range(8), ("top", "bottom")):
        if index < len(window.fan_list.rows):
            dropper.drop(fan_id, window.fan_list.rows[index], at)
        assert sorted(controller.config.fans) == fans
        singles = [r.fan_ids[0] for r in window.fan_list.rows if r.group is None]
        assert len(singles) == len(set(singles))


def test_drag_moves_fans_between_groups(make, monkeypatch):
    controller, backend = make()
    window = make_window(controller)
    dropper = Dropper(window)
    groups = lambda: {k: s.group for k, s in controller.config.fans.items() if s.group}
    apply(controller.set_targets, {CHASSIS: 40, CPU: 60})

    # Dropping on a single fan asks for a name, makes a group and evens out the speeds
    monkeypatch.setattr(dialogs, "ask_name", lambda *_: "Front ❄")
    assert dropper.drop(CHASSIS, row_of(window, CPU))
    assert groups() == {CHASSIS: "Front ❄", CPU: "Front ❄"}
    wait_until(lambda: backend.values[CHASSIS] == 60)
    controller.set_group([PUMP, GPU], "Cooling")

    # Onto the header of a closed group
    assert dropper.drop(CHASSIS, row_of(window, PUMP, GPU))
    assert groups() == {CPU: "Front ❄", CHASSIS: "Cooling", PUMP: "Cooling", GPU: "Cooling"}

    # Dropping on a row inside an open group also joins it
    controller.set_expanded("Front ❄", True)
    member = member_of(window, CPU)
    assert not dropper.drop(CPU, member)  # On itself
    assert dropper.drop(CHASSIS, member)
    assert groups()[CHASSIS] == "Front ❄"

    assert dropper.drop(CHASSIS)
    assert CHASSIS not in groups()
    assert window.fan_list.rows[-1].fan_ids == [CHASSIS]  # Goes to the bottom


def test_mouse_drag_on_name_starts_and_finishes_a_drag(make, monkeypatch):
    controller, _ = make()
    controller.set_group([CHASSIS, CPU], "Case")
    controller.set_group([PUMP], "Cooling")
    controller.set_expanded("Case", True)
    window = make_window(controller)
    seen = []

    def drop_on_pump(_drag, _actions):
        area = window.fan_list.area
        seen.append((area.dragged, area.drop_out.isHidden()))
        area.dropped = DropTarget("join", "Cooling")

    monkeypatch.setattr(QDrag, "exec", drop_on_pump)
    row = member_of(window, CHASSIS)
    QTest.mousePress(row.name, Qt.MouseButton.LeftButton, pos=QPoint(5, 5))
    QTest.mouseMove(row.name, QPoint(8, 5))
    assert not seen  # A tiny movement does not start a drag
    QTest.mouseMove(row.name, QPoint(60, 5))
    assert seen == [(Dragged(fan_id=CHASSIS), False)]
    assert controller.config.fans[CHASSIS].group == "Cooling"
    assert window.fan_list.area.dragged is None

    # Grabbing the header drags the whole group
    header = header_of(window, "Cooling")
    QTest.mousePress(header.name, Qt.MouseButton.LeftButton, pos=QPoint(5, 5))
    QTest.mouseMove(header.name, QPoint(60, 5))
    assert seen[1] == (Dragged(group="Cooling"), True)


def test_cancelling_group_name_changes_nothing(make, monkeypatch):
    controller, _ = make()
    window = make_window(controller)
    monkeypatch.setattr(dialogs, "ask_name", lambda *_: None)
    Dropper(window).drop(CHASSIS, row_of(window, CPU))
    assert controller.config.groups() == []


def test_group_name_must_be_unique(make, monkeypatch):
    controller, _ = make()
    controller.set_group([CPU], "GPU Fan")
    controller.set_group([PUMP], "Water")
    window = make_window(controller)
    answers = iter(["GPU Fan", "Other name"])
    monkeypatch.setattr(dialogs, "ask_name", lambda *_: next(answers))
    window.fan_list.rename(header_of(window, "Water"))
    assert controller.config.groups() == ["GPU Fan", "Other name"]
    monkeypatch.setattr(dialogs, "ask_name", lambda *_: "GPU Fan")  # Its own name is no conflict
    window.fan_list.rename(header_of(window, "GPU Fan"))
    assert controller.config.groups() == ["GPU Fan", "Other name"]


def test_group_dialog_preselects_numbered_fans(app):
    fans = {"a": "R&D Fan 1", "b": "R&D Fan 2", "c": "CPU Fan"}
    dialog = GroupDialog(None, fans, "a", ["Case"])
    assert (dialog.group_name(), dialog.fan_ids()) == ("R&D Fan", ["a", "b"])
    assert dialog._boxes["a"].text() == "R&&D Fan 1"  # A single & would not be shown
    assert dialog._ok.isEnabled()
    dialog._name.setText("Case")
    assert not dialog._ok.isEnabled()


def test_menu_changes_groups_and_visibility(make, monkeypatch):
    controller, _ = make()
    controller.set_targets({CHASSIS: 40, CPU: 60, PUMP: 70})
    controller.set_group([CPU, PUMP], "Cooling & Co")
    controller.set_expanded("Cooling & Co", True)
    window = make_window(controller)
    group = lambda fan_id: controller.config.fans[fan_id].group

    menu_of(window, row_of(window, CHASSIS))["Cooling && Co"].trigger()
    assert group(CHASSIS) == "Cooling & Co" and controller.targets[CHASSIS] == 60
    menu_of(window, member_of(window, CPU))["Remove from the group"].trigger()
    assert group(CPU) is None

    monkeypatch.setattr(GroupDialog, "exec", lambda _self: True)
    menu_of(window, row_of(window, GPU))["Create group..."].trigger()
    assert (group(GPU), group(GPU2)) == ("GPU Fan", "GPU Fan")
    monkeypatch.setattr(dialogs, "ask_name", lambda *_: "Card")
    menu_of(window, header_of(window, "GPU Fan"))["Rename group..."].trigger()
    assert group(GPU) == "Card"

    # Hidden fans belong to their group all the same
    menu_of(window, member_of(window, PUMP))["Hide"].trigger()
    assert controller.targets[PUMP] == 70
    window.show_hidden.setChecked(True)
    row = row_of(window, PUMP)
    assert row.is_hidden and "Move to group" not in menu_of(window, row)
    menu_of(window, header_of(window, "Cooling & Co"))["Ungroup"].trigger()
    assert controller.config.groups() == ["Card"]
    menu_of(window, row_of(window, EMPTY))["Show"].trigger()
    assert not controller.config.fans[EMPTY].hidden


def test_hidden_fan_dropped_on_its_group_takes_over_the_settings(make):
    controller, _ = make()
    controller.set_group([CPU, PUMP], "Cooling")
    controller.set_targets({CPU: 40, PUMP: 80})
    controller.set_hidden(PUMP, True)
    window = make_window(controller)
    window.show_hidden.setChecked(True)
    Dropper(window).drop(PUMP, header_of(window, "Cooling"))
    assert header_of(window, "Cooling").fan_ids == [CPU, PUMP]
    assert controller.targets[PUMP] == 50  # 40, raised to its minimum


def test_closed_menus_are_not_kept(make):
    controller, _ = make()
    controller.save_preset("A")
    window = make_window(controller)

    def use_menus():
        for _ in range(3):
            window.fan_list.show_menu(window.fan_list.rows[0], QPoint())
            QApplication.activePopupWidget().close()
            window.presets.show_menu("A", QPoint())
            QApplication.activePopupWidget().close()
        QTest.qWait(10)
        return len(window.findChildren(QMenu))

    before = len(window.findChildren(QMenu))
    assert use_menus() == before


def test_clicking_a_row_selects_it_and_opens_the_editor(make):
    controller, _ = make()
    controller.set_group([CPU, PUMP], "Cooling")
    controller.set_targets({CPU: 40, PUMP: one(LINE, SSD)})
    window = make_window(controller)
    editor = window.editor
    window.set_editor_open(False)
    assert not Config.load(controller.config.path).editor_open
    row = header_of(window, "Cooling")
    assert row.mode.text() == "Mixed"
    QTest.mouseClick(row.name, Qt.MouseButton.LeftButton)
    assert editor.fan_ids == [CPU, PUMP] and not window.editor_area.isHidden()
    controller.rename_group("Cooling", "AIO")  # The selection survives
    assert window.fan_list.area.selected.group == "AIO" and editor.name.toolTip() == "AIO"
    editor.modes[type(None)].click()
    assert window.fan_list.area.selected.mode.toolTip() == "BIOS control"


def test_fans_with_the_same_name_are_both_shown(make):
    controller, _ = make()
    controller.rename_fan(GPU, "GPU")
    controller.rename_fan(GPU2, "GPU")
    controller.set_group([GPU, GPU2], "G")
    row = header_of(make_window(controller), "G")
    controller.snapshot.fans[GPU].rpm = 1000
    controller.snapshot.fans[GPU2].rpm = 2000
    row.show_reading()
    assert row.actual.text() == "1000–2000 rpm"
    assert row.actual.toolTip() == "GPU: 45%, 1000 rpm\nGPU: 45%, 2000 rpm"
    controller.stuck = {GPU2}
    row.show_reading()
    assert row.actual.text() == "⚠ 2000 rpm" and "not following" in row.actual.toolTip()
    controller.snapshot.fans.clear()
    row.show_reading()
    assert (row.percent.text(), row.actual.text()) == ("--%", "-- rpm")


@pytest.mark.parametrize("name", ["R&D", "Silent"])
def test_names_are_shown_as_they_are(make, name):
    controller, _ = make()
    window = make_window(controller)
    controller.save_preset(name)
    controller.rename_fan(CHASSIS, name)
    text = name.replace("&", "&&")  # How buttons and menus are told to show it
    assert window.presets.buttons[name].text() == text
    assert window.tray_menu.actions()[0].text() == text
    assert row_of(window, CHASSIS).name.text() == name
