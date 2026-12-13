"""Calendar, round-robin groups and result-driven elimination brackets."""
from copy import deepcopy
from collections import Counter
from datetime import datetime
from itertools import combinations
from uuid import uuid4

from .tournaments import _name, validate_series_points


def wins_needed(best_of):
    return best_of // 2 + 1


def outcome(best_of, score):
    a, b = score
    if max(a, b) >= wins_needed(best_of) or a + b == best_of:
        return 0 if a == b else 1 if a > b else 2
    return None


def new_series(left, right, best_of, *, label='', date='', group=None, bracket=None):
    if type(best_of) is not int or not 1 <= best_of <= 9:
        raise ValueError('Формат серии должен быть BO1–BO9.')
    return {'id': uuid4().hex, 'slots': [left, right], 'bestOf': best_of,
            'label': label, 'date': date, 'group': group, 'bracket': bracket,
            'score': [0, 0], 'matches': []}


def direct(team):
    return {'team': team}


def ref(series, result):
    return {'from': series['id'], 'result': result}


def seed_positions(count):
    positions = [1, 2]
    while len(positions) < count:
        n = len(positions)*2+1
        positions = [v for seed in positions for v in (seed, n-seed)]
    return positions


def elimination_bracket(teams, best_of, double=False):
    if len(teams) < 2 or len(set(teams)) != len(teams):
        raise ValueError('Для плей-офф выберите не менее двух разных команд.')
    if best_of % 2 == 0:
        raise ValueError('Для плей-офф нужен нечётный BO.')
    size = 1 << (len(teams)-1).bit_length()
    seeds = [direct(teams[i-1] if i <= len(teams) else None) for i in seed_positions(size)]
    result, upper = [], []
    slots = seeds
    round_no = 1
    while len(slots) > 1:
        stage = [new_series(slots[i], slots[i+1], best_of, label=f'Верхняя сетка · Раунд {round_no}',
                            bracket='upper') for i in range(0, len(slots), 2)]
        result.extend(stage)
        upper.append(stage)
        slots = [ref(s, 'winner') for s in stage]
        round_no += 1
    if not double:
        return result
    lower = []
    if len(upper) > 1:
        first = upper[0]
        lower = [new_series(ref(first[i], 'loser'), ref(first[i+1], 'loser'), best_of,
                            label='Нижняя сетка · Раунд 1', bracket='lower') for i in range(0,len(first),2)]
        result.extend(lower)
    round_no = 2
    for i in range(1, len(upper)):
        dropped = list(reversed(upper[i])) # cross the bracket before a rematch
        merged = [new_series(ref(a,'winner'), ref(b,'loser'), best_of,
                             label=f'Нижняя сетка · Раунд {round_no}', bracket='lower')
                  for a,b in zip(lower,dropped)]
        result.extend(merged)
        lower = merged
        round_no += 1
        if i < len(upper)-1:
            lower = [new_series(ref(merged[j],'winner'),ref(merged[j+1],'winner'),best_of,
                                label=f'Нижняя сетка · Раунд {round_no}',bracket='lower')
                     for j in range(0,len(merged),2)]
            result.extend(lower)
            round_no += 1
    last = upper[-1][0]
    challenger = ref(lower[0],'winner') if lower else ref(last,'loser')
    final = new_series(ref(last,'winner'),challenger,best_of,label='Гранд-финал',bracket='final')
    result.append(final)
    reset = new_series(ref(last,'winner'),challenger,best_of,label='Гранд-финал · Повтор',bracket='reset')
    reset['resetOf'] = final['id']
    result.append(reset)
    return result


def series_maps(series, matches, teams):
    """Match ID -> (automatic winner, credited winner), in play order."""
    results={}
    for mid in series.get('matches',[]):
        automatic=series.get('mapWinners',{}).get(mid)
        m=matches.get(mid)
        if automatic is None and m and {m['left'],m['right']}==set(teams):
            automatic=m['left'] if m['winner']==2 else m['right']
        if automatic in teams and automatic:
            results[mid]=(automatic,series.get('winnerOverrides',{}).get(mid,automatic))
    return results


def resolve_series(tournament):
    """Resolve prerequisites, BYEs and scores without fabricating a game result."""
    plan=tournament.get('competition') or {}
    matches={m['id']:m for m in tournament.get('matches',[])}
    resolved={}
    for series in plan.get('series',[]):
        def resolve(slot):
            if 'team' in slot:
                return True,slot['team']
            parent=resolved.get(slot['from'])
            return (False,None) if not parent or not parent['done'] else (True,parent.get(slot['result']))
        lhs,rhs = map(resolve,series['slots'])
        ready=lhs[0] and rhs[0]
        a,b=lhs[1],rhs[1]
        score=list(series['score'])
        for mid,(automatic,winner) in series_maps(series,matches,[a,b]).items():
            if mid in series.get('mapWinners',{}):
                score[0 if automatic==a else 1]-=1  # already credited in the base
            if winner in (a,b):
                score[0 if winner==a else 1]+=1
        blocked=bool(series.get('resetOf') and (series['resetOf'] not in resolved or
                       not resolved[series['resetOf']]['done']))
        cancelled=False
        if series.get('resetOf') and not blocked:
            prev=resolved[series['resetOf']]
            cancelled=prev['winner']!=prev['teams'][1] or prev['winner'] is None
        result=outcome(series['bestOf'],score) if ready and a and b and not blocked and not cancelled else None
        bye=ready and (not a or not b) and not blocked and not cancelled
        done=bye or (result is not None) or cancelled
        winner=(a or b) if bye else (a if result==1 else b if result==2 else None)
        loser=(b if result==1 else a if result==2 else None)
        status=('cancelled' if cancelled else 'pending' if not ready or blocked else
                'bye' if bye else 'finished' if done else 'live' if plan.get('active')==series['id'] or sum(score) else 'scheduled')
        resolved[series['id']]={**series,'teams':[a,b],'total':score,'done':done,'winner':winner,
                               'loser':loser,'status':status,'ready':ready and bool(a and b) and not blocked and not cancelled}
    return list(resolved.values())


def standings(tournament, group):
    teams={t['id']:t['name'] for t in tournament['teams']}
    points=tournament.get('seriesPoints',{'win':3,'loss':0})
    draw=tournament.get('competition',{}).get('drawPoints',1)
    rows={ident:{'teamId':ident,'name':teams.get(ident,'—'),'played':0,'wins':0,'draws':0,'losses':0,
                 'points':0,'mapsFor':0,'mapsAgainst':0} for ident in group['teams']}
    for series in resolve_series(tournament):
        if series['group']!=group['id'] or series['status']!='finished':continue
        a,b=series['teams']; score=series['total']
        for index,ident,other in [(0,a,b),(1,b,a)]:
            row=rows[ident]
            row['played']+=1
            row['mapsFor']+=score[index]; row['mapsAgainst']+=score[1-index]
            if series['winner']==ident:
                row['wins']+=1;row['points']+=points['win']
            elif series['winner']==other:
                row['losses']+=1;row['points']+=points['loss']
            else:
                row['draws']+=1;row['points']+=draw
    ordered=sorted(rows.values(),key=lambda r:(-r['points'], -(r['mapsFor']-r['mapsAgainst']),-r['wins'],r['name'].casefold(),r['teamId']))
    return ordered


def swiss_standings(data):
    plan=data.get('competition',{})
    config=plan.get('swiss')
    if not config:return []
    names={t['id']:t['name'] for t in data['teams']}
    rows={ident:{'teamId':ident,'name':names[ident],'wins':0,'losses':0,'mapsFor':0,'mapsAgainst':0,'byes':0}
          for ident in config['teams']}
    for series in resolve_series(data):
        if not series.get('swissRound') or series['status'] not in ('finished','bye'):continue
        if series['status']=='bye':
            winner=series['winner']
            if winner in rows:
                rows[winner]['wins']+=1;rows[winner]['byes']+=1
            continue
        for i,ident in enumerate(series['teams']):
            row=rows[ident]
            row['wins' if series['winner']==ident else 'losses']+=1
            row['mapsFor']+=series['total'][i];row['mapsAgainst']+=series['total'][1-i]
    for row in rows.values():
        row['status']='qualified' if row['wins']>=config['qualifyWins'] else 'eliminated' if row['losses']>=config['eliminateLosses'] else 'playing'
    return sorted(rows.values(),key=lambda r:(-r['wins'],r['losses'],-(r['mapsFor']-r['mapsAgainst']),r['name'].casefold(),r['teamId']))


def swiss_candidates(data):
    swiss=(data.get('competition') or {}).get('swiss')
    if not swiss:raise ValueError('Выберите турнир Swiss.')
    rounds=[s for s in resolve_series(data) if s.get('swissRound')]
    if any(not s['done'] for s in rounds):raise ValueError('Сначала завершите текущий раунд Swiss.')
    return max((s['swissRound'] for s in rounds),default=0)+1,[r for r in swiss_standings(data) if r['status']=='playing']


def configure_swiss(data, *, best_of, qualify, eliminate, playoff_format, playoff_best_of, draw_points=1):
    if type(qualify) is not int or type(eliminate) is not int or not 1<=qualify<=9 or not 1<=eliminate<=9:
        raise ValueError('Пороги Swiss должны быть от 1 до 9.')
    if best_of not in (1,3,5,7,9):raise ValueError('Swiss требует нечётный BO.')
    if playoff_format not in ('single','double') or playoff_best_of not in (1,3,5,7,9):raise ValueError('Некорректная сетка плей-офф.')
    plan=_plan(data)
    if plan['series']:raise ValueError('Расписание уже создано.')
    teams=[t['id'] for t in data['teams'] if not t.get('archived')]
    if len(teams)<2:raise ValueError('Выберите минимум две команды.')
    plan.update(format=playoff_format,playoffBestOf=playoff_best_of,drawPoints=draw_points,
                swiss={'teams':teams,'bestOf':best_of,'qualifyWins':qualify,'eliminateLosses':eliminate})


def add_swiss_round(data,pairs,dates=None):
    plan=data.get('competition',{})
    round_no,candidates=swiss_candidates(data)
    if not candidates:raise ValueError('Swiss уже завершён.')
    eligible={r['teamId']:r for r in candidates}
    used=[i for pair in pairs for i in pair if i is not None]
    if (len(used)!=len(eligible) or len(set(used))!=len(used) or set(used)!=set(eligible) or
            len(pairs)!=(len(used)+1)//2 or any(len(pair)!=2 or not pair[0] for pair in pairs) or
            sum(pair[1] is None for pair in pairs)!=len(used)%2):
        raise ValueError('В раунде каждая активная команда должна играть ровно один раз; при нечётном числе нужен один BYE.')
    records=Counter((r['wins'],r['losses']) for r in candidates)
    if dates is not None and len(dates)!=len(pairs):raise ValueError('Количество дат отличается от числа пар.')
    occupied={s.get('swissMatchNo') for s in plan['series'] if s.get('swissRound')}
    planned=sorted((slot for slot in plan.get('swissSlots',[]) if slot['round']==round_no),key=lambda slot:slot['number'])
    ordinal=max(occupied,default=0)
    for index,(a,b) in enumerate(pairs):
        left=eligible[a];right=eligible[b] if b else None
        key=(left['wins'],left['losses'])
        opposite=(right['wins'],right['losses']) if right else None
        if right and key!=opposite and all(count%2==0 for count in records.values()):
            raise ValueError('В этом раунде формируйте пары внутри одинакового результата Swiss.')
        mark=f'{key[0]}–{key[1]}'
        if opposite and opposite!=key:mark+=f' / {opposite[0]}–{opposite[1]}'
        slot=next((slot for slot in planned if slot['number'] not in occupied and (slot['wins'],slot['losses'])==key),None)
        if slot is None and opposite is not None:
            slot=next((slot for slot in planned if slot['number'] not in occupied and (slot['wins'],slot['losses'])==opposite),None)
        number=slot['number'] if slot else max(occupied|{s['number'] for s in plan.get('swissSlots',[])},default=ordinal)+1
        occupied.add(number)
        stage=f'S{number} · Раунд {round_no} · {mark}'
        date=(dates or ['']*len(pairs))[index] or (slot['date'] if slot else '')
        if date:
            try:datetime.fromisoformat(date)
            except ValueError:raise ValueError('Дата должна быть в формате ГГГГ-ММ-ДД или ГГГГ-ММ-ДДTЧЧ:ММ.') from None
        series=new_series(direct(a),direct(b),plan['swiss']['bestOf'],label=stage,date=date)
        series['swissMatchNo']=number
        series['swissRound']=round_no
        series['swissRecord']=[list(key),list(opposite) if opposite else None]
        plan['series'].append(series)
    plan['series'].sort(key=lambda row:row.get('swissMatchNo',10**9))
    return round_no

def _plan(data):
    return data.setdefault('competition',{'groups': [], 'series': [], 'drawPoints':1,
                                          'format':'single','playoffBestOf':3,'active':None,'bindings':{}})


def configure_plan(data,groups,*,group_best_of,advancing,playoff_format,playoff_best_of,draw_points):
    if playoff_format not in ('single','double') or playoff_best_of not in (1,3,5,7,9):
        raise ValueError('Некорректный формат плей-офф.')
    if not 1<=group_best_of<=9 or type(advancing) is not int or advancing<1:
        raise ValueError('Некорректные настройки групп.')
    p=_plan(data)
    if p['series']:
        raise ValueError('Расписание уже создано. Изменяйте отдельные серии в календаре.')
    selected={t['id'] for t in data['teams'] if not t.get('archived')}
    seen=set()
    for label,ids in groups:
        if len(ids)<2 or len(set(ids))!=len(ids) or not set(ids)<=selected or seen.intersection(ids) or advancing>len(ids):
            raise ValueError('Каждая группа должна содержать разные команды; команда может играть в одной группе.')
        seen.update(ids)
        group={'id':uuid4().hex,'name':_name(label),'teams':list(ids),'advance':advancing}
        p['groups'].append(group)
        p['series'].extend(new_series(direct(a),direct(b),group_best_of,group=group['id'],label=group['name'])
                           for a,b in combinations(ids,2))
    if groups and seen!=selected:
        raise ValueError('Распределите все команды по группам.')
    if selected and len(selected)<2:raise ValueError('Выберите минимум две команды.')
    p.update(format=playoff_format,playoffBestOf=playoff_best_of,drawPoints=int(draw_points))
    if not groups:
        seeds=[t['id'] for t in data['teams'] if t['id'] in selected]
        p['series'].extend(elimination_bracket(seeds,playoff_best_of,playoff_format=='double'))

def active_series_sides(data, live):
    """Recognize the two sides of an operator-selected series, never player IDs."""
    plan = data.get('competition') or {}
    active = plan.get('active')
    if not active or not live.get('nativeMatchLive') or live.get('matchEnded'):
        return None
    series = next((s for s in resolve_series(data) if s['id'] == active), None)
    if not series or not series['ready'] or series['done']:
        return None
    from .tournaments import _live_rosters, _names
    sides = _live_rosters(live)
    players = [(team['id'], p) for team in data['teams'] if not team.get('archived')
               for p in team['players'] if not p.get('archived')]
    detected = []
    for side in (2, 3):
        roster = sides[side][1]
        if len(roster) != 6:
            return None
        found = set()
        for row in roster:
            account = row['_accountId']
            hits = [(tid, p['id']) for tid, p in players
                    if (p.get('accountId') == account if account else row['name'].casefold() in _names(p))]
            if len(hits) > 1 or (hits and hits[0] in found):
                return None
            found.update(hits)
        teams = {tid for tid, _ in found}
        if len(found) < 5 or len(teams) != 1:
            return None
        detected.append(teams.pop())
    return tuple(detected) if set(detected) == set(series['teams']) else None


def link_bound_map(data, ident, left, right, side, *, team_only=False):
    """Attach a confirmed map once, never infer a series from the team names."""
    plan = data.get('competition') or {}
    binding = plan.get('bindings', {}).get(ident)
    if not binding or type(side) is not int or side not in (2, 3) or left == right:
        return False
    if any(ident in row['matches'] for row in plan['series']):
        return False
    series = next((s for s in resolve_series(data) if s['id'] == binding), None)
    if not series or series['done'] or not series['ready'] or set(series['teams']) != {left, right}:
        return False
    row = next(s for s in plan['series'] if s['id'] == binding)
    if len(row['matches']) >= row['bestOf']:
        return False
    row['matches'].append(ident)
    if team_only:
        winner = left if side == 2 else right
        row.setdefault('mapWinners', {})[ident] = winner
        row['score'][series['teams'].index(winner)] += 1
    if plan.get('active') == binding and next(s for s in resolve_series(data) if s['id'] == binding)['done']:
        plan['active'] = None
    return True


class CompetitionCalendar:
    def __init__(self, store):
        self.store=store

    def configure(self,tournament_id,groups,**options):
        with self.store._lock,self.store._db:
            data=self.store._require(tournament_id)
            configure_plan(data,groups,**options)
            self.store._write(data)

    def start_playoff(self,tournament_id):
        with self.store._lock,self.store._db:
            data=self.store._require(tournament_id);p=_plan(data)
            if any(s['bracket'] for s in p['series']):raise ValueError('Сетка уже создана.')
            if any(s['group'] and s['status']!='finished' for s in resolve_series(data)):
                raise ValueError('Сначала завершите все групповые серии.')
            if p.get('swiss'):
                rows=swiss_standings(data)
                if any(r['status']=='playing' for r in rows):raise ValueError('Сначала завершите Swiss.')
                teams=[r['teamId'] for r in rows if r['status']=='qualified']
            else:
                groups=p['groups']
                ranks=[standings(data,g)[:g['advance']] for g in groups]
                teams=[ranks[g][i]['teamId'] for i in range(max((len(r) for r in ranks),default=0))
                       for g in range(len(ranks)) if i<len(ranks[g])]
            bracket=elimination_bracket(teams,p['playoffBestOf'],p['format']=='double')
            slots=p.get('playoffSlots',[])
            if len(slots)==len(bracket)-int(p['format']=='double'):
                formats=p.get('playoffSlotFormats',[])
                for i,(series,slot) in enumerate(zip(bracket,slots)):
                    series['date']=slot['date']
                    series['label']=slot['label']+' · '+series['label']
                    if len(formats)==len(slots):series['bestOf']=formats[i]
            p['series'].extend(bracket)
            self.store._write(data)

    def add_swiss_round(self,tournament_id,pairs,dates=None):
        with self.store._lock,self.store._db:
            data=self.store._require(tournament_id)
            number=add_swiss_round(data,pairs,dates)
            validate_competition(data)
            self.store._write(data)
            return number

    def replace_swiss_round(self,tournament_id,number,pairs,dates=None):
        with self.store._lock,self.store._db:
            data=self.store._require(tournament_id);p=data['competition']
            rows=[s for s in p['series'] if s.get('swissRound')==number]
            if (not rows or any(s.get('swissRound',0)>number for s in p['series']) or
                    any(s['matches'] or sum(s['score']) or s['id']==p.get('active') or s['id'] in p['bindings'].values() for s in rows)):
                raise ValueError('Пары можно изменять до начала раунда.')
            previous=[s for s in p['series'] if s.get('swissRound')!=number]
            p['series']=previous
            add_swiss_round(data,pairs,dates)
            validate_competition(data);self.store._write(data)

    def add_series(self,tournament_id,left,right,best_of,date='',label=''):
        with self.store._lock,self.store._db:
            data=self.store._require(tournament_id);p=_plan(data)
            teams={t['id'] for t in data['teams'] if not t.get('archived')}
            if left==right or not {left,right}<=teams:raise ValueError('Выберите две разные команды.')
            s=new_series(direct(left),direct(right),best_of,date=date,label=label)
            p['series'].append(s)
            self.store._write(data)
            return s['id']

    def edit_series(self,tournament_id,ident,*,best_of,date,score,label,teams=None,map_choices=None):
        with self.store._lock,self.store._db:
            data=self.store._require(tournament_id);p=_plan(data)
            original=next((s for s in p['series'] if s['id']==ident),None)
            resolved=next((s for s in resolve_series(data) if s['id']==ident),None)
            if not original or not resolved:raise ValueError('Серия не найдена.')
            if not 1<=best_of<=9 or (original['bracket'] or original.get('swissRound')) and best_of%2==0:raise ValueError('Некорректный формат BO.')
            if type(score) not in (list,tuple) or len(score)!=2 or any(type(n) is not int or n<0 for n in score):
                raise ValueError('Некорректный счёт.')
            linked=[r for r in p['series'] if any(slot.get('from')==ident for slot in r['slots']) or r.get('resetOf')==ident]
            if (original['matches'] or any(sum(s['score']) or s['matches'] for s in linked)) and (list(score)!=original['score'] or best_of!=original['bestOf']):
                raise ValueError('Счёт уже связан с матчами или следующей серией.')
            if not resolved['ready'] and sum(score):raise ValueError('Сначала определите обе команды.')
            if sum(score)>best_of or max(score)>wins_needed(best_of):raise ValueError('Счёт превышает формат серии.')
            if teams is not None and list(teams)!=resolved['teams']:
                eligible={t['id'] for t in data['teams'] if not t.get('archived')}
                if original['group'] or original['bracket'] or original.get('swissRound') or original['matches'] or sum(original['score']) or p.get('active')==ident or len(set(teams))!=2 or not set(teams)<=eligible:
                    raise ValueError('Команды можно изменить только в ещё не начавшейся свободной серии.')
                original['slots']=[direct(t) for t in teams]
            if map_choices is not None:
                games=series_maps(original,{m['id']:m for m in data['matches']},resolved['teams'])
                if set(map_choices)!=set(games) or any(t is not None and t not in resolved['teams'] for t in map_choices.values()):
                    raise ValueError('Состав карт изменился. Откройте серию заново.')
                choices={mid:t for mid,t in map_choices.items() if t is not None}
                if choices!=original.get('winnerOverrides',{}):
                    running=list(score)
                    for team in original.get('mapWinners',{}).values():
                        running[resolved['teams'].index(team)]-=1
                    for mid,(automatic,_) in games.items():
                        if outcome(best_of,running) is not None:
                            raise ValueError('После победы в серии остались сыгранные карты.')
                        running[resolved['teams'].index(choices.get(mid,automatic))]+=1
                    if choices:
                        original['winnerOverrides']=choices
                    else:
                        original.pop('winnerOverrides',None)
                    updated=next(s for s in resolve_series(data) if s['id']==ident)
                    if updated['winner']!=resolved['winner'] and any(sum(s['score']) or s['matches'] or
                            s['id'] in p['bindings'].values() or s['id']==p.get('active') for s in linked):
                        raise ValueError('Результат уже используется в следующей серии.')
                    if updated['done'] and p.get('active')==ident:
                        p['active']=None
            original.update(bestOf=best_of,date=date,label=label,score=list(score))
            self.store._write(data)

    def remove_series(self,tournament_id,ident):
        with self.store._lock,self.store._db:
            data=self.store._require(tournament_id);p=_plan(data)
            series=next((s for s in p['series'] if s['id']==ident),None)
            if not series or series['group'] or series['bracket'] or series.get('swissRound') or series['matches'] or sum(series['score']) or p.get('active')==ident or ident in p['bindings'].values():
                raise ValueError('Можно удалить только свободную серию без результатов и привязки к игре.')
            p['series'].remove(series)
            self.store._write(data)

    def activate(self,tournament_id,ident):
        with self.store._lock,self.store._db:
            data=self.store._require(tournament_id);p=_plan(data)
            series=next((s for s in resolve_series(data) if s['id']==ident),None)
            if not series or not series['ready'] or series['done']:
                raise ValueError('Серия ещё не готова или уже завершена.')
            p['active']=ident
            self.store._write(data)
            return series

    def observe(self,tournament_id,match_id,left,right):
        """Bind only an observed Match ID from the selected series and exact teams."""
        if not tournament_id or not match_id or not left or not right:return False
        match_id=str(match_id)
        with self.store._lock,self.store._db:
            data=self.store.get(tournament_id)
            if not data or not data.get('competition'):return False
            p=data['competition']
            active=p.get('active')
            if not active or match_id in p['bindings']:return False
            if any(m['id']==match_id for m in data['matches']):return False
            series=next((s for s in resolve_series(data) if s['id']==active),None)
            if not series or not series['ready'] or series['done'] or set(series['teams'])!={left,right}:return False
            p['bindings'][match_id]=active
            self.store._write(data)
            return True

    def record_team_result(self, tournament_id, left, right, final):
        """Keep a confirmed series win while a substitute needs registration."""
        from .match_lifecycle import bound_final
        if not bound_final(final) or final.get('matchEnded') is not True:
            return False
        ident = str(final.get('matchId') or '')
        with self.store._lock, self.store._db:
            data = self.store._require(tournament_id)
            if any(m['id'] == ident for m in data['matches']):
                return False
            if not link_bound_map(data, ident, left, right, final.get('winningSide'), team_only=True):
                return False
            self.store._write(data)
            return True

    def merge_results(self,tournament_id):
        if not tournament_id:return False
        with self.store._lock,self.store._db:
            data=self.store.get(tournament_id)
            if not data or not data.get('competition'):return False
            changed=False
            for match in data['matches']:
                if link_bound_map(data, match['id'], match['left'], match['right'], match['winner']):
                    changed=True
            if changed:self.store._write(data)
            return changed


def validate_competition(tournament):
    """Validate optional producer extension before a peer or Stat accepts it."""
    plan=tournament.get('competition')
    if plan is None:return
    def require(cond):
        if not cond:raise ValueError('Некорректное расписание турнира.')
    require(isinstance(plan,dict))
    require(type(plan.get('revision',0)) is int and 0<=plan.get('revision',0)<2**63)
    groups=plan.get('groups');series=plan.get('series');bindings=plan.get('bindings')
    require(isinstance(groups,list) and len(groups)<=64 and isinstance(series,list) and len(series)<=4096)
    require(isinstance(bindings,dict) and len(bindings)<=2000)
    require(plan.get('format') in ('single','double') and plan.get('playoffBestOf') in (1,3,5,7,9))
    require(type(plan.get('drawPoints')) is int and -(2**31)<=plan['drawPoints']<2**31)
    teams={t['id'] for t in tournament['teams']}
    swiss=plan.get('swiss')
    if swiss is not None:
        require(isinstance(swiss,dict) and not groups)
        members=swiss.get('teams')
        require(isinstance(members,list) and len(members)>=2 and all(isinstance(t,str) and t in teams for t in members) and len(set(members))==len(members))
        require(swiss.get('bestOf') in (1,3,5,7,9))
        require(all(type(swiss.get(k)) is int and 1<=swiss[k]<=9 for k in ('qualifyWins','eliminateLosses')))
    slots=plan.get('swissSlots',[])
    require(isinstance(slots,list) and len(slots)<=4096)
    numbers=set()
    for slot in slots:
        require(swiss is not None and isinstance(slot,dict) and set(slot)=={'number','round','wins','losses','date'})
        require(all(type(slot[k]) is int for k in ('number','round','wins','losses')))
        require(0<slot['number']<=4096 and slot['number'] not in numbers and 1<=slot['round']<=32 and 0<=slot['wins']<9 and 0<=slot['losses']<9 and slot['wins']+slot['losses']==slot['round']-1)
        require(isinstance(slot['date'],str) and len(slot['date'])<=32)
        if slot['date']:
            try:datetime.fromisoformat(slot['date'])
            except ValueError:require(False)
        numbers.add(slot['number'])
    slots=plan.get('playoffSlots',[])
    require(isinstance(slots,list) and len(slots)<=4096)
    for slot in slots:
        require(isinstance(slot,dict) and set(slot)=={'label','date'} and isinstance(slot['label'],str) and 0<len(slot['label'])<=32 and isinstance(slot['date'],str) and len(slot['date'])<=32)
        if slot['date']:
            try:datetime.fromisoformat(slot['date'])
            except ValueError:require(False)
    formats=plan.get('playoffSlotFormats')
    if formats is not None:
        require(isinstance(formats,list) and len(formats)==len(slots) and all(type(n) is int and n in (1,3,5,7,9) for n in formats))
    group_ids=set();group_teams=set()
    for group in groups:
        require(isinstance(group,dict) and isinstance(group.get('id'),str) and group['id'] not in group_ids)
        require(isinstance(group.get('name'),str) and 0<len(group['name'])<=120)
        members=group.get('teams')
        require(isinstance(members,list) and len(members)>=2 and all(isinstance(t,str) and t in teams for t in members))
        require(len(set(members))==len(members) and not group_teams.intersection(members))
        require(type(group.get('advance')) is int and 1<=group['advance']<=len(members))
        group_ids.add(group['id']);group_teams.update(members)
    known=set();linked=set()
    for row in series:
        require(isinstance(row,dict) and isinstance(row.get('id'),str) and 0<len(row['id'])<=120 and row['id'] not in known)
        require(type(row.get('bestOf')) is int and 1<=row['bestOf']<=9)
        require(row.get('group') is None or isinstance(row['group'],str) and row['group'] in group_ids)
        require(row.get('bracket') in (None,'upper','lower','final','reset'))
        if 'swissRound' in row:
            require(swiss is not None and type(row['swissRound']) is int and 1<=row['swissRound']<=32 and row['bestOf']%2==1 and type(row.get('swissMatchNo',1)) is int and row.get('swissMatchNo',1)>0)
            records=row.get('swissRecord')
            require(isinstance(records,list) and len(records)==2 and all(v is None or isinstance(v,list) and len(v)==2 and all(type(n) is int and n>=0 for n in v) for v in records))
        slots=row.get('slots')
        require(isinstance(slots,list) and len(slots)==2)
        for slot in slots:
            require(isinstance(slot,dict))
            if 'team' in slot:require(set(slot)=={'team'} and (slot['team'] is None or isinstance(slot['team'],str) and slot['team'] in teams))
            else:require(set(slot)=={'from','result'} and isinstance(slot['from'],str) and slot['from'] in known and slot['result'] in ('winner','loser'))
        require('resetOf' not in row or isinstance(row['resetOf'],str) and row['resetOf'] in known)
        score=row.get('score');require(isinstance(score,list) and len(score)==2 and all(type(n) is int and 0<=n<=wins_needed(row['bestOf']) for n in score) and sum(score)<=row['bestOf'])
        for key in ('label','date'):require(isinstance(row.get(key),str) and len(row[key])<=120)
        match_ids=row.get('matches')
        require(isinstance(match_ids,list) and len(match_ids)<=row['bestOf'] and all(isinstance(i,str) and i.isdecimal() and len(i)<=20 for i in match_ids))
        require(len(set(match_ids))==len(match_ids) and not linked.intersection(match_ids))
        overrides=row.get('winnerOverrides',{})
        require(isinstance(overrides,dict) and all(mid in match_ids and isinstance(team,str) and team in teams
                                                for mid,team in overrides.items()))
        winners = row.get('mapWinners', {})
        require(isinstance(winners, dict) and all(mid in match_ids and bindings.get(mid) == row['id']
                and isinstance(winner, str) and winner in teams for mid, winner in winners.items()))
        known.add(row['id']);linked.update(match_ids)
    for ident,sid in bindings.items():
        require(isinstance(ident,str) and ident.isdecimal() and len(ident)<=20 and isinstance(sid,str) and sid in known)
    require(plan.get('active') is None or isinstance(plan['active'],str) and plan['active'] in known)

    if any(row.get('mapWinners') or row.get('winnerOverrides') for row in plan['series']):
        for row in resolve_series(tournament):
            require(all(t in row['teams'] for t in row.get('winnerOverrides',{}).values()))
            credits = Counter(row.get('mapWinners', {}).values())
            require(all(team in row['teams'] and n <= row['score'][row['teams'].index(team)]
                        for team, n in credits.items()))
