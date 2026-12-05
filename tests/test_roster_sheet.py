from copy import deepcopy
import pytest
from observer_assist.roster_sheet import (RosterEntry,read_grid,parse_rosters,column_rosters,
    google_csv_url,nickname_score,suggest_lineup)
from observer_assist.tournaments import TournamentStore,TournamentHistory
from stat_manager.history import HistoryStore
from stat_manager.tournament_exports import tournament_table,export_id
from stat_manager.export_profiles import profile_rows


BLOCKS="""1. Team Alpha,,,2. Team Beta,
Captain,CaptainAlpha,,Captain,CaptainBeta
Player 1,AlphaOne,,Player 1,BetaOne
Player 2,AlphaTwo,,Player 2,BetaTwo
Player 3,AlphaThree,,Player 3,BetaThree
Player 4,AlphaFour,,Player 4,BetaFour
Player 5,AlphaFive,,Player 5,BetaFive
Coach,CaptainAlpha,,Coach,CoachBeta
Stand-in 1,AlphaReserve,,Stand-in 1,BetaReserve
Manager,SomeManager,,Manager,OtherManager
,,,,
3. Team Gamma,,,4. Team Delta,
Captain,GammaCaptain,,Captain,DeltaCaptain
Player 1,GammaCaptain,,Player 1,DeltaOne
Player 2,GammaTwo,,Player 2,DeltaTwo
"""


def entries():
    return parse_rosters(read_grid(BLOCKS))


def test_matrix_repeats_horizontal_vertical_and_excludes_staff():
    rows=entries()
    assert len({p.team for p in rows})==4
    assert len([p for p in rows if p.team=='Team Alpha'])==7
    assert len([p for p in rows if p.team=='Team Gamma'])==2
    assert not any(p.name in ('SomeManager','CoachBeta') for p in rows)
    assert not any(p.account for p in rows)


def test_flat_columns_and_explicit_mapping():
    rows=read_grid('Comment\tNickname\tSteam ID\tTeam\tRole\nfoo\tNickname A\t76561197960265828\tA\tPlayer\nfoo\tNickname B\t\t\tStand-in\nfoo\tStaff\t\t\tCoach')
    parsed=parse_rosters(rows)
    assert [(p.team,p.name,p.account) for p in parsed]==[('A','Nickname A',100),('A','Nickname B',None)]
    custom=read_grid('abc;xyz;q\nA;Nick;123')
    assert column_rosters(custom,0,{'team':0,'name':1,'account':2})==[RosterEntry('A','Nick',123,'player')]
    assert google_csv_url('https://docs.google.com/spreadsheets/d/ExampleSheetId0123456789ABCDEFGHIJ/edit?usp=sharing#gid=42').endswith('format=csv&gid=42')
    with pytest.raises(ValueError):google_csv_url('https://example.test/a')
    with pytest.raises(ValueError):parse_rosters(read_grid('Team,Nick,Steam ID\nA,Name,123\nB,Name,123'))


def game(mid='100',reverse=False):
    groups=[]
    for side,t in ((2,'Alpha'),(3,'Beta')) if not reverse else ((2,'Beta'),(3,'Alpha')):
        names=[f'Captain{t}',f'{t}One',f'{t}Two',f'{t}Three',f'{t}Four',f'{t}Five']
        names[0]=names[0].upper()+'!'
        names[1]=names[1][:-1]+'X'
        groups.append({'side':side,'players':[{'name':n,'accountId':(100 if t=='Alpha' else 200)+i,
            'heroId':i+1,'kills':i+1,'deaths':1,'assists':2,'heroDamage':1000+i} for i,n in enumerate(names)]})
    return {'matchId':mid,'teams':groups,'final':True,'matchEnded':True,'winningSide':2 if not reverse else 3,'gameClock':'23:00'}


def test_hud_import_then_real_account_binding_and_display(tmp_path):
    with TournamentStore(tmp_path/'hud.db') as store:
        event=store.create('Cup')
        stats=store.import_rosters(event,entries())
        assert stats['teams']==4
        original=store.get(event)
        assert store.import_rosters(event,entries())['players']==0
        assert store.get(event)==original
        frame=game()
        left,right=store.known_match_teams(event,frame)
        # Entire visible roster corroborates fuzzy display before any account
        # is saved; a single similar nickname cannot be used by mistake.
        from observer_assist.hud_nicknames import with_tournament_display_names
        h=TournamentHistory(store.get(event),left,right)
        assert with_tournament_display_names(frame,{},h)['teams'][0]['players'][1]['displayName']=='AlphaOne'
        partial={'teams':[{'side':2,'players':[frame['teams'][0]['players'][1]]}]}
        assert h.sheet_display_names(partial)=={}
        left2,right2,count=store.import_match(event,frame,left=left,right=right)
        assert (left,right)==(left2,right2) and count==0
        data=store.get(event)
        p=next(p for t in data['teams'] if t['id']==left for p in t['players'] if p['displayName']=='AlphaOne')
        assert p['accountId']==101
        history=TournamentHistory(data,left,right)
        assert history.player_display_name(2,frame['teams'][0]['players'][1])=='AlphaOne'
        store.record(event,left,right,2,frame)
        # Reversed sides keep player IDs and displayed names.
        assert store.known_match_teams(event,game('101',True))==(right,left)
        store.import_match(event,game('101',True),left=right,right=left)
        store.record(event,right,left,3,game('101',True))
        before=store.get(event)
        with pytest.raises(ValueError):
            store.import_rosters(event,[RosterEntry('New team','Other'),RosterEntry('Team Beta','BetaOne',101)])
        assert store.get(event)==before


def test_dsm_final_without_hud_import_then_later_ids_and_aliases(tmp_path):
    store=HistoryStore(tmp_path/'dsm.db')
    try:
        cup=store.save_tournament('Cup')
        frame=game()
        store.record_match(frame,tournament_id=cup)
        assert store.matches(tournament_id=cup)[0]['amber_team_id'] is None
        result=store.import_rosters(cup,entries())
        assert result['teams']==4
        assert store.import_rosters(cup,entries())['players']==0
        match=store.matches(tournament_id=cup)[0]
        assert (match['amber_team'],match['sapphire_team'])==('Team Alpha','Team Beta')
        assert match['players'][1]['name']=='AlphaOne'
        # Raw observation remains accessible, canonical label in all reports.
        assert store._db.execute("SELECT name FROM player_results WHERE match_id='100' AND identity='account:101'").fetchone()[0]=='AlphaOnX'
        store.record_match(game('101',True),tournament_id=cup)
        row=next(p for p in store.summary(tournament_id=cup) if p['account_id']=='101')
        assert row['name']=='AlphaOne' and row['matches']==2 and row['wins']==2
        analytics=store.tournament_analytics_data(cup)[0]
        assert len(analytics['matches'])==2
        rows=profile_rows(*tournament_table(store,export_id(cup,'broadcast')))
        assert next(p for p in rows if p['record_type']=='player' and p['account_id']=='101')['name']=='AlphaOne'
        assert store.import_rosters(cup,[RosterEntry('Team Alpha','AlphaOne',101)])['updated']==1
        with pytest.raises(ValueError):store.import_rosters(cup,[RosterEntry('Team Beta','BetaOne',101)])
        assert len(store.matches(tournament_id=cup))==2
    finally:store.close()


def test_similar_names_never_merge_without_roster_evidence(tmp_path):
    store=HistoryStore(tmp_path/'dsm.db')
    try:
        cup=store.save_tournament('Cup')
        store.import_rosters(cup,entries())
        frame=game()
        for group in frame['teams']:
            for i,p in enumerate(group['players']):
                if i>1:p['name']='Unrelated'+str(i)
        store.record_match(frame,tournament_id=cup)
        assert store.matches()[0]['amber_team_id'] is None
        assert store._db.execute('SELECT count(*) FROM tournament_sheet_rosters WHERE account_id IS NOT NULL').fetchone()[0]==0
        assert nickname_score('abc','abd')==0
        assert nickname_score('Alpha-One','ALPHA_one')==2
    finally:store.close()


def test_hud_roster_sync_preserves_official_nicks_in_dsm(tmp_path):
    from observer_assist.hud_export import full_export
    from stat_manager.hud_import import apply_hud_import
    with TournamentStore(tmp_path/'hud.db') as hud:
        event=hud.create('Cup')
        hud.import_rosters(event,entries())
        db=HistoryStore(tmp_path/'dsm.db')
        try:
            assert apply_hud_import(db,full_export(None,tournaments=[hud.get(event)]))['applied']
            cup=db.tournaments()[0]['id']
            assert len(db.sheet_roster_entries(cup))==len(entries())
            db.record_match(game(),tournament_id=cup)
            assert db.matches(tournament_id=cup)[0]['amber_team']=='Team Alpha'
            assert next(r for r in db.summary(tournament_id=cup) if r['account_id']=='101')['name']=='AlphaOne'
        finally:db.close()


def test_thirteen_parallel_name_only_rosters(tmp_path):
    from stat_manager.multi_hud import MultiState
    db=HistoryStore(tmp_path/'dsm.db')
    try:
        cup=db.save_tournament('Cup')
        entries=[RosterEntry(f'Team {team}',f'Player{team:02d}Letter{chr(65+n)}')
                 for team in range(1,27) for n in range(6)]
        db.import_rosters(cup,entries)
        state=MultiState(tuple(f'http://127.0.0.1:{54000+i}/api/v1/stats?token=test' for i in range(13)),
                         db,tournament_provider=lambda:cup)
        for i in range(1,14):
            frame={'matchId':str(100+i),'status':'live','sampledAt':1000,'gameClock':'20:00',
                   'final':True,'matchEnded':True,'winningSide':2,'nativeMatchLive':False,
                   'finalEvidence':'native-visible-match-end','matchBinding':'native-lifecycle-v2','teams':[
                       {'side':side,'players':[{'name':f'Player{team:02d}Letter{chr(65+n)}',
                           'accountId':team*100+n,'heroId':n+1,'kills':n,'deaths':1,'assists':2}
                           for n in range(6)]} for side,team in ((2,2*i-1),(3,2*i))]}
            state.observe(i,frame,0)
        state.reconcile(0)
        assert len(db.matches(tournament_id=cup))==13
        assert len(db.summary(tournament_id=cup))==156
        assert sum(t['wins'] for t in db.team_summary(tournament_id=cup))==13
        assert all(r.account for r in db.sheet_roster_entries(cup))
    finally:db.close()


def test_manual_review_uses_real_account_and_preserves_unmapped_names(tmp_path):
    db=HistoryStore(tmp_path/'dsm.db')
    try:
        cup=db.save_tournament('Cup')
        db.import_rosters(cup,entries())
        frame=game()
        for group in frame['teams']:
            for i,p in enumerate(group['players']):p['name']=f"Completely different {i}"
        db.record_match(frame,tournament_id=cup)
        teams={t['name']:t['id'] for t in db.tournament_teams(cup)}
        binding=('100',teams['Team Alpha'],teams['Team Beta'])
        with pytest.raises(ValueError):
            db.import_rosters(cup,[RosterEntry('Team Alpha','AlphaOne',201)],match_binding=binding)
        assert db.matches()[0]['amber_team_id'] is None
        db.import_rosters(cup,[RosterEntry('Team Alpha','AlphaOne',101),RosterEntry('Team Beta','BetaOne',201)],match_binding=binding)
        m=db.matches()[0]
        assert m['teams_manual'] and m['amber_team']=='Team Alpha'
        assert m['players'][1]['name']=='AlphaOne'
        assert m['players'][0]['name']=='Completely different 0'
        assert next(p for p in db.summary(tournament_id=cup) if p['account_id']=='201')['name']=='BetaOne'
    finally:db.close()


def test_import_preview_can_edit_steam_id_and_reopen_registered():
    from PySide6.QtWidgets import QApplication
    app=QApplication.instance() or QApplication([])
    from observer_assist.roster_import_qt import RosterImportDialog
    dlg=RosterImportDialog(existing=[RosterEntry('A','Nick',100)])
    dlg._show_existing([RosterEntry('A','Nick',100)])
    assert dlg.table.rowCount()==1 and dlg.confirm.isEnabled()
    dlg.table.item(0,2).setText('76561197960265828')
    dlg._confirm()
    assert dlg.entries==[RosterEntry('A','Nick',100,'player')]


def test_manual_review_dialog_selects_account_from_match(tmp_path):
    from PySide6.QtWidgets import QApplication,QDialog
    from stat_manager.qt_tournaments import RosterReviewDialog
    app=QApplication.instance() or QApplication([])
    db=HistoryStore(tmp_path/'dsm.db')
    try:
        cup=db.save_tournament('Cup')
        db.import_rosters(cup,entries())
        frame=game()
        for group in frame['teams']:
            for i,p in enumerate(group['players']):p['name']=f"Raw {i}"
        db.record_match(frame,tournament_id=cup)
        dlg=RosterReviewDialog(None,db,cup)
        dlg.left.setCurrentIndex(dlg.left.findText('Team Alpha'))
        dlg.right.setCurrentIndex(dlg.right.findText('Team Beta'))
        assert dlg.save.isEnabled()
        p,combo=dlg.mapping[1]
        assert p['account_id']=='101'
        combo.setCurrentIndex(combo.findText('AlphaOne'))
        dlg._save()
        assert dlg.result()==QDialog.DialogCode.Accepted
        assert db.matches()[0]['players'][1]['name']=='AlphaOne'
    finally:db.close()


def test_repeated_field_headers_belong_to_real_team_not_role():
    source = """1. Team Alpha,,,,2. Team Beta,,
Role,Nickname,SteamID64,,Role,Nickname,SteamID64
Captain,AlphaCaptain,76561197960265828,,Captain,BetaCaptain,76561197960265928
Player 1,AlphaCaptain,76561197960265828,,Player 1,BetaOne,
Player 2,AlphaTwo,,,Player 2,BetaTwo,
Coach,AlphaStaff,76561197960266028,,Manager,BetaStaff,
Stand-in 1,AlphaReserve,,,Stand-in 1,BetaReserve,
,,,,,,
3. Team Gamma,,,,,,
Role,Nickname,SteamID64,,,,
Captain,GammaCaptain,76561197960266128,,,,
Player 1,GammaOne,,,,,
"""
    parsed=parse_rosters(read_grid(source))
    assert {p.team for p in parsed}=={'Team Alpha','Team Beta','Team Gamma'}
    assert len(parsed)==9
    assert next(p for p in parsed if p.name=='AlphaCaptain').account==100
    assert next(p for p in parsed if p.name=='BetaCaptain').account==200
    assert not any(p.name.endswith('Staff') for p in parsed)


def test_200_wide_teams_and_large_roster_roundtrip(tmp_path):
    import csv
    from io import StringIO
    from observer_assist.tournaments import validate_tournament
    from observer_assist.hud_export import full_export
    from stat_manager.hud_import import apply_hud_import
    # Four columns per team, so 804 columns, greater than the old grid limit.
    count=201
    output=StringIO()
    writer=csv.writer(output)
    writer.writerow([v for i in range(count) for v in (f'{i+1}. Team {i+1:03d}','','','')])
    writer.writerow([v for _ in range(count) for v in ('Role','Nickname','SteamID64','')])
    for j in range(6):
        writer.writerow([v for i in range(count) for v in
            ('Captain' if j==0 else f'Player {j}',f'Player {i+1:03d} {j+1}',str(100000+i*100+j),'')])
    parsed=parse_rosters(read_grid(output.getvalue()))
    assert len(parsed)==count*6 and len({p.team for p in parsed})==count
    # A registration list is not a match lineup: reserves/history can exceed 64.
    parsed += [RosterEntry('Team 001',f'Additional {j}',300000+j) for j in range(75)]
    with TournamentStore(tmp_path/'hud.db') as hud:
        cup=hud.create('Cup')
        result=hud.import_rosters(cup,parsed)
        assert result['teams']==count and result['players']==len(parsed)
        before=hud.get(cup)
        assert hud.import_rosters(cup,parsed)['players']==0
        assert hud.get(cup)==before
        assert validate_tournament(before)==before
        first=before['teams'][0]['id']
        hud.add_player(cup,first,'Manual registration',400001)
        hud.add_team(cup,'Team 202')
        data=hud.get(cup)
        assert len(data['teams'])==202
        assert len(data['teams'][0]['players'])==82
        assert validate_tournament(data)==data
        db=HistoryStore(tmp_path/'dsm.db')
        try:
            assert apply_hud_import(db,full_export(None,tournaments=[data]))['applied']
            dsm_cup=db.tournaments()[0]['id']
            assert len(db.tournament_teams(dsm_cup))==202
            assert len(db.sheet_roster_entries(dsm_cup))==len(parsed)
        finally:db.close()
    # Direct DSM import is also uncapped, including duplicate-safe rerun.
    db=HistoryStore(tmp_path/'direct.db')
    try:
        cup=db.save_tournament('Cup')
        db.import_rosters(cup,parsed)
        db.import_rosters(cup,parsed)
        assert len(db.tournament_teams(cup))==count
        assert len(db.sheet_roster_entries(cup))==len(parsed)
    finally:db.close()


def test_review_exact_match_new_nick_and_missing_account_atomic(tmp_path):
    from PySide6.QtWidgets import QApplication,QDialog
    from stat_manager.qt_tournaments import RosterReviewDialog
    app=QApplication.instance() or QApplication([])
    db=HistoryStore(tmp_path/'dsm.db')
    try:
        cup=db.save_tournament('Cup')
        db.import_rosters(cup,entries())
        snapshot=game('179')
        snapshot['teams'][0]['players'][0].pop('accountId')
        for group in snapshot['teams']:
            for i,p in enumerate(group['players']):p['name']=f"Raw {i}"
        db.record_match(snapshot,tournament_id=cup)
        db.record_match(game('180'),tournament_id=cup)
        dlg=RosterReviewDialog(None,db,cup,match_id='179',only_pending=True)
        assert dlg.match.currentData()=='179'
        dlg.left.setCurrentIndex(dlg.left.findText('Team Alpha'))
        dlg.right.setCurrentIndex(dlg.right.findText('Team Beta'))
        p,combo=dlg.mapping[0]
        assert p['account_id'] is None
        account=dlg.account_fields[p['identity']]
        assert not account.isReadOnly()
        # Duplicate known account must leave all saved results unchanged.
        account.setText('101');combo.setEditText('NewTournamentNick')
        before=db.matches(match_id='179')
        dlg._save()
        assert dlg.result()!=QDialog.DialogCode.Accepted
        assert db.matches(match_id='179')==before
        account.setText('999')
        dlg._save()
        assert dlg.result()==QDialog.DialogCode.Accepted
        after=db.matches(match_id='179')[0]
        assert after['amber_team']=='Team Alpha'
        new=next(p for p in after['players'] if p['account_id']=='999')
        assert new['name']=='NewTournamentNick' and new['kills']==1
        assert len(after['players'])==12
        assert len(db.matches(tournament_id=cup))==2
    finally:db.close()


def test_review_dialog_rebuild_detaches_old_grid_before_modal_loop(tmp_path):
    from PySide6.QtWidgets import QApplication,QWidget
    from stat_manager.qt_tournaments import RosterReviewDialog
    app=QApplication.instance() or QApplication([])
    db=HistoryStore(tmp_path/'dsm.db')
    try:
        cup=db.save_tournament('Cup')
        db.import_rosters(cup,entries())
        db.record_match(game('100'),tournament_id=cup)
        db.record_match(game('101'),tournament_id=cup)
        dlg=RosterReviewDialog(None,db,cup,match_id='100')
        dlg.show();app.processEvents()
        old=dlg.scroll.widget()
        assert old.isVisible() and dlg.grid.count()==39
        dlg.left.setCurrentIndex(0)
        assert dlg.scroll.widget() is not old
        # Before deferred deletes run, the obsolete grid must already be
        # hidden and detached, never painted over the new one.
        assert not old.isVisible() and old.parent() is None
        assert dlg.grid.count()==39
        second=dlg.scroll.widget()
        dlg.match.setCurrentIndex(dlg.match.findData('101'))
        assert dlg.scroll.widget() is not second
        assert not second.isVisible() and second.parent() is None
        assert dlg.grid.count()==39 and len(dlg.mapping)==12
        assert all(dlg.grid.itemAt(i).widget().parentWidget()==dlg.scroll.widget() for i in range(dlg.grid.count()))
        app.processEvents()
        dlg.close()
    finally:db.close()
