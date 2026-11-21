"""Backfill incomplete Panorama KDA from the same SourceTV broadcast clock."""

from collections import deque
import json
import math
from time import monotonic

from PySide6.QtCore import QObject, QProcess

from .source_tv_panel import SOURCE_TV, node_executable


STATS = ('kills', 'deaths', 'assists')
PROFILE_STATS = {'heroId': 1, 'heroDamage': 0, 'rank': 1, 'lane': 1, 'killStreak': 0}


def _clock(text):
    if not isinstance(text, str):
        return None
    minutes, delimiter, seconds = text.partition(':')
    if not delimiter or not minutes.isascii() or not seconds.isascii() or not minutes.isdecimal() or not seconds.isdecimal():
        return None
    return int(minutes) * 60 + int(seconds)


def fill_kda(snapshot, history):
    current = _clock(snapshot.get('gameClock'))
    if current is None:
        return snapshot
    source = next((row for row in reversed(history) if 0 <= current - row['gameSeconds'] <= 7), None)
    if source is None:
        return snapshot
    identities = {}
    for player in source['players']:
        name = (player.get('name') or '').strip()
        key = player.get('team'), name
        if not name or key in identities or any(type(player.get(field)) is not int for field in STATS):
            return snapshot
        identities[key] = player
    native = [(team['side'], player['name'].strip()) for team in snapshot['teams'] for player in team['players']]
    if len(native) != 12 or len(set(native)) != 12 or set(native) != set(identities):
        return snapshot

    changed = False
    enriched = False
    teams = []
    for team in snapshot['teams']:
        players = []
        for player in team['players']:
            replay = identities[team['side'], player['name'].strip()]
            stats = {field: max(player.get(field) or 0, replay[field]) for field in STATS}
            changed |= any(player.get(field) != stats[field] for field in STATS)
            merged = {**player, **stats}
            profile = {key: replay[key] for key, minimum in PROFILE_STATS.items()
                       if type(replay.get(key)) is int and replay[key] >= minimum}
            account = replay.get('accountId')
            if type(account) is int and 0 < account <= 0xffffffff:
                profile['_accountId'] = account
            merged.update(profile)
            enriched |= bool(profile)
            players.append(merged)
        kills = sum(player['kills'] for player in players)
        changed |= kills != team.get('kills')
        teams.append({**team, 'kills': kills, 'players': players})
    result = {**snapshot, 'teams': teams} if changed or enriched else snapshot
    if changed:
        result['kdaSource'] = 'panorama+sourcetv'
    selected = snapshot.get('selected', {})
    selected_name = (selected.get('player') or '').strip()
    matching = [player for (_, name), player in identities.items() if name == selected_name]
    if len(matching) == 1:
        replay = matching[0]
        extra = {}
        if isinstance(replay.get('loadout'), list):
            extra['loadout'] = replay['loadout']
        if type(replay.get('killStreak')) is int and replay['killStreak'] >= 0:
            extra['killStreak'] = replay['killStreak']
        if extra:
            result = {**result, 'selected': {**selected, **extra}}
    return result


def use_current_team_kills(snapshot):
    teams = []
    for team in snapshot['teams']:
        kills = [player.get('kills') for player in team['players']]
        # The native team label can retain the previous match's result.
        if len(kills) == 6 and all(type(value) is int for value in kills):
            team = {**team, 'kills': sum(kills)}
        teams.append(team)
    return {**snapshot, 'teams': teams}


class BroadcastKda(QObject):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.process = QProcess(self)
        self.process.readyReadStandardOutput.connect(self._read)
        self.process.readyReadStandardError.connect(self.process.readAllStandardError)
        self.source = None
        self._worker_source = None
        self._retry_at = 0
        self.history = deque(maxlen=180)

    def update(self, source, snapshot):
        if source != self.source:
            self.source, self._retry_at = source, 0
            self.history.clear()
            if self.process.state() != QProcess.ProcessState.NotRunning:
                self.process.kill()
        if source and snapshot and self.process.state() == QProcess.ProcessState.NotRunning and monotonic() >= self._retry_at:
            self._retry_at = monotonic() + 12
            node = node_executable()
            if node and (SOURCE_TV / 'node_modules' / '@deademx' / 'deadlock').is_dir():
                self.process.readAllStandardOutput()
                self._worker_source = source
                self.process.start(node, [str(SOURCE_TV / 'reader.mjs'), source, '60'])
        if not snapshot:
            return None
        snapshot = use_current_team_kills(snapshot)
        return fill_kda(snapshot, self.history)

    def _read(self):
        while self.process.canReadLine():
            line = bytes(self.process.readLine())
            if self._worker_source != self.source:
                continue
            try:
                row = json.loads(line)
                seconds = row.get('gameSeconds')
                if (row.get('type') == 'snapshot' and isinstance(row.get('players'), list) and
                        type(seconds) in (float, int) and math.isfinite(seconds) and seconds >= 0):
                    self.history.append(row)
            except (TypeError, ValueError, AttributeError):
                continue

    def close(self):
        self.source = None
        if self.process.state() != QProcess.ProcessState.NotRunning:
            self.process.kill()
            self.process.waitForFinished(1000)
