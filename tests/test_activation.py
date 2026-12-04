from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from http import HTTPStatus
import json
import sqlite3
from threading import Thread
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from observer_assist.activation import (
    LEASE_SECONDS, ActivationRejected, check_lease, detach, prove, public_key, redeem, renew,
)
from observer_assist.activation_server import ActivationHttp, ActivationStore
from observer_assist.release_admin import bot_reply
from observer_assist.release_security import encode


def secret():
    return encode(Ed25519PrivateKey.generate().private_bytes_raw())


def test_windows_ctrl_v_with_a_cyrillic_key_pastes_in_qt_fields(monkeypatch):
    from PySide6.QtCore import QEvent, Qt
    from PySide6.QtGui import QKeyEvent
    from PySide6.QtWidgets import QApplication, QLineEdit, QTextEdit

    from observer_assist.windows_paste import WindowsPaste

    monkeypatch.setenv('QT_QPA_PLATFORM', 'offscreen')
    app = QApplication.instance() or QApplication([])
    filter_ = WindowsPaste(app)
    app.installEventFilter(filter_)
    try:
        app.clipboard().setText('value')
        for field, value in ((QLineEdit(), QLineEdit.text), (QTextEdit(), QTextEdit.toPlainText)):
            event = QKeyEvent(QEvent.Type.KeyPress, 0x041c, Qt.KeyboardModifier.ControlModifier,
                              0x2f, 0x56, 0, '\u043c')
            app.sendEvent(field, event)
            assert value(field) == 'value'
    finally:
        app.removeEventFilter(filter_)
        app.clipboard().clear()


def test_activation_code_can_be_extracted_from_a_bot_reply():
    from observer_assist.activation import extract_activation_code

    code = 'dhma1_' + 'a' * 32
    assert extract_activation_code(code) == code
    assert extract_activation_code(f'Код для клиента\n`{code}`\nМенеджеры — DHM, DPM') == code
    for text in ('', code + 'b', 'x' + code, code[:-1]):
        with pytest.raises(ValueError, match='Скопируйте код активации'):
            extract_activation_code(text)
    with pytest.raises(ValueError, match='один код'):
        extract_activation_code(code + '\ndhma1_' + 'b' * 32)


@pytest.mark.parametrize('product', ('dhm', 'dpm'))
def test_activation_dialog_pastes_clipboard_reply(product, monkeypatch):
    from types import SimpleNamespace

    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QLineEdit

    from observer_assist.activation_ui import ActivationDialog

    monkeypatch.setenv('QT_QPA_PLATFORM', 'offscreen')
    app = QApplication.instance() or QApplication([])
    code = 'dhma1_' + 'a' * 32
    submitted = []
    dialog = ActivationDialog(SimpleNamespace(product=product, record=None, redeem=submitted.append), None)
    monkeypatch.setattr(dialog, '_start', lambda call: call())
    try:
        dialog.show()
        reply = ('Данные подписки ' * 8) + f'\n{code}\nМенеджеры — DHM, DPM'
        app.clipboard().setText(reply)
        dialog.paste_button.click()
        assert dialog.code.text() == code and not submitted
        assert dialog.code.echoMode() == QLineEdit.EchoMode.Password
        dialog.code.clear()
        QTest.keyClick(dialog.code, Qt.Key.Key_V, Qt.KeyboardModifier.ControlModifier)
        dialog.activate_button.click()
        assert submitted == [code]
    finally:
        app.clipboard().clear()
        dialog.close()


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
    update = {'message': {'chat': {'type': 'private', 'id': 42}, 'from': {'id': 42}, 'text': '/token 2 Иван Петров'}}
    assert bot_reply(update, {7}, None, 'dhmtoken_bot', issuer=store.issue_details) is None
    _, reply = bot_reply(update, {42}, None, 'dhmtoken_bot', issuer=store.issue_details)
    code = reply.splitlines()[0]
    assert 'Иван Петров' in reply and '2 дн. с первой активации' in reply and 'МСК' in reply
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
            second = secret()
            assert state['license'] in reply
            assert detach(base, client, state['license'], request=transport)
            _, moved = redeem(base, authority, second, code, request=transport)
            assert moved['expires'] == state['expires']
            assert detach(base, client, state['license'], request=transport), 'retry leaves the new binding intact'
            assert renew(base, authority, second, state['license'], request=transport)[1]['license'] == state['license']
            update['message']['text'] = f'/revoke {state["license"]}'
            assert bot_reply(update, {42}, None, 'dhmtoken_bot', revoke=store.revoke)[1] == 'Лицензия отозвана.'
            with pytest.raises(ActivationRejected):
                renew(base, authority, second, state['license'], request=transport)
        finally:
            server.shutdown()
            thread.join()


def test_detach_keeps_original_deadline_after_the_first_activation_window(tmp_path):
    from observer_assist.activation import prove_detach

    now = [1_800_000_000]
    issuer, old, new = secret(), secret(), secret()
    old_key, new_key = public_key(old), public_key(new)
    store = ActivationStore(tmp_path / 'licenses.db', issuer, clock=lambda: now[0])
    issue = store.issue_details(30, '@recipient')
    with closing(store._connect()) as db:
        assert db.execute('SELECT recipient FROM license WHERE id=?', (issue.id,)).fetchone()[0] == '@recipient'
    state = check_lease(store.redeem(issue.code, old_key), public_key(issuer), old_key, now=now[0])
    now[0] += 10 * 86400
    nonce = store.detach_challenge(issue.id, old_key)
    with pytest.raises(ValueError, match='владение'):
        store.detach(issue.id, nonce, prove(old, issue.id, nonce))
    with pytest.raises(ValueError, match='владение'):
        store.detach(issue.id, nonce, prove_detach(new, issue.id, nonce))
    assert store.detach(issue.id, nonce, prove_detach(old, issue.id, nonce))
    with pytest.raises(ActivationRejected):
        store.challenge(issue.id, old_key)
    moved = check_lease(store.redeem(issue.code, new_key), public_key(issuer), new_key, now=now[0])
    assert moved['expires'] == state['expires']
    assert store.detach(issue.id, nonce, prove_detach(old, issue.id, nonce))
    assert store.challenge(issue.id, new_key)
    with pytest.raises(ActivationRejected, match='другом ПК'):
        store.redeem(issue.code, old_key)


def test_upgrades_existing_license_database_without_changing_bindings(tmp_path):
    from hashlib import sha256

    database, issuer, installation = tmp_path / 'previous.db', secret(), secret()
    now = 1_800_000_000
    code = 'dhma1_' + 'a' * 32
    license_id = '1' * 32
    with closing(sqlite3.connect(database)) as db, db:
        db.execute('CREATE TABLE license (id TEXT PRIMARY KEY, code_hash TEXT NOT NULL UNIQUE, days INTEGER NOT NULL, '
                   'usable_until INTEGER NOT NULL, device TEXT, expires INTEGER, revoked INTEGER NOT NULL DEFAULT 0)')
        db.execute('INSERT INTO license VALUES (?, ?, ?, ?, ?, ?, 0)',
                   (license_id, sha256(code.encode()).hexdigest(), 30, now, public_key(installation), now + 500))
    store = ActivationStore(database, issuer, clock=lambda: now)
    lease = store.redeem(code, public_key(installation))
    assert check_lease(lease, public_key(issuer), public_key(installation), now=now)['expires'] == now + 500
    with pytest.raises(ActivationRejected, match='другом ПК'):
        store.redeem(code, public_key(secret()))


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


def test_manager_only_clears_its_lease_after_confirmed_detachment(monkeypatch):
    from types import SimpleNamespace
    from PySide6.QtWidgets import QApplication, QMessageBox, QWidget
    from observer_assist.release_ui import ReleaseControls

    monkeypatch.setenv('QT_QPA_PLATFORM', 'offscreen')
    application = QApplication.instance() or QApplication([])
    assert application is not None
    actions = []

    class Window(QWidget):
        def close(self):
            actions.append('close')
            return True

    window = Window()
    activation = SimpleNamespace(revoke=lambda: actions.append('clear saved lease'))
    monkeypatch.setattr(QMessageBox, 'warning', lambda *args: actions.append('warning'))
    monkeypatch.setattr(QMessageBox, 'information', lambda *args: actions.append('notice'))
    controls = ReleaseControls({'version': '0.4.1'}, 99999, window, activation)
    controls._detaching = True
    controls._detach_results.put(OSError('offline'))
    controls._finish_detach()
    assert actions == ['warning']
    assert controls.detach_action.isEnabled()
    controls._detaching = True
    controls._detach_results.put(None)
    controls._finish_detach()
    assert actions == ['warning', 'clear saved lease', 'notice', 'close']
    assert controls.expiry == 0
    controls.deleteLater()
    window.deleteLater()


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


def test_product_bundle_enforces_entitlements_and_shares_original_expiry(tmp_path):
    now = [1_800_000_000]
    key = secret()
    store = ActivationStore(tmp_path / 'products.db', key, clock=lambda: now[0])
    bundle = store.issue_details(30, 'Subscriber', products=('dhm', 'dsm'))
    hud, stats = secret(), secret()
    with pytest.raises(ActivationRejected, match='недоступен'):
        store.redeem(bundle.code, public_key(secret()), product='dpm')
    hud_lease = store.redeem(bundle.code, public_key(hud))
    hud_record = check_lease(hud_lease, public_key(key), public_key(hud), now=now[0])
    now[0] += 8 * 86400  # The original first-use deadline also applies to the other product.
    stat_lease = store.redeem(bundle.code, public_key(stats), product='dsm')
    stat_record = check_lease(stat_lease, public_key(key), public_key(stats), now=now[0], product='dsm')
    assert stat_record['expires'] == hud_record['expires']
    with pytest.raises(ValueError):
        check_lease(stat_lease, public_key(key), public_key(stats), now=now[0])
    with pytest.raises(ActivationRejected, match='другом ПК'):
        store.redeem(bundle.code, public_key(secret()), product='dsm')
    assert store.revoke(bundle.id)
    with pytest.raises(ActivationRejected):
        store.challenge(stat_record['license'], public_key(stats))
    with pytest.raises(ActivationRejected):
        store.challenge(hud_record['license'], public_key(hud))


def test_perpetual_master_activates_all_apps_and_remains_revocable(tmp_path):
    now = [1_800_000_000]
    key = secret()
    store = ActivationStore(tmp_path / 'products.db', key, clock=lambda: now[0])
    master = store.issue_master('Owner')
    now[0] += 365 * 50 * 86400
    records = []
    for product in ('dhm', 'dpm', 'dsm', 'dpm'):
        device = public_key(secret())
        lease = store.redeem(master.code, device, product=product)
        records.append((device, check_lease(lease, public_key(key), device, now=now[0], product=product)))
    assert all(record['master'] and record['until'] == now[0] + LEASE_SECONDS for _, record in records)
    assert store.revoke(master.code)
    for device, record in records:
        with pytest.raises(ActivationRejected):
            store.challenge(record['license'], device)


def test_companion_protocol_round_trip_interoperates_with_legacy_hud(tmp_path):
    issuer, installation = secret(), secret()
    store = ActivationStore(tmp_path / 'products.db', issuer)
    event = {'message': {'chat': {'type': 'private', 'id': 42}, 'from': {'id': 42},
                         'text': '/token 7 --apps=dhm+dsm Subscriber'}}
    _, reply = bot_reply(event, {42}, None, 'bot', issuer=store.issue_details)
    code = reply.splitlines()[0]
    assert 'DHM, DSM' in reply
    with ActivationHttp(store, 0) as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            base = f'http://127.0.0.1:{server.server_port}'

            def transport(url, operation, payload):
                req = Request(f'{url}/v1/{operation}', json.dumps(payload).encode(),
                              {'Content-Type': 'application/json'})
                try:
                    with urlopen(req, timeout=2) as response:
                        return json.load(response)
                except HTTPError as error:
                    with error:
                        raise ActivationRejected(json.load(error)['error']) from None

            for product in ('dhm', 'dsm'):
                _, record = redeem(base, public_key(issuer), installation, code, product=product, request=transport)
                _, updated = renew(base, public_key(issuer), installation, record['license'],
                                   product=product, request=transport)
                assert updated['product'] == product
            with pytest.raises(ActivationRejected, match='недоступен'):
                redeem(base, public_key(issuer), installation, code, product='dpm', request=transport)
        finally:
            server.shutdown()
            worker.join()


@pytest.mark.parametrize(('command', 'expected_products', 'expected_recipient'), [
    ('/token 15 dhm', ('dhm',), ''),
    ('/token 18 dhm\tDPM dsm', ('dhm', 'dpm', 'dsm'), ''),
    ('/token 18 dsm dpm -- Test Recipient', ('dpm', 'dsm'), 'Test Recipient'),
    ('/token 18 dhm dpn', None, ''),
])
def test_bot_accepts_standalone_product_abbreviations(command, expected_products, expected_recipient):
    calls = []

    def issue(days, recipient, *, products=('dhm',)):
        from observer_assist.release_admin import IssuedLicense

        calls.append((days, products, recipient))
        return IssuedLicense('fixture-code', 'fixture-id', days, recipient, 1_800_000_000, products)

    update = {'message': {'chat': {'type': 'private', 'id': 42}, 'from': {'id': 42}, 'text': command}}
    _, reply = bot_reply(update, {42}, None, 'bot', issuer=issue)

    if expected_products is None:
        assert calls == []
        assert 'Укажите приложения' in reply
    else:
        assert calls == [(int(command.split()[1]), expected_products, expected_recipient)]
        assert 'Менеджеры — ' + ', '.join(product.upper() for product in expected_products) in reply


@pytest.mark.parametrize(('user', 'chat_type', 'chat_id', 'expected'), [
    (42, 'private', 42, True),
    (7, 'private', 7, False),
    (42, 'group', 42, False),
    (42, 'private', 7, False),
])
def test_only_the_owner_can_request_the_master_token(user, chat_type, chat_id, expected):
    calls = []

    def master_token():
        calls.append(True)
        return 'master-fixture'

    event = {'message': {'chat': {'type': chat_type, 'id': chat_id}, 'from': {'id': user},
                         'text': '/token master'}}
    result = bot_reply(event, {42, 7}, None, 'bot', master_owner=42, master_token=master_token)
    if expected:
        assert result[0] == 42
        assert result[1].splitlines()[0] == 'master-fixture'
        assert calls == [True]
    else:
        assert result is None
        assert calls == []


def test_bot_master_lookup_returns_only_the_active_owner_token(tmp_path):
    store = ActivationStore(tmp_path / 'products.db', secret())
    token_file = tmp_path / 'master.txt'
    master = store.issue_master('Owner')
    normal = store.issue(3)
    assert store.active_master_token(token_file) is None
    token_file.write_text(normal, encoding='ascii')
    assert store.active_master_token(token_file) is None
    token_file.write_text(master.code + '\n', encoding='ascii')
    assert store.active_master_token(token_file) == master.code
    assert store.revoke(master.id)
    assert store.active_master_token(token_file) is None


def test_windows_ctrl_c_cyrillic_copies_readonly_url(monkeypatch):
    from PySide6.QtCore import QEvent, Qt
    from PySide6.QtGui import QKeyEvent
    from PySide6.QtWidgets import QApplication, QLineEdit
    from observer_assist.windows_paste import WindowsPaste
    monkeypatch.setenv('QT_QPA_PLATFORM','offscreen')
    app=QApplication.instance() or QApplication([])
    handler=WindowsPaste(app)
    field=QLineEdit('http://example.invalid/test')
    field.setReadOnly(True)
    field.selectAll()
    event=QKeyEvent(QEvent.Type.KeyPress,0x0421,Qt.KeyboardModifier.ControlModifier,0x2e,0x43,0,'с')
    assert handler.eventFilter(field,event)
    assert app.clipboard().text()==field.text()
