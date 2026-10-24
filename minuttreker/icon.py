"""Иконка в трее — логотип из макета: жёлтый квадрат с тремя столбиками."""

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap

YELLOW = "#FFE14D"
INK = "#17122B"
GREEN = "#1FB86B"

MENU_QSS = f"""
QMenu {{ background: #FFFFFF; color: {INK}; border: 1px solid #ECE8F6; border-radius: 12px; padding: 6px;
         font-family: "Segoe UI"; font-size: 10pt; }}
QMenu::item {{ padding: 7px 24px 7px 14px; border-radius: 8px; }}
QMenu::item:selected {{ background: {YELLOW}; color: {INK}; }}
QMenu::item:disabled {{ color: #5A5470; }}
QMenu::separator {{ height: 1px; background: #ECE8F6; margin: 4px 8px; }}
"""


def _draw(size: int, playing: bool) -> QPixmap:
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    s = size / 24  # координаты из SVG-логотипа макета (viewBox 0 0 24 24)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor(YELLOW))
    p.drawRoundedRect(QRectF(0, 0, size, size), 8 * s, 8 * s)
    p.setBrush(QColor(INK))
    for x, y, h in ((4, 11, 9), (10, 4, 16), (16, 8, 12)):
        p.drawRoundedRect(QRectF(x * s, y * s, 4 * s, h * s), 1.5 * s, 1.5 * s)
    if playing:
        p.setBrush(QColor(GREEN))
        p.setPen(QColor(YELLOW))
        p.drawEllipse(QRectF(15 * s, 0.5 * s, 8.5 * s, 8.5 * s))
    p.end()
    return pm


def app_icon(playing: bool = False) -> QIcon:
    icon = QIcon()
    for size in (16, 20, 24, 32, 48, 64, 128, 256):
        icon.addPixmap(_draw(size, playing))
    return icon
