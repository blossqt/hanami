"""Session-only text and opt-in image sync between two selected Windows Tailscale devices.

One TCP connection, initiated by the higher IP. Only the lower address listens,
on its Tailscale address alone. Both ends verify the peer with the local daemon.
No clipboard history, persistence, retries of clipboard payloads or broad discovery.
"""
from __future__ import annotations

import ipaddress
import select
import socket
import struct
import threading
import time
import zlib

from PySide6.QtGui import QImage

from . import drop

PORT = 47839
LIMIT = 64 * 1024
_HELLO = b'Hanami clipboard 2\n'
_IMAGE = 1 << 31
_PIXELS = 16 * 1024 * 1024
_MAX_FRAME = 65 * 1024 * 1024


def image_size(width, height):
    return 0 < width <= 8192 and 0 < height <= 8192 and width * height <= _PIXELS


def _read(sock, length, stopped):
    data = bytearray()
    deadline = time.monotonic() + (60 if length > LIMIT else 4)
    while len(data) < length:
        if stopped.is_set() or time.monotonic() >= deadline:
            raise TimeoutError()
        block = sock.recv(min(65536, length - len(data)))
        if not block:
            raise ConnectionError()
        data.extend(block)
    return bytes(data)


def encode(text, images=False):
    if isinstance(text, QImage):
        if not images or not image_size(text.width(), text.height()):
            return None
        pixels = text.convertToFormat(QImage.Format_RGBA8888)
        if pixels.isNull():
            return None
        data = zlib.compress(pixels.constBits(), level=1)
        return struct.pack('!III', _IMAGE | (8 + len(data)), pixels.width(), pixels.height()) + data
    if not isinstance(text, str) or not text or '\0' in text or len(text) > LIMIT:
        return None
    try:
        body = text.encode('utf-8')
    except UnicodeError:
        return None
    if len(body) > LIMIT:
        return None
    return len(body).to_bytes(4, 'big') + body


def receive(sock, stopped, images=False):
    length = int.from_bytes(_read(sock, 4, stopped), 'big')
    if length & _IMAGE:
        length &= ~_IMAGE
        if not images or not 8 < length <= _MAX_FRAME:
            raise ValueError()
        width, height = struct.unpack('!II', _read(sock, 8, stopped))
        if not image_size(width, height):
            raise ValueError()
        # No image codecs or metadata on the wire. Enforce the exact pixel budget
        # during decompression, including for a malicious compressed stream.
        size = width * height * 4
        decoder = zlib.decompressobj()
        try:
            data = decoder.decompress(_read(sock, length - 8, stopped), size + 1)
        except zlib.error:
            raise ValueError() from None
        if len(data) != size or not decoder.eof or decoder.unused_data:
            raise ValueError()
        return QImage(data, width, height, width * 4, QImage.Format_RGBA8888).copy()
    if not 0 < length <= LIMIT:
        raise ValueError()
    text = _read(sock, length, stopped).decode('utf-8')
    if '\0' in text:
        raise ValueError()
    return text


class Session:
    """No desktop clipboard access on workers. Only the latest unsent copy is held."""

    def __init__(self, local, peer, report, incoming, images=False):
        if (not peer.online or local.user != peer.user or local.id == peer.id or peer.system != 'Windows'
                or local.address == peer.address or any(ipaddress.ip_address(p.address) not in drop._TAILNET
                                                       for p in (local, peer))):
            raise ValueError('Choose another Windows PC on your account.')
        self.local, self.peer = local, peer
        self.report, self.incoming = report, incoming
        self.stopped = threading.Event()
        self.ready = threading.Event()
        self._lock = threading.Lock()
        self._pending = None
        self._socket = None
        self.allow_images = images
        self.images = False
        self._changed = threading.Event()
        self.generation = 0
        self._thread = threading.Thread(target=self._run, name='hanami-clipboard', daemon=True)

    def start(self):
        self._thread.start()

    def stop(self):
        self.stopped.set()
        with self._lock:
            self.ready.clear()
            self._pending = None
            if self._socket is not None:
                try:
                    self._socket.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
                self._socket.close()
            self._changed.set()

    def copy(self, value):
        with self._lock:
            if self.ready.is_set() and not self.stopped.is_set():
                self._pending = value
                self._changed.set()

    def _send(self, sock):
        # Each end can send a large screenshot while receiving one. Blocking on
        # both directions in the same thread would deadlock when buffers fill.
        while self.ready.is_set():
            self._changed.wait()
            with self._lock:
                self._changed.clear()
                value, self._pending = self._pending, None
            packet = encode(value, self.images)
            del value
            if packet and self.ready.is_set() and not self._changed.is_set():
                try:
                    view = memoryview(packet)
                    while view and self.ready.is_set():
                        sock.sendall(view[:65536])
                        view = view[65536:]
                    del view
                except OSError:
                    try:
                        sock.shutdown(socket.SHUT_RDWR)
                    except OSError:
                        pass
                    return
            del packet

    def _track(self, sock):
        with self._lock:
            if self.stopped.is_set():
                raise ConnectionError()
            self._socket = sock

    def _connect(self):
        host, target = self.local.address, self.peer.address
        listen = ipaddress.ip_address(host) < ipaddress.ip_address(target)
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            self._track(sock)
            if not listen:
                sock.bind((host, 0))
                sock.settimeout(3)
                sock.connect((target, PORT))
                self._exchange(sock)
                return
            if hasattr(socket, 'SO_EXCLUSIVEADDRUSE'):
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            sock.bind((host, PORT))
            sock.listen(2)
            sock.settimeout(1)
            while not self.stopped.is_set():
                try:
                    conn, remote = sock.accept()
                except TimeoutError:
                    continue
                with conn:
                    if remote[0] != target:
                        continue
                    self._track(conn)
                    self._exchange(conn)
                    return

    def _exchange(self, sock):
        sock.settimeout(3)
        if sock.getsockname()[0] != self.local.address or not drop.verify(sock.getpeername()[0], self.peer):
            raise drop.Unavailable('The device identity changed. Refresh devices and start sync again.')
        if self.stopped.is_set():
            return
        sock.sendall(_HELLO + bytes([self.allow_images]))
        if _read(sock, len(_HELLO), self.stopped) != _HELLO:
            raise drop.Unavailable('The other PC did not recognise Hanami. Check both versions.')
        remote = _read(sock, 1, self.stopped)
        if remote not in (b'\0', b'\1'):
            raise ValueError()
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
        if hasattr(socket, 'SIO_KEEPALIVE_VALS'):
            sock.ioctl(socket.SIO_KEEPALIVE_VALS, (1, 15000, 3000))
        with self._lock:
            if self.stopped.is_set():
                return
            self.images = self.allow_images and remote == b'\1'
            self._changed.clear()
            self.generation += 1
            self.ready.set()
        writer = threading.Thread(target=self._send, args=(sock,), name='hanami-clipboard-send', daemon=True)
        writer.start()
        try:
            self.report(self, 'connected')
            while not self.stopped.is_set():
                readable, _, _ = select.select([sock], [], [], 5)
                if self.stopped.is_set():
                    return
                if sock in readable:
                    value = receive(sock, self.stopped, self.images)
                    self.incoming(self, self.generation, value)
                    del value
        finally:
            self.ready.clear()
            self._changed.set()
            writer.join()
            self.images = False

    def _run(self):
        self.report(self, 'waiting')
        while not self.stopped.is_set():
            generation = self.generation
            try:
                self._connect()
            except drop.Unavailable as error:
                self.report(self, str(error))
                return
            except (OSError, ValueError) as error:
                if getattr(error, 'errno', None) in (10048, 10049, 10013):
                    self.report(self, 'Cannot open the Tailscale connection. Check your network and try again.')
                    return
            finally:
                with self._lock:
                    self.ready.clear()
                    self._socket = self._pending = None
            if not self.stopped.is_set():
                if self.generation != generation:
                    self.report(self, 'waiting')
                self.stopped.wait(4)
