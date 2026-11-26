"""How the GoldenEye launcher looks: colours, faces, and everything it draws (QPainter only, nothing loaded from
the game). Two looks share every layout: with the key art and logo that the launcher fetched into <game>/art,
and without them, when every picture is drawn here (a gun barrel's rifling, a satellite dish under the
GoldenEye, Bond's watch, an agent's silhouette, the title in type).

The window is dressed as the game's own menus are: an MI6 file folder on a dark desk, typed in, paper-clipped
photo and a stamp; behind it the key art drifting slowly, sparks from its explosions rising, and now and then
the white dots of the gun-barrel opening running under the title.
"""
from __future__ import annotations

import math
import random
import sys
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (QBrush, QColor, QFont, QFontDatabase, QFontMetricsF, QImage, QLinearGradient, QPainter,
                           QPainterPath, QPen, QPixmap, QRadialGradient, QTransform)

IS_WIN, IS_MAC = sys.platform == "win32", sys.platform == "darwin"

# ---------------------------------------------------------------------------------------------- colours

INK = QColor(8, 8, 10)
GOLD = QColor(226, 180, 84)
GOLD_HI = QColor(255, 226, 150)
GOLD_DIM = QColor(122, 94, 42)
TEXT = QColor(238, 234, 224)
DIM = QColor(160, 156, 146)
RED = QColor(206, 26, 30)           # the 007's red
RED_DEEP = QColor(112, 8, 12)
GOOD = QColor(112, 206, 120)
WARN = QColor(240, 170, 70)
MANILA = QColor(214, 190, 136)
MANILA_DARK = QColor(176, 148, 92)
MANILA_EDGE = QColor(120, 96, 52)
PAPER_INK = QColor(34, 28, 20)
PAPER_DIM = QColor(96, 78, 50)
STAMP = QColor(178, 30, 30)


def alpha(c: QColor, a: float) -> QColor:
    c = QColor(c)
    c.setAlphaF(max(0.0, min(1.0, a)))
    return c


def mix(a: QColor, b: QColor, t: float) -> QColor:
    t = max(0.0, min(1.0, t))
    return QColor.fromRgbF(a.redF() + (b.redF() - a.redF()) * t, a.greenF() + (b.greenF() - a.greenF()) * t,
                           a.blueF() + (b.blueF() - a.blueF()) * t, a.alphaF() + (b.alphaF() - a.alphaF()) * t)


# ---------------------------------------------------------------------------------------------- faces

_families: dict[str, str] = {}
FONTS = Path(__file__).resolve().parent / "fonts"      # OFL faces shipped with the launcher (fonts/README.md)


def load_fonts():
    """Load the bundled faces, so every system measures and draws the same text. Once, after QApplication."""
    if _families.get("loaded"):
        return
    for f in sorted(FONTS.glob("*.ttf")) if FONTS.is_dir() else []:
        QFontDatabase.addApplicationFont(str(f))
    _families["loaded"] = "yes"


def _pick(role: str, *names: str) -> str:
    if role not in _families:
        load_fonts()
        have = set(QFontDatabase.families())
        _families[role] = next((n for n in names if n in have), names[-1])
    return _families[role]


def _face(role, names, size, weight, kern=0.0, italic=False):
    f = QFont(_pick(role, *names))
    f.setWeight(weight)
    f.setItalic(italic)
    f.setPixelSize(max(1, round(size)))
    f.setHintingPreference(QFont.HintingPreference.PreferNoHinting)     # the same shapes on every system
    if kern:
        f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, kern)
    return f


CONDENSED = ("Barlow Condensed", "Avenir Next Condensed", "Bahnschrift", "DejaVu Sans Condensed", "Arial")


def ui(size: float, weight=QFont.Weight.DemiBold, kern: float = 0.0) -> QFont:
    """Labels, capitals spaced out: a condensed sans."""
    return _face("ui", CONDENSED, size * 1.06, weight, kern)


def body(size: float, bold: bool = False, italic: bool = False) -> QFont:
    return _face("body", ("Barlow", "Avenir Next", "Segoe UI", "DejaVu Sans", "Arial"), size * 1.04,
                 QFont.Weight.DemiBold if bold else QFont.Weight.Normal, italic=italic)


def heavy(size: float, kern: float = 0.0) -> QFont:
    """The big words (PLAY, titles): heavy and condensed, like the game's own menu type."""
    return _face("heavy", CONDENSED, size * 1.08, QFont.Weight.ExtraBold, kern)


def typed(size: float, bold: bool = False, kern: float = 0.0) -> QFont:
    """The file folder's typewriter."""
    return _face("typed", ("Courier Prime", "American Typewriter", "Courier New", "Liberation Mono", "Courier"),
                 size * 0.96, QFont.Weight.Bold if bold else QFont.Weight.Normal, kern)


def fitted(text: str, make, size: float, width: float, smallest: float = 11) -> QFont:
    """make(size) at `size`, or smaller until `text` fits `width` (never below `smallest`)."""
    font = make(size)
    while size > smallest and text_width(text, font) > width:
        size -= 0.5
        font = make(size)
    return font


def serif_caps(size: float, kern: float = 0.0) -> QFont:
    f = QFont(_pick("serif", "Copperplate", "Copperplate Gothic Bold", "Trajan Pro", "Georgia", "DejaVu Serif"))
    f.setWeight(QFont.Weight.Bold)
    f.setPixelSize(max(1, round(size)))
    if kern:
        f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, kern)
    return f


def text_width(s: str, font: QFont) -> float:
    return QFontMetricsF(font).horizontalAdvance(s)


def draw_text(p: QPainter, s: str, font: QFont, color: QColor, r: QRectF, align=Qt.AlignmentFlag.AlignLeft,
              shadow: float = 0.0, elide: bool = True, wrap: bool = False):
    p.setFont(font)
    flags = align | (Qt.AlignmentFlag.AlignVCenter if not wrap else Qt.AlignmentFlag.AlignTop)
    if wrap:
        flags |= Qt.TextFlag.TextWordWrap
    elif elide:
        s = QFontMetricsF(font).elidedText(s, Qt.TextElideMode.ElideRight, r.width() + 1)
    if shadow:
        p.setPen(QColor(0, 0, 0, round(255 * shadow)))
        p.drawText(r.translated(0, 1.5), int(flags), s)
    p.setPen(color)
    p.drawText(r, int(flags), s)


# ---------------------------------------------------------------------------------------------- shared pieces

def noise_image(w: int, h: int, seed: int) -> QImage:
    """Grey noise, made once (paper fibre, film grain)."""
    data = random.Random(seed).randbytes(w * h)
    img = QImage(data, w, h, w, QImage.Format.Format_Grayscale8)
    return img.copy()                        # own the bytes


def sprite(radius: int, color: QColor) -> QImage:
    """A soft round glow, for sparks."""
    img = QImage(radius * 2, radius * 2, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    g = QRadialGradient(QPointF(radius, radius), radius)
    g.setColorAt(0.0, alpha(QColor(255, 250, 230), 1.0))
    g.setColorAt(0.18, alpha(color, 0.9))
    g.setColorAt(0.5, alpha(color, 0.22))
    g.setColorAt(1.0, alpha(color, 0.0))
    p.fillRect(img.rect(), g)
    p.end()
    return img


def corner_frame(p: QPainter, r: QRectF, color: QColor, length: float = 14, width: float = 2.0, inset: float = 0):
    """Brackets at the four corners."""
    pen = QPen(color, width)
    pen.setCapStyle(Qt.PenCapStyle.SquareCap)
    pen.setJoinStyle(Qt.PenJoinStyle.MiterJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    r = r.adjusted(inset, inset, -inset, -inset)
    x0, y0, x1, y1 = r.left(), r.top(), r.right(), r.bottom()
    for a, b, c in (((x0, y0 + length), (x0, y0), (x0 + length, y0)), ((x1 - length, y0), (x1, y0), (x1, y0 + length)),
                    ((x1, y1 - length), (x1, y1), (x1 - length, y1)), ((x0 + length, y1), (x0, y1), (x0, y1 - length))):
        path = QPainterPath(QPointF(*a))
        path.lineTo(QPointF(*b))
        path.lineTo(QPointF(*c))
        p.drawPath(path)


def panel(p: QPainter, r: QRectF, lit: bool = False, fill: float = 0.62, hot: bool = False):
    """A dark glass panel edged in gold, with a hairline inner rule and corner brackets."""
    g = QLinearGradient(r.topLeft(), r.bottomLeft())
    top = QColor(28, 26, 24) if not hot else QColor(52, 42, 24)
    g.setColorAt(0, alpha(top, fill + 0.08))
    g.setColorAt(1, alpha(QColor(6, 6, 8), fill + 0.12))
    p.fillRect(r, g)
    p.setPen(QPen(alpha(GOLD if lit else GOLD_DIM, 0.95 if lit else 0.75), 1))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawRect(r.adjusted(0.5, 0.5, -0.5, -0.5))
    p.setPen(QPen(alpha(GOLD_DIM, 0.28), 1))
    p.drawRect(r.adjusted(4.5, 4.5, -4.5, -4.5))
    corner_frame(p, r.adjusted(-3, -3, 3, 3), GOLD_HI if lit else GOLD, 12, 2)
    if lit:
        glow = QLinearGradient(r.topLeft(), r.bottomLeft())
        glow.setColorAt(0, alpha(GOLD, 0.16))
        glow.setColorAt(1, alpha(GOLD, 0.02))
        p.fillRect(r.adjusted(1, 1, -1, -1), glow)


def diamond_rule(p: QPainter, x0: float, x1: float, y: float, color: QColor = GOLD_DIM):
    g = QLinearGradient(x0, y, x1, y)
    g.setColorAt(0, alpha(color, 0))
    g.setColorAt(0.5, alpha(color, 0.95))
    g.setColorAt(1, alpha(color, 0))
    p.fillRect(QRectF(x0, y - 0.5, x1 - x0, 1.2), g)
    cx = (x0 + x1) / 2
    d = QPainterPath()
    d.moveTo(cx, y - 5)
    d.lineTo(cx + 5, y)
    d.lineTo(cx, y + 5)
    d.lineTo(cx - 5, y)
    d.closeSubpath()
    p.fillPath(d, GOLD)


def arrow(p: QPainter, c: QPointF, right: bool, color: QColor, size: float = 7):
    path = QPainterPath()
    s = 1 if right else -1
    path.moveTo(c.x() - s * size * 0.6, c.y() - size)
    path.lineTo(c.x() + s * size * 0.7, c.y())
    path.lineTo(c.x() - s * size * 0.6, c.y() + size)
    path.closeSubpath()
    p.fillPath(path, color)


def button(p: QPainter, r: QRectF, title: str, kind: str = "plain", hot=False, down=False, focus=False,
           enabled=True, icon=None, t: float = 0.0):
    """kind: plain (dark, gold edge), play (the 007 red), small (a quiet dark one)."""
    p.save()
    if kind == "play":
        base = RED if enabled else QColor(70, 30, 30)
        g = QLinearGradient(r.topLeft(), r.bottomLeft())
        g.setColorAt(0, mix(base, QColor(255, 120, 100), 0.18 if (hot or focus) and enabled else 0.05))
        g.setColorAt(0.5, base)
        g.setColorAt(1, mix(base, RED_DEEP, 0.75))
        if down and enabled:
            g = QLinearGradient(r.topLeft(), r.bottomLeft())
            g.setColorAt(0, RED_DEEP)
            g.setColorAt(1, base)
        p.fillRect(r, g)
        p.setPen(QPen(alpha(GOLD_HI if enabled else GOLD_DIM, 0.95), 1.5))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRect(r.adjusted(0.75, 0.75, -0.75, -0.75))
        p.setPen(QPen(alpha(QColor(255, 210, 180), 0.25), 1))
        p.drawRect(r.adjusted(5.5, 5.5, -5.5, -5.5))
        corner_frame(p, r.adjusted(-4, -4, 4, 4), GOLD_HI if enabled else GOLD_DIM, 10, 2)
        color = QColor("white") if enabled else alpha(TEXT, 0.4)
        size, kern = (30, 6) if len(title) <= 6 else (24, 3)
        room = r.width() - 28 - (34 if icon else 0)
        font = heavy(size, kern=kern)
        while text_width(title, font) > room and size > 12:
            size -= 1
            kern = max(1.0, kern - 0.3)
            font = heavy(size, kern=kern)
    else:
        small = kind == "small"
        fill = QColor(46, 38, 22) if down else QColor(36, 30, 20) if (hot or focus) else QColor(12, 12, 14)
        p.fillRect(r, alpha(fill, 0.88))
        lit = (hot or focus) and enabled
        p.setPen(QPen(alpha(GOLD if lit else GOLD_DIM, 0.95), 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRect(r.adjusted(0.5, 0.5, -0.5, -0.5))
        p.setPen(QPen(alpha(GOLD_DIM, 0.3), 1))
        p.drawRect(r.adjusted(4.5, 4.5, -4.5, -4.5))
        corner_frame(p, r.adjusted(-3, -3, 3, 3), GOLD_HI if lit else GOLD, 8 if small else 10, 2)
        color = (QColor("white") if lit else TEXT) if enabled else alpha(DIM, 0.55)
        font = ui(14 if small else 22, QFont.Weight.Bold, kern=3.2 if small else 5)
    tr = QRectF(r)
    if icon:
        fm = QFontMetricsF(font)
        w = fm.horizontalAdvance(title) + 34
        ic = QRectF(r.center().x() - w / 2, r.center().y() - 12, 24, 24)
        icon(p, ic, color)
        tr = QRectF(ic.right() + 10, r.top(), w, r.height())
        draw_text(p, title, font, color, tr, Qt.AlignmentFlag.AlignLeft, shadow=0.6, elide=False)
    else:
        draw_text(p, title, font, color, tr, Qt.AlignmentFlag.AlignHCenter, shadow=0.6, elide=False)
    p.restore()


def play_glow(p: QPainter, r: QRectF, t: float):
    """A slow breath of red light round the Play button (drawn every frame, outside the button)."""
    p.save()
    glow = 0.35 + 0.25 * (0.5 + 0.5 * math.sin(t * 2.2))
    p.setBrush(Qt.BrushStyle.NoBrush)
    for i in range(3):
        p.setPen(QPen(alpha(RED, glow * (0.30 - i * 0.09)), 2 + i * 2))
        d = 7 + i * 3
        p.drawRect(r.adjusted(-d, -d, d, d))
    p.restore()


def barrel_icon(p: QPainter, r: QRectF, color: QColor):
    """A gun barrel seen end on, for the Play button."""
    p.save()
    c = r.center()
    p.setPen(QPen(color, 2.2))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawEllipse(c, r.width() / 2 - 1, r.height() / 2 - 1)
    for i in range(6):
        a = i * math.pi / 3 + 0.3
        p.drawLine(QPointF(c.x() + math.cos(a) * r.width() * 0.22, c.y() + math.sin(a) * r.width() * 0.22),
                   QPointF(c.x() + math.cos(a + 0.5) * r.width() * 0.44, c.y() + math.sin(a + 0.5) * r.width() * 0.44))
    p.setBrush(color)
    p.drawEllipse(c, r.width() * 0.14, r.width() * 0.14)
    p.restore()


# ---------------------------------------------------------------------------------------------- the drawn pictures

def rifling(size: int, dpr: float, bright: float = 1.0) -> QImage:
    """The inside of a gun barrel, made once: steel, eight spiral grooves, a white bore."""
    n = round(size * dpr)
    img = QImage(n, n, QImage.Format.Format_ARGB32_Premultiplied)
    img.setDevicePixelRatio(dpr)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    c = QPointF(size / 2, size / 2)
    R = size / 2
    wall = QRadialGradient(c, R)
    wall.setColorAt(0.0, QColor(round(150 * bright), round(152 * bright), round(160 * bright)))
    wall.setColorAt(0.16, QColor(round(88 * bright), round(90 * bright), round(98 * bright)))
    wall.setColorAt(0.45, QColor(round(34 * bright), round(35 * bright), round(40 * bright)))
    wall.setColorAt(0.85, QColor(8, 8, 10))
    wall.setColorAt(1.0, QColor(0, 0, 0, 0))
    p.setBrush(wall)
    p.setPen(Qt.PenStyle.NoPen)
    p.drawEllipse(c, R, R)
    for i in range(8):
        a0 = i * math.tau / 8
        groove = QPainterPath()
        edge = QPainterPath()
        for s in range(0, 121):
            t = s / 120.0
            rad = R * (0.10 + t * 0.9)
            ang = a0 + t * 1.25
            pt = QPointF(c.x() + rad * math.cos(ang), c.y() + rad * math.sin(ang))
            (groove.moveTo if s == 0 else groove.lineTo)(pt)
            pe = QPointF(c.x() + rad * math.cos(ang + 0.13), c.y() + rad * math.sin(ang + 0.13))
            (edge.moveTo if s == 0 else edge.lineTo)(pe)
        pen = QPen(QColor(0, 0, 0, 150), R * 0.085)
        pen.setCapStyle(Qt.PenCapStyle.FlatCap)
        p.setPen(pen)
        p.drawPath(groove)
        p.setPen(QPen(QColor(220, 222, 230, round(46 * bright)), max(1.0, R * 0.008)))
        p.drawPath(edge)
    bore = QRadialGradient(QPointF(c.x() - R * 0.02, c.y() - R * 0.02), R * 0.12)
    bore.setColorAt(0, QColor(255, 255, 255))
    bore.setColorAt(0.8, QColor(232, 232, 226))
    bore.setColorAt(1, QColor(180, 180, 176))
    p.setBrush(bore)
    p.setPen(QPen(QColor(0, 0, 0, 200), R * 0.02))
    p.drawEllipse(c, R * 0.1, R * 0.1)
    p.end()
    return img


def paint_barrel(p: QPainter, r: QRectF, t: float, img: QImage | None = None):
    """A barrel filling `r` (a card's picture with no art), turning slowly."""
    p.save()
    p.setClipRect(r)
    p.fillRect(r, QColor(4, 4, 6))
    side = max(r.width(), r.height()) * 1.25
    img = img or rifling(round(side), 2.0)
    c = QPointF(r.center().x() + r.width() * 0.12, r.center().y())
    p.translate(c)
    p.rotate(math.degrees(t * 0.05))
    p.drawImage(QRectF(-side / 2, -side / 2, side, side), img)
    p.restore()


def paint_dish(p: QPainter, r: QRectF, t: float):
    """A night sky, the GoldenEye satellite crossing it, a radio dish below (no art)."""
    p.save()
    p.setClipRect(r)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    sky = QLinearGradient(r.topLeft(), r.bottomLeft())
    sky.setColorAt(0, QColor(6, 10, 26))
    sky.setColorAt(0.65, QColor(18, 30, 58))
    sky.setColorAt(1, QColor(40, 34, 40))
    p.fillRect(r, sky)
    rnd = random.Random(11)
    for _ in range(46):
        x, y = r.left() + rnd.random() * r.width(), r.top() + rnd.random() * r.height() * 0.62
        tw = 0.5 + 0.5 * math.sin(t * (1.0 + rnd.random() * 2) + rnd.random() * 6)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(alpha(QColor(220, 230, 255), 0.25 + 0.6 * tw * rnd.random()))
        s = 0.6 + rnd.random() * 1.1
        p.drawEllipse(QPointF(x, y), s, s)
    # the satellite: a body, two panels, crossing slowly
    sx = r.left() + r.width() * (0.15 + 0.7 * ((t * 0.018) % 1.0))
    sy = r.top() + r.height() * 0.22
    p.save()
    p.translate(sx, sy)
    p.rotate(-12)
    p.setBrush(QColor(200, 196, 180))
    p.setPen(Qt.PenStyle.NoPen)
    p.drawRect(QRectF(-4, -3, 8, 6))
    p.setBrush(QColor(90, 120, 170))
    p.drawRect(QRectF(-16, -2, 10, 4))
    p.drawRect(QRectF(6, -2, 10, 4))
    p.restore()
    halo = QRadialGradient(QPointF(sx, sy), 14)
    halo.setColorAt(0, alpha(GOLD_HI, 0.35))
    halo.setColorAt(1, alpha(GOLD_HI, 0))
    p.fillRect(QRectF(sx - 14, sy - 14, 28, 28), halo)
    # the ground, then the dish: a pedestal, a tilted bowl with its rim lit, a feed horn on three struts
    base = r.bottom() - r.height() * 0.10
    hills = QPainterPath()
    hills.moveTo(r.left(), r.bottom())
    hills.lineTo(r.left(), base - r.height() * 0.04)
    hills.cubicTo(r.left() + r.width() * 0.3, base - r.height() * 0.14, r.left() + r.width() * 0.7, base + 2,
                  r.right(), base - r.height() * 0.06)
    hills.lineTo(r.right(), r.bottom())
    p.fillPath(hills, QColor(8, 8, 12))
    cx, cy = r.left() + r.width() * 0.40, r.top() + r.height() * 0.56
    R = min(r.width() * 0.30, r.height() * 0.42)
    ped = QPainterPath()
    ped.moveTo(cx - R * 0.42, base + 2)
    ped.lineTo(cx - R * 0.12, cy + R * 0.10)
    ped.lineTo(cx + R * 0.12, cy + R * 0.10)
    ped.lineTo(cx + R * 0.42, base + 2)
    ped.closeSubpath()
    pg = QLinearGradient(QPointF(cx - R * 0.4, 0), QPointF(cx + R * 0.4, 0))
    pg.setColorAt(0, QColor(30, 32, 40))
    pg.setColorAt(0.5, QColor(86, 90, 104))
    pg.setColorAt(1, QColor(24, 26, 32))
    p.fillPath(ped, pg)
    p.save()
    p.translate(cx, cy - R * 0.05)
    p.rotate(-28)
    rim = QRectF(-R, -R * 0.42, 2 * R, R * 0.84)
    back = QLinearGradient(rim.topLeft(), rim.bottomRight())
    back.setColorAt(0, QColor(196, 200, 214))
    back.setColorAt(0.5, QColor(120, 126, 142))
    back.setColorAt(1, QColor(52, 56, 68))
    p.setPen(QPen(QColor(220, 224, 236), 1.4))
    p.setBrush(back)
    p.drawEllipse(rim)
    inner = QRadialGradient(QPointF(R * 0.18, R * 0.08), R)
    inner.setColorAt(0, QColor(150, 156, 172))
    inner.setColorAt(1, QColor(40, 44, 54))
    p.setBrush(inner)
    p.setPen(Qt.PenStyle.NoPen)
    p.drawEllipse(rim.adjusted(R * 0.08, R * 0.05, -R * 0.08, -R * 0.05))
    p.setPen(QPen(alpha(QColor(20, 22, 30), 0.6), 0.8))
    p.setBrush(Qt.BrushStyle.NoBrush)
    for k in (0.3, 0.55, 0.8):
        p.drawEllipse(QRectF(-R * k, -R * 0.42 * k, 2 * R * k, R * 0.84 * k))
    focus = QPointF(0, -R * 0.78)
    p.setPen(QPen(QColor(170, 176, 190), 1.3))
    for x, y in ((-R * 0.86, -R * 0.12), (R * 0.86, -R * 0.12), (0, R * 0.38)):
        p.drawLine(QPointF(x, y), focus)
    p.setBrush(QColor(210, 214, 226))
    p.setPen(Qt.PenStyle.NoPen)
    p.drawEllipse(focus, R * 0.07, R * 0.07)
    p.restore()
    fx = cx + math.sin(math.radians(28)) * R * 0.78
    fy = cy - R * 0.05 - math.cos(math.radians(28)) * R * 0.78
    beam = QLinearGradient(QPointF(fx, fy), QPointF(sx, sy))
    pulse = 0.5 + 0.5 * math.sin(t * 1.7)
    beam.setColorAt(0, alpha(GOLD_HI, 0.35 + 0.3 * pulse))
    beam.setColorAt(1, alpha(GOLD_HI, 0.05))
    p.setPen(QPen(QBrush(beam), 1.4, Qt.PenStyle.DashLine))
    p.drawLine(QPointF(fx, fy), QPointF(sx, sy))
    p.restore()


def paint_watch(p: QPainter, r: QRectF, t: float):
    """Bond's watch, face on: steel bezel, gold hands, the second hand sweeping (no art)."""
    p.save()
    p.setClipRect(r)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    bg = QRadialGradient(r.center(), max(r.width(), r.height()) * 0.7)
    bg.setColorAt(0, QColor(40, 34, 26))
    bg.setColorAt(1, QColor(6, 6, 8))
    p.fillRect(r, bg)
    c = r.center()
    R = min(r.width(), r.height()) * 0.40
    # strap
    strap = QLinearGradient(QPointF(c.x() - R * 0.6, 0), QPointF(c.x() + R * 0.6, 0))
    strap.setColorAt(0, QColor(30, 30, 34))
    strap.setColorAt(0.5, QColor(70, 70, 78))
    strap.setColorAt(1, QColor(30, 30, 34))
    p.fillRect(QRectF(c.x() - R * 0.62, r.top(), R * 1.24, r.height()), strap)
    for k in range(-6, 7):
        p.fillRect(QRectF(c.x() - R * 0.62, c.y() + k * R * 0.32 - 0.5, R * 1.24, 1), QColor(18, 18, 20))
    bezel = QLinearGradient(QPointF(c.x() - R, c.y() - R), QPointF(c.x() + R, c.y() + R))
    bezel.setColorAt(0, QColor(236, 236, 240))
    bezel.setColorAt(0.5, QColor(120, 122, 130))
    bezel.setColorAt(1, QColor(210, 210, 216))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(bezel)
    p.drawEllipse(c, R * 1.12, R * 1.12)
    p.setBrush(QColor(18, 30, 54))
    p.drawEllipse(c, R * 0.98, R * 0.98)
    face = QRadialGradient(QPointF(c.x() - R * 0.3, c.y() - R * 0.4), R * 1.2)
    face.setColorAt(0, QColor(40, 62, 104))
    face.setColorAt(1, QColor(10, 18, 34))
    p.setBrush(face)
    p.drawEllipse(c, R * 0.9, R * 0.9)
    for i in range(60):
        a = i * math.tau / 60
        big = i % 5 == 0
        p.setPen(QPen(alpha(QColor(240, 236, 220), 0.95 if big else 0.5), 2.2 if big else 0.8))
        r0 = R * (0.72 if big else 0.8)
        p.drawLine(QPointF(c.x() + math.sin(a) * r0, c.y() - math.cos(a) * r0),
                   QPointF(c.x() + math.sin(a) * R * 0.86, c.y() - math.cos(a) * R * 0.86))
    draw_text(p, "007", ui(R * 0.18, QFont.Weight.Bold, kern=1), alpha(GOLD, 0.9),
              QRectF(c.x() - R, c.y() + R * 0.28, R * 2, R * 0.24), Qt.AlignmentFlag.AlignHCenter)

    def hand(angle, length, width, color):
        p.save()
        p.translate(c)
        p.rotate(math.degrees(angle))
        path = QPainterPath()
        path.moveTo(-width, R * 0.1)
        path.lineTo(0, -length)
        path.lineTo(width, R * 0.1)
        path.closeSubpath()
        p.fillPath(path, color)
        p.restore()

    hand(math.tau * 10.15 / 12, R * 0.5, R * 0.06, GOLD)
    hand(math.tau * 0.13, R * 0.74, R * 0.045, GOLD_HI)
    hand(math.tau * ((t / 60.0) % 1.0), R * 0.82, R * 0.012, RED)
    p.setBrush(GOLD_HI)
    p.setPen(Qt.PenStyle.NoPen)
    p.drawEllipse(c, R * 0.05, R * 0.05)
    shine = QLinearGradient(QPointF(c.x(), c.y() - R), QPointF(c.x(), c.y()))
    shine.setColorAt(0, alpha(QColor("white"), 0.16))
    shine.setColorAt(1, alpha(QColor("white"), 0))
    p.setBrush(shine)
    p.drawEllipse(QRectF(c.x() - R * 0.8, c.y() - R * 0.88, R * 1.6, R * 0.9))
    p.restore()


def agent_photo(p: QPainter, r: QRectF, pix: QPixmap, lit: bool):
    """One of the game's character photos (grey) in a seat: the top square of it, a warm cast, a shade at the
    foot and a sheen, as a print in a frame."""
    p.save()
    p.setClipRect(r)
    side = min(pix.width(), pix.height())
    p.drawPixmap(r, pix, QRectF((pix.width() - side) / 2, 0, side, side))
    p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Multiply)
    p.fillRect(r, QColor(255, 236, 205) if lit else QColor(236, 228, 214))
    p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
    foot = QLinearGradient(r.topLeft(), r.bottomLeft())
    foot.setColorAt(0.6, QColor(0, 0, 0, 0))
    foot.setColorAt(1, QColor(0, 0, 0, 110))
    p.fillRect(r, foot)
    sheen = QLinearGradient(r.topLeft(), r.bottomRight())
    sheen.setColorAt(0, QColor(255, 255, 255, 40))
    sheen.setColorAt(0.45, QColor(255, 255, 255, 0))
    p.fillRect(r, sheen)
    p.restore()


def agent_silhouette(p: QPainter, r: QRectF, color: QColor, back: QColor):
    """Head and shoulders, for a seat with nobody's picture."""
    p.save()
    p.setClipRect(r)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    g = QLinearGradient(r.topLeft(), r.bottomLeft())
    g.setColorAt(0, back)
    g.setColorAt(1, mix(back, QColor(0, 0, 0), 0.6))
    p.fillRect(r, g)
    cx, w, h = r.center().x(), r.width(), r.height()
    body_path = QPainterPath()
    body_path.moveTo(r.left() + w * 0.06, r.bottom())
    body_path.cubicTo(r.left() + w * 0.08, r.top() + h * 0.70, r.left() + w * 0.28, r.top() + h * 0.64, cx - w * 0.12, r.top() + h * 0.62)
    body_path.lineTo(cx + w * 0.12, r.top() + h * 0.62)
    body_path.cubicTo(r.right() - w * 0.28, r.top() + h * 0.64, r.right() - w * 0.08, r.top() + h * 0.70, r.right() - w * 0.06, r.bottom())
    body_path.closeSubpath()
    p.fillPath(body_path, color)
    p.setBrush(color)
    p.setPen(Qt.PenStyle.NoPen)
    p.drawEllipse(QPointF(cx, r.top() + h * 0.40), w * 0.18, h * 0.19)
    # collar and tie
    tie = QPainterPath()
    tie.moveTo(cx - w * 0.1, r.top() + h * 0.63)
    tie.lineTo(cx, r.top() + h * 0.78)
    tie.lineTo(cx + w * 0.1, r.top() + h * 0.63)
    tie.closeSubpath()
    p.fillPath(tie, mix(color, QColor("white"), 0.55))
    p.restore()


# ---------------------------------------------------------------------------------------------- the key art

def cover(p: QPainter, img, r: QRectF, focus=(0.5, 0.5), zoom: float = 1.0, opacity: float = 1.0):
    """`img` filling `r`, cropped around `focus` (fractions of the image), `zoom` >= 1 closer in."""
    if img is None:
        return
    s = img.size() if hasattr(img, "size") else None
    iw, ih = s.width(), s.height()
    if isinstance(img, (QPixmap, QImage)):
        iw, ih = iw / img.devicePixelRatio(), ih / img.devicePixelRatio()
    sc = max(r.width() / iw, r.height() / ih) * zoom
    w, h = r.width() / sc, r.height() / sc
    x = min(max(iw * focus[0] - w / 2, 0), iw - w)
    y = min(max(ih * focus[1] - h / 2, 0), ih - h)
    dpr = img.devicePixelRatio()
    src = QRectF(x * dpr, y * dpr, w * dpr, h * dpr)
    p.save()
    p.setOpacity(opacity)
    if isinstance(img, QImage):
        p.drawImage(r, img, src)
    else:
        p.drawPixmap(r, img, src)
    p.restore()


def crop(img, center, width_frac: float, aspect: float):
    """The part of the key art around `center` (fractions), `width_frac` of its width, at `aspect` (w/h)."""
    iw, ih = img.width(), img.height()
    w = iw * width_frac
    h = w / aspect
    x = min(max(iw * center[0] - w / 2, 0), iw - w)
    y = min(max(ih * center[1] - h / 2, 0), ih - h)
    return QRectF(x, y, w, h)


class Backdrop:
    """The window's back layer: the key art drifting (or a barrel's rifling turning), under a fixed layer of shade
    and grain, with sparks rising. The art is scaled once and then only moved, so a frame is a few copies."""

    ZOOM = 1.16

    def __init__(self, w: int, h: int):
        self.w, self.h = w, h
        self.spark = {k: sprite(24, c) for k, c in (("fire", QColor(255, 140, 40)), ("gold", GOLD_HI))}
        rnd = random.Random(3)
        self.sparks = [(rnd.random(), rnd.random(), 0.4 + rnd.random() * 1.4, rnd.random() * 6.28, rnd.random())
                       for _ in range(54)]
        self.barrel = None
        self.art = None                      # (hero key, dpr, image)
        self.shade = {}

    def _art(self, hero, dpr):
        key = (hero.cacheKey(), dpr)
        if self.art is None or self.art[0] != key:
            iw, ih = hero.width(), hero.height()
            sc = max(self.w / iw, self.h / ih) * self.ZOOM
            img = QImage(round(iw * sc * dpr), round(ih * sc * dpr), QImage.Format.Format_ARGB32_Premultiplied)
            img.fill(INK)
            q = QPainter(img)
            q.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            q.setOpacity(0.46)
            q.drawPixmap(QRectF(0, 0, img.width(), img.height()), hero, QRectF(hero.rect()))
            q.end()
            img.setDevicePixelRatio(dpr)
            self.art = (key, img)
        return self.art[1]

    def _shade(self, dpr, dim):
        key = (dpr, dim)
        if key not in self.shade:
            img = QImage(round(self.w * dpr), round(self.h * dpr), QImage.Format.Format_ARGB32_Premultiplied)
            img.setDevicePixelRatio(dpr)
            img.fill(Qt.GlobalColor.transparent)
            q = QPainter(img)
            r = QRectF(0, 0, self.w, self.h)
            if dim < 1.0:
                q.fillRect(r, QColor(0, 0, 0, round(255 * (1 - dim))))
            g = QLinearGradient(0, 0, self.w, 0)     # dark on the left for the type, and at the foot for the controls
            g.setColorAt(0, QColor(0, 0, 0, 236))
            g.setColorAt(0.42, QColor(0, 0, 0, 170))
            g.setColorAt(0.75, QColor(0, 0, 0, 90))
            g.setColorAt(1, QColor(0, 0, 0, 130))
            q.fillRect(r, g)
            v = QLinearGradient(0, 0, 0, self.h)
            v.setColorAt(0, QColor(0, 0, 0, 70))
            v.setColorAt(0.55, QColor(0, 0, 0, 40))
            v.setColorAt(1, QColor(0, 0, 0, 225))
            q.fillRect(r, v)
            vig = QRadialGradient(QPointF(self.w * 0.5, self.h * 0.45), self.w * 0.75)
            vig.setColorAt(0.6, QColor(0, 0, 0, 0))
            vig.setColorAt(1, QColor(0, 0, 0, 160))
            q.fillRect(r, vig)
            grain = noise_image(256, 256, 7).convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
            q.setOpacity(0.05)
            q.setCompositionMode(QPainter.CompositionMode.CompositionMode_Overlay)
            q.drawTiledPixmap(r, QPixmap.fromImage(grain))
            q.end()
            self.shade[key] = img
        return self.shade[key]

    def key(self, hero, t: float, dim: float, dpr: float):
        """What the still part of the backdrop looks like at time t: it changes a few times a second."""
        if hero is not None:
            art = self._art(hero, dpr)
            ex, ey = art.width() - self.w * dpr, art.height() - self.h * dpr
            # a slow drift, in whole points: each step redraws the window, so a few steps a second at most
            step = max(1, round(dpr))
            ox = round(ex * (0.5 + 0.45 * math.sin(t * 0.018)) / step) * step
            oy = round(ey * (0.45 + 0.4 * math.cos(t * 0.015)) / step) * step
            return ("art", hero.cacheKey(), ox, oy, dim, dpr)
        return ("barrel", 0, dim, dpr)          # the drawn barrel behind everything holds still; the cards' turn

    def paint_base(self, p: QPainter, hero, key):
        """The art (or the barrel) under the shade and grain, for the moment `key` names."""
        dpr = key[-1]
        if key[0] == "art":
            p.drawImage(QPointF(-key[2] / dpr, -key[3] / dpr), self._art(hero, dpr))
        else:
            p.fillRect(QRectF(0, 0, self.w, self.h), INK)
            if self.barrel is None:
                self.barrel = rifling(1500, 1.0, 0.85)
            p.save()
            p.translate(self.w * 0.74, self.h * 0.46)
            p.rotate(17)
            p.setOpacity(0.55)
            p.drawImage(QRectF(-750, -750, 1500, 1500), self.barrel)
            p.restore()
        p.drawImage(QPointF(0, 0), self._shade(dpr, key[-2]))

    def spark_places(self, t: float, dim: float = 1.0):
        """(rect, opacity, kind) of every spark at time t."""
        out = []
        for i, (x0, y0, speed, phase, size) in enumerate(self.sparks):
            y = (y0 - t * speed * 0.018) % 1.0
            x = x0 + 0.02 * math.sin(t * 0.6 + phase) + 0.03 * (1 - y) * math.sin(phase)
            life = math.sin(math.pi * y)                     # fade in at the foot, out at the top
            flick = 0.6 + 0.4 * math.sin(t * (3 + size * 4) + phase)
            a = life * flick * (0.55 + 0.45 * size) * dim
            if a <= 0.02:
                continue
            s = 3 + size * 7
            out.append((QRectF(x * self.w - s, (0.25 + y * 0.8) * self.h - s, 2 * s, 2 * s), min(1.0, a),
                        "fire" if i % 3 else "gold"))
        return out

    def paint_sparks(self, p: QPainter, t: float, dim: float = 1.0):
        """Sparks drifting up out of the fire."""
        p.save()
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Plus)
        for r, a, kind in self.spark_places(t, dim):
            p.setOpacity(a)
            p.drawImage(r, self.spark[kind])
        p.restore()

    def paint(self, p: QPainter, hero, t: float, dim: float = 1.0, dpr: float = 2.0):
        self.paint_base(p, hero, self.key(hero, t, dim, dpr))
        self.paint_sparks(p, t, dim)


class Title:
    """The game's logo (art/logo.png) or the title in type, with a glow behind it and a sheen across it."""

    def __init__(self, logo, width: float, dpr: float):
        self.width, self.dpr = width, dpr
        self.set_logo(logo)

    def set_logo(self, logo):
        if logo is not None:
            self.image = logo.toImage() if isinstance(logo, QPixmap) else logo
            self.height = self.width * self.image.height() / self.image.width()
            self.drawn = False
        else:
            self.image = self._typeset()
            self.drawn = True
        img = self.image
        self.height = self.width * img.height() / img.width()
        self.scaled = img.scaled(round(self.width * self.dpr), round(self.height * self.dpr), Qt.AspectRatioMode.IgnoreAspectRatio,
                                 Qt.TransformationMode.SmoothTransformation).convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
        self.scaled.setDevicePixelRatio(self.dpr)

    def _typeset(self) -> QImage:
        """GOLDENEYE in gold capitals, 007 in red, for when there is no logo."""
        W, H, s = 1200, 240, 2
        img = QImage(W * s, H * s, QImage.Format.Format_ARGB32_Premultiplied)
        img.setDevicePixelRatio(s)
        img.fill(Qt.GlobalColor.transparent)
        p = QPainter(img)
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing)
        word = QPainterPath()
        word.addText(QPointF(0, 0), serif_caps(150, kern=2), "GOLDENEYE")
        f7 = QFont(_pick("seven", "Futura", "Arial Black", "DejaVu Sans", "Arial"))
        f7.setWeight(QFont.Weight.Black if not IS_MAC else QFont.Weight.Bold)
        f7.setItalic(True)
        f7.setPixelSize(200)
        seven = QPainterPath()
        seven.addText(QPointF(0, 0), f7, "007")
        wb, sb = word.boundingRect(), seven.boundingRect()
        # the word on a baseline, the 007 taller, overlapping the word's last letter a little
        word = QTransform().translate(-wb.left(), -wb.top() + (sb.height() - wb.height()) * 0.55).map(word)
        seven = QTransform().translate(word.boundingRect().right() - sb.left() + 4, -sb.top()).map(seven)
        both = word.boundingRect().united(seven.boundingRect())
        k = min((W - 20) / both.width(), (H - 20) / both.height())
        fit = QTransform().translate((W - both.width() * k) / 2, (H - both.height() * k) / 2).scale(k, k).translate(-both.left(), -both.top())
        word, seven = fit.map(word), fit.map(seven)
        wr = word.boundingRect()
        g = QLinearGradient(0, wr.top(), 0, wr.bottom())
        g.setColorAt(0, QColor(255, 244, 190))
        g.setColorAt(0.42, QColor(240, 186, 70))
        g.setColorAt(0.55, QColor(150, 92, 20))
        g.setColorAt(0.75, QColor(232, 170, 60))
        g.setColorAt(1, QColor(120, 70, 10))
        p.setPen(QPen(QColor(40, 22, 0), 2.5))
        p.setBrush(g)
        p.drawPath(word)
        sr = seven.boundingRect()
        g7 = QLinearGradient(0, sr.top(), 0, sr.bottom())
        g7.setColorAt(0, QColor(255, 80, 64))
        g7.setColorAt(0.5, QColor(214, 20, 24))
        g7.setColorAt(1, QColor(130, 0, 6))
        p.setPen(QPen(QColor(40, 0, 0), 9, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        p.drawPath(seven)
        p.setPen(QPen(QBrush(g7), 5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        p.setBrush(g7)
        p.drawPath(seven)
        p.end()
        return img

    SHEEN_PERIOD, SHEEN_RUN = 9.0, 1.6

    def paint_still(self, p: QPainter, x: float, y: float):
        """The title with a warm light behind it (part of the still picture)."""
        r = QRectF(x, y, self.width, self.height)
        p.save()
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Plus)
        p.translate(r.center())
        p.scale(1.0, self.height * 1.5 / (self.width * 0.62))
        g = QRadialGradient(QPointF(0, 0), self.width * 0.62)
        g.setColorAt(0, alpha(QColor(255, 150, 40), 0.22))
        g.setColorAt(0.5, alpha(QColor(255, 120, 30), 0.09))
        g.setColorAt(1, alpha(QColor(255, 110, 20), 0))
        p.fillRect(QRectF(-self.width * 0.62, -self.width * 0.62, self.width * 1.24, self.width * 1.24), g)
        p.restore()
        p.drawImage(r, self.scaled)

    def sheen_on(self, t: float) -> bool:
        return (t % self.SHEEN_PERIOD) / self.SHEEN_RUN < 1.08

    def paint_sheen(self, p: QPainter, x: float, y: float, t: float):
        """A band of light crossing the letters every few seconds (drawn every frame while it runs)."""
        k = (t % self.SHEEN_PERIOD) / self.SHEEN_RUN
        if k >= 1.0:
            return
        r = QRectF(x, y, self.width, self.height)
        img = QImage(self.scaled.size(), QImage.Format.Format_ARGB32_Premultiplied)
        img.setDevicePixelRatio(self.dpr)
        img.fill(Qt.GlobalColor.transparent)
        q = QPainter(img)
        bx = -self.width * 0.3 + k * self.width * 1.6
        band = QLinearGradient(QPointF(bx - 60, 0), QPointF(bx + 60, self.height))
        band.setColorAt(0, QColor(255, 255, 255, 0))
        band.setColorAt(0.5, QColor(255, 246, 210, 150))
        band.setColorAt(1, QColor(255, 255, 255, 0))
        q.fillRect(QRectF(0, 0, self.width, self.height), band)
        q.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
        q.drawImage(QRectF(0, 0, self.width, self.height), self.scaled)
        q.end()
        p.save()
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Plus)
        p.drawImage(r, img)
        p.restore()

    def paint(self, p: QPainter, x: float, y: float, t: float):
        self.paint_still(p, x, y)
        self.paint_sheen(p, x, y, t)


def barrel_dots_on(t: float, period: float = 12.0) -> bool:
    return (t % period) <= 3.4


def barrel_dots(p: QPainter, x0: float, x1: float, y: float, t: float, period: float = 12.0):
    """The opening's white dots running along a line, the last opening into a barrel's ring."""
    k = (t % period)
    if k > 3.2:
        return
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    for i in range(5):
        u = (k - i * 0.16) / 1.6
        if not 0 <= u <= 1.0:
            continue
        x = x0 + (x1 - x0) * (u * u * (3 - 2 * u)) * (0.5 + i * 0.12)
        a = math.sin(math.pi * min(1.0, u * 1.2)) if i < 4 else 1.0
        halo = QRadialGradient(QPointF(x, y), 12)
        halo.setColorAt(0, alpha(QColor("white"), 0.55 * a))
        halo.setColorAt(1, alpha(QColor("white"), 0))
        p.fillRect(QRectF(x - 12, y - 12, 24, 24), halo)
        p.setBrush(alpha(QColor("white"), a))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QPointF(x, y), 4.2, 4.2)
    if k > 1.7:                              # the last dot stops and opens into the barrel's ring
        u = min(1.0, (k - 1.7) / 1.0)
        fade = 1.0 - max(0.0, (k - 2.5) / 0.7)
        cx = x0 + (x1 - x0) * 0.98
        rad = 4 + u * 26
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(alpha(QColor("white"), 0.9 * fade), 2.0))
        p.drawEllipse(QPointF(cx, y), rad, rad)
        p.setPen(QPen(alpha(RED, 0.8 * fade * u), 1.5))
        p.drawEllipse(QPointF(cx, y), rad * 0.55, rad * 0.55)
    p.restore()


# ---------------------------------------------------------------------------------------------- the file folder

class Dossier:
    """The MI6 file folder on the right: drawn once per size, then the page's contents are typed on it."""

    def __init__(self):
        self.paper = QPixmap.fromImage(noise_image(320, 320, 21))
        self.cache = {}

    def paint_folder(self, p: QPainter, r: QRectF, tab: str, t: float):
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        # shadow on the desk
        for i in range(8):
            p.fillRect(r.adjusted(-i + 6, -i + 10, i + 6, i + 10), QColor(0, 0, 0, 14))
        back = QPainterPath()
        tab_w = 190
        back.moveTo(r.left(), r.top() + 26)
        back.lineTo(r.left() + 12, r.top())
        back.lineTo(r.left() + tab_w, r.top())
        back.lineTo(r.left() + tab_w + 22, r.top() + 26)
        back.lineTo(r.right(), r.top() + 26)
        back.lineTo(r.right(), r.bottom())
        back.lineTo(r.left(), r.bottom())
        back.closeSubpath()
        g = QLinearGradient(r.topLeft(), r.bottomRight())
        g.setColorAt(0, MANILA_DARK)
        g.setColorAt(1, mix(MANILA_DARK, QColor(70, 50, 20), 0.35))
        p.fillPath(back, g)
        p.setPen(QPen(MANILA_EDGE, 1))
        p.drawPath(back)
        draw_text(p, tab, typed(13, True, kern=2.5), PAPER_INK, QRectF(r.left() + 22, r.top() + 2, tab_w - 20, 24))
        # the page
        page = QRectF(r.left() + 10, r.top() + 34, r.width() - 20, r.height() - 44)
        pg = QLinearGradient(page.topLeft(), page.bottomRight())
        pg.setColorAt(0, QColor(238, 224, 186))
        pg.setColorAt(0.6, MANILA)
        pg.setColorAt(1, mix(MANILA, MANILA_DARK, 0.6))
        p.fillRect(page, pg)
        p.save()
        p.setOpacity(0.16)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Multiply)
        p.drawTiledPixmap(page, self.paper)
        p.restore()
        # ruled lines, very faint, and the margin
        p.setPen(QPen(alpha(QColor(120, 140, 170), 0.18), 1))
        y = page.top() + 64
        while y < page.bottom() - 8:
            p.drawLine(QPointF(page.left() + 8, y), QPointF(page.right() - 8, y))
            y += 22
        p.setPen(QPen(alpha(QColor(190, 60, 60), 0.30), 1))
        p.drawLine(QPointF(page.left() + 28, page.top() + 4), QPointF(page.left() + 28, page.bottom() - 4))
        # the page's edge darkened
        edge = QLinearGradient(page.topLeft(), page.topRight())
        edge.setColorAt(0, QColor(80, 50, 10, 40))
        edge.setColorAt(0.05, QColor(80, 50, 10, 0))
        edge.setColorAt(0.95, QColor(80, 50, 10, 0))
        edge.setColorAt(1, QColor(80, 50, 10, 50))
        p.fillRect(page, edge)
        p.restore()
        return page

    def photo(self, p: QPainter, r: QRectF, angle: float, paint_inside, part: str = "all"):
        """A photo with a white border, clipped on at the top. part: all, frame (no picture, no clip: the
        picture moves and is drawn every frame) or inside (the picture, its sheen and the clip)."""
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.translate(r.center())
        p.rotate(angle)
        box = QRectF(-r.width() / 2, -r.height() / 2, r.width(), r.height())
        inner = box.adjusted(7, 7, -7, -22)
        if part in ("all", "frame"):
            for i in range(5):
                p.fillRect(box.adjusted(-i + 3, -i + 4, i + 3, i + 4), QColor(0, 0, 0, 18))
            p.fillRect(box, QColor(246, 242, 232))
            p.fillRect(inner, QColor(20, 20, 22))
        if part in ("all", "inside"):
            p.save()
            p.setClipRect(inner)
            paint_inside(p, inner)
            p.restore()
            p.setPen(QPen(QColor(0, 0, 0, 60), 1))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRect(inner)
            sh = QLinearGradient(inner.topLeft(), inner.bottomRight())
            sh.setColorAt(0, QColor(255, 255, 255, 34))
            sh.setColorAt(0.4, QColor(255, 255, 255, 0))
            p.fillRect(inner, sh)
            clip = QPainterPath()
            cx, cy = box.left() + box.width() * 0.62, box.top() - 10
            w = 14
            clip.moveTo(cx, cy + 40)
            clip.lineTo(cx, cy + 4)
            clip.arcTo(QRectF(cx, cy - 2, w, 12), 180, -180)
            clip.lineTo(cx + w, cy + 48)
            clip.arcTo(QRectF(cx + 2.5, cy + 42, w - 5, 10), 0, -180)
            clip.lineTo(cx + 2.5, cy + 10)
            steel = QLinearGradient(QPointF(cx, 0), QPointF(cx + w, 0))
            steel.setColorAt(0, QColor(120, 124, 132))
            steel.setColorAt(0.5, QColor(232, 234, 240))
            steel.setColorAt(1, QColor(110, 112, 120))
            pen = QPen(QBrush(steel), 2.6)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(QPen(QColor(0, 0, 0, 70), 2.6))
            p.drawPath(clip.translated(1.5, 1.5))
            p.setPen(pen)
            p.drawPath(clip)
        p.restore()

    def stamp(self, p: QPainter, c: QPointF, text: str, angle: float, size: float = 22):
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.translate(c)
        p.rotate(angle)
        f = heavy(size, kern=3)
        w = text_width(text, f) + 26
        h = size + 16
        box = QRectF(-w / 2, -h / 2, w, h)
        p.setOpacity(0.78)
        p.setPen(QPen(STAMP, 2.6))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(box, 4, 4)
        p.setPen(QPen(STAMP, 1))
        p.drawRoundedRect(box.adjusted(4, 4, -4, -4), 2, 2)
        draw_text(p, text, f, STAMP, box, Qt.AlignmentFlag.AlignHCenter, elide=False)
        # worn ink: paper showing through
        p.setOpacity(0.5)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationOut)
        p.drawTiledPixmap(box, self.paper, QPointF(37, 11))
        p.restore()


def signal_bars(p: QPainter, r: QRectF, ms):
    """Connection strength from a round trip: four bars."""
    n = 0 if ms is None else 4 if ms < 60 else 3 if ms < 120 else 2 if ms < 200 else 1
    color = GOOD if n >= 3 else WARN if n == 2 else RED
    w = (r.width() - 6) / 4
    for i in range(4):
        h = r.height() * (0.35 + 0.65 * (i + 1) / 4)
        bar = QRectF(r.left() + i * (w + 2), r.bottom() - h, w, h)
        p.fillRect(bar, color if i < n else alpha(DIM, 0.25))
