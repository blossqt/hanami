"""Hanami Drop. Tailscale discovery, shared file checks and Taildrop delivery."""
from __future__ import annotations

import ipaddress
import json
import os
import stat
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

_TAILNET = ipaddress.ip_network('100.64.0.0/10')
_FLAGS = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
_STALL_SECONDS = 120
_FOLDER_HINT_SECONDS = 12
CONFIRMING = -2  # Taildrop has read the file. Its command has not returned yet.
AWAITING_ACCEPT = -3
CHECK_FOLDER = -4


class Unavailable(Exception):
    """A safe message for the window. Never display daemon output or clipboard data."""


@dataclass(frozen=True)
class Peer:
    id: str
    address: str
    name: str
    system: str
    user: int
    files: bool = False
    online: bool = True

    @property
    def label(self):
        return f'{self.name} · {self.system} · {self.address}'


def executable():
    # Never resolve a program in the folder of a dropped file.
    for variable in ('ProgramW6432', 'ProgramFiles', 'ProgramFiles(x86)'):
        root = os.environ.get(variable)
        if root:
            cli = Path(root) / 'Tailscale' / 'tailscale.exe'
            if cli.is_file():
                return str(cli)
    raise Unavailable('Install Tailscale for Windows, then refresh devices.')


def _query(*args):
    try:
        result = subprocess.run([executable(), *args], stdin=subprocess.DEVNULL, capture_output=True,
                                timeout=6, check=True, creationflags=_FLAGS)
        return result.stdout.decode('utf-8')
    except (OSError, subprocess.SubprocessError, UnicodeError):
        raise Unavailable('Connect to Tailscale, then refresh devices.') from None


def _json(*args):
    try:
        data = json.loads(_query(*args))
        if isinstance(data, dict):
            return data
    except ValueError:
        pass
    raise Unavailable('Tailscale returned an unexpected response. Refresh devices.')


def _peer(node, targets, include_offline=False):
    if not isinstance(node, dict) or node.get('Expired') or node.get('Tags'):
        return None
    online = node.get('Online') is True
    if not online and not include_offline:
        return None
    stable, owner = node.get('ID'), node.get('UserID')
    if not isinstance(stable, str) or not stable or type(owner) is not int or owner <= 0:
        return None
    for raw in node.get('TailscaleIPs') or ():
        try:
            ip = ipaddress.ip_address(raw)
        except ValueError:
            continue
        if ip in _TAILNET:
            name = str(node.get('DNSName') or '').split('.')[0] or str(node.get('HostName') or ip)
            system = str(node.get('OS') or '').lower()
            system = {'ios': 'iOS', 'macos': 'macOS'}.get(system, system.capitalize())
            return Peer(stable, str(ip), name, system, owner, online and str(ip) in targets, online)
    return None


def devices(*, files=True, include_offline=False):
    status = _json('status', '--json')
    local = _peer(status.get('Self'), ())
    if status.get('BackendState') != 'Running' or not local:
        raise Unavailable('Sign in to Tailscale on this PC, then refresh devices.')
    targets = set()
    if files:
        try:
            targets = {row.split()[0] for row in _query('file', 'cp', '--targets').splitlines() if row.strip()}
        except Unavailable:
            pass  # Clipboard pairing does not require Taildrop.
    peers = []
    for node in (status.get('Peer') or {}).values():
        peer = _peer(node, targets, include_offline)
        if peer and peer.user == local.user and peer.id != local.id and peer.address != local.address:
            peers.append(peer)
    return local, sorted(peers, key=lambda p: (not p.online, p.name.casefold(), p.address))


def verify(address, peer):
    """Match the actual socket endpoint to the selected personal device, even after an IP change."""
    if address != peer.address:
        return False
    node = _json('whois', '--json', address).get('Node') or {}
    # Remote peers omit MachineAuthorized on Windows, even when online.
    return (node.get('StableID') == peer.id and node.get('User') == peer.user
            and address + '/32' in (node.get('Addresses') or ())
            and node.get('MachineAuthorized', True) is True and not node.get('Tags') and not node.get('Expired'))


def local_files(paths):
    """Cheap path checks during drag. Do not stat a UNC path or accept shell URLs."""
    return bool(paths) and all(
        p.is_absolute() and len(p.drive) == 2 and p.drive[1] == ':' and p.name
        and ':' not in str(p)[2:] for p in paths
    )


def _check_file(path):
    try:
        info = path.lstat()
        if (not stat.S_ISREG(info.st_mode)
                or getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
            raise Unavailable('Choose regular files. Folders and links cannot be sent.')
        return info.st_size
    except OSError:
        raise Unavailable('A file is missing or unavailable. Choose the files again.') from None


def file_sizes(paths):
    if not local_files(paths):
        raise Unavailable('Choose files on this PC.')
    if len({p.name.casefold() for p in paths}) != len(paths):
        raise Unavailable('Choose files with different names.')
    return [_check_file(path) for path in paths]


def _stop_client(proc):
    """Only stop our file cp client. The shared daemon may still deliver the file."""
    try:
        proc.kill()
        return proc.wait(timeout=1)
    except (OSError, subprocess.TimeoutExpired):
        if (code := proc.poll()) is not None:
            return code
        raise Unavailable('Taildrop may still be sending. Check the receiving device before retrying.') from None


def _watch_client(proc, source, size, completed, total, peer, cancel, meter):
    previous, position = None, 0
    last_activity = time.monotonic()
    while (code := proc.poll()) is None:
        stopping = cancel.wait(0.15)
        if (code := proc.poll()) is not None:
            break  # An exit during the wait takes precedence over a late cancel or timeout.
        offset, now = source.tell(), time.monotonic()
        if offset != position:
            position, last_activity = offset, now
        idle = now - last_activity
        if stopping or idle >= _STALL_SECONDS:
            if _stop_client(proc) == 0:
                return True
            if stopping:
                return False
            if peer.system == 'Android':
                raise Unavailable('Delivery unconfirmed. Check the Taildrop folder in Tailscale on Android '
                                  'for the file before retrying.')
            raise Unavailable('Delivery unconfirmed. Check the receiving device before retrying.')
        if not meter:
            continue
        if peer.system == 'Android' and idle >= _FOLDER_HINT_SECONDS:
            percent = CHECK_FOLDER
        elif position >= size:
            percent = CONFIRMING
        else:
            percent = min(99, (completed + position) * 100 // max(1, total))
        if previous != percent:
            meter(percent)
            previous = percent
    if code != 0:
        raise Unavailable('Taildrop could not confirm delivery. Check the receiving device before retrying.')
    return True


def send_files(paths, peer, cancel, progress, meter=None):
    """One cancellable Taildrop process at a time. Only count successful deliveries."""
    sizes = file_sizes(paths)
    total, completed = sum(sizes), 0
    _, peers = devices()
    if not peer.online or not peer.files or peer not in peers:
        raise Unavailable('The device is no longer available for Taildrop. Refresh devices.')
    for index, path in enumerate(paths):
        if cancel.is_set():
            return
        if not verify(peer.address, peer):
            raise Unavailable('The destination changed. Refresh devices and choose it again.')
        if _check_file(path) != sizes[index]:
            raise Unavailable('A file changed. Check the files and try again.')
        if cancel.is_set():
            return
        try:
            # An inherited file handle shares its position with the CLI. Measure bytes
            # handed to Taildrop without parsing a terminal or buffering file contents.
            # Only successful completion can show 100%, even if the CLI reads ahead.
            command = [executable(), 'file', 'cp', '--update-interval=0', '--name=' + path.name,
                       '--', '-', peer.address + ':']
            with path.open('rb', buffering=0) as source:
                # Popen.__exit__ waits without a deadline, including after a failed kill.
                proc = subprocess.Popen(command, stdin=source, stdout=subprocess.DEVNULL,
                                        stderr=subprocess.DEVNULL, creationflags=_FLAGS)
                try:
                    if not _watch_client(proc, source, sizes[index], completed, total, peer, cancel, meter):
                        return
                except Unavailable:
                    raise
                except Exception:
                    if proc.poll() is None:
                        _stop_client(proc)
                    raise Unavailable('Delivery unconfirmed. Check the receiving device before retrying.') from None
        except OSError:
            raise Unavailable('Could not start Taildrop. Check Tailscale and try again.') from None
        completed += sizes[index]
        progress(index + 1)
        if meter:
            meter(100 if index + 1 == len(paths) else min(99, completed * 100 // max(1, total)))
