import json
from dataclasses import replace
from itertools import pairwise

import pytest
from helpers import LINE

from soyogi.curve import BLIND_POLLS, Curve, CurveSet, Follower, SetFollower, Shape


class Clock:
    """Feed a temperature every 2 seconds."""

    def __init__(self, follower):
        self.follower = follower
        self.now = 1000.0

    def __call__(self, *temps):
        self.now += 2
        return self.follower.update(dict(zip("ab", temps)), self.now)


STEP = Curve(((70, 30), (71, 50)), ("a",), hold=180)


def test_curve_interpolates_and_is_flat_outside():
    assert [LINE.at(t) for t in (0, 40, 50, 60, 70, 80, 120)] == [30, 30, 40, 50, 75, 100, 100]
    assert Curve.from_json(json.loads(json.dumps(LINE.to_json()))) == LINE


@pytest.mark.parametrize(
    "data",
    [
        {"points": [[50, 40], [50, 60]], "temps": []},
        {"points": [], "temps": []},
        {"points": [[50, 40]], "temps": [], "hold": -1},
        {"points": [[50, 40], [60, 50]], "temps": [], "shapes": ["round"]},
        {"points": [[50, 40], [60, 50]], "temps": [], "shapes": ["step", "step"]},
    ],
)
def test_impossible_curves_are_rejected(data):
    with pytest.raises(ValueError):
        Curve.from_json(data)


@pytest.mark.parametrize(
    ("shape", "speeds"),
    [  # At 45, 50, 55, 60 and 70 degrees
        (Shape.LINEAR, [35, 40, 45, 50, 75]),
        (Shape.STEP, [30, 30, 30, 50, 50]),
        (Shape.SLOW_ENDS, [33.125, 40, 46.875, 50, 75]),
        (Shape.FAST_START, [41.5625, 47.5, 49.6875, 50, 93.75]),
        (Shape.FAST_END, [30.3125, 32.5, 38.4375, 50, 56.25]),
    ],
)
def test_shapes_between_points(shape, speeds):
    curve = replace(LINE, shapes=(shape, shape))
    assert [curve.at(t) for t in (45, 50, 55, 60, 70)] == speeds
    assert Curve.from_json(json.loads(json.dumps(curve.to_json()))) == curve


def test_each_line_has_its_own_shape():
    curve = replace(LINE, shapes=(Shape.STEP, Shape.LINEAR))
    assert [curve.at(t) for t in (59.9, 60, 70)] == [30, 50, 75]


def test_curves_saved_before_there_were_shapes_are_linear():
    data = {"points": [[40, 30], [60, 50], [80, 100]], "temps": ["t"], "hold": 10}
    assert Curve.from_json(data) == LINE


@pytest.mark.parametrize("shape", Shape)
def test_speed_never_falls_with_heat_or_passes_the_points(shape):
    points = ((30, 20), (31, 60), (50, 60), (52, 61), (90, 100))
    curve = Curve(points, ("t",), shapes=(shape,) * 4)
    speeds = [curve.at(20 + i / 20) for i in range(1600)]
    assert all(b >= a - 1e-9 for a, b in pairwise(speeds))
    assert min(speeds) >= 20 and max(speeds) <= 100
    assert [curve.at(temp) for temp, _ in points] == [percent for _, percent in points]


def test_smooth_curve_has_no_bends_at_its_points():
    curve = replace(LINE, shapes=(Shape.SMOOTH, Shape.SMOOTH))
    for temp in (40, 60, 80):
        before = curve.at(temp) - curve.at(temp - 0.001)
        after = curve.at(temp + 0.001) - curve.at(temp)
        assert after == pytest.approx(before, abs=1e-5)


def test_follower_ignores_spikes_and_falls_slowly():
    step = Clock(Follower(replace(LINE, temps=("a",))))
    assert step(50) == 40
    assert step(80) == 40  # A momentary rise
    assert step(50) == 40
    assert [step(80), step(80)] == [40, 100]  # Raised if it lasts
    falling = [step(50) for _ in range(35)]
    assert falling[:5] == [100] * 5  # Held for the default 10 seconds
    assert falling[5:7] == [97, 94]
    assert falling[-1] == 40  # Ends exactly at the curve's value


def test_speed_is_held_for_the_chosen_time():
    step = Clock(Follower(STEP))
    step(60), step(75), step(75)
    assert [step(60) for _ in range(60)] == [50] * 60
    assert step.follower.holding == 60  # 120 seconds have passed
    step(75), step(75)  # Going over it again restarts the count
    assert step.follower.holding is None
    assert [step(60) for _ in range(90)] == [50] * 90
    assert step.follower.holding == 0
    assert [step(60) for _ in range(8)] == [47, 44, 41, 38, 35, 32, 30, 30]
    assert step.follower.holding is None


def test_hold_keeps_the_highest_speed_needed_recently():
    step = Clock(Follower(Curve(((40, 40), (100, 100)), ("a",), hold=20)))
    step(90), step(90)
    outputs = [step(70) for _ in range(5)] + [step(50) for _ in range(30)]
    assert outputs[:10] == [90] * 10
    assert outputs[10] == 87
    # After 90%, holds the 70% needed later for 20 seconds from when it was last needed
    assert outputs[14] == 75 and outputs[-1] == 50


def test_curves_hold_separately():
    other = Curve(((40, 30), (80, 90)), ("b",), hold=10)
    step = Clock(SetFollower(CurveSet((STEP, other))))
    step(75, 80), step(75, 80)
    assert [step(60, 40) for _ in range(40)][-1] == 50
    assert step.follower.holding == [100, None]


def test_follower_uses_highest_temp_and_fails_safe():
    curve = Curve(LINE.points, ("a", "b"))
    assert Clock(Follower(curve))(45, 60) == 50
    step = Clock(Follower(curve))
    assert step(45, None) is None  # Nothing is written yet
    step(45, 45)
    assert [step(45, None) for _ in range(BLIND_POLLS)] == [35] * (BLIND_POLLS - 1) + [100]
    assert step.follower.blind
    step(45, 45)
    assert not step.follower.blind
    empty = Clock(Follower(Curve(LINE.points, ())))
    assert [empty() for _ in range(BLIND_POLLS)][-1] == 100


def test_highest_curve_wins():
    low = Curve(((40, 20), (80, 60)), ("a",))
    high = Curve(((40, 30), (80, 90)), ("b",))
    curves = CurveSet((low, high))
    assert Clock(SetFollower(curves))(80, 40) == 60
    assert Clock(SetFollower(curves))(40, 60) == 60
    step = Clock(SetFollower(curves))
    assert step(80, None) is None
    for _ in range(BLIND_POLLS):  # Only the unreadable curve goes to its highest speed
        output = step(40, None)
    assert (output, step.follower.blind) == (90, True)
    assert CurveSet.from_json(json.loads(json.dumps(curves.to_json()))) == curves
    assert CurveSet.from_json(low.to_json()) == CurveSet((low,))  # The old single-curve format
