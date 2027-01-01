"""The edge panel: rest the pointer on the little tab at the screen's edge (or click it), and a pane
of glass fades in there over a twig of cherry blossom, moving gently (suitebloom.py). It has three pages, turned with the scroll wheel
(or the dots along its bottom, showing which is in sight): the suite's apps, what is pinned to it
in Settings (programs, files, folders, websites), and how busy the PC is (stats.py) - sampled once a
second only while that page is in sight. Under them, on every page, a sliders button that drops
down the sound's volume and a brightness slider for each monitor that has one (brightness.py) -
the panel growing to hold them, and folding them away again as it goes - then the sound button
and the microphone's mute button.

The tab shows where the panel is, as Samsung's edge panel's does. It sits in the middle of the edge
until it is moved - the tab dragged up or down, or the handle along the panel's top (place: where
along the edge its middle is, as a share of the screen's height). The tab keeps out of the way of
games and anything else full screen (quiet), and of the panel itself while that is out.

The pointer need not be right against the edge: anywhere within NEAR of it, level with the tab,
will do. How far in, how far past the tab's ends and how long it must rest (DWELL) all follow the
sensitivity chosen in Settings (reach); while that is being chosen, a box shows where (_ZonePreview). Only an edge with no screen beyond it counts - passing through to another screen
never brings the panel out - and the pointer has to stay a moment (DWELL), with no button held,
and not over a game or anything else full screen (quiet, as Hanami says). While one of those is
in front, the panel doesn't watch the pointer at all: it only looks, now and then (QUIET_EVERY),
for it to go. It fades away once the pointer has left it for a moment (LEAVE), and after a
choice in it.
"""

from __future__ import annotations

import math
import time
from pathlib import Path

from PySide6.QtCore import (QEasingCurve, QPoint, QPointF, QPropertyAnimation, QRect, QRectF, QSize, Qt, QTimer,
                            QVariantAnimation, Signal)
from PySide6.QtGui import (QColor, QCursor, QFont, QGuiApplication, QPainter, QPainterPath, QPen, QPixmap,
                           QRegion)
from PySide6.QtWidgets import QGridLayout, QHBoxLayout, QToolTip, QVBoxLayout, QWidget

from .. import win32
from . import icons, theme
from .dropstyle import send_icon
from .pins import MOST as PINS_MOST
from .suitebloom import Blossom
from .suitesettings import draw_mark
from .sound import MicButton, SoundToggle

BLOSSOM = str(Path(__file__).with_name('panel.bloom'))     # a slim twig of the home window's Somei Yoshino (build/blossoms)
WIDTH = 140
STRENGTH = (0.6, 0.5)       # the flower's, in a dark panel and a light one: small marks run all over it
ICON = 48
INNER = WIDTH - 2 * 12  # within its margins
PIN_ICON = 40
PIN_TILE = (INNER - 4) // 2
PAGES = ('apps', 'pinned', 'stats')    # the Hanami suite, shortcuts, stats: those chosen are shown, in this order
BUTTONS = ('levels', 'output', 'mic')   # the volume and brightness drop-down, the sound switch, the mic: those chosen are shown
STATS_EVERY = 1000      # ms between samples, while the stats page is in sight
STATS_QUICK = 250, 2.0  # ms between samples, for the first s of it: so the processor's temperature
                        # shows as soon as Hanami Sensors has it, when it has just been started
SET_HELD = 2.0          # s after a brightness slider is moved during which a reading doesn't move it back
                        # (the reading may be from before)
FOLD_MS = theme.STEADY           # the volume and brightness sliders dropping down, or folding away
FOLD_WAIT = 60                   # ms between looks for a slide's end, to lay the sliders out after it
LEVELS = 'sliders'           # the suite's icon of two sliders, for the volume and brightness
WHEEL_STEP = 2          # % a slider moves for each notch of the scroll wheel over it
MORPH_IN, MORPH_OUT = 420, 220   # ms: growing out of its edge, shrinking back into it
MORPH_LEAD = 1.35       # its width grows this much faster than its height
MORPH_SLIVER = 8.0      # px: how wide it starts, at its edge


def SPRING(t: float) -> float:  # noqa: N802 - an easing, used as a constant
    """A spring settling, with a little overshoot (as Apple's Dynamic Island): 0 at 0, 1 at 1."""
    if t <= 0:
        return 0.0
    if t >= 1:
        return 1.0
    return 1 - math.exp(-6.5 * t) * math.cos(9.0 * t) * (1 - t) ** 0.25


MARGIN = 10           # between the panel and the screen's edge
NEAR = 24               # px in from the screen's edge that count as at it (at the default sensitivity)
DWELL = 0.15            # s the pointer rests at the edge before the panel comes out (likewise)
SENSITIVITY = 50        # % as it comes: NEAR, DWELL and no more of the edge than the tab's length
SENSITIVITY_LIMITS = 0, 100
PREVIEW_FOR = 1500      # ms the box showing where it opens from stays after the sensitivity last moved
LEAVE = 0.45            # s after the pointer leaves it before it slides away
WATCH_MS = 30
# Far from the edge, the pointer needs time to get there, so it is looked at less often - the laptop
# sleeps between looks (on battery, an idle Hanami woke ~120 times a second, 2026-12-20). Within
# PACE_NEAR px of the edge, or with the panel out, every WATCH_MS as ever.
PACE_NEAR = 480         # px from the edge within which the pointer is watched every WATCH_MS
PACE_MOVING = 60        # ms between looks while it moves, further away
PACE_STILL = 120        # ms between looks while it has kept still for STILL_AFTER, further away
STILL_AFTER = 1.0       # s
TAB_LOOK = 76, 5, 30    # the tab as it comes: its length and thickness (px), how opaque at rest (%)
TAB_LIMITS = (40, 240), (3, 12), (10, 100)
TAB_EVERY = 0.4         # s between looks at whether the tab should show, and where
QUIET_EVERY = 1000      # ms between looks at whether a game, or anything full screen, has left the front
EDGES = {'right': 'Right', 'left': 'Left'}


def _between(value: float, low: float, middle: float, high: float) -> float:
    """low at 0%, middle at the default sensitivity, high at 100%: in a straight line either side."""
    if value <= SENSITIVITY:
        return low + (middle - low) * value / SENSITIVITY
    return middle + (high - middle) * (value - SENSITIVITY) / (100 - SENSITIVITY)


def reach(sensitivity: int) -> tuple[int, int, float]:
    """What a sensitivity (0 to 100%) makes of the edge: how far in from it the pointer counts as at
    it (px), how far past each end of the tab (px), and how long it must rest there (s). At the
    default, NEAR, none and DWELL: as it always was. Lower asks for the pointer right against the
    edge and resting longer; higher opens it from further in, along more of the edge, at once."""
    value = max(SENSITIVITY_LIMITS[0], min(SENSITIVITY_LIMITS[1], int(sensitivity)))
    return (round(_between(value, 4, NEAR, 80)), round(_between(value, 0, 0, 120)),
            round(_between(value, 0.4, DWELL, 0.0), 3))


def pointer() -> QPoint:
    """Where the pointer is (a function of its own, for tests to stand in)."""
    return QCursor.pos()


def native(screen) -> QRect:
    """A screen's area in Windows' own pixels. Qt keeps each screen's corner there and scales only
    its size, so in Qt's coordinates a scaled screen leaves a gap beside the one it touches (the user's
    125% second monitor, left of the main one, ended 384 px short of it)."""
    g, dpr = screen.geometry(), screen.devicePixelRatio()
    return QRect(g.x(), g.y(), round(g.width() * dpr), round(g.height() * dpr))


def outer(area: QRect, others: list[QRect], edge: str) -> bool:
    """Whether nothing lies beyond that edge of a screen (area, in Windows' pixels): no other screen
    (others) touches it anywhere along it."""
    x = area.right() + 1 if edge == 'right' else area.left() - 1
    strip = QRect(x, area.top(), 1, area.height())
    return not any(other.intersects(strip) for other in others)


def _home(edge: str):
    """The screen the tab sits on (a QScreen): one whose edge on that side has no screen beyond -
    the main screen if it is one. Kept, as the pointer is looked at every 30 ms and working it out
    each time was a tenth of the edge's watching (2026-12-20): worked out again once a screen is
    added, taken away or changed, and in any case after HOME_KEPT."""
    if edge not in EDGES:
        return None
    now = time.monotonic()
    kept = _homes.get(edge)
    if kept is not None and now - kept[0] < HOME_KEPT:
        return kept[1]
    _watch_screens()
    screen = _find_home(edge)
    _homes[edge] = (now, screen)
    return screen


HOME_KEPT = 2.0         # s: the tab's screen is worked out again at least this often
_homes: dict = {}       # edge: (when, its screen)
_screens_watched: list = []     # the app, then each screen whose changes are listened to


def _forget_homes(*_) -> None:
    _homes.clear()


def _screen_gone(*_) -> None:
    _homes.clear()
    del _screens_watched[1:]        # a screen gone: the rest are listened to afresh (twice is harmless)


def _watch_screens() -> None:
    """The tab's screen forgotten as soon as the screens change (a monitor plugged, its scale)."""
    app = QGuiApplication.instance()
    if app is None:
        return
    if not _screens_watched or _screens_watched[0] is not app:
        _screens_watched[:] = [app]
        app.screenAdded.connect(_forget_homes)
        app.screenRemoved.connect(_screen_gone)
        app.primaryScreenChanged.connect(_forget_homes)
    for screen in QGuiApplication.screens():
        if not any(screen is s for s in _screens_watched[1:]):
            _screens_watched.append(screen)
            screen.geometryChanged.connect(_forget_homes)
            screen.logicalDotsPerInchChanged.connect(_forget_homes)


def _find_home(edge: str):
    screens = QGuiApplication.screens()
    areas = {screen: native(screen) for screen in screens}
    found = [s for s in screens if outer(areas[s], [a for o, a in areas.items() if o is not s], edge)]
    if not found:
        return None
    primary = QGuiApplication.primaryScreen()
    return primary if primary in found else found[0]


def home_screen(edge: str) -> QRect | None:
    """Where the tab sits: _home's screen's area."""
    screen = _home(edge)
    return screen.geometry() if screen is not None else None


def at_edge(point: QPoint, edge: str, near: int = NEAR) -> QRect | None:
    """The tab's screen, if the pointer is on it within near of its edge - or None. Only that
    screen's edge counts: crossing from one monitor to another never brings the panel out (on H's
    125% second monitor the edge it shares with the main one did, in Qt's gap between them, and the
    panel came out there half laid out for the other monitor's scale)."""
    screen = _home(edge)
    if screen is None or QGuiApplication.screenAt(point) is not screen:
        return None
    g = screen.geometry()
    on = point.x() > g.right() - near if edge == 'right' else point.x() < g.left() + near
    return g if on else None


class _ZonePreview(QWidget):
    """A box over where resting the pointer brings the panel out, while the sensitivity (or the
    tab's length) is being chosen: the suite's pink, see-through, and never in the way of a click."""

    def __init__(self):
        super().__init__(None, Qt.FramelessWindowHint | Qt.Tool | Qt.WindowStaysOnTopHint | Qt.WindowDoesNotAcceptFocus
                         | Qt.NoDropShadowWindowHint | Qt.WindowTransparentForInput)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.edge = 'right'
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(PREVIEW_FOR)
        self._timer.timeout.connect(self.hide)

    def show_at(self, area: QRect, edge: str) -> None:
        """Over area for PREVIEW_FOR from now (again, if it is already showing)."""
        self.edge = edge
        if self.geometry() != area:
            self.setGeometry(area)
        self.update()
        if not self.isVisible():
            self.show()
        self.raise_()
        self._timer.start()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        pink = QColor(theme.ACCENT)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        # rounded only on the side away from the edge, square against it
        bleed = 8.0
        r = r.adjusted(0, 0, bleed, 0) if self.edge == 'right' else r.adjusted(-bleed, 0, 0, 0)
        path = QPainterPath()
        path.addRoundedRect(r, 6, 6)
        fill = QColor(pink)
        fill.setAlpha(70)
        painter.fillPath(path, fill)
        line = QColor(theme.ROSE if not theme.is_dark() else theme.ACCENT)
        line.setAlpha(230)
        painter.setPen(QPen(line, 2, Qt.DashLine))
        painter.setClipRect(self.rect())
        painter.drawPath(path)
        painter.end()


class _EdgeTab(QWidget):
    """The little tab at the screen's edge: where the panel is. Clicked, it brings the panel out;
    dragged, it moves up or down the edge."""
    clicked = Signal()
    dragged = Signal(int)           # where its middle would be, as the pointer moves
    dropped = Signal()

    def __init__(self):
        super().__init__(None, Qt.FramelessWindowHint | Qt.Tool | Qt.WindowStaysOnTopHint | Qt.WindowDoesNotAcceptFocus
                         | Qt.NoDropShadowWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip('Click to open the edge panel. Drag to move it or drop files to send them.')
        self.edge = 'right'
        self._press: float | None = None
        self._moving = False
        self._hover = False
        self.set_look(*TAB_LOOK)

    def set_look(self, length: int, thickness: int, opacity: int) -> None:
        """Its length and its bar's thickness (px), and how opaque it is at rest (%) - full, and
        a little thicker, while the pointer is on it. Its window leaves the bar room to thicken,
        and a little gap at the screen's edge."""
        self.thickness, self.opacity = thickness, opacity
        self.setFixedSize(thickness + 5, length)
        self.update()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._press, self._moving = event.globalPosition().y(), False

    def hideEvent(self, event):
        # A fullscreen transition can consume the matching mouse release.
        self._press, self._moving, self._hover = None, False, False
        self.setCursor(Qt.PointingHandCursor)
        super().hideEvent(event)

    def mouseMoveEvent(self, event):
        if self._press is None:
            return
        y = event.globalPosition().y()
        if not self._moving and abs(y - self._press) > 4:
            self._moving = True
            self.setCursor(Qt.SizeVerCursor)
        if self._moving:
            self.dragged.emit(round(y))

    def mouseReleaseEvent(self, event):
        if self._press is None or event.button() != Qt.LeftButton:
            return
        moved, self._press, self._moving = self._moving, None, False
        self.setCursor(Qt.PointingHandCursor)
        if moved:
            self.dropped.emit()
        else:
            self.clicked.emit()

    def enterEvent(self, event):
        self._hover = True
        self.update()

    def leaveEvent(self, event):
        self._hover = False
        self.update()

    def paintEvent(self, event):
        c = theme.colors()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        # Windows hit-tests translucent windows by pixel. Keep the two-pixel
        # visual margin targetable when a file is held against the screen edge.
        painter.fillRect(self.rect(), QColor(0, 0, 0, 1))
        lit = self._hover or self._moving or self.property('fileDrag')
        width = self.thickness + 2 if lit else self.thickness
        x = self.width() - width - 2 if self.edge == 'right' else 2
        bar = QRectF(x, 1, width, self.height() - 2)
        share = 1.0 if lit else self.opacity / 100
        fill = QColor(theme.ACCENT)
        fill.setAlphaF(share)
        edge = QColor(c.edge)
        edge.setAlphaF(edge.alphaF() * share)
        painter.setPen(QPen(edge, 1))
        painter.setBrush(fill)
        painter.drawRoundedRect(bar, width / 2, width / 2)
        painter.end()


class _Handle(QWidget):
    """The grip along the panel's top: dragged, the panel follows up or down the edge."""
    dragged = Signal(int)           # where the panel's top would be, as the pointer moves
    dropped = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(WIDTH - 24, 14)
        self.setCursor(Qt.SizeVerCursor)
        self.setToolTip('Drag to move')
        self.setAccessibleName('Move the panel')
        self._grab: float | None = None
        self._hover = False

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._grab = event.globalPosition().y() - self.window().y()

    def hideEvent(self, event):
        self._grab, self._hover = None, False
        super().hideEvent(event)

    def mouseMoveEvent(self, event):
        if self._grab is not None:
            self.dragged.emit(round(event.globalPosition().y() - self._grab))

    def mouseReleaseEvent(self, event):
        if self._grab is not None and event.button() == Qt.LeftButton:
            self._grab = None
            self.dropped.emit()

    def enterEvent(self, event):
        self._hover = True
        self.update()

    def leaveEvent(self, event):
        self._hover = False
        self.update()

    def paintEvent(self, event):
        c = theme.colors_at(self)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        held = self._hover or self._grab is not None
        color = QColor(c.text if held else c.dim)
        color.setAlpha(230 if held else 170)
        painter.setBrush(color)
        grip = QRectF(0, 0, 30, 4)
        grip.moveCenter(QPointF(self.width() / 2, self.height() / 2))
        painter.drawRoundedRect(grip, 2, 2)
        painter.end()


class _AppButton(QWidget):
    """One app (or something pinned): its icon, lifting as the pointer comes over it, a dot under it
    while it runs."""
    clicked = Signal(str)

    def __init__(self, name: str, icon: QPixmap, running: bool, parent=None, size: int = ICON, width: int = INNER):
        super().__init__(parent)
        self.name, self.icon, self.running, self.size_ = name, icon, running, size
        self.setFixedSize(width, size + 14)
        self.setCursor(Qt.PointingHandCursor)
        self.setAccessibleName(name)
        self._lift = 0.0
        self._moving: QVariantAnimation | None = None

    def _to(self, value: float) -> None:
        if not theme.motion_on():
            self._lift = value
            self.update()
            return
        theme.stop_animation(self._moving)
        lift = QVariantAnimation(self)
        lift.setDuration(theme.QUICK if value else theme.STEADY)
        lift.setStartValue(self._lift)
        lift.setEndValue(value)
        lift.setEasingCurve(QEasingCurve.OutCubic)
        lift.valueChanged.connect(lambda v: (setattr(self, '_lift', float(v)), self.update()))
        self._moving = lift
        theme.animate(lift)

    def enterEvent(self, event):
        self._to(1.0)

    def leaveEvent(self, event):
        self._to(0.0)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self.rect().contains(event.position().toPoint()):
            self.clicked.emit(self.name)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setRenderHint(QPainter.SmoothPixmapTransform)
        size = self.size_ * (1 + 0.1 * self._lift)
        box = QRectF((self.width() - size) / 2, 4 - 3 * self._lift + (self.size_ - size) / 2, size, size)
        theme.paint_shadow(painter, box, size * 42 / 192, 6, QColor(60, 20, 40, int(50 + 40 * self._lift)))
        painter.drawPixmap(box, self.icon, QRectF(self.icon.rect()))
        if self.running:
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(theme.ink()))
            painter.drawEllipse(QPointF(self.width() / 2, self.height() - 4), 2.5, 2.5)
        painter.end()


class _AddButton(QWidget):
    """After what is pinned: a plus, opening Settings to pin something more."""
    clicked = Signal()

    def __init__(self):
        super().__init__()
        self.setFixedSize(PIN_TILE, PIN_ICON + 14)
        self.setCursor(Qt.PointingHandCursor)
        self.setAccessibleName('Add shortcut')
        self._hover = False

    def enterEvent(self, event):
        self._hover = True
        self.update()

    def leaveEvent(self, event):
        self._hover = False
        self.update()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self.rect().contains(event.position().toPoint()):
            self.clicked.emit()

    def paintEvent(self, event):
        c = theme.colors_at(self)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        box = QRectF((self.width() - PIN_ICON) / 2 + 0.5, 4.5, PIN_ICON - 1, PIN_ICON - 1)
        color = QColor(c.text if self._hover else c.dim)
        color.setAlphaF(0.9 if self._hover else 0.6)
        painter.setPen(QPen(color, 1.2, Qt.DashLine))
        painter.setBrush(QColor(255, 255, 255, 30) if self._hover else Qt.NoBrush)
        painter.drawRoundedRect(box, PIN_ICON * 42 / 192, PIN_ICON * 42 / 192)
        painter.setPen(QPen(color, 1.8, Qt.SolidLine, Qt.RoundCap))
        middle, arm = box.center(), PIN_ICON * 0.18
        painter.drawLine(QPointF(middle.x() - arm, middle.y()), QPointF(middle.x() + arm, middle.y()))
        painter.drawLine(QPointF(middle.x(), middle.y() - arm), QPointF(middle.x(), middle.y() + arm))
        painter.end()


class _Stat(QWidget):
    """One of the PC's stats: its name and value on a line, and under them (bar) a bar showing how
    busy or how full - gliding to each new value."""

    def __init__(self, name: str, bar: bool = True):
        super().__init__()
        self.name, self.bar = name, bar
        self.value, self.share = '–', 0.0
        self.setProperty('bloom_words', True)          # the blossom dims under it (suitebloom.py)
        self._figures = theme.Rolling(self, '–')       # its value rolls to each new one, an odometer's digits
        self._glide: QVariantAnimation | None = None
        self.setFixedSize(INNER, 30 if bar else 20)
        self.setAccessibleName(name)

    def set_value(self, value: str, share: float | None = None) -> None:
        self.value = value
        self._figures.set(value)
        self.setAccessibleDescription(value)
        if share is None or not self.bar:
            self.update()
            return
        share = max(0.0, min(1.0, share))
        theme.stop_animation(self._glide)
        if not theme.motion_on() or not self.isVisible():
            self.share = share
            self.update()
            return
        glide = self._glide = QVariantAnimation(self)
        glide.setDuration(theme.GENTLE)
        glide.setEasingCurve(QEasingCurve.OutCubic)
        glide.setStartValue(self.share)
        glide.setEndValue(share)
        glide.valueChanged.connect(lambda v: (setattr(self, 'share', float(v)), self.update()))
        theme.animate(glide)

    def paintEvent(self, event):
        c = theme.colors_at(self)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        line = QRectF(0, 0, self.width(), 18)
        painter.setFont(theme.font(9))
        painter.setPen(c.dim)
        theme.draw_line(painter, line, Qt.AlignLeft | Qt.AlignVCenter, self.name)
        painter.setFont(theme.font(9.5, QFont.DemiBold))
        painter.setPen(c.text)
        self._figures.paint(painter, line)
        if self.bar:
            track = QRectF(0, 22, self.width(), 5)
            painter.setPen(Qt.NoPen)
            painter.setBrush(c.border)
            painter.drawRoundedRect(track, 2.5, 2.5)
            if self.share > 0:
                painter.setBrush(QColor(theme.ACCENT))
                painter.drawRoundedRect(QRectF(track.x(), track.y(), max(5.0, track.width() * self.share), 5), 2.5, 2.5)
        painter.end()


class _Level(QWidget):
    """A monitor's brightness, or the sound's volume: its name and how much on a line, as the stats
    are, and under them a slider - dragged, clicked along or scrolled over, it sets it as it goes."""
    changed = Signal(str, int)          # the monitor's key ('volume' for the sound), its level (%)

    def __init__(self, key: str, name: str, value: int, what: str = 'brightness'):
        super().__init__()
        self.key, self.name, self.value = key, name, value
        self.held = False
        self.set_at = 0.0               # when it was last moved here
        self.setProperty('bloom_words', True)
        self._hover = False
        self.setFixedSize(INNER, 32)
        self.setCursor(Qt.PointingHandCursor)
        self.setAccessibleName(f'{name} {what}'.strip())
        self.setAccessibleDescription(f'{value}%')

    def show_value(self, value: int) -> None:
        """The level as read - unless it is being moved here, or just was."""
        if self.held or time.monotonic() - self.set_at < SET_HELD:
            return
        self.value = value
        self.setAccessibleDescription(f'{value}%')
        self.update()

    def _track(self) -> QRectF:
        return QRectF(6, 23, self.width() - 12, 5)          # room for the knob at both ends

    def _move(self, x: float) -> None:
        track = self._track()
        self._set(round(max(0.0, min(1.0, (x - track.left()) / track.width())) * 100))

    def _set(self, value: int) -> None:
        value = max(0, min(100, value))
        self.set_at = time.monotonic()
        if value != self.value:
            self.value = value
            self.setAccessibleDescription(f'{value}%')
            self.update()
            self.changed.emit(self.key, value)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.held = True
            self._move(event.position().x())

    def hideEvent(self, event):
        self.held = self._hover = False
        super().hideEvent(event)

    def mouseMoveEvent(self, event):
        if self.held:
            self._move(event.position().x())

    def mouseReleaseEvent(self, event):
        if self.held and event.button() == Qt.LeftButton:
            self._move(event.position().x())
            self.held = False
            self.update()

    def wheelEvent(self, event):
        notches = event.angleDelta().y() / 120
        if notches:
            self._set(self.value + (round(notches * WHEEL_STEP) or (WHEEL_STEP if notches > 0 else -WHEEL_STEP)))
        event.accept()                  # not the panel's: it would turn the page

    def enterEvent(self, event):
        self._hover = True
        self.update()

    def leaveEvent(self, event):
        self._hover = False
        self.update()

    def paintEvent(self, event):
        c = theme.colors_at(self)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        line = QRectF(0, 0, self.width(), 18)
        value = f'{self.value}%'
        painter.setFont(theme.font(9.5, QFont.DemiBold))
        room = self.width() - painter.fontMetrics().horizontalAdvance(value) - 6     # clear of the value: 100% is wider than 87%
        painter.setFont(theme.font(9))
        painter.setPen(c.dim)
        name = self.name
        if painter.fontMetrics().horizontalAdvance(name) > room and ' ' in name.strip():
            name = name.strip().split(' ', 1)[1]           # "DELL G2524H": the model says which
        theme.draw_line(painter, QRectF(0, 0, room, line.height()), Qt.AlignLeft | Qt.AlignVCenter | Qt.TextSingleLine,
                         painter.fontMetrics().elidedText(name, Qt.ElideRight, room))
        painter.setFont(theme.font(9.5, QFont.DemiBold))
        painter.setPen(c.text)
        theme.draw_line(painter, line, Qt.AlignRight | Qt.AlignVCenter, value)
        track = self._track()
        painter.setPen(Qt.NoPen)
        painter.setBrush(c.border)
        painter.drawRoundedRect(track, 2.5, 2.5)
        at = track.left() + track.width() * self.value / 100
        painter.setBrush(QColor(theme.ACCENT))
        painter.drawRoundedRect(QRectF(track.left(), track.top(), max(5.0, at - track.left()), 5), 2.5, 2.5)
        knob = 6.5 if self.held or self._hover else 5.5
        painter.setPen(QPen(c.edge, 1))
        painter.drawEllipse(QPointF(at, track.center().y()), knob, knob)
        painter.end()


class _Fold(QWidget):
    """The sliders button: an icon of two sliders, nothing more (the user's wish: no text). Clicked,
    the volume and brightness sliders drop down under it, or fold away; it lights up pink as they
    come (opened: 0 folded, 1 down)."""
    clicked = Signal()

    def __init__(self):
        super().__init__()
        self.setFixedSize(INNER, 28)
        self.setCursor(Qt.PointingHandCursor)
        self.setAccessibleName('Volume and brightness')
        self.setAccessibleDescription('folded')
        self.opened = 0.0
        self._hover = False

    def set_opened(self, opened: float) -> None:
        self.opened = opened
        self.setAccessibleDescription('open' if opened > 0.5 else 'folded')
        self.update()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self.rect().contains(event.position().toPoint()):
            self.clicked.emit()

    def enterEvent(self, event):
        self._hover = True
        self.update()

    def leaveEvent(self, event):
        self._hover = False
        self.update()

    def paintEvent(self, event):
        c = theme.colors_at(self)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        bend = 9
        shape = QPainterPath()
        shape.addRoundedRect(r, bend, bend)
        painter.fillPath(shape, c.chip)
        if self._hover:
            painter.fillPath(shape, QColor(255, 255, 255, 40 if theme.is_dark() else 120))
        if self.opened > 0:
            lit = QColor(theme.ACCENT)
            lit.setAlphaF(self.opened)
            painter.fillPath(shape, lit)
        painter.setPen(QPen(c.edge if self.opened > 0.5 else c.border, 1))
        painter.drawPath(shape)
        glyph = QColor(theme.ON_ACCENT) if self.opened > 0.5 else c.text
        draw_mark(painter, QRectF(self.rect()), LEVELS, glyph, 16)
        painter.end()


class _Pages(QWidget):
    """The panel's pages, side by side: one in sight, the next sliding in from beside it - only
    those turned on (shown: their indexes, in order). As big as the biggest of them, so the panel
    keeps its size from page to page."""
    changed = Signal(int)               # the page now in sight, by its place among those shown
    settled = Signal()                  # it has slid in

    def __init__(self):
        super().__init__()
        self.pages: list[QWidget] = []
        self.shown: list[int] = []
        self.current = 0                # the page in sight, by its index among them all
        self._slide: QVariantAnimation | None = None

    def add(self, page: QWidget) -> None:
        page.setParent(self)
        page.setVisible(not self.pages)
        self.shown.append(len(self.pages))
        self.pages.append(page)

    def show_only(self, shown: list[int]) -> None:
        """Have only these pages (indexes, in order) - the one in sight stays, if it is one of them."""
        self.shown = [index for index in shown if 0 <= index < len(self.pages)] or [0]
        if self.current not in self.shown:
            self.current = self.shown[0]
        self.refit()

    @property
    def position(self) -> int:
        """The page in sight, by its place among those shown."""
        return self.shown.index(self.current) if self.current in self.shown else 0

    def sizeHint(self) -> QSize:
        hints = [self.pages[index].sizeHint() for index in self.shown] or [QSize(0, 0)]
        return QSize(max(h.width() for h in hints), max(h.height() for h in hints))

    def minimumSizeHint(self) -> QSize:
        return self.sizeHint()

    def refit(self) -> None:
        """A page's contents changed: the pages take the size of the biggest again. (Each page's
        layout reckons its size now - left to itself, it would only once Qt next gets round to it.)"""
        for page in self.pages:
            if page.layout() is not None:
                page.layout().invalidate()
                page.layout().activate()
        self.updateGeometry()
        self._place()

    def resizeEvent(self, event):
        self._place()

    def _place(self) -> None:
        slide, self._slide = self._slide, None
        theme.stop_animation(slide)
        for index, page in enumerate(self.pages):
            page.setGeometry(0, 0, self.width(), self.height())
            page.setVisible(index == self.current)

    def go(self, position: int, way: int = 0) -> None:
        """Turn to the page at that place among those shown - sliding, from the side it lies on
        (or way: 1 from the right, -1 from the left, as when the wheel wraps round)."""
        position = max(0, min(len(self.shown) - 1, position))
        index = self.shown[position]
        if index == self.current:
            return
        old, new = self.pages[self.current], self.pages[index]
        way = way or (1 if index > self.current else -1)
        self.current = index
        self.changed.emit(position)
        if not theme.motion_on() or not self.isVisible():
            self._place()
            return
        theme.stop_animation(self._slide)
        for page in self.pages:
            if page not in (old, new):
                page.hide()
        width = self.width()
        new.setGeometry(way * width, 0, width, self.height())
        new.show()
        slide = self._slide = QVariantAnimation(self)
        slide.setDuration(theme.GENTLE)
        slide.setEasingCurve(QEasingCurve.OutCubic)
        slide.setStartValue(0.0)
        slide.setEndValue(1.0)
        slide.valueChanged.connect(lambda t: (old.move(round(-way * width * t), 0),
                                              new.move(round(way * width * (1 - t)), 0)))
        slide.finished.connect(self._place)
        slide.finished.connect(self.settled)
        theme.animate(slide)


class _Dots(QWidget):
    """Which page is in sight: a dot for each, the one in sight a pink capsule. Clicked, a dot turns
    to its page."""
    chosen = Signal(int)
    GAP = 12

    def __init__(self, count: int):
        super().__init__()
        self.count, self.current = count, 0
        self.setFixedSize(INNER, 10)
        self.setCursor(Qt.PointingHandCursor)

    def set_current(self, index: int) -> None:
        self.current = index
        self.update()

    def set_count(self, count: int) -> None:
        self.count = count
        self.current = min(self.current, count - 1)
        self.setVisible(count > 1)
        self.update()

    def _x(self, index: int) -> float:
        return self.width() / 2 + (index - (self.count - 1) / 2) * self.GAP

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            x = event.position().x()
            self.chosen.emit(min(range(self.count), key=lambda i: abs(self._x(i) - x)))

    def paintEvent(self, event):
        c = theme.colors_at(self)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        middle = self.height() / 2
        for index in range(self.count):
            if index == self.current:
                painter.setPen(QPen(c.edge, 1))
                painter.setBrush(QColor(theme.ACCENT))
                painter.drawRoundedRect(QRectF(self._x(index) - 6, middle - 3, 12, 6), 3, 3)
            else:
                dot = QColor(c.dim)
                dot.setAlphaF(0.55)
                painter.setPen(Qt.NoPen)
                painter.setBrush(dot)
                painter.drawEllipse(QPointF(self._x(index), middle), 2.5, 2.5)
        painter.end()


class EdgePanel(QWidget):
    open_app = Signal(str)
    open_hanami = Signal()
    open_drop = Signal()
    open_pin = Signal(int)              # what is pinned, by its place on the page
    add_pins = Signal()                 # the plus after them: to Settings, to pin something
    mic_clicked = Signal()
    brightness_set = Signal(str, int)   # a monitor's key, its brightness (%) - as its slider moves
    volume_set = Signal(int)            # the sound's volume (%) - as its slider moves
    moved = Signal(float)              # dropped by its handle: where along the edge it is now (place)
    output_clicked = Signal(str)        # 'speakers' or 'headphones'
    showing = Signal()                  # about to come out: the apps and the sound, as they are now
    suppressed = Signal()               # dismiss transient surfaces even if the tab is already hidden

    def __init__(self, quiet=lambda: False):
        super().__init__(None, Qt.FramelessWindowHint | Qt.Tool | Qt.WindowStaysOnTopHint | Qt.WindowDoesNotAcceptFocus
                         | Qt.NoDropShadowWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        theme.frost(self, fade=False, own_words=True)   # it slides out instead; its words and marks follow
        # what is behind them (theme.colors_at), not one colour for every background
        self.setFixedWidth(WIDTH)
        self.quiet = quiet
        self.edge: str | None = None
        self.place = 0.5
        self._dragging = False
        self.blossom = Blossom(self, BLOSSOM, corner=(1, None), strength=STRENGTH, bed=False, focused=False)
        self._resting_since: float | None = None
        self._left_at: float | None = None
        self._sliding: QVariantAnimation | None = None
        self._morph: float | None = None            # growing out of its edge: how far (_run_morph)
        self._leaving = False
        self.stats_source = None        # what samples the PC's stats (stats.Sampler.take), once a second
        self._wheel, self._wheel_at = 0, 0.0

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 4, 12, 8)
        layout.setSpacing(8)
        self.handle = _Handle()
        self.handle.dragged.connect(self._drag_to)
        self.handle.dropped.connect(self._dropped)
        layout.addWidget(self.handle, 0, Qt.AlignHCenter)
        layout.addSpacing(-4)
        self.pages = _Pages()
        apps_page = QWidget()
        apps = QVBoxLayout(apps_page)
        apps.setContentsMargins(0, 0, 0, 0)
        apps.setSpacing(4)
        tools = QHBoxLayout()
        tools.setSpacing(4)
        self.hanami = _AppButton('Hanami', icons.render_app_icon(PIN_ICON), False, size=PIN_ICON, width=PIN_TILE)
        self.hanami.clicked.connect(lambda _: self._chose(self.open_hanami.emit))
        self.hanami.setToolTip('Open Hanami')
        self.drop = _AppButton('Hanami Drop', send_icon(PIN_ICON), False, size=PIN_ICON, width=PIN_TILE)
        self.drop.setToolTip('Open Hanami Drop')
        self.drop.clicked.connect(lambda _: self._chose(self.open_drop.emit))
        tools.addWidget(self.hanami)
        tools.addWidget(self.drop)
        apps.addLayout(tools)
        self._apps = QVBoxLayout()
        self._apps.setSpacing(4)
        apps.addLayout(self._apps)
        apps.addStretch(1)
        self.pages.add(apps_page)
        pins_page = QWidget()
        self._pins = QGridLayout(pins_page)
        self._pins.setContentsMargins(0, 0, 0, 0)
        self._pins.setHorizontalSpacing(4)
        self._pins.setVerticalSpacing(4)
        self._pins.setAlignment(Qt.AlignTop)
        self.pages.add(pins_page)
        stats_page = QWidget()
        stats = QVBoxLayout(stats_page)
        stats.setContentsMargins(0, 4, 0, 0)
        stats.setSpacing(12)
        self.stat_rows = {key: _Stat(name, bar) for key, name, bar in (
            ('cpu', 'CPU', True), ('cpu_temp', 'CPU temp', False), ('ram', 'RAM', True), ('gpu', 'GPU', True),
            ('vram', 'VRAM', True), ('gpu_temp', 'GPU temp', False))}
        for row in self.stat_rows.values():
            stats.addWidget(row)
        stats.addStretch(1)
        self.pages.add(stats_page)
        self.pages.changed.connect(self._page_turned)
        self.pages.settled.connect(self.blossom.turned)     # its words are where they stay
        layout.addWidget(self.pages)
        self.fold = _Fold()                         # the sliders drop down under it
        self.fold.clicked.connect(lambda: self._fold_to(not self.screens_open))
        self.fold.hide()
        layout.addWidget(self.fold)
        self.screens = QWidget()                    # as much of the sliders as has dropped down
        self.screens.hide()
        self._sliders = QWidget(self.screens)       # the volume, then a brightness slider for each monitor
        self._sliders.setFixedWidth(INNER)
        self._screens = QVBoxLayout(self._sliders)
        self._screens.setContentsMargins(0, 0, 0, 0)
        self._screens.setSpacing(4)
        self.volume = _Level('volume', 'Volume', 0, what='')
        self.volume.changed.connect(lambda _, value: self.volume_set.emit(value))
        self.volume.hide()                          # until there is an output to set
        self._screens.addWidget(self.volume)
        self.brightness_rows: list[_Level] = []
        self._brightness_on = True
        self._buttons_on = set(BUTTONS)
        self.screens_open = False
        self._folding: QVariantAnimation | None = None
        self._fold_waiting = False
        layout.addWidget(self.screens)
        row = QHBoxLayout()
        row.setSpacing(8)
        row.addStretch(1)
        self.sound = SoundToggle()
        self.sound.setFixedSize(INNER - MicButton.SIZE - 6, MicButton.SIZE)
        self.sound.chosen.connect(self.output_clicked)
        row.addWidget(self.sound)
        self.mic = MicButton()
        self.mic.clicked.connect(self.mic_clicked)
        row.addWidget(self.mic)
        row.addStretch(1)
        layout.addLayout(row)
        self.dots = _Dots(len(PAGES))             # at the very bottom: which page is in sight
        self.dots.chosen.connect(self.pages.go)
        layout.addWidget(self.dots, 0, Qt.AlignHCenter)
        self.buttons: dict[str, _AppButton] = {}
        self.pin_buttons: list[QWidget] = []
        self._stats = QTimer(self)
        self._stats.setInterval(STATS_EVERY)
        self._quick_until = 0.0
        self._stats.timeout.connect(self._sample)

        self._watch = QTimer(self)
        self._watch.setInterval(WATCH_MS)
        self._watch.timeout.connect(self._look)
        self.tab = _EdgeTab()
        self.tab.clicked.connect(self._tab_clicked)
        self.tab.dragged.connect(self._tab_dragged)
        self.tab.dropped.connect(self._tab_dropped)
        self._tab_looked = 0.0
        self._tab_dragging = False
        self._hushed = False            # a game, or anything full screen, in front: nothing watched
        self.sensitivity = SENSITIVITY
        self.near, self.spill, self.dwell = reach(SENSITIVITY)
        self.preview = _ZonePreview()

    # ------------------------------------------------------------------ what it holds

    def show_apps(self, apps: list[tuple[str, QPixmap, bool]]) -> None:
        """The apps on this PC: (name, icon, running)."""
        for button in self.buttons.values():
            self._apps.removeWidget(button)
            button.hide()
            button.deleteLater()
        self.buttons = {}
        for name, icon, running in apps:
            button = _AppButton(name, icon, running)
            button.clicked.connect(lambda n: self._chose(lambda: self.open_app.emit(n)))
            self.buttons[name] = button
            self._apps.addWidget(button, 0, Qt.AlignHCenter)
        self.pages.refit()
        self.adjustSize()

    def show_pins(self, pins: list[tuple[str, QPixmap]]) -> None:
        """What is pinned: (name, icon), two by two - then a plus, while there is room for more."""
        for button in self.pin_buttons:
            self._pins.removeWidget(button)
            button.hide()
            button.deleteLater()
        self.pin_buttons = []
        for index, (name, icon) in enumerate(pins[:PINS_MOST]):
            button = _AppButton(name, icon, False, size=PIN_ICON, width=PIN_TILE)
            button.clicked.connect(lambda _, i=index: self._chose(lambda: self.open_pin.emit(i)))
            self.pin_buttons.append(button)
        if len(pins) < PINS_MOST:
            more = _AddButton()
            more.clicked.connect(lambda: self._chose(self.add_pins.emit))
            self.pin_buttons.append(more)
        for index, button in enumerate(self.pin_buttons):
            self._pins.addWidget(button, index // 2, index % 2)
        self.pages.refit()
        self.adjustSize()

    def show_brightness(self, monitors: list) -> None:
        """The monitors that have a brightness (brightness.Monitor), as read: their sliders made
        again only when the monitors themselves change."""
        if [(row.key, row.name) for row in self.brightness_rows] == [(m.key, m.name) for m in monitors]:
            for row, monitor in zip(self.brightness_rows, monitors):
                row.show_value(monitor.value)
            return
        for row in self.brightness_rows:
            self._screens.removeWidget(row)
            row.hide()
            row.deleteLater()
        self.brightness_rows = []
        for monitor in monitors:
            row = _Level(monitor.key, monitor.name, monitor.value)
            row.changed.connect(self.brightness_set)
            self.brightness_rows.append(row)
            self._screens.addWidget(row)
        self._show_fold()

    def show_volume(self, volume: int | None) -> None:
        """The sound's volume, as read (None: no output to set)."""
        if volume is not None:
            self.volume.show_value(volume)
        if self.volume.isHidden() != (volume is None):
            self.volume.setHidden(volume is None)
            self._show_fold()

    def set_brightness_shown(self, on: bool) -> None:
        """Whether it has the brightness sliders (Settings)."""
        self._brightness_on = on
        self._show_fold()

    def set_buttons(self, names: list[str]) -> None:
        """Which of its buttons it has (of BUTTONS), as chosen in Settings. The sound switch takes
        the mic's room when the mic is off."""
        self._buttons_on = set(names)
        self.sound.setVisible('output' in names)
        self.mic.setVisible('mic' in names)
        self.sound.setFixedWidth(INNER if 'mic' not in names else INNER - MicButton.SIZE - 6)
        self._show_fold()

    def _show_fold(self) -> None:
        """The sliders button, with the volume or a monitor to set - and, if they are down, as many
        sliders as there are now. Not while the panel slides: laid out again and resized then (the
        volume read as it slid out for the first time), it stopped for some 50 ms mid-slide."""
        if getattr(self, '_suite_gliding', False):
            if not self._fold_waiting:
                self._fold_waiting = True
                QTimer.singleShot(FOLD_WAIT, self, self._fold_after_slide)
            return
        for row in self.brightness_rows:
            row.setHidden(not self._brightness_on)
        self._screens.activate()
        self._sliders.adjustSize()
        shown = 'levels' in self._buttons_on and (
            not self.volume.isHidden() or (self._brightness_on and bool(self.brightness_rows)))
        self.fold.setVisible(shown)
        if not shown:
            self._fold_to(False, animate=False)
        elif self.screens_open:
            self._drop(self._sliders.height())
        self.adjustSize()

    def _fold_after_slide(self) -> None:
        self._fold_waiting = False
        self._show_fold()

    def _fold_to(self, open_: bool, animate: bool = True) -> None:
        """Drop the sliders down under their button, or fold them away - the panel growing
        to hold them, or shrinking back."""
        self.screens_open = open_
        folding, self._folding = self._folding, None
        theme.stop_animation(folding)
        full = self._sliders.height()
        start = self.screens.height() if self.screens.isVisible() else 0
        end = full if open_ else 0
        if open_:
            self.screens.show()
        if not animate or not theme.motion_on() or not self.isVisible():
            self._drop(end)
            return
        folding = self._folding = QVariantAnimation(self)
        folding.setDuration(FOLD_MS)
        folding.setEasingCurve(QEasingCurve.OutCubic)
        folding.setStartValue(float(start))
        folding.setEndValue(float(end))
        folding.valueChanged.connect(lambda h: self._drop(round(h)))
        folding.finished.connect(lambda: self._drop(end))
        theme.animate(folding)

    def _drop(self, height: int) -> None:
        """As much of the sliders as that shows, the rest still folded up above it; the panel as
        tall as it then is, its top where it was - unless that would take it off the screen."""
        full = max(1, self._sliders.height())
        self.screens.setFixedHeight(height)
        self._sliders.move(0, height - full)
        self.fold.set_opened(height / full)
        if height == 0 and not self.screens_open:
            self.screens.hide()
        self.layout().invalidate()
        self.layout().activate()
        tall = self.sizeHint().height()
        top = self.y()
        screen = QGuiApplication.screenAt(self.frameGeometry().center()) if self.isVisible() else None
        if screen is not None:
            g = screen.geometry()
            top = max(g.top() + MARGIN, min(top, g.bottom() + 1 - MARGIN - tall))
        self.setGeometry(self.x(), top, self.width(), tall)

    def show_mic(self, muted: bool | None) -> None:
        """The microphone: muted or not - None with none plugged in."""
        self.mic.show_muted(muted)

    def show_stats(self, stats) -> None:
        """A sample of the PC's stats (stats.Stats); the graphics card's only with NVIDIA's driver."""
        gb = 1024 ** 3
        rows = self.stat_rows
        rows['cpu'].set_value('…' if stats.cpu is None else f'{stats.cpu:.0f}%',
                              None if stats.cpu is None else stats.cpu / 100)
        rows['cpu_temp'].setVisible(stats.cpu_temp is not None)       # only with Hanami Sensors installed
        if stats.cpu_temp is not None:
            rows['cpu_temp'].set_value(f'{stats.cpu_temp:.0f}°C')
        used, total = stats.ram
        rows['ram'].set_value(f'{used / gb:.1f}/{total / gb:.0f} GB', used / total if total else 0.0)
        card = stats.gpu is not None or stats.vram is not None or stats.gpu_temp is not None
        for key in ('gpu', 'vram', 'gpu_temp'):
            rows[key].setVisible(card)
        if stats.gpu is not None:
            rows['gpu'].set_value(f'{stats.gpu:.0f}%', stats.gpu / 100)
        if stats.vram is not None and stats.vram[1]:
            rows['vram'].set_value(f'{stats.vram[0] / gb:.1f}/{stats.vram[1] / gb:.0f} GB', stats.vram[0] / stats.vram[1])
        if stats.gpu_temp is not None:
            rows['gpu_temp'].set_value(f'{stats.gpu_temp}°C')

    # ------------------------------------------------------------------ its pages

    def set_pages(self, names: list[str]) -> None:
        """Which pages it has (of PAGES), as chosen in Settings - always in PAGES' order. With just
        one, there are no dots."""
        self.pages.show_only([index for index, name in enumerate(PAGES) if name in names])
        self.dots.set_count(len(self.pages.shown))
        self.dots.set_current(self.pages.position)
        self._watch_stats()
        self.adjustSize()

    def wheelEvent(self, event):
        """The scroll wheel turns the pages - a notch a page, down to the next, and round from the
        last to the first (and up, from the first to the last); a touchpad's scrolling, once it
        adds up to a notch."""
        delta = event.angleDelta().y() or event.angleDelta().x()
        now = time.monotonic()
        if now - self._wheel_at > 0.4:
            self._wheel = 0
        self._wheel_at = now
        self._wheel += delta
        if abs(self._wheel) >= 120:
            step = 1 if self._wheel < 0 else -1
            self.pages.go((self.pages.position + step) % len(self.pages.shown), way=step)
            self._wheel = 0
        event.accept()

    def _page_turned(self, index: int) -> None:
        self.dots.set_current(index)
        self.blossom.turned()
        self._watch_stats()

    def _watch_stats(self) -> None:
        """Sample the PC's stats once a second - only while their page is in sight."""
        wanted = (self.isVisible() and not self._leaving and PAGES[self.pages.current] == 'stats'
                  and self.stats_source is not None)
        if wanted and not self._stats.isActive():
            self._quick_until = time.monotonic() + STATS_QUICK[1]
            self._stats.setInterval(STATS_QUICK[0])
            self._sample()
            self._stats.start()
        elif not wanted:
            self._stats.stop()

    def _sample(self) -> None:
        try:
            stats = self.stats_source()
            self.show_stats(stats)
        except Exception:                   # noqa: BLE001 - a sample that fails leaves the last one
            return
        if self._stats.interval() != STATS_EVERY and (stats.cpu_temp is not None
                                                      or time.monotonic() > self._quick_until):
            self._stats.setInterval(STATS_EVERY)

    def showEvent(self, event):
        super().showEvent(event)
        self._plain_frame()
        QTimer.singleShot(0, self._watch_stats)

    def _plain_frame(self) -> None:
        """No outline or rounding of Windows' own round the window: it paints its own rounded
        shape, which grows out of its edge (_run_morph), and Windows' outline of the whole window
        showed before it had grown. (The suite's glass asks Windows for rounding as it shows.)"""
        try:
            import ctypes
            hwnd, set_attribute = int(self.winId()), ctypes.windll.dwmapi.DwmSetWindowAttribute
            for attribute, value in ((33, 1), (34, 0xFFFFFFFE)):    # corners: don't round; border: none
                set_attribute(hwnd, attribute, ctypes.byref(ctypes.c_uint(value)), 4)
        except (AttributeError, OSError):
            pass

    def hideEvent(self, event):
        self._stats.stop()
        super().hideEvent(event)

    def _chose(self, then) -> None:
        then()
        self.slide_away()

    # ------------------------------------------------------------------ the edge

    def set_tab(self, length: int, thickness: int, opacity: int) -> None:
        """The tab's look (_EdgeTab.set_look), shown at once where it is."""
        self.tab.set_look(length, thickness, opacity)
        if self.edge and not self._tab_dragging:
            self._show_tab()

    def set_sensitivity(self, sensitivity: int) -> None:
        """How readily resting at the edge brings it out (reach), from now on."""
        self.sensitivity = max(SENSITIVITY_LIMITS[0], min(SENSITIVITY_LIMITS[1], int(sensitivity)))
        self.near, self.spill, self.dwell = reach(self.sensitivity)
        self._resting_since = None

    def zone(self) -> QRect | None:
        """Where on the screen resting brings it out (as at_edge and _zone judge it), or None with
        the panel off or no edge to watch."""
        screen = home_screen(self.edge) if self.edge else None
        if screen is None:
            return None
        top, bottom = self._zone(screen)
        x = screen.right() - self.near + 1 if self.edge == 'right' else screen.left()
        return QRect(x, top, self.near, bottom - top + 1)

    def preview_zone(self) -> None:
        """Show, for a moment, where resting brings it out (as the sensitivity is chosen)."""
        area = self.zone()
        if area is None or self._hush():
            self.preview.hide()
            return
        self.preview.show_at(area, self.edge)

    def set_edge(self, edge: str | None) -> None:
        """Watch that edge of the screen ('left' or 'right'), or none."""
        self.edge = edge if edge in EDGES else None
        self._resting_since = None
        self._tab_looked = 0.0
        if self.edge:
            self.tab.edge = self.edge
            self._show_tab()
            self._watch.start()
        else:
            self._watch.stop()
            self.suppressed.emit()
            self.tab.hide()
            self.preview.hide()
            if self.isVisible():
                self.hide()

    # ------------------------------------------------------------------ the tab

    def allowed(self) -> bool:
        """Whether it may come out now: not over a game or anything full screen, nor mid-drag."""
        return not self._hush() and not win32.buttons_down()

    def covered(self) -> bool:
        screen = _home(self.edge)
        return screen is not None and win32.panel_covered(*native(screen).getRect())

    def drop_blocked(self) -> bool:
        return not self.edge or self._hush()

    def _middle(self, screen: QRect, height: int) -> int:
        """Where along that screen's edge something of that height has its middle, at place - all
        of it on the screen."""
        middle = screen.top() + self.place * screen.height()
        return round(max(screen.top() + MARGIN + height / 2, min(middle, screen.bottom() + 1 - MARGIN - height / 2)))

    def _hush(self) -> bool:
        """Whether a game, or anything full screen, is in front - and if that changed, the pointer
        no longer watched (only, now and then, whether it is still in front), or watched again."""
        quiet = self.quiet()
        if quiet != self._hushed:
            self._hushed = quiet
            self._resting_since = None
            self._watch.setInterval(QUIET_EVERY if quiet else WATCH_MS)
            if quiet:
                self.suppressed.emit()
                self.preview.hide()
                self._dragging = self._tab_dragging = False
                self.tab.setProperty('fileDrag', False)
                self.setProperty('fileDrag', False)
                self.tab.hide()
                if self.isVisible():
                    # Do not animate a closing panel over the first frames of a video.
                    theme.stop_animation(self._sliding)
                    self._sliding = None
                    self._leaving = False
                    QToolTip.hideText()
                    self.hide()
                    self._set_morph(None)
                    self._fold_to(False, animate=False)
        return quiet

    def _show_tab(self) -> None:
        """The tab where the panel is - unless the panel is out, or something full screen is in front."""
        home = home_screen(self.edge) if self.edge else None
        if self._hush() or home is None or self.isVisible():
            self.tab.hide()
            return
        x = home.right() + 1 - self.tab.width() if self.edge == 'right' else home.left()
        place = QPoint(x, self._middle(home, self.tab.height()) - self.tab.height() // 2)
        if self.tab.pos() != place:
            self.tab.move(place)
        if not self.tab.isVisible():
            self.tab.show()

    def _tab_clicked(self) -> None:
        home = home_screen(self.edge) if self.edge else None
        if home is not None and not self.isVisible() and not self._hush():
            self.slide_out(home)

    def _tab_dragged(self, middle: int) -> None:
        home = home_screen(self.edge) if self.edge else None
        if home is None:
            return
        self._tab_dragging = True
        self._resting_since = None
        length = self.tab.height()
        top = max(home.top() + MARGIN, min(middle - length // 2, home.bottom() + 1 - MARGIN - length))
        self.tab.move(self.tab.x(), top)

    def _tab_dropped(self) -> None:
        self._tab_dragging = False
        home = home_screen(self.edge) if self.edge else None
        if home is None:
            return
        self.place = max(0.0, min(1.0, (self.tab.y() + self.tab.height() / 2 - home.top()) / home.height()))
        self.moved.emit(self.place)

    def _look(self) -> None:
        self._look_now()
        self._pace()

    def _pace(self) -> None:
        """How soon the pointer is looked at again: see PACE_NEAR."""
        if self._hushed:
            return                          # _hush keeps it at QUIET_EVERY
        now, point = time.monotonic(), pointer()
        if point != getattr(self, '_paced_at', None):
            self._paced_at, self._moved_at = point, now
        want = WATCH_MS
        home = home_screen(self.edge) if self.edge else None
        if home is not None and not (self.isVisible() or self._dragging or self._tab_dragging
                                     or self._resting_since is not None):
            edge_x = home.right() if self.edge == 'right' else home.left()
            beside = home.top() - PACE_NEAR <= point.y() <= home.bottom() + PACE_NEAR
            if not beside or abs(point.x() - edge_x) > PACE_NEAR:
                want = PACE_MOVING if now - getattr(self, '_moved_at', 0.0) < STILL_AFTER else PACE_STILL
        if self._watch.interval() != want:
            self._watch.setInterval(want)

    def _look_now(self) -> None:
        now = time.monotonic()
        if self._hushed:                        # a game in front: only whether it has gone
            self._show_tab()
            return
        if now - self._tab_looked >= TAB_EVERY:
            self._tab_looked = now
            if self._tab_dragging:
                self._hush()
            else:
                self._show_tab()
            if self._hushed:
                return
        point = pointer()
        if self._dragging or self._tab_dragging or self.tab.property('fileDrag') or self.property('fileDrag'):
            return
        if self.isVisible() and not self._leaving:
            near = self.frameGeometry().adjusted(-24, -24, 24, 24)
            sliding = any(row.held for row in self.brightness_rows + [self.volume])     # dragged past its edge, a slider still holds it
            if sliding or near.contains(point) or at_edge(point, self.edge, self.near) is not None:
                self._left_at = None
            elif self._left_at is None:
                self._left_at = now
            elif now - self._left_at >= LEAVE:
                self.slide_away()
            return
        if self.isVisible():
            return
        screen = at_edge(point, self.edge, self.near)
        top, bottom = self._zone(screen) if screen is not None else (0, -1)
        if not top <= point.y() <= bottom:
            self._resting_since = None
            return
        if self._resting_since is None:
            if self._hush():
                return
            self._resting_since = now
            self._prepare(screen)
        elif now - self._resting_since >= self.dwell and self.allowed():
            self._resting_since = None
            self.slide_out(screen)

    def _height(self, screen: QRect) -> int:
        return min(max(self.height(), self.sizeHint().height()), screen.height() - 2 * MARGIN)

    def _top(self, screen: QRect, height: int) -> int:
        """Where its top goes on that screen, its middle at place - all of it on the screen."""
        return round(self._middle(screen, height) - height / 2)

    def _zone(self, screen: QRect) -> tuple[int, int]:
        """Where along the edge resting brings it out: level with the tab, from its top to its
        bottom (the user's wish: more of the edge than that brought it out unasked) - and, chosen
        more sensitive than it comes, spill further past each end, as far as the screen goes."""
        tab = self._middle(screen, self.tab.height())
        top, bottom = round(tab - self.tab.height() / 2), round(tab + self.tab.height() / 2)
        return max(screen.top(), top - self.spill), min(screen.bottom(), bottom + self.spill)

    def _places(self, screen: QRect) -> tuple[QPoint, QPoint]:
        """Where it rests, and where it comes from and goes to: the same place - it grows out of its
        edge there (_morph) rather than move. Moved in, Windows drew it washed out for about a second
        after it stopped (the user saw it over every window; screen grabs never caught it), and moved in
        from beyond the edge, on a scaled monitor it came out laid out for another."""
        top = self._top(screen, self._height(screen))
        x = screen.left() + MARGIN if self.edge == 'left' else screen.right() - WIDTH - MARGIN + 1
        return QPoint(x, top), QPoint(x, top)

    def _drag_to(self, top: int) -> None:
        """Its handle dragged: up or down the edge, staying on the screen."""
        screen = QGuiApplication.screenAt(self.frameGeometry().center())
        if screen is None:
            return
        g = screen.geometry()
        self._dragging = True
        self._left_at = None
        self.move(self.x(), max(g.top() + MARGIN, min(top, g.bottom() + 1 - self.height() - MARGIN)))

    def _dropped(self) -> None:
        self._dragging = False
        screen = QGuiApplication.screenAt(self.frameGeometry().center())
        if screen is None:
            return
        g = screen.geometry()
        self.place = max(0.0, min(1.0, (self.y() + self.height() / 2 - g.top()) / g.height()))
        self.moved.emit(self.place)

    def _prepare(self, screen: QRect) -> None:
        """The pointer has come to rest at the edge: its glass made now, on the glass's own thread,
        for where it will come out - so coming out, it doesn't first take the screen behind it and
        soften it. The tab, gone by then, is healed out of it."""
        self._onto(screen)
        self.adjustSize()
        rest, _ = self._places(screen)
        hidden = self.tab.frameGeometry() if self.tab.isVisible() else None
        theme.prepare_glass(self, QRect(rest, self.size()), hidden)

    def _onto(self, screen: QRect) -> None:
        """Laid out for that screen's scale before it is sized and shown there."""
        target = QGuiApplication.screenAt(screen.center())
        if target is not None and self.screen() is not target and hasattr(self, 'setScreen'):
            self.setScreen(target)

    def slide_out(self, screen: QRect) -> None:
        self.showing.emit()
        self.tab.hide()
        self._onto(screen)
        self.adjustSize()
        rest, start = self._places(screen)
        self._left_at = None
        self._leaving = False
        if not theme.motion_on():
            self._set_morph(None)
            self.move(rest)
            self.show()
            return
        self.move(rest)                             # at its place first, so its glass takes what is behind it
        self._morph_mid = self._middle(screen, self.tab.height()) - rest.y()     # level with the tab
        self._set_morph(0.0)                        # a sliver at its edge, until it grows
        self.show()
        self._run_morph(1.0, MORPH_IN)

    def slide_away(self) -> None:
        if not self.isVisible() or self._leaving:
            return
        self._leaving = True
        self._stats.stop()
        QToolTip.hideText()
        screen = QGuiApplication.screenAt(self.frameGeometry().center())
        if not theme.motion_on() or screen is None:
            self.hide()
            self._leaving = False
            self._fold_to(False, animate=False)         # folded again for next time
            self._show_tab()
            return
        self._run_morph(0.0, MORPH_OUT, then=self._gone)

    def _gone(self) -> None:
        self._set_morph(0.0)
        self.repaint()                  # Windows shows a window's last frame as it shows again: a sliver, not the panel
        self.hide()
        self._leaving = False
        self._fold_to(False, animate=False)             # folded again for next time
        self._show_tab()

    # ------------------------------------------------------------------ growing out of the edge

    def _run_morph(self, to: float, ms: int, then=None) -> None:
        """Grow out of its edge (to 1) or shrink back into it (to 0), as Apple's Dynamic Island
        does: on a spring, its width a little ahead of its height. The window stays put; only the
        shape painted in it (and the part of it Windows shows: its mask) changes, repainted each
        frame - so its glass, cut for where it rests, never moves under it."""
        theme.stop_animation(self._sliding)
        self._suite_gliding = True
        from_ = self._morph if self._morph is not None else 0.0
        morph = QVariantAnimation(self)
        morph.setDuration(round(ms * abs(to - from_)) or 1)
        morph.setStartValue(from_)
        morph.setEndValue(float(to))
        morph.setEasingCurve(QEasingCurve.Linear)       # the spring is in _shape
        morph.valueChanged.connect(lambda value: self._set_morph(float(value)))
        morph.stateChanged.connect(lambda state, _=None: state == morph.State.Stopped and self._morphed())
        if then is not None:
            morph.finished.connect(then)
        else:
            morph.finished.connect(lambda: self._set_morph(None))
        self._sliding = morph
        theme.animate(morph)

    def _morphed(self) -> None:
        self._suite_gliding = False
        self.update()

    def _set_morph(self, value: float | None) -> None:
        """How far grown it is (0 a sliver at its edge, 1 whole), or None: whole, as it rests."""
        self._morph = value
        if value is None:
            self.clearMask()
        else:
            shape = self._shape(value)
            path = QPainterPath()
            path.addRoundedRect(shape.adjusted(-1, -1, 1, 1), self._radius(shape) + 1, self._radius(shape) + 1)
            self.setMask(QRegion(path.toFillPolygon().toPolygon()))
        self.update()

    def _shape(self, value: float) -> QRectF:
        """Its shape that far grown, in its own coordinates: from a sliver at its edge, as tall as
        the tab and level with it, to the whole of it."""
        full = QRectF(self.rect())
        width = SPRING(min(1.0, max(0.0, value) * MORPH_LEAD))
        height = SPRING(max(0.0, value))
        sliver = min(MORPH_SLIVER, full.width())
        mid = max(0.0, min(full.height(), getattr(self, '_morph_mid', full.height() / 2)))
        tall = min(full.height(), float(self.tab.height()))
        w = sliver + (full.width() - sliver) * width
        top = (mid - tall / 2) * (1 - height)
        bottom = (mid + tall / 2) + (full.height() - (mid + tall / 2)) * height
        top, bottom = max(0.0, top), min(full.height(), bottom)
        x = 0.0 if self.edge == 'left' else full.width() - w
        return QRectF(x, top, w, max(1.0, bottom - top))

    @staticmethod
    def _radius(shape: QRectF) -> float:
        return min(float(theme.GLASS_RADIUS), shape.width() / 2, shape.height() / 2)

    # ------------------------------------------------------------------ drawing

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        rect = QRectF(self.rect())
        radius = theme.GLASS_RADIUS
        if self._morph is not None:                 # growing out of its edge, or shrinking back
            rect = self._shape(self._morph)
            radius = self._radius(rect)
        theme.paint_glass(painter, rect, radius)
        path = QPainterPath()
        path.addRoundedRect(rect.adjusted(0.5, 0.5, -0.5, -0.5), radius, radius)
        painter.setClipPath(path)
        self.blossom.paint(painter, event.region())
        painter.end()
