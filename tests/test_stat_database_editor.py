import sqlite3
from pathlib import Path

import pytest

from stat_manager.history import HistoryStore


def frame(match='10'):
    return {'matchId': match, 'final': True, 'winningSide': 2, 'gameClock': '10:00',
            'teams': [{'side': 2, 'players': [{'name': 'Unknown', 'heroId': 7, 'souls': 6000},
                                               {'name': 'Known', 'accountId': 22, 'kills': 3}]},
                      {'side': 3, 'players': [{'name': 'Opponent', 'accountId': 33, 'kills': 1}]}]}


def test_operator_edit_transaction_backup_identity_and_no_recapture(tmp_path):
    store = HistoryStore(tmp_path/'history.db')
    store.record_match(frame())
    key = store.matches()[0]['players'][0]['identity']
    assert key.startswith('unknown:')
    with pytest.raises(ValueError):
        store.edit_player_result('10', key, name='Corrected')
    result = store.edit_player_result('10', key, name='Corrected', account_id='11',
                                      metrics={'kills': 4, 'deaths': None}, confirmed=True)
    with sqlite3.connect(result['backupPath']) as backup:
        assert backup.execute('SELECT name FROM player_results WHERE identity=?', (key,)).fetchone()[0] == 'Unknown'
    row = next(p for p in store.matches()[0]['players'] if p['account_id'] == '11')
    assert row['name'] == 'Corrected' and row['kills'] == 4 and row['deaths'] is None
    with pytest.raises(ValueError):
        store.edit_player_result('10', row['identity'], account_id='22', confirmed=True)
    store.edit_match('10', duration_seconds=1200, season='Corrected', winning_side=3, confirmed=True)
    store.record_match(frame())
    row = store.matches()[0]
    assert row['winning_side'] == 3 and row['final'] and row['result_source'] == 'operator'
    assert next(p for p in row['players'] if p['account_id'] == '11')['souls_per_minute'] == 300
    assert store._db.execute('PRAGMA foreign_key_check').fetchall() == []
    store.close()


def test_match_delete_tombstone_and_player_delete(tmp_path):
    path = tmp_path/'history.db'
    store = HistoryStore(path)
    store.record_match(frame())
    store.delete_player_result('10', 'account:22', confirmed=True)
    assert len(store.matches()[0]['players']) == 2
    store.record_match(frame())
    assert len(store.matches()[0]['players']) == 2
    deleted = store.delete_match('10', confirmed=True)
    assert Path(deleted['backupPath']).is_file() and store.matches() == []
    store.close()
    store = HistoryStore(path)
    assert store.record_match(frame()) == 0
    assert store.matches() == []
    assert store._db.execute('PRAGMA foreign_key_check').fetchall() == []
    store.close()


def test_team_and_tournament_delete_preserve_matches_and_detach_assignments(tmp_path):
    store = HistoryStore(tmp_path/'history.db')
    tid = store.save_tournament('Cup')
    left = store.save_team(tid, 'Left', ['22'])
    right = store.save_team(tid, 'Right', ['33'])
    store.record_match(frame(), tournament_id=tid)
    assert store.matches()[0]['amber_team_id'] == left
    store.edit_team(tid, left, 'Corrected', ['22'], confirmed=True)
    assert store.database_records('teams')[0]['tournament'] == 'Cup'
    store.delete_team(tid, left, confirmed=True)
    assert store.matches()[0]['amber_team_id'] is None
    assert store.matches()[0]['sapphire_team_id'] == right
    store.delete_tournament(tid, confirmed=True)
    assert store.matches()[0]['tournament_id'] is None
    assert store._db.execute('PRAGMA foreign_key_check').fetchall() == []
    store.close()


def test_source_owned_rows_not_editable(tmp_path):
    store = HistoryStore(tmp_path/'history.db')
    tid = store.save_tournament('Gold')
    store.record_match(frame(), tournament_id=tid)
    with store._db:
        store._db.execute('INSERT INTO hud_gold_tournaments VALUES(?,?,?)', ('gold',tid,'{"teams":[],"matches":[{"id":"10"}]}'))
    assert not store.match_edit_status('10')['editable']
    assert not store.tournament_edit_status(tid)['editable']
    assert store.match_edit_status('10')['deleteMode'] == 'hide'
    with pytest.raises(ValueError):
        store.edit_match('10', season='Changed', confirmed=True)
    with pytest.raises(ValueError):
        store.delete_tournament(tid, confirmed=True)
    assert store.matches()[0]['match_id'] == '10'
    store.delete_match('10', confirmed=True)
    assert store.matches() == []
    assert store.tournament_analytics_data(tid)[0]['matches'] == []
    assert store.hud_tournament_data(tid)['matches'][0]['id'] == '10'
    assert store._db.execute('SELECT COUNT(*) FROM matches').fetchone()[0] == 1
    assert store.record_match(frame()) == 0
    store.close()


def test_backup_failure_is_atomic_and_unfinished_local_match_can_be_deleted(tmp_path):
    store = HistoryStore(tmp_path/'history.db')
    store.record_match(frame())
    blocker = tmp_path/'history-backups'
    blocker.write_text('not a directory')
    with pytest.raises(ValueError, match='резервную копию'):
        store.edit_match('10', season='Should not change', confirmed=True)
    assert store.matches()[0]['season'] == ''
    assert store._db.execute('SELECT COUNT(*) FROM history_local_changes').fetchone()[0] == 0
    blocker.unlink()
    snapshot = frame('11')
    snapshot['final'] = False
    store.record_match(snapshot)
    assert not store.match_edit_status('11')['editable']
    assert store.match_edit_status('11')['deletable']
    store.delete_match('11', confirmed=True)
    assert store.record_match(snapshot) == 0
    assert len(store.matches(include_incomplete=True)) == 1
    store.close()


def test_gold_registration_alone_does_not_block_late_final_metrics(tmp_path):
    store = HistoryStore(tmp_path/'history.db')
    tid = store.save_tournament('Gold')
    store.record_match(frame(), tournament_id=tid)
    with store._db:
        store._db.execute('INSERT INTO hud_gold_tournaments VALUES(?,?,?)', ('gold',tid,'{"teams":[],"matches":[]}'))
    updated = frame()
    updated['teams'][0]['players'][1]['kills'] = 12
    assert store.record_match(updated) == 3
    assert store.summary(account_id=22)[0]['avg_kills'] == 12
    with store._db:
        store._db.execute('UPDATE hud_gold_tournaments SET payload=?', ('{"teams":[],"matches":[{"id":"10"}]}',))
    updated['teams'][0]['players'][1]['kills'] = 20
    assert store.record_match(updated) == 0
    assert store.summary(account_id=22)[0]['avg_kills'] == 12
    store.close()


def test_v3_migration_preserves_history_and_pre_migration_backup(tmp_path):
    file = tmp_path/'history.db'
    store = HistoryStore(file)
    store.record_match(frame())
    store.close()
    with sqlite3.connect(file) as conn:
        conn.execute('DROP TABLE history_local_changes')
        conn.execute('DROP TABLE hud_unidentified_results')
        conn.execute('PRAGMA user_version=3')
    store = HistoryStore(file)
    assert store.matches()[0]['match_id'] == '10'
    assert store._db.execute('PRAGMA user_version').fetchone()[0] == 4
    files = list((tmp_path/'history-backups').glob('*.sqlite3'))
    assert len(files) == 1
    with sqlite3.connect(files[0]) as old:
        assert old.execute('PRAGMA user_version').fetchone()[0] == 3
        assert old.execute('SELECT match_id FROM matches').fetchone()[0] == '10'
        assert not old.execute("SELECT 1 FROM sqlite_master WHERE name='history_local_changes'").fetchone()
    store.close()


def test_gold_hidden_match_survives_reimport_restart_then_restore(tmp_path):
    from observer_assist.hud_export import full_export
    from stat_manager.hud_import import apply_hud_import
    from test_hud_import import tournament
    path = tmp_path/'history.db'
    payload = full_export(None, tournaments=[tournament()])
    store = HistoryStore(path)
    assert apply_hud_import(store, payload)['applied']
    store.delete_match('123', confirmed=True)
    assert not store.matches() and not store.summary()
    assert not store.tournament_analytics_data()[0]['matches']
    hidden = store.database_records('matches')[0]
    assert hidden['match_id'] == '123' and hidden['hidden'] and hidden['restorable']
    assert not hidden['editable'] and not hidden['deletable']
    assert store.database_records('players') == []
    assert apply_hud_import(store, payload)['applied']
    assert store.matches() == []
    store.close()
    store = HistoryStore(path)
    assert store.matches() == [] and store.database_records('matches')[0]['restorable']
    backup = store.restore_hidden_match('123', confirmed=True)['backupPath']
    assert Path(backup).exists() and store.matches()[0]['match_id'] == '123'
    assert store.tournament_analytics_data()[0]['matches'][0]['id'] == '123'
    assert store.hud_tournament_data()[0] == tournament()
    store.close()
