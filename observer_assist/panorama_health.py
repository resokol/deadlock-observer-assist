"""Tail observer samples from Deadlock console.log."""

from dataclasses import dataclass
import json
from pathlib import Path
import re
import time

from .match_analytics import clock_seconds, number


MARKER = '[DOA-HEALTH] '
TELEMETRY_MARKER = '[DOA-TELEMETRY] '
PART_MARKER = '[DOA-TELEMETRY-PART] '
MINIMAP_MARKER = '[DOA-MINIMAP-LOCAL] '
DIRECTOR_MAP_MARKER = '[DOA-DIRECTOR-MAP] '
HOST_MARKER = '[HostStateManager] Host activate:'
MATCH_MARKER = '[DOA-MATCH-ID]'
SAMPLER_MARKER = '[DOA-PANORAMA] '
POSTGAME_MVP_MARKER = '[DOA-POSTGAME-MVP] '
POV_PART_MARKER = '[DOA-POV-ROSTER-PART] '
POV_STATUS_MARKER = '[DOA-POV-STATUS] '
MINIMAP_LIFETIME_MS = 600
RIFT_LIFETIME = 1.5
MID_BOSS_LIFETIME = 1.5
WORLD_FEED_LIFETIME = 3
SOUL_READING_LIFETIME = 7
# Nominal native samples are emitted every 250 ms and rosters every 750 ms.
# Game/UI contention can delay log delivery for several normal intervals.
# Keep the last real observation briefly, not a new fabricated sample.
NATIVE_FRAME_NOMINAL = 0.65
NATIVE_FRAME_GRACE = 2.5
NATIVE_ROSTER_GRACE = 3.0
CAMERA_SWITCH_GRACE = 0.65
BROADCAST = re.compile(
    r'Playing Broadcast \((https?://(?:[a-z0-9-]+\.)?steamcontent\.com/tv/[0-9]+(?:_[0-9]+)?)',
    re.IGNORECASE,
)


@dataclass(frozen=True)
class MinimapMarker:
    key: str
    side: int
    x: int
    y: int
    width: int
    height: int
    client_pixels: bool = False


@dataclass(frozen=True)
class DirectorObjectiveMarker:
    key: str
    x: int
    y: int
    width: int
    height: int
    client_pixels: bool = False


def _parse_director_map(line):
    try:
        raw=line.partition(DIRECTOR_MAP_MARKER)[2]
        if len(raw)>1400: return None
        frame=json.loads(raw)
        if not isinstance(frame,dict) or frame.get('version')!=1: return None
        match,at,space,rows=(frame.get(k) for k in ('match','at','space','rows'))
        if not isinstance(match,str) or not re.fullmatch(r'[1-9][0-9]{0,19}',match) or type(at) is not int or space not in ('normalized','client') or not isinstance(rows,list) or len(rows)>3: return None
        markers=[]; seen=set(); maximum=20000 if space=='client' else 10000
        for row in rows:
            if not isinstance(row,list) or len(row)!=5: return None
            key,x,y,w,h=row
            if key not in ('midboss','patron:2','patron:3') or key in seen or any(type(v) is not int for v in (x,y,w,h)) or not 0<=x<=maximum or not 0<=y<=maximum or not 0<w<=1500 or not 0<h<=1500: return None
            seen.add(key); markers.append(DirectorObjectiveMarker(key,x,y,w,h,space=='client'))
        players=_parse_minimap_line(MINIMAP_MARKER+json.dumps({'version':1,'at':at,'space':space,'markers':frame.get('players',[])},separators=(',',':')))
        if players is None: return None
        return match,at,tuple(markers),players[1]
    except (ValueError,TypeError,RecursionError):
        return None


def _parse_minimap_line(line):
    _, _, payload = line.partition(MINIMAP_MARKER)
    if len(payload) > 590:
        return None
    try:
        frame = json.loads(payload)
    except (ValueError, RecursionError):
        return None
    if not isinstance(frame, dict) or type(frame.get('version')) is not int or frame['version'] != 1:
        return None
    at, rows = frame.get('at'), frame.get('markers')
    space = frame.get('space', 'normalized')
    if type(at) is not int or not isinstance(rows, list) or len(rows) > 12 or space not in ('normalized', 'client'):
        return None
    maximum = 20000 if space == 'client' else 10000
    markers = []
    keys = set()
    for row in rows:
        if not isinstance(row, list) or len(row) != 6:
            return None
        key, side, x, y, width, height = row
        if (not isinstance(key, str) or len(key) != 1 or key not in '1234567890-=' or key in keys
                or any(type(value) is not int for value in row[1:])
                or side not in (0, 1) or not 0 <= x <= maximum or not 0 <= y <= maximum
                or not 0 < width <= 1500 or not 0 < height <= 1500):
            return None
        keys.add(key)
        markers.append(MinimapMarker(key, side, x, y, width, height, space == 'client'))
    return at, tuple(markers)


def _broadcast(line):
    match = BROADCAST.search(line)
    return match[1] if match else None


def _session_metadata(path, size):
    native_match = None
    with path.open('rb') as log:
        while size > 0:
            start = max(0, size - 1024 * 1024)
            log.seek(start)
            if start:
                log.readline()
            lines = log.read(max(0, size - log.tell()) + 512).splitlines()
            for raw in reversed(lines):
                if HOST_MARKER.encode() in raw:
                    broadcast=_broadcast(raw.decode('ascii',errors='ignore'))
                    if native_match and broadcast and broadcast.rsplit('/',1)[-1].partition('_')[0]!=native_match:
                        broadcast=None
                    return broadcast,native_match
                if native_match is None and MATCH_MARKER.encode() in raw:
                    native_match = _native_match(raw.decode('ascii', errors='ignore'))
            size = start
    return None, native_match


def _native_match(line):
    value = line.partition(MATCH_MARKER)[2].strip()
    return value if re.fullmatch(r'[1-9][0-9]{7,19}', value) else ''


def parse_health_line(line):
    _, marker, payload = line.partition(MARKER)
    if not marker or len(payload) > 4096:
        return None
    try:
        sample = json.loads(payload)
    except ValueError:
        return None
    return _health_sample(sample)


def _health_sample(sample):
    if not isinstance(sample, dict):
        return None
    name, hp, maximum = sample.get('player'), sample.get('hp'), sample.get('maxHp')
    if (not isinstance(name, str) or not name.strip() or len(name) > 256
            or type(hp) is not int or type(maximum) is not int
            or not 0 <= hp <= 1_000_000 or not 0 < maximum <= 1_000_000):
        return None
    return name.strip(), hp, maximum


def parse_telemetry_line(line):
    _, marker, payload = line.partition(TELEMETRY_MARKER)
    if not marker or len(payload) > 24000:
        return None
    try:
        snapshot = json.loads(payload)
    except ValueError:
        return None
    if not isinstance(snapshot, dict) or snapshot.get('version') != 1:
        return None
    return snapshot


def _boss_countdown(roster, game_clock=None, *, match_ended=False):
    if roster.get('matchEnded') is True or match_ended:
        return {'midBossTimer': None, 'midBossRespawnAt': None, 'matchEnded': True}
    fields = {'midBossTimer': roster.get('midBossTimer')}
    if 'midBossRespawnAt' in roster:
        deadline = roster['midBossRespawnAt']
        fields['midBossRespawnAt'] = deadline if type(deadline) is int and 0 < deadline <= 86400 else None
    clocks = [re.fullmatch(r'(\d{1,4}):([0-5]\d)', value) if isinstance(value, str) else None
              for value in (roster.get('gameClock'), game_clock)]
    if all(clocks):
        roster_at, frame_at = (int(clock[1]) * 60 + int(clock[2]) for clock in clocks)
        if abs(frame_at - roster_at) > 10:
            # A frame from a replay seek can arrive before its matching roster.
            fields.update(midBossTimer=None, midBossRespawnAt=None)
            return fields
    if roster.get('midBossAvailable') is True:
        fields['midBossAvailable'] = True
        percent = roster.get('midBossPercent')
        if type(percent) is int and 0 < percent <= 100:
            fields['midBossPercent'] = percent
        stamp = roster.get('midBossSpawnedAt')
        if type(stamp) is int and 0 < stamp < 2**53:
            fields['midBossSpawnedAt'] = stamp
    return fields



def _patron_fields(roster, game_clock=None, *, match_ended=False):
    if roster.get('matchEnded') is True or match_ended:
        return {}
    if game_clock is not None:
        clocks = [re.fullmatch(r'(\d{1,4}):([0-5]\d)', value) if isinstance(value, str) else None
                  for value in (roster.get('gameClock'), game_clock)]
        if not all(clocks):
            return {}
        roster_at, frame_at = (int(clock[1])*60 + int(clock[2]) for clock in clocks)
        if not 0 <= frame_at-roster_at <= 2:
            return {}
    readings = roster.get('patronHealth')
    result = {}
    if isinstance(readings, dict):
        for side in ('2','3'):
            reading = readings.get(side)
            if not isinstance(reading, dict):
                continue
            phase = reading.get('phase')
            if type(phase) is not int or phase not in (0,1,2):
                continue
            if reading.get('unavailable') is True or phase == 2:
                result[side] = {'phase':phase,'unavailable':True}
                continue
            result[side] = {'phase':phase}
            if reading.get('patron') in ('king', 'archmother'):
                result[side]['patron'] = reading['patron']
            percent = reading.get('percent')
            if type(percent) is int and 1 <= percent <= 100:
                result[side]['percent'] = percent
    fields = {'patronHealth':result} if result else {}
    if isinstance(roster.get('objectiveBars'), list):
        fields['objectiveBars'] = [
            {'kind':row['kind'],'percent':row['percent'],
             **({'side':row['side']} if row['kind']!='midboss' else {}),
             **({'phase':row['phase']} if row['kind']=='patron' else {}),
             'damaged':row.get('damaged') is True,
             **({'basisPoints':row['basisPoints']} if type(row.get('basisPoints')) is int
                and 1 <= row['basisPoints'] <= 10000 and abs(row['basisPoints']/100-row['percent']) <= 1 else {})}
            for row in roster['objectiveBars'][:6]
            if isinstance(row, dict) and row.get('kind') in ('midboss','patron','walker','shield','guardian')
            and type(row.get('percent')) is int and 1 <= row['percent'] <= 100
            and (row['kind'] == 'midboss' or row.get('side') in (2,3))
            and (row['kind'] != 'patron' or row.get('phase') in (0,1))
        ]
        if type(roster.get('objectiveSelection')) is int:
            fields['objectiveSelection'] = roster['objectiveSelection']
    return fields

def _rift_state(value):
    if not isinstance(value, dict):
        return None
    identifier, phase, spawned = value.get('id'), value.get('phase'), value.get('spawnedAt')
    if (not isinstance(identifier, str) or not re.fullmatch(r'[0-9A-Za-z:_-]{1,96}', identifier)
            or phase not in ('warning', 'spawned') or spawned is not None and
            (phase != 'spawned' or type(spawned) is not int or not 0 < spawned < 2**53)):
        return None
    state = {'id': identifier, 'phase': phase, 'spawnedAt': spawned}
    for key, limit in (('gameClock', 32), ('location', 100)):
        text = value.get(key)
        if isinstance(text, str) and 0 < len(text) <= limit:
            state[key] = text
    seconds = value.get('secondsUntil')
    if phase == 'warning' and type(seconds) is int and 0 <= seconds <= 300:
        state['secondsUntil'] = seconds
        if value.get('estimated') is True:
            state['estimated'] = True
    return state


def _world_feed(events):
    if not isinstance(events, list) or len(events) > 12:
        return None
    result = []
    ids = set()
    for row in events:
        if not isinstance(row, dict) or row.get('kind') not in ('kill', 'urnPickup', 'urnDelivery'):
            continue
        identifier, at = row.get('id'), row.get('at')
        if (not isinstance(identifier, str) or not re.fullmatch(r'[0-9A-Za-z:_-]{1,96}', identifier) or
                identifier in ids or type(at) is not int or not 0 < at < 2**53):
            continue
        ids.add(identifier)
        event = {'id': identifier, 'kind': row['kind'], 'at': at}
        if row['kind'] == 'urnDelivery' and row.get('actorFromMarker') is True:
            event['_fromMarker'] = True
        for field, limit in (('actor', 256), ('target', 256), ('gameClock', 32)):
            value = row.get(field)
            if isinstance(value, str) and 0 < len(value) <= limit:
                event[field] = value
        for field in ('actorSide', 'targetSide'):
            if type(row.get(field)) is int and row[field] in (2, 3):
                event[field] = row[field]
        for field, limit in (('souls', 1_000_000), ('durationSeconds', 24 * 3600)):
            value = row.get(field)
            if type(value) is int and 0 <= value <= limit:
                event[field] = value
        result.append(event)
    return result


def _urn_deliveries(events, previous, roster):
    """Fill an unnamed delivery only from an uninterrupted native held marker.

    The sampler emits urnCarriedSeconds only for a witnessed pickup whose
    unique minimap marker has stayed with this player. Keep the raw journal
    separate so late native details always take precedence.
    """
    if not any(row['kind'] == 'urnDelivery' for row in events):
        return events
    known = {(e['id'], e['at'], e.get('gameClock')): e for e in previous or []
             if e['kind'] == 'urnDelivery' and e.get('actor')}
    roster = roster or {}
    stamp = roster.get('sampledAt')
    clock = clock_seconds(roster.get('gameClock'))
    carriers = [(team.get('side'), player) for team in roster.get('teams', []) if isinstance(team, dict)
                and isinstance(team.get('players'), list) for player in team['players']
                if isinstance(player, dict) and player.get('carryingUrn') is True]

    def resolve(row):
        if row['kind'] != 'urnDelivery':
            return row
        if '_fromMarker' in row:
            row = {k: v for k, v in row.items() if k != '_fromMarker'}
        key = (row['id'], row['at'], row.get('gameClock'))
        prior = known.get(key)
        if prior and all(row.get(k, prior.get(k)) == prior.get(k) for k in ('actor', 'actorSide')):
            return {**prior, **row}
        at = clock_seconds(row.get('gameClock'))
        if (row.get('actor') or len(carriers) != 1 or roster.get('matchEnded') or
                type(stamp) is not int or not 0 <= row['at'] - stamp <= 1000 or
                clock is None or at is None or not 0 <= at - clock <= 1):
            return row
        side, player = carriers[0]
        name, duration = player.get('name'), player.get('urnCarriedSeconds')
        if (side not in (2, 3) or row.get('actorSide', side) != side or
                not isinstance(name, str) or not name.strip() or len(name) > 256 or
                type(duration) is not int or not 0 <= duration <= clock or
                row.get('durationSeconds', duration + at - clock) != duration + at - clock):
            return row
        # The marker can go stale between a roster and the next feed delta.
        for other in events:
            if other is row or not stamp <= other['at'] <= row['at']:
                continue
            if (other['kind'] in ('urnPickup', 'urnDelivery') or
                    other['kind'] == 'kill' and other.get('target') == name):
                return row
        return {**row, 'actor': name, 'actorSide': side, 'durationSeconds': duration + at - clock}

    return [resolve(row) for row in events]


def _mid_boss_state(value):
    if not isinstance(value, dict):
        return None
    identifier = value.get('id')
    if not isinstance(identifier, str) or not re.fullmatch(r'[0-9A-Za-z:_-]{1,96}', identifier):
        return None
    state = {'id': identifier}
    for side_key, time_key in (('killedBy', 'killedAt'), ('claimedBy', 'claimedAt')):
        side, when = value.get(side_key), value.get(time_key)
        if side is not None and (type(side) is not int or side not in (2, 3)):
            return None
        if when is not None and (side is None or type(when) is not int or not 0 < when < 2**53):
            return None
        state[side_key], state[time_key] = side, when
    if 'claimId' in value:
        claim_id = value['claimId']
        if (state['claimedBy'] is None or not isinstance(claim_id, str)
                or not re.fullmatch(r'[0-9A-Za-z:_-]{1,96}', claim_id)):
            return None
        state['claimId'] = claim_id
    claims = value.get('claims')
    if isinstance(claims, list) and len(claims) <= 12:
        valid, seen = [], set()
        for claim in claims:
            if not isinstance(claim, dict):
                continue
            ident, side, player, at = (claim.get(k) for k in ('id', 'side', 'player', 'at'))
            if (not isinstance(ident, str) or not re.fullmatch(r'[0-9A-Za-z:_-]{1,96}', ident)
                    or ident in seen or type(side) is not int or side not in (2, 3)
                    or player is not None and (not isinstance(player, str) or not 0 < len(player) <= 256)
                    or at is not None and (type(at) is not int or not 0 < at < 2**53)):
                continue
            valid.append({'id': ident, 'side': side, 'player': player, 'at': at})
            seen.add(ident)
        state['claims'] = valid
    return state if state['killedBy'] or state['claimedBy'] or state.get('claims') else None


class _RespawnCountdowns:
    def __init__(self):
        self._clock = None
        self._roster = None
        self._deadlines = {}
        self._displayed = None

    def project(self, teams, game_clock):
        clock = re.fullmatch(r'([0-9]{1,4}):([0-5][0-9])', game_clock) if isinstance(game_clock, str) else None
        if clock is None:
            self._clock = self._roster = self._displayed = None
            self._deadlines.clear()
            return teams
        seconds = int(clock[1]) * 60 + int(clock[2])
        fresh = teams is not self._roster
        if not fresh and seconds == self._clock:
            return self._displayed
        if self._clock is not None and seconds < self._clock:
            self._deadlines.clear()

        deadlines = {} if fresh else self._deadlines
        displayed = []
        for team in teams:
            if (not isinstance(team, dict) or type(team.get('side')) is not int or
                    not isinstance(team.get('players'), list)):
                displayed.append(team)
                continue
            players = []
            for slot, player in enumerate(team['players']):
                value = player.get('respawn') if isinstance(player, dict) else None
                if not isinstance(value, str) or not re.fullmatch(r'[0-9]{1,3}', value) or int(value) == 0:
                    players.append(player)
                    continue
                key = team['side'], slot
                if fresh:
                    identity = player.get('name'), player.get('hero')
                    remaining = int(value)
                    deadline = seconds + remaining
                    previous = self._deadlines.get(key)
                    # The two integer labels are sampled independently. Ignore a one-second
                    # phase difference while retaining actual extensions and major corrections.
                    if previous and previous[0] == identity and remaining <= previous[1]:
                        # The stock label can remain at one even after the game clock advances.
                        if remaining == previous[1] or abs(deadline - previous[2]) <= 1:
                            deadline = previous[2]
                    deadlines[key] = (identity, remaining, deadline)
                if key in deadlines:
                    remaining = deadlines[key][2] - seconds
                    player = {**player, 'respawn': str(remaining) if remaining > 0 else None}
                players.append(player)
            displayed.append({**team, 'players': players})
        self._deadlines = deadlines
        self._clock, self._roster, self._displayed = seconds, teams, displayed
        return displayed


class _SoulReadings:
    """Hold verified balance readings briefly through native-label gaps.

    Identity and monotonic game time must agree; the arrival clock alone is
    insufficient during replay seeks, re-entry or camera changes.
    """
    def __init__(self):
        self.roster = {}
        self.roster_clock = None
        self.selected = None
        self.selected_clock = None

    @staticmethod
    def _recent(previous, clock, now):
        return (previous is not None and clock is not None and
                0 <= clock - previous[1] <= SOUL_READING_LIFETIME and
                0 <= now - previous[2] <= SOUL_READING_LIFETIME)

    def hold_roster(self, packet, now):
        clock = clock_seconds(packet.get('gameClock'))
        if clock is None or self.roster_clock is not None and clock < self.roster_clock:
            self.roster.clear()
        self.roster_clock = clock
        next_readings = {}
        teams = []
        for team in packet['teams']:
            if not isinstance(team, dict) or not isinstance(team.get('players'), list):
                teams.append(team)
                continue
            players = []
            for player in team['players']:
                if not isinstance(player, dict):
                    players.append(player)
                    continue
                name = player.get('name')
                side = team.get('side')
                unique = isinstance(name, str) and name.strip() and sum(
                    isinstance(other, dict) and other.get('name') == name for other in team['players']) == 1
                if unique and side in (2, 3) and clock is not None:
                    key = side, name, player.get('hero') if isinstance(player.get('hero'), str) else None
                    value = player.get('souls')
                    if number(value) is not None:
                        next_readings[key] = value, clock, now
                    elif self._recent(self.roster.get(key), clock, now):
                        previous = self.roster[key]
                        player = {**player, 'souls': previous[0]}
                        next_readings[key] = previous
                players.append(player)
            teams.append({**team, 'players': players})
        self.roster = next_readings
        return {**packet, 'teams': teams}

    def hold_selected(self, packet, now):
        selected = packet['selected']
        clock = clock_seconds(packet.get('gameClock'))
        selection = packet.get('selection')
        if clock is None or self.selected_clock is not None and clock < self.selected_clock:
            self.selected = None
            self.roster.clear()
        self.selected_clock = clock
        value = selected.get('insecureSouls')
        identity = (selection, selected['player'], selected.get('side'), selected.get('heroId'))
        if type(selection) is not int or clock is None:
            self.selected = None
            return packet
        if self.selected is not None and identity != self.selected[3]:
            self.selected = None
        if type(value) is int and 0 <= value <= 1_000_000_000:
            self.selected = value, clock, now, identity
        elif self._recent(self.selected, clock, now):
            return {**packet, 'selected': {**selected, 'insecureSouls': self.selected[0]}}
        return packet


def terminal_counters(teams, rows, match_id=None):
    """Only enrich the existing native lifecycle. Never replace its roster."""
    if not isinstance(rows,list) or not 1<=len(rows)<=12:
        return teams
    totals=('kills','deaths','assists')
    def enrich(side,players,p):
        if not isinstance(p,dict) or not p.get('name'):
            return p
        if sum(isinstance(q,dict) and q.get('name')==p['name'] for q in players)!=1:
            return p
        matches=[r for r in rows if isinstance(r,dict) and r.get('side')==side and r.get('name')==p['name']]
        if len(matches)!=1:
            return p
        row=matches[0]
        if 'boardMatchId' in row and (not match_id or row['boardMatchId'] != match_id):
            return p
        if p.get('heroId') and row.get('heroId'):
            if str(p['heroId'])!=str(row['heroId']):
                return p
        elif not p.get('hero') or str(p['hero']).casefold()!=str(row.get('hero')).casefold():
            return p
        rank = row.get('mvpRank')
        if (match_id and row.get('boardMatchId') == match_id and type(rank) is int and rank in (1, 2, 3)
                and sum(isinstance(q, dict) and q.get('boardMatchId') == match_id and
                        q.get('mvpRank') == rank for q in rows) == 1):
            # The award can be visible before the numeric labels resolve.
            p = {**p, 'mvpRank': rank, 'statisticsSources': {**p.get('statisticsSources', {}), 'mvpRank': 'panorama'}}
        # A matched postgame board can correct live estimates downwards.
        # Treat blank/initializing rows as missing. Never mix partial K/D/A.
        board = bool(match_id and row.get('boardMatchId') == match_id)
        populated = any(type(row.get(k)) is int and 0 < row[k] <= limit
                        for k, limit in [('kills',1000),('deaths',1000),('assists',1000),
                                         ('heroDamage',10**9),('netWorth',10**9),
                                         ('objectiveDamage',10**9),('heroHealing',10**9)])
        confirmed = set(p.get('postgameFields', ()))
        if board and populated:
            exact = {}
            if all(type(row.get(k)) is int and 0 <= row[k] <= 1000 for k in totals):
                exact.update((k,row[k]) for k in totals)
            damage = row.get('objectiveDamage')
            if type(damage) is int and 0 <= damage <= 10**9:
                exact['objectiveDamage'] = damage
            if exact:
                confirmed.update(exact)
                p = {**p, **exact, 'postgameFields': sorted(confirmed),
                     'statisticsSources': {**p.get('statisticsSources',{}), **dict.fromkeys(exact,'panorama')}}
        if not all(type(row.get(k)) is int and 0<=row[k]<=1000 and
                   (type(p.get(k)) is not int or row[k]>=p[k]) for k in totals):
            return p
        if not any(row[k] for k in totals):
            return p
        fields={k:row[k] for k in (*totals,'netWorth','heroDamage','objectiveDamage','heroHealing')
                if k not in confirmed and type(row.get(k)) is int and 0<=row[k]<=10**9 and
                (type(p.get(k)) is not int or row[k]>=p[k])}
        # Stat reads these aliases first, so keep the two representations
        # of each exact terminal counter in sync.
        for key,alias in (('netWorth','souls'),('heroHealing','healing')):
            if key in fields:
                fields[alias]=fields[key]
        return {**p,**fields,'statisticsSources':{**p.get('statisticsSources',{}),**dict.fromkeys(fields,'panorama')}}
    return [{**team,'players':[enrich(team.get('side'),team['players'],p) for p in team.get('players') or []]}
            for team in teams]


class PanoramaHealthLog:
    def __init__(self, path):
        self.path = Path(path)
        self._offset = None
        self.log_mtime = None
        self._file = None
        self._pending = b''
        self.sampler_error = None
        self._pov_roster = self._pov_time = None
        self._pov_status = self._pov_status_time = None
        self._pov_fragments = {}
        self._last = None
        self._time = None
        self.broadcast_url = None
        self._native_match = None
        self._native_match_missing = False
        # Session lifecycle bindings survive _clear at a host transition.
        # The pending native terminal outbox is separate from live telemetry.
        self._lifecycle_ids = {}  # (stream, generation) -> latest confirmed ID
        self._rebound_since = {}  # reject older anonymous samples after browser switches
        # Rosters and terminal events also include the exact ID in their key.
        self._lifecycle_rosters = {}
        self._lifecycle_ends = {}
        self._pending_native_finals = {}
        self._active_lifecycle = None
        self._legacy_live_match = None
        self._telemetry = self._telemetry_time = None
        self._camera_switch_since = None
        self._native_end_time = self._native_end_stamp = None
        self._native_end_evidence = self._native_end_winner = None
        self._rift = self._rift_time = None
        self._mid_boss = self._mid_boss_time = self._roster_time = None
        self._world_events = self._display_events = self._world_feed_time = None
        self._minimap = None
        self._director_map = None
        self._minimap_state = self._minimap_state_time = None
        self._fragments = {}
        self._respawns = _RespawnCountdowns()
        self._soul_readings = _SoulReadings()
        self._stream = self._roster = self._frame = self._frame_time = None
        try:
            initial = self.path.stat()
            self.broadcast_url, self._native_match = _session_metadata(self.path, initial.st_size)
        except OSError:
            pass
        else:
            self._offset = initial.st_size
            self._file = initial.st_ino

    @property
    def match_id(self):
        if self.broadcast_url:
            return self.broadcast_url.rsplit('/', 1)[-1].partition('_')[0]
        if self._native_match_missing and not self._recent_native_data(time.monotonic()):
            return None
        return self._native_match or None

    def _recent_native_data(self, now):
        minimap = self.minimap_state()
        if (self._pov_roster and self._pov_time is not None
                and now-self._pov_time<=NATIVE_ROSTER_GRACE
                and self._pov_roster.get('matchId')==self._native_match):
            return True
        return self._stream is not None and (
            self._frame_time is not None and now - self._frame_time <= NATIVE_FRAME_GRACE or
            self._roster_time is not None and now - self._roster_time <= NATIVE_ROSTER_GRACE or
            self._native_end_time is not None and now - self._native_end_time <= NATIVE_ROSTER_GRACE or
            bool(minimap and minimap.get('terminalUntil')))

    def poll(self, *, include_telemetry=True, include_minimap=False):
        now = time.monotonic()
        if self._native_match_missing and not self._recent_native_data(now):
            self._native_match = None
            self._clear()
        if not include_minimap:
            self._minimap = None
        try:
            stat = self.path.stat()
            self.log_mtime = stat.st_mtime
            if self._offset is None or stat.st_ino != self._file or stat.st_size < self._offset:
                self._offset, self._file = 0, stat.st_ino
                self._pending = b''
                self.sampler_error = None
                self.broadcast_url = None
                self._native_match = None
                self._minimap = None
                self._clear()
            if stat.st_size > self._offset:
                with self.path.open('rb') as log:
                    start = max(self._offset, stat.st_size - 64 * 1024)
                    log.seek(start)
                    chunk = log.read(64 * 1024)
                    if start > self._offset:
                        self._pending = b''
                        chunk = chunk.partition(b'\n')[2]
                    self._offset = log.tell()
                *lines, self._pending = (self._pending + chunk).split(b'\n')
                if len(self._pending) > 24000:
                    self._pending = b''
                for line in lines:
                    text = line.decode('utf-8', errors='replace')
                    if POSTGAME_MVP_MARKER in text:
                        if include_telemetry:
                            self._postgame_mvp(text.partition(POSTGAME_MVP_MARKER)[2])
                    elif HOST_MARKER in text:
                        self.broadcast_url = _broadcast(text)
                        self._native_match = None
                        self._minimap = None
                        self._clear()
                    elif MATCH_MARKER in text:
                        current = _native_match(text)
                        if current and self.broadcast_url and current!=self.match_id:
                            # A newer exact native ID supersedes an obsolete
                            # relay URL when the host transition log went missing.
                            self.broadcast_url=None
                            self._native_match=None
                            self._clear()
                            self._minimap=None
                        # Only a different valid ID proves a new match. The
                        # native debug label itself may temporarily be blank
                        # while health and roster packets remain active.
                        bound = self._active_lifecycle[2] if self._active_lifecycle else self._legacy_live_match
                        previous = self._native_match or bound
                        if current and previous and current != previous and not self.broadcast_url:
                            self._clear()
                            self._minimap = None
                        if not current and self._native_match and not self.broadcast_url and self._recent_native_data(now):
                            self._native_match_missing = True
                        else:
                            self._native_match_missing = False
                            self._native_match = current
                    elif DIRECTOR_MAP_MARKER in text:
                        if include_minimap:
                            frame=_parse_director_map(text)
                            if frame is not None and self._fresh_minimap(frame[1]):
                                self._director_map=frame
                    elif MINIMAP_MARKER in text:
                        if include_minimap:
                            frame = _parse_minimap_line(text)
                            if frame is not None and self._fresh_minimap(frame[0]):
                                self._minimap = frame
                    elif not include_telemetry:
                        continue
                    elif POV_PART_MARKER in text:
                        packet = self._read_part(text, marker=POV_PART_MARKER, fragments=self._pov_fragments)
                        if packet is not None:
                            self._accept_pov(packet, now)
                    elif POV_STATUS_MARKER in text:
                        try:
                            diagnostic = json.loads(text.partition(POV_STATUS_MARKER)[2])
                            if (isinstance(diagnostic,dict) and diagnostic.get('version')==1
                                    and diagnostic.get('reason') in ('not_spectator','match_ended','waiting_match_id',
                                        'waiting_topbar','incomplete_roster','confirming_roster','sampler_error','live')
                                    and isinstance(diagnostic.get('stream'),str) and 0<len(diagnostic['stream'])<=64
                                    and type(diagnostic.get('sampledAt')) is int
                                    and -500<=time.time_ns()//1_000_000-diagnostic['sampledAt']<=3000
                                    and type(diagnostic.get('players')) is int and 0<=diagnostic['players']<=24):
                                self._pov_status,self._pov_status_time=diagnostic,now
                                if (diagnostic['reason'] in ('not_spectator','match_ended','waiting_match_id')
                                        and self._pov_roster and self._pov_roster.get('stream')==diagnostic['stream']
                                        and diagnostic['sampledAt']>=self._pov_roster['sampledAt']):
                                    self._pov_roster=self._pov_time=None
                        except (ValueError,TypeError):
                            pass
                    elif SAMPLER_MARKER in text:
                        diagnostic = text.partition(SAMPLER_MARKER)[2].strip()
                        if diagnostic == 'sampler loaded':
                            self.sampler_error = None
                        elif diagnostic.startswith('sampler diagnostic: '):
                            self.sampler_error = diagnostic.removeprefix('sampler diagnostic: ')[:240]
                    elif MARKER in text:
                        sample = parse_health_line(text)
                        if sample is not None:
                            self._last, self._time = sample, now
                    elif PART_MARKER in text:
                        snapshot = self._read_part(text)
                        if snapshot is not None:
                            self._accept(snapshot, now)
                    elif TELEMETRY_MARKER in text:
                        snapshot = parse_telemetry_line(text)
                        if snapshot is not None:
                            self._accept(snapshot, now)
        except FileNotFoundError:
            self.log_mtime = None
            self.broadcast_url = self._native_match = None
            self._minimap = None
            self._clear()
        except OSError:
            # Windows may temporarily deny a console.log read while the game
            # writes/rotates it. Existing observations keep their original age.
            pass
        lifetime = NATIVE_FRAME_GRACE if self._stream is not None else 1.25
        if (self._time is None or now - self._time > lifetime or
                self._camera_switch_since is not None and now - self._camera_switch_since > CAMERA_SWITCH_GRACE):
            return None
        return self._last

    @staticmethod
    def _fresh_minimap(at):
        return -250 <= time.time_ns() // 1_000_000 - at <= MINIMAP_LIFETIME_MS

    def minimap_markers(self):
        if self._minimap is not None and self._fresh_minimap(self._minimap[0]):
            return self._minimap[1]
        return ()

    def minimap_state(self):
        state = self._minimap_state
        if state is None or self._minimap_state_time is None:
            return None
        wall = time.time_ns()//1_000_000
        terminal = state.get('terminalUntil',0) > wall and not state['ended']
        if not terminal and time.monotonic()-self._minimap_state_time > 1.25:
            return None
        result = dict(state)
        if not terminal:
            result.pop('terminalUntil',None)
        return result

    def director_markers(self):
        data=self._director_map
        return data[3] if data and str(self.match_id)==data[0] and self._fresh_minimap(data[1]) else self.minimap_markers()

    def director_objectives(self):
        data=self._director_map
        return data[2] if data and str(self.match_id)==data[0] and self._fresh_minimap(data[1]) else ()

    def director_ready(self):
        # Private local control proof, not part of the LAN broadcast telemetry.
        return (self._frame is not None and self._frame.get('directorReady') is True
                and self._frame_time is not None and time.monotonic()-self._frame_time<0.6
                and self._camera_switch_since is None)

    def telemetry(self):
        snapshot = self._current_telemetry()
        now = time.monotonic()
        if (snapshot is not None and self._stream is not None and self._camera_switch_since is None and
                self._telemetry_time is not None and now - self._telemetry_time > NATIVE_FRAME_NOMINAL):
            # Distinguish a retained presentation sample without moving its
            # sampledAt or pretending the native HP was measured again.
            snapshot = {**snapshot, 'frameHeld': True}
        if snapshot is not None and self._camera_switch_since is not None:
            snapshot = {**snapshot, 'cameraSwitching': True}
        if snapshot is None and self._roster_time is not None and now - self._roster_time <= NATIVE_ROSTER_GRACE:
            clock = self._roster.get('gameClock')
            if clock is not None or self._roster.get('matchEnded') is True:
                # Native end marker remains valid even if GameTime and the
                # selected health panel disappear on the victory/MVP screen.
                snapshot = {'version': 1, 'selected': {}, 'gameClock': clock,
                            **_boss_countdown(self._roster),
                            **_patron_fields(self._roster),
                            **({'nativeObjectivesVisible': True} if self._roster.get('nativeObjectivesVisible') is True else {}),
                            'teams': self._respawns.project(self._roster['teams'], clock),
                            **({'paused': self._roster['paused']} if type(self._roster.get('paused')) is bool else {})}
        if self._native_end_time is not None and now - self._native_end_time <= NATIVE_ROSTER_GRACE:
            snapshot = {**(snapshot or {'version': 1, 'teams': [], 'selected': {},
                                        'sampledAt': self._native_end_stamp}),
                        'matchEnded': True, 'midBossTimer': None, 'midBossRespawnAt': None}
        if snapshot and snapshot.get('matchEnded') is True:
            snapshot = {**snapshot, 'nativeMatchLive':False,
                        **({'finalEvidence':self._native_end_evidence} if self._native_end_evidence else {'terminalUnverified':True}),
                        **({'winningSide':self._native_end_winner} if self._native_end_winner in (2,3) else {})}
        elif (snapshot and self._roster and self._roster.get('nativeMatchLive') is True and
                self._roster.get('matchEnded') is False and
                self._roster_time is not None and now-self._roster_time <= NATIVE_ROSTER_GRACE and
                any(t.get('players') for t in snapshot.get('teams',[]))):
            stamp = self._roster.get('sampledAt')
            snapshot = {**snapshot,'nativeMatchLive':True,'matchEnded':False,
                        **({'sampledAt':max(stamp,snapshot.get('sampledAt') or 0)} if type(stamp) is int else {})}
        if snapshot and self._active_lifecycle and self._active_lifecycle[2]==self.match_id and self.match_id:
            snapshot={**snapshot,'matchId':self.match_id,'matchBinding':'native-lifecycle-v2'}
            terminal=self._lifecycle_ends.get(self._active_lifecycle)
            if snapshot.get('matchEnded') is True and terminal:
                # Held end-screen cards drop K/D/A. Use the same frozen native
                # rows as the durable archive before applying relay supplements.
                if terminal.get('teams'):
                    snapshot['teams']=terminal['teams']
                if terminal.get('terminalGameClock'):
                    snapshot.update(gameClock=terminal['terminalGameClock'],terminalGameClock=terminal['terminalGameClock'])
                snapshot['terminalSampledAt']=terminal.get('terminalSampledAt')
        if snapshot and (snapshot.get('matchEnded') or self._roster_time is None or now - self._roster_time > NATIVE_ROSTER_GRACE):
            snapshot = {key: value for key, value in snapshot.items()
                        if key not in ('midBossAvailable', 'midBossSpawnedAt', 'midBossPercent', 'patronHealth', 'objectiveBars', 'objectiveSelection')}
        # Saved objective samples also survive a brief log stall during an
        # active roster; standalone objective packets retain their normal TTL.
        # They never extend frame or roster lifetimes.
        objectives = {}
        rift_lifetime = NATIVE_ROSTER_GRACE if snapshot is not None else RIFT_LIFETIME
        boss_lifetime = NATIVE_ROSTER_GRACE if snapshot is not None else MID_BOSS_LIFETIME
        if self._rift_time is not None and now - self._rift_time <= rift_lifetime:
            objectives['rift'] = self._rift
        if self._mid_boss_time is not None and now - self._mid_boss_time <= boss_lifetime:
            objectives['midBoss'] = self._mid_boss
        if self._world_feed_time is not None and now - self._world_feed_time <= WORLD_FEED_LIFETIME:
            objectives['events'] = self._display_events
        if objectives:
            return {**(snapshot or {'version': 1, 'teams': [], 'selected': {}}), **objectives}
        return snapshot

    def _accept_pov(self, packet, now):
        # Exact current native match and short wall-clock freshness are required.
        # No previous-map or relay roster may stand in for this positions feed.
        from .pov_match_data import make_pov_snapshot
        mid=packet.get('matchId')
        stamp=packet.get('sampledAt')
        if (not isinstance(mid,str) or not re.fullmatch(r'[1-9][0-9]{7,19}',mid)
                or not isinstance(packet.get('stream'),str) or not 0<len(packet['stream'])<=64
                or type(stamp) is not int or not -500 <= time.time_ns()//1_000_000-stamp <= 3000
                or self.match_id and self.match_id != mid):
            return
        try:
            parsed=make_pov_snapshot(packet,mid,None)
        except (TypeError,ValueError,KeyError):
            return
        if parsed.get('status')!='live':
            return
        if self._pov_roster and self._pov_roster.get('matchId')==mid and stamp<self._pov_roster['sampledAt']:
            return
        if not self.match_id:
            self._native_match=mid
            self._native_match_missing=False
        self._pov_roster,self._pov_time=packet,now

    def pov_diagnostic(self):
        return (self._pov_status if self._pov_status_time is not None and
                time.monotonic()-self._pov_status_time<=5 else None)

    def pov_telemetry(self):
        """Fresh native spectator roster, independent of health and game clock.

        The POV input mapping needs the 12 actual positions, not a complete
        statistics sample. Do not substitute a roster from a different map.
        """
        roster = self._roster
        match = self.match_id
        now = time.monotonic()
        independent=self._pov_roster
        if (independent and match and independent.get('matchId')==match
                and self._pov_time is not None and now-self._pov_time<=NATIVE_ROSTER_GRACE
                and 0<=time.time_ns()//1_000_000-independent['sampledAt']<=3000):
            return independent
        if (not match or not roster or self._roster_time is None
                or now - self._roster_time > NATIVE_ROSTER_GRACE
                or roster.get('matchEnded') is not False
                or roster.get('nativeMatchLive') is not True):
            return None
        bound = (self._active_lifecycle[2] if self._active_lifecycle
                 else self._legacy_live_match)
        if bound != match:
            return None
        selected = {}
        if (self._frame and self._frame_time is not None
                and now - self._frame_time <= NATIVE_FRAME_GRACE
                and self._camera_switch_since is None):
            selected = self._frame.get('selected') or {}
        return {'teams': roster.get('teams'), 'selected': selected, 'matchId': match}


    def _current_telemetry(self):
        now = time.monotonic()
        lifetime = NATIVE_FRAME_GRACE if self._stream is not None else 2
        if self._telemetry_time is None or now - self._telemetry_time > lifetime:
            return None
        if self._camera_switch_since is not None and now - self._camera_switch_since > CAMERA_SWITCH_GRACE:
            return None
        return self._telemetry

    def _clear(self):
        self._director_map=None
        self._last = self._time = None
        self._telemetry = self._telemetry_time = None
        self._camera_switch_since = None
        self._native_end_time = self._native_end_stamp = None
        self._native_end_evidence = self._native_end_winner = None
        self._rift = self._rift_time = None
        self._mid_boss = self._mid_boss_time = self._roster_time = None
        self._world_events = self._display_events = self._world_feed_time = None
        self._minimap_state = self._minimap_state_time = None
        self._stream = self._roster = self._frame = self._frame_time = None
        self._native_match_missing = False
        self._active_lifecycle = None
        self._legacy_live_match = None
        self._fragments.clear()
        self._pov_fragments.clear()
        self._pov_roster=self._pov_time=None
        self._pov_status=self._pov_status_time=None
        self._respawns = _RespawnCountdowns()
        self._soul_readings = _SoulReadings()

    def drain_final_matches(self):
        """Consume true terminal events even if the next host was read in the same poll."""
        records=list(self._pending_native_finals.values())
        self._pending_native_finals.clear()
        return records

    def _native_terminal(self, ident, lifecycle, packet, prior=None):
        if not ident or packet.get('matchEnded') is not True or packet.get('finalEvidence')!='native-visible-match-end':
            return
        key=lifecycle if lifecycle is not None else ('legacy',ident)
        previous=self._lifecycle_ends.get(key)
        # Only the actual native end event can create a finished record. Held
        # frame/roster flags merely enrich a known end of that same lifecycle.
        if packet.get('kind')!='match-end' and previous is None:
            return
        side=packet.get('winningSide')
        winner=(previous or {}).get('winningSide')
        if winner is None and type(side) is int and side in (2,3):
            winner=side
        base=self._lifecycle_rosters.get(key) or prior or {}
        teams=(previous or {}).get('teams') or base.get('teams') or packet.get('teams') or []
        if lifecycle is not None and packet.get('terminalPlayers'):
            teams=terminal_counters(teams,packet['terminalPlayers'],ident)
        # The end screen may reuse all twelve slots with different names and zero counters.
        # The last live roster belongs to this exact lifecycle; never substitute the end screen.
        final={'version':1,'matchId':ident,'matchEnded':True,'final':True,
               'nativeMatchLive':False,'finalEvidence':'native-visible-match-end',
               'winningSide':winner,'teams':teams,'selected':{},
               'gameClock':(previous or {}).get('gameClock') or packet.get('gameClock') or base.get('gameClock'),
               'sampledAt':packet.get('sampledAt') or (previous or {}).get('sampledAt') or base.get('sampledAt')}
        terminal_clock=(previous or {}).get('terminalGameClock') or packet.get('gameClock') or base.get('gameClock')
        if clock_seconds(terminal_clock) is not None:
            final.update(terminalGameClock=terminal_clock,gameClock=terminal_clock)
        final['terminalSampledAt']=(previous or {}).get('terminalSampledAt') or packet.get('sampledAt')
        if lifecycle is not None:
            final['matchBinding']='native-lifecycle-v2'
        if previous is not None and {k:v for k,v in previous.items() if k!='sampledAt'}=={k:v for k,v in final.items() if k!='sampledAt'}:
            return
        self._store_native_terminal(key, ident, final)

    def _store_native_terminal(self, key, ident, final):
        self._lifecycle_ends[key]=final
        self._pending_native_finals[ident]=final
        # Bounded memory for long tournaments; persisted archive owns history.
        if len(self._lifecycle_ends)>64:
            self._lifecycle_ends.pop(next(iter(self._lifecycle_ends)))
        if len(self._pending_native_finals)>64:
            self._pending_native_finals.pop(next(iter(self._pending_native_finals)))

    def _postgame_mvp(self, raw):
        """A later trophy can enrich one proved terminal roster, never end or switch a game."""
        if len(raw) > 1600:
            return
        try:
            award = json.loads(raw)
        except (ValueError, RecursionError):
            return
        if not isinstance(award, dict) or type(award.get('version')) is not int or award['version'] != 1:
            return
        ident, stamp, name = award.get('matchId'), award.get('sampledAt'), award.get('name')
        if (not isinstance(ident, str) or not re.fullmatch(r'[1-9][0-9]{7,19}', ident)
                or not isinstance(name, str) or not name.strip() or len(name) > 160
                or type(stamp) is not int or not -250 <= time.time_ns() // 1_000_000 - stamp <= 5000):
            return
        matches = [(key, final) for key, final in self._lifecycle_ends.items()
                   if final.get('matchId') == ident and final.get('matchBinding') == 'native-lifecycle-v2'
                   and final.get('finalEvidence') == 'native-visible-match-end'
                   and type(final.get('terminalSampledAt')) is int
                   and 0 <= stamp - final['terminalSampledAt'] <= 180_000]
        if len(matches) != 1:
            return
        key, final = matches[0]
        teams = final['teams']
        # The spotlight has a name but no team. Require an unambiguous exact
        # identity across *both* full rosters, never a partial or aliased name.
        if (len(teams) != 2 or {t.get('side') for t in teams} != {2, 3}
                or any(len(t.get('players') or []) != 6 for t in teams)):
            return
        players = [player for team in teams for player in team['players']]
        if any(not isinstance(p, dict) or not p.get('name') or p.get('mvpRank') == 1 for p in players):
            return
        found = [p for p in players if p['name'] == name]
        if len(found) != 1:
            return
        player = found[0]
        if (player.get('mvpRank') or not player.get('heroId')
                or 'heroId' in award and (type(award['heroId']) is not int or str(award['heroId']) != str(player['heroId']))):
            return
        ranked = {**player, 'mvpRank': 1, 'statisticsSources': {**(player.get('statisticsSources') or {}),
                                                              'mvpRank': 'panorama'}}
        teams = [{**team, 'players': [ranked if p is player else p for p in team['players']]} for team in teams]
        self._store_native_terminal(key, ident, {**final, 'teams': teams, 'sampledAt': max(stamp, final['sampledAt'])})

    def _route_native_lifecycle(self, packet, stream, kind, now):
        generation=packet.get('matchLifecycle')
        explicit=packet.get('matchId')
        if type(generation) is not int or generation<=0:
            # Compatibility with already-mounted old samplers: an event that
            # actually occurred during the known live stream may finalize it.
            # A retained terminal roster/frame alone never starts a final.
            if kind=='roster' and packet.get('matchEnded') is False and self.match_id:
                self._legacy_live_match=self.match_id
            if (kind=='match-end' and self.match_id and self._legacy_live_match==self.match_id):
                self._native_terminal(self.match_id,None,packet,self._roster)
            return True,None
        source=(stream,generation)
        bound=self._lifecycle_ids.get(source)
        if explicit is not None and (not isinstance(explicit,str) or not re.fullmatch(r'[1-9][0-9]{7,19}',explicit)):
            return False,None
        current=self.match_id
        live=(kind=='roster' and packet.get('nativeMatchLive') is True
              and packet.get('matchEnded') is False and isinstance(packet.get('teams'),list))
        stamp=packet.get('sampledAt')
        floor=self._rebound_since.get(source)
        if floor is not None and type(stamp) is int and stamp<floor and (not explicit or explicit==bound):
            return False,None

        # The match browser reuses a HUD tree, stream AND generation when
        # switching between unfinished broadcasts. A host/debug-ID change
        # clears the active view. Only a fresh live roster can bind it again.
        if bound and current and bound!=current and live and (not explicit or explicit==current):
            prior=self._lifecycle_rosters.get((*source,bound),{})
            last=prior.get('sampledAt')
            if ((self._active_lifecycle and self._active_lifecycle[:2]!=source)
                    or any(s==stream and g>generation for s,g in self._lifecycle_ids)
                    or type(stamp) is not int or type(last) is int and stamp<=last
                    or not any(isinstance(t,dict) and t.get('players') for t in packet['teams'])):
                return False,None
            # A menu packet can follow the host reset but precede the new
            # ID. Do not retain that camera, roster or world event journal.
            if self._active_lifecycle:
                self._clear()
            self._rebound_since[source]=stamp
            bound=current
        if bound and explicit and bound!=explicit:
            # Late, explicitly identified end packets can enrich their own
            # archive only. Never let them reclaim a reused live stream.
            old=(*source,explicit)
            if old in self._lifecycle_rosters:
                self._native_terminal(explicit,old,packet)
            return False,old
        ident=bound or explicit
        if ident is None and live and current:
            previous=self._lifecycle_ids.get((stream,generation-1))
            # Pending protects a rewind while the old ID remains visible.
            # A reader attached mid-broadcast has no previous generation.
            if packet.get('identityPending') is not True or previous!=current:
                ident=current
        key=(*source,ident)
        if ident:
            self._lifecycle_ids[source]=ident
            if len(self._lifecycle_ids)>64:
                old=next(iter(self._lifecycle_ids))
                self._lifecycle_ids.pop(old)
                self._rebound_since.pop(old,None)
        if ident and kind in ('match-end','frame','roster'):
            self._native_terminal(ident,key,packet)
        if ident and current and ident!=current:
            # Exact fresh roster may arrive before the independently sampled
            # debug label, but delayed packets from a known older lifecycle
            # are only archived for their own match, never shown as current.
            newer=(live and explicit and key not in self._lifecycle_rosters and
                   generation>max((k[1] for k,v in self._lifecycle_ids.items()
                                   if k[0]==stream and v==current),default=0))
            if not newer:
                return False,key
            self.broadcast_url=None
            self._native_match=ident
            self._clear()
        elif ident and not current and live and explicit:
            self._native_match=ident
        if not ident:
            # Permit anonymous graphics, but never attach the old metadata
            # ID to a new pending lifecycle or accept its terminal flag.
            if current and packet.get('identityPending') is True:
                return False,key
        if self._active_lifecycle and self._active_lifecycle[:2]!=source:
            # Do not leak held roster/terminal state across native generations.
            self._clear()
        if live and ident:
            self._lifecycle_rosters[key]=packet
            if len(self._lifecycle_rosters)>64:
                self._lifecycle_rosters.pop(next(iter(self._lifecycle_rosters)))
        self._active_lifecycle=key
        return True,key

    def _accept(self, packet, now):
        kind = packet.get('kind')
        if kind not in ('frame', 'roster', 'rift', 'midboss', 'world-feed', 'world-feed-delta', 'match-end', 'minimap-state'):
            self._camera_switch_since = None
            self._telemetry, self._telemetry_time = packet, now
            return
        stream = packet.get('stream')
        if not isinstance(stream, str) or not stream or len(stream) > 64:
            return
        allowed,lifecycle=self._route_native_lifecycle(packet,stream,kind,now)
        if not allowed:
            return
        if stream != self._stream:
            if self._native_match_missing:
                self._native_match = None
            # Bindings and final outbox survive; live fields start clean.
            legacy_live=self._legacy_live_match
            self._clear()
            self._legacy_live_match=legacy_live
            self._stream = stream
        if lifecycle is not None:
            self._active_lifecycle=lifecycle
        if kind == 'minimap-state':
            generation, stamp = packet.get('generation'), packet.get('sampledAt')
            wall = time.time_ns()//1_000_000
            if (type(generation) is not int or not 0 <= generation < 2**31 or
                    type(stamp) is not int or not -250 <= wall-stamp <= 1250 or
                    any(type(packet.get(key)) is not bool for key in ('enabled','visible','ended'))):
                return
            previous = self._minimap_state or {}
            if generation < previous.get('generation',-1) or stamp < previous.get('sampledAt',-1):
                return
            state = {key:packet[key] for key in ('stream','generation','sampledAt','enabled','visible','ended')}
            if not state['ended'] and packet.get('ingameHudVisible') is True:
                state['ingameHudVisible'] = True
            terminal = packet.get('terminalUntil')
            if (state['enabled'] and not state['ended'] and type(terminal) is int and
                    stamp < terminal <= stamp+8000 and terminal > wall):
                state['terminalUntil'] = terminal
            if state['ended'] or not state['enabled']:
                state['visible'] = False
            self._minimap_state,self._minimap_state_time = state,now
            return
        if kind in ('frame','roster','match-end') and packet.get('matchEnded') is True:
            event_seen=(lifecycle in self._lifecycle_ends if lifecycle is not None else
                        (self._native_end_time is not None or kind=='match-end' and
                         (not self.match_id or self._legacy_live_match==self.match_id)))
            if event_seen and packet.get('finalEvidence') == 'native-visible-match-end':
                self._native_end_evidence = packet['finalEvidence']
                side = packet.get('winningSide')
                if self._native_end_winner is None and type(side) is int and side in (2,3):
                    self._native_end_winner=side
        if kind == 'match-end':
            if packet.get('matchEnded') is True:
                self._native_end_time = now
                self._native_end_stamp = packet.get('sampledAt')
                if self._minimap_state is not None:
                    self._minimap_state.update(ended=True,visible=False)
                    self._minimap_state.pop('terminalUntil',None)
                    self._minimap_state.pop('ingameHudVisible', None)
                    self._minimap_state_time = now
            return
        if kind == 'rift':
            if 'rift' in packet:
                state = _rift_state(packet['rift'])
                if state is not None or packet['rift'] is None:
                    self._rift = state
                    self._rift_time = now if state is not None else None
            return
        if kind == 'midboss':
            if 'midBoss' in packet:
                state = _mid_boss_state(packet['midBoss'])
                if state is not None or packet['midBoss'] is None:
                    self._mid_boss = state
                    self._mid_boss_time = now if state is not None else None
            return
        if kind in ('world-feed', 'world-feed-delta'):
            events = _world_feed(packet.get('events'))
            if events is not None:
                terminal = self._lifecycle_ends.get(lifecycle) or {}
                ended_at = terminal.get('terminalSampledAt') or self._native_end_stamp
                if type(ended_at) is int:
                    events = [row for row in events if row['kind'] != 'urnDelivery' or row['at'] <= ended_at]
                if kind == 'world-feed-delta':
                    # Preserve the first confirmed event identity/time while
                    # accepting late verified details from the same native row.
                    journal = {event['id']: event for event in (self._world_events or [])}
                    for event in events:
                        prior = journal.get(event['id'])
                        if prior is not None:
                            # A real persona label can appear a tick after an
                            # anonymous IdolReturned. Correct only this precise
                            # inferred event, keeping its original lifetime.
                            if (prior.get('_fromMarker') and event['kind'] == 'urnDelivery'
                                    and not event.get('_fromMarker') and prior['at'] == event['at']
                                    and event.get('gameClock') == prior.get('gameClock')
                                    and (event.get('actor') or event.get('actorSide') not in (None, prior.get('actorSide')))):
                                prior = {k:v for k,v in prior.items()
                                         if k not in ('actor','actorSide','durationSeconds','_fromMarker')}
                            if any(key in prior and key in event and prior[key] != event[key]
                                   for key in ('kind', 'actor', 'target', 'actorSide', 'targetSide')):
                                continue
                            event = {**prior, **event, 'at': prior['at']}
                            if 'gameClock' in prior:
                                event['gameClock'] = prior['gameClock']
                        journal[event['id']] = event
                    events = list(journal.values())[-12:]
                roster = self._roster if (self._native_end_time is None and self._roster_time is not None
                                          and now - self._roster_time <= NATIVE_ROSTER_GRACE) else None
                self._display_events = _urn_deliveries(events, self._display_events, roster)
                self._world_events = events
                self._world_feed_time = now if events else None
            return
        if kind == 'roster':
            if packet.get('matchEnded') is False:
                self._native_end_time = self._native_end_stamp = None
                self._native_end_evidence = self._native_end_winner = None
            if not isinstance(packet.get('teams'), list):
                return
            if packet.get('matchEnded') is True and self._roster and self._roster.get('matchEnded') is not True:
                packet={**packet,'teams':self._roster.get('teams',packet['teams'])}
            elif packet.get('matchEnded') is True and self._roster and self._roster.get('teams'):
                packet={**packet,'teams':self._roster['teams']}
            self._roster = self._soul_readings.hold_roster(packet, now)
            self._roster_time = now
        else:
            selected = packet.get('selected')
            if selected is None and packet.get('switching') is True:
                self._soul_readings.selected = None
                # Hold the complete previous frame once while the new camera settles.
                if self._camera_switch_since is None and self._frame is not None and self._current_telemetry() is not None:
                    self._camera_switch_since = now
                return
            self._camera_switch_since = None
            hp = _health_sample(selected)
            dead = (isinstance(selected, dict) and selected.get('dead') is True
                    and isinstance(selected.get('player'), str) and 0 < len(selected['player']) <= 256
                    and selected.get('side') in (2,3) and packet.get('directorReady') is True)
            self._frame = self._soul_readings.hold_selected(packet, now) if hp else packet if dead else None
            if not hp:
                self._soul_readings.selected = None
            self._frame_time = now if self._frame is not None else None
            self._last, self._time = hp, now if hp else None
            if self._frame is None:
                self._telemetry = self._telemetry_time = None
        if self._roster is None or self._frame is None:
            return
        selected = self._frame['selected']
        details = self._roster.get('details', {})
        legacy = {'abilities': [], 'items': []}
        if (isinstance(details, dict) and details.get('player') == selected['player'] and
                details.get('selection') == self._frame.get('selection')):
            legacy.update({key: details[key] for key in legacy if key in details})
        clock = self._frame.get('gameClock')
        paused = self._frame.get('paused', self._roster.get('paused'))
        self._telemetry = {
            'version': 1,
            'gameClock': clock,
            **({'paused': paused} if type(paused) is bool else {}),
            **_boss_countdown(self._roster, clock, match_ended=self._frame.get('matchEnded') is True),
            **_patron_fields(self._roster, clock, match_ended=self._frame.get('matchEnded') is True),
            **({**_patron_fields(self._frame, clock, match_ended=self._frame.get('matchEnded') is True),
                'objectiveFrame':True} if isinstance(self._frame.get('objectiveBars'), list) else {}),
            **({'nativeObjectivesVisible': True} if self._roster.get('nativeObjectivesVisible') is True else {}),
            'teams': self._respawns.project(self._roster['teams'], clock),
            'sampledAt': self._frame.get('sampledAt'),
            'selection': self._frame.get('selection'),
            'selected': {**legacy, **selected},
        }
        self._telemetry_time = self._frame_time

    def _read_part(self, line, *, marker=PART_MARKER, fragments=None):
        fragments=self._fragments if fragments is None else fragments
        _, _, payload = line.partition(marker)
        try:
            data = json.loads(payload)
            session, sequence = data['session'], data['sequence']
            index, total, part = data['index'], data['total'], data['part']
        except (ValueError, TypeError, KeyError):
            return None
        if (not isinstance(session, str) or len(session) > 64 or type(sequence) is not int
                or type(index) is not int or type(total) is not int or not 0 <= index < total <= 36
                or not isinstance(part, str) or len(part) > 650):
            return None
        key = session, sequence
        if len(fragments) >= 4 and key not in fragments:
            del fragments[next(iter(fragments))]
        expected, parts = fragments.setdefault(key, (total, {}))
        if expected != total:
            return None
        parts[index] = part
        if len(parts) != total:
            return None
        del fragments[key]
        return parse_telemetry_line(TELEMETRY_MARKER + ''.join(parts[i] for i in range(total)))
