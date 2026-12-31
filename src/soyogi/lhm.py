"""The real hardware, through LibreHardwareMonitor."""

from __future__ import annotations

import logging
import math
import time

from soyogi.backend import STORAGE_PREFIX, Fan, Reading, Snapshot, Temp, default_minimum, is_storage
from soyogi.i18n import tr

log = logging.getLogger(__name__)

DISK_INTERVAL = 30.0  # Seconds between readings of a disk


class Node:
    """A piece of hardware, with the sensors that matter here by their ids."""

    def __init__(self, hardware) -> None:
        hardware.Update()
        self.hardware = hardware
        self.kind = str(hardware.HardwareType)
        self.is_gpu = self.kind.startswith("Gpu")
        sensors = {str(s.Identifier): s for s in hardware.Sensors}
        self.controls = {
            key: sensor
            for key, sensor in sensors.items()
            if str(sensor.SensorType) == "Control" and sensor.Control is not None
        }
        self.rpm = {key: sensors.get(key.replace("/control/", "/fan/")) for key in self.controls}
        self.temps = {key: s for key, s in sensors.items() if _is_temperature(s)}
        self.main_temp = next(iter(self.temps), None)

    @property
    def source(self) -> str:
        """Heading of its temperatures in the selection dialog."""
        name = self.hardware.Name
        if self.kind == "Cpu" or self.is_gpu:
            return name
        return tr("Motherboard ({name})").format(name=name)


class LhmBackend:
    """Use it from a single thread only."""

    def __init__(self) -> None:
        self._computer = None
        self._disks: Disks | None = None
        self._nodes: list[Node] = []
        self._controls: dict[str, object] = {}
        self._labels: dict[str, str] = {}  # Short names of the main temperatures
        self._watched: list[str] = []

    def open(self) -> list[Fan]:
        # Loading .NET is slow, so put it off until it is needed
        from HardwareMonitor.Hardware import Computer

        self._computer = computer = Computer()
        computer.IsMotherboardEnabled = True
        computer.IsCpuEnabled = True
        computer.IsGpuEnabled = True
        computer.Open()
        self._disks = Disks(computer)
        parts = [part for whole in computer.Hardware for part in (whole, *whole.SubHardware)]
        self._nodes = [Node(part) for part in parts]
        self._controls = {key: s for node in self._nodes for key, s in node.controls.items()}

        cpus = [node for node in self._nodes if node.kind == "Cpu" and node.temps][:1]
        gpus = [node for node in self._nodes if node.is_gpu and node.temps]
        # Next to a graphics card, the one built into the CPU is of little interest
        gpus = [node for node in gpus if node.controls] or gpus[:1]
        for name, nodes in (("CPU", cpus), ("GPU", gpus)):
            for i, node in enumerate(nodes, 1):
                self._labels[node.main_temp] = name if i == 1 else f"{name} {i}"
        cpu_temp = cpus[0].main_temp if cpus else None
        return [
            Fan(
                id=key,
                name=sensor.Name,
                minimum=default_minimum(sensor.Name, sensor.Control.MinSoftwareValue),
                maximum=int(sensor.Control.MaxSoftwareValue),
                is_gpu=node.is_gpu,
                temp_id=node.main_temp if node.is_gpu else cpu_temp,
            )
            for node in self._nodes
            for key, sensor in node.controls.items()
        ]

    def close(self) -> None:
        """Return the fans to the control they had before the start."""
        if self._computer is None:
            return
        # LHM 0.9.6 does this on closing too, but resets the fans of NVIDIA cards by their position
        # in the list instead of their number, which can leave one of them at the last speed
        for fan_id, sensor in self._controls.items():
            try:
                if str(sensor.Control.ControlMode) == "Software":
                    sensor.Control.SetDefault()
            except Exception:
                log.exception("Failed to return the fan to its original control: %s", fan_id)
        self._computer.Close()
        self._computer = None

    # --- Temperatures ---

    def _temp(self, node: Node, temp_id: str) -> Temp:
        name = node.temps[temp_id].Name
        return Temp(temp_id, node.source, name, self._labels.get(temp_id, name))

    def default_temps(self) -> list[Temp]:
        return [self._temp(n, i) for n in self._nodes for i in n.temps if i in self._labels]

    def list_temps(self) -> list[tuple[Temp, float]]:
        """Every temperature that can be read now. Takes a few seconds, as it looks at disks too."""
        found = []
        for node in self._nodes:
            if node.temps:
                node.hardware.Update()
                found += [(self._temp(node, i), _temperature(s)) for i, s in node.temps.items()]
        found += sorted(self._disks.read_all(), key=lambda item: item[0].name)
        return [(temp, value) for temp, value in found if value is not None]

    def watch(self, temp_ids: list[str]) -> None:
        self._watched = list(temp_ids)

    # --- Fans ---

    def read(self) -> Snapshot:
        temps: dict[str, float | None] = dict.fromkeys(self._watched)
        fans = {}
        for node in self._nodes:
            watched = [i for i in self._watched if i in node.temps]
            if node.controls or watched:
                node.hardware.Update()
            for temp_id in watched:
                temps[temp_id] = _temperature(node.temps[temp_id])
            for fan_id, sensor in node.controls.items():
                fans[fan_id] = Reading(_value(sensor), _value(node.rpm[fan_id]))
        temps |= self._disks.read([i for i in self._watched if is_storage(i)])
        return Snapshot(fans, temps)

    def set_percent(self, fan_id: str, percent: int) -> None:
        control = self._controls[fan_id].Control
        # LHM skips writing the same value again. Go back to automatic first, so that the value
        # is really written after a resume or after other software has overwritten it.
        if str(control.ControlMode) == "Software" and control.SoftwareValue == percent:
            control.SetDefault()
        control.SetSoftware(float(percent))

    def set_auto(self, fan_id: str) -> None:
        self._controls[fan_id].Control.SetDefault()


class Disks:
    """The temperatures of disks. Reading one can take a while, so each is read now and then."""

    def __init__(self, computer) -> None:
        self._computer = computer
        self._hardware: dict[str, object] = {}  # Connected disks by key
        self._values: dict[str, dict[str, float | None]] = {}  # By key, then by temperature id
        self._read_at: dict[str, float] = {}
        self._found_at = -math.inf
        self._failing: set[str] = set()  # What to stay silent about in the log

    def read_all(self) -> list[tuple[Temp, float | None]]:
        self._find()
        return [item for key in self._hardware for item in self._read_disk(key)]

    def read(self, temp_ids: list[str]) -> dict[str, float | None]:
        """New disks are read at once, and the others in turn, so that the fans need not wait."""
        keys = {temp_id: _key_of(temp_id) for temp_id in temp_ids}
        now = time.monotonic()
        if keys and now - self._found_at >= DISK_INTERVAL:
            try:
                self._find()
            except Exception:
                self._log_once("", "Cannot look for disks")
        connected = [key for key in dict.fromkeys(keys.values()) if key in self._hardware]
        new = [key for key in connected if key not in self._read_at]
        due = [k for k in connected if now - self._read_at.get(k, now) >= DISK_INTERVAL]
        for key in new or sorted(due, key=self._read_at.get)[:1]:
            self._read_disk(key)
        return {temp_id: self._values.get(key, {}).get(temp_id) for temp_id, key in keys.items()}

    def _find(self) -> None:
        self._found_at = time.monotonic()
        self._computer.IsStorageEnabled = True  # Disks are detected only once they are needed
        found = {
            _storage_key(hardware): hardware
            for hardware in self._computer.Hardware
            if str(hardware.HardwareType) == "Storage"
        }
        # When disks come and go, LHM may replace its objects, and the old ones stop working
        same = {key for key, hardware in found.items() if self._hardware.get(key) == hardware}
        self._hardware = found
        self._read_at = {key: at for key, at in self._read_at.items() if key in same}
        self._values = {key: values for key, values in self._values.items() if key in found}
        self._failing.discard("")

    def _read_disk(self, key: str) -> list[tuple[Temp, float | None]]:
        hardware = self._hardware[key]
        self._read_at[key] = time.monotonic()
        result = []
        try:
            hardware.Update()
            letters = _drive_letters(hardware)
            for sensor in hardware.Sensors:
                # Warning and Critical are thresholds, not temperatures
                if not _is_temperature(sensor) or sensor.Name.startswith(("Warning", "Critical")):
                    continue
                name = f"{letters} {hardware.Name}".strip()
                label = letters or hardware.Name
                if sensor.Index != 0:
                    suffix = sensor.Name.removeprefix("Temperature ")
                    name, label = f"{name} {suffix}", f"{label} {suffix}"
                temp_id = f"{STORAGE_PREFIX}{key}:{sensor.Index}"
                result.append((Temp(temp_id, tr("Storage"), name, label), _temperature(sensor)))
            self._failing.discard(key)
        except Exception:
            self._log_once(key, f"Cannot read the disk temperature: {hardware.Name}")
            result = []
            self._found_at = -math.inf  # It may be there under a new object
        self._values[key] = {temp.id: value for temp, value in result}
        return result

    def _log_once(self, key: str, message: str) -> None:
        if key not in self._failing:
            self._failing.add(key)
            log.exception(message)


def _value(sensor) -> float | None:
    if sensor is None or sensor.Value is None:
        return None
    return float(sensor.Value)


def _is_temperature(sensor) -> bool:
    # On Intel CPUs, the distance to the limit has the same type, but falls as the CPU gets hotter
    return str(sensor.SensorType) == "Temperature" and "Distance to TjMax" not in sensor.Name


def _temperature(sensor) -> float | None:
    """Unconnected sensors report values such as 0 or 127, so treat impossible ones as None."""
    value = _value(sensor)
    return value if value is not None and 0 < value < 125 else None


def _storage_key(hardware) -> str:
    """An id that survives restarts and added or removed disks. Disk numbers can change."""
    device = hardware.__implementation__.Storage
    return str(device.SerialNumber or "").strip() or str(device.DevicePath)


def _key_of(temp_id: str) -> str:
    return temp_id.removeprefix(STORAGE_PREFIX).rsplit(":", 1)[0]


def _drive_letters(hardware) -> str:
    letters = set()
    for partition in hardware.__implementation__.Storage.Partitions or ():
        letter = str(partition.DriveLetter or "").strip("\0 :\\")
        if letter:
            letters.add(f"{letter}:")
    return " ".join(sorted(letters))
