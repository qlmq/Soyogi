import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from helpers import POLL, wait_until
from PySide6.QtWidgets import QApplication

from soyogi import i18n
from soyogi.config import Config
from soyogi.controller import Controller
from soyogi.demo import DemoBackend


@pytest.fixture(scope="session")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def make(app, tmp_path):
    """Starts controllers with simulated fans. All of them use the same settings file."""
    made = []

    def factory(backend=None):
        backend = backend or DemoBackend()
        controller = Controller(backend, Config.load(tmp_path / "config.json"), POLL)
        made.append(controller)
        controller.start()
        wait_until(lambda: controller.is_ready)
        return controller, backend

    yield factory
    for controller in made:
        controller.shutdown()


@pytest.fixture
def english_afterwards():
    yield
    i18n.load("en")
