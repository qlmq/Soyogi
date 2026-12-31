"""The soyogi command. Opens the window without arguments; subcommands switch presets."""

from __future__ import annotations

import argparse
import json
import shutil
import signal
import subprocess
import sys
import time
from typing import IO

from soyogi import i18n, ipc, winutil
from soyogi.config import Config, ConfigError
from soyogi.i18n import tr
from soyogi.texts import number

START_TIMEOUT = 30.0


def main(argv: list[str] | None = None) -> int:
    i18n.load(i18n.saved_language())
    parser = argparse.ArgumentParser(
        prog="soyogi",
        description=tr("Switch presets of fan speeds. Without arguments, opens the window."),
    )
    commands = parser.add_subparsers(dest="command")
    apply = commands.add_parser("apply", help=tr("Apply a preset"))
    apply.add_argument("preset", help=tr("Name of the preset"))
    commands.add_parser("list", help=tr("List the presets"))
    status = commands.add_parser("status", help=tr("Show the current speeds and temperatures"))
    status.add_argument("--json", action="store_true", help=tr("Print as JSON"))
    run = commands.add_parser(
        "run",
        help=tr("Apply a preset only while a command runs"),
        usage=tr("soyogi run PRESET -- COMMAND ..."),
    )
    run.add_argument("preset", help=tr("Name of the preset"))
    run.add_argument("program", nargs=argparse.REMAINDER, help=tr("Command to run"))
    args = parser.parse_args(argv)

    if args.command is None:
        winutil.launch_app()
        return 0
    try:
        if args.command == "list":
            return list_presets()
        if args.command == "apply":
            return apply_preset(args.preset)
        if args.command == "run":
            program = args.program[1:] if args.program[:1] == ["--"] else args.program
            if not program:
                run.error(tr("Give a command to run"))
            return run_with_preset(args.preset, program)
        return show_status(args.json)
    except ipc.NotRunning:
        print(tr("Soyogi is not running. Start it first."), file=sys.stderr)
        return 3
    except OSError as error:
        print(tr("Cannot communicate with Soyogi: {error}").format(error=error), file=sys.stderr)
        return 1
    except ConfigError as error:
        print(tr("Cannot read the settings file: {error}").format(error=error), file=sys.stderr)
        return 1


def list_presets() -> int:
    try:
        response = ipc.request({"cmd": "list"})
        presets, active = response["presets"], response["active"]
    except ipc.NotRunning:
        config = Config.load()
        presets, active = list(config.presets), config.active
    for name in presets:
        print(f"{'*' if name == active else ' '} {name}")
    return 0


def apply_preset(name: str) -> int:
    pipe = _switch("apply", name)
    if pipe is None:
        return 1
    pipe.close()
    print(tr("Applied \"{name}\"").format(name=name))
    return 0


def run_with_preset(name: str, program: list[str]) -> int:
    path = shutil.which(program[0])
    if path is None:
        message = tr("Command not found: {name}").format(name=program[0])
        print(message, file=sys.stderr)
        return 1
    pipe = _switch("hold", name)
    if pipe is None:
        return 1
    with pipe:  # Closing it makes the app restore the previous speeds
        # Leave Ctrl+C to the running command and wait for it to exit
        signal.signal(signal.SIGINT, signal.SIG_IGN)
        try:
            return subprocess.run([path, *program[1:]]).returncode
        except OSError as error:
            message = tr("Could not run {name}: {error}").format(name=program[0], error=error)
            print(message, file=sys.stderr)
            return 1


def _switch(command: str, name: str) -> IO[bytes] | None:
    """Switch presets and return the pipe, still open. On failure, print why and return None."""
    message = {"cmd": command, "preset": name}
    pipe = None
    try:
        response, pipe = ipc.open_request(message)
    except ipc.NotRunning:
        # With autostart registered, the app can be started without a UAC prompt
        if not winutil.run_task():
            raise
        response = {"ok": False, "starting": True, "error": ""}

    deadline = time.monotonic() + START_TIMEOUT
    while response.get("starting") and time.monotonic() < deadline:
        if pipe is not None:
            pipe.close()
        time.sleep(0.5)
        try:
            response, pipe = ipc.open_request(message)
        except ipc.NotRunning:
            continue
    if not response["ok"]:
        print(response["error"] or tr("Soyogi does not seem to have started"), file=sys.stderr)
        if pipe is not None:
            pipe.close()
        return None
    return pipe


def show_status(as_json: bool) -> int:
    response = ipc.request({"cmd": "status"})
    if not response.pop("ok"):
        print(response["error"], file=sys.stderr)
        return 1
    if as_json:
        print(json.dumps(response, ensure_ascii=False, indent=2))
        return 0
    preset = response["preset"] or tr("(none)")
    if response["modified"]:
        preset = tr("{preset} (changed)").format(preset=preset)
    print(tr("Preset: {preset}").format(preset=preset))
    if response["temps"]:
        print(" / ".join(f"{t['name']} {number(t['value'])}℃" for t in response["temps"]))
    for fan in response["fans"]:
        if fan["curve"] is not None:
            target = tr("curve ({temps})").format(temps=" / ".join(fan["curve"]))
        elif fan["target"] is None:
            target = tr("BIOS / driver control")
        else:
            target = f"{fan['target']}%"
        actual = tr("actual {percent}%, {rpm} rpm").format(
            percent=number(fan["percent"]), rpm=number(fan["rpm"])
        )
        line = f"  {fan['name']}: {target} ({actual})"
        line += tr("  [not following its setting]") if fan["stuck"] else ""
        print(line + (tr("  [cannot read a temperature]") if fan["blind"] else ""))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
