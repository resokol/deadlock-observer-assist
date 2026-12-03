from observer_assist.fight_recap import FightRecap
from observer_assist.hud_packages import HudPackages
from observer_assist.match_stats import StatsLanServer
from observer_assist.panorama_hud_mode import PanoramaTelemetryServer

import json
from urllib.error import HTTPError
from urllib.request import urlopen

import pytest


def clock(seconds):
    return f'{seconds // 60}:{seconds % 60:02}'


def sample(seconds, events=(), *, damage=None, source=(), damage_clock=None):
    names = ((2, ('A', 'B')), (3, ('C', 'D')))
    return {
        'gameClock': clock(seconds),
        'teams': [{'side': side, 'players': [
            {'name': name, 'hero': name, 'heroId': ord(name), 'heroDamage': (damage or {}).get(name)}
            for name in players]} for side, players in names],
        'events': list(events),
        '_fightSource': {'gameSeconds': damage_clock, 'events': list(source)},
    }


def kill(identifier, seconds, actor, target, souls=None):
    return {'id': identifier, 'kind': 'kill', 'gameClock': clock(seconds),
            'actor': actor, 'target': target, 'souls': souls}


def test_native_recap_publishes_on_first_kill_and_finalizes_on_game_clock():
    fights = FightRecap()
    events = [kill('a', 30, 'A', 'C', 200), kill('b', 37, 'C', 'B', 250), kill('c', 40, 'B', 'D')]
    fights.observe(sample(30, events), 'one')
    assert [event['id'] for event in fights.state()['recap']['events']] == ['a']
    for seconds in (37, 37, 40, 43, 43):
        fights.observe(sample(seconds, events), 'one')
        recap = fights.state()['recap']
        assert recap and recap['phase'] == 'provisional'
        assert recap['id'] == 'a'
        assert recap['windowEndSeconds'] == seconds
    fights.observe(sample(44, events), 'one')
    assert fights.state()['recap']['phase'] == 'final'
    recap = fights.state({'A': 'Alias'})['recap']
    assert (recap['firstKillSeconds'], recap['lastKillSeconds']) == (30, 40)
    assert recap['winnerSide'] == 2
    assert [team['kills'] for team in recap['teams']] == [2, 1]
    assert [team['soulsFromKills'] for team in recap['teams']] == [None, 250]
    assert recap['teams'][0]['players'][0]['assists'] is None
    assert recap['events'][0]['actor']['displayName'] == 'Alias'
    assert 'assists' not in recap['events'][0], 'native kills do not prove zero assists'
    fights.observe(sample(80, events + [kill('d', 65, 'A', 'C')]), 'one')
    assert fights.state()['recap']['id'] == recap['id']
    fights.observe(sample(81, events), 'two')
    assert fights.state()['recap'] is None


def test_links_native_kills_to_delayed_source_and_uses_in_window_counter_deltas():
    fights = FightRecap()
    events = [kill('a', 40, 'A', 'C', 123), kill('b', 49, 'C', 'A', 456)]
    relay = {'id': 'relay-a', 'kind': 'kill', 'gameSeconds': 41,
             'killer': {'team': 2, 'name': 'A'}, 'victim': {'team': 3, 'name': 'C'},
             'assists': [{'team': 2, 'name': 'B'}], 'souls': 999}
    fights.observe(sample(35, damage={'A': 1200, 'B': 500}, damage_clock=34), 'one')
    fights.observe(sample(49, events), 'one')
    fights.observe(sample(61, events, source=[relay]), 'one')
    recap = fights.state()['recap']
    assert len(recap['events']) == 2
    assert recap['events'][0]['souls'] == 123
    assert recap['events'][0]['assists'] == [{'side': 2, 'name': 'B', 'hero': 'B', 'heroId': ord('B')}]
    assert fights.state({'B':'Broadcast B'})['recap']['events'][0]['assists'][0]['displayName'] == 'Broadcast B'
    assert 'assists' not in recap['events'][1]
    assert recap['winnerSide'] is None
    assert recap['teams'][0]['players'][1]['assists'] == 1
    assert recap['teams'][0]['players'][0]['heroDamage'] is None
    fights.observe(sample(64, events, source=[relay], damage={'A': 2000, 'B': 650}, damage_clock=53), 'one')
    assert [p['heroDamage'] for p in fights.state()['recap']['teams'][0]['players']] == [800, 150]


def test_clock_rewind_clears_a_fight_and_unlinked_kills_stay_separate():
    fights = FightRecap()
    events = [kill('a', 5, 'A', 'C'), kill('b', 18, 'A', 'D')]
    fights.observe(sample(35, events), None)
    assert [e['id'] for e in fights.state()['recap']['events']] == ['b']
    fights.observe(sample(40, events + [kill('c', 25, 'B', 'C')]), None)
    assert [e['id'] for e in fights.state()['recap']['events']] == ['c']
    fights.observe(sample(50, [kill('d', 33, 'D', 'B')]), None)
    assert fights.state()['recap']
    fights.observe(sample(12), None)
    assert fights.state()['recap'] is None


def test_standalone_page_and_lan_stream(tmp_path):
    bridge = PanoramaTelemetryServer(port=0, packages=HudPackages(tmp_path))
    lan = StatsLanServer('127.0.0.1/8', 'test-key', bridge.stats, port=0,
                         fight_snapshot=bridge.fight_recap, assets=bridge.stats_asset, stream=bridge.events)
    route = '/api/v1/fight-recap'
    try:
        with urlopen(bridge.url + route + '?preview=1', timeout=2) as response:
            assert json.load(response)['recap']['winnerSide'] == 3
        for path in ('/fight-recap/', '/fight-recap/fight-recap.css', '/fight-recap/fight-recap.js'):
            with urlopen(bridge.url + path, timeout=2) as response:
                assert response.read()
        with urlopen(lan.graphic_url('/fight-recap/'), timeout=2) as response:
            assert b'Fight Recap' in response.read()
            assert response.headers['Referrer-Policy'] == 'no-referrer'
        origin = f'http://127.0.0.1:{lan.port}'
        with pytest.raises(HTTPError) as failure:
            urlopen(origin + route + '/events', timeout=2)
        assert failure.value.code == 403
        kills = [kill('a', 25, 'A', 'C'), kill('b', 31, 'A', 'D')]
        bridge.publish(sample(31, kills), match_id='141000001')
        with urlopen(origin + route + '/events?token=test-key', timeout=2) as response:
            assert response.headers.get_content_type() == 'text/event-stream'
            live = json.loads(response.readline().removeprefix(b'data: '))
            assert live['recap']['teams'][0]['kills'] == 2
            assert live['recap']['phase'] == 'provisional'
            assert live['matchId'] == '141000001'
        with urlopen(bridge.url + '/doa-telemetry', timeout=2) as response:
            assert '_fightSource' not in json.load(response)
    finally:
        lan.close()
        bridge.close()

def test_continuation_after_quiet_and_delayed_earlier_relay_keep_first_published_id():
    fights = FightRecap()
    initial = [kill('first', 40, 'A', 'C'), kill('second', 42, 'B', 'C')]
    fights.observe(sample(46, initial), 'match')
    assert fights.state()['recap']['phase'] == 'final'
    relay = {'id': 'earlier', 'kind': 'kill', 'gameSeconds': 37,
             'killer': {'team': 3, 'name': 'D'}, 'victim': {'team': 2, 'name': 'A'}}
    fights.observe(sample(50, initial + [kill('third', 50, 'C', 'B')], source=[relay]), 'match')
    recap = fights.state()['recap']
    assert (recap['id'], recap['phase']) == ('first', 'provisional')
    assert [row['id'] for row in recap['events']] == ['earlier', 'first', 'second', 'third']
    fights.observe(sample(54), 'match')
    assert fights.state()['recap']['phase'] == 'final'


def test_provisional_damage_waits_for_a_counter_sample_covering_the_last_kill():
    fights = FightRecap()
    fights.observe(sample(34, damage={'A': 500}, damage_clock=34), 'one')
    kills = [kill('a', 40, 'A', 'C'), kill('b', 42, 'A', 'D')]
    fights.observe(sample(42, kills, damage={'A': 800}, damage_clock=41), 'one')
    player = lambda: fights.state()['recap']['teams'][0]['players'][0]
    assert player()['heroDamage'] is None
    fights.observe(sample(42, kills, damage={'A': 1000}, damage_clock=42), 'one')
    assert player()['heroDamage'] == 500


def test_same_native_event_can_gain_confirmed_souls_without_reordering_timeline():
    fights = FightRecap()
    events = [kill('a', 40, 'A', 'C'), kill('b', 42, 'A', 'D', 222)]
    fights.observe(sample(42, events), 'one')
    before = fights.state()['recap']
    assert before['events'][0]['souls'] is None
    updated = [{**events[0], 'souls':111}, events[1]]
    fights.observe(sample(43, updated), 'one')
    after = fights.state()['recap']
    assert [event['id'] for event in after['events']] == ['a','b']
    assert [event['gameSeconds'] for event in after['events']] == [40,42]
    assert after['events'][0]['souls'] == 111
    assert after['teams'][0]['soulsFromKills'] == 333
    assert 'assists' not in after['events'][0]


def test_late_attach_recovers_only_current_match_history_without_replaying_it():
    fights = FightRecap()
    def relay(match, second, victim):
        return {'id': f'{match}:kill:{second}:0', 'kind': 'kill', 'gameSeconds': second,
                'killer': {'name':'A','team':2}, 'victim': {'name':victim,'team':3}, 'assists':[]}
    events = [relay('old', 125, 'C'), relay('old', 126, 'D'), relay('current', 10, 'C'), relay('current', 16, 'D')]
    for seconds in (130, 131, 132):
        fights.observe(sample(seconds, source=events), 'current')
        recap = fights.state()['recap']
        assert [e['gameSeconds'] for e in recap['events']] == [10, 16]
        assert recap['phase'] == 'final'


def test_partial_helper_coverage_reports_a_lower_bound_not_an_exact_total():
    fights = FightRecap()
    relay = {'id':'first', 'kind':'kill', 'gameSeconds':4, 'killer':{'name':'A','team':2},
             'victim':{'name':'C','team':3}, 'assists':[{'name':'B','team':2}]}
    fights.observe(sample(8, [kill('second', 7, 'A', 'D')], source=[relay]), 'one')
    rows = {p['name']:p for p in fights.state()['recap']['teams'][0]['players']}
    assert rows['B']['assists'] == 1 and rows['B']['assistsComplete'] is False
    assert rows['A']['assists'] == 0 and rows['A']['assistsComplete'] is True
