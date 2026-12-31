"""What several test files need. The ids are those of DemoBackend."""

from PySide6.QtCore import QEventLoop, QTimer

from soyogi.curve import Curve, CurveSet
from soyogi.window import MainWindow

CHASSIS = "/demo/control/0"
CPU = "/demo/control/1"
EMPTY = "/demo/control/3"
PUMP = "/demo/control/6"
GPU = "/demo-gpu/control/1"
GPU2 = "/demo-gpu/control/2"
CPU_TEMP = "/demo-cpu/0"
GPU_TEMP = "/demo-gpu/0"
SSD = "storage:A:0"
POLL = 10  # Milliseconds

LINE = Curve(((40, 30), (60, 50), (80, 100)), ("t",))


def one(curve, *temps):
    return CurveSet((Curve(curve.points, temps or curve.temps),))


def wait_until(condition, timeout=5000):
    loop = QEventLoop()
    check, limit = QTimer(interval=5), QTimer(interval=timeout)
    check.timeout.connect(lambda: condition() and loop.quit())
    limit.timeout.connect(loop.quit)
    check.start()
    limit.start()
    loop.exec()
    # Garbage collection in another thread would crash Qt if they were still running
    check.stop()
    limit.stop()
    assert condition()


def apply(action, *args):
    """Call something that takes a callback, and wait for that. Returns the error, or ""."""
    done = []
    action(*args, done.append)
    wait_until(lambda: done)
    return done[0]


def set_temp(backend, temp_id, value):
    backend.TEMPS = [(t, value if t.id == temp_id else v) for t, v in backend.TEMPS]


def make_window(controller):
    return MainWindow(controller, can_autostart=False)


def row_of(window, *fan_ids):
    return next(r for r in window.fan_list.rows if r.fan_ids == list(fan_ids))


def header_of(window, group):
    return next(r for r in window.fan_list.rows if r.group == group)


def open_editor(controller, *fan_ids):
    window = make_window(controller)
    window.fan_list.click(row_of(window, *fan_ids))
    return window, window.editor
