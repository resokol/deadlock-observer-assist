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
_EXPORT = re.compile(r'tournament-([1-9][0-9]{0,17})-(players|teams|matches|broadcast)(?:-([1-9][0-9]{0,17})'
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
    if view == 'broadcast':
        return broadcast_table(store, tournament_id) if team_id is None and opponent_id is None else None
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


# One stable, rectangular feed for a graphics workstation. Missing telemetry
# stays empty and every record carries an explicit kind and identity.
BROADCAST_COLUMNS = tuple(dict.fromkeys((
    'record_type', 'section', 'tournament_id', 'tournament', 'rank', 'metric', 'value', 'samples',
    'match_id', 'played_at', 'duration_seconds', 'identity', 'name', 'account_id', 'team_id',
    'team_name', 'hero_id', 'side', 'winner_team', 'winning_side', 'wins', 'losses', 'matches',
    'win_rate', 'result_samples', 'kda', 'kda_samples', 'best_kill_streak_observed',
    'hero_name', 'accuracy', 'headshot_rate', 'kill_participation', 'self_healing',
    *METRICS, *PLAYER_COLUMNS, *TEAM_COLUMNS, *MATCH_COLUMNS,
    *(f'total_{metric}' for metric in METRICS), 'detail_json',
)))


def broadcast_table(store, tournament_id):
    """All confirmed results and derived records in one CSV/JSON row schema."""
    events = {row['id']: row for row in store.tournaments()}
    if tournament_id not in events:
        return None
    event = events[tournament_id]
    leaders, matches, teams = store.history_views(tournament_id=tournament_id)
    from collections import defaultdict
    from observer_assist.tournament_analytics import tournament_analytics
    rows = []

    def add(kind, section, values):
        row = {'record_type': kind, 'section': section, 'tournament_id': tournament_id,
               'tournament': event['name'], **values}
        rows.append(row)

    add('tournament', 'summary', {'name':event['name'], 'matches':len(matches)})
    by_player, by_hero, by_team = defaultdict(list), defaultdict(list), defaultdict(list)
    performances = []
    for match in matches:
        context = {k:match.get(k) for k in MATCH_COLUMNS if k != 'tournament'}
        context['winning_side'] = match['winning_side']
        add('match','results',context)
        for p in match['players']:
            result = {**context, **p, 'team_id':match['amber_team_id' if p['side']==2 else 'sapphire_team_id']}
            known = p['side'] in (2,3) and match['winning_side'] in (2,3)
            result['wins'] = int(p['side']==match['winning_side']) if known else None
            if all(p.get(k) is not None for k in ('kills','deaths','assists')):
                result['kda'] = (p['kills']+p['assists'])/max(1,p['deaths'])
            performances.append(result)
            by_player[p['identity']].append(result)
            if p['hero_id'] is not None:
                by_hero[p['hero_id']].append(result)
            add('match_player','results',result)
        for side in (2,3):
            team_id = match['amber_team_id' if side==2 else 'sapphire_team_id']
            group = [p for p in match['players'] if p['side']==side]
            if not team_id or not group:
                continue
            result = {**context,'team_id':team_id,'team_name':group[0]['team_name'],'side':side}
            for metric in METRICS:
                values=[p[metric] for p in group]
                result[metric]=sum(values) if all(v is not None for v in values) else None
            by_team[team_id].append(result)
            add('match_team','results',result)

    def totals(group):
        return {f'total_{metric}':sum(values) if (values:=[r[metric] for r in group if r.get(metric) is not None]) else None
                for metric in METRICS if metric != 'souls_per_minute'}

    for row in leaders:
        add('player','aggregate',{**row,**totals(by_player[row['identity']])})
    for row in sorted(teams,key=lambda r:(-r['wins'],-(r['win_rate'] or 0),r['name'])):
        add('team','standings',{**row,**totals(by_team[row['team_id']]),'rank':1+sum(t['wins']>row['wins'] for t in teams)})
    for hero, group in sorted(by_hero.items(),key=lambda item:str(item[0])):
        known=[p['wins'] for p in group if p['wins'] is not None]
        values={**totals(group),'hero_id':hero,'matches':len(group),'wins':sum(known),'result_samples':len(known),
                'win_rate':100*sum(known)/len(known) if known else None}
        for metric in METRICS:
            observed=[p[metric] for p in group if p[metric] is not None]
            values[f'avg_{metric}']=sum(observed)/len(observed) if observed else None
            values[f'{metric}_samples']=len(observed)
        add('hero','aggregate',values)
    for metric in (*METRICS,'kda'):
        records=sorted((p for p in performances if p.get(metric) is not None),key=lambda p:(-p[metric],p['match_id'],p['identity']))
        for rank, p in enumerate(records,1):
            add('match_record','best_performance',{**p,'metric':metric,'rank':rank,'value':p[metric],'samples':len(records)})
        field='kda' if metric=='kda' else f'avg_{metric}'
        ranked=sorted((p for p in leaders if p.get(field) is not None), key=lambda p:(-p[field],p['identity']))
        for rank,p in enumerate(ranked,1):
            add('leader','player_average',{**p,'metric':metric,'rank':rank,'value':p[field],
                                           'samples':p.get(f'{metric}_samples')})
    timed=[m for m in matches if m.get('duration_seconds')]
    for metric, ordered in [('shortest_match',sorted(timed,key=lambda m:m['duration_seconds'])),
                            ('longest_match',sorted(timed,key=lambda m:-m['duration_seconds']))]:
        for rank, m in enumerate(ordered,1):
            add('match_record','duration',{**{k:m[k] for k in MATCH_COLUMNS},'metric':metric,
                                           'rank':rank,'value':m['duration_seconds'],'samples':len(timed)})

    # Gold includes richer per-player and build/laning/objective data, including
    # peak observed streaks. Its local-correction projection excludes deleted
    # results. Do not infer a streak from total kills or a current match.
    for gold in store.tournament_analytics_data(tournament_id):
        confirmed={str(m['match_id']) for m in matches}
        gold={**gold,'matches':[m for m in gold['matches'] if str(m['id']) in confirmed]}
        report=tournament_analytics(gold)
        people={p['id']:p for team in gold['teams'] for p in team['players']}
        team_names={t['id']:t['name'] for t in gold['teams']}
        extras=defaultdict(list)
        for match in gold['matches']:
            for p in match['players']:
                person=people[p['playerId']]
                team_id=match['left' if p['side']==2 else 'right']
                context={'identity':p['playerId'],'name':p.get('localName') or person.get('displayName') or person['name'],
                         'hero_id':p.get('hero'),'team_id':team_id,'team_name':team_names[team_id],
                         'match_id':match['id'],'side':p['side'],'account_id':person.get('accountId')}
                fields={'hero_name':p.get('heroName'),'accuracy':p.get('accuracy'),
                        'headshot_rate':p.get('headshotRate'),'kill_participation':p.get('killParticipation'),
                        'self_healing':p.get('selfHealing'),'best_kill_streak_observed':p.get('bestKillStreakObserved')}
                add('gold_match_player','details',{**context,**fields,'detail_json':p})
                for metric,value in fields.items():
                    if type(value) in (int,float) and value>=0:
                        extras[metric].append({**context,metric:value,'value':value})
            if match.get('teamMetrics'):
                add('gold_match','objectives',{'match_id':match['id'],'detail_json':match['teamMetrics']})
        for metric,records in extras.items():
            for rank,p in enumerate(sorted(records,key=lambda p:(-p['value'],p['match_id'])),1):
                add('match_record','best_performance',{**p,'metric':metric,'rank':rank,'samples':len(records)})
        for section in ('teams','players','heroes','playerHeroes','builds','lanes','objectives'):
            for rank,p in enumerate(report[section],1):
                # Schema remains stable; the original confirmed detail is
                # available in the same row as machine-readable JSON text.
                add('analytics',section,{'rank':rank,'identity':p.get('id',p.get('playerId')),
                    'name':p.get('name'),'team_id':p.get('teamId'),'team_name':p.get('teamName'),
                    'hero_id':p.get('hero'),'matches':p.get('matches',p.get('picks')),
                    'wins':p.get('wins'),'win_rate':100*p['winRate'] if p.get('winRate') is not None else None,
                    'detail_json':p})
    return BROADCAST_COLUMNS, [[global_cell(row.get(key)) for key in BROADCAST_COLUMNS] for row in rows]
