"""Explicit, paired read-only synchronization for a trusted local IPv4 LAN.

Only snapshots supplied by the HUD manager are exposed. The transport has no
remote command, filesystem, discovery, proxy or Internet connection support.
"""

from dataclasses import dataclass
from http.client import HTTPConnection, HTTPException
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from ipaddress import IPv4Address, IPv4Network
import json
import math
import re
import secrets
import socket
from threading import Lock, Thread


PROTOCOL_VERSION = 1
DEFAULT_PORT = 8766
MAX_PAYLOAD_BYTES = 4 * 1024 * 1024
POLL_INTERVAL = 0.5
TIMEOUT = 1.0
TOKEN_HEADER = 'X-Hud-Sync-Token'
SNAPSHOT_PATH = '/snapshot'
_LAN_NETWORKS = tuple(IPv4Network(network) for network in (
    '10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16', '169.254.0.0/16', '127.0.0.0/8',
))


class SyncError(RuntimeError):
    """A connection, pairing or protocol error suitable for a status display."""


def lan_address(address):
    """Accept only explicit private, link-local or loopback IPv4 literals."""
    try:
        ip = IPv4Address(str(address).strip())
    except ValueError:
        raise ValueError('Укажите локальный IPv4-адрес.') from None
    if not any(ip in network for network in _LAN_NETWORKS):
        raise ValueError('Нужен локальный IPv4-адрес, не общий адрес сети или Интернет.')
    return str(ip)


def _validate_value(value, depth=0):
    if depth > 32:
        raise ValueError('Слишком сложные данные синхронизации.')
    if isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str):
                raise ValueError('Недопустимый ключ данных синхронизации.')
            _validate_value(item, depth + 1)
    elif isinstance(value, list):
        for item in value:
            _validate_value(item, depth + 1)
    elif value is None or isinstance(value, (str, bool, int)):
        pass
    elif not isinstance(value, float) or not math.isfinite(value):
        raise ValueError('Недопустимое значение данных синхронизации.')


def _encode(value):
    try:
        encoded = json.dumps(value, ensure_ascii=False, separators=(',', ':'),
                             sort_keys=True, allow_nan=False).encode('utf-8')
    except (TypeError, ValueError, RecursionError):
        raise ValueError('Недопустимые данные синхронизации.') from None
    if len(encoded) > MAX_PAYLOAD_BYTES:
        raise ValueError('Слишком большой объём данных синхронизации.')
    return encoded


@dataclass(frozen=True)
class Snapshot:
    session: str
    revision: int
    snapshot: dict


def decode_snapshot(payload):
    if len(payload) > MAX_PAYLOAD_BYTES:
        raise ValueError('Слишком большой объём данных синхронизации.')
    try:
        envelope = json.loads(payload)
    except (ValueError, RecursionError):
        raise ValueError('Неверный формат данных синхронизации.') from None
    if not isinstance(envelope, dict) or set(envelope) != {'version', 'session', 'revision', 'snapshot'}:
        raise ValueError('Неверный формат данных синхронизации.')
    if type(envelope['version']) is not int or envelope['version'] != PROTOCOL_VERSION:
        raise ValueError('Несовместимая версия синхронизации.')
    session, revision, snapshot = envelope['session'], envelope['revision'], envelope['snapshot']
    if (not isinstance(session, str) or not re.fullmatch(r'[0-9a-f]{32}', session)
            or type(revision) is not int or revision < 1 or not isinstance(snapshot, dict)):
        raise ValueError('Неверный формат данных синхронизации.')
    _validate_value(snapshot)
    return Snapshot(session, revision, snapshot)


class SnapshotStore:
    """Publish on the Main/UI thread; serve immutable serialized data on the network thread."""

    def __init__(self):
        self._session = secrets.token_hex(16)
        self._revision = 0
        self._previous = None
        self._payload = None
        self._lock = Lock()

    def publish(self, snapshot):
        if not isinstance(snapshot, dict):
            raise ValueError('Неверный формат данных синхронизации.')
        _validate_value(snapshot)
        content = _encode(snapshot)
        with self._lock:
            if content == self._previous:
                return
            revision = self._revision + 1
            payload = _encode({'version': PROTOCOL_VERSION, 'session': self._session,
                               'revision': revision, 'snapshot': snapshot})
            self._previous, self._payload, self._revision = content, payload, revision

    def read(self):
        """Return a consistent immutable payload and HTTP entity tag."""
        with self._lock:
            return self._payload, f'"{self._session}-{self._revision}"' if self._payload else None

    def payload(self):
        return self.read()[0]


class _LanServer(ThreadingHTTPServer):
    daemon_threads = False
    block_on_close = True
    _max_clients = 16

    def __init__(self, *args, **kwargs):
        self._clients = set()
        self._clients_lock = Lock()
        super().__init__(*args, **kwargs)

    def server_bind(self):
        # Avoid reverse DNS and allow quick restart without sharing a bind on Windows.
        if hasattr(socket, 'SO_EXCLUSIVEADDRUSE'):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        else:
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.socket.bind(self.server_address)
        self.server_address = self.socket.getsockname()
        self.server_name, self.server_port = self.server_address

    def get_request(self):
        sock, address = super().get_request()
        sock.settimeout(TIMEOUT)
        return sock, address

    def process_request(self, request, client_address):
        with self._clients_lock:
            accepted = len(self._clients) < self._max_clients
            if accepted:
                self._clients.add(request)
        if accepted:
            super().process_request(request, client_address)
        else:
            self.shutdown_request(request)

    def shutdown_request(self, request):
        try:
            super().shutdown_request(request)
        finally:
            with self._clients_lock:
                self._clients.discard(request)

    def server_close(self):
        # Interrupt incomplete client sessions before waiting for handler threads.
        with self._clients_lock:
            clients = tuple(self._clients)
        for client in clients:
            try:
                client.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
        super().server_close()

    def handle_error(self, request, client_address):
        pass  # Broken/invalid connections should not log pairing or client details.


class _SnapshotHandler(BaseHTTPRequestHandler):
    def log_message(self, *_args):
        pass  # Don't print client addresses or request details.

    def _reply(self, status, payload=b'', etag=None):
        self.send_response(status)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(payload)))
        self.send_header('Cache-Control', 'no-store')
        if etag is not None:
            self.send_header('ETag', etag)
        self.send_header('Connection', 'close')
        self.end_headers()
        self.close_connection = True
        if payload:
            self.wfile.write(payload)

    def do_GET(self):
        token = self.headers.get(TOKEN_HEADER, '')
        if not secrets.compare_digest(token.encode('utf-8'), self.server.token.encode('ascii')):
            self._reply(403)
        elif self.path != SNAPSHOT_PATH:
            self._reply(404)
        else:
            payload, etag = self.server.store.read()
            if payload is None:
                self._reply(503)
            elif self.headers.get('If-None-Match') == etag:
                self._reply(304, etag=etag)
            else:
                self._reply(200, payload, etag=etag)

    def _read_only(self):
        self._reply(405)

    do_POST = do_PUT = do_DELETE = do_PATCH = do_OPTIONS = do_HEAD = _read_only


class HudSyncServer:
    def __init__(self, address, port, store):
        self.address = lan_address(address)
        self.port = port
        self.token = secrets.token_urlsafe(24)
        self._store = store
        self._server = None
        self._thread = None

    def start(self):
        if self._server is not None:
            return
        server = _LanServer((self.address, self.port), _SnapshotHandler)
        server.store, server.token = self._store, self.token
        self._server = server
        self.port = server.server_port
        self._thread = Thread(target=server.serve_forever, kwargs={'poll_interval': 0.1}, daemon=True)
        self._thread.start()

    def stop(self):
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._thread.join()
            self._server = self._thread = None


def fetch_snapshot(address, port, token):
    """Read one authenticated snapshot directly from a private LAN address."""
    address = lan_address(address)
    if not isinstance(token, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', token):
        raise SyncError('Введите действительный код подключения Main.')
    connection = HTTPConnection(address, port, timeout=TIMEOUT)
    try:
        connection.request('GET', SNAPSHOT_PATH, headers={TOKEN_HEADER: token, 'Connection': 'close'})
        response = connection.getresponse()
        if response.status == 403:
            raise SyncError('Main отклонил код подключения.')
        if response.status != 200:
            raise SyncError('Main ещё не готов передавать данные.')
        length = response.getheader('Content-Length')
        if length is None or not length.isdecimal() or int(length) > MAX_PAYLOAD_BYTES:
            raise SyncError('Недопустимый объём данных синхронизации.')
        payload = response.read(MAX_PAYLOAD_BYTES + 1)
        if len(payload) != int(length):
            raise SyncError('Ответ Main неполный.')
        return decode_snapshot(payload)
    except (OSError, HTTPException):
        raise SyncError('Main недоступен; повторное подключение…') from None
    except ValueError as exc:
        raise SyncError(str(exc)) from None
    finally:
        connection.close()
