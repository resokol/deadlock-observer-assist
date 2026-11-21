import json
from urllib.error import HTTPError
from urllib.request import urlopen

import pytest

from observer_assist.broadcast_tables import BROADCAST_ROUTES, broadcast_rows
from observer_assist.hud_packages import HudPackages
from observer_assist.match_stats import StatsLanServer, match_stats
from observer_assist.panorama_hud_mode import PanoramaTelemetryServer


@pytest.fixture
def live():
    return {
        'gameClock': '15:02', 'sampledAt': 320, 'midBossTimer': '1:20',
        'teams': [
            {'side': 2, 'kills': 0, 'netWorth': '33.8k', 'players': [
                {'name': 'Волк & Лис', 'hero': 'Haze', 'kills': 0, 'deaths': 1, 'assists': 4,
                 'heroId': 3, '_accountId': 61704, 'heroDamage': 1200, 'lane': 1},
            ]},
            {'side': 3, 'kills': 7, 'players': [{'name': 'Олег', 'hero': 'Pocket', 'heroId': 5, 'lane': 1}]},
        ],
        'selected': {
            'player': 'Волк & Лис', 'hp': 0, 'maxHp': 1337,
            'abilitySlots': [{'name': 'Способность', 'key': '1', 'cooldown': 0}],
            'itemSlots': [{'name': 'Предмет', 'id': 19, 'cooldown': 3.5}],
        },
    }


def test_table_columns_and_slots_remain_stable_between_matched_and_waiting_data(live):
    stats = match_stats(live)
    heroes = {
        'historyStatus': 'ready',
        'teams': [
            {'side': 2, 'players': [
                {'name': 'Волк & Лис', 'hero': 'Haze', 'heroId': 3, 'rank': 'Acolyte 4',
                 'history': {'winRate': .745, 'accuracy': 0, 'matches': 28}},
            ]},
            {'side': 3, 'players': [{'name': 'Олег', 'hero': 'Pocket', 'heroId': 5}]},
        ],
        'lanes': [{'id': 1, 'amber': [3, 6], 'sapphire': [5, 7],
                   'winRate': .51, 'matches': 12, 'soulsDiff15': -93.4}],
    }
    waiting_heroes = {'historyStatus': 'waiting', 'teams': [], 'lanes': []}
    tables = {}
    for name, count in [('match', 1), ('players', 12), ('lanes', 3), ('loadout', 16)]:
        rows = broadcast_rows(name, stats, heroes)
        waiting = broadcast_rows(name, match_stats(None), waiting_heroes)
        assert len(rows) == len(waiting) == count
        assert all(list(row) == list(rows[0]) for row in rows + waiting)
        assert all(isinstance(cell, str) for row in rows + waiting for cell in row.values())
        assert all(row['status'] == 'waiting' for row in waiting)
        assert '_accountId' not in json.dumps(rows) and '61704' not in json.dumps(rows)
        tables[name] = rows

    match = tables['match'][0]
    assert (match['amber_kills'], match['clock_seconds'], match['observed_hp']) == ('0', '902', '0')
    player = tables['players'][0]
    assert player['player_name'] == 'Волк & Лис' and player['observed'] == '1'
    assert (player['hero_win_rate_pct'], player['hero_accuracy_pct'], player['hero_headshot_rate_pct']) == ('74.5', '0.0', '')
    assert tables['players'][1]['occupied'] == '0'
    assert tables['players'][6]['player_number'] == '7' and tables['players'][6]['player_name'] == 'Олег'
    assert tables['lanes'][0]['amber_hero_1_name'] == 'Haze'
    assert tables['lanes'][0]['amber_souls_diff_at_15'] == '-93.4'
    assert tables['loadout'][0]['cooldown_seconds'] == '0'
    assert tables['loadout'][8]['cooldown_seconds'] == '3.5'


def test_tabular_sources_serve_same_json_on_local_and_authenticated_lan_ports(tmp_path, live):
    host = PanoramaTelemetryServer(port=0, packages=HudPackages(tmp_path))
    lan = StatsLanServer('127.0.0.1/8', 'test-key', host.stats, port=0, broadcast=host.broadcast_stats)
    try:
        host.telemetry = live
        for path in BROADCAST_ROUTES:
            with urlopen(host.url + path, timeout=2) as response:
                local = json.load(response)
            with urlopen(lan.broadcast_url(path), timeout=2) as response:
                assert response.headers.get_content_type() == 'application/json'
                assert json.load(response) == local
            with pytest.raises(HTTPError) as failure:
                urlopen(f'http://127.0.0.1:{lan.port}' + path, timeout=2)
            assert failure.value.code == 403
        host.telemetry = None
        with urlopen(lan.broadcast_url('/api/v1/broadcast/players') + '&preview=1', timeout=2) as response:
            rows = json.load(response)
        assert len(rows) == 12 and rows[0]['status'] == 'waiting'
        assert rows[0]['player_name'] == '' and rows[0]['kills'] == ''
    finally:
        lan.close()
        host.close()
