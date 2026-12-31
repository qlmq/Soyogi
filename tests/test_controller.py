import logging

import pytest
from helpers import (
    CHASSIS,
    CPU,
    CPU_TEMP,
    EMPTY,
    GPU,
    LINE,
    POLL,
    PUMP,
    SSD,
    apply,
    one,
    set_temp,
    wait_until,
)
from PySide6.QtTest import QTest

from soyogi.backend import default_minimum
from soyogi.config import Config
from soyogi.controller import Controller
from soyogi.curve import Curve, CurveSet
from soyogi.demo import DemoBackend
from soyogi.worker import DRIFT_POLLS, STUCK_REWRITES

# --- Startup and what is remembered ---


def test_first_start_writes_nothing_and_hides_empty_headers(make):
    controller, backend = make()
    assert backend.writes == []
    assert EMPTY not in [f.id for f in controller.visible_fans()]


def test_active_preset_is_restored_after_restart(make):
    controller, _ = make()
    apply(controller.set_targets, {CHASSIS: 70})
    controller.save_preset("Busy")
    controller.shutdown()

    _, backend = make()
    wait_until(lambda: backend.values[CHASSIS] == 70)


def test_unsaved_speeds_are_restored_after_restart(make):
    controller, _ = make()
    controller.save_preset("Quiet")
    apply(controller.set_targets, {CHASSIS: 70})
    controller.shutdown()

    controller, backend = make()
    wait_until(lambda: backend.values[CHASSIS] == 70)
    assert backend.writes == [(CHASSIS, 70)]  # Automatic fans are not touched
    assert controller.is_modified()


def test_curve_is_saved_in_presets_and_restored(make):
    controller, _ = make()
    curve = one(LINE, SSD)
    controller.set_targets({CHASSIS: curve})
    controller.save_preset("Quiet")
    controller.set_targets({CHASSIS: 90})
    controller.save_preset("Busy")
    controller.apply_preset("Quiet")
    assert not controller.is_modified()
    controller.shutdown()

    controller, backend = make()
    assert controller.config.presets["Quiet"][CHASSIS] == curve
    wait_until(lambda: backend.values[CHASSIS] == 35)
    assert not controller.is_modified()
    assert backend.writes == [(CHASSIS, 35)]


def test_settings_of_fans_missing_at_one_start_are_kept(make):
    controller, _ = make()
    apply(controller.set_targets, {CHASSIS: 40, GPU: 70})
    controller.save_preset("Quiet")
    apply(controller.set_targets, {CHASSIS: 80, GPU: 90})
    controller.save_preset("Busy")
    controller.shutdown()

    partial = DemoBackend()
    partial.FANS = [fan for fan in partial.FANS if fan[0] != GPU]  # As if the driver had failed
    controller, _ = make(partial)
    wait_until(lambda: partial.values[CHASSIS] == 80)
    apply(controller.apply_preset, "Quiet")
    controller.shutdown()

    _, backend = make()
    wait_until(lambda: (backend.values[CHASSIS], backend.values[GPU]) == (40, 70))


def test_startup_waits_until_the_sensors_can_be_read(app, tmp_path):
    backend = DemoBackend()
    read, failures = backend.read, [1, 2, 3]
    backend.read = lambda: 1 / 0 if failures and failures.pop() else read()
    controller = Controller(backend, Config(tmp_path / "config.json"), POLL)
    controller.start()
    wait_until(lambda: controller.is_ready)
    assert not failures and controller.config.fans[EMPTY].hidden
    controller.shutdown()


def test_failing_to_find_the_hardware_is_told(app, tmp_path):
    for step in ("open", "default_temps"):
        backend = DemoBackend()
        setattr(backend, step, lambda: 1 / 0)
        controller = Controller(backend, Config(tmp_path / "config.json"), POLL)
        controller.start()
        wait_until(lambda: controller.error)
        assert "division by zero" in controller.error and not controller.is_ready
        controller.shutdown()
        assert backend.closed


def test_shutdown_closes_backend(make):
    controller, backend = make()
    controller.shutdown()
    assert backend.closed


def test_names_and_groups_are_saved(make):
    controller, _ = make()
    controller.rename_fan(CPU, "Ryzen")
    controller.create_group("A", [CPU, PUMP], CPU)
    controller.set_expanded("A", True)
    controller.rename_group("A", "Water cooling")
    controller.set_group([CPU], None)  # The name stays even with one fan left
    config = Config.load(controller.config.path)
    assert (config.fans[CPU].name, config.group_ids("Water cooling")) == ("Ryzen", [PUMP])
    assert config.expanded == ["Water cooling"]
    controller.set_group([PUMP], None)
    assert Config.load(controller.config.path).expanded == []


def test_locked_settings_file_does_not_stop_control(make):
    controller, backend = make()
    problems = []
    controller.problem.connect(problems.append)
    with open(controller.config.path, encoding="utf-8"):  # Another program has it open
        controller.set_targets({CHASSIS: 77})
        controller.set_targets({CHASSIS: 78})
        wait_until(lambda: backend.values[CHASSIS] == 78)
    assert len(problems) == 1 and problems[0].startswith("Could not save the settings")
    controller.shutdown()  # Tries again
    assert Config.load(controller.config.path).last[CHASSIS] == 78


# --- Setting the speeds ---


def test_values_are_clamped_to_safe_range(make):
    controller, backend = make()
    apply(controller.set_targets, {CPU: 0, PUMP: 10, GPU: 0, CHASSIS: 150})
    assert backend.values[CPU] == 30
    assert backend.values[PUMP] == 50
    assert backend.values[GPU] == 30
    assert backend.values[CHASSIS] == 100
    assert default_minimum("Chassis Fan 1", 0) == 0


def test_failing_to_set_a_fan_is_told_by_its_name(make):
    controller, backend = make()
    controller.rename_fan(CHASSIS, "Front")
    set_percent = backend.set_percent

    def fail(fan_id, percent):
        if fan_id == CHASSIS:
            raise OSError("refused")
        set_percent(fan_id, percent)

    backend.set_percent = fail
    problems = []
    controller.problem.connect(problems.append)
    assert apply(controller.set_targets, {CHASSIS: 50, CPU: 60}) == "Front: refused"
    assert problems == ["Could not set the fans\nFront: refused"]
    assert backend.values[CPU] == 60  # The others are set all the same


def test_fan_follows_temperature(make):
    controller, backend = make()
    curve = CurveSet((Curve(((40, 10), (60, 50), (80, 100)), (SSD,)),))  # Not shown
    assert apply(controller.set_targets, {CHASSIS: curve, CPU: curve}) == ""
    assert (backend.values[CHASSIS], backend.values[CPU]) == (20, 35)  # The CPU minimum is 30%
    set_temp(backend, SSD, 80.0)
    wait_until(lambda: backend.values[CHASSIS] == backend.values[CPU] == 100)
    set_temp(backend, SSD, None)
    wait_until(lambda: controller.blind == {CHASSIS, CPU})
    apply(controller.set_targets, {CHASSIS: 25})  # Back to fixed, it stops following
    set_temp(backend, SSD, 80.0)
    wait_until(lambda: not controller.blind)
    assert backend.values[CHASSIS] == 25


def test_fan_is_raised_and_reported_when_nothing_can_be_read(make, caplog):
    controller, backend = make()
    apply(controller.set_targets, {CHASSIS: one(LINE, SSD), CPU: 50})
    backend.read = lambda: 1 / 0
    wait_until(lambda: backend.values[CHASSIS] == 100)
    wait_until(lambda: controller.blind == {CHASSIS})
    QTest.qWait(POLL * 5)
    assert controller.snapshot.fans == {}  # Old readings do not stay
    errors = [r for r in caplog.records if r.levelno == logging.ERROR]
    assert len(errors) == 1  # Not at every reading


def test_drift_is_corrected(make):
    controller, backend = make()
    apply(controller.set_targets, {CHASSIS: 70})
    backend.values[CHASSIS] = 20  # As if the value was reset by a resume etc.
    wait_until(lambda: backend.values[CHASSIS] == 70)


def test_conflict_with_other_software_is_reported(make):
    controller, backend = make()
    backend.ignore_writes = True
    controller.set_targets({CHASSIS: 90})
    wait_until(lambda: CHASSIS in controller.stuck, POLL * DRIFT_POLLS * STUCK_REWRITES * 20)


def test_fan_that_slows_down_late_is_not_reported(make):
    controller, backend = make()
    set_temp(backend, SSD, 100.0)
    curve = Curve(((40, 10), (100, 100)), (SSD,), hold=0)
    apply(controller.set_targets, {CHASSIS: CurveSet((curve,))})
    wait_until(lambda: backend.values[CHASSIS] == 100)
    read, speeds = backend.read, [100.0] * 4

    def read_late():
        snapshot = read()
        speeds.append(snapshot.fans[CHASSIS].percent)
        snapshot.fans[CHASSIS].percent = speeds[-4]  # From three readings ago
        return snapshot

    backend.read = read_late
    reported = []
    controller.updated.connect(lambda: reported.extend(controller.stuck))
    backend.writes.clear()
    set_temp(backend, SSD, 40.0)
    wait_until(lambda: backend.values[CHASSIS] == 10)
    QTest.qWait(POLL * DRIFT_POLLS * 2)
    assert not reported
    percents = [percent for _, percent in backend.writes]
    assert percents == sorted(set(percents), reverse=True)  # Nor set again on the way


def test_new_curves_follow_the_temperature_that_fits_the_fan(make):
    controller, _ = make()
    first = lambda fan_id: controller.last_value(fan_id, CurveSet).temps
    assert [first(fan_id) for fan_id in (CPU, PUMP)] == [(CPU_TEMP,)] * 2
    assert first(GPU) == ("/demo-gpu/0",)
    assert first(CHASSIS) == (CPU_TEMP,)  # Until a disk is shown
    controller.config.temps[0].id = SSD
    assert first(CHASSIS) == (SSD,)


# --- Presets ---


def test_preset_switches_all_fans_together(make):
    controller, backend = make()
    apply(controller.set_targets, {CHASSIS: 30, GPU: 40})
    controller.save_preset("Quiet")
    apply(controller.set_targets, {CHASSIS: 80, GPU: 90})
    controller.save_preset("Busy")
    backend.writes.clear()

    assert apply(controller.apply_preset, "Quiet") == ""
    assert (backend.values[CHASSIS], backend.values[GPU]) == (30, 40)
    assert {fan_id for fan_id, _ in backend.writes} == {CHASSIS, GPU}  # Not the automatic ones
    assert not controller.is_modified()


def test_preset_can_return_a_fan_to_auto(make):
    controller, backend = make()
    controller.save_preset("Auto")
    apply(controller.set_targets, {CHASSIS: 30})
    apply(controller.apply_preset, "Auto")
    assert backend.values[CHASSIS] is None


def test_hiding_a_fan_only_leaves_it_out_of_the_list(make):
    controller, _ = make()
    apply(controller.set_targets, {PUMP: 60})
    controller.save_preset("Quiet")
    apply(controller.set_targets, {PUMP: 80})
    controller.set_hidden(PUMP, True)
    controller.save_preset("Busy")
    assert PUMP not in [f.id for f in controller.visible_fans()]
    controller.apply_preset("Quiet")
    assert controller.targets[PUMP] == 60
    controller.edit_targets({PUMP: 70})
    assert controller.is_modified()
    controller.apply_preset("Busy")
    controller.shutdown()

    _, backend = make()
    wait_until(lambda: backend.values[PUMP] == 80)


def test_raised_minimum_does_not_mark_presets_as_changed(make):
    controller, _ = make()
    controller.set_targets({CHASSIS: 20})
    controller.save_preset("Quiet")
    controller.config.fans[CHASSIS].minimum = 35
    controller.apply_preset("Quiet")
    assert controller.targets[CHASSIS] == 35
    assert not controller.is_modified()


@pytest.fixture
def presets(make):
    controller, _ = make()
    for name, percent in (("Busy", 80), ("Medium", 60), ("Quiet", 20)):
        controller.set_targets({CHASSIS: percent})
        controller.save_preset(name)
    return controller


def test_hold_restores_previous_state(presets):
    presets.set_targets({CHASSIS: 25})  # Unsaved changes are restored too
    hold = presets.hold_preset("Busy")
    assert (presets.targets[CHASSIS], presets.config.active) == (80, "Busy")
    assert presets.config.last[CHASSIS] == 25
    presets.release_hold(hold)
    assert (presets.targets[CHASSIS], presets.config.active) == (25, "Quiet")


def test_overlapping_holds(presets):
    first = presets.hold_preset("Busy")
    second = presets.hold_preset("Medium")
    presets.release_hold(first)
    assert presets.targets[CHASSIS] == 60
    presets.release_hold(second)
    assert presets.targets[CHASSIS] == 20


def test_manual_change_during_hold_is_kept(presets):
    hold = presets.hold_preset("Busy")
    presets.set_targets({CHASSIS: 95})
    second = presets.hold_preset("Medium")
    presets.release_hold(second)  # Back to the change, not to the first hold
    assert presets.targets[CHASSIS] == 95
    presets.release_hold(hold)
    assert presets.targets[CHASSIS] == 95


def test_held_preset_stays_if_it_is_selected_by_hand(presets):
    for select in (presets.apply_preset, presets.select_preset):
        presets.apply_preset("Quiet")
        hold = presets.hold_preset("Busy")
        select("Busy")
        presets.release_hold(hold)
        assert (presets.targets[CHASSIS], presets.config.active) == (80, "Busy")


def test_presets_can_be_renamed_while_held(presets):
    first = presets.hold_preset("Busy")
    second = presets.hold_preset("Medium")
    presets.rename_preset("Busy", "Full")
    presets.rename_preset("Quiet", "Silent")
    presets.release_hold(second)
    assert (presets.targets[CHASSIS], presets.config.active) == (80, "Full")
    presets.release_hold(first)
    assert (presets.targets[CHASSIS], presets.config.active) == (20, "Silent")


def test_selected_preset_can_be_deleted(presets):
    presets.delete_preset("Quiet")
    assert presets.config.active is None and not presets.is_modified()
    assert list(Config.load(presets.config.path).presets) == ["Busy", "Medium"]
