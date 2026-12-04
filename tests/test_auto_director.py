from copy import deepcopy
from observer_assist.auto_director import AutoDirector, roster
from observer_assist.director_coordination import DirectorReservations


def frame(at=100000, selected='A0', match='123'):
    return {'matchId':match,'gameClock':'12:00','sampledAt':at,'nativeMatchLive':True,'matchEnded':False,
            'selected':{'player':selected,'side':2 if selected.startswith('A') else 3},
            'teams':[{'side':side,'players':[{'name':f'{prefix}{n}','hpPercent':100,'kills':0,'assists':0,'heroId':n+1} for n in range(6)]}
                     for side,prefix in ((2,'A'),(3,'B'))]}


def test_panorama_detects_fight_without_relay_and_confirms_cut():
    d=AutoDirector(); f=frame(); d.propose(f,now=0,wall=100000)
    f=deepcopy(f); f['sampledAt']+=250; f['teams'][1]['players'][2]['hpPercent']=45
    current,choices=d.propose(f,now=.25,wall=100250)
    assert choices[0].player=='3:B2' and choices[0].slot==9
    d.requested(choices[0],now=.25)
    assert not d.propose(f,now=.5,wall=100500)[1]
    f['selected']={'player':'B2','side':3}; f['sampledAt']+=300
    assert not d.propose(f,now=.6,wall=100550)[1]
    assert d.current=='3:B2' and not d.pending
    f['selected']={'player':'A1','side':2}; f['sampledAt']+=250
    assert not d.propose(f,now=.85,wall=100800)[1]
    assert d.status=='manual'


def test_relay_only_fresh_exact_match_objective_priorities():
    d=AutoDirector(); f=frame()
    r={'matchId':'123','gameSeconds':720,'_receivedMs':100000,'midBossHealth':{'current':4000,'maximum':10000},
       'patronHealth':{'2':{'phase':1,'current':1000,'maximum':10000}},
       'players':[{'team':3,'name':'B0','heroId':1,'midBossHitAt':719},
                  {'team':3,'name':'B1','heroId':2,'patronHit':{'seconds':719,'targetSide':2,'phase':1}}]}
    _,choices=d.propose(f,r,now=0,wall=100000)
    assert [s.reason for s in choices[:2]]==['throne','midboss']
    for change in ({'matchId':'122'},{'gameSeconds':715},{'_receivedMs':90000}):
        assert not AutoDirector().propose(f,{**r,**change},now=0,wall=100000)[1]
    f['paused']=True
    assert AutoDirector().propose(f,r,now=0,wall=100000)==(None,[])
    f['paused']=False;f['nativeMatchLive']=False
    assert AutoDirector().propose(f,r,now=0,wall=100000)==(None,[])


def test_unconfirmed_switch_disables_automatic_until_reset():
    d=AutoDirector();f=frame()
    d.propose(f,now=0,wall=100000)
    f['sampledAt']+=250; f['teams'][1]['players'][2]['hpPercent']=30
    _,choices=d.propose(f,now=.25,wall=100250)
    d.requested(choices[0],now=.25)
    f['sampledAt']+=3000
    assert not d.propose(f,now=3.25,wall=103250)[1]
    assert d.status=='failed'
    f['matchId']='124'
    d.propose(f,now=3.5,wall=103250)
    assert not d.failed


def shot(n,*group):
    return {'target':f'2:{n}','group':[f'2:{n}',*group]}


def req(client,cur,choices=(),alternatives=(),match='123'):
    return {'client':client*32,'match':match,'current':cur,'choices':list(choices),'alternatives':list(alternatives),'enabled':True}


def test_main_and_many_slaves_atomic_reservations_and_expiry():
    now=[0]; c=DirectorReservations(lambda:now[0])
    a,b,e,f=shot('a'),shot('b','midboss'),shot('e','midboss'),shot('f')
    c.claim(req('a',a),main=True); now[0]=3
    assert c.claim(req('a',a,[b]),main=True)['target']=='2:b'
    assert c.claim(req('b',f,[e]),owner='a')['target'] is None
    assert c.claim(req('c',shot('c'),[e,shot('d')]),owner='b')['target']=='2:d'
    assert c.claim(req('d',shot('g'),[shot('d')]),owner='c')['target'] is None
    assert c.claim(req('e',shot('h'),[e],match='124'),owner='d')['status']=='waiting-main'
    now[0]=8
    assert c.claim(req('b',f,[e]),owner='a')['status']=='waiting-main'


def test_main_waits_for_slave_to_leave_then_takes_urgent_story():
    now=[0]; c=DirectorReservations(lambda:now[0])
    a,b,z=shot('a'),shot('b','patron:3'),shot('z')
    c.claim(req('a',a),main=True); now[0]=3
    c.claim(req('b',b),owner='slave')
    assert c.claim(req('a',a,[b]),main=True)['target'] is None
    assert c.claim(req('b',b,alternatives=[z]),owner='slave')['target']=='2:z'
    assert c.claim(req('a',a,[b]),main=True)['target'] is None
    c.claim(req('b',z),owner='slave')
    assert c.claim(req('a',a,[b]),main=True)['target']=='2:b'


def test_only_designated_standby_takes_over_and_reverts():
    from observer_assist.director_coordination import Standby
    now=[0]; c=DirectorReservations(lambda:now[0]); a,b,z=shot('a'),shot('b'),shot('z')
    c.claim(req('a',a),main=True)
    sb=Standby('b'*32); other=Standby('c'*32)
    sb.receive(c.claim(req('b',b),owner='b'),0,'123')
    other.receive(c.claim(req('c',z),owner='c'),0,'123')
    assert not sb.takeover(4.9,'123')
    assert sb.takeover(5,'123')
    assert not other.takeover(5,'123')
    now[0]=6
    assert c.claim(req('a',a,[b]),main=True)['target'] is None
    sb.receive(c.claim(req('b',b),owner='b'),6,'123')
    assert not sb.active and not sb.takeover(7,'123')


def test_native_objective_drop_and_calibrated_markers_without_sourcetv():
    from observer_assist.panorama_health import MinimapMarker, DirectorObjectiveMarker
    d=AutoDirector(); f=frame(); f.update(midBossAvailable=True,midBossPercent=100)
    markers=[MinimapMarker('7',1,5000,5000,100,100),MinimapMarker('8',1,8000,8000,100,100)]
    objective=[DirectorObjectiveMarker('midboss',5100,5100,100,100)]
    d.propose(f,markers=markers,objectives=objective,now=0,wall=100000)
    f['sampledAt']+=250;f['midBossPercent']=70
    _,choices=d.propose(f,markers=markers,objectives=objective,now=.25,wall=100250)
    assert choices[0].reason=='midboss' and choices[0].player=='3:B0'
    assert all(s.player!='3:B1' for s in choices)
    # A visible but unavailable final Patron must not be mistaken for an attack.
    r={'matchId':'123','gameSeconds':720,'_receivedMs':100250,
       'patronHealth':{'2':{'phase':1,'current':1000,'maximum':10000}},
       'players':[{'team':3,'name':'B1','heroId':2,'patronHit':{'seconds':719,'targetSide':2,'phase':1}}]}
    f['patronHealth']={'2':{'phase':2,'unavailable':True}}
    assert all(s.reason!='throne' for s in d.propose(f,r,now=.5,wall=100250)[1])


def test_fencing_main_when_standby_network_partition():
    now=[0]; c=DirectorReservations(lambda:now[0])
    a,b,z=shot('a'),shot('b'),shot('z')
    c.claim(req('a',a),main=True)
    c.claim(req('b',b),owner='b')
    now[0]=3
    c.claim(req('a',a),main=True)
    now[0]=4.1
    ans=c.claim(req('a',a,[z]),main=True)
    assert ans['target'] is None and not ans['mainAlive']
    ans=c.claim(req('c',z,[shot('d')]),owner='c')
    assert ans['target'] is None and not ans['mainAlive']
    assert c.claim(req('b',b),owner='b')['mainAlive']


def test_actual_authenticated_lan_claims():
    import json
    from http.client import HTTPConnection
    from observer_assist.hud_sync import HudSyncServer, SnapshotStore, TOKEN_HEADER
    from observer_assist.director_coordination import PATH
    server=HudSyncServer('127.0.0.1',0,SnapshotStore(),token='123456')
    server.start()
    try:
        server.director_claim(req('a',shot('a')))
        def send(value,code='123456'):
            connection=HTTPConnection('127.0.0.1',server.port,timeout=2)
            try:
                connection.request('POST',PATH,json.dumps(value),{TOKEN_HEADER:code,'Content-Type':'application/json'})
                r=connection.getresponse(); data=r.read()
                return r.status,json.loads(data) if data else None
            finally: connection.close()
        assert send(req('b',shot('b'),[shot('d')]),'000000')[0]==403
        status,body=send(req('b',shot('b'),[shot('a'),shot('d')]))
        assert status==200 and body['target']=='2:d' and body['backup']=='b'*32
        assert send(req('c',shot('c'),[shot('d')]))[1]['target'] is None
        assert send({'unexpected':True})[0]==400
    finally: server.stop()


def test_qt_operator_control_and_failover_without_sending_real_keys(tmp_path,monkeypatch):
    import os
    os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
    from PySide6.QtCore import QSettings,QObject,Signal
    from PySide6.QtWidgets import QApplication,QComboBox
    from observer_assist import director_panel
    from observer_assist.director_panel import DirectorPanel
    app=QApplication.instance() or QApplication([])
    time=[1.0]
    monkeypatch.setattr(director_panel,'monotonic',lambda:time[0])
    monkeypatch.setattr(director_panel,'time_ns',lambda:int((100000+time[0]*1000)*1000000))
    class Sync(QObject):
        role_changed=Signal(str)
        role='slave'
        def __init__(self):
            super().__init__(); self.role_selector=QComboBox(); self.role_selector.addItem('Slave','slave')
            self.reply=None
        def director_claim(self,request,callback):
            callback(self.reply)
    class Input:
        cuts=[]
        def foreground(self): return 1
        def operator_busy(self): return False
        def cut(self,slot): self.cuts.append(slot); return True
    sync=Sync(); panel=DirectorPanel(QSettings(str(tmp_path/'director.ini'),QSettings.Format.IniFormat),sync,input_factory=Input)
    panel.enabled.setChecked(True)
    f=frame(101000); sync.reply={'match':'123','status':'holding','mainAlive':True,'session':'session','backup':panel.client}
    panel.tick(f,ready=True)
    assert panel.standby.designated and not panel.standby.active
    sync.reply=None; time[0]=2
    f['sampledAt']=102000
    f['teams'][1]['players'][2]['hpPercent']=40
    panel.tick(f,ready=True)
    assert not Input.cuts
    time[0]=6.1; f['sampledAt']=106100; f['teams'][1]['players'][3]['hpPercent']=70
    panel.tick(f,ready=True)
    assert panel.standby.active
    time[0]=6.5; f['sampledAt']=106500; f['teams'][1]['players'][4]['hpPercent']=20
    panel.tick(f,ready=True)
    assert Input.cuts==[11]
    time[0]=7.1; f['sampledAt']=107100; f['selected']={'player':'B4','side':3}
    sync.reply={'match':'123','status':'holding','mainAlive':True,'session':'session','backup':panel.client}
    panel.tick(f,ready=True)
    assert not panel.standby.active and panel.engine.manual_until>7.1
    sync.role_changed.emit('standalone')
    assert not panel.enabled.isChecked()
    panel.close()


def test_private_map_packet_strict_match_and_no_visible_marker_mutation():
    import json
    from observer_assist.panorama_health import _parse_director_map, DIRECTOR_MAP_MARKER
    payload={'version':1,'match':'123','at':1000,'space':'normalized',
             'rows':[['midboss',5100,5200,100,100]],'players':[['7',1,5000,5100,100,100]]}
    ident,at,objectives,players=_parse_director_map(DIRECTOR_MAP_MARKER+json.dumps(payload))
    assert ident=='123' and objectives[0].key=='midboss' and players[0].key=='7'
    assert _parse_director_map(DIRECTOR_MAP_MARKER+json.dumps({**payload,'rows':[['midboss',5100,5200,100,100],['midboss',5100,5200,100,100]]})) is None


def test_native_camera_slots_allow_partial_roster_without_manual_calibration():
    f=frame()
    for i,p in enumerate([p for team in f['teams'] for p in team['players']],1): p['cameraSlot']=i
    f['teams'][0]['players'].pop(2)
    f['teams'][1]['players'].pop(1)
    assert roster(f)['3:B2'][0]==9
    d=AutoDirector(); d.propose(f,now=0,wall=100000)
    f=deepcopy(f); f['sampledAt']+=250
    next(p for p in f['teams'][1]['players'] if p['name']=='B2')['hpPercent']=30
    _,choices=d.propose(f,now=.25,wall=100250)
    assert choices[0].slot==9
    f['teams'][1]['players'][1]['cameraSlot']=1
    assert not roster(f)

def test_death_cuts_immediately_to_living_fight_or_quiet_fallback():
    d=AutoDirector(); f=frame()
    d.propose(f,now=0,wall=100000)
    d.cut_at=0
    f['sampledAt']+=250
    f['teams'][0]['players'][0].update(hpPercent=0,respawn=17)
    f['teams'][1]['players'][4]['hpPercent']=50
    _,choices=d.propose(f,now=.25,wall=100250)
    assert choices[0].player=='3:B4'
    assert all(s.player!='2:A0' for s in choices)
    d.activity.clear()
    _,choices=d.propose(f,now=.5,wall=100250)
    assert choices and all(s.player!='2:A0' for s in choices)

def test_idle_shot_gives_way_to_fight_before_full_hold():
    d=AutoDirector(); f=frame()
    d.propose(f,now=0,wall=100000)
    d.cut_at=0
    f['sampledAt']+=2500
    f['teams'][1]['players'][4]['hpPercent']=50
    assert d.propose(f,now=2.5,wall=102500)[1][0].player=='3:B4'
