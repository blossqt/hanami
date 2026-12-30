"""A bounded launcher. The library owns discovery and the full catalog."""
from PySide6.QtCore import QEvent, Qt, Signal
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (QApplication, QFrame, QHBoxLayout, QLabel, QMenu, QPushButton,
                               QVBoxLayout, QWidget)

from . import suiteicons, theme
from ..catalog import BY_NAME
from ..releases import RATE_LIMITED, UNREACHED

# Keep first-launch tiles useful even when a full app description cannot fit.
_PURPOSE = {
    'Keytap': 'Fill logins',
    'Dropshift': 'Convert files',
    'Grabbit': 'Download media',
    'Homework Hub': 'Track assignments',
    'Keyglow': 'Control lighting',
    'Dockline': 'Customize the dock',
}


def _progress(state):
    """How far a download is. The steps after it have no share of their own to show."""
    if state.busy == 'download' and state.total > 0:
        return f'{max(0, min(100, state.done * 100 // state.total))}%'
    return ''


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
        if state.busy:
            from .launcher import _BUSY
            words = 'Waiting to close' if state.busy == 'quit' else _BUSY.get(state.busy, 'Working')
            words = (words + ' ' + _progress(state)).strip()
            description = words + '. View progress.'
        elif state.starting:
            words = description = 'Starting…'
        elif not state.exe:
            words = _PURPOSE.get(self.name, BY_NAME[self.name].description)
            description = BY_NAME[self.name].description + ' View details.'
        else:
            words = 'Running' if state.running else 'Start'
            description = 'Running. Open app.' if state.running else 'Start app.'
            if state.update and not state.problem:
                description += ' Update available.'
        running = state.running and not state.busy and not state.starting
        caption = ('●  ' if running else '') + words
        self.status.setText(self.status.fontMetrics().elidedText(caption, Qt.ElideRight, self.width() - 10))
        ink = theme.running_ink() if running else theme.css(theme.soft_text())
        if self.status.styleSheet() != 'color: ' + ink:
            self.status.setStyleSheet('color: ' + ink)
        self.setAccessibleDescription(description)
        self.setToolTip(self.name + '  ·  ' + description)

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
        self._tab_order = []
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
        self.previous = button('', lambda: self.page(-1))
        self.next_page = button('', lambda: self.page(1))
        self.page_count = QLabel()
        self.page_count.setObjectName('pageCount')
        self.page_count.setAlignment(Qt.AlignCenter)
        self.page_count.setFont(theme.font(10))
        for b, label in ((self.previous, 'Previous page'), (self.next_page, 'Next page')):
            b.setObjectName('pageArrow')
            b.setFixedSize(32, 32)
            b.setAccessibleName(label)
            b.setToolTip(label)
        heading.addWidget(self.previous)
        heading.addWidget(self.page_count)
        heading.addWidget(self.next_page)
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
        # Leftover height belongs below the group, not between the tiles
        # and their status. Let the grid take whatever fits first.
        column.addStretch(0)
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
        # On first launch, give six descriptions two balanced rows where
        # there is room. Compact displays still use every available column.
        discover_rows = self.discover and len(self.names) > 3
        overflow = len(self.names) > columns or discover_rows
        limit = 358 if overflow else 180
        if self.grid.maximumHeight() != limit:
            self.grid.setMaximumHeight(limit)
        rows = 2 if h >= 252 and overflow else 1
        if rows == 2 and len(self.names) <= columns * 2:
            columns = (len(self.names) + 1) // 2
        self.capacity = columns * rows
        self.offset = max(0, min(self.offset, len(self.names) - 1) // self.capacity * self.capacity)
        pages = (len(self.names) + self.capacity - 1) // self.capacity
        for widget in (self.previous, self.page_count, self.next_page):
            widget.setVisible(pages > 1)
        if pages > 1:
            self.page_count.setText(f'{self.offset // self.capacity + 1} of {pages}')
        self.previous.setEnabled(self.offset > 0)
        self.next_page.setEnabled(self.offset + self.capacity < len(self.names))
        shown = self.names[self.offset:self.offset + self.capacity]
        columns = min(columns, max(1, len(self.names)))
        width = min(280, (w + gap) // columns - gap)
        height = min(180, (h + gap) // rows - gap)
        self.empty.setGeometry(self.grid.rect())
        self.empty.setVisible(not shown)
        for name, tile in self.tiles.items():
            if name not in shown:
                tile.hide()
        for index, name in enumerate(shown):
            tile = self.tiles[name]
            y, x = divmod(index, columns)
            tile.setGeometry(x * (width + gap), y * (height + gap), width, height)
            tile.display(self.launcher.cards[name]._state, min(64, max(24, height - 74)))
            tile.show()
        if shown != self._tab_order:
            # Keyboard traversal follows the visible order after drag or pinning.
            previous = self.all_apps
            for name in shown:
                QWidget.setTabOrder(previous, self.tiles[name])
                previous = self.tiles[name]
            self._tab_order = shown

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
        self.notice.setVisible(bool(work or problems or updates))
        color = theme.ink()
        text = theme.colors().text
        self.all_apps.setIcon(suiteicons.icon('grid', text, 16))
        self.previous.setIcon(suiteicons.icon('back', text, 16))
        self.next_page.setIcon(suiteicons.icon('next', text, 16))
        self.notice_action = None
        if not (work or problems or updates):
            return

        name = (work or problems or updates)[0]
        state = states[name]
        self.notice_action = lambda: w.manage_apps.emit(name)
        icon = 'refresh'
        retrying = not work and bool(problems) and state.check_failed and w.cards[name].is_checking
        self.action.setEnabled(not retrying)
        if work:
            from .launcher import _BUSY
            title = name + '  ·  ' + _BUSY.get(state.busy, 'Installing')
            progress = _progress(state)
            if progress:
                detail = f'{progress} complete.'
            elif state.busy == 'quit':
                detail = f'Close {name} to finish.'
            else:
                detail = ''
            action = 'View progress'
        elif retrying:
            title = f'Checking for {name} updates…'
            detail = ''
            action = 'Retry'
        elif problems:
            # Never put exception text, file paths, or server responses on Home.
            icon = 'error'
            color = theme.colors().error
            if state.check_failed:
                title = (f'Could not check for {name} updates.' if state.exe else
                         f'Could not find the latest version of {name}.')
                # Only a cause that is known: a failed check is not always the connection.
                detail = (state.problem if state.problem in (UNREACHED, RATE_LIMITED) else
                          'The app is still running.' if state.running else
                          'GitHub did not answer as expected. Try again later.')
                action = 'Retry'
                self.notice_action = lambda: w.check_app.emit(name)
            else:
                title = f'Could not finish making changes to {name}.'
                detail = 'Review the details before trying again.'
                action = 'Review'
        elif len(updates) == 1:
            title = name + ' has an update'
            # Updating closes an app in Hanami's tray menu itself; one outside it has to be closed first.
            detail = (f'Hanami closes {name} to update it, then starts it again.' if state.in_tray else
                      f'Close {name} before updating.' if state.running else
                      f'Version {state.latest} is ready to install.')
            action = 'Update'
            self.notice_action = lambda: w.install_app.emit(name)
        else:
            title, detail, action = f'{len(updates)} updates available', 'Choose which apps to update.', 'Review'
            self.notice_action = lambda: w.library('Updates')
        self.mark.setPixmap(suiteicons.pixmap(icon, color, 22))
        self.headline.setText(title)
        self.detail.setText(detail)
        self.detail.setVisible(bool(detail))
        self.action.setText(action)
        self.action.setAccessibleDescription(f'{title} {detail}'.strip())
