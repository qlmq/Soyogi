"""Startup of the resident app."""

from __future__ import annotations

import argparse
import logging
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

from PySide6.QtCore import QLibraryInfo, QTranslator
from PySide6.QtWidgets import QApplication, QMessageBox

from soyogi import APP_NAME, i18n, ipc, theme, winutil
from soyogi.config import Config, ConfigError, data_dir
from soyogi.controller import Controller
from soyogi.demo import DemoBackend
from soyogi.lhm import LhmBackend
from soyogi.server import Server
from soyogi.window import MainWindow

log = logging.getLogger(__name__)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="soyogi-gui")
    parser.add_argument("--tray", action="store_true", help="start in the tray without a window")
    parser.add_argument("--demo", action="store_true", help="use simulated fans, not the hardware")
    parser.add_argument("--replace", type=int, metavar="PID", help=argparse.SUPPRESS)
    parser.add_argument("--position", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)

    if args.replace and not winutil.wait_for_exit(args.replace):
        return 1  # Never control the same fans while the previous process is still running

    # If the app is already running, just show its window
    try:
        ipc.request({"cmd": "show"})
        return 0
    except ipc.NotRunning:
        pass
    except OSError:
        return 1

    if not args.demo and not winutil.is_admin():
        return 0 if winutil.relaunch_as_admin(["--tray"] if args.tray else []) else 1
    if not winutil.claim(ipc.PIPE_NAME):
        return 0  # Another one was started just before, and does not answer requests yet

    # Keep the simulated fans and their presets out of the real settings
    folder = data_dir() / "demo" if args.demo else data_dir()
    _start_log(folder / "app.log")

    winutil.set_app_id()
    app = QApplication([])
    app.setApplicationName(APP_NAME)
    app.setQuitOnLastWindowClosed(False)
    theme.apply(app)
    try:
        config = Config.load(folder / "config.json")
    except ConfigError as error:
        # Report broken settings instead of starting and overwriting them with empty ones
        log.error("Cannot read the settings file: %s", error)
        QMessageBox.critical(None, APP_NAME, f"Cannot read the settings file.\n{error}")
        return 1
    if problem := i18n.load(config.language):
        log.warning("Cannot use the language: %s", problem)
    translator = QTranslator(app)  # Buttons of standard dialogs etc.
    qt_translations = QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)
    if translator.load(f"qtbase_{config.language}", qt_translations):
        app.installTranslator(translator)

    controller = Controller(DemoBackend() if args.demo else LhmBackend(), config)
    window = MainWindow(controller, can_autostart=not args.demo)
    window.launch_args = ["--demo"] if args.demo else []
    if args.position:
        window.move(*map(int, args.position.split(",")))
    server = Server(controller, window.show_window)
    app.aboutToQuit.connect(controller.shutdown)
    controller.start()
    if not args.tray:
        window.show()
    code = app.exec()
    server.close()
    return code


def _start_log(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=[RotatingFileHandler(path, maxBytes=500_000, backupCount=1, encoding="utf-8")],
    )
    # There is no console to show errors on, and most of them do not end the app
    sys.excepthook = lambda *error: log.critical("Unexpected error", exc_info=error)


if __name__ == "__main__":
    raise SystemExit(main())
