"""Settings and presets, and the file that keeps them. Free of Qt, to keep the CLI light."""

from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass, field
from pathlib import Path

from soyogi.curve import CurveSet

# Value in a preset: 0-100 fixed, CurveSet follows temperatures, None leaves it to BIOS / driver
Value = int | CurveSet | None

DEFAULT_LANGUAGE = "en"
SAVE_ATTEMPTS = 5


class ConfigError(Exception):
    """The settings file cannot be used."""


def data_dir() -> Path:
    """Where settings and logs go. Nothing is written outside the project folder."""
    override = os.environ.get("SOYOGI_DATA")  # For tests
    if override:
        return Path(override)
    return Path(__file__).resolve().parents[2] / "data"


@dataclass
class FanSettings:
    name: str
    hidden: bool = False  # Only leaves the fan out of the list; its settings stay in effect
    minimum: int = 0
    group: str | None = None  # Fans with the same group name are set together

    def __post_init__(self) -> None:
        self.minimum = int(self.minimum)  # This one is meant to be edited by hand
        if not 0 <= self.minimum <= 100:
            raise ValueError(f"The minimum of {self.name} is not from 0 to 100: {self.minimum}")


@dataclass
class TempSettings:
    id: str
    label: str


@dataclass
class Config:
    path: Path
    fans: dict[str, FanSettings] = field(default_factory=dict)  # In display order
    presets: dict[str, dict[str, Value]] = field(default_factory=dict)
    active: str | None = None
    temps: list[TempSettings] | None = None  # Temperatures to show; None if never chosen
    expanded: list[str] = field(default_factory=list)  # Groups that are open in the window
    last: dict[str, Value] = field(default_factory=dict)  # Settings to restore at the next start
    temp_labels: dict[str, str] = field(default_factory=dict)  # Kept for hidden temperatures too
    editor_open: bool = True  # Whether the edit pane on the right is open
    language: str = DEFAULT_LANGUAGE

    # --- File ---

    @classmethod
    def load(cls, path: Path | None = None) -> Config:
        """Raises ConfigError if there is a file but it cannot be used."""
        config = cls(path or data_dir() / "config.json")
        if config.path.exists():
            try:
                config._fill(json.loads(config.path.read_text(encoding="utf-8-sig")))
            except (OSError, ValueError, TypeError, KeyError, AttributeError) as error:
                raise ConfigError(f"{config.path}\n{type(error).__name__}: {error}") from error
        return config

    def _fill(self, data: dict) -> None:
        self.fans = {k: FanSettings(**v) for k, v in data.get("fans", {}).items()}
        self.presets = {k: _values_from_json(v) for k, v in data.get("presets", {}).items()}
        self.active = data.get("active")
        self.last = _values_from_json(data.get("last", {}))
        if data.get("temps") is not None:
            self.temps = [TempSettings(**t) for t in data["temps"]]
        self.expanded = data.get("expanded", [])
        self.temp_labels = data.get("temp_labels", {})
        self.editor_open = data.get("editor_open", True)
        self.language = data.get("language", DEFAULT_LANGUAGE)
        if self.active not in self.presets:
            self.active = None

    def save(self) -> None:
        """Raises OSError if the file cannot be written."""
        data = {
            "fans": {k: vars(v) for k, v in self.fans.items()},
            "presets": {k: _values_to_json(v) for k, v in self.presets.items()},
            "active": self.active,
            "last": _values_to_json(self.last),
            "expanded": self.expanded,
            "temps": None if self.temps is None else [vars(t) for t in self.temps],
            "temp_labels": self.temp_labels,
            "editor_open": self.editor_open,
            "language": self.language,
        }
        self.path.parent.mkdir(parents=True, exist_ok=True)
        # Write to another file and swap it in, so that a crash midway cannot break the settings
        tmp = self.path.with_suffix(".tmp")
        with open(tmp, "w", encoding="utf-8") as file:
            json.dump(data, file, ensure_ascii=False, indent=2)
            file.flush()
            os.fsync(file.fileno())
        for attempt in range(1, SAVE_ATTEMPTS + 1):
            try:
                os.replace(tmp, self.path)
                return
            except PermissionError:
                # Other programs, such as virus scanners, open the file for a moment
                if attempt == SAVE_ATTEMPTS:
                    raise
                time.sleep(0.02)

    # --- Order and groups of the fans ---

    def order(self) -> list[str]:
        """Display order. Fans of a group are gathered at the position of its first fan."""
        blocks: dict[tuple[str, str], list[str]] = {}
        for fan_id, settings in self.fans.items():
            key = ("fan", fan_id) if settings.group is None else ("group", settings.group)
            blocks.setdefault(key, []).append(fan_id)
        return [fan_id for block in blocks.values() for fan_id in block]

    def groups(self) -> list[str]:
        return list(dict.fromkeys(s.group for s in self.fans.values() if s.group is not None))

    def group_ids(self, group: str) -> list[str]:
        """All fans of the group, including hidden and unconnected ones."""
        return [fan_id for fan_id in self.order() if self.fans[fan_id].group == group]

    def move_fans(self, fan_ids: list[str], anchor: str | None, after: bool = False) -> None:
        """Place the fans before or after the anchor, or at the bottom if it is None."""
        if anchor in fan_ids:
            return
        order = self.order()
        moving = [fan_id for fan_id in order if fan_id in fan_ids]
        rest = [fan_id for fan_id in order if fan_id not in fan_ids]
        index = len(rest) if anchor is None else rest.index(anchor) + after
        rest[index:index] = moving
        self.fans = {fan_id: self.fans[fan_id] for fan_id in rest}

    def set_group(self, fan_ids: list[str], group: str | None) -> None:
        """Put fans in a group, or take them out if it is None. A group left empty disappears."""
        for fan_id in fan_ids:
            self.fans[fan_id].group = group
        groups = self.groups()
        self.expanded = [g for g in self.expanded if g in groups]

    def rename_group(self, old: str, new: str) -> None:
        expanded = [new if g == old else g for g in self.expanded]
        self.set_group(self.group_ids(old), new)
        self.expanded = expanded


def _values_from_json(values: dict) -> dict[str, Value]:
    return {k: _value_from_json(v) for k, v in values.items()}


def _value_from_json(value: dict | float | None) -> Value:
    if isinstance(value, dict):
        return CurveSet.from_json(value)
    return None if value is None else int(value)


def _values_to_json(values: dict[str, Value]) -> dict:
    return {k: v.to_json() if isinstance(v, CurveSet) else v for k, v in values.items()}
