import os
import socket
import time

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import pytest
from PySide6.QtCore import QEvent, QSettings, QThread
from PySide6.QtWidgets import QApplication

from observer_assist.hud_sync_panel import HudSyncPanel


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def wait_for(app, predicate, timeout=3):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        app.processEvents()
        if predicate():
            return True
        time.sleep(0.02)
    return False


def test_panel_requires_explicit_start_and_syncs_only_on_ui_thread(app, tmp_path):
    settings = QSettings(str(tmp_path / 'sync.ini'), QSettings.Format.IniFormat)
    source = {'name': 'Team A'}
    applied = []
    roles = []

    def snapshot():
        assert QThread.currentThread() == app.thread()
        return dict(source)

    def apply(value):
        assert QThread.currentThread() == app.thread()
        applied.append(value)

    main = HudSyncPanel(settings, snapshot, lambda _: pytest.fail('Main must not apply remote data'))
    slave = HudSyncPanel(settings, lambda: pytest.fail('Slave must not publish'), apply)
    slave.role_changed.connect(roles.append)
    try:
        assert main.role == slave.role == 'standalone'
        main.role_selector.setCurrentIndex(main.role_selector.findData('main'))
        main.main_address.setCurrentIndex(main.main_address.findText('127.0.0.1'))
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            main.port.setValue(sock.getsockname()[1])
        assert main.role == 'standalone'
        main.start_button.click()
        assert main.role == 'main'
        assert main.token.text()
        slave.role_selector.setCurrentIndex(slave.role_selector.findData('slave'))
        slave.slave_address.setText('127.0.0.1')
        slave.port.setValue(main.port.value())
        slave.token.setText(main.token.text())
        slave.start_button.click()
        assert slave.role == 'slave'
        assert wait_for(app, lambda: applied == [{'name': 'Team A'}]), slave.status.text()
        source['name'] = 'Team B'
        assert wait_for(app, lambda: applied[-1] == {'name': 'Team B'})
        slave.stop()
        assert slave.role == 'standalone'
        assert roles == ['slave', 'standalone']
        assert slave.token.text() == ''
    finally:
        slave.stop()
        main.stop()
        main.close()
        main.deleteLater()
        slave.close()
        slave.deleteLater()
        app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    assert not any('token' in key.lower() for key in settings.allKeys())


def test_slave_retries_connection_and_keeps_last_valid_snapshot(app, tmp_path):
    from observer_assist.hud_sync import HudSyncServer, SnapshotStore

    settings = QSettings(str(tmp_path / 'retry.ini'), QSettings.Format.IniFormat)
    store = SnapshotStore()
    store.publish({'name': 'first'})
    server = HudSyncServer('127.0.0.1', 0, store)
    server.start()
    applied = []

    def apply(value):
        if not isinstance(value.get('name'), str):
            raise ValueError('Wrong name')
        applied.append(value)

    slave = HudSyncPanel(settings, lambda: pytest.fail('Slave must not publish'), apply)
    try:
        slave.role_selector.setCurrentIndex(slave.role_selector.findData('slave'))
        slave.slave_address.setText('127.0.0.1')
        slave.port.setValue(server.port)
        slave.token.setText(server.token)
        slave.start_button.click()
        assert wait_for(app, lambda: applied == [{'name': 'first'}]), slave.status.text()
        server.stop()
        assert wait_for(app, lambda: 'недоступен' in slave.status.text())
        assert slave.role == 'slave'
        assert applied == [{'name': 'first'}]
        store.publish({'invalid': True})
        server.start()
        assert wait_for(app, lambda: 'отклонены' in slave.status.text()), slave.status.text()
        assert applied == [{'name': 'first'}]
        store.publish({'name': 'reconnected'})
        assert wait_for(app, lambda: applied[-1] == {'name': 'reconnected'}), slave.status.text()
    finally:
        slave.stop()
        slave.close()
        slave.deleteLater()
        app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        server.stop()
