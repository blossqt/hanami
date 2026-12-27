"""Build offline installers from the suite's signed releases. No publishing or live installs."""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'app'))

from hanami import catalog, installer, releases  # noqa: E402

APPS = {a.name: a for a in (catalog.HANAMI, *catalog.SUITE)}


def inventory(folder):
    return {p.relative_to(folder): releases.file_digest(p) for p in folder.rglob('*') if p.is_file()}


def build_setup(app, version, source, output, compiler):
    if releases.parse_version(version) is None or not (source / app.exe_name).is_file():
        raise ValueError('Missing application or invalid version')
    slug = app.exe_name[:-4]
    output.mkdir(parents=True, exist_ok=True)
    args = dict(Name=app.name, Version=version, Exe=app.exe_name, Slug=slug,
                Repo=app.repo, SourceTree=source.resolve(), OutDir=output.resolve())
    subprocess.run([str(compiler), '/Qp', *[f'/D{k}={v}' for k, v in args.items()],
                    str(ROOT / 'build' / 'windows.iss')], check=True)
    setup = output / f'{slug}-Setup.exe'
    with tempfile.TemporaryDirectory(prefix='suite-setup-') as folder:
        # Use an isolated copy without Start menu, uninstall registration or automatic launch.
        dest = Path(folder) / 'Test installation'
        subprocess.run([str(setup.resolve()), '/VERYSILENT', '/SUPPRESSMSGBOXES', '/SP-', '/NORESTART',
                        '/NOCLOSEAPPLICATIONS', '/PORTABLE=1', '/NOICONS', f'/DIR={dest}'],
                       check=True, timeout=240, creationflags=subprocess.CREATE_NO_WINDOW)
        if inventory(source) != inventory(dest):
            raise RuntimeError(f'{app.name} setup did not reproduce the release')
    size, digest = releases.file_digest(setup)
    checksum = setup.with_suffix('.exe.sha256')
    checksum.write_text(f'{digest}  {setup.name}\n', encoding='ascii')
    print(f'Verified {setup.name} {version} ({size} bytes)', flush=True)
    return setup, checksum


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
