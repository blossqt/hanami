"""Hanami's start-up, its cherry-blossom tray icon, and the launcher window.

The suite's apps fold their tray menus into Hanami's icon (host.py and each
app's suitelink.py), so the tray holds one icon however many of them run.
Hanami also installs and updates them, from their signed GitHub releases
(releases.py, installer.py). And it keeps the suite's sound-output hotkey
(audio.py, ui/sound.py), the edge panel that slides out at the screen's edge
with the apps, what is pinned to it, the PC's stats, the sound button and the
microphone's (ui/panel.py, ui/pins.py, stats.py), noise suppression for the
microphone (voice.py, through VB-CABLE), and shows the apps' news as cards in the
corner (ui/suitetoast.py), held back while a full-screen game is in front.

Hanami updates itself too, when a newer Hanami is out (installer.py: the new
version is checked beside this one, then finishes the update itself -
finish_update - once this one has quit, and starts in its place).
"""

from __future__ import annotations

import ctypes
import hashlib
import json
import os
import queue
import shutil
import subprocess
import sys
import threading
import time
import traceback
from pathlib import Path

from PySide6.QtCore import QObject, QProcess, QProcessEnvironment, QSettings, QSignalBlocker, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QAction, QDesktopServices, QFont, QIcon
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

from . import (APP_NAME, __version__, audio, brightness, catalog, early, feel, installer, releases, sensors, suitelog,
               suiteocr, voice, win32)
from .host import TrayHost
from .hotkeys import Hotkeys, HotkeyError, normalize
from .stats import Sampler
from .ui import icons, pins, suitesettings, theme
from .ui.launcher import CardState, LauncherWindow, catalog_icon
from .ui.screentext import ScreenText
from .ui.panel import BUTTONS, PAGES, SENSITIVITY, SENSITIVITY_LIMITS, TAB_LIMITS, TAB_LOOK, EdgePanel
from .ui.settings import SettingsWindow, glyph_font
from .ui.sound import HEADPHONES, SPEAKER, SoundPopup, sounds_like_headphones
from .ui.suitetoast import ToastStack, ask as ask_first, tell

SERVER_NAME = os.environ.get('HANAMI_INSTANCE') or f'hanami-{os.environ.get("USERNAME", "user")}'
APP_ID = 'Suite.Hanami'
DEV = os.environ.get('HANAMI_DEV') == '1'

CHECK_EVERY = 12 * 3600          # how often Hanami asks GitHub for newer releases
RETRY_FAILED_AFTER = 24 * 3600     # an update that failed is tried again by itself after this (s)
CHECK_AGAIN = 15 * 60            # opening the window asks again once this has passed
QUIT_WAIT = 20                   # seconds an app gets to quit before an update
STARTING_FOR = 20                # longest an app's card says "Starting…", for one that never comes up
SOUND_HOTKEY = 'Ctrl+Alt+S'      # switches the sound output, until another is chosen
TEXT_HOTKEY = 'Ctrl+Alt+T'       # copy text from the screen (ui/screentext.py)
PROGRESS_EVERY = 0.1             # seconds between an install's progress shown on its card
HAND_OVER_EVERY = 30             # seconds between looks at whether Hanami may restart into its update
LEFTOVER_TRIES = 5, 3            # tries at clearing an update's leftovers away, seconds apart
ASKED_TOO_LONG = 2000            # ms a connection to Hanami's socket gets to say what it wants
WARM_SETTINGS_AFTER = 1500       # ms after that: Settings, made the same way (_warm_settings)
WARM_AFTER = 3000                # ms after Hanami starts: what windows set up the first time they show (_warm_up)
VOICE_AFTER = 4000               # ms after Hanami starts: noise suppression, if it is on (once the tray is up)
VOICE_WATCH = 2000               # ms between looks at the noise suppression's engine, while it is on
# What the noise suppression module's Settings page says while it is installed, updated or removed
MODULE_BUSY = {'wait': 'Waiting to download noise suppression…', 'download': 'Downloading noise suppression…',
               'unpack': 'Unpacking noise suppression…',
               'check': 'Verifying noise suppression…', 'quit': 'Stopping noise suppression…',
               'place': 'Installing noise suppression…', 'remove': 'Removing noise suppression…'}
CABLE_LOOK_EVERY = 5             # seconds (status ticks) between looks at VB-CABLE while its page is in sight
RENAME_EVERY = 60.0              # s between tries at naming VB-CABLE's endpoints without administrator permission


class Settings:
    def __init__(self):
        path = os.environ.get('HANAMI_SETTINGS')
        self._store = QSettings(path, QSettings.IniFormat) if path else QSettings('Hanami', 'Hanami')

    def sync(self) -> None:
        self._store.sync()

    @property
    def start_with(self) -> list[str]:
        try:
            names = json.loads(str(self._store.value('startup/apps', '[]')))
        except ValueError:
            return []
        return [n for n in names if n in catalog.BY_NAME] if isinstance(names, list) else []

    @start_with.setter
    def start_with(self, names: list[str]) -> None:
        self._store.setValue('startup/apps', json.dumps(names))

    def exe(self, name: str) -> Path | None:
        """Where an app (or a module) is: as set by hand, else where Hanami installed it, else its own build."""
        app = catalog.find(name)
        chosen = str(self._store.value(f'apps/{name}/exe', '') or '')
        for candidate in (Path(chosen) if chosen else None, catalog.installed_exe(app), app.dev_build):
            if candidate is not None and candidate.is_file():
                return candidate
        return None

    def set_exe(self, name: str, path: str) -> None:
        self._store.setValue(f'apps/{name}/exe', path)

    def installed(self, name: str) -> dict | None:
        """What Hanami installed: {'version': '1.2.3', 'files': [names in the app's folder]}."""
        try:
            record = json.loads(str(self._store.value(f'apps/{name}/installed', '') or 'null'))
        except ValueError:
            return None
        if not isinstance(record, dict):
            return None
        # Locate program can point at a second copy. The install record belongs
        # only to the default one, including its version and list of files.
        return record if self.exe(name) == catalog.installed_exe(catalog.find(name)) else None

    def set_installed(self, name: str, version: str | None, files: list[str] | None = None) -> None:
        if version is None:
            self._store.remove(f'apps/{name}/installed')
        else:
            self._store.setValue(f'apps/{name}/installed', json.dumps({'version': version, 'files': files}))

    @property
    def home_pins(self) -> list[str] | None:
        # None follows installed apps. An empty list deliberately leaves Home empty.
        try:
            names = json.loads(str(self._store.value('launcher/favorites', 'null')))
        except (ValueError, TypeError):
            return None
        if not isinstance(names, list):
            return None
        return list(dict.fromkeys(n for n in names if isinstance(n, str) and n in catalog.BY_NAME))

    def set_home_pins(self, names: list[str]) -> None:
        self._store.setValue('launcher/favorites', json.dumps(names))

    def activity(self, name: str) -> list[str]:
        try:
            entries = json.loads(str(self._store.value(f'apps/{name}/activity', '[]')))
        except ValueError:
            return []
        return [line for line in entries if isinstance(line, str)][:5] if isinstance(entries, list) else []

    def record_activity(self, name: str, event: str) -> None:
        # Only successful actions on this PC. Never store paths or error details.
        entry = time.strftime('%Y-%m-%d  %H:%M') + '    ' + event
        self._store.setValue(f'apps/{name}/activity', json.dumps([entry, *self.activity(name)[:4]]))

    def told(self, name: str) -> str:
        """The newest release Hanami has already mentioned, so it says so once."""
        return str(self._store.value(f'apps/{name}/told', '') or '')

    def set_told(self, name: str, version: str) -> None:
        self._store.setValue(f'apps/{name}/told', version)

    def _flag(self, key: str, default: bool) -> bool:
        return str(self._store.value(key, 'true' if default else 'false')).lower() == 'true'

    @property
    def check_updates(self) -> bool:
        """Look for newer releases by itself (and when the window opens)."""
        return self._flag('updates/check', True)

    @property
    def notify_updates(self) -> bool:
        """Say so from the tray when a newer release is out."""
        return self._flag('updates/notify', True)

    @property
    def auto_update(self) -> bool:
        """Install a newer release of an app Hanami installed, while it isn't running."""
        return self._flag('updates/auto', False)

    @property
    def update_hanami(self) -> bool:
        """Put a newer Hanami in by itself: it restarts for a moment, while not in use."""
        return self._flag('updates/hanami', True)

    @update_hanami.setter
    def update_hanami(self, on: bool) -> None:
        self._store.setValue('updates/hanami', 'true' if on else 'false')

    def set_updates(self, check: bool, notify: bool, auto: bool) -> None:
        for key, value in (('check', check), ('notify', notify), ('auto', auto)):
            self._store.setValue(f'updates/{key}', 'true' if value else 'false')

    @property
    def sound_hotkey_on(self) -> bool:
        return self._flag('sound/hotkey_on', True)

    @property
    def sound_hotkey(self) -> str:
        return str(self._store.value('sound/hotkey', SOUND_HOTKEY) or '')

    @property
    def text_hotkey_on(self) -> bool:
        return self._flag('text/hotkey_on', True)

    @property
    def text_hotkey(self) -> str:
        return str(self._store.value('text/hotkey', TEXT_HOTKEY) or '')

    def set_text_hotkey(self, on: bool, hotkey: str) -> None:
        self._store.setValue('text/hotkey_on', 'true' if on else 'false')
        self._store.setValue('text/hotkey', hotkey)

    def output(self, which: str) -> tuple[str, str] | None:
        """The output chosen as the speakers or the headphones: (Windows' id for it, its name)."""
        try:
            chosen = json.loads(str(self._store.value(f'sound/{which}', 'null')))
        except ValueError:
            return None
        if isinstance(chosen, list) and len(chosen) == 2 and all(isinstance(part, str) for part in chosen) \
                and chosen[0]:
            return chosen[0], chosen[1]
        return None

    def set_output(self, which: str, output_id: str, name: str) -> None:
        self._store.setValue(f'sound/{which}', json.dumps([output_id, name] if output_id else None))

    @property
    def panel_edge(self) -> str:
        """The edge of the screen the panel slides out at: 'right', 'left' or '' (off)."""
        edge = str(self._store.value('panel/edge', 'right'))
        return edge if edge in ('right', 'left', '') else 'right'

    @panel_edge.setter
    def panel_edge(self, edge: str) -> None:
        self._store.setValue('panel/edge', edge)

    @property
    def panel_place(self) -> float:
        """Where along the edge the panel's middle sits, as a share of the screen's height."""
        try:
            return max(0.0, min(1.0, float(self._store.value('panel/place', 0.5))))
        except (TypeError, ValueError):
            return 0.5

    @panel_place.setter
    def panel_place(self, place: float) -> None:
        self._store.setValue('panel/place', round(place, 4))

    @property
    def panel_tab(self) -> tuple[int, int, int]:
        """The edge panel's tab: its length and thickness (px), and how opaque it is at rest (%)."""
        look = []
        for name, default, (least, most) in zip(('length', 'thickness', 'opacity'), TAB_LOOK, TAB_LIMITS):
            try:
                look.append(max(least, min(most, int(self._store.value(f'panel/tab_{name}', default)))))
            except (TypeError, ValueError):
                look.append(default)
        return tuple(look)

    @panel_tab.setter
    def panel_tab(self, look: tuple[int, int, int]) -> None:
        for name, value in zip(('length', 'thickness', 'opacity'), look):
            self._store.setValue(f'panel/tab_{name}', int(value))

    @property
    def panel_sensitivity(self) -> int:
        """How readily resting at the edge brings the panel out, 0 to 100% (panel.reach)."""
        try:
            value = int(self._store.value('panel/sensitivity', SENSITIVITY))
        except (TypeError, ValueError):
            return SENSITIVITY
        return max(SENSITIVITY_LIMITS[0], min(SENSITIVITY_LIMITS[1], value))

    @panel_sensitivity.setter
    def panel_sensitivity(self, value: int) -> None:
        self._store.setValue('panel/sensitivity', int(value))

    @property
    def pinned(self) -> list[pins.Pin]:
        """What is pinned to the edge panel's second page, in order."""
        try:
            items = json.loads(str(self._store.value('panel/pinned', '[]')))
        except ValueError:
            return []
        found = [pins.Pin.from_dict(item) for item in items if isinstance(item, dict)] if isinstance(items, list) else []
        return [pin for pin in found if pin is not None][:pins.MOST]

    @pinned.setter
    def pinned(self, pinned: list[pins.Pin]) -> None:
        self._store.setValue('panel/pinned', json.dumps([pin.as_dict() for pin in pinned[:pins.MOST]]))

    @property
    def panel_pages(self) -> list[str]:
        """The edge panel's pages (of PAGES, in that order): all of them until some are turned off."""
        try:
            names = json.loads(str(self._store.value('panel/pages', json.dumps(list(PAGES)))))
        except ValueError:
            names = list(PAGES)
        names = [name for name in PAGES if isinstance(names, list) and name in names]
        return names or list(PAGES)

    @panel_pages.setter
    def panel_pages(self, names: list[str]) -> None:
        self._store.setValue('panel/pages', json.dumps([name for name in PAGES if name in names]))

    @property
    def panel_hidden(self) -> list[str]:
        """The suite's apps left off the panel's apps page. Kept as those hidden, so an app new to
        the suite shows until it is turned off."""
        try:
            names = json.loads(str(self._store.value('panel/hidden', '[]')))
        except ValueError:
            names = []
        return [name for name in catalog.BY_NAME if isinstance(names, list) and name in names]

    @panel_hidden.setter
    def panel_hidden(self, names: list[str]) -> None:
        self._store.setValue('panel/hidden', json.dumps([name for name in catalog.BY_NAME if name in names]))

    @property
    def window_sound(self) -> bool:
        """Whether Hanami's window shows its speakers/headphones switch at the top."""
        return self._flag('window/sound', True)

    @window_sound.setter
    def window_sound(self, on: bool) -> None:
        self._store.setValue('window/sound', 'true' if on else 'false')

    @property
    def panel_brightness(self) -> bool:
        """Whether the edge panel has a brightness slider for each monitor that has one."""
        return str(self._store.value('panel/brightness', 'true')).lower() == 'true'

    @panel_brightness.setter
    def panel_brightness(self, on: bool) -> None:
        self._store.setValue('panel/brightness', 'true' if on else 'false')

    @property
    def panel_buttons(self) -> list[str]:
        """The edge panel's buttons (of BUTTONS, in that order): all of them until some are turned off."""
        try:
            names = json.loads(str(self._store.value('panel/buttons', json.dumps(list(BUTTONS)))))
        except ValueError:
            names = list(BUTTONS)
        return [name for name in BUTTONS if isinstance(names, list) and name in names]

    @panel_buttons.setter
    def panel_buttons(self, names: list[str]) -> None:
        self._store.setValue('panel/buttons', json.dumps([name for name in BUTTONS if name in names]))

    @property
    def voice_on(self) -> bool:
        """Noise suppression (voice.py): off until turned on."""
        return self._flag('voice/on', False)

    @voice_on.setter
    def voice_on(self, on: bool) -> None:
        self._store.setValue('voice/on', 'true' if on else 'false')

    @property
    def voice_mic(self) -> tuple[str, str]:
        """The microphone noise suppression hears: its endpoint's id and name - ('', '') for Windows' default."""
        return str(self._store.value('voice/mic', '') or ''), str(self._store.value('voice/mic_name', '') or '')

    def set_voice_mic(self, mic_id: str, name: str) -> None:
        self._store.setValue('voice/mic', mic_id)
        self._store.setValue('voice/mic_name', name if mic_id else '')

    @property
    def voice_level(self) -> int:
        """How much noise it takes out: 0 Maximum, 1 Balanced, 2 Light."""
        try:
            level = int(self._store.value('voice/level', 0))
        except (TypeError, ValueError):
            return 0
        return level if level in (0, 1, 2) else 0

    @voice_level.setter
    def voice_level(self, level: int) -> None:
        self._store.setValue('voice/level', int(level))

    @property
    def cable_pending(self) -> str:
        """'install' or 'remove': VB-CABLE's setup finished since Windows started, and waits for a restart."""
        try:
            return voice.pending(json.loads(str(self._store.value('voice/cable_pending', 'null'))))
        except ValueError:
            return ''

    @cable_pending.setter
    def cable_pending(self, action: str) -> None:
        self._store.setValue('voice/cable_pending', json.dumps([action, voice.boot_time()] if action else None))

    @property
    def cable_rename(self) -> str:
        """VB-CABLE's endpoints, installed through Hanami: 'wanted' (to be named Hanami Microphone and
        Hanami Microphone Feed once they are there), 'ask' (they need administrator permission: Settings
        offers it), 'done' - or '' (VB-CABLE not installed through Hanami, or removed: left as it is).
        One installed by Hanami 0.1.110, which did not name them, is 'wanted'."""
        value = str(self._store.value('voice/cable_rename', '') or '')
        if value in ('wanted', 'ask', 'done'):
            return value
        if self._store.contains('voice/cable_rename'):
            return ''
        try:
            stored = json.loads(str(self._store.value('voice/cable_pending', 'null')))
        except ValueError:
            stored = None
        return 'wanted' if isinstance(stored, list) and stored[:1] == ['install'] else ''

    @cable_rename.setter
    def cable_rename(self, value: str) -> None:
        self._store.setValue('voice/cable_rename', value if value in ('wanted', 'ask', 'done') else 'none')

    def set_sound(self, on: bool, hotkey: str) -> None:
        self._store.setValue('sound/hotkey_on', 'true' if on else 'false')
        self._store.setValue('sound/hotkey', hotkey)

    @property
    def set_up(self) -> bool:
        return str(self._store.value('set_up', 'false')).lower() == 'true'

    @set_up.setter
    def set_up(self, value: bool) -> None:
        self._store.setValue('set_up', 'true' if value else 'false')


class _Job:
    """An install, update or removal under way."""

    def __init__(self, name: str, kind: str):
        self.name = name
        self.kind = kind            # 'install', 'update', 'repair' or 'uninstall'
        self.phase = 'download' if kind != 'uninstall' else 'quit'
        self.done = self.total = 0
        self.cancel = threading.Event()
        self.restart = False        # start the app again afterwards
        self.waited = 0.0
        self.staged: Path | None = None     # the new version, unpacked and checked, waiting to go in
        self.previous: list[str] = []       # what the old version had in its folder
        self.home: Path | None = None       # a copy updated where it is: its folder
        self.unasked = False                # an app's or module's update by itself (_auto_update)
        self.closed_only = False            # Update closed apps must never quit a program
        self.dropped = False                # stopped by turning automatic updates off (_apply_update_preferences)
        self.offline = False                # it failed for want of a connection: the release isn't at fault
        self.release = None                 # the release being put in (its version is what gets recorded)

    @property
    def closed_app_update(self) -> bool:
        """Only a closed app can be left to try again. A module may have its engine running."""
        return self.unasked and not catalog.find(self.name).module


class _Bridge(QObject):
    """Carries results from worker threads back to Qt's."""
    checked = Signal(object)                  # {name: Release or error text}
    app_checked = Signal(str, object)         # one app's check (its card's menu): name, Release or error text
    progress = Signal(str, str, int, int)     # name, phase, done, total
    prepared = Signal(str, object)            # name, the staged folder of a checked new version
    finished = Signal(str, object)            # name, files installed (list) or an error (str)
    sensors_done = Signal(str, str)           # Hanami Sensors' setup: what it was asked, what went wrong ('' if nothing)
    monitors_found = Signal(object)           # the monitors with a brightness: [brightness.Monitor]
    hanami_staged = Signal(object, str)       # a newer Hanami, checked and waiting (its folder) - or what went wrong
    sound_polled = Signal(str, object, object)    # where the sound goes now (an output's id), the microphone
                                                  # muted, the volume (_AudioPoll)
    version_read = Signal(str, object, str)   # the app, (its exe, when that was changed), the version stamped in it
    sensors_known = Signal(object, str)       # Hanami Sensors as it is (sensors.State), what went wrong ('' if nothing)
    cable_done = Signal(str, int)             # VB-CABLE's helper: what it was asked, its answer (voice.run_helper)
    cable_known = Signal(bool, bool, str)     # VB-CABLE is installed, its endpoints are renamed, what went wrong
    cable_renamed = Signal(int)               # VB-CABLE's endpoints named without administrator permission: the answer
    leftovers_cleared = Signal()
    sound_moved = Signal()                    # Windows said the sound changed elsewhere (audio.watch)
    sound_done = Signal(object, object, object)   # what to do next, what the sound's work gave, what went wrong
    sign_in_done = Signal(object, object, object)     # likewise, for start with Windows' own thread
    programs_scanned = Signal(object, bool)   # what runs (win32.running_programs), and whether to look at the sound too


NOT_ASKED = 'not asked'


class _AudioPoll:
    """Where the sound goes - and, for the edge panel (mic), whether the microphone is muted and how
    loud the sound is - asked of Windows on a thread of Hanami's own (COM's, for as long as Hanami
    runs): each takes it a few ms, which on the windows' thread was a stutter in whatever was moving
    on screen, every 2 s. One question waits at most. The volume is set there too, as the panel's
    slider moves: only the newest of those waiting."""

    def __init__(self, answer):
        self._answer = answer
        self._asked: queue.Queue = queue.Queue(maxsize=1)
        self._volume: int | None = None     # to be set next
        threading.Thread(target=self._run, name='hanami-audio', daemon=True).start()

    def ask(self, mic: bool) -> None:
        try:
            self._asked.put_nowait(mic)
        except queue.Full:
            pass                            # one is waiting already

    def set_volume(self, percent: int) -> None:
        self._volume = percent
        self.ask(mic=False)

    def _run(self) -> None:
        while True:
            mic = self._asked.get()
            try:
                volume, self._volume = self._volume, None
                if volume is not None:
                    try:
                        audio.set_volume(volume)
                    except OSError:
                        traceback.print_exc()
                try:
                    now = audio.current()
                except OSError:
                    now = ''
                muted = level = NOT_ASKED
                if mic:
                    try:
                        muted = audio.mic_muted()
                    except OSError:
                        muted = None
                    try:
                        level = audio.volume()
                    except OSError:
                        level = None
                self._answer(now, muted, level)
            except Exception:  # noqa: BLE001 - this thread goes on, whatever one answer did
                traceback.print_exc()


class _SoundWork:
    """What changes the sound - the output it goes to, the microphone muted - done on a thread of
    Hanami's own, in the order asked: moving the sound to another output takes Windows a while
    (three roles, each told to its audio engine), and on the windows' thread the pop-up and the
    switch waited for all of it. Each then(result, error) runs back on the windows' thread. Start
    with Windows has one of its own (name), for schtasks."""

    def __init__(self, done: Signal, name: str = 'hanami-sound'):
        self._done = done
        self._jobs: queue.SimpleQueue = queue.SimpleQueue()
        self._pending = 0                   # asked, and its then() not yet run (the windows' thread's alone)
        done.connect(self._finish)
        threading.Thread(target=self._run, name=name, daemon=True).start()

    def do(self, work, then=None) -> None:
        self._pending += 1
        self._jobs.put((work, then))

    def idle(self) -> bool:
        """Nothing asked is still to be done, or answered (for tests)."""
        return self._pending == 0

    def _run(self) -> None:
        while True:
            work, then = self._jobs.get()
            result = error = None
            try:
                result = work()
            except OSError as problem:
                traceback.print_exc()
                error = problem
            except Exception as problem:  # noqa: BLE001 - this thread goes on, whatever one job did
                traceback.print_exc()
                error = problem
            try:
                self._done.emit(then, result, error)
            except RuntimeError:            # Hanami is closing
                return

    def _finish(self, then, result, error) -> None:
        self._pending -= 1
        if then is not None:
            then(result, error)
class _ProcessPoll:
    """What runs, looked at on a thread of Hanami's own: a process started since the last look
    costs it a few ms to read, which on the windows' thread was a stutter in whatever was moving on
    screen, every 2 s. One look waits at most; one asked with the sound wins over one without."""

    def __init__(self, answer):
        self._answer = answer
        self._asked: queue.Queue = queue.Queue(maxsize=1)
        self._sound = False                 # the waiting look is to look at the sound too
        threading.Thread(target=self._run, name='hanami-programs', daemon=True).start()

    def ask(self, sound: bool = False) -> None:
        self._sound = self._sound or sound
        try:
            self._asked.put_nowait(None)
        except queue.Full:
            pass                            # one is waiting already

    def _run(self) -> None:
        while True:
            self._asked.get()
            sound, self._sound = self._sound, False
            try:
                self._answer(win32.running_programs(), sound)
            except Exception:  # noqa: BLE001 - this thread goes on, whatever one look did
                traceback.print_exc()


class Controller(QObject):
    def __init__(self, startup: bool, updated: str = '', failed: str = '', reopen: str = ''):
        """Started at sign-in (startup), or by an update that just put this version in (updated:
        the version) or failed to and left this one (failed: the version that didn't go in). After
        an update, reopen names the windows that were open ('window', 'settings:<page>')."""
        super().__init__()
        self.settings = Settings()
        self.host = TrayHost(self)
        self.host.changed.connect(self._changed)
        self.host.menu_changed.connect(self._update_tray)
        self.host.notified.connect(self._notified)
        self.window: LauncherWindow | None = None
        self.manager = None
        self.settings_window: SettingsWindow | None = None
        self._settings_apps: list[str] = []         # the apps it was made listing (_make_settings)
        # Start with Windows: asked of schtasks, which can take seconds, on a thread of its own, in
        # the order asked. What the switch shows: None until the first answer.
        self._sign_in: bool | None = None
        self._sign_in_set: threading.Event | None = None      # the last switching, set once made so
        self._update_failed: dict[str, tuple[str, float]] = {}   # app: the version that didn't go in, when
        self._running: set[str] = set()
        self._starting: dict[str, float] = {}     # app: when its card stops saying "Starting…" anyway
        self.latest: dict[str, releases.Release] = {}
        self.problems: dict[str, str] = {}
        self.jobs: dict[str, _Job] = {}
        self._checking = False
        self._checked_at = 0.0
        self._checked_wall = 0.0
        self._check_failures: set[str] = set()
        self._check_errors: dict[str, str] = {}
        self._versions: dict[tuple, str] = {}
        self._bridge = _Bridge(self)
        self._bridge.checked.connect(self._releases_checked)
        self._bridge.app_checked.connect(self._app_checked)
        self._checking_apps: set[str] = set()
        self._bridge.progress.connect(self._job_progress)
        self._bridge.prepared.connect(self._job_prepared)
        self._bridge.finished.connect(self._job_finished)
        self._bridge.sensors_done.connect(self._sensors_done)
        self._bridge.monitors_found.connect(self._monitors_found)
        self._bridge.hanami_staged.connect(self._hanami_staged)
        self._bridge.sound_polled.connect(self._sound_polled)
        self._bridge.version_read.connect(self._version_read)
        self._bridge.sensors_known.connect(self._sensors_known)
        self._bridge.leftovers_cleared.connect(self._leftovers_cleared)
        self._reading: set[tuple] = set()           # exes whose versions are being read
        self._not_newest: set[str] = set()          # apps with no version stamp, known not to be the newest release
        self._sensors_busy = ''                     # what Hanami Sensors' setup is doing, while it runs
        self._quitting = False
        self.drop_window = None
        self.quick_drop = None
        self.voice = voice.Engine()                 # noise suppression's engine
        self._voice_watch = QTimer(self, interval=VOICE_WATCH)
        self._voice_watch.timeout.connect(self._watch_voice)
        self._cable_busy = ''                       # what VB-CABLE's setup is doing, while it runs
        self._cable_present: bool | None = None     # VB-CABLE's input is there: None until looked at
        self._cable_renamed = False                 # its endpoints are named Hanami Microphone (Feed)
        self._renaming = False                      # they are being named, without administrator permission
        self._rename_tried = -RENAME_EVERY          # when that was last tried (time.monotonic())
        self._voice_ticks = 0
        self._bridge.cable_done.connect(self._cable_done)
        self._bridge.cable_known.connect(self._cable_known)
        self._bridge.cable_renamed.connect(self._cable_renamed_quietly)
        if self.settings.voice_on and not voice.installed():
            self.settings.voice_on = False          # on, with the module gone: off, and Settings says why
        self._clearing = False                      # an update's leftovers being cleared away
        self._tray_shape = None                     # what the tray menu was last made of
        self._tray_stale = False                    # it has changed while open: made again once it closes
        self._audio = _AudioPoll(self._bridge.sound_polled.emit)
        self._sound = _SoundWork(self._bridge.sound_done)
        self._sign_in_work = _SoundWork(self._bridge.sign_in_done, name='hanami-sign-in')
        self._bridge.sound_moved.connect(self._sound_moved)
        try:
            audio.watch(self._bridge.sound_moved.emit)
        except (AttributeError, OSError):
            traceback.print_exc()                   # not told, then: looked at every 2 s still
        self._bridge.programs_scanned.connect(self._running_seen)
        self._programs = _ProcessPoll(self._bridge.programs_scanned.emit)
        self._self_update: str | None = None       # the version of Hanami being put in
        self._self_update_offline = False          # it stopped for want of a connection
        self._self_update_asked = False
        self._self_update_failed = failed           # not tried again by itself while this runs
        self._staged_self: Path | None = None
        self._hand_over_timer = QTimer(self, interval=HAND_OVER_EVERY * 1000)
        self._hand_over_timer.timeout.connect(self._try_hand_over)
        self.toasts = ToastStack(icons.render_app_icon(20))     # the cards in the corner
        early.mark('audio watched')
        self._make_tray()
        self._listen()
        early.mark('tray made')
        self.sound_popup: SoundPopup | None = None
        self._unmatched = ''                            # an output in use that is neither chosen one
        self.panel = EdgePanel(quiet=self._panel_quiet)
        from .ui.dropwindow import DropTarget
        self._panel_drop_targets = [DropTarget(surface, edge=self._edge_drop)
                                    for surface in (self.panel, self.panel.tab)]
        self.panel.open_app.connect(self.open_app)
        self.panel.open_hanami.connect(self.show_window)
        self.panel.open_drop.connect(self.show_drop)
        self.panel.output_clicked.connect(self.choose_output)
        self.panel.mic_clicked.connect(self.toggle_mic)
        self.panel.open_pin.connect(self.open_pin)
        self.panel.add_pins.connect(lambda: self.show_settings('Edge panel'))
        self.panel.showing.connect(self._fill_panel)
        self.sampler = Sampler()
        self.panel.stats_source = self.sampler.take
        self._pin_icons: dict[tuple, object] = {}
        self.panel.moved.connect(lambda place: setattr(self.settings, 'panel_place', place))
        self.panel.place = self.settings.panel_place
        self.panel.set_tab(*self.settings.panel_tab)
        self.panel.set_sensitivity(self.settings.panel_sensitivity)
        self.panel.set_pages(self.settings.panel_pages)
        self.panel.set_buttons(self.settings.panel_buttons)
        self.monitors = brightness.Monitors(self._bridge.monitors_found.emit)
        self._monitors: list | None = None          # as last found - None until they are
        self.panel.brightness_set.connect(self.monitors.set)
        self.panel.volume_set.connect(self._audio.set_volume)
        self.panel.set_brightness_shown(self.settings.panel_brightness)
        for change in (QApplication.instance().screenAdded, QApplication.instance().screenRemoved):
            change.connect(lambda _: self._look_for_monitors())
        self._look_for_monitors()
        self.panel.set_edge(self.settings.panel_edge)
        early.mark('edge panel made')
        self._panel_icons: dict[str, tuple] = {}
        self.screen_text = ScreenText(self)
        self.hotkeys = Hotkeys(self)
        self.hotkeys.pressed.connect(self._hotkey)
        self.sound_problem = self.text_problem = ''
        self._register_hotkeys()
        early.mark('hotkeys registered')
        theme.on_game(self._game_changed)
        self._poll = QTimer(self, interval=2000)
        self._poll.timeout.connect(self._poll_tick)
        self._poll.start()
        self._checks = QTimer(self, interval=CHECK_EVERY * 1000)
        self._checks.timeout.connect(self.check_releases)
        self._first_check = QTimer(self, singleShot=True)
        self._first_check.timeout.connect(self.check_releases)
        if self.settings.check_updates:
            self._checks.start()
            self._first_check.start(1000 if DEV else 8000)
        self._ticker = QTimer(self, interval=30000)          # "looked 5 minutes ago" stays true
        self._ticker.timeout.connect(self._show_checked)
        self._ticker.start()
        restarted = bool(updated or failed)                     # by an update: as it was, nothing more
        self._startup_apps(startup, restarted)
        if not startup and not DEV and not restarted:
            self.show_window()
        if reopen:
            QTimer.singleShot(0, lambda: self._reopen(reopen))
        if updated:
            self._say('Hanami', f'Hanami updated to {updated}.', icons.app_icon())
            win32.icon_changed(Path(sys.executable), win32.start_menu() / 'Hanami.lnk')
        elif failed:
            self._say('Hanami', f'Hanami did not update to {failed}. Some of its files were in use.',
                      icons.app_icon())
        self._clear_leftovers()
        self._clear_stale()                         # here, before anything can start a download
        threading.Thread(target=self._sweep, name='hanami-sweep', daemon=True).start()
        self._sign_in_work.do(win32.refresh_start_with_windows)      # an old Run entry becomes a task
        self._ask_sign_in()
        QTimer.singleShot(WARM_AFTER, self._warm_up)
        if self.settings.voice_on:
            QTimer.singleShot(VOICE_AFTER, self._voice_start)
        if self.settings.cable_rename == 'wanted' and voice.installed():
            QTimer.singleShot(VOICE_AFTER, self._look_at_cable)     # VB-CABLE's endpoints: named, if there now
        if not self.settings.set_up and getattr(sys, 'frozen', False):
            self.settings.set_up = True
            QTimer.singleShot(1000, self._add_to_start_menu)

    # ------------------------------------------------------------------ start with Windows

    def _ask_sign_in(self) -> None:
        self._sign_in_work.do(win32.starts_with_windows, self._sign_in_answered)

    def _sign_in_answered(self, on, error) -> None:
        if not self._sign_in_work.idle():
            return                              # switched again since: that one's answer is the truth
        self._sign_in = None if error is not None or on is None else bool(on)
        if self.settings_window is not None:
            self.settings_window.show_start_with_windows(self._sign_in)

    # ------------------------------------------------------------------ apps

    def is_running(self, name: str) -> bool:
        return name in self.host.members or name in self._running

    def _startup_apps(self, startup: bool, restarted: bool) -> None:
        if startup and not restarted:
            # _start_chosen takes a fresh process snapshot on the first event
            # loop turn. Scanning synchronously here too only delays sign-in.
            QTimer.singleShot(0, self._start_chosen)
            return
        self._refresh()
        if not DEV and not restarted and self.settings.start_with:
            QTimer.singleShot(2500, self._start_chosen)     # let the launcher paint first

    def open_app(self, name: str, startup: bool = False) -> None:
        """Start an app - or, if it is running, bring it up (each app does that for a second start).
        Started along with Hanami (startup), with the arguments that keep it in the background."""
        exe = self.settings.exe(name)
        if exe is None:
            if not startup:
                self.show_window()
            return
        process = QProcess()
        process.setProgram(str(exe))
        if startup:
            process.setArguments(list(catalog.BY_NAME[name].startup_args))
        process.setWorkingDirectory(str(exe.parent))
        environment = QProcessEnvironment()
        for key, value in installer.clean_environment().items():
            environment.insert(key, value)
        process.setProcessEnvironment(environment)
        result = process.startDetached()
        # PySide6 6.11 answers only whether it started, though its stubs still say (started, pid).
        started = result[0] if isinstance(result, tuple) else bool(result)
        if not started:
            self._say('Hanami', f'{name} did not start.', icons.app_icon())
        elif not self.is_running(name):
            # Its card says so until it is seen running (_refresh), or for STARTING_FOR at most.
            self._starting[name] = time.monotonic() + STARTING_FOR
            self._update_window()
            QTimer.singleShot(STARTING_FOR * 1000 + 100, self._refresh_soon)
        QTimer.singleShot(1500, self._refresh_soon)

    def quit_app(self, name: str) -> None:
        self.host.click(name, 'quit')
        QTimer.singleShot(1500, self._refresh_soon)

    def _start_chosen(self) -> None:
        """Start the apps chosen to start with Hanami that aren't running yet, in the background."""
        self._refresh()
        for name in self.settings.start_with:
            if not self.is_running(name):
                try:
                    self.open_app(name, startup=True)
                except Exception:                   # one that can't be started keeps none of the rest from it
                    traceback.print_exc()

    def _poll_tick(self) -> None:
        """Every 2 s: what runs - and, while a sound switch or the panel is in sight, where the
        sound goes and whether the microphone is muted, asked on threads of their own."""
        self._programs.ask(sound=False)
        if self._sound_toggles() or self.panel.isVisible():
            self._audio.ask(mic=self.panel.isVisible())

    def _refresh_soon(self) -> None:
        """_refresh, with what runs looked at on its own thread - for when nothing waits on the answer."""
        self._programs.ask(sound=True)

    def _refresh(self, sound: bool = True) -> None:
        """What runs, looked at here and now - for whatever asks is_running right after."""
        self._running_seen(win32.running_programs(), sound)

    def _running_seen(self, programs: set[str], sound: bool = True) -> None:
        running = set()
        for app in catalog.SUITE:
            exe = self.settings.exe(app.name)
            if exe is not None and os.path.normcase(str(exe)) in programs:
                running.add(app.name)
        changed = running != self._running
        self._running = running
        now = time.monotonic()
        self._starting = {n: until for n, until in self._starting.items() if until > now and not self.is_running(n)}
        if changed:
            self._changed()
            self._auto_update()
        elif self.window is not None and self.window.isVisible():
            self._update_window()
        if sound:
            self._update_sound()                # the output may have changed elsewhere (Windows' own settings)

    def _changed(self) -> None:
        self._update_tray()
        self._update_window()

    def _notified(self, app: str, title: str, body: str, more: dict | None = None) -> None:
        """An app's news, as a card with its icon. A click id it gave goes back to it, from the card
        and from its button. If the app has left by then, the click does nothing."""
        more = more or {}
        member = self.host.members.get(app)
        icon = member.icon if member is not None and not member.icon.isNull() else icons.app_icon()
        click, button = more.get('click'), more.get('button')
        go = (lambda: self._click_app(app, click)) if click else None
        self._say(title or app, body, icon, error=bool(more.get('error')),
                  action=(button, go) if button and go else None, clicked=go)

    def _click_app(self, name: str, item_id: str) -> None:
        """Pass a click back to an app. One that has quit since is opened instead."""
        if not self.host.click(name, item_id) and item_id != 'quit' and name in catalog.BY_NAME:
            self.open_app(name)

    def _say(self, title: str, body: str, icon: QIcon, **more) -> None:
        """A card in the corner, kept back while a full-screen game is in front."""
        self.toasts.later(title, body, logo=icon.pixmap(40, 40), **more)

    def _game_changed(self, quiet: bool) -> None:
        """A full-screen game was left: updates waiting on it go in. (The cards tell themselves.)"""
        if not quiet:
            self._auto_update()

    # ------------------------------------------------------------------ sound

    def _register_hotkeys(self) -> None:
        """The sound-output hotkey and the screen-text one, as set; what went wrong with each, if
        it couldn't be had (sound_problem, text_problem)."""
        s = self.settings
        problems = self.hotkeys.set({'sound': s.sound_hotkey if s.sound_hotkey_on else '',
                                     'text': s.text_hotkey if s.text_hotkey_on else ''})
        self.sound_problem, self.text_problem = problems.get('sound', ''), problems.get('text', '')

    def _hotkey(self, action: str) -> None:
        waited = feel.hotkey_waited()           # (only while Windows' hotkey message is being handled)
        if action == 'sound':
            self.switch_sound()
            feel.pressed('sound', self.sound_popup, waited)
        elif action == 'text':
            opening = not self.screen_text.is_open
            self.copy_screen_text()
            if opening and self.screen_text.shades:
                feel.pressed('screen text', self.screen_text.shades[0], waited)

    def copy_screen_text(self) -> None:
        """The screens frozen, to choose text on them and copy it (ui/screentext.py) - or, open
        already, closed."""
        if self.screen_text.is_open:
            self.screen_text.close()
        elif not suiteocr.available():
            self._say('Text recognition is not available', 'Add a language with text recognition in Windows '
                      'Settings, Time & language, Language & region.', icons.app_icon())
        else:
            self.screen_text.open()

    def outputs_chosen(self, present: list | None = None) -> dict:
        """The speakers and the headphones, as chosen in Settings - or, the first time, as their
        names suggest: headphones by name, speakers the output sound goes to now (or the first
        other one). A guess is kept, so it stays put until changed. {'speakers': (id, name), ...}."""
        s = self.settings
        chosen = {which: s.output(which) for which in ('speakers', 'headphones')}
        if present is not None:
            # Windows gives a device a new id when it is plugged into another port or its driver is
            # put in again (the user's Protocol Max did). The one output still of that name is it.
            ids = {o.id for o in present}
            for which, picked in chosen.items():
                same = [o for o in present if picked and picked[0] not in ids and o.name == picked[1]]
                if len(same) == 1:
                    chosen[which] = (same[0].id, same[0].name)
                    s.set_output(which, same[0].id, same[0].name)
        if all(chosen.values()) or s._flag('sound/guessed', False):
            return chosen
        try:
            present = audio.outputs() if present is None else present
            now = audio.current()
        except OSError:
            return chosen
        phones = next((o for o in present if sounds_like_headphones(o.name)), None)
        if chosen['headphones'] is None and phones is not None:
            chosen['headphones'] = (phones.id, phones.name)
        if chosen['speakers'] is None:
            others = [o for o in present if not chosen['headphones'] or o.id != chosen['headphones'][0]]
            speakers = next((o for o in others if o.id == now), None) or next(iter(others), None)
            if speakers is not None:
                chosen['speakers'] = (speakers.id, speakers.name)
        if chosen['speakers'] and chosen['headphones']:
            for which, (output_id, name) in chosen.items():
                s.set_output(which, output_id, name)
            s._store.setValue('sound/guessed', 'true')
        return chosen

    def choose_output(self, which: str, say: bool = False) -> None:
        """Send the sound to the speakers or the headphones (opening Settings to choose them if
        they aren't yet), and show where it went: the switch lit, and the pop-up (say) up, at once -
        the move itself is made on the sound's own thread, and a problem with it said once it's known."""
        picked = self.outputs_chosen().get(which)
        if picked is None:
            self.show_settings('Sound')
            return
        glyph = HEADPHONES if which == 'headphones' else SPEAKER
        if say:
            self._say_sound(picked[1], glyph)
        self._show_sound(picked[0], quick=True)
        self._sound.do(audio.outputs, lambda outputs, error: self._output_listed(which, outputs, error, say, glyph))

    def _output_listed(self, which: str, outputs, error, say: bool, glyph: str) -> None:
        """choose_output, once Windows' outputs are known: the one chosen (by its id now - a device's
        can change), moved to if it is connected."""
        if error is not None:
            self._sound_failed(glyph)
            return
        picked = self.outputs_chosen(outputs).get(which)
        if picked is None or picked[0] not in {o.id for o in outputs}:
            name = picked[1] if picked is not None else ('Headphones' if which == 'headphones' else 'Speakers')
            self._say_sound(f'{name} is not connected', glyph)
            self._sound_looked()
            return
        self._sound.do(lambda: audio.choose(picked[0]),
                       lambda _, error: self._sound_failed(glyph) if error is not None else self._sound_looked())

    def switch_sound(self) -> None:
        """The hotkey: from the speakers to the headphones, or back - or, without both chosen,
        to the next output there is. It says where the sound went."""
        chosen = self.outputs_chosen()
        if chosen['speakers'] and chosen['headphones']:
            try:
                now = audio.current()           # a ms or so: only the default output's id
            except OSError:
                now = ''
            self.choose_output('speakers' if now == chosen['headphones'][0] else 'headphones', say=True)
            return

        def work():
            output = audio.next_output([])
            if output is not None:
                audio.choose(output.id)
            return output

        def then(output, error):
            if error is not None:
                self._sound_failed('')
                return
            self._say_sound(output.name if output is not None else 'There is no other sound output')
            self._sound_looked()
        self._sound.do(work, then)

    def _say_sound(self, said: str, glyph: str = '') -> None:
        if self.sound_popup is None:
            self.sound_popup = SoundPopup()
        self.sound_popup.say(said, glyph)

    def _sound_failed(self, glyph: str) -> None:
        self._say_sound('The sound output could not be changed', glyph)
        self._sound_looked()

    def _sound_looked(self) -> None:
        """Where the sound goes, asked again on the sound's thread - the switches then show it as it is."""
        if self._sound_toggles() or self.panel.isVisible():
            self._audio.ask(mic=self.panel.isVisible())

    def _sound_toggles(self) -> list:
        return [owner.sound for owner in (self.window, self.panel) if owner is not None and owner.isVisible()]

    def _update_sound(self) -> None:
        """The switches at the top of Hanami's window and in the edge panel: lit on the speakers or
        the headphones, as the sound goes to one of them now."""
        if self.panel.isVisible():
            self._update_mic()
        if not self._sound_toggles():
            return
        try:
            now = audio.current()
        except OSError:
            now = ''
        self._show_sound(now)

    def _sound_moved(self) -> None:
        """Windows said the sound changed - the volume keys, its own flyout, another app, an output
        plugged in: what is in sight shows it now, not at the next look."""
        if self._sound_toggles() or self.panel.isVisible():
            self._audio.ask(mic=self.panel.isVisible())

    def _sound_polled(self, now: str, muted, volume=NOT_ASKED) -> None:
        self._show_sound(now)
        if muted != NOT_ASKED and self.panel.isVisible():
            self.panel.show_mic(muted)
        if volume != NOT_ASKED:
            self.panel.show_volume(volume)

    def _show_sound(self, now: str, quick: bool = False) -> None:
        """The switches lit for that output (an id). Not quick: one not matched is looked for again
        among Windows' outputs, by name (its id may have changed) - quick, it is lit only as known."""
        toggles = self._sound_toggles()
        if not toggles:
            return
        chosen = self.outputs_chosen()
        side = next((which for which, picked in chosen.items() if picked and picked[0] == now), None)
        if side is None and now and now != self._unmatched and not quick:
            self._unmatched = now                       # listed once per output, not every 2 s
            try:
                chosen = self.outputs_chosen(audio.outputs())   # one chosen may have a new id
            except OSError:
                pass
            side = next((which for which, picked in chosen.items() if picked and picked[0] == now), None)
        names = {which: picked[1] if picked else 'not chosen' for which, picked in chosen.items()}
        for toggle in toggles:
            toggle.show_output(side, f'Speakers: {names["speakers"]}\nHeadphones: {names["headphones"]}')

    def toggle_mic(self) -> None:
        """The panel's microphone button: shown muted, or not any more, at once - and made so on the
        sound's thread, then shown as Windows has it."""
        shown = self.panel.mic.muted
        if shown is None:
            return
        wanted = not shown
        self.panel.show_mic(wanted)

        def work():
            audio.mute_mic(wanted)
            return audio.mic_muted()
        self._sound.do(work, lambda muted, error: self._audio.ask(mic=True) if error is not None
                       else self.panel.show_mic(muted))

    def _update_mic(self) -> None:
        try:
            muted = audio.mic_muted()
        except OSError:
            muted = None
        self.panel.show_mic(muted)

    # ------------------------------------------------------------------ the edge panel

    def _panel_quiet(self) -> bool:
        """Respect fullscreen playback even when focus moves to another monitor."""
        return theme.quiet_now() or win32.fullscreen_in_front() or self.panel.covered()

    def _fill_panel(self) -> None:
        """The panel's apps, its shortcuts and its sound switch."""
        feel.pressed('panel', self.panel)           # from its coming out to its first frame
        self._show_panel_apps()
        self.panel.show_pins([(pin.name, self._pin_icon(pin)) for pin in self.settings.pinned])
        if 'stats' in self.settings.panel_pages:
            self.sampler.prepare()                  # NVIDIA's driver, loaded only for the stats page
            self.sampler.sensors.wake()             # Hanami Sensors started now, ready by the time it is in sight
        self._look_for_monitors()                   # each time: they may have been set by their own buttons
        self._audio.ask(mic=True)                   # (not here: it would stall the panel as it slides out)

    def _show_panel_apps(self) -> None:
        """The apps on this PC not turned off in Settings, a dot by those running."""
        hidden = self.settings.panel_hidden
        apps = []
        for app in catalog.SUITE:
            exe = self.settings.exe(app.name)
            if exe is None or app.name in hidden:
                continue
            apps.append((app.name, self._panel_icon(app.name, exe), self.is_running(app.name)))
        self.panel.show_apps(apps)

    def _panel_apps_changed(self, hidden: list) -> None:
        self.settings.panel_hidden = hidden
        self._show_panel_apps()

    def _look_for_monitors(self) -> None:
        """Read the monitors' brightness, on brightness' own thread - not while a game is in front,
        nor with the sliders off."""
        if self.settings.panel_brightness and not theme.quiet_now():
            self.monitors.look()

    def _monitors_found(self, found: list) -> None:
        self._monitors = found
        self.panel.show_brightness(found)
        if self.settings_window is not None:
            self.settings_window.show_monitors([monitor.name for monitor in found])

    def _window_sound_changed(self, on: bool) -> None:
        self.settings.window_sound = on
        if self.window is not None:
            self.window.sound.setVisible(on)

    def _brightness_changed(self, on: bool) -> None:
        self.settings.panel_brightness = on
        self.panel.set_brightness_shown(on)
        self._look_for_monitors()

    def _pin_icon(self, pin: pins.Pin):
        """Something pinned's icon, for the panel - kept while it is pinned."""
        key = (pin.kind, pin.target)
        if key not in self._pin_icons:
            self._pin_icons[key] = pins.icon(pin, 40, self.panel.devicePixelRatioF())
        return self._pin_icons[key]

    def open_pin(self, index: int) -> None:
        pinned = self.settings.pinned
        if 0 <= index < len(pinned):
            problem = pins.open_pin(pinned[index])
            if problem:
                self._say('Hanami', problem, icons.app_icon())

    def _sensors_asked(self, action: str) -> None:
        """Install (or update) or remove Hanami Sensors: its setup, run as administrator - Windows
        asks first - on a thread of its own, as it is waited for."""
        self._sensors_busy = 'Removing…' if action == '--uninstall' else 'Installing…'
        self._look_at_sensors()
        threading.Thread(target=lambda: self._bridge.sensors_done.emit(action, sensors.run_setup(action)),
                         name='hanami-sensors-setup', daemon=True).start()

    def _sensors_done(self, action: str, problem: str) -> None:
        self._sensors_busy = ''
        self._look_at_sensors(problem)
        if problem:
            self._say('Hanami Sensors', problem, icons.app_icon())

    def _look_at_sensors(self, problem: str = '') -> None:
        """Hanami Sensors as it is, for Settings - looked at on a thread (it reads two programs'
        versions, which the first time waits on Windows' Defender), and shown once known."""
        def look():
            try:
                self._bridge.sensors_known.emit(sensors.state(), problem)
            except Exception:  # noqa: BLE001 - left as it was shown
                traceback.print_exc()
        threading.Thread(target=look, name='hanami-sensors-state', daemon=True).start()

    def _sensors_known(self, state, problem: str) -> None:
        if self.settings_window is not None:
            self.settings_window.show_sensors(state, self._sensors_busy, problem)

    # ------------------------------------------------------------------ noise suppression

    def _voice_start(self) -> None:
        """Start the engine, if noise suppression is on and its module is here - and watch it."""
        if self._quitting or not self.settings.voice_on or not self.voice.available() \
                or catalog.VOICE.name in self.jobs:
            return
        self.voice.start(self.settings.voice_level, self.settings.voice_mic[0])
        self._voice_watch.start()

    def _voice_stop(self) -> None:
        self._voice_watch.stop()
        self.voice.stop()

    def _watch_voice(self) -> None:
        """Every 2 s while it is on: an engine that ended or hung is started again (voice.Engine.watch).
        Not while Hanami quits. A game in front changes nothing: the voice goes on."""
        if self._quitting or not self.settings.voice_on:
            return
        try:
            self.voice.watch()
        except Exception:  # noqa: BLE001 - looked at again in 2 s
            traceback.print_exc()

    def _voice_toggled(self, on: bool) -> None:
        self.settings.voice_on = on
        if on:
            self._voice_start()
        else:
            self._voice_stop()
        self._voice_wanted()

    def _voice_mic_chosen(self, mic_id: str, name: str) -> None:
        self.settings.set_voice_mic(mic_id, name)
        self.voice.set_mic(mic_id)

    def _voice_level_chosen(self, level: int) -> None:
        self.settings.voice_level = level
        self.voice.set_level(level)

    def _voice_wanted(self) -> None:
        """Settings > Noise suppression is in sight (each second): its status, from the engine's memory -
        and, every few seconds, whether VB-CABLE is there, looked at on a thread."""
        if self.settings_window is None:
            return
        self._voice_ticks += 1
        installed = self.voice.available()
        if installed and (self._cable_present is None or self._voice_ticks % CABLE_LOOK_EVERY == 0):
            self._look_at_cable()
        if installed and self._cable_present is None:
            return
        on = self.settings.voice_on
        try:
            line = voice.status_line(on, installed, bool(self._cable_present), self.voice)
        except Exception:  # noqa: BLE001 - shown as it was
            traceback.print_exc()
            return
        self.settings_window.show_voice(line, installed and bool(self._cable_present))

    # The module (catalog.VOICE): installed, updated and removed as an app is (install_app, _Job),
    # shown only on its Settings page.

    def _voice_module_asked(self, action: str) -> None:
        """Settings' Install noise suppression ('install') or Remove noise suppression ('remove').
        Removing turns it off and stops the engine first; VB-CABLE stays (Remove VB-CABLE removes it)."""
        name = catalog.VOICE.name
        if name in self.jobs or self._cable_busy:
            return
        if action in ('install', 'update'):
            self.install_app(name)                  # (an update is put in as an install is)
        elif action == 'check':
            self.check_releases()
        elif action == 'remove':
            if self.settings.voice_on:
                self.settings.voice_on = False
                if self.settings_window is not None:
                    self.settings_window.set_voice_on(False)
            self._voice_stop()
            self.uninstall_app(name, ask=False)
        self._show_voice_module()

    def _show_voice_module(self) -> None:
        """The module as it is, on its Settings page: installed or not, an install or removal under
        way (with its progress), what went wrong."""
        if self.settings_window is None:
            return
        name = catalog.VOICE.name
        job = self.jobs.get(name)
        busy = ''
        fraction = None
        if job is not None:
            busy = MODULE_BUSY['remove'] if job.kind == 'uninstall' else MODULE_BUSY.get(job.phase, MODULE_BUSY['place'])
            if job.phase == 'download' and job.total:
                busy = f'Downloading noise suppression…  {job.done / 1e6:.0f} of {job.total / 1e6:.0f} MB'
            if job.phase in ('download', 'unpack') and job.total:
                fraction = job.done / job.total
        installed = voice.installed()
        version = self.version_of(name, voice.engine_exe()) if installed else ''
        latest = self.latest.get(name)
        newer = latest.version if installed and self.update_available(name) else ''
        told = bool(version and latest is not None and not releases.is_newer(latest.version, version))
        self.settings_window.show_module(installed, busy, fraction, self.problems.get(name) or self._check_errors.get(name, ''),
                                         self.settings.installed(name) is not None, bool(self._cable_busy),
                                         version=version, newer=newer, checking=self._checking,
                                         latest=told)

    # VB-CABLE

    def _cable_asked(self, action: str) -> None:
        """Install, remove or rename VB-CABLE ('install', 'remove', 'rename'): HanamiVoice.exe run as
        administrator - Windows asks first - on a thread of its own, as it is waited for. Noise
        suppression goes off before it is removed."""
        if self._cable_busy or catalog.VOICE.name in self.jobs:
            return
        if action == 'remove' and self.settings.voice_on:
            self.settings.voice_on = False
            self._voice_stop()
            if self.settings_window is not None:
                self.settings_window.set_voice_on(False)
        self._cable_busy = {'remove': 'Removing VB-CABLE.', 'rename': 'Renaming the VB-CABLE devices.'}.get(
            action, 'Installing VB-CABLE.')
        self._show_cable()
        self._show_voice_module()
        threading.Thread(target=lambda: self._bridge.cable_done.emit(action, voice.run_helper(action)),
                         name='hanami-vbcable-setup', daemon=True).start()

    def _cable_done(self, action: str, code: int) -> None:
        self._cable_busy = ''
        answer = voice.helper_message(action, code)
        problem = ''
        if action == 'install' and code in (voice.DONE, voice.NOT_NAMED):
            self.settings.cable_pending = action
            # named now, or once its endpoints are there (at the next start, without asking: _cable_known)
            self.settings.cable_rename = 'done' if code == voice.DONE else 'wanted'
            self._say('Hanami', answer, icons.app_icon())
        elif action == 'remove' and code == voice.DONE:
            self.settings.cable_pending = action
            self.settings.cable_rename = ''
            self._say('Hanami', answer, icons.app_icon())
        elif action == 'rename' and code == voice.DONE:
            self.settings.cable_rename = 'done'
        elif answer:
            problem = answer
            self._say('Hanami', answer, icons.app_icon())
        self._look_at_cable(problem)
        self._show_voice_module()

    def _look_at_cable(self, problem: str = '') -> None:
        def look():
            try:
                installed, renamed = voice.cable_state()
                self._bridge.cable_known.emit(installed, renamed, problem)
            except Exception:  # noqa: BLE001 - left as it was shown
                traceback.print_exc()
        threading.Thread(target=look, name='hanami-vbcable-state', daemon=True).start()

    def _cable_known(self, installed: bool, renamed: bool, problem: str) -> None:
        first = self._cable_present is None
        self._cable_present = installed
        self._cable_renamed = renamed
        if installed and renamed and self.settings.cable_rename in ('wanted', 'ask'):
            self.settings.cable_rename = 'done'
        self._show_cable(problem)
        if first:
            self._voice_wanted()
        self._rename_quietly()

    def _rename_quietly(self) -> None:
        """VB-CABLE installed through Hanami, its endpoints there and not yet named: named without
        administrator permission (voice.rename_cable), at most once a minute. Refused, Settings offers
        Rename VB-CABLE devices instead."""
        if not self._cable_present or self._cable_renamed or self._renaming or self._cable_busy \
                or self.settings.cable_rename != 'wanted' or not voice.installed() \
                or catalog.VOICE.name in self.jobs or time.monotonic() - self._rename_tried < RENAME_EVERY:
            return
        self._renaming, self._rename_tried = True, time.monotonic()
        threading.Thread(target=lambda: self._bridge.cable_renamed.emit(voice.rename_cable()),
                         name='hanami-vbcable-rename', daemon=True).start()

    def _cable_renamed_quietly(self, code: int) -> None:
        self._renaming = False
        if code == voice.DONE:
            self.settings.cable_rename = 'done'
        elif code in (voice.ACCESS_DENIED, voice.NAME_FAILED):
            self.settings.cable_rename = 'ask'
        self._look_at_cable()                       # (NOT_NAMED: not there yet - tried again later)

    def _show_cable(self, problem: str | None = None) -> None:
        if self.settings_window is None or (self._cable_present is None and not self._cable_busy):
            return                                  # (not looked at yet: shown once it is)
        if problem is None:
            problem = self.settings_window.cable_problem.text() if not self.settings_window.cable_problem.isHidden() else ''
        cable = voice.Cable(bool(self._cable_present), voice.cable_bundled(), self.settings.cable_pending,
                            self._cable_renamed, self.settings.cable_rename == 'ask')
        self.settings_window.show_cable(cable, self._cable_busy, problem)

    def _pages_changed(self, names: list) -> None:
        self.settings.panel_pages = names
        self.panel.set_pages(names)

    def _buttons_changed(self, names: list) -> None:
        self.settings.panel_buttons = names
        self.panel.set_buttons(names)

    def _pins_changed(self, pinned: list) -> None:
        self.settings.pinned = pinned
        kept = {(pin.kind, pin.target) for pin in pinned}
        self._pin_icons = {key: icon for key, icon in self._pin_icons.items() if key in kept}
        shown = [(pin.name, self._pin_icon(pin)) for pin in pinned]    # now, not as the panel next slides out
        if self.panel.isVisible():
            self.panel.show_pins(shown)

    def _panel_icon(self, name: str, exe: Path):
        """An app's own icon, from its exe, for the panel - kept until the exe changes."""
        from PySide6.QtGui import QPixmap
        try:
            key = (str(exe), exe.stat().st_mtime)
        except OSError:
            key = None
        ratio = self.panel.devicePixelRatioF()
        kept = self._panel_icons.get(name)
        if kept is not None and kept[0] == (key, ratio):
            return kept[1]
        image = win32.exe_icon(exe, round(48 * ratio)) if key else None
        if image is not None:
            pixmap = QPixmap.fromImage(image)
            pixmap.setDevicePixelRatio(ratio)
        else:
            pixmap = catalog_icon(name, 48, ratio)
        self._panel_icons[name] = ((key, ratio), pixmap)
        return pixmap

    def _menu_icon(self, name: str, exe: Path | None) -> QIcon:
        """An app's own icon, from its exe, for the tray menu (made before the panel is) - kept
        until the exe changes."""
        from PySide6.QtGui import QPixmap
        try:
            key = (str(exe), exe.stat().st_mtime)
        except (OSError, AttributeError):
            key = None
        kept = self.__dict__.setdefault('_menu_icons', {}).get(name)
        if kept is not None and kept[0] == key:
            return kept[1]
        image = win32.exe_icon(exe, 32) if key else None
        icon = QIcon(QPixmap.fromImage(image)) if image is not None else QIcon(catalog_icon(name, 32))
        self._menu_icons[name] = (key, icon)
        return icon

    def _panel_changed(self, edge: str) -> None:
        self.settings.panel_edge = edge
        self.panel.set_edge(edge)

    def _tab_changed(self, length: int, thickness: int, opacity: int) -> None:
        longer = length != self.panel.tab.height()
        self.settings.panel_tab = length, thickness, opacity
        self.panel.set_tab(length, thickness, opacity)
        if longer:                      # the tab's length is how much of the edge opens it, too
            self.panel.preview_zone()

    def _sensitivity_changed(self, value: int) -> None:
        self.settings.panel_sensitivity = value
        self.panel.set_sensitivity(value)
        self.panel.preview_zone()

    def _output_chosen(self, which: str, output_id: str, name: str) -> None:
        self.settings.set_output(which, output_id, name)
        self.settings._store.setValue('sound/guessed', 'true')          # chosen: no guessing from now on
        self._update_sound()

    def _sound_changed(self, on: bool, hotkey: str) -> None:
        try:
            hotkey = normalize(hotkey) if hotkey else ''
        except HotkeyError as error:
            self.settings_window.show_sound_problem(str(error))
            return
        self.settings.set_sound(on, hotkey)
        self._register_hotkeys()
        if self.settings_window is not None:
            self.settings_window.show_sound_problem(self.sound_problem)

    def _text_changed(self, on: bool, hotkey: str) -> None:
        try:
            hotkey = normalize(hotkey) if hotkey else ''
        except HotkeyError as error:
            self.settings_window.show_text_problem(str(error))
            return
        self.settings.set_text_hotkey(on, hotkey)
        self._register_hotkeys()
        self._update_tray()                     # its menu names the hotkey
        if self.settings_window is not None:
            self.settings_window.show_text_problem(self.text_problem)

    def version_of(self, name: str, exe: Path | None) -> str:
        """The version of the copy on this PC, if it can be told."""
        if exe is None:
            return ''
        record = self.settings.installed(name)
        if record and exe == catalog.installed_exe(catalog.find(name)):
            return str(record.get('version') or '')
        try:
            key = (str(exe), exe.stat().st_mtime)
        except OSError:
            return ''
        if key in self._versions:
            return self._versions[key]
        if key not in self._reading:
            # Read on a thread: the first look at a big exe waits for Windows' Defender to scan it
            # (a third of a second, as Hanami's window first opened). Its card says it once known.
            self._reading.add(key)

            def read():
                self._bridge.version_read.emit(name, key, self._read_version(name, exe))
            threading.Thread(target=read, name='hanami-version', daemon=True).start()
        return ''

    def _read_version(self, name: str, exe: Path, release=None) -> str:
        """On a thread: the version of the copy at exe - stamped in it, else told by its hash
        against release (the newest known, if not given)."""
        try:
            return installer.exe_version(exe) or self._version_by_hash(name, exe, release)
        except Exception:  # noqa: BLE001 - no version, then
            return ''

    def _versions_with(self, found: dict, exes: dict) -> None:
        """On a check's thread, once its releases are in: each copy's version read now, so what the
        check then says (up to date, or an update) goes by both. exes: name -> exe, looked up
        before the thread began."""
        for name, exe in exes.items():
            release = found.get(name)
            if exe is None or not isinstance(release, releases.Release):
                continue
            try:
                key = (str(exe), exe.stat().st_mtime)
            except OSError:
                continue
            self._versions[key] = self._read_version(name, exe, release)

    def _version_by_hash(self, name: str, exe: Path, release=None) -> str:
        """On a thread: the version of an exe with none stamped in it (Homework Hub's before 1.12.18),
        told by whether it is, byte for byte, the newest release's (its SHA-256). One that isn't is
        noted in _not_newest: it is older than the newest release, as no copy of it is built here
        ahead of its releases. Until 2026-11-21 Hanami could not tell, and said it was up to date."""
        release = release or self.latest.get(name)
        if release is None or release.asset is None or not release.asset.sha256:
            return ''
        digest = hashlib.sha256()
        with open(exe, 'rb') as file:
            for chunk in iter(lambda: file.read(1 << 20), b''):
                digest.update(chunk)
        if digest.hexdigest().lower() == release.asset.sha256.lower():
            self._not_newest.discard(name)
            return release.version
        self._not_newest.add(name)
        return ''

    def _version_read(self, name: str, key: tuple, version: str) -> None:
        self._reading.discard(key)
        self._versions[key] = version
        if catalog.find(name).module:                           # its Settings page alone
            self._show_voice_module()
        elif self.window is not None:                           # its card alone
            self.window.cards[name].show_state(self.card_state(name))
            self._sync_manager(name)

    def built_here(self, name: str) -> Path | None:
        """The folder of a local build or registered Setup install that Hanami updates
        where it is. Not a copy pointed to by hand. (Homework Hub, with an updater of its own,
        is offered its updates too, but not put in by itself: _auto_update.)"""
        app = catalog.find(name)
        exe = self.settings.exe(name)
        if exe is None or self.settings.installed(name):
            return None
        if exe != app.dev_build and not (exe == catalog.installed_exe(app) and win32.setup_registered(app.exe_name, exe.parent)):
            return None
        return exe.parent

    def update_available(self, name: str) -> bool:
        """A newer release of an app Hanami installed, or of a copy built on this PC."""
        release = self.latest.get(name)
        if release is None or release.asset is None:
            return False
        record = self.settings.installed(name)
        if record is not None:
            return releases.is_newer(release.version, record.get('version'))
        if self.built_here(name) is None:
            return False
        version = self.version_of(name, self.settings.exe(name))
        if not version:
            return name in self._not_newest              # no version stamped in it, and not the newest release
        return releases.is_newer(release.version, version)

    def _unrecorded_exes(self, names: list[str]) -> dict:
        """The exes of the apps whose version Hanami has no record of (it didn't install them)."""
        return {name: self.settings.exe(name) for name in names if self.settings.installed(name) is None}

    def _forget_unknown_versions(self) -> None:
        """New releases known: versions not told before (one judged against the release by its
        hash) are read again."""
        self._versions = {key: version for key, version in self._versions.items() if version}

    # ------------------------------------------------------------------ releases

    def check_releases(self) -> None:
        """Ask GitHub, in the background, for each app's newest release."""
        if self._checking:
            return
        self._checking = True
        self._show_checked()
        self._update_window()
        self._show_voice_module()
        apps = list(catalog.SUITE) + list(catalog.MODULES) + [catalog.HANAMI]
        exes = self._unrecorded_exes([app.name for app in catalog.SUITE + catalog.MODULES])

        def work():
            results = releases.latest_all(apps)
            self._versions_with(results, exes)
            self._bridge.checked.emit(results)

        threading.Thread(target=work, name='hanami-check', daemon=True).start()

    def check_app(self, name: str) -> None:
        """Ask GitHub for one app's newest release now (its card's Check for updates); the outcome
        shows on its card for a while, and an update found shows its Update button."""
        if name not in catalog.BY_NAME or name in self._checking_apps or name in self.jobs:
            return
        self._checking_apps.add(name)
        self._sync_manager(name)
        self._card_note(name, 'Checking for updates…')
        app = catalog.BY_NAME[name]
        exes = self._unrecorded_exes([name])

        def work():
            try:
                result = releases.latest(app)
            except releases.ReleaseError as error:
                result = str(error)
            except Exception as error:  # noqa: BLE001 - a bug here must not take Hanami down
                result = f'The update check failed: {error}'
            self._versions_with({name: result}, exes)
            self._bridge.app_checked.emit(name, result)

        threading.Thread(target=work, name=f'hanami-check-{name}', daemon=True).start()

    def _app_checked(self, name: str, result) -> None:
        self._checking_apps.discard(name)
        if isinstance(result, releases.Release) and result.asset is not None:
            self._check_failures.discard(name)
        else:
            self._check_failures.add(name)
        retrying = self._check_errors.pop(name, None) is not None
        if isinstance(result, releases.Release):
            self.latest[name] = result
            self._forget_unknown_versions()
            exe = self.settings.exe(name)
            record = self.settings.installed(name)
            have = str(record.get('version') or '') if record else self.version_of(name, exe)
            if result.asset is None:
                note = 'This release has no Windows download.'
            elif self.update_available(name) or (have and releases.is_newer(result.version, have)):
                note = f'Version {result.version} is available.'
            elif exe is None or not have:
                # not here, or its version not yet told: only what the newest is (never "up to date"
                # unless it is known to be)
                note = f'The latest version is {result.version}.'
            else:
                note = 'Up to date.'
        else:
            note = str(result) or 'The update check failed.'
        if retrying and name in self._check_failures:
            self._check_errors[name] = note
        self._update_window()
        self._show_checked()
        self._card_note(name, note, 6000)

    def _card_note(self, name: str, note: str, ms: int = 0) -> None:
        card = self.window.cards.get(name) if self.window is not None else None
        if card is not None:
            card.show_note(note, ms)

    def _releases_checked(self, results: dict) -> None:
        self._checking = False
        self._checked_at = time.monotonic()
        self._checked_wall = time.time()
        self._check_failures = {name for name, answer in results.items()
                                if not isinstance(answer, releases.Release) or answer.asset is None}
        self._forget_unknown_versions()
        # A network outage belongs in the footer once, not on every empty card.
        # A successful version lookup cannot resolve an installation error.
        self._check_errors.clear()
        repeated = len(results) > 1 and all(isinstance(r, str) for r in results.values()) and len(set(results.values())) == 1
        for name, result in results.items():
            if isinstance(result, releases.Release):
                self.latest[name] = result
            elif not repeated and catalog.known(name) and name not in self.jobs and self.settings.exe(name) is None:
                self._check_errors[name] = result
        self._auto_update()
        for app in catalog.SUITE:
            if self.update_available(app.name) and app.name not in self.jobs \
                    and self.settings.told(app.name) != self.latest[app.name].version:
                self.settings.set_told(app.name, self.latest[app.name].version)
                if self.settings.notify_updates:
                    then = (f'It installs when {app.name} closes.' if self.settings.auto_update
                            else 'Open Hanami to update it.')
                    self._say('Hanami', f'{app.name} {self.latest[app.name].version} is available. {then}',
                              icons.app_icon())
        self._update_window()
        self._show_checked()
        self._show_voice_module()

    def _auto_update(self) -> None:
        """With updates installing by themselves: each app Hanami installed that has a newer
        release and isn't running now. One that is waits until it quits. And Hanami itself."""
        # Off keeps the Hanami switch's saved value, even when a manual check finds a release.
        if not self.settings.check_updates or theme.quiet_now():
            return
        newer = self.hanami_update()
        if self.settings.update_hanami and newer is not None and newer.version != self._self_update_failed:
            self.update_hanami(asked=False)
        # The modules are parts of Hanami: updated as it is (Update Hanami by itself), quietly - the
        # engine is stopped for the swap and started again (_when_quit, _job_finished).
        for module in catalog.MODULES:
            if self.settings.update_hanami and self.update_available(module.name) and module.name not in self.jobs \
                    and not self._cable_busy and not self._failed_lately(module.name):
                self._install_automatically(module.name)
        if not self.settings.auto_update:
            return
        for app in catalog.SUITE:
            if app.updates_itself and not app.updated_while_closed and self.settings.installed(app.name) is None:
                continue                # a copy Hanami didn't install updates itself; Update is there if asked
            if self.update_available(app.name) and app.name not in self.jobs and not self.is_running(app.name) \
                    and not self._holding(app.name) and not self._failed_lately(app.name) \
                    and not self._updating_itself(app):
                self._install_automatically(app.name)

    def _install_automatically(self, name: str) -> None:
        self.install_app(name)
        if name in self.jobs:
            self.jobs[name].unasked = True

    def _updating_itself(self, app, home: Path | None = None) -> bool:
        """Whether an app with its own updater has just closed for that: it unpacks its new version as
        <folder>.update, and once closed swaps it in. An old one was only left behind."""
        if not app.updates_itself:
            return False
        home = home or self.built_here(app.name) or catalog.install_dir(app)
        try:
            return time.time() - installer.beside(home, '.update').stat().st_mtime < 3600
        except OSError:
            return False

    def _failed_lately(self, name: str) -> bool:
        """The newest release is one that didn't go in less than a day ago: not tried again by
        itself (asked for, install_app tries at once). Cancelling isn't failing."""
        version, when = self._update_failed.get(name, ('', 0.0))
        release = self.latest.get(name)
        return release is not None and release.version == version \
            and time.monotonic() - when < RETRY_FAILED_AFTER

    # ------------------------------------------------------------------ Hanami itself

    def hanami_update(self) -> releases.Release | None:
        """A newer release of Hanami that this copy can put in - none run from source."""
        mine = self.latest.get(catalog.HANAMI.name)
        if DEV or installer.own_folder() is None or mine is None or mine.asset is None:
            return None
        return mine if releases.is_newer(mine.version, __version__) else None

    def update_hanami(self, asked: bool = True) -> None:
        """Put the newest Hanami in: downloaded, unpacked and checked beside this one while it runs
        on; then handed over to (asked: at once; by itself, once Hanami isn't in use)."""
        release = self.hanami_update()
        if asked and self._self_update is not None:
            # One already under way by itself, waiting for Hanami to be out of use (or still
            # downloading): asked for, it goes ahead now. Until 0.1.48 this did nothing, and one
            # waiting behind an open Settings window waited for as long as it stayed open.
            self._self_update_asked = True
            self._update_window()
            if self._staged_self is not None:
                self._hand_over()
            return
        if release is None or self._self_update is not None or self._clearing:
            return                                      # (clearing: once the last update's leftovers are gone)
        self._self_update, self._self_update_asked = release.version, asked
        self._update_window()
        home = installer.own_folder()

        def work():
            try:
                self._bridge.hanami_staged.emit(installer.prepare_self(release, home), '')
            except releases.ReleaseError as error:
                self._self_update_offline = isinstance(error, releases.Offline)
                self._bridge.hanami_staged.emit(None, str(error))
            except Exception as error:  # noqa: BLE001 - said, never an error box
                self._bridge.hanami_staged.emit(None, f'Hanami did not update: {error}')

        threading.Thread(target=work, name='hanami-self-update', daemon=True).start()

    def _hanami_staged(self, staged, problem: str) -> None:
        if staged is None:
            if self._self_update_asked:
                self._say('Hanami', problem, icons.app_icon())
            # (cut off, it is tried again at the next look for updates, and goes on from there)
            self._self_update_failed = '' if self._self_update_offline else self._self_update or ''
            self._self_update_offline = False
            self._self_update = None
            self._update_window()
            return
        self._staged_self = Path(staged)
        if self._self_update_asked:
            self._hand_over()
        else:
            self._try_hand_over()

    def _in_use(self) -> bool:
        """Whether a restart now would be in the way: a game or anything full screen in front, a
        window of Hanami's in front (being used), its panel out, or an app being installed (not one only
        downloading by itself: that goes on from where it was after the restart). An open
        window that isn't in front doesn't hold it up: it comes back after the restart (_reopen).
        Until 0.1.63 any open window did, and the update waited for as long as one stayed open."""
        used = [w for w in (self.window, self.settings_window) if w is not None and w.isVisible() and w.isActiveWindow()]
        panel_out = self.panel is not None and self.panel.isVisible()
        sharing = getattr(self, 'drop_window', None)
        quick = getattr(self, 'quick_drop', None)
        return bool(theme.quiet_now() or win32.fullscreen_in_front() or used or panel_out
                    or (quick and quick.isVisible())
                    or (sharing and (sharing.busy or sharing.isVisible() or sharing.bridge.session))
                    or any(not (job.closed_app_update and job.phase in ('wait', 'download')) for job in self.jobs.values()))

    def _open_windows(self) -> str:
        """The windows open now, for the restarted Hanami to open again: 'window,settings:Sound'."""
        names = []
        if self.window is not None and self.window.isVisible():
            names.append('window')
        if self.settings_window is not None and self.settings_window.isVisible():
            index = self.settings_window.pages.currentIndex()
            names.append('settings:' + SettingsWindow.PAGES[index][1] if 0 <= index < len(SettingsWindow.PAGES)
                         else 'settings')
        return ','.join(names)

    def _reopen(self, which: str) -> None:
        """Open again the windows that were open before an update's restart, where they were, behind
        whatever is in front now: they don't take the focus."""
        for name in which.split(','):
            if name == 'window':
                self._make_window()
                self._update_window()
                self.window.setAttribute(Qt.WA_ShowWithoutActivating, True)
                self.window.show()
                self.window.setAttribute(Qt.WA_ShowWithoutActivating, False)
            elif name.startswith('settings'):
                self.show_settings(name.partition(':')[2], activate=False)

    def _try_hand_over(self) -> None:
        if self._staged_self is None:
            return
        if not self.settings.check_updates or not self.settings.update_hanami:
            self._hand_over_timer.stop()   # still available for Update now
        elif not self._in_use():
            self._hand_over()
        elif not self._hand_over_timer.isActive():
            self._hand_over_timer.start()

    def _hand_over(self) -> None:
        """Start the new version from where it waits, to finish the update once this one has quit
        (finish_update) - then quit."""
        staged, self._staged_self = self._staged_self, None
        self._hand_over_timer.stop()
        reopen = self._open_windows()
        try:
            subprocess.Popen([str(staged / catalog.HANAMI.exe_name), '--finish-update', str(installer.own_folder()),
                              str(os.getpid()), *(['--reopen', reopen] if reopen else [])],
                             cwd=str(staged), env=installer.clean_environment(),
                             creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP)
        except OSError as error:
            installer.throw_away(staged)
            self._hanami_staged(None, f'Hanami did not update: {error}')
            return
        self.quit()

    def _clear_leftovers(self) -> None:
        """What an update left beside Hanami's folder - once the program that finished it has
        gone (it may take a moment). On a thread: it is a whole Hanami. No update starts meanwhile."""
        home = installer.own_folder()
        if home is None or DEV or self._self_update is not None:
            return
        self._clearing = True
        tries, apart = LEFTOVER_TRIES

        def clear():
            try:
                for attempt in range(tries):
                    if attempt:
                        time.sleep(apart)
                    if installer.clear_leftovers(home):
                        break
            finally:
                self._bridge.leftovers_cleared.emit()
        threading.Thread(target=clear, name='hanami-leftovers', daemon=True).start()

    def _clear_stale(self) -> None:
        """Downloads and half-made new versions an earlier run left (installer.clear_stale). Only
        the installed Hanami's, at its start: a run from source shares those folders with it."""
        if DEV or installer.own_folder() is None or self.jobs:
            return
        try:
            installer.clear_stale()
        except Exception:  # noqa: BLE001 - only tidying: Hanami starts all the same
            traceback.print_exc()

    @staticmethod
    def _sweep() -> None:
        """Folders thrown away (installer.throw_away) but left half deleted, as Hanami quit meanwhile."""
        home = installer.own_folder()
        for folder in [catalog.programs()] + ([home.parent] if home is not None else []):
            if folder.is_dir():
                installer.sweep(folder)

    def _leftovers_cleared(self) -> None:
        self._clearing = False
        self._auto_update()                             # one found meanwhile goes in now

    def _show_checked(self) -> None:
        """The settings' line on updates: when Hanami last looked, and what it found."""
        if self.settings_window is None:
            return
        available = self._available_updates()
        if self._checking:
            text = 'Checking for updates…'
        elif not self._checked_wall:
            text = 'Not checked yet.' if self.settings.check_updates else 'Updates are checked only on request.'
        else:
            minutes = int((time.time() - self._checked_wall) // 60)
            hours = minutes // 60
            when = ('just now' if minutes < 1 else f'{minutes} minute{"s" if minutes != 1 else ""} ago'
                    if minutes < 60 else f'{hours} hour{"s" if hours != 1 else ""} ago')
            if self._check_failures:
                found = 'The update check was incomplete. Check again.'
            elif not available:
                found = 'Everything is up to date.'
            elif len(available) == 1:
                found = 'One update is available.'
            else:
                found = f'{len(available)} updates are available.'
            text = f'Checked {when}. {found}'
        self.settings_window.show_available(available, self._update_statuses(available))
        self.settings_window.show_checked(text, self._checking)

    def _update_statuses(self, available: dict[str, str]) -> dict[str, str]:
        """Only closed suite apps with a valid check qualify. Modules and Hanami have separate actions."""
        statuses = {}
        for app in catalog.SUITE:
            name = app.name
            if name not in available:
                continue
            if name in self.jobs:
                status = 'In progress'
            elif self._checking or name in self._checking_apps:
                status = 'Checking'
            elif name in self._check_failures:
                status = 'Check failed'
            elif self.is_running(name) or name in self._starting:
                status = 'Running'
            elif app.updates_itself and not app.updated_while_closed and self.settings.installed(name) is None:
                status = 'Updates itself'
            else:
                status = ''
            statuses[name] = status
        return statuses

    def _update_closed_apps(self) -> None:
        """A one-time manual update. Recheck each target and leave active programs alone."""
        if self._checking or self._clearing:
            return
        self._refresh(sound=False)                          # what runs now, not as last looked at
        for name, status in self._update_statuses(self._available_updates()).items():
            if not status and not self._holding(name) and not self._updating_itself(catalog.find(name)):
                self.install_app(name, closed_only=True)
        self._show_checked()

    def _hanami_updates_changed(self, on: bool) -> None:
        self.settings.update_hanami = on
        self._apply_update_preferences()

    def _updates_changed(self, check: bool, notify: bool, auto: bool) -> None:
        self.settings.set_updates(check, notify, auto)
        if check and not self._checks.isActive():
            self._checks.start()
            if not self._checked_at or time.monotonic() - self._checked_at > CHECK_AGAIN:
                self.check_releases()
        elif not check:
            self._checks.stop()
            self._first_check.stop()
        self._apply_update_preferences()
        self._show_checked()

    def _apply_update_preferences(self) -> None:
        """Apply the choice to pending updates too. Never interrupt a file swap or a manual update."""
        for job in list(self.jobs.values()):
            if not job.unasked or job.phase == 'place':
                continue
            enabled = self.settings.update_hanami if catalog.find(job.name).module else self.settings.auto_update
            if not self.settings.check_updates or not enabled:
                job.dropped = True
                self.cancel_install(job.name)
        self._auto_update()
        self._try_hand_over()

    def show_page(self, name: str) -> None:
        app = catalog.HANAMI if name == catalog.HANAMI.name else catalog.BY_NAME[name]
        release = self.latest.get(name)
        QDesktopServices.openUrl(QUrl(release.page(app) if release else app.releases_page))

    # ------------------------------------------------------------------ installing

    def install_app(self, name: str, *, repair: bool = False, closed_only: bool = False) -> None:
        """Install an app, or update the copy Hanami installed, from its newest release.

        The new version is downloaded, unpacked and checked while the old one
        keeps running; only the swap itself waits for it to quit.
        """
        if name in self.jobs:
            return
        home = self.built_here(name)
        kind = 'update' if self.settings.installed(name) or home else 'install'
        if closed_only and kind != 'update':
            return
        job = self.jobs[name] = _Job(name, 'repair' if repair else kind)
        job.closed_only = closed_only
        job.home = home
        self.problems.pop(name, None)
        self._check_errors.pop(name, None)
        self._download(job)

    def uninstall_app(self, name: str, ask: bool = True) -> None:
        if name in self.jobs or not self.settings.installed(name):
            return
        if ask:
            parent = self.manager if self.manager and self.manager.isVisible() else self.window
            if not ask_first(parent, f'Uninstall {name}?', 'Its settings and saved files are kept.', 'Uninstall'):
                return
            if name in self.jobs or not self.settings.installed(name):     # one began while it asked
                return
        job = self.jobs[name] = _Job(name, 'uninstall')
        self._when_quit(job, self._remove)

    def cancel_install(self, name: str) -> None:
        job = self.jobs.get(name)
        if job is not None:
            job.cancel.set()
            if job.phase == 'quit':
                self._job_finished(name, 'Cancelled.')

    def _holding(self, name: str) -> bool:
        """Is a program running from the app's install folder? Another copy, such as
        a build of it elsewhere, doesn't stand in an install's way."""
        job = self.jobs.get(name)
        home = (job.home if job is not None else None) or self.built_here(name) or catalog.install_dir(catalog.find(name))
        folder = os.path.normcase(str(home)) + os.sep
        return any(path.startswith(folder) for path in win32.running_programs())

    def _when_quit(self, job: _Job, then) -> None:
        """Quit the app if it runs from its folder - Windows won't let its files be replaced - then go on."""
        if job.cancel.is_set() or self.jobs.get(job.name) is not job:
            return
        if not self._holding(job.name):
            then(job)
            return
        if job.closed_only:
            self._job_finished(job.name, 'Cancelled.')       # opened meanwhile: left alone, still listed as running
            return
        if catalog.find(job.name).module:
            # The engine runs from the module's folder: stopped, and started again once it is put in
            if job.waited == 0:
                self._voice_stop()
            elif job.waited >= QUIT_WAIT:
                self._job_finished(job.name, 'Noise suppression did not stop. Restart Hanami and try again.')
                return
            job.waited += 0.5
            self._show_voice_module()
            QTimer.singleShot(500, lambda: (self._refresh(), self._when_quit(job, then)))
            return
        if job.waited == 0 and job.name in self.host.members:
            self.host.click(job.name, 'quit')
        elif job.waited == 0:
            self._job_finished(job.name, f'Quit {job.name} first, then try again.')
            return
        if job.waited >= QUIT_WAIT:
            self._job_finished(job.name, f'{job.name} did not quit. Quit it, then try again.')
            return
        job.waited += 0.5
        self._update_window()
        QTimer.singleShot(500, lambda: (self._refresh(), self._when_quit(job, then)))

    def _download(self, job: _Job) -> None:
        app = catalog.find(job.name)
        record = self.settings.installed(job.name) or {}
        previous = list(record.get('files') or [])
        known = self.latest.get(job.name)
        job.previous = previous
        job.phase = 'download'
        self._update_window()
        last = [None, 0.0]

        def progress(phase, done, total):
            # Each 64 KB chunk, or each file unpacked, would be a repaint: the window's thread did
            # little else (0.1.31). A tenth of a second apart is plenty - and each new step at once.
            now = time.monotonic()
            if phase == last[0] and now - last[1] < PROGRESS_EVERY and done < total:
                return
            last[0], last[1] = phase, now
            self._bridge.progress.emit(job.name, phase, done, total)

        def work():
            try:
                release = known or releases.latest(app)
                job.release = release
                if known is None:
                    self.latest[job.name] = release
                options = {'fresh': True} if job.kind == 'repair' else {}
                self._bridge.prepared.emit(job.name, installer.prepare(app, release, progress, job.cancel,
                                                                       have=job.home, **options))
            except releases.ReleaseError as error:
                job.offline = isinstance(error, releases.Offline)
                self._bridge.finished.emit(job.name, str(error))
            except Exception as error:  # noqa: BLE001 - shown on the card, never an error box
                self._bridge.finished.emit(job.name, f'{job.name} was not installed: {error}')

        threading.Thread(target=work, name=f'hanami-install-{app.name}', daemon=True).start()

    def _job_prepared(self, name: str, staged) -> None:
        job = self.jobs.get(name)
        if job is None or job.cancel.is_set():
            installer.throw_away(staged)
            if job is not None:
                self._job_finished(name, 'Cancelled.')
            return
        job.staged = staged
        if (job.closed_only or job.closed_app_update) and not self._still_wanted(job):
            self._job_finished(name, 'Cancelled.')
            return
        job.restart = (not job.closed_only and (job.kind == 'install' or self._holding(name))
                       and not catalog.find(name).module)
        job.phase = 'quit'
        self._when_quit(job, self._place)

    def _still_wanted(self, job: _Job) -> bool:
        """Whether an update for a closed app alone may go in, now it is downloaded. Not if the app was opened
        meanwhile (it isn't closed for it: tried again once it closes), or updated itself, or is just
        doing so - its folder is gone for a moment then."""
        app = catalog.find(job.name)
        home = job.home or catalog.install_dir(app)
        exe = home / app.exe_name
        if job.closed_only and (self.is_running(job.name) or job.name in self._starting):
            return False
        if self._holding(job.name) or self._updating_itself(app, home) or not exe.is_file():
            return False
        have = self._read_version(job.name, exe)
        return not have or releases.is_newer(job.release.version, have)

    def _place(self, job: _Job) -> None:
        app = catalog.find(job.name)
        job.phase = 'place'
        self._update_window()
        if app.module:
            self._show_voice_module()

        def work():
            try:
                self._bridge.finished.emit(job.name, installer.finish(app, job.staged, job.previous, home=job.home))
            except releases.ReleaseError as error:
                self._bridge.finished.emit(job.name, str(error))
            except Exception as error:  # noqa: BLE001
                self._bridge.finished.emit(job.name, f'{job.name} was not installed: {error}')

        threading.Thread(target=work, name=f'hanami-place-{app.name}', daemon=True).start()

    def _remove(self, job: _Job) -> None:
        app = catalog.find(job.name)
        files = list((self.settings.installed(job.name) or {}).get('files') or [])
        job.phase = 'remove'
        self._update_window()
        if app.module:
            self._show_voice_module()

        def work():
            try:
                installer.uninstall(app, files)
                self._bridge.finished.emit(job.name, [])
            except releases.ReleaseError as error:
                self._bridge.finished.emit(job.name, str(error))
            except Exception as error:  # noqa: BLE001
                self._bridge.finished.emit(job.name, f'{job.name} was not removed: {error}')

        threading.Thread(target=work, name=f'hanami-remove-{app.name}', daemon=True).start()

    def _job_progress(self, name: str, phase: str, done: int, total: int) -> None:
        job = self.jobs.get(name)
        if job is not None:
            job.phase, job.done, job.total = phase, done, total
            if catalog.find(name).module:
                self._show_voice_module()
            elif self.window is not None:                   # its card alone
                self.window.cards[name].show_state(self.card_state(name))
                self._sync_manager(name)

    def _job_finished(self, name: str, result) -> None:
        job = self.jobs.pop(name, None)
        if job is None:
            return
        if isinstance(result, str) and job.staged is not None:
            installer.throw_away(job.staged)                # a checked new version that never went in
        module = catalog.find(name).module
        if not isinstance(result, str):
            self._update_failed.pop(name, None)
        elif result != 'Cancelled.' and not job.cancel.is_set() and not job.offline and job.kind != 'uninstall' \
                and (job.phase != 'quit' or module):        # (an app that didn't quit: again once it has)
            release = job.release or self.latest.get(name)
            if release is not None:
                self._update_failed[name] = (release.version, time.monotonic())
        if isinstance(result, str):
            self.problems[name] = '' if result == 'Cancelled.' else result
            if module:
                self._voice_start()                         # (if on: the update did not go in, the old one goes on)
        elif job.kind == 'uninstall':
            self.settings.set_installed(name, None)
            if not module:
                self.settings.record_activity(name, 'Uninstalled')
                self._manage_startup(name, False)
            self.problems.pop(name, None)
        elif module:
            # A part of Hanami: nothing said (its page shows it), and the engine started again if it ran
            version = (job.release or self.latest[name]).version
            if job.home is None:
                self.settings.set_installed(name, version, result)
            self.settings.set_told(name, version)
            self.problems.pop(name, None)
            self._voice_start()                             # (if it is on)
        else:
            # The version that went in, not the newest known now: a check during the job (0.5.70
            # out while 0.5.67 downloaded) had 0.5.67 recorded as 0.5.70, and 0.5.70 never offered.
            version = (job.release or self.latest[name]).version
            if job.home is None:
                self.settings.set_installed(name, version, result)
            self.settings.set_told(name, version)
            self.problems.pop(name, None)
            event = {'install': 'Installed', 'update': 'Updated to', 'repair': 'Repaired'}[job.kind]
            self.settings.record_activity(name, f'{event} {version}')
            message = {'install': f'{name} {version} is installed.', 'repair': f'{name} {version} was repaired.',
                       'update': f'{name} updated to {version}.'}
            self._say('Hanami', message[job.kind], icons.app_icon())
            if job.restart and not DEV:
                # A new install opens; an update starts again in the tray, as it was (the user's wish)
                self.open_app(name, startup=job.kind != 'install')
        if module:
            self._show_voice_module()
            self._cable_present = None                  # (looked at again, with the module as it is now)
            self._voice_wanted()
        self._refresh()
        self._changed()
        self._show_checked()
        if job.dropped and isinstance(result, str):
            self._auto_update()                             # turned on again before it had stopped

    # ------------------------------------------------------------------ tray

    def _make_tray(self) -> None:
        self.tray = QSystemTrayIcon(icons.app_icon(), self)
        self._menu = QMenu()
        self._menu.aboutToShow.connect(self._update_tray)
        self._menu.aboutToHide.connect(lambda: self._tray_stale and QTimer.singleShot(0, self._update_tray))
        self.tray.setContextMenu(self._menu)
        self.tray.activated.connect(self._tray_clicked)
        self._update_tray()
        self.tray.show()

    def _update_tray(self) -> None:
        """The tray menu - made again only when what it holds changes, and never while it is open:
        an app's tooltip changing each second (Grabbit's speeds, as it downloads) closed it under
        the pointer. A change while it is open waits until it closes."""
        members = sorted(self.host.members.values(), key=lambda m: catalog.ORDER.get(m.name, 99))
        not_running = [app for app in catalog.SUITE
                       if not self.is_running(app.name) and self.settings.exe(app.name) is not None]
        names = ', '.join(m.name for m in members)
        self.tray.setToolTip(f'Hanami - {names}' if names else 'Hanami')
        sharing = getattr(self, 'drop_window', None)
        syncing = bool(sharing and sharing.bridge.session)
        sending = bool(sharing and sharing.busy)
        shape = ([(m.name, m.icon.cacheKey(), json.dumps(m.items, sort_keys=True)) for m in members],
                 [app.name for app in not_running], self._text_keys(), syncing, sending)
        if shape == self._tray_shape:
            return
        menu = self._menu
        if menu.isVisible():
            self._tray_stale = True
            return
        self._tray_shape, self._tray_stale = shape, False
        menu.clear()
        for member in members:
            sub = menu.addMenu(member.icon, member.name)
            self._fill(sub, member)
        if not_running:
            start = menu.addMenu('Start')
            for app in not_running:                 # with their icons, as the running ones above have
                start.addAction(self._menu_icon(app.name, self.settings.exe(app.name)), app.name,
                                lambda n=app.name: self.open_app(n))
        menu.addSeparator()
        menu.addAction('Copy text from the screen' + (f'	{self._text_keys()}' if self._text_keys() else ''),
                       self.copy_screen_text)
        menu.addAction('Hanami Drop' + (' · Sending files' if sending else ''), self.show_drop)
        if syncing:
            menu.addAction('Stop clipboard sync', sharing.bridge.stop)
        opener = menu.addAction(icons.app_icon(), 'Open Hanami', self.show_window)
        font = QFont(opener.font())
        font.setBold(True)
        opener.setFont(font)
        menu.addAction('Settings', self.show_settings)
        menu.addAction('Quit Hanami', self.quit)

    def _text_keys(self) -> str:
        """The screen-text hotkey, for the tray menu - none until it is had (the tray comes first)."""
        s = self.settings
        return s.text_hotkey if s.text_hotkey_on and getattr(self, 'text_problem', 'not yet') == '' else ''

    def _fill(self, menu: QMenu, member) -> None:
        for item in member.items:
            if item.get('separator'):
                menu.addSeparator()
                continue
            action = QAction(str(item.get('text', '')), menu)
            item_id = item.get('id')
            action.setEnabled(bool(item.get('enabled', True)) and isinstance(item_id, str))
            if item.get('checkable'):
                action.setCheckable(True)
                action.setChecked(bool(item.get('checked')))
            if item.get('default'):
                font = QFont(action.font())
                font.setBold(True)
                action.setFont(font)
            if isinstance(item_id, str):
                action.triggered.connect(lambda _=False, n=member.name, i=item_id: self._click_app(n, i))
            menu.addAction(action)

    def _tray_clicked(self, reason) -> None:
        if reason == QSystemTrayIcon.Trigger:
            self.show_window()

    # ------------------------------------------------------------------ window

    def _warm_up(self) -> None:
        """What Qt and Windows set up the first time a window shows, done now, soon after Hanami
        starts and unseen: the list of fonts, the panel's and the window's own native windows, and
        the icons pinned to the panel. The panel's first slide stuttered for 0.1-0.4 s, and the
        window's first opening took 0.7 s. Not while a game is in front: once it has gone."""
        if theme.quiet_now():
            QTimer.singleShot(WARM_AFTER, self._warm_up)
            return
        glyph_font(12).exactMatch()
        self.panel.winId()
        for pin in self.settings.pinned:
            self._pin_icon(pin)
        window = self._make_window()
        window.winId()
        window.grab()                   # drawn once unseen: its first opening is then 0.2 s quicker
        QTimer.singleShot(WARM_SETTINGS_AFTER, self._warm_settings)
        if self.settings.text_hotkey_on:
            # Windows' text readers, made off the UI thread: the first screen read took 50 ms more.
            threading.Thread(target=suiteocr.available, daemon=True).start()

    def _warm_settings(self) -> None:
        """Settings, made and drawn once unseen - a while after the main window, so the two don't
        come together: it is the largest window, and was the slowest to open the first time."""
        if theme.quiet_now():
            QTimer.singleShot(WARM_AFTER, self._warm_settings)
            return
        if self.settings_window is not None or not self._server.isListening():
            return                      # made already - or this Hanami is going (its server closed)
        # Keep the embedded page non-native so it can join the launcher stack.
        self._make_settings().grab()

    def _shortcut_groups(self) -> list:
        """Hanami's keyboard shortcuts, for its sheet (Ctrl+/): the hotkeys as they are set now."""
        s = self.settings
        anywhere = [(s.sound_hotkey, 'Switch the sound output')] if s.sound_hotkey_on else []
        if s.text_hotkey_on:
            anywhere.append((s.text_hotkey, 'Copy text from the screen'))
        return ([('Anywhere', anywhere)] if anywhere else []) + [
            ('Copying text from the screen', [('Enter', 'Copy what is chosen'), ('Ctrl+A', 'Choose all of it'),
                                              ('Esc', 'Stop')]),
            ('In this window', [('Ctrl+K', 'Search apps, settings and actions'), ('Ctrl+/', 'These shortcuts'),
                                 ('Esc', 'Go back or close Home')])]

    def show_manager(self, name: str = '') -> None:
        from .ui.management import AppManager
        if self.manager is None:
            self.manager = AppManager(self._make_window())
            self.manager.selected.connect(self._present_app)
            self.manager.action.connect(self._manage_action)
            self.manager.startup.connect(self._manage_startup)
        self.manager.choose(name, self._listed_apps())
        self._present_app(self.manager.name)
        self.window.show_detail(self.manager)

    def _source(self, name: str, state: CardState) -> str:
        if not state.exe:
            return ''
        if state.installed:
            return 'hanami'
        if self.built_here(name) is None:
            return 'external'
        return 'build' if state.exe == catalog.BY_NAME[name].dev_build else 'setup'

    def _present_app(self, name: str) -> None:
        state = self.card_state(name)
        release = self.latest.get(name)
        self.manager.pin.setText('Unpin from Home' if self.window.cards[name].pinned else 'Pin to Home')
        self.manager.present(state, source=self._source(name, state),
                             startup=name in self.settings.start_with,
                             checking=self._checking or name in self._checking_apps,
                             failed=name in self._check_failures,
                             notes=release.notes if release and release.asset else '',
                             history=self.settings.activity(name))

    def _sync_manager(self, name: str = '') -> None:
        if self.manager is not None and self.manager.isVisible() and (not name or name == self.manager.name):
            self._present_app(self.manager.name)

    def _manage_startup(self, name: str, on: bool) -> None:
        chosen = self.settings.start_with
        if on and name not in chosen:
            self.settings.start_with = [*chosen, name]
        elif not on and name in chosen:
            self.settings.start_with = [item for item in chosen if item != name]
        if self.settings_window is not None:
            check = self.settings_window.start_with.get(name)
            if check is not None:
                with QSignalBlocker(check):
                    check.setChecked(on)
        self._sync_manager(name)

    def _manage_action(self, name: str, action: str) -> None:
        state = self.card_state(name)
        source = self._source(name, state)
        if action == 'settings':
            self.show_settings('Updates')
        elif action == 'pin':
            self.window.home.pin(name)
        elif action == 'notes':
            self.show_page(name)
        elif action == 'folder' and state.exe:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(state.exe.parent)))
        elif action == 'cancel':
            self.cancel_install(name)
        elif state.busy:
            return
        elif action == 'open':
            if state.exe:
                self.open_app(name)
            else:
                self.install_app(name)
        elif action == 'quit' and state.in_tray:
            self.quit_app(name)
        elif action == 'update' and state.update:
            self.install_app(name)
        elif action == 'check':
            self.check_app(name)
        elif action == 'locate':
            self.window._locate(name, self.manager)
        elif action == 'remove' and source == 'hanami':
            self.uninstall_app(name)
        elif action == 'windows' and source == 'setup':
            QDesktopServices.openUrl(QUrl('ms-settings:appsfeatures'))
        elif action == 'repair' and source in ('hanami', 'setup') and state.version and state.latest == state.version:
            yes = ask_first(self.manager, f'Repair {name}?',
                            f'Hanami downloads {name} {state.version} again, closes it and replaces its program files. '
                            'Your settings and saved files stay.', 'Repair')
            # A release check or automatic update may finish during the question.
            current = self.card_state(name)
            if (yes and name not in self.jobs and current.exe == state.exe and self._source(name, current) == source
                    and current.version == current.latest == state.version and name not in self._check_failures
                    and not self._checking and name not in self._checking_apps):
                self.install_app(name, repair=True)
        self._sync_manager(name)

    def _make_drop(self):
        if self.drop_window is None:
            from .ui.dropwindow import DropWindow
            self.drop_window = DropWindow()
            self.drop_window.activity.connect(self._update_tray)
            self.drop_window.notice.connect(lambda text: self._say('Hanami Drop', text, icons.app_icon()))
        return self.drop_window

    def show_drop(self, paths=(), point=None):
        return self._make_drop().present(paths, point)

    def _edge_drop(self, source, kind, paths, point):
        if self.quick_drop is None:
            if not paths:
                return False
            if self.panel.drop_blocked():
                feel.write('edge drop', 0, 'drag blocked by panel visibility')
                return False
            from .ui.quickdrop import QuickDrop
            self.quick_drop = QuickDrop(self._make_drop(), self.panel.drop_blocked)
            self.panel.suppressed.connect(self.quick_drop.suppress)
        return self.quick_drop.drag(source, kind, paths, point)

    def _make_window(self) -> LauncherWindow:
        if self.window is None:
            self.window = LauncherWindow()
            self.window.drop_requested.connect(self.show_drop)
            from .ui.dropwindow import DropTarget
            self._launcher_drop_target = DropTarget(self.window, self.show_drop)
            self.window.home.custom = self.settings.home_pins
            self.window.home.pins_changed.connect(self.settings.set_home_pins)
            self.window.sound.setVisible(self.settings.window_sound)
            suitesettings.shortcut_sheet(self.window, 'Hanami', self._shortcut_groups)
            self.window.settings_clicked.connect(self.show_settings)
            self.window.settings_page_requested.connect(self.show_settings)
            self.window.open_app.connect(self.open_app)
            self.window.quit_app.connect(self.quit_app)
            self.window.install_app.connect(self.install_app)
            self.window.cancel_install.connect(self.cancel_install)
            self.window.uninstall_app.connect(self.uninstall_app)
            self.window.show_page.connect(self.show_page)
            self.window.update_hanami.connect(self.update_hanami)
            self.window.check_updates.connect(self.check_releases)
            self.window.check_app.connect(self.check_app)
            self.window.manage_apps.connect(self.show_manager)
            self.window.exe_chosen.connect(self._exe_chosen)
            self.window.output_clicked.connect(self.choose_output)
            self._update_window()
        return self.window

    def show_window(self) -> None:
        if self.window is None or not self.window.isVisible():
            feel.pressed('window', self._make_window())
        self._make_window()
        self._update_window()
        if not self.window.isVisible():
            self.window.go_home()
        self.window.show()
        self.window.raise_()
        self.window.activateWindow()
        self._audio.ask(mic=self.panel.isVisible())
        if self.settings.check_updates and self._checked_at and time.monotonic() - self._checked_at > CHECK_AGAIN:
            self.check_releases()

    def _listed_apps(self) -> list[str]:
        return [a.name for a in catalog.SUITE if self.listed(a.name)]

    def _settings_made_with(self) -> tuple:
        """What Settings is made from: the settings as they are (each changed only in Settings
        itself, so it shows them as they are), and the apps it lists."""
        s = self.settings
        return ((s.start_with, bool(self._sign_in),
                 (s.check_updates, s.notify_updates, s.auto_update, s.update_hanami),
                 (s.sound_hotkey_on, s.sound_hotkey), s.panel_edge, s.panel_tab,
                 s.pinned, s.panel_pages, s.panel_brightness,
                 (s.text_hotkey_on, s.text_hotkey), s.panel_buttons,
                 s.window_sound, s.panel_hidden),
                self._listed_apps())

    def _make_settings(self) -> SettingsWindow:
        """Settings, made if it isn't yet - or made again, while put away, if the apps it lists have
        changed since (it is made unseen soon after Hanami starts: an app put in later is listed)."""
        window = self.settings_window
        if window is not None and not window.isVisible() and self._listed_apps() != self._settings_apps:
            window.deleteLater()
            window = self.settings_window = None
        if window is not None:
            return window
        args, apps = self._settings_made_with()
        self._settings_apps = apps
        s = self.settings
        self.settings_window = SettingsWindow(*args, apps=apps, panel_sensitivity=s.panel_sensitivity,
                                              voice=(s.voice_on, s.voice_mic[0], s.voice_level), embedded=True)
        self.settings_window.show_start_with_windows(self._sign_in)
        self.settings_window.startup_changed.connect(self._startup_changed)
        self.settings_window.sound_changed.connect(self._sound_changed)
        self.settings_window.window_sound_changed.connect(self._window_sound_changed)
        self.settings_window.text_changed.connect(self._text_changed)
        self.settings_window.output_chosen.connect(self._output_chosen)
        self.settings_window.panel_changed.connect(self._panel_changed)
        self.settings_window.tab_changed.connect(self._tab_changed)
        self.settings_window.sensitivity_changed.connect(self._sensitivity_changed)
        self.settings_window.pins_changed.connect(self._pins_changed)
        self.settings_window.pages_changed.connect(self._pages_changed)
        self.settings_window.panel_apps_changed.connect(self._panel_apps_changed)
        self.settings_window.sensors_asked.connect(self._sensors_asked)
        self.settings_window.voice_toggled.connect(self._voice_toggled)
        self.settings_window.voice_mic_chosen.connect(self._voice_mic_chosen)
        self.settings_window.voice_level_chosen.connect(self._voice_level_chosen)
        self.settings_window.voice_wanted.connect(self._voice_wanted)
        self.settings_window.cable_asked.connect(self._cable_asked)
        self.settings_window.voice_module_asked.connect(self._voice_module_asked)
        self.settings_window.brightness_changed.connect(self._brightness_changed)
        self.settings_window.buttons_changed.connect(self._buttons_changed)
        self.settings_window.updates_changed.connect(self._updates_changed)
        self.settings_window.hanami_updates_changed.connect(self._hanami_updates_changed)
        self.settings_window.check_now.connect(self.check_releases)
        self.settings_window.review_update.connect(self.show_manager)
        self.settings_window.update_closed.connect(self._update_closed_apps)
        self.settings_window.update_hanami_now.connect(lambda: self.update_hanami(asked=True))
        self.settings_window.show_page.connect(self.show_page)
        self.settings_window.open_url.connect(lambda url: QDesktopServices.openUrl(QUrl(url)))
        return self.settings_window

    def show_settings(self, page: str = '', activate: bool = True) -> None:
        opening = self.settings_window is None or not self.settings_window.isVisible()
        window = self._make_settings()
        launcher = self._make_window()
        launcher.show_detail(window)
        if opening:
            feel.pressed('settings', window)
        if self._sign_in is None and self._sign_in_work.idle():
            self._ask_sign_in()                     # the first asking went wrong
        if page:
            self.settings_window.open_page(page)
        self._look_at_sensors()
        self.settings_window.show_monitors(None if self._monitors is None else [m.name for m in self._monitors])
        self._sound.do(audio.outputs, self._settings_outputs)      # Windows' outputs: listed on the sound's thread
        self._sound.do(voice.microphones, self._settings_mics)    # microphones, likewise
        self._show_voice_module()
        self._show_cable()
        if voice.installed():
            self._look_at_cable()
        self.settings_window.show_sound_problem(self.sound_problem)
        self.settings_window.show_text_problem(self.text_problem)
        self._show_checked()
        self._show_hanami_update()
        if not activate:                            # reopened after an update: behind what is in front
            launcher.setAttribute(Qt.WA_ShowWithoutActivating, True)
            launcher.show()
            launcher.setAttribute(Qt.WA_ShowWithoutActivating, False)
            return
        launcher.show()
        launcher.raise_()
        launcher.activateWindow()

    def _settings_outputs(self, outputs, error) -> None:
        if self.settings_window is not None:
            outputs = outputs if error is None else []
            self.settings_window.show_outputs(outputs, self.outputs_chosen(outputs))

    def _settings_mics(self, mics, error) -> None:
        if self.settings_window is not None:
            self.settings_window.show_microphones(mics if error is None else [], self.settings.voice_mic)

    def listed(self, name: str) -> bool:
        """Whether Hanami shows the app: always, or - one only_once_installed - while it is on this
        PC (or a job on it is under way, so an uninstall's card stays until it is done)."""
        app = catalog.BY_NAME[name]
        return not app.only_once_installed or self.settings.exe(name) is not None or name in self.jobs

    def card_state(self, name: str) -> CardState:
        exe = self.settings.exe(name)
        release = self.latest.get(name)
        job = self.jobs.get(name)
        return CardState(exe=exe, running=self.is_running(name), in_tray=name in self.host.members,
                         version=self.version_of(name, exe), installed=self.settings.installed(name) is not None,
                         latest=release.version if release and release.asset else '',
                         update=self.update_available(name),
                         problem=self.problems.get(name) or self._check_errors.get(name, ''),
                         busy=job.phase if job else '', done=job.done if job else 0,
                         total=job.total if job else 0, starting=name in self._starting,
                         check_failed=bool(self._check_errors.get(name) and not self.problems.get(name)))

    def _update_window(self) -> None:
        self._show_hanami_update()
        if self.settings_window is not None and self.settings_window.available.isVisible():
            self._show_checked()
        if self.window is None:
            return
        self.window.arrange([app.name for app in catalog.SUITE if self.listed(app.name)])
        for app in catalog.SUITE:
            self.window.cards[app.name].show_state(self.card_state(app.name))
        self._sync_manager()
        mine = self.latest.get(catalog.HANAMI.name)
        self.window.show_checking(self._checking, self._just_found_nothing(), bool(self._check_failures))
        self.window.show_hanami(mine.version if mine and releases.is_newer(mine.version, __version__) else '',
                                self._self_update or '', self.hanami_update() is not None,
                                waiting=self._staged_self is not None and not self._self_update_asked)

    def _just_found_nothing(self) -> bool:
        """Looked in the last minute, and nothing here is out of date."""
        return (not self._check_failures and bool(self._checked_wall)
                and time.time() - self._checked_wall < 60 and not self._newer_names())

    def _available_updates(self) -> dict[str, str]:
        """Each name the Updates page lists, with its newer version."""
        out = {app.name: self.latest[app.name].version for app in catalog.SUITE if self.update_available(app.name)}
        for module in catalog.MODULES:
            if self.update_available(module.name):
                out['Noise suppression'] = self.latest[module.name].version
        mine = self.latest.get(catalog.HANAMI.name)
        if mine and releases.is_newer(mine.version, __version__):
            out['Hanami'] = mine.version
        return out

    def _newer_names(self) -> list[str]:
        """What the last look found, as names and versions."""
        return [f'{"noise suppression" if name == "Noise suppression" else name} {version}'
                for name, version in self._available_updates().items()]

    def _show_hanami_update(self) -> None:
        """Settings > Updates' button to update Hanami now: with a newer Hanami to put in."""
        if self.settings_window is None:
            return
        newer = self.hanami_update()
        self.settings_window.show_hanami_update(newer.version if newer is not None else '',
                                                bool(self._self_update and self._self_update_asked))

    def _exe_chosen(self, name: str, path: str) -> None:
        self.settings.set_exe(name, path)
        self._refresh()
        self._update_window()

    def _startup_changed(self, on: bool, names: list[str]) -> None:
        self.settings.start_with = names
        self._sync_manager()
        if self._sign_in is None or on == self._sign_in:
            return                  # not known yet (the switch can't be used), or only the apps changed
        self._sign_in = on
        made = self._sign_in_set = threading.Event()

        def work():
            try:
                win32.set_start_with_windows(on)
            except Exception:  # noqa: BLE001 - the answer below says how it is
                traceback.print_exc()
            made.set()
            return win32.starts_with_windows()
        self._sign_in_work.do(work, self._sign_in_answered)

    def _add_to_start_menu(self) -> None:
        """First run: Hanami in the Start menu, and the suite apps that aren't there yet."""
        folder = win32.start_menu()
        wanted = [('Hanami', Path(sys.executable))]
        wanted += [(app.name, self.settings.exe(app.name)) for app in catalog.SUITE]
        for name, exe in wanted:
            link = folder / f'{name}.lnk'
            if exe is not None and not link.exists():
                try:
                    win32.make_shortcut(link, exe)
                except Exception:  # noqa: BLE001 - a missing shortcut is no reason to fail
                    pass

    def quit(self) -> None:
        self._quitting = True
        if getattr(self, 'quick_drop', None):
            self.quick_drop.clear()
        if getattr(self, 'drop_window', None):
            self.drop_window.shutdown()
        self._voice_watch.stop()
        try:
            self.voice.stop()                       # (it would end with Hanami anyway: its --parent)
        except Exception:  # noqa: BLE001 - Hanami quits all the same
            traceback.print_exc()
        for job in self.jobs.values():
            job.cancel.set()
        if self._sign_in_set is not None:
            self._sign_in_set.wait(10)              # a switch just flipped is still made so
        self.hotkeys.clear()
        self.panel.set_edge('')
        self.host.close()
        self.tray.hide()
        QApplication.quit()

    # ------------------------------------------------------------------ one copy at a time

    def _listen(self) -> None:
        QLocalServer.removeServer(SERVER_NAME)
        self._server = QLocalServer(self)
        self._server.setSocketOptions(QLocalServer.UserAccessOption)
        self._server.newConnection.connect(self._connection)
        self._server.listen(SERVER_NAME)

    def _connection(self) -> None:
        """Someone at Hanami's socket - a second start of it, or quit_app.py: what it says is read
        once it has arrived. Waited for here, a connection that took its time froze the windows."""
        while self._server.hasPendingConnections():
            socket = self._server.nextPendingConnection()
            socket.readyRead.connect(lambda s=socket: self._asked(s))
            socket.disconnected.connect(socket.deleteLater)
            QTimer.singleShot(ASKED_TOO_LONG, socket, socket.abort)
            if socket.bytesAvailable():
                self._asked(socket)

    def _asked(self, socket: QLocalSocket) -> None:
        if socket.property('asked'):
            return
        socket.setProperty('asked', True)
        words = bytes(socket.readAll()).decode('utf-8', 'replace').split()
        reply = ''
        if not words or words[0] == 'show':
            self.show_window()
        elif words[0] == 'settings':
            self.show_settings(words[1] if len(words) > 1 else '')
        elif words[0] == 'quit':
            QTimer.singleShot(0, self.quit)
        elif DEV and words[0] == 'state':
            reply = json.dumps({
                'members': {m.name: {'items': m.items, 'tooltip': m.tooltip, 'pid': m.pid}
                            for m in self.host.members.values()},
                'listening': self.host.listening, 'running': sorted(self._running),
                'checking': self._checking,
                'latest': {n: r.version for n, r in self.latest.items()},
                'problems': {n: p for n, p in (self._check_errors | self.problems).items() if p},
                'installed': {a.name: self.settings.installed(a.name) for a in catalog.SUITE
                              if self.settings.installed(a.name)},
                'jobs': {n: j.phase for n, j in self.jobs.items()},
                'cards': {a.name: {k: str(v) for k, v in vars(self.card_state(a.name)).items()}
                          for a in catalog.SUITE}})
        elif DEV and words[0] == 'click' and len(words) >= 3:
            reply = str(self.host.click(' '.join(words[1:-1]), words[-1]))
        elif DEV and words[0] == 'check':
            self.check_releases()
        elif DEV and words[0] == 'install' and len(words) >= 2:
            self.install_app(' '.join(words[1:]))
        elif DEV and words[0] == 'uninstall' and len(words) >= 2:
            self.uninstall_app(' '.join(words[1:]), ask=False)
        elif DEV and words[0] == 'cancel' and len(words) >= 2:
            self.cancel_install(' '.join(words[1:]))
        if reply:
            socket.write(reply.encode('utf-8'))
        socket.disconnectFromServer()               # once what was written has gone


def send(message: str, reply: bool = False) -> str | None:
    socket = QLocalSocket()
    socket.connectToServer(SERVER_NAME)
    if not socket.waitForConnected(400):
        return None
    socket.write(message.encode('utf-8'))
    socket.waitForBytesWritten(500)
    answer = ''
    if reply and socket.waitForReadyRead(3000):
        answer = bytes(socket.readAll()).decode('utf-8', 'replace')
    socket.disconnectFromServer()
    return answer


def self_test(argv: list[str]) -> int:
    """Load what a real start loads and answer with the version - the build's check."""
    target = argv[argv.index('--self-test') + 1] if len(argv) > argv.index('--self-test') + 1 else ''
    app = QApplication(argv[:1])
    theme.install(app)
    try:
        icons.render_app_icon(32)
        LauncherWindow().grab()                  # painted, never shown
        from .ui.dropwindow import DropWindow
        from .ui.ukon import drawings
        from .ui.quickdrop import QuickDrop
        drop_window = DropWindow()
        drop_window.grab()
        QuickDrop(drop_window)
        drawings('petals').image('classic-cream', 0, False)
        drawings('progress').image('open', 0, False)
        SettingsWindow([], False, (True, True, False)).grab()
        EdgePanel().grab()
        ScreenText()
        # Windows' text recognition came along (whether or not this PC has a reader set up).
        from winrt.windows.graphics.imaging import SoftwareBitmap  # noqa: F401
        from winrt.windows.media.ocr import OcrEngine  # noqa: F401
        win32.running_programs()
        releases.verify_and_parse                # the release checks are in the build
        installer.exe_version(Path(sys.executable))
        answer = __version__
    except Exception as error:  # noqa: BLE001 - answered, not raised: no error box on the desktop
        answer = f'FAILED {type(error).__name__}: {error}'
    if target:
        Path(target).write_text(answer, encoding='utf-8')
    else:
        print(answer)
    app.quit()
    return 0 if not answer.startswith('FAILED') else 1


def finish_update(argv: list[str]) -> int:
    """Run by a new version of Hanami, from where it was unpacked and checked (or --from): once the
    old one (its pid) has quit, take its place in its folder, and start there - told it was
    updated, or, if it couldn't be, the old version told so. --no-restart starts nothing (tests)."""
    at = argv.index('--finish-update')
    home, pid = Path(argv[at + 1]), int(argv[at + 2])
    staged = Path(argv[argv.index('--from') + 1]) if '--from' in argv else Path(sys.executable).parent
    if not installer.wait_for(pid, QUIT_WAIT):
        print(f'Hanami (pid {pid}) did not quit; nothing was changed.', file=sys.stderr)
        return 2
    # Its noise suppression's engine ends with it, a moment later: its folder can't be moved till then.
    voice.wait_gone(home / 'voice' / 'HanamiVoice.exe', 5)
    try:
        installer.swap_in(staged, home)
        said = ['--updated', __version__]
    except releases.ReleaseError:
        traceback.print_exc()
        said = ['--update-failed', __version__]
    reopen = ['--reopen', _after(argv, '--reopen')] if _after(argv, '--reopen') else []
    if '--no-restart' not in argv:
        subprocess.Popen([str(home / catalog.HANAMI.exe_name), *said, *reopen], cwd=str(home),
                         env=installer.clean_environment(),
                         creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP)
    return 0 if said[0] == '--updated' else 1


def _after(argv: list[str], flag: str) -> str:
    return argv[argv.index(flag) + 1] if flag in argv and len(argv) > argv.index(flag) + 1 else ''


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv if argv is None else argv)
    suitelog.start(APP_NAME)
    early.mark('Hanami loaded')
    early.print_marks()
    if '--self-test' in argv:
        return self_test(argv)
    if '--finish-update' in argv:
        return finish_update(argv)
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
    except (AttributeError, OSError):
        pass
    app = QApplication(argv[:1])
    theme.install(app)
    theme.forget_retired_choices()      # the Animations switch and the Games page are gone (2026-12-18)
    app.setApplicationName(APP_NAME)
    app.setApplicationVersion(__version__)
    app.setQuitOnLastWindowClosed(False)
    app.setWindowIcon(icons.app_icon())
    early.mark('Qt up')

    if '--send' in argv:
        message = argv[argv.index('--send') + 1] if len(argv) > argv.index('--send') + 1 else 'show'
        answer = send(message, reply=True)
        if answer is None:
            print('Hanami is not running', file=sys.stderr)
            return 1
        if answer:
            print(answer)
        return 0
    if send('startup' if '--startup' in argv else 'show') is not None:
        return 0

    controller = Controller(startup='--startup' in argv, updated=_after(argv, '--updated'),
                            failed=_after(argv, '--update-failed'), reopen=_after(argv, '--reopen'))
    early.mark('Controller made')
    QTimer.singleShot(0, lambda: early.mark('ready'))
    if not controller.host.listening:
        tell(None, 'The suite tray icon is not available', 'Each app shows its own tray icon.')
    code = app.exec()
    controller.settings.sync()
    return theme.leave(code)        # a self-update waits for this process to end: it ends here
