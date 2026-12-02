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


def test_download_progress_counts_staged_bytes_and_verifies_before_return(tmp_path, monkeypatch):
    payload = b'12345678' * 180000
    release = release_update.Update('1.2.3', 'https://updates.example.com/app', len(payload), sha256(payload).hexdigest())
    directory = tmp_path / 'stage'
    directory.mkdir()
    monkeypatch.setattr(release_update, 'mkdtemp', lambda **kwargs: str(directory))
    updates = []
    installer = release_update.download_update(release, opener=lambda url: BytesIO(payload),
                                              progress=lambda *args: updates.append(args))
    assert updates == [
        ('download', 0, 1440000), ('download', 1048576, 1440000), ('download', 1440000, 1440000),
        ('verify', 0, 1440000), ('verify', 1048576, 1440000), ('verify', 1440000, 1440000),
    ]
    assert installer.read_bytes() == payload


def test_qt_update_progress_from_worker_preserves_responsiveness(monkeypatch):
    from threading import Thread
    from PySide6.QtWidgets import QApplication, QWidget
    from PySide6.QtTest import QTest
    from observer_assist.update_progress_qt import UpdateProgress
    monkeypatch.setenv('QT_QPA_PLATFORM', 'offscreen')
    app = QApplication.instance() or QApplication([])
    parent = QWidget()
    dialog = UpdateProgress(parent)
    dialog.begin('check')
    assert dialog.isVisible() and dialog.bar.maximum() == 0
    worker = Thread(target=lambda: dialog.changed.emit('download', 1024, 4096))
    worker.start()
    worker.join()
    QTest.qWait(20)
    assert dialog.bar.value() == 25 and '25%' in dialog.detail.text()
    assert '1024' in dialog.detail.text() and '4096' in dialog.detail.text()
    dialog.begin('launch')
    assert dialog.bar.maximum() == 0 and 'установщик' in dialog.label.text().lower()
    dialog.hide()


@pytest.mark.parametrize('product', ['dhm', 'dpm', 'dsm'])
def test_native_update_flow_checks_downloads_verifies_and_launches_on_worker(product, tmp_path, monkeypatch, keys):
    from threading import Event, get_ident
    from time import monotonic
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QApplication, QMessageBox, QWidget
    from PySide6.QtTest import QTest
    from observer_assist import companion_update_qt, release_ui

    monkeypatch.setenv('QT_QPA_PLATFORM', 'offscreen')
    app = QApplication.instance() or QApplication([])
    parent = QWidget()
    parent.settings = QSettings(str(tmp_path / 'settings.ini'), QSettings.Format.IniFormat)
    parent.show()
    module = release_ui if product == 'dhm' else companion_update_qt
    config = {'channel': 'https://updates.example.com/channel', 'updateKey': keys[1],
              'version': '1.0.0', 'product': product}
    if product == 'dhm':
        controls = module.ReleaseControls(config, None, parent)
        monkeypatch.setattr(module.steam, 'is_deadlock_running', lambda: False)
    else:
        monkeypatch.setattr(module, 'config_for', lambda _: config)
        if product == 'dsm':
            from stat_manager.stat_manager_ui import StatManagerWindow
            parent.close()
            parent = StatManagerWindow(tmp_path / 'stat-settings.json', start_workers=False)
            parent.show()
            controls = parent.updates
        else:
            controls = module.CompanionUpdates(product, parent.settings, parent)

    check_started, download_started, launch_started, proceed = Event(), Event(), Event(), Event()
    main_thread = get_ident()
    launched = []
    observed = []
    release = release_update.Update('1.0.1', 'https://updates.example.com/setup', 4, sha256(b'test').hexdigest(), product)
    monkeypatch.setattr(QMessageBox, 'question', lambda *args: QMessageBox.StandardButton.Yes)

    def check(*args, **kwargs):
        assert get_ident() != main_thread
        check_started.set()
        assert proceed.wait(5)
        proceed.clear()
        return release

    class Source(BytesIO):
        def read(self, size):
            if self.tell() == 0:
                download_started.set()
                assert proceed.wait(5)
                proceed.clear()
            return super().read(size)

    path = tmp_path / 'stage'
    path.mkdir()
    monkeypatch.setattr(release_update, 'mkdtemp', lambda **kwargs: str(path))
    download = release_update.download_update
    monkeypatch.setattr(module, 'available_update', check)
    monkeypatch.setattr(module, 'download_update', lambda rel, progress: download(
        rel, opener=lambda url: Source(b'test'), progress=progress))

    def launch(installer):
        assert get_ident() != main_thread
        launched.append(installer.read_bytes())
        launch_started.set()
        assert proceed.wait(5)

    monkeypatch.setattr(module, 'install_update', launch)
    controls.progress.changed.connect(lambda stage, done, total: observed.append((stage, done, total)))

    def until(check):
        deadline = monotonic() + 3
        while not check() and monotonic() < deadline:
            QTest.qWait(15)
        assert check()

    try:
        controls._check()
        for event, stage in [(check_started, 'check'), (download_started, 'download'), (launch_started, 'launch')]:
            until(event.is_set)
            assert controls.progress.isVisible()
            assert release_update.PROGRESS_STAGES[stage] in controls.progress.label.text()
            proceed.set()
        until(lambda: not parent.isVisible())
        assert ('verify', 4, 4) in observed and launched == [b'test']
    finally:
        proceed.set()
        parent.close()
        parent.deleteLater()
        app.processEvents()


def test_failed_digest_closes_download_progress_and_keeps_manager_open(tmp_path, monkeypatch):
    from time import monotonic
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QApplication, QMessageBox, QWidget
    from PySide6.QtTest import QTest
    from observer_assist import companion_update_qt

    monkeypatch.setenv('QT_QPA_PLATFORM', 'offscreen')
    app = QApplication.instance() or QApplication([])
    parent = QWidget()
    parent.show()
    settings = QSettings(str(tmp_path / 'settings.ini'), QSettings.Format.IniFormat)
    controls = companion_update_qt.CompanionUpdates('dpm', settings, parent)
    release = release_update.Update('2.8.14', 'https://updates.example.com/pov', 4, '0' * 64, 'dpm')
    path = tmp_path / 'stage'
    path.mkdir()
    warnings, launches = [], []
    monkeypatch.setattr(release_update, 'mkdtemp', lambda **kwargs: str(path))
    monkeypatch.setattr(companion_update_qt, 'download_update', lambda rel, progress: release_update.download_update(
        rel, opener=lambda url: BytesIO(b'fake'), progress=progress))
    monkeypatch.setattr(companion_update_qt, 'install_update', lambda installer: launches.append(installer))
    monkeypatch.setattr(QMessageBox, 'question', lambda *args: QMessageBox.StandardButton.Yes)
    monkeypatch.setattr(QMessageBox, 'warning', lambda parent, title, reason: warnings.append(reason))
    try:
        controls._offer(release)
        deadline = monotonic() + 3
        while not warnings and monotonic() < deadline:
            QTest.qWait(15)
        assert warnings and 'сумма' in warnings[0]
        assert not launches and not path.exists()
        assert controls.check.isEnabled() and parent.isVisible() and not controls.progress.isVisible()
    finally:
        parent.close()
        parent.deleteLater()
        app.processEvents()


def test_language_switch_updates_active_verification_without_resetting_progress(tmp_path, monkeypatch):
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QApplication, QWidget
    from observer_assist.i18n_qt import LanguageController
    from observer_assist.update_progress_qt import UpdateProgress
    monkeypatch.setenv('QT_QPA_PLATFORM', 'offscreen')
    app = QApplication.instance() or QApplication([])
    parent = QWidget()
    settings = QSettings(str(tmp_path / 'preferences.ini'), QSettings.Format.IniFormat)
    parent.language = LanguageController(parent, settings)
    dialog = UpdateProgress(parent)
    try:
        dialog.begin('verify', 4096)
        dialog.render('verify', 1024, 4096)
        parent.language.set_language('en')
        assert dialog.label.text() == 'Verifying size and checksum…'
        assert dialog.windowTitle() == 'Updates'
        assert dialog.bar.value() == 25
        parent.language.set_language('ru')
        assert dialog.label.text() == 'Проверяем размер и контрольную сумму…'
    finally:
        parent.close()
        parent.deleteLater()
        app.processEvents()
