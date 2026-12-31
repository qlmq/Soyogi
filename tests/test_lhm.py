import fake_lhm
import pytest

from soyogi import lhm
from soyogi.lhm import DISK_INTERVAL, LhmBackend

GPU1, GPU2 = "/gpu-nvidia/0/control/1", "/gpu-nvidia/0/control/2"
CHASSIS, CPU = "/lpc/chip/0/control/0", "/lpc/chip/0/control/1"
CPU_TEMP, GPU_TEMP = "/amdcpu/0/temperature/2", "/gpu-nvidia/0/temperature/0"


@pytest.fixture
def clock(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(lhm.time, "monotonic", lambda: now[0])
    return now


def test_fans_and_temperatures_are_found(monkeypatch):
    board, cpu, gpu = fake_lhm.desktop()
    fake_lhm.install(monkeypatch, board, cpu, gpu)
    backend = LhmBackend()
    fans = {fan.id: fan for fan in backend.open()}
    assert [(f.name, f.minimum, f.is_gpu, f.temp_id) for f in fans.values()] == [
        ("Chassis Fan 1", 0, False, CPU_TEMP),
        ("CPU Fan", 30, False, CPU_TEMP),
        ("GPU Fan 1", 30, True, GPU_TEMP),
        ("GPU Fan 2", 30, True, GPU_TEMP),
    ]
    shown = [(t.id, t.label) for t in backend.default_temps()]
    assert shown == [(CPU_TEMP, "CPU"), (GPU_TEMP, "GPU")]
    assert [(t.source, t.label, value) for t, value in backend.list_temps()] == [
        ("Motherboard (Chip)", "System", 35.0),
        ("Some CPU", "CPU", 50.0),
        ("Some GPU", "GPU", 45.0),
    ]


def test_readings_come_from_updated_hardware(monkeypatch):
    board, cpu, gpu = fake_lhm.desktop()
    fake_lhm.install(monkeypatch, board, cpu, gpu)
    backend = LhmBackend()
    backend.open()
    before = cpu.updates
    assert backend.read().temps == {}
    assert cpu.updates == before  # Nothing of it is needed
    backend.watch([CPU_TEMP, "storage:gone:0"])
    snapshot = backend.read()
    assert snapshot.temps == {CPU_TEMP: 50.0, "storage:gone:0": None}
    assert (snapshot.fans[GPU2].percent, snapshot.fans[GPU2].rpm) == (40.0, 1000.0)
    assert cpu.updates == before + 1
    cpu.Sensors[0].Value = 127.0  # What a sensor without a connection says
    assert backend.read().temps[CPU_TEMP] is None


def test_every_fan_returns_to_automatic_on_exit(monkeypatch):
    board, cpu, gpu = fake_lhm.desktop()
    computer = fake_lhm.install(monkeypatch, board, cpu, gpu)
    backend = LhmBackend()
    backend.open()
    for fan_id in (CHASSIS, CPU, GPU1, GPU2):
        backend.set_percent(fan_id, 60)
    assert gpu.duty == {1: 60, 2: 60}
    backend.close()
    assert board.SubHardware[0].duty == {0: None, 1: None}
    assert gpu.duty == {1: None, 2: None}
    assert computer.closed


def test_same_speed_is_written_again(monkeypatch):
    board, cpu, gpu = fake_lhm.desktop()
    fake_lhm.install(monkeypatch, board, cpu, gpu)
    backend = LhmBackend()
    backend.open()
    chip = board.SubHardware[0]
    backend.set_percent(CHASSIS, 60)
    chip.duty[0] = 100  # Changed by other software
    backend.set_percent(CHASSIS, 60)
    assert chip.duty[0] == 60


def test_gpu_fans_follow_their_own_gpu(monkeypatch):
    board, cpu, first = fake_lhm.desktop()
    onboard = fake_lhm.Hardware("GpuAmd", "Onboard graphics", "/gpu-amd/0")
    onboard.add("Temperature", 0, "GPU Core", 40.0)
    second = fake_lhm.NvidiaGpu("GpuNvidia", "Other GPU", "/gpu-nvidia/1", {1: "GPU Fan 1"}, 30)
    second.add("Temperature", 0, "GPU Core", 55.0)
    fake_lhm.install(monkeypatch, board, cpu, onboard, first, second)
    backend = LhmBackend()
    fans = {fan.id: fan.temp_id for fan in backend.open()}
    assert fans[GPU2] == GPU_TEMP
    assert fans["/gpu-nvidia/1/control/1"] == "/gpu-nvidia/1/temperature/0"
    # The one without fans of its own is not shown at first
    labels = [(t.source, t.label) for t in backend.default_temps()]
    assert labels == [("Some CPU", "CPU"), ("Some GPU", "GPU"), ("Other GPU", "GPU 2")]


def test_distance_to_the_limit_is_not_a_temperature(monkeypatch):
    cpu = fake_lhm.Hardware("Cpu", "Intel CPU", "/intelcpu/0")
    cpu.add("Temperature", 0, "CPU Core #1 Distance to TjMax", 60.0)
    cpu.add("Temperature", 1, "Core Max", 40.0)
    fake_lhm.install(monkeypatch, cpu)
    backend = LhmBackend()
    backend.open()
    assert [t.name for t in backend.default_temps()] == ["Core Max"]
    assert [t.name for t, _ in backend.list_temps()] == ["Core Max"]


# --- Disks ---


def with_disks(monkeypatch, *disks):
    computer = fake_lhm.install(monkeypatch, *fake_lhm.desktop(), disks=disks)
    backend = LhmBackend()
    backend.open()
    return backend, computer


def test_disks_are_looked_for_only_when_needed(monkeypatch):
    backend, computer = with_disks(monkeypatch, fake_lhm.Disk("A", "C"))
    backend.read()
    assert not computer.IsStorageEnabled
    listed = [(t.id, t.name, t.label, value) for t, value in backend.list_temps()][-1]
    assert listed == ("storage:A:0", "C: Disk A", "C:", 40.0)


def test_disks_are_read_right_after_the_pc_has_booted(monkeypatch, clock):
    clock[0] = 12.0  # Seconds since the boot
    backend, _ = with_disks(monkeypatch, fake_lhm.Disk("A", "C"))
    backend.watch(["storage:A:0"])
    assert backend.read().temps == {"storage:A:0": 40.0}


def test_disks_are_read_in_turn(monkeypatch, clock):
    disks = [fake_lhm.Disk(name, name) for name in "ABC"]
    backend, _ = with_disks(monkeypatch, *disks)
    backend.watch(["storage:A:0", "storage:C:0"])
    updates = lambda: [disk.updates for disk in disks]
    backend.read()
    assert updates() == [1, 0, 1]  # All the chosen ones at first
    clock[0] += DISK_INTERVAL - 1
    backend.read()
    assert updates() == [1, 0, 1]
    clock[0] += 1
    backend.read()
    assert sum(updates()) == 3  # Then one at a time
    backend.read()
    assert updates() == [2, 0, 2]
    backend.read()
    assert updates() == [2, 0, 2]


def test_replaced_disks_are_read_at_once(monkeypatch, clock):
    old = [fake_lhm.Disk(name, name) for name in "AB"]
    backend, computer = with_disks(monkeypatch, *old)
    backend.watch(["storage:A:0", "storage:B:0"])
    backend.read()
    clock[0] += DISK_INTERVAL
    backend.read()  # Looks for disks, and reads the first one again
    # Another disk is plugged in, so the library makes new objects for all of them
    computer.disks = [fake_lhm.Disk(name, name, 47.0) for name in "AB"]
    for disk in old:
        disk.error = OSError("gone")
    clock[0] += 2
    assert backend.read().temps == {"storage:A:0": 40.0, "storage:B:0": None}
    clock[0] += 2
    assert backend.read().temps == {"storage:A:0": 47.0, "storage:B:0": 47.0}


@pytest.mark.parametrize("is_told", [True, False])
def test_reconnected_disk_is_read_again(monkeypatch, clock, caplog, is_told):
    old = fake_lhm.Disk("A", "C")
    backend, computer = with_disks(monkeypatch, old)
    backend.watch(["storage:A:0"])
    assert backend.read().temps == {"storage:A:0": 40.0}

    def wait(seconds):
        for _ in range(seconds // 2):
            clock[0] += 2
            temps = backend.read().temps
        return temps["storage:A:0"]

    if is_told:  # The library notices first
        computer.disks = []
    else:
        old.error = OSError("gone")
    assert wait(120) is None
    assert len(caplog.records) == (0 if is_told else 1)  # Not at every reading
    # The library makes a new object for the same disk
    computer.disks = [fake_lhm.Disk("A", "E", 47.0)]
    assert wait(32) == 47.0
