"""An update put together from the version already here, so that only what changed is downloaded.

Most of an app's download is Qt, Python and tools such as ffmpeg, the same from one version to the
next: of Grabbit's 200 MB, 13 changed from 1.5.84 to 1.5.85. A release's signed latest.json names a
list of the files in its zip (build/release.py's list_files): each one's size, SHA-256, and where its
packed bytes are in the zip. build() takes each file whose SHA-256 is the same from the installed
version, and fetches the others' bytes out of the zip, by range.

Every file, copied or fetched, must have the SHA-256 the signed list gives, so what comes out is
what the whole zip holds. Anything at all going wrong raises, and the installer fetches the whole zip.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import zlib
from pathlib import Path

from .releases import LINE, STALLED, Asset, Connections, ReleaseError, pull

GAP = 256 << 10                 # changed files this close in the zip are fetched in one go
WORTH_IT = 0.8                  # with more of the zip than this to fetch, the whole of it is
_HEX32 = re.compile(r'^[0-9a-f]{64}$')


class _File:
    __slots__ = ('name', 'size', 'sha256', 'at', 'packed', 'deflated')

    def __init__(self, entry: dict, asset: Asset) -> None:
        self.name = str(entry['name'])
        self.sha256 = str(entry['sha256'])
        self.size, self.at, self.packed = (int(entry[key]) for key in ('size', 'at', 'packed'))
        self.deflated = bool(entry['deflated'])
        pieces = self.name.split('/')
        if any(piece in ('', '.', '..') or re.search(r'[\\:]', piece) for piece in pieces) \
                or not _HEX32.match(self.sha256) or min(self.size, self.at, self.packed) < 0 \
                or self.at + self.packed > asset.size:
            raise ReleaseError('The list of the release’s files is malformed.')


def _listed(asset: Asset, connections: Connections, cancel) -> list[_File]:
    if asset.listing is None:
        raise ReleaseError('The release has no list of its files.')
    data = b''.join(pull(connections, asset.listing, 0, asset.listing.size, cancel))
    if len(data) != asset.listing.size or hashlib.sha256(data).hexdigest() != asset.listing.sha256:
        raise ReleaseError('The list of the release’s files is not the one it was signed with.')
    files = [_File(entry, asset) for entry in json.loads(data)['files']]
    if not files or len({file.name.lower() for file in files}) != len(files):
        raise ReleaseError('The list of the release’s files is malformed.')
    return files


def _copy(source: Path, target: Path, file: _File) -> bool:
    """The installed version's file, if it is the same as the release's."""
    try:
        if source.stat().st_size != file.size:
            return False
        digest = hashlib.sha256()
        target.parent.mkdir(parents=True, exist_ok=True)
        with source.open('rb') as there, target.open('wb') as here:
            for chunk in iter(lambda: there.read(1 << 20), b''):
                digest.update(chunk)
                here.write(chunk)
        return digest.hexdigest() == file.sha256
    except OSError:
        return False


def _runs(files: list[_File]) -> list[list[_File]]:
    """The files in the order they are in the zip, those near each other together."""
    runs: list[list[_File]] = []
    for file in sorted(files, key=lambda f: f.at):
        if runs and file.at - (runs[-1][-1].at + runs[-1][-1].packed) <= GAP:
            runs[-1].append(file)
        else:
            runs.append([file])
    return runs


def _unpack(chunks, run: list[_File], staged: Path) -> None:
    """The files of a run, from its bytes as they arrive."""
    position, held = run[0].at, b''

    def take(count: int):
        """The next count bytes, a piece at a time."""
        nonlocal position, held
        while count:
            if not held:
                held = next(chunks, b'')
                if not held:
                    raise ReleaseError('The download ended early.')
            piece, held = held[:count], held[count:]
            position += len(piece)
            count -= len(piece)
            yield piece

    for file in run:
        for _ in take(file.at - position):
            pass
        target = staged / file.name
        target.parent.mkdir(parents=True, exist_ok=True)
        digest, size = hashlib.sha256(), 0
        inflate = zlib.decompressobj(-15) if file.deflated else None
        with target.open('wb') as out:
            for piece in take(file.packed):
                while piece:
                    data = inflate.decompress(piece, 1 << 20) if inflate else piece
                    piece = inflate.unconsumed_tail if inflate else b''
                    size += len(data)
                    if size > file.size:
                        raise ReleaseError('A file is bigger than the release says.')
                    digest.update(data)
                    out.write(data)
            if inflate:
                data = inflate.flush()
                size += len(data)
                digest.update(data)
                out.write(data)
        if size != file.size or digest.hexdigest() != file.sha256:
            raise ReleaseError('A file did not match the release.')


def build(asset: Asset, have: Path, staged: Path, progress=None, cancel=None, first: bool = False) -> None:
    """The release's files in staged: taken from the version in have, or fetched.
    first: ahead of the others in the line to download."""

    def stopped() -> None:
        if cancel is not None and cancel.is_set():
            raise ReleaseError('Cancelled.')

    if asset.listing is None:
        raise ReleaseError('The release has no list of its files.')
    shutil.rmtree(staged, ignore_errors=True)
    with Connections(STALLED) as connections:
        files = _listed(asset, connections, cancel)
        if shutil.disk_usage(have).free < sum(file.size for file in files) + (200 << 20):
            raise ReleaseError('There is not enough free space.')     # (the installer then says so in full)
        staged.mkdir(parents=True)
        changed = []
        for file in files:
            stopped()
            if not _copy(have / file.name, staged / file.name, file):
                changed.append(file)
        runs = _runs(changed)
        total = sum(run[-1].at + run[-1].packed - run[0].at for run in runs)
        if total > asset.size * WORTH_IT:
            raise ReleaseError('Most of the release is new.')
        done = 0
        place = LINE.join(first, total)

        def turn() -> None:
            LINE.wait(place, cancel, (lambda: progress('wait', 0, 0)) if progress else None)

        def counted(chunks):
            nonlocal done
            for chunk in chunks:
                done += len(chunk)
                if progress:
                    progress('download', done, total)
                stopped()
                yield chunk

        try:
            for run in runs:
                # (a run of only empty files is nothing to fetch, and pull fetches nothing)
                _unpack(counted(pull(connections, asset, run[0].at, run[-1].at + run[-1].packed, cancel, turn)),
                        run, staged)
            stopped()
        finally:
            LINE.leave(place)
