"""Attach a verified setup to a published release. Retain signed updater and Android assets."""
from __future__ import annotations

import argparse
import json
import subprocess
import tempfile
from pathlib import Path

from windows_setup import APPS, releases


def publish(app, output):
    if releases.site(app) != f'https://github.com/{app.repo}' or releases.public_key(app) != app.public_key:
        raise RuntimeError('Release overrides must be off')
    release = releases.latest(app)
    tag = 'v' + release.version
    setup = output / release.version / (app.exe_name[:-4] + '-Setup.exe')
    checksum = setup.with_suffix('.exe.sha256')
    size, sha = releases.file_digest(setup)
    if checksum.read_text(encoding='ascii').strip() != f'{sha}  {setup.name}':
        raise RuntimeError('Setup checksum mismatch')

    def gh(*args):
        return subprocess.check_output(['gh', 'release', *args, '--repo', app.repo], encoding='utf-8')

    def read():
        result = json.loads(gh('view', '--json', 'tagName,assets,body'))
        if result['tagName'] != tag:
            raise RuntimeError('Latest release changed')
        return result

    record = read()
    assets = {a['name']: a for a in record['assets']}
    if not release.asset or release.asset.name not in assets:
        raise RuntimeError('The signed update asset is missing')
    for path in (setup, checksum):
        if path.name in assets:
            if assets[path.name].get('digest') != 'sha256:' + releases.file_digest(path)[1]:
                raise RuntimeError(f'Refusing to replace {path.name}')
        else:
            gh('upload', tag, str(path))
    record = read()
    after = {a['name']: a for a in record['assets']}
    for path in (setup, checksum):
        if after[path.name]['digest'] != 'sha256:' + releases.file_digest(path)[1]:
            raise RuntimeError(f'Uploaded file differs from {path.name}')
    url = after[setup.name]['url']
    if url not in record['body']:
        link = f'**[Download {app.name} Setup for Windows]({url})**'
        with tempfile.TemporaryDirectory() as folder:
            notes = Path(folder) / 'notes.md'
            notes.write_text(link + '\n\n' + record['body'], encoding='utf-8')
            gh('edit', tag, '--notes-file', str(notes))
    if url not in read()['body']:
        raise RuntimeError('Missing installer link')
    print(app.name, tag, size, sha, url, flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('names', choices=list(APPS), nargs='+')
    args = parser.parse_args()
    for name in args.names:
        publish(APPS[name], args.output)
