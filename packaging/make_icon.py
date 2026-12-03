"""Renders the app icon (same logo as in the sidebar) to packaging/build/icon.png / .ico / .icns."""

import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PIL import Image  # noqa: E402
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtGui import QGuiApplication, QImage, QPainter  # noqa: E402

from ytdlp_gui.theme import draw_logo  # noqa: E402

OUT = ROOT / "packaging" / "build"


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    QGuiApplication(sys.argv)
    size = 1024
    img = QImage(size, size, QImage.Format_ARGB32)
    img.fill(Qt.transparent)
    p = QPainter(img)
    pad = size * 0.08 if sys.platform == "darwin" else 0   # macOS icons have a margin around the shape
    draw_logo(p, pad, pad, size - 2 * pad)
    p.end()
    png = OUT / "icon.png"
    img.save(str(png))
    im = Image.open(png)
    im.save(OUT / "icon.ico", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    im.save(OUT / "icon.icns")
    print("icons written to", OUT)


if __name__ == "__main__":
    main()
