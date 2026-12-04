"""Explicit paired synchronization on a trusted local IPv4 LAN.

Observers have read-only HUD snapshots and volatile camera reservations. A
separate, opt-in DSM token permits only validated tournament result submission. No remote commands, filesystem,
discovery, proxy or Internet connection support.
"""

from collections import deque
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
from time import monotonic


PROTOCOL_VERSION = 1
DEFAULT_PORT = 8766
MAX_PAYLOAD_BYTES = 32 * 1024 * 1024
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


def is_pairing_code(value):
    """The wire code is a six-character ASCII string, never an integer."""
    return isinstance(value, str) and re.fullmatch(r'[0-9]{6}', value) is not None


def new_pairing_code(exclude=()):
    """Generate an unbiased random code, preserving leading zeroes."""
    excluded = set(exclude)
    while True:
        code = f'{secrets.randbelow(1_000_000):06d}'
        if code not in excluded:
            return code


class _FailedAuth:
    """Bound failed authentication per client and per server/read-write scope.

    Only failed authentication consumes capacity. No success can cancel a
    preceding failure; read access cannot reset the separate write limiter.
    """
    WINDOW = 60
    CLIENT_LIMIT = 5
    SERVER_LIMIT = 24

    def __init__(self, clock=monotonic):
        self._clock = clock
        self._lock = Lock()
        self._failures = {}

    def _prune(self, now):
        for key, failures in tuple(self._failures.items()):
            while failures and now - failures[0] >= self.WINDOW:
                failures.popleft()
            if not failures:
                self._failures.pop(key, None)

    def check(self, scope, address, provided, expected):
        with self._lock:
            now = self._clock()
            self._prune(now)
            client = (scope, address)
            total = (scope, None)
            if (len(self._failures.get(client, ())) >= self.CLIENT_LIMIT or
                    len(self._failures.get(total, ())) >= self.SERVER_LIMIT):
                return 429
            if secrets.compare_digest(provided.encode('utf-8'), expected.encode('ascii')):
                return 200
            self._failures.setdefault(client, deque()).append(now)
            self._failures.setdefault(total, deque()).append(now)
            return 403

    def reset(self, scope):
        """An explicit new write-code rotation starts a fresh auth window."""
        with self._lock:
            for key in tuple(self._failures):
                if key[0] == scope:
                    self._failures.pop(key, None)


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
        self.results_lock = Lock()
        self.auth = _FailedAuth()
        self.results = None
        from .director_coordination import DirectorReservations
        self.director = DirectorReservations()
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

    def verify_request(self, request, client_address):
        try:
            lan_address(client_address[0])
        except ValueError:
            return False
        return True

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
        if status == 429:
            self.send_header('Retry-After', str(_FailedAuth.WINDOW))
        if etag is not None:
            self.send_header('ETag', etag)
        self.send_header('Connection', 'close')
        self.end_headers()
        self.close_connection = True
        if payload:
            self.wfile.write(payload)

    def _result_reply(self, write=False):
        from .tournament_result_sync import MAX_RESULT_BYTES
        token = self.headers.get(TOKEN_HEADER, '')
        # Check authorization before reading request content. Recheck after reading.
        def authorized():
            results = self.server.results
            return results if results is not None and secrets.compare_digest(
                token.encode('utf-8'), results[1].encode('ascii')) else None
        with self.server.results_lock:
            results = self.server.results
            status = (self.server.auth.check('write', self.client_address[0], token, results[1])
                      if results is not None else 403)
            if status != 200:
                self._reply(status)
                return
        request = None
        if write:
            length = self.headers.get('Content-Length', '')
            if (not length.isascii() or not length.isdecimal() or len(length) > 6 or
                    not 0 < int(length) <= MAX_RESULT_BYTES or self.headers.get('Transfer-Encoding') or
                    self.headers.get('Content-Type') != 'application/json'):
                self._reply(400, b'{"error":"Invalid request body"}')
                return
            try:
                request = json.loads(self.rfile.read(int(length)))
            except (ValueError, OSError, RecursionError):
                self._reply(400, b'{"error":"Invalid request body"}')
                return
        with self.server.results_lock:
            results = authorized()
            if results is None:
                self._reply(403)
                return
            try:
                result = results[0].submit(request) if write else results[0].context()
                status, payload = 200, _encode(result)
            except ValueError as exc:
                status, payload = 409, _encode({'error': str(exc)[:250]})
            except Exception:
                status, payload = 500, _encode({'error': 'Main не смог сохранить результат. Повторите попытку.'})
        self._reply(status, payload)

    def do_GET(self):
        from .tournament_result_sync import CONTEXT_PATH
        if self.path == CONTEXT_PATH:
            self._result_reply()
            return
        token = self.headers.get(TOKEN_HEADER, '')
        status = self.server.auth.check('read', self.client_address[0], token, self.server.token)
        if status != 200:
            self._reply(status)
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

    def do_POST(self):
        from .tournament_result_sync import RESULT_PATH
        from .director_coordination import PATH
        if self.path == PATH:
            self._director_reply()
        elif self.path == RESULT_PATH:
            self._result_reply(write=True)
        else:
            self._read_only()

    def _director_reply(self):
        status = self.server.auth.check('read', self.client_address[0], self.headers.get(TOKEN_HEADER, ''), self.server.token)
        if status != 200:
            self._reply(status)
            return
        length=self.headers.get('Content-Length','')
        if (not length.isascii() or not length.isdecimal() or len(length)>5 or not 0<int(length)<=16384
                or self.headers.get('Transfer-Encoding') or self.headers.get('Content-Type')!='application/json'):
            self._reply(400)
            return
        try:
            value=json.loads(self.rfile.read(int(length)))
            answer=self.server.director.claim(value, owner=self.client_address[0])
            self._reply(200,_encode(answer))
        except (ValueError,TypeError,OverflowError,OSError,RecursionError):
            self._reply(400)

    do_PUT = do_DELETE = do_PATCH = do_OPTIONS = do_HEAD = _read_only


class HudSyncServer:
    def __init__(self, address, port, store, *, token=None):
        self.address = lan_address(address)
        self.port = port
        self.token = new_pairing_code() if token is None else token
        if not is_pairing_code(self.token):
            raise ValueError('Введите шестизначный код подключения Main.')
        self.result_token = None
        self._saved_result_token = None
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

    def director_claim(self, request):
        if self._server is None:
            return None
        return self._server.director.claim(request, main=True)

    def enable_results(self, service, *, token=None):
        if self._server is None:
            raise ValueError('Main должен быть запущен.')
        with self._server.results_lock:
            if token is None:
                token = self._saved_result_token
                if token is None:
                    token = new_pairing_code({self.token})
            if not is_pairing_code(token) or secrets.compare_digest(token, self.token):
                raise ValueError('Введите отдельный шестизначный код DSM.')
            if token != self._saved_result_token:
                self._server.auth.reset('write')
            self._saved_result_token = self.result_token = token
            self._server.results = (service, token)

    def disable_results(self):
        if self._server is not None:
            with self._server.results_lock:
                self._server.results = None
                self.result_token = None

    def stop(self):
        if self._server is not None:
            self.disable_results()
            self._server.shutdown()
            self._server.server_close()
            self._thread.join()
            self._server = self._thread = None


def fetch_snapshot(address, port, token):
    """Read one authenticated snapshot directly from a private LAN address."""
    address = lan_address(address)
    if not is_pairing_code(token):
        raise SyncError('Введите шестизначный код подключения Main.')
    connection = HTTPConnection(address, port, timeout=TIMEOUT)
    try:
        connection.request('GET', SNAPSHOT_PATH, headers={TOKEN_HEADER: token, 'Connection': 'close'})
        response = connection.getresponse()
        if response.status == 403:
            raise SyncError('Main отклонил код подключения.')
        if response.status == 429:
            raise SyncError('Слишком много неверных кодов. Повторите через минуту.')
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
