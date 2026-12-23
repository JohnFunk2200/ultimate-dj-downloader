"""Main window: sidebar + the YouTube / SoundCloud / Spotify / Tidal / Convert pages, and all the logic."""

import json
import re
import sys
import shlex
import subprocess
import time
import uuid
from collections import deque
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QLocale, QPoint, Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices, QKeySequence, QShortcut
from PySide6.QtWidgets import (QApplication, QDialog, QFileDialog, QFrame, QGridLayout, QHBoxLayout, QMainWindow,
                               QMenu, QStackedWidget, QVBoxLayout, QWidget)

from . import APP_REPO, APP_TITLE, __version__, net, soulseek, tidal_api, tools
from .music import Music, Player, bundled_track
from .dialogs import PRINT_FMT, SearchDialog, SoulseekDialog, ToolsDialog, ask_link
from .options import (AUDIO_FORMATS, AUDIO_QUALITIES, BROWSERS, CODECS, CONTAINERS, LOSSLESS_AUDIO,
                      MATCH_SOURCES, VIDEO_QUALITIES)
from .paths import CONFIG_DIR, IS_WIN, LOG_DIR, SETTINGS_FILE, TEMP_DIR, downloads_dir
from .runner import Runner, in_thread
from .services import (Obj, cover_url, cut_args, cut_range, dur_filter_args, fmt_diff, fmt_dur, fmt_quality, fmt_vcodec, meta_value,
                       extract_links, read_playlist_file, safe_name, search_args, search_query, site_of, song_name,
                       save_spotify_cache, spotify_tracks, tidal_tracks, to_float, yt_block)
from .backdrop import Backdrop, Visualizer
from .theme import T, app_icon, hacker, light, theme_name
from .widgets import (ElidedLabel, LogView, Logo, Marquee, NavItem, Scanlines, SpeakerButton, Table, button, card,
                      check, combo,
                      field, hbox, label, line_color, line_edit, progress, set_kind, set_progress, set_status,
                      status_color)

SONG_STATES = {
    "pending": ("Not checked", "Muted"), "checking": ("Checking...", "Sub"),
    "found": ("Found - YouTube Music", "Success"), "found-yt": ("Found - YouTube (check it)", "Warn"),
    "missing": ("Not found", "Danger"), "manual": ("Your choice", "Accent"), "skip": ("Skipped", "Muted"),
    "exists": ("Already in folder", "Sub"), "downloading": ("Downloading...", "Text"),
    "done": ("Downloaded", "Success"), "failed": ("Download failed", "Danger"), "available": ("Available", "Text"),
    "original": ("Original file", "Success"), "freedl": ("Free DL - log in for original", "Warn"),
    "locked": ("Locked (DRM)", "Danger"), "unavailable": ("Not available", "Danger"),
    "owned": ("Already in your library", "Sub"), "done-check": ("Downloaded - check quality", "Warn"),
    "done-fake": ("Downloaded - fake quality", "Danger"),
    "found-slsk": ("Found - Soulseek", "Success"), "not-slsk": ("Not on Soulseek", "Warn"),
}
LOCKED_STATES = {"found": ("Locked -> YouTube Music", "Success"), "found-yt": ("Locked -> YouTube (check it)", "Warn"),
                 "missing": ("Locked - not found", "Danger")}
SC_SOURCES = {"SoundCloud - locked tracks from Soulseek, then YouTube Music": "slsk-locked",
              "Soulseek first (FLAC / 320) - then SoundCloud": "slsk-first",
              "SoundCloud - locked tracks from YouTube Music": "ytm-locked",
              "SoundCloud only (leave locked tracks out)": "none"}
SONG_COLS = [("#", 58), ("Song", 240), ("Length", 58), ("Result", 160), ("Source", 108), ("Match", 120)]
PLAYLIST_RE = re.compile(r"/playlist\b|/channel/|/c/|/user/|youtube\.com/@[^/?]+(/(videos|streams|shorts|featured))?/?$")
OUTDATED_RE = re.compile(r"latest version|yt-dlp -U|nsig extraction failed|Signature extraction failed|"
                         r"Unable to extract|Failed to extract any player response|HTTP Error 403", re.I)
AUTO_CHECK_EVERY = 3 * 3600   # seconds between automatic yt-dlp update checks


def describe_link(link, short=False):
    """'SoundCloud set', 'YouTube playlist', 'Spotify album', 'Album', 'Search'... for the bar and Recent."""
    link = (link or "").strip()
    if link.startswith("album: "):
        return "Album" if short else "Album \u00b7 " + link[7:]
    if link.startswith("search: "):
        return "Search" if short else "Search \u00b7 " + link[8:]
    if link.startswith("upgrade: "):
        return "Upgrade"
    if not re.match(r"^https?://", link) and Path(link).is_file():
        return "Playlist file" if short else f"Playlist file \u00b7 {Path(link).name}"
    links = extract_links(link)
    if len(links) > 1:
        return f"{len(links)} links"
    u = links[0] if links else link
    site = site_of(u)
    if site == "sc":
        kind = ("SoundCloud set" if "/sets/" in u else "SoundCloud likes" if "/likes" in u else
                "SoundCloud artist" if re.match(r"^https?://(m\.)?soundcloud\.com/[^/?#]+/?(tracks|albums|popular-tracks)?/?([?#].*)?$", u)
                else "SoundCloud track")
    elif site in ("sp", "td"):
        name = "Spotify" if site == "sp" else "TIDAL"
        m = re.search(r"/(track|album|playlist|mix)/", u)
        kind = f"{name} {({'track': 'song'}).get(m.group(1), m.group(1)) if m else 'link'}"
    elif re.search(r"youtu\.?be", u):
        kind = ("YouTube playlist" if re.search(r"[?&]list=", u) and not re.search(r"[?&]v=", u) else
                "YouTube channel" if re.search(r"/(channel|c|user)/|youtube\.com/@", u) else "YouTube video")
    else:
        host = re.sub(r"^https?://(www\.)?", "", u).split("/")[0]
        kind = host or "Link"
    if short:
        return kind
    tail = re.sub(r"^https?://(www\.)?", "", u)
    return f"{kind} \u00b7 {tail[:60]}"


def move_to_trash(path):
    """Moves a file to the Trash / Recycle Bin. True when it worked."""
    from PySide6.QtCore import QFile
    try:
        res = QFile.moveToTrash(str(path))
    except Exception:  # noqa: BLE001
        return False
    return bool(res[0] if isinstance(res, tuple) else res)


def val(cb, table):
    return table.get(cb.currentText())


def join_args(args):
    return subprocess.list2cmdline(args) if IS_WIN else shlex.join(args)


# =====================================================================
#  Page widgets
# =====================================================================
class SitePage(QWidget):
    """Shared skeleton of the four download pages. Option widgets are added by the builders below."""

    def __init__(self, win, key, title, subtitle, placeholder, with_songs=False):
        super().__init__()
        self.win, self.key = win, key
        # option widgets (None when a page doesn't have them)
        for n in ("check", "quality", "view_songs", "view_log", "btn_search", "btn_paste", "btn_skip", "list",
                  "mode_video", "mode_audio", "pl", "items", "vq", "cont", "codec", "afmt", "aq", "cookies", "folder",
                  "number", "skip", "thumb", "meta", "chap", "subs", "sponsor", "fallback", "source", "slsk_q", "sc_src", "album_job",
                  "slsk_row", "cut_from", "cut_to"):
            setattr(self, n, None)
        self.mode, self.songs, self.songs_url, self.songs_name, self.unread = "video", None, "", "", 0
        self.check_items = []      # (widget, wide) in the ticks grid
        self.auto_download = False  # Update: Check, then Download by itself

        self.title_text, self.subtitle_text = title, subtitle
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 10, 0, 0)
        v.setSpacing(0)

        # The link itself is typed / pasted / dropped in the bar at the top of the window; it is kept here
        # (hidden) so every step - Check, song list, Download - works on "this page's link".
        self.url = line_edit("", placeholder)
        self.url.setParent(self)
        self.url.hide()
        self.setAcceptDrops(True)
        self.paste = button("Paste", w=90, h=30)
        self.paste.setParent(self)
        self.paste.hide()
        self.open_file = None
        self.dir = line_edit(downloads_dir())
        self.browse, self.open = button("Browse...", w=104, h=30), button("Open", w=90, h=30)
        lb2 = label("Save to", "semi")
        lb2.setFixedWidth(64)
        lc, ll = card(margins=(16, 10, 16, 10), spacing=10)
        self.save_row = QWidget()
        self.save_row.setLayout(hbox(lb2, self.dir, self.browse, self.open))
        ll.addWidget(self.save_row)
        # Music goes into the music folder (sorted Artist / Album, one best copy per song); 'Save to' is for videos
        self.mf_row = QWidget()
        lb3 = label("Music to", "semi")
        lb3.setFixedWidth(64)
        self.mf_path = ElidedLabel("", "small")
        self.mf_path.setToolTip("Every song goes into your music folder, sorted by artist and album - "
                                "one best-quality copy per song. Playlists you download show up in the Library.")
        self.mf_change, self.mf_open = button("Change...", w=104, h=30), button("Open", w=90, h=30)
        self.mf_row.setLayout(hbox(lb3, self.mf_path, self.mf_change, self.mf_open, win.help_button("music")))
        self.mf_change.clicked.connect(lambda: win.change_music_folder())
        self.mf_open.clicked.connect(lambda: win.open_folder(str(win.mf.archive if win.mf.archive.exists() else win.mf.root)))
        ll.addWidget(self.mf_row)
        v.addWidget(lc)
        v.addSpacing(10)

        self.opt_card, ol = card(None, margins=(16, 10, 16, 12), spacing=10)
        self.opt_toggle = button("", "caption", h=None)
        self.opt_toggle.clicked.connect(lambda: self.set_options_open(not self.opt_body.isVisible()))
        ol.addWidget(self.opt_toggle)
        self.opt_body = QWidget()
        ob = QVBoxLayout(self.opt_body)
        ob.setContentsMargins(0, 0, 0, 0)
        ob.setSpacing(10)
        self.fields = QGridLayout()
        self.fields.setHorizontalSpacing(24)
        self.fields.setVerticalSpacing(10)
        self.fields.setColumnStretch(0, 1)
        self.fields.setColumnStretch(1, 1)
        self.checks = QGridLayout()
        self.checks.setHorizontalSpacing(8)
        self.checks.setVerticalSpacing(6)
        for i in range(4):
            self.checks.setColumnStretch(i, 1)
        ob.addLayout(self.fields)
        ob.addSpacing(4)
        ob.addLayout(self.checks)
        ol.addWidget(self.opt_body)
        self.set_options_open(True)
        v.addWidget(self.opt_card)
        v.addSpacing(14)

        self.go = button("Download", "primary", 150, 40)
        row = [self.go]
        if with_songs:
            self.check = button("Check", w=104, h=40)
            row.append(self.check)
        else:
            self.quality = button("Check quality", w=124, h=40)
            row.append(self.quality)
        self.cancel = button("Cancel", w=96, h=40)
        self.cancel.setEnabled(False)
        row.append(self.cancel)
        self.to_lib = button("Library \u203a", "ghost", w=96, h=40)
        self.to_lib.setToolTip("Open the Library (recent downloads first) to fix tags and cover art")
        self.to_lib.clicked.connect(lambda: win.show_library_recent())
        row.append(self.to_lib)
        self.status = ElidedLabel("Ready", "status")
        self.bar = progress()
        sv = QVBoxLayout()
        sv.setSpacing(8)
        sv.setContentsMargins(10, 0, 0, 0)
        sv.addWidget(self.status)
        sv.addWidget(self.bar)
        v.addLayout(hbox(*row, sv, spacing=8))
        v.addSpacing(14)

        if with_songs:
            self.view_songs, self.view_log = button("Songs", w=84, h=28), button("Log", "primary", 64, 28)
            self.tick_all, self.tick_none = button("Tick all", "ghost", w=84, h=28), button("Untick all", "ghost", w=96, h=28)
            self.btn_search, self.btn_paste, self.btn_skip = (button("Search...", w=100, h=28),
                                                              button("Paste link...", w=124, h=28),
                                                              button("Skip / unskip", w=124, h=28))
            v.addLayout(hbox(self.view_songs, self.view_log, 6, self.tick_all, self.tick_none, "stretch",
                             self.btn_search, self.btn_paste, self.btn_skip))
            v.addSpacing(8)

        logc, logl = card(margins=(12, 10, 6, 10))
        self.stack = QStackedWidget()
        self.log = LogView(win.file_sink)
        self.stack.addWidget(self.log)
        if with_songs:
            self.list = Table(SONG_COLS, checkable=True)
            self.list.toggled.connect(lambda row, on: win.song_tick(self, [row], on))
            self.list.setContextMenuPolicy(Qt.CustomContextMenu)
            self.list.customContextMenuRequested.connect(self._menu)
            self.list.doubleClicked.connect(lambda *_: win.song_search(self))
            for key in (Qt.Key_Delete, Qt.Key_Backspace):
                sc = QShortcut(QKeySequence(key), self.list, activated=lambda: win.song_skip(self))
                sc.setContext(Qt.WidgetShortcut)
            self.stack.addWidget(self.list)
        logl.addWidget(self.stack)
        v.addWidget(logc, 1)

        # wiring
        self.paste.clicked.connect(self._paste)
        self.browse.clicked.connect(lambda: win.select_folder(self.dir))
        self.open.clicked.connect(lambda: win.open_folder(self.dir.text().strip()))
        self.cancel.clicked.connect(lambda: win.cancel_for(self))
        self.go.clicked.connect(lambda: win.invoke_download(self))
        self.url.returnPressed.connect(lambda: win.invoke_download(self))
        if self.check:
            self.check.clicked.connect(lambda: win.invoke_check(self))
            self.view_songs.clicked.connect(lambda: win.show_song_view(self, True))
            self.view_log.clicked.connect(lambda: win.show_song_view(self, False))
            self.btn_search.clicked.connect(lambda: win.song_search(self))
            self.btn_paste.clicked.connect(lambda: win.song_paste(self))
            self.btn_skip.clicked.connect(lambda: win.song_skip(self))
            self.tick_all.clicked.connect(lambda: win.song_tick(self, None, True))
            self.tick_none.clicked.connect(lambda: win.song_tick(self, None, False))
            self.tick_all.setToolTip("Download every song in the list")
            self.tick_none.setToolTip("Untick everything - then tick just the songs you want")
            self.url.textChanged.connect(lambda *_: win.reset_songs_if_stale(self))
        if self.quality:
            self.quality.clicked.connect(lambda: win.invoke_quality_check(self))

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls() or e.mimeData().hasText():
            e.acceptProposedAction()

    def dropEvent(self, e):
        self.win.drop_on_page(self, e.mimeData())

    def set_options_open(self, open_):
        """The Options panel folds away (click OPTIONS) so the song list gets the room."""
        self.opt_body.setVisible(open_)
        self.opt_toggle.setText(("▾  OPTIONS" if open_ else "▸  OPTIONS   (click to change format, quality, folders...)"))

    def _paste(self):
        clip = QApplication.clipboard().text().strip()
        links = extract_links(clip)
        if len(links) > 1:                      # e.g. all songs copied from the Spotify app
            self.url.setText(" ".join(links))
            set_status(self.status, f"{len(links)} links pasted - press Check or Download", "muted")
        elif clip:
            self.url.setText(clip)
        self.url.setFocus()

    def _menu(self, pos):
        m = QMenu(self)
        for text, fn in (("Search...", self.win.song_search), ("Paste link...", self.win.song_paste),
                         ("Open match in browser", self.win.song_open), ("Skip / unskip", self.win.song_skip)):
            m.addAction(text, lambda fn=fn: fn(self))
        m.exec(self.list.viewport().mapToGlobal(pos))

    def add_audio_fields(self, row):
        self.afmt, self.aq = combo(AUDIO_FORMATS), combo(AUDIO_QUALITIES)
        self.f_afmt, self.f_aq = field("Audio format", self.afmt), field("Audio quality", self.aq)
        self.fields.addWidget(self.f_afmt, row, 0)
        self.fields.addWidget(self.f_aq, row, 1)
        self.afmt.currentIndexChanged.connect(self.update_aq)

    def update_aq(self, *_):
        if self.afmt:
            self.aq.setEnabled(val(self.afmt, AUDIO_FORMATS) not in LOSSLESS_AUDIO)

    def add_checks(self, specs, start_row=0):
        for i, (name, text, on) in enumerate(specs):
            cb = check(text, on)
            setattr(self, name, cb)
            self.check_items.append((cb, False))
        self.reflow_checks()

    def add_wide(self, w):
        """A row of its own under the ticks (a note, a longer option)."""
        self.check_items.append((w, True))
        self.reflow_checks()

    def reflow_checks(self):
        """The visible ticks fill the grid from the top left - no holes when some are hidden for this link."""
        g = self.checks
        for w, _ in self.check_items:
            g.removeWidget(w)
        i = 0
        for w, wide in self.check_items:
            hidden = w.parent() is not None and w.isHidden()     # not placed yet = not hidden on purpose
            if not wide and not hidden:
                g.addWidget(w, i // 4, i % 4)
                i += 1
        row = (i + 3) // 4
        for w, wide in self.check_items:
            if wide:
                g.addWidget(w, row, 0, 1, 4)
                row += 1


def build_youtube(win):
    c = SitePage(win, "yt", "YouTube", "Videos, music, playlists and channels from YouTube - and 1000+ other sites yt-dlp supports.",
                 "Paste a YouTube link (video, playlist, channel) or a link from another site")
    c.mode_video, c.mode_audio = button("Video", "primary", h=30), button("Audio only", h=30)
    c.fields.addWidget(field("Download", hbox(c.mode_video, c.mode_audio)), 0, 0)
    c.pl = combo(["Only this video", "Whole playlist", "Selected items"])
    c.items = line_edit("", "e.g. 1-10, 15")
    c.items.hide()
    c.fields.addWidget(field("Playlist", hbox(c.pl, c.items)), 0, 1)
    c.vq, c.cont, c.codec = combo(VIDEO_QUALITIES), combo(CONTAINERS), combo(CODECS)
    c.vq.setCurrentIndex(3)
    c.f_vq, c.f_cont, c.f_codec = field("Video quality", c.vq), field("File format", c.cont), field("Video codec", c.codec)
    c.fields.addWidget(c.f_vq, 1, 0)
    c.fields.addWidget(c.f_cont, 1, 1)
    c.add_audio_fields(1)
    c.fields.addWidget(c.f_codec, 2, 0)
    c.cookies = combo(BROWSERS)
    c.fields.addWidget(field("Browser login  (private / age-restricted / members-only)",
                             hbox(c.cookies, win.help_button("youtube"))), 2, 1)
    c.cut_from, c.cut_to = line_edit("", "start  e.g. 1:02:30"), line_edit("", "end  e.g. 1:10:00")
    for e in (c.cut_from, c.cut_to):
        e.setMaximumWidth(170)
        e.setToolTip("Download only this part of the video. Leave start empty to begin at 0:00, end empty to go "
                     "to the end. Formats: 90, 1:30, 1:02:30 or 1h2m30s. Cut to the exact second (a bit slower).")
    c.cut_clear = button("Clear", "ghost", h=28)
    c.cut_clear.clicked.connect(lambda: (c.cut_from.clear(), c.cut_to.clear()))
    c.fields.addWidget(field("Only a part  (optional - cut a long video or mix)",
                             hbox(c.cut_from, label("to", "small"), c.cut_to, c.cut_clear, "stretch")), 3, 0, 1, 2)
    c.add_checks([("folder", "Playlist folder", True), ("number", "Number the files", False),
                  ("skip", "Skip downloaded ones", False), ("thumb", "Embed cover art", True),
                  ("meta", "Embed tags", True), ("chap", "Embed chapters", False),
                  ("subs", "Subtitles (English)", False), ("sponsor", "Cut sponsor segments", False)])
    c.mode_video.clicked.connect(lambda: win.set_yt_mode("video"))
    c.mode_audio.clicked.connect(lambda: win.set_yt_mode("audio"))
    c.pl.currentIndexChanged.connect(lambda i: c.items.setVisible(i == 2))

    def url_changed(u):
        is_list = (re.search(r"[?&]list=", u) and not re.search(r"[?&]v=", u)) or PLAYLIST_RE.search(u)
        if is_list and c.pl.currentIndex() == 0:
            c.pl.setCurrentIndex(1)
    c.url.textChanged.connect(url_changed)
    c.skip.setToolTip('Remembers finished downloads in "downloaded.txt" in the save folder and skips them next time.')
    c.sponsor.setToolTip("Removes sponsor segments using SponsorBlock.")
    c.cookies.setToolTip("Uses your browser login. Close Chrome/Edge first; Firefox works best.")
    return c


def build_soundcloud(win):
    c = SitePage(win, "sc", "SoundCloud", "Tracks, sets (playlists), albums, likes and whole artist pages - saved as audio files.",
                 "Paste a SoundCloud link (track, set, artist page, likes...)", True)
    c.add_audio_fields(0)
    c.items = line_edit("", "e.g. 1-10, 15, 20-")
    c.fields.addWidget(field("Only these items  (optional - leave empty for all)", c.items), 1, 0)
    c.cookies = combo(BROWSERS)
    c.fields.addWidget(field("Browser login  (original files of Free DL tracks / Go+)",
                             hbox(c.cookies, win.help_button("settings"))), 1, 1)
    c.add_checks([("folder", "Playlist folder", True), ("number", "Number the files", False),
                  ("skip", "Skip songs I already have", True), ("thumb", "Embed cover art", True),
                  ("meta", "Embed tags", True)])
    c.sc_src = combo(SC_SOURCES)
    c.sc_src.setToolTip("Locked tracks (SoundCloud Go+ / label releases, only a preview plays) can't be downloaded "
                        "from SoundCloud. The app finds them on Soulseek or YouTube Music by artist, title and "
                        "length. 'Soulseek first' tries Soulseek for every track (FLAC / 320 kbps) and only takes "
                        "SoundCloud's own file when Soulseek doesn't have it.")
    c.fields.addWidget(field("Find the songs on", hbox(c.sc_src, win.help_button("quality"))), 2, 0)
    c.slsk_q = combo(soulseek.QUALITY)
    c.slsk_q.setToolTip("Which files to prefer on Soulseek. Every file gets a real-quality check after download.")
    c.slsk_login = button("Soulseek login...", "ghost", w=150, h=30)
    c.slsk_login.clicked.connect(lambda: win.soulseek_login())
    c.slsk_row = field("Soulseek: prefer", hbox(c.slsk_q, c.slsk_login, win.help_button("soulseek")))
    c.fields.addWidget(c.slsk_row, 2, 1)
    c.sc_src.currentIndexChanged.connect(lambda *_: c.slsk_row.setVisible(win.sc_mode(c).startswith("slsk")))
    return c


def build_match(win, key, title, subtitle, placeholder, note):
    c = SitePage(win, key, title, subtitle, placeholder, True)
    c.add_audio_fields(0)
    c.source = combo(MATCH_SOURCES)
    c.fields.addWidget(field("Find the songs on", hbox(c.source, win.help_button("quality"))), 1, 0)
    c.cookies = combo(BROWSERS)
    c.fields.addWidget(field("YouTube login  (Premium = 256 kbps audio)", hbox(c.cookies, win.help_button("youtube"))),
                       1, 1)
    c.slsk_q = combo(soulseek.QUALITY)
    c.slsk_q.setToolTip("Which files to prefer on Soulseek. Soulseek files keep their own format (FLAC / MP3) unless "
                        "you chose AIFF above. Every file gets a real-quality check after download.")
    c.slsk_login = button("Soulseek login...", "ghost", w=150, h=30)
    c.slsk_login.clicked.connect(lambda: win.soulseek_login())
    c.slsk_row = field("Soulseek: prefer", hbox(c.slsk_q, c.slsk_login, win.help_button("soulseek")))
    c.fields.addWidget(c.slsk_row, 2, 0, 1, 2)
    c.source.currentIndexChanged.connect(lambda *_: c.slsk_row.setVisible("slsk" in (val(c.source, MATCH_SOURCES) or [])))
    c.slsk_row.setVisible(False)
    c.add_checks([("folder", "Album / playlist folder", True), ("number", "Number the files", False),
                  ("skip", "Skip songs I already have", True), ("thumb", "Embed cover art", True),
                  ("meta", "Embed tags", True)])
    c.skip.setToolTip("Skips a song when it is already in your music folder - or anywhere in your Library "
                      "(the folders on the Library page), matched by artist and title. It still goes in the playlist.")
    c.add_wide(label(note, "small", wrap=True))
    return c


# =====================================================================
#  Main window
# =====================================================================
class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(APP_TITLE)
        if not (sys.platform == "darwin" and getattr(sys, "frozen", False)):
            self.setWindowIcon(app_icon())
        self.runner = Runner(self)
        self.busy = self.cancelled = False
        self.file_log = None
        self.run_start = datetime.now()
        self.run = Obj()
        self.last_log_file = None
        self.src_file = str(TEMP_DIR / f"ytgui-src-{uuid.uuid4().hex}.txt")
        self.src_pending = False
        self.mt = self.chk = self.qc = None
        self.update_pending = False
        self.current_page = "yt"
        self.job_ctx = None            # the page (or Convert) whose job is running
        self.job_queue = deque()       # (page, start function, what) waiting for their turn
        self.prefs = {"PlayerVolume": 0.8, "LibraryFolders": [], "Rbxport": "", "RenamePattern": "", "RekordboxXml": "", "Theme": "space", "Music": True, "Volume": 0.35, "MusicFile": "", "MusicFiles": {}, "Intro": True, "MovingBg": True,
                      # every key must be listed here, or it isn't read back after a restart
                      "SlskUser": "", "SlskPass": "", "SlskPort": 0, "SlskAuto": False,
                      "Shuffle": False, "Repeat": "off", "AlbumSort": "Artist",
                      "MusicRoot": "", "Welcomed": "", "RbxPlaylists": {}, "Recent": []}
        from .archive import MusicFolder
        self.mf = MusicFolder()
        self.mf.trash = move_to_trash
        self.music = Music()
        self.player = Player()

        root = Backdrop()
        self.backdrop = root
        h = QHBoxLayout(root)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(0)
        self.setCentralWidget(root)
        h.addWidget(self._build_sidebar())
        right = QVBoxLayout()
        right.setContentsMargins(0, 0, 0, 0)
        right.setSpacing(0)
        self.ticker = Marquee()
        self.speaker = SpeakerButton()
        self.speaker.clicked.connect(lambda: self.toggle_music(not self.prefs["Music"]))
        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        top.setSpacing(0)
        top.addWidget(self.ticker, 1)
        self.btn_look = button("\u2600  LIGHT" if not light() else "\u263e  DARK", "ghost", h=28)
        self.btn_look.setToolTip("Switch between the dark Space look and the light Y2K look (the app restarts)")
        self.btn_look.clicked.connect(self.choose_theme)
        top.addWidget(self.btn_look)
        top.addWidget(self.speaker)
        right.addLayout(top)
        QShortcut(QKeySequence("Ctrl+M"), self, activated=lambda: self.toggle_music(not self.prefs["Music"]))
        right.addWidget(self._build_cmdbar())
        self.stack = QStackedWidget()
        right.addWidget(self.stack, 1)
        h.addLayout(right, 1)
        if T["scanlines"]:
            self.scan = Scanlines(root)

        from .convert_page import ConvertPage
        self.yt = build_youtube(self)
        self.sc = build_soundcloud(self)
        self.sp = build_match(self, "sp", "Spotify", "Songs, albums and playlists from Spotify - each song is found on "
                              "YouTube Music or Soulseek and tagged with the Spotify info.",
                              "Paste or drop Spotify links (track, album, playlist) - or open a playlist file",
                              "Check previews every song first. Over 100 songs in a playlist? Copy all songs in the "
                              "Spotify app (Ctrl+A, Ctrl+C) and Paste, or open an exportify.net file.")
        self.td = build_match(self, "td", "Tidal", "Tracks, albums and playlists from TIDAL - each song is found on "
                              "YouTube Music or Soulseek and tagged with the TIDAL info.",
                              "Paste or drop TIDAL links (track, album, playlist) - or open a playlist file",
                              "Check previews every song first; missing ones can be fixed with Search or Paste link. "
                              + ("Whole playlists and albums, any length." if tidal_api.available()
                                 else "Public TIDAL playlists show max 12 songs."))
        self.cv = ConvertPage(self)
        self.ctxs = {"yt": self.yt, "sc": self.sc, "sp": self.sp, "td": self.td}
        self.activity_timer = QTimer(self)
        self.activity_timer.timeout.connect(lambda: self.update_activity() if self.busy or self.job_queue else None)
        self.activity_timer.start(500)
        self.pages = {**self.ctxs, "cv": self.cv}
        self.dl_page = self._build_download_page()
        from .library_page import LibraryPage
        self.libpage = LibraryPage(self)
        self.pages["lib"] = self.libpage
        from .library_page import MiniPlayer
        self.mini = MiniPlayer(self.libpage)
        self.mini_slot.addWidget(self.mini)
        from .guide import GuidePage
        self.guide = GuidePage(self)
        self.pages["guide"] = self.guide
        self.stack.addWidget(self.dl_page)
        self.stack.addWidget(self.libpage)
        self.stack.addWidget(self.cv)
        self.stack.addWidget(self.guide)
        for c in self.ctxs.values():
            c.url.textChanged.connect(lambda *_: self.update_badge())

        self.setMinimumSize(1000, 680)
        self.resize(1040, 820)
        self.start_page = "yt"
        self.load_settings()
        self.set_music_root(self.prefs.get("MusicRoot") or None)
        self.libpage.listen.apply_prefs()      # shuffle / repeat / album sort from the saved settings
        self.backdrop.set_moving(self.prefs.get("MovingBg", True))
        self.set_yt_mode(self.yt.mode)
        for c in self.ctxs.values():
            c.update_aq()
            if c.list:
                self.show_song_view(c, False)
        self.cv.update_controls()
        self.cv.update_count()

    # ------------------------------------------------------------ sidebar
    def _build_sidebar(self):
        side = QFrame()
        side.setObjectName("side")
        side.setFixedWidth(200)
        v = QVBoxLayout(side)
        v.setContentsMargins(12, 20, 12, 14)
        v.setSpacing(4)
        brand = {"y2k": ("ultimate", "~*dj downloader*~")}.get(theme_name(), ("ULTIMATE", "DJ DOWNLOADER"))
        v.addLayout(hbox(6, Logo(30), 6, label(brand[0], "brand"), "stretch"))
        sub = label(brand[1], "brand2")
        sub.setContentsMargins(6, 2, 0, 0)
        v.addWidget(sub)
        v.addSpacing(18)
        self.nav = {}

        def cap(t):
            lb = label(t, "caption")
            lb.setContentsMargins(12, 0, 0, 4)
            v.addWidget(lb)
        cap("MENU")
        for key, text, color in (("dl", "Download", "Accent"), ("lib", "Library", "Glow"), ("cv", "Convert", "Hot"),
                                 ("guide", "Guide", "Accent")):
            self.nav[key] = NavItem(key, text, color)
            self.nav[key].clicked.connect(self.show_page)
            v.addWidget(self.nav[key])
        v.addStretch(1)
        self.app_update = button("", "link", h=None)
        self.app_update.hide()
        self.app_update.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(self.app_update.property("url"))))
        v.addWidget(self.app_update)
        self.tool_label = label("", "small", wrap=True)
        self.tool_label.setContentsMargins(4, 0, 0, 6)
        v.addWidget(self.tool_label)
        self.viz = Visualizer(self.audible_samples)
        v.addWidget(self.viz)
        self.mini_slot = QVBoxLayout()               # the Library's mini player goes here (made with the Library)
        self.mini_slot.setContentsMargins(0, 6, 0, 0)
        v.addLayout(self.mini_slot)
        v.addSpacing(6)
        self.btn_music = button("", "ghost", h=30)
        self.btn_music.clicked.connect(self.music_menu)
        v.addWidget(self.btn_music)
        v.addSpacing(6)
        self.btn_logs = button("Open logs folder", h=34)
        self.btn_tools = button("Tools && updates", h=34)
        self.btn_logs.clicked.connect(lambda: (LOG_DIR.mkdir(parents=True, exist_ok=True), self.open_folder(str(LOG_DIR))))
        self.btn_tools.clicked.connect(lambda: ToolsDialog(self).exec())
        v.addWidget(self.btn_logs)
        v.addSpacing(6)
        v.addWidget(self.btn_tools)
        return side

    # ------------------------------------------------------------ command bar: paste ANY link / drop a file
    def _build_cmdbar(self):
        win = self

        class CmdBar(QFrame):
            def dragEnterEvent(self, e):
                if e.mimeData().hasUrls() or e.mimeData().hasText():
                    e.acceptProposedAction()

            def dropEvent(self, e):
                md = e.mimeData()
                files = [u.toLocalFile() for u in md.urls() if u.isLocalFile()]
                win.cmd_submit(files[0] if files else (md.text() or " ".join(u.toString() for u in md.urls())))

        bar = CmdBar()
        bar.setObjectName("cmdbar")
        bar.setAcceptDrops(True)
        outer = QVBoxLayout()
        outer.setContentsMargins(24, 14, 24, 0)
        hl = QHBoxLayout(bar)
        hl.setContentsMargins(12, 8, 8, 8)
        hl.setSpacing(8)
        prompt = label(">_" if hacker() else "", None)
        prompt.setObjectName("prompt")
        self.cmd = line_edit("", "paste ANY link, drop a file - or type a song / album to search for it")
        self.cmd.setAcceptDrops(False)
        self.cmd.setMinimumHeight(34)
        b_paste, b_go = button("Paste", w=80, h=34), button("GO", "primary", 70, 34)
        b_file = button("Open file...", w=110, h=34)
        b_file.setToolTip("A playlist file: CSV from exportify.net, TuneMyMusic or Soundiiz, or a text file with one "
                          "song link per line. Audio / video files go to Convert.")
        b_file.clicked.connect(self.cmd_open_file)
        self.b_recent = button("Recent  \u25be", w=96, h=34)
        self.b_recent.setToolTip("The links and albums you had here lately")
        self.b_recent.clicked.connect(self.recent_menu)
        b_paste.clicked.connect(lambda: self.cmd_submit(QApplication.clipboard().text()))
        b_go.clicked.connect(lambda: self.cmd_submit(self.cmd.text()))
        self.cmd.returnPressed.connect(lambda: self.cmd_submit(self.cmd.text()))
        if hacker():
            hl.addWidget(prompt)
        hl.addWidget(self.cmd, 1)
        hl.addWidget(self.b_recent)
        hl.addWidget(b_file)
        hl.addWidget(b_paste)
        hl.addWidget(b_go)
        outer.addWidget(bar)
        self.cmd_hint = ElidedLabel("", "small")
        self.cmd_hint.setContentsMargins(4, 4, 0, 0)
        outer.addWidget(self.cmd_hint)
        w = QWidget()
        w.setLayout(outer)
        return w

    # ------------------------------------------------------------ Recent + search by name
    def add_recent(self, url, text):
        if not url or url.startswith("upgrade:"):
            return
        rec = [r for r in self.prefs.get("Recent") or [] if isinstance(r, dict) and r.get("url") != url]
        self.prefs["Recent"] = [{"url": url, "text": text[:90]}] + rec[:14]

    def recent_menu(self):
        m = QMenu(self)
        rec = [r for r in self.prefs.get("Recent") or [] if isinstance(r, dict) and r.get("url")]
        if not rec:
            a = m.addAction("Nothing yet - links and albums you load show up here")
            a.setEnabled(False)
        for r in rec:
            m.addAction(r.get("text") or r["url"], lambda u=r["url"]: self.cmd_submit(u))
        if rec:
            m.addSeparator()
            m.addAction("Clear the list", lambda: self.prefs.update(Recent=[]))
        m.exec(self.b_recent.mapToGlobal(self.b_recent.rect().bottomLeft()))

    def cmd_search(self, text):
        from .search_ui import CatalogSearch
        d = CatalogSearch(self, text)
        d.exec()
        if not d.choice:
            return
        kind, val_, q = d.choice
        self.cmd.clear()
        if kind == "album":
            self.load_album(val_)
        else:
            for i, tr in enumerate(val_, 1):
                tr.num = i
            name = song_name(val_[0]) if len(val_) == 1 else f"Search: {q}"
            self.load_catalog_list(name, f"search: {q} ({len(val_)} song{'s' if len(val_) != 1 else ''})", val_)

    def load_album(self, album):
        from . import catalog
        set_status(self.cmd_hint, "Reading the album's tracklist...", "muted")

        def done(songs, err):
            if err or not songs:
                set_status(self.cmd_hint, f"Couldn't read the album's tracklist: {err or 'it is empty'}", "error")
                return
            url = f"album: {album.artist} - {album.title}" + (f" ({album.year})" if album.year else "")
            self.load_catalog_list(f"{album.artist} - {album.title}", url, songs,
                                   Obj(artist=album.artist, title=album.title, tracks=len(songs)))
            self.add_recent(f"{album.src}:{album.id}", f"Album \u00b7 {album.artist} - {album.title}")
        in_thread(lambda _: catalog.album_tracks(album), done)

    def load_catalog_list(self, name, url, songs, album=None):
        """Songs / an album from the catalog search -> a song list on the Spotify page, downloaded right away."""
        c = self.sp
        if self.page_is_taken_msg(c):
            return
        for i, tr in enumerate(songs, 1):
            tr.status, tr.url, tr.url_source, tr.match_title, tr.match_dur, tr.src_q = "pending", "", "", "", 0, ""
            tr.num = tr.num or i
            tr.folder = tr.folder or ""
        c.url.setText(url)
        c.songs, c.songs_url, c.songs_name, c.unread, c.album_job = songs, url, name, 0, album
        self.show_page("sp")
        self.show_songs(c)
        self.show_song_view(c, True)
        set_status(self.cmd_hint, (f"Album: {len(songs)} songs" if album else f"{len(songs)} song(s)") +
                   " - downloading (untick songs and press Download again to change it)", "muted")
        self.invoke_download(c)

    def show_library_recent(self):
        self.show_page("lib")
        self.libpage.filter.setCurrentText("Added in the last 7 days")
        self.libpage.rescan()

    def page_is_taken_msg(self, c):
        if self.is_taken(c):
            what = "is busy" if c is self.job_ctx else "is waiting in the queue"
            set_status(self.cmd_hint, f"{self.page_name(c)} {what} with another link - wait until it is done "
                                      "(or press Cancel there)", "warn")
            self.show_page([k for k, v in self.ctxs.items() if v is c][0])
            return True
        return False

    def cmd_open_file(self):
        path, _ = QFileDialog.getOpenFileName(self, "Open a playlist file (or media to convert)", downloads_dir(),
                                              "Playlist files (*.csv *.tsv *.txt);;All files (*)")
        if path:
            self.cmd_submit(str(Path(path)))

    def cmd_submit(self, text):
        """Works out what was pasted / dropped, opens the right page and starts the next step."""
        text = (text or "").strip()
        if not text:
            set_status(self.cmd_hint, "Paste a link first (or drop a playlist file here)", "warn")
            return
        path = Path(text.strip('"'))
        if not re.match(r"^https?://", text) and path.is_file():
            if path.suffix.lower() in (".csv", ".tsv", ".txt"):
                key = "td" if "tidal" in path.name.lower() else "sp"
                c = self.ctxs[key]
                if self.page_is_taken_msg(c):
                    return
                c.url.setText(str(path))
                self.show_page(key)
                self.cmd.clear()
                set_status(self.cmd_hint, f"Playlist file -> reading the songs ({path.name})", "muted")
                self.invoke_check(c)
            else:   # audio / video files -> Convert
                if self.busy and self.job_ctx is self.cv:
                    set_status(self.cmd_hint, "Convert is busy - add the file when it is done", "warn")
                    return
                self.cv.add_files([str(path)])
                self.show_page("cv")
                self.cmd.clear()
                set_status(self.cmd_hint, "File added to Convert", "muted")
            return
        if re.match(r"^(dz|it):\d+$", text):          # an album from Recent
            from . import catalog
            self.load_album(catalog.album_by_id(text))
            return
        links = extract_links(text)
        if not links:
            self.cmd_search(text)
            return
        site = site_of(links[0]) or "yt"
        c = self.ctxs[site]
        if self.page_is_taken_msg(c):
            return
        c.url.setText(" ".join(links) if site in ("sp", "td") else links[0])
        self.show_page(site)
        self.cmd.clear()
        self.add_recent(c.url.text().strip(), describe_link(c.url.text().strip()))
        name = {"yt": "YouTube / other site", "sc": "SoundCloud", "sp": "Spotify", "td": "TIDAL"}[site]
        if site in ("sp", "td", "sc"):
            set_status(self.cmd_hint, f"{name} -> reading the song list. Untick songs you don't want, then press Download.", "muted")
            self.invoke_check(c)
        else:
            set_status(self.cmd_hint, f"{name} link -> pick Video or Audio below and press Download", "muted")
            c.go.setFocus()

    # ------------------------------------------------------------ music
    def own_track(self):
        """Your own track for the current look ('' = the built-in one)."""
        f = (self.prefs.get("MusicFiles") or {}).get(theme_name()) or ""
        return f if f and Path(f).is_file() else ""

    def music_track(self):
        return self.own_track() or bundled_track(theme_name())

    def refresh_music_button(self):
        self.speaker.set_on(bool(self.prefs["Music"] and self.music_track() and self.music.available))
        self.speaker.setVisible(bool(self.music_track() and self.music.available))
        if not self.music.available:
            from .music import IMPORT_ERROR
            self.btn_music.setText("♪  music unavailable")
            self.btn_music.setToolTip(f"The audio engine could not load: {IMPORT_ERROR}")
            return
        if self.music.error:
            self.btn_music.setToolTip(f"Could not play the track: {self.music.error}")
        if not self.music_track():
            self.btn_music.setText("\u266a  add your own track")
        else:
            on = self.prefs["Music"]
            self.btn_music.setText(f"\u266a  music {'ON' if on else 'OFF'}  " + ("\u2590" * int(self.prefs['Volume'] * 10 + 0.5) if on else ""))

    def start_music(self):
        track = self.music_track()
        self.music.ffmpeg = tools.find("ffmpeg")
        if track and self.prefs["Music"] and not self.music.active:
            self.music.volume = self.prefs["Volume"]
            self.music.play(track)
        self.refresh_music_button()

    def music_menu(self):
        m = QMenu(self)
        on = self.prefs["Music"]
        a = m.addAction("Music on")
        a.setCheckable(True)
        a.setChecked(on)
        a.toggled.connect(self.toggle_music)
        vol = m.addMenu("Volume")
        for pct in (10, 20, 35, 50, 75, 100):
            va = vol.addAction(f"{pct} %")
            va.setCheckable(True)
            va.setChecked(abs(self.prefs["Volume"] - pct / 100) < 0.01)
            va.triggered.connect(lambda _=False, v=pct / 100: self.set_music_volume(v))
        look = "light Y2K" if light() else "dark Space"
        m.addAction(f"Choose your own track for the {look} look...", self.choose_music)
        if self.own_track():
            m.addAction(f"Use the built-in {look} track", lambda: self.use_music_file(""))
        m.addSeparator()
        ia = m.addAction("Boot intro when the app starts")
        ia.setCheckable(True)
        ia.setChecked(self.prefs["Intro"])
        ia.toggled.connect(lambda v: self.prefs.update(Intro=v))
        if theme_name() == "space":
            ma = m.addAction("Moving space background")
            ma.setCheckable(True)
            ma.setChecked(self.prefs.get("MovingBg", True))
            ma.toggled.connect(lambda v: (self.prefs.update(MovingBg=v), self.backdrop.set_moving(v)))
        m.addAction("Switch light / dark look", self.choose_theme)
        m.exec(self.btn_music.mapToGlobal(self.btn_music.rect().topLeft()) - m.sizeHint().height() * QPoint(0, 1))

    def audible_samples(self):
        """What the visualizer shows: the Library player when it is playing, otherwise the background music."""
        from .analysis import N
        for eng in (self.player, self.music):
            if eng.audible:
                return eng.snapshot(N)
        return None, 0.0

    def player_started(self):
        """Library preview playing: fade the background music out (it comes back when the player stops)."""
        if self.music.active:
            self.music.set_volume(self.prefs["Volume"], muted=True)

    def player_stopped(self):
        if self.music.active and self.prefs["Music"]:
            self.music.set_volume(self.prefs["Volume"])

    def toggle_music(self, on):
        self.prefs["Music"] = on
        if on:
            if self.music.active:
                self.music.set_volume(self.prefs["Volume"])
            else:
                self.start_music()
        else:
            self.music.set_volume(self.prefs["Volume"], muted=True)
        self.refresh_music_button()

    def set_music_volume(self, v):
        self.prefs["Volume"] = v
        self.music.set_volume(v, muted=not self.prefs["Music"])
        self.refresh_music_button()

    def choose_music(self):
        path, _ = QFileDialog.getOpenFileName(self, "Choose a track for the background music", str(Path.home() / "Music"),
                                              "Audio (*.mp3 *.flac *.wav *.ogg)")
        if path:
            self.use_music_file(path)

    def use_music_file(self, path):
        files = dict(self.prefs.get("MusicFiles") or {})
        files[theme_name()] = path
        self.prefs["MusicFiles"] = files
        self.prefs["Music"] = True
        self.music.stop()
        self.start_music()

    def choose_theme(self):
        """The LIGHT / DARK button: Y2K <-> Space."""
        from .theme import other_theme
        self.set_theme(other_theme(theme_name()))

    def set_theme(self, key):
        """Saves the new look and restarts the app with it (only when nothing is running)."""
        if key == self.prefs["Theme"]:
            return
        if self.tools_locked():
            from PySide6.QtWidgets import QMessageBox
            self.prefs["Theme"] = key
            QMessageBox.information(self, "Look", "The new look is used the next time you start the app.")
            return
        self.prefs["Theme"] = key
        self.save_settings()
        import os
        from PySide6.QtCore import QProcess
        if getattr(sys, "frozen", False):
            QProcess.startDetached(sys.executable, sys.argv[1:])
        else:
            QProcess.startDetached(sys.executable, [os.path.abspath(sys.argv[0])] + sys.argv[1:])
        self.close()

    def play_intro(self, then):
        from .boot import BootIntro
        tool = lambda n: tools.find(n)  # noqa: E731
        dots = lambda t: (t + " ").ljust(34, ".")  # noqa: E731
        lines = [
            (dots("> mounting yt-dlp"), "[ OK ]" if tool("yt-dlp") else "[ MISSING ]", bool(tool("yt-dlp"))),
            (dots("> mounting ffmpeg"), "[ OK ]" if tool("ffmpeg") else "[ MISSING ]", bool(tool("ffmpeg"))),
            (dots("> mounting deno (youtube js)"), "[ OK ]" if tool("deno") else "[ MISSING ]", bool(tool("deno"))),
            (dots("> tidal uplink"), "[ OK ]" if tidal_api.available() else "[ PUBLIC MODE ]", tidal_api.available()),
            (dots("> spotify reader"), "[ OK ]", True),
            (dots("> loading decks"), "[ OK ]", True),
            (dots("> audio engine"), "[ OK ]" if self.music.available else "[ MUTED ]", self.music.available),
        ]
        intro = BootIntro(self, lines)
        intro.finished.connect(then)

    def _build_download_page(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(24, 12, 24, 16)
        v.setSpacing(0)
        self.chips = {}           # jobs on another page than the one shown: a chip to go back to it
        self.chip_names = {"yt": "YouTube", "sc": "SoundCloud", "sp": "Spotify", "td": "TIDAL"}
        lrow = QHBoxLayout()
        lrow.setSpacing(8)
        self.badge_kind = label("", "caption")
        self.badge_link = ElidedLabel("", "small")
        self.badge_clear = button("clear", "ghost", w=64, h=24)
        self.badge_clear.clicked.connect(self.clear_link)
        lrow.addWidget(self.badge_kind)
        lrow.addWidget(self.badge_link, 1)
        lrow.addWidget(self.badge_clear)
        for key, text in self.chip_names.items():
            b = button(text, "chip", h=26)
            b.clicked.connect(lambda _=False, k=key: self.show_page(k))
            b.hide()
            self.chips[key] = b
            lrow.addWidget(b)
        v.addLayout(lrow)
        v.addSpacing(2)
        self.dl_stack = QStackedWidget()
        for c in (self.yt, self.sc, self.sp, self.td):
            self.dl_stack.addWidget(c)
        v.addWidget(self.dl_stack, 1)
        return w

    def update_badge(self):
        """'SOUNDCLOUD SET  Night Drive - 24 songs': what this page is working on (the link decides the page and
        its options - there are no tabs)."""
        key = self.current_page if self.current_page in self.ctxs else "yt"
        c = self.ctxs[key]
        link = c.url.text().strip()
        self.update_activity()
        if link:
            kind = describe_link(link, short=True)
            what = c.songs_name if c.songs and c.songs_url == link and c.songs_name else \
                (Path(link).name if Path(link).is_file() else link)
            if c.songs and c.songs_url == link:
                what += f"  -  {len(c.songs)} song{'s' if len(c.songs) != 1 else ''}"
            self.badge_kind.setText(kind.upper())
            self.badge_kind.show()
            set_status(self.badge_link, what, "normal")
            self.badge_clear.show()
        else:
            self.badge_kind.hide()
            set_status(self.badge_link, "Paste a link up top (YouTube, SoundCloud, Spotify, TIDAL, 1000+ sites) or type "
                                        "a song or album to search - the options below change to fit it", "muted")
            self.badge_clear.hide()

    def clear_link(self):
        key = self.current_page
        if key in self.ctxs and not self.is_taken(self.ctxs[key]):
            c = self.ctxs[key]
            c.url.setText("")
            c.log.clear()
            set_progress(c.bar, 0)
            set_status(c.status, "Ready", "muted")
            if c.list:
                self.show_song_view(c, False)
            self.cmd.setFocus()

    def show_page(self, key):
        if key == "dl":
            key = self.current_page if self.current_page in self.ctxs else getattr(self, "last_service", "yt")
        if key in self.ctxs:
            self.stack.setCurrentWidget(self.dl_page)
            self.dl_stack.setCurrentWidget(self.ctxs[key])
            self.last_service = key
        else:
            self.stack.setCurrentWidget(self.pages[key])
            if key == "lib":
                self.libpage.on_show()
        for k, n in self.nav.items():
            n.set_selected(k == ("dl" if key in self.ctxs else key))
        self.current_page = key
        if key in self.ctxs:
            self.update_badge()
            self.cmd.setFocus()

    def help_button(self, section):
        """A small '?' next to a setting: opens the Guide at that section."""
        b = button("?", "ghost", w=30, h=30)
        b.setToolTip("How does this work? (opens the Guide)")
        b.clicked.connect(lambda: self.show_guide(section))
        return b

    def show_guide(self, section=None):
        self.show_page("guide")
        if section:
            self.guide.go(section)

    # ------------------------------------------------------------ the music folder (archive + DJ copies)
    def set_music_root(self, root):
        from .archive import MusicFolder
        self.mf = MusicFolder(root or None)
        self.mf.trash = move_to_trash
        if self.mf.available:
            in_thread(lambda _: self.mf.clean_incoming(), lambda kept, err: None)
        self.update_save_rows()
        if hasattr(self, "libpage"):
            self.libpage.listen.use_music_folder(self.mf)
            self.libpage.dirty = True

    def is_music_job(self, c):
        """Songs go into the music folder; videos (YouTube 'Video') go to 'Save to'."""
        return c is not None and c in self.ctxs.values() and (c.key != "yt" or c.mode == "audio")

    def update_save_rows(self):
        mf = getattr(self, "mf", None)
        for c in self.ctxs.values():
            music = self.is_music_job(c)
            c.save_row.setVisible(not music)
            c.mf_row.setVisible(music)
            if mf:
                c.mf_path.setText(str(mf.root) + ("" if mf.available else "   - not there (drive not plugged in?)"))
            for w in (c.folder, c.number):      # the archive sorts by artist / album, playlists keep the order
                if w is not None:
                    w.setVisible(not music)
            c.reflow_checks()

    def music_folder_ready(self, c):
        if not self.mf.available:
            set_status(c.status, f"Your music folder isn't there ({self.mf.root}) - plug in the drive, or pick "
                                 "another one under 'Music to > Change...'", "warn")
            return False
        try:
            self.mf.ensure()
        except OSError as e:
            set_status(c.status, f"Can't write to your music folder: {e}", "error")
            return False
        return True

    def change_music_folder(self):
        from PySide6.QtWidgets import QMessageBox
        if self.tools_locked():
            QMessageBox.information(self, "Music folder", "Wait until the download is done, then change the folder.")
            return
        start = str(self.mf.root.parent if self.mf.root.parent.is_dir() else Path.home())
        d = QFileDialog.getExistingDirectory(self, "Where should your music folder be? (an external drive is fine)", start)
        if not d:
            return
        d = Path(d)
        root = d if d.name == self.mf.root.name or (d / "Archive").is_dir() or not any(d.iterdir()) else d / "Ultimate DJ"
        if root.resolve() == self.mf.root.resolve():
            return
        old = self.mf
        has = old.archive.is_dir() and any(old.archive.iterdir())
        move = False
        if has and not (root / "Archive").is_dir():
            b = QMessageBox.question(self, "Music folder",
                                     f"Move your music folder there?\n\nFrom: {old.root}\nTo:   {root}\n\n"
                                     "Yes = move everything (archive, DJ copies, playlists). No = start a new, empty "
                                     "music folder there (the old one stays where it is).",
                                     QMessageBox.Yes | QMessageBox.No | QMessageBox.Cancel)
            if b == QMessageBox.Cancel:
                return
            move = b == QMessageBox.Yes
        if move:
            from PySide6.QtWidgets import QProgressDialog
            dlg = QProgressDialog("Moving your music folder...", None, 0, 0, self)
            dlg.setWindowTitle("Music folder")
            dlg.setMinimumDuration(0)
            dlg.show()

            def work(_):
                import shutil
                root.mkdir(parents=True, exist_ok=True)
                for sub in ("Archive", "DJ copies", "App data"):
                    if (old.root / sub).exists():
                        shutil.move(str(old.root / sub), str(root / sub))

            def done(_, err):
                dlg.close()
                if err:
                    QMessageBox.warning(self, "Music folder", f"Could not move everything: {err}")
                self._use_root(root, old)
            in_thread(work, done)
            return
        self._use_root(root, old)

    def _use_root(self, root, old):
        self.prefs["MusicRoot"] = str(root)
        fs = [f for f in self.prefs.get("LibraryFolders") or [] if Path(f).resolve() != old.archive.resolve()]
        self.prefs["LibraryFolders"] = fs
        self.set_music_root(str(root))
        self.save_settings()
        self.libpage.rescan(force=True)

    def file_run(self, c, entries, then, m=None):
        """Puts this run's songs into the music folder (Archive / Artist / Album / 01 Title - one best copy per
        song), then makes or updates the playlist of a playlist / album link, then then()."""
        r = self.run
        mf = self.mf
        todo = [e for e in entries if e.path and Path(e.path).exists()]

        def work(report):
            out = []
            for i, e in enumerate(todo, 1):
                report(i)
                try:
                    out.append((e, *mf.file(e.path, fake=bool(e.fake), as_is=bool(r.cut))))
                except OSError as err:
                    out.append((e, None, "error", str(err), None))
            return out

        def done(res, err):
            import shutil
            if err:
                c.log.add(f"    could not put the songs in your music folder: {err}", "Danger")
            res = res or []
            n = {"new": 0, "upgraded": 0, "had": 0, "error": 0}
            lib = self.libpage.lib
            r.filed_paths = r.filed_paths or []
            for e, dest, how, old, t in res:
                n[how] = n.get(how, 0) + 1
                if how == "error":
                    c.log.add(f"    not filed ({Path(e.path).name}): {old}", "Danger")
                    continue
                if e.tr:
                    e.tr.path = dest
                r.filed_paths.append(dest)
                if old:
                    lib.tracks.pop(old, None)
                    self.libpage.path_moved(old, dest)
                if how != "had" and t:
                    t["added"] = time.time()
                    lib.tracks[dest] = t
            if res:
                lib.save()
                parts = [f"{n['new']} new"] if n["new"] or not (n["upgraded"] or n["had"]) else []
                if n["upgraded"]:
                    parts.append(f"{n['upgraded']} replaced a lower-quality copy (its DJ copy stays)")
                if n["had"]:
                    parts.append(f"{n['had']} you already had as good or better - kept those")
                c.log.add(f"> Music folder: {', '.join(parts)}  ({mf.archive})", "Success")
            # the run's folder is empty now - unless something couldn't be filed
            run_dir = Path(r.dir)
            if mf.in_root(run_dir) and run_dir.is_dir():
                from .library import AUDIO_EXTS
                left = [f for f in run_dir.rglob("*") if f.suffix.lower() in AUDIO_EXTS]
                if left:
                    c.log.add(f"    {len(left)} file(s) stayed in {run_dir}", "Warn")
                else:
                    shutil.rmtree(run_dir, ignore_errors=True)
            if not self.cancelled or r.filed_paths:
                self.save_run_playlist(c, m)
            self.libpage.dirty = True
            then()

        if not todo:
            done([], None)
            return
        set_status(c.status, "Putting the songs in your music folder...")
        in_thread(work, done, lambda i: set_status(c.status, f"Putting the songs in your music folder... {i} of {len(todo)}"))

    def save_run_playlist(self, c, m=None):
        """A playlist / album / set link becomes a playlist in the Library: same name, same order. Songs you
        already had are in it too; songs that weren't found show as missing (Update tries them again)."""
        r = self.run
        url = (r.url or "").strip()
        if r.upgrade or url.startswith(("search:", "album:", "upgrade:")):
            return
        if m is not None and c.songs and c.songs_url == url and len(c.songs) >= 2:
            if c.album_job or all(t.in_album for t in c.songs):
                return                 # an album is in the Library's Albums already
            entries = []
            for tr in c.songs:
                if tr.status == "skip":
                    continue
                p = None
                if tr.path and Path(tr.path).exists() and tr.status in ("done", "done-check", "done-fake"):
                    p = tr.path
                elif tr.status == "owned":
                    p = tr.owned_path or self.match_owned(tr)
                elif tr.status == "exists":
                    p = self.find_song_file(tr)
                entries.append(p or "missing:" + song_name(tr))
            name, full = c.songs_name or "Playlist", True
        elif r.pl_name and r.filed_paths:
            entries, name, full = list(dict.fromkeys(r.filed_paths)), r.pl_name, False
        else:
            return
        pl, made = self.libpage.listen.save_download_playlist(name, (r.url or "").strip(), c.key, entries, full)
        if pl:
            have = sum(1 for p in pl["paths"] if not p.startswith("missing:"))
            c.log.add(f"> Playlist \"{pl['name']}\" {'is' if made else 'updated'} in your Library ({have} songs"
                      + (f", {len(pl['paths']) - have} missing" if len(pl["paths"]) > have else "") + ")", "Accent")

    def update_playlist(self, pid):
        """A downloaded playlist's Update button: read the link again, download only what you don't have yet
        (songs you have are skipped but stay in the playlist), and bring the playlist up to date."""
        pl = self.libpage.listen.playlists.get(pid)
        if not pl or not pl.get("source"):
            return
        src = pl["source"]
        key = pl.get("service") if pl.get("service") in self.ctxs else (site_of(src.split()[0]) or "yt")
        c = self.ctxs[key]
        if self.page_is_taken_msg(c):
            return
        if c.skip:
            c.skip.setChecked(True)
        if key == "yt" and c.mode != "audio":
            self.set_yt_mode("audio")
        c.url.setText(src)
        c.songs, c.songs_url = None, ""
        if c.list:
            c.list.setRowCount(0)
        self.show_page(key)
        set_status(self.cmd_hint, f"Updating \u201c{pl['name']}\u201d - only songs you don't have yet are downloaded",
                   "muted")
        if key == "sc":                  # SoundCloud: the track list first, then straight on to Download
            c.auto_download = True
            self.invoke_check(c)
        else:
            self.invoke_download(c)

    def start_upgrade(self, tracks):
        """Upgrade low-quality songs: a song list on the Spotify page, looked up on Soulseek only. A better file
        replaces the one in the music folder; the DJ copy stays."""
        from .library import quality_text
        c = self.sp
        if self.page_is_taken_msg(c):
            return
        songs = [Obj(title=t.get("title"), artist=t.get("artist") or "", album=t.get("album") or "",
                     dur=float(t.get("length") or 0), num=i, id=t["path"], site="", status="pending", url="",
                     url_source="", match_title="", match_dur=0, src_q=f"now {quality_text(t)}", folder="")
                 for i, t in enumerate(tracks, 1)]
        url = f"upgrade: {len(songs)} songs from your music folder"
        self.upgrade_url = url
        c.url.setText(url)
        c.songs, c.songs_url, c.songs_name, c.unread = songs, url, "Upgrade", 0
        self.show_page("sp")
        self.show_songs(c)
        self.show_song_view(c, True)
        set_status(c.status, f"{len(songs)} song(s) to upgrade from Soulseek - untick the ones to keep as they are, "
                             "then press Download (Check shows what Soulseek has first)", "muted")

    def notify_done(self, c):
        """A long download finished while you were in another app: bounce the Dock / flash the taskbar and show
        a notification."""
        r = self.run
        if not r.started or time.time() - r.started < 45 or self.isActiveWindow():
            return
        QApplication.alert(self, 0)
        try:
            from PySide6.QtWidgets import QSystemTrayIcon
            if not QSystemTrayIcon.isSystemTrayAvailable():
                return
            if getattr(self, "tray", None) is None:
                self.tray = QSystemTrayIcon(app_icon(), self)
                self.tray.messageClicked.connect(lambda: (self.showNormal(), self.raise_(), self.activateWindow()))
            self.tray.show()
            self.tray.showMessage(APP_TITLE, c.status.text()[:200] or "Download finished", QSystemTrayIcon.Information,
                                  8000)
            QTimer.singleShot(15000, lambda: self.tray.hide() if self.tray else None)
        except Exception:  # noqa: BLE001 - a notification is a nicety
            pass

    # ------------------------------------------------------------ helpers
    @property
    def ytdlp(self):
        return tools.find("yt-dlp") or "yt-dlp"

    @property
    def ffmpeg(self):
        return tools.find("ffmpeg") or "ffmpeg"

    @property
    def ffprobe(self):
        return tools.find("ffprobe")

    def start_tool(self, exe, args, on_line, on_exit, state=None):
        return self.runner.start(exe, args, on_line, on_exit, state)

    def tools_locked(self):
        return self.busy or bool(self.runner.jobs)

    def file_sink(self, text):
        if self.file_log is not None:
            self.file_log.append(text)

    def add_log(self, box, text, color=None):
        box.add(text, color)

    def select_folder(self, edit):
        start = edit.text() if Path(edit.text()).is_dir() else downloads_dir()
        d = QFileDialog.getExistingDirectory(self, "Choose a folder", start)
        if d:
            edit.setText(str(Path(d)))

    def open_folder(self, p):
        if p and Path(p).exists():
            QDesktopServices.openUrl(QUrl.fromLocalFile(p))

    def safe_dir(self, d):
        d = (d or "").strip() or downloads_dir()
        Path(d).mkdir(parents=True, exist_ok=True)
        return d

    def set_yt_mode(self, m):
        c = self.yt
        c.mode = m
        audio = m == "audio"
        set_kind(c.mode_video, "secondary" if audio else "primary")
        set_kind(c.mode_audio, "primary" if audio else "secondary")
        for w in (c.f_vq, c.f_cont, c.f_codec, c.subs):
            w.setVisible(not audio)
        for w in (c.f_afmt, c.f_aq):
            w.setVisible(audio)
        self.update_save_rows()

    def stop_tool(self):
        self.cancelled = True
        self.runner.stop_all()

    def set_busy(self, busy):
        self.busy = busy
        if not busy:
            self.job_ctx = None
            if hasattr(self, "libpage"):
                self.libpage.dirty = True      # new / changed files: rescan when the Library is opened
        self.refresh_buttons()
        if not busy:
            if self.job_queue:
                QTimer.singleShot(400, self.run_next_queued)
            elif self.update_pending:
                QTimer.singleShot(1500, self.auto_update_ytdlp)

    # ------------------------------------------------------------ one job at a time, the rest waits in a queue
    def is_queued(self, c):
        return any(q[0] is c for q in self.job_queue)

    def is_taken(self, c):
        """Running or waiting in the queue: its link and buttons must stay put."""
        return (self.busy and c is self.job_ctx) or self.is_queued(c)

    def begin_job(self, c):
        self.job_ctx = c

    def enqueue(self, c, fn, what):
        """Called when a page wants to start while another job runs."""
        if c is self.job_ctx:
            return
        if self.is_queued(c):
            set_status(c.status, "Already waiting in the queue", "warn")
            return
        self.job_queue.append((c, fn, what))
        n = len(self.job_queue)
        busy_name = self.page_name(self.job_ctx)
        set_status(c.status, f"Queued #{n}: the {what} starts by itself when {busy_name} is done  (Cancel = leave the queue)", "warn")
        self.refresh_buttons()

    def run_next_queued(self):
        if self.busy or not self.job_queue:
            return
        c, fn, what = self.job_queue.popleft()
        self.refresh_buttons()
        fn()
        if not self.busy and self.job_queue:     # it could not start (e.g. no link any more): next one
            QTimer.singleShot(200, self.run_next_queued)

    def cancel_for(self, c):
        """Cancel on a page: leave the queue, or stop the job if it is this page's."""
        if self.is_queued(c):
            self.job_queue = deque(q for q in self.job_queue if q[0] is not c)
            set_status(c.status, "Removed from the queue", "muted")
            self.refresh_buttons()
        elif self.busy and c is self.job_ctx:
            self.stop_tool()

    def page_name(self, c):
        if c is self.cv:
            return "Convert"
        for k, v in self.ctxs.items():
            if v is c:
                return self.chip_names[k]
        return "the current job"

    def refresh_buttons(self):
        for c in self.ctxs.values():
            running = self.busy and c is self.job_ctx
            queued = self.is_queued(c)
            c.go.setEnabled(not running and not queued)
            c.cancel.setEnabled(running or queued)
            if c.check:
                for b in (c.check, c.btn_search, c.btn_paste, c.btn_skip, c.tick_all, c.tick_none):
                    b.setEnabled(not running and not queued)
            if c.quality:
                c.quality.setEnabled(not running and not queued)
            tip = ("" if not self.busy or running or queued else
                   f"{self.page_name(self.job_ctx)} is busy - this one will wait in the queue and start by itself")
            c.go.setToolTip(tip)
        cv_running = self.busy and self.job_ctx is self.cv
        cv_queued = self.is_queued(self.cv)
        self.cv.btn_go.setEnabled(not cv_running and not cv_queued)
        self.cv.btn_cancel.setEnabled(cv_running or cv_queued)
        self.update_activity()

    def update_activity(self):
        """Live progress of jobs on the other pages (a chip to go back to them) and in the sidebar."""
        if not hasattr(self, "chips"):
            return
        for k, b in self.chips.items():
            c = self.ctxs[k]
            name = self.chip_names[k]
            here = self.current_page == k
            if self.busy and c is self.job_ctx and not here:
                pct = c.bar.value() / 10
                b.setText(f"\u21e3 {name} {pct:.0f}%" if pct > 0 else f"\u21e3 {name} ...")
                b.setToolTip(c.status.text() + "\n(click to see it)")
                b.show()
            elif self.is_queued(c) and not here:
                b.setText(f"\u25f7 {name} queued")
                b.setToolTip(c.status.text())
                b.show()
            else:
                b.hide()
        dl_running = self.busy and self.job_ctx in self.ctxs.values()
        cv_running = self.busy and self.job_ctx is self.cv
        pct = lambda v: f"{v:.0f}%" if v >= 1 else "..."  # noqa: E731
        self.nav["dl"].set_badge(pct(self.ctxs_bar_pct()) if dl_running else
                                 ("queued" if any(q[0] in self.ctxs.values() for q in self.job_queue) else ""))
        self.nav["cv"].set_badge(pct(self.cv.bar.value() / 10) if cv_running else
                                 ("queued" if self.is_queued(self.cv) else ""))

    def ctxs_bar_pct(self):
        return self.job_ctx.bar.value() / 10 if self.job_ctx in self.ctxs.values() else 0

    # ------------------------------------------------------------ run logs (one file per run)
    def start_run_log(self):
        self.file_log = []
        self.run_start = datetime.now()

    def save_run_log(self, name, header):
        self.last_log_file = None
        if self.file_log is None:
            return
        try:
            name = safe_name(name or "download")[:80].strip() or "download"
            LOG_DIR.mkdir(parents=True, exist_ok=True)
            f = LOG_DIR / f"{self.run_start:%Y-%m-%d %H-%M-%S} - {name}.txt"
            f.write_text("\n".join(list(header) + [""] + self.file_log) + "\n", encoding="utf-8-sig")
            self.last_log_file = str(f)
        except OSError:
            pass
        self.file_log = None

    def run_header(self, kind):
        r = self.run
        return [f"yt-dlp GUI {kind} log", f"Date:     {self.run_start:%Y-%m-%d %H:%M:%S}",
                f"Finished: {datetime.now():%Y-%m-%d %H:%M:%S}", f"Name:     {r.name or ''}",
                f"Link:     {r.url or ''}", f"Result:   {r.ctx.status.text() if r.ctx else ''}"]

    def log_saved(self, box):
        if self.last_log_file:
            box.add(f"Log saved: {self.last_log_file}", "Muted")

    # ------------------------------------------------------------ yt-dlp argument builders
    def audio_sel(self, c):
        """M4A prefers the AAC stream (copied as-is); everything else takes the best stream (usually Opus)."""
        sel = "bestaudio[acodec^=mp4a]/bestaudio/best" if c and c.afmt and val(c.afmt, AUDIO_FORMATS) == "m4a" else "bestaudio/best"
        if c and c.key == "sc":   # an artist's original file (WAV/AIFF/FLAC, needs login) beats the streams
            sel = "download/" + sel
        return sel

    def audio_args(self, c):
        fmt = val(c.afmt, AUDIO_FORMATS)
        # yt-dlp can't make AIFF: it saves FLAC (same lossless audio), the app converts it afterwards
        r = ["-f", self.audio_sel(c), "-x", "--audio-format", "flac" if fmt == "aiff" else fmt]
        if fmt not in LOSSLESS_AUDIO:
            r += ["--audio-quality", val(c.aq, AUDIO_QUALITIES)]
        return r

    def tag_args(self, c, is_audio=True):
        r = []
        fmt = val(c.afmt, AUDIO_FORMATS) if is_audio else val(c.cont, CONTAINERS)
        fmt = "flac" if fmt == "aiff" else fmt
        if c.thumb.isChecked() and fmt not in ("wav", "webm"):
            r += ["--embed-thumbnail", "--convert-thumbnails", "jpg"]
        if c.meta.isChecked():
            r.append("--embed-metadata")
        return r

    def cookie_args(self, c):
        b = val(c.cookies, BROWSERS)
        return ["--cookies-from-browser", b] if b else []

    @staticmethod
    def tls_args():
        """FFmpeg 9 checks HTTPS certificates by default, and the static Mac / Linux builds can't find the system's
        list - so cutting a part (yt-dlp lets ffmpeg download then) failed with 'certificate verify failed'. Point
        ffmpeg at certifi's list; checking stays on. (Windows builds use the system's own store.)"""
        if IS_WIN:
            return []
        try:
            import certifi
            ca = certifi.where()
        except Exception:  # noqa: BLE001
            return []
        return ["--downloader-args", "ffmpeg_i:-ca_file " + shlex.quote(ca)] if Path(ca).is_file() else []

    def source_print_args(self):
        return ["--print-to-file", "before_dl:%(acodec|)s\t%(abr|0)s\t%(height|)s\t%(vcodec|)s\t%(format_id|)s", self.src_file]

    def ytdlp_args(self, c, url, d):
        a = ["--newline", "--color", "never", "--no-mtime", "-P", d]
        is_audio = c.key == "sc" or c.mode == "audio"
        if is_audio:
            a += self.audio_args(c)
        else:
            h, cont, codec = val(c.vq, VIDEO_QUALITIES), val(c.cont, CONTAINERS), val(c.codec, CODECS)
            if cont == "webm" and codec == "h264":
                codec = "vp9"   # WEBM can't hold H.264
            # Resolution always ranks first: otherwise "prefer M4A audio" made YouTube's old 360p file
            # (video + audio in one) beat the 1080p/4K video-only streams when "Best available" was chosen.
            sort = [f"res:{h}" if h else "res"] + ([f"vcodec:{codec}"] if codec else [])
            if cont == "mp4":
                sort.append("acodec:m4a")
            if cont == "webm":
                sort.append("acodec:opus")
            a += ["-f", "bv*+ba/b"]
            if cont:
                a += ["--merge-output-format", cont]
            if sort:
                a += ["-S", ",".join(sort)]
            if c.subs.isChecked():
                a += ["--write-subs", "--sub-langs", "en.*,en", "--embed-subs"]
        tpl = "%(title)s.%(ext)s"
        pl_mode = c.pl.currentIndex() if c.key == "yt" else 1
        if pl_mode == 0:
            a.append("--no-playlist")
        else:
            a.append("--yes-playlist")
            items = re.sub(r"\s", "", c.items.text())
            if pl_mode == 2 or (c.key == "sc" and items):
                if not re.match(r"^[\d:,\-]+$", items):
                    set_status(c.status, "Enter which items to download, e.g. 1-10,15,20-", "warn")
                    c.items.setFocus()
                    return None
                a += ["-I", items]
            if c.number.isChecked() and not self.is_music_job(c):
                tpl = "%(playlist_index&{} - |)s" + tpl
            if c.folder.isChecked() and not self.is_music_job(c):
                tpl = "%(playlist_title,playlist|.)s/" + tpl
        if c.key == "yt":
            try:
                cut, suffix = cut_args(cut_range(c.cut_from.text(), c.cut_to.text()))
            except ValueError as e:
                set_status(c.status, str(e), "warn")
                c.cut_from.setFocus()
                return None
            if cut:
                a += cut
                tpl = tpl.replace("%(title)s.%(ext)s", "%(title)s" + suffix.replace("%", "%%") + ".%(ext)s")
        a += ["-o", tpl]
        a += self.tag_args(c, is_audio)
        if c.key == "yt":
            if c.chap.isChecked():
                a.append("--embed-chapters")
            if c.sponsor.isChecked():
                a += ["--sponsorblock-remove", "sponsor"]
        if c.skip.isChecked():
            done_list = self.mf.data / f"downloaded-{c.key}.txt" if self.is_music_job(c) else Path(d) / "downloaded.txt"
            a += ["--download-archive", str(done_list)]
        a += self.cookie_args(c) + self.source_print_args() + self.tls_args()
        a += ["--", url]
        return a

    # ------------------------------------------------------------ source quality
    def output_note(self, c, abr, acodec=""):
        kbps = to_float(abr)
        fmt = val(c.afmt, AUDIO_FORMATS)
        fmt_name = re.sub(r"\s+\(.*\)", "", c.afmt.currentText())
        if fmt == "best":
            return "-> kept as the original file"
        if fmt == "m4a" and re.match(r"^(mp4a|aac)", acodec or ""):
            return "-> M4A  (no conversion - the AAC stream is copied as-is)"
        if fmt in ("flac", "wav", "alac", "aiff"):
            n = f"-> {fmt_name}"
            if kbps > 0:
                n += f"  (note: a lossless file of a {round(kbps)} kbps source is bigger, not better)"
            return n
        q = val(c.aq, AUDIO_QUALITIES)
        target = 245 if q == "0" else int(q.replace("K", ""))
        n = f"-> {fmt_name} " + ("VBR ~245 kbps" if q == "0" else f"{target} kbps")
        if kbps > 0 and target > kbps * 1.3:
            n += "  (note: above the source - bigger file, not better sound)"
        return n

    def write_source_line(self, c, is_audio):
        self.src_pending = False
        try:
            lines = Path(self.src_file).read_text("utf-8", errors="replace").splitlines()
            last = lines[-1] if lines else ""
        except OSError:
            return ""
        p = last.split("\t")
        if len(p) < 5:
            return ""
        aq = fmt_quality(p[0], p[1])
        if is_audio:
            txt = f"    source: {aq} {self.output_note(c, p[1], p[0])}"
        else:
            txt = f"    source: video {p[2] + 'p ' if p[2] else ''}{fmt_vcodec(p[3])}, audio {aq}"
        c.log.add(txt.rstrip(), "Sub")
        return aq

    # ------------------------------------------------------------ download entry point (all four tabs)
    def invoke_download(self, c):
        if self.busy:
            if c.url.text().strip():
                self.enqueue(c, lambda: self.invoke_download(c), "download")
            return
        self.begin_job(c)
        url = c.url.text().strip()
        if not url:
            set_status(c.status, "Paste a link first", "warn")
            c.url.setFocus()
            return
        if self.move_to_right_tab(c, url):
            return
        music = self.is_music_job(c)
        if music and not self.music_folder_ready(c):
            return
        d = str(self.mf.new_incoming()) if music else self.safe_dir(c.dir.text())
        c.log.clear()
        set_progress(c.bar, 0)
        self.cancelled = False
        self.start_run_log()
        self.run = Obj(ctx=c, name="", url=url, dir=d, total=0, fails={}, item="", sub=c.folder.isChecked(),
                       is_audio=(c.key != "yt" or c.mode == "audio"), files=[], archive=music,
                       cut=c.key == "yt" and bool(c.cut_from.text().strip() or c.cut_to.text().strip()),
                       upgrade=url == getattr(self, "upgrade_url", None), started=time.time())
        if c.key in ("sp", "td") or (c.key == "sc" and c.songs and c.songs_url == url):
            self.start_service_download(c, url, d)
            return
        args = self.ytdlp_args(c, url, d)
        if args is None:
            self.file_log = None
            return
        self.run.args = args
        c.log.add("> yt-dlp " + join_args(args), "Accent")
        set_status(c.status, "Starting...")
        self.set_busy(True)
        self.start_tool(self.ytdlp, args, self.on_ytdlp_line, self.complete_ytdlp)

    def invoke_quality_check(self, c):
        """Show what would be downloaded (codec / bitrate / resolution) without downloading."""
        if self.busy:
            if c.url.text().strip():
                self.enqueue(c, lambda: self.invoke_quality_check(c), "quality check")
            return
        self.begin_job(c)
        url = c.url.text().strip()
        if not url:
            set_status(c.status, "Paste a link first", "warn")
            c.url.setFocus()
            return
        if self.move_to_right_tab(c, url):
            return
        args = self.ytdlp_args(c, url, str(TEMP_DIR) if self.is_music_job(c) else self.safe_dir(c.dir.text()))
        if args is None:
            return
        extra = ["--simulate", "--print", "%(playlist_index|)s\t%(title)s\t%(acodec|)s\t%(abr|0)s\t%(height|)s\t%(vcodec|)s\t%(format_id|)s"]
        if "-I" not in args and "--yes-playlist" in args:
            extra += ["-I", "1:5"]
        i = args.index("--")
        args = args[:i] + extra + args[i:]
        c.log.clear()
        self.cancelled = False
        self.file_log = None
        set_progress(c.bar, 0)
        c.log.add("> Checking the available quality (nothing is downloaded)...", "Accent")
        set_status(c.status, "Checking the available quality...")
        self.set_busy(True)
        self.qc = Obj(ctx=c, is_audio=(c.key != "yt" or c.mode == "audio"), rows=0, best="")

        def on_line(line, src, _):
            q = self.qc
            p = line.split("\t")
            if src == "out" and len(p) >= 7:
                q.rows += 1
                aq = fmt_quality(p[2], p[3])
                if q.is_audio:
                    what = f"{aq} {self.output_note(c, p[3], p[2])}"
                else:
                    what = f"video {p[4] + 'p ' if p[4] else ''}{fmt_vcodec(p[5])}, audio {aq}"
                c.log.add(f"{p[0] + '. ' if p[0] else ''}{p[1]}", "Text")
                c.log.add(f"    source: {what}   (format {p[6]})", "Sub")
                q.best = q.best or what
            elif "ERROR" in line:
                c.log.add(line, "Danger")

        def on_exit(code, _):
            q = self.qc
            self.set_busy(False)
            if q.rows == 1:
                set_status(c.status, f"Source: {q.best}", "success")
            elif q.rows > 1:
                set_status(c.status, f"Quality of the first {q.rows} items is listed below", "success")
            else:
                set_status(c.status, "Could not read the quality - see log", "error")
        self.start_tool(self.ytdlp, args, on_line, on_exit)

    def on_ytdlp_line(self, line, src, _):
        r = self.run
        c = r.ctx
        if self.src_pending:
            self.write_source_line(c, r.is_audio)
        if re.match(r"^\[info\] Writing '.*' to: .*ytgui-src-", line):
            self.src_pending = True
            return
        if OUTDATED_RE.search(line):
            r.outdated = True
        m = re.match(r"^\[ExtractAudio\] (?:Destination: (.+)|Not converting audio (.+?); file is already)", line)
        if m and r.files is not None:
            r.files.append(m.group(1) or m.group(2))
        m = re.match(r"^\[download\]\s+(\d+(?:\.\d+)?)%(.*)$", line)
        if m:
            set_progress(c.bar, float(m.group(1)))
            rest = re.sub(r"\s+", " ", m.group(2)).strip()
            set_status(c.status, f"{r.item + '  |  ' if r.item else ''}{m.group(1)}%  {rest}")
            return
        m = re.match(r"^\[download\] Downloading playlist: (.+)$", line)
        if m:
            r.name = r.pl_name = m.group(1).strip()
        elif not r.name:
            m = re.match(r"^\[download\] (?:Destination: (.+)|(.+) has already been downloaded)$", line)
            if m:
                r.name = Path(m.group(1) or m.group(2)).stem
        m = re.match(r"^ERROR: (?:\[[^\]]+\] )?([^:\s]+): (.+)$", line)
        if m:
            r.fails[m.group(1)] = m.group(2).strip()
        else:
            m = re.match(r"^ERROR: (.+)$", line)
            if m:
                r.fails[f"error{len(r.fails)}"] = m.group(1).strip()
        m = re.match(r"^\[download\] Downloading (?:item|video) (\d+) of (\d+)", line)
        if m:
            r.total = int(m.group(2))
            r.item = f"Item {m.group(1)} of {m.group(2)}"
            set_status(c.status, r.item)
        else:
            m = re.match(r"^\[(Merger|ExtractAudio|VideoRemuxer|EmbedThumbnail|Metadata|EmbedSubtitle|SponsorBlock|ModifyChapters)\]", line)
            if m:
                set_status(c.status, f"{r.item + '  |  ' if r.item else ''}Processing ({m.group(1)})...")
        c.log.add(line, line_color(line))

    def complete_ytdlp(self, code, _=None):
        r = self.run
        c = r.ctx
        if self.src_pending:
            self.write_source_line(c, r.is_audio)
        n_fail = len(r.fails)
        # Sites change all the time: when it looks like an old yt-dlp, update it and try once more
        if (code != 0 or n_fail) and not self.cancelled and r.outdated and not r.retried:
            r.retried = True
            c.log.add("")
            c.log.add("> This looks like yt-dlp is out of date - checking for an update...", "Accent")
            set_status(c.status, "Checking for a newer yt-dlp...")

            def after(updated, info):
                if updated:
                    c.log.add(f"> Updated yt-dlp to {info} - trying again...", "Accent")
                    r.fails, r.total, r.item = {}, 0, ""
                    self.start_tool(self.ytdlp, r.args, self.on_ytdlp_line, self.complete_ytdlp)
                else:
                    c.log.add(f"  ({info})", "Muted")
                    self.complete_ytdlp(code)
            self.update_ytdlp_then(after)
            return
        if self.needs_aiff(c) and not r.aiff_done and not self.cancelled and r.files:
            r.aiff_done = True
            self.post_aiff(c, r.files, lambda: self.complete_ytdlp(code))
            return
        if r.archive and not r.filed:
            r.filed = True
            entries = [Obj(path=f) for f in dict.fromkeys(r.files or [])]
            self.file_run(c, entries, lambda: self.complete_ytdlp(code))
            return
        count = f"{max(0, r.total - n_fail)} of {r.total} downloaded" if r.total > 0 else ""
        if self.cancelled:
            set_status(c.status, "Cancelled", "warn")
            set_progress(c.bar, 0)
        elif code == 0 and not n_fail:
            set_status(c.status, f"Done - {count}" if count else "Done - saved to your folder", "success")
            set_progress(c.bar, 100, "success")
        else:
            set_status(c.status, f"{count}, {n_fail} failed - see log" if count else f"Finished with errors (exit code {code}) - see log", "error")
            set_progress(c.bar, 100, "error")
        drm = [k for k, v in r.fails.items() if re.match(r"^\d+$", k) and "DRM" in v]
        if n_fail:
            c.log.add("")
            c.log.add(f"=== {n_fail} item(s) could not be downloaded ===", "Danger")
            for k, v in r.fails.items():
                ident = "" if k.startswith("error") else (f"https://api.soundcloud.com/tracks/{k}  " if c.key == "sc" and k.isdigit() else f"{k}  ")
                c.log.add(f"  - {ident}{v}", "Danger")
            if drm:
                c.log.add("  DRM-protected tracks (SoundCloud Go+ / label releases) are encrypted; yt-dlp does not download them.", "Warn")
            if r.outdated and not self.cancelled:
                c.log.add("  Tip: Tools & updates (bottom left) can update yt-dlp, which fixes most site changes.", "Warn")
        c.log.add(f"--- {c.status.text()} ---", status_color(c.status))
        if not self.cancelled and c.key == "sc" and drm and self.sc_mode(c) != "none":
            self.start_sc_fallback(drm)
            return
        self.set_busy(False)
        self.save_run_log(r.name, self.run_header("download"))
        self.log_saved(c.log)
        self.notify_done(c)

    # ------------------------------------------------------------ Spotify / TIDAL song lists
    def import_songs(self, c, then):
        """Reads the song list for the link(s) or playlist file in the box into c.songs (worker thread),
        then then(True / False). then(None) = the user stopped at the 100-song notice."""
        text = c.url.text().strip()
        file = text if text and not re.match(r"^https?://", text) and Path(text).is_file() else ""
        links = [] if file else extract_links(text)
        if not file and not links:
            set_status(c.status, "Paste a link or open a playlist file first", "warn")
            then(False)
            return
        set_status(c.status, "Reading the song list...")
        country = (QLocale.system().name().split("_") + ["US"])[1][:2].upper() or "US"

        def read_one(link):
            try:
                if site_of(link) == "td":
                    return tidal_tracks(link, country, None), None
                return spotify_tracks(link), None
            except Exception as e:  # noqa: BLE001
                return None, e

        def work(report):
            out, names, capped, todo, folder = [], [], [], list(links), ""
            if file:
                report((f"> Reading {Path(file).name}", "Accent"))
                info = read_playlist_file(file)
                folder = info["name"]
                extra = f" + {len(info['links'])} song link(s)" if info["links"] else ""
                report((f"  {folder}: {len(info['tracks'])} song(s){extra}", "Text"))
                for tr in info["tracks"]:
                    tr.folder = folder
                    out.append(tr)
                names.append(folder)
                todo = info["links"]
            many = len(todo) > 20
            if many:
                report((f"> Reading {len(todo)} links, 8 at a time...", "Accent"))
            results = [None] * len(todo)
            with ThreadPoolExecutor(max_workers=4 if len(todo) > 1 else 1) as ex:
                futs = {ex.submit(read_one, link): i for i, link in enumerate(todo)}
                for n, f in enumerate(as_completed(futs), 1):
                    results[futs[f]] = f.result()
                    if many and (n % 10 == 0 or n == len(todo)):
                        report(("status", f"Reading the song list... {n} of {len(todo)}"))
            # Second, slow pass for anything the site refused (e.g. Spotify's "too many requests")
            again = [i for i, (info, err) in enumerate(results) if err and not isinstance(err, ValueError)]
            if again:
                report((f"  The site asked to slow down - reading {len(again)} song(s) again, slowly...", "Warn"))
                for n, i in enumerate(again, 1):
                    if self.cancelled:
                        break
                    report(("status", f"Reading the song list slowly... {n} of {len(again)}"))
                    results[i] = read_one(todo[i])
            save_spotify_cache()
            singles, unread = 0, []
            for link, (info, err) in zip(todo, results):
                if err:
                    unread.append(link)
                    report((f"  ERROR ({link}): {err}", "Danger"))
                    continue
                if not many or info["type"] != "track":
                    report((f"> {link}", "Accent"))
                    report((f"  {info['name'] + ': ' if info['name'] else ''}{len(info['tracks'])} song(s)", "Text"))
                if info["note"] and not info.get("capped"):
                    report((f"  Note: {info['note']}", "Warn"))
                if info.get("capped"):
                    capped.append(info["name"] or link)
                for tr in info["tracks"]:
                    tr.folder = folder or (info["name"] if info["type"] != "track" else "")
                    tr.in_album = info["type"] == "album"       # its number is the album's track number
                    singles += info["type"] == "track"
                    out.append(tr)
                if info["name"]:
                    names.append(info["name"])
            if file or (singles > 1 and singles == len(out)):   # a song list: number in list order
                for i, tr in enumerate(out, 1):
                    tr.num = i
            if many:
                report((f"  {len(out)} song(s) read", "Text"))
            if unread:
                report((f"  !! {len(unread)} song(s) could not be read. Wait a minute, then press Check again - "
                        "songs that were already read are remembered, so only the missing ones are fetched.", "Danger"))
            return out, names, capped, unread

        def done(res, err):
            tracks, names, capped, unread = res if res else ([], [], [], [])
            if err:
                c.log.add(f"  ERROR: {err}", "Danger")
            if not tracks:
                set_status(c.status, "Could not read any songs - see log", "error")
                then(False)
                return
            if capped:
                choice = self.ask_capped(c, capped)
                if choice == "file":
                    if self.choose_playlist_file(c):
                        self.import_songs(c, then)
                        return
                if choice != "continue":
                    set_status(c.status, "Stopped - get the full playlist one of the ways shown, then try again", "warn")
                    then(None)
                    return
            # Same link(s) again (e.g. after missing songs): keep what Check / Search already found
            keep = {}
            if c.songs and c.songs_url == c.url.text().strip():
                for old in c.songs:
                    if old.status in ("found", "found-yt", "manual", "skip", "done", "exists"):
                        keep[old.id or (old.artist, old.title)] = old
            for tr in tracks:
                tr.status, tr.url, tr.url_source, tr.match_title, tr.match_dur, tr.src_q = "pending", "", "", "", 0, ""
                old = keep.get(tr.id or (tr.artist, tr.title))
                if old:
                    for f in ("status", "url", "url_source", "match_title", "match_dur", "src_q", "prev_status"):
                        setattr(tr, f, getattr(old, f))
            c.songs, c.songs_url, c.unread = tracks, c.url.text().strip(), len(unread)
            c.album_job = None
            if len(tracks) > 1 and all(t.in_album for t in tracks) and len({t.album for t in tracks}) == 1:
                from collections import Counter
                main, n = Counter(soulseek.first_artists(t.artist) for t in tracks).most_common(1)[0]
                if main and n >= len(tracks) / 2:
                    c.album_job = Obj(artist=main, title=tracks[0].album, tracks=len(tracks))
            if len(names) == 1:
                c.songs_name = names[0]
            elif names:
                c.songs_name = f"{names[0]} + {len(names) - 1} more"
            else:
                c.songs_name = f"{tracks[0].artist} - {tracks[0].title}"
            self.run.name = c.songs_name
            self.show_songs(c)
            then(True)

        def progress(x):
            if x[0] == "status":
                set_status(c.status, x[1])
            else:
                c.log.add(*x)
        in_thread(work, done, progress)

    def ask_capped(self, c, names):
        """Spotify's public page stops at 100 songs: explain how to get them all. Returns continue / file / stop."""
        d = QDialog(self)
        d.setWindowTitle("Playlist has more than 100 songs")
        d.resize(620, 340)
        v = QVBoxLayout(d)
        v.setContentsMargins(22, 18, 22, 16)
        v.setSpacing(10)
        v.addWidget(label("Only the first 100 songs came through", "title"))
        what = names[0] if len(names) == 1 else f"{len(names)} playlists"
        v.addWidget(label(
            f"Spotify shows at most 100 songs of a playlist publicly ({what}). Two quick ways to get all of them:\n\n"
            "1.  Spotify desktop app: open the playlist, click any song, press Ctrl+A and Ctrl+C (Mac: Cmd+A, Cmd+C). "
            "Then click Paste here - every song link is read, no limit.\n\n"
            "2.  exportify.net: log in with Spotify and click Export next to the playlist (save it to your "
            "library first if it isn't yours). Then open the downloaded file here.", "subtitle", wrap=True))
        v.addStretch(1)
        res = {"v": "stop"}
        b_go = button("Continue with 100", w=150, h=34)
        b_file = button("Open playlist file...", "primary", 160, 34)
        b_web = button("Open exportify.net", w=150, h=34)
        b_web.clicked.connect(lambda: QDesktopServices.openUrl(QUrl("https://exportify.net")))
        b_go.clicked.connect(lambda: (res.update(v="continue"), d.accept()))
        b_file.clicked.connect(lambda: (res.update(v="file"), d.accept()))
        v.addLayout(hbox(b_web, "stretch", b_go, b_file))
        d.exec()
        return res["v"]

    def choose_playlist_file(self, c):
        path, _ = QFileDialog.getOpenFileName(self, "Open a playlist file", downloads_dir(),
                                              "Playlist files (*.csv *.tsv *.txt);;All files (*)")
        if path:
            c.url.setText(str(Path(path)))
            set_status(c.status, "Playlist file loaded - press Check or Download", "muted")
        return path

    def drop_on_page(self, c, mime):
        """Files or song links dragged onto a download page."""
        files = [u.toLocalFile() for u in mime.urls() if u.isLocalFile()]
        if files and c.key in ("sp", "td"):
            c.url.setText(str(Path(files[0])))
            set_status(c.status, "Playlist file loaded - press Check or Download", "muted")
            return
        text = mime.text() or " ".join(u.toString() for u in mime.urls())
        links = extract_links(text)
        if not links:
            return
        c.url.setText(" ".join(links))
        site = site_of(links[0])
        if site and site != c.key and site in self.ctxs and not (c.key == "yt" and site == "yt"):
            self.move_to_right_tab(c, c.url.text())
        else:
            set_status(c.status, f"{len(links)} links added - press Check or Download" if len(links) > 1
                       else "Link added - press Download", "muted")

    def reset_songs_if_stale(self, c):
        """Typing a different link throws away the old song list."""
        if c.songs_url and c.url.text().strip() != c.songs_url:
            c.songs, c.songs_url, c.album_job = None, "", None
            c.list.setRowCount(0)
            if not self.busy:
                self.show_song_view(c, False)

    def show_song_view(self, c, songs):
        c.stack.setCurrentWidget(c.list if songs else c.log)
        if songs:
            c.set_options_open(False)
        set_kind(c.view_songs, "primary" if songs else "secondary")
        set_kind(c.view_log, "secondary" if songs else "primary")
        for b in (c.btn_search, c.btn_paste, c.btn_skip, c.tick_all, c.tick_none):
            b.setVisible(songs)

    def update_song_row(self, tr):
        t = tr.table
        if t is None or tr.row is None:
            return
        st = SONG_STATES.get(tr.status)
        if tr.locked and tr.status in LOCKED_STATES:
            st = LOCKED_STATES[tr.status]
        st = st or (tr.status, "Text")
        match = tr.match_title or ""
        if tr.match_dur:
            match = fmt_diff(tr.dur, tr.match_dur) + "  " + match
        off = tr.status == "skip"
        t.set_row(tr.row, [tr.num or "", song_name(tr), fmt_dur(tr.dur), st[0], tr.src_q or "", match.strip()],
                  ["Muted", "Muted" if off else "Text", "Muted" if off else "Sub", st[1], "Text", "Sub"],
                  checked=not off)

    def show_songs(self, c):
        t = c.list
        t.setUpdatesEnabled(False)
        t.setRowCount(0)
        t.setRowCount(len(c.songs))
        for i, tr in enumerate(c.songs):
            tr.table, tr.row = t, i
            self.update_song_row(tr)
        t.setUpdatesEnabled(True)
        if c is self.ctxs.get(self.current_page):
            self.update_badge()

    def selected_songs(self, c):
        return [c.songs[r] for r in c.list.selected_rows() if c.songs and r < len(c.songs)]

    @staticmethod
    def get_pad(songs):
        return 3 if any((s.num or 0) > 99 for s in songs) else 2

    def start_service_download(self, c, text, d):
        """First time = find + download everything. With a song list for the same link = only what is still open."""
        self.set_busy(True)
        stages = val(c.source, MATCH_SOURCES) if c.source else ["ytm", "yt"]
        if c.key == "sc":
            stages = (["slsk"] if self.sc_mode(c).startswith("slsk") else []) + ["ytm", "yt"]
        if self.run.upgrade:
            stages = ["slsk"]                 # Upgrade my files: Soulseek's FLAC / 320 or nothing
        if c.songs and c.songs_url == text.strip() and not c.unread:
            self.run.name = c.songs_name
            todo = [s for s in c.songs if s.status in ("found", "found-yt", "manual", "pending", "failed", "available",
                                                      "original", "freedl", "found-slsk", "not-slsk")]
            if not todo:
                self.set_busy(False)
                self.file_log = None
                miss = sum(1 for s in c.songs if s.status in ("missing", "locked", "unavailable"))
                if miss:
                    self.show_song_view(c, True)
                    set_status(c.status, f"{miss} song(s) still need a source - select them and use Search... or Paste link...", "warn")
                else:
                    set_status(c.status, "Everything in the list is downloaded or skipped. Paste a new link to start over.", "success")
                return
            c.log.add(f"> Downloading {len(todo)} song(s) from the list...", "Accent")
            self.start_matching(c, todo, stages, c.number.isChecked())
            return

        def then(ok):
            if ok is None:          # stopped at the 100-song notice
                self.set_busy(False)
                self.file_log = None
                return
            if not ok:
                self.set_busy(False)
                self.save_run_log("failed", self.run_header("download"))
                return
            self.start_matching(c, list(c.songs), stages, c.number.isChecked())
        self.import_songs(c, then)

    # ------------------------------------------------------------ SoundCloud DRM fallback
    def start_sc_fallback(self, ids):
        c = self.run.ctx
        c.log.add("")
        c.log.add(f"> Looking up {len(ids)} locked track(s) to find them on YouTube Music...", "Accent")
        set_status(c.status, "Looking up locked tracks...")
        found = []
        a = ["--color", "never", "--no-warnings", "--ignore-no-formats-error", "--print",
             "%(id)s\t%(uploader)s\t%(title)s\t%(duration)s"] + [f"https://api.soundcloud.com/tracks/{i}" for i in ids]

        def on_line(line, src, _):
            p = line.split("\t")
            if src == "out" and len(p) == 4:
                artist, title = p[1], p[2]
                m = re.match(r"^(.+?)\s+[-–]\s+(.+)$", title)
                if m:
                    artist, title = m.group(1), m.group(2)
                found.append(Obj(artist=artist, title=title, album="", dur=to_float(p[3]), num=0,
                                 folder=self.run.name if self.run.sub else ""))
            elif line.strip():
                c.log.add(line, line_color(line))

        def on_exit(code, _):
            if not self.run.name and found:
                self.run.name = f"{found[0].artist} - {found[0].title}"
            self.start_matching(c, found, (["slsk"] if self.sc_mode(c).startswith("slsk") else []) + ["ytm", "yt"],
                                False)
        self.start_tool(self.ytdlp, a, on_line, on_exit)

    # ------------------------------------------------------------ matching engine
    @staticmethod
    def stages_for(tr, stages):
        """YouTube Music by ISRC first (exact recording) when the song has one and a known length."""
        isrc = bool(tr.isrc) and to_float(tr.dur) > 0 and bool(stages) and stages[0] == "ytm"
        return (["isrc"] if isrc else []) + list(stages)

    def start_matching(self, c, tracks, stages, number):
        if self.run.archive:
            number = False           # the archive sorts by album; a playlist keeps its own order in the Library
        self.mt = Obj(ctx=c, queue=deque(tracks), total=len(tracks), index=0, ok=0, skipped=0, missing=[], failed=[], files=[],
                      stages=stages, number=number, pad=self.get_pad(tracks), cur=None, tracks=list(tracks),
                      archive=self.run.archive)
        self.set_busy(True)
        self._owned = None
        for t in tracks:
            t.slsk = None
        c.log.add("")
        if stages and stages[0] == "slsk":
            if c.album_job and len(tracks) > 1 and not self.run.upgrade and \
                    c.songs_url == (self.run.url or "").strip():
                self.start_album_pass(c, tracks, list(stages[1:]))
                return
            self.start_slsk_pass(c, tracks, list(stages[1:]))
            return
        to_find = sum(1 for t in tracks if not t.url)
        if to_find:
            c.log.add(f"> Finding {to_find} song(s) on {'YouTube Music' if stages[0] == 'ytm' else 'YouTube'}...", "Accent")
        self.start_next_match()

    # ------------------------------------------------------------ Soulseek: all songs in one sockseek run
    def soulseek_login(self, problem=""):
        if SoulseekDialog(self, self.prefs, problem).exec():
            self.save_settings()
            return True
        return False

    def slsk_candidates(self, c, m, songs):
        """Songs that still need a Soulseek look-up. Unticked ones, links you picked yourself and (with
        'Skip songs I already have') songs already in the folder or library are left out."""
        out = []
        for tr in songs:
            if tr.status == "skip" or (tr.url and tr.status == "manual") or not self.sc_slsk_wanted(c, tr):
                continue
            tr.file = self.match_file(m, tr)
            if c.skip.isChecked() and not self.run.upgrade and (self.match_exists(m, tr) or self.match_owned(tr)):
                continue
            out.append(tr)
        return out

    def sc_mode(self, c):
        return SC_SOURCES.get(c.sc_src.currentText(), "slsk-locked") if c is not None and c.sc_src else ""

    def sc_slsk_wanted(self, c, tr):
        """On SoundCloud pages Soulseek looks for the locked tracks only - or every track with 'Soulseek first'."""
        if c.key != "sc":
            return True
        if tr.status in ("unavailable", "skip", "exists", "owned"):
            return False
        return self.sc_mode(c) == "slsk-first" or not tr.url

    def slsk_account(self, c, new=False):
        """No login yet: take the one sockseek's file still has, or make an account (Soulseek creates it on the
        first login) - no login box. Your own name can be set under 'Soulseek login...'."""
        user, pw = ("", "") if new else soulseek.read_config()
        if user and pw:
            self.prefs.update(SlskUser=user, SlskPass=pw)
        else:
            user, pw = soulseek.make_account()
            self.prefs.update(SlskUser=user, SlskPass=pw, SlskAuto=True)
            c.log.add(f"> Made a Soulseek account for you: \"{user}\" (change it under Soulseek login...)", "Accent")
        self.save_settings()

    def slsk_ready(self, c, go, give_up):
        """Login + sockseek installed, then go(). give_up(why) when there is no sockseek."""
        if not soulseek.has_login(self.prefs):
            self.slsk_account(c)
        if tools.find("sockseek"):
            go()
            return
        c.log.add("> Getting the Soulseek helper (sockseek, about 45 MB, only this once)...", "Accent")

        def prog(x):
            what, d, t = x
            set_status(c.status, f"Downloading the Soulseek helper  {d / 1048576:.0f} of {t / 1048576:.0f} MB"
                       if t else "Setting up the Soulseek helper...")
            if t:
                set_progress(c.bar, d / t * 100)

        def done(res, err):
            if self.cancelled:
                give_up("cancelled")
            elif err:
                c.log.add(f"    could not get sockseek: {err}", "Danger")
                give_up("tool")
            else:
                c.log.add(f"    sockseek {res} ready", "Success")
                self.refresh_tool_label()
                go()
        in_thread(lambda rep: tools.install_sockseek(lambda w, d, t: rep((w, d, t))), done, prog)

    def slsk_run(self, c, cands, extra, on_done, label, out_dir=None):
        """One sockseek run over `cands`. on_done(st) gets: st.found {id(track): (track, event)}, st.results
        {id(track): [files]} (Check), st.events, st.errors, st.dir."""
        try:
            soulseek.write_config(self.prefs["SlskUser"], self.prefs["SlskPass"])
            inc = Path(out_dir or self.run.dir) / f".soulseek-{uuid.uuid4().hex[:8]}"
            inc.mkdir(parents=True, exist_ok=True)
            rows = soulseek.write_list(cands, inc / "songs.csv")
        except OSError as e:
            on_done(Obj(found={}, results={}, events=0, errors=[f"could not write its files: {e}"], dir=None,
                        cands=cands))
            return
        st = Obj(dir=inc, rows=rows, cands=cands, found={}, results={}, done=0, total=len(cands), by_key={},
                 errors=[], events=0, lists=[], on_done=on_done)
        for tr in cands:
            st.by_key.setdefault(soulseek.key(tr.artist, tr.title), []).append(tr)
            tr.status = "checking"
            self.update_song_row(tr)
        for i, ln in enumerate(label.split("\n")):
            c.log.add(ln, "Muted" if i else "Accent")
        set_status(c.status, f"Soulseek: searching {len(cands)} song(s)...")
        set_progress(c.bar, 0)
        a = soulseek.args(inc / "songs.csv", inc, val(c.slsk_q, soulseek.QUALITY), self.prefs.get("SlskPort") or 0,
                          extra)
        self.start_tool(tools.find("sockseek"), a, self._slsk_line, self._slsk_exit, st)

    @staticmethod
    def _slsk_find(st, d):
        for tr in st.by_key.get(soulseek.key(d.get("artist"), d.get("title")), []):
            if id(tr) not in st.found:
                return tr
        return None

    def _slsk_line(self, line, src, st):
        c = self.slsk_ctx
        res = soulseek.parse_results(line)
        if res is not None:                      # Check: the files found for the next song in the list
            st.lists.append(res)
            return
        ev = soulseek.parse(line)
        if not ev:
            t = line.strip()
            if not t:
                return
            if ("Error" in t or "error" in t or soulseek.LOGIN_WORDS.search(t)) and "No Soulseek file results" not in t \
                    and "child jobs" not in t:
                st.errors = (st.errors + [t])[-6:]
                if st.events:
                    c.log.add(f"    {t}", "Warn")
            elif t.startswith("[cli] Completed"):
                c.log.add(f"    {t[6:]}", "Muted")
            return
        typ, d = ev
        st.events += 1
        if typ == "download_start":
            tr = self._slsk_find(st, d)
            if tr:
                tr.status = "downloading"
                self.update_song_row(tr)
        elif typ == "track_state" and d.get("lifecycleState") == "Terminal":
            st.done += 1
            set_progress(c.bar, st.done / max(1, st.total) * 100)
            ok = d.get("terminalOutcome") == "Succeeded"
            row = soulseek.row_of(d.get("downloadPath")) if ok and d.get("downloadPath") else None
            tr = st.rows.get(row) if row else self._slsk_find(st, d)
            if ok and tr:
                st.found[id(tr)] = (tr, d)
                if d.get("downloadPath"):
                    c.log.add(f"    found: {tr.file.name}  -  {soulseek.describe(d)}", "Success")
            elif tr:
                tr.status = "pending"
                self.update_song_row(tr)
                why = re.sub(r"(?<!^)([A-Z])", r" \1", d.get("failureReason") or "").lower() or "not found"
                c.log.add(f"    not on Soulseek: {tr.file.name}  ({why})", "Muted")
            set_status(c.status, f"Soulseek: {st.done} of {st.total} looked up, {len(st.found)} found")

    def _slsk_exit(self, code, st):
        if st.lists and len(st.lists) == len(st.cands):          # Check: results come in list order
            for tr, res in zip(st.cands, st.lists):
                if res:
                    st.results[id(tr)] = res
        elif st.lists:                                            # lists don't line up: trust the per-song events
            for tr, _ in st.found.values():
                st.results[id(tr)] = [{}]
        st.on_done(st)

    def slsk_problem(self, st):
        """None when sockseek got going; otherwise ('login' | 'other', message)."""
        if st.events:
            return None
        text = " ".join(st.errors)
        if soulseek.is_login_error(text):
            user = self.prefs.get("SlskUser") or ""
            return "login", (f"Soulseek refused the login: the user name \"{user}\" exists with a different "
                             "password. Enter that account's password, or pick a new user name (Soulseek makes "
                             "the account the first time you log in).")
        return "other", (st.errors[-1] if st.errors else "sockseek stopped before searching") + \
            " - check your internet / VPN, or try again in 30 minutes if the account was banned for too many searches."

    def slsk_stop(self, c, st, prev, kind, msg, download=True):
        """Soulseek never got going: put every song back the way it was and end the run - no 'not found'."""
        import shutil
        if st.dir:
            shutil.rmtree(st.dir, ignore_errors=True)
        for tr in st.cands:
            tr.status = prev.get(id(tr), "pending")
            self.update_song_row(tr)
        c.log.add(f"    {msg}", "Danger")
        self.set_busy(False)
        short = "Soulseek login failed - fix it and press the button again" if kind == "login" else \
            "Soulseek did not work - see the Log"
        set_status(c.status, short, "error")
        set_progress(c.bar, 0)
        c.log.add(f"--- {c.status.text()} ---", status_color(c.status))
        if download:
            self.save_run_log(self.run.name, self.run_header("download"))
            self.log_saved(c.log)
        self.file_log = None
        if kind == "login" and self.prefs.get("SlskAuto"):
            self.slsk_account(c, new=True)      # the made-up name was taken: make another one
            set_status(c.status, "That Soulseek name was taken - made a new one. Press Download (or Check) again",
                       "warn")
        elif kind == "login":
            def ask():
                if self.soulseek_login(msg):
                    set_status(c.status, "Soulseek login saved - press Download (or Check) again", "success")
            QTimer.singleShot(50, ask)

    # ---- Download: Soulseek first, then (optionally) YouTube Music / YouTube for the rest
    def start_slsk_pass(self, c, tracks, rest):
        m = self.mt
        self.slsk_ctx = c
        cands = self.slsk_candidates(c, m, tracks)
        if not cands:
            m.stages = rest
            self.start_next_match()
            return
        prev = {id(tr): tr.status for tr in cands}

        def give_up(why):
            if why == "cancelled":
                self.complete_matching()
            elif why == "login":
                self.set_busy(False)
                self.file_log = None
                set_status(c.status, "Soulseek needs a login - click Soulseek login..., or pick YouTube Music under "
                                     "'Find the songs on'", "warn")
                c.log.add("    no login - nothing downloaded", "Warn")
            else:
                self._slsk_skip(c, cands, rest, "the Soulseek helper could not be installed")

        def first(st):
            if self.cancelled:
                return self._slsk_cancel(st)
            problem = self.slsk_problem(st)
            if problem:
                kind, msg = problem
                if kind == "login" or not rest:
                    return self.slsk_stop(c, st, prev, kind, msg)
                c.log.add(f"    Soulseek did not work: {msg}", "Danger")
                for tr in st.cands:
                    tr.status = prev.get(id(tr), "pending")
                    self.update_song_row(tr)
                return self._slsk_skip(c, st.cands, rest, "it could not get going")
            missed = [tr for tr in st.cands if id(tr) not in st.found]
            if not missed:
                return self._slsk_finish(c, [st], rest)
            self.slsk_run(c, missed, soulseek.HARDER,
                          lambda st2: self._slsk_finish(c, [st, st2], rest),
                          f"> Searching harder for {len(missed)} song(s) - looser search, longer wait...")

        self.slsk_ready(c, lambda: self.slsk_run(
            c, cands, (), first,
            f"> Looking for {len(cands)} song(s) on Soulseek - {c.slsk_q.currentText().split('  (')[0]}...\n"
            "    searches are spaced out so Soulseek doesn't ban the account - long lists take a while"), give_up)

    # ---- Download album: the whole album folder from Soulseek first, then the gaps song by song
    def start_album_pass(self, c, tracks, rest):
        m = self.mt
        job = c.album_job
        self.slsk_ctx = c
        cands = self.slsk_candidates(c, m, tracks)
        if len(cands) < 2:                       # you have (almost) all of it: just the missing songs
            self.start_slsk_pass(c, tracks, rest)
            return
        prev = {id(tr): tr.status for tr in cands}

        def give_up(why):
            if why == "cancelled":
                self.complete_matching()
            else:
                self.start_slsk_pass(c, tracks, rest)

        def go():
            try:
                soulseek.write_config(self.prefs["SlskUser"], self.prefs["SlskPass"])
                inc = Path(self.run.dir) / f".soulseek-album-{uuid.uuid4().hex[:8]}"
                inc.mkdir(parents=True, exist_ok=True)
                soulseek.write_album(inc / "album.csv", job.artist, job.title, len(tracks))
            except OSError:
                self.start_slsk_pass(c, tracks, rest)
                return
            st = Obj(dir=inc, cands=cands, found={}, results={}, errors=[], events=0, lists=[], by_key={}, rows={},
                     done=0, total=len(cands), prev=prev)
            for tr in cands:
                tr.status = "checking"
                self.update_song_row(tr)
            c.log.add(f"> Looking for the whole album on Soulseek: {job.artist} - {job.title} ({len(tracks)} songs)...",
                      "Accent")
            c.log.add("    one folder = the same rip and quality for every song; missing songs are found one by one "
                      "after", "Muted")
            set_status(c.status, "Soulseek: looking for the album folder...")
            set_progress(c.bar, 0)
            a = soulseek.album_args(inc / "album.csv", inc, val(c.slsk_q, soulseek.QUALITY), self.prefs.get("SlskPort") or 0)
            self.start_tool(tools.find("sockseek"), a, self._album_line, lambda code, st: self._album_exit(c, st, rest), st)
        self.slsk_ready(c, go, give_up)

    def _album_line(self, line, src, st):
        c = self.slsk_ctx
        ev = soulseek.parse(line)
        if not ev:
            t = line.strip()
            if t and ("Error" in t or "error" in t or soulseek.LOGIN_WORDS.search(t)) and "No Soulseek file results" not in t:
                st.errors = (st.errors + [t])[-6:]
            return
        typ, d = ev
        st.events += 1
        if typ == "download_start":
            st.done += 1
            if st.done == 1:
                c.log.add(f"    found a folder ({d.get('username') or 'someone'}) - downloading it", "Success")
            set_status(c.status, f"Soulseek: downloading the album folder - file {st.done}...")
            set_progress(c.bar, min(95, st.done / max(1, st.total) * 100))

    def _album_exit(self, c, st, rest):
        from .library import AUDIO_EXTS, read_track
        if self.cancelled:
            return self._slsk_cancel(st)
        problem = self.slsk_problem(st)
        if problem and problem[0] == "login":
            return self.slsk_stop(c, st, st.prev, *problem)
        files = [f for f in st.dir.rglob("*") if f.suffix.lower() in AUDIO_EXTS] if st.dir else []
        info = {f: (read_track(f) or {}) for f in files}
        used = set()
        for tr in st.cands:
            want = soulseek.loose(tr.title)
            best = None
            for f, t in info.items():
                if f in used:
                    continue
                got = soulseek.loose(t.get("title") or f.stem)
                if not want or not got or not (want == got or (len(want) > 3 and (want in got or got in want))):
                    continue
                diff = abs((t.get("length") or 0) - to_float(tr.dur)) if t.get("length") and tr.dur else 0
                if diff <= 6 and (best is None or diff < best[1]):
                    best = (f, diff)
            if best:
                f = best[0]
                used.add(f)
                t = info[f]
                lossy = f.suffix.lower() in (".mp3", ".m4a", ".ogg", ".opus", ".aac")
                st.found[id(tr)] = (tr, {"downloadPath": str(f), "extension": f.suffix.lstrip(".").lower(),
                                         "bitRate": int((t.get("bitrate") or 0) / 1000) if lossy else 0,
                                         "username": "the album folder"})
            else:
                tr.status = st.prev.get(id(tr), "pending")
                self.update_song_row(tr)
        if files:
            c.log.add(f"    album folder: {len(st.found)} of {len(st.cands)} song(s) of the tracklist", "Success"
                      if len(st.found) == len(st.cands) else "Warn")
        else:
            c.log.add("    no complete album folder on Soulseek - finding the songs one by one", "Muted")

        def after(left):
            if left and not self.cancelled:
                self.start_slsk_pass(c, left, rest)
            else:
                self.mt.stages = rest
                self.start_next_match()
        self._slsk_finish(c, [st], rest, after=after)

    def _slsk_cancel(self, st):
        import shutil
        if st.dir:
            shutil.rmtree(st.dir, ignore_errors=True)
        for tr in st.cands:
            if tr.status in ("checking", "downloading"):
                tr.status = "pending"
                self.update_song_row(tr)
        self.complete_matching()

    def _slsk_skip(self, c, cands, rest, why):
        m = self.mt
        if rest:
            c.log.add(f"> Soulseek skipped ({why}) - using {'YouTube Music' if rest[0] == 'ytm' else 'YouTube'} instead",
                      "Warn")
        else:
            for tr in cands:
                tr.slsk, tr.status = "missing", "missing"
                m.missing.append(tr.file.name)
                self.update_song_row(tr)
        m.stages = rest
        self.start_next_match()

    def _slsk_finish(self, c, runs, rest, after=None):
        """Move, rename, tag and quality-check what Soulseek found (both tries), then go on with the rest
        (or after(songs still missing), for the album folder pass)."""
        import shutil
        m = self.mt
        if self.cancelled:
            for st in runs:
                if st.dir:
                    shutil.rmtree(st.dir, ignore_errors=True)
            return self._slsk_cancel(runs[0])
        cands = runs[0].cands
        found = {}
        for st in runs:
            found.update(st.found)
        meta, thumb, ffmpeg, run_dir = c.meta.isChecked(), c.thumb.isChecked(), self.ffmpeg, self.run.dir
        items = [found[id(tr)] for tr in cands if id(tr) in found and found[id(tr)][1].get("downloadPath")]

        def work(report):
            import os
            from . import quality
            from .library import fetch_bytes, fill_missing_album, write_cover, write_tags
            out = []
            for i, (tr, d) in enumerate(items, 1):
                report(i)
                src = Path(d["downloadPath"])
                if not src.exists():
                    continue
                dest_dir = Path(run_dir) / tr.file.sub
                dest_dir.mkdir(parents=True, exist_ok=True)
                dest = dest_dir / (tr.file.name + src.suffix.lower())
                os.replace(src, dest)
                notes = []
                if meta:
                    # only what we know: an empty value would wipe the file's own tag (Spotify playlists
                    # don't say the album, the Soulseek file usually does)
                    tags = {k: v for k, v in (("title", tr.title), ("artist", tr.artist), ("album", tr.album)) if v}
                    if (m.number or (m.archive and tr.in_album)) and tr.num:
                        tags["track"] = str(tr.num)
                    try:
                        write_tags(dest, tags)
                        if fill_missing_album(dest, cover_too=thumb):
                            notes.append("album looked up online")
                    except Exception:  # noqa: BLE001 - odd file: keep its own tags
                        notes.append("tags not written")
                if thumb:
                    try:
                        cov = cover_url(tr)
                        if cov:
                            write_cover(dest, fetch_bytes(cov))
                    except Exception:  # noqa: BLE001
                        notes.append("cover not added")
                try:
                    q = quality.check_file(dest, ffmpeg, to_float(tr.dur), d.get("bitRate") or 0)
                except Exception as e:  # noqa: BLE001
                    q = ("ok", f"not checked ({str(e)[:80]})", None)
                out.append((tr, str(dest), q, d, notes))
            return out

        def done(res, err):
            for st in runs:
                if st.dir:
                    shutil.rmtree(st.dir, ignore_errors=True)
            if err:
                c.log.add(f"    could not finish the Soulseek files: {err}", "Danger")
            res = res or []
            doubtful = 0
            for tr, path, (kind, text, _), d, notes in res:
                tr.slsk, tr.got, tr.path = "done", True, path
                tr.status = {"ok": "done", "suspect": "done-check", "fake": "done-fake"}.get(kind, "done")
                tr.src_q = soulseek.describe(d).split(" from ")[0]
                tr.match_title = "Soulseek"
                m.ok += 1
                m.files.append(path)
                self.update_song_row(tr)
                extra = f"  ({', '.join(notes)})" if notes else ""
                c.log.add(f"    {tr.file.name}: {text}{extra}", {"suspect": "Warn", "fake": "Danger"}.get(kind, "Muted"))
                doubtful += kind != "ok"
            left = [tr for tr in cands if tr.slsk != "done"]
            if after:
                return after(left)
            c.log.add(f"> Soulseek: {len(res)} of {len(cands)} song(s) downloaded"
                      + (f" - {doubtful} with doubtful quality, see above" if doubtful else ""),
                      "Success" if res and not doubtful else "Warn")
            if left and rest:
                c.log.add(f"> {len(left)} song(s) not on Soulseek - trying "
                          f"{'YouTube Music' if rest[0] == 'ytm' else 'YouTube'}...", "Accent")
            elif left:
                for tr in left:
                    tr.slsk, tr.status = "missing", "missing"
                    m.missing.append(tr.file.name)
                    self.update_song_row(tr)
            m.stages = rest
            self.start_next_match()

        if not items:
            return done([], None)
        set_status(c.status, "Soulseek: tagging and checking the files...")
        in_thread(work, done, lambda i: set_status(c.status, f"Soulseek: tagging and checking file {i} of {len(items)}..."))

    # ---- Check: what Soulseek has for each song, without downloading
    def start_slsk_check(self, c, rest):
        self.slsk_ctx = c
        m = Obj(ctx=c, number=c.number.isChecked(), pad=self.get_pad(c.songs))
        self._owned = None
        for tr in c.songs:                       # the songs Check leaves out, marked like the YouTube Check does
            if tr.status == "skip" or (tr.url and tr.status == "manual") or (tr.mode == "sc" and c.key != "sc"):
                continue
            tr.file = self.match_file(m, tr)
            if c.skip.isChecked() and self.match_exists(m, tr):
                tr.status = "exists"
                self.update_song_row(tr)
            elif c.skip.isChecked() and not self.run.upgrade and self.match_owned(tr):
                tr.status = "owned"
                self.update_song_row(tr)
        cands = [tr for tr in self.slsk_candidates(c, m, c.songs) if tr.mode != "sc" or self.sc_mode(c) == "slsk-first"]

        def finish(rest_songs=()):
            if rest_songs and rest and not self.cancelled:
                c.log.add(f"> {len(rest_songs)} song(s) not on Soulseek - checking "
                          f"{'YouTube Music' if rest[0] == 'ytm' else 'YouTube'}...", "Accent")
                self.start_check_queue(c, rest, songs=rest_songs, slsk_done=True)
                return
            self.chk = Obj(ctx=c, queue=deque(), running=0, total=0, done=0, stages=["slsk"], m=m, finished=True,
                           slsk_pass=True)
            self.complete_check()

        if not cands:
            return finish()
        prev = {id(tr): tr.status for tr in cands}

        def give_up(why):
            if why == "login":
                self.set_busy(False)
                set_status(c.status, "Soulseek needs a login - click Soulseek login...", "warn")
            else:
                for tr in cands:
                    tr.status = prev.get(id(tr), "pending")
                    self.update_song_row(tr)
                finish()

        def first(st):
            if self.cancelled:
                return self._slsk_check_cancel(st, prev)
            problem = self.slsk_problem(st)
            if problem:
                return self.slsk_stop(c, st, prev, *problem, download=False)
            missed = [tr for tr in st.cands if id(tr) not in st.results]
            if not missed:
                return show([st])
            self.slsk_run(c, missed, soulseek.CHECK_ONLY + soulseek.HARDER, lambda st2: show([st, st2]),
                          f"> Searching harder for {len(missed)} song(s) - looser search, longer wait...", TEMP_DIR)

        def show(runs):
            import shutil
            results = {}
            for st in runs:
                results.update(st.results)
                if st.dir:
                    shutil.rmtree(st.dir, ignore_errors=True)
            if self.cancelled:
                return self._slsk_check_cancel(runs[0], prev)
            not_found = []
            for tr in cands:
                res = results.get(id(tr))
                if res:
                    tr.src_q, tr.match_title = soulseek.describe_result(res[0])
                    tr.status = "found-slsk"
                    c.log.add(f"    on Soulseek: {tr.file.name}  -  {tr.src_q}, {len(res)} file(s)", "Success")
                elif c.key == "sc" and tr.url:      # 'Soulseek first': not there, so SoundCloud's own file
                    tr.status = prev.get(id(tr), "available")
                    c.log.add(f"    not on Soulseek: {tr.file.name} - SoundCloud's file then", "Muted")
                else:
                    tr.status, tr.src_q, tr.match_title = "not-slsk", "", ""
                    c.log.add(f"    not on Soulseek: {tr.file.name}", "Muted")
                    not_found.append(tr)
                self.update_song_row(tr)
            finish(not_found)

        self.slsk_ready(c, lambda: self.slsk_run(
            c, cands, soulseek.CHECK_ONLY, first,
            f"> Checking {len(cands)} song(s) on Soulseek - nothing is downloaded yet...", TEMP_DIR), give_up)

    def _slsk_check_cancel(self, st, prev):
        import shutil
        if st.dir:
            shutil.rmtree(st.dir, ignore_errors=True)
        for tr in st.cands:
            if tr.status == "checking":
                tr.status = prev.get(id(tr), "pending")
                self.update_song_row(tr)
        self.set_busy(False)
        set_status(self.slsk_ctx.status, "Check cancelled", "warn")
        set_progress(self.slsk_ctx.bar, 0)

    def match_file(self, m, tr):
        name = song_name(tr)
        if m.number and tr.num:
            name = f"{int(tr.num):0{m.pad}d} - " + name
        sub = safe_name(tr.folder) if m.ctx.folder.isChecked() and tr.folder else ""
        return Obj(name=safe_name(name), sub=sub)

    def match_exists(self, m, tr):
        """The song is already in the save folder under its name - in any audio format (a FLAC from Soulseek
        counts when you now ask for MP3, and the other way round)."""
        base = Path(self.run.dir) / tr.file.sub / tr.file.name
        exts = ["mp3", "m4a", "opus", "ogg", "flac", "wav", "aiff", "aif", "webm"]
        return any(Path(f"{base}.{x}").exists() for x in exts)

    def match_owned(self, tr):
        """Where the song already is in the Library (same artist + title) - the music folder's copy first -
        going by the Library's last scan. None when you don't have it."""
        if self._owned is None:
            from .library import Library, norm_key
            self._owned = {}
            arch = str(self.mf.archive)
            try:
                for t in Library().tracks.values():
                    k = norm_key(t)
                    if k and (k not in self._owned or t["path"].startswith(arch)):
                        self._owned[k] = t["path"]
            except Exception:  # noqa: BLE001 - no library yet
                self._owned = {}
        if not self._owned or not tr.title:
            return None
        from .library import norm_key
        main = soulseek.first_artists(tr.artist)
        for a in dict.fromkeys(x for x in (tr.artist or "", main) if x):
            p = self._owned.get(norm_key({"artist": a, "title": tr.title, "path": ""}))
            if p and Path(p).exists():
                tr.owned_path = p
                return p
        return None

    def find_song_file(self, tr):
        if tr.path and Path(tr.path).exists():
            return tr.path
        base = Path(self.run.dir) / tr.file.sub / tr.file.name
        for x in ("mp3", "m4a", "flac", "aiff", "aif", "opus", "ogg", "wav", "webm"):
            if Path(f"{base}.{x}").exists():
                return f"{base}.{x}"
        return None

    def start_next_match(self):
        m = self.mt
        c = m.ctx
        if self.cancelled:
            self.complete_matching()
            return
        tr = m.cur
        if tr and not tr.got and not tr.url and (tr.stage or 0) + 1 < len(tr.stages):
            tr.stage = (tr.stage or 0) + 1
            c.log.add("    no exact match by ISRC - searching by name..." if tr.stages[tr.stage - 1] == "isrc"
                      else "    not on YouTube Music - trying YouTube...", "Muted")
        else:
            while True:
                if not m.queue:
                    self.complete_matching()
                    return
                tr = m.queue.popleft()
                m.index += 1
                if tr.status == "skip" or tr.slsk in ("done", "missing"):
                    continue
                tr.stage, tr.got, tr.video, tr.path, tr.block = 0, False, "", None, None
                tr.stages = self.stages_for(tr, m.stages)
                tr.file = self.match_file(m, tr)
                c.log.add(f"[{m.index}/{m.total}] {tr.file.name}", "Text")
                if c.skip.isChecked() and self.match_exists(m, tr):
                    m.skipped += 1
                    tr.status = "exists"
                    self.update_song_row(tr)
                    c.log.add("    already in the folder - skipped", "Muted")
                    continue
                if c.skip.isChecked() and not self.run.upgrade and self.match_owned(tr):
                    m.skipped += 1
                    m.owned = (m.owned or 0) + 1
                    tr.status = "owned"
                    self.update_song_row(tr)
                    c.log.add("    already in your library - skipped", "Muted")
                    continue
                if not tr.url and not tr.stages:       # nothing left to search (Soulseek only, not found there)
                    tr.status = "missing"
                    m.missing.append(song_name(tr))
                    self.update_song_row(tr)
                    continue
                break
            m.cur = tr
        tr.status = "downloading"
        self.update_song_row(tr)
        set_status(c.status, f"Song {m.index} of {m.total}  |  {tr.file.name}")
        set_progress(c.bar, (m.index - 1) / max(1, m.total) * 100)

        # 'direct' = a known link (from Check, Search or Paste); otherwise search YouTube Music / YouTube
        source = "direct" if tr.url else tr.stages[tr.stage]
        tr.eff = tr.url_source if tr.url else ("ytm" if source == "isrc" else source)
        # YouTube Music art is the album cover (cropped square). Other sources get the Spotify/TIDAL cover afterwards.
        tr.need_cover = c.thumb.isChecked() and tr.eff not in ("ytm", "sc") and bool(tr.site or tr.cover)
        a = ["--newline", "--color", "never", "--no-mtime", "-P", self.run.dir] + self.audio_args(c) + self.tag_args(c)
        if c.thumb.isChecked():
            a += ["--ppa", "ThumbnailsConvertor+ffmpeg_o:-vf crop=ih:ih"]   # square art
        if c.meta.isChecked() and tr.eff != "sc":
            if tr.title:
                a += ["--parse-metadata", meta_value(tr.title) + ":(?P<meta_title>.+)"]
            if tr.artist:
                a += ["--parse-metadata", meta_value(tr.artist) + ":(?P<meta_artist>.+)"]
            if tr.album:
                a += ["--parse-metadata", meta_value(tr.album) + ":(?P<meta_album>.+)"]
            if (m.number or (m.archive and tr.in_album)) and tr.num:
                a += ["--parse-metadata", meta_value(str(tr.num)) + ":(?P<meta_track>.+)"]
        out = tr.file.sub + "/" if tr.file.sub else ""
        a += ["-o", out + tr.file.name.replace("%", "%%") + ".%(ext)s"]
        a += self.cookie_args(c) + self.source_print_args() + self.tls_args()
        if source == "direct":
            a += ["--no-playlist", "-I", "1", "--", tr.url]
        else:
            query = tr.isrc if source == "isrc" else search_query(tr)
            a += dur_filter_args(tr, source) + ["--max-downloads", "1"] + search_args(query, source)
        self.start_tool(self.ytdlp, a, self._match_line, self._match_exit, tr)

    def _match_line(self, line, src, tr):
        m = self.mt
        if self.src_pending:
            tr.src_q = self.write_source_line(m.ctx, True)
            self.update_song_row(tr)
        if re.match(r"^\[info\] Writing '.*' to: .*ytgui-src-", line):
            self.src_pending = True
            return
        mm = re.match(r"^\[download\]\s+(\d+(?:\.\d+)?)%", line)
        if mm:
            set_progress(m.ctx.bar, ((m.index - 1) + float(mm.group(1)) / 100) / max(1, m.total) * 100)
            return
        mm = re.match(r"^\[info\] (\S+): Downloading \d+ format", line)
        if mm:
            tr.video = mm.group(1)
        mm = re.match(r"^\[ExtractAudio\] Destination: (.+)$", line)
        if mm:
            tr.path = mm.group(1)
        if re.match(r"^\[ExtractAudio\] ", line) or "has already been downloaded" in line:
            tr.got = True
        if line.startswith("ERROR"):
            m.ctx.log.add(f"    {line}", "Danger")
            if yt_block(line):
                tr.block = yt_block(line)

    def _match_exit(self, code, tr):
        m = self.mt
        if self.src_pending:
            tr.src_q = self.write_source_line(m.ctx, True)
        if tr.got:
            m.ok += 1
            frm = {"ytm": "YouTube Music", "yt": "YouTube", "sc": "SoundCloud"}.get(tr.eff, "your link")
            if not tr.url and tr.video:
                tr.url, tr.url_source, tr.match_title = f"https://youtu.be/{tr.video}", tr.eff, frm
            tr.status = "done"
            got = self.find_song_file(tr)
            if got:
                m.files.append(got)
            self.update_song_row(tr)
            m.ctx.log.add(f"    OK - from {frm} ({tr.url})", "Success")
            m.cur = None
            if tr.need_cover and not self.cancelled:
                self.start_cover_embed(tr)
                return
        elif self.cancelled:
            tr.status = "manual" if tr.url else "pending"
            self.update_song_row(tr)
        elif tr.url:
            m.failed.append(tr.file.name)
            tr.status = "failed"
            self.update_song_row(tr)
            m.ctx.log.add("    download failed - see the error above", "Danger")
            m.cur = None
        elif tr.stage + 1 >= len(tr.stages):
            m.missing.append(tr.file.name)
            tr.status = "missing"
            self.update_song_row(tr)
            if tr.block:
                m.blocked = (m.blocked or 0) + 1
                m.ctx.log.add(f"    not downloaded - {tr.block}", "Warn")
            else:
                m.ctx.log.add("    not found - no result with the same length", "Warn")
            m.cur = None
        self.start_next_match()

    def start_cover_embed(self, tr):
        """Replace the embedded picture with the original Spotify/TIDAL album cover (mp3 / m4a / flac)."""
        log = self.mt.ctx.log
        f = self.find_song_file(tr)
        ext = Path(f).suffix.lstrip(".").lower() if f else ""
        if ext not in ("mp3", "m4a", "flac"):
            self.start_next_match()
            return
        img = TEMP_DIR / f"ytgui-cover-{uuid.uuid4().hex}.jpg"

        def work(_):
            cov = cover_url(tr)
            if not cov:
                return False
            net.download(cov, img, ua=net.BROWSER_UA)
            return True

        def done(ok, err):
            if err:
                log.add("    (could not download the album cover - kept the video picture)", "Muted")
            if not ok or self.cancelled:
                img.unlink(missing_ok=True)
                self.start_next_match()
                return
            tmp = f"{f}.cover.{ext}"
            a = ["-hide_banner", "-nostdin", "-loglevel", "error", "-y", "-i", f, "-i", str(img),
                 "-map", "0:a", "-map", "1:0", "-c", "copy"]
            if ext == "mp3":
                a += ["-id3v2_version", "3"]
            a += ["-disposition:v:0", "attached_pic", tmp]

            def on_line(line, src, _):
                if line.strip():
                    log.add(f"    {line}", "Danger")

            def on_exit(code, _):
                if code == 0 and Path(tmp).exists():
                    try:
                        Path(tmp).replace(f)
                        log.add("    cover: original album art", "Muted")
                    except OSError:
                        Path(tmp).unlink(missing_ok=True)
                else:
                    Path(tmp).unlink(missing_ok=True)
                img.unlink(missing_ok=True)
                self.start_next_match()
            self.start_tool(self.ffmpeg, a, on_line, on_exit)
        in_thread(work, done)

    def needs_aiff(self, c):
        return bool(c and c.afmt and val(c.afmt, AUDIO_FORMATS) == "aiff" and (c.key != "yt" or c.mode == "audio"))

    def post_aiff(self, c, files, then):
        """After a download in AIFF mode: turn the FLAC files into AIFF (tags + cover carried over)."""
        from . import library as L
        flacs = list(dict.fromkeys(f for f in files if f and f.lower().endswith(".flac") and Path(f).exists()))
        if not flacs:
            then()
            return
        c.log.add("")
        c.log.add(f"> Making {len(flacs)} AIFF file(s) (keeps the tags and cover art)...", "Accent")
        ff = self.ffmpeg

        def work(report):
            bad = []
            for i, f in enumerate(flacs, 1):
                report(i)
                try:
                    L.flac_to_aiff(f, ff)
                except Exception as e:  # noqa: BLE001
                    bad.append(f"{Path(f).name}: {e}")
            return bad

        def done(bad, err):
            for b in bad or []:
                c.log.add(f"    AIFF failed - kept the FLAC: {b}", "Danger")
            c.log.add(f"    {len(flacs) - len(bad or [])} AIFF file(s) ready", "Success")
            then()
        in_thread(work, done, lambda i: set_status(c.status, f"Making AIFF files... {i} of {len(flacs)}"))

    @staticmethod
    def finish_text(m):
        """'Done: 18 downloaded · 2 you already have · 1 not found' - short enough to fit the status line."""
        parts = [f"{m.ok} downloaded"]
        owned = m.owned or 0
        if m.skipped - owned:
            parts.append(f"{m.skipped - owned} already in the folder")
        if owned:
            parts.append(f"{owned} already in your library")
        if m.missing:
            parts.append(f"{len(m.missing)} not found")
        if m.failed:
            parts.append(f"{len(m.failed)} failed")
        return "Done: " + " · ".join(parts)

    @staticmethod
    def finish_tip(c, m):
        """One line of advice for what's left, matching where the songs were looked for."""
        if not (m.missing or m.failed):
            return ""
        if m.blocked:
            return ("YouTube refused some look-ups (bot check) - this usually means a VPN: turn it off for the "
                    "download, or choose your browser under 'Browser login' so YouTube sees you're logged in")
        if m.stages == [] and not m.failed and c.source and val(c.source, MATCH_SOURCES) == ["slsk"]:
            return ("songs not on Soulseek: pick 'Soulseek, then YouTube Music' under Find the songs on and press "
                    "Download again, or select them and use Search... / Paste link...")
        if c.list:
            return "select the missing songs in the list, use Search... or Paste link..., then press Download again"
        return "see the Log for what went wrong"

    def complete_matching(self):
        m = self.mt
        c = m.ctx
        if self.needs_aiff(c) and not m.aiff_done and not self.cancelled and m.files:
            m.aiff_done = True
            self.post_aiff(c, m.files, self.complete_matching)
            return
        if m.archive and not m.filed:
            m.filed = True
            entries = []
            for tr in m.tracks:
                if tr.status in ("done", "done-check", "done-fake"):
                    f = self.find_song_file(tr)
                    if f and not self.mf.in_archive(f):
                        entries.append(Obj(path=f, tr=tr, fake=tr.status == "done-fake"))
            self.file_run(c, entries, self.complete_matching, m)
            return
        self.set_busy(False)
        if self.cancelled:
            set_status(c.status, f"Cancelled ({m.ok} downloaded)", "warn")
            set_progress(c.bar, 0)
            for tr in c.songs or []:
                if tr.status in ("downloading", "checking"):
                    tr.status = "pending"
                    self.update_song_row(tr)
        elif m.missing or m.failed:
            set_status(c.status, self.finish_text(m), "warn")
            set_progress(c.bar, 100, "warn")
            c.log.add("")
            if m.missing:
                c.log.add("=== Not found ===", "Warn")
                for x in m.missing:
                    c.log.add(f"  - {x}", "Warn")
            if m.failed:
                c.log.add("=== Download failed ===", "Danger")
                for x in m.failed:
                    c.log.add(f"  - {x}", "Danger")
            tip = self.finish_tip(c, m)
            if tip:
                c.log.add(f"Tip: {tip}", "Accent")
                c.status.setToolTip(tip)
            if c.list:
                self.show_song_view(c, True)
        else:
            set_status(c.status, self.finish_text(m), "success")
            set_progress(c.bar, 100, "success")
        if c.unread and not self.cancelled:
            set_status(c.status, f"{c.unread} song(s) of the list could not be read - press Download again in a "
                                 "minute to get them. " + c.status.text(), "warn")
            set_progress(c.bar, 100, "warn")
        c.log.add(f"--- {c.status.text()} ---", status_color(c.status))
        self.save_run_log(self.run.name, self.run_header("download"))
        self.log_saved(c.log)
        self.notify_done(c)

    # ------------------------------------------------------------ Check: search every song (4 at a time)
    def move_to_right_tab(self, c, url):
        site = site_of(url.split()[0])
        if site and site != c.key and not (c.key == "yt" and site == "yt"):
            t = self.ctxs[site]
            if self.is_taken(t):
                set_status(c.status, f"This is a {self.chip_names[site]} link, but {self.chip_names[site]} is busy - "
                                     "paste it again when it is done", "warn")
                return True
            t.url.setText(url)
            c.url.setText("")
            self.show_page(site)
            set_status(t.status, f"This is a {self.chip_names[site]} link - switched over. Check the options and press Download.", "warn")
            return True
        return False

    def invoke_check(self, c):
        if self.busy:
            if c.url.text().strip():
                self.enqueue(c, lambda: self.invoke_check(c), "check")
            return
        self.begin_job(c)
        url = c.url.text().strip()
        if not url:
            set_status(c.status, "Paste a link first", "warn")
            c.url.setFocus()
            return
        if self.move_to_right_tab(c, url):
            return
        music = self.is_music_job(c)
        d = str(self.mf.data / "Incoming" / "check") if music else self.safe_dir(c.dir.text())
        self.cancelled = False
        self._owned = None
        self.file_log = None
        self.run = Obj(ctx=c, name="", url=url, dir=d, total=0, fails={}, item="", sub=c.folder.isChecked(),
                       archive=music, upgrade=url == getattr(self, "upgrade_url", None))
        c.log.clear()
        set_progress(c.bar, 0)
        self.set_busy(True)
        self.show_song_view(c, True)
        if self.run.upgrade and c.songs:
            self.start_slsk_check(c, [])
            return
        if c.key == "sc":
            self.invoke_sc_check(c)
            return

        def then(ok):
            if not ok:
                self.set_busy(False)
                self.show_song_view(c, False)
                return
            stages = val(c.source, MATCH_SOURCES)
            if stages and stages[0] == "slsk":
                self.start_slsk_check(c, list(stages[1:]))
            else:
                self.start_check_queue(c, stages)
        if c.songs and c.songs_url == url and url.startswith(("album:", "search:")):
            then(True)
            return
        self.import_songs(c, then)

    def start_check_queue(self, c, stages, songs=None, slsk_done=False):
        """songs: only these (after a Soulseek Check: the ones Soulseek doesn't have)."""
        m = Obj(ctx=c, number=c.number.isChecked(), pad=self.get_pad(c.songs))
        q = deque()
        for tr in (c.songs if songs is None else songs):
            if tr.mode != "sc":   # SoundCloud names are only known after their scan
                tr.file = self.match_file(m, tr)
                if c.skip.isChecked() and self.match_exists(m, tr):
                    tr.status = "exists"
                    self.update_song_row(tr)
                    continue
            tr.stage = 0
            tr.stages = self.stages_for(tr, stages)
            q.append(tr)
        self.chk = Obj(ctx=c, queue=q, running=0, total=len(q), done=0, stages=stages, m=m, finished=False,
                       slsk_pass=slsk_done)
        c.log.add(f"> Checking {len(q)} song(s) - nothing is downloaded yet...", "Accent")
        set_status(c.status, f"Checking... 0 of {len(q)}")
        self.start_check_workers()

    def start_check_workers(self):
        k = self.chk
        while not self.cancelled and k.running < 4 and k.queue:
            tr = k.queue.popleft()
            if tr.mode == "sc":
                self.start_sc_check_song(tr)
            else:
                self.start_check_song(tr)
        if k.running == 0 and not k.finished:
            k.finished = True
            c = k.ctx
            if c.key == "sc" and self.sc_mode(c).startswith("slsk") and not k.slsk_pass and not self.cancelled \
                    and any(self.sc_slsk_wanted(c, tr) for tr in c.songs or []):
                k.slsk_pass = True
                self.start_slsk_check(c, ["ytm", "yt"])
                return
            self.complete_check()

    def _check_progress(self, k):
        set_progress(k.ctx.bar, k.done / max(1, k.total) * 100)
        if not self.cancelled:
            set_status(k.ctx.status, f"Checking... {k.done} of {k.total}")

    def invoke_sc_check(self, c):
        """SoundCloud Check, step 1: quick list of the tracks in the link (set, likes, artist page...)."""
        a = ["--color", "never", "--no-warnings", "--flat-playlist", "--print",
             "%(playlist_index|)s\t%(id)s\t%(webpage_url,url)s\t%(title|)s\t%(duration|0)s\t%(playlist_title|)s"] + self.cookie_args(c)
        items = re.sub(r"\s", "", c.items.text())
        if items:
            if not re.match(r"^[\d:,\-]+$", items):
                self.set_busy(False)
                set_status(c.status, "Enter which items to check, e.g. 1-10,15,20-", "warn")
                return
            a += ["-I", items]
        a += ["--", c.url.text().strip()]
        rows = []
        c.log.add("> Reading the track list...", "Accent")
        set_status(c.status, "Reading the track list...")

        def on_line(line, src, _):
            p = line.split("\t")
            if src == "out" and len(p) >= 6:
                rows.append(p)
            elif "ERROR" in line:
                c.log.add(line, "Danger")

        def on_exit(code, _):
            if self.cancelled or not rows:
                self.set_busy(False)
                if self.cancelled:
                    set_status(c.status, "Check cancelled", "warn")
                else:
                    set_status(c.status, "Could not read the track list - see log", "error")
                    self.show_song_view(c, False)
                return
            songs = []
            for i, p in enumerate(rows, 1):
                num = int(p[0]) if p[0].isdigit() else i
                if p[3] and p[3] != "NA":
                    title = p[3]
                else:
                    parts = [x for x in re.split(r"[/?]", p[2]) if x]
                    title = (parts[-1] if parts else "").replace("-", " ")
                songs.append(Obj(num=num, id=p[1], sc_url=p[2], title=title, artist="", album="", dur=to_float(p[4]),
                                 folder=p[5] if p[5] != "NA" else "", site="sc", mode="sc", status="pending",
                                 url="", url_source="", match_title="", match_dur=0, src_q=""))
            c.songs, c.songs_url = songs, c.url.text().strip()
            c.songs_name = songs[0].folder or songs[0].title
            self.run.name = c.songs_name
            self.show_songs(c)
            self.start_check_queue(c, ["ytm", "yt"])
        self.start_tool(self.ytdlp, a, on_line, on_exit)

    def start_sc_check_song(self, tr):
        """SoundCloud Check, step 2 (per track): quality, original download, DRM lock."""
        k = self.chk
        k.running += 1
        tr.status, tr.meta, tr.free_dl, tr.drm = "checking", None, False, False
        self.update_song_row(tr)
        fmt = "%(id)s\t%(title|)s\t%(uploader|)s\t%(duration|0)s\t%(webpage_url|)s\t%(acodec|)s\t%(abr|0)s\t%(format_id|)s\t%(ext|)s\t%(thumbnail|)s"
        a = (["--color", "never", "--ignore-no-formats-error", "--no-playlist", "-f", self.audio_sel(k.ctx), "--print", fmt]
             + self.cookie_args(k.ctx) + ["--", tr.sc_url])

        def on_line(line, src, tr):
            if "only available for registered users" in line:
                tr.free_dl = True
            if "DRM protected" in line:
                tr.drm = True
            p = line.split("\t")
            if src == "out" and len(p) >= 10:
                tr.meta = p

        def on_exit(code, tr):
            k = self.chk
            k.running -= 1
            p = tr.meta
            if p:
                if p[1]:
                    tr.title = p[1]
                tr.uploader = p[2]
                tr.dur = to_float(p[3])
                if p[4]:
                    tr.sc_url = p[4]
                if p[9] and p[9] != "NA":
                    tr.cover = p[9]
            has_format = bool(p and p[7] and p[7] != "NA")
            if self.cancelled:
                tr.status = "pending"
            elif not p:
                tr.status = "unavailable"
                k.done += 1
            elif tr.drm or not has_format:
                # Locked: search it on YouTube Music by "Artist - Title" (like Spotify songs)
                tr.locked = True
                mm = re.match(r"^(.+?)\s+[-–]\s+(.+)$", tr.title or "")
                if mm:
                    tr.artist, tr.title = mm.group(1), mm.group(2)
                else:
                    tr.artist = tr.uploader
                tr.url = ""
                mode = self.sc_mode(k.ctx)
                if mode.startswith("slsk"):            # looked up on Soulseek first, when the SoundCloud scan is done
                    tr.mode, tr.stage, tr.status = "search", 0, "pending"
                    tr.stages = list(k.stages)
                    k.done += 1
                elif mode != "none":
                    tr.mode, tr.stage, tr.status = "search", 0, "pending"
                    tr.stages = list(k.stages)
                    k.queue.append(tr)
                else:
                    tr.status = "locked"
                    k.done += 1
            else:
                tr.url, tr.url_source = tr.sc_url, "sc"
                if not tr.artist:     # for Soulseek and 'already in your library': 'Artist - Title' or the uploader
                    mm = re.match(r"^(.+?)\s+[-–]\s+(.+)$", tr.title or "")
                    tr.artist, tr.title = (mm.group(1), mm.group(2)) if mm else (tr.uploader or "", tr.title)
                tr.src_q = fmt_quality(p[5], p[6])
                if p[7] == "download":
                    tr.status = "original"
                    if not tr.src_q or "kbps" not in tr.src_q:
                        tr.src_q = f"Original {p[8].upper()}"
                else:
                    tr.status = "freedl" if tr.free_dl else "available"
                k.done += 1
            if tr.status in ("available", "original", "freedl"):
                tr.file = self.match_file(k.m, tr)
                if k.ctx.skip.isChecked() and self.match_exists(k.m, tr):
                    tr.status = "exists"
                elif k.ctx.skip.isChecked() and self.match_owned(tr):
                    tr.status = "owned"
            self.update_song_row(tr)
            self._check_progress(k)
            self.start_check_workers()
        self.start_tool(self.ytdlp, a, on_line, on_exit, tr)

    def start_check_song(self, tr):
        k = self.chk
        k.running += 1
        source = tr.stages[tr.stage]
        tr.status, tr.cand, tr.block = "checking", None, None
        self.update_song_row(tr)
        query = tr.isrc if source == "isrc" else search_query(tr)
        a = (["--no-warnings", "--color", "never", "-f", self.audio_sel(k.ctx), "--max-downloads", "1", "--print", PRINT_FMT]
             + dur_filter_args(tr, source) + self.cookie_args(k.ctx) + search_args(query, source))

        def on_line(line, src, tr):
            p = line.split("\t")
            if src == "out" and len(p) >= 5 and not tr.cand:
                tr.cand = Obj(id=p[0], title=p[1], channel=p[2], dur=to_float(p[3]), url=p[4],
                              q=fmt_quality(p[5], p[6]) if len(p) >= 7 else "")
            elif src != "out" and line.startswith("ERROR") and yt_block(line):
                tr.block = yt_block(line)

        def on_exit(code, tr):
            k = self.chk
            k.running -= 1
            source = tr.stages[tr.stage]
            if source == "isrc":
                source = "ytm"
            if not tr.cand and tr.block and not self.cancelled:
                # YouTube refused to open the videos (not 'no result'): the plain search list still works
                self.start_check_flat(tr)
                return
            if tr.cand:
                tr.url, tr.url_source = tr.cand.url, source
                tr.match_title = f"{tr.cand.title}  ({tr.cand.channel})" if tr.cand.channel else tr.cand.title
                tr.match_dur, tr.src_q = tr.cand.dur, tr.cand.q
                tr.status = "found" if source == "ytm" else "found-yt"
                k.done += 1
            elif self.cancelled:
                tr.status = "pending"
            elif tr.stage + 1 < len(tr.stages):
                tr.stage += 1
                tr.status = "pending"
                k.queue.append(tr)
            else:
                tr.status = "missing"
                k.done += 1
            self.update_song_row(tr)
            self._check_progress(k)
            self.start_check_workers()
        self.start_tool(self.ytdlp, a, on_line, on_exit, tr)

    def start_check_flat(self, tr):
        """Find the song from YouTube's search list alone (no video is opened, so no audio quality), for when
        YouTube refuses the full look-up - the same list the Search... window shows."""
        k = self.chk
        k.running += 1
        k.blocked = (k.blocked or 0) + 1
        want = to_float(tr.dur)
        hits = []
        a = (["--no-warnings", "--color", "never", "--flat-playlist", "--print", PRINT_FMT] + self.cookie_args(k.ctx)
             + search_args(search_query(tr), "yt", 10))

        def on_line(line, src, tr):
            p = line.split("\t")
            if src == "out" and len(p) >= 5:
                hits.append(Obj(id=p[0], title=p[1], channel=p[2], dur=to_float(p[3]), url=p[4]))

        def on_exit(code, tr):
            k.running -= 1
            ok = [h for h in hits if not want or (h.dur and abs(h.dur - want) <= 15)]
            if ok and not self.cancelled:
                h = min(ok, key=lambda h: abs(h.dur - want) if want else 0)
                tr.url, tr.url_source = h.url, "yt"
                tr.match_title = f"{h.title}  ({h.channel})" if h.channel else h.title
                tr.match_dur, tr.src_q = h.dur, "quality unknown"
                tr.status = "found-yt"
                k.ctx.log.add(f"    {song_name(tr)}: {tr.block} - found it in the search list instead "
                              f"({fmt_diff(want, h.dur) or 'length unknown'})", "Warn")
            else:
                tr.status = "pending" if self.cancelled else "missing"
                if not self.cancelled:
                    k.ctx.log.add(f"    {song_name(tr)}: {tr.block}", "Warn")
            k.done += 1
            self.update_song_row(tr)
            self._check_progress(k)
            self.start_check_workers()
        self.start_tool(self.ytdlp, a, on_line, on_exit, tr)

    def complete_check(self):
        k = self.chk
        c = k.ctx
        self.set_busy(False)
        n = {}
        for tr in c.songs:
            n[tr.status] = n.get(tr.status, 0) + 1
        if self.cancelled:
            c.auto_download = False
            set_status(c.status, "Check cancelled", "warn")
            set_progress(c.bar, 0)
            return
        if c.key == "sc":
            ok = n.get("available", 0) + n.get("original", 0) + n.get("freedl", 0) + \
                sum(1 for s in c.songs if s.status == "found-slsk" and not s.locked)
            locked = [s for s in c.songs if s.locked]
            locked_found = sum(1 for s in locked if s.status in ("found", "found-yt"))
            open_n = n.get("missing", 0) + n.get("locked", 0) + n.get("unavailable", 0)
            text = f"Check: {ok} on SoundCloud"
            if n.get("original"):
                text += f" ({n['original']} as original file)"
            if n.get("freedl"):
                text += f", {n['freedl']} free download(s) - log in for the original"
            if locked:
                on_slsk = sum(1 for s in locked if s.status == "found-slsk")
                text += f", {len(locked)} locked ({locked_found} found on YouTube" + \
                    (f", {on_slsk} on Soulseek)" if on_slsk else ")")
            sc_slsk = sum(1 for s in c.songs if s.status == "found-slsk" and not s.locked)
            if sc_slsk:
                text += f", {sc_slsk} also on Soulseek (downloaded from there)"
            if n.get("unavailable"):
                text += f", {n['unavailable']} not available"
            if n.get("exists"):
                text += f", {n['exists']} already in folder"
            fix = " - fix the red ones with Search... / Paste link..., then press Download"
        else:
            stages = val(c.source, MATCH_SOURCES) or []
            slsk_only = stages == ["slsk"]
            open_n = n.get("missing", 0) + (n.get("not-slsk", 0) if slsk_only else 0)
            parts = []
            if "slsk" in stages:
                parts.append(f"{n.get('found-slsk', 0)} on Soulseek")
            if not slsk_only:
                if n.get("found") or "slsk" not in stages:
                    parts.append(f"{n.get('found', 0)} on YouTube Music")
                if n.get("found-yt"):
                    parts.append(f"{n['found-yt']} only on YouTube (check them)")
            if slsk_only and n.get("not-slsk"):
                parts.append(f"{n['not-slsk']} not on Soulseek")
            if n.get("missing"):
                parts.append(f"{n['missing']} not found")
            have = n.get("exists", 0) + n.get("owned", 0)
            if have:
                parts.append(f"{have} you already have")
            text = "Check: " + " · ".join(parts)
            fix = (" - for those, try 'Soulseek, then YouTube Music'" if slsk_only and n.get("not-slsk")
                   else " - fix them with Search... / Paste link..., then press Download")
        if k.blocked:
            text += f" · YouTube blocked {k.blocked} look-up(s)"
            c.log.add("    YouTube refused to open some videos (bot check). Those songs were matched from the search "
                      "list only, so their quality is unknown and the download may be refused too. This usually means "
                      "a VPN: turn it off for downloads, or choose your browser under 'Browser login'. "
                      "More in Guide > VPN.", "Warn")
        if c.unread:
            text = f"{c.unread} song(s) COULD NOT BE READ - press Check again in a minute. " + text
        if open_n or c.unread:
            set_status(c.status, text + fix, "warn")
            set_progress(c.bar, 100, "warn")
        else:
            set_status(c.status, text + " - press Download", "success")
            set_progress(c.bar, 100, "success")
        c.log.add(f"--- {c.status.text()} ---", status_color(c.status))
        if c.auto_download:
            c.auto_download = False
            QTimer.singleShot(300, lambda: self.invoke_download(c))

    # ------------------------------------------------------------ song actions
    def first_selected(self, c):
        sel = self.selected_songs(c)
        if sel:
            return sel[0]
        set_status(c.status, "Select a song in the list first", "warn")
        return None

    def set_song_link(self, tr, url, title, dur):
        tr.url, tr.url_source, tr.match_title, tr.match_dur, tr.src_q = url, "manual", title, dur, ""
        tr.status = "manual"
        self.update_song_row(tr)

    def song_tick(self, c, rows, on):
        """Tick = download this song, untick = leave it out. rows=None means every song."""
        songs = c.songs or []
        targets = songs if rows is None else [songs[r] for r in rows if r < len(songs)]
        for tr in targets:
            if on and tr.status == "skip":
                tr.status = tr.prev_status or "pending"
            elif not on and tr.status != "skip":
                tr.prev_status, tr.status = tr.status, "skip"
            self.update_song_row(tr)
        n = sum(1 for t in songs if t.status != "skip")
        set_status(c.status, f"{n} of {len(songs)} songs ticked for download", "muted")

    def song_skip(self, c):
        for tr in self.selected_songs(c):
            if tr.status == "skip":
                tr.status = tr.prev_status or "pending"
            else:
                tr.prev_status, tr.status = tr.status, "skip"
            self.update_song_row(tr)

    def song_open(self, c):
        tr = self.first_selected(c)
        if not tr:
            return
        from .services import youtube_search_url
        QDesktopServices.openUrl(QUrl(tr.url or youtube_search_url(f"{tr.artist} {tr.title}")))

    def song_paste(self, c):
        if self.is_taken(c):
            return
        tr = self.first_selected(c)
        if not tr:
            return
        clip = QApplication.clipboard().text().strip()
        if not re.match(r"^https?://\S+$", clip):
            clip = ""
        url = ask_link(self, "Paste link", f"Link for:  {tr.artist} - {tr.title}   ({fmt_dur(tr.dur)})\n"
                       "YouTube, SoundCloud, Bandcamp, Mixcloud, archive.org ... any site yt-dlp supports.", clip)
        if not url:
            return
        if not re.match(r"^https?://\S+$", url):
            set_status(c.status, "That does not look like a link", "warn")
            return
        self.set_song_link(tr, url, "(reading link...)", 0)
        self.show_song_view(c, True)

        def on_line(line, src, tr):   # look up title + length so you can see if it fits
            p = line.split("\t")
            if src == "out" and len(p) >= 5:
                tr.match_title = f"{p[1]}  ({p[2]})" if p[2] else p[1]
                tr.match_dur = to_float(p[3])
                if len(p) >= 7:
                    tr.src_q = fmt_quality(p[5], p[6])
                self.update_song_row(tr)

        def on_exit(code, tr):
            if tr.match_title == "(reading link...)":
                tr.match_title = "(could not read this link - check it)"
                self.update_song_row(tr)
        self.start_tool(self.ytdlp, ["--no-warnings", "--color", "never", "-f", self.audio_sel(c), "--no-playlist", "-I", "1",
                                     "--print", PRINT_FMT, "--", url], on_line, on_exit, tr)

    def song_search(self, c):
        if self.is_taken(c):
            return
        tr = self.first_selected(c)
        if not tr:
            return
        d = SearchDialog(self, c, tr)
        d.exec()
        res = d.result_value
        if res == "paste":
            self.song_paste(c)
        elif res:
            title = f"{res['title']}  ({res['channel']})" if res["channel"] else res["title"]
            self.set_song_link(tr, res["url"], title, res["dur"])
            tr.src_q = res["q"]
            self.update_song_row(tr)

    # ------------------------------------------------------------ tool updates
    def refresh_tool_label(self):
        def done(v, e):
            self.tool_label.setText(f"yt-dlp {v}" if v else "")
            if v:
                self.update_ticker(v)
        in_thread(lambda _: tools.version("yt-dlp"), done)

    def update_ytdlp_then(self, cb):
        """Update yt-dlp if a newer one exists; cb(updated, version_or_message) on the UI thread."""
        def work(_):
            cur, new, newer = tools.ytdlp_update_available()
            if not newer:
                return False, f"yt-dlp {cur} is already the newest version"
            return True, tools.install_ytdlp(None, new)

        def done(res, err):
            self.refresh_tool_label()
            if err:
                cb(False, f"update failed: {err}")
            else:
                cb(*res)
        in_thread(work, done)

    def auto_update_ytdlp(self, force_check=False):
        """Quiet background update on start-up (at most every few hours)."""
        if self.tools_locked():
            self.update_pending = True
            return
        self.update_pending = False
        last = tools.load_state().get("last_check", 0)
        if not force_check and time.time() - last < AUTO_CHECK_EVERY:
            return
        self.tool_label.setText("Checking for yt-dlp updates...")

        def work(_):
            cur, new, newer = tools.ytdlp_update_available()
            return cur, new, newer

        def checked(res, err):
            if err or not res:
                self.refresh_tool_label()
                return
            cur, new, newer = res
            if not newer:
                self.tool_label.setText(f"yt-dlp {cur}")
                return
            if self.tools_locked():   # something started meanwhile - try again when it's done
                self.update_pending = True
                self.tool_label.setText(f"yt-dlp {cur}  (update ready)")
                tools.save_state(last_check=0)
                return
            self.tool_label.setText(f"Updating yt-dlp to {new}...")
            in_thread(lambda _: tools.install_ytdlp(None, new),
                      lambda v, e: self.tool_label.setText(f"yt-dlp {v}  (just updated)" if v else f"yt-dlp {cur}"))
        in_thread(work, checked)

    def check_app_update(self):
        if not APP_REPO:
            return

        def work(_):
            return net.get_json(f"https://api.github.com/repos/{APP_REPO}/releases/latest")

        def done(rel, err):
            if err or not rel:
                return
            tag = rel.get("tag_name", "")
            if tools.parse_ver(tag) > tools.parse_ver(__version__):
                self.app_update.setText(f"New version {tag.lstrip('v')} available")
                self.app_update.setProperty("url", rel.get("html_url") or f"https://github.com/{APP_REPO}/releases/latest")
                self.app_update.setToolTip("Opens the download page")
                self.app_update.show()
        in_thread(work, done)

    # ------------------------------------------------------------ settings (remembered between runs)
    def _persist(self):
        p = {}
        for k, c in self.ctxs.items():
            for f, attr in (("VQ", "vq"), ("Cont", "cont"), ("Codec", "codec"), ("AFmt", "afmt"), ("AQ", "aq"),
                            ("Cookies", "cookies"), ("Source", "source"), ("Folder", "folder"), ("Number", "number"),
                            ("Skip", "skip"), ("Thumb", "thumb"), ("Meta", "meta"), ("Chap", "chap"), ("Subs", "subs"),
                            ("Sponsor", "sponsor"), ("ScSrc", "sc_src"), ("Dir", "dir"), ("SlskQ", "slsk_q")):
                w = getattr(c, attr)
                if w is not None:
                    p[f"{k}.{f}"] = w
        cv = self.cv
        p.update({"cv.Fmt": cv.fmt, "cv.Q": cv.q, "cv.Res": cv.res, "cv.Br": cv.br, "cv.Copy": cv.copy,
                  "cv.Same": cv.same, "cv.Dir": cv.dir})
        return p

    def save_settings(self):
        from PySide6.QtWidgets import QCheckBox, QComboBox
        o = {"yt.Mode": self.yt.mode, "Page": self.current_page,
             "Geometry": bytes(self.saveGeometry().toBase64()).decode(), **self.prefs}
        for k, w in self._persist().items():
            o[k] = w.currentIndex() if isinstance(w, QComboBox) else (w.isChecked() if isinstance(w, QCheckBox) else w.text())
        try:
            CONFIG_DIR.mkdir(parents=True, exist_ok=True)
            SETTINGS_FILE.write_text(json.dumps(o, indent=2), "utf-8")
        except OSError:
            pass

    def load_settings(self):
        from PySide6.QtCore import QByteArray
        from PySide6.QtWidgets import QCheckBox, QComboBox
        path = SETTINGS_FILE
        if not path.exists():
            old = CONFIG_DIR / "settings2.json"     # settings of the old PowerShell version (Windows)
            if old.exists():
                path = old
        try:
            s = json.loads(path.read_text("utf-8-sig"))
        except (OSError, ValueError):
            return
        for k, w in self._persist().items():
            v = s.get(k)
            if v is None:
                continue
            try:
                if isinstance(w, QComboBox):
                    if 0 <= int(v) < w.count():
                        w.setCurrentIndex(int(v))
                elif isinstance(w, QCheckBox):
                    w.setChecked(bool(v))
                elif v:
                    w.setText(str(v))
            except (TypeError, ValueError):
                pass
        if "sc.ScSrc" not in s and s.get("sc.Fallback") is False:      # before 3.3: the 'locked tracks' tick
            self.sc.sc_src.setCurrentIndex(list(SC_SOURCES.values()).index("none"))
        for k in self.prefs:
            if k in s and isinstance(s[k], type(self.prefs[k])):
                self.prefs[k] = s[k]
        if self.prefs.get("MusicFile"):          # before 3.3 one own track for both looks: keep it for this look
            self.prefs["MusicFiles"] = {**self.prefs["MusicFiles"],
                                        self.prefs.get("Theme") or "space": self.prefs["MusicFile"]}
            self.prefs["MusicFile"] = ""
        if not s.get("Welcomed") and not self.prefs["LibraryFolders"]:
            # before 3.3 the Library showed the download folders when you hadn't picked any: keep showing them
            self.prefs["LibraryFolders"] = sorted({c.dir.text().strip() for c in self.ctxs.values()
                                                   if c.dir.text().strip() and Path(c.dir.text().strip()).is_dir()})
        if s.get("yt.Mode") in ("video", "audio"):
            self.yt.mode = s["yt.Mode"]
        if s.get("Page") in self.pages:
            self.start_page = s["Page"]
        if s.get("Geometry"):
            self.restoreGeometry(QByteArray.fromBase64(s["Geometry"].encode()))

    # ------------------------------------------------------------ start / close
    def startup(self):
        page = self.start_page
        clip = QApplication.clipboard().text().strip()
        if re.match(r"^https?://\S+$", clip):    # auto-fill a copied link into the matching tab
            site = site_of(clip)
            if site:
                self.ctxs[site].url.setText(clip)
                page = site
        self.show_page(page)
        self.refresh_tool_label()
        self.refresh_music_button()
        self.update_ticker()
        if not self.music.active:
            self.start_music()
        import os
        if self.prefs["Intro"]:
            self.play_intro(lambda: (self.ctxs[page].url.setFocus() if page in self.ctxs else None,
                                     None if os.environ.get("UDD_SELFTEST") else QTimer.singleShot(200, self.maybe_welcome)))
        elif not os.environ.get("UDD_SELFTEST"):
            QTimer.singleShot(500, self.maybe_welcome)
        if os.environ.get("UDD_SELFTEST"):
            QTimer.singleShot(4000, lambda: self.self_test(os.environ["UDD_SELFTEST"]))
            return
        QTimer.singleShot(1200, self.auto_update_ytdlp)
        QTimer.singleShot(2500, self.check_app_update)

    def maybe_welcome(self):
        """First start (or the first start of 3.3): the look, the music folder, the Guide."""
        if self.prefs.get("Welcomed"):
            return
        from .welcome import Welcome
        others = len(self.libpage.other_tracks())
        d = Welcome(self, others)
        d.exec()
        self.prefs["Welcomed"] = __version__
        if str(d.root) != str(self.mf.root):
            self.prefs["MusicRoot"] = str(d.root)
            self.set_music_root(str(d.root))
        try:
            self.mf.ensure()
        except OSError:
            pass
        self.save_settings()
        if d.look != theme_name():
            self.set_theme(d.look)           # restarts the app in that look
            return
        if d.open_guide:
            self.show_guide()
        if d.copy_in:
            QTimer.singleShot(300, self.libpage.bring_in_dialog)

    def self_test(self, path):
        """UDD_SELFTEST=<file>: write what the music engine is doing to <file>, then quit (used to check builds)."""
        import json as _json
        from .music import IMPORT_ERROR
        info = {"music_available": self.music.available, "import_error": IMPORT_ERROR,
                "track": self.music_track(), "playing": bool(self.music.dev), "level": round(self.music.level, 2),
                "music_error": self.music.error, "speaker_visible": self.speaker.isVisible(),
                "speaker_on": self.speaker.on, "button": self.btn_music.text(),
                "image_formats": sorted(bytes(f).decode() for f in __import__("PySide6.QtGui", fromlist=["x"]).QImageReader.supportedImageFormats())}
        # browse the library hard: select tracks one after another (covers load), with background work and
        # garbage collection going on - the situation that used to crash
        import gc
        from .runner import in_thread
        lp = self.libpage
        rows = min(len(lp.model.rows), 150)
        got = []
        for r in range(rows):
            lp.table.selectRow(r)
            in_thread(lambda rep: sum(range(2000)), lambda res, err: got.append(res))
            QApplication.processEvents()
            if r % 5 == 0:
                gc.collect()
        t0 = time.time()
        while len(got) < rows and time.time() - t0 < 10:
            QApplication.processEvents()
        info["library_clicks"], info["library_callbacks"] = rows, len(got)
        Path(path).write_text(_json.dumps(info, indent=2), "utf-8")
        self.close()

    def update_ticker(self, ytdlp_version=""):
        v = ytdlp_version or getattr(self, "_ytv", "")
        self._ytv = v
        parts = [f"{APP_TITLE} v{__version__}",
                 f"yt-dlp {v}" if v else "yt-dlp ready",
                 "paste ANY link up top: YouTube - SoundCloud - Spotify - TIDAL - 1000+ sites",
                 "drop playlist files from exportify / tunemymusic / soundiiz",
                 "untick songs you don't want before you hit Download",
                 "TIDAL: whole playlists" if tidal_api.available() else "TIDAL: public mode",
                 "Spotify over 100 songs? select all in the Spotify app, copy, paste here"]
        self.ticker.set_text(("   \u2726   " if theme_name() == "space" else "   ///   ").join(parts))

    def closeEvent(self, e):
        self.player.stop()
        self.music.stop()
        self.stop_tool()
        self.save_settings()
        Path(self.src_file).unlink(missing_ok=True)
        super().closeEvent(e)
