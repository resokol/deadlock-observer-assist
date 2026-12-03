"""HUD canonical match confirmation safely reconciles local observations."""
from copy import deepcopy
from contextlib import closing

import pytest

from observer_assist.hud_export import full_export, encode_export
from stat_manager.history import HistoryStore
from stat_manager.hud_import import apply_hud_import, preview_hud_import

MATCH = '148028544'


def document(*, heroes=(1, 2)):
    return full_export(None, tournaments=[{
        'id': 'cup-id', 'name': 'Gold Cup',
        'teams': [
            {'id': 'a-id', 'name': 'A', 'players': [
                {'id': 'p-id', 'name': 'Player', 'accountId': '11'},
                {'id': 'r-id', 'name': 'Another', 'accountId': '12'}]},
            {'id': 'b-id', 'name': 'B', 'players': [
                {'id': 'q-id', 'name': 'Opponent', 'accountId': '22'}]}],
        'matches': [{'id': MATCH, 'left': 'a-id', 'right': 'b-id',
                     'winner': 2, 'durationSeconds': 600,
                     'players': [
                         {'playerId': 'p-id', 'side': 2, 'hero': heroes[0], 'kills': 4},
                         {'playerId': 'r-id', 'side': 2, 'hero': heroes[1], 'kills': 3},
                         {'playerId': 'q-id', 'side': 3, 'hero': 3, 'kills': 1}]}]}])


def observe(store, players, *, final=False, stamp=1):
    return store.record_match({'matchId': MATCH, 'gameClock': '10:00',
                               'final': final, 'winningSide': 2,
                               'teams': [{'side': 2, 'players': players}]},
                              observed_at=stamp)


@pytest.mark.parametrize('final, expected_kills', [(False, 4), (True, 8)])
def test_identified_by_unique_hero_archives_local_measurements(tmp_path, final, expected_kills):
    with closing(HistoryStore(tmp_path / 'history.sqlite')) as store:
        observe(store, [{'name': 'Old nickname', 'heroId': 1, 'kills': 8,
                         'heroDamage': 932}], final=final)
        payload = document()
        preview = preview_hud_import(store, payload)
        assert not preview['conflicts'], preview
        assert not store.unidentified_results()
        assert not store.tournaments()
        report = apply_hud_import(store, payload)
        assert report['applied'], report
        original = store.unidentified_results(MATCH)
        assert len(original) == 1
        assert original[0]['confirmedIdentity'] == 'account:11'
        assert original[0]['player']['name'] == 'Old nickname'
        assert original[0]['player']['kills'] == 8
        assert original[0]['player']['hero_damage'] == 932
        players = {p['identity']: p for p in store.matches()[0]['players']}
        assert set(players) == {'account:11', 'account:12', 'account:22'}
        assert players['account:11']['kills'] == expected_kills
        assert players['account:11']['hero_damage'] == 932
        assert apply_hud_import(store, payload)['applied']
        assert store.unidentified_results(MATCH) == original
        assert {p['identity']: p for p in store.matches()[0]['players']} == players


def test_same_nicknames_and_ambiguous_heroes_are_never_joined(tmp_path):
    with closing(HistoryStore(tmp_path / 'history.sqlite')) as store:
        observe(store, [{'name': 'Player', 'heroId': 1, 'heroDamage': 971},
                        {'name': 'Another', 'heroId': 1, 'heroDamage': 972},
                        {'name': 'Player', 'heroDamage': 973}])
        report = apply_hud_import(store, document())
        assert report['applied'], report
        archive = store.unidentified_results(MATCH)
        assert len(archive) == 3
        assert all(row['confirmedIdentity'] is None for row in archive)
        assert {row['player']['hero_damage'] for row in archive} == {971, 972, 973}
        players = store.matches()[0]['players']
        assert len(players) == 3
        assert all(p['hero_damage'] is None for p in players)


def test_conflicting_known_steam_id_does_not_disappear(tmp_path):
    with closing(HistoryStore(tmp_path / 'history.sqlite')) as store:
        observe(store, [{'name': 'Player', 'accountId': 91, 'heroId': 1, 'kills': 9}])
        before = deepcopy(store.matches(include_incomplete=True))
        report = apply_hud_import(store, document())
        assert report['conflicts'] and not report['applied'], report
        assert store.matches(include_incomplete=True) == before
        assert not store.tournaments()
        assert not store.unidentified_results()


@pytest.mark.parametrize('action', ['deleted', 'edited'])
def test_local_changes_are_not_recreated_or_overwritten(tmp_path, action):
    with closing(HistoryStore(tmp_path / 'history.sqlite')) as store:
        if action == 'edited':
            observe(store, [{'name': 'Player', 'heroId': 1, 'kills': 9}])
        store._db.execute('INSERT INTO history_local_changes VALUES(?,?,?)',
                          (MATCH, action, 1))
        store._db.commit()
        before = deepcopy(store.matches(include_incomplete=True))
        payload = document()
        tournament = payload['tournaments'][0]
        additional = deepcopy(tournament['matches'][0])
        additional['id'] = '148028545'
        tournament['matches'].append(additional)
        for preview in (True, False):
            report = (preview_hud_import if preview else apply_hud_import)(store, payload)
            assert not report['conflicts'], report
            assert report['skipped_local_matches'] == [{'match_id': MATCH, 'action': action}]
            assert report['applied'] is (not preview)
        after = store.matches(include_incomplete=True)
        assert [m for m in after if m['match_id'] == MATCH] == before
        assert any(m['match_id'] == additional['id'] for m in after)
        assert len(store.hud_tournament_data()[0]['matches']) == 1


def test_later_native_final_cannot_reinsert_anonymous_or_overwrite_confirmed(tmp_path):
    with closing(HistoryStore(tmp_path / 'history.sqlite')) as store:
        observe(store, [{'name': 'Old nickname', 'heroId': 1, 'heroDamage': 932}])
        assert apply_hud_import(store, document())['applied']
        before = deepcopy(store.matches()[0]['players'])
        observe(store, [{'name': 'New nickname', 'heroId': 1, 'kills': 99},
                        {'name': 'Another', 'heroId': 2, 'accountId': 12,
                         'kills': 99}], final=True, stamp=1000000000000)
        assert store.matches()[0]['players'] == before
        assert apply_hud_import(store, document())['applied']
        assert len(store.matches()[0]['players']) == 3


def test_csv_roundtrip_archives_durable_observations_and_never_matches_across_sides(tmp_path):
    filename = tmp_path / 'history.sqlite'
    with closing(HistoryStore(filename)) as store:
        # Hero 3 is confirmed on the other side, not this side.
        observe(store, [{'name': 'Opponent', 'heroId': 3, 'kills': 99},
                        {'name': 'Other nickname', 'heroId': 2, 'assists': 7}])
        payload, _ = encode_export(document(), 'csv')
        assert apply_hud_import(store, payload)['applied']
    with closing(HistoryStore(filename)) as store:
        archive = {row['player']['hero_id']: row for row in store.unidentified_results(MATCH)}
        assert archive['3']['confirmedIdentity'] is None
        assert archive['3']['player']['kills'] == 99
        assert archive['2']['confirmedIdentity'] == 'account:12'
        players = {p['identity']: p for p in store.matches()[0]['players']}
        assert players['account:22']['kills'] == 1
        assert players['account:12']['assists'] == 7
