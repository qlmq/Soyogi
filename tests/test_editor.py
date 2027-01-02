from dataclasses import replace

import pytest
from helpers import (
    CHASSIS,
    CPU,
    CPU_TEMP,
    GPU,
    GPU_TEMP,
    LINE,
    PUMP,
    SSD,
    one,
    open_editor,
    row_of,
    set_temp,
    wait_until,
)
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from soyogi.config import Config, TempSettings
from soyogi.curve import Curve, CurveSet, Shape
from soyogi.editor import APPLY_DELAY_MS

LEFT, RIGHT = Qt.MouseButton.LeftButton, Qt.MouseButton.RightButton


def at(graph, temp, percent) -> QPoint:
    return graph._to_pixel(temp, percent).toPoint()


def drag(graph, start, *path):
    QTest.mousePress(graph, LEFT, pos=at(graph, *start))
    for point in path:
        QTest.mouseMove(graph, at(graph, *point))
        QTest.qWait(APPLY_DELAY_MS + 50)  # Applied during the drag too
    QTest.mouseRelease(graph, LEFT, pos=at(graph, *(path or [start])[-1]))


def sources_of(editor):
    """The menu of temperatures of the selected curve."""
    editor._fill_sources(editor.graph.index)
    return editor.curve_buttons[editor.graph.index].sources.actions()


# --- What is shown and can be set ---


def test_edit_moves_fan_and_marks_preset_modified(make):
    controller, backend = make()
    controller.save_preset("Normal")
    window, editor = open_editor(controller, CHASSIS)
    button = window.presets.buttons["Normal"]
    editor.modes[int].click()
    editor.spin.setValue(65)
    wait_until(lambda: backend.values[CHASSIS] == 65)
    assert button.text() == "Normal *"
    window.presets.save_button.click()
    assert window.presets.buttons["Normal"].text() == "Normal"
    editor.modes[type(None)].click()
    wait_until(lambda: backend.values[CHASSIS] is None)


def test_switching_modes_keeps_previous_settings(make):
    controller, _ = make()
    controller.set_temps([*controller.config.temps, TempSettings(SSD, "SSD")])
    controller.set_targets({CHASSIS: 42})
    window, editor = open_editor(controller, CHASSIS)
    editor.modes[CurveSet].click()
    assert controller.targets[CHASSIS].temps == (SSD,)  # Chassis fans follow the disks shown
    row = window.fan_list.area.selected
    assert row.mode.text() == "SSD"
    editor.graph._selected = 1
    QTest.keyClick(editor.graph, Qt.Key.Key_Up)
    changed = editor.graph.value
    editor.modes[int].click()  # A pending change is not lost either
    assert (controller.targets[CHASSIS], row.mode.text()) == (42, "Fixed")
    editor.modes[CurveSet].click()
    assert controller.targets[CHASSIS] == changed


def test_mode_button_evens_out_a_mixed_group(make):
    controller, _ = make()
    controller.set_group([CPU, PUMP], "Cooling")
    controller.set_targets({CPU: 40, PUMP: one(LINE, CPU_TEMP)})
    _, editor = open_editor(controller, CPU, PUMP)
    assert editor.modes[int].isChecked()  # That of the first fan
    editor.modes[int].click()
    assert (controller.targets[CPU], controller.targets[PUMP]) == (40, 50)
    controller.set_targets({CPU: 40, PUMP: 70})
    editor.modes[int].click()  # Nothing to switch, so different speeds stay
    assert (controller.targets[CPU], controller.targets[PUMP]) == (40, 70)


def test_curve_points_can_be_edited_with_the_mouse(make):
    controller, _ = make()
    controller.set_targets({CHASSIS: one(LINE, SSD)})
    _, editor = open_editor(controller, CHASSIS)
    graph = editor.graph

    QTest.mousePress(graph, LEFT, pos=at(graph, 60, 50))
    QTest.mouseMove(graph, at(graph, 95, 20))  # Stops at its neighbor, and pulls cooler ones down
    assert graph.curve.points == ((40, 20), (79, 20), (80, 100))
    QTest.mouseMove(graph, at(graph, 60, 60))  # Moving back restores the points pulled down
    QTest.mouseRelease(graph, LEFT, pos=at(graph, 60, 60))
    assert graph.curve.points == ((40, 30), (60, 60), (80, 100))
    wait_until(lambda: controller.targets[CHASSIS].curves[0].points == graph.curve.points)

    QTest.mouseDClick(graph, LEFT, pos=at(graph, 70, 90))
    QTest.mouseRelease(graph, LEFT, pos=at(graph, 70, 90))
    assert graph.curve.points == ((40, 30), (60, 60), (70, 90), (80, 100))
    for point in ((70, 90), (60, 60), (40, 30)):  # Two points remain
        QTest.mousePress(graph, RIGHT, pos=at(graph, *point))
    assert graph.curve.points == ((40, 30), (80, 100))


def test_point_can_be_deleted_while_it_is_dragged(make, capsys):
    controller, _ = make()
    controller.set_targets({CHASSIS: one(LINE, SSD)})
    _, editor = open_editor(controller, CHASSIS)
    graph = editor.graph
    QTest.mousePress(graph, LEFT, pos=at(graph, 60, 50))
    QTest.mouseMove(graph, at(graph, 65, 60))
    QTest.mousePress(graph, RIGHT, pos=at(graph, 65, 60))
    QTest.mouseMove(graph, at(graph, 70, 70))
    QTest.mouseRelease(graph, LEFT, pos=at(graph, 70, 70))
    assert graph.curve.points == ((40, 30), (80, 100))
    assert "Error" not in capsys.readouterr().err


def test_level_of_a_fixed_speed_can_be_dragged(make):
    controller, _ = make()
    controller.set_targets({CHASSIS: 50})
    _, editor = open_editor(controller, CHASSIS)
    graph = editor.graph
    drag(graph, (60, 80), (60, 90))  # Away from the line, nothing moves
    assert graph.value == 50
    drag(graph, (60, 50), (60, 70))
    assert editor.spin.value() == controller.targets[CHASSIS] == 70


def test_points_can_be_moved_with_the_keys(make):
    controller, _ = make()
    controller.set_targets({CHASSIS: one(LINE, SSD)})
    _, editor = open_editor(controller, CHASSIS)
    graph = editor.graph
    drag(graph, (60, 50))
    QTest.keyClick(graph, Qt.Key.Key_Right)
    QTest.keyClick(graph, Qt.Key.Key_Up, Qt.KeyboardModifier.ShiftModifier)
    assert graph.curve.points[1] == (61, 55)
    QTest.keyClick(graph, Qt.Key.Key_Delete)
    assert graph.curve.points == ((40, 30), (80, 100))


def choose_shape(editor, position, text, whole=False):
    """Pick from the menu that a right-click on the line opens."""
    QTest.mousePress(editor.graph, RIGHT, pos=at(editor.graph, *position))
    menu = editor.shape_menu
    assert menu.isVisible()
    menu = editor.all_shapes_menu if whole else menu
    action = next(a for a in menu.actions() if a.text() == text)
    editor.shape_menu.close()
    action.trigger()


def test_shape_of_a_line_is_chosen_with_a_right_click(make):
    controller, _ = make()
    controller.set_targets({CHASSIS: one(LINE, SSD)})
    _, editor = open_editor(controller, CHASSIS)
    graph = editor.graph
    QTest.mousePress(graph, RIGHT, pos=at(graph, 50, 40))
    menu = editor.shape_menu
    assert [a.text() for a in menu.actions() if a.isChecked()] == ["Linear"]
    assert graph._marked == 0
    step = next(a for a in menu.actions() if a.text() == "Step")
    QTest.mouseClick(menu, LEFT, pos=menu.actionGeometry(step).center())
    assert not menu.isVisible() and graph._marked is None
    assert controller.targets[CHASSIS].curves[0].shapes == (Shape.STEP, Shape.LINEAR)

    choose_shape(editor, (60, 35), "Smooth")  # The upright part of the step
    assert graph.curve.shapes == (Shape.SMOOTH, Shape.LINEAR)
    choose_shape(editor, (70, 75), "Fast end", whole=True)
    assert graph.curve.shapes == (Shape.FAST_END, Shape.FAST_END)
    editor.undo(), editor.undo()
    assert graph.curve.shapes == (Shape.STEP, Shape.LINEAR)
    for elsewhere in ((30, 30), (90, 100), (70, 20)):
        QTest.mousePress(graph, RIGHT, pos=at(graph, *elsewhere))
        assert not menu.isVisible()


def test_shapes_stay_with_their_lines_when_points_come_and_go(make):
    controller, _ = make()
    curve = replace(LINE, temps=(SSD,), shapes=(Shape.STEP, Shape.SMOOTH))
    controller.set_targets({CHASSIS: CurveSet((curve,))})
    _, editor = open_editor(controller, CHASSIS)
    graph = editor.graph
    step, smooth = Shape.STEP, Shape.SMOOTH
    drag(graph, (60, 50), (62, 55))
    assert graph.curve.shapes == (step, smooth)
    for position, shapes in (
        ((50, 40), (step, step, smooth)),
        ((70, 80), (step, step, smooth, smooth)),
        ((30, 30), (step, step, step, smooth, smooth)),
        ((90, 100), (step, step, step, smooth, smooth, smooth)),
    ):
        QTest.mouseDClick(graph, LEFT, pos=at(graph, *position))
        QTest.mouseRelease(graph, LEFT, pos=at(graph, *position))
        assert graph.curve.shapes == shapes
    for index, shapes in (
        (6, (step, step, step, smooth, smooth)),
        (0, (step, step, smooth, smooth)),
        (2, (step, step, smooth)),  # The line before the point takes over
    ):
        graph._remove_point(index)
        assert graph.curve.shapes == shapes


def test_menu_of_shapes_closes_when_the_settings_are_replaced(make):
    controller, _ = make()
    controller.set_targets({CHASSIS: 40})
    controller.save_preset("Fixed")
    controller.set_targets({CHASSIS: one(LINE, SSD)})
    _, editor = open_editor(controller, CHASSIS)
    QTest.mousePress(editor.graph, RIGHT, pos=at(editor.graph, 50, 40))
    assert editor.shape_menu.isVisible()
    controller.apply_preset("Fixed")
    assert not editor.shape_menu.isVisible() and editor.graph.value == 40


def test_source_temperatures_can_be_chosen(make):
    controller, _ = make()
    controller.set_temps([*controller.config.temps, TempSettings(SSD, "SSD & more")])
    controller.set_targets({GPU: one(LINE, GPU_TEMP)})
    _, editor = open_editor(controller, GPU)
    toggle = lambda text: next(
        a for a in sources_of(editor) if a.text().startswith(text)
    ).trigger()

    toggle("SSD && more")
    assert controller.targets[GPU].temps == (GPU_TEMP, SSD)
    toggle("GPU")
    assert editor.curve_buttons[0].text().startswith("SSD && more")
    toggle("SSD")  # The last one cannot be removed
    assert controller.targets[GPU].temps == (SSD,)
    controller.set_temps(controller.config.temps[:2])  # Can be followed when no longer shown too
    assert [a.data() for a in sources_of(editor) if a.isChecked()] == [SSD]


def test_curves_can_be_added_selected_and_removed(make):
    controller, _ = make()
    controller.set_targets({CHASSIS: one(LINE, CPU_TEMP)})
    window, editor = open_editor(controller, CHASSIS)
    graph, buttons = editor.graph, editor.curve_buttons
    editor.add_curve.click()
    curves = controller.targets[CHASSIS].curves
    assert [c.temps for c in curves] == [(CPU_TEMP,), (GPU_TEMP,)]
    assert (graph.index, buttons[1].isChecked()) == (1, True)
    assert window.fan_list.area.selected.mode.toolTip() == "CPU / GPU"

    # The other curve can also be selected by pressing its point in the graph
    drag(graph, (80, 100), (80, 90))
    assert (graph.index, buttons[0].isChecked(), buttons[1].isChecked()) == (0, True, False)
    changed = controller.targets[CHASSIS].curves
    assert changed[0].points[-1] == (80, 90) and changed[1] == curves[1]

    editor.add_curve.click()
    editor.add_curve.click()
    assert editor.add_curve.isHidden()  # Up to four
    for _ in range(3):
        graph.select_curve(1)
        sources_of(editor)[-1].trigger()
    assert controller.targets[CHASSIS].curves == changed[:1]
    assert not sources_of(editor)[-1].isEnabled()  # The last one cannot be deleted


def test_a_line_can_be_selected_between_its_points(make):
    controller, _ = make()
    level = Curve(((40, 80), (60, 80)), (GPU_TEMP,))
    controller.set_targets({CHASSIS: CurveSet((LINE, level))})
    _, editor = open_editor(controller, CHASSIS)
    graph = editor.graph
    for point, index in (((30, 80), 1), ((50, 60), 1), ((50, 40), 0), ((95, 80), 1), ((95, 99), 0)):
        QTest.mouseClick(graph, LEFT, pos=at(graph, *point))
        assert graph.index == index, point


def test_hold_time_is_chosen_per_curve_and_shown(make):
    controller, backend = make()
    curves = CurveSet((Curve(((50, 30), (51, 60)), (SSD,)), one(LINE, CPU_TEMP).curves[0]))
    set_temp(backend, SSD, 40.0)
    controller.set_targets({CHASSIS: curves})
    window, editor = open_editor(controller, CHASSIS)
    assert editor.hold.text() == "10 s"
    editor._fill_holds()
    next(a for a in editor.hold_menu.actions() if a.text() == "3 min").trigger()
    assert [c.hold for c in controller.targets[CHASSIS].curves] == [180, 10]
    controller.save_preset("Quiet")
    saved = Config.load(controller.config.path).presets["Quiet"]
    assert saved[CHASSIS] == controller.targets[CHASSIS]

    set_temp(backend, SSD, 60.0)
    wait_until(lambda: backend.values[CHASSIS] == 60)
    set_temp(backend, SSD, 40.0)
    wait_until(lambda: controller.holding[CHASSIS][0] is not None)
    window.show_readings()
    assert editor.holding.text().endswith(" left")
    editor._select_curve(1)
    assert (editor.hold.text(), editor.holding.text()) == ("10 s", "")
    assert backend.values[CHASSIS] == 60
    controller.set_targets({CHASSIS: 25})  # Manual changes apply at once, even while holding
    wait_until(lambda: backend.values[CHASSIS] == 25)


# --- Undo, redo and revert ---


def test_edits_can_be_undone_and_redone(make):
    controller, backend = make()
    original = one(LINE, CPU_TEMP)
    controller.set_targets({CHASSIS: original, GPU: 40})
    window, editor = open_editor(controller, CHASSIS)
    assert not editor.undo_button.isEnabled() and not editor.redo_button.isEnabled()

    drag(editor.graph, (60, 50), (60, 55), (60, 70))  # One step, however often applied
    dragged = editor.graph.value
    editor.add_curve.click()
    added = controller.targets[CHASSIS]
    assert len(added.curves) == 2
    window.fan_list.click(row_of(window, GPU))
    editor.spin.setValue(80)  # Can be undone while still pending
    assert editor.undo_button.isEnabled()

    editor.undo()
    assert (controller.targets[GPU], editor.spin.value()) == (40, 40)
    editor.undo()
    assert (controller.targets[CHASSIS], editor.fan_ids) == (dragged, [CHASSIS])  # The row changes
    editor.undo()
    assert controller.targets[CHASSIS] == editor.graph.value == original
    assert not editor.undo_button.isEnabled()
    for _ in range(3):
        editor.redo_button.click()
    assert (controller.targets[CHASSIS], controller.targets[GPU]) == (added, 80)
    wait_until(lambda: backend.values[GPU] == 80)

    editor.undo()
    editor.modes[type(None)].click()  # A new change clears redo
    assert not controller.history.can_redo
    controller.set_targets({CHASSIS: 30})  # Changes other than edits clear the history
    assert not controller.history.can_undo and not editor.undo_button.isEnabled()


def test_passing_the_start_during_a_drag_does_not_touch_the_step_before(make):
    controller, _ = make()
    controller.set_targets({CHASSIS: one(LINE, SSD)})
    _, editor = open_editor(controller, CHASSIS)
    drag(editor.graph, (40, 30), (40, 20))
    first = controller.targets[CHASSIS]
    drag(editor.graph, (60, 50), (60, 70), (60, 50), (60, 80))
    editor.undo()
    assert controller.targets[CHASSIS] == first
    drag(editor.graph, (60, 50), (60, 70), (60, 50))  # Ends where it began: no step
    editor.undo()
    assert controller.targets[CHASSIS] == one(LINE, SSD)


def test_undo_restores_each_fan_of_a_mixed_group(make):
    controller, _ = make()
    controller.set_group([CPU, PUMP], "Cooling")
    controller.set_targets({CPU: 40, PUMP: 70})
    _, editor = open_editor(controller, CPU, PUMP)
    editor.modes[CurveSet].click()
    editor.undo()
    assert (controller.targets[CPU], controller.targets[PUMP]) == (40, 70)


def test_reverting_to_the_preset_touches_only_changed_fans(make):
    controller, backend = make()
    curve = one(LINE, CPU_TEMP)
    controller.set_targets({CHASSIS: curve, CPU: 50, GPU: 40})
    controller.save_preset("Quiet")
    window, editor = open_editor(controller, CHASSIS)
    assert not editor.revert_button.isEnabled()
    editor.modes[int].click()
    changed = controller.targets[CHASSIS]
    controller.edit_targets({GPU: 90})
    wait_until(lambda: backend.values[GPU] == 90)

    editor.revert_button.click()  # Only the fans being edited
    assert (controller.targets[CHASSIS], controller.targets[GPU]) == (curve, 90)
    editor.undo()  # The reset can be undone too
    assert controller.targets[CHASSIS] == changed

    done = []
    controller._worker.written.connect(lambda *_: done.append(1))
    wait_until(lambda: backend.values[CHASSIS] == changed)
    backend.writes.clear()
    button = window.presets.buttons["Quiet"]
    button.click()  # With the selected preset, all changed fans
    assert not controller.is_modified() and button.isChecked()
    wait_until(lambda: backend.values[GPU] == 40)
    assert {fan_id for fan_id, _ in backend.writes} == {CHASSIS, GPU}
    done.clear(), backend.writes.clear()
    button.click()  # Without changes, nothing is written
    QTest.qWait(50)
    assert not done and not backend.writes
    assert button.isChecked()


def test_undo_shortcut_works_in_the_number_field(make):
    controller, _ = make()
    controller.set_targets({CHASSIS: 40})
    window, editor = open_editor(controller, CHASSIS)
    focus_number(window)
    editor.spin.setValue(60)
    QTest.keyClick(QApplication.focusWidget(), Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    assert (controller.targets[CHASSIS], editor.spin.value()) == (40, 40)
    QTest.keyClick(QApplication.focusWidget(), Qt.Key.Key_Y, Qt.KeyboardModifier.ControlModifier)
    assert controller.targets[CHASSIS] == 60
    window.hide()


# --- Changes that have not been handed over yet ---


def focus_number(window):
    spin = window.editor.spin
    window.show()
    window.activateWindow()
    spin.setFocus()
    wait_until(lambda: QApplication.focusWidget() is spin)
    spin.selectAll()


def test_typed_number_is_used_when_another_row_is_clicked(make):
    controller, _ = make()
    controller.set_targets({CHASSIS: 40, CPU: 50})
    window, editor = open_editor(controller, CHASSIS)
    focus_number(window)
    QTest.keyClicks(editor.spin, "65")
    window.fan_list.click(row_of(window, CPU))
    assert (controller.targets[CHASSIS], controller.targets[CPU]) == (65, 50)
    window.hide()


def test_last_change_is_saved_on_quitting(make):
    controller, _ = make()
    controller.set_targets({CHASSIS: 40})
    window, editor = open_editor(controller, CHASSIS)
    editor.spin.setValue(65)
    window.quit()
    assert Config.load(controller.config.path).last[CHASSIS] == 65


@pytest.mark.parametrize("value", [90, one(LINE, SSD)])
def test_preset_from_the_command_line_wins_over_a_change_in_progress(make, value):
    controller, _ = make()
    controller.set_targets({CHASSIS: value})
    controller.save_preset("Busy")
    controller.set_targets({CHASSIS: 40})
    window, editor = open_editor(controller, CHASSIS)
    graph = editor.graph
    is_applied = lambda: controller.targets[CHASSIS] == graph.value == value

    editor.spin.setValue(45)  # Waiting to be handed over
    controller.apply_preset("Busy")
    QTest.qWait(APPLY_DELAY_MS * 2)
    assert is_applied()

    controller.set_targets({CHASSIS: 40})
    focus_number(window)
    QTest.keyClicks(editor.spin, "45")  # Typed, but not entered
    controller.apply_preset("Busy")
    QTest.qWait(APPLY_DELAY_MS * 2)
    assert is_applied()
    window.hide()

    controller.set_targets({CHASSIS: 40})
    QTest.mousePress(graph, LEFT, pos=at(graph, 60, 40))  # The button is held down
    QTest.mouseMove(graph, at(graph, 60, 50))
    controller.apply_preset("Busy")
    QTest.mouseMove(graph, at(graph, 60, 60))
    QTest.mouseRelease(graph, LEFT, pos=at(graph, 60, 60))
    QTest.qWait(APPLY_DELAY_MS * 2)
    assert is_applied()


def test_typed_number_does_not_even_out_what_a_preset_sets(make):
    controller, _ = make()
    preset = {CPU: one(LINE, CPU_TEMP), PUMP: one(LINE, GPU_TEMP)}
    controller.set_group([CPU, PUMP], "Cooling")
    controller.set_targets(preset)
    controller.save_preset("Busy")
    saved = controller.config.presets["Busy"]
    controller.set_targets({CPU: 40, PUMP: 60})
    window, editor = open_editor(controller, CPU, PUMP)
    focus_number(window)
    QTest.keyClicks(editor.spin, "45")  # Typed, but not entered
    controller.apply_preset("Busy")
    QTest.qWait(APPLY_DELAY_MS * 2)
    assert controller.targets == {k: controller.clamp(k, v) for k, v in saved.items()}
    window.hide()
