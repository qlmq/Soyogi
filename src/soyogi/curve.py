"""Curves that turn temperatures into fan speeds. Free of Qt."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, replace
from itertools import pairwise

HOLD = 10  # Default time to hold the speed before lowering it (seconds)
FALL_STEP = 3  # How much to lower the speed at a time (%)
BLIND_POLLS = 5  # After this many failed readings in a row, use the curve's highest speed


@dataclass(frozen=True)
class Curve:
    points: tuple[tuple[int, int], ...]  # (temperature, speed %), coolest first
    temps: tuple[str, ...]  # Ids of the temperatures to follow; the highest one counts
    hold: int = HOLD  # Seconds from needing less speed until actually lowering it

    def at(self, temp: float) -> float:
        """Beyond the end points, the speed stays at theirs."""
        if temp <= self.points[0][0]:
            return self.points[0][1]
        for (x0, y0), (x1, y1) in pairwise(self.points):
            if temp < x1:
                return y0 + (y1 - y0) * (temp - x0) / (x1 - x0)
        return self.points[-1][1]

    @property
    def highest(self) -> int:
        return max(percent for _, percent in self.points)

    def clamped(self, low: int, high: int) -> Curve:
        return replace(self, points=tuple((t, min(high, max(low, p))) for t, p in self.points))

    def to_json(self) -> dict:
        return {
            "points": [list(point) for point in self.points],
            "temps": list(self.temps),
            "hold": self.hold,
        }

    @classmethod
    def from_json(cls, data: dict) -> Curve:
        points = tuple((int(temp), int(percent)) for temp, percent in data["points"])
        if not points or any(a[0] >= b[0] for a, b in pairwise(points)):
            raise ValueError(f"Invalid curve points: {data['points']}")
        hold = int(data.get("hold", HOLD))
        if hold < 0:
            raise ValueError(f"Invalid hold time: {hold}")
        return cls(points, tuple(data["temps"]), hold)


@dataclass(frozen=True)
class CurveSet:
    """The curves of one fan. The highest of the speeds they ask for is used."""

    curves: tuple[Curve, ...]

    @property
    def temps(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys(temp_id for curve in self.curves for temp_id in curve.temps))

    def clamped(self, low: int, high: int) -> CurveSet:
        return CurveSet(tuple(curve.clamped(low, high) for curve in self.curves))

    def to_json(self) -> dict:
        return {"curves": [curve.to_json() for curve in self.curves]}

    @classmethod
    def from_json(cls, data: dict) -> CurveSet:
        # Also read settings from when there was only one curve
        curves = tuple(Curve.from_json(each) for each in data.get("curves", [data]))
        if not curves:
            raise ValueError("No curves")
        return cls(curves)


class SetFollower:
    """Follows each curve and gives the highest speed."""

    def __init__(self, curves: CurveSet) -> None:
        self._followers = [Follower(curve) for curve in curves.curves]

    @property
    def blind(self) -> bool:
        return any(follower.blind for follower in self._followers)

    @property
    def holding(self) -> list[float | None]:
        """Seconds until each curve stops holding its speed; None if it is not holding."""
        return [follower.holding for follower in self._followers]

    def update(self, temps: dict[str, float | None], now: float) -> int | None:
        """Call at every reading. `now` is a time in seconds. None means it cannot decide yet."""
        outputs = [follower.update(temps, now) for follower in self._followers]
        return None if None in outputs else max(outputs)


class Follower:
    """Gives the speed along one curve without following small swings of the temperature."""

    def __init__(self, curve: Curve) -> None:
        self.curve = curve
        self.output: int | None = None
        self.blind = False  # Using the highest speed because a temperature cannot be read
        self.holding: float | None = None
        self._last: float | None = None  # Speed needed at the previous temperature
        # (when last needed, speed) of the speeds that may be held. Highest speed and oldest first
        self._peaks: deque[tuple[float, int]] = deque()
        self._missed = 0

    def update(self, temps: dict[str, float | None], now: float) -> int | None:
        self.holding = None
        values = [temps.get(temp_id) for temp_id in self.curve.temps]
        if not values or None in values:
            # If only some can be read, the others may be hotter, so count it as unreadable
            self._missed += 1
            if self._missed >= BLIND_POLLS:
                self.blind = True
                self._last = None
                self._peaks.clear()
                self.output = self.curve.highest
            return self.output
        self._missed = 0
        self.blind = False
        previous, self._last = self._last, self.curve.at(max(values))
        if self.output is None:
            self.output = round(self._last)
        if previous is None:
            return self.output
        # Ignore a rise in a single reading; raise the speed when it lasts for two
        needed = round(min(previous, self._last))
        while self._peaks and self._peaks[-1][1] <= needed:
            self._peaks.pop()
        self._peaks.append((now, needed))
        while now - self._peaks[0][0] > self.curve.hold:
            self._peaks.popleft()
        since, wanted = self._peaks[0]
        if wanted > needed:
            self.holding = self.curve.hold - (now - since)
        self.output = max(wanted, self.output - FALL_STEP)
        return self.output
