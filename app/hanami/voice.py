"""Noise suppression: the microphone, cleaned of noise, as a microphone other apps can choose.

It is a module Hanami downloads when asked (Settings > Noise suppression): HanamiVoice, a release
of its own (catalog.VOICE, github.com/blossqt/hanami-voice), installed, updated and removed as the
suite's apps are, into %LOCALAPPDATA%\\Programs\\HanamiVoice (module_folder). Its HanamiVoice.exe, in
C++, reads the chosen microphone, takes the noise out with FastEnhancer and plays the result into
VB-CABLE. VB-CABLE is a virtual audio cable by VB-Audio Software: what is played into its input comes
out of its output, which Discord and other apps select as their microphone. Once installed through
Hanami, the two are named Hanami Microphone Feed and Hanami Microphone.

Hanami and the engine share a 4096-byte block of memory (MEMORY) and nothing else: Hanami writes
the level, the microphone and when to stop; the engine writes how it is (Block, Status). The engine
ends when told to stop, or when Hanami - its --parent - ends. Engine starts it, stops it and
watches it (watch), starting it again when it has ended or stopped answering.

VB-CABLE's own setup, carried in the module as VB-Audio distributes it (vbcable\\), installs or removes
the driver: HanamiVoice.exe --install-cable / --remove-cable, run with administrator permission
(run_helper), checks every file against the hashes it pins, runs the setup and (installing) names the
endpoints. Naming needs no administrator permission (rename_cable): Hanami does it at its next start
when the endpoints only appear once Windows has restarted.
"""

from __future__ import annotations

import ctypes
import mmap
import os
import struct
import subprocess
import sys
import time
from ctypes import wintypes
from dataclasses import dataclass
from pathlib import Path

DEFAULT_MEMORY = r'Local\HanamiVoice'
MAGIC, LAYOUT, SIZE = 0x494F5648, 1, 4096
LEVELS = ('Maximum', 'Balanced', 'Light')        # 0, 1, 2: how much noise is taken out
STARTING, RUNNING, NO_MICROPHONE, NO_CABLE, MODEL_FAILED, STOPPED = range(6)

STALL = 5.0             # s without a heartbeat: the engine has hung, and is started again
FIRST_WAIT = 2.0        # s before an engine that ended is started again - doubled each time it ends again
MOST_WAIT = 60.0
HEALTHY = 60.0          # s running after which the waits start again from FIRST_WAIT
STOP_WAIT = 3.0         # s a stopped engine gets to end by itself before it is ended

# The memory's fields (HanamiVoice\engine\shm.h)
_LEVEL, _STOP, _SEQ, _HEARTBEAT, _STATE, _LOAD, _DELAY, _PID, _UNDERRUNS = 8, 12, 16, 20, 24, 28, 32, 36, 40
_MIC_ID, _MIC_NAME, _CABLE_NAME = (48, 512), (1072, 256), (1584, 256)

CABLE_SETUP = 'VBCABLE_Setup_x64.exe'
CABLE_INTERFACE = 'VB-Audio Virtual Cable'     # VB-CABLE's adapter, as its INF names it
MIC_NAME = 'Hanami Microphone'                 # VB-CABLE's output ("CABLE Output"), as Hanami names it
FEED_NAME = 'Hanami Microphone Feed'           # its input ("CABLE Input"), which the engine plays into
RESTART_INSTALL = 'Restart Windows to finish installing VB-CABLE.'
RESTART_REMOVE = 'Restart Windows to finish removing VB-CABLE.'
NOT_INSTALLED = 'Noise suppression is not installed.'
INSTALLED = 'Noise suppression is installed.'
ABOUT = ('Takes keyboard and mouse clicks, fans and other background noise out of your microphone, '
         'with about 30 ms of delay. It sends your voice to other apps through VB-CABLE.')

# HanamiVoice.exe's exit codes for VB-CABLE (engine\cable.h), and two of Hanami's own
DONE, NOT_ADMINISTRATOR, FILES_CHANGED, SETUP_NOT_STARTED, SETUP_FAILED = 0, 21, 22, 23, 24
NOT_NAMED, ACCESS_DENIED, NAME_FAILED, SETUP_BLOCKED = 25, 26, 27, 28
CANCELLED, NOT_STARTED = -1, -2                 # the permission was refused; the helper did not start
_HELPER = {'install': '--install-cable', 'remove': '--remove-cable', 'rename': '--rename-cable'}

_CREATE_NO_WINDOW = 0x08000000
_BELOW_NORMAL = 0x00004000
_ERROR_CANCELLED = 1223
_PF_AVX2_INSTRUCTIONS_AVAILABLE = 40

_kernel = ctypes.WinDLL('kernel32', use_last_error=True)
_shell = ctypes.WinDLL('shell32', use_last_error=True)
_kernel.GetTickCount64.restype = ctypes.c_ulonglong
_kernel.IsProcessorFeaturePresent.argtypes = [wintypes.DWORD]
_kernel.IsProcessorFeaturePresent.restype = wintypes.BOOL
_kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
_kernel.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
_kernel.CloseHandle.argtypes = [wintypes.HANDLE]
_shell.ShellExecuteExW.argtypes = [ctypes.c_void_p]


def memory_name() -> str:
    """The shared memory's name: HANAMI_VOICE_MEMORY's (tests), else Local\\HanamiVoice."""
    return os.environ.get('HANAMI_VOICE_MEMORY') or DEFAULT_MEMORY


# --------------------------------------------------------------------------- the files

def module_folder() -> Path:
    """Where the noise suppression module is: where Hanami installs it, else this PC's own build of
    it (catalog.VOICE.dev_build, HanamiVoice\\dist\\HanamiVoice), else where Hanami would install it."""
    from . import catalog
    for exe in (catalog.installed_exe(catalog.VOICE), catalog.VOICE.dev_build):
        if exe.is_file():
            return exe.parent
    return catalog.install_dir(catalog.VOICE)


def engine_exe() -> Path:
    return module_folder() / 'HanamiVoice.exe'


def installed() -> bool:
    """Whether the noise suppression module is on this PC."""
    return engine_exe().is_file()


def cable_folder() -> Path:
    return module_folder() / 'vbcable'


def cable_bundled(folder: Path | None = None) -> bool:
    return ((folder or cable_folder()) / CABLE_SETUP).is_file()


def processor_supported() -> bool:
    """The noise model needs AVX2 (and FMA, which every processor with AVX2 that Windows 11 runs on has)."""
    return bool(_kernel.IsProcessorFeaturePresent(_PF_AVX2_INSTRUCTIONS_AVAILABLE))


def boot_time() -> float:
    """When Windows last started, in seconds since 1970 (to within a second or so)."""
    return time.time() - _kernel.GetTickCount64() / 1000


def pending(stored, slack: float = 120.0) -> str:
    """'install' or 'remove': a VB-CABLE setup that finished since Windows last started, and so
    waits for a restart of Windows - stored as [action, boot_time()] when it finished."""
    try:
        action, boot = stored
        return action if action in ('install', 'remove') and abs(boot_time() - float(boot)) < slack else ''
    except (TypeError, ValueError):
        return ''


# --------------------------------------------------------------------------- the devices

@dataclass(frozen=True)
class Cable:
    installed: bool         # its input is there and turned on
    bundled: bool           # the module carries its setup
    pending: str = ''       # 'install' or 'remove': its setup finished, and waits for a restart of Windows
    renamed: bool = False   # its endpoints are named Hanami Microphone and Hanami Microphone Feed
    rename: bool = False    # they could not be named without administrator permission: Hanami offers it


@dataclass(frozen=True)
class Endpoint:
    capture: bool
    id: str
    name: str               # as Windows shows it: "<desc> (<interface>)"
    desc: str               # what a rename changes
    interface: str          # the adapter's name, which a rename leaves as it is


_PKEY_DEVICE_DESC = ('A45C254E-DF1C-4EFD-8020-67D146A850E0', 2)
_PKEY_INTERFACE_NAME = ('026E516E-B814-414B-83CD-856D6FEF4822', 2)


def endpoints() -> list[Endpoint]:
    """The audio endpoints turned on, both ways, with their descriptions and adapters - read only."""
    from . import audio
    keys = {name: audio.PROPERTYKEY(audio.GUID.of(fmtid), pid) for name, (fmtid, pid) in
            (('desc', _PKEY_DEVICE_DESC), ('interface', _PKEY_INTERFACE_NAME))}
    keys['name'] = audio.PKEY_Device_FriendlyName

    def text(store, key) -> str:
        value = audio.PROPVARIANT()
        audio._call(store, 5, ctypes.byref(key), ctypes.byref(value),
                    argtypes=(ctypes.c_void_p, ctypes.c_void_p))                     # IPropertyStore::GetValue
        try:
            return ctypes.wstring_at(value.pointer) if value.vt == audio.VT_LPWSTR and value.pointer else ''
        finally:
            audio.ole32.PropVariantClear(ctypes.byref(value))

    found = []
    enumerator = audio._create(audio.CLSID_MMDeviceEnumerator, audio.IID_IMMDeviceEnumerator)
    if not enumerator:
        raise OSError('Windows did not list the audio devices.')
    try:
        for flow in (audio.E_RENDER, audio.E_CAPTURE):
            collection = ctypes.c_void_p()
            audio._call(enumerator, 3, flow, audio.DEVICE_STATE_ACTIVE, ctypes.byref(collection),
                        argtypes=(ctypes.c_int, wintypes.DWORD, ctypes.c_void_p))   # EnumAudioEndpoints
            if not collection:
                continue
            try:
                count = wintypes.UINT()
                audio._call(collection, 3, ctypes.byref(count), argtypes=(ctypes.c_void_p,))
                for index in range(count.value):
                    device = ctypes.c_void_p()
                    audio._call(collection, 4, index, ctypes.byref(device), argtypes=(wintypes.UINT, ctypes.c_void_p))
                    if not device:
                        continue
                    try:
                        store = ctypes.c_void_p()
                        audio._call(device, 4, 0, ctypes.byref(store),
                                    argtypes=(wintypes.DWORD, ctypes.c_void_p))       # OpenPropertyStore(STGM_READ)
                        try:
                            values = {name: text(store, key) for name, key in keys.items()} if store else {}
                        finally:
                            audio._release(store)
                        found.append(Endpoint(flow == audio.E_CAPTURE, audio._device_id(device), values.get('name', ''),
                                              values.get('desc', ''), values.get('interface', '')))
                    finally:
                        audio._release(device)
            finally:
                audio._release(collection)
    finally:
        audio._release(enumerator)
    return found


def cable_endpoints(found: list[Endpoint]) -> list[Endpoint]:
    """VB-CABLE's, told by its adapter, never by their own names (a rename changes those)."""
    return [e for e in found if CABLE_INTERFACE.lower() in e.interface.lower()]


def cable_state(found: list[Endpoint] | None = None) -> tuple[bool, bool]:
    """(VB-CABLE's input is there and turned on, its endpoints are named as Hanami names them)."""
    try:
        cable = cable_endpoints(endpoints() if found is None else found)
    except OSError:
        return False, False
    inputs = [e for e in cable if not e.capture]
    renamed = any(e.capture and e.desc == MIC_NAME for e in cable) and any(e.desc == FEED_NAME for e in inputs)
    return bool(inputs), renamed


def cable_installed() -> bool:
    return cable_state()[0]


def microphones() -> list:
    """The microphones to choose from (audio.Output): VB-CABLE's own (as "Hanami Microphone" too)
    and VB-Audio's other virtual devices are left out - the engine would hear itself."""
    from . import audio
    try:
        found = audio.inputs()
    except OSError:
        return []
    return [mic for mic in found if 'vb-audio' not in mic.name.lower()]


# --------------------------------------------------------------------------- the shared memory

@dataclass(frozen=True)
class Status:
    ready: bool             # the engine has laid out the memory (its magic and layout are there)
    level: int
    stop: bool
    seq: int
    heartbeat: int
    state: int
    load: float             # the share of real time the noise model takes
    delay_ms: float         # the delay the engine adds
    pid: int
    underruns: int
    mic_id: str
    mic_name: str
    cable_name: str


class Block:
    """The 4096 bytes Hanami and the engine share (HanamiVoice\\engine\\shm.h), little-endian."""

    def __init__(self, name: str | None = None):
        self.name = name or memory_name()
        self._map = mmap.mmap(-1, SIZE, tagname=self.name)

    def close(self) -> None:
        self._map.close()

    def _get(self, offset: int, fmt: str = '<I'):
        return struct.unpack_from(fmt, self._map, offset)[0]

    def _put(self, offset: int, value, fmt: str = '<i') -> None:
        struct.pack_into(fmt, self._map, offset, value)

    def _text(self, field: tuple[int, int]) -> str:
        offset, count = field
        return bytes(self._map[offset:offset + count * 2]).decode('utf-16-le', 'replace').split('\x00', 1)[0]

    def read(self) -> Status:
        return Status(ready=self._get(0) == MAGIC and self._get(4) == LAYOUT, level=self._get(_LEVEL, '<i'),
                      stop=self._get(_STOP, '<i') == 1, seq=self._get(_SEQ), heartbeat=self._get(_HEARTBEAT),
                      state=self._get(_STATE, '<i'), load=self._get(_LOAD, '<f'), delay_ms=self._get(_DELAY, '<f'),
                      pid=self._get(_PID, '<i'), underruns=self._get(_UNDERRUNS), mic_id=self._text(_MIC_ID),
                      mic_name=self._text(_MIC_NAME), cable_name=self._text(_CABLE_NAME))

    def set_level(self, level: int) -> None:
        self._put(_LEVEL, level if level in (0, 1, 2) else 0)

    def set_stop(self, stop: bool) -> None:
        self._put(_STOP, 1 if stop else 0)

    def set_mic(self, mic_id: str) -> None:
        """The microphone to use ('' for Windows' default): written between two steps of config_seq,
        so the engine, which reads it against config_seq, never takes a half-written one."""
        offset, count = _MIC_ID
        raw = (mic_id or '')[:count - 1].encode('utf-16-le')
        self._put(_SEQ, (self._get(_SEQ) + 1) & 0xFFFFFFFF, '<I')
        self._map[offset:offset + count * 2] = raw + b'\x00' * (count * 2 - len(raw))
        self._put(_SEQ, (self._get(_SEQ) + 1) & 0xFFFFFFFF, '<I')

    def prepare(self, level: int, mic_id: str) -> None:
        """Before an engine starts: what it is to do, and how it is cleared of the last one's."""
        self.set_stop(False)
        self._put(_STATE, STARTING)
        self.set_level(level)
        self.set_mic(mic_id)


# --------------------------------------------------------------------------- the engine

class Engine:
    """HanamiVoice.exe, started, stopped and watched. command stands in for the engine in tests
    (a program speaking the same memory); its arguments follow it as they would the engine's."""

    def __init__(self, command: list[str] | None = None, memory: str | None = None):
        self.command = command
        self.memory = memory
        self.wanted = False                 # started, and to be kept running
        self.failed = False                 # the noise model did not load: not started again
        self._block: Block | None = None
        self._process: subprocess.Popen | None = None
        self._started_at = 0.0
        self._beat: int | None = None
        self._beat_at = 0.0
        self._wait = 0.0                    # the last wait before a restart
        self._restart_at: float | None = None
        self.restarts = 0

    def available(self) -> bool:
        return self.command is not None or engine_exe().is_file()

    def block(self) -> Block:
        if self._block is None:
            self._block = Block(self.memory)
        return self._block

    def status(self) -> Status | None:
        return self._block.read() if self._block is not None else None

    def alive(self) -> bool:
        return self._process is not None and self._process.poll() is None

    def pid(self) -> int:
        return self._process.pid if self._process is not None else 0

    def restart_in(self) -> float | None:
        """Seconds until an engine that ended is started again - None if none is waiting to be."""
        return None if self._restart_at is None else max(0.0, self._restart_at - time.monotonic())

    def start(self, level: int, mic_id: str) -> bool:
        """Start the engine, if it is not running already: whether it runs."""
        self.wanted, self.failed = True, False
        self._restart_at, self._wait = None, 0.0
        if self.alive():
            self.set_level(level)
            self.set_mic(mic_id)
            return True
        self.block().prepare(level, mic_id)
        return self._spawn()

    def _spawn(self) -> bool:
        from .installer import clean_environment
        exe = engine_exe()
        args = ['--run', '--memory', self.block().name, '--parent', str(os.getpid())]
        command = [*self.command, *args] if self.command is not None else [str(exe), *args]
        block = self.block()
        block.set_stop(False)
        block._put(_STATE, STARTING)
        try:
            self._process = subprocess.Popen(command, cwd=str(exe.parent) if self.command is None else None,
                                             env=clean_environment(), creationflags=_CREATE_NO_WINDOW,
                                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                             stderr=subprocess.DEVNULL)
        except OSError:
            self._process = None
            self._schedule(time.monotonic())
            return False
        now = time.monotonic()
        self._started_at, self._beat, self._beat_at = now, None, now
        return True

    def set_level(self, level: int) -> None:
        if self._block is not None or self.wanted:
            self.block().set_level(level)

    def set_mic(self, mic_id: str) -> None:
        if self._block is not None or self.wanted:
            if self.block().read().mic_id != (mic_id or ''):
                self.block().set_mic(mic_id)

    def stop(self, wait: float = STOP_WAIT) -> None:
        """Tell the engine to stop and wait for it to end - ending it only if it has not after wait."""
        self.wanted = False
        self._restart_at = None
        if self._block is not None:
            self._block.set_stop(True)
        process, self._process = self._process, None
        if process is None:
            return
        end = time.monotonic() + wait
        while process.poll() is None and time.monotonic() < end:
            time.sleep(0.02)
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(1)
            except subprocess.TimeoutExpired:
                pass

    def watch(self, now: float | None = None) -> str:
        """Every 2 s while it is wanted: start it again if it has ended ('ended') or its heartbeat
        has not moved for STALL ('hung'), after a wait that doubles each time (FIRST_WAIT up to
        MOST_WAIT); 'restarted' once it is. 'failed' when its noise model did not load."""
        now = time.monotonic() if now is None else now
        if not self.wanted or self.failed:
            return ''
        if self._restart_at is not None:
            if now < self._restart_at:
                return 'waiting'
            self._restart_at = None
            self.restarts += 1
            return 'restarted' if self._spawn() else 'ended'
        status = self.status()
        if self.alive():
            beat = status.heartbeat if status is not None else None
            if beat != self._beat:
                self._beat, self._beat_at = beat, now
                if now - self._started_at >= HEALTHY:
                    self._wait = 0.0
                return ''
            if now - self._beat_at < STALL:
                return ''
            self._process.terminate()
            try:
                self._process.wait(1)
            except subprocess.TimeoutExpired:
                pass
            self._schedule(now)
            return 'hung'
        code = self._process.poll() if self._process is not None else None
        if code == 4 or (status is not None and status.state == MODEL_FAILED):
            self.failed = True
            return 'failed'
        self._schedule(now)
        return 'ended'

    def _schedule(self, now: float) -> None:
        self._wait = FIRST_WAIT if not self._wait else min(MOST_WAIT, self._wait * 2)
        self._restart_at = now + self._wait


def wait_gone(exe: Path, seconds: float) -> bool:
    """Wait for every copy of a program to end (an engine of the Hanami being updated, which
    ends with it): True once none runs."""
    from . import win32
    target = os.path.normcase(str(exe))
    end = time.monotonic() + seconds
    while True:
        if target not in win32.running_programs():
            return True
        if time.monotonic() >= end:
            return False
        time.sleep(0.1)


def installed_line(version: str = '') -> str:
    """The installed module's line in Settings: with its version, when told."""
    return f'Noise suppression {version} is installed.' if version else INSTALLED


def update_line(version: str = '', newer: str = '', checking: bool = False, latest: bool = False) -> str:
    """The dim line under it: what a look at its releases found (newer: a newer one's version;
    latest: none newer), or that one is under way."""
    if checking:
        return 'Checking for updates…'
    if newer:
        return f'Version {newer} is available.'
    if latest and version:
        return 'Up to date.'
    return ''


def status_line(on: bool, installed: bool, cable: bool, engine: Engine) -> str:
    """The noise suppression's status, as Settings shows it."""
    if not installed:
        return NOT_INSTALLED
    if not cable:
        return 'VB-CABLE is not installed.'
    if not on:
        return 'Off.'
    if engine.failed:
        if not processor_supported():
            return 'Noise suppression requires a processor with AVX2.'
        return MODEL_FAILED_TEXT
    waiting = engine.restart_in()
    if waiting is not None:
        return f'Noise suppression stopped. It restarts in {max(1, round(waiting))} s.'
    status = engine.status()
    if status is None or not engine.alive() or not status.ready:
        return 'Starting.'
    if status.state == RUNNING:
        delay = f'Delay {round(status.delay_ms)} ms.'
        return f'Active. {status.mic_name}. {delay}' if status.mic_name else f'Active. {delay}'
    if status.state == NO_MICROPHONE:
        return 'No microphone detected.'
    if status.state == NO_CABLE:
        return 'VB-CABLE is not installed.'
    if status.state == MODEL_FAILED:
        return MODEL_FAILED_TEXT
    return 'Starting.'


MODEL_FAILED_TEXT = 'The noise model did not load. Remove noise suppression and install it again.'


# --------------------------------------------------------------------------- VB-CABLE's setup

class _ShellExecuteInfo(ctypes.Structure):
    _fields_ = [('cbSize', wintypes.DWORD), ('fMask', ctypes.c_ulong), ('hwnd', wintypes.HWND),
                ('lpVerb', wintypes.LPCWSTR), ('lpFile', wintypes.LPCWSTR), ('lpParameters', wintypes.LPCWSTR),
                ('lpDirectory', wintypes.LPCWSTR), ('nShow', ctypes.c_int), ('hInstApp', wintypes.HINSTANCE),
                ('lpIDList', ctypes.c_void_p), ('lpClass', wintypes.LPCWSTR), ('hkeyClass', wintypes.HKEY),
                ('dwHotKey', wintypes.DWORD), ('hIconOrMonitor', wintypes.HANDLE), ('hProcess', wintypes.HANDLE)]


def run_helper(action: str, exe: Path | None = None) -> int:
    """HanamiVoice.exe --install-cable, --remove-cable or --rename-cable ('install', 'remove',
    'rename'), run with administrator permission - Windows asks first. Waits for it. The answer: its
    exit code (DONE, NOT_NAMED, ...), CANCELLED if the permission was refused, NOT_STARTED if it did
    not start."""
    if action not in _HELPER:
        raise ValueError(action)
    exe = exe or engine_exe()
    if not exe.is_file():
        return NOT_STARTED
    info = _ShellExecuteInfo()
    info.cbSize = ctypes.sizeof(info)
    info.fMask = 0x00000040 | 0x00000100            # SEE_MASK_NOCLOSEPROCESS, SEE_MASK_NOASYNC
    info.lpVerb, info.lpFile, info.lpParameters = 'runas', str(exe), _HELPER[action]
    info.lpDirectory, info.nShow = str(exe.parent), 0
    if not _shell.ShellExecuteExW(ctypes.byref(info)):
        return CANCELLED if ctypes.get_last_error() == _ERROR_CANCELLED else NOT_STARTED
    if not info.hProcess:
        return NOT_STARTED
    try:
        _kernel.WaitForSingleObject(info.hProcess, 0xFFFFFFFF)
        code = wintypes.DWORD()
        _kernel.GetExitCodeProcess(info.hProcess, ctypes.byref(code))
    finally:
        _kernel.CloseHandle(info.hProcess)
    return int(code.value)


def rename_cable(exe: Path | None = None) -> int:
    """Name VB-CABLE's endpoints without administrator permission, as Windows' Sound settings do
    (HanamiVoice.exe --rename-cable, through IPolicyConfig): DONE, NOT_NAMED (not there yet),
    ACCESS_DENIED or NAME_FAILED - NOT_STARTED if it did not run."""
    exe = exe or engine_exe()
    if not exe.is_file():
        return NOT_STARTED
    from .installer import clean_environment
    try:
        done = subprocess.run([str(exe), '--rename-cable'], cwd=str(exe.parent), env=clean_environment(),
                              creationflags=_CREATE_NO_WINDOW | _BELOW_NORMAL, stdin=subprocess.DEVNULL,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return NOT_STARTED
    return done.returncode


def helper_message(action: str, code: int) -> str:
    """What the helper's answer means, as Settings and the tray say it: '' when there is nothing to
    say (the permission was refused, or a rename went through)."""
    if code == CANCELLED:
        return ''
    if action == 'rename':
        if code == DONE:
            return ''
        if code == NOT_NAMED:
            return 'The VB-CABLE devices were not found. Restart Windows and try again.'
        if code == NOT_STARTED:
            return 'The VB-CABLE devices were not renamed. Noise suppression did not start.'
        return f'The VB-CABLE devices were not renamed (code {code}).'
    if code in (DONE, NOT_NAMED):
        return RESTART_INSTALL if action == 'install' else RESTART_REMOVE
    return {NOT_STARTED: 'The VB-CABLE setup did not start.',
            SETUP_NOT_STARTED: 'The VB-CABLE setup did not start.',
            NOT_ADMINISTRATOR: 'The VB-CABLE setup requires administrator permission.',
            FILES_CHANGED: 'The VB-CABLE setup files are damaged. Remove noise suppression and install it again.',
            SETUP_FAILED: 'The VB-CABLE setup failed.',
            SETUP_BLOCKED: 'The VB-CABLE setup is blocked on this PC (HANAMI_VOICE_NO_SETUP).'}.get(
        code, f'The VB-CABLE setup failed (code {code}).')
