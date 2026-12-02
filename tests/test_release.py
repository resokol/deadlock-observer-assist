from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from observer_assist import release_update
from observer_assist.release_admin import bot_reply
from observer_assist.release_security import UPDATE, check_license, encode, issue_license, signed_record


@pytest.fixture
def keys():
    key = Ed25519PrivateKey.generate()
    return encode(key.private_bytes_raw()), encode(key.public_key().public_bytes_raw())


def test_signed_license_expires_and_rejects_tampering(keys):
    private, public = keys
    now = 1_800_000_000
    token = issue_license(2, private, now=now)
    assert check_license(token, public, now=now) == now + 2 * 86400
    with pytest.raises(ValueError, match='истёк'):
        check_license(token, public, now=now + 2 * 86400)
    with pytest.raises(ValueError):
        check_license(token[:12] + '!' + token[13:], public, now=now)
    with pytest.raises(ValueError):
        check_license(token, encode(Ed25519PrivateKey.generate().public_key().public_bytes_raw()), now=now)


def test_bot_issues_only_to_an_allowed_admin_in_private(keys):
    private, public = keys
    update = {'message': {'chat': {'type': 'private', 'id': 42}, 'from': {'id': 42}, 'text': '/token 3'}}
    assert bot_reply(update, {7}, private, 'dhmtoken_bot') is None
    chat, reply = bot_reply(update, {42}, private, 'dhmtoken_bot')
    assert chat == 42 and check_license(reply.splitlines()[0], public) > 0
    update['message']['text'] = '/token 0'
    assert 'от 1' in bot_reply(update, {42}, private, 'dhmtoken_bot')[1]
    update['message']['chat']['type'] = 'group'
    assert bot_reply(update, {42}, private, 'dhmtoken_bot') is None


def test_update_checks_new_version_signature_and_binary(keys, tmp_path, monkeypatch):
    private, public = keys
    payload = b'installer'
    channel = 'https://updates.example.com/channel.txt'
    release = {'version': '0.4.0', 'url': 'https://updates.example.com/setup.exe',
               'size': len(payload), 'sha256': sha256(payload).hexdigest()}
    content = signed_record(UPDATE, release, private).encode('ascii')
    open_feed = lambda url: BytesIO(content)
    result = release_update.available_update(channel, public, '0.3.0', opener=open_feed)
    assert result.version == '0.4.0'
    assert release_update.available_update(channel, public, '0.4.0', opener=open_feed) is None
    with pytest.raises(ValueError):
        release_update.available_update(channel, public, '0.3.0', opener=lambda url: BytesIO(content[:-2]))

    clean_stage = tmp_path / 'failed'
    clean_stage.mkdir()
    monkeypatch.setattr(release_update, 'mkdtemp', lambda **kwargs: str(clean_stage))
    with pytest.raises(ValueError, match='сумма'):
        release_update.download_update(result, opener=lambda url: BytesIO(b'x' * len(payload)))
    assert not clean_stage.exists()
    good_stage = tmp_path / 'download'
    good_stage.mkdir()
    monkeypatch.setattr(release_update, 'mkdtemp', lambda **kwargs: str(good_stage))
    assert release_update.download_update(result, opener=lambda url: BytesIO(payload)).read_bytes() == payload
    assert set(path.suffix for path in Path(good_stage).iterdir()) == {'.exe'}


def test_https_redirect_validation():
    redirect = release_update._HTTPSRedirects()
    with pytest.raises(ValueError, match='HTTPS'):
        redirect.redirect_request(None, None, 302, 'Redirect', {}, 'http://updates.example.com/setup.exe')


def test_startup_without_an_update_channel(tmp_path, keys):
    from observer_assist.release_ui import release_config

    path = tmp_path / 'release-config.json'
    config = {'version': '0.3.1', 'licenseKey': keys[1],
              'updateKey': encode(Ed25519PrivateKey.generate().public_key().public_bytes_raw())}
    path.write_text(json.dumps(config), encoding='utf-8')
    assert release_config(path)['channel'] == ''
    for channel in ('', None, '   '):
        path.write_text(json.dumps({**config, 'channel': channel}), encoding='utf-8')
        assert release_config(path)['channel'] == ''
    path.write_text(json.dumps({**config, 'channel': 'http://updates.example.com'}), encoding='utf-8')
    with pytest.raises(ValueError, match='HTTPS'):
        release_config(path)


def test_offline_dialog_explains_telegram_code_format(tmp_path, keys, monkeypatch):
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QApplication
    from observer_assist.release_ui import LicenseDialog, TOKEN_SETTING

    monkeypatch.setenv('QT_QPA_PLATFORM', 'offscreen')
    app = QApplication.instance() or QApplication([])
    settings = QSettings(str(tmp_path / 'profile.ini'), QSettings.Format.IniFormat)
    dialog = LicenseDialog({'licenseKey': keys[1]}, settings)
    dialog.token.setText('dhma1_' + 'a' * 32)
    dialog._activate()
    assert 'серверной активацией' in dialog.status.text()
    assert 'dhm1.' in dialog.status.text()
    assert not settings.contains(TOKEN_SETTING)


def test_update_runs_in_place_with_progress_only(tmp_path, monkeypatch):
    import subprocess
    import sys

    from observer_assist.release_update import install_update

    application = tmp_path / 'Installed Managers' / 'DeadlockPOVManager.exe'
    installer = tmp_path / 'Download' / 'Deadlock-POV-Manager-Setup-2.8.13.exe'
    launches = []
    monkeypatch.setattr(sys, 'platform', 'win32')
    monkeypatch.setattr(sys, 'frozen', True, raising=False)
    monkeypatch.setattr(sys, 'executable', str(application))
    monkeypatch.setattr(subprocess, 'Popen', lambda args, **kwargs: launches.append((args, kwargs)))

    install_update(installer)

    command, options = launches[0]
    assert command[0] == str(installer)
    assert set(command[1:]) == {'/SP-', '/SILENT', '/CLOSEAPPLICATIONS', '/NORESTART',
                               '/DEADLOCKUPDATE=1', f'/DIR={application.parent}'}
    assert options == {'cwd': installer.parent, 'close_fds': True}


def test_update_channels_cannot_cross_install_products(keys):
    private, public = keys
    record = {'version': '2.9.0', 'url': 'https://updates.example.com/pov.exe',
              'size': 1, 'sha256': '0' * 64, 'product': 'dpm'}
    feed = lambda url: BytesIO(signed_record(UPDATE, record, private).encode('ascii'))
    release = release_update.available_update(record['url'], public, '2.8.5', product='dpm', opener=feed)
    assert release.product == 'dpm'
    for product in ('dhm', 'dsm'):
        with pytest.raises(ValueError, match='другого приложения'):
            release_update.available_update(record['url'], public, '0.4.2', product=product, opener=feed)


def test_hud_without_activation_keeps_updates_and_disables_license_timer(tmp_path, monkeypatch, keys):
    from PySide6.QtWidgets import QApplication, QWidget
    from observer_assist.release_ui import ReleaseControls, release_config

    monkeypatch.setenv('QT_QPA_PLATFORM', 'offscreen')
    app = QApplication.instance() or QApplication([])
    _, update_key = keys
    license_key = encode(Ed25519PrivateKey.generate().public_key().public_bytes_raw())
    path = tmp_path / 'release.json'
    path.write_text(json.dumps({'version': '0.4.7', 'updateKey': update_key, 'licenseKey': license_key,
                                'channel': '', 'activationRequired': False}), encoding='utf-8')
    release = release_config(path)
    parent = QWidget()
    controls = ReleaseControls(release, None, parent)
    assert not controls._watch.isActive()
    assert controls.check_action in controls.menu().actions()
    assert 'Лицензия…' not in [action.text() for action in controls.menu().actions()]


def test_official_channel_freshness_preserves_query_and_signature(keys, monkeypatch):
    from urllib.parse import urlsplit, parse_qs
    private, public = keys
    body = {'version':'0.4.17', 'url':'https://github.com/resokol/deadlock-hud-manager-releases/releases/download/v0.4.17/Setup.exe',
            'size':3, 'sha256':sha256(b'abc').hexdigest()}
    manifest = signed_record(UPDATE, body, private).encode('ascii')
    requests = []
    class FakeOpener:
        def open(self, request, timeout):
            requests.append(request.full_url)
            return BytesIO(manifest)
    monkeypatch.setattr(release_update, 'build_opener', lambda *args: FakeOpener())
    channel = 'https://github.com/resokol/deadlock-hud-manager-releases/releases/download/dhm-channel/channel.txt?v=0.4.16'
    assert release_update.available_update(channel, public, '0.4.16').version == '0.4.17'
    assert release_update.available_update(channel, public, '0.4.16').version == '0.4.17'
    assert requests[0] != requests[1]
    assert all(parse_qs(urlsplit(url).query)['v'] == ['0.4.16'] for url in requests)
