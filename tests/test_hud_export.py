import csv
import io
import json

import pytest

from observer_assist.hud_export import full_export, overlay_export, encode_export
from observer_assist.hud_match_backup import MatchBackup


def csv_rows(document):
    content, mime = encode_export(document, 'csv')
    assert mime.startswith('text/csv')
    return list(csv.DictReader(io.StringIO(content.decode('utf-8-sig'))))


def test_full_export_has_stable_ids_unknowns_and_original_nested_data(tmp_path):
    live = {'matchId': '1234', 'teams': [
        {'side': 2, 'players': [{'name': '=SUM(1,2)', '_accountId': 12, 'kills': 0,
                                 'heroDamage': None, 'items': [{'id': 'test'}]}]},
        {'side': 3, 'players': [{'name': 'Same'}]},
    ]}
    with MatchBackup(tmp_path / 'backup.db') as backup:
        backup.observe(live)
        backup.flush()
        history = backup.records()
        assert history == [backup.match('1234')]
    tournament = {'id': 'T', 'name': 'Cup', 'teams': [
        {'id': 'A', 'name': 'TeamA', 'players': [{'id': 'P', 'accountId': '12', 'name': 'Renamed'}]},
        {'id': 'B', 'name': 'TeamB', 'players': [{'id': 'Q', 'name': 'Same'}]},
    ], 'matches': [{'id': '1234', 'left': 'A', 'right': 'B', 'winner': 2,
                    'players': [{'playerId': 'P', 'side': 2, 'kills': 1, 'heroDamage': 300}]}]}
    document = full_export({'matchId': '1234', 'telemetry': live}, history, [tournament])
    data, mime = encode_export(document, 'json')
    assert mime.startswith('application/json')
    restored = json.loads(data)
    assert restored['version'] == 1
    assert restored['current']['telemetry'] == live
    assert restored['history'] == history
    assert restored['tournaments'] == [tournament]
    rows = csv_rows(document)
    rows = [r for r in rows if r['record_type'] == 'player_match']
    current = next(r for r in rows if r['scope'] == 'current' and r['account_id'] == '12')
    assert current['player_id'] == 'account:12'
    assert current['kills'] == '0' and current['hero_damage'] == ''
    assert current['player_name'] == "'=SUM(1,2)"
    assert json.loads(current['payload_json'])['items'] == [{'id': 'test'}]
    confirmed = next(r for r in rows if r['scope'] == 'confirmed')
    assert (confirmed['match_id'], confirmed['team_id'], confirmed['tournament_id'],
            confirmed['player_id'], confirmed['account_id'], confirmed['player_name']) == (
                '1234', 'A', 'T', 'P', '12', 'Renamed')
    assert confirmed['kills'] == '1'
    unknown = next(r for r in rows if r['scope'] == 'current' and r['account_id'] == '')
    assert not unknown['player_id'] and not unknown['hero_damage']


@pytest.mark.parametrize('name', ['=x', '+x', '-x', '@x', ' \t=x', '\ttext', '\rtext', '\ntext', '＝1+2', '  \x00=x', '\ufeff=x'])
def test_formula_safe_csv_preserves_original_payload(name):
    document = overlay_export('/stats/', {'matchId': '1', 'teams': [{'side': 2, 'players': [
        {'name': name}]}]})
    player = next(r for r in csv_rows(document) if r['record_type'] == 'player_match')
    assert player['player_name'] == "'" + name
    assert json.loads(player['payload_json'])['name'] == name


@pytest.mark.parametrize('route', ['/stats/', '/hero-stats/', '/player-card/', '/fight-recap/',
                                   '/purchases/', '/overview/', '/tournament-analytics/'])
def test_all_overlay_exports_retain_nested_data(route):
    payload = {'matchId': '1', 'custom': {'unknown': None, 'some': ['one', 2]}}
    document = overlay_export(route, payload)
    assert document['kind'] == 'overlay'
    assert document['data'] == payload
    root = next(r for r in csv_rows(document) if r['record_type'] == 'overlay')
    assert json.loads(root['payload_json']) == payload
    assert root['match_id'] == '1'


def test_rejects_unsupported_route_or_format():
    with pytest.raises(ValueError):
        overlay_export('/arbitrary/', {})
    with pytest.raises(ValueError):
        encode_export(full_export(None), 'html')


def test_overlay_analytics_rows_have_stable_ids_and_sample_counts():
    report = {
        'tournamentId': 'T', 'teams': [{'id': 'A', 'name': 'Team', 'matches': 3, 'wins': 2}],
        'players': [{'id': 'P', 'name': 'Player', 'teamId': 'A', 'matches': 3, 'wins': 2,
                     'metrics': {'heroDamage': {'value': 700, 'n': 2},
                                 'heroHealing': {'value': None, 'n': 0}}}],
        'leaders': {'heroDamage': [{'id': 'P', 'teamId': 'A', 'value': 700, 'n': 2}]},
        'records': {'heroDamage': {'id': 'P', 'matchId': '42', 'teamId': 'A', 'value': 1200}},
        'heroes': [{'hero': 12, 'heroName': 'Hero', 'picks': 2, 'wins': 1}],
        'builds': [{'hero': 12, 'items': [{'id': 77, 'name': 'Item'}], 'matches': 1}],
    }
    rows = csv_rows(overlay_export('/tournament-analytics/', report))
    p = next(r for r in rows if r['record_type'] == 'analytics_player')
    assert (p['tournament_id'], p['player_id'], p['team_id'], p['matches']) == ('T', 'P', 'A', '3')
    metric = next(r for r in rows if r['record_type'] == 'analytics_metric' and r['metric'] == 'heroHealing')
    assert (metric['player_id'], metric['value'], metric['sample_count']) == ('P', '', '0')
    record = next(r for r in rows if r['record_type'] == 'analytics_record')
    assert (record['match_id'], record['player_id'], record['metric'], record['value']) == ('42', 'P', 'heroDamage', '1200')
    assert any(r['record_type'] == 'analytics_hero' and r['hero_id'] == '12' for r in rows)


def test_all_export_includes_individually_tagged_overlay_rows():
    current = {'matchId': '1', 'overlays': {'player-card': {'player': {'name': 'Jane', 'side': 2, 'kda': [1, 0, 3]}}}}
    rows = csv_rows(full_export(current))
    card = next(r for r in rows if r['record_type'] == 'player_card')
    assert (card['scope'], card['overlay'], card['match_id'], card['kills'], card['deaths']) == (
        'overlay', 'player-card', '1', '1', '0')
