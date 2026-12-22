"""Dialogs: paste a link, search for a song, first-run tool setup, tools & updates, Soulseek login."""

import uuid

from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QDialog, QGridLayout, QMessageBox, QVBoxLayout

from . import tools
from .paths import TOOLS_DIR
from .runner import in_thread
from .services import fmt_diff, fmt_dur, fmt_quality, search_args, search_query, to_float, youtube_search_url, yt_block
from .theme import C
from .widgets import ElidedLabel, Table, button, hbox, label, line_edit, progress, set_progress, set_status

PRINT_FMT = "%(id)s\t%(title)s\t%(channel,uploader,artist|)s\t%(duration|0)s\t%(webpage_url,url)s\t%(acodec|)s\t%(abr|0)s"


def _dialog(parent, title, w, h):
    d = QDialog(parent)
    d.setWindowTitle(title)
    d.setModal(True)
    d.resize(w, h)
    d.setWindowFlag(Qt.WindowContextHelpButtonHint, False)
    return d


def ask_link(parent, title, prompt, initial=""):
    d = _dialog(parent, title, 580, 170)
    v = QVBoxLayout(d)
    v.setContentsMargins(20, 16, 20, 16)
    v.setSpacing(10)
    v.addWidget(label(prompt, "subtitle", wrap=True))
    tb = line_edit(initial)
    v.addWidget(tb)
    ok, cancel = button("Use this link", "primary", 128, 36), button("Cancel", w=88, h=36)
    ok.setDefault(True)
    ok.clicked.connect(d.accept)
    cancel.clicked.connect(d.reject)
    v.addStretch(1)
    v.addLayout(hbox("stretch", ok, cancel))
    QTimer.singleShot(0, lambda: (tb.setFocus(), tb.selectAll()))
    tb.returnPressed.connect(d.accept)
    r = d.exec()
    text = tb.text().strip()
    return text if r == QDialog.Accepted and text else None


class SearchDialog(QDialog):
    """YouTube Music + YouTube results with a length comparison. result: a dict, 'paste' or None."""

    def __init__(self, app, ctx, tr):
        super().__init__(app)
        self.app, self.ctx, self.tr = app, ctx, tr
        self.result_value = None
        self.jobs, self.rows, self.seen = [], {}, set()
        self.running, self.gen, self.closed = 0, "", False
        self.setWindowTitle("Find a source")
        self.resize(860, 560)
        v = QVBoxLayout(self)
        v.setContentsMargins(20, 14, 20, 16)
        v.setSpacing(8)
        v.addWidget(label("Find a source for", "field"))
        want = f"{tr.artist} - {tr.title}" + (f"   ({fmt_dur(tr.dur)})" if tr.dur else "")
        v.addWidget(ElidedLabel(want, "semi"))
        self.query = line_edit(search_query(tr))
        go, web = button("Search", "primary", 100, 30), button("In browser", w=124, h=30)
        v.addLayout(hbox(self.query, go, web))
        self.table = Table([("Title", 290), ("Channel", 150), ("Length", 58), ("Difference", 92),
                            ("Quality", 104), ("Found on", 100)])
        self.table.setSelectionMode(Table.SingleSelection)
        v.addWidget(self.table, 1)
        self.status = ElidedLabel("", "status")
        v.addWidget(self.status)
        paste, use, cancel = button("Paste a link instead...", w=180, h=36), button("Use selected", "primary", 128, 36), button("Cancel", w=84, h=36)
        v.addLayout(hbox(paste, "stretch", use, cancel))
        go.clicked.connect(self.search)
        self.query.returnPressed.connect(self.search)
        web.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(youtube_search_url(self.query.text()))))
        paste.clicked.connect(self._paste)
        use.clicked.connect(self._pick)
        self.table.doubleClicked.connect(lambda *_: self._pick())
        cancel.clicked.connect(self.reject)
        self.results = []   # sorted list of dicts (same order as table rows)
        QTimer.singleShot(0, self.search)

    def _paste(self):
        self.result_value = "paste"
        self.accept()

    def _pick(self):
        rows = self.table.selected_rows()
        if rows:
            self.result_value = self.results[rows[0]]
            self.accept()

    def done(self, r):
        self.closed = True
        for j in self.jobs:
            j.stop()
        super().done(r)

    def search(self):
        for j in self.jobs:
            j.stop()
        self.jobs, self.rows, self.seen, self.results = [], {}, set(), []
        self.block = ""
        self.running = 0
        self.table.setRowCount(0)
        q = self.query.text().strip()
        if not q:
            return
        set_status(self.status, "Searching YouTube Music and YouTube...", "muted")
        self.gen = uuid.uuid4().hex
        sel = self.app.audio_sel(self.ctx)
        specs = [("YouTube Music", ["--no-warnings", "--color", "never", "--ignore-errors", "-f", sel, "--print", PRINT_FMT]
                  + search_args(q, "ytm", 8)),
                 ("YouTube", ["--no-warnings", "--color", "never", "--flat-playlist", "--print", PRINT_FMT]
                  + search_args(q, "yt", 12))]
        for lab, args in specs:
            self.running += 1
            self.jobs.append(self.app.runner.start(self.app.ytdlp, args, self._on_line, self._on_exit,
                                                   {"label": lab, "gen": self.gen}))

    def _on_line(self, line, src, st):
        if self.closed or st["gen"] != self.gen:
            return
        if src != "out" and line.startswith("ERROR") and yt_block(line):
            st["block"] = yt_block(line)
        p = line.split("\t")
        if src != "out" or len(p) < 5 or p[0] in self.seen:
            return
        self.seen.add(p[0])
        dur, want = to_float(p[3]), to_float(self.tr.dur)
        diff_color = "Muted"
        if dur > 0 and want > 0:
            a = abs(dur - want)
            diff_color = "Success" if a <= 3 else ("Warn" if a <= 15 else "Danger")
        q = fmt_quality(p[5], p[6]) if len(p) >= 7 else ""
        if not q and st["label"] == "YouTube":
            q = "..."
        score = abs(dur - want) if dur > 0 and want > 0 else 5000
        if st["label"] != "YouTube Music":
            score += 0.5
        res = {"id": p[0], "url": p[4], "title": p[1], "channel": p[2], "dur": dur, "score": score, "q": q,
               "source": st["label"], "diff_color": diff_color}
        pos = 0
        while pos < len(self.results) and self.results[pos]["score"] <= score:
            pos += 1
        self.results.insert(pos, res)
        self.rows[p[0]] = res
        self.table.insertRow(pos)
        self._render(pos, res)

    def _render(self, row, r):
        self.table.set_row(row, [r["title"], r["channel"], fmt_dur(r["dur"]), fmt_diff(self.tr.dur, r["dur"]), r["q"], r["source"]],
                           ["Text", "Sub", "Sub", r["diff_color"], "Text", "Muted"])

    def _on_exit(self, code, st):
        if self.closed or st["gen"] != self.gen:
            return
        if st.get("block") and st["label"] != "YouTube":
            self.block = st["block"]
        if st["label"] == "YouTube":
            # the quick YouTube list has no audio info - look it up for those rows afterwards
            ids = [k for k, r in self.rows.items() if r["source"] == "YouTube"]
            if ids:
                self.running += 1
                args = ["--no-warnings", "--color", "never", "--ignore-errors", "-f", self.app.audio_sel(self.ctx),
                        "--print", "%(id)s\t%(acodec|)s\t%(abr|0)s"] + [f"https://www.youtube.com/watch?v={i}" for i in ids]
                self.jobs.append(self.app.runner.start(self.app.ytdlp, args, self._on_quality, self._on_exit,
                                                       {"label": "quality", "gen": self.gen}))
                set_status(self.status, f"{len(self.results)} result(s) - reading the audio quality of the YouTube results...", "muted")
        self.running -= 1
        if self.running <= 0:
            n = len(self.results)
            if n and getattr(self, "block", ""):
                set_status(self.status, f"{n} result(s) from the YouTube search list - {self.block}, so YouTube Music "
                                        "and the audio quality are missing.", "warn")
            elif n:
                set_status(self.status, f"{n} result(s) - green length = matches the original. Double-click one to use it.", "muted")
            else:
                set_status(self.status, "Nothing found. Try other words (e.g. just the title), 'In browser', "
                                        "or paste a link from another site.", "warn")

    def _on_quality(self, line, src, st):
        if self.closed or st["gen"] != self.gen:
            return
        if src != "out" and line.startswith("ERROR") and yt_block(line):
            st["block"] = yt_block(line)
        p = line.split("\t")
        if src == "out" and len(p) >= 3 and p[0] in self.rows:
            r = self.rows[p[0]]
            r["q"] = fmt_quality(p[1], p[2])
            row = self.results.index(r)
            self._render(row, r)


# ---------------------------------------------------------------- tools
NICE = {"yt-dlp": "yt-dlp (the downloader)", "ffmpeg": "ffmpeg (audio / video converter)", "deno": "deno (needed for YouTube)",
        "sockseek": "sockseek (Soulseek, optional)"}


def _mb(n):
    return f"{n / 1048576:.1f} MB"


class SetupDialog(QDialog):
    """First run: downloads whatever is missing. accepted = ready to go."""

    def __init__(self, parent, need):
        super().__init__(parent)
        self.need = list(need)
        self.setWindowTitle("Getting yt-dlp GUI ready")
        self.setModal(True)
        self.resize(520, 230)
        v = QVBoxLayout(self)
        v.setContentsMargins(24, 20, 24, 18)
        v.setSpacing(10)
        v.addWidget(label("One-time setup", "title"))
        v.addWidget(label("The app needs a few free helper programs. They are downloaded once "
                          "(about 150 MB) and kept up to date automatically.", "subtitle", wrap=True))
        self.status = ElidedLabel("", "status")
        self.bar = progress()
        v.addWidget(self.status)
        v.addWidget(self.bar)
        v.addStretch(1)
        self.retry, self.quit = button("Try again", "primary", 110, 34), button("Quit", w=80, h=34)
        self.retry.hide()
        v.addLayout(hbox("stretch", self.retry, self.quit))
        self.retry.clicked.connect(self.start)
        self.quit.clicked.connect(self.reject)
        QTimer.singleShot(0, self.start)

    def start(self):
        self.retry.hide()
        need = list(self.need)

        def work(report):
            for i, name in enumerate(need, 1):
                head = f"Step {i} of {len(need)}  |  "

                def prog(what, done, total, head=head, i=i):
                    pct = (done / total * 100) if total else 0
                    txt = f"{head}Downloading {what}  {_mb(done)}" + (f" of {_mb(total)}" if total else "") if done else f"{head}{what}..."
                    report((txt, ((i - 1) + pct / 100) / len(need) * 100))

                report((f"{head}Downloading {NICE[name]}...", (i - 1) / len(need) * 100))
                tools.INSTALLERS[name](prog)
                self.need.remove(name)
            return True

        in_thread(work, self._done, self._progress)

    def _progress(self, x):
        txt, pct = x
        set_status(self.status, txt, "normal")
        set_progress(self.bar, pct)

    def _done(self, ok, err):
        if err:
            set_status(self.status, f"Download failed: {err}", "error")
            set_progress(self.bar, 100, "error")
            self.status.setToolTip(str(err))
            self.retry.show()
            return
        set_progress(self.bar, 100, "success")
        self.accept()


class ToolsDialog(QDialog):
    def __init__(self, app):
        super().__init__(app)
        self.app = app
        self.setWindowTitle("Tools & updates")
        self.resize(620, 360)
        v = QVBoxLayout(self)
        v.setContentsMargins(24, 18, 24, 18)
        v.setSpacing(10)
        v.addWidget(label("Tools & updates", "title"))
        v.addWidget(label("yt-dlp is checked for updates every time the app starts. Websites change often - "
                          "when downloads suddenly fail, an update usually fixes it.", "subtitle", wrap=True))
        g = QGridLayout()
        g.setHorizontalSpacing(12)
        g.setVerticalSpacing(8)
        self.vers = {}
        self.btns = []
        actions = {"yt-dlp": ("Update now", self.update_ytdlp), "ffmpeg": ("Reinstall", lambda: self.reinstall("ffmpeg")),
                   "deno": ("Update", lambda: self.reinstall("deno")),
                   "sockseek": ("Install / update", lambda: self.reinstall("sockseek"))}
        for r, name in enumerate(("yt-dlp", "ffmpeg", "deno", "sockseek")):
            g.addWidget(label(NICE[name], "semi"), r, 0)
            self.vers[name] = label("...", "small")
            g.addWidget(self.vers[name], r, 1)
            b = button(actions[name][0], w=110, h=30)
            b.clicked.connect(actions[name][1])
            self.btns.append(b)
            g.addWidget(b, r, 2)
        g.setColumnStretch(1, 1)
        v.addLayout(g)
        self.status = ElidedLabel("", "status")
        self.bar = progress()
        v.addWidget(self.status)
        v.addWidget(self.bar)
        v.addStretch(1)
        self.back = button("Go back to the previous yt-dlp", w=230, h=32)
        folder, close = button("Open tools folder", w=150, h=32), button("Close", "primary", 90, 32)
        self.back.clicked.connect(self.rollback)
        folder.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(TOOLS_DIR))))
        close.clicked.connect(self.accept)
        self.btns.append(self.back)
        v.addLayout(hbox(self.back, folder, "stretch", close))
        self.refresh()

    def refresh(self):
        def work(_):
            return {n: tools.version(n) or "not installed" for n in ("yt-dlp", "ffmpeg", "deno", "sockseek")}

        def done(res, err):
            if res:
                for n, txt in res.items():
                    where = "" if not tools.find(n) or tools.find(n) == str(tools.managed(n)) else "  (your own install)"
                    self.vers[n].setText(txt + where)
            self.back.setEnabled(tools.has_backup() and not self.app.tools_locked())
        in_thread(work, done)

    def _busy_check(self):
        if self.app.tools_locked():
            set_status(self.status, "Wait until the current download / check has finished.", "warn")
            return True
        return False

    def _run(self, fn, start_text):
        if self._busy_check():
            return
        for b in self.btns:
            b.setEnabled(False)
        set_status(self.status, start_text, "normal")
        set_progress(self.bar, 0)

        def prog(x):
            what, d, t = x
            set_status(self.status, f"Downloading {what}  {_mb(d)}" + (f" of {_mb(t)}" if t else "") if d else f"{what}...", "normal")
            set_progress(self.bar, d / t * 100 if t else 0)

        def done(res, err):
            for b in self.btns:
                b.setEnabled(True)
            if err:
                set_status(self.status, f"Failed: {err}", "error")
                set_progress(self.bar, 100, "error")
            else:
                set_status(self.status, res, "success")
                set_progress(self.bar, 100, "success")
            self.refresh()
            self.app.refresh_tool_label()

        in_thread(lambda report: fn(lambda what, d, t: report((what, d, t))), done, prog)

    def update_ytdlp(self):
        def fn(prog):
            cur, new, newer = tools.ytdlp_update_available()
            if not newer:
                return f"yt-dlp is up to date ({cur})"
            return f"Updated yt-dlp to {tools.install_ytdlp(prog, new)}"
        self._run(fn, "Checking for a new yt-dlp...")

    def reinstall(self, name):
        self._run(lambda prog: f"{name} {tools.INSTALLERS[name](prog)} installed", f"Downloading {name}...")

    def rollback(self):
        if self._busy_check():
            return
        try:
            v = tools.rollback_ytdlp()
            set_status(self.status, f"Switched back to yt-dlp {v}", "success")
        except Exception as e:  # noqa: BLE001
            QMessageBox.warning(self, "yt-dlp", str(e))
        self.refresh()
        self.app.refresh_tool_label()


# ---------------------------------------------------------------- Soulseek login
class SoulseekDialog(QDialog):
    """Soulseek user name, password and (optional) listening port. Saved in the app's settings folder only."""

    def __init__(self, parent, prefs, problem=""):
        super().__init__(parent)
        self.prefs = prefs
        self.setWindowTitle("Soulseek")
        self.setWindowFlag(Qt.WindowContextHelpButtonHint, False)
        self.resize(560, 360)
        v = QVBoxLayout(self)
        v.setContentsMargins(24, 18, 24, 18)
        v.setSpacing(10)
        v.addWidget(label("Soulseek login", "title"))
        v.addWidget(label("Songs are looked up on Soulseek by artist, title and length, and the best file is picked "
                          "(FLAC or 320 kbps first). You don't need this box: the app makes an account by itself. To use "
                          "your own, enter it here (a new name makes a new account the first time it logs in). "
                          "Only download music you are allowed to.", "subtitle", wrap=True))
        g = QGridLayout()
        g.setHorizontalSpacing(12)
        g.setVerticalSpacing(8)
        self.user = line_edit(prefs.get("SlskUser", ""), "user name")
        self.pw = line_edit(prefs.get("SlskPass", ""), "password")
        from PySide6.QtWidgets import QLineEdit
        self.pw.setEchoMode(QLineEdit.Password)
        self.port = line_edit(str(prefs.get("SlskPort") or ""), "49998  (default)")
        self.port.setMaximumWidth(160)
        g.addWidget(label("User name", "semi"), 0, 0)
        g.addWidget(self.user, 0, 1)
        g.addWidget(label("Password", "semi"), 1, 0)
        g.addWidget(self.pw, 1, 1)
        g.addWidget(label("Listening port", "semi"), 2, 0)
        g.addWidget(self.port, 2, 1)
        v.addLayout(g)
        v.addWidget(label("Listening port: leave empty unless you use a VPN with port forwarding (e.g. Proton VPN on a "
                          "P2P server) - then enter the port the VPN shows. An open port finds more files.", "small",
                          wrap=True))
        v.addWidget(label("The password is stored in plain text in the app's settings folder on this computer.",
                          "small", wrap=True))
        self.status = ElidedLabel("", "status")
        v.addWidget(self.status)
        if problem:
            note = label(problem, "small", wrap=True)
            note.setStyleSheet(f"color: {C['Danger']};")
            v.insertWidget(2, note)
            self.resize(560, 420)
        v.addStretch(1)
        ok, cancel = button("Save", "primary", 100, 34), button("Cancel", w=90, h=34)
        ok.setDefault(True)
        ok.clicked.connect(self.save)
        cancel.clicked.connect(self.reject)
        v.addLayout(hbox("stretch", cancel, ok))

    def save(self):
        user, pw, port = self.user.text().strip(), self.pw.text(), self.port.text().strip()
        if not user or not pw:
            set_status(self.status, "Enter a user name and a password.", "warn")
            return
        if port and not (port.isdigit() and 1024 <= int(port) <= 65535):
            set_status(self.status, "The port must be a number from 1024 to 65535 (or leave it empty).", "warn")
            return
        if "\n" in user or "\n" in pw:
            set_status(self.status, "No line breaks, please.", "warn")
            return
        auto = bool(self.prefs.get("SlskAuto")) and user == self.prefs.get("SlskUser") and pw == self.prefs.get("SlskPass")
        self.prefs.update(SlskUser=user, SlskPass=pw, SlskPort=int(port) if port else 0, SlskAuto=auto)
        self.accept()
