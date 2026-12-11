import time
from threading import Event
from types import SimpleNamespace
from pathlib import Path
import pytest

from stat_manager.multi_hud import MultiState, hud_urls, run_parallel
from stat_manager.history import HistoryStore
from stat_manager.tournament_exports import tournament_table
from stat_manager.export_profiles import profile_rows, DEFAULT_PROFILE
from stat_manager.final_queue import official_final, FinalMatchQueue, match_ids


def frame(mid,seconds=10,stamp=1000,final=False,offset=0):
    return {'matchId':str(mid),'status':'live','gameClock':f'{seconds//60:02d}:{seconds%60:02d}',
            'sampledAt':stamp,'nativeMatchLive':not final,'matchEnded':final,'final':final,
            'winningSide':2 if final else None,
            'teams':[{'side':side,'players':[{'name':f'Player {mid} {side} {i}',
                'accountId':int(mid)*100+side*10+i,'heroId':i+1,'kills':seconds+offset,'deaths':1,'assists':2}
                      for i in range(2)]} for side in (2,3)]}


def urls(n):
    return tuple(f'http://192.168.1.{i}:53558/api/v1/stats?token=test' for i in range(1,n+1))


def test_seven_matches_and_duplicate_hud_are_independent(tmp_path):
    store=HistoryStore(tmp_path/'history.db')
    state=MultiState(urls(8),store)
    for slot in range(1,8):
        state.observe(slot,frame(slot),0)
    state.observe(8,frame(1,offset=5),0)
    state.reconcile(0);state.select(1)
    assert len(state.matches)==7
    assert state.primary(1) and not state.primary(8)
    assert len(store.matches(include_incomplete=True))==7
    assert {r['kills'] for r in store.matches(match_id='1',include_incomplete=True)[0]['players']}=={10}
    published=state.publication(0)
    assert published['sources'][7]['conflict']
    assert published['tables']['hud-1-live-players']==published['tables']['hud-8-live-players']
    assert len(published['live_frames'])==7
    state.select(4)
    assert state.publication(0)['match_id']=='4' and store.broadcast_match_id()=='4'
    state.observe(1,frame(1,30,3000,True),2);state.reconcile(2)
    assert profile_rows(*tournament_table(store,'hud-1-final-players'))[0]['match_id']=='1'
    assert profile_rows(*tournament_table(store,'hud-8-final-players'))[0]['match_id']=='1'
    assert profile_rows(*tournament_table(store,'match-current-final-players'))==[]
    state.observe(1,frame(9,1,4000),3);state.reconcile(3)
    assert profile_rows(*tournament_table(store,'hud-1-final-players'))==[]
    assert profile_rows(*tournament_table(store,'hud-8-final-players'))[0]['match_id']=='1'
    assert len(store.matches(include_incomplete=True))==8
    store.close()


def test_sticky_primary_failover_rejects_older_backup_and_cross_clock_skew(tmp_path):
    store=HistoryStore(tmp_path/'db')
    s=MultiState(urls(2),store)
    s.observe(1,frame(11,20,20000),0);s.observe(2,frame(11,19,10000),0);s.reconcile(0)
    assert s.primary(1)
    s.observe(1,None,7);s.observe(2,frame(11,19,11000),7);s.reconcile(7)
    assert s.matches['11'].capture.state.clock==20 and not s.primary(2)
    s.observe(2,frame(11,21,12000),8);s.reconcile(8)
    assert s.primary(2) and s.matches['11'].capture.state.clock==21
    s.observe(1,frame(11,22,22000),9);s.reconcile(9)
    assert s.primary(2) # no flapping on recovered primary
    s.observe(2,frame(11,23,13000),10);s.reconcile(10)
    assert s.matches['11'].capture.state.clock==23
    assert len(store.matches(include_incomplete=True))==1
    store.close()


def test_source_links_require_explicit_local_urls_and_dedup():
    assert hud_urls(urls(1)[0],urls(1)[0]+'\n'+urls(2)[1])==urls(2)
    with pytest.raises(ValueError):hud_urls('https://example.com/stats','')
    assert match_ids('001 2,2;3\n4')==('1','2','3','4')
    assert len(match_ids(' '.join(map(str,range(1,1001)))))==1000


def metadata(mid,duration=120):
    return {'match_info':{'match_id':int(mid),'duration_s':duration,'match_outcome':0,'winning_team':1,
        'start_time':1700000000,'players':[{'account_id':int(mid)*10+side+1,'hero_id':1+side,'team':side,
                                           'player_slot':side*6,'kills':4,'stats':[
            {'time_stamp_s':duration,'kills':7,'deaths':2,'assists':4,'net_worth':1234,
             'player_damage':9876,'boss_damage':567,'player_healing':432,'self_healing':123,
             'shots_hit':30,'shots_missed':10,'hero_bullets_hit':20,'hero_bullets_hit_crit':5}]}
          for side in (0,1)]}}


def test_official_final_only_exact_id_terminal_stats_and_real_names():
    doc=metadata('20')
    assert official_final(doc,'21') is None
    doc['match_info']['players'][0]['stats'][0]['time_stamp_s']=119
    assert official_final(doc,'20') is None
    result=official_final(metadata('20'),'20',names={'201':'Full Name'},decoder_names={('202',3,'2'):'Match name'})
    assert result['winningSide']==3 and result['matchEnded'] and result['finalEvidence']=='official-completed-match'
    p=result['teams'][0]['players'][0]
    assert (p['name'],p['kills'],p['heroDamage'],p['objectiveDamage'],p['heroHealing'])==('Full Name',7,9876,567,432)
    assert result['teams'][1]['players'][0]['name']=='Match name'
    assert p['accuracy']==.75


def test_final_queue_bounded_no_hud_duplicate_and_all_requested_complete(tmp_path):
    store=HistoryStore(tmp_path/'db')
    called=[];events=[]
    def fetch(ident):
        called.append(ident)
        return metadata(ident)
    queue=FinalMatchQueue(tuple(map(str,range(1,9))),store,lambda *v:events.append(v),
                          fetch=fetch,profiles=lambda accounts:{str(x):f'Name {x}' for x in accounts})
    try:
        end=time.monotonic()+3
        while len(queue.done)<7 and time.monotonic()<end:
            queue.step(blocked={'8'})
            assert len(queue.pending)<=3
            time.sleep(.02)
        assert len(queue.done)==7 and '8' not in called
        assert len(store.matches())==7
        assert len(store.final_matches())==7
        assert store.broadcast_match_id()=='7' or store.broadcast_match_id() in set(queue.done)
    finally:
        queue.close();store.close()


def test_real_http_scheduler_eight_huds_only_seven_collectors(tmp_path,monkeypatch):
    import json
    from collections import Counter
    from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
    from threading import Lock,Thread
    from stat_manager.multi_hud import run_parallel
    # This scenario checks a steady-state standby, not a stale-source
    # handover (covered by separate tests). Hosted runner pauses must not
    # expire a healthy synthetic HUD while seven collectors are starting.
    monkeypatch.setattr('stat_manager.multi_hud.FRESH_SECONDS',30.0)
    counts=Counter();guard=Lock();state={i:frame(i if i<8 else 1) for i in range(1,9)}
    servers=[];threads=[]
    def handler(slot):
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*_):pass
            def do_GET(self):
                path=self.path.split('?')[0]
                with guard:
                    counts[(slot,path)]+=1
                    current=dict(state[slot])
                    # Every real live probe has a progressing observation
                    # timestamp; an identical frozen fixture is a stale feed.
                    current['sampledAt']=time.monotonic_ns()//1_000_000
                if path.endswith('/final-matches') or path.endswith('/intermediate-matches'):
                    data={'version':1,'archiveId':'a'*32,'nextCursor':0,'records':[]}
                elif path.endswith('/pov/match'):
                    data={'panorama_match_id':current['matchId']}
                elif path.endswith('/stats/all'):
                    data={'matchId':current['matchId'],'match':current}
                elif path.endswith('/overlays'):
                    data={'stats':current}
                else:
                    data=current
                raw=json.dumps(data).encode()
                self.send_response(200);self.send_header('Content-Length',str(len(raw)))
                self.send_header('Content-Type','application/json');self.end_headers();self.wfile.write(raw)
        return Handler
    for slot in range(1,9):
        server=ThreadingHTTPServer(('127.0.0.1',0),handler(slot));servers.append(server)
        t=Thread(target=server.serve_forever,daemon=True);t.start();threads.append(t)
    sources=tuple(f'http://127.0.0.1:{s.server_port}/api/v1/stats?token=test' for s in servers)
    args=SimpleNamespace(hud_sources=sources,template=None,hidden_king_side=3,sheet=None,csv=None,
                          archive=tmp_path/'snapshots.jsonl',archive_interval=5,archive_limit=1024*1024,
                          archive_compress=False,tournament_sync=False,profile_provider=lambda:DEFAULT_PROFILE)
    store=HistoryStore(tmp_path/'db')
    stop=Event();publications=[];failures=[];selected=[1]
    def run():
        try:
            run_parallel(args,store,stop,lambda kind,value:publications.append(value) if kind=='multi_state' else None,
                         selection=lambda:selected[0],tournament_provider=lambda:0,season='')
        except BaseException as exc:
            failures.append(exc)
    work=Thread(target=run);work.start()
    try:
        end=time.monotonic()+15
        while time.monotonic()<end and (len(store.matches(include_incomplete=True))<7 or
                not publications or not all(s.get('matchId') for s in publications[-1]['sources'])):
            time.sleep(.05)
        assert len(store.matches(include_incomplete=True))==7
        # Seven distinct finals in the same DSM session. A standby can only get
        # the lightweight probe, never a separate archive/detail download.
        with guard:
            for slot in range(1,9):
                state[slot]=frame(slot if slot<8 else 1,30,3000,True)
        end=time.monotonic()+15
        while time.monotonic()<end and len(store.matches())<7:
            time.sleep(.05)
        assert len(store.matches())==7
        selected[0]=7
        end=time.monotonic()+2
        while time.monotonic()<end and (not publications or publications[-1]['match_id']!='7'):
            time.sleep(.05)
        assert publications[-1]['match_id']=='7'
        # Arrival order of the two first probes may choose either source as owner.
        owner=publications[-1]['sources'][0]['primary']
        standby=8 if owner==1 else 1
        with guard:
            assert all(path=='/api/v1/stats' for (slot,path) in counts if slot==standby),counts
    finally:
        stop.set();work.join(8)
        for server in servers:server.shutdown();server.server_close()
        store.close()
    assert not work.is_alive() and not failures


def test_seven_optional_decoders_stop_on_official_final(tmp_path):
    from threading import Lock
    store=HistoryStore(tmp_path/'db')
    ready=Event();started=set();stopped=set();lock=Lock()
    def fetch(ident):
        return metadata(ident) if ready.is_set() else {'match_info':{}}
    def decode(ident,receive,stop):
        with lock: started.add(ident)
        receive({'type':'snapshot','matchId':ident,'players':[
            {'name':f'Actual match nick {ident}','accountId':int(ident)*10+1,'team':2,'heroId':1}]})
        stop.wait(5)
        with lock: stopped.add(ident)
    queue=FinalMatchQueue(tuple(map(str,range(1,8))),store,lambda *_:None,
                          decoders=7,fetch=fetch,profiles=lambda a:{},decode=decode)
    try:
        end=time.monotonic()+4
        while len(started)<7 and time.monotonic()<end:
            queue.step()
            time.sleep(.02)
        assert len(started)==7 and len(queue.decoders)==7
        assert store.matches()==[] # decoder activity never means final
        ready.set()
        now=time.monotonic()+200
        end=time.monotonic()+4
        while len(queue.done)<7 and time.monotonic()<end:
            queue.step(now)
            time.sleep(.02)
        assert len(store.matches())==7 and len(queue.done)==7
        assert store.matches(match_id='1')[0]['players'][0]['name']=='Actual match nick 1'
    finally:
        queue.close();store.close()
    assert stopped==started


def test_thirteen_official_finals_and_add_round_without_restart(tmp_path):
    from queue import SimpleQueue
    db=HistoryStore(tmp_path/'db')
    event=db.save_tournament('Cup')
    additions=SimpleQueue()
    called=[]
    def fetch(ident):
        called.append(ident)
        return metadata(ident)
    queue=FinalMatchQueue(tuple(map(str,range(1,14))),db,lambda *_:None,season='Qualification',
                          tournament_provider=lambda:event,fetch=fetch,profiles=lambda a:{str(x):f'Name {x}' for x in a},
                          add_requests=additions)
    try:
        queue.step()
        additions.put(('1','14','15','14'))
        end=time.monotonic()+5
        while len(queue.done)<15 and time.monotonic()<end:
            queue.step()
            assert len(queue.pending)<=3
            time.sleep(.02)
        assert len(queue.done)==15 and len(called)==15
        assert len(db.matches(tournament_id=event,season='Qualification'))==15
        assert len(db.final_matches())==15
        additions.put(('14','15'))
        queue.step()
        assert len(called)==15
    finally:
        queue.close();db.close()


def test_intake_context_persists_across_tournament_switch_and_restart(tmp_path):
    path=tmp_path/'db'
    db=HistoryStore(path)
    cup=db.save_tournament('Cup')
    other=db.save_tournament('Other')
    db.register_match_intake(('1','2'),cup,'Qualification')
    db.register_match_intake(('2','3'),cup,'Semifinal')
    db.register_match_intake(('4',),other,'Final')
    db.close()
    db=HistoryStore(path)
    queue=FinalMatchQueue(('1','2','3','4'),db,lambda *_:None,season='Final',
                          tournament_provider=lambda:other,fetch=metadata,
                          profiles=lambda accounts:{str(a):f'Player {a}' for a in accounts})
    try:
        end=time.monotonic()+5
        while len(queue.done)<4 and time.monotonic()<end:
            queue.step()
            time.sleep(.02)
        assert len(queue.done)==4
        assert {r['match_id'] for r in db.matches(tournament_id=cup,season='Qualification')}=={'1','2'}
        assert {r['match_id'] for r in db.matches(tournament_id=cup,season='Semifinal')}=={'3'}
        assert {r['match_id'] for r in db.matches(tournament_id=other,season='Final')}=={'4'}
    finally:
        queue.close()
        db.close()


def test_edit_queue_discards_inflight_final_and_keeps_other_matches(tmp_path):
    from stat_manager.final_queue import FinalQueueRequests,QueueEdit
    db=HistoryStore(tmp_path/'db')
    cup=db.save_tournament('Cup');later=db.save_tournament('Later')
    db.register_match_intake(('1','2','3'),cup,'Qualification')
    control=FinalQueueRequests()
    old_started=Event();release_old=Event()
    called=[]
    def fetch(ident):
        called.append(ident)
        if ident=='1':
            old_started.set()
            assert release_old.wait(5)
        return metadata(ident)
    queue=FinalMatchQueue(('1','2','3'),db,lambda *_:None,season='Main',tournament_provider=lambda:later,
                          fetch=fetch,profiles=lambda a:{str(x):f'Name {x}' for x in a},
                          add_requests=control,intake_pre_registered=True)
    try:
        queue.step()
        assert old_started.wait(2)
        # GUI persists the scope before notifying the coordinator.
        with control.lock:
            db.revise_match_intake('1','4',later,'Main')
            control.put(QueueEdit('1','4'))
        release_old.set()
        end=time.monotonic()+5
        while queue.done!={'2','3','4'} and time.monotonic()<end:
            queue.step();time.sleep(.02)
        assert queue.ids==('4','2','3') and queue.done=={'2','3','4'}
        assert '1' not in queue.pending and '1' not in queue.state
        assert {m['match_id'] for m in db.matches(tournament_id=cup,season='Qualification')}=={'2','3','4'}
        assert not db.matches(match_id='1') and not db.final_matches('1')
        assert db.match_intake_contexts(['1','4'])=={'4':(cup,'Qualification')}
        # Excluding an already saved game removes it only from the queue.
        with control.lock:
            db.revise_match_intake('2',None,later,'Main');control.put(QueueEdit('2'))
        queue.step()
        assert queue.ids==('4','3') and db.matches(match_id='2')
        assert db.match_intake_contexts(['2'])=={'2':(cup,'Qualification')}
        assert called.count('4')==1
    finally:
        release_old.set();queue.close();db.close()


def test_queue_edit_stops_only_removed_decoder(tmp_path):
    from stat_manager.final_queue import FinalQueueRequests,QueueEdit,Decoder
    from threading import Thread
    db=HistoryStore(tmp_path/'db')
    db.register_match_intake(('1','2'),0,'Qualification')
    control=FinalQueueRequests()
    q=FinalMatchQueue(('1','2'),db,lambda *_:None,fetch=lambda _:None,profiles=lambda _: {},
                      add_requests=control,intake_pre_registered=True)
    stops=[Event(),Event()]
    for ident,stop in zip(('1','2'),stops):
        worker=Thread(target=stop.wait,daemon=True);worker.start()
        q.decoders[ident]=Decoder(stop,worker)
    try:
        control.put(QueueEdit('1'))
        q.step()
        assert stops[0].is_set() and not stops[1].is_set()
        assert q.ids==('2',)
    finally:q.close();db.close()


def test_queue_respects_api_retry_after_across_refresh_and_restart(tmp_path):
    from email.message import Message
    from urllib.error import HTTPError
    from stat_manager.final_queue import FinalQueueRequests,QueueRefresh
    path=tmp_path/'db'
    db=HistoryStore(path)
    actual_time=[1_800_000_000.]
    tick=[100.]
    called=[]
    headers=Message();headers['Retry-After']='3460'
    def limited(ident):
        called.append(ident)
        raise HTTPError('https://example.invalid',429,'Too many requests',headers,None)
    control=FinalQueueRequests()
    events=[]
    q=FinalMatchQueue(('1',),db,lambda *args:events.append(args),fetch=limited,profiles=lambda _:{},
                      add_requests=control,clock=lambda:tick[0],wall_clock=lambda:actual_time[0])
    try:
        q.step();future=q.pending['1']
        try:future.result(timeout=2)
        except HTTPError:pass
        q.step()
        assert q.backoff==3560 and q.pause_until==actual_time[0]+3460
        assert db.final_api_pause()==(actual_time[0]+3460,429)
        assert events[-1][1]['pause_http']==429
        tick[0]+=30;actual_time[0]+=30
        control.put(QueueRefresh());q.step()
        assert called==['1'] and not q.pending
    finally:q.close();db.close()
    db=HistoryStore(path)
    recovered=[]
    q=FinalMatchQueue(('1','2','3','4'),db,lambda *_:None,fetch=lambda mid:recovered.append(mid) or metadata(mid),
                      profiles=lambda a:{str(x):f'Name {x}' for x in a},
                      clock=lambda:tick[0],wall_clock=lambda:actual_time[0])
    try:
        q.step()
        assert not q.pending and not recovered
        tick[0]=3559;actual_time[0]+=3429
        q.step();assert not q.pending
        tick[0]=3560;actual_time[0]+=1
        q.step()
        assert len(q.pending)==1  # single cautious probe after server cooldown
        next(iter(q.pending.values())).result(timeout=2)
        q.step()
        assert len(q.pending)<=3 and len(q.done)==1
    finally:q.close();db.close()


def test_queue_checks_new_ids_before_due_retries(tmp_path):
    db=HistoryStore(tmp_path/'db')
    tick=[100.]
    called=[]
    def fetch(ident):
        called.append(ident)
        return None
    q=FinalMatchQueue(('1','2','3'),db,lambda *_:None,fetch=fetch,
                      clock=lambda:tick[0],profiles=lambda _:{})
    try:
        q.step()
        for f in q.pending.values():f.result(timeout=2)
        q.step()
        assert not q.pending
        # Earlier failed IDs are due again, but newly added IDs must get a turn.
        q.add_ids(('4','5','6'))
        tick[0]=200
        q.step()
        for f in q.pending.values():f.result(timeout=2)
        assert set(called[:3])=={'1','2','3'}
        assert set(called[3:6])=={'4','5','6'}
    finally:q.close();db.close()


def test_queue_preserves_completed_match_when_optional_names_rate_limited(tmp_path):
    from email.message import Message
    from urllib.error import HTTPError
    db=HistoryStore(tmp_path/'db')
    headers=Message();headers['Retry-After']='120'
    def profiles(_):
        raise HTTPError('https://example.invalid',429,'Too many requests',headers,None)
    q=FinalMatchQueue(('1',),db,lambda *_:None,fetch=metadata,profiles=profiles)
    try:
        q.step()
        q.pending['1'].result(timeout=2)
        q.step()
        assert db.matches(match_id='1')
        assert q.done=={'1'} and db.final_api_pause()[1]==429
    finally:q.close();db.close()


def test_archive_first_fallback_is_serial_and_persists_budget(tmp_path):
    from urllib.error import HTTPError
    from email.message import Message
    db=HistoryStore(tmp_path/'db')
    tick=[100.]
    wall=[1800000000.]
    archive=[];steam=[]
    def cache_fetch(mid):
        archive.append(mid)
        if mid=='3':return metadata(mid)
        raise HTTPError('https://example.invalid',404,'Not found',Message(),None)
    def steam_fetch(mid):
        steam.append(mid)
        return metadata(mid)
    q=FinalMatchQueue(('1','2','3'),db,lambda *_:None,fetch=steam_fetch,cached_fetch=cache_fetch,
                      profiles=lambda a:{str(x):f'Name {x}' for x in a},
                      clock=lambda:tick[0],wall_clock=lambda:wall[0])
    try:
        q.step()
        for f in q.pending.values():
            try:f.result(timeout=2)
            except HTTPError:pass
        q.step()
        assert set(archive)=={'1','2','3'} and not steam
        assert q.done=={'3'} and q.cached_missing=={'1','2'}
        tick[0]+=120;wall[0]+=120
        q.step()
        for f in q.pending.values():
            try:f.result(timeout=2)
            except HTTPError:pass
        q.step()
        assert len(steam)==1 and len(q.done)==2
        assert not db.reserve_final_steam_lookup(wall[0]+1259)
    finally:q.close();db.close()
    db=HistoryStore(tmp_path/'db')
    try:
        assert not db.reserve_final_steam_lookup(wall[0]+1259)
        assert db.reserve_final_steam_lookup(wall[0]+1260)
    finally:db.close()


def test_independent_source_tournaments_and_frozen_match_context(tmp_path):
    from stat_manager.multi_hud import source_key
    store=HistoryStore(tmp_path/'db')
    cup_a=store.save_tournament('A')
    cup_b=store.save_tournament('B')
    links=urls(2)
    assignments={source_key(links[0]):(cup_a,'Qual'),source_key(links[1]):(cup_b,'')}
    store.register_match_intake(['13'],cup_b,'Final')
    state=MultiState(links,store,source_contexts=assignments)
    state.observe(1,frame(11),0)
    state.observe(2,frame(12),0)
    state.reconcile(0)
    assert store.capture_context('11',(0,''))==(cup_a,'Qual')
    assert store.capture_context('12',(0,''))==(cup_b,'')
    state.observe(1,None,7)
    state.observe(2,frame(11,20,2000),7)
    state.reconcile(7)
    assert store.capture_context('11',(0,''))==(cup_a,'Qual')
    assert state.publication(7)['sources'][1]['context_conflict']
    state.observe(1,frame(13,30,3000,True),8)
    state.reconcile(8)
    assert store.capture_context('13',(0,''))==(cup_b,'Final')
    assert len(store.matches(include_incomplete=True))==3
    store.close()


def test_shared_context_changes_apply_only_to_new_matches(tmp_path):
    store=HistoryStore(tmp_path/'db')
    a=store.save_tournament('A')
    b=store.save_tournament('B')
    current=[a,'Qualification']
    state=MultiState(urls(1),store,tournament_provider=lambda:current[0],season_provider=lambda:current[1])
    state.observe(1,frame(11),0)
    state.reconcile(0)
    current[:]=[b,'Main']
    state.observe(1,frame(11,30,3000,True),3)
    state.reconcile(3)
    state.observe(1,frame(12),4)
    state.reconcile(4)
    assert store.capture_context('11',(0,''))==(a,'Qualification')
    assert store.capture_context('12',(0,''))==(b,'Main')
    store.close()
