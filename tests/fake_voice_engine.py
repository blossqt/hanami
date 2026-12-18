"""A stand-in for HanamiVoice.exe in tests: it speaks the engine's shared memory (HanamiVoice\\engine\\shm.h)
and opens no device. Run as the engine is: --run --memory <name> --parent <pid>.

FAKE_VOICE_MODE says how it behaves:
    normal       runs ("Fake Mic", 30 ms delay) until told to stop or its parent ends
    hang         stops its heartbeat after 0.3 s, and ignores stop (a hung engine)
    crash        ends after 0.3 s with code 3
    model        its noise model "did not load": state 4, code 4
    nomic        no microphone: state 2
A second one for the same memory ends at once with code 5, as the engine does.
"""

import ctypes
import mmap
import os
import struct
import sys
import time
from ctypes import wintypes

args = sys.argv[1:]
name = args[args.index('--memory') + 1]
parent = int(args[args.index('--parent') + 1]) if '--parent' in args else 0
mode = os.environ.get('FAKE_VOICE_MODE', 'normal')

kernel = ctypes.WinDLL('kernel32', use_last_error=True)
kernel.CreateMutexW.restype = wintypes.HANDLE
kernel.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
kernel.OpenProcess.restype = wintypes.HANDLE
kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]

mutex = kernel.CreateMutexW(None, False, name + '-engine')
if ctypes.get_last_error() == 183:              # ERROR_ALREADY_EXISTS
    sys.exit(5)

block = mmap.mmap(-1, 4096, tagname=name)
get = lambda offset, fmt='<i': struct.unpack_from(fmt, block, offset)[0]
put = lambda offset, value, fmt='<i': struct.pack_into(fmt, block, offset, value)


def text(offset, count, value):
    raw = value[:count - 1].encode('utf-16-le')
    block[offset:offset + count * 2] = raw + b'\x00' * (count * 2 - len(raw))


def mic_id():
    return bytes(block[48:48 + 1024]).decode('utf-16-le').split('\x00', 1)[0]


if get(0, '<I') == 0:
    put(4, 1, '<I')
    put(0, 0x494F5648, '<I')
put(36, os.getpid())
put(24, 0)
handle = kernel.OpenProcess(0x00100000, False, parent) if parent else None
if parent and not handle:
    put(24, 5)
    sys.exit(0)

started = time.monotonic()
if mode == 'model':
    put(24, 4)
    sys.exit(4)
seq = None
while True:
    now = time.monotonic() - started
    if mode == 'crash' and now > 0.3:
        sys.exit(3)
    if mode != 'hang' and get(12) == 1:
        break
    if handle and kernel.WaitForSingleObject(handle, 0) == 0:
        break
    if mode != 'hang' or now < 0.3:
        put(20, (get(20, '<I') + 1) & 0xFFFFFFFF, '<I')
    if get(16, '<I') != seq:
        seq = get(16, '<I')
        wanted = mic_id()
        text(1072, 256, f'Mic {wanted}' if wanted else 'Fake Mic')
        text(1584, 256, 'CABLE Input (VB-Audio Virtual Cable)')
    put(28, 0.25, '<f')
    put(32, 30.0, '<f')
    put(24, 2 if mode == 'nomic' else 1)
    time.sleep(0.04)
put(24, 5)
sys.exit(0)
