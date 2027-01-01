"""Temporary files, fake Tailscale responses and loopback peers. No desktop clipboard."""
import ipaddress
import json
import os
from pathlib import Path
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import zlib
from dataclasses import replace
from unittest.mock import Mock, patch

WORK = Path(tempfile.mkdtemp(prefix='hanami-drop-'))
os.environ.update(QT_QPA_PLATFORM='offscreen', HANAMI_SETTINGS=str(WORK / 'test.ini'),
                  HANAMI_FEEL_LOG=str(WORK / 'feel.log'))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))

from PySide6.QtCore import QEvent, QMimeData, QObject, QPoint, QRect, Qt, QUrl, Signal
from PySide6.QtGui import QDragEnterEvent, QDragLeaveEvent, QDragMoveEvent, QDropEvent, QImage
from PySide6.QtWidgets import QApplication, QWidget

from hanami import clipsync, drop, localsend
from hanami.ui import clipbridge, dropwindow, quickdrop, theme
from hanami.ui.burst import LASTS, PetalBurst

app = QApplication.instance() or QApplication([])
PC = drop.Peer('pc', '100.64.0.1', 'desktop', 'Windows', 81, True)
LAPTOP = drop.Peer('other', '100.64.0.2', 'laptop', 'Windows', 81, True)
PHONE = drop.Peer('phone', '100.64.0.3', 'phone', 'Android', 81, True)


def node(peer):
    return dict(ID=peer.id, TailscaleIPs=[peer.address], DNSName=peer.name + '.example.test',
                UserID=peer.user, OS=peer.system.lower(), Online=True)


def wait_for(predicate, seconds=4):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        app.processEvents()
        if predicate():
            return True
        time.sleep(.01)
    return False


class Discovery(unittest.TestCase):
    def test_own_online_devices_only(self):
        peers = [node(LAPTOP), node(PHONE), node(PC), dict(node(LAPTOP), Online=False),
                 dict(node(LAPTOP), Tags=['tag:shared']), dict(node(PHONE), UserID=88),
                 dict(node(LAPTOP), TailscaleIPs=['192.168.1.20']), dict(node(PHONE), Expired=True)]
        status = dict(BackendState='Running', Self=node(PC), Peer=dict(enumerate(peers)))
        with patch.object(drop, '_query', side_effect=[json.dumps(status), PHONE.address + '\tphone\n']):
            local, found = drop.devices()
        self.assertEqual(local.id, PC.id)
        self.assertEqual(found, [replace(LAPTOP, files=False), PHONE])

    def test_missing_or_disconnected_daemon(self):
        for raw in ('bad-json', '{"BackendState":"Stopped"}'):
            with patch.object(drop, '_query', return_value=raw), self.assertRaises(drop.Unavailable):
                drop.devices()

    def test_offline_devices_are_only_for_the_status_list(self):
        peers = [dict(node(PHONE), Online=False), node(LAPTOP), dict(node(PHONE), UserID=100, Online=False)]
        status = dict(BackendState='Running', Self=node(PC), Peer=dict(enumerate(peers)))
        with patch.object(drop, '_json', return_value=status), \
                patch.object(drop, '_query', return_value=PHONE.address + '\n' + LAPTOP.address):
            self.assertEqual(drop.devices()[1], [LAPTOP])
            self.assertEqual(drop.devices(include_offline=True)[1], [LAPTOP, replace(PHONE, files=False, online=False)])

    def test_identity_requires_account_address_and_stable_id(self):
        good = dict(StableID=LAPTOP.id, User=81, Addresses=[LAPTOP.address + '/32'])
        for override in ({}, dict(User=50), dict(StableID='new'), dict(Addresses=[]),
                         dict(Tags=['shared']), dict(MachineAuthorized=False), dict(Expired=True)):
            with patch.object(drop, '_json', return_value={'Node': dict(good, **override)}):
                self.assertEqual(drop.verify(LAPTOP.address, LAPTOP), not override)
                self.assertFalse(drop.verify(PHONE.address, LAPTOP))

    def test_reject_unc_streams_and_nonfiles(self):
        for name in (r'\\server\folder\thing.txt', 'relative', r'C:\test.txt:stream', r'\\?\C:\path'):
            self.assertFalse(drop.local_files([Path(name)]))
        for path in (WORK, WORK / 'absent'):
            with self.assertRaises(drop.Unavailable):
                drop._check_file(path)

    def test_file_send_arguments_and_partial_failure(self):
        paths = [WORK / name for name in ('spaces & punctuation.txt', 'photo.png')]
        for path in paths:
            path.write_bytes(b'test')
        progress = []
        with patch.object(drop, 'devices', return_value=(PC, [PHONE])), \
                patch.object(drop, 'verify', return_value=True), \
                patch.object(drop, 'executable', return_value='tailscale.exe'), \
                patch.object(drop.subprocess, 'Popen') as launch:
            proc = launch.return_value
            proc.poll.side_effect = [0, 1]
            with self.assertRaises(drop.Unavailable):
                drop.send_files(paths, PHONE, threading.Event(), progress.append)
            self.assertEqual(progress, [1])
            self.assertEqual(launch.call_args_list[0].args[0], [
                'tailscale.exe', 'file', 'cp', '--update-interval=0', '--name=' + paths[0].name,
                '--', '-', PHONE.address + ':'])
            self.assertFalse(launch.call_args.kwargs.get('shell'))

    def test_cancel_and_stale_target_never_send_again(self):
        path = WORK / 'sample'
        path.write_text('sample')
        with patch.object(drop, 'devices', return_value=(PC, [PHONE])), \
                patch.object(drop, 'verify', return_value=False) as check, \
                patch.object(drop, 'executable', return_value='tailscale.exe'), \
                patch.object(drop.subprocess, 'Popen') as launch:
            cancel = threading.Event()
            for target in (PHONE, replace(PHONE, id='changed')):
                with self.assertRaises(drop.Unavailable):
                    drop.send_files([path], target, cancel, self.fail)
            launch.assert_not_called()
            check.return_value = True
            proc = launch.return_value
            def running():
                cancel.set()
                return None
            proc.poll.side_effect = running
            drop.send_files([path], PHONE, cancel, self.fail)
            proc.kill.assert_called_once()
            launch.assert_called_once()

    def test_meter_reads_shared_stdin_position_and_waits_for_confirmation(self):
        path = WORK / 'progress.txt'
        path.write_bytes(b'x' * 131072)
        popen = subprocess.Popen
        def local_reader(command, **kwargs):
            self.assertEqual(command[-2], '-')
            return popen([sys.executable, '-c',
                          'import time,sys;sys.stdin.buffer.read(65536);time.sleep(.45);'
                          'sys.stdin.buffer.read();time.sleep(.45)'], **kwargs)
        meters, counts = [], []
        with patch.object(drop, 'devices', return_value=(PC, [PHONE])), \
                patch.object(drop, 'verify', return_value=True), \
                patch.object(drop, 'executable', return_value='fake'), \
                patch.object(drop.subprocess, 'Popen', side_effect=local_reader):
            drop.send_files([path], PHONE, threading.Event(), counts.append, meters.append)
        self.assertEqual(counts, [1])
        self.assertEqual(meters[-3:], [50, drop.CONFIRMING, 100])

    def test_stalled_taildrop_exits_without_success_or_retry(self):
        path = WORK / 'stalled.txt'
        path.write_bytes(b'text')
        done = Mock()
        with patch.object(drop, 'devices', return_value=(PC, [PHONE])), \
                patch.object(drop, 'verify', return_value=True), \
                patch.object(drop, 'executable', return_value='fake'), \
                patch.object(drop, '_STALL_SECONDS', 0), \
                patch.object(drop.subprocess, 'Popen') as launch:
            proc = launch.return_value
            proc.poll.return_value = None
            with self.assertRaisesRegex(drop.Unavailable, 'before retrying'):
                drop.send_files([path], PHONE, threading.Event(), done, Mock())
            proc.kill.assert_called_once()
            launch.assert_called_once()
            done.assert_not_called()

    def test_android_stalls_before_or_after_read_show_hint_and_bound_cleanup(self):
        for offset, first in ((0, 0), (64, drop.CONFIRMING)):
            with self.subTest(offset=offset), patch.object(drop, 'time') as clock:
                clock.monotonic.side_effect = [0, 1, 14, 122]
                proc, source, cancel = Mock(), Mock(), Mock()
                proc.poll.return_value = None
                proc.wait.return_value = 1
                source.tell.return_value = offset
                cancel.wait.return_value = False
                meters = []
                with self.assertRaisesRegex(drop.Unavailable, 'Taildrop folder'):
                    drop._watch_client(proc, source, 64, 0, 64, PHONE, cancel, meters.append)
                self.assertEqual(meters, [first, drop.CHECK_FOLDER])
                proc.kill.assert_called_once()
                proc.wait.assert_called_once_with(timeout=1)

    def test_slow_progress_resets_deadline_even_at_same_percent(self):
        proc, source, cancel = Mock(), Mock(), Mock()
        proc.poll.side_effect = [None] * 8 + [0]
        source.tell.side_effect = [1, 2, 3, 4]
        cancel.wait.return_value = False
        meters = []
        with patch.object(drop, 'time') as clock:
            clock.monotonic.side_effect = [0, 100, 200, 300, 400]
            self.assertTrue(drop._watch_client(proc, source, 1000, 0, 1000, PHONE, cancel, meters.append))
        self.assertEqual(meters, [0])
        proc.kill.assert_not_called()

    def test_late_success_wins_over_cancel_or_timeout(self):
        for cancelled in (True, False):
            proc, cancel = Mock(), Mock()
            proc.poll.side_effect = [None, 0]
            cancel.wait.return_value = cancelled
            with patch.object(drop, '_STALL_SECONDS', 0):
                self.assertTrue(drop._watch_client(proc, Mock(), 10, 0, 10, PHONE, cancel, self.fail))
            proc.kill.assert_not_called()

    def test_cancel_does_not_wait_forever_or_claim_daemon_stopped(self):
        proc, source, cancel = Mock(), Mock(), Mock()
        proc.poll.return_value = None
        proc.wait.side_effect = subprocess.TimeoutExpired('client', 1)
        source.tell.return_value = 0
        cancel.wait.return_value = True
        with self.assertRaisesRegex(drop.Unavailable, 'may still be sending'):
            drop._watch_client(proc, source, 12, 0, 12, LAPTOP, cancel, self.fail)
        proc.kill.assert_called_once()
        proc.wait.assert_called_once_with(timeout=1)

    def test_desktop_does_not_receive_android_advice(self):
        proc, source, cancel = Mock(), Mock(), Mock()
        proc.poll.side_effect = [None, None, 0]
        source.tell.return_value = 0
        cancel.wait.return_value = False
        meter = Mock()
        with patch.object(drop, 'time') as clock:
            clock.monotonic.side_effect = [0, 25]
            self.assertTrue(drop._watch_client(proc, source, 10, 0, 10, LAPTOP, cancel, meter))
        meter.assert_called_once_with(0)


class NetworkTests(unittest.TestCase):
    def test_invalid_targets(self):
        for peer in (PC, PHONE, replace(LAPTOP, user=82), replace(LAPTOP, address='192.168.1.20')):
            with self.assertRaises(ValueError):
                clipsync.Session(PC, peer, Mock(), Mock())

    def test_text_frames(self):
        self.assertIsNone(clipsync.encode(''))
        self.assertIsNone(clipsync.encode('abc\0def'))
        self.assertIsNone(clipsync.encode('花' * 23000))
        for payload in (b'\0\0\0\0', b'\xff' * 4, b'\0\0\0\x01\xff', b'\0\0\0\x01\0'):
            reader, writer = socket.socketpair()
            with reader, writer, self.assertRaises(ValueError):
                writer.sendall(payload)
                clipsync.receive(reader, threading.Event())

    def test_wrong_identity_never_sends_handshake_or_clipboard(self):
        sock = Mock()
        sock.getsockname.return_value = (PC.address, 22)
        sock.getpeername.return_value = (LAPTOP.address, 22)
        session = clipsync.Session(PC, LAPTOP, Mock(), Mock())
        with patch.object(drop, 'verify', return_value=False), self.assertRaises(drop.Unavailable):
            session._exchange(sock)
        sock.sendall.assert_not_called()

    def test_reject_unnegotiated_or_malformed_images(self):
        pixels = zlib.compress(bytes(4))
        def frame(w=1, h=1, data=pixels):
            return struct.pack('!III', (1 << 31) + len(data) + 8, w, h) + data
        for allowed, payload in [(False, frame()), (True, frame(0)), (True, frame(9000)),
                                 (True, frame(8192, 8192)), (True, frame(data=b'bad data')),
                                 (True, frame(data=pixels + b'x')), (True, frame(data=pixels[:-1])),
                                 (True, frame(data=zlib.compress(bytes(4000)))),
                                 (True, b'\xff' * 4)]:
            reader, writer = socket.socketpair()
            with reader, writer, self.assertRaises(ValueError):
                writer.sendall(payload)
                clipsync.receive(reader, threading.Event(), allowed)

    def test_bidirectional_and_stop_over_loopback_only(self):
        self._pair(False, False)

    def test_images_require_both_pcs(self):
        self._pair(True, False)
        self._pair(False, True)

    def test_simultaneous_screenshots_over_loopback(self):
        self._pair(True, True)

    def _pair(self, first, second):
        a = replace(PC, address='127.0.0.1')
        b = replace(LAPTOP, address='127.0.0.2')
        with socket.socket() as s:
            s.bind((a.address, 0))
            port = s.getsockname()[1]
        with patch.object(drop, '_TAILNET', ipaddress.ip_network('127.0.0.0/8')), \
                patch.object(drop, 'verify', side_effect=lambda host, peer: peer.address == host), \
                patch.object(clipsync, 'PORT', port):
            messages = []
            def on_text(session, generation, text):
                messages.append((session.local.id, text))
            server = clipsync.Session(a, b, Mock(), on_text, images=first)
            client = clipsync.Session(b, a, Mock(), on_text, images=second)
            try:
                server.copy('must never be sent')
                server.start()
                self.assertTrue(wait_for(lambda: server._socket and server._socket.getsockopt(
                    socket.SOL_SOCKET, socket.SO_ACCEPTCONN)))
                client.start()
                self.assertTrue(wait_for(lambda: server.ready.is_set() and client.ready.is_set()))
                server.copy('First line\n桜 🎉')
                self.assertTrue(wait_for(lambda: messages))
                client.copy('back again')
                self.assertTrue(wait_for(lambda: len(messages) == 2))
                self.assertEqual(messages, [('other', 'First line\n桜 🎉'), ('pc', 'back again')])
                self.assertEqual(server.images, first and second)
                self.assertEqual(client.images, first and second)
                images = [QImage(os.urandom(1024 * 768 * 4), 1024, 768, QImage.Format_RGBA8888).copy()
                          for _ in range(2)]
                server.copy(images[0])
                client.copy(images[1])
                if first and second:
                    self.assertTrue(wait_for(lambda: len(messages) == 4))
                    self.assertEqual(dict(messages[2:]), {'other': images[0], 'pc': images[1]})
                else:
                    self.assertIsNone(clipsync.encode(images[0]))
                    self.assertTrue(wait_for(lambda: server._pending is None and client._pending is None))
                    client.copy('text still works')
                    self.assertTrue(wait_for(lambda: len(messages) >= 3))
                    self.assertEqual(messages[2:], [('pc', 'text still works')])
                client.stop()
                self.assertTrue(wait_for(lambda: not server.ready.is_set()))
            finally:
                server.stop()
                client.stop()
                for session in (server, client):
                    if session._thread.ident:
                        session._thread.join(2)
                        self.assertFalse(session._thread.is_alive())


class FakeClipboard(QObject):
    dataChanged = Signal()

    def __init__(self):
        super().__init__()
        self.mime = QMimeData()
        self.mime.setText('already there')

    def mimeData(self):
        return self.mime

    def setMimeData(self, mime):
        self.mime = mime
        self.dataChanged.emit()


class ClipboardTests(unittest.TestCase):
    def test_images_keep_alpha_and_respect_privacy_and_echo_markers(self):
        image = QImage(9, 14, QImage.Format_RGBA8888)
        image.fill(0x88884422)
        mime = QMimeData()
        mime.setImageData(image)
        mime.setText('fallback')
        self.assertEqual(clipbridge.outgoing(mime), '')
        self.assertEqual(clipbridge.outgoing(mime, True), image)
        received = clipbridge.incoming(image)
        self.assertEqual(received.imageData(), image)
        self.assertEqual(clipbridge.outgoing(received, True), '')
        mime.setData(clipbridge._PRIVATE[0], b'1')
        self.assertEqual(clipbridge.outgoing(mime, True), '')

    def test_skip_files_images_privacy_flags_and_own_receives(self):
        self.assertEqual(clipbridge.outgoing(clipbridge.incoming('from peer')), '')
        for name in clipbridge._PRIVATE:
            mime = QMimeData()
            mime.setText('sensitive')
            mime.setData(clipbridge._WINDOWS.format(name), bytes(4))
            self.assertEqual(clipbridge.outgoing(mime), '')
        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile(str(WORK))])
        self.assertEqual(clipbridge.outgoing(mime), '')

    @patch.object(clipbridge, 'native_private', return_value=False)
    @patch.object(clipbridge, 'unlocked', return_value=True)
    def test_no_old_text_echo_delayed_delivery_or_locked_access(self, unlocked, private):
        fake = FakeClipboard()
        bridge = clipbridge.ClipboardBridge(None, lambda: fake)
        session = bridge.session = Mock(generation=2)
        bridge._status(session, 'connected')
        session.copy.assert_not_called()
        fake.mime.setText('new text')
        fake.dataChanged.emit()
        session.copy.assert_called_once_with('new text')
        bridge._put(session, 1, 'stale')
        self.assertEqual(fake.mime.text(), 'new text')
        bridge._put(session, 2, 'remote')
        self.assertEqual(fake.mime.text(), 'remote')
        session.copy.assert_called_once()
        unlocked.return_value = False
        bridge._put(session, 2, 'locked')
        self.assertEqual(fake.mime.text(), 'remote')
        bridge.stop()
        unlocked.return_value = True
        bridge._put(session, 2, 'late')
        self.assertEqual(fake.mime.text(), 'remote')
        fake.dataChanged.emit()
        session.copy.assert_called_once()


class DropUiTests(unittest.TestCase):
    def setUp(self):
        self.dialog = dropwindow.DropWindow()
        self.addCleanup(self.dialog.deleteLater)
        self.addCleanup(self.dialog.close)
        self.addCleanup(self.dialog.shutdown)
        self.dialog._show_devices(PC, [LAPTOP, PHONE], '')
        self.dialog.show()
        app.processEvents()

    def test_failed_worker_start_restores_controls_and_files(self):
        d = self.dialog
        d.devices.setCurrentIndex(1)
        files = (WORK / 'retry.txt',)
        d._set_files(files)
        with patch.object(threading.Thread, 'start', side_effect=RuntimeError):
            d.send.click()
        self.assertFalse(d.busy)
        self.assertTrue(d.send.isEnabled())
        self.assertEqual(d.paths, files)
        self.assertIn('Could not start', d.status.text())

    def test_old_callbacks_cannot_finish_new_send_or_overwrite_status(self):
        d = self.dialog
        d.devices.setCurrentIndex(1)
        files = (WORK / 'retry.txt',)
        d._set_files(files)
        with patch.object(threading.Thread, 'start'):
            d.send.click()
            first = d.cancel
            d._finish(first, 'Delivery unconfirmed.')
            d.send.click()
            second = d.cancel
            d._percent(second, 36)
            d._percent(second, drop.CHECK_FOLDER)
            d._sent.emit(first, 1)
            d._meter.emit(first, 100)
            d._finished.emit(first, '')
            app.processEvents()
            self.assertIs(d.cancel, second)
            self.assertEqual(d.done, 0)
            self.assertEqual(d.flower_frame, 36)
            self.assertIn('Taildrop folder', d.status.text())
            d._finish(second, '')
            self.assertEqual(d.paths, files)
            self.assertIn('may still arrive', d.status.text())

    def test_drag_is_copy_only_and_never_sends(self):
        d = self.dialog
        target = QWidget()
        self.addCleanup(target.close)
        handler = dropwindow.DropTarget(target, d.present)
        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile(str(WORK / 'picture.png'))] * 2)
        pos = QPoint(4, 5)
        def event(kind, action=Qt.CopyAction):
            return kind(pos, action, mime, Qt.LeftButton, Qt.NoModifier)
        with patch.object(drop, 'send_files') as send, patch.object(theme, 'motion_on', return_value=False):
            enter = event(QDragEnterEvent, Qt.MoveAction)
            handler.eventFilter(target, enter)
            self.assertFalse(enter.isAccepted())
            enter = event(QDragEnterEvent, Qt.MoveAction | Qt.CopyAction)
            handler.eventFilter(target, enter)
            self.assertTrue(target.property('fileDrag'))
            self.assertEqual(enter.dropAction(), Qt.CopyAction)
            release = event(QDropEvent, Qt.MoveAction | Qt.CopyAction)
            handler.eventFilter(target, release)
            self.assertTrue(release.isAccepted())
            self.assertFalse(target.property('fileDrag'))
            self.assertEqual(d.files.count(), 1)
            self.assertFalse(d.send.isEnabled())
            self.assertIsNone(d.burst)
            d.devices.setCurrentIndex(1)
            self.assertTrue(d.send.isEnabled())
            self.assertFalse(d.sync.isEnabled())
            send.assert_not_called()
            mime.setUrls([QUrl('https://example.invalid')])
            enter = event(QDragEnterEvent)
            handler.eventFilter(target, enter)
            self.assertFalse(enter.isAccepted())

    def test_only_unsent_files_remain_and_stale_selection_resets(self):
        d = self.dialog
        d.devices.setCurrentIndex(0)
        files = (WORK / 'a.txt', WORK / 'b.txt')
        d._set_files(files)
        def fail(paths, peer, cancel, progress, meter):
            progress(1)
            raise drop.Unavailable('Check Tailscale.')
        with patch.object(drop, 'send_files', side_effect=fail) as send:
            d.send.click()
            self.assertTrue(d.busy)
            self.assertTrue(wait_for(lambda: not d.busy))
            self.assertEqual(d.paths, files[1:])
            self.assertEqual(d.status.text(), 'Check Tailscale.')
            self.assertEqual(send.call_args.args[:2], (files, LAPTOP))
        d._show_devices(PC, [replace(LAPTOP, id='other-laptop')], '')
        self.assertEqual(d.devices.currentIndex(), -1)
        self.assertFalse(d.send.isEnabled())

    def test_clipboard_confirmation_and_tray_lifetime(self):
        d = self.dialog
        d.devices.setCurrentIndex(0)
        self.assertTrue(d.sync.isEnabled())
        with patch.object(dropwindow, 'ask', return_value=False) as confirm, \
                patch.object(clipsync.Session, 'start') as start:
            d.sync.click()
            start.assert_not_called()
            confirm.return_value = True
            d.sync.click()
            start.assert_called_once()
            d.devices.setCurrentIndex(1)
            self.assertEqual(d.bridge.session.peer, LAPTOP)
            d.close()
            self.assertIsNotNone(d.bridge.session)
            d.shutdown()
            self.assertIsNone(d.bridge.session)

    def test_offline_disabled_sync_peer_keeps_its_label(self):
        d = self.dialog
        d._show_devices(PC, [LAPTOP, PHONE, replace(PC, online=False, files=False)], '')
        self.assertIn('Offline', d.devices.itemText(2))
        self.assertFalse(d.devices.model().item(2).isEnabled())
        d.devices.setCurrentIndex(0)
        self.assertIn('Online', d.devices.currentText())
        self.assertFalse(d.images.isChecked())
        with patch.object(dropwindow, 'ask', return_value=True), patch.object(clipsync.Session, 'start'):
            d.images.click()
            d.sync.click()
            self.assertTrue(d.bridge.session.allow_images)
            self.assertFalse(d.images.isEnabled())
            self.assertIn('Waiting', d.devices.currentText())
            d.devices.setCurrentIndex(1)
            d._sync_state('connected')
            self.assertIn('text only', d.sync_note.text())
            self.assertIn('Syncing', d.devices.itemText(0))
            self.assertIn('Online', d.devices.currentText())
            d.bridge.session.images = True
            d._sync_state('connected')
            self.assertIn('text and images', d.sync_note.text())
            d.sync.click()
            self.assertFalse(d.images.isChecked())
            self.assertIn('Online', d.devices.itemText(0))

    def test_file_transfer_does_not_require_sync(self):
        d = self.dialog
        d.devices.setCurrentIndex(1)
        d._set_files((WORK / 'file.png',))
        with patch.object(drop, 'send_files', side_effect=lambda *args: args[3](1)):
            d.send.click()
            self.assertTrue(wait_for(lambda: not d.busy))
        self.assertIn('Sent 1 file', d.status.text())
        self.assertIsNone(d.bridge.session)
        self.assertFalse(d.paths)

    def test_device_cards_switch_refresh_and_offline(self):
        d = self.dialog
        d.cards[1].click()
        self.assertEqual(d.devices.currentData(), PHONE)
        self.assertEqual(d.address.text(), PHONE.address)
        d.cards[0].click()
        self.assertTrue(d.cards[0].isChecked())
        self.assertFalse(d.cards[1].isChecked())
        extra = [replace(PHONE, id=str(i), name=f'phone{i}') for i in range(4)]
        d._show_devices(PC, extra, '')
        self.assertTrue(d.devices.isVisible())
        d.devices.setCurrentIndex(3)
        self.assertEqual(d.cards[3].peer, extra[3])
        d.cards[0].click()
        self.assertEqual(list(d.cards), [0, 1, 2])
        d._show_devices(PC, [replace(PHONE, online=False, files=False)], '')
        self.assertFalse(d.cards[0].isEnabled())
        self.assertFalse(d.devices.isVisible())

    def test_localsend_is_explicit_and_pin_clears_on_destination_change(self):
        d = self.dialog
        device = replace(PHONE, files=False)
        d._show_devices(PC, [LAPTOP, device], '')
        d.cards[1].click()
        d._set_files((WORK / 'to-send',))
        self.assertFalse(d.send.isEnabled())
        d.method.setCurrentIndex(1)
        d.pin.setText('1234')
        d.cards[0].click()
        self.assertEqual(d.pin.text(), '')
        d.cards[1].click()
        self.assertTrue(d.send.isEnabled())
        with patch.object(drop, 'send_files') as tail, patch.object(localsend, 'send_files',
                side_effect=drop.Unavailable('LocalSend declined the request.')) as local:
            d.send.click()
            self.assertTrue(wait_for(lambda: not d.busy))
            self.assertEqual(local.call_args.args[1], device)
            self.assertIn('declined', d.status.text())
            tail.assert_not_called()
            self.assertTrue(d.paths)

    def test_launcher_action_and_search(self):
        from hanami.ui.launcher import LauncherWindow
        window = LauncherWindow()
        self.addCleanup(window.close)
        calls = []
        window.drop_requested.connect(lambda: calls.append('drop'))
        window.drop_button.click()
        window.search.setText('clipboard sync')
        self.assertEqual(window.shortcuts.count(), 1)
        window._open_shortcut(window.shortcuts.item(0))
        self.assertEqual(calls, ['drop', 'drop'])

    def test_burst_paints_and_releases_frames(self):
        petals = PetalBurst()
        self.addCleanup(petals.close)
        with patch.object(theme, 'motion_on', return_value=True):
            petals.throw(QPoint(120, 150))
            petals._move(0.3)
            self.assertTrue(petals._timer.isActive())
            self.assertTrue(petals._pictures)
            self.assertTrue(petals.testAttribute(Qt.WA_TransparentForMouseEvents))
            self.assertFalse(petals.grab().isNull())
            petals._move(LASTS + 1)
            self.assertFalse(petals.isVisible())
            self.assertFalse(petals._timer.isActive())
            self.assertFalse(petals._pictures)


class QuickDropTests(unittest.TestCase):
    def setUp(self):
        from hanami.ui.panel import _EdgeTab
        self.tab = _EdgeTab()
        self.dialog = dropwindow.DropWindow()
        self.quick = quickdrop.QuickDrop(self.dialog)
        self.target = dropwindow.DropTarget(self.tab, edge=self.quick.drag)
        self.paths = (WORK / 'new.png', WORK / 'video.mp4')
        self.mime = QMimeData()
        self.mime.setUrls([QUrl.fromLocalFile(str(p)) for p in self.paths])
        self.addCleanup(self.tab.close)
        self.addCleanup(self.dialog.shutdown)
        self.addCleanup(self.quick.clear)
        self.enterContext(patch.object(theme, 'motion_on', return_value=False))
        self.discover = self.enterContext(patch.object(quickdrop, 'find_devices'))
        self.send = self.enterContext(patch.object(drop, 'send_files'))

    def dispatch(self, widget, kind, pos=QPoint(3, 7)):
        handler = self.target if widget is self.tab else self.quick.target
        event = kind() if kind == QDragLeaveEvent else kind(pos, Qt.CopyAction, self.mime, Qt.LeftButton, Qt.NoModifier)
        handler.eventFilter(widget, event)
        return event.isAccepted()

    def open(self, devices=(LAPTOP, PHONE)):
        self.assertTrue(self.dispatch(self.tab, QDragEnterEvent))
        self.assertTrue(self.quick.isVisible())
        self.assertFalse(self.quick.tiles)
        self.discover.call_args.args[0](PC, devices, '')
        app.processEvents()
        self.dispatch(self.tab, QDragLeaveEvent)
        self.assertTrue(self.dispatch(self.quick, QDragEnterEvent))
        self.assertFalse(self.quick.dismiss.isActive())

    def test_drag_across_windows_only_sends_on_selected_icon(self):
        d, q = self.dialog, self.quick
        d._show_devices(PC, [LAPTOP, PHONE], '')
        d.devices.setCurrentIndex(0)
        d._set_files((WORK / 'existing.txt',))
        self.open([LAPTOP, replace(PC, online=False), PHONE, replace(PHONE, files=False)])
        self.assertEqual([peer for _, peer in q.tiles], [LAPTOP, PHONE])
        pos = q.tiles[1][0].center()
        self.dispatch(q, QDragMoveEvent, pos)
        self.assertEqual(q.selected, PHONE)
        self.assertFalse(q.grab().isNull())
        self.send.assert_not_called()
        def deliver(paths, peer, cancel, progress, meter):
            meter(48)
            progress(2)
            meter(100)
        self.send.side_effect = deliver
        self.assertTrue(self.dispatch(q, QDropEvent, pos))
        self.assertTrue(wait_for(lambda: not d.busy))
        self.assertEqual(self.send.call_args.args[:2], (self.paths, PHONE))
        self.send.assert_called_once()
        self.assertFalse(d.isVisible())
        self.assertEqual(d.paths, (WORK / 'existing.txt',))
        self.assertEqual(d.devices.currentData(), LAPTOP)
        self.assertEqual(q.percent, 100)
        self.assertFalse(q.grab().isNull())
        self.assertTrue(q.dismiss.isActive())

    def test_no_send_on_leave_blank_space_wrong_tile_or_changed_files(self):
        q = self.quick
        self.open()
        self.dispatch(q, QDragMoveEvent, q.tiles[1][0].center())
        self.dispatch(q, QDragLeaveEvent)
        self.assertTrue(wait_for(lambda: not q.isVisible()))
        for pos in (QPoint(16, 18), QPoint(40, 80)):
            self.open()
            self.dispatch(q, QDragMoveEvent, q.tiles[1][0].center())
            self.assertFalse(self.dispatch(q, QDropEvent, pos))
            self.assertFalse(q.isVisible())
        self.open()
        pos = q.tiles[1][0].center()
        self.dispatch(q, QDragMoveEvent, pos)
        self.mime.setUrls([QUrl.fromLocalFile(str(WORK / 'another.png'))])
        self.assertFalse(self.dispatch(q, QDropEvent, pos))
        self.send.assert_not_called()

    def test_loading_and_stale_discovery_cannot_target(self):
        q = self.quick
        self.dispatch(self.tab, QDragEnterEvent)
        late = self.discover.call_args.args[0]
        self.assertFalse(self.dispatch(self.tab, QDropEvent))
        self.open([PHONE])
        late(PC, [LAPTOP], '')
        app.processEvents()
        self.assertEqual(q.tiles[0][1], PHONE)
        self.assertFalse(self.dispatch(q, QDropEvent, q.tiles[0][0].center()))
        self.send.assert_not_called()

    def test_cancel_direct_and_reject_second_transfer(self):
        q = self.quick
        self.open()
        pos = q.tiles[0][0].center()
        self.dispatch(q, QDragMoveEvent, pos)
        def pending(paths, peer, cancel, progress, meter):
            meter(65)
            cancel.wait(2)
        self.send.side_effect = pending
        self.dispatch(q, QDropEvent, pos)
        self.assertTrue(wait_for(lambda: q.percent == 65))
        self.assertTrue(self.dispatch(self.tab, QDragEnterEvent))
        self.assertTrue(q.isVisible())
        self.assertFalse(self.dispatch(q, QDropEvent, pos))
        self.assertEqual(q.percent, 65)
        q.cancel.click()
        self.assertTrue(wait_for(lambda: not self.dialog.busy))
        self.assertIn('cancelled', q.info)
        self.assertEqual(q.percent, -1)
        self.send.assert_called_once()

    def test_fullscreen_at_release_blocks_send_and_dismisses_picker(self):
        q = self.quick
        self.open()
        pos = q.tiles[0][0].center()
        self.dispatch(q, QDragMoveEvent, pos)
        q.blocked = lambda: True
        self.assertFalse(self.dispatch(q, QDropEvent, pos))
        self.assertFalse(q.isVisible())
        self.send.assert_not_called()

    def test_hiding_progress_does_not_cancel_or_reopen_it(self):
        q = self.quick
        self.open()
        q.paths = ()
        q._progress(10, 'Sending', False)
        q.suppress()
        q._progress(100, 'Done', True)
        self.assertFalse(q.isVisible())
        self.assertFalse(q.dismiss.isActive())

    def test_pending_confirmation_and_new_drag_on_progress_popup(self):
        q, d = self.quick, self.dialog
        self.open()
        pos = q.tiles[0][0].center()
        self.dispatch(q, QDragMoveEvent, pos)
        def pending(paths, peer, cancel, progress, meter):
            meter(drop.CONFIRMING)
            cancel.wait(3)
        self.send.side_effect = pending
        self.assertTrue(self.dispatch(q, QDropEvent, pos))
        self.assertTrue(wait_for(lambda: q.percent == drop.CONFIRMING))
        self.assertIn('confirm delivery', q.info)
        self.assertNotIn('99%', d.status.text())
        self.assertTrue(self.dispatch(q, QDragEnterEvent))
        self.discover.call_args.args[0](PC, [PHONE], '')
        self.assertTrue(wait_for(lambda: len(q.tiles) == 1))
        self.assertEqual(q.tiles[0][1], PHONE)
        self.assertFalse(self.dispatch(q, QDropEvent, q.tiles[0][0].center()))
        self.assertTrue(q.cancel.isVisible())
        q.cancel.click()
        self.assertTrue(wait_for(lambda: not d.busy))
        self.send.assert_called_once()

    def test_timeout_during_second_drag_requires_fresh_entry_and_shows_warning(self):
        q, d = self.quick, self.dialog
        self.open([PHONE])
        pos = q.tiles[0][0].center()
        self.dispatch(q, QDragMoveEvent, pos)
        with patch.object(threading.Thread, 'start'):
            self.assertTrue(self.dispatch(q, QDropEvent, pos))
        d._percent(d.cancel, drop.CHECK_FOLDER)
        self.assertIn('Taildrop folder', q.info)
        self.assertTrue(q.cancel.isVisible())
        self.assertFalse(q.grab().isNull())
        self.assertTrue(self.dispatch(q, QDragEnterEvent))
        late = self.discover.call_args.args[0]
        d._finish(d.cancel, 'Delivery unconfirmed. Check the receiving device before retrying.')
        late(PC, [PHONE], '')
        app.processEvents()
        self.assertFalse(q.paths or q.tiles or q.selected or d.busy)
        self.assertIn('unconfirmed', q.info)
        self.assertFalse(self.dispatch(q, QDropEvent, pos))
        self.open([PHONE])
        self.assertEqual(q.tiles[0][1], PHONE)
        self.send.assert_not_called()

    def test_both_edges_on_negative_monitor_and_page_turn(self):
        q = self.quick
        peers = [replace(LAPTOP, id=str(i), name='PC' + str(i)) for i in range(14)]
        self.open(peers)
        q.area = QRect(-1400, -550, 1220, 590)
        for left in (True, False):
            q.left, q.anchor = left, -524
            q._layout()
            self.assertTrue(q.area.contains(q.geometry()))
            self.assertEqual(q.x(), -1400 if left else -180 - q.width())
        self.dispatch(q, QDragMoveEvent, q.arrows[1].center())
        self.assertTrue(wait_for(lambda: q.page == 1))
        self.assertIsNone(q.selected)
        self.assertEqual(q.tiles[-1][1], peers[-1])
        self.assertFalse(q.grab().isNull())
        self.send.assert_not_called()


if __name__ == '__main__':
    unittest.main()
