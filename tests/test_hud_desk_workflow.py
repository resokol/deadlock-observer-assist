from pathlib import Path
from unittest.mock import patch

import pytest
from PySide6.QtCore import QSettings, Qt
from PySide6.QtWidgets import QApplication

from observer_assist.broadcast_desk import QuickSetup, ParticipantDialog, SwissRoundDialog
from observer_assist.broadcast_competition import resolve_series
from observer_assist.broadcast_directory import BroadcastDirectory
from observer_assist.catalog_excel import save_excel,load_excel,load_swiss_setup
from observer_assist.hud_manager import HudManager
from observer_assist.hud_library import HudSettingsDialog
from observer_assist.hud_packages import HudPackages,DEFAULT_ID
from observer_assist.hud_replacements import native_replacements
from observer_assist.tournaments import TournamentStore
from openpyxl import Workbook


@pytest.fixture
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def manager(tmp_path,app,monkeypatch):
    settings=QSettings(str(tmp_path/'config.ini'),QSettings.Format.IniFormat)
    settings.setValue('showHudMonitor',False)
    monkeypatch.setattr(HudManager,'_start_panorama_log',lambda *args:None)
    manager=HudManager(settings,hud_directory=tmp_path/'HUDs')
    yield manager
    manager.close()


def test_quick_setup_uses_twelve_distinct_catalog_registrations(manager):
    directory=manager.desk.directory
    teams=[directory.save_team({'name':name}) for name in ('A','B')]
    ids={}
    for i,t in enumerate(teams):
        ids[t]=[directory.save_player({'nickname':f'P{i}-{j}','accountId':100+i*6+j,'teamId':t}) for j in range(6)]
    wizard=QuickSetup(manager.desk,manager)
    for field,t in zip(wizard.teams,teams):field.setCurrentIndex(field.findData(t))
    wizard.next()
    assert wizard.currentId()==1
    assert [field.currentData() for field in wizard.player_fields[0]]==ids[teams[0]]
    wizard.next()
    assert wizard.currentId()==2
    with patch.object(manager,'_launch') as launch:wizard.next();launch.assert_called_once()
    tournament=manager.tournaments.history.data
    assert len(tournament['teams'])==2 and all(len(t['players'])==6 for t in tournament['teams'])
    assert len(resolve_series(tournament))==1
    assert tournament['competition']['active']
    assert manager._series==(1,0,0)


def test_native_custom_selection_and_preview_are_per_package(manager):
    package=manager.hud_packages.get(DEFAULT_ID)
    values=manager.hud_packages.settings(package.id)
    dialog=HudSettingsDialog(package,values,manager,preview_changed=lambda v:manager.hud_packages.set_preview_settings(package.id,v))
    dialog._editors['showNativeDamageNumbers'].setChecked(False)
    dialog._editors['showRoster'].setChecked(False)
    assert dialog.values()['showMatchBar'] is True and dialog.values()['showRoster'] is False
    assert native_replacements(package,dialog.values())['topBar'] is False
    assert native_replacements(package,dialog.values())['showRoster'] is True
    assert manager.hud_packages.settings(package.id)['showRoster'] is True
    assert manager.hud_packages.settings(package.id,preview=True)['showRoster'] is False
    manager.hud_packages.set_preview_settings(package.id)
    assert manager.hud_packages.settings(package.id,preview=True)['showRoster'] is True
    manager.settings.setValue('customHud/'+package.id+'/nativeReplacement',True)
    manager.hud_packages.set_settings(package.id,dialog.values())
    selective,options=manager._full_launch_options()
    assert options['native_hud']['elements']['topBar'] is False
    assert options['native_hud']['elements']['showRoster'] is True
    assert options['native_hud']['elements']['health'] is False
    assert options['native_hud']['elements']['showNativeDamageNumbers'] is False
    assert 'showCrosshair' not in options['native_hud']['elements']
    manager.json_mode.click()
    with patch('observer_assist.steam.launch_deadlock') as launch:
        manager._launch()
        assert launch.call_args.kwargs['data_only'] is True
        assert 'native_hud' not in launch.call_args.kwargs


def test_excel_steam_ids_are_literal_and_roundtrip(tmp_path):
    with TournamentStore(tmp_path/'db.sqlite') as store:
        directory=BroadcastDirectory(store)
        team=directory.save_team({'name':'Team A','country':'RU'})
        directory.save_player({'nickname':'=Literal','teamId':team,'accountId':'76561197960265851','firstName':'Test'})
        path=tmp_path/'players.xlsx';save_excel(path,'players',directory)
        rows=load_excel(path,'players')
        assert rows[0]['accountId']=='76561197960265851'
        assert rows[0]['nickname']=='=Literal' and rows[0]['teamName']=='Team A'
        directory.import_rows('players',rows)
        assert len(directory.players())==1


def test_swiss_workbook_is_a_single_non_destructive_import(manager,tmp_path):
    path=tmp_path/'tournament.xlsx';book=Workbook();teams=book.active;teams.title='Teams'
    teams.append(['Team name','Short name','Country Code'])
    names=[f'Team {i+1}' for i in range(16)]
    for name in names:teams.append([name,'',''])
    sheet=book.create_sheet('Round 1');sheet.append(['Series','Team A','Team B','Date'])
    for i in range(0,16,2):sheet.append([f'S{i//2+1}',names[i],names[i+1],'2026-12-14'])
    cfg=book.create_sheet('Tournament');cfg.append(['Setting','Value'])
    for p in [('Name','Swiss Cup'),('Structure','Swiss'),('BO',1),('Wins to qualify',3),('Losses to eliminate',3)]:cfg.append(p)
    book.save(path)
    arguments=load_swiss_setup(path)
    tid=manager.desk.directory.import_swiss_setup(*arguments)
    assert manager.desk.directory.import_swiss_setup(*arguments)==tid
    assert len(manager.tournament_store.list())==1
    assert len(manager.desk.directory.teams())==16
    data=manager.tournament_store.get(tid)
    assert len(resolve_series(data))==8 and all(s['date']=='2026-12-14' for s in resolve_series(data))
    manager.desk.set_tournament(tid);manager.desk.refresh()
    dialog=SwissRoundDialog(manager.desk,tid,1,manager)
    assert len(dialog.fields)==8
    dialog.commit()
    assert len(resolve_series(manager.tournament_store.get(tid)))==8


def test_full_tournament_workbook_imports_logos_roles_and_schedule(manager,tmp_path):
    from openpyxl.drawing.image import Image
    from PySide6.QtGui import QImage, QColor
    from observer_assist.broadcast_competition import resolve_series
    logo=tmp_path/'logo.png';image=QImage(32,32,QImage.Format.Format_RGBA8888)
    image.fill(QColor('#e9b761'));assert image.save(str(logo))
    path=tmp_path/'full.xlsx';book=Workbook();teams=book.active;teams.title='Teams'
    teams.append(['Team name','Short name','Country Code','Logo'])
    names=['A','B','C','D']
    for i,name in enumerate(names,2):
        teams.append([name,'','RU','']);teams.add_image(Image(str(logo)),f'D{i}')
    players=book.create_sheet('Players');players.append(['Username','SteamID64','Team Name','Role'])
    for i,name in enumerate(names):
        players.append([name+'1',str(76561197960265728+i+100),name,'player'])
        players.append([name+'2','',name,'reserve'])
        players.append([name+'3','',name,'coach'])
    rnd=book.create_sheet('Round 1');rnd.append(['Series','Team A','Team B','Date'])
    rnd.append(['S1','A','B','2026-12-14T14:00']);rnd.append(['S2','C','D','2026-12-14T15:00'])
    slots=book.create_sheet('Schedule');slots.append(['Number','Round','Wins','Losses','Date'])
    for row in [(1,1,0,0,'2026-12-14T14:00'),(2,1,0,0,'2026-12-14T15:00'),
                (3,2,1,0,'2026-12-15T14:00'),(4,2,0,1,'2026-12-15T15:00')]:slots.append(row)
    cfg=book.create_sheet('Tournament');cfg.append(['Setting','Value'])
    cfg.add_image(Image(str(logo)),'D2')
    for r in [('Name','Full Cup'),('Structure','Swiss'),('BO',1),('Wins to qualify',2),('Losses to eliminate',2)]:cfg.append(r)
    book.save(path);arguments=load_swiss_setup(path);d=manager.desk.directory
    tid=d.import_swiss_setup(*arguments);snap=manager.tournament_store.get(tid)
    assert len(d.players())==12 and all(t.get('logo') for t in snap['teams']) and snap.get('logo')
    assert all(len(t['players'])==2 for t in snap['teams'])
    assert len(snap['competition']['swissSlots'])==4
    assert d.import_swiss_setup(*arguments)==tid and len(d.players())==12
    cal=manager.desk.calendar
    first=resolve_series(snap)
    for s in first:cal.edit_series(tid,s['id'],best_of=1,date=s['date'],score=[1,0],label=s['label'])
    cal.add_swiss_round(tid,[(first[0]['teams'][1],first[1]['teams'][1]),(first[0]['teams'][0],first[1]['teams'][0])])
    snap=manager.tournament_store.get(tid)
    round2=resolve_series(snap)[2:]
    assert [s['swissMatchNo'] for s in round2]==[3,4]
    assert [s['date'] for s in round2]==['2026-12-15T14:00','2026-12-15T15:00']
    path=tmp_path/'logos.xlsx';save_excel(path,'teams',d)
    assert all(t.get('logo') for t in load_excel(path,'teams'))


def test_catalog_multi_archive_preserves_historical_tournament(manager):
    directory=manager.desk.directory
    a,b=[directory.save_team({'name':name}) for name in ('Team A','Team B')]
    ids=[directory.save_player({'nickname':f'P{i}','teamId':a,'accountId':i+100}) for i in range(4)]
    tid=directory.create_tournament('Cup',[a,b],lambda data,local:None)
    initial=manager.tournament_store.get(tid)
    page=manager.desk.players
    page.refresh()
    from PySide6.QtCore import QItemSelectionModel
    from observer_assist.broadcast_desk import selected_ids
    for row in (1,2):
        page.view.selectionModel().select(page.view.model().index(row,0),QItemSelectionModel.SelectionFlag.Select|QItemSelectionModel.SelectionFlag.Rows)
    chosen=selected_ids(page.view)
    assert len(chosen)==2
    with patch('observer_assist.broadcast_desk.QMessageBox.question',return_value=__import__('PySide6.QtWidgets',fromlist=['QMessageBox']).QMessageBox.StandardButton.Yes):
        page.archive()
    assert len(directory.players())==2
    assert manager.tournament_store.get(tid)==initial
    directory.archive_many('teams',[a,b])
    assert directory.teams()==[]
    assert all(p['teamId'] is None for p in directory.players())
    assert manager.tournament_store.get(tid)==initial


def test_lower_panel_and_native_minimap_settings_independent(manager,tmp_path):
    path=Path(__file__).parent/'fixtures'/'battle-report-emd-1.0-gold040-sources.zip'
    package=manager.hud_packages.install(path)
    manager.hud_library._refresh(package.id)
    dialog=HudSettingsDialog(package,manager.hud_packages.settings(package.id),manager,
                             native_options=manager.hud_library.native_options(package.id))
    assert dialog._editors['showPlayerCard'] is not dialog._editors['showPlayer']
    assert dialog._editors['showAbilities'] is not dialog._editors['showHealth']
    dialog._editors['showAbilities'].setChecked(False)
    assert dialog.values()['showHealth'] and dialog.values()['showPlayerCard']
    assert native_replacements(package,dialog.values())['abilities'] is True
    dialog._editors['showStructures'].setChecked(False)
    assert native_replacements(package,dialog.values())['objectiveHealth'] is False
    dialog.native_editors['nativeBackground'].setChecked(False)
    manager.hud_library.save_native_options(package.id,dialog.native_values())
    manager._configuration_saved()
    assert not manager.minimap_background.isChecked()
    assert manager.hud_library.native_options(DEFAULT_ID)['nativeBackground'] is True
    # Existing unedited HUDs retain the legacy baseline even after the root
    # minimap controls update the global compatibility setting for this HUD.
    manager.minimap_background.setChecked(True)
    manager.minimap_background.setChecked(False)
    assert manager.settings.value('nativeHud/minimapBackground',True,type=bool) is False
    manager.hud_library.selector.setCurrentIndex(manager.hud_library.selector.findData(DEFAULT_ID))
    assert manager.minimap_background.isChecked()
    manager.hud_library.selector.setCurrentIndex(manager.hud_library.selector.findData(package.id))
    assert not manager.minimap_background.isChecked()

def test_group_workbook_import_keeps_existing_catalog_and_tournament_rosters(manager,tmp_path):
    from observer_assist.catalog_excel import load_tournament_setup
    from observer_assist.broadcast_competition import standings
    from copy import deepcopy
    directory=manager.desk.directory
    # This participant appears in an earlier tournament on another team.
    current=directory.save_team({'name':'Current team'})
    pid=directory.save_player({'nickname':'Current Nick','accountId':123,'teamId':current})
    old=directory.create_tournament('Current Cup',[current],lambda data,local:None)
    before=manager.tournament_store.get(old)
    source=tmp_path/'groups.xlsx'
    book=Workbook();cfg=book.active;cfg.title='Tournament'
    cfg.append(['Setting','Value'])
    for row in [('Name','Earlier Cup'),('Structure','Groups'),('Group BO',2),('Advancing',4),('Win points',2),('Draw points',1),('Loss points',0),('Playoff format','single'),('Playoff BO',3)]:cfg.append(row)
    ts=book.create_sheet('Teams');ts.append(['Team name','Short name','Country Code','Logo'])
    for name in 'ABCD':ts.append([name,name,'RU',''])
    ps=book.create_sheet('Players');ps.append(['Username','SteamID64','Team Name','Role'])
    ps.append(['Earlier Nick','76561197960265851','A','player'])
    ps.append(['Reserve','76561197960265852','A','reserve'])
    ps.append(['Coach','76561197960265853','A','coach'])
    gs=book.create_sheet('Group Schedule');gs.append(['Series','Group','Team A','Team B','Date','Score A','Score B'])
    for row in [('M1','A','A','B','2026-12-08T14:00',2,0),('M2','A','C','D','2026-12-08T15:45',1,1),
                ('M3','A','A','C','2026-12-09T14:00',None,None),('M4','A','B','D','2026-12-09T15:45',None,None),
                ('M5','A','A','D','2026-12-10T14:00',None,None),('M6','A','B','C','2026-12-10T15:45',None,None)]:gs.append(row)
    place=book.create_sheet('Playoff Schedule');place.append(['Series','Date','BO'])
    for i,bo in enumerate((3,3,5),1):place.append([f'P{i}',f'2026-12-13T{12+i*2}:00',bo])
    book.save(source)
    structure,args=load_tournament_setup(source)
    assert structure=='Groups'
    tid=directory.import_group_setup(*args)
    data=manager.tournament_store.get(tid)
    old_profile=next(p for p in directory.players() if p['id']==pid)
    assert old_profile['teamId']==current and old_profile['nickname']=='Current Nick'
    assert manager.tournament_store.get(old)==before
    assert [p['displayName'] for p in data['teams'][0]['players']]==['Earlier Nick','Reserve']
    assert len([p for p in directory.players() if p.get('accountId')==123])==1
    assert len(resolve_series(data))==6 and sum(r['status']=='finished' for r in resolve_series(data))==2
    assert standings(data,data['competition']['groups'][0])[0]['points']==2
    assert data['competition']['playoffSlotFormats']==[3,3,5]
    manager.desk.set_tournament(tid);manager.desk.refresh()
    assert manager.desk.matches.view.rowCount()>=9
    # A repeated import or a duplicate round-robin pair must not overwrite data.
    original=deepcopy(directory.snapshot())
    with pytest.raises(ValueError,match='уже существует'):directory.import_group_setup(*args)
    bad=deepcopy(list(args));bad[0]['name']='Broken';bad[2][-1]=bad[2][0]
    with pytest.raises(ValueError):directory.import_group_setup(*bad)
    assert directory.snapshot()==original and len(manager.tournament_store.list())==2
    assert manager.tournament_store.get(tid)==data
    cal=manager.desk.calendar
    for row in resolve_series(data):
        if not row['done']:cal.edit_series(tid,row['id'],best_of=2,date=row['date'],score=[2,0],label=row['label'])
    cal.start_playoff(tid)
    bracket=[r for r in resolve_series(manager.tournament_store.get(tid)) if r['bracket']]
    assert [r['bestOf'] for r in bracket]==[3,3,5]
    assert [r['date'] for r in bracket]==[r['date'] for r in data['competition']['playoffSlots']]
    assert manager.tournament_store.get(old)==before


def test_hud_element_sections_are_navigable_and_no_settings_are_lost(manager,tmp_path):
    from PySide6.QtWidgets import QGroupBox
    from runpy import run_path
    archive=tmp_path/'battle-report.zip'
    run_path(str(Path(__file__).resolve().parents[1]/'hud-presets/pack.py'))['pack']('battle-report',archive)
    package=manager.hud_packages.install(archive)
    for package_id in (DEFAULT_ID, package.id):
        package=manager.hud_packages.get(package_id)
        values=manager.hud_packages.settings(package_id)
        called=[]
        dialog=HudSettingsDialog(package,values,manager,native_options=manager.hud_library.native_options(package_id),
                                 nickname_scale_action=called.append)
        try:
            assert [dialog.tabs.tabText(i) for i in range(dialog.tabs.count())]==['Элементы','Миникарта','Оформление']
            assert set(dialog.values())=={f.key for f in package.fields}
            assert dialog.values()==values
            lower=dialog.element_sections['Нижняя панель']
            assert lower.isAncestorOf(dialog._editors['showPlayer'])
            assert dialog.element_sections['Цели карты и объекты'].isAncestorOf(dialog._editors['showStructures'])
            assert dialog.element_sections['События и покупки'].isAncestorOf(dialog._editors['showEventFeed'])
            assert dialog.tabs.widget(1).isAncestorOf(dialog.native_editors['nativeBackground'])
            assert not dialog.tabs.widget(0).isAncestorOf(dialog.native_editors['nativeBackground'])
            assert dialog.tabs.widget(2).isAncestorOf(dialog.nickname_scale_button)
            dialog.nickname_scale_button.click()
            assert called==[dialog]
            assert dialog.tabs.widget(2).isAncestorOf(dialog._editors['healthSegments'])
            dialog.section_jump.setCurrentIndex(dialog.section_jump.findData('Нижняя панель'))
            assert dialog.section_jump.currentData()=='Нижняя панель'
        finally:dialog.close()


def test_tournament_delete_has_backup_and_preserves_catalog_and_active_header(manager,monkeypatch):
    from PySide6.QtWidgets import QMessageBox
    import sqlite3
    desk=manager.desk
    store=manager.tournament_store
    team=desk.directory.save_team({'name':'Shared team'})
    player=desk.directory.save_player({'nickname':'Shared player','teamId':team})
    first=store.create('First Cup');second=store.create('Second Cup')
    desk.directory.assign(first,[team]);desk.directory.assign(second,[team])
    desk.set_tournament(first);desk.refresh()
    assert manager.header_tournament.toolTip()=='Турнир: First Cup'
    page=desk.tournaments
    for row in range(page.view.rowCount()):
        if page.view.item(row,0).data(Qt.ItemDataRole.UserRole)==first:
            page.view.selectRow(row);break
    monkeypatch.setattr(QMessageBox,'question',lambda *a: QMessageBox.StandardButton.No)
    page.delete_selected()
    assert store.get(first) is not None
    monkeypatch.setattr(QMessageBox,'question',lambda *a: QMessageBox.StandardButton.Yes)
    monkeypatch.setattr(QMessageBox,'information',lambda *a: QMessageBox.StandardButton.Ok)
    page.delete_selected()
    assert store.get(first) is None and store.get(second) is not None
    assert not desk.active_tournament()
    assert manager.header_tournament.toolTip()=='Турнир: —'
    snapshot=desk.directory.snapshot()
    assert any(t['id']==team for t in snapshot['teams'])
    assert any(p['id']==player for p in snapshot['players'])
    backups=list(store.recovery_directory.glob('tournament-delete-*.sqlite3'))
    assert len(backups)==1
    with sqlite3.connect(backups[0]) as db:
        assert db.execute('SELECT COUNT(*) FROM tournaments WHERE id=?',(first,)).fetchone()[0]==1
        assert db.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
    desk.set_tournament(second)
    assert manager.header_tournament.toolTip()=='Турнир: Second Cup'


@pytest.mark.parametrize('package_id', ['battle-report','battle-report-emd'])
def test_center_vitals_keeps_full_hud_replacements(manager, package_id, tmp_path):
    # Center-vitals is the *full* HUD with relocated health, not an isolated
    # health source. The stock top bar and objective HP must not overlap it.
    from runpy import run_path
    pack=run_path(str(Path(__file__).resolve().parents[1]/"hud-presets"/"pack.py"))["pack"]
    path=tmp_path/f"{package_id}.zip"
    pack(package_id,path)
    package=manager.hud_packages.install(path)
    assert package.stock_center_vitals
    manager.hud_packages.activate(package_id)
    manager.hud_packages.set_variant(package_id, 'center-vitals')
    manager.settings.setValue(f'customHud/{package_id}/nativeReplacement',True)
    values=manager.hud_packages.settings(package_id)
    manager.hud_packages.set_settings(package_id,{**values,'showMatchBar':True,'showRoster':True,'showObjectives':True,'showObjectiveHealth':True})
    _,options=manager._full_launch_options()
    assert options['native_hud']['elements']['topBar'] is False
    assert options['native_hud']['elements']['objectiveHealth'] is False
    # A genuinely isolated player source still leaves the stock top bar.
    manager.hud_packages.set_variant(package_id,'player')
    _,options=manager._full_launch_options()
    assert options['native_hud']['elements']['topBar'] is True


def test_manager_boolean_settings_use_switches(manager):
    from PySide6.QtWidgets import QCheckBox
    from observer_assist.hud_switch import HudElementSwitch

    settings = [w for w in manager.findChildren(QCheckBox) if w.text()]
    assert manager.panorama_enabled in settings
    assert all(isinstance(w, HudElementSwitch) for w in settings)


def test_header_shows_selected_teams_without_clipping_modes(manager, app):
    cup = manager.tournament_store.create('1win tourney deadlock 06')
    a, b = [manager.tournament_store.add_team(cup, name) for name in ('EVIL CORP TEAM', 'TEAM MOIRAI')]
    manager.desk.set_tournament(cup, a, b)
    manager._set_observed_match_id('152452425')
    manager.show()
    for width in (1920, 1180, 1050, 760, 600):
        manager.resize(width, 720)
        app.processEvents()
        assert manager.width() == width
        assert manager.header_tournament.text() == 'Турнир: 1win tourney deadlock 06'
        assert manager.header_matchup.text() == 'Матч: EVIL CORP TEAM — TEAM MOIRAI'
        assert '152452425' in manager.header_match_id.text()
        for button in (manager.hud_mode, manager.json_mode, manager.launch_button):
            assert button.width() >= button.sizeHint().width()
        for label in (manager.header_matchup, manager.header_tournament):
            assert label.height() >= label.heightForWidth(label.width())
    manager.desk.set_tournament(cup, b, a)
    assert manager.header_matchup.text() == 'Матч: TEAM MOIRAI — EVIL CORP TEAM'
    from PySide6.QtTest import QTest
    manager.tournament_store.rename_team(cup, a, 'W' * 70)
    manager.desk.set_tournament(cup, a, b)
    QTest.qWait(60)
    assert manager.width() == 600
    assert manager.header_matchup.height() >= manager.header_matchup.heightForWidth(manager.header_matchup.width())
    assert manager.header_matchup.height() > 2 * manager.header_matchup.fontMetrics().height()
    manager.desk.set_tournament(cup)
    assert manager.header_matchup.text() == 'Матч: —'


def test_bound_series_survives_substitution_delayed_final_and_reconciliation(manager):
    store = manager.tournament_store
    tid = store.create('Cup')
    a, b = [store.add_team(tid, name) for name in ('A','B')]
    store.add_player(tid,a,'Alpha')
    store.add_player(tid,b,'Beta')
    sid = manager.desk.calendar.add_series(tid,a,b,3)
    manager.desk.activate_series(tid,sid)
    panel = manager.tournaments
    live = dict(matchId='12345',gameClock='30:44',nativeMatchLive=True,matchEnded=False,
                teams=[dict(side=2,players=[dict(name='Beta',heroId=2)]),
                       dict(side=3,players=[dict(name='Alpha',heroId=1),dict(name='Stand-in',heroId=3)])])
    panel.current_match=lambda:live
    from unittest.mock import Mock
    manager._telemetry=Mock()
    manager._telemetry.tournament_match.return_value=live
    try:
        panel._refresh_match()
        assert store.get(tid)['competition']['bindings']=={'12345':sid}
        final=dict(live,matchEnded=True,nativeMatchLive=False,winningSide=2,
                   finalEvidence='native-visible-match-end',matchBinding='native-lifecycle-v2')
        panel.recover_match=lambda mid:final if mid=='12345' else None
        live.update(matchId='12346')
        panel._auto_retry_at=0
        panel._refresh_match()
        data=store.get(tid)
        assert not data['matches']
        assert resolve_series(data)[0]['total']==[0,1]
        assert manager._series==(3,1,0)
        assert '12345' in panel._auto_pending
        store.add_player(tid,a,'Stand-in')
        panel._auto_retry_at=0
        panel._refresh_match()
        data=store.get(tid)
        assert len(data['matches'])==1 and resolve_series(data)[0]['total']==[0,1]
        assert 'mapWinners' not in data['competition']['series'][0]
        assert manager._series==(3,1,0)
    finally:
        manager._telemetry=None


@pytest.mark.parametrize('bo,sequence', [(2,'AB'),(3,'ABA'),(3,'BB'),(5,'ABABA'),(7,'ABABABB'),(9,'ABABABABA')])
def test_wins_follow_series_teams_without_steam_ids(manager, bo, sequence):
    from unittest.mock import Mock
    store = manager.tournament_store
    tid = store.create('Series')
    teams = {name:store.add_team(tid, name) for name in 'AB'}
    for idx, (name, team) in enumerate(teams.items()):
        for slot in range(6):
            store.add_player(tid,team,name+str(slot),100+idx*6+slot)
    data = store.get(tid)
    for t in data['teams']:
        for p in t['players']:
            p['accountOnly'] = True
    with store._db:
        store._write(data)
    sid = manager.desk.calendar.add_series(tid,teams['A'],teams['B'],bo)
    manager.desk.activate_series(tid,sid)
    panel = manager.tournaments
    manager._telemetry = Mock()
    live = {}
    panel.current_match = lambda: live
    manager._telemetry.tournament_match.return_value = live
    panel.recover_match = lambda mid: None
    try:
        for i, winner in enumerate(sequence):
            order = 'BA' if i%2 else 'AB'
            live.clear()
            live.update(matchId=str(500+i),gameClock='24:00',nativeMatchLive=True,matchEnded=False,
                        teams=[dict(side=j+2,players=[dict(name=n+str(k),heroId=10*j+k+1)
                                                      for k in range(6)]) for j,n in enumerate(order)])
            panel._refresh_match()
            assert store.get(tid)['competition']['bindings'][str(500+i)] == sid
            live.update(matchEnded=True,nativeMatchLive=False,winningSide=2+order.index(winner),
                        finalEvidence='native-visible-match-end',matchBinding='native-lifecycle-v2')
            panel._refresh_match()
            panel._refresh_match()
            row = resolve_series(store.get(tid))[0]
            assert row['total'] == [sequence[:i+1].count(n) for n in 'AB']
            assert manager._series == (bo, *(sequence[:i+1].count(n) for n in order))
            assert row['done'] == (i+1 == len(sequence))
            assert len(row['matches']) == i+1
        assert not store.get(tid)['matches']
    finally:
        manager._telemetry = None
