"""A single drag surface bridging the edge tab, panel and each device tile."""
from __future__ import annotations

from PySide6.QtCore import QEasingCurve, QEvent, QPoint, QRect, Qt, QTimer, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QPushButton, QWidget

from . import theme
from .dropwindow import DropTarget, blossom, find_devices


def _device(painter, center, system, color):
    painter.save()
    painter.translate(center)
    painter.setBrush(Qt.NoBrush)
    painter.setPen(QPen(color, 2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    if system in ('Android', 'iOS'):
        painter.drawRoundedRect(-9, -15, 18, 30, 4, 4)
        painter.drawLine(-2, -11, 2, -11)
        painter.drawLine(-3, 11, 3, 11)
    else:
        painter.drawRoundedRect(-16, -12, 32, 21, 3, 3)
        painter.drawLine(0, 9, 0, 14)
        painter.drawLine(-7, 14, 7, 14)
    painter.restore()


class QuickDrop(QWidget):
    _found = Signal(int, object, str)

    def __init__(self, window, blocked=lambda: False):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowDoesNotAcceptFocus |
                         Qt.WindowStaysOnTopHint | Qt.NoDropShadowWindowHint)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setWindowTitle('Hanami Drop')
        self.dialog = window
        self.blocked = blocked
        self.target = DropTarget(self, edge=self.drag)
        self._found.connect(self._devices, Qt.QueuedConnection)
        self.dialog.direct_progress.connect(self._progress)
        self.slide = QVariantAnimation(self, duration=135)
        self.slide.setEasingCurve(QEasingCurve.OutCubic)
        self.slide.setEndValue(0)
        self.slide.valueChanged.connect(lambda value: self.update())
        self.dismiss = QTimer(self, singleShot=True)
        self.dismiss.timeout.connect(self.clear)
        self.turn = QTimer(self, singleShot=True)
        self.turn.timeout.connect(self._turn_page)
        self.cancel = QPushButton('Cancel', self)
        self.cancel.setAccessibleName('Cancel transfer')
        self.cancel.setCursor(Qt.PointingHandCursor)
        self.cancel.clicked.connect(self._cancel)
        self.cancel.hide()
        self.generation = 0
        self.paths = ()
        self.tiles = []
        self.selected = None
        self.percent = None

    def clear(self):
        self.generation += 1
        self.slide.stop()
        self.dismiss.stop()
        self.turn.stop()
        self.paths = ()
        self.tiles = []
        self.selected = None
        self.percent = None
        self.cancel.hide()
        self.hide()

    def suppress(self):
        if self.percent is not None and self.dialog.burst:
            self.dialog.burst.stop()
        self.clear()

    def drag(self, source, kind, paths, point):
        if kind in (QEvent.DragEnter, QEvent.Drop) and self.blocked():
            self.suppress()
            return False
        if self.dialog.busy:
            return False
        if kind == QEvent.DragLeave:
            if self.paths:
                # Windows changes drop targets when crossing between top-level windows.
                self.turn.stop()
                self.dismiss.start(180)
                self.selected = None
                self.update()
            return False
        if kind == QEvent.DragEnter and source is not self and self.paths != paths:
            self._open(source, paths, point)
        if not self.paths or paths != self.paths:
            if self.paths:
                self.clear()
            return False
        self.dismiss.stop()
        pos = self.mapFromGlobal(point)
        peer = next((device for rect, device in self.tiles if rect.contains(pos)), None)
        if kind == QEvent.Drop:
            # Never select for the first time on release, including after discovery,
            # a page turn or a change of files under the pointer.
            if peer and peer == self.selected and self.dialog.send_direct(paths, peer, point):
                return True
            self.clear()
            return False
        self._hover_page(pos)
        if peer != self.selected:
            self.slide.stop()
            self.selected = peer
            self.update()
        return True

    def _open(self, source, paths, point):
        self.clear()
        self.paths = paths
        self.area = source.screen().availableGeometry()
        self.left = source.edge == 'left'
        self.anchor = point.y()
        self.peers = []
        self.page = 0
        self.info = 'Looking for devices…'
        self._layout()
        self.show()
        generation = self.generation
        find_devices(lambda local, peers, error: self._found.emit(generation, peers, error))

    def _place(self, width, height):
        area = self.area
        x = area.left() if self.left else area.right() - width + 1
        y = max(area.top(), min(self.anchor - height // 2, area.bottom() - height + 1))
        self.setGeometry(x, y, width, height)

    def _devices(self, generation, peers, error):
        if generation != self.generation or not self.paths:
            return
        if self.blocked():
            self.suppress()
            return
        self.peers = [p for p in peers if p.online and p.files]
        self.info = error or 'No devices available. Check Tailscale and Taildrop on both devices.'
        self._layout()
        if self.tiles and theme.motion_on():
            self.slide.setStartValue(-24 if self.left else 24)
            self.slide.start()

    def _layout(self):
        cols = 3 if len(self.peers) >= 3 and self.area.width() >= 440 else 2
        rows = max(1, min(3, (self.area.height() - 120) // 112))
        size = cols * rows
        self.pages = max(1, (len(self.peers) + size - 1) // size)
        shown = self.peers[self.page * size:(self.page + 1) * size]
        rows = max(1, (len(shown) + cols - 1) // cols)
        w = 144 * cols + 24
        h = 88 + rows * 112 + (32 if self.pages > 1 else 0)
        self._place(w, h)
        self.selected = None
        self.tiles = []
        for i, peer in enumerate(shown):
            row, col = divmod(i, cols)
            count = min(cols, len(shown) - row * cols)
            self.tiles.append((QRect(16 + (cols - count) * 72 + 144 * col, 50 + row * 112, 136, 104), peer))
        self.arrows = {}
        if self.pages > 1:
            for direction in (-1, 1):
                if 0 <= self.page + direction < self.pages:
                    self.arrows[direction] = QRect(16 if direction < 0 else w - 108, h - 72, 92, 30)
        self.update()

    def _hover_page(self, pos):
        direction = next((d for d, rect in self.arrows.items() if rect.contains(pos)), 0)
        if not direction:
            self.turn.stop()
        elif not self.turn.isActive() or self.direction != direction:
            self.direction = direction
            self.turn.start(420)

    def _turn_page(self):
        self.page += self.direction
        self._layout()

    def _cancel(self):
        if self.dialog.busy and self.dialog.direct:
            self.cancel.setEnabled(False)
            self.dialog.send.click()
            self.info = 'Cancelling the transfer…'
            self.update()

    def _progress(self, percent, text, finished):
        if not self.isVisible():
            return  # Hiding the panel never interrupts a transfer already accepted.
        self.turn.stop()
        self.tiles = []
        self.paths = ()
        self.percent = percent
        self.info = text
        self._place(352, 110)
        if not self.cancel.isVisible():
            self.cancel.setGeometry(252, 57, 82, 33)
            self.cancel.setStyleSheet(f'QPushButton {{color:{theme.ink()};border:1px solid {theme.ink()};'
                                      'border-radius:14px;background:transparent;}')
            self.cancel.setEnabled(True)
        self.cancel.setVisible(not finished)
        self.update()
        if finished:
            self.dismiss.start(5200 if percent < 0 else 2200)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        c = theme.colors()
        rose = QColor(theme.ink())
        if self.paths:
            p.fillRect(self.rect(), QColor(0, 0, 0, 1))
        p.setPen(QPen(c.border, 1))
        p.setBrush(QColor('#202127' if theme.is_dark() else '#ffffff'))
        p.drawRoundedRect(self.rect().adjusted(1, 1, -2, -2), 19, 19)

        def label(bounds, text, font, color, align=Qt.AlignCenter):
            p.setPen(color)
            p.setFont(font)
            if not align & Qt.TextWordWrap:
                text = p.fontMetrics().elidedText(text, Qt.ElideMiddle, bounds.width())
            p.drawText(bounds, align, text)

        left = Qt.AlignLeft | Qt.AlignVCenter
        small, bold = theme.font(9.5), theme.font(10.5, QFont.DemiBold)
        if self.percent is not None:
            if self.percent < 0:
                label(QRect(20, 12, 312, 86), self.info, bold, c.text, left | Qt.TextWordWrap)
                return
            p.drawPixmap(14, 16, blossom(self.percent, self.devicePixelRatioF(), 78))
            label(QRect(94, 14, 238, 40), self.info, bold, c.text, left)
            label(QRect(94, 51, 128, 40), f'{self.percent}%', theme.serif(18), rose, left)
            return

        w, h = self.width(), self.height()
        label(QRect(19, 6, 180, 38), 'Send to', theme.serif(16), c.text, left)
        count = len(self.paths)
        label(QRect(w - 118, 8, 98, 36), '1 file' if count == 1 else f'{count} files',
              small, c.dim, Qt.AlignRight | Qt.AlignVCenter)
        if not self.tiles:
            label(QRect(26, 51, w - 52, 110), self.info, bold, c.dim, Qt.AlignCenter | Qt.TextWordWrap)
            return

        if self.slide.state() == QVariantAnimation.Running:
            p.translate(self.slide.currentValue(), 0)
        for rect, peer in self.tiles:
            active = peer == self.selected
            p.setPen(QPen(rose if active else c.border, 2 if active else 1))
            p.setBrush(QColor('#492c3d' if theme.is_dark() else '#ffe8ef') if active else c.tile)
            p.drawRoundedRect(rect, 14, 14)
            _device(p, rect.center() - QPoint(0, 21), peer.system, rose if active else c.text)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(theme.running_ink()))
            p.drawEllipse(rect.topRight() + QPoint(-13, 14), 4, 4)
            label(rect.adjusted(7, 51, -7, -27), peer.name, bold, c.text)
            label(rect.adjusted(7, 74, -7, -6), peer.system, small, c.dim)
        if self.pages > 1:
            label(QRect(0, h - 72, w, 30), f'{self.page + 1} / {self.pages}', small, c.dim)
            for direction, rect in self.arrows.items():
                label(rect, '‹ Previous' if direction < 0 else 'Next ›', bold, rose)
        hint = 'Drop on a device to send.'
        if self.selected:
            hint = f'{self.selected.name}  ·  {self.selected.address}'
        label(QRect(14, h - 39, w - 28, 31), hint, small, rose if self.selected else c.dim)
