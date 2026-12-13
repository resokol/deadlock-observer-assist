"""Validate and transactionally import HUD Gold v1 exports into DSM history.

The Gold authoritative scopes are roster, confirmed and durable history.
Current/overlay rows are never tournament results. No nickname joins.
"""

import csv
from collections import Counter
from copy import deepcopy
import io
import json
from math import isfinite
from pathlib import Path
import re
import sqlite3
from time import time

from observer_assist.hud_export import SCHEMA, VERSION
from observer_assist.match_analytics import exact_souls
from observer_assist.tournaments import player_team_chain, validate_tournament
from .history import METRICS, PLAYER_FIELDS, _numeric, _duration
from .history import _account as _source_account

MAX_BYTES = 128 * 1024 * 1024
MAX_RECORDS = 250_000
csv.field_size_limit(MAX_BYTES)


def _fail(message):
    raise ValueError(message)


def _dict(value):
    if not isinstance(value, dict):
        _fail('Invalid HUD export object.')
    return value


def _list(value):
    if not isinstance(value, list) or len(value) > MAX_RECORDS:
        _fail('Invalid HUD export array.')
    return value


def _match_id(value):
    if type(value) not in (str, int) or not re.fullmatch(r'[1-9][0-9]{0,19}', str(value)):
        _fail('Invalid HUD Match ID.')
    return str(value)


def _external_id(value):
    if not isinstance(value, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', value):
        _fail('Invalid HUD tournament, team or player ID.')
    return value


def _account(value):
    if value is None or value == '':
        return None
    if type(value) not in (str, int) or not re.fullmatch(r'[0-9]{1,10}', str(value)) or not 0 < int(value) <= 0xffffffff:
        _fail('Invalid HUD Steam Account ID.')
    return str(int(value))


def _number(value, *, nullable=True):
    if value is None and nullable:
        return None
    if type(value) not in (int, float) or not 0 <= value <= 1e15 or not isfinite(value):
        _fail('Invalid HUD numeric metric.')
    return value


def _name(value):
    if not isinstance(value, str) or not value.strip() or len(value) > 512 or '\x00' in value:
        _fail('Invalid HUD display name.')
    return value


def _side(value):
    if type(value) is not int or value not in (2, 3):
        _fail('Invalid HUD team side.')
    return value


def _json(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(',', ':'))


def _load(text):
    def invalid(token):
        _fail('Invalid JSON number: ' + token)
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                _fail('Duplicate JSON key: ' + key)
            result[key] = value
        return result
    return json.loads(text, parse_constant=invalid, object_pairs_hook=unique)


def _history_record(record):
    record = _dict(record)
    match = _dict(record.get('match'))
    ident = _match_id(match.get('match_id'))
    if match.get('final') not in (True, False, 0, 1) or type(match.get('final')) not in (int, bool):
        _fail('Invalid HUD final flag.')
    if match.get('winning_side') is not None:
        _side(match['winning_side'])
        if not match['final']:
            _fail('Incomplete match cannot have a winner.')
    for field in ('first_observed', 'last_observed', 'started_at', 'sampled_at', 'duration_seconds'):
        _number(match.get(field), nullable=field not in ('first_observed', 'last_observed'))
    if match['last_observed'] < match['first_observed']:
        _fail('HUD observation timestamps are reversed.')
    if match.get('result_source', '') not in ('', 'source', 'operator'):
        _fail('Unknown HUD result source.')
    if not isinstance(match.get('season', ''), str):
        _fail('Invalid HUD season.')
    players, identities, slots = _list(record.get('players')), set(), set()
    if len(players) > 12:
        _fail('Too many HUD match players.')
    for player in players:
        player = _dict(player)
        side, slot = _side(player.get('side')), player.get('slot')
        if type(slot) is not int or not 0 <= slot < 6:
            _fail('Invalid HUD player slot.')
        account = _account(player.get('account_id'))
        identity = player.get('identity')
        valid = ('account:' + account if account else f'unknown:{ident}:{side}:{slot}')
        if identity != valid or identity in identities or (side, slot) in slots:
            _fail('Invalid or duplicate HUD player identity.')
        if _match_id(player.get('match_id')) != ident:
            _fail('HUD history player belongs to another match.')
        identities.add(identity)
        slots.add((side, slot))
        _name(player.get('name'))
        if player.get('hero_id') is not None and type(player['hero_id']) not in (str, int):
            _fail('Invalid HUD hero ID.')
        for metric in METRICS:
            _number(player.get(metric))
    snapshot = record.get('snapshot')
    if snapshot is not None:
        if _match_id(_dict(snapshot).get('matchId')) != ident:
            _fail('HUD snapshot belongs to another match.')
        if snapshot.get('final') is True and not match['final']:
            _fail('HUD raw and history final flags disagree.')
        if snapshot.get('winningSide') is not None and snapshot['winningSide'] != match.get('winning_side'):
            _fail('HUD raw and history winners disagree.')
    return {'match': {**match, 'match_id': ident},
            'players': [{**player, 'match_id': ident, 'account_id': _account(player.get('account_id'))}
                        for player in players], 'snapshot': snapshot}


def _tournament_record(tournament):
    try:
        data = validate_tournament(_dict(tournament))
    except (TypeError, KeyError, AttributeError, OverflowError) as error:
        raise ValueError('Invalid HUD tournament data.') from error
    _external_id(data['id'])
    for team in data['teams']:
        _external_id(team['id'])
        for player in team['players']:
            _external_id(player['id'])
            _account(player.get('accountId'))
    for match in data['matches']:
        _match_id(match['id'])
        if type(match['winner']) is not int:
            _fail('Invalid HUD winner.')
        sides = {2: 0, 3: 0}
        for player in match['players']:
            sides[_side(player['side'])] += 1
        if max(sides.values()) > 6:
            _fail('Too many HUD players on one side.')
    return data


def _current_record(current, known_ids):
    """One explicitly identified live observation, never a confirmed result."""
    if not isinstance(current, dict):
        return None
    raw = current.get('rawTelemetry') or current.get('telemetry')
    if raw is None and 'teams' in current:
        raw = current
    if not isinstance(raw, dict):
        return None
    value = current.get('matchId') or raw.get('matchId')
    if value is None:
        return None
    ident = _match_id(value)
    if ident in known_ids:
        return None  # durable history and confirmed records take precedence
    if raw.get('matchId') is not None and _match_id(raw['matchId']) != ident:
        _fail('HUD current match ID disagrees with its raw observation.')
    teams = raw.get('teams')
    if not isinstance(teams, list) or not 0 < len(teams) <= 2:
        return None
    players, sides, identities = [], set(), set()
    duration = _duration(raw)
    for team in teams:
        side = _side(_dict(team).get('side'))
        if side in sides:
            _fail('Duplicate current HUD team side.')
        sides.add(side)
        roster = _list(team.get('players'))
        if len(roster) > 6:
            _fail('Invalid current HUD roster.')
        for slot, player in enumerate(roster):
            if player is None:
                continue
            name = _name(_dict(player).get('name'))
            account = _source_account(player)
            identity = 'account:' + account if account else f'unknown:{ident}:{side}:{slot}'
            if identity in identities:
                _fail('Duplicate current HUD player identity.')
            identities.add(identity)
            hero = player.get('heroId')
            if hero is None:
                hero = player.get('hero')
            metrics = {field: _numeric(player.get(PLAYER_FIELDS.get(field, field))) for field in METRICS}
            metrics['souls'] = exact_souls(player)
            if metrics['souls'] is None and player.get('souls') is not None:
                metrics['souls_per_minute'] = None
            if metrics['healing'] is None:
                metrics['healing'] = _numeric(player.get('heroHealing'))
            if metrics['souls_per_minute'] is None and duration and metrics['souls'] is not None:
                metrics['souls_per_minute'] = 60 * metrics['souls'] / duration
            players.append({'match_id': ident, 'identity': identity, 'account_id': account,
                            'side': side, 'slot': slot, 'name': name, 'hero_id': hero, **metrics})
    if not players:
        return None
    sampled = _numeric(raw.get('sampledAt'))
    # Only a real Unix-ms sampling timestamp is used as wall clock. Otherwise
    # this is the actual local observation time, not an invented match start.
    stamp = sampled / 1000 if sampled and 1e12 <= sampled <= 4102444800000 else time()
    match = {'match_id': ident, 'first_observed': stamp, 'last_observed': stamp,
             'started_at': None, 'season': '', 'final': 0, 'winning_side': None,
             'duration_seconds': duration, 'sampled_at': sampled, 'result_source': ''}
    # Never turn a current export into an operator-confirmed result.
    snapshot = {**raw, 'matchId': ident, 'final': False, 'winningSide': None}
    return _history_record({'match': match, 'players': players, 'snapshot': snapshot})


def _csv_document(text):
    reader = csv.DictReader(io.StringIO(text, newline=''))
    if not reader.fieldnames or len(set(reader.fieldnames)) != len(reader.fieldnames) or not {
            'schema_version', 'scope', 'record_type', 'match_id', 'tournament_id', 'payload_json'
    }.issubset(reader.fieldnames):
        _fail('Not a HUD Gold CSV export.')
    histories, tournaments, referenced, current = {}, {}, set(), None
    for index, row in enumerate(reader):
        if index >= MAX_RECORDS or None in row or row.get('schema_version') != str(VERSION):
            _fail('Unsupported or malformed HUD CSV schema.')
        scope, kind = row['scope'], row['record_type']
        if scope not in ('current', 'overlay', 'history', 'roster', 'confirmed'):
            _fail('Unknown HUD CSV scope.')
        if scope == 'overlay':
            continue
        if scope == 'current':
            if kind == 'current_snapshot':
                if current is not None:
                    _fail('Duplicate HUD current snapshot.')
                current = _dict(_load(row['payload_json']))
                if row['match_id'] and current.get('matchId') is not None and row['match_id'] != str(current['matchId']):
                    _fail('Mismatched HUD current snapshot ID.')
            continue
        payload = _dict(_load(row['payload_json']))
        if scope == 'roster' and kind == 'tournament':
            ident = _external_id(payload.get('id'))
            if row['tournament_id'] != ident or ident in tournaments:
                _fail('Duplicate or mismatched HUD tournament row.')
            tournaments[ident] = payload
        elif scope in ('roster', 'confirmed'):
            referenced.add(_external_id(row['tournament_id']))
            # Canonical roster record includes the full tournament. Derivative
            # rows are never counted independently or used to mutate it.
        elif scope == 'history':
            ident = _match_id(row['match_id'])
            entry = histories.setdefault(ident, {'match': None, 'players': [], 'snapshot': None})
            if kind == 'match':
                if entry['match'] is not None or str(payload.get('match_id')) != ident:
                    _fail('Duplicate or mismatched HUD history match row.')
                entry['match'] = payload
            elif kind == 'player_match':
                if str(payload.get('match_id')) != ident:
                    _fail('HUD history player row references another match.')
                entry['players'].append(payload)
            elif kind == 'archived_snapshot':
                if entry['snapshot'] is not None:
                    _fail('Duplicate HUD archived snapshot.')
                entry['snapshot'] = payload
            else:
                _fail('Unknown HUD history record type.')
    if referenced - set(tournaments):
        _fail('HUD CSV lacks authoritative tournament records.')
    return {'schema': SCHEMA, 'version': VERSION, 'kind': 'all',
            'history': list(histories.values()), 'tournaments': list(tournaments.values()), 'current': current}


def parse_hud_import(source):
    """Return validated authoritative records, ignoring computed overlay views."""
    if isinstance(source, Path):
        if source.stat().st_size > MAX_BYTES:
            _fail('HUD export exceeds size limit.')
        source = source.read_bytes()
    if isinstance(source, bytes):
        if len(source) > MAX_BYTES:
            _fail('HUD export exceeds size limit.')
        source = source.decode('utf-8-sig')
    if isinstance(source, str):
        if len(source.encode('utf-8')) > MAX_BYTES:
            _fail('HUD export exceeds size limit.')
        text = source.lstrip('\ufeff\r\n \t')
        try:
            source = _load(text) if text.startswith('{') else _csv_document(text)
        except (csv.Error, TypeError, KeyError, RecursionError) as error:
            raise ValueError('Malformed HUD export.') from error
    document = _dict(source)
    # Legacy history export before Gold's version envelope.
    if 'schema' not in document and {'match', 'players', 'snapshot'}.issubset(document):
        document = {'schema': SCHEMA, 'version': VERSION, 'kind': 'match-history', **document}
    if document.get('schema') != SCHEMA or type(document.get('version')) is not int or document['version'] != VERSION:
        _fail('Unsupported HUD export schema or version.')
    kind = document.get('kind')
    if kind == 'match-history':
        history, tournaments = [document], []
    elif kind == 'all':
        history, tournaments = _list(document.get('history', [])), _list(document.get('tournaments', []))
    else:
        _fail('Only a full HUD export or match-history backup can be imported.')
    history = [_history_record(record) for record in history]
    tournaments = [_tournament_record(tournament) for tournament in tournaments]
    ids = [record['match']['match_id'] for record in history]
    tournament_ids = [t['id'] for t in tournaments]
    confirmed_ids = [m['id'] for t in tournaments for m in t['matches']]
    if len(set(ids)) != len(ids) or len(set(tournament_ids)) != len(tournament_ids) or len(set(confirmed_ids)) != len(confirmed_ids):
        _fail('Duplicate authoritative HUD IDs.')
    if kind == 'all':
        current = _current_record(document.get('current'), set(ids) | set(confirmed_ids))
        if current is not None:
            history.append(current)
    if not history and not tournaments:
        _fail('No valid match observation or authoritative tournament in the HUD export.')
    result = {'schema': SCHEMA, 'version': VERSION, 'kind': 'all',
              'history': history, 'tournaments': tournaments}
    if len(_json(result).encode('utf-8')) > MAX_BYTES:
        _fail('HUD export exceeds size limit.')
    return deepcopy(result)


def parse_match_archive(source):
    """Restore historical match rows without installing a tournament directory."""
    document = parse_hud_import(source)
    history = {str(r['match']['match_id']): r for r in document['history']}
    for tournament in document.pop('tournaments'):
        people = {p['id']: p for team in tournament['teams'] for p in team['players']}
        for result in tournament['matches']:
            ident = str(result['id'])
            record = history.get(ident)
            if record is None:
                sides = {2: [], 3: []}
                for measurement in result['players']:
                    person = people[measurement['playerId']]
                    sides[measurement['side']].append({**measurement, 'name': person['name'],
                                                       'accountId': person.get('accountId')})
                snapshot = {'matchId': ident, 'durationSeconds': result.get('durationSeconds'),
                            'teams': [{'side': side, 'players': rows} for side, rows in sides.items()]}
                record = _current_record(snapshot, set())
                if record is None:
                    now = time()
                    record = {'match': {'match_id': ident, 'first_observed': now, 'last_observed': now},
                              'players': [], 'snapshot': snapshot}
                history[ident] = record
            match = record['match']
            if match.get('winning_side') not in (None, result['winner']):
                _fail(f'Противоречивый результат матча {ident} в архиве.')
            match.update(final=1, winning_side=result['winner'], result_source='operator')
            if result.get('durationSeconds') is not None:
                match['duration_seconds'] = result['durationSeconds']
            if record.get('snapshot') is not None:
                record['snapshot'].update(final=True, winningSide=result['winner'])
    if not history:
        _fail('В файле нет записанных матчей. Турниры и составы поступают из HUD Manager.')
    return {**document, 'tournaments': [], 'history': list(history.values())}


class _Conflict(ValueError):
    pass


def _conflict(message):
    raise _Conflict(message)


def _one(db, sql, args):
    return db.execute(sql, args).fetchone()


def _merge_missing(old, new):
    """Preserve previously confirmed values, adding only new observations."""
    result = deepcopy(old)
    for key, value in new.items():
        if key not in result or result[key] is None:
            result[key] = deepcopy(value)
        elif isinstance(result[key], dict) and isinstance(value, dict):
            result[key] = _merge_missing(result[key], value)
    return result


def _merge_tournament(old, new):
    if not old:
        return deepcopy(new)
    result = deepcopy(old)
    result.update({k: deepcopy(v) for k, v in new.items() if k not in ('teams', 'matches', 'competition')})
    current=old.get('competition')
    incoming=new.get('competition')
    if incoming is not None and (current is None or incoming.get('revision',0)>current.get('revision',0) or incoming==current):
        result['competition']=deepcopy(incoming)
    teams = {t['id']: t for t in result['teams']}
    registrations = {p['id']: (t, p) for t in result['teams'] for p in t['players']}
    # Resolve team metadata first so swaps and transfers into a new team are
    # independent of archive ordering.
    for team in new['teams']:
        if team['id'] not in teams:
            teams[team['id']] = {**deepcopy(team), 'players': []}
            result['teams'].append(teams[team['id']])
        else:
            teams[team['id']].update({k: deepcopy(v) for k, v in team.items() if k != 'players'})
    for team in new['teams']:
        target = teams[team['id']]
        for player in team['players']:
            registered = registrations.get(player['id'])
            if registered is None:
                target['players'].append(deepcopy(player))
                continue
            origin, prior = registered
            old_account, account = _account(prior.get('accountId')), _account(player.get('accountId'))
            if old_account and account and old_account != account:
                _conflict('HUD player Steam identity changed: ' + player['id'])
            old_chain = player_team_chain(prior, origin['id'])
            new_chain = player_team_chain(player, target['id'])
            if old_chain != new_chain:
                if not old_account or old_account != account:
                    _conflict('HUD roster player moved without matching Steam identity: ' + player['id'])
                if len(new_chain) < len(old_chain) and old_chain[:len(new_chain)] == new_chain:
                    # Replaying an earlier export cannot roll back a confirmed move.
                    continue
                if len(old_chain) >= len(new_chain) or new_chain[:len(old_chain)] != old_chain:
                    _conflict('HUD roster player moved to another team without matching membership history: ' + player['id'])
            account_id = prior.get('accountId') or player.get('accountId')
            prior.update(deepcopy(player))
            prior['accountId'] = account_id
            if origin is not target:
                origin['players'].remove(prior)
                target['players'].append(prior)
    matches = {m['id']: m for m in result['matches']}
    for match in new['matches']:
        if match['id'] not in matches:
            result['matches'].append(deepcopy(match))
            continue
        prior = matches[match['id']]
        if any(prior[k] != match[k] for k in ('left', 'right', 'winner')):
            _conflict('Conflicting confirmed result: ' + match['id'])
        combined = _merge_missing(prior, match)
        players = {p['playerId']: p for p in combined['players']}
        for player in match['players']:
            known = players.get(player['playerId'])
            if known is None:
                combined['players'].append(deepcopy(player))
            elif known['side'] != player['side'] or (known.get('hero') is not None and player.get('hero') is not None and
                                                       known['hero'] != player['hero']):
                _conflict('Conflicting confirmed player result: ' + match['id'])
            else:
                known.update(_merge_missing(known, player))
        prior.update(combined)
    return _tournament_record(result)


def _unique_name(db, table, name, ident, tournament_id=None, exclude=None):
    where = ' AND tournament_id=?' if tournament_id is not None else ''
    args = (tournament_id,) if tournament_id is not None else ()
    if exclude is not None:
        where += ' AND id<>?'
        args += (exclude,)
    candidate, counter = name, 0
    while _one(db, f'SELECT id FROM {table} WHERE name=? COLLATE NOCASE' + where, (candidate, *args)):
        counter += 1
        candidate = f'{name} [HUD {ident[:8]}{("-" + str(counter)) if counter > 1 else ""}]'
    return candidate


def _tournament_mapping(db, tournament):
    from .live_tournament import replaceable_live_assignment
    ident = tournament['id']
    mapped = _one(db, 'SELECT local_id,payload FROM hud_gold_tournaments WHERE source_id=?', (ident,))
    candidates = set()
    for match in tournament['matches']:
        row = _one(db, 'SELECT * FROM tournament_matches WHERE match_id=?', (match['id'],))
        if row and not replaceable_live_assignment(db,match['id'],row):
            candidates.add(row['tournament_id'])
    if mapped:
        candidates.add(mapped['local_id'])
    if len(candidates) > 1:
        _conflict('HUD matches belong to conflicting local tournaments: ' + ident)
    if candidates:
        local_id = next(iter(candidates))
        other = _one(db, 'SELECT source_id FROM hud_gold_tournaments WHERE local_id=?', (local_id,))
        if other and other['source_id'] != ident:
            _conflict('Local tournament already linked to another HUD tournament: ' + ident)
    else:
        local_id = db.execute('INSERT INTO tournaments(name) VALUES (?)',
                              (_unique_name(db, 'tournaments', tournament['name'], ident),)).lastrowid
    merged = _merge_tournament(_load(mapped['payload']) if mapped else None, tournament)
    if mapped:
        db.execute('UPDATE tournaments SET name=? WHERE id=?',
                   (_unique_name(db,'tournaments',merged['name'],ident,exclude=local_id),local_id))
    db.execute('''INSERT INTO hud_gold_tournaments(source_id,local_id,payload) VALUES (?,?,?)
                  ON CONFLICT(source_id) DO UPDATE SET payload=excluded.payload''',
               (ident, local_id, _json(merged)))
    points = tournament.get('seriesPoints')
    if points is not None:
        db.execute("""INSERT INTO tournament_scoring(tournament_id,win_points,loss_points)
                      VALUES (?,?,?) ON CONFLICT(tournament_id) DO UPDATE SET
                      win_points=excluded.win_points,loss_points=excluded.loss_points""",
                   (local_id, points['win'], points['loss']))
    return local_id, merged


def _team_mapping(db, tournament, local_id):
    from .live_tournament import replaceable_live_assignment
    ident = tournament['id']
    teams = {}
    for team in tournament['teams']:
        team_id = team['id']
        mapped = _one(db, 'SELECT local_id FROM hud_gold_teams WHERE tournament_id=? AND source_id=?', (ident, team_id))
        candidates = {mapped['local_id']} if mapped else set()
        for match in tournament['matches']:
            for source, column in (('left', 'amber_team_id'), ('right', 'sapphire_team_id')):
                if match[source] == team_id:
                    row = _one(db, 'SELECT * FROM tournament_matches WHERE match_id=?', (match['id'],))
                    if row and row[column] is not None and not replaceable_live_assignment(db,match['id'],row):
                        candidates.add(row[column])
        # A transferred player's old DSM roster is not evidence that the
        # destination team and the old team are identical.
        accounts = {_account(p.get('accountId')) for p in team['players'] if not p.get('teamHistory')} - {None}
        for account in accounts:
            row = _one(db, 'SELECT team_id FROM tournament_rosters WHERE tournament_id=? AND account_id=?',
                       (local_id, account))
            if row:
                candidates.add(row['team_id'])
        if len(candidates) > 1:
            _conflict('HUD team identity conflicts with local roster or match sides: ' + team_id)
        if candidates:
            local = next(iter(candidates))
            if not _one(db, 'SELECT id FROM tournament_teams WHERE id=? AND tournament_id=?', (local, local_id)):
                _conflict('HUD team belongs to another local tournament: ' + team_id)
            other = _one(db, 'SELECT source_id FROM hud_gold_teams WHERE tournament_id=? AND local_id=?', (ident, local))
            if other and other['source_id'] != team_id:
                _conflict('Local team already linked to another HUD team: ' + team_id)
        else:
            local = db.execute('INSERT INTO tournament_teams(tournament_id,name) VALUES (?,?)',
                               (local_id, _unique_name(db, 'tournament_teams', team['name'], team_id, local_id))).lastrowid
        db.execute('INSERT OR IGNORE INTO hud_gold_teams VALUES (?,?,?)', (ident, team_id, local))
        if mapped:
            db.execute('UPDATE tournament_teams SET name=? WHERE id=?',
                       (_unique_name(db,'tournament_teams',team['name'],team_id,local_id,exclude=local),local))
        teams[team_id] = local
    # Every team has a stable mapping now. Allow a roster move only from an
    # explicitly recorded former team, never an unrelated native DSM team.
    for team in tournament['teams']:
        local = teams[team['id']]
        for player in team['players']:
            account = _account(player.get('accountId'))
            active = not team.get('archived') and not player.get('archived')
            if active and player.get('rosterImported') is True:
                from observer_assist.roster_sheet import key
                nickname=player.get('displayName') or player['name']
                nick=key(nickname)
                prior=_one(db,'SELECT account_id FROM tournament_sheet_rosters WHERE tournament_id=? AND team_id=? AND nick_key=?',
                           (local_id,local,nick))
                # Preserve a locally confirmed alias on any disagreement.
                by_account=_one(db,'SELECT team_id,nick_key FROM tournament_sheet_rosters WHERE tournament_id=? AND account_id=?',
                                (local_id,account)) if account else None
                if ((not prior or not prior['account_id'] or not account or prior['account_id']==account)
                        and (not by_account or (by_account['team_id'],by_account['nick_key'])==(local,nick))):
                    db.execute("""INSERT INTO tournament_sheet_rosters VALUES (?,?,?,?,?)
                         ON CONFLICT(tournament_id,team_id,nick_key) DO UPDATE SET
                         account_id=COALESCE(tournament_sheet_rosters.account_id,excluded.account_id)""",
                        (local_id,local,nick,nickname,account))
            if account is None:
                continue
            current = _one(db, 'SELECT team_id FROM tournament_rosters WHERE tournament_id=? AND account_id=?',
                           (local_id, account))
            active = not team.get('archived') and not player.get('archived')
            if current and current['team_id'] != local:
                former = {teams[previous] for previous in player.get('teamHistory', [])}
                if current['team_id'] not in former:
                    _conflict('HUD roster membership conflicts with an unrelated local team: ' + player['id'])
                db.execute('DELETE FROM tournament_rosters WHERE tournament_id=? AND account_id=?',
                           (local_id, account))
            if active:
                db.execute('INSERT OR IGNORE INTO tournament_rosters VALUES (?,?,?)', (local_id, local, account))
            else:
                db.execute('DELETE FROM tournament_rosters WHERE tournament_id=? AND team_id=? AND account_id=?',
                           (local_id, local, account))
    return teams


def _match_row(db, match_id, *, final, winning_side, duration=None, source='', record=None):
    record = record or {}
    old = _one(db, 'SELECT * FROM matches WHERE match_id=?', (match_id,))
    if old and final and winning_side is not None and old['final'] and old['winning_side'] is not None and old['winning_side'] != winning_side:
        _conflict('Conflicting confirmed winner for Match ID ' + match_id)
    # Outbox confirmation is authority even when older history has no final flag.
    outbox = _one(db, 'SELECT request FROM tournament_result_outbox WHERE match_id=?', (match_id,))
    if outbox and final and winning_side is not None and _load(outbox['request']).get('winner') != winning_side:
        _conflict('HUD result conflicts with DSM synchronized result: ' + match_id)
    if old:
        newer = record.get('last_observed') is not None and record['last_observed'] >= old['last_observed']
        winner = old['winning_side'] if old['winning_side'] is not None else winning_side if final else None
        confirmed = bool(old['final'] or final)
        stamp = record.get('last_observed') if newer else old['last_observed']
        first = min(old['first_observed'], record.get('first_observed', old['first_observed']))
        # Fill missing metadata. Never regress final metrics from an older archive.
        new_duration = duration if duration is not None and not old['final'] and (final or newer) else old['duration_seconds']
        if new_duration is None:
            new_duration = duration
        db.execute('''UPDATE matches SET first_observed=?,last_observed=?,started_at=COALESCE(started_at,?),
                      season=CASE WHEN season='' THEN ? ELSE season END,final=?,winning_side=?,
                      duration_seconds=?,sampled_at=CASE WHEN ? THEN COALESCE(?,sampled_at) ELSE COALESCE(sampled_at,?) END,
                      result_source=? WHERE match_id=?''',
                   (first, stamp, record.get('started_at'), record.get('season', ''), int(confirmed), winner, new_duration,
                    int(newer), record.get('sampled_at'), record.get('sampled_at'), 'operator' if source == 'operator' or old['result_source'] == 'operator'
                    else old['result_source'] or source, match_id))
    else:
        stamp = record.get('last_observed', time())
        db.execute('''INSERT INTO matches(match_id,first_observed,last_observed,started_at,season,final,winning_side,
                      duration_seconds,sampled_at,result_source) VALUES(?,?,?,?,?,?,?,?,?,?)''',
                   (match_id, record.get('first_observed', stamp), stamp, record.get('started_at'),
                    record.get('season', ''), int(final), winning_side if final else None, duration,
                    record.get('sampled_at'), source if final else ''))
    return old


def _put_person(db, identity, account, name, stamp, aliases=()):
    old = _one(db, 'SELECT account_id FROM players WHERE identity=?', (identity,))
    if old and old['account_id'] not in (None, account):
        _conflict('Conflicting stable Steam identity: ' + identity)
    db.execute('''INSERT INTO players VALUES(?,?,?,?) ON CONFLICT(identity) DO UPDATE SET
                  account_id=COALESCE(players.account_id,excluded.account_id),name=CASE WHEN excluded.last_seen>=players.last_seen
                  THEN excluded.name ELSE players.name END,last_seen=MAX(players.last_seen,excluded.last_seen)''',
               (identity, account, name, stamp))
    db.executemany('INSERT OR IGNORE INTO nicknames VALUES(?,?)',
                   [(identity, value) for value in set([name, *aliases]) if isinstance(value, str) and value])


def _put_result(db, match_id, identity, side, slot, name, hero, metrics, *, prefer_new=False):
    old = _one(db, 'SELECT * FROM player_results WHERE match_id=? AND identity=?', (match_id, identity))
    if old:
        if old['side'] != side or (hero is not None and old['hero_id'] is not None and str(hero) != old['hero_id']):
            _conflict('Conflicting stable player side or hero in Match ID ' + match_id)
        slot = old['slot']
    else:
        used = {r['slot'] for r in db.execute('SELECT slot FROM player_results WHERE match_id=? AND side=?', (match_id, side))}
        if slot in used or slot is None:
            slot = next((s for s in range(6) if s not in used), None)
        if slot is None:
            _conflict('Unresolved local roster overlap in Match ID ' + match_id)
    values = [metrics.get(key) if not old or old[key] is None or
              (prefer_new and metrics.get(key) is not None) else old[key] for key in METRICS]
    columns = ','.join(METRICS)
    updates = ','.join(f'{key}=excluded.{key}' for key in METRICS)
    db.execute(f'''INSERT INTO player_results(match_id,side,slot,identity,name,hero_id,{columns})
                 VALUES({','.join('?' for _ in range(6+len(METRICS)))})
                 ON CONFLICT(match_id,identity) DO UPDATE SET {updates},
                 hero_id=COALESCE(player_results.hero_id,excluded.hero_id)''',
               (match_id, side, slot, identity, name, str(hero) if hero is not None else None, *values))


def _hero_key(value):
    # Only a concrete numeric game hero ID identifies a participant within
    # one side of the same match. Names/aliases/absent IDs are not proof.
    if type(value) in (str, int) and re.fullmatch(r'[1-9][0-9]*', str(value)):
        return str(value)
    return None


def _reconcile_local_roster(db, match, roster):
    """Archive unidentified observations without discarding measurements.

    A local observation may contribute statistics only when its hero ID is
    an exact, unique match in both lineups on the same side. Preserve even
    linked observations for inspection. Never join by nickname.
    """
    match_id = match['id']
    confirmed = [(player, roster[player['playerId']][0]) for player in match['players']]
    local = db.execute('''SELECT r.*,p.account_id FROM player_results r
                          JOIN players p USING(identity) WHERE match_id=?
                          ORDER BY side,slot''', (match_id,)).fetchall()
    linked = {}
    for side in {player['side'] for player, _ in confirmed}:
        incoming = [(player, identity) for player, identity in confirmed if player['side'] == side]
        observed = [row for row in local if row['side'] == side]
        incoming_counts = Counter(_hero_key(player.get('hero')) for player, _ in incoming)
        observed_counts = Counter(_hero_key(row['hero_id']) for row in observed)
        targets = {_hero_key(player.get('hero')): identity for player, identity in incoming}
        for row in observed:
            hero = _hero_key(row['hero_id'])
            target = targets.get(hero) if hero and incoming_counts[hero] == observed_counts[hero] == 1 else None
            if not row['identity'].startswith('unknown:') or row['account_id'] is not None:
                if target and target != row['identity'] and row['account_id'] is not None:
                    _conflict('Conflicting verified player identity in Match ID ' + match_id +
                              '. Check Steam IDs in the HUD roster and the local match.')
                continue
            payload = dict(row)
            archived = _one(db, '''SELECT payload,confirmed_identity FROM hud_unidentified_results
                                   WHERE match_id=? AND identity=?''', (match_id, row['identity']))
            if archived:
                if _load(archived['payload']) != payload or (
                        target and archived['confirmed_identity'] not in (None, target)):
                    _conflict('Conflicting archived observation in Match ID ' + match_id)
                if target and archived['confirmed_identity'] is None:
                    db.execute('''UPDATE hud_unidentified_results SET confirmed_identity=?
                                  WHERE match_id=? AND identity=?''', (target, match_id, row['identity']))
            else:
                db.execute('''INSERT INTO hud_unidentified_results(match_id,identity,payload,confirmed_identity)
                              VALUES(?,?,?,?)''', (match_id, row['identity'], _json(payload), target))
            if target:
                linked[target] = row
            # Remove from canonical analytics only after durable archival.
            db.execute('DELETE FROM player_results WHERE match_id=? AND identity=?',
                       (match_id, row['identity']))
    return linked


def _merge_account_identity(db, source, target):
    for row in db.execute('SELECT * FROM player_results WHERE identity=?', (source,)).fetchall():
        if _one(db, 'SELECT 1 FROM history_gold_corrections WHERE match_id=?', (row['match_id'],)):
            # The local correction retains its pre-edit source UUID/slot;
            # updating the global HUD registration must never alter this row.
            continue
        existing = _one(db, 'SELECT side,hero_id FROM player_results WHERE match_id=? AND identity=?', (row['match_id'], target))
        if existing is None:
            db.execute('UPDATE player_results SET identity=? WHERE match_id=? AND identity=?',
                       (target, row['match_id'], source))
        else:
            _put_result(db, row['match_id'], target, row['side'], row['slot'], row['name'],
                        row['hero_id'], dict(row))
            db.execute('DELETE FROM player_results WHERE match_id=? AND identity=?', (row['match_id'], source))
    db.execute('INSERT OR IGNORE INTO nicknames SELECT ?,name FROM nicknames WHERE identity=?', (target, source))
    db.execute('UPDATE hud_unidentified_results SET confirmed_identity=? WHERE confirmed_identity=?', (target, source))


def _receipted_correction(db, match_id):
    return _one(db, '''SELECT o.request FROM tournament_result_outbox o
                       JOIN history_gold_corrections c USING(match_id)
                       WHERE o.match_id=? AND o.receipt IS NOT NULL''', (match_id,))


def _import_tournament(db, tournament):
    from .live_tournament import replaceable_live_assignment
    local_id, canonical = _tournament_mapping(db, tournament)
    # Previously retained canonical payloads are never a reason to undo a
    # local edit/deletion. Suppressed matches do not supply mapping evidence.
    canonical = {**canonical, 'matches': [
        match for match in canonical['matches'] if _receipted_correction(db, match['id']) or not _one(
            db, "SELECT 1 FROM history_local_changes WHERE match_id=? AND (action IN ('edited','deleted') "
                "OR EXISTS(SELECT 1 FROM history_gold_corrections WHERE match_id=history_local_changes.match_id))",
            (match['id'],))]}
    teams = _team_mapping(db, canonical, local_id)
    roster = {}
    for team in canonical['teams']:
        for player in team['players']:
            source_id = player['id']
            account = _account(player.get('accountId'))
            identity = 'account:' + account if account else f"hud:{canonical['id']}:{source_id}"
            prior = _one(db, 'SELECT identity FROM hud_gold_players WHERE tournament_id=? AND source_id=?',
                         (canonical['id'], source_id))
            # A registered UUID stays stable even if an account is supplied later.
            _put_person(db, identity, account, player['name'], time(),
                        [player.get('displayName'), *player.get('gameNames', [])])
            if prior and prior['identity'] != identity:
                if not prior['identity'].startswith('hud:') or not account:
                    _conflict('HUD registered player changed identity: ' + source_id)
                _merge_account_identity(db, prior['identity'], identity)
            db.execute('''INSERT INTO hud_gold_players VALUES(?,?,?) ON CONFLICT(tournament_id,source_id)
                          DO UPDATE SET identity=excluded.identity''', (canonical['id'], source_id, identity))
            roster[source_id] = (identity, player)
    for match in canonical['matches']:
        ident = match['id']
        corrected_receipt = _receipted_correction(db, ident)
        if not corrected_receipt:
            old = _match_row(db, ident, final=True, winning_side=match['winner'],
                             duration=match.get('durationSeconds'), source='operator')
        local_pair = teams[match['left']], teams[match['right']]
        prior = _one(db, 'SELECT * FROM tournament_matches WHERE match_id=?', (ident,))
        if prior and not replaceable_live_assignment(db,ident,prior) and (prior['tournament_id'] != local_id or
                      any(prior[key] is not None and prior[key] != value for key, value in zip(
                          ('amber_team_id', 'sapphire_team_id'), local_pair))):
            _conflict('Conflicting local tournament assignment for Match ID ' + ident)
        outbox = _one(db, 'SELECT request FROM tournament_result_outbox WHERE match_id=?', (ident,))
        if outbox:
            request = _load(outbox['request'])
            if (request['tournamentId'], request['left'], request['right']) != (canonical['id'], match['left'], match['right']):
                _conflict('DSM synchronized result belongs to another HUD context: ' + ident)
            if corrected_receipt and request['winner'] != match['winner']:
                _conflict('HUD result differs from the original sent DSM result: ' + ident)
        db.execute('''INSERT INTO tournament_matches VALUES(?,?,?,?,1) ON CONFLICT(match_id) DO UPDATE SET
                     tournament_id=excluded.tournament_id,amber_team_id=excluded.amber_team_id,
                     sapphire_team_id=excluded.sapphire_team_id,manual=1''',
                   (ident, local_id, *local_pair))
        if corrected_receipt:
            # The first Gold sync may follow a local correction to an already
            # sent result. Retain the true canonical source result and its
            # assignment, but never apply its metrics/winner to local rows.
            continue
        linked = _reconcile_local_roster(db, match, roster)
        for player in match['players']:
            identity, person = roster[player['playerId']]
            metrics = {field: player.get(PLAYER_FIELDS.get(field, field)) for field in METRICS}
            if metrics['healing'] is None:
                metrics['healing'] = player.get('heroHealing')
            metrics['souls'] = exact_souls(player)
            if metrics['souls_per_minute'] is None and metrics['souls'] is not None and match.get('durationSeconds'):
                metrics['souls_per_minute'] = 60 * metrics['souls'] / match['durationSeconds']
            source = linked.get(identity)
            if source is not None:
                for field in METRICS:
                    if source[field] is not None and (metrics[field] is None or bool(old and old['final'])):
                        metrics[field] = source[field]
            _put_result(db, ident, identity, player['side'], source['slot'] if source is not None else None,
                        person['name'], player.get('hero'), metrics,
                        prefer_new=not bool(old and old['final']))
        # An extra unlinked local identity stays separate; no forced name join.
        # A second full lineup cannot be inserted (slot capacity checked above).


def _import_history(db, record):
    match = record['match']
    ident = str(match['match_id'])
    old = _match_row(db, ident, final=bool(match['final']), winning_side=match.get('winning_side'),
                     duration=match.get('duration_seconds'), source=match.get('result_source', ''), record=match)
    prior = _one(db, 'SELECT payload FROM hud_gold_history WHERE match_id=?', (ident,))
    old_record = _load(prior['payload']) if prior else None
    if old_record and old_record['match']['last_observed'] > match['last_observed']:
        chosen = old_record
    elif old_record and old_record['match']['final'] and not match['final']:
        chosen = old_record
    else:
        chosen = record
    db.execute('''INSERT INTO hud_gold_history VALUES(?,?) ON CONFLICT(match_id) DO UPDATE SET payload=excluded.payload''',
               (ident, _json(chosen)))
    assigned = _one(db, 'SELECT tournament_id FROM tournament_matches WHERE match_id=?', (ident,))
    gold = assigned and _one(db, 'SELECT 1 FROM hud_gold_tournaments WHERE local_id=?', (assigned['tournament_id'],))
    for player in record['players']:
        identity = player['identity']
        current = _one(db, 'SELECT 1 FROM player_results WHERE match_id=? AND identity=?', (ident, identity))
        if not current and gold:
            # Canonical tournament rows are authoritative. Preserve any
            # unmatched raw identity in the sidecar rather than counting a
            # possible duplicate participant alongside a confirmed UUID.
            continue
        if not current and identity.startswith('unknown:'):
            occupied = _one(db, 'SELECT 1 FROM player_results WHERE match_id=? AND side=? AND slot=?',
                            (ident, player['side'], player['slot']))
            if occupied:
                # Ambiguous observation: preserve the raw record but do not
                # invent a duplicate participant for an occupied coordinate.
                continue
        _put_person(db, identity, _account(player.get('account_id')), player['name'], match['last_observed'])
        _put_result(db, ident, identity, player['side'], player['slot'], player['name'],
                    player.get('hero_id'), player,
                    prefer_new=bool(not gold and (not old or not old['final'] and match['last_observed'] >= old['last_observed'])))


def _import(store, document, *, commit, live_context=False):
    context = None
    if live_context:
        from observer_assist.tournament_live_context import read_context
        context=read_context(document)
    data = parse_hud_import(document)
    matches = {m['id'] for t in data['tournaments'] for m in t['matches']}
    matches.update(str(row['match']['match_id']) for row in data['history'])
    identities = {('account:' + account if (account := _account(player.get('accountId'))) else
                   f"hud:{t['id']}:{player['id']}") for t in data['tournaments']
                  for team in t['teams'] for player in team['players']}
    identities.update(player['identity'] for record in data['history'] for player in record['players'])
    report = {'tournaments': len(data['tournaments']),
              'teams': sum(len(t['teams']) for t in data['tournaments']),
              'players': len(identities),
              'matches': len(matches), 'new_matches': 0, 'existing_matches': 0,
              'conflicts': [], 'skipped_local_matches': [], 'applied': False}
    # The preview is exactly the same operation inside a rolled-back SQLite
    # transaction. Apply rechecks conflicts against current durable state.
    with store._lock:
        db = store._db
        db.execute('BEGIN IMMEDIATE')
        try:
            for ident in sorted(matches):
                change = _one(db, "SELECT action FROM history_local_changes WHERE match_id=? AND "
                                  "(action IN ('edited','deleted') OR EXISTS(SELECT 1 FROM history_gold_corrections "
                                  "WHERE match_id=history_local_changes.match_id))", (ident,))
                if change:
                    report['skipped_local_matches'].append({'match_id': ident, 'action': change['action']})
            suppressed = {row['match_id'] for row in report['skipped_local_matches']}
            eligible = matches - suppressed
            report['existing_matches'] = sum(bool(_one(db, 'SELECT 1 FROM matches WHERE match_id=?', (ident,))) for ident in eligible)
            report['new_matches'] = len(eligible) - report['existing_matches']
            tournaments = [{**t, 'matches': [m for m in t['matches'] if m['id'] not in suppressed or
                                               _receipted_correction(db, m['id'])]}
                           for t in data['tournaments']]
            history = [r for r in data['history'] if str(r['match']['match_id']) not in suppressed]
            for index, (function, value) in enumerate(
                [(_import_tournament, t) for t in tournaments] +
                [(_import_history, record) for record in history]
            ):
                savepoint = 'hud_import_' + str(index)
                db.execute('SAVEPOINT ' + savepoint)
                try:
                    function(db, value)
                except (_Conflict, sqlite3.IntegrityError, ValueError) as error:
                    db.execute('ROLLBACK TO ' + savepoint)
                    report['conflicts'].append(str(error))
                finally:
                    db.execute('RELEASE ' + savepoint)
            if context and not report['conflicts']:
                from .live_tournament import save_context
                try:
                    save_context(store,context)
                except (ValueError,sqlite3.IntegrityError) as error:
                    report['conflicts'].append(str(error))
            if commit and not report['conflicts']:
                db.commit()
                report['applied'] = True
            else:
                db.rollback()
        except BaseException:
            db.rollback()
            raise
    return report


def preview_hud_import(store, document, *, live_context=False):
    return _import(store, document, commit=False, live_context=live_context)


def apply_hud_import(store, document, *, live_context=False):
    return _import(store, document, commit=True, live_context=live_context)
