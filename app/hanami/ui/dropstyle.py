"""Shared device cards and Hanami Drop artwork for the launcher and edge."""
from __future__ import annotations

from PySide6.QtCore import QPoint, QRect, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QPushButton

from . import suiteicons, theme


def send_icon(size):
    image = QPixmap(size * 2, size * 2)
    image.setDevicePixelRatio(2)
    image.fill(Qt.transparent)
    p = QPainter(image)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(theme.ACCENT))
    area = QRectF(0, 0, size, size)
    p.drawRoundedRect(area, size * .23, size * .23)
    plane = suiteicons.pixmap('send', theme.ROSE, round(size * 1.24))
    p.drawPixmap(area.adjusted(size * .19, size * .19, -size * .19, -size * .19), plane, QRectF(plane.rect()))
    p.end()
    return image


def text(p, bounds, value, font, color, align=Qt.AlignCenter):
    p.setPen(color)
    p.setFont(font)
    if not align & Qt.TextWordWrap:
        value = p.fontMetrics().elidedText(value, Qt.ElideMiddle, bounds.width())
    p.drawText(bounds, align, value)


def _device(p, center, mobile, online):
    p.save()
    p.translate(center)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(theme.ACCENT) if online else theme.colors().chip)
    p.drawRoundedRect(-22, -22, 44, 44, 11, 11)
    p.setBrush(Qt.NoBrush)
    p.setPen(QPen(QColor(theme.ROSE) if online else theme.colors().dim, 2.1, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    if mobile:
        p.drawRoundedRect(-7, -12, 14, 24, 3, 3)
        p.drawLine(-2, 8, 2, 8)
    else:
        p.drawRoundedRect(-12, -10, 24, 16, 2, 2)
        p.drawLine(0, 6, 0, 10)
        p.drawLine(-5, 10, 5, 10)
    p.restore()


def device_card(p, rect, peer, selected, status='Online', hover=False, focused=False):
    c = theme.colors()
    p.save()
    p.setRenderHint(QPainter.Antialiasing)
    p.translate(rect.topLeft())
    w, h = rect.width(), rect.height()
    ink = QColor(theme.ink())
    face = theme.panel_fill()
    if not theme.glass_on():
        face = QColor(c.card)
        face.setAlpha(240)
    area = QRectF(1, 1, w - 2, h - 2)
    p.setBrush(face)
    p.setPen(QPen(ink if selected else c.edge if hover else c.border, 2 if selected else 1))
    p.drawRoundedRect(area, 16, 16)
    if selected or hover:
        tint = QColor(theme.ACCENT)
        tint.setAlpha((30 if selected else 16) if theme.is_dark() else (104 if selected else 57))
        p.setBrush(tint)
        p.setPen(Qt.NoPen)
        p.drawRoundedRect(area, 16, 16)
    if selected:
        suiteicons.draw(p, QRectF(w - 35, 6, 28, 28), 'check_circle', ink, 18)
    if focused:
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(theme.keyed_face()))
        p.drawRoundedRect(area.adjusted(2, 2, -2, -2), 14, 14)
    horizontal = w >= 252
    center = QRect(0, 0, w, h).center()
    at = center.x() if not horizontal else 42
    _device(p, QPoint(at, center.y() if horizontal else 36),
            peer.system in ('Android', 'iOS'), peer.online)
    x, y, wide = (80, h // 2 - 26, w - 120) if horizontal else (8, 61, w - 16)
    align = Qt.AlignVCenter | Qt.AlignLeft if horizontal else Qt.AlignCenter
    text(p, QRect(x, y, wide, 26), peer.name, theme.serif(12), c.text if peer.online else c.dim, align)
    subtitle = peer.system if status == 'Online' else status
    p.setFont(theme.text('small'))
    span = min(wide - 14, p.fontMetrics().horizontalAdvance(subtitle))
    start = x if horizontal else (w - span - 14) // 2
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(theme.running_ink()) if peer.online else c.dim)
    p.drawEllipse(QRectF(start + 1, y + 34, 7, 7))
    text(p, QRect(start + 14, y + 26, span + 1, 22), subtitle, theme.text('small'), c.dim)
    p.restore()


class DeviceButton(QPushButton):
    """Native focus, keyboard and accessibility with the same art as Quick Drop."""

    def __init__(self, peer, status):
        super().__init__()
        self.peer = peer
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedHeight(122)
        self.set_status(status)

    def set_status(self, status):
        self.status = status
        self.setAccessibleName(f'{self.peer.label} · {status}')
        self.setToolTip(self.accessibleName())
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        device_card(p, self.rect(), self.peer, self.isChecked(), self.status,
                    self.isEnabled() and self.underMouse(), self.hasFocus() and bool(self.property('keyed')))
