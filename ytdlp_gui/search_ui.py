"""Typed a name instead of a link: find songs and albums (Deezer's catalog, iTunes as fallback) and download them -
the songs are then found on Soulseek / YouTube Music like a Spotify list, with the catalog's tags and cover."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QAbstractItemView, QDialog, QHeaderView, QSplitter, QVBoxLayout, QWidget

from . import catalog
from .runner import in_thread
from .services import fmt_dur
from .widgets import ElidedLabel, Table, button, hbox, label, line_edit, set_status


class CatalogSearch(QDialog):
    def __init__(self, win, query):
        super().__init__(win)
        self.win = win
        self.choice = None
        self.songs, self.albums = [], []
        self.setWindowTitle("Search songs and albums")
        self.resize(980, 600)
        v = QVBoxLayout(self)
        v.setContentsMargins(18, 16, 18, 14)
        v.setSpacing(10)
        self.q = line_edit(query, "artist, song or album")
        self.b_search = button("Search", "primary", 100, 34)
        v.addLayout(hbox(self.q, self.b_search))
        self.status = ElidedLabel("", "small")
        v.addWidget(self.status)
        split = QSplitter(Qt.Horizontal)
        left, right = QWidget(), QWidget()
        lv, rv = QVBoxLayout(left), QVBoxLayout(right)
        for lay in (lv, rv):
            lay.setContentsMargins(0, 0, 0, 0)
            lay.setSpacing(6)
        lv.addWidget(label("SONGS", "caption"))
        self.t_songs = Table([("Song", 200), ("Artist", 140), ("Album", 140), ("Time", 52)])
        self.t_songs.setSelectionMode(QAbstractItemView.ExtendedSelection)
        lv.addWidget(self.t_songs, 1)
        rv.addWidget(label("ALBUMS", "caption"))
        self.t_albums = Table([("Album", 180), ("Artist", 120), ("Songs", 52)])
        self.t_albums.setSelectionMode(QAbstractItemView.SingleSelection)
        rv.addWidget(self.t_albums, 1)
        for t in (self.t_songs, self.t_albums):
            h = t.horizontalHeader()
            h.setStretchLastSection(False)
            for i in range(t.columnCount()):
                h.setSectionResizeMode(i, QHeaderView.Stretch if i == 0 else QHeaderView.Interactive)
        split.addWidget(left)
        split.addWidget(right)
        split.setSizes([600, 380])
        v.addWidget(split, 1)
        v.addWidget(label("The songs are found on Soulseek or YouTube Music - as set under 'Find the songs on' on "
                          "the Spotify page - and get the catalog's tags and cover. An album downloads as one "
                          "Soulseek folder when there is one (same rip for every song), the rest song by song.",
                          "small", wrap=True))
        self.b_songs = button("Download the selected songs", "primary", 230, 36)
        self.b_album = button("Download the album", "primary", 190, 36)
        cancel = button("Cancel", w=90, h=36)
        v.addLayout(hbox("stretch", cancel, self.b_songs, self.b_album))
        self.b_songs.setEnabled(False)
        self.b_album.setEnabled(False)
        cancel.clicked.connect(self.reject)
        self.b_search.clicked.connect(self.search)
        self.q.returnPressed.connect(self.search)
        self.b_songs.clicked.connect(self.take_songs)
        self.b_album.clicked.connect(self.take_album)
        self.t_songs.doubleClicked.connect(lambda *_: self.take_songs())
        self.t_albums.doubleClicked.connect(lambda *_: self.take_album())
        self.t_songs.itemSelectionChanged.connect(lambda: self.b_songs.setEnabled(bool(self.t_songs.selected_rows())))
        self.t_albums.itemSelectionChanged.connect(lambda: self.b_album.setEnabled(bool(self.t_albums.selected_rows())))
        if query.strip():
            self.search()

    def search(self):
        q = self.q.text().strip()
        if not q:
            return
        set_status(self.status, f"Searching for \u201c{q}\u201d...", "muted")
        self.b_search.setEnabled(False)

        def done(res, err):
            self.b_search.setEnabled(True)
            if err:
                set_status(self.status, f"The search didn't work: {err} - check your internet connection", "error")
                return
            self.songs, self.albums = res
            self.t_songs.setRowCount(len(self.songs))
            for i, s in enumerate(self.songs):
                self.t_songs.set_row(i, [s.title, s.artist, s.album, fmt_dur(s.dur)], ["Text", "Sub", "Sub", "Sub"])
            self.t_albums.setRowCount(len(self.albums))
            for i, a in enumerate(self.albums):
                kind = "" if a.kind == "album" else f"  ({a.kind.upper()})"
                self.t_albums.set_row(i, [a.title + kind, a.artist, a.tracks or ""], ["Text", "Sub", "Sub"])
            set_status(self.status, f"{len(self.songs)} songs, {len(self.albums)} albums - select and download "
                                    "(or double-click)" if self.songs or self.albums else "Nothing found",
                       "muted" if self.songs or self.albums else "warn")
        in_thread(lambda _: catalog.search(q), done)

    def take_songs(self):
        rows = self.t_songs.selected_rows()
        if rows:
            self.choice = ("songs", [self.songs[r] for r in rows if r < len(self.songs)], self.q.text().strip())
            self.accept()

    def take_album(self):
        rows = self.t_albums.selected_rows()
        if rows and rows[0] < len(self.albums):
            self.choice = ("album", self.albums[rows[0]], self.q.text().strip())
            self.accept()
