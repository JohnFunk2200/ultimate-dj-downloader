"""Convert page: local files -> another format with ffmpeg."""

import re
from collections import deque
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import QAbstractItemView, QFileDialog, QGridLayout, QListWidget, QListWidgetItem, QVBoxLayout, QWidget

from . import tools
from .options import CV_BITRATES, CV_FORMATS, CV_QUALITIES, CV_RESOLUTIONS, MEDIA_FILTER
from .paths import downloads_dir
from .widgets import (ElidedLabel, LogView, button, card, check, combo, field, hbox, label, line_edit, progress,
                      set_progress, set_status)


def audio_codec_args(codec, br):
    return {
        "mp3": ["-c:a", "libmp3lame", "-b:a", br] if br else ["-c:a", "libmp3lame", "-q:a", "0"],
        "aac": ["-c:a", "aac", "-b:a", br or "256k"],
        "opus": ["-c:a", "libopus", "-b:a", br or "192k"],
        "vorbis": ["-c:a", "libvorbis", "-b:a", br] if br else ["-c:a", "libvorbis", "-q:a", "8"],
        "flac": ["-c:a", "flac"], "wav": ["-c:a", "pcm_s16le"], "alac": ["-c:a", "alac"],
        "aiff": ["-c:a", "pcm_s16be", "-write_id3v2", "1"],
    }.get(codec, [])


class FileList(QListWidget):
    def __init__(self):
        super().__init__()
        self.setObjectName("files")
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.setUniformItemSizes(True)

    def paths(self):
        return [self.item(i).data(Qt.UserRole) for i in range(self.count())]


class ConvertPage(QWidget):
    def __init__(self, win):
        super().__init__()
        self.win = win
        self.setAcceptDrops(True)
        v = QVBoxLayout(self)
        v.setContentsMargins(24, 16, 24, 16)
        v.setSpacing(0)
        v.addWidget(label("Convert", "title"))
        v.addSpacing(4)
        v.addWidget(ElidedLabel("Convert video and audio files on your computer to another format with ffmpeg.", "subtitle"))
        v.addSpacing(12)

        fc, fl = card("Files")
        fl.itemAt(0).widget().setText("FILES   -   drag and drop video or audio files here")
        self.files = FileList()
        self.files.setMinimumHeight(130)
        self.btn_add, self.btn_remove, self.btn_clear = (button("Add files...", "primary", 124, 32),
                                                          button("Remove", w=124, h=32), button("Clear", w=124, h=32))
        self.count = label("0 files", "small")
        self.count.setAlignment(Qt.AlignCenter)
        side = QVBoxLayout()
        side.setSpacing(6)
        for w in (self.btn_add, self.btn_remove, self.btn_clear, self.count):
            side.addWidget(w)
        side.addStretch(1)
        fl.addLayout(hbox(self.files, side, spacing=12))
        v.addWidget(fc)
        v.addSpacing(12)

        oc, ol = card("Output")
        g = QGridLayout()
        g.setHorizontalSpacing(24)
        g.setVerticalSpacing(10)
        g.setColumnStretch(0, 1)
        g.setColumnStretch(1, 1)
        self.fmt, self.q, self.res, self.br = combo(CV_FORMATS), combo(CV_QUALITIES), combo(CV_RESOLUTIONS), combo(CV_BITRATES)
        self.q.setCurrentIndex(1)
        self.br.setCurrentIndex(3)
        g.addWidget(field("Format", self.fmt), 0, 0)
        g.addWidget(field("Quality", self.q), 0, 1)
        g.addWidget(field("Resolution", self.res), 1, 0)
        g.addWidget(field("Audio bitrate", self.br), 1, 1)
        self.copy = check("Fast: only change the container (no re-encode)")
        self.same = check("Save next to the original files", True)
        g.addWidget(self.copy, 2, 0)
        g.addWidget(self.same, 2, 1)
        ol.addLayout(g)
        self.dir = line_edit(downloads_dir())
        self.btn_browse = button("Browse...", w=104, h=30)
        lb = label("Save to", "semi")
        lb.setFixedWidth(64)
        ol.addLayout(hbox(lb, self.dir, self.btn_browse))
        v.addWidget(oc)
        v.addSpacing(14)

        self.btn_go, self.btn_cancel, self.btn_open = (button("Convert", "primary", 150, 40), button("Cancel", w=96, h=40),
                                                       button("Open folder", w=110, h=40))
        self.btn_cancel.setEnabled(False)
        self.status = ElidedLabel("Add files to convert", "status")
        self.bar = progress()
        sv = QVBoxLayout()
        sv.setSpacing(8)
        sv.setContentsMargins(10, 0, 0, 0)
        sv.addWidget(self.status)
        sv.addWidget(self.bar)
        v.addLayout(hbox(self.btn_go, self.btn_cancel, self.btn_open, sv))
        v.addSpacing(14)
        lc, ll = card(margins=(12, 10, 6, 10))
        self.log = LogView(win.file_sink)
        ll.addWidget(self.log)
        v.addWidget(lc, 1)

        self.copy.setToolTip("Copies the streams as-is into the new container. Very fast, but only works when the "
                             "codecs fit the target format.")
        self.btn_add.clicked.connect(self.add_dialog)
        self.btn_remove.clicked.connect(self.remove_selected)
        self.btn_clear.clicked.connect(lambda: (self.files.clear(), self.update_count()))
        for key in (Qt.Key_Delete, Qt.Key_Backspace):
            sc = QShortcut(QKeySequence(key), self.files, activated=self.remove_selected)
            sc.setContext(Qt.WidgetShortcut)
        self.btn_browse.clicked.connect(lambda: win.select_folder(self.dir))
        self.btn_go.clicked.connect(self.start)
        self.btn_cancel.clicked.connect(lambda: win.cancel_for(self))
        self.btn_open.clicked.connect(self.open_output)
        self.fmt.currentIndexChanged.connect(self.update_controls)
        self.copy.toggled.connect(self.update_controls)
        self.same.toggled.connect(self.update_controls)
        self.queue, self.index, self.total, self.done_n, self.failed = deque(), 0, 0, 0, 0
        self.cur_in = self.cur_out = None
        self.cur_dur = 0.0

    # ------------------------------------------------------------ files
    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        self.add_files([u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()])

    def add_files(self, paths):
        have = set(self.files.paths())
        for p in paths:
            if Path(p).is_file() and p not in have:
                pp = Path(p)
                it = QListWidgetItem(f"{pp.name}     {pp.parent}")
                it.setData(Qt.UserRole, str(pp))
                it.setToolTip(str(pp))
                self.files.addItem(it)
                have.add(p)
        self.update_count()

    def add_dialog(self):
        names, _ = QFileDialog.getOpenFileNames(self, "Choose files to convert", "", MEDIA_FILTER)
        self.add_files(names)

    def remove_selected(self):
        for it in self.files.selectedItems():
            self.files.takeItem(self.files.row(it))
        self.update_count()

    def update_count(self):
        n = self.files.count()
        self.count.setText("1 file" if n == 1 else f"{n} files")
        if not self.win.busy:
            set_status(self.status, f"Ready to convert {self.count.text()}" if n else "Add files to convert", "muted")

    def update_controls(self, *_):
        spec = CV_FORMATS[self.fmt.currentText()]
        copy = self.copy.isChecked() and spec["kind"] != "gif"
        self.copy.setEnabled(spec["kind"] != "gif")
        self.q.setEnabled(not copy and spec["kind"] != "audio")
        self.res.setEnabled(not copy and spec["kind"] != "audio")
        self.br.setEnabled(not copy and spec["kind"] != "gif" and spec.get("a") not in ("flac", "wav", "alac", "aiff"))
        self.dir.setReadOnly(self.same.isChecked())
        self.btn_browse.setEnabled(not self.same.isChecked())

    def open_output(self):
        if self.same.isChecked():
            p = str(Path(self.cur_out).parent) if self.cur_out else (str(Path(self.files.paths()[0]).parent) if self.files.count() else None)
            self.win.open_folder(p)
        else:
            self.win.open_folder(self.dir.text().strip())

    # ------------------------------------------------------------ ffmpeg
    def convert_args(self, spec):
        q = CV_QUALITIES[self.q.currentText()]
        res = CV_RESOLUTIONS[self.res.currentText()]
        br = CV_BITRATES[self.br.currentText()]
        extra = list(spec.get("extra", []))
        if spec["kind"] == "gif":
            fps = (15, 12, 10)[q]
            hh = res or 480
            return ["-vf", f"fps={fps},scale=-2:'min({hh},ih)':flags=lanczos,split[a][b];[a]palettegen=stats_mode=diff[p];"
                           "[b][p]paletteuse=dither=bayer", "-loop", "0", "-an"]
        if self.copy.isChecked():
            return ["-vn", "-c:a", "copy"] if spec["kind"] == "audio" else ["-c", "copy"] + extra
        if spec["kind"] == "audio":
            return ["-vn"] + audio_codec_args(spec["a"], br)
        a = []
        if spec["v"] == "x264":
            a += ["-c:v", "libx264", "-preset", "medium", "-crf", str((18, 23, 28)[q]), "-pix_fmt", "yuv420p"]
        elif spec["v"] == "vp9":
            a += ["-c:v", "libvpx-vp9", "-b:v", "0", "-crf", str((24, 32, 38)[q]), "-row-mt", "1", "-deadline", "good", "-cpu-used", "3"]
        elif spec["v"] == "mpeg4":
            a += ["-c:v", "mpeg4", "-q:v", str((2, 4, 7)[q])]
        if res:
            a += ["-vf", f"scale=-2:'min({res},ih)'"]
        return a + audio_codec_args(spec["a"], br) + extra

    def duration(self, path):
        probe = self.win.ffprobe
        if not probe:
            return 0.0
        rc, out = tools.run_quiet([probe, "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", path], 30)
        try:
            return float(out.strip().splitlines()[0]) if rc == 0 and out.strip() else 0.0
        except ValueError:
            return 0.0

    @staticmethod
    def output_path(src, d, ext):
        base = Path(src).stem
        p = Path(d) / f"{base}.{ext}"
        n = 1
        while p.exists() or str(p) == src:
            p = Path(d) / f"{base}{' (converted)' if n == 1 else f' (converted {n})'}.{ext}"
            n += 1
        return str(p)

    def start(self):
        w = self.win
        if not self.files.count():
            set_status(self.status, "Add some files first", "warn")
            return
        if w.busy:
            w.enqueue(self, self.start, "conversion")
            return
        w.begin_job(self)
        self.queue = deque(self.files.paths())
        self.total, self.index, self.failed, self.done_n = len(self.queue), 0, 0, 0
        w.cancelled = False
        self.log.clear()
        w.start_run_log()
        set_progress(self.bar, 0)
        w.set_busy(True)
        self.next()

    def next(self):
        w = self.win
        if w.cancelled or not self.queue:
            self.complete()
            return
        src = self.queue.popleft()
        self.index += 1
        self.cur_in = src
        spec = CV_FORMATS[self.fmt.currentText()]
        d = str(Path(src).parent) if self.same.isChecked() else w.safe_dir(self.dir.text())
        out = self.cur_out = self.output_path(src, d, spec["ext"])
        self.cur_dur = self.duration(src)
        a = (["-hide_banner", "-nostdin", "-loglevel", "error", "-y", "-i", src] + self.convert_args(spec)
             + ["-progress", "pipe:1", "-nostats", out])
        self.log.add(f"> [{self.index}/{self.total}] {Path(src).name}  ->  {Path(out).name}", "Accent")
        w.start_tool(w.ffmpeg, a, self.on_line, self.on_exit)

    def on_line(self, line, src, _):
        if src == "out":
            m = re.match(r"^out_time_us=(\d+)", line)
            if m:
                sec = int(m.group(1)) / 1e6
                head = f"File {self.index} of {self.total}  |  "
                name = Path(self.cur_in).name
                if self.cur_dur > 0:
                    pct = min(100.0, sec / self.cur_dur * 100)
                    set_progress(self.bar, ((self.index - 1) + pct / 100) / self.total * 100)
                    set_status(self.status, f"{head}{pct:.0f}%  |  {name}")
                else:
                    set_status(self.status, f"{head}{sec:.0f}s processed  |  {name}")
            return
        if line.strip():
            self.log.add(line, "Danger")

    def on_exit(self, code, _):
        if self.win.cancelled or code != 0:
            if not self.win.cancelled:
                self.failed += 1
                self.log.add(f"    failed (exit code {code})", "Danger")
            try:
                Path(self.cur_out).unlink(missing_ok=True)
            except OSError:
                pass
        else:
            self.done_n += 1
            self.log.add(f"    done: {self.cur_out}", "Success")
        self.next()

    def complete(self):
        w = self.win
        w.set_busy(False)
        if w.cancelled:
            set_status(self.status, f"Cancelled ({self.done_n} of {self.total} converted)", "warn")
            set_progress(self.bar, 0)
        elif self.failed:
            set_status(self.status, f"{self.done_n} converted, {self.failed} failed - see log", "error")
            set_progress(self.bar, 100, "error")
        else:
            set_status(self.status, f"Done - {self.done_n} file(s) converted", "success")
            set_progress(self.bar, 100, "success")
        name = f"convert - {Path(self.cur_in).stem}" if self.total == 1 else f"convert - {self.total} files"
        w.save_run_log(name, ["yt-dlp GUI conversion log", f"Date:     {w.run_start:%Y-%m-%d %H:%M:%S}",
                              f"Finished: {datetime.now():%Y-%m-%d %H:%M:%S}", f"Format:   {self.fmt.currentText()}",
                              f"Result:   {self.status.text()}"])
        w.log_saved(self.log)
