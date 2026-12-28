"""A bounded launcher. The library owns discovery and the full catalog."""
from PySide6.QtCore import QEvent, Qt, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (QApplication, QFrame, QHBoxLayout, QLabel, QMenu, QPushButton,
                               QVBoxLayout, QWidget)

from . import suiteicons, theme


def button(words, action):
    b = QPushButton(words)
    b.setCursor(Qt.PointingHandCursor)
    b.clicked.connect(lambda: action())
    return b


class Tile(QPushButton):
    def __init__(self, home, name):
        super().__init__(home.grid)
        self.home, self.name = home, name
        self.setObjectName('favorite')
        self.setCursor(Qt.PointingHandCursor)
        self.setAccessibleName(name)
        self.clicked.connect(lambda: home.launch(name))
        self.origin = self.target = None
        self.dragging = False
        column = QVBoxLayout(self)
        column.setContentsMargins(3, 8, 3, 8)
        column.setSpacing(3)
        self.icon, self.caption, self.status = QLabel(), QLabel(name), QLabel()
        self.caption.setFont(theme.font(10.5, QFont.DemiBold))
        self.status.setFont(theme.font(9))
        column.addStretch()
        for label in (self.icon, self.caption, self.status):
            label.setAttribute(Qt.WA_TransparentForMouseEvents)
            label.setAlignment(Qt.AlignCenter)
            column.addWidget(label)
        column.addStretch()

    def display(self, state, size):
        from .launcher import catalog_icon
        self.icon.setPixmap(catalog_icon(self.name, size, self.devicePixelRatioF()))
        self.caption.setText(self.caption.fontMetrics().elidedText(self.name, Qt.ElideRight, self.width() - 8))
        words = ('Working…' if state.busy else 'Starting…' if state.starting else
                 'View app' if not state.exe else 'Running' if state.running else 'Start')
        self.status.setText(('●  ' if words == 'Running' else '') + words)
        self.status.setStyleSheet('color: ' + (('#89dcb2' if theme.is_dark() else '#216e4d')
                                  if words == 'Running' else theme.colors().dim.name()))
        self.setAccessibleDescription(words)
        self.setToolTip(self.name + '  ·  ' + words)

    def contextMenuEvent(self, event):
        self.home.menu(self.name, event.globalPos())
        event.accept()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.origin = event.position().toPoint()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if not self.home.discover and self.origin is not None and (self.dragging or
                (event.position().toPoint() - self.origin).manhattanLength() >= QApplication.startDragDistance()):
            self.dragging = True
            self.setDown(False)
            self.setCursor(Qt.ClosedHandCursor)
            pos = self.mapToParent(event.position().toPoint())
            target = next((t for t in self.home.tiles.values() if t.isVisible() and t.geometry().contains(pos)), None)
            if self.target is not target:
                if self.target:
                    self.target.setDown(False)
                self.target = target
            if target:
                target.setDown(True)
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.origin = None
            if self.dragging:
                self.dragging = False
                self.setDown(False)
                self.setCursor(Qt.PointingHandCursor)
                target, self.target = self.target, None
                if target:
                    target.setDown(False)
                    self.home.move_pin(self.name, target.name)
                return
        super().mouseReleaseEvent(event)


class Home(QWidget):
    pins_changed = Signal(list)

    def __init__(self, launcher):
        super().__init__()
        self.launcher = launcher
        self.custom = None
        self.discover = False
        self.capacity = 1
        self.names = []
        self.offset = 0
        self.notice_action = None
        self.setObjectName('home')
        column = QVBoxLayout(self)
        column.setContentsMargins(4, 6, 4, 6)
        column.setSpacing(16)
        heading = QHBoxLayout()
        self.title = QLabel('Pinned')
        self.title.setFont(theme.serif(17))
        heading.addWidget(self.title, 1)
        self.previous = button('‹', lambda: self.page(-1))
        self.next_page = button('›', lambda: self.page(1))
        for b, label in ((self.previous, 'Previous pins'), (self.next_page, 'Next pins')):
            b.setAccessibleName(label)
            b.setToolTip(label)
            heading.addWidget(b)
        all_apps = button('All apps', launcher.library)
        heading.addWidget(all_apps)
        self.all_apps = all_apps
        column.addLayout(heading)
        self.grid = QWidget()
        column.addWidget(self.grid, 1)
        self.tiles = {name: Tile(self, name) for name in launcher.cards}
        self.empty = QLabel('Pin apps from the library to open them here.', self.grid)
        self.empty.setAlignment(Qt.AlignCenter)
        self.empty.setWordWrap(True)
        self.notice = QFrame()
        self.notice.setObjectName('notice')
        row = QHBoxLayout(self.notice)
        row.setContentsMargins(18, 12, 16, 12)
        row.setSpacing(14)
        self.mark = QLabel()
        row.addWidget(self.mark)
        words = QVBoxLayout()
        words.setSpacing(3)
        self.headline, self.detail = QLabel(), QLabel()
        self.headline.setFont(theme.font(10.5, QFont.DemiBold))
        self.detail.setProperty('role', 'dim')
        for label in (self.headline, self.detail):
            label.setTextFormat(Qt.PlainText)
            label.setWordWrap(True)
            words.addWidget(label)
        row.addLayout(words, 1)
        self.action = button('', lambda: self.notice_action and self.notice_action())
        self.action.setProperty('role', 'primary')
        row.addWidget(self.action)
        column.addWidget(self.notice)
        self.grid.installEventFilter(self)

    def eventFilter(self, obj, event):
        if obj is self.grid and event.type() == QEvent.Resize:
            self.arrange()
        return False

    def page(self, direction):
        self.offset += direction * self.capacity
        self.arrange()

    def arrange(self):
        w, h = self.grid.width(), self.grid.height()
        if w <= 0 or h <= 0:
            return
        gap = 14
        columns = min(6, max(1, (w + gap) // 140))
        rows = 2 if h >= 252 and len(self.names) > columns else 1
        if rows == 2 and len(self.names) <= columns * 2:
            columns = (len(self.names) + 1) // 2
        self.capacity = columns * rows
        self.offset = max(0, min(self.offset, len(self.names) - 1) // self.capacity * self.capacity)
        self.previous.setVisible(len(self.names) > self.capacity)
        self.next_page.setVisible(len(self.names) > self.capacity)
        self.previous.setEnabled(self.offset > 0)
        self.next_page.setEnabled(self.offset + self.capacity < len(self.names))
        shown = self.names[self.offset:self.offset + self.capacity]
        columns = min(columns, max(1, len(shown)))
        width = min(200, (w + gap) // columns - gap)
        height = min(172, (h + gap) // rows - gap)
        self.empty.setGeometry(self.grid.rect())
        self.empty.setVisible(not shown)
        for name, tile in self.tiles.items():
            if name not in shown:
                tile.hide()
                continue
            y, x = divmod(shown.index(name), columns)
            tile.setGeometry(x * (width + gap), y * (height + gap), width, height)
            tile.display(self.launcher.cards[name]._state, min(62, max(28, height - 76)))
            tile.show()

    def pin(self, name):
        names = [] if self.discover else list(self.names)
        if name in names:
            names.remove(name)
        else:
            names.append(name)
        self.save(names)

    def save(self, names):
        self.custom = names
        self.refresh()
        self.pins_changed.emit(names)

    def move_pin(self, name, target):
        names = list(self.names)
        if name == target or name not in names or target not in names:
            return
        index = names.index(target)
        names.remove(name)
        names.insert(index, name)
        self.save(names)

    def launch(self, name):
        state = self.launcher.cards[name]._state
        if not state.exe or state.busy:
            self.launcher.manage_apps.emit(name)
        elif not state.starting:
            self.launcher.open_app.emit(name)

    def menu(self, name, pos):
        w = self.launcher
        s = w.cards[name]._state
        menu = QMenu(self)
        if s.exe and not s.busy:
            menu.addAction('Open' if s.running else 'Start', lambda: self.launch(name))
            if s.in_tray:
                menu.addAction('Quit', lambda: w.quit_app.emit(name))
            if s.update:
                menu.addAction('Update', lambda: w.install_app.emit(name))
        menu.addAction('Manage app', lambda: w.manage_apps.emit(name))
        menu.addSeparator()
        if name in self.names and not self.discover:
            i = self.names.index(name)
            if i:
                menu.addAction('Move to front', lambda: self.move_pin(name, self.names[0]))
            menu.addAction('Unpin from Home', lambda: self.pin(name))
        else:
            menu.addAction('Pin to Home', lambda: self.pin(name))
        menu.exec(pos)
        menu.deleteLater()

    def refresh(self):
        w = self.launcher
        states = {n: w.cards[n]._state for n in w.catalog_names}
        here = [n for n, s in states.items() if s.exe]
        self.names = (here[:6] if self.custom is None else [n for n in self.custom if n in states])
        discover = not here and self.custom is None
        self.discover = discover
        self.title.setText('Discover apps' if discover else 'Pinned')
        if discover:
            self.names = list(states)[:6]
        for name, card in w.cards.items():
            card.pinned = name in self.names and not discover
        self.arrange()
        problems = [n for n, s in states.items() if s.problem and not s.busy]
        updates = [n for n, s in states.items() if s.update and not s.busy]
        work = [n for n, s in states.items() if s.busy]
        self.notice.setVisible(bool(work or problems or updates or discover))
        color = theme.ink()
        self.all_apps.setIcon(suiteicons.icon('grid', theme.colors().text, 16))
        if discover and not (work or problems or updates):
            self.mark.setPixmap(suiteicons.pixmap('grid', color, 22))
            self.headline.setText('Choose your first app')
            self.detail.setText('Select an app to see what it does and install it.')
            self.action.setText('Browse apps')
            self.notice_action = w.library
        elif work or problems or updates:
            name = (work or problems or updates)[0]
            state = states[name]
            self.notice_action = lambda: w.manage_apps.emit(name)
            if work:
                from .launcher import _BUSY
                title = _BUSY.get(state.busy, 'Installing') + '  ·  ' + name
                detail = f'{state.done / state.total:.0%} complete' if state.total else 'In progress…'
                action = 'View progress'
            elif problems:
                title, detail, action = name + ' needs attention', 'Review the issue and try again.', 'Review'
            elif len(updates) == 1:
                title, detail, action = name + ' has an update', f'Version {state.latest} is ready to install.', 'Update'
                self.notice_action = lambda: w.install_app.emit(name)
            else:
                title, detail, action = f'{len(updates)} updates available', 'Choose which apps to update.', 'Review'
                self.notice_action = lambda: w.library('Updates')
            self.mark.setPixmap(suiteicons.pixmap('refresh', color, 22))
            self.headline.setText(title)
            self.detail.setText(detail)
            self.action.setText(action)
