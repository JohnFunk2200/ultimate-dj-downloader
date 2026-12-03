"""Painted backgrounds for each look, plus the sidebar music visualizer.

The background is drawn once per window size and cached (no cost while the app runs). Only the small
visualizer animates, and it pauses when the window is hidden or minimized.
"""

import math
import random

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import (QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap, QRadialGradient)
from PySide6.QtWidgets import QWidget

from .theme import C, THEMES, mono_family, theme_name


def _c(v, a=None):
    q = QColor(v)
    if a is not None:
        q.setAlpha(int(a))
    return q


def _star(p, x, y, r, color):
    """Four-point sparkle."""
    path = QPainterPath()
    path.moveTo(x, y - r)
    for ang in range(1, 8):
        rr = r if ang % 2 == 0 else r * 0.28
        a = math.pi / 2 + ang * math.pi / 4
        path.lineTo(x + rr * math.cos(a), y - rr * math.sin(a))
    path.closeSubpath()
    p.fillPath(path, color)


def render_backdrop(name, w, h, seed=7):
    """The background picture for a look, at w x h."""
    pal = THEMES[name]["colors"]
    pm = QPixmap(max(1, w), max(1, h))
    pm.fill(_c(pal["Bg"]))
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    rnd = random.Random(seed)

    if name == "hacker":
        f = QFont(mono_family())
        f.setPixelSize(13)
        p.setFont(f)
        glyphs = "01アイウエオカキクケコサシスセソ<>/{}[]#$%&*+=ｱｲｳｴｵ"
        for col in range(0, w, 16):
            if rnd.random() < 0.55:
                continue
            start = rnd.randint(-h, h)
            length = rnd.randint(8, 40)
            for i in range(length):
                y = start + i * 16
                if 0 <= y < h:
                    a = 8 + 34 * (i / length)
                    p.setPen(_c(pal["Accent"], a if i < length - 1 else 70))
                    p.drawText(col, y, rnd.choice(glyphs))
        g = QRadialGradient(w * 0.6, h * 0.45, max(w, h) * 0.8)
        g.setColorAt(0, _c("#000000", 0))
        g.setColorAt(1, _c("#000000", 170))
        p.fillRect(0, 0, w, h, g)

    elif name == "bladerunner":
        g = QLinearGradient(0, 0, 0, h)
        g.setColorAt(0, _c("#04050C"))
        g.setColorAt(0.55, _c("#0E0B22"))
        g.setColorAt(0.82, _c("#2A1028"))
        g.setColorAt(1, _c("#3D1A0B"))
        p.fillRect(0, 0, w, h, g)
        for cx, cy, r, col, a in ((w * 0.85, h * 1.02, h * 0.75, "#FF7A00", 150), (w * 0.15, h * 0.95, h * 0.55, "#FF2F7A", 110),
                                  (w * 0.55, h * 0.15, h * 0.6, "#2A3CFF", 55)):
            rg = QRadialGradient(cx, cy, r)
            rg.setColorAt(0, _c(col, a))
            rg.setColorAt(1, _c(col, 0))
            p.fillRect(0, 0, w, h, rg)
        # far skyline (hazy) then near skyline (dark) with lit windows
        for layer, (base, hmin, hmax, shade, win_a) in enumerate(((0.80, 0.10, 0.32, "#1A1430", 55),
                                                                  (0.90, 0.12, 0.42, "#07060E", 140))):
            x = -rnd.randint(0, 40)
            while x < w:
                bw = rnd.randint(28, 90)
                bh = int(h * rnd.uniform(hmin, hmax))
                top = int(h * base) - bh + int(h * 0.12)
                p.fillRect(x, top, bw, h - top, _c(shade))
                if rnd.random() < 0.3:      # antenna
                    p.fillRect(x + bw // 2, top - rnd.randint(8, 30), 2, 30, _c(shade))
                for wy in range(top + 6, h - 4, 9):
                    for wx in range(x + 4, x + bw - 4, 7):
                        if rnd.random() < 0.09:
                            p.fillRect(wx, wy, 3, 4, _c(rnd.choice(["#FFB347", "#FFD9A0", "#29D3FF", "#FF3D8B"]), win_a))
                x += bw + rnd.randint(0, 6)
        # neon signs
        for _ in range(5):
            sx, sy = rnd.randint(0, w), int(h * rnd.uniform(0.55, 0.8))
            col = rnd.choice(["#FF3D8B", "#29D3FF", "#FF9F1C"])
            for wdt, a in ((10, 25), (5, 60), (2, 230)):
                p.fillRect(QRectF(sx - wdt / 2, sy, wdt, rnd.randint(40, 70) if wdt == 10 else 55), _c(col, a))
        # rain
        p.setPen(QPen(_c("#9FB6FF", 26), 1))
        for _ in range(int(w * h / 2600)):
            x, y = rnd.uniform(0, w), rnd.uniform(0, h)
            ln = rnd.uniform(12, 34)
            p.drawLine(QPointF(x, y), QPointF(x - ln * 0.18, y + ln))
        vg = QRadialGradient(w / 2, h / 2, max(w, h) * 0.75)
        vg.setColorAt(0.55, _c("#000000", 0))
        vg.setColorAt(1, _c("#000000", 150))
        p.fillRect(0, 0, w, h, vg)

    elif name == "y2k":
        g = QLinearGradient(0, 0, 0, h)
        g.setColorAt(0, _c("#A9CBFF"))
        g.setColorAt(0.55, _c("#DCE6FF"))
        g.setColorAt(1, _c("#F7D9FF"))
        p.fillRect(0, 0, w, h, g)
        # soft clouds
        for _ in range(9):
            cx, cy = rnd.uniform(0, w), rnd.uniform(0, h * 0.6)
            r = rnd.uniform(60, 160)
            rg = QRadialGradient(cx, cy, r)
            rg.setColorAt(0, _c("#FFFFFF", 150))
            rg.setColorAt(1, _c("#FFFFFF", 0))
            p.fillRect(0, 0, w, h, rg)
        # perspective grid floor
        horizon = h * 0.72
        p.setPen(QPen(_c("#FF7BE2", 70), 1))
        for i in range(-24, 25):
            p.drawLine(QPointF(w / 2 + i * 14, horizon), QPointF(w / 2 + i * 140, h))
        yy, step = horizon, 4.0
        while yy < h:
            p.drawLine(QPointF(0, yy), QPointF(w, yy))
            step *= 1.28
            yy += step
        # glossy bubbles
        for _ in range(7):
            cx, cy, r = rnd.uniform(0, w), rnd.uniform(0, h), rnd.uniform(14, 46)
            rg = QRadialGradient(cx - r * 0.35, cy - r * 0.35, r * 1.2)
            rg.setColorAt(0, _c("#FFFFFF", 200))
            rg.setColorAt(0.35, _c("#C8E2FF", 90))
            rg.setColorAt(1, _c("#9BC4FF", 25))
            p.setPen(QPen(_c("#FFFFFF", 120), 1))
            p.setBrush(rg)
            p.drawEllipse(QPointF(cx, cy), r, r)
        p.setBrush(Qt.NoBrush)
        # sparkles
        for _ in range(int(w * h / 9000)):
            _star(p, rnd.uniform(0, w), rnd.uniform(0, h), rnd.uniform(3, 9),
                  _c(rnd.choice(["#FFFFFF", "#FFFFFF", "#FF9BEA", "#B9A6FF"]), rnd.randint(140, 230)))
    p.end()
    return pm


class Backdrop(QWidget):
    """Window background: the look's painted picture (cached per size)."""

    def __init__(self):
        super().__init__()
        self._pm = None
        self.setAttribute(Qt.WA_StyledBackground, False)

    def paintEvent(self, e):
        name = theme_name()
        if self._pm is None or self._pm.size() != self.size():
            self._pm = render_backdrop(name, self.width(), self.height()) if name != "classic" else None
        p = QPainter(self)
        if self._pm is None:
            p.fillRect(self.rect(), QColor(C["Bg"]))
        else:
            p.drawPixmap(0, 0, self._pm)


class Visualizer(QWidget):
    """Small animated panel in the sidebar that moves with the music, styled per look."""

    BARS = 18

    def __init__(self, source):
        """source() -> (mono samples of what is audible right now, gain) or (None, 0)."""
        super().__init__()
        from .analysis import Spectrum
        self.source = source
        self.spec = Spectrum(self.BARS)
        self.levels = [0.0] * self.BARS
        self.peaks = [0.0] * self.BARS
        self.t = 0
        self.rnd = random.Random(3)
        self.drops = [[self.rnd.uniform(0, 1), self.rnd.uniform(0, 1), self.rnd.uniform(0.5, 1)] for _ in range(26)]
        self.sparks = []
        self.setFixedHeight(96)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.timer.start(33)

    def _tick(self):
        w = self.window()
        if not self.isVisible() or (w and w.isMinimized()):
            return
        self.t += 1
        samples, gain = self.source() if self.source else (None, 0.0)
        self.levels = list(self.spec.analyse(samples, gain))
        self.peaks = list(self.spec.peaks)
        self.beat = self.spec.beat
        self.playing = bool(samples) and gain > 0
        if theme_name() == "y2k" and self.spec.beat > 0.99:          # sparkles pop on the beat
            for _ in range(3):
                self.sparks.append([self.rnd.uniform(0, 1), self.rnd.uniform(0, 1), 1.0])
        self.sparks = [[x, y, a - 0.06] for x, y, a in self.sparks if a > 0.06]
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        name = theme_name()
        idle = not getattr(self, "playing", False) and not any(v > 0.02 for v in self.levels)
        lv = self.levels if not idle else [0.06 + 0.05 * math.sin(self.t / 9 + i / 2) for i in range(self.BARS)]
        bw = w / self.BARS

        beat = getattr(self, "beat", 0.0)
        if name == "hacker":
            p.fillRect(self.rect(), _c("#000000", 150))
            if beat > 0.05:
                p.fillRect(self.rect(), _c(C["Accent"], int(40 * beat)))
            p.setPen(QPen(_c(C["Border"]), 1))
            p.drawRect(QRectF(0.5, 0.5, w - 1, h - 1))
            for i, v in enumerate(lv):
                blocks = int(v * (h - 18) / 5)
                for b in range(blocks):
                    a = 90 + 160 * b / max(1, (h - 18) / 5)
                    p.fillRect(QRectF(i * bw + 2, h - 6 - (b + 1) * 5, bw - 3, 3), _c(C["Accent"], min(255, a)))
                pk = h - 6 - self.peaks[i] * (h - 18)
                p.fillRect(QRectF(i * bw + 2, pk - 2, bw - 3, 2), _c(C["Hot"]))
            f = QFont(mono_family())
            f.setPixelSize(10)
            p.setFont(f)
            p.setPen(_c(C["Sub"]))
            p.drawText(QRectF(6, 2, w - 12, 12), Qt.AlignLeft, "-- NO SIGNAL --" if idle else "SIGNAL  ////")

        elif name == "bladerunner":
            g = QLinearGradient(0, 0, 0, h)
            g.setColorAt(0, _c("#0A0B1E", 230))
            g.setColorAt(1, _c("#2A1020", 230))
            p.fillRect(self.rect(), g)
            for i, v in enumerate(lv):          # skyline bars, windows light up with the level
                bh = 10 + v * (h - 16)
                x = i * bw + 1
                p.fillRect(QRectF(x, h - bh, bw - 2, bh), _c("#06050C"))
                rows = int(bh / 7)
                for r in range(rows):
                    lit = r < rows * v + 1
                    col = "#FF9F1C" if (i + r) % 5 else "#29D3FF"
                    p.fillRect(QRectF(x + 2, h - 5 - r * 7, max(1, bw - 6), 3),
                               _c(col, 210 if lit else int(25 + 120 * beat)))
            p.setPen(QPen(_c("#9FB6FF", 70), 1))
            for d in self.drops:
                d[1] = (d[1] + 0.05 * d[2]) % 1.0
                x, y = d[0] * w, d[1] * h
                p.drawLine(QPointF(x, y), QPointF(x - 2, y + 9))
            p.setPen(QPen(_c(C["Hot"], 160), 1))
            p.drawLine(0, 0, w, 0)

        elif name == "y2k":
            path = QPainterPath()
            path.addRoundedRect(QRectF(0.5, 0.5, w - 1, h - 1), 14, 14)
            g = QLinearGradient(0, 0, 0, h)
            g.setColorAt(0, _c("#FFFFFF", 210))
            g.setColorAt(1, _c("#E3EDFF", 210))
            p.fillPath(path, g)
            if beat > 0.05:
                p.fillPath(path, _c("#FF9BEA", int(70 * beat)))
            p.setPen(QPen(_c(C["Border"]), 1))
            p.drawPath(path)
            cols = ["#FF6FD8", "#FF9BEA", "#B48CFF", "#7FB2FF", "#5ED6FF", "#7DF0C8"]
            for i, v in enumerate(lv):
                bh = 6 + v * (h - 20)
                r = QRectF(i * bw + 3, h - 7 - bh, bw - 5, bh)
                bg = QLinearGradient(r.topLeft(), r.bottomLeft())
                c0 = _c(cols[i * len(cols) // self.BARS])
                bg.setColorAt(0, _c("#FFFFFF"))
                bg.setColorAt(0.25, c0)
                bg.setColorAt(1, c0.darker(115))
                pp = QPainterPath()
                pp.addRoundedRect(r, 4, 4)
                p.fillPath(pp, bg)
            for x, y, a in self.sparks:
                _star(p, 8 + x * (w - 16), 8 + y * (h - 30), 6 * a + 2, _c("#FFFFFF", int(255 * a)))

        else:
            p.fillRect(self.rect(), _c(C["Surface"]))
            if beat > 0.05:
                p.fillRect(self.rect(), _c(C["Accent"], int(35 * beat)))
            for i, v in enumerate(lv):
                bh = 4 + v * (h - 12)
                path = QPainterPath()
                path.addRoundedRect(QRectF(i * bw + 2, h - 6 - bh, bw - 4, bh), 3, 3)
                p.fillPath(path, _c(C["Accent"], 200))
