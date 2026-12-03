from threading import Event, Thread
from urllib.error import HTTPError

import pytest

from observer_assist.hud_match_backup import MatchBackup
from observer_assist.match_stats import StatsLanServer
from observer_assist.panorama_hud_mode import PanoramaTelemetryServer
from stat_manager.history import HistoryStore
from stat_manager import stat_manager as worker


def frame(clock='10:00', kills=4, **extra):
    return {'gameClock':clock,'sampledAt':kills*1000,'teams':[
        {'side':2,'players':[{'name':'Ada','_accountId':11,'heroId':1,'kills':kills}]},
        {'side':3,'players':[{'name':'Ben','_accountId':22,'heroId':2,'kills':2}]}
    ],**extra}


def test_operator_checkpoints_survive_offline_and_import_as_incomplete(tmp_path):
    hud=tmp_path/'hud.db'; dsm=tmp_path/'dsm.db'
    with MatchBackup(hud) as backup:
        bridge=PanoramaTelemetryServer(port=0, match_backup=backup)
        try:
            bridge.publish(frame(),match_id='123')
            assert bridge.queue_intermediate_match()
            assert not bridge.queue_intermediate_match()  # same snapshot exactly once
            bridge.publish(frame('12:00',8),match_id='123')
            assert bridge.queue_intermediate_match()
            bridge.publish(None,match_id=None)
            with pytest.raises(ValueError): bridge.queue_intermediate_match()
        finally: bridge.close()
    # The receiver was offline for both sends. It starts from zero after HUD restart.
    with MatchBackup(hud) as backup:
        bridge=PanoramaTelemetryServer(port=0,match_backup=backup)
        lane=StatsLanServer('127.0.0.1','secret',bridge.stats,port=0,
                            intermediate_match_page=bridge.intermediate_match_page)
        db=HistoryStore(dsm)
        try:
            url=worker.intermediate_matches_endpoint(lane.url)
            with pytest.raises(HTTPError) as err:
                worker.get_intermediate_matches_page(url.replace('secret','invalid'))
            assert err.value.code==403
            stop,received=Event(),Event()
            def sink(records):
                db.ingest_intermediate_matches(records)
                received.set()
            collector=Thread(target=worker.poll_intermediate_matches,args=(url,sink,stop),daemon=True)
            collector.start()
            try: assert received.wait(5)
            finally: stop.set();collector.join(5)
            assert len(db.intermediate_matches())==2
            assert not db.matches() and not db.final_matches()
            result=db.matches(include_incomplete=True)[0]
            assert result['match_id']=='123' and result['winning_side'] is None
            assert result['players'][0]['kills']==8 and result['duration_seconds']==720
            # Poll restart cannot duplicate checkpoints. Native final supersedes
            # normal history without deleting the operator's separate snapshots.
            page=worker.get_intermediate_matches_page(url)
            db.ingest_intermediate_matches(page['records'])
            assert len(db.intermediate_matches())==2
            db.record_match({**frame('14:00',10,final=True,winningSide=2),'matchId':'123'})
            db.ingest_intermediate_matches(page['records'])
            assert db.matches()[0]['players'][0]['kills']==10
            assert db.matches()[0]['winning_side']==2
            assert len(db.intermediate_matches())==2
            bridge.publish(frame('14:00',10,matchEnded=True),match_id='123')
            with pytest.raises(ValueError): bridge.queue_intermediate_match()
        finally: db.close();lane.close();bridge.close()
    reopened=HistoryStore(dsm)
    try: assert len(reopened.intermediate_matches())==2
    finally: reopened.close()


def test_hud_checkpoint_button_and_dsm_archive_menu(tmp_path):
    from PySide6.QtCore import QSettings, QTimer
    from PySide6.QtWidgets import QApplication, QComboBox, QDialog
    from observer_assist.hud_manager import HudManager
    from stat_manager.qt_history import HistoryPanel
    app=QApplication.instance() or QApplication([])
    settings=QSettings(str(tmp_path/'hud.ini'),QSettings.Format.IniFormat)
    hud=HudManager(settings=settings,hud_directory=tmp_path/'huds')
    db=HistoryStore(tmp_path/'dsm.db')
    panel=HistoryPanel(db,lambda value,**kwargs:value.format(**kwargs))
    try:
        bridge=hud._start_overlay_server()
        bridge.publish(frame(),match_id='123')
        hud.intermediate_match_button.click()
        assert 'Снимок сохранён' in hud.intermediate_match_status.text()
        bridge.publish(frame('12:00',8),match_id='123')
        hud.intermediate_match_button.click()
        db.ingest_intermediate_matches(bridge.intermediate_match_page()['records'])
        # Existing HUD archive menu exposes all explicit snapshots with match
        # chooser and local CSV/JSON export; duplicate match IDs listed once.
        action=next(a for a in panel.sync_menu.actions() if a.text()=='Промежуточные снимки HUD…')
        observed=[]
        def inspect():
            dialog=app.activeModalWidget()
            if isinstance(dialog,QDialog):
                chooser=dialog.findChild(QComboBox)
                observed.append((dialog.windowTitle(),chooser.count()))
                dialog.reject()
        QTimer.singleShot(100,inspect)
        action.trigger()
        assert observed==[('Промежуточные снимки HUD…',2)]
    finally: panel.close();db.close();hud.close()
