from observer_assist.hud_match_backup import MatchBackup
from observer_assist.panorama_hud_mode import PanoramaTelemetryServer
from stat_manager.history import HistoryStore
from stat_manager.history_capture import HistoryCapture


def frame(clock='10:00',stamp=1000,kills=4,**extra):
    return {'gameClock':clock,'sampledAt':stamp,'matchId':'123','teams':[
        {'side':2,'players':[{'name':'Ada','accountId':11,'heroId':1,'kills':kills}]},
        {'side':3,'players':[{'name':'Ben','accountId':22,'heroId':2,'kills':2}]}
    ],**extra}


def test_retract_legacy_false_terminal_on_verified_advancing_live_and_save_actual_winner(tmp_path):
    path=tmp_path/'hud.db';dsm=HistoryStore(tmp_path/'dsm.db')
    old=frame(matchEnded=True,final=True)
    # Simulate a previous released build marking an ongoing match final.
    with MatchBackup(path) as backup:
        backup.observe(old,'123'); backup.flush()
        dsm.ingest_game_final_matches(backup.game_final_page()['records'])
        assert dsm.matches()[0]['winning_side'] is None
    with MatchBackup(path) as backup:
        bridge=PanoramaTelemetryServer(port=0,match_backup=backup)
        capture=HistoryCapture(dsm,season='')
        try:
            bridge.publish(frame('12:00',2000,8,nativeMatchLive=True,matchEnded=False),match_id='123')
            backup.flush()
            assert bridge.tournament_match()['final'] is False
            assert backup.game_final_page()['records']==[]
            capture.observe('match',bridge.stats())
            assert not dsm.matches() and not dsm.final_matches()
            assert dsm.matches(include_incomplete=True)[0]['players'][0]['kills']==8
            # Delayed legacy archive must not turn the running match final again.
            dsm.ingest_game_final_matches([{'revision':1,'observedAt':1,'snapshot':old}])
            assert not dsm.matches() and not dsm.final_matches()
            # Intermediate capture remains pending until authoritative true end.
            assert bridge.queue_intermediate_match()
            dsm.ingest_intermediate_matches(bridge.intermediate_match_page()['records'])
            assert not dsm.matches()
            bridge.publish({'matchEnded':True,'finalEvidence':'native-visible-match-end','winningSide':3,
                            'gameClock':'00:00','sampledAt':3000,'teams':[]},match_id='123')
            backup.flush()
            dsm.ingest_game_final_matches(backup.game_final_page()['records'])
            assert dsm.matches()[0]['winning_side']==3 and dsm.matches()[0]['players'][0]['kills']==8
            assert len(dsm.intermediate_matches())==1
            assert dsm.final_matches()[0]['snapshot']['finalEvidence']=='native-visible-match-end'
            # A replay/later frame cannot reopen the new verified final.
            bridge.publish(frame('13:00',4000,9,nativeMatchLive=True,matchEnded=False),match_id='123')
            backup.flush()
            capture.observe('match',bridge.stats())
            assert dsm.matches()[0]['winning_side']==3
        finally: bridge.close()
    dsm.close()


def test_offline_retraction_and_late_winner_evidence_are_durable(tmp_path):
    old=frame(matchEnded=True,final=True)
    with MatchBackup(tmp_path/'hud.db') as backup:
        backup.observe(old,'123');backup.flush()
        old_page=backup.game_final_page()
        db=HistoryStore(tmp_path/'dsm.db')
        db.ingest_game_final_matches(old_page['records'])
        backup.observe(frame('12:00',2000,8,nativeMatchLive=True,matchEnded=False),'123')
        backup.flush()
        # DSM missed live resumption; later connects after spectator leaves.
        recovery_page=backup.intermediate_page()
        assert recovery_page['records'][0]['snapshot']['checkpointKind']=='legacy-final-retraction'
        db.ingest_intermediate_matches(recovery_page['records'])
        assert not db.matches() and not db.final_matches() and not db.intermediate_matches()
        terminal={'matchEnded':True,'finalEvidence':'native-visible-match-end','gameClock':'00:00',
                  'sampledAt':3000,'teams':[]}
        backup.observe(terminal,'123');backup.flush()
        page=backup.game_final_page()
        assert page['archiveId']!=old_page['archiveId']
        db.ingest_game_final_matches(page['records'])
        assert db.matches()[0]['winning_side'] is None
        # Verified pending terminal may not use an old-source winner.
        db.record_match(frame('13:00',4000,9,matchEnded=True,winningSide=2))
        assert db.matches()[0]['winning_side'] is None
        backup.observe({'matchEnded':True,'finalEvidence':'native-visible-match-end','winningSide':3},'123')
        backup.flush();db.ingest_game_final_matches(backup.game_final_page()['records'])
        assert db.matches()[0]['winning_side']==3
        # Replay cannot replace trusted winner or retraction evidence.
        db.ingest_intermediate_matches(recovery_page['records'])
        raw=db.final_matches()[0]['snapshot']
        db.ingest_game_final_matches([{'revision':10,'observedAt':0.1+db.final_matches()[0]['observedAt'],
                                     'snapshot':{**raw,'winningSide':2}}])
        assert db.matches()[0]['winning_side']==3 and db.final_matches()[0]['snapshot']['winningSide']==3
        db.close()


def test_explicit_resume_legacy_final_without_duration_and_current_live_guard(tmp_path):
    from PySide6.QtWidgets import QApplication
    from stat_manager.qt_history import HistoryPanel
    app=QApplication.instance() or QApplication([])
    db=HistoryStore(tmp_path/'dsm.db')
    old=frame(None,1000,4,matchEnded=True,final=True)
    db.record_match(old)
    current=frame('10:00',2000,8,nativeMatchLive=True,matchEnded=False)
    panel=HistoryPanel(db,lambda text,**kw:text.format(**kw),current_match=lambda:current)
    try:
        assert not panel.apply_result('123','amber')
        assert db.matches()[0]['winning_side'] is None
        assert panel.apply_result('123','resume')
        assert not db.matches()
        assert db.matches(include_incomplete=True)[0]['players'][0]['kills']==8
        db.record_match(frame('11:00',3000,9,matchEnded=True,finalEvidence='native-visible-match-end',winningSide=2))
        assert db.matches()[0]['winning_side']==2
        assert not panel.apply_result('123','resume')
    finally:panel.close();db.close()
