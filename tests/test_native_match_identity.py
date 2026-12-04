import json

from observer_assist.panorama_health import PanoramaHealthLog


def payload(kind, match, lifecycle, **values):
    return {'version':1,'stream':'same-sampler','kind':kind,'matchId':match,
            'matchLifecycle':lifecycle,**values}


def roster(match, lifecycle, clock, stamp, name):
    return payload('roster',match,lifecycle,gameClock=clock,sampledAt=stamp,
                   matchEnded=False,nativeMatchLive=True,teams=[
                       {'side':2,'players':[{'name':name,'heroId':1,'accountId':11}]}])


def append(path,*items):
    with path.open('a') as f:
        for x in items:
            f.write((x if isinstance(x,str) else '[DOA-TELEMETRY] '+json.dumps(x))+'\n')


def test_previous_terminal_survives_same_read_as_next_live_match(tmp_path):
    path=tmp_path/'console.log';path.touch(); reader=PanoramaHealthLog(path)
    old,new='148000001','148000002'
    append(path,'[DOA-MATCH-ID] '+old,roster(old,1,'27:00',1000,'old'))
    reader.poll()
    append(path,payload('match-end',old,1,matchEnded=True,finalEvidence='native-visible-match-end',
                        sampledAt=2000,winningSide=3),'[DOA-MATCH-ID] '+new,roster(new,2,'00:45',3000,'new'))
    reader.poll()
    assert reader.match_id==new and reader.telemetry()['matchEnded'] is False
    final=reader.drain_final_matches()
    assert len(final)==1 and final[0]['matchId']==old and final[0]['winningSide']==3
    assert final[0]['teams'][0]['players'][0]['name']=='old'
    assert reader.drain_final_matches()==[]


def test_late_previous_terminal_after_next_native_id_cannot_finish_new_match(tmp_path):
    path=tmp_path/'console.log';path.touch();reader=PanoramaHealthLog(path)
    old,new='148000001','148000002'
    append(path,'[DOA-MATCH-ID] '+old,roster(old,1,'27:00',1000,'old'))
    reader.poll()
    append(path,'[DOA-MATCH-ID] '+new,
           payload('match-end',old,1,matchEnded=True,finalEvidence='native-visible-match-end',
                   sampledAt=2000,winningSide=3),
           roster(new,2,'00:45',3000,'new'),
           payload('match-end',old,1,matchEnded=True,finalEvidence='native-visible-match-end',
                   sampledAt=3500,winningSide=3))
    reader.poll()
    assert reader.match_id==new and reader.telemetry()['matchEnded'] is False
    assert reader.telemetry()['teams'][0]['players'][0]['name']=='new'
    finals=reader.drain_final_matches()
    assert len(finals)==1 and finals[0]['matchId']==old and finals[0]['winningSide']==3


def test_actual_same_stream_reused_hud_trace_with_delayed_debug_id_and_exact_clock(tmp_path):
    from observer_assist.match_stats import match_stats
    path=tmp_path/'console.log';path.touch();reader=PanoramaHealthLog(path)
    old,new='148448525','148452737'
    host=lambda ident:f'[HostStateManager] Host activate: Playing Broadcast (http://dist1-ord1.steamcontent.com/tv/{ident}_1448222760)'
    def pending(clock,stamp):
        return {**roster(None,2,clock,stamp,'new'),'identityPending':True}
    append(path,host(old),roster(None,1,'27:56',1000,'old'),
           payload('match-end',None,1,matchEnded=True,finalEvidence='native-visible-match-end',
                   gameClock='28:40',sampledAt=2000,winningSide=2),
           {**roster(None,1,'28:50',2500,'old'),'matchEnded':True,'finalEvidence':'native-visible-match-end','winningSide':2})
    reader.poll()
    assert reader.telemetry()['gameClock']=='28:40'
    final=reader.drain_final_matches()[0]
    assert final['matchId']==old and final['terminalGameClock']=='28:40' and final['winningSide']==2
    append(path,pending('01:42',3000),host(new),
           {**roster(None,1,'01:42',3500,'old'),'matchEnded':True,'finalEvidence':'native-visible-match-end','winningSide':2},
           pending('01:44',4000))
    reader.poll()
    assert reader.match_id==new and reader.telemetry()['gameClock']=='01:44'
    assert reader.telemetry()['nativeMatchLive'] is True
    assert match_stats(reader.telemetry()).get('final') is not True
    assert reader.drain_final_matches()==[]
    append(path,'[DOA-MATCH-ID] '+new,roster(new,2,'10:47',5000,'new'))
    reader.poll()
    assert reader.telemetry()['matchBinding']=='native-lifecycle-v2'
    assert reader.telemetry()['matchEnded'] is False


def test_legacy_held_terminal_roster_cannot_finalize_reused_stream_new_host(tmp_path):
    from observer_assist.match_stats import match_stats
    path=tmp_path/'console.log';path.touch();reader=PanoramaHealthLog(path)
    old,new='148448525','148452737'
    def legacy(packet):
        return {k:v for k,v in packet.items() if k not in ('matchId','matchLifecycle')}
    append(path,'[DOA-MATCH-ID] '+old,legacy(roster(old,1,'27:56',1000,'old')),
           legacy(payload('match-end',old,1,gameClock='28:40',sampledAt=2000,matchEnded=True,
                          finalEvidence='native-visible-match-end',winningSide=2)))
    reader.poll();assert reader.drain_final_matches()[0]['matchId']==old
    append(path,'[DOA-MATCH-ID] '+new,
           {**legacy(roster(new,1,'01:42',3000,'new')),'matchEnded':True,'nativeMatchLive':False,
            'finalEvidence':'native-visible-match-end','winningSide':2})
    reader.poll()
    assert reader.telemetry()['terminalUnverified'] is True
    assert match_stats(reader.telemetry()).get('final') is not True
    assert reader.drain_final_matches()==[]


def test_repair_wrong_unbound_final_with_known_winner_and_immediate_checkpoint(tmp_path):
    from observer_assist.hud_match_backup import MatchBackup
    from observer_assist.panorama_hud_mode import PanoramaTelemetryServer
    from stat_manager.history import HistoryStore
    from stat_manager.history_capture import HistoryCapture
    match='148452737'
    old={**roster(match,1,'16:32',1000,'A'),'matchEnded':True,'finalEvidence':'native-visible-match-end',
         'nativeMatchLive':False,'winningSide':2,'final':True}
    with MatchBackup(tmp_path/'hud.db',interval=60) as backup:
        backup.observe(old,match);backup.flush()
        dsm=HistoryStore(tmp_path/'dsm.db')
        dsm.ingest_game_final_matches(backup.game_final_page()['records'])
        assert dsm.matches()[0]['winning_side']==2
        bridge=PanoramaTelemetryServer(port=0,match_backup=backup)
        try:
            live={**roster(match,2,'16:48',2000,'A'),'matchBinding':'native-lifecycle-v2'}
            bridge.publish(live,match_id=match)
            # A click before the asynchronous backup flush must still succeed.
            assert bridge.queue_intermediate_match()
            page=bridge.intermediate_match_page()
            dsm.ingest_intermediate_matches(page['records'])
            assert not dsm.matches() and not dsm.final_matches()
            assert len(dsm.intermediate_matches())==1
            assert dsm.matches(include_incomplete=True)[0]['winning_side'] is None
            final={'matchId':match,'matchEnded':True,'finalEvidence':'native-visible-match-end',
                   'matchBinding':'native-lifecycle-v2','terminalGameClock':'30:12','gameClock':'30:12',
                   'sampledAt':3000,'winningSide':3,'teams':[]}
            bridge.archive_match_final(final)
            backup.flush()
            dsm.ingest_game_final_matches(backup.game_final_page()['records'])
            assert dsm.matches()[0]['winning_side']==3 and dsm.matches()[0]['duration_seconds']==1812
            # Later terminal roster/winner refresh does not extend duration.
            bridge.archive_match_final({**final,'gameClock':'30:22','terminalGameClock':'30:22','sampledAt':4000})
            backup.flush()
            dsm.ingest_game_final_matches(backup.game_final_page()['records'])
            assert dsm.matches()[0]['duration_seconds']==1812
        finally: bridge.close();dsm.close()
