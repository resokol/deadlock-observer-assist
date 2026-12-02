"""Stable table schemas for LAN tournament feeds and local exports."""

import re

from .history import METRICS
from .table_layout import global_cell


PLAYER_COLUMNS = ('identity', 'account_id', 'name', 'team_names', 'matches', 'wins', 'result_samples', 'win_rate',
                  'nicknames', 'kda_samples', 'kda',
                  *(key for metric in METRICS for key in (f'{metric}_samples', f'avg_{metric}',
                                                          f'max_{metric}', f'max_{metric}_match_id')))
TEAM_COLUMNS = ('team_id', 'name', 'tournament', 'matches', 'wins', 'losses', 'result_samples', 'win_rate',
                *(f'avg_{metric}' for metric in METRICS))
MATCH_COLUMNS = ('match_id', 'played_at', 'tournament', 'amber_team', 'sapphire_team', 'winner_team',
                 'result_source', 'duration_seconds')
_EXPORT = re.compile(r'tournament-([1-9][0-9]{0,17})-(players|teams|matches)(?:-([1-9][0-9]{0,17})'
                     r'(?:-([1-9][0-9]{0,17}))?)?')


def export_id(tournament_id, view, team_id=None, opponent_id=None):
    teams = sorted(key for key in (team_id, opponent_id) if key)
    return '-'.join(map(str, ('tournament', tournament_id, view, *teams)))


def tournament_table(store, identifier):
    match = _EXPORT.fullmatch(identifier)
    if match is None or store is None:
        return None
    tournament_id, view, team_id, opponent_id = match.groups()
    tournament_id = int(tournament_id)
    if not any(row['id'] == tournament_id for row in store.tournaments()):
        return None
    teams = {row['id'] for row in store.tournament_teams(tournament_id)}
    requested = [int(key) for key in (team_id, opponent_id) if key]
    if len(set(requested)) != len(requested) or not set(requested) <= teams:
        return None
    scope = {'tournament_id': tournament_id, 'team_id': int(team_id) if team_id else None,
             'opponent_id': int(opponent_id) if opponent_id else None}
    if view == 'teams':
        headers, records = TEAM_COLUMNS, store.team_summary(**scope)
    elif view == 'matches':
        headers, records = MATCH_COLUMNS, store.matches(**scope)
    else:
        headers, records = PLAYER_COLUMNS, store.summary(**scope)
    return headers, ([global_cell(row.get(key)) for key in headers] for row in records)
