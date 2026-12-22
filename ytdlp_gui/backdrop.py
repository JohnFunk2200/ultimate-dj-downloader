"""Painted backgrounds for each look, plus the sidebar music visualizer.

The background is drawn once per window size and cached (no cost while the app runs). Only the small
visualizer animates, and it pauses when the window is hidden or minimized.
"""

import math
import random

from PySide6.QtCore import QEvent, QPoint, QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import (QColor, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap,
                           QRadialGradient)
from PySide6.QtWidgets import QWidget

from .theme import C, THEMES, theme_name


def _c(v, a=None):
    q = QColor(v)
    if a is not None:
        q.setAlpha(max(0, min(255, int(a))))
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


def render_backdrop(name, w, h, seed=7, moving=False):
    """The background picture for a look, at w x h. moving: Space without its near stars (drawn live on top)."""
    pal = THEMES[name]["colors"]
    pm = QPixmap(max(1, w), max(1, h))
    pm.fill(_c(pal["Bg"]))
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    rnd = random.Random(seed)

    if name == "space":
        _paint_space(p, w, h, rnd, moving)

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


def _paint_space(p, w, h, rnd, moving=False):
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

    # stars (with a moving background only the faint far-away ones: the near ones are animated on top)
    p.setPen(Qt.NoPen)
    for _ in range(int(w * h / (3000 if moving else 1500))):
        x, y = rnd.uniform(0, w), rnd.uniform(0, h)
        p.setBrush(_c(rnd.choice(["#FFFFFF", "#DCE8FF", "#CFF6FF"]), rnd.randint(50, 190)))
        r = rnd.choice((0.5, 0.7, 0.9, 1.1))
        p.drawEllipse(QPointF(x, y), r, r)
    for _ in range(0 if moving else int(w * h / 70000) + 3):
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


class SpaceDrift:
    """The Space look in motion: you drift slowly forward through a star field (stars come out of a vanishing
    point, grow and brighten as they pass), the nebula behind sways a few pixels, and now and then a shooting
    star crosses the sky. Kept slow and sparse on purpose - it should feel like breathing, not like a screensaver."""

    PAN = 24                    # how far the nebula may sway (px); it is painted this much bigger on each side

    def __init__(self, w, h):
        self.w, self.h = w, h
        self.r = random.Random(17)
        self.vx, self.vy = w * 0.58, h * 0.42                       # where we are heading
        self.stars = [self._star(True) for _ in range(max(60, int(w * h / 4400)))]
        self.shooting = None
        self.next_shot = self.r.uniform(6, 18)                      # first one comes soon, then every 18-45 s
        self.t = 0.0

    def _star(self, anywhere=False):
        r = self.r
        return [r.uniform(-1.3, 1.3), r.uniform(-1.3, 1.3), r.uniform(0.12, 1.0) if anywhere else 1.0,
                r.uniform(0, 6.28), r.choice(("#FFFFFF", "#DCE8FF", "#CFF6FF", "#FFE9F6"))]

    def step(self, dt):
        self.t += dt
        speed = 0.027                                               # z units per second: ~35 s per star
        for s in self.stars:
            s[2] -= speed * dt
            x, y = self._proj(s)
            if s[2] <= 0.06 or not (-20 < x < self.w + 20 and -20 < y < self.h + 20):
                s[:] = self._star()
        self.next_shot -= dt
        if self.shooting is None and self.next_shot <= 0:
            r = self.r
            x, y = r.uniform(self.w * 0.15, self.w * 0.95), r.uniform(self.h * 0.03, self.h * 0.45)
            ang = math.radians(r.choice((r.uniform(150, 165), r.uniform(15, 30))))   # shallow, left or right
            self.shooting = dict(x=x, y=y, dx=math.cos(ang), dy=math.sin(ang), age=0.0, life=r.uniform(0.7, 1.1),
                                 v=r.uniform(650, 900), tail=r.uniform(110, 190))
            self.next_shot = r.uniform(18, 45)
        if self.shooting:
            self.shooting["age"] += dt
            if self.shooting["age"] > self.shooting["life"]:
                self.shooting = None

    def _proj(self, s):
        return self.vx + s[0] / s[2] * self.w * 0.32, self.vy + s[1] / s[2] * self.h * 0.32

    def rects(self):
        """Where the stars (with their halos) and the shooting star are right now: (left, top, right, bottom)."""
        out = []
        for s in self.stars:
            x, y = self._proj(s)
            near = 1.0 - s[2]
            r = (0.45 + 1.5 * near ** 1.4) * (4.5 if near > 0.72 else 1.0) + 2
            out.append((int(x - r), int(y - r), int(x + r) + 2, int(y + r) + 2))
        sh = self.shooting
        if sh:
            hx, hy = sh["x"] + sh["dx"] * sh["v"] * sh["age"], sh["y"] + sh["dy"] * sh["v"] * sh["age"]
            tx, ty = hx - sh["dx"] * sh["tail"], hy - sh["dy"] * sh["tail"]
            out.append((int(min(hx, tx)) - 9, int(min(hy, ty)) - 9, int(max(hx, tx)) + 10, int(max(hy, ty)) + 10))
        return out

    def pan(self):
        """Slow sway of the nebula (a Lissajous loop of a few minutes)."""
        return (self.PAN * math.sin(self.t / 47.0), self.PAN * 0.6 * math.sin(self.t / 61.0 + 1.3))

    def paint(self, p, clip=None):
        p.setPen(Qt.NoPen)
        if clip is not None:
            cl, ct, cr, cb = clip.left() - 10, clip.top() - 10, clip.right() + 10, clip.bottom() + 10
        for s in self.stars:
            x, y = self._proj(s)
            if clip is not None and not (cl <= x <= cr and ct <= y <= cb):
                continue                                             # outside what is being redrawn
            near = 1.0 - s[2]
            born = min(1.0, (1.0 - s[2]) / 0.12)                     # fade in as it appears
            a = (40 + 210 * near ** 1.5) * born * (0.85 + 0.15 * math.sin(self.t * 1.7 + s[3]))
            r = 0.45 + 1.5 * near ** 1.4
            if near > 0.72:                                          # the nearest ones get a soft halo
                rg = QRadialGradient(x, y, r * 4.5)
                rg.setColorAt(0, _c(s[4], a * 0.35))
                rg.setColorAt(1, _c(s[4], 0))
                p.setBrush(rg)
                p.drawEllipse(QPointF(x, y), r * 4.5, r * 4.5)
            p.setBrush(_c(s[4], a))
            p.drawEllipse(QPointF(x, y), r, r)
        sh = self.shooting
        if sh:
            k = sh["age"] / sh["life"]
            fade = min(1.0, k / 0.15) * min(1.0, (1 - k) / 0.35)
            hx, hy = sh["x"] + sh["dx"] * sh["v"] * sh["age"], sh["y"] + sh["dy"] * sh["v"] * sh["age"]
            tx, ty = hx - sh["dx"] * sh["tail"], hy - sh["dy"] * sh["tail"]
            g = QLinearGradient(hx, hy, tx, ty)
            g.setColorAt(0, _c("#FFFFFF", 230 * fade))
            g.setColorAt(0.25, _c("#CFF6FF", 120 * fade))
            g.setColorAt(1, _c("#9C8CFF", 0))
            p.setPen(QPen(g, 1.6, Qt.SolidLine, Qt.RoundCap))
            p.drawLine(QPointF(hx, hy), QPointF(tx, ty))
            p.setPen(Qt.NoPen)
            rg = QRadialGradient(hx, hy, 7)
            rg.setColorAt(0, _c("#FFFFFF", 200 * fade))
            rg.setColorAt(1, _c("#CFF6FF", 0))
            p.setBrush(rg)
            p.drawEllipse(QPointF(hx, hy), 7, 7)


class Backdrop(QWidget):
    """Window background: the look's painted picture (cached per size). In the Space look it can move
    (SpaceDrift): 20 frames a second while the app is the active window, paused otherwise."""

    def __init__(self):
        super().__init__()
        self._pm = None
        self.setAttribute(Qt.WA_StyledBackground, False)
        self.moving = False
        self.drift = None
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        self._last = None
        self._pan_px = None
        self._covers, self._covers_age = [], 99

    # The frosted panels (cards, sidebar, Now Playing) hide what is behind them, and they would all have to be
    # redrawn for every star that moves under them. So only the stars in the open space are redrawn each frame;
    # everything is redrawn when the nebula has swayed a whole pixel (about once a second).
    COVER_NAMES = ("card", "side", "cmdbar", "np")

    def _covered(self):
        self._covers_age += 1
        if self._covers_age > 20:                                    # once a second is plenty
            self._covers_age = 0
            out = []
            for wdg in self.findChildren(QWidget):
                if wdg.objectName() in self.COVER_NAMES and wdg.isVisible():
                    pt = wdg.mapTo(self, QPoint(0, 0))
                    if wdg.width() > 56 and wdg.height() > 56:                       # not the round corners:
                        out.append((pt.x() + 8, pt.y() + 8, pt.x() + wdg.width() - 8, pt.y() + wdg.height() - 8))
            self._covers = out
        return self._covers

    def set_moving(self, on):
        self.moving = bool(on) and theme_name() == "space"
        self._pm, self.drift = None, None
        if self.moving:
            self.timer.start(50)
        else:
            self.timer.stop()
        self.update()

    def _tick(self):
        import time
        win = self.window()
        now = time.perf_counter()
        dt = min(0.1, now - self._last) if self._last else 0.05
        self._last = now
        if not self.isVisible() or not win or win.isMinimized() or not win.isActiveWindow():
            self._last = None                      # paused: don't jump ahead when it comes back
            return
        if self.drift:
            before = self.drift.rects()
            self.drift.step(dt)
            dpr = self.devicePixelRatioF()
            ox, oy = self.drift.pan()
            px = (round(ox * dpr), round(oy * dpr))
            self._since_full = getattr(self, "_since_full", 0) + 1
            if px != self._pan_px or self._since_full >= 20:     # and at least once a second, for the hidden stars
                self._pan_px, self._since_full = px, 0
                self.update()
                return
            covers = self._covered()
            for l, t, r, b in before + self.drift.rects():
                for cl, ct, cr, cb in covers:
                    if l >= cl and t >= ct and r <= cr and b <= cb:
                        break                              # hidden behind a panel
                else:
                    self.update(l, t, r - l, b - t)

    def paintEvent(self, e):
        name = theme_name()
        w, h = self.width(), self.height()
        if self.moving:
            pad = SpaceDrift.PAN
            if self._pm is None or self._pm.width() != w + 2 * pad or self._pm.height() != h + 2 * pad:
                self._pm = render_backdrop(name, w + 2 * pad, h + 2 * pad, moving=True)
                self.drift = SpaceDrift(w, h)
            p = QPainter(self)
            ox, oy = self.drift.pan()
            dpr = self.devicePixelRatioF()
            ox, oy = round(ox * dpr) / dpr, round(oy * dpr) / dpr          # whole pixels: crisp, and fewer redraws
            p.drawPixmap(QPointF(-pad + ox, -pad + oy), self._pm)
            p.setRenderHint(QPainter.Antialiasing)
            self.drift.paint(p, e.rect())
            return
        if self._pm is None or self._pm.size() != self.size():
            self._pm = render_backdrop(name, w, h)
        p = QPainter(self)
        if self._pm is None:
            p.fillRect(self.rect(), QColor(C["Bg"]))
        else:
            p.drawPixmap(0, 0, self._pm)


class Sparks:
    """Space-look visualizer, after the old iTunes visualizer (Robert Hodgin's Magnetosphere): six invisible
    charges drift around the panel, half pulling and half pushing, each listening to a slice of the spectrum.
    About 200 glowing particles orbit them and leave fading light trails. The trails live in an image that
    fades a little every frame and gets the particles added on top (additive light, so overlaps glow).
    Louder music makes the charges circle a little faster and pull a little harder, so it livens up with the
    track without changing its look."""

    COUNT = 280

    def __init__(self, w, h, dpr, bands):
        self.w, self.h, self.size, self.bands = w, h, (w, h, dpr), bands
        r = random.Random(11)
        self.nodes = [dict(b0=i * bands // 6, b1=(i + 1) * bands // 6, sign=1 if i % 2 == 0 else -1,
                           ax=r.uniform(0.25, 0.42), ay=r.uniform(0.18, 0.32), fx=r.uniform(0.004, 0.009),
                           fy=r.uniform(0.005, 0.011), ph=r.uniform(0, 6.28), x=0.0, y=0.0, s=0.0)
                      for i in range(6)]
        self.parts = [[r.uniform(0, w), r.uniform(0, h), r.uniform(-0.3, 0.3), r.uniform(-0.3, 0.3), i % bands,
                       r.uniform(0.6, 1.0)] for i in range(self.COUNT)]
        self.buf = QImage(max(1, int(w * dpr)), max(1, int(h * dpr)), QImage.Format_ARGB32_Premultiplied)
        self.buf.setDevicePixelRatio(dpr)
        self.buf.fill(Qt.transparent)
        self.dpr = dpr
        self.sprites = {}
        self.phase = 0.0

    def sprite(self, i):
        """Soft glow dot for band i, cyan (bass) -> violet -> pink (highs); drawn once, stamped every frame."""
        if i not in self.sprites:
            t = i / max(1, self.bands - 1)
            a, b = (QColor("#7CE3F2"), QColor("#9C8CFF")) if t < 0.5 else (QColor("#9C8CFF"), QColor("#FF9BE0"))
            u = t / 0.5 if t < 0.5 else (t - 0.5) / 0.5
            c = QColor.fromRgbF(a.redF() + (b.redF() - a.redF()) * u, a.greenF() + (b.greenF() - a.greenF()) * u,
                                a.blueF() + (b.blueF() - a.blueF()) * u)
            c = QColor.fromHsvF(c.hsvHueF(), min(1.0, c.hsvSaturationF() * 1.35), c.valueF() * 0.9)
            pm = QPixmap(32, 32)
            pm.fill(Qt.transparent)
            q = QPainter(pm)
            rg = QRadialGradient(16, 16, 16)
            c0 = QColor(c)
            rg.setColorAt(0, c0)
            c1 = QColor(c)
            c1.setAlpha(120)
            rg.setColorAt(0.25, c1)
            c2 = QColor(c)
            c2.setAlpha(0)
            rg.setColorAt(1, c2)
            q.fillRect(0, 0, 32, 32, rg)
            q.end()
            self.sprites[i] = pm
        return self.sprites[i]

    def step(self, lv, beat, t):
        W, H = self.w, self.h
        energy = sum(lv) / max(1, len(lv))
        self.phase += 1.0 + 1.4 * energy                       # a bit faster when the music is busy
        for i, n in enumerate(self.nodes):
            n["x"] = W / 2 + math.sin(self.phase * n["fx"] + n["ph"]) * W * n["ax"]
            n["y"] = H / 2 + math.cos(self.phase * n["fy"] + n["ph"] * 1.3) * H * n["ay"]
            seg = lv[n["b0"]:n["b1"]] or [0.0]
            v = sum(seg) / len(seg)
            n["s"] = 0.15 + 1.9 * v * v + 1.0 * beat * (1 if i < 2 else 0.3)
        nodes = [(n["x"], n["y"], n["sign"] * n["s"] * 9.0) for n in self.nodes]
        for p in self.parts:
            x, y, vx, vy = p[0], p[1], p[2], p[3]
            ax = ay = 0.0
            for nx, ny, k in nodes:
                dx, dy = nx - x, ny - y
                d2 = dx * dx + dy * dy + 60.0
                f = k / (d2 * math.sqrt(d2))
                ax += f * (dx * 6 - dy * 3.5)          # pull / push plus a sideways swirl -> orbits
                ay += f * (dy * 6 + dx * 3.5)
            if x < 22:                                 # soft walls near the edges
                ax += (22 - x) * 0.012
            elif x > W - 22:
                ax -= (x - (W - 22)) * 0.012
            if y < 14:
                ay += (14 - y) * 0.02
            elif y > H - 14:
                ay -= (y - (H - 14)) * 0.02
            vx, vy = (vx + ax) * 0.94, (vy + ay) * 0.94
            cap = 3.0 + 1.5 * energy
            sp = math.hypot(vx, vy)
            if sp > cap:
                vx, vy = vx * cap / sp, vy * cap / sp
            p[0], p[1], p[2], p[3] = min(W - 2, max(2, x + vx)), min(H - 2, max(2, y + vy)), vx, vy
        q = QPainter(self.buf)
        q.setRenderHint(QPainter.SmoothPixmapTransform)
        q.setCompositionMode(QPainter.CompositionMode_DestinationIn)      # trails fade a little every frame
        q.fillRect(QRectF(0, 0, W, H), QColor(0, 0, 0, 200))
        q.setCompositionMode(QPainter.CompositionMode_Plus)
        glow = self.sprite(self.bands // 2)
        for n in self.nodes:                                              # faint light where the charges are
            q.setOpacity(min(1.0, 0.08 + 0.22 * n["s"]) * 0.35)
            r = 10 + 10 * n["s"]
            q.drawPixmap(QRectF(n["x"] - r, n["y"] - r, 2 * r, 2 * r), glow, QRectF(0, 0, 32, 32))
        for x, y, vx, vy, b, wgt in self.parts:
            v = lv[b] if b < len(lv) else 0.0
            r = 0.8 + 1.8 * v + 0.4 * math.hypot(vx, vy)
            q.setOpacity(min(1.0, 0.18 + 0.55 * v) * wgt)
            q.drawPixmap(QRectF(x - r, y - r, 2 * r, 2 * r), self.sprite(b), QRectF(0, 0, 32, 32))
        q.end()


BIG_RES = 1.0          # resolution of the Now Playing particle trails (x the window scale, max): soft glow,
                       # so 1.0 looks the same on Retina and costs a quarter of the pixels of 2.0


class Visualizer(QWidget):
    """Small animated panel in the sidebar that moves with the music, styled per look."""

    BARS = 18

    def __init__(self, source, big=False, follow=None):
        """source() -> (mono samples of what is audible right now, gain) or (None, 0).
        big: the full-size version behind the Now Playing screen (no panel, fills its space). follow: another
        Visualizer whose analysis to reuse, so the sound isn't analysed twice."""
        super().__init__()
        from .analysis import Spectrum
        self.source = source
        self.big, self.follow = big, follow
        self.under = None         # big: () -> (pixmap, offset) of what is behind it, drawn here so Qt needn't
                                  # redraw the widgets underneath 30 times a second
        self.spec = Spectrum(self.BARS)
        self.levels = [0.0] * self.BARS
        self.peaks = [0.0] * self.BARS
        self.t = 0
        self.rnd = random.Random(3)
        self.drops = [[self.rnd.uniform(0, 1), self.rnd.uniform(0, 1), self.rnd.uniform(0.5, 1)] for _ in range(26)]
        self.sparks = []
        self.sparks_sim = None      # Space look: Magnetosphere-style particles (see Sparks)
        self.beat = 0.0
        self.playing = False
        if not big:
            self.setFixedHeight(96)
        else:
            self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.timer.start(33)

    def event(self, e):
        r = super().event(e)
        # the style sheet clears "solid" when it styles the widget: set it again (big one, background drawn here)
        if self.under is not None and e.type() in (QEvent.Polish, QEvent.Show) and \
                not self.testAttribute(Qt.WA_OpaquePaintEvent):
            self.setAttribute(Qt.WA_OpaquePaintEvent)
        return r

    def _tick(self):
        w = self.window()
        if not self.isVisible() or (w and w.isMinimized()):
            return
        self.t += 1
        f = self.follow
        if f is not None and f.isVisible():
            self.levels, self.peaks, self.beat, self.playing = list(f.levels), list(f.peaks), f.beat, f.playing
        else:
            samples, gain = self.source() if self.source else (None, 0.0)
            self.levels = list(self.spec.analyse(samples, gain))
            self.peaks = list(self.spec.peaks)
            self.beat = self.spec.beat
            self.playing = bool(samples) and gain > 0
        if theme_name() == "y2k" and self.beat > 0.99:               # sparkles pop on the beat
            for _ in range(3):
                self.sparks.append([self.rnd.uniform(0, 1), self.rnd.uniform(0, 1), 1.0])
        self.sparks = [[x, y, a - 0.06] for x, y, a in self.sparks if a > 0.06]
        if theme_name() == "space":
            idle = not self.playing and not any(v > 0.02 for v in self.levels)
            lv = self.levels if not idle else [0.05 + 0.04 * math.sin(self.t / 11 + i / 2) for i in range(self.BARS)]
            dpr = self.devicePixelRatioF()
            # the big one runs the same little simulation (~420 px wide) drawn larger: same motion, bigger glow
            k = max(1.0, self.width() / 420) if self.big else 1.0
            size = (self.width() / k, self.height() / k, dpr * k if not self.big else k * min(dpr, BIG_RES))
            if self.sparks_sim is None or self.sparks_sim.size != size:
                self.sparks_sim = Sparks(size[0], size[1], size[2], self.BARS)
            self.sparks_sim.step(lv, self.beat if not idle else 0.0, self.t)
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
        if self.big:
            if self.under:
                pm, off = self.under()
                if pm is not None:
                    p.drawPixmap(-off, pm)
            self._paint_big(p, w, h, name, lv, beat)
        elif name == "space":
            path = QPainterPath()
            path.addRoundedRect(QRectF(0.5, 0.5, w - 1, h - 1), 14, 14)
            g = QLinearGradient(0, 0, 0, h)
            g.setColorAt(0, _c("#0B1232", 215))
            g.setColorAt(1, _c("#140F33", 215))
            p.fillPath(path, g)
            p.save()
            p.setClipPath(path)
            if self.sparks_sim:
                p.drawImage(QRectF(0, 0, w, h), self.sparks_sim.buf)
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

    def _paint_big(self, p, w, h, name, lv, beat):
        """Now Playing: Space = the particles filling the screen; Y2K = big soft glossy bars along the bottom
        with sparkles on the beat."""
        if name == "space":
            if self.sparks_sim:
                p.setRenderHint(QPainter.SmoothPixmapTransform)
                p.drawImage(QRectF(0, 0, w, h), self.sparks_sim.buf)
            return
        n = self.BARS
        gap = max(4.0, w / n * 0.18)
        bw = (w - gap * (n + 1)) / n
        cols = ["#FF6FD8", "#FF9BEA", "#B48CFF", "#7FB2FF", "#5ED6FF", "#7DF0C8"]
        for i, v in enumerate(lv):
            bh = 10 + v * h * 0.42
            r = QRectF(gap + i * (bw + gap), h - bh, bw, bh + 12)
            c0 = _c(cols[i * len(cols) // n])
            g = QLinearGradient(r.topLeft(), r.bottomLeft())
            g.setColorAt(0, _c("#FFFFFF", 150))
            g.setColorAt(0.2, _c(c0.name(), 120))
            g.setColorAt(1, _c(c0.name(), 25))
            pp = QPainterPath()
            pp.addRoundedRect(r, min(14, bw / 2), min(14, bw / 2))
            p.fillPath(pp, g)
        for x, y, a in self.sparks:
            _star(p, 20 + x * (w - 40), 20 + y * (h * 0.7), 14 * a + 4, _c("#FFFFFF", int(230 * a)))
