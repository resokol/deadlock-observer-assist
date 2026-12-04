"""A playoff unfolds across seven simultaneous HUDs and independent match IDs."""
from collections import Counter
from copy import deepcopy
from stat_manager.history import HistoryStore
from stat_manager.multi_hud import MultiState
from stat_manager.final_queue import official_final
from stat_manager.tournament_exports import tournament_table,export_id
from stat_manager.export_profiles import profile_rows
from observer_assist.tournament_analytics import tournament_analytics
from observer_assist.hud_export import full_export
from stat_manager.hud_import import apply_hud_import


def game(mid,left,right,winner,*,seconds=1200,final=True,unknown=False,name_suffix=''):
    return {'matchId':str(mid),'status':'live','sampledAt':mid*100000+seconds*1000,
            'gameClock':f'{seconds//60:02d}:{seconds%60:02d}','matchEnded':final,
            'nativeMatchLive':not final,'final':final,'winningSide':winner if final else None,
            **({'finalEvidence':'native-visible-match-end','matchBinding':'native-lifecycle-v2'} if final else {}),
            'teams':[{'side':side,'players':[{
                **({} if unknown else {'accountId':str(team*100+i)}),
                'name':f'Team {team} Player {i}'+name_suffix,'heroId':i+1,
                'kills':team+i,'deaths':2,'assists':i+1,
                'heroDamage':1000*team+100*i,'objectiveDamage':50*i,'heroHealing':10*i,
                'souls':12000+1000*i}
                for i in range(1,7)]} for side,team in ((2,left),(3,right))]}


def test_seven_parallel_pairs_then_playoffs_swap_sides_and_repeat_ids(tmp_path):
    path=tmp_path/'history.sqlite'
    store=HistoryStore(path)
    cup=store.save_tournament('Playoffs')
    teams={i:store.save_team(cup,f'Team {i}',[str(i*100+n) for n in range(1,7)]) for i in range(1,16)}
    state=MultiState(tuple(f'http://127.0.0.1:{54000+i}/api/v1/stats?token=test' for i in range(8)),store,
                     season='Winter',tournament_provider=lambda:cup)
    rounds=[[(100+i,2*i-1,2*i,2 if i%2 else 3) for i in range(1,8)],
            [(201,4,1,3),(202,8,5,2),(203,9,12,2),(204,15,13,3)],
            [(301,8,1,3),(302,13,9,3)],[(401,9,1,3)]]
    # Test arbitrary opponent changes, both side orientations, and independent rounds.
    expected_games=Counter();expected_wins=Counter();expected_kills=Counter()
    now=0
    for round_games in rounds:
        now+=10
        for slot,(m,a,b,w) in enumerate(round_games,1):
            state.observe(slot,game(m,a,b,w,seconds=1000,final=False),now)
        mid,a,b,w=round_games[0]
        state.observe(8,game(mid,a,b,w,seconds=1000,final=False),now)
        state.reconcile(now)
        for slot,(m,a,b,w) in enumerate(reversed(round_games),1):
            # Keep the same source assignments, but finish in reverse order.
            original=len(round_games)-slot+1
            state.observe(original,game(m,a,b,w),now+1)
            state.reconcile(now+1)
            expected_games.update((a,b));expected_wins.update((a if w==2 else b,))
            for team in (a,b):
                for n in range(1,7):expected_kills[str(team*100+n)]+=team+n
        state.observe(8,game(mid,a,b,w),now+2);state.reconcile(now+2)
    expected_count=sum(len(r) for r in rounds)
    assert len(store.matches(tournament_id=cup))==expected_count
    assert all(len(m['players'])==12 for m in store.matches(tournament_id=cup))
    # A duplicate archived exact match must not add a second result.
    m,a,b,w=rounds[0][0]
    store.record_match(game(m,a,b,w),tournament_id=cup)
    assert len(store.matches(tournament_id=cup))==expected_count
    store.close()
    store=HistoryStore(path)
    try:
        summary={r['team_id']:r for r in store.team_summary(tournament_id=cup)}
        for t in expected_games:
            row=summary[teams[t]]
            assert row['matches']==expected_games[t] and row['wins']==expected_wins[t]
            assert row['losses']==expected_games[t]-expected_wins[t]
            assert row['win_rate']==100*expected_wins[t]/expected_games[t]
        players={r['account_id']:r for r in store.summary(tournament_id=cup)}
        assert players['101']['matches']==expected_games[1]
        assert players['101']['wins']==expected_wins[1]
        assert players['101']['avg_kills']==2
        assert players['101']['kda']==(2+2)/2
        rows=profile_rows(*tournament_table(store,export_id(cup,'broadcast')))
        assert next(r for r in rows if r['record_type']=='tournament')['matches']==expected_count
        assert next(r for r in rows if r['record_type']=='player' and r['account_id']=='101')['total_kills']==expected_kills['101']
        report=tournament_analytics(store.tournament_analytics_data(cup)[0])
        assert report['matches']==expected_count
        assert next(t for t in report['teams'] if t['id']==str(teams[1]))['wins']==expected_wins[1]
    finally:store.close()


def test_gold_analytics_includes_dsm_only_final_once(tmp_path):
    from test_hud_import import tournament
    store=HistoryStore(tmp_path/'db')
    gold=tournament()
    gold['teams'][1]['players'][0]['accountId']='22'
    assert apply_hud_import(store,full_export(None,tournaments=[gold]))['applied']
    cup=store.tournaments()[0]['id']
    frame={'matchId':'124','final':True,'winningSide':3,'gameClock':'20:00','teams':[
        {'side':2,'players':[{'name':'B updated','accountId':22,'heroId':3,'kills':4,'deaths':3,'assists':2}]},
        {'side':3,'players':[{'name':'A changed','accountId':11,'heroId':1,'kills':8,'deaths':2,'assists':3}]}]}
    store.record_match(frame,tournament_id=cup)
    assert len(store.matches(tournament_id=cup))==2
    projection=store.tournament_analytics_data(cup)[0]
    assert {m['id'] for m in projection['matches']}=={'123','124'}
    analytics=tournament_analytics(projection)
    assert analytics['matches']==2
    assert next(p for p in analytics['players'] if p['id']=='p-id')['matches']==2
    assert next(t for t in analytics['teams'] if t['id']=='a-id')['wins']==2
    assert store.hud_tournament_data(cup)==gold
    updated=deepcopy(gold)
    updated['matches'].append({'id':'124','left':'b-id','right':'a-id','winner':3,'durationSeconds':1200,
        'players':[{'playerId':'q-id','side':2,'hero':3,'kills':4,'deaths':3,'assists':2},
                   {'playerId':'p-id','side':3,'hero':1,'kills':8,'deaths':2,'assists':3}]})
    assert apply_hud_import(store,full_export(None,tournaments=[updated]))['applied']
    assert tournament_analytics(store.tournament_analytics_data(cup)[0])['matches']==2
    assert len(store.matches(tournament_id=cup))==2
    store.close()


def test_confirmed_account_after_nickname_change_never_duplicates_match_slot(tmp_path):
    store=HistoryStore(tmp_path/'db')
    cup=store.save_tournament('Cup')
    for team in (1,2):
        store.save_team(cup,f'Team {team}',[str(team*100+i) for i in range(1,7)])
    store.record_match(game(41,1,2,2,seconds=500,final=False,unknown=True),tournament_id=cup)
    store.record_match(game(41,1,2,2,name_suffix=' changed'),tournament_id=cup)
    match=store.matches(tournament_id=cup)[0]
    assert len(match['players'])==12
    assert all(p['account_id'] for p in match['players'])
    assert len(store.summary(tournament_id=cup))==12
    store.close()


def test_weighted_kda_and_healing_match_history(tmp_path):
    store=HistoryStore(tmp_path/'db')
    cup=store.save_tournament('Cup')
    for team in (1,2):
        store.save_team(cup,f'Team {team}',[str(team*100+i) for i in range(1,7)])
    first=game(41,1,2,2)
    second=game(42,2,1,3)
    second['teams'][1]['players'][0].update(kills=10,deaths=1,assists=0,heroHealing=50)
    for frame in (first,second):
        store.record_match(frame,tournament_id=cup)
    row=next(r for r in store.summary(tournament_id=cup) if r['account_id']=='101')
    report=tournament_analytics(store.tournament_analytics_data(cup)[0])
    p=next(p for p in report['players'] if p['id'].endswith('account:101'))
    assert row['kda']==14/3
    assert p['metrics']['kda']['value']==row['kda']
    assert p['metrics']['heroHealing']['value']==30
    store.close()


def test_thirteen_official_only_games_join_same_tournament(tmp_path):
    import time
    from stat_manager.final_queue import FinalMatchQueue
    store=HistoryStore(tmp_path/'db')
    cup=store.save_tournament('Cup')
    for team in range(1,27):
        store.save_team(cup,f'Team {team}',[str(team*100+i) for i in range(1,7)])
    def fetch(mid):
        left,right=2*int(mid)-1,2*int(mid)
        return {'match_info':{'match_id':int(mid),'duration_s':1200,'match_outcome':0,
            'winning_team':0,'start_time':1700000000,'players':[
                {'account_id':team*100+i,'hero_id':i,'team':side,'player_slot':side*6+i-1,
                 'stats':[{'time_stamp_s':1200,'kills':team+i,'deaths':2,'assists':i+1,
                           'net_worth':10000,'player_damage':10000,'boss_damage':100,'player_healing':20}]}
                for side,team in enumerate((left,right)) for i in range(1,7)]}}
    queue=FinalMatchQueue(tuple(map(str,range(1,14))),store,lambda *v:None,
        fetch=fetch,profiles=lambda accounts:{str(x):f'Name {x}' for x in accounts},
        tournament_provider=lambda:cup,season='Qualification')
    try:
        end=time.monotonic()+5
        while len(queue.done)<13 and time.monotonic()<end:
            queue.step()
            time.sleep(.02)
        assert len(queue.done)==13
        assert len(store.matches(tournament_id=cup))==13
        assert all(len(m['players'])==12 for m in store.matches(tournament_id=cup))
        # Later HUD confirmation of the same completed game cannot count twice.
        store.record_match(game(1,1,2,2),tournament_id=cup,season='Playoffs')
        assert store.matches(match_id='1')[0]['season']=='Qualification'
        assert tournament_analytics(store.tournament_analytics_data(cup)[0])['matches']==13
        assert sum(t['wins'] for t in store.team_summary(tournament_id=cup))==13
        assert len(store.summary(tournament_id=cup))==156
        from observer_assist.dsm_overlay_history import encode_history,decode_history,reporting_history
        from observer_assist.tournaments import TournamentHistory,history_key
        data=decode_history(encode_history(store.tournament_analytics_data(cup)[0]))
        history=reporting_history(data,TournamentHistory(None))
        assert tournament_analytics(history.data)['matches']==13
        # Alt+2 and Alt+3 consume this exact same player history, regardless
        # of which hero or side the registered player uses next.
        player={'name':'New Nick','accountId':'101','heroId':17}
        stats={'teams':[{'side':3,'players':[player]}]}
        row=history.history(stats)[history_key(player)]
        assert row['matches']==1 and row['winRate']==1 and row['avgHeroDamage']==1100
        assert history.history({'teams':[{'side':3,'players':[{'name':'Name 101','heroId':17}]}]})=={}
        assert reporting_history(data,TournamentHistory({'id':'other','name':'Other','teams':[],'matches':[]})) is None
        # The network reporting feed contains all 13 games and 156 players.
        rows=profile_rows(*tournament_table(store,export_id(cup,'broadcast')))
        assert sum(r['record_type']=='match' for r in rows)==13
        assert sum(r['record_type']=='match_player' for r in rows)==156
        from observer_assist.panorama_hud_mode import PanoramaTelemetryServer
        server=PanoramaTelemetryServer(port=0)
        try:
            local=TournamentHistory({'id':'local','name':'Cup','teams':[],'matches':[]})
            server.set_tournament_history(local)
            server.set_hero_history_enabled(True)
            server.set_dsm_overlay_history(data)
            frame={'gameClock':'10:00','selected':{'player':'New Nick'},'teams':[
                {'side':2,'players':[{'name':'Opponent','_accountId':201,'heroId':4}]},
                {'side':3,'players':[{'name':'New Nick','_accountId':101,'heroId':17}]}]}
            server.publish(frame,match_id='999')
            assert server.tournament_analytics()['matches']==13
            assert server.hero_stats()['teams'][1]['players'][0]['history']['matches']==1
            assert server.player_card()['player']['history']['avgHeroDamage']==1100
            # The imported qualification data must never get sent back as
            # canonical HUD Gold records or change the active game data.
            assert server.tournament_sync_snapshot()['tournaments']==[local.data]
            assert server.stats()['matchId']=='999'
            server.set_dsm_overlay_history(None)
            assert server.tournament_analytics()['matches']==0
            store.record_match(game(99,1,3,2),tournament_id=cup,season='Playoffs')
            qualification=decode_history(encode_history(store.tournament_analytics_data(cup)[0],season='Qualification'))
            assert len(qualification['matches'])==13
            from stat_manager.tournament_exports import season_export_id
            qualified=profile_rows(*tournament_table(store,season_export_id('Qualification')))
            assert next(r for r in qualified if r['record_type']=='season')['matches']==13
            assert sum(r['record_type']=='player' and r['section']=='aggregate' for r in qualified)==156
            assert len(store.matches(tournament_id=cup))==14
        finally:
            server.close()
    finally:
        queue.close()
        store.close()


def test_thirteen_huds_with_repeated_match_and_stage(tmp_path):
    store=HistoryStore(tmp_path/'db')
    cup=store.save_tournament('EMD.ONE CUP 2026')
    for t in range(1,27):
        store.save_team(cup,f'Team {t}',[str(t*100+i) for i in range(1,7)])
    state=MultiState(tuple(f'http://127.0.0.1:{54000+i}/api/v1/stats?token=test' for i in range(14)),
        store,season='Qualification',tournament_provider=lambda:cup)
    try:
        for n in range(1,14):
            state.observe(n,game(n,2*n-1,2*n,2,seconds=1000,final=False),0)
        state.observe(14,game(1,1,2,2,seconds=1000,final=False),0)
        state.reconcile(0)
        assert len(state.matches)==13
        assert state.primary(1) and not state.primary(14)
        for n in range(13,0,-1):
            state.observe(n,game(n,2*n-1,2*n,2),1)
            state.reconcile(1)
        state.observe(14,game(1,1,2,2),2)
        state.reconcile(2)
        assert len(store.matches(tournament_id=cup))==13
        assert len(store.summary(tournament_id=cup))==156
        assert sum(t['wins'] for t in store.team_summary(tournament_id=cup))==13
        assert len(store.matches(season='Qualification'))==13
    finally:
        store.close()
