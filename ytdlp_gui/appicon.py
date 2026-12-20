"""The app icon ("Vinyl drop"): a vinyl record with a pink-violet label and a download arrow, on a deep indigo
tile with a soft glow. Same in every look. Used for the window / Dock icon, the sidebar logo and the installers
(packaging/make_icon.py).

Drawn in an 824 x 824 unit box (the macOS icon grid: an 824 px shape on a 1024 px canvas) and scaled to fit."""

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QConicalGradient, QLinearGradient, QPainter, QPainterPath, QPen, QRadialGradient

U = 824.0


def _c(h, a=255):
    c = QColor(h)
    c.setAlpha(int(max(0, min(255, a))))
    return c


# One continuous corner, as (along the incoming edge, along the outgoing edge) in multiples of the radius,
# measured from the corner point. The widely used Bezier constants for iOS / macOS continuous corners.
_CORNER = [("L", (1.52866471, 0.0)),
           ("C", (1.08849323, 0.0), (0.86840689, 0.02221359), (0.66993427, 0.06549600)),
           ("L", (0.63149399, 0.07491100)),
           ("C", (0.37282392, 0.16905899), (0.16906013, 0.37282401), (0.07491176, 0.63149399)),
           ("L", (0.06549600, 0.66993427)),
           ("C", (0.02221359, 0.86840689), (0.0, 1.08849323), (0.0, 1.52866471))]


def squircle(x, y, s, radius=None) -> QPainterPath:
    """Apple's icon shape: straight sides and "continuous" corners whose curve eases in over ~1.53 x the
    radius, instead of starting abruptly like a plain rounded rectangle. macOS icons: radius ~22.5 % of the shape."""
    r = s * 0.225 if radius is None else radius
    L, T, R, B = x, y, x + s, y + s
    corners = [lambda a, b: QPointF(R - a * r, T + b * r),      # top-right (coming along the top edge)
               lambda a, b: QPointF(R - b * r, B - a * r),      # bottom-right (coming down the right edge)
               lambda a, b: QPointF(L + a * r, B - b * r),      # bottom-left (coming along the bottom edge)
               lambda a, b: QPointF(L + b * r, T + a * r)]      # top-left (coming up the left edge)
    p = QPainterPath()
    p.moveTo(L + 1.52866471 * r, T)
    for m in corners:
        for op in _CORNER:
            if op[0] == "L":
                p.lineTo(m(*op[1]))
            else:
                p.cubicTo(m(*op[1]), m(*op[2]), m(*op[3]))
    p.closeSubpath()
    return p


def _arrow(cx, top, stem_w, stem_len, head_w, head_len, r) -> QPainterPath:
    path = QPainterPath()
    path.addRoundedRect(QRectF(cx - stem_w / 2, top, stem_w, stem_len + r), r, r)
    tri = QPainterPath()
    y0 = top + stem_len
    tri.moveTo(cx - head_w / 2, y0)
    tri.lineTo(cx + head_w / 2, y0)
    tri.lineTo(cx, y0 + head_len)
    tri.closeSubpath()
    return path.united(tri)


def draw_app_icon(p: QPainter, x: float, y: float, size: float, shadow: bool = False) -> None:
    """The icon filling the square (x, y, size). shadow=True adds a soft drop shadow below the tile (macOS icons,
    which have room for it around the shape)."""
    k = size / U
    small = size < 64                       # at Finder-list / tab sizes the fine grooves only add noise
    p.save()
    p.setRenderHint(QPainter.Antialiasing)
    p.setRenderHint(QPainter.SmoothPixmapTransform)
    p.translate(x, y)
    p.scale(k, k)
    p.setPen(Qt.NoPen)
    if shadow:
        for i, a in enumerate((10, 14, 18)):
            p.fillPath(squircle(-6 + i * 3, 18 - i * 4, U + 12 - i * 6, U * 0.225), _c("#000000", a))
    tile = squircle(0, 0, U)
    g = QLinearGradient(0, 0, 0, U)
    g.setColorAt(0, _c("#2B2F77"))
    g.setColorAt(1, _c("#120F2E"))
    p.fillPath(tile, g)
    p.save()
    p.setClipPath(tile)
    for gx, gy, gr, col, a in ((207, 105, 520, "#7A5CFF", 120), (770, 770, 480, "#FF4FD8", 70)):
        rg = QRadialGradient(gx, gy, gr)
        rg.setColorAt(0, _c(col, a))
        rg.setColorAt(1, _c(col, 0))
        p.fillRect(QRectF(0, 0, U, U), rg)
    hl = QLinearGradient(0, 0, 0, U * 0.5)
    hl.setColorAt(0, _c("#FFFFFF", 38))
    hl.setColorAt(1, _c("#FFFFFF", 0))
    p.fillRect(QRectF(0, 0, U, U), hl)

    cx = cy = U / 2
    R = 300.0
    p.setBrush(_c("#000000", 90))                                   # record's own shadow
    p.drawEllipse(QPointF(cx + 8, cy + 22), R, R)
    rg = QRadialGradient(cx, cy, R)
    rg.setColorAt(0, _c("#1A1A22"))
    rg.setColorAt(1, _c("#08080C"))
    p.setBrush(rg)
    p.drawEllipse(QPointF(cx, cy), R, R)
    if not small:
        p.setBrush(Qt.NoBrush)
        for i in range(18):                                         # grooves
            rr = R - 18 - i * 11
            if rr < 120:
                break
            p.setPen(QPen(_c("#FFFFFF", 10 + (i % 3) * 5), 2))
            p.drawEllipse(QPointF(cx, cy), rr, rr)
        p.setPen(Qt.NoPen)
        cg = QConicalGradient(cx, cy, 45)                           # light sheen across the vinyl
        for t, a in ((0, 0), (0.08, 55), (0.16, 0), (0.5, 0), (0.58, 45), (0.66, 0), (1, 0)):
            cg.setColorAt(t, _c("#FFFFFF", a))
        p.setBrush(cg)
        ring = QPainterPath()
        ring.addEllipse(QPointF(cx, cy), R - 6, R - 6)
        hole = QPainterPath()
        hole.addEllipse(QPointF(cx, cy), 118, 118)
        p.drawPath(ring.subtracted(hole))
    else:
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(_c("#FFFFFF", 40), 14))
        p.drawEllipse(QPointF(cx, cy), R - 70, R - 70)
        p.setPen(Qt.NoPen)
    lab = 112 if not small else 150                                 # bigger label so the arrow reads when tiny
    lg = QLinearGradient(cx - lab, cy - lab, cx + lab, cy + lab)
    lg.setColorAt(0, _c("#FF7AE3"))
    lg.setColorAt(1, _c("#7A5CFF"))
    p.setBrush(lg)
    p.drawEllipse(QPointF(cx, cy), lab, lab)
    p.setBrush(_c("#FFFFFF"))
    f = lab / 112
    p.drawPath(_arrow(cx, cy - 66 * f, 30 * f, 62 * f, 112 * f, 62 * f, 15 * f))
    p.restore()
    p.setPen(QPen(_c("#FFFFFF", 30), 3))
    p.setBrush(Qt.NoBrush)
    p.drawPath(squircle(1.5, 1.5, U - 3, U * 0.225 - 1.5))
    p.restore()
