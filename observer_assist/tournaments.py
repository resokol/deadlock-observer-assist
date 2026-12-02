"""Tournament-scoped results. Only explicitly confirmed live matches enter the database."""
from copy import deepcopy
import json
import hashlib
from math import isfinite
from pathlib import Path
import re
import sqlite3
from statistics import mean
from threading import RLock
from uuid import uuid4


MAX_MATCHES = 1000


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
    if type(value) in (int, float) and isfinite(value) and 0 <= value <= 1_000_000_000:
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


def _hero(player):
    hero = player.get('heroId')
    if type(hero) is int and hero > 0:
        return hero
    name = player.get('hero')
    return name.strip().casefold() if isinstance(name, str) and name.strip() else None


def history_key(player):
    return (player.get('_accountId') or player.get('name'), _hero(player))


def _resolve(players, observed):
    account = observed.get('_accountId')
    if account:
        exact = [p for p in players if p['accountId'] == account]
        if len(exact) == 1:
            return exact[0]
    name = observed.get('name')
    if not isinstance(name, str):
        return None
    matches = [p for p in players if p['name'].casefold() == name.strip().casefold()
               and (not account or not p['accountId'] or p['accountId'] == account)]
    return matches[0] if len(matches) == 1 else None


def _team(data, team_id):
    found = next((team for team in data['teams'] if team['id'] == team_id), None)
    if found is None:
        raise ValueError('Выберите команду турнира.')
    return found


class TournamentStore:
    def __init__(self, path):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = RLock()
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.execute('CREATE TABLE IF NOT EXISTS tournaments (id TEXT PRIMARY KEY, payload TEXT NOT NULL)')
        self._db.execute('CREATE TABLE IF NOT EXISTS result_receipts (id TEXT PRIMARY KEY, fingerprint TEXT NOT NULL, receipt TEXT NOT NULL)')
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
            data = {'id': uuid4().hex, 'name': _name(name), 'teams': [], 'matches': []}
            self._save(data)
            return data['id']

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
        self._db.execute('INSERT INTO tournaments(id,payload) VALUES (?,?) ON CONFLICT(id) DO UPDATE SET payload=excluded.payload',
                         (data['id'], json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(',', ':'))))

    def _save(self, data):
        with self._db:
            self._write(data)

    def add_team(self, tournament_id, name):
        with self._lock:
            data = self._require(tournament_id)
            name = _name(name)
            if len(data['teams']) >= 64 or any(t['name'].casefold() == name.casefold() for t in data['teams']):
                raise ValueError('Команда с таким названием уже есть или достигнут лимит команд.')
            team = {'id': uuid4().hex, 'name': name, 'players': []}
            data['teams'].append(team)
            self._save(data)
            return team['id']

    def add_player(self, tournament_id, team_id, name, account_id=None):
        with self._lock:
            data = self._require(tournament_id)
            team = _team(data, team_id)
            name, account = _name(name), _account(account_id)
            if len(team['players']) >= 64 or any(p['name'].casefold() == name.casefold() for p in team['players']):
                raise ValueError('Игрок уже есть в команде или достигнут лимит игроков.')
            if account and any(p['accountId'] == account for t in data['teams'] for p in t['players']):
                raise ValueError('Такой Steam Account ID уже зарегистрирован в турнире.')
            player = {'id': uuid4().hex, 'name': name, 'accountId': account}
            team['players'].append(player)
            self._save(data)
            return player['id']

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

    def record_confirmed_result(self, request):
        """Store result and idempotent receipt in exactly one SQLite transaction."""
        with self._lock:
            existing = self.confirmed_receipt(request)
            if existing is not None:
                return existing, False
            receipt = {k: request[k] for k in ('requestId', 'tournamentId', 'left', 'right', 'matchId', 'winner')}
            self.record(request['tournamentId'], request['left'], request['right'], request['winner'],
                        request['snapshot'], _receipt=(request, receipt))
            return receipt, True

    def record(self, tournament_id, left, right, winner, snapshot, *, _receipt=None):
        """Capture current match at operator confirmation, not on connection or restart."""
        with self._lock:
            data = self._require(tournament_id)
            match_id = (snapshot or {}).get('matchId')
            if isinstance(match_id, bool) or not re.fullmatch(r'[0-9]{1,20}', str(match_id)) or int(match_id) == 0:
                raise ValueError('Нет подтверждённого ID текущего матча.')
            match_id = str(int(match_id))
            if any(m['id'] == match_id for m in data['matches']):
                raise ValueError('Этот матч уже записан в турнире.')
            if len(data['matches']) >= MAX_MATCHES:
                raise ValueError('Достигнут лимит матчей турнира.')
            if left == right or winner not in (2, 3):
                raise ValueError('Выберите две разные команды и победителя.')
            teams = {2: _team(data, left), 3: _team(data, right)}
            sides = {t.get('side'): t.get('players', []) for t in snapshot.get('teams', [])}
            if not sides.get(2) or not sides.get(3) or any(len(sides[side]) > 6 for side in (2, 3)):
                raise ValueError('Нет полного состава двух сторон текущего матча.')
            seconds = _seconds(snapshot.get('gameClock'))
            entries, seen = [], set()
            for side, team in teams.items():
                for observed in sides[side]:
                    player = _resolve(team['players'], observed)
                    if player is None:
                        raise ValueError(f"Игрок {observed.get('name', '—')} не найден в команде {team['name']}.")
                    if player['id'] in seen:
                        raise ValueError('Один игрок присутствует в матче дважды.')
                    seen.add(player['id'])
                    hero = _hero(observed)
                    if hero is None:
                        raise ValueError(f"Нет героя игрока {player['name']}.")
                    entries.append({'playerId': player['id'], 'side': side, 'hero': hero,
                                    'lane': observed.get('lane') if observed.get('lane') in (1, 4, 6) else None,
                                    **{k: _metric(observed.get(k)) for k in ('heroDamage', 'souls', 'kills', 'deaths', 'assists', 'accuracy', 'headshotRate')}})
            data['matches'].append({'id': match_id, 'left': left, 'right': right, 'winner': winner,
                                    'durationSeconds': seconds, 'players': entries})
            with self._db:
                self._write(data)
                if _receipt is not None:
                    request, receipt = _receipt
                    self._db.execute('INSERT INTO result_receipts(id, fingerprint, receipt) VALUES (?, ?, ?)',
                                     (request['requestId'], self._fingerprint(request), json.dumps(receipt, ensure_ascii=False)))
            return match_id


def validate_tournament(data):
    """Reject malformed peer snapshots before replacing the in-memory read-only view."""
    if data is None:
        return None
    if not isinstance(data, dict) or not isinstance(data.get('id'), str):
        raise ValueError('Некорректная база турнира.')
    _name(data.get('name'))
    teams, matches = data.get('teams'), data.get('matches')
    if not isinstance(teams, list) or len(teams) > 64 or not isinstance(matches, list) or len(matches) > MAX_MATCHES:
        raise ValueError('Некорректные составы или матчи турнира.')
    ids, players, player_teams = set(), set(), {}
    for team in teams:
        if not isinstance(team, dict) or not isinstance(team.get('id'), str) or team['id'] in ids:
            raise ValueError('Некорректный ID команды.')
        ids.add(team['id']); _name(team.get('name'))
        roster = team.get('players')
        if not isinstance(roster, list) or len(roster) > 64:
            raise ValueError('Некорректный состав команды.')
        for player in roster:
            if not isinstance(player, dict) or not isinstance(player.get('id'), str) or player['id'] in players:
                raise ValueError('Некорректный ID игрока.')
            _name(player.get('name')); _account(player.get('accountId'))
            players.add(player['id']); player_teams[player['id']] = team['id']
    seen = set()
    for match in matches:
        if (not isinstance(match, dict) or not isinstance(match.get('id'), str) or match['id'] in seen or
                match.get('left') not in ids or match.get('right') not in ids or match['left'] == match['right'] or
                match.get('winner') not in (2, 3)):
            raise ValueError('Некорректный результат матча.')
        seen.add(match['id'])
        duration = match.get('durationSeconds')
        if duration is not None and (type(duration) is not int or not 0 < duration <= 86400):
            raise ValueError('Некорректная длительность матча.')
        entries = match.get('players')
        if not isinstance(entries, list) or len(entries) > 12:
            raise ValueError('Некорректная статистика матча.')
        match_players = set()
        for p in entries:
            if (not isinstance(p, dict) or p.get('side') not in (2, 3) or p.get('playerId') not in players or
                    p['playerId'] in match_players or player_teams[p['playerId']] != match['left' if p['side'] == 2 else 'right'] or
                    not isinstance(p.get('hero'), (str, int))):
                raise ValueError('Некорректный игрок матча.')
            match_players.add(p['playerId'])
            for k in ('heroDamage', 'souls', 'kills', 'deaths', 'assists', 'accuracy', 'headshotRate'):
                if p.get(k) is not None and (type(p[k]) not in (int, float) or _metric(p[k]) is None):
                    raise ValueError('Некорректный показатель матча.')
    return deepcopy(data)


class TournamentHistory:
    def __init__(self, data, left=None, right=None):
        self.data = data
        self.left, self.right = left, right
        self._by_player_hero = {}
        self._lane_matches = {}
        for match in data['matches'] if data else []:
            for player in match['players']:
                self._by_player_hero.setdefault((player['playerId'], player['hero']), []).append((match, player))
            for lane in (1, 4, 6):
                sides = [tuple(sorted(p['hero'] for p in match['players'] if p['side'] == side and p.get('lane') == lane
                                      and type(p['hero']) is int)) for side in (2, 3)]
                if all(len(side) == 2 for side in sides):
                    self._lane_matches.setdefault((lane, *sides), []).append(match['winner'] == 2)

    @property
    def name(self):
        return self.data['name'] if self.data else None

    def team_name(self, side):
        ident = self.left if side == 2 else self.right
        return next((t['name'] for t in self.data['teams'] if t['id'] == ident), None) if self.data else None

    def history(self, stats):
        if not self.data:
            return {}
        result = {}
        for team in stats.get('teams', []):
            team_id = self.left if team.get('side') == 2 else self.right
            players = [p for t in self.data['teams'] if not team_id or t['id'] == team_id for p in t['players']]
            for observed in team.get('players', []):
                player = _resolve(players, observed)
                hero = _hero(observed)
                if player is None or hero is None:
                    continue
                rows = self._by_player_hero.get((player['id'], hero), ())
                if not rows:
                    continue
                def avg(key):
                    values = [p[key] for _, p in rows if p.get(key) is not None]
                    return mean(values) if values else None
                souls = [p['souls'] * 60 / m['durationSeconds'] for m, p in rows
                         if p.get('souls') is not None and m.get('durationSeconds')]
                result[history_key(observed)] = {
                    'matches': len(rows), 'winRate': sum(m['winner'] == p['side'] for m, p in rows) / len(rows),
                    'avgHeroDamage': avg('heroDamage'), 'soulsPerMinute': mean(souls) if souls else None,
                    'headshotRate': avg('headshotRate'), 'accuracy': avg('accuracy'),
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
