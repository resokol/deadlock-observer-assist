"""Versioned local export format, preserving the exact recorded payloads.

CSV is a tagged union of record types; IDs are never derived from nicknames.
Source scopes are distinct: 'current' is a live observation, 'history' a
durable observation, and 'confirmed' an operator-confirmed tournament result.
Only the latter asserts a tournament match result. Empty columns mean unknown
or inapplicable; the JSON payload retains nulls, arrays and original values.
"""

import csv
import io
import json
from math import isfinite
import re
from copy import deepcopy
from unicodedata import normalize

SCHEMA = 'deadlock-hud-export'
VERSION = 1
OVERLAYS = ('stats', 'hero-stats', 'player-card', 'fight-recap', 'purchases',
            'overview', 'tournament-analytics')
CSV_FIELDS = (
    'schema_version', 'scope', 'overlay', 'record_type', 'match_id', 'tournament_id',
    'tournament_name', 'team_id', 'team_side', 'team_name', 'player_id', 'account_id',
    'slot', 'player_name', 'display_name', 'hero_id', 'hero', 'lane', 'final',
    'winning_side', 'result_source', 'duration_seconds', 'game_seconds', 'sampled_at',
    'first_observed', 'last_observed', 'started_at', 'season', 'kills', 'deaths',
    'assists', 'souls', 'net_worth', 'hero_damage', 'objective_damage', 'healing',
    'hero_healing', 'self_healing', 'souls_per_minute', 'damage_per_minute', 'accuracy',
    'headshot_rate', 'kill_participation', 'matches', 'wins', 'win_rate',
    'item_id', 'item_name', 'tier', 'metric', 'value', 'sample_count', 'picks', 'payload_json',
)
ALIASES = {
    'player_name': ('name', 'player'), 'display_name': ('displayName',),
    'hero_id': ('heroId',), 'hero': ('heroName', 'hero'), 'lane': ('lane',),
    'winning_side': ('winningSide', 'winner', 'winnerSide'), 'duration_seconds': ('durationSeconds',),
    'game_seconds': ('gameSeconds',), 'sampled_at': ('sampledAt',),
    'net_worth': ('netWorth',), 'hero_damage': ('heroDamage',),
    'objective_damage': ('objectiveDamage',), 'hero_healing': ('heroHealing',),
    'self_healing': ('selfHealing',), 'souls_per_minute': ('soulsPerMinute',),
    'damage_per_minute': ('damagePerMinute',), 'headshot_rate': ('headshotRate',),
    'kill_participation': ('killParticipation',), 'win_rate': ('winRate',),
    'item_id': ('itemId',), 'sample_count': ('n', 'samples'),
}
METRICS = ('kills', 'deaths', 'assists', 'souls', 'net_worth', 'hero_damage',
           'objective_damage', 'healing', 'hero_healing', 'self_healing', 'souls_per_minute',
           'damage_per_minute', 'accuracy', 'headshot_rate', 'kill_participation',
           'matches', 'wins', 'win_rate')


def _obj(value):
    return value if isinstance(value, dict) else {}


def _list(value):
    return value if isinstance(value, (list, tuple)) else ()


def _first(data, *keys):
    return next((data[key] for key in keys if key in data and data[key] is not None), None)


def _id(value):
    if isinstance(value, str) and value:
        return value
    if type(value) is int and value > 0:
        return str(value)
    return None


def _account(data):
    for key in ('account_id', 'accountId', '_accountId', 'steamId', 'steamId64'):
        value = _id(data.get(key))
        if not value or not re.fullmatch(r'[0-9]{1,20}', value):
            continue
        result = int(value)
        if key.startswith('steamId'):
            result -= 76561197960265728
        if 0 < result <= 0xffffffff:
            return str(result)
    return None


def _numeric(value):
    if type(value) is int:
        return value
    if type(value) is float:
        return value if isfinite(value) else None
    if isinstance(value, str):
        match = re.fullmatch(r'(\d+(?:[.,]\d+)?)\s*(k)?', value.strip(), re.IGNORECASE)
        if match:
            parsed = float(match[1].replace(',', '.')) * (1000 if match[2] else 1)
            return parsed if isfinite(parsed) else None
    return None


def _seconds(data):
    seconds = _numeric(_first(data, 'durationSeconds', 'duration_seconds'))
    if seconds is not None:
        return seconds
    clock = data.get('gameClock')
    if isinstance(clock, str) and (match := re.fullmatch(r'(\d+):([0-5]\d)', clock)):
        return 60 * int(match[1]) + int(match[2])
    return None


def _row(rows, record_type, payload, context, **fields):
    data = _obj(payload)
    row = {**context, 'record_type': record_type, 'payload': payload}
    for field in CSV_FIELDS:
        if (field not in row and field not in ('schema_version', 'payload_json')
                and (field != 'player_name' or record_type in ('player_match', 'fight_player',
                     'overlay_player', 'player_card', 'selected_player', 'tournament_player'))):
            value = _first(data, field, *ALIASES.get(field, ()))
            if value is not None and not isinstance(value, (list, dict, tuple)):
                row[field] = _numeric(value) if field in METRICS else value
    row.update(fields)
    rows.append(row)
    return row


def _player(rows, player, context, *, kind='player_match', ident=None, roster=None):
    data = _obj(player)
    if not data:
        return
    roster = _obj(roster)
    account = _account(data) or _account(roster)
    identity = _id(ident) or _id(_first(data, 'identity', 'playerId', 'player_id'))
    if identity is None and account is not None:
        identity = 'account:' + account
    # Team side and slot are observation coordinates, not persistent identities.
    name = _first(data, 'name', 'player') or roster.get('name')
    fields = dict(player_id=identity, account_id=account, player_name=name,
                  display_name=data.get('displayName', roster.get('displayName')))
    if kind == 'player_match' and type(data.get('hero')) is int and not data.get('heroId'):
        fields.update(hero_id=data['hero'], hero=data.get('heroName'))
    if isinstance(data.get('kda'), list) and len(data['kda']) == 3:
        for key, value in zip(('kills', 'deaths', 'assists'), data['kda']):
            if data.get(key) is None:
                fields[key] = _numeric(value)
    _row(rows, kind, data, context, **fields)
    # All nested payloads are retained, with additional importable event rows
    # when purchase telemetry actually provides an event.
    purchase_context = {**context, **fields}
    for event in _list(data.get('purchaseHistory')):
        if isinstance(event, dict):
            _row(rows, 'purchase', event, purchase_context,
                 item_name=event.get('name'))


def _team_rows(rows, data, context, *, player_kind):
    for team in _list(data.get('teams')):
        if not isinstance(team, dict):
            continue
        team_context = {**context, 'team_side': team.get('side'),
                        'team_id': _id(_first(team, 'teamId', 'team_id', 'id')),
                        'team_name': team.get('name')}
        _row(rows, 'team', team, team_context)
        for slot, player in enumerate(_list(team.get('players'))):
            _player(rows, player, {**team_context, 'slot': slot}, kind=player_kind)


def _current_rows(rows, current):
    root = _obj(current)
    telemetry = (_obj(root.get('rawTelemetry')) or _obj(root.get('telemetry'))
                 if 'rawTelemetry' in root or 'telemetry' in root else root)
    # Root can be a container of overlay data, not an actual match observation.
    if telemetry is root and 'overlays' in root and 'teams' not in root:
        telemetry = {}
    context = {'scope': 'current',
               'match_id': _id(root.get('matchId')) or _id(telemetry.get('matchId'))}
    _row(rows, 'current_snapshot', current, context)
    if telemetry:
        _row(rows, 'match', telemetry, context, duration_seconds=_seconds(telemetry))
        _team_rows(rows, telemetry, context, player_kind='player_match')
    for route, data in _obj(root.get('overlays')).items():
        if route in OVERLAYS:
            rows.extend(_overlay_rows(route, data, match_id=context['match_id']))


def _history_rows(rows, record):
    match = _obj(record.get('match'))
    snapshot = record.get('snapshot')
    context = {'scope': 'history', 'match_id': _id(match.get('match_id'))}
    _row(rows, 'match', match, context, final=bool(match['final']) if 'final' in match else None)
    for player in _list(record.get('players')):
        if isinstance(player, dict):
            _player(rows, player, {**context, 'team_side': player.get('side'),
                                   'slot': player.get('slot')})
    if snapshot is not None:
        _row(rows, 'archived_snapshot', snapshot, context)


def _tournament_rows(rows, tournament):
    context = {'scope': 'roster', 'tournament_id': _id(tournament.get('id')),
               'tournament_name': tournament.get('name')}
    _row(rows, 'tournament', tournament, context)
    roster = {}
    teams = {}
    for team in _list(tournament.get('teams')):
        if not isinstance(team, dict):
            continue
        team_id = _id(team.get('id'))
        teams[team_id] = team
        team_context = {**context, 'team_id': team_id, 'team_name': team.get('name')}
        _row(rows, 'tournament_team', team, team_context)
        for player in _list(team.get('players')):
            if isinstance(player, dict):
                ident = _id(player.get('id'))
                if ident is not None:
                    roster[ident] = player
                _player(rows, player, team_context, kind='tournament_player', ident=ident)
    for match in _list(tournament.get('matches')):
        if not isinstance(match, dict):
            continue
        match_context = {**context, 'scope': 'confirmed', 'match_id': _id(match.get('id'))}
        _row(rows, 'match', match, match_context, final=True, duration_seconds=_seconds(match))
        for side, key in ((2, 'left'), (3, 'right')):
            team_id = _id(match.get(key))
            if team_id is None:
                continue
            team_context = {**match_context, 'team_side': side, 'team_id': team_id,
                            'team_name': _obj(teams.get(team_id)).get('name')}
            metrics = _obj(_obj(match.get('teamMetrics')).get(str(side)))
            _row(rows, 'team', metrics, team_context)
            for player in _list(match.get('players')):
                if isinstance(player, dict) and player.get('side') == side:
                    ident = _id(player.get('playerId'))
                    _player(rows, player, team_context, ident=ident, roster=roster.get(ident))


def full_export(current, history=(), tournaments=()):
    """Create a detached, versioned document with stable import rows and originals."""
    current, history, tournaments = deepcopy((current, list(history), list(tournaments)))
    rows = []
    if current is not None:
        _current_rows(rows, current)
    for record in history:
        if isinstance(record, dict):
            _history_rows(rows, record)
    for tournament in tournaments:
        if isinstance(tournament, dict):
            _tournament_rows(rows, tournament)
    return {'schema': SCHEMA, 'version': VERSION, 'kind': 'all',
            'current': current, 'history': history, 'tournaments': tournaments, 'rows': rows}


def _analytics_rows(rows, data, context):
    def identity(row, *, player=False, team=False):
        return {**context, 'match_id': _id(row.get('matchId')),
                'player_id': _id(_first(row, 'playerId', 'id')) if player else None,
                'team_id': _id(_first(row, 'teamId', 'id')) if team else _id(row.get('teamId')),
                'player_name': row.get('name') if player else None,
                'team_name': row.get('name') if team else row.get('teamName')}

    for team in _list(data.get('teams')):
        if isinstance(team, dict):
            _row(rows, 'analytics_team', team, identity(team, team=True))
    for player in _list(data.get('players')):
        if not isinstance(player, dict):
            continue
        ctx = identity(player, player=True)
        _row(rows, 'analytics_player', player, ctx)
        for metric, summary in _obj(player.get('metrics')).items():
            _row(rows, 'analytics_metric', summary, ctx, metric=metric)
    for metric, leaders in _obj(data.get('leaders')).items():
        for leader in _list(leaders):
            if isinstance(leader, dict):
                _row(rows, 'analytics_leader', leader, identity(leader, player=True), metric=metric)
    for metric, record in _obj(data.get('records')).items():
        if isinstance(record, dict):
            _row(rows, 'analytics_record', record, identity(record, player=True), metric=metric)
    for key, kind in (('heroes', 'analytics_hero'), ('playerHeroes', 'analytics_player_hero'),
                      ('builds', 'analytics_build'), ('lanes', 'analytics_lane'),
                      ('objectives', 'analytics_objective')):
        for item in _list(data.get(key)):
            if not isinstance(item, dict):
                continue
            ctx = identity(item, player=key in ('playerHeroes', 'objectives'))
            fields = {}
            if type(item.get('hero')) is int:
                fields.update(hero_id=item['hero'], hero=item.get('heroName'))
            _row(rows, kind, item, ctx, **fields)


def _overlay_rows(name, data, *, match_id=None):
    payload = _obj(data)
    nested = _obj(payload.get('match')) or _obj(payload.get('telemetry'))
    context = {'scope': 'overlay', 'overlay': name,
               'match_id': _id(payload.get('matchId')) or _id(nested.get('matchId')) or _id(match_id),
               'tournament_id': _id(payload.get('tournamentId')),
               'tournament_name': payload.get('tournamentName')}
    if name == 'tournament-analytics':
        context['match_id'] = _id(payload.get('matchId'))
    rows = []
    _row(rows, 'overlay', data, context)
    if name == 'tournament-analytics':
        _analytics_rows(rows, payload, context)
    elif name == 'fight-recap':
        recap = _obj(payload.get('recap'))
        if recap:
            _row(rows, 'fight', recap, context)
            _team_rows(rows, recap, context, player_kind='fight_player')
            for event in _list(recap.get('events')):
                _row(rows, 'fight_event', event, context)
    elif name == 'player-card':
        player = _obj(payload.get('player'))
        if player:
            _player(rows, player, {**context, 'team_side': player.get('side')}, kind='player_card')
    else:
        source = nested or payload
        _team_rows(rows, source, context, player_kind='player_match' if name == 'stats' else 'overlay_player')
        for lane in _list(source.get('lanes')):
            _row(rows, 'lane', lane, context)
        if name == 'purchases':
            selected = _obj(source.get('selected'))
            if selected.get('purchaseHistory'):
                _player(rows, selected, context, kind='selected_player')
    return rows


def overlay_export(route, data, *, match_id=None):
    """Export the exact data served to the named Alt1-7 overlay."""
    name = route.strip('/').removeprefix('api/v1/')
    if name not in OVERLAYS:
        raise ValueError('Unknown overlay export.')
    data = deepcopy(data)
    rows = _overlay_rows(name, data, match_id=match_id)
    return {'schema': SCHEMA, 'version': VERSION, 'kind': 'overlay', 'overlay': name,
            'match_id': rows[0]['match_id'], 'data': data, 'rows': rows}


def _safe_cell(value):
    if value is None:
        return ''
    if isinstance(value, bool):
        return 'true' if value else 'false'
    if isinstance(value, str):
        # Excel/LibreOffice may ignore leading whitespace/control characters.
        # Keep the unmodified value in payload_json for lossless re-import.
        # Some locales recognize full-width formula prefixes as well.
        normalized = normalize('NFKC', value)
        start = normalized.lstrip()
        leading = normalized[:len(normalized) - len(start)]
        if (start.startswith(('=', '+', '-', '@', '\ufeff')) or
                any(ord(char) < 32 or ord(char) == 127 for char in leading + start[:1])):
            return "'" + value
    return value


def _json(value, **kwargs):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, **kwargs)


def encode_export(document, file_format):
    if file_format == 'json':
        return _json(document, indent=2).encode('utf-8'), 'application/json; charset=utf-8'
    if file_format != 'csv':
        raise ValueError('Unsupported export format.')
    result = io.StringIO(newline='')
    writer = csv.DictWriter(result, CSV_FIELDS)
    writer.writeheader()
    for row in document['rows']:
        values = {field: _safe_cell(row.get(field)) for field in CSV_FIELDS}
        values['schema_version'] = VERSION
        payload = row.get('payload')
        # Normal rows contain objects/arrays. JSON string values are wrapped to
        # ensure that no spreadsheet treats a payload as a formula either.
        values['payload_json'] = _json(payload if isinstance(payload, (dict, list)) else
                                       {'value': payload}, separators=(',', ':'))
        writer.writerow(values)
    return result.getvalue().encode('utf-8'), 'text/csv; charset=utf-8'
