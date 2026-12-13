"""Purpose-specific tournament tables. Legacy mixed exports remain compatible."""
from collections import Counter, defaultdict
from datetime import date,datetime
from dataclasses import dataclass
from math import isfinite
import re
from observer_assist.dsm_overlay_history import lan_history_id,parse_lan_history_selection
from .history import METRICS
from .hero_names import hero_display_name
from .export_profiles import export_side
from .table_layout import global_cell

ARCHIVE_KINDS=('matches','teamresults','players','teams','heroes','records','series','standings')
REPORT_KINDS=(*ARCHIVE_KINDS,'performances','popular','winrate','mvp')
TEAM_RESULT_FIELDS=('team_name','stage','played_matches','wins','losses','technical_wins','technical_losses',
                    'series_wins','series_losses','stage_outcome','result_status','team_id')
MATCH_FIELDS=('match_id','played_at','season','amber_team','sapphire_team','winner_team','winning_side','duration_seconds','first_blood_player','first_blood_side','first_blood_seconds')
AVERAGES=tuple('avg_'+m for m in METRICS)
TOTALS=tuple('total_'+m for m in METRICS if m!='souls_per_minute')
PLAYER_FIELDS=('identity','account_id','name','team_names','matches','wins','result_samples','win_rate','kda_x100','avg_dps',*TOTALS,*AVERAGES)
TEAM_FIELDS=('team_id','name','matches','wins','losses','result_samples','win_rate',*TOTALS,*AVERAGES)
HERO_FIELDS=('hero_id','picks','wins','result_samples','win_rate','avg_dps',*AVERAGES,'hero_name')
RECORD_FIELDS=('metric','value','match_id','identity','name','team_name','hero_id','samples')
PERFORMANCE_FIELDS=('match_id','season','identity','account_id','name','team_name','hero_id','hero_name','won','kda','dps',*METRICS)
SERIES_FIELDS=('series_id','title','season','team_a','team_b','best_of','score_a','score_b','status','winner_team','match_ids')


def report_id(tid,kind,*,season=None,day=None,qualified=False,advanced_stage=None,team_ids=(),player_ids=()):
    if kind not in REPORT_KINDS:
        raise ValueError('Unknown report.')
    base=lan_history_id(tid,season=season,day=day,qualified=qualified,advanced_stage=advanced_stage).replace(f'dsm-overlay-{tid}-',f'report-{tid}-{kind}-',1)
    teams=sorted(set(team_ids)); players=sorted(set(player_ids))
    if len(teams)>128 or any(type(t) is not int or not 0<t<10**18 for t in teams):
        raise ValueError('Invalid team selection.')
    if len(players)>128 or any(not isinstance(p,str) or not 0<len(p.encode('utf-8'))<=128 for p in players):
        raise ValueError('Invalid player selection.')
    if teams:base+='-teams-'+'_'.join(map(str,teams))
    if players:base+='-players-'+'_'.join(p.encode('utf-8').hex() for p in players)
    return base


@dataclass(frozen=True)
class ReportScope:
    tournament_id:int
    season:str|None
    day:date|None
    teams:frozenset|None
    players:frozenset|None
    missing:bool=False

    def own_player(self,match,player):
        return ((self.teams is None or match['amber_team_id' if player['side']==2 else 'sapphire_team_id'] in self.teams)
                and (self.players is None or player['identity'] in self.players))

    def matches(self,store,*,include_incomplete=False):
        if self.missing:return []
        from .hud_competition_reports import calendar_scoped_matches
        rows=calendar_scoped_matches(store,self.tournament_id,self.season,start=self.day,end=self.day,include_incomplete=include_incomplete)
        if self.teams is not None:
            rows=[m for m in rows if m['amber_team_id'] and m['sapphire_team_id']
                  and m['amber_team_id']!=m['sapphire_team_id']
                  and (include_incomplete or m['winning_side'] in (2,3))
                  and self.teams.intersection((m['amber_team_id'],m['sapphire_team_id']))]
        if self.players is not None:
            rows=[m for m in rows if any(self.own_player(m,p) for p in m['players'])]
        return rows


def parse_report_scope(store,identifier):
    # The old report and cohort URL schemas remain valid verbatim.
    m=re.fullmatch(r'report-([1-9][0-9]{0,17})-([a-z]+)-(.+?)(?:-teams-([0-9]+(?:_[0-9]+)*))?(?:-players-([0-9a-f]+(?:_[0-9a-f]+)*))?',identifier)
    if not m or m[2] not in REPORT_KINDS:return None
    try:
        tid,season,day,qualified,cohort_key,period_key=parse_lan_history_selection(f'dsm-overlay-{m[1]}-{m[3]}')
        teams=frozenset(int(v) for v in m[4].split('_')) if m[4] else None
        players=frozenset(bytes.fromhex(v).decode('utf-8') for v in m[5].split('_')) if m[5] else None
        if teams is not None and (len(teams)>128 or any(not 0<t<10**18 for t in teams)):return None
        if players is not None and (len(players)>128 or any(not 0<len(p.encode('utf-8'))<=128 for p in players)):return None
    except (ValueError,UnicodeError):return None
    if not any(t['id']==tid for t in store.tournaments()):return None
    missing=False
    if period_key is not None:
        season=store.stage_scope_name(tid,period_key)
        if season is None:
            from .hud_competition_reports import calendar_stages
            from observer_assist.dsm_overlay_history import stage_scope_key
            season=next((stage for stage in calendar_stages(store,tid) if stage_scope_key(stage)==period_key),None)
        missing=season is None
    selected=(store.advanced_team_ids(tid,cohort_key) if cohort_key is not None else
              store.qualified_team_ids(tid) if qualified else None)
    if teams is not None:
        known={t['id'] for t in store.tournament_teams(tid)}
        if not teams<=known:return None
        selected=teams if selected is None else teams.intersection(selected)
    if missing:selected=set()
    return m[2],ReportScope(tid,season,day,frozenset(selected) if selected is not None else None,players,missing)


def _rounded(value):
    if type(value) is float:return round(value) if isfinite(value) else None
    return value


def _table(columns,records):
    return columns,[[global_cell(_rounded(r.get(c))) for c in columns] for r in records]


def report_table(store,identifier):
    with store._lock:
        return _report_table(store,identifier)


def _totals(rows):
    return {'total_'+metric:sum(values) if (values:=[r[metric] for r in rows if r.get(metric) is not None]) else None
            for metric in METRICS if metric!='souls_per_minute'}


def _team_results(store,tid,season,selected):
    """One team per row: series decisions including technical wins, not averages.

    Current facts are counted using the confirmed stage's explicit grouping
    rule. A corrected result is marked for review until the stage is reconfirmed.
    Ungrouped maps in a BO3 stage never become extra series victories.
    """
    stages=store.journal_stages(tid) if season is None else [season]
    names={r['id']:r['name'] for r in store.team_statuses(tid)}
    counts=defaultdict(Counter)
    outcomes={}
    status=defaultdict(set)
    for stage in stages:
        saved=store.saved_stage_result(tid,stage)
        qual='квалиф' in stage.casefold() or 'qualif' in stage.casefold()
        settings=saved['settings'] if saved else {'rule':'undefeated' if qual else 'knockout','bo1':qual}
        preview=store.stage_result_preview(tid,stage,**settings)
        confirmed=saved is not None and preview==saved
        for row in preview['rows']:
            ident=row['team_id']
            if selected is not None and ident not in selected:continue
            c=counts[ident]
            for key in ('wins','losses','tech_wins','tech_losses'):c[key]+=row[key]
            status[ident].add('confirmed' if confirmed else 'review')
            if season is not None:
                outcomes[ident]=row['outcome'] if confirmed else 'pending'
    for match in store.matches(tournament_id=tid,season=season):
        a,b=match['amber_team_id'],match['sapphire_team_id']
        winner=match['winning_side']
        if not a or not b or a==b or winner not in (2,3):continue
        for side,ident in ((2,a),(3,b)):
            if ident not in names or selected is not None and ident not in selected:continue
            c=counts[ident]
            c['played_maps']+=1
            c['map_wins' if winner==side else 'map_losses']+=1
    # A cohort may contain a team invited to a later stage without playing
    # this period. Keep its name and zero played matches, without inventing wins.
    if selected is not None:
        for ident in selected & names.keys():counts.setdefault(ident,Counter())
    rows=[]
    for ident,c in counts.items():
        if ident not in names:continue
        rows.append({'team_id':ident,'team_name':names[ident],'stage':season,
                     'played_matches':c['played_maps'],'wins':c['map_wins'],'losses':c['map_losses'],
                     'technical_wins':c['tech_wins'],'technical_losses':c['tech_losses'],
                     'series_wins':c['wins'],'series_losses':c['losses'],
                     'stage_outcome':outcomes.get(ident),
                     'result_status':'review' if 'review' in status[ident] else
                                     'confirmed' if status[ident] else 'no_result'})
    rows.sort(key=lambda r:(-r['series_wins'],r['series_losses'],r['team_name'].casefold(),r['team_id']))
    return _table(TEAM_RESULT_FIELDS,rows)


def _report_table(store,identifier):
    parsed=parse_report_scope(store,identifier)
    if parsed is None:return None
    kind,scope=parsed
    tid,season,day,selected=scope.tournament_id,scope.season,scope.day,scope.teams
    period_missing=scope.missing
    filters={'tournament_id':tid,'season':season,'start':day,'end':day}
    def in_scope(series):
        return not period_missing and (season is None or series['season']==season) and (selected is None or
                bool(selected.intersection((series['team_a_id'],series['team_b_id']))))
    own_player=scope.own_player
    # A technical series is a team result, not evidence of a player's presence.
    if scope.players is not None and kind in ('standings','teamresults','series'):
        return {'standings':('rank','team_name','series_played','wins','losses','points'),
                'teamresults':TEAM_RESULT_FIELDS,'series':SERIES_FIELDS}[kind],[]
    if kind in ('standings','teamresults','series') and day is None and not period_missing:
        from .hud_competition_reports import calendar_report
        planned=calendar_report(store,tid,season,selected)
        if planned is not None:
            series,results,standings=planned
            if kind=='series':return _table(SERIES_FIELDS,series)
            if kind=='teamresults':return _table(TEAM_RESULT_FIELDS+('series_draws',),results)
            return ('rank','team_name','series_played','wins','losses','points','draws','group'),standings
    if kind=='standings':
        if day is not None:return None
        columns=('rank','team_name','series_played','wins','losses','points')
        headers,results=_team_results(store,tid,season,selected)
        win_points,loss_points=store.tournament_scoring(tid)
        standings=[]
        for values in results:
            team=dict(zip(headers,values))
            wins,losses=team['series_wins'],team['series_losses']
            standings.append((team['team_name'],wins+losses,wins,losses,wins*win_points+losses*loss_points))
        standings.sort(key=lambda row:(-row[4],-row[2],row[0].casefold()))
        return columns,[[rank,*row] for rank,row in enumerate(standings,1)]
    if kind=='teamresults':
        # Technical results don't have a match start timestamp.
        if day is not None:return None
        if period_missing:return TEAM_RESULT_FIELDS,[]
        return _team_results(store,tid,season,selected)
    if kind=='series':
        # A technical win has no game start date; do not invent one.
        if day is not None:return None
        names={t['id']:t['name'] for t in store.team_statuses(tid)}
        return _table(SERIES_FIELDS,({**r,'series_id':r['id'],'team_a':names.get(r['team_a_id']),
              'team_b':names.get(r['team_b_id']),'winner_team':names.get(r['winner_team_id']),
              'match_ids':' / '.join(r['match_ids'])} for r in store.tournament_series(tid)
              if in_scope(r)))
    matches=scope.matches(store)
    if kind=='mvp':
        from .tournament_exports import compact_final_match_table, final_columns
        match=max(matches,key=lambda m:((m['played_at'] or 0)+(m['duration_seconds'] or 0),m['match_id']),default=None)
        return compact_final_match_table(store,match['match_id'],'mvp',stable=True) if match else (final_columns('mvp'),[])
    if kind=='matches':
        return _table(MATCH_FIELDS,({**m,'winning_side':export_side(m['winning_side']),
                                     'played_at':datetime.fromtimestamp(m['played_at'],store.timezone).isoformat(timespec='seconds')} for m in matches))
    if kind=='teams':
        # When selecting individual players, include full team measurements
        # only for the actual sides on which those players appeared. Opponents
        # stay in match context but do not become part of the selected totals.
        if scope.players is not None:
            projected=[]
            for m in matches:
                sides={p['side'] for p in m['players'] if own_player(m,p)}
                projected.append({**m,'amber_team_id':m['amber_team_id'] if 2 in sides else None,
                                  'sapphire_team_id':m['sapphire_team_id'] if 3 in sides else None})
            matches=projected
        by_team=defaultdict(list)
        for m in matches:
            for side,prefix in ((2,'amber'),(3,'sapphire')):
                group=[p for p in m['players'] if p['side']==side]
                if m[prefix+'_team_id'] and group:
                    by_team[m[prefix+'_team_id']].append({k:sum(p[k] for p in group) if all(p.get(k) is not None for p in group) else None for k in METRICS})
        rows=[{**r,**_totals(by_team[r['team_id']])} for r in store._team_rows(matches)
              if selected is None or r['team_id'] in selected]
        if selected is not None and day is None:
            # A team may advance solely on a technical result. List it
            # without inventing a played map or player statistics.
            technical={i for r in store.tournament_series(tid) if in_scope(r) and r['status']=='technical'
                       for i in (r['team_a_id'],r['team_b_id'])}
            missing=(selected & technical)-{r['team_id'] for r in rows}
            rows.extend({'team_id':r['id'],'name':r['name'],'matches':0,'wins':0,'losses':0,'result_samples':0}
                        for r in store.team_statuses(tid) if r['id'] in missing)
            rows.sort(key=lambda r:(r['name'].casefold(),r['team_id']))
        return _table(TEAM_FIELDS,rows)
    if kind=='players':
        groups=defaultdict(list)
        for match in matches:
            for p in match['players']:
                if own_player(match,p):groups[p['identity']].append(p)
        precise={'tournament_id':tid,'match_ids':[m['match_id'] for m in matches]}
        summary_filters=precise if selected is None else {**precise,'team_ids':sorted(selected),'require_assigned':True}
        if scope.players is not None:summary_filters={**summary_filters,'identities':sorted(scope.players)}
        return _table(PLAYER_FIELDS,({**r,**_totals(groups[r['identity']]),'name':groups[r['identity']][-1]['name'],
                                    'kda_x100':r['kda']*100 if r['kda'] is not None else None,
                                    'team_names':' / '.join(r['team_names'])} for r in store.summary(**summary_filters) if r['identity'] in groups))
    performances=[]
    for match in matches:
        for p in match['players']:
            if not own_player(match,p):continue
            row={**p,'match_id':match['match_id'],'season':match['season'],
                 'won':int(p['side']==match['winning_side']) if match['winning_side'] in (2,3) else None}
            duration=match.get('duration_seconds')
            row['dps']=p['hero_damage']/duration if p.get('hero_damage') is not None and duration and duration>0 else None
            if all(p.get(k) is not None for k in ('kills','deaths','assists')):
                row['kda']=(p['kills']+p['assists'])/max(1,p['deaths'])
            performances.append(row)
    if kind=='performances':return _table(PERFORMANCE_FIELDS,performances)
    if kind=='records':
        records=[]
        for metric in (*METRICS,'dps','kda'):
            eligible=[p for p in performances if p.get(metric) is not None]
            if eligible:
                best=max(eligible,key=lambda p:(p[metric],p['match_id'],p['identity']))
                records.append({**best,'samples':len(eligible),'metric':'kda_x100' if metric=='kda' else metric,'value':best[metric]*(100 if metric=='kda' else 1)})
        timed=[m for m in matches if m.get('duration_seconds')]
        for metric,fn in (('shortest_match',min),('longest_match',max)):
            if timed:
                best=fn(timed,key=lambda m:(m['duration_seconds'],m['match_id']))
                records.append({'samples':len(timed),'metric':metric,'value':best['duration_seconds'],'match_id':best['match_id']})
        return _table(RECORD_FIELDS,records)
    groups=defaultdict(list)
    for p in performances:
        if p['hero_id'] is not None:groups[p['hero_id']].append(p)
    records=[]
    for hero,rows in sorted(groups.items(),key=lambda pair:str(pair[0])):
        known=[p['won'] for p in rows if p['won'] is not None]
        name=next((p['hero_name'] for p in rows if p.get('hero_name')),None)
        if not name and str(hero).isdecimal():
            name=hero_display_name(int(hero))
        r={'hero_id':hero,'hero_name':name,'picks':len(rows),'wins':sum(known),'result_samples':len(known),
           'win_rate':100*sum(known)/len(known) if known else None}
        for metric in (*METRICS,'dps'):
            observed=[p[metric] for p in rows if p.get(metric) is not None]
            r['avg_'+metric]=sum(observed)/len(observed) if observed else None
        records.append(r)
    if kind=='popular':records=sorted(records,key=lambda h:(-h['picks'],str(h['hero_id'])))[:5]
    elif kind=='winrate':records=sorted((h for h in records if h['result_samples']),
        key=lambda h:(-h['wins']/h['result_samples'],-h['result_samples'],str(h['hero_id'])))[:5]
    return _table(HERO_FIELDS,records)


def encode_day_archive(store,tid,day):
    with store._lock:
        return _encode_day_archive(store,tid,day)

def _encode_day_archive(store,tid,day):
    """One operator package: match facts, player performances, derived tables.
    No repeated raw player rows or mixed schema, no HUD-private fields.
    """
    import json
    from .export_profiles import profile_rows
    if type(day) is not date:raise ValueError('Choose a date.')
    matches=store.matches(tournament_id=tid,start=day,end=day)
    event=next((t for t in store.tournaments() if t['id']==tid),None)
    if not event:raise ValueError('Tournament not found.')
    match_ids=[m['match_id'] for m in matches]
    unmatched=[m['match_id'] for m in matches if not m['amber_team_id'] or not m['sapphire_team_id']]
    performances=[]
    for m in matches:
        for p in m['players']:
            performances.append({'match_id':m['match_id'],**{k:_rounded(p.get(k)) for k in ('identity','account_id','name','hero_id',*METRICS)},'side':export_side(p['side'])})
    tables={kind:profile_rows(*report_table(store,report_id(tid,kind,day=day))) for kind in ARCHIVE_KINDS if kind not in ('series','teamresults','standings')}
    return json.dumps({'schema':'deadlock-day-archive','version':2,'tournament':event['name'],'day':day.isoformat(),
                       'receivedMatchCount':len(match_ids),'includedMatchCount':len(match_ids)-len(unmatched),
                       'unassignedMatches':unmatched,'matchPlayers':performances,**tables},ensure_ascii=False,allow_nan=False,
                      separators=(',',':')).encode('utf-8')
