"""A single drag surface bridging the edge tab, panel and each device tile."""
from __future__ import annotations

from PySide6.QtCore import QEasingCurve, QEvent, QPoint, QRect, QRectF, Qt, QTimer, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath
from PySide6.QtWidgets import QPushButton, QWidget

from .. import drop, feel
from . import suiteicons, theme
from .dropstyle import device_card, text
from .dropwindow import DropTarget, blossom, find_devices
from .panel import BLOSSOM
from .suitebloom import Blossom


class QuickDrop(QWidget):
    _found = Signal(int, object, str)

    def __init__(self, window, blocked=lambda: False):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowDoesNotAcceptFocus |
                         Qt.WindowStaysOnTopHint | Qt.NoDropShadowWindowHint)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setWindowTitle('Hanami Drop')
        theme.frost(self, fade=False, own_mode=True)
        self.blossom = Blossom(self, BLOSSOM, corner=(1, None), strength=(.42, .32),
                               dims=False, bed=False)
        theme.restyle(self, lambda: theme.card_style() + theme.glass_buttons())
        self.dialog = window
        self.blocked = blocked
        self.target = DropTarget(self, edge=self.drag)
        self._found.connect(self._devices, Qt.QueuedConnection)
        self.dialog.transfer_progress.connect(self._progress)
        self.slide = QVariantAnimation(self, duration=135)
        self.slide.setEasingCurve(QEasingCurve.OutCubic)
        self.slide.setEndValue(0)
        self.slide.valueChanged.connect(lambda value: self.update())
        self.dismiss = QTimer(self, singleShot=True)
        self.dismiss.timeout.connect(self._leave)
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

    def clear(self, hide=True):
        self.generation += 1
        self.slide.stop()
        self.dismiss.stop()
        self.turn.stop()
        self.paths = ()
        self.tiles = []
        self.selected = None
        self.percent = None
        self.cancel.hide()
        if hide:
            self.hide()

    def suppress(self):
        if self.percent is not None and self.dialog.burst:
            self.dialog.burst.stop()
        self.clear()

    def drag(self, source, kind, paths, point):
        if kind in (QEvent.DragEnter, QEvent.Drop) and self.blocked():
            feel.write('edge drop', 0, 'drag blocked by panel visibility')
            self.suppress()
            return False
        if kind == QEvent.DragLeave:
            if self.paths:
                # Windows changes drop targets when crossing between top-level windows.
                self.turn.stop()
                self.dismiss.start(180)
                self.selected = None
                self.update()
            return False
        # A progress or completion card can itself be covering the edge tab.
        if kind == QEvent.DragEnter and self.paths != paths:
            self._open(source, paths, point)
        if not self.paths or paths != self.paths:
            if self.paths:
                self.clear()
            return False
        self.dismiss.stop()
        pos = self.mapFromGlobal(point)
        peer = next((device for rect, device in self.tiles if rect.contains(pos)), None)
        if self.dialog.busy:
            if kind == QEvent.Drop:
                self._restore_transfer()
                return False
            return True
        if kind == QEvent.Drop:
            # Never select for the first time on release, including after discovery,
            # a page turn or a change of files under the pointer.
            if peer and peer == self.selected:
                self.paths = ()
                if self.dialog.send_direct(paths, peer, point):
                    return True
            self.clear()
            return False
        self._hover_page(pos)
        if peer != self.selected:
            self.slide.stop()
            self.selected = peer
            self.update()
        return True

    def _anchor(self, source, point):
        self.area = source.screen().availableGeometry()
        self.left = source.edge == 'left'
        self.anchor = point.y()

    def _open(self, source, paths, point):
        self.clear(hide=source is not self)
        feel.write('edge drop', 0, 'drag entered while busy' if self.dialog.busy else 'drag entered')
        if source is not self:
            self._anchor(source, point)
        self.paths = paths
        self.setAccessibleName('Choose a device')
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
        self.info = error or 'No devices available. Check Taildrop or open Hanami Drop to use LocalSend.'
        self._layout()
        if self.tiles and theme.motion_on():
            self.slide.setStartValue(-24 if self.left else 24)
            self.slide.start()

    def _layout(self):
        cols = 3 if len(self.peers) >= 3 and self.area.width() >= 474 else 2
        rows = max(1, min(3, (self.area.height() - 132) // 132))
        size = cols * rows
        self.pages = max(1, (len(self.peers) + size - 1) // size)
        shown = self.peers[self.page * size:(self.page + 1) * size]
        rows = max(1, (len(shown) + cols - 1) // cols)
        w = 150 * cols + 24
        h = 96 + rows * 132 + (32 if self.pages > 1 else 0)
        self._place(w, h)
        self.selected = None
        self.tiles = []
        for i, peer in enumerate(shown):
            row, col = divmod(i, cols)
            count = min(cols, len(shown) - row * cols)
            self.tiles.append((QRect(17 + (cols - count) * 75 + 150 * col, 56 + row * 132, 140, 122), peer))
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
        if self.dialog.busy:
            self.cancel.setEnabled(False)
            self.dialog.send.click()
            self.info = 'Cancelling the transfer…'
            self.update()

    def _restore_transfer(self):
        self.paths = ()
        self.dismiss.stop()
        self._progress(self.dialog.last_percent, self.dialog.transfer_text, False)

    def _leave(self):
        if self.paths and self.dialog.busy:
            self._restore_transfer()
        else:
            self.clear()

    def _progress(self, percent, text, finished):
        if not self.isVisible():
            return  # Hiding the panel never interrupts a transfer already accepted.
        if self.paths and not finished:
            self.update()  # Do not move a target under a second drag.
            return
        if finished:
            # A drag started while busy must never become a send when the old job ends.
            self.clear(hide=False)
        self.turn.stop()
        self.tiles = []
        self.paths = ()
        self.percent = percent
        self.info = text
        self._place(372, 146 if finished and percent < 0 else 116)
        if not self.cancel.isVisible():
            self.cancel.setGeometry(262, 62, 92, 34)
        self.cancel.setEnabled(not finished and not (self.dialog.busy and self.dialog.cancel.is_set()))
        self.cancel.setVisible(not finished)
        self.setAccessibleName(text)
        self.update()
        if finished:
            self.dismiss.start(7000 if percent < 0 else 3200)

    def paintEvent(self, event):
        with theme.mode_of(self):
            self._paint(event)

    def _paint(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        c, ink = theme.colors(), QColor(theme.ink())
        w, h = self.width(), self.height()
        if self.paths:
            p.fillRect(self.rect(), QColor(0, 0, 0, 1))
        theme.paint_glass(p, self.rect(), 19)
        clip = QPainterPath()
        clip.addRoundedRect(QRectF(self.rect()), 19, 19)
        p.setClipPath(clip)
        if self.percent is None:
            self.blossom.paint(p, event.region())
        left, right = Qt.AlignLeft | Qt.AlignVCenter, Qt.AlignRight | Qt.AlignVCenter
        small, bold = theme.text('small'), theme.text('heading')
        if self.percent is not None:
            waiting = self.percent in (drop.CONFIRMING, drop.AWAITING_ACCEPT, drop.CHECK_FOLDER)
            if self.percent < 0 and not waiting:
                suiteicons.draw(p, QRectF(17, 0, 36, h), 'info', ink, 26)
                text(p, QRect(64, 10, w - 84, h - 20), self.info, theme.text('body'),
                     c.text, left | Qt.TextWordWrap)
                return
            frame = self.dialog.flower_frame if waiting else self.percent
            picture = blossom(frame, self.devicePixelRatioF(), 78)
            p.drawPixmap(17, 17, picture)
            text(p, QRect(99, 10, w - 115, 52), self.info, theme.text('body'), c.text, left | Qt.TextWordWrap)
            if waiting:
                hint = 'Delivery pending' if self.percent == drop.CHECK_FOLDER else 'Check your device'
                text(p, QRect(99, 63, 154, 32), hint, small, ink, left)
            elif self.percent == 100:
                suiteicons.draw(p, QRectF(98, 58, 26, 34), 'check_circle', ink, 22)
                text(p, QRect(132, 59, w - 154, 33), 'Transfer complete', bold, ink, left)
            else:
                text(p, QRect(99, 61, 150, 34), f'{self.percent}%', theme.serif(18), ink, left)
            return

        busy = self.dialog.busy
        text(p, QRect(20, 9, w - 120, 38), 'Transfer in progress' if busy else 'Send to', theme.serif(16), c.text, left)
        count = len(self.paths)
        text(p, QRect(w - 118, 10, 98, 36), '1 file' if count == 1 else f'{count} files', small, c.text, right)
        if not self.tiles:
            suiteicons.draw(p, QRectF(0, 60, w, 40), 'send' if self.info.startswith('Looking') else 'info', ink, 28)
            text(p, QRect(24, 106, w - 48, 88), self.info, theme.text('body'), c.text,
                 Qt.AlignCenter | Qt.TextWordWrap)
            return

        p.save()
        if self.slide.state() == QVariantAnimation.Running:
            p.translate(self.slide.currentValue(), 0)
        for rect, peer in self.tiles:
            device_card(p, rect, peer, peer == self.selected and not busy)
        p.restore()
        if self.pages > 1:
            text(p, QRect(0, h - 72, w, 30), f'{self.page + 1} / {self.pages}', small, c.text)
            for direction, rect in self.arrows.items():
                previous = direction < 0
                arrow = QRectF(rect.left() if previous else rect.right() - 20, rect.top(), 20, rect.height())
                suiteicons.draw(p, arrow, 'back' if previous else 'next', ink, 16)
                text(p, rect.adjusted(20, 0, 0, 0) if previous else rect.adjusted(0, 0, -20, 0),
                     'Previous' if previous else 'Next', small, ink)
        hint = 'Drop on a device to send.'
        if busy:
            hint = 'Finish or cancel the current transfer first.'
        elif self.selected:
            hint = f'{self.selected.name}  ·  {self.selected.address}'
        text(p, QRect(14, h - 41, w - 28, 31), hint, small, ink if self.selected else c.text)
