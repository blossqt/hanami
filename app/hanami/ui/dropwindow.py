"""Hanami Drop: review the destination and files before any transfer."""
from __future__ import annotations

import threading
import time
from pathlib import Path

from PySide6.QtCore import QEvent, QObject, QSize, Qt, Signal
from PySide6.QtGui import QColor, QLinearGradient, QPainter
from PySide6.QtWidgets import (QComboBox, QFileDialog, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
                               QPushButton, QSizePolicy, QVBoxLayout, QWidget)

from .. import drop, feel
from . import icons, suiteicons, suitesettings as ui, theme, ukon
from .clipbridge import ClipboardBridge
from .dropstyle import DeviceButton
from .suitebloom import Blossom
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
        if isinstance(widget, DropWindow):
            widget.empty.setProperty('dragging', active)
            widget.empty.style().unpolish(widget.empty)
            widget.empty.style().polish(widget.empty)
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
    _sent = Signal(object, int)
    _meter = Signal(object, int)
    _finished = Signal(object, str)
    transfer_progress = Signal(int, str, bool)
    activity = Signal()
    notice = Signal(str)

    def __init__(self):
        super().__init__()
        self.setObjectName('settings')
        self.setWindowTitle('Hanami Drop')
        self.setWindowIcon(icons.app_icon())
        self.resize(588, 668)
        self.setMinimumSize(420, 360)
        theme.frost(self)
        self.blossom = Blossom(self, theme.BLOSSOM, corner=(1, 0), nudge=(95, -221),
                               strength=(.86, .61), dims=False, bed=False)
        theme.closes_on_escape(self)
        self.cards = {}
        self.last_percent = 0
        self.flower_frame = 0
        self.transfer_text = ''
        self.transport = 'Taildrop'
        self.statuses = []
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
        layout.setSpacing(14)
        layout.setContentsMargins(22, 20, 22, 20)
        title = QHBoxLayout()
        title.setSpacing(12)
        logo = QLabel()
        logo.setPixmap(icons.render_app_icon(40))
        title.addWidget(logo)
        title.addWidget(ui.heading('Hanami Drop', 20))
        title.addStretch()
        self.refresh = _button('Refresh', self.discover)
        self.refresh.setAccessibleName('Refresh devices')
        title.addWidget(self.refresh)
        layout.addLayout(title)

        header = QHBoxLayout()
        header.addWidget(ui.heading('Send to', 15))
        header.addStretch()
        self.address = ui.label('', ui.SMALL)
        header.addWidget(self.address)
        self.devices = QComboBox()
        self.devices.setAccessibleName('All devices')
        self.devices.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.devices.setMinimumHeight(34)
        self.devices.setPlaceholderText('All devices')
        self.devices.currentIndexChanged.connect(self._controls)
        header.addWidget(self.devices, 3)
        layout.addLayout(header)
        self.card_row = QHBoxLayout()
        self.card_row.setSpacing(10)
        layout.addLayout(self.card_row)
        self.network = ui.note('')
        self.network.setTextFormat(Qt.PlainText)
        self.network.hide()
        layout.addWidget(self.network)

        self.file_section, box = ui.section('')
        self.file_section.setObjectName('transfer')
        layout.addWidget(self.file_section)
        self.choose = _button('Choose files…', self._choose)
        self.clear = _button('Clear', self._clear)
        self.send = _button('Send files', self._send)
        self.send.setProperty('role', 'primary')
        self.files_title = ui.label('Files')
        self.files_title.setFont(theme.text('heading'))
        files_heading = QHBoxLayout()
        files_heading.addWidget(self.files_title)
        files_heading.addStretch()
        files_heading.addWidget(self.clear)
        files_heading.addWidget(self.choose)
        box.addLayout(files_heading)
        self.empty = _button('Drop files here', self._choose)
        self.empty.setObjectName('dropTarget')
        self.empty.setAccessibleName('Choose files to send')
        self.empty.setFixedHeight(73)
        box.addWidget(self.empty)
        self.files = QListWidget()
        self.files.setObjectName('list')
        self.files.setSpacing(1)
        self.files.setAccessibleName('Files to send')
        self.files.setFixedHeight(73)
        self.files.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.files.setTextElideMode(Qt.ElideMiddle)
        self.files.hide()
        box.addWidget(self.files)
        controls = QHBoxLayout()
        controls.setSpacing(12)
        self.method = QComboBox()
        self.method.setAccessibleName('Transfer method')
        self.method.addItems(['Taildrop', 'LocalSend'])
        self.method.setMinimumHeight(34)
        self.method.setToolTip('Quick Drop at the screen edge always uses Taildrop.')
        self.pin = QLineEdit()
        self.pin.setPlaceholderText('PIN')
        self.pin.setToolTip('Enter a PIN only if LocalSend requires one.')
        self.pin.setAccessibleName('LocalSend PIN')
        self.pin.setEchoMode(QLineEdit.Password)
        self.pin.setMaxLength(32)
        self.pin.setMaximumWidth(132)
        self.pin.setMinimumWidth(72)
        self.method.currentIndexChanged.connect(self._controls)
        self.method.currentIndexChanged.connect(self.pin.clear)
        self.devices.currentIndexChanged.connect(self.pin.clear)
        controls.addWidget(self.method)
        controls.addWidget(self.pin)
        controls.addStretch()
        controls.addWidget(self.send)
        box.addLayout(controls)
        self.tip = ui.note('')
        self.tip.setTextFormat(Qt.PlainText)
        box.addWidget(self.tip)
        self.status = ui.note('')
        self.status.setTextFormat(Qt.PlainText)
        self.status.hide()
        transfer = QHBoxLayout()
        self.flower = QLabel()
        self.flower.hide()
        transfer.addWidget(self.flower)
        transfer.addWidget(self.status, 1)
        box.addLayout(transfer)
        section, box = ui.section('')
        layout.addWidget(section)
        sync_header = QHBoxLayout()
        self.sync_icon = QLabel()
        sync_header.addWidget(self.sync_icon)
        sync_label = ui.label('Clipboard sync')
        sync_label.setFont(theme.text('heading'))
        sync_header.addWidget(sync_label)
        sync_header.addStretch()
        self.sync = _button('Start sync', self._toggle_sync)
        sync_header.addWidget(self.sync)
        box.addLayout(sync_header)
        self.sync_note = ui.note('')
        self.sync_note.setTextFormat(Qt.PlainText)
        box.addWidget(self.sync_note)
        row, self.images = ui.switch('Include images', 'Enable on both PCs to share screenshots.', False)
        box.addWidget(row)
        layout.addStretch()
        theme.restyle(self, self._style)
        self._controls()
        self._target = DropTarget(self, self.present)

    def _style(self):
        c, ink = theme.colors(), theme.ink()
        self.refresh.setIcon(suiteicons.icon('refresh', ink, 16))
        self.empty.setIcon(suiteicons.icon('upload', ink, 18))
        self.choose.setIcon(suiteicons.icon('folder', ink, 16))
        self.sync_icon.setPixmap(suiteicons.pixmap('clipboard', ink, 19))
        self._send_icon()
        for row in range(self.files.count()):
            self.files.item(row).setIcon(suiteicons.icon('file', ink, 16))
        return ui.style() + theme.panel_css('QFrame#transfer', 12) + theme.glass_buttons() + f"""
            QComboBox, QListWidget#list {{ color: {theme.css(c.text)}; }}
            QComboBox:disabled {{ color: {theme.css(c.dim)}; }}
            QPushButton#dropTarget {{
                color: {ink}; border: 1px dashed {theme.css(c.edge)}; border-radius: 12px;
                background: {theme.css(c.chip)}; padding: 4px;
            }}
            QPushButton#dropTarget:hover, QPushButton#dropTarget[dragging="true"] {{
                background: {theme.ACCENT}; color: {theme.ON_ACCENT}; border: 1px solid {theme.ROSE};
            }}
            QListWidget#list::item {{ border-radius: 6px; padding-left: 4px; }}
            QListWidget#list::item:selected {{ background: {theme.ACCENT}; color: {theme.ON_ACCENT}; }}
            QPushButton#dropTarget[keyed="true"] {{ background: {theme.keyed_face()}; }}
        """

    def _send_icon(self):
        self.send.setIcon(suiteicons.icon('close_x' if self.busy else 'send', theme.primary_ink(), 16))

    def paintEvent(self, event):
        super().paintEvent(event)
        p = QPainter(self)
        p.setClipRegion(event.region())
        self.blossom.paint(p, event.region())
        wash = QLinearGradient(0, 0, 0, 146)
        color = QColor(theme.colors().card)
        color.setAlpha(185 if theme.glass_on() else 216)
        wash.setColorAt(0, color)
        wash.setColorAt(.55, color)
        color.setAlpha(0)
        wash.setColorAt(1, color)
        p.fillRect(self.rect(), wash)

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
        self.pin.clear()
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
        self.devices.setCurrentIndex(index)
        self._device_status()
        self.devices.blockSignals(False)
        if not problem and not any(p.online for p in peers):
            problem = 'No other devices are online. Connect another device to your Tailscale account.'
        self.network.setText(problem)
        self.network.setVisible(bool(problem))
        self.refresh.setEnabled(True)
        self._controls()

    def _device_status(self):
        session = self.bridge.session
        self.statuses = []
        for index in range(self.devices.count()):
            peer = self.devices.itemData(index)
            status = 'Online' if peer.online else 'Offline'
            if session and session.peer.id == peer.id:
                if self.sync_state == 'connected':
                    status = 'Syncing'
                elif peer.online:
                    status = 'Waiting for sync'
            self.statuses.append(status)
            self.devices.setItemText(index, f'{peer.name} · {status} · {peer.system} · {peer.address}')

    def _select_card(self, index):
        self.devices.setCurrentIndex(index)
        self.cards[index].setChecked(True)

    def _show_cards(self):
        # Keep up to three devices one click away. A longer list can be searched
        # by keyboard in the native combo, with the chosen device always in view.
        total = self.devices.count()
        active = self.devices.currentIndex()
        indices = list(range(min(3, total)))
        if active >= 3:
            indices[-1] = active
        if list(self.cards) != indices or any(b.peer != self.devices.itemData(i) for i, b in self.cards.items()):
            for card in self.cards.values():
                self.card_row.removeWidget(card)
                card.hide()
                card.deleteLater()
            self.cards.clear()
            for index in indices:
                card = DeviceButton(self.devices.itemData(index), self.statuses[index])
                card.clicked.connect(lambda checked, i=index: self._select_card(i))
                card.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
                self.cards[index] = card
                self.card_row.addWidget(card, 1)
        for index, card in self.cards.items():
            card.setChecked(index == active)
            card.set_status(self.statuses[index])
            card.setEnabled(self.devices.isEnabled() and card.peer.online)
        self.devices.setVisible(total > 3)
        self.address.setVisible(total <= 3)
        self.address.setText(self.devices.currentData().address if active >= 0 else '')

    def _controls(self):
        peer = self.devices.currentData()
        available = bool(self.refresh.isEnabled() and peer and peer.online)
        self.devices.setEnabled(not self.busy and self.refresh.isEnabled() and self.devices.count() > 0)
        self._show_cards()
        self._send_icon()
        self.refresh.setVisible(not self.busy)
        self.send.setText('Cancel transfer' if self.busy else 'Send files')
        use_local = self.method.currentText() == 'LocalSend'
        self.method.setVisible(not self.busy)
        self.pin.setVisible(use_local and not self.busy)
        self.send.setEnabled(not self.cancel.is_set() if self.busy else
                             bool(self.paths and available and (use_local or peer.files)))
        self.choose.setEnabled(not self.busy)
        self.clear.setVisible(bool(self.paths))
        self.clear.setEnabled(not self.busy)
        self.empty.setVisible(not self.paths)
        self.empty.setEnabled(not self.busy)
        self.tip.setText('Open LocalSend on the other device. Enter a PIN if required.' if use_local else
                         'Enable Taildrop on your network or choose LocalSend.' if peer and not peer.files else '')
        self.tip.setVisible(bool(self.tip.text()) and not self.busy)
        self.images.setEnabled(not self.bridge.session and bool(available and peer.system == 'Windows'))
        if not self.bridge.session:
            self.sync.setEnabled(available and peer.system == 'Windows')
            self.sync_note.setText('Start sync on both PCs to share copied text.'
                                   if peer and peer.system == 'Windows' else
                                   'Choose a Windows PC running Hanami to share copied text.')

    def _set_files(self, paths):
        self.paths = paths
        self.files_title.setText(f'Files ({len(paths)})' if paths else 'Files')
        self.files.clear()
        for path in paths:
            item = QListWidgetItem(suiteicons.icon('file', theme.ink(), 16), path.name)
            item.setSizeHint(QSize(0, 28))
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
            self.transfer_text = 'Cancelling the transfer…'
            self._message(self.transfer_text)
            self.transfer_progress.emit(self.last_percent, self.transfer_text, False)
            return
        if not self.send.isEnabled():
            return
        self._begin(self.paths, self.devices.currentData(), method=self.method.currentText())

    def send_direct(self, paths, peer, point):
        if self.busy or not paths or not peer.online or not peer.files:
            return False
        self._begin(paths, peer, direct=True)
        self._throw(point)
        return True

    def _begin(self, paths, peer, direct=False, method='Taildrop'):
        self.active_paths, self.destination, self.direct = paths, peer, direct
        self.transport = method
        pin = self.pin.text() if method == 'LocalSend' else ''
        self.pin.clear()
        self.cancel = cancel = threading.Event()
        self._started = time.monotonic()
        self.done = 0
        self._controls()
        self._percent(cancel, 0)
        self.activity.emit()

        def deliver():
            # The event also identifies this transfer across queued GUI callbacks.
            def sent(count):
                self._sent.emit(cancel, count)

            def meter(value):
                self._meter.emit(cancel, value)

            problem = ''
            try:
                if method == 'LocalSend':
                    from .. import localsend
                    localsend.send_files(paths, peer, cancel, sent, meter, pin)
                else:
                    drop.send_files(paths, peer, cancel, sent, meter)
            except drop.Unavailable as error:
                problem = str(error)
            except Exception:
                problem = 'Delivery unconfirmed. Check the receiving device before retrying.'
            finally:
                self._finished.emit(cancel, problem)

        try:
            self._delivery = threading.Thread(target=deliver, name='hanami-drop', daemon=True)
            self._delivery.start()
        except (RuntimeError, OSError):
            self._finish(cancel, 'Could not start the transfer. Try again.')

    def _progress(self, transfer, count):
        if transfer is self.cancel:
            self.done = count

    def _percent(self, transfer, percent):
        if transfer is not self.cancel or transfer.is_set():
            return
        count = len(self.active_paths)
        if percent != drop.CHECK_FOLDER:
            self.flower_frame = 99 if percent == drop.CONFIRMING else max(0, percent)
        self.last_percent = percent
        if percent == drop.CONFIRMING:
            text = f'Waiting for {self.transport} to confirm delivery to {self.destination.name}…'
        elif percent == drop.CHECK_FOLDER:
            text = 'Check the Taildrop folder in Tailscale on Android.'
        elif percent == drop.AWAITING_ACCEPT:
            text = f'Accept the transfer in LocalSend on {self.destination.name}.'
        else:
            text = f'Sending {min(count, self.done + 1)} of {count} to {self.destination.name}'
        self.transfer_text = text
        self.transfer_progress.emit(percent, text, False)
        if self.isVisible() or not self.direct:
            self.flower.setPixmap(blossom(self.flower_frame, self.devicePixelRatioF(), 46))
            self.flower.show()
        self._message(text if percent < 0 else f'{text} · {percent}%')

    def _finish(self, transfer, error):
        if transfer is not self.cancel:
            return
        remaining = self.active_paths[self.done:]
        name = self.destination.name
        self.cancel = None
        self._delivery = None
        self.active_paths, self.destination = (), None
        self.flower.hide()
        if self.direct:
            self._controls()
        else:
            self._set_files(remaining)
        if remaining:
            self._message(error or 'Transfer cancelled here. The file may still arrive. Check before retrying.')
        else:
            noun = 'file' if self.done == 1 else 'files'
            self._message(f'Sent {self.done} {noun} to {name}.')
        outcome = 'confirmed' if not remaining else 'cancelled locally' if not error else 'unconfirmed'
        feel.write('drop', time.monotonic() - self._started, f'{self.transport} {outcome}')
        self.transfer_progress.emit(-1 if remaining else 100, self.status.text(), True)
        if self.direct:
            self.direct = False
        elif not self.isVisible():
            self.notice.emit('Check the receiving device before retrying.' if remaining else 'Files sent.')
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
        self.pin.clear()
        if not self.busy:
            self._clear()
        super().closeEvent(event)
