"""Small UI building blocks."""

from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtCore import QPointF
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen, QTextCharFormat, QTextCursor
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QFrame, QHBoxLayout, QHeaderView, QLabel,
                               QLineEdit, QPlainTextEdit, QProgressBar, QPushButton, QSizePolicy, QSlider, QTableWidget,
                               QTableWidgetItem, QVBoxLayout, QWidget)

from .theme import qc


def repolish(w):
    w.style().unpolish(w)
    w.style().polish(w)
    w.update()


def label(text="", role=None, wrap=False):
    lb = QLabel(text)
    if role:
        lb.setProperty("role", role)
    lb.setWordWrap(wrap)
    return lb


def card(title=None, margins=(16, 12, 16, 14), spacing=8):
    """Rounded panel. Returns (frame, inner QVBoxLayout)."""
    f = QFrame()
    f.setObjectName("card")
    v = QVBoxLayout(f)
    v.setContentsMargins(*margins)
    v.setSpacing(spacing)
    if title:
        v.addWidget(label(title.upper(), "caption"))
    return f, v


def button(text, kind="secondary", w=None, h=32):
    b = QPushButton(text)
    b.setProperty("kind", kind)
    b.setCursor(Qt.PointingHandCursor)
    b.setAutoDefault(False)
    if w:
        b.setFixedWidth(w)
    if h:
        b.setFixedHeight(h)
    return b


def set_kind(b, kind):
    if b.property("kind") != kind:
        b.setProperty("kind", kind)
        repolish(b)


def line_edit(text="", placeholder=""):
    e = QLineEdit(text)
    e.setPlaceholderText(placeholder)
    e.setMinimumHeight(30)
    return e


def combo(items):
    cb = QComboBox()
    cb.addItems(list(items))
    cb.setMaxVisibleItems(12)
    cb.setMinimumHeight(30)
    cb.setCursor(Qt.PointingHandCursor)
    return cb


def check(text, checked=False):
    c = QCheckBox(text)
    c.setChecked(checked)
    c.setCursor(Qt.PointingHandCursor)
    return c


def field(title, widget):
    """Small label above a control."""
    w = QWidget()
    v = QVBoxLayout(w)
    v.setContentsMargins(0, 0, 0, 0)
    v.setSpacing(5)
    lb = label(title, "field")
    v.addWidget(lb)
    if isinstance(widget, QWidget):
        v.addWidget(widget)
    else:
        v.addLayout(widget)
    w.title_label = lb
    return w


def progress():
    p = QProgressBar()
    p.setRange(0, 1000)
    p.setValue(0)
    p.setTextVisible(False)
    p.setFixedHeight(6)
    return p


def set_progress(bar, pct, kind=None):
    bar.setValue(int(max(0, min(100, pct)) * 10))
    kind = kind or ""
    if (bar.property("kind") or "") != kind:
        bar.setProperty("kind", kind)
        repolish(bar)


STATUS_COLORS = {"success": "Success", "error": "Danger", "warn": "Warn", "muted": "Sub", "normal": "Text"}


def set_status(lb, text, kind="normal"):
    lb.setText(text)
    lb.setToolTip(text if len(text) > 80 else "")
    if lb.property("kind") != kind:
        lb.setProperty("kind", kind)
        repolish(lb)


def status_color(lb):
    return STATUS_COLORS.get(lb.property("kind") or "normal", "Text")


class ElidedLabel(QLabel):
    """One-line label that shortens long text with '...' instead of growing the window."""

    def __init__(self, text="", role=None):
        super().__init__(text)
        if role:
            self.setProperty("role", role)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.setMinimumWidth(40)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setPen(self.palette().color(self.foregroundRole()))
        p.setFont(self.font())
        r = self.contentsRect()
        h = self.alignment() & Qt.AlignHorizontal_Mask
        p.drawText(r, Qt.AlignVCenter | (h or Qt.AlignLeft),
                   self.fontMetrics().elidedText(self.text(), Qt.ElideRight, r.width()))


class LogView(QPlainTextEdit):
    def __init__(self, sink=None):
        super().__init__()
        self.setReadOnly(True)
        self.setMaximumBlockCount(20000)   # keeps huge playlists responsive
        self.setLineWrapMode(QPlainTextEdit.WidgetWidth)
        self.sink = sink                   # callable(text) -> run log file

    def add(self, text, color=None):
        fmt = QTextCharFormat()
        fmt.setForeground(qc(color or "LogText"))
        cur = self.textCursor()
        cur.movePosition(QTextCursor.End)
        if not self.document().isEmpty():
            cur.insertBlock()
        cur.insertText(text, fmt)
        sb = self.verticalScrollBar()
        sb.setValue(sb.maximum())
        if self.sink:
            self.sink(text)


def line_color(line):
    import re
    if re.match(r"^\s*>", line):
        return "Accent"
    if re.search(r"ERROR|Error|error:", line):
        return "Danger"
    if re.search(r"^WARNING|warning", line):
        return "Warn"
    if re.search(r"Destination:|has already been|Merging|\[ExtractAudio\]|Done|->", line):
        return "Text"
    return "LogText"


class Table(QTableWidget):
    """Dark table; each row's text colors come from a list of color names.
    checkable=True puts a tick box in the first column; ticking emits toggled(row, checked)."""
    toggled = Signal(int, bool)

    def __init__(self, columns, checkable=False):
        super().__init__(0, len(columns))
        self.checkable = checkable
        self._quiet = False
        self.itemChanged.connect(self._changed)
        self.setHorizontalHeaderLabels([c[0] for c in columns])
        self.verticalHeader().setVisible(False)
        self.verticalHeader().setDefaultSectionSize(26)
        self.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.setAlternatingRowColors(True)
        self.setShowGrid(False)
        self.setWordWrap(False)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        h = self.horizontalHeader()
        h.setHighlightSections(False)
        h.setSectionsClickable(False)
        h.setDefaultAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        for i, (_, w) in enumerate(columns):
            self.setColumnWidth(i, w)
            h.setSectionResizeMode(i, QHeaderView.Interactive)
        h.setSectionResizeMode(len(columns) - 1, QHeaderView.Stretch)

    def set_row(self, row, texts, colors, checked=None):
        self._quiet = True
        try:
            for col, t in enumerate(texts):
                it = self.item(row, col)
                if it is None:
                    it = QTableWidgetItem()
                    if col == 0 and self.checkable:
                        it.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsUserCheckable)
                    self.setItem(row, col, it)
                it.setText(str(t))
                it.setForeground(qc(colors[col] if col < len(colors) and colors[col] else "Text"))
                if len(str(t)) > 30:
                    it.setToolTip(str(t))
                if col == 0 and self.checkable and checked is not None:
                    want = Qt.Checked if checked else Qt.Unchecked
                    if it.checkState() != want:
                        it.setCheckState(want)
        finally:
            self._quiet = False

    def _changed(self, it):
        if not self._quiet and self.checkable and it.column() == 0:
            self.toggled.emit(it.row(), it.checkState() == Qt.Checked)

    def selected_rows(self):
        return sorted({i.row() for i in self.selectionModel().selectedRows()})


class NavItem(QWidget):
    clicked = Signal(str)

    def __init__(self, key, text, color):
        super().__init__()
        self.key, self.text, self.color = key, text, color
        self.selected = self.hover = False
        self.badge = ""
        self.setFixedHeight(40)
        self.setCursor(Qt.PointingHandCursor)
        self.setAttribute(Qt.WA_Hover)

    def sizeHint(self):
        return QSize(176, 40)

    def set_selected(self, v):
        self.selected = v
        self.update()

    def set_badge(self, text):
        """Small status at the right edge (e.g. "45%" while a job runs, "queued")."""
        if text != self.badge:
            self.badge = text
            self.update()

    def enterEvent(self, e):
        self.hover = True
        self.update()

    def leaveEvent(self, e):
        self.hover = False
        self.update()

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton and self.rect().contains(e.position().toPoint()):
            self.clicked.emit(self.key)

    def paintEvent(self, e):
        from PySide6.QtGui import QLinearGradient
        from .theme import T, title_family
        style = T["nav"]
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        color = qc(self.color)
        w, h = self.width(), self.height()
        on = self.selected or self.hover
        if style == "terminal":
            if on:
                p.fillRect(self.rect(), qc("Input" if self.selected else "NavHover"))
                if self.selected:
                    p.fillRect(0, 0, 3, h, color)
            p.fillRect(14, h // 2 - 4, 8, 8, color)
        elif style == "neon":
            if on:
                g = QLinearGradient(0, 0, w, 0)
                c0 = QColor(color)
                c0.setAlpha(70 if self.selected else 30)
                g.setColorAt(0, c0)
                c1 = QColor(color)
                c1.setAlpha(0)
                g.setColorAt(1, c1)
                p.fillRect(self.rect(), g)
                if self.selected:
                    p.fillRect(0, 4, 2, h - 8, color)
            p.setPen(QPen(color, 1.6))
            p.setBrush(Qt.NoBrush)
            p.drawRect(QRectF(14, h / 2 - 4, 8, 8))
        elif style == "glow":
            if on:
                path = QPainterPath()
                path.addRoundedRect(QRectF(1, 2, w - 2, h - 4), (h - 4) / 2, (h - 4) / 2)
                g = QLinearGradient(0, 0, w, 0)
                c0, c1 = QColor(color), QColor(color)
                c0.setAlpha(64 if self.selected else 26)
                c1.setAlpha(6)
                g.setColorAt(0, c0)
                g.setColorAt(1, c1)
                p.fillPath(path, g)
                if self.selected:
                    edge = QColor(color)
                    edge.setAlpha(110)
                    p.setPen(QPen(edge, 1))
                    p.drawPath(path)
            from PySide6.QtGui import QRadialGradient
            halo = QRadialGradient(QPointF(19, h / 2), 10)
            hc = QColor(color)
            hc.setAlpha(150 if self.selected else 80)
            halo.setColorAt(0, hc)
            hc2 = QColor(color)
            hc2.setAlpha(0)
            halo.setColorAt(1, hc2)
            p.setPen(Qt.NoPen)
            p.setBrush(halo)
            p.drawEllipse(QPointF(19, h / 2), 10, 10)
            p.setBrush(color)
            p.drawEllipse(QPointF(19, h / 2), 3.5, 3.5)
        elif style == "pill":
            if on:
                path = QPainterPath()
                path.addRoundedRect(QRectF(1, 2, w - 2, h - 4), (h - 4) / 2, (h - 4) / 2)
                g = QLinearGradient(0, 0, 0, h)
                if self.selected:
                    g.setColorAt(0, QColor("#FFC6F2"))
                    g.setColorAt(0.5, QColor("#FF6BDF"))
                    g.setColorAt(0.52, QColor("#FF45D4"))
                    g.setColorAt(1, QColor("#FF8BE6"))
                else:
                    g.setColorAt(0, QColor(255, 255, 255, 220))
                    g.setColorAt(1, QColor(226, 236, 255, 220))
                p.fillPath(path, g)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#FFFFFF") if self.selected else color)
            p.drawEllipse(QPointF(19, h / 2), 5, 5)
        else:
            if on:
                path = QPainterPath()
                path.addRoundedRect(QRectF(0, 0, w, h), 8, 8)
                p.fillPath(path, qc("Input" if self.selected else "NavHover"))
            p.setPen(Qt.NoPen)
            p.setBrush(color)
            p.drawEllipse(14, h // 2 - 5, 10, 10)
        f = self.font()
        if style in ("neon", "pill"):
            f.setFamily(title_family())
            f.setPixelSize(12 if style == "neon" else 12)
        else:
            f.setPixelSize(13 if style == "terminal" else 14)
            f.setWeight(f.Weight.DemiBold)
        p.setFont(f)
        if style == "pill" and self.selected:
            p.setPen(QColor("#FFFFFF"))
        elif style == "terminal":
            p.setPen(qc("Accent" if self.selected else "Sub"))
        elif style == "neon":
            p.setPen(qc("AccentHover" if self.selected else "Sub"))
        else:
            p.setPen(qc("Text" if self.selected else "Sub"))
        text = self.text
        if style == "terminal":
            text = ("> " if self.selected else "  ") + text.upper()
        elif style == "neon":
            text = " ".join(text.upper())
        elif style == "pill":
            text = text.lower()
        p.drawText(QRectF(34 if style != "terminal" else 32, 0, w - 40, h), Qt.AlignVCenter | Qt.AlignLeft, text)
        if self.badge:
            bf = self.font()
            bf.setPixelSize(11)
            bf.setBold(True)
            p.setFont(bf)
            tw = p.fontMetrics().horizontalAdvance(self.badge) + 12
            r = QRectF(w - tw - 6, h / 2 - 9, tw, 18)
            path = QPainterPath()
            rr = 9 if style in ("pill", "glow", "classic") else 0
            path.addRoundedRect(r, rr, rr)
            p.fillPath(path, qc("Accent" if self.badge != "queued" else "Warn"))
            p.setPen(qc("OnAccent"))
            p.drawText(r, Qt.AlignCenter, self.badge)


class Marquee(QWidget):
    """A ticker line that scrolls its text from right to left (pauses while the mouse is over it)."""

    def __init__(self, text=""):
        super().__init__()
        from PySide6.QtCore import QTimer
        self.text, self.x, self.hover = text, 0.0, False
        self.setFixedHeight(28)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.timer.start(33)

    def set_text(self, t):
        self.text = t
        self.update()

    def enterEvent(self, e):
        self.hover = True

    def leaveEvent(self, e):
        self.hover = False

    def _tick(self):
        if not self.hover and self.isVisible():
            self.x -= 1.0
            self.update()

    def paintEvent(self, e):
        from .theme import mono_family
        p = QPainter(self)
        p.fillRect(self.rect(), qc("SideBg"))
        p.setPen(qc("Border"))
        p.drawLine(0, self.height() - 1, self.width(), self.height() - 1)
        f = self.font()
        f.setFamily(mono_family())
        f.setPixelSize(12)
        p.setFont(f)
        from .theme import theme_name
        unit = self.text + ("   \u2726   " if theme_name() == "space" else "   ///   ")
        w = max(1, p.fontMetrics().horizontalAdvance(unit))
        if self.x <= -w:
            self.x += w
        p.setPen(qc("Sub"))
        x = self.x
        while x < self.width():
            p.drawText(QRectF(x, 0, w, self.height()), Qt.AlignVCenter | Qt.AlignLeft, unit)
            x += w


class Scanlines(QWidget):
    """Faint CRT scanlines drawn over the whole window. Clicks go straight through."""

    def __init__(self, parent):
        super().__init__(parent)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WA_NoSystemBackground)
        parent.installEventFilter(self)
        self.resize(parent.size())
        self.raise_()

    def eventFilter(self, obj, e):
        from PySide6.QtCore import QEvent
        if e.type() in (QEvent.Resize, QEvent.ChildAdded):
            self.resize(obj.size())
            self.raise_()
        return False

    def paintEvent(self, e):
        p = QPainter(self)
        col = QColor(0, 0, 0, 32)
        for y in range(0, self.height(), 3):
            p.fillRect(0, y, self.width(), 1, col)


class Logo(QWidget):
    def __init__(self, size=30):
        super().__init__()
        self.s = size
        self.setFixedSize(size, size)

    def paintEvent(self, e):
        from .theme import draw_logo
        p = QPainter(self)
        draw_logo(p, 0, 0, self.s)


def hbox(*items, spacing=8, margins=(0, 0, 0, 0)):
    h = QHBoxLayout()
    h.setContentsMargins(*margins)
    h.setSpacing(spacing)
    grow = "stretch" not in items          # no stretch asked for: a one-line label takes the room that is left
    for it in items:
        if it == "stretch":
            h.addStretch(1)
        elif isinstance(it, int):
            h.addSpacing(it)
        elif isinstance(it, QWidget):
            h.addWidget(it, 1 if grow and isinstance(it, ElidedLabel) else 0)
        else:
            h.addLayout(it)
    return h


class SpeakerButton(QWidget):
    """Speaker icon: sound waves when the music is on, a cross when muted. Click to toggle."""
    clicked = Signal()

    def __init__(self, size=28):
        super().__init__()
        self.on, self.hover = True, False
        self.setFixedSize(size + 14, size)
        self.setCursor(Qt.PointingHandCursor)

    def set_on(self, on):
        self.on = on
        self.setToolTip("Mute the music  (Ctrl+M)" if on else "Play the music  (Ctrl+M)")
        self.update()

    def enterEvent(self, e):
        self.hover = True
        self.update()

    def leaveEvent(self, e):
        self.hover = False
        self.update()

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton and self.rect().contains(e.position().toPoint()):
            self.clicked.emit()

    def paintEvent(self, e):
        from PySide6.QtCore import QPointF
        from PySide6.QtGui import QPen, QPolygonF
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), qc("SideBg"))
        p.setPen(qc("Border"))
        p.drawLine(0, self.height() - 1, self.width(), self.height() - 1)
        col = qc("Accent" if self.on else "Muted")
        if self.hover:
            col = qc("AccentHover" if self.on else "Sub")
        h = self.height()
        k = h / 22.0
        x0 = 7
        p.setPen(Qt.NoPen)
        p.setBrush(col)
        p.drawPolygon(QPolygonF([QPointF(x0, 8 * k), QPointF(x0 + 4 * k, 8 * k), QPointF(x0 + 9 * k, 3 * k),
                                 QPointF(x0 + 9 * k, 19 * k), QPointF(x0 + 4 * k, 14 * k), QPointF(x0, 14 * k)]))
        pen = QPen(col, 1.8 * k)
        pen.setCapStyle(Qt.RoundCap)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        cx = x0 + 12 * k
        if self.on:
            for r in (4 * k, 7.5 * k):
                p.drawArc(QRectF(cx - r, h / 2 - r, 2 * r, 2 * r), -50 * 16, 100 * 16)
        else:
            p.drawLine(QPointF(cx, h / 2 - 4 * k), QPointF(cx + 8 * k, h / 2 + 4 * k))
            p.drawLine(QPointF(cx, h / 2 + 4 * k), QPointF(cx + 8 * k, h / 2 - 4 * k))


def media_icon(kind, color, size=18):
    """Drawn transport icons (emoji glyphs look different on every system): prev / play / pause / next."""
    from PySide6.QtGui import QIcon, QPixmap, QPolygonF
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(color))
    s = size
    tri = lambda x0, x1: QPolygonF([QPointF(x0, s * 0.2), QPointF(x1, s * 0.5), QPointF(x0, s * 0.8)])  # noqa: E731
    if kind == "play":
        p.drawPolygon(tri(s * 0.28, s * 0.82))
    elif kind == "pause":
        p.drawRect(QRectF(s * 0.25, s * 0.2, s * 0.17, s * 0.6))
        p.drawRect(QRectF(s * 0.58, s * 0.2, s * 0.17, s * 0.6))
    elif kind == "next":
        p.drawPolygon(tri(s * 0.18, s * 0.66))
        p.drawRect(QRectF(s * 0.68, s * 0.2, s * 0.13, s * 0.6))
    elif kind == "prev":
        p.drawPolygon(QPolygonF([QPointF(s * 0.82, s * 0.2), QPointF(s * 0.34, s * 0.5), QPointF(s * 0.82, s * 0.8)]))
        p.drawRect(QRectF(s * 0.19, s * 0.2, s * 0.13, s * 0.6))
    p.end()
    return QIcon(pm)


class SeekSlider(QSlider):
    """Horizontal slider that jumps to where you click and then follows the drag (a plain QSlider only moves
    a page at a time when you click beside the knob). In the dark Space look it draws itself: a thin track,
    a cyan -> violet -> pink glowing fill and a small soft knob that grows a little under the mouse."""

    PAD = 7                     # room for the knob at both ends (Space look)

    def __init__(self, maximum=1000):
        super().__init__(Qt.Horizontal)
        self.setRange(0, maximum)
        self.setCursor(Qt.PointingHandCursor)
        from .theme import theme_name
        self.custom = theme_name() == "space"
        self._hover = False
        if self.custom:
            self.setFixedHeight(20)
            self.setAttribute(Qt.WA_Hover)

    def _value_at(self, x):
        lo, hi = self.minimum(), self.maximum()
        if self.custom:
            span = max(1.0, self.width() - 2 * self.PAD)
            return lo + round(max(0.0, min(1.0, (x - self.PAD) / span)) * (hi - lo))
        from PySide6.QtWidgets import QStyle, QStyleOptionSlider
        opt = QStyleOptionSlider()
        self.initStyleOption(opt)
        st = self.style()
        gr = st.subControlRect(QStyle.CC_Slider, opt, QStyle.SC_SliderGroove, self)
        hr = st.subControlRect(QStyle.CC_Slider, opt, QStyle.SC_SliderHandle, self)
        return QStyle.sliderValueFromPosition(lo, hi, int(x - gr.x() - hr.width() / 2), max(1, gr.width() - hr.width()))

    def mousePressEvent(self, e):
        if e.button() != Qt.LeftButton or not self.isEnabled():
            return super().mousePressEvent(e)
        self.setSliderDown(True)                     # emits sliderPressed
        self.setValue(self._value_at(e.position().x()))
        self.sliderMoved.emit(self.value())
        e.accept()

    def mouseMoveEvent(self, e):
        if self.isSliderDown():
            self.setValue(self._value_at(e.position().x()))
            self.sliderMoved.emit(self.value())
            e.accept()
        else:
            super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        if self.isSliderDown() and e.button() == Qt.LeftButton:
            self.setSliderDown(False)                # emits sliderReleased
            e.accept()
        else:
            super().mouseReleaseEvent(e)

    def event(self, e):
        from PySide6.QtCore import QEvent
        if e.type() in (QEvent.HoverEnter, QEvent.HoverLeave):
            self._hover = e.type() == QEvent.HoverEnter
            self.update()
        return super().event(e)

    def paintEvent(self, e):
        if not self.custom:
            return super().paintEvent(e)
        from PySide6.QtGui import QLinearGradient, QRadialGradient
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        w, h = self.width(), self.height()
        x0, x1, cy = self.PAD, w - self.PAD, h / 2
        on = self.isEnabled()
        p.setBrush(QColor(255, 255, 255, 26 if on else 14))
        p.drawRoundedRect(QRectF(x0, cy - 1.5, x1 - x0, 3), 1.5, 1.5)
        span = self.maximum() - self.minimum()
        frac = (self.value() - self.minimum()) / span if span else 0.0
        fx = x0 + frac * (x1 - x0)
        if not on:
            return
        g = QLinearGradient(x0, 0, x1, 0)                   # colours stay in place; the fill reveals them
        g.setColorAt(0, QColor("#7CE3F2"))
        g.setColorAt(0.55, QColor("#9C8CFF"))
        g.setColorAt(1, QColor("#FF9BE0"))
        if fx > x0:
            glow = QLinearGradient(g)
            p.setOpacity(0.28)
            p.setBrush(glow)
            p.drawRoundedRect(QRectF(x0 - 1, cy - 3.5, fx - x0 + 2, 7), 3.5, 3.5)
            p.setOpacity(1.0)
            p.setBrush(g)
            p.drawRoundedRect(QRectF(x0, cy - 1.5, fx - x0, 3), 1.5, 1.5)
        big = self._hover or self.isSliderDown()
        r = 5.5 if big else 4.2
        halo = QRadialGradient(fx, cy, r * 2.6)
        c = QColor("#BFF6FF")
        c.setAlpha(110 if big else 70)
        halo.setColorAt(0, c)
        c2 = QColor(c)
        c2.setAlpha(0)
        halo.setColorAt(1, c2)
        p.setBrush(halo)
        p.drawEllipse(QPointF(fx, cy), r * 2.6, r * 2.6)
        p.setBrush(QColor("#FFFFFF"))
        p.drawEllipse(QPointF(fx, cy), r, r)


class WaveSeek(SeekSlider):
    """The seek bar as the song's waveform: the part already played in color, the rest dim. Click or drag to
    jump. Without a waveform yet (the song is still loading) it is the plain seek bar."""

    def __init__(self, maximum=1000, height=44):
        super().__init__(maximum)
        self.peaks = None
        self.wave_h = height
        self._base_custom = self.custom
        self._fixed_h = getattr(self, "_fixed_h", None)
        self._cache = None                       # (size, peaks id) -> the two pixmaps (played / not played)

    def set_peaks(self, peaks):
        if not peaks and self.peaks is None:
            return
        self.peaks = list(peaks) if peaks else None
        self._cache = None
        self.custom = self._base_custom or bool(self.peaks)
        if self.peaks:
            self.setFixedHeight(self.wave_h)
        else:
            self.setMinimumHeight(0)
            self.setMaximumHeight(16777215)
            if self._fixed_h:
                self.setFixedHeight(self._fixed_h)
        self.update()

    def setFixedHeight(self, h):
        if not getattr(self, "peaks", None):
            self._fixed_h = h
        super().setFixedHeight(h)

    def _value_at(self, x):
        if not self.peaks:
            return super()._value_at(x)
        lo, hi = self.minimum(), self.maximum()
        return lo + round(max(0.0, min(1.0, x / max(1, self.width()))) * (hi - lo))

    def _layers(self):
        from PySide6.QtGui import QLinearGradient, QPixmap
        from .theme import qc, theme_name
        dpr = self.devicePixelRatioF()
        w, h = self.width(), self.height()
        key = (w, h, dpr, id(self.peaks))
        if self._cache and self._cache[0] == key:
            return self._cache[1], self._cache[2]
        bar, gap = 2.0, 1.0
        n = max(1, int(w / (bar + gap)))
        src = self.peaks
        vals = [max(src[int(i * len(src) / n):max(int(i * len(src) / n) + 1, int((i + 1) * len(src) / n))])
                for i in range(n)]
        space = theme_name() == "space"
        out = []
        for played in (True, False):
            pm = QPixmap(int(w * dpr), int(h * dpr))
            pm.setDevicePixelRatio(dpr)
            pm.fill(Qt.transparent)
            p = QPainter(pm)
            p.setRenderHint(QPainter.Antialiasing)
            p.setPen(Qt.NoPen)
            if played:
                g = QLinearGradient(0, 0, w, 0)
                stops = (("#7CE3F2", "#9C8CFF", "#FF9BE0") if space else
                         (qc("Glow").name(), qc("Hot").name(), qc("Accent").name()))
                for pos, col in zip((0, 0.55, 1), stops):
                    g.setColorAt(pos, QColor(col))
                p.setBrush(g)
            else:
                c = QColor(255, 255, 255, 46) if space else QColor(qc("Sub"))
                if not space:
                    c.setAlpha(80)
                p.setBrush(c)
            cy = h / 2
            for i, v in enumerate(vals):
                bh = max(2.0, v * (h - 4))
                p.drawRoundedRect(QRectF(i * (bar + gap), cy - bh / 2, bar, bh), 1, 1)
            p.end()
            out.append(pm)
        self._cache = (key, out[0], out[1])
        return out[0], out[1]

    def paintEvent(self, e):
        if not self.peaks:
            return super().paintEvent(e)
        played, rest = self._layers()
        p = QPainter(self)
        w, h = self.width(), self.height()
        span = self.maximum() - self.minimum()
        fx = int(((self.value() - self.minimum()) / span if span else 0.0) * w) if self.isEnabled() else 0
        p.drawPixmap(QRectF(fx, 0, w - fx, h), rest, QRectF(fx, 0, w - fx, h))
        if fx > 0:
            p.drawPixmap(QRectF(0, 0, fx, h), played, QRectF(0, 0, fx, h))
            p.setRenderHint(QPainter.Antialiasing)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(255, 255, 255, 230 if (self._hover or self.isSliderDown()) else 170))
            p.drawRoundedRect(QRectF(fx - 1, 2, 2, h - 4), 1, 1)


class Segmented(QWidget):
    """Two or more options in one rounded pill (like the switch at the top of Apple's apps). changed(index)."""

    changed = Signal(int)

    def __init__(self, options, index=0):
        super().__init__()
        self.options = list(options)
        self.index = index
        self.hover = -1
        self.setMouseTracking(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedHeight(32)
        fm = self.fontMetrics()
        self.widths = [fm.horizontalAdvance(o) + 34 for o in self.options]
        self.setFixedWidth(sum(self.widths) + 6)

    def set_index(self, i, emit=True):
        if i != self.index:
            self.index = i
            self.update()
            if emit:
                self.changed.emit(i)

    def _at(self, x):
        pos = 3
        for i, w in enumerate(self.widths):
            if pos <= x < pos + w:
                return i
            pos += w
        return -1

    def mousePressEvent(self, e):
        i = self._at(e.position().x())
        if i >= 0:
            self.set_index(i)

    def mouseMoveEvent(self, e):
        i = self._at(e.position().x())
        if i != self.hover:
            self.hover = i
            self.update()

    def leaveEvent(self, e):
        self.hover = -1
        self.update()

    def paintEvent(self, e):
        from .theme import C, light, to_qcolor
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        path = QPainterPath()
        path.addRoundedRect(r, r.height() / 2, r.height() / 2)
        p.fillPath(path, to_qcolor(C["Input"]) if light() else QColor(5, 9, 26, 150))
        p.setPen(QPen(to_qcolor(C["Border"]), 1))
        p.drawPath(path)
        x = 3.0
        for i, (o, w) in enumerate(zip(self.options, self.widths)):
            seg = QRectF(x, 3, w, r.height() - 5)
            sp = QPainterPath()
            sp.addRoundedRect(seg, seg.height() / 2, seg.height() / 2)
            if i == self.index:
                g = QLinearGradient(seg.topLeft(), seg.topRight())
                if light():
                    g.setColorAt(0, QColor("#FF8BE6"))
                    g.setColorAt(1, QColor("#FF4FD8"))
                else:
                    g.setColorAt(0, QColor("#8EEBF7"))
                    g.setColorAt(0.55, QColor("#A3B4FF"))
                    g.setColorAt(1, QColor("#CDA6FF"))
                p.fillPath(sp, g)
                p.setPen(to_qcolor(C["OnAccent"]))
            else:
                if i == self.hover:
                    p.fillPath(sp, to_qcolor(C["NavHover"]))
                p.setPen(to_qcolor(C["Sub"]))
            f = self.font()
            f.setWeight(QFont.DemiBold)
            p.setFont(f)
            p.drawText(seg, Qt.AlignCenter, o)
            x += w
