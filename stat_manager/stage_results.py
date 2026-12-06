"""Reviewable, stage-scoped advancement independent of played-map statistics."""
from collections import Counter
import json

STAGE_SCHEMA = """
CREATE TABLE IF NOT EXISTS tournament_stage_results (
    tournament_id INTEGER NOT NULL REFERENCES tournaments(id) ON DELETE CASCADE,
    season TEXT NOT NULL,
    payload TEXT NOT NULL,
    PRIMARY KEY(tournament_id,season)
);
"""
RULES = ('undefeated','knockout','decisive','top','threshold')


class StageResults:
    def journal_stages(self, tournament_id):
        with self._lock:
            return [r[0] for r in self._db.execute("""
                SELECT season FROM matches m JOIN tournament_matches tm USING(match_id) WHERE tm.tournament_id=?
                UNION SELECT season FROM tournament_series WHERE tournament_id=?
                UNION SELECT season FROM match_intake_context WHERE tournament_id=?
                UNION SELECT season FROM tournament_stage_results WHERE tournament_id=?
                ORDER BY season
            """, (tournament_id,)*4)]

    def saved_stage_result(self, tournament_id, season):
        with self._lock:
            row = self._db.execute('SELECT payload FROM tournament_stage_results WHERE tournament_id=? AND season=?',
                                   (tournament_id,season)).fetchone()
            return json.loads(row[0]) if row else None

    def confirmed_stage_cohorts(self,tournament_id):
        """Historical advancement is per confirmed stage, not current status."""
        with self._lock:
            valid={r['id'] for r in self.team_statuses(tournament_id)}
            rows=[]
            for raw in self._db.execute('SELECT season,payload FROM tournament_stage_results WHERE tournament_id=? ORDER BY season',(tournament_id,)):
                result=json.loads(raw['payload'])
                ids={r['team_id'] for r in result['rows'] if r['outcome']=='advanced'} & valid
                rows.append({'season':raw['season'],'team_ids':ids,
                             'qualification':bool(result['settings'].get('qualification'))})
            return rows

    def advanced_team_ids(self,tournament_id,stage_key):
        from observer_assist.dsm_overlay_history import stage_scope_key
        return next((r['team_ids'] for r in self.confirmed_stage_cohorts(tournament_id)
                     if stage_scope_key(r['season'])==stage_key),set())

    def stage_scope_name(self,tournament_id,stage_key):
        from observer_assist.dsm_overlay_history import stage_scope_key
        return next((stage for stage in self.journal_stages(tournament_id)
                     if stage_scope_key(stage)==stage_key),None)

    def stage_result_preview(self, tournament_id, season, *, rule='knockout', bo1=False,
                             top=8, wins=2, losses=2, decisive=None, qualification=False):
        """Count each confirmed series once; unlinked maps only by explicit BO1 rule.

        No guesses based on side, name, time window, or a fixed bracket template.
        Unsettled matches, ambiguous boundaries and contradictory results block confirmation.
        """
        from .series_journal import _pair, _winner
        if rule not in RULES or min(top,wins,losses)<1 or not isinstance(season,str):
            raise ValueError('Invalid stage rule.')
        with self._lock:
            if not any(t['id']==tournament_id for t in self.tournaments()):
                raise ValueError('Tournament not found.')
            teams={t['id']:t['name'] for t in self.team_statuses(tournament_id)}
            matches=self.matches(tournament_id=tournament_id,season=season,include_incomplete=True)
            series=[s for s in self.tournament_series(tournament_id) if s['season']==season]
            linked={mid for s in series for mid in s['match_ids']}
            participants=set()
            encounters=[]
            blockers=[]
            def encounter(key,a,b,winner,technical=False,score=None,played_at=None):
                if not (a in teams and b in teams and a!=b and winner in (a,b)):
                    blockers.append(('match',key))
                    return
                participants.update((a,b))
                encounters.append({'key':key,'a':a,'b':b,'winner':winner,'technical':technical,
                                   'score':score,'played_at':played_at})
            for s in series:
                a,b=s['team_a_id'],s['team_b_id']
                participants.update((a,b))
                if s['status'] not in ('finished','technical') or not s['winner_team_id']:
                    blockers.append(('series',str(s['id'])))
                else:
                    times=[m['played_at'] for m in matches if m['match_id'] in s['match_ids'] and m['played_at']]
                    encounter('s:'+str(s['id']),a,b,s['winner_team_id'],s['status']=='technical',
                              [s['score_a'],s['score_b']],max(times) if times else None)
            for m in matches:
                mid=m['match_id']
                pair=_pair(m)
                if pair:
                    participants.update(pair)
                if not m['final'] or not pair or not _winner(m):
                    blockers.append(('match',mid))
                elif mid not in linked:
                    if bo1:
                        encounter('m:'+mid,m['amber_team_id'],m['sapphire_team_id'],_winner(m),
                                  played_at=m['played_at'])
                    else:
                        blockers.append(('ungrouped',mid))
            # Queued IDs without a final are not necessarily represented in matches().
            for row in self._db.execute("""SELECT i.match_id,m.match_id AS saved_match FROM match_intake_context i
                LEFT JOIN matches m USING(match_id)
                WHERE i.tournament_id=? AND i.season=? AND (m.match_id IS NULL OR m.final=0)
                AND NOT EXISTS(SELECT 1 FROM history_local_changes c WHERE c.match_id=i.match_id AND c.action='hidden')
                AND NOT EXISTS(SELECT 1 FROM history_cleared_matches c WHERE c.match_id=i.match_id)
                ORDER BY i.match_id""",(tournament_id,season)):
                blockers.append(('queue' if row['saved_match'] is None else 'match',row['match_id']))
            blockers=list(dict.fromkeys(blockers))
            encounters.sort(key=lambda e:(e['played_at'] is None,e['played_at'] or 0,e['key']))
            counts={i:Counter() for i in participants if i in teams}
            for e in encounters:
                winner=e['winner'];loser=e['b'] if winner==e['a'] else e['a']
                counts[winner]['wins']+=1;counts[loser]['losses']+=1
                if e['technical']:
                    counts[winner]['tech_wins']+=1;counts[loser]['tech_losses']+=1
            outcomes={i:'pending' for i in counts}
            reasons=[]
            selected=[]
            if not encounters:
                reasons.append('no_results')
            elif rule=='undefeated':
                # Some events allow repeat attempts even after a defeat. A
                # qualifying team must have at least one win and zero losses
                # across the selected stage, including technical results.
                for i,c in counts.items():
                    outcomes[i]='eliminated' if c['losses'] else 'advanced' if c['wins'] else 'pending'
            elif rule=='knockout':
                # A team may win several rounds then lose; a previous win is not advancement.
                if any(c['losses']>1 for c in counts.values()):
                    reasons.append('multiple_losses')
                # For chronological real games detect participation after a loss.
                eliminated=set()
                for e in encounters:
                    if e['played_at'] is None:continue
                    if eliminated.intersection((e['a'],e['b'])):
                        if 'after_loss' not in reasons:reasons.append('after_loss')
                    eliminated.add(e['b'] if e['winner']==e['a'] else e['a'])
                for i,c in counts.items():
                    outcomes[i]='eliminated' if c['losses'] else 'advanced' if c['wins'] else 'pending'
            elif rule=='decisive':
                keys={e['key'] for e in encounters}
                usage=Counter(t for e in encounters for t in (e['a'],e['b']))
                selected=list(dict.fromkeys(decisive if decisive is not None else
                                            ([e['key'] for e in encounters] if all(n==1 for n in usage.values()) else [])))
                chosen=[e for e in encounters if e['key'] in selected]
                if not chosen or set(selected)-keys:
                    reasons.append('choose_decisive')
                elif len({t for e in chosen for t in (e['a'],e['b'])})!=2*len(chosen):
                    reasons.append('overlap_decisive')
                else:
                    winners={e['winner'] for e in chosen}
                    outcomes={i:'advanced' if i in winners else 'eliminated' for i in counts}
            elif rule=='top':
                order=sorted(counts,key=lambda i:-counts[i]['wins'])
                if top>=len(order):
                    reasons.append('top_too_large')
                elif counts[order[top-1]]['wins']==counts[order[top]]['wins']:
                    reasons.append('tie')
                else:
                    outcomes={i:'advanced' if i in order[:top] else 'eliminated' for i in counts}
            else:
                for i,c in counts.items():
                    reached=c['wins']>=wins
                    failed=c['losses']>=losses
                    if reached!=failed:
                        outcomes[i]='advanced' if reached else 'eliminated'
            if any(o=='pending' for o in outcomes.values()):
                reasons.append('pending_teams')
            if counts and not any(o=='advanced' for o in outcomes.values()):
                reasons.append('no_advanced')
            rows=[{'team_id':i,'name':teams[i],
                   **{key:c[key] for key in ('wins','losses','tech_wins','tech_losses')},
                   'outcome':outcomes[i]} for i,c in counts.items()]
            rows.sort(key=lambda r:(-r['wins'],r['losses'],r['name'].casefold(),r['team_id']))
            settings={'rule':rule,'bo1':bool(bo1),'top':top,'wins':wins,'losses':losses,
                      'decisive':selected if rule=='decisive' else None,'qualification':bool(qualification)}
            return {'season':season,'settings':settings,'rows':rows,'encounters':encounters,
                    'blockers':[list(x) for x in blockers],'reasons':reasons,
                    'unplayed':len(set(teams)-participants)}

    def confirm_stage_result(self,tournament_id,preview):
        """Recompute in the same write transaction before committing the displayed decision."""
        season=preview['season']
        with self._lock,self._db:
            self._db.execute('BEGIN IMMEDIATE')
            current=self.stage_result_preview(tournament_id,season,**preview['settings'])
            if current!=preview or current['reasons'] or current['blockers']:
                raise ValueError('Stage results changed or have unresolved matches.')
            self._db.execute('''INSERT INTO tournament_stage_results VALUES(?,?,?)
                ON CONFLICT(tournament_id,season) DO UPDATE SET payload=excluded.payload''',
                (tournament_id,season,json.dumps(current,ensure_ascii=False,sort_keys=True)))
            if current['settings']['qualification']:
                # Qualification membership stays valid during later rounds.
                # A later stage outcome must never erase it from historical HUD ranks.
                existing={t['id']:t['status'] for t in self.team_statuses(tournament_id)}
                for row in current['rows']:
                    ident=row['team_id']
                    status=('main' if existing.get(ident)=='main' else 'qualified') if row['outcome']=='advanced' else 'eliminated'
                    self._db.execute('''INSERT INTO tournament_team_status VALUES(?,?,?)
                        ON CONFLICT(tournament_id,team_id) DO UPDATE SET status=excluded.status''',
                        (tournament_id,ident,status))
            return current
