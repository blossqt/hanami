"""An HTTPS LocalSend v2 receiver on loopback. No Tailscale daemon or personal devices."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import json
import os
import shutil
import ssl
import subprocess
import sys
import tempfile
import threading
import unittest
from urllib.parse import parse_qs, urlsplit
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))
from hanami import drop, localsend

PC = drop.Peer('pc', '127.0.0.2', 'sender', 'Windows', 1)
PHONE = drop.Peer('phone', '127.0.0.1', 'phone', 'Android', 1)


class Receiver(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        route = urlsplit(self.path)
        params = parse_qs(route.query)
        body = self.rfile.read(int(self.headers.get('Content-Length', '0')))
        self.server.requests.append((route.path, params, body))
        status, reply = 200, b''
        if route.path == '/api/localsend/v2/prepare-upload':
            data = json.loads(body)
            tokens = {key: 'token +&' for key in data['files']}
            if self.server.partial:
                tokens.popitem()
            reply = json.dumps(dict(sessionId='test session', files=tokens)).encode()
            status = self.server.status
        elif route.path == '/api/localsend/v2/upload':
            status = self.server.upload_status
        elif route.path != '/api/localsend/v2/cancel':
            status = 404
        self.send_response(status)
        self.send_header('Content-Length', str(len(reply)))
        self.end_headers()
        self.wfile.write(reply)


class LocalSendTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        openssl = shutil.which('openssl') or str(Path(os.environ.get('ProgramFiles', '')) / 'Git/usr/bin/openssl.exe')
        if not Path(openssl).is_file():
            raise unittest.SkipTest('OpenSSL is required for a temporary loopback certificate.')
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        folder = Path(temp.name)
        key, cert = folder / 'test.key', folder / 'test.pem'
        config = folder / 'test.cnf'
        config.write_text('[req]\ndistinguished_name=dn\n[dn]\n')
        subprocess.run([openssl, 'req', '-config', str(config), '-x509', '-newkey', 'rsa:2048',
                        '-nodes', '-keyout', str(key), '-out', str(cert), '-days', '1',
                        '-subj', '/CN=LocalSend test'], capture_output=True, check=True, creationflags=drop._FLAGS)
        server = cls.server = ThreadingHTTPServer((PHONE.address, 0), Receiver)
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        tls.load_cert_chain(cert, key)
        server.socket = tls.wrap_socket(server.socket, server_side=True)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        cls.addClassCleanup(server.server_close)
        cls.addClassCleanup(server.shutdown)
        cls.paths = [folder / 'one & two.txt', folder / 'empty.jpg']
        cls.paths[0].write_bytes(b'example' * 65536)
        cls.paths[1].write_bytes(b'')

    def setUp(self):
        self.server.requests = []
        self.server.status = self.server.upload_status = 200
        self.server.partial = False
        self.enterContext(patch.object(localsend, '_PORT', self.server.server_port))
        self.enterContext(patch.object(drop, 'devices', return_value=(PC, [PHONE])))
        self.verify = self.enterContext(patch.object(drop, 'verify', return_value=True))
        self.done, self.meters = [], []
        self.cancel = threading.Event()

    def send(self):
        localsend.send_files(self.paths, PHONE, self.cancel, self.done.append, self.meters.append, '1234')

    def test_confirmation_and_multifile(self):
        self.send()
        self.assertEqual(self.done, [1, 2])
        self.assertEqual(self.meters[0], drop.AWAITING_ACCEPT)
        self.assertEqual(self.meters[-2:], [drop.CONFIRMING, 100])
        request, first, last = self.server.requests
        self.assertEqual(request[1], {'pin': ['1234']})
        files = json.loads(request[2])['files']
        for path, (key, item), upload in zip(self.paths, files.items(), (first, last)):
            self.assertEqual(item['fileName'], path.name)
            self.assertEqual(item['size'], len(upload[2]))
            self.assertEqual(upload[1], {'sessionId': ['test session'], 'fileId': [key], 'token': ['token +&']})
            self.assertEqual(upload[2], path.read_bytes())

    def test_decline_pin_and_busy_never_upload(self):
        for status in (204, 401, 403, 409, 429):
            self.server.status = status
            with self.assertRaises(drop.Unavailable):
                self.send()
        self.assertEqual(len(self.server.requests), 5)
        self.assertFalse(self.done)

    def test_partial_approval_does_not_expose_file_bytes(self):
        self.server.partial = True
        with self.assertRaisesRegex(drop.Unavailable, 'not accept all'):
            self.send()
        self.assertEqual([r[0].rsplit('/', 1)[1] for r in self.server.requests], ['prepare-upload', 'cancel'])
        self.assertFalse(self.done)

    def test_failed_upload_does_not_report_success(self):
        self.server.upload_status = 500
        with self.assertRaises(drop.Unavailable):
            self.send()
        self.assertNotIn(100, self.meters)
        self.assertFalse(self.done)
        self.assertTrue(self.server.requests[-1][0].endswith('/cancel'))

    def test_identity_rechecked_before_names_or_pin(self):
        self.verify.side_effect = [True, False]
        with self.assertRaisesRegex(drop.Unavailable, 'changed'):
            self.send()
        self.assertFalse(self.server.requests)
