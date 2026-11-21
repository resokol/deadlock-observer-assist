import json
from time import monotonic, sleep
from urllib.request import urlopen

from observer_assist.hero_stats import HeroStatistics
from observer_assist.hud_packages import HudPackages
from observer_assist.panorama_hud_mode import PanoramaTelemetryServer


def roster():
    return {
        'status': 'live', 'matchId': '123', 'gameClock': '09:41', 'teams': [
            {'side': side, 'players': [
                {'name': str(hero), 'heroId': hero, '_accountId': 5000 + hero, 'lane': 1,
                 'heroDamage': 3700 + hero, 'rank': 34} for hero in heroes
            ]}
            for side, heroes in [(2, (3, 6)), (3, (7, 2))]
        ],
    }


def test_history_lookup_is_opt_in_and_only_sends_account_and_hero_ids():
    calls = []

    def api(path, **query):
        calls.append((path, query))
        if path == '/analytics/lane-matchup-stats':
            return [{'hero_ids': [3, 6], 'enemy_hero_ids': [2, 7], 'sample_time_s': 900,
                     'matches_played': 10, 'wins': 4, 'sample_matches': 9, 'net_worth_diff': 144}]
        return [
            {'account_id': 5003, 'hero_id': 3, 'matches_played': 4, 'wins': 3,
             'total_player_damage': 6400, 'networth_per_min': 1212, 'crit_shot_rate': .17, 'accuracy': .53},
            {'account_id': 5003, 'hero_id': 7, 'matches_played': 99, 'wins': 80},
        ]

    stats = HeroStatistics(api)
    snapshot = roster()

    def waiting_for(predicate):
        deadline = monotonic() + 2
        while monotonic() < deadline:
            result = stats.state(snapshot)
            if predicate(result):
                return result
            sleep(.01)
        raise AssertionError('Expected results did not arrive')

    initial = waiting_for(lambda data: data['lanes'][0].get('soulsDiff15') == 144)
    assert initial['historyStatus'] == 'disabled'
    assert initial['teams'][0]['players'][0]['history'] is None
    assert initial['teams'][0]['players'][0]['heroDamage'] == 3703
    assert initial['teams'][0]['players'][0]['rank'] == 'Acolyte 4'
    assert len(calls) == 1
    assert 'account_ids' not in calls[0][1]
    assert calls[0][1]['hero_ids'] == '3,6'
    assert calls[0][1]['enemy_hero_ids'] == '2,7'

    stats.enable_history(True)
    loaded = waiting_for(lambda data: data['historyStatus'] == 'ready')
    assert calls[-1] == ('/players/hero-stats', {'account_ids': '5002,5003,5006,5007', 'hero_ids': '2,3,6,7'})
    assert loaded['teams'][0]['players'][0]['history'] == {
        'matches': 4, 'winRate': .75, 'avgHeroDamage': 1600,
        'soulsPerMinute': 1212, 'headshotRate': .17, 'accuracy': .53,
    }
    assert loaded['teams'][1]['players'][0]['history'] is None
    stats.enable_history(False)
    off = stats.state(snapshot)
    assert off['historyStatus'] == 'disabled'
    assert off['teams'][0]['players'][0]['history'] is None
    assert len(calls) == 2


def test_graphic_and_existing_json_keep_steam_ids_internal(tmp_path):
    bridge = PanoramaTelemetryServer(port=0, packages=HudPackages(tmp_path))
    sample = roster()
    for team in sample['teams']:
        for row in team['players']:
            row.pop('lane')  # Keep this HTTP test offline.
    try:
        bridge.publish(sample)
        for endpoint in ('/doa-telemetry', '/api/v1/stats', '/api/v1/hero-stats'):
            with urlopen(bridge.url + endpoint, timeout=2) as response:
                text = response.read().decode()
            assert '_accountId' not in text
            assert '5003' not in text
            assert json.loads(text)['teams'][0]['players'][0]['heroDamage'] == 3703
        for path in ('/hero-stats/', '/hero-stats/hero-stats.js', '/hero-stats/hero-stats.css'):
            with urlopen(bridge.url + path, timeout=2) as response:
                assert response.read()
        with urlopen(bridge.url + '/api/v1/hero-stats?preview=1', timeout=2) as response:
            preview = json.load(response)
        assert len(preview['lanes']) == 3
        assert sum(len(team['players']) for team in preview['teams']) == 12
    finally:
        bridge.close()
