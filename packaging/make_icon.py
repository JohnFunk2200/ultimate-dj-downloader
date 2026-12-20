"""Renders the app icon (same logo as in the sidebar) to packaging/build/icon.png / .ico / .icns.
macOS gets the 824 px shape with a soft shadow on a 1024 px canvas (Apple's icon grid); Windows gets the shape
filling the image, each .ico size drawn on its own so the small ones stay sharp."""

import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from PIL import Image  # noqa: E402
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtGui import QGuiApplication, QImage, QPainter  # noqa: E402

from ytdlp_gui.appicon import draw_app_icon  # noqa: E402

OUT = ROOT / "packaging" / "build"


def render(size, pad=0.0, shadow=False):
    img = QImage(size, size, QImage.Format_ARGB32)
    img.fill(Qt.transparent)
    p = QPainter(img)
    draw_app_icon(p, pad, pad, size - 2 * pad, shadow=shadow)
    p.end()
    return img


def to_pil(img):
    path = OUT / "_tmp.png"
    img.save(str(path))
    im = Image.open(path).copy()
    path.unlink()
    return im


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    QGuiApplication(sys.argv)
    mac = sys.platform == "darwin"
    big = render(1024, pad=100 if mac else 0, shadow=mac)
    png = OUT / "icon.png"
    big.save(str(png))
    sizes = [16, 24, 32, 48, 64, 128, 256]
    imgs = [to_pil(render(s)) for s in sizes]
    imgs[-1].save(OUT / "icon.ico", format="ICO", sizes=[(s, s) for s in sizes], append_images=imgs[:-1])
    Image.open(png).save(OUT / "icon.icns")
    print("icons written to", OUT)


if __name__ == "__main__":
    main()
