"""The few Win32 calls Hanami needs, made through ctypes."""

from __future__ import annotations

import ctypes
import os
import subprocess
import threading
from ctypes import wintypes
from pathlib import Path

kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
psapi = ctypes.WinDLL('psapi', use_last_error=True)
psapi.EnumProcesses.argtypes = [ctypes.POINTER(wintypes.DWORD), wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)]
psapi.EnumProcesses.restype = wintypes.BOOL
kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
kernel32.OpenProcess.restype = wintypes.HANDLE
kernel32.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR,
                                                 ctypes.POINTER(wintypes.DWORD)]
kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
kernel32.WaitForSingleObject.restype = wintypes.DWORD

PROCESS_QUERY_LIMITED_INFORMATION, SYNCHRONIZE, WAIT_TIMEOUT = 0x1000, 0x00100000, 0x102
CREATE_NO_WINDOW = 0x08000000

user32 = ctypes.WinDLL('user32', use_last_error=True)
user32.PrivateExtractIconsW.argtypes = [wintypes.LPCWSTR, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                        ctypes.POINTER(wintypes.HICON), ctypes.POINTER(wintypes.UINT),
                                        wintypes.UINT, wintypes.UINT]
user32.PrivateExtractIconsW.restype = wintypes.UINT
user32.DestroyIcon.argtypes = [wintypes.HICON]
user32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
user32.RegisterHotKey.restype = wintypes.BOOL
user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
WM_HOTKEY = 0x0312
shell32 = ctypes.WinDLL('shell32', use_last_error=True)
shell32.SHChangeNotify.argtypes = [wintypes.LONG, wintypes.UINT, ctypes.c_void_p, ctypes.c_void_p]
SHCNE_UPDATEITEM, SHCNF_PATHW, SHCNF_FLUSH = 0x00002000, 0x0005, 0x1000


class _PowerStatus(ctypes.Structure):
    _fields_ = [('mains', ctypes.c_ubyte), ('flag', ctypes.c_ubyte), ('percent', ctypes.c_ubyte),
                ('saver', ctypes.c_ubyte), ('left', wintypes.DWORD), ('full', wintypes.DWORD)]


kernel32.GetSystemPowerStatus.argtypes = [ctypes.POINTER(_PowerStatus)]
kernel32.GetSystemPowerStatus.restype = wintypes.BOOL


def on_battery() -> bool:
    """Whether this PC runs on its battery now (never, on one without)."""
    status = _PowerStatus()
    return bool(kernel32.GetSystemPowerStatus(ctypes.byref(status))) and status.mains == 0


user32.GetForegroundWindow.argtypes = []
user32.GetForegroundWindow.restype = wintypes.HWND


def in_front(hwnd: int) -> bool:
    """Whether that window is the one in front, as Windows has it: Qt can take a window that opened
    without the focus for the active one."""
    return (user32.GetForegroundWindow() or 0) == hwnd


# --------------------------------------------------------------------------- icons

def setup_registered(exe_name: str, folder: Path) -> bool:
    """Only update an external copy in place if Windows Setup owns this exact location."""
    import winreg
    key = (r'Software\Microsoft\Windows\CurrentVersion\Uninstall'
           + '\\blossqt.' + Path(exe_name).stem + '_is1')
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as entry:
            location, _ = winreg.QueryValueEx(entry, 'InstallLocation')
        return isinstance(location, str) and Path(location) == folder
    except OSError:
        return False


def exe_icon(path: Path, size: int):
    """The icon inside an exe, read from the file itself as a QImage - or None.

    Not through the shell, as QFileIconProvider goes: Windows caches icons by
    path, so an exe rebuilt or updated in place keeps showing its old icon
    there, sometimes until the next sign-in.
    """
    from PySide6.QtGui import QImage
    icon = wintypes.HICON()
    if user32.PrivateExtractIconsW(str(path), 0, size, size, ctypes.byref(icon), None, 1, 0) != 1 or not icon:
        return None
    try:
        image = QImage.fromHICON(icon.value)
    finally:
        user32.DestroyIcon(icon)
    return None if image.isNull() else image


def icon_changed(*paths: Path) -> None:
    """Tell Windows these files changed, so the Start menu, taskbar and Explorer drop their cached icons."""
    for path in paths:
        shell32.SHChangeNotify(SHCNE_UPDATEITEM, SHCNF_PATHW | SHCNF_FLUSH, ctypes.c_wchar_p(str(path)), None)


class _Programs:
    """Which programs run as this user, by their full paths - each process looked at once. Its
    handle is kept while it runs, and that keeps Windows from giving its number to another process
    meanwhile: a number seen before is the same program still. Reading every process's path anew
    took 8-25 ms, every 2 s."""

    def __init__(self):
        self._known: dict[int, tuple[int, str]] = {}       # pid: (handle, path)
        self._lock = threading.Lock()

    def running(self) -> set[str]:
        pids = (wintypes.DWORD * 4096)()
        size = wintypes.DWORD()
        if not psapi.EnumProcesses(pids, ctypes.sizeof(pids), ctypes.byref(size)):
            return set()
        now = pids[:size.value // ctypes.sizeof(wintypes.DWORD)]
        with self._lock:
            present = set(now)
            for pid, (handle, _) in list(self._known.items()):
                if pid not in present or kernel32.WaitForSingleObject(handle, 0) != WAIT_TIMEOUT:
                    kernel32.CloseHandle(handle)            # it has gone: its number may be given again
                    del self._known[pid]
            buffer = ctypes.create_unicode_buffer(32768)
            for pid in now:
                if pid in self._known:
                    continue
                handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION | SYNCHRONIZE, False, pid)
                if not handle:
                    continue
                length = wintypes.DWORD(len(buffer))
                if kernel32.QueryFullProcessImageNameW(handle, 0, buffer, ctypes.byref(length)):
                    self._known[pid] = (handle, os.path.normcase(buffer.value))
                else:
                    kernel32.CloseHandle(handle)
            return {path for _, path in self._known.values()}


_programs = _Programs()


def running_programs() -> set[str]:
    """The full paths, lower case, of every program running as this user."""
    return _programs.running()


# --------------------------------------------------------------------------- the window in front

class _MonitorInfo(ctypes.Structure):
    _fields_ = [('cbSize', wintypes.DWORD), ('rcMonitor', wintypes.RECT), ('rcWork', wintypes.RECT),
                ('dwFlags', wintypes.DWORD)]


user32.GetForegroundWindow.restype = wintypes.HWND
user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
user32.MonitorFromWindow.argtypes, user32.MonitorFromWindow.restype = [wintypes.HWND, wintypes.DWORD], wintypes.HMONITOR
user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(_MonitorInfo)]
user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetAsyncKeyState.argtypes, user32.GetAsyncKeyState.restype = [ctypes.c_int], ctypes.c_short
_DESKTOP_CLASSES = {'Progman', 'WorkerW', 'Shell_TrayWnd', 'Shell_SecondaryTrayWnd'}


user32.IsZoomed.argtypes = [wintypes.HWND]
user32.IsIconic.argtypes = [wintypes.HWND]
user32.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
user32.ClientToScreen.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.POINT)]
user32.WindowFromPoint.argtypes, user32.WindowFromPoint.restype = [wintypes.POINT], wintypes.HWND
user32.GetAncestor.argtypes, user32.GetAncestor.restype = [wintypes.HWND, wintypes.UINT], wintypes.HWND
user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
user32.GetWindowLongPtrW.argtypes, user32.GetWindowLongPtrW.restype = [wintypes.HWND, ctypes.c_int], ctypes.c_ssize_t
_WS_CAPTION = 0x00C00000
_WS_THICKFRAME = 0x00040000
_WS_POPUP = 0x80000000
_SLACK = 2      # physical pixels, including rounding on mixed-DPI displays


def _class_name(hwnd):
    name = ctypes.create_unicode_buffer(64)
    user32.GetClassNameW(hwnd, name, len(name))
    return name.value


def _covers(rect, screen):
    return (rect.left <= screen.left + _SLACK and rect.top <= screen.top + _SLACK
            and rect.right >= screen.right - _SLACK and rect.bottom >= screen.bottom - _SLACK)


def _client_covers(hwnd, screen):
    client, corner = wintypes.RECT(), wintypes.POINT()
    if not user32.GetClientRect(hwnd, ctypes.byref(client)) or not user32.ClientToScreen(hwnd, ctypes.byref(corner)):
        return False
    return _covers(wintypes.RECT(corner.x, corner.y, corner.x + client.right, corner.y + client.bottom), screen)


def _fullscreen(hwnd, screen, work):
    """Count the content covering the display, allowing a retained maximise flag.

    A normal maximised browser can fill the work area when Dockline hides the
    taskbar. Its invisible resize borders can extend beyond that area, too.
    """
    rect = wintypes.RECT()
    if not user32.GetWindowRect(hwnd, ctypes.byref(rect)) or not _covers(rect, screen):
        return False
    style = user32.GetWindowLongPtrW(hwnd, -16)  # GWL_STYLE
    caption = style & _WS_CAPTION == _WS_CAPTION
    framed = caption or (style & _WS_THICKFRAME and not style & _WS_POPUP)
    if framed and _covers(work, screen) and (caption or user32.IsZoomed(hwnd)):
        return False
    if framed:
        return _client_covers(hwnd, screen)
    return True


def _monitor(hwnd):
    info = _MonitorInfo()
    info.cbSize = ctypes.sizeof(info)
    if user32.GetMonitorInfoW(user32.MonitorFromWindow(hwnd, 2), ctypes.byref(info)):
        return info
    return None


def fullscreen_in_front() -> bool:
    """Games, presentations and fullscreen video on the active display."""
    hwnd = user32.GetForegroundWindow()
    if not hwnd or user32.IsIconic(hwnd) or _class_name(hwnd) in _DESKTOP_CLASSES:
        return False
    info = _monitor(hwnd)
    return bool(info and _fullscreen(hwnd, info.rcMonitor, info.rcWork))


def _moonlight_stream(hwnd):
    # Only the stream uses SDL. The Qt computer picker and settings stay usable.
    if _class_name(hwnd) != 'SDL_app':
        return False
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
    if not handle:
        return False
    try:
        path = ctypes.create_unicode_buffer(1024)
        length = wintypes.DWORD(len(path))
        return bool(kernel32.QueryFullProcessImageNameW(handle, 0, path, ctypes.byref(length))
                    and os.path.basename(path.value).casefold() == 'moonlight.exe')
    finally:
        kernel32.CloseHandle(handle)


def panel_covered(x: int, y: int, width: int, height: int) -> bool:
    """Check the panel's physical monitor even while another window has focus.

    Sample visible windows at a few points, avoiding a desktop-wide window
    enumeration or suppression by a fullscreen app hidden behind another window.
    A small playback overlay or tooltip can obscure the centre point.
    """
    active = user32.GetForegroundWindow()
    if active and _moonlight_stream(active):
        return True
    # The active window was already checked by fullscreen_in_front.
    seen = {active}
    for a, b in ((2, 2), (1, 1), (3, 3)):
        point = wintypes.POINT(x + width * a // 4, y + height * b // 4)
        child = user32.WindowFromPoint(point)
        hwnd = user32.GetAncestor(child, 2) if child else None  # GA_ROOT
        if not hwnd or hwnd in seen:
            continue
        seen.add(hwnd)
        if user32.IsIconic(hwnd) or _class_name(hwnd) in _DESKTOP_CLASSES:
            continue
        info = _monitor(hwnd)
        if (info and info.rcMonitor.left == x and info.rcMonitor.top == y
                and _fullscreen(hwnd, info.rcMonitor, info.rcWork)):
            return True
    return False


def buttons_down() -> bool:
    """Whether a mouse button is held - dragging something, say."""
    return any(user32.GetAsyncKeyState(vk) & 0x8000 for vk in (0x01, 0x02, 0x04))    # left, right, middle


# --------------------------------------------------------------------------- start with Windows

# Through suitestart: a sign-in task, which Windows starts at once, not the Run key's slow queue.
_ARGS = ('--startup',)


def starts_with_windows() -> bool | None:
    """None when Windows couldn't be asked. suitestart.is_on reads that as off, so the task is asked
    after here: no task is a non-zero exit, which is a plain off."""
    from . import suitestart
    if suitestart.run_entry('Hanami') is not None:
        return True
    try:
        done = suitestart._schtasks('/Query', '/TN', suitestart.task_name('Hanami'))
    except (OSError, subprocess.SubprocessError):
        return None
    return done.returncode == 0


def set_start_with_windows(enabled: bool) -> None:
    from . import suitestart
    suitestart.set_on('Hanami', enabled, _ARGS)


def refresh_start_with_windows() -> None:
    """At each start (on a thread of its own): an old Run entry becomes a sign-in task."""
    from . import suitestart
    suitestart.refresh('Hanami', _ARGS)


# --------------------------------------------------------------------------- Start menu

def start_menu() -> Path:
    chosen = os.environ.get('HANAMI_START_MENU')        # tests keep their shortcuts to themselves
    if chosen:
        return Path(chosen)
    return Path(os.environ.get('APPDATA', str(Path.home()))) / 'Microsoft' / 'Windows' / 'Start Menu' / 'Programs'


def make_shortcut(link: Path, target: Path) -> bool:
    """A Start menu shortcut, through Windows' own scripting object."""
    def quoted(path) -> str:
        return "'" + str(path).replace("'", "''") + "'"
    script = (f'$s = (New-Object -ComObject WScript.Shell).CreateShortcut({quoted(link)}); '
              f'$s.TargetPath = {quoted(target)}; $s.WorkingDirectory = {quoted(target.parent)}; $s.Save()')
    result = subprocess.run(['powershell.exe', '-NoProfile', '-NonInteractive', '-Command', script],
                            capture_output=True, creationflags=CREATE_NO_WINDOW, timeout=30)
    return result.returncode == 0 and link.exists()


def app_data() -> Path:
    return Path(os.environ.get('LOCALAPPDATA', str(Path.home()))) / 'Hanami'
