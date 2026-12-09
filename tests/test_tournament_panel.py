import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtCore import QEvent, QSettings
from PySide6.QtWidgets import QApplication
from observer_assist.tournament_panel import TournamentPanel
from observer_assist.tournaments import TournamentStore


def test_winner_names_follow_selected_teams_with_stable_side_ids(tmp_path):
    app = QApplication.instance() or QApplication([])
    store = TournamentStore(tmp_path / 'db.sqlite')
    tid = store.create('Cup')
    alpha, beta = store.add_team(tid, 'Alpha'), store.add_team(tid, 'Beta')
    settings = QSettings(str(tmp_path / 'ui.ini'), QSettings.Format.IniFormat)
    settings.setValue('tournament/active', tid)
    panel = TournamentPanel(store, settings, lambda: None)
    try:
        panel.amber.setCurrentIndex(panel.amber.findData(alpha))
        panel.sapphire.setCurrentIndex(panel.sapphire.findData(beta))
        assert panel.winner.itemText(panel.winner.findData(2)) == 'Alpha'
        assert panel.winner.itemText(panel.winner.findData(3)) == 'Beta'
        panel.winner.setCurrentIndex(panel.winner.findData(2))
        panel.amber.setCurrentIndex(panel.amber.findData(beta))
        panel.sapphire.setCurrentIndex(panel.sapphire.findData(alpha))
        assert panel.winner.currentData() == 2
        assert panel.winner.currentText() == 'Beta'
        panel.set_slave(True)
        panel.apply_shared({'tournament': store.get(tid), 'amber': alpha, 'sapphire': beta})
        assert panel.winner.itemText(panel.winner.findData(2)) == 'Alpha'
        assert panel.winner.itemText(panel.winner.findData(3)) == 'Beta'
        assert not panel.winner.isEnabled()
    finally:
        panel.stop()
        panel.close()
        panel.deleteLater()
        app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        store.close()


def test_import_edit_rosters_logo_and_slave_readonly(tmp_path, monkeypatch):
    from PySide6.QtGui import QImage, QColor
    from PySide6.QtWidgets import QInputDialog, QFileDialog
    app = QApplication.instance() or QApplication([])
    store = TournamentStore(tmp_path / 'db.sqlite')
    tid = store.create('Cup')
    snapshot = {'matchId': '123', 'teams': [
        {'side': 2, 'players': [{'name': 'Ada', '_accountId': 101}]},
        {'side': 3, 'players': [{'name': 'Ben', '_accountId': 102}]},
    ]}
    settings = QSettings(str(tmp_path / 'ui.ini'), QSettings.Format.IniFormat)
    settings.setValue('tournament/active', tid)
    panel = TournamentPanel(store, settings, lambda: snapshot)
    try:
        assert panel.import_players.isEnabled()
        panel.import_players.click()
        left, right = panel.amber.currentData(), panel.sapphire.currentData()
        assert left != right and left and right
        panel.team.setCurrentIndex(panel.team.findData(left))
        panel.players.setCurrentRow(0)
        assert 'Ada' in panel.players.item(0).text()
        monkeypatch.setattr(QInputDialog, 'getText', lambda *a, **kw: ('Alpha', True))
        panel.rename_team.click()
        assert panel.amber.currentText() == 'Alpha'
        panel.players.setCurrentRow(0)
        monkeypatch.setattr(QInputDialog, 'getText', lambda *a, **kw: ('ON AIR', True))
        panel.edit_nickname.click()
        assert 'ON AIR' in panel.players.item(0).text()
        assert panel.edit_nickname_scale.isEnabled()
        assert '100%' in panel.edit_nickname_scale.text()
        monkeypatch.setattr(QInputDialog, 'getInt', lambda *a, **kw: (75, True))
        panel.edit_nickname_scale.click()
        assert '75%' in panel.edit_nickname_scale.text()
        assert 'ON AIR' in panel.players.currentItem().text()
        assert panel.history.player_nickname_scale(2, snapshot['teams'][0]['players'][0]) == 75
        png = tmp_path / 'logo.png'
        img = QImage(320, 200, QImage.Format.Format_RGB32)
        img.fill(QColor('#225599'))
        assert img.save(str(png))
        monkeypatch.setattr(QFileDialog, 'getOpenFileName', lambda *a, **kw: (str(png), ''))
        panel.upload_logo.click()
        assert panel.history.team_logo(2)
        assert not panel.logo_preview.pixmap().isNull()
        before = store.get(tid)
        panel.set_slave(True)
        panel.apply_shared({'tournament': before, 'amber': left, 'sapphire': right})
        assert not panel.import_players.isEnabled()
        assert not panel.rename_team.isEnabled()
        assert not panel.edit_nickname.isEnabled()
        assert not panel.edit_nickname_scale.isEnabled()
        assert not panel.upload_logo.isEnabled()
        assert not panel.clear_logo.isEnabled()
        panel._import_match()
        panel._rename_team()
        panel._upload_logo()
        panel._edit_nickname_scale()
        assert store.get(tid) == before
        assert panel.history.team_logo(2)
    finally:
        panel.stop()
        panel.close()
        panel.deleteLater()
        app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        store.close()


def test_match_import_can_confirm_archive_restore_without_duplicate_or_history_loss(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QMessageBox
    app = QApplication.instance() or QApplication([])
    store = TournamentStore(tmp_path / 'db.sqlite')
    tid = store.create('Cup')
    snapshot = {'matchId': '123', 'gameClock': '12:00', 'teams': [
        {'side': 2, 'players': [{'name': 'Ada', '_accountId': 101}]},
        {'side': 3, 'players': [{'name': 'Ben', '_accountId': 102}]},
    ]}
    left, right, _ = store.import_match(tid, snapshot)
    ident = store.get(tid)['teams'][0]['players'][0]['id']
    store.remove_player(tid, left, ident)
    archived = store.get(tid)
    settings = QSettings(str(tmp_path / 'ui.ini'), QSettings.Format.IniFormat)
    settings.setValue('tournament/active', tid)
    panel = TournamentPanel(store, settings, lambda: snapshot)
    try:
        monkeypatch.setattr(QMessageBox, 'question', lambda *a, **kw: QMessageBox.StandardButton.No)
        panel.import_players.click()
        assert store.get(tid) == archived
        monkeypatch.setattr(QMessageBox, 'question', lambda *a, **kw: QMessageBox.StandardButton.Yes)
        panel.import_players.click()
        player = store.get(tid)['teams'][0]['players'][0]
        assert player['id'] == ident and not player.get('archived')
        assert panel.amber.currentData() == left and panel.sapphire.currentData() == right
        assert panel.players.count() == 1 and 'Ada' in panel.players.item(0).text()
        assert 'Восстанов' in panel.import_status.text()
        panel.import_players.click()
        assert len(store.get(tid)['teams'][0]['players']) == 1
    finally:
        panel.stop(); panel.close(); panel.deleteLater()
        app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        store.close()


def test_match_id_timer_stays_in_selected_language_without_rewriting_label(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QWidget
    from observer_assist.i18n_qt import LanguageController
    app = QApplication.instance() or QApplication([])
    store = TournamentStore(tmp_path / 'db.sqlite')
    tid = store.create('Cup')
    settings = QSettings(str(tmp_path / 'ui.ini'), QSettings.Format.IniFormat)
    settings.setValue('tournament/active', tid)
    root = QWidget()
    snapshot = {'matchId': '123', 'gameClock': '13:00', 'teams': []}
    panel = TournamentPanel(store, settings, lambda: snapshot, parent=root)
    root.language = LanguageController(root, settings)
    try:
        root.language.set_language('en')
        assert panel.add_player_by_account.text() == 'Add by Steam ID'
        writes = []
        original = panel.current.setText
        monkeypatch.setattr(panel.current, 'setText', lambda text: (writes.append(text), original(text))[1])
        for _ in range(5):
            panel._refresh_match()
            assert panel.current.text() == 'Match ID 123 · 13:00'
        assert not writes
        snapshot['gameClock'] = '13:01'
        panel._refresh_match()
        assert writes == ['Match ID 123 · 13:01']
        root.language.set_language('ru')
        assert panel.add_player_by_account.text() == 'Добавить по Steam ID'
        panel._refresh_match()
        assert panel.current.text() == 'ID матча 123 · 13:01'
    finally:
        panel.stop()
        root.close()
        root.deleteLater()
        app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        store.close()


def test_removal_buttons_confirm_and_clear_active_selection_preserve_history(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QMessageBox
    app = QApplication.instance() or QApplication([])
    store = TournamentStore(tmp_path / 'db.sqlite')
    tid = store.create('Cup')
    snapshot = {'matchId': '123', 'teams': [
        {'side': 2, 'name': 'Alpha', 'players': [{'name': 'Ada', '_accountId': 101}]},
        {'side': 3, 'name': 'Beta', 'players': [{'name': 'Ben', '_accountId': 102}]},
    ]}
    left, right, _ = store.import_match(tid, snapshot)
    store.record(tid, left, right, 2, snapshot)
    settings = QSettings(str(tmp_path / 'ui.ini'), QSettings.Format.IniFormat)
    settings.setValue('tournament/active', tid)
    settings.setValue('tournament/amber', left)
    settings.setValue('tournament/sapphire', right)
    panel = TournamentPanel(store, settings, lambda: snapshot)
    try:
        panel.team.setCurrentIndex(panel.team.findData(left))
        panel.players.setCurrentRow(0)
        before = store.get(tid)
        monkeypatch.setattr(QMessageBox, 'question', lambda *a, **kw: QMessageBox.StandardButton.No)
        panel.remove_player.click()
        assert store.get(tid) == before
        monkeypatch.setattr(QMessageBox, 'question', lambda *a, **kw: QMessageBox.StandardButton.Yes)
        panel.remove_player.click()
        assert panel.players.count() == 0
        assert not panel.remove_player.isEnabled()
        panel.remove_team.click()
        assert panel.team.findData(left) == -1 and panel.amber.findData(left) == -1
        assert panel.amber.currentData() is None
        assert not settings.value('tournament/amber')
        assert panel.matches.count() == 1
        assert 'Alpha' in panel.matches.item(0).text()
        assert panel.history.left is None
        assert not panel.remove_team.isEnabled()
        panel.set_slave(True)
        panel.apply_shared({'tournament': store.get(tid), 'amber': None, 'sapphire': right})
        assert panel.amber.findData(left) == -1
        assert not panel.remove_team.isEnabled()
        assert not panel.remove_player.isEnabled()
    finally:
        panel.stop()
        panel.close()
        panel.deleteLater()
        app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        store.close()


def test_logo_import_keeps_512_rgba_resolution(tmp_path):
    import base64
    from PySide6.QtGui import QImage
    from observer_assist.tournament_panel import read_team_logo
    app = QApplication.instance() or QApplication([])
    path = tmp_path / 'logo.png'
    image = QImage(512, 512, QImage.Format.Format_RGBA8888)
    # High entropy opaque pixels: a logo must not shrink to fit the old 16KiB cap.
    import random
    randomizer = random.Random(17)
    for y in range(image.height()):
        for x in range(image.width()):
            image.setPixel(x, y, 0xff000000 | randomizer.randrange(0x1000000))
    assert image.save(str(path))
    encoded = read_team_logo(path)
    decoded = QImage.fromData(base64.b64decode(encoded.split(',', 1)[1]))
    assert decoded.width() == decoded.height() == 512


def test_add_player_by_steam_id_without_nickname_and_disable_on_slave(tmp_path, monkeypatch):
    monkeypatch.setattr('observer_assist.tournament_panel.lookup_steam_nickname', lambda _: None, raising=False)
    app = QApplication.instance() or QApplication([])
    store = TournamentStore(tmp_path / 'db.sqlite')
    tid = store.create('Cup')
    team = store.add_team(tid, 'Alpha')
    settings = QSettings(str(tmp_path / 'ui.ini'), QSettings.Format.IniFormat)
    settings.setValue('tournament/active', tid)
    panel = TournamentPanel(store, settings, lambda: None)
    try:
        assert not panel.add_player_by_account.isEnabled()
        panel.team.setCurrentIndex(panel.team.findData(team))
        panel.player_account.setText('76561197960265829')
        assert panel.player_name.text() == ''
        panel.add_player_by_account.click()
        assert store.get(tid)['teams'][0]['players'][0]['accountId'] == 101
        assert panel.players.count() == 1
        assert panel.player_account.text() == ''
        panel.player_account.setText('not an id')
        panel.add_player_by_account.click()
        assert panel.status.text()
        assert panel.players.count() == 1
        panel.set_slave(True)
        assert not panel.add_player_by_account.isEnabled()
    finally:
        panel.stop()
        panel.close()
        panel.deleteLater()
        app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        store.close()


def test_account_registration_loads_public_nickname_without_blocking(tmp_path, monkeypatch):
    from threading import Event
    from PySide6.QtTest import QTest
    gate = Event()
    requested = []
    def lookup(account):
        requested.append(account)
        gate.wait(3)
        return 'Игрок Ω'
    monkeypatch.setattr('observer_assist.tournament_panel.lookup_steam_nickname', lookup, raising=False)
    app = QApplication.instance() or QApplication([])
    store = TournamentStore(tmp_path / 'db.sqlite')
    tid = store.create('Cup')
    team = store.add_team(tid, 'Alpha')
    settings = QSettings(str(tmp_path / 'ui.ini'), QSettings.Format.IniFormat)
    settings.setValue('tournament/active', tid)
    panel = TournamentPanel(store, settings, lambda: None)
    try:
        panel.team.setCurrentIndex(panel.team.findData(team))
        panel.player_account.setText('76561197960265829')
        panel.add_player_by_account.click()
        player = store.get(tid)['teams'][0]['players'][0]
        assert player['name'] == 'Steam #101' and player['accountOnly']
        store.set_player_nickname(tid, team, player['id'], 'Broadcast')
        gate.set()
        for _ in range(100):
            QTest.qWait(20)
            if store.get(tid)['teams'][0]['players'][0]['name'] == 'Игрок Ω':
                break
        result = store.get(tid)['teams'][0]['players'][0]
        assert requested == [101]
        assert result == {**player, 'name': 'Игрок Ω', 'displayName': 'Broadcast'}
        assert 'Игрок Ω' in panel.players.item(0).text()
    finally:
        gate.set()
        panel.stop(); panel.close(); panel.deleteLater()
        app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        store.close()


def test_account_registration_prefers_exact_live_match_name(tmp_path, monkeypatch):
    requested = []
    monkeypatch.setattr('observer_assist.tournament_panel.lookup_steam_nickname', lambda account: requested.append(account), raising=False)
    app = QApplication.instance() or QApplication([])
    store = TournamentStore(tmp_path / 'db.sqlite')
    tid = store.create('Cup')
    team = store.add_team(tid, 'Alpha')
    settings = QSettings(str(tmp_path / 'ui.ini'), QSettings.Format.IniFormat)
    settings.setValue('tournament/active', tid)
    live = {'teams': [{'side': 2, 'players': [{'name': 'Other', '_accountId': 102}, {'name': 'Live Nick', '_accountId': 101}]}]}
    panel = TournamentPanel(store, settings, lambda: live)
    try:
        panel.team.setCurrentIndex(panel.team.findData(team))
        panel.player_account.setText('101')
        panel.add_player_by_account.click()
        assert store.get(tid)['teams'][0]['players'][0]['name'] == 'Live Nick'
        assert not requested
    finally:
        panel.stop(); panel.close(); panel.deleteLater()
        app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        store.close()


def test_import_confirms_existing_rosters_and_reselects_visible_team_on_side_swap(tmp_path):
    app = QApplication.instance() or QApplication([])
    store = TournamentStore(tmp_path / 'db.sqlite')
    tid = store.create('Cup')
    snapshot = {'matchId': '123', 'teams': [
        {'side': 2, 'players': [{'name': 'Ada', '_accountId': 101}]},
        {'side': 3, 'players': [{'name': 'Ben', '_accountId': 102}]},
    ]}
    left, right, _ = store.import_match(tid, snapshot)
    unused = store.add_team(tid, 'Unused')
    store.record(tid, left, right, 2, snapshot)
    settings = QSettings(str(tmp_path / 'ui.ini'), QSettings.Format.IniFormat)
    settings.setValue('tournament/active', tid)
    settings.setValue('tournament/amber', left)
    settings.setValue('tournament/sapphire', right)
    settings.setValue('tournament/sideMatchId', '123')
    snapshot.update(matchId='124')
    snapshot['teams'][0]['side'], snapshot['teams'][1]['side'] = 3, 2
    panel = TournamentPanel(store, settings, lambda: snapshot)
    try:
        panel.team.setCurrentIndex(panel.team.findData(unused))
        assert panel.players.count() == 0
        panel.import_players.click()
        assert panel.amber.currentData() == right
        assert panel.sapphire.currentData() == left
        assert panel.team.currentData() in (left, right)
        assert panel.players.count() == 1
        assert 'уже' in panel.import_status.text().lower()
        assert len(store.get(tid)['matches']) == 1
        assert len(store.get(tid)['teams'][0]['players']) == 1
        assert len(store.get(tid)['teams'][1]['players']) == 1
        # Repeated clicks are an explicit successful confirmation, not a silent no-op.
        panel.import_players.click()
        assert 'уже' in panel.import_status.text().lower()
        snapshot.update(matchId='125')
        snapshot['teams'][1]['players'].append({'name': 'Cyd', '_accountId': 103})
        panel.import_players.click()
        assert 'Добавлено игроков: 1' in panel.import_status.text()
        confirmed = store.get(tid)
        assert {p['accountId'] for t in confirmed['teams'] if t['id'] == right for p in t['players']} == {102, 103}
        assert len(confirmed['matches']) == 1
    finally:
        panel.stop()
        panel.close()
        panel.deleteLater()
        app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        store.close()


def test_import_missing_ids_opens_match_local_mapping_then_pending_retry_succeeds(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QDialog,QComboBox,QDialogButtonBox
    from PySide6.QtCore import QTimer
    app = QApplication.instance() or QApplication([])
    store = TournamentStore(tmp_path/'db.sqlite')
    tid=store.create('Cup')
    left,right=store.add_team(tid,'Alpha'),store.add_team(tid,'Beta')
    a=store.add_player_by_account(tid,left,101)
    b=store.add_player_by_account(tid,right,102)
    live={'matchId':'148037787','gameClock':'25:00','teams':[
        {'side':2,'players':[{'name':'Alice','hero':'Haze','kills':8}]},
        {'side':3,'players':[{'name':'Bob','hero':'Lash','kills':5}]}
    ]}
    attempt=store.stage_result(tid,left,right,2,live)
    original=store.attempt_path(attempt).read_bytes()
    settings=QSettings(str(tmp_path/'ui.ini'), QSettings.Format.IniFormat)
    settings.setValue('tournament/active',tid)
    settings.setValue('tournament/amber',left); settings.setValue('tournament/sapphire',right)
    panel=TournamentPanel(store,settings,lambda:live)
    try:
        def approve_dialog():
            dialog=app.activeModalWidget()
            assert isinstance(dialog,QDialog)
            combos=dialog.findChildren(QComboBox)
            assert len(combos)==2
            assert combos[0].currentData() is None and combos[1].currentData() is None
            combos[0].setCurrentIndex(combos[0].findData(a))
            combos[1].setCurrentIndex(combos[1].findData(b))
            box=dialog.findChild(QDialogButtonBox)
            for button in box.buttons():
                if box.buttonRole(button)==QDialogButtonBox.ButtonRole.AcceptRole:
                    assert button.isEnabled()
                    button.click()
                    break
        QTimer.singleShot(0,approve_dialog)
        panel.import_players.click()
        assert 'Сопоставлено игроков' in panel.import_status.text()
        assert panel.retry_result.isEnabled()
        panel.retry_result.click()
        assert not store.pending_results(tid)
        assert store.get(tid)['matches'][0]['winner']==2
        assert {p['playerId'] for p in store.get(tid)['matches'][0]['players']}=={a,b}
        assert store.attempt_path(attempt).read_bytes()==original
    finally:
        panel.stop(); panel.close(); panel.deleteLater()
        app.sendPostedEvents(None,QEvent.Type.DeferredDelete)
        store.close()


def test_retry_old_pending_uses_historical_mapping_without_touching_active_new_roster(tmp_path):
    from PySide6.QtWidgets import QDialog,QComboBox,QDialogButtonBox
    from PySide6.QtCore import QTimer
    app = QApplication.instance() or QApplication([])
    store = TournamentStore(tmp_path/'db.sqlite')
    tid=store.create('Cup')
    old={'matchId':'103','gameClock':'20:00','teams':[
        {'side':2,'name':'A','players':[{'name':'Ada','_accountId':101,'heroId':1}]},
        {'side':3,'name':'B','players':[{'name':'Ben','_accountId':102,'heroId':2}]},
    ]}
    left,right,_=store.import_match(tid,old)
    a=store.get(tid)['teams'][0]['players'][0]['id']
    b=store.get(tid)['teams'][1]['players'][0]['id']
    from copy import deepcopy
    pending=deepcopy(old)
    for team in pending['teams']:
        team['players'][0].pop('_accountId')
    attempt=store.stage_result(tid,left,right,2,pending)
    original=store.attempt_path(attempt).read_bytes()
    live=deepcopy(old);live['matchId']='104'
    live['teams'][0]['players'],live['teams'][1]['players']=live['teams'][1]['players'],live['teams'][0]['players']
    plan=store.plan_roster_transfers(tid,live,left=left,right=right)
    store.import_match(tid,live,left=left,right=right,restore_archived=True,confirmed_transfers=plan)
    before=store.get(tid)['teams']
    settings=QSettings(str(tmp_path/'ui.ini'),QSettings.Format.IniFormat)
    settings.setValue('tournament/active',tid)
    settings.setValue('tournament/amber',left);settings.setValue('tournament/sapphire',right)
    panel=TournamentPanel(store,settings,lambda:live)
    errors=[]
    try:
        def approve():
            dialog=app.activeModalWidget()
            try:
                assert isinstance(dialog,QDialog)
                assert 'Сопоставление' in dialog.windowTitle()
                combos=dialog.findChildren(QComboBox)
                assert len(combos)==2
                combos[0].setCurrentIndex(combos[0].findData(a))
                combos[1].setCurrentIndex(combos[1].findData(b))
                box=dialog.findChild(QDialogButtonBox)
                accept=next(btn for btn in box.buttons() if box.buttonRole(btn)==QDialogButtonBox.ButtonRole.AcceptRole)
                assert accept.isEnabled()
                accept.click()
            except Exception as error:
                errors.append(error)
                if dialog:
                    dialog.reject()
        QTimer.singleShot(0,approve)
        panel.retry_result.click()
        assert not errors,errors
        assert store.get(tid)['teams']==before
        assert store.get(tid)['matches'][0]['id']=='103'
        assert store.get(tid)['matches'][0]['winner']==2
        assert not store.pending_results(tid)
        assert store.attempt_path(attempt).read_bytes()==original
        assert panel.amber.currentData()==left and panel.sapphire.currentData()==right
    finally:
        panel.stop();panel.close();panel.deleteLater()
        app.sendPostedEvents(None,QEvent.Type.DeferredDelete)
        store.close()


def test_sheet_roster_label_does_not_repeat_name(tmp_path):
    from observer_assist.roster_sheet import RosterEntry
    app=QApplication.instance() or QApplication([])
    with TournamentStore(tmp_path/'db') as store:
        tid=store.create('Cup')
        store.import_rosters(tid,[RosterEntry('Team','IRBI',None)])
        settings=QSettings(str(tmp_path/'ui.ini'),QSettings.Format.IniFormat)
        settings.setValue('tournament/active',tid)
        panel=TournamentPanel(store,settings,lambda:None)
        try:
            panel.team.setCurrentIndex(panel.team.findData(store.get(tid)['teams'][0]['id']))
            assert panel.players.count()==1
            assert panel.players.item(0).text()=='IRBI'
        finally:
            panel.stop();panel.close();panel.deleteLater()
            app.sendPostedEvents(None,QEvent.Type.DeferredDelete)


def test_registered_teams_and_bound_final_are_automatic(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    store = TournamentStore(tmp_path/'auto.sqlite')
    tid = store.create('Cup')
    left = store.add_team(tid,'Alpha')
    right = store.add_team(tid,'Beta')
    store.add_player(tid,left,'Alice')
    store.add_player(tid,right,'Bob')
    settings=QSettings(str(tmp_path/'auto.ini'), QSettings.Format.IniFormat)
    settings.setValue('tournament/active',tid)
    live={'matchId':'12345','gameClock':'10:00','nativeMatchLive':True,'matchEnded':False,
          'teams':[{'side':2,'players':[{'name':'Alice','heroId':1,'kills':3,'deaths':1,'assists':4}]},
                   {'side':3,'players':[{'name':'Bob','heroId':2,'kills':1,'deaths':3,'assists':2}]}]}
    final={}
    panel=TournamentPanel(store,settings,lambda:live,recover_match=lambda mid:final.get(mid))
    try:
        assert (panel.history.left,panel.history.right)==(left,right)
        assert not store.get(tid)['matches']
        live.update(matchEnded=True,nativeMatchLive=False,winningSide=None,
                    finalEvidence='native-visible-match-end',matchBinding='native-lifecycle-v2')
        panel._refresh_match()
        assert not store.get(tid)['matches']
        # Late winner resolves the old exact match even after a new match starts.
        final['12345']={**live,'winningSide':2}
        live.update(matchId='12346',matchEnded=False,nativeMatchLive=True,winningSide=None)
        panel._auto_retry_at=0
        panel._refresh_match()
        result=store.get(tid)['matches']
        assert len(result)==1 and result[0]['id']=='12345' and result[0]['winner']==2
        assert result[0]['left']==left and result[0]['right']==right
        panel._auto_retry_at=0
        panel._refresh_match()
        assert len(store.get(tid)['matches'])==1
        # A final without exact match-bound proof must never be saved.
        live.update(matchEnded=True,nativeMatchLive=False,winningSide=3,matchBinding=None)
        panel._auto_retry_at=0
        panel._refresh_match()
        assert len(store.get(tid)['matches'])==1
    finally:
        panel.stop()
        panel.close()
        store.close()
