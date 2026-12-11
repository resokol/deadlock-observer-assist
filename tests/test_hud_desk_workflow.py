from pathlib import Path
from unittest.mock import patch

import pytest
from PySide6.QtCore import QSettings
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
    dialog._editors['showRoster'].setChecked(False)
    assert dialog.values()['showMatchBar'] is False and dialog.values()['showRoster'] is False
    assert native_replacements(package,dialog.values())['topBar'] is True
    assert manager.hud_packages.settings(package.id)['showRoster'] is True
    assert manager.hud_packages.settings(package.id,preview=True)['showRoster'] is False
    manager.hud_packages.set_preview_settings(package.id)
    assert manager.hud_packages.settings(package.id,preview=True)['showRoster'] is True
    manager.settings.setValue('customHud/'+package.id+'/nativeReplacement',True)
    manager.hud_packages.set_settings(package.id,dialog.values())
    selective,options=manager._full_launch_options()
    assert options['native_hud']['elements']['topBar'] is True
    assert options['native_hud']['elements']['health'] is False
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
