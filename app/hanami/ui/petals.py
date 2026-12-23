"""Cherry petals falling behind the cards of Hanami's window, in place of a photo there.

Each petal is a small picture of one, in fine pixel art (the user's choice, 2026-12-22: the first
ones were too coarse). There are long, short, small and side-on petals, and each turns in its own way:
end over end, round and round, rocking as it glides, or fluttering. A breeze carries them to the left
and gusts sweep over the window now and then. They turn from drawing to drawing and move whole
pixels of the screen, which keeps them crisp and cheap: each step repaints only where a petal was and
where it now is.

They never jump: a petal goes out of sight past an edge before it comes in at another, and one that
stopped goes on from where it hung. They move only while the window is the one in use (so never behind
a game, nor from the tray) and the PC is on mains power; otherwise they hang still and cost nothing.
"""

from __future__ import annotations

import math
import random
import time

from PySide6.QtCore import QEvent, QObject, QPoint, QPointF, QRect, Qt, QTimer
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QPixmap, QRegion, QTransform

from .. import win32
from . import theme

COUNT = 16
STEP_MS = 50                # between steps while they fall
WAIT_MS = 5000              # between looks at whether they may again: on battery, with animations off, or
                            # in a window Qt has as active while Windows has another in front
_CELL = 1.5                 # px: a pixel of the art, rounded to whole pixels of the screen
_BOX = 22                   # px: the square a petal is drawn in, at any lean
_ROOM = 44                  # px past each edge, where a petal is out of sight however it sways or lifts
_LEANS = 16                 # the ways up a petal is drawn
_TURNS = 12                 # the steps of a turn end over end
# Each shape: how long it is and how wide for a petal of that length, px.
_SHAPES = {'classic': (14, 1.0), 'long': (18, 0.68), 'short': (11, 1.25), 'small': (8.5, 1.0), 'side': (15, 1.0)}
# The petals, over and over: shape and way of turning.
_KINDS = (('classic', 'tumble'), ('long', 'flutter'), ('small', 'spin'), ('side', 'glide'),
          ('short', 'tumble'), ('classic', 'glide'), ('long', 'spin'), ('small', 'tumble'),
          ('side', 'spin'), ('short', 'glide'))
_GUST = 12.0                # s from one gust to the next
_BLOW = 85                  # px a second to the left at the height of a gust
_LIGHT = {'petal': '#e08aa4', 'deep': '#c2255c', 'back': '#c96b8b', 'edge': '#a24b6a'}
_DARK = {'petal': '#e08cab', 'deep': '#f37aa5', 'back': '#bd6e91', 'edge': '#8f4f70'}


def _mixed(a: QColor, b: QColor, share: float) -> QColor:
    return QColor(*(round(x + (y - x) * share) for x, y in zip(a.getRgb()[:3], b.getRgb()[:3])))


def _outline(shape: str) -> QPainterPath:
    """A cherry petal, one unit long about the middle, its notched tip up; side: seen from its side,
    cupped."""
    path = QPainterPath(QPointF(0, 0.5))
    if shape == 'side':
        path.cubicTo(-0.48, 0.30, -0.46, -0.30, 0.16, -0.5)
        path.cubicTo(0.02, -0.16, 0.02, 0.18, 0, 0.5)
        path.closeSubpath()
        return path
    if shape == 'long':         # slim, and widest past its middle
        path.cubicTo(-0.16, 0.34, -0.48, -0.02, -0.38, -0.24)
        path.cubicTo(-0.34, -0.36, -0.24, -0.48, -0.15, -0.5)
        path.lineTo(0, -0.30)
        path.lineTo(0.15, -0.5)
        path.cubicTo(0.24, -0.48, 0.34, -0.36, 0.38, -0.24)
        path.cubicTo(0.48, -0.02, 0.16, 0.34, 0, 0.5)
    else:
        path.cubicTo(-0.30, 0.36, -0.50, 0.02, -0.40, -0.28)
        path.cubicTo(-0.34, -0.42, -0.22, -0.52, -0.13, -0.5)
        path.lineTo(0, -0.26)
        path.lineTo(0.13, -0.5)
        path.cubicTo(0.22, -0.52, 0.34, -0.42, 0.40, -0.28)
        path.cubicTo(0.50, 0.02, 0.30, 0.36, 0, 0.5)
    path.closeSubpath()
    return path


def _cell(ratio: float) -> int:
    return max(1, round(_CELL * ratio))


def _cells(ratio: float) -> int:
    """How many pixels of the art the box is, each way: odd, so one runs down a petal's middle."""
    return math.ceil(_BOX * ratio / _cell(ratio)) // 2 * 2 + 1


def _drawn(shape: str, turn: int, lean: int, ink: str, inks: dict, ratio: float) -> QPixmap:
    """One drawing of a petal: pale at its tip, deeper at its stem, with a crease when it is open."""
    long, broad = _SHAPES[shape]
    open_ = math.cos(math.tau * turn / _TURNS)      # 1 its face to you, 0 its edge, -1 its back
    if shape == 'side':
        wide = math.copysign(0.7 + 0.3 * abs(open_), open_)
    elif abs(open_) < 0.3:                          # edge on, it shows how it is cupped
        shape, wide = 'side', 0.8
    else:
        wide = open_ * broad
    base, dark = QColor(inks[ink if open_ > -0.3 else 'back']), QColor(inks['edge'])
    if shape == 'side':
        base = _mixed(base, dark, 0.3)
    white = QColor('white')
    tones = (_mixed(base, white, 0.42), _mixed(base, white, 0.16), base, _mixed(base, dark, 0.55))
    cell, side = _cell(ratio), _cells(ratio)
    long *= ratio / cell
    place = QTransform().translate(side / 2, side / 2).rotate(360 * lean / _LEANS).scale(long * wide, long)
    back, _ = place.inverted()
    outline = _outline(shape)
    spots = {(x, y): back.map(QPointF(x + 0.5, y + 0.5)) for y in range(side) for x in range(side)}
    inside = {spot for spot, at in spots.items() if outline.contains(at)}
    # the notch closed over on a slant would be a hole in it, like an eye
    inside |= {(x + 1, y) for x, y in inside if (x + 2, y) in inside
               and (x + 1, y - 1) in inside and (x + 1, y + 1) in inside}
    art = QImage(side, side, QImage.Format_ARGB32_Premultiplied)
    art.fill(Qt.transparent)
    for x, y in inside:
        at = spots[x, y]
        tone = 0 if at.y() < -0.2 else 1 if at.y() < 0.02 else 2 if at.y() < 0.27 else 3
        if shape not in ('side', 'small') and abs(wide) > 0.5 and abs(at.x()) < 0.07 and at.y() > -0.1:
            tone = 3
        art.setPixelColor(x, y, tones[tone])
    picture = QPixmap.fromImage(art.scaled(side * cell, side * cell))
    picture.setDevicePixelRatio(ratio)
    return picture


def _gust(age: float, share: float) -> float:
    """How hard it blows (0 to 1) at a place so far across the window: gusts come in from the right."""
    return ((1 + math.cos(math.tau * (age / _GUST + 0.3 * share - 0.45))) / 2) ** 4


class _Petal:
    def __init__(self, index: int):
        self.ink = 'deep' if index % 3 == 0 else 'petal'
        self.shape, self.way = _KINDS[index % len(_KINDS)]
        size = _SHAPES[self.shape][0] / 18
        self.speed = 14 + 18 * size * random.uniform(0.8, 1.2)      # px a second, the big ones faster
        self.breeze = random.uniform(2, 7)          # px a second to the left when no gust blows
        self.caught = random.uniform(1.25, 0.75) * (1.3 - 0.5 * size)       # how much a gust takes it along
        self.sways = random.uniform(5, 11)          # px to either side
        self.sway = random.uniform(3.2, 6.4)        # s: to one side and back
        self.turning = {'tumble': random.uniform(2.6, 3.8), 'spin': random.uniform(4.5, 7),
                        'glide': random.uniform(3.4, 5), 'flutter': random.uniform(1.4, 2)}[self.way]   # s: a turn
        self.hand = random.choice((-1, 1))          # which way round
        self.lean = random.uniform(0, 360)
        self.phase = random.random()
        self.turned = random.random()               # turns so far
        self.across = random.random()               # where it is, as a share of the width and its room
        self.down = 0.0                             # px it has fallen
        self.shown = None                           # (x, y, drawing, opacity) as last placed, in screen pixels
        self.box = QRect()                          # its visible area in window coordinates

    def step(self, passed: float, age: float, span: float) -> None:
        gust = _gust(age, self.across)
        self.down += self.speed * passed
        # past the left edge it comes in at the right, out of sight at both
        self.across = (self.across - (self.breeze + _BLOW * self.caught * gust) * passed / span) % 1
        self.turned += passed / self.turning * (1 + 1.2 * gust)

    def pose(self, age: float) -> tuple[float, float, int, int]:
        """How far aside and up it is of its fall, and the turn and the lean it is drawn at."""
        gust = _gust(age, self.across)
        swing = math.tau * (age / self.sway + self.phase)
        turn, lean = self.turned, self.lean
        if self.way == 'tumble':
            lean += 28 * math.sin(math.tau * self.turned / 2)
        elif self.way == 'spin':
            turn, lean = 0.07 + 0.1 * math.sin(swing), lean + 360 * self.hand * self.turned
        elif self.way == 'glide':       # like a leaf: leans the way it swings
            turn, lean = 0.13 * math.sin(swing), lean + 48 * math.cos(swing)
        else:                           # on its side, shivering
            turn, lean = 0.22 + 0.13 * math.sin(math.tau * self.turned), 78 + 20 * math.sin(swing)
        lean -= 35 * gust
        aside = self.sways * math.sin(swing)
        up = 14 * gust + 2.5 * math.cos(2 * swing)
        return aside, up, round(turn * _TURNS) % _TURNS, round(lean / 360 * _LEANS) % _LEANS


class Petals(QObject):
    def __init__(self, window):
        super().__init__(window)
        self._window = window
        self._petals = [_Petal(i) for i in range(COUNT)]
        self._depth = 0                 # px: the way down, as last placed (0: not yet)
        self._ratio = 0.0               # the screen's scale they were placed at
        self._age = 0.0                 # s they have been falling, the still times left out
        self._last = 0.0
        self._art: dict = {}
        self._bounds: dict = {}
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
        self.step(passed)
        self.place(repaint=True)

    def step(self, passed: float) -> None:
        self._age += passed
        span = self._window.width() + 2 * _ROOM
        for petal in self._petals:
            petal.step(passed, self._age, span)

    # ---------------------------------------------------------------- where they are
    def _covered(self) -> list[QRect]:
        """On a solid background a card hides whatever passes behind its interior."""
        window = self._window
        if theme.glass_on() or not getattr(window, 'cards', None) or window.morph.isVisible():
            return []
        viewport = window.cards_area.viewport()
        clip = QRect(viewport.mapTo(window, QPoint()), viewport.size())
        # Stay inside the rounded corners and the translucent border.
        return [QRect(card.mapTo(window, QPoint()), card.size()).adjusted(5, 5, -5, -5) & clip
                for card in window.cards.values() if card.isVisible()]

    def place(self, repaint: bool = False) -> None:
        """Each petal's place and drawing in the window as it is now; repaint asks for those that
        changed to be drawn (a window resized is drawn whole anyway)."""
        ratio = self._window.devicePixelRatioF()
        window = self._window.rect()
        span, depth = window.width() + 2 * _ROOM, window.height() + 2 * _ROOM
        if depth != self._depth:
            for i, petal in enumerate(self._petals):
                if not self._depth:                     # at the start, all the way down already
                    petal.down = depth * (i * 7 % COUNT + random.random()) / COUNT
                elif petal.down > _ROOM:
                    # a window resized: spread over it as they were, those still over it left there
                    petal.down = _ROOM + (petal.down - _ROOM) * (depth - _ROOM) / (self._depth - _ROOM)
        if ratio != self._ratio:
            self._bounds.clear()
            self._art.clear()
        self._depth, self._ratio = depth, ratio
        side = _cells(ratio) * _cell(ratio)
        full = (0, 0, side, side)
        covered = self._covered() if repaint else ()
        height = window.height()
        for petal in self._petals:
            if petal.down >= depth:                 # out of sight under the window: in again over it
                petal.down %= depth
                petal.across = random.random()
            aside, up, turn, lean = petal.pose(self._age)
            x = petal.across * span - _ROOM + aside - _BOX / 2
            y = petal.down - _ROOM - up - _BOX / 2
            left = (height - y - _BOX) / (0.14 * depth)      # fading as it nears the foot
            opacity = math.ceil(min(1.0, max(0.0, left)) * 16) / 16
            # whole pixels of the screen, so the drawing stays as sharp as it was made
            shown = (round(x * ratio), round(y * ratio), (petal.shape, turn, lean, petal.ink), opacity)
            if repaint and shown == petal.shown:
                continue
            old, petal.shown = petal.box, shown
            px, py, drawing, _ = shown
            if opacity:
                # Until this drawing has been seen, allow its whole square. Thereafter
                # leave the transparent margins alone, rounding out at fractional scales.
                dx, dy, w, h = self._bounds.get(drawing, full)
                x0, y0 = math.floor((px + dx) / ratio), math.floor((py + dy) / ratio)
                x1, y1 = math.ceil((px + dx + w) / ratio), math.ceil((py + dy + h) / ratio)
                new = QRect(x0, y0, x1 - x0, y1 - y0) & window
            else:
                new = QRect()
            petal.box = new
            if repaint:
                for box in (new.united(old),) if new.intersects(old) else (new, old):
                    if not box.isEmpty() and (not covered or not any(card.contains(box) for card in covered)):
                        self._window.update(box)

    # ---------------------------------------------------------------- drawing
    def _picture(self, drawing: tuple, ratio: float, dark: bool) -> QPixmap:
        """The petal so turned, drawn the first time it is."""
        picture = self._art.get(drawing)
        if picture is None:
            shape, turn, lean, ink = drawing
            picture = self._art[drawing] = _drawn(shape, turn, lean, ink, _DARK if dark else _LIGHT, ratio)
            # The sprite is fully opaque ink on transparent pixels. Only the painter applies the fade.
            self._bounds[drawing] = QRegion(picture.mask()).boundingRect().getRect()
        return picture

    def paint(self, event) -> None:
        ratio = self._window.devicePixelRatioF()
        if ratio != self._ratio:        # not placed yet, or on a screen of another scale since
            self.place()
        region = event.region()
        painter = None
        for petal in self._petals:
            if not region.intersects(petal.box):
                continue
            if painter is None:
                dark = theme.is_dark()
                if (ratio, dark) != self._art_key:
                    self._art, self._art_key = {}, (ratio, dark)
                painter = QPainter(self._window)
                painter.setClipRegion(region)
            x, y, drawing, opacity = petal.shown
            painter.setOpacity(opacity)
            painter.drawPixmap(QPointF(x / ratio, y / ratio), self._picture(drawing, ratio, dark))
        if painter is not None:
            painter.end()
