"""Dialogs: paste a link, search for a song, first-run tool setup, tools & updates."""

import uuid

from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QDialog, QGridLayout, QMessageBox, QVBoxLayout, QWidget

from . import tools
from .paths import TOOLS_DIR
from .runner import in_thread
from .services import fmt_diff, fmt_dur, fmt_quality, search_args, search_query, to_float, youtube_search_url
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
            if n:
                set_status(self.status, f"{n} result(s) - green length = matches the original. Double-click one to use it.", "muted")
            else:
                set_status(self.status, "Nothing found. Try other words (e.g. just the title), 'In browser', "
                                        "or paste a link from another site.", "warn")

    def _on_quality(self, line, src, st):
        if self.closed or st["gen"] != self.gen:
            return
        p = line.split("\t")
        if src == "out" and len(p) >= 3 and p[0] in self.rows:
            r = self.rows[p[0]]
            r["q"] = fmt_quality(p[1], p[2])
            row = self.results.index(r)
            self._render(row, r)


# ---------------------------------------------------------------- tools
NICE = {"yt-dlp": "yt-dlp (the downloader)", "ffmpeg": "ffmpeg (audio / video converter)", "deno": "deno (needed for YouTube)"}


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
        self.resize(600, 330)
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
                   "deno": ("Update", lambda: self.reinstall("deno"))}
        for r, name in enumerate(("yt-dlp", "ffmpeg", "deno")):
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
            return {n: tools.version(n) or "not installed" for n in ("yt-dlp", "ffmpeg", "deno")}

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


# ---------------------------------------------------------------- look picker
class _ThemeCard(QWidget):
    def __init__(self, key, on_pick):
        super().__init__()
        self.key, self.on_pick = key, on_pick
        self.selected = False
        self.setFixedSize(300, 190)
        self.setCursor(Qt.PointingHandCursor)
        self._pm = None

    def mousePressEvent(self, e):
        self.on_pick(self.key)

    def mouseDoubleClickEvent(self, e):
        self.on_pick(self.key, accept=True)

    def paintEvent(self, e):
        from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen
        from PySide6.QtCore import QRectF
        from .backdrop import render_backdrop
        from .theme import THEMES, _loaded, to_qcolor
        t = THEMES[self.key]
        pal = t["colors"]
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        if self._pm is None:
            self._pm = render_backdrop(self.key, w, h, seed=11) if self.key != "classic" else None
        clip = QPainterPath()
        clip.addRoundedRect(QRectF(0, 0, w, h), 10, 10)
        p.setClipPath(clip)
        if self._pm:
            p.drawPixmap(0, 0, self._pm)
        else:
            p.fillRect(self.rect(), QColor(pal["Bg"]))
        # a little mock window: sidebar + card + button
        p.fillRect(QRectF(0, 0, 70, h), to_qcolor(pal["SideBg"]))
        p.fillRect(QRectF(10, 30, 50, 8), QColor(pal["Accent"]))
        for i in range(3):
            p.fillRect(QRectF(10, 52 + i * 16, 40 - i * 6, 6), QColor(pal["Sub"]))
        r_card = t["radius"][0]
        card = QPainterPath()
        card.addRoundedRect(QRectF(84, 52, w - 98, 84), r_card * 0.6, r_card * 0.6)
        p.fillPath(card, to_qcolor(pal["CardBg"]))
        p.setPen(QPen(QColor(pal["Border"]), 1))
        p.drawPath(card)
        tf = QFont(_loaded.get(t["fonts"][0] or "", "") or "Segoe UI")
        tf.setPixelSize(22 if self.key == "hacker" else 15)
        p.setFont(tf)
        p.setPen(QColor(pal["Accent"] if self.key != "classic" else pal["Text"]))
        p.drawText(QRectF(84, 14, w - 90, 34), Qt.AlignVCenter | Qt.AlignLeft, t["label"].upper() if self.key != "y2k" else t["label"].lower())
        for i in range(3):
            p.fillRect(QRectF(96, 66 + i * 14, (w - 130) * (0.9 - i * 0.2), 5), QColor(pal["Muted"]))
        btn = QPainterPath()
        btn.addRoundedRect(QRectF(96, 146, 110, 28), t["radius"][2], t["radius"][2])
        p.fillPath(btn, QColor(pal["Accent"]))
        bf = QFont(_loaded.get(t["fonts"][1] or "", "") or "Segoe UI")
        bf.setPixelSize(12)
        bf.setBold(True)
        p.setFont(bf)
        p.setPen(QColor(pal["OnAccent"]))
        p.drawText(QRectF(96, 146, 110, 28), Qt.AlignCenter, "Download")
        p.setClipping(False)
        p.setPen(QPen(QColor(pal["Accent"]) if self.selected else QColor(128, 128, 128, 120), 3 if self.selected else 1))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(QRectF(1.5, 1.5, w - 3, h - 3), 10, 10)


class ThemeDialog(QDialog):
    """Pick a look. .choice holds the key after exec()."""

    def __init__(self, parent, current):
        super().__init__(parent)
        from PySide6.QtWidgets import QGridLayout as Grid
        from .theme import THEMES
        self.setWindowTitle("Change the look")
        self.choice = current
        v = QVBoxLayout(self)
        v.setContentsMargins(22, 16, 22, 16)
        v.setSpacing(10)
        v.addWidget(label("Pick a look", "title"))
        v.addWidget(label("The app restarts with the new look (downloads are never interrupted - it waits until "
                          "they are done). Double-click a look to use it right away.", "subtitle", wrap=True))
        g = Grid()
        g.setSpacing(14)
        self.cards, self.descs = {}, {}
        for i, key in enumerate(("hacker", "bladerunner", "y2k", "classic")):
            card = _ThemeCard(key, self.pick)
            self.cards[key] = card
            box = QVBoxLayout()
            box.setSpacing(4)
            box.addWidget(card)
            d = label(f"<b>{THEMES[key]['label']}</b>  -  {THEMES[key]['desc']}", "small", wrap=True)
            d.setFixedSize(300, 38)
            d.setAlignment(Qt.AlignTop | Qt.AlignLeft)
            box.addWidget(d)
            g.addLayout(box, i // 2, i % 2)
        v.addLayout(g)
        ok, cancel = button("Use this look", "primary", 150, 36), button("Cancel", w=90, h=36)
        ok.clicked.connect(self.accept)
        cancel.clicked.connect(self.reject)
        v.addLayout(hbox("stretch", cancel, ok))
        from PySide6.QtWidgets import QLayout
        v.setSizeConstraint(QLayout.SetFixedSize)     # never squeeze the previews
        self.pick(current)

    def pick(self, key, accept=False):
        self.choice = key
        for k, c in self.cards.items():
            c.selected = k == key
            c.update()
        if accept:
            self.accept()
