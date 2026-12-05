from contextlib import closing
from datetime import date
import pytest
from test_dsm_history_lan import add_game
from test_alt3_qualification_rates import frame
from stat_manager.history import HistoryStore
from stat_manager.network_export import OverlayHistoryFeed
from observer_assist.dsm_overlay_history import decode_history,lan_history_id,parse_lan_history_scope
from observer_assist.tournament_analytics import tournament_analytics


def test_series_sides_repeat_meetings_and_reopen(tmp_path):
    path=tmp_path/'db'
    with closing(HistoryStore(path)) as db:
        tid=db.save_tournament('Cup')
        a=db.save_team(tid,'A',['1']);b=db.save_team(tid,'B',['2'])
        c=db.save_team(tid,'C',['3'])
        add_game(db,tid,100,5)
        add_game(db,tid,101,5,swap=True)
        row=frame(102,2,1,600,1000,0,300)
        row.update(winningSide=2,startedAt=1796480000)
        db.record_match(row,tournament_id=tid,season='Qualification')
        add_game(db,tid,103,6)
        add_game(db,tid,104,6,season='Main')
        groups=db.series_suggestions(tid)
        assert len(groups)==2
        q=next(r for r in groups if r['season']=='Qualification')
        assert set(q['match_ids'])=={'100','101','102','103'}
        series=db.save_series(tid,a,b,'Qualification',3,['100','102','101'])
        result=db.tournament_series(tid)[0]
        assert (result['score_a'],result['score_b'],result['winner_team_id'],result['status'])==(2,1,a,'finished')
        with pytest.raises(ValueError):db.save_series(tid,a,b,'Qualification',1,['100'])
        with pytest.raises(ValueError):db.save_series(tid,a,b,'Main',1,['103'])
        rematch=db.save_series(tid,b,a,'Qualification',1,['103'])
        tech=db.save_series(tid,a,c,'Main',1,technical_winner_id=c)
        assert len(db.tournament_series(tid))==3
        assert next(r for r in db.tournament_series(tid) if r['id']==tech)['status']=='technical'
        assert next(r for r in db.tournament_series(tid) if r['id']==rematch)['score_b']==1
        db.set_team_status(tid,[a,c],'qualified')
        db.set_team_status(tid,[b],'eliminated')
    with closing(HistoryStore(path)) as db:
        assert db.qualified_team_ids(tid)=={a,c}
        assert len(db.tournament_series(tid))==3
        db.remove_series(tid,series)
        assert len(db.matches(tournament_id=tid))==5
        assert len(db.tournament_series(tid))==2
        assert {i for g in db.series_suggestions(tid) for i in g['match_ids']}=={'100','101','102','104'}


def test_qualified_lan_scope_keeps_real_match_result(tmp_path):
    with closing(HistoryStore(tmp_path/'db')) as db:
        tid=db.save_tournament('Cup')
        a=db.save_team(tid,'A',['1']);b=db.save_team(tid,'B',['2']);db.save_team(tid,'C',['3'])
        add_game(db,tid,100,5)
        add_game(db,tid,101,5,swap=True)
        add_game(db,tid,102,6,season='Main')
        db.record_match(frame(103,2,3,600,10000,0,1000),tournament_id=tid,season='Qualification')
        db.set_team_status(tid,[a],'qualified')
        db.set_team_status(tid,[b],'eliminated')
        key=lan_history_id(tid,season='Qualification',qualified=True)
        assert parse_lan_history_scope(key)==(tid,'Qualification',None,True)
        feed=OverlayHistoryFeed(lambda:db)
        data=decode_history(feed(key))
        assert set(m['id'] for m in data['matches'])=={'100','101'}
        assert all(len(m['players'])==1 for m in data['matches'])
        report=tournament_analytics(data)
        assert [t['name'] for t in report['teams']]==['A']
        assert report['teams'][0]['wins']==2
        assert [p['name'] for p in report['players']]==['Player 1']
        assert len(decode_history(feed(lan_history_id(tid)))['matches'])==4


def test_editor_and_status_dialog(tmp_path):
    from PySide6.QtWidgets import QApplication
    from stat_manager.qt_series_journal import TournamentJournalDialog,SeriesEditor
    app=QApplication.instance() or QApplication([])
    with closing(HistoryStore(tmp_path/'db')) as db:
        tid=db.save_tournament('Cup')
        a=db.save_team(tid,'A',['1']);db.save_team(tid,'B',['2'])
        add_game(db,tid,100,5)
        dialog=TournamentJournalDialog(None,db,tid,lambda x:x,'Qualification')
        assert dialog.suggestions.rowCount()==1
        editor=SeriesEditor(dialog,db,tid,lambda x:x,suggestion=dialog.groups[0])
        editor.best.setValue(1)
        assert editor.cards.count()==1
        assert len(editor.cards.selectedItems())==1
        editor._save()
        dialog.refresh()
        assert dialog.series_table.rowCount()==1 and dialog.suggestions.rowCount()==0
        dialog.team_table.selectRow(0)
        dialog.status.setCurrentIndex(dialog.status.findData('qualified'))
        dialog.apply_status()
        assert db.qualified_team_ids(tid)=={a}
        dialog.close()
