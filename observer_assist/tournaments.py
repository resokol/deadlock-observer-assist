"""Tournament-scoped results. Only explicitly confirmed live matches enter the database."""
from copy import deepcopy
from datetime import datetime, timezone
from base64 import b64decode, b64encode
from binascii import Error as Base64Error
from collections import Counter
import json
import hashlib
from io import BytesIO
import os
import time
import tempfile
from math import isfinite
from pathlib import Path
import re
import sqlite3
import struct
import zlib
from statistics import mean
from threading import RLock
from uuid import uuid4

from .match_analytics import exact_souls


MAX_MATCHES = 1000
MAX_TEAM_HISTORY = 1024
MAX_LOGO_BYTES = 1152 * 1024
MAX_LOGO_DIMENSION = 512
MAX_LOGOS_ENCODED_BYTES = 8 * 1024 * 1024
LOGO_PREFIX = 'data:image/png;base64,'
_MAX_GAME_NAMES = 16
MIN_NICKNAME_SCALE, MAX_NICKNAME_SCALE = 60, 150
DEFAULT_NICKNAME_SCALE = 100
# Gold v1 optional team objective fields. Keep producer and validator on the
# same fixed list; Titan was introduced by HUD 0.4.35.
STRUCTURE_METRIC_FIELDS = ('guardians', 'walkers', 'base', 'titan', 'shrines', 'patron')


def validate_nickname_scale(value):
    if type(value) is not int or not MIN_NICKNAME_SCALE <= value <= MAX_NICKNAME_SCALE:
        raise ValueError('Размер ника должен быть от 60 до 150%.')
    return value


def validate_series_points(points):
    if (not isinstance(points, dict) or set(points) != {'win', 'loss'} or
            any(type(n) is not int or not -(2**31) <= n < 2**31 for n in points.values())):
        raise ValueError('Некорректные очки за серию.')
    return points


def validate_team_logo(value):
    """Accept only small, canonical, non-interlaced RGB/RGBA PNGs.

    All images from the UI are decoded and normalized to this format. Validate
    peer data too, including the complete compressed pixel stream, so external
    URLs, executable image formats and decompression bombs never reach HUDs.
    """
    if value is None:
        return None
    def invalid():
        return ValueError('Некорректный логотип команды.')
    if not isinstance(value, str) or not value.startswith(LOGO_PREFIX) or len(value) > len(LOGO_PREFIX) + 4 * ((MAX_LOGO_BYTES + 2) // 3):
        raise invalid()
    try:
        raw = b64decode(value[len(LOGO_PREFIX):], validate=True)
    except (ValueError, Base64Error):
        raise invalid() from None
    if (len(raw) > MAX_LOGO_BYTES or not raw.startswith(b'\x89PNG\r\n\x1a\n') or
            value != LOGO_PREFIX + b64encode(raw).decode('ascii')):
        raise invalid()
    offset, size, compressed = 8, None, bytearray()
    end = False
    while offset + 12 <= len(raw):
        length = struct.unpack_from('!I', raw, offset)[0]
        tag = raw[offset + 4:offset + 8]
        stop = offset + 12 + length
        if stop > len(raw):
            raise invalid()
        chunk = raw[offset + 8:stop - 4]
        crc = struct.unpack_from('!I', raw, stop - 4)[0]
        if zlib.crc32(tag + chunk) != crc:
            raise invalid()
        if size is None:
            if tag != b'IHDR' or length != 13:
                raise invalid()
            width, height, depth, color, compression, filter_method, interlace = struct.unpack('!2I5B', chunk)
            if (not 1 <= width <= MAX_LOGO_DIMENSION or not 1 <= height <= MAX_LOGO_DIMENSION or
                    depth != 8 or color not in (2, 6) or compression or filter_method or interlace):
                raise invalid()
            size = (width, height, 3 if color == 2 else 4)
        elif tag == b'IDAT':
            compressed.extend(chunk)
        elif tag == b'IEND':
            end = length == 0 and stop == len(raw)
            break
        elif tag not in {b'pHYs', b'sRGB', b'gAMA', b'cHRM'} or length != {b'pHYs': 9, b'sRGB': 1, b'gAMA': 4, b'cHRM': 32}[tag]:
            raise invalid()
        offset = stop
    if not end or not size:
        raise invalid()
    width, height, channels = size
    stride = width * channels + 1
    try:
        decoder = zlib.decompressobj()
        pixels = decoder.decompress(compressed, stride * height + 1)
    except zlib.error:
        raise invalid() from None
    if (len(pixels) != stride * height or not decoder.eof or decoder.unused_data or
            decoder.unconsumed_tail or any(f > 4 for f in pixels[::stride])):
        raise invalid()
    return value


def broadcast_team_logo(logo):
    """Lift dark, nearly monochrome transparent artwork on broadcast backdrops."""
    if logo is None:
        return None
    import numpy as np
    from PIL import Image

    with Image.open(BytesIO(b64decode(logo[len(LOGO_PREFIX):]))) as source:
        if source.mode != 'RGBA':
            return logo
        rgba = np.asarray(source)
        alpha = rgba[..., 3]
        foreground = rgba[alpha >= 64, :3]
        if not len(foreground) or not np.any(alpha < 64):
            return logo
        chroma = np.ptp(foreground, axis=1)
        if np.any(chroma > 22) or np.quantile(np.max(foreground, axis=1), .95) >= 122:
            return logo
        white = Image.new('RGBA', source.size, (255, 255, 255, 255))
        white.putalpha(source.getchannel('A'))
        with BytesIO() as output:
            white.save(output, format='PNG')
            return validate_team_logo(LOGO_PREFIX + b64encode(output.getvalue()).decode('ascii'))


def _name(value):
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > 120:
        raise ValueError('Укажите название или ник (1–120 символов).')
    return value.strip()


def _account(value):
    if value is None or value == '':
        return None
    if isinstance(value, bool) or not re.fullmatch(r'[0-9]{1,20}', str(value)):
        raise ValueError('Steam Account ID должен быть числом.')
    number = int(value)
    if number >= 76561197960265728:
        number -= 76561197960265728  # also accept the standard SteamID64 form
    if not 0 < number < 2**32:
        raise ValueError('Некорректный Steam Account ID.')
    return number


def _seconds(clock):
    if not isinstance(clock, str) or not re.fullmatch(r'\d{1,3}:\d{2}(?::\d{2})?', clock):
        return None
    parts = list(map(int, clock.split(':')))
    if any(p >= 60 for p in parts[1:]):
        return None
    result = 0
    for p in parts:
        result = result * 60 + p
    return result if 0 < result <= 24 * 3600 else None


def _metric(value):
    if type(value) in (int, float) and 0 <= value <= 1_000_000_000 and isfinite(value):
        return value
    if isinstance(value, str):
        value = value.strip().lower().replace(',', '.').replace(' ', '')
        match = re.fullmatch(r'(\d+(?:\.\d+)?)(k)?', value)
        if match:
            try:
                return _metric(float(match[1]) * (1000 if match[2] else 1))
            except ValueError:
                pass
    return None


def observed_build(player, duration):
    """Choose a full inventory for reports, never a camera subset or purchase log."""
    items = player.get('ownedItemIds', player.get('ownedItems'))
    prior = player.get('lastSeenInventory')
    if not isinstance(prior, dict) or prior.get('partial'):
        return items
    stamp, ids = prior.get('gameSeconds'), prior.get('ids')
    if (type(duration) not in (int,float) or type(stamp) not in (int,float)
            or not 0 <= stamp <= duration or duration - stamp > 60
            or not isinstance(ids, list) or not 0 < len(ids) <= 128
            or not all(type(i) is int and 0 < i < 2**32 for i in ids)):
        return items
    # Older databases retained the opening [] without its observation time.
    # A newer explicit empty inventory, including a sale, still wins.
    at = player.get('inventoryGameSeconds')
    if (type(at) in (int,float) and at >= stamp) or (at is None and items):
        return items
    return list(dict.fromkeys(ids))


def confirmed_player_extras(player):
    """Keep only actually observed measurements and ordered purchase events."""
    result = {}
    for key in ('heroHealing', 'selfHealing', 'healing', 'objectiveDamage', 'netWorth', 'killParticipation'):
        value = exact_souls({'netWorth': player.get(key)}) if key == 'netWorth' else _metric(player.get(key))
        if value is not None:
            result[key] = value
    streak = player.get('bestKillStreakObserved')
    if type(streak) is int and 0 <= streak <= 1000:
        result['bestKillStreakObserved'] = streak
    name = player.get('heroName') or player.get('hero')
    if isinstance(name, str) and 0 < len(name.strip()) <= 120:
        result['heroName'] = name.strip()
    def item_id(value):
        return value if type(value) is int and 0 < value < 2**32 else None
    items = player.get('ownedItems', player.get('ownedItemIds'))
    if isinstance(items, list):
        result['ownedItems'] = list(dict.fromkeys(i for x in items[:64] if (i := item_id(x)) is not None))
        at = player.get('inventoryGameSeconds')
        if type(at) in (int,float) and 0 <= at <= 86400:
            result['inventoryGameSeconds'] = at
    for field in ('nativeInvestment', 'estimatedInvestment', 'estimatedInvestmentLowerBound'):
        values = player.get(field)
        if isinstance(values, dict):
            limit = 10000 if field == 'nativeInvestment' else 1_000_000_000
            metrics = {k: v for k, v in values.items() if k in ('weapon', 'vitality', 'spirit')
                       and type(v) is int and 0 <= v <= limit}
            if metrics:
                result[field] = metrics
    slots = player.get('abilitySlots')
    if isinstance(slots, list):
        ranks = []
        for pos, slot in enumerate(slots[:4]):
            if not isinstance(slot, dict):
                continue
            index = slot.get('index', pos)
            if str(slot.get('key')) in ('1','2','3','4'):
                index = int(slot['key']) - 1
            if type(index) is int and 0 <= index < 4 and type(slot.get('level')) is int and 0 <= slot['level'] <= 3:
                ranks.append({'index': index, 'level': slot['level']})
        if ranks:
            result['abilitySlots'] = ranks
    prior = player.get('lastSeenInventory')
    if isinstance(prior, dict):
        ids = prior.get('ids')
        at = _metric(prior.get('gameSeconds'))
        if (at is not None and 0 <= at <= 86400 and isinstance(ids, list)
                and 0 < len(ids) <= 128 and all(item_id(i) for i in ids)):
            result['lastSeenInventory'] = dict(gameSeconds=at, ids=list(dict.fromkeys(ids)))
            if prior.get('partial'):
                result['lastSeenInventory']['partial'] = True
    visible = player.get('visibleItemIds')
    if isinstance(visible, list) and 0 < len(visible) <= 12 and all(item_id(v) for v in visible):
        result['visibleItemIds'] = visible
    purchases = player.get('purchaseHistory')
    if isinstance(purchases, list):
        rows = []
        for event in purchases[:100]:
            if not isinstance(event, dict):
                continue
            row = {}
            if (i := item_id(event.get('itemId'))) is not None:
                row['itemId'] = i
            if isinstance(event.get('name'), str) and 0 < len(event['name']) <= 120:
                row['name'] = event['name']
            if not row:
                continue
            if (t := _metric(event.get('gameSeconds'))) is not None and t <= 86400:
                row['gameSeconds'] = t
            if type(event.get('tier')) is int and 1 <= event['tier'] <= 4:
                row['tier'] = event['tier']
            if event.get('source') == 'inventory':
                row['source'] = 'inventory'
            rows.append(row)
        result['purchaseHistory'] = rows
    loadout = player.get('loadout')
    if isinstance(loadout, list):
        rows = []
        for item in loadout[:64]:
            if not isinstance(item, dict) or not (i := item_id(item.get('id'))):
                continue
            row = {'id': i}
            for key in ('slot', 'level'):
                if type(item.get(key)) is int and 0 <= item[key] <= 255:
                    row[key] = item[key]
            rows.append(row)
        result['loadout'] = rows
    return result


def confirmed_team_extras(team):
    result = {key: value for key in ('kills', 'netWorth') if (value := _metric(team.get(key))) is not None}
    structures = team.get('structures')
    if isinstance(structures, dict):
        observed = {}
        for key, value in structures.items():
            if key not in STRUCTURE_METRIC_FIELDS:
                continue
            if isinstance(value, list) and len(value) <= 12 and all(v is None or type(v) is bool for v in value):
                observed[key] = value
            elif type(value) is bool:
                observed[key] = value
        if observed:
            result['structures'] = observed
    return result


def _json_snapshot(value):
    # Preserve the actual snapshot, but represent unavailable nonfinite values
    # as JSON null rather than emitting unparsable recovery files.
    if isinstance(value, dict):
        return {k: _json_snapshot(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_snapshot(v) for v in value]
    if isinstance(value, float) and not isfinite(value):
        return None
    return value


def _match_identifier(value):
    if isinstance(value, bool) or not re.fullmatch(r'[0-9]{1,20}', str(value)) or not int(value):
        raise ValueError('Нет подтверждённого ID текущего матча.')
    return str(int(value))


def _hero(player):
    hero = player.get('heroId')
    if type(hero) is int and hero > 0:
        return hero
    name = player.get('hero')
    return name.strip().casefold() if isinstance(name, str) and name.strip() else None


def history_key(player):
    return (player.get('_accountId') or player.get('name'), _hero(player))


def _observed_account(observed, *, strict=False):
    try:
        raw_value, public_value = observed.get('_accountId'), observed.get('accountId')
        raw = _account(None if raw_value in (0, '0') and type(raw_value) is not bool else raw_value)
        public = _account(None if public_value in (0, '0') and type(public_value) is not bool else public_value)
        if raw and public and raw != public:
            raise ValueError('Противоречивые Steam ID игрока.')
        return raw or public
    except ValueError:
        if strict:
            raise
        return None


def _names(player):
    return {n.casefold() for n in (player['name'], *player.get('gameNames', ()))}


def _matches(players, observed, *, include_archived=False):
    # Resolve identity before excluding archived entries; otherwise the exact
    # archived account could fall through to another name-only registration.
    def visible(matches):
        return matches if include_archived else [p for p in matches if not p.get('archived')]
    account = _observed_account(observed)
    if account:
        exact = [p for p in players if p['accountId'] == account]
        if exact:
            return visible(exact)
    name = observed.get('name')
    if not isinstance(name, str):
        return []
    if not account and any(p.get('accountOnly') and name.strip().casefold() in _names(p) for p in players):
        return []
    return visible([p for p in players if not p.get('accountOnly') and name.strip().casefold() in _names(p)
                    and (not account or not p['accountId'] or p['accountId'] == account)])


def _remember_account_name(player, observed):
    """Update the label, never the identity, from an exact Steam ID match."""
    if not player.get('accountOnly') or _observed_account(observed) != player['accountId']:
        return
    try:
        player['name'] = _name(observed.get('name'))
    except ValueError:
        pass


def _resolve(players, observed):
    matches = _matches(players, observed)
    return matches[0] if len(matches) == 1 else None


def _live_rosters(snapshot):
    """Use confirmed live match IDs and both actual side rosters."""
    if not isinstance(snapshot, dict):
        raise ValueError('Нет данных текущего матча.')
    match_id = snapshot.get('matchId')
    if isinstance(match_id, bool) or not re.fullmatch(r'[0-9]{1,20}', str(match_id)) or int(match_id) == 0:
        raise ValueError('Нет подтверждённого ID текущего матча.')
    if not isinstance(snapshot.get('teams'), list):
        raise ValueError('Нет полного состава двух сторон текущего матча.')
    sides = {}
    accounts = set()
    for side in (2, 3):
        matches = [team for team in snapshot['teams'] if isinstance(team, dict) and team.get('side') == side]
        if len(matches) != 1:
            raise ValueError('Нет полного состава двух сторон текущего матча.')
        team = matches[0]
        players = team.get('players')
        if not isinstance(players, list) or not 1 <= len(players) <= 6:
            raise ValueError('Нет полного состава двух сторон текущего матча.')
        roster = []
        for p in players:
            if not isinstance(p, dict):
                raise ValueError('Нет полного состава двух сторон текущего матча.')
            name, account = _name(p.get('name')), _observed_account(p, strict=True)
            if account and account in accounts:
                raise ValueError('Один игрок присутствует в матче дважды.')
            if account:
                accounts.add(account)
            roster.append({'name': name, '_accountId': account})
        # A name alone cannot distinguish two people with the same nickname.
        by_name = {}
        for p in roster:
            by_name.setdefault(p['name'].casefold(), []).append(p)
        if any(len(group) > 1 and any(not p['_accountId'] for p in group) for group in by_name.values()):
            raise ValueError('Неоднозначный ник игрока. Укажите Steam ID.')
        sides[side] = (team.get('name'), roster)
    return sides


def import_match_issue(snapshot):
    try:
        _live_rosters(snapshot)
        return None
    except (TypeError, ValueError) as error:
        return str(error)


def can_import_match(snapshot):
    return import_match_issue(snapshot) is None


class ArchivedRosterError(ValueError):
    """The operator must explicitly approve restoring registrations from the archive."""

    def __init__(self):
        super().__init__('Игрок или команда находится в архиве. Добавьте вручную для восстановления.')


class RosterTransferError(ValueError):
    """Existing registrations cross side/team assignments; no changes were applied."""

    def __init__(self):
        super().__init__('Игроки текущей стороны зарегистрированы в разных командах.')


class UnregisteredMatchPlayer(ValueError):
    """Team outcome is known but a player has no unique registration."""


class RosterIdentityError(ValueError):
    """Missing source Steam identity requires an explicit match-local choice."""
    def __init__(self, missing):
        super().__init__('Не получены Steam ID игроков. Сопоставьте игроков только для этого матча.')
        self.missing = tuple(missing)


def player_team_chain(player, current_team):
    """Ordered membership history; match sides remain immutable."""
    return [*player.get('teamHistory', []), current_team]


def _team(data, team_id, *, include_archived=False):
    found = next((team for team in data['teams'] if team['id'] == team_id and
                  (include_archived or not team.get('archived'))), None)
    if found is None:
        raise ValueError('Выберите команду турнира.')
    return found


class TournamentStore:
    def __init__(self, path):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = RLock()
        self.recovery_directory = path.with_suffix('.recovery')
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.execute('CREATE TABLE IF NOT EXISTS tournaments (id TEXT PRIMARY KEY, payload TEXT NOT NULL)')
        self._db.execute('CREATE TABLE IF NOT EXISTS result_receipts (id TEXT PRIMARY KEY, fingerprint TEXT NOT NULL, receipt TEXT NOT NULL)')
        self._db.execute('CREATE TABLE IF NOT EXISTS attempt_receipts (id TEXT PRIMARY KEY, tournamentId TEXT NOT NULL, matchId TEXT NOT NULL)')
        self._db.execute('CREATE TABLE IF NOT EXISTS deleted_matches (tournamentId TEXT NOT NULL, matchId TEXT NOT NULL, deletedAt INTEGER NOT NULL, PRIMARY KEY(tournamentId, matchId))')
        self._db.execute('''CREATE TABLE IF NOT EXISTS match_identity_bindings (
            id INTEGER PRIMARY KEY, tournamentId TEXT NOT NULL, matchId TEXT NOT NULL,
            side INTEGER NOT NULL, nameKey TEXT NOT NULL, observedName TEXT NOT NULL,
            teamId TEXT NOT NULL, playerId TEXT NOT NULL, accountId INTEGER,
            source TEXT NOT NULL, confirmedAt INTEGER NOT NULL)''')
        self._db.execute('''CREATE INDEX IF NOT EXISTS match_identity_lookup ON match_identity_bindings
            (tournamentId, matchId, side, nameKey, id)''')
        self._db.execute('''CREATE TABLE IF NOT EXISTS pending_result_members (
            attemptId TEXT NOT NULL, tournamentId TEXT NOT NULL, matchId TEXT NOT NULL,
            side INTEGER NOT NULL, slot INTEGER NOT NULL, observedName TEXT NOT NULL,
            observedAccount INTEGER, teamId TEXT NOT NULL, playerId TEXT NOT NULL,
            registrationAccount INTEGER, source TEXT NOT NULL, confirmedAt INTEGER NOT NULL,
            PRIMARY KEY(attemptId, side, slot))''')
        self._db.commit()

    def close(self):
        with self._lock:
            self._db.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def create(self, name):
        with self._lock:
            data = {'id': uuid4().hex, 'name': _name(name), 'teams': [], 'matches': [],
                    'seriesPoints': {'win': 3, 'loss': 0}}
            self._save(data)
            return data['id']

    def delete_tournament(self, tournament_id, *, confirmed=False):
        """Remove one tournament only after creating a recoverable DB backup."""
        if confirmed is not True:
            raise ValueError('Подтвердите изменение базы данных.')
        with self._lock:
            self._require(tournament_id)
            self.recovery_directory.mkdir(parents=True, exist_ok=True)
            backup = self.recovery_directory / f'tournament-delete-{uuid4().hex}.sqlite3'
            # A SQLite snapshot also retains the global catalog, registration
            # links and receipts; unlike result JSON it is not size-limited.
            temporary = None
            try:
                with tempfile.NamedTemporaryFile(dir=self.recovery_directory,
                                                 prefix='.tournament-delete-', delete=False) as fp:
                    temporary = Path(fp.name)
                target = sqlite3.connect(temporary)
                try:
                    self._db.backup(target)
                finally:
                    target.close()
                with temporary.open('rb+') as fp:
                    os.fsync(fp.fileno())
                os.replace(temporary, backup)
                temporary = None
                with self._db:
                    self._db.execute('DELETE FROM tournaments WHERE id=?', (tournament_id,))
            finally:
                if temporary is not None:
                    temporary.unlink(missing_ok=True)
            return backup

    def list(self):
        with self._lock:
            return [(data['id'], data['name']) for (payload,) in self._db.execute('SELECT payload FROM tournaments ORDER BY rowid')
                    for data in [json.loads(payload)]]

    def get(self, tournament_id):
        if not tournament_id:
            return None
        with self._lock:
            row = self._db.execute('SELECT payload FROM tournaments WHERE id=?', (tournament_id,)).fetchone()
            return json.loads(row[0]) if row else None

    def _require(self, tournament_id):
        result = self.get(tournament_id)
        if result is None:
            raise ValueError('Выберите турнир.')
        return result

    def _write(self, data):
        plan=data.get('competition')
        if plan is not None:
            prior=self.get(data['id'])
            old=(prior or {}).get('competition') or {}
            current={k:v for k,v in plan.items() if k!='revision'}
            previous={k:v for k,v in old.items() if k!='revision'}
            plan['revision']=old.get('revision',0)+(current!=previous)
        self._db.execute('INSERT INTO tournaments(id,payload) VALUES (?,?) ON CONFLICT(id) DO UPDATE SET payload=excluded.payload',
                         (data['id'], json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(',', ':'))))

    def _save(self, data):
        with self._db:
            self._write(data)

    def sheet_roster_entries(self,tournament_id):
        from .roster_sheet import RosterEntry
        data=self.get(tournament_id)
        return [RosterEntry(t['name'],p.get('displayName') or p['name'],p['accountId'])
                for t in (data or {}).get('teams',[]) if not t.get('archived')
                for p in t['players'] if p.get('rosterImported') and not p.get('archived')]

    def import_rosters(self, tournament_id, entries):
        """Merge a previewed sheet atomically without deleting teams or results."""
        from .roster_sheet import key
        with self._lock:
            data=self._require(tournament_id)
            added_teams=added_players=updated=0
            team_index={}
            account_index={}
            for t in data['teams']:
                team_index.setdefault(key(t['name']),t)
                for p in t['players']:
                    if p['accountId']:
                        account_index.setdefault(p['accountId'],[]).append((t,p))
            for entry in entries:
                team=team_index.get(key(entry.team))
                if team is None:
                    team={'id':uuid4().hex,'name':_name(entry.team),'players':[]}
                    data['teams'].append(team);added_teams+=1
                    team_index[key(entry.team)]=team
                if team.get('archived'):
                    raise ValueError(f"Команда {team['name']} в архиве. Восстановите её перед импортом.")
                account=_account(entry.account)
                known=account_index.get(account,[]) if account else []
                if known and (len(known)!=1 or known[0][0] is not team):
                    raise ValueError(f'Steam ID уже зарегистрирован в другой команде: {entry.name}.')
                same=[p for p in team['players'] if key(p.get('displayName') or p['name'])==key(entry.name)
                      or key(p['name'])==key(entry.name)]
                if len(same)>1 or known and same and same[0] is not known[0][1]:
                    raise ValueError(f'Неоднозначная регистрация: {entry.team} / {entry.name}.')
                player=known[0][1] if known else same[0] if same else None
                if player is None:
                    player={'id':uuid4().hex,'name':_name(entry.name),'accountId':account}
                    team['players'].append(player);added_players+=1
                else:
                    if player.get('archived'):
                        raise ValueError(f'Игрок {entry.name} в архиве. Восстановите его перед импортом.')
                    if account and player['accountId'] not in (None,account):
                        raise ValueError(f'Steam ID отличается у {entry.name}.')
                    player['accountId']=player['accountId'] or account
                    updated+=1
                if player['accountId'] and not account_index.get(player['accountId']):
                    account_index.setdefault(player['accountId'],[]).append((team,player))
                player['displayName']=entry.name
                player['rosterImported']=True
                if player['accountId']:
                    player['accountOnly']=True
            validate_tournament(data)
            self._save(data)
            return {'teams':added_teams,'players':added_players,'updated':updated}

    @staticmethod
    def _sheet_side_suggestion(teams, roster):
        from .roster_sheet import suggest_lineup
        if not any(p.get('rosterImported') for t in teams for p in t['players']):
            return None
        return suggest_lineup(teams,roster)

    def add_team(self, tournament_id, name):
        with self._lock:
            data = self._require(tournament_id)
            name = _name(name)
            existing = next((t for t in data['teams'] if t['name'].casefold() == name.casefold()), None)
            if existing and existing.get('archived'):
                # Explicitly adding the archived name restores the stable ID.
                existing['archived'] = False
                self._save(data)
                return existing['id']
            if existing:
                raise ValueError('Команда с таким названием уже есть.')
            team = {'id': uuid4().hex, 'name': name, 'players': []}
            data['teams'].append(team)
            self._save(data)
            return team['id']

    def add_player(self, tournament_id, team_id, name, account_id=None):
        with self._lock:
            data = self._require(tournament_id)
            team = _team(data, team_id)
            name, account = _name(name), _account(account_id)
            archived = [p for p in team['players'] if p.get('archived')
                        and p['name'].casefold() == name.casefold()
                        and (not account or not p['accountId'] or p['accountId'] == account)]
            if account:
                archived = [p for p in archived if p['accountId'] == account] or archived
            if len(archived) > 1:
                raise ValueError('Неоднозначный ник игрока. Укажите Steam ID.')
            existing = archived[0] if archived else None
            if existing:
                if account and any(p is not existing and p['accountId'] == account
                                   for t in data['teams'] for p in t['players']):
                    raise ValueError('Такой Steam Account ID уже зарегистрирован в турнире.')
                if any(p is not existing and not p.get('archived') and p['name'].casefold() == name.casefold()
                       for p in team['players']):
                    raise ValueError('Игрок уже есть в команде.')
                existing['archived'] = False
                existing['accountId'] = existing['accountId'] or account
                self._save(data)
                return existing['id']
            if any(p['name'].casefold() == name.casefold() for p in team['players']):
                raise ValueError('Игрок уже есть в команде.')
            if account and any(p['accountId'] == account for t in data['teams'] for p in t['players']):
                raise ValueError('Такой Steam Account ID уже зарегистрирован в турнире.')
            player = {'id': uuid4().hex, 'name': name, 'accountId': account}
            team['players'].append(player)
            self._save(data)
            return player['id']

    def add_player_by_account(self, tournament_id, team_id, account_id, *, nickname=None):
        """Register an account without requiring the player's current nickname."""
        with self._lock:
            account = _account(account_id.strip() if isinstance(account_id, str) else account_id)
            if account is None:
                raise ValueError('Укажите Steam Account ID или SteamID64.')
            nickname = _name(nickname) if nickname is not None else None
            data = self._require(tournament_id)
            team = _team(data, team_id)
            for registered in data['teams']:
                for player in registered['players']:
                    if player['accountId'] != account:
                        continue
                    if registered is team and player.get('archived'):
                        player['archived'] = False
                        player['accountOnly'] = True
                        if nickname is not None:
                            player['name'] = nickname
                        self._save(data)
                        return player['id']
                    if registered is team and player.get('accountOnly') and player['name'] == f'Steam #{account}':
                        # Retry a previous unresolved registration in place.
                        if nickname is not None:
                            player['name'] = nickname
                            self._save(data)
                        return player['id']
                    raise ValueError('Такой Steam Account ID уже зарегистрирован в турнире.')
            player = {'id': uuid4().hex, 'name': nickname or f'Steam #{account}',
                      'accountId': account, 'accountOnly': True}
            team['players'].append(player)
            self._save(data)
            return player['id']

    def resolve_account_nickname(self, tournament_id, team_id, player_id, account, nickname):
        """Fill a placeholder only; a delayed lookup must not overwrite newer game data."""
        with self._lock:
            data = self._require(tournament_id)
            team = next((t for t in data['teams'] if t['id'] == team_id and not t.get('archived')), None)
            player = next((p for p in team['players'] if p['id'] == player_id), None) if team else None
            if (not player or player.get('archived') or not player.get('accountOnly') or
                    player['accountId'] != account or player['name'] != f'Steam #{account}'):
                return False
            name = _name(nickname)
            if name == player['name']:
                return False
            player['name'] = name
            self._save(data)
            return True

    def remove_team(self, tournament_id, team_id):
        """Retire the team from future selections without changing history."""
        with self._lock:
            data = self._require(tournament_id)
            _team(data, team_id)['archived'] = True
            self._save(data)

    def remove_player(self, tournament_id, team_id, player_id):
        """Retire the registration; its confirmed results retain the same ID."""
        with self._lock:
            data = self._require(tournament_id)
            player = next((p for p in _team(data, team_id)['players']
                           if p['id'] == player_id and not p.get('archived')), None)
            if player is None:
                raise ValueError('Выберите игрока команды.')
            player['archived'] = True
            self._save(data)

    def rename_team(self, tournament_id, team_id, name):
        with self._lock:
            data = self._require(tournament_id)
            team = _team(data, team_id)
            name = _name(name)
            if any(t['id'] != team_id and t['name'].casefold() == name.casefold() for t in data['teams']):
                raise ValueError('Команда с таким названием уже есть.')
            team['name'] = name
            self._save(data)

    def set_player_nickname(self, tournament_id, team_id, player_id, nickname):
        """Edit only the public broadcast label; game IDs and receipts stay intact."""
        with self._lock:
            data = self._require(tournament_id)
            player = next((p for p in _team(data, team_id)['players'] if p['id'] == player_id and not p.get('archived')), None)
            if player is None:
                raise ValueError('Выберите игрока команды.')
            nickname = _name(nickname) if isinstance(nickname, str) and nickname.strip() else None
            if nickname is not None and len(nickname) > 80:
                raise ValueError('Эфирный ник не должен быть длиннее 80 символов.')
            if nickname is None or nickname == player['name'] and not player.get('accountOnly'):
                player.pop('displayName', None)
            else:
                player['displayName'] = nickname
            self._save(data)

    def set_player_nickname_scale(self, tournament_id, team_id, player_id, percent):
        """Store the presentation-only adjustment on the stable registered player."""
        percent = validate_nickname_scale(percent)
        with self._lock:
            data = self._require(tournament_id)
            player = next((p for p in _team(data, team_id)['players'] if p['id'] == player_id and not p.get('archived')), None)
            if player is None:
                raise ValueError('Выберите игрока команды.')
            if percent == DEFAULT_NICKNAME_SCALE:
                player.pop('nicknameScale', None)
            else:
                player['nicknameScale'] = percent
            self._save(data)

    def set_series_points(self, tournament_id, win, loss):
        points = validate_series_points({'win': win, 'loss': loss})
        with self._lock:
            data = self._require(tournament_id)
            data['seriesPoints'] = points
            self._save(data)

    def set_team_logo(self, tournament_id, team_id, value):
        with self._lock:
            data = self._require(tournament_id)
            team = _team(data, team_id)
            logo = validate_team_logo(value)
            if logo is None:
                team.pop('logo', None)
            else:
                team['logo'] = logo
            if sum(len(t.get('logo') or '') for t in data['teams']) > MAX_LOGOS_ENCODED_BYTES:
                raise ValueError('Достигнут общий лимит логотипов турнира.')
            self._save(data)

    def known_sheet_match_teams(self,tournament_id,snapshot):
        with self._lock:
            data=self._require(tournament_id)
            sides=_live_rosters(snapshot)
            sheet={s:self._sheet_side_suggestion(data['teams'],roster) for s,(_,roster) in sides.items()}
            if all(sheet.values()) and sheet[2][0]!=sheet[3][0]:
                return sheet[2][0],sheet[3][0]
            return None

    def known_match_teams(self, tournament_id, snapshot, *, include_archived=False):
        """Identify both sides from existing unambiguous roster identities.

        This is only a suggestion for a new match. Never move a registration
        or override a conflicting assignment made for the current match.
        """
        sides = _live_rosters(snapshot)
        with self._lock:
            data = self._require(tournament_id)
            teams = [team for team in data['teams'] if include_archived or not team.get('archived')]
            sheet={side:self._sheet_side_suggestion(teams,roster) for side,(_,roster) in sides.items()}
            if all(sheet.values()) and sheet[2][0]!=sheet[3][0]:
                return sheet[2][0],sheet[3][0]
            detected = {}
            for side, (_, roster) in sides.items():
                ids = set()
                for observed in roster:
                    account = observed['_accountId']
                    candidates = [(team, player) for team in teams for player in team['players']
                                  if account and player['accountId'] == account and
                                  (include_archived or not player.get('archived'))]
                    if not candidates:
                        candidates = [(team, player) for team in teams
                                      for player in _matches(team['players'], observed, include_archived=include_archived)]
                    if len(candidates) > 1:
                        return None
                    if candidates:
                        ids.add(candidates[0][0]['id'])
                if len(ids) != 1:
                    return None
                detected[side] = ids.pop()
            return (detected[2], detected[3]) if detected[2] != detected[3] else None

    @staticmethod
    def _roster_transfer_plan(data, sides, chosen):
        if any(t is None for t in chosen.values()) or chosen[2] is chosen[3] or any(t.get('archived') for t in chosen.values()):
            raise ValueError('Выберите две действующие команды для текущих сторон.')
        by_account = {}
        for team in data['teams']:
            for player in team['players']:
                account = _account(player.get('accountId'))
                if account:
                    if account in by_account:
                        raise ValueError('Такой Steam Account ID уже зарегистрирован в турнире.')
                    by_account[account] = (team, player)
        moves = []
        for side, (_, roster) in sides.items():
            target = chosen[side]
            for observed in roster:
                account = observed['_accountId']
                if account is None:
                    raise ValueError('Для перехода игроков дождитесь подтверждённых Steam ID обеих сторон.')
                registered = by_account.get(account)
                if registered and registered[0] is not target:
                    origin, player = registered
                    moves.append({'side': side, 'accountId': account, 'playerId': player['id'],
                                  'name': observed['name'], 'fromTeamId': origin['id'],
                                  'fromTeamName': origin['name'], 'toTeamId': target['id'],
                                  'toTeamName': target['name']})
        return sorted(moves, key=lambda move: (move['side'], move['accountId']))

    def plan_roster_transfers(self, tournament_id, snapshot, *, left, right):
        """Preview exact-account changes without touching the database."""
        sides = _live_rosters(snapshot)
        with self._lock:
            data = self._require(tournament_id)
            chosen = {2: _team(data, left) if left else None, 3: _team(data, right) if right else None}
            return self._roster_transfer_plan(data, sides, chosen)

    def _preserve_pending_members(self, tournament_id, data, departing, current_match):
        """Capture verified historical membership before an active roster transfer.

        Pending journals remain immutable. A missing or ambiguous older player
        must not block a new match; an operator can resolve that old attempt
        independently. Only exact observed accounts or earlier explicit match
        bindings establish historical identity here.
        """
        captures = []
        for attempt in self.pending_results(tournament_id):
            if attempt['matchId'] == current_match:
                continue  # this is a correction of the active match, not an older lineup
            raw_teams = attempt['snapshot'].get('teams')
            if not isinstance(raw_teams,list):
                continue
            for raw_team in raw_teams:
                if (not isinstance(raw_team,dict) or type(raw_team.get('side')) is not int or
                        raw_team['side'] not in (2,3) or not isinstance(raw_team.get('players'),list)):
                    continue
                side = raw_team['side']
                origin = attempt['left' if side==2 else 'right']
                team = next((t for t in data['teams'] if t['id']==origin),None)
                if team is None:
                    continue
                for slot,observed in enumerate(raw_team['players'][:6]):
                    if not isinstance(observed,dict):
                        continue
                    try:
                        account = _observed_account(observed,strict=True)
                        name = _name(observed.get('name'))
                    except ValueError:
                        continue
                    player = next((p for p in team['players'] if account and p['accountId']==account),None)
                    source = 'steam'
                    if player is None and account is None:
                        player = self._bound_player(tournament_id,attempt['matchId'],side,observed,team,
                                                    include_archived=True)
                        source = 'operator'
                    if player is None:
                        # An unverified nickname is not historical identity.
                        # Preserve a review marker so a new active player
                        # with the same name cannot silently replace it.
                        ordinary = _matches(team['players'],observed,include_archived=True)
                        if (not account and len(ordinary)==1 and ordinary[0]['id'] not in departing):
                            continue
                        captures.append((attempt['attemptId'],tournament_id,attempt['matchId'],side,slot,
                                         name,account,origin,'',None,'review',time.time_ns()))
                        continue
                    if player['id'] in departing:
                        captures.append((attempt['attemptId'],tournament_id,attempt['matchId'],side,slot,
                                         name,account,origin,player['id'],player.get('accountId'),source,time.time_ns()))
        return captures

    def _apply_roster_transfers(self, tournament_id, data, moves, match_id):
        departing = {move['playerId'] for move in moves}
        historical = self._preserve_pending_members(tournament_id,data,departing,match_id)
        changes = []
        for move in moves:
            origin = _team(data, move['fromTeamId'], include_archived=True)
            target = _team(data, move['toTeamId'])
            player = next(p for p in origin['players'] if p['id'] == move['playerId'])
            history = player.setdefault('teamHistory', [])
            if len(history) >= MAX_TEAM_HISTORY:
                raise ValueError('Достигнут лимит истории переходов игрока.')
            history.append(origin['id'])
            player['archived'] = False
            origin['players'].remove(player)
            changes.append((target, player))
        for target, player in changes:
            target['players'].append(player)
        return historical

    def _binding_row(self, tournament_id, match_id, side, name):
        return self._db.execute("""SELECT teamId, playerId, accountId FROM match_identity_bindings
            WHERE tournamentId=? AND matchId=? AND side=? AND nameKey=? ORDER BY id DESC LIMIT 1""",
            (tournament_id, match_id, side, name.casefold())).fetchone()

    def _bound_player(self, tournament_id, match_id, side, observed, team, *, include_archived=False):
        if _observed_account(observed) is not None or not isinstance(observed.get('name'), str):
            return None
        row = self._binding_row(tournament_id, match_id, side, observed['name'].strip())
        if row is None or row[0] != team['id']:
            return None
        return next((p for p in team['players'] if p['id'] == row[1] and
                     (include_archived or not p.get('archived'))), None)

    def _append_binding(self, tournament_id, match_id, side, name, team, player, source='operator'):
        self._db.execute("""INSERT INTO match_identity_bindings
            (tournamentId,matchId,side,nameKey,observedName,teamId,playerId,accountId,source,confirmedAt)
            VALUES (?,?,?,?,?,?,?,?,?,?)""",
            (tournament_id,match_id,side,name.casefold(),name,team['id'],player['id'],
             player.get('accountId'),source,time.time_ns()))

    def _pending_member_row(self, data, attempt_id, match_id, side, slot):
        if attempt_id is None:
            return None
        return self._db.execute("""SELECT observedName,observedAccount,teamId,playerId,registrationAccount,source
            FROM pending_result_members WHERE attemptId=? AND tournamentId=? AND matchId=? AND side=? AND slot=?""",
            (attempt_id,data['id'],match_id,side,slot)).fetchone()

    def _pending_member(self, data, attempt_id, match_id, side, slot, observed, team):
        """Resolve a previous attempt using its frozen historic affiliation."""
        row = self._pending_member_row(data,attempt_id,match_id,side,slot)
        if not row:
            return None
        name,account,team_id,player_id,registered_account,source = row
        if source=='review':
            raise ValueError('Сопоставьте игроков сохранённого матча. Активный состав изменён.')
        if (team_id!=team['id'] or _name(observed.get('name'))!=name or
                _observed_account(observed,strict=True)!=account or source not in ('steam','operator')):
            raise ValueError('Сохранённое сопоставление игрока не совпадает с данными матча.')
        for current in data['teams']:
            player = next((p for p in current['players'] if p['id']==player_id),None)
            if player is None:
                continue
            if (team_id not in player_team_chain(player,current['id']) or
                    registered_account is not None and player.get('accountId')!=registered_account or
                    account is not None and player.get('accountId')!=account):
                raise ValueError('Сохранённое сопоставление игрока не совпадает с данными матча.')
            return player
        raise ValueError('Сохранённое сопоставление игрока не совпадает с данными матча.')

    def _write_pending_members(self, rows):
        self._db.executemany("""INSERT OR IGNORE INTO pending_result_members
            (attemptId,tournamentId,matchId,side,slot,observedName,observedAccount,teamId,
             playerId,registrationAccount,source,confirmedAt)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""", rows)

    def pending_identity_requirements(self, attempt_id):
        """Describe unresolved historical rows; never move an active player."""
        with self._lock:
            attempt = self._attempt(attempt_id)
            data = self._require(attempt['tournamentId'])
            if (self._deleted_after(attempt) or self._db.execute(
                'SELECT 1 FROM attempt_receipts WHERE id=?',(attempt_id,)).fetchone() or
                    any(m['id']==attempt['matchId'] for m in data['matches'])):
                raise ValueError('Этот матч уже записан в турнире.')
            roster = attempt['snapshot'].get('teams')
            if not isinstance(roster,list) or len(roster)!=2:
                raise ValueError('Нет полного состава двух сторон текущего матча.')
            unresolved, used = [],set()
            known_accounts = {p['accountId'] for t in data['teams'] for p in t['players'] if p.get('accountId')}
            seen_sides = set()
            for raw_team in roster:
                if (not isinstance(raw_team,dict) or type(raw_team.get('side')) is not int or
                    raw_team['side'] not in (2,3) or raw_team['side'] in seen_sides or
                    not isinstance(raw_team.get('players'),list) or not 1<=len(raw_team['players'])<=6):
                    raise ValueError('Нет полного состава двух сторон текущего матча.')
                side=raw_team['side']; seen_sides.add(side)
                team=_team(data,attempt['left' if side==2 else 'right'],include_archived=True)
                for slot,observed in enumerate(raw_team['players']):
                    if observed is None:
                        continue
                    if not isinstance(observed,dict):
                        raise ValueError('Некорректный игрок матча.')
                    name,account=_name(observed.get('name')),_observed_account(observed,strict=True)
                    row=self._pending_member_row(data,attempt_id,attempt['matchId'],side,slot)
                    player=None
                    if not row or row[-1]!='review':
                        player=self._pending_member(data,attempt_id,attempt['matchId'],side,slot,observed,team)
                        if player is None and account is not None:
                            player=next((p for p in team['players'] if p['accountId']==account),None)
                        player=player or self._bound_player(data['id'],attempt['matchId'],side,observed,team)
                        player=player or _resolve(team['players'],observed)
                    if player is not None:
                        if player['id'] in used:
                            raise ValueError('Один игрок присутствует в матче дважды.')
                        used.add(player['id'])
                        continue
                    candidates=[{'id':p['id'],'name':p['name'],'accountId':p.get('accountId')}
                                for current in data['teams'] for p in current['players']
                                if team['id'] in player_team_chain(p,current['id']) and
                                (account is None or p.get('accountId')==account)]
                    unresolved.append({'side':side,'slot':slot,'name':name,'accountId':account,
                                       'teamId':team['id'],'teamName':team['name'],'players':candidates,
                                       'allowNew':account is None or account not in known_accounts})
            for item in unresolved:
                item['players']=[p for p in item['players'] if p['id'] not in used]
            return unresolved

    def confirm_pending_identities(self, attempt_id, bindings):
        """Explicitly map old slots; retain original journal and current lineups."""
        with self._lock:
            attempt=self._attempt(attempt_id)
            data=self._require(attempt['tournamentId'])
            missing=self.pending_identity_requirements(attempt_id)
            if not isinstance(bindings,dict) or set(bindings)!={(r['side'],r['slot']) for r in missing}:
                raise ValueError('Состав изменился. Подтвердите сопоставление игроков заново.')
            used=set(); rows=[]; changed=False
            for item in missing:
                side,slot=item['side'],item['slot']
                chosen=bindings[(side,slot)]
                team=_team(data,item['teamId'],include_archived=True)
                account=item['accountId']
                if chosen is None:
                    if not item['allowNew']:
                        raise ValueError('Некорректное сопоставление состава.')
                    if account and any(p['accountId']==account for t in data['teams'] for p in t['players']):
                        raise ValueError('Такой Steam Account ID уже зарегистрирован в турнире.')
                    player={'id':uuid4().hex,'name':item['name'],'accountId':account,'archived':True}
                    team['players'].append(player)  # historical registration only, not active lineup
                    changed=True
                else:
                    if chosen in used or chosen not in {p['id'] for p in item['players']}:
                        raise ValueError('Некорректное сопоставление состава.')
                    player=next(p for t in data['teams'] for p in t['players'] if p['id']==chosen)
                if player['id'] in used:
                    raise ValueError('Один игрок присутствует в матче дважды.')
                used.add(player['id'])
                rows.append((attempt_id,data['id'],attempt['matchId'],side,slot,item['name'],account,
                             team['id'],player['id'],player.get('accountId'),'operator',time.time_ns()))
            if changed:
                validate_tournament(data)
            with self._db:
                if changed:
                    self._write(data)
                self._db.executemany("""INSERT INTO pending_result_members
                    (attemptId,tournamentId,matchId,side,slot,observedName,observedAccount,teamId,
                     playerId,registrationAccount,source,confirmedAt) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
                    ON CONFLICT(attemptId,side,slot) DO UPDATE SET
                     playerId=excluded.playerId,registrationAccount=excluded.registrationAccount,
                     source=excluded.source,confirmedAt=excluded.confirmedAt""",rows)
            return len(rows)

    def import_match(self, tournament_id, snapshot, *, left=None, right=None, restore_archived=False,
                     confirmed_transfers=None, confirmed_bindings=None):
        """Import the actual two side lineups in one atomic change.

        Match known identities before inventing a label for a new team; an
        explicitly chosen team is respected. Cross-team registrations move
        only after an exact, operator-confirmed transfer plan; previous match
        sides and their stable player IDs never change.
        """
        sides = _live_rosters(snapshot)
        match_id = _match_identifier(snapshot['matchId'])
        if confirmed_bindings is not None and not isinstance(confirmed_bindings, dict):
            raise ValueError('Некорректное сопоставление состава.')
        with self._lock:
            data = self._require(tournament_id)
            teams = data['teams']
            chosen = {2: _team(data, left, include_archived=True) if left else None,
                      3: _team(data, right, include_archived=True) if right else None}
            if left and left == right:
                raise ValueError('Выберите две разные команды.')
            if not restore_archived and any(team and team.get('archived') for team in chosen.values()):
                raise ArchivedRosterError()
            # A whole-lineup match corroborates similar imported nicknames.
            # Add an actual observed alias only to this detached transaction;
            # existing Steam IDs and explicit side assignments remain authoritative.
            sheet={side:self._sheet_side_suggestion(teams,roster) for side,(_,roster) in sides.items()}
            if all(sheet.values()) and sheet[2][0]!=sheet[3][0]:
                for side,(_,roster) in sides.items():
                    team_id,mapping=sheet[side]
                    if chosen[side] is not None and chosen[side]['id']!=team_id:
                        continue
                    candidate=_team(data,team_id)
                    for i,player in mapping.items():
                        observed=roster[i]
                        if not player.get('rosterImported') or player['accountId'] is not None:
                            continue
                        name=observed['name']
                        if name.casefold() not in _names(player):
                            aliases=player.setdefault('gameNames',[])
                            if len(aliases)>=_MAX_GAME_NAMES:
                                raise ValueError('Достигнут лимит игровых ников игрока.')
                            aliases.append(name)
                    chosen[side]=candidate
            moved = 0
            historical = []
            if confirmed_transfers is not None:
                plan = self._roster_transfer_plan(data, sides, chosen)
                if not plan or plan != confirmed_transfers or not restore_archived:
                    raise ValueError('Состав изменился. Подтвердите переходы игроков заново.')
                historical = self._apply_roster_transfers(tournament_id, data, plan, match_id)
                moved = len(plan)
            # Check archived registrations even with manually selected teams.
            # An exact account outranks nickname matches across all teams.
            requires_archive = False
            for side, (_, roster) in sides.items():
                matches = set()
                for observed in roster:
                    account = observed['_accountId']
                    candidates = [(t, p) for t in teams for p in t['players'] if account and p['accountId'] == account]
                    exact = bool(candidates)
                    if not candidates:
                        candidates = [(t,p) for t in teams if (p := self._bound_player(
                            tournament_id,match_id,side,observed,t,include_archived=True))]
                    if not candidates:
                        candidates = [(t, p) for t in teams for p in _matches(t['players'], observed, include_archived=True)]
                    if exact and chosen[side] is not None and any(t is not chosen[side] for t, _ in candidates):
                        raise RosterTransferError()
                    # An explicit side assignment disambiguates nickname-only
                    # matches within that team, not an account in another team.
                    if restore_archived and chosen[side] is not None and not exact:
                        local = [(t, p) for t, p in candidates if t is chosen[side]]
                        if not account and not local and any(t.get('archived') or p.get('archived') for t, p in candidates):
                            raise ValueError('Неоднозначный ник игрока. Укажите команды и Steam ID.')
                        candidates = local
                    if any(t.get('archived') or p.get('archived') for t, p in candidates):
                        if not restore_archived:
                            requires_archive = True
                        elif len(candidates) != 1:
                            raise ValueError('Неоднозначный ник игрока. Укажите команды и Steam ID.')
                    if chosen[side] is not None:
                        continue
                    if len(candidates) > 1:
                        raise ValueError('Неоднозначный ник игрока. Укажите команды и Steam ID.')
                    if candidates:
                        matches.add(candidates[0][0]['id'])
                if len(matches) > 1:
                    raise RosterTransferError()
                if matches:
                    chosen[side] = _team(data, next(iter(matches)), include_archived=True)
            if chosen[2] is not None and chosen[2] is chosen[3]:
                raise RosterTransferError()
            if requires_archive and not restore_archived:
                raise ArchivedRosterError()
            for side, (given_name, _) in sides.items():
                if chosen[side] is not None:
                    continue
                default = 'Янтарные' if side == 2 else 'Сапфировые'
                name = _name(given_name) if isinstance(given_name, str) and given_name.strip() else default
                other = chosen[3 if side == 2 else 2]
                # A real team name from telemetry may identify an empty team.
                same = next((t for t in teams if t['name'].casefold() == name.casefold() and t is not other), None)
                if same is not None and same.get('archived') and given_name:
                    if not restore_archived:
                        raise ArchivedRosterError()
                    chosen[side] = same
                    continue
                if same is not None and not same.get('archived') and (not same['players'] or given_name):
                    chosen[side] = same
                    continue
                original = name
                suffix = 2
                while any(t['name'].casefold() == name.casefold() for t in teams):
                    tail = f' {suffix}'
                    name = original[:120 - len(tail)] + tail
                    suffix += 1
                chosen[side] = {'id': uuid4().hex, 'name': name, 'players': []}
                teams.append(chosen[side])
            if chosen[2] is chosen[3]:
                raise ValueError('Выберите две разные команды.')
            if restore_archived:
                for team in chosen.values():
                    if team.get('archived'):
                        team['archived'] = False
            total = moved
            seen = set()
            missing, journal, used_bindings = [], [], set()
            for side, (_, roster) in sides.items():
                team = chosen[side]
                # Do not arbitrarily bind an existing name-only registration
                # to one of two new accounts with the same game nickname.
                for player in team['players']:
                    if (restore_archived or not player.get('archived')) and player['accountId'] is None and sum(
                            p['name'].casefold() in _names(player) for p in roster) > 1:
                        raise ValueError('Неоднозначный ник игрока. Укажите Steam ID.')
                roster_accounts = {p['_accountId'] for p in roster if p['_accountId']}
                unresolved_accounts = any(p.get('accountOnly') and not p.get('archived') and
                                          p['accountId'] not in roster_accounts for p in team['players'])
                for observed in roster:
                    account, name = observed['_accountId'], observed['name']
                    if account and any(p['accountId'] == account for t in teams if t is not team for p in t['players']):
                        raise RosterTransferError()
                    bound = self._bound_player(tournament_id,match_id,side,observed,team,
                                               include_archived=restore_archived)
                    matches = [bound] if bound else _matches(team['players'], observed, include_archived=restore_archived)
                    ambiguous = not account and (len(matches)>1 or not matches and (
                        unresolved_accounts or any(p.get('accountOnly') and name.casefold() in _names(p)
                                                   for p in team['players'])))
                    operator_binding = False
                    if ambiguous:
                        key = (side,name)
                        if confirmed_bindings is None or key not in confirmed_bindings:
                            missing.append({'side':side,'name':name,'teamId':team['id'],
                                            'teamName':team['name'],'players':[
                                                {'id':p['id'],'name':p['name'],'accountId':p.get('accountId')}
                                                for p in team['players'] if restore_archived or not p.get('archived')]})
                            continue
                        selected = confirmed_bindings[key]
                        used_bindings.add(key)
                        operator_binding = True
                        if selected is None:
                            matches = []
                        else:
                            chosen_player = next((p for p in team['players'] if p['id']==selected and
                                                  (restore_archived or not p.get('archived'))), None)
                            if chosen_player is None:
                                raise ValueError('Состав изменился. Подтвердите сопоставление игроков заново.')
                            matches = [chosen_player]
                    if len(matches) > 1:
                        raise ValueError('Неоднозначный ник игрока. Укажите Steam ID.')
                    if matches:
                        player = matches[0]
                        if player.get('archived'):
                            player['archived'] = False
                            total += 1
                        if account and player['accountId'] is None:
                            player['accountId'] = account
                        _remember_account_name(player, observed)
                        if not operator_binding and not bound and not player.get('accountOnly') and name.casefold() not in _names(player):
                            known = player.setdefault('gameNames', [])
                            if len(known) >= _MAX_GAME_NAMES:
                                raise ValueError('Достигнут лимит игровых ников игрока.')
                            known.append(name)
                    else:
                        # A nickname with a different known account denotes a
                        # different person, not an implicit roster transfer.
                        player = {'id': uuid4().hex, 'name': name, 'accountId': account}
                        team['players'].append(player)
                        total += 1
                    if player['id'] in seen:
                        raise ValueError('Один игрок присутствует в матче дважды.')
                    seen.add(player['id'])
                    if operator_binding:
                        journal.append((side,name,team,player,'operator'))
                    elif account:
                        old_binding = self._binding_row(tournament_id,match_id,side,name)
                        if old_binding is not None and old_binding[:2] != (team['id'],player['id']):
                            # Actual Steam ID supersedes an unconfirmed manual binding.
                            # Keep the original audit row; confirmed past matches stay untouched.
                            journal.append((side,name,team,player,'steam'))
            if missing:
                raise RosterIdentityError(missing)
            if confirmed_bindings is not None and set(confirmed_bindings) != used_bindings:
                raise ValueError('Состав изменился. Подтвердите сопоставление игроков заново.')
            if moved:
                validate_tournament(data)
            with self._db:
                self._write(data)
                self._write_pending_members(historical)
                for side,name,team,player,source in journal:
                    self._append_binding(tournament_id,match_id,side,name,team,player,source)
            return chosen[2]['id'], chosen[3]['id'], total

    @staticmethod
    def _fingerprint(request):
        return hashlib.sha256(json.dumps(request, ensure_ascii=False, sort_keys=True,
                                         separators=(',', ':'), allow_nan=False).encode('utf-8')).hexdigest()

    def confirmed_receipt(self, request):
        """Return an earlier committed receipt, rejecting reuse with changed content."""
        with self._lock:
            row = self._db.execute('SELECT fingerprint, receipt FROM result_receipts WHERE id=?',
                                   (request['requestId'],)).fetchone()
            if row is None:
                return None
            if row[0] != self._fingerprint(request):
                raise ValueError('Этот код записи уже использован для другого результата.')
            return json.loads(row[1])

    def attempt_path(self, attempt_id):
        if not isinstance(attempt_id, str) or not re.fullmatch(r'[0-9a-f]{32}', attempt_id):
            raise ValueError('Некорректный ID резервной записи.')
        return self.recovery_directory / f'result-{attempt_id}.json'

    def _archive(self, path, payload):
        path.parent.mkdir(parents=True, exist_ok=True)
        raw = json.dumps(_json_snapshot(payload), ensure_ascii=False, allow_nan=False,
                         separators=(',', ':')).encode('utf-8')
        if len(raw) > 8 * 1024 * 1024:
            raise ValueError('Слишком большой снимок результата.')
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(dir=path.parent, prefix='.result-', delete=False) as fp:
                temporary = Path(fp.name)
                fp.write(raw)
                fp.flush()
                os.fsync(fp.fileno())
            os.replace(temporary, path)
            temporary = None
            if os.name != 'nt':
                directory = os.open(path.parent, os.O_RDONLY)
                try:
                    os.fsync(directory)
                finally:
                    os.close(directory)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)

    def _attempt(self, attempt_id):
        path = self.attempt_path(attempt_id)
        if path.stat().st_size > 8 * 1024 * 1024:
            raise ValueError('Слишком большой снимок результата.')
        value = json.loads(path.read_text(encoding='utf-8'))
        if (not isinstance(value,dict) or value.get('version')!=1 or value.get('attemptId')!=attempt_id or
                type(value.get('createdAt')) is not int or value['createdAt']<=0 or
                type(value.get('winner')) is not int or value['winner'] not in (2,3) or
                any(not isinstance(value.get(key),str) for key in ('tournamentId','left','right')) or
                value['left']==value['right'] or not isinstance(value.get('snapshot'),dict)):
            raise ValueError('Некорректный снимок результата.')
        if _match_identifier(value['snapshot'].get('matchId')) != value.get('matchId'):
            raise ValueError('ID матча или данные результата не совпадают.')
        return value

    def stage_result(self, tournament_id, left, right, winner, snapshot, *, request=None, _supersedes=None):
        """Durably journal exact confirmed input before applying roster/DB validation."""
        with self._lock:
            data = self._require(tournament_id)
            if left == right or type(winner) is not int or winner not in (2, 3):
                raise ValueError('Выберите две разные команды и победителя.')
            _team(data, left); _team(data, right)
            match_id = _match_identifier((snapshot or {}).get('matchId'))
            attempt_id = request['requestId'] if request is not None else uuid4().hex
            path = self.attempt_path(attempt_id)
            if path.exists():
                previous = self._attempt(attempt_id)
                if previous.get('request') != request:
                    raise ValueError('Этот код записи уже использован для другого результата.')
                return attempt_id
            # Some Windows clocks return the same nanosecond value for two
            # consecutive operations. Keep a correction strictly after the
            # receipt it supersedes even when the wall clock has not advanced.
            created_at = time.time_ns()
            if _supersedes is not None:
                created_at = max(created_at, self._attempt(_supersedes)['createdAt'] + 1)
            payload = {'version': 1, 'attemptId': attempt_id, 'tournamentId': tournament_id,
                       'left': left, 'right': right, 'winner': winner, 'matchId': match_id,
                       'createdAt': created_at, 'snapshot': snapshot}
            if request is not None:
                payload['request'] = request
            if _supersedes is not None:
                payload['supersedes'] = _supersedes
            self._archive(path, payload)
            return attempt_id

    def _superseded_attempts(self, attempt):
        """Validate the durable local correction chain before retiring receipts."""
        result = []
        original = attempt
        while attempt.get('supersedes') is not None:
            ident = attempt['supersedes']
            if len(result) >= 100 or ident in result or ident == original['attemptId']:
                raise ValueError('Некорректный снимок результата.')
            prior = self._attempt(ident)
            if (prior.get('request') is not None or original.get('request') is not None or
                    any(prior.get(key) != original.get(key) for key in ('matchId','tournamentId','winner')) or
                    prior.get('createdAt',0) >= attempt.get('createdAt',0)):
                raise ValueError('Некорректный снимок результата.')
            result.append(ident)
            attempt = prior
        return result

    def _deleted_after(self, attempt):
        row = self._db.execute('SELECT deletedAt FROM deleted_matches WHERE tournamentId=? AND matchId=?',
                               (attempt['tournamentId'], attempt['matchId'])).fetchone()
        return row is not None and row[0] >= attempt['createdAt']

    def pending_results(self, tournament_id):
        with self._lock:
            data = self.get(tournament_id)
            if not data:
                return []
            matches = {m['id'] for m in data['matches']}
            committed = {row[0] for row in self._db.execute('SELECT id FROM attempt_receipts')}
            pending = []
            for path in self.recovery_directory.glob('result-*.json'):
                ident = path.stem.removeprefix('result-')
                if ident in committed:
                    continue
                try:
                    attempt = self._attempt(ident)
                    if attempt['tournamentId'] == tournament_id and attempt['matchId'] not in matches and not self._deleted_after(attempt):
                        pending.append(attempt)
                except (OSError, ValueError, TypeError, KeyError, AttributeError):
                    # Corrupt files are never deleted; operator can inspect the archive.
                    continue
            superseded = set()
            for attempt in pending:
                try:
                    superseded.update(self._superseded_attempts(attempt))
                except (OSError,ValueError,TypeError,KeyError,AttributeError):
                    continue  # a damaged replacement must not hide its original recovery
            return sorted((row for row in pending if row['attemptId'] not in superseded),
                          key=lambda row: row['createdAt'], reverse=True)

    def has_pending_request(self, request):
        """Allow an exact, previously accepted DSM request to retry after live ends."""
        with self._lock:
            path = self.attempt_path(request['requestId'])
            if not path.exists():
                return False
            attempt = self._attempt(request['requestId'])
            if attempt.get('request') != request:
                raise ValueError('Этот код записи уже использован для другого результата.')
            if self._deleted_after(attempt):
                raise ValueError('Этот матч был удалён из турнира.')
            return True

    def commit_attempt(self, attempt_id):
        with self._lock:
            row = self._db.execute('SELECT matchId FROM attempt_receipts WHERE id=?', (attempt_id,)).fetchone()
            if row:
                return row[0]
            attempt = self._attempt(attempt_id)
            if self._deleted_after(attempt):
                raise ValueError('Этот матч был удалён из турнира.')
            request = attempt.get('request')
            receipt = None
            if request is not None:
                existing = self.confirmed_receipt(request)
                if existing is not None:
                    return existing['matchId']
                receipt = (request, {k: request[k] for k in ('requestId', 'tournamentId', 'left', 'right', 'matchId', 'winner')})
            superseded = self._superseded_attempts(attempt)
            return self.record(attempt['tournamentId'], attempt['left'], attempt['right'], attempt['winner'],
                               attempt['snapshot'], _receipt=receipt, _attempt=attempt_id, _superseded=superseded)

    def retry_local_attempt(self, attempt_id, snapshot, left, right):
        """Explicitly re-confirm one local pending match with corrected roster data."""
        with self._lock:
            attempt = self._attempt(attempt_id)
            if attempt.get('request') is not None or self._deleted_after(attempt):
                raise ValueError('Нельзя изменить подтверждённый сетевой результат.')
            if _match_identifier((snapshot or {}).get('matchId')) != attempt['matchId']:
                raise ValueError('ID матча или данные результата не совпадают.')
            existing = self._db.execute('SELECT matchId FROM attempt_receipts WHERE id=?', (attempt_id,)).fetchone()
            if existing:
                return existing[0]
            replacement = self.stage_result(attempt['tournamentId'],left,right,attempt['winner'],snapshot,
                                            _supersedes=attempt_id)
            return self.commit_attempt(replacement)

    def record_confirmed_result(self, request):
        """Store result and idempotent receipt in exactly one SQLite transaction."""
        with self._lock:
            existing = self.confirmed_receipt(request)
            if existing is not None:
                return existing, False
            attempt = self.stage_result(request['tournamentId'], request['left'], request['right'],
                                        request['winner'], request['snapshot'], request=request)
            self.commit_attempt(attempt)
            return self.confirmed_receipt(request), True

    def clear_results(self, tournament_id, *, confirmed=False):
        if confirmed is not True:
            raise ValueError('Подтвердите изменение базы данных.')
        with self._lock:
            data = self._require(tournament_id)
            if not data['matches']:
                raise ValueError('Нет результатов для очистки.')
            timestamp = time.time_ns()
            path = self.recovery_directory / f'clear-{uuid4().hex}.json'
            self._archive(path, {'version': 1, 'tournamentId': tournament_id,
                                 'deletedAt': timestamp, 'tournament': data})
            with self._db:
                self._db.executemany('INSERT INTO deleted_matches VALUES (?,?,?) ON CONFLICT(tournamentId,matchId) DO UPDATE SET deletedAt=excluded.deletedAt',
                                     [(tournament_id, m['id'], timestamp) for m in data['matches']])
                data['matches'] = []
                self._write(data)
            return path

    def delete_match(self, tournament_id, match_id):
        """Archive, then remove one result from totals without erasing backups/receipts."""
        with self._lock:
            data = self._require(tournament_id)
            match_id = _match_identifier(match_id)
            match = next((m for m in data['matches'] if m['id'] == match_id), None)
            if match is None:
                raise ValueError('Матч не найден в турнире.')
            path = self.recovery_directory / f'delete-{uuid4().hex}.json'
            timestamp = time.time_ns()
            self._archive(path, {'version': 1, 'tournamentId': tournament_id, 'deletedAt': timestamp,
                                 'match': match})
            data['matches'].remove(match)
            with self._db:
                self._write(data)
                self._db.execute('INSERT INTO deleted_matches VALUES (?,?,?) ON CONFLICT(tournamentId,matchId) DO UPDATE SET deletedAt=excluded.deletedAt',
                                 (tournament_id, match_id, timestamp))
            return path

    def record(self, tournament_id, left, right, winner, snapshot, *, _receipt=None, _attempt=None, _superseded=()):
        """Capture current match at operator confirmation, not on connection or restart."""
        with self._lock:
            data = self._require(tournament_id)
            match_id = _match_identifier((snapshot or {}).get('matchId'))
            if any(m['id'] == match_id for m in data['matches']):
                raise ValueError('Этот матч уже записан в турнире.')
            if len(data['matches']) >= MAX_MATCHES:
                raise ValueError('Достигнут лимит матчей турнира.')
            if left == right or type(winner) is not int or winner not in (2, 3):
                raise ValueError('Выберите две разные команды и победителя.')
            teams = {2: _team(data,left,include_archived=_attempt is not None),
                     3: _team(data,right,include_archived=_attempt is not None)}
            raw_teams = snapshot.get('teams')
            if not isinstance(raw_teams, list) or len(raw_teams) != 2 or not all(isinstance(t, dict) for t in raw_teams):
                raise ValueError('Нет полного состава двух сторон текущего матча.')
            sides = {t.get('side'): t.get('players', []) for t in raw_teams}
            if any(not isinstance(sides.get(side), list) or not 1 <= len(sides[side]) <= 6 for side in (2, 3)):
                raise ValueError('Нет полного состава двух сторон текущего матча.')
            seconds = _seconds(snapshot.get('gameClock'))
            entries, seen = [], set()
            for side, team in teams.items():
                for slot,observed in enumerate(sides[side]):
                    if observed is None:
                        continue
                    if not isinstance(observed, dict):
                        raise ValueError('Некорректный игрок матча.')
                    # Conflicting/invalid source account data cannot be treated
                    # as an absent ID to fall through to a manual binding.
                    account = _observed_account(observed, strict=True)
                    historic = self._pending_member(data,_attempt,match_id,side,slot,observed,team)
                    if historic is None and _attempt is not None and account is not None:
                        # A staged old exact account remains valid under its
                        # original team even after that registration/whole team
                        # is archived. Do not reactivate it or search other teams.
                        historic=next((p for p in team['players'] if p['accountId']==account and
                                       (p.get('archived') or team.get('archived'))),None)
                    player = historic or self._bound_player(tournament_id,match_id,side,observed,team) or _resolve(team['players'], observed)
                    if player is None:
                        raise UnregisteredMatchPlayer(f"Игрок {observed.get('name', '—')} не найден в команде {team['name']}.")
                    if player['id'] in seen:
                        raise ValueError('Один игрок присутствует в матче дважды.')
                    seen.add(player['id'])
                    if historic is None:
                        _remember_account_name(player, observed)
                    entries.append(_history_entry(player['id'], side, observed))
                if not any(row['side'] == side for row in entries):
                    raise ValueError('Нет полного состава двух сторон текущего матча.')
            match = {'id': match_id, 'left': left, 'right': right, 'winner': winner,
                     'durationSeconds': seconds, 'players': entries,
                     'recordedAt': datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')}
            metrics = {str(t['side']): extras for t in raw_teams if (extras := confirmed_team_extras(t))}
            if metrics:
                match['teamMetrics'] = metrics
            data['matches'].append(match)
            for series in (data.get('competition') or {}).get('series', []):
                if match_id in series.get('mapWinners', {}):
                    from .broadcast_competition import resolve_series
                    resolved = next(r for r in resolve_series(data) if r['id'] == series['id'])
                    winner = series['mapWinners'].pop(match_id)
                    index = resolved['teams'].index(winner)
                    if series['score'][index] < 1:
                        raise ValueError('Некорректный счёт серии.')
                    series['score'][index] -= 1
                    if not series['mapWinners']:
                        del series['mapWinners']
            with self._db:
                self._write(data)
                if _receipt is not None:
                    request, receipt = _receipt
                    self._db.execute('INSERT INTO result_receipts(id, fingerprint, receipt) VALUES (?, ?, ?)',
                                     (request['requestId'], self._fingerprint(request), json.dumps(receipt, ensure_ascii=False)))
                if _attempt is not None:
                    self._db.execute('INSERT INTO attempt_receipts VALUES (?,?,?)', (_attempt, tournament_id, match_id))
                self._db.executemany('INSERT OR IGNORE INTO attempt_receipts VALUES (?,?,?)',
                                     ((ident,tournament_id,match_id) for ident in _superseded))
            return match_id



def _match_metric_error(match, field):
    # Only a canonical numeric ID and fixed schema paths reach UI diagnostics;
    # do not include names, Steam IDs, arbitrary keys or incoming metric values.
    ident = match.get('id')
    if not isinstance(ident, str) or not re.fullmatch(r'[1-9][0-9]{0,19}', ident):
        ident = '—'
    return ValueError(f'Некорректный показатель матча {ident}: {field}.')


def _team_metric_field(metrics):
    """Find the exact invalid Gold field without exposing untrusted content."""
    if not isinstance(metrics, dict):
        return 'teamMetrics'
    for side, values in metrics.items():
        if side not in ('2', '3'):
            return 'teamMetrics.side'
        path = f'teamMetrics.{side}'
        if not isinstance(values, dict):
            return path
        normalized = confirmed_team_extras(values)
        if normalized == values:
            continue
        for field, value in values.items():
            if field not in ('kills', 'netWorth', 'structures'):
                return path + '.[unknown]'
            if field == 'structures' and isinstance(value, dict):
                known = normalized.get('structures', {})
                for name, state in value.items():
                    if name not in STRUCTURE_METRIC_FIELDS:
                        return path + '.structures.[unknown]'
                    if name not in known or known[name] != state:
                        return path + '.structures.' + name
            if field not in normalized or normalized[field] != value:
                return path + '.' + field
        return path
    return None

def validate_tournament(data):
    """Reject malformed peer snapshots before replacing the in-memory read-only view."""
    if data is None:
        return None
    if not isinstance(data, dict) or not isinstance(data.get('id'), str):
        raise ValueError('Некорректная база турнира.')
    _name(data.get('name'))
    if 'seriesPoints' in data:
        validate_series_points(data['seriesPoints'])
    teams, matches = data.get('teams'), data.get('matches')
    if not isinstance(teams, list) or not isinstance(matches, list) or len(matches) > MAX_MATCHES:
        raise ValueError('Некорректные составы или матчи турнира.')
    ids, players, accounts, player_teams, logo_bytes = set(), set(), set(), {}, 0
    for team in teams:
        if not isinstance(team, dict) or not isinstance(team.get('id'), str) or team['id'] in ids:
            raise ValueError('Некорректный ID команды.')
        ids.add(team['id']); _name(team.get('name'))
        if type(team.get('archived', False)) is not bool:
            raise ValueError('Некорректная база турнира.')
        logo = validate_team_logo(team.get('logo'))
        logo_bytes += len(logo or '')
        if logo_bytes > MAX_LOGOS_ENCODED_BYTES:
            raise ValueError('Достигнут общий лимит логотипов турнира.')
        roster = team.get('players')
        if not isinstance(roster, list):
            raise ValueError('Некорректный состав команды.')
        for player in roster:
            if not isinstance(player, dict) or not isinstance(player.get('id'), str) or player['id'] in players:
                raise ValueError('Некорректный ID игрока.')
            _name(player.get('name'))
            if type(player.get('archived', False)) is not bool:
                raise ValueError('Некорректная база турнира.')
            account = _account(player.get('accountId'))
            if type(player.get('accountOnly', False)) is not bool or player.get('accountOnly') and not account:
                raise ValueError('Некорректная база турнира.')
            if account and account in accounts:
                raise ValueError('Такой Steam Account ID уже зарегистрирован в турнире.')
            if account:
                accounts.add(account)
            nickname = player.get('displayName')
            if nickname is not None and len(_name(nickname)) > 80:
                raise ValueError('Эфирный ник не должен быть длиннее 80 символов.')
            if 'nicknameScale' in player:
                validate_nickname_scale(player['nicknameScale'])
            known = player.get('gameNames', [])
            if not isinstance(known, list) or len(known) > _MAX_GAME_NAMES:
                raise ValueError('Некорректные игровые ники игрока.')
            for name in known:
                _name(name)
            memberships = player.get('teamHistory', [])
            if (not isinstance(memberships, list) or len(memberships) > MAX_TEAM_HISTORY or
                    (memberships and not account) or
                    any(not isinstance(ident, str) for ident in memberships)):
                raise ValueError('Некорректная история переходов игрока.')
            chain = player_team_chain(player, team['id'])
            if any(previous == current for previous, current in zip(chain, chain[1:])):
                raise ValueError('Некорректная история переходов игрока.')
            players.add(player['id']); player_teams[player['id']] = chain
    if any(ident not in ids for chain in player_teams.values() for ident in chain):
        raise ValueError('Некорректная история переходов игрока.')
    selected=None
    if 'analyticsTeamIds' in data:
        scope=data['analyticsTeamIds']
        if (not isinstance(scope,list) or any(not isinstance(i,str) or i not in ids for i in scope)
                or len(set(scope))!=len(scope)):
            raise ValueError('Некорректный список команд для аналитики.')
        selected=set(scope)
    seen = set()
    for match in matches:
        if (not isinstance(match, dict) or not isinstance(match.get('id'), str) or match['id'] in seen or
                match.get('left') not in ids or match.get('right') not in ids or match['left'] == match['right'] or
                match.get('winner') not in (2, 3)):
            raise ValueError('Некорректный результат матча.')
        if selected is not None and not selected.intersection((match['left'],match['right'])):
            raise ValueError('Матч не принадлежит выбранным командам.')
        seen.add(match['id'])
        if 'recordedAt' in match:
            timestamp = match['recordedAt']
            try:
                if not isinstance(timestamp, str) or len(timestamp) != 20:
                    raise ValueError
                datetime.strptime(timestamp, '%Y-%m-%dT%H:%M:%SZ')
            except ValueError:
                raise ValueError('Некорректная дата сохранения матча.') from None
        duration = match.get('durationSeconds')
        if duration is not None and (type(duration) is not int or not 0 < duration <= 86400):
            raise ValueError('Некорректная длительность матча.')
        metrics = match.get('teamMetrics')
        if metrics is not None and (field := _team_metric_field(metrics)) is not None:
            raise _match_metric_error(match, field)
        entries = match.get('players')
        if not isinstance(entries, list) or len(entries) > 12:
            raise ValueError('Некорректная статистика матча.')
        match_players = set()
        for row_number, p in enumerate(entries, 1):
            if (not isinstance(p, dict) or p.get('side') not in (2, 3) or p.get('playerId') not in players or
                    p['playerId'] in match_players or match['left' if p['side'] == 2 else 'right'] not in player_teams[p['playerId']] or
                    (p.get('hero') is not None and type(p['hero']) not in (str, int))):
                raise ValueError('Некорректный игрок матча.')
            if selected is not None and match['left' if p['side']==2 else 'right'] not in selected:
                raise ValueError('Игрок не принадлежит выбранным командам.')
            match_players.add(p['playerId'])
            extras = confirmed_player_extras(p)
            for key in ('heroName', 'heroHealing', 'selfHealing', 'healing', 'objectiveDamage', 'netWorth',
                        'killParticipation', 'ownedItems', 'purchaseHistory', 'loadout', 'bestKillStreakObserved',
                        'nativeInvestment', 'estimatedInvestment', 'estimatedInvestmentLowerBound', 'abilitySlots', 'visibleItemIds'):
                if key in p and (key not in extras or extras[key] != p[key]):
                    raise _match_metric_error(match, f'players[{row_number}].{key}')
            for k in ('heroDamage', 'souls', 'kills', 'deaths', 'assists', 'accuracy', 'headshotRate'):
                if p.get(k) is not None and (type(p[k]) not in (int, float) or _metric(p[k]) is None):
                    raise _match_metric_error(match, f'players[{row_number}].{k}')
    if 'logo' in data:
        validate_team_logo(data['logo'])
    if 'competition' in data:
        from .broadcast_competition import validate_competition
        validate_competition(data)
    return deepcopy(data)


class TournamentHistory:
    def __init__(self, data, left=None, right=None, *, registrations=None):
        self.data = data
        self._registrations = registrations
        active = {t['id'] for t in data['teams'] if not t.get('archived')} if data else set()
        self.left, self.right = (ident if ident in active else None for ident in (left, right))
        self._logos = {}
        self._sheet_alias_cache = {}
        self._by_player = {}
        self._lane_matches = {}
        for match in data['matches'] if data else []:
            for player in match['players']:
                self._by_player.setdefault(player['playerId'], []).append((match, player))
            if match.get('provisional'):
                continue
            for lane in (1, 4, 6):
                sides = [tuple(sorted(p['hero'] for p in match['players'] if p['side'] == side and p.get('lane') == lane
                                      and type(p['hero']) is int)) for side in (2, 3)]
                if all(len(side) == 2 for side in sides):
                    self._lane_matches.setdefault((lane, *sides), []).append(match['winner'] == 2)

    @property
    def name(self):
        return self.data['name'] if self.data else None

    def _side_team(self, side):
        ident = self.left if side == 2 else self.right if side == 3 else None
        return next((t for t in self.data['teams'] if t['id'] == ident), None) if self.data else None

    def team_name(self, side):
        team = self._side_team(side)
        return team['name'] if team else None

    def team_logo(self, side):
        team = self._side_team(side)
        if team is None:
            return None
        logo = team.get('logo')
        saved = self._logos.get(side)
        if saved is None or saved[0] != logo:
            try:
                value = broadcast_team_logo(validate_team_logo(logo))
            except ValueError:
                value = None
            self._logos[side] = (logo, value)
        return self._logos[side][1]

    def presentation_members(self, stats):
        """Temporary lookup for labels and overlay history only, never for writes.

        A complete selected lineup can identify a missing ID by an exact game
        name. Never use a DSM label, a duplicate, or a conflicting Steam ID.
        """
        local = self._registrations or self
        if not local.left or not local.right or local.left == local.right:
            return {}
        sides = {t.get('side'): t.get('players') or [] for t in (stats or {}).get('teams', [])}
        if any(len(sides.get(side, [])) != 6 for side in (2, 3)):
            return {}
        def key(p):
            return str(p.get('name') or '').strip().casefold()
        counts = Counter(key(p) for side in (2, 3) for p in sides[side] if isinstance(p, dict))
        result = {}
        for side in (2, 3):
            members = (local._side_team(side) or {}).get('players', [])
            claimed = set()
            matches = {}
            for raw in sides[side]:
                if not isinstance(raw, dict):
                    continue
                try:
                    account = _observed_account(raw, strict=True)
                except ValueError:
                    return {}
                if account:
                    person = _resolve(members, raw)
                else:
                    name = key(raw)
                    if not name or counts[name] != 1:
                        continue
                    candidates = [m for m in members if name in _names(m)]
                    person = candidates[0] if len(candidates) == 1 else None
                if not person or person.get('archived') or not person.get('accountId'):
                    continue
                if person['id'] in claimed:
                    return {}
                claimed.add(person['id'])
                if not account:
                    matches[(side, raw['name'])] = person
            if len(claimed) < 4:
                return {}
            result.update(matches)
        return result

    def player_display_name(self, side, observed):
        team = self._side_team(side)
        player = _resolve(team['players'], observed) if team and isinstance(observed, dict) else None
        return player.get('displayName') if player else None

    def sheet_display_names(self,telemetry):
        """Match the complete lineup once; presentation only, with no DB writes."""
        if not self.data or not self.left or not self.right or not any(
                p.get('rosterImported') for t in self.data['teams'] for p in t['players']):
            return {}
        from .roster_sheet import suggest_lineup
        rosters={t.get('side'):t.get('players',[]) for t in (telemetry or {}).get('teams',[]) if isinstance(t,dict)}
        signature=tuple((side,tuple((str(p.get('name') or ''),str(p.get('_accountId') or p.get('accountId') or ''))
            for p in rosters.get(side,[]) if isinstance(p,dict))) for side in (2,3))
        if signature in self._sheet_alias_cache:
            return self._sheet_alias_cache[signature]
        result={}
        if all(len(rosters.get(side,[]))==6 and all(isinstance(p,dict) for p in rosters[side]) for side in (2,3)):
            suggestions={side:suggest_lineup(self.data['teams'],rosters[side]) for side in (2,3)}
            if all(suggestions.values()) and (suggestions[2][0],suggestions[3][0])==(self.left,self.right):
                for side,(_,mapping) in suggestions.items():
                    for i,p in mapping.items():
                        if p.get('rosterImported') and p.get('displayName'):
                            result[(side,rosters[side][i].get('name'))]=p['displayName']
        if len(self._sheet_alias_cache)>=8:self._sheet_alias_cache.clear()
        self._sheet_alias_cache[signature]=result
        return result

    def player_nickname_scale(self, side, observed, *, draft=None):
        team = self._side_team(side)
        player = _resolve(team['players'], observed) if team and isinstance(observed, dict) else None
        if player is None:
            return DEFAULT_NICKNAME_SCALE
        if draft and draft[:3] == (self.data['id'], team['id'], player['id']):
            return validate_nickname_scale(draft[3])
        try:
            return validate_nickname_scale(player.get('nicknameScale', DEFAULT_NICKNAME_SCALE))
        except ValueError:
            return DEFAULT_NICKNAME_SCALE

    def display_aliases(self, telemetry):
        # The ordinary broadcast alias map is keyed by raw name, not ID or
        # side. Do not publish a map entry that could rename the wrong player.
        people = [(team.get('side'), p) for team in (telemetry or {}).get('teams', ())
                  for p in team.get('players', ()) if isinstance(p, dict) and isinstance(p.get('name'), str)]
        counts = Counter(p['name'] for _, p in people)
        sheet=self.sheet_display_names(telemetry)
        members = self.presentation_members(telemetry)
        return {p['name']: nickname for side, p in people if counts[p['name']] == 1
                and (nickname := self.player_display_name(side, p)
                     or members.get((side, p['name']), {}).get('displayName') or sheet.get((side,p['name'])))}

    def _observed_history(self, stats):
        if not self.data:
            return
        members = self.presentation_members(stats)
        for team in stats.get('teams', []):
            team_id = self.left if team.get('side') == 2 else self.right
            players = [p for t in self.data['teams'] if not t.get('archived') and (not team_id or t['id'] == team_id) for p in t['players']]
            for observed in team.get('players', []):
                if not isinstance(observed, dict):
                    continue
                registered = members.get((team.get('side'), observed.get('name')))
                lookup = {'_accountId': registered['accountId']} if registered else observed
                player = _resolve(players, lookup)
                if player is None:
                    continue
                # Tournament totals follow the registered player, not their current hero.
                rows = self._by_player.get(player['id'], ())
                if rows:
                    yield observed, player, rows

    def shot_metadata_ids(self, stats):
        """Only confirmed matches with missing rates and an exact stored identity."""
        identifiers = {}
        for _, registered, rows in self._observed_history(stats):
            if not registered.get('accountId'):
                continue
            for match, row in rows:
                if not match.get('provisional') and (exact_souls(row) is None or
                        any(row.get(key) is None for key in ('accuracy', 'headshotRate'))):
                    identifiers[match['id']] = match.get('recordedAt', '')
        return sorted(identifiers, key=identifiers.get, reverse=True)

    def history(self, stats, *, shot_rates=None):
        result = {}
        shot_rates = shot_rates or {}
        for observed, registered, rows in self._observed_history(stats):
            def avg(key):
                values = [p[key] for _, p in rows if p.get(key) is not None]
                return mean(values) if values else None
            def rate_values(key):
                result = []
                for match, row in rows:
                    if key == 'soulsPerMinute':
                        worth = exact_souls(row)
                        seconds = match.get('durationSeconds')
                        value = worth * 60 / seconds if worth is not None and seconds else None
                    else:
                        value = row.get(key)
                    if value is None and registered.get('accountId') and not match.get('provisional'):
                        account = registered['accountId']
                        measured = shot_rates.get(match['id'], {})
                        if type(row.get('hero')) is int:
                            value = measured.get((account, row['hero'], row['side']), {}).get(key)
                        else:
                            # When Panorama only knew a hero name, the unique
                            # official account in this exact match/side is sufficient.
                            candidates = [(k, v) for k, v in measured.items() if k[0] == account]
                            if len(candidates) == 1 and candidates[0][0][2] == row['side']:
                                value = candidates[0][1].get(key)
                    if type(value) in (int, float) and 0 <= value and (key == 'soulsPerMinute' or value <= 1):
                        result.append(value)
                return result
            accuracy, headshots = (rate_values(key) for key in ('accuracy', 'headshotRate'))
            souls = rate_values('soulsPerMinute')
            # Alt+3 and DSM qualification snapshots must average only
            # confirmed final matches. Alt+2 may still display explicitly
            # marked intermediate samples for its existing checkpoint view.
            finals=[(m,p) for m,p in rows if not m.get('provisional')]
            def final_avg(field):
                values=[p[field] for _,p in finals if type(p.get(field)) in (int,float) and p[field]>=0]
                return mean(values) if values else None
            dps=[p['heroDamage']/m['durationSeconds'] for m,p in finals
                 if type(p.get('heroDamage')) in (int,float) and p['heroDamage']>=0 and
                    type(m.get('durationSeconds')) in (int,float) and m['durationSeconds']>0]
            complete=[p for _,p in finals if all(type(p.get(k)) in (int,float) and p[k]>=0 for k in ('kills','deaths','assists'))]
            # Alt+2 uses action totals across the player's confirmed maps. Keep
            # the real W/L rate separate for other reports and the team header.
            actions = sum(p['kills'] + p['assists'] for p in complete)
            deaths = sum(p['deaths'] for p in complete)
            confirmed_stats={'avgHeroDamage':final_avg('heroDamage'),'avgDps':mean(dps) if dps else None,
                'avgHeroHealing':final_avg('heroHealing'),'avgObjectiveDamage':final_avg('objectiveDamage'),
                'kda': actions / max(1, deaths) if complete else None,
                'kdaShare': actions / (actions + deaths) if actions + deaths else None,
                'dpsSamples':len(dps),'kdaSamples':len(complete)}
            result[history_key(observed)] = {
                'confirmedStats':confirmed_stats,
                'matches': sum(not m.get('provisional') for m,p in rows),
                **({'samples':len(rows),'intermediateSamples':interim} if (interim:=sum(bool(m.get('provisional')) for m,p in rows)) else {}),
                'winRate': (sum(m['winner']==p['side'] for m,p in rows if not m.get('provisional')) / confirmed if (confirmed:=sum(not m.get('provisional') for m,p in rows)) else None),
                'avgHeroDamage': avg('heroDamage'), 'soulsPerMinute': mean(souls) if souls else None,
                'soulsSamples': len(souls),
                'headshotRate': mean(headshots) if headshots else None, 'accuracy': mean(accuracy) if accuracy else None,
                'shotSamples': {'accuracy': len(accuracy), 'headshotRate': len(headshots)},
            }
        return result

    def lanes(self, matchups):
        result = {}
        if not self.data:
            return result
        for lane, amber, sapphire in matchups:
            first, second = tuple(sorted(amber)), tuple(sorted(sapphire))
            outcomes = list(self._lane_matches.get((lane, first, second), ()))
            if first != second:
                outcomes.extend(not win for win in self._lane_matches.get((lane, second, first), ()))
            if outcomes:
                result[lane] = {'matches': len(outcomes), 'winRate': sum(outcomes) / len(outcomes),
                                'sampleMatches': None, 'soulsDiff15': None}
        return result


def series_final_history(history, backup, latest=None):
    """Report confirmed calendar wins whose complete roster is still pending.

    Never modify registrations, scores or canonical Gold. Use the actual winner
    and game side, not the current camera or the calendar's team order.
    """
    from .broadcast_competition import resolve_series
    from .match_lifecycle import bound_final
    if not backup or not history or not history.data:
        return history
    source = history.data
    plan = source.get('competition') or {}
    recorded = {m['id'] for m in source['matches']}
    credits = {}
    for series in resolve_series(source):
        for mid, winner in series.get('mapWinners', {}).items():
            if (mid not in recorded and mid in series['matches'] and series['ready']
                    and plan['bindings'].get(mid) == series['id'] and winner in series['teams']):
                other = next(team for team in series['teams'] if team != winner)
                credits[mid] = winner, other
    if not credits:
        return history
    finals = backup.overlay_finals(credits, latest)
    data = deepcopy(source)
    teams = {t['id']:t for t in data['teams']}
    for mid, (winner, other) in credits.items():
        snap = finals.get(mid)
        if mid in finals and snap is None:
            # Count a verified calendar win even if the personal archive
            # has not arrived. Never infer which faction the winner played.
            data.setdefault('teamOnlyResults', {})[mid] = (winner, other)
        if (not snap or str(snap.get('matchId')) != mid or not bound_final(snap)
                or snap.get('matchEnded') is not True or snap.get('winningSide') not in (2,3)):
            continue
        side = snap['winningSide']
        sides = {side:winner, 5-side:other}
        roster = TournamentHistory({**source, 'matches':[]}, sides[2], sides[3])
        labels = roster.presentation_members(snap)
        entries, seen = [], set()
        for group in snap.get('teams', []):
            slot = group.get('side')
            if slot not in sides:
                continue
            team = teams[sides[slot]]
            for observed in group.get('players', [])[:6]:
                if not isinstance(observed, dict):
                    continue
                try:
                    account = _observed_account(observed, strict=True)
                except ValueError:
                    continue
                member = labels.get((slot, observed.get('name')))
                matches = [member] if member else _matches(team['players'], observed, include_archived=True)
                if not matches and account:
                    # A substitute belongs to this display projection only.
                    # Never share stats with a same-name registered account.
                    person = dict(id=f"observed:{team['id']}:{account}", name=observed['name'],
                                  accountOnly=True, accountId=account)
                    team['players'].append(person)
                    matches = [person]
                if len(matches) != 1 or matches[0]['id'] in seen:
                    continue
                pid = matches[0]['id']
                seen.add(pid)
                entries.append(_history_entry(pid, slot, observed))
        metrics = {str(t['side']):confirmed_team_extras(t) for t in snap.get('teams', [])}
        data['matches'].append(dict(id=mid, left=sides[2], right=sides[3], winner=side,
                                    durationSeconds=_seconds(snap.get('gameClock')), players=entries,
                                    teamMetrics=metrics))
    return TournamentHistory(data, history.left, history.right)


def _history_entry(pid, side, observed):
    return {'playerId':pid,'side':side,'hero':_hero(observed),
            'lane':observed.get('lane') if observed.get('lane') in (1,4,6) else None,
            **{k:_metric(observed.get(k)) for k in ('heroDamage','kills','deaths','assists','accuracy','headshotRate')},
            'souls':exact_souls(observed), **confirmed_player_extras(observed)}


def checkpoint_history(history, snapshots):
    """Display-only projection: exact tournament roster + checkpoints; never mutate Gold."""
    from copy import deepcopy
    if history is None or not history.data:
        return history
    data=deepcopy(history.data)
    confirmed={m['id'] for m in data['matches']}
    teams={t['id']:t for t in data['teams']}
    used=set()
    for snapshot in sorted(snapshots,key=lambda s:s.get('sampledAt') or 0,reverse=True):
        context=snapshot.get('overlayCheckpoint') or {}
        mid=str(snapshot.get('matchId') or '')
        if context.get('tournamentId')!=data['id'] or not mid or mid in confirmed or mid in used:
            continue
        left,right=context.get('left'),context.get('right')
        if left not in teams or right not in teams or left==right:
            continue
        entries=[];seen=set()
        for t in snapshot.get('teams',[]):
            side=t.get('side')
            if side not in (2,3):continue
            team=teams[left if side==2 else right]
            for observed in t.get('players',[])[:6]:
                if not isinstance(observed,dict):continue
                matches=_matches(team['players'],observed,include_archived=True)
                if len(matches)!=1 or matches[0]['id'] in seen:continue
                p=matches[0];seen.add(p['id'])
                entries.append(_history_entry(p['id'], side, observed))
        if not entries:continue
        used.add(mid)
        data['matches'].append({'id':mid,'left':left,'right':right,'winner':None,
            'durationSeconds':_seconds(snapshot.get('gameClock')),'players':entries,
            'provisional':True,'gameClock':snapshot.get('gameClock'),'sampledAt':snapshot.get('sampledAt'),'recordedAt':None})
    return TournamentHistory(data,history.left,history.right)


def checkpoint_context(history, snapshot):
    if not history or not history.data:
        return None
    left,right=history.left,history.right
    if not left or not right:
        inferred={}
        for side in (2,3):
            source=next((t for t in snapshot.get('teams',[]) if t.get('side')==side),{})
            accounts={_observed_account(p) for p in source.get('players',[]) if isinstance(p,dict)}
            accounts.discard(None)
            candidates={t['id'] for t in history.data['teams'] if not t.get('archived') and
                any(p.get('accountId') in accounts and not p.get('archived') for p in t['players'])}
            if len(candidates)==1: inferred[side]=next(iter(candidates))
        left,right=left or inferred.get(2),right or inferred.get(3)
    if left and right and left!=right:
        return {'tournamentId':history.data['id'],'left':left,'right':right}
    return None
