"""Use the authoritative HUD calendar for new tournament report bindings."""
from collections import Counter, defaultdict

from observer_assist.broadcast_competition import link_bound_map, resolve_series, standings, swiss_standings



def _stage_names(series,groups):
    primary=('Группа '+groups[series['group']] if series.get('group') in groups else
             'Swiss' if series.get('swissRound') else 'Плей-офф' if series.get('bracket') else series.get('label') or '')
    names={primary,series.get('label') or ''}
    if series.get('swissRound'):
        names.add(f"Swiss · Раунд {series['swissRound']}")
    return primary,names


def calendar_data(store, tid):
    """Project final DSM results into their exact HUD bindings, without editing Gold."""
    with store._lock:
        tournament = store.hud_tournament_data(tid)
        plan = (tournament or {}).get('competition') or {}
        pending = set(plan.get('bindings', {}))
        for series in plan.get('series', []):
            pending.difference_update(series['matches'])
        if not pending:
            return tournament
        mapping = dict(store._db.execute(
            'SELECT local_id,source_id FROM hud_gold_teams WHERE tournament_id=?', (tournament['id'],)))
        where, values = store._filter(tournament_id=tid, match_ids=pending, require_assigned=True)
        rows = store._db.execute(
            'SELECT m.match_id,tm.amber_team_id,tm.sapphire_team_id,m.winning_side '
            'FROM matches m JOIN tournament_matches tm USING(match_id) WHERE ' + where +
            ' ORDER BY m.first_observed, m.match_id', values)
        confirmed = {m['id']: m for m in tournament['matches']}
        for mid, amber, sapphire, side in rows:
            match = confirmed.get(mid)
            if match:
                link_bound_map(tournament, mid, match['left'], match['right'], match['winner'])
            else:
                link_bound_map(tournament, mid, mapping.get(amber), mapping.get(sapphire), side, team_only=True)
        return tournament


def calendar_stages(store,tid):
    """Expose the HUD's planned stages even before their first completed map."""
    tournament=calendar_data(store,tid)
    plan=(tournament or {}).get('competition') or {}
    groups={g['id']:g['name'] for g in plan.get('groups',[])}
    stages=defaultdict(set)
    for group in groups.values():stages['Группа '+group]
    if plan.get('swiss'):stages['Swiss']
    for s in plan.get('series',[]):
        _,names=_stage_names(s,groups)
        for name in names-{''}:
            stages[name].update(str(mid) for mid in s.get('matches',[]))
    return dict(stages)


def calendar_scoped_matches(store,tid,season=None,**filters):
    if season is None:return store.matches(tournament_id=tid,**filters)
    ids=calendar_stages(store,tid).get(season,set())
    if not ids:return store.matches(tournament_id=tid,season=season,**filters)
    # A named calendar phase can contain several rounds; exact map bindings
    # supplement the stored stage labels without guessing from names/dates.
    return [m for m in store.matches(tournament_id=tid,**filters)
            if m['season']==season or m['match_id'] in ids]


def calendar_report(store,tid,season,selected):
    tournament=calendar_data(store,tid)
    if not tournament or not (plan:=tournament.get('competition')) or not plan.get('series'):
        return None
    mapping={row['source_id']:row['local_id'] for row in store._db.execute(
        'SELECT source_id,local_id FROM hud_gold_teams WHERE tournament_id=?',(tournament['id'],))}
    names={t['id']:t['name'] for t in tournament['teams']}
    groups={g['id']:g['name'] for g in plan.get('groups',[])}
    series=[]
    results=defaultdict(Counter)
    for s in resolve_series(tournament):
        a,b=s['teams']
        stage,names_for_stage=_stage_names(s,groups)
        if season is not None and season not in names_for_stage:continue
        if selected is not None and not selected.intersection((mapping.get(a),mapping.get(b))):continue
        if s['status'] in ('cancelled','bye'):continue
        series.append({'series_id':s['id'],'title':s['label'],'season':stage,'team_a':names.get(a),'team_b':names.get(b),
                       'best_of':s['bestOf'],'score_a':s['total'][0],'score_b':s['total'][1],'status':s['status'],
                       'winner_team':names.get(s['winner']),'match_ids':' / '.join(s['matches'])})
        for ident in (a,b):
            if ident is None or selected is not None and mapping.get(ident) not in selected:continue
            r=results[ident]
            if s['status']=='finished':
                r['played']+=1
                if s['winner'] is None:r['draws']+=1
                elif s['winner']==ident:r['wins']+=1
                else:r['losses']+=1
    rows=[]
    for id,count in results.items():
        rows.append({'team_id':mapping.get(id),'team_name':names[id],'stage':season,
                     'played_matches':0,'wins':0,'losses':0,'technical_wins':0,'technical_losses':0,
                     'series_wins':count['wins'],'series_losses':count['losses'],'series_draws':count['draws'],
                     'stage_outcome':None,'result_status':'confirmed' if count['played'] else 'no_result'})
    maps=defaultdict(Counter)
    for match in calendar_scoped_matches(store,tid,season):
        if match['winning_side'] not in (2,3):continue
        for side,key in [(2,'amber_team_id'),(3,'sapphire_team_id')]:
            if match[key] is not None:
                maps[match[key]]['wins' if side==match['winning_side'] else 'losses']+=1
    for r in rows:
        count=maps[r['team_id']];r.update(wins=count['wins'],losses=count['losses'],played_matches=sum(count.values()))
    rows.sort(key=lambda r:(-r['series_wins'],r['series_losses'],r['team_name'].casefold()))
    table=[]
    if groups:
        for group in plan['groups']:
            if season is not None and season not in (group['name'],'Группа '+group['name']):continue
            for i,row in enumerate(standings(tournament,group),1):
                if selected is not None and mapping.get(row['teamId']) not in selected:continue
                table.append([i,row['name'],row['played'],row['wins'],row['losses'],row['points'],row['draws'],group['name']])
    elif plan.get('swiss') and season in (None,'Swiss'):
        win,loss=store.tournament_scoring(tid)
        for i,row in enumerate(swiss_standings(tournament),1):
            if selected is not None and mapping.get(row['teamId']) not in selected:continue
            w,l=row['wins'],row['losses']
            table.append([i,row['name'],w+l,w,l,w*win+l*loss,0,'Swiss'])
    else:
        win,loss=store.tournament_scoring(tid);draw=plan.get('drawPoints',1)
        ordered=sorted(rows,key=lambda r:(-(r['series_wins']*win+r['series_losses']*loss+r['series_draws']*draw),-r['series_wins'],r['team_name'].casefold()))
        for i,r in enumerate(ordered,1):
            w,l,d=[r[k] for k in ('series_wins','series_losses','series_draws')]
            table.append([i,r['team_name'],w+l+d,w,l,w*win+l*loss+d*draw,d,''])
    return series,rows,table
