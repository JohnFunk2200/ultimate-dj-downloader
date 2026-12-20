"""Boot intro, about 3 seconds; a click or any key skips it.

  Y2K    a fake terminal boot check, then the logo glitches in, then it fades into the app
  Space  the logo drifts softly into view over the nebula, then fades into the app
"""

import random

from PySide6.QtCore import QElapsedTimer, QEvent, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPixmap
from PySide6.QtWidgets import QWidget

from . import __version__
from .theme import C, mono_family, theme_name, title_family

TYPE_MS = 1500      # boot lines
LOGO_MS = 1300      # logo glitching in + holding
FADE_MS = 350


class BootIntro(QWidget):
    finished = Signal()

    def __init__(self, parent, lines):
        super().__init__(parent)
        self.lines = lines                    # [(text, status, ok?)]
        self.clock = QElapsedTimer()
        self.clock.start()
        self.done = False
        self.logo = None
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAttribute(Qt.WA_OpaquePaintEvent)
        parent.installEventFilter(self)
        self.setGeometry(parent.rect())
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.update)
        self.timer.start(16)
        self.raise_()
        self.show()
        self.setFocus()

    def eventFilter(self, obj, e):
        if e.type() == QEvent.Resize:
            self.setGeometry(obj.rect())
            self.logo = None
        return False

    def mousePressEvent(self, e):
        self.skip()

    def keyPressEvent(self, e):
        self.skip()

    def skip(self):
        t = self.clock.elapsed()
        if t < TYPE_MS + LOGO_MS:
            self.offset = getattr(self, "offset", 0) + TYPE_MS + LOGO_MS - t   # jump straight to the fade

    def _t(self):
        return self.clock.elapsed() + getattr(self, "offset", 0)

    def _finish(self):
        if not self.done:
            self.done = True
            self.timer.stop()
            self.parent().removeEventFilter(self)
            self.finished.emit()
            self.deleteLater()

    def _make_logo(self):
        w = max(200, self.width())
        pm = QPixmap(w, 220)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        f = QFont(title_family())
        f.setPixelSize(min(92, int(w / 9.5)))
        p.setFont(f)
        p.setPen(QColor(C["Accent"]))
        p.drawText(QRectF(0, 0, w, 120), Qt.AlignHCenter | Qt.AlignBottom, "ULTIMATE")
        f.setPixelSize(min(56, int(w / 15)))
        p.setFont(f)
        p.setPen(QColor(C["Hot"]))
        p.drawText(QRectF(0, 122, w, 70), Qt.AlignHCenter | Qt.AlignTop, "DJ  DOWNLOADER")
        p.end()
        self.logo = pm
        self.tints = []
        for col in (C["Hot"], C["Glow"]):        # pink + cyan copies for the "RGB split" glitch
            t = QPixmap(pm)
            tp = QPainter(t)
            tp.setCompositionMode(QPainter.CompositionMode_SourceIn)
            tp.fillRect(t.rect(), QColor(col))
            tp.end()
            self.tints.append(t)

    def _paint_calm(self, p, t, alpha):
        from .backdrop import render_backdrop
        if getattr(self, "_bg", None) is None or self._bg.size() != self.size():
            self._bg = render_backdrop("space", self.width(), self.height())
        if self.logo is None or self.logo.width() != max(200, self.width()):
            self._make_logo()
        p.setOpacity(max(0.0, alpha))
        p.drawPixmap(0, 0, self._bg)
        k = min(1.0, max(0.0, (t - 200) / 1300))
        k = k * k * (3 - 2 * k)                               # ease in-out
        ly = self.height() // 2 - 60 + int(14 * (1 - k))
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        for dx, dy in ((-3, 0), (3, 0), (0, -3), (0, 3), (-2, -2), (2, 2), (2, -2), (-2, 2)):
            p.setOpacity(max(0.0, alpha) * k * 0.10)        # a soft glow around the letters
            p.drawPixmap(dx, ly + dy, self.tints[1])
        p.setOpacity(max(0.0, alpha) * k)
        p.drawPixmap(0, ly, self.logo)
        if t > 1600:
            f = QFont(title_family())
            f.setPixelSize(11)
            p.setFont(f)
            p.setOpacity(max(0.0, alpha) * min(1.0, (t - 1600) / 600) * 0.7)
            p.setPen(QColor(C["Sub"]))
            p.drawText(QRectF(0, ly + 200, self.width(), 30), Qt.AlignHCenter, "click to skip")

    def paintEvent(self, e):
        t = self._t()
        if t >= TYPE_MS + LOGO_MS + FADE_MS:
            QTimer.singleShot(0, self._finish)
            return
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(C["Bg"]))
        alpha = 1.0
        if t > TYPE_MS + LOGO_MS:
            alpha = 1.0 - (t - TYPE_MS - LOGO_MS) / FADE_MS
        if theme_name() == "space":
            self._paint_calm(p, t, alpha)
            return
        p.setOpacity(max(0.0, alpha))

        mono = QFont(mono_family())
        mono.setPixelSize(13)
        p.setFont(mono)
        fm = p.fontMetrics()
        lh = fm.height() + 3
        x, y = 28, 30
        # --- boot lines (typed out)
        head = f"UDD/OS v{__version__}  ::  homemade software, no warranty  ::  (c) the decks"
        shown = min(1.0, t / TYPE_MS)
        all_lines = [(head, "", None)] + self.lines
        n_chars = int(shown * sum(len(a) + 12 for a, _, _ in all_lines))
        for text, status, ok in all_lines:
            if n_chars <= 0:
                break
            part = text[:n_chars]
            n_chars -= len(text)
            p.setPen(QColor(C["Sub"] if ok is None else C["LogText"]))
            p.drawText(x, y, part)
            if n_chars > 0 and status:
                p.setPen(QColor(C["Accent"] if ok else C["Warn"]))
                p.drawText(x + fm.horizontalAdvance(text) + 8, y, status)
            n_chars -= 12
            y += lh
        if t < TYPE_MS and (t // 250) % 2 == 0:
            p.fillRect(x + 2, y - fm.ascent(), 8, fm.ascent(), QColor(C["Accent"]))

        # --- logo: glitches in, then holds
        if t > TYPE_MS * 0.8:
            if self.logo is None or self.logo.width() != max(200, self.width()):
                self._make_logo()
            lt = t - TYPE_MS * 0.8
            ly = self.height() // 2 - 60
            glitch = lt < 600 or random.random() < 0.04
            if glitch:
                for tint, dx in zip(self.tints, (-5, 5)):
                    p.save()
                    p.setOpacity(0.6 * alpha)
                    p.drawPixmap(dx + random.randint(-2, 2), ly, tint)
                    p.restore()
                strip = 8
                for sy in range(0, self.logo.height(), strip):
                    off = random.randint(-18, 18) if random.random() < 0.35 else 0
                    p.drawPixmap(off, ly + sy, self.logo, 0, sy, self.logo.width(), strip)
            else:
                p.drawPixmap(0, ly, self.logo)
            if lt > 700 and (t // 400) % 2 == 0:
                p.setFont(mono)
                p.setPen(QColor(C["Sub"]))
                p.drawText(QRectF(0, ly + 200, self.width(), 30), Qt.AlignHCenter, "[ press any key ]")
        # scanlines (dark looks only)
        from .theme import light
        if not light():
            p.setOpacity(1.0)
            sl = QColor(0, 0, 0, 70)
            for yy in range(0, self.height(), 3):
                p.fillRect(0, yy, self.width(), 1, sl)
