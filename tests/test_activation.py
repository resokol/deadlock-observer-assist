from concurrent.futures import ThreadPoolExecutor
from http import HTTPStatus
import json
from threading import Thread
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from observer_assist.activation import (
    LEASE_SECONDS, ActivationRejected, check_lease, prove, public_key, redeem, renew,
)
from observer_assist.activation_server import ActivationHttp, ActivationStore
from observer_assist.release_admin import bot_reply
from observer_assist.release_security import encode


def secret():
    return encode(Ed25519PrivateKey.generate().private_bytes_raw())


def test_code_is_consumed_once_under_concurrency(tmp_path):
    issuer = secret()
    store = ActivationStore(tmp_path / 'licenses.db', issuer)
    devices = [public_key(secret()) for _ in range(2)]
    code = store.issue(3)

    def activate(device):
        try:
            return store.redeem(code, device)
        except ActivationRejected:
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(activate, devices))
    assert sum(lease is not None for lease in results) == 1
    for device, lease in zip(devices, results):
        if lease:
            assert check_lease(lease, public_key(issuer), device)['device']
        else:
            with pytest.raises(ActivationRejected, match='другом ПК'):
                store.redeem(code, device)


def test_expiry_challenge_replay_and_revocation(tmp_path):
    now = [1_800_000_000]
    issuer, device_secret, impostor = secret(), secret(), secret()
    device = public_key(device_secret)
    authority = public_key(issuer)
    store = ActivationStore(tmp_path / 'licenses.db', issuer, clock=lambda: now[0])
    code = store.issue(3)
    lease = store.redeem(code, device)
    state = check_lease(lease, authority, device, now=now[0])
    assert state['until'] - state['issued'] == LEASE_SECONDS
    with pytest.raises(ValueError, match='другой установке'):
        check_lease(lease, authority, public_key(impostor), now=now[0])
    with pytest.raises(ValueError, match='истёк'):
        check_lease(lease, authority, device, now=state['until'])

    license_id = state['license']
    nonce = store.challenge(license_id, device)
    with pytest.raises(ValueError, match='владение'):
        store.renew(license_id, nonce, prove(impostor, license_id, nonce))
    proof = prove(device_secret, license_id, nonce)
    now[0] += 5
    assert check_lease(store.renew(license_id, nonce, proof), authority, device,
                       now=now[0])['issued'] == now[0]
    with pytest.raises(ActivationRejected, match='подтверждение истёк'):
        store.renew(license_id, nonce, proof)

    assert store.revoke(code)
    with pytest.raises(ActivationRejected, match='отозвана'):
        store.challenge(license_id, device)


def test_loopback_client_and_telegram_admin_flow(tmp_path):
    issuer = secret()
    authority = public_key(issuer)
    store = ActivationStore(tmp_path / 'licenses.db', issuer)
    client = secret()
    update = {'message': {'chat': {'type': 'private', 'id': 42}, 'from': {'id': 42}, 'text': '/token 2'}}
    assert bot_reply(update, {7}, None, 'dhmtoken_bot', issuer=store.issue) is None
    _, code = bot_reply(update, {42}, None, 'dhmtoken_bot', issuer=store.issue)
    with ActivationHttp(store, 0) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            base = f'http://127.0.0.1:{server.server_port}'
            assert server.server_address[0] == '127.0.0.1'

            def transport(url, operation, payload):
                request = Request(f'{base}/v1/{operation}', json.dumps(payload).encode(),
                                  {'Content-Type': 'application/json'})
                try:
                    with urlopen(request, timeout=2) as response:
                        return json.load(response)
                except HTTPError as exc:
                    with exc:
                        assert exc.code == HTTPStatus.FORBIDDEN
                        raise ActivationRejected(json.load(exc)['error']) from None

            _, state = redeem(base, authority, client, code, request=transport)
            assert renew(base, authority, client, state['license'], request=transport)[1]['license'] == state['license']
            update['message']['text'] = f'/revoke {code}'
            assert bot_reply(update, {42}, None, 'dhmtoken_bot', revoke=store.revoke)[1] == 'Лицензия отозвана.'
            with pytest.raises(ActivationRejected):
                renew(base, authority, client, state['license'], request=transport)
        finally:
            server.shutdown()
            thread.join()


def test_saved_lease_keeps_working_offline_after_restart(tmp_path, monkeypatch):
    from PySide6.QtCore import QSettings
    from observer_assist import activation_ui

    monkeypatch.setattr(activation_ui.device_key, 'seal', lambda value: 'protected/' + value)
    monkeypatch.setattr(activation_ui.device_key, 'unseal', lambda value: value.removeprefix('protected/'))
    path = str(tmp_path / 'prefs.ini')
    settings = QSettings(path, QSettings.Format.IniFormat)
    issuer = secret()
    store = ActivationStore(tmp_path / 'licenses.db', issuer)
    config = {'activation': 'https://activation.example.com', 'licenseKey': public_key(issuer)}
    access = activation_ui.ActivationAccess(config, settings)
    assert not access.usable
    lease = store.redeem(store.issue(7), access.public)
    access.save((lease, check_lease(lease, config['licenseKey'], access.public)))
    assert settings.value(activation_ui._KEY) != access.secret
    reopened = activation_ui.ActivationAccess(config, QSettings(path, QSettings.Format.IniFormat))
    assert reopened.usable and reopened.public == access.public
    reopened.revoke()
    assert not activation_ui.ActivationAccess(config, settings).usable


def test_online_release_needs_secure_activation_origin(tmp_path):
    from observer_assist.release_ui import release_config

    path = tmp_path / 'release.json'
    config = {'version': '0.4.0', 'licenseKey': public_key(secret()), 'updateKey': public_key(secret())}
    for invalid in ('', 'http://example.com', 'https://example.com/v1?bad=yes'):
        path.write_text(json.dumps({**config, 'activation': invalid}), encoding='utf-8')
        with pytest.raises(ValueError):
            release_config(path)
    path.write_text(json.dumps({**config, 'activation': 'https://activation.example.com/'}), encoding='utf-8')
    assert release_config(path)['activation'] == 'https://activation.example.com'
