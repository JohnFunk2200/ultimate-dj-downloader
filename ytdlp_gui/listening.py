"""The Library's Listening page: browse and play your music like Apple Music / iTunes.

Left: search, Recently Added, Artists, Albums, Songs and your playlists (drop songs on a playlist to add them).
Top: the player bar with shuffle and repeat. Right (optional): Up Next. Click the cover in the player bar for
the Now Playing screen with the big visualizer. Everything plays through the Library player, so the sidebar
mini player and the Tags & sorting page stay in step."""

import hashlib
import json
import re
import threading
import time
from collections import OrderedDict, deque
from pathlib import Path

from PySide6.QtCore import (QAbstractListModel, QAbstractTableModel, QMimeData, QModelIndex, QObject, QPointF,
                            QRectF, QSize, Qt, QTimer, QUrl, Signal)
from PySide6.QtGui import (QColor, QFont, QIcon, QImage, QKeySequence, QLinearGradient, QPainter, QPainterPath,
                           QPen, QPixmap, QShortcut)
from PySide6.QtWidgets import (QAbstractItemView, QFileDialog, QFrame, QGridLayout, QHBoxLayout, QHeaderView,
                               QLabel, QListView, QListWidget, QListWidgetItem, QMenu, QMessageBox, QScrollArea,
                               QStackedWidget, QStyle, QStyledItemDelegate, QTableView, QVBoxLayout,
                               QWidget)

from . import collection as CL
from .paths import CONFIG_DIR, DATA_DIR
from .runner import _ensure_pump, in_thread, ui_call
from .services import fmt_dur
from .theme import C, light, qc, title_family, ui_family
from .widgets import ElidedLabel, SeekSlider, button, card, combo, hbox, line_edit, media_icon

MIME = "application/x-ultimate-dj-songs"
PLAYLISTS_FILE = CONFIG_DIR / "playlists.json"


# ---------------------------------------------------------------- small helpers
def col(name, alpha=None):
    c = QColor(qc(name)) if name in C else QColor(name)
    if alpha is not None:
        c.setAlpha(int(alpha))
    return c


def font(px, bold=False, title=False):
    f = QFont(title_family() if title else ui_family())
    f.setPixelSize(int(px))
    if bold:
        f.setWeight(QFont.DemiBold if not title else QFont.Normal)
    return f


def font_css(px, bold=False, title=False):
    fam = title_family() if title else ui_family()
    return f'font-family: "{fam}"; font-size: {int(px)}px; font-weight: {600 if bold and not title else 400};'


def styled(lb, px, color="Text", bold=False, title=False):
    """Size / weight / color for one label (the app stylesheet would override setFont)."""
    lb.setStyleSheet(f"color: {qc(color).name()}; {font_css(px, bold, title)}")
    return lb


def total_time(tracks):
    secs = sum(float(t.get("length") or 0) for t in tracks)
    n = len(tracks)
    songs = f"{n} song" + ("s" if n != 1 else "")
    if secs >= 3600:
        return f"{songs}, {int(secs // 3600)} hr {int(secs % 3600 // 60)} min"
    return f"{songs}, {max(1, round(secs / 60)) if secs else 0} min"


def name_of(t):
    return t.get("title") or Path(t["path"]).stem


def songs_mime(paths, rows=None, origin=""):
    md = QMimeData()
    md.setData(MIME, json.dumps({"paths": list(paths), "rows": rows or [], "origin": origin}).encode())
    md.setUrls([QUrl.fromLocalFile(p) for p in paths[:200]])       # drop into rekordbox / Finder too
    return md


def item_data(it):
    """(kind, arg) stored on a sidebar item; (None, None) for headers / nothing."""
    d = it.data(Qt.UserRole) if it is not None else None
    return tuple(d) if d else (None, None)


def read_mime(md):
    if not md.hasFormat(MIME):
        return None
    try:
        return json.loads(bytes(md.data(MIME)).decode())
    except ValueError:
        return None


def draw_icon(kind, color, size=18):
    """Line icons drawn in code, so they look the same everywhere and follow the look's colors."""
    if kind in ("play", "pause", "prev", "next"):
        return media_icon(kind, QColor(color).name(), size)
    dpr = 2
    pm = QPixmap(size * dpr, size * dpr)
    pm.fill(Qt.transparent)
    pm.setDevicePixelRatio(dpr)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    s = size
    pen = QPen(QColor(color), max(1.4, s * 0.085), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)
    P = lambda x, y: QPointF(x * s, y * s)  # noqa: E731

    def arrow(tip, dx, dy):
        p.drawLine(tip, tip + QPointF(-dx * s * 0.11 - dy * s * 0.1, -dy * s * 0.11 + dx * s * 0.1))
        p.drawLine(tip, tip + QPointF(-dx * s * 0.11 + dy * s * 0.1, -dy * s * 0.11 - dx * s * 0.1))

    if kind == "shuffle":
        a = QPainterPath(P(0.12, 0.30))
        a.cubicTo(P(0.46, 0.30), P(0.52, 0.70), P(0.86, 0.70))
        b = QPainterPath(P(0.12, 0.70))
        b.cubicTo(P(0.46, 0.70), P(0.52, 0.30), P(0.86, 0.30))
        p.drawPath(a)
        p.drawPath(b)
        arrow(P(0.88, 0.70), 1, 0)
        arrow(P(0.88, 0.30), 1, 0)
    elif kind in ("repeat", "repeat1"):
        a = QPainterPath(P(0.16, 0.56))
        a.lineTo(P(0.16, 0.46))
        a.quadTo(P(0.16, 0.30), P(0.32, 0.30))
        a.lineTo(P(0.84, 0.30))
        b = QPainterPath(P(0.84, 0.44))
        b.lineTo(P(0.84, 0.54))
        b.quadTo(P(0.84, 0.70), P(0.68, 0.70))
        b.lineTo(P(0.16, 0.70))
        p.drawPath(a)
        p.drawPath(b)
        arrow(P(0.86, 0.30), 1, 0)
        arrow(P(0.14, 0.70), -1, 0)
        if kind == "repeat1":
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(color))
            p.drawEllipse(P(0.5, 0.5), s * 0.15, s * 0.15)
            p.setPen(QPen(QColor("#000000") if QColor(color).lightness() > 128 else QColor("#FFFFFF"), s * 0.07))
            p.drawLine(P(0.5, 0.42), P(0.5, 0.58))
            p.drawLine(P(0.5, 0.42), P(0.46, 0.45))
    elif kind == "queue":
        for y in (0.28, 0.5, 0.72):
            p.drawLine(P(0.36, y), P(0.86, y))
            p.drawPoint(P(0.16, y))
    elif kind == "back":
        p.drawPolyline([P(0.62, 0.18), P(0.34, 0.5), P(0.62, 0.82)])
    elif kind == "down":
        p.drawPolyline([P(0.2, 0.38), P(0.5, 0.66), P(0.8, 0.38)])
    elif kind == "clock":
        p.drawEllipse(P(0.5, 0.5), s * 0.36, s * 0.36)
        p.drawPolyline([P(0.5, 0.28), P(0.5, 0.5), P(0.66, 0.6)])
    elif kind == "artist":
        p.drawEllipse(P(0.5, 0.34), s * 0.16, s * 0.16)
        p.drawArc(QRectF(s * 0.18, s * 0.6, s * 0.64, s * 0.5), 0, 180 * 16)
    elif kind == "album":
        p.drawRoundedRect(QRectF(s * 0.15, s * 0.15, s * 0.7, s * 0.7), s * 0.1, s * 0.1)
        p.drawEllipse(P(0.5, 0.5), s * 0.17, s * 0.17)
    elif kind in ("note", "playlist"):
        if kind == "playlist":
            for y in (0.24, 0.42, 0.6):
                p.drawLine(P(0.12, y), P(0.52 if y > 0.5 else 0.62, y))
            x, y0, y1 = 0.80, 0.38, 0.74
        else:
            x, y0, y1 = 0.62, 0.18, 0.70
        p.drawLine(P(x, y0), P(x, y1))
        p.drawLine(P(x, y0), P(x + 0.14, y0 + 0.1))
        p.setBrush(QColor(color))
        p.drawEllipse(P(x - 0.1, y1), s * 0.1, s * 0.08)
    elif kind == "plus":
        p.drawLine(P(0.5, 0.2), P(0.5, 0.8))
        p.drawLine(P(0.2, 0.5), P(0.8, 0.5))
    elif kind == "search":
        p.drawEllipse(P(0.44, 0.44), s * 0.25, s * 0.25)
        p.drawLine(P(0.63, 0.63), P(0.84, 0.84))
    elif kind == "download":
        p.drawLine(P(0.5, 0.16), P(0.5, 0.64))
        p.drawPolyline([P(0.3, 0.46), P(0.5, 0.66), P(0.7, 0.46)])
        p.drawLine(P(0.2, 0.84), P(0.8, 0.84))
    elif kind == "zip":
        p.drawRoundedRect(QRectF(s * 0.2, s * 0.14, s * 0.6, s * 0.72), s * 0.08, s * 0.08)
        for y in (0.26, 0.38, 0.5):
            p.drawLine(P(0.46, y), P(0.54, y))
        p.drawRect(QRectF(s * 0.43, s * 0.56, s * 0.14, s * 0.12))
    elif kind == "folder":
        path = QPainterPath(P(0.12, 0.28))
        for x, y in ((0.4, 0.28), (0.48, 0.36), (0.88, 0.36), (0.88, 0.78), (0.12, 0.78)):
            path.lineTo(P(x, y))
        path.closeSubpath()
        p.drawPath(path)
    elif kind == "gear":
        import math
        p.drawEllipse(P(0.5, 0.5), s * 0.14, s * 0.14)
        p.drawEllipse(P(0.5, 0.5), s * 0.3, s * 0.3)
        for i in range(8):
            a = i * math.pi / 4
            p.drawLine(P(0.5 + 0.3 * math.cos(a), 0.5 + 0.3 * math.sin(a)),
                       P(0.5 + 0.4 * math.cos(a), 0.5 + 0.4 * math.sin(a)))
    elif kind == "book":
        p.drawPolyline([P(0.5, 0.26), P(0.5, 0.82)])
        a = QPainterPath(P(0.5, 0.26))
        a.quadTo(P(0.32, 0.16), P(0.12, 0.2))
        a.lineTo(P(0.12, 0.76))
        a.quadTo(P(0.32, 0.72), P(0.5, 0.82))
        a.quadTo(P(0.68, 0.72), P(0.88, 0.76))
        a.lineTo(P(0.88, 0.2))
        a.quadTo(P(0.68, 0.16), P(0.5, 0.26))
        p.drawPath(a)
    elif kind == "convert":
        p.drawPolyline([P(0.16, 0.38), P(0.8, 0.38)])
        arrow(P(0.82, 0.38), 1, 0)
        p.drawPolyline([P(0.84, 0.64), P(0.2, 0.64)])
        arrow(P(0.18, 0.64), -1, 0)
    elif kind == "info":
        p.drawEllipse(P(0.5, 0.5), s * 0.36, s * 0.36)
        p.drawLine(P(0.5, 0.46), P(0.5, 0.7))
        p.setBrush(QColor(color))
        p.drawEllipse(P(0.5, 0.32), s * 0.04, s * 0.04)
    elif kind == "more":
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(color))
        for x in (0.24, 0.5, 0.76):
            p.drawEllipse(P(x, 0.5), s * 0.075, s * 0.075)
    elif kind == "speaker":
        p.setBrush(QColor(color))
        path = QPainterPath(P(0.12, 0.38))
        for x, y in ((0.3, 0.38), (0.5, 0.2), (0.5, 0.8), (0.3, 0.62), (0.12, 0.62)):
            path.lineTo(P(x, y))
        path.closeSubpath()
        p.drawPath(path)
        p.setBrush(Qt.NoBrush)
        p.drawArc(QRectF(s * 0.42, s * 0.32, s * 0.28, s * 0.36), -55 * 16, 110 * 16)
        p.drawArc(QRectF(s * 0.38, s * 0.18, s * 0.5, s * 0.64), -55 * 16, 110 * 16)
    p.end()
    return QIcon(pm)


def draw_cover(p, rect, img, radius=8, round_=False):
    """Cover art cropped to fill rect with rounded corners (a circle when round_), or a soft placeholder."""
    rect = QRectF(rect)
    clip = QPainterPath()
    if round_:
        clip.addEllipse(rect)
    else:
        clip.addRoundedRect(rect, radius, radius)
    p.save()
    p.setRenderHint(QPainter.Antialiasing)
    p.setRenderHint(QPainter.SmoothPixmapTransform)
    p.setClipPath(clip)
    if img is not None and not img.isNull():
        iw, ih = img.width(), img.height()
        k = max(rect.width() / iw, rect.height() / ih)
        sw, sh = rect.width() / k, rect.height() / k
        p.drawImage(rect, img, QRectF((iw - sw) / 2, (ih - sh) / 2, sw, sh))
    else:
        g = QLinearGradient(rect.topLeft(), rect.bottomRight())
        if light():
            g.setColorAt(0, QColor("#E9F0FF"))
            g.setColorAt(1, QColor("#C9D9FF"))
        else:
            g.setColorAt(0, QColor("#1D2754"))
            g.setColorAt(1, QColor("#120F33"))
        p.fillRect(rect, g)
        n = min(rect.width(), rect.height()) * 0.42
        ic = draw_icon("note", col("Muted").name(), 64)
        p.setOpacity(0.8)
        p.drawPixmap(QRectF(rect.center().x() - n / 2, rect.center().y() - n / 2, n, n).toRect(),
                     ic.pixmap(QSize(64, 64)))
        p.setOpacity(1.0)
    p.restore()
    p.save()
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(QPen(col("Border", 120 if light() else 90), 1))
    p.setBrush(Qt.NoBrush)
    p.drawPath(clip)
    p.restore()


# ---------------------------------------------------------------- cover art cache
class CoverCache(QObject):
    """Album art thumbnails: read from the files on one background thread (newest request first, so what is on
    screen comes first), kept as small JPEGs on disk so they load instantly next time, and the last few
    hundred kept in memory."""

    ready = Signal()
    PX = 360

    def __init__(self, limit=150):
        super().__init__()
        _ensure_pump()
        self.mem = OrderedDict()
        self.limit = limit
        self.none = set()
        self.pending = set()
        self.jobs = deque()
        self.cv = threading.Condition()
        self.dir = DATA_DIR / "covers"
        self.thread = None
        self.notify = QTimer(self)
        self.notify.setSingleShot(True)
        self.notify.setInterval(60)
        self.notify.timeout.connect(self.ready.emit)

    @staticmethod
    def key(t):
        return f"{t['path']}|{t.get('mtime', 0)}"

    def image(self, t):
        """The cached thumbnail of track t (None while loading or when it has no art)."""
        if t is None:
            return None
        k = self.key(t)
        img = self.mem.get(k)
        if img is not None:
            self.mem.move_to_end(k)
            return img
        if k in self.none or not t.get("cover"):
            return None
        if k not in self.pending:
            self.pending.add(k)
            with self.cv:
                self.jobs.append((k, t["path"]))
                self.cv.notify()
            if self.thread is None:
                self.thread = threading.Thread(target=self._work, name="covers", daemon=True)
                self.thread.start()
        return None

    def _work(self):
        while True:
            with self.cv:
                while not self.jobs:
                    self.cv.wait()
                k, path = self.jobs.pop()                       # newest first
            img = None
            try:
                img = self._load(k, path)
            except Exception:  # noqa: BLE001 - a broken file just gets the placeholder
                img = None
            ui_call(self._done, k, img)

    def _load(self, k, path):
        disk = self.dir / (hashlib.sha1(k.encode("utf-8", "replace")).hexdigest()[:20] + ".jpg")
        if disk.exists():
            img = QImage(str(disk))
            if not img.isNull():
                return img
        from .library import read_cover
        data, _mime = read_cover(path)
        if not data:
            return None
        img = QImage.fromData(data)
        if img.isNull():
            return None
        n = self.PX
        img = img.scaled(n, n, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
        img = img.copy((img.width() - n) // 2, (img.height() - n) // 2, n, n).convertToFormat(QImage.Format_RGB32)
        try:
            self.dir.mkdir(parents=True, exist_ok=True)
            img.save(str(disk), "JPG", 88)
        except Exception:  # noqa: BLE001
            pass
        return img

    def _done(self, k, img):
        self.pending.discard(k)
        if img is None:
            self.none.add(k)
        else:
            self.mem[k] = img
            while len(self.mem) > self.limit:
                self.mem.popitem(last=False)
        if not self.notify.isActive():
            self.notify.start()

    @staticmethod
    def full(path, on_image):
        """The full-size picture (for the big covers), read in the background: on_image(QImage or None)."""
        def work(_):
            from .library import read_cover
            data, _m = read_cover(path)
            img = QImage.fromData(data) if data else None
            return img if img is not None and not img.isNull() else None
        in_thread(work, lambda img, err: on_image(None if err else img))


# ---------------------------------------------------------------- album grid
class AlbumModel(QAbstractListModel):
    def __init__(self):
        super().__init__()
        self.albums = []

    def set_albums(self, albums):
        self.beginResetModel()
        self.albums = list(albums)
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.albums)

    def data(self, idx, role=Qt.DisplayRole):
        if not idx.isValid():
            return None
        a = self.albums[idx.row()]
        if role == Qt.UserRole:
            return a
        if role == Qt.ToolTipRole:
            return f"{a.title}\n{a.artist}" + (f"  ·  {a.year}" if a.year else "")
        return None

    def flags(self, idx):
        return Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsDragEnabled

    def mimeTypes(self):
        return [MIME, "text/uri-list"]

    def mimeData(self, idxs):
        paths = [t["path"] for i in idxs for t in self.albums[i.row()].tracks]
        return songs_mime(paths)


class AlbumDelegate(QStyledItemDelegate):
    def __init__(self, view):
        super().__init__(view)
        self.view = view

    def cover_rect(self, r):
        cs = self.view.cover_px
        return QRectF(r.x() + (r.width() - cs) / 2, r.y() + 6, cs, cs)

    def play_rect(self, r):
        c = self.cover_rect(r)
        return QRectF(c.left() + 10, c.bottom() - 44, 34, 34)

    def paint(self, p, opt, idx):
        a = idx.data(Qt.UserRole)
        if a is None:
            return
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(opt.rect)
        cr = self.cover_rect(r)
        hover = bool(opt.state & QStyle.State_MouseOver)
        sh = QPainterPath()
        sh.addRoundedRect(cr.adjusted(1, 3, -1, 4), 9, 9)
        p.fillPath(sh, QColor(0, 0, 0, 26 if light() else 60))
        draw_cover(p, cr, self.view.page.covers.image(a.cover), 9)
        if hover:
            ov = QPainterPath()
            ov.addRoundedRect(cr, 9, 9)
            p.fillPath(ov, QColor(0, 0, 0, 45))
            pr = self.play_rect(r)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(255, 255, 255, 235))
            p.drawEllipse(pr)
            pm = self.view.page.icon("play", "#10162E", 16).pixmap(QSize(16, 16))
            p.drawPixmap(QRectF(pr.center().x() - 7, pr.center().y() - 8, 16, 16).toRect(), pm)
        if self.view.page.album_playing(a):
            eq = self.view.page.icon("speaker", col("Accent").name(), 14).pixmap(QSize(14, 14))
            p.drawPixmap(int(cr.left()), int(cr.bottom() + 9), eq)
            tx = cr.left() + 19
        else:
            tx = cr.left()
        f1 = font(13, True)
        p.setFont(f1)
        p.setPen(col("Text"))
        fm = p.fontMetrics()
        p.drawText(QRectF(tx, cr.bottom() + 6, cr.right() - tx, 20), Qt.AlignLeft | Qt.AlignVCenter,
                   fm.elidedText(a.title, Qt.ElideRight, int(cr.right() - tx)))
        p.setFont(font(12))
        p.setPen(col("Sub"))
        fm = p.fontMetrics()
        sub = a.artist if not self.view.show_year else (a.year or a.artist)
        p.drawText(QRectF(cr.left(), cr.bottom() + 25, cr.width(), 18), Qt.AlignLeft | Qt.AlignVCenter,
                   fm.elidedText(sub, Qt.ElideRight, int(cr.width())))
        p.restore()

    def sizeHint(self, opt, idx):
        return self.view.gridSize()


class AlbumGrid(QListView):
    """Album covers in a grid that fills the width (or one scrolling row). Click opens, the round play
    button on hover plays, right-click for more, drag onto a playlist to add the album."""

    def __init__(self, page, row=False, cover=170):
        super().__init__()
        self.page = page
        self.row = row
        self.cover_px = cover
        self.show_year = False
        self.m = AlbumModel()
        self.setModel(self.m)
        self.setItemDelegate(AlbumDelegate(self))
        self.setViewMode(QListView.IconMode)
        self.setMovement(QListView.Static)
        self.setResizeMode(QListView.Adjust)
        self.setUniformItemSizes(True)
        self.setSelectionMode(QAbstractItemView.SingleSelection)
        self.setDragDropMode(QAbstractItemView.DragOnly)
        self.setDefaultDropAction(Qt.CopyAction)
        self.setMouseTracking(True)
        self.setFrameShape(QFrame.NoFrame)
        self.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.verticalScrollBar().setSingleStep(24)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(self._menu)
        self.setStyleSheet("QListView { background: transparent; border: none; } QListView::item { border: none; }")
        if row:
            self.setFlow(QListView.LeftToRight)
            self.setWrapping(False)
            self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            self.setFixedHeight(cover + 66)
        self._fit()

    def set_albums(self, albums):
        self.m.set_albums(albums)

    def _fit(self):
        if self.row:
            self.setGridSize(QSize(self.cover_px + 22, self.cover_px + 56))
            return
        sb = self.style().pixelMetric(QStyle.PM_ScrollBarExtent)
        avail = max(200, self.contentsRect().width() - sb - 6)       # room for the scrollbar either way
        cols = max(2, int(avail // 196))
        cell = avail // cols
        self.cover_px = max(110, cell - 24)
        self.setGridSize(QSize(cell, self.cover_px + 58))

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._fit()

    def mouseReleaseEvent(self, e):
        idx = self.indexAt(e.position().toPoint())
        moved = (e.position().toPoint() - getattr(self, "_press", e.position().toPoint())).manhattanLength() > 6
        super().mouseReleaseEvent(e)
        if e.button() != Qt.LeftButton or not idx.isValid() or moved:
            return
        a = idx.data(Qt.UserRole)
        if self.itemDelegate().play_rect(QRectF(self.visualRect(idx))).contains(e.position()):
            self.page.play_album(a)
        else:
            self.page.open_album(a)

    def mousePressEvent(self, e):
        self._press = e.position().toPoint()
        super().mousePressEvent(e)

    def _menu(self, pos):
        idx = self.indexAt(pos)
        if idx.isValid():
            a = idx.data(Qt.UserRole)
            self.page.song_menu(a.tracks, self.viewport().mapToGlobal(pos), album=a)


# ---------------------------------------------------------------- song tables
SONG_COLS = {"num": ("#", 40), "title": ("Title", 260), "artist": ("Artist", 170), "album": ("Album", 170),
             "time": ("Time", 58), "genre": ("Genre", 110), "year": ("Year", 56), "bpm": ("BPM", 50),
             "key": ("Key", 46), "file": ("File", 96)}


class SongModel(QAbstractTableModel):
    def __init__(self, page, cols, numbers="track"):
        super().__init__()
        self.page = page
        self.cols = cols
        self.numbers = numbers               # "track" (album), "row" (playlist), "" (none)
        self.rows = []
        self.origin = ""                     # playlist id, for reordering by drag
        self.sorted_by = None

    def set_rows(self, rows):
        self.beginResetModel()
        self.rows = list(rows)
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return len(self.cols)

    def headerData(self, s, orient, role=Qt.DisplayRole):
        if orient == Qt.Horizontal and role == Qt.DisplayRole:
            return SONG_COLS[self.cols[s]][0]
        return None

    def _text(self, t, c, r):
        if c == "num":
            if self.numbers == "row":
                return str(r + 1)
            return str(CL.track_no(t) or "") if self.numbers == "track" else ""
        if c == "title":
            return name_of(t)
        if c == "time":
            return fmt_dur(t.get("length") or 0) or ""
        if c == "bpm":
            b = t.get("bpm")
            try:
                return str(int(round(float(b)))) if b else ""
            except (TypeError, ValueError):
                return str(b)
        if c == "file":
            if t.get("missing"):
                return "Not downloaded"
            from .library import quality_text
            return quality_text(t)
        return str(t.get(c) or "")

    def data(self, idx, role=Qt.DisplayRole):
        if not idx.isValid():
            return None
        t = self.rows[idx.row()]
        c = self.cols[idx.column()]
        now = t["path"] == self.page.now_path()
        if role == Qt.DisplayRole:
            if c == "num" and now:
                return ""
            return self._text(t, c, idx.row())
        if role == Qt.DecorationRole and c == "num" and now:
            return self.page.icon("speaker", col("Accent").name(), 14)
        if role == Qt.ForegroundRole:
            if t.get("missing"):
                return col("Warn") if c == "file" else col("Muted")
            if now:
                return col("Accent")
            if c == "file":
                return col("Warn") if t.get("missing") is not None and t.get("missing") else col("Success")
            if c in ("num", "time", "year", "bpm", "key") or (c in ("artist", "album", "genre")):
                return col("Sub")
        if role == Qt.TextAlignmentRole:
            if c in ("num", "time", "year", "bpm", "key"):
                return int(Qt.AlignRight | Qt.AlignVCenter) if c != "num" else int(Qt.AlignCenter)
            return int(Qt.AlignLeft | Qt.AlignVCenter)
        if role == Qt.FontRole and c == "title" and now:
            return font(13, True)
        if role == Qt.ToolTipRole:
            if t.get("missing"):
                return "Not downloaded yet - Get missing songs finds it" if not t.get("gone") else \
                    "This file isn't there any more (moved or deleted?)"
            return t["path"]
        return None

    def flags(self, idx):
        f = Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsDragEnabled
        return f if idx.isValid() else Qt.ItemIsDropEnabled

    def supportedDragActions(self):
        return Qt.CopyAction

    def mimeTypes(self):
        return [MIME, "text/uri-list"]

    def mimeData(self, idxs):
        rows = sorted({i.row() for i in idxs})
        return songs_mime([self.rows[r]["path"] for r in rows], rows, self.origin)

    def sort(self, column, order=Qt.AscendingOrder):
        c = self.cols[column]
        rev = order == Qt.DescendingOrder

        def key(t):
            if c == "time":
                return float(t.get("length") or 0)
            if c == "bpm":
                try:
                    return float(t.get("bpm") or 0)
                except (TypeError, ValueError):
                    return 0.0
            if c == "num":
                return CL.track_no(t)
            return CL.sort_key(self._text(t, c, 0))
        self.layoutAboutToBeChanged.emit()
        self.rows.sort(key=key, reverse=rev)
        self.layoutChanged.emit()
        self.sorted_by = (column, order)

    def refresh_now(self):
        if self.rows:
            self.dataChanged.emit(self.index(0, 0), self.index(len(self.rows) - 1, len(self.cols) - 1))


class SongTable(QTableView):
    """A list of songs: double-click (or Enter) plays from there, right-click for more, drag songs onto a
    playlist. In a playlist: drag to reorder, drop songs from anywhere, Delete removes."""

    def __init__(self, page, cols, numbers="track", header=True, sortable=False, fit=False, playlist=False):
        super().__init__()
        self.page = page
        self.m = SongModel(page, cols, numbers)
        self.setModel(self.m)
        self.fit = fit
        self.playlist = playlist
        self.drop_y = None
        self.source_name = ""
        self.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.setAlternatingRowColors(True)
        self.setShowGrid(False)
        self.setWordWrap(False)
        self.setFrameShape(QFrame.NoFrame)
        self.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.verticalHeader().setVisible(False)
        self.verticalHeader().setDefaultSectionSize(30)
        self.setIconSize(QSize(14, 14))
        h = self.horizontalHeader()
        h.setVisible(header)
        h.setHighlightSections(False)
        h.setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        for i, c in enumerate(cols):
            self.setColumnWidth(i, SONG_COLS[c][1])
            if c in ("num", "time", "year", "bpm", "key"):
                h.setSectionResizeMode(i, QHeaderView.Fixed)
        if "title" in cols:
            h.setSectionResizeMode(cols.index("title"), QHeaderView.Stretch)
        self.setSortingEnabled(sortable)
        if sortable:
            h.setSortIndicatorShown(True)
        self.setDragEnabled(True)
        self.setDragDropMode(QAbstractItemView.DragDrop if playlist else QAbstractItemView.DragOnly)
        self.setDefaultDropAction(Qt.CopyAction)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(self._menu)
        self.doubleClicked.connect(lambda idx: self.play(idx.row()))
        self.selectionModel().selectionChanged.connect(lambda *_: page.selection_changed()
                                                       if hasattr(page, "selection_changed") else None)
        QShortcut(QKeySequence(Qt.Key_Return), self, activated=self._enter, context=Qt.WidgetShortcut)
        if playlist:
            QShortcut(QKeySequence(Qt.Key_Delete), self, activated=self.remove_selected, context=Qt.WidgetShortcut)
            QShortcut(QKeySequence(Qt.Key_Backspace), self, activated=self.remove_selected,
                      context=Qt.WidgetShortcut)
        if fit:
            self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)

    def set_rows(self, rows, name=""):
        self.source_name = name
        self.m.set_rows(rows)
        if self.fit:
            hh = self.horizontalHeader().height() if self.horizontalHeader().isVisible() else 0
            self.setFixedHeight(len(rows) * 30 + hh + 4)

    def selected_rows(self):
        return sorted({i.row() for i in self.selectionModel().selectedRows()})

    def play(self, row):
        rows = [t for t in self.m.rows if not t.get("missing")]
        if not (0 <= row < len(self.m.rows)) or self.m.rows[row].get("missing"):
            return
        self.page.play_list(rows, rows.index(self.m.rows[row]), self.source_name)

    def _enter(self):
        r = self.selected_rows()
        if r:
            self.play(r[0])

    def _menu(self, pos):
        rows = self.selected_rows()
        if not rows:
            return
        tracks = [self.m.rows[r] for r in rows if not self.m.rows[r].get("missing")]
        extra = [("Remove from Playlist", self.remove_selected)] if self.playlist else []
        self.page.song_menu(tracks, self.viewport().mapToGlobal(pos), extra=extra)

    def remove_selected(self):
        if self.playlist and self.m.origin:
            self.page.playlists.remove_rows(self.m.origin, self.selected_rows())
            self.page.playlist_changed(self.m.origin)

    # -- drops (playlist only)
    def _drop_row(self, pos):
        idx = self.indexAt(pos)
        if not idx.isValid():
            return len(self.m.rows)
        r = self.visualRect(idx)
        return idx.row() + (1 if pos.y() > r.center().y() else 0)

    def dragEnterEvent(self, e):
        if self.playlist and read_mime(e.mimeData()) is not None:
            e.acceptProposedAction()
        else:
            super().dragEnterEvent(e)

    def dragMoveEvent(self, e):
        if not (self.playlist and read_mime(e.mimeData()) is not None):
            return super().dragMoveEvent(e)
        e.acceptProposedAction()
        row = self._drop_row(e.position().toPoint())
        self.drop_y = row * 30 - self.verticalScrollBar().value() if self.m.rows else 0
        self.viewport().update()

    def dragLeaveEvent(self, e):
        self.drop_y = None
        self.viewport().update()
        super().dragLeaveEvent(e)

    def dropEvent(self, e):
        data = read_mime(e.mimeData())
        self.drop_y = None
        self.viewport().update()
        if not (self.playlist and data):
            return super().dropEvent(e)
        e.setDropAction(Qt.CopyAction)
        e.accept()
        row = self._drop_row(e.position().toPoint())
        pid = self.m.origin
        if data.get("origin") == pid and data.get("rows"):
            self.page.playlists.move_rows(pid, data["rows"], row)
        else:
            self.page.playlists.add(pid, data.get("paths", []), row)
        self.page.playlist_changed(pid)

    def paintEvent(self, e):
        super().paintEvent(e)
        if self.drop_y is not None:
            p = QPainter(self.viewport())
            p.setPen(QPen(col("Accent"), 2))
            p.drawLine(4, int(self.drop_y), self.viewport().width() - 4, int(self.drop_y))


# ---------------------------------------------------------------- headers / pages
class Clickable(QLabel):
    """A label that acts like a link (artist name under an album title...)."""
    clicked = Signal()

    def __init__(self, text=""):
        super().__init__(text)
        self.setCursor(Qt.PointingHandCursor)

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.clicked.emit()


class CoverView(QWidget):
    """A big cover (album page, playlist mosaic, Now Playing)."""

    def __init__(self, size, radius=12):
        super().__init__()
        self.images = []
        self.radius = radius
        self._pm, self._key = None, None
        self.setFixedSize(size, size)

    def set_images(self, images):
        images = list(images)
        if [id(i) for i in images] == [id(i) for i in self.images] and self._pm is not None:
            return                                   # same pictures: nothing to redraw
        self.images = images
        self._pm = None
        self.update()

    def paintEvent(self, e):
        # scaling a big cover down is slow, so it is drawn once per size and picture and then only copied
        # (Now Playing redraws everything under the visualizer 30 times a second)
        dpr = self.devicePixelRatioF()
        key = (self.width(), self.height(), dpr)
        if self._pm is None or self._key != key:
            self._key = key
            self._pm = QPixmap(int(self.width() * dpr), int(self.height() * dpr))
            self._pm.setDevicePixelRatio(dpr)
            self._pm.fill(Qt.transparent)
            pp = QPainter(self._pm)
            self._render(pp)
            pp.end()
        QPainter(self).drawPixmap(0, 0, self._pm)

    def _render(self, p):
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(2, 1, -2, -5)
        sh = QPainterPath()
        sh.addRoundedRect(r.adjusted(2, 4, -2, 4), self.radius, self.radius)
        p.fillPath(sh, QColor(0, 0, 0, 30 if light() else 70))
        imgs = [i for i in self.images if i is not None]
        if len(self.images) >= 4 and len(imgs) >= 2:
            clip = QPainterPath()
            clip.addRoundedRect(r, self.radius, self.radius)
            p.save()
            p.setClipPath(clip)
            hw, hh = r.width() / 2, r.height() / 2
            for i, img in enumerate(self.images[:4]):
                draw_cover(p, QRectF(r.x() + (i % 2) * hw, r.y() + (i // 2) * hh, hw, hh), img, 0)
            p.restore()
            p.setPen(QPen(col("Border", 100), 1))
            p.drawPath(clip)
        else:
            draw_cover(p, r, imgs[0] if imgs else None, self.radius)


def header_block(caption, title_lb, sub_widgets, buttons):
    v = QVBoxLayout()
    v.setSpacing(4)
    v.addStretch(1)
    if caption:
        v.addWidget(styled(QLabel(caption.upper()), 11, "Hot", title=True))
    v.addWidget(title_lb)
    for w in sub_widgets:
        v.addWidget(w)
    v.addSpacing(10)
    v.addLayout(hbox(*buttons, "stretch", spacing=8))
    return v


class AlbumPage(QWidget):
    def __init__(self, page):
        super().__init__()
        self.page = page
        self.album = None
        v = QVBoxLayout(self)
        v.setContentsMargins(18, 12, 18, 8)
        v.setSpacing(12)
        self.b_back = page.icon_button("back", "Back")
        self.cover = CoverView(210)
        self.title = styled(QLabel(), 26, bold=True)
        self.title.setWordWrap(True)
        self.artist = styled(Clickable(), 17, "Accent")
        self.meta = styled(QLabel(), 13, "Sub")
        self.b_play = page.text_button("play", "Play", "primary")
        self.b_shuf = page.text_button("shuffle", "Shuffle")
        self.b_more = page.icon_button("more", "More...")
        top = QHBoxLayout()
        top.setSpacing(22)
        top.addWidget(self.cover)
        top.addLayout(header_block("Album", self.title, [self.artist, self.meta], [self.b_play, self.b_shuf, self.b_more]), 1)
        v.addLayout(hbox(self.b_back, "stretch"))
        v.addLayout(top)
        self.table = SongTable(page, ["num", "title", "time"], header=False)
        v.addWidget(self.table, 1)
        self.foot = styled(QLabel(), 12, "Sub")
        v.addWidget(self.foot)
        self.b_back.clicked.connect(page.back)
        self.artist.clicked.connect(lambda: self.album and not self.album.various and page.open_artist(self.album.artist))
        self.b_play.clicked.connect(lambda: self.album and page.play_album(self.album))
        self.b_shuf.clicked.connect(lambda: self.album and page.play_album(self.album, shuffle=True))
        self.b_more.clicked.connect(lambda: self.album and page.song_menu(
            self.album.tracks, self.b_more.mapToGlobal(self.b_more.rect().bottomLeft()), album=self.album))

    def show_album(self, a):
        self.album = a
        self.title.setText(a.title)
        self.artist.setText(a.artist)
        self.artist.setCursor(Qt.ArrowCursor if a.various else Qt.PointingHandCursor)
        self.meta.setText("  ·  ".join(x for x in (a.genre, a.year) if x))
        cols = ["num", "title", "artist", "time"] if a.various or len({t.get("artist") for t in a.tracks}) > 1 \
            else ["num", "title", "time"]
        if cols != self.table.m.cols:
            old = self.table
            self.table = SongTable(self.page, cols, header=False)
            self.layout().replaceWidget(old, self.table)
            old.deleteLater()
        self.table.set_rows(a.tracks, a.title)
        self.foot.setText(total_time(a.tracks))
        self.cover.set_images([self.page.covers.image(a.cover)])
        CoverCache.full(a.cover["path"], lambda img, key=a.key: self.album and self.album.key == key
                        and img is not None and self.cover.set_images([img]))


class PlaylistPage(QWidget):
    """A playlist: songs you have and songs you don't yet ('missing:Artist - Title' - added from search, or not
    found when it was downloaded). Get missing songs downloads those; Send to USB puts it on a stick."""

    _extra = {}                                  # songs outside your folders (a 'Just download' folder): read once

    def __init__(self, page):
        super().__init__()
        self.page = page
        self.pid = None
        v = QVBoxLayout(self)
        v.setContentsMargins(18, 16, 18, 8)
        v.setSpacing(12)
        self.cover = CoverView(160)
        self.title = styled(QLabel(), 26, bold=True)
        self.meta = styled(QLabel(), 13, "Sub")
        self.note = styled(QLabel(), 13, "Sub")
        self.note.setWordWrap(True)
        self.b_play = page.text_button("play", "Play", "primary")
        self.b_shuf = page.text_button("shuffle", "Shuffle")
        self.b_get = button("Get missing songs", "secondary", h=32)
        self.b_get.setStyleSheet("color: #FFD58A;" if not light() else "color: #A86A00;")
        self.b_get.setToolTip("Find and download the songs of this playlist you don't have yet")
        self.b_update = page.text_button("repeat", "Get new songs")
        self.b_usb = button("Send to USB  \u25be", h=32)
        self.b_more = page.icon_button("more", "More...")
        top = QHBoxLayout()
        top.setSpacing(22)
        top.addWidget(self.cover)
        top.addLayout(header_block("Playlist", self.title, [self.meta, self.note],
                                   [self.b_play, self.b_shuf, self.b_get, self.b_update, self.b_usb, self.b_more]), 1)
        self.b_update.clicked.connect(lambda: self.pid and page.win.update_playlist(self.pid))
        self.b_get.clicked.connect(lambda: self.pid and page.win.get_missing(self.pid))
        self.b_usb.clicked.connect(self.usb_menu)
        v.addLayout(top)
        self.add = line_edit("", "+  Add a song: type a name or paste a link - it's added without downloading")
        self.add.returnPressed.connect(self.add_song)
        self.filter = line_edit("", "Filter")
        self.filter.setFixedWidth(180)
        self.filter.textChanged.connect(lambda *_: self.pid and self.show_playlist(self.pid))
        v.addLayout(hbox(self.add, self.filter, spacing=8))
        self.table = SongTable(page, ["num", "title", "artist", "bpm", "key", "time", "file"], numbers="row",
                               playlist=True)
        v.addWidget(self.table, 1)
        self.empty = styled(QLabel("Drag songs or albums here - or right-click any song > Add to Playlist, or type a "
                                   "song name above."), 13, "Sub")
        self.empty.setAlignment(Qt.AlignCenter)
        self.empty.setWordWrap(True)
        v.addWidget(self.empty)
        self.b_play.clicked.connect(lambda: self.table.play(next((i for i, t in enumerate(self.table.m.rows)
                                                                  if not t.get("missing")), 0)))
        self.b_shuf.clicked.connect(self.shuffle)
        self.b_more.clicked.connect(lambda: self.pid and page.playlist_menu(
            self.pid, self.b_more.mapToGlobal(self.b_more.rect().bottomLeft())))

    def resizeEvent(self, e):
        super().resizeEvent(e)
        narrow = self.width() < 820                    # Get Info open on a small window: room for the buttons
        self.cover.setVisible(not narrow)
        self.b_shuf.setText(" Shuffle" if not narrow else "")
        self.b_shuf.setMinimumWidth(104 if not narrow else 40)

    def usb_menu(self):
        pl = self.page.playlists.get(self.pid)
        if not pl:
            return
        tracks = [t for t in self.table.m.rows if not t.get("missing")]
        lib = self.page.lib
        m = QMenu(self)
        m.addAction("Send to rbxport (rekordbox USB, no rekordbox needed)...",
                    lambda: tracks and lib.send_to_rbxport(pl["name"], tracks, self.pid))
        m.addAction("Export to rekordbox (XML)...", lambda: self.page.export_rekordbox([self.pid]))
        m.addAction("Copy to a folder or USB stick...", lambda: tracks and lib.export_folder(pl["name"], tracks))
        m.addAction("Export as M3U...", lambda: self.page.export_m3u(self.pid))
        m.exec(self.b_usb.mapToGlobal(self.b_usb.rect().bottomLeft()))

    def shuffle(self):
        rows = [t for t in self.table.m.rows if not t.get("missing")]
        if rows:
            self.page.play_list(rows, None, self.title.text(), shuffle=True)

    def add_song(self):
        """A name -> the catalog's best match (artist - title); a Spotify / TIDAL song link -> its name; any other
        link is kept as it is. Nothing is downloaded until Get missing songs."""
        text = self.add.text().strip()
        if not text or not self.pid:
            return
        pid = self.pid
        self.add.clear()
        self.add.setPlaceholderText("Looking it up...")

        def work(_):
            from .services import extract_links, site_of, spotify_tracks, tidal_tracks
            links = extract_links(text)
            if links:
                u = links[0]
                if site_of(u) in ("sp", "td") and "/track/" in u:
                    info = spotify_tracks(u) if site_of(u) == "sp" else tidal_tracks(u, "US", None)
                    tr = (info.get("tracks") or [None])[0]
                    if tr:
                        return f"{tr.artist} - {tr.title}"
                return u
            from . import catalog
            songs, _albums = catalog.search(text, limit=5)
            if songs:
                return f"{songs[0].artist} - {songs[0].title}"
            return text

        def done(res, err):
            self.add.setPlaceholderText("+  Add a song: type a name or paste a link - it's added without downloading")
            entry = "missing:" + (res or text)
            self.page.playlists.add(pid, [entry])
            self.page.playlist_changed(pid)
            self.page.toast(f"Added \u201c{(res or text)[:60]}\u201d - not downloaded yet")
        in_thread(work, done)

    def row_for(self, p):
        by = self.page.coll.by_path
        if p in by:
            return by[p]
        if p.startswith("missing:"):
            text = p[8:]
            a, _, ttl = text.partition(" - ")
            if re.match(r"^https?://", text) or not ttl:
                return {"path": p, "title": text, "missing": True}
            return {"path": p, "title": ttl, "artist": a, "missing": True}
        t = PlaylistPage._extra.get(p)
        if t is None and Path(p).exists():
            from .library import read_track
            t = read_track(p) or {"path": p, "title": Path(p).stem}
            PlaylistPage._extra[p] = t
        return t or {"path": p, "title": Path(p).stem, "missing": True, "gone": True}

    def show_playlist(self, pid):
        pl = self.page.playlists.get(pid)
        if not pl:
            return False
        self.pid = pid
        self.title.setText(pl["name"])
        src = pl.get("source")
        self.b_update.setVisible(bool(src))
        if src:
            where = {"sp": "Spotify", "td": "TIDAL", "sc": "SoundCloud", "yt": "YouTube"}.get(pl.get("service"), "the link")
            self.b_update.setToolTip(f"Download the songs added on {where} since last time - and try the missing ones "
                                     "again. Songs you have are skipped.\n" + src[:200])
        rows = [self.row_for(p) for p in pl["paths"]]
        q = self.filter.text().strip().lower()
        shown = [t for t in rows if not q or q in " ".join((t.get("title") or "", t.get("artist") or "",
                                                           t.get("album") or "")).lower()]
        self.table.m.origin = pid if not q else ""
        self.table.set_rows(shown, pl["name"])
        found = [t for t in rows if not t.get("missing")]
        missing = [t for t in rows if t.get("missing")]
        meta = total_time(found)
        if missing:
            meta = f"{len(rows)} songs \u00b7 {len(found)} downloaded \u00b7 {len(missing)} not yet"
            if found:
                meta += " \u00b7 " + total_time(found).split(", ")[-1]
        if pl.get("updated"):
            meta += "  \u00b7  downloaded " + time.strftime("%d %b %Y", time.localtime(pl["updated"]))
        self.meta.setText(meta)
        self.note.setText(pl.get("note") or "")
        self.note.setVisible(bool(pl.get("note")))
        gettable = [t for t in missing if not t.get("gone")]
        self.b_get.setVisible(bool(gettable))
        self.b_get.setText(f"Get the {len(gettable)} missing song" + ("s" if len(gettable) != 1 else ""))
        self.b_usb.setEnabled(bool(found))
        self.empty.setVisible(not rows)
        seen, imgs = set(), []
        for t in found:
            a = self.page.coll.album_of(t)
            k = a.key if a else t["path"]
            if k not in seen:
                seen.add(k)
                imgs.append(self.page.covers.image(a.cover if a else t))
            if len(imgs) == 4:
                break
        self.cover.set_images(imgs)
        return True


class GridPage(QWidget):
    """Albums or Recently Added: a title, a sort menu and the cover grid."""

    SORTS = ["Artist", "Title", "Year", "Recently added"]

    def __init__(self, page, title, sortable=True):
        super().__init__()
        self.page = page
        self.albums = []
        v = QVBoxLayout(self)
        v.setContentsMargins(18, 16, 10, 4)
        v.setSpacing(8)
        self.title = styled(QLabel(title), 24, bold=True)
        self.count = styled(QLabel(), 12, "Sub")
        row = [self.title, 10, self.count, "stretch"]
        self.sort = None
        if sortable:
            self.sort = combo(self.SORTS)
            self.sort.setFixedWidth(150)
            self.sort.setCurrentText(page.win.prefs.get("AlbumSort") or "Artist")
            self.sort.currentTextChanged.connect(self._resort)
            row += [styled(QLabel("Sort by"), 12, "Sub"), self.sort]
        v.addLayout(hbox(*row))
        self.hint = QFrame()
        hl = QHBoxLayout(self.hint)
        hl.setContentsMargins(0, 0, 0, 0)
        self.hint_text = styled(QLabel(), 12, "Sub")
        self.b_fill = button("Look up their albums", h=26)
        hl.addWidget(self.hint_text)
        hl.addWidget(self.b_fill)
        hl.addStretch(1)
        self.b_fill.clicked.connect(page.fill_missing_albums)
        v.addWidget(self.hint)
        self.grid = AlbumGrid(page)
        v.addWidget(self.grid, 1)
        self.empty = styled(QLabel(), 14, "Sub")
        self.empty.setAlignment(Qt.AlignCenter)
        self.empty.setWordWrap(True)
        v.addWidget(self.empty, 1)

    def set_albums(self, albums, recent=False):
        self.albums = list(albums)
        if recent:
            self.grid.set_albums(self.albums)
        else:
            self._resort()
        self.count.setText(f"{len(self.albums)} album" + ("s" if len(self.albums) != 1 else ""))
        self.empty.setVisible(not self.albums)
        self.grid.setVisible(bool(self.albums))
        self.empty.setText("No music yet.\nDownload something, or add your music folders on the Tags & sorting page.")
        n = sum(1 for t in self.page.coll.tracks if not (t.get("album") or "").strip())
        self.hint.setVisible(bool(n) and not recent)
        self.hint_text.setText(f"{n} song" + ("s have" if n != 1 else " has") + " no album tag (they sit under "
                               "'Unknown Album').")

    def _resort(self):
        if self.sort is None:
            return
        s = self.sort.currentText()
        self.page.win.prefs["AlbumSort"] = s
        key = {"Artist": lambda a: (CL.sort_key(a.artist), a.unknown, CL.sort_key(a.title)),
               "Title": lambda a: (a.unknown, CL.sort_key(a.title)),
               "Year": lambda a: (-(int(a.year) if a.year.isdigit() else 0), CL.sort_key(a.artist)),
               "Recently added": lambda a: -a.added}[s]
        self.grid.show_year = s == "Year"
        self.grid.set_albums(sorted(self.albums, key=key))


class ArtistList(QListWidget):
    def __init__(self, page):
        super().__init__()
        self.page = page
        self.setFrameShape(QFrame.NoFrame)
        self.setIconSize(QSize(34, 34))
        self.setUniformItemSizes(True)
        self.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.setStyleSheet(f"""QListWidget {{ background: transparent; border: none; }}
QListWidget::item {{ padding: 5px 6px; border-radius: 8px; color: {qc('Text').name()}; }}
QListWidget::item:hover {{ background: {qc('NavHover').name(QColor.HexArgb)}; }}
QListWidget::item:selected {{ background: {col('Accent', 60).name(QColor.HexArgb)}; color: {qc('Text').name()}; }}""")

    def avatar(self, e):
        a = next((a for a, _ts in e["albums"] if a.cover.get("cover")), e["albums"][0][0])
        img = self.page.covers.image(a.cover)
        n = 34 * 2
        pm = QPixmap(n, n)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        draw_cover(p, QRectF(1, 1, n - 2, n - 2), img, round_=True)
        p.end()
        pm.setDevicePixelRatio(2)
        return QIcon(pm), img is not None


class ArtistsPage(QWidget):
    def __init__(self, page):
        super().__init__()
        self.page = page
        self.entries = []
        self.current = None
        h = QHBoxLayout(self)
        h.setContentsMargins(8, 10, 0, 0)
        h.setSpacing(0)
        self.list = ArtistList(page)
        self.list.setFixedWidth(230)
        h.addWidget(self.list)
        line = QFrame()
        line.setFixedWidth(1)
        line.setStyleSheet(f"background: {qc('Border').name()};")
        h.addWidget(line)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll.viewport().setAutoFillBackground(False)
        h.addWidget(self.scroll, 1)
        self.list.currentRowChanged.connect(self._pick)
        self.tables = []
        self.covers = []

    def set_entries(self, entries, keep=None):
        self.entries = list(entries)
        self.list.blockSignals(True)
        self.list.clear()
        self.pending_icons = set()
        for i, e in enumerate(self.entries):
            it = QListWidgetItem(e["name"])
            it.setSizeHint(QSize(200, 44))
            icon, ok = self.list.avatar(e)
            it.setIcon(icon)
            if not ok:
                self.pending_icons.add(i)
            self.list.addItem(it)
        self.list.blockSignals(False)
        names = [e["name"].lower() for e in self.entries]
        want = (keep or self.current or "").lower()
        row = names.index(want) if want in names else (0 if names else -1)
        self.list.setCurrentRow(row)
        if row >= 0:
            self._pick(row)
        else:
            self.scroll.setWidget(QWidget())

    def refresh_icons(self):
        for i in sorted(getattr(self, "pending_icons", ())):
            if i < self.list.count() and i < len(self.entries):
                icon, ok = self.list.avatar(self.entries[i])
                if ok:
                    self.list.item(i).setIcon(icon)
                    self.pending_icons.discard(i)
        for cv, a in self.covers:
            cv.set_images([self.page.covers.image(a.cover)])

    def showEvent(self, e):
        super().showEvent(e)
        self.refresh_icons()

    def select(self, name):
        names = [e["name"].lower() for e in self.entries]
        if name.lower() in names:
            self.list.setCurrentRow(names.index(name.lower()))

    def _pick(self, row):
        if not (0 <= row < len(self.entries)):
            return
        e = self.entries[row]
        self.current = e["name"]
        page = self.page
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(26, 14, 22, 24)
        v.setSpacing(16)
        name = styled(QLabel(e["name"]), 28, bold=True)
        nalb = sum(1 for a, _ in e["albums"] if not a.unknown)
        meta = styled(QLabel(f"{nalb} album" + ("s" if nalb != 1 else "") + f"  ·  {e['count']} song"
                             + ("s" if e["count"] != 1 else "")), 13, "Sub")
        b_play = page.text_button("play", "Play", "primary")
        b_shuf = page.text_button("shuffle", "Shuffle")
        tracks = [t for _a, ts in e["albums"] for t in ts]
        b_play.clicked.connect(lambda: page.play_list(tracks, 0, e["name"]))
        b_shuf.clicked.connect(lambda: page.play_list(tracks, None, e["name"], shuffle=True))
        v.addWidget(name)
        v.addWidget(meta)
        v.addLayout(hbox(b_play, b_shuf, "stretch"))
        self.tables, self.covers = [], []
        for a, ts in e["albums"]:
            blk = QHBoxLayout()
            blk.setSpacing(18)
            cv = CoverView(150, 10)
            cv.setCursor(Qt.PointingHandCursor)
            cv.mousePressEvent = lambda ev, a=a: page.open_album(a)
            cv.set_images([page.covers.image(a.cover)])
            self.covers.append((cv, a))
            col_ = QVBoxLayout()
            col_.setSpacing(2)
            t = styled(Clickable(a.title), 17, bold=True)
            t.clicked.connect(lambda a=a: page.open_album(a))
            col_.addWidget(t)
            col_.addWidget(styled(QLabel("  ·  ".join(x for x in (a.year, a.genre) if x) or " "), 12, "Sub"))
            col_.addSpacing(6)
            tb = SongTable(page, ["num", "title", "time"], header=False, fit=True)
            tb.set_rows(ts, e["name"])
            col_.addWidget(tb)
            col_.addStretch(1)
            self.tables.append(tb)
            blk.addWidget(cv, 0, Qt.AlignTop)
            blk.addLayout(col_, 1)
            v.addLayout(blk)
        v.addStretch(1)
        self.scroll.setWidget(w)
        w.setAutoFillBackground(False)


class SongsPage(QWidget):
    """Songs: every song (with a filter and 'Show' for the old Tags & sorting checks), one folder of yours, or
    the songs of one download."""

    SHOWS = ["All songs", "Added in the last 7 days", "Missing cover art", "Missing album", "Missing title / artist",
             "Low quality (under 256 kbps)", "Possible duplicates"]

    def __init__(self, page):
        super().__init__()
        self.page = page
        self.all, self.rows, self.what = [], [], ("all", None)
        v = QVBoxLayout(self)
        v.setContentsMargins(18, 16, 10, 4)
        v.setSpacing(8)
        self.title = styled(QLabel("Songs"), 24, bold=True)
        self.count = styled(QLabel(), 12, "Sub")
        self.show = combo(self.SHOWS)
        self.show.setFixedWidth(230)
        self.show.setToolTip("Show only songs that need a fix (then select them and use Get Info)")
        self.filter = line_edit("", "Filter")
        self.filter.setFixedWidth(200)
        self.b_back = page.icon_button("back", "Back")
        self.b_back.clicked.connect(page.back)
        v.addLayout(hbox(self.b_back, self.title, 10, self.count, "stretch", self.show, self.filter))
        self.table = SongTable(page, ["title", "artist", "album", "time", "bpm", "key", "genre", "year"], numbers="",
                               sortable=True)
        self.table.horizontalHeader().setSortIndicator(-1, Qt.AscendingOrder)
        v.addWidget(self.table, 1)
        self.empty = styled(QLabel(""), 13, "Sub")
        self.empty.setAlignment(Qt.AlignCenter)
        self.empty.setWordWrap(True)
        v.addWidget(self.empty)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(150)
        self.timer.timeout.connect(self.apply)
        self.filter.textChanged.connect(lambda *_: self.timer.start())
        self.show.currentIndexChanged.connect(lambda *_: self.apply())

    def set_songs(self, songs):
        self.all = list(songs)
        if self.what[0] == "all":
            self.rows = self.all
            self.apply()
        elif self.what[0] == "folder":
            self.show_folder(self.what[1])

    def show_all(self):
        self.what = ("all", None)
        self.title.setText("Songs")
        self.b_back.hide()
        self.show.show()
        self.rows = self.all
        self.apply()

    def show_folder(self, folder):
        self.what = ("folder", folder)
        self.title.setText(Path(folder).name or folder)
        self.b_back.hide()
        self.show.show()
        f = str(Path(folder)).rstrip("/\\")
        self.rows = [t for t in self.all if t["path"].startswith(f + "/") or t["path"].startswith(f + "\\")]
        self.apply()

    def show_rows(self, rows, name):
        self.what = ("rows", name)
        self.title.setText(name)
        self.b_back.show()
        self.show.hide()
        self.rows = list(rows)
        self.apply()

    def apply(self):
        import time as _t
        from . import library as L
        rows = self.rows
        sh = self.show.currentText() if self.show.isVisible() else "All songs"
        if sh == "Added in the last 7 days":
            rows = [t for t in rows if t.get("added", 0) > _t.time() - 7 * 86400]
        elif sh == "Missing cover art":
            rows = [t for t in rows if not t.get("cover")]
        elif sh == "Missing album":
            rows = [t for t in rows if not t.get("album")]
        elif sh == "Missing title / artist":
            rows = [t for t in rows if not t.get("title") or not t.get("artist")]
        elif sh.startswith("Low quality"):
            rows = [t for t in rows if L.low_quality(t)]
        elif sh == "Possible duplicates":
            keys = L.duplicate_keys(rows)
            rows = sorted([t for t in rows if L.norm_key(t) in keys], key=L.norm_key)
        q = self.filter.text().strip().lower()
        if q:
            rows = [t for t in rows if q in " ".join((t.get("title") or "", t.get("artist") or "", t.get("album") or "",
                                                       t.get("genre") or "", Path(t["path"]).name)).lower()]
        sb = self.table.m.sorted_by
        self.table.set_rows(rows, self.title.text())
        if sb and sh != "Possible duplicates":
            self.table.m.sort(*sb)
        n = len(rows)
        self.count.setText(f"{n} song" + ("s" if n != 1 else "") + (f" of {len(self.rows)}" if n != len(self.rows) else ""))
        self.empty.setText("" if rows else ("Nothing matches." if self.rows else
                                            "No songs here yet." if self.what[0] != "folder" else
                                            "No songs found in this folder (yet) - the Library may still be reading it."))
        self.empty.setVisible(not rows)


class SearchPage(QWidget):
    def __init__(self, page):
        super().__init__()
        self.page = page
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(self.scroll)
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(18, 16, 18, 18)
        v.setSpacing(10)
        self.title = styled(QLabel(), 24, bold=True)
        v.addWidget(self.title)
        self.h_art = styled(QLabel("Artists"), 15, bold=True)
        self.artists = QListWidget()
        self.artists.setViewMode(QListView.IconMode)
        self.artists.setFlow(QListView.LeftToRight)
        self.artists.setWrapping(False)
        self.artists.setMovement(QListView.Static)
        self.artists.setIconSize(QSize(84, 84))
        self.artists.setGridSize(QSize(118, 122))
        self.artists.setFixedHeight(132)
        self.artists.setFrameShape(QFrame.NoFrame)
        self.artists.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.artists.setStyleSheet("QListWidget { background: transparent; border: none; }"
                                   "QListWidget::item { border-radius: 10px; }")
        self.artists.itemClicked.connect(lambda it: page.open_artist(it.text()))
        self.h_alb = styled(QLabel("Albums"), 15, bold=True)
        self.albums = AlbumGrid(page, row=True, cover=140)
        self.h_song = styled(QLabel("Songs"), 15, bold=True)
        self.songs = SongTable(page, ["title", "artist", "album", "time"], numbers="", fit=True)
        self.none = styled(QLabel("Nothing found."), 14, "Sub")
        for x in (self.h_art, self.artists, self.h_alb, self.albums, self.h_song, self.songs, self.none):
            v.addWidget(x)
        v.addStretch(1)
        self.scroll.setWidget(w)

    def show_results(self, q):
        arts, albs, songs = self.page.coll.search(q)
        self.title.setText(f"Results for \u201c{q}\u201d")
        self.artists.clear()
        al = ArtistList(self.page)
        for e in arts[:30]:
            it = QListWidgetItem(e["name"])
            icon, _ok = al.avatar(e)
            it.setIcon(icon)
            it.setTextAlignment(Qt.AlignHCenter | Qt.AlignTop)
            self.artists.addItem(it)
        al.deleteLater()
        self.albums.set_albums(albs[:40])
        self.songs.set_rows(songs[:100], f"Search: {q}")
        for wdg, show in ((self.h_art, arts), (self.artists, arts), (self.h_alb, albs), (self.albums, albs),
                          (self.h_song, songs), (self.songs, songs)):
            wdg.setVisible(bool(show))
        self.none.setVisible(not (arts or albs or songs))


# ---------------------------------------------------------------- sidebar
def side_css():
    return f"""QListWidget {{ background: transparent; border: none; outline: none; }}
QListWidget::item {{ padding: 4px 6px; border-radius: 7px; color: {qc('Text').name()}; }}
QListWidget::item:hover {{ background: {qc('NavHover').name(QColor.HexArgb) if not light() else 'rgba(255,255,255,0.7)'}; }}
QListWidget::item:selected {{ background: {col('Accent', 70 if not light() else 55).name(QColor.HexArgb)};
    color: {qc('Text').name()}; }}
QListWidget QLineEdit {{ padding: 1px 4px; }}"""


class SideList(QListWidget):
    """Library sections and playlists. Drop songs on a playlist to add them, or on New Playlist."""

    def __init__(self, page):
        super().__init__()
        self.page = page
        self.hover_drop = None
        self.setFrameShape(QFrame.NoFrame)
        self.setIconSize(QSize(17, 17))
        self.setDragDropMode(QAbstractItemView.DropOnly)
        self.setAcceptDrops(True)
        self.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.setStyleSheet(side_css())

    def _target(self, pos):
        it = self.itemAt(pos)
        return it if item_data(it)[0] in ("pl", "new") else None

    def dragEnterEvent(self, e):
        if read_mime(e.mimeData()) is not None:
            e.acceptProposedAction()
        else:
            e.ignore()

    def dragMoveEvent(self, e):
        it = self._target(e.position().toPoint())
        if it is not None and read_mime(e.mimeData()) is not None:
            e.acceptProposedAction()
            if self.hover_drop is not it:
                self.hover_drop = it
                self.viewport().update()
        else:
            e.ignore()
            self.hover_drop = None
            self.viewport().update()

    def dragLeaveEvent(self, e):
        self.hover_drop = None
        self.viewport().update()

    def dropEvent(self, e):
        it = self._target(e.position().toPoint())
        data = read_mime(e.mimeData())
        self.hover_drop = None
        self.viewport().update()
        if it is None or not data:
            e.ignore()
            return
        e.setDropAction(Qt.CopyAction)
        e.accept()
        kind, arg = item_data(it)
        if kind == "pl":
            self.page.add_to_playlist(arg, data.get("paths", []))
        else:
            self.page.new_playlist(data.get("paths", []))

    def paintEvent(self, e):
        super().paintEvent(e)
        if self.hover_drop is not None:
            p = QPainter(self.viewport())
            p.setRenderHint(QPainter.Antialiasing)
            p.setPen(QPen(col("Accent"), 2))
            p.drawRoundedRect(QRectF(self.visualItemRect(self.hover_drop)).adjusted(1, 1, -1, -1), 7, 7)


# ---------------------------------------------------------------- Up Next
class QueueList(QListWidget):
    reordered = Signal(list)

    def __init__(self, page, movable):
        super().__init__()
        self.page = page
        self.setFrameShape(QFrame.NoFrame)
        self.setIconSize(QSize(34, 34))
        self.setUniformItemSizes(True)
        self.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.setWordWrap(False)
        self.setTextElideMode(Qt.ElideRight)
        if movable:
            self.setDragDropMode(QAbstractItemView.InternalMove)
            self.setDefaultDropAction(Qt.MoveAction)
        self.setStyleSheet(f"""QListWidget {{ background: transparent; border: none; }}
QListWidget::item {{ padding: 3px 4px; border-radius: 7px; color: {qc('Text').name()}; }}
QListWidget::item:hover {{ background: {qc('NavHover').name(QColor.HexArgb) if not light() else 'rgba(255,255,255,0.7)'}; }}
QListWidget::item:selected {{ background: {col('Accent', 60).name(QColor.HexArgb)}; color: {qc('Text').name()}; }}""")

    def dropEvent(self, e):
        super().dropEvent(e)
        self.reordered.emit([self.item(i).data(Qt.UserRole) for i in range(self.count())])


class UpNextPanel(QFrame):
    def __init__(self, page):
        super().__init__()
        self.page = page
        self.setObjectName("card")
        self.setFixedWidth(290)
        v = QVBoxLayout(self)
        v.setContentsMargins(12, 12, 8, 10)
        v.setSpacing(6)
        self.b_clear = button("Clear", "ghost", h=26)
        v.addLayout(hbox(styled(QLabel("Up Next"), 17, bold=True), "stretch", self.b_clear))
        self.h_user = styled(QLabel("Playing Next"), 12, "Hot", bold=True)
        self.user = QueueList(page, True)
        self.h_ctx = styled(QLabel(), 12, "Hot", bold=True)
        self.h_ctx.setWordWrap(True)
        self.ctx = QueueList(page, False)
        self.empty = styled(QLabel("Nothing up next.\nRight-click a song > Play Next or Add to Queue."), 12, "Sub")
        self.empty.setWordWrap(True)
        for x in (self.h_user, self.user, self.h_ctx):
            v.addWidget(x)
        v.addWidget(self.ctx, 1)
        v.addWidget(self.empty)
        v.addStretch(0)
        self.b_clear.clicked.connect(page.clear_up_next)
        self.user.itemDoubleClicked.connect(lambda it: page.jump("user", self.user.row(it)))
        self.ctx.itemDoubleClicked.connect(lambda it: page.jump("context", self.ctx.row(it)))
        self.user.reordered.connect(page.reorder_user)
        self.user.customContextMenuRequested.connect(lambda pos: self._menu(self.user, "user", pos))
        self.ctx.customContextMenuRequested.connect(lambda pos: self._menu(self.ctx, "context", pos))

    def _menu(self, lst, section, pos):
        it = lst.itemAt(pos)
        if it is None:
            return
        i = lst.row(it)
        m = QMenu(self)
        m.addAction("Play now", lambda: self.page.jump(section, i))
        m.addAction("Remove from Up Next", lambda: self.page.remove_up_next(section, i))
        m.exec(lst.viewport().mapToGlobal(pos))

    def _item(self, path):
        t = self.page.coll.by_path.get(path) or {"path": path, "title": Path(path).stem}
        it = QListWidgetItem(f"{name_of(t)}\n{t.get('artist') or ''}")
        a = self.page.coll.album_of(t)
        img = self.page.covers.image(a.cover if a else t)
        n = 68
        pm = QPixmap(n, n)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        draw_cover(p, QRectF(0, 0, n, n), img, 10)
        p.end()
        pm.setDevicePixelRatio(2)
        it.setIcon(QIcon(pm))
        it.setData(Qt.UserRole, path)
        it.setSizeHint(QSize(240, 44))
        it.setToolTip(path)
        return it

    def refresh(self):
        user, rest = self.page.queue.upcoming()
        for lst, paths in ((self.user, user), (self.ctx, rest[:150])):
            lst.clear()
            for p in paths:
                lst.addItem(self._item(p))
        self.h_user.setVisible(bool(user))
        self.user.setVisible(bool(user))
        self.user.setFixedHeight(min(len(user), 5) * 44 + 6 if user else 0)
        src = self.page.queue.source
        self.h_ctx.setText(f"Continue playing from {src}" if src else "Continue playing")
        self.h_ctx.setVisible(bool(rest))
        self.ctx.setVisible(bool(rest))
        self.empty.setVisible(not user and not rest)
        self.b_clear.setEnabled(bool(user or rest))


# ---------------------------------------------------------------- player bar
class PlayerBar(QFrame):
    """iTunes-style: transport on the left, the 'LCD' with cover, title and the timeline in the middle,
    volume and Up Next on the right."""

    def __init__(self, page):
        super().__init__()
        self.page = page
        self.setObjectName("card")
        self.seeking = False
        h = QHBoxLayout(self)
        h.setContentsMargins(12, 8, 12, 8)
        h.setSpacing(6)
        self.b_shuf = page.icon_button("shuffle", "Shuffle", 30, check=True)
        self.b_prev = page.icon_button("prev", "Previous", 34)
        self.b_play = button("", "primary", w=44, h=38)
        self.b_play.setIconSize(QSize(18, 18))
        self.b_play.setIcon(page.icon("play", qc("OnAccent").name(), 18))
        self.b_next = page.icon_button("next", "Next", 34)
        self.b_rep = page.icon_button("repeat", "Repeat: off", 30, check=True)
        for b in (self.b_shuf, self.b_prev, self.b_play, self.b_next, self.b_rep):
            h.addWidget(b)
        h.addSpacing(10)
        lcd = QFrame()
        lcd.setObjectName("lcd")
        lcd.setStyleSheet(f"QFrame#lcd {{ background: {qc('Input').name() if light() else 'rgba(5, 9, 26, 0.55)'};"
                          f" border: 1px solid {qc('Border').name()}; border-radius: 10px; }}")
        lh = QHBoxLayout(lcd)
        lh.setContentsMargins(6, 5, 12, 5)
        lh.setSpacing(10)
        self.cover = CoverView(46, 6)
        self.cover.setCursor(Qt.PointingHandCursor)
        self.cover.setToolTip("Now Playing")
        self.cover.mousePressEvent = lambda e: page.show_now_playing()
        lh.addWidget(self.cover)
        mid = QVBoxLayout()
        mid.setSpacing(1)
        self.title = styled(ElidedLabel("Not playing"), 13, bold=True)
        self.title.setAlignment(Qt.AlignCenter)
        self.sub = ElidedLabel("")
        styled(self.sub, 12, "Sub")
        self.sub.setAlignment(Qt.AlignCenter)
        self.sub.setCursor(Qt.PointingHandCursor)
        self.sub.mousePressEvent = lambda e: page.open_now_album()
        self.t0, self.t1 = styled(QLabel("0:00"), 11, "Sub"), styled(QLabel("0:00"), 11, "Sub")
        for t in (self.t0, self.t1):
            t.setFixedWidth(t.fontMetrics().horizontalAdvance("-00:00") + 4)
        self.t1.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.seek = SeekSlider(1000)                   # the plain timeline (the waveform was too busy here)
        mid.addWidget(self.title)
        mid.addWidget(self.sub)
        mid.addLayout(hbox(self.t0, self.seek, self.t1, spacing=6))
        lh.addLayout(mid, 1)
        h.addWidget(lcd, 1)
        h.addSpacing(10)
        spk = QLabel()
        spk.setPixmap(page.icon("speaker", qc("Sub").name(), 16).pixmap(QSize(16, 16)))
        h.addWidget(spk)
        self.vol = SeekSlider(100)
        self.vol.setFixedWidth(96)
        h.addWidget(self.vol)
        h.addSpacing(4)
        self.b_queue = page.icon_button("queue", "Up Next", 34, check=True)
        h.addWidget(self.b_queue)
        self.b_play.clicked.connect(page.toggle_play)
        self.b_prev.clicked.connect(lambda: page.lib.step(-1))
        self.b_next.clicked.connect(lambda: page.lib.step(1))
        self.b_shuf.clicked.connect(page.toggle_shuffle)
        self.b_rep.clicked.connect(page.cycle_repeat)
        self.b_queue.toggled.connect(page.show_up_next)
        self.seek.sliderPressed.connect(lambda: setattr(self, "seeking", True))
        self.seek.sliderReleased.connect(self._release)
        self.vol.valueChanged.connect(page.set_volume)

    def _release(self):
        self.seeking = False
        self.page.lib.do_seek(self.seek.value())


# ---------------------------------------------------------------- Now Playing
class NowPlaying(QWidget):
    """Full-size: the cover big, the song, the timeline and the controls, over a soft blur of the artwork
    with the visualizer moving behind it."""

    def __init__(self, page):
        super().__init__()
        self.page = page
        self.img = None
        self.blur = None
        self._bg = None
        self.seeking = False
        self.setObjectName("np")                   # the moving background behind it needn't be redrawn
        grid = QGridLayout(self)
        grid.setContentsMargins(0, 0, 0, 0)
        from .backdrop import Visualizer
        win = page.win
        # the visualizer is placed by hand inside the rounded corners and draws this page's background itself,
        # so it is solid: its 30 frames a second don't make Qt redraw everything underneath
        self.viz = Visualizer(win.audible_samples, big=True)
        self.viz.setParent(self)
        self.viz.setAttribute(Qt.WA_OpaquePaintEvent)
        self.viz.under = lambda: (self._ensure_bg(), self.viz.pos())
        self.viz.lower()
        self.viz.show()
        content = QWidget()
        grid.addWidget(content, 0, 0)
        v = QVBoxLayout(content)
        v.setContentsMargins(22, 16, 22, 18)
        self.b_close = page.icon_button("down", "Back to the library", 36)
        v.addLayout(hbox(self.b_close, "stretch"))
        v.addStretch(1)
        row = QHBoxLayout()
        row.setSpacing(40)
        row.addStretch(1)
        self.cover = CoverView(340, 14)
        row.addWidget(self.cover, 0, Qt.AlignVCenter)
        info = QVBoxLayout()
        info.setSpacing(6)
        info.addStretch(1)
        info.addWidget(styled(QLabel("NOW PLAYING"), 11, "Hot", title=True))
        self.title = styled(QLabel(), 30, bold=True)
        self.title.setWordWrap(True)
        self.title.setMaximumWidth(460)
        self.artist = styled(Clickable(), 18, "Accent")
        self.album = styled(Clickable(), 14, "Sub")
        info.addWidget(self.title)
        info.addWidget(self.artist)
        info.addWidget(self.album)
        info.addSpacing(18)
        self.seek = SeekSlider(1000)
        self.t0, self.t1 = styled(QLabel("0:00"), 12, "Sub"), styled(QLabel("0:00"), 12, "Sub")
        self.t1.setAlignment(Qt.AlignRight)
        sk = QWidget()
        sk.setFixedWidth(420)
        sl = QVBoxLayout(sk)
        sl.setContentsMargins(0, 0, 0, 0)
        sl.setSpacing(2)
        sl.addWidget(self.seek)
        sl.addLayout(hbox(self.t0, "stretch", self.t1))
        info.addWidget(sk)
        info.addSpacing(8)
        self.b_shuf = page.icon_button("shuffle", "Shuffle", 38, check=True)
        self.b_prev = page.icon_button("prev", "Previous", 44)
        self.b_play = button("", "primary", w=62, h=50)
        self.b_play.setIconSize(QSize(24, 24))
        self.b_play.setIcon(page.icon("play", qc("OnAccent").name(), 24))
        self.b_next = page.icon_button("next", "Next", 44)
        self.b_rep = page.icon_button("repeat", "Repeat", 38, check=True)
        tr = QWidget()
        tr.setFixedWidth(420)
        tr.setLayout(hbox("stretch", self.b_shuf, 8, self.b_prev, self.b_play, self.b_next, 8, self.b_rep, "stretch",
                          spacing=10))
        info.addWidget(tr)
        info.addStretch(1)
        row.addLayout(info)
        row.addStretch(1)
        v.addLayout(row)
        v.addStretch(1)
        self.next_lb = styled(Clickable(), 12, "Sub")
        self.next_lb.setAlignment(Qt.AlignRight)
        v.addWidget(self.next_lb)
        self.b_close.clicked.connect(page.close_now_playing)
        self.b_play.clicked.connect(page.toggle_play)
        self.b_prev.clicked.connect(lambda: page.lib.step(-1))
        self.b_next.clicked.connect(lambda: page.lib.step(1))
        self.b_shuf.clicked.connect(page.toggle_shuffle)
        self.b_rep.clicked.connect(page.cycle_repeat)
        self.artist.clicked.connect(lambda: page.go_now("artist"))
        self.album.clicked.connect(lambda: page.go_now("album"))
        self.next_lb.clicked.connect(lambda: (page.close_now_playing(), page.player.b_queue.setChecked(True)))
        self.seek.sliderPressed.connect(lambda: setattr(self, "seeking", True))
        self.seek.sliderReleased.connect(self._release)

    def _release(self):
        self.seeking = False
        self.page.lib.do_seek(self.seek.value())

    def showEvent(self, e):
        super().showEvent(e)
        if self.viz.follow is None:                 # reuse the sidebar visualizer's analysis
            self.viz.follow = getattr(self.page.win, "viz", None)

    def set_image(self, img):
        self.img = img
        self.blur = None
        if img is not None and not img.isNull():
            small = img.scaled(14, 14, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
            self.blur = small.scaled(140, 140, Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        self.cover.set_images([img])
        self._bg = None
        self.update()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._bg = None
        self.viz.setGeometry(self.rect().adjusted(16, 16, -16, -16))
        n = int(max(180, min(400, self.height() * 0.55, self.width() * 0.36)))
        self.cover.setFixedSize(n, n)

    def _ensure_bg(self):
        """The finished background as one picture (rebuilt only for a new cover or size)."""
        dpr = self.devicePixelRatioF()
        if self._bg is None or self._bg.size() != self.size() * dpr:
            self._bg = QPixmap(int(self.width() * dpr), int(self.height() * dpr))
            self._bg.setDevicePixelRatio(dpr)
            self._bg.fill(Qt.transparent)
            pp = QPainter(self._bg)
            self._render_bg(pp)
            pp.end()
        return self._bg

    def paintEvent(self, e):
        QPainter(self).drawPixmap(0, 0, self._ensure_bg())

    def _render_bg(self, p):
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        r = QRectF(self.rect())
        path = QPainterPath()
        path.addRoundedRect(r.adjusted(0.5, 0.5, -0.5, -0.5), 16, 16)
        p.setRenderHint(QPainter.Antialiasing)
        p.setClipPath(path)
        if self.blur is not None:
            k = max(r.width(), r.height())
            p.drawImage(QRectF(r.center().x() - k * 0.75, r.center().y() - k * 0.75, k * 1.5, k * 1.5), self.blur)
        else:
            g = QLinearGradient(r.topLeft(), r.bottomRight())
            g.setColorAt(0, QColor("#E6EEFF") if light() else QColor("#0C1435"))
            g.setColorAt(1, QColor("#F6E6FF") if light() else QColor("#160E36"))
            p.fillRect(r, g)
        if light():
            p.fillRect(r, QColor(255, 255, 255, 175))
        else:
            g = QLinearGradient(r.topLeft(), r.bottomLeft())
            g.setColorAt(0, QColor(4, 7, 22, 190))
            g.setColorAt(1, QColor(4, 7, 22, 225))
            p.fillRect(r, g)
        p.setClipping(False)
        p.setPen(QPen(col("Border"), 1))
        p.drawPath(path)


# ---------------------------------------------------------------- the page
class ListeningView(QWidget):
    def __init__(self, lib):
        super().__init__()
        self.lib = lib                          # the LibraryPage (player, queue, tags)
        self.win = lib.win
        self.queue = lib.queue
        self.covers = CoverCache()
        self.coll = CL.Collection([])
        self.playlists = CL.Playlists(PLAYLISTS_FILE)
        self.dirty = True
        self.history = []
        self.where = ("albums", None)
        self._icons = {}
        self.now_img_for = None

        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(10)
        self.player = PlayerBar(self)
        v.addWidget(self.player)
        self.mode = QStackedWidget()
        v.addWidget(self.mode, 1)

        browse = QWidget()
        bh = QHBoxLayout(browse)
        bh.setContentsMargins(0, 0, 0, 0)
        bh.setSpacing(10)
        self.search = line_edit("", "Search")       # kept for the code that clears it; search is the top bar now
        self.search.hide()
        self.side = SideList(self)                  # lives in the window's sidebar
        content, cl = card(margins=(0, 0, 0, 0), spacing=0)
        self.pages = QStackedWidget()
        cl.addWidget(self.pages)
        bh.addWidget(content, 1)
        self.upnext = UpNextPanel(self)
        self.upnext.hide()
        bh.addWidget(self.upnext)
        self.info = QFrame()
        self.info.setObjectName("card")
        self.info.setFixedWidth(330)
        il = QVBoxLayout(self.info)
        il.setContentsMargins(12, 10, 10, 10)
        il.setSpacing(6)
        self.info_cap = styled(QLabel("GET INFO"), 11, "Hot", title=True)
        b_close = button("Close", "ghost", h=26)
        b_close.clicked.connect(lambda: self.show_info(False))
        il.addLayout(hbox(self.info_cap, "stretch", b_close))
        il.addWidget(lib.editor, 1)
        self.info.hide()
        bh.addWidget(self.info)
        QShortcut(QKeySequence("Ctrl+I"), self, activated=lambda: self.show_info(True),
                  context=Qt.WidgetWithChildrenShortcut)
        self.mode.addWidget(browse)
        self.now = NowPlaying(self)
        self.mode.addWidget(self.now)

        self.p_recent = GridPage(self, "Recently Added", sortable=False)
        self.p_albums = GridPage(self, "Albums")
        self.p_artists = ArtistsPage(self)
        self.p_songs = SongsPage(self)
        self.p_album = AlbumPage(self)
        self.p_playlist = PlaylistPage(self)
        self.p_search = SearchPage(self)
        from .pages import HistoryPage
        self.p_history = HistoryPage(self)
        for pg in (self.p_recent, self.p_albums, self.p_artists, self.p_songs, self.p_album, self.p_playlist,
                   self.p_search, self.p_history):
            self.pages.addWidget(pg)

        self.build_side()
        self.side.itemClicked.connect(self._side_clicked)
        self.side.itemChanged.connect(self._side_renamed)
        self.side.customContextMenuRequested.connect(self._side_menu)
        self.search_timer = QTimer(self)
        self.search_timer.setSingleShot(True)
        self.search_timer.setInterval(220)
        self.search_timer.timeout.connect(self._search)
        self.search.textChanged.connect(lambda *_: self.search_timer.start())
        self.covers.ready.connect(self._covers_ready)
        QShortcut(QKeySequence(Qt.Key_Space), self, activated=self.toggle_play, context=Qt.WidgetWithChildrenShortcut)
        QShortcut(QKeySequence.Find, self, activated=self.focus_filter, context=Qt.WidgetWithChildrenShortcut)
        self.player.vol.setValue(lib.vol.value())
        self.apply_prefs()
        self.sync_now()

    def use_music_folder(self, mf):
        """Playlist paths in the music folder are stored relative to it, with a copy in its App data."""
        self.playlists.set_root(mf.root, mf.data / "playlists.json")
        self.build_side()
        if self.where[0] == "pl":
            self.p_playlist.show_playlist(self.where[1])

    def save_download_playlist(self, name, source, service, entries, full):
        """A downloaded playlist / album / set: make it, or update the one from the same link. full = entries is
        the whole list in order (else the new songs are added at the end). Returns (playlist, made)."""
        pls = self.playlists
        pl = pls.by_source(source)
        made = pl is None
        if made:
            pl = pls.create(name, entries)
            pl.update(source=source, service=service, updated=time.time())
        else:
            if full:
                pl["paths"] = list(entries)
            else:
                pl["paths"] += [e for e in entries if e not in pl["paths"]]
            pl["updated"] = time.time()
        pls.save()
        self.build_side()
        self.playlist_changed(pl["id"])
        return pl, made

    def apply_prefs(self):
        p = self.win.prefs
        self.queue.shuffle = bool(p.get("Shuffle"))
        self.queue.repeat = p.get("Repeat") if p.get("Repeat") in CL.PlayQueue.REPEATS else "off"
        sort = p.get("AlbumSort") if p.get("AlbumSort") in GridPage.SORTS else "Artist"
        if self.p_albums.sort.currentText() != sort:
            self.p_albums.sort.setCurrentText(sort)
        self.sync_modes()

    # ------------------------------------------------------------ building blocks
    def icon(self, kind, color, size=18):
        k = (kind, color, size)
        if k not in self._icons:
            self._icons[k] = draw_icon(kind, color, size)
        return self._icons[k]

    def icon_button(self, kind, tip, size=32, check=False):
        b = button("", "ghost", w=size, h=size)
        b.setIcon(self.icon(kind, qc("Text").name(), max(14, int(size * 0.5))))
        b.setIconSize(QSize(max(14, int(size * 0.5)), max(14, int(size * 0.5))))
        b.setToolTip(tip)
        b.setCheckable(check)
        b.setStyleSheet(self._ghost_css(size))
        return b

    def _ghost_css(self, size):
        on = col("Accent", 55 if not light() else 45).name(QColor.HexArgb)
        hov = col("Accent", 30).name(QColor.HexArgb)
        return (f"QPushButton {{ background: transparent; border: none; border-radius: {size // 2}px; padding: 0; }}"
                f"QPushButton:hover {{ background: {hov}; }}"
                f"QPushButton:checked {{ background: {on}; }}")

    def text_button(self, kind, text, style="secondary"):
        b = button(f" {text}", style, h=32)
        color = qc("OnAccent").name() if style == "primary" else qc("Text").name()
        b.setIcon(self.icon(kind, color, 14))
        b.setIconSize(QSize(14, 14))
        b.setMinimumWidth(104)
        return b

    def build_side(self, select=None):
        s = self.side
        s.blockSignals(True)
        s.clear()

        def head(text):
            it = QListWidgetItem(text.upper())
            it.setFlags(Qt.NoItemFlags)
            it.setFont(font(10, title=True))
            it.setForeground(col("Hot"))
            it.setSizeHint(QSize(180, 30))
            s.addItem(it)

        def entry(kind, arg, text, icon):
            it = QListWidgetItem(self.icon(icon, qc("Accent").name(), 17), text)
            it.setData(Qt.UserRole, (kind, arg))
            it.setSizeHint(QSize(180, 32))
            s.addItem(it)
            return it

        self.find_item = entry("find", None, "Find", "search")
        lib = self.win.library_mode()
        if lib:
            head("Library")
            entry("downloaded", None, "Downloaded", "clock")
            entry("artists", None, "Artists", "artist")
            entry("albums", None, "Albums", "album")
            entry("songs", None, "Songs", "note")
        else:
            head("Downloaded")
            for e in self.win.history.items[:5]:
                it = entry("dl", e["id"], e.get("name") or e.get("kind") or "Download",
                           "zip" if e.get("dest") == "zip" else "download")
                it.setToolTip(e.get("where") or "")
            it = entry("downloaded", None, "All downloads", "clock")
            it.setForeground(col("Sub"))
        head("Playlists")
        for pl in self.playlists.items:
            it = entry("pl", pl["id"], pl["name"], "playlist")
            it.setFlags(it.flags() | Qt.ItemIsEditable)
        it = entry("new", None, "New Playlist", "plus")
        it.setForeground(col("Sub"))
        if not lib:
            head("Your music")
            for f in self.win.prefs.get("LibraryFolders") or []:
                it = entry("folder", f, Path(f).name or f, "folder")
                it.setToolTip(f)
            it = entry("addfolder", None, "Add folder", "plus")
            it.setForeground(col("Sub"))
        s.blockSignals(False)
        if self.win.current_page in ("find",) or self.win.current_page in getattr(self.win, "ctxs", {}):
            self.side.setCurrentItem(self.find_item)
        elif self.win.current_page == "lib":
            self._mark_side(select or self.where)
        else:
            self.side.clearSelection()

    def _mark_side(self, where):
        kind, arg = where
        if kind in ("album", "search", "paths"):
            self.side.clearSelection()
            return
        for i in range(self.side.count()):
            it = self.side.item(i)
            d = item_data(it)
            if d == (kind, arg) or (d[0] == kind and kind != "pl"):
                self.side.setCurrentItem(it)
                return

    # ------------------------------------------------------------ data
    def set_tracks(self, tracks, hidden=()):
        self.coll = CL.Collection(tracks, hidden)
        self.dirty = True
        if self.isVisible():
            self.refresh()

    def showEvent(self, e):
        super().showEvent(e)
        if self.dirty:
            self.refresh()

    def refresh(self):
        self.dirty = False
        c = self.coll
        self.p_albums.set_albums(c.albums)
        self.p_recent.set_albums(c.recently_added(), recent=True)
        self.p_artists.set_entries(c.artist_list())
        self.p_songs.set_songs(c.songs())
        if self.p_history.isVisible():
            self.p_history.refresh()
        kind, arg = self.where
        if kind == "album":
            a = next((a for a in c.albums if a.key == arg), None)
            if a:
                self.p_album.show_album(a)
            else:
                self.go("albums", push=False)
        elif kind == "pl":
            if not self.p_playlist.show_playlist(arg):
                self.go("albums", push=False)
        elif kind == "search":
            self.p_search.show_results(arg)
        else:
            self.go(kind, arg, push=False)
        self.upnext.refresh()

    def _covers_ready(self):
        for g in (self.p_albums.grid, self.p_recent.grid, self.p_search.albums):
            if g.isVisible():
                g.viewport().update()
        self.p_history.covers_ready()
        fh = getattr(self.win, "find_home", None)
        if fh is not None and fh.isVisible():
            fh._sig = None
            fh.refresh()
        self.p_artists.refresh_icons()             # cheap: only the avatars still waiting
        if self.p_album.isVisible() and self.p_album.album and not self.p_album.cover.images[0]:
            self.p_album.cover.set_images([self.covers.image(self.p_album.album.cover)])
        if self.p_playlist.isVisible() and self.p_playlist.pid:
            self.p_playlist.show_playlist(self.p_playlist.pid)
        if self.upnext.isVisible():
            self.upnext.refresh()
        self.sync_now(cover_only=True)

    # ------------------------------------------------------------ navigation
    def go(self, kind, arg=None, push=True):
        if push and (kind, arg) != self.where:
            self.history.append(self.where)
            del self.history[:-50]
        self.where = (kind, arg)
        pages = {"recent": self.p_recent, "albums": self.p_albums, "artists": self.p_artists, "songs": self.p_songs,
                 "album": self.p_album, "pl": self.p_playlist, "search": self.p_search, "downloaded": self.p_history,
                 "folder": self.p_songs, "paths": self.p_songs}
        if kind == "artists" and arg:
            self.p_artists.select(arg)
        if kind == "downloaded":
            self.p_history.refresh()
        if kind == "songs":
            self.p_songs.show_all()
        elif kind == "folder" and arg:
            self.p_songs.show_folder(arg)
        self.pages.setCurrentWidget(pages.get(kind, self.p_albums))
        self.mode.setCurrentIndex(0)
        self._mark_side(self.where)

    def back(self):
        while self.history:
            kind, arg = self.history.pop()
            if kind == "album" and not any(a.key == arg for a in self.coll.albums):
                continue
            if kind == "album":
                self.p_album.show_album(next(a for a in self.coll.albums if a.key == arg))
            elif kind == "pl" and not self.p_playlist.show_playlist(arg):
                continue
            self.go(kind, arg, push=False)
            return
        self.go("albums", push=False)

    def open_album(self, a):
        self.p_album.show_album(a)
        self.go("album", a.key)

    def open_artist(self, name):
        self.go("artists", name)

    def open_playlist(self, pid):
        if self.p_playlist.show_playlist(pid):
            self.go("pl", pid)

    def _side_clicked(self, it):
        kind, arg = item_data(it)
        if not kind:
            return
        if self.search.text():
            self.search.blockSignals(True)
            self.search.clear()
            self.search.blockSignals(False)
        w = self.win
        if kind == "find":
            w.show_page("find")
            return
        if kind == "addfolder":
            w.add_music_folder()
            return
        w.show_page("lib")
        if kind == "new":
            self.new_playlist([])
        elif kind == "pl":
            self.open_playlist(arg)
        elif kind == "dl":
            self.go("downloaded")
            self.p_history.select(arg)
        else:
            self.go(kind, arg)

    def focus_filter(self):
        pg = self.pages.currentWidget()
        f = getattr(pg, "filter", None)
        if f is not None and f.isVisible():
            f.setFocus()
            f.selectAll()
        else:
            self.win.cmd.setFocus()
            self.win.cmd.selectAll()

    def history_changed(self, e=None):
        if not self.win.library_mode():
            self.build_side()
        if self.p_history.isVisible():
            self.p_history.refresh()
        for x in ("find_home", "dl_panel"):
            w = getattr(self.win, x, None)
            if w is not None:
                w.refresh()

    def show_paths(self, paths, name):
        """Some songs (one download's) as a list you can play."""
        by = self.coll.by_path
        rows = [by[p] for p in dict.fromkeys(paths) if p in by]
        self.p_songs.show_rows(rows, name)
        self.go("paths", name)

    def _search(self):
        q = self.search.text().strip()
        if q:
            self.p_search.show_results(q)
            self.go("search", q, push=self.where[0] != "search")
            self.side.clearSelection()
        elif self.where[0] == "search":
            self.back()

    # ------------------------------------------------------------ playlists
    def new_playlist(self, paths=(), edit=True):
        pl = self.playlists.create("", paths)
        self.build_side(("pl", pl["id"]))
        self.open_playlist(pl["id"])
        if edit:
            for i in range(self.side.count()):
                it = self.side.item(i)
                if item_data(it) == ("pl", pl["id"]):
                    self.side.editItem(it)                    # type a name right away, like iTunes
        return pl

    def _side_renamed(self, it):
        data = item_data(it)
        if data[0] == "pl":
            self.playlists.rename(data[1], it.text())
            pl = self.playlists.get(data[1])
            if pl and pl["name"] != it.text():
                self.side.blockSignals(True)
                it.setText(pl["name"])
                self.side.blockSignals(False)
            if self.where == ("pl", data[1]):
                self.p_playlist.show_playlist(data[1])

    def add_to_playlist(self, pid, paths):
        n = self.playlists.add(pid, paths)
        self.playlist_changed(pid)
        pl = self.playlists.get(pid)
        if pl and n:
            self.toast(f"Added {n} song" + ("s" if n != 1 else "") + f" to \u201c{pl['name']}\u201d")

    def toast(self, text):
        """A short note at the bottom of the page that fades by itself."""
        t = getattr(self, "_toast", None)
        if t is None:
            t = self._toast = QLabel(self)
            t.setAlignment(Qt.AlignCenter)
            t.setStyleSheet(f"background: {qc('Accent').name()}; color: {qc('OnAccent').name()}; border-radius: 14px;"
                            " padding: 6px 16px; font-weight: 600;")
            self._toast_timer = QTimer(self)
            self._toast_timer.setSingleShot(True)
            self._toast_timer.timeout.connect(t.hide)
        t.setText(text)
        t.adjustSize()
        t.move((self.width() - t.width()) // 2, self.height() - t.height() - 18)
        t.show()
        t.raise_()
        self._toast_timer.start(2200)

    def fill_missing_albums(self):
        self.lib.fill_albums_for([t for t in self.coll.tracks if not (t.get("album") or "").strip()])

    def playlist_changed(self, pid):
        if self.where == ("pl", pid):
            self.p_playlist.show_playlist(pid)

    def _side_menu(self, pos):
        kind, pid = item_data(self.side.itemAt(pos))
        if kind == "pl":
            self.playlist_menu(pid, self.side.viewport().mapToGlobal(pos))

    def playlist_menu(self, pid, at):
        pl = self.playlists.get(pid)
        if not pl:
            return
        m = QMenu(self)
        tracks = [self.coll.by_path[p] for p in pl["paths"] if p in self.coll.by_path]
        m.addAction("Play", lambda: tracks and self.play_list(tracks, 0, pl["name"]))
        m.addAction("Shuffle", lambda: tracks and self.play_list(tracks, None, pl["name"], shuffle=True))
        m.addSeparator()
        m.addAction("Rename", lambda: self._rename(pid))
        if pl.get("source"):
            m.addAction("Update (get the new songs)", lambda: self.win.update_playlist(pid))
        m.addSeparator()
        m.addAction("Send to rbxport...", lambda: tracks and self.lib.send_to_rbxport(pl["name"], tracks, pid))
        m.addAction("Export to rekordbox (XML)...", lambda: self.export_rekordbox([pid]))
        m.addAction("Export as folder...", lambda: tracks and self.lib.export_folder(pl["name"], tracks))
        m.addAction("Export as M3U...", lambda: self.export_m3u(pid))
        m.addSeparator()
        m.addAction("Delete Playlist", lambda: self._delete(pid))
        m.exec(at)

    def _rename(self, pid):
        for i in range(self.side.count()):
            it = self.side.item(i)
            if item_data(it) == ("pl", pid):
                self.side.editItem(it)

    def _delete(self, pid):
        pl = self.playlists.get(pid)
        if pl and QMessageBox.question(self, "Delete playlist",
                                       f"Delete the playlist \u201c{pl['name']}\u201d?\nThe songs stay in your library.") \
                == QMessageBox.Yes:
            self.playlists.delete(pid)
            if self.where == ("pl", pid):
                self.go("albums", push=False)
            self.build_side()

    def export_rekordbox(self, pids):
        from . import library as L
        pls = {}
        for pid in pids:
            pl = self.playlists.get(pid)
            if pl:
                pls[pl["name"]] = [self.coll.by_path[p] for p in pl["paths"] if p in self.coll.by_path]
        if not any(pls.values()):
            return
        default = self.win.prefs.get("RekordboxXml") or str(Path.home() / "Music" / "ultimate-dj-rekordbox.xml")
        path, _ = QFileDialog.getSaveFileName(self, "Save the rekordbox XML", default, "rekordbox XML (*.xml)")
        if path:
            def write(dj):
                n = L.rekordbox_xml(dj, path)
                self.win.prefs["RekordboxXml"] = path
                QMessageBox.information(self, "Exported", f"Saved {n} track(s):\n{path}\n\n" + self.lib.rekordbox_steps())
            self.lib.with_dj_copies(pls, write)

    def export_m3u(self, pid):
        pl = self.playlists.get(pid)
        if not pl:
            return
        path, _ = QFileDialog.getSaveFileName(self, "Save the playlist", str(Path.home() / "Music" / f"{pl['name']}.m3u8"),
                                              "Playlist (*.m3u8 *.m3u)")
        if not path:
            return
        lines = ["#EXTM3U"]
        for p in pl["paths"]:
            if p.startswith("missing:"):
                continue
            t = self.coll.by_path.get(p, {})
            lines.append(f"#EXTINF:{int(t.get('length') or 0)},{t.get('artist', '')} - {name_of(t) if t else Path(p).stem}")
            lines.append(p)
        Path(path).write_text("\n".join(lines) + "\n", "utf-8")

    # ------------------------------------------------------------ menus
    def song_menu(self, tracks, at, album=None, extra=()):
        if not tracks:
            return
        paths = [t["path"] for t in tracks]
        m = QMenu(self)
        m.addAction("Play", lambda: self.play_list(tracks, 0, album.title if album else ""))
        m.addAction("Play Next", lambda: self.play_next(paths))
        m.addAction("Add to Queue", lambda: self.add_queue(paths))
        sub = m.addMenu("Add to Playlist")
        sub.addAction(self.icon("plus", qc("Text").name(), 14), "New Playlist...", lambda: self.new_playlist(paths))
        if self.playlists.items:
            sub.addSeparator()
        for pl in self.playlists.items:
            sub.addAction(pl["name"], lambda pid=pl["id"]: self.add_to_playlist(pid, paths))
        m.addSeparator()
        if len(tracks) == 1 or album:
            t = tracks[0]
            a = album or self.coll.album_of(t)
            if a and not album:
                m.addAction("Go to Album", lambda: self.open_album(a))
            art = self.coll.artist_of.get(t["path"])
            if art and not (album and album.various):
                m.addAction("Go to Artist", lambda: self.open_artist(art))
        m.addAction("Get Info", lambda: self.show_info(True, tracks))
        if len(tracks) == 1:
            m.addAction("Show in folder", lambda: self.lib.reveal(paths[0]))
        fix = m.addMenu("Fix")
        fix.addAction("Find cover art online...", lambda: (self.show_info(True, tracks), self.lib.find_cover()))
        fix.addAction("Fill in missing albums (look up online)", lambda: self.lib.fill_albums_for(tracks))
        fix.addAction("Check real quality (fake FLAC / 320?)", lambda: (self.lib.get_info(tracks), self.lib.check_quality()))
        fix.addAction("Rename files from tags...", lambda: (self.lib.get_info(tracks), self.lib.rename()))
        for text, fn in extra:
            m.addSeparator()
            m.addAction(text, fn)
        m.exec(at)

    # ------------------------------------------------------------ playing
    def play_list(self, tracks, index=0, source="", shuffle=None):
        self.lib.play_tracks(tracks, index, source, shuffle)

    def play_album(self, a, shuffle=False):
        self.play_list(a.tracks, None if shuffle else 0, a.title, shuffle=True if shuffle else None)

    def play_next(self, paths):
        self.lib.play_next(paths)

    def add_queue(self, paths):
        self.lib.add_to_queue(paths)

    def jump(self, section, i):
        self.lib.jump(section, i)

    def remove_up_next(self, section, i):
        self.queue.remove(section, i)
        self.upnext.refresh()

    def reorder_user(self, paths):
        self.queue.user = list(paths)

    def clear_up_next(self):
        self.queue.clear_upcoming()
        self.upnext.refresh()

    def toggle_play(self):
        self.lib.toggle_play()

    def toggle_shuffle(self):
        self.queue.set_shuffle(not self.queue.shuffle)
        self.win.prefs["Shuffle"] = self.queue.shuffle
        self.sync_modes()
        self.upnext.refresh()

    def cycle_repeat(self):
        self.win.prefs["Repeat"] = self.queue.cycle_repeat()
        self.sync_modes()
        self.upnext.refresh()

    def set_volume(self, v):
        if self.lib.vol.value() != v:
            self.lib.vol.setValue(v)

    def show_info(self, on, tracks=None):
        """Get Info: the tag editor for the songs selected in any list (several = edit them together)."""
        if on:
            if tracks is None:
                tracks = self.selected_tracks()
            self.upnext.hide()
            self.info.show()
            self.lib.get_info(tracks or [])
            n = len(tracks or [])
            self.info_cap.setText(f"GET INFO \u00b7 {n} SELECTED" if n else "GET INFO")
        else:
            self.info.hide()
            self.lib.info_tracks = None

    def selected_tracks(self):
        pg = self.pages.currentWidget()
        t = getattr(pg, "table", None)
        if t is None or not hasattr(t, "selected_rows"):
            return []
        return [t.m.rows[r] for r in t.selected_rows() if r < len(t.m.rows) and not t.m.rows[r].get("missing")]

    def selection_changed(self):
        if self.info.isVisible():
            tr = self.selected_tracks()
            if tr:
                self.show_info(True, tr)

    def show_up_next(self, on):
        if on:
            self.info.hide()
        self.upnext.setVisible(on)
        if on:
            self.upnext.refresh()
            self.mode.setCurrentIndex(0)

    def show_now_playing(self):
        if self.lib.playing_path:
            self.mode.setCurrentIndex(1)
            self.sync_now()

    def close_now_playing(self):
        self.mode.setCurrentIndex(0)

    def open_now_album(self):
        self.go_now("album")

    def go_now(self, what):
        t = self.coll.by_path.get(self.lib.playing_path or "")
        if not t:
            return
        if what == "album":
            a = self.coll.album_of(t)
            if a:
                self.open_album(a)
        else:
            self.open_artist(self.coll.artist_of.get(t["path"], ""))

    def now_path(self):
        return self.lib.playing_path

    def album_playing(self, a):
        p = self.lib.playing_path
        return bool(p) and any(t["path"] == p for t in a.tracks)

    # ------------------------------------------------------------ keeping in step with the player
    def sync_modes(self):
        q = self.queue
        for bar in (self.player, self.now):
            bar.b_shuf.setChecked(q.shuffle)
            bar.b_rep.setChecked(q.repeat != "off")
            bar.b_rep.setIcon(self.icon("repeat1" if q.repeat == "one" else "repeat", qc("Text").name(),
                                        bar.b_rep.iconSize().width()))
            bar.b_rep.setToolTip({"off": "Repeat: off", "all": "Repeat: all", "one": "Repeat: this song"}[q.repeat])

    def _wave_for(self, p):
        """The waveform of the song that plays (only where a bar shows one)."""
        if not any(hasattr(bar.seek, "set_peaks") for bar in (self.player, self.now)):
            return
        path = getattr(p, "path", None) if p is not None and getattr(p, "samples", None) else None
        if path == getattr(self, "_wave_path", None):
            return
        self._wave_path = path
        if not path:
            for bar in (self.player, self.now):
                bar.seek.set_peaks(None)
            return
        from .music import peaks
        samples = p.samples

        def done(pk, err, path=path):
            if self._wave_path == path and pk:
                for bar in (self.player, self.now):
                    bar.seek.set_peaks(pk)
        in_thread(lambda _: peaks(samples, 600), done)

    def sync_now(self, cover_only=False):
        """A new song started / stopped: titles, covers, the playing marks in the lists."""
        path = self.lib.playing_path
        t = self.coll.by_path.get(path or "") or ({"path": path, "title": Path(path).stem} if path else None)
        a = self.coll.album_of(t)
        art_t = a.cover if a else t
        thumb = self.covers.image(art_t) if t else None
        self.player.cover.set_images([thumb])
        if cover_only:
            return
        if not t:
            self.player.title.setText("Not playing")
            self.player.sub.setText("")
            self.now_img_for = None
            self.tick()
        else:
            self.player.title.setText(name_of(t))
            self.player.sub.setText(" \u2014 ".join(x for x in (t.get("artist"), t.get("album")) if x))
            self.now.title.setText(name_of(t))
            self.now.artist.setText(t.get("artist") or "")
            self.now.album.setText("  ·  ".join(x for x in (t.get("album"), str(t.get("year") or "")) if x))
            if self.now_img_for != path:
                self.now_img_for = path
                self.now.set_image(thumb)
                src = art_t["path"] if art_t else path
                CoverCache.full(src, lambda img, p=path: self.now_img_for == p and img is not None
                                and self.now.set_image(img))
        for tb in [self.p_album.table, self.p_playlist.table, self.p_songs.table, self.p_search.songs] + \
                self.p_artists.tables:
            tb.m.refresh_now()
        for g in (self.p_albums.grid, self.p_recent.grid):
            g.viewport().update()
        user, rest = self.queue.upcoming()
        nxt = (user or rest or [None])[0]
        nt = self.coll.by_path.get(nxt or "")
        self.now.next_lb.setText(f"Up next:  {name_of(nt)} \u2014 {nt.get('artist') or ''}" if nt else "")
        if self.upnext.isVisible():
            self.upnext.refresh()
        if not path and self.mode.currentIndex() == 1:
            self.mode.setCurrentIndex(0)

    def tick(self):
        """Every 100 ms while visible: timeline, play button."""
        p = self.lib.player
        playing = bool(self.lib.playing_path)
        self._wave_for(p if playing else None)
        dur, pos = (p.duration, p.position) if playing else (0, 0)
        kind = "play" if (not playing or p.paused) else "pause"
        for bar, big in ((self.player, False), (self.now, True)):
            if getattr(bar, "_state", None) != kind:        # setIcon always redraws: only when it changes
                bar._state = kind
                bar.b_play.setIcon(self.icon(kind, qc("OnAccent").name(), 24 if big else 18))
            if dur and not bar.seeking:
                bar.seek.setValue(int(min(1.0, pos / dur) * 1000))
            elif not playing:
                bar.seek.setValue(0)
            bar.seek.setEnabled(playing)
            bar.t0.setText(fmt_dur(pos) or "0:00")
            bar.t1.setText(("-" + (fmt_dur(max(0, dur - pos)) or "0:00")) if dur else "0:00")
        if self.player.vol.value() != self.lib.vol.value():
            self.player.vol.blockSignals(True)
            self.player.vol.setValue(self.lib.vol.value())
            self.player.vol.blockSignals(False)
