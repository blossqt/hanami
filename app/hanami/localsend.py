"""LocalSend v2 sender for an explicitly selected personal Tailscale peer.

No listener, multicast, redirects, proxy or automatic retry. Only HTTPS to the
device's verified Tailscale address. See https://github.com/localsend/protocol.
"""
from __future__ import annotations

import http.client
import json
import mimetypes
import secrets
import socket
import ssl
import threading
from urllib.parse import urlencode

from . import drop

_PORT = 53317
_ROOT = '/api/localsend/v2/'
_MAX_REPLY = 1024 * 1024


def _check(peer):
    if not drop.verify(peer.address, peer):
        raise drop.Unavailable('The destination changed. Refresh devices and choose it again.')


def _connection(peer):
    # LocalSend generates its own certificate. Get it over the verified tailnet,
    # then trust only that certificate for this transfer, including reconnects.
    _check(peer)
    pem = ssl.get_server_certificate((peer.address, _PORT), timeout=5)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.check_hostname = False  # LocalSend certificates do not name the Tailscale IP.
    context.load_verify_locations(cadata=pem)
    context.verify_flags |= ssl.VERIFY_X509_PARTIAL_CHAIN
    return http.client.HTTPSConnection(peer.address, _PORT, timeout=8, context=context)


def _response(conn, *, prepare=False):
    with conn.getresponse() as reply:
        if reply.status != 200:
            message = {
                204: 'No files were requested. Check the receiving device.',
                401: 'LocalSend requires a valid PIN. Enter the PIN from the receiving device.',
                403: 'LocalSend declined the request. Check the receiving device.',
                409: 'LocalSend is busy. Wait for the current transfer to finish.',
                422: 'LocalSend could not verify the file. Check the receiving device.',
                429: 'LocalSend received too many requests. Wait before trying again.',
            }.get(reply.status, 'LocalSend did not confirm the transfer. Check the receiving device.')
            raise drop.Unavailable(message)
        data = reply.read(_MAX_REPLY + 1)
        if len(data) > _MAX_REPLY:
            raise ValueError()
        return json.loads(data) if prepare else None


def _session(answer):
    if not isinstance(answer, dict):
        raise ValueError()
    session, tokens = answer.get('sessionId'), answer.get('files')
    if not isinstance(session, str) or not session or len(session) > 256 or not isinstance(tokens, dict):
        raise ValueError()
    return session, tokens


def _interrupt(conn, cancel, finished):
    """Wake a blocking read if the user cancels while the phone is deciding."""
    while not finished.wait(.2):
        if cancel.is_set():
            sock = conn.sock
            if sock is not None:
                try:
                    sock.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
            return


def send_files(paths, peer, cancel, progress, meter, pin=''):
    sizes = drop.file_sizes(paths)
    total = sum(sizes)
    local, peers = drop.devices(files=False)
    if not peer.online or not any(p.id == peer.id and p.address == peer.address and p.user == peer.user for p in peers):
        raise drop.Unavailable('This device is offline. Refresh devices and try again.')
    if cancel.is_set():
        return
    info = dict(alias=local.name, version='2.0', deviceType='desktop', protocol='https',
                port=_PORT, fingerprint=secrets.token_hex(32), download=False)
    files = {}
    for path, size in zip(paths, sizes):
        key = secrets.token_hex(16)
        files[key] = dict(id=key, fileName=path.name, size=size,
                          fileType=mimetypes.guess_type(path.name)[0] or 'application/octet-stream')
    payload = json.dumps(dict(info=info, files=files)).encode('utf-8')
    finished = threading.Event()
    conn = session = None
    try:
        conn = _connection(peer)
        if cancel.is_set():
            return
        conn.connect()
        _check(peer)
        if cancel.is_set():
            return
        watcher = threading.Thread(target=_interrupt, args=(conn, cancel, finished),
                                   name='hanami-localsend-cancel', daemon=True)
        watcher.start()
        suffix = '?' + urlencode({'pin': pin}) if pin else ''
        conn.sock.settimeout(120)
        conn.request('POST', _ROOT + 'prepare-upload' + suffix, payload, {'Content-Type': 'application/json'})
        meter(drop.AWAITING_ACCEPT)
        session, tokens = _session(_response(conn, prepare=True))
        if (tokens.keys() != files.keys()
                or any(not isinstance(t, str) or not t or len(t) > 1024 for t in tokens.values())):
            raise drop.Unavailable('LocalSend did not accept all the files. Select fewer files and try again.')
        completed, previous = 0, -1
        for index, (key, path, size) in enumerate(zip(files, paths, sizes)):
            if cancel.is_set():
                return
            _check(peer)
            if drop._check_file(path) != size:
                raise drop.Unavailable('A file changed. Check the files and try again.')
            query = urlencode(dict(sessionId=session, fileId=key, token=tokens[key]))
            if conn.sock is None:
                conn.connect()
            conn.sock.settimeout(45)
            if cancel.is_set():
                return
            conn.putrequest('POST', _ROOT + 'upload?' + query)
            conn.putheader('Content-Length', str(size))
            conn.putheader('Content-Type', 'application/octet-stream')
            conn.endheaders()
            remaining = size
            meter(min(99, completed * 100 // max(1, total)))
            with path.open('rb') as source:
                while remaining and not cancel.is_set():
                    chunk = source.read(min(256 * 1024, remaining))
                    if not chunk:
                        raise drop.Unavailable('A file changed. Check the files and try again.')
                    conn.send(chunk)
                    remaining -= len(chunk)
                    completed += len(chunk)
                    percent = min(99, completed * 100 // max(1, total))
                    if percent != previous:
                        meter(percent)
                        previous = percent
            if cancel.is_set():
                return
            meter(drop.CONFIRMING)
            _response(conn)
            progress(index + 1)
        session = None
        meter(100)
    except (OSError, ValueError, http.client.HTTPException):
        if not cancel.is_set():
            raise drop.Unavailable('LocalSend did not respond. Check the receiver and open LocalSend with HTTPS on port 53317.') from None
    finally:
        finished.set()
        if conn is not None:
            conn.close()
            if session:
                try:
                    _check(peer)
                    conn.timeout = 3
                    conn.request('POST', _ROOT + 'cancel?' + urlencode({'sessionId': session}), b'')
                    conn.getresponse().close()
                except (OSError, ValueError, http.client.HTTPException, drop.Unavailable):
                    pass
                finally:
                    conn.close()
