"""The welcome screen on the first start (and once after updating to 3.3): pick the look, where your music folder
goes (an external drive is fine), and a pointer to the Guide."""

from pathlib import Path

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QCheckBox, QDialog, QFileDialog, QHBoxLayout, QStackedWidget, QVBoxLayout, QWidget

from .theme import THEMES, theme_name, to_qcolor
from .widgets import ElidedLabel, button, hbox, label


class LookTile(QWidget):
    """A small drawing of a look (its colors, a panel, a button) you click to pick."""
    clicked = Signal(str)

    def __init__(self, key):
        super().__init__()
        self.key, self.on = key, False
        self.setFixedSize(250, 170)
        self.setCursor(Qt.PointingHandCursor)

    def mousePressEvent(self, e):
        self.clicked.emit(self.key)

    def paintEvent(self, e):
        c = THEMES[self.key]["colors"]
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(3, 3, -3, -3)
        path = QPainterPath()
        path.addRoundedRect(r, 14, 14)
        g = QLinearGradient(r.topLeft(), r.bottomRight())
        g.setColorAt(0, to_qcolor(c["Bg"]))
        g.setColorAt(1, to_qcolor(c["Side"]).darker(110) if self.key == "space" else to_qcolor("#FFFFFF"))
        p.fillPath(path, g)
        if self.key == "space":                 # a few stars
            p.setPen(Qt.NoPen)
            for i, (x, y) in enumerate(((30, 30), (200, 22), (150, 58), (62, 120), (222, 140), (110, 18))):
                p.setBrush(QColor(255, 255, 255, 120 + 20 * (i % 3)))
                p.drawEllipse(QRectF(r.x() + x, r.y() + y, 2.2, 2.2))
        side = QRectF(r.x() + 10, r.y() + 12, 52, r.height() - 24)
        p.setPen(QPen(to_qcolor(c["Border"]), 1))
        p.setBrush(to_qcolor(c["SideBg"]))
        p.drawRoundedRect(side, 8, 8)
        card = QRectF(r.x() + 72, r.y() + 12, r.width() - 84, r.height() - 52)
        p.setBrush(to_qcolor(c["CardBg"]))
        p.drawRoundedRect(card, 10, 10)
        for i in range(3):
            p.setPen(Qt.NoPen)
            p.setBrush(to_qcolor(c["Sub"] if i else c["Text"]))
            p.drawRoundedRect(QRectF(card.x() + 12, card.y() + 14 + i * 16, card.width() * (0.7 - i * 0.15), 6), 3, 3)
        btn = QRectF(r.x() + 72, r.bottom() - 32, 86, 22)
        bg = QLinearGradient(btn.topLeft(), btn.bottomRight())
        bg.setColorAt(0, to_qcolor(c["Accent"]))
        bg.setColorAt(1, to_qcolor(c["Hot"]))
        p.setBrush(bg)
        p.drawRoundedRect(btn, 11, 11)
        p.setPen(to_qcolor(c["Text"]))
        f = QFont()
        f.setPixelSize(12)
        f.setBold(True)
        p.setFont(f)
        p.drawText(QRectF(r.x() + 168, r.bottom() - 34, 80, 26), Qt.AlignVCenter,
                   "Dark" if self.key == "space" else "Light")
        p.setPen(QPen(to_qcolor(c["Accent"]) if self.on else QColor(128, 128, 128, 90), 3 if self.on else 1))
        p.setBrush(Qt.NoBrush)
        p.drawPath(path)


class Welcome(QDialog):
    def __init__(self, win, others=0):
        super().__init__(win)
        self.win = win
        self.look = theme_name()
        self.root = Path(str(win.mf.root))
        self.copy_in = False
        self.setWindowTitle("Welcome")
        self.resize(640, 470)
        v = QVBoxLayout(self)
        v.setContentsMargins(26, 22, 26, 18)
        v.setSpacing(12)
        self.pages = QStackedWidget()
        v.addWidget(self.pages, 1)

        # 1 - the look
        p1 = QWidget()
        l1 = QVBoxLayout(p1)
        l1.setContentsMargins(0, 0, 0, 0)
        l1.setSpacing(12)
        l1.addWidget(label("Welcome to Ultimate DJ Downloader", "title"))
        l1.addWidget(label("Paste a link (YouTube, SoundCloud, Spotify, TIDAL...) or type a song or album, and the "
                           "app finds the best file it can - on Soulseek, YouTube Music or the site itself - tags it, "
                           "and files it in your music folder. First: which look do you like?", "subtitle", wrap=True))
        self.tiles = {k: LookTile(k) for k in ("space", "y2k")}
        row = QHBoxLayout()
        row.addStretch(1)
        for k, t in self.tiles.items():
            col = QVBoxLayout()
            col.addWidget(t)
            col.addWidget(label(THEMES[k]["label"] + ("  (dark)" if k == "space" else "  (light)"), "semi"),
                          alignment=Qt.AlignHCenter)
            row.addLayout(col)
            t.clicked.connect(self.pick_look)
        row.addStretch(1)
        l1.addLayout(row)
        l1.addWidget(label("You can switch any time with the LIGHT / DARK button at the top.", "small"))
        l1.addStretch(1)
        self.pages.addWidget(p1)

        # 2 - the music folder
        p2 = QWidget()
        l2 = QVBoxLayout(p2)
        l2.setContentsMargins(0, 0, 0, 0)
        l2.setSpacing(10)
        l2.addWidget(label("Your music folder", "title"))
        l2.addWidget(label("Every song you download goes here, sorted by artist and album - one copy per song, the best "
                           "quality you have. Back up this one folder and you have everything.", "subtitle", wrap=True))
        self.l_root = ElidedLabel(str(self.root), "semi")
        b_change = button("Change...", w=104, h=32)
        b_change.clicked.connect(self.change_root)
        l2.addLayout(hbox(self.l_root, b_change))
        l2.addWidget(label("An external drive is fine - when it isn't plugged in, the app tells you instead of "
                           "downloading somewhere else.", "small", wrap=True))
        l2.addWidget(label("Inside it:\n"
                           "  Archive  -  your songs: Artist / Album / 01 Title\n"
                           "  DJ copies  -  MP3 320 copies for rekordbox / rbxport, made when you export (they never "
                           "change, so your cue points stay)\n"
                           "  App data  -  your playlists and settings, so they're in the backup too",
                           "small", wrap=True))
        self.cb_copy = QCheckBox(f"Copy in the {others} songs the Library shows from your other folders (the originals "
                                 "stay where they are)")
        self.cb_copy.setVisible(others > 0)
        l2.addWidget(self.cb_copy)
        l2.addStretch(1)
        self.pages.addWidget(p2)

        # 3 - the Guide
        p3 = QWidget()
        l3 = QVBoxLayout(p3)
        l3.setContentsMargins(0, 0, 0, 0)
        l3.setSpacing(10)
        l3.addWidget(label("You're set", "title"))
        l3.addWidget(label(
            "A few things worth knowing:\n\n"
            "  \u2022  Soulseek has the best files (FLAC / 320 kbps). The app makes a Soulseek account for you.\n"
            "  \u2022  YouTube gives 128 kbps - fine for listening; for big speakers prefer Soulseek.\n"
            "  \u2022  On a VPN, YouTube may say 'confirm you're not a bot': turn the VPN off, or pick a browser "
            "under YouTube login (any Google account works).\n"
            "  \u2022  Downloaded playlists show up in the Library, with an Update button for new songs.\n\n"
            "The Guide (in the sidebar) explains all of it, and the small ? buttons next to settings open it.",
            "subtitle", wrap=True))
        self.b_guide = button("Open the Guide", w=150, h=34)
        self.b_guide.clicked.connect(lambda: (setattr(self, "open_guide", True), self.finish()))
        l3.addLayout(hbox(self.b_guide, "stretch"))
        l3.addStretch(1)
        self.pages.addWidget(p3)
        self.open_guide = False

        self.b_back, self.b_next = button("Back", w=90, h=36), button("Next", "primary", 120, 36)
        self.dots = label("", "small")
        v.addLayout(hbox(self.dots, "stretch", self.b_back, self.b_next))
        self.b_back.clicked.connect(lambda: self.go(-1))
        self.b_next.clicked.connect(lambda: self.go(1))
        self.pick_look(self.look)
        self.go(0)

    def pick_look(self, key):
        self.look = key
        for k, t in self.tiles.items():
            t.on = k == key
            t.update()

    def change_root(self):
        d = QFileDialog.getExistingDirectory(self, "Where should your music folder be?", str(self.root.parent))
        if d:
            d = Path(d)
            self.root = d if d.name == "Ultimate DJ" or (d / "Archive").is_dir() or not any(d.iterdir()) \
                else d / "Ultimate DJ"
            self.l_root.setText(str(self.root))

    def go(self, step):
        i = max(0, min(self.pages.count() - 1, self.pages.currentIndex() + step))
        if step > 0 and self.pages.currentIndex() == self.pages.count() - 1:
            self.finish()
            return
        self.pages.setCurrentIndex(i)
        self.b_back.setVisible(i > 0)
        self.b_next.setText("Start" if i == self.pages.count() - 1 else "Next")
        self.dots.setText("  ".join("\u25cf" if k == i else "\u25cb" for k in range(self.pages.count())))

    def finish(self):
        self.copy_in = self.cb_copy.isChecked() and self.cb_copy.isVisible()
        self.accept()
