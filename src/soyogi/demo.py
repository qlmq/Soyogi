"""Simulated fans, for trying the window and the CLI without touching the hardware."""

from __future__ import annotations

from soyogi.backend import Fan, Reading, Snapshot, Temp, default_minimum


class DemoBackend:
    FANS = [
        ("/demo/control/0", "Chassis Fan 1", False, 1500),
        ("/demo/control/1", "CPU Fan", False, 2000),
        ("/demo/control/2", "Chassis Fan 2", False, 1500),
        ("/demo/control/3", "Chassis Fan 3", False, 0),
        ("/demo/control/6", "AIO Pump", False, 2800),
        ("/demo-gpu/control/1", "GPU Fan 1", True, 3600),
        ("/demo-gpu/control/2", "GPU Fan 2", True, 3600),
    ]

    TEMPS = [
        (Temp("/demo-cpu/0", "Demo CPU", "Core (Tctl/Tdie)", "CPU"), 52.0),
        (Temp("/demo-gpu/0", "Demo GPU", "GPU Core", "GPU"), 61.0),
        (Temp("/demo-gpu/2", "Demo GPU", "GPU Hot Spot", "GPU Hot Spot"), 74.0),
        (Temp("/demo-board/2", "Demo board", "Motherboard", "Motherboard"), 38.0),
        (Temp("storage:A:0", "Demo disks", "C: Demo SSD", "C:"), 45.0),
        (Temp("storage:A:1", "Demo disks", "C: Demo SSD #1", "C: #1"), 47.0),
        (Temp("storage:B:0", "Demo disks", "D: Demo HDD", "D:"), 36.0),
        (Temp("storage:C:0", "Demo disks", "E: Demo HDD", "E:"), 37.0),
        (Temp("storage:D:0", "Demo disks", "F: Demo HDD", "F:"), 39.0),
    ]

    def __init__(self) -> None:
        self.watched: list[str] = []
        self.values: dict[str, int | None] = {key: None for key, *_ in self.FANS}
        self.writes: list[tuple[str, int | None]] = []
        self.ignore_writes = False
        self.closed = False

    def open(self) -> list[Fan]:
        return [
            Fan(
                id=key,
                name=name,
                minimum=default_minimum(name, 30 if gpu else 0),
                maximum=100,
                is_gpu=gpu,
                temp_id="/demo-gpu/0" if gpu else "/demo-cpu/0",
            )
            for key, name, gpu, _ in self.FANS
        ]

    def read(self) -> Snapshot:
        fans = {}
        for key, _, _, max_rpm in self.FANS:
            value = self.values[key]
            percent = 45 if value is None else value
            fans[key] = Reading(float(percent), max_rpm * percent / 100)
        temps = {temp.id: value for temp, value in self.TEMPS}
        return Snapshot(fans, {temp_id: temps.get(temp_id) for temp_id in self.watched})

    def default_temps(self) -> list[Temp]:
        return [temp for temp, _ in self.TEMPS[:2]]

    def list_temps(self) -> list[tuple[Temp, float]]:
        return list(self.TEMPS)

    def watch(self, temp_ids: list[str]) -> None:
        self.watched = list(temp_ids)

    def set_percent(self, fan_id: str, percent: int) -> None:
        self.writes.append((fan_id, percent))
        if not self.ignore_writes:
            self.values[fan_id] = percent

    def set_auto(self, fan_id: str) -> None:
        self.writes.append((fan_id, None))
        self.values[fan_id] = None

    def close(self) -> None:
        self.closed = True
