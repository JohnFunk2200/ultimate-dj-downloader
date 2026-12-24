"""Library page: every track in your music folders - search, filter, edit tags + cover art (written into
the files), rename from tags, and (optional) export to rekordbox."""

import time
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QAbstractTableModel, QBuffer, QByteArray, QIODevice, QModelIndex, QSize, Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices, QImage, QPixmap
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QDialog, QFileDialog, QFrame, QHeaderView, QLabel,
                               QListWidget, QListWidgetItem, QMenu, QMessageBox, QSplitter, QStackedWidget,
                               QTableView, QVBoxLayout, QWidget)

from . import library as L
from .collection import PlayQueue
from .library_tools import LibraryTools
from .runner import in_thread, ui_call
from .services import fmt_dur
from .theme import qc
from .widgets import (ElidedLabel, SeekSlider, Segmented, button, card, combo, field, hbox, label, line_edit,
                      media_icon, set_status)

COLS = [("", 26), ("Title", 180), ("Artist", 130), ("Album", 120), ("Length", 54), ("Quality", 96)]
FILTERS = ["All tracks", "Added in the last 7 days", "Missing cover art", "Missing album", "Missing title / artist",
           "Low quality (lossy under 192k)", "Possible duplicates", "MP3", "AIFF / WAV", "FLAC", "M4A / AAC"]
KEEP = "(different - leave empty to keep)"
PATTERNS = ["{artist} - {title}", "{track} - {artist} - {title}", "{artist} - {title} ({album})", "{title}"]


# ---------------------------------------------------------------- table model (fast with thousands of rows)
class TrackModel(QAbstractTableModel):
    def __init__(self):
        super().__init__()
        self.rows = []
        self.sort_col, self.sort_order = -1, Qt.DescendingOrder    # -1 = newest first (date added)

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return len(COLS)

    def headerData(self, s, orient, role=Qt.DisplayRole):
        if orient == Qt.Horizontal and role == Qt.DisplayRole:
            return COLS[s][0]
        return None

    def _text(self, t, c):
        if c == 0:
            return "■" if t.get("cover") else "□"
        if c == 1:
            return t.get("title") or Path(t["path"]).stem
        if c in (2, 3):
            return t.get(("artist", "album")[c - 2], "")
        if c == 4:
            return fmt_dur(t.get("length"))
        if c == 5:
            return L.quality_text(t)
        return ""

    def data(self, idx, role=Qt.DisplayRole):
        if not idx.isValid():
            return None
        t = self.rows[idx.row()]
        c = idx.column()
        if role == Qt.DisplayRole:
            return self._text(t, c)
        if role == Qt.ForegroundRole:
            if c == 0:
                return qc("Accent" if t.get("cover") else "Danger")
            if c == 1 and not t.get("title"):
                return qc("Warn")
            if c == 5 and L.low_quality(t):
                return qc("Warn")
            return qc("Text" if c in (1, 2) else "Sub")
        if role == Qt.ToolTipRole:
            if c == 0:
                return "Has cover art" if t.get("cover") else "No cover art"
            added = datetime.fromtimestamp(t.get("added", 0)).strftime("%Y-%m-%d %H:%M") if t.get("added") else ""
            return f"{t['path']}\nadded {added}" if c in (1, 5) else None
        if role == Qt.TextAlignmentRole and c == 0:
            return int(Qt.AlignCenter)
        return None

    def _key(self, t):
        c = self.sort_col
        if c == -1:
            return t.get("added", 0)
        if c == 0:
            return t.get("cover", False)
        if c == 4:
            return t.get("length", 0)
        if c == 5:
            return (t["ext"], t.get("bitrate", 0))
        return self._text(t, c).lower()

    def sort(self, col, order=Qt.AscendingOrder):
        self.sort_col, self.sort_order = col, order
        self.layoutAboutToBeChanged.emit()
        self.rows.sort(key=self._key, reverse=order == Qt.DescendingOrder)
        self.layoutChanged.emit()

    def set_rows(self, rows):
        self.beginResetModel()
        self.rows = sorted(rows, key=self._key, reverse=self.sort_order == Qt.DescendingOrder)
        self.endResetModel()

    def row_changed(self, path):
        for i, t in enumerate(self.rows):
            if t["path"] == path:
                self.dataChanged.emit(self.index(i, 0), self.index(i, len(COLS) - 1))


# ---------------------------------------------------------------- cover art helpers
def normalize_image(data):
    """Any image -> JPEG, at most 1200 px (keeps files small; what DJ software expects)."""
    img = QImage()
    if not img.loadFromData(QByteArray(data)):
        return None
    if max(img.width(), img.height()) > 1200:
        img = img.scaled(1200, 1200, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    ba = QByteArray()
    buf = QBuffer(ba)
    buf.open(QIODevice.WriteOnly)
    img.convertToFormat(QImage.Format_RGB888).save(buf, "JPEG", 92)
    return bytes(ba)


class CoverLabel(QLabel):
    """Shows the cover; images (or image files) can be dropped on it."""

    def __init__(self, on_image):
        super().__init__()
        self.on_image = on_image
        self.setFixedSize(150, 150)
        self.setAlignment(Qt.AlignCenter)
        self.setAcceptDrops(True)
        self.setStyleSheet(f"border: 1px dashed {qc('Border').name()}; color: {qc('Muted').name()};")

    def dragEnterEvent(self, e):
        md = e.mimeData()
        if md.hasImage() or md.hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        md = e.mimeData()
        if md.hasImage():
            img = md.imageData()
            ba = QByteArray()
            buf = QBuffer(ba)
            buf.open(QIODevice.WriteOnly)
            img.save(buf, "PNG")
            self.on_image(bytes(ba))
        elif md.hasUrls():
            u = md.urls()[0]
            if u.isLocalFile():
                try:
                    self.on_image(Path(u.toLocalFile()).read_bytes())
                except OSError:
                    pass
            else:
                url = u.toString()
                in_thread(lambda _: L.fetch_bytes(url), lambda data, err: data and self.on_image(data))


class CoverSearchDialog(QDialog):
    """Searches Apple + Deezer for covers; .result holds the chosen image bytes."""

    def __init__(self, parent, query):
        super().__init__(parent)
        self.setWindowTitle("Find cover art")
        self.resize(760, 560)
        self.result = None
        v = QVBoxLayout(self)
        v.setContentsMargins(18, 14, 18, 14)
        self.q = line_edit(query, "artist + album or title")
        go = button("Search", "primary", 100, 32)
        v.addLayout(hbox(self.q, go))
        self.grid = QListWidget()
        self.grid.setViewMode(QListWidget.IconMode)
        self.grid.setIconSize(QSize(150, 150))
        self.grid.setGridSize(QSize(176, 196))
        self.grid.setResizeMode(QListWidget.Adjust)
        self.grid.setMovement(QListWidget.Static)
        self.grid.setWordWrap(True)
        v.addWidget(self.grid, 1)
        self.status = ElidedLabel("", "status")
        use, cancel = button("Use this cover", "primary", 140, 34), button("Cancel", w=90, h=34)
        v.addLayout(hbox(self.status, "stretch", cancel, use))
        go.clicked.connect(self.search)
        self.q.returnPressed.connect(self.search)
        use.clicked.connect(self.pick)
        self.grid.itemDoubleClicked.connect(lambda *_: self.pick())
        cancel.clicked.connect(self.reject)
        QTimer.singleShot(0, self.search)

    def search(self):
        q = self.q.text().strip()
        if not q:
            return
        self.grid.clear()
        set_status(self.status, "Searching Apple Music and Deezer...", "muted")

        def work(report):
            res = L.search_covers(q)
            for thumb, full, text in res:
                try:
                    report((L.fetch_bytes(thumb), full, text))
                except Exception:   # noqa: BLE001
                    pass
            return len(res)

        def add(x):
            data, full, text = x
            pm = QPixmap()
            pm.loadFromData(data)
            it = QListWidgetItem(pm, text)
            it.setData(Qt.UserRole, full)
            it.setToolTip(text)
            self.grid.addItem(it)

        def done(n, err):
            set_status(self.status, f"{n} result(s) - double-click one to use it" if n else
                       "Nothing found - try other words (just the artist and album often works best)",
                       "muted" if n else "warn")
        in_thread(work, done, add)

    def pick(self):
        it = self.grid.currentItem()
        if not it:
            return
        set_status(self.status, "Downloading the full-size cover...", "muted")
        url = it.data(Qt.UserRole)

        def done(data, err):
            if data:
                self.result = data
                self.accept()
            else:
                set_status(self.status, f"Could not download it: {err}", "error")
        in_thread(lambda _: L.fetch_bytes(url), done)


# ---------------------------------------------------------------- the page
class LibraryPage(LibraryTools, QWidget):
    def __init__(self, win):
        super().__init__()
        self.win = win
        self.lib = L.Library()
        self.all = list(self.lib.tracks.values())
        self.last_scan = 0.0
        self.scanning = False
        self.dirty = True
        self.sel = []
        self.cover_bytes = None
        self.edited = set()
        self.queue = PlayQueue()

        v = QVBoxLayout(self)
        v.setContentsMargins(24, 12, 24, 16)
        v.setSpacing(10)
        self.count = label("", "small")
        self.seg = Segmented(["Tags & sorting", "Listening"])
        self.b_mf = button("Music folder  \u25be", "ghost", h=30)
        self.b_mf.setToolTip("Your music folder: open or move it, copy in your other music, upgrade low-quality "
                             "songs, find duplicates")
        self.b_mf.clicked.connect(self.music_folder_menu)
        self.header = QWidget()                       # (the old Tags & sorting / Listening switch - not shown)
        self.header.setLayout(hbox(label("Library", "title"), 12, self.count, "stretch", self.b_mf, 8, self.seg))
        self.header.hide()
        v.addWidget(self.header)
        self.views = QStackedWidget()
        v.addWidget(self.views, 1)
        tags = QWidget()
        self.views.addWidget(tags)
        v = QVBoxLayout(tags)                       # the tag editor ("Tags & sorting")
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(10)
        self.search = line_edit("", "search title, artist, album, genre, file name...")
        self.filter = combo(FILTERS)
        self.filter.setFixedWidth(250)
        b_folders, b_rescan = button("Folders...", h=30), button("Rescan", h=30)
        v.addLayout(hbox(self.search, self.filter, b_folders, b_rescan))

        split = QSplitter(Qt.Horizontal)
        split.setChildrenCollapsible(False)
        tc, tl = card(margins=(8, 8, 4, 8))
        self.model = TrackModel()
        self.table = QTableView()
        self.table.setModel(self.model)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.setWordWrap(False)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(25)
        self.table.setSortingEnabled(True)
        self.table.setContextMenuPolicy(Qt.CustomContextMenu)
        h = self.table.horizontalHeader()
        h.setHighlightSections(False)
        h.setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        for i, (_, w) in enumerate(COLS):
            self.table.setColumnWidth(i, w)
        h.setSectionResizeMode(1, QHeaderView.Stretch)
        h.setSortIndicatorShown(False)
        tl.addWidget(self.table)
        self.empty = label("", "subtitle", wrap=True)
        self.empty.setAlignment(Qt.AlignCenter)
        tl.addWidget(self.empty)
        split.addWidget(tc)

        ec, el = card("Edit", margins=(12, 8, 12, 10), spacing=6)
        self.cover = CoverLabel(self.set_cover)
        self.b_img, self.b_find = button("Image...", h=28), button("Find online...", h=28)
        self.b_paste_img, self.b_rm_img = button("Paste", h=28), button("Remove", "ghost", h=28)
        cb = QVBoxLayout()
        cb.setSpacing(6)
        for b in (self.b_find, self.b_img, self.b_paste_img, self.b_rm_img):
            cb.addWidget(b)
        cb.addStretch(1)
        el.addLayout(hbox(self.cover, cb, spacing=10))
        self.fields = {}
        for k in L.FIELDS:
            e = line_edit()
            e.textEdited.connect(lambda _t, k=k: self.edited.add(k))
            self.fields[k] = e
        from PySide6.QtWidgets import QGridLayout
        g = QGridLayout()
        g.setHorizontalSpacing(8)
        g.setVerticalSpacing(6)
        g.addWidget(field("Title", self.fields["title"]), 0, 0, 1, 3)
        g.addWidget(field("Artist", self.fields["artist"]), 1, 0, 1, 3)
        g.addWidget(field("Album", self.fields["album"]), 2, 0, 1, 3)
        self.fields["albumartist"].setPlaceholderText("e.g. Various Artists - keeps an album with guests together")
        g.addWidget(field("Album artist", self.fields["albumartist"]), 3, 0, 1, 3)
        g.addWidget(field("Genre", self.fields["genre"]), 4, 0)
        g.addWidget(field("Year", self.fields["year"]), 4, 1)
        g.addWidget(field("Track", self.fields["track"]), 4, 2)
        g.addWidget(field("Comment", self.fields["comment"]), 5, 0, 1, 3)
        g.setColumnStretch(0, 1)
        self.fields["year"].setFixedWidth(62)
        self.fields["track"].setFixedWidth(50)
        el.addLayout(g)
        self.info = label("", "small", wrap=True)
        el.addWidget(self.info)
        el.addStretch(1)
        self.b_save, self.b_revert = button("Save to file", "primary", h=34), button("Revert", h=34)
        self.edit_status = label("", "small", wrap=True)
        from PySide6.QtWidgets import QScrollArea, QFrame as _F
        scroll = QScrollArea()                      # never squashed: scrolls on small screens instead
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(_F.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setWidget(ec)
        side = QWidget()                            # Save / Revert always visible under the fields
        sv = QVBoxLayout(side)
        sv.setContentsMargins(0, 0, 0, 0)
        sv.setSpacing(6)
        sv.addWidget(scroll, 1)
        sv.addLayout(hbox(self.edit_status, "stretch", self.b_revert, self.b_save))
        side.setMinimumWidth(300)
        side.setMaximumWidth(380)
        self.editor = side                          # shown as Get Info next to the Library's lists
        ec = side
        split.addWidget(ec)
        split.setStretchFactor(0, 1)
        v.addWidget(split, 1)

        # ---- player
        pc, plo = card(margins=(12, 8, 12, 8), spacing=0)
        self.b_prev, self.b_play, self.b_next = button("\u23ee", w=40, h=32), button("\u25b6", "primary", w=48, h=32), \
            button("\u23ed", w=40, h=32)
        self.icons = {k: media_icon(k, qc("Text").name()) for k in ("prev", "next")}
        self.icons.update({k: media_icon(k, qc("OnAccent").name()) for k in ("play", "pause")})
        for b, k in ((self.b_prev, "prev"), (self.b_play, "play"), (self.b_next, "next")):
            b.setText("")
            b.setIcon(self.icons[k])
        self.b_prev.setToolTip("Previous track")
        self.b_next.setToolTip("Next track")
        self.b_play.setToolTip("Play / pause  (Space)")
        self.now = ElidedLabel("Double-click a track to play it", "small")
        self.now.setMinimumWidth(200)
        from PySide6.QtWidgets import QSizePolicy
        self.now.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Preferred)
        self.seek = SeekSlider(1000)
        self.seek.setEnabled(False)
        self.ptime = label("0:00 / 0:00", "small")
        self.ptime.setMinimumWidth(92)
        self.vol = SeekSlider(100)
        self.vol.setFixedWidth(90)
        self.vol.setValue(int(round((self.win.prefs.get("PlayerVolume") or 0.8) * 100)))
        self.vol.setToolTip("Player volume")
        plo.addLayout(hbox(self.b_prev, self.b_play, self.b_next, 8, self.now, 8, self.seek, self.ptime, 8,
                           label("vol", "small"), self.vol, spacing=6))
        self.seek.setMinimumWidth(120)
        v.addWidget(pc)
        self.playing_path = None
        self.seeking = False
        self.ptimer = QTimer(self)
        self.ptimer.timeout.connect(self.player_tick)
        self.ptimer.start(100)

        self.sel_label = label("", "small")
        self.b_rename = button("Rename files from tags...", h=32)
        self.b_show = button("Show in folder", h=32)
        self.b_dj = button("DJ software  ▾", h=32)
        v.addLayout(hbox(self.sel_label, "stretch", self.b_show, self.b_rename, self.b_dj))

        self.search.textChanged.connect(lambda *_: self.apply_filter())
        self.filter.currentIndexChanged.connect(lambda *_: self.apply_filter())
        b_folders.clicked.connect(self.edit_folders)
        b_rescan.clicked.connect(lambda: self.rescan(force=True))
        self.table.selectionModel().selectionChanged.connect(lambda *_: self.load_selection())
        self.table.customContextMenuRequested.connect(self.context_menu)
        self.table.doubleClicked.connect(lambda idx: self.play_row(idx.row()))
        sc = QShortcut(QKeySequence(Qt.Key_Space), self.table, activated=self.toggle_play)
        sc.setContext(Qt.WidgetShortcut)
        self.b_play.clicked.connect(self.toggle_play)
        self.b_next.clicked.connect(lambda: self.step(1))
        self.b_prev.clicked.connect(lambda: self.step(-1))
        self.seek.sliderPressed.connect(lambda: setattr(self, "seeking", True))
        self.seek.sliderReleased.connect(self.do_seek)
        self.vol.valueChanged.connect(self.set_player_volume)
        self.b_img.clicked.connect(self.pick_image)
        self.b_find.clicked.connect(self.find_cover)
        self.b_paste_img.clicked.connect(self.paste_image)
        self.b_rm_img.clicked.connect(lambda: self.set_cover(b""))
        self.b_save.clicked.connect(self.save)
        self.b_revert.clicked.connect(self.load_selection)
        self.b_rename.clicked.connect(self.rename)
        self.b_show.clicked.connect(self.show_in_folder)
        self.b_dj.clicked.connect(self.dj_menu)
        from .listening import ListeningView
        self.listen = ListeningView(self)           # browse + play like Apple Music
        self.views.addWidget(self.listen)
        self.seg.changed.connect(self.set_view)
        self.apply_filter()
        self.load_selection()
        self.set_view(1)

    def set_view(self, i):
        self.seg.set_index(i, emit=False)
        self.views.setCurrentIndex(i)
        self.count.setVisible(i == 0)

    def show_listening(self, now_playing=False):
        self.win.show_page("lib")
        self.set_view(1)
        if now_playing:
            self.listen.show_now_playing()

    def library_changed(self):
        """New tags / files: the Listening page regroups its albums and artists - each song once."""
        shown, hidden = L.one_per_song(self.all, str(self.win.mf.archive))
        self.listen.set_tracks(shown, hidden)

    # ------------------------------------------------------------ player
    @property
    def player(self):
        return self.win.player

    def play_row(self, row):
        if not (0 <= row < len(self.model.rows)):
            return
        self.play_tracks(self.model.rows, row, "Tags & sorting")
        self.table.selectRow(row)

    def play_tracks(self, tracks, index=0, source="", shuffle=None):
        """Play a list (album, playlist, the table...) from index (None = random when shuffling)."""
        path = self.queue.start([t["path"] for t in tracks if t.get("path")], index, source, shuffle)
        if shuffle is not None:
            self.win.prefs["Shuffle"] = self.queue.shuffle
            self.listen.sync_modes()
        if path:
            self.play_path(path)

    def play_next(self, paths):
        if not self.playing_path:
            return self.play_tracks([{"path": p} for p in paths], 0, "Up Next")
        self.queue.play_next(paths)
        self.listen.toast("Playing next" if len(paths) == 1 else f"{len(paths)} songs will play next")
        self.listen.sync_now()

    def add_to_queue(self, paths):
        if not self.playing_path:
            return self.play_tracks([{"path": p} for p in paths], 0, "Up Next")
        self.queue.add(paths)
        self.listen.toast("Added to Up Next" if len(paths) == 1 else f"Added {len(paths)} songs to Up Next")
        self.listen.sync_now()

    def jump(self, section, i):
        path = self.queue.jump(section, i)
        if path:
            self.play_path(path)

    def play_path(self, path, t=None):
        if not Path(path).is_file():
            self.now.setText(f"Could not find {Path(path).name} - moved or deleted?")
            self.stop_player(keep_text=True)
            return
        p = self.player
        p.ffmpeg = self.win.ffmpeg
        p.set_volume(self.vol.value() / 100)
        self.playing_path = path
        t = t or self.lib.tracks.get(path, {"path": path})
        name = f"{t.get('artist')} - {t.get('title')}" if t.get("artist") and t.get("title") else Path(path).stem
        self.now.setText(f"\u25b6  {name}")
        self.now.setToolTip(path)
        self.b_play.setIcon(self.icons["pause"])
        self.seek.setEnabled(True)
        self.win.player_started()
        self.sync_mini()
        self.listen.sync_now()

        def ready(err):
            if err:
                ui_call(lambda: (self.now.setText(f"Could not play: {err[:80]}"), self.stop_player()))
        p.play(path, on_ready=ready)

    def toggle_play(self):
        p = self.player
        if p.active:
            p.pause(not p.paused)
            self.b_play.setIcon(self.icons["play" if p.paused else "pause"])
            if p.paused:
                self.win.player_stopped()
            else:
                self.win.player_started()
            self.sync_mini()
        elif self.views.currentIndex() == 1:
            songs = self.listen.coll.songs()
            if songs:
                self.play_tracks(songs, None if self.queue.shuffle else 0, "Songs")
        else:
            rows = sorted({i.row() for i in self.table.selectionModel().selectedRows()})
            self.play_row(rows[0] if rows else 0)

    def step(self, d):
        """Next / previous in the queue. Previous restarts the song first when it has played a few seconds."""
        if d < 0 and self.playing_path and self.player.position > 3:
            self.player.seek(0)
            return
        path = self.queue.next() if d > 0 else self.queue.prev()
        if path:
            self.play_path(path)
        elif d > 0:
            self.stop_player()

    def stop_player(self, keep_text=False):
        self.player.stop()
        self.queue.stop()
        self.playing_path = None
        if not keep_text:
            self.now.setText("Double-click a track to play it")
        self.b_play.setIcon(self.icons["play"])
        self.seek.setValue(0)
        self.seek.setEnabled(False)
        self.ptime.setText("0:00 / 0:00")
        self.win.player_stopped()
        self.sync_mini()
        self.listen.sync_now()

    def do_seek(self, value=None):
        self.seeking = False
        p = self.player
        if p.duration:
            p.seek((self.seek.value() if value is None else value) / 1000 * p.duration)

    def set_player_volume(self, v):
        self.player.set_volume(v / 100, muted=self.player.paused)
        self.win.prefs["PlayerVolume"] = v / 100

    def player_tick(self):
        p = self.player
        if not self.playing_path:
            return
        dur, pos = p.duration, p.position
        if dur and not self.seeking:
            self.seek.setValue(int(min(1.0, pos / dur) * 1000))
        self.ptime.setText(f"{fmt_dur(pos) or '0:00'} / {fmt_dur(dur) or '0:00'}")
        self.sync_mini()
        if self.listen.isVisible():
            self.listen.tick()
        if p.ended:                            # carry on with what is up next (or the same song on repeat one)
            path = self.queue.next(auto=True)
            if path and path == self.playing_path and self.queue.repeat == "one":
                p.seek(0)
            elif path:
                self.play_path(path)
            else:
                self.stop_player()

    def now_name(self):
        return self.now.text().removeprefix("\u25b6  ") if self.playing_path else ""

    def sync_mini(self):
        m = getattr(self.win, "mini", None)
        if m:
            m.sync()

    # ------------------------------------------------------------ folders / scanning
    def folders(self):
        """The music folder's archive first, then any other folders you added (DJ copies are never shown).
        Just download: only your own folders."""
        mf = self.win.mf
        arch = str(mf.archive)
        fs = [f for f in self.win.prefs.get("LibraryFolders") or [] if f and Path(f) != mf.archive]
        return ([arch] if self.win.library_mode() else []) + fs

    def edit_folders(self):
        d = QDialog(self)
        d.setWindowTitle("Library folders")
        d.resize(560, 340)
        v = QVBoxLayout(d)
        v.addWidget(label("The Library always shows your music folder (" + str(self.win.mf.archive) + "). It can show "
                          "music in other folders too (and their sub-folders) - add them here. To have it all in one "
                          "place, use Music folder > Copy in music from other folders.", "subtitle", wrap=True))
        lst = QListWidget()
        lst.addItems(self.folders()[1:])
        v.addWidget(lst, 1)
        add, rm, ok = button("Add folder...", w=120, h=32), button("Remove", w=90, h=32), button("Done", "primary", 90, 32)
        v.addLayout(hbox(add, rm, "stretch", ok))

        def do_add():
            f = QFileDialog.getExistingDirectory(d, "Add a music folder", str(Path.home()))
            if f and not lst.findItems(str(Path(f)), Qt.MatchExactly):
                lst.addItem(str(Path(f)))
        add.clicked.connect(do_add)
        rm.clicked.connect(lambda: [lst.takeItem(lst.row(i)) for i in lst.selectedItems()])
        ok.clicked.connect(d.accept)
        d.exec()
        self.win.prefs["LibraryFolders"] = [lst.item(i).text() for i in range(lst.count())]
        self.rescan(force=True)

    def on_show(self):
        if self.dirty or time.time() - self.last_scan > 120:
            self.rescan()

    def rescan(self, force=False):
        if self.scanning:
            return
        self.scanning = True
        self.dirty = False
        folders = self.folders()
        set_status(self.count, "scanning your folders...", "muted")

        def done(res, err):
            self.scanning = False
            self.last_scan = time.time()
            if res is not None:
                self.all = res
                self.win.mf.keys = {}
                self.win.mf.learn(res)
            self.apply_filter()
            self.library_changed()
        mf = self.win.mf
        skip = [mf.dj, mf.data]
        in_thread(lambda report: self.lib.scan(folders, lambda i, n: report((i, n)), skip=skip), done,
                  lambda x: set_status(self.count, f"reading tags... {x[0]} of {x[1]}", "muted"))

    # ------------------------------------------------------------ filtering
    def apply_filter(self):
        q = self.search.text().strip().lower()
        f = self.filter.currentText()
        rows = self.all
        if f == "Added in the last 7 days":
            rows = [t for t in rows if t.get("added", 0) > time.time() - 7 * 86400]
        elif f == "Missing cover art":
            rows = [t for t in rows if not t.get("cover")]
        elif f == "Missing album":
            rows = [t for t in rows if not t.get("album")]
        elif f == "Missing title / artist":
            rows = [t for t in rows if not t.get("title") or not t.get("artist")]
        elif f.startswith("Low quality"):
            rows = [t for t in rows if L.low_quality(t)]
        elif f == "Possible duplicates":
            keys = L.duplicate_keys(rows)
            rows = sorted([t for t in rows if L.norm_key(t) in keys], key=L.norm_key)
        elif f in ("MP3", "FLAC"):
            rows = [t for t in rows if t["ext"] == "." + f.lower()]
        elif f == "AIFF / WAV":
            rows = [t for t in rows if t["ext"] in (".aif", ".aiff", ".wav")]
        elif f == "M4A / AAC":
            rows = [t for t in rows if t["ext"] in (".m4a", ".mp4", ".aac")]
        if q:
            rows = [t for t in rows if q in " ".join((t.get("title", ""), t.get("artist", ""), t.get("album", ""),
                                                      t.get("genre", ""), Path(t["path"]).name)).lower()]
        self.model.set_rows(rows)
        n_all = len(self.all)
        if not self.scanning:
            set_status(self.count, f"{len(rows)} of {n_all} tracks" if len(rows) != n_all else f"{n_all} tracks", "muted")
        if not n_all and not self.scanning:
            self.empty.setText("No music found yet.\nDownload something, or click Folders... to add the folders where "
                               "your music lives.")
        elif not rows:
            self.empty.setText("Nothing matches the search / filter.")
        else:
            self.empty.setText("")
        self.empty.setVisible(not rows)
        self.load_selection()

    # ------------------------------------------------------------ editing
    def selected(self):
        if getattr(self, "info_tracks", None) is not None:      # Get Info: the songs selected in the Library
            return list(self.info_tracks)
        rows = sorted({i.row() for i in self.table.selectionModel().selectedRows()})
        return [self.model.rows[r] for r in rows if r < len(self.model.rows)]

    def get_info(self, tracks):
        """Get Info (Listening page): edit these songs' tags and cover."""
        self.info_tracks = [self.lib.tracks.get(t["path"], t) for t in tracks if not t.get("missing")]
        self.load_selection()

    def load_selection(self):
        self.sel = self.selected()
        self.edited.clear()
        self.cover_bytes = None
        n = len(self.sel)
        for w in (*self.fields.values(), self.b_img, self.b_find, self.b_paste_img, self.b_rm_img, self.b_save,
                  self.b_revert, self.b_rename, self.b_show):
            w.setEnabled(n > 0)
        self.sel_label.setText(f"{n} selected" if n else "Select tracks to edit them (Ctrl / Shift for many)")
        for k, e in self.fields.items():
            vals = {t.get(k, "") for t in self.sel}
            same = len(vals) == 1
            e.setText(next(iter(vals)) if same else "")
            e.setPlaceholderText(KEEP if len(vals) > 1 else "")
        self.edit_status.setText("")
        if n == 1:
            t = self.sel[0]
            self.info.setText(f"{L.quality_text(t)}  ·  {fmt_dur(t.get('length'))}  ·  "
                              f"{t.get('size', 0) / 1048576:.1f} MB\n{Path(t['path']).parent.name} / {Path(t['path']).name}")
            self.info.setToolTip(t["path"])
            data, _ = L.read_cover(t["path"])
            self.show_cover(data)
        elif n > 1:
            self.info.setText(f"{n} tracks - only the fields you change are written; covers are set for all of them.")
            data, _ = L.read_cover(self.sel[0]["path"])
            self.show_cover(data, note=f"{n} tracks")
        else:
            self.info.setText("")
            self.show_cover(None)

    def show_cover(self, data, note=""):
        pm = QPixmap()
        if data and pm.loadFromData(data):
            self.cover.setPixmap(pm.scaled(148, 148, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        else:
            self.cover.setPixmap(QPixmap())
            self.cover.setText("no cover\n\ndrop an image here" if self.sel else "")
        self.cover.setToolTip(note)

    def set_cover(self, data):
        """New cover chosen (b"" = remove): shown now, written on Save."""
        if not self.sel:
            return
        if data:
            data = normalize_image(data)
            if not data:
                set_status(self.edit_status, "That is not an image the app can read", "warn")
                return
        self.cover_bytes = data
        self.show_cover(data)
        set_status(self.edit_status, "New cover - press Save to file" if data else "Cover will be removed - press Save to file", "warn")

    def pick_image(self):
        path, _ = QFileDialog.getOpenFileName(self, "Choose cover art", str(Path.home() / "Pictures"),
                                              "Images (*.jpg *.jpeg *.png *.webp *.bmp)")
        if path:
            self.set_cover(Path(path).read_bytes())

    def paste_image(self):
        md = QApplication.clipboard().mimeData()
        if md.hasImage():
            ba = QByteArray()
            buf = QBuffer(ba)
            buf.open(QIODevice.WriteOnly)
            md.imageData().save(buf, "PNG")
            self.set_cover(bytes(ba))
        elif md.hasUrls() and md.urls()[0].isLocalFile():
            self.set_cover(Path(md.urls()[0].toLocalFile()).read_bytes())
        else:
            set_status(self.edit_status, "No image on the clipboard (copy an image first)", "warn")

    def find_cover(self):
        t = self.sel[0] if self.sel else {}
        q = " ".join(x for x in (t.get("artist", ""), t.get("album") or t.get("title", "")) if x) or Path(t.get("path", "")).stem
        d = CoverSearchDialog(self, q)
        if d.exec() and d.result:
            self.set_cover(d.result)

    def save(self):
        if not self.sel:
            return
        values = {k: self.fields[k].text().strip() for k in self.edited}
        cover = self.cover_bytes
        if not values and cover is None:
            set_status(self.edit_status, "Nothing changed", "muted")
            return
        targets = [t["path"] for t in self.sel]
        busy = {t["path"] for t in self.sel if self._in_use(t["path"])}
        if busy:
            set_status(self.edit_status, "One of these files is being downloaded right now - try again in a moment", "warn")
            return
        self.b_save.setEnabled(False)
        set_status(self.edit_status, f"Writing {len(targets)} file(s)...", "muted")

        def work(report):
            errors = []
            for i, p in enumerate(targets, 1):
                try:
                    if values:
                        L.write_tags(p, values)
                    if cover is not None:
                        L.write_cover(p, cover or None)
                    self.lib.refresh(p)
                except Exception as e:  # noqa: BLE001
                    errors.append(f"{Path(p).name}: {e}")
                report(i)
            self.lib.save()
            return errors

        def done(errors, err):
            self.b_save.setEnabled(True)
            self.all = list(self.lib.tracks.values())
            for p in targets:
                self.model.row_changed(p)
            for i, t in enumerate(self.model.rows):
                if t["path"] in self.lib.tracks:
                    self.model.rows[i] = self.lib.tracks[t["path"]]
            self.model.layoutChanged.emit()
            if errors or err:
                set_status(self.edit_status, f"Saved, but {len(errors)} file(s) failed: " + "; ".join(errors[:3]), "error")
            else:
                set_status(self.edit_status, f"Saved into {len(targets)} file(s)", "success")
            self.edited.clear()
            self.cover_bytes = None
            if getattr(self, "info_tracks", None) is not None:
                self.info_tracks = [self.lib.tracks.get(p, {"path": p}) for p in targets]
            self.library_changed()
        in_thread(work, done, lambda i: set_status(self.edit_status, f"Writing {i} of {len(targets)}...", "muted"))

    def _in_use(self, path):
        """A file the running download may still be writing to."""
        w = self.win
        if not w.busy or w.job_ctx is None or not hasattr(w.job_ctx, "dir"):
            return False
        try:
            return Path(path).resolve().is_relative_to(Path(w.job_ctx.dir.text()).resolve()) and \
                time.time() - Path(path).stat().st_mtime < 120
        except (OSError, ValueError):
            return False

    # ------------------------------------------------------------ actions
    def context_menu(self, pos):
        if not self.selected():
            return
        m = QMenu(self)
        tracks = list(self.sel)
        paths = [t["path"] for t in tracks]
        m.addAction("Play", lambda: self.play_tracks(tracks, 0, "Tags & sorting"))
        m.addAction("Play Next", lambda: self.play_next(paths))
        m.addAction("Add to Queue", lambda: self.add_to_queue(paths))
        sub = m.addMenu("Add to Playlist")
        sub.addAction("New Playlist...", lambda: (self.set_view(1), self.listen.new_playlist(paths)))
        if self.listen.playlists.items:
            sub.addSeparator()
        for pl in self.listen.playlists.items:
            sub.addAction(pl["name"], lambda pid=pl["id"]: self.listen.add_to_playlist(pid, paths))
        m.addSeparator()
        m.addAction("Show in folder", self.show_in_folder)
        m.addAction("Find cover art online...", self.find_cover)
        m.addAction("Rename files from tags...", self.rename)
        m.addAction("Check real quality (fake FLAC / 320?)", self.check_quality)
        m.addAction("Fill in missing albums (look up online)", self.fill_albums)
        m.addSeparator()
        m.addAction("Export to rekordbox...", self.export_rekordbox)
        m.exec(self.table.viewport().mapToGlobal(pos))

    def fill_albums(self):
        """Look up the album (iTunes / Deezer) for the selected files that have none, and write it - with the
        year and cover art when those are missing too."""
        tracks = [t for t in (self.sel or []) if not t.get("album")]
        if not tracks:
            set_status(self.edit_status, "The selected files already have an album (tip: filter on 'Missing album')",
                       "muted")
            return
        self.fill_albums_for(tracks)

    def fill_albums_for(self, tracks):
        tracks = [t for t in tracks if not t.get("album")]
        if not tracks:
            return
        if any(self._in_use(t["path"]) for t in tracks):
            set_status(self.edit_status, "Wait for the download to finish - it may still be writing these files", "warn")
            return

        def work(report):
            found = 0
            for i, t in enumerate(tracks, 1):
                report(i)
                try:
                    if L.fill_missing_album(t["path"]):
                        found += 1
                    self.lib.refresh(t["path"])
                except Exception:  # noqa: BLE001 - skip files that can't be written
                    pass
            self.lib.save()
            return found

        def done(found, err):
            self.all = list(self.lib.tracks.values())
            self.apply_filter()
            self.load_selection()
            n = len(tracks)
            msg = f"Albums found for {found or 0} of {n} file(s)" + \
                ("" if found == n else " - the rest aren't in the iTunes / Deezer catalogs")
            set_status(self.edit_status, msg, "success" if found else "warn")
            self.library_changed()
            if self.listen.isVisible():
                self.listen.toast(msg)
        set_status(self.edit_status, f"Looking up {len(tracks)} album(s)...", "muted")
        if self.listen.isVisible():
            self.listen.toast(f"Looking up {len(tracks)} album(s) online...")
        in_thread(work, done, lambda i: set_status(self.edit_status, f"Looking up {i} of {len(tracks)}...", "muted"))

    def check_quality(self):
        """Spectrum check of the selected files: does a FLAC / 320 kbps file really have that quality?"""
        from . import quality
        tracks = list(self.sel or [])
        if not tracks:
            return
        ff = self.win.ffmpeg

        def work(report):
            out = []
            for i, t in enumerate(tracks, 1):
                report(i)
                try:
                    kind, text, _ = quality.check_file(t["path"], ff, float(t.get("length") or 0),
                                                       round((t.get("bitrate") or 0) / 1000))
                except Exception as e:  # noqa: BLE001
                    kind, text = "error", f"could not check: {str(e)[:100]}"
                out.append((Path(t["path"]).name, kind, text))
            return out

        def done(res, err):
            if err:
                set_status(self.edit_status, f"Quality check failed: {err}", "error")
                return
            bad = [r for r in res if r[1] in ("fake", "suspect")]
            set_status(self.edit_status, f"Checked {len(res)} file(s): {len(bad)} doubtful" if bad else
                       f"Checked {len(res)} file(s): all look real", "warn" if bad else "success")
            icon = {"ok": "OK", "suspect": "?", "fake": "FAKE", "error": "-"}
            lines = [f"[{icon.get(k, k)}]  {name}\n        {text}" for name, k, text in res]
            box = QMessageBox(self)
            box.setWindowTitle("Real quality")
            box.setText(f"{len(bad)} of {len(res)} file(s) look doubtful." if bad else
                        f"All {len(res)} file(s) look like what they say.")
            box.setInformativeText("Lossy files lose their highest frequencies at a fixed point - a FLAC or 320 kbps "
                                   "file with that cut-off was made from a smaller file. Old or quiet recordings can "
                                   "lack treble anyway, so treat this as a strong hint, not proof.")
            box.setDetailedText("\n".join(lines))
            box.exec()

        set_status(self.edit_status, f"Checking {len(tracks)} file(s)...", "muted")
        in_thread(work, done, lambda i: set_status(self.edit_status, f"Checking file {i} of {len(tracks)}...", "muted"))

    def show_in_folder(self):
        if self.sel:
            self.reveal(self.sel[0]["path"])

    def edit_tracks(self, paths):
        """From the Listening page: open these songs in the tag editor."""
        self.set_view(0)
        self.search.clear()
        self.filter.setCurrentIndex(0)
        self.apply_filter()
        want = set(paths)
        sm = self.table.selectionModel()
        sm.clearSelection()
        from PySide6.QtCore import QItemSelectionModel
        first = None
        for r, t in enumerate(self.model.rows):
            if t["path"] in want:
                sm.select(self.model.index(r, 0), QItemSelectionModel.Select | QItemSelectionModel.Rows)
                first = r if first is None else first
        if first is not None:
            self.table.scrollTo(self.model.index(first, 0), QAbstractItemView.PositionAtCenter)

    def path_moved(self, old, new):
        """A file was renamed: keep it in the queue, the playlists and the player."""
        self.queue.path_moved(old, new)
        self.listen.playlists.path_moved(old, new)
        if self.playing_path == old:
            self.playing_path = new

    def reveal(self, p):
        if p:
            import subprocess
            import sys
            if sys.platform == "win32":
                subprocess.Popen(["explorer", "/select,", p])
            elif sys.platform == "darwin":
                subprocess.Popen(["open", "-R", p])
            else:
                QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(p).parent)))

    def rename(self):
        tracks = self.sel or []
        if not tracks:
            return
        d = QDialog(self)
        d.setWindowTitle("Rename files from tags")
        d.resize(720, 460)
        v = QVBoxLayout(d)
        v.addWidget(label(f"New file names for {len(tracks)} selected track(s). Fields: {{artist}} {{title}} {{album}} "
                          "{track} {year} {genre}", "subtitle", wrap=True))
        pat = combo(PATTERNS)
        pat.setEditable(True)
        pat.setCurrentText(self.win.prefs.get("RenamePattern") or PATTERNS[0])
        v.addWidget(pat)
        prev = QListWidget()
        v.addWidget(prev, 1)
        info = label("", "small")
        ok, cancel = button("Rename", "primary", 110, 34), button("Cancel", w=90, h=34)
        v.addLayout(hbox(info, "stretch", cancel, ok))

        def preview():
            prev.clear()
            plan = L.rename_plan(tracks, pat.currentText())
            for a, b in plan[:300]:
                prev.addItem(f"{Path(a).name}   →   {Path(b).name}")
            info.setText(f"{len(plan)} file(s) will be renamed" + ("" if plan else " - names already match"))
            ok.setEnabled(bool(plan))
            return plan
        pat.currentTextChanged.connect(lambda *_: preview())
        cancel.clicked.connect(d.reject)
        ok.clicked.connect(d.accept)
        preview()
        if d.exec() != QDialog.Accepted:
            return
        self.win.prefs["RenamePattern"] = pat.currentText()
        plan = L.rename_plan(tracks, pat.currentText())
        done_n, errors = 0, []
        for a, b in plan:
            if self._in_use(a):
                errors.append(f"{Path(a).name}: being downloaded")
                continue
            try:
                Path(a).rename(b)
                self.lib.move(a, b)
                self.path_moved(a, b)
                done_n += 1
            except OSError as e:
                errors.append(f"{Path(a).name}: {e.strerror}")
        self.lib.save()
        self.all = list(self.lib.tracks.values())
        self.apply_filter()
        self.library_changed()
        set_status(self.edit_status, f"Renamed {done_n} file(s)" + (f", {len(errors)} failed: " + "; ".join(errors[:2]) if errors else ""),
                   "error" if errors else "success")

    # ------------------------------------------------------------ DJ software (optional - only for those who want it)
    def dj_menu(self):
        m = QMenu(self)
        m.addAction("Export to rekordbox (XML)...", self.export_rekordbox)
        sel = self.selected()
        a = m.addAction(f"Send the {len(sel)} selected to rbxport..." if sel else "Send to rbxport (select songs first)",
                        lambda: self.send_to_rbxport(f"Ultimate DJ {datetime.now():%Y-%m-%d}", sel))
        a.setEnabled(bool(sel))
        m.addAction("Open rbxport", self.open_rbxport)
        m.addSeparator()
        m.addAction("How do I get this into rekordbox?", self.rekordbox_help)
        m.exec(self.b_dj.mapToGlobal(self.b_dj.rect().bottomLeft()))

    def export_rekordbox(self):
        sel = self.selected()
        shown = list(self.model.rows)
        d = QDialog(self)
        d.setWindowTitle("Export to rekordbox")
        d.resize(520, 260)
        v = QVBoxLayout(d)
        v.addWidget(label("Makes a rekordbox playlist file (XML). rekordbox reads it and adds the playlist - "
                          "your files stay where they are.", "subtitle", wrap=True))
        what = combo(([f"The {len(sel)} selected tracks"] if sel else []) + [f"Everything shown now ({len(shown)} tracks)",
                                                                              "One playlist per folder (shown tracks)"])
        name = line_edit(f"Ultimate DJ {datetime.now():%Y-%m-%d}", "playlist name")
        v.addWidget(field("Tracks", what))
        v.addWidget(field("Playlist name", name))
        ok, cancel = button("Save XML...", "primary", 120, 34), button("Cancel", w=90, h=34)
        v.addStretch(1)
        v.addLayout(hbox("stretch", cancel, ok))
        ok.clicked.connect(d.accept)
        cancel.clicked.connect(d.reject)
        if d.exec() != QDialog.Accepted:
            return
        choice = what.currentText()
        if choice.startswith("The "):
            playlists = {name.text().strip() or "Ultimate DJ": sel}
        elif choice.startswith("Everything"):
            playlists = {name.text().strip() or "Ultimate DJ": shown}
        else:
            playlists = {}
            for t in shown:
                playlists.setdefault(Path(t["path"]).parent.name or "Music", []).append(t)
        if not any(playlists.values()):
            return
        default = self.win.prefs.get("RekordboxXml") or str(Path.home() / "Music" / "ultimate-dj-rekordbox.xml")
        path, _ = QFileDialog.getSaveFileName(self, "Save the rekordbox XML", default, "rekordbox XML (*.xml)")
        if not path:
            return
        def write(pls):
            n = L.rekordbox_xml(pls, path)
            self.win.prefs["RekordboxXml"] = path
            QMessageBox.information(self, "Exported", f"Saved {n} track(s) in {len(pls)} playlist(s):\n{path}\n\n"
                                    + self.rekordbox_steps())
        self.with_dj_copies(playlists, write)

    @staticmethod
    def rekordbox_steps():
        return ("Songs from your music folder are in it as their DJ copies (MP3 320 in the music folder's 'DJ copies', "
                "made once - they don't change when a song is upgraded later, so your cue points stay).\n\n"
                "To use it in rekordbox:\n"
                "1. rekordbox > Preferences > Advanced > Database > rekordbox xml: choose this file\n"
                "2. In the left sidebar open 'rekordbox xml', right-click the playlist > Import Playlist\n"
                "Then export to USB from rekordbox - or use Send to rbxport (no rekordbox needed).")

    def rekordbox_help(self):
        QMessageBox.information(self, "rekordbox", "Only needed if you use rekordbox.\n\n" + self.rekordbox_steps())

    def open_rbxport(self):
        from . import rbxport

        def go(app):
            try:
                rbxport.open_app(app)
            except OSError as e:
                QMessageBox.warning(self, "rbxport", f"Could not start rbxport: {e}")
        self.rbxport_app(go)


class MiniPlayer(QFrame):
    """'Now playing' strip under the sidebar visualizer while a Library track is loaded, so it can be
    paused, skipped and scrubbed from any page. Shows the track's cover art (or the app logo when it has
    none). Click the cover or the title to jump to the Library."""

    COVER = 46

    def __init__(self, page):
        super().__init__()
        self.page = page
        self.seeking = False
        self.cover_for = None
        self.setObjectName("card")
        v = QVBoxLayout(self)
        v.setContentsMargins(10, 8, 10, 6)
        v.setSpacing(3)
        self.cover = QLabel()
        self.cover.setFixedSize(self.COVER, self.COVER)
        self.cover.setCursor(Qt.PointingHandCursor)
        self.cover.setToolTip("Now Playing")
        self.title = ElidedLabel("", "small")
        self.title.setCursor(Qt.PointingHandCursor)
        self.title.setToolTip("Now Playing")
        for wdg in (self.cover, self.title):
            wdg.mousePressEvent = lambda e: page.show_listening(now_playing=True)
        self.time = label("0:00 / 0:00", "small")
        self.time.setMinimumWidth(self.time.fontMetrics().horizontalAdvance("00:00 / 00:00") + 4)
        info = QVBoxLayout()
        info.setSpacing(1)
        info.addStretch(1)
        info.addWidget(self.title)
        info.addWidget(self.time)
        info.addStretch(1)
        top = hbox(self.cover, spacing=9)
        top.addLayout(info, 1)
        v.addLayout(top)
        self.seek = SeekSlider(1000)
        v.addWidget(self.seek)
        ic = {k: media_icon(k, qc("Text").name(), 14) for k in ("prev", "next", "play", "pause")}
        self.icons = ic
        self.b_prev, self.b_play, self.b_next = (button("", "ghost", w=34, h=26) for _ in range(3))
        for b, k, tip in ((self.b_prev, "prev", "Previous track"), (self.b_play, "pause", "Play / pause"),
                          (self.b_next, "next", "Next track")):
            b.setIcon(ic[k])
            b.setToolTip(tip)
        v.addLayout(hbox("stretch", self.b_prev, self.b_play, self.b_next, "stretch", spacing=6))
        self.b_prev.clicked.connect(lambda: page.step(-1))
        self.b_next.clicked.connect(lambda: page.step(1))
        self.b_play.clicked.connect(page.toggle_play)
        self.seek.sliderPressed.connect(lambda: setattr(self, "seeking", True))
        self.seek.sliderReleased.connect(self._release)
        self.hide()

    def _release(self):
        self.seeking = False
        self.page.do_seek(self.seek.value())

    def _rounded(self, src):
        """Cover scaled to fill the square (cropped, not squashed), rounded corners, sharp on Retina."""
        from PySide6.QtGui import QPainter, QPainterPath, QPixmap
        dpr = self.devicePixelRatioF()
        n = int(self.COVER * dpr)
        out = QPixmap(n, n)
        out.fill(Qt.transparent)
        p = QPainter(out)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        clip = QPainterPath()
        clip.addRoundedRect(0, 0, n, n, 9 * dpr, 9 * dpr)
        p.setClipPath(clip)
        if src is None:
            from .appicon import draw_app_icon
            draw_app_icon(p, 0, 0, n)
        else:
            sc = src.scaled(n, n, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
            p.drawPixmap((n - sc.width()) // 2, (n - sc.height()) // 2, sc)
        p.end()
        out.setDevicePixelRatio(dpr)
        return out

    def _load_cover(self, path):
        """Read the embedded picture in the background (big FLACs can take a moment)."""
        self.cover_for = path
        self.cover.setPixmap(self._rounded(None))

        def work(_):
            from .library import read_cover
            data, _mime = read_cover(path)
            return data

        def done(data, err):
            if self.cover_for != path:
                return                               # another track started meanwhile
            if data and not err:
                from PySide6.QtGui import QPixmap
                pm = QPixmap()
                if pm.loadFromData(data):
                    self.cover.setPixmap(self._rounded(pm))
        in_thread(work, done)

    def sync(self):
        pg = self.page
        if not pg.playing_path:
            self.hide()
            self.cover_for = None
            return
        p = pg.player
        if self.cover_for != pg.playing_path:
            self._load_cover(pg.playing_path)
        name = pg.now_name()
        if self.title.text() != name:
            self.title.setText(name)
            self.title.setToolTip(name)
        dur, pos = p.duration, p.position
        if dur and not self.seeking:
            self.seek.setValue(int(min(1.0, pos / dur) * 1000))
        self.time.setText(f"{fmt_dur(pos) or '0:00'} / {fmt_dur(dur) or '0:00'}")
        state = "play" if p.paused else "pause"
        if getattr(self, "_state", None) != state:          # a new icon means a redraw: only when it changes
            self._state = state
            self.b_play.setIcon(self.icons[state])
        if not self.isVisible():
            self.show()
