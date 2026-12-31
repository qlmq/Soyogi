"""The CLI as a separate process, talking to the server of this one."""

import json
import os
import subprocess
import sys
import threading
import time
import uuid
from multiprocessing.connection import Listener

import pytest
from helpers import CHASSIS, GPU, LINE, SSD, apply, one, wait_until

from soyogi import ipc
from soyogi.config import Config
from soyogi.controller import Controller
from soyogi.demo import DemoBackend
from soyogi.server import Server


@pytest.fixture
def pipe(monkeypatch):
    name = f"soyogi-test-{uuid.uuid4().hex}"
    monkeypatch.setattr(ipc, "PIPE_NAME", name)
    return name


@pytest.fixture
def start(pipe, tmp_path):
    """Starts a CLI command."""
    env = os.environ | {"SOYOGI_PIPE": pipe, "SOYOGI_DATA": str(tmp_path)}

    def start(*args, stdin=None):
        return subprocess.Popen(
            [sys.executable, "-m", "soyogi.cli", *args],
            env=env, stdin=stdin, stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding="utf-8",
        )  # fmt: skip

    return start


@pytest.fixture
def run(start):
    """Runs a CLI command, while the server goes on. Returns the exit code, output and errors."""

    def run(*args):
        process = start(*args)
        wait_until(lambda: process.poll() is not None, 15000)
        return process.returncode, *process.communicate()

    return run


@pytest.fixture
def served(make, pipe):
    controller, backend = make()
    apply(controller.set_targets, {CHASSIS: 80, GPU: 90})
    controller.save_preset("高負荷")
    apply(controller.set_targets, {CHASSIS: 20, GPU: 30})
    server = Server(controller, lambda: None)
    yield controller, backend
    server.close()


def test_preset_is_switched(served, run):
    _, backend = served
    assert run("apply", "高負荷") == (0, 'Applied "高負荷"\n', "")
    assert (backend.values[CHASSIS], backend.values[GPU]) == (80, 90)
    assert run("list") == (0, "* 高負荷\n", "")
    code, _, error = run("apply", "ない名前")
    assert code == 1 and "There is no preset" in error


def test_status(served, run):
    controller, _ = served
    apply(controller.set_targets, {CHASSIS: one(LINE, SSD)})
    controller.stuck = {GPU}
    code, out, _ = run("status")
    assert code == 0
    assert out.startswith("Preset: 高負荷 (changed)\n")
    assert "  GPU Fan 1: 30% (actual 30%, 1080 rpm)" in out
    code, out, _ = run("status", "--json")
    status = json.loads(out)
    assert (status["preset"], status["modified"]) == ("高負荷", True)
    assert status["fans"][0]["curve"] and status["fans"][0]["target"] is None


def test_run_applies_the_preset_while_the_command_runs(served, run, start):
    _, backend = served
    show = (
        "import subprocess, sys;"
        "subprocess.run([sys.executable, '-m', 'soyogi.cli', 'status', '--json']); sys.exit(7)"
    )
    code, out, error = run("run", "高負荷", "--", sys.executable, "-c", show)
    assert (code, error) == (7, "")
    assert json.loads(out)["fans"][0]["target"] == 80
    wait_until(lambda: backend.values[CHASSIS] == 20)

    # Restored even if killed midway
    process = start("run", "高負荷", sys.executable, "-c", "input()", stdin=subprocess.PIPE)
    wait_until(lambda: backend.values[CHASSIS] == 80, 15000)
    subprocess.run(["taskkill", "/f", "/t", "/pid", str(process.pid)], capture_output=True)
    wait_until(lambda: backend.values[CHASSIS] == 20)
    process.communicate()


def test_run_explains_why_it_cannot_run(served, run, tmp_path):
    _, backend = served
    assert run("run", "ない名前", "--", sys.executable, "-c", "print(1)")[:2] == (1, "")
    code, _, error = run("run", "高負荷", "--", "no-such-program")
    assert code == 1 and "Command not found: no-such-program" in error
    broken = tmp_path / "broken.exe"
    broken.write_text("not a program")
    code, _, error = run("run", "高負荷", "--", str(broken))
    assert code == 1 and "Could not run" in error
    wait_until(lambda: backend.values[CHASSIS] == 20)


def test_app_that_is_not_running(make, run):
    controller, _ = make()
    controller.save_preset("Quiet")
    assert run("list") == (0, "* Quiet\n", "")  # Read from the settings file
    code, _, error = run("status")
    assert code == 3 and "not running" in error
    controller.set_language("ja")  # The CLI uses the language chosen in the app
    assert "起動していません" in run("status")[2]
    controller.config.path.write_text("{oops")
    code, _, error = run("list")
    assert code == 1 and "Cannot read the settings file" in error


def test_app_that_found_no_hardware_says_so_at_once(app, pipe, tmp_path, run):
    backend = DemoBackend()
    backend.open = lambda: 1 / 0
    controller = Controller(backend, Config(tmp_path / "config.json"))
    server = Server(controller, lambda: None)
    controller.start()
    begin = time.monotonic()
    code, _, error = run("apply", "x")
    assert code == 1 and "Could not look for fans" in error
    assert time.monotonic() - begin < 10
    controller.shutdown()
    server.close()


def ask(message, results):
    """Send a request from another thread, as the server runs in this one."""

    def send():
        try:
            results.append(ipc.request(message))
        except Exception as error:
            results.append(error)

    thread = threading.Thread(target=send)
    thread.start()
    return thread


def test_many_requests_at_once_are_all_answered(served):
    results = []
    threads = [ask({"cmd": "status"}, results) for _ in range(20)]
    wait_until(lambda: len(results) == len(threads), 15000)
    assert [r for r in results if not (isinstance(r, dict) and r["ok"])] == []


def test_busy_pipe_is_tried_again(pipe, monkeypatch):
    address = rf"\\.\pipe\{pipe}"
    listener = Listener(address)  # Has room for one connection until it is accepted
    first = open(address, "r+b", buffering=0)

    def leave(_seconds):
        first.close()
        listener.close()

    monkeypatch.setattr(ipc.time, "sleep", leave)
    with pytest.raises(ipc.NotRunning):  # The answer of the next try
        ipc.request({"cmd": "status"})


def test_bad_requests_are_refused(served):
    results = []
    for message in ({"cmd": "dance"}, ["status"], {}):
        ask(message, results)
    wait_until(lambda: len(results) == 3)
    assert not any(result["ok"] for result in results)


@pytest.mark.parametrize(("command", "speed"), [("apply", 80), ("hold", 20)])
def test_client_that_leaves_early_does_no_harm(served, capsys, command, speed):
    controller, backend = served

    def leave():
        with open(rf"\\.\pipe\{ipc.PIPE_NAME}", "r+b", buffering=0) as pipe:
            pipe.write(json.dumps({"cmd": command, "preset": "高負荷"}).encode() + b"\n")

    for _ in range(20):
        apply(controller.set_targets, {CHASSIS: 20})
        backend.writes.clear()
        threading.Thread(target=leave).start()
        wait_until(lambda: (CHASSIS, 80) in backend.writes and backend.values[CHASSIS] == speed)
    wait_until(lambda: not controller._callbacks)
    assert "Error" not in capsys.readouterr().err  # Where errors in slots go


def test_client_reports_when_app_is_not_running(pipe):
    with pytest.raises(ipc.NotRunning):
        ipc.request({"cmd": "status"})
