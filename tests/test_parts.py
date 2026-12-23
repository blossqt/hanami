r"""An update made from the version already here (parts.py): what is fetched, and that anything
wrong is refused. Against a stand-in for GitHub on this PC, with build/release.py's own list.

    %LOCALAPPDATA%\HanamiBuild\venv\Scripts\python.exe tests\test_parts.py
"""

import hashlib
import http.server
import importlib.util
import json
import os
import random
import shutil
import sys
import tempfile
import threading
import unittest
import zipfile
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'app'))

from hanami import parts, releases   # noqa: E402

spec = importlib.util.spec_from_file_location('release', ROOT / 'build' / 'release.py')
release = importlib.util.module_from_spec(spec)
spec.loader.exec_module(release)

WORK = Path(tempfile.mkdtemp(prefix='hanami-parts-'))
SENT = []


class Ranges(http.server.BaseHTTPRequestHandler):
    """Serves WORK's files, whole or by range, each after a redirect - as GitHub does."""
    protocol_version = 'HTTP/1.1'

    def do_GET(self):
        if self.path.startswith('/go/'):
            self.send_response(302)
            self.send_header('Location', self.path[3:])
            self.send_header('Content-Length', '0')
            return self.end_headers()
        data, asked = (WORK / self.path[1:]).read_bytes(), self.headers.get('Range')
        if asked and whole is False:
            start, end = (int(n) for n in asked.removeprefix('bytes=').split('-'))
            self.send_response(206)
            self.send_header('Content-Range', f'bytes {start}-{end}/{len(data)}')
            data = data[start:end + 1]
        else:
            self.send_response(200)
        SENT.append(len(data))
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


whole = False
server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Ranges)
threading.Thread(target=server.serve_forever, daemon=True).start()
SITE = f'http://127.0.0.1:{server.server_address[1]}'
os.environ['HANAMI_RELEASE_SITE'] = SITE


def noise(size: int, seed: int) -> bytes:
    return random.Random(seed).randbytes(size)


OLD = {'App.exe': noise(300_000, 1), 'lib/qt.dll': noise(3_000_000, 2), 'lib/words.txt': b'same ' * 9000,
       'lib/gone.txt': b'old', 'lib/size.bin': noise(5000, 3)}
NEW = {'App.exe': noise(310_000, 4), 'lib/qt.dll': OLD['lib/qt.dll'], 'lib/words.txt': OLD['lib/words.txt'],
       'lib/size.bin': noise(5000, 5), 'new/words.txt': b'new words ' * 200_000, 'new/empty.txt': b''}


class PartsTest(unittest.TestCase):
    def setUp(self):
        global whole
        whole = False
        SENT.clear()
        self.have, self.staged = WORK / 'have', WORK / 'staged'
        for folder in (self.have, self.staged):
            shutil.rmtree(folder, ignore_errors=True)
        for name, data in OLD.items():
            (self.have / name).parent.mkdir(parents=True, exist_ok=True)
            (self.have / name).write_bytes(data)
        self.zip = WORK / 'App-2.0.0-win64.zip'
        with zipfile.ZipFile(self.zip, 'w', zipfile.ZIP_DEFLATED) as zf:
            for name, data in NEW.items():
                zf.writestr(f'App/{name}', data)
        self.listing = release.list_files(self.zip)
        self.asset = self.described()

    def described(self) -> releases.Asset:
        listing = releases.Asset(self.listing.name, *release.digest(self.listing), f'{SITE}/go/{self.listing.name}')
        return releases.Asset(self.zip.name, *release.digest(self.zip), f'{SITE}/go/{self.zip.name}', listing)

    def made(self) -> dict:
        return {p.relative_to(self.staged).as_posix(): p.read_bytes() for p in self.staged.rglob('*') if p.is_file()}

    def test_only_what_changed_is_fetched(self):
        seen = []
        parts.build(self.asset, self.have, self.staged, lambda *said: seen.append(said))
        self.assertEqual(self.made(), NEW)
        self.assertLess(sum(SENT), 400_000)                     # not the 3 MB that stayed the same
        self.assertEqual(seen[-1][1], seen[-1][2])

    def test_a_damaged_installed_file_is_fetched_afresh(self):
        damaged = bytearray(OLD['lib/words.txt'])
        damaged[100] ^= 1
        (self.have / 'lib/words.txt').write_bytes(damaged)
        parts.build(self.asset, self.have, self.staged)
        self.assertEqual(self.made(), NEW)

    def test_what_is_not_as_signed_is_refused(self):
        body = json.loads(self.listing.read_text())
        self.listing.write_text(json.dumps(body))               # another list than the one signed for
        with self.assertRaisesRegex(releases.ReleaseError, 'signed'):
            parts.build(self.asset, self.have, self.staged)
        body['files'][0]['sha256'] = hashlib.sha256(b'something else').hexdigest()
        self.listing.write_text(json.dumps(body))
        with self.assertRaisesRegex(releases.ReleaseError, 'did not match'):
            parts.build(self.described(), self.have, self.staged)
        for name in ('../out.txt', 'C:/out.txt', 'lib\\out.txt', '/out.txt', 'a//b', ''):
            body['files'][0]['name'] = name
            self.listing.write_text(json.dumps(body))
            with self.subTest(name), self.assertRaisesRegex(releases.ReleaseError, 'malformed'):
                parts.build(self.described(), self.have, self.staged)

    def test_the_whole_is_left_to_the_installer(self):
        with self.assertRaisesRegex(releases.ReleaseError, 'no list'):
            parts.build(replace(self.asset, listing=None), self.have, self.staged)
        (self.have / 'lib/qt.dll').unlink()
        with self.assertRaisesRegex(releases.ReleaseError, 'Most'):
            parts.build(self.asset, self.have, self.staged)

    def test_a_server_that_sends_the_whole_file_is_refused(self):
        global whole
        whole = True
        with self.assertRaisesRegex(releases.ReleaseError, 'part'):
            parts.build(self.asset, self.have, self.staged)

    def test_cancelling_stops_it(self):
        cancel = threading.Event()
        cancel.set()
        with self.assertRaisesRegex(releases.ReleaseError, 'Cancelled'):
            parts.build(self.asset, self.have, self.staged, cancel=cancel)


if __name__ == '__main__':
    try:
        unittest.main(verbosity=2)
    finally:
        shutil.rmtree(WORK, ignore_errors=True)
