"""Qt clipboard access stays on the window thread and only during a paired session."""
from __future__ import annotations

import ctypes
import os
from ctypes import wintypes

from PySide6.QtCore import QMimeData, QObject, Qt, Signal
from PySide6.QtGui import QGuiApplication, QImage, QPixmap

from .. import clipsync

_MARK = 'application/x-hanami-clipboard'
_PRIVATE = ('ExcludeClipboardContentFromMonitorProcessing', 'CanIncludeInClipboardHistory',
            'CanUploadToCloudClipboard', 'Clipboard Viewer Ignore', 'ClipboardViewerIgnore',
            'application/x-keepass2', 'x-kde-passwordManagerHint')
_WINDOWS = 'application/x-qt-windows-mime;value="{}"'


def unlocked():
    """Never read or replace text while Windows is locked or on a secure desktop."""
    if os.name != 'nt':
        return False
    user = ctypes.windll.user32
    user.OpenInputDesktop.restype = wintypes.HANDLE
    handle = user.OpenInputDesktop(0, False, 1)  # DESKTOP_READOBJECTS
    if not handle:
        return False
    try:
        name = ctypes.create_unicode_buffer(256)
        size = wintypes.DWORD()
        return bool(user.GetUserObjectInformationW(wintypes.HANDLE(handle), 2, name, ctypes.sizeof(name),
                                                   ctypes.byref(size)) and name.value.casefold() == 'default')
    finally:
        user.CloseDesktop(wintypes.HANDLE(handle))


def native_private():
    if os.name != 'nt':
        return False
    user = ctypes.windll.user32
    return any(user.IsClipboardFormatAvailable(user.RegisterClipboardFormatW(name))
               for name in _PRIVATE[:5])


def outgoing(mime, images=False):
    if not mime or mime.hasUrls():
        return ''
    # Keytap and Windows password tools mark sensitive copies with private formats.
    # Err on the side of skipping even an unfamiliar variant of a privacy flag.
    formats = '\n'.join(mime.formats()).casefold()
    if any(marker.casefold() in formats for marker in (_MARK, *_PRIVATE)):
        return ''
    if mime.hasImage():
        if not images:
            return ''
        value = mime.imageData()
        if isinstance(value, QPixmap):
            value = value.toImage()
        if isinstance(value, QImage) and clipsync.image_size(value.width(), value.height()):
            return QImage(value)
        return ''
    if not mime.hasText():
        return ''
    text = mime.text()
    return text if clipsync.encode(text) else ''


def incoming(value):
    mime = QMimeData()
    if isinstance(value, QImage):
        mime.setImageData(value)
    else:
        mime.setText(value)
    mime.setData(_MARK, b'1')
    for i, name in enumerate(_PRIVATE[:3]):
        mime.setData(_WINDOWS.format(name), int(i == 0).to_bytes(4, 'little'))
    return mime


class ClipboardBridge(QObject):
    changed = Signal(str)
    _state = Signal(object, str)
    _received = Signal(object, int, object)

    def __init__(self, parent, clipboard=QGuiApplication.clipboard):
        super().__init__(parent)
        self.clipboard = clipboard
        self.session = None
        self._listening = self._writing = False
        self._state.connect(self._status, Qt.QueuedConnection)
        self._received.connect(self._put, Qt.QueuedConnection)

    def start(self, local, peer, images=False):
        self.stop()
        self.session = clipsync.Session(local, peer, self._state.emit, self._received.emit, images)
        self.session.start()

    def _listen(self, on):
        if on != self._listening:
            signal = self.clipboard().dataChanged
            if on:
                signal.connect(self._copy)
            else:
                signal.disconnect(self._copy)
            self._listening = on

    def stop(self):
        if self.session:
            previous, self.session = self.session, None
            self._listen(False)
            previous.stop()
            self.changed.emit('off')

    def _status(self, session, state):
        if session is not self.session:
            return
        if state not in ('waiting', 'connected'):
            self.stop()
        else:
            self._listen(state == 'connected')
        self.changed.emit(state)

    def _copy(self):
        session = self.session
        if session and session.ready.is_set() and not self._writing and unlocked():
            # Some native private formats are not surfaced in Qt's MIME list.
            session.copy('' if native_private() else outgoing(self.clipboard().mimeData(), session.images))

    def _put(self, session, generation, value):
        if (session is not self.session or not session.ready.is_set() or session.generation != generation
                or (isinstance(value, QImage) and not session.images) or not unlocked()):
            return
        self._writing = True
        try:
            self.clipboard().setMimeData(incoming(value))
        finally:
            self._writing = False
