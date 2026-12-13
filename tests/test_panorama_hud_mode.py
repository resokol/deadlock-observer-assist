import json
from urllib.request import urlopen

import pytest

from observer_assist.panorama_hud_mode import PanoramaTelemetryServer


def test_pov_video_source_updates_editor_and_hud_streams_without_leaking_into_match_stats(tmp_path):
    from observer_assist.hud_packages import HudPackages

    bridge = PanoramaTelemetryServer(port=0, packages=HudPackages(tmp_path), game_icons=tmp_path)

    def event(stream):
        payload = json.loads(stream.readline().removeprefix(b'data: '))
        assert stream.readline() == b'\n'
        return payload

    try:
        with (urlopen(bridge.url + '/hud-editor/events?preview=1', timeout=2) as editor,
              urlopen(bridge.url + '/api/v1/huds/deadlock-default/events', timeout=2) as live):
            assert event(editor).get('povUrl') == event(live).get('povUrl') is None
            url = 'http://192.168.22.10:8889/pov'
            bridge.set_pov_source(url, 'iframe')
            for stream in (editor, live):
                state = event(stream)
                assert state['povUrl'] == url
                assert state['povFormat'] == 'iframe'
            with urlopen(bridge.url + '/api/v1/stats', timeout=2) as stats:
                assert 'povUrl' not in json.load(stats)
        with pytest.raises(ValueError, match='источник видео'):
            bridge.set_pov_source('file:///example', 'video')
        with urlopen(bridge.url + '/hud-editor/overlay.html', timeout=2) as studio:
            assert "frame-src 'self' http: https:" in studio.headers['Content-Security-Policy']
        with urlopen(bridge.url + '/hud/packages/deadlock-default/', timeout=2) as hud:
            assert 'frame-src' not in hud.headers['Content-Security-Policy']
    finally:
        bridge.close()


def test_telemetry_endpoint_serves_only_current_local_snapshot():
    bridge = PanoramaTelemetryServer(port=0)
    try:
        endpoint = f'http://127.0.0.1:{bridge.port}/doa-telemetry'
        for snapshot, expected in [(None, b'null'), ({'version': 1}, b'{"version": 1}'), (None, b'null')]:
            bridge.telemetry = snapshot
            with urlopen(endpoint, timeout=2) as response:
                assert response.read() == expected
                assert response.headers['Cache-Control'] == 'no-store'
    finally:
        bridge.close()


def test_hud_can_delay_the_observed_player_without_delaying_match_data(tmp_path):
    from observer_assist.hud_packages import HudPackages

    bridge = PanoramaTelemetryServer(port=0, packages=HudPackages(tmp_path), game_icons=tmp_path)
    fresh = {'player': 'B', 'hp': 60, 'maxHp': 100}
    held = {'player': 'A', 'hp': 12, 'maxHp': 100}
    rift = {'id': 'spawn-2', 'phase': 'spawned', 'spawnedAt': 1234567890}
    snapshot = {'selected': fresh, 'selection': 2, 'gameClock': '22:34', 'rift': rift}
    try:
        bridge.publish(snapshot, hud_value={**snapshot, 'selected': held, 'selection': 1})
        with urlopen(bridge.url + '/doa-telemetry', timeout=2) as raw:
            current = json.load(raw)
        with urlopen(bridge.url + '/api/v1/huds/deadlock-default/state', timeout=2) as hud:
            graphic = json.load(hud)['telemetry']
        assert current['selected'] == {**fresh, 'lowHp': False}
        assert graphic['selected'] == {**held, 'lowHp': True, 'displayName': 'A'}
        assert graphic['selection'] == 1
        assert (graphic['gameClock'], graphic['rift']) == ('22:34', rift)
        bridge.publish(snapshot)
        with urlopen(bridge.url + '/api/v1/huds/deadlock-default/state', timeout=2) as hud:
            assert json.load(hud)['telemetry'] == {
                **current, 'selected': {**current['selected'], 'displayName': 'B'},
            }
    finally:
        bridge.close()


def test_player_aliases_update_live_graphics_without_changing_game_identity(tmp_path):
    from observer_assist.hud_packages import HudPackages

    bridge = PanoramaTelemetryServer(port=0, packages=HudPackages(tmp_path))
    player = {'name': 'Nix', 'spectatorKey': '2', 'hero': 'Lash'}
    bridge.publish({'selected': {'player': 'Nix'}, 'teams': [{'side': 3, 'players': [player]}]})

    def frame(stream):
        value = json.loads(stream.readline().removeprefix(b'data: '))
        assert stream.readline() == b'\n'
        return value['telemetry']

    try:
        with (urlopen(bridge.url + '/api/v1/huds/deadlock-default/events', timeout=2) as live,
              urlopen(bridge.url + '/hud-editor/events?preview=1', timeout=2) as editor):
            for stream in (live, editor):
                assert frame(stream)['selected']['displayName'] == 'Nix'
            bridge.set_player_aliases({'Nix': 'НИКС'})
            for stream in (live, editor):
                selected = frame(stream)['selected']
                assert (selected['player'], selected['displayName']) == ('Nix', 'НИКС')
            bridge.set_player_aliases({})
            assert frame(live)['teams'][0]['players'] == [{**player, 'displayName': 'Nix'}]
        with urlopen(bridge.url + '/doa-telemetry', timeout=2) as raw:
            state = json.load(raw)
            assert state['selected']['player'] == 'Nix'
            assert 'displayName' not in state['selected']
            assert state['teams'][0]['players'] == [player]
    finally:
        bridge.close()


@pytest.mark.parametrize(('hp', 'streak', 'expected'), [
    (25, 3, {'lowHp': True, 'killingSpree': True}),
    (26, 2, {'lowHp': False, 'killingSpree': False}),
    (0, 0, {'lowHp': False, 'killingSpree': False}),
    (12, None, {'lowHp': True}),
])
def test_player_graphic_flags_use_health_and_confirmed_streak(hp, streak, expected):
    bridge = PanoramaTelemetryServer(port=0)
    try:
        selected = {'player': 'Player', 'hp': hp, 'maxHp': 100}
        if streak is not None:
            selected['killStreak'] = streak
        bridge.publish({'selected': selected})
        assert bridge.telemetry['selected'] == {**selected, **expected}
    finally:
        bridge.close()


def test_browser_stream_delivers_atomic_updates_and_signal_loss(tmp_path):
    import json

    from observer_assist.hud_packages import HudPackages

    bridge = PanoramaTelemetryServer(port=0, packages=HudPackages(tmp_path), game_icons=tmp_path)
    endpoint = f'{bridge.url}/api/v1/huds/deadlock-default/events'

    def event(stream):
        assert stream.headers.get_content_type() == 'text/event-stream'
        line = stream.readline()
        assert line.startswith(b'data: ')
        assert stream.readline() == b'\n'
        return json.loads(line[6:])['telemetry']

    try:
        with urlopen(endpoint, timeout=2) as stream:
            assert event(stream) is None
            frame = {'selection': 2, 'selected': {'player': 'B', 'hp': 37, 'abilitySlots': [{'cooldown': 5}]}}
            bridge.telemetry = frame
            assert event(stream) == {**frame, 'selected': {**frame['selected'], 'displayName': 'B'}}
            bridge.telemetry = None
            assert event(stream) is None
    finally:
        bridge.close()


def test_updates_series_in_the_live_hud_and_editor_without_reloading(tmp_path):
    from observer_assist.hud_packages import HudPackages

    bridge = PanoramaTelemetryServer(port=0, packages=HudPackages(tmp_path), game_icons=tmp_path)
    package_url = bridge.url + '/api/v1/huds/deadlock-default/events'
    editor_url = bridge.url + '/hud-editor/events'

    def event(stream):
        payload = stream.readline().removeprefix(b'data: ')
        assert stream.readline() == b'\n'
        return json.loads(payload)

    try:
        with urlopen(package_url, timeout=2) as hud, urlopen(editor_url, timeout=2) as editor:
            assert 'series' not in event(hud)['settings']
            assert 'series' not in event(editor)
            bridge.set_series(3, 1, 0)
            assert event(hud)['settings']['series'] == event(editor)['series'] == {
                'bestOf': 3, 'leftWins': 1, 'rightWins': 0,
            }
        with pytest.raises(ValueError):
            bridge.set_series(3, 2, 2)
    finally:
        bridge.close()


def test_browser_stream_keeps_the_whole_frame_until_the_new_player_is_ready(tmp_path):
    import json

    from observer_assist.hud_packages import HudPackages
    from observer_assist.panorama_health import PanoramaHealthLog

    path = tmp_path / 'console.log'
    path.touch()
    reader = PanoramaHealthLog(path)
    bridge = PanoramaTelemetryServer(port=0, packages=HudPackages(tmp_path), game_icons=tmp_path)
    endpoint = f'{bridge.url}/api/v1/huds/deadlock-default/events'
    teams = [{'side': 2, 'players': [{'name': 'A'}, {'name': 'B'}]}]
    first = {'player': 'A', 'hp': 99, 'maxHp': 100, 'abilitySlots': [{'name': 'Old ability'}]}
    second = {'player': 'B', 'hp': 37, 'maxHp': 90, 'abilitySlots': [{'name': 'New ability'}],
              'itemSlots': [{'name': 'New item'}], 'abilities': [{'text': 'New ability'}],
              'items': [{'text': 'New item'}]}

    def publish(kind, **fields):
        data = dict(version=1, stream='camera', kind=kind, **fields)
        with path.open('a', encoding='utf-8') as stream:
            stream.write('[DOA-TELEMETRY] ' + json.dumps(data) + '\n')
        reader.poll()
        bridge.publish(reader.telemetry())

    def event(stream):
        data = json.loads(stream.readline().removeprefix(b'data: '))
        assert stream.readline() == b'\n'
        return data['telemetry']

    try:
        publish('roster', teams=teams, details={'player': 'A', 'selection': 1, 'items': [{'text': 'Old item'}]})
        publish('frame', selection=1, gameClock='05:10', selected=first)
        with urlopen(endpoint, timeout=2) as stream:
            previous = event(stream)
            assert previous['selected']['player'] == 'A'
            publish('frame', selection=1, gameClock='05:10', switching=True, selected=None)
            # The previous complete visual frame is held, but the explicit
            # switch marker lets camera-specific boss combat hide immediately.
            with urlopen(endpoint.removesuffix('events') + 'state', timeout=2) as response:
                assert json.load(response)['telemetry'] == {**previous, 'cameraSwitching': True}
            assert event(stream) == {**previous, 'cameraSwitching': True}
            publish('frame', selection=2, gameClock='05:10', selected=second)
            state = event(stream)
            assert 'cameraSwitching' not in state
            assert state['selection'] == 2
            assert state['selected'] == {**second, 'lowHp': False, 'displayName': 'B'}
    finally:
        bridge.close()


def test_tournament_capture_preserves_only_latest_confirmed_match_id_and_names(tmp_path):
    from observer_assist.tournaments import TournamentHistory, TournamentStore
    from observer_assist.panorama_hud_mode import PanoramaTelemetryServer
    with TournamentStore(tmp_path / 'tour.sqlite3') as store:
        tid = store.create('Cup')
        amber = store.add_team(tid, 'Alpha')
        sapphire = store.add_team(tid, 'Beta')
        server = PanoramaTelemetryServer(port=0)
        try:
            server.set_tournament_history(TournamentHistory(store.get(tid), amber, sapphire))
            frame = {'gameClock': '10:00', 'teams': [
                {'side': 2, 'players': [{'name': 'Ada', 'hero': 'Haze'}]},
                {'side': 3, 'players': [{'name': 'Ben', 'hero': 'Seven'}]},
            ]}
            server.publish(frame, match_id='123')
            assert server.stats()['matchId'] == '123'
            assert server.stats()['teams'][0]['name'] == 'Alpha'
            assert server.hero_stats()['tournamentName'] == 'Cup'
            assert server.tournament_match()['matchId'] == '123'
            server.publish(None, match_id='123')
            assert server.tournament_match()['matchId'] == '123'
            server.publish(None, match_id='124')
            assert server.tournament_match() is None
        finally:
            server.close()


def test_forecast_updates_at_most_once_per_second(monkeypatch):
    from observer_assist import panorama_hud_mode as module
    from copy import deepcopy
    clock = [10.0]
    monkeypatch.setattr(module, 'monotonic', lambda: clock[0])
    bridge = module.PanoramaTelemetryServer(port=0)
    sample = {'gameClock':'20:00', 'teams': [{'side':2,'netWorth':100,'players':[{'name':'A'}]},
                                              {'side':3,'netWorth':100,'players':[{'name':'B'}]}]}
    try:
        bridge.publish(sample, match_id='1')
        assert bridge.stats()['winEstimate']['left'] == 50
        changed = deepcopy(sample); changed['teams'][0]['netWorth'] = 150
        clock[0] = 10.5
        bridge.publish(changed, match_id='1')
        assert bridge.stats()['winEstimate']['left'] == 50
        clock[0] = 11.0
        bridge.publish(changed, match_id='1')
        assert bridge.stats()['winEstimate']['left'] > 50
        bridge.publish(None, match_id='1')
        assert 'winEstimate' not in bridge.stats()
    finally:
        bridge.close()


def test_all_graphics_follow_active_hud_palette_and_purchase_toggle(tmp_path):
    from observer_assist.hud_packages import HudPackages
    packages = HudPackages(tmp_path)
    packages.set_settings('deadlock-default', {'leftColor':'#ff3377','rightColor':'#11aaff',
                                                 'leftName':'Alpha','rightName':'Beta','showPurchaseHistory':False})
    server = PanoramaTelemetryServer(port=0, packages=packages)
    try:
        for read in (server.stats, server.hero_stats, server.player_card, server.fight_recap):
            snapshot = read(True)
            assert snapshot['teamColors'] == {'left':'#ff3377','right':'#11aaff'}
            assert snapshot['teamNames'] == {'2':'Alpha','3':'Beta'}
        assert not server._state('deadlock-default', False)['settings']['showPurchaseHistory']
        assert server.toggle_purchase_history() is True
        assert server._state('deadlock-default', False)['settings']['showPurchaseHistory'] is True
        assert server._state('deadlock-default', True)['settings']['showPurchaseHistory'] is False
        assert server.toggle_purchase_history() is False
        assert not server._state('deadlock-default', False)['settings']['showPurchaseHistory']
        packages.set_settings('deadlock-default', {'leftColor':'#123456','rightColor':'#abcdef'})
        assert server.stats()['teamColors'] == {'left':'#123456','right':'#abcdef'}
    finally:
        server.close()


def test_tournament_nicknames_and_logos_are_display_only_and_follow_team_side(tmp_path):
    from observer_assist.hud_packages import HudPackages
    from observer_assist.tournaments import TournamentHistory, TournamentStore
    from test_tournament_rosters import png_logo
    logo = png_logo()
    frame = {'gameClock':'10:00', 'teams': [
        {'side':2, 'players':[{'name':'Same','hero':'Haze','heroId':1,'_accountId':101}]},
        {'side':3, 'players':[{'name':'Same','hero':'Seven','heroId':2,'_accountId':102}]},
    ], 'selected': {'player':'Same','hero':'Seven','heroId':2}}
    with TournamentStore(tmp_path / 'tournaments.sqlite3') as store:
        tid = store.create('Cup')
        left = store.add_team(tid, 'Alpha')
        right = store.add_team(tid, 'Beta')
        a = store.add_player(tid, left, 'Same', 101)
        b = store.add_player(tid, right, 'Same', 102)
        store.set_player_nickname(tid, left, a, 'Broadcast A')
        store.set_player_nickname(tid, right, b, 'Broadcast B')
        store.set_player_nickname_scale(tid, left, a, 65)
        store.set_player_nickname_scale(tid, right, b, 135)
        store.set_team_logo(tid, left, logo)
        server = PanoramaTelemetryServer(port=0, packages=HudPackages(tmp_path))
        try:
            server.set_tournament_history(TournamentHistory(store.get(tid), left, right))
            server.publish(frame, match_id='123')
            state = server._state('deadlock-default', False)
            assert state['settings']['leftLogo'] == logo
            assert state['settings']['rightLogo'] is None
            teams = state['telemetry']['teams']
            assert [team['players'][0]['displayName'] for team in teams] == ['Broadcast A', 'Broadcast B']
            assert [team['players'][0]['nicknameScale'] for team in teams] == [65, 135]
            assert [team['players'][0]['name'] for team in teams] == ['Same','Same']
            assert all('_accountId' not in team['players'][0] for team in teams)
            assert state['telemetry']['selected']['displayName'] == 'Broadcast B'
            assert state['telemetry']['selected']['nicknameScale'] == 135
            preview = server._state('deadlock-default', True)['telemetry']
            assert all('nicknameScale' not in player for team in preview['teams'] for player in team['players'])
            assert 'nicknameScale' not in preview['selected']
            assert server.tournament_match()['teams'][0]['players'][0]['_accountId'] == 101
            assert server.stats()['teamLogos']['2'] == logo
            assert server.hero_stats()['teams'][0]['players'][0]['displayName'] == 'Broadcast A'
            package_id = 'deadlock-default'
            stored = server.packages.settings(package_id)
            server.packages.set_preview_settings(package_id, {
                **stored, 'rosterNameScale': 121, 'showRoster': False,
            })
            server.set_nickname_scale_draft((tid, right, b, 75))
            live = server._state(package_id, False)
            assert live['settings']['rosterNameScale'] == 121
            assert live['settings']['showRoster'] == stored['showRoster']
            assert server.packages.settings(package_id) == stored
            assert live['telemetry']['teams'][0]['players'][0]['nicknameScale'] == 65
            assert live['telemetry']['selected']['nicknameScale'] == 75
            assert server._state(package_id, False, live_text=False)['telemetry']['selected']['nicknameScale'] == 135
            server.set_nickname_scale_draft(None)
            server.packages.set_preview_settings(package_id)
            rolled_back = server._state(package_id, False)
            assert rolled_back['settings']['rosterNameScale'] == stored['rosterNameScale']
            assert rolled_back['telemetry']['selected']['nicknameScale'] == 135
            store.set_team_logo(tid, left, None)
            store.set_player_nickname(tid, left, a, 'Changed')
            store.set_player_nickname_scale(tid, left, a, 100)
            server.set_tournament_history(TournamentHistory(store.get(tid), left, right))
            assert server._state('deadlock-default', False)['settings']['leftLogo'] is None
            assert 'nicknameScale' not in server._state('deadlock-default', False)['telemetry']['teams'][0]['players'][0]
            assert server.stats()['teams'][0]['players'][0]['displayName'] == 'Changed'
        finally:
            server.close()


def test_gold_readonly_analytics_and_export_routes(tmp_path):
    from observer_assist.hud_packages import HudPackages
    from observer_assist.tournaments import TournamentHistory

    bridge = PanoramaTelemetryServer(port=0, packages=HudPackages(tmp_path), game_icons=tmp_path)
    try:
        bridge.set_tournament_history(TournamentHistory({'id': 'gold', 'name': 'Gold Cup', 'teams': [], 'matches': []}))
        with urlopen(bridge.url + '/tournament-analytics/?mode=carousel', timeout=2) as response:
            assert b'tournament-analytics.js' in response.read()
        with urlopen(bridge.url + '/tournament-analytics/tournament-analytics.js', timeout=2) as response:
            assert b'/api/v1/tournament-analytics/events' in response.read()
        with urlopen(bridge.url + '/api/v1/tournament-analytics', timeout=2) as response:
            value = json.load(response)
        assert value['tournamentName'] == 'Gold Cup' and value['matches'] == 0
        with urlopen(bridge.url + '/api/v1/tournament-analytics/events', timeout=2) as response:
            assert json.loads(response.readline().removeprefix(b'data: '))['tournamentName'] == 'Gold Cup'
        with urlopen(bridge.url + '/api/v1/export?scope=tournament-analytics&format=json', timeout=2) as response:
            assert json.load(response)['kind'] == 'overlay'
        with urlopen(bridge.url + '/api/v1/export?scope=all&format=csv', timeout=2) as response:
            assert 'csv' in response.headers['Content-Type']
            assert response.read().strip()
    finally:
        bridge.close()


def test_tournament_analytics_live_interval_is_validated_and_streamed():
    bridge = PanoramaTelemetryServer(port=0)
    try:
        assert bridge.tournament_analytics()['carouselSeconds'] == 6
        with urlopen(bridge.url + '/api/v1/tournament-analytics/events', timeout=2) as stream:
            assert json.loads(stream.readline().removeprefix(b'data: '))['carouselSeconds'] == 6
            assert stream.readline() == b'\n'
            bridge.set_tournament_analytics_interval(12)
            assert json.loads(stream.readline().removeprefix(b'data: '))['carouselSeconds'] == 12
        for bad in (2, 61, True, '7', None):
            with pytest.raises(ValueError):
                bridge.set_tournament_analytics_interval(bad)
        assert bridge.tournament_analytics()['carouselSeconds'] == 12
    finally:
        bridge.close()


def test_gold_sync_wire_to_stat_history_uses_confirmed_tournament_only(tmp_path):
    from observer_assist.tournaments import TournamentHistory, TournamentStore
    from observer_assist.match_stats import StatsLanServer
    from stat_manager.history import HistoryStore
    from stat_manager.hud_import import apply_hud_import
    from stat_manager.stat_manager import get_tournament_sync, tournament_sync_endpoint

    with TournamentStore(tmp_path / 'hud.sqlite3') as store:
        tid = store.create('Sync Cup')
        frame = {'matchId': '148037787', 'gameClock': '12:00', 'teams': [
            {'side': side, 'netWorth': '42k', 'kills': 6,
             'structures': {'guardians': [True, False, None], 'walkers': [True, True, False],
                            'base': True, 'titan': side == 3, 'shrines': [True, None], 'patron': True},
             'players': [{'name': f'Player {side}-{slot}', '_accountId': side * 100 + slot + 1,
                          'heroId': slot + 1, 'souls': '7k', 'heroDamage': 3100,
                          'kills': 1, 'deaths': 2, 'assists': 3, 'ownedItems': [10, 20]}
                         for slot in range(6)]}
            for side in (2, 3)
        ]}
        left, right, _ = store.import_match(tid, frame)
        from PySide6.QtGui import QImage
        from observer_assist.tournament_panel import read_team_logo
        from base64 import b64decode
        logo_image = QImage(512, 512, QImage.Format.Format_RGBA8888)
        logo_image.fill(0xff22bb55)
        image_path = tmp_path / 'logo.png'
        assert logo_image.save(str(image_path))
        logo = read_team_logo(image_path)
        assert QImage.fromData(b64decode(logo.split(',',1)[1])).size() == logo_image.size()
        store.set_team_logo(tid, left, logo)
        store.record(tid, left, right, 2, frame)
        bridge = PanoramaTelemetryServer(port=0)
        lane = StatsLanServer('127.0.0.1/8', 'secret', bridge.stats, port=0,
                              tournament_snapshot=bridge.tournament_sync_snapshot)
        try:
            bridge.set_tournament_history(TournamentHistory(store.get(tid), left, right))
            bridge.publish(frame, match_id='148037787')
            endpoint = tournament_sync_endpoint(lane.url)
            exported = get_tournament_sync(endpoint)
            assert exported['current'] is None and exported['history'] == []
            assert exported['rows'] == [] and exported['tournaments'][0]['teams'][0]['logo'] == logo
            stat = HistoryStore(tmp_path / 'stat.sqlite3')
            try:
                initial = apply_hud_import(stat, exported)
                repeated = apply_hud_import(stat, exported)
                assert initial['applied'] and initial['new_matches'] == 1
                assert repeated['applied'] and repeated['new_matches'] == 0
                assert len(stat.matches()) == 1 and stat.matches()[0]['winning_side'] == 2
                assert stat.matches()[0]['match_id'] == '148037787' and len(stat.matches()[0]['players']) == 12
                saved = stat.hud_tournament_data()[0]['matches'][0]
                assert saved['teamMetrics'] == exported['tournaments'][0]['matches'][0]['teamMetrics']
                assert saved['teamMetrics']['2']['structures']['titan'] is False
                assert saved['teamMetrics']['3']['structures']['titan'] is True
                assert stat.hud_tournament_data()[0]['teams'][0]['logo'] == logo
            finally:
                stat.close()
        finally:
            lane.close()
            bridge.close()

def test_editor_minimap_reference_is_preview_only_and_draft_options_change_pixels(tmp_path):
    from urllib.request import urlopen
    from urllib.error import HTTPError
    import cv2
    import numpy as np
    from observer_assist.hud_packages import HudPackages
    from observer_assist.panorama_hud_mode import PanoramaTelemetryServer
    from contextlib import closing
    import pytest
    with closing(PanoramaTelemetryServer(port=0,packages=HudPackages(tmp_path/'huds'))) as server:
        route=server.url+'/hud-editor/minimap-preview.png'
        def read(query):
            with urlopen(route+'?'+query,timeout=3) as reply:
                assert reply.headers.get_content_type()=='image/png'
                return cv2.imdecode(np.frombuffer(reply.read(),np.uint8),cv2.IMREAD_UNCHANGED)
        full=read('preview=1&background=1&contour=0&numbers=off')
        contour=read('preview=1&background=1&contour=1&numbers=off')
        transparent=read('preview=1&background=0&contour=1&numbers=off')
        numbered=read('preview=1&background=1&contour=1&numbers=replace')
        assert np.count_nonzero(transparent[:,:,3]) < np.count_nonzero(contour[:,:,3]) < np.count_nonzero(full[:,:,3])
        assert not np.array_equal(numbered,contour)
        with pytest.raises(HTTPError):urlopen(route,timeout=3)


def test_graphics_uses_native_patron_names_without_manufacturing_hp():
    from observer_assist.panorama_hud_mode import _with_patron_names
    readings = {'2':{'phase':1,'current':11503,'maximum':12000}, '3':{'phase':0,'percent':66}}
    state = {'patronHealth':readings}
    result = _with_patron_names(state)
    assert result['patronHealth'] == {'2':dict(readings['2'],patron='king'),
                                       '3':dict(readings['3'],patron='archmother')}
    assert all('patron' not in item for item in readings.values())
    assert _with_patron_names(result) is result
    reversed_sides = {'patronHealth':{'3':{'patron':'king','percent':55}},
                      'objectiveBars':[{'side':2,'kind':'patron','percent':12}]}
    assert _with_patron_names(reversed_sides)['patronHealth'] == {
        '2':{'patron':'archmother'}, '3':{'patron':'king','percent':55}}
    for unchanged in ({}, {'objectiveBars':[{'kind':'walker','side':2}]},
                      {'patronHealth':{'2':{'unavailable':True}}}):
        assert _with_patron_names(unchanged) is unchanged


def test_native_toggle_changes_live_stream_only_and_preserves_settings(tmp_path):
    from contextlib import closing
    from observer_assist.hud_packages import HudPackages
    from observer_assist.panorama_hud_mode import PanoramaTelemetryServer
    packages = HudPackages(tmp_path/'packages')
    with closing(PanoramaTelemetryServer(port=0, packages=packages)) as server:
        before = server._state('deadlock-default', False)
        initial = server._revision
        server.set_minimap_state({'ingameHudVisible':True})
        assert server._revision == initial + 1
        assert server._state('deadlock-default', False)['ingameHudVisible'] is True
        assert 'ingameHudVisible' not in server._state('deadlock-default', True)
        server.set_minimap_state({'ingameHudVisible':True})
        assert server._revision == initial + 1
        server.set_minimap_state(None)
        assert server._revision == initial + 2
        after = server._state('deadlock-default', False)
        assert 'ingameHudVisible' not in after
        assert after['settings'] == before['settings']
