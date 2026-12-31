"""Hanami Drop: review the destination and files before any transfer."""
from __future__ import annotations

import threading
from pathlib import Path

from PySide6.QtCore import QEvent, QObject, QSize, Qt, Signal
from PySide6.QtWidgets import (QComboBox, QFileDialog, QHBoxLayout, QLabel, QListWidget, QListWidgetItem,
                               QPushButton, QSizePolicy, QVBoxLayout, QWidget)

from .. import drop
from . import icons, suiteicons, suitesettings as ui, theme, ukon
from .clipbridge import ClipboardBridge
from .suitetoast import ask


class DropTarget(QObject):
    """Use one copy-only drop path on the edge tab, open panel, launcher and dialog."""

    def __init__(self, widget, accept=None, *, edge=None):
        super().__init__(widget)
        self.accept = accept
        self.edge = edge
        widget.setAcceptDrops(True)
        widget.installEventFilter(self)

    def eventFilter(self, widget, event):
        kind = event.type()
        if kind == QEvent.DragLeave:
            self._highlight(widget, False)
            if self.edge:
                self.edge(widget, kind, (), None)
            return False
        if kind not in (QEvent.DragEnter, QEvent.DragMove, QEvent.Drop):
            return False
        if kind == QEvent.Drop:
            self._highlight(widget, False)
        if not event.mimeData().hasUrls():
            if self.edge and kind == QEvent.Drop:
                self.edge(widget, QEvent.DragLeave, (), None)
            return False
        urls = event.mimeData().urls()
        paths = tuple(dict.fromkeys(Path(u.toLocalFile()) for u in urls))
        if (not event.possibleActions() & Qt.CopyAction or any(not u.isLocalFile() or u.host() for u in urls)
                or not drop.local_files(paths)):
            if self.edge and kind == QEvent.Drop:
                self.edge(widget, QEvent.DragLeave, (), None)
            event.ignore()
            return True
        if kind == QEvent.DragEnter:
            self._highlight(widget, True)
        point = widget.mapToGlobal(event.position().toPoint())
        if self.edge:
            accepted = self.edge(widget, kind, paths, point)
        else:
            accepted = kind != QEvent.Drop or self.accept(paths, point)
        if not accepted:
            if kind == QEvent.DragEnter:
                self._highlight(widget, False)
            event.ignore()
            return True
        event.setDropAction(Qt.CopyAction)
        event.accept()
        return True

    @staticmethod
    def _highlight(widget, active):
        widget.setProperty('fileDrag', active)
        widget.update()


def _button(title, clicked):
    button = QPushButton(title)
    button.setCursor(Qt.PointingHandCursor)
    button.clicked.connect(lambda: clicked())
    return button


def blossom(percent, ratio, height):
    art = ukon.drawings('progress')
    frame = round(percent / 100 * (art.clips['open'][1] - 1))
    return ukon.picture('progress', 'open', frame, theme.is_dark(), ratio, height / art.height)


def find_devices(callback, *, include_offline=False):
    def find():
        try:
            local, peers = drop.devices(include_offline=include_offline)
            result = local, peers, ''
        except drop.Unavailable as error:
            result = None, [], str(error)
        except Exception:
            result = None, [], 'Could not read devices. Check Tailscale and refresh.'
        callback(*result)

    threading.Thread(target=find, name='hanami-devices', daemon=True).start()


class DropWindow(QWidget):
    _found = Signal(object, object, str)
    _sent = Signal(int)
    _meter = Signal(int)
    _finished = Signal(str)
    direct_progress = Signal(int, str, bool)
    activity = Signal()
    notice = Signal(str)

    def __init__(self):
        super().__init__()
        self.setObjectName('settings')
        self.setWindowTitle('Hanami Drop')
        self.setWindowIcon(icons.app_icon())
        self.resize(542, 596)
        self.setMinimumSize(420, 360)
        theme.frost(self)
        theme.closes_on_escape(self)
        theme.restyle(self, self._style)
        self.paths = ()
        self.active_paths = ()
        self.destination = None
        self.direct = False
        self.sync_state = 'off'
        self.local = self.cancel = self.burst = self._delivery = None
        self.done = 0
        self.bridge = ClipboardBridge(self)
        self.bridge.changed.connect(self._sync_state)
        self._found.connect(self._show_devices, Qt.QueuedConnection)
        self._sent.connect(self._progress, Qt.QueuedConnection)
        self._meter.connect(self._percent, Qt.QueuedConnection)
        self._finished.connect(self._finish, Qt.QueuedConnection)
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        body = QWidget()
        root.addWidget(ui.scrolled(body))
        layout = QVBoxLayout(body)
        layout.setSpacing(16)
        layout.setContentsMargins(22, 20, 22, 20)
        title = QHBoxLayout()
        logo = QLabel()
        logo.setPixmap(icons.render_app_icon(32))
        title.addWidget(logo)
        title.addSpacing(4)
        heading = ui.label('Hanami Drop', 18)
        heading.setFont(theme.serif(18))
        title.addWidget(heading)
        title.addStretch()
        self.refresh = _button('Refresh', self.discover)
        self.refresh.setAccessibleName('Refresh devices')
        title.addWidget(self.refresh)
        layout.addLayout(title)
        self.devices = QComboBox()
        self.devices.setAccessibleName('Destination device')
        self.devices.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.devices.setMinimumHeight(36)
        self.devices.setPlaceholderText('Choose a device')
        self.devices.currentIndexChanged.connect(self._controls)
        layout.addWidget(self.devices)
        self.network = ui.note('')
        layout.addWidget(self.network)
        section, box = ui.section('Send files')
        layout.addWidget(section)
        self.tip = ui.note('')
        box.addWidget(self.tip)
        self.files = QListWidget()
        self.files.setObjectName('list')
        self.files.setSpacing(2)
        self.files.setAccessibleName('Files to send')
        self.files.setFixedHeight(88)
        self.files.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.files.setTextElideMode(Qt.ElideMiddle)
        self.files.hide()
        box.addWidget(self.files)
        controls = QHBoxLayout()
        self.choose = _button('Choose files…', self._choose)
        self.clear = _button('Clear', self._clear)
        self.send = _button('Send files', self._send)
        self.send.setProperty('role', 'primary')
        controls.addWidget(self.choose)
        controls.addWidget(self.clear)
        controls.addStretch()
        controls.addWidget(self.send)
        box.addLayout(controls)
        self.status = ui.note('')
        self.status.setTextFormat(Qt.PlainText)
        self.status.hide()
        transfer = QHBoxLayout()
        self.flower = QLabel()
        self.flower.hide()
        transfer.addWidget(self.flower)
        transfer.addWidget(self.status, 1)
        box.addLayout(transfer)
        section, box = ui.section('Clipboard sync')
        layout.addWidget(section)
        self.sync_note = ui.note('')
        self.sync_note.setTextFormat(Qt.PlainText)
        box.addWidget(self.sync_note)
        row, self.images = ui.switch('Include images', 'Turn on for both PCs to share screenshots.', False)
        box.addWidget(row)
        self.sync = _button('Start sync', self._toggle_sync)
        box.addWidget(self.sync, 0, Qt.AlignLeft)
        layout.addStretch()
        self._controls()
        self._target = DropTarget(self, self.present)

    @staticmethod
    def _style():
        ink = theme.colors().text.name()
        return ui.style() + theme.glass_buttons() + f"""
            QComboBox, QListWidget#list {{ color: {ink}; }}
            QComboBox:disabled {{ color: {theme.colors().dim.name()}; }}
        """

    @property
    def busy(self):
        return self.cancel is not None

    def present(self, paths=(), point=None):
        self.showNormal()
        self.raise_()
        self.activateWindow()
        if paths:
            if self.busy:
                self._message('Wait for the current transfer or cancel it before adding files.')
                return False
            self._set_files(tuple(dict.fromkeys((*self.paths, *paths))))
            self._throw(point)
        if not self.busy and (not self.local or not paths):
            self.discover()
        return True

    def _throw(self, point):
        if point is not None and theme.motion_on() and not theme.quiet_now():
            if self.burst is None:
                from .burst import PetalBurst
                self.burst = PetalBurst()
            self.burst.throw(point)

    def discover(self):
        if not self.refresh.isEnabled() or self.busy:
            return
        self.refresh.setEnabled(False)
        self._controls()
        self.network.setText('Looking for your devices on Tailscale…')
        self.network.show()

        find_devices(self._found.emit, include_offline=True)

    def _show_devices(self, local, peers, problem):
        selected = self.devices.currentData()
        self.local = local
        self.devices.blockSignals(True)
        self.devices.clear()
        index = -1
        for peer in peers:
            if peer == selected and peer.online:
                index = self.devices.count()
            mark = 'window' if peer.system == 'Windows' else 'globe'
            self.devices.addItem(suiteicons.icon(mark, theme.ink(), 16), peer.label, peer)
            if not peer.online:
                self.devices.model().item(self.devices.count() - 1).setEnabled(False)
        self._device_status()
        self.devices.setCurrentIndex(index)
        self.devices.blockSignals(False)
        if not problem and not any(p.online for p in peers):
            problem = 'No other devices are online. Connect another device to your Tailscale account.'
        self.network.setText(problem)
        self.network.setVisible(bool(problem))
        self.refresh.setEnabled(True)
        self._controls()

    def _device_status(self):
        session = self.bridge.session
        for index in range(self.devices.count()):
            peer = self.devices.itemData(index)
            status = 'Online' if peer.online else 'Offline'
            if session and session.peer.id == peer.id:
                if self.sync_state == 'connected':
                    status = 'Syncing'
                elif peer.online:
                    status = 'Waiting for sync'
            self.devices.setItemText(index, f'{peer.name} · {status} · {peer.system} · {peer.address}')

    def _controls(self):
        peer = self.devices.currentData()
        available = bool(self.refresh.isEnabled() and peer and peer.online)
        self.devices.setEnabled(not self.busy and self.refresh.isEnabled() and self.devices.count() > 0)
        self.refresh.setVisible(not self.busy)
        self.send.setText('Cancel transfer' if self.busy else 'Send files')
        self.send.setEnabled(not self.cancel.is_set() if self.busy else bool(self.paths and available and peer.files))
        self.choose.setEnabled(not self.busy)
        self.clear.setVisible(bool(self.paths))
        self.clear.setEnabled(not self.busy)
        self.tip.setVisible(not self.paths or bool(peer and not peer.files))
        self.tip.setText('Enable Taildrop on your network to send files to this device.' if peer and not peer.files
                         else 'Drop files here to review them. Drop on a device at the screen edge to send immediately.')
        self.images.setEnabled(not self.bridge.session and bool(available and peer.system == 'Windows'))
        if not self.bridge.session:
            self.sync.setEnabled(available and peer.system == 'Windows')
            self.sync_note.setText('Start sync on both PCs to share copied text. Sync ends when you quit Hanami.'
                                   if peer and peer.system == 'Windows' else
                                   'Choose a Windows PC to share copied text. Both PCs need Hanami.')

    def _set_files(self, paths):
        self.paths = paths
        self.files.clear()
        for path in paths:
            item = QListWidgetItem(suiteicons.icon('file', theme.ink(), 16), path.name)
            item.setSizeHint(QSize(0, 29))
            item.setToolTip(str(path))
            self.files.addItem(item)
        self.files.setVisible(bool(paths))
        self.flower.hide()
        self._message('')
        self._controls()

    def _choose(self):
        names, _ = QFileDialog.getOpenFileNames(self, 'Choose files to send')
        if names:
            self._set_files(tuple(dict.fromkeys((*self.paths, *map(Path, names)))))

    def _clear(self):
        self._set_files(())

    def _message(self, text):
        self.status.setText(text)
        self.status.setVisible(bool(text))

    def _send(self):
        if self.busy:
            self.cancel.set()
            self.send.setEnabled(False)
            self._message('Cancelling the transfer…')
            return
        if not self.send.isEnabled():
            return
        self._begin(self.paths, self.devices.currentData())

    def send_direct(self, paths, peer, point):
        if self.busy or not paths or not peer.online or not peer.files:
            return False
        self._begin(paths, peer, direct=True)
        self._throw(point)
        return True

    def _begin(self, paths, peer, direct=False):
        self.active_paths, self.destination, self.direct = paths, peer, direct
        self.cancel = cancel = threading.Event()
        self.done = 0
        self._controls()
        self._percent(0)
        self.activity.emit()

        def deliver():
            try:
                drop.send_files(paths, peer, cancel, self._sent.emit, self._meter.emit)
                self._finished.emit('')
            except drop.Unavailable as error:
                self._finished.emit(str(error))
            except Exception:
                self._finished.emit('Could not send the files. Check Tailscale and try again.')

        self._delivery = threading.Thread(target=deliver, name='hanami-taildrop', daemon=True)
        self._delivery.start()

    def _progress(self, count):
        self.done = count

    def _percent(self, percent):
        count = len(self.active_paths)
        if not self.busy or self.cancel.is_set():
            return
        text = f'Sending {min(count, self.done + 1)} of {count} to {self.destination.name}'
        if self.direct:
            self.direct_progress.emit(percent, text, False)
        if self.isVisible() or not self.direct:
            self.flower.setPixmap(blossom(percent, self.devicePixelRatioF(), 46))
            self.flower.show()
        self._message(f'{text} · {percent}%')

    def _finish(self, error):
        remaining = self.active_paths[self.done:]
        name = self.destination.name
        self.cancel = None
        self.active_paths, self.destination = (), None
        self.flower.hide()
        if self.direct:
            self._controls()
        else:
            self._set_files(remaining)
        if remaining:
            self._message(error or ('Transfer cancelled.' if self.direct else
                                    'Transfer cancelled. Unsent files are still selected.'))
        else:
            noun = 'file' if self.done == 1 else 'files'
            self._message(f'Sent {self.done} {noun} to {name}.')
        if self.direct:
            self.direct_progress.emit(-1 if remaining else 100, self.status.text(), True)
            self.direct = False
        elif not self.isVisible():
            self.notice.emit('Open Hanami Drop to review unsent files.' if remaining else 'Files sent.')
        self.activity.emit()

    def _toggle_sync(self):
        if self.bridge.session:
            self.bridge.stop()
            return
        peer = self.devices.currentData()
        if not self.sync.isEnabled() or not peer or not self.local:
            return
        images = self.images.isChecked()
        media = 'text and images' if images else 'text'
        if ask(self, f'Sync {media} with {peer.name}?',
               f'New {media} will replace the clipboard on the other PC, even with this window closed. '
               'Unmarked passwords can sync. Stop sync before copying private information.',
               'Start sync') and self.devices.currentData() == peer:
            self.bridge.start(self.local, peer, images)
            self._sync_state('waiting')

    def _sync_state(self, state):
        session = self.bridge.session
        self.sync_state = state
        if not session:
            self.images.setChecked(False)
        self._device_status()
        self.sync.setText('Stop sync' if session else 'Start sync')
        self._controls()
        if session:
            self.sync.setEnabled(True)
            if state == 'connected':
                media = 'text and images' if session.images else 'text only'
                self.sync_note.setText(f'Syncing {media} with {session.peer.name}. Sync stays on when you close this window.')
            else:
                self.sync_note.setText(f'Waiting for {session.peer.name}. Open Hanami Drop there and start sync with {session.local.name}.')
        elif state != 'off':
            self.sync_note.setText(state)
        self.activity.emit()

    def shutdown(self):
        if self.cancel:
            self.cancel.set()
            if self._delivery:
                self._delivery.join(1)  # Give the transfer worker time to stop its Taildrop child.
        self.bridge.stop()
        if self.burst:
            self.burst.stop()

    def closeEvent(self, event):
        if not self.busy:
            self._clear()
        super().closeEvent(event)
