"""Cherry petals falling behind the cards of Hanami's window, in place of a photo there.

Pixel art, as in the suite's blossom theme: each petal is a small sprite that moves whole pixels at
a time and tumbles through four drawings, never turning smoothly. That also keeps them cheap: ten
steps a second, each repainting only where a petal was and where it now is.

They move only while the window is the one in use (so never behind a game, nor from the tray) and
the PC is on mains power; otherwise they hang still where they are, and cost nothing.
"""

from __future__ import annotations

import math
import random
import time

from PySide6.QtCore import QEvent, QObject, QPointF, QRect, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPixmap

from .. import win32
from . import theme

COUNT = 16
STEP_MS = 100               # between steps while they fall
WAIT_MS = 5000              # between looks at whether they may again: on battery, with animations off, or
                            # in a window Qt has as active while Windows has another in front
_CELL = 3                   # px: a sprite's pixel
_WIDE, _TALL = 4, 3         # a sprite, in its pixels
# Face on, tilted, edge on, the other side: which ink each is drawn in, and its pixels.
_FRAMES = (('face', ('.XX.', 'XXXX', '.XX.')), ('face', ('..XX', '.XXX', 'XX..')),
           ('edge', ('...X', '..X.', '.X..')), ('back', ('XX..', 'XXX.', '..XX')))
_LIGHT = {'petal': '#e08aa4', 'deep': '#c2255c', 'back': '#c96b8b', 'edge': '#a24b6a'}
_DARK = {'petal': '#e08cab', 'deep': '#f37aa5', 'back': '#bd6e91', 'edge': '#8f4f70'}
_DRIFTS = (0.05, 0.09, 0.14, 0.18)      # how far left a petal goes for each step down


class _Petal:
    def __init__(self, index: int):
        self.ink = 'deep' if index % 3 == 0 else 'petal'
        self.drift = _DRIFTS[index % len(_DRIFTS)]
        self.speed = random.uniform(6, 11)          # its pixels a second
        self.flutter = random.uniform(1.6, 3.2)     # s: to one side, then back
        self.tumble = random.choice((1.4, 2.0))     # s: through the four drawings
        self.phase = random.random()
        self.across = random.uniform(0, 1.1)        # where it starts, as a share of the width
        self.down = 0.0                             # how far it has fallen, in its pixels
        self.shown = None                           # (x, y, frame, opacity) as last placed, in screen pixels


class Petals(QObject):
    def __init__(self, window):
        super().__init__(window)
        self._window = window
        self._petals = [_Petal(i) for i in range(COUNT)]
        self._depth = 0                 # the way down, in their pixels, as last placed (0: not yet)
        self._ratio = 0.0               # the screen's scale they were placed at
        self._age = 0.0                 # s they have been falling, the still times left out
        self._last = 0.0
        self._art: dict = {}
        self._art_key = None
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        window.installEventFilter(self)

    def eventFilter(self, obj, event) -> bool:
        if event.type() in (QEvent.Show, QEvent.Hide, QEvent.WindowActivate, QEvent.WindowDeactivate,
                            QEvent.WindowStateChange):
            QTimer.singleShot(0, self, self._check)     # once the window is as the event says
        return False

    # ---------------------------------------------------------------- when they move
    def _in_use(self) -> bool:
        window = self._window
        return window.isVisible() and not window.isMinimized() and window.isActiveWindow()

    def _allowed(self) -> bool:
        return theme.motion_on() and win32.in_front(int(self._window.winId())) and not win32.on_battery()

    def falling(self) -> bool:
        return self._timer.isActive() and self._timer.interval() == STEP_MS

    def _check(self) -> None:
        if not self._in_use():
            self._timer.stop()
            return
        every = STEP_MS if self._allowed() else WAIT_MS
        if not self._timer.isActive() or self._timer.interval() != every:
            self._last = time.perf_counter()
            self._timer.start(every)

    def _tick(self) -> None:
        falling = self.falling()
        self._check()
        if not falling or not self.falling():
            return
        now = time.perf_counter()
        passed, self._last = min(now - self._last, 0.25), now       # held up for longer: no leap
        self._age += passed
        for petal in self._petals:
            petal.down += petal.speed * passed
        self.place(repaint=True)

    # ---------------------------------------------------------------- where they are
    def place(self, repaint: bool = False) -> None:
        """Each petal's place and drawing in the window as it is now; repaint asks for those that
        changed to be drawn (a window resized is drawn whole anyway)."""
        ratio = self._window.devicePixelRatioF()
        cell = max(1, round(_CELL * ratio))         # whole pixels of the screen, so they stay sharp
        width = max(1, math.ceil(self._window.width() * ratio / cell))
        depth = max(1, math.ceil(self._window.height() * ratio / cell)) + _TALL
        for i, petal in enumerate(self._petals):
            if not self._depth:                     # at the start, all the way down already
                petal.down = depth * (i + random.random()) / COUNT
            elif depth != self._depth:              # a window resized: spread over it as they were
                petal.down *= depth / self._depth
        self._depth, self._ratio = depth, ratio
        for petal in self._petals:
            if petal.down >= depth:
                petal.down %= depth
                petal.across = random.uniform(0, 1.1)
            fallen = int(petal.down)
            share = petal.down / depth
            aside = int((self._age / petal.flutter + petal.phase) % 2)
            x = int(petal.across * width - petal.drift * fallen) + aside
            frame = int((self._age / petal.tumble + petal.phase) % 1 * len(_FRAMES))
            opacity = math.ceil(min(1.0, share / 0.04, (1 - share) / 0.14) * 8) / 8
            shown = (x * cell, (fallen - _TALL) * cell, frame, opacity)
            if shown != petal.shown:
                if repaint:
                    for old in (petal.shown, shown):
                        if old is not None:
                            self._window.update(self._box(old, cell, ratio))
                petal.shown = shown

    @staticmethod
    def _box(shown, cell: int, ratio: float) -> QRect:
        return QRectF(shown[0] / ratio, shown[1] / ratio, _WIDE * cell / ratio, _TALL * cell / ratio).toAlignedRect()

    # ---------------------------------------------------------------- drawing
    def _sprites(self, cell: int, ratio: float) -> dict:
        dark = theme.is_dark()
        key = (cell, ratio, dark)
        if key != self._art_key:
            inks = _DARK if dark else _LIGHT
            self._art = {}
            for ink in ('petal', 'deep'):
                for index, (side, rows) in enumerate(_FRAMES):
                    sprite = QPixmap(_WIDE * cell, _TALL * cell)
                    sprite.fill(Qt.transparent)
                    painter = QPainter(sprite)
                    colour = QColor(inks[ink if side == 'face' else side])
                    for y, row in enumerate(rows):
                        for x, mark in enumerate(row):
                            if mark == 'X':
                                painter.fillRect(x * cell, y * cell, cell, cell, colour)
                    painter.end()
                    sprite.setDevicePixelRatio(ratio)
                    self._art[ink, index] = sprite
            self._art_key = key
        return self._art

    def paint(self, event) -> None:
        ratio = self._window.devicePixelRatioF()
        if ratio != self._ratio:        # not placed yet, or on a screen of another scale since
            self.place()
        cell = max(1, round(_CELL * ratio))
        region = event.region()
        art = self._sprites(cell, ratio)
        painter = QPainter(self._window)
        painter.setClipRegion(region)
        for petal in self._petals:
            if region.intersects(self._box(petal.shown, cell, ratio)):
                x, y, frame, opacity = petal.shown
                painter.setOpacity(opacity)
                painter.drawPixmap(QPointF(x / ratio, y / ratio), art[petal.ink, frame])
        painter.end()
