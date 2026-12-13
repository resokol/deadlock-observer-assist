"""Live hero figures and optional public match history for the browser graphic."""

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from itertools import groupby
import json
from math import isfinite
import re
from threading import RLock, Thread
from time import monotonic
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from .tournaments import history_key


HERO_STATS_ROUTE = '/api/v1/hero-stats'
PLAYER_CARD_ROUTE = '/api/v1/player-card'
PLAYER_CARD_FIELDS = {
    'name': 'Ник игрока', 'hero': 'Герой', 'rank': 'Ранг',
    'kda': 'K / D / A в матче', 'winRate': 'Победы в турнире',
    'matches': 'Матчей в турнире', 'avgHeroDamage': 'Средний урон в турнире',
    'avgDps':'Средний DPS в турнире','avgHeroHealing':'Среднее лечение в турнире',
    'avgObjectiveDamage':'Средний урон по объектам','historyKda':'KDA за турнир',
}
API = 'https://api.deadlock-api.com/v1'
LANES = {1: 'Жёлтая', 4: 'Синяя', 6: 'Зелёная'}
RANKS = ('', 'Initiate', 'Seeker', 'Acolyte', 'Sentinel', 'Mystic', 'Ritualist',
         'Emissary', 'Oracle', 'Phantom', 'Ascendant', 'Eternus')


def public_telemetry(snapshot):
    if snapshot and '_fightSource' in snapshot:
        snapshot = {key: value for key, value in snapshot.items() if key != '_fightSource'}
    if snapshot and isinstance(snapshot.get('selected'), dict) and '_accountId' in snapshot['selected']:
        snapshot = {**snapshot, 'selected': {key:value for key,value in snapshot['selected'].items() if key != '_accountId'}}
    if not snapshot or not any('_accountId' in player for team in snapshot.get('teams', ())
                               for player in team.get('players', ())):
        return snapshot
    return {**snapshot, 'teams': [
        {**team, 'players': [{key: value for key, value in player.items() if key != '_accountId'}
                             for player in team['players']]}
        for team in snapshot['teams']
    ]}


def _api(path, **query):
    request = Request(API + path + '?' + urlencode(query), headers={
        'Accept': 'application/json', 'User-Agent': 'DeadlockHUDManager/0.2',
    })
    with urlopen(request, timeout=8) as response:
        rows = json.loads(response.read(2 * 1024 * 1024))
    return [row for row in rows if isinstance(row, dict)] if isinstance(rows, list) else []



def _match_metadata(match_id, *, disable_steam=False):
    # Only a previously confirmed match ID is sent, never the tournament name,
    # roster, account IDs or broadcast credentials.
    if not isinstance(match_id, str) or not re.fullmatch(r'[1-9][0-9]{0,19}', match_id):
        raise ValueError('Invalid match ID')
    endpoint=f'{API}/matches/{match_id}/metadata'
    if disable_steam:endpoint+='?disable_steam=true'
    request = Request(endpoint, headers={
        'Accept': 'application/json', 'User-Agent': 'DeadlockHUDManager/0.4',
    })
    with urlopen(request, timeout=8) as response:
        return json.loads(response.read(32 * 1024 * 1024))


def _final_shot_rates(document, match_id, *, include_economy=False):
    """Game coordinator counters, not an estimate from incomplete replay hits."""
    info = document.get('match_info') if isinstance(document, dict) else None
    if not isinstance(info, dict) or str(info.get('match_id')) != match_id:
        return {}
    duration = info.get('duration_s')
    players = info.get('players')
    if type(duration) is not int or not 0 < duration <= 86400 or not isinstance(players, list):
        return {}
    rates, seen, duplicate_accounts = {}, set(), set()
    def count(value):
        return value if type(value) is int and 0 <= value <= 0xffffffff else None
    for player in players:
        if not isinstance(player, dict):
            continue
        account, hero, side = (count(player.get('account_id')), count(player.get('hero_id')), count(player.get('team')))
        if not account or not hero or side not in (0, 1):
            continue
        key = (account, hero, side + 2)
        if account in seen:
            duplicate_accounts.add(account)
            continue
        seen.add(account)
        samples = player.get('stats')
        if not isinstance(samples, list) or not samples:
            continue
        # The official final sample for a completed match is stamped duration_s.
        final = next((s for s in reversed(samples) if isinstance(s, dict)
                      and count(s.get('time_stamp_s')) == duration), None)
        if final is None:
            continue
        hit, missed, bullets, crit = (count(final.get(key)) for key in (
            'shots_hit', 'shots_missed', 'hero_bullets_hit', 'hero_bullets_hit_crit'))
        row = {}
        if hit is not None and missed is not None and hit + missed > 0:
            row['accuracy'] = hit / (hit + missed)
        if bullets and crit is not None and crit <= bullets:
            row['headshotRate'] = crit / bullets
        if include_economy:
            # Same terminal counter as Stat's official_final. Never derive
            # the rate from a rounded label or an earlier relay frame.
            worth = count(final.get('net_worth'))
            if worth is None:
                worth = count(player.get('net_worth'))
            if worth is not None and worth <= 1_000_000_000:
                row['soulsPerMinute'] = worth * 60 / duration
        if row:
            rates[key] = row
    return {key: value for key, value in rates.items() if key[0] not in duplicate_accounts}


class _MatchShotLookup:
    """Bounded background lookup of finished matches, shared by every overlay."""
    def __init__(self, fetch):
        self._fetch = fetch
        self._lock = RLock()
        self._cache = {}
        self._loading = False

    def get(self, identifiers):
        with self._lock:
            now = monotonic()
            identifiers = tuple(dict.fromkeys(identifiers))
            pending = [ident for ident in identifiers if ident not in self._cache or self._cache[ident][1] <= now]
            if pending and not self._loading and self._fetch is not None:
                self._loading = True
                Thread(target=self._load, args=(pending[:4],), daemon=True).start()
            return {ident: self._cache[ident][0] for ident in identifiers if ident in self._cache}

    def _load(self, identifiers):
        try:
            for ident in identifiers:
                try:
                    rates = _final_shot_rates(self._fetch(ident), ident, include_economy=True)
                except (OSError, ValueError, TypeError):
                    rates = None
                with self._lock:
                    # Missing metadata may be delayed after the match, including
                    # private lobbies that never publish it. Retry sparingly.
                    if rates is None:
                        # Keep verified counters through a transient API outage.
                        rates = self._cache.get(ident, ({},))[0]
                    complete = len(rates) == 12 and all('accuracy' in r and 'headshotRate' in r and
                                                        'soulsPerMinute' in r for r in rates.values())
                    self._cache[ident] = rates, float('inf') if complete else monotonic() + 300
                    while len(self._cache) > 2048:
                        self._cache.pop(next(iter(self._cache)))
        finally:
            with self._lock:
                self._loading = False


def _number(value):
    return value if type(value) in (int, float) and isfinite(value) else None


def _rate(wins, matches):
    if type(matches) is int and type(wins) is int and 0 <= wins <= matches and matches > 0:
        return wins / matches
    return None


def _rank(packed):
    if type(packed) is int:
        tier, division = divmod(packed, 10)
        if 0 < tier < len(RANKS):
            return RANKS[tier] + (f' {division}' if division else '')
    return None


def _read_history(api, pairs):
    result = {}
    accounts, heroes = zip(*pairs)
    wanted = set(pairs)
    for row in api('/players/hero-stats',
                   account_ids=','.join(map(str, sorted(set(accounts)))),
                   hero_ids=','.join(map(str, sorted(set(heroes))))):
        pair = row.get('account_id'), row.get('hero_id')
        if pair not in wanted:
            continue
        matches = row.get('matches_played')
        rate = _rate(row.get('wins'), matches)
        if rate is None:
            continue
        damage = _number(row.get('total_player_damage'))
        result[pair] = {
            'matches': matches,
            'winRate': rate,
            'avgHeroDamage': round(damage / matches) if damage is not None else None,
            'soulsPerMinute': _number(row.get('networth_per_min')),
            'headshotRate': _number(row.get('crit_shot_rate')),
            'accuracy': _number(row.get('accuracy')),
        }
    return result


def _read_lane(api, pairs):
    amber, sapphire = pairs
    for row in api('/analytics/lane-matchup-stats', hero_ids=','.join(map(str, amber)),
                   enemy_hero_ids=','.join(map(str, sapphire)), group_by='hero_ids,enemy_hero_ids',
                   sample_time_s=900):
        if row.get('hero_ids') != list(amber) or row.get('enemy_hero_ids') != list(sapphire):
            continue
        samples = row.get('sample_matches')
        return {
            'matches': row.get('matches_played'),
            'winRate': _rate(row.get('wins'), row.get('matches_played')),
            'sampleMatches': samples,
            'soulsDiff15': _number(row.get('net_worth_diff')) if samples and row.get('sample_time_s') == 900 else None,
        }
    return {}


class _Lookup:
    """Coalesce requests for the current roster and ignore results for an old roster."""

    def __init__(self):
        self._lock = RLock()
        self.clear()

    def clear(self):
        with self._lock:
            self._generation = object()
            self._key = None
            self._value = {}
            self.state = 'idle'
            self._retry_at = 0

    def get(self, key, fetch):
        with self._lock:
            if key != self._key:
                self.clear()
                self._key = key
            if self.state != 'ready' and monotonic() >= self._retry_at:
                self._retry_at = float('inf')
                self.state = 'loading'
                Thread(target=self._load, args=(self._generation, fetch), daemon=True).start()
            return self._value, self.state

    def _load(self, generation, fetch):
        with self._lock:
            if generation is not self._generation:
                return
        try:
            value = fetch()
            status = 'ready'
        except (OSError, ValueError, TypeError):
            value, status = {}, 'unavailable'
        with self._lock:
            if generation is self._generation:
                self._value, self.state = value, status
                self._retry_at = monotonic() + 90


def _player_key(player):
    return player.get('_accountId'), player.get('heroId')


def _matchups(teams):
    players = [(player['lane'], team['side'], player['heroId'])
               for team in teams for player in team['players']
               if player.get('lane') in LANES and player.get('heroId')]
    result = []
    for lane, rows in groupby(sorted(players), key=lambda row: row[0]):
        rows = list(rows)
        amber = tuple(hero for _, side, hero in rows if side == 2)
        sapphire = tuple(hero for _, side, hero in rows if side == 3)
        if len(amber) == len(sapphire) == 2:
            result.append((lane, amber, sapphire))
    return tuple(result)


class HeroStatistics:
    def __init__(self, api=_api, *, match_metadata=None):
        self._api = api
        self._shot_lookup = _MatchShotLookup(match_metadata if match_metadata is not None else (_match_metadata if api is _api else None))
        self._lock = RLock()
        self._history = _Lookup()
        self._lanes = _Lookup()
        self._history_enabled = False
        self._tournament_history = None

    def set_tournament_history(self, history):
        with self._lock:
            self._tournament_history = history
            self._history.clear()
            self._lanes.clear()

    def enable_history(self, enabled):
        with self._lock:
            self._history_enabled = enabled
            if not enabled:
                self._history.clear()

    def _fetch_history(self, pairs):
        # Check again in the worker in case the option was switched off while it started.
        with self._lock:
            if not self._history_enabled:
                return {}
        return _read_history(self._api, pairs)

    def _lane_batch(self, matchups):
        def fetch(entry):
            try:
                return entry[0], _read_lane(self._api, entry[1:])
            except (OSError, ValueError, TypeError):
                return entry[0], None

        with ThreadPoolExecutor(max_workers=len(matchups)) as workers:
            rows = {lane: data for lane, data in workers.map(fetch, matchups) if data is not None}
        if not rows:
            raise OSError('Lane statistics unavailable')
        return rows

    def _roster_history(self, stats, *, include_shots=False):
        with self._lock:
            tournament = self._tournament_history
            if tournament is not None:
                if not tournament.name:
                    return {}, 'no-tournament'
                if not self._history_enabled:
                    return {}, 'disabled'
                # Tournament-only rates: never substitute a player’s global
                # public hero history for missing tournament match counters.
                rates = self._shot_lookup.get(tournament.shot_metadata_ids(stats)) if include_shots else {}
                rows = tournament.history(stats, shot_rates=rates)
                return rows, 'ready' if rows else 'empty'
            if not self._history_enabled:
                return {}, 'disabled'
            pairs = tuple(sorted({_player_key(player) for team in stats['teams'] for player in team['players']
                                  if all(_player_key(player))}))
            if not pairs:
                return {}, 'waiting'
            return self._history.get((stats['matchId'], pairs), lambda: self._fetch_history(pairs))

    def player_card(self, stats, preview=False):
        selected = stats.get('selected') or {}
        name = selected.get('player')
        matches = [(team['side'], player) for team in stats['teams'] for player in team['players']
                   if name and player.get('name') == name]
        if len(matches) != 1:
            return {'player': None, 'preview': preview}
        side, player = matches[0]
        rank = _rank(player.get('rank'))
        if preview:
            demo = _preview(stats)
            demo_player = next(player for team in demo['teams'] if team['side'] == side
                               for player in team['players'] if player['name'] == name)
            history, rank = demo_player['history'], demo_player['rank']
            status = 'ready'
        else:
            rows, status = self._roster_history(stats)
            history = rows.get(history_key(player))
        clock = re.fullmatch(r'(\d{1,4}):([0-5]\d)', stats.get('gameClock') or '')
        elapsed = int(clock[1])*60 + int(clock[2]) if clock else None
        measured = demo_player if preview else player
        damage = _number(measured.get('heroDamage'))
        rates = ({'matchDamagePerMinute': round(damage * 60 / elapsed),
                  'matchDps': round(damage / elapsed),'matchHeroDamage':round(damage)} if elapsed and damage is not None and damage >= 0 else {})
        for metric, key in (('heroHealing','matchHeroHealing'), ('objectiveDamage','matchObjectiveDamage')):
            value = _number(measured.get(metric))
            if value is not None and value >= 0:
                rates[key] = round(value)
        return {
            'preview': preview, 'historyStatus': status,
            **({'tournamentName': self._tournament_history.name} if not preview and self._tournament_history is not None else {}),
            'player': {
                'name': selected.get('displayName') or name, 'side': side,
                'matchStatus': ('live' if not stats.get('final') else
                                'unknown' if stats.get('winningSide') not in (2, 3) else
                                'won' if stats['winningSide'] == side else 'lost'),
                'hero': player.get('hero') or selected.get('hero'), 'rank': rank,
                'kda': [player.get(key) for key in ('kills', 'deaths', 'assists')],
                'history': history,
                **rates,
            },
        }

    def state(self, stats, preview=False):
        if preview:
            return _preview(stats)
        history, status = self._roster_history(stats, include_shots=True)
        lanes = {}
        teams = stats['teams']
        with self._lock:
            matchups = _matchups(teams)
            tournament = self._tournament_history
            if tournament is not None:
                if self._history_enabled:
                    lanes = tournament.lanes(matchups)
            elif matchups:
                lanes, _ = self._lanes.get((stats['matchId'], matchups), lambda: self._lane_batch(matchups))
        result = _graphic(stats, history, status, matchups, lanes)
        if tournament is not None:
            result['tournamentName'] = tournament.name
            interim=[m for m in (tournament.data or {}).get('matches',[]) if m.get('provisional')]
            if interim:
                result['intermediateMatches']=len(interim)
                result['intermediateGameClock']=max(interim,key=lambda m:m.get('sampledAt') or 0).get('gameClock')
        return result


def _graphic(stats, history, status, matchups, lanes):
    return {
        'version': 1,
        'status': stats['status'],
        'matchId': stats['matchId'],
        'gameClock': stats['gameClock'],
        'historyStatus': status,
        'teams': [
            {'side': team['side'], **({'name': team['name']} if team.get('name') else {}), 'players': [
                {'name': player['name'], **({'displayName': player['displayName']} if player.get('displayName') else {}),
                 'hero': player.get('hero'), 'heroId': player.get('heroId'),
                 'lane': player.get('lane'), 'rank': _rank(player.get('rank')),
                 'heroDamage': player.get('heroDamage'), 'heroHealing': player.get('heroHealing'),
                 'objectiveDamage': player.get('objectiveDamage'), 'history': history.get(history_key(player))}
                for player in team.get('players', ())
            ]}
            for team in stats['teams']
        ],
        'lanes': [{'id': lane, 'name': LANES[lane], 'amber': amber, 'sapphire': sapphire, **lanes.get(lane, {})}
                  for lane, amber, sapphire in matchups],
    }


def _preview(stats):
    stats = deepcopy(stats)
    history = {}
    for team in stats['teams']:
        for index, player in enumerate(team['players']):
            hero = team['side'] * 10 + index
            player.update(heroId=hero, lane=(1, 4, 6)[index // 2], _accountId=hero,
                          rank=71 + index, heroDamage=6820 + 315 * index + 220 * team['side'])
            history[hero, hero] = {
                'matches': 16 + 3 * index, 'winRate': (42 + 4 * index) / 100,
                'avgHeroDamage': 19286 + 874 * index, 'soulsPerMinute': 1082 + 19 * index,
                'confirmedStats': {'avgHeroDamage': 19286 + 874 * index, 'avgDps': 14 + index, 'kda': 3.5,
                                   'kdaShare': (67 + 3 * index) / 100,
                                   'avgHeroHealing': 1120 + 30 * index, 'avgObjectiveDamage': 3150 + 100 * index},
                'headshotRate': (12 + index) / 100, 'accuracy': (54 - index) / 100,
            }
    return _graphic(stats, history, 'ready', _matchups(stats['teams']), {
        1: {'matches': 22, 'sampleMatches': 21, 'winRate': .409, 'soulsDiff15': 1287},
        4: {'matches': 37, 'sampleMatches': 37, 'winRate': .541, 'soulsDiff15': -575},
        6: {'matches': 34, 'sampleMatches': 31, 'winRate': .706, 'soulsDiff15': -278},
    })
