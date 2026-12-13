r"""What Hanami does at sign-in before anything heavy loads: start the apps chosen to start with it.

Standard library and ctypes only. At sign-in the disk is at its busiest and Defender scans each
file a program loads for the first time, so loading Qt and Hanami's windows can take a minute
(2026-12-13: Homework Hub came up 64 s after Hanami's own start, with Hanami all but idle). Those
apps don't need any of it to be started, so main.py calls start_chosen() first, and Hanami's
Controller later starts only what this missed.

It also keeps the time each step of the start took (mark), for the log once it is open
(suitelog starts in app.main): "startup: <step> +12.3 s" from when Windows created the process.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import winreg
from pathlib import Path

from . import catalog

SETTINGS_KEY = r'Software\Hanami\Hanami'          # where QSettings('Hanami', 'Hanami') keeps them
_DETACHED = 0x00000008 | 0x00000200               # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
marks: list[tuple[str, float]] = []


def _created() -> float:
    """When Windows created this process, as time.time() counts - or now, if that can't be read."""
    try:
        import ctypes
        from ctypes import wintypes
        kernel32 = ctypes.WinDLL('kernel32')        # its own: argtypes set here reach no other module
        kernel32.GetCurrentProcess.restype = wintypes.HANDLE
        kernel32.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.POINTER(wintypes.FILETIME)] * 4
        kernel32.GetProcessTimes.restype = wintypes.BOOL
        times = [wintypes.FILETIME() for _ in range(4)]
        if kernel32.GetProcessTimes(kernel32.GetCurrentProcess(), *(ctypes.byref(t) for t in times)):
            ticks = (times[0].dwHighDateTime << 32) | times[0].dwLowDateTime     # 100 ns since 1601
            return ticks / 1e7 - 11644473600
    except Exception:  # noqa: BLE001 - a mark counted from now is still a mark; a start must never fail here
        pass
    return time.time()


BORN = _created()


def mark(step: str) -> None:
    """Note how long the start has taken so far; printed (to the log) once it is open."""
    marks.append((step, time.time() - BORN))
    if sys.stdout is not None and _printing:
        print(f'startup: {step} +{marks[-1][1]:.1f} s', flush=True)


_printing = False


def print_marks() -> None:
    """The steps so far, into the log just opened - and each later one as it comes."""
    global _printing
    _printing = True
    if sys.stdout is not None:
        for step, at in marks:
            print(f'startup: {step} +{at:.1f} s')


def _value(key: str, name: str) -> str:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as opened:
            return str(winreg.QueryValueEx(opened, name)[0] or '')
    except OSError:
        return ''


def chosen(settings_key: str = SETTINGS_KEY) -> list[tuple[str, Path]]:
    """The apps chosen to start with Hanami, and where each is - as Settings.start_with and
    Settings.exe find them (app.py), read straight from the registry."""
    try:
        names = json.loads(_value(settings_key + r'\startup', 'apps') or '[]')
    except ValueError:
        return []
    found = []
    for name in names if isinstance(names, list) else []:
        app = catalog.BY_NAME.get(name)
        if app is None:
            continue
        set_by_hand = _value(settings_key + rf'\apps\{name}', 'exe')
        for candidate in (Path(set_by_hand) if set_by_hand else None, catalog.installed_exe(app), app.dev_build):
            if candidate is not None and candidate.is_file():
                found.append((name, candidate))
                break
    return found


def start_chosen(argv: list[str]) -> list[str]:
    """At sign-in (--startup), start the chosen apps that aren't running, in the background, as
    Controller.open_app(startup=True) would. The names started."""
    if '--startup' not in argv or os.environ.get('HANAMI_SETTINGS') or os.environ.get('HANAMI_DEV') == '1':
        return []
    try:
        from . import win32
        running = win32.running_programs()
    except Exception:  # noqa: BLE001 - not knowing, start none: the Controller will
        return []
    env = {k: v for k, v in os.environ.items() if not k.startswith('_PYI_') and k != '_MEIPASS2'}
    env['PYINSTALLER_RESET_ENVIRONMENT'] = '1'          # as installer.clean_environment
    started = []
    for name, exe in chosen():
        if os.path.normcase(str(exe)) in running:
            continue
        try:
            subprocess.Popen([str(exe), *catalog.BY_NAME[name].startup_args], cwd=str(exe.parent), env=env,
                             creationflags=_DETACHED, close_fds=True)
            started.append(name)
        except OSError:
            pass                                        # the Controller tries again, and says so
    mark(f'apps started ({", ".join(started) or "none"})')
    return started
