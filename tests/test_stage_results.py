from contextlib import closing
from datetime import datetime, timezone
import pytest
from stat_manager.history import HistoryStore
from test_alt3_qualification_rates import frame


def populate(db):
    tid=db.save_tournament('Cup')
    teams={i:db.save_team(tid,f'Team {i}',[str(i)]) for i in range(1,7)}
    return tid,teams


def game(db,tid,mid,a,b,winner,stage='Qualification'):
    row=frame(mid,a,b,600,10000,1,1000)
    row['winningSide']=2 if winner==a else 3
    row['startedAt']=datetime(2026,12,5,10,tzinfo=timezone.utc).timestamp()+1000*mid
    db.record_match(row,tournament_id=tid,season=stage)


def test_qualification_bo1_and_technical_wins_and_stage_persistence(tmp_path):
    path=tmp_path/'db'
    with closing(HistoryStore(path)) as db:
        tid,t=populate(db)
        game(db,tid,1,1,2,1)
        game(db,tid,2,3,1,3) # earlier winner lost in a later round
        db.save_series(tid,t[4],t[5],'Qualification',1,technical_winner_id=t[4])
        p=db.stage_result_preview(tid,'Qualification',bo1=True,qualification=True)
        assert not p['blockers'] and not p['reasons']
        assert len(p['encounters'])==3
        assert {r['team_id'] for r in p['rows'] if r['outcome']=='advanced'}=={t[3],t[4]}
        assert next(r for r in p['rows'] if r['team_id']==t[4])['tech_wins']==1
        assert p['unplayed']==1
        assert db.qualified_team_ids(tid)==set() # preview does not write
        db.confirm_stage_result(tid,p)
        assert db.qualified_team_ids(tid)=={t[3],t[4]}
        assert next(r for r in db.team_statuses(tid) if r['id']==t[6])['status']=='qualification'
        # Played map stats still contain only two matches.
        assert len(db.matches(tournament_id=tid))==2
        game(db,tid,3,3,4,4,'Main')
        game(db,tid,4,4,3,4,'Main')
        assert db.stage_result_preview(tid,'Main')['blockers']
        db.save_series(tid,t[3],t[4],'Main',3,['3','4'])
        main=db.stage_result_preview(tid,'Main')
        assert len(main['encounters'])==1
        assert next(r for r in main['rows'] if r['team_id']==t[4])['wins']==1
        db.confirm_stage_result(tid,main)
        assert db.qualified_team_ids(tid)=={t[3],t[4]}
    with closing(HistoryStore(path)) as db:
        assert db.saved_stage_result(tid,'Qualification')==p
        assert db.saved_stage_result(tid,'Main')==main
        assert set(db.journal_stages(tid))=={'Qualification','Main'}


def test_stage_rules_refuse_ambiguity_and_stale_preview(tmp_path):
    with closing(HistoryStore(tmp_path/'db')) as db:
        tid,t=populate(db)
        game(db,tid,1,1,2,1)
        game(db,tid,2,2,3,2)
        knockout=db.stage_result_preview(tid,'Qualification',bo1=True)
        assert 'after_loss' in knockout['reasons']
        assert 'tie' in db.stage_result_preview(tid,'Qualification',bo1=True,rule='top',top=1)['reasons']
        assert 'choose_decisive' in db.stage_result_preview(tid,'Qualification',bo1=True,rule='decisive')['reasons']
        chosen=db.stage_result_preview(tid,'Qualification',bo1=True,rule='decisive',decisive=['m:2'])
        assert not chosen['reasons']
        assert {r['team_id'] for r in chosen['rows'] if r['outcome']=='advanced'}=={t[2]}
        db.register_match_intake(['999'],tid,'Qualification')
        with pytest.raises(ValueError):db.confirm_stage_result(tid,chosen)
        newer=db.stage_result_preview(tid,'Qualification',bo1=True,rule='decisive',decisive=['m:2'])
        assert ['queue','999'] in newer['blockers']
        assert db.saved_stage_result(tid,'Qualification') is None
        db.revise_match_intake('999',None,tid,'Qualification')
        db.confirm_stage_result(tid,chosen)
        assert db.saved_stage_result(tid,'Qualification')==chosen


def test_stage_dialog_switch_and_apply(tmp_path):
    from PySide6.QtWidgets import QApplication
    from stat_manager.qt_series_journal import TournamentJournalDialog
    app=QApplication.instance() or QApplication([])
    with closing(HistoryStore(tmp_path/'db')) as db:
        tid,t=populate(db)
        game(db,tid,1,1,2,1)
        db.save_series(tid,t[3],t[4],'Qualification',1,technical_winner_id=t[3])
        db.save_series(tid,t[1],t[3],'Final',1,technical_winner_id=t[3])
        dlg=TournamentJournalDialog(None,db,tid,lambda x:x,'Qualification')
        dlg.show();app.processEvents()
        assert dlg.stage_table.rowCount()==4
        assert dlg.bo1.isChecked() and dlg.qualification.isChecked()
        assert dlg.stage_apply.isEnabled()
        dlg.stage_apply.click()
        assert dlg.changed and db.qualified_team_ids(tid)=={t[1],t[3]}
        assert not dlg.stage_apply.isEnabled()
        dlg.stage_selector.setCurrentIndex(dlg.stage_selector.findData('Final'))
        assert dlg.stage_table.rowCount()==2
        assert not dlg.qualification.isChecked()
        assert dlg.stage_apply.isEnabled()
        dlg.stage_apply.click()
        assert db.qualified_team_ids(tid)=={t[1],t[3]}
        assert db.saved_stage_result(tid,'Final')['rows'][0]['team_id']==t[3]
        dlg.close()


def test_reconcile_queue_automatically_preserves_actual_matches(tmp_path):
    with closing(HistoryStore(tmp_path/'db')) as db:
        tid,t=populate(db)
        other=db.save_tournament('Other')
        db.register_match_intake(['14903870','149038702','999'],tid,'Qualification')
        db.register_match_intake(['333'],other,'Main')
        row=frame(149038702,1,2,600,10000,1,1000)
        db.record_match(row,tournament_id=tid,season='Qualification')
        assert db.reconcile_match_intake(['999','333'])==1
        assert db.match_intake_contexts(['14903870','149038702','999','333'])=={
            '149038702':(tid,'Qualification'),'999':(tid,'Qualification'),'333':(other,'Main')}
        p=db.stage_result_preview(tid,'Qualification',bo1=True)
        assert p['blockers']==[['queue','999']]
        db.reconcile_match_intake(['333'])
        p=db.stage_result_preview(tid,'Qualification',bo1=True)
        assert not p['blockers']
        assert len(p['encounters'])==1
        assert db.matches(match_id='149038702')[0]['final']
        db.confirm_stage_result(tid,p)


def test_startup_reconciles_old_wrong_ids_and_no_extra_button(tmp_path):
    from PySide6.QtWidgets import QApplication
    from stat_manager.stat_manager_ui import StatManagerWindow
    from stat_manager.qt_series_journal import TournamentJournalDialog
    app=QApplication.instance() or QApplication([])
    settings=tmp_path/'settings.json'
    window=StatManagerWindow(settings,start_workers=False)
    db=window.history_store
    tid,t=populate(db)
    dbpath=db.path
    db.register_match_intake(['149038702','999'],tid,'Qualification')
    db.record_match(frame(149038702,1,2,600,10000,1,1000),tournament_id=tid,season='Qualification')
    window.final_ids_edit.setPlainText('149038702\n999')
    assert window.save_settings()
    window.close()
    # Simulate a stale legacy registration left by an older release.
    with closing(HistoryStore(dbpath)) as db:
        db.register_match_intake(['14903870'],tid,'Qualification')
    window=StatManagerWindow(settings,start_workers=False)
    try:
        db=window.history_store
        assert not db.match_intake_contexts(['14903870'])
        assert db.matches(match_id='149038702')[0]['final']
        assert db.match_intake_contexts(['999'])
        dlg=TournamentJournalDialog(window,db,tid,lambda x:x,'Qualification')
        dlg.show();app.processEvents()
        assert not hasattr(dlg,'forget_id')
        assert dlg.preview['blockers']==[['queue','999']]
        # Bad list syntax must never remove a real waiting registration.
        window.final_ids_edit.setPlainText('invalid')
        assert window.save_settings()
        assert db.match_intake_contexts(['999'])
        # A valid edited list is authoritative without operator cleanup.
        window.final_ids_edit.setPlainText('149038702')
        assert window.save_settings()
        dlg.refresh()
        assert dlg.stage_apply.isEnabled()
        assert not db.match_intake_contexts(['999'])
        dlg.close()
    finally:
        window.close()


def test_undefeated_qualification_allows_repeated_attempts_and_technical_results(tmp_path):
    from PySide6.QtWidgets import QApplication
    from stat_manager.qt_series_journal import TournamentJournalDialog
    app=QApplication.instance() or QApplication([])
    with closing(HistoryStore(tmp_path/'db')) as db:
        tid,t=populate(db)
        # Team 1 can play after losing, yet never qualifies. Team 2 remains
        # undefeated, team 4 advances through a technical victory, and
        # team 6 has a technical loss even though it wins a real match.
        for mid,a,b,winner in [(1,1,2,2),(2,1,3,1),(3,1,2,2),
                               (4,1,3,1),(5,6,3,6)]:
            game(db,tid,mid,a,b,winner)
        db.save_series(tid,t[4],t[5],'Qualification',1,technical_winner_id=t[4])
        db.save_series(tid,t[2],t[6],'Qualification',1,technical_winner_id=t[2])
        knockout=db.stage_result_preview(tid,'Qualification',bo1=True,rule='knockout')
        assert {'multiple_losses','after_loss'} <= set(knockout['reasons'])
        preview=db.stage_result_preview(tid,'Qualification',bo1=True,rule='undefeated',qualification=True)
        assert not preview['reasons'] and not preview['blockers']
        assert {r['team_id'] for r in preview['rows'] if r['outcome']=='advanced'}=={t[2],t[4]}
        assert next(r for r in preview['rows'] if r['team_id']==t[6])['tech_losses']==1
        dialog=TournamentJournalDialog(None,db,tid,lambda x:x,'Qualification')
        dialog.show();app.processEvents()
        assert dialog.rule.currentData()=='undefeated'
        assert dialog.stage_apply.isEnabled()
        dialog.stage_apply.click()
        assert db.qualified_team_ids(tid)=={t[2],t[4]}
        assert db.saved_stage_result(tid,'Qualification')==preview
        assert len(db.matches(tournament_id=tid))==5
        dialog.close()
