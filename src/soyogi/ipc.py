"""Requests to the resident app: one line of JSON each way over a named pipe.

Free of Qt, so that the CLI starts quickly. server.py has the app's side.
"""

from __future__ import annotations

import errno
import json
import os
import threading
import time
from typing import IO

from soyogi import APP_NAME
from soyogi.i18n import tr

PIPE_NAME = os.environ.get("SOYOGI_PIPE", APP_NAME)


class NotRunning(Exception):
    """The resident app is not running."""


def request(message: dict, timeout: float = 10.0) -> dict:
    response, pipe = open_request(message, timeout)
    pipe.close()
    return response


def open_request(message: dict, timeout: float = 10.0) -> tuple[dict, IO[bytes]]:
    """Return the response and the pipe, still open."""
    result: list = []

    def run() -> None:
        try:
            result.append(_roundtrip(message, timeout))
        except Exception as error:
            result.append(error)

    # Reading a pipe cannot time out, so wait in another thread
    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    thread.join(timeout)
    if not result:
        raise TimeoutError(tr("The app does not respond"))
    if isinstance(result[0], Exception):
        raise result[0]
    return result[0]


def _roundtrip(message: dict, timeout: float) -> tuple[dict, IO[bytes]]:
    deadline = time.monotonic() + timeout
    while True:
        try:
            pipe = open(rf"\\.\pipe\{PIPE_NAME}", "r+b", buffering=0)
            break
        except FileNotFoundError:
            raise NotRunning from None
        except OSError as error:
            # What open() makes of ERROR_PIPE_BUSY, when another request takes the pipe first
            if error.errno != errno.EINVAL or time.monotonic() > deadline:
                raise
            time.sleep(0.05)
    try:
        pipe.write(json.dumps(message).encode() + b"\n")
        data = b""
        while not data.endswith(b"\n"):
            chunk = pipe.read(65536)
            if not chunk:
                raise ConnectionError(tr("The app closed the connection"))
            data += chunk
        return json.loads(data), pipe
    except BaseException:
        pipe.close()
        raise
