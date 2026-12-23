"""The pages around the Library and Find: Downloaded (the history of every download), Settings, the Downloads
panel next to Find and Find's start screen."""

import sys
from pathlib import Path

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QPainter, QPainterPath
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QScrollArea, QVBoxLayout, QWidget

from . import history as H
from .theme import light, qc
from .widgets import ElidedLabel, button, card, check, hbox, label, line_edit, progress, set_progress

IS_MAC = sys.platform == "darwin"
FINDER = "Finder" if IS_MAC else "Explorer" if sys.platform == "win32" else "folder"
SERVICE = {"sp": ("Spotify", "#1ED760"), "td": ("TIDAL", "#7CE3F2"), "sc": ("SoundCloud", "#FF8A3D"),
           "yt": ("YouTube", "#FF5A6E")}


def reveal(path):
    """Show a file (selected) or a folder in Finder / Explorer."""
    import subprocess
    p = Path(path or "")
    if not p.exists():
        p = p.parent
        if not p.exists():
            return
    if sys.platform == "win32":
        subprocess.Popen(["explorer", "/select,", str(p)] if p.is_file() else ["explorer", str(p)])
    elif IS_MAC:
        subprocess.Popen(["open", "-R", str(p)] if p.is_file() else ["open", str(p)])
    else:
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(p if p.is_dir() else p.parent)))


def css_label(lb, px=None, color=None, bold=False):
    parts = []
    if px:
        parts.append(f"font-size: {px}px;")
    if color:
        parts.append(f"color: {qc(color).name() if not color.startswith('#') else color};")
    if bold:
        parts.append("font-weight: 600;")
    lb.setStyleSheet(" ".join(parts))
    return lb


def small_button(text, kind="secondary", w=None):
    return button(text, kind, w=w, h=28)


class Cover(QWidget):
    """A small cover for a download row: the first song's art, or a soft gradient with the service's color."""

    def __init__(self, size=56):
        super().__init__()
        self.setFixedSize(size, size)
        self.img, self.tint = None, "#7CE3F2"

    def set(self, img, tint):
        self.img, self.tint = img, tint
        self.update()

    def paintEvent(self, e):
        from .listening import draw_cover
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = self.rect().adjusted(0, 0, -1, -1)
        if self.img is not None:
            draw_cover(p, r, self.img, 8)
            return
        from PySide6.QtGui import QLinearGradient
        g = QLinearGradient(r.topLeft(), r.bottomRight())
        c = QColor(self.tint)
        g.setColorAt(0, c)
        g.setColorAt(1, QColor("#1A1F4A") if not light() else QColor("#C9D9FF"))
        path = QPainterPath()
        path.addRoundedRect(r, 8, 8)
        p.fillPath(path, g)


# ---------------------------------------------------------------------------- Downloaded
class DownloadRow(QFrame):
    def __init__(self, page, e):
        super().__init__()
        self.page, self.e = page, e
        self.setObjectName("card")
        self.setCursor(Qt.PointingHandCursor)
        h = QHBoxLayout(self)
        h.setContentsMargins(12, 10, 12, 10)
        h.setSpacing(14)
        self.cover = Cover(56)
        h.addWidget(self.cover)
        v = QVBoxLayout()
        v.setSpacing(2)
        svc, tint = SERVICE.get(e.get("service"), ("", "#7CE3F2"))
        kind = e.get("kind") or ""
        top = QHBoxLayout()
        top.setSpacing(8)
        self.title = ElidedLabel(e.get("name") or kind or "Download")
        css_label(self.title, 15)
        top.addWidget(self.title, 1)
        when = css_label(QLabel(f"{kind}  \u00b7  {H.when_text(e.get('when'))}"), 12, "Sub")
        top.addWidget(when)
        v.addLayout(top)
        self.where = ElidedLabel(self.where_text())
        css_label(self.where, 12, "Sub")
        v.addWidget(self.where)
        self.what = ElidedLabel(H.summary(e))
        n = H.counts(e)
        bad = n.get("missing") or n.get("failed") or n.get("fake")
        css_label(self.what, 12, "Warn" if bad else "Success")
        v.addWidget(self.what)
        h.addLayout(v, 1)
        self.buttons = QHBoxLayout()
        self.buttons.setSpacing(8)
        for text, fn in page.actions(e):
            b = small_button(text)
            b.clicked.connect(fn)
            self.buttons.addWidget(b)
        h.addLayout(self.buttons)
        self.cover.set(page.cover_image(e), tint)

    def where_text(self):
        e = self.e
        d = e.get("dest")
        if d == "library":
            if e.get("pid"):
                pl = self.page.lv.playlists.get(e["pid"])
                return f"Into your Library as the playlist \u201c{pl['name']}\u201d" if pl else "Into your Library"
            return "Into your Library" + (" (album)" if e.get("album") else "")
        if d == "zip":
            return f"A zip \u00b7 {short_path(e.get('where'))} \u00b7 not in your Library" if self.page.win.library_mode() \
                else f"A zip \u00b7 {short_path(e.get('where'))}"
        if d == "video":
            return f"Video \u00b7 {short_path(e.get('where'))}"
        return f"A folder \u00b7 {short_path(e.get('where'))}"

    def set_selected(self, on):
        self.setStyleSheet(f"QFrame#card {{ border: 1px solid {qc('Accent').name()}; }}" if on else "")

    def mousePressEvent(self, ev):
        if ev.button() == Qt.LeftButton:
            self.page.select(self.e["id"])


def short_path(p):
    p = str(p or "")
    home = str(Path.home())
    return ("~" + p[len(home):]) if p.startswith(home) else p


class WhatHappened(QFrame):
    """The songs of one download and what happened to each."""

    def __init__(self, page):
        super().__init__()
        self.page = page
        self.setObjectName("card")
        self.setFixedWidth(320)
        v = QVBoxLayout(self)
        v.setContentsMargins(14, 12, 14, 12)
        v.setSpacing(6)
        self.cap = label("", "caption")
        v.addWidget(self.cap)
        self.list = QVBoxLayout()
        self.list.setSpacing(2)
        box = QWidget()
        box.setLayout(self.list)
        sc = QScrollArea()
        sc.setWidgetResizable(True)
        sc.setFrameShape(QFrame.NoFrame)
        sc.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        sc.setWidget(box)
        v.addWidget(sc, 1)
        self.note = label("", "small", wrap=True)
        v.addWidget(self.note)
        self.b_close = small_button("Close", "ghost")
        self.b_close.clicked.connect(lambda: self.hide())
        v.addLayout(hbox("stretch", self.b_close))

    def show_entry(self, e):
        while self.list.count():
            it = self.list.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        self.cap.setText(("What happened \u00b7 " + (e.get("name") or ""))[:60])
        for i, s in enumerate(e.get("songs") or [], 1):
            text, color = H.WHAT.get(s.get("w"), (s.get("w") or "", "Sub"))
            detail = s.get("d") or ""
            if s.get("w") in ("new", "done") and s.get("q"):
                detail = detail or s["q"]
            row = QWidget()
            g = QHBoxLayout(row)
            g.setContentsMargins(0, 3, 0, 3)
            g.setSpacing(8)
            n = css_label(QLabel(str(i)), 11, "Muted")
            n.setFixedWidth(22)
            n.setAlignment(Qt.AlignRight | Qt.AlignTop)
            g.addWidget(n)
            col = QVBoxLayout()
            col.setSpacing(0)
            t = ElidedLabel(s.get("t") or "")
            css_label(t, 13)
            if s.get("p"):
                t.setToolTip(s["p"])
            col.addWidget(t)
            col.addWidget(css_label(ElidedLabel(text + (f": {detail}" if detail else "")), 11, color))
            g.addLayout(col, 1)
            self.list.addWidget(row)
        self.list.addStretch(1)
        n = H.counts(e)
        notes = []
        if n.get("upgraded"):
            notes.append("The old copies went to the Trash. Your DJ copies and playlists now point at the better files.")
        if n.get("missing"):
            notes.append("Not found: try Get new songs (it tries them again), or search for them in Find.")
        if n.get("look") or n.get("fake"):
            notes.append("'Check it': the file's real quality or length looked off - listen before you play it out.")
        self.note.setText("\n".join(notes))
        self.note.setVisible(bool(notes))
        self.show()


class HistoryPage(QWidget):
    """Library > Downloaded: one row per download, newest first."""

    def __init__(self, lv):
        super().__init__()
        self.lv, self.win = lv, lv.win
        self.rows = {}
        self.sel = None
        self.limit = 60
        v = QVBoxLayout(self)
        v.setContentsMargins(18, 16, 18, 8)
        v.setSpacing(10)
        self.title = css_label(QLabel("Downloaded"), 26, bold=True)
        self.sub = css_label(QLabel(""), 12, "Sub")
        self.filter = line_edit("", "Filter")
        self.filter.setFixedWidth(200)
        self.filter.textChanged.connect(lambda *_: self.refresh())
        v.addLayout(hbox(self.title, 12, self.sub, "stretch", self.filter))
        body = QHBoxLayout()
        body.setSpacing(16)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.box = QWidget()
        self.box_l = QVBoxLayout(self.box)
        self.box_l.setContentsMargins(0, 0, 6, 0)
        self.box_l.setSpacing(8)
        self.scroll.setWidget(self.box)
        body.addWidget(self.scroll, 1)
        self.detail = WhatHappened(self)
        self.detail.hide()
        body.addWidget(self.detail)
        v.addLayout(body, 1)

    # ---- data
    def entries(self):
        q = self.filter.text().strip().lower()
        out = []
        for e in self.win.history.items:
            if q and q not in " ".join([e.get("name") or "", e.get("kind") or "", e.get("url") or "",
                                        " ".join(s.get("t") or "" for s in e.get("songs") or [])]).lower():
                continue
            out.append(e)
        return out

    def cover_image(self, e):
        p = e.get("cover") or ""
        if not p:
            return None
        t = self.lv.coll.by_path.get(p) or {"path": p, "cover": True, "mtime": 0}
        return self.lv.covers.image(t)

    def actions(self, e):
        """The buttons on one row."""
        win = self.win
        out = []
        d = e.get("dest")
        url = e.get("url") or ""
        relinkable = url.startswith("http") and e.get("service") in ("sp", "td", "sc", "yt") and \
            e.get("kind") not in ("YouTube video", "SoundCloud track", "Spotify song", "TIDAL song")
        if d == "library":
            pl = self.lv.playlists.get(e.get("pid")) if e.get("pid") else None
            if pl and pl.get("source"):
                out.append(("Get new songs", lambda: win.update_playlist(pl["id"])))
            elif relinkable:
                out.append(("Get new songs", lambda: win.get_again(e)))
            if pl:
                out.append(("Open playlist", lambda: (win.show_page("lib"), self.lv.open_playlist(pl["id"]))))
            else:
                first = next((s.get("p") for s in e.get("songs") or [] if s.get("p") and Path(s["p"]).exists()), "")
                if first:
                    out.append(("Show songs", lambda: self.lv.show_paths(
                        [s["p"] for s in e.get("songs") or [] if s.get("p")], e.get("name") or "Downloaded")))
        else:
            if relinkable:
                out.append(("Get new songs", lambda: win.get_again(e)))
            where = e.get("where") or ""
            if where:
                out.append((f"Show in {FINDER}", lambda: reveal(where)))
            if d == "folder" and win.library_mode() and where and Path(where).is_dir():
                out.append(("Add to Library", lambda: self.lv.lib.bring_in_folder(where)))
        return out[:3]

    # ---- view
    def refresh(self, keep=True):
        while self.box_l.count():
            it = self.box_l.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        self.rows = {}
        es = self.entries()
        self.sub.setText(f"{len(es)} download" + ("s" if len(es) != 1 else "") +
                         " \u00b7 one row per download, newest first \u00b7 the songs themselves are under Artists and Albums"
                         if self.win.library_mode() else f"{len(es)} download" + ("s" if len(es) != 1 else "") +
                         " \u00b7 each link remembers where it went")
        if not es:
            empty = label("Nothing downloaded yet. Paste a link in Find - every download shows up here, with "
                          "where it went and what happened to each song." if not self.filter.text() else
                          "Nothing matches the filter.", "subtitle", wrap=True)
            self.box_l.addWidget(empty)
        group = None
        for e in es[:self.limit]:
            g = H.group_of(e.get("when"))
            if g != group:
                group = g
                cap = label(g.upper(), "caption")
                cap.setContentsMargins(2, 8 if self.box_l.count() else 0, 0, 0)
                self.box_l.addWidget(cap)
            row = DownloadRow(self, e)
            self.rows[e["id"]] = row
            self.box_l.addWidget(row)
        if len(es) > self.limit:
            more = small_button(f"Show {min(60, len(es) - self.limit)} more")
            more.clicked.connect(self.more)
            self.box_l.addWidget(more, 0, Qt.AlignLeft)
        self.box_l.addStretch(1)
        if keep and self.sel in self.rows:
            self.rows[self.sel].set_selected(True)
        elif self.sel and self.sel not in self.rows:
            self.sel = None
            self.detail.hide()

    def more(self):
        self.limit += 60
        self.refresh()

    def select(self, hid):
        e = self.win.history.get(hid)
        if not e:
            return
        if self.sel in self.rows:
            self.rows[self.sel].set_selected(False)
        self.sel = hid
        if hid in self.rows:
            self.rows[hid].set_selected(True)
            self.scroll.ensureWidgetVisible(self.rows[hid])
        self.detail.show_entry(e)

    def covers_ready(self):
        for hid, row in self.rows.items():
            e = self.win.history.get(hid)
            if e and row.cover.img is None:
                img = self.cover_image(e)
                if img is not None:
                    row.cover.set(img, row.cover.tint)


# ---------------------------------------------------------------------------- Downloads panel (next to Find)
class DownloadsPanel(QFrame):
    """What is running and waiting, and the last few finished downloads - for every link, in one place."""

    def __init__(self, win):
        super().__init__()
        self.win = win
        self.setObjectName("card")
        self.setFixedWidth(250)
        v = QVBoxLayout(self)
        v.setContentsMargins(14, 12, 14, 12)
        v.setSpacing(10)
        v.addWidget(label("DOWNLOADS", "caption"))
        self.now = QWidget()
        nl = QVBoxLayout(self.now)
        nl.setContentsMargins(0, 0, 0, 0)
        nl.setSpacing(4)
        self.now_name = ElidedLabel("")
        css_label(self.now_name, 14)
        self.now_text = ElidedLabel("", "small")
        self.now_bar = progress()
        self.now_bar.setFixedHeight(6)
        self.now_go = small_button("Show", "ghost")
        nl.addWidget(self.now_name)
        nl.addWidget(self.now_text)
        nl.addWidget(self.now_bar)
        v.addWidget(self.now)
        self.queue = label("", "small", wrap=True)
        v.addWidget(self.queue)
        self.idle = label("Nothing running. Paste a link up top - what you download shows up here.", "small", wrap=True)
        v.addWidget(self.idle)
        self.recent = QVBoxLayout()
        self.recent.setSpacing(10)
        v.addLayout(self.recent)
        v.addStretch(1)
        self.note = label("After a download every file is checked: real length and real quality. Anything odd "
                          "is marked 'check it' in Downloaded.", "small", wrap=True)
        v.addWidget(self.note)
        self.b_all = small_button("All downloads \u203a", "ghost")
        self.b_all.clicked.connect(lambda: win.show_downloaded())
        v.addLayout(hbox(self.b_all, "stretch"))
        self._sig = None

    def refresh(self):
        w = self.win
        running = w.busy and w.job_ctx in w.ctxs.values()
        self.now.setVisible(bool(running))
        if running:
            c = w.job_ctx
            self.now_name.setText(c.songs_name or w.run.name or c.url.text().strip()[:60] if c.url.text() else "")
            self.now_text.setText(c.status.text())
            set_progress(self.now_bar, c.bar.value() / 10)
        q = [w.page_name(x[0]) + (f": {x[0].songs_name}" if x[0].songs_name else "") for x in w.job_queue
             if x[0] in w.ctxs.values()]
        self.idle.setVisible(not running and not q and not w.history.items)
        self.queue.setText(("Waiting: " + ", ".join(q)) if q else "")
        self.queue.setVisible(bool(q))
        sig = tuple(e.get("id") for e in w.history.items[:3])
        if sig == self._sig:
            return
        self._sig = sig
        while self.recent.count():
            it = self.recent.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        for e in w.history.items[:3]:
            box = QWidget()
            bl = QVBoxLayout(box)
            bl.setContentsMargins(0, 0, 0, 0)
            bl.setSpacing(1)
            t = ElidedLabel(e.get("name") or "")
            css_label(t, 14)
            bl.addWidget(t)
            where = {"library": "in your Library", "zip": f"zip in {Path(e.get('where') or '').parent.name or 'Downloads'}",
                     "folder": f"in {Path(e.get('where') or '').name or 'your folder'}",
                     "video": f"in {Path(e.get('where') or '').name or 'your folder'}"}.get(e.get("dest"), "")
            s = ElidedLabel(f"{e.get('kind') or ''} \u00b7 {where}")
            css_label(s, 12, "Success" if not H.counts(e).get("missing") else "Warn")
            bl.addWidget(s)
            b = button("Show", "link", h=None)
            b.setStyleSheet(f"color: {qc('Accent').name()}; text-align: left; padding: 0;")
            b.clicked.connect(lambda _=False, hid=e["id"]: w.show_downloaded(hid))
            bl.addWidget(b, 0, Qt.AlignLeft)
            self.recent.addWidget(box)


# ---------------------------------------------------------------------------- Find's start screen
class FindHome(QWidget):
    """Nothing pasted yet: what you can do here, and your recent downloads."""

    def __init__(self, win):
        super().__init__()
        self.win = win
        v = QVBoxLayout(self)
        v.setContentsMargins(4, 18, 4, 8)
        v.setSpacing(14)
        self.head = css_label(QLabel("Paste a link, or search for a song or album"), 24, bold=True)
        v.addWidget(self.head)
        self.hint = label("Spotify and TIDAL playlists and albums, SoundCloud sets, YouTube videos and playlists - "
                          "and 1000+ other sites. A playlist is checked while you look at it: you see what will be "
                          "found, and fix what needs a look, before anything is downloaded.", "subtitle", wrap=True)
        v.addWidget(self.hint)
        self.plan = card(margins=(16, 10, 16, 10))
        self.plan_text = label("", wrap=True)
        self.plan_change = button("Settings...", "ghost", w=110, h=32)
        self.plan_change.setToolTip("Settings: keep a library or just download, where downloads go")
        self.plan[1].addLayout(hbox(self.plan_text, 1, self.plan_change))
        self.plan_change.clicked.connect(lambda: win.show_settings())
        v.addWidget(self.plan[0])
        self.cap = label("RECENT DOWNLOADS", "caption")
        v.addWidget(self.cap)
        self.grid = QVBoxLayout()
        self.grid.setSpacing(8)
        v.addLayout(self.grid)
        v.addStretch(1)
        self._sig = None

    def refresh(self):
        w = self.win
        if w.library_mode():
            where = f"into your Library ({short_path(w.mf.root)})"
        else:
            how = "a zip per playlist" if (w.prefs.get("DownloadAs") == "zip") else "one folder per playlist or album"
            where = f"to {short_path(w.prefs.get('SaveTo') or w.sp.dir.text())}, {how}"
        self.plan_text.setText(f"New downloads go {where} \u00b7 Spotify / TIDAL songs from {w.source_chain(w.sp)} "
                               "\u00b7 for one link: Change... next to Download")
        sig = tuple(e.get("id") for e in w.history.items[:5])
        if sig == self._sig:
            return
        self._sig = sig
        while self.grid.count():
            it = self.grid.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        es = w.history.items[:5]
        self.cap.setVisible(bool(es))
        hp = w.libpage.listen.p_history
        for e in es:
            row = DownloadRow(hp, e)
            row.mousePressEvent = lambda ev, hid=e["id"]: w.show_downloaded(hid)
            self.grid.addWidget(row)


# ---------------------------------------------------------------------------- Settings
class SettingsPage(QWidget):
    def __init__(self, win):
        super().__init__()
        self.win = win
        outer = QVBoxLayout(self)
        outer.setContentsMargins(24, 14, 24, 16)
        outer.setSpacing(10)
        outer.addWidget(label("Settings", "title"))
        sc = QScrollArea()
        sc.setWidgetResizable(True)
        sc.setFrameShape(QFrame.NoFrame)
        sc.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        outer.addWidget(sc, 1)
        body = QWidget()
        v = QVBoxLayout(body)
        v.setContentsMargins(0, 0, 8, 0)
        v.setSpacing(12)
        sc.setWidget(body)

        # what happens to your music
        c, cl = card("What happens to your music", margins=(16, 12, 16, 14))
        self.r_lib = button("Keep a library\nSongs are sorted into one music folder (Artist / Album), one best copy "
                            "each.\nDownloaded playlists stay playlists, with Update.", "chip", h=None)
        self.r_dl = button("Just download\nFiles go to a folder you pick - or a zip per playlist - named and tagged.\n"
                           "Nothing is moved or renamed later.", "chip", h=None)
        for r in (self.r_lib, self.r_dl):
            r.setCheckable(True)
            r.setMinimumHeight(74)
            r.setStyleSheet("text-align: left; padding: 10px 14px;")
        cl.addLayout(hbox(self.r_lib, self.r_dl, spacing=12))
        self.r_lib.clicked.connect(lambda: win.set_mode("library") or self.refresh())
        self.r_dl.clicked.connect(lambda: win.set_mode("download") or self.refresh())
        cl.addWidget(label("Either way you can pick Library, a folder or a zip for one download with Change... "
                           "next to the Download button.", "small", wrap=True))
        v.addWidget(c)

        # where downloads go
        c, cl = card("Where downloads go", margins=(16, 12, 16, 14))
        self.save_to = ElidedLabel("", "small")
        b_pick, b_open = small_button("Change...", w=100), small_button("Open", w=80)
        b_pick.clicked.connect(win.choose_save_to)
        b_open.clicked.connect(lambda: win.open_folder(win.prefs.get("SaveTo") or win.sp.dir.text()))
        cl.addLayout(hbox(label("Folders, zips and videos", "semi"), 12, self.save_to, 1, b_pick, b_open))
        self.as_zip = check("Just download: make a zip of each playlist / album (instead of a folder)",
                            win.prefs.get("DownloadAs") == "zip")
        self.as_zip.toggled.connect(lambda on: win.set_download_as("zip" if on else "folder"))
        cl.addWidget(self.as_zip)
        self.mf_row = QWidget()
        self.mf_path = ElidedLabel("", "small")
        b_mf = small_button("Music folder  \u25be", w=150)
        b_mf.clicked.connect(lambda: self.music_folder_menu(b_mf))
        self.mf_row.setLayout(hbox(label("Your music folder", "semi"), 12, self.mf_path, 1, b_mf))
        cl.addWidget(self.mf_row)
        self.mf_note = label("Copy in your other music, upgrade low-quality songs from Soulseek, find duplicates, "
                             "move it to an external drive - all in the Music folder menu.", "small", wrap=True)
        cl.addWidget(self.mf_note)
        v.addWidget(c)

        # your music
        c, cl = card("Your music", margins=(16, 12, 16, 14))
        self.folders = label("", "small", wrap=True)
        b_f = small_button("Folders...", w=110)
        b_f.clicked.connect(lambda: win.libpage.edit_folders())
        cl.addLayout(hbox(self.folders, 1, b_f))
        cl.addWidget(label("Folders with music you already have. They are only read, never changed: downloads skip "
                           "the songs that are in them, and the player plays them.", "small", wrap=True))
        v.addWidget(c)

        # sources
        c, cl = card("Soulseek and YouTube", margins=(16, 12, 16, 14))
        self.slsk = label("", "small", wrap=True)
        b_s = small_button("Soulseek login...", w=150)
        b_s.clicked.connect(lambda: (win.soulseek_login(), self.refresh()))
        cl.addLayout(hbox(self.slsk, 1, b_s, win.help_button("soulseek")))
        cl.addWidget(label("YouTube login (for Premium's 256 kbps audio, private or age-restricted videos): pick your "
                           "browser in Change... next to Download.", "small", wrap=True))
        v.addWidget(c)

        # DJ software
        c, cl = card("DJ software", margins=(16, 12, 16, 14))
        b_rb = small_button("rekordbox: how it works", w=190)
        b_rb.clicked.connect(lambda: win.libpage.rekordbox_help())
        b_rx = small_button("Open rbxport", w=130)
        b_rx.clicked.connect(lambda: win.libpage.open_rbxport())
        cl.addLayout(hbox(label("Playlists go to rekordbox or a USB stick from the playlist's menu (Send to USB).",
                                "small", wrap=True), 1, b_rb, b_rx))
        v.addWidget(c)

        # look and sound
        c, cl = card("Look and sound", margins=(16, 12, 16, 14))
        b_look = small_button("Switch light / dark look", w=200)
        b_look.clicked.connect(win.choose_theme)
        cl.addLayout(hbox(b_look, win.btn_music, "stretch"))
        v.addWidget(c)

        # tools
        c, cl = card("Tools", margins=(16, 12, 16, 14))
        cl.addLayout(hbox(win.tool_label, 1, win.btn_tools, win.btn_logs))
        self.version = label("", "small")
        cl.addWidget(self.version)
        v.addWidget(c)
        v.addStretch(1)

    def music_folder_menu(self, b):
        lp = self.win.libpage
        lp.b_mf_anchor = b
        lp.music_folder_menu()

    def refresh(self):
        w = self.win
        lib = w.library_mode()
        for r, on in ((self.r_lib, lib), (self.r_dl, not lib)):
            r.blockSignals(True)
            r.setChecked(on)
            r.blockSignals(False)
        self.save_to.setText(short_path(w.prefs.get("SaveTo") or w.sp.dir.text()))
        self.as_zip.setVisible(not lib)
        self.as_zip.blockSignals(True)
        self.as_zip.setChecked(w.prefs.get("DownloadAs") == "zip")
        self.as_zip.blockSignals(False)
        self.mf_row.setVisible(lib)
        self.mf_note.setVisible(lib)
        self.mf_path.setText(short_path(w.mf.root) + ("" if w.mf.available else "  - not there (drive not plugged in?)"))
        fs = [f for f in w.prefs.get("LibraryFolders") or []]
        self.folders.setText("\n".join(short_path(f) for f in fs) if fs else "No folders yet")
        user = w.prefs.get("SlskUser") or ""
        self.slsk.setText(f"Logged in as \u201c{user}\u201d" if user else
                          "No login yet - one is made for you the first time Soulseek is used")
        from . import __version__
        self.version.setText(f"Ultimate DJ Downloader {__version__}")

    def showEvent(self, e):
        super().showEvent(e)
        self.refresh()
