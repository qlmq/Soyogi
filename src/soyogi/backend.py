"""What the app needs from the hardware. lhm.py has the real one, demo.py a simulated one."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol

STORAGE_PREFIX = "storage:"  # Start of the ids of disk temperatures


@dataclass(frozen=True)
class Fan:
    id: str
    name: str
    minimum: int
    maximum: int
    is_gpu: bool
    temp_id: str | None = None  # Temperature to follow at first: its own GPU's, or the CPU's


@dataclass
class Reading:
    percent: float | None
    rpm: float | None


@dataclass(frozen=True)
class Temp:
    """A temperature sensor."""

    id: str
    source: str  # Heading in the selection dialog
    name: str
    label: str  # Initial short name to show in the window


@dataclass
class Snapshot:
    fans: dict[str, Reading] = field(default_factory=dict)
    temps: dict[str, float | None] = field(default_factory=dict)  # The ones chosen with watch()


class Backend(Protocol):
    def open(self) -> list[Fan]: ...
    def default_temps(self) -> list[Temp]: ...
    def list_temps(self) -> list[tuple[Temp, float]]: ...
    def watch(self, temp_ids: list[str]) -> None: ...
    def read(self) -> Snapshot: ...
    def set_percent(self, fan_id: str, percent: int) -> None: ...
    def set_auto(self, fan_id: str) -> None: ...
    def close(self) -> None: ...


def is_storage(temp_id: str) -> bool:
    return temp_id.startswith(STORAGE_PREFIX)


def default_minimum(name: str, reported: float) -> int:
    """Give fans that must not stop a higher minimum than the hardware's own."""
    lowered = name.lower()
    floor = 0
    if "pump" in lowered:
        floor = 50
    elif "cpu" in lowered:
        floor = 30
    return max(floor, int(reported))
