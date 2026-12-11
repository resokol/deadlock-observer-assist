"""Offscreen Stat Manager workflows."""

import csv
from io import StringIO
import json
import os
from pathlib import Path
from threading import Event

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import pytest
from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtWidgets import QApplication, QWidget

import stat_manager.stat_manager_ui as ui
from stat_manager.export_profiles import ExportProfile


@pytest.fixture(scope='module')
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def window(app, tmp_path):
    window = ui.StatManagerWindow(tmp_path / 'settings.json', start_workers=False)
    yield window
    window.close()


def feed(window, kind, data, *, generation=None):
    window.events.put((window.generation if generation is None else generation, kind, data))
    window.refresh()


def test_qt_shell_restores_legacy_settings(app, tmp_path):
    path = tmp_path / 'settings.json'
    path.write_text(json.dumps({'source_kind': 'SourceTV по Match ID', 'match_id': '1890',
                                'mode': 'CSV', 'theme': 'light', 'csv': 'D:/work.csv',
                                'player_columns': ['base:name']}), encoding='utf-8')
    window = ui.StatManagerWindow(path, start_workers=False)
    try:
        assert isinstance(window, QWidget)
        assert set(window.page_indexes) == {'connection','exports','database','analytics','settings'}
        assert window.source_kind.currentData() == 'source_tv'
        assert window.destination_mode.currentData() == 'csv'
        assert window.inputs['match_id'].text() == '1890'
        assert window.inputs['csv'].text() == 'D:/work.csv'
        assert window.active_profile.columns == ('base:name',)
    finally:
        window.close()


def test_preview_clipboard_and_file_use_the_active_profile(window, app, tmp_path):
    profile = ExportProfile('custom', 'Stream', ('base:name', 'global:prediction:/amber'),
                            'single_row', {'base:name': 'Nickname', 'global:prediction:/amber': 'Odds'})
    window.save_profile(profile)
    feed(window, 'prediction', {'amber': 0})
    feed(window, 'player_slots', ('1', [(2, 1, {'name': 'P, "é"'})]))
    path = tmp_path / 'broadcast.csv'
    window.save_csv(path)
    window.copy_csv()
    with path.open(encoding='utf-8', newline='') as file:
        rows = list(csv.reader(file))
    assert list(csv.reader(StringIO(app.clipboard().text(), newline=''))) == rows
    assert rows[0][:3] == ['Odds', 'amber_1_Nickname', 'amber_2_Nickname']
    assert rows[1][:3] == ['0', '', 'P, "é"']
    assert window.player_table.model().index(0, 2).data() == 'P, "é"'


def test_export_profile_can_be_renamed_reselected_and_removed(window):
    window.save_profile(ExportProfile('stream', 'Stream', ('base:name',)))
    window.rename_profile('stream', 'Main feed')
    assert window.profile_selector.currentData() == 'stream'
    assert window.profile_selector.currentText() == 'Main feed'
    window.set_active_profile('default')
    window.set_active_profile('stream')
    assert window.active_profile.name == 'Main feed'
    window.delete_profile('stream')
    assert window.active_profile.identifier == 'default'
    assert window.profile_selector.findData('stream') == -1


def test_incoming_query_filters_on_player_category_and_path(window):
    window.open_section('incoming')
    feed(window, 'match', {'matchId': '42', 'teams': [{'side': 2, 'players': [
        {'name': 'Slate', 'heroHealing': 0}, {'name': 'Ruby', 'heroHealing': 23}]}]})
    window.field_query.setText('heroHealing')
    window.field_source.setCurrentIndex(window.field_source.findData('match'))
    window.field_category.setCurrentIndex(window.field_category.findData('player'))
    window.field_player.setCurrentIndex(window.field_player.findData('Slate'))
    model = window.field_table.model()
    assert model.rowCount() == 1
    assert model.index(0, 2).data() == '0'
    window.reset_fields()
    assert model.rowCount() > 1


def test_history_filter_applies_to_table_and_exports(window, tmp_path):
    for match_id, start, hero, account, final in [('1', '2026-11-30T10:00:00', 8, 29, True),
                                                   ('2', '2026-11-29T10:00:00', 8, 29, True),
                                                   ('3', '2026-11-30T10:00:00', 9, 30, False)]:
        window.history_store.record_match({'matchId': match_id, 'startedAt': start, 'final': final,
                                           'winningSide': 2, 'teams': [{'side': 2, 'players': [
                                               {'name': 'Slate', 'heroId': hero, 'accountId': account}]}]},
                                          season='Winter')
    history = window.history_panel
    for field, value in [('start', '2026-11-30'), ('end', '2026-11-30'), ('season', 'Winter'),
                         ('account_id', '29'), ('hero_id', '8')]:
        history.filters[field].setText(value)
    history.refresh()
    path = tmp_path / 'history.json'
    history.save_export(path, 'json')
    data = json.loads(path.read_text(encoding='utf-8'))
    assert [item['match_id'] for item in data['matches']] == ['1']
    assert history.summary_table.model().rowCount() == 1
    assert data['summary'][0]['matches'] == 1
    history.filters['account_id'].clear()
    history.filters['hero_id'].clear()
    history.incomplete.setChecked(True)
    history.refresh()
    history.save_export(path, 'json')
    assert {item['match_id'] for item in json.loads(path.read_text())['matches']} == {'1', '3'}


def test_late_events_from_an_old_session_do_not_replace_current_data(window):
    feed(window, 'match', {'matchId': '1'})
    window.start()
    feed(window, 'match', {'matchId': '2'})
    feed(window, 'match', {'matchId': '1'}, generation=window.generation - 1)
    assert window.snapshots['match']['matchId'] == '2'


def test_close_waits_for_collector_to_finish(app, tmp_path, monkeypatch):
    started, shutdown, finish = Event(), Event(), Event()

    def collect(args, *, stop, observe):
        started.set()
        stop.wait(3)
        shutdown.set()
        finish.wait(3)

    monkeypatch.setattr(ui, 'run', collect)
    window = ui.StatManagerWindow(tmp_path / 'settings.json', start_workers=False)
    window.start_workers = True
    window.show()
    window.start()
    assert started.wait(1)
    try:
        assert not window.close()
        assert shutdown.wait(1)
        assert window.isVisible()
    finally:
        finish.set()
        window.worker.join(1)
        window.refresh()
        window.close()
    assert not window.isVisible()


def test_history_joins_confirmed_match_sources_and_rejects_unconfirmed_slots(tmp_path):
    from stat_manager.history import HistoryStore
    from stat_manager.history_capture import HistoryCapture

    store = HistoryStore(tmp_path / 'history.sqlite3')
    try:
        capture = HistoryCapture(store, season='Winter')
        capture.observe('match', {'matchId': '48', 'teams': [{'side': 2, 'players': [
            {'name': 'Slate', 'heroId': 3, 'kills': 0}, {'name': 'Ruby', 'heroId': 9}]}]})
        capture.observe('pov', {'panorama_roster': {'matchId': '48', 'teams': [
            {'side': 2, 'players': [{'name': 'Ruby', 'heroId': 9, 'accountId': '18'},
                                    {'name': 'Slate', 'heroId': 3, 'accountId': '19'}]}]}})
        capture.observe('panorama', {'teams': [{'side': 2, 'players': [
            {'name': 'Slate', 'heroId': 99, '_accountId': 77},
            {'name': 'Ruby', 'heroId': 9, '_accountId': 18},
            {'name': 'New', 'heroId': 10, '_accountId': 60}]}]})
        capture.observe('match', {'matchId': '48', 'final': True, 'winningSide': 2})
        match = store.matches()[0]
        assert match['season'] == 'Winter'
        assert [(item['name'], item['account_id']) for item in match['players']] == [
            ('Slate', '19'), ('Ruby', '18')]
        assert match['players'][0]['kills'] == 0
    finally:
        store.close()


def test_column_editor_search_add_order_and_alias(app):
    from stat_manager.qt_widgets import ColumnDialog

    dialog = ColumnDialog(None, ExportProfile('stream', 'Stream', ('base:name',)), {
        'player:heroes:/history/soulsPerMinute': '',
        'global:prediction:/amber': '',
    }, lambda text: text)
    dialog.query.setText('soulsPerMinute')
    dialog.category.setCurrentIndex(dialog.category.findData('global'))
    assert dialog.available.count() == 0
    dialog.category.setCurrentIndex(dialog.category.findData('player'))
    assert dialog.available.count() == 1
    dialog.add_column()
    dialog.edit_alias('Souls/min')
    dialog.move_column(-1)
    dialog.accept_profile()
    assert dialog.result_profile.columns == ('player:heroes:/history/soulsPerMinute', 'base:name')
    assert dialog.result_profile.aliases == {'player:heroes:/history/soulsPerMinute': 'Souls/min'}
    dialog.deleteLater()
    QCoreApplication.sendPostedEvents(dialog, QEvent.Type.DeferredDelete)


def test_lan_serves_raw_default_and_active_profile_without_restarting(window, app, monkeypatch):
    from urllib.error import HTTPError
    from urllib.request import urlopen

    from PySide6.QtTest import QTest

    real_start = ui.start_export
    monkeypatch.setattr(ui, 'start_export', lambda *args, **kwargs: real_start(*args, port=0, **kwargs))
    window.save_profile(ExportProfile('stream', 'Stream', ('base:name',), aliases={'base:name': 'Player'}))
    feed(window, 'player_slots', ('7', [(2, 0, {'name': 'Slate'})]))
    window.toggle_export()
    for _ in range(80):
        if window.export is not None:
            break
        QTest.qWait(15)
        app.processEvents()
    assert window.export is not None, window.lan_notice.text()
    links = {key: field.text() for key, field in window.lan_links.items()}
    with urlopen(links['raw'], timeout=2) as response:
        assert json.load(response)['table'] == [['Player'], ['Slate']]
    window.lan_copy['players'].click()
    assert app.clipboard().text() == links['players']
    with urlopen(app.clipboard().text(), timeout=2) as response:
        assert json.load(response)[0]['Ник'] == 'Slate'
    with urlopen(links['json'], timeout=2) as response:
        assert json.load(response) == [{'Player': 'Slate'}]
    with urlopen(links['csv'], timeout=2) as response:
        assert response.read() == b'Player\r\nSlate\r\n'
    with pytest.raises(HTTPError) as rejected:
        urlopen(links['csv'].split('?')[0], timeout=2)
    assert rejected.value.code == 403
    window.rename_profile('stream', 'Main')
    window.save_profile(ExportProfile('stream', 'Main', ('base:name',), aliases={'base:name': 'Nickname'}))
    with urlopen(links['json'], timeout=2) as response:
        assert json.load(response) == [{'Nickname': 'Slate'}]


def test_rio_template_matches_preview_file_and_clipboard(window, app, tmp_path):
    from stat_manager.stat_manager import BroadcastTemplate, MatchState

    template = Path(ui.__file__).with_name('RIODEADLOCK2 - MVP.csv')
    window.destination_mode.setCurrentIndex(window.destination_mode.findData('csv'))
    window.inputs['template'].setText(str(template))
    window.start()
    state = MatchState()
    state.update({'matchId': '43', 'teams': [{'side': 2, 'players': [
        {'name': 'Slate', 'hero': 'Dynamo', 'kills': 0, 'deaths': 1, 'assists': 2}]}]})
    rendered = BroadcastTemplate(template, 3).render(state)
    feed(window, 'player_slots', ('43', state.player_slots()))
    feed(window, 'table', rendered)
    output = tmp_path / 'template.csv'
    window.save_csv(output)
    window.copy_csv()
    assert window.player_table.model().headerData(0, ui.Qt.Orientation.Horizontal) == 'HIDDEN KING'
    with output.open(encoding='utf-8', newline='') as file:
        assert list(csv.reader(file)) == rendered
    assert list(csv.reader(StringIO(app.clipboard().text(), newline=''))) == rendered


def test_language_switch_preserves_user_data_and_export_headers(window):
    window.save_profile(ExportProfile('stream', 'История', ('base:name',), 'single_row'))
    window.source_kind.setCurrentIndex(window.source_kind.findData('source_tv'))
    window.inputs['match_id'].setText('43299')
    window.inputs['source'].setText('http://127.0.0.1:53557/custom?token=test')
    window.set_theme('light')
    feed(window, 'player_slots', ('7', [(2, 0, {'name': 'Источник'})]))
    window.source_error('Источник матча недоступен (нет ответа). '
                        'Включите LAN-доступ в HUD Manager и скопируйте URL JSON матча.')
    assert window.preview[0][0] == 'amber_1_Ник'
    window.language.set_language('en')
    assert window.section_buttons.button(window.page_indexes['database']).text() == 'Database'
    assert window.database_tabs.tabText(window.database_tab_indexes['history']) == 'History'
    assert window.export_tool_selector.itemText(window.export_tool_selector.findData('manual')) == 'Manual JSON'
    assert window.manual_panel.preset_selector.itemText(1) == 'All overlays (Alt+1–7)'
    assert window.export_tabs.tabText(0) == 'Data'
    assert window.source_kind.currentData() == 'source_tv'
    assert window.layout_selector.currentData() == 'single_row'
    assert window.layout_selector.currentText() == 'One row per match'
    assert window.profile_selector.currentText() == 'История'
    assert window.inputs['match_id'].text() == '43299'
    assert window.inputs['source'].text() == 'http://127.0.0.1:53557/custom?token=test'
    assert window.theme == 'light'
    assert window.preview[0][0] == 'amber_1_Ник'
    assert window.player_table.model().index(0, 0).data() == 'Источник'
    assert window.connection_notice.text() == (
        'Match source unavailable (no response). Enable LAN access in HUD Manager and copy the match JSON URL.')
    window.language.set_language('ru')
    assert window.section_buttons.button(window.page_indexes['database']).text() == 'База данных'
    assert window.database_tabs.tabText(window.database_tab_indexes['history']) == 'История'


def test_running_collection_writes_active_profile_and_records_local_history(window, app, tmp_path, monkeypatch):
    from PySide6.QtTest import QTest

    from stat_manager import stat_manager

    monkeypatch.setattr(stat_manager, 'match_events', lambda *_: None)

    def poll(url, receive, *_args, **_kwargs):
        if '/api/v1/stats?' in url:
            receive({'matchId': '88', 'final': True, 'winningSide': 2, 'teams': [
                {'side': 2, 'players': [{'name': 'Slate', 'accountId': 66, 'heroId': 8}]}]})

    monkeypatch.setattr(stat_manager, 'poll_endpoint', poll)
    window.destination_mode.setCurrentIndex(window.destination_mode.findData('csv'))
    window.inputs['source'].setText('http://127.0.0.1:53557/api/v1/stats?token=test')
    path = tmp_path / 'run.csv'
    window.inputs['csv'].setText(str(path))
    window.inputs['season'].setText('Winter')
    window.save_profile(ExportProfile('stream', 'Stream', ('base:name',), aliases={'base:name': 'Player'}))
    window.start_workers = True
    window.start()
    try:
        for _ in range(100):
            if path.exists() and path.read_bytes() == b'Player\r\nSlate\r\n':
                break
            QTest.qWait(15)
            app.processEvents()
        assert path.read_bytes() == b'Player\r\nSlate\r\n'
        window.save_profile(ExportProfile('stream', 'Stream', ('base:name',), aliases={'base:name': 'Nickname'}))
        for _ in range(100):
            if path.read_bytes() == b'Nickname\r\nSlate\r\n':
                break
            QTest.qWait(15)
            app.processEvents()
        assert path.read_bytes() == b'Nickname\r\nSlate\r\n'
        window.copy_csv()
        assert app.clipboard().text().encode() == path.read_bytes()
        results = window.history_store.summary(season='Winter', account_id=66)
        assert [(row['name'], row['wins']) for row in results] == [('Slate', 1)]
    finally:
        window.stop()
        if window.worker is not None:
            window.worker.join(timeout=3)
        window.refresh()


def test_operator_result_updates_final_history_and_can_be_cleared(window):
    window.history_store.record_match({'matchId': '38', 'teams': [{'side': 2, 'players': [
        {'name': 'Slate', 'heroId': 8, 'accountId': 66}]}]})
    history = window.history_panel
    history.refresh()
    assert history.summary_table.model().rowCount() == 0
    assert history.apply_result('38', 'amber')
    assert history.summary_table.model().rowCount() == 1
    result = history.matches[0]
    assert result['winning_side'] == 2
    assert result['result_source'] == 'operator'
    assert history.summaries[0]['wins'] == 1
    assert history.apply_result('38', 'incomplete')
    assert history.summary_table.model().rowCount() == 0
    history.incomplete.setChecked(True)
    assert history.match_table.model().rowCount() == 1
    assert history.matches[0]['final'] == 0


def test_stop_blanks_live_prediction_in_preview_and_lan_before_late_frames(window, app, monkeypatch):
    from urllib.request import urlopen

    from PySide6.QtTest import QTest

    real_start = ui.start_export
    monkeypatch.setattr(ui, 'start_export', lambda *args, **kwargs: real_start(*args, port=0, **kwargs))
    window.save_profile(ExportProfile('estimate', 'Estimate', ('global:prediction:/amber',),
                                      aliases={'global:prediction:/amber': 'Amber'}))
    ready = {'status': 'ready', 'method': 'upstream', 'amber': 70.0, 'sapphire': 30.0}
    feed(window, 'prediction', ready)
    window.toggle_export()
    for _ in range(80):
        if window.export is not None:
            break
        QTest.qWait(15)
        app.processEvents()
    assert window.export is not None, window.lan_notice.text()
    with urlopen(window.lan_links['json'].text(), timeout=2) as response:
        assert json.load(response) == [{'Amber': 70.0}]

    window.events.put((window.generation, 'prediction', {**ready, 'amber': 80.0, 'sapphire': 20.0}))
    window.stop()
    assert window.player_table.model().index(0, 0).data() == ''
    assert window.prediction_label.text() == window.t('Оценка победы недоступна')
    window.refresh()
    with urlopen(window.lan_links['raw'].text(), timeout=2) as response:
        assert json.load(response)['sources']['prediction']['status'] == 'unavailable'
    with urlopen(window.lan_links['json'].text(), timeout=2) as response:
        assert json.load(response) == [{'Amber': ''}]
    with urlopen(window.lan_links['csv'].text(), timeout=2) as response:
        assert list(csv.reader(StringIO(response.read().decode(), newline=''))) == [['Amber'], ['']]


@pytest.mark.parametrize('final', [False, True])
def test_unexpected_collector_exit_clears_live_prediction_and_keeps_a_final_result(window, monkeypatch, final):
    observed, abort = Event(), Event()
    prediction = ({'status': 'final', 'method': 'result', 'amber': 0.0, 'sapphire': 100.0} if final else
                  {'status': 'ready', 'method': 'upstream', 'amber': 70.0, 'sapphire': 30.0})

    def collect(args, *, stop, observe):
        observe('prediction', prediction)
        observed.set()
        abort.wait(timeout=3)
        raise RuntimeError('source terminated')

    monkeypatch.setattr(ui, 'run', collect)
    window.save_profile(ExportProfile('estimate', 'Estimate', ('global:prediction:/amber',),
                                      aliases={'global:prediction:/amber': 'Amber'}))
    window.start_workers = True
    window.start()
    try:
        assert observed.wait(timeout=1)
        window.refresh()
        assert window.preview[1] == ((prediction['amber'],),)
        abort.set()
        window.worker.join(timeout=2)
        window.refresh()
        assert window.worker is None
        value, status = (0.0, 'final') if final else ('', 'unavailable')
        assert window.published.data()['sources']['prediction']['status'] == status
        assert window.published.profiles['estimate'] == (('Amber',), ((value,),))
        if final:
            window.stop()
            assert window.published.data()['sources']['prediction'] == prediction
    finally:
        abort.set()


def test_initial_interface_discovery_restores_saved_adapter_and_refresh_keeps_selection(app, tmp_path):
    path = tmp_path / 'settings.json'
    path.write_text(json.dumps({'export_address': '192.168.1.101/24'}), encoding='utf-8')
    window = ui.StatManagerWindow(path, start_workers=False)
    choices = ui.interface_options([('Ethernet', '192.168.1.100', 24), ('Wi-Fi', '192.168.1.101', 24)])
    try:
        feed(window, 'interfaces', (choices, ''))
        assert window.network_selector.currentData() == '192.168.1.101/24'
        window.network_selector.setCurrentIndex(window.network_selector.findData('192.168.1.100/24'))
        feed(window, 'interfaces', (choices, ''))
        assert window.network_selector.currentData() == '192.168.1.100/24'
    finally:
        window.close()


def test_incoming_explains_hero_history_status_and_retranslates(window):
    window.open_section('incoming')
    assert 'ещё не получена' in window.hero_history_hint.text()
    feed(window, 'heroes', {'historyStatus': 'disabled'})
    assert 'Включите «История игроков через Deadlock API»' in window.hero_history_hint.text()
    feed(window, 'heroes', {'historyStatus': 'loading'})
    assert 'загружает историю героев' in window.hero_history_hint.text()
    window.language.set_language('en')
    assert window.hero_history_hint.text() == 'HUD Manager is fetching hero history from the Deadlock API…'
    feed(window, 'heroes', {'historyStatus': 'ready'})
    assert window.hero_history_hint.text() == 'Hero history received. Blank fields mean the API did not supply those metrics.'


def test_tournaments_switch_between_player_totals_and_a_pair(window):
    from test_stat_tournaments import frame as tournament_frame

    store = window.history_store
    event = store.save_tournament('December')
    x = store.save_team(event, 'X', ['100'])
    y = store.save_team(event, 'Y', ['200'])
    store.save_team(event, 'Z', ['300'])
    store.record_match(tournament_frame('101', 100, 200), tournament_id=event)
    store.record_match(tournament_frame('102', 100, 300), tournament_id=event)
    store.record_match(tournament_frame('103', 100, 200))
    window.refresh_tournaments()
    panel = window.history_panel
    panel.tournament_filter.setCurrentIndex(panel.tournament_filter.findData(event))
    assert {p['account_id'] for p in panel.summaries} == {'100', '200', '300'}
    panel.team_filter.setCurrentIndex(panel.team_filter.findData(x))
    panel.opponent_filter.setCurrentIndex(panel.opponent_filter.findData(y))
    assert [row['match_id'] for row in panel.matches] == ['101']
    assert panel.team_table.model().rowCount() == 2
    window.sync_enabled.setChecked(False)  # explicit local/manual fallback
    window.capture_tournament.setCurrentIndex(window.capture_tournament.findData(event))
    assert window.tournament_context == event
    assert 'December' in window.tournament_indicator.text()


def test_live_filters_keep_popup_open_and_preserve_choice_when_frames_arrive(window, app):
    from PySide6.QtTest import QTest

    window.show()
    window.open_section('incoming')
    feed(window, 'match', {'matchId': '42', 'teams': [{'side': 2, 'players': [
        {'name': 'Slate', 'kills': 1}, {'name': 'Ruby', 'kills': 2}]}]})
    combo = window.field_player
    combo.showPopup()
    QTest.qWait(20)
    assert combo.view().isVisible()
    resets = []
    combo.model().rowsRemoved.connect(lambda *_: resets.append(True))
    feed(window, 'match', {'matchId': '42', 'teams': [{'side': 2, 'players': [
        {'name': 'Slate', 'kills': 3}, {'name': 'Ruby', 'kills': 2}]}]})
    assert combo.view().isVisible(), 'unchanged choice list must not reset open popup'
    assert not resets
    # Even a new player must wait until the user has completed their selection.
    feed(window, 'match', {'matchId': '42', 'teams': [{'side': 2, 'players': [
        {'name': 'Slate', 'kills': 3}, {'name': 'Ruby', 'kills': 2}, {'name': 'Nova', 'kills': 0}]}]})
    assert combo.view().isVisible()
    assert combo.findData('Nova') == -1
    combo.setCurrentIndex(combo.findData('Slate'))
    combo.hidePopup()
    for _ in range(10):
        QTest.qWait(10)
        if combo.findData('Nova') >= 0:
            break
    assert combo.findData('Nova') >= 0
    assert combo.currentData() == 'Slate'


def test_manual_json_uses_same_lan_server_and_local_overlay_tables(window, app, tmp_path, monkeypatch):
    from urllib.request import urlopen
    from PySide6.QtTest import QTest
    from observer_assist.hud_export import OVERLAYS

    real_start = ui.start_export
    monkeypatch.setattr(ui, 'start_export', lambda *args, **kwargs: real_start(*args, port=0, **kwargs))
    frame = {name: {'matchId': '42', 'teams': [], 'panel': name} for name in OVERLAYS}
    feed(window, 'overlays', frame)
    window.open_section('manual_json')
    manual = window.manual_panel
    manual.preset_selector.setCurrentIndex(manual.preset_selector.findData('overview'))
    manual.load_data()
    assert json.loads(manual.editor.toPlainText()) == frame['overview']
    manual.format_selector.setCurrentIndex(manual.format_selector.findData('compact'))
    manual.publish_document()
    assert json.loads(window.manual_documents['overview']) == frame['overview']
    assert not manual.url.text()
    window.open_section('exports')
    window.open_export_tool('overlays')
    assert window.sections.currentIndex() == window.page_indexes['settings']
    assert window.overlay_tables.table.model().rowCount() == 7
    target = tmp_path / 'overlay.csv'
    assert window.overlay_tables.export_file(target)
    assert set(row['overlay'] for row in csv.DictReader(StringIO(target.read_text(encoding='utf-8-sig')))) == set(OVERLAYS)
    window.toggle_export()
    for _ in range(80):
        if window.export is not None:
            break
        QTest.qWait(15)
        app.processEvents()
    assert window.export is not None
    server = window.export
    window.open_section('manual_json')
    link = manual.url.text()
    assert link == server.manual_url('overview')
    manual.copy_button.click()
    assert app.clipboard().text() == link
    from urllib.error import HTTPError
    with pytest.raises(HTTPError) as rejected:
        urlopen(link.split('?')[0], timeout=2)
    assert rejected.value.code == 403
    with urlopen(app.clipboard().text(), timeout=2) as response:
        assert response.read() == window.manual_documents['overview']
    manual.editor.setPlainText('{"changed":true}')
    manual.publish_document()
    with urlopen(link, timeout=2) as response:
        assert response.read() == b'{"changed":true}'
    assert window.export is server
    manual.editor.setPlainText('{')
    manual.publish_document()
    with urlopen(link, timeout=2) as response:
        assert response.read() == b'{"changed":true}'
    window.toggle_export()
    assert not manual.url.text()


def test_saved_dsm_export_urls_require_no_separate_code_and_only_explicit_update_rotates(app, tmp_path, monkeypatch):
    from urllib.parse import urlsplit, parse_qs
    from urllib.error import HTTPError
    from urllib.request import urlopen
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QMessageBox

    path = tmp_path / 'settings.json'
    old_token = 'persist-export-test'
    path.write_text(json.dumps({'export_token': old_token}), encoding='utf-8')
    window = ui.StatManagerWindow(path, start_workers=False)
    real_start = ui.start_export
    monkeypatch.setattr(ui, 'start_export', lambda *args, **kwargs: real_start(*args, port=0, **kwargs))

    def activate():
        window.toggle_export()
        for _ in range(80):
            if window.export is not None:
                break
            QTest.qWait(15)
            app.processEvents()
        assert window.export is not None
        return window.lan_links['players'].text()

    try:
        window.resize(710, 700)
        window.show()
        window.open_section('exports')
        window.open_export_tool('compatibility')
        app.processEvents()
        assert not hasattr(window, 'export_token_field') and not hasattr(window, 'export_token_copy')
        assert window.settings.value('export_token') == old_token
        assert window.export_links_update.isVisible()
        assert all(field.isVisible() and field.width() >= 120 for field in window.lan_links.values())
        # Full-width rows remain usable on a narrow operator display.
        viewport = window.sections.currentWidget()
        for control in (*window.lan_links.values(), *window.lan_copy.values(), window.export_links_update):
            left = control.mapTo(viewport, control.rect().topLeft()).x()
            assert 0 <= left and left + control.width() <= viewport.width()
        assert all(not button.isEnabled() for button in window.lan_copy.values())
        assert old_token not in window.lan_notice.text()
        first = activate()
        assert parse_qs(urlsplit(first).query)['token'] == [old_token]
        assert not window.export_links_update.isEnabled()
        window.lan_copy['players'].click()
        assert app.clipboard().text() == first
        assert old_token not in window.lan_notice.text()
        with urlopen(app.clipboard().text(), timeout=2) as response:
            assert response.status == 200
        with pytest.raises(HTTPError) as rejected:
            urlopen(first.split('?')[0], timeout=2)
        assert rejected.value.code == 403
        window.toggle_export()
        assert all(not field.text() for field in window.lan_links.values())
        assert window.settings.value('export_token') == old_token
        monkeypatch.setattr(QMessageBox, 'question', lambda *a, **kw: QMessageBox.StandardButton.No)
        window.export_links_update.click()
        assert window.settings.value('export_token') == old_token
        monkeypatch.setattr(QMessageBox, 'question', lambda *a, **kw: QMessageBox.StandardButton.Yes)
        window.export_links_update.click()
        new_key = window.settings.value('export_token')
        assert new_key != old_token and len(new_key) >= 24
        second = activate()
        assert parse_qs(urlsplit(second).query)['token'] == [new_key]
        with pytest.raises(HTTPError) as rejected:
            urlopen(second.replace(new_key, old_token), timeout=2)
        assert rejected.value.code == 403
        with urlopen(second, timeout=2) as response:
            assert response.status == 200
    finally:
        window.close()

    restored = ui.StatManagerWindow(path, start_workers=False)
    try:
        assert restored.settings.value('export_token') == new_key
    finally:
        restored.close()


def test_manual_block_source_includes_published_tables_and_local_history(window):
    window.history_store.record_match({'matchId':'42', 'gameClock':'10:00', 'final':True,
        'winningSide':2, 'teams':[{'side':2,'players':[{'name':'Ada','accountId':11,'kills':4}]},
                                {'side':3,'players':[{'name':'Ben','accountId':12,'kills':2}]}]})
    blocks = window.manual_panel.source()
    assert 'sources' in blocks and 'table' in blocks
    assert 'players' in blocks['broadcast_tables'] and 'profiles' in blocks['broadcast_tables']
    assert blocks['local_history']['matches'][0]['match_id'] == '42'
    assert any(row['name'] == 'Ada' for row in blocks['local_history']['players'])
    assert 'token' not in blocks and 'export_token' not in blocks


def test_unified_tournament_links_are_selectable_and_report_copy_failure(window, app, monkeypatch):
    from urllib.request import urlopen
    from PySide6.QtTest import QTest
    from test_stat_tournaments import frame
    real_start = ui.start_export
    monkeypatch.setattr(ui,'start_export',lambda *args,**kwargs:real_start(*args,port=0,**kwargs))
    event=window.history_store.save_tournament('Cup')
    window.history_store.save_team(event,'X',['100'])
    window.history_store.save_team(event,'Y',['200'])
    window.history_store.record_match(frame('12',100,200),tournament_id=event)
    window.refresh_tournaments()
    window.broadcast_tournament.setCurrentIndex(window.broadcast_tournament.findData(event))
    window.select_broadcast_mode('tournament')
    assert not window.broadcast_copy['json'].isEnabled()
    window.toggle_export()
    for _ in range(80):
        if window.export is not None:
            break
        QTest.qWait(15)
    assert window.export is not None
    for fmt in ('json','csv'):
        field=window.broadcast_links[fmt]
        assert field.isReadOnly() and field.text().endswith(window.export.profile_url(f'report-{event}-matches-all',fmt))
        window.broadcast_copy[fmt].click()
        assert app.clipboard().text()==field.text()
        with urlopen(field.text(),timeout=2) as response:
            assert response.status==200
    monkeypatch.setattr(ui,'copy_text',lambda *args:False)
    window.broadcast_copy['json'].click()
    assert 'Не удалось скопировать' in window.status_message[0]
    assert window.broadcast_links['json'].selectedText()==window.broadcast_links['json'].text()
    window.update_broadcast_links()
    assert window.broadcast_links['json'].hasSelectedText()
    window.toggle_export()
    assert not window.broadcast_links['json'].text()
    assert not window.broadcast_copy['json'].isEnabled()


def test_table_model_updates_only_changed_rows_without_reset(app):
    from stat_manager.qt_widgets import TableModel
    model=TableModel()
    model.replace(('A','K'), [('x',1),('y',2)])
    resets=[];changed=[]
    model.modelReset.connect(lambda:resets.append(True))
    model.dataChanged.connect(lambda first,last,roles: changed.append((first.row(),last.row())))
    model.replace(('A','K'), [('x',1),('y',3)])
    assert not resets and changed==[(1,1)]
    assert model.index(1,1).data()=='3'


def test_hidden_incoming_browser_does_not_expand_full_json_until_opened(window, monkeypatch):
    original=ui.field_records
    calls=[]
    def measured(payload):
        calls.append(True)
        return original(payload)
    monkeypatch.setattr(ui,'field_records',measured)
    window.open_section('players')
    feed(window,'match',{'matchId':'42','teams':[{'side':2,'players':[{'name':'Full nick','kills':1}]}]})
    assert not calls
    window.open_section('incoming')
    assert calls and window.field_player.findData('Full nick')>=0


def test_permanent_final_json_csv_links_keep_identity_between_matches(window, monkeypatch):
    import json
    from urllib.request import urlopen
    from PySide6.QtTest import QTest
    from test_stat_tournaments import frame
    from stat_manager.history_capture import HistoryCapture
    real_start=ui.start_export
    monkeypatch.setattr(ui,'start_export',lambda *args,**kwargs:real_start(*args,port=0,**kwargs))
    window.select_broadcast_mode('match')
    assert window.broadcast_match.currentData()=='current'
    window.toggle_export()
    for _ in range(80):
        if window.export is not None: break
        QTest.qWait(15)
    assert window.export is not None
    link=window.broadcast_links['json'].text()
    csv_link=window.broadcast_links['csv'].text()
    assert 'match-current-final-players.json?' in link
    def data():
        with urlopen(link,timeout=2) as response:
            assert response.status==200
            return json.load(response)
    assert data()==[]
    capture=HistoryCapture(window.history_store,season='')
    capture.observe('match',{**frame('1',100,200),'sampledAt':1000})
    assert {r['match_id'] for r in data()}=={'1'}
    capture.observe('match',{**frame('2',300,400),'final':False,'gameClock':'00:05',
                             'nativeMatchLive':True,'matchEnded':False,'sampledAt':2000})
    window.refresh_broadcast_choices()
    assert window.broadcast_links['json'].text()==link and window.broadcast_links['csv'].text()==csv_link
    assert data()==[]
    capture.observe('match',{**frame('2',300,400),'sampledAt':3000})
    assert {r['match_id'] for r in data()}=={'2'}
    window.select_broadcast_mode('match-teams')
    assert 'match-current-final-teams.json?' in window.broadcast_links['json'].text()
    window.toggle_export()


def test_parallel_hud_and_final_queue_configuration_and_links(window):
    from test_parallel_stat_manager import frame, urls
    from stat_manager.multi_hud import MultiState
    window.inputs['source'].setText(urls(2)[0])
    window.additional_sources.setPlainText(urls(2)[1])
    window.final_ids_edit.setPlainText('101\n102')
    window.decoder_limit.setValue(7)
    window.start()
    assert window.parallel_active and len(window.multi_sources)==2
    assert window.settings.value('parallel_decoders')==7
    state=MultiState(urls(2),window.history_store)
    state.observe(1,frame(1),0);state.observe(2,frame(2),0);state.reconcile(0)
    state.select(1)
    feed(window,'multi_state',state.publication(0))
    assert window.match_id=='1'
    window.multi_selector.setCurrentIndex(window.multi_selector.findData(2))
    state.select(window.multi_selected_slot)
    feed(window,'multi_state',state.publication(0))
    assert window.match_id=='2'
    assert 'hud-1-live-players' in window.published.profiles
    window.refresh_broadcast_choices()
    window.select_broadcast_mode('match')
    window.broadcast_match.setCurrentIndex(window.broadcast_match.findData('hud-1'))
    assert window.tournament_broadcast_identifier()=='hud-1-final-players'
    window.broadcast_match.setCurrentIndex(window.broadcast_match.findData('id-101'))
    assert window.tournament_broadcast_identifier()=='id-101-final-players'
    window.source_kind.setCurrentIndex(window.source_kind.findData('final_ids'))
    assert window.source_stack.currentIndex()==2
    window.start()
    assert window.parallel_active and not window.multi_sources


def test_tournament_operator_queue_displays_all_ids_and_preserves_settings(window, app):
    window.show()
    window.source_kind.setCurrentIndex(window.source_kind.findData('final_ids'))
    window.season_input.setText('Qualification')
    ids=tuple(str(i) for i in range(101,114))
    window.final_ids_edit.setPlainText('\n'.join(ids))
    window.start()
    assert window.sections.currentIndex()==window.page_indexes['connection']
    feed(window,'final_queue',{'matches':[(i,'waiting') for i in ids],'decoders':0,'maximum':0})
    assert window.queue_table.rowCount()==13
    assert window.queue_table.item(12,0).text()=='113'
    assert window.queue_progress.value()==0
    assert window.add_match_ids('113, 114 115')
    assert window.queue_table.rowCount()==15 and window.queue_table.item(14,0).text()=='115'
    assert window.settings.value('final_match_ids').splitlines()[-2:]==['114','115']
    assert not window.add_match_ids('x')
    assert window.queue_table.rowCount()==15
    assert set(window.page_indexes)=={'connection','exports','database','analytics','settings'}
    assert not window._internal_player_panel.isVisible()
    assert hasattr(window.sections.currentWidget(),'viewport')
    window.open_section('incoming')
    assert window.sections.currentIndex()==window.page_indexes['settings']
    assert window.export_tool_selector.currentData()=='diagnostics'
    window.open_section('connection')
    window.resize(710,590);app.processEvents()
    for button in window.section_buttons.buttons():
        assert window.rail.rect().contains(button.geometry())


def test_selected_database_folder_persists_tournament_on_restart(app,tmp_path):
    from pathlib import Path
    settings=tmp_path/'original'/'settings.json'
    window=ui.StatManagerWindow(settings,start_workers=False)
    tournament=window.history_store.save_tournament('Cup Storage')
    target=tmp_path/'new database'
    window.database_storage.request(target)
    window.close()
    window=ui.StatManagerWindow(settings,start_workers=False)
    try:
        assert window.history_store.path==target/'history.sqlite3'
        assert next(t for t in window.history_store.tournaments() if t['id']==tournament)['name']=='Cup Storage'
        assert (settings.parent/'history.sqlite3').exists()
        assert settings.exists()
    finally:
        window.close()


def test_tournament_selector_available_before_collection_with_hud_sync(window,app):
    from PySide6.QtTest import QTest
    cup=window.history_store.save_tournament('EMD.ONE CUP 2026')
    window.refresh_tournaments()
    window.source_kind.setCurrentIndex(window.source_kind.findData('panorama'))
    window.inputs['source'].setText('http://127.0.0.1:53557/api/v1/stats')
    window.sync_enabled.setChecked(True)
    assert window._auto_hud_tournament()
    assert window.capture_tournament.isEnabled()
    window.show()
    window.open_settings('Турнир и этап')
    window.sections.currentWidget().ensureWidgetVisible(window.capture_tournament)
    app.processEvents()
    window.capture_tournament.showPopup()
    QTest.qWait(20)
    assert window.capture_tournament.view().isVisible()
    window.capture_tournament.hidePopup()
    window.capture_tournament.setCurrentIndex(window.capture_tournament.findData(cup))
    assert window.tournament_context==cup
    window.source_kind.setCurrentIndex(window.source_kind.findData('final_ids'))
    assert window.capture_tournament.isEnabled() and window.capture_tournament.currentData()==cup
    window.season_input.setText('Qualification')
    assert window.add_match_ids('148600507')
    assert window.history_store.match_intake_contexts(('148600507',))=={'148600507':(cup,'Qualification')}
    # Active parallel/final collection can add later rounds, while a single
    # source must stop before changing its local context.
    window.worker=object()
    window.parallel_active=True
    window._update_capture_mode()
    assert window.capture_tournament.isEnabled()
    window.parallel_active=False
    window._update_capture_mode()
    assert not window.capture_tournament.isEnabled()
    window.worker=None
    window._update_capture_mode()
    assert window.capture_tournament.isEnabled()


def test_copy_hud_history_link_pins_scope(window,monkeypatch):
    from PySide6.QtWidgets import QInputDialog
    from stat_manager.network_export import start_export,OverlayHistoryFeed,snapshot_payload
    from observer_assist.dsm_overlay_history import parse_lan_history_id,validate_lan_history_url,fetch_lan_history
    event=window.history_store.save_tournament('Cup LAN')
    window.refresh_tournaments()
    window.capture_tournament.setCurrentIndex(window.capture_tournament.findData(event))
    window.season_input.setText('Qualification')
    server=start_export('127.0.0.1/8','test-key',lambda:snapshot_payload({},[]),port=0,
                        overlay_history=OverlayHistoryFeed(lambda:window.history_store))
    window.export=server
    copied=[]
    monkeypatch.setattr(QInputDialog,'getItem',lambda *args,**kw:(args[3][1],True))
    monkeypatch.setattr(window,'copy',lambda url:copied.append(url) or True)
    try:
        window.copy_hud_history_link()
        window.refresh_broadcast_choices()
        from stat_manager.tournament_exports import season_export_id
        window.broadcast_season.setCurrentIndex(window.broadcast_season.findData(season_export_id('Qualification')))
        window.copy_tournament_broadcast('json')
        assert len(copied)==1
        assert validate_lan_history_url(copied[0])
        assert 'stage-' in copied[0]
        assert fetch_lan_history(copied[0])['name']=='Cup LAN'
    finally:
        window.export=None
        server.close()


def test_active_analytics_refreshes_when_new_final_is_saved(window,monkeypatch):
    window.open_section('database',tab='analytics')
    refreshed=[]
    monkeypatch.setattr(window.analytics_panel,'refresh_tournaments',lambda:refreshed.append(True))
    window.history_dirty=True;window._history_urgent=True
    window._flush_history_refresh()
    assert refreshed==[True]


def test_queue_refreshes_saved_match_when_hud_data_changes(window,monkeypatch):
    from test_parallel_stat_manager import frame
    db=window.history_store
    tid=db.save_tournament('Cup')
    left=db.save_team(tid,'Divine',[])
    right=db.save_team(tid,'WASTED',[])
    db.record_match(frame(479,final=True),tournament_id=tid,season='Qualification')
    window.refresh_tournaments()
    window.final_ids_edit.setPlainText('479')
    feed(window,'final_queue',{'matches':[('479','saved')],'decoders':0,'maximum':0})
    assert window.queue_table.item(0,2).text()==window.t('Команды не сопоставлены')

    db.assign_matches(['479'],tid,amber_team_id=left,sapphire_team_id=right)
    window.gold_data_changed()
    assert window.queue_table.item(0,2).text()=='Divine — WASTED'
    assert window.queue_table.item(0,4).text()=='Divine'
    assert len(db.matches(match_id='479'))==1


def test_final_event_refreshes_cached_queue_while_connection_page_open(window,monkeypatch):
    from test_parallel_stat_manager import frame
    db=window.history_store
    tid=db.save_tournament('Cup')
    a=db.save_team(tid,'A',[])
    b=db.save_team(tid,'B',[])
    db.record_match(frame(479,final=True),tournament_id=tid,season='Qualification')
    window.open_section('connection')
    window.final_ids_edit.setPlainText('479')
    feed(window,'final_queue',{'matches':[('479','saved')],'decoders':0,'maximum':0})
    assert window.queue_table.item(0,2).text()==window.t('Команды не сопоставлены')

    # Learning roster IDs from a new final may resolve an older queued match.
    db.save_team(tid,'A',['47920','47921'],team_id=a)
    db.save_team(tid,'B',['47930','47931'],team_id=b)
    assert db.matches(match_id='479')[0]['amber_team']=='A'
    feed(window,'history','final')
    assert window.queue_table.item(0,2).text()=='A — B'
    assert window.queue_table.item(0,4).text()=='A'
    assert window.queue_progress.value()==1
    # Live checkpoints must not repeatedly query saved matches.
    cached=window._queue_details['479']
    feed(window,'history',None)
    assert window._queue_details['479'] is cached


def test_queue_review_opens_specific_unconfirmed_match_and_column_filters(window,monkeypatch):
    from test_parallel_stat_manager import frame
    db=window.history_store
    tid=db.save_tournament('Cup')
    a=db.save_team(tid,'A',[]);b=db.save_team(tid,'B',[])
    db.record_match(frame(479,final=True),tournament_id=tid,season='Qualification')
    db.record_match(frame(480,final=True),tournament_id=tid,season='Main')
    db.assign_matches(['480'],tid,amber_team_id=a,sapphire_team_id=b)
    window.refresh_tournaments()
    window.final_ids_edit.setPlainText('479\n480')
    feed(window,'final_queue',{'matches':[('479','saved'),('480','saved')],'decoders':0,'maximum':0})
    calls=[]
    monkeypatch.setattr(window.history_panel,'show_match_details',lambda match:calls.append(match['match_id']))
    window.queue_table.selectRow(0)
    window.open_queue_match(0,0)
    assert calls==['479']
    panel=window.database_panel
    panel.refresh()
    proxy=panel.table.model()
    proxy.set_column_filter(0,'479')
    proxy.set_column_filter(7,'Qualification')
    assert proxy.rowCount()==1
    proxy.set_column_filter(7,'Main')
    assert proxy.rowCount()==0
    proxy.clear_column_filters()
    assert proxy.rowCount()==2
    history=window.history_panel
    history.refresh()
    proxy=history.match_table.model()
    fields=history._table_columns[history.match_table]
    proxy.set_column_filter(fields.index('match_id'),'480')
    assert proxy.rowCount()==1
    proxy.clear_column_filters()
    assert proxy.rowCount()==2


def test_edit_queue_id_preserves_original_scope_and_saved_stats(window):
    from stat_manager.final_queue import FinalQueueRequests,QueueEdit
    from test_parallel_stat_manager import frame
    db=window.history_store
    cup=db.save_tournament('Cup');other=db.save_tournament('Other')
    window.refresh_tournaments()
    window.source_kind.setCurrentIndex(window.source_kind.findData('final_ids'))
    window.capture_tournament.setCurrentIndex(window.capture_tournament.findData(cup))
    window.season_input.setText('Qualification')
    assert window.add_match_ids('101 102 103')
    db.record_match(frame(102,final=True),tournament_id=cup,season='Qualification')
    window.capture_tournament.setCurrentIndex(window.capture_tournament.findData(other))
    window.season_input.setText('Main')
    control=FinalQueueRequests()
    window.worker=object();window.parallel_active=True;window._final_add_requests=control
    try:
        window.queue_table.selectRow(0)
        assert not hasattr(window,'edit_queue_button')
        assert not window.edit_queued_match('101','wrong')
        assert window.edit_queued_match('101','00104')
        assert control.get_nowait()==QueueEdit('101','104')
        assert window.settings.value('final_match_ids').splitlines()==['104','102','103']
        assert db.match_intake_contexts(['101','104'])=={'104':(cup,'Qualification')}
        assert window.queue_table.item(0,0).text()=='104'
        assert window.edit_queued_match('102',None)
        assert control.get_nowait()==QueueEdit('102')
        assert db.matches(match_id='102')
        assert window.settings.value('final_match_ids').splitlines()==['104','103']
        assert window.edit_queued_match('103',None)
        assert not db.match_intake_contexts(['103'])
        assert window.settings.value('final_match_ids')=='104'
    finally:
        window.worker=None;window.parallel_active=False;window._final_add_requests=None


def test_right_click_match_id_opens_edit_for_clicked_row(window,app,monkeypatch):
    from PySide6.QtWidgets import QMenu
    from PySide6.QtGui import QContextMenuEvent
    from PySide6.QtCore import QCoreApplication
    window.source_kind.setCurrentIndex(window.source_kind.findData('final_ids'))
    assert window.add_match_ids('101 102 103')
    window.show()
    app.processEvents()
    table=window.queue_table
    table.selectRow(0)
    assert window.t('ПКМ — править Match ID') in table.item(1,0).toolTip()
    calls=[]
    monkeypatch.setattr(window,'edit_selected_queue_id',lambda mid:calls.append(mid))
    def right_click(row,column):
        pos=table.visualItemRect(table.item(row,column)).center()
        event=QContextMenuEvent(QContextMenuEvent.Reason.Mouse,pos,table.viewport().mapToGlobal(pos))
        QCoreApplication.sendEvent(table.viewport(),event)
        app.processEvents()
    right_click(1,0)
    menu=table.findChild(QMenu,'queueMatchIdContextMenu')
    assert menu is not None and menu.isVisible()
    assert table.currentRow()==1
    assert menu.actions()[0].text()==window.t('Править Match ID…')
    # A selection change while the context menu is open must not redirect it.
    table.selectRow(2)
    menu.actions()[0].trigger()
    assert calls==['102']
    menu.hide()
    app.processEvents()
    right_click(1,1)
    assert not any(m.isVisible() for m in table.findChildren(QMenu,'queueMatchIdContextMenu'))
    assert not hasattr(window,'edit_queue_button')


def test_queue_context_export_only_csv_targets_clicked_saved_match(window,app,monkeypatch,tmp_path):
    from PySide6.QtWidgets import QMenu,QFileDialog
    from test_parallel_stat_manager import frame
    db=window.history_store
    db.record_match(frame(102,final=True))
    db.record_match(frame(103,final=True))
    window.source_kind.setCurrentIndex(window.source_kind.findData('final_ids'))
    assert window.add_match_ids('101 102 103')
    window.show();app.processEvents()
    table=window.queue_table
    table.selectRow(2)
    dest=tmp_path/'clicked.csv'
    monkeypatch.setattr(QFileDialog,'getSaveFileName',lambda *a,**kw:(str(dest),'CSV (*.csv)'))
    window.queue_id_context_menu(table.visualItemRect(table.item(1,0)).center())
    menu=table.findChild(QMenu,'queueMatchIdContextMenu')
    exports=menu.findChild(QMenu,'queueMatchExportMenu')
    assert exports is not None
    actions={a.objectName():a for a in exports.actions()}
    assert set(actions)=={'save-players-csv','save-teams-csv'}
    assert all(a.isEnabled() for a in actions.values())
    table.selectRow(2)
    actions['save-players-csv'].trigger()
    with dest.open(encoding='utf-8-sig',newline='') as stream:
        rows=list(csv.DictReader(stream))
    assert rows and {r['match_id'] for r in rows}=={'102'}
    actions['save-teams-csv'].trigger()
    with dest.open(encoding='utf-8-sig',newline='') as stream:
        rows=list(csv.DictReader(stream))
    assert len(rows)==2 and {r['match_id'] for r in rows}=={'102'}
    menu.hide();app.processEvents()
    window.queue_id_context_menu(table.visualItemRect(table.item(0,0)).center())
    menu=next(m for m in table.findChildren(QMenu,'queueMatchIdContextMenu') if m.isVisible())
    exports=menu.findChild(QMenu,'queueMatchExportMenu')
    assert not any(a.isEnabled() for a in exports.actions())
    menu.hide()


def test_queue_id_search_filters_view_not_collection(window,app,monkeypatch):
    from test_parallel_stat_manager import frame
    db=window.history_store
    tid=db.save_tournament('Cup')
    db.record_match(frame(14903870,final=True),tournament_id=tid)
    window.source_kind.setCurrentIndex(window.source_kind.findData('final_ids'))
    assert window.add_match_ids('14903870 14903871 14903999')
    feed(window,'final_queue',{'matches':[('14903870','saved'),('14903871','waiting'),('14903999','queued')],
                              'decoders':0,'maximum':0})
    table=window.queue_table
    table.selectRow(2)
    window.queue_search.setText('0387')
    assert [not table.isRowHidden(i) for i in range(3)]==[True,True,False]
    assert window._selected_queue_id() is None
    assert window.queue_progress.maximum()==3 and window.queue_progress.value()==1
    window.queue_search.setText('14903870')
    assert window._selected_queue_id()=='14903870'
    calls=[]
    monkeypatch.setattr(window.history_panel,'show_match_details',lambda match:calls.append(match['match_id']))
    if window._selected_queue_id():
        window.open_queue_match(table.currentRow(),0)
    assert calls==['14903870']
    window.render_final_queue()
    assert [not table.isRowHidden(i) for i in range(3)]==[True,False,False]
    window.queue_search.setText('000000')
    assert all(table.isRowHidden(i) for i in range(3))
    if window._selected_queue_id():
        window.open_queue_match(table.currentRow(),0)
    assert calls==['14903870']
    window.queue_search.clear()
    assert all(not table.isRowHidden(i) for i in range(3))
    assert window.settings.value('final_match_ids').splitlines()==['14903870','14903871','14903999']


def test_refresh_queue_and_visible_api_pause(window,app):
    from time import time
    from stat_manager.final_queue import FinalQueueRequests,QueueRefresh
    from test_parallel_stat_manager import frame
    db=window.history_store
    db.record_match(frame(101,final=True))
    window.source_kind.setCurrentIndex(window.source_kind.findData('final_ids'))
    assert window.add_match_ids('101 102 103')
    control=FinalQueueRequests()
    window.worker=object();window.parallel_active=True;window._final_add_requests=control
    try:
        until=time()+3460
        db.remember_final_api_pause(until,429)
        window.receive('final_queue',{'matches':[('101','saved'),('102','rate_limited'),('103','queued')],
                                     'decoders':0,'maximum':0,'pause_until':until,'pause_http':429})
        assert window.queue_progress.value()==1
        assert not window.queue_pause.isHidden() and '429' in window.queue_pause.text()
        assert window.queue_table.item(2,1).text()==window.t('Пауза API')
        window.refresh_final_queue()
        assert control.get_nowait()==QueueRefresh()
        assert window.queue_progress.value()==1
        assert not window.queue_pause.isHidden()
        assert db.matches(match_id='101')
    finally:
        window.worker=None;window.parallel_active=False;window._final_add_requests=None


def test_batch_export_button_uses_local_history_and_folder(window, app, monkeypatch, tmp_path):
    from PySide6.QtWidgets import QFileDialog, QMessageBox
    from test_alt3_qualification_rates import frame
    output = tmp_path / 'batch'
    output.mkdir()
    db = window.history_store
    tid = db.save_tournament('Cup')
    db.record_match(frame(21, 1, 2, 600, 6030, 2, 1000), tournament_id=tid)
    db.record_match(frame(22, 1, 2, 600, 6030, 2, 1000))
    window.refresh_tournaments()
    window.capture_tournament.setCurrentIndex(window.capture_tournament.findData(tid))
    window.open_section('exports')
    window.open_export_tool('data')
    window.show()
    app.processEvents()
    assert not window.batch_csv_button.isVisible()
    dialogs = []
    monkeypatch.setattr(QFileDialog, 'getExistingDirectory', lambda *a: str(output))
    monkeypatch.setattr(QMessageBox, 'information', lambda *a: dialogs.append(a))
    window.batch_csv_button.click()
    assert window.batch_csv_job is not None
    window.batch_csv_job.join(10)
    window.refresh()
    assert window.batch_csv_job is None and window.batch_csv_button.isEnabled()
    assert len(dialogs) == 1
    assert len(list(output.glob('21_*.csv'))) == 1
    assert not list(output.glob('22_*.csv'))



def test_edit_queue_to_existing_id_merges_and_keeps_final(window):
    from test_parallel_stat_manager import frame
    db=window.history_store
    cup=db.save_tournament('Cup')
    window.refresh_tournaments()
    window.source_kind.setCurrentIndex(window.source_kind.findData('final_ids'))
    window.capture_tournament.setCurrentIndex(window.capture_tournament.findData(cup))
    window.season_input.setText('Qualification')
    assert window.add_match_ids('14903870 149038702 333')
    db.record_match(frame(149038702,final=True),tournament_id=cup,season='Qualification')
    assert window.edit_queued_match('14903870','149038702')
    assert window.settings.value('final_match_ids').splitlines()==['149038702','333']
    assert db.match_intake_contexts(['14903870','149038702'])=={'149038702':(cup,'Qualification')}
    assert db.matches(match_id='149038702')


def test_qualified_team_filter_in_standard_csv_export(window,app,monkeypatch,tmp_path):
    from PySide6.QtWidgets import QFileDialog
    from test_alt3_qualification_rates import frame
    db=window.history_store
    cup=db.save_tournament('Cup')
    a=db.save_team(cup,'A',['1']);db.save_team(cup,'B',['2'])
    db.record_match(frame(101,1,2,600,6030,2,1000),tournament_id=cup,season='Qualification')
    db.set_team_status(cup,[a],'qualified')
    window.refresh_tournaments()
    window.open_section('exports')
    window.open_export_tool('data')
    window.broadcast_tournament.setCurrentIndex(window.broadcast_tournament.findData(cup))
    window.select_broadcast_mode('players-total')
    window.show();app.processEvents()
    window.open_settings('Выгрузки')
    assert window.broadcast_cohort.isVisible()
    window.broadcast_cohort.setCurrentIndex(window.broadcast_cohort.findData('qualified'))
    assert window.tournament_broadcast_identifier().endswith('-qualified')
    assert window.broadcast_save['csv'].isEnabled()
    dest=tmp_path/'qualified.csv'
    monkeypatch.setattr(QFileDialog,'getSaveFileName',lambda *a,**kw:(str(dest),'CSV (*.csv)'))
    window.export_destination.setCurrentIndex(window.export_destination.findData('file'))
    window.broadcast_save['csv'].click()
    with dest.open(encoding='utf-8-sig',newline='') as f:
        rows=list(csv.DictReader(f))
    assert len(rows)==1 and rows[0]['account_id']=='1'


def test_export_stage_cohort_independent_of_stats_period(window,app,monkeypatch,tmp_path):
    from PySide6.QtWidgets import QFileDialog
    from test_alt3_qualification_rates import frame
    from stat_manager.tournament_exports import season_export_id
    db=window.history_store
    cup=db.save_tournament('Cup')
    a,b,c,d=[db.save_team(cup,name,[str(i)]) for i,name in enumerate(('A','B','C','D'),1)]
    for mid,stage,left,right,win in [(100,'Qualification',1,2,2),(101,'Qualification',3,4,2),(102,'Main',1,3,3)]:
        row=frame(mid,left,right,600,6030,2,1000)
        row['winningSide']=win
        db.record_match(row,tournament_id=cup,season=stage)
    for stage,qual in [('Qualification',True),('Main',False)]:
        db.confirm_stage_result(cup,db.stage_result_preview(cup,stage,bo1=True,qualification=qual))
    window.refresh_tournaments()
    window.open_section('exports')
    window.open_export_tool('data')
    window.broadcast_tournament.setCurrentIndex(window.broadcast_tournament.findData(cup))
    window.select_broadcast_mode('players-total')
    window.broadcast_season.setCurrentIndex(window.broadcast_season.findData(season_export_id('Qualification')))
    window.broadcast_cohort.setCurrentIndex(window.broadcast_cohort.findData('advanced:Main'))
    window.show();app.processEvents()
    window.open_settings('Выгрузки')
    assert window.broadcast_cohort.isVisible() and window.broadcast_cohort.count()==7
    assert window.broadcast_cohort.currentData()=='advanced:Main'
    assert window.broadcast_season.currentData()==season_export_id('Qualification')
    dest=tmp_path/'passed-main.csv'
    def file_dialog(*args,**kwargs):
        assert len(args[2])<255 and 'Main' in args[2]
        return str(dest),'CSV (*.csv)'
    monkeypatch.setattr(QFileDialog,'getSaveFileName',file_dialog)
    window.export_destination.setCurrentIndex(window.export_destination.findData('file'))
    window.broadcast_save['csv'].click()
    with dest.open(encoding='utf-8-sig',newline='') as f:
        rows=list(csv.DictReader(f))
    assert len(rows)==1 and rows[0]['account_id']=='3'


def test_team_results_export_is_separate_and_only_advanced_rows(window,app,monkeypatch,tmp_path):
    from PySide6.QtWidgets import QFileDialog
    from test_alt3_qualification_rates import frame
    from stat_manager.tournament_exports import season_export_id
    db=window.history_store
    cup=db.save_tournament('Cup')
    a,b,c,d=[db.save_team(cup,name,[str(i)]) for i,name in enumerate('ABCD',1)]
    db.record_match(frame(101,1,2,600,6030,2,1000),tournament_id=cup,season='Qualification')
    db.save_series(cup,c,d,'Qualification',1,technical_winner_id=c)
    db.confirm_stage_result(cup,db.stage_result_preview(cup,'Qualification',bo1=True,rule='undefeated',qualification=True))
    window.refresh_tournaments()
    window.open_section('exports')
    window.open_export_tool('data')
    window.broadcast_tournament.setCurrentIndex(window.broadcast_tournament.findData(cup))
    window.select_broadcast_mode('team-results')
    window.broadcast_season.setCurrentIndex(window.broadcast_season.findData(season_export_id('Qualification')))
    window.broadcast_cohort.setCurrentIndex(window.broadcast_cohort.findData('advanced:Qualification'))
    window.show();app.processEvents()
    dest=tmp_path/'advanced-team-results.csv'
    monkeypatch.setattr(QFileDialog,'getSaveFileName',lambda *a,**kw:(str(dest),'CSV (*.csv)'))
    window.export_destination.setCurrentIndex(window.export_destination.findData('file'))
    window.broadcast_save['csv'].click()
    with dest.open(encoding='utf-8-sig',newline='') as f:
        rows={r['team_name']:r for r in csv.DictReader(f)}
    assert set(rows)=={'A','C'}
    assert rows['A']['wins']=='1' and rows['A']['losses']=='0'
    assert rows['C']['technical_wins']=='1' and rows['C']['played_matches']=='0'
    assert 'avg_hero_damage' not in rows['A']


def test_export_categories_and_automatic_real_preview(window,app):
    from PySide6.QtTest import QTest
    from test_alt3_qualification_rates import frame
    from stat_manager.tournament_exports import season_export_id
    from stat_manager.report_exports import TEAM_RESULT_FIELDS
    db=window.history_store
    cup=db.save_tournament('Cup')
    a=db.save_team(cup,'First Blood',['1'])
    b=db.save_team(cup,'Other',['2'])
    db.record_match(frame(101,1,2,600,6030,2,1000),tournament_id=cup,season='Qualification')
    db.confirm_stage_result(cup,db.stage_result_preview(cup,'Qualification',bo1=True,rule='undefeated',qualification=True))
    window.refresh_tournaments()
    window.open_section('exports')
    window.open_export_tool('data')
    window.show()
    app.processEvents()
    groups={'results':{'tournament','series','standings','heroes','records','popular-heroes','winrate-leaders',
                      'tournament-mvp','tournament-stats','mega-summary','graphics'},
            'teams':{'team-results','teams-total','team-matches','team-players','team-heroes','team-records','graphics-team'},
            'players':{'players-total','player-matches','player-heroes','player-records','graphics-player'},
            'stage':{'stage-matches','stage-standings','stage-series','stage-team-results','stage-teams','stage-players',
                     'stage-heroes','stage-records','graphics-stage'},
            'match':{'match','match-teams','last-result','last-mvp'},
            'broadcast':{'hud-live','hud-history','match-live-rates'}}
    assert window.broadcast_category.count()==6
    for category,modes in groups.items():
        window.broadcast_category.setCurrentIndex(window.broadcast_category.findData(category))
        assert {window.broadcast_mode.itemData(i) for i in range(window.broadcast_mode.count())}==modes
    window.select_broadcast_mode('team-results')
    window.broadcast_tournament.setCurrentIndex(window.broadcast_tournament.findData(cup))
    window.broadcast_season.setCurrentIndex(window.broadcast_season.findData(season_export_id('Qualification')))
    window.broadcast_cohort.setCurrentIndex(window.broadcast_cohort.findData('advanced:Qualification'))
    model=window.broadcast_preview_table.model()
    for _ in range(100):
        if model.rows and model.export_headers==TEAM_RESULT_FIELDS:break
        QTest.qWait(30)
    assert len(model.rows)==1 and model.rows[0][0]=='First Blood'
    assert model.export_headers==TEAM_RESULT_FIELDS
    assert window.broadcast_preview_count.text()==window.t('Показано {shown} из {total} строк · {columns} столбцов',shown=1,total=1,columns=len(TEAM_RESULT_FIELDS))
    window.export_destination.setCurrentIndex(window.export_destination.findData('file'))
    assert window.broadcast_save['csv'].isVisible() and not window.broadcast_save['json'].isVisible()
    for width in (1120,710):
        window.resize(width,760);app.processEvents()
        assert window.width()==width
        assert all(combo.height()>=27 for combo in (window.broadcast_category,window.broadcast_mode,
                                                     window.broadcast_tournament,window.broadcast_season,window.broadcast_cohort))
        assert window.broadcast_preview_table.height()>=88
    assert not window.broadcast_rows['csv'].isVisible() and not window.broadcast_rows['json'].isVisible()
    window.select_broadcast_mode('hud-history')
    assert not model.rows # never display the previous report under the new dataset
    assert not window.broadcast_save['csv'].isVisible()
    for _ in range(100):
        if model.rows and model.export_headers[0]=='match_id':break
        QTest.qWait(30)
    assert model.rows[0][0]=='101'
    assert not window.broadcast_save['json'].isVisible()
    assert 'HUD' in window.broadcast_preview_count.text()


def test_cloud_sync_dialog_pins_selected_scope_and_tools_menu(window,app,monkeypatch,tmp_path):
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QMessageBox
    from stat_manager.qt_cloud_sync import CloudSyncDialog
    from stat_manager.cloud_sync import CloudSyncEngine
    from test_cloud_sync import keyfile
    from test_alt3_qualification_rates import frame
    db=window.history_store
    cup=db.save_tournament('Cup')
    a=db.save_team(cup,'A',['1']);db.save_team(cup,'B',['2'])
    db.record_match(frame(101,1,2,600,6030,2,1000),tournament_id=cup,season='Qualification')
    window.refresh_tournaments()
    window.open_section('exports')
    window.open_export_tool('data')
    window.select_broadcast_mode('team-results')
    window.broadcast_tournament.setCurrentIndex(window.broadcast_tournament.findData(cup))
    identifier=window.tournament_broadcast_identifier()
    window.show();app.processEvents()
    assert not window.export_tabs.tabBar().isVisible()
    assert not window.cloud_button.isVisible()
    window.open_settings('Выгрузки')
    assert window.cloud_button.isVisible()
    window.open_export_tool('manual')
    assert window.export_tools.currentIndex()==window.export_page_indexes['manual']
    window.open_export_tool('data')
    assert window.export_tabs.currentIndex()==0
    dialog=CloudSyncDialog(window,window.t,dataset=identifier,title='Team results',
        bindings=window.cloud_bindings,defaults={},persist=window.persist_cloud_bindings,statuses=lambda:window.cloud_statuses)
    dialog.link.setText('https://docs.google.com/spreadsheets/d/test-sheet/edit')
    dialog.tab.setText('Results')
    dialog.credentials.setText(str(keyfile(tmp_path)))
    monkeypatch.setattr(QMessageBox,'question',lambda *args:QMessageBox.StandardButton.Yes)
    dialog.add_binding()
    assert len(window.cloud_bindings)==1 and window.cloud_bindings[0].dataset==identifier
    assert window.settings.value('cloud_bindings')[0]['credentials']==str(tmp_path/'service.json')
    assert 'private_key' not in str(window.settings.value('cloud_bindings'))
    # Select a different dataset. The existing sync must not follow it.
    window.select_broadcast_mode('players-total')
    assert identifier!=window.tournament_broadcast_identifier()
    writes=[];now=[100.]
    class Writer:
        def __init__(self,b):self.b=b
        def write(self,headers,rows):writes.append((self.b.dataset,headers,rows))
        def close(self):pass
    window.cloud_engine=CloudSyncEngine(Writer,clock=lambda:now[0])
    window.cloud_sync_tick()
    for _ in range(100):
        if window.cloud_job is None:break
        QTest.qWait(20)
    assert writes and writes[0][0]==identifier and writes[0][1][0]=='team_name'
    db.record_match(frame(102,1,2,600,7000,2,1000),tournament_id=cup,season='Qualification')
    now[0]+=15;window.cloud_sync_tick()
    for _ in range(100):
        if window.cloud_job is None:break
        QTest.qWait(20)
    assert len(writes)==2
    assert writes[1][2][0][2]==2 # played_matches updated, no duplicate rows
    dialog.table.item(0,0).setCheckState(ui.Qt.CheckState.Unchecked)
    assert not window.cloud_bindings[0].enabled
    dialog.table.selectRow(0);dialog.remove_binding()
    assert not window.cloud_bindings and window.settings.value('cloud_bindings')==[]
    dialog.close()

def test_cloud_interval_can_edit_each_existing_binding(window,tmp_path):
    from stat_manager.qt_cloud_sync import CloudSyncDialog
    from PySide6.QtGui import QFontDatabase
    font=Path('C:/Windows/Fonts/segoeui.ttf')
    if font.is_file(): QFontDatabase.addApplicationFont(str(font))
    from stat_manager.cloud_sync import CloudBinding,load_bindings
    from test_cloud_sync import keyfile
    key=keyfile(tmp_path)
    b1=CloudBinding.create('live-current','Live','https://docs.google.com/spreadsheets/d/test-sheet/edit','Live',key)
    b2=CloudBinding.create('report-1-teamresults-all','Results','https://docs.google.com/spreadsheets/d/test-sheet/edit','Results',key,60)
    assert window.persist_cloud_bindings((b1,b2))
    dialog=CloudSyncDialog(window,window.t,dataset='live-current',title='Live',bindings=window.cloud_bindings,
        defaults={},persist=window.persist_cloud_bindings,statuses=lambda:window.cloud_statuses)
    try:
        assert dialog.interval.value()==10
        assert dialog.table.cellWidget(0,5).value()==10
        assert dialog.table.cellWidget(1,5).value()==60
        box=dialog.table.cellWidget(0,5)
        box.setValue(20);box.editingFinished.emit()
        assert [b.interval_seconds for b in window.cloud_bindings]==[20,60]
        assert load_bindings(window.settings.value('cloud_bindings'))==window.cloud_bindings
        dialog.refresh_status()
        assert dialog.table.cellWidget(0,5).value()==20
        assert [b.id for b in window.cloud_bindings]==[b1.id,b2.id]
        dialog.show()
        QApplication.processEvents()
        assert dialog.grab().save(str(tmp_path/'interval-dialog.png'))
    finally:
        dialog.close()

def test_live_match_table_is_independent_of_export_profile(window):
    frame={'matchId':'151268430','gameClock':'10:00','teams':[
        {'side':2,'name':'Team A','players':[{'name':'Alice','hero':'Haze','souls':6000,'kills':2,'deaths':0,
        'assists':3,'heroDamage':5000,'heroHealing':0,'objectiveDamage':None}]}]}
    window.snapshots['match']=frame
    window.render_live_workspace()
    model=window.live_table.model()
    assert model.rowCount()==1
    assert model.data(model.index(0,3))=='2/0/3'
    assert model.data(model.index(0,5))=='600'
    assert model.data(model.index(0,6))=='500'
    assert model.data(model.index(0,7))=='0'
    assert model.data(model.index(0,8))=='-'
    window.snapshots['overlays']={'overview':{'teams':frame['teams']}}
    window.live_overlay.setCurrentIndex(window.live_overlay.findData('overview'))
    assert window.live_overlay_table.model().rowCount()>0


def test_live_workspace_does_not_overlap_on_small_windows(window, app, tmp_path):
    window.show()
    window.open_section('connection')
    window.live_overlay.setCurrentIndex(window.live_overlay.findData('overview'))
    for width, height in ((710, 590), (960, 640), (1280, 780)):
        window.resize(width, height)
        app.processEvents()
        scroll = window.sections.currentWidget()
        scroll.ensureWidgetVisible(window.live_table)
        app.processEvents()
        panel = scroll.widget()
        widgets = [window.live_table, window.live_overlay_table]
        bounds = [(w.mapTo(panel, w.rect().topLeft()).y(), w.height()) for w in widgets]
        assert all(y + h <= next_y for (y, h), (next_y, _) in zip(bounds, bounds[1:])), bounds
        assert window.live_table.height() >= 329
        assert scroll.verticalScrollBar().maximum() > 0
        assert window.grab().save(str(tmp_path / f'stat-{width}.png'))


def test_simple_stat_workspaces_and_live_capture(app,tmp_path):
    from PySide6.QtGui import QFontDatabase
    font=Path('C:/Windows/Fonts/segoeui.ttf')
    if font.is_file(): QFontDatabase.addApplicationFont(str(font))
    window=ui.StatManagerWindow(tmp_path/'settings.json', start_workers=False)
    try:
        window.show()
        window.source_kind.setCurrentIndex(window.source_kind.findData('panorama'))
        window.inputs['source'].setText('http://127.0.0.1:53558/api/v1/stats?token=test')
        window.start()
        assert window.sections.currentIndex()==window.page_indexes['connection']
        assert window.sections.widget(window.page_indexes['settings']).isAncestorOf(window.inputs['source'])
        frame={'matchId':'12345','gameClock':'10:00','teams':[
            {'side':side,'name':('Alpha' if side==2 else 'Beta'),'players':[
                {'name':f'Player {side}-{i}','hero':'Haze','souls':6000+i*500,
                 'kills':2,'deaths':1,'assists':3,'heroDamage':5000,'heroHealing':100,'objectiveDamage':200}
                 for i in range(6)]} for side in (2,3)]}
        feed(window,'match',frame)
        assert window.live_table.model().rowCount()==12
        for width,height in ((710,590),(1180,760),(1440,900)):
            window.resize(width,height)
            app.processEvents()
            for page in ('connection','database','analytics'):
                window.open_section(page)
                app.processEvents()
                assert window.sections.currentWidget().width()>0
                if page=='connection':
                    scroll=window.sections.currentWidget()
                    scroll.verticalScrollBar().setValue(0)
                    app.processEvents()
                    assert scroll.horizontalScrollBar().maximum()==0
                    assert window.live_table.horizontalScrollBar().maximum()==0
                    assert window.live_table.verticalScrollBar().maximum()==0
                assert window.grab().save(str(tmp_path/f'{page}-{width}.png'))
    finally:
        window.close()

def test_live_table_uses_the_current_hud_portrait_order(window):
    names = [f'Player {k}' for k in range(12)]
    sides = [{'side': side, 'players': [{'name': name} for name in players]}
             for side, players in ((2, names[:6]), (3, names[6:]))]
    window.snapshots['match'] = {'matchId': '123', 'teams': sides}
    window.snapshots['pov'] = dict(version=1, status='live', panorama_match_id='123',
                                   panorama_slots=dict(zip(map(str, range(1, 13)), reversed(names))))
    window.render_live_workspace()
    model = window.live_table.model()
    assert [row[1] for row in model.rows] == list(reversed(names))
    window.snapshots['pov']['panorama_match_id'] = '122'
    window.render_live_workspace()
    assert [row[1] for row in model.rows] == names


def test_live_table_retains_same_player_combat_totals_on_partial_frame(window):
    mid='151268430'
    player={'name':'Alice','hero':'Haze','accountId':42}
    window.receive('player_slots',(mid,[(2,3,{**player,'heroDamage':5000,'healing':41,'objectiveDamage':300})]))
    frame={'matchId':mid,'gameClock':'10:00','teams':[{'side':2,'players':[dict(player,heroHealing=0,objectiveDamage=0)]}]}
    window.receive('match',frame)
    window.render_live_workspace()
    model=window.live_table.model()
    assert tuple(model.rows[0][6:])==('500','0','300')
    frame['matchId']='151268431'
    window.render_live_workspace()
    assert tuple(model.rows[0][6:])==('-','0','0')


def test_current_match_displays_retained_kda_after_reconnect(window):
    mid = '151268430'
    player = {'name':'Alice','hero':'Haze','accountId':42}
    window.receive('player_slots',(mid,[(2,3,{**player,'kills':7,'deaths':0,'assists':3})]))
    frame = {'matchId':mid,'teams':[{'side':2,'players':[dict(player)]}]}
    window.receive('match',frame)
    window.render_live_workspace()
    model = window.live_table.model()
    assert model.rows[0][3]=='7/0/3'
    frame['teams'][0]['players'][0].update(kills=8)
    window.render_live_workspace()
    assert model.rows[0][3]=='8/0/3'
    frame['matchId']='151268431'
    window.render_live_workspace()
    assert model.rows[0][3]=='8/-/-'


def test_stat_does_not_offer_local_tournament_or_roster_authoring(window):
    from PySide6.QtWidgets import QPushButton
    texts = {button.text() for button in window.findChildren(QPushButton)}
    assert not {'Настройка турниров…', 'Подтвердить матч…', 'Сохранить команду',
                'Импорт составов из таблицы…', 'Создать турнир'} & texts
    store = window.history_store
    legacy = store.save_tournament('Legacy season')
    club = store.save_team(legacy, 'Old club', [555])
    record = next(team for team in store.database_records('teams') if team['id'] == club)
    assert record['editable'] is False
    assert store.tournament_teams(legacy)[0]['accounts'] == ['555']


def test_reworked_export_uses_one_scope_for_json_sheets_and_local_csv(window,app,tmp_path,monkeypatch):
    from PySide6.QtWidgets import QFileDialog,QDialog
    from test_alt3_qualification_rates import frame
    from stat_manager.tournament_exports import season_export_id
    from stat_manager.cloud_sync import supported_dataset
    import csv
    store=window.history_store
    cup=store.save_tournament('Scoped Cup')
    a=store.save_team(cup,'Alpha',['1']);store.save_team(cup,'Beta',['2'])
    store.record_match(frame(101,1,2,600,6030,2,1000),tournament_id=cup,season='Swiss')
    store.record_match(frame(102,1,2,600,6030,2,9000),tournament_id=cup,season='Final')
    other=store.save_tournament('Empty Cup')
    window.refresh_tournaments()
    window.open_section('exports');window.show();app.processEvents()
    window.select_broadcast_mode('graphics-player')
    window.broadcast_tournament.setCurrentIndex(window.broadcast_tournament.findData(cup))
    window.broadcast_season.setCurrentIndex(window.broadcast_season.findData(season_export_id('Swiss')))
    window.broadcast_cohort.setCurrentIndex(window.broadcast_cohort.findData('team:'+str(a)))
    assert window.broadcast_player.findData('account:2')==-1
    assert window.broadcast_player.findData('account:1')>=0
    window.broadcast_player.setCurrentIndex(window.broadcast_player.findData('account:1'))
    identifier=window.tournament_broadcast_identifier()
    assert supported_dataset(identifier) and '-players-' in identifier and '-teams-' in identifier
    assert window.selected_graphics_document(identifier)['tournament_stats']['player_samples']==1
    window.export_destination.setCurrentIndex(window.export_destination.findData('json'))
    assert window.export_lan_action.isVisible() and not window.broadcast_save['csv'].isVisible()
    window.export_destination.setCurrentIndex(window.export_destination.findData('file'))
    assert window.broadcast_save['csv'].isVisible() and not window.export_cloud_button.isVisible()
    path=tmp_path/'scope-export.csv'
    monkeypatch.setattr(QFileDialog,'getSaveFileName',lambda *a,**kw:(str(path),'CSV (*.csv)'))
    window.broadcast_save['csv'].click()
    with path.open(encoding='utf-8-sig',newline='') as file:
        rows=list(csv.DictReader(file))
    assert any(r['section']=='tournament_stats' and r['player_samples']=='1' for r in rows)
    assert not window.broadcast_save['json'].isVisible()
    window.export_destination.setCurrentIndex(window.export_destination.findData('sheets'))
    assert window.export_cloud_button.isVisible() and window.export_cloud_button.isEnabled()
    assert not window.broadcast_save['csv'].isVisible()
    assert window.tournament_broadcast_identifier()==identifier
    assert 'Alpha' in window.cloud_dataset_title()
    seen=[]
    from stat_manager import qt_cloud_sync
    class SheetDialog:
        def __init__(self,*args,**kwargs):seen.append(kwargs['dataset'])
        def exec(self):return QDialog.DialogCode.Rejected
        def deleteLater(self):pass
    monkeypatch.setattr(qt_cloud_sync,'CloudSyncDialog',SheetDialog)
    window.export_cloud_button.click()
    assert seen==[identifier]
    window.broadcast_tournament.setCurrentIndex(window.broadcast_tournament.findData(other))
    assert window.broadcast_player.count()==1 and window.broadcast_player.currentData()=='all'
    assert window.selected_graphics_document(identifier)['tournament_stats']['player_samples']==1
    # Actual Sheets provider and writer contract, with an isolated fake tab.
    # The previous pinned selection must remain unchanged after the UI moves.
    from stat_manager.cloud_sync import CloudBinding,CloudSyncEngine
    from test_cloud_sync import keyfile
    from PySide6.QtTest import QTest
    from stat_manager.export_profiles import profile_rows
    binding=CloudBinding.create(identifier,'Scoped data','https://docs.google.com/spreadsheets/d/test-sheet/edit',
                                'Selected players',keyfile(tmp_path))
    assert window.persist_cloud_bindings((binding,))
    writes=[]
    class Writer:
        def __init__(self,b):self.binding=b
        def write(self,headers,values):writes.append((self.binding.dataset,profile_rows(headers,values)))
        def close(self):pass
    window.cloud_engine=CloudSyncEngine(Writer,clock=lambda:100.)
    window.cloud_sync_tick()
    for _ in range(400):
        if window.cloud_job is None:break
        QTest.qWait(25)
    assert writes and writes[0][0]==identifier, (window.cloud_statuses,window.cloud_job,window.cloud_engine.status)
    assert any(r['section']=='tournament_stats' and r['player_samples']==1 for r in writes[0][1])


def test_live_table_clears_previous_hud_cache_when_new_id_arrives(window):
    old = {'matchId':'152452424', 'status':'live', 'gameClock':'30:00',
           'teams':[{'side':2,'players':[{'name':'Same player','heroDamage':30000,'heroHealing':300,'objectiveDamage':400}]}]}
    feed(window, 'match', old)
    feed(window, 'hud', {'matchId':old['matchId'], 'match':old})
    model = window.live_table.model()
    assert model.rowCount() == 1
    mid = '152452425'
    feed(window, 'match', {'matchId':mid, 'status':'waiting', 'teams':[]})
    assert model.rowCount() == 0
    assert 'hud' not in window.snapshots
    # Even a late cached auxiliary document cannot render the previous roster.
    feed(window, 'hud', {'matchId':old['matchId'], 'match':old})
    assert model.rowCount() == 0
    feed(window, 'match', {'matchId':mid, 'status':'live', 'gameClock':'04:55',
                           'teams':[{'side':2,'players':[{'name':'Same player','heroDamage':2950,
                                                          'heroHealing':0,'objectiveDamage':80}]}]})
    assert model.rowCount() == 1
    assert model.rows[0][6:] == ('600','0','80')
