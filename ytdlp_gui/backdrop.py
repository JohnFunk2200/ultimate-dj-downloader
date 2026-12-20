"""Painted backgrounds for each look, plus the sidebar music visualizer.

The background is drawn once per window size and cached (no cost while the app runs). Only the small
visualizer animates, and it pauses when the window is hidden or minimized.
"""

import math
import random

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import (QColor, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap,
                           QRadialGradient)
from PySide6.QtWidgets import QWidget

from .theme import C, THEMES, theme_name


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

    if name == "space":
        _paint_space(p, w, h, rnd)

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


def _paint_space(p, w, h, rnd):
    """Deep space: a soft nebula band, dust lanes, a field of stars and a few bright ones with light spikes."""
    g = QLinearGradient(0, 0, w, h)
    g.setColorAt(0, _c("#0B1644"))
    g.setColorAt(0.5, _c("#070B22"))
    g.setColorAt(1, _c("#0C0A2A"))
    p.fillRect(0, 0, w, h, g)

    # nebula at half size, scaled up: soft clouds for little cost
    sw, sh = max(2, w // 2), max(2, h // 2)
    neb = QImage(sw, sh, QImage.Format_ARGB32_Premultiplied)
    neb.fill(Qt.transparent)
    q = QPainter(neb)
    q.setRenderHint(QPainter.Antialiasing)
    q.setPen(Qt.NoPen)

    def band(t):            # a gently curving band from bottom-left to top-right
        x = sw * (-0.05 + 1.1 * t)
        y = sh * (0.86 - 0.62 * t + 0.10 * math.sin(t * 5.2 + 0.6))
        return x, y

    def blob(x, y, r, col, a):
        rg = QRadialGradient(x, y, r)
        rg.setColorAt(0, _c(col, a))
        rg.setColorAt(0.45, _c(col, a * 0.45))
        rg.setColorAt(1, _c(col, 0))
        q.setBrush(rg)
        q.drawEllipse(QPointF(x, y), r, r)

    span = max(sw, sh)
    for _ in range(10):                                      # wide haze behind everything
        t = rnd.random()
        x, y = band(t)
        blob(x + rnd.gauss(0, span * 0.12), y + rnd.gauss(0, span * 0.12), span * rnd.uniform(0.25, 0.45),
             rnd.choice(["#1E3FA8", "#3A2A8C", "#163C7A"]), rnd.randint(40, 70))
    q.setCompositionMode(QPainter.CompositionMode_Plus)       # light adds up like real gas glow
    palette = [("#33C9EE", 6), ("#2F6BFF", 4), ("#7A5CFF", 4), ("#E25FD6", 3), ("#9FE8FF", 2)]
    bag = [c for c, n in palette for _ in range(n)]
    for _ in range(300):                                     # the band itself
        t = rnd.random()
        x, y = band(t)
        spread = span * (0.03 + 0.08 * rnd.random())
        blob(x + rnd.gauss(0, spread), y + rnd.gauss(0, spread), span * rnd.uniform(0.02, 0.10), rnd.choice(bag),
             rnd.randint(14, 42))
    for _ in range(70):                                      # long soft streaks that follow the band
        t = rnd.random()
        x, y = band(t)
        x2, y2 = band(min(1.0, t + 0.02))
        ang = math.degrees(math.atan2(y2 - y, x2 - x)) + rnd.gauss(0, 14)
        q.save()
        q.translate(x + rnd.gauss(0, span * 0.05), y + rnd.gauss(0, span * 0.05))
        q.rotate(ang)
        q.scale(rnd.uniform(2.5, 4.5), 1.0)
        blob(0, 0, span * rnd.uniform(0.012, 0.03), rnd.choice(["#E25FD6", "#33C9EE", "#BFEFFF", "#9C7CFF"]),
             rnd.randint(14, 34))
        q.restore()
    for _ in range(50):                                      # bright core along the middle of the band
        t = rnd.uniform(0.3, 0.75)
        x, y = band(t)
        blob(x + rnd.gauss(0, span * 0.035), y + rnd.gauss(0, span * 0.035), span * rnd.uniform(0.015, 0.06),
             rnd.choice(["#DFF6FF", "#BFEAFF", "#FFD6F5"]), rnd.randint(14, 32))
    q.setCompositionMode(QPainter.CompositionMode_SourceOver)
    for _ in range(22):                                      # dark dust lanes give it shape
        t = rnd.random()
        x, y = band(t)
        blob(x + rnd.gauss(0, span * 0.05), y + rnd.gauss(0, span * 0.05), span * rnd.uniform(0.02, 0.06),
             "#04061A", rnd.randint(40, 90))
    q.end()
    p.save()
    p.setRenderHint(QPainter.SmoothPixmapTransform)
    p.drawImage(QRectF(0, 0, w, h), neb)
    p.restore()

    # stars
    p.setPen(Qt.NoPen)
    for _ in range(int(w * h / 1500)):
        x, y = rnd.uniform(0, w), rnd.uniform(0, h)
        p.setBrush(_c(rnd.choice(["#FFFFFF", "#DCE8FF", "#CFF6FF"]), rnd.randint(50, 190)))
        r = rnd.choice((0.5, 0.7, 0.9, 1.1))
        p.drawEllipse(QPointF(x, y), r, r)
    for _ in range(int(w * h / 70000) + 3):
        x, y, r = rnd.uniform(0, w), rnd.uniform(0, h), rnd.uniform(1.1, 1.6)
        rg = QRadialGradient(x, y, r * 4)
        rg.setColorAt(0, _c("#E8F4FF", 90))
        rg.setColorAt(1, _c("#E8F4FF", 0))
        p.setBrush(rg)
        p.drawEllipse(QPointF(x, y), r * 4, r * 4)
        p.setBrush(_c("#FFFFFF", 235))
        p.drawEllipse(QPointF(x, y), r, r)
    for i in range(2):                                       # a couple of bright stars with light spikes
        x = rnd.uniform(w * 0.1, w * 0.45) if i == 0 else rnd.uniform(w * 0.6, w * 0.92)
        y = rnd.uniform(h * 0.06, h * 0.4)
        col = ["#FFE3C2", "#BFF6FF"][i]
        rg = QRadialGradient(x, y, 34)
        rg.setColorAt(0, _c(col, 200))
        rg.setColorAt(0.25, _c(col, 70))
        rg.setColorAt(1, _c(col, 0))
        p.setBrush(rg)
        p.drawEllipse(QPointF(x, y), 34, 34)
        for ang, ln in ((0, 46), (90, 46), (45, 16), (135, 16)):
            dx, dy = math.cos(math.radians(ang)), math.sin(math.radians(ang))
            for sign in (-1, 1):
                lg = QLinearGradient(x, y, x + sign * dx * ln, y + sign * dy * ln)
                lg.setColorAt(0, _c("#FFFFFF", 210))
                lg.setColorAt(1, _c(col, 0))
                p.setPen(QPen(lg, 1.4))
                p.drawLine(QPointF(x, y), QPointF(x + sign * dx * ln, y + sign * dy * ln))
        p.setPen(Qt.NoPen)
        p.setBrush(_c("#FFFFFF"))
        p.drawEllipse(QPointF(x, y), 2.2, 2.2)

    vg = QRadialGradient(w * 0.55, h * 0.45, max(w, h) * 0.8)
    vg.setColorAt(0.5, _c("#000000", 0))
    vg.setColorAt(1, _c("#000000", 120))
    p.fillRect(0, 0, w, h, vg)


class Backdrop(QWidget):
    """Window background: the look's painted picture (cached per size)."""

    def __init__(self):
        super().__init__()
        self._pm = None
        self.setAttribute(Qt.WA_StyledBackground, False)

    def paintEvent(self, e):
        name = theme_name()
        if self._pm is None or self._pm.size() != self.size():
            self._pm = render_backdrop(name, self.width(), self.height())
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
        if name == "space":
            path = QPainterPath()
            path.addRoundedRect(QRectF(0.5, 0.5, w - 1, h - 1), 14, 14)
            g = QLinearGradient(0, 0, 0, h)
            g.setColorAt(0, _c("#0B1232", 215))
            g.setColorAt(1, _c("#140F33", 215))
            p.fillPath(path, g)
            p.save()
            p.setClipPath(path)
            if beat > 0.05:                                      # a soft pulse of light on the beat
                rg = QRadialGradient(w / 2, h, w * 0.7)
                rg.setColorAt(0, _c(C["Glow"], int(70 * beat)))
                rg.setColorAt(1, _c(C["Glow"], 0))
                p.fillRect(self.rect(), rg)
            p.setPen(Qt.NoPen)
            for i, (sx, sy, sp) in enumerate(self.drops):        # slowly twinkling stars
                a = 40 + 150 * (0.5 + 0.5 * math.sin(self.t / (14 * sp) + i * 1.7))
                p.setBrush(_c("#FFFFFF", a))
                p.drawEllipse(QPointF(sx * w, sy * h * 0.7), 0.9, 0.9)
            pts = [QPointF((i + 0.5) * bw, h - 10 - v * (h - 26)) for i, v in enumerate(lv)]
            edge = QPainterPath(QPointF(0, pts[0].y()))
            for a0, a1 in zip(pts, pts[1:]):                      # smooth curve through the band levels
                edge.quadTo(a0, QPointF((a0.x() + a1.x()) / 2, (a0.y() + a1.y()) / 2))
            edge.lineTo(QPointF(w, pts[-1].y()))
            wave = QPainterPath(edge)
            wave.lineTo(QPointF(w, h))
            wave.lineTo(QPointF(0, h))
            wave.closeSubpath()
            fill = QLinearGradient(0, 0, w, 0)
            fill.setColorAt(0, _c("#7CE3F2", 150))
            fill.setColorAt(0.5, _c("#9C8CFF", 150))
            fill.setColorAt(1, _c("#FF9BE0", 150))
            p.fillPath(wave, fill)
            fade = QLinearGradient(0, h * 0.3, 0, h)
            fade.setColorAt(0, _c("#0B1232", 0))
            fade.setColorAt(1, _c("#0B1232", 200))
            p.fillPath(wave, fade)
            p.setBrush(Qt.NoBrush)
            for pw, a in ((6, 40), (2, 220)):
                p.setPen(QPen(_c("#CFF8FF", a), pw))
                p.drawPath(edge)
            p.restore()
            p.setPen(QPen(_c(C["Border"]), 1))
            p.setBrush(Qt.NoBrush)
            p.drawPath(path)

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
