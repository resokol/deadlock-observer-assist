"""Stable table schemas for LAN tournament feeds and local exports."""

import json
import re

from .history import METRICS
from .hero_names import panorama_hero_id
from .table_layout import global_cell


PLAYER_COLUMNS = ('identity', 'account_id', 'name', 'team_names', 'matches', 'wins', 'result_samples', 'win_rate',
                  'nicknames', 'kda_samples', 'kda', 'kda_text', 'dps_samples','avg_dps','max_dps','max_dps_match_id',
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


GRAPHICS_SECTIONS = {
    'popular_heroes':'Популярные герои', 'winrate_leaders':'Лидеры по винрейту',
    'mvp':'MVP последнего матча', 'last_match':'Итоги последнего матча',
    'live_players':'Текущие игроки', 'records':'Рекорды', 'standings':'Турнирная таблица', 'series':'Серии и техвины',
    'matches':'Матчи турнира', 'teamresults':'Результаты команд', 'players':'Статистика игроков',
    'teams':'Статистика команд', 'heroes':'Статистика героев',
}
DEFAULT_GRAPHICS_SECTIONS = ('popular_heroes','winrate_leaders','mvp','last_match')


def graphics_document(store, identifier, sections=DEFAULT_GRAPHICS_SECTIONS, live=None):
    """Four on-air graphics based on one tournament and one completed match."""
    from .export_profiles import profile_rows
    from .report_exports import report_id, report_table
    key = re.fullmatch(r'graphics-([1-9][0-9]{0,17})', identifier)
    if store is None or not key:
        return None
    tid = int(key[1])
    with store._lock:
        tournament = next((t for t in store.tournaments() if t['id'] == tid), None)
        if tournament is None:
            return None
        data={'tournament_id':tid, 'tournament':tournament['name']}
        selected=set(sections)
        if 'live_players' in selected:
            data['live_players']=[]
            if live and live.match_id and store.matches(match_id=live.match_id,tournament_id=tid,include_incomplete=True):
                data['live_players']=profile_rows(*(live.graphics_players or live.profiles['match-live-rates']))
        if selected.intersection(('popular_heroes','winrate_leaders','heroes')):
            heroes=profile_rows(*report_table(store, report_id(tid,'heroes')))
            if 'heroes' in selected:
                data['heroes']=heroes
            if 'popular_heroes' in selected:
                data['popular_heroes']=sorted(heroes,key=lambda h:(-h['picks'],str(h['hero_id'])))[:5]
            if 'winrate_leaders' in selected:
                rated=(h for h in heroes if h['result_samples'])
                data['winrate_leaders']=sorted(rated,key=lambda h:(-h['wins']/h['result_samples'],
                                               -h['result_samples'],str(h['hero_id'])))[:5]
        if selected.intersection(('last_match','mvp')):
            match=store.latest_completed_match(tid)
            def rows(view):
                return profile_rows(*compact_final_match_table(store,match['match_id'],view,stable=True))
            if 'last_match' in selected:
                data['last_match']=({'match_id':match['match_id'],'players':rows('players'),'teams':rows('teams')}
                                    if match else None)
            if 'mvp' in selected:
                data['mvp']=next(iter(rows('mvp')),None) if match else None
        for key in ('records','standings','series','matches','teamresults','players','teams'):
            if key in selected:
                data[key]=profile_rows(*report_table(store,report_id(tid,key)))
        return data


def tournament_table(store, identifier):
    if store is None:
        return None
    if identifier.startswith('report-'):
        from .report_exports import report_table
        return report_table(store,identifier)
    latest = re.fullmatch(r'match-latest-final-(players|mvp)(?:-([1-9][0-9]{0,17}))?', identifier)
    if latest:
        match = store.latest_completed_match(int(latest[2]) if latest[2] else None)
        if match:
            table = compact_final_match_table(store, match['match_id'], latest[1], stable=True)
            if table is not None:
                return table
        return final_columns(latest[1]), []
    pending = re.fullmatch(r'id-([1-9][0-9]{0,19})-final-(players|teams)',identifier)
    if pending:
        return compact_final_match_table(store,pending[1],pending[2],stable=True) or (final_columns(pending[2]),[])
    if re.fullmatch(r'hud-[1-9][0-9]{0,8}-live-players',identifier):
        from .export_profiles import DEFAULT_PROFILE
        return DEFAULT_PROFILE._headers(), []
    slot = re.fullmatch(r'hud-([1-9][0-9]{0,8})-final-(players|teams)',identifier)
    if slot:
        ident=store.broadcast_source_match_id(int(slot[1]))
        table=compact_final_match_table(store,ident,slot[2],stable=True) if ident else None
        return table if table is not None and store.broadcast_source_match_id(int(slot[1]))==ident else (final_columns(slot[2]),[])
    permanent = re.fullmatch(r'match-current-final-(players|teams)', identifier)
    if permanent:
        view = permanent[1]
        match_id = store.broadcast_match_id()
        table = compact_final_match_table(store, match_id, view, stable=True) if match_id else None
        # A newly confirmed live match may arrive during an export request.
        if table is not None and store.broadcast_match_id() == match_id:
            return table
        return final_columns(view), []
    compact = re.fullmatch(r'match-([0-9]{1,20})-final-(players|teams)', identifier)
    if compact:
        return compact_final_match_table(store, *compact.groups())
    if re.fullmatch(r'match-[0-9]{1,20}-final',identifier):
        return final_match_table(store,identifier.split('-')[1])
    if identifier=='season-all':
        return season_table(store,None)
    if re.fullmatch(r'season-(?:[0-9a-f]{2}){1,256}|season-unnamed',identifier):
        try: season='' if identifier=='season-unnamed' else bytes.fromhex(identifier[7:]).decode('utf-8')
        except (UnicodeError,ValueError): return None
        return season_table(store,season)
    match = _EXPORT.fullmatch(identifier)
    if match is None:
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
    'record_type', 'section', 'tournament_id', 'tournament', 'season', 'rank', 'metric', 'value', 'samples',
    'match_id', 'played_at', 'duration_seconds', 'identity', 'name', 'account_id', 'team_id',
    'team_name', 'hero_id', 'side', 'winner_team', 'winning_side', 'wins', 'losses', 'matches',
    'win_rate', 'result_samples', 'kda_ratio', 'kda_text', 'kda', 'kda_samples', 'best_kill_streak_observed',
    'hero_name', 'accuracy', 'headshot_rate', 'kill_participation', 'self_healing','dps',
    *METRICS, *PLAYER_COLUMNS, *TEAM_COLUMNS, *MATCH_COLUMNS,
    *(f'total_{metric}' for metric in METRICS), 'detail_json',
)))


def format_values(values):
    values=dict(values)
    # Preserve the numerical KDA ratio for existing graphics templates,
    # and provide an unambiguous integer K/D/A display field separately.
    if values.get('kda') is not None:
        values['kda_ratio']=round(values['kda'],2)
        values['kda']=values['kda_ratio']
    counts=[values.get(k) for k in ('kills','deaths','assists')]
    if not all(v is not None for v in counts):
        counts=[values.get('total_'+k) for k in ('kills','deaths','assists')]
    if all(type(v) in (int,float) and v>=0 and int(v)==v for v in counts):
        values['kda_text']='/'.join(str(int(v)) for v in counts)
    for key,value in list(values.items()):
        if type(value) is float:
            values[key]=int(value) if value.is_integer() else round(value,2)
    return values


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
        values=format_values(values)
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
            if p.get('hero_damage') is not None and match.get('duration_seconds') and match['duration_seconds']>0:
                result['dps']=p['hero_damage']/match['duration_seconds']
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
    for metric in (*METRICS,'dps','kda'):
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


def season_export_id(season):
    return 'season-all' if season is None else ('season-'+season.encode('utf-8').hex() if season else 'season-unnamed')


def _output(rows):
    return BROADCAST_COLUMNS, [[global_cell(row.get(key)) for key in BROADCAST_COLUMNS] for row in map(format_values,rows)]


def _match_context(match):
    return {**{k:match.get(k) for k in MATCH_COLUMNS},
            'season':match['season'], 'tournament_id':match['tournament_id'],
            'winning_side':match['winning_side']}


def _player_rows(match):
    context=_match_context(match)
    for p in match['players']:
        team_id=match['amber_team_id' if p['side']==2 else 'sapphire_team_id']
        result={**context,**p,'team_id':team_id}
        if match['winning_side'] in (2,3):
            result['wins']=int(p['side']==match['winning_side'])
        if all(p.get(k) is not None for k in ('kills','deaths','assists')):
            result['kda']=(p['kills']+p['assists'])/max(1,p['deaths'])
        if p.get('hero_damage') is not None and match.get('duration_seconds') and match['duration_seconds']>0:
            result['dps']=p['hero_damage']/match['duration_seconds']
        yield result


def _totals(group):
    return {f'total_{k}':sum(values) if (values:=[p[k] for p in group if p.get(k) is not None]) else None
            for k in METRICS if k!='souls_per_minute'}


def _rich_rows(store, match_ids):
    """Only previously confirmed exact match/account/side/hero Gold extras."""
    from .history import _account
    allowed=('heroName','accuracy','headshotRate','killParticipation','selfHealing',
             'bestKillStreakObserved','ownedItems','purchaseHistory','lane','loadout')
    merged={}
    archives = store.final_matches(next(iter(match_ids))) if len(match_ids)==1 else store.final_matches()
    for archive in archives:
        mid=archive['matchId']
        if mid not in match_ids:
            continue
        for team in archive['snapshot'].get('teams',[]):
            if team.get('side') not in (2,3):
                continue
            for p in team.get('players',[]):
                if not isinstance(p,dict) or not _account(p) or p.get('heroId') is None:
                    continue
                key=(mid,_account(p),team['side'],str(p['heroId']))
                merged.setdefault(key,{}).update({k:p[k] for k in allowed if p.get(k) is not None})
    # The live final-result feed should not project every historical match.
    if len(match_ids)==1:
        match=next(iter(store.matches(match_id=next(iter(match_ids)))),None)
        projections=(store.tournament_analytics_data(match['tournament_id'],match_ids=match_ids)
                     if match and match['tournament_id'] is not None else [])
    else:
        projections=store.tournament_analytics_data(match_ids=match_ids)
    for gold in projections:
        people={p['id']:p for team in gold['teams'] for p in team['players']}
        for match in gold['matches']:
            if str(match['id']) not in match_ids:
                continue
            for p in match['players']:
                person=people.get(p['playerId'],{})
                if person.get('accountId'):
                    key=(str(match['id']),str(person['accountId']),p['side'],str(p.get('hero')))
                    merged.setdefault(key,{}).update({k:p[k] for k in allowed if p.get(k) is not None})
    yield from merged.items()


def final_match_table(store, match_id):
    match=next(iter(store.matches(match_id=match_id)),None)
    if match is None:
        return None
    context=_match_context(match)
    rows=[{'record_type':'match','section':'results',**context}]
    rich=dict(_rich_rows(store,{match_id}))
    for p in _player_rows(match):
        extra=rich.get((match_id,str(p['account_id']),p['side'],str(p['hero_id'])),{})
        fields={key:extra.get(source) for key,source in (
            ('hero_name','heroName'),('accuracy','accuracy'),('headshot_rate','headshotRate'),
            ('kill_participation','killParticipation'),('self_healing','selfHealing'),
            ('best_kill_streak_observed','bestKillStreakObserved'))}
        rows.append({'record_type':'match_player','section':'results',**p,**fields,'detail_json':extra or None})
    for side in (2,3):
        group=[p for p in match['players'] if p['side']==side]
        if not group:
            continue
        prefix='amber' if side==2 else 'sapphire'
        row={**context,'record_type':'match_team','section':'results','side':side,
             'team_id':match[prefix+'_team_id'],'team_name':match[prefix+'_team'],
             'wins':int(match['winning_side']==side) if match['winning_side'] in (2,3) else None}
        for k in METRICS:
            row[k]=sum(p[k] for p in group) if all(p.get(k) is not None for p in group) else None
        rows.append(row)
    return _output(rows)



def live_rates_table(slots, clock, *, graphics=False):
    from observer_assist.match_analytics import player_rates
    columns=('team_name','name','hero','kills','deaths','assists','souls','souls_per_minute',
             'damage_per_minute','healing','objective_damage')
    if graphics:
        columns += ('hero_id', 'hero_damage', 'build_item_ids')
    rows=[]
    for side,slot,p in sorted(slots,key=lambda r:(r[0],r[1])):
        rates=player_rates(p,clock)
        values=('Amber' if side==2 else 'Sapphire',p.get('name'),p.get('hero') or p.get('heroId'),
                p.get('kills'),p.get('deaths'),p.get('assists'),p.get('souls'),p.get('soulsPerMinute',rates['soulsPerMinute']),
                p.get('damagePerMinute',rates['damagePerMinute']),p.get('healing',p.get('heroHealing')),p.get('objectiveDamage'))
        if graphics:
            hero_id = p.get('heroId')
            if hero_id is None:
                hero_id = panorama_hero_id(p.get('heroName') or p.get('hero'))
            items = p.get('ownedItemIds', p.get('ownedItems'))
            values += (hero_id, p.get('heroDamage'), items)
        rows.append(tuple(global_cell(v) for v in values))
    return columns,tuple(rows)


def final_columns(view):
    shared = ('match_id','tournament','duration_seconds','winner_team','team_name','side','won')
    blood=('first_blood_player','first_blood_side','first_blood_seconds')
    series=('series_team_a','series_score_a','series_team_b','series_score_b','best_of','series_winner')
    if view == 'teams':
        return (*shared,'players',*METRICS,*blood,*series)
    return (*shared,'name','account_id','hero_id','hero_name',*METRICS,
            'accuracy_pct','headshot_rate_pct','kill_participation_pct','self_healing','best_kill_streak_observed','build_item_ids',*blood,*series,*(f'item_{i}' for i in range(1,13)),'team_total_souls')


def compact_final_match_table(store, match_id, view, *, stable=False):
    """Broadcast-ready rectangular views, without the legacy mixed-row union.

    Only confirmed finals are eligible. Unknown values stay empty, and fields
    absent for every row are omitted. IDs remain strings for exact precision.
    """
    from math import isfinite
    match = next(iter(store.matches(match_id=match_id)), None)
    if match is None:
        return None
    ctx = {'match_id': match_id, 'tournament': match.get('tournament'),
           'duration_seconds': match.get('duration_seconds'),
           'winner_team': match.get('winner_team') or {2:'Amber',3:'Sapphire'}.get(match['winning_side'])}
    ctx.update({k:match.get(k) for k in ('first_blood_player','first_blood_side','first_blood_seconds')})
    if match.get('tournament_id'):
        tid=match['tournament_id']
        series=next((r for r in store.tournament_series(tid) if match_id in r['match_ids']),None)
        if series:
            names={t['id']:t['name'] for t in store.team_statuses(tid)}
            ctx.update(series_team_a=names.get(series['team_a_id']),series_team_b=names.get(series['team_b_id']),
                       series_score_a=series['score_a'],series_score_b=series['score_b'],best_of=series['best_of'],
                       series_winner=names.get(series['winner_team_id']))
    rich = dict(_rich_rows(store, {match_id})) if view != 'teams' else {}
    rows = []
    def present(value):
        if type(value) is float:
            return round(value) if isfinite(value) else ''
        return global_cell(value)
    def percent(value):
        # Source rates are fractions, not whole percent values.
        return round(value*100) if type(value) in (int,float) and isfinite(value) and 0<=value<=1 else None
    for side in (2, 3):
        prefix = 'amber' if side == 2 else 'sapphire'
        group = [p for p in match['players'] if p['side'] == side]
        if not group:
            continue
        team = {'team_name': match.get(prefix+'_team') or prefix.title(), 'side': side,
                'won': int(match['winning_side']==side) if match['winning_side'] in (2,3) else None}
        if len(group)==6 and all(p.get('souls') is not None for p in group):
            team['team_total_souls']=sum(p['souls'] for p in group)
        if view == 'teams':
            totals = {key: sum(p[key] for p in group) if all(p.get(key) is not None for p in group) else None
                      for key in METRICS}
            rows.append({**ctx, **team, 'players': len(group), **totals})
        else:
            for p in group:
                extra = rich.get((match_id,str(p['account_id']),side,str(p['hero_id'])),{})
                items=json.loads(p['broadcast_build']) if p.get('broadcast_build') else extra.get('ownedItems')
                rows.append({**ctx, **team, 'name': p['name'], 'account_id': p['account_id'],
                             'hero_id': p['hero_id'], 'hero_name': extra.get('heroName') or p.get('hero_name'),
                             'build_item_ids':json.dumps(items) if isinstance(items,list) else None,
                             **({f'item_{i}':item for i,item in enumerate(items[:12],1)} if isinstance(items,list) else {}),
                             **{k:p.get(k) for k in METRICS},
                             'accuracy_pct':percent(extra.get('accuracy')),
                             'headshot_rate_pct':percent(extra.get('headshotRate')),
                             'kill_participation_pct':percent(extra.get('killParticipation')),
                             'self_healing':extra.get('selfHealing'),
                             'best_kill_streak_observed':extra.get('bestKillStreakObserved')})
    if view=='mvp':
        from .stat_manager import MatchState
        state=MatchState()
        state.winner=match['winning_side']
        state.final=True
        for row in rows:
            side=row['side']
            slots=state.players.setdefault(side,{})
            slots[len(slots)]={**row,'heroDamage':row['hero_damage'],'objectiveDamage':row['objective_damage']}
        choice=state.mvp() if state.winner else None
        rows=[choice[1]] if choice else []
    columns = final_columns(view) if stable else tuple(k for k in dict.fromkeys(k for row in rows for k in row)
                    if any(row.get(k) is not None and row.get(k) != '' for row in rows))
    return columns, [[present(row.get(k)) for k in columns] for row in rows]

def season_table(store, season):
    """One season-wide final-only feed: totals, top 12 per category and Alt+7 records."""
    from collections import defaultdict
    from observer_assist.tournament_analytics import tournament_analytics
    filters={} if season is None else {'season':season}
    leaders,matches,teams=store.history_views(**filters)
    if season is not None and not matches:
        return None
    ctx={'season':season if season is not None else 'All seasons'}
    rows=[{'record_type':'season','section':'summary',**ctx,'matches':len(matches)}]
    groups=defaultdict(list)
    performances=[]
    rich=dict(_rich_rows(store,{m['match_id'] for m in matches}))
    # Cross-tournament identity is the DSM account, not a tournament roster UUID.
    # Preserve historical team on each performance, and individual team membership
    # for the Alt+7 analytics engine.
    at_teams={}
    at_matches=[]
    for match in matches:
        group=list(_player_rows(match))
        historical={}
        for side in (2,3):
            prefix='amber' if side==2 else 'sapphire'
            team_id=str(match[prefix+'_team_id']) if match[prefix+'_team_id'] is not None else f"{match['match_id']}:{side}"
            historical[side]=team_id
            at_teams.setdefault(team_id,{'id':team_id,'name':match[prefix+'_team'] or prefix.title(),'players':{}})
        at_players=[]
        team_kills={side:sum(p['kills'] for p in group if p['side']==side)
                    for side in (2,3) if len([p for p in group if p['side']==side])==6 and
                    all(p['kills'] is not None for p in group if p['side']==side)}
        for p in group:
            extra=rich.get((match['match_id'],str(p['account_id']),p['side'],str(p['hero_id'])),{})
            p.update({key:extra[source] for key,source in (
                ('hero_name','heroName'),('accuracy','accuracy'),('headshot_rate','headshotRate'),
                ('self_healing','selfHealing'),('best_kill_streak_observed','bestKillStreakObserved'))
                if extra.get(source) is not None})
            total=team_kills.get(p['side'])
            if total and p['kills'] is not None and p['assists'] is not None and p['kills']+p['assists']<=total:
                p['kill_participation']=100*(p['kills']+p['assists'])/total
            groups[p['identity']].append(p);performances.append(p)
            team=at_teams[historical[p['side']]]
            team['players'][p['identity']]={'id':p['identity'],'name':p['name'],'accountId':p['account_id']}
            hero=p['hero_id']
            at_players.append({**extra,'playerId':p['identity'],'side':p['side'],'hero':int(hero) if hero and hero.isdecimal() else hero,
                               'kills':p['kills'],'deaths':p['deaths'],'assists':p['assists'],'souls':p['souls'],
                               'heroDamage':p['hero_damage'],'heroHealing':p['healing'],'objectiveDamage':p['objective_damage'],
                               'soulsPerMinute':p['souls_per_minute']})
        if match['winning_side'] in (2,3):
            at_matches.append({'id':match['match_id'],'left':historical[2],'right':historical[3],
                'winner':match['winning_side'],'durationSeconds':match['duration_seconds'],'recordedAt':match['played_at'],
                'players':at_players,'localCorrection':True})
    enriched=[{**p,**_totals(groups[p['identity']])} for p in leaders]
    ordered=sorted(enriched,key=lambda p:(-p['wins'],-(p['win_rate'] or 0),-(p['kda'] or 0),p['identity']))
    for rank,p in enumerate(ordered[:12],1):
        rows.append({'record_type':'player','section':'top_12',**ctx,**p,'rank':rank})
    # Preserve the existing top-12 view, but allow a graphics station to
    # retrieve every qualifying player (not just those on the leaderboard).
    for rank,p in enumerate(ordered,1):
        rows.append({'record_type':'player','section':'aggregate',**ctx,**p,'rank':rank})
    for field in (*METRICS,'dps','kda'):
        for mode,key in [('average','kda' if field=='kda' else 'avg_'+field),
                         ('total','total_'+field)]:
            ranked=sorted((p for p in enriched if p.get(key) is not None),key=lambda p:(-p[key],p['identity']))
            for rank,p in enumerate(ranked[:12],1):
                rows.append({'record_type':'leader','section':mode,**ctx,**p,'rank':rank,'metric':field,'value':p[key]})
    for p in sorted(teams,key=lambda r:(-r['wins'],-(r['win_rate'] or 0),r['name'])):
        rows.append({'record_type':'team','section':'standings',**ctx,**p})
    for metric in (*METRICS,'dps','kda','best_kill_streak_observed','accuracy','headshot_rate','kill_participation','self_healing'):
        ranked=sorted((p for p in performances if p.get(metric) is not None),key=lambda p:(-p[metric],p['match_id'],p['identity']))
        if ranked:
            rows.append({'record_type':'match_record','section':'records',**ctx,**ranked[0],'rank':1,'metric':metric,
                         'value':ranked[0][metric],'samples':len(ranked)})
    timed=[m for m in matches if m['duration_seconds']]
    for metric,ordered_matches in [('shortest_match',sorted(timed,key=lambda m:m['duration_seconds'])),
                                    ('longest_match',sorted(timed,key=lambda m:-m['duration_seconds']))]:
        if ordered_matches:
            m=ordered_matches[0]
            rows.append({'record_type':'match_record','section':'records',**ctx,**_match_context(m),'rank':1,
                         'metric':metric,'value':m['duration_seconds'],'samples':len(timed)})
    report=tournament_analytics({'id':season_export_id(season),'name':ctx['season'],'matches':at_matches,'aggregateKda':True,
                                 'teams':[{**team,'players':list(team['players'].values())} for team in at_teams.values()]})
    for section in ('heroes','playerHeroes','builds','objectives','lanes'):
        for rank,p in enumerate(report[section][:12],1):
            rows.append({'record_type':'analytics','section':section,**ctx,'rank':rank,
                         'identity':p.get('id',p.get('playerId')),'name':p.get('name'),
                         'team_name':p.get('teamName'),'hero_id':p.get('hero'),'hero_name':p.get('heroName'),
                         'matches':p.get('matches',p.get('picks')),'wins':p.get('wins'),
                         'value':p.get('value'),'samples':p.get('n',p.get('samples')),
                         'win_rate':100*p['winRate'] if p.get('winRate') is not None else None,
                         'detail_json':p})
    # Exact Alt+7 leader measures (includes kill participation). Values are in
    # the same units as the overlay; percentages are explicitly ×100.
    for metric,ranked in report['leaders'].items():
        for rank,p in enumerate(ranked[:12],1):
            rows.append({'record_type':'analytics','section':'leaders',**ctx,'rank':rank,
                         'metric':metric,'identity':p['id'],'name':p['name'],'team_name':p['teamName'],
                         'hero_id':p.get('hero'),'hero_name':p.get('heroName'),'matches':p['matches'],
                         'value':p['value']*(100 if metric in ('winRate','killParticipation') else 1),
                         'samples':p['n'],'detail_json':p})
    return _output(rows)
