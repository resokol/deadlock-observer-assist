import json
from time import monotonic, sleep
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest

from observer_assist.hero_stats import HeroStatistics
from observer_assist.hud_packages import HudPackages
from observer_assist.match_stats import StatsLanServer
from observer_assist.panorama_hud_mode import PanoramaTelemetryServer


def read(url):
    with urlopen(url, timeout=2) as response:
        return json.load(response), response.headers


def test_local_graphic_and_lan_share_live_snapshots_but_preview_remains_local(tmp_path):
    bridge = PanoramaTelemetryServer(port=0, packages=HudPackages(tmp_path))
    export = StatsLanServer('127.0.0.1/8', 'test-token', bridge.stats, port=0)
    try:
        with urlopen(bridge.url + '/stats/', timeout=2) as response:
            assert b'id="board"' in response.read()
        for asset in ('stats.css', 'stats.js'):
            with urlopen(bridge.url + '/stats/' + asset, timeout=2) as response:
                assert response.read()
        preview, _ = read(bridge.url + '/api/v1/stats?preview=1')
        assert preview['status'] == 'live'
        waiting, _ = read(export.url + '&preview=1')
        assert waiting['status'] == 'waiting'
        assert waiting['teams'] == []

        with urlopen(bridge.url + '/api/v1/stats/events', timeout=2) as stream:
            def event():
                line = stream.readline()
                assert line.startswith(b'data: ')
                assert stream.readline() == b'\n'
                return json.loads(line[6:])

            assert event() == waiting
            frame = {
                'gameClock': '18:03', 'sampledAt': 123456,
                'teams': [{'side': 2, 'players': [{'name': 'Герой', 'kills': 4}]}],
                'selected': {'player': 'Герой', 'hp': 250},
            }
            bridge.publish(frame, 'https://dist1-ord1.steamcontent.com/tv/140746205_266035322')
            snapshot = event()
            assert snapshot['status'] == 'live'
            assert snapshot['matchId'] == '140746205'
            assert snapshot['selected']['hp'] == 250
            assert snapshot['teams'] == frame['teams']
            remote, headers = read(export.url)
            assert headers['Cache-Control'] == 'no-store'
            assert headers['Access-Control-Allow-Origin'] == '*'
            assert remote == snapshot
            bridge.telemetry = None
            assert event() == waiting
            assert read(export.url)[0] == waiting
    finally:
        export.close()
        bridge.close()


def test_lan_port_rejects_missing_token_wrong_host_and_other_routes():
    server = StatsLanServer('127.0.0.1/8', 'test-token', lambda: {}, port=0)
    base = f'http://127.0.0.1:{server.port}'
    try:
        for target, status in [
            (base + '/api/v1/stats', 403),
            (server.url + '&token=duplicate', 403),
            (base + '/api/v1/stats?token=%E2%80%A6', 403),
            (Request(server.url, headers={'Host': 'other.example'}), 403),
            (base + '/hud/?token=test-token', 404),
        ]:
            with pytest.raises(HTTPError) as failure:
                urlopen(target, timeout=2)
            assert failure.value.code == status
    finally:
        server.close()


def test_lan_hero_json_uses_the_same_key_and_respects_history_opt_in(tmp_path):
    def history_api(path, **query):
        assert path == '/players/hero-stats'
        return [{'account_id': 5003, 'hero_id': 3, 'matches_played': 4, 'wins': 3}]

    bridge = PanoramaTelemetryServer(port=0, packages=HudPackages(tmp_path))
    bridge._hero_statistics = HeroStatistics(history_api)
    export = StatsLanServer('127.0.0.1/8', 'test-token', bridge.stats, port=0, hero_snapshot=bridge.hero_stats)
    try:
        assert read(export.hero_url + '&preview=1')[0]['status'] == 'waiting'
        bridge.telemetry = {
            'gameClock': '18:03', 'teams': [{'side': 2, 'players': [
                {'name': 'Observer', 'heroId': 3, '_accountId': 5003, 'heroDamage': 900, 'rank': 34},
            ]}],
        }
        assert read(export.url)[0] == read(bridge.url + '/api/v1/stats')[0]
        original, _ = read(export.hero_url)
        assert original['historyStatus'] == 'disabled'
        assert original['teams'][0]['players'][0]['history'] is None

        bridge.set_hero_history_enabled(True)
        deadline = monotonic() + 2
        snapshot, headers = read(export.hero_url)
        while snapshot['historyStatus'] == 'loading' and monotonic() < deadline:
            sleep(.01)
            snapshot, headers = read(export.hero_url)
        assert snapshot == read(bridge.url + '/api/v1/hero-stats')[0]
        assert headers['Cache-Control'] == 'no-store'
        assert snapshot['teams'][0]['players'][0]['history']['winRate'] == .75
        assert snapshot['teams'][0]['players'][0]['heroDamage'] == 900
        assert '5003' not in json.dumps(snapshot)

        with pytest.raises(HTTPError) as failure:
            read(export.hero_url.split('?')[0])
        assert failure.value.code == 403
    finally:
        export.close()
        bridge.close()


def test_lan_graphics_use_the_same_authenticated_live_stream(tmp_path):
    bridge = PanoramaTelemetryServer(port=0, packages=HudPackages(tmp_path))
    export = StatsLanServer('127.0.0.1/8', 'test-token', bridge.stats, port=0,
                            hero_snapshot=bridge.hero_stats, assets=bridge.stats_asset, stream=bridge.events)
    origin = f'http://127.0.0.1:{export.port}'
    try:
        for page, endpoint in (
            ('/stats/', '/api/v1/stats'), ('/hero-stats/', '/api/v1/hero-stats'),
        ):
            with urlopen(export.graphic_url(page), timeout=2) as response:
                assert b'id="board"' in response.read()
                assert response.headers['Referrer-Policy'] == 'no-referrer'
            for path in (page, endpoint + '/events'):
                with pytest.raises(HTTPError) as failure:
                    urlopen(origin + path, timeout=2)
                assert failure.value.code == 403
            with urlopen(origin + endpoint + '/events?token=test-token&preview=1', timeout=2) as response:
                assert response.headers.get_content_type() == 'text/event-stream'
                message = response.readline()
                assert json.loads(message.removeprefix(b'data: '))['status'] == 'waiting'
        for asset in ('/stats/stats.js', '/hero-stats/hero-stats.css', '/hud/packages/deadlock-default/icons.webp'):
            with urlopen(origin + asset, timeout=2) as response:
                assert response.read()
                if asset.endswith('.webp'):
                    assert response.headers.get_content_type() == 'image/webp'
        with pytest.raises(HTTPError) as failure:
            urlopen(origin + '/hud/?token=test-token', timeout=2)
        assert failure.value.code == 404
    finally:
        export.close()
        bridge.close()


def test_all_data_and_individual_fields_use_the_same_authenticated_snapshot(tmp_path):
    bridge = PanoramaTelemetryServer(port=0, packages=HudPackages(tmp_path))
    export = StatsLanServer('127.0.0.1/8', 'test-token', bridge.stats, port=0,
                            all_snapshot=bridge.all_stats)
    try:
        frame = {
            'gameClock': '18:03', 'rift': {'phase': 'warning'},
            'teams': [{'side': 2, 'players': [{'name': 'Герой', 'heroHealing': 0, 'objectiveDamage': 250}]}],
            'selected': {'player': 'Герой', 'hp': 250},
        }
        bridge.publish(frame, match_id='123')
        bridge.set_series(3, 1, 0)
        snapshot, _ = read(export.data_url())
        assert snapshot == read(bridge.url + '/api/v1/stats/all')[0]
        assert snapshot['matchId'] == '123'
        assert snapshot['telemetry']['rift'] == {'phase': 'warning'}
        assert snapshot['series']['leftWins'] == 1
        assert {'match', 'heroes', 'fightRecap'} <= snapshot.keys()
        path = '/telemetry/teams/0/players/0/heroHealing'
        assert read(export.data_url(path))[0] == 0
        assert read(export.data_url('/telemetry/teams/0/players/0/objectiveDamage'))[0] == 250
        with pytest.raises(HTTPError) as error:
            read(export.data_url(path).replace('test-token', 'wrong'))
        assert error.value.code == 403
        bridge.telemetry = None
        assert read(export.data_url(path))[0] is None
    finally:
        export.close()
        bridge.close()


def test_pov_285_receives_portrait_order_and_observed_slot(tmp_path):
    bridge = PanoramaTelemetryServer(port=0, packages=HudPackages(tmp_path))
    players = [{'name': f'Player {i}', 'portraitX': i * 10} for i in range(1, 13)]
    try:
        bridge.publish({'gameClock': '10:00', 'teams': [{'side': 2, 'players': players[::2]},
                        {'side': 3, 'players': players[1::2]}], 'selected': {'player': 'Player 2'}},
                       match_id='12345678')
        body, _ = read(bridge.url + '/api/v1/pov/match')
        assert list(body['panorama_slots'].values()) == [p['name'] for p in players]
        assert body['panorama_observed_slot'] == 2
        assert body['panorama_match_id'] == '12345678'
    finally:
        bridge.close()
