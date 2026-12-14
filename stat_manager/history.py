"""Durable locally observed match results, without nickname-based identity joins."""

from collections import Counter
from datetime import date, datetime, time, timedelta, timezone as utc_timezone
from math import isfinite
from pathlib import Path
from threading import RLock
from zoneinfo import ZoneInfo
import sqlite3
import json

from observer_assist.hud_sync import lan_address
from observer_assist.tournaments import confirmed_player_extras
from observer_assist.match_analytics import exact_souls
from observer_assist.tournament_result_sync import build_request

from .stat_manager import number
from .hero_names import panorama_hero_id, hero_display_name
from .database_editor import DatabaseEditor
from .series_journal import SeriesJournal,SERIES_SCHEMA


BUILD_FIELDS = ('purchaseHistory', 'loadout', 'inventoryGameSeconds', 'nativeInvestment', 'estimatedInvestment',
                'estimatedInvestmentLowerBound', 'abilitySlots', 'visibleItemIds', 'lastSeenInventory')
METRICS = ('kills', 'deaths', 'assists', 'souls', 'hero_damage', 'objective_damage',
           'healing', 'souls_per_minute')
PLAYER_FIELDS = {'hero_damage': 'heroDamage', 'objective_damage': 'objectiveDamage',
                 'souls_per_minute': 'soulsPerMinute'}


def report_inventory(row, extra):
    """Keep the original inventory and the timestamped fallback separate."""
    data = {key:row.get(key, extra.get(key)) for key in
            ('ownedItems', 'inventoryGameSeconds', 'lastSeenInventory') if key in row or key in extra}
    if row.get('broadcast_build'):
        data['ownedItems'] = json.loads(row['broadcast_build'])
    return data


def _numeric(value):
    if value is None or isinstance(value, bool):
        return None
    result = number(value)
    return result if result is not None and isfinite(result) and result >= 0 else None


def first_blood(snapshot):
    event = snapshot.get('firstBlood')
    if isinstance(event, dict) and event.get('side') in (2,3) and isinstance(event.get('name'),str) and event['name'].strip():
        seconds = _numeric(event.get('gameSeconds'))
        return {'name':event['name'], 'side':event['side'], 'gameSeconds':seconds}
    # A complete scoreboard with exactly one credited kill identifies its owner,
    # even in JSON-only mode. Its sample clock is not the time of the kill.
    teams = snapshot.get('teams')
    if not isinstance(teams,list) or len(teams)!=2 or [t.get('side') for t in teams if isinstance(t,dict)] not in ([2,3],[3,2]):
        return None
    if any(not isinstance(t.get('players'),list) or len(t['players'])!=6 for t in teams):
        return None
    rows = [(t['side'],p) for t in teams for p in t['players']]
    if any(not isinstance(p,dict) or not p.get('name') or type(p.get('kills')) is not int or p['kills']<0 for _,p in rows):
        return None
    if sum(p['kills'] for _,p in rows)==1:
        side,player=next((side,p) for side,p in rows if p['kills'])
        return {'name':player['name'],'side':side,'gameSeconds':None}


def _timestamp(value):
    if value is None:
        return datetime.now(utc_timezone.utc).timestamp()
    if isinstance(value, str):
        value = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if isinstance(value, datetime):
        return value.timestamp()
    if type(value) in (int, float) and isfinite(value):
        return float(value)
    raise ValueError('Invalid observation timestamp.')


def _account(player):
    value = player.get('accountId', player.get('_accountId'))
    if value is None:
        steam = player.get('steamId', player.get('steamId64'))
        if isinstance(steam, (int, str)) and str(steam).isdecimal():
            value = int(steam) - 76561197960265728
    if isinstance(value, bool) or not isinstance(value, (int, str)) or not str(value).isdecimal():
        return None
    value = int(value)
    return str(value) if 0 < value <= 0xffffffff else None


def _duration(snapshot):
    value = _numeric(snapshot.get('durationSeconds'))
    if value is not None:
        return value
    clock = str(snapshot.get('gameClock', ''))
    minutes, sep, seconds = clock.partition(':')
    if sep and minutes.isdecimal() and seconds.isdecimal() and int(seconds) < 60:
        return int(minutes) * 60 + int(seconds)
    return None


class HistoryStore(DatabaseEditor,SeriesJournal):
    def __init__(self, path, *, timezone=None):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.timezone = ZoneInfo(timezone) if isinstance(timezone, str) else timezone
        self._lock = RLock()
        self._db = sqlite3.connect(self.path, check_same_thread=False, timeout=10)
        self._db.row_factory = sqlite3.Row
        version = self._db.execute('PRAGMA user_version').fetchone()[0]
        if version > 7:
            self._db.close()
            raise ValueError('This history database requires a newer application version.')
        self._db.execute('PRAGMA foreign_keys=ON')
        self._db.execute('PRAGMA journal_mode=WAL')
        # Additive v6 protects local tournament suppression from older DSM writers. Copy
        # the pre-migration database, including WAL, before changing schema.
        if version < 7 and self._db.execute("SELECT 1 FROM sqlite_master WHERE type='table'").fetchone():
            try:
                with self._db:
                    self._db.execute('BEGIN IMMEDIATE')
                    self._edit_backup()
            except BaseException:
                self._db.close()
                raise
        with self._db:
            self._db.executescript('''
                CREATE TABLE IF NOT EXISTS hud_final_matches (
                    match_id TEXT PRIMARY KEY, observed_at REAL NOT NULL, payload TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS final_api_pause (
                    singleton INTEGER PRIMARY KEY CHECK(singleton=1),
                    retry_at REAL NOT NULL, http_status INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS final_steam_lookup (
                    singleton INTEGER PRIMARY KEY CHECK(singleton=1),
                    next_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS broadcast_match_cursor (
                    singleton INTEGER PRIMARY KEY CHECK(singleton=1),
                    match_id TEXT NOT NULL, sampled_at INTEGER
                );
                CREATE TABLE IF NOT EXISTS broadcast_source_cursor (
                    slot INTEGER PRIMARY KEY CHECK(slot>0), match_id TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS history_verified_finals (match_id TEXT PRIMARY KEY);
                CREATE TABLE IF NOT EXISTS history_bound_finals (match_id TEXT PRIMARY KEY);
                CREATE TABLE IF NOT EXISTS history_bound_retractions (match_id TEXT PRIMARY KEY);
                CREATE TABLE IF NOT EXISTS history_retracted_finals (
                    match_id TEXT PRIMARY KEY, observed_at REAL NOT NULL, payload TEXT
                );
                CREATE TABLE IF NOT EXISTS hud_intermediate_matches (
                    digest TEXT PRIMARY KEY, match_id TEXT NOT NULL,
                    observed_at REAL NOT NULL, payload TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS intermediate_match_id ON hud_intermediate_matches(match_id, observed_at);
                CREATE TABLE IF NOT EXISTS matches (
                    match_id TEXT PRIMARY KEY, first_observed REAL NOT NULL,
                    last_observed REAL NOT NULL, started_at REAL, season TEXT NOT NULL DEFAULT '',
                    final INTEGER NOT NULL DEFAULT 0, winning_side INTEGER, duration_seconds REAL,
                    sampled_at REAL, result_source TEXT NOT NULL DEFAULT ''
                );
                CREATE TABLE IF NOT EXISTS players (
                    identity TEXT PRIMARY KEY, account_id TEXT, name TEXT NOT NULL,
                    last_seen REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS nicknames (
                    identity TEXT NOT NULL REFERENCES players(identity), name TEXT NOT NULL,
                    PRIMARY KEY (identity, name)
                );
                CREATE TABLE IF NOT EXISTS player_results (
                    match_id TEXT NOT NULL REFERENCES matches(match_id), side INTEGER NOT NULL,
                    slot INTEGER NOT NULL, identity TEXT NOT NULL REFERENCES players(identity),
                    name TEXT NOT NULL, hero_id TEXT,
                    kills REAL, deaths REAL, assists REAL, souls REAL, hero_damage REAL,
                    objective_damage REAL, healing REAL, souls_per_minute REAL,
                    PRIMARY KEY (match_id, identity)
                );
                CREATE INDEX IF NOT EXISTS match_period ON matches(first_observed, season, final);
                CREATE INDEX IF NOT EXISTS result_identity ON player_results(identity, hero_id);
                CREATE TABLE IF NOT EXISTS tournaments (
                    id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE COLLATE NOCASE
                );
                CREATE TABLE IF NOT EXISTS tournament_scoring (
                    tournament_id INTEGER PRIMARY KEY REFERENCES tournaments(id) ON DELETE CASCADE,
                    win_points INTEGER NOT NULL, loss_points INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS tournament_teams (
                    id INTEGER PRIMARY KEY, tournament_id INTEGER NOT NULL REFERENCES tournaments(id),
                    name TEXT NOT NULL COLLATE NOCASE, UNIQUE(tournament_id, name), UNIQUE(tournament_id, id)
                );
                CREATE TABLE IF NOT EXISTS tournament_rosters (
                    tournament_id INTEGER NOT NULL, team_id INTEGER NOT NULL, account_id TEXT NOT NULL,
                    PRIMARY KEY(tournament_id, account_id),
                    FOREIGN KEY(tournament_id, team_id) REFERENCES tournament_teams(tournament_id, id)
                );
                CREATE TABLE IF NOT EXISTS tournament_sheet_rosters (
                    tournament_id INTEGER NOT NULL, team_id INTEGER NOT NULL,
                    nick_key TEXT NOT NULL, nickname TEXT NOT NULL, account_id TEXT,
                    PRIMARY KEY(tournament_id, team_id, nick_key), UNIQUE(tournament_id, account_id),
                    FOREIGN KEY(tournament_id, team_id) REFERENCES tournament_teams(tournament_id,id) ON DELETE CASCADE
                );
                CREATE INDEX IF NOT EXISTS sheet_roster_team ON tournament_sheet_rosters(tournament_id,team_id);
                CREATE TABLE IF NOT EXISTS match_intake_context (
                    match_id TEXT PRIMARY KEY, tournament_id INTEGER NOT NULL DEFAULT 0,
                    season TEXT NOT NULL DEFAULT ''
                );
                CREATE TABLE IF NOT EXISTS tournament_matches (
                    match_id TEXT PRIMARY KEY REFERENCES matches(match_id),
                    tournament_id INTEGER NOT NULL REFERENCES tournaments(id),
                    amber_team_id INTEGER, sapphire_team_id INTEGER, manual INTEGER NOT NULL DEFAULT 0,
                    FOREIGN KEY(tournament_id, amber_team_id) REFERENCES tournament_teams(tournament_id, id),
                    FOREIGN KEY(tournament_id, sapphire_team_id) REFERENCES tournament_teams(tournament_id, id),
                    CHECK(amber_team_id IS NULL OR sapphire_team_id IS NULL OR amber_team_id <> sapphire_team_id)
                );
                CREATE INDEX IF NOT EXISTS tournament_pair ON tournament_matches(tournament_id, amber_team_id,
                    sapphire_team_id);
                CREATE TABLE IF NOT EXISTS hud_gold_tournaments (
                    source_id TEXT PRIMARY KEY, local_id INTEGER NOT NULL UNIQUE REFERENCES tournaments(id),
                    payload TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS hud_gold_teams (
                    tournament_id TEXT NOT NULL REFERENCES hud_gold_tournaments(source_id),
                    source_id TEXT NOT NULL, local_id INTEGER NOT NULL UNIQUE REFERENCES tournament_teams(id),
                    PRIMARY KEY(tournament_id,source_id)
                );
                CREATE TABLE IF NOT EXISTS hud_gold_players (
                    tournament_id TEXT NOT NULL REFERENCES hud_gold_tournaments(source_id),
                    source_id TEXT NOT NULL, identity TEXT NOT NULL REFERENCES players(identity),
                    PRIMARY KEY(tournament_id,source_id)
                );
                CREATE TABLE IF NOT EXISTS hud_gold_history (
                    match_id TEXT PRIMARY KEY REFERENCES matches(match_id), payload TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS hud_live_match_context (
                    match_id TEXT PRIMARY KEY,
                    tournament_id INTEGER NOT NULL REFERENCES tournaments(id),
                    amber_team_id INTEGER NOT NULL,
                    sapphire_team_id INTEGER NOT NULL,
                    players TEXT NOT NULL,
                    FOREIGN KEY(tournament_id,amber_team_id) REFERENCES tournament_teams(tournament_id,id),
                    FOREIGN KEY(tournament_id,sapphire_team_id) REFERENCES tournament_teams(tournament_id,id),
                    CHECK(amber_team_id<>sapphire_team_id)
                );
                CREATE TABLE IF NOT EXISTS history_local_changes (
                    match_id TEXT PRIMARY KEY, action TEXT NOT NULL CHECK(action IN ('edited','deleted','hidden')), changed_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS history_gold_corrections (
                    match_id TEXT PRIMARY KEY REFERENCES matches(match_id) ON DELETE CASCADE,
                    original TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS history_hidden_tournaments (
                    tournament_id INTEGER PRIMARY KEY REFERENCES tournaments(id) ON DELETE CASCADE,
                    hidden_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS history_cleared_matches (
                    match_id TEXT PRIMARY KEY REFERENCES matches(match_id) ON DELETE CASCADE,
                    hidden_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS hud_unidentified_results (
                    match_id TEXT NOT NULL REFERENCES matches(match_id) ON DELETE CASCADE,
                    identity TEXT NOT NULL, payload TEXT NOT NULL, confirmed_identity TEXT,
                    PRIMARY KEY(match_id, identity)
                );
                CREATE TABLE IF NOT EXISTS tournament_result_outbox (
                    match_id TEXT PRIMARY KEY REFERENCES matches(match_id), request_id TEXT NOT NULL UNIQUE,
                    address TEXT NOT NULL, port INTEGER NOT NULL, request TEXT NOT NULL, receipt TEXT
                );
            ''')
            columns = {row[1] for row in self._db.execute('PRAGMA table_info(matches)')}
            for column,kind in [('first_blood_player','TEXT'),('first_blood_side','INTEGER'),('first_blood_seconds','REAL')]:
                if column not in columns:
                    self._db.execute(f'ALTER TABLE matches ADD COLUMN {column} {kind}')
            if 'broadcast_build' not in {row[1] for row in self._db.execute('PRAGMA table_info(player_results)')}:
                self._db.execute('ALTER TABLE player_results ADD COLUMN broadcast_build TEXT')
            if 'build_details' not in {row[1] for row in self._db.execute('PRAGMA table_info(player_results)')}:
                self._db.execute('ALTER TABLE player_results ADD COLUMN build_details TEXT')
            if 'hero_name' not in {row[1] for row in self._db.execute('PRAGMA table_info(player_results)')}:
                self._db.execute('ALTER TABLE player_results ADD COLUMN hero_name TEXT')
            if 'souls_game_seconds' not in {row[1] for row in self._db.execute('PRAGMA table_info(player_results)')}:
                self._db.execute('ALTER TABLE player_results ADD COLUMN souls_game_seconds REAL')
            unresolved = self._db.execute("""SELECT DISTINCT hero_name FROM player_results
                WHERE hero_id IS NULL AND hero_name IS NOT NULL AND match_id NOT IN (SELECT match_id FROM history_local_changes)""").fetchall()
            for (name,) in unresolved:
                ident = panorama_hero_id(name)
                if ident is not None:
                    self._db.execute("""UPDATE player_results SET hero_id=? WHERE hero_name=?
                        AND hero_id IS NULL AND hero_name IS NOT NULL AND match_id NOT IN (SELECT match_id FROM history_local_changes)""", (str(ident), name))
            if 'result_source' not in columns:
                self._db.execute("ALTER TABLE matches ADD COLUMN result_source TEXT NOT NULL DEFAULT ''")
                self._db.execute("UPDATE matches SET result_source='source' WHERE final=1")
            # Additive optional metadata; older builds can still read every map.
            self._db.executescript(SERIES_SCHEMA)
            self._db.execute('PRAGMA user_version=7')

    def final_api_pause(self):
        """The server's Retry-After survives application restarts."""
        with self._lock:
            row=self._db.execute('SELECT retry_at,http_status FROM final_api_pause WHERE singleton=1').fetchone()
            return (row['retry_at'],row['http_status']) if row else (0,0)

    def remember_final_api_pause(self,retry_at,status):
        with self._lock,self._db:
            self._db.execute('INSERT INTO final_api_pause VALUES(1,?,?) ON CONFLICT(singleton) DO UPDATE SET retry_at=excluded.retry_at,http_status=excluded.http_status WHERE excluded.retry_at>final_api_pause.retry_at',
                             (retry_at,status))
            return self.final_api_pause()

    def reserve_final_steam_lookup(self,now):
        """At most one potentially uncached Steam lookup per 21 minutes."""
        with self._lock,self._db:
            self._db.execute('BEGIN IMMEDIATE')
            row=self._db.execute('SELECT next_at FROM final_steam_lookup WHERE singleton=1').fetchone()
            if row and row['next_at']>now:return False
            self._db.execute('INSERT INTO final_steam_lookup VALUES(1,?) ON CONFLICT(singleton) DO UPDATE SET next_at=excluded.next_at',
                             (now+1260,))
            return True

    def register_match_intake(self, match_ids, tournament_id, season):
        """Freeze the original operator context, independently of final arrival."""
        ids = tuple(dict.fromkeys(str(ident) for ident in match_ids))
        with self._lock, self._db:
            for ident in ids:
                existing=self._db.execute('''SELECT m.season,tm.tournament_id FROM matches m
                    LEFT JOIN tournament_matches tm USING(match_id)
                    WHERE m.match_id=?''',(ident,)).fetchone()
                context=(existing['tournament_id'] or 0,existing['season']) if existing else (
                    int(tournament_id or 0),str(season or '').strip())
                self._db.execute('INSERT OR IGNORE INTO match_intake_context VALUES(?,?,?)',(ident,*context))

    def _reconcile_match_intake(self, active_ids):
        """Queue ownership is represented by the persisted global list.

        Keep registrations with any stored match or HUD archive evidence.
        Discard only unused registrations absent from the authoritative list.
        """
        active=set(map(str,active_ids))
        unused=self._db.execute("""SELECT i.match_id FROM match_intake_context i
            WHERE NOT EXISTS(SELECT 1 FROM matches m WHERE m.match_id=i.match_id)
            AND NOT EXISTS(SELECT 1 FROM hud_final_matches f WHERE f.match_id=i.match_id)
            AND NOT EXISTS(SELECT 1 FROM hud_intermediate_matches p WHERE p.match_id=i.match_id)""").fetchall()
        stale=[(r['match_id'],) for r in unused if r['match_id'] not in active]
        self._db.executemany('DELETE FROM match_intake_context WHERE match_id=?',stale)
        return len(stale)

    def reconcile_match_intake(self, active_ids):
        with self._lock,self._db:
            self._db.execute('BEGIN IMMEDIATE')
            return self._reconcile_match_intake(active_ids)

    def revise_match_intake(self, old, new, tournament_id, season, *, active_ids=None):
        """Replace a queued ID using its frozen intake scope. Never delete a match."""
        old=str(old)
        with self._lock,self._db:
            self._db.execute('BEGIN IMMEDIATE')
            prior=self._db.execute('SELECT tournament_id,season FROM match_intake_context WHERE match_id=?',(old,)).fetchone()
            context=(prior['tournament_id'],prior['season']) if prior else (int(tournament_id or 0),str(season or '').strip())
            if new:
                new=str(new)
                existing=self._db.execute("""SELECT m.season,tm.tournament_id FROM matches m
                    LEFT JOIN tournament_matches tm USING(match_id) WHERE m.match_id=?""",(new,)).fetchone()
                target=(existing['tournament_id'] or 0,existing['season']) if existing else context
                self._db.execute('INSERT OR IGNORE INTO match_intake_context VALUES(?,?,?)',(new,*target))
            # Forget a mistaken, unused registration; a saved match's context remains immutable.
            self._db.execute('''DELETE FROM match_intake_context WHERE match_id=?
                AND NOT EXISTS(SELECT 1 FROM matches WHERE match_id=?)
                AND NOT EXISTS(SELECT 1 FROM hud_final_matches WHERE match_id=?)
                AND NOT EXISTS(SELECT 1 FROM hud_intermediate_matches WHERE match_id=?)''',(old,old,old,old))
            if active_ids is not None:
                self._reconcile_match_intake(active_ids)

    def tournament_stages(self, tournament_id):
        with self._lock:
            return [row[0] for row in self._db.execute(
                """SELECT DISTINCT m.season FROM matches m JOIN tournament_matches tm USING(match_id)
                   WHERE tm.tournament_id=? AND m.season<>'' ORDER BY m.season""", (tournament_id,))]

    def capture_context(self, match_id, fallback):
        """Resolve scope once per exact match; never transfer an existing match."""
        with self._lock:
            row = self._db.execute("""SELECT COALESCE(tm.tournament_id,0), m.season
                FROM matches m LEFT JOIN tournament_matches tm USING(match_id)
                WHERE m.match_id=?""", (str(match_id),)).fetchone()
            if row is None:
                row = self._db.execute("SELECT tournament_id,season FROM match_intake_context WHERE match_id=?",
                                       (str(match_id),)).fetchone()
            return tuple(row) if row is not None else fallback

    def match_intake_contexts(self, match_ids):
        with self._lock:
            result = {}
            for ident in match_ids:
                row = self._db.execute(
                    'SELECT tournament_id,season FROM match_intake_context WHERE match_id=?',
                    (str(ident),)).fetchone()
                if row is not None:
                    result[str(ident)] = (row['tournament_id'], row['season'])
            return result

    def save_final_matches(self, records):
        """Save game-confirmed snapshots independently of history/tournament results."""
        from .stat_manager import validate_final_matches_page
        from observer_assist.match_lifecycle import bound_final, VERIFIED_END
        if not records:
            return 0
        validate_final_matches_page({'version': 1, 'archiveId': '0' * 32, 'nextCursor': records[-1]['revision'],
                                     'records': records}, 0)
        changed = 0
        with self._lock, self._db:
            for record in records:
                snapshot, stamp = record['snapshot'], record['observedAt']
                ident = snapshot['matchId']
                if self._db.execute('SELECT 1 FROM history_retracted_finals WHERE match_id=?',(ident,)).fetchone() and (
                        snapshot.get('finalEvidence')!=VERIFIED_END or self._db.execute(
                            'SELECT 1 FROM history_bound_retractions WHERE match_id=?',(ident,)).fetchone() and not bound_final(snapshot)):
                    continue
                old = self._db.execute('SELECT observed_at, payload FROM hud_final_matches WHERE match_id=?',
                                       (ident,)).fetchone()
                if old and stamp < old['observed_at']:
                    continue
                # Preserve the game-confirmed result and roster if a different
                # source supplies only a terminal flag for the same match.
                if old:
                    prior = json.loads(old['payload'])
                    if prior.get('verifiedPlayerTotals') and not snapshot.get('verifiedPlayerTotals'):
                        continue
                    stronger=bound_final(snapshot) and not bound_final(prior)
                    if bound_final(prior) and not bound_final(snapshot) or (
                            prior.get('finalEvidence')==VERIFIED_END and snapshot.get('finalEvidence')!=VERIFIED_END):
                        continue
                    if stronger:
                        self._db.execute('INSERT OR IGNORE INTO history_retracted_finals VALUES(?,?,?)',(ident,stamp,old['payload']))
                        self._db.execute('INSERT OR IGNORE INTO history_bound_retractions VALUES(?)',(ident,))
                    if not snapshot['teams'] and prior['teams']:
                        snapshot = {**snapshot, 'teams': prior['teams']}
                    if not stronger and prior.get('winningSide') is not None:
                        snapshot = {**snapshot, 'winningSide': prior['winningSide']}
                    if bound_final(prior) and prior.get('terminalGameClock') is not None:
                        snapshot={**snapshot,'terminalGameClock':prior['terminalGameClock'],'gameClock':prior['terminalGameClock']}
                raw = json.dumps(snapshot, ensure_ascii=False, allow_nan=False, separators=(',', ':'), sort_keys=True)
                if old and old['payload'] == raw:
                    continue
                self._db.execute("""INSERT INTO hud_final_matches VALUES(?, ?, ?)
                    ON CONFLICT(match_id) DO UPDATE SET observed_at=excluded.observed_at,
                    payload=excluded.payload""", (ident, stamp, raw))
                changed += 1
        return changed

    def ingest_game_final_matches(self, records):
        """Automatic HUD archive catch-up, without altering the current live stream.

        Save the original independently first. Recover ordinary history using
        the durable native end (not an operator/tournament result). Use the
        winning stored revision so a replay of an older page cannot regress
        a completed match. Retrying after a history write failure is safe.
        """
        changed = self.save_final_matches(records)
        for match_id in dict.fromkeys(record['snapshot']['matchId'] for record in records):
            with self._lock:
                row = self._db.execute('SELECT observed_at, payload FROM hud_final_matches WHERE match_id=?',
                                       (match_id,)).fetchone()
            if row is not None:
                # Existing local corrections and authoritative Gold results
                # are protected by record_match's transaction. Do not assign
                # offline matches to the currently selected tournament.
                changed += self.record_match(json.loads(row['payload']), observed_at=row['observed_at'])
        return changed

    def ingest_intermediate_matches(self, records):
        """Archive explicit incomplete checkpoints, including while DSM was offline."""
        from hashlib import sha256
        from .stat_manager import validate_intermediate_matches_page
        if not records:
            return 0
        validate_intermediate_matches_page({'version':1,'archiveId':'0'*32,
                                            'nextCursor':records[-1]['revision'],'records':records},0)
        changed=0
        with self._lock,self._db:
            for record in records:
                snapshot,stamp=record['snapshot'],record['observedAt']
                if snapshot.get('checkpointKind')=='legacy-final-retraction':
                    continue  # system retraction is not an operator checkpoint
                raw=json.dumps(snapshot,ensure_ascii=False,allow_nan=False,sort_keys=True,separators=(',',':'))
                digest=sha256(raw.encode('utf-8')).hexdigest()
                changed+=self._db.execute('INSERT OR IGNORE INTO hud_intermediate_matches VALUES(?,?,?,?)',
                                          (digest,snapshot['matchId'],stamp,raw)).rowcount
        # A retry after interruption may have saved the archive but not the
        # comparison row. Always retry projection, with record_match's guards
        # against older data, final outcomes, and local corrections.
        for record in records:
            changed+=self.record_match(record['snapshot'],observed_at=record['observedAt'])
        return changed

    def intermediate_matches(self, match_id=None):
        with self._lock:
            rows=self._db.execute('SELECT match_id,observed_at,payload FROM hud_intermediate_matches '+
                                 ('WHERE match_id=? ' if match_id is not None else '')+
                                 'ORDER BY observed_at DESC, digest',
                                 (str(match_id),) if match_id is not None else ()).fetchall()
        return [{'matchId':row['match_id'],'observedAt':row['observed_at'],
                 'snapshot':json.loads(row['payload'])} for row in rows]

    def observe_broadcast_match(self, match_id, sampled_at=None, *, force=False):
        """Latch the accepted live-stream identity, independently of archive imports."""
        if not isinstance(match_id, str) or not match_id.isascii() or not match_id.isdecimal() or len(match_id)>20:
            return
        sampled_at = sampled_at if type(sampled_at) is int and sampled_at>0 else None
        with self._lock:
            previous = self._db.execute(
                'SELECT match_id, sampled_at FROM broadcast_match_cursor WHERE singleton=1').fetchone()
            if previous and (previous['match_id']==match_id or
                    not force and sampled_at is not None and previous['sampled_at'] is not None and sampled_at<previous['sampled_at']):
                return
            with self._db:
                self._db.execute('INSERT OR REPLACE INTO broadcast_match_cursor VALUES(1,?,?)',
                                 (match_id, sampled_at))

    def known_account_names(self, accounts):
        ids=tuple(dict.fromkeys(str(a) for a in accounts))
        if not ids:
            return {}
        with self._lock:
            rows=self._db.execute('SELECT account_id,name FROM players WHERE account_id IN ('+
                                  ','.join('?' for _ in ids)+')',ids).fetchall()
            return {r['account_id']:r['name'] for r in rows if r['name']!=f"Steam #{r['account_id']}"}

    def observe_broadcast_source(self, slot, match_id):
        if type(slot) is not int or slot<1 or not isinstance(match_id,str) or not match_id.isascii() or not match_id.isdecimal() or len(match_id)>20:
            return
        with self._lock, self._db:
            self._db.execute("""INSERT INTO broadcast_source_cursor VALUES(?,?) ON CONFLICT(slot)
                DO UPDATE SET match_id=excluded.match_id WHERE match_id<>excluded.match_id""",(slot,match_id))

    def broadcast_source_match_id(self,slot):
        with self._lock:
            row=self._db.execute('SELECT match_id FROM broadcast_source_cursor WHERE slot=?',(slot,)).fetchone()
            return row['match_id'] if row else None

    def broadcast_match_id(self):
        """The current match owns the permanent final feed, even before its final exists."""
        with self._lock:
            current = self._db.execute('SELECT match_id FROM broadcast_match_cursor WHERE singleton=1').fetchone()
            if current:
                return current['match_id']
            where, values = self._filter(include_incomplete=True)
            row = self._db.execute(f"""SELECT m.match_id FROM matches m
                LEFT JOIN tournament_matches tm USING(match_id)
                WHERE {where} AND EXISTS (SELECT 1 FROM player_results r WHERE r.match_id=m.match_id)
                ORDER BY COALESCE(m.started_at,m.first_observed) DESC, m.first_observed DESC, m.match_id DESC
                LIMIT 1""", values).fetchone()
            return row['match_id'] if row else None

    def final_matches(self, match_id=None):
        with self._lock:
            rows = self._db.execute('SELECT match_id, observed_at, payload FROM hud_final_matches '+
                                    ('WHERE match_id=? ' if match_id is not None else '')+
                                    'ORDER BY observed_at DESC, match_id DESC',
                                    (str(match_id),) if match_id is not None else ()).fetchall()
            return [{'matchId': row['match_id'], 'observedAt': row['observed_at'],
                     'snapshot': json.loads(row['payload'])} for row in rows]

    def _final_file_status(self, snapshot):
        from .final_match_file import canonical_final_snapshot
        existing = self._db.execute('SELECT payload FROM hud_final_matches WHERE match_id=?',
                                    (snapshot['matchId'],)).fetchone()
        if existing is None:
            return 'new'
        return ('duplicate' if canonical_final_snapshot(json.loads(existing['payload'])) ==
                canonical_final_snapshot(snapshot) else 'conflict')

    def preview_final_match_file(self, document):
        """Read-only preview; no effects on the live, tournament or final archive."""
        from .final_match_file import validate_final_match_file
        record = validate_final_match_file(document)['records'][0]
        snapshot = record['snapshot']
        with self._lock:
            return {'matchId': snapshot['matchId'], 'status': self._final_file_status(snapshot)}

    def import_final_match_file(self, document):
        """Insert a manually selected final once; never replace an existing different final."""
        from .final_match_file import canonical_final_snapshot, validate_final_match_file
        record = validate_final_match_file(document)['records'][0]
        snapshot, stamp = record['snapshot'], record['observedAt']
        with self._lock, self._db:
            status = self._final_file_status(snapshot)
            if status == 'duplicate':
                return 0
            if status == 'conflict':
                raise ValueError('Финальный снимок с таким ID уже содержит другие данные. Сохранённый снимок не изменён.')
            inserted = self._db.execute('INSERT OR IGNORE INTO hud_final_matches VALUES(?, ?, ?)',
                                        (snapshot['matchId'], stamp, canonical_final_snapshot(snapshot)))
            if inserted.rowcount:
                return 1
            # Also protect against a second process sharing the database
            # between read-only preview and the actual insert.
            if self._final_file_status(snapshot) == 'duplicate':
                return 0
            raise ValueError('Финальный снимок с таким ID уже содержит другие данные. Сохранённый снимок не изменён.')

    def record_match(self, snapshot, *, season='', observed_at=None, tournament_id=0, _on_record=None):
        if not isinstance(snapshot, dict) or not snapshot.get('matchId'):
            return 0
        match_id = str(snapshot['matchId'])
        teams = snapshot.get('teams')
        if not isinstance(teams, list):
            teams = []
        records = []
        for team in teams:
            if not isinstance(team, dict) or team.get('side') not in (2, 3):
                continue
            for slot, player in enumerate((team.get('players') or [])[:6]):
                if isinstance(player, dict) and player.get('name'):
                    records.append((team['side'], slot, player))
        stamp = _timestamp(observed_at)
        started = snapshot.get('startedAt', snapshot.get('startTime'))
        try:
            started = _timestamp(started) if started is not None else None
        except (ValueError, OverflowError, OSError):
            started = None
        native_end = snapshot.get('matchEnded') is True
        final = snapshot.get('final') is True or native_end
        winner = snapshot.get('winningSide')
        winner = winner if final and type(winner) is int and winner in (2,3) else None
        duration = _duration(snapshot)
        sampled = _numeric(snapshot.get('sampledAt'))
        with self._lock, self._db:
            self._db.execute('BEGIN IMMEDIATE')
            if self._db.execute('SELECT 1 FROM history_local_changes WHERE match_id=? UNION ALL '
                                'SELECT 1 FROM history_cleared_matches WHERE match_id=?',
                                (match_id, match_id)).fetchone():
                return 0
            intake = self._db.execute('SELECT tournament_id,season FROM match_intake_context WHERE match_id=?',
                                      (match_id,)).fetchone()
            if intake is not None:
                tournament_id, season = intake['tournament_id'], intake['season']
            existing = self._db.execute('SELECT final, winning_side, result_source, duration_seconds, sampled_at, last_observed FROM matches WHERE match_id=?',
                                        (match_id,)).fetchone()
            if existing and existing['final'] and self._authoritative_match(match_id):
                return 0
            if existing and existing['final'] and not snapshot.get('verifiedPlayerTotals') and self._db.execute(
                    "SELECT 1 FROM hud_final_matches WHERE match_id=? AND json_extract(payload,'$.verifiedPlayerTotals')=1",
                    (match_id,)).fetchone():
                return 0
            if not records and not (existing and final):
                return 0
            from observer_assist.match_lifecycle import VERIFIED_END, BOUND_END, OFFICIAL_END, bound_final, resumes_legacy_final
            verified = native_end and snapshot.get('finalEvidence')==VERIFIED_END
            bound=native_end and bound_final(snapshot)
            had_bound=bool(self._db.execute('SELECT 1 FROM history_bound_finals WHERE match_id=?',(match_id,)).fetchone())
            had_verified=bool(self._db.execute('SELECT 1 FROM history_verified_finals WHERE match_id=?',(match_id,)).fetchone())
            if final and self._db.execute(
                    'SELECT 1 FROM history_retracted_finals WHERE match_id=?',(match_id,)).fetchone() and (
                        not verified or self._db.execute(
                            'SELECT 1 FROM history_bound_retractions WHERE match_id=?',(match_id,)).fetchone() and not bound):
                return 0
            replacing_unbound=bool(existing and existing['final'] and bound and not had_bound and existing['result_source']=='source')
            if existing and existing['final'] and not final:
                if existing['result_source']!='source' or had_bound:
                    return 0
                archive = self._db.execute('SELECT payload FROM hud_final_matches WHERE match_id=?',(match_id,)).fetchone()
                prior = {'matchId':match_id,'final':True,'winningSide':existing['winning_side'],
                         'durationSeconds':existing['duration_seconds'],'sampledAt':existing['sampled_at'],
                         'finalEvidence':VERIFIED_END if had_verified else None}
                if archive:
                    raw_prior=json.loads(archive['payload'])
                    prior['finalEvidence']=raw_prior.get('finalEvidence') or prior['finalEvidence']
                    prior['matchBinding']=raw_prior.get('matchBinding')
                if not resumes_legacy_final(prior,snapshot):
                    return 0
                self._db.execute('INSERT OR REPLACE INTO history_retracted_finals VALUES(?,?,?)',
                                 (match_id,stamp,archive['payload'] if archive else json.dumps(prior)))
                if had_verified or existing['winning_side'] is not None:
                    self._db.execute('INSERT OR IGNORE INTO history_bound_retractions VALUES(?)',(match_id,))
                self._db.execute('DELETE FROM hud_final_matches WHERE match_id=?',(match_id,))
                self._db.execute('DELETE FROM history_verified_finals WHERE match_id=?',(match_id,))
                self._db.execute("UPDATE matches SET final=0,winning_side=NULL,result_source='' WHERE match_id=?",(match_id,))
                stamp=max(stamp,existing['last_observed'])
            if final and ((had_bound and not bound) or (had_verified and not verified)):
                return 0
            if replacing_unbound:
                # Exact match-bound terminal (or official completed metadata)
                # is stronger than the old unbound native winner and clock.
                # Scope strictly to automatic source records; operator/Gold
                # and local edits were guarded above.
                self._db.execute("UPDATE matches SET winning_side=NULL WHERE match_id=?",(match_id,))
                stamp=max(stamp,existing['last_observed'])
                if sampled is not None and existing['sampled_at'] is not None:
                    sampled=max(sampled,existing['sampled_at'])
            if bound:
                self._db.execute('INSERT OR IGNORE INTO history_bound_finals VALUES(?)',(match_id,))
            if verified:
                self._db.execute('INSERT OR IGNORE INTO history_verified_finals VALUES(?)',(match_id,))
            if bound and had_bound and existing and existing['duration_seconds'] is not None:
                duration=existing['duration_seconds']
            # The first actual bound terminal clock may be below the stale
            # postgame display previously stored. Correct it exactly.
            if bound and existing and not had_bound and duration is not None:
                self._db.execute('UPDATE matches SET duration_seconds=? WHERE match_id=?',(duration,match_id))
            older_clock = (existing and not (bound and not had_bound) and duration is not None and existing['duration_seconds'] is not None and
                           duration<existing['duration_seconds'])
            older_sample = (existing and (stamp<existing['last_observed'] or
                            sampled is not None and existing['sampled_at'] is not None and sampled<existing['sampled_at']))
            if existing and (older_clock or older_sample):
                # A spectator rejoining the same ID may first see old/zero
                # clock and stale counters. Only an actual native end marker
                # can finalize this observation without replacing its stats.
                if native_end and (not existing['final'] or existing['winning_side'] is None and winner is not None):
                    self._db.execute("""UPDATE matches SET final=1,
                        winning_side=COALESCE(winning_side,?),
                        result_source=CASE WHEN result_source='operator' THEN 'operator' ELSE 'source' END,
                        last_observed=MAX(last_observed,?) WHERE match_id=?""",
                        (winner,stamp,match_id))
                    return 1
                if final and winner is not None and not records and not existing['final'] and older_sample and not older_clock:
                    self._db.execute("UPDATE matches SET final=1, winning_side=?, result_source='source' WHERE match_id=?",
                                     (winner, match_id))
                return 0
            self._db.execute('''
                INSERT INTO matches (match_id, first_observed, last_observed, started_at, season,
                                     final, winning_side, duration_seconds, sampled_at, result_source)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(match_id) DO UPDATE SET
                    last_observed=MAX(matches.last_observed, excluded.last_observed),
                    started_at=COALESCE(excluded.started_at, matches.started_at),
                    season=CASE WHEN matches.season='' THEN excluded.season ELSE matches.season END,
                    final=MAX(matches.final, excluded.final),
                    winning_side=CASE WHEN matches.final=1 AND (matches.result_source='operator' OR
                            (matches.winning_side IS NOT NULL AND EXISTS (
                                SELECT 1 FROM history_verified_finals WHERE match_id=matches.match_id)))
                        THEN matches.winning_side ELSE COALESCE(excluded.winning_side, matches.winning_side) END,
                    duration_seconds=COALESCE(excluded.duration_seconds, matches.duration_seconds),
                    sampled_at=COALESCE(excluded.sampled_at, matches.sampled_at),
                    result_source=CASE WHEN matches.result_source='operator' AND matches.final=1 THEN 'operator'
                        WHEN excluded.winning_side IS NOT NULL THEN 'source'
                        WHEN excluded.final=1 AND matches.result_source='' THEN 'source'
                        ELSE matches.result_source END
            ''', (match_id, stamp, stamp, started, season, final, winner, duration, sampled,
                  'source' if final else ''))
            blood=first_blood(snapshot)
            if blood:
                self._db.execute('''UPDATE matches SET first_blood_player=?,first_blood_side=?,first_blood_seconds=?
                    WHERE match_id=? AND (first_blood_player IS NULL OR (first_blood_seconds IS NULL AND ? IS NOT NULL))''',
                    (blood['name'],blood['side'],blood['gameSeconds'],match_id,blood['gameSeconds']))
            if not existing and tournament_id:
                self._db.execute('''INSERT INTO tournament_matches (match_id, tournament_id)
                    SELECT ?, id FROM tournaments WHERE id=?''', (match_id, tournament_id))
            from .live_tournament import bind_recorded_match, context_accounts
            bind_recorded_match(self,match_id)
            verified_accounts=context_accounts(self,match_id,records)
            incoming_heroes=Counter((side,str(p.get('heroId'))) for side,_,p in records
                                    if type(p.get('heroId')) is int and p['heroId']>0)
            for side, slot, player in records:
                account = _account(player) or verified_accounts.get((side,slot))
                identity = f'account:{account}' if account else f'unknown:{match_id}:{side}:{slot}'
                name = str(player['name'])
                # An omitted ID must not erase an identity already confirmed for
                # this match/slot. Both name and hero corroborate the association.
                prior = self._db.execute('''SELECT r.*, p.account_id FROM player_results r
                    JOIN players p USING(identity) WHERE match_id=? AND side=? AND slot=?''',
                    (match_id, side, slot)).fetchall()
                compatible = [row for row in prior if row['name'] == name and
                              (player.get('heroId') is None or row['hero_id'] is None or
                               str(player['heroId']) == row['hero_id'])]
                same_name = self._db.execute('''SELECT COUNT(DISTINCT identity) FROM player_results
                    WHERE match_id=? AND name=?''', (match_id, name)).fetchone()[0]
                if account is None and player.get('heroId') is None and same_name > 1:
                    compatible = []
                if account is None and len(compatible) == 1 and compatible[0]['account_id']:
                    account = compatible[0]['account_id']
                    identity = compatible[0]['identity']
                # A full terminal screen may substitute anonymous labels for actual
                # players. Do not append a second occupant over a confirmed account.
                if final and account is None and any(row['account_id'] for row in prior) and not compatible:
                    continue
                resolved = next((row for row in compatible if row['identity'].startswith('unknown:')), None)
                # A nickname can change while the same match is being observed.
                # A confirmed account plus the exact side, slot and unique numeric
                # hero is independent evidence; never join unrelated nicknames.
                hero = player.get('heroId')
                if account and resolved is None and type(hero) is int and hero>0 and incoming_heroes[side,str(hero)]==1:
                    candidates=[row for row in prior if row['identity'].startswith('unknown:') and
                                row['hero_id']==str(hero) and row['account_id'] is None]
                    same_hero=self._db.execute('''SELECT r.identity,p.account_id,r.slot FROM player_results r
                        JOIN players p USING(identity) WHERE r.match_id=? AND r.side=? AND r.hero_id=?''',
                        (match_id,side,str(hero))).fetchall()
                    if len(candidates)==1 and all(row['identity']==candidates[0]['identity'] or
                            row['account_id']==account and row['slot']==slot for row in same_hero):
                        resolved=candidates[0]
                self._db.execute('''INSERT INTO players VALUES (?, ?, ?, ?)
                    ON CONFLICT(identity) DO UPDATE SET
                    name=CASE WHEN excluded.last_seen >= players.last_seen THEN excluded.name ELSE players.name END,
                    last_seen=MAX(players.last_seen, excluded.last_seen)
                ''', (identity, account, name, stamp))
                self._db.execute('INSERT OR IGNORE INTO nicknames VALUES (?, ?)', (identity, name))
                values = {key: _numeric(player.get(PLAYER_FIELDS.get(key, key))) for key in METRICS}
                # All-zero KDA on a terminal/reloaded scoreboard is not a valid
                # correction of already observed cumulative counters.
                kda=('kills','deaths','assists')
                existing_player=next((r for r in prior if r['identity']==identity),None)
                confirmed = player.get('postgameFields', ()) if final else ()
                if ('kills' not in confirmed and snapshot.get('matchBinding') != OFFICIAL_END and existing_player
                        and all(values[k]==0 for k in kda) and any((existing_player[k] or 0)>0 for k in kda)):
                    for k in kda: values[k]=None
                # Retain an observed positive total on the same identified
                # match/player when a reloaded native scoreboard reports zero.
                # Manual/official final edits remain authoritative.
                prior_objective=existing_player or resolved
                if (prior_objective is not None and (account or prior_objective in compatible) and
                        snapshot.get('matchBinding') != OFFICIAL_END and
                        'objectiveDamage' not in confirmed and values['objective_damage'] == 0 and (prior_objective['objective_damage'] or 0) > 0):
                    values['objective_damage']=prior_objective['objective_damage']
                if values['healing'] is None:
                    values['healing'] = _numeric(player.get('heroHealing'))
                values['souls'] = exact_souls(player)
                measured_at = duration
                observation = player.get('lastSeenSouls')
                if values['souls'] is None and not final and duration is not None and isinstance(observation, dict):
                    at, total = observation.get('gameSeconds'), observation.get('value')
                    if (type(at) in (float, int) and 0 < at <= duration and duration-at <= 60 and
                            type(total) is int and 0 <= total <= 1_000_000_000 and
                            (not existing_player or existing_player['souls_game_seconds'] is None or
                             at >= existing_player['souls_game_seconds'])):
                        values['souls'], measured_at = total, at
                compact = (values['souls'] is None and isinstance(player.get('souls'), str)
                           and player['souls'].strip().casefold().endswith(('k', 'к', 'm', 'м')))
                if compact:
                    values['souls_per_minute'] = None
                if measured_at and values['souls'] is not None:
                    values['souls_per_minute'] = 60 * values['souls'] / measured_at
                if account and resolved:
                    for key in METRICS:
                        if values[key] is None and (existing_player is None or existing_player[key] is None):
                            values[key] = resolved[key]
                    self._db.execute('DELETE FROM player_results WHERE match_id=? AND identity=?',
                                     (match_id, resolved['identity']))
                hero_id = str(player['heroId']) if player.get('heroId') is not None else None
                if hero_id is None and account and resolved:
                    hero_id = resolved['hero_id']
                columns = ', '.join(METRICS)
                # An exact reading at 10:00 is not a final total at 30:00.
                # Preserve omitted metrics and same-clock terminal enrichments.
                stale_souls = (values['souls'] is None and existing_player and (
                    compact and existing and duration is not None and duration != existing['duration_seconds']
                    or final and existing_player['souls_game_seconds'] is not None and
                    existing and existing['duration_seconds'] is not None and
                    existing_player['souls_game_seconds'] < existing['duration_seconds']))
                updates = ', '.join(
                    f'{key}=NULL' if stale_souls and key in ('souls', 'souls_per_minute')
                    else f'{key}=COALESCE(excluded.{key}, player_results.{key})' for key in METRICS)
                self._db.execute(f'''INSERT INTO player_results
                    (match_id, side, slot, identity, name, hero_id, {columns})
                    VALUES ({', '.join('?' for _ in range(6 + len(METRICS)))})
                    ON CONFLICT(match_id, identity) DO UPDATE SET {updates},
                    side=excluded.side, slot=excluded.slot, name=excluded.name,
                    hero_id=COALESCE(excluded.hero_id, player_results.hero_id)
                ''', (match_id, side, slot, identity, name,
                      hero_id,
                      *values.values()))
                if stale_souls or values['souls'] is not None:
                    self._db.execute('UPDATE player_results SET souls_game_seconds=? WHERE match_id=? AND identity=?',
                                     (None if stale_souls else measured_at, match_id, identity))
                hero_name=player.get('heroName') or player.get('hero')
                if not hero_name and hero_id and hero_id.isdecimal():
                    hero_name=hero_display_name(int(hero_id))
                if isinstance(hero_name,str) and hero_name.strip():
                    self._db.execute('''UPDATE player_results SET hero_name=?, hero_id=COALESCE(hero_id, ?)
                                         WHERE match_id=? AND identity=?''',
                                     (hero_name, panorama_hero_id(hero_name), match_id, identity))
                items=player.get('ownedItemIds',player.get('ownedItems'))
                if final:
                    from observer_assist.tournaments import observed_build
                    # Keep the timestamp and evidence in build_details. An older
                    # terminal frame cannot turn a recent explicit sale into a buy.
                    source = dict(player)
                    if existing_player and existing_player['build_details']:
                        saved=json.loads(existing_player['build_details'])
                        if 'lastSeenInventory' in saved:
                            source.setdefault('lastSeenInventory',saved['lastSeenInventory'])
                        if items is None and existing_player['broadcast_build']:
                            source['ownedItemIds']=json.loads(existing_player['broadcast_build'])
                            if 'inventoryGameSeconds' in saved:
                                source['inventoryGameSeconds']=saved['inventoryGameSeconds']
                    items=observed_build(source,duration)
                if isinstance(items,list) and len(items)<=128 and all(type(i) is int and i>0 for i in items):
                    self._db.execute('UPDATE player_results SET broadcast_build=? WHERE match_id=? AND identity=?',
                                     (json.dumps(items),match_id,identity))
                details = {k:v for k,v in confirmed_player_extras(player).items() if k in BUILD_FIELDS}
                if details:
                    self._db.execute("""UPDATE player_results SET build_details=json_patch(
                        COALESCE(build_details,'{}'), ?) WHERE match_id=? AND identity=?""",
                        (json.dumps(details),match_id,identity))
            if not final and len(records) == 12:
                self._archive_warmup_rows(match_id)
            self._detect_match_teams(match_id)
            if _on_record is not None:
                _on_record(self._db)
        return len(records) or int(bool(final and existing and not existing['final']))

    def _archive_warmup_rows(self, match_id):
        """A draft card can move slot and change hero before accounts resolve."""
        for side in (2, 3):
            rows = self._db.execute('''SELECT * FROM player_results WHERE match_id=? AND side=?''',
                                    (match_id, side)).fetchall()
            confirmed = [r for r in rows if r['identity'].startswith('account:')]
            if len(confirmed) != 6 or {r['slot'] for r in confirmed} != set(range(6)):
                continue
            for row in rows:
                if (not row['identity'].startswith('unknown:') or row['souls'] not in (0, 600) or
                        row['broadcast_build'] or any(row[k] for k in ('kills','deaths','assists',
                        'hero_damage','objective_damage','healing'))):
                    continue
                matches = [r for r in confirmed if r['name'] == row['name']]
                if len(matches) != 1:
                    continue
                # Preserve the original independently. Never transfer provisional
                # hero, items or stats onto the post-draft character.
                archived = self._db.execute('''INSERT OR IGNORE INTO hud_unidentified_results
                    (match_id,identity,payload,confirmed_identity) VALUES(?,?,?,?)''',
                    (match_id,row['identity'],json.dumps(dict(row)),matches[0]['identity']))
                if archived.rowcount:
                    self._db.execute('DELETE FROM player_results WHERE match_id=? AND identity=?',
                                     (match_id, row['identity']))

    def unidentified_results(self, match_id=None):
        """Detached original unidentified observations superseded by Gold."""
        with self._lock:
            query = 'SELECT * FROM hud_unidentified_results'
            args = ()
            if match_id is not None:
                query += ' WHERE match_id=?'
                args = (str(match_id),)
            rows = self._db.execute(query + ' ORDER BY match_id, identity', args)
            return [{'matchId': row['match_id'], 'identity': row['identity'],
                     'confirmedIdentity': row['confirmed_identity'], 'player': json.loads(row['payload'])}
                    for row in rows]

    def hud_tournament_data(self, tournament_id=None):
        """Return detached canonical HUD Gold data; local ID is DSM's integer ID."""
        with self._lock:
            if tournament_id is None:
                return [json.loads(row['payload']) for row in self._db.execute(
                    'SELECT payload FROM hud_gold_tournaments ORDER BY local_id')]
            row = self._db.execute('SELECT payload FROM hud_gold_tournaments WHERE local_id=?',
                                   (tournament_id,)).fetchone()
            return json.loads(row['payload']) if row else None

    def hud_match_data(self, match_id):
        """Exact locally imported archive, never a live snapshot."""
        with self._lock:
            row = self._db.execute('SELECT payload FROM hud_gold_history WHERE match_id=?',
                                   (str(match_id),)).fetchone()
            return json.loads(row['payload']) if row else None

    def tournament_analytics_data(self, tournament_id=None, *, match_ids=None):
        """Local reporting projection of Gold and native DSM tournaments."""
        with self._lock:
            result = []
            for tournament in self.tournaments():
                local_id = tournament['id']
                if tournament_id is not None and tournament_id != local_id:
                    continue
                filters={'tournament_id':local_id}
                if match_ids is not None and len(match_ids)==1:
                    filters['match_id']=next(iter(match_ids))
                local_rows=[row for row in self.matches(**filters)
                            if match_ids is None or row['match_id'] in match_ids]
                gold = self.hud_tournament_data(local_id)
                if gold is not None:
                    hidden = {row['match_id'] for row in self._db.execute(
                        "SELECT match_id FROM history_local_changes WHERE action='hidden' "
                        "UNION SELECT match_id FROM history_cleared_matches")}
                    originals = {row['match_id']: json.loads(row['original']) for row in self._db.execute(
                        'SELECT match_id,original FROM history_gold_corrections')}
                    local = {row['match_id']: row for row in local_rows}
                    matches = []
                    for match in gold['matches']:
                        ident = str(match['id'])
                        if ident in hidden or (match_ids is not None and ident not in match_ids):
                            continue
                        if ident in originals:
                            current = local.get(ident)
                            if current is None or current['winning_side'] not in (2, 3):
                                continue
                            match = self._corrected_gold_match(match, current, originals[ident], gold['teams'])
                        if ident in local:
                            match={**match,'season':local[ident]['season']}
                        matches.append(match)
                    # Gold may be shared by several HUDs, while DSM can finish
                    # additional games directly. Keep the canonical payload
                    # immutable, but project each correctly assigned local final
                    # exactly once into the reporting view.
                    projected_teams={t['id']:t for t in gold['teams']}
                    mapped={r['local_id']:r['source_id'] for r in self._db.execute(
                        '''SELECT g.local_id,g.source_id FROM hud_gold_teams g JOIN hud_gold_tournaments t
                          ON g.tournament_id=t.source_id WHERE t.local_id=?''',(local_id,))}
                    local_teams=self._analytics_local_teams(local_id,projected_teams,mapped,gold_mode=True)
                    canonical_ids={str(m['id']) for m in gold['matches']}
                    for ident, row in local.items():
                        if ident not in canonical_ids:
                            projected=self._analytics_local_match(row,local_teams)
                            if projected:
                                matches.append(projected)
                    result.append({**gold,'teams':list(projected_teams.values()),'matches':matches,
                                   'localId':local_id,'aggregateKda':True})
                    continue
                projected_teams={}
                teams=self._analytics_local_teams(local_id,projected_teams,{})
                matches=[]
                for row in local_rows:
                    projected=self._analytics_local_match(row,teams)
                    if projected:
                        matches.append(projected)
                result.append({'id':f'dsm:{local_id}','localId':local_id,'name':tournament['name'],
                               'teams':list(projected_teams.values()),'matches':matches,'aggregateKda':True})
            return result

    def _analytics_local_teams(self, local_id, projected, mapped, *, gold_mode=False):
        teams={}
        for team in self._tournament_teams(local_id):
            source=mapped.get(team['id'],'dsm-team:'+str(team['id']) if gold_mode else str(team['id']))
            if source not in projected:
                projected[source]={'id':source,'name':team['name'],'players':[]}
            teams[team['id']]=projected[source]
        return teams

    def _analytics_local_match(self,match,teams):
        left,right=match['amber_team_id'],match['sapphire_team_id']
        if left not in teams or right not in teams or match['winning_side'] not in (2,3):
            return None
        # The archive may contain genuine extra counters; corroborate by match,
        # account, hero and actual side. Never substitute a later roster.
        extras={}
        for original in self.final_matches(match['match_id']):
            for team in original['snapshot'].get('teams',[]):
                for p in team.get('players',[]):
                    if not isinstance(p,dict) or not _account(p) or p.get('heroId') is None:
                        continue
                    key=(_account(p),team.get('side'),str(p['heroId']))
                    extras[key]={k:p[k] for k in ('heroName','accuracy','headshotRate','selfHealing',
                        'bestKillStreakObserved','ownedItems','purchaseHistory','lane','loadout', 'nativeInvestment', 'estimatedInvestment', 'estimatedInvestmentLowerBound', 'abilitySlots', 'visibleItemIds', 'lastSeenInventory') if p.get(k) is not None}
        players=[]
        for p in match['players']:
            team=teams[left if p['side']==2 else right]
            account=p['account_id']
            candidates=[person for person in team['players'] if account and str(person.get('accountId'))==account]
            if len(candidates)==1:
                player_id=candidates[0]['id']
            else:
                player_id=f"{team['id']}:{p['identity']}"
                if not any(person['id']==player_id for person in team['players']):
                    team['players'].append({'id':player_id,'name':p['name'],'accountId':account})
            hero=p['hero_id']
            fields={PLAYER_FIELDS.get(k,k):p[k] for k in METRICS}
            fields['heroHealing']=p['healing']
            extra = extras.get((account,p['side'],str(hero)),{})
            players.append({**extra, **report_inventory(p, extra),
                            'playerId':player_id,'side':p['side'],'localName':p['name'],
                            'hero':int(hero) if hero and hero.isdecimal() else hero,**fields})
        return {'id':match['match_id'],'left':teams[left]['id'],'right':teams[right]['id'],
                'winner':match['winning_side'],'durationSeconds':match['duration_seconds'],
                'recordedAt':match['played_at'],'season':match['season'],'localCorrection':True,'players':players}

    @staticmethod
    def _corrected_gold_match(match, current, original, teams):
        """Overlay corrected relational measurements, retaining Gold extras.

        The source player UUID survives explicit local account resolution.
        Never reconstruct an identity by nickname, current team, or changed
        account ID. The pre-edit slot is retained even after later sync.
        """
        source_rows = {p['playerId']: p for p in match['players']}
        before = {(p['side'], p['slot']): p for p in original['players']}
        registered = {p['id']: p for t in teams for p in t['players']}
        projected = []
        changed_kills = set()
        for row in current['players']:
            prior = before.get((row['side'], row['slot']), {})
            source_id = prior.get('sourcePlayerId')
            if not source_id and prior.get('account_id'):
                # A local correction to a receipted DSM result may precede
                # the first Gold registration import. Link only a unique
                # exact original Steam account on this same source side.
                candidates = [p['playerId'] for p in match['players']
                              if p['side'] == row['side'] and
                              str(registered[p['playerId']].get('accountId')) == str(prior['account_id'])]
                if len(candidates) == 1:
                    source_id = candidates[0]
            source = source_rows.get(source_id)
            if source and row['account_id'] and row['identity'] != prior.get('identity'):
                registered_account = registered[source_id].get('accountId')
                if str(registered_account) != str(row['account_id']):
                    # The local correction explicitly resolved another Steam
                    # identity. Keep it separate from an unidentified or
                    # differently resolved canonical registration in reports.
                    source_id = f"dsm-local-account:{row['account_id']}"
                    team = next(t for t in teams if t['id'] == match['left' if row['side'] == 2 else 'right'])
                    if source_id not in registered:
                        person = {'id': source_id, 'name': row['name'], 'accountId': row['account_id']}
                        team['players'].append(person)
                        registered[source_id] = person
                    source = {**source, 'playerId': source_id}
            if source is None:
                # Extra local participant retained in history. Keep it
                # match-scoped rather than joining to an unrelated HUD UUID.
                source_id = f"dsm-local:{current['match_id']}:{row['identity']}:{row['side']}"
                team = next(t for t in teams if t['id'] == match['left' if row['side'] == 2 else 'right'])
                if source_id not in registered:
                    person = {'id': source_id, 'name': row['name'], 'accountId': row['account_id']}
                    team['players'].append(person)
                    registered[source_id] = person
                source = {'playerId': source_id, 'side': row['side']}
            p = dict(source)
            hero = row['hero_id']
            p['hero'] = int(hero) if hero and hero.isdecimal() else hero
            if str(p['hero']) != str(source.get('hero')):
                p.pop('heroName', None)
            for field in METRICS:
                p[PLAYER_FIELDS.get(field, field)] = row[field]
            p['heroHealing'] = row['healing']
            # Clear legacy aliases so a deliberately empty metric remains
            # unknown instead of inheriting an old canonical estimate.
            p.pop('netWorth', None)
            if row['kills'] != prior.get('kills'):
                changed_kills.add(row['side'])
            if row['name'] != prior.get('name'):
                p['localName'] = row['name']
                registered[source_id]['displayName'] = row['name']
            projected.append(p)
        surviving_slots = {(p['side'], p['slot']) for p in current['players']}
        changed_kills.update(side for side, slot in before if (side, slot) not in surviving_slots)
        corrected = {**match, 'winner': current['winning_side'], 'durationSeconds': current['duration_seconds'],
                     'players': projected, 'localCorrection': True}
        if changed_kills and corrected.get('teamMetrics'):
            corrected['teamMetrics'] = {side: dict(values) for side, values in corrected['teamMetrics'].items()}
            for side in changed_kills:
                if str(side) in corrected['teamMetrics']:
                    corrected['teamMetrics'][str(side)].pop('kills', None)
        return corrected

    def tournaments(self, *, include_hidden=False):
        with self._lock:
            where = '' if include_hidden else ' WHERE NOT EXISTS (SELECT 1 FROM history_hidden_tournaments h WHERE h.tournament_id=t.id)'
            return [dict(row) for row in self._db.execute('SELECT t.* FROM tournaments t' + where + ' ORDER BY name, id')]

    def tournament_teams(self, tournament_id, *, active_only=False):
        with self._lock:
            teams = self._tournament_teams(tournament_id)
            if active_only:
                archived = self._archived_team_ids(tournament_id)
                return [team for team in teams if team['id'] not in archived]
            return teams

    def _archived_team_ids(self, tournament_id):
        # Gold payloads retain retired IDs for reports and match assignments.
        row = self._db.execute('SELECT source_id,payload FROM hud_gold_tournaments WHERE local_id=?',
                               (tournament_id,)).fetchone()
        if not row:
            return set()
        source_ids = {team['id'] for team in json.loads(row['payload'])['teams'] if team.get('archived')}
        return {team['local_id'] for team in self._db.execute(
            'SELECT source_id,local_id FROM hud_gold_teams WHERE tournament_id=?', (row['source_id'],))
                if team['source_id'] in source_ids}

    def _tournament_teams(self, tournament_id):
        teams = {row['id']: {**dict(row), 'accounts': []} for row in self._db.execute(
            'SELECT * FROM tournament_teams WHERE tournament_id=? ORDER BY name, id', (tournament_id,))}
        for row in self._db.execute('''SELECT team_id, account_id FROM tournament_rosters
                                    WHERE tournament_id=? ORDER BY account_id''', (tournament_id,)):
            teams[row['team_id']]['accounts'].append(row['account_id'])
        return list(teams.values())

    def tournament_scoring(self,tournament_id):
        with self._lock:
            points=self._db.execute('SELECT win_points,loss_points FROM tournament_scoring WHERE tournament_id=?',
                                    (tournament_id,)).fetchone()
            return tuple(points) if points else (3,0)

    def save_tournament(self, name, tournament_id=None, *, scoring=None):
        name = name.strip()
        if not name:
            raise ValueError('Enter a tournament name.')
        if scoring is not None and (len(scoring)!=2 or any(type(n) is not int or not -(2**31)<=n<2**31 for n in scoring)):
            raise ValueError('Укажите целое число очков за победу и поражение.')
        with self._lock, self._db:
            try:
                if tournament_id is None:
                    tournament_id=self._db.execute('INSERT INTO tournaments (name) VALUES (?)', (name,)).lastrowid
                elif not self._db.execute('UPDATE tournaments SET name=? WHERE id=?', (name, tournament_id)).rowcount:
                    raise ValueError('Tournament not found.')
                if scoring is not None:
                    self._db.execute('INSERT INTO tournament_scoring VALUES (?,?,?) ON CONFLICT(tournament_id) DO UPDATE SET '
                                     'win_points=excluded.win_points, loss_points=excluded.loss_points',
                                     (tournament_id,*scoring))
            except sqlite3.IntegrityError as error:
                raise ValueError('A tournament with this name already exists.') from error
            return tournament_id

    def save_team(self, tournament_id, name, accounts, team_id=None):
        name = name.strip()
        if not name:
            raise ValueError('Enter a team name.')
        normalized = set()
        for entry in accounts:
            raw = str(entry).strip()
            account = _account({'steamId64' if len(raw) == 17 else 'accountId': raw})
            if not account:
                raise ValueError('Enter valid Steam Account IDs or SteamID64 values.')
            normalized.add(account)
        with self._lock, self._db:
            self._db.execute('BEGIN IMMEDIATE')
            if not self._db.execute('SELECT 1 FROM tournaments WHERE id=?', (tournament_id,)).fetchone():
                raise ValueError('Tournament not found.')
            if any(team['id'] != team_id and normalized.intersection(team['accounts'])
                   for team in self._tournament_teams(tournament_id)):
                raise ValueError('A Steam account is already registered with another team in this tournament.')
            try:
                if team_id is None:
                    team_id = self._db.execute('INSERT INTO tournament_teams (tournament_id, name) VALUES (?, ?)',
                                               (tournament_id, name)).lastrowid
                elif not self._db.execute('UPDATE tournament_teams SET name=? WHERE id=? AND tournament_id=?',
                                          (name, team_id, tournament_id)).rowcount:
                    raise ValueError('Team not found in this tournament.')
                for entry in self._db.execute('SELECT account_id FROM tournament_sheet_rosters WHERE team_id=? AND account_id IS NOT NULL',(team_id,)).fetchall():
                    if entry['account_id'] not in normalized:
                        self._db.execute('DELETE FROM tournament_sheet_rosters WHERE team_id=? AND account_id=?',(team_id,entry['account_id']))
                self._db.execute('DELETE FROM tournament_rosters WHERE team_id=?', (team_id,))
                self._db.executemany('INSERT INTO tournament_rosters VALUES (?, ?, ?)',
                                     ((tournament_id, team_id, account) for account in sorted(normalized)))
            except sqlite3.IntegrityError as error:
                raise ValueError('A team with this name already exists.') from error
            for row in self._db.execute('''SELECT match_id FROM tournament_matches WHERE tournament_id=?
                    AND manual=0 AND amber_team_id IS NULL''', (tournament_id,)).fetchall():
                self._detect_match_teams(row['match_id'])
            return team_id

    def sheet_roster_entries(self,tournament_id):
        from observer_assist.roster_sheet import RosterEntry
        with self._lock:
            return [RosterEntry(r['name'],r['nickname'],int(r['account_id']) if r['account_id'] else None)
                    for r in self._db.execute("""SELECT t.name,r.nickname,r.account_id FROM tournament_sheet_rosters r
                      JOIN tournament_teams t ON t.id=r.team_id WHERE r.tournament_id=? ORDER BY t.name,r.nickname""",(tournament_id,))]

    def import_rosters(self, tournament_id, entries, *, match_binding=None, account_bindings=()):
        """Import names now, optional confirmed account IDs later, in one transaction."""
        from observer_assist.roster_sheet import key, account_id
        if account_bindings and not match_binding:
            raise ValueError('Для привязки Steam ID требуется сохранённый матч.')
        with self._lock,self._db:
            self._db.execute('BEGIN IMMEDIATE')
            if not self._db.execute('SELECT 1 FROM tournaments WHERE id=?',(tournament_id,)).fetchone():
                raise ValueError('Tournament not found.')
            teams={key(t['name']):t for t in self._tournament_teams(tournament_id)}
            archived=self._archived_team_ids(tournament_id)
            if match_binding:
                match_id,left,right=match_binding
                known={t['id']:t for t in teams.values()}
                if left==right or left not in known or right not in known or left in archived or right in archived:
                    raise ValueError('Выберите две разные зарегистрированные команды.')
                saved=self._db.execute("""SELECT tm.tournament_id,m.final FROM tournament_matches tm JOIN matches m USING(match_id)
                    WHERE tm.match_id=?""",(str(match_id),)).fetchone()
                if not saved or saved['tournament_id']!=tournament_id or not saved['final']:
                    raise ValueError('Выбранный финальный матч больше не доступен в турнире.')
                if self._authoritative_match(str(match_id)) or self._match_source_lock(str(match_id)):
                    raise ValueError('Матч подтверждён в HUD. Исправьте состав в HUD.')
                if self.match_edit_status(str(match_id))['hidden']:
                    raise ValueError('Сначала восстановите скрытый матч.')
                # Explicit mapping for missing IDs only; never replace a known
                # account or join two participants in a single match.
                self._edit_backup()
                for identity, raw in account_bindings:
                    account = str(account_id(raw) or '')
                    before = self._player_row(str(match_id), identity)
                    if not account or before['account_id']:
                        raise ValueError('Новый Steam ID можно указать только для неизвестного аккаунта.')
                    target = 'account:' + account
                    if self._db.execute('SELECT 1 FROM player_results WHERE match_id=? AND identity=?',
                                        (str(match_id),target)).fetchone():
                        raise ValueError('Этот Steam ID уже присутствует в матче.')
                    stamp=self._db.execute('SELECT last_observed FROM matches WHERE match_id=?',(str(match_id),)).fetchone()[0]
                    self._db.execute('INSERT INTO players VALUES (?,?,?,?) ON CONFLICT(identity) DO NOTHING',
                                     (target,account,before['name'],stamp))
                    self._db.execute('INSERT OR IGNORE INTO nicknames SELECT ?,name FROM nicknames WHERE identity=?',(target,identity))
                    self._db.execute('INSERT OR IGNORE INTO nicknames VALUES (?,?)',(target,before['name']))
                    team_id=left if before['side']==2 else right
                    registered=self._db.execute('SELECT team_id FROM tournament_rosters WHERE tournament_id=? AND account_id=?',
                                                (tournament_id,account)).fetchone()
                    if registered and registered['team_id']!=team_id:
                        raise ValueError('Steam ID уже зарегистрирован в другой команде.')
                    self._db.execute('INSERT OR IGNORE INTO tournament_rosters VALUES (?,?,?)',(tournament_id,team_id,account))
                    self._db.execute('UPDATE player_results SET identity=? WHERE match_id=? AND identity=?',
                                     (target,str(match_id),identity))
                    self._mark_local_change(str(match_id))
                permitted={side:{r['account_id'] for r in self._db.execute("""SELECT p.account_id FROM player_results r
                    JOIN players p USING(identity) WHERE r.match_id=? AND r.side=?""",(str(match_id),side))}
                    for side in (2,3)}
                for entry in entries:
                    side=2 if key(entry.team)==key(known[left]['name']) else 3 if key(entry.team)==key(known[right]['name']) else None
                    if side is None or not entry.account or str(entry.account) not in permitted[side]:
                        raise ValueError('Steam ID не соответствует выбранной стороне матча.')
            if not match_binding:self._edit_backup()
            added=joined=updated=0
            for entry in entries:
                team=teams.get(key(entry.team))
                if team is None:
                    team={'id':self._db.execute('INSERT INTO tournament_teams(tournament_id,name) VALUES (?,?)',
                                               (tournament_id,entry.team)).lastrowid,'name':entry.team}
                    teams[key(entry.team)]=team;added+=1
                if team['id'] in archived:
                    raise ValueError(f'Команда {entry.team} в архиве.')
                account=str(entry.account) if entry.account else None
                nick=key(entry.name)
                prior=self._db.execute('SELECT * FROM tournament_sheet_rosters WHERE tournament_id=? AND team_id=? AND nick_key=?',
                                      (tournament_id,team['id'],nick)).fetchone()
                if prior and account and prior['account_id'] not in (None,account):
                    raise ValueError(f'Конфликт Steam ID: {entry.team} / {entry.name}.')
                account=account or (prior['account_id'] if prior else None)
                if account:
                    known=self._db.execute('SELECT team_id FROM tournament_rosters WHERE tournament_id=? AND account_id=?',
                                           (tournament_id,account)).fetchone()
                    if known and known['team_id']!=team['id']:
                        raise ValueError(f'Steam ID уже в другой команде: {entry.name}.')
                    registered=self._db.execute('SELECT team_id,nick_key FROM tournament_sheet_rosters WHERE tournament_id=? AND account_id=?',
                                                (tournament_id,account)).fetchone()
                    if registered and (registered['team_id'],registered['nick_key'])!=(team['id'],nick):
                        raise ValueError(f'Steam ID уже связан с другим турнирным ником: {entry.name}.')
                    self._db.execute('INSERT OR IGNORE INTO tournament_rosters VALUES (?,?,?)',(tournament_id,team['id'],account))
                self._db.execute("""INSERT INTO tournament_sheet_rosters VALUES (?,?,?,?,?)
                    ON CONFLICT(tournament_id,team_id,nick_key) DO UPDATE SET nickname=excluded.nickname,
                    account_id=COALESCE(tournament_sheet_rosters.account_id,excluded.account_id)""",
                    (tournament_id,team['id'],nick,entry.name,account))
                if prior:updated+=1
                else:joined+=1
            if match_binding:
                self._db.execute('UPDATE tournament_matches SET amber_team_id=?,sapphire_team_id=?,manual=1 WHERE match_id=? AND tournament_id=?',
                                 (left,right,str(match_id),tournament_id))
            # Resolve old finals after importing the qualification registrations.
            for row in self._db.execute("""SELECT tm.match_id FROM tournament_matches tm JOIN matches m USING(match_id)
                WHERE tm.tournament_id=? AND tm.manual=0 AND m.final=1
                AND NOT EXISTS(SELECT 1 FROM history_local_changes c WHERE c.match_id=tm.match_id)
                AND NOT EXISTS(SELECT 1 FROM history_cleared_matches c WHERE c.match_id=tm.match_id)""",
                (tournament_id,)).fetchall():
                self._detect_match_teams(row['match_id'])
            return {'teams':added,'players':joined,'updated':updated}

    def _sheet_lineups(self, match_id, tournament_id):
        """Bind only corroborated match-side rosters, preserving game names and account identity."""
        from observer_assist.roster_sheet import suggest_lineup,nickname_score
        entries=self._db.execute('SELECT * FROM tournament_sheet_rosters WHERE tournament_id=?',(tournament_id,)).fetchall()
        if not entries:
            return
        match=self._db.execute('SELECT final FROM matches WHERE match_id=?',(match_id,)).fetchone()
        if not match or not match['final']:
            return
        archived=self._archived_team_ids(tournament_id)
        teams={t['id']:{'id':t['id'],'players':[]} for t in self._tournament_teams(tournament_id) if t['id'] not in archived}
        for row in entries:
            if row['team_id'] in teams:
                teams[row['team_id']]['players'].append({'id':(row['team_id'],row['nick_key']),
                    'name':row['nickname'],'accountId':row['account_id'],'sheet':True})
        # Existing manually registered accounts remain authoritative and may
        # corroborate a side, even when their tournament nickname is not bound.
        bound={p['accountId'] for t in teams.values() for p in t['players'] if p['accountId']}
        for row in self._db.execute('SELECT team_id,account_id FROM tournament_rosters WHERE tournament_id=?',(tournament_id,)):
            if row['team_id'] in teams and row['account_id'] not in bound:
                teams[row['team_id']]['players'].append({'id':('account',row['account_id']),
                    'name':f"Steam #{row['account_id']}",'accountId':row['account_id']})
        if not teams:
            return
        actual={side:[dict(r) for r in self._db.execute("""SELECT p.account_id AS accountId,r.name
            FROM player_results r JOIN players p USING(identity) WHERE r.match_id=? AND r.side=? ORDER BY r.slot""",
            (match_id,side))] for side in (2,3)}
        if sum(len(x) for x in actual.values())!=12 or any(len(x)!=6 for x in actual.values()):
            return
        suggestions={side:suggest_lineup(list(teams.values()),roster) for side,roster in actual.items()}
        if not all(suggestions.values()) or suggestions[2][0]==suggestions[3][0]:
            return
        assigned=self._db.execute('SELECT amber_team_id,sapphire_team_id FROM tournament_matches WHERE match_id=?',(match_id,)).fetchone()
        if any(assigned[k] is not None and assigned[k]!=suggestions[side][0] for side,k in ((2,'amber_team_id'),(3,'sapphire_team_id'))):
            return
        for side,(team_id,mapping) in suggestions.items():
            used={p['id'] for p in mapping.values() if p.get('sheet')}
            for i,p in mapping.items():
                account=actual[side][i]['accountId']
                if not account:
                    continue
                if not p.get('sheet'):
                    # A manually known account may acquire an unbound exact
                    # tournament alias, but never displace another registration.
                    possible=[r for r in teams[team_id]['players'] if r.get('sheet') and not r['accountId']
                              and r['id'] not in used and nickname_score(actual[side][i]['name'],r['name'])==2]
                    if len(possible)!=1:
                        continue
                    p=possible[0];used.add(p['id'])
                if p['accountId'] not in (None,account):
                    continue
                prior=self._db.execute('SELECT team_id FROM tournament_rosters WHERE tournament_id=? AND account_id=?',
                                       (tournament_id,account)).fetchone()
                if prior and prior['team_id']!=team_id:
                    continue
                self._db.execute('INSERT OR IGNORE INTO tournament_rosters VALUES (?,?,?)',(tournament_id,team_id,account))
                self._db.execute("""UPDATE tournament_sheet_rosters SET account_id=? WHERE tournament_id=? AND team_id=? AND nick_key=?
                    AND (account_id IS NULL OR account_id=?) AND NOT EXISTS(SELECT 1 FROM tournament_sheet_rosters
                       WHERE tournament_id=? AND account_id=? AND (team_id<>? OR nick_key<>?))""",
                    (account,tournament_id,team_id,p['id'][1],account,tournament_id,account,team_id,p['id'][1]))

    def _detect_match_teams(self, match_id):
        match = self._db.execute('''SELECT tournament_id FROM tournament_matches WHERE match_id=?
            AND manual=0''', (match_id,)).fetchone()
        if not match:
            return
        self._sheet_lineups(match_id,match['tournament_id'])
        sides = {2: set(), 3: set()}
        archived = self._archived_team_ids(match['tournament_id'])
        for row in self._db.execute('''SELECT DISTINCT r.side, roster.team_id FROM player_results r
            JOIN players p USING(identity) JOIN tournament_rosters roster USING(account_id)
            WHERE r.match_id=? AND roster.tournament_id=?''', (match_id, match['tournament_id'])):
            if row['team_id'] not in archived:
                sides[row['side']].add(row['team_id'])
        if len(sides[2]) == len(sides[3]) == 1 and sides[2] != sides[3]:
            teams = next(iter(sides[2])), next(iter(sides[3]))
        else:
            teams = None, None
        self._db.execute('UPDATE tournament_matches SET amber_team_id=?, sapphire_team_id=? WHERE match_id=?',
                         (*teams, match_id))

    def assign_matches(self, match_ids, tournament_id, *, amber_team_id=None, sapphire_team_id=None):
        """Apply one correction atomically. Missing side labels can be detected from rosters."""
        match_ids = tuple(dict.fromkeys(str(match_id) for match_id in match_ids))
        if not match_ids:
            raise ValueError('Enter at least one Match ID.')
        with self._lock, self._db:
            self._db.execute('BEGIN IMMEDIATE')
            if any(not self._db.execute('SELECT 1 FROM matches WHERE match_id=?', (key,)).fetchone()
                   for key in match_ids):
                raise ValueError('One or more matches are missing from local history.')
            if any(self.match_edit_status(key)['hidden'] for key in match_ids):
                raise ValueError('Сначала восстановите скрытые матчи или турнир.')
            if tournament_id and self._db.execute('SELECT 1 FROM history_hidden_tournaments WHERE tournament_id=?',
                                                   (tournament_id,)).fetchone():
                raise ValueError('Сначала восстановите скрытые матчи или турнир.')
            if not tournament_id:
                self._db.executemany('DELETE FROM tournament_matches WHERE match_id=?', ((key,) for key in match_ids))
                return
            teams = {team['id'] for team in self._tournament_teams(tournament_id)}
            if not self._db.execute('SELECT 1 FROM tournaments WHERE id=?', (tournament_id,)).fetchone():
                raise ValueError('Tournament not found.')
            manual = amber_team_id is not None or sapphire_team_id is not None
            if manual and (amber_team_id not in teams or sapphire_team_id not in teams
                           or amber_team_id == sapphire_team_id):
                raise ValueError('Select two different teams from this tournament.')
            self._db.executemany('''INSERT INTO tournament_matches VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(match_id) DO UPDATE SET tournament_id=excluded.tournament_id,
                    amber_team_id=excluded.amber_team_id, sapphire_team_id=excluded.sapphire_team_id,
                    manual=excluded.manual''',
                ((key, tournament_id, amber_team_id, sapphire_team_id, manual) for key in match_ids))
            for key in match_ids:
                self._detect_match_teams(key)

    def _filter(self, *, start=None, end=None, season=None, account_id=None, hero_id=None,
                include_incomplete=False, tournament_id=None, team_id=None, opponent_id=None, own_team_only=False,
                include_hidden=False, match_id=None, team_ids=None, require_assigned=False, identities=None, match_ids=None):
        clauses, values = [], []
        if match_id is not None:
            clauses.append('m.match_id=?')
            values.append(str(match_id))
        if match_ids is not None:
            exact=tuple(dict.fromkeys(str(v) for v in match_ids))
            if exact:
                clauses.append('m.match_id IN ('+','.join('?' for _ in exact)+')')
                values.extend(exact)
            else:clauses.append('0')
        if not include_hidden:
            clauses.append("NOT EXISTS (SELECT 1 FROM history_local_changes hc WHERE hc.match_id=m.match_id AND hc.action='hidden')")
            clauses.append("NOT EXISTS (SELECT 1 FROM history_cleared_matches hc WHERE hc.match_id=m.match_id)")
            clauses.append("NOT EXISTS (SELECT 1 FROM history_hidden_tournaments ht WHERE ht.tournament_id=tm.tournament_id)")
        if tournament_id == 0:
            clauses.append('tm.tournament_id IS NULL')
        elif tournament_id is not None:
            clauses.append('tm.tournament_id=?')
            values.append(tournament_id)
        if team_id and opponent_id:
            clauses.append('((tm.amber_team_id=? AND tm.sapphire_team_id=?) OR '
                           '(tm.sapphire_team_id=? AND tm.amber_team_id=?))')
            values.extend((team_id, opponent_id, team_id, opponent_id))
        elif team_id:
            if own_team_only:
                clauses.append('(CASE r.side WHEN 2 THEN tm.amber_team_id ELSE tm.sapphire_team_id END)=?')
                values.append(team_id)
            else:
                clauses.append('(tm.amber_team_id=? OR tm.sapphire_team_id=?)')
                values.extend((team_id, team_id))
        if team_ids is not None:
            ids=tuple(dict.fromkeys(team_ids))
            if ids:
                placeholders=','.join('?' for _ in ids)
                clauses.append(f'(CASE r.side WHEN 2 THEN tm.amber_team_id ELSE tm.sapphire_team_id END) IN ({placeholders})')
                values.extend(ids)
            else:
                clauses.append('0')
        if require_assigned:
            clauses.append('tm.amber_team_id IS NOT NULL AND tm.sapphire_team_id IS NOT NULL '
                           'AND tm.amber_team_id<>tm.sapphire_team_id AND m.winning_side IN (2,3)')
        start_date = date.fromisoformat(start) if isinstance(start, str) else start
        end_date = date.fromisoformat(end) if isinstance(end, str) else end
        if start_date and end_date and start_date > end_date:
            raise ValueError('Start date must not be after end date.')
        for value, comparison, increment in ((start_date, '>=', 0), (end_date, '<', 1)):
            if value:
                point = datetime.combine(value + timedelta(days=increment), time.min)
                if self.timezone is not None:
                    point = point.replace(tzinfo=self.timezone)
                clauses.append(f'COALESCE(m.started_at, m.first_observed) {comparison} ?')
                values.append(point.timestamp())
        if not include_incomplete:
            clauses.append('m.final=1')
        if season is not None:
            clauses.append('m.season=?')
            values.append(str(season))
        if identities is not None:
            exact=tuple(dict.fromkeys(identities))
            if exact:
                clauses.append('r.identity IN ('+','.join('?' for _ in exact)+')')
                values.extend(exact)
            else:
                clauses.append('0')
        if account_id is not None:
            clauses.append('p.account_id=?')
            values.append(str(account_id))
        if hero_id is not None:
            clauses.append('r.hero_id=?')
            values.append(str(hero_id))
        return ' AND '.join(clauses) or '1', values

    def _results(self, **filters):
        where, values = self._filter(**filters)
        return self._db.execute(f'''SELECT r.*, p.account_id, COALESCE(n.nickname,p.name) AS current_name, n.nickname AS tournament_nickname,
                m.final, m.winning_side, m.season, m.duration_seconds, m.result_source, m.first_blood_player, m.first_blood_side, m.first_blood_seconds,
                tm.tournament_id, t.name AS tournament, tm.amber_team_id, tm.sapphire_team_id, tm.manual AS teams_manual,
                a.name AS amber_team, s.name AS sapphire_team,
                CASE r.side WHEN 2 THEN a.name WHEN 3 THEN s.name END AS team_name,
                CASE m.winning_side WHEN 2 THEN a.name WHEN 3 THEN s.name END AS winner_team,
                COALESCE(m.started_at, m.first_observed) AS played_at
            FROM player_results r JOIN matches m USING(match_id) JOIN players p USING(identity)
            LEFT JOIN tournament_matches tm USING(match_id) LEFT JOIN tournaments t ON t.id=tm.tournament_id
            LEFT JOIN tournament_teams a ON a.id=tm.amber_team_id
            LEFT JOIN tournament_teams s ON s.id=tm.sapphire_team_id
            LEFT JOIN tournament_sheet_rosters n ON n.tournament_id=tm.tournament_id AND n.account_id=p.account_id
                AND (CASE r.side WHEN 2 THEN tm.amber_team_id ELSE tm.sapphire_team_id END IS NULL
                     OR n.team_id=CASE r.side WHEN 2 THEN tm.amber_team_id ELSE tm.sapphire_team_id END)
            WHERE {where} ORDER BY played_at, r.match_id, r.side, r.slot''', values).fetchall()

    def saved_live_players(self, match_id):
        """Last measured player totals for an unfinished, unedited match."""
        with self._lock:
            if self._db.execute('SELECT 1 FROM history_local_changes WHERE match_id=?', (match_id,)).fetchone():
                return ()
            rows = self._results(match_id=match_id, include_incomplete=True)
        if not rows or rows[0]['final'] or rows[0]['duration_seconds'] is None:
            return ()
        teams = {}
        for row in rows:
            counters = {key: int(row[key]) for key in ('kills', 'deaths', 'assists')
                        if row[key] is not None and row[key] >= 0 and float(row[key]).is_integer()}
            for column, field in (('hero_damage','heroDamage'), ('objective_damage','objectiveDamage'),
                                  ('healing','healing'), ('souls','souls')):
                if row[column] is not None:
                    counters[field] = row[column]
            if row['build_details']:
                counters.update(json.loads(row['build_details']))
            if row['broadcast_build']:
                counters['ownedItemIds'] = json.loads(row['broadcast_build'])
            teams.setdefault(row['side'], []).append({
                'name': row['name'], 'accountId': row['account_id'], 'heroId': row['hero_id'],
                'hero': row['hero_name'], **counters})
        return rows[0]['duration_seconds'], teams

    def saved_live_kda(self, match_id):
        return self.saved_live_players(match_id)

    def latest_completed_match(self, tournament_id=None):
        with self._lock:
            where, values = self._filter(tournament_id=tournament_id)
            row = self._db.execute(f"""SELECT m.match_id FROM matches m
                LEFT JOIN tournament_matches tm USING(match_id)
                WHERE {where} AND EXISTS (SELECT 1 FROM player_results r WHERE r.match_id=m.match_id)
                ORDER BY COALESCE(m.started_at + m.duration_seconds, m.last_observed) DESC, m.match_id DESC LIMIT 1""", values).fetchone()
            return self.matches(match_id=row[0])[0] if row else {}

    def matches(self, **filters):
        """Return one dictionary per match, with the filtered player results."""
        with self._lock:
            matches = {}
            for raw in self._results(**filters):
                row = dict(raw)
                if row['tournament_nickname']:
                    row['name']=row['tournament_nickname']
                match = matches.setdefault(row['match_id'], {
                    key: row[key] for key in ('match_id', 'season', 'final', 'winning_side', 'result_source',
                                              'duration_seconds', 'played_at', 'tournament_id', 'tournament',
                                              'amber_team_id', 'sapphire_team_id', 'teams_manual', 'amber_team', 'sapphire_team',
                                              'winner_team','first_blood_player','first_blood_side','first_blood_seconds')})
                match.setdefault('players', []).append({key: row[key] for key in (
                    'identity', 'account_id', 'name', 'hero_id', 'side', 'slot', 'team_name', 'broadcast_build','hero_name', *METRICS)})
                if row['build_details']:
                    match['players'][-1].update(json.loads(row['build_details']))
            return list(matches.values())

    def summary(self, **filters):
        """Group by account (or match-scoped unknown identity), excluding null metrics."""
        with self._lock:
            groups = {}
            for row in self._results(**filters, own_team_only=True):
                groups.setdefault(row['identity'], []).append(row)
            output = []
            for identity, rows in groups.items():
                known_results = [row for row in rows if row['winning_side'] in (2, 3)]
                wins = sum(row['side'] == row['winning_side'] for row in known_results)
                item = {'identity': identity, 'account_id': rows[-1]['account_id'],
                        'name': rows[-1]['current_name'], 'matches': len(rows), 'wins': wins,
                        'team_names': sorted({row['team_name'] for row in rows if row['team_name']}),
                        'result_samples': len(known_results),
                        'win_rate': 100 * wins / len(known_results) if known_results else None,
                        'nicknames': [r[0] for r in self._db.execute(
                            'SELECT name FROM nicknames WHERE identity=? ORDER BY name', (identity,))]}
                for metric in METRICS:
                    samples = [row for row in rows if row[metric] is not None]
                    item[f'{metric}_samples'] = len(samples)
                    item[f'avg_{metric}'] = sum(row[metric] for row in samples) / len(samples) if samples else None
                    maximum = max(samples, key=lambda row: row[metric]) if samples else None
                    item[f'max_{metric}'] = maximum[metric] if maximum else None
                    item[f'max_{metric}_match_id'] = maximum['match_id'] if maximum else None
                dps=[(row['hero_damage']/row['duration_seconds'],row['match_id']) for row in rows
                     if row['hero_damage'] is not None and row['duration_seconds'] and row['duration_seconds']>0]
                item['dps_samples']=len(dps)
                item['avg_dps']=sum(v for v,_ in dps)/len(dps) if dps else None
                item['max_dps'],item['max_dps_match_id']=max(dps,key=lambda x:x[0]) if dps else (None,None)
                complete_kda = [row for row in rows if all(row[key] is not None
                                                          for key in ('kills', 'deaths', 'assists'))]
                item['kda_samples'] = len(complete_kda)
                item['kda'] = (sum(row['kills'] + row['assists'] for row in complete_kda) /
                               max(1, sum(row['deaths'] for row in complete_kda))) if complete_kda else None
                output.append(item)
            return sorted(output, key=lambda row: (row['name'].casefold(), row['identity']))

    def team_summary(self, **filters):
        # Team totals use full rosters even when the separate player view is filtered.
        filters = {key: value for key, value in filters.items() if key not in ('account_id', 'hero_id')}
        return self._team_rows(self.matches(**filters), **filters)

    def history_views(self, **filters):
        with self._lock:
            matches = self.matches(**filters)
            leaderboard = self.summary(**filters)
            teams = (self.team_summary(**filters) if filters.get('account_id') or filters.get('hero_id')
                     else self._team_rows(matches, **filters))
            return leaderboard, matches, teams

    @staticmethod
    def _team_rows(matches, *, team_id=None, opponent_id=None, **_):
        groups = {}
        for match in matches:
            for side, prefix in ((2, 'amber'), (3, 'sapphire')):
                current_id = match[f'{prefix}_team_id']
                if not current_id or (team_id and not opponent_id and team_id != current_id):
                    continue
                players = [player for player in match['players'] if player['side'] == side]
                groups.setdefault(current_id, (match[f'{prefix}_team'], []))[1].append((match, side, players))
        output = []
        for team_id, (name, games) in groups.items():
            results = [(match, side) for match, side, _ in games if match['winning_side'] in (2, 3)]
            wins = sum(match['winning_side'] == side for match, side in results)
            row = {'team_id': team_id, 'name': name, 'tournament': games[0][0]['tournament'],
                   'matches': len(games), 'wins': wins,
                   'losses': len(results) - wins, 'result_samples': len(results),
                   'win_rate': 100 * wins / len(results) if results else None}
            for metric in METRICS:
                # Exclude partial side totals so a temporarily missing stat cannot count as zero.
                totals = [sum(player[metric] for player in players) for _, _, players in games
                          if players and all(player[metric] is not None for player in players)]
                row[f'avg_{metric}'] = sum(totals) / len(totals) if totals else None
            output.append(row)
        return sorted(output, key=lambda row: (row['name'].casefold(), row['team_id']))

    def _result_snapshot(self, match_id):
        match = self._db.execute('SELECT duration_seconds FROM matches WHERE match_id=?', (match_id,)).fetchone()
        if match is None:
            return None
        duration = match['duration_seconds']
        clock = None
        if duration is not None and 0 < duration <= 86400:
            minutes, seconds = divmod(int(duration), 60)
            clock = f'{minutes}:{seconds:02d}'
        teams = {2: [], 3: []}
        records = self._db.execute('''SELECT r.*, p.account_id FROM player_results r
            JOIN players p USING(identity) WHERE match_id=? ORDER BY side, slot''', (match_id,))
        for row in records:
            player = {'name': row['name']}
            if row['account_id']:
                player['_accountId'] = int(row['account_id'])
            if row['hero_id']:
                hero = row['hero_id']
                player['heroId' if hero.isdecimal() else 'hero'] = int(hero) if hero.isdecimal() else hero
            for key in ('kills', 'deaths', 'assists', 'souls', 'hero_damage'):
                if row[key] is not None:
                    player[PLAYER_FIELDS.get(key, key)] = row[key]
            teams[row['side']].append(player)
        return {'matchId': match_id, 'gameClock': clock,
                'teams': [{'side': side, 'players': players} for side, players in teams.items()]}

    def pending_tournament_results(self):
        with self._lock:
            rows = self._db.execute('SELECT address,port,request FROM tournament_result_outbox WHERE receipt IS NULL ORDER BY rowid')
            return [{'address': row['address'], 'port': row['port'], 'request': json.loads(row['request'])} for row in rows]

    def tournament_result_receipt(self, match_id):
        with self._lock:
            row = self._db.execute('SELECT receipt FROM tournament_result_outbox WHERE match_id=?', (str(match_id),)).fetchone()
            return json.loads(row['receipt']) if row and row['receipt'] else None

    def mark_tournament_result_synced(self, receipt):
        with self._lock, self._db:
            row = self._db.execute('SELECT request FROM tournament_result_outbox WHERE request_id=?', (receipt.get('requestId'),)).fetchone()
            if row is None:
                raise ValueError('Неизвестное подтверждение Main.')
            request = json.loads(row['request'])
            expected = {k: request[k] for k in ('requestId', 'tournamentId', 'left', 'right', 'matchId', 'winner')}
            if receipt != expected:
                raise ValueError('Некорректное подтверждение Main.')
            self._db.execute('UPDATE tournament_result_outbox SET receipt=? WHERE request_id=?',
                             (json.dumps(receipt, ensure_ascii=False), receipt['requestId']))

    def resume_legacy_final(self, match_id, current):
        """Explicitly resume an erroneous automatic terminal for the active ID.

        The operation is only available with a verified, current native live
        roster. It backs up the database, preserves old raw terminal for audit,
        and deliberately does not create a local override blocking real final.
        """
        from observer_assist.match_lifecycle import VERIFIED_END, clock_seconds
        match_id=str(match_id)
        if (not isinstance(current,dict) or str(current.get('matchId'))!=match_id or
                current.get('nativeMatchLive') is not True or current.get('matchEnded') is not False or
                current.get('final') is True or not any(t.get('players') for t in current.get('teams',[]))):
            raise ValueError('Нет подтверждённых данных текущего матча.')
        with self._lock,self._db:
            self._db.execute('BEGIN IMMEDIATE')
            row=self._db.execute('SELECT final,winning_side,result_source,duration_seconds,sampled_at FROM matches WHERE match_id=?',
                                 (match_id,)).fetchone()
            raw=self._db.execute('SELECT payload FROM hud_final_matches WHERE match_id=?',(match_id,)).fetchone()
            blocked=self._db.execute('SELECT 1 FROM history_local_changes WHERE match_id=? UNION ALL '
                                     'SELECT 1 FROM history_cleared_matches WHERE match_id=? UNION ALL '
                                     'SELECT 1 FROM history_verified_finals WHERE match_id=?',(match_id,match_id,match_id)).fetchone()
            clock=clock_seconds(current.get('gameClock'))
            if (not row or not row['final'] or row['winning_side'] is not None or row['result_source']!='source' or
                    blocked or self._authoritative_match(match_id) or
                    raw and json.loads(raw['payload']).get('finalEvidence')==VERIFIED_END or
                    clock is None or row['duration_seconds'] is not None and clock<row['duration_seconds'] or
                    type(current.get('sampledAt')) is not int or
                    row['sampled_at'] is not None and current['sampledAt']<row['sampled_at']):
                raise ValueError('Можно возобновить только ошибочный автоматический финал текущего матча.')
            self._edit_backup()
            self._db.execute('INSERT OR REPLACE INTO history_retracted_finals VALUES(?,?,?)',
                             (match_id,_timestamp(None),raw['payload'] if raw else None))
            self._db.execute('DELETE FROM hud_final_matches WHERE match_id=?',(match_id,))
            self._db.execute("UPDATE matches SET final=0,winning_side=NULL,result_source='' WHERE match_id=?",(match_id,))
        self.record_match(current)
        return True

    def set_result(self, match_id, *, winning_side=None, final=True, sync_context=None, sync_address=None, sync_port=None,
                   _on_record=None):
        """Explicit operator confirmation/correction for sources without a final signal."""
        if winning_side is not None and (type(winning_side) is not int or winning_side not in (2, 3)):
            raise ValueError('Choose Amber or Sapphire as the winner.')
        if type(final) is not bool:
            raise ValueError('The final flag must be boolean.')
        match_id = str(match_id)
        with self._lock, self._db:
            if self.match_edit_status(match_id)['hidden']:
                raise ValueError('Сначала восстановите скрытые матчи или турнир.')
            if self._db.execute('SELECT 1 FROM history_gold_corrections WHERE match_id=?', (match_id,)).fetchone():
                raise ValueError('Локальная правка DSM: изменяйте результат через управление базой данных; отправка в HUD недоступна.')
            existing = self._db.execute('SELECT request,address,port FROM tournament_result_outbox WHERE match_id=?', (match_id,)).fetchone()
            if existing:
                request = json.loads(existing['request'])
                if not final or winning_side != request['winner']:
                    raise ValueError('Результат уже подтверждён для HUD. Нельзя изменить его только в DSM.')
                if sync_context is not None and (request['tournamentId'], request['left'], request['right'], request['matchId']) != (
                        sync_context['tournamentId'], sync_context['teams'][0]['id'], sync_context['teams'][1]['id'], sync_context['matchId']):
                    raise ValueError('Результат уже относится к другому контексту Main.')
            elif sync_context is not None:
                if not final or winning_side not in (2, 3):
                    raise ValueError('Для синхронизации выберите подтверждённого победителя.')
                if sync_context.get('matchId') != match_id:
                    raise ValueError('ID матча в DSM не совпадает с активным матчем Main.')
                snapshot = self._result_snapshot(match_id)
                if snapshot is None:
                    return False
                address, port = lan_address(sync_address), int(sync_port)
                if not 1024 <= port <= 65535:
                    raise ValueError('Некорректный порт Main.')
                request = build_request(sync_context, winning_side, snapshot)
                self._db.execute('INSERT INTO tournament_result_outbox(match_id,request_id,address,port,request) VALUES (?,?,?,?,?)',
                                 (match_id, request['requestId'], address, port, json.dumps(request, ensure_ascii=False)))
            cursor = self._db.execute("""UPDATE matches SET final=?, winning_side=?, result_source='operator'
                WHERE match_id=?""", (final, winning_side if final else None, match_id))
            if cursor.rowcount and _on_record is not None:
                _on_record(self._db)
            return cursor.rowcount > 0

    def close(self):
        with self._lock:
            self._db.close()
