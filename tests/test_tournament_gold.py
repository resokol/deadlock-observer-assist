import json
import os
import sqlite3
from pathlib import Path

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtCore import QEvent, QSettings, Qt
from PySide6.QtWidgets import QApplication, QMessageBox, QInputDialog

from observer_assist.tournament_panel import TournamentPanel
from observer_assist.tournaments import TournamentHistory, TournamentStore, validate_tournament
from observer_assist.tournament_result_sync import TournamentResultService, build_request


def frame(match='101'):
    return {'matchId': match, 'gameClock': '25:00', 'teams': [
        {'side': 2, 'kills': 3, 'netWorth': '42k',
         'structures': {'guardians': [True, False, None], 'walkers': [True, True, False], 'base': True, 'titan': False},
         'players': [{'name': 'Ada', '_accountId': 101, 'hero': 'Haze', 'heroId': 11, 'heroDamage': 2000,
                      'heroHealing': 0, 'objectiveDamage': 90, 'netWorth': 42000, 'kills': 2, 'assists': 1,
                      'ownedItemIds': [50, 10], 'purchaseHistory': [
                          {'itemId': 10, 'name': 'First', 'gameSeconds': 50},
                          {'itemId': 50, 'name': 'Second', 'gameSeconds': 70},
                      ], 'loadout': [{'id': 70, 'slot': 0, 'level': 3}]}]},
        {'side': 3, 'players': [{'name': 'Ben', '_accountId': 102, 'heroId': 22, 'heroDamage': 1000}]},
    ]}


def setup(db):
    tid = db.create('Cup')
    left, right, _ = db.import_match(tid, frame())
    return tid, left, right


def test_recovery_attempt_is_durable_before_database_save(tmp_path, monkeypatch):
    path = tmp_path / 'tournaments.sqlite3'
    with TournamentStore(path) as db:
        tid, left, right = setup(db)
        snapshot = frame()
        attempt = db.stage_result(tid, left, right, 2, snapshot)
        # Stage captures a copy at confirmation; later live update cannot alter it.
        snapshot['teams'][0]['players'][0]['heroDamage'] = 99
        def broken(_):
            raise sqlite3.OperationalError('disk not writable')
        monkeypatch.setattr(db, '_write', broken)
        with pytest.raises(sqlite3.Error):
            db.commit_attempt(attempt)
        assert db.get(tid)['matches'] == []
        assert db.pending_results(tid)[0]['attemptId'] == attempt
        assert db.attempt_path(attempt).is_file()
    with TournamentStore(path) as reopened:
        pending = reopened.pending_results(tid)
        assert len(pending) == 1
        assert pending[0]['snapshot']['teams'][0]['players'][0]['heroDamage'] == 2000
        assert reopened.commit_attempt(attempt) == '101'
        assert reopened.commit_attempt(attempt) == '101'
        assert len(reopened.get(tid)['matches']) == 1
        assert reopened.pending_results(tid) == []
        assert reopened.attempt_path(attempt).is_file()


def test_delete_archives_confirmed_match_and_recomputes_history(tmp_path):
    path = tmp_path / 'tournaments.sqlite3'
    with TournamentStore(path) as db:
        tid, left, right = setup(db)
        service = TournamentResultService(db, lambda: None)
        service.set_context(db.get(tid), left, right, '101')
        request = build_request(service.context(), 2, frame())
        receipt = service.submit(request)
        db.record(tid, left, right, 3, frame('102'))
        match = db.get(tid)['matches'][0]
        archive = db.delete_match(tid, '101')
        assert json.loads(archive.read_text(encoding='utf-8'))['match'] == match
        assert service.submit(request) == receipt
        assert len(db.get(tid)['matches']) == 1
        assert db.get(tid)['matches'][0]['id'] == '102'
        with pytest.raises(ValueError):
            db.delete_match(tid, '101')
    with TournamentStore(path) as reopened:
        summary = TournamentHistory(reopened.get(tid), left, right).history(frame())
        assert summary[(101, 11)]['matches'] == 1 and summary[(101, 11)]['winRate'] == 0
        assert reopened.confirmed_receipt(request) == receipt
        assert archive.exists()


def test_confirmed_stats_keep_actual_build_and_optional_metrics(tmp_path):
    with TournamentStore(tmp_path / 'db.sqlite') as db:
        tid, left, right = setup(db)
        snapshot = frame()
        snapshot['teams'][1]['players'][0].pop('heroId')
        snapshot['teams'][1]['players'].append(None)  # a genuine gap in recovered data
        db.record(tid, left, right, 2, snapshot)
        saved = validate_tournament(db.get(tid))['matches'][0]
        ada, ben = saved['players']
        assert ada['heroName'] == 'Haze'
        assert ada['heroHealing'] == 0 and ada['objectiveDamage'] == 90
        assert ada['netWorth'] == 42000
        assert ada['ownedItems'] == [50, 10]
        assert [i['itemId'] for i in ada['purchaseHistory']] == [10, 50]
        assert ada['loadout'] == [{'id': 70, 'slot': 0, 'level': 3}]
        assert ben['hero'] is None and 'heroHealing' not in ben and 'purchaseHistory' not in ben
        assert saved['teamMetrics']['2']['kills'] == 3
        assert saved['teamMetrics']['2']['structures']['guardians'] == [True, False, None]
        assert saved['teamMetrics']['2']['structures']['base'] is True
        assert saved['teamMetrics']['2']['structures']['titan'] is False


@pytest.fixture
def app():
    return QApplication.instance() or QApplication([])


def test_panel_save_failure_visible_retry_after_restart_and_delete(tmp_path, monkeypatch, app):
    path = tmp_path / 'db.sqlite'
    db = TournamentStore(path)
    tid, left, right = setup(db)
    settings = QSettings(str(tmp_path / 'ui.ini'), QSettings.Format.IniFormat)
    for key, value in [('active', tid), ('amber', left), ('sapphire', right)]:
        settings.setValue('tournament/' + key, value)
    live = frame()
    panel = TournamentPanel(db, settings, lambda: live)
    monkeypatch.setattr(QMessageBox, 'question', lambda *a, **k: QMessageBox.StandardButton.Yes)
    errors = []
    monkeypatch.setattr(QMessageBox, 'critical', lambda *a, **k: errors.append(a[2]))
    try:
        panel.winner.setCurrentIndex(panel.winner.findData(2))
        def broken(_):
            raise sqlite3.OperationalError('save failed')
        original = db._write
        monkeypatch.setattr(db, '_write', broken)
        panel._record()
        assert errors and 'save failed' in errors[-1]
        assert db.pending_results(tid)
        assert panel.retry_result.isEnabled()
        live = None
        panel._refresh_match()
        assert panel.retry_result.isEnabled()
        monkeypatch.setattr(db, '_write', original)
    finally:
        panel.stop()
        panel.deleteLater()
        app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        db.close()
    with TournamentStore(path) as reopened:
        panel = TournamentPanel(reopened, settings, lambda: None)
        try:
            assert panel.retry_result.isEnabled()
            panel.retry_result.click()
            assert panel.matches.count() == 1
            assert reopened.get(tid)['matches'][0]['winner'] == 2
            panel.matches.setCurrentRow(0)
            monkeypatch.setattr(QMessageBox, 'question', lambda *a, **k: QMessageBox.StandardButton.No)
            panel.delete_result.click()
            assert panel.matches.count() == 1
            monkeypatch.setattr(QMessageBox, 'question', lambda *a, **k: QMessageBox.StandardButton.Yes)
            panel.delete_result.click()
            assert panel.matches.count() == 0
            assert reopened.get(tid)['matches'] == []
            assert list(reopened.recovery_directory.glob('delete-*.json'))
        finally:
            panel.stop()
            panel.deleteLater()
            app.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_panel_can_choose_recovered_frame_and_save_without_live_match(tmp_path, monkeypatch, app):
    with TournamentStore(tmp_path / 'db.sqlite') as db:
        tid, left, right = setup(db)
        settings = QSettings(str(tmp_path / 'ui.ini'), QSettings.Format.IniFormat)
        for key, value in [('active', tid), ('amber', left), ('sapphire', right)]:
            settings.setValue('tournament/' + key, value)
        panel = TournamentPanel(db, settings, lambda: None, recover_match=lambda ident: frame(ident or '101'))
        monkeypatch.setattr(QInputDialog, 'getText', lambda *a, **k: ('101', True))
        monkeypatch.setattr(QMessageBox, 'question', lambda *a, **k: QMessageBox.StandardButton.Yes)
        try:
            panel.recover_result.click()
            assert '101' in panel.current.text()
            assert panel.record.isEnabled()
            with pytest.raises(ValueError):
                panel.result_service.context()  # archive is not the live DSM context
            panel.winner.setCurrentIndex(panel.winner.findData(3))
            panel._record()
            assert db.get(tid)['matches'][0]['winner'] == 3
        finally:
            panel.stop()
            panel.deleteLater()
            app.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_dsm_pending_can_retry_after_live_context_gone(tmp_path, monkeypatch):
    with TournamentStore(tmp_path / 'db.sqlite') as db:
        tid, left, right = setup(db)
        changed, failed = [], []
        service = TournamentResultService(db, lambda: changed.append(True), lambda: failed.append(True))
        service.set_context(db.get(tid), left, right, '101')
        request = build_request(service.context(), 2, frame())
        original = db._write
        def broken(_):
            raise sqlite3.OperationalError('disk failed')
        monkeypatch.setattr(db, '_write', broken)
        with pytest.raises(sqlite3.Error):
            service.submit(request)
        assert failed == [True] and changed == []
        assert db.pending_results(tid)[0]['request'] == request
        service.set_context(None, None, None, None)
        with pytest.raises(ValueError):
            service.submit({**request, 'winner': 3})
        monkeypatch.setattr(db, '_write', original)
        receipt = service.submit(request)
        assert receipt['matchId'] == '101' and changed == [True]
        db.delete_match(tid, '101')
        assert service.submit(request) == receipt
        assert db.get(tid)['matches'] == []


def test_confirmation_date_round_trips_and_legacy_matches_stay_undated(tmp_path):
    from datetime import datetime, timezone

    path = tmp_path / 'matches.sqlite'
    with TournamentStore(path) as db:
        tid, left, right = setup(db)
        before = datetime.now(timezone.utc).replace(microsecond=0)
        db.record(tid, left, right, 2, frame())
    with TournamentStore(path) as db:
        restored = validate_tournament(json.loads(json.dumps(db.get(tid))))
    stamp = restored['matches'][0]['recordedAt']
    assert stamp.endswith('Z')
    assert before <= datetime.fromisoformat(stamp.replace('Z', '+00:00')) <= datetime.now(timezone.utc)
    restored['matches'][0]['recordedAt'] = '2025-02-31T12:00:00Z'
    with pytest.raises(ValueError):
        validate_tournament(restored)
    del restored['matches'][0]['recordedAt']
    assert 'recordedAt' not in validate_tournament(restored)['matches'][0]


@pytest.mark.parametrize('field,mutate', [
    ('teamMetrics.2.structures.titan', lambda match: match['teamMetrics']['2']['structures'].__setitem__('titan', 1)),
    ('teamMetrics.2.structures.[unknown]', lambda match: match['teamMetrics']['2']['structures'].__setitem__('secret-user-input', True)),
    ('teamMetrics.2.netWorth', lambda match: match['teamMetrics']['2'].__setitem__('netWorth', '42k')),
    ('players[1].heroDamage', lambda match: match['players'][0].__setitem__('heroDamage', 10**1000)),
    ('players[1].heroHealing', lambda match: match['players'][0].__setitem__('heroHealing', True)),
    ('players[1].ownedItems', lambda match: match['players'][0].__setitem__('ownedItems', [10, 10])),
    ('players[1].purchaseHistory', lambda match: match['players'][0].__setitem__('purchaseHistory', [{'itemId': 10, 'gameSeconds': -1}])),
])
def test_gold_invalid_metric_reports_match_and_field_without_echoing_data(tmp_path, field, mutate):
    with TournamentStore(tmp_path / 'hud.sqlite') as db:
        tid, left, right = setup(db)
        db.record(tid, left, right, 2, frame('148037787'))
        tournament = db.get(tid)
        mutate(tournament['matches'][0])
        with pytest.raises(ValueError) as error:
            validate_tournament(tournament)
        assert '148037787' in str(error.value)
        assert field in str(error.value)
        assert 'secret-user-input' not in str(error.value)
