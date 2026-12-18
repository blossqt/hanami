"""Noise suppression: the microphone, cleaned of noise, as a microphone other apps can choose.

HanamiVoice.exe (voice\\engine, in C++, beside Hanami.exe in voice\\) reads the chosen microphone,
takes the noise out with FastEnhancer (faster-enhancer.c) and plays the result into VB-CABLE's
input. VB-CABLE is a virtual audio cable by VB-Audio Software: what is played into "CABLE Input"
comes out of "CABLE Output", which Discord and other apps select as their microphone.

Hanami and the engine share a 4096-byte block of memory (MEMORY) and nothing else: Hanami writes
the level, the microphone and when to stop; the engine writes how it is (Block, Status). The engine
ends when told to stop, or when Hanami - its --parent - ends. Engine starts it, stops it and
watches it (watch), starting it again when it has ended or stopped answering.

VB-CABLE's own setup, carried as VB-Audio distributes it (voice\\vbcable\\), installs or removes
the driver, run with administrator permission (run_setup) once its files match the hashes below.
"""

from __future__ import annotations

import ctypes
import hashlib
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

# The memory's fields (voice\engine\shm.h)
_LEVEL, _STOP, _SEQ, _HEARTBEAT, _STATE, _LOAD, _DELAY, _PID, _UNDERRUNS = 8, 12, 16, 20, 24, 28, 32, 36, 40
_MIC_ID, _MIC_NAME, _CABLE_NAME = (48, 512), (1072, 256), (1584, 256)

CABLE_SETUP = 'VBCABLE_Setup_x64.exe'
# VBCABLE_Driver_Pack46.zip (www.vb-cable.com), every file as VB-Audio ships it. Hanami runs only
# the setup, and only once every one of these matches: the setup installs the driver files beside it.
CABLE_FILES = {
    'pin_in.ico': '934865449455103c1c5997d8220acd160c3891f8a870f8e745b743d12681ac42',
    'pin_out.ico': 'e8728a811e1f1af7d2ba31f77e47d449d5bba091e3e89a0df325ac7a3e67652c',
    'readme.txt': 'f865f3e78e37006d48e56c93f51eff4ca79acda9969854400d79bfa3db38a8d5',
    'vbaudio_cable64_2003.cat': '70f88e34c857c999367eb5b0303e23f5676b15a79ed4054f374749232baa0e3a',
    'vbaudio_cable64_2003.sys': '5a726f3f1616f587c9f118bf337fd359df3f7cb9fc967a14229d59a31f2a9720',
    'vbaudio_cable64_vista.cat': 'cc17731e91f2f071e4a108bba34a2b8dcb69ea5975f4b9c39fcbc670e5cf15fb',
    'vbaudio_cable64_vista.sys': '703572fa9e8aa1616e6b2abd36b91a4718de77eadc02ae05ed2c8f304d058afc',
    'vbaudio_cable64_win10.cat': '5d24c17858b49ad83bb856c66c24c5c2aecdb89cbaae2f8179c15d351124fa9f',
    'vbaudio_cable64_win10.sys': '7ebcbbe7004d185f7b29613cd27fdc2dd71c1712224b767a74d2f66bdc33a7ef',
    'vbaudio_cable64_win7.cat': '800b541f06bba3925ba058e7cc7ca837cfd4d845e073309eb2a9d36a2626403a',
    'vbaudio_cable64_win7.sys': 'c7f3be383c81ab9aa642479f95872e40e19a4cfd72d4c8d7de80abc11b713e21',
    'vbaudio_cable64arm_win10.sys': '85c217af826c2e1d478b52afc7c2248889c8478030d44e8134bd4c23b8915216',
    'vbaudio_cable_2003.cat': '23a10e3bcd6ffe0de6d3d67830be4c447724b3299e13e954dd6bd2257cf55da1',
    'vbaudio_cable_2003.sys': '9650e20c38429d4680a7e603ecbe6601914ec4c94f8473112f21515bf53b84cf',
    'vbaudio_cable_vista.cat': '810b30193a400b1559302c23f81ef8aaadf038b3caf3aff9bf200b59688a2def',
    'vbaudio_cable_vista.sys': '8b02c26313b75ceb8fb9bd16b6b167cf70d7f3bc977dfc1986c0859f8c72b49f',
    'vbaudio_cable_win7.cat': '1c38afacf115818c925bc26faf216e3563e85bbc4d6d793e5f76f2aa670d08e7',
    'vbaudio_cable_win7.sys': 'd047e3ee66e3ee023e598232ea22aa28dbb39adeabe818adfb2a72ab738df0b9',
    'vbaudio_cable_xp.cat': '51434ebbda13caf3c7617ef3035126baacca3e523feaf6828b398d52503d70d2',
    'vbaudio_cable_xp.sys': '9f9bc80a96cc94c761887749e51d9b4fb7ee6741ce624b8b2f9f85cd2e3fb02e',
    'VBCABLE_ControlPanel.exe': '057d0965a633924acbb6bf6f74f3920e7abc65920f56976bb1d8d1e9fb8c43a1',
    'VBCABLE_Setup.exe': '01ffc86b623ff3c75a883aa900c0215a89482988e1c8e55988fc0a9fb513dbed',
    'VBCABLE_Setup_x64.exe': '734c35dfa6d98f48782a451633ceb471166ec70d60482fd89a1123d0ee3c4f41',
    'vbMmeCable64_2003.inf': '73aa40eef245da221c6fc6ea3299983421c9a9051df8da7414652304f01bb835',
    'vbMmeCable64_vista.inf': '340feb0ce66ffb7922595a763bf23d2fec07bed9e50b6cb6327e559174c515d4',
    'vbMmeCable64_win10.inf': 'cecf9181b6c85842d707330efc594824a749a1d9e01db46eba0e60e72f0a66ee',
    'vbMmeCable64_win7.inf': 'da35387ccfe813f5c553bb7e0caf4e67adbb4429e742c2bd3c2014f80e6ec516',
    'vbMmeCable_2003.inf': '64b67f80535d92a1a8625b4c9b9f7302ed959cb375947ca993b8cbaf205d3569',
    'vbMmeCable_vista.inf': '50761a7e817b3a5e96a4eb8e3d31fbc249b0601343dcb732dd3cbe0b0a70f232',
    'vbMmeCable_win7.inf': '5664f33116c1021f4280cfde1c571554fbb70b5480bd58a4fd53b281cd4f515c',
    'vbMmeCable_xp.inf': '58d9737fa732c11c8cc52839a3f61ecf2cb2a98a7dfffe423e3e591de7f56d46',
}

CABLE_INPUT = 'CABLE Input (VB-Audio Virtual Cable)'      # the output the engine plays into
CABLE_OUTPUT = 'CABLE Output (VB-Audio Virtual Cable)'    # the microphone other apps choose
RESTART_INSTALL = 'Restart Windows to finish installing VB-CABLE.'
RESTART_REMOVE = 'Restart Windows to finish removing VB-CABLE.'
NOT_BUNDLED = 'Not in this build of Hanami.'

_CREATE_NO_WINDOW = 0x08000000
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

def bundled_folder() -> Path:
    """Where this Hanami carries the engine (and VB-CABLE's setup in vbcable\\): beside Hanami.exe -
    or, run from its source, in its last build, else where voice\\build.ps1 builds by default."""
    if getattr(sys, 'frozen', False):
        return Path(sys.executable).parent / 'voice'
    built = Path(__file__).resolve().parents[2] / 'dist' / 'Hanami' / 'voice'
    if (built / 'HanamiVoice.exe').is_file():
        return built
    return Path(os.environ.get('LOCALAPPDATA', str(Path.home()))) / 'HanamiBuild' / 'voice'


def engine_exe() -> Path:
    return bundled_folder() / 'HanamiVoice.exe'


def cable_folder() -> Path:
    return bundled_folder() / 'vbcable'


def cable_bundled(folder: Path | None = None) -> bool:
    return ((folder or cable_folder()) / CABLE_SETUP).is_file()


def verify_cable(folder: Path | None = None) -> bool:
    """Whether every file of VB-CABLE's pack is there, as VB-Audio ships it (CABLE_FILES)."""
    folder = folder or cable_folder()
    for name, digest in CABLE_FILES.items():
        try:
            if hashlib.sha256((folder / name).read_bytes()).hexdigest() != digest:
                return False
        except OSError:
            return False
    return True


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
    bundled: bool           # this Hanami carries its setup
    pending: str = ''       # 'install' or 'remove': its setup finished, and waits for a restart of Windows


def cable_installed() -> bool:
    """Whether VB-CABLE's input - an output to Windows - is there and turned on."""
    from . import audio
    try:
        names = [output.name.lower() for output in audio.outputs()]
    except OSError:
        return False
    return any('cable input' in name and 'vb-audio' in name for name in names)


def microphones() -> list:
    """The microphones to choose from (audio.Output): VB-CABLE's own and VB-Audio's other virtual
    devices are left out - the engine would hear itself."""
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
    """The 4096 bytes Hanami and the engine share (voice\\engine\\shm.h), little-endian."""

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


def status_line(on: bool, bundled: bool, cable: bool, engine: Engine) -> str:
    """The noise suppression's status, as Settings shows it."""
    if not bundled:
        return NOT_BUNDLED
    if not cable:
        return 'VB-CABLE is not installed.'
    if not on:
        return 'Off.'
    if engine.failed:
        if not processor_supported():
            return 'Noise suppression requires a processor with AVX2.'
        return 'The noise model did not load. Reinstall Hanami.'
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
        return 'The noise model did not load. Reinstall Hanami.'
    return 'Starting.'


# --------------------------------------------------------------------------- VB-CABLE's setup

class _ShellExecuteInfo(ctypes.Structure):
    _fields_ = [('cbSize', wintypes.DWORD), ('fMask', ctypes.c_ulong), ('hwnd', wintypes.HWND),
                ('lpVerb', wintypes.LPCWSTR), ('lpFile', wintypes.LPCWSTR), ('lpParameters', wintypes.LPCWSTR),
                ('lpDirectory', wintypes.LPCWSTR), ('nShow', ctypes.c_int), ('hInstApp', wintypes.HINSTANCE),
                ('lpIDList', ctypes.c_void_p), ('lpClass', wintypes.LPCWSTR), ('hkeyClass', wintypes.HKEY),
                ('dwHotKey', wintypes.DWORD), ('hIconOrMonitor', wintypes.HANDLE), ('hProcess', wintypes.HANDLE)]


def run_setup(action: str, folder: Path | None = None) -> str:
    """Install ('install') or remove ('remove') VB-CABLE, through its own setup run with
    administrator permission - Windows asks first. Waits for it. The answer: RESTART_INSTALL or
    RESTART_REMOVE once it has done its part, '' if the permission was refused, else what went wrong."""
    folder = folder or cable_folder()
    setup = folder / CABLE_SETUP
    if action not in ('install', 'remove'):
        raise ValueError(action)
    if not setup.is_file():
        return 'This build of Hanami does not include VB-CABLE.'
    if not verify_cable(folder):
        return 'The VB-CABLE setup files are damaged. Reinstall Hanami.'
    info = _ShellExecuteInfo()
    info.cbSize = ctypes.sizeof(info)
    info.fMask = 0x00000040 | 0x00000100            # SEE_MASK_NOCLOSEPROCESS, SEE_MASK_NOASYNC
    info.lpVerb, info.lpFile = 'runas', str(setup)
    info.lpParameters = '-i -h' if action == 'install' else '-u -h'
    info.lpDirectory, info.nShow = str(folder), 0
    if not _shell.ShellExecuteExW(ctypes.byref(info)):
        return '' if ctypes.get_last_error() == _ERROR_CANCELLED else 'The VB-CABLE setup did not start.'
    if not info.hProcess:
        return 'The VB-CABLE setup did not start.'
    try:
        _kernel.WaitForSingleObject(info.hProcess, 0xFFFFFFFF)
        code = wintypes.DWORD()
        _kernel.GetExitCodeProcess(info.hProcess, ctypes.byref(code))
    finally:
        _kernel.CloseHandle(info.hProcess)
    if code.value != 0:
        return f'The VB-CABLE setup failed (code {code.value}).'
    return RESTART_INSTALL if action == 'install' else RESTART_REMOVE
