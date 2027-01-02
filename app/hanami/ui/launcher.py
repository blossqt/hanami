"""Hanami's window: every suite app, whether it's here and running, and the
buttons to install, start, update or quit it."""

from __future__ import annotations

import math
from functools import lru_cache
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QEasingCurve, QEvent, QPoint, QRect, QRectF, QSize, Qt, QTimer, QVariantAnimation, Signal
from PySide6.QtGui import (QColor, QFont, QFontMetricsF, QIcon, QKeySequence, QLinearGradient, QPainter, QPen, QPixmap,
                           QRegion, QShortcut)
from PySide6.QtWidgets import (QFileDialog, QFrame, QGraphicsOpacityEffect, QGridLayout, QHBoxLayout, QLabel,
                               QLineEdit, QListWidget, QListWidgetItem, QMenu, QProgressBar, QPushButton, QScrollArea,
                               QSizePolicy, QSpacerItem, QStackedWidget, QStyle, QStyleOption, QStyleOptionFrame,
                               QToolButton, QVBoxLayout, QWidget)

from .. import __version__, win32
from ..catalog import BY_NAME, SUITE, installed_exe
from . import icons, suiteicons, theme
from .home import Home, button
from .petals import Petals
from .sound import SoundToggle
from .suitebloom import Blossom


def _serif(text: str, size: float) -> QLabel:
    """A name or title, in the suite's Geist Serif (its box its ink: theme.Label)."""
    label = theme.Label(text)
    label.setFont(theme.serif(size))
    return label


def _label(text: str, size: float, weight=QFont.Normal, role: str = '') -> QLabel:
    label = theme.Label(text)
    label.setFont(theme.font(size, weight))
    if role:
        label.setProperty('role', role)
    return label


@lru_cache(maxsize=48)
def catalog_icon(name: str, size: int, ratio: float = 1.0) -> QPixmap:
    """Bundled suite artwork is available even before the first network check."""
    pixels = max(1, round(size * ratio))
    app = BY_NAME.get(name)
    pixmap = QPixmap()
    if app is not None:
        file = Path(__file__).with_name('app_icons') / Path(app.exe_name).with_suffix('.png')
        pixmap = QPixmap(str(file))
    if pixmap.isNull():
        pixmap = placeholder_icon(name, pixels)
    else:
        pixmap = pixmap.scaled(pixels, pixels, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    pixmap.setDevicePixelRatio(ratio)
    return pixmap


def placeholder_icon(name: str, size: int) -> QPixmap:
    """Last resort for an unknown app or damaged resource."""
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing)
    painter.setPen(Qt.NoPen)
    painter.setBrush(QColor(icons.APP_ICON_COLOR))
    corner = size * 42 / 192
    painter.drawRoundedRect(QRectF(0, 0, size, size), corner, corner)
    painter.setPen(QColor(icons.APP_ICON_MARK))
    painter.setFont(theme.font(size * 0.3, QFont.DemiBold))
    painter.drawText(QRectF(0, 0, size, size), Qt.AlignCenter, name[:1])
    painter.end()
    return pixmap


@dataclass
class CardState:
    exe: Path | None = None         # where the app is, if it is on this PC
    running: bool = False
    in_tray: bool = False           # running, its menu in Hanami's tray icon
    version: str = ''               # of the copy on this PC, when known
    installed: bool = False         # installed by Hanami, so Hanami can update or remove it
    latest: str = ''                # the newest release, when known
    update: bool = False            # latest is newer than the installed copy
    problem: str = ''               # why the last check or install didn't work
    busy: str = ''                  # what an install under way is doing
    done: int = 0
    total: int = 0
    starting: bool = False          # started a moment ago, and not up yet
    check_failed: bool = False      # retry a check without starting an install


# How much of a card shows, roomiest first: the window takes the first that fits it, so nothing is
# ever cut off. FULL: what the app does and its buttons under its name. BRIEF: without what it does.
# LINE: one line, its buttons beside its name. WORDS: the same without the version, so the buttons
# keep their words (the user, 2026-11-26: icons "when there's clearly so much space left on each
# pill"). ICONS: the same, with the buttons as icons, only where their words don't fit.
FULL, BRIEF, LINE, WORDS, ICONS = range(5)
TIERS = (FULL, BRIEF, LINE, WORDS, ICONS)
_ROOMY_PAD, _SLIM_PAD = 16, 12          # a card's padding
_ROOMY_MARGIN, _SLIM_MARGIN = 24, 16    # the window's
_ROOMY_GAP, _SLIM_GAP = 16, 8           # between cards
_ICON = 44
_NO_LIMIT = 16777215                    # Qt's QWIDGETSIZE_MAX, which PySide doesn't export
_ICON_BUTTON = 30                       # a button's width, as an icon
_BUTTON_PADDING = 34                    # a button's width, past its words: suitetheme's 16 px padding
                                        # each side and its 1 px border

_BUSY = {'wait': 'Waiting to download', 'download': 'Downloading', 'unpack': 'Unpacking', 'check': 'Verifying',
         'place': 'Installing', 'quit': 'Waiting for the app to quit', 'remove': 'Removing'}


class _Dot(QWidget):
    """Whether the app runs, at the card's top right by its ⋯ (the user's wish, 2026-11-02, in
    place of a "Running · in the tray" line): green while it runs, a ring while it doesn't, nothing
    while it isn't on this PC. Its tooltip says it in words."""

    SIZE = 8

    def __init__(self):
        super().__init__()
        self.setFixedSize(self.SIZE, self.SIZE)
        self.state: str | None = None

    def set(self, state: str | None, words: str) -> None:
        self.setToolTip(words)
        self.setVisible(state is not None)
        if state != self.state:
            self.state = state
            self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(0, (self.height() - self.SIZE) / 2, self.SIZE, self.SIZE)     # centred in its height
        if self.state == 'running':
            p.setPen(Qt.NoPen)
            p.setBrush(QColor('#2f9e44'))
        else:
            p.setPen(QPen(QColor(theme.colors().dim), 1.6))
            p.setBrush(Qt.NoBrush)
        p.drawEllipse(r.adjusted(1, 1, -1, -1))         # 6 px, ring or not
        p.end()


class AppCard(QFrame):
    open_clicked = Signal(str)
    quit_clicked = Signal(str)
    install_clicked = Signal(str)
    cancel_clicked = Signal(str)
    uninstall_clicked = Signal(str)
    locate_clicked = Signal(str)
    page_clicked = Signal(str)
    check_clicked = Signal(str)
    manage_clicked = Signal(str)
    pin_clicked = Signal(str)
    changed = Signal()
    pinned = False

    def __init__(self, app):
        super().__init__()
        self.app = app
        self._note = ''                 # a check's outcome, shown on the status line for a while
        self._note_timer = QTimer(self)
        self._note_timer.setSingleShot(True)
        self._note_timer.timeout.connect(lambda: self.show_note(''))
        self.setObjectName('card')
        self._tier = FULL
        self._button_h = 30
        self._words: list[str] = []     # on the buttons in sight
        self._about_h = (-1, 0)         # (width, the height what it does takes there)
        self._menu_for = None
        self._shape = None              # what it shows, as far as its size and buttons go
        self.before_change = None       # called just before that changes: the window's morph
        layout = self.row = QHBoxLayout(self)
        layout.setContentsMargins(_ROOMY_PAD, _ROOMY_PAD, _ROOMY_PAD, _ROOMY_PAD)
        layout.setSpacing(16)
        self.icon = QLabel()
        self.icon.setFixedSize(_ICON, _ICON)
        layout.addWidget(self.icon, 0, Qt.AlignTop)     # the name centred on it (_level_heading)
        # The gaps the eye sees (Keytap\.dev\spacing\BRIEF.md), 16 between the name
        # and what the app does and between that and the buttons (the user's wish: the same), 16
        # padding all round. The buttons sit at the foot, so a row of cards has them on one line.
        text = self.column = QVBoxLayout()
        text.setSpacing(0)
        text.addStretch(0)                          # over the name: a share of spare height only on one line (set_tier)
        heading = self.heading = QHBoxLayout()
        heading.setSpacing(8)
        name = self.name = _serif(app.name, 13)
        heading.addWidget(name, 0, Qt.AlignTop)
        self.version = _label('', theme.TYPE['caption'], role='dim')
        self._cap = QFontMetricsF(name.font()).capHeight()
        heading.addWidget(self.version, 0, Qt.AlignTop)
        heading.addStretch(1)
        corner = QHBoxLayout()                      # the dot right by the ⋯, which its own padding parts it from
        corner.setSpacing(0)
        self.dot = _Dot()
        corner.addWidget(self.dot, 0, Qt.AlignTop)
        self.more = QToolButton()
        self.more.setObjectName('moreButton')
        self._more_icon()                           # Lucide's ellipsis, not a ⋯ character
        theme.on_restyle(self._more_icon)
        self.more.setPopupMode(QToolButton.InstantPopup)
        self.more.setCursor(Qt.PointingHandCursor)
        self.more.setToolTip('More options')
        self.more.setAccessibleName(f'More options for {app.name}')
        self.menu = QMenu(self.more)
        self.more.setMenu(self.menu)
        self.menu.aboutToShow.connect(self._update_pin)
        corner.addWidget(self.more, 0, Qt.AlignTop)
        self.held = QSpacerItem(0, _ICON, QSizePolicy.Fixed, QSizePolicy.Fixed)
        corner.addItem(self.held)       # as tall with no dot or ⋯, as while an app is installed
        heading.addLayout(corner)
        text.addLayout(heading)
        self._level_heading(_ICON)
        about = self.about = _label(app.description, theme.TYPE['small'], role='dim')
        about.setWordWrap(True)
        text.addWidget(about)
        self.status = QWidget()                     # only while there is something to say: an install, a problem
        status = QVBoxLayout(self.status)
        status.setContentsMargins(0, 16, 0, 0)
        status.setSpacing(16)
        self.state = _label('', theme.TYPE['caption'])
        self.state.setWordWrap(True)
        status.addWidget(self.state)
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(6)
        self.progress.hide()
        status.addWidget(self.progress)
        text.addWidget(self.status)
        self.status.hide()                          # until show_state has something for it to say
        text.addStretch(1)                          # spare height above the buttons, never under
        buttons = self.actions = QHBoxLayout()
        buttons.setSpacing(8)
        self.open = QPushButton('Open')             # pink only as Install: Open and Start are routine
        self.open.clicked.connect(self._primary)
        self.update_button = QPushButton('Update')
        self.update_button.setProperty('role', 'primary')
        self.update_button.clicked.connect(lambda: self.install_clicked.emit(app.name))
        self.quit = QPushButton('Quit')
        self.quit.clicked.connect(lambda: self.quit_clicked.emit(app.name))
        self.cancel = QPushButton('Cancel')
        self.cancel.clicked.connect(lambda: self.cancel_clicked.emit(app.name))
        for button in (self.open, self.update_button, self.quit, self.cancel):
            button.setCursor(Qt.PointingHandCursor)
            buttons.addWidget(button)
        self.push = QSpacerItem(0, 0, QSizePolicy.Expanding, QSizePolicy.Minimum)     # to the left, under the name
        buttons.addItem(self.push)
        self.gap_actions = QSpacerItem(0, 16, QSizePolicy.Minimum, QSizePolicy.Fixed)
        text.addItem(self.gap_actions)
        text.addLayout(buttons)
        layout.addLayout(text, 1)
        self._exe = None
        self._state = CardState()
        self._shown = None              # the state last shown, and the colours it was shown in
        self.show_state(self._state)

    # ---------------------------------------------------------------- how much of it shows
    def _slim_button_h(self) -> int:
        if self._tier != ICONS:         # as an icon it has no words to be measured by
            self.quit.ensurePolished()
            self._button_h = self.quit.sizeHint().height()
        return self._button_h

    def slim_height(self) -> int:
        return self._border() + 2 * _SLIM_PAD + self._slim_button_h()

    def _border(self) -> int:
        self.ensurePolished()
        return self.width() - self.contentsRect().width()

    def _status_height(self, width: int, tier: int) -> int:
        if not self.status.isVisibleTo(self):
            return 0
        layout = self.status.layout()
        total = layout.totalHeightForWidth(width) if layout.hasHeightForWidth() else layout.totalSizeHint().height()
        margins = layout.contentsMargins()
        over, _, under = self._gaps_status(tier)
        return total - margins.top() - margins.bottom() + over + under

    @staticmethod
    def _gaps_status(tier: int) -> tuple[int, int, int]:
        """The status's margins, over it, at its right and under it.
        Right under the name, the name's own room does over it (see _gap_actions), so it brings the
        room over the buttons."""
        return (16, 0, 0) if tier == FULL else (0, 0, 16) if tier == BRIEF else (8, 0, 0)

    def _buttons_width(self, icons_only: bool) -> int:
        if not self._words:
            return 0
        if icons_only:
            each = [_ICON_BUTTON] * len(self._words)
        else:                           # Install and Update are pink, their words semibold, so wider
            plain = QFontMetricsF(self.open.font())
            bold = QFont(self.open.font())
            bold.setWeight(QFont.DemiBold)
            strong = QFontMetricsF(bold)
            each = [math.ceil((strong if w in ('Install', 'Update') else plain).horizontalAdvance(w)) + _BUTTON_PADDING
                    for w in self._words]
        return sum(each) + 8 * (len(each) - 1)

    def least_width(self, tier: int) -> int:
        """The narrowest this card reads at, showing that much."""
        self.name.ensurePolished()
        title = self.name.sizeHint().width()
        if tier < WORDS:
            title += 8 + self.version.sizeHint().width()
        corner = 8 + 8 + 28             # the dot and the ⋯, and what parts them from the name
        if tier <= BRIEF:
            return self._border() + 2 * _ROOMY_PAD + _ICON + 16 + max(title + corner, self._buttons_width(False))
        return (self._border() + 2 * _SLIM_PAD + self._slim_button_h() + 12 + title + 8
                + self._buttons_width(tier == ICONS) + corner)

    def height_for(self, tier: int, width: int) -> int:
        """How tall this card is, showing that much, at that width."""
        if tier >= LINE:
            inner = width - self._border() - 2 * _SLIM_PAD - self._slim_button_h() - 12
            return self.slim_height() + self._status_height(inner, tier)
        inner = width - self._border() - 2 * _ROOMY_PAD - _ICON - 16
        height = _ICON + self._gap_actions(tier) + self._slim_button_h()
        height += self._status_height(inner, tier)
        if tier == FULL:
            if self._about_h[0] != inner:
                self._about_h = (inner, self.about.heightForWidth(inner))
            height += self._about_h[1]
        return self._border() + 2 * _ROOMY_PAD + height

    def _gap_actions(self, tier: int) -> int:
        """What parts the buttons from what is over them. Under the name alone, nothing: it is centred
        on the icon, which leaves 16 px under its letters already - as over what the app does."""
        return 16 if tier == FULL else 0

    def set_tier(self, tier: int) -> None:
        if tier == self._tier:
            return
        button_h = self._slim_button_h()    # before it may become an icon
        was_slim, slim = self._tier >= LINE, tier >= LINE
        was_icons, icons = self._tier == ICONS, tier == ICONS
        self._tier = tier
        if slim != was_slim:
            if slim:
                self.column.removeItem(self.actions)
                self.heading.insertLayout(3, self.actions)      # after the name, its version and the stretch
            else:
                self.heading.removeItem(self.actions)
                self.column.addLayout(self.actions)
            self.push.changeSize(0, 0, QSizePolicy.Fixed if slim else QSizePolicy.Expanding, QSizePolicy.Minimum)
            self.row.setSpacing(12 if slim else 16)
            size = button_h if slim else _ICON
            pad = _SLIM_PAD if slim else _ROOMY_PAD
            self.row.setContentsMargins(pad, pad, pad, pad)
            self._level_heading(size)
            self.icon.setFixedSize(size, size)
            # A card taller than its one line (the rows share the window's height): the line in the
            # middle, the icon with it. Roomy, the name stays at the top and the buttons at the foot.
            self.column.setStretch(0, 1 if slim else 0)
            self.row.setAlignment(self.icon, Qt.AlignVCenter if slim else Qt.AlignTop)
            self._exe = None                # drawn afresh at its new size
        self.about.setVisible(tier == FULL)
        self.version.setVisible(tier < WORDS)
        self.status.layout().setContentsMargins(0, *self._gaps_status(tier))
        self.gap_actions.changeSize(0, self._gap_actions(tier), QSizePolicy.Minimum, QSizePolicy.Fixed)
        if icons != was_icons:
            for button in (self.open, self.update_button, self.quit, self.cancel):
                button.setProperty('slim', icons)
                button.style().unpolish(button)
                button.style().polish(button)
                if icons:
                    button.setFixedSize(_ICON_BUTTON, button_h)
                else:
                    button.setMinimumSize(0, 0)
                    button.setMaximumSize(_NO_LIMIT, _NO_LIMIT)
        self.layout().invalidate()
        self.column.invalidate()
        self._shown = None
        self.show_state(self._state)

    def _level_heading(self, row: int) -> None:
        """The name's capitals level with the middle of the icon (the user, 2026-12-22: "the titles
        aren't centered with the logo"), as tall as row, and the version, the dot and the ⋯ with
        them.

        The name's box starts at its tallest letter (the k of Keytap, the H of Hub stand above the
        capitals) and a pixel over it: its capitals sit that much lower in the box, which left them
        2-3 px under the middle of the icon (2026-11-27)."""
        drop = (row - round(self._cap)) // 2
        self.name.setContentsMargins(0, drop - self._caps_below_top(), 0, 0)
        self._name_drop = drop
        self._level_version()
        self.held.changeSize(0, row, QSizePolicy.Fixed, QSizePolicy.Fixed)
        self.dot.setFixedHeight(row)
        self.more.setFixedSize(28, row)     # as narrow as its dots, so the running dot sits by them

    def _level_version(self) -> None:
        """The version centred on the name's capitals (the user's wish), not on its baseline. Where its
        digits are in its box goes by what it says, so this is done again when that changes."""
        cap = QFontMetricsF(self.version.font()).capHeight()
        drop = self._name_drop + round((self._cap - cap) / 2) - self._caps_below_top_of(self.version)
        self.version.setContentsMargins(0, max(0, drop), 0, 0)

    def _caps_below_top(self) -> int:
        return self._caps_below_top_of(self.name)

    @staticmethod
    def _caps_below_top_of(name) -> int:
        """How far under the top of the name's box its capitals start."""
        metrics = QFontMetricsF(name.font(), name)
        return max(0, round(metrics.ascent() - name._trims()[0] - metrics.capHeight()))

    def _dress(self, button: QPushButton, words: str, mark: str, tip: str = '') -> None:
        """A button's words, or its icon where there is room for only that."""
        button.setAccessibleName(words)
        if self._tier == ICONS:
            ink = theme.primary_ink() if button.property('role') == 'primary' else theme.colors().text
            button.setText('')
            button.setIcon(suiteicons.icon(mark, ink, 16))
            button.setIconSize(QSize(16, 16))
            button.setToolTip(tip or words)
        else:
            button.setIcon(QIcon())
            button.setText(words)
            button.setToolTip(tip)

    def _primary(self) -> None:
        if self._state.exe is None:
            self.install_clicked.emit(self.app.name)
        else:
            self.open_clicked.emit(self.app.name)

    def event(self, event):
        result = super().event(event)
        if event.type() == QEvent.DevicePixelRatioChange and getattr(self, '_state', None) is not None:
            self._show_icon(self._state.exe)
        return result

    def _show_icon(self, exe: Path | None) -> None:
        size, ratio = self.icon.width(), self.devicePixelRatioF()
        try:
            key = (exe, exe.stat().st_mtime_ns) if exe else None
        except OSError:
            key = None
        cache_key = (key, size, ratio)
        if cache_key == self._exe and not self.icon.pixmap().isNull():
            return
        self._exe = cache_key
        image = win32.exe_icon(exe, round(size * ratio)) if key else None
        if image is not None:
            pixmap = QPixmap.fromImage(image)
            pixmap.setDevicePixelRatio(ratio)
        else:
            pixmap = catalog_icon(self.app.name, size, ratio)
        self.icon.setPixmap(pixmap)

    def _more_icon(self) -> None:
        try:
            # heavier than the set's stroke: its dots are the whole drawing, as big as the ⋯ was
            self.more.setIcon(suiteicons.icon('more', theme.colors().text, 20, 2.8))
            self.more.setIconSize(QSize(20, 20))
        except RuntimeError:                        # the card is gone
            pass

    def _update_pin(self):
        self.pin_action.setText('Unpin from Home' if self.pinned else 'Pin to Home')

    @property
    def is_checking(self) -> bool:
        """Only the in-progress check has a note without an expiry time."""
        return bool(self._note and not self._note_timer.isActive())

    def show_note(self, note: str, ms: int = 0) -> None:
        """A line under the name for a while (ms; 0 keeps it until the next): a check's outcome."""
        self._note = note
        self._note_timer.stop()
        if note and ms:
            self._note_timer.start(ms)
        if self._state is not None:
            self.show_state(self._state)

    def show_state(self, s: CardState) -> None:
        """The card as the app is now - unchanged, nothing is done (it is asked every 2 s, and
        through an install)."""
        shown = (s, theme.colors().dim.name(), theme.ink(), self._note)
        if shown == self._shown:
            return
        busy = bool(s.busy)
        shape = (s.exe is None, s.running, s.starting, s.update and not busy, s.in_tray and not busy, busy,
                 bool(s.problem), bool(s.version), bool(self._note))     # not an install's progress, which moves all along
        if self._shape is not None and shape != self._shape and self.before_change is not None:
            self.before_change()
        self._shape = shape
        rebuild_menu = self._menu_for != s.installed
        self._menu_for = s.installed
        self._shown = shown
        self._state = s
        self.changed.emit()
        self._show_icon(s.exe)
        self.version.setText(s.version or (s.latest if s.exe is None else ''))     # not here yet: the newest
        self._level_version()
        self.name.setToolTip(self.version.text())     # still there to read where the version is hidden
        c = theme.colors()
        dim = c.dim.name()
        if s.busy:
            words = _BUSY.get(s.busy, s.busy) + '…'
            if s.busy == 'download' and s.total:
                words = f'Downloading {s.latest}…  {s.done / 1e6:.0f} of {s.total / 1e6:.0f} MB'
            line = f'<span style="color:{dim}">{words}</span>'
        else:                                       # running or not: the dot on the icon (the user's wish,
            line = ''                               # 2026-11-02); not installed or a new version: the buttons
        if s.problem and not s.busy:
            line += f'<span style="color:{c.error.name()}">{s.problem}</span>'
        elif self._note and not s.busy:
            line += f'<span style="color:{dim}">{self._note}</span>'
        self.state.setText(line)
        self.state.setVisible(bool(line))
        self.dot.set(None if s.exe is None else 'running' if s.running else 'stopped',
                     'Running' if s.running
                     else 'Not running')

        busy = bool(s.busy)
        self.progress.setVisible(busy)
        self.status.setVisible(bool(line) or busy)
        if busy:
            fraction = s.total > 0 and s.busy in ('download', 'unpack')
            self.progress.setRange(0, 1000 if fraction else 0)
            if fraction:
                self.progress.setValue(int(1000 * s.done / s.total))
        words = 'Install' if s.exe is None else 'Open' if s.running else 'Starting…' if s.starting else 'Start'
        primary = 'primary' if s.exe is None else ''
        if self.open.property('role') != primary:
            self.open.setProperty('role', primary)
            self.open.style().unpolish(self.open)
            self.open.style().polish(self.open)
        self._dress(self.open, words, 'download' if s.exe is None else 'external' if s.running else 'play')
        self.open.setEnabled(not s.starting)
        self.open.setVisible(not busy)
        # 'Update to 0.2.36' didn't fit beside Open and Quit on a laptop's narrower cards, and was cut
        # at both ends: the button says Update, and its tooltip which version
        self._dress(self.update_button, 'Update', 'refresh', f'Update to {s.latest}' if s.latest else '')
        self.update_button.setVisible(s.update and not busy)
        self._dress(self.quit, 'Quit', 'cross')
        self.quit.setVisible(s.in_tray and not busy)
        self._dress(self.cancel, 'Cancel', 'cross')
        self.cancel.setVisible(busy and s.busy in ('wait', 'download', 'unpack', 'quit'))
        self._words = [w for w, on in ((words, not busy), ('Update', s.update and not busy), ('Quit', s.in_tray and not busy),
                                       ('Cancel', busy and s.busy in ('wait', 'download', 'unpack', 'quit'))) if on]
        self.more.setVisible(not busy)

        if not rebuild_menu:
            return
        self.menu.clear()
        self.menu.addAction('Check for updates', lambda: self.check_clicked.emit(self.app.name))
        self.menu.addAction('Manage app', lambda: self.manage_clicked.emit(self.app.name))
        self.pin_action = self.menu.addAction('Pin to Home')
        self.pin_action.triggered.connect(lambda: self.pin_clicked.emit(self.app.name))
        self.menu.addAction('Release notes', lambda: self.page_clicked.emit(self.app.name))
        self.menu.addAction('Locate program…', lambda: self.locate_clicked.emit(self.app.name))
        if s.installed:
            self.menu.addSeparator()
            self.menu.addAction(f'Uninstall {self.app.name}', lambda: self.uninstall_clicked.emit(self.app.name))


class _Morph(QWidget):
    """The cards' change as one movement rather than a jump. Just before the window shows less or
    more of each card, rearranges them or a card's buttons change, what each card shows is pictured,
    and again once the change is laid out. Each card then travels from where it was to where it is:
    its own rounded background drawn by its own style at every size between, and what it showed
    fading into what it shows inside it. The cards themselves come back once it has arrived. Drawn
    over the window, letting the mouse through."""

    def __init__(self, window: QWidget, holder: QWidget, cards: dict, area: QScrollArea):
        super().__init__(window)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.hide()
        self._window, self._holder, self._cards, self._area = window, holder, cards, area
        self._was: dict = {}            # card: (where it was in the window, its picture then)
        self._now: dict = {}            # card: its picture now
        self._t = 1.0
        self._run = None
        self._hidden = None
        self._pending = False

    def capture(self) -> None:
        """Picture the cards as they are, just before a change; the change plays once it is laid out."""
        if self._pending or not self._holder.isVisible() or not theme.motion_on():
            return
        self.finish()
        self._was = {card: (self._where(card), self._contents(card)) for card in self._cards.values()
                     if card.isVisible()}
        if self._was:
            self._pending = True
            QTimer.singleShot(0, self._play)

    def _contents(self, card: QWidget) -> QPixmap:
        """What a card shows, without its background: drawn round its shape as that changes."""
        ratio = card.devicePixelRatioF()
        picture = QPixmap(card.size() * ratio)
        picture.setDevicePixelRatio(ratio)
        picture.fill(Qt.transparent)
        p = QPainter(picture)
        for part in card.findChildren(QWidget, options=Qt.FindDirectChildrenOnly):
            if part.isVisible():
                part.render(p, part.pos(), QRegion(), QWidget.RenderFlag.DrawChildren)
        p.end()
        return picture

    @staticmethod
    def _background(p: QPainter, card: QWidget, shape: QRect) -> None:
        """The card's own background and edge, as its style sheet draws them, at this size."""
        option = QStyleOption()
        option.initFrom(card)
        option.rect = shape
        card.style().drawPrimitive(QStyle.PE_Widget, option, p, card)
        frame = QStyleOptionFrame()
        card.initStyleOption(frame)
        frame.rect = shape
        card.style().drawControl(QStyle.CE_ShapedFrame, frame, p, card)

    def _where(self, card: QWidget) -> QRectF:
        return QRectF(card.mapTo(self._window, QPoint(0, 0)), card.size())

    def _play(self) -> None:
        self._pending = False
        if not self._was or not self._holder.isVisible():
            self._was = {}
            return
        self._now = {card: self._contents(card) for card in self._cards.values() if card.isVisible()}
        self._hidden = QGraphicsOpacityEffect(self._holder)     # the cards themselves, until it arrives
        self._hidden.setOpacity(0.0)
        self._holder.setGraphicsEffect(self._hidden)
        self.setGeometry(self._window.rect())
        self.raise_()
        self.show()
        run = self._run = QVariantAnimation(self)
        run.setDuration(theme.STEADY)
        run.setEasingCurve(QEasingCurve.OutCubic)
        run.setStartValue(0.0)
        run.setEndValue(1.0)
        run.valueChanged.connect(self._step)
        run.finished.connect(self.finish)
        theme.animate(run)

    def _step(self, value) -> None:
        self._t = float(value)
        self.update()

    def finish(self) -> None:
        """Straight to the end: the cards as they are now, nothing over them."""
        run, self._run = self._run, None
        if run is not None:
            try:
                run.finished.disconnect(self.finish)
            except (RuntimeError, TypeError):
                pass
            theme.stop_animation(run)
        if self._hidden is not None:
            if self._holder.graphicsEffect() is self._hidden:
                self._holder.setGraphicsEffect(None)
            self._hidden = None
        self._was, self._now = {}, {}
        self._t = 1.0
        self.hide()

    @staticmethod
    def _crop(p: QPainter, picture: QPixmap, shape: QRectF, size: QRectF) -> None:
        """A picture at its own size, never squashed, cut to the shape it travels as."""
        ratio = picture.devicePixelRatio()
        width, height = min(shape.width(), size.width()), min(shape.height(), size.height())
        p.drawPixmap(QRectF(shape.x(), shape.y(), width, height), picture, QRectF(0, 0, width * ratio, height * ratio))

    def paintEvent(self, event):
        if not self._was and not self._now:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        viewport = self._area.viewport()
        p.setClipRect(QRectF(viewport.mapTo(self._window, QPoint(0, 0)), viewport.size()))
        t = self._t
        for card in list(self._was) + [c for c in self._now if c not in self._was]:
            was, before = self._was.get(card, (None, None))
            now = self._where(card) if card.isVisible() and card in self._now else None   # live, as the window moves
            frm, to = was or now, now or was
            shape = QRect(round(frm.x() + (to.x() - frm.x()) * t), round(frm.y() + (to.y() - frm.y()) * t),
                          round(frm.width() + (to.width() - frm.width()) * t),
                          round(frm.height() + (to.height() - frm.height()) * t))
            # a card coming or going fades as a whole; one that stays keeps its background whole
            p.setOpacity(t if before is None else 1.0 - t if now is None else 1.0)
            self._background(p, card, shape)
            if before is not None:
                p.setOpacity(1.0 - t)
                self._crop(p, before, QRectF(shape), was)
            if now is not None:
                p.setOpacity(t)
                self._crop(p, self._now[card], QRectF(shape), now)
        p.end()


class _CardsArea(QScrollArea):
    """Scroll vertically for narrow windows, long catalogs or extra status text.
    The cards' wrapped labels must not constrain window resizing."""

    relaid = Signal()

    def __init__(self, cards: QWidget):
        super().__init__()
        self.setObjectName('cards')
        self.setWidget(cards)
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        cards.installEventFilter(self)

    def _bar(self) -> int:
        return self.verticalScrollBar().sizeHint().width()

    def sizeHint(self) -> QSize:
        return self.widget().sizeHint() + QSize(self._bar(), 0)     # opens with every card in sight

    def minimumSizeHint(self) -> QSize:
        return QSize(0, 0)                          # the window's own least size sees to this

    def eventFilter(self, obj, event) -> bool:
        if obj is self.widget() and event.type() == QEvent.LayoutRequest:
            self.updateGeometry()
            self.relaid.emit()                      # a card's buttons or status changed
        return False


def locate_start(name: str) -> Path:
    """Where "Find it on this PC" opens: the app's program itself (selected) where Hanami installs it or where it is
    built from source on this PC, else the nearest folder of either that exists, else Documents."""
    app = BY_NAME.get(name)
    if app is None:
        return Path.home() / 'Documents'
    for exe in (installed_exe(app), app.dev_build):
        if exe.is_file():
            return exe
    for exe in (app.dev_build, installed_exe(app)):
        folder = exe.parent
        while folder != folder.parent and folder != Path.home():
            if folder.is_dir():
                return folder
            folder = folder.parent
    return Path.home() / 'Documents'


# What else a settings page is searched for by: words its title doesn't have.
_PAGE_TERMS = {
    'General': 'startup start with windows sign in auto launch background',
    'Edge panel': 'sidebar brightness screen edge shortcuts pins stats panel sensitivity',
    'Appearance': 'light dark theme mode glass transparency colors colours',
    'Sound': 'speaker speakers headphones output audio hotkey shortcut',
    'Noise suppression': 'microphone mic input voice noise reduction cable',
    'Screen text': 'ocr copy scan capture hotkey shortcut',
    'Updates': 'automatic update notifications install notify versions',
    'About': 'help shortcuts github version',
}


class LauncherWindow(QWidget):
    open_app = Signal(str)
    quit_app = Signal(str)
    install_app = Signal(str)
    cancel_install = Signal(str)
    uninstall_app = Signal(str)
    show_page = Signal(str)
    check_app = Signal(str)
    manage_apps = Signal(str)
    update_hanami = Signal()
    check_updates = Signal()
    exe_chosen = Signal(str, str)
    settings_clicked = Signal()
    drop_requested = Signal()
    settings_page_requested = Signal(str)
    output_clicked = Signal(str)        # 'speakers' or 'headphones'

    def __init__(self):
        super().__init__()
        self.setWindowTitle('Hanami')
        self.setWindowIcon(icons.app_icon())
        self.setObjectName('launcher')
        self.setFont(theme.font(10))
        theme.frost(self)
        # In place of the photo Settings has (the user's choice, 2026-12-22): a Somei Yoshino, and its petals falling
        self.blossom = Blossom(self, theme.BLOSSOM, corner=(1, 0), strength=(0.95, 0.62), dims=False, bed=False)
        self.petals = Petals(self)
        self.blossom.covered = self.petals._covered
        self.setMinimumSize(560, 400)
        self.resize(910, 520)
        self._refresh_timer = QTimer(self)
        self._refresh_timer.setSingleShot(True)
        self._refresh_timer.timeout.connect(self._refresh_views)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(_ROOMY_MARGIN, _ROOMY_MARGIN, _ROOMY_MARGIN, _ROOMY_MARGIN)
        layout.setSpacing(16)
        self._tier = FULL
        self._fitting = False
        self._foot = ''
        self._foot_args = ('', '', False, False)
        self._checking = self._current = self._incomplete = False

        top = self.top = QHBoxLayout()
        top.setSpacing(12)
        self.back = button('‹  Back', self.go_back)
        self.back.hide()
        top.addWidget(self.back)
        logo = QLabel()
        logo.setPixmap(icons.render_app_icon(40))
        top.addWidget(logo, 0, Qt.AlignVCenter)
        self.brand = _serif('Hanami', 21)
        top.addWidget(self.brand, 0, Qt.AlignVCenter)
        top.addStretch(1)
        self.search = QLineEdit()
        self.search.setClearButtonEnabled(True)
        self.search.setAcceptDrops(False)
        self.search.setMaximumWidth(390)
        self.search.setMinimumHeight(38)
        self.search.setFont(theme.font(10))
        self.search.setObjectName('search')
        self.search_mark = self.search.addAction(suiteicons.icon('search', theme.soft_text(), 16),
                                                 QLineEdit.LeadingPosition)
        self.search_mark.triggered.connect(self._find)
        self.search.textChanged.connect(self._search)
        self.search.returnPressed.connect(self._open_match)
        top.addWidget(self.search, 8)
        top.addStretch(1)
        QShortcut(QKeySequence('Ctrl+K'), self, activated=self._find)
        QShortcut(QKeySequence('Escape'), self, activated=self.go_back)
        self.sound = SoundToggle()
        self.sound.chosen.connect(self.output_clicked)
        top.addWidget(self.sound, 0, Qt.AlignVCenter)
        self.drop_button = QToolButton()
        self.drop_button.setObjectName('settingsButton')
        self.drop_button.setToolTip('Hanami Drop · Send files and sync clipboard')
        self.drop_button.setAccessibleName('Hanami Drop')
        self.drop_button.setCursor(Qt.PointingHandCursor)
        self.drop_button.setFixedSize(38, 38)
        self.drop_button.clicked.connect(self.drop_requested)
        top.addWidget(self.drop_button, 0, Qt.AlignVCenter)
        self.settings = QToolButton()
        self.settings.setObjectName('settingsButton')
        self._settings_icon()
        theme.on_restyle(self._settings_icon)
        self.settings.setToolTip('Settings')
        self.settings.setAccessibleName('Settings')
        self.settings.setCursor(Qt.PointingHandCursor)
        self.settings.setFixedSize(38, 38)
        self.settings.clicked.connect(self.settings_clicked)
        top.addWidget(self.settings, 0, Qt.AlignVCenter)
        layout.addLayout(top)

        self.pages = QStackedWidget()
        self.pages.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)
        layout.addWidget(self.pages, 1)
        self.catalog = QWidget()
        self.category = 'All'
        library = QVBoxLayout(self.catalog)
        library.setContentsMargins(0, 0, 0, 0)
        library.setSpacing(12)
        filters = QHBoxLayout()
        filters.setSpacing(6)
        self.filters = {}
        for title in ('All', 'Installed', 'Available', 'Updates'):
            choice = button(title, lambda key=title: self.library(key))
            choice.setCheckable(True)
            filters.addWidget(choice)
            self.filters[title] = choice
        filters.addStretch()
        self.manage = button('Manage apps', lambda: self.manage_apps.emit(''))
        filters.addWidget(self.manage)
        library.addLayout(filters)
        self.shortcuts = QListWidget()
        self.shortcuts.setObjectName('shortcuts')
        self.shortcuts.setAccessibleName('Settings and actions')
        self.shortcuts.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.shortcuts.setCursor(Qt.PointingHandCursor)
        self.shortcuts.itemClicked.connect(self._open_shortcut)
        self.shortcuts.installEventFilter(self)
        self.shortcuts.hide()
        self._shortcut_key = None
        self.search.installEventFilter(self)
        library.addWidget(self.shortcuts)
        self.empty = QFrame()
        self.empty.setObjectName('emptySearch')
        self.empty.setMinimumWidth(240)
        empty_row = QVBoxLayout(self.empty)
        empty_row.setContentsMargins(12, 16, 12, 16)
        empty_row.setSpacing(10)
        self.no_results = QLabel()
        self.no_results.setAlignment(Qt.AlignCenter)
        self.no_results.setWordWrap(True)
        self.widen = button('Search all apps', self._widen)
        empty_row.addWidget(self.no_results)
        empty_row.addWidget(self.widen, 0, Qt.AlignCenter)
        library.addWidget(self.empty, 1, Qt.AlignCenter)
        self.empty.hide()
        # A filter that hides matches says so, and offers them.
        self.hidden_matches = QWidget()
        row = QHBoxLayout(self.hidden_matches)
        row.setContentsMargins(4, 0, 0, 0)
        row.setSpacing(12)
        self.hidden_note = QLabel()
        self.hidden_note.setFont(theme.font(10))
        self.hidden_note.setWordWrap(True)
        row.addWidget(self.hidden_note, 1)
        row.addWidget(button('Search all apps', self._find))
        library.addWidget(self.hidden_matches)
        self.hidden_matches.hide()
        holder = QWidget()
        holder.setObjectName('cards')
        stack = QVBoxLayout(holder)
        stack.setContentsMargins(0, 0, 0, 0)
        grid = QGridLayout()
        grid.setSpacing(16)                         # as from the header to the cards: even
        self.cards: dict[str, AppCard] = {}
        for index, app in enumerate(SUITE):
            card = AppCard(app)
            card.open_clicked.connect(self.open_app)
            card.quit_clicked.connect(self.quit_app)
            card.install_clicked.connect(self.install_app)
            card.cancel_clicked.connect(self.cancel_install)
            card.uninstall_clicked.connect(self.uninstall_app)
            card.page_clicked.connect(self.show_page)
            card.locate_clicked.connect(self._locate)
            card.check_clicked.connect(self.check_app)
            card.manage_clicked.connect(self.manage_apps)
            card.changed.connect(self._schedule_refresh)
            card.pin_clicked.connect(lambda name: self.home.pin(name))
            theme.light_up(card, 18)
            self.cards[app.name] = card
            grid.addWidget(card, index // 2, index % 2)
        for column in (0, 1):
            grid.setColumnStretch(column, 1)
        self.grid = grid
        self._columns = 2
        self._arranged = [app.name for app in SUITE]
        stack.addLayout(grid)          # no stretch under it: the rows share the height (_share_rows)
        self._share_rows()
        self.cards_area = _CardsArea(holder)
        self.cards_area.relaid.connect(self._fit)
        library.addWidget(self.cards_area, 1)
        self.search_space = QWidget()
        library.addWidget(self.search_space, 1)
        self.search_space.hide()
        self.catalog_names = list(self._arranged)
        self.home = Home(self)
        self.pages.addWidget(self.home)
        self.pages.addWidget(self.catalog)
        self.previous_page = self.home
        self._saved_search = ''
        self._setting_query = False
        self._return_to = None
        self._compact_size = None
        self._scope_hint()
        self._schedule_refresh()
        self.morph = _Morph(self, holder, self.cards, self.cards_area)
        for card in self.cards.values():
            card.before_change = self.morph.capture

        self.foot = _label('', theme.TYPE['caption'], role='dim')
        self.foot.setTextFormat(Qt.RichText)
        self.foot.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)     # the window may be narrower than its words
        self.foot.linkActivated.connect(self._foot_link)
        layout.addWidget(self.foot)
        theme.restyle(self, self._style)
        self.show_hanami('')

    def _schedule_refresh(self):
        if not self._refresh_timer.isActive():
            self._refresh_timer.start(0)

    def _refresh_views(self):
        self.home.refresh()
        if self.pages.currentWidget() is self.catalog:
            self._filter()

    def arrange(self, names: list[str]) -> None:
        if self.catalog_names != names:
            self.catalog_names = list(names)
            self._schedule_refresh()

    def _scope_hint(self):
        scope = self.category if self.pages.currentWidget() is self.catalog else 'All'
        if scope == 'All':
            caption = 'Search apps, settings and actions'
            hint = caption + '    Ctrl+K' if self.search.width() >= 328 else 'Search    Ctrl+K'
        else:
            caption = 'Search updates' if scope == 'Updates' else f'Search {scope.lower()} apps'
            hint = caption
        self.search.setAccessibleName(caption)
        self.search.setPlaceholderText(hint)
        self.search.setToolTip(caption + '  ·  Ctrl+K searches everywhere')

    def _find(self):
        if self.pages.currentWidget() is self.catalog and self.category != 'All':
            self.library('All')
        self.search.setFocus()
        self.search.selectAll()

    def _widen(self):
        """Out of a search that found nothing: every app is searched, or else the search is cleared."""
        if self.category == 'All':
            self.search.clear()
        self._find()

    def eventFilter(self, watched, event):
        if watched is self.shortcuts and event.type() == QEvent.KeyPress:
            if event.key() in (Qt.Key_Enter, Qt.Key_Return, Qt.Key_Space) and self.shortcuts.currentItem():
                self._open_shortcut(self.shortcuts.currentItem())
                return True
            if event.key() == Qt.Key_Up and self.shortcuts.currentRow() <= 0:
                self.search.setFocus(Qt.BacktabFocusReason)
                return True
            if event.key() == Qt.Key_Down and self.shortcuts.currentRow() == self.shortcuts.count() - 1:
                return self._to_first_card()
        if (watched is self.search and event.type() == QEvent.KeyPress and event.key() == Qt.Key_Down
                and self.pages.currentWidget() is self.catalog):
            if self.shortcuts.isHidden():
                return self._to_first_card()
            self.shortcuts.setFocus(Qt.TabFocusReason)
            self.shortcuts.setCurrentRow(0)
            return True
        return super().eventFilter(watched, event)

    def _to_first_card(self) -> bool:
        """The keyboard goes on from the search, or the settings it found, to the first app found."""
        if self._arranged:
            card = self.cards[self._arranged[0]]
            first = card.cancel if card.open.isHidden() else card.open
            first.setFocus(Qt.TabFocusReason)
            self.cards_area.ensureWidgetVisible(card)
        return True

    def _match_shortcuts(self, query):
        # Keep results stable through background status refreshes and keyboard navigation.
        key = (query, self.category, theme.is_dark())
        if key == self._shortcut_key:
            return
        self._shortcut_key = key
        self.shortcuts.clear()
        if self.category == 'All' and len(query) >= 2:
            from .settings import SettingsWindow
            actions = [('grid', 'Manage apps', 'install remove repair uninstall library'),
                       ('send', 'Hanami Drop', 'hanami drop send files transfer tailscale taildrop clipboard sync'),
                       ('refresh', 'Check for updates', 'check for updates versions download')]
            matches = []
            for mark, title in SettingsWindow.PAGES:
                terms = _PAGE_TERMS.get(title, '')
                matches.append((mark, title, 'Settings', title + ' settings ' + terms))
            for mark, title, terms in actions:
                matches.append((mark, title, 'Action', title + ' ' + terms))
            for mark, title, kind, terms in matches:
                if all(word in terms.casefold() for word in query.split()):
                    item = QListWidgetItem(suiteicons.icon(mark, theme.ink(), 18), f'{kind}  \u00b7  {title}')
                    item.setData(Qt.UserRole, title)
                    item.setSizeHint(QSize(0, 35))
                    self.shortcuts.addItem(item)
        count = self.shortcuts.count()
        self.shortcuts.setVisible(count > 0)
        self.shortcuts.setFixedHeight(10 + min(3, count) * 35)
        if count:
            self.shortcuts.setCurrentRow(0 if not self._arranged or query in ('update', 'updates') else -1)
            self.shortcuts.scrollToTop()

    def _open_shortcut(self, item):
        title = item.data(Qt.UserRole)
        if title == 'Manage apps':
            self.manage_apps.emit('')
        elif title == 'Hanami Drop':
            self.drop_requested.emit()
        elif title == 'Check for updates':
            self.settings_page_requested.emit('Updates')
            if not self._checking:
                self.check_updates.emit()
        else:
            self.settings_page_requested.emit(title)

    def _set_query(self, text):
        # Let the line edit update its clear button without navigating away.
        self._setting_query = True
        try:
            self.search.setText(text)
        finally:
            self._setting_query = False

    def _search(self, text):
        if self._setting_query:
            return
        if text.strip():
            self.library(self.category if self.pages.currentWidget() is self.catalog else 'All')
        elif self.pages.currentWidget() is self.catalog:
            self._filter()

    def _open_match(self):
        if self.search.text().strip():
            self._search(self.search.text())
            scoped = self.category != 'All'
            if self._arranged and self.search.text().strip().casefold() not in ('update', 'updates'):
                self.home.launch(self._arranged[0])
            elif self.shortcuts.count():
                self._open_shortcut(self.shortcuts.item(0))
            elif scoped:
                self._find()

    def _filter(self):
        query = self.search.text().strip().casefold()
        found, hidden = [], 0
        for name in self.catalog_names:
            state = self.cards[name]._state
            if not (query in name.casefold() or query in BY_NAME[name].description.casefold()
                    or (self.category == 'All' and state.update and query in ('updates', 'update'))):
                continue
            if (self.category == 'Installed' and not state.exe or self.category == 'Available' and state.exe
                    or self.category == 'Updates' and not state.update):
                hidden += 1
                continue
            found.append(name)
        if query:
            found.sort(key=lambda n: (not n.casefold().startswith(query), query not in n.casefold()))
        self._arrange_cards(found)
        self._match_shortcuts(query)
        scoped = self.category != 'All'
        self.empty.setVisible(not found and not self.shortcuts.count())
        self.search_space.setVisible(not found and bool(self.shortcuts.count()))
        self.widen.setVisible(scoped or bool(query))
        self.widen.setText('Clear search' if not scoped else 'Search all apps' if query else 'Show all apps')
        if scoped and query:
            message = f'No matches in {self.category}.'
        elif query:
            message = 'No matching apps, settings or actions.'
        elif self.category == 'Updates':
            message = 'No app updates available.'
        else:
            message = 'No apps in this category.'
        self.no_results.setText(message)
        self.hidden_matches.setVisible(bool(query and found and hidden))
        self.hidden_note.setText(f'{hidden} more {"match" if hidden == 1 else "matches"} outside {self.category}.')
        self.cards_area.setVisible(bool(found))
        self._fit()

    def library(self, category='All'):
        self._return_to = None
        self.category = category
        for key, button in self.filters.items():
            button.setChecked(key == category)
        self._page(self.catalog)
        self._scope_hint()
        self._filter()
        self.cards_area.verticalScrollBar().setValue(0)

    def _page(self, widget):
        if self.pages.currentWidget() is not widget:
            self.morph.finish()
            detail = widget not in (self.home, self.catalog)
            if detail and self._compact_size is None:
                self._compact_size = self.size()
            self.setMinimumSize(widget.property('pageMinimum') if detail and widget.property('pageMinimum')
                                else QSize(560, 400))
            if not detail and self._compact_size is not None:
                if self.size() == self._expanded_size:
                    self.resize(self._compact_size)
                self._compact_size = None
            if detail:
                self._expanded_size = self.size()
            self.pages.setCurrentWidget(widget)
        if widget.isHidden():
            widget.show()
        self._scope_hint()
        self.back.setVisible(widget is not self.home)
        self.settings.setVisible(widget.objectName() != 'settings' or widget.property('appManager') is True)
        self._fit()

    def go_home(self):
        self._return_to = None
        self.search.clear()
        self._page(self.home)
        self.layout().setContentsMargins(_ROOMY_MARGIN, _ROOMY_MARGIN, _ROOMY_MARGIN, _ROOMY_MARGIN)
        self._tier = None  # reapply library margins next time
        self.home.refresh()

    def go_back(self):
        if self.pages.currentWidget() is self.home:
            self.close()
        elif self.pages.currentWidget() is self.catalog:
            self.go_home()
        elif self._return_to is not None:
            earlier, self._return_to = self._return_to, None
            self._page(earlier)
            if earlier.property('appManager'):
                self.manage_apps.emit(earlier.name)
        else:
            self._set_query(self._saved_search)
            self._page(self.previous_page)
            self._refresh_views()

    def show_detail(self, widget):
        if self.pages.indexOf(widget) == -1:
            self.pages.addWidget(widget)
        current = self.pages.currentWidget()
        if current in (self.home, self.catalog):
            self.previous_page = current
            self._saved_search = self.search.text()
            self._set_query('')
        elif current is not widget:                 # Settings from an app's page, or the other way: Back returns
            self._return_to = current
        self._page(widget)

    def _arrange_cards(self, names: list[str]) -> None:
        """Keep results in catalog or search order, with no holes between them."""
        if names == self._arranged:
            return
        self.morph.capture()
        self._arranged = list(names)
        self._layout_cards()
        self._fit()

    def _layout_cards(self):
        names = self._arranged
        self.grid.setColumnStretch(1, int(self._columns == 2))
        for card in self.cards.values():
            self.grid.removeWidget(card)
        for index, name in enumerate(names):
            self.grid.addWidget(self.cards[name], *divmod(index, self._columns))
        for name, card in self.cards.items():
            card.setVisible(name in names)
        self._share_rows()

    def _share_rows(self) -> None:
        """Every row of cards an even share of the height, so the cards fill the window rather
        than leaving a band of empty glass under them (the user: "this looks weird")."""
        rows = math.ceil(len(self._arranged) / self._columns)
        for row in range(max(rows, self.grid.rowCount())):
            self.grid.setRowStretch(row, 1 if row < rows else 0)

    # ---------------------------------------------------------------- showing less as it shrinks
    def _rows(self) -> list[list[AppCard]]:
        cards = [self.cards[name] for name in self._arranged]
        return [cards[i:i + self._columns] for i in range(0, len(cards), self._columns)]

    def _fit(self) -> None:
        """How much of each card shows: the most that keeps every card whole in this window. Worked
        out from the window's size alone, so what it chooses can't change what it would choose."""
        if self._fitting or not self.isVisible() or self.pages.currentWidget() is not self.catalog:
            return
        self._fitting = True
        try:
            rows = self._rows()
            cards = [card for row in rows for card in row]
            if not cards:
                return
            minimum = 2 * max(card.least_width(ICONS) for card in cards) + _SLIM_GAP + 2 * _SLIM_MARGIN
            columns = 1 if self.width() < minimum else 2
            if columns != self._columns:
                self._columns = columns
                self._layout_cards()
                rows = self._rows()
            chrome = self.top.sizeHint().height() + self.foot.sizeHint().height() + 80
            if self.shortcuts.isVisible():
                chrome += self.shortcuts.height() + 12
            if self.hidden_matches.isVisible():
                chrome += self.hidden_matches.sizeHint().height() + 12
            tier = WORDS if columns == 1 else ICONS
            for choice in TIERS:
                margin = _SLIM_MARGIN if choice >= LINE else _ROOMY_MARGIN
                gap = _SLIM_GAP if choice >= LINE else _ROOMY_GAP
                width = (self.width() - 2 * margin - gap * (columns - 1)) // columns
                room = self.height() - 2 * margin - chrome
                tall = sum(max(c.height_for(choice, width) for c in row) for row in rows) + gap * (len(rows) - 1)
                if tall <= room and all(c.least_width(choice) <= width for c in cards):
                    tier = choice
                    break
            self._show_tier(tier, cards)
            # Keep a lone search result compact while leaving room for progress and errors.
            height = _NO_LIMIT
            if len(rows) <= 2:
                width = max(1, (self.cards_area.viewport().width() - self.grid.spacing() * (columns - 1)) // columns)
                height = sum(max(178, max(c.height_for(tier, width) for c in row)) for row in rows)
                height += self.grid.spacing() * (len(rows) - 1)
            self.cards_area.widget().setMaximumHeight(height)
            self._show_foot()
        finally:
            self._fitting = False

    def _show_tier(self, tier: int, cards: list) -> None:
        if tier != self._tier:
            self.morph.capture()
        for card in self.cards.values():        # those out of sight too, ready for when they are shown
            card.set_tier(tier)
        if tier == self._tier:
            return
        self._tier = tier
        margin = _SLIM_MARGIN if tier >= LINE else _ROOMY_MARGIN
        self.layout().setContentsMargins(margin, margin, margin, margin)
        self.grid.setSpacing(_SLIM_GAP if tier >= LINE else _ROOMY_GAP)
        self.grid.invalidate()
        self.layout().activate()

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)        # over the glass, under the cards
        painter.setClipRegion(event.region())
        self.blossom.paint(painter, event.region())
        # Keep the branch behind the toolbar subtle without fading the main illustration.
        if event.rect().top() < 98:
            shade = QLinearGradient(0, 0, 0, 98)
            wash = QColor(theme.colors().card)
            wash.setAlpha(170 if theme.glass_on() else 217)
            shade.setColorAt(0, wash)
            shade.setColorAt(0.54, wash)
            wash.setAlpha(0)
            shade.setColorAt(1, wash)
            painter.fillRect(0, 0, self.width(), 98, shade)
        painter.end()
        self.petals.paint(event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.petals.place()
        # At narrow widths the action remains in each card menu.
        self._scope_hint()
        self.manage.setVisible(self.width() >= 650)
        self.brand.setVisible(self.width() >= 680)
        self._fit()
        if self.morph.isVisible():
            self.morph.setGeometry(self.rect())

    def showEvent(self, event):
        super().showEvent(event)
        self._fit()

    def _settings_icon(self) -> None:
        # The theme can change after a test window or a replaced launcher has been destroyed.
        from shiboken6 import isValid
        if not isValid(self.drop_button):
            return
        self.drop_button.setIcon(suiteicons.icon('send', theme.colors().text, 18))
        self.drop_button.setIconSize(QSize(18, 18))
        self.search_mark.setIcon(suiteicons.icon('search', theme.soft_text(), 16))
        self._schedule_refresh()
        self.settings.setIcon(suiteicons.icon('gear', theme.colors().text, 18))
        self.settings.setIconSize(QSize(18, 18))

    def _foot_link(self, link: str) -> None:
        if link == 'update':
            self.update_hanami.emit()
        elif link == 'check':
            self.check_updates.emit()
        else:
            self.show_page.emit('Hanami')

    def show_checking(self, checking: bool, current: bool, incomplete: bool = False) -> None:
        """The footer's own word on looking for updates: under way, or nothing found just now."""
        if (checking, current, incomplete) != (self._checking, self._current, self._incomplete):
            self._incomplete = incomplete
            self._checking, self._current = checking, current
            self.show_hanami(*self._foot_args)

    def show_hanami(self, newer: str, updating: str = '', can_update: bool = False, waiting: bool = False) -> None:
        """The footer: Hanami's version, and a newer one if there is one - to update to here (or,
        run from source, to see on GitHub) - or the one being put in, or else the way to look."""
        self._foot_args = (newer, updating, can_update, waiting)
        name = f'Hanami {__version__}'
        link = f'style="color:{theme.ink()}; text-decoration:none"'
        plain = note = ''
        if updating and waiting:              # put in by itself, waiting for Hanami to be out of use
            plain = f'Restart to update to Hanami {updating}'
            note = f'<a href="update" {link}>{plain}</a>'
        elif updating:
            plain = note = f'Updating to Hanami {updating}…'
        elif newer and can_update:
            plain = f'Update to Hanami {newer}'
            note = f'<a href="update" {link}>{plain}</a>'
        elif newer:
            plain = f'Download Hanami {newer}'
            note = f'<a href="hanami" {link}>{plain}</a>'
        elif self._checking:
            plain = note = 'Checking for updates…'
        elif self._incomplete:
            note = f'Update check incomplete. <a href="check" {link}>Try again</a>'
        elif self._current:
            plain = note = 'Everything is up to date'
        else:
            plain = 'Check for updates'
            note = f'<a href="check" {link}>{plain}</a>'
        apart = '  ·  '
        self._foot = name + (apart + note if note else '')
        self._show_foot()

    def _show_foot(self) -> None:
        words = self._foot
        if self.foot.text() != words:
            self.foot.setText(words)

    def _style(self) -> str:
        c = theme.colors()
        dark = theme.is_dark()
        results = theme.panel_fill()
        glass = ''
        if theme.glass_on():        # see-through, as the library's cards are (the user's wish, 2026-12-28)
            # Text and translucent buttons can sit over the brightest petals or darkest branch.
            results.setAlpha(max(190, results.alpha()))
            # in light mode a little thicker, as dark words there may lie on the flower's dark branch
            tile = theme.css(theme.panel_fill()) if dark else 'rgba(255,255,255,112)'
            hover = 'rgba(255,205,220,46)' if dark else 'rgba(255,228,237,140)'
            glass = theme.glass_buttons() + \
                f'QLineEdit#search {{ placeholder-text-color: {theme.css(theme.soft_text())}; }}'
        else:
            tile = 'rgba(45,39,49,241)' if dark else 'rgba(255,255,255,245)'
            hover = '#563b4a' if dark else '#fff0f5'
        return theme.card_style() + theme.panel_css('QFrame#card', 16) + theme.panel_css('QFrame#notice', 16) + glass + f"""
            QLineEdit#search {{ background: {tile}; border-radius: 17px; padding: 3px 12px; }}
            QPushButton#favorite {{ background: {tile}; border: 1px solid {theme.css(c.border)};
                                    border-radius: 18px; padding: 0; }}
            QPushButton#favorite:hover {{ background: {hover}; border-color: {theme.ink()}; }}
            QPushButton#favorite[keyed="true"] {{ background: {theme.keyed_face()}; }}
            QPushButton#favorite:pressed {{ background: {theme.css(c.chip)}; }}
            QWidget#launcher {{ background: {theme.css(c.card)}; }}
            QScrollArea#cards, QScrollArea#cards > QWidget, QWidget#cards {{ background: transparent; }}
            QToolButton#settingsButton {{ color: {c.text.name()}; padding: 0px; background: {theme.css(c.chip)};
                                         border: 1px solid {theme.css(c.border)}; border-radius: 12px; }}
            QToolButton#settingsButton:hover {{ border-color: {theme.ink()}; background: {hover}; }}
            QToolButton#settingsButton[keyed="true"] {{ background: {theme.keyed_face()}; }}
            QToolButton#settingsButton:pressed {{ background: {theme.ACCENT}; }}
            QPushButton#pageArrow {{ padding: 0px; }}
            QLabel#pageCount {{ background: transparent; }}
            QFrame#emptySearch, QListWidget#shortcuts {{ background: {theme.css(results)}; border-radius: 12px;
                                                      border: 1px solid {theme.css(c.border)}; padding: 4px; }}
            QListWidget#shortcuts::item {{ padding-left: 10px; border-radius: 8px; color: {c.text.name()}; }}
            QListWidget#shortcuts::item:hover {{ background: {hover}; }}
            QListWidget#shortcuts::item:selected {{ background: {theme.ACCENT}; color: {theme.ON_ACCENT}; }}
            QToolButton#moreButton, QToolButton#moreButton:hover {{ border: none; padding: 0px; }}
            QPushButton[slim="true"] {{ padding: 0px; }}
        """

    def _locate(self, name: str, parent=None) -> None:
        path, _ = QFileDialog.getOpenFileName(parent or self, f'Locate {name}', str(locate_start(name)), 'Programs (*.exe)')
        if path:
            self.exe_chosen.emit(name, path)
