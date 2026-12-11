"""The operator edits an explicitly selected durable record, never a sorted row index."""
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from stat_manager.qt_database import DatabasePanel, DatabaseEditDialog


def tr(text, **values):
    return text.format(**values) if values else text


class Records:
    def __init__(self):
        self.calls = []
        self.rows = {
            'matches': [
                {'match_id':'10','played_at':'2026-12-03','season':'Cup','final':True,'winning_side':2,
                 'duration_seconds':100,'tournament':'Tournament','editable':True,'reason':''},
                {'match_id':'2','played_at':'2026-12-03','season':'Gold','final':True,'winning_side':3,
                 'duration_seconds':200,'tournament':'Gold','editable':False,'reason':'Gold-owned row'},
            ],
            'players': [
                {'match_id':'10','identity':'steam:42','name':'Ada','account_id':'42','hero_id':'8',
                 'side':2,'team_name':'Team A','kills':1,'deaths':2,'assists':3,'editable':True,'reason':''},
            ],
            'teams': [{'tournament_id':1,'tournament':'Cup','id':3,'name':'Team A','accounts':['42','43'],
                       'editable':True,'reason':''}],
            'rosters': [{'tournament_id':1,'tournament':'Cup','team_id':3,'team_name':'Team A','account_id':'42',
                         'editable':True,'reason':''}],
            'unidentified': [{'match_id':'10','identity':'anonymous','name':'Unknown','hero_id':'8',
                              'confirmed_identity':None,'editable':False,'reason':'Read-only observation'}],
        }

    def database_records(self, kind):
        return list(self.rows.get(kind, []))

    def delete_match(self, match_id, *, confirmed=False):
        self.calls.append(('delete_match',match_id,confirmed))
        self.rows['matches'] = [row for row in self.rows['matches'] if row['match_id'] != match_id]
        return {'backupPath':'backup.sqlite3','affected':1}

    def edit_match(self, match_id, **values):
        self.calls.append(('edit_match', match_id, values))
        return {'backupPath':'backup.sqlite3','affected':1}

    def edit_team(self, tournament_id, team_id, name, accounts, *, confirmed=False):
        self.calls.append(('edit_team',tournament_id,team_id,name,accounts,confirmed))
        return {'backupPath':'backup.sqlite3','affected':1}

    def edit_player_result(self, match_id, identity, **values):
        self.calls.append(('edit_player_result',match_id,identity,values))
        return {'backupPath':'backup.sqlite3','affected':1}


@pytest.fixture(scope='module')
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def panel(app):
    store = Records()
    panel = DatabasePanel(store, tr)
    panel.refresh()
    yield panel, store
    panel.close()


def test_search_sort_and_gold_lock_are_based_on_identity(panel):
    widget, store = panel
    model = widget.table.model()
    widget.table.sortByColumn(0, Qt.SortOrder.AscendingOrder)
    widget.table.setCurrentIndex(model.index(0,0))
    assert widget.selected_record()['match_id'] == '2'
    assert not widget.edit_button.isEnabled()
    assert not widget.delete_button.isEnabled()
    assert 'Gold-owned row' in widget.selection_note.text()
    widget.query.setText('10 Cup')
    assert model.rowCount() == 1
    widget.table.setCurrentIndex(model.index(0,0))
    assert widget.selected_record()['match_id'] == '10'
    assert widget.edit_button.isEnabled()
    widget.refresh()
    assert widget.selected_record()['match_id'] == '10'
    assert widget.query.text() == '10 Cup'


def test_delete_is_cancelled_by_default_and_calls_only_confirmed_record(panel, monkeypatch):
    widget, store = panel
    widget.query.setText('10')
    widget.table.setCurrentIndex(widget.table.model().index(0,0))
    monkeypatch.setattr(widget, '_confirm_delete', lambda *_: False)
    widget.delete_selected()
    assert not store.calls
    monkeypatch.setattr(widget, '_confirm_delete', lambda *_: True)
    widget.delete_selected()
    assert store.calls == [('delete_match','10',True)]
    assert widget.table.model().rowCount() == 0
    assert 'backup.sqlite3' in widget.notice.text()


def test_edit_dialog_validates_values_and_preserves_missing_or_immutable_fields(panel):
    widget, store = panel
    row = store.rows['matches'][0]
    dialog = DatabaseEditDialog(widget, 'matches', row, tr, widget.apply_edit)
    dialog.fields['duration_seconds'].setText('-3')
    dialog.save()
    assert not store.calls
    assert dialog.notice.text()
    dialog.fields['duration_seconds'].clear()
    dialog.fields['winning_side'].setCurrentIndex(dialog.fields['winning_side'].findData(3))
    dialog.save()
    assert store.calls == [('edit_match','10',{'duration_seconds':None,'winning_side':3,'confirmed':True})]
    row = store.rows['players'][0]
    player = DatabaseEditDialog(widget, 'players', row, tr, widget.apply_edit)
    assert player.fields['account_id'].isReadOnly()
    player.fields['kills'].setText('4')
    player.fields['assists'].clear()
    player.save()
    assert store.calls[-1] == ('edit_player_result','10','steam:42',{'metrics':{'kills':4.0,'assists':None},'confirmed':True})


def test_rosters_and_unknown_observations_are_read_only(panel, monkeypatch):
    widget, store = panel
    widget.kind.setCurrentIndex(widget.kind.findData('rosters'))
    widget.table.setCurrentIndex(widget.table.model().index(0,0))
    monkeypatch.setattr(widget, '_confirm_delete', lambda *_: True)
    widget.delete_selected()
    assert not store.calls
    assert not widget.edit_button.isEnabled()
    assert not widget.delete_button.isEnabled()
    widget.kind.setCurrentIndex(widget.kind.findData('unidentified'))
    widget.table.setCurrentIndex(widget.table.model().index(0,0))
    assert widget.selected_record()['name'] == 'Unknown'
    assert not widget.edit_button.isEnabled()
    assert not widget.delete_button.isEnabled()


def test_database_page_is_integrated_at_minimum_window_size(tmp_path, app):
    from stat_manager.stat_manager_ui import StatManagerWindow
    window = StatManagerWindow(tmp_path/'settings.json', start_workers=False)
    try:
        window.resize(710,590)
        window.show()
        window.open_section('database',tab='records')
        app.processEvents()
        assert window.sections.currentIndex() == window.page_indexes['database']
        assert window.database_panel.isVisible()
        assert window.width() == 710
        assert window.rail.rect().contains(window.section_buttons.button(window.page_indexes['database']).geometry())
        window.language.set_language('en')
        assert window.section_buttons.button(window.page_indexes['database']).text() == 'Database'
        assert window.database_panel.query.placeholderText() == 'Search by ID, name, team…'
    finally:
        window.close()


def test_real_database_edit_backup_hide_and_restore_are_auditable(tmp_path, app, monkeypatch):
    import sqlite3
    from observer_assist.hud_export import full_export
    from stat_manager.stat_manager_ui import StatManagerWindow
    from test_hud_import import tournament
    window = StatManagerWindow(tmp_path/'settings.json', start_workers=False)
    try:
        store = window.history_store
        store.record_match({'matchId':'987654321','final':True,'winningSide':2,'durationSeconds':100,
                            'teams':[{'side':2,'players':[{'name':'Ada','accountId':42,'kills':3}]}]})
        window.open_section('database',tab='records')
        panel = window.database_panel
        panel.query.setText('987654321')
        panel.table.setCurrentIndex(panel.table.model().index(0,0))
        dialog = DatabaseEditDialog(panel,'matches',panel.selected_record(),window.t,panel.apply_edit)
        dialog.fields['duration_seconds'].setText('150')
        dialog.save()
        assert store.matches()[0]['duration_seconds'] == 150
        backup = panel.last_backup
        assert backup.is_file()
        with sqlite3.connect(backup) as db:
            assert db.execute('SELECT duration_seconds FROM matches WHERE match_id=?',
                              ('987654321',)).fetchone()[0] == 100
        assert 'history-backups' in panel.notice.text()

        source = tournament()
        document = full_export(None,tournaments=[source])
        window.sync_gold(window.import_sync_gold(document))
        panel.query.setText('123')
        panel.table.setCurrentIndex(panel.table.model().index(0,0))
        assert panel.selected_record()['match_id'] == '123'
        assert panel.delete_button.text() == 'Удалить локально…'
        assert panel.edit_button.isEnabled()
        assert panel.selected_record()['localCorrection']
        assert 'Изменения только в DSM' in panel.selection_note.text()
        correction = DatabaseEditDialog(panel, 'matches', panel.selected_record(), window.t, panel.apply_edit)
        correction.fields['duration_seconds'].setText('750')
        correction.save()
        assert panel.selected_record()['corrected']
        assert next(row for row in store.matches() if row['match_id']=='123')['duration_seconds'] == 750
        assert store.hud_tournament_data()[0] == source
        monkeypatch.setattr(panel,'_confirm_delete',lambda *_: True)
        panel.delete_selected()
        assert {row['match_id'] for row in store.matches()} == {'987654321'}
        assert panel.table.model().rowCount() == 0
        panel.status_filter.setCurrentIndex(panel.status_filter.findData('deleted'))
        panel.table.setCurrentIndex(panel.table.model().index(0,0))
        assert panel.selected_record()['hidden']
        assert panel.delete_button.text() == 'Восстановить в статистике…'
        assert store.hud_tournament_data()[0] == source
        assert panel.last_backup.is_file()

        # The local Gold hide does not change canonical source data. A
        # separate operator-edited match must be explicitly skipped at import.
        from copy import deepcopy
        with_local = deepcopy(source)
        with_local['matches'].append({**deepcopy(source['matches'][0]),'id':'987654321'})
        report = window.import_sync_gold(full_export(None,tournaments=[with_local]))
        window.sync_gold(report)
        assert not window.gold_sync_notice.isVisible()
        assert 'локально пропущено: 2' in window.gold_sync_report.text()
        assert {row['match_id'] for row in store.matches()} == {'987654321'}
        window.gold_import_panel.report = report[0]
        window.gold_import_panel.render()
        assert 'пропущено матчей: 2' in window.gold_import_panel.skipped_local.text()

        panel.delete_selected()
        assert '123' in {row['match_id'] for row in store.matches()}
        assert next(row for row in store.matches() if row['match_id']=='123')['duration_seconds'] == 750
        panel.status_filter.setCurrentIndex(panel.status_filter.findData('active'))
        panel.table.setCurrentIndex(panel.table.model().index(0,0))
        assert panel.selected_record()['corrected']
        assert panel.delete_button.text() == 'Удалить локально…'
    finally:
        window.close()


def test_gold_player_removal_confirmation_names_only_selected_player(panel, monkeypatch):
    from PySide6.QtWidgets import QMessageBox
    widget, store = panel
    row = {**store.rows['players'][0], 'localCorrection':True, 'deleteMode':'hide'}
    captured = []
    def refuse(box):
        captured.append((box.windowTitle(),box.text(),box.informativeText()))
        return QMessageBox.StandardButton.No
    monkeypatch.setattr(QMessageBox,'exec',refuse)
    assert not widget._confirm_delete('players',row)
    title,text,detail = captured[0]
    assert title == 'Удалить запись?'
    assert 'Ada' in text
    assert 'только в выбранном матче' in detail
    assert 'Исходные данные HUD Gold сохранятся.' in detail


def test_real_gold_tournament_clear_delete_restore_actions(tmp_path, app, monkeypatch):
    from observer_assist.hud_export import full_export
    from stat_manager.history import HistoryStore
    from stat_manager.hud_import import apply_hud_import
    from test_hud_import import tournament
    store = HistoryStore(tmp_path/'history.sqlite')
    widget = DatabasePanel(store, tr)
    try:
        source = tournament()
        assert apply_hud_import(store, full_export(None,tournaments=[source]))['applied']
        store.edit_match('123',duration_seconds=750,confirmed=True)
        widget.kind.setCurrentIndex(widget.kind.findData('tournaments'))
        widget.refresh()
        widget.table.setCurrentIndex(widget.table.model().index(0,0))
        assert not widget.edit_button.isEnabled()
        assert widget.clear_button.isEnabled()
        assert widget.delete_button.isEnabled()
        assert widget.delete_button.text() == 'Удалить локально…'
        monkeypatch.setattr(widget,'_confirm_clear',lambda *_: False)
        widget.clear_selected_tournament()
        assert store.matches()
        monkeypatch.setattr(widget,'_confirm_clear',lambda *_: True)
        widget.clear_selected_tournament()
        assert not store.matches()
        assert not widget.clear_button.isEnabled()
        assert widget.last_backup.is_file()
        # Additional destructive action needs an independent confirmation.
        monkeypatch.setattr(widget,'_confirm_delete',lambda *_: False)
        widget.delete_selected()
        assert store.tournaments()
        monkeypatch.setattr(widget,'_confirm_delete',lambda *_: True)
        widget.delete_selected()
        assert not store.tournaments()
        assert widget.table.model().rowCount() == 0
        widget.status_filter.setCurrentIndex(widget.status_filter.findData('deleted'))
        widget.table.setCurrentIndex(widget.table.model().index(0,0))
        assert widget.selected_record()['restorable']
        assert widget.delete_button.text() == 'Восстановить в статистике…'
        widget.delete_selected()
        assert store.tournaments() and not store.matches()
        widget.kind.setCurrentIndex(widget.kind.findData('matches'))
        widget.status_filter.setCurrentIndex(widget.status_filter.findData('deleted'))
        widget.table.setCurrentIndex(widget.table.model().index(0,0))
        assert widget.selected_record()['restorable']
        widget.delete_selected()
        assert store.matches()[0]['duration_seconds'] == 750
        widget.status_filter.setCurrentIndex(widget.status_filter.findData('active'))
        widget.table.setCurrentIndex(widget.table.model().index(0,0))
        assert widget.delete_button.text() == 'Удалить локально…'
        widget.delete_selected()
        assert not store.matches()
        assert store.hud_tournament_data()[0] == source
    finally:
        widget.close()
        store.close()


def test_match_list_defaults_to_active_and_distinguishes_checkpoints_and_final(tmp_path, app, monkeypatch):
    from stat_manager.history import HistoryStore
    store = HistoryStore(tmp_path/'history.sqlite')
    widget = DatabasePanel(store,tr)
    try:
        store.record_match({'matchId':'101','final':False,'gameClock':'10:00',
                            'teams':[{'side':2,'players':[{'name':'Ada','accountId':1,'kills':3}]}]})
        store.record_match({'matchId':'102','final':True,'winningSide':2,'gameClock':'20:00',
                            'teams':[{'side':2,'players':[{'name':'Ben','accountId':2,'kills':7}]}]})
        widget.refresh()
        assert widget.kind.currentData() == 'matches'
        assert widget.status_filter.currentData() == 'active'
        assert widget.table.model().rowCount() == 2
        widget.status_filter.setCurrentIndex(widget.status_filter.findData('intermediate'))
        assert widget.table.model().rowCount() == 1
        widget.table.setCurrentIndex(widget.table.model().index(0,0))
        assert widget.selected_record()['match_id'] == '101'
        assert widget.table.model().index(0,1).data() == 'Промежуточный'
        assert not widget.edit_button.isEnabled()
        assert widget.delete_button.isEnabled()
        assert widget.players_button.isEnabled()
        widget.players_button.click()
        assert widget.kind.currentData() == 'players'
        assert {p['match_id'] for p in widget.records} == {'101'}
        widget.kind.setCurrentIndex(widget.kind.findData('matches'))
        widget.query.clear()
        widget.status_filter.setCurrentIndex(widget.status_filter.findData('final'))
        assert widget.table.model().rowCount() == 1
        assert widget.table.model().index(0,1).data() == 'Финальный'
        widget.table.setCurrentIndex(widget.table.model().index(0,0))
        assert widget.selected_record()['match_id'] == '102'
        assert widget.edit_button.isEnabled() and widget.delete_button.isEnabled()
        assert widget.delete_button.text() == 'Удалить локально…'
        monkeypatch.setattr(widget, '_confirm_delete', lambda *_: True)
        widget.delete_selected()
        assert widget.table.model().rowCount() == 0
        widget.status_filter.setCurrentIndex(widget.status_filter.findData('deleted'))
        widget.table.setCurrentIndex(widget.table.model().index(0,0))
        assert widget.selected_record()['match_id'] == '102'
        assert widget.delete_button.text() == 'Восстановить в статистике…'
        widget.delete_selected()
        assert store.matches()[0]['match_id'] == '102'
    finally:
        widget.close()
        store.close()


def test_database_blocks_only_exact_current_live_match_even_legacy_final(panel):
    widget, store = panel
    widget.current_live_match = lambda: {'matchId':'10'}
    widget.refresh()
    widget.status_filter.setCurrentIndex(widget.status_filter.findData('intermediate'))
    assert widget.table.model().rowCount() == 1
    assert widget.selected_record()['match_id'] == '10'
    assert widget.table.model().index(0,1).data() == 'Идёт матч'
    assert widget.table.model().index(0,2).data() == '—'
    assert not widget.edit_button.isEnabled()
    with pytest.raises(ValueError):
        widget.apply_edit('matches',widget.selected_record(),{'winning_side':3})
    assert not store.calls
    widget.current_live_match = lambda: {'matchId':'11'}
    widget.status_filter.setCurrentIndex(widget.status_filter.findData('final'))
    widget.query.setText('10 Cup')
    widget.table.setCurrentIndex(widget.table.model().index(0,0))
    assert widget.edit_button.isEnabled()
    widget.apply_edit('matches',widget.selected_record(),{'winning_side':3})
    assert store.calls[-1][0:2] == ('edit_match','10')


def test_terminal_history_only_event_refreshes_visible_records_without_next_frame(tmp_path, app):
    from stat_manager.stat_manager_ui import StatManagerWindow
    window=StatManagerWindow(tmp_path/'settings.json',start_workers=False)
    try:
        store=window.history_store
        first={'matchId':'456','final':False,'gameClock':'10:00','teams':[
            {'side':2,'players':[{'name':'P','heroId':1,'kills':3}]}]}
        store.record_match(first,observed_at=1)
        window.open_section('database',tab='records')
        panel=window.database_panel
        panel.query.setText('456')
        panel.table.setCurrentIndex(panel.table.model().index(0,0))
        assert panel.selected_record()['match_id']=='456'
        assert panel.table.model().index(0,1).data()=='Промежуточный'
        # No match/players event after archive ingestion: history event is
        # independently sufficient and terminal state bypasses throttle.
        store.record_match({**first,'final':True,'matchEnded':True,'finalEvidence':'native-visible-match-end',
                            'winningSide':2,'gameClock':'11:00'},observed_at=2)
        from time import monotonic
        window._history_refresh_at=monotonic()
        window.events.put((window.generation,'history','final'))
        window.refresh()
        assert panel.selected_record()['match_id']=='456'
        assert panel.query.text()=='456'
        assert panel.table.model().index(0,1).data()=='Финальный'
        assert panel.edit_button.isEnabled()
    finally:
        window.close()


def test_auto_hud_context_keeps_manual_intake_tournament_available(tmp_path, app):
    from stat_manager.stat_manager_ui import StatManagerWindow
    window=StatManagerWindow(tmp_path/'settings.json',start_workers=False)
    try:
        assert window.sync_enabled.isChecked()
        assert window._auto_hud_tournament()
        assert window.capture_tournament.isEnabled()
        window.sync_enabled.setChecked(False)
        assert window.capture_tournament.isEnabled()
        window.sync_enabled.setChecked(True)
        assert window.capture_tournament.isEnabled()
        window.source_kind.setCurrentIndex(window.source_kind.findData('source_tv'))
        assert window.capture_tournament.isEnabled()
    finally:
        window.close()


def test_sourcetv_live_status_recovers_after_stat_restart(tmp_path, app, monkeypatch):
    from observer_assist.match_stats import match_stats
    from stat_manager.source_tv import match_snapshot
    from stat_manager.history_capture import HistoryCapture
    import stat_manager.stat_manager_ui as ui

    def live(mid, seconds):
        record = {'gameSeconds': seconds, 'players': [
            {'team': side, 'name': f'Player {side}-{i}', 'accountId': side*100+i,
             'kills': i, 'objectiveDamage': seconds}
            for side in (2,3) for i in range(1,7)]}
        snapshot = match_snapshot(mid, record)
        return match_stats({**snapshot, 'kdaSource':'sourcetv', 'sampledAt':100000+seconds},
                           f'http://localhost/{mid}_0')

    class Worker:
        def is_alive(self):
            return True

    settings = tmp_path/'settings.json'
    first = live('152384529',243)
    assert first['status']=='live' and 'nativeMatchLive' not in first
    before = ui.StatManagerWindow(settings, start_workers=False)
    try:
        HistoryCapture(before.history_store,season='').observe('match',first)
        before.history_store.record_match(live('152384530',100))
    finally:
        before.close()

    now = [1000.]
    monkeypatch.setattr(ui,'monotonic',lambda:now[0])
    window = ui.StatManagerWindow(settings, start_workers=False)
    try:
        window.open_section('database',tab='records')
        panel = window.database_panel
        panel.query.setText('152384529')
        def status():
            model = panel.table.model()
            assert model.rowCount()==1
            return model.index(0,1).data()
        def feed(frame):
            now[0] += 1
            window.events.put((window.generation,'match',frame))
            window.refresh()
        assert status()=='Промежуточный'

        window.worker = Worker()
        # A resumed stream must mark the same durable row live, even when
        # the UI has not yet received another history-write notification.
        second = live('152384529',244)
        feed(second)
        assert status()=='Идёт матч'
        assert window._all_current_native_matches() is None
        assert panel._is_current_live({'match_id':'152384529'})
        assert not panel._is_current_live({'match_id':'152384530'})
        assert not panel.edit_button.isEnabled()
        capture = HistoryCapture(window.history_store,season='')
        capture.observe('match',second)
        rows = window.history_store.database_records('matches')
        assert len([r for r in rows if r['match_id']=='152384529'])==1
        assert not next(r for r in rows if r['match_id']=='152384529')['final']

        # No fresh frames: the visible table reverts without a DB write.
        now[0] += 6
        window.refresh()
        assert status()=='Промежуточный'
        feed(live('152384529',250))
        assert status()=='Идёт матч'

        # A live source for another match cannot keep this row live.
        feed(live('152384530',101))
        assert status()=='Промежуточный'
        panel.query.setText('152384530')
        assert status()=='Идёт матч'
        feed({**live('152384530',102),'status':'waiting','teams':[]})
        assert status()=='Промежуточный'
        feed(live('152384530',103))
        assert status()=='Идёт матч'
        feed({**live('152384530',104),'nativeMatchLive':False})
        assert status()=='Промежуточный'
        feed({**live('152384530',105),'final':True})
        assert status()=='Промежуточный'
        feed(live('152384530',106))
        assert status()=='Идёт матч'
        window.stop_event.set()
        now[0] += 1
        window.refresh()
        assert status()=='Промежуточный'
    finally:
        window.worker = None
        window.close()
