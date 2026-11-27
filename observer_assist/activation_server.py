"""SQLite-backed device activation and a loopback HTTP service for a TLS proxy."""

import argparse
from contextlib import closing, contextmanager
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import secrets
import sqlite3
from threading import BoundedSemaphore
from time import time

from .activation import (
    CHALLENGE_PATTERN, ID_PATTERN, LEASE_SECONDS, PRODUCTS, TOKEN_PATTERN, ActivationRejected,
    fingerprint, lease_kind, normalize_products, verify_proof,
)
from .release_admin import IssuedLicense, admin_ids, license_recipient, read_key, start_telegram
from .release_security import MAX_LICENSE_DAYS, signed_record


CODE_VALIDITY = 7 * 86400
CHALLENGE_SECONDS = 60
MASTER_EXPIRY = 253402214399  # Wire compatibility with existing HUD clients (year 9999).


def _code_hash(code):
    if not isinstance(code, str) or not TOKEN_PATTERN.fullmatch(code):
        raise ActivationRejected('Некорректный код активации.')
    return sha256(code.encode('ascii')).hexdigest()


def _license_id(value):
    if not isinstance(value, str) or not ID_PATTERN.fullmatch(value):
        raise ActivationRejected('Некорректный ID лицензии.')
    return value


class ActivationStore:
    def __init__(self, path, private_key, *, clock=time):
        self.path, self.private_key, self.clock = Path(path), private_key, clock
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as db:
            db.execute('PRAGMA journal_mode=WAL')
            db.executescript("""
                CREATE TABLE IF NOT EXISTS license (
                    id TEXT PRIMARY KEY, code_hash TEXT NOT NULL UNIQUE, days INTEGER NOT NULL,
                    usable_until INTEGER NOT NULL, device TEXT, expires INTEGER, revoked INTEGER NOT NULL DEFAULT 0
                );
                CREATE TABLE IF NOT EXISTS challenge (
                    nonce TEXT PRIMARY KEY, license_id TEXT NOT NULL, until INTEGER NOT NULL
                );
                CREATE INDEX IF NOT EXISTS challenge_until ON challenge(until);
                CREATE INDEX IF NOT EXISTS challenge_license ON challenge(license_id);
                CREATE TABLE IF NOT EXISTS license_bundle (
                    id TEXT PRIMARY KEY, code_hash TEXT NOT NULL UNIQUE, products TEXT NOT NULL,
                    days INTEGER, usable_until INTEGER, expires INTEGER,
                    revoked INTEGER NOT NULL DEFAULT 0, recipient TEXT NOT NULL,
                    multiple_devices INTEGER NOT NULL DEFAULT 0
                );
            """)
        with self._write() as db:
            fields = {row['name'] for row in db.execute('PRAGMA table_info(license)')}
            for name, kind in (('recipient', "TEXT NOT NULL DEFAULT ''"), ('detached_device', 'TEXT'),
                               ('detach_nonce', 'TEXT'), ('bundle_id', 'TEXT'),
                               ('product', "TEXT NOT NULL DEFAULT 'dhm'")):
                if name not in fields:
                    db.execute(f'ALTER TABLE license ADD COLUMN {name} {kind}')
            db.execute('CREATE INDEX IF NOT EXISTS license_bundle_product ON license(bundle_id, product)')

    def _connect(self):
        db = sqlite3.connect(self.path, timeout=5)
        db.row_factory = sqlite3.Row
        return db

    @contextmanager
    def _write(self):
        with closing(self._connect()) as db, db:
            db.execute('BEGIN IMMEDIATE')
            yield db

    def issue(self, days):
        return self.issue_details(days).code

    def issue_details(self, days, recipient='', *, products=('dhm',)):
        if type(days) is not int or not 1 <= days <= MAX_LICENSE_DAYS:
            raise ValueError(f'Укажите количество дней от 1 до {MAX_LICENSE_DAYS}.')
        recipient = license_recipient(recipient)
        products = normalize_products(products)
        if products != ('dhm',):
            return self._issue_bundle(days, recipient, products)
        code = 'dhma1_' + secrets.token_urlsafe(24)
        identifier = secrets.token_hex(16)
        usable_until = int(self.clock()) + CODE_VALIDITY
        with self._write() as db:
            db.execute('INSERT INTO license (id, code_hash, days, usable_until, recipient) VALUES (?, ?, ?, ?, ?)',
                       (identifier, _code_hash(code), days, usable_until, recipient))
        return IssuedLicense(code, identifier, days, recipient, usable_until, products)

    def issue_master(self, recipient='', *, multiple_devices=True):
        return self._issue_bundle(None, license_recipient(recipient), PRODUCTS, multiple_devices=multiple_devices)

    def active_master_token(self, path):
        try:
            token = Path(path).read_text(encoding='ascii').strip()
            digest = _code_hash(token)
            with closing(self._connect()) as db:
                active = db.execute('SELECT 1 FROM license_bundle WHERE code_hash=? AND days IS NULL AND revoked=0',
                                    (digest,)).fetchone()
        except (OSError, ValueError, sqlite3.Error):
            return None
        return token if active else None

    def _issue_bundle(self, days, recipient, products, *, multiple_devices=False):
        code = 'dhma1_' + secrets.token_urlsafe(24)
        identifier = secrets.token_hex(16)
        usable_until = int(self.clock()) + CODE_VALIDITY if days is not None else None
        with self._write() as db:
            if days is None and db.execute('SELECT 1 FROM license_bundle WHERE days IS NULL AND revoked=0').fetchone():
                raise ValueError('Действующий мастер-токен уже выпущен.')
            db.execute('INSERT INTO license_bundle (id, code_hash, products, days, usable_until, recipient, '
                       'multiple_devices) VALUES (?, ?, ?, ?, ?, ?, ?)',
                       (identifier, _code_hash(code), '+'.join(products), days, usable_until, recipient,
                        int(multiple_devices)))
        return IssuedLicense(code, identifier, days, recipient, usable_until, products)

    def revoke(self, value):
        with self._write() as db:
            if isinstance(value, str) and ID_PATTERN.fullmatch(value):
                bundle = db.execute('UPDATE license_bundle SET revoked=1 WHERE id=?', (value,))
                result = db.execute('UPDATE license SET revoked=1 WHERE id=?', (value,))
            else:
                digest = _code_hash(value)
                bundle = db.execute('UPDATE license_bundle SET revoked=1 WHERE code_hash=?', (digest,))
                result = db.execute('UPDATE license SET revoked=1 WHERE code_hash=?', (digest,))
            return bool(result.rowcount or bundle.rowcount)

    def redeem(self, code, device, product='dhm'):
        lease_kind(product)
        fingerprint(device)
        now = int(self.clock())
        with self._write() as db:
            digest = _code_hash(code)
            bundle = db.execute('SELECT * FROM license_bundle WHERE code_hash=?', (digest,)).fetchone()
            if bundle is not None:
                return self._redeem_bundle(db, bundle, product, device, now)
            row = db.execute('SELECT * FROM license WHERE code_hash=? AND bundle_id IS NULL', (digest,)).fetchone()
            if not row or row['revoked']:
                raise ActivationRejected('Код недействителен или отозван.')
            if product != 'dhm':
                raise ActivationRejected('Этот менеджер недоступен по данному ключу.')
            expires = row['expires']
            if row['device']:
                if row['device'] != device:
                    raise ActivationRejected('Код уже активирован на другом ПК.')
            else:
                if expires is None:
                    if row['usable_until'] <= now:
                        raise ActivationRejected('Срок первой активации истёк.')
                    expires = now + row['days'] * 86400
                elif expires <= now:
                    raise ActivationRejected('Срок лицензии истёк.')
                db.execute('UPDATE license SET device=?, expires=? WHERE id=?', (device, expires, row['id']))
            return self._lease(row['id'], device, expires, now)

    def _redeem_bundle(self, db, bundle, product, device, now):
        if bundle['revoked']:
            raise ActivationRejected('Код недействителен или отозван.')
        if product not in bundle['products'].split('+'):
            raise ActivationRejected('Этот менеджер недоступен по данному ключу.')
        master = bundle['days'] is None
        expires = bundle['expires']
        if expires is None:
            if not master and bundle['usable_until'] <= now:
                raise ActivationRejected('Срок первой активации истёк.')
            expires = MASTER_EXPIRY if master else now + bundle['days'] * 86400
            db.execute('UPDATE license_bundle SET expires=? WHERE id=?', (expires, bundle['id']))
        if expires <= now:
            raise ActivationRejected('Срок лицензии истёк.')

        if bundle['multiple_devices']:
            seat = db.execute('SELECT * FROM license WHERE bundle_id=? AND product=? AND '
                              '(device=? OR (device IS NULL AND detached_device=?))',
                              (bundle['id'], product, device, device)).fetchone()
        else:
            seat = db.execute('SELECT * FROM license WHERE bundle_id=? AND product=?',
                              (bundle['id'], product)).fetchone()
        if seat is None:
            seat_id = secrets.token_hex(16)
            db.execute('INSERT INTO license (id, code_hash, days, usable_until, device, expires, recipient, '
                       'bundle_id, product) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)',
                       (seat_id, secrets.token_hex(32), bundle['days'] or 0, bundle['usable_until'] or 0,
                        device, expires, bundle['recipient'], bundle['id'], product))
        else:
            if seat['revoked']:
                raise ActivationRejected('Лицензия отозвана.')
            if seat['device'] and seat['device'] != device:
                raise ActivationRejected('Менеджер уже активирован на другом ПК.')
            seat_id = seat['id']
            if not seat['device']:
                db.execute('UPDATE license SET device=? WHERE id=?', (device, seat_id))
        return self._lease(seat_id, device, expires, now, product=product, master=master)

    def challenge(self, license_id, device):
        fingerprint(device)
        now = int(self.clock())
        with self._write() as db:
            self._licensed(db, _license_id(license_id), now, device)
            return self._issue_challenge(db, license_id, now)

    def _issue_challenge(self, db, license_id, now):
        nonce = secrets.token_urlsafe(32)
        db.execute('DELETE FROM challenge WHERE until<=?', (now,))
        count, = db.execute('SELECT COUNT(*) FROM challenge WHERE license_id=?', (license_id,)).fetchone()
        if count >= 10:
            db.execute('DELETE FROM challenge WHERE nonce = (SELECT nonce FROM challenge '
                       'WHERE license_id=? ORDER BY until LIMIT 1)', (license_id,))
        db.execute('INSERT INTO challenge VALUES (?, ?, ?)', (nonce, license_id, now + CHALLENGE_SECONDS))
        return nonce

    @staticmethod
    def _check_proof_input(nonce, proof):
        if not isinstance(nonce, str) or not CHALLENGE_PATTERN.fullmatch(nonce) or not isinstance(proof, str) or len(proof) > 100:
            raise ActivationRejected('Некорректное подтверждение установки.')

    @staticmethod
    def _open_challenge(db, license_id, nonce, now):
        challenge = db.execute('SELECT until FROM challenge WHERE nonce=? AND license_id=?',
                               (nonce, license_id)).fetchone()
        if not challenge or challenge['until'] <= now:
            raise ActivationRejected('Запрос на подтверждение истёк.')

    def renew(self, license_id, nonce, proof):
        _license_id(license_id)
        self._check_proof_input(nonce, proof)
        now = int(self.clock())
        with self._write() as db:
            row = self._licensed(db, license_id, now)
            self._open_challenge(db, license_id, nonce, now)
            verify_proof(row['device'], license_id, nonce, proof)
            db.execute('DELETE FROM challenge WHERE nonce=?', (nonce,))
            return self._lease(row['id'], row['device'], row['expires'], now,
                               product=row['product'], master=row['master'])

    def detach_challenge(self, license_id, device):
        fingerprint(device)
        now = int(self.clock())
        with self._write() as db:
            row = self._active_license(db, _license_id(license_id), now)
            if row['device'] == device:
                return self._issue_challenge(db, license_id, now)
            if row['detached_device'] == device:
                return row['detach_nonce']
            raise ActivationRejected('Лицензия прикреплена к другому ПК.')

    def detach(self, license_id, nonce, proof):
        _license_id(license_id)
        self._check_proof_input(nonce, proof)
        now = int(self.clock())
        with self._write() as db:
            row = self._active_license(db, license_id, now)
            # A lost response may be retried after the next PC has activated the same license.
            if nonce == row['detach_nonce']:
                verify_proof(row['detached_device'], license_id, nonce, proof, action='detach')
                return True
            if not row['device']:
                raise ActivationRejected('Лицензия уже отвязана.')
            self._open_challenge(db, license_id, nonce, now)
            verify_proof(row['device'], license_id, nonce, proof, action='detach')
            db.execute('UPDATE license SET detached_device=device, detach_nonce=?, device=NULL WHERE id=?',
                       (nonce, license_id))
            db.execute('DELETE FROM challenge WHERE license_id=?', (license_id,))
            return True

    @staticmethod
    def _active_license(db, license_id, now):
        row = db.execute('SELECT license.*, license_bundle.revoked AS bundle_revoked, '
                         '(license.bundle_id IS NOT NULL AND license_bundle.days IS NULL) AS master '
                         'FROM license LEFT JOIN license_bundle ON license.bundle_id=license_bundle.id '
                         'WHERE license.id=?', (license_id,)).fetchone()
        if (not row or row['revoked'] or row['bundle_revoked'] or row['expires'] is None or row['expires'] <= now
                or row['bundle_id'] is not None and row['bundle_revoked'] is None):
            raise ActivationRejected('Лицензия истекла, отозвана или недействительна.')
        return row

    def _licensed(self, db, license_id, now, device=None):
        row = self._active_license(db, license_id, now)
        if not row['device']:
            raise ActivationRejected('Лицензия отвязана от этого ПК.')
        if device is not None and row['device'] != device:
            raise ActivationRejected('Лицензия прикреплена к другому ПК.')
        return row

    def _lease(self, license_id, device, expires, now, *, product='dhm', master=False):
        if now >= expires:
            raise ActivationRejected('Срок лицензии истёк.')
        return signed_record(lease_kind(product), {
            'license': license_id, 'device': fingerprint(device), 'issued': now,
            'until': min(now + LEASE_SECONDS, expires), 'expires': expires,
            'product': product, 'master': bool(master),
        }, self.private_key)


class ActivationHttp(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, store, port):
        self.store = store
        self.slots = BoundedSemaphore(32)
        super().__init__(('127.0.0.1', port), _Handler)

    def process_request(self, request, address):
        if not self.slots.acquire(blocking=False):
            try:
                request.sendall(b'HTTP/1.0 503 Service Unavailable\r\nContent-Length: 0\r\n\r\n')
            except OSError:
                pass
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, address)
        except BaseException:
            self.slots.release()
            raise

    def process_request_thread(self, request, address):
        try:
            super().process_request_thread(request, address)
        finally:
            self.slots.release()


class _Handler(BaseHTTPRequestHandler):
    def setup(self):
        self.request.settimeout(4)
        super().setup()

    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.path == '/health':
            self._json(200, {'ready': True})
        else:
            self._json(404, {'error': 'Неизвестный метод.'})

    def do_POST(self):
        store = self.server.store
        operations = {
            '/v1/redeem': ('lease', store.redeem, ('code', 'device')),
            '/v1/challenge': ('nonce', store.challenge, ('license', 'device')),
            '/v1/renew': ('lease', store.renew, ('license', 'nonce', 'proof')),
            '/v1/detach-challenge': ('nonce', store.detach_challenge, ('license', 'device')),
            '/v1/detach': ('detached', store.detach, ('license', 'nonce', 'proof')),
        }
        operation = operations.get(self.path)
        if operation is None:
            self._json(404, {'error': 'Неизвестный метод.'})
            return
        try:
            size = int(self.headers.get('Content-Length', '0'))
            if self.headers.get_content_type() != 'application/json' or not 1 <= size <= 4096:
                raise ValueError('Некорректный запрос.')
            body = json.loads(self.rfile.read(size))
            field, call, keys = operation
            if self.path == '/v1/redeem' and isinstance(body, dict) and 'product' in body:
                keys += ('product',)
            if not isinstance(body, dict) or tuple(sorted(body)) != tuple(sorted(keys)):
                raise ValueError('Некорректный запрос.')
            response = {field: call(*(body[key] for key in keys))}
        except ActivationRejected as exc:
            self._json(403, {'error': str(exc)})
        except (KeyError, TypeError, ValueError):
            self._json(400, {'error': 'Некорректный запрос или подтверждение установки.'})
        except (OSError, sqlite3.Error):
            self._json(503, {'error': 'Сервис временно недоступен.'})
        else:
            self._json(200, response)

    def _json(self, status, data):
        raw = json.dumps(data, ensure_ascii=False).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(raw)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        try:
            self.wfile.write(raw)
        except OSError:
            pass


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--db', type=Path, required=True)
    parser.add_argument('--key', type=Path, required=True)
    commands = parser.add_subparsers(dest='command', required=True)
    serve = commands.add_parser('serve')
    serve.add_argument('--port', type=int, default=53891)
    issue = commands.add_parser('issue')
    issue.add_argument('days', type=int)
    issue.add_argument('--apps', default='dhm')
    issue.add_argument('--recipient', default='')
    master = commands.add_parser('issue-master')
    master.add_argument('--recipient', default='')
    master.add_argument('--single-device-per-app', action='store_true')
    master.add_argument('--output', type=Path, required=True)
    revoke = commands.add_parser('revoke')
    revoke.add_argument('value', metavar='CODE_OR_ID')
    bot = commands.add_parser('bot')
    bot.add_argument('--admins', default='')
    args = parser.parse_args()
    try:
        store = ActivationStore(args.db, read_key(args.key))
        if args.command == 'serve':
            with ActivationHttp(store, args.port) as service:
                print(f'Activation engine on 127.0.0.1:{service.server_port}', flush=True)
                service.serve_forever(poll_interval=0.25)
        elif args.command == 'issue':
            print(store.issue_details(args.days, args.recipient, products=args.apps).code)
        elif args.command == 'issue-master':
            descriptor = os.open(args.output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            try:
                with os.fdopen(descriptor, 'w', encoding='ascii') as output:
                    issued = store.issue_master(args.recipient, multiple_devices=not args.single_device_per_app)
                    output.write(issued.code + '\n')
            except (OSError, ValueError, sqlite3.Error):
                args.output.unlink(missing_ok=True)
                if 'issued' in locals():
                    store.revoke(issued.id)
                raise
            print(f'Мастер-токен сохранён. ID лицензии — {issued.id}')
        elif args.command == 'revoke':
            print('Лицензия отозвана.' if store.revoke(args.value) else 'Лицензия не найдена.')
        else:
            start_telegram(admin_ids(args.admins) if args.admins else frozenset(), store.issue_details, store.revoke)
    except (OSError, ValueError, RuntimeError, sqlite3.Error) as exc:
        parser.exit(1, str(exc) + '\n')
    except KeyboardInterrupt:
        return 0
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
