"""Find: a typed search (not a link). Online - the Deezer / iTunes catalog, with covers: songs to Get or add to a
playlist without downloading, albums to open (their tracklist is checked like a pasted link) or Download. Your
library - the same words in what you already have."""

import re

from PySide6.QtCore import Qt
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QFrame, QGridLayout, QHBoxLayout, QLabel, QMenu, QScrollArea, QVBoxLayout, QWidget

from .pages import Cover, css_label
from .runner import in_thread
from .services import fmt_dur
from .widgets import ElidedLabel, button, hbox, label

_IMG = {}          # cover url -> QImage (small), for this session


def small_cover(url):
    """A smaller picture than the catalog's 1000 px cover - quicker to load for a grid."""
    url = str(url or "")
    url = re.sub(r"/\d+x\d+-000000-80-0-0\.jpg$", "/264x264-000000-80-0-0.jpg", url)      # Deezer
    return url.replace("1200x1200bb", "300x300bb")                                        # iTunes


def load_cover(url, on_image):
    url = small_cover(url)
    if not url.startswith("http"):
        return
    if url in _IMG:
        on_image(_IMG[url])
        return

    def work(_):
        from .library import fetch_bytes
        img = QImage.fromData(fetch_bytes(url))
        return None if img.isNull() else img

    def done(img, err):
        if img is not None:
            _IMG[url] = img
            on_image(img)
    in_thread(work, done)


class SongCard(QFrame):
    def __init__(self, page, song, have):
        super().__init__()
        self.setObjectName("card")
        h = QHBoxLayout(self)
        h.setContentsMargins(10, 8, 10, 8)
        h.setSpacing(10)
        cov = Cover(44)
        cov.set(None, "#7CE3F2")
        h.addWidget(cov)
        load_cover(song.cover, lambda img: cov.set(img, "#7CE3F2"))
        v = QVBoxLayout()
        v.setSpacing(1)
        t = ElidedLabel(song.title)
        css_label(t, 14)
        v.addWidget(t)
        sub = ElidedLabel(" \u00b7 ".join(x for x in (song.artist, song.album, fmt_dur(song.dur)) if x))
        css_label(sub, 12, "Sub")
        v.addWidget(sub)
        h.addLayout(v, 1)
        if have:
            h.addWidget(css_label(QLabel("In your library"), 12, "Success"))
        else:
            b_pl = button("+ Playlist", h=28)
            b_pl.setToolTip("Add it to a playlist without downloading it yet (Get missing songs downloads it later)")
            b_pl.clicked.connect(lambda: page.add_to_playlist(song, b_pl))
            b_get = button("Get", "primary", w=60, h=28)
            b_get.setToolTip("Check and download this song")
            b_get.clicked.connect(lambda: page.get_song(song))
            h.addWidget(b_pl)
            h.addWidget(b_get)


class AlbumTile(QWidget):
    W = 156

    def __init__(self, page, album, have):
        super().__init__()
        self.page, self.album = page, album
        self.setFixedWidth(self.W)
        self.setCursor(Qt.PointingHandCursor)
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(3)
        self.cov = Cover(self.W)
        self.cov.set(None, "#B9A2FF")
        v.addWidget(self.cov)
        load_cover(album.cover, lambda img: self.cov.set(img, "#B9A2FF"))
        t = ElidedLabel(album.title)
        css_label(t, 13)
        v.addWidget(t)
        kind = (album.kind or "album").replace("ep", "EP").capitalize() if album.kind != "ep" else "EP"
        sub = ElidedLabel(" \u00b7 ".join(x for x in (album.artist, album.year or kind) if x))
        css_label(sub, 12, "Sub")
        v.addWidget(sub)
        if have:
            b = button(f"In library \u00b7 {have}", "chip", h=26)
            b.setToolTip("Open the tracklist: the songs you have are marked, Download gets only the rest")
            b.clicked.connect(lambda: page.open_album(album))
        else:
            b = button("Download", "chip", h=26)
            b.setToolTip("Download the whole album (Soulseek: one album folder first)")
            b.clicked.connect(lambda: page.download_album(album))
        v.addWidget(b, 0, Qt.AlignLeft)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.page.open_album(self.album)


class SearchResults(QWidget):
    def __init__(self, win):
        super().__init__()
        self.win = win
        self.q = ""
        self.online = ([], [])
        self.tab = "online"
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 6, 0, 0)
        v.setSpacing(10)
        self.title = css_label(QLabel(""), 24, bold=True)
        self.t_online = button("Online", "chip", h=30)
        self.t_lib = button("Your library", "chip", h=30)
        for b, k in ((self.t_online, "online"), (self.t_lib, "lib")):
            b.setCheckable(True)
            b.clicked.connect(lambda _=False, k=k: self.set_tab(k))
        v.addLayout(hbox(self.title, "stretch", self.t_lib, self.t_online, spacing=6))
        self.status = label("", "small")
        v.addWidget(self.status)
        sc = QScrollArea()
        sc.setWidgetResizable(True)
        sc.setFrameShape(QFrame.NoFrame)
        sc.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        v.addWidget(sc, 1)
        self.body = QWidget()
        self.bl = QVBoxLayout(self.body)
        self.bl.setContentsMargins(0, 0, 8, 0)
        self.bl.setSpacing(10)
        sc.setWidget(self.body)

    # ---- actions
    def get_song(self, song):
        self.win.get_songs([song], f"{song.artist} - {song.title}")

    def open_album(self, album):
        self.win.load_album(album, download=False)

    def download_album(self, album):
        self.win.load_album(album, download=True)

    def add_to_playlist(self, song, anchor):
        lv = self.win.libpage.listen
        m = QMenu(self)
        entry = f"missing:{song.artist} - {song.title}"

        def add(pid):
            lv.playlists.add(pid, [entry])
            lv.playlist_changed(pid)
            pl = lv.playlists.get(pid)
            self.status.setText(f"Added to \u201c{pl['name']}\u201d - not downloaded yet (open the playlist and press "
                                "Get missing songs when you're ready)")

        def new():
            pl = lv.playlists.create("", [entry])
            lv.build_side(("pl", pl["id"]))
            self.status.setText("Added to a new playlist - name it in the sidebar")
            for i in range(lv.side.count()):
                it = lv.side.item(i)
                if it.data(Qt.UserRole) and tuple(it.data(Qt.UserRole)) == ("pl", pl["id"]):
                    lv.side.editItem(it)
        m.addAction("New Playlist...", new)
        if lv.playlists.items:
            m.addSeparator()
        for pl in lv.playlists.items:
            m.addAction(pl["name"], lambda pid=pl["id"]: add(pid))
        m.exec(anchor.mapToGlobal(anchor.rect().bottomLeft()))

    # ---- searching
    def search(self, q):
        from . import catalog
        self.q = q
        self.title.setText(f"Results for \u201c{q}\u201d")
        self.online = ([], [])
        lib = self.library_results()
        n = len(lib[0]) + len(lib[1])
        self.t_lib.setText(f"Your library \u00b7 {n}" if n else "Your library")
        self.set_tab("online", search=False)
        self.status.setText("Searching the catalog...")

        def done(res, err, q=q):
            if q != self.q:
                return
            if err or not res:
                self.status.setText(f"The catalog search didn't work ({err or 'no answer'}) - check your internet, "
                                    "or paste a link instead")
                if n:
                    self.set_tab("lib")
                return
            self.online = res
            self.status.setText("" if res[0] or res[1] else "Nothing found online - try other words")
            if self.tab == "online":
                self.fill()
        in_thread(lambda _: catalog.search(q), done)

    def library_results(self):
        lv = self.win.libpage.listen
        try:
            arts, albs, songs = lv.coll.search(self.q)
        except Exception:  # noqa: BLE001
            return [], []
        return albs, songs

    def set_tab(self, k, search=True):
        self.tab = k
        self.t_online.setChecked(k == "online")
        self.t_lib.setChecked(k == "lib")
        self.fill()

    def clear(self):
        while self.bl.count():
            it = self.bl.takeAt(0)
            w = it.widget()
            if w:
                w.deleteLater()
            elif it.layout():
                lay = it.layout()
                while lay.count():
                    x = lay.takeAt(0)
                    if x.widget():
                        x.widget().deleteLater()

    def have_song(self, song):
        from .services import Obj
        tr = Obj(artist=song.artist, title=song.title, dur=song.dur)
        try:
            return bool(self.win.match_owned(tr))
        except Exception:  # noqa: BLE001
            return False

    def have_album(self, album):
        from .library import _plain
        lv = self.win.libpage.listen
        want = _plain(album.title)
        art = _plain(album.artist)
        for a in lv.coll.albums:
            if _plain(a.title) == want and (not art or art in _plain(a.artist) or _plain(a.artist) in art):
                return f"{len(a.tracks)} songs" if not album.tracks else f"{len(a.tracks)} of {album.tracks}"
        return ""

    def fill(self):
        self.clear()
        self.win._owned = None                           # 'In your library' from the latest scan
        if self.tab == "lib":
            self.fill_library()
        else:
            self.fill_online()
        self.bl.addStretch(1)

    def fill_online(self):
        songs, albums = self.online
        if songs:
            self.bl.addWidget(label("SONGS", "caption"))
            g = QGridLayout()
            g.setHorizontalSpacing(10)
            g.setVerticalSpacing(8)
            for i, s in enumerate(songs[:10]):
                g.addWidget(SongCard(self, s, self.have_song(s)), i // 2, i % 2)
            self.bl.addLayout(g)
        if albums:
            self.bl.addWidget(label("ALBUMS, EPS AND SINGLES", "caption"))
            g = QGridLayout()
            g.setHorizontalSpacing(14)
            g.setVerticalSpacing(14)
            cols = max(2, (self.width() - 20) // (AlbumTile.W + 14))
            for i, a in enumerate(albums[:20]):
                g.addWidget(AlbumTile(self, a, self.have_album(a)), i // cols, i % cols)
            g.setColumnStretch(cols, 1)
            self.bl.addLayout(g)
            self.bl.addWidget(label("Click an album to see its tracklist: the songs you have are marked, and Download "
                                    "gets only the rest.", "small", wrap=True))

    def fill_library(self):
        from .listening import SongTable
        albs, songs = self.library_results()
        lv = self.win.libpage.listen
        if not (albs or songs):
            self.bl.addWidget(label("Nothing in your library matches.", "subtitle"))
            return
        if albs:
            self.bl.addWidget(label("ALBUMS", "caption"))
            row = QHBoxLayout()
            row.setSpacing(14)
            for a in albs[:8]:
                w = QWidget()
                w.setFixedWidth(AlbumTile.W)
                w.setCursor(Qt.PointingHandCursor)
                wl = QVBoxLayout(w)
                wl.setContentsMargins(0, 0, 0, 0)
                wl.setSpacing(3)
                cov = Cover(AlbumTile.W)
                cov.set(lv.covers.image(a.cover), "#B9A2FF")
                wl.addWidget(cov)
                t = ElidedLabel(a.title)
                css_label(t, 13)
                wl.addWidget(t)
                st = ElidedLabel(a.artist)
                css_label(st, 12, "Sub")
                wl.addWidget(st)
                w.mouseReleaseEvent = lambda e, a=a: (self.win.show_page("lib"), lv.open_album(a))
                row.addWidget(w)
            row.addStretch(1)
            self.bl.addLayout(row)
        if songs:
            self.bl.addWidget(label("SONGS", "caption"))
            t = SongTable(lv, ["title", "artist", "album", "time"], numbers="", fit=True)
            t.set_rows(songs[:100], f"Search: {self.q}")
            self.bl.addWidget(t)
