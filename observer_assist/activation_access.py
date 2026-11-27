"""Shared client state for signed activation leases."""

from datetime import datetime
from http.client import HTTPException
from queue import SimpleQueue
from threading import Thread
from time import monotonic, time

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from . import device_key
from .activation import ActivationRejected, RENEW_AFTER_SECONDS, check_lease, detach, public_key, redeem, renew
from .release_security import encode


_KEY = 'release/deviceKey'
_LEASE = 'release/lease'


class ProductAccess:
    def __init__(self, config, settings):
        self.config, self.settings = config, settings
        self.product = config.get('product', 'dhm')
        protected = settings.value(_KEY, '', type=str)
        if protected:
            self.secret = device_key.unseal(protected)
        else:
            self.secret = encode(Ed25519PrivateKey.generate().private_bytes_raw())
            settings.setValue(_KEY, device_key.seal(self.secret))
            settings.sync()
        self.public = public_key(self.secret)
        self.record = None
        self.usable = False
        token = settings.value(_LEASE, '', type=str)
        if token:
            try:
                self.record = check_lease(token, config['licenseKey'], self.public, allow_expired=True,
                                          product=self.product)
                self.usable = self.record['until'] > time()
            except ValueError:
                pass

    def redeem(self, code):
        return redeem(self.config['activation'], self.config['licenseKey'], self.secret, code, product=self.product)

    def renew(self, license_id):
        return renew(self.config['activation'], self.config['licenseKey'], self.secret, license_id, product=self.product)

    def detach(self, license_id):
        return detach(self.config['activation'], self.secret, license_id)

    def save(self, result):
        token, self.record = result
        self.usable = True
        self.settings.setValue(_LEASE, token)
        self.settings.sync()

    def revoke(self):
        self.usable = False
        self.record = None
        self.settings.remove(_LEASE)
        self.settings.sync()


def expiry_label(record):
    if not record:
        return ''
    if record.get('master'):
        return 'Мастер-лицензия · бессрочно'
    return f'Лицензия до {datetime.fromtimestamp(record["expires"]):%d.%m.%Y %H:%M}'


class LeaseMonitor:
    """Refresh a licensed GUI session and keep its signed offline deadline."""

    def __init__(self, access):
        self.access = access
        self.started = self.next_check = monotonic()
        self.wall = time()
        self.jobs = SimpleQueue()
        self.pending = False

    def valid(self):
        access = self.access
        if not self.jobs.empty():
            identifier, result, failure = self.jobs.get()
            self.pending = False
            if access.record and access.record['license'] == identifier:
                if isinstance(failure, ActivationRejected):
                    access.revoke()
                elif failure:
                    self.next_check = monotonic() + 900
                else:
                    access.save(result)
        now = monotonic()
        if not access.record or max(time(), self.wall + now - self.started) >= access.record['until']:
            return False
        if not self.pending and now >= self.next_check:
            self.pending = True
            self.next_check = now + RENEW_AFTER_SECONDS
            identifier = access.record['license']

            def worker():
                try:
                    self.jobs.put((identifier, access.renew(identifier), None))
                except (OSError, HTTPException, ValueError) as exc:
                    self.jobs.put((identifier, None, exc))

            Thread(target=worker, daemon=True).start()
        return True

