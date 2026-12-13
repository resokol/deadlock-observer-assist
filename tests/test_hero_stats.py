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


def test_tournament_shot_rates_use_only_exact_completed_match_metadata(tmp_path):
    from observer_assist.tournaments import TournamentHistory, TournamentStore

    current = roster()
    # Record one actual tournament match missing native shot counters, and
    # one with known counters. Historical hero differs from the current one.
    with TournamentStore(tmp_path / 'cup.sqlite') as store:
        tid = store.create('Cup')
        left, right, _ = store.import_match(tid, current)
        store.record(tid, left, right, 2, {**current, 'matchId': '108575009'})
        later = roster()
        later['teams'][0]['players'][0].update(accuracy=.5, headshotRate=.1)
        store.record(tid, left, right, 3, {**later, 'matchId': '108575010'})
        history = TournamentHistory(store.get(tid), left, right)

    current['teams'][0]['players'][0]['heroId'] = 99
    calls = []
    def metadata(match_id):
        calls.append(match_id)
        if match_id == '108575010':
            # Must not substitute an unrelated/wrong match, even if counters exist.
            return {'match_info': {'match_id': 777, 'duration_s': 581, 'players': []}}
        return {'match_info': {'match_id': int(match_id), 'duration_s': 581, 'players': [
            {'account_id': 5003, 'hero_id': 3, 'team': 0, 'stats': [
                {'time_stamp_s': 580, 'shots_hit': 0, 'shots_missed': 50, 'hero_bullets_hit': 50, 'hero_bullets_hit_crit': 0},
                {'time_stamp_s': 581, 'net_worth':11620, 'shots_hit': 75, 'shots_missed': 25, 'hero_bullets_hit': 25, 'hero_bullets_hit_crit': 5},
            ]},
            {'account_id': 5006, 'hero_id': 6, 'team': 1, 'stats': [
                {'time_stamp_s': 581, 'shots_hit': 60, 'shots_missed': 40, 'hero_bullets_hit': 10, 'hero_bullets_hit_crit': 3},
            ]},
            {'account_id': 5007, 'hero_id': 7, 'team': 1, 'stats': [
                {'time_stamp_s': 581, 'net_worth':5810, 'shots_hit': 0, 'shots_missed': 25, 'hero_bullets_hit': 0, 'hero_bullets_hit_crit': 0},
            ]},
            {'account_id': 5002, 'hero_id': 2, 'team': 1, 'stats': [
                {'time_stamp_s': 580, 'shots_hit': 10, 'shots_missed': 20, 'hero_bullets_hit': 5, 'hero_bullets_hit_crit': 1},
            ]},
        ]}}

    stats = HeroStatistics(lambda *a, **kw: [], match_metadata=metadata)
    stats.set_tournament_history(history)
    assert stats.state(current)['historyStatus'] == 'disabled'
    assert not calls
    stats.enable_history(True)
    deadline = monotonic() + 3
    while monotonic() < deadline:
        rows = stats.state(current)['teams']
        if rows[0]['players'][0]['history']['accuracy'] == .625:
            break
        sleep(.01)
    assert rows[0]['players'][0]['history']['accuracy'] == .625
    assert rows[0]['players'][0]['history']['soulsPerMinute'] == 1200
    assert rows[0]['players'][0]['history']['soulsSamples'] == 1
    assert rows[1]['players'][0]['history']['soulsPerMinute'] == 600
    assert rows[0]['players'][1]['history']['soulsPerMinute'] is None
    assert abs(rows[0]['players'][0]['history']['headshotRate'] - .15) < 1e-9
    assert rows[0]['players'][0]['history']['shotSamples'] == {'accuracy': 2, 'headshotRate': 2}
    assert rows[0]['players'][1]['history']['accuracy'] is None  # Wrong side on same account+hero.
    assert rows[1]['players'][0]['history']['accuracy'] == 0  # Real zero, not missing.
    assert rows[1]['players'][0]['history']['headshotRate'] is None  # No denominator.
    assert rows[1]['players'][1]['history']['accuracy'] is None  # No final sample.
    for _ in range(5):
        stats.state(current)
    assert calls.count('108575009') == 1
    assert calls.count('108575010') <= 1


def test_tournament_shot_rates_exact_account_and_side_when_native_hero_id_missing(tmp_path):
    from observer_assist.tournaments import TournamentHistory, TournamentStore
    frame = roster()
    frame['teams'][0]['players'][0].pop('heroId')
    frame['teams'][0]['players'][0]['hero'] = 'Haze'
    with TournamentStore(tmp_path / 'missing-hero.sqlite') as store:
        tid = store.create('Cup')
        left, right, _ = store.import_match(tid, frame)
        store.record(tid, left, right, 2, {**frame, 'matchId': '108575009'})
        history = TournamentHistory(store.get(tid), left, right)
    assert '108575009' in history.shot_metadata_ids(frame)
    exact = {'108575009': {(5003, 3, 2): {'accuracy': .25}, (5003, 7, 3): {'accuracy': .6}}}
    assert history.history(frame, shot_rates=exact)[(5003, 'haze')]['accuracy'] is None  # ambiguous official account
    exact['108575009'].pop((5003, 7, 3))
    assert history.history(frame, shot_rates=exact)[(5003, 'haze')]['accuracy'] == .25


def test_player_card_current_match_damage_rates_and_missing_data_are_distinct():
    stats = HeroStatistics(lambda *a, **kw: [])
    snapshot = roster()
    snapshot['selected'] = {'player':'3'}
    snapshot['gameClock'] = '10:00'
    snapshot['teams'][0]['players'][0]['heroDamage'] = 12000
    player = stats.player_card(snapshot)['player']
    assert player['matchDamagePerMinute'] == 1200
    assert player['matchDps'] == 20
    snapshot['teams'][0]['players'][0]['heroDamage'] = 0
    assert stats.player_card(snapshot)['player']['matchDps'] == 0
    snapshot['teams'][0]['players'][0].pop('heroDamage')
    assert 'matchDps' not in stats.player_card(snapshot)['player']
    snapshot['teams'][0]['players'][0]['heroDamage'] = 12000
    snapshot['gameClock'] = '00:00'
    assert 'matchDps' not in stats.player_card(snapshot)['player']


def test_current_card_result_uses_confirmed_side_not_kda():
    stats = HeroStatistics(lambda *a, **kw: [])
    frame = roster()
    frame['selected']={'player':'3'}
    frame['teams'][0]['players'][0].update(kills=2,deaths=0,assists=0)
    assert stats.player_card(frame)['player']['matchStatus']=='live'
    frame.update(final=True)
    for winner, label in ((None,'unknown'),(3,'lost'),(2,'won')):
        frame['winningSide']=winner
        assert stats.player_card(frame)['player']['matchStatus']==label


def test_missing_terminal_data_retries_without_erasing_measured_values():
    from observer_assist.hero_stats import _MatchShotLookup
    sample = {'account_id':5003,'hero_id':3,'team':0,'stats':[
        {'time_stamp_s':600,'net_worth':12000,'shots_hit':3,'shots_missed':1},
        {'time_stamp_s':599,'net_worth':11000}]}
    documents = [{'match_info':{'match_id':101,'duration_s':600,'players':[sample]}}]
    def fetch(mid):
        if not documents:
            raise TimeoutError
        return documents.pop()
    provider = _MatchShotLookup(fetch)
    for _ in range(2):
        provider._load(['101'])
        assert provider.get(['101'])['101'][(5003,3,2)] == {'soulsPerMinute':1200,'accuracy':.75}
