"""Are the suite's shared files the same everywhere?

    python tests\\check_copies.py          say which copies differ from Hanami's
    python tests\\check_copies.py --sync   copy Hanami's over them

Written once, here in Hanami, and copied into each app:

    suitelink.py    every app: its tray menu, folded into Hanami's blossom
    suitetray.py    the Qt apps with a tray icon: suitelink, plus their own icon when Hanami isn't
                    there (not Keyglow, which is only its window)
    suitetheme.py   the Qt apps, in ui\\: the pink, check boxes, colours, fonts and cards;
                    each app's ui\\theme.py imports it and adds its own colours
    suitesettings.py the Qt apps, in ui\\ (Dockline: its package): settings windows' pages, sections
                    and switches, with suiteicons.py and Geist Serif
    suitebloom.py   Keytap, Dropshift, Grabbit and Keyglow, in ui\\: the player of the animated cherry blossom
                    behind their windows, as Hanami's own (each app's flower, blossom.bloom, is its own)
    suitebar.py     the Qt apps but Dockline, in ui\\: the bar along the top of the window, with the way to Hanami
    suitetoast.py   the same apps, in ui\\: the cards that say what happened, and the question box
    suitelog.py     the Qt apps and Homework Hub: a windowed exe's prints, tracebacks and
                    native crashes, in a log
    suitestart.py   the apps that start with Windows themselves (Keytap, Dropshift, Dockline):
                    a sign-in task in place of the Run key's slow queue
    suiteocr.py     Dropshift: Windows' text recognition
    suiteweb.py     Grabbit and Dropshift: a site's full-size picture, and its robot check
    leakcheck       every public repo: build\\leakcheck.py, its CI job and test, which stop
                    personal details before they are public (each repo's allow list is its own)
    release kit     build\\release.py, release.ps1 and ed25519.py: publishing a
                    release Hanami will install (apps without a release
                    process of their own - Grabbit and Homework Hub have theirs -
                    and HanamiVoice, the noise suppression module)

docs/adding-an-app.md says where a new app's copies go.
"""

import filecmp
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOCUMENTS = Path.home() / 'Documents'

QT_APPS = [DOCUMENTS / 'Keytap' / 'app' / 'keytap', DOCUMENTS / 'Dropshift' / 'app' / 'dropshift',
           DOCUMENTS / 'Grabbit' / 'app' / 'grabbit']
# Keyglow: a window only, with no tray icon of its own - its menu shows in Hanami's while it is open.
KEYGLOW = DOCUMENTS / 'Keyglow' / 'app' / 'keyglow'
# Dockline: its repo in Documents (the Craft Anything link to it was removed, 2026-12-03); no tray
# icon of its own either (its menu shows in Hanami's while it runs), and its suitetheme.py sits in
# the package itself, not in ui\.
DOCKLINE_ROOT = DOCUMENTS / 'Dockline'
DOCKLINE = DOCKLINE_ROOT / 'app' / 'dockline'
# HanamiVoice: Hanami's noise suppression module (C++, no Qt), released with the kit unchanged - its
# version is kept in app\hanamivoice\__init__.py, where release.py reads an app's.
RELEASED_BY_THE_KIT = [DOCUMENTS / 'Keytap' / 'build', DOCUMENTS / 'Dropshift' / 'build', DOCUMENTS / 'Keyglow' / 'build',
                       DOCKLINE_ROOT / 'build', DOCUMENTS / 'HanamiVoice' / 'build']
# Every public repo: the check that keeps personal details out of commits, pushes and releases.
GUARDED = [folder.parent for folder in RELEASED_BY_THE_KIT] + [DOCUMENTS / 'Grabbit']
GUARDED_BUILD = [root / 'build' for root in GUARDED]

COPIES = {
    ROOT / 'app' / 'hanami' / 'suitelink.py': QT_APPS + [KEYGLOW, DOCKLINE, DOCUMENTS / 'homework-hub'],
    ROOT / 'app' / 'hanami' / 'suitetray.py': QT_APPS,
    ROOT / 'app' / 'hanami' / 'ui' / 'suitetheme.py': [app / 'ui' for app in QT_APPS + [KEYGLOW]] + [DOCKLINE],
    ROOT / 'app' / 'hanami' / 'ui' / 'suitesettings.py': [app / 'ui' for app in QT_APPS + [KEYGLOW]] + [DOCKLINE],
    ROOT / 'app' / 'hanami' / 'ui' / 'suiteicons.py': [app / 'ui' for app in QT_APPS + [KEYGLOW]] + [DOCKLINE],
    ROOT / 'app' / 'hanami' / 'ui' / 'suitebar.py': [app / 'ui' for app in QT_APPS + [KEYGLOW]],
    ROOT / 'app' / 'hanami' / 'ui' / 'suitetoast.py': [app / 'ui' for app in QT_APPS + [KEYGLOW]],
    ROOT / 'app' / 'hanami' / 'ui' / 'GeistSerif-Regular.ttf': [app / 'ui' for app in QT_APPS + [KEYGLOW]] + [DOCKLINE],
    ROOT / 'app' / 'hanami' / 'ui' / 'GeistSerif-OFL.txt': [app / 'ui' for app in QT_APPS + [KEYGLOW]] + [DOCKLINE],
    ROOT / 'app' / 'hanami' / 'ui' / 'suitebloom.py': [app / 'ui' for app in QT_APPS + [KEYGLOW]],     # not Dockline
    ROOT / 'app' / 'hanami' / 'suitelog.py': QT_APPS + [KEYGLOW, DOCUMENTS / 'homework-hub'],
    ROOT / 'app' / 'hanami' / 'suitestart.py': [DOCUMENTS / 'Keytap' / 'app' / 'keytap',
                                                DOCUMENTS / 'Dropshift' / 'app' / 'dropshift', DOCKLINE],
    ROOT / 'app' / 'hanami' / 'suiteocr.py': [DOCUMENTS / 'Dropshift' / 'app' / 'dropshift'],
    ROOT / 'app' / 'hanami' / 'suiteweb.py': [DOCUMENTS / 'Dropshift' / 'app' / 'dropshift',
                                              DOCUMENTS / 'Grabbit' / 'app' / 'grabbit'],
    ROOT / 'app' / 'hanami' / 'ed25519.py': [ROOT / 'build'] + RELEASED_BY_THE_KIT,
    ROOT / 'build' / 'release.py': RELEASED_BY_THE_KIT,
    ROOT / 'build' / 'setup_payload.py': [p for p in GUARDED_BUILD if p.parent.name != 'HanamiVoice'],
    ROOT / 'build' / 'windows.iss': [p for p in GUARDED_BUILD if p.parent.name != 'HanamiVoice'],
    ROOT / 'build' / 'release.ps1': RELEASED_BY_THE_KIT,
    ROOT / 'build' / 'leakcheck.py': GUARDED_BUILD,
    ROOT / 'tests' / 'test_leakcheck.py': [root / 'tests' for root in GUARDED],
    ROOT / '.github' / 'workflows' / 'leakcheck.yml': [root / '.github' / 'workflows' for root in GUARDED],
}


def main() -> int:
    sync = '--sync' in sys.argv
    stale = 0
    for original, folders in COPIES.items():
        for folder in folders:
            copy = folder / original.name
            same = copy.is_file() and filecmp.cmp(original, copy, shallow=False)
            if same:
                print(f'same     {copy}')
            elif sync:
                shutil.copyfile(original, copy)
                print(f'copied   {copy}')
            else:
                stale += 1
                print(f'DIFFERS  {copy}' if copy.exists() else f'MISSING  {copy}')
    return 1 if stale else 0


if __name__ == '__main__':
    sys.exit(main())
