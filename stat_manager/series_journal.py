"""Optional series metadata and team advancement, separate from map results."""

from collections import defaultdict
import re
from .stage_results import StageResults, STAGE_SCHEMA

TEAM_STATUSES = ('qualification','qualified','eliminated','main')
SERIES_SCHEMA = '''
CREATE TABLE IF NOT EXISTS tournament_team_status (
    tournament_id INTEGER NOT NULL REFERENCES tournaments(id) ON DELETE CASCADE,
    team_id INTEGER NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('qualification','qualified','eliminated','main')),
    PRIMARY KEY(tournament_id,team_id),
    FOREIGN KEY(tournament_id,team_id) REFERENCES tournament_teams(tournament_id,id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS tournament_series (
    id INTEGER PRIMARY KEY,
    tournament_id INTEGER NOT NULL REFERENCES tournaments(id) ON DELETE CASCADE,
    season TEXT NOT NULL, title TEXT NOT NULL,
    team_a_id INTEGER NOT NULL, team_b_id INTEGER NOT NULL,
    best_of INTEGER NOT NULL CHECK(best_of BETWEEN 0 AND 99),
    finished INTEGER NOT NULL DEFAULT 0 CHECK(finished IN (0,1)),
    technical_winner_id INTEGER,
    FOREIGN KEY(tournament_id,team_a_id) REFERENCES tournament_teams(tournament_id,id) ON DELETE CASCADE,
    FOREIGN KEY(tournament_id,team_b_id) REFERENCES tournament_teams(tournament_id,id) ON DELETE CASCADE,
    CHECK(team_a_id<>team_b_id),
    CHECK(technical_winner_id IS NULL OR technical_winner_id IN (team_a_id,team_b_id))
);
CREATE INDEX IF NOT EXISTS tournament_series_scope ON tournament_series(tournament_id,season,id);
CREATE TABLE IF NOT EXISTS tournament_series_maps (
    match_id TEXT PRIMARY KEY REFERENCES matches(match_id) ON DELETE CASCADE,
    series_id INTEGER NOT NULL REFERENCES tournament_series(id) ON DELETE CASCADE,
    position INTEGER NOT NULL CHECK(position>0),
    UNIQUE(series_id,position)
);
''' + STAGE_SCHEMA


def _pair(row):
    a,b=row.get('amber_team_id'),row.get('sapphire_team_id')
    return frozenset((a,b)) if a and b and a!=b else None


def _winner(row):
    return row.get('amber_team_id') if row.get('winning_side')==2 else row.get('sapphire_team_id') if row.get('winning_side')==3 else None


def _series_result(series, rows):
    a,b=series['team_a_id'],series['team_b_id']
    expected=frozenset((a,b))
    score=[0,0];review=False;decided=False
    best=series['best_of']
    needed=best//2+1 if best else None
    for row in rows:
        if row is None or row.get('season')!=series['season'] or _pair(row)!=expected or _winner(row) not in expected:
            review=True
            continue
        if decided:review=True
        score[0 if _winner(row)==a else 1]+=1
        decided=bool(best and (max(score)>=needed or sum(score)>=best))
    winner=None
    if best and sum(score)>best:
        review=True
    if series['technical_winner_id']:
        if rows:
            review=True
        else:
            return {**series,'score_a':0,'score_b':0,'maps':0,'status':'technical',
                    'winner_team_id':series['technical_winner_id']}
    if review or (series['finished'] and best and not decided):
        status='review'
    elif decided or series['finished'] and not best and sum(score):
        status='finished'
        if score[0]!=score[1]:
            winner=a if score[0]>score[1] else b
    else:
        status='open' if rows else 'planned'
    return {**series,'score_a':score[0],'score_b':score[1],'maps':sum(score),
            'status':status,'winner_team_id':winner}


class SeriesJournal(StageResults):
    def team_statuses(self,tournament_id):
        with self._lock:
            rows=self._db.execute('''SELECT t.id,t.name,COALESCE(s.status,'qualification') AS status
                FROM tournament_teams t LEFT JOIN tournament_team_status s
                ON s.tournament_id=t.tournament_id AND s.team_id=t.id
                WHERE t.tournament_id=? ORDER BY t.name COLLATE NOCASE,t.id''',(tournament_id,))
            return [dict(r) for r in rows]

    def set_team_status(self,tournament_id,team_ids,status):
        teams=tuple(dict.fromkeys(team_ids))
        if status not in TEAM_STATUSES or not teams:
            raise ValueError('Выберите команды и корректный статус.')
        with self._lock,self._db:
            valid={r['id'] for r in self._tournament_teams(tournament_id)}
            if not set(teams)<=valid:
                raise ValueError('Команда отсутствует в выбранном турнире.')
            self._db.executemany('''INSERT INTO tournament_team_status VALUES(?,?,?)
                ON CONFLICT(tournament_id,team_id) DO UPDATE SET status=excluded.status''',
                ((tournament_id,t,status) for t in teams))

    def qualified_team_ids(self,tournament_id):
        return {r['id'] for r in self.team_statuses(tournament_id) if r['status'] in ('qualified','main')}

    def qualified_overlay_data(self,tournament_id,data,*,team_ids=None):
        """Map local stable team IDs to the reporting projection's Gold/DSM IDs."""
        from observer_assist.dsm_overlay_history import filter_qualified_teams
        with self._lock:
            ids=self.qualified_team_ids(tournament_id) if team_ids is None else set(team_ids)
            mapping={r['local_id']:r['source_id'] for r in self._db.execute(
                '''SELECT g.local_id,g.source_id FROM hud_gold_teams g
                   JOIN hud_gold_tournaments t ON g.tournament_id=t.source_id WHERE t.local_id=?''',(tournament_id,))}
            gold=self.hud_tournament_data(tournament_id) is not None
            source_ids={mapping.get(i,'dsm-team:'+str(i) if gold else str(i)) for i in ids}
            return filter_qualified_teams(data,source_ids)

    def series_maps(self,tournament_id):
        """All visible, confirmed, correctly assigned maps with optional membership."""
        with self._lock:
            links={r['match_id']:r['series_id'] for r in self._db.execute('SELECT match_id,series_id FROM tournament_series_maps')}
            return [{**r,'series_id':links.get(r['match_id'])} for r in self.matches(tournament_id=tournament_id)
                    if _pair(r) and _winner(r)]

    def series_suggestions(self,tournament_id):
        groups=defaultdict(list)
        for row in self.series_maps(tournament_id):
            if row['series_id'] is None:
                a,b=sorted(_pair(row))
                groups[row['season'],a,b].append(row)
        result=[]
        for (season,a,b),rows in groups.items():
            rows.sort(key=lambda r:(r.get('played_at') or 0,int(r['match_id']) if r['match_id'].isdecimal() else 0))
            result.append({'season':season,'team_a_id':a,'team_b_id':b,
                           'match_ids':[r['match_id'] for r in rows]})
        return sorted(result,key=lambda r:(r['season'],r['team_a_id'],r['team_b_id']))

    def tournament_series(self,tournament_id):
        with self._lock:
            maps={r['match_id']:r for r in self.series_maps(tournament_id)}
            result=[]
            for raw in self._db.execute('SELECT * FROM tournament_series WHERE tournament_id=? ORDER BY id',(tournament_id,)):
                series=dict(raw)
                ids=[r[0] for r in self._db.execute('SELECT match_id FROM tournament_series_maps WHERE series_id=? ORDER BY position',(series['id'],))]
                result.append({**_series_result(series,[maps.get(i) for i in ids]),'match_ids':ids})
            return result

    def save_series(self,tournament_id,team_a_id,team_b_id,season,best_of,match_ids=(),*,
                    title='',series_id=None,finished=False,technical_winner_id=None):
        """Confirm explicitly chosen maps. Never group by a guessed time window."""
        ids=tuple(dict.fromkeys(str(i) for i in match_ids))
        if (team_a_id==team_b_id or type(best_of) is not int or not 0<=best_of<=99 or
                not isinstance(season,str) or len(season)>120 or not isinstance(title,str) or len(title)>120 or
                type(finished) is not bool or any(not re.fullmatch(r'[0-9]{1,20}',i) for i in ids)):
            raise ValueError('Проверьте команды, формат и карты серии.')
        if technical_winner_id is not None and (ids or technical_winner_id not in (team_a_id,team_b_id)):
            raise ValueError('Техническая победа без карт требует выбора одной из команд.')
        with self._lock,self._db:
            self._db.execute('BEGIN IMMEDIATE')
            teams={r['id'] for r in self._tournament_teams(tournament_id)}
            if {team_a_id,team_b_id}-teams:
                raise ValueError('Выберите две команды этого турнира.')
            maps={r['match_id']:r for r in self.series_maps(tournament_id)}
            for ident in ids:
                row=maps.get(ident)
                if not row or row['season']!=season or _pair(row)!={team_a_id,team_b_id}:
                    raise ValueError(f'Карта {ident} не подтверждена для этой пары и этапа.')
                if row['series_id'] not in (None,series_id):
                    raise ValueError(f'Карта {ident} уже находится в другой серии.')
            values=(tournament_id,season,title.strip(),team_a_id,team_b_id,best_of,int(finished),technical_winner_id)
            if series_id is None:
                series_id=self._db.execute('''INSERT INTO tournament_series
                    (tournament_id,season,title,team_a_id,team_b_id,best_of,finished,technical_winner_id)
                    VALUES(?,?,?,?,?,?,?,?)''',values).lastrowid
            else:
                if not self._db.execute('''UPDATE tournament_series SET tournament_id=?,season=?,title=?,team_a_id=?,
                    team_b_id=?,best_of=?,finished=?,technical_winner_id=? WHERE id=? AND tournament_id=?''',
                    (*values,series_id,tournament_id)).rowcount:
                    raise ValueError('Серия не найдена.')
                self._db.execute('DELETE FROM tournament_series_maps WHERE series_id=?',(series_id,))
            self._db.executemany('INSERT INTO tournament_series_maps VALUES(?,?,?)',
                ((ident,series_id,i) for i,ident in enumerate(ids,1)))
            return series_id

    def remove_series(self,tournament_id,series_id):
        """Remove only the grouping; the matches and statistics stay in history."""
        with self._lock,self._db:
            self._db.execute('DELETE FROM tournament_series WHERE tournament_id=? AND id=?',(tournament_id,series_id))
