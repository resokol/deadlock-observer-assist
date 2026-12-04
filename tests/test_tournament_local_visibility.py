from copy import deepcopy
from contextlib import closing
from pathlib import Path

import pytest

from observer_assist.hud_export import full_export
from stat_manager.history import HistoryStore
from stat_manager.hud_import import apply_hud_import
from stat_manager.tournament_exports import export_id, tournament_table
from test_hud_import import tournament


def test_clear_gold_results_preserves_roster_corrections_and_future_matches(tmp_path):
    path = tmp_path / 'history.sqlite'
    original = tournament()
    payload = full_export(None, tournaments=[original])
    with closing(HistoryStore(path)) as store:
        assert apply_hud_import(store, payload)['applied']
        tid = store.tournaments()[0]['id']
        store.edit_player_result('123', 'account:11', metrics={'kills': 19}, confirmed=True)
        assert store.tournament_edit_status(tid)['clearable']
        with pytest.raises(ValueError):
            store.clear_tournament_results(tid)
        result = store.clear_tournament_results(tid, confirmed=True)
        assert Path(result['backupPath']).is_file()
        assert not store.matches() and not store.summary() and not store.team_summary()
        assert len(store.tournament_teams(tid)) == 2
        assert store.hud_tournament_data(tid) == original
        assert not store.tournament_analytics_data(tid)[0]['matches']
        assert apply_hud_import(store, payload)['applied']
        assert not store.matches()
        assert store.match_edit_status('123')['restorable']
    with closing(HistoryStore(path)) as store:
        assert not store.matches()
        changed = deepcopy(original)
        new_match = deepcopy(changed['matches'][0])
        new_match['id'] = '124'
        changed['matches'].append(new_match)
        assert apply_hud_import(store, full_export(None, tournaments=[changed]))['applied']
        assert [m['match_id'] for m in store.matches()] == ['124']
        assert [m['id'] for m in store.tournament_analytics_data()[0]['matches']] == ['124']
        store.restore_hidden_match('123', confirmed=True)
        assert store.match_edit_status('123')['corrected']
        assert next(m for m in store.matches() if m['match_id']=='123')['players'][0]['kills'] == 19


def test_deleted_gold_tournament_does_not_reappear_even_new_source_matches(tmp_path):
    path = tmp_path / 'history.sqlite'
    raw = tournament()
    with closing(HistoryStore(path)) as store:
        assert apply_hud_import(store, full_export(None, tournaments=[raw]))['applied']
        tid = store.tournaments()[0]['id']
        assert store.tournament_edit_status(tid)['deletable']
        with pytest.raises(ValueError):
            store.delete_tournament(tid)
        result = store.delete_tournament(tid, confirmed=True)
        assert Path(result['backupPath']).is_file()
        assert not store.tournaments() and not store.matches() and not store.summary()
        assert not store.tournament_analytics_data()
        assert tournament_table(store, export_id(tid, 'matches')) is None
        assert store.database_records('tournaments')[0]['restorable']
    with closing(HistoryStore(path)) as store:
        updated = deepcopy(raw)
        new_match = deepcopy(updated['matches'][0])
        new_match['id'] = '124'
        updated['matches'].append(new_match)
        assert apply_hud_import(store, full_export(None, tournaments=[updated]))['applied']
        assert not store.tournaments() and not store.matches()
        assert store.hud_tournament_data(tid) == updated
        store.restore_hidden_tournament(tid, confirmed=True)
        assert store.tournaments()[0]['id'] == tid
        assert {m['match_id'] for m in store.matches()} == {'123', '124'}


def test_clear_native_edited_result_keeps_local_precedence_and_pending_blocks_bulk(tmp_path):
    from test_stat_database_editor import frame
    with closing(HistoryStore(tmp_path/'history.sqlite')) as store:
        tid = store.save_tournament('Native')
        store.record_match(frame(), tournament_id=tid)
        store.edit_match('10', duration_seconds=777, confirmed=True)
        with store._db:
            store._db.execute('INSERT INTO tournament_result_outbox VALUES (?,?,?,?,?,NULL)',
                              ('10','request-id','127.0.0.1',18001,'{}'))
        assert not store.tournament_edit_status(tid)['deletable']
        with pytest.raises(ValueError, match='Main'):
            store.clear_tournament_results(tid, confirmed=True)
        with pytest.raises(ValueError, match='Main'):
            store.delete_tournament(tid, confirmed=True)
        assert store.matches()[0]['duration_seconds'] == 777
        with store._db:
            store._db.execute('DELETE FROM tournament_result_outbox')
        store.clear_tournament_results(tid, confirmed=True)
        assert store.record_match(frame()) == 0
        with pytest.raises(ValueError):
            store.set_result('10', winning_side=3)
        with pytest.raises(ValueError):
            store.assign_matches(['10'], 0)
        store.restore_hidden_match('10', confirmed=True)
        assert store.record_match(frame()) == 0
        assert store.matches()[0]['duration_seconds'] == 777


def test_v5_migration_retains_previous_local_state_and_backup(tmp_path):
    import sqlite3
    from test_stat_database_editor import frame
    path = tmp_path/'history.sqlite'
    with closing(HistoryStore(path)) as store:
        tid = store.save_tournament('Native')
        store.record_match(frame(), tournament_id=tid)
    with sqlite3.connect(path) as db:
        db.execute('DROP TABLE history_hidden_tournaments')
        db.execute('DROP TABLE history_cleared_matches')
        db.execute('PRAGMA user_version=5')
    with closing(HistoryStore(path)) as store:
        assert store._db.execute('PRAGMA user_version').fetchone()[0] == 7
        assert store.matches()[0]['tournament_id'] == tid
        backup, = (tmp_path/'history-backups').glob('*.sqlite3')
        with sqlite3.connect(backup) as db:
            assert db.execute('PRAGMA user_version').fetchone()[0] == 5
            assert db.execute('SELECT match_id FROM tournament_matches').fetchone()[0] == '10'


def test_individual_native_delete_is_recoverable_and_restores_verified_final(tmp_path):
    from observer_assist.match_lifecycle import VERIFIED_END
    from test_stat_database_editor import frame
    path = tmp_path/'history.sqlite'
    with closing(HistoryStore(path)) as store:
        live = frame()
        live['final'] = False
        live['winningSide'] = None
        store.record_match(live, observed_at=1)
        assert store.match_edit_status('10')['deleteMode'] == 'hide'
        store.delete_match('10', confirmed=True)
        assert not store.matches(include_incomplete=True)
        assert store.database_records('matches')[0]['restorable']
        final = frame()
        final.update(matchEnded=True, finalEvidence=VERIFIED_END, gameClock='15:00')
        final['teams'][0]['players'][1]['kills'] = 9
        store.ingest_game_final_matches([{'revision':1,'observedAt':2,'snapshot':final}])
        assert not store.matches(include_incomplete=True)
    with closing(HistoryStore(path)) as store:
        assert store.match_edit_status('10')['restorable']
        store.restore_hidden_match('10',confirmed=True)
        match, = store.matches()
        assert match['final'] and match['duration_seconds'] == 900
        assert next(p for p in match['players'] if p['account_id']=='22')['kills'] == 9


def test_broadcast_export_observed_streak_and_local_gold_corrections(tmp_path):
    from stat_manager.export_profiles import profile_rows
    raw=tournament()
    raw['matches'][0]['players'][0]['bestKillStreakObserved']=4
    with closing(HistoryStore(tmp_path/'broadcast.sqlite')) as store:
        assert apply_hud_import(store,full_export(None,tournaments=[raw]))['applied']
        tid=store.tournaments()[0]['id']
        ident=export_id(tid,'broadcast')
        rows=profile_rows(*tournament_table(store,ident))
        record=next(r for r in rows if r['metric']=='best_kill_streak_observed')
        assert record['value']==4 and record['match_id']=='123'
        store.edit_player_result('123','account:11',metrics={'kills':19},confirmed=True)
        rows=profile_rows(*tournament_table(store,ident))
        assert next(r for r in rows if r['record_type']=='match_record' and r['metric']=='kills')['value']==19
        store.clear_tournament_results(tid,confirmed=True)
        assert {r['record_type'] for r in profile_rows(*tournament_table(store,ident))}=={'tournament'}


def test_clear_all_dsm_results_preserves_parallel_live_and_rosters(tmp_path):
    with closing(HistoryStore(tmp_path/'history.sqlite3')) as store:
        original=tournament()
        assert apply_hud_import(store,full_export(None,tournaments=[original]))['applied']
        tid=store.tournaments()[0]['id']
        new=deepcopy(original)
        for ident in ('124','125'):
            row=deepcopy(original['matches'][0]);row['id']=ident;new['matches'].append(row)
        assert apply_hud_import(store,full_export(None,tournaments=[new]))['applied']
        result=store.clear_all_results(confirmed=True,keep_matches=['124','125'])
        assert result['affected']==1 and Path(result['backupPath']).is_file()
        assert {m['match_id'] for m in store.matches()}=={'124','125'}
        assert len(store.tournament_teams(tid))==2
        assert store.match_edit_status('123')['restorable']
