import os
import time
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtCore import QEvent
from PySide6.QtWidgets import QApplication
from observer_assist.hud_sync import HudSyncServer, SnapshotStore
from observer_assist.tournament_result_sync import TournamentResultService
from observer_assist.tournaments import TournamentStore
from stat_manager.history import HistoryStore
from stat_manager.qt_history import HistoryPanel


def wait_for(app, condition, timeout=4):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        app.processEvents()
        if condition():
            return True
        time.sleep(.02)
    return False


def test_existing_dsm_result_save_sends_confirmed_winner_and_local_receipt(tmp_path):
    app = QApplication.instance() or QApplication([])
    hud = TournamentStore(tmp_path / 'tournament.db')
    dsm = HistoryStore(tmp_path / 'history.db')
    tid = hud.create('Cup')
    a, b = hud.add_team(tid, 'Alpha'), hud.add_team(tid, 'Beta')
    hud.add_player(tid, a, 'Ada', '1')
    hud.add_player(tid, b, 'Ben')
    frame = {'matchId': '101', 'gameClock': '20:00', 'teams': [
        {'side': 2, 'players': [{'name': 'Ada', 'accountId': 1, 'heroId': 11, 'kills': 2}]},
        {'side': 3, 'players': [{'name': 'Ben', 'heroId': 22, 'kills': 3}]},
    ]}
    dsm.record_match(frame)
    service = TournamentResultService(hud, lambda: None)
    service.set_context(hud.get(tid), a, b, '101')
    snapshots = SnapshotStore()
    snapshots.publish({'state': 'view'})
    server = HudSyncServer('127.0.0.1', 0, snapshots)
    server.start()
    server.enable_results(service)
    panel = HistoryPanel(dsm, lambda text, **kw: text.format(**kw))
    try:
        panel.result_sync.connect_to('127.0.0.1', server.port, server.result_token)
        assert wait_for(app, lambda: panel.result_sync.context is not None)
        assert panel.apply_result('101', 'sapphire')
        assert dsm.matches()[0]['winning_side'] == 3
        assert wait_for(app, lambda: dsm.tournament_result_receipt('101') is not None)
        assert hud.get(tid)['matches'][0]['winner'] == 3
        assert not panel.apply_result('101', 'amber')
        assert dsm.matches()[0]['winning_side'] == 3
    finally:
        panel.close(); panel.deleteLater()
        app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        server.stop(); dsm.close(); hud.close()


def test_result_pairing_is_persisted_and_not_auto_connected(tmp_path, monkeypatch):
    from stat_manager.qt_settings import JsonSettings
    from stat_manager.result_sync_qt import DsmResultSync
    from PySide6.QtWidgets import QDialog, QLineEdit

    app = QApplication.instance() or QApplication([])
    store = HistoryStore(tmp_path / 'history.db')
    path = tmp_path / 'settings.json'
    sync = DsmResultSync(store, lambda text, **kw: text.format(**kw))
    try:
        sync.set_settings(JsonSettings(path))
        monkeypatch.setattr(sync, 'refresh_context', lambda: None)
        sync.connect_to('127.0.0.1', 8766, '001234')
        sync.disconnect()
    finally:
        sync.stop()
        sync.deleteLater()
        app.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    restored = DsmResultSync(store, lambda text, **kw: text.format(**kw))
    try:
        restored.set_settings(JsonSettings(path))
        assert not restored.active

        def inspect_dialog(dialog):
            assert dialog.findChild(QLineEdit, 'resultSyncCode').text() == '001234'
            return QDialog.DialogCode.Rejected

        monkeypatch.setattr(QDialog, 'exec', inspect_dialog)
        restored.configure()
        assert not restored.active
    finally:
        restored.stop()
        restored.deleteLater()
        app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        store.close()


def test_legacy_dsm_code_requires_explicit_repairing(tmp_path, monkeypatch):
    from stat_manager.qt_settings import JsonSettings
    from stat_manager.result_sync_qt import DsmResultSync
    from PySide6.QtWidgets import QDialog, QLineEdit, QLabel
    import pytest
    app = QApplication.instance() or QApplication([])
    store = HistoryStore(tmp_path / 'history.db')
    settings = JsonSettings(tmp_path / 'settings.json')
    old = {'address': '127.0.0.1', 'port': 8766, 'token': 'legacy-long-code'}
    settings.setValue('result_sync_pairing', old)
    settings.sync()
    sync = DsmResultSync(store, lambda text, **kw: text.format(**kw))
    try:
        sync.set_settings(settings)
        assert not sync.active
        def inspect(dialog):
            assert dialog.findChild(QLineEdit, 'resultSyncCode').text() == ''
            assert any('шестизначный' in item.text() for item in dialog.findChildren(QLabel))
            return QDialog.DialogCode.Rejected
        monkeypatch.setattr(QDialog, 'exec', inspect)
        sync.configure()
        assert settings.value('result_sync_pairing', {}, type=dict) == old
        with pytest.raises(ValueError):
            sync.connect_to('127.0.0.1', 8766, 'legacy-long-code')
        monkeypatch.setattr(sync, 'refresh_context', lambda: None)
        sync.connect_to('127.0.0.1', 8766, '000123')
        assert settings.value('result_sync_pairing', {}, type=dict)['token'] == '000123'
    finally:
        sync.stop()
        sync.deleteLater()
        app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        store.close()
