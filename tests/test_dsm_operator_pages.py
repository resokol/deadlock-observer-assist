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
        assert window.sections.currentIndex() == window.page_indexes['dashboard']
        assert set(window.page_indexes) == {
            'dashboard', 'connection', 'players', 'incoming', 'exports', 'manual_json', 'history', 'database', 'analytics', 'import_gold'}
        for width in (710, 1120):
            window.resize(width, 760)
            window.show()
            app.processEvents()
            assert window.width() == width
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
        assert window.analytics_panel.tournament.count() == 1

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
