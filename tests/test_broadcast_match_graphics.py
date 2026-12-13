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


def test_mvp_and_player_exports_prefer_recent_full_inventory_over_opening_snapshot(tmp_path):
    import json
    teams=roster()
    for team in teams:
        for i,p in enumerate(team['players']):
            p.update(ownedItems=[], inventoryGameSeconds=37.6,
                     lastSeenInventory={'gameSeconds':1624.375, 'ids':[4000000000, 700+i]})
    players=teams[1]['players']
    players[0]['kills']=9
    players[1]['inventoryGameSeconds']=1655
    players[2]['lastSeenInventory']['partial']=True
    players[3]['lastSeenInventory']['gameSeconds']=100
    players[4]['lastSeenInventory']['gameSeconds']=1657
    players[5].update(ownedItems=[99],inventoryGameSeconds=1655)
    with closing(HistoryStore(tmp_path/'db')) as db:
        db.record_match(dict(matchId='12345',teams=teams,gameClock='27:36',matchEnded=True,winningSide=3))
        def exported(view):
            return profile_rows(*tournament_table(db,'match-latest-final-'+view))
        rows={r['name']:json.loads(r['build_item_ids']) for r in exported('players')}
        assert [rows['3-'+str(i)] for i in range(6)]==[[4000000000,700],[],[],[],[],[99]]
        # Existing DB rows don't have the timestamp for their empty opening list.
        with db._db:
            db._db.execute("UPDATE player_results SET build_details=json_remove(build_details,'$.inventoryGameSeconds') WHERE identity='account:30'")
        mvp,=exported('mvp')
        assert mvp['name']=='3-0' and (mvp['item_1'],mvp['item_2'])==(4000000000,700)
        assert json.loads(mvp['build_item_ids'])==[4000000000,700]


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
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QApplication
    from observer_assist.tournament_panel import TournamentPanel
    from observer_assist.tournaments import TournamentStore
    app = QApplication.instance() or QApplication([])
    settings = QSettings(str(tmp_path/'hud.ini'), QSettings.Format.IniFormat)
    with closing(TournamentStore(tmp_path/'hud.db')) as store:
        cup = store.create('Cup')
        other = store.create('Other')
        settings.setValue('tournament/active', cup)
        dialog = TournamentPanel(store, settings, lambda: None)
        dialog.win_points.setValue(2)
        dialog.loss_points.setValue(-1)
        dialog.loss_points.editingFinished.emit()
        assert store.get(cup)['seriesPoints'] == {'win':2,'loss':-1}
        dialog.tournament.setCurrentIndex(dialog.tournament.findData(other))
        assert (dialog.win_points.value(), dialog.loss_points.value()) == (3, 0)
        dialog.close()


def test_combined_tournament_graphics_over_lan(tmp_path):
    import json
    from urllib.request import urlopen
    from stat_manager.network_export import start_export
    from stat_manager.tournament_exports import graphics_document, graphics_table

    with closing(HistoryStore(tmp_path/'history.db')) as db:
        cup=db.save_tournament('Cup')
        other=db.save_tournament('Other')
        teams = roster()
        for player in teams[0]['players']:
            player['kills'] = 7
        teams[1]['players'][0]['kills'] = 0
        for player in teams[1]['players'][1:]:
            player['kills'] = 7
        match={'matchId':'12000001','teams':teams,'gameClock':'43:16','matchEnded':True,'winningSide':2}
        db.record_match(match,tournament_id=cup)
        assert graphics_document(db,f'graphics-{other}')['last_match'] is None
        partial = roster()
        partial[1]['players'][0].pop('kills')
        db.record_match({**match, 'matchId':'12000002', 'gameClock':None, 'teams':partial}, tournament_id=other)
        old_final = graphics_document(db, f'graphics-{other}')['last_match']
        assert old_final['amber_kills'] == 0 and old_final['sapphire_kills'] is None
        assert old_final['duration_seconds'] is None and old_final['duration_clock'] is None
        with closing(start_export('127.0.0.1/8','test',lambda:{},port=0,
                                  graphics=lambda key:graphics_document(db,key))) as lan:
            with urlopen(lan.profile_url(f'graphics-{cup}','json')) as response:
                data=json.load(response)
            assert data['last_match']['match_id']==data['mvp']['match_id']=='12000001'
            assert len(data['last_match']['players'])==12 and len(data['last_match']['teams'])==2
            assert (data['last_match']['amber_kills'], data['last_match']['sapphire_kills']) == (42, 35)
            assert data['last_match']['duration_seconds'] == 2596
            assert data['last_match']['duration_clock'] == '43:16'
            headers, rows = graphics_table(data)
            summary = next(row for row in profile_rows(headers, rows) if row['section'] == 'last_match')
            assert (summary['amber_kills'], summary['sapphire_kills'], summary['duration_clock']) == (42, 35, '43:16')
            assert len(data['popular_heroes'])==len(data['winrate_leaders'])==5
            assert all(h['picks']==2 and h['win_rate']==50 for h in data['popular_heroes'])


def test_checkboxes_save_only_selected_sections_at_same_url(tmp_path,monkeypatch):
    import json
    from urllib.request import urlopen
    from PySide6.QtWidgets import QApplication,QDialog
    from stat_manager.stat_manager_ui import StatManagerWindow
    from stat_manager.network_export import start_export
    app=QApplication.instance() or QApplication([])
    path=tmp_path/'settings.json'
    window=StatManagerWindow(path,start_workers=False)
    try:
        cup=window.history_store.save_tournament('Cup')
        window.refresh_tournaments()
        window.select_broadcast_mode('graphics')
        window.broadcast_tournament.setCurrentIndex(window.broadcast_tournament.findData(cup))
        key=window.tournament_broadcast_identifier()
        def choose(dialog):
            from PySide6.QtCore import Qt
            from PySide6.QtWidgets import QTreeWidget

            tree = dialog.findChild(QTreeWidget, 'exportDatasetTree')
            assert tree and tree.topLevelItemCount() == 6
            assert tree.currentItem().data(0, Qt.ItemDataRole.UserRole) == 'graphics'
            assert len({box.parentWidget() for box in window.graphics_boxes.values()}) == 3

            def dataset(mode):
                for index in range(tree.topLevelItemCount()):
                    category = tree.topLevelItem(index)
                    for item_index in range(category.childCount()):
                        item = category.child(item_index)
                        if item.data(0, Qt.ItemDataRole.UserRole) == mode:
                            return item
                raise AssertionError(mode)

            tree.setCurrentItem(dataset('players-total'))
            assert window.broadcast_mode.currentData() == 'players-total'
            assert window.broadcast_tournament.currentData() == cup
            tree.setCurrentItem(dataset('graphics'))
            assert window.tournament_broadcast_identifier() == key
            for section,box in window.graphics_boxes.items():
                box.setChecked(section in ('records','standings','live_players'))
            return QDialog.DialogCode.Accepted
        monkeypatch.setattr(QDialog,'exec',choose)
        times=[10]
        monkeypatch.setattr('stat_manager.network_export.monotonic',lambda:times[0])
        with closing(start_export('127.0.0.1/8','test',lambda:{},port=0,graphics=window.selected_graphics_document)) as lan:
            url=lan.profile_url(key,'json')
            with urlopen(url) as r:assert 'mvp' in json.load(r)
            window.choose_export_data()
            times[0]+=4
            with urlopen(url) as r:assert set(json.load(r))=={'tournament','tournament_id','records','standings','live_players'}
    finally:window.close()
    reopened=StatManagerWindow(path,start_workers=False)
    try:assert 'records' in reopened.graphics_choices[key] and 'mvp' not in reopened.graphics_choices[key]
    finally:reopened.close()


def test_hud_auxiliary_counters_reach_all_twelve_export_rows(tmp_path):
    from stat_manager.multi_hud import MultiState
    from stat_manager.tournament_exports import graphics_document

    teams = roster()
    for team in teams:
        for i, p in enumerate(team['players']):
            p.pop('heroDamage')
            p.pop('ownedItems')
            p.pop('heroId')
            p['hero'] = ['Абрамс', 'Mo & Krill', 'Леди Гайст', 'Paradox', 'The Doorman', 'Буся'][i]
    mid = '13010001'
    match = {'matchId':mid, 'gameClock':'05:00', 'status':'live', 'teams':teams}
    import copy
    rich = copy.deepcopy(match)
    for i, p in enumerate(p for t in rich['teams'] for p in t['players']):
        p.update(heroDamage=1000+i, objectiveDamage=i, heroHealing=200+i, ownedItemIds=[800+i])
    with closing(HistoryStore(tmp_path/'db')) as db:
        cup = db.save_tournament('Cup')
        state = MultiState(['http://127.0.0.1:1234'],db,tournament_provider=lambda:cup)
        state.observe(1,match,0)
        state.reconcile(0)
        state.select(1)
        state.auxiliary(1,mid,'hud',{'matchId':mid,'match':match,'heroes':rich,'telemetry':rich})
        published = state.publication(0)
        rows = profile_rows(*published['tables']['hud-1-live-players'])
        assert [(r['Урон'],r['Объекты'],r['Лечение']) for r in rows] == [(1000+i,i,200+i) for i in range(12)]
        state.observe(1,{**match,'matchEnded':True,'winningSide':2},1)
        state.reconcile(1)
        doc = graphics_document(db,f'graphics-{cup}')
        players = doc['last_match']['players']
        assert len(players)==12
        assert {str(p['hero_id']) for p in players} == {'6','18','4','10','69','88'}
        assert {p['item_1'] for p in players} == set(range(800,812))
        assert {p['hero_damage'] for p in players} == set(range(1000,1012))


def test_panorama_hero_names_recover_old_rows_and_keep_supplied_ids(tmp_path):
    import sqlite3
    from stat_manager.hero_names import panorama_hero_id

    assert panorama_hero_id('  МО  и Мелкий ') == 18
    assert panorama_hero_id('unrecognized hero') is None
    path = tmp_path/'old.db'
    with closing(HistoryStore(path)) as db:
        teams = roster()
        for side in teams:
            for p in side['players']:
                p['hero'] = 'MCGINNIS'
        db.record_match({'matchId':'12000001','teams':teams})
    with closing(sqlite3.connect(path)) as sql, sql:
        sql.execute("UPDATE player_results SET hero_id=NULL WHERE side=2")
    with closing(HistoryStore(path)) as db:
        players = db.matches(include_incomplete=True)[0]['players']
        assert {p['hero_id'] for p in players if p['side']==2} == {'8'}
        assert {p['hero_id'] for p in players if p['side']==3} == {str(i) for i in range(1,7)}


def test_graphics_live_http_uses_same_player_measurements(tmp_path):
    import json
    from urllib.request import urlopen
    from PySide6.QtWidgets import QApplication
    from stat_manager.stat_manager_ui import StatManagerWindow
    from stat_manager.tournament_exports import graphics_document
    from stat_manager.network_export import start_export

    app = QApplication.instance() or QApplication([])
    w = StatManagerWindow(tmp_path/'settings.json',start_workers=False)
    try:
        cup = w.history_store.save_tournament('Cup')
        teams = roster()
        for team in teams:
            for i, p in enumerate(team['players']):
                p.pop('heroId')
                p.update(hero='Швейцар',heroHealing=i,objectiveDamage=2*i)
        mid = '13010001'
        match = {'matchId':mid,'teams':teams,'gameClock':'05:00','status':'live'}
        w.history_store.record_match(match,tournament_id=cup)
        w.receive('match',match)
        w.receive('player_slots',(mid,[(t['side'],i,p) for t in teams for i,p in enumerate(t['players'])]))
        w.update_views()
        def provide(identifier):
            return graphics_document(w.history_store,identifier,('live_players',),w.published)
        with closing(start_export('127.0.0.1/8','test',lambda:{},port=0,graphics=provide)) as lan:
            with urlopen(lan.profile_url(f'graphics-{cup}','json')) as r:
                rows = json.load(r)['live_players']
        assert len(rows)==12
        for i,row in enumerate(rows):
            assert row['hero_id']==69 and row['hero_damage']==300
            assert row['healing']==i%6 and row['objective_damage']==2*(i%6)
            assert json.loads(row['build_item_ids'])==[100+i%6,200+i%6]
    finally:
        w.close()


def test_hud_supplement_checks_clock_identity_and_genuine_zero():
    from stat_manager.stat_manager import MatchState

    state = MatchState()
    primary = {'matchId':'12000001','gameClock':'05:00','teams':roster()}
    for t in primary['teams']:
        for p in t['players']:
            p['heroDamage'] = 0
    assert state.update(primary)
    sample = {'side':2,'players':[{'name':'2-0','heroDamage':900,'heroHealing':22}]}
    def send(mid, clock, teams):
        return state.supplement_hud({'matchId':primary['matchId'],'match':primary,
            'heroes':{'matchId':mid,'gameClock':clock,'teams':teams}})
    assert not send('12000002','05:00',[sample])
    assert not send('12000001','04:50',[sample])
    assert not send('12000001','05:00',[{'side':3,'players':sample['players']}])
    assert send('12000001','05:00',[sample])
    assert state.players[2][0]['heroDamage']==0 and state.players[2][0]['healing']==22


def test_kda_after_stat_restart_and_partial_hud_roster(tmp_path):
    import copy
    from stat_manager.stat_manager import MatchState

    path = tmp_path / 'history.db'
    teams = roster()
    for i, player in enumerate(p for t in teams for p in t['players']):
        player.update(kills=i, deaths=i//2, assists=i+1)
    frame = {'matchId':'12000001','teams':teams,'gameClock':'05:00','status':'live'}
    with closing(HistoryStore(path)) as db:
        db.record_match(frame)

    with closing(HistoryStore(path)) as db:
        state = HistoryCapture(db, season='').state
        partial = copy.deepcopy(frame)
        partial['gameClock'] = '05:05'
        for team in partial['teams']:
            team['players'].reverse()
            for p in team['players']:
                for k in ('kills','deaths','assists'):
                    p.pop(k)
        assert state.update(partial)
        assert state.players[2][0]['kills'] == 5
        assert state.players[3][0]['assists'] == 12
        richer = copy.deepcopy(frame)
        richer['gameClock'] = partial['gameClock']
        richer['teams'][0]['players'][5]['kills'] = 7
        assert state.supplement_hud({'matchId':frame['matchId'],'match':partial,'telemetry':richer})
        assert state.player_rows()[0][4:7] == (7,2,6)
        assert state.update({**partial,'matchId':'12000002'})
        assert 'kills' not in state.players[2][0]
        before = MatchState(load_saved_kda=db.saved_live_kda)
        assert before.update({**partial,'gameClock':'04:59'})
        assert 'kills' not in before.players[2][0]


def test_fresh_hud_counters_fill_reset_kda_without_saved_match():
    from stat_manager.stat_manager import MatchState
    primary = {'matchId':'12000001','gameClock':'05:00','teams':[
        {'side':2,'players':[{'name':'Player','kills':0,'deaths':0,'assists':0}]}]}
    same = {**primary,'teams':[{'side':2,'players':[{'name':'Player','kills':3,'deaths':0,'assists':1}]}]}
    state = MatchState()
    assert state.update(primary)
    assert state.supplement_hud({'matchId':'12000001','match':primary,'telemetry':same})
    assert state.player_rows()[0][4:7]==(3,0,1)
    assert state.update(primary)
    assert state.player_rows()[0][4:7]==(3,0,1)


def test_hud_owns_series_points_and_stat_uses_the_received_tournament(tmp_path):
    from observer_assist.tournaments import TournamentStore
    from observer_assist.hud_export import full_export
    from stat_manager.hud_import import parse_hud_import, apply_hud_import
    with closing(TournamentStore(tmp_path/'hud.sqlite3')) as hud, closing(HistoryStore(tmp_path/'stat.sqlite3')) as stat:
        cup = hud.create('Studio Cup')
        hud.set_series_points(cup, 5, -1)
        doc = parse_hud_import(full_export(None, (), (hud.get(cup),)))
        apply_hud_import(stat, doc)
        (saved,) = stat.tournaments()
        assert stat.tournament_scoring(saved['id']) == (5, -1)
        hud.set_series_points(cup, 2, 0)
        apply_hud_import(stat, parse_hud_import(full_export(None, (), (hud.get(cup),))))
        assert stat.tournament_scoring(saved['id']) == (2, 0)


def test_selected_graphics_scope_uses_only_real_matching_samples(tmp_path):
    from stat_manager.tournament_exports import graphics_document,graphics_id,graphics_table
    from stat_manager.report_exports import report_id,report_table
    from stat_manager.cloud_sync import supported_dataset
    with closing(HistoryStore(tmp_path/'scope.db')) as db:
        cup=db.save_tournament('Cup')
        a=db.save_team(cup,'Amber',[str(i) for i in range(20,26)])
        b=db.save_team(cup,'Blue',[str(i) for i in range(30,36)])
        other=db.save_tournament('Other')
        first=roster()
        first[0]['players'][0].update(heroId=91,heroDamage=1200,kills=5)
        second=roster()
        second[0]['players'][0].update(heroId=92,heroDamage=9999)
        for mid,teams,stage,tid in [('12000001',first,'Swiss',cup),('12000002',second,'Final',cup),
                                    ('12000003',second,'Swiss',other)]:
            db.record_match({'matchId':mid,'teams':teams,'gameClock':'10:00','matchEnded':True,'winningSide':2},
                            tournament_id=tid,season=stage)
        whole=graphics_document(db,graphics_id(cup))
        assert whole['tournament_stats']['matches']==2
        assert whole['tournament_stats']['player_samples']==24
        assert {'popular_heroes','winrate_leaders','mvp','tournament_stats','mega_summary'}<=whole.keys()
        selected=dict(season='Swiss',team_ids=(a,),player_ids=('account:20',))
        ident=graphics_id(cup,**selected)
        assert ident!=graphics_id(cup) and supported_dataset(ident)
        data=graphics_document(db,ident)
        assert data['scope']=={'stage':'Swiss','day':None,'team_ids':[a],'player_ids':['account:20']}
        assert data['tournament_stats']['matches']==data['tournament_stats']['player_samples']==1
        assert data['tournament_stats']['metrics']['hero_damage']=={'samples':1,'total':1200,'average':1200.0}
        assert data['popular_heroes'][0]['hero_id']=='91' and data['popular_heroes'][0]['picks']==1
        assert [p['identity'] for p in data['mega_summary']['players']]==['account:20']
        assert data['mega_summary']['matches'][0]['match_id']=='12000001'
        player_only=graphics_document(db,graphics_id(cup,player_ids=('account:20',)))
        assert {t['team_id'] for t in player_only['mega_summary']['teams']}=={a}
        assert data['mvp']['match_id']=='12000001'
        records=profile_rows(*report_table(db,report_id(cup,'performances',**selected)))
        assert [(r['identity'],r['match_id'],r['hero_damage']) for r in records]==[('account:20','12000001',1200)]
        sheet=profile_rows(*graphics_table(data))
        assert any(r['section']=='tournament_stats.metrics.hero_damage' and r['total']==1200 for r in sheet)
        one=graphics_document(db,graphics_id(cup,section='tournament_stats',**selected))
        assert set(one)=={'tournament_id','tournament','scope','tournament_stats'}
        assert one['tournament_stats']==data['tournament_stats']
        # A disjoint exact selection doesn't fall back to all data.
        empty=graphics_document(db,graphics_id(cup,season='Swiss',team_ids=(b,),player_ids=('account:20',)))
        assert empty['tournament_stats']['matches']==0 and empty['popular_heroes']==[]
        assert empty['mvp'] is None and empty['mega_summary']['players']==[]
        # LAN links remain pinned and carry precisely the same JSON.
        import json
        from urllib.request import urlopen
        from stat_manager.network_export import start_export
        with closing(start_export('127.0.0.1/8','test',lambda:{},port=0,graphics=lambda key:graphics_document(db,key))) as lan:
            with urlopen(lan.profile_url(ident,'json')) as response:assert json.load(response)==data
            with urlopen(lan.profile_url(graphics_id(cup),'json')) as response:assert json.load(response)['tournament_stats']['matches']==2


def test_named_exports_keep_independent_sections_filters_and_lan_links(tmp_path, monkeypatch):
    import json
    from urllib.error import HTTPError
    from urllib.request import urlopen

    import pytest
    from PySide6.QtWidgets import QApplication, QCheckBox, QComboBox, QDialog, QLineEdit, QPushButton

    from stat_manager.network_export import start_export
    from stat_manager.stat_manager_ui import StatManagerWindow
    from stat_manager.tournament_exports import graphics_document, season_export_id

    app = QApplication.instance() or QApplication([])
    path = tmp_path / 'settings.json'
    window = StatManagerWindow(path, start_workers=False)
    try:
        cup = window.history_store.save_tournament('Cup')
        for mid, stage in (('12000001', 'Group'), ('12000002', 'Final')):
            window.history_store.record_match(
                {'matchId': mid, 'teams': roster(), 'gameClock': '02:00', 'matchEnded': True, 'winningSide': 2},
                season=stage, tournament_id=cup,
            )
        window.refresh_tournaments()

        def configure(title, sections, stage=None, *, cancel=False):
            def interact(dialog):
                name = dialog.findChild(QLineEdit, 'datasetName')
                save = dialog.findChild(QPushButton, 'saveDataset')
                name.setText(title)
                tournament = dialog.findChild(QComboBox, 'dataset_tournament')
                tournament.setCurrentIndex(tournament.findData(cup))
                if stage:
                    period = dialog.findChild(QComboBox, 'dataset_period')
                    period.setCurrentIndex(period.findData(season_export_id(stage)))
                boxes = [box for box in dialog.findChildren(QCheckBox) if box.objectName().startswith('dataset_section_')]
                assert len(boxes) == 15
                assert len({box.parentWidget() for box in boxes}) == 3
                for box in boxes:
                    box.setChecked(False)
                assert not save.isEnabled()
                for box in boxes:
                    box.setChecked(box.objectName().removeprefix('dataset_section_') in sections)
                assert save.isEnabled()
                return QDialog.DialogCode.Rejected if cancel else QDialog.DialogCode.Accepted
            monkeypatch.setattr(QDialog, 'exec', interact)

        configure('Эфир', ('matches', 'tournament_stats', 'last_match'), 'Final')
        next(button for button in window.findChildren(QPushButton) if button.text() == 'Новый набор…').click()
        first = window.named_dataset_selector.currentData()
        assert not window.named_dataset_links['api'][1].isEnabled()

        configure('Аналитика', ('popular_heroes',))
        window.edit_named_dataset()
        second = window.named_dataset_selector.currentData()
        assert first != second

        def read(url):
            with urlopen(url) as response:
                assert response.headers.get_content_type() == 'application/json'
                return json.load(response)

        server = start_export(
            '127.0.0.1/8', 'test', lambda: {}, port=0,
            graphics=window.selected_graphics_document,
            datasets=lambda key: window.named_datasets.get(key),
            dataset_document=lambda scope, sections: graphics_document(window.history_store, scope, sections),
        )
        window.receive_lan(server, '')
        window.named_dataset_selector.setCurrentIndex(window.named_dataset_selector.findData(first))
        json_url = window.named_dataset_links['json'][0].text()
        api_url = window.named_dataset_links['api'][0].text()
        assert '/api/v1/exports/dataset-' in json_url and '/api/v1/datasets/' in api_url
        document = read(json_url)
        assert document == read(api_url)
        assert document['id'] == first and document['name'] == 'Эфир'
        assert document['tournament_stats']['matches'] == 1
        assert document['last_match']['match_id'] == '12000002'
        assert (document['last_match']['amber_kills'], document['last_match']['sapphire_kills']) == (0, 0)
        assert document['last_match']['duration_seconds'] == 120
        assert document['last_match']['duration_clock'] == '02:00'
        assert document['scope']['stage'] == 'Final'
        assert 'matches' in document and 'popular_heroes' not in document
        second_document = read(server.dataset_url(second))
        assert set(second_document) == {'id', 'name', 'tournament', 'tournament_id', 'popular_heroes'}
        assert 'mvp' in read(server.profile_url(f'graphics-{cup}'))
        for url in (json_url, api_url):
            with pytest.raises(HTTPError) as denied:
                read(url.partition('?')[0])
            assert denied.value.code == 403
        with pytest.raises(HTTPError) as missing:
            read(server.dataset_url('0' * 32))
        assert missing.value.code == 404

        configure('Финальный эфир', ('winrate_leaders',))
        window.named_dataset_edit.click()
        assert window.named_dataset_links['json'][0].text() == json_url
        assert window.named_dataset_links['api'][0].text() == api_url
        renamed = read(api_url)
        assert renamed['id'] == first and renamed['name'] == 'Финальный эфир'
        assert renamed['scope']['stage'] == 'Final'
        assert 'winrate_leaders' in renamed and 'matches' not in renamed
        configure('Отменено', ('records',), cancel=True)
        window.named_dataset_edit.click()
        assert read(json_url) == renamed
        assert read(server.dataset_url(second)) == second_document
    finally:
        window.close()

    reopened = StatManagerWindow(path, start_workers=False)
    try:
        assert set(reopened.named_datasets) == {first, second}
        assert reopened.named_datasets[first].name == 'Финальный эфир'
        assert reopened.named_datasets[first].sections == ('winrate_leaders',)
        assert reopened.named_datasets[second].sections == ('popular_heroes',)
    finally:
        reopened.close()


def test_last_match_exact_souls_and_no_stale_totals(tmp_path):
    from stat_manager.tournament_exports import graphics_document
    from stat_manager.hud_feed import HudReader
    from observer_assist.hud_kda import fill_kda
    teams = roster()
    for team in teams:
        for i, p in enumerate(team['players']):
            p['souls'] = '25k'
    teams[0]['players'][0]['souls'] = '25 000'
    frame = {'matchId':'12000001', 'teams':teams, 'gameClock':'30:00', 'status':'live'}
    replay = {'matchId':frame['matchId'], 'gameSeconds':1800,
              'players':[{**p, 'team':t['side'], 'netWorth':25170+i}
                         for t in teams for i,p in enumerate(t['players'])]}
    for invalid in (dict(matchId='99'), dict(gameSeconds=1790), dict(gameSeconds=1801)):
        assert fill_kda(frame, [{**replay, **invalid}])['teams'][0]['players'][1]['souls'] == '25k'
    fresh = fill_kda(frame, [replay])
    assert fresh['teams'][0]['players'][1]['souls'] == 25171
    assert fresh['teams'][0]['players'][1]['statisticsSources']['souls'] == 'sourcetv'
    row = HudReader().read('hud', {'matchId':frame['matchId'], 'match':fresh})
    with closing(HistoryStore(tmp_path/'exact.db')) as store:
        tid = store.save_tournament('Cup')
        store.record_match(row, tournament_id=tid)
        final = {**row, 'gameClock':'30:05', 'matchEnded':True, 'winningSide':2}
        final['teams'][1]['players'][1] = {**teams[1]['players'][1], 'souls':'25.4k'}
        store.record_match(final, tournament_id=tid)
        last = graphics_document(store, f'graphics-{tid}')['last_match']
        assert last['series_score_a'] is last['series_winner'] is None
        assert last['winner_team'] == 'Amber'
        assert [p['souls'] for p in last['players'][:6]] == [25000,25171,25172,25173,25174,25175]
        assert last['teams'][0]['souls'] == 25000 + sum(range(25171,25176))
        assert not last['players'][7]['souls'] and not last['teams'][1]['souls']


def test_hero_names_and_recent_inventory_persist_for_graphics_and_stat(tmp_path):
    from stat_manager.tournament_exports import graphics_document
    import json
    teams=roster()
    for t in teams:
        for i,p in enumerate(t['players']):
            p.pop('hero')
            p.pop('ownedItems')
            p['heroId']=(50,2,3,4,6,7)[i]
            p['lastSeenInventory']={'ids':[4000000000,200+i],'gameSeconds':1033.625}
    teams[0]['players'][0].update(kills=11,deaths=1,assists=14)
    with closing(HistoryStore(tmp_path/'db')) as db:
        cup=db.save_tournament('Cup')
        db.save_team(cup,'A',['20'])
        db.save_team(cup,'B',['30'])
        db.record_match(dict(matchId='12000001',teams=teams,gameClock='17:48',matchEnded=True,winningSide=2),tournament_id=cup)
    with closing(HistoryStore(tmp_path/'db')) as db:
        data=graphics_document(db,f'graphics-{cup}',sections=['heroes','popular_heroes','winrate_leaders','mvp','last_match'])
        for key in ('heroes','popular_heroes','winrate_leaders'):
            assert all(p['hero_name'] for p in data[key])
        assert all(json.loads(p['broadcast_build'])[0]==4000000000 for p in db.matches()[0]['players'])
        assert data['mvp']['hero_name']=='Pocket' and data['mvp']['assists']==14
        assert data['mvp']==data['last_match']['players'][0]
        assert [p['item_2'] for p in data['last_match']['players']]==[200,201,202,203,204,205]*2
