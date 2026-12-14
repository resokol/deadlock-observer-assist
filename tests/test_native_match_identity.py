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


def test_exact_board_awards_never_come_from_open_history_or_the_wrong_hero():
    from observer_assist.panorama_health import terminal_counters
    mid = '153689658'
    teams = [dict(side=2, players=[dict(name='Dimov', heroId=72), dict(name='ABL', heroId=31)])]
    mvp = dict(boardMatchId=mid, side=2, name='Dimov', heroId=72, mvpRank=1)
    svp = dict(boardMatchId=mid, side=2, name='ABL', heroId=31, mvpRank=2)
    result = terminal_counters(teams, [svp, mvp], mid)
    assert [p['mvpRank'] for p in result[0]['players']] == [1, 2]
    assert terminal_counters(teams, [svp, mvp], '153689659') == teams
    assert terminal_counters(teams, [dict(svp, mvpRank=1), mvp], mid) == teams
    assert terminal_counters(teams, [dict(mvp, heroId=31)], mid) == teams
    assert terminal_counters(teams, [dict(mvp, mvpRank=True)], mid) == teams


def test_terminal_kda_from_panorama_survives_held_cards_and_delayed_relay(tmp_path):
    from observer_assist.hud_kda import fill_kda
    from observer_assist.hud_match_backup import MatchBackup
    from stat_manager.history import HistoryStore
    from stat_manager.tournament_exports import compact_final_match_table
    from contextlib import closing
    mid='153644200'
    path=tmp_path/'console.log'
    path.touch()
    reader=PanoramaHealthLog(path)
    live=roster(mid,1,'17:47',1000,'Test')
    live['teams'][0]['players'][0].update(kills=11,deaths=1,assists=13,souls=25400,healing=1510)
    end=payload('match-end',mid,1,matchEnded=True,gameClock='17:48',sampledAt=2000,
            finalEvidence='native-visible-match-end',winningSide=2,
            terminalPlayers=[dict(side=2,name='Test',heroId=1,kills=11,deaths=1,assists=14,
                                  netWorth=26010,heroHealing=2900)])
    append(path,'[DOA-MATCH-ID] '+mid,live,end,
           {**end,'sampledAt':2100,'terminalPlayers':[dict(side=2,name='Test',heroId=2,kills=19,deaths=1,assists=30)]},
           {**roster(mid,1,'00:00',2200,'Other'),'nativeMatchLive':False,'matchEnded':True})
    reader.poll()
    final,=reader.drain_final_matches()
    assert final['teams'][0]['players'][0]['assists']==14
    delayed=dict(team=2,accountId=11,name='Test',heroId=1,kills=11,deaths=1,assists=10)
    held=fill_kda(reader.telemetry(),[dict(matchId=mid,gameSeconds=1042.62,players=[delayed])])
    assert held['teams'][0]['players'][0]['assists']==14
    with MatchBackup(tmp_path/'hud') as backup, closing(HistoryStore(tmp_path/'stat')) as stat:
        backup.observe(final,mid)
        backup.flush()
        backup.observe(held,mid)
        backup.flush()
        stat.ingest_game_final_matches(backup.game_final_page()['records'])
        for view in ('players','mvp'):
            cols,rows=compact_final_match_table(stat,mid,view,stable=True)
            row=dict(zip(cols,rows[0]))
            assert (row['kills'],row['deaths'],row['assists'])==(11,1,14)
            assert (row['souls'],row['healing'])==(26010,2900)


def _trophy_fixture(path, monkeypatch, *, duplicate=False, offset=0):
    from observer_assist.panorama_health import POSTGAME_MVP_MARKER
    mid, now = '153717662', 1_798_000_000_000
    monkeypatch.setattr('observer_assist.panorama_health.time.time_ns', lambda: now * 1_000_000)
    def award(**overrides):
        return POSTGAME_MVP_MARKER + json.dumps({**dict(version=1, matchId=mid, sampledAt=now, name='sanya_sniper'),
                                               **overrides})
    path.touch()
    reader = PanoramaHealthLog(path)
    live = roster(mid, 1, '31:19', now - 2_000 - offset, 'A')
    live['teams'] = [dict(side=side, players=[dict(name=f'other {side}-{i}', heroId=10*side+i, kills=1,
                                    deaths=5, assists=3) for i in range(6)]) for side in (2, 3)]
    live['teams'][1]['players'][0].update(name='empty dreams', heroId=4, hero='LADY GEIST', kills=9,
        deaths=1, assists=15, heroDamage=39069, objectiveDamage=10674, healing=32389)
    live['teams'][1]['players'][1].update(name='sanya_sniper', heroId=65, hero='VENATOR', kills=13, deaths=3,
        assists=22, heroDamage=44217, objectiveDamage=8410, healing=6814, ownedItemIds=[1342610602, 1235347618],
        inventoryGameSeconds=1879)
    if duplicate:
        live['teams'][0]['players'][0]['name'] = 'sanya_sniper'
    append(path, '[DOA-MATCH-ID] ' + mid, live, award())
    reader.poll()
    assert reader.drain_final_matches() == []
    append(path, payload('match-end', mid, 1, matchEnded=True, finalEvidence='native-visible-match-end',
                         sampledAt=now-1_000-offset, winningSide=3, gameClock='31:19'))
    reader.poll()
    initial, = reader.drain_final_matches()
    return mid, reader, initial, award, now


def test_late_mvp_does_not_finalize_or_rewind_another_match(tmp_path, monkeypatch):
    from contextlib import closing
    from observer_assist.hud_match_backup import MatchBackup
    from observer_assist.panorama_hud_mode import PanoramaTelemetryServer
    from stat_manager.history import HistoryStore
    from stat_manager.stat_manager import MatchState
    from stat_manager.tournament_exports import compact_final_match_table

    path = tmp_path / 'console.log'
    mid, reader, initial, award, now = _trophy_fixture(path, monkeypatch)
    new = '153717666'
    append(path, '[DOA-MATCH-ID] ' + new, roster(new, 2, '00:13', now-100, 'next'),
           award(matchId=new), award(name='sanya'), award(heroId=4), award(sampledAt=now-1001),
           award(sampledAt=now+1000), award(sampledAt=now-7000), award(version=True), award(name=None))
    reader.poll()
    assert reader.drain_final_matches() == []
    append(path, award(), award(), award(name='empty dreams'))
    reader.poll()
    corrected, = reader.drain_final_matches()
    assert reader.match_id == new and reader.telemetry()['matchEnded'] is False
    assert reader.telemetry()['teams'][0]['players'][0]['name'] == 'next'
    assert corrected['matchId'] == mid and corrected['gameClock'] == '31:19' and corrected['winningSide'] == 3
    assert corrected['terminalSampledAt'] == initial['terminalSampledAt']
    original = initial['teams'][1]['players'][1]
    assert 'mvpRank' not in original
    assert corrected['teams'][1]['players'][1] == {**original, 'mvpRank': 1, 'statisticsSources': {'mvpRank':'panorama'}}
    state = MatchState()
    state.update(initial)
    assert state.mvp()[1]['name'] == 'empty dreams'
    with MatchBackup(tmp_path/'hud.db') as backup, closing(HistoryStore(tmp_path/'stat.db')) as stat, \
            closing(PanoramaTelemetryServer(port=0, match_backup=backup, winner_metadata=lambda _: None)) as hud:
        for record, expected in ((initial, 'empty dreams'), (corrected, 'sanya_sniper')):
            hud.archive_match_final(record)
            backup.flush()
            records = backup.game_final_page()['records']
            assert len(records) == 1
            stat.ingest_game_final_matches(records)
            state.apply_final_awards(records[0]['snapshot'])
            assert state.mvp()[1]['name'] == expected
            cols, rows = compact_final_match_table(stat, mid, 'mvp', stable=True)
            result = dict(zip(cols, rows[0]))
            assert result['name'] == expected
        assert [result[k] for k in ('kills','deaths','assists','hero_damage')] == [13,3,22,44217]
        assert json.loads(result['build_item_ids']) == [1342610602, 1235347618]
        assert len(stat.matches()) == 1


def test_ambiguous_names_and_unrelated_history_never_supply_an_mvp(tmp_path, monkeypatch):
    for i, options in enumerate((dict(duplicate=True), dict(offset=181000), dict(offset=8000))):
        path = tmp_path / f'{i}.log'
        _, reader, _, award, now = _trophy_fixture(path, monkeypatch, **options)
        append(path, award(sampledAt=now - (6000 if i == 2 else 0)))
        reader.poll()
        assert reader.drain_final_matches() == []


def _broadcast_header(ident):
    return f'[HostStateManager] Host activate: Playing Broadcast (http://dist1-ord1.steamcontent.com/tv/{ident}_1448222760)'


def _browser_team(prefix, clock, stamp):
    # The match browser keeps the same Panorama sampler and generation, even
    # after leaving a live broadcast. The ID is only present in the host log.
    return payload('roster', None, 2, gameClock=clock, sampledAt=stamp, identityPending=True,
                   matchEnded=False, nativeMatchLive=True, teams=[
                       {'side':side, 'players':[{'name':f'{prefix}-{side}-{n}', 'heroId':n+1}
                                               for n in range(6)]} for side in (2,3)])


def _browser_camera(name, clock, stamp, selection):
    return payload('frame',None,2,gameClock=clock,sampledAt=stamp,identityPending=True,
                   matchEnded=False,selection=selection,selected={'player':name,'hp':410,'maxHp':600})


def test_match_browser_reuses_stream_and_generation_across_live_hosts(tmp_path):
    path=tmp_path/'console.log'
    path.touch()
    reader=PanoramaHealthLog(path)
    old='153745740'
    append(path,_broadcast_header(old),roster(None,1,'15:47',1000,'original'),
           payload('match-end',None,1,matchEnded=True,finalEvidence='native-visible-match-end',
                   gameClock='15:48',sampledAt=1100,winningSide=2))
    reader.poll()
    assert [r['matchId'] for r in reader.drain_final_matches()]==[old]
    for index,(mid,clock) in enumerate([('153752944','4:05'),('153760034','18:39'),
                                        ('153752944','32:45'),('153767483','6:41')]):
        start=3000+index*1000
        append(path,'[HostStateManager] Host activate: Loading (dl_hideout)',
               '[DOA-MATCH-ID] ',_broadcast_header(mid),'[DOA-MATCH-ID] '+mid)
        reader.poll()
        assert reader.match_id==mid and reader.telemetry() is None
        assert reader.pov_telemetry() is None
        team=_browser_team(mid,clock,start)
        append(path,team)
        for i,side in enumerate((2,3)):
            name=f'{mid}-{side}-{i}'
            append(path,_browser_camera(name,clock,start+50+i,40+index*2+i))
            reader.poll()
            snapshot=reader.telemetry()
            assert snapshot and snapshot['matchId']==mid and snapshot['matchEnded'] is False
            assert snapshot['selected']['player']==name and snapshot['gameClock']==clock
            assert snapshot['teams']==team['teams'] and reader.pov_telemetry()['teams']==team['teams']
            assert reader.pov_telemetry()['selected']['player']==name
        assert not reader.drain_final_matches()
    # Delayed packets for a known different ID, older samples from this same
    # stream, and an earlier generation must not take over the new camera.
    append(path,{**_browser_team('other','32:50',7000),'matchId':'153752944'},
           roster(None,1,'15:49',7001,'original'),
           _browser_camera('old-camera','32:50',5200,11),
           payload('match-end',None,2,matchEnded=True,finalEvidence='native-visible-match-end',
                   gameClock='32:51',sampledAt=5400,winningSide=3))
    reader.poll()
    assert reader.match_id=='153767483'
    assert reader.telemetry()['selected']['player']=='153767483-3-1'
    assert not reader.telemetry()['matchEnded'] and not reader.drain_final_matches()


def test_match_browser_adopts_pending_roster_when_manager_starts_mid_broadcast(tmp_path):
    path=tmp_path/'console.log'
    mid='153767483'
    append(path,_broadcast_header(mid),'[DOA-MATCH-ID] '+mid)
    reader=PanoramaHealthLog(path)
    append(path,_browser_team('live','6:42',10000),_browser_camera('live-2-1','6:42',10010,235))
    reader.poll()
    assert reader.telemetry()['matchId']==mid
    assert reader.telemetry()['selected']['player']=='live-2-1'


def test_reused_lifecycle_never_merges_finals_or_binds_rewind_to_previous_host(tmp_path):
    path=tmp_path/'console.log'
    path.touch()
    reader=PanoramaHealthLog(path)
    old,mid,new='148000001','148000002','148000003'
    def end(stamp,side):
        return payload('match-end',None,2,matchEnded=True,finalEvidence='native-visible-match-end',
                       gameClock='21:31',sampledAt=stamp,winningSide=side)
    append(path,_broadcast_header(old),roster(None,1,'33:33',1000,'old'),
           _browser_team('next','0:01',1200))
    reader.poll()
    assert reader.telemetry()['teams'][0]['players'][0]['name']=='old'
    append(path,_broadcast_header(mid),_browser_team('A','21:30',2000),end(2100,2),
           _broadcast_header(new),_browser_team('B','21:30',3000),end(3100,3))
    reader.poll()
    finals=reader.drain_final_matches()
    assert [(r['matchId'],r['winningSide'],r['teams'][0]['players'][0]['name'])
            for r in finals]==[(mid,2,'A-2-0'),(new,3,'B-2-0')]
    assert reader.telemetry()['winningSide']==3


def test_old_explicit_roster_cannot_reclaim_browser_host_before_first_new_packet(tmp_path):
    path=tmp_path/'console.log'
    path.touch()
    reader=PanoramaHealthLog(path)
    old,new='153752944','153760034'
    append(path,_broadcast_header(old),roster(old,1,'31:14',2000,'old'))
    reader.poll()
    append(path,_broadcast_header(new),roster(old,1,'31:15',2200,'old'))
    reader.poll()
    assert reader.match_id==new and not reader.telemetry()
    append(path,roster(None,1,'18:39',3000,'new'))
    reader.poll()
    assert reader.telemetry()['matchId']==new
    assert reader.telemetry()['teams'][0]['players'][0]['name']=='new'


def test_reused_sampler_with_only_debug_id_after_menu_and_old_packets(tmp_path):
    path=tmp_path/'console.log'
    path.touch()
    reader=PanoramaHealthLog(path)
    old,new='153752944','153760034'
    append(path,'[DOA-MATCH-ID] '+old,roster(None,1,'31:14',1000,'old'),
           _browser_camera('old','31:14',1100,1) | {'matchLifecycle':1,'identityPending':False})
    reader.poll()
    assert reader.telemetry()['selected']['player']=='old'
    append(path,'[HostStateManager] Host activate: Loading (dl_hideout)',
           roster(None,1,'31:14',1200,'old'),
           '[DOA-MATCH-ID] '+new)
    reader.poll()
    assert reader.match_id==new and reader.telemetry() is None
    append(path,roster(None,1,'18:39',2000,'new'))
    reader.poll()
    assert reader.telemetry()['matchId']==new and reader.telemetry()['selected']=={}
    assert reader.telemetry()['teams'][0]['players'][0]['name']=='new'


def test_postgame_corrections_survive_stat_history(tmp_path):
    from observer_assist.panorama_health import terminal_counters
    from observer_assist.hud_match_backup import MatchBackup
    from stat_manager.history import HistoryStore
    from stat_manager.hud_feed import merge_player_fields
    from contextlib import closing
    mid = '153644200'
    live = roster(mid, 1, '17:47', 1000, 'Test')
    player = live['teams'][0]['players'][0]
    player.update(kills=11, deaths=2, assists=13, objectiveDamage=850, heroDamage=4500)
    board = dict(side=2, name='Test', heroId=1, boardMatchId=mid, kills=9,
                 deaths=1, assists=14, objectiveDamage=600, heroDamage=4500)
    def read(row, teams=live['teams']):
        return terminal_counters(teams, [row], mid)[0]['players'][0]
    assert read(dict(board, boardMatchId='153644201')) == player
    assert read(dict(board, heroId=2)) == player
    assert read(dict(board, kills=0, deaths=0, assists=0, objectiveDamage=0, heroDamage=0)) == player
    assert read(dict(board, assists=None))['objectiveDamage'] == 600
    assert read(dict(board, assists=None))['kills'] == 11
    corrected = read(board)
    assert [corrected[k] for k in ('kills','deaths','assists','objectiveDamage')] == [9,1,14,600]
    assert read(dict(board, boardMatchId=mid, kills=0, deaths=0, assists=0))['kills'] == 0
    fallback = dict(player, side=2)
    assert read(fallback, [dict(side=2, players=[corrected])]) == corrected
    zero = read(dict(board, kills=0, deaths=0, assists=0, objectiveDamage=0))
    merge_player_fields(zero, player, same_tick=True)
    end = dict(live, matchEnded=True, final=True, nativeMatchLive=False, sampledAt=2000,
               winningSide=2, finalEvidence='native-visible-match-end', matchBinding='native-lifecycle-v2',
               teams=[dict(side=2, players=[zero])])
    with MatchBackup(tmp_path/'hud') as backup, closing(HistoryStore(tmp_path/'stat')) as stat:
        assert stat.record_match(live)
        backup.observe(live, mid)
        backup.flush()
        backup.observe(end, mid)
        backup.flush()
        stat.ingest_game_final_matches(backup.game_final_page()['records'])
        row = stat._db.execute('SELECT kills,deaths,assists,objective_damage,hero_damage FROM player_results').fetchone()
        assert tuple(row) == (0,0,0,0,4500)


def test_repeated_end_cards_cannot_replace_postgame_counters():
    from observer_assist.panorama_health import terminal_counters
    from stat_manager.stat_manager import MatchState
    mid = '153644200'
    state = MatchState()
    packet = roster(mid, 1, '17:47', 1000, 'Test')
    packet.update(matchEnded=True, final=True, nativeMatchLive=False,
                  matchBinding='native-lifecycle-v2', finalEvidence='native-visible-match-end')
    player = packet['teams'][0]['players'][0]
    player.update(kills=11, deaths=2, assists=13, objectiveDamage=850)
    board = dict(player, side=2, boardMatchId=mid, kills=9, objectiveDamage=600)
    def observe(stamp, row):
        teams = terminal_counters(packet['teams'], [row], mid) if row else packet['teams']
        assert state.update(dict(packet, sampledAt=stamp, teams=teams))
        saved = state.players[2][0]
        return saved['kills'], saved['objectiveDamage']
    assert observe(1000, board) == (9, 600)
    assert observe(1100, None) == (9, 600)
    assert observe(1200, dict(board, kills=10, objectiveDamage=620)) == (10, 620)
