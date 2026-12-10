from copy import deepcopy
import json

import pytest
from observer_assist.hud_export import full_export, overlay_export, encode_export
from observer_assist.hud_match_backup import MatchBackup
from stat_manager.history import HistoryStore
from stat_manager.hud_import import parse_hud_import, preview_hud_import, apply_hud_import


def tournament():
    return {'id': 'cup-id', 'name': 'Gold Cup', 'teams': [
        {'id': 'a-id', 'name': 'A', 'players': [{'id': 'p-id', 'name': '=Player', 'accountId': '11'}]},
        {'id': 'b-id', 'name': 'B', 'players': [{'id': 'q-id', 'name': '=Player', 'accountId': None}]},
    ], 'matches': [{'id': '123', 'left': 'a-id', 'right': 'b-id', 'winner': 2, 'durationSeconds': 600,
                    'players': [{'playerId': 'p-id', 'side': 2, 'hero': 1, 'kills': 0, 'heroDamage': 900,
                                 'ownedItems': [10, 20]},
                                {'playerId': 'q-id', 'side': 3, 'hero': 2, 'kills': None}]}]}


@pytest.mark.parametrize('fmt', ['json', 'csv'])
def test_confirmed_gold_roundtrip_preview_atomic_and_idempotent(tmp_path, fmt):
    store = HistoryStore(tmp_path / 'history.sqlite')
    try:
        payload, _ = encode_export(full_export(None, tournaments=[tournament()]), fmt)
        document = parse_hud_import(payload)
        preview = preview_hud_import(store, document)
        assert preview['conflicts'] == [] and preview['new_matches'] == 1
        assert not store.tournaments()
        report = apply_hud_import(store, payload)
        assert report['applied'] and report['conflicts'] == []
        match = store.matches()[0]
        assert match['match_id'] == '123' and match['winning_side'] == 2
        assert len(match['players']) == 2
        assert match['players'][0]['kills'] == 0
        assert match['players'][1]['kills'] is None
        assert match['players'][0]['identity'] == 'account:11'
        assert match['players'][1]['account_id'] is None
        assert match['players'][0]['identity'] != match['players'][1]['identity']
        first_id = match['tournament_id']
        original = store.hud_tournament_data(first_id)
        assert original == tournament()
        result = apply_hud_import(store, payload)
        assert result['applied'] and result['existing_matches'] == 1
        assert len(store.matches()) == 1 and len(store.tournaments()) == 1
        assert store.hud_tournament_data(first_id) == original
    finally:
        store.close()
    store = HistoryStore(tmp_path / 'history.sqlite')
    try:
        assert store.hud_tournament_data(first_id)['matches'][0]['players'][0]['ownedItems'] == [10, 20]
        assert store.tournament_analytics_data(first_id)[0]['localId'] == first_id
    finally:
        store.close()


def test_conflicting_winner_rolls_back_every_change(tmp_path):
    store = HistoryStore(tmp_path / 'history.sqlite')
    try:
        assert apply_hud_import(store, full_export(None, tournaments=[tournament()]))['applied']
        changed = deepcopy(tournament())
        changed['matches'][0]['winner'] = 3
        changed['teams'][0]['name'] = 'New name'
        assert preview_hud_import(store, full_export(None, tournaments=[changed]))['conflicts']
        report = apply_hud_import(store, full_export(None, tournaments=[changed]))
        assert not report['applied'] and report['conflicts']
        assert store.hud_tournament_data()[0] == tournament()
        assert store.matches()[0]['winning_side'] == 2
    finally:
        store.close()


def test_history_migration_from_hud_backup_and_duplicate_scope(tmp_path):
    raw = {'matchId': '123', 'gameClock': '10:00', 'final': False, 'teams': [
        {'side': 2, 'players': [{'name': 'Earlier', 'accountId': 11, 'kills': 4, 'heroDamage': 1000}]},
        {'side': 3, 'players': [{'name': 'Observed', 'accountId': 55, 'kills': 2}]}]}
    with MatchBackup(tmp_path / 'hud.sqlite') as backup:
        backup.observe(raw)
        backup.flush()
        archive = backup.records()
    store = HistoryStore(tmp_path / 'dsm.sqlite')
    try:
        payload, _ = encode_export(full_export(raw, history=archive), 'csv')
        report = apply_hud_import(store, payload)
        assert report['applied'] and report['matches'] == 1
        match = store.matches(include_incomplete=True)[0]
        assert not match['final']
        assert len(match['players']) == 2
        assert store.hud_match_data('123')['snapshot']['teams'] == raw['teams']
        # Still preserves visible data after an older duplicate.
        assert apply_hud_import(store, payload)['applied']
        assert len(store.matches(include_incomplete=True)) == 1
    finally:
        store.close()


def test_ignores_overlay_only_and_rejects_future_version(tmp_path):
    with pytest.raises(ValueError):
        parse_hud_import(overlay_export('/stats/', {'matchId': '123'}))
    with pytest.raises(ValueError):
        parse_hud_import({'schema': 'deadlock-hud-export', 'version': 99, 'kind': 'all'})


def test_existing_native_tournament_same_name_is_not_nickname_joined(tmp_path):
    store = HistoryStore(tmp_path / 'dsm.sqlite')
    try:
        native = store.save_tournament('Gold Cup')
        store.save_team(native, 'A', ['44'])
        report = apply_hud_import(store, full_export(None, tournaments=[tournament()]))
        assert report['applied']
        assert len(store.tournaments()) == 2
        assert store.tournament_teams(native)[0]['accounts'] == ['44']
        assert len(store.tournament_analytics_data()) == 2
    finally:
        store.close()


@pytest.mark.parametrize('fmt', ['json', 'csv'])
def test_current_only_export_is_incomplete_observation_with_no_tournament(tmp_path, fmt):
    current = {'matchId': '456', 'rawTelemetry': {'matchId': '456', 'gameClock': '2:00',
        'final': True, 'winningSide': 3, 'teams': [{'side': 2, 'players': [
            {'name': 'P', '_accountId': 11, 'souls': '2k', 'kills': 0}]}]}}
    document = full_export(current)
    payload, _ = encode_export(document, fmt)
    store = HistoryStore(tmp_path / 'dsm.sqlite')
    try:
        report = apply_hud_import(store, payload)
        assert report['applied'] and report['matches'] == 1 and report['players'] == 1
        match = store.matches(include_incomplete=True)[0]
        assert match['match_id'] == '456' and not match['final'] and match['winning_side'] is None
        assert match['tournament_id'] is None
        assert match['players'][0]['souls'] == 2000 and match['players'][0]['kills'] == 0
        assert apply_hud_import(store, payload)['applied']
        assert len(store.matches(include_incomplete=True)) == 1
    finally:
        store.close()


def test_authoritative_confirmed_match_ignores_current_duplicate_and_same_name(tmp_path):
    current = {'matchId': '123', 'rawTelemetry': {'matchId': '123', 'teams': [
        {'side': 2, 'players': [{'name': '=Player', 'accountId': 55, 'kills': 900}]}]}}
    store = HistoryStore(tmp_path / 'dsm.sqlite')
    try:
        report = apply_hud_import(store, full_export(current, tournaments=[tournament()]))
        assert report['applied']
        assert len(store.matches()[0]['players']) == 2
        assert {p['account_id'] for p in store.matches()[0]['players']} == {'11', None}
    finally:
        store.close()


def test_current_without_valid_id_or_roster_is_not_imported():
    for current in ({'rawTelemetry': {'teams': []}}, {'matchId': '123', 'rawTelemetry': {'matchId': '456', 'teams': []}}):
        with pytest.raises(ValueError):
            parse_hud_import(full_export(current))


def test_known_hud_player_uuid_can_gain_account_id_without_duplicate_results(tmp_path):
    store = HistoryStore(tmp_path / 'dsm.sqlite')
    try:
        assert apply_hud_import(store, full_export(None, tournaments=[tournament()]))['applied']
        updated = deepcopy(tournament())
        updated['teams'][1]['players'][0]['accountId'] = '22'
        updated['teams'][1]['players'][0]['name'] = 'New name'
        assert apply_hud_import(store, full_export(None, tournaments=[updated]))['applied']
        assert {p['identity'] for p in store.matches()[0]['players']} == {'account:11', 'account:22'}
        assert store.hud_tournament_data()[0]['teams'][1]['players'][0]['accountId'] == '22'
    finally:
        store.close()


def test_current_then_confirmed_result_replaces_incomplete_duration_without_duplicate(tmp_path):
    store = HistoryStore(tmp_path / 'dsm.sqlite')
    try:
        raw = {'matchId': '123', 'gameClock': '5:00', 'teams': [{'side': 2, 'players': [
            {'name': 'Earlier', '_accountId': 11, 'kills': 0}]}]}
        assert apply_hud_import(store, full_export(raw))['applied']
        assert apply_hud_import(store, full_export(None, tournaments=[tournament()]))['applied']
        match = store.matches()[0]
        assert match['duration_seconds'] == 600 and len(match['players']) == 2 and match['winning_side'] == 2
    finally:
        store.close()


def test_incoming_conflict_against_native_confirmed_result_preserves_native_data(tmp_path):
    store = HistoryStore(tmp_path / 'dsm.sqlite')
    try:
        store.record_match({'matchId': '123', 'final': True, 'winningSide': 3, 'teams': [
            {'side': 2, 'players': [{'name': 'A', '_accountId': 11}]}]})
        report = apply_hud_import(store, full_export(None, tournaments=[tournament()]))
        assert not report['applied'] and report['conflicts']
        assert store.matches()[0]['winning_side'] == 3
        assert not store.tournaments()
    finally:
        store.close()


def test_archived_hud_roster_disables_native_inference_keeps_history_and_can_restore(tmp_path):
    store = HistoryStore(tmp_path / 'dsm.sqlite')
    try:
        initial = tournament()
        initial['teams'][1]['players'][0]['accountId'] = '22'
        assert apply_hud_import(store, full_export(None, tournaments=[initial]))['applied']
        local = store.matches()[0]['tournament_id']
        assert [r['accounts'] for r in store.tournament_teams(local)] == [['11'], ['22']]
        updated = deepcopy(initial)
        updated['teams'][0]['players'][0]['archived'] = True
        updated['teams'][1]['archived'] = True
        assert apply_hud_import(store, full_export(None, tournaments=[updated]))['applied']
        assert store.hud_tournament_data(local) == updated
        assert [r['accounts'] for r in store.tournament_teams(local)] == [[], []]
        assert [r['name'] for r in store.tournament_teams(local, active_only=True)] == ['A']
        assert len(store.matches()) == 1 and len(store.matches()[0]['players']) == 2
        # Older archives lacking the flag cannot restore an archived roster.
        assert apply_hud_import(store, full_export(None, tournaments=[initial]))['applied']
        assert store.hud_tournament_data(local) == updated
        restored = deepcopy(updated)
        restored['teams'][0]['players'][0]['archived'] = False
        restored['teams'][1]['archived'] = False
        assert apply_hud_import(store, full_export(None, tournaments=[restored]))['applied']
        assert [r['accounts'] for r in store.tournament_teams(local)] == [['11'], ['22']]
        assert len(store.matches()) == 1
    finally:
        store.close()


def test_account_only_hud_roster_uses_one_stat_identity_after_nickname_changes(tmp_path):
    from observer_assist.tournaments import TournamentStore
    with TournamentStore(tmp_path / 'hud.sqlite') as hud:
        tid = hud.create('Cup')
        left, right = hud.add_team(tid, 'A'), hud.add_team(tid, 'B')
        player_id = hud.add_player_by_account(tid, left, '11')
        hud.add_player_by_account(tid, right, '22')
        store = HistoryStore(tmp_path / 'dsm.sqlite')
        try:
            assert apply_hud_import(store, full_export(None, tournaments=[hud.get(tid)]))['applied']
            for match, name in [('123', 'First'), ('124', 'Second')]:
                snapshot = {'matchId': match, 'gameClock': '10:00', 'teams': [
                    {'side': 2, 'players': [{'name': name, '_accountId': 11, 'heroId': 1, 'kills': 2}]},
                    {'side': 3, 'players': [{'name': 'Opponent', '_accountId': 22, 'heroId': 2}]},
                ]}
                hud.record(tid, left, right, 2, snapshot)
                assert apply_hud_import(store, full_export(None, tournaments=[hud.get(tid)]))['applied']
            assert len(store.matches()) == 2
            assert {m['players'][0]['identity'] for m in store.matches()} == {'account:11'}
            data = store.hud_tournament_data()[0]
            assert data['teams'][0]['players'][0]['id'] == player_id
            assert data['teams'][0]['players'][0]['name'] == 'Second'
            assert data['teams'][0]['players'][0]['accountOnly'] is True
        finally:
            store.close()


def test_invalid_metric_does_not_replace_saved_matches_and_retry_imports_full_tournament(tmp_path):
    store = HistoryStore(tmp_path / 'dsm.sqlite')
    try:
        initial = tournament()
        first = full_export(None, tournaments=[initial])
        assert apply_hud_import(store, first)['applied']
        updated = deepcopy(initial)
        second = deepcopy(initial['matches'][0])
        second['id'], second['winner'] = '456', 3
        second['teamMetrics'] = {'2': {'structures': {'titan': False}},
                                 '3': {'structures': {'titan': True}}}
        updated['matches'].append(second)
        damaged = deepcopy(updated)
        damaged['matches'][1]['teamMetrics']['2']['structures']['titan'] = 99
        with pytest.raises(ValueError, match=r'456: teamMetrics\.2\.structures\.titan'):
            apply_hud_import(store, full_export(None, tournaments=[damaged]))
        # No invalid match is silently dropped and no prior confirmed result replaced.
        assert store.hud_tournament_data()[0] == initial
        assert len(store.matches()) == 1 and store.matches()[0]['winning_side'] == 2
        assert apply_hud_import(store, full_export(None, tournaments=[updated]))['new_matches'] == 1
        assert store.hud_tournament_data()[0] == updated
        winners = {row['match_id']: row['winning_side'] for row in store.matches()}
        assert winners == {'123': 2, '456': 3}
    finally:
        store.close()


def test_manual_archive_cannot_create_a_tournament_or_register_a_roster(tmp_path):
    import json
    from PySide6.QtWidgets import QApplication
    from PySide6.QtTest import QSignalSpy
    from stat_manager.qt_gold_import import GoldImportPanel
    from observer_assist.hud_export import full_export
    from observer_assist.tournaments import TournamentStore
    app = QApplication.instance() or QApplication([])
    hud = TournamentStore(tmp_path/'hud.sqlite3')
    stat = HistoryStore(tmp_path/'stat.sqlite3')
    try:
        cup = hud.create('Cup')
        team = hud.add_team(cup, 'From HUD')
        hud.add_player(cup, team, 'Player', '123')
        file = tmp_path/'from-hud.json'
        file.write_text(json.dumps(full_export(None, (), (hud.get(cup),))))
        dialog = GoldImportPanel(stat, str)
        done = QSignalSpy(dialog.finished)
        dialog.select_file(file)
        import time
        until = time.monotonic() + 3
        while dialog.busy and time.monotonic() < until:
            app.processEvents()
            time.sleep(.005)
        assert done.count() == 1
        assert dialog.document is None
        assert not dialog.apply_button.isEnabled()
        assert stat.tournaments() == []
    finally:
        hud.close()
        stat.close()
