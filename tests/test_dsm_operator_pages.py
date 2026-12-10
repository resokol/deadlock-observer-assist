"""Operator dashboard, navigation and explicit import preview workflow."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from stat_manager.stat_manager_ui import StatManagerWindow


def test_operator_sections_and_narrow_navigation(tmp_path):
    app = QApplication.instance() or QApplication([])
    path = tmp_path / 'settings.json'
    window = StatManagerWindow(path, start_workers=False)
    try:
        assert window.sections.currentIndex() == window.page_indexes['connection']
        assert set(window.page_indexes) == {'connection', 'exports', 'database', 'analytics', 'settings'}
        assert window.sections.count() == 5
        assert len(window.section_buttons.buttons()) == 5
        assert tuple(window.database_tab_indexes) == ('records','history','import_gold')
        for width in (710, 1120):
            window.resize(width, 760)
            window.show()
            app.processEvents()
            assert window.width() == width
            for key in window.page_indexes:
                window.open_section(key)
                app.processEvents()
                assert window.width() == width
                assert window.sections.currentWidget().isVisible()
            for button in window.section_buttons.buttons():
                assert button.isVisible()
                assert window.rail.rect().contains(button.geometry())
        window.open_section('analytics')
        window.save_settings()
    finally:
        window.close()
    window = StatManagerWindow(path, start_workers=False)
    try:
        assert window.sections.currentIndex() == window.page_indexes['analytics']
    finally:
        window.close()


def test_dashboard_status_and_sync_enable(tmp_path):
    app = QApplication.instance() or QApplication([])
    window = StatManagerWindow(tmp_path / 'settings.json', start_workers=False)
    try:
        window.receive('tournament_sync_status', 'Связь установлена')
        assert window.gold_sync_status.text() == window.t('Связь установлена')
        window.receive('match', {'matchId': '101', 'teams': [{'players': [{'name': 'P'}]}]})
        window.update_views()
        assert '101' in window.dashboard_match.text()
        assert window.dashboard_status.text() == window.t('Данные получены.')
        window.sync_enabled.setChecked(False)
        assert not window.settings.value('tournament_sync', True, type=bool)
    finally:
        window.close()


def wait_for_import(panel):
    from PySide6.QtTest import QTest
    for _ in range(500):
        if not panel.busy:
            return
        QTest.qWait(10)
    assert not panel.busy


def test_manual_import_preview_apply_and_conflict(tmp_path):
    from observer_assist.hud_export import full_export, encode_export
    from test_hud_import import tournament

    app = QApplication.instance() or QApplication([])
    window = StatManagerWindow(tmp_path / 'settings.json', start_workers=False)
    try:
        path = tmp_path / 'archive.json'
        path.write_bytes(encode_export(full_export(None, tournaments=[tournament()]), 'json')[0])
        panel = window.gold_import_panel
        panel.select_file(path)
        wait_for_import(panel)
        assert panel.values['new_matches'].text() == '1'
        assert panel.apply_button.isEnabled()
        assert window.history_store.tournaments() == []
        panel.apply_button.click()
        wait_for_import(panel)
        assert not panel.apply_button.isEnabled()
        assert len(window.history_store.matches()) == 1
        assert window.history_store.tournaments() == []
        assert len(window.history_store.matches()[0]['players']) == 2
        assert window.analytics_panel.tournament.count() == 0

        conflicting = tournament()
        conflicting['matches'][0]['winner'] = 3
        path.write_bytes(encode_export(full_export(None, tournaments=[conflicting]), 'json')[0])
        panel.select_file(path)
        wait_for_import(panel)
        assert not panel.apply_button.isEnabled()
        assert panel.conflicts.toPlainText()
        assert window.history_store.matches()[0]['winning_side'] == 2

        # Malformed input can't retain the previous valid preview.
        path.write_text('malformed')
        panel.select_file(path)
        wait_for_import(panel)
        assert panel.report is None
        assert not panel.apply_button.isEnabled()
    finally:
        window.close()


def test_sync_import_uses_same_store_and_reports_conflict(tmp_path):
    from observer_assist.hud_export import full_export
    from test_hud_import import tournament

    app = QApplication.instance() or QApplication([])
    window = StatManagerWindow(tmp_path / 'settings.json', start_workers=False)
    try:
        document = full_export(None, tournaments=[tournament()])
        window.receive('tournament_sync_result', window.import_sync_gold(document))
        assert len(window.history_store.matches()) == 1
        assert '1' in window.gold_sync_report.text()
        assert 'tournament_sync_result' not in window.snapshots
        changed = tournament()
        changed['matches'][0]['winner'] = 3
        window.receive('tournament_sync_result', window.import_sync_gold(full_export(None, tournaments=[changed])))
        assert not window.gold_sync_notice.isHidden()
        assert window.history_store.matches()[0]['winning_side'] == 2
    finally:
        window.close()


def test_legacy_navigation_migrates_and_database_actions_are_contextual(tmp_path):
    import json
    app = QApplication.instance() or QApplication([])
    path = tmp_path / 'settings.json'
    path.write_text(json.dumps({'section':'import_gold'}),encoding='utf8')
    window = StatManagerWindow(path,start_workers=False)
    try:
        assert window.sections.currentIndex() == window.page_indexes['database']
        assert window.database_tabs.currentIndex() == window.database_tab_indexes['import_gold']
        assert window.settings.value('section') == 'database'
        assert window.settings.value('database_tab') == 'import_gold'
        window.resize(710,590)
        window.show()
        for key in ('records','history','import_gold'):
            window.open_section('database',tab=key)
            app.processEvents()
            assert window.width()==710
            assert window.database_tabs.currentIndex()==window.database_tab_indexes[key]
        window.open_section('connection')
        app.processEvents()
        assert window.match_label.isVisible() and not window.source_kind.isVisible()
        # File-writing controls are not a second connection setup.
        assert not window.destination_mode.isVisible()
        window.open_section('exports')
        window.open_export_tool('write')
        app.processEvents()
        assert window.destination_mode.isVisible()
        window.open_section('connection')
        window.destination_mode.setCurrentIndex(window.destination_mode.findData('csv'))
        window.inputs['csv'].clear()
        window.start()
        assert window.sections.currentIndex()==window.page_indexes['settings']
        assert window.export_tool_selector.currentData()=='write'
    finally:
        window.close()


def test_portable_restore_switches_database_and_queue_on_restart(tmp_path):
    from stat_manager.portable_backup import create_backup,restore_backup,schedule_restore
    from stat_manager.history import HistoryStore
    app=QApplication.instance() or QApplication([])
    old=tmp_path/'old'
    source=HistoryStore(tmp_path/'source'/'history.sqlite3')
    cup=source.save_tournament('Portable cup')
    source.register_match_intake(['123456'],cup,'Main')
    archive=tmp_path/'archive.zip'
    create_backup(source.path,archive,['123456'])
    source.close()
    target=restore_backup(archive,tmp_path/'restored')
    path=old/'settings.json'
    window=StatManagerWindow(path,start_workers=False)
    try:
        window.history_store.save_tournament('Original cup')
        schedule_restore(window.settings,target)
        assert window.history_store.path.parent==old
    finally:
        window.close()
    restored=StatManagerWindow(path,start_workers=False)
    try:
        assert restored.history_store.path.parent==target
        assert restored.final_ids_edit.toPlainText()=='123456'
        assert [r['name'] for r in restored.history_store.tournaments()]==['Portable cup']
        assert restored.history_store.match_intake_contexts(['123456'])=={'123456':(cup,'Main')}
    finally:
        restored.close()
    original=HistoryStore(old/'history.sqlite3')
    assert [r['name'] for r in original.tournaments()]==['Original cup']
    original.close()


def test_latest_result_tracks_finals_across_restart(tmp_path):
    from test_stat_history import frame
    from stat_manager.tournament_exports import tournament_table

    app = QApplication.instance() or QApplication([])
    path = tmp_path / 'settings.json'
    window = StatManagerWindow(path, start_workers=False)
    window.history_store.record_match(frame('71'), observed_at='2026-12-10T12:00:00Z')
    window.history_store.record_match(frame('72', final=False), observed_at='2026-12-10T13:00:00Z')
    window.remember_collection(True)
    window.close()
    window = StatManagerWindow(path, start_workers=False)
    try:
        calls = []
        window.start = lambda: calls.append(window.source_kind.currentData())
        window.restore_connection()
        assert calls == ['panorama']
        window.open_section('analytics')
        assert '71' in window.last_result.text()
        window.select_broadcast_mode('last-result')
        headers, rows = tournament_table(window.history_store, window.tournament_broadcast_identifier())
        assert list(rows)[0][headers.index('match_id')] == '71'
        window.stop()
        window.restore_connection()
        assert calls == ['panorama']
        assert window.sections.currentIndex() == window.page_indexes['settings']
    finally:
        window.close()


def test_reconnect_resumes_capture_into_same_match(tmp_path, monkeypatch):
    from PySide6.QtTest import QTest
    from stat_manager import stat_manager_ui as ui
    from test_stat_history import frame

    app = QApplication.instance() or QApplication([])
    path = tmp_path / 'settings.json'
    sessions = []
    def collect(args, stop, observe):
        sessions.append(args.source)
        snapshot = frame('82', final=False)
        snapshot['teams'][0]['players'][0]['kills'] = len(sessions)
        observe('match', snapshot)
        stop.wait(10)

    monkeypatch.setattr(ui, 'run', collect)
    for count in (1, 2):
        window = StatManagerWindow(path)
        try:
            if count == 1:
                tid = window.history_store.save_tournament('TEST_TOURNEY')
                window.refresh_tournaments()
                window.capture_tournament.setCurrentIndex(window.capture_tournament.findData(tid))
                assert window._auto_hud_tournament()
                window.start()
            else:
                window.restore_connection()
            for _ in range(100):
                matches = window.history_store.matches(include_incomplete=True)
                if matches and matches[0]['players'][0]['kills'] == count:
                    break
                QTest.qWait(20)
            assert len(matches) == 1
            assert matches[0]['match_id'] == '82'
            assert matches[0]['tournament_id'] == tid
            assert matches[0]['players'][0]['kills'] == count
        finally:
            window.close()
            for _ in range(100):
                if window.history_store is None:
                    break
                QTest.qWait(20)
    assert sessions == ['http://127.0.0.1:53557/api/v1/stats'] * 2
