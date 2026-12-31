from soyogi.history import LIMIT, History


class Fan:
    """One setting, changed through a history like the controller does."""

    def __init__(self, value):
        self.value = value
        self.history = History()

    def drag(self, *values):
        self.history.begin()
        for value in values:
            self.history.record({"fan": self.value}, {"fan": value})
            self.value = value

    def undo(self):
        self.value = self.history.undo()["fan"]
        return self.value

    def redo(self):
        self.value = self.history.redo()["fan"]
        return self.value


def test_a_drag_is_one_step():
    fan = Fan(30)
    fan.drag(40, 50, 60)
    fan.drag(70)
    assert [fan.undo(), fan.undo()] == [60, 30]
    assert not fan.history.can_undo
    assert [fan.redo(), fan.redo()] == [60, 70]


def test_returning_to_the_start_leaves_no_step():
    fan = Fan(30)
    fan.drag(40, 30)
    assert not fan.history.can_undo


def test_passing_the_start_during_a_drag_does_not_touch_the_step_before():
    fan = Fan(30)
    fan.drag(40)
    fan.drag(50, 40, 60)
    assert [fan.undo(), fan.undo()] == [40, 30]


def test_a_change_after_undo_clears_redo():
    fan = Fan(30)
    fan.drag(40)
    fan.undo()
    fan.drag(50)
    assert not fan.history.can_redo
    assert fan.undo() == 30


def test_oldest_steps_are_dropped():
    fan = Fan(0)
    for value in range(1, LIMIT + 11):
        fan.drag(value)
    while fan.history.can_undo:
        fan.undo()
    assert fan.value == 10
