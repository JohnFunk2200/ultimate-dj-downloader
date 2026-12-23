"""The welcome screen on the first start: pick the look, what happens to your music (keep a library in one music
folder, or just download to a folder / zip), and a pointer to the Guide."""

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
        self.resize(700, 520)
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

        # 2 - keep a library, or just download
        p2 = QWidget()
        l2 = QVBoxLayout(p2)
        l2.setContentsMargins(0, 0, 0, 0)
        l2.setSpacing(10)
        l2.addWidget(label("What should happen to your music?", "title"))
        l2.addWidget(label("Either way you paste links or search, see what will be found first, and get the best "
                           "file there is. You can change this later in Settings, or for one download.", "subtitle",
                           wrap=True))
        self.mode = "library"
        self.b_lib = button("Keep a library\nSongs are sorted into one music folder (Artist / Album), one best copy "
                            "each.\nDownloaded playlists stay playlists, with Update. DJ copies for rekordbox / USB.",
                            "chip", h=None)
        self.b_dl = button("Just download\nFiles go to a folder you pick - or a zip per playlist - named and "
                           "tagged.\nNothing is moved or renamed later; keep your own way of sorting.", "chip", h=None)
        for b, k in ((self.b_lib, "library"), (self.b_dl, "download")):
            b.setCheckable(True)
            b.setMinimumHeight(92)
            b.setStyleSheet("text-align: left; padding: 10px 14px;")
            b.clicked.connect(lambda _=False, k=k: self.pick_mode(k))
        l2.addLayout(hbox(self.b_lib, self.b_dl, spacing=12))
        self.mode_stack = QStackedWidget()
        # library: the music folder
        a = QWidget()
        la = QVBoxLayout(a)
        la.setContentsMargins(0, 4, 0, 0)
        la.setSpacing(8)
        self.l_root = ElidedLabel(str(self.root), "semi")
        b_change = button("Change...", w=104, h=32)
        b_change.clicked.connect(self.change_root)
        la.addLayout(hbox(label("Music folder:", "small"), self.l_root, b_change))
        la.addWidget(label("An external drive is fine - when it isn't plugged in, the app tells you instead of "
                           "downloading somewhere else. Inside: Archive (your songs), DJ copies (MP3 320 for "
                           "rekordbox / rbxport, made once so cue points stay) and App data (your playlists).",
                           "small", wrap=True))
        self.cb_copy = QCheckBox(f"Copy in the {others} songs the Library shows from your other folders (the originals "
                                 "stay where they are)")
        self.cb_copy.setVisible(others > 0)
        la.addWidget(self.cb_copy)
        la.addStretch(1)
        self.mode_stack.addWidget(a)
        # just download: where, folder or zip, and your own music (only read)
        b = QWidget()
        lb = QVBoxLayout(b)
        lb.setContentsMargins(0, 4, 0, 0)
        lb.setSpacing(8)
        from .paths import downloads_dir
        self.save_to = Path(win.prefs.get("SaveTo") or downloads_dir())
        self.l_save = ElidedLabel(str(self.save_to), "semi")
        b_save = button("Change...", w=104, h=32)
        b_save.clicked.connect(self.change_save)
        lb.addLayout(hbox(label("Save to:", "small"), self.l_save, b_save))
        self.cb_zip = QCheckBox("Make a zip of each playlist / album (instead of a folder)")
        lb.addWidget(self.cb_zip)
        self.folders = list(win.prefs.get("LibraryFolders") or [])
        self.l_folders = label("", "small", wrap=True)
        b_add = button("Add a folder...", w=130, h=32)
        b_add.clicked.connect(self.add_folder)
        lb.addLayout(hbox(self.l_folders, 1, b_add))
        lb.addWidget(label("Your music folders are only read, never changed: downloads skip the songs that are in "
                           "them, and the player plays them.", "small", wrap=True))
        lb.addStretch(1)
        self.mode_stack.addWidget(b)
        l2.addWidget(self.mode_stack, 1)
        self.pages.addWidget(p2)
        self.show_folders()
        self.pick_mode("download" if win.prefs.get("Mode") == "download" else "library")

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
            "  \u2022  A pasted playlist is checked while you look at it: Ready, Needs a look, Not found, You have.\n"
            "  \u2022  Everything you download is listed under Downloaded, with Get new songs for playlists.\n\n"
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

    def pick_mode(self, k):
        self.mode = k
        self.b_lib.setChecked(k == "library")
        self.b_dl.setChecked(k == "download")
        self.mode_stack.setCurrentIndex(0 if k == "library" else 1)

    def change_save(self):
        d = QFileDialog.getExistingDirectory(self, "Where should downloads go?", str(self.save_to))
        if d:
            self.save_to = Path(d)
            self.l_save.setText(str(self.save_to))

    def add_folder(self):
        d = QFileDialog.getExistingDirectory(self, "A folder with music you already have (only read)", str(Path.home()))
        if d and str(Path(d)) not in self.folders:
            self.folders.append(str(Path(d)))
            self.show_folders()

    def show_folders(self):
        self.l_folders.setText("Your music: " + (", ".join(Path(f).name or f for f in self.folders) if self.folders
                                                 else "none yet (optional)"))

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
        self.copy_in = self.cb_copy.isChecked() and self.cb_copy.isVisible() and self.mode == "library"
        self.as_zip = self.cb_zip.isChecked()
        self.accept()
