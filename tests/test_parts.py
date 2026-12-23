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
import time
import unittest
import zipfile
from dataclasses import replace
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'app'))

from hanami import parts, releases   # noqa: E402

spec = importlib.util.spec_from_file_location('release', ROOT / 'build' / 'release.py')
release = importlib.util.module_from_spec(spec)
spec.loader.exec_module(release)

WORK = Path(tempfile.mkdtemp(prefix='hanami-parts-'))
SENT, CAME = [], []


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
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        if cuts and len(data) > cuts[0]:                        # the connection drops part-way
            data = data[:cuts.pop(0)]
            self.close_connection = True
        SENT.append(len(data))
        CAME.append(self.client_address)
        if not rate:
            return self.wfile.write(data)
        # A weak line: an answer takes a while, and each connection is slow - the first ones to
        # carry the file nearly stuck, though never silent.
        if not hasattr(self, 'mine'):
            ways.append(self)
            self.mine = 1500 if len(ways) in stuck else rate
        time.sleep(0.14)
        for at in range(0, len(data), step := max(1, self.mine // 20)):
            self.wfile.write(data[at:at + step])
            time.sleep(0.05)

    def log_message(self, *args):
        pass


whole, cuts, rate, ways, stuck = False, [], 0, [], ()
server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Ranges)
threading.Thread(target=server.serve_forever, daemon=True).start()
SITE = f'http://127.0.0.1:{server.server_address[1]}'
os.environ['HANAMI_RELEASE_SITE'] = SITE


releases.PAUSES = (0.01,)


def noise(size: int, seed: int) -> bytes:
    return random.Random(seed).randbytes(size)


OLD = {'App.exe': noise(300_000, 1), 'lib/qt.dll': noise(3_000_000, 2), 'lib/words.txt': b'same ' * 9000,
       'lib/gone.txt': b'old', 'lib/size.bin': noise(5000, 3)}
NEW = {'App.exe': noise(310_000, 4), 'lib/qt.dll': OLD['lib/qt.dll'], 'lib/words.txt': OLD['lib/words.txt'],
       'lib/size.bin': noise(5000, 5), 'new/words.txt': b'new words ' * 200_000, 'new/empty.txt': b''}


class PartsTest(unittest.TestCase):
    def setUp(self):
        global whole, rate
        whole, rate = False, 0
        ways.clear()
        SENT.clear()
        CAME.clear()
        cuts.clear()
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
        # The whole of it is still fetched from one, and gone on with by passing over what is here
        folder = WORK / 'downloads-whole'
        self.assertEqual(releases.download(self.asset, folder).read_bytes(), self.zip.read_bytes())
        (folder / self.zip.name).unlink()
        (folder / (self.zip.name + '.part')).write_bytes(self.zip.read_bytes()[:1_234_567])
        self.assertEqual(releases.download(self.asset, folder).read_bytes(), self.zip.read_bytes())

    def test_a_connection_that_drops_is_made_again(self):
        cuts.extend([100, 100_000, 50_000])
        parts.build(self.asset, self.have, self.staged)
        self.assertEqual(self.made(), NEW)
        self.assertEqual(cuts, [])

    def test_cancel_on_last_parallel_piece_keeps_a_resumable_file(self):
        folder = WORK / 'last-piece'
        cancel = threading.Event()
        with self.assertRaisesRegex(releases.ReleaseError, 'Cancelled'):
            releases.download(self.asset, folder, lambda done, total: done == total and cancel.set(), cancel)
        self.assertFalse((folder / self.zip.name).exists())
        self.assertEqual((folder / (self.zip.name + '.part')).stat().st_size, self.asset.size)
        SENT.clear()
        with self.assertRaisesRegex(releases.ReleaseError, 'Cancelled'):
            releases.download(self.asset, folder, cancel=cancel)
        self.assertEqual(releases.download(self.asset, folder).read_bytes(), self.zip.read_bytes())
        with self.assertRaisesRegex(releases.ReleaseError, 'Cancelled'):
            releases.download(self.asset, folder, cancel=cancel)
        self.assertEqual(SENT, [])

    def test_cancel_on_last_changed_file(self):
        cancel = threading.Event()

        def progress(stage, done, total):
            if stage == 'download' and done == total:
                cancel.set()

        with self.assertRaisesRegex(releases.ReleaseError, 'Cancelled'):
            parts.build(self.asset, self.have, self.staged, progress, cancel)

    def test_a_whole_download_goes_on_from_where_it_was(self):
        folder = WORK / 'downloads'
        shutil.rmtree(folder, ignore_errors=True)
        cancel = threading.Event()
        cuts.extend([300_000, 200_000])                         # dropped twice, then cancelled
        with self.assertRaisesRegex(releases.ReleaseError, 'Cancelled'), \
                mock.patch.object(releases, 'PIECE_MOST', releases.PIECE):
            releases.download(self.asset, folder, lambda done, _: done > 1_000_000 and cancel.set(), cancel)
        kept = (folder / (self.zip.name + '.part')).stat().st_size
        self.assertGreater(kept, 1_000_000)
        (folder / 'App-1.0.0-win64.zip.part').write_bytes(b'an older one')
        self.assertEqual(cuts, [])
        time.sleep(0.5)                                         # (what was under way for it is over)
        SENT.clear()
        seen = []
        got = releases.download(self.asset, folder, lambda *said: seen.append(said))
        self.assertEqual(got.read_bytes(), self.zip.read_bytes())
        self.assertEqual(seen[0], (kept, self.asset.size))
        self.assertEqual(sum(SENT), self.asset.size - kept)
        self.assertEqual([p.name for p in folder.iterdir()], [self.zip.name])

    def test_one_kept_that_is_damaged_is_not_believed_and_not_kept(self):
        folder = WORK / 'downloads'
        shutil.rmtree(folder, ignore_errors=True)
        folder.mkdir()
        (folder / (self.zip.name + '.part')).write_bytes(b'x' * 1000)
        with self.assertRaisesRegex(releases.ReleaseError, 'did not match'):
            releases.download(self.asset, folder)
        self.assertEqual(list(folder.iterdir()), [])
        self.assertEqual(releases.download(self.asset, folder).read_bytes(), self.zip.read_bytes())

    def test_without_a_connection_it_says_so_soon(self):
        gone = replace(self.asset, url='http://127.0.0.1:9/x', listing=replace(self.asset.listing, url=f'{SITE}/x'))
        site, os.environ['HANAMI_RELEASE_SITE'] = os.environ['HANAMI_RELEASE_SITE'], 'http://127.0.0.1:9'
        try:
            with self.assertRaises(releases.Offline):
                releases.download(gone, WORK / 'downloads-offline')
        finally:
            os.environ['HANAMI_RELEASE_SITE'] = site

    def test_one_at_a_time_hanami_first_then_the_smallest(self):
        line, order, cancel = releases.Line(), [], threading.Event()
        big = line.join(False, 200)
        line.wait(big)
        places = {'hanami': line.join(True, 46), 'small': line.join(False, 85), 'big': big}

        def go(name):
            line.wait(places[name])
            order.append(name)
            line.leave(places[name])

        threads = [threading.Thread(target=go, args=(name,)) for name in ('big', 'small', 'hanami')]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(5)
        self.assertEqual(order, ['hanami', 'small', 'big'])
        line.join(True, 1)
        told = []
        cancel.set()
        with self.assertRaisesRegex(releases.ReleaseError, 'Cancelled'):
            line.wait(line.join(False, 1), cancel, lambda: told.append(1))

    def test_a_crawling_connection_is_replaced(self):
        """2026-12-23, on a ship: 0.1 Mbps, never silent for a minute, beside a browser's 26."""
        global rate, stuck
        rate, stuck = 400_000, (1, 3)
        with mock.patch.multiple(releases, WATCH=0.5, CRAWL=20_000):
            began = time.monotonic()
            got = releases.download(self.asset, WORK / 'downloads-weak')
        self.assertEqual(got.read_bytes(), self.zip.read_bytes())
        self.assertLess(time.monotonic() - began, 12)           # (at 1.5 KB/s: over half an hour)
        self.assertGreater(len(ways), 4)

    def test_a_connection_is_changed_before_it_has_brought_much(self):
        """That ship cut each connection to 5 KB/s after some 20 MB."""
        with mock.patch.multiple(releases, CARRY=700_000, PIECE_MOST=releases.PIECE):
            got = releases.download(self.asset, WORK / 'downloads-carry')
        self.assertEqual(got.read_bytes(), self.zip.read_bytes())
        self.assertGreaterEqual(len(set(CAME)), 6)

    def test_a_line_that_is_only_slow_gets_there(self):
        """No connection is any better: each is given longer, and nothing is fetched for nothing."""
        global rate, stuck
        rate, stuck = 15_000, ()
        small = releases.Asset('App-2.0.0-win64.zip', 60_000, hashlib.sha256(self.zip.read_bytes()[:60_000]).hexdigest(),
                               f'{SITE}/small')
        (WORK / 'small').write_bytes(self.zip.read_bytes()[:60_000])
        with mock.patch.multiple(releases, WATCH=0.4, CRAWL=20_000):
            releases.download(small, WORK / 'downloads-slow')
        self.assertLess(len(ways), 6)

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
