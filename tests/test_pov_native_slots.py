from observer_assist.pov_match_data import make_pov_snapshot,read_pov_snapshot


def teams():
    return [{'side':side,'players':[{'name':f'Player {n}','cameraSlot':n}
                      for n in range(start,start+6)]}
            for side,start in ((2,1),(3,7))]


def test_native_spectator_slots_without_window_coordinates():
    roster=teams()
    result=make_pov_snapshot({'teams':roster,'selected':{'player':'Player 9'}},'150301357',None)
    assert result['status']=='live'
    assert result['panorama_observed_slot']==9
    parsed=read_pov_snapshot(result,by_position=True)
    assert parsed.match_id=='150301357'
    assert parsed.names==tuple(f'Player {n}' for n in range(1,13))


def test_incomplete_or_ambiguous_slots_never_guess_positions():
    roster=teams()
    roster[0]['players'][0]['cameraSlot']=2
    assert make_pov_snapshot({'teams':roster},'150301357',None)['status']=='waiting'
    roster=teams()
    del roster[1]['players'][0]['cameraSlot']
    assert make_pov_snapshot({'teams':roster},'150301357',None)['status']=='waiting'


def test_pov_roster_from_external_game_log_without_hp_or_clock(tmp_path,monkeypatch):
    import json
    import time
    from observer_assist.panorama_health import PanoramaHealthLog
    from observer_assist.panorama_hud_mode import PanoramaTelemetryServer
    from observer_assist.hud_packages import HudPackages

    path=tmp_path/'console.log'
    path.touch()
    reader=PanoramaHealthLog(path)
    clock=[time.monotonic()]
    monkeypatch.setattr('observer_assist.panorama_health.time.monotonic',lambda:clock[0])
    roster={'version':1,'kind':'roster','stream':'external','matchId':'150301357',
            'matchLifecycle':1,'matchEnded':False,'nativeMatchLive':True,'teams':teams()}
    with path.open('a',encoding='utf-8') as log:
        log.write('[DOA-MATCH-ID] 150301357\n')
        log.write('[DOA-TELEMETRY] '+json.dumps(roster)+'\n')
    assert reader.poll() is None
    assert reader.telemetry() is None
    assert reader.pov_telemetry()['teams']==roster['teams']
    bridge=PanoramaTelemetryServer(port=0,packages=HudPackages(tmp_path/'huds'))
    try:
        bridge.publish(None,match_id=reader.match_id,pov_value=reader.pov_telemetry())
        assert bridge.pov_match()['status']=='live'
        assert bridge.pov_match()['panorama_slots']['12']=='Player 12'
        assert bridge.telemetry is None
        clock[0]+=5
        assert reader.pov_telemetry() is None
        bridge.publish(None,match_id=reader.match_id,pov_value=reader.pov_telemetry())
        assert bridge.pov_match()['status']=='waiting'
        bridge.publish(None,match_id='150301358',pov_value=roster)
        assert bridge.pov_match()['status']=='waiting'
    finally:
        bridge.close()


def test_independent_pov_fragments_without_full_panorama_and_without_tournament_nicks(tmp_path, monkeypatch):
    import json
    from observer_assist.panorama_health import PanoramaHealthLog
    from observer_assist.panorama_hud_mode import PanoramaTelemetryServer
    from observer_assist.hud_packages import HudPackages

    wall=[1_800_000_000_000]
    mono=[100.0]
    monkeypatch.setattr('observer_assist.panorama_health.time.time_ns',lambda:wall[0]*1_000_000)
    monkeypatch.setattr('observer_assist.panorama_health.time.monotonic',lambda:mono[0])
    path=tmp_path/'console.log'
    path.touch()
    reader=PanoramaHealthLog(path)
    def append(text):
        with path.open('a',encoding='utf8') as stream:
            stream.write(text+'\n')
    def send(mid,stamp=None,seq=1,rows=None):
        value={'version':1,'stream':'pov','matchId':mid,'sampledAt':wall[0] if stamp is None else stamp,
               'teams':teams() if rows is None else rows,'selected':{'player':'Player 7'}}
        payload=json.dumps(value,ensure_ascii=True)
        parts=[payload[i:i+500] for i in range(0,len(payload),500)]
        for i,part in enumerate(parts):
            append('[DOA-POV-ROSTER-PART] '+json.dumps(dict(session='pov',sequence=seq,index=i,total=len(parts),part=part)))
        reader.poll()
    append('[DOA-MATCH-ID] 150779937')
    send('150779937')
    assert reader.telemetry() is None
    pov=reader.pov_telemetry()
    assert pov['matchId']=='150779937'
    bridge=PanoramaTelemetryServer(port=0,packages=HudPackages(tmp_path/'huds'))
    try:
        # The positions are available even if full statistics publication
        # has not yet happened (or its independent pipeline fails).
        bridge.publish_pov(pov,reader.match_id)
        # Exercise the same authenticated LAN endpoint used by POV Manager,
        # then its strict by-position parser (not only the in-process bridge).
        from urllib.request import urlopen
        from observer_assist.match_stats import StatsLanServer
        lan=StatsLanServer('127.0.0.1/8','test-token',bridge.stats,port=0,pov_snapshot=bridge.pov_match)
        try:
            with urlopen(lan.pov_url,timeout=2) as response:
                received=read_pov_snapshot(json.load(response),by_position=True)
            assert received.match_id=='150779937'
            assert received.names==tuple(f'Player {n}' for n in range(1,13))
            assert received.observed==7
        finally:
            lan.close()
        expected=bridge.pov_match()
        assert expected['status']=='live' and expected['panorama_observed_slot']==7
        assert expected['panorama_slots']['7']=='Player 7'
        # Alias data can be absent, populated, or changed without affecting raw slots.
        bridge.set_player_aliases({'Player 7':'Tournament nickname'})
        assert bridge.pov_match()==expected
        assert bridge.telemetry is None
        send('150779938',seq=2)
        assert reader.pov_telemetry()['matchId']=='150779937'
        wall[0]+=4000;mono[0]+=4
        assert reader.pov_telemetry() is None
        send('150779937',stamp=wall[0]-4000,seq=3)
        assert reader.pov_telemetry() is None
        append('[DOA-MATCH-ID] 150779938')
        reader.poll()
        send('150779938',seq=4)
        assert reader.pov_telemetry()['matchId']=='150779938'
        append('[DOA-POV-STATUS] '+json.dumps(dict(version=1,stream='pov',sampledAt=wall[0],reason='match_ended',players=0)))
        reader.poll()
        assert reader.pov_telemetry() is None
    finally:
        bridge.close()
