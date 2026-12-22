"""The suite's apps, as Hanami knows them: what each is, where it lives, and
where its releases come from.

A new app joins the suite with an entry here - docs/adding-an-app.md says what
else it needs. Each entry's public key is the one its build/release.json
records; Hanami installs only releases whose latest.json that key signed.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

# Where the apps' own builds are looked for. A test points it at an empty folder (HANAMI_DOCUMENTS):
# a build found there is updated in its own folder, and a test must never reach this PC's real ones.
_DOCUMENTS = Path(os.environ.get('HANAMI_DOCUMENTS') or Path.home() / 'Documents')


@dataclass(frozen=True)
class SuiteApp:
    name: str               # as the app introduces itself to Hanami (suitelink); also its folder's name
    description: str
    exe_name: str           # the program in its folder
    dev_build: Path         # where it is on a PC that builds it from source
    repo: str               # the GitHub repository its releases are published to, owner/name
    public_key: str         # Ed25519, hex
    release_name: str = ''  # the "app" its latest.json names, when that isn't `name`
    single_exe: bool = False   # its release is the exe itself, not a zip holding its folder
    self_test: bool = True     # its exe answers --self-test <file> with its version
    # What it is started with along with Hanami, to stay in the background rather than open its window.
    # Only for apps that ask: Grabbit, say, takes any argument for a link to download.
    startup_args: tuple[str, ...] = ()
    # Not offered for installing: shown (its card, its ticks in Settings) only once it is on this PC.
    # For an app that is of use only to some - Keyglow needs a Drop ALT keyboard (the user, 2026-11-04).
    only_once_installed: bool = False
    # Has an updater of its own, so Hanami leaves a copy it didn't install to that.
    updates_itself: bool = False
    # But only while it is open: closed, such a copy is updated by Hanami like any other.
    updated_while_closed: bool = False
    # A part of Hanami, downloaded only when asked for (MODULES): installed, updated and removed as
    # an app is, but with no card, no window, no tray menu and no Start menu shortcut.
    module: bool = False

    @property
    def manifest_app(self) -> str:
        return self.release_name or self.name

    @property
    def releases_page(self) -> str:
        return f'https://github.com/{self.repo}/releases/latest'


SUITE = (
    SuiteApp('Keytap', 'Types Bitwarden logins into Windows programs with a hotkey.', 'Keytap.exe',
             _DOCUMENTS / 'Keytap' / 'dist' / 'Keytap' / 'Keytap.exe',
             'blossqt/keytap', '080b0717166ed42a3eca16c1ebf1d6b9229114a08479c3082691a854d2d08b05',
             startup_args=('--startup',)),
    SuiteApp('Dropshift', 'Converts and edits files from a menu that opens mid-drag.', 'Dropshift.exe',
             _DOCUMENTS / 'Dropshift' / 'dist' / 'Dropshift' / 'Dropshift.exe',
             'blossqt/dropshift', '2805973de0b5ac4baf04e1712bd4143b84fd532d2e03cdec6cfa6f2d929e4f6f'),
    SuiteApp('Grabbit', 'Downloads videos, photo posts, torrents and files from links.', 'Grabbit.exe',
             _DOCUMENTS / 'Grabbit' / 'dist' / 'Grabbit' / 'Grabbit.exe',
             'blossqt/grabbit', '73c12e6787d3b5271ef6e3d3cca0a3e63c9c1aae998c5e390e94ef367b0e7c20',
             startup_args=('--startup',), updates_itself=True, updated_while_closed=True),
    SuiteApp('Homework Hub', 'Lists assignments due on Brightspace, Gradescope and Pearson MyLab.', 'HomeworkHub.exe',
             _DOCUMENTS / 'homework-hub' / 'dist' / 'HomeworkHub.exe',
             'blossqt/homework-hub-releases', 'd7cfd2d285134baa76c7a45512b9d04ccb63601364bbaff1f7898c3eba479b20',
             release_name='HomeworkHub', single_exe=True, self_test=False, startup_args=('--no-window',),
             updates_itself=True),
    SuiteApp('Keyglow', 'Sets the Drop ALT keyboard’s key and base lighting.', 'Keyglow.exe',
             _DOCUMENTS / 'Keyglow' / 'dist' / 'Keyglow' / 'Keyglow.exe',
             'blossqt/keyglow', '90b65151eb455d45d0738241118b34d72d3867e3f22d998cf03458afdd1c3f28',
             only_once_installed=True),
    # Offered for installing since 0.1.80 (the user, 2026-11-16). Built in its repo in Documents (the
    # Craft Anything link to it was removed, 2026-12-03).
    SuiteApp('Dockline', 'A dock with live widgets in place of the Windows taskbar.', 'Dockline.exe',
             _DOCUMENTS / 'Dockline' / 'dist' / 'Dockline' / 'Dockline.exe',
             'blossqt/dockline', '6f51fe14537a262dc627e5ab1e32979aa1bc55313e16699f441a66ab492339a1'),
)

# Hanami itself: checked for newer releases, which its window then points to.
HANAMI = SuiteApp('Hanami', 'The suite’s launcher and installer.', 'Hanami.exe',
                  _DOCUMENTS / 'Hanami' / 'dist' / 'Hanami' / 'Hanami.exe',
                  'blossqt/hanami', 'bb21c85150684fb56ecebb1d64c0862025c7f0a52e6ccb3467576e81a96afd69')

# Noise suppression (voice.py): HanamiVoice.exe, its noise model and VB-CABLE's driver pack, in a
# repository of its own (blossqt/hanami-voice, built in Documents\HanamiVoice). Downloaded from
# Settings > Noise suppression since 0.1.111 (the user, 2026-12-18); until then every Hanami carried it.
VOICE = SuiteApp('HanamiVoice', 'Noise suppression for the microphone.', 'HanamiVoice.exe',
                 _DOCUMENTS / 'HanamiVoice' / 'dist' / 'HanamiVoice' / 'HanamiVoice.exe',
                 'blossqt/hanami-voice', 'ebcd696496c6849cba23d3c02b1accb9cbd4412be7ee6c79a0769e6a6e8d4966',
                 module=True)
MODULES = (VOICE,)

BY_NAME = {app.name: app for app in SUITE}       # the apps, each with a card
ORDER = {app.name: i for i, app in enumerate(SUITE)}
MODULE_BY_NAME = {module.name: module for module in MODULES}


def find(name: str) -> SuiteApp:
    """An app or a module, by name (KeyError if neither)."""
    return BY_NAME[name] if name in BY_NAME else MODULE_BY_NAME[name]


def known(name: str) -> bool:
    return name in BY_NAME or name in MODULE_BY_NAME


def programs() -> Path:
    """Where Hanami installs apps: a folder each, where Windows' own per-user installs go."""
    chosen = os.environ.get('HANAMI_PROGRAMS')
    if chosen:
        return Path(chosen)
    return Path(os.environ.get('LOCALAPPDATA', str(Path.home() / 'AppData' / 'Local'))) / 'Programs'


def install_dir(app: SuiteApp) -> Path:
    return programs() / app.name


def installed_exe(app: SuiteApp) -> Path:
    return install_dir(app) / app.exe_name
