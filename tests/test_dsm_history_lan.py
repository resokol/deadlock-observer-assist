from contextlib import closing
from datetime import date,datetime,timezone
import pytest

from observer_assist.dsm_overlay_history import (
    lan_history_id,parse_lan_history_id,fetch_lan_history,validate_lan_history_url)
from observer_assist.tournament_analytics import tournament_analytics
from stat_manager.history import HistoryStore
from stat_manager.network_export import OverlayHistoryFeed,start_export,snapshot_payload
from test_alt3_qualification_rates import frame


def add_game(db,event,mid,day,*,season='Qualification',swap=False,final=True):
    row=frame(mid,2 if swap else 1,1 if swap else 2,600,6000,2,1000)
    row.update(startedAt=int(datetime(2026,12,day,10,tzinfo=timezone.utc).timestamp()),
               winningSide=3 if swap else 2,final=final,matchEnded=final)
    db.record_match(row,tournament_id=event,season=season)


def test_lan_history_fixed_scope_updates_and_auth(tmp_path):
    with closing(HistoryStore(tmp_path/'db',timezone='Europe/Moscow')) as db:
        event=db.save_tournament('Cup')
        db.save_team(event,'A',['1']);db.save_team(event,'B',['2'])
        add_game(db,event,100,5)
        add_game(db,event,101,5,swap=True)
        add_game(db,event,102,6,season='Main')
        add_game(db,event,103,5,final=False)
        clock=[0.]
        feed=OverlayHistoryFeed(lambda:db,clock=lambda:clock[0])
        server=start_export('127.0.0.1/8','test-key',lambda:snapshot_payload({},[]),port=0,
                            overlay_history=feed)
        try:
            all_url=server.profile_url(lan_history_id(event))
            stage_url=server.profile_url(lan_history_id(event,season='Qualification'))
            day_url=server.profile_url(lan_history_id(event,day=date(2026,12,5)))
            all_data=fetch_lan_history(all_url)
            day=fetch_lan_history(day_url)
            assert {m['id'] for m in all_data['matches']}=={'100','101','102'}
            assert {m['id'] for m in day['matches']}=={'100','101'}
            assert {m['id'] for m in fetch_lan_history(stage_url)['matches']}=={'100','101'}
            a=next(t for t in tournament_analytics(day)['teams'] if t['name']=='A')
            assert a['matches']==2 and a['wins']==2 and a['winRate']==1
            add_game(db,event,104,5,swap=True)
            add_game(db,event,104,5,swap=True)  # repeated ID does not double count
            assert len(fetch_lan_history(day_url)['matches'])==2  # shared short cache
            clock[0]=11.
            fresh=fetch_lan_history(day_url)
            assert {m['id'] for m in fresh['matches']}=={'100','101','104'}
            assert next(t for t in tournament_analytics(fresh)['teams'] if t['name']=='A')['wins']==3
            with pytest.raises(ValueError):fetch_lan_history(day_url.replace('test-key','wrong'))
            with pytest.raises(ValueError):fetch_lan_history(server.profile_url(lan_history_id(event+1000)))
            assert parse_lan_history_id(lan_history_id(event,season='Квалификация'))==(event,'Квалификация',None)
            for invalid in (all_url.replace('127.0.0.1','8.8.8.8'),all_url.replace('test-key',''),
                            all_url.replace('http:','https:'),server.data_url()):
                with pytest.raises(ValueError):validate_lan_history_url(invalid)
        finally:server.close()


def test_hud_poll_keeps_last_good_snapshot_and_reconnects(tmp_path):
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QApplication
    from PySide6.QtTest import QTest
    from observer_assist.tournament_panel import TournamentPanel
    from observer_assist.tournaments import TournamentStore
    app=QApplication.instance() or QApplication([])
    def until(predicate):
        for _ in range(300):
            if predicate():return
            QTest.qWait(10)
        assert predicate()
    with closing(HistoryStore(tmp_path/'dsm.db')) as db, TournamentStore(tmp_path/'hud.db') as hud:
        cup=db.save_tournament('Cup')
        db.save_team(cup,'A',['1']);db.save_team(cup,'B',['2'])
        add_game(db,cup,100,5)
        tid=hud.create('Cup')
        before=hud.get(tid)
        settings=QSettings(str(tmp_path/'hud.ini'),QSettings.Format.IniFormat)
        settings.setValue('tournament/active',tid)
        clock=[0.]
        server=start_export('127.0.0.1/8','test-key',lambda:snapshot_payload({},[]),port=0,
            overlay_history=OverlayHistoryFeed(lambda:db,clock=lambda:clock[0]))
        panel=TournamentPanel(hud,settings,lambda:None)
        try:
            url=server.profile_url(lan_history_id(cup))
            panel.set_dsm_history_url(url)
            until(lambda:panel.dsm_history is not None)
            assert len(panel.dsm_history['matches'])==1 and hud.get(tid)==before
            add_game(db,cup,101,5)
            clock[0]=11.
            until(lambda:not panel._dsm_pending)
            panel._poll_dsm_history()
            until(lambda:len(panel.dsm_history['matches'])==2)
            server.close()
            panel._poll_dsm_history()
            until(lambda:not panel._dsm_pending)
            assert len(panel.dsm_history['matches'])==2
            assert settings.value('tournament/dsmHistoryUrl')==url
            panel._clear_dsm_history()
            assert panel.dsm_history is None and not panel._dsm_timer.isActive()
            assert not settings.value('tournament/dsmHistoryUrl')
            assert hud.get(tid)==before
        finally:
            panel.stop();panel.close()
            server.close()
