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
        assert slave.token.text() == main.token.text()
    finally:
        slave.stop()
        main.stop()
        main.close()
        main.deleteLater()
        slave.close()
        slave.deleteLater()
        app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    assert settings.value('hudSync/mainToken')
    assert settings.value('hudSync/slaveToken') == settings.value('hudSync/mainToken')


@pytest.mark.parametrize('language', ['ru', 'en'])
def test_slave_retries_connection_and_keeps_last_valid_snapshot(app, tmp_path, language):
    from PySide6.QtWidgets import QWidget
    from observer_assist.hud_sync import HudSyncServer, SnapshotStore
    from observer_assist.i18n_qt import LanguageController

    settings = QSettings(str(tmp_path / 'retry.ini'), QSettings.Format.IniFormat)
    settings.setValue('language', language)
    window = QWidget()
    store = SnapshotStore()
    store.publish({'name': 'first'})
    server = HudSyncServer('127.0.0.1', 0, store)
    server.start()
    applied = []

    def apply(value):
        if not isinstance(value.get('name'), str):
            raise ValueError('Wrong name')
        applied.append(value)

    slave = HudSyncPanel(settings, lambda: pytest.fail('Slave must not publish'), apply, window)
    window.language = LanguageController(window, settings, show_selector=False)
    connected = 'Secondary connected to primary' if language == 'en' else 'Slave подключён к Main'
    unavailable = 'primary unavailable' if language == 'en' else 'недоступен'
    rejected = 'data rejected' if language == 'en' else 'отклонены'
    try:
        slave.role_selector.setCurrentIndex(slave.role_selector.findData('slave'))
        slave.slave_address.setText('127.0.0.1')
        slave.port.setValue(server.port)
        slave.token.setText(server.token)
        slave.start_button.click()
        assert wait_for(app, lambda: applied == [{'name': 'first'}]), slave.status.text()
        assert connected in slave.status.text()
        # The unchanged snapshot (HTTP 304) must also render directly in the current language.
        window.language.retranslate()
        slave._poll()
        assert wait_for(app, lambda: slave._reply is None)
        assert connected in slave.status.text()
        server.stop()
        assert wait_for(app, lambda: unavailable in slave.status.text())
        assert slave.role == 'slave'
        assert applied == [{'name': 'first'}]
        store.publish({'invalid': True})
        server.start()
        assert wait_for(app, lambda: rejected in slave.status.text()), slave.status.text()
        assert applied == [{'name': 'first'}]
        store.publish({'name': 'reconnected'})
        assert wait_for(app, lambda: applied[-1] == {'name': 'reconnected'}), slave.status.text()
        assert connected in slave.status.text()
    finally:
        slave.stop()
        window.close()
        window.deleteLater()
        app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        server.stop()


def test_result_endpoint_requires_extra_main_opt_in(app, tmp_path):
    from observer_assist.tournament_result_sync import ResultClient, TournamentResultService
    from observer_assist.tournaments import TournamentStore
    from observer_assist.hud_sync import fetch_snapshot

    settings = QSettings(str(tmp_path / 'result.ini'), QSettings.Format.IniFormat)
    store = TournamentStore(tmp_path / 'cup.sqlite')
    tid = store.create('Cup')
    a = store.add_team(tid, 'Alpha')
    b = store.add_team(tid, 'Beta')
    service = TournamentResultService(store, lambda: None)
    service.set_context(store.get(tid), a, b, '123')
    main = HudSyncPanel(settings, lambda: {'state': 'view'}, lambda _: None, result_service=service)
    try:
        main.role_selector.setCurrentIndex(main.role_selector.findData('main'))
        main.main_address.setCurrentIndex(main.main_address.findText('127.0.0.1'))
        with socket.socket() as sock:
            sock.bind(('127.0.0.1', 0))
            main.port.setValue(sock.getsockname()[1])
        main.start_button.click()
        assert main.role == 'main'
        assert not main.results_enabled.isChecked() and main.result_token.text()
        assert fetch_snapshot('127.0.0.1', main.port.value(), main.token.text()).snapshot == {'state': 'view'}
        with pytest.raises(ValueError):
            ResultClient('127.0.0.1', main.port.value(), main.token.text()).context()
        main.results_enabled.setChecked(True)
        token = main.result_token.text()
        result = ResultClient('127.0.0.1', main.port.value(), token)
        assert result.context()['matchId'] == '123'
        main.results_enabled.setChecked(False)
        with pytest.raises(ValueError):
            result.context()
        assert main.result_token.text() == token
        main.results_enabled.setChecked(True)
        assert main.result_token.text() == token
        assert result.context()['matchId'] == '123'
    finally:
        main.stop()
        main.close()
        main.deleteLater()
        app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        store.close()


def test_confirmed_dsm_result_refreshes_authority_then_peer_without_writing_peer(app, tmp_path):
    from observer_assist.tournament_panel import TournamentPanel
    from observer_assist.tournaments import TournamentStore
    from observer_assist.tournament_result_sync import ResultClient, PendingResult

    authority = TournamentStore(tmp_path / 'authority.sqlite')
    follower = TournamentStore(tmp_path / 'follower.sqlite')
    tid = authority.create('Cup')
    left, right = authority.add_team(tid, 'Alpha'), authority.add_team(tid, 'Beta')
    authority.add_player(tid, left, 'Ada', '1')
    authority.add_player(tid, right, 'Ben')
    frame = {'matchId': '101', 'gameClock': '25:00', 'teams': [
        {'side': 2, 'players': [{'name': 'Ada', '_accountId': 1, 'heroId': 11, 'heroDamage': 1000}]},
        {'side': 3, 'players': [{'name': 'Ben', 'heroId': 22, 'heroDamage': 3000}]},
    ]}
    a_settings = QSettings(str(tmp_path / 'authority.ini'), QSettings.Format.IniFormat)
    b_settings = QSettings(str(tmp_path / 'follower.ini'), QSettings.Format.IniFormat)
    a_settings.setValue('tournament/active', tid)
    a_settings.setValue('tournament/amber', left)
    a_settings.setValue('tournament/sapphire', right)
    a_panel = TournamentPanel(authority, a_settings, lambda: frame)
    b_panel = TournamentPanel(follower, b_settings, lambda: None)
    main = HudSyncPanel(a_settings, a_panel.shared_state, lambda _: None, result_service=a_panel.result_service)
    slave = HudSyncPanel(b_settings, lambda: {}, b_panel.apply_shared)
    slave.role_changed.connect(lambda role: b_panel.set_slave(role == 'slave'))
    try:
        main.role_selector.setCurrentIndex(main.role_selector.findData('main'))
        main.main_address.setCurrentIndex(main.main_address.findText('127.0.0.1'))
        with socket.socket() as sock:
            sock.bind(('127.0.0.1', 0))
            main.port.setValue(sock.getsockname()[1])
        main.start_button.click()
        main.results_enabled.setChecked(True)
        slave.role_selector.setCurrentIndex(slave.role_selector.findData('slave'))
        slave.slave_address.setText('127.0.0.1')
        slave.port.setValue(main.port.value())
        slave.token.setText(main.token.text())
        slave.start_button.click()
        assert wait_for(app, lambda: b_panel.history.data is not None)
        client = ResultClient('127.0.0.1', main.port.value(), main.result_token.text())
        pending = PendingResult(tmp_path / 'pending.json')
        request = pending.prepare(client.address, client.port, client.context(), 3, frame)
        pending.acknowledge(client.submit(request))
        assert wait_for(app, lambda: len(a_panel.history.data['matches']) == 1)
        assert wait_for(app, lambda: len(b_panel.history.data['matches']) == 1)
        assert b_panel.history.data['matches'][0]['winner'] == 3
        # Edits keep IDs and the old acknowledged result intact on both hosts.
        from PySide6.QtGui import QImage, QColor
        from observer_assist.tournament_panel import read_team_logo
        image = QImage(100, 50, QImage.Format.Format_RGB32)
        image.fill(QColor('#14b8a6'))
        path = tmp_path / 'logo.png'
        assert image.save(str(path))
        logo = read_team_logo(path)
        player_id = authority.get(tid)['teams'][0]['players'][0]['id']
        authority.rename_team(tid, left, 'New Alpha')
        authority.set_player_nickname(tid, left, player_id, 'On-air Ada')
        authority.set_team_logo(tid, left, logo)
        a_panel._refresh_local()
        assert wait_for(app, lambda: b_panel.history.team_name(2) == 'New Alpha'
                        and b_panel.history.team_logo(2) == logo)
        assert b_panel.history.player_display_name(2, frame['teams'][0]['players'][0]) == 'On-air Ada'
        assert b_panel.history.data['matches'][0]['winner'] == 3
        assert client.submit(request) == authority.confirmed_receipt(request)
        assert follower.list() == []
    finally:
        slave.stop()
        main.stop()
        a_panel.stop()
        b_panel.stop()
        for panel in (slave, main, a_panel, b_panel):
            panel.close()
            panel.deleteLater()
        app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        authority.close()
        follower.close()


def test_primary_status_stays_in_selected_language_on_every_poll(app, tmp_path):
    from PySide6.QtWidgets import QWidget
    from observer_assist.i18n_qt import LanguageController

    settings = QSettings(str(tmp_path / 'language.ini'), QSettings.Format.IniFormat)
    settings.setValue('language', 'en')
    window = QWidget()
    fail = False
    publications = []

    def snapshot():
        if fail:
            raise ValueError('invalid snapshot')
        publications.append(True)
        return {'name': 'Team'}

    main = HudSyncPanel(settings, snapshot, lambda _: None, window)
    window.language = LanguageController(window, settings, show_selector=False)
    try:
        main.role_selector.setCurrentIndex(main.role_selector.findData('main'))
        main.main_address.setCurrentIndex(main.main_address.findText('127.0.0.1'))
        with socket.socket() as sock:
            sock.bind(('127.0.0.1', 0))
            main.port.setValue(sock.getsockname()[1])
        main.start_button.click()
        address = f'127.0.0.1:{main.port.value()}'
        english = f'Primary running: {address}. Share the code with the secondary computer.'
        russian = f'Main работает: {address}. Передайте код Slave.'
        assert main.role == 'main'
        assert main.status.text() == english
        for _ in range(4):
            window.language.retranslate()
            main._tick()
            assert main.status.text() == english
        assert len(publications) == 5
        fail = True
        main._tick()
        assert main.status.text() == 'Primary: update failed. Sending the last valid snapshot.'
        fail = False
        main._tick()
        assert main.status.text() == english
        window.language.set_language('ru')
        assert main.status.text() == russian
        main._tick()
        assert main.status.text() == russian
        window.language.set_language('en')
        assert main.status.text() == english
        main._tick()
        assert main.status.text() == english
        main.stop_button.click()
        assert main.status.text() == 'Sync is off.'
    finally:
        main.stop()
        window.close()
        window.deleteLater()
        app.sendPostedEvents(None, QEvent.Type.DeferredDelete)



def test_main_pairing_codes_are_persistent_and_rotate_only_through_update(app, tmp_path):
    from observer_assist.hud_sync import fetch_snapshot, SyncError

    path = str(tmp_path / 'persistent.ini')
    settings = QSettings(path, QSettings.Format.IniFormat)
    settings.setValue('hudSync/mainToken', 'persist-read-test')
    settings.setValue('hudSync/resultToken', 'persist-write-test')
    panel = HudSyncPanel(settings, lambda: {'state': 'view'}, lambda _: None, result_service=object())
    try:
        panel.role_selector.setCurrentIndex(panel.role_selector.findData('main'))
        panel.main_address.setCurrentIndex(panel.main_address.findText('127.0.0.1'))
        read_code, write_code = panel.token.text(), panel.result_token.text()
        assert read_code.isascii() and read_code.isdecimal() and len(read_code) == 6
        assert write_code.isascii() and write_code.isdecimal() and len(write_code) == 6
        assert read_code != write_code
        assert settings.value('hudSync/mainToken') == read_code
        assert settings.value('hudSync/resultToken') == write_code
        panel.resize(600, 500)
        panel.show()
        app.processEvents()
        assert panel.width() == 600
        assert panel.token.width() >= 120 and panel.result_token.width() >= 120
        assert panel.token_copy.isVisible() and panel.result_token_update.isVisible()
        panel.token_copy.click()
        assert app.clipboard().text() == panel.token.text()
        assert panel.token.text() not in panel.status.text()
        panel.result_token_copy.click()
        assert app.clipboard().text() == panel.result_token.text()
        assert panel.result_token.text() not in panel.status.text()
        with socket.socket() as sock:
            sock.bind(('127.0.0.1', 0))
            port = sock.getsockname()[1]
        panel.port.setValue(port)
        panel.start_button.click()
        assert fetch_snapshot('127.0.0.1', port, read_code).snapshot == {'state': 'view'}
        assert not panel.token_update.isEnabled()
        panel.stop()
        assert panel.token.text() == read_code
        panel.token_update.click()
        new_read = panel.token.text()
        assert new_read != read_code and new_read != write_code
        assert panel.result_token.text() == write_code
        assert settings.value('hudSync/mainToken') == new_read
        panel.start_button.click()
        with pytest.raises(SyncError):
            fetch_snapshot('127.0.0.1', port, read_code)
        assert fetch_snapshot('127.0.0.1', port, new_read).snapshot == {'state': 'view'}
        panel.stop()
    finally:
        panel.close()
        panel.deleteLater()
        app.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    restored = HudSyncPanel(QSettings(path, QSettings.Format.IniFormat),
                            lambda: {'state': 'view'}, lambda _: None, result_service=object())
    try:
        restored.role_selector.setCurrentIndex(restored.role_selector.findData('main'))
        assert restored.token.text() == new_read
        assert restored.result_token.text() == write_code
        restored.result_token_update.click()
        assert restored.token.text() == new_read
        assert restored.result_token.text() not in (write_code, new_read)
        assert len(restored.result_token.text()) == 6
    finally:
        restored.close()
        restored.deleteLater()
        app.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_numeric_codes_keep_leading_zero_and_unrelated_keys(app, tmp_path):
    path = str(tmp_path / 'pairing.ini')
    settings = QSettings(path, QSettings.Format.IniFormat)
    settings.setValue('hudSync/mainToken', '000123')
    settings.setValue('hudSync/resultToken', '000456')
    settings.setValue('hudSync/slaveToken', 'old-long-code')
    settings.setValue('statsExportToken', 'unrelated-strong-key')
    panel = HudSyncPanel(settings, lambda: {}, lambda _: None, result_service=object())
    try:
        panel.role_selector.setCurrentIndex(panel.role_selector.findData('main'))
        assert panel.token.text() == '000123' and panel.result_token.text() == '000456'
        panel.role_selector.setCurrentIndex(panel.role_selector.findData('slave'))
        assert panel.token.text() == ''
        assert 'шестизначный' in panel.status.text()
        assert settings.value('hudSync/slaveToken') == 'old-long-code'
        panel.role_selector.setCurrentIndex(panel.role_selector.findData('main'))
        assert panel.token.text() == '000123' and panel.result_token.text() == '000456'
        assert 'шестизначный' not in panel.status.text()
        assert settings.value('statsExportToken') == 'unrelated-strong-key'
    finally:
        panel.close()
        panel.deleteLater()
        app.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_qt_director_claim_uses_existing_connection_and_never_blocks(app,tmp_path):
    from observer_assist.hud_sync import HudSyncServer, SnapshotStore
    settings=QSettings(str(tmp_path/'director.ini'),QSettings.Format.IniFormat)
    store=SnapshotStore(); store.publish({'name':'Main'})
    server=HudSyncServer('127.0.0.1',0,store,token='123456')
    server.start()
    def request(client,target,choices=()):
        return {'client':client*32,'match':'123','current':{'target':target,'group':[target]},
                'choices':[{'target':s,'group':[s]} for s in choices],'alternatives':[],'enabled':True}
    slave=HudSyncPanel(settings,lambda:{},lambda value:None)
    try:
        server.director_claim(request('a','2:A'))
        slave.role_selector.setCurrentIndex(slave.role_selector.findData('slave'))
        slave.slave_address.setText('127.0.0.1'); slave.port.setValue(server.port); slave.token.setText(server.token)
        slave.start_button.click()
        answers=[]
        slave.director_claim(request('b','2:B',['2:A','3:X']),answers.append)
        assert not answers
        assert wait_for(app,lambda:bool(answers))
        assert answers[0]['target']=='3:X'
        assert answers[0]['backup']=='b'*32
    finally:
        slave.stop(); slave.close(); slave.deleteLater(); server.stop()
        app.sendPostedEvents(None,QEvent.Type.DeferredDelete)
