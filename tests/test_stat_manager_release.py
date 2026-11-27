import json
from urllib.error import HTTPError
from urllib.request import urlopen

import pytest
from stat_manager.stat_manager import MatchState
from stat_manager.network_export import snapshot_payload, start_export, value_at


def test_stat_manager_understands_healing_from_hud_and_final_feed():
    state = MatchState()
    stats = {'teams': [{'side': 2, 'players': [
        {'name': 'A', 'heroHealing': 0, 'selfHealing': 10, 'objectiveDamage': 45},
        {'name': 'B', 'heroHealing': 99, 'healing': 80}]}]}
    state.update(stats)
    assert state.players[2][0]['healing'] == 0
    assert state.players[2][0]['objectiveDamage'] == 45
    assert state.players[2][1]['healing'] == 80


def test_stat_manager_exports_combined_snapshot_and_individual_values():
    snapshots = {'match': {'teams': [{'players': [{'heroHealing': 0}]}]}, 'heroes': {'teams': []}}
    payload = snapshot_payload(snapshots, [['Заголовок']])
    assert json.loads(json.dumps(payload)) == payload
    assert payload['sources'] == snapshots
    assert payload['table'] == [['Заголовок']]
    assert value_at(payload, '/sources/match/teams/0/players/0/heroHealing') == 0
    assert value_at(payload, '/sources/match/teams/0/players/-1') is None


def test_stat_manager_lan_provides_live_fields_with_its_own_token():
    current = snapshot_payload({'match': {'gameClock': '01:12'}}, [['Ник', 'Урон'], ['A', 0]])
    server = start_export('127.0.0.1/8', 'stat-key', lambda: current, port=0)
    try:
        with urlopen(server.data_url(), timeout=2) as response:
            assert json.load(response) == current
        field = server.data_url('/table/1/1')
        with urlopen(field, timeout=2) as response:
            assert json.load(response) == 0
        current = snapshot_payload({}, [])
        with urlopen(field, timeout=2) as response:
            assert json.load(response) is None
        with pytest.raises(HTTPError) as error:
            urlopen(field.replace('stat-key', 'hud-key'), timeout=2)
        assert error.value.code == 403
    finally:
        server.close()


def test_sourcetv_keeps_raw_stats_and_maps_player_columns():
    from stat_manager.source_tv import match_snapshot

    player = {'team': 2, 'name': 'Slate', 'heroId': 7, 'netWorth': 2000, 'heroHealing': 0,
              'selfHealing': 60, 'objectiveDamage': 49, 'kills': 2, 'deaths': 1, 'assists': 5}
    result = match_snapshot('2000', {'gameSeconds': 74.7, 'players': [player]})
    assert result['matchId'] == '2000' and result['gameClock'] == '01:14'
    row = result['teams'][0]['players'][0]
    assert row == {**player, 'souls': 2000, 'healing': 0}


def test_lan_panorama_collects_all_feeds_without_a_template(tmp_path, monkeypatch):
    from argparse import Namespace
    from threading import Event, Thread
    from urllib.parse import parse_qs, urlsplit

    from stat_manager import stat_manager

    stopped = Event()
    observed = {}
    match = {'matchId': '100', 'teams': [{'side': 2, 'players': [{'name': 'Slate', 'heroHealing': 3}]}]}
    items = {'/api/v1/stats': match, '/api/v1/hero-stats': {'items': []},
             '/api/v1/fight-recap': {'events': []}, '/api/v1/pov/match': {'panorama_slots': {}},
             '/api/v1/stats/all': {'telemetry': {'midBoss': 'alive'}, 'series': {'bestOf': 3}}}
    requests = []

    def poll(url, receive, *_args, **_kwargs):
        route = urlsplit(url)
        requests.append((route.path, parse_qs(route.query)))
        receive(items.get(route.path, {}))

    def observe(key, value):
        observed[key] = value
        if {'match', 'heroes', 'recap', 'pov', 'hud', 'panorama', 'table', 'players'} <= observed.keys():
            stopped.set()

    monkeypatch.setattr(stat_manager, 'poll_endpoint', poll)
    monkeypatch.setattr(stat_manager, 'match_events', lambda *_: None)
    args = Namespace(source='http://192.168.1.20:53558/api/v1/stats/all?token=test', match_id=None,
                     final_source='http://192.168.1.20:53558/legacy-results',
                     template=None, csv=None, sheet=None, archive=tmp_path / 'frames.jsonl',
                     hidden_king_side=3)
    worker = Thread(target=stat_manager.run, args=(args,), kwargs={'stop': stopped, 'observe': observe}, daemon=True)
    worker.start()
    try:
        assert stopped.wait(3), observed
    finally:
        stopped.set()
        worker.join(timeout=3)
    assert not worker.is_alive()
    assert dict(requests) == {route: {'token': ['test']} for route in items}
    assert observed['panorama'] == {'midBoss': 'alive'}
    assert observed['players'][0][1] == 'Slate' and observed['players'][0][-1] == 3


def test_incoming_fields_filter_and_sort_without_changing_export():
    from stat_manager.field_view import field_rows, visible_fields

    payload = snapshot_payload({
        'match': {'players': [{'name': 'Slate', 'heroHealing': value} for value in (10, -1.5, 2, '20')]},
        'panorama': {'players': [{'name': 'Slate', 'heroHealing': 4}]},
    }, [['Игрок'], ['Slate']])
    before = json.dumps(payload)
    rows = field_rows(payload)
    assert {row[0] for row in rows} == {'Матч', 'Panorama', 'Таблица'}
    filtered = visible_fields(rows, 'slate отхил', 'Матч', 2)
    assert [row[2] for row in filtered] == ['-1.5', '2', '10', '"20"']
    assert [row[3] for row in visible_fields(rows, 'slate отхил', 'Матч', 2, True)] == [
        row[3] for row in reversed(filtered)
    ]
    assert json.dumps(payload) == before
