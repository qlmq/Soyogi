"""Stands in for LibreHardwareMonitor 0.9.6, including its quirks that matter to the backend."""

import sys
import types


class Control:
    def __init__(self, write, index, low=0.0):
        self.MinSoftwareValue, self.MaxSoftwareValue = low, 100.0
        self.ControlMode, self.SoftwareValue = "Undefined", 0.0
        self._write, self._index = write, index

    def SetDefault(self):
        if self.ControlMode != "Default":
            self.ControlMode = "Default"
            self._write(self._index, None)

    def SetSoftware(self, value):
        if self.ControlMode != "Software":
            self.ControlMode = "Software"
            self._write(self._index, self.SoftwareValue)
        if self.SoftwareValue != value:
            self.SoftwareValue = value
            self._write(self._index, value)


class Sensor:
    def __init__(self, hardware, kind, index, name, value=0.0, control=None):
        self.Identifier = f"{hardware.Identifier}/{kind.lower()}/{index}"
        self.SensorType, self.Index, self.Name = kind, index, name
        self.Value, self.Control = value, control


class Hardware:
    def __init__(self, kind, name, identifier):
        self.HardwareType, self.Name, self.Identifier = kind, name, identifier
        self.SubHardware, self.Sensors = [], []
        self.updates = 0
        self.error = None

    def add(self, *args, **kwargs):
        self.Sensors.append(Sensor(self, *args, **kwargs))
        return self.Sensors[-1]

    def Update(self):
        self.updates += 1
        if self.error is not None:
            raise self.error

    def Close(self):
        pass


class FanHardware(Hardware):
    """Hardware with fans. `duty` has what each fan was told: a percentage, or None if automatic."""

    def __init__(self, kind, name, identifier, fans, low=0.0):
        super().__init__(kind, name, identifier)
        self.duty = dict.fromkeys(fans)
        for index, fan in fans.items():
            self.add("Control", index, fan, 40.0, Control(self._write, index, low))
            self.add("Fan", index, fan, 1000.0)

    def _write(self, index, value):
        self.duty[index] = value


class Board(FanHardware):
    def Close(self):
        self.duty = dict.fromkeys(self.duty)


class NvidiaGpu(FanHardware):
    def Close(self):
        # Passes the position in the list where the number of the fan is expected
        controls = [s.Control for s in self.Sensors if s.Control is not None]
        for position, control in enumerate(controls):
            if control.ControlMode != "Undefined" and position in self.duty:
                self.duty[position] = None


class Disk(Hardware):
    def __init__(self, serial, letter, value=40.0):
        super().__init__("Storage", f"Disk {serial}", f"/nvme/{serial}")
        self.add("Temperature", 0, "Composite Temperature", value)
        self.add("Temperature", 10, "Warning Temperature", 80.0)
        partition = types.SimpleNamespace(DriveLetter=letter)
        storage = types.SimpleNamespace(
            SerialNumber=serial, DevicePath=f"path-{serial}", Partitions=[partition]
        )
        self.__implementation__ = types.SimpleNamespace(Storage=storage)


class Computer:
    def __init__(self):
        self.IsMotherboardEnabled = self.IsCpuEnabled = self.IsGpuEnabled = False
        self.IsStorageEnabled = False
        self.chips, self.disks = [], []
        self.closed = False

    def Open(self):
        pass

    @property
    def Hardware(self):
        return [*self.chips, *(self.disks if self.IsStorageEnabled else [])]

    def Close(self):
        self.closed = True
        for each in self.chips:
            for hardware in (each, *each.SubHardware):
                hardware.Close()


def install(monkeypatch, *chips, disks=()):
    """Make the backend find this hardware. Returns the computer it will open."""
    computer = Computer()
    computer.chips, computer.disks = list(chips), list(disks)
    module = types.ModuleType("HardwareMonitor.Hardware")
    module.Computer = lambda: computer
    monkeypatch.setitem(sys.modules, "HardwareMonitor", types.ModuleType("HardwareMonitor"))
    monkeypatch.setitem(sys.modules, "HardwareMonitor.Hardware", module)
    return computer


def desktop():
    """A board, a CPU and a GPU whose fans are numbered from 1, like many NVIDIA ones."""
    board = Hardware("Motherboard", "Board", "/motherboard")
    chip = Board("SuperIO", "Chip", "/lpc/chip/0", {0: "Chassis Fan 1", 1: "CPU Fan"})
    chip.add("Temperature", 0, "System", 35.0)
    board.SubHardware.append(chip)
    cpu = Hardware("Cpu", "Some CPU", "/amdcpu/0")
    cpu.add("Temperature", 2, "Core (Tctl/Tdie)", 50.0)
    gpu = NvidiaGpu("GpuNvidia", "Some GPU", "/gpu-nvidia/0", {1: "GPU Fan 1", 2: "GPU Fan 2"}, 30)
    gpu.add("Temperature", 0, "GPU Core", 45.0)
    return board, cpu, gpu
