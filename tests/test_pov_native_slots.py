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
