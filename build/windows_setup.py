"""Build offline installers from the suite's signed releases. No publishing or live installs."""
from __future__ import annotations

import argparse
import os
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'app'))

from hanami import catalog, installer, releases  # noqa: E402
from setup_payload import build_setup  # noqa: E402

APPS = {a.name: a for a in (catalog.HANAMI, *catalog.SUITE)}


def package(app, compiler, cache, output):
    if releases.site(app) != f'https://github.com/{app.repo}' or releases.public_key(app) != app.public_key:
        raise RuntimeError('Release overrides must be off')
    release = releases.latest(app)
    if not release.asset:
        raise RuntimeError('No desktop release')
    archive = releases.download(release.asset, cache / app.name)
    with tempfile.TemporaryDirectory(prefix='suite-source-') as folder:
        source = installer.stage(app, archive, staged=Path(folder) / app.name)
        return build_setup(app, release.version, source, output / release.version, compiler)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--compiler', default=os.environ.get('ISCC') or shutil.which('ISCC.exe'))
    parser.add_argument('--cache', type=Path, default=ROOT / '.dev' / 'setup-cache')
    parser.add_argument('--output', type=Path, default=ROOT / 'dist' / 'setup')
    parser.add_argument('names', nargs='*')
    args = parser.parse_args()
    if not args.compiler:
        parser.error('Specify the Inno Setup 6.7 compiler with --compiler')
    for name in args.names or APPS:
        package(APPS[name], args.compiler, args.cache, args.output)
