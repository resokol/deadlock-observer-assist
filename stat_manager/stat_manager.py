"""Collect Panorama or SourceTV snapshots and optionally export a table."""

import argparse
import csv
import gzip
import json
import re
import sys
from ipaddress import IPv4Address, IPv4Network
from math import isfinite
from copy import deepcopy
from dataclasses import dataclass, field
from typing import Callable
from pathlib import Path, PureWindowsPath
from queue import Empty, SimpleQueue
from threading import Event, Thread
from time import monotonic
from urllib.parse import parse_qs, quote, urlencode, urlsplit, urlunsplit
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener, urlopen

from observer_assist.json_transport import COMPACT_MEDIA, unpack_shared_logos

if __package__:
    from .source_tv import match_snapshot, read_records, validate_match_id
    from .snapshot_archive import append_snapshot, recent_snapshots, compress_segment
else:
    from source_tv import match_snapshot, read_records, validate_match_id
    from snapshot_archive import append_snapshot, recent_snapshots, compress_segment


COLUMNS = ('hero', 'name', 'souls', 'kills', 'deaths', 'assists',
           'heroDamage', 'objectiveDamage', 'healing')
KDA = ('kills', 'deaths', 'assists')
DAMAGE_AND_HEALING = COLUMNS[-3:]
PLAYER_HEADERS = ('Команда', 'Ник', 'Герой', 'Души', 'K', 'D', 'A', 'Урон', 'Объекты', 'Лечение')
PANORAMA_ROUTES = {'match': '/api/v1/stats', 'heroes': '/api/v1/hero-stats', 'recap': '/api/v1/fight-recap',
                   'pov': '/api/v1/pov/match', 'hud': '/api/v1/stats/all', 'overlays': '/api/v1/overlays'}


def panorama_endpoints(url):
    source = urlsplit(url)
    if source.scheme not in ('http', 'https') or not source.hostname:
        raise ValueError('Вставьте URL JSON из HUD Manager.')
    routes = {kind: urlunsplit(source._replace(path=path, fragment='')) for kind, path in PANORAMA_ROUTES.items()}
    if source.path.rstrip('/') not in ('', *PANORAMA_ROUTES.values()):
        routes['match'] = url
    if source.hostname in ('localhost', '127.0.0.1') and source.port == 53557:
        routes['panorama'] = urlunsplit(source._replace(path='/doa-telemetry', fragment=''))
    return routes


TOURNAMENT_SYNC_ROUTE = '/api/v1/tournament-sync'
# Bound the optional network import; the full archive remains on disk.
MAX_TOURNAMENT_SYNC_BYTES = 32 * 1024 * 1024
_SYNC_NETWORKS = tuple(map(IPv4Network, ('10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16')))


def tournament_sync_endpoint(url):
    """Construct one companion endpoint from the operator-selected HUD source only."""
    try:
        source = urlsplit(url)
        if source.scheme not in ('http', 'https') or not source.hostname or source.username is not None or source.password is not None:
            return None
        # The HUD shares direct loopback/private IPv4 URLs; no DNS resolution or
        # alternative hosts are introduced by tournament synchronization.
        local = source.hostname in ('localhost', '127.0.0.1')
        if not local:
            address = IPv4Address(source.hostname)
            if not any(address in network for network in _SYNC_NETWORKS):
                return None
        if source.port is None:
            return None
        keys = parse_qs(source.query, keep_blank_values=True).get('token', [])
        if len(keys) > 1 or keys and (not keys[0] or not keys[0].isascii()) or not local and not keys:
            return None
        query = urlencode({'token': keys[0]}) if keys else ''
        return urlunsplit(source._replace(path=TOURNAMENT_SYNC_ROUTE, query=query, fragment=''))
    except (ValueError, TypeError):
        return None


def validate_tournament_sync(document):
    """Network import accepts only the confirmed tournament scope of Gold JSON."""
    if (not isinstance(document, dict) or set(document) != {'schema', 'version', 'kind', 'current', 'history', 'tournaments', 'rows'}
            or document['schema'] != 'deadlock-hud-export' or type(document['version']) is not int
            or document['version'] != 1 or document['kind'] != 'all'
            or document['current'] is not None or document['history'] != []
            or not isinstance(document['tournaments'], list) or len(document['tournaments']) > 1
            or not isinstance(document['rows'], list)):
        raise ValueError('Некорректный пакет синхронизации турнира.')
    tournaments, rows = document['tournaments'], document['rows']
    if not tournaments and rows:
        raise ValueError('Некорректный пакет синхронизации турнира.')
    if tournaments:
        tournament = tournaments[0]
        if (not isinstance(tournament, dict) or not isinstance(tournament.get('id'), str)
                or not isinstance(tournament.get('teams'), list) or not isinstance(tournament.get('matches'), list)
                or any(not isinstance(row, dict) or row.get('scope') not in ('roster', 'confirmed')
                       or row.get('tournament_id') != tournament['id'] for row in rows)):
            raise ValueError('Некорректный пакет синхронизации турнира.')
    if any(row.get('record_type') in ('current_snapshot', 'archived_snapshot') for row in rows):
        raise ValueError('Некорректный пакет синхронизации турнира.')
    from observer_assist.tournament_live_context import read_context
    read_context(document)
    return document


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def get_tournament_sync(url):
    # Never forward an authenticated LAN link through a redirect or proxy.
    request = Request(url, headers={'Accept': 'application/json'})
    opener = build_opener(ProxyHandler({}), _NoRedirect())
    with opener.open(request, timeout=3) as response:
        raw = response.read(MAX_TOURNAMENT_SYNC_BYTES + 1)
    if len(raw) > MAX_TOURNAMENT_SYNC_BYTES:
        raise ValueError('Слишком большой пакет синхронизации турнира.')
    return validate_tournament_sync(json.loads(raw))


def poll_tournament_sync(url, receive, stopped):
    while not stopped.is_set():
        try:
            receive(get_tournament_sync(url))
        except (OSError, ValueError) as error:
            receive(error)
        stopped.wait(3)


FINAL_MATCHES_ROUTE = '/api/v1/final-matches'
INTERMEDIATE_MATCHES_ROUTE = '/api/v1/intermediate-matches'
MAX_FINAL_MATCH_PAGE_BYTES = 8 * 1024 * 1024


def final_matches_endpoint(url):
    endpoint = tournament_sync_endpoint(url)
    return urlunsplit(urlsplit(endpoint)._replace(path=FINAL_MATCHES_ROUTE)) if endpoint else None


def validate_final_matches_page(page, after, *, intermediate=False):
    if (not isinstance(page, dict) or type(page.get('version')) is not int or page['version'] != 1 or
            not isinstance(page.get('archiveId'), str) or not re.fullmatch(r'[0-9a-f]{32}', page['archiveId']) or
            type(page.get('nextCursor')) is not int or not isinstance(page.get('records'), list) or
            len(page['records']) > 16):
        raise ValueError('Некорректный пакет финальных матчей.')
    cursor = after
    for record in page['records']:
        if not isinstance(record, dict):
            raise ValueError('Некорректная запись финального матча.')
        revision, stamp, snapshot = record.get('revision'), record.get('observedAt'), record.get('snapshot')
        if (type(revision) is not int or not cursor < revision < 10**18 or
                type(stamp) not in (int, float) or not isfinite(stamp) or not 0 < stamp < 253402300799 or
                not isinstance(snapshot, dict) or
                (snapshot.get('matchEnded') is not False or snapshot.get('final') is not False or
                 snapshot.get('winningSide') is not None if intermediate else
                 snapshot.get('matchEnded') is not True or snapshot.get('final') is not True) or
                not isinstance(snapshot.get('matchId'), str) or
                not re.fullmatch(r'[1-9][0-9]{0,19}', snapshot['matchId']) or
                snapshot.get('winningSide') is not None and
                (type(snapshot['winningSide']) is not int or snapshot['winningSide'] not in (2, 3)) or
                not isinstance(snapshot.get('teams'), list) or len(snapshot['teams']) > 2):
            raise ValueError('Некорректная запись финального матча.')
        sides = set()
        for team in snapshot['teams']:
            if (not isinstance(team, dict) or type(team.get('side')) is not int or
                    team['side'] not in (2, 3) or team['side'] in sides or
                    not isinstance(team.get('players'), list) or len(team['players']) > 6 or
                    any(p is not None and (not isinstance(p, dict) or not isinstance(p.get('name'), str))
                        for p in team['players'])):
                raise ValueError('Некорректный состав финального матча.')
            sides.add(team['side'])
        if intermediate and not any(p and p['name'] for t in snapshot['teams'] for p in t['players']):
            raise ValueError('Пустой промежуточный результат.')
        cursor = revision
    if page['nextCursor'] != cursor:
        raise ValueError('Некорректный курсор финальных матчей.')
    return page


def get_final_matches_page(url, after=0, *, intermediate=False):
    source = urlsplit(url)
    query = parse_qs(source.query)
    query['after'] = [str(after)]
    request = Request(urlunsplit(source._replace(query=urlencode(query, doseq=True))),
                      headers={'Accept': 'application/json'})
    opener = build_opener(ProxyHandler({}), _NoRedirect())
    with opener.open(request, timeout=3) as response:
        raw = response.read(MAX_FINAL_MATCH_PAGE_BYTES + 1)
    if len(raw) > MAX_FINAL_MATCH_PAGE_BYTES:
        raise ValueError('Слишком большой пакет финальных матчей.')
    return validate_final_matches_page(json.loads(raw), after, intermediate=intermediate)


def poll_final_matches(url, sink, stopped, *, get_page=None):
    # A fresh connection starts at zero: the local archive is idempotent, so
    # restart/reconnect also collects matches completed while DSM was offline.
    cursor = 0
    archive_id = None
    while not stopped.is_set():
        try:
            page = (get_page or get_final_matches_page)(url, cursor)
            if stopped.is_set():
                return
            if archive_id is not None and archive_id != page['archiveId']:
                # The HUD archive was recreated. Fetch its changes from zero,
                # even if the new archive has already surpassed our old cursor.
                cursor, archive_id = 0, page['archiveId']
                continue
            archive_id = page['archiveId']
            if page['records']:
                sink(page['records'])
                cursor = page['nextCursor']
                continue
        except (OSError, ValueError):
            # Old HUD versions may not implement the endpoint. Do not disturb
            # live collection; retry without moving the durable cursor.
            pass
        stopped.wait(3)


def intermediate_matches_endpoint(url):
    endpoint = tournament_sync_endpoint(url)
    return urlunsplit(urlsplit(endpoint)._replace(path=INTERMEDIATE_MATCHES_ROUTE)) if endpoint else None


def get_intermediate_matches_page(url, after=0):
    return get_final_matches_page(url, after, intermediate=True)


def validate_intermediate_matches_page(page, after):
    return validate_final_matches_page(page, after, intermediate=True)


def poll_intermediate_matches(url, sink, stopped):
    return poll_final_matches(url, sink, stopped, get_page=get_intermediate_matches_page)


def number(value):
    match = re.fullmatch(r'(\d+(?:[.,]\d+)?)\s*([kK]?)', str(value).strip())
    if match:
        return float(match[1].replace(',', '.')) * (1000 if match[2] else 1)
    return None


def player_account(player):
    accounts = set()
    for key in ('accountId', '_accountId'):
        value = player.get(key)
        if value is None or value == '' or type(value) in (int, str) and str(value) == '0':
            continue
        if not re.fullmatch(r'[0-9]{1,20}', str(value)):
            return None
        account = int(value)
        if account >= 76561197960265728:
            account -= 76561197960265728
        if not 0 < account <= 0xffffffff:
            return None
        accounts.add(account)
    return next(iter(accounts)) if len(accounts) == 1 else None


def player_match_score(player, candidate):
    """Prefer a confirmed account, then a matching nickname and hero."""
    account, other_account = player_account(player), player_account(candidate)
    if account is not None and other_account is not None:
        return 3 if account == other_account else 0
    name, other_name = player.get('name'), candidate.get('name')
    if (not isinstance(name, str) or not name or not isinstance(other_name, str) or
            name.casefold() != other_name.casefold()):
        return 0
    hero, other_hero = player.get('heroId'), candidate.get('heroId')
    if hero is not None and other_hero is not None:
        return 2 if str(hero) == str(other_hero) else 0
    # A native packet may contain the known hero label but lose the
    # SourceTV numeric ID. Do not carry account identity to a different
    # hero merely because another player shares the same nickname.
    label, other_label = player.get('hero'), candidate.get('hero')
    if isinstance(label, str) and label.strip() and isinstance(other_label, str) and other_label.strip():
        return 2 if label.strip().casefold() == other_label.strip().casefold() else 0
    return 1


def matching_player_slot(player, candidates):
    scores = {index: player_match_score(player, candidate) for index, candidate in candidates.items()}
    highest = max(scores.values(), default=0)
    if not highest:
        return None
    matches = [index for index, score in scores.items() if score == highest]
    return matches[0] if len(matches) == 1 else None


def roster_assignments(slots, roster, *, supplement):
    """Reserve returning players' slots before assigning any new arrivals."""
    incoming = {index: player for index, player in enumerate(roster[:6])
                if isinstance(player, dict) and isinstance(player.get('name'), str) and player['name']}
    available = dict(slots)
    unassigned = dict(incoming)
    reserved = {}
    priorities = {index: max((player_match_score(player, current) for current in slots.values()), default=0)
                  for index, player in incoming.items()}
    for index in sorted(incoming, key=priorities.get, reverse=True):
        position = matching_player_slot(incoming[index], available)
        if position is not None and matching_player_slot(available[position], unassigned) == index:
            reserved[index] = position, available.pop(position)
            del unassigned[index]
    # Compact frames omit known players without identifying which positions
    # are vacant. Only a full roster can replace an unconfirmed occupant.
    occupied = {position for position, _ in reserved.values()} if len(incoming) == 6 else slots.keys()
    vacant = set(range(6)) - occupied
    for index, player in incoming.items():
        if index in reserved:
            position, current = reserved[index]
        elif not supplement and vacant and not priorities[index]:
            position = index if index in vacant else min(vacant, key=lambda slot: (slot in slots, slot))
            vacant.remove(position)
            current = {}
        else:
            continue
        yield position, player, current


from observer_assist.match_lifecycle import VERIFIED_END, BOUND_END, OFFICIAL_END, bound_final, resumes_legacy_final

@dataclass
class MatchState:
    match_id: str | None = None
    players: dict = field(default_factory=dict)
    final: bool = False
    winner: int | None = None
    final_evidence: str | None = None
    final_binding: str | None = None
    requires_bound_end: bool = False
    legacy_reopened: bool = False

    clock: int | None = None
    sampled_at: int | None = None
    retired_match_ids: set[str] = field(default_factory=set, init=False, repr=False)

    load_saved_kda: Callable | None = field(default=None, repr=False, compare=False)
    _saved_kda: tuple = field(default=(), init=False, repr=False, compare=False)

    @staticmethod
    def observation_seconds(snapshot):
        clock = re.fullmatch(r'(\d+):([0-5]\d)', str(snapshot.get('gameClock')))
        return int(clock[1])*60+int(clock[2]) if clock else None

    def older_same_match(self, snapshot):
        """A rejoined spectator can see an earlier scoreboard for this ID."""
        match_id=str(snapshot['matchId']) if snapshot.get('matchId') else None
        if not match_id or match_id!=self.match_id:
            return False
        seconds=self.observation_seconds(snapshot)
        stamp=snapshot.get('sampledAt')
        return ((seconds is not None and self.clock is not None and seconds<self.clock) or
                (type(stamp) is int and self.sampled_at is not None and stamp<self.sampled_at))

    def _finish(self, snapshot):
        stronger=bound_final(snapshot) and self.final_binding not in (BOUND_END,OFFICIAL_END)
        self.final=True
        if snapshot.get('finalEvidence')==VERIFIED_END:
            self.final_evidence=VERIFIED_END
        if stronger:
            self.final_binding=snapshot['matchBinding']
            self.winner=None  # discard a previously mis-bound native winner
        winner=snapshot.get('winningSide')
        if self.winner is None and type(winner) is int and winner in (2,3):
            self.winner=winner
        if bound_final(snapshot):
            terminal=self.observation_seconds({'gameClock':snapshot.get('terminalGameClock')})
            if terminal is not None:
                self.clock=terminal

    def update(self, snapshot, *, supplement=False, allow_new_final=False):
        """Merge a current frame and report whether it was accepted."""
        match_id = str(snapshot['matchId']) if snapshot.get('matchId') else None
        teams = snapshot.get('teams') or []
        native_final = bool(match_id and snapshot.get('matchEnded') is True)
        final = snapshot.get('final') is True or native_final
        seconds = self.observation_seconds(snapshot)
        stamp = snapshot.get('sampledAt')
        has_players = any(team.get('players') for team in teams)
        changed_id = bool(match_id and self.match_id and match_id != self.match_id)
        reopened = self.final and resumes_legacy_final({
            'matchId':self.match_id,'final':self.final,'winningSide':self.winner,
            'durationSeconds':self.clock,'sampledAt':self.sampled_at,'finalEvidence':self.final_evidence,
            'matchBinding':self.final_binding},snapshot)
        if (not reopened and self.final and self.clock is None and self.winner is None and
                self.final_evidence is None and match_id==self.match_id and
                snapshot.get('nativeMatchLive') is True and snapshot.get('matchEnded') is False and
                type(stamp) is int and (self.sampled_at is None or stamp>self.sampled_at)):
            # Presentation can show verified current play even if the old
            # durable legacy final has no duration. DSM keeps that record
            # protected until the operator explicitly resumes saving.
            reopened=True
        if reopened:
            self.requires_bound_end=self.final_evidence==VERIFIED_END or self.winner is not None
            self.final=False
            self.winner=None
            self.final_evidence=self.final_binding=None
            self.legacy_reopened=True
        if (self.legacy_reopened and match_id==self.match_id and final and
                (snapshot.get('finalEvidence')!=VERIFIED_END or self.requires_bound_end and not bound_final(snapshot))):
            return False
        if self.match_id and match_id is None:
            # A disconnect/unidentified packet does not prove a new match or
            # final result. It can only enrich already corroborated identities.
            if final:
                return False
            if has_players:
                if self.final or (seconds is not None and self.clock is not None and seconds<self.clock):
                    return False
                supplement=True
        if supplement:
            if not self.players or match_id not in (None, self.match_id):
                return False
        else:
            if match_id in self.retired_match_ids:
                return False
            comparable_stamp = type(stamp) is int and self.sampled_at is not None
            older_stamp = comparable_stamp and stamp < self.sampled_at
            older_clock = (match_id and match_id==self.match_id and seconds is not None and
                           self.clock is not None and seconds<self.clock and (has_players or final))
            if older_stamp or older_clock:
                # The native, verified end marker can arrive with a reset/
                # held clock on the MVP screen. Freeze all earlier metrics.
                if native_final and match_id==self.match_id:
                    self._finish(snapshot)
                    return True
                return False
            if changed_id and final and not allow_new_final and not (comparable_stamp and stamp > self.sampled_at):
                return False

        # Only legacy, unidentified streams may signal a restart by clock.
        # Once a concrete Match ID is known, only another concrete ID starts
        # a new game; a rewind/disconnect cannot erase the current record.
        restarted = (not supplement and not final and has_players and not match_id and
                     not self.match_id and seconds is not None and self.clock is not None and self.clock-seconds>=15)
        if self.final and not final and not (restarted or changed_id):
            return False
        if changed_id:
            self.retired_match_ids.add(self.match_id)
        if restarted or changed_id:
            self.players = {}
            self.final = False
            self.winner = None
            self.final_evidence = None
            self.final_binding = None
            self.requires_bound_end = False
            self.legacy_reopened = False
            self.match_id = None
            self.clock = None
        if not supplement:
            if match_id:
                if self.load_saved_kda and self.match_id != match_id:
                    self._saved_kda = self.load_saved_kda(match_id) if not final else ()
                self.match_id = match_id
            if seconds is not None and (has_players or final):
                self.clock = seconds
            if type(stamp) is int and (has_players or final):
                self.sampled_at = stamp
        if not final and not has_players:
            return not supplement
        for team in teams:
            side = team['side']
            if side not in (2, 3):
                continue
            slots = self.players.setdefault(side, {})
            for index, incoming, current in roster_assignments(slots, team.get('players') or [], supplement=supplement or (final and len(slots) >= 6)):
                updates = {key: value for key, value in incoming.items()
                           if value is not None and value != '' and not
                           (key in ('accountId','_accountId') and type(value) in (str,int) and str(value)=='0')}
                if 'healing' not in updates and 'heroHealing' in updates:
                    updates['healing'] = updates['heroHealing']
                if all(number(updates.get(key)) == 0 for key in KDA):
                    if any((number(current.get(key)) or 0) > 0 for key in KDA):
                        for key in KDA:
                            updates.pop(key)
                peak = [v for v in (current.get('bestKillStreakObserved'), updates.get('bestKillStreakObserved'))
                        if type(v) is int and 0 <= v <= 1000]
                if peak:
                    updates['bestKillStreakObserved'] = max(peak)
                slots[index] = {**current, **updates}
        if self._saved_kda and not final and seconds is not None:
            saved_clock, teams = self._saved_kda
            if seconds >= saved_clock:
                for side, roster in teams.items():
                    slots = self.players.get(side, {})
                    for slot, saved, current in roster_assignments(slots, roster, supplement=True):
                        reset = all(number(current.get(k)) == 0 for k in KDA)
                        missing = {k: saved[k] for k in KDA if k in saved and
                                   (current.get(k) is None or reset)}
                        if missing:
                            slots[slot] = {**current, **missing}
                if sum(len(slots) for slots in self.players.values()) == 12:
                    self._saved_kda = ()
        if final and not supplement:
            self._finish(snapshot)
        return True

    def supplement_hud(self, bundle):
        """Fill absent per-player measurements from the same HUD and game clock."""
        mid = self.match_id
        if not mid or self.clock is None or self.final or str(bundle.get('matchId')) != mid:
            return False
        changed = False
        supplied = set()
        primary = bundle.get('match')
        bound = isinstance(primary, dict) and str(primary.get('matchId') or '') == mid
        for key in ('match', 'telemetry', 'heroes'):
            frame = bundle.get(key)
            if not isinstance(frame, dict) or frame.get('preview') or frame.get('terminalUnverified'):
                continue
            frame_mid = frame.get('matchId') or (mid if bound else None)
            if str(frame_mid or '') != mid:
                continue
            seconds = self.observation_seconds(frame)
            if seconds is None or not 0 <= self.clock - seconds <= 2:
                continue
            for team in frame.get('teams') or []:
                if not isinstance(team, dict) or not isinstance(team.get('players'), list):
                    continue
                slots = self.players.get(team.get('side'), {})
                for slot, sample, current in roster_assignments(slots, team['players'], supplement=True):
                    updates = {}
                    position = (team['side'], slot)
                    zero_kda = all(number(sample.get(k)) == 0 for k in KDA)
                    for field in (*KDA, 'heroDamage', 'objectiveDamage', 'healing'):
                        value = sample.get(field)
                        if field == 'healing' and value is None:
                            value = sample.get('heroHealing')
                        previous = number(current.get(field))
                        if type(value) is not int or value < 0 or (position, field) in supplied:
                            continue
                        if field not in KDA or not zero_kda:
                            supplied.add((position, field))
                        if previous is None or value > previous:
                            updates[field] = value
                            if field == 'healing':
                                updates['heroHealing'] = value
                    items = sample.get('ownedItemIds', sample.get('ownedItems'))
                    if (seconds == self.clock and isinstance(items, list) and len(items) <= 128
                            and all(type(item) is int and item > 0 for item in items)
                            and (position, 'items') not in supplied):
                        supplied.add((position, 'items'))
                        if current.get('ownedItemIds', current.get('ownedItems')) != items:
                            updates['ownedItemIds'] = list(items)
                    if updates:
                        slots[slot] = {**current, **updates}
                        changed = True
        return changed

    def mvp(self):
        sides = (self.winner,) if self.final and self.winner else (2, 3)
        candidates = [(side, player) for side in sides
                      for player in self.players.get(side, {}).values()]
        candidates = [(side, player) for side, player in candidates
                      if all(number(player.get(key)) is not None for key in KDA)]
        if not candidates:
            return None
        metrics = []
        for _, player in candidates:
            kills, deaths, assists = (number(player[key]) for key in KDA)
            metrics.append([(kills + assists) / max(1, deaths),
                            *(number(player.get(key)) for key in DAMAGE_AND_HEALING)])
        columns = list(zip(*metrics))
        comparable = {index: max(column) for index, column in enumerate(columns)
                      if None not in column and max(column) > 0}
        if not comparable:
            return None
        scores = [sum(row[index] / maximum for index, maximum in comparable.items())
                  for row in metrics]
        return candidates[max(range(len(candidates)), key=scores.__getitem__)]

    def player_data(self):
        return [(side, player) for side in (2, 3) for player in self.players.get(side, {}).values()]

    def player_slots(self):
        return [(side, index, player) for side in (2, 3) for index, player in self.players.get(side, {}).items()]

    def player_rows(self):
        return [('Amber' if side == 2 else 'Sapphire', player['name'], player.get('hero') or
                 (f"ID {player['heroId']}" if player.get('heroId') is not None else ''),
                 *(player.get(key, '') for key in COLUMNS[2:]))
                for side, player in self.player_data()]


class BroadcastTemplate:
    def __init__(self, path, hidden_side):
        self.path = path
        self.hidden_side = hidden_side
        with path.open(encoding='utf-8-sig', newline='') as source:
            self.rows = list(csv.reader(source))
        if (len(self.rows) < 30 or any(len(row) != 25 for row in self.rows[:30]) or
                [self.rows[i][0] for i in (0, 12, 23)] != ['HIDDEN KING', 'ARCH MOTHER', 'MVP']):
            raise ValueError('Нужен CSV в формате RIODEADLOCK2 - MVP.')

    def render(self, state):
        rows = deepcopy(self.rows)
        for header, result_row in ((0, 8), (12, 19)):
            for column in (0, 13):
                side = self.hidden_side if rows[header][column] == 'HIDDEN KING' else 5 - self.hidden_side
                for index in range(6):
                    row = rows[header + index + 1]
                    player = state.players.get(side, {}).get(index, {})
                    row[column + 2:column + 11] = [str(player.get(key, '')) for key in COLUMNS]
                    row[column + 11] = self.image(row[column + 11], player.get('hero'))
                if state.final and state.winner:
                    rows[result_row][column] = 'WIN' if side == state.winner else 'LOSE'
        selection = state.mvp()
        side, mvp = selection if selection else (None, {})
        column = 0 if side == self.hidden_side else 13
        team = self.rows[1][column] if selection else ''
        rows[25][0] = team
        rows[25][2:7] = [str(mvp.get(key, '')) for key in ('hero', 'name', 'kills', 'deaths', 'assists')]
        for index in (27, 28):
            rows[index][0] = self.image(rows[index][0], team)
            rows[index][2] = self.image(rows[index][2], mvp.get('hero'))
        rows[29][0] = self.rows[6][column] if mvp else ''
        return rows

    @staticmethod
    def image(example, name):
        if not example or not name:
            return ''
        path = PureWindowsPath(example)
        if path.stem.casefold().replace('_', ' ') == name.casefold().replace('_', ' '):
            return example
        if any(character in name for character in '/\\:*?"<>|'):
            return ''
        return str(path.with_name(name.replace(' ', '_') + path.suffix))


def write_csv(path, rows):
    if __package__:
        from .export_profiles import csv_text
    else:
        from export_profiles import csv_text
    rows = iter(rows)
    headers = next(rows, None)
    data = csv_text(headers, rows).encode('utf-8') if headers is not None else b''
    with path.open('ab'):
        pass
    with path.open('r+b') as target:
        target.write(data)
        target.truncate()


def sheets_writer(link, tab, credentials_path):
    from google.auth.transport.requests import AuthorizedSession
    from google.oauth2.service_account import Credentials

    match = re.fullmatch(r'https://docs\.google\.com/spreadsheets/d/([\w-]+)(?:[/?#].*)?', link)
    if not match:
        raise ValueError('Укажите ссылку Google Sheets.')
    credentials = Credentials.from_service_account_file(
        credentials_path, scopes=['https://www.googleapis.com/auth/spreadsheets'])
    session = AuthorizedSession(credentials)
    sheet_range = "'" + tab.replace("'", "''") + "'!A1"
    url = f'https://sheets.googleapis.com/v4/spreadsheets/{match[1]}/values/{quote(sheet_range, safe="")}'

    def write(rows):
        response = session.put(url, params={'valueInputOption': 'RAW'}, json={'values': rows}, timeout=10)
        response.raise_for_status()

    return write


def get_json(url):
    request = Request(url, headers={'Accept-Encoding':'gzip', 'Accept':COMPACT_MEDIA+', application/json'})
    with urlopen(request, timeout=4) as response:
        if response.headers.get('Content-Encoding') == 'gzip':
            with gzip.GzipFile(fileobj=response) as decoded:
                return unpack_shared_logos(json.load(decoded))
        return unpack_shared_logos(json.load(response))


def match_events(url, receive, stopped):
    source = urlsplit(url)
    event_url = urlunsplit(source._replace(path=source.path.rstrip('/') + '/events'))
    request = Request(event_url, headers={'Accept': 'text/event-stream'})
    while not stopped.is_set():
        try:
            with urlopen(request, timeout=7) as response:
                if response.headers.get_content_type() != 'text/event-stream':
                    return
                for line in response:
                    if stopped.is_set():
                        return
                    if line.startswith(b'data:'):
                        snapshot = json.loads(line[5:])
                        if isinstance(snapshot, dict):
                            receive(snapshot)
        except (OSError, ValueError):
            pass
        stopped.wait(2)


def poll_endpoint(url, receive, stopped, *, skip=lambda: False):
    while not stopped.is_set():
        if not skip():
            try:
                receive(get_json(url))
            except (OSError, ValueError) as error:
                receive(error)
        stopped.wait(2)


def follow_source_tv(match_id, receive, stopped, *, retry_delay=3):
    """Retry a broken decoder for the same ID, never infer an outcome from EOF."""
    while not stopped.is_set():
        failed = False
        def relay(record):
            nonlocal failed
            if record.get('type')=='error':
                failed=True
            elif record.get('type')=='end':
                failed=False
            receive(record)
        read_records(match_id, relay, stopped)
        if not failed or stopped.wait(retry_delay):
            return


@dataclass
class ExportTable:
    rows: list
    has_prediction: bool = field(default=False, compare=False)


def export_updates(updates, write, stopped, report, *, interval, missing=lambda: False):
    published = None
    pending = None
    next_attempt = 0
    while not stopped.is_set():
        try:
            pending = updates.get(timeout=0.15)
            while not updates.empty():
                pending = updates.get_nowait()
        except Empty:
            pass
        if stopped.is_set() or pending is None or monotonic() < next_attempt:
            continue
        if pending == published and not missing():
            continue
        next_attempt = monotonic() + interval
        try:
            write(pending)
        except Exception as error:
            report(f'Ошибка записи: {type(error).__name__}')
            next_attempt = monotonic() + 2
        else:
            published = pending
            report('Таблица обновлена')


def main():
    parser = argparse.ArgumentParser(description='Stat Manager для Deadlock')
    inputs = parser.add_mutually_exclusive_group(required=True)
    inputs.add_argument('--source', help='URL JSON матча из HUD Manager')
    inputs.add_argument('--match-id', help='Match ID для SourceTV')
    parser.add_argument('--template', type=Path)
    parser.add_argument('--archive', type=Path, default=Path('stat-manager.jsonl'))
    parser.add_argument('--hidden-king-side', type=int, choices=(2, 3), default=3)
    destination = parser.add_mutually_exclusive_group()
    destination.add_argument('--csv', type=Path)
    destination.add_argument('--sheet')
    parser.add_argument('--tab')
    parser.add_argument('--credentials', type=Path)
    args = parser.parse_args()
    try:
        run(args)
    except (OSError, ValueError, ImportError) as error:
        parser.error(str(error))


def run(args, *, stop=None, observe=None):
    """Collect snapshots and write the active profile. The optional provider returns an ExportProfile.

    With a provider, the observer also receives player_slots as (match_id, triples),
    where each triple contains the side, zero-based team slot and player dict.
    """
    if __package__:
        from .export_profiles import DEFAULT_PROFILE, ExportProfile, render_export
        from .table_layout import valid_column_keys
        from .win_probability import win_probability
    else:
        from export_profiles import DEFAULT_PROFILE, ExportProfile, render_export
        from table_layout import valid_column_keys
        from win_probability import win_probability

    def report(message):
        if observe:
            observe('status', message)
        else:
            print(message, file=sys.stderr)

    paths = [path.resolve() for path in (args.template, args.archive, args.csv) if path]
    if len(paths) != len(set(paths)):
        raise ValueError('Для шаблона, архива и CSV укажите разные файлы.')
    if args.sheet and not (args.tab and args.credentials):
        raise ValueError('Для Google Sheets укажите вкладку и файл сервисного аккаунта.')
    template = BroadcastTemplate(args.template, args.hidden_king_side) if args.template and (args.csv or args.sheet) else None
    write = None
    if args.sheet:
        try:
            write = sheets_writer(args.sheet, args.tab, args.credentials)
        except ImportError:
            raise ImportError('Установите зависимости Google Sheets: pip install ".[sheets]"')
    elif args.csv:
        write = lambda rows: write_csv(args.csv, rows)
    match_id = getattr(args, 'match_id', None)
    if match_id:
        match_id = validate_match_id(match_id)
    endpoints = {} if match_id else panorama_endpoints(args.source)
    state = MatchState(load_saved_kda=getattr(args, 'load_saved_kda', None))
    selected_columns = getattr(args, 'player_columns', getattr(args, 'selected_columns', None))
    if isinstance(selected_columns, tuple):
        selected_columns = list(selected_columns)
    selected_columns = valid_column_keys(selected_columns)
    default_profile = DEFAULT_PROFILE
    if template is None and selected_columns is not None:
        default_profile = ExportProfile(DEFAULT_PROFILE.identifier, DEFAULT_PROFILE.name, selected_columns)
    profile_provider = getattr(args, 'profile_provider', None)
    snapshots = {}

    def update_prediction(frame, *, notify=True):
        if frame is None and state.final and state.winner is not None:
            return
        prediction = win_probability(frame)
        if prediction != snapshots.get('prediction'):
            snapshots['prediction'] = prediction
            if notify and observe:
                observe('prediction', prediction)
            return prediction

    def profile_table(profile, slots, players):
        headers, rows = render_export(snapshots, profile, slots, state.match_id, players)
        return ExportTable([headers, *rows], any(key.startswith('global:prediction:') for key in profile.columns or ()))

    published = None

    def publish(table):
        nonlocal published
        write(table.rows)
        published = table

    previous = recent_snapshots(args.archive)
    compression = None
    incoming = SimpleQueue()
    updates = SimpleQueue()
    stopped = Event()
    last_stream = float('-inf')
    last_saved = {}
    match_problem = False
    tournament_status = None
    tournament_document = None

    def receive_tournament(snapshot):
        nonlocal tournament_status, tournament_document
        if isinstance(snapshot, Exception):
            tournament_document = None
            status = ('HUD не поддерживает синхронизацию турнира. Обновите HUD Manager.'
                      if isinstance(snapshot, HTTPError) and snapshot.code == 404 else
                      'HUD отклонил синхронизацию турнира. Проверьте URL и ключ.'
                      if isinstance(snapshot, HTTPError) and snapshot.code == 403 else
                      'Некорректный пакет синхронизации турнира.' if isinstance(snapshot, ValueError) else
                      'Синхронизация турнира временно недоступна.')
        else:
            try:
                snapshot = validate_tournament_sync(snapshot)
            except ValueError:
                tournament_document = None
                status = 'Некорректный пакет синхронизации турнира.'
            else:
                status = 'Турнир HUD подключён.' if snapshot['tournaments'] else 'На HUD не выбран турнир.'
                if snapshot['tournaments'] and snapshot != tournament_document:
                    # A document is deduplicated only after durable import
                    # succeeds. An unchanged failed package must be retried.
                    if observe('tournament_sync', snapshot) is not False:
                        tournament_document = snapshot
                elif not snapshot['tournaments']:
                    tournament_document = None
        if status != tournament_status:
            observe('tournament_sync_status', status)
            tournament_status = status

    def from_stream(snapshot):
        nonlocal last_stream
        last_stream = monotonic()
        incoming.put(('match', snapshot))

    def receive(kind, snapshot):
        nonlocal compression
        nonlocal match_problem
        if kind == 'tournament_sync':
            # Do not include tournament contents in outgoing live exports,
            # match state, or the ordinary observation JSONL.
            if observe:
                receive_tournament(snapshot)
            return
        if isinstance(snapshot, Exception):
            if kind == 'match':
                update_prediction(None)
                hint = ('Включите LAN-доступ в HUD Manager и скопируйте URL JSON матча.'
                        if not isinstance(snapshot, HTTPError) or snapshot.code != 403 else
                        'Скопируйте свежий URL JSON матча из HUD Manager. Проверьте ключ и локальную сеть.')
                code = f'HTTP {snapshot.code}' if isinstance(snapshot, HTTPError) else 'нет ответа'
                message = f'Источник матча недоступен ({code}). {hint}'
                if observe:
                    observe('source_error', message)
                    match_problem = True
                else:
                    report(message)
            return
        if kind == 'source_tv_status':
            update_prediction(None)
            if observe:
                observe('source_error', snapshot)
                match_problem = True
            else:
                report(snapshot)
            return
        raw_snapshot = snapshot
        stale_native_end = (kind=='match' and isinstance(snapshot,dict) and
                            snapshot.get('matchEnded') is True and state.older_same_match(snapshot))
        rejected_match = kind == 'match' and (not isinstance(snapshot, dict) or not state.update(snapshot))
        if stale_native_end and not rejected_match:
            # The raw marker still goes to the JSONL archive below. Export
            # the retained match clock and roster rather than MVP reset data.
            previous_match = snapshots.get('match') or {}
            teams = {}
            for side, slot, player in state.player_slots():
                teams.setdefault(side, [None]*6)[slot] = player
            metadata = {team['side']:team for team in previous_match.get('teams',[])
                        if isinstance(team,dict) and team.get('side') in (2,3)}
            snapshot = {**previous_match, **snapshot,
                        'gameClock': f'{state.clock//60:02d}:{state.clock%60:02d}' if state.clock is not None else None,
                        'sampledAt': state.sampled_at, 'final':True,'winningSide':state.winner,
                        'teams':[{**metadata.get(side,{}),'side':side,'players':players}
                                 for side,players in teams.items()]}
        if kind == 'hud' and isinstance(snapshot, dict):
            state.supplement_hud(snapshot)
        if kind == 'heroes' and isinstance(snapshot, dict):
            state.update(snapshot, supplement=True)
        if not rejected_match:
            snapshots[kind] = snapshot
            if kind == 'match':
                if match_problem:
                    observe('source_ready', None)
                    match_problem = False
                update_prediction(snapshot)
            if observe:
                observe(kind, snapshot)
        if kind == 'overlays':
            return  # Same live data in richer overlay shapes; no duplicate JSONL archive.
        if kind == 'hud':
            if 'panorama' not in endpoints and isinstance(snapshot, dict) and 'telemetry' in snapshot:
                snapshots['panorama'] = snapshot['telemetry']
                if observe:
                    observe('panorama', snapshot['telemetry'])
            return  # This snapshot includes the per-source frames already archived below.
        now = monotonic()
        final = isinstance(raw_snapshot, dict) and raw_snapshot.get('final')
        if raw_snapshot != previous.get(kind) and (final or rejected_match or now - last_saved.get(kind, float('-inf')) >= getattr(args, 'archive_interval', 2)):
            limit = getattr(args, 'archive_limit', None)
            rotated = append_snapshot(args.archive, kind, raw_snapshot, max_bytes=limit)
            if (rotated is not None and getattr(args,'archive_compress',False) and limit
                    and rotated.stat().st_size <= 2*limit and (compression is None or not compression.is_alive())):
                # Do not compress the multi-GB legacy archive during a live
                # match, and never block collection on diagnostic compression.
                def compress_closed(path):
                    try:
                        compress_segment(path)
                    except OSError as error:
                        report(f'Archive compression: {type(error).__name__}')
                compression=Thread(target=compress_closed,args=(rotated,),daemon=True)
                compression.start()
            previous[kind], last_saved[kind] = raw_snapshot, now

    def from_source_tv(record):
        kind = record.get('type')
        if kind == 'snapshot':
            incoming.put(('source_tv', record))
            incoming.put(('match', match_snapshot(match_id, record)))
        elif kind == 'sync':
            incoming.put(('source_tv_sync', record))
        elif kind in ('error', 'end'):
            incoming.put(('source_tv_status', record.get('message') or 'Трансляция SourceTV завершена.'))

    sources = []
    if match_id:
        sources.append(Thread(target=follow_source_tv, args=(match_id, from_source_tv, stopped), daemon=True))
    else:
        sources.append(Thread(target=match_events, args=(endpoints['match'], from_stream, stopped), daemon=True))
    for kind, url in endpoints.items():
        skip = (lambda: monotonic() - last_stream < 2) if kind == 'match' else (lambda: False)
        sources.append(Thread(target=poll_endpoint, args=(url, lambda value, kind=kind: incoming.put((kind, value)), stopped),
                              kwargs={'skip': skip}, daemon=True))
    final_sink = getattr(args, 'final_match_sink', None)
    if endpoints and final_sink is not None:
        final_url = final_matches_endpoint(args.source)
        if final_url is not None:
            sources.append(Thread(target=poll_final_matches,
                                  args=(final_url, final_sink, stopped), daemon=True))
    intermediate_sink = getattr(args, 'intermediate_match_sink', None)
    if endpoints and intermediate_sink is not None:
        intermediate_url = intermediate_matches_endpoint(args.source)
        if intermediate_url is not None:
            sources.append(Thread(target=poll_intermediate_matches,
                                  args=(intermediate_url, intermediate_sink, stopped), daemon=True))
    if endpoints and observe and getattr(args, 'tournament_sync', False):
        sync_url = tournament_sync_endpoint(args.source)
        if sync_url is not None:
            sources.append(Thread(target=poll_tournament_sync,
                                  args=(sync_url, lambda value: incoming.put(('tournament_sync', value)), stopped),
                                  daemon=True))
        else:
            observe('tournament_sync_status', 'Для синхронизации турнира используйте локальный URL HUD Manager.')
    writer = None
    if write:
        writer = Thread(target=export_updates, args=(updates, publish, stopped, report),
                        kwargs={'interval': 1.2 if args.sheet else 0,
                                'missing': lambda: args.csv is not None and not args.csv.exists()}, daemon=True)
    displayed = None
    last_player_data = None
    last_player_slots = None
    last_profile = None
    try:
        for source in sources:
            source.start()
        if writer:
            writer.start()
        update_prediction(None)
        while stop is None or not stop.is_set():
            try:
                receive(*incoming.get(timeout=0.15))
                for _ in range(255):
                    receive(*incoming.get_nowait())
            except Empty:
                pass
            profile = (profile_provider() if profile_provider is not None and template is None else None)
            profile = profile or default_profile
            if not state.players and displayed is None and (template is not None or profile == DEFAULT_PROFILE):
                continue
            players = state.player_rows()
            player_data = (state.match_id, state.player_data())
            if observe and player_data != last_player_data:
                observe('player_data', player_data)
                last_player_data = player_data
            slots = state.player_slots()
            player_slots = (state.match_id, slots)
            if observe and profile_provider is not None and player_slots != last_player_slots:
                observe('player_slots', player_slots)
                last_player_slots = player_slots
            if template is not None:
                table = ExportTable(template.render(state))
            else:
                table = profile_table(profile, slots, players)
                last_profile = profile
            rows = table.rows
            status = 'MVP матча' if state.final and state.winner else 'MVP (предварительно)'
            mvp = state.mvp()
            name = mvp[1]['name'] if mvp else ''
            if (rows, players, status, name) != displayed:
                displayed = rows, players, status, name
                if observe:
                    observe('table', rows)
                    observe('players', players)
                    observe('mvp', (status, name))
                if writer:
                    updates.put(table)
    except KeyboardInterrupt:
        return
    finally:
        stopped.set()
        try:
            if writer is not None and writer.ident is not None:
                writer.join()
            result = {'final': True, 'winningSide': state.winner} if state.final and state.winner is not None else None
            prediction = update_prediction(result, notify=False)
            if writer is not None and last_profile is not None:
                final_table = profile_table(last_profile, state.player_slots(), state.player_rows())
                needs_prediction_flush = final_table.has_prediction or (published is not None and published.has_prediction)
                if needs_prediction_flush and final_table != published:
                    try:
                        publish(final_table)
                    except Exception as error:
                        report(f'Ошибка записи: {type(error).__name__}')
                    else:
                        report('Таблица обновлена')
            if observe and prediction is not None:
                observe('prediction', prediction)
        finally:
            for source in sources:
                if source.ident is not None:
                    source.join()


if __name__ == '__main__':
    main()
