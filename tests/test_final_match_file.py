"""Portable game-confirmed match file, with explicit non-destructive import."""
from copy import deepcopy
import json
import os

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import pytest

from observer_assist.hud_match_backup import MatchBackup
from stat_manager.history import HistoryStore


def frame(**extra):
    return {'matchId': '123', 'gameClock': '20:00', 'sampledAt': 1000, 'teams': [
        {'side': 2, 'name': 'Alpha', 'players': [
            {'name': 'Ada', '_accountId': 101, 'heroId': 4, 'kills': 9, 'deaths': 4, 'assists': 7,
             'heroDamage': 14000, 'objectiveDamage': 3800, 'heroHealing': 250, 'souls': '22k',
             'ownedItems': [11, 22], 'purchaseHistory': [{'itemId': 22, 'gameSeconds': 120}]}]},
        {'side': 3, 'name': 'Beta', 'players': [{'name': 'Ben', '_accountId': 102, 'heroId': 8, 'kills': 3}]},
    ], **extra}


@pytest.fixture(scope='module')
def app():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def test_native_final_export_ui_round_trips_only_real_game_end(app, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QFileDialog
    from observer_assist.hud_match_history_ui import MatchHistoryDialog
    from stat_manager.final_match_file import parse_final_match_file, FINAL_MATCH_FILE_SCHEMA

    source, destination = tmp_path / 'hud.sqlite3', tmp_path / 'final.json'
    with MatchBackup(source, interval=60) as backup:
        backup.observe(frame(matchId='100'), '100')
        backup.observe(frame(matchId='101'), '101')
        backup.confirm_results({'101': 3})  # operator confirmation is not a native game end
        backup.observe(frame(matchEnded=True, winningSide=None, token='private-token',
                             povUrl='http://127.0.0.1/?token=private-token'), '123')
        backup.flush()
        regular = MatchHistoryDialog(backup)
        try:
            row = next(row for row in range(regular.table.rowCount()) if regular.table.item(row, 0).text() == '101')
            regular.table.selectRow(row)
            assert not regular.export_final.isEnabled()
        finally:
            regular.close()
        dialog = MatchHistoryDialog(backup, final_only=True)
        try:
            assert dialog.table.rowCount() == 1
            assert dialog.selected_match_id() == '123'
            assert dialog.export_final.isEnabled()
            monkeypatch.setattr(QFileDialog, 'getSaveFileName', staticmethod(lambda *_: (str(destination), '')))
            dialog.save_final_match()
            assert destination.is_file()
            assert 'private-token' not in destination.read_text(encoding='utf-8')
        finally:
            dialog.close()
    document = parse_final_match_file(destination)
    assert document['schema'] == FINAL_MATCH_FILE_SCHEMA
    snapshot = document['records'][0]['snapshot']
    assert snapshot['matchId'] == '123'
    assert snapshot['winningSide'] is None  # never infer a winner
    assert snapshot['teams'][0]['players'][0] == frame()['teams'][0]['players'][0]
    assert backup.game_final_record('100') is None
    assert backup.game_final_record('101') is None


def test_manual_final_import_is_idempotent_and_never_overwrites_tournament_results(tmp_path):
    from stat_manager.final_match_file import make_final_match_file

    with MatchBackup(tmp_path / 'hud.sqlite3', interval=60) as backup:
        backup.observe(frame(matchEnded=True, winningSide=2), '123')
        backup.flush()
        document = make_final_match_file(backup.game_final_record('123'))
    store = HistoryStore(tmp_path / 'dsm.sqlite3')
    try:
        event = store.save_tournament('Cup')
        store.save_team(event, 'Alpha', ['101'])
        store.save_team(event, 'Beta', ['102'])
        store.record_match(frame(final=True, winningSide=3), tournament_id=event)
        original = store.matches()
        assert original and original[0]['winning_side'] == 3
        assert store.preview_final_match_file(document)['status'] == 'new'
        assert store.final_matches() == []
        assert store.import_final_match_file(document) == 1
        assert store.matches() == original
        assert store.final_matches()[0]['snapshot'] == document['records'][0]['snapshot']
        assert store.preview_final_match_file(document)['status'] == 'duplicate'
        assert store.import_final_match_file(document) == 0
        assert store.save_final_matches(document['records']) == 0  # later auto-sync sees the same native final
        changed = deepcopy(document)
        changed['records'][0]['snapshot']['winningSide'] = 3
        changed['records'][0]['observedAt'] += 10
        assert store.preview_final_match_file(changed)['status'] == 'conflict'
        with pytest.raises(ValueError):
            store.import_final_match_file(changed)
        assert store.final_matches()[0]['snapshot']['winningSide'] == 2
        assert store.matches() == original
    finally:
        store.close()


def test_manual_final_preview_rejects_provisional_and_rechecks_concurrent_import(tmp_path):
    from stat_manager.final_match_file import make_final_match_file, parse_final_match_file

    with MatchBackup(tmp_path / 'hud.sqlite3', interval=60) as backup:
        backup.observe(frame(matchEnded=True, winningSide=2), '123')
        backup.flush()
        document = make_final_match_file(backup.game_final_record('123'))
    destination = tmp_path / 'bad.json'
    invalid = deepcopy(document)
    invalid['records'][0]['snapshot']['matchEnded'] = False
    destination.write_text(json.dumps(invalid), encoding='utf-8')
    with pytest.raises(ValueError):
        parse_final_match_file(destination)
    invalid = deepcopy(document)
    invalid['schema'] = 'deadlock-hud-export'
    destination.write_text(json.dumps(invalid), encoding='utf-8')
    with pytest.raises(ValueError):
        parse_final_match_file(destination)

    store = HistoryStore(tmp_path / 'dsm.sqlite3')
    try:
        assert store.preview_final_match_file(document)['status'] == 'new'
        # LAN sync races with the open preview, and manual apply must re-check.
        changed = deepcopy(document['records'][0])
        changed['snapshot']['winningSide'] = 3
        assert store.save_final_matches([changed]) == 1
        with pytest.raises(ValueError):
            store.import_final_match_file(document)
        assert store.final_matches()[0]['snapshot']['winningSide'] == 3
    finally:
        store.close()


def test_final_match_import_is_in_database_import_and_requires_confirmation(app, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QFileDialog, QPushButton
    from stat_manager.final_match_file import encode_final_match_file
    from stat_manager.qt_final_match_import import FinalMatchImportDialog
    from stat_manager.stat_manager_ui import StatManagerWindow

    destination = tmp_path / 'final.json'
    with MatchBackup(tmp_path / 'hud.sqlite3', interval=60) as backup:
        backup.observe(frame(matchEnded=True, winningSide=2), '123')
        backup.flush()
        destination.write_bytes(encode_final_match_file(backup.game_final_record('123')))
    window = StatManagerWindow(tmp_path / 'dsm' / 'settings.json', start_workers=False)
    try:
        title = window.t('Импорт финала матча из файла…')
        window.open_section('database', tab='import_gold')
        assert window.sections.currentIndex() == window.page_indexes['database']
        assert window.database_tabs.currentIndex() == window.database_tab_indexes['import_gold']
        button = window.gold_import_panel.import_final_button
        assert button.text() == title
        assert [candidate for candidate in window.findChildren(QPushButton) if candidate.text() == title] == [button]

        def confirm(dialog):
            assert dialog.report['status'] == 'new'
            assert dialog.apply_button.isEnabled()
            assert dialog.table.model().rowCount() == 2
            assert window.history_store.final_matches() == []
            dialog.apply_button.click()
            assert not dialog.apply_button.isEnabled()
            assert len(window.history_store.final_matches()) == 1
            return dialog.result()

        monkeypatch.setattr(QFileDialog, 'getOpenFileName', staticmethod(lambda *_: (str(destination), '')))
        monkeypatch.setattr(FinalMatchImportDialog, 'exec', confirm)
        button.click()
        assert len(window.history_store.final_matches()) == 1
        duplicate = FinalMatchImportDialog(window.history_store, destination, window.t)
        assert duplicate.report['status'] == 'duplicate'
        assert not duplicate.apply_button.isEnabled()
        duplicate.close()
    finally:
        window.close()
