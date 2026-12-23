"""The Library's music-folder tools (mixed into LibraryPage): the Music folder menu, DJ copies for rekordbox /
rbxport, Export as folder, Send to rbxport, copying your other music in, cleaning up the old folders, duplicates
and 'Upgrade low-quality songs'."""

import shutil
import sys
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QCheckBox, QDialog, QMenu, QMessageBox, QProgressDialog, QVBoxLayout

from . import archive as A
from . import library as L
from . import rbxport
from .runner import in_thread
from .widgets import button, combo, field, hbox, label

IS_MAC = sys.platform == "darwin"


def gb(n):
    return f"{n / 1e9:.1f} GB" if n >= 1e8 else f"{n / 1e6:.0f} MB"


class LibraryTools:
    # ------------------------------------------------------------ helpers
    def busy_work(self, title, text, total, work, done):
        """work(report(i, text=''), stopped()) in a thread, with a progress window you can cancel."""
        dlg = QProgressDialog(text, "Cancel", 0, total or 0, self)
        dlg.setWindowTitle(title)
        dlg.setWindowModality(Qt.WindowModal)
        dlg.setMinimumDuration(400)
        dlg.setAutoClose(False)
        dlg.setAutoReset(False)
        stop = {"v": False}
        dlg.canceled.connect(lambda: stop.update(v=True))

        def prog(x):
            i, t = x
            if total:
                dlg.setValue(min(i, total))
            if t:
                dlg.setLabelText(t)

        def fin(res, err):
            stopped = stop["v"]
            dlg.canceled.disconnect()          # closing the window counts as Cancel otherwise
            dlg.close()
            done(res, err, stopped)
        in_thread(lambda rep: work(lambda i, t="": rep((i, t)), lambda: stop["v"]), fin, prog)

    def music_tracks(self):
        mf = self.win.mf
        arch = str(mf.archive)
        return [t for t in self.all if t["path"].startswith(arch)]

    # ------------------------------------------------------------ the Music folder menu
    def music_folder_menu(self):
        mf = self.win.mf
        m = QMenu(self)
        m.addAction("Open the music folder", lambda: self.win.open_folder(str(mf.root if mf.root.exists() else mf.root.parent)))
        m.addAction("Change where it is...", self.win.change_music_folder)
        m.addSeparator()
        m.addAction("Copy in music from other folders...", self.bring_in_dialog)
        m.addAction("Upgrade low-quality songs (from Soulseek)...", self.upgrade_dialog)
        m.addAction("Find duplicates...", self.duplicates_dialog)
        old = mf.old_copies()
        a = m.addAction(f"Clean up the old folders ({len(old)} files)..." if old else "Clean up the old folders...",
                        self.cleanup_dialog)
        a.setEnabled(bool(old))
        a.setToolTip("Only after 'Copy in music': moves the original files to the Trash")
        m.addSeparator()
        m.addAction("Other folders shown in the Library...", self.edit_folders)
        b = getattr(self, "b_mf_anchor", None) or self.b_mf
        m.exec(b.mapToGlobal(b.rect().bottomLeft()))

    # ------------------------------------------------------------ DJ copies (made once, when you export)
    def with_dj_copies(self, pls, then):
        """pls: {playlist name: [track dicts]} -> then(the same, with each music-folder song's DJ copy: MP3 320,
        made now where it's missing). Songs outside the music folder are used as they are."""
        mf, ff = self.win.mf, self.win.ffmpeg
        uniq = list(dict.fromkeys(t["path"] for ts in pls.values() for t in ts))
        need = [p for p in uniq if mf.in_archive(p) and not (mf.dj_of(p) and Path(mf.dj_of(p)).exists())]

        def work(rep, stop):
            out, bad, k = {}, [], 0
            for p in uniq:
                if stop():
                    return None
                if p in need:
                    k += 1
                    rep(k, f"Making DJ copies (MP3 320, once per song)... {k} of {len(need)}\n{Path(p).name}")
                try:
                    dj = mf.make_dj_copy(p, ff)
                    out[p] = L.read_track(dj) if dj != p else None
                except Exception as e:  # noqa: BLE001
                    bad.append(f"{Path(p).name}: {str(e)[:120]}")
            return out, bad

        def done(res, err, stopped):
            if stopped or res is None:
                return
            if err:
                QMessageBox.warning(self, "DJ copies", f"Could not make the DJ copies: {err}")
                return
            out, bad = res
            new = {}
            for name, ts in pls.items():
                new[name] = [dict(t, **{k: v for k, v in (out.get(t["path"]) or {}).items()
                                        if k in ("path", "ext", "size", "bitrate", "sample_rate", "length")})
                             for t in ts]
            if bad:
                QMessageBox.warning(self, "DJ copies", f"{len(bad)} song(s) got no DJ copy - their own file is used:\n\n"
                                    + "\n".join(bad[:8]))
            then(new)

        if not need:
            done(work(lambda *a: None, lambda: False), None, False)
            return
        self.busy_work("DJ copies", "Making DJ copies...", len(need), work, done)

    # ------------------------------------------------------------ export a playlist as a folder of files
    def export_folder(self, name, tracks):
        tracks = [t for t in tracks if Path(t["path"]).exists()]
        if not tracks:
            return
        from PySide6.QtWidgets import QFileDialog
        d = QDialog(self)
        d.setWindowTitle("Export as folder")
        d.resize(560, 280)
        v = QVBoxLayout(d)
        v.setSpacing(10)
        v.addWidget(label(f"Export \u201c{name}\u201d", "title"))
        v.addWidget(label(f"Copies the {len(tracks)} songs into one folder, in playlist order, with a playlist file "
                          "inside - for a USB stick, a car, a friend or another app. Your music folder isn't changed.",
                          "subtitle", wrap=True))
        where = {"v": str(Path.home() / "Desktop" if (Path.home() / "Desktop").is_dir() else Path.home())}
        lw = label(where["v"], "small")
        b_where = button("Choose...", w=100, h=30)

        def pick():
            f = QFileDialog.getExistingDirectory(d, "Where should the folder go?", where["v"])
            if f:
                where["v"] = f
                lw.setText(f)
        b_where.clicked.connect(pick)
        v.addWidget(field("Where", hbox(lw, "stretch", b_where)))
        fmt = combo(["The files as they are (a FLAC stays FLAC)", "MP3 320 - plays everywhere (USB, car, older CDJs)"])
        v.addWidget(field("Files", fmt))
        num = QCheckBox("Number the files in playlist order (01 Artist - Title)")
        num.setChecked(True)
        v.addWidget(num)
        v.addStretch(1)
        ok, cancel = button("Export", "primary", 110, 34), button("Cancel", w=90, h=34)
        v.addLayout(hbox("stretch", cancel, ok))
        ok.clicked.connect(d.accept)
        cancel.clicked.connect(d.reject)
        if d.exec() != QDialog.Accepted:
            return
        mp3, numbered = fmt.currentIndex() == 1, num.isChecked()
        out_dir = Path(where["v"]) / A.clean(name, "Playlist")
        if out_dir.exists():
            out_dir = A._free_name(out_dir)
        mf, ff = self.win.mf, self.win.ffmpeg
        pad = 3 if len(tracks) > 99 else 2

        def work(rep, stop):
            out_dir.mkdir(parents=True)
            lines, bad = ["#EXTM3U"], []
            for i, t in enumerate(tracks, 1):
                if stop():
                    break
                rep(i, f"{i} of {len(tracks)}: {Path(t['path']).name}")
                src = t["path"]
                ext = ".mp3" if mp3 else Path(src).suffix.lower()
                base = A.clean(f"{t.get('artist')} - {t.get('title')}" if t.get("artist") and t.get("title")
                               else Path(src).stem, f"Song {i}")
                fn = (f"{i:0{pad}d} " if numbered else "") + base + ext
                dest = out_dir / fn
                try:
                    if mp3 and Path(src).suffix.lower() != ".mp3":
                        dj = mf.dj_of(src) if mf.in_archive(src) else None
                        if dj and Path(dj).exists() and Path(dj).suffix.lower() == ".mp3":
                            shutil.copy2(dj, dest)
                        else:
                            A.to_mp3(src, dest, ff)
                    else:
                        shutil.copy2(src, dest)
                except Exception as e:  # noqa: BLE001
                    bad.append(f"{Path(src).name}: {str(e)[:100]}")
                    continue
                lines.append(f"#EXTINF:{int(t.get('length') or 0)},{t.get('artist', '')} - {t.get('title') or base}")
                lines.append(fn)
            (out_dir / (A.clean(name, "Playlist") + ".m3u8")).write_text("\n".join(lines) + "\n", "utf-8")
            return bad

        def done(bad, err, stopped):
            if err:
                QMessageBox.warning(self, "Export", f"Could not export: {err}")
                return
            if bad:
                QMessageBox.warning(self, "Export", f"{len(bad)} song(s) were left out:\n\n" + "\n".join(bad[:8]))
            self.reveal(str(out_dir))
        self.busy_work("Export as folder", "Copying...", len(tracks), work, done)

    # ------------------------------------------------------------ rbxport
    def rbxport_app(self, then):
        """then(path of the rbxport app) - installs it first (one click) when it isn't there."""
        app = rbxport.find_app(self.win.prefs.get("Rbxport") or "")
        if app:
            self.win.prefs["Rbxport"] = app
            then(app)
            return
        if not (IS_MAC or sys.platform == "win32"):
            QMessageBox.information(self, "rbxport", "Install rbxport from rbxport.com, then try again.")
            return
        b = QMessageBox.question(
            self, "rbxport",
            "rbxport isn't installed yet.\n\nIt's a free app that analyses your songs (BPM, beat grid, key) and "
            "writes USB sticks for Pioneer CDJs - no rekordbox needed. It's its own app, made by its own developer "
            "(rbxport.com).\n\nDownload and install it now?", QMessageBox.Yes | QMessageBox.No)
        if b != QMessageBox.Yes:
            return

        def work(rep, stop):
            return rbxport.install(lambda d, t: rep(int(d / t * 100) if t else 0, f"Downloading rbxport... "
                                                                                    f"{d / 1048576:.0f} MB"))

        def done(app, err, stopped):
            if err or not app:
                QMessageBox.warning(self, "rbxport", f"Could not install rbxport: {err}\n\nYou can get it from rbxport.com.")
                return
            self.win.prefs["Rbxport"] = app
            self.win.save_settings()
            then(app)
        self.busy_work("rbxport", "Downloading rbxport...", 100, work, done)

    def send_to_rbxport(self, name, tracks, pid=""):
        tracks = [t for t in tracks if Path(t["path"]).exists()]
        if not tracks:
            return
        self.rbxport_app(lambda app: self._send_rbx(app, name, tracks, pid))

    def _send_rbx(self, app, name, tracks, pid):
        mf = self.win.mf
        if not IS_MAC:          # rbxport can only be driven from outside on a Mac: hand over the folder
            def go(pls):
                rbxport.open_app(app)
                self.win.open_folder(str(mf.dj))
                QMessageBox.information(
                    self, "rbxport",
                    f"The DJ copies of \u201c{name}\u201d are in the folder that just opened ({mf.dj}).\n\n"
                    "In rbxport: drag that 'DJ copies' folder onto Playlists. rbxport imports and analyses the songs - songs "
                    "it already has aren't added twice.")
            self.with_dj_copies({name: tracks}, go)
            return

        def ask(devs, err):
            d = QDialog(self)
            d.setWindowTitle("Send to rbxport")
            d.resize(540, 260)
            v = QVBoxLayout(d)
            v.setSpacing(10)
            v.addWidget(label(f"Send \u201c{name}\u201d to rbxport", "title"))
            v.addWidget(label(f"{len(tracks)} songs. rbxport gets their DJ copies (MP3 320, made once), analyses the "
                              "new ones (BPM, grid, key) and makes the playlist - or updates it, if you sent it before. "
                              "Quit rekordbox first: rbxport can't change the library while it's open.",
                              "subtitle", wrap=True))
            opts = ["Only add the playlist to rbxport"] + [f"Add it and write it to the USB stick \u201c{x}\u201d"
                                                           for x in (devs or [])]
            what = combo(opts)
            v.addWidget(field("What", what))
            if err:
                v.addWidget(label(f"(Couldn't ask rbxport for USB sticks: {err})", "small", wrap=True))
            v.addStretch(1)
            ok, cancel = button("Send", "primary", 100, 34), button("Cancel", w=90, h=34)
            v.addLayout(hbox("stretch", cancel, ok))
            ok.clicked.connect(d.accept)
            cancel.clicked.connect(d.reject)
            if d.exec() != QDialog.Accepted:
                return
            dev = (devs or [])[what.currentIndex() - 1] if what.currentIndex() > 0 else ""
            self.with_dj_copies({name: tracks}, lambda pls: self._rbx_go(name, tracks, pls[name], pid, dev))

        def list_devs(rep, stop):
            return rbxport.devices()
        self.busy_work("rbxport", "Opening rbxport...", 0, list_devs,
                       lambda res, err, stopped: None if stopped else ask(res or [], err))

    def _rbx_go(self, name, masters, dj_tracks, pid, device):
        mf = self.win.mf
        pairs = list(zip([t["path"] for t in masters], [t["path"] for t in dj_tracks]))
        ids = dict(self.win.prefs.get("RbxPlaylists") or {})
        old = ids.get(pid, "") if pid else ""

        def work(rep, stop):
            # DJ copies outside the music folder (your old files): fine when rbxport has them already;
            # otherwise a copy goes into 'DJ copies', so only that one folder is ever imported
            outside = [d for _, d in pairs if not mf.in_root(d)]
            lacking = set(rbxport.missing(outside)) if outside else set()
            paths = []
            for m, d in pairs:
                paths.append(mf.own_dj_copy(m, d) if d in lacking else d)
            paths = list(dict.fromkeys(paths))
            return rbxport.send_playlist(name, paths, [str(mf.dj)], old, device)

        def done(new_id, err, stopped):
            if err:
                QMessageBox.warning(self, "rbxport", f"rbxport didn't take the playlist:\n\n{err}")
                return
            if pid and new_id:
                ids[pid] = new_id
                self.win.prefs["RbxPlaylists"] = ids
                self.win.save_settings()
            self.listen.toast(f"\u201c{name}\u201d is in rbxport" + (f" and on {device}" if device else ""))
        self.busy_work("rbxport", "rbxport is importing and analysing the songs..." +
                       (f"\nThen it writes the USB stick {device}." if device else ""), 0, work, done)

    # ------------------------------------------------------------ songs you already have elsewhere
    def other_tracks(self):
        mf = self.win.mf
        return [t for t in self.all if not mf.in_root(t["path"])]

    def bring_in_dialog(self):
        mf = self.win.mf
        mf.learn(self.all)
        others = self.other_tracks()
        todo, have, size = mf.bring_in_plan(others)
        if not todo and not have:
            QMessageBox.information(self, "Music folder", "There's no music outside the music folder in your Library.\n\n"
                                    "Add the folders where your music is under Music folder > Other folders shown in "
                                    "the Library, then try again.")
            return
        free = mf.space()
        text = (f"{len(todo)} song(s), {gb(size)}, get copied into your music folder ({mf.archive}), sorted by artist "
                f"and album - the best copy of each song.")
        if have:
            text += f" {len(have)} are already there as good or better."
        text += ("\n\nYour original files stay where they are. rekordbox and other DJ apps keep using them (they count "
                 "as the songs' DJ copies, so your cue points stay).\n\nFree space there: " + gb(free))
        if size > free * 0.95:
            QMessageBox.warning(self, "Music folder", text + "\n\nThat's not enough room. Free up some space or move the "
                                "music folder to a bigger drive (Music folder > Change where it is...).")
            return
        d = QMessageBox(QMessageBox.Question, "Copy your music in?", text, QMessageBox.Cancel, self)
        go = d.addButton("Copy into the music folder", QMessageBox.AcceptRole)
        only = QCheckBox("Then show only the music folder in the Library (no doubles)")
        only.setChecked(True)
        d.setCheckBox(only)
        d.exec()
        if d.clickedButton() is not go:
            return
        hide_others = only.isChecked()

        def work(rep, stop):
            return mf.bring_in(todo, have, lambda i, n: rep(i, f"Copying {i} of {n}..."), stop)

        def done(moved, err, stopped):
            if err:
                QMessageBox.warning(self, "Music folder", f"Copying stopped: {err}")
            for src, dest in moved or []:
                self.path_moved(src, dest)
            if hide_others and not stopped and not err:
                self.win.prefs["LibraryFolders"] = []
            self.win.save_settings()
            self.rescan(force=True)
            n = len(moved or [])
            QMessageBox.information(self, "Music folder",
                                    f"Done - {n} song(s) are in your music folder." +
                                    ("\n\nWhen you're happy with it, Music folder > Clean up the old folders moves the "
                                     "originals to the Trash." if n else ""))
        self.busy_work("Music folder", "Copying your music in...", len(todo) + len(have), work, done)

    def bring_in_folder(self, folder):
        """Downloaded > Add to Library: copy a downloaded folder's songs into the music folder."""
        mf = self.win.mf
        files = [f for f in Path(folder).rglob("*") if f.suffix.lower() in L.AUDIO_EXTS and not f.name.startswith(".")]
        if not files:
            QMessageBox.information(self, "Add to Library", "There are no songs in that folder (any more).")
            return
        if not self.win.music_folder_ready(None):
            QMessageBox.warning(self, "Add to Library", f"Your music folder isn't there ({mf.root}).")
            return
        mf.learn(self.all)
        tracks = [t for t in (L.read_track(f) for f in files) if t]
        todo, have, size = mf.bring_in_plan(tracks)
        text = (f"{len(todo)} song(s), {gb(size)}, get copied into your music folder, sorted by artist and album."
                + (f" {len(have)} are already there as good or better." if have else "")
                + "\n\nThe downloaded folder stays where it is.")
        if QMessageBox.question(self, "Add to Library", text, QMessageBox.Ok | QMessageBox.Cancel) != QMessageBox.Ok:
            return

        def work(rep, stop):
            return mf.bring_in(todo, have, lambda i, n: rep(i, f"Copying {i} of {n}..."), stop)

        def done(moved, err, stopped):
            if err:
                QMessageBox.warning(self, "Add to Library", f"Copying stopped: {err}")
            self.rescan(force=True)
            self.listen.toast(f"{len(moved or [])} song(s) added to your Library")
        self.busy_work("Add to Library", "Copying the songs in...", len(todo) + len(have), work, done)

    def cleanup_dialog(self):
        mf = self.win.mf
        old = mf.old_copies()
        if not old:
            return
        b = QMessageBox.warning(
            self, "Clean up the old folders",
            f"Move {len(old)} original file(s) to the Trash?\n\nThey're the files you had before, now copied into your "
            "music folder. rekordbox and other DJ apps use them: after this they show those songs as missing, and the "
            "next export makes new DJ copies from the music folder - cue points and beat grids you set on the old files "
            "aren't carried over.\n\nThey go to the Trash, so you can still put them back.",
            QMessageBox.Yes | QMessageBox.Cancel, QMessageBox.Cancel)
        if b != QMessageBox.Yes:
            return

        def work(rep, stop):
            n = 0
            for i, (master, orig) in enumerate(old, 1):
                if stop():
                    break
                rep(i)
                if mf.trash(orig):
                    mf.forget_dj(master)
                    n += 1
            return n

        def done(n, err, stopped):
            self.rescan(force=True)
            QMessageBox.information(self, "Clean up", f"{n or 0} file(s) moved to the Trash.")
        self.busy_work("Clean up", "Moving the old files to the Trash...", len(old), work, done)

    # ------------------------------------------------------------ duplicates in the music folder
    def duplicates_dialog(self):
        mf = self.win.mf
        groups = {}
        for t in self.music_tracks():
            k = A.song_key(t)
            if k:
                groups.setdefault(k, []).append(t)
        dups = [sorted(ts, key=A.rank, reverse=True) for ts in groups.values() if len(ts) > 1]
        if not dups:
            QMessageBox.information(self, "Duplicates", "No duplicates in your music folder - one copy of every song.")
            return
        lines = []
        for ts in dups[:12]:
            best = ts[0]
            lines.append(f"{best.get('artist')} - {best.get('title')}: keep {L.quality_text(best)}, remove "
                         + ", ".join(L.quality_text(t) for t in ts[1:]))
        extra = len(dups) - 12
        b = QMessageBox.question(
            self, "Duplicates",
            f"{len(dups)} song(s) are in your music folder more than once:\n\n" + "\n".join(lines)
            + (f"\n... and {extra} more" if extra > 0 else "")
            + "\n\nKeep the best copy of each and move the others to the Trash? Playlists switch to the copy that's kept.",
            QMessageBox.Yes | QMessageBox.Cancel)
        if b != QMessageBox.Yes:
            return
        for ts in dups:
            best = ts[0]
            for t in ts[1:]:
                dj = mf.dj_of(t["path"])
                if mf.trash(t["path"]):
                    self.path_moved(t["path"], best["path"])
                    if dj and not mf.dj_of(best["path"]):
                        mf.set_dj(best["path"], dj)
                    mf.forget_dj(t["path"])
        mf.keys = {}
        self.rescan(force=True)

    # ------------------------------------------------------------ upgrade low-quality songs
    def upgrade_dialog(self):
        low = [t for t in self.music_tracks() if A.is_low(t) and t.get("title")]
        if not low:
            QMessageBox.information(self, "Upgrade", "Every song in your music folder is 256 kbps or better already.")
            return
        b = QMessageBox.question(
            self, "Upgrade low-quality songs",
            f"{len(low)} song(s) in your music folder are under 256 kbps (mostly YouTube downloads).\n\n"
            "The app looks for each one on Soulseek (FLAC / 320 kbps). When it finds a better file, that one replaces "
            "the file in your music folder (the old one goes to the Trash). DJ copies stay as they are, so cue points "
            "in rekordbox / rbxport are kept.\n\nIt runs on the Download page - you can untick songs there first.",
            QMessageBox.Yes | QMessageBox.Cancel)
        if b == QMessageBox.Yes:
            self.win.start_upgrade(low)
