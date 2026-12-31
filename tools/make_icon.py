"""Rebuild src/soyogi/app.ico. Run this after changing the drawing of the icon in theme.py."""

import struct
from pathlib import Path

from PySide6.QtCore import QBuffer, QIODevice
from PySide6.QtWidgets import QApplication

from soyogi.theme import app_icon

app = QApplication([])
images = []
for size in (16, 20, 24, 32, 48, 64, 256):
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    app_icon().pixmap(size, size).save(buffer, "PNG")
    images.append((size, bytes(buffer.data().data())))

offset = 6 + 16 * len(images)
header = struct.pack("<3H", 0, 1, len(images))
for size, data in images:
    header += struct.pack("<4B2H2I", size % 256, size % 256, 0, 0, 1, 32, len(data), offset)
    offset += len(data)
path = Path(__file__).parents[1] / "src" / "soyogi" / "app.ico"
path.write_bytes(header + b"".join(data for _, data in images))
print(path)
