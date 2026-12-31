import pytest
from helpers import CHASSIS, CPU_TEMP, GPU, LINE, SSD, make_window, one, open_editor, wait_until
from PySide6.QtCore import QEvent, Qt
from PySide6.QtWidgets import QApplication, QDialog

from soyogi import dialogs, i18n
from soyogi.config import Config, TempSettings
from soyogi.controller import Controller
from soyogi.demo import DemoBackend
from soyogi.dialogs import TempDialog


def visible_message(window):
    return None if window.message.isHidden() else window.message.text()


# --- Messages ---


def test_message_stays_while_looking_for_fans(app, tmp_path):
    window = make_window(Controller(DemoBackend(), Config(tmp_path / "config.json")))
    window.show_hidden.setChecked(True)
    assert visible_message(window) == "Looking for fans..."
    assert window.editor_area.isHidden() and not window.presets.save_as_button.isEnabled()


def test_failure_to_look_for_fans_is_shown(app, tmp_path):
    backend = DemoBackend()
    backend.open = lambda: 1 / 0
    controller = Controller(backend, Config(tmp_path / "config.json"))
    window = make_window(controller)
    controller.start()
    wait_until(lambda: controller.error)
    assert visible_message(window) == "Could not look for fans: division by zero"
    controller.shutdown()


@pytest.mark.parametrize(
    ("is_there", "message"),
    [
        (lambda fan: True, None),
        (lambda fan: "gpu" in fan, "No motherboard fans were found. Check the PawnIO driver"),
        (lambda fan: False, "No motherboard fans were found. Check the PawnIO driver"),
        (lambda fan: fan == "/demo/control/3", "No controllable fans were found."),  # Empty header
    ],
)
def test_missing_fans_are_explained(make, is_there, message):
    backend = DemoBackend()
    backend.FANS = [fan for fan in backend.FANS if is_there(fan[0])]
    controller, _ = make(backend)
    window = make_window(controller)
    assert (visible_message(window) or "").startswith(message or "")
    assert (visible_message(window) is None) == (message is None)
    assert window.editor_area.isHidden() == (not window.fan_list.rows)


# --- Temperatures ---


def test_temperatures_can_be_chosen(make):
    controller, backend = make()
    window = make_window(controller)
    window.show()
    wait_until(lambda: controller.temps() == [("CPU", 52.0), ("GPU", 61.0)])
    window.show_readings()
    assert [label.text() for label in window.temp_labels] == ["CPU 52°", "GPU 61°"]
    assert window.temp_area.isHidden()

    controller.config.temps.append(TempSettings("storage:gone:0", "External"))
    dialog = TempDialog(window, controller)
    wait_until(lambda: dialog._items)
    labels = [t.label for t in dialog.selected()]
    assert labels == ["CPU", "GPU", "External"]  # Stays while disconnected
    for temp_id, label in ((SSD, "Boot SSD"), ("storage:B:0", " ")):
        dialog._items[temp_id].setCheckState(0, Qt.CheckState.Checked)
        dialog._items[temp_id].setText(2, label)
    controller.set_temps(dialog.selected())
    wait_until(lambda: ("Boot SSD", 45.0) in controller.temps())
    assert controller.temps()[3:] == [("D: Demo HDD", 36.0), ("External", None)]
    assert SSD in backend.watched

    # Four or more go below the fans, in as many columns as there is room for
    grid = window.temp_grid
    column_of = lambda label: grid.getItemPosition(grid.indexOf(label))[1]
    assert not window.temp_area.isHidden()
    assert [column_of(label) for label in window.temp_labels[:2]] == [0, 1]
    window.show_hidden.setChecked(True)  # Makes all rows anew
    assert [column_of(label) for label in window.temp_labels[:2]] == [0, 1]

    saved = Config.load(controller.config.path)
    assert saved.temps[2] == TempSettings(SSD, "Boot SSD")
    controller.set_temps([])
    assert Config.load(controller.config.path).temps == []  # The defaults do not come back
    dialog = TempDialog(window, controller)
    wait_until(lambda: dialog._items)
    assert dialog.selected() == []
    assert dialog._items[SSD].text(2) == "Boot SSD"  # But the chosen names do
    window.hide()


def test_new_names_of_temperatures_show_everywhere(make, monkeypatch):
    controller, _ = make()
    controller.set_targets({CHASSIS: one(LINE, CPU_TEMP)})
    window, editor = open_editor(controller, CHASSIS)
    assert window.fan_list.area.selected.mode.text() == "CPU"
    monkeypatch.setattr(TempDialog, "exec", lambda _self: True)
    monkeypatch.setattr(TempDialog, "selected", lambda _self: [TempSettings(CPU_TEMP, "Ryzen")])
    editor._fill_sources(0)
    add = next(a for a in editor.curve_buttons[0].sources.actions() if "Add other" in a.text())
    add.trigger()
    assert window.fan_list.area.selected.mode.text() == "Ryzen"
    assert editor.curve_buttons[0].text().startswith("Ryzen")
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    assert window.findChildren(QDialog) == []


def test_window_width_does_not_depend_on_readings(make):
    controller, _ = make()
    window = make_window(controller)
    controller.save_preset("Quiet")
    width = window.sizeHint().width()
    for rpm, temp in ((0, None), (9999, 100.0), (None, 5.0)):
        for reading in controller.snapshot.fans.values():
            reading.rpm = rpm
        controller.snapshot.temps = dict.fromkeys(controller.snapshot.temps, temp)
        window.show_readings()
        assert window.sizeHint().width() == width
    controller.edit_targets({CHASSIS: 33})  # The preset's name gets a mark for changes
    assert window.presets.buttons["Quiet"].text() == "Quiet *"
    assert window.sizeHint().width() == width


# --- Presets ---


def test_presets_are_saved_renamed_and_deleted_in_the_window(make, monkeypatch):
    controller, _ = make()
    window = make_window(controller)
    bar = window.presets
    names, answers, warnings = [], [], []
    monkeypatch.setattr(dialogs, "ask_name", lambda *_: names.pop(0))
    monkeypatch.setattr(dialogs, "confirm", lambda *_: answers.pop(0))
    monkeypatch.setattr(dialogs, "warn", lambda _, text: warnings.append(text))

    controller.set_targets({GPU: 40})
    names[:] = ["Quiet"]
    bar.save_as_button.click()
    controller.set_targets({GPU: 90})
    names[:] = ["Busy"]
    bar.save_as_button.click()
    controller.set_targets({GPU: 95})
    names[:], answers[:] = ["Quiet", None], [False]
    bar.save_as_button.click()  # Declined to overwrite
    bar.save_as_button.click()  # Cancelled
    assert controller.config.presets["Quiet"][GPU] == 40
    assert list(bar.buttons) == ["Quiet", "Busy"] and not names and not answers

    names[:] = ["Busy"]
    bar._rename("Quiet")
    assert warnings == ["\"Busy\" already exists."]
    names[:] = ["Silent"]
    bar._rename("Quiet")
    answers[:] = [False, True]
    bar._delete("Busy")
    assert list(bar.buttons) == ["Silent", "Busy"]
    bar._delete("Busy")
    assert list(bar.buttons) == ["Silent"]
    tray = [a.text() for a in window.tray_menu.actions()]
    assert tray[0] == "Silent" and "Open the window" in tray
    window.tray_menu.actions()[0].trigger()
    assert controller.targets[GPU] == 40


# --- Language ---


def test_window_is_in_english_unless_japanese_is_chosen(make, english_afterwards):
    controller, _ = make()
    assert controller.config.language == "en"
    assert make_window(controller).editor.modes[int].text() == "Fixed"
    assert i18n.load("ja") is None
    assert make_window(controller).editor.modes[int].text() == "固定"


def test_choosing_a_language_saves_it_and_offers_to_restart(make, monkeypatch):
    controller, _ = make()
    window = make_window(controller)
    answers, restarts = [False, True], []
    monkeypatch.setattr(dialogs, "confirm", lambda *_: answers.pop(0))
    monkeypatch.setattr(window, "restart", lambda: restarts.append(controller.config.language))
    window._set_language("en")  # Already in use
    assert len(answers) == 2
    window._set_language("ja")
    assert Config.load(controller.config.path).language == "ja" and not restarts
    window._set_language("en")
    assert restarts == ["en"]
