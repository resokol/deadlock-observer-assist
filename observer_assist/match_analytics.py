"""Current-match rates and explicitly heuristic team outlook (not a trained model)."""
from math import exp, isfinite
import re


def clock_seconds(value):
    if isinstance(value, str) and (match := re.fullmatch(r'(\d{1,4}):([0-5]\d)', value)):
        return int(match[1]) * 60 + int(match[2])
    return None


def number(value):
    if type(value) in (int, float) and isfinite(value) and 0 <= value <= 1e9:
        return value
    if isinstance(value, str):
        cleaned = value.casefold().strip().replace(' ', '').replace('\u00a0', '').replace('\u202f', '')
        match = re.fullmatch(r'(\d+(?:[.,]\d+)?)(k|к|m|м)?', cleaned)
        if match:
            return number(float(match[1].replace(',', '.')) * (1000000 if match[2] in ('m', 'м') else 1000 if match[2] else 1))
    return None


def exact_souls(player):
    """Only whole, measured player totals. A compact HUD label has lost digits."""
    for field in ('souls', 'netWorth'):
        value = player.get(field)
        if isinstance(value, str):
            text = value.strip()
            if re.fullmatch(r'[0-9]{1,3}(?:[ ,\u00a0\u202f][0-9]{3}){1,2}', text):
                text = re.sub(r'[ ,\u00a0\u202f]', '', text)
            if not re.fullmatch(r'[0-9]{1,10}', text):
                continue
            value = int(text)
        if type(value) in (int, float) and 0 <= value <= 1_000_000_000 and int(value) == value:
            return int(value)
    return None


def player_rates(player, clock):
    elapsed = clock_seconds(clock)
    souls = number(player.get('netWorth'))
    if souls is None:
        souls = number(player.get('souls'))
    damage = number(player.get('heroDamage'))
    return {'soulsPerMinute': round(souls * 60 / elapsed) if elapsed and souls is not None else None,
            'damagePerMinute': round(damage * 60 / elapsed) if elapsed and damage is not None else None}


def _wealth(team):
    value = number(team.get('netWorth'))
    if value is not None:
        return value
    players = team.get('players') or []
    values = [number(p.get('netWorth', p.get('souls'))) for p in players]
    return sum(values) if values and all(v is not None for v in values) else None


def _alive(team):
    players = team.get('players') or []
    health = [number(p.get('hpPercent')) for p in players]
    if not health or not all(v is not None and v <= 100 for v in health):
        return None
    return sum(v > 0 for v in health) / len(health)


def _structures(team):
    info = team.get('structures')
    if isinstance(info, dict):
        guards, walkers = info.get('guardians'), info.get('walkers')
        if (isinstance(guards, list) and isinstance(walkers, list) and len(guards) in (3, 4)
                and len(guards) == len(walkers) and all(type(v) is bool for v in guards + walkers)):
            return (sum(guards) + 2 * sum(walkers)) / (3 * len(guards))
    return None


def win_estimate(snapshot):
    """Symmetric logistic rule with bounded percentages; omitted inputs are never guessed."""
    teams = {team.get('side'): team for team in ((snapshot or {}).get('teams') or []) if isinstance(team, dict)}
    if set(teams) != {2, 3}:
        return None
    left, right = teams[2], teams[3]
    a, b = _wealth(left), _wealth(right)
    clock = clock_seconds(snapshot.get('gameClock'))
    if a is None or b is None or a + b <= 0 or clock is None:
        return None
    time_weight = .85 + min(clock / 1800, 1.15)
    score = 5.0 * (a - b) / (a + b) * time_weight
    basis = ['economy', 'time']
    aa, ab = _alive(left), _alive(right)
    if aa is not None and ab is not None:
        score += 1.3 * (aa - ab)
        basis.append('alive')
    sa, sb = _structures(left), _structures(right)
    if sa is not None and sb is not None:
        score += 2.2 * (sa - sb)
        basis.append('structures')
    left_percent = min(98, max(2, round(100 / (1 + exp(-score)))))
    return {'left': left_percent, 'right': 100 - left_percent, 'method': 'heuristic', 'basis': basis}
