"""Transparent win estimates; the souls heuristic is not a calibrated model.

The fallback is sigmoid(6 * relative souls advantage), clamped to 1–99%.
Its scale is an explicit product heuristic, not fitted historical evidence.
Upstream percentages must sum to 100; fractions require unit='fraction'.
"""

from math import exp, isfinite

if __package__:
    from .stat_manager import number
else:
    from stat_manager import number


def _numeric(value):
    if isinstance(value, bool) or value is None:
        return None
    parsed = number(value)
    return parsed if parsed is not None and isfinite(parsed) and parsed >= 0 else None


def _souls(team):
    if 'netWorth' in team:
        return _numeric(team['netWorth'])
    players = team.get('players')
    if not isinstance(players, list) or len(players) != 6:
        return None
    values = [_numeric(player.get('souls', player.get('netWorth')))
              if isinstance(player, dict) else None for player in players]
    if any(value is None for value in values):
        return None
    total = sum(values)
    return total if isfinite(total) else None


def win_probability(snapshot):
    """Return complementary percentages, provenance, and availability.

    Callers must pass the current source frame, rather than retained UI rows.
    Waiting/stale/disconnected frames deliberately do not retain a prediction.
    """
    unavailable = {'status': 'unavailable', 'method': None, 'amber': None, 'sapphire': None}
    if not isinstance(snapshot, dict):
        return unavailable
    winner = snapshot.get('winningSide')
    if snapshot.get('final') is True and winner in (2, 3):
        return {'status': 'final', 'method': 'result',
                'amber': 100.0 if winner == 2 else 0.0,
                'sapphire': 100.0 if winner == 3 else 0.0}
    if snapshot.get('final') is True:
        return unavailable
    if snapshot.get('status') in ('waiting', 'stale', 'disconnected', 'error', 'unavailable', 'incomplete'):
        return unavailable
    upstream = snapshot.get('winProbability')
    if isinstance(upstream, dict) and upstream.get('unit', 'percent') in ('percent', 'fraction'):
        amber, sapphire = (_numeric(upstream.get(key)) for key in ('amber', 'sapphire'))
        scale = 1 if upstream.get('unit') == 'fraction' else 100
        if (amber is not None and sapphire is not None and amber <= scale and sapphire <= scale
                and abs(amber + sapphire - scale) < 1e-7):
            amber = round(100 * amber / scale, 1)
            return {'status': 'ready', 'method': 'upstream',
                    'amber': amber, 'sapphire': round(100 - amber, 1)}
    teams = snapshot.get('teams')
    if not isinstance(teams, list):
        return unavailable
    sides = {team['side']: team for team in teams if isinstance(team, dict)
             and type(team.get('side')) is int and team['side'] in (2, 3)}
    if 2 not in sides or 3 not in sides:
        return unavailable
    amber, sapphire = (_souls(sides[side]) for side in (2, 3))
    if amber is None or sapphire is None or max(amber, sapphire) == 0:
        return unavailable
    # Normalize before adding to avoid overflow for large finite inputs.
    maximum = max(amber, sapphire)
    left, right = amber / maximum, sapphire / maximum
    advantage = (left - right) / (left + right)
    chance = round(min(99.0, max(1.0, 100 / (1 + exp(-6 * advantage)))), 1)
    return {'status': 'ready', 'method': 'souls_heuristic_uncalibrated',
            'amber': chance, 'sapphire': round(100 - chance, 1)}
