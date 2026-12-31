"""The settings of the fans, the presets and the temperatures. The worker applies them."""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterable

from PySide6.QtCore import QMetaObject, QObject, Qt, QThread, Signal, Slot

from soyogi.backend import Backend, Fan, Snapshot, Temp, is_storage
from soyogi.config import Config, FanSettings, TempSettings, Value
from soyogi.curve import Curve, CurveSet
from soyogi.history import History
from soyogi.i18n import tr
from soyogi.worker import Worker

log = logging.getLogger(__name__)

POLL_MS = 2000

# Shape of a curve when first used
CHIP_POINTS = ((40, 30), (60, 45), (75, 70), (85, 100))
STORAGE_POINTS = ((35, 30), (45, 45), (55, 70), (65, 100))


class Controller(QObject):
    ready = Signal()  # The fans have been found, or looking for them has failed (see `error`)
    updated = Signal()  # The readings have been updated
    fans_changed = Signal()  # Names, order and groups of the fans, and which ones are hidden
    targets_changed = Signal()
    targets_replaced = Signal()  # Other than by editing. Comes just before targets_changed
    presets_changed = Signal()
    temps_changed = Signal()  # The temperatures to show, or their names
    temps_listed = Signal(object, str)  # Result of request_temps()
    problem = Signal(str)  # A text for the user
    _write = Signal(object, int)
    _watch = Signal(object)
    _list_temps = Signal()

    def __init__(self, backend: Backend, config: Config, poll_ms: int = POLL_MS) -> None:
        super().__init__()
        self.config = config
        self.fans: dict[str, Fan] = {}
        self.targets: dict[str, Value] = {}
        self.history = History()
        self.is_ready = False
        self.error = ""  # Why the fans could not be looked for
        self.snapshot = Snapshot()
        self.stuck: set[str] = set()  # Fans that do not follow their settings
        self.blind: set[str] = set()  # Fans at their highest speed for lack of a temperature
        self.holding: dict[str, list[float | None]] = {}  # Seconds left to hold, per curve
        self._callbacks: dict[int, Callable[[str], None]] = {}
        self._token = 0
        self._new_fans: list[Fan] = []
        self._watched: list[str] | None = None
        self._previous: dict[tuple[str, type], Value] = {}  # The last setting of each kind
        self._save_failed = False
        self._holds: dict[int, str] = {}  # Presets applied temporarily
        self._hold_id = 0
        self._held_targets: dict[str, Value] = {}
        self._base: tuple[str | None, dict[str, Value]] = (None, {})  # To return to afterwards

        self._thread = QThread()
        self._worker = Worker(backend, poll_ms)
        self._worker.moveToThread(self._thread)
        self._thread.started.connect(self._worker.start)
        self._write.connect(self._worker.write)
        self._watch.connect(self._worker.watch_temps)
        self._list_temps.connect(self._worker.list_temps)
        self._worker.temps_listed.connect(self.temps_listed)
        self._worker.opened.connect(self._on_opened)
        self._worker.polled.connect(self._on_polled)
        self._worker.written.connect(self._on_written)

    def start(self) -> None:
        self._thread.start()

    def shutdown(self) -> None:
        """Return the fans to their control before the start, and stop."""
        if self._save_failed:
            self._save()
        if self._thread.isRunning():
            QMetaObject.invokeMethod(
                self._worker, "stop", Qt.ConnectionType.BlockingQueuedConnection
            )
            self._thread.quit()
            self._thread.wait()

    def _save(self) -> None:
        """Failing to save does not stop the control. The next change or quitting tries again."""
        try:
            self.config.save()
            self._save_failed = False
        except OSError as error:
            log.error("Cannot save the settings: %s", error)
            if not self._save_failed:
                self._save_failed = True
                self.problem.emit(tr("Could not save the settings") + f"\n{error}")

    # --- Names, order and groups of the fans ---

    def ordered_fans(self) -> list[Fan]:
        return [self.fans[fan_id] for fan_id in self.config.order() if fan_id in self.fans]

    def visible_fans(self) -> list[Fan]:
        return [f for f in self.ordered_fans() if not self.config.fans[f.id].hidden]

    def _save_fans(self) -> None:
        self._save()
        self.fans_changed.emit()

    def rename_fan(self, fan_id: str, name: str) -> None:
        self.config.fans[fan_id].name = name
        self._save_fans()

    def set_hidden(self, fan_id: str, hidden: bool) -> None:
        """Only leaves the fan out of the list. Its settings stay, in the presets too."""
        self.config.fans[fan_id].hidden = hidden
        self._save_fans()

    def set_group(self, fan_ids: list[str], group: str | None) -> None:
        """Put fans in a group, or take them out if it is None."""
        self.config.set_group(fan_ids, group)
        self._save_fans()

    def rename_group(self, old: str, new: str) -> None:
        self.config.rename_group(old, new)
        self._save_fans()

    def set_expanded(self, group: str, expanded: bool) -> None:
        others = [g for g in self.config.expanded if g != group]
        self.config.expanded = [*others, group] if expanded else others
        self._save_fans()

    def move_group(self, group: str, anchor: str | None, after: bool) -> None:
        """Place the group before or after the anchor, or at the bottom if it is None."""
        self.config.move_fans(self.config.group_ids(group), anchor, after)
        self._save_fans()

    def move_fan(self, fan_id: str, group: str | None, anchor: str | None, after: bool) -> None:
        """Place the fan like move_group(), and put it in the group or take it out of any."""
        self._put_in_group(fan_id, group)
        self.config.move_fans([fan_id], anchor, after)
        self._save_fans()

    def join_group(self, fan_id: str, group: str) -> None:
        """Put the fan at the end of the group."""
        others = [other for other in self.config.group_ids(group) if other != fan_id]
        self.move_fan(fan_id, group, others[-1], after=True)

    def create_group(self, group: str, fan_ids: list[str], like: str) -> None:
        """The fans take over the settings of the one given by `like`."""
        self.config.set_group(fan_ids, group)
        self.set_targets(dict.fromkeys(fan_ids, self.targets.get(like)))
        self._save_fans()

    def _put_in_group(self, fan_id: str, group: str | None) -> None:
        settings = self.config.fans[fan_id]
        if group is None:
            self.config.set_group([fan_id], None)
        elif settings.group != group or settings.hidden:
            # A fan that joins a group takes over its settings
            members = [f.id for f in self.visible_fans() if self.config.fans[f.id].group == group]
            settings.hidden = False
            self.config.set_group([fan_id], group)
            if members:
                self.set_targets({fan_id: self.targets.get(members[0])})

    # --- Settings of the fans ---

    def limits(self, fan_id: str) -> tuple[int, int]:
        fan = self.fans[fan_id]
        return max(fan.minimum, self.config.fans[fan_id].minimum), fan.maximum

    def clamp(self, fan_id: str, value: Value) -> Value:
        low, high = self.limits(fan_id)
        if isinstance(value, CurveSet):
            return value.clamped(low, high)
        return value if value is None else min(high, max(low, int(value)))

    def set_targets(
        self,
        values: dict[str, Value],
        done: Callable[[str], None] | None = None,
        remember: bool = True,
    ) -> None:
        """With `remember`, these settings are also restored at the next start.

        Clears the edit history, as switching presets etc. changes what it is based on.
        """
        self.history.clear()
        self.targets_replaced.emit()
        self._send_targets(values, done, remember)

    def _send_targets(
        self,
        values: dict[str, Value],
        done: Callable[[str], None] | None = None,
        remember: bool = True,
    ) -> None:
        before = dict(self.targets)
        for fan_id, value in values.items():
            if fan_id in self.fans:
                previous = before.get(fan_id)
                self._previous[fan_id, type(previous)] = previous
                self.targets[fan_id] = self.clamp(fan_id, value)
        if remember:
            # Fans that are not connected now may be back at the next start
            absent = {k: v for k, v in (self.config.last | values).items() if k not in self.fans}
            self.config.last = absent | self.targets
            self._save()
        self._token += 1
        if done is not None:
            self._callbacks[self._token] = done
        self._update_watch()
        # Do not touch fans that are, and stay, under the control of the BIOS or driver
        changed = {
            fan_id: self.targets[fan_id]
            for fan_id in values
            if fan_id in self.fans and (before.get(fan_id), self.targets[fan_id]) != (None, None)
        }
        self._write.emit(changed, self._token)
        self.targets_changed.emit()

    def last_value(self, fan_id: str, kind: type) -> Value:
        """Initial value when switching to fixed (int) or curves (CurveSet): the last one if any."""
        presets = self.config.presets
        active = presets.get(self.config.active, {})
        for value in (
            self._previous.get((fan_id, kind)),
            *(values.get(fan_id) for values in (active, *presets.values())),
        ):
            if isinstance(value, kind):
                return value
        if kind is CurveSet:
            return CurveSet((self._first_curve(fan_id),))
        reading = self.snapshot.fans.get(fan_id)
        percent = None if reading is None else reading.percent
        return self.limits(fan_id)[1] if percent is None else round(percent)

    def _first_curve(self, fan_id: str) -> Curve:
        """GPU fans follow the GPU, CPU fans and pumps the CPU, and others the disks shown."""
        fan = self.fans[fan_id]
        name = fan.name.lower()
        if not fan.is_gpu and "cpu" not in name and "pump" not in name:
            disks = tuple(t.id for t in self.config.temps or () if is_storage(t.id))
            if disks:
                return Curve(STORAGE_POINTS, disks)
        return Curve(CHIP_POINTS, () if fan.temp_id is None else (fan.temp_id,))

    def another_curve(self, curves: CurveSet) -> Curve:
        """Initial value of an added curve. Follows a shown temperature that is not used yet."""
        unused = (t.id for t in self.config.temps or () if t.id not in curves.temps)
        temps = tuple(unused)[:1] or curves.curves[0].temps[:1]
        return Curve(STORAGE_POINTS if any(map(is_storage, temps)) else CHIP_POINTS, temps)

    # --- Editing, undo and redo ---

    def _changes(self, values: dict[str, Value]) -> dict[str, Value]:
        """Only what differs from now. Writing to an unchanged fan would cut its hold time short."""
        clamped = {k: self.clamp(k, v) for k, v in values.items() if k in self.fans}
        return {k: v for k, v in clamped.items() if v != self.targets.get(k)}

    def edit_targets(self, values: dict[str, Value], merge: bool = False) -> None:
        """An undoable change. With `merge`, it continues the last change as a single step."""
        if not merge:
            self.history.begin()
        changes = self._changes(values)
        if changes:
            self.history.record({k: self.targets.get(k) for k in changes}, changes)
            self._send_targets(changes)

    def undo(self) -> list[str]:
        """Returns the fans whose settings were restored."""
        return self._restore(self.history.undo())

    def redo(self) -> list[str]:
        return self._restore(self.history.redo())

    def _restore(self, values: dict[str, Value]) -> list[str]:
        changes = self._changes(values)
        self._send_targets(changes)
        return list(changes)

    def unsaved(self, fan_ids: Iterable[str]) -> dict[str, Value]:
        """The preset's settings for the fans that differ from the selected preset."""
        preset = self.config.presets.get(self.config.active, {})
        return self._changes({k: preset[k] for k in fan_ids if k in preset})

    def is_modified(self) -> bool:
        """Whether the settings differ from the selected preset."""
        return bool(self.unsaved(self.fans))

    def revert(self, fan_ids: Iterable[str]) -> None:
        """Return to the settings saved in the selected preset. This can be undone too."""
        self.edit_targets(self.unsaved(fan_ids))

    # --- Presets ---

    def apply_preset(self, name: str, done: Callable[[str], None] | None = None) -> None:
        self._holds.clear()  # From now on this preset stays, even if it was held before
        self.config.active = name
        self.set_targets(self.config.presets[name], done)
        self.presets_changed.emit()

    def select_preset(self, name: str) -> None:
        """Selection in the window. The selected preset again resets just the changed fans to it."""
        if name == self.config.active and not self._holds:
            self.revert(self.fans)
        else:
            self.apply_preset(name)

    def hold_preset(self, name: str, done: Callable[[str], None] | None = None) -> int:
        """Apply a preset only until release_hold() is called."""
        if not self._holds or self.targets != self._held_targets:
            # Changes made by hand end the earlier holds, and are what to return to
            self._holds.clear()
            self._base = (self.config.active, dict(self.targets))
        self._hold_id += 1
        self._holds[self._hold_id] = name
        self._apply_held(name, done)
        return self._hold_id

    def release_hold(self, hold_id: int) -> None:
        if self._holds.pop(hold_id, None) is None or self.targets != self._held_targets:
            return  # The settings were changed by hand meanwhile, so those take priority
        remaining = [n for n in self._holds.values() if n in self.config.presets]
        if remaining:
            self._apply_held(remaining[-1])
            return
        active, values = self._base
        self.config.active = active if active in self.config.presets else None
        self.set_targets({k: values.get(k) for k in self.targets})
        self.presets_changed.emit()

    def _apply_held(self, name: str, done: Callable[[str], None] | None = None) -> None:
        self.config.active = name
        self.set_targets(self.config.presets[name], done, remember=False)
        self._held_targets = dict(self.targets)
        self.presets_changed.emit()

    def save_preset(self, name: str) -> None:
        # Overwriting a preset keeps the values of fans that are not present now
        values = {fan_id: self.targets.get(fan_id) for fan_id in self.fans}
        self.config.presets[name] = self.config.presets.get(name, {}) | values
        self.config.active = name
        self._save_presets()

    def rename_preset(self, old: str, new: str) -> None:
        def renamed(name: str | None) -> str | None:
            return new if name == old else name

        self.config.presets = {renamed(k): v for k, v in self.config.presets.items()}
        self.config.active = renamed(self.config.active)
        self._holds = {k: renamed(name) for k, name in self._holds.items()}
        self._base = (renamed(self._base[0]), self._base[1])
        self._save_presets()

    def delete_preset(self, name: str) -> None:
        del self.config.presets[name]
        if self.config.active == name:
            self.config.active = None
        self._save_presets()

    def _save_presets(self) -> None:
        self._save()
        self.presets_changed.emit()

    # --- Temperatures ---

    def temps(self) -> list[tuple[str, float | None]]:
        """Names and values of the temperatures to show."""
        values = self.snapshot.temps
        return [(t.label, values.get(t.id)) for t in self.config.temps or ()]

    def temp_label(self, temp_id: str) -> str:
        return self.config.temp_labels.get(temp_id, tr("Unknown temperature"))

    def curve_temp(self, curve: Curve) -> float | None:
        """The current temperature that the curve follows."""
        values = [self.snapshot.temps.get(temp_id) for temp_id in curve.temps]
        return max((v for v in values if v is not None), default=None)

    def _update_watch(self) -> None:
        """Read the temperatures that are shown or used by curves."""
        ids = [t.id for t in self.config.temps or ()]
        for value in self.targets.values():
            if isinstance(value, CurveSet):
                ids += value.temps
        ids = list(dict.fromkeys(ids))
        if ids != self._watched:
            self._watched = ids
            self._watch.emit(ids)

    def request_temps(self) -> None:
        """Get the temperatures to choose from. The result arrives through temps_listed."""
        self._list_temps.emit()

    def set_temps(self, temps: list[TempSettings]) -> None:
        self.config.temps = temps
        self.config.temp_labels |= {t.id: t.label for t in temps}
        self._save()
        self._update_watch()
        self.temps_changed.emit()

    # --- Other settings ---

    def set_language(self, code: str) -> None:
        """Takes effect from the next start."""
        self.config.language = code
        self._save()

    def set_editor_open(self, is_open: bool) -> None:
        if is_open != self.config.editor_open:
            self.config.editor_open = is_open
            self._save()

    # --- Notifications from the worker ---

    @Slot(object, object, str)
    def _on_opened(self, fans: list[Fan], temps: list[Temp], error: str) -> None:
        if error:
            self.error = tr("Could not look for fans: {error}").format(error=error)
            self.ready.emit()
            return
        self.fans = {f.id: f for f in fans}
        log.info("Found fans: %s", ", ".join(f"{f.name} ({f.id})" for f in fans) or "none")
        self._new_fans = [f for f in fans if f.id not in self.config.fans]
        for fan in self._new_fans:
            self.config.fans[fan.id] = FanSettings(fan.name)
        if self.config.temps is None:
            self.config.temps = [TempSettings(t.id, t.label) for t in temps]
        shown = {t.id: t.label for t in self.config.temps}
        self.config.temp_labels = {t.id: t.label for t in temps} | self.config.temp_labels | shown
        self._update_watch()

    @Slot(object, object, object, object)
    def _on_polled(
        self,
        snapshot: Snapshot,
        stuck: set[str],
        blind: set[str],
        holding: dict[str, list[float | None]],
    ) -> None:
        if not self.is_ready and self.fans and not snapshot.fans:
            return  # The first reading failed, so wait for one that works
        self.snapshot = snapshot
        self.stuck = stuck
        self.blind = blind
        self.holding = holding
        if not self.is_ready:
            self._finish_startup()
        self.updated.emit()

    def _finish_startup(self) -> None:
        self.is_ready = True
        # Of the headers found for the first time, hide those that seem to have nothing connected
        # (except on GPUs, whose fans can stop and read 0 rpm)
        for fan in self._new_fans:
            if not fan.is_gpu and not self.snapshot.fans[fan.id].rpm:
                self.config.fans[fan.id].hidden = True
        self._save()
        self.ready.emit()
        # Restore only fixed speeds and curves; do not touch fans left to the BIOS etc.
        last = {k: v for k, v in self.config.last.items() if v is not None}
        if last:
            self.set_targets(last)

    @Slot(int, object)
    def _on_written(self, token: int, errors: dict[str, str]) -> None:
        error = "\n".join(f"{self.config.fans[k].name}: {text}" for k, text in errors.items())
        if error:
            self.problem.emit(tr("Could not set the fans") + f"\n{error}")
        callback = self._callbacks.pop(token, None)
        if callback is not None:
            callback(error)
