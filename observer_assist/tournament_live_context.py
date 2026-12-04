"""Authenticated, read-only match-scoped context carried in Gold sync rows.

The ordinary Gold export remains unchanged; old readers ignore this optional
roster-scope row. No names are used as identity evidence.
"""
import re
from collections import Counter

from .tournaments import _observed_account

LIVE_CONTEXT = 'live_tournament_context'


def build_context(history, observation, match_id):
    data = getattr(history, 'data', None)
    if not data or not isinstance(observation, dict) or not match_id:
        return None
    if str(observation.get('matchId') or '') != str(match_id):
        return None
    teams = {t['id']: t for t in data['teams'] if not t.get('archived')}
    # The confirmed canonical result already carries both exact side IDs.
    if any(m['id'] == str(match_id) for m in data['matches']):
        return None
    left, right = history.left, history.right
    if left not in teams or right not in teams or left == right:
        return None
    bindings = []
    for side, team_id in ((2, left), (3, right)):
        roster = {str(p['accountId']): p['id'] for p in teams[team_id]['players']
                  if p.get('accountId') and not p.get('archived')}
        sources = [t for t in observation.get('teams', []) if isinstance(t, dict) and t.get('side') == side]
        if len(sources) != 1:
            continue
        slots = sources[0].get('players') or []
        if not isinstance(slots, list) or len(slots) > 6:
            continue
        heroes = Counter(p.get('heroId') for p in slots if isinstance(p, dict) and type(p.get('heroId')) is int)
        accounts = Counter(_observed_account(p) for p in slots if isinstance(p, dict))
        for slot, p in enumerate(slots):
            if not isinstance(p, dict):
                continue
            hero, account = p.get('heroId'), _observed_account(p)
            if (type(hero) is int and hero > 0 and heroes[hero] == 1 and account and
                    accounts[account] == 1 and str(account) in roster):
                bindings.append({'side': side, 'slot': slot, 'hero_id': hero,
                                 'account_id': str(account), 'player_id': roster[str(account)]})
    return {'scope': 'roster', 'record_type': LIVE_CONTEXT, 'tournament_id': data['id'],
            'match_id': str(match_id), 'left_team_id': left, 'right_team_id': right, 'players': bindings}


def read_context(document):
    try:
        return _read_context(document)
    except (TypeError,KeyError,AttributeError) as error:
        raise ValueError('Некорректный контекст текущего турнира HUD.') from error


def _read_context(document):
    """Validate the optional row against the same authenticated tournament."""
    rows = [r for r in document.get('rows', []) if isinstance(r, dict) and r.get('record_type') == LIVE_CONTEXT]
    if not rows:
        return None
    def invalid():
        raise ValueError('Некорректный контекст текущего турнира HUD.')
    if len(rows) != 1 or len(document.get('tournaments', [])) != 1:
        invalid()
    row, tournament = rows[0], document['tournaments'][0]
    if set(row) != {'scope','record_type','tournament_id','match_id','left_team_id','right_team_id','players'}:
        invalid()
    if row['scope'] != 'roster' or row['tournament_id'] != tournament['id'] or not isinstance(row['match_id'], str) or not re.fullmatch(r'[1-9][0-9]{0,19}', row['match_id']):
        invalid()
    teams = {t['id']: t for t in tournament['teams'] if not t.get('archived')}
    left, right = row['left_team_id'], row['right_team_id']
    if not isinstance(left, str) or not isinstance(right, str) or left == right or left not in teams or right not in teams:
        invalid()
    if not isinstance(row['players'], list) or len(row['players']) > 12:
        invalid()
    positions, accounts, heroes = set(), set(), set()
    for p in row['players']:
        if not isinstance(p, dict) or set(p) != {'side','slot','hero_id','account_id','player_id'}:
            invalid()
        side, slot, hero, account = p['side'], p['slot'], p['hero_id'], p['account_id']
        if (type(side) is not int or side not in (2,3) or type(slot) is not int or not 0 <= slot < 6
                or type(hero) is not int or hero <= 0 or not isinstance(account,str)
                or not re.fullmatch(r'[1-9][0-9]{0,9}',account) or int(account) > 0xffffffff
                or (side,slot) in positions or (side,hero) in heroes or account in accounts):
            invalid()
        roster = teams[left if side==2 else right]['players']
        if not any(r.get('id') == p['player_id'] and str(r.get('accountId')) == account and not r.get('archived') for r in roster):
            invalid()
        positions.add((side,slot)); heroes.add((side,hero)); accounts.add(account)
    return row
