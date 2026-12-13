"""Durable, local match backup using the Stat Manager history schema.

The backup never feeds the live overlay. A disappearing telemetry stream is
not a result; only an actual final frame or an operator-confirmed tournament
result can mark a match final.
"""

from contextlib import closing
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import re
import sqlite3
from threading import Condition, Thread
from time import monotonic, time
from uuid import uuid4

from .match_lifecycle import VERIFIED_END, BOUND_END, OFFICIAL_END, bound_final, resumes_legacy_final
from stat_manager.history import HistoryStore, first_blood
from stat_manager.stat_manager import MatchState, player_account


def _match_id(value):
    if isinstance(value, bool) or not re.fullmatch(r'[0-9]{1,20}', str(value)) or not int(value):
        return None
    return str(int(value))


def _seconds(text):
    match = re.fullmatch(r'(\d{1,4}):([0-5]\d)', text) if isinstance(text, str) else None
    return 60 * int(match[1]) + int(match[2]) if match else None


def _teams(value):
    if not isinstance(value, list):
        return []
    result = {}
    for team in value:
        if not isinstance(team, dict) or team.get('side') not in (2, 3) or not isinstance(team.get('players'), list):
            continue
        players = [p if isinstance(p, dict) and isinstance(p.get('name'), str) and p['name'] else None
                   for p in team['players'][:6]]
        if any(players) and team['side'] not in result:
            result[team['side']] = {**team, 'players': players}
    return list(result.values())


def _frame(value, match_id):
    if not isinstance(value, dict):
        return None
    if value.get('terminalUnverified') is True:
        # New manager running with an old mounted sampler: legacy terminal
        # hints may hide game graphics but must not create a durable result.
        return None
    ident = _match_id(match_id if match_id is not None else value.get('matchId'))
    given = value.get('matchId')
    if ident is None or (given is not None and _match_id(given) != ident):
        return None
    if not _teams(value.get('teams')) and value.get('final') is not True and value.get('matchEnded') is not True:
        return None
    snapshot = deepcopy(value)
    blood=first_blood(value)
    if blood:
        snapshot['firstBlood']=blood
    teams = _teams(snapshot.get('teams'))
    for team in teams:
        for player in team['players']:
            if player is not None:
                for key in ('_accountId', 'accountId'):
                    if type(player.get(key)) in (str, int) and str(player[key]) == '0':
                        player.pop(key)
    final = value.get('final') is True or value.get('matchEnded') is True
    snapshot.update(matchId=ident, teams=teams, final=final,
                    winningSide=value.get('winningSide') if final and type(value.get('winningSide')) is int
                    and value['winningSide'] in (2, 3) else None)
    return snapshot


def _same_hero(first, second):
    if not isinstance(first,dict) or not isinstance(second,dict):
        return False
    left,right = first.get('heroId'),second.get('heroId')
    if left is not None and right is not None:
        return str(left)==str(right)
    left,right = first.get('hero'),second.get('hero')
    return (isinstance(left,str) and isinstance(right,str) and bool(left.strip())
            and left.strip().casefold()==right.strip().casefold())


def _retain_slot_accounts(previous, current):
    """A renamed player can retain an actual observed ID only in their unique hero/slot."""
    if previous.get('matchId') != current.get('matchId'):
        return current
    teams = {t['side']:t['players'] for t in previous.get('teams', [])}
    result = None
    for team_index,team in enumerate(current['teams']):
        prior = teams.get(team['side'], [])
        roster = team['players']
        if len(prior)!=len(roster):
            continue  # compact/partial lists are not stable slot coordinates
        for slot,observed in enumerate(roster):
            old = prior[slot]
            if not isinstance(observed,dict) or not isinstance(old,dict):
                continue
            if any(observed.get(key) not in (None,'',0,'0') for key in ('_accountId','accountId')):
                continue
            account = player_account(old)
            if account is None or not _same_hero(old,observed):
                continue
            if sum(_same_hero(old,p) for p in prior)!=1 or sum(_same_hero(observed,p) for p in roster)!=1:
                continue
            x,y=old.get('portraitX'),observed.get('portraitX')
            if not (type(x) in (int,float) and type(y) in (int,float) and abs(x-y)<=1):
                continue  # require actual unchanged spectator slot, not list order alone
            if result is None:
                result=deepcopy(current)
            result['teams'][team_index]['players'][slot]['_accountId']=account
    return result if result is not None else current


def verified_counters(prior, official, *, awards_only=False):
    """Update delayed measurements only. Names, slots and the native result stay put."""
    if (prior.get('matchBinding') not in ((BOUND_END,OFFICIAL_END) if awards_only else (BOUND_END,)) or prior.get('finalEvidence')!=VERIFIED_END
            or prior.get('matchId')!=official.get('matchId') or prior.get('winningSide')!=official.get('winningSide')):
        return None
    clock=_seconds(prior.get('terminalGameClock') or prior.get('gameClock'))
    if clock is None or abs(clock-official['durationSeconds'])>5:
        return None
    def key(t,p):
        return t['side'],player_account(p),str(p.get('heroId'))
    exact={key(t,p):p for t in official['teams'] for p in t['players']}
    winners = [k for k,p in exact.items() if type(p.get('mvpRank')) is int and p['mvpRank'] == 1]
    native = {key(t,p):p['mvpRank'] for t in prior['teams'] for p in t['players']
              if p and p.get('statisticsSources',{}).get('mvpRank') == 'panorama' and 'mvpRank' in p}
    unique_mvp = (len(winners) == 1 and native.get(winners[0],1) == 1
                  and all(rank != 1 or k == winners[0] for k,rank in native.items()))
    if awards_only and not unique_mvp:
        return None
    result=deepcopy(prior)
    seen=set()
    for t in result['teams']:
        for p in t['players']:
            if not p:
                return None
            ident=key(t,p)
            if ident in seen or ident not in exact:
                return None
            seen.add(ident)
            sample=exact[ident]
            sources=p.setdefault('statisticsSources',{})
            if unique_mvp and 'mvpRank' in sample and sources.get('mvpRank') != 'panorama':
                p['mvpRank'] = sample['mvpRank']
                sources['mvpRank'] = 'official'
            if awards_only:
                continue
            for field in ('kills','deaths','assists','heroDamage','objectiveDamage','heroHealing',
                          'selfHealing','accuracy','headshotRate','souls'):
                if field not in sample or sources.get(field)=='panorama':
                    continue
                if field=='souls':
                    p['netWorth']=sample[field]
                    p['soulsPerMinute']=60*sample[field]/clock if clock else None
                elif field=='heroHealing':
                    p['healing']=sample[field]
                elif p.get(field) is not None and sources.get(field)!='sourcetv':
                    continue
                p[field]=sample[field]
                sources[field]='official'
            if 'ownedItemIds' in sample:
                p.update(ownedItemIds=sample['ownedItemIds'],inventoryGameSeconds=clock)
        if not awards_only and all(type(p.get('kills')) is int for p in t['players']):
            t['kills']=sum(p['kills'] for p in t['players'])
    if seen!=set(exact) or not seen:
        return None
    if awards_only:
        return result
    return {**result,'matchBinding':OFFICIAL_END,'verifiedPlayerTotals':True}


def _merge(previous, current):
    """Merge a real observation, retaining known roster slots and metrics.

    Use the same slot matching as DSM. A later frame with an older match clock
    may be a replay and must not overwrite the final/newer observation.
    """
    if previous is None:
        return current if current['teams'] else None
    if previous.get('verifiedPlayerTotals') and not current.get('verifiedPlayerTotals'):
        # A late native awards panel can follow the coordinator's last
        # counter sample. Transfer only the ranks into the verified roster.
        if (bound_final(current) and current.get('matchId') == previous.get('matchId')
                and any(p and p.get('mvpRank') == 1 and (p.get('statisticsSources') or {}).get('mvpRank') == 'panorama'
                        for team in current['teams'] for p in team['players'])):
            state = MatchState()
            state.match_id, state.winner, state.final = previous['matchId'], previous.get('winningSide'), True
            state.players = {team['side']:{i:p for i,p in enumerate(team['players']) if p} for team in previous['teams']}
            if state.apply_final_awards(current):
                return {**previous, 'teams':[{**t,'players':[state.players[t['side']].get(i)
                            for i in range(len(t['players']))]} for t in previous['teams']]}
        return previous
    if previous.get('final') and not previous.get('teams') and current.get('teams'):
        return {**current, 'final': True, 'winningSide': previous.get('winningSide')}
    if previous.get('final') and not current.get('final'):
        return previous
    old_clock, clock = _seconds(previous.get('gameClock')), _seconds(current.get('gameClock'))
    old_stamp, stamp = previous.get('sampledAt'), current.get('sampledAt')
    stale = (clock is not None and old_clock is not None and clock < old_clock or
             type(stamp) is int and type(old_stamp) is int and stamp < old_stamp)
    if stale or not current['teams']:
        # A late explicit result may contain no roster or a delayed clock.
        if current.get('final') and not previous.get('final'):
            return {**previous, 'final': True, 'winningSide': current.get('winningSide')}
        if (current.get('final') and previous.get('final') and
                previous.get('winningSide') is None and current.get('winningSide') in (2, 3)):
            return {**previous, 'winningSide': current['winningSide']}
        return previous
    current = _retain_slot_accounts(previous,current)
    state = MatchState()
    state.update(previous)
    if not state.update(current):
        return previous
    result = {**previous, **{key: value for key, value in current.items()
                            if key != 'teams' and value is not None}}
    metadata = {}
    for team in [*previous.get('teams', []), *current['teams']]:
        side = team['side']
        metadata[side] = {**metadata.get(side, {}), **{k: v for k, v in team.items()
                                                     if k != 'players' and v is not None}}
    teams = {}
    for side, slot, player in state.player_slots():
        teams.setdefault(side, [None] * 6)[slot] = player
    result['teams'] = [{**metadata.get(side, {'side': side}), 'players': players}
                       for side, players in sorted(teams.items())]
    # Preserve the original observed order, including holes in partial rosters,
    # while avoiding needless trailing null slots.
    for team in result['teams']:
        while team['players'] and team['players'][-1] is None:
            team['players'].pop()
    result['final'] = state.final
    result['winningSide'] = (previous['winningSide'] if previous.get('final') and previous.get('winningSide') in (2, 3)
                             else state.winner)
    return result


def _game_final(previous, current, prior_live=None):
    """Only a native end flag creates a final archive entry; never use operator results."""
    native = current.get('matchEnded') is True
    if previous is None and not native:
        return None
    # A later same-match frame may enrich the frozen roster even if the
    # transient native end flag disappeared. Reject rewound/replayed frames.
    candidate = {**current, 'matchEnded': True, 'final': True,
                 'winningSide': current.get('winningSide') if native else None}
    if previous is not None and bound_final(candidate) and not bound_final(previous):
        previous=None  # stronger match-bound evidence supersedes old unbound terminal
    if previous is not None:
        if previous.get('finalEvidence')==VERIFIED_END and (current.get('nativeMatchLive') is True or
                native and current.get('finalEvidence')!=VERIFIED_END):
            return previous  # a verified final cannot be changed by a live replay
        if not native and (_seconds(current.get('gameClock')) is None or
                           _seconds(previous.get('gameClock')) is None):
            return previous
        end_clock=previous.get('terminalGameClock') or candidate.get('terminalGameClock')
        if end_clock and _seconds(end_clock) is not None:
            candidate={**candidate,'gameClock':end_clock}
        merged = _merge(previous, candidate) or previous
        return {**merged, 'matchEnded': True, 'final': True, 'nativeMatchLive':False,
                **({'gameClock':end_clock,'terminalGameClock':end_clock} if end_clock else {}),
                **({'matchBinding':previous['matchBinding']} if bound_final(previous) and not merged.get('verifiedPlayerTotals') else {}),
                **({'finalEvidence':VERIFIED_END} if VERIFIED_END in (previous.get('finalEvidence'),candidate.get('finalEvidence')) else {}),
                'winningSide': previous.get('winningSide') or (candidate.get('winningSide') if native else None)}
    if prior_live is not None:
        # The backup may have an explicitly confirmed winner; it is not evidence
        # from the game, so strip it before merging the final observation.
        clean = {**prior_live, 'final': False, 'winningSide': None}
        candidate = _merge(clean, candidate) or candidate
        received_clock, last_clock = _seconds(current.get('gameClock')), _seconds(candidate.get('gameClock'))
        if received_clock is not None and (last_clock is None or received_clock >= last_clock):
            # A rosterless terminal flag still establishes the final clock.
            # Do not permit an older replay to fill this gap afterward.
            candidate = {**candidate, 'gameClock': current['gameClock']}
            if type(current.get('sampledAt')) is int:
                candidate['sampledAt'] = max(current['sampledAt'], candidate.get('sampledAt') or 0)
    end_clock=current.get('terminalGameClock')
    return {**candidate, 'matchEnded': True, 'final': True, 'nativeMatchLive':False,
            **({'gameClock':end_clock,'terminalGameClock':end_clock,'terminalSampledAt':current.get('terminalSampledAt')} if end_clock else {}),
            **({'matchBinding':current['matchBinding']} if bound_final(current) else {}),
            **({'finalEvidence':VERIFIED_END} if current.get('finalEvidence')==VERIFIED_END else {}),
            'winningSide': current.get('winningSide') if native else None}


def merge_tournament_observation(previous, value, match_id):
    """Retain the verified same-match roster for operator result/registration.

    The public live graphics still use raw current telemetry. A transient
    missing SourceTV ID or partial postgame roster must not replace the
    authoritative earlier observation for this exact Match ID.
    """
    candidate = _frame(value, match_id)
    if candidate is None:
        return previous
    if previous is not None and previous.get('matchId') != candidate['matchId']:
        previous = None
    if resumes_legacy_final(previous,candidate):
        needs_bound=previous.get('finalEvidence')==VERIFIED_END or previous.get('winningSide') is not None
        previous={k:v for k,v in previous.items() if k not in ('finalEvidence','matchBinding','terminalGameClock','terminalSampledAt')}
        previous={**previous,'final':False,'matchEnded':False,'winningSide':None,'_legacyFinalRetracted':True,'_requiresBoundEnd':needs_bound}
    if ((previous or {}).get('_legacyFinalRetracted') is True and candidate.get('matchEnded') is True and
            (candidate.get('finalEvidence')!=VERIFIED_END or previous.get('_requiresBoundEnd') is True and not bound_final(candidate))):
        return previous
    if candidate.get('matchEnded') is True or (previous or {}).get('matchEnded') is True:
        return _game_final(previous if (previous or {}).get('matchEnded') is True else None,
                           candidate, prior_live=previous)
    return _merge(previous, candidate) or previous


class MatchBackup:
    """Coalesced disk writer with an explicit shutdown flush.

    The normalized tables are the actual DSM HistoryStore tables. An extra
    table preserves the latest meaningful merged raw telemetry by match ID.
    """

    def __init__(self, path, *, interval=1.0):
        self.path = Path(path)
        self._store = HistoryStore(self.path)
        try:
            with closing(sqlite3.connect(self.path)) as db, db:
                db.execute('''CREATE TABLE IF NOT EXISTS hud_snapshots (
                    match_id TEXT PRIMARY KEY REFERENCES matches(match_id),
                    observed_at REAL NOT NULL, payload TEXT NOT NULL)''')
                db.execute('''CREATE TABLE IF NOT EXISTS hud_game_finals (
                    match_id TEXT PRIMARY KEY, revision INTEGER NOT NULL UNIQUE,
                    observed_at REAL NOT NULL, payload TEXT NOT NULL)''')
                db.execute('''CREATE TABLE IF NOT EXISTS hud_retracted_game_finals (
                    match_id TEXT PRIMARY KEY, observed_at REAL NOT NULL, payload TEXT NOT NULL)''')
                db.execute('''CREATE TABLE IF NOT EXISTS hud_checkpoints (
                    revision INTEGER PRIMARY KEY AUTOINCREMENT, match_id TEXT NOT NULL,
                    digest TEXT NOT NULL UNIQUE, observed_at REAL NOT NULL, payload TEXT NOT NULL)''')
                db.execute("""CREATE INDEX IF NOT EXISTS hud_checkpoint_tournament
                    ON hud_checkpoints(json_extract(payload,'$.overlayCheckpoint.tournamentId'), match_id, revision DESC)
                    WHERE json_valid(payload)""")
                db.execute('CREATE TABLE IF NOT EXISTS hud_hidden_matches (match_id TEXT PRIMARY KEY, hidden_at REAL NOT NULL)')
                db.execute('CREATE TABLE IF NOT EXISTS hud_game_final_meta (id INTEGER PRIMARY KEY CHECK(id=1), archive_id TEXT NOT NULL)')
                db.execute('INSERT OR IGNORE INTO hud_game_final_meta(id, archive_id) VALUES(1, ?)',
                           (uuid4().hex,))
        except BaseException:
            self._store.close()
            raise
        self._interval = max(0., float(interval))
        self._condition = Condition()
        self._pending = {}
        self._confirmations = {}
        self._known_results = {}
        self._writing = self._force = self._closing = self._closed = False
        self._error = None
        self._worker = Thread(target=self._run, name='HUD-match-backup', daemon=True)
        self._worker.start()

    @property
    def error(self):
        with self._condition:
            return self._error

    def observe(self, value, match_id=None):
        candidate = _frame(value, match_id)
        if candidate is None:
            return False
        ident = candidate['matchId']
        stamp = time()
        with self._condition:
            if self._closing:
                return False
            if ident in self._pending:
                prior, _ = self._pending[ident]
                merged = merge_tournament_observation(prior,candidate,ident)
                if merged is prior:
                    return False
                candidate = merged
            if candidate is None:
                return False
            self._pending[ident] = candidate, stamp
            if candidate.get('matchEnded') is True:
                self._force=True
            self._condition.notify()
        return True

    def confirm_results(self, results):
        """Record only explicitly confirmed existing match results.

        Tournament edits and repeated peer snapshots are idempotent. Keep a
        known result for a pending observation that has not reached disk yet.
        """
        if not isinstance(results, dict):
            return
        valid = {ident: winner for key, winner in results.items()
                 if (ident := _match_id(key)) is not None and type(winner) is int and winner in (2, 3)}
        with self._condition:
            if self._closing:
                return
            for ident, winner in valid.items():
                prior = self._known_results.get(ident)
                if prior is None:
                    self._known_results[ident] = winner
                    self._confirmations[ident] = winner
                elif prior != winner:
                    self._error = 'Conflicting confirmed tournament result for match ' + ident
            self._condition.notify()

    def recover_observation(self, match_id):
        """Read one previously verified Match ID when the spectator reconnects.

        Never wait for a disk flush from a live UI frame. Include the pending
        coalesced observation when available; committed history survives a
        HUD restart as a separate fallback.
        """
        ident = _match_id(match_id)
        if ident is None:
            return None
        with self._condition:
            pending = self._pending.get(ident)
            candidate = deepcopy(pending[0]) if pending else None
        final = self.game_final_record(ident)
        saved = final['records'][0]['snapshot'] if final else self._read_snapshot(ident)
        if candidate is None:
            return saved
        if saved is None:
            return candidate
        return merge_tournament_observation(saved, candidate, ident)

    def _read_snapshot(self, ident):
        with closing(sqlite3.connect(self.path, timeout=2)) as db:
            row = db.execute('SELECT payload FROM hud_snapshots WHERE match_id=?', (ident,)).fetchone()
            return json.loads(row[0]) if row else None

    @staticmethod
    def _write_raw(db, ident, observed_at, merged):
        payload = json.dumps(merged, ensure_ascii=False, allow_nan=False, separators=(',', ':'))
        db.execute('''INSERT INTO hud_snapshots (match_id, observed_at, payload) VALUES (?, ?, ?)
                      ON CONFLICT(match_id) DO UPDATE SET observed_at=excluded.observed_at,
                      payload=excluded.payload''', (ident, observed_at, payload))

    def _persist(self, ident, candidate, observed_at):
        old = self._read_snapshot(ident)
        self._persist_game_final(ident, candidate, observed_at, old)
        merged = merge_tournament_observation(old,candidate,ident)
        if merged is not None and candidate.get('matchEnded') is True and merged.get('matchEnded') is True:
            merged = {**merged, 'matchEnded': True, 'final': True}
        if merged is None or merged == old:
            return
        # An optional callback runs inside HistoryStore's own transaction:
        # the raw backup and its comparison rows commit (or roll back) together.
        self._store.record_match(merged, observed_at=observed_at,
                                 _on_record=lambda db: self._write_raw(db, ident, observed_at, merged))

    def _persist_game_final(self, ident, candidate, observed_at, prior_live):
        with closing(sqlite3.connect(self.path, timeout=2)) as db, db:
            row = db.execute('SELECT payload FROM hud_game_finals WHERE match_id=?', (ident,)).fetchone()
            previous = json.loads(row[0]) if row else None
            if resumes_legacy_final(previous,candidate):
                db.execute('INSERT OR REPLACE INTO hud_retracted_game_finals VALUES(?,?,?)',
                           (ident,observed_at,row[0]))
                db.execute('DELETE FROM hud_game_finals WHERE match_id=?',(ident,))
                db.execute('UPDATE hud_game_final_meta SET archive_id=? WHERE id=1',(uuid4().hex,))
                # A disconnected DSM can miss live SSE. Queue the actual
                # advancing roster as a durable retraction in the existing
                # bounded checkpoint feed, not as an operator snapshot.
                recovery=merge_tournament_observation(previous,candidate,ident)
                recovery={**recovery,'checkpointKind':'legacy-final-retraction','matchEnded':False,
                          'final':False,'winningSide':None,'nativeMatchLive':True}
                raw=json.dumps(recovery,ensure_ascii=False,allow_nan=False,sort_keys=True,separators=(',',':'))
                db.execute('INSERT OR IGNORE INTO hud_checkpoints(match_id,digest,observed_at,payload) VALUES(?,?,?,?)',
                           (ident,sha256(raw.encode()).hexdigest(),observed_at,raw))
                return
            retracted=db.execute('SELECT payload FROM hud_retracted_game_finals WHERE match_id=?',(ident,)).fetchone()
            if candidate.get('matchEnded') is True and retracted:
                old_retracted=json.loads(retracted[0])
                if candidate.get('finalEvidence')!=VERIFIED_END or (
                        (old_retracted.get('finalEvidence')==VERIFIED_END or old_retracted.get('winningSide') is not None)
                        and not bound_final(candidate)):
                    return  # ignore replay of previously retracted legacy flag
            final = _game_final(previous, candidate, prior_live)
            if final is None or final == previous:
                return
            payload = json.dumps(final, ensure_ascii=False, allow_nan=False, separators=(',', ':'))
            db.execute("""INSERT INTO hud_game_finals(match_id, revision, observed_at, payload)
                       VALUES (?, (SELECT COALESCE(MAX(revision), 0)+1 FROM hud_game_finals), ?, ?)
                       ON CONFLICT(match_id) DO UPDATE SET revision=excluded.revision,
                       observed_at=excluded.observed_at, payload=excluded.payload""",
                       (ident, observed_at, payload))

    def save_intermediate(self, value, match_id):
        """An operator checkpoint is durable before acknowledging the click."""
        snapshot = _frame(value, match_id)
        if snapshot is None or not snapshot['teams'] or snapshot['final'] or snapshot.get('matchEnded'):
            raise ValueError('Нет данных текущего незавершённого матча.')
        snapshot.update(final=False, winningSide=None, matchEnded=False)
        ident = snapshot['matchId']
        prior=self.game_final_record(ident)
        if prior and resumes_legacy_final(prior['records'][0]['snapshot'],snapshot):
            # Operator requested a checkpoint while the proven live
            # retraction is still pending on the coalesced writer.
            self.observe(snapshot,ident)
            self.flush()
        payload = json.dumps(snapshot, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(',', ':'))
        digest = sha256(payload.encode('utf-8')).hexdigest()
        with closing(sqlite3.connect(self.path,timeout=2)) as db, db:
            db.execute('BEGIN IMMEDIATE')
            if db.execute('SELECT 1 FROM hud_game_finals WHERE match_id=?',(ident,)).fetchone():
                raise ValueError('Матч уже завершён.')
            return bool(db.execute('INSERT OR IGNORE INTO hud_checkpoints(match_id,digest,observed_at,payload) VALUES(?,?,?,?)',
                                   (ident,digest,time(),payload)).rowcount)

    def overlay_finals(self, ids, latest=None):
        """Only finals already credited in the selected calendar, excluding hidden games."""
        if not ids:
            return {}
        with closing(sqlite3.connect(self.path,timeout=2)) as db:
            rows = db.execute("""SELECT requested.value, f.payload FROM json_each(?) requested
                LEFT JOIN hud_game_finals f ON f.match_id = requested.value
                WHERE requested.value NOT IN (SELECT match_id FROM hud_hidden_matches)""",
                (json.dumps(list(ids)),))
            result = {}
            for mid, raw in rows:
                # The UI can credit the map before the background writer commits it.
                # None means visible and credited, with no individual measurements yet.
                # A hidden ID is absent altogether.
                result[mid] = None
                snapshot = json.loads(raw) if raw else latest
                if snapshot and str(snapshot.get('matchId')) == mid and bound_final(snapshot):
                    result[mid] = snapshot
            return result

    def overlay_checkpoints(self, tournament_id):
        """Recover latest display checkpoint per match, prefer durable real final measurements."""
        with closing(sqlite3.connect(self.path,timeout=2)) as db:
            rows=db.execute("""SELECT c.payload,f.payload FROM hud_checkpoints c
                LEFT JOIN hud_game_finals f USING(match_id)
                JOIN (SELECT MAX(revision) AS revision FROM hud_checkpoints
                      WHERE json_valid(payload) AND match_id NOT IN (SELECT match_id FROM hud_hidden_matches) AND json_extract(payload,'$.overlayCheckpoint.tournamentId')=?
                      GROUP BY match_id) latest ON c.revision=latest.revision
                ORDER BY c.revision DESC""",(tournament_id,)).fetchall()
        result={}
        for raw,final in rows:
            snapshot=json.loads(raw);mid=snapshot['matchId']
            if mid not in result:
                result[mid]={**json.loads(final),'overlayCheckpoint':snapshot['overlayCheckpoint']} if final else snapshot
        return list(result.values())

    def intermediate_page(self, after=0):
        """Read bounded queued checkpoints only, not the automatic live archive."""
        with closing(sqlite3.connect(self.path,timeout=2)) as db:
            db.execute('BEGIN')
            archive_id = db.execute('SELECT archive_id FROM hud_game_final_meta WHERE id=1').fetchone()[0]
            records, size, cursor = [], 0, after
            for revision, stamp, raw in db.execute('SELECT revision, observed_at, payload FROM hud_checkpoints '
                                                    'WHERE revision>? AND match_id NOT IN (SELECT match_id FROM hud_hidden_matches) ORDER BY revision LIMIT 16', (after,)):
                size += len(raw.encode('utf-8'))
                if records and size > 4 * 1024 * 1024:
                    break
                records.append({'revision': revision, 'observedAt': stamp, 'snapshot': json.loads(raw)})
                cursor = revision
        return {'version':1,'archiveId':archive_id,'nextCursor':cursor,'records':records}

    def game_final_page(self, after=0):
        """Fetch bounded changes from the game-only final archive, never the full history."""
        with closing(sqlite3.connect(self.path, timeout=2)) as db:
            db.execute('BEGIN')
            archive_id = db.execute('SELECT archive_id FROM hud_game_final_meta WHERE id=1').fetchone()[0]
            records, size, cursor = [], 0, after
            for revision, stamp, raw in db.execute(
                    'SELECT revision, observed_at, payload FROM hud_game_finals '
                    'WHERE revision>? AND match_id NOT IN (SELECT match_id FROM hud_hidden_matches) ORDER BY revision LIMIT 16', (after,)):
                size += len(raw.encode('utf-8'))
                if records and size > 4 * 1024 * 1024:
                    break
                records.append({'revision': revision, 'observedAt': stamp, 'snapshot': json.loads(raw)})
                cursor = revision
            return {'version': 1, 'archiveId': archive_id, 'nextCursor': cursor, 'records': records}

    def game_final_record(self, match_id):
        """Fetch exactly one native-game final; operator results are not eligible."""
        ident = _match_id(match_id)
        if ident is None:
            return None
        with closing(sqlite3.connect(self.path, timeout=2)) as db:
            db.execute('BEGIN')
            archive_id = db.execute('SELECT archive_id FROM hud_game_final_meta WHERE id=1').fetchone()[0]
            row = db.execute('SELECT revision, observed_at, payload FROM hud_game_finals WHERE match_id=? AND match_id NOT IN (SELECT match_id FROM hud_hidden_matches)',
                             (ident,)).fetchone()
        if row is None:
            return None
        revision, stamp, raw = row
        return {'version': 1, 'archiveId': archive_id, 'nextCursor': revision,
                'records': [{'revision': revision, 'observedAt': stamp, 'snapshot': json.loads(raw)}]}

    def game_final_index(self):
        """Native end archive summary for the explicit final-only export chooser."""
        with closing(sqlite3.connect(self.path, timeout=2)) as db:
            rows = db.execute('SELECT match_id, observed_at, payload FROM hud_game_finals '
                              'WHERE match_id NOT IN (SELECT match_id FROM hud_hidden_matches) ORDER BY observed_at DESC, match_id DESC')
            return [{'match_id': ident, 'last_observed': stamp, 'duration_seconds': _seconds(snapshot.get('gameClock')),
                     'players': sum(p is not None for t in snapshot.get('teams', []) for p in t.get('players', [])),
                     'final': True, 'winning_side': snapshot.get('winningSide')}
                    for ident, stamp, raw in rows for snapshot in [json.loads(raw)]]

    def pending_legacy_metadata(self, limit=16):
        """Recent unbound native ends from earlier builds; no active gameplay queries."""
        with closing(sqlite3.connect(self.path,timeout=2)) as db:
            rows=db.execute("SELECT f.match_id,f.payload FROM hud_game_finals f LEFT JOIN matches m USING(match_id) "
                            "WHERE f.observed_at>? AND COALESCE(m.result_source,'')!='operator' "
                            "AND json_extract(f.payload,'$.finalEvidence')=? "
                            "AND COALESCE(json_extract(f.payload,'$.matchBinding'),'') NOT IN (?,?) "
                            "ORDER BY f.observed_at DESC LIMIT ?",
                            (time()-86400,VERIFIED_END,BOUND_END,OFFICIAL_END,max(1,min(64,int(limit)))))
            return [(ident,json.loads(raw)) for ident,raw in rows]

    def apply_completed_metadata(self, match_id, duration_seconds, side):
        """Reconcile only a retained old unbound game final by exact official result."""
        ident=_match_id(match_id)
        if ident is None or type(duration_seconds) is not int or not 0<duration_seconds<=86400 or type(side) is not int or side not in (2,3):
            return False
        with closing(sqlite3.connect(self.path,timeout=2)) as db,db:
            db.execute('BEGIN IMMEDIATE')
            row=db.execute('SELECT payload FROM hud_game_finals WHERE match_id=?',(ident,)).fetchone()
            if row is None or db.execute("SELECT 1 FROM matches WHERE match_id=? AND result_source='operator'",(ident,)).fetchone():
                return False
            prior=json.loads(row[0])
            if bound_final(prior) or prior.get('finalEvidence')!=VERIFIED_END:
                return False
            game_clock=f'{duration_seconds//60:02d}:{duration_seconds%60:02d}'
            corrected={**prior,'winningSide':side,'gameClock':game_clock,'terminalGameClock':game_clock,
                       'durationSeconds':duration_seconds,'matchBinding':OFFICIAL_END}
            db.execute('INSERT OR IGNORE INTO hud_retracted_game_finals VALUES(?,?,?)',(ident,time(),row[0]))
            raw=json.dumps(corrected,ensure_ascii=False,allow_nan=False,separators=(',',':'))
            db.execute("UPDATE hud_game_finals SET revision=(SELECT COALESCE(MAX(revision),0)+1 FROM hud_game_finals),"
                       "observed_at=?,payload=? WHERE match_id=?",(time(),raw,ident))
        self._store.record_match(corrected)
        return True

    def pending_game_awards(self):
        # Recover the latest on-air final on upgrade/restart. Avoid making a
        # sweep of the tournament or re-querying operator-edited results.
        from .final_winner import needs_award
        with closing(sqlite3.connect(self.path,timeout=2)) as db:
            row=db.execute("SELECT f.match_id,f.payload FROM hud_game_finals f LEFT JOIN matches m USING(match_id) "
                           "WHERE f.observed_at>? AND COALESCE(m.result_source,'')!='operator' "
                           "AND json_extract(f.payload,'$.finalEvidence')=? "
                           "AND json_extract(f.payload,'$.matchBinding') IN (?,?) "
                           "AND NOT EXISTS(SELECT 1 FROM hud_hidden_matches h WHERE h.match_id=f.match_id) "
                           "ORDER BY f.observed_at DESC LIMIT 1",
                           (time()-86400,VERIFIED_END,BOUND_END,OFFICIAL_END)).fetchone()
        if row:
            snapshot=json.loads(row[1])
            if snapshot.get('winningSide') in (2,3) and needs_award(snapshot):
                return [(row[0],snapshot)]
        return []

    def pending_game_winners(self, limit=16):
        with closing(sqlite3.connect(self.path,timeout=2)) as db:
            rows=db.execute("SELECT match_id,payload FROM hud_game_finals WHERE json_extract(payload,'$.winningSide') IS NULL "
                            "AND json_extract(payload,'$.finalEvidence')=? ORDER BY observed_at DESC LIMIT ?",
                            (VERIFIED_END,max(1,min(64,int(limit)))))
            return [(ident,json.loads(raw)) for ident,raw in rows]

    def game_final_ids(self):
        with closing(sqlite3.connect(self.path, timeout=2)) as db:
            return {row[0] for row in db.execute('SELECT match_id FROM hud_game_finals WHERE match_id NOT IN (SELECT match_id FROM hud_hidden_matches)')}

    def _confirm(self, ident, winner):
        with closing(sqlite3.connect(self.path, timeout=2)) as db:
            row = db.execute('SELECT final, winning_side, result_source FROM matches WHERE match_id=?',
                             (ident,)).fetchone()
            raw = db.execute('SELECT observed_at, payload FROM hud_snapshots WHERE match_id=?',
                             (ident,)).fetchone()
        if row is None:
            return
        if row[0] and row[2] == 'operator' and row[1] != winner:
            raise ValueError('Conflicting confirmed tournament result for match ' + ident)
        merged = {**json.loads(raw[1]), 'final': True, 'winningSide': winner} if raw else None
        if (not row[0] or row[1] != winner or row[2] != 'operator' or
                raw and merged != json.loads(raw[1])):
            self._store.set_result(ident, final=True, winning_side=winner,
                                   _on_record=lambda db: self._write_raw(db, ident, raw[0], merged)
                                   if raw else None)

    def _run(self):
        deadline = 0.
        while True:
            with self._condition:
                while True:
                    available = bool(self._pending or self._confirmations)
                    if self._closing and not available:
                        return
                    delay = deadline - monotonic()
                    if available and (self._closing or self._force or delay <= 0):
                        break
                    self._condition.wait(delay if available and delay > 0 else None)
                pending, confirmed = self._pending, self._confirmations
                self._pending, self._confirmations = {}, {}
                self._force, self._writing = False, True
                for ident in pending:
                    if ident in self._known_results:
                        confirmed[ident] = self._known_results[ident]
            try:
                for ident, (candidate, observed_at) in pending.items():
                    try:
                        self._persist(ident, candidate, observed_at)
                    except (OSError, sqlite3.Error, ValueError, TypeError) as error:
                        with self._condition:
                            self._error = str(error)
                for ident, winner in confirmed.items():
                    try:
                        self._confirm(ident, winner)
                    except (OSError, sqlite3.Error, ValueError, TypeError) as error:
                        with self._condition:
                            self._error = str(error)
            finally:
                with self._condition:
                    self._writing = False
                    deadline = monotonic() + self._interval
                    self._condition.notify_all()

    def flush(self):
        with self._condition:
            if self._closed:
                return
            while self._pending or self._confirmations or self._writing:
                self._force = True
                self._condition.notify_all()
                self._condition.wait()

    def clear_history(self, *, confirmed=False, keep_match=None):
        """Hide existing archive IDs, including queued exports, without deleting evidence."""
        if confirmed is not True:
            raise ValueError('Подтвердите изменение базы данных.')
        self.flush()
        with self._store._edit_transaction(True):
            db = self._store._db
            backup = self._store._edit_backup()
            count = db.execute("""INSERT OR IGNORE INTO hud_hidden_matches
                SELECT match_id,? FROM (SELECT match_id FROM matches UNION
                SELECT match_id FROM hud_game_finals UNION SELECT match_id FROM hud_checkpoints)
                WHERE match_id != ?""", (time(), str(keep_match or ''))).rowcount
        return {'backupPath': backup, 'affected': count}

    def matches(self):
        """Latest observation first, without exposing this archive to LAN clients."""
        with closing(sqlite3.connect(self.path, timeout=2)) as db:
            db.row_factory = sqlite3.Row
            rows = db.execute('''SELECT m.*, h.observed_at, COUNT(r.identity) AS players
                FROM matches m LEFT JOIN hud_snapshots h USING(match_id)
                LEFT JOIN player_results r USING(match_id) WHERE m.match_id NOT IN (SELECT match_id FROM hud_hidden_matches) GROUP BY m.match_id
                ORDER BY m.last_observed DESC, m.match_id DESC''').fetchall()
            return [dict(row) for row in rows]

    def records(self, match_id=None):
        """Consistent committed archive view across raw and comparison tables."""
        where, args = (' WHERE m.match_id=?', (match_id,)) if match_id is not None else (' WHERE 1=1', ())
        where += ' AND m.match_id NOT IN (SELECT match_id FROM hud_hidden_matches)'
        with closing(sqlite3.connect(self.path, timeout=2)) as db:
            db.row_factory = sqlite3.Row
            db.execute('BEGIN')
            matches = db.execute('''SELECT m.*, h.payload FROM matches m
                LEFT JOIN hud_snapshots h USING(match_id)''' + where +
                ' ORDER BY m.last_observed DESC, m.match_id DESC', args)
            records = {}
            for row in matches:
                match = dict(row)
                payload = match.pop('payload')
                records[match['match_id']] = {'match': match, 'players': [],
                                               'snapshot': json.loads(payload) if payload else None}
            where = (' WHERE r.match_id=?' if match_id is not None else ' WHERE 1=1') + ' AND r.match_id NOT IN (SELECT match_id FROM hud_hidden_matches)'
            players = db.execute('''SELECT r.*, p.account_id FROM player_results r
                JOIN players p USING(identity)''' + where + ' ORDER BY r.match_id, r.side, r.slot', args)
            for player in players:
                records[player['match_id']]['players'].append(dict(player))
            return list(records.values())

    def match(self, match_id):
        ident = _match_id(match_id)
        if ident is not None:
            return next(iter(self.records(ident)), None)
        return None

    def close(self):
        with self._condition:
            if self._closed:
                return
            self._closing = True
            self._condition.notify_all()
        self._worker.join()
        with self._condition:
            if not self._closed:
                self._store.close()
                self._closed = True
                self._condition.notify_all()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()
