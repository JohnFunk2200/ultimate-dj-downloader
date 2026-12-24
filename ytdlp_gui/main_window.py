"""Main window: sidebar + the YouTube / SoundCloud / Spotify / Tidal / Convert pages, and all the logic."""

import json
import os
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
from .pages import short_path
from .widgets import (ElidedLabel, LogView, Logo, Marquee, Scanlines, SpeakerButton, Table, button, card,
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
SC_SOURCES = {"SoundCloud \u2192 locked tracks: Soulseek \u2192 YouTube Music \u2192 YouTube": "slsk-locked",
              "Soulseek \u2192 SoundCloud \u2192 YouTube Music  (best quality)": "slsk-first",
              "SoundCloud \u2192 locked tracks: YouTube Music \u2192 YouTube": "ytm-locked",
              "SoundCloud only  (leave locked tracks out)": "none"}
SONG_COLS = [("#", 58), ("Song", 230), ("Time", 50), ("", 108), ("Quality", 96), ("Found", 160)]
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
    if link.startswith("playlist: "):
        return "Playlist" if short else "Playlist \u00b7 " + link[10:]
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
    """One pasted link on Find: what it is (header), one line saying what will happen (Change... for the
    options), the songs as they are checked (Ready / Needs a look / Not found / You have) and the log.
    Option widgets are added by the builders below; they live in the Change... window."""

    def __init__(self, win, key, title, subtitle, placeholder, with_songs=False):
        super().__init__()
        self.win, self.key = win, key
        # option widgets (None when a page doesn't have them)
        for n in ("check", "quality", "view_songs", "view_log", "btn_search", "btn_paste", "btn_skip", "list",
                  "mode_video", "mode_audio", "pl", "items", "vq", "cont", "codec", "afmt", "aq", "cookies", "folder",
                  "number", "skip", "thumb", "meta", "chap", "subs", "sponsor", "fallback", "source", "slsk_q", "sc_src", "album_job",
                  "slsk_row", "cut_from", "cut_to", "btn_listen", "cut_row", "info", "sel_lb", "actions_row", "fill_pid",
                  "why_lb"):
            setattr(self, n, None)
        self.mode, self.songs, self.songs_url, self.songs_name, self.unread = "video", None, "", "", 0
        self.check_items = []      # (widget, wide) in the ticks grid
        self.auto_download = False  # Update: Check, then Download by itself
        self.dest = ""             # "library" / "folder" / "zip" ("" = what the app's mode says)
        self.checked_at = 0.0
        self.view = "all"
        self.cover_for = None
        self.have_in = check("Put songs I already have in it too", True)
        self.have_in.setToolTip("Songs you already have are copied in from your music (not downloaded again), so "
                                "the folder or zip holds the whole playlist.")
        self.with_songs = with_songs
        self.title_text, self.subtitle_text = title, subtitle
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 6, 0, 0)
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

        # ---- header: cover, what it is, its name, how many songs
        from .pages import Cover
        self.cover = Cover(104)
        self.cap = label("", "caption")
        self.head = label("", None)
        self.head.setStyleSheet("font-size: 26px; font-weight: 600;")
        self.head.setWordWrap(True)
        self.meta_lb = label("", "small")
        self.b_again = button("Check again", "link", h=None)
        from .theme import qc as _qc
        self.b_again.setStyleSheet(f"color: {_qc('Accent').name()}; padding: 0 4px;")
        self.b_again.hide()
        hv = QVBoxLayout()
        hv.setSpacing(4)
        hv.addStretch(1)
        hv.addWidget(self.cap)
        hv.addWidget(self.head)
        hv.addLayout(hbox(self.meta_lb, self.b_again, "stretch", spacing=6))
        v.addLayout(hbox(self.cover, 16, hv, spacing=0))
        v.addSpacing(12)

        # ---- the plan: one line saying what happens, Change..., Download
        pc, pl = card(margins=(16, 12, 12, 12), spacing=10)
        self.plan = label("", None, wrap=True)
        self.plan.setMinimumWidth(200)
        self.b_change = button("Change...", w=104, h=36)
        self.b_change.setToolTip("Where the songs go (Library, a folder or a zip), where to find them, format and "
                                 "the rest of the options for this kind of link")
        self.mode_slot = QHBoxLayout()
        self.mode_slot.setSpacing(4)
        self.go = button("Download", "primary", None, 40)
        self.go.setMinimumWidth(150)
        row = [self.mode_slot, "stretch", self.b_change]
        if not with_songs:
            self.quality = button("Check quality", "ghost", h=36)
            row.append(self.quality)
        self.cancel = button("Cancel", w=90, h=40)
        self.cancel.setEnabled(False)
        row += [self.go, self.cancel]
        pl.addWidget(self.plan)
        pl.addLayout(hbox(*row, spacing=8))
        v.addWidget(pc)
        v.addSpacing(8)
        self.status = ElidedLabel("Ready", "status")
        self.bar = progress()
        self.bar.setFixedHeight(6)
        v.addWidget(self.status)
        v.addSpacing(4)
        v.addWidget(self.bar)
        v.addSpacing(10)
        self.extra = QVBoxLayout()           # YouTube: only a part
        v.addLayout(self.extra)

        # ---- songs: filter tabs and what to do with the selected song
        self.tabs = {}
        if with_songs:
            self.check = self.b_again
            tabs = []
            for k, text in (("all", "All"), ("ready", "Ready"), ("look", "Needs a look"), ("missing", "Not found"),
                            ("have", "You have")):
                b = button(text, "chip", h=30)
                b.setCheckable(True)
                b.clicked.connect(lambda _=False, k=k: self.set_view(k))
                self.tabs[k] = b
                tabs.append(b)
            self.tabs["all"].setChecked(True)
            self.btn_listen = button("\u25b6 Listen", w=86, h=30)
            self.btn_listen.setToolTip("Open the song that was found, to hear it's the right one")
            self.btn_search, self.btn_paste, self.btn_skip = (button("Other matches...", w=140, h=30),
                                                              button("Paste link...", w=106, h=30),
                                                              button("Skip", w=64, h=30))
            self.btn_search.setToolTip("Look at other matches on YouTube Music / YouTube and pick one")
            self.btn_skip.setToolTip("Leave the selected songs out (or take them back in)")
            self.view_log = button("Log", "ghost", w=56, h=30)
            self.view_log.setCheckable(True)
            self.view_songs = self.view_log
            self.tick_all, self.tick_none = button("Tick all", "ghost", h=30), button("Untick all", "ghost", h=30)
            self.tick_all.hide()
            self.tick_none.hide()
            v.addLayout(hbox(*tabs, "stretch", self.view_log, spacing=6))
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
            self.list.selectionModel().selectionChanged.connect(lambda *_: self.update_actions())
            for key_ in (Qt.Key_Delete, Qt.Key_Backspace):
                sc = QShortcut(QKeySequence(key_), self.list, activated=lambda: win.song_skip(self))
                sc.setContext(Qt.WidgetShortcut)
            self.stack.addWidget(self.list)
            self.counts_timer = QTimer(self)
            self.counts_timer.setSingleShot(True)
            self.counts_timer.setInterval(120)
            self.counts_timer.timeout.connect(lambda: win.refresh_counts(self))
        logl.addWidget(self.stack)
        if with_songs:
            self.sel_lb = label("Select a song:", "small")
            self.why_lb = label("", "small", wrap=True)
            self.why_lb.hide()
            self.actions_row = QWidget()
            al = QVBoxLayout(self.actions_row)
            al.setContentsMargins(0, 4, 0, 0)
            al.setSpacing(6)
            al.addWidget(self.why_lb)
            al.addLayout(hbox(self.sel_lb, self.btn_listen, self.btn_search, self.btn_paste, self.btn_skip, "stretch",
                              spacing=6))
            logl.addWidget(self.actions_row)
        v.addWidget(logc, 1)

        # ---- the Change... window: where the songs go + every option for this kind of link
        self.dlg = QDialog(win)
        self.dlg.setWindowTitle(f"{title}: download options")
        self.dlg.resize(720, 560)
        dv = QVBoxLayout(self.dlg)
        dv.setContentsMargins(20, 16, 20, 14)
        dv.setSpacing(12)
        self.dlg_cap = label(title.upper(), "caption")
        dv.addWidget(self.dlg_cap)
        dv.addWidget(label("Download options", "title"))
        self.where_box = QWidget()
        wl = QVBoxLayout(self.where_box)
        wl.setContentsMargins(0, 0, 0, 0)
        wl.setSpacing(6)
        wl.addWidget(label("Where the songs go", "semi"))
        self.dest_btns = {}
        drow = QHBoxLayout()
        drow.setSpacing(10)
        for k, text, sub in (("library", "Library", "Sorted by artist / album, one copy per song, a playlist with Update"),
                             ("folder", "A folder", "Plain files where you choose - nothing moved later"),
                             ("zip", "A zip", "One file to send, or put on a stick")):
            b = button(f"{text}\n{sub}", "chip", h=None)
            b.setCheckable(True)
            b.setMinimumHeight(58)
            b.setStyleSheet("text-align: left; padding: 8px 12px;")
            b.clicked.connect(lambda _=False, k=k: win.set_dest(self, k))
            self.dest_btns[k] = b
            drow.addWidget(b, 1)
        wl.addLayout(drow)
        dv.addWidget(self.where_box)
        self.dir = line_edit(downloads_dir())
        self.browse, self.open = button("Browse...", w=104, h=30), button("Open", w=90, h=30)
        lb2 = label("Save to", "semi")
        lb2.setFixedWidth(64)
        self.save_row = QWidget()
        self.save_row.setLayout(hbox(lb2, self.dir, self.browse, self.open))
        dv.addWidget(self.save_row)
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
        dv.addWidget(self.mf_row)
        dv.addWidget(self.have_in)
        self.opt_card = QFrame()
        self.opt_toggle = button("", "caption", h=None)
        self.opt_toggle.hide()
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
        from PySide6.QtWidgets import QScrollArea
        osc = QScrollArea()
        osc.setWidgetResizable(True)
        osc.setFrameShape(QFrame.NoFrame)
        osc.setWidget(self.opt_body)
        dv.addWidget(osc, 1)
        self.dlg_note = label(f"Saved for the next {title} links too.", "small")
        b_done = button("Done", "primary", 100, 36)
        b_done.clicked.connect(self.dlg.accept)
        dv.addLayout(hbox(self.dlg_note, "stretch", b_done))
        self.dlg.finished.connect(lambda *_: win.options_changed(self))

        # wiring
        self.paste.clicked.connect(self._paste)
        self.browse.clicked.connect(lambda: win.select_folder(self.dir))
        self.open.clicked.connect(lambda: win.open_folder(self.dir.text().strip()))
        self.cancel.clicked.connect(lambda: win.cancel_for(self))
        self.go.clicked.connect(lambda: win.invoke_download(self))
        self.url.returnPressed.connect(lambda: win.invoke_download(self))
        self.b_change.clicked.connect(lambda: win.open_options(self))
        if self.check:
            self.b_again.clicked.connect(lambda: win.invoke_check(self))
            self.view_log.clicked.connect(lambda on: win.show_song_view(self, not on))
            self.btn_listen.clicked.connect(lambda: win.song_open(self))
            self.btn_search.clicked.connect(lambda: win.song_search(self))
            self.btn_paste.clicked.connect(lambda: win.song_paste(self))
            self.btn_skip.clicked.connect(lambda: win.song_skip(self))
            self.tick_all.clicked.connect(lambda: win.song_tick(self, None, True))
            self.tick_none.clicked.connect(lambda: win.song_tick(self, None, False))
            self.url.textChanged.connect(lambda *_: win.reset_songs_if_stale(self))
            self.update_actions()
        if self.quality:
            self.quality.clicked.connect(lambda: win.invoke_quality_check(self))

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls() or e.mimeData().hasText():
            e.acceptProposedAction()

    def dropEvent(self, e):
        self.win.drop_on_page(self, e.mimeData())

    def set_options_open(self, open_):
        """(Options are in the Change... window now.)"""

    def set_view(self, k):
        self.view = k
        for kk, b in self.tabs.items():
            b.setChecked(kk == k)
        self.win.show_song_view(self, True)
        self.win.apply_view(self)

    def update_actions(self):
        if not self.list:
            return
        sel = self.list.selected_rows()
        busy = self.win.is_taken(self)
        one = len(sel) == 1 and not busy
        why = ""
        if len(sel) == 1 and self.songs and sel[0] < len(self.songs):
            tr = self.songs[sel[0]]
            self.sel_lb.setText(song_name(tr)[:48] + ":")
            why = self.win.suspicious(tr) if self.win.verdict(tr) == "look" else ""
        else:
            self.sel_lb.setText(f"{len(sel)} selected:" if sel else "Select a song:")
        self.why_lb.setText(why + ("  - listen, then tick it if it's the right one, or pick Other matches"
                                   if why and tr.hold else ""))
        self.why_lb.setStyleSheet("color: #FFD58A;" if not light() else "color: #A86A00;")
        self.why_lb.setVisible(bool(why))
        for b in (self.btn_listen, self.btn_search, self.btn_paste):
            b.setEnabled(one)
        self.btn_skip.setEnabled(bool(sel) and not busy)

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
        for text, fn in (("Listen (open the match)", self.win.song_open), ("Other matches...", self.win.song_search),
                         ("Paste link...", self.win.song_paste), ("Skip / take back in", self.win.song_skip)):
            m.addAction(text, lambda fn=fn: fn(self))
        m.exec(self.list.viewport().mapToGlobal(pos))

    def add_audio_fields(self, row):
        self.afmt, self.aq = combo(AUDIO_FORMATS), combo(AUDIO_QUALITIES)
        self.f_afmt, self.f_aq = field("Keep the files as", self.afmt), field("Audio quality", self.aq)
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
                g.addWidget(w, i // 3, i % 3)
                i += 1
        row = (i + 2) // 3
        for w, wide in self.check_items:
            if wide:
                g.addWidget(w, row, 0, 1, 3)
                row += 1


def build_youtube(win):
    c = SitePage(win, "yt", "YouTube", "Videos, music, playlists and channels from YouTube - and 1000+ other sites yt-dlp supports.",
                 "Paste a YouTube link (video, playlist, channel) or a link from another site")
    c.mode_video, c.mode_audio = button("Video", "primary", w=78, h=36), button("Audio", w=78, h=36)
    c.mode_video.setToolTip("Download the video (to Save to)")
    c.mode_audio.setToolTip("Only the sound, as a song (Library, a folder or a zip)")
    c.mode_slot.addWidget(c.mode_video)
    c.mode_slot.addWidget(c.mode_audio)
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
    c.cut_row = QWidget()
    c.cut_row.setLayout(hbox(label("Only a part  (optional - cut a long video or mix)", "small"), 8, c.cut_from,
                             label("to", "small"), c.cut_to, c.cut_clear, "stretch"))
    c.extra.addWidget(c.cut_row)
    c.extra.addSpacing(8)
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
    c.sc_src.setMinimumWidth(330)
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
                      "MusicRoot": "", "Welcomed": "", "RbxPlaylists": {}, "Recent": [],
                      "Mode": "library", "DownloadAs": "folder", "SaveTo": "", "ShowDownloads": True}
        from .archive import MusicFolder
        from .history import History
        self.mf = MusicFolder()
        self.mf.trash = move_to_trash
        self.history = History()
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
        self.side_slot.addWidget(self.libpage.listen.side)
        self.libpage.listen.side.itemClicked.connect(lambda *_: self.side_bottom.clearSelection())
        from .guide import GuidePage
        from .pages import DownloadsPanel, FindHome, SettingsPage
        self.guide = GuidePage(self)
        self.pages["guide"] = self.guide
        self.settings_page = SettingsPage(self)
        self.pages["settings"] = self.settings_page
        self.find_home = FindHome(self)
        self.dl_stack.insertWidget(0, self.find_home)
        from .search_page import SearchResults
        self.search_page = SearchResults(self)
        self.dl_stack.addWidget(self.search_page)
        self.pages["search"] = self.search_page
        self.dl_panel = DownloadsPanel(self)
        self.dl_row.addWidget(self.dl_panel)
        self.dl_panel.setVisible(True)
        self.stack.addWidget(self.dl_page)
        self.stack.addWidget(self.libpage)
        self.stack.addWidget(self.cv)
        self.stack.addWidget(self.guide)
        self.stack.addWidget(self.settings_page)
        QShortcut(QKeySequence.Paste, self, activated=self.paste_anywhere)
        for c in self.ctxs.values():
            c.url.textChanged.connect(lambda *_: self.update_badge())

        self.setMinimumSize(1000, 680)
        self.resize(1040, 820)
        self.start_page = "yt"
        self.load_settings()
        self.set_music_root(self.prefs.get("MusicRoot") or None)
        self.toggle_downloads(bool(self.prefs.get("ShowDownloads", True)))
        if not self.library_mode():
            self.libpage.listen.where = ("downloaded", None)
        self.libpage.listen.build_side()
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
        """Find, the Library (or your downloads and folders in Just download mode), your playlists - and at the
        bottom Convert, Settings and the Guide."""
        from PySide6.QtWidgets import QListWidget, QListWidgetItem
        from PySide6.QtCore import QSize
        from .listening import draw_icon, side_css
        from .theme import qc
        side = QFrame()
        side.setObjectName("side")
        side.setFixedWidth(226)
        v = QVBoxLayout(side)
        v.setContentsMargins(10, 18, 10, 12)
        v.setSpacing(4)
        brand = {"y2k": ("ultimate", "~*dj downloader*~")}.get(theme_name(), ("ULTIMATE", "DJ DOWNLOADER"))
        v.addLayout(hbox(6, Logo(30), 6, label(brand[0], "brand"), "stretch"))
        sub = label(brand[1], "brand2")
        sub.setContentsMargins(6, 2, 0, 0)
        v.addWidget(sub)
        v.addSpacing(12)
        self.side_slot = QVBoxLayout()              # the Library's list (made with the Library)
        self.side_slot.setContentsMargins(0, 0, 0, 0)
        v.addLayout(self.side_slot, 1)
        self.side_bottom = QListWidget()
        self.side_bottom.setStyleSheet(side_css())
        self.side_bottom.setFrameShape(QFrame.NoFrame)
        self.side_bottom.setIconSize(QSize(17, 17))
        self.side_bottom.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.side_bottom.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.nav_items = {}
        for key, text, icon in (("cv", "Convert", "convert"), ("settings", "Settings", "gear"), ("guide", "Guide", "book")):
            it = QListWidgetItem(draw_icon(icon, qc("Accent").name(), 17), text)
            it.setData(Qt.UserRole, (key, None))
            it.setSizeHint(QSize(180, 32))
            self.side_bottom.addItem(it)
            self.nav_items[key] = it
        self.side_bottom.setFixedHeight(3 * 32 + 6)
        self.side_bottom.itemClicked.connect(lambda it: self.show_page(it.data(Qt.UserRole)[0]))
        v.addWidget(self.side_bottom)
        self.app_update = button("", "link", h=None)
        self.app_update.hide()
        self.app_update.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(self.app_update.property("url"))))
        v.addWidget(self.app_update)
        self.viz = Visualizer(self.audible_samples)
        v.addWidget(self.viz)
        self.mini_slot = QVBoxLayout()               # the Library's mini player goes here (made with the Library)
        self.mini_slot.setContentsMargins(0, 6, 0, 0)
        v.addLayout(self.mini_slot)
        # these live on the Settings page
        self.tool_label = label("", "small", wrap=True)
        self.btn_music = button("", "secondary", h=28)
        self.btn_music.clicked.connect(self.music_menu)
        self.btn_logs = button("Open logs folder", h=28)
        self.btn_tools = button("Tools && updates", h=28)
        self.btn_logs.clicked.connect(lambda: (LOG_DIR.mkdir(parents=True, exist_ok=True), self.open_folder(str(LOG_DIR))))
        self.btn_tools.clicked.connect(lambda: ToolsDialog(self).exec())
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
        self.cmd = line_edit("", "Paste a link, or search for a song or album")
        self.cmd.setAcceptDrops(False)
        self.cmd.setMinimumHeight(34)
        b_paste, b_go = button("Paste", w=80, h=34), button("GO", "primary", 70, 34)
        self.b_downloads = button("Downloads", "secondary", h=34)
        self.b_downloads.setCheckable(True)
        self.b_downloads.setToolTip("Show / hide the Downloads list next to Find")
        self.b_downloads.clicked.connect(self.toggle_downloads)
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
        hl.addWidget(b_paste)
        hl.addWidget(b_go)
        hl.addWidget(self.b_downloads)
        outer.addWidget(bar)
        self.cmd_hint = ElidedLabel("", "small")
        self.cmd_hint.setContentsMargins(4, 4, 0, 0)
        outer.addWidget(self.cmd_hint)
        w = QWidget()
        w.setLayout(outer)
        self.cmd_wrap = w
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
        m.addSeparator()
        a = m.addAction("Open a playlist file (exportify, TuneMyMusic, Soundiiz)...", self.cmd_open_file)
        a.setToolTip("A CSV file, or a text file with one song link per line. Audio / video files go to Convert.")
        if rec:
            m.addAction("Clear the list", lambda: self.prefs.update(Recent=[]))
        m.exec(self.b_recent.mapToGlobal(self.b_recent.rect().bottomLeft()))

    def cmd_search(self, text):
        """Typed words (not a link): results on Find - online (with covers) and in your library."""
        self.cmd.clear()
        self.show_page("search")
        self.search_page.search(text.strip())
        self.add_recent(f"search: {text.strip()}", f"Search \u00b7 {text.strip()}")

    def get_songs(self, songs, name):
        for i, tr in enumerate(songs, 1):
            tr.num = i
        self.load_catalog_list(name, f"search: {name} ({len(songs)} song{'s' if len(songs) != 1 else ''})", songs)

    def load_album(self, album, download=True):
        from . import catalog
        set_status(self.cmd_hint, "Reading the album's tracklist...", "muted")

        def done(songs, err):
            if err or not songs:
                set_status(self.cmd_hint, f"Couldn't read the album's tracklist: {err or 'it is empty'}", "error")
                return
            set_status(self.cmd_hint, "", "muted")
            url = f"album: {album.artist} - {album.title}" + (f" ({album.year})" if album.year else "")
            self.load_catalog_list(f"{album.artist} - {album.title}", url, songs,
                                   Obj(artist=album.artist, title=album.title, tracks=len(songs)), go=download)
            self.add_recent(f"{album.src}:{album.id}", f"Album \u00b7 {album.artist} - {album.title}")
        in_thread(lambda _: catalog.album_tracks(album), done)

    def load_catalog_list(self, name, url, songs, album=None, go=True):
        """Songs / an album from the catalog search -> a song list on Find, checked like a pasted link (and
        downloaded straight after with go=True - songs that need a look wait for you)."""
        c = self.sp
        if self.page_is_taken_msg(c):
            return
        for i, tr in enumerate(songs, 1):
            if tr.status != "manual":
                tr.status, tr.url, tr.url_source, tr.match_title, tr.match_dur, tr.src_q = "pending", "", "", "", 0, ""
            tr.num = tr.num or i
            tr.folder = tr.folder or ""
        if not url.startswith("playlist:"):
            c.fill_pid = None
        if album:
            self.set_album_artist(songs, album)
        c.url.setText(url)
        c.songs, c.songs_url, c.songs_name, c.unread, c.album_job = songs, url, name, 0, album
        c.checked_at = 0
        self.show_page("sp")
        self.show_songs(c)
        self.show_song_view(c, True)
        c.auto_download = bool(go)
        self.invoke_check(c)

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
            self.load_album(catalog.album_by_id(text), download=False)
            return
        if text.startswith("search: "):
            self.cmd_search(text[8:])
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
            set_status(self.cmd_hint, f"{name} link -> pick Video or Audio and press Download", "muted")
            self.probe_link(c)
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
        self.chip_names = {"yt": "YouTube", "sc": "SoundCloud", "sp": "Spotify", "td": "TIDAL"}
        self.dl_row = QHBoxLayout()
        self.dl_row.setSpacing(16)
        self.dl_stack = QStackedWidget()
        for c in (self.yt, self.sc, self.sp, self.td):
            self.dl_stack.addWidget(c)
        self.dl_row.addWidget(self.dl_stack, 1)
        v.addLayout(self.dl_row, 1)
        return w

    def update_badge(self):
        """Find shows the page of the pasted link - or the start screen when nothing is pasted."""
        self.update_activity()
        if not hasattr(self, "find_home"):
            return
        c = self.ctxs.get(self.current_page)
        if c is None or not (c.url.text().strip() or self.is_taken(c)):
            self.find_home.refresh()
            self.dl_stack.setCurrentWidget(self.find_home)
            return
        self.dl_stack.setCurrentWidget(c)
        self.update_header(c)
        self.refresh_plan(c)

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
        self.update_badge()

    def show_page(self, key):
        if key in ("dl", "find"):
            if self.current_page in self.ctxs:
                key = self.current_page
            else:
                key = getattr(self, "last_service", None) or "yt"
        if key in self.ctxs:
            self.stack.setCurrentWidget(self.dl_page)
            self.last_service = key
        elif key == "search":
            self.stack.setCurrentWidget(self.dl_page)
            self.dl_stack.setCurrentWidget(self.search_page)
        else:
            self.stack.setCurrentWidget(self.pages[key])
            if key == "lib":
                self.libpage.on_show()
        self.current_page = key
        if hasattr(self, "libpage"):                 # the sidebar follows
            lv = self.libpage.listen
            side = lv.side
            side.blockSignals(True)
            if key in self.ctxs or key == "search":
                side.setCurrentItem(lv.find_item)
            elif key == "lib":
                lv._mark_side(lv.where)
            else:
                side.clearSelection()
                side.setCurrentItem(None)
            side.blockSignals(False)
        if hasattr(self, "nav_items"):
            self.side_bottom.blockSignals(True)
            self.side_bottom.clearSelection()
            if key in self.nav_items:
                self.side_bottom.setCurrentItem(self.nav_items[key])
            self.side_bottom.blockSignals(False)
        bar = getattr(self, "cmd_wrap", None)
        if bar is not None:
            bar.setVisible(key not in ("settings", "guide"))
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

    def library_mode(self):
        """'Keep a library' (songs sorted into the music folder) or 'Just download' (folders / zips)."""
        return self.prefs.get("Mode") != "download"

    def dest_of(self, c):
        """Where this page's songs go: "library", "folder" or "zip". Videos always go to a folder."""
        if c is None or c not in self.ctxs.values():
            return "folder"
        if c.key == "yt" and c.mode != "audio":
            return "folder"
        d = c.dest or ("library" if self.library_mode() else self.prefs.get("DownloadAs") or "folder")
        if d == "library" and not self.library_mode():
            d = self.prefs.get("DownloadAs") or "folder"
        return d if d in ("library", "folder", "zip") else "folder"

    def is_music_job(self, c):
        """Songs go into the music folder (Library); videos, folders and zips go to 'Save to'."""
        return self.dest_of(c) == "library"

    def update_save_rows(self):
        for c in self.ctxs.values():
            self.sync_dest(c)

    def music_folder_ready(self, c):
        if not self.mf.available:
            if c is not None:
                set_status(c.status, f"Your music folder isn't there ({self.mf.root}) - plug in the drive, or pick "
                                     "another one in Settings", "warn")
            return False
        try:
            self.mf.ensure()
        except OSError as e:
            if c is not None:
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
            r.filed_info = r.filed_info or []
            from .library import quality_text
            for e, dest, how, old, t in res:
                n[how] = n.get(how, 0) + 1
                if how == "error":
                    c.log.add(f"    not filed ({Path(e.path).name}): {old}", "Danger")
                    continue
                if e.tr:
                    e.tr.path = dest
                oldq = quality_text(lib.tracks[old]) if old and old in lib.tracks else ""
                newq = quality_text(t) if t else ""
                r.filed_info.append((dest, how, oldq, newq, e.tr))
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
        if r.upgrade or url.startswith(("search:", "album:", "upgrade:", "playlist:")):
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
            r.pid = pl["id"]
            have = sum(1 for p in pl["paths"] if not p.startswith("missing:"))
            c.log.add(f"> Playlist \"{pl['name']}\" {'is' if made else 'updated'} in your Library ({have} songs"
                      + (f", {len(pl['paths']) - have} missing" if len(pl["paths"]) > have else "") + ")", "Accent")

    def pack_run(self, c, m, then):
        """Folder / zip runs: copy in the songs you already have (so it is the whole playlist), write a playlist
        file in list order, and for a zip pack it all into one .zip next to where you save. Then then()."""
        import shutil
        import zipfile
        from .library import AUDIO_EXTS
        r = self.run
        stage = Path(r.dir)
        url = (r.url or "").strip()
        songs = [tr for tr in (c.songs or []) if tr.status != "skip"] \
            if m is not None and c.songs and c.songs_url == url else []
        copies = []
        if r.have_in and songs and not self.cancelled:
            for tr in songs:
                if tr.status != "owned":
                    continue
                src = tr.owned_path or self.match_owned(tr)
                if not src or not Path(src).exists():
                    continue
                f = self.match_file(m, tr)
                copies.append((src, stage / f.sub / (f.name + Path(src).suffix.lower()), tr))
        zipping = r.dest == "zip"
        name = safe_name(r.name or c.songs_name or "Download").strip()[:90] or "Download"
        out_dir = Path(r.out_dir or downloads_dir())

        def work(report):
            res = Obj(copied=0, zip="", m3u="", files=0)
            for i, (src, dest, tr) in enumerate(copies, 1):
                report(f"Copying in the songs you have... {i} of {len(copies)}")
                try:
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    if not dest.exists():
                        shutil.copy2(src, dest)
                    tr.path = str(dest)
                    tr.copied = True
                    res.copied += 1
                except OSError:
                    pass
            # the playlist file, in the list's order
            if len(songs) > 1 or (zipping and not songs):
                if songs:
                    paths = []
                    for tr in songs:
                        p = tr.path if tr.path and Path(tr.path).exists() else None
                        if not p and tr.file:
                            p = self.find_song_file(tr)
                        if p:
                            paths.append(Path(p))
                else:
                    paths = sorted(f for f in stage.rglob("*") if f.suffix.lower() in AUDIO_EXTS)
                if paths:
                    subs = {p.parent for p in paths}
                    home = subs.pop() if len(subs) == 1 else (stage if zipping else Path(r.dir))
                    m3u = home / f"{name}.m3u8"
                    lines = ["#EXTM3U"]
                    for p in paths:
                        try:
                            lines.append(str(p.relative_to(home)).replace("\\", "/"))
                        except ValueError:
                            lines.append(str(p))
                    try:
                        m3u.write_text("\n".join(lines) + "\n", "utf-8")
                        res.m3u = str(m3u)
                    except OSError:
                        pass
            if not zipping:
                return res
            files = [f for f in stage.rglob("*") if f.is_file()]
            res.files = sum(1 for f in files if f.suffix.lower() in AUDIO_EXTS)
            if res.files:
                out_dir.mkdir(parents=True, exist_ok=True)
                z = out_dir / f"{name}.zip"
                n = 2
                while z.exists():
                    z = out_dir / f"{name} ({n}).zip"
                    n += 1
                tmp = z.with_name(z.name + ".partial")
                with zipfile.ZipFile(tmp, "w", zipfile.ZIP_STORED, allowZip64=True) as zf:
                    for i, f in enumerate(sorted(files), 1):
                        report(f"Making the zip... {i} of {len(files)}")
                        zf.write(f, f"{name}/{f.relative_to(stage).as_posix()}")
                os.replace(tmp, z)
                res.zip = str(z)
            shutil.rmtree(stage, ignore_errors=True)
            return res

        def done(res, err):
            if err:
                c.log.add(f"    could not finish the {'zip' if zipping else 'folder'}: {err}", "Danger")
            elif res:
                if res.copied:
                    c.log.add(f"> Copied in {res.copied} song(s) you already have", "Success")
                if res.m3u and not zipping:
                    c.log.add(f"> Playlist file: {res.m3u}", "Muted")
                if res.zip:
                    r.zip_path = res.zip
                    c.log.add(f"> Zip: {res.zip}  ({res.files} songs)", "Success")
                elif zipping:
                    c.log.add("    nothing to put in a zip", "Warn")
            then()

        if not copies and not zipping and len(songs) < 2:
            then()
            return
        set_status(c.status, "Making the zip..." if zipping else "Finishing the folder...")
        in_thread(work, done, lambda t: set_status(c.status, t))

    def record_history(self, c, m=None):
        """One row in Downloaded: what the run was, where it went, and what happened to each song."""
        r = self.run
        url = (r.url or "").strip()
        if not url or r.recorded:
            return
        r.recorded = True
        dest = "video" if (c.key == "yt" and not r.is_audio) else (r.dest or ("library" if r.archive else "folder"))
        filed = {id(x[4]): x for x in (r.filed_info or []) if x[4] is not None}
        lst = list(c.songs) if (m is not None and c.songs and c.songs_url == url) else (list(m.tracks) if m else [])
        songs = []
        for tr in lst:
            st, f = tr.status, filed.get(id(tr))
            path = (f[0] if f else None) or tr.path or (tr.owned_path if st == "owned" else None)
            detail = ""
            if st == "skip":
                w = "skipped"
            elif st in ("owned", "exists"):
                w = "copied" if tr.copied else "had"
            elif st in ("missing", "locked", "unavailable", "not-slsk"):
                w = "missing"
            elif st == "failed":
                w = "failed"
            elif st in ("done", "done-check", "done-fake"):
                w = {"done-check": "look", "done-fake": "fake"}.get(st, "new" if dest == "library" else "done")
                if f and st == "done":
                    w = {"upgraded": "upgraded", "had": "had"}.get(f[1], w)
                    if f[1] == "upgraded" and f[2]:
                        detail = f"{f[2]} → {f[3]}"
                    elif f[1] == "had":
                        detail = "you had it as good or better"
            else:
                continue                        # not got to (cancelled)
            songs.append({"t": song_name(tr), "w": w, "p": path or "", "q": tr.src_q or "", "d": detail})
        if not lst:
            for dest_path, how, oldq, newq, _ in r.filed_info or []:
                w = {"new": "new", "upgraded": "upgraded", "had": "had"}.get(how, "done")
                songs.append({"t": Path(dest_path).stem, "w": w, "p": dest_path, "q": newq,
                              "d": f"{oldq} → {newq}" if w == "upgraded" and oldq else ""})
            if not r.filed_info:
                for f in dict.fromkeys((r.files or []) + (r.vfiles or [])):
                    songs.append({"t": Path(f).stem, "w": "done", "p": "" if r.zip_path else f, "q": "", "d": ""})
            for k, v in (r.fails or {}).items():
                if not k.startswith("error"):
                    songs.append({"t": k, "w": "failed", "p": "", "q": "", "d": str(v)[:120]})
        if not songs:
            return
        where = r.zip_path or ""
        if not where and dest in ("folder", "video"):
            got = [Path(x["p"]) for x in songs if x.get("p") and x["w"] in ("done", "new", "look", "fake", "copied")]
            parents = {p.parent for p in got}
            where = str(parents.pop()) if len(parents) == 1 else (r.out_dir or r.dir or "")
        name = r.name or c.songs_name or describe_link(url, short=True)
        if url.startswith("upgrade:"):
            name = "Upgrade"
        cover = next((x["p"] for x in songs if x.get("p") and x["w"] != "missing"), "")
        e = self.history.add({"name": name, "kind": describe_link(url, short=True), "url": url, "service": c.key,
                              "dest": dest, "where": where, "pid": r.pid or "", "album": bool(c.album_job),
                              "songs": songs, "status": c.status.text(), "cover": cover})
        if hasattr(self, "libpage"):
            self.libpage.listen.history_changed(e)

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

    @staticmethod
    def set_album_artist(tracks, job):
        """An album's songs all get one album artist - the album's main artist, or 'Various Artists' for a
        compilation - so guest acts don't split it into several albums (or folders)."""
        if job and job.artist:
            aa = job.artist
        elif len(tracks) > 1 and len({soulseek.first_artists(t.artist) for t in tracks}) >= 3:
            aa = "Various Artists"
        else:
            return
        for t in tracks:
            t.albumartist = aa

    def get_missing(self, pid):
        """A playlist's songs you don't have yet: checked and downloaded like a pasted playlist (Library, or in Just
        download a folder named after the playlist), then they take their place in the playlist."""
        lv = self.libpage.listen
        pl = lv.playlists.get(pid)
        if not pl:
            return
        songs = []
        for p in pl["paths"]:
            if not p.startswith("missing:"):
                continue
            text = p[8:]
            n = len(songs) + 1
            if re.match(r"^https?://", text):
                tr = Obj(title=text, artist="", album="", dur=0, num=n, url=text, url_source="manual", status="manual",
                         match_title="(your link)", match_dur=0, src_q="", id=f"pl{n}")
            else:
                a, _, t = text.partition(" - ")
                tr = Obj(artist=a if t else "", title=t or a, album="", dur=0, num=n, id=f"pl{n}")
            tr.pl_entry, tr.folder = p, pl["name"]
            songs.append(tr)
        if not songs:
            return
        c = self.sp
        if self.page_is_taken_msg(c):
            return
        if c.folder is not None:
            c.folder.setChecked(True)
        c.fill_pid = pid
        self.load_catalog_list(pl["name"], f"playlist: {pl['name']} ({len(songs)} to get)", songs)

    def fill_playlist(self, c):
        """After Get missing songs: the downloaded songs replace their 'missing:' places in the playlist."""
        pid = c.fill_pid
        c.fill_pid = None
        self.run.pid = pid
        lv = self.libpage.listen
        pl = lv.playlists.get(pid) if pid else None
        if not pl:
            return
        n = 0
        for tr in c.songs or []:
            if not tr.pl_entry or tr.pl_entry not in pl["paths"]:
                continue
            path = None
            if tr.status in ("done", "done-check", "done-fake"):
                path = tr.path if tr.path and Path(tr.path).exists() else self.find_song_file(tr)
            elif tr.status in ("owned", "exists"):
                path = tr.owned_path or (self.find_song_file(tr) if tr.file else None)
            if path:
                pl["paths"][pl["paths"].index(tr.pl_entry)] = path
                n += 1
        lv.playlists.save()
        lv.playlist_changed(pid)
        if n:
            c.log.add(f"> {n} song(s) are in the playlist \u201c{pl['name']}\u201d now", "Accent")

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
        self.refresh_plan(c)
        self.update_header(c)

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
            c.b_change.setEnabled(not running and not queued)
            if c.check:
                for b in (c.check, c.tick_all, c.tick_none):
                    b.setEnabled(not running and not queued)
                c.update_actions()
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
        """Live progress in the sidebar (Find / Convert) and the Downloads panel next to Find."""
        dl_running = self.busy and self.job_ctx in self.ctxs.values()
        cv_running = self.busy and self.job_ctx is self.cv
        pct = lambda v: f"{v:.0f}%" if v >= 1 else "..."  # noqa: E731
        lv = getattr(getattr(self, "libpage", None), "listen", None)
        it = getattr(lv, "find_item", None) if lv else None
        if it is not None:
            queued = any(q[0] in self.ctxs.values() for q in self.job_queue)
            badge = pct(self.ctxs_bar_pct()) if dl_running else ("queued" if queued else "")
            text = "Find" + (f"   \u21e3 {badge}" if badge else "")
            if it.text() != text:
                it.setText(text)
        cv = getattr(self, "nav_items", {}).get("cv")
        if cv is not None:
            badge = pct(self.cv.bar.value() / 10) if cv_running else ("queued" if self.is_queued(self.cv) else "")
            text = "Convert" + (f"   {badge}" if badge else "")
            if cv.text() != text:
                cv.setText(text)
        if hasattr(self, "dl_panel") and self.dl_panel.isVisible():
            self.dl_panel.refresh()
        b = getattr(self, "b_downloads", None)
        if b is not None:
            n = (1 if dl_running else 0) + sum(1 for q in self.job_queue if q[0] in self.ctxs.values())
            text = f"Downloads \u00b7 {n} running" if dl_running and n == 1 else \
                (f"Downloads \u00b7 {n}" if n else "Downloads")
            if b.text() != text:
                b.setText(text)

    # ------------------------------------------------------------ Find: header, plan line, Change...
    def update_header(self, c):
        url = c.url.text().strip()
        kind = describe_link(url, short=True) if url else c.title_text
        svc = {"sp": "#1ED760", "td": "#7CE3F2", "sc": "#FF8A3D", "yt": "#FF5A6E"}.get(c.key, "#7CE3F2")
        c.cap.setText(kind.upper())
        c.cap.setStyleSheet(f"color: {svc};")
        name = c.songs_name if c.songs and c.songs_url == url and c.songs_name else ""
        if not name and url:
            name = Path(url).name if not re.match(r"^https?://", url) and Path(url).is_file() else \
                re.sub(r"^https?://(www\.)?", "", url)[:80]
        c.head.setText(name or c.title_text)
        bits = []
        if c.songs and c.songs_url == url:
            n = len(c.songs)
            bits.append(f"{n} song" + ("s" if n != 1 else ""))
            secs = sum(to_float(t.dur) for t in c.songs)
            if secs:
                bits.append(f"{int(secs // 3600)} h {int(secs % 3600 // 60)} min" if secs >= 3600
                            else f"{round(secs / 60)} min")
            if c.checked_at:
                ago = time.time() - c.checked_at
                bits.append("checked just now" if ago < 120 else f"checked {int(ago // 60)} min ago" if ago < 3600
                            else "checked " + time.strftime("%H:%M", time.localtime(c.checked_at)))
        elif c.key == "yt" and url:
            bits.append("Video" if c.mode != "audio" else "Audio only")
        c.meta_lb.setText(" \u00b7 ".join(bits))
        c.b_again.setVisible(bool(c.check and c.songs and c.songs_url == url and not self.is_taken(c)))
        c.b_again.setText("Check again" if c.checked_at else "Check")
        info = c.info if c.info and c.info.url == url else None
        if info:                                      # YouTube: what the quick look found
            c.head.setText(info.pl_title or info.title or c.head.text())
            if info.pl_title:
                n = info.count
                c.meta_lb.setText(" \u00b7 ".join(x for x in (f"{n} videos" if n else "", info.uploader) if x))
            else:
                c.meta_lb.setText(" \u00b7 ".join(x for x in (info.uploader, fmt_dur(to_float(info.dur)),
                                                              "Video" if c.mode != "audio" else "Audio only") if x))
        first = (c.songs or [None])[0] if c.songs and c.songs_url == url else None
        key = (url, getattr(first, "id", None) if first is not None else None, bool(info and info.id))
        if c.cover_for != key:
            c.cover_for = key
            c.cover.set(None, svc)
            thumb = f"https://i.ytimg.com/vi/{info.id}/hqdefault.jpg" if info and info.id and c.key == "yt" else ""
            if first is not None or thumb:
                def work(_):
                    from PySide6.QtGui import QImage
                    from .library import fetch_bytes
                    cov = thumb or cover_url(first) or (first.cover or "")
                    if not str(cov).startswith("http"):
                        return None
                    img = QImage.fromData(fetch_bytes(cov))
                    if img.isNull():
                        return None
                    if img.width() > img.height() * 1.2:            # a video picture: the middle square
                        side = img.height() * 3 // 4
                        img = img.copy((img.width() - side) // 2, (img.height() - side) // 2, side, side)
                    return img

                def done(img, err, k=key):
                    if img is not None and c.cover_for == k:
                        c.cover.set(img, svc)
                in_thread(work, done)

    def probe_link(self, c):
        """A YouTube (or other site's) link: a quick look for its title, channel and picture, for the header."""
        url = c.url.text().strip()
        if c.key != "yt" or not re.match(r"^https?://", url):
            return
        c.info = Obj(url=url)
        if not hasattr(self, "probe_runner"):
            self.probe_runner = Runner(self)
        a = (["--no-warnings", "--color", "never", "--flat-playlist", "-I", "1", "--print",
              "%(playlist_title|)s\t%(playlist_count|)s\t%(title|)s\t%(uploader,channel|)s\t%(duration|0)s\t%(id|)s"]
             + self.cookie_args(c) + ["--", url])

        def on_line(line, src, _):
            p = line.split("\t")
            if src == "out" and len(p) >= 6 and c.info and c.info.url == url:
                for k, v in (("pl_title", p[0] if p[0] != "NA" else ""), ("count", p[1] if p[1] != "NA" else ""),
                             ("title", p[2]), ("uploader", p[3] if p[3] != "NA" else ""), ("dur", p[4]), ("id", p[5])):
                    setattr(c.info, k, v)

        def on_exit(code, _):
            if c.url.text().strip() == url and self.current_page == "yt":
                self.update_header(c)
        self.probe_runner.start(self.ytdlp, a, on_line, on_exit)

    def source_chain(self, c):
        from .options import SOURCE_NAMES
        if c.key == "sc":
            return {"slsk-locked": "SoundCloud (locked tracks: Soulseek \u2192 YouTube Music \u2192 YouTube)",
                    "slsk-first": "Soulseek \u2192 SoundCloud \u2192 YouTube Music",
                    "ytm-locked": "SoundCloud (locked tracks: YouTube Music \u2192 YouTube)",
                    "none": "SoundCloud only"}.get(self.sc_mode(c), "SoundCloud")
        if c.key == "yt":
            return "YouTube"
        stages = val(c.source, MATCH_SOURCES) or ["ytm", "yt"]
        return " \u2192 ".join(SOURCE_NAMES.get(x, x) for x in stages)

    def plan_text(self, c):
        """One line: where from, what is skipped, where to."""
        url = c.url.text().strip()
        d = self.dest_of(c)
        out = short_path(c.dir.text().strip() or downloads_dir())
        has_list = bool(c.songs and c.songs_url == url)
        name = safe_name(c.songs_name) if has_list and c.songs_name else ""
        if c.key == "yt" and c.mode != "audio":
            vq = c.vq.currentText().split("  (")[0]
            return f"Video \u00b7 {vq} \u00b7 {c.cont.currentText().split('  (')[0]} \u00b7 to {out}"
        parts = [self.source_chain(c)]
        if c.skip and c.skip.isChecked() and d != "zip" or (d == "zip" and c.skip and c.skip.isChecked()):
            have = sum(1 for t in c.songs if t.status in ("owned", "exists")) if has_list else 0
            parts.append(f"skips the {have} you have" if have else "skips songs you have")
        if d == "library":
            if c.album_job or (has_list and len(c.songs) > 1 and all(t.in_album for t in c.songs)):
                parts.append("into your Library (album)")
            elif has_list and len(c.songs) > 1 and name:
                parts.append(f"into your Library as the playlist {c.songs_name}")
            else:
                parts.append("into your Library")
        else:
            fmt = c.afmt.currentText().split("  (")[0] if c.afmt else ""
            if fmt == "MP3" and c.aq:
                fmt = "MP3 " + c.aq.currentText().split(" ")[0].replace("Best", "VBR")
            have = " with the songs you have" if c.have_in.isChecked() and c.skip and c.skip.isChecked() else ""
            if d == "zip":
                parts.append(f"as {out}/{name or 'the playlist'}.zip{have} \u00b7 {fmt}")
            else:
                sub = f"/{name}" if name and c.folder and c.folder.isChecked() else ""
                parts.append(f"to {out}{sub}{have} \u00b7 {fmt}")
        return " \u00b7 ".join(parts)

    def refresh_plan(self, c):
        c.plan.setText(self.plan_text(c))
        if c.check and c.songs and c.songs_url == c.url.text().strip():
            n = sum(1 for t in c.songs if self.verdict(t) == "ready" and not t.hold)
            c.go.setText(f"Download {n} ready" if n else "Download")
        else:
            c.go.setText("Download")

    def open_options(self, c):
        """Change...: where the songs go and every option for this kind of link."""
        video = c.key == "yt" and c.mode != "audio"
        c.where_box.setVisible(not video)
        c.dest_btns["library"].setVisible(self.library_mode())
        self.sync_dest(c)
        c.dlg.exec()

    def sync_dest(self, c):
        d = self.dest_of(c)
        for k, b in c.dest_btns.items():
            b.setChecked(k == d)
        video = c.key == "yt" and c.mode != "audio"
        c.save_row.setVisible(d != "library" or video)
        c.mf_row.setVisible(d == "library" and not video)
        c.have_in.setVisible(d != "library" and not video and c.skip is not None and c.key != "yt")
        for w in (c.folder, c.number):
            if w is not None:
                w.setVisible(d == "folder" or video)
        c.reflow_checks()
        if self.mf:
            c.mf_path.setText(str(self.mf.root) + ("" if self.mf.available else "   - not there (drive not plugged in?)"))

    def set_dest(self, c, k):
        c.dest = k
        self.sync_dest(c)
        self.refresh_plan(c)

    def options_changed(self, c):
        self.refresh_plan(c)
        self.update_header(c)
        self.save_settings()

    # ------------------------------------------------------------ Find: verdicts on the songs
    LOOK_WORDS = ("live", "extended", "remix", "edit", "instrumental", "karaoke", "cover", "sped up", "slowed",
                  "nightcore", "acoustic", "8d", "reverb", "mashup", "bootleg", "rework", "dub", "vip")

    def suspicious(self, tr):
        """Why a found song may be the wrong one ('' when it looks right)."""
        st = tr.status
        if st == "found-yt":
            return f"Only on plain YouTube: \u201c{tr.match_title}\u201d - listen that it's the real song"
        if st == "freedl":
            return "SoundCloud only gives a preview-quality file - log in (Change... > Browser login) for the original"
        if st == "done-check":
            if tr.match_dur and to_float(tr.dur) and abs(to_float(tr.match_dur) - to_float(tr.dur)) > 20:
                return (f"Downloaded - but it's {fmt_dur(to_float(tr.match_dur))} long, the original "
                        f"{fmt_dur(to_float(tr.dur))}: listen that it's the right version")
            return "Downloaded - its real quality looks doubtful (" + (tr.src_q or "") + ")"
        if st == "done-fake":
            return "Downloaded - a fake: a lower-quality file made bigger"
        if st == "failed":
            return "The download failed - try Other matches or Paste link"
        if st in ("found", "found-slsk", "available", "original"):
            want, got = to_float(tr.dur), to_float(tr.match_dur)
            if want and got and abs(want - got) > max(15.0, want * 0.1):
                diff = got - want
                svc = {"sp": "Spotify's", "td": "TIDAL's", "sc": "SoundCloud's"}.get(tr.site or "", "the original's")
                amount = f"{abs(diff) / 60:.0f} min" if abs(diff) >= 90 else f"{abs(diff):.0f} s"
                return (f"Found \u201c{tr.match_title}\u201d - {fmt_dur(got)}, {amount} "
                        f"{'longer' if diff > 0 else 'shorter'} than {svc}")
            mt = (tr.match_title or "").lower()
            ti = f"{tr.title or ''} {tr.album or ''}".lower()
            for w in self.LOOK_WORDS:
                if re.search(rf"\b{re.escape(w)}\b", mt) and not re.search(rf"\b{re.escape(w)}\b", ti):
                    return f"Found \u201c{tr.match_title}\u201d - looks like a {w} version"
        return ""

    def verdict(self, tr):
        st = tr.status
        if st == "skip":
            return "skip"
        if st in ("owned", "exists"):
            return "have"
        if st in ("missing", "locked", "unavailable", "not-slsk"):
            return "missing"
        if st in ("checking", "downloading", "pending"):
            return "pending"
        if st == "done":
            return "done"
        if self.suspicious(tr):
            return "look"
        if st in ("found", "found-slsk", "manual", "available", "original"):
            return "ready"
        return "pending"

    VERDICT_TEXT = {"ready": ("Ready", "Success"), "look": ("Needs a look", "Warn"), "missing": ("Not found", "Danger"),
                    "have": ("You have it", "Sub"), "skip": ("Skipped", "Muted"), "done": ("Downloaded", "Success"),
                    "pending": ("", "Sub")}

    def refresh_counts(self, c):
        if not c.songs or not c.tabs:
            return
        n = {}
        for t in c.songs:
            v = self.verdict(t)
            n[v] = n.get(v, 0) + 1
        names = {"all": ("All", len(c.songs)), "ready": ("Ready", n.get("ready", 0) + n.get("done", 0)),
                 "look": ("Needs a look", n.get("look", 0)), "missing": ("Not found", n.get("missing", 0)),
                 "have": ("You have", n.get("have", 0))}
        for k, b in c.tabs.items():
            text, k_n = names[k]
            b.setText(f"{text} {k_n}" if k == "all" or k_n else text)
        self.apply_view(c)
        self.refresh_plan(c)
        self.update_header(c)

    def apply_view(self, c):
        if not c.list or not c.songs:
            return
        want = c.view
        for i, tr in enumerate(c.songs):
            if i >= c.list.rowCount():
                break
            v = self.verdict(tr)
            show = want == "all" or v == want or (want == "ready" and v == "done")
            c.list.setRowHidden(i, not show)

    # ------------------------------------------------------------ modes, Settings, Downloaded
    def set_mode(self, mode):
        """Settings: 'Keep a library' or 'Just download'."""
        if mode == self.prefs.get("Mode", "library"):
            return
        self.prefs["Mode"] = mode
        for c in self.ctxs.values():
            c.dest = ""
            self.sync_dest(c)
            self.refresh_plan(c)
        lv = self.libpage.listen
        lv.where = ("albums", None) if mode == "library" else ("downloaded", None)
        lv.build_side()
        self.libpage.rescan(force=True)
        self.find_home.refresh()
        self.save_settings()

    def set_download_as(self, what):
        self.prefs["DownloadAs"] = what
        for c in self.ctxs.values():
            if c.dest in ("folder", "zip"):
                c.dest = ""
            self.refresh_plan(c)
        self.find_home.refresh()
        self.save_settings()

    def choose_save_to(self):
        start = self.prefs.get("SaveTo") or self.sp.dir.text() or downloads_dir()
        d = QFileDialog.getExistingDirectory(self, "Where should downloads go?", start)
        if not d:
            return
        self.prefs["SaveTo"] = str(Path(d))
        for c in self.ctxs.values():
            c.dir.setText(str(Path(d)))
            self.refresh_plan(c)
        self.settings_page.refresh()
        self.find_home.refresh()
        self.save_settings()

    def show_settings(self):
        self.show_page("settings")

    def show_downloaded(self, hid=None):
        self.show_page("lib")
        lv = self.libpage.listen
        lv.go("downloaded")
        if hid:
            lv.p_history.select(hid)

    def get_again(self, e):
        """Downloaded > Get new songs: the same link again, the same way (only what you don't have)."""
        url = e.get("url") or ""
        key = e.get("service") if e.get("service") in self.ctxs else (site_of(url.split()[0]) or "yt")
        c = self.ctxs[key]
        if self.page_is_taken_msg(c):
            return
        if c.skip:
            c.skip.setChecked(True)
        c.dest = e.get("dest") if e.get("dest") in ("library", "folder", "zip") else c.dest
        if key == "yt" and e.get("dest") != "video" and c.mode != "audio":
            self.set_yt_mode("audio")
        c.url.setText(url)
        c.songs, c.songs_url = None, ""
        if c.list:
            c.list.setRowCount(0)
        self.show_page(key)
        if key in ("sp", "td", "sc"):
            c.auto_download = True
            self.invoke_check(c)
        else:
            self.invoke_download(c)

    def add_music_folder(self):
        d = QFileDialog.getExistingDirectory(self, "Add a folder with your music (it is only read)", str(Path.home()))
        if not d:
            return
        fs = list(self.prefs.get("LibraryFolders") or [])
        if str(Path(d)) not in fs:
            fs.append(str(Path(d)))
        self.prefs["LibraryFolders"] = fs
        self.libpage.listen.build_side()
        self.libpage.rescan(force=True)
        self.save_settings()

    def toggle_downloads(self, on=None):
        on = self.b_downloads.isChecked() if on is None else on
        self.prefs["ShowDownloads"] = bool(on)
        self.b_downloads.setChecked(bool(on))
        self.dl_panel.setVisible(bool(on))
        self.dl_panel.refresh()

    def paste_anywhere(self):
        """Cmd+V / Ctrl+V outside a text field: a copied link goes straight to Find."""
        fw = QApplication.focusWidget()
        from PySide6.QtWidgets import QAbstractSpinBox, QLineEdit, QPlainTextEdit, QTextEdit
        if isinstance(fw, (QLineEdit, QTextEdit, QPlainTextEdit, QAbstractSpinBox)):
            fw.paste() if hasattr(fw, "paste") else None
            return
        clip = QApplication.clipboard().text().strip()
        if extract_links(clip) or (clip and Path(clip.strip('"')).is_file()):
            self.cmd_submit(clip)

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
            zipped = self.dest_of(c) == "zip"
            if (c.number.isChecked() or zipped) and not self.is_music_job(c):
                tpl = "%(playlist_index&{} - |)s" + tpl
            if c.folder.isChecked() and not self.is_music_job(c) and not zipped:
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
        if c.skip.isChecked() and self.dest_of(c) != "zip":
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
        dest = self.dest_of(c)
        if music and not self.music_folder_ready(c):
            return
        out_dir = self.safe_dir(c.dir.text())
        if music:
            d = str(self.mf.new_incoming())
        elif dest == "zip":                 # put together in a hidden folder next to where the zip goes
            d = str(Path(out_dir) / f".udd-zip-{uuid.uuid4().hex[:8]}")
            Path(d).mkdir(parents=True, exist_ok=True)
        else:
            d = out_dir
        c.log.clear()
        set_progress(c.bar, 0)
        self.cancelled = False
        self.start_run_log()
        self.run = Obj(ctx=c, name="", url=url, dir=d, total=0, fails={}, item="", sub=c.folder.isChecked(),
                       is_audio=(c.key != "yt" or c.mode == "audio"), files=[], archive=music, dest=dest,
                       out_dir=out_dir, have_in=c.have_in.isChecked(),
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
        args = self.ytdlp_args(c, url, str(TEMP_DIR) if self.dest_of(c) != "folder" else self.safe_dir(c.dir.text()))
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
        if not r.is_audio:
            m = re.match(r'^\[Merger\] Merging formats into "(.+)"$', line) or \
                re.match(r"^\[download\] (.+) has already been downloaded$", line)
            if m:
                r.vfiles = (r.vfiles or []) + [m.group(1)]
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
        drm_left = [k for k, v in r.fails.items() if re.match(r"^\d+$", k) and "DRM" in v]
        fallback = not self.cancelled and c.key == "sc" and bool(drm_left) and self.sc_mode(c) != "none"
        if r.dest == "zip" and not r.packed and not fallback:
            r.packed = True
            if self.cancelled:
                import shutil
                shutil.rmtree(r.dir, ignore_errors=True)
            else:
                self.pack_run(c, None, lambda: self.complete_ytdlp(code))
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
        self.record_history(c)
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
                self.set_album_artist(tracks, c.album_job)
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
        c.actions_row.setVisible(songs)
        c.view_log.blockSignals(True)
        c.view_log.setChecked(not songs)
        c.view_log.blockSignals(False)

    def update_song_row(self, tr):
        t = tr.table
        if t is None or tr.row is None:
            return
        v = self.verdict(tr)
        text, color = self.VERDICT_TEXT[v]
        if v == "pending" or tr.status in ("checking", "downloading"):
            st = SONG_STATES.get(tr.status) or (tr.status, "Sub")
            text, color = st[0] if tr.status != "pending" else "", st[1]
        if v == "look" and tr.hold:
            text = "Needs a look"
        why = self.suspicious(tr) if v == "look" else ""
        if v == "missing":
            why = ("Not on Soulseek" if tr.status == "not-slsk" else "Locked on SoundCloud" if tr.status == "locked"
                   else "Not available" if tr.status == "unavailable" else "Not found") + \
                " - try Other matches or Paste link"
        elif v == "have":
            why = "In your music: " + Path(tr.owned_path).name if tr.owned_path else \
                ("Already in the folder" if tr.status == "exists" else "Already in your library")
        elif not why:
            match = tr.match_title or ""
            if tr.match_dur and match and abs(to_float(tr.match_dur) - to_float(tr.dur)) >= 3:
                match = fmt_diff(tr.dur, tr.match_dur) + "  " + match
            why = match.strip()
        off = tr.status == "skip"
        held = bool(tr.hold) and v == "look"
        t.set_row(tr.row, [tr.num or "", song_name(tr), fmt_dur(tr.dur), text, tr.src_q or "", why],
                  ["Muted", "Muted" if off else "Text", "Muted" if off else "Sub", color, "Text",
                   "Warn" if v == "look" else "Danger" if v == "missing" else "Sub"],
                  checked=not off and not held)
        c = next((x for x in self.ctxs.values() if x.list is t), None)
        if c is not None:
            c.counts_timer.start()

    def show_songs(self, c):
        t = c.list
        t.setUpdatesEnabled(False)
        t.setRowCount(0)
        t.setRowCount(len(c.songs))
        for i, tr in enumerate(c.songs):
            tr.table, tr.row = t, i
            self.update_song_row(tr)
        t.setUpdatesEnabled(True)
        self.refresh_counts(c)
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
                                                      "original", "freedl", "found-slsk", "not-slsk") and not s.hold]
            held = sum(1 for s in c.songs if s.hold and s.status != "skip")
            if held:
                c.log.add(f"> {held} song(s) that need a look are left out - tick them (or pick Other matches) to "
                          "download them too", "Warn")
            if not todo:
                self.set_busy(False)
                self.file_log = None
                if held:
                    set_status(c.status, "Only songs that need a look are left - listen, then tick the right ones "
                                         "(or use Other matches)", "warn")
                    c.set_view("look")
                    return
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
        elif self.run.dest == "zip":
            number = len(tracks) > 1 or bool(c.songs and len(c.songs) > 1)
        elif self.run.dest == "folder" and tracks and all(t.in_album for t in tracks):
            number = True                # an album in a folder: 01, 02... in album order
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
                    c.songs_url == (self.run.url or "").strip() and not self.one_folder_picked(tracks):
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
        tr = (st.by_file or {}).get(d.get("filename"))
        if tr is not None and id(tr) not in st.found:
            return tr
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
    def picked(self, tracks):
        """Songs whose exact Soulseek file the check found in the last few hours."""
        fresh = time.time() - 6 * 3600
        return [tr for tr in tracks if tr.slsk_pick and (tr.slsk_pick.get("at") or 0) > fresh]

    def one_folder_picked(self, tracks):
        """The check found every song of an album in one folder of one user (the same rip): get those files
        straight away instead of searching for an album folder again."""
        found = [t for t in tracks if t.status == "found-slsk"]
        picks = self.picked(found)
        if not found or len(picks) < len(found):
            return False
        where = {(p.slsk_pick["user"], p.slsk_pick["file"].replace("\\", "/").rsplit("/", 1)[0]) for p in picks}
        return len(where) == 1

    def start_slsk_pass(self, c, tracks, rest):
        m = self.mt
        self.slsk_ctx = c
        cands = self.slsk_candidates(c, m, tracks)
        if not cands:
            m.stages = rest
            self.start_next_match()
            return
        prev = {id(tr): tr.status for tr in cands}
        base = Obj(cands=cands, found={}, dir=None)        # _slsk_finish takes the songs from the first run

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

        def search(todo, runs):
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
                    if runs:
                        return self._slsk_finish(c, [base] + runs, rest)
                    return self._slsk_skip(c, st.cands, rest, "it could not get going")
                missed = [tr for tr in st.cands if id(tr) not in st.found]
                if not missed:
                    return self._slsk_finish(c, [base] + runs + [st], rest)
                self.slsk_run(c, missed, soulseek.HARDER,
                              lambda st2: self._slsk_finish(c, [base] + runs + [st, st2], rest),
                              f"> Searching harder for {len(missed)} song(s) - looser search, longer wait...")
            self.slsk_run(c, todo, (), first,
                          f"> Looking for {len(todo)} song(s) on Soulseek - {c.slsk_q.currentText().split('  (')[0]}...\n"
                          "    searches are spaced out so Soulseek doesn't ban the account - long lists take a while")

        picked = self.picked(cands)
        if not picked:
            self.slsk_ready(c, lambda: search(cands, []), give_up)
            return

        def after_links(st):
            if self.cancelled:
                return self._slsk_cancel(st)
            problem = self.slsk_problem(st)
            if problem and problem[0] == "login":
                return self.slsk_stop(c, st, prev, *problem)
            missed = [tr for tr in picked if id(tr) not in st.found]
            for tr in missed:
                tr.slsk_pick = None                  # gone (user offline...): search for another copy
            todo = missed + [tr for tr in cands if tr not in picked]
            if missed:
                c.log.add(f"    {len(missed)} of those files couldn't be downloaded (the user is offline?) - "
                          "searching for other copies", "Muted")
            if todo:
                search(todo, [st])
            else:
                self._slsk_finish(c, [base, st], rest)
        self.slsk_ready(c, lambda: self.slsk_links(c, picked, after_links), give_up)

    def slsk_links(self, c, tracks, on_done):
        """Download the exact files the check found - no new search."""
        try:
            soulseek.write_config(self.prefs["SlskUser"], self.prefs["SlskPass"])
            inc = Path(self.run.dir) / f".soulseek-{uuid.uuid4().hex[:8]}"
            inc.mkdir(parents=True, exist_ok=True)
            rows = soulseek.write_links(tracks, inc / "files.txt")
        except OSError as e:
            on_done(Obj(found={}, results={}, events=0, errors=[f"could not write its files: {e}"], dir=None,
                        cands=tracks))
            return
        st = Obj(dir=inc, rows=rows, cands=tracks, found={}, results={}, done=0, total=len(tracks), by_key={},
                 by_file={(tr.slsk_pick or {}).get("file"): tr for tr in tracks}, errors=[], events=0, lists=[],
                 on_done=on_done)
        for tr in tracks:
            tr.status = "downloading"
            self.update_song_row(tr)
        c.log.add(f"> Downloading {len(tracks)} song(s) from Soulseek - the files the check found, no new search",
                  "Accent")
        set_status(c.status, f"Soulseek: downloading {len(tracks)} song(s)...")
        set_progress(c.bar, 0)
        a = soulseek.link_args(inc / "files.txt", inc, self.prefs.get("SlskPort") or 0)
        self.start_tool(tools.find("sockseek"), a, self._slsk_line, self._slsk_exit, st)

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
                    tags = {k: v for k, v in (("title", tr.title), ("artist", tr.artist), ("album", tr.album),
                                              ("albumartist", tr.albumartist)) if v}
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
                    pick = soulseek.pick_of(res[0])
                    tr.slsk_pick = dict(pick, at=time.time()) if pick else None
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
        sub = safe_name(tr.folder) if m.ctx.folder.isChecked() and tr.folder and self.run.dest != "zip" else ""
        return Obj(name=safe_name(name), sub=sub)

    def match_exists(self, m, tr):
        """The song is already in the save folder under its name - in any audio format (a FLAC from Soulseek
        counts when you now ask for MP3, and the other way round)."""
        base = Path(self.run.dir) / tr.file.sub / tr.file.name
        exts = ["mp3", "m4a", "opus", "ogg", "flac", "wav", "aiff", "aif", "webm"]
        return any(Path(f"{base}.{x}").exists() for x in exts)

    def match_owned(self, tr):
        """Where the song already is in the Library (same artist + title, cleaned: no 'feat.', '(Official Video)',
        '- 2008 Remaster', accents...; and about the same length) - the music folder's copy first - going by the
        Library's last scan. None when you don't have it."""
        from .library import first_artist, norm_key
        if self._owned is None:
            from .library import Library
            self._owned = {}
            arch = str(self.mf.archive)
            try:
                tracks = list(Library().tracks.values())
            except Exception:  # noqa: BLE001 - no library yet
                tracks = []
            folders = [str(Path(f)) for f in self.libpage.folders()] if hasattr(self, "libpage") else []
            for t in tracks:
                if folders and not any(t["path"].startswith(f) for f in folders):
                    continue                     # a folder you took out of the Library
                for a in dict.fromkeys((t.get("artist") or "", first_artist(t.get("artist")))):
                    k = norm_key({"artist": a, "title": t.get("title"), "path": t["path"]})
                    if k:
                        self._owned.setdefault(k, []).append(t)
            for ts in self._owned.values():
                ts.sort(key=lambda t: not t["path"].startswith(arch))
        if not self._owned or not tr.title:
            return None
        want = to_float(tr.dur)
        for a in dict.fromkeys(x for x in (tr.artist or "", soulseek.first_artists(tr.artist), first_artist(tr.artist))
                               if x):
            for t in self._owned.get(norm_key({"artist": a, "title": tr.title, "path": ""}), []):
                got = float(t.get("length") or 0)
                if want and got and abs(want - got) > max(20.0, want * 0.12):
                    continue                     # same name, other version (an edit vs the album version...)
                if Path(t["path"]).exists():
                    tr.owned_path = t["path"]
                    return t["path"]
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
            if tr.albumartist:
                a += ["--parse-metadata", meta_value(tr.albumartist) + ":(?P<meta_album_artist>.+)"]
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

    def verify_lengths(self, m):
        """After the download every file is checked again: is it really about as long as the song should be? (The
        real quality is checked as files come in.) A file that is off is marked 'check it'."""
        from .library import read_track
        c = m.ctx
        odd = 0
        for tr in m.tracks:
            want = to_float(tr.dur)
            if tr.status != "done" or want <= 0:
                continue
            f = self.find_song_file(tr)
            t = read_track(f) if f else None
            got = float((t or {}).get("length") or 0)
            if got and abs(got - want) > max(20.0, want * 0.12):
                tr.status, tr.match_dur = "done-check", got
                tr.src_q = (tr.src_q or "") + f" \u00b7 {fmt_dur(got)} long"
                odd += 1
                c.log.add(f"    check it: {song_name(tr)} is {fmt_dur(got)} long, the original {fmt_dur(want)}", "Warn")
                self.update_song_row(tr)
        if odd:
            c.log.add(f"> {odd} downloaded song(s) have another length than the original - marked 'check it'", "Warn")

    def complete_matching(self):
        m = self.mt
        c = m.ctx
        if not m.verified and not self.cancelled:
            m.verified = True
            self.verify_lengths(m)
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
        if self.run.dest in ("zip", "folder") and not m.archive and not m.packed:
            m.packed = True
            if self.cancelled and self.run.dest == "zip":
                import shutil
                shutil.rmtree(self.run.dir, ignore_errors=True)
            else:
                self.pack_run(c, m, self.complete_matching)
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
        if c.fill_pid and (self.run.url or "").startswith("playlist:"):
            self.fill_playlist(c)
        self.record_history(c, m)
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
        d = str(self.mf.data / "Incoming" / "check") if music else \
            (str(TEMP_DIR) if self.dest_of(c) == "zip" else self.safe_dir(c.dir.text()))
        self.cancelled = False
        self._owned = None
        self.file_log = None
        self.run = Obj(ctx=c, name="", url=url, dir=d, total=0, fails={}, item="", sub=c.folder.isChecked(),
                       archive=music, dest=self.dest_of(c), upgrade=url == getattr(self, "upgrade_url", None))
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
        if c.songs and c.songs_url == url and url.startswith(("album:", "search:", "playlist:")):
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
        if not self.cancelled:
            c.checked_at = time.time()
            for tr in c.songs or []:
                tr.hold = self.verdict(tr) == "look" and tr.status in ("found-yt", "found", "found-slsk", "available",
                                                                        "original", "freedl")
                self.update_song_row(tr)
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
        looks = sum(1 for tr in c.songs if tr.hold)
        if looks:
            text += f" \u00b7 {looks} need a look"
            fix = " - listen to those, tick the right ones or pick Other matches"
        if open_n or c.unread or looks:
            set_status(c.status, text + fix, "warn")
            set_progress(c.bar, 100, "warn")
        else:
            set_status(c.status, text + " - press Download", "success")
            set_progress(c.bar, 100, "success")
        self.refresh_counts(c)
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
        tr.status, tr.hold = "manual", False
        self.update_song_row(tr)

    def song_tick(self, c, rows, on):
        """Tick = download this song (a song that needs a look: 'yes, this one is fine'), untick = leave it out.
        rows=None means every song."""
        songs = c.songs or []
        targets = songs if rows is None else [songs[r] for r in rows if r < len(songs)]
        for tr in targets:
            if on and tr.hold:
                tr.hold = False
            elif on and tr.status == "skip":
                tr.status = tr.prev_status or "pending"
            elif not on and tr.status != "skip":
                tr.prev_status, tr.status = tr.status, "skip"
            self.update_song_row(tr)
        n = sum(1 for t in songs if t.status != "skip" and not t.hold)
        set_status(c.status, f"{n} of {len(songs)} songs ticked for download", "muted")

    def song_skip(self, c):
        for tr in self.selected_songs(c):
            if tr.status == "skip":
                tr.status = tr.prev_status or "pending"
            else:
                tr.prev_status, tr.status = tr.status, "skip"
            tr.hold = False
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
        if s.get("Page") in self.pages and s.get("Page") != "search":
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
        if d.mode == "download":
            self.prefs["SaveTo"] = str(d.save_to)
            for c in self.ctxs.values():
                c.dir.setText(str(d.save_to))
            self.prefs["DownloadAs"] = "zip" if d.as_zip else "folder"
            self.prefs["LibraryFolders"] = list(d.folders)
            self.set_mode("download")
        else:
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
