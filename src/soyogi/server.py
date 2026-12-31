"""The resident app's side of the communication with the CLI. ipc.py has the other side."""

from __future__ import annotations

import json
from collections.abc import Callable

from PySide6.QtCore import QObject
from PySide6.QtNetwork import QLocalServer, QLocalSocket

from soyogi import ipc
from soyogi.controller import Controller
from soyogi.curve import CurveSet
from soyogi.i18n import tr

Reply = Callable[[dict], None]


class Server(QObject):
    """Listens as long as this object exists."""

    def __init__(self, controller: Controller, show_window: Callable[[], None]) -> None:
        super().__init__()
        self._controller = controller
        self._show_window = show_window
        self._holds: dict[QLocalSocket, list[int]] = {}  # The open connections and their holds
        self._server = QLocalServer(self)
        # Let the CLI connect to the elevated app from the same user without elevation
        self._server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
        self._server.newConnection.connect(self._on_connection)
        if not self._server.listen(ipc.PIPE_NAME):
            raise RuntimeError(self._server.errorString())

    def close(self) -> None:
        self._server.close()

    # --- Connections ---

    def _on_connection(self) -> None:
        while (socket := self._server.nextPendingConnection()) is not None:
            self._holds[socket] = []
            # Connecting functions that keep the socket would crash if it goes with the server
            socket.readyRead.connect(self._on_ready)
            socket.disconnected.connect(self._on_disconnected)
            self._read(socket)  # The request may already be here

    def _on_ready(self) -> None:
        self._read(self.sender())

    def _on_disconnected(self) -> None:
        """Restore the speeds if the other side held a preset, whether it has finished or died."""
        socket = self.sender()
        for hold in self._holds.pop(socket, []):
            self._controller.release_hold(hold)
        socket.deleteLater()

    def _read(self, socket: QLocalSocket) -> None:
        if not socket.canReadLine():
            return

        def reply(data: dict) -> None:
            if socket in self._holds:  # It may be gone by the time the fans have been set
                socket.write(json.dumps(data).encode() + b"\n")
                socket.flush()

        try:
            self._handle(json.loads(bytes(socket.readLine().data())), reply, socket)
        except Exception as error:
            reply(_failure(tr("Invalid request: {error}").format(error=error)))

    # --- Requests ---

    def _handle(self, message: dict, reply: Reply, socket: QLocalSocket) -> None:
        controller = self._controller
        command = message.get("cmd")
        if command == "show":
            self._show_window()
            reply({"ok": True})
        elif command == "list":
            config = controller.config
            reply({"ok": True, "presets": list(config.presets), "active": config.active})
        elif controller.error:
            reply(_failure(controller.error))
        elif not controller.is_ready:
            reply({"ok": False, "starting": True, "error": tr("Still looking for fans")})
        elif command == "status":
            reply({"ok": True, **_status(controller)})
        elif command in ("apply", "hold"):
            self._switch(command, message.get("preset"), reply, socket)
        else:
            reply(_failure(tr("Unknown command: {command}").format(command=command)))

    def _switch(self, command: str, name: str, reply: Reply, socket: QLocalSocket) -> None:
        controller = self._controller

        def done(error: str) -> None:
            reply({"ok": not error, "error": error})

        if name not in controller.config.presets:
            reply(_failure(tr("There is no preset \"{name}\"").format(name=name)))
        elif command == "apply":
            controller.apply_preset(name, done)
        else:
            self._holds[socket].append(controller.hold_preset(name, done))


def _failure(error: str) -> dict:
    return {"ok": False, "error": error}


def _status(controller: Controller) -> dict:
    fans = []
    for fan in controller.visible_fans():
        reading = controller.snapshot.fans.get(fan.id)
        target = controller.targets.get(fan.id)
        curve = target if isinstance(target, CurveSet) else None
        fans.append(
            {
                "name": controller.config.fans[fan.id].name,
                "target": None if curve else target,
                "curve": curve and [controller.temp_label(temp_id) for temp_id in curve.temps],
                "percent": reading and reading.percent,
                "rpm": reading and reading.rpm,
                "stuck": fan.id in controller.stuck,
                "blind": fan.id in controller.blind,
            }
        )
    return {
        "preset": controller.config.active,
        "modified": controller.is_modified(),
        "temps": [{"name": name, "value": value} for name, value in controller.temps()],
        "fans": fans,
    }
