"""Durable exact-match HUD roster/side mapping, independent of match results."""
from collections import Counter
import json


def _one(db, sql, args):
    return db.execute(sql, args).fetchone()


def _protected(db, match_id):
    return bool(_one(db, '''SELECT 1 FROM history_local_changes WHERE match_id=?
        UNION ALL SELECT 1 FROM history_cleared_matches WHERE match_id=?
        UNION ALL SELECT 1 FROM tournament_result_outbox WHERE match_id=?''', (match_id,)*3))


def _canonical(db, match_id, tournament_id):
    row = _one(db, 'SELECT payload FROM hud_gold_tournaments WHERE local_id=?', (tournament_id,))
    return next((m for m in json.loads(row['payload'])['matches'] if m['id']==match_id),None) if row else None


def save_context(store, context):
    db=store._db
    ident=context['match_id']; source=context['tournament_id']
    if _protected(db,ident):
        return
    tournament=_one(db,'SELECT local_id FROM hud_gold_tournaments WHERE source_id=?',(source,))
    teams=[_one(db,'SELECT local_id FROM hud_gold_teams WHERE tournament_id=? AND source_id=?',
                (source,context[key])) for key in ('left_team_id','right_team_id')]
    if not tournament or not all(teams):
        raise ValueError('Контекст HUD не сопоставлен с локальным турниром.')
    pair=(tournament['local_id'],*(team['local_id'] for team in teams))
    if _canonical(db,ident,pair[0]):
        return  # confirmed Gold results, not the live context, own this match
    original=_one(db,'SELECT * FROM hud_live_match_context WHERE match_id=?',(ident,))
    if original:
        prior=tuple(original[k] for k in ('tournament_id','amber_team_id','sapphire_team_id'))
        saved=_one(db,'SELECT final FROM matches WHERE match_id=?',(ident,))
        if prior!=pair and saved and saved['final']:
            raise ValueError('Контекст завершённого матча HUD изменился: '+ident)
        if prior==pair:
            # A transient missing identity must not unbind a previously
            # verified observation; a contradictory slot is not evidence.
            prior_players=json.loads(original['players'])
        else:
            prior_players=[]
    else:
        prior_players=[]
    # A spectator reorder can move the same verified hero/account to another
    # slot. Keep only nonconflicting old observations; a conflicting account
    # or hero is no longer evidence for either mapping, not a sync failure.
    incoming=context['players']
    def hero(p): return p['side'],p['hero_id']
    def slot(p): return p['side'],p['slot']
    def person(p): return p['account_id']
    def contradiction(a,b):
        return ((hero(a)==hero(b) and person(a)!=person(b)) or
                (person(a)==person(b) and hero(a)!=hero(b)))
    eligible=[p for p in incoming if not any(contradiction(p,old) for old in prior_players)]
    kept=[old for old in prior_players if not any(
        slot(old)==slot(p) or hero(old)==hero(p) or person(old)==person(p) for p in incoming)]
    players=kept+eligible
    db.execute('''INSERT INTO hud_live_match_context VALUES(?,?,?,?,?)
        ON CONFLICT(match_id) DO UPDATE SET tournament_id=excluded.tournament_id,
        amber_team_id=excluded.amber_team_id,sapphire_team_id=excluded.sapphire_team_id,players=excluded.players''',
        (ident,*pair,json.dumps(players,ensure_ascii=False)))
    bind_recorded_match(store,ident)


def bind_recorded_match(store, match_id):
    """Use only source-selected side IDs and exact known account/hero/slot."""
    db=store._db
    ctx=_one(db,'SELECT * FROM hud_live_match_context WHERE match_id=?',(match_id,))
    if not ctx or _protected(db,match_id) or not _one(db,'SELECT 1 FROM matches WHERE match_id=?',(match_id,)):
        return
    prior=_one(db,'SELECT * FROM tournament_matches WHERE match_id=?',(match_id,))
    canonical=_canonical(db,match_id,prior['tournament_id']) if prior else None
    if canonical:
        # Confirmed canonical match owns its historical pair/participants.
        return
    pair=tuple(ctx[k] for k in ('tournament_id','amber_team_id','sapphire_team_id'))
    db.execute('''INSERT INTO tournament_matches VALUES(?,?,?,?,1)
        ON CONFLICT(match_id) DO UPDATE SET tournament_id=excluded.tournament_id,
        amber_team_id=excluded.amber_team_id,sapphire_team_id=excluded.sapphire_team_id,manual=1''',(match_id,*pair))
    rows=db.execute('''SELECT r.*,p.account_id FROM player_results r JOIN players p USING(identity)
        WHERE match_id=?''',(match_id,)).fetchall()
    heroes=Counter((r['side'],r['hero_id']) for r in rows)
    for p in json.loads(ctx['players']):
        key=(p['side'],str(p['hero_id']))
        if heroes[key]!=1:
            continue
        matches=[r for r in rows if (r['side'],r['slot'],r['hero_id'])==(p['side'],p['slot'],str(p['hero_id']))]
        if len(matches)!=1:
            continue
        raw=matches[0]; target='account:'+p['account_id']
        if raw['account_id'] is not None or not raw['identity'].startswith('unknown:'):
            continue
        if _one(db,'SELECT 1 FROM player_results WHERE match_id=? AND identity=?',(match_id,target)):
            continue
        if not _one(db,'SELECT 1 FROM players WHERE identity=? AND account_id=?',(target,p['account_id'])):
            continue
        db.execute('''INSERT OR IGNORE INTO hud_unidentified_results(match_id,identity,payload,confirmed_identity)
            VALUES(?,?,?,?)''',(match_id,raw['identity'],json.dumps(dict(raw),ensure_ascii=False),target))
        db.execute('UPDATE player_results SET identity=? WHERE match_id=? AND identity=?',
                   (target,match_id,raw['identity']))
        db.execute('INSERT OR IGNORE INTO nicknames VALUES(?,?)',(target,raw['name']))


def context_accounts(store, match_id, records):
    """Supply account IDs only for unique numeric heroes at matching slots."""
    db=store._db
    ctx=_one(db,'SELECT players FROM hud_live_match_context WHERE match_id=?',(match_id,))
    if not ctx or _protected(db,match_id):
        return {}
    heroes=Counter((side,p.get('heroId')) for side,slot,p in records if type(p.get('heroId')) is int)
    bindings={(p['side'],p['slot'],p['hero_id']):p['account_id'] for p in json.loads(ctx['players'])}
    result={}
    for side,slot,p in records:
        hero=p.get('heroId')
        if type(hero) is not int or heroes[(side,hero)]!=1 or (side,slot,hero) not in bindings:
            continue
        account=bindings[(side,slot,hero)]
        known=db.execute('''SELECT p.account_id FROM player_results r JOIN players p USING(identity)
                             WHERE r.match_id=? AND r.side=? AND r.hero_id=? AND p.account_id IS NOT NULL''',
                         (match_id,side,str(hero))).fetchall()
        if not any(row['account_id']!=account for row in known):
            result[side,slot]=account
    return result


def replaceable_live_assignment(db, match_id, assigned):
    """A verified Gold result may replace earlier live-only pairing."""
    if not assigned or _protected(db,match_id):
        return False
    ctx=_one(db,'SELECT * FROM hud_live_match_context WHERE match_id=?',(match_id,))
    keys=('tournament_id','amber_team_id','sapphire_team_id')
    return bool(ctx and all(ctx[k]==assigned[k] for k in keys))
