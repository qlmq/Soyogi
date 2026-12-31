"""The whole app as a separate process, with simulated fans."""

import os
import subprocess
import sys
import time
import uuid

import pytest
from helpers import wait_until

from soyogi import ipc, winutil


@pytest.fixture
def start(monkeypatch, tmp_path):
    """Starts the app after running some code in its process."""
    name = f"soyogi-test-{uuid.uuid4().hex}"
    monkeypatch.setattr(ipc, "PIPE_NAME", name)
    env = os.environ | {"SOYOGI_PIPE": name, "SOYOGI_DATA": str(tmp_path)}
    started = []

    def start(*args, before="pass"):
        code = f"import sys; from soyogi import app; {before}; sys.exit(app.main(sys.argv[1:]))"
        process = subprocess.Popen(
            [sys.executable, "-c", code, "--demo", *args],
            env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding="utf-8",
        )  # fmt: skip
        started.append(process)
        return process

    yield start
    for process in started:
        process.kill()
        process.communicate()


def answers():
    try:
        return ipc.request({"cmd": "status"})["ok"]
    except ipc.NotRunning:
        return False


def test_starting_again_shows_the_window_of_the_first(app, start, tmp_path):
    note = "app.MainWindow.show_window = lambda self: print('shown', flush=True)"
    first = start("--tray", before=note)
    wait_until(answers, 15000)
    assert start().wait(15) == 0
    assert first.stdout.readline() == "shown\n"
    assert first.poll() is None
    log = (tmp_path / "demo" / "app.log").read_text(encoding="utf-8")
    assert "Found fans: " in log and "ERROR" not in log


def test_app_started_twice_at_once_runs_only_once(start):
    processes = [start("--tray") for _ in range(3)]
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline and sum(p.poll() is None for p in processes) > 1:
        time.sleep(0.05)
    assert sorted(p.poll() for p in processes if p.poll() is not None) == [0, 0]
    assert sum(p.poll() is None for p in processes) == 1


def test_name_can_be_claimed_once():
    name = uuid.uuid4().hex
    assert winutil.claim(name)
    assert not winutil.claim(name)


def test_broken_settings_are_reported_and_kept(start, tmp_path):
    path = tmp_path / "demo" / "config.json"
    path.parent.mkdir()
    path.write_text("{oops")
    process = start(before="app.QMessageBox.critical = lambda *args: print(args[2])")
    out, _ = process.communicate(timeout=15)
    assert process.returncode == 1 and "config.json" in out
    assert path.read_text() == "{oops"
    assert "config.json" in (tmp_path / "demo" / "app.log").read_text(encoding="utf-8")


def test_errors_in_the_window_are_logged(start, tmp_path):
    fail = "app.MainWindow.show = lambda self: self.controller.ready.connect(lambda: 1 / 0)"
    process = start(before=fail)
    path = tmp_path / "demo" / "app.log"
    wait_until(lambda: path.exists() and "ZeroDivisionError" in path.read_text("utf-8"), 15000)
    assert process.poll() is None  # And the app goes on
