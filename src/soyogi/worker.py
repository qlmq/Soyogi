"""Reads and sets the fans in a thread of its own, so that the window never has to wait."""

from __future__ import annotations

import logging
import time
from collections import deque
from dataclasses import dataclass, field

from PySide6.QtCore import QObject, QTimer, Signal, Slot

from soyogi.backend import Backend, Snapshot
from soyogi.config import Value
from soyogi.curve import CurveSet, SetFollower

log = logging.getLogger(__name__)

TOLERANCE = 3  # Allowed difference between target and actual speed (%)
DRIFT_POLLS = 5  # Set the speed again after being off for this many polls in a row
STUCK_REWRITES = 3  # Report a possible conflict if setting it this many times does not help


@dataclass
class Control:
    """How a fan is being controlled."""

    target: int | None = None  # None until its curves have decided for the first time
    follower: SetFollower | None = None  # None if the speed is fixed
    # The actual speed takes a while to follow, so one between the last few targets is fine too
    recent: deque[int] = field(default_factory=lambda: deque(maxlen=DRIFT_POLLS))
    drift: int = 0  # Polls in a row with the actual speed off the target
    rewrites: int = 0  # Times the speed was set again without any effect


class Worker(QObject):
    opened = Signal(object, object, str)  # list[Fan], list[Temp] to show at first, error
    temps_listed = Signal(object, str)  # list[tuple[Temp, float]], error
    # Snapshot, fans not following, fans without a temperature, time left holding the speed
    polled = Signal(object, object, object, object)
    written = Signal(int, object)  # Token, errors by fan

    def __init__(self, backend: Backend, poll_ms: int) -> None:
        super().__init__()
        self._backend = backend
        self._poll_ms = poll_ms
        self._controls: dict[str, Control] = {}  # Without the fans left to the BIOS or driver
        self._temps: dict[str, float | None] = {}
        self._failing: set[str] = set()  # What to stay silent about in the log
        self._timer: QTimer | None = None

    @Slot()
    def start(self) -> None:
        try:
            fans, temps = self._backend.open(), self._backend.default_temps()
        except Exception as error:
            log.exception("Failed to initialize the hardware")
            self.opened.emit([], [], str(error))
            return
        self.opened.emit(fans, temps, "")
        self._timer = QTimer(self)
        self._timer.timeout.connect(self.poll)
        self._timer.start(self._poll_ms)
        self.poll()

    @Slot()
    def stop(self) -> None:
        if self._timer is not None:
            self._timer.stop()
        try:
            self._backend.close()
        except Exception:
            log.exception("Failed to shut down cleanly")

    @Slot(object, int)
    def write(self, values: dict[str, Value], token: int) -> None:
        errors = {}
        for fan_id, value in values.items():
            try:
                self._write(fan_id, value)
            except Exception as error:
                log.exception("Failed to set the fan: %s", fan_id)
                errors[fan_id] = str(error)
        self.written.emit(token, errors)

    def _write(self, fan_id: str, value: Value) -> None:
        previous = self._controls.pop(fan_id, None)
        if value is None:
            self._backend.set_auto(fan_id)
        elif isinstance(value, CurveSet):
            # Until the curves have decided, the fan stays as it is
            target = None if previous is None else previous.target
            control = self._controls[fan_id] = Control(target, SetFollower(value))
            if all(self._temps.get(temp_id) is not None for temp_id in value.temps):
                self._follow(fan_id, control)
        else:
            self._controls[fan_id] = Control(value)
            self._backend.set_percent(fan_id, value)

    @Slot(object)
    def watch_temps(self, temp_ids: list[str]) -> None:
        self._backend.watch(temp_ids)
        self.poll()

    @Slot()
    def list_temps(self) -> None:
        try:
            temps = self._backend.list_temps()
        except Exception as error:
            log.exception("Failed to list the temperature sensors")
            self.temps_listed.emit([], str(error))
            return
        for temp, value in temps:
            log.info("Temperature sensor: %s / %s = %.0f", temp.source, temp.name, value)
        self.temps_listed.emit(temps, "")

    @Slot()
    def poll(self) -> None:
        try:
            snapshot = self._backend.read()
            self._failing.discard("")
        except Exception:
            # If this goes on, the curves go to their highest speeds
            self._log_once("", "Failed to read the sensors")
            snapshot = Snapshot()
        self._temps = snapshot.temps
        for fan_id, control in self._controls.items():
            try:
                self._correct_drift(fan_id, control, snapshot)
                if control.follower is not None:
                    self._follow(fan_id, control)
                self._failing.discard(fan_id)
            except Exception:
                self._log_once(fan_id, f"Failed to set the fan: {fan_id}")
        stuck = {k for k, c in self._controls.items() if c.rewrites >= STUCK_REWRITES}
        followers = {k: c.follower for k, c in self._controls.items() if c.follower is not None}
        blind = {k for k, follower in followers.items() if follower.blind}
        holding = {k: follower.holding for k, follower in followers.items()}
        self.polled.emit(snapshot, stuck, blind, holding)

    def _log_once(self, key: str, message: str) -> None:
        """Polling repeats the same failure every few seconds, so log just the first in a row."""
        if key not in self._failing:
            self._failing.add(key)
            log.exception(message)

    def _follow(self, fan_id: str, control: Control) -> None:
        was_blind = control.follower.blind
        percent = control.follower.update(self._temps, time.monotonic())
        if control.follower.blind and not was_blind:
            log.warning("Cannot read the temperature, using the highest speed: %s", fan_id)
        if percent is not None and percent != control.target:
            self._backend.set_percent(fan_id, percent)
            control.target = percent

    def _correct_drift(self, fan_id: str, control: Control, snapshot: Snapshot) -> None:
        """Set the speed again if something else, such as waking from sleep, has changed it."""
        reading = snapshot.fans.get(fan_id)
        if control.target is None or reading is None or reading.percent is None:
            return
        control.recent.append(control.target)
        low, high = min(control.recent), max(control.recent)
        if low - TOLERANCE <= reading.percent <= high + TOLERANCE:
            control.drift = control.rewrites = 0
            return
        control.drift += 1
        if control.drift >= DRIFT_POLLS:
            control.drift = 0
            control.rewrites += 1
            if control.rewrites == STUCK_REWRITES:
                log.warning(
                    "Does not follow its setting: %s (%d%%, actually %.0f%%)",
                    fan_id, control.target, reading.percent,
                )  # fmt: skip
            self._backend.set_percent(fan_id, control.target)
