"""Resolve a missing winner only for a game-confirmed, exact completed match."""
from collections import OrderedDict
import re
from threading import Condition, Thread
from time import monotonic


NATIVE_FINAL_EVIDENCE = 'native-visible-match-end'


def metadata_completed_result(document, match_id):
    info = document.get('match_info') if isinstance(document, dict) else None
    if not isinstance(info, dict) or str(info.get('match_id')) != match_id:
        return None
    duration, outcome, winning_team = (info.get(key) for key in ('duration_s', 'match_outcome', 'winning_team'))
    # Valve coordinator EMatchOutcome: TeamWin=0, Error=1, MatchDraw=2.
    # Lobby team 0 is in-game side 2; lobby team 1 is in-game side 3.
    if (type(duration) is int and 0 < duration <= 86400 and type(outcome) is int and outcome == 0
            and type(winning_team) is int and winning_team in (0, 1)):
        return duration, winning_team + 2
    return None


def metadata_winner(document, match_id):
    result = metadata_completed_result(document, match_id)
    return result[1] if result is not None else None


class FinalWinnerLookup:
    """Single background worker; no external lookup while a match is running."""
    def __init__(self, fetch, on_winner, *, on_completed_metadata=None, on_counters=None, retry_delays=(5, 15, 30, 60, 120, 300)):
        self._fetch, self._on_winner = fetch, on_winner
        self._on_completed_metadata = on_completed_metadata
        self._on_counters = on_counters
        self._delays = tuple(retry_delays) or (300,)
        # Keep the slow tail alive through a broadcast; a metadata upload may
        # take much longer than the first few attempts. Never query live games.
        self._max_attempts = max(24, len(self._delays))
        self._condition = Condition()
        self._pending = {}
        self._done = OrderedDict()
        self._totals = set()
        self._worker = None
        self._closed = False

    def _remember(self, ident):
        self._totals.discard(ident)
        self._done[ident] = None
        while len(self._done) > 512:
            self._done.popitem(last=False)

    def observe(self, match_id, snapshot, *, reconcile=False):
        if (not isinstance(snapshot, dict) or snapshot.get('matchEnded') is not True
                or snapshot.get('finalEvidence') != NATIVE_FINAL_EVIDENCE):
            return False
        if reconcile and (self._on_completed_metadata is None or snapshot.get('matchBinding') == 'native-lifecycle-v2'):
            return False
        ident = str(match_id or '')
        if not re.fullmatch(r'[1-9][0-9]{0,19}', ident):
            return False
        if snapshot.get('matchId') is not None and str(snapshot['matchId']) != ident:
            return False
        with self._condition:
            if self._closed:
                return False
            # A native winner can arrive before the last relay segment.
            needs_totals = self._on_counters and snapshot.get('matchBinding')=='native-lifecycle-v2' and any(
                isinstance(p,dict) and type(p.get('sourceTvAgeSeconds')) in (int,float) and p['sourceTvAgeSeconds']>2
                for t in snapshot.get('teams',[]) for p in t.get('players',[]))
            if needs_totals and ident not in self._done and (ident in self._pending or len(self._pending)<32):
                self._totals.add(ident)
            if not reconcile and ident not in self._totals and type(snapshot.get('winningSide')) is int and snapshot['winningSide'] in (2, 3):
                self._pending.pop(ident, None)
                if not self._on_counters or snapshot.get('matchBinding')!='native-lifecycle-v2':
                    self._remember(ident)
                self._condition.notify()
                return False
            pending = self._pending.get(ident)
            if ident in self._done or pending and (reconcile or not pending[3]) or not pending and len(self._pending) >= 32:
                return False
            # A new native terminal supersedes a legacy reconciliation job.
            # Job identity prevents a late response after a cancellation.
            self._pending[ident] = (monotonic(), 0, object(), reconcile)
            if self._worker is None:
                self._worker = Thread(target=self._run, name='HUD-final-winner', daemon=True)
                self._worker.start()
            self._condition.notify()
            return True

    def _run(self):
        while True:
            with self._condition:
                if self._closed:
                    return
                if not self._pending:
                    self._condition.wait()
                    continue
                ident = min(self._pending, key=lambda key: self._pending[key][0])
                due, attempt, token, reconcile = self._pending[ident]
                delay = due - monotonic()
                if delay > 0:
                    self._condition.wait(delay)
                    continue
            try:
                document = self._fetch(ident)
                result = metadata_completed_result(document, ident)
            except (OSError, ValueError, TypeError):
                result = None
            with self._condition:
                if self._closed:
                    return
                if self._pending.get(ident, (None, None, None))[2] is not token:
                    continue
                totals = ident in self._totals
                if result is not None:
                    self._pending.pop(ident, None)
                    self._remember(ident)
                    try:
                        duration, side = result
                        if reconcile:
                            self._on_completed_metadata(ident, duration, side)
                        else:
                            self._on_winner(ident, side)
                    except (OSError, ValueError):
                        # A failed durable observation is retried on restart.
                        pass
                elif attempt >= self._max_attempts:
                    self._pending.pop(ident, None)
                    self._remember(ident)
                else:
                    self._pending[ident] = (monotonic() + self._delays[min(attempt, len(self._delays) - 1)], attempt + 1, token, reconcile)

            # Database work must not hold the condition used by the live feed.
            if result is not None and totals and not reconcile:
                try:
                    self._on_counters(ident,document)
                except (OSError,ValueError,TypeError):
                    pass

    def close(self):
        with self._condition:
            self._closed = True
            self._pending.clear()
            self._condition.notify_all()
