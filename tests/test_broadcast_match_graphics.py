from contextlib import closing
from stat_manager.history import HistoryStore
from stat_manager.history_capture import HistoryCapture
from stat_manager.export_profiles import profile_rows
from stat_manager.tournament_exports import tournament_table, live_rates_table
from stat_manager.report_exports import report_id
from stat_manager.source_tv import match_snapshot


def roster():
    return [{'side':side,'players':[
        {'accountId':side*10+i,'heroId':i+1,'hero':'Hero','name':f'{side}-{i}',
         'kills':0,'deaths':0,'assists':1,'ownedItems':[100+i,200+i],'heroDamage':300}
        for i in range(6)]} for side in (2,3)]


def test_broadcast_graphics_restart_and_first_blood(tmp_path):
    path=tmp_path/'history.db'
    teams=roster()
    teams[0]['players'][2]['kills']=1
    frame={'matchId':'12000001','teams':teams,'gameClock':'02:00','status':'live'}
    with closing(HistoryStore(path)) as db:
        cup=db.save_tournament('Cup')
        a=db.save_team(cup,'Amber',['22'])
        b=db.save_team(cup,'Blue',['32'])
        capture=HistoryCapture(db,season='A',tournament_provider=lambda:cup)
        capture.observe('match',frame)
    teams[0]['players'][2]['kills']=8
    with closing(HistoryStore(path)) as db:
        db.record_match({**frame,'matchEnded':True,'winningSide':2})
        event=db.matches()[0]
        assert event['first_blood_player']=='2-2' and event['first_blood_seconds'] is None
        db.save_series(cup,a,b,'A',1,technical_winner_id=a)
        def rows(identifier):return profile_rows(*tournament_table(db,identifier))
        mvp,=rows(f'match-latest-final-mvp-{cup}')
        assert mvp['name']=='2-2' and mvp['item_1']==102 and mvp['hero_name']=='Hero'
        assert mvp['first_blood_player']=='2-2' and mvp['winner_team']=='Amber'
        assert len(rows('match-latest-final-players'))==12
        standings=rows(report_id(cup,'standings',season='A'))
        assert [(r['team_name'],r['points']) for r in standings]==[('Amber',3),('Blue',0)]
        db.save_tournament('Cup',cup,scoring=(5,-1))
        assert [r['points'] for r in rows(report_id(cup,'standings',season='A'))]==[5,-1]
        assert db.tournament_scoring(db.save_tournament('Other'))==(3,0)
        db.record_match({**frame,'matchId':'12000002'})
        assert db.matches(match_id='12000002',include_incomplete=True)[0]['first_blood_player'] is None


def test_official_event_on_source_tv_and_live_rates():
    event={'name':'First','side':3,'gameSeconds':92}
    packet={'matchId':'123','firstBlood':event,'players':[]}
    assert match_snapshot('123',packet)['firstBlood']==event
    assert 'firstBlood' not in match_snapshot('234',packet)
    rows=profile_rows(*live_rates_table([(2,0,roster()[0]['players'][0])],'02:00'))
    assert rows[0]['damage_per_minute']==150


def test_choose_another_feed_from_open_sync_dialog(tmp_path,monkeypatch):
    from PySide6.QtWidgets import QApplication,QDialog,QPushButton
    from stat_manager.stat_manager_ui import StatManagerWindow
    app=QApplication.instance() or QApplication([])
    window=StatManagerWindow(tmp_path/'settings.json',start_workers=False)
    try:
        def interact(dialog):
            if dialog is window.cloud_dialog:
                next(b for b in dialog.findChildren(QPushButton) if b.text()=='Выбрать данные…').click()
                assert dialog.dataset=='match-latest-final-mvp'
                assert dialog.connect_button.isEnabled() and 'MVP' in dialog.tab.text()
            else:
                assert dialog.parent() is window.cloud_dialog
                window.select_broadcast_mode('last-mvp')
            return QDialog.DialogCode.Accepted
        monkeypatch.setattr(QDialog,'exec',interact)
        window.open_cloud_sync()
    finally:window.close()


def test_scoring_editor_persists_per_tournament(tmp_path):
    from PySide6.QtWidgets import QApplication
    from stat_manager.qt_tournaments import TournamentSetupDialog
    app=QApplication.instance() or QApplication([])
    path=tmp_path/'history.db'
    with closing(HistoryStore(path)) as db:
        cup=db.save_tournament('Cup')
        other=db.save_tournament('Other')
        dialog=TournamentSetupDialog(None,db,str,cup)
        dialog.win_points.setValue(2)
        dialog.loss_points.setValue(-1)
        dialog.save_tournament()
        dialog.load(other)
        assert (dialog.win_points.value(),dialog.loss_points.value())==(3,0)
        dialog.close()
    with closing(HistoryStore(path)) as reopened:
        assert reopened.tournament_scoring(cup)==(2,-1)
