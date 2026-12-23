"""What each suite app's newest release is, and whether to believe it.

Every suite app publishes its releases on GitHub the same way (Grabbit's and
Homework Hub's arrangement, and build/release.py's): beside the Windows file,
each release carries

    latest.json        which version it is, and the file's name, size and SHA-256
    latest.json.sig    an Ed25519 signature over latest.json's exact bytes

Hanami fetches the manifest from GitHub's stable "latest release" address, and
its signature from the release the manifest names (see latest()), and believes
the manifest only when the signature checks out against the public key in the
catalog. A download is then believed only if its size and SHA-256 are the ones
the signed manifest gives. So nobody who got into a GitHub account - or between
this PC and GitHub - can get Hanami to install anything the app's own release
key didn't sign.

A check is kept light, for slow connections: every app is asked about at once (latest_all), over
connections that are kept open between requests, and a release already verified since Hanami
started is not fetched again - the "latest release" address answers with the version it leads to.
"""

from __future__ import annotations

import base64
import hashlib
import http.client
import json
import os
import re
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from . import __version__, ed25519
from .catalog import SuiteApp

MANIFEST_NAME = 'latest.json'
SIGNATURE_NAME = 'latest.json.sig'
SCHEMA = 1

_VERSION = re.compile(r'^v?(\d+)\.(\d+)\.(\d+)$')
_HEX32 = re.compile(r'^[0-9a-f]{64}$')
_FILE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._-]*$')

# For tests: a stand-in site and the key it signs with. The key is ignored
# unless the site is set, so nothing a user does by accident points Hanami
# anywhere but GitHub, or makes it trust another key.
ENV_SITE, ENV_KEY = 'HANAMI_RELEASE_SITE', 'HANAMI_RELEASE_KEY'


class ReleaseError(RuntimeError):
    """Why a check or an install cannot go ahead, in words fit to show."""


class Offline(ReleaseError):
    """The connection gave out: nothing is wrong with the release, and trying again may work."""


def parse_version(text) -> tuple | None:
    match = _VERSION.match(str(text or '').strip())
    return tuple(int(part) for part in match.groups()) if match else None


def is_newer(candidate, current) -> bool:
    """Compared as numbers, so 1.10.0 is newer than 1.9.0."""
    a, b = parse_version(candidate), parse_version(current)
    return a is not None and b is not None and a > b


def _test_site() -> str:
    return os.environ.get(ENV_SITE, '').strip().rstrip('/')


def site(app: SuiteApp) -> str:
    return f'{_test_site()}/{app.repo}' if _test_site() else f'https://github.com/{app.repo}'


def public_key(app: SuiteApp) -> str:
    override = os.environ.get(ENV_KEY, '').strip().lower()
    if _test_site() and _HEX32.match(override):
        return override
    return app.public_key


@dataclass(frozen=True)
class Asset:
    name: str
    size: int
    sha256: str
    url: str
    listing: 'Asset | None' = None      # the list of the files in it (parts.py); None if it has none


@dataclass(frozen=True)
class Release:
    app: str
    version: str
    published_at: str
    notes: str
    asset: Asset | None         # the Windows file; None if this release has none

    def page(self, app: SuiteApp) -> str:
        return f'https://github.com/{app.repo}/releases/tag/v{self.version}'


def verify_and_parse(app: SuiteApp, manifest: bytes, signature, key: str | None = None) -> Release:
    """Check the signature first, and only then read a word of the contents."""
    key = public_key(app) if key is None else key
    if not _HEX32.match(key or ''):
        raise ReleaseError(f'Hanami has no release key for {app.name} yet.')
    try:
        raw = base64.b64decode(signature.strip() if isinstance(signature, (bytes, str)) else b'',
                               validate=True)
    except (ValueError, TypeError):
        raise ReleaseError(f'{app.name}’s release signature is unreadable.') from None
    if not ed25519.verify(bytes.fromhex(key), manifest, raw):
        raise ReleaseError(f'{app.name}’s release signature does not match, so it cannot be trusted.')
    try:
        body = json.loads(manifest.decode('utf-8'))
    except (UnicodeDecodeError, ValueError):
        raise ReleaseError(f'{app.name}’s release description is unreadable.') from None
    if not isinstance(body, dict) or body.get('schema') != SCHEMA or body.get('app') != app.manifest_app:
        raise ReleaseError(f'The release found for {app.name} is for a different app, or a newer format.')
    version = str(body.get('version') or '')
    if parse_version(version) is None:
        raise ReleaseError(f'{app.name}’s release has no usable version.')
    entry, asset = body.get('desktop'), None
    if entry is not None:
        if not isinstance(entry, dict):
            raise ReleaseError(f'{app.name}’s release is malformed.')
        name = str(entry.get('file') or '')
        sha = str(entry.get('sha256') or '').lower()
        try:
            size = int(entry.get('size'))
        except (TypeError, ValueError):
            size = -1
        if not _FILE.match(name) or not _HEX32.match(sha) or size <= 0:
            raise ReleaseError(f'{app.name}’s release is missing its file, size or hash.')
        folder = f'{site(app)}/releases/download/v{version}'
        asset = Asset(name, size, sha, f'{folder}/{name}', _listing(entry.get('files'), folder))
    return Release(app=app.name, version=version, published_at=str(body.get('published_at') or ''),
                   notes=str(body.get('notes') or '')[:4000], asset=asset)


def _listing(entry, folder: str) -> Asset | None:
    """The list of a release's files. One that is missing or odd only means the whole file is fetched."""
    if not isinstance(entry, dict):
        return None
    name, sha, size = str(entry.get('file') or ''), str(entry.get('sha256') or '').lower(), entry.get('size')
    if not _FILE.match(name) or not _HEX32.match(sha) or type(size) is not int or not 0 < size <= MOST:
        return None
    return Asset(name, size, sha, f'{folder}/{name}')


# ------------------------------------------------------------------- fetching

def open_url(url: str, timeout: float):
    request = urllib.request.Request(url, headers={'User-Agent': f'Hanami/{__version__}'})
    context = ssl.create_default_context() if url.startswith('https:') else None
    return urllib.request.urlopen(request, timeout=timeout, context=context)


MOST = 1 << 20                  # a manifest is a few hundred bytes
WORKERS = 4                     # how many apps are asked about at once
REDIRECTS = (301, 302, 303, 307, 308)
_LEADS_TO = re.compile(r'/releases/download/v(\d+\.\d+\.\d+)/' + re.escape(MANIFEST_NAME) + '$')

# Releases verified since Hanami started: (repo, key, version) -> Release.
_verified: dict[tuple, 'Release'] = {}


class Connections:
    """Connections kept open from one request to the next, one to each host. Opening one is most of
    what a small file costs on a slow connection, and a release's two files take five requests.
    For one thread at a time."""

    def __init__(self, timeout: float) -> None:
        self.timeout = timeout
        self._open: dict[tuple, http.client.HTTPConnection] = {}
        self._context = None

    def __enter__(self) -> 'Connections':
        return self

    def __exit__(self, *_) -> None:
        self.close()

    def close(self) -> None:
        for connection in self._open.values():
            connection.close()
        self._open.clear()

    def _connect(self, scheme: str, host: str, port: int | None) -> http.client.HTTPConnection:
        if scheme != 'https':
            return http.client.HTTPConnection(host, port, timeout=self.timeout)
        if self._context is None:
            self._context = ssl.create_default_context()
        proxy = '' if urllib.request.proxy_bypass(host) else urllib.request.getproxies().get('https', '')
        if not proxy:
            return http.client.HTTPSConnection(host, port, timeout=self.timeout, context=self._context)
        via = urllib.parse.urlsplit(proxy if '://' in proxy else f'http://{proxy}')
        connection = http.client.HTTPSConnection(via.hostname, via.port or 80, timeout=self.timeout,
                                                 context=self._context)
        headers = {}
        if via.username:
            login = f'{urllib.parse.unquote(via.username)}:{urllib.parse.unquote(via.password or "")}'
            headers['Proxy-Authorization'] = 'Basic ' + base64.b64encode(login.encode()).decode()
        connection.set_tunnel(host, port or 443, headers)
        return connection

    def ask(self, url: str) -> tuple[int, str, bytes]:
        """One request: its status, where it leads (a redirect's address, or ''), and its body."""
        connection, response = self._send(url, {})
        body = response.read(MOST)
        if not response.isclosed():                 # more than is wanted: not left half read
            connection.close()
        return response.status, self._leads(url, response), body

    @staticmethod
    def _leads(url: str, response) -> str:
        where = response.getheader('Location') if response.status in REDIRECTS else ''
        return urllib.parse.urljoin(url, where) if where else ''

    def stream(self, url: str, start: int, end: int) -> tuple:
        """Part of a file, from start up to end, wherever its address leads: that address (to ask
        for the next part at), and its bytes as they arrive - to be read to the end."""
        for _ in range(6):
            connection, response = self._send(url, {'Range': f'bytes={start}-{end - 1}'})
            where = self._leads(url, response)
            if not where:
                break
            response.read(MOST)
            url = where
        said = response.getheader('Content-Range') or ''
        if response.status == 429 or response.status >= 500:
            connection.close()
            raise ConnectionError(f'GitHub answered {response.status}')         # for now: worth trying again
        if response.status == 200 and start == 0 and response.getheader('Content-Length') == str(end):
            return url, iter(lambda: response.read(1 << 16), b'')           # all of it, as asked for
        if response.status != 206 or not said.startswith(f'bytes {start}-{end - 1}/'):
            connection.close()
            raise ReleaseError('GitHub did not send the part of the release asked for.')
        return url, iter(lambda: response.read(1 << 16), b'')

    def _send(self, url: str, headers: dict) -> tuple:
        """Ask, and wait for the answer to begin: the connection it is on, and the answer."""
        parts = urllib.parse.urlsplit(url)
        if parts.scheme != 'https' and not (_test_site() and url.startswith(_test_site() + '/')):
            raise ValueError('not a secure address')
        key = (parts.scheme, parts.hostname, parts.port)
        path = (parts.path or '/') + (f'?{parts.query}' if parts.query else '')
        while True:
            kept = self._open.get(key)
            connection = kept or self._connect(*key)
            self._open[key] = connection
            try:
                connection.request('GET', path, headers={'User-Agent': f'Hanami/{__version__}', **headers})
                return connection, connection.getresponse()
            except (OSError, http.client.HTTPException) as error:
                connection.close()
                self._open.pop(key, None)
                # One kept open may have been closed by the server since: once more, on a new one.
                if kept is None or isinstance(error, TimeoutError):
                    raise

    def fetch(self, url: str) -> bytes:
        """A file, wherever its address leads."""
        for _ in range(6):
            status, where, body = self.ask(url)
            if where:
                url = where
            elif status == 200:
                return body
            else:
                raise urllib.error.HTTPError(url, status, 'refused', None, None)
        raise ValueError('too many redirects')


def _named_version(manifest: bytes) -> str | None:
    """The version a manifest says it is, before it is believed - only to know which release's
    signature to fetch for it, so only as plain numbers."""
    try:
        version = parse_version(json.loads(manifest.decode('utf-8')).get('version'))
    except (UnicodeDecodeError, ValueError, AttributeError):
        return None
    return '.'.join(map(str, version)) if version else None


def latest(app: SuiteApp, timeout: float = 30, connections: Connections | None = None) -> Release:
    """The app's newest release, verified. Raises ReleaseError and nothing else.

    The signature is fetched from the release the manifest names, not from the "latest release"
    address as the manifest is: GitHub caches the two files apart, and for a few minutes after a
    release one can be the new release's and the other the last one's - a pair that would never
    match, and would look like a forgery."""
    if connections is None:
        with Connections(timeout) as connections:
            return latest(app, timeout, connections)
    key = public_key(app)
    base = f'{site(app)}/releases/latest/download'
    try:
        status, where, manifest = connections.ask(f'{base}/{MANIFEST_NAME}')
        if where:
            leads_to = _LEADS_TO.search(urllib.parse.urlsplit(where).path)
            known = _verified.get((app.repo, key, leads_to.group(1))) if leads_to else None
            if known is not None:
                return known                    # one small answer, and nothing more to fetch
            manifest = connections.fetch(where)
        elif status != 200:
            raise urllib.error.HTTPError(base, status, 'refused', None, None)
        named = _named_version(manifest)
        try:
            signature = connections.fetch(f'{site(app)}/releases/download/v{named}/{SIGNATURE_NAME}' if named
                                          else f'{base}/{SIGNATURE_NAME}')
        except urllib.error.HTTPError as error:
            if error.code != 404 or not named:
                raise
            signature = connections.fetch(f'{base}/{SIGNATURE_NAME}')
    except urllib.error.HTTPError as error:
        if error.code == 404:
            raise ReleaseError(f'{app.name} has no release yet.') from None
        if error.code in (403, 429):
            raise ReleaseError('GitHub’s rate limit was reached. Try again in an hour.') from None
        raise ReleaseError(f'GitHub answered {error.code}.') from None
    except (OSError, http.client.HTTPException, ValueError):
        raise ReleaseError('GitHub could not be reached. Check the internet connection.') from None
    try:
        release = verify_and_parse(app, manifest, signature, key)
        _verified[(app.repo, key, release.version)] = release
        return release
    except ReleaseError:
        raise
    except Exception as error:                  # a bug here must not take Hanami down
        raise ReleaseError(f'{app.name}’s release could not be read: {error}') from None


def latest_all(apps, timeout: float = 30) -> dict:
    """Each app's newest release, or in words why there is none to show: name -> Release or str.
    Several are asked about at once, so one that is slow to answer holds up no other."""
    waiting, results = list(apps), {}
    lock = threading.Lock()

    def work() -> None:
        with Connections(timeout) as connections:
            while True:
                with lock:
                    if not waiting:
                        return
                    app = waiting.pop(0)
                try:
                    results[app.name] = latest(app, timeout, connections)
                except ReleaseError as error:
                    results[app.name] = str(error)
                except Exception as error:  # noqa: BLE001 - a bug here must not take Hanami down
                    results[app.name] = f'The update check failed: {error}'

    count = min(WORKERS, len(waiting))
    with ThreadPoolExecutor(max(1, count), thread_name_prefix='hanami-check') as pool:
        for _ in range(count):
            pool.submit(work)
    return results


def file_digest(path: Path) -> tuple:
    digest, size = hashlib.sha256(), 0
    with Path(path).open('rb') as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b''):
            digest.update(chunk)
            size += len(chunk)
    return size, digest.hexdigest()


class Line:
    """Whose turn it is to download: one at a time, as a weak connection shared by four apps finishes
    none of them. Hanami itself first, then what is smallest - one that comes later with less to
    fetch goes ahead of one under way, which goes on where it was."""

    def __init__(self) -> None:
        self._changed = threading.Condition()
        self._places: list[tuple] = []
        self._count = 0

    def join(self, first: bool, size: int) -> tuple:
        with self._changed:
            self._count += 1
            place = (not first, size, self._count)
            self._places.append(place)
            return place

    def leave(self, place: tuple) -> None:
        with self._changed:
            self._places.remove(place)
            self._changed.notify_all()

    def wait(self, place: tuple, cancel=None, waiting=None) -> None:
        """Until it is this one's turn. waiting() is called once if that isn't now."""
        with self._changed:
            told = False
            while min(self._places) != place:
                if cancel is not None and cancel.is_set():
                    raise ReleaseError('Cancelled.')
                if waiting and not told:
                    told = True
                    waiting()
                self._changed.wait(0.5)


LINE = Line()
STALLED = 30                    # seconds without a byte: the connection is given up, and a new one tried
TRIES, FIRST_TRIES = 60, 3      # tries in a row that bring nothing: once some of it came, and before
PAUSES = (1, 2, 5, 10, 20, 30)  # seconds between them


def _pause(seconds: float, cancel) -> None:
    if cancel is None:
        time.sleep(seconds)
    else:
        cancel.wait(seconds)


def pull(connections: Connections, asset: Asset, start: int, end: int, cancel=None, turn=None):
    """A release file's bytes from start up to end, as they arrive. A connection that stalls or drops
    is made again, and goes on from where it was. turn: waits until this download may go on."""
    at, failed, limit = start, 0, FIRST_TRIES if start == 0 else TRIES
    while at < end:
        if cancel is not None and cancel.is_set():
            raise ReleaseError('Cancelled.')
        if turn:
            turn()
        try:
            # always from GitHub's own address: the one it leads to is good for an hour only
            _, chunks = connections.stream(asset.url, at, end)
            for chunk in chunks:
                if cancel is not None and cancel.is_set():
                    raise ReleaseError('Cancelled.')
                at += len(chunk)
                failed, limit = 0, TRIES
                yield chunk
                if turn:
                    turn()
            if at < end:
                raise ConnectionError('the connection ended early')
        except (OSError, http.client.HTTPException) as error:
            connections.close()
            failed += 1
            if failed >= limit:
                raise Offline(f'The download stopped: {getattr(error, "reason", None) or error}. '
                              'It goes on from here next time.') from None
            _pause(PAUSES[min(failed, len(PAUSES)) - 1], cancel)
        except GeneratorExit:
            if at < end:                        # not wanted to the end: not left half read
                connections.close()
            raise


def download(asset: Asset, folder: Path, progress=None, cancel=None, first: bool = False, waiting=None) -> Path:
    """Fetch a release file and prove it is the one the signed manifest
    describes - size and SHA-256 - before anything opens it. What came of one
    that was cancelled or cut off is kept (.part), and gone on from.
    first: ahead of the others in the line. waiting: told if it has to wait there."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    final = folder / asset.name
    if final.exists() and file_digest(final) == (asset.size, asset.sha256):
        return final
    part = final.with_name(final.name + '.part')
    place = None
    try:
        for other in folder.glob(f'{asset.name.split("-")[0]}-*.part'):
            if other != part:
                other.unlink(missing_ok=True)               # an older version's, never to be finished
        digest, done = hashlib.sha256(), 0
        with part.open('ab') as out, Connections(STALLED) as connections:
            with part.open('rb') as had:
                for chunk in iter(lambda: had.read(1 << 20), b''):
                    digest.update(chunk)
                    done += len(chunk)
            if done > asset.size:
                out.truncate(0)
                digest, done = hashlib.sha256(), 0
            place = LINE.join(first, asset.size - done)
            if progress and done:
                progress(done, asset.size)                  # gone on from
            for chunk in pull(connections, asset, done, asset.size, cancel,
                              lambda: LINE.wait(place, cancel, waiting)):
                out.write(chunk)
                digest.update(chunk)
                done += len(chunk)
                if progress:
                    progress(done, asset.size)
        if digest.hexdigest() != asset.sha256:
            _verified.clear()                   # published again since, perhaps: read afresh next time
            part.unlink(missing_ok=True)
            raise ReleaseError('The download did not match the release, so it was not installed.')
        os.replace(part, final)
    except OSError as error:
        raise ReleaseError(f'The download failed: {error}') from None
    finally:
        if place is not None:
            LINE.leave(place)
    return final
