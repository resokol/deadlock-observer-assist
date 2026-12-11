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
        with urlopen(server.data_url().replace('/all?', '/all/?'), timeout=2) as response:
            assert json.load(response) == current
        with pytest.raises(HTTPError) as invalid_alias:
            urlopen(server.data_url().replace('/all?', '/all/?').replace('stat-key', 'wrong'), timeout=2)
        assert invalid_alias.value.code == 403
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
    assert row == {**player, 'souls': 2000, 'healing': 0, 'hero': 'Wraith'}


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
             '/api/v1/stats/all': {'telemetry': {'midBoss': 'alive'}, 'series': {'bestOf': 3}},
             '/api/v1/overlays': {'stats': match}}
    requests = []

    def poll(url, receive, *_args, **_kwargs):
        route = urlsplit(url)
        requests.append((route.path, parse_qs(route.query)))
        receive(items.get(route.path, {}))

    def observe(key, value):
        observed[key] = value
        if {'match', 'heroes', 'recap', 'pov', 'hud', 'panorama', 'overlays', 'table', 'players'} <= observed.keys():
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


def test_lan_interface_options_preserve_existing_selection_and_reject_public_addresses():
    from stat_manager.network_export import interface_options, selected_interface

    detected = interface_options([
        ('Wi-Fi', '192.168.42.12', 24),
        ('Студия', '172.20.10.8', 28),
        ('WAN', '8.8.8.8', 24),
        ('Недействительный префикс', '10.0.0.2', 0),
        ('bad', '::1', 64),
        ('Loopback', '127.0.0.1', 8),
    ])
    assert dict(detected) == {
        'Wi-Fi · 192.168.42.12/24': '192.168.42.12/24',
        'Студия · 172.20.10.8/28': '172.20.10.8/28',
        'Этот ПК (Loopback) · 127.0.0.1/8': '127.0.0.1/8',
    }
    assert selected_interface(detected, '172.20.10.8/28') == 1
    assert selected_interface(detected, '172.20.10.8/24') == 1
    assert selected_interface(detected, '127.0.0.1/8') == 2
    assert selected_interface(detected, '192.168.20.17/24') == 0


def test_lan_export_verifies_its_port_and_route():
    from stat_manager.network_export import verify_export

    current = snapshot_payload({'match': {'gameClock': '01:12'}}, [])
    server = start_export('127.0.0.1/8', 'stat-key', lambda: current, port=0)
    try:
        assert verify_export(server) == server.data_url()
        original = server.data_url
        server.data_url = lambda pointer=None: original(pointer).replace('stat-key', 'wrong-key')
        with pytest.raises(ValueError, match='ключ доступа отсутствует или неверен') as error:
            verify_export(server)
        assert 'stat-key' not in str(error.value)
        server.data_url = lambda pointer=None: server.url.replace('/stats?', '/wrong-path?')
        with pytest.raises(ValueError, match='HTTP 404') as error:
            verify_export(server)
        assert 'stat-key' not in str(error.value)
    finally:
        server.close()


def test_custom_player_vmix_table_joins_fields_by_side_and_name_and_accepts_shared_values():
    from stat_manager.table_layout import available_columns, display_table, vmix_rows
    from stat_manager.stat_manager import PLAYER_HEADERS

    ordinary = [('Amber', 'Same', 'Ivy', '', '', '', '', '', '', 0),
                ('Sapphire', 'Same', 'Haze', '', '', '', '', '', '', 1)]
    players = [(2, {'name': 'Same', 'heroId': 11}), (3, {'name': 'Same', 'heroId': 12})]
    sources = {
        'match': {'matchId': '100', 'gameClock': '01:12'},
        'heroes': {'matchId': '100', 'teams': [
            {'side': 3, 'players': [{'name': 'same', 'heroId': 12, 'history': {'accuracy': 0.5}}]},
            {'side': 2, 'players': [{'name': 'same', 'heroId': 11, 'history': {'accuracy': 0}}]},
        ]},
        'pov': {'roster': {'matchId': '99', 'teams': [
            {'side': 2, 'players': [{'name': 'Same', 'heroId': 11, 'slot': 4}]},
        ]}},
    }

    defaults = display_table(sources, None, players, '100', ordinary)
    assert defaults == (PLAYER_HEADERS, ordinary)
    custom = ('base:name', 'player:heroes:/history/accuracy', 'global:match:/gameClock',
              'player:pov/roster:/slot')
    options = available_columns(sources)
    assert all(key in options for key in custom)
    assert 'global:heroes:/teams/0/players/0/history/accuracy' not in options
    table = display_table(sources, custom, players, '100', ordinary)
    headers, rows = table
    assert rows == [('Same', 0, '01:12', ''), ('Same', 0.5, '01:12', '')]
    assert vmix_rows(*table) == [
        {headers[0]: 'Same', headers[1]: 0, headers[2]: '01:12', headers[3]: ''},
        {headers[0]: 'Same', headers[1]: 0.5, headers[2]: '01:12', headers[3]: ''},
    ]

    duplicate = sources['heroes']['teams'][1]['players'][0].copy()
    sources['heroes']['teams'][1]['players'].append(duplicate)
    assert display_table(sources, custom, players, '100', ordinary)[1][0][1] == ''


def test_dsm_vmix_endpoint_exposes_flat_live_rows_without_changing_combined_json():
    from urllib.request import Request

    from observer_assist.match_stats import StatsLanServer
    from stat_manager.network_export import VMIX_PLAYERS, verify_export

    original = snapshot_payload({'match': {'gameClock': '01:12'}}, [['Игрок'], ['Slate']])
    players = [{'Ник': 'Slate', 'Отхил': 0}]
    dsm = start_export('127.0.0.1/8', 'dsm-key', lambda: original, port=0, players_snapshot=lambda: players)
    hud = StatsLanServer('127.0.0.1/8', 'hud-key', lambda: original['sources']['match'],
                         port=0, all_snapshot=lambda: original)
    try:
        address = dsm.broadcast_url(VMIX_PLAYERS)
        assert verify_export(dsm, address) == dsm.data_url()
        with urlopen(address, timeout=2) as response:
            assert json.load(response) == players
        players = [{'Ник': 'Slate', 'Здоровье': 100}]
        with urlopen(address, timeout=2) as response:
            assert json.load(response) == players
        with urlopen(dsm.data_url(), timeout=2) as response:
            assert json.load(response) == original
        for forbidden in (address.replace('dsm-key', 'other'),
                          Request(address, headers={'Host': f'localhost:{dsm.port}'})):
            with pytest.raises(HTTPError) as error:
                urlopen(forbidden, timeout=2)
            assert error.value.code == 403
        for missing in (hud.broadcast_url(VMIX_PLAYERS), hud.data_url().replace('/all?', '/all/?'),
                        dsm.broadcast_url('/api/v1/broadcast/lanes')):
            with pytest.raises(HTTPError) as error:
                urlopen(missing, timeout=2)
            assert error.value.code == 404
    finally:
        dsm.close()
        hud.close()


def test_stat_gold_modules_are_available_in_isolated_companion_stage(tmp_path):
    import os
    import subprocess
    import sys
    from observer_assist.release_security import encode
    from release.windows.stage_companion import stage

    destination = tmp_path / 'stage'
    stage('dsm', destination, encode(bytes(32)), 'https://example.test/channel.json',
          encode(bytes([1]) * 32), 'https://activate.example.test', without_activation=True)
    result = subprocess.run([sys.executable, '-c',
                             'import stat_manager.hud_import; import stat_manager.qt_gold_analytics; '
                             'import stat_manager.stat_manager_ui; import stat_manager.live_tournament; '
                             'from observer_assist.tournament_live_context import read_context; '
                             'from observer_assist.dsm_overlay_history import encode_history; '
                             'from observer_assist.roster_sheet import parse_rosters; from observer_assist.roster_import_qt import RosterImportDialog; '
                             'from pathlib import Path; import observer_assist.hud_export as m; '
                             'assert Path(m.__file__).resolve().is_relative_to(Path.cwd())'],
                            cwd=destination, env={**os.environ, 'PYTHONPATH': str(destination)},
                            capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stdout + result.stderr


def test_manual_json_routes_are_token_protected_and_preserve_encoding():
    published = {'custom': b'{"hello":"world","value":0}', 'stats': b'[\n  1,\n  2\n]'}
    server = start_export('127.0.0.1/8', 'stat-key', lambda: snapshot_payload({}, []),
                          port=0, manual_response=published.get)
    try:
        url = server.manual_url('custom')
        with urlopen(url, timeout=2) as response:
            assert response.headers.get_content_type() == 'application/json'
            assert response.read() == published['custom']
        published['custom'] = b'null'
        with urlopen(url, timeout=2) as response:
            assert response.read() == b'null'
        with urlopen(server.manual_url('stats'), timeout=2) as response:
            assert response.read() == published['stats']
        for invalid, code in ((url.replace('stat-key','wrong'),403), (server.manual_url('unpublished'),404)):
            with pytest.raises(HTTPError) as failure:
                urlopen(invalid, timeout=2)
            assert failure.value.code == code
        with urlopen(server.data_url(), timeout=2) as response:
            assert json.load(response) == snapshot_payload({}, [])
    finally:
        server.close()


def test_all_seven_hud_overlay_snapshots_are_available_locally_and_in_lan():
    from observer_assist.hud_export import OVERLAYS
    from observer_assist.match_stats import StatsLanServer, OVERLAYS_ROUTE
    from observer_assist.panorama_hud_mode import PanoramaTelemetryServer
    bridge = PanoramaTelemetryServer(port=0)
    lane = StatsLanServer('127.0.0.1/8', 'overlay-key', bridge.stats, port=0,
                          overlay_snapshot=bridge.overlay_snapshots)
    try:
        bridge.publish({'matchId':'123','teams':[{'side':2,'players':[{'name':'Ada','kills':0}]}]}, match_id='123')
        with urlopen(bridge.url + OVERLAYS_ROUTE, timeout=2) as response:
            data = json.load(response)
        assert set(data) == set(OVERLAYS)
        assert data['stats']['teams'][0]['players'][0]['kills'] == 0
        assert data['overview']['panel'] == 'overview'
        assert data['purchases']['panel'] == 'purchases'
        url = lane.url.replace('/api/v1/stats', OVERLAYS_ROUTE)
        with urlopen(url, timeout=2) as response:
            assert json.load(response) == data
        with pytest.raises(HTTPError) as error:
            urlopen(url.replace('overlay-key', 'wrong'), timeout=2)
        assert error.value.code == 403
    finally:
        lane.close()
        bridge.close()


def test_dsm_lan_peer_policy_supports_private_routed_adapters_without_public_access():
    """A private VPN /32 cannot reject every other legitimate private LAN peer."""
    from ipaddress import IPv4Interface, IPv4Address
    from observer_assist.match_stats import lan_client_allowed

    selected = IPv4Interface('192.168.20.12/32')
    for source in ('192.168.20.12', '192.168.20.13', '10.12.0.2', '172.20.42.3', '127.0.0.1'):
        assert lan_client_allowed(selected, IPv4Address(source), routed=True), source
    for source in ('8.8.8.8', '100.64.0.1', '169.254.12.2', '224.0.0.1'):
        assert not lan_client_allowed(selected, IPv4Address(source), routed=True), source
    # A public bind is refused before any listening socket is created.
    with pytest.raises(ValueError):
        start_export('8.8.8.8/24', 'test-secret', lambda: snapshot_payload({}, []), port=0)
    # HUD keeps the previous same-interface scope, and a loopback export
    # remains this-machine-only regardless of the DSM policy.
    assert not lan_client_allowed(selected, IPv4Address('192.168.20.13'))
    assert not lan_client_allowed(IPv4Interface('10.0.0.12/1'),
                                  IPv4Address('8.8.8.8'), routed=True)
    assert not lan_client_allowed(IPv4Interface('127.0.0.1/8'),
                                  IPv4Address('192.168.20.13'), routed=True)


def test_lan_rejections_report_reason_without_leaking_key():
    from urllib.request import Request

    server = start_export('127.0.0.1/8', 'test-secret', lambda: snapshot_payload({}, []), port=0)
    try:
        for target, expected in (
            (Request(server.data_url(), headers={'Host': 'other.example'}), 'LAN address'),
            (server.data_url().replace('test-secret', 'wrong-key'), 'access token'),
            (server.data_url().split('?')[0], 'access token'),
        ):
            with pytest.raises(HTTPError) as error:
                urlopen(target, timeout=2)
            assert error.value.code == 403
            body = error.value.read().decode('utf-8')
            assert expected in body
            assert 'test-secret' not in body
        with urlopen(server.data_url(), timeout=2) as response:
            assert json.load(response) == snapshot_payload({}, [])
    finally:
        server.close()


def test_dsm_accepts_own_private_adapter_url_from_another_local_address():
    """Exercise the real HTTP listener, not only a mocked request validator."""
    import socket
    from http.client import HTTPConnection
    from ipaddress import IPv4Address
    from urllib.parse import urlsplit
    from observer_assist.match_stats import is_lan_address

    try:
        addresses = [ip for ip in socket.gethostbyname_ex(socket.gethostname())[2]
                     if is_lan_address(IPv4Address(ip))]
    except OSError:
        pytest.skip('Cannot resolve local machine IPv4 addresses')
    if not addresses:
        pytest.skip('No local private IPv4 adapter to exercise')
    private = addresses[0]
    try:
        server = start_export(private + '/32', 'test-secret', lambda: snapshot_payload({}, []), port=0)
    except OSError:
        pytest.skip('Local private adapter is not bindable')
    try:
        # Windows/browser clients may use another source interface, despite the
        # destination being this computer's selected private adapter address.
        source = next((ip for ip in addresses[1:] if ip != private), '127.0.0.1')
        url = urlsplit(server.data_url())
        conn = HTTPConnection(url.hostname, url.port, source_address=(source, 0), timeout=2)
        try:
            try:
                conn.request('GET', f'{url.path}?{url.query}')
                response = conn.getresponse()
            except OSError:
                pytest.skip('OS route does not allow this local source interface')
            try:
                assert response.status == 200
                assert json.load(response) == snapshot_payload({}, [])
            finally:
                response.close()
        finally:
            conn.close()
        # Existing URLs remain protected even if the peer is on another LAN.
        wrong = HTTPConnection(url.hostname, url.port, source_address=(source, 0), timeout=2)
        try:
            wrong.request('GET', f'{url.path}?token=wrong')
            with wrong.getresponse() as response:
                assert response.status == 403
        finally:
            wrong.close()
    finally:
        server.close()
