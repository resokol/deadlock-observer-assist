"""Collect stable match records and enrich confirmed roster slots with account IDs."""

from collections import defaultdict
from time import monotonic

from .history import _account, first_blood
from .stat_manager import MatchState


def roster_slots(frame):
    teams = frame.get('teams')
    if not isinstance(teams, list):
        players = frame.get('players')
        if not isinstance(players, list):
            return {}
        teams = [{'side': side, 'players': [player for player in players
                                           if isinstance(player, dict) and player.get('team') == side]}
                 for side in (2, 3)]
    return {(team['side'], slot): player for team in teams if isinstance(team, dict) and
            team.get('side') in (2, 3) and isinstance(team.get('players'), list)
            for slot, player in enumerate(team['players'][:6]) if isinstance(player, dict) and
            isinstance(player.get('name'), str) and player['name']}


def same_player(player, other, *, require_hero=False):
    if player['name'].casefold() != other['name'].casefold():
        return False
    for key in ('heroId', 'hero'):
        left, right = player.get(key), other.get(key)
        if left is not None and right is not None:
            return str(left).casefold() == str(right).casefold()
    return not require_hero


def roster_frames(frame):
    if not isinstance(frame, dict):
        return
    yield frame
    for key in ('panorama_roster', 'roster', 'telemetry', 'match'):
        candidate = frame.get(key)
        if isinstance(candidate, dict):
            parent_id = frame.get('matchId') or frame.get('panorama_match_id')
            yield {**candidate, 'matchId': candidate.get('matchId') or parent_id}


class HistoryCapture:
    def __init__(self, store, *, season, tournament_provider=lambda: 0, minimum_interval=0, track_broadcast=True):
        self.store = store
        self.season = season
        self.tournament_provider = tournament_provider
        self.state = MatchState(load_saved_kda=store.saved_live_players)
        self.metadata = {}
        self.sources = {}
        self.fingerprint = None
        self.minimum_interval = max(0, float(minimum_interval))
        self.track_broadcast = track_broadcast
        self.last_write = float("-inf")
        self.pending = None

    def observe(self, kind, frame):
        if not isinstance(frame, dict):
            return False
        if kind == 'match':
            if not self.receive_match(frame):
                return False
            # Only an accepted identified current match with a live roster
            # or its terminal owns the graphics feed; archive imports don't.
            match_id = str(frame['matchId']) if frame.get('matchId') else None
            terminal = frame.get('final') is True or frame.get('matchEnded') is True
            live = (bool(roster_slots(frame)) and self.state.observation_seconds(frame) is not None
                    and (frame.get('nativeMatchLive') is True and frame.get('matchEnded') is False
                         or frame.get('nativeMatchLive') is None and frame.get('status')=='live'))
            if self.track_broadcast and match_id==self.state.match_id and match_id and (terminal or live):
                self.store.observe_broadcast_match(match_id, frame.get('sampledAt'))
        elif kind in ('pov', 'panorama', 'source_tv', 'hud'):
            self.sources[kind] = frame
            # The match event has already incorporated combat fields from this
            # publication. These documents can only corroborate account identity.
        elif kind == 'heroes':
            if not self.state.supplement_hud({'matchId':frame.get('matchId'), 'heroes':frame}):
                return False
        else:
            return False
        return self.record()

    def receive_match(self, frame):
        match_id = frame.get('matchId')
        slots = roster_slots(frame)
        if not match_id:
            if not self.state.match_id or self.state.final:
                return False
            seconds = self.state.observation_seconds(frame)
            stamp = frame.get('sampledAt')
            if ((seconds is not None and self.state.clock is not None and seconds<self.state.clock) or
                (type(stamp) is int and self.state.sampled_at is not None and stamp<self.state.sampled_at)):
                return False
            slots = {position: player for position, player in slots.items()
                     if (known := self.state.players.get(position[0], {}).get(position[1])) and
                     same_player(known, player, require_hero=True)}
            if not slots:
                return False
            # Idless frames cannot supply the outcome or replace known roster slots.
            return self.state.update({'teams': self.teams(slots)}, supplement=True)
        match_id = str(match_id)
        old_id = self.state.match_id
        # Reject the transient 7+6 cut before roster_slots truncates each side.
        if match_id in self.state.retired_match_ids and any(
                len(t['players']) > 6 for t in frame.get('teams') or ()
                if isinstance(t, dict) and isinstance(t.get('players'), list)):
            return False
        if match_id != old_id and not slots:
            return False
        if not any((slots, frame.get('final'), frame.get('matchEnded'),frame.get('startedAt'), frame.get('startTime'))):
            return False
        if old_id is not None and match_id != old_id:
            self.flush()
        older = self.state.older_same_match(frame)
        if not self.state.update({**frame, 'matchId': match_id, 'teams': self.teams(slots)}, allow_new_final=True):
            return False
        if match_id!=old_id:
            # Retain the same MatchState to keep its retired-ID protection;
            # reset only the per-match auxiliary metadata after an accepted ID.
            if old_id is not None:
                self.sources = {kind: value for kind,value in self.sources.items()
                                if any(str(source.get('matchId'))==match_id for source in roster_frames(value))}
            self.metadata={}
        blood=first_blood(frame)
        if blood and ('firstBlood' not in self.metadata or blood['gameSeconds'] is not None):
            self.metadata['firstBlood']=blood
        if not older:
            self.metadata.update({key: frame[key] for key in
                                  ('startedAt','startTime','sampledAt','durationSeconds','gameClock')
                                  if frame.get(key) is not None})
        if frame.get('matchEnded') is True:
            self.metadata['matchEnded']=True
            self.metadata['nativeMatchLive']=False
            if frame.get('finalEvidence')=='native-visible-match-end':
                self.metadata['finalEvidence']=frame['finalEvidence']
            if frame.get('matchBinding') in ('native-lifecycle-v2','official-match-metadata'):
                self.metadata['matchBinding']=frame['matchBinding']
            if frame.get('terminalGameClock') is not None:
                self.metadata.update(terminalGameClock=frame['terminalGameClock'],gameClock=frame['terminalGameClock'])
            if frame.get('terminalSampledAt') is not None:
                self.metadata['terminalSampledAt']=frame['terminalSampledAt']
        elif frame.get('nativeMatchLive') is True and frame.get('matchEnded') is False and not self.state.final:
            self.metadata.update(nativeMatchLive=True,matchEnded=False)
            for field in ('finalEvidence','terminalGameClock','terminalSampledAt','matchBinding'):
                self.metadata.pop(field,None)
            if frame.get('matchBinding')=='native-lifecycle-v2':
                self.metadata['matchBinding']=frame['matchBinding']
        return True

    @staticmethod
    def teams(slots):
        teams = {}
        for (side, index), player in slots.items():
            teams.setdefault(side, [None] * 6)[index] = player
        return [{'side': side, 'players': players} for side, players in teams.items()]

    def record(self):
        if not self.state.match_id:
            return False
        slots = {(side, index): dict(player) for side, index, player in self.state.player_slots()}
        identities = defaultdict(set)
        for source in self.sources.values():
            for frame in roster_frames(source):
                frame_id = frame.get('matchId')
                if frame_id and str(frame_id) != self.state.match_id:
                    continue
                roster = roster_slots(frame)
                for position, player in slots.items():
                    if _account(player):
                        continue
                    side, _ = position
                    if frame_id:
                        candidates = [other for (team, _slot), other in roster.items()
                                      if team == side and same_player(player, other)]
                        if sum(team == side and same_player(player, other)
                               for (team, _slot), other in slots.items()) != 1:
                            continue
                    else:
                        other = roster.get(position)
                        candidates = [other] if other and same_player(player, other, require_hero=True) else []
                    if len(candidates) == 1 and (account := _account(candidates[0])):
                        identities[position].add(account)
        for position, accounts in identities.items():
            if len(accounts) == 1:
                slots[position]['accountId'] = next(iter(accounts))
        snapshot = {**self.metadata, 'matchId': self.state.match_id, 'final': self.state.final,
                    'winningSide': self.state.winner, 'teams': self.teams(slots)}
        if snapshot == self.fingerprint:
            return False
        self.pending = (snapshot, self.tournament_provider())
        if snapshot['final'] or self.fingerprint is None or self.fingerprint.get('matchId') != snapshot['matchId'] or monotonic()-self.last_write >= self.minimum_interval:
            return self.flush()
        return False

    def flush(self):
        if self.pending is None:
            return False
        snapshot, tournament_id = self.pending
        if snapshot == self.fingerprint:
            self.pending = None
            return False
        changed = self.store.record_match(snapshot, season=self.season, tournament_id=tournament_id)
        self.fingerprint = snapshot
        self.pending = None
        self.last_write = monotonic()
        return bool(changed)
