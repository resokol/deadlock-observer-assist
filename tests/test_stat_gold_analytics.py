"""Real Qt tests for the Stat Manager's read-only Gold analytics page."""
import csv
import json
import os

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import pytest
from PySide6.QtWidgets import QApplication

from observer_assist.i18n import tr
from stat_manager.qt_gold_analytics import GoldAnalyticsPanel


@pytest.fixture(scope='module')
def app():
    return QApplication.instance() or QApplication([])


def cup(local_id, title, *, matches=True):
    return {'id': f'source-{local_id}', 'localId': local_id, 'name': title, 'teams': [
        {'id': 'left', 'name': 'Alpha', 'players': [
            {'id': 'p1', 'name': 'Игрок', 'displayName': 'On Air Ada'}]},
        {'id': 'right', 'name': 'Beta', 'players': [{'id': 'p2', 'name': 'Other'}]},
    ], 'matches': [{
        'id': '78', 'left': 'left', 'right': 'right', 'winner': 2, 'durationSeconds': 600,
        'teamMetrics': {'2': {'kills': 5}, '3': {'kills': 1}},
        'players': [
            {'playerId': 'p1', 'hero': 1, 'heroName': 'Haze', 'side': 2, 'souls': 10000,
             'heroHealing': 0, 'heroDamage': 6000, 'kills': 3, 'assists': 2, 'deaths': 3,
             'ownedItems': [123, 456], 'purchaseHistory': [{'itemId': 123, 'name': 'Item A'}]},
            {'playerId': 'p2', 'hero': 2, 'heroName': 'Seven', 'side': 3},
        ],
    }] if matches else []}


def rows(panel, key):
    model = panel.tables[key].model()
    return [[model.index(row, column).data() for column in range(model.columnCount())]
            for row in range(model.rowCount())]


def test_table_data_selection_missing_measurements_and_language(app):
    data = [cup(1, 'Gold Cup'), cup(2, 'Empty Cup', matches=False)]
    language = ['ru']
    panel = GoldAnalyticsPanel(lambda: data, lambda s: tr(s, language[0]))
    panel.resize(710, 590)
    panel.show()
    app.processEvents()
    try:
        assert panel.tournament.currentData() == 1
        assert panel.report['tournamentName'] == 'Gold Cup'
        player_rows = rows(panel, 'players')
        assert any('On Air Ada' in row and '0 · n=1' in row for row in player_rows)
        assert any('Other' in row and '— · n=0' in row for row in player_rows)
        assert any('On Air Ada' in row and '1.67 · n=1' in row and '100% · n=1' in row for row in player_rows)
        assert any(row[0] == 'KDA' and row[4] == '1.67' for row in rows(panel, 'records'))
        assert any(row[0] == 'Доля побед' and row[4] == '100%' for row in rows(panel, 'leaders'))
        assert any('Item A' in str(row) and '#456' in str(row) for row in rows(panel, 'builds'))
        assert panel.select_tournament(2)
        assert panel.report['matches'] == 0
        assert 'Empty Cup' in panel.notice.text()
        assert not rows(panel, 'players')
        language[0] = 'en'
        panel.retranslate()
        assert panel.tournament.currentData() == 2
        assert panel.tabs.tabText(0) == 'Category leaders'
        assert 'No confirmed matches' in panel.notice.text()
        data.insert(0, cup(3, 'New Cup'))
        panel.refresh_tournaments()
        assert panel.tournament.currentData() == 2
        data.pop(2)
        panel.refresh_tournaments()
        assert panel.tournament.currentData() == 3
        assert panel.report['tournamentName'] == 'New Cup'
    finally:
        panel.close()
        panel.deleteLater()


def test_export_is_exact_selected_gold_report_schema(app, tmp_path):
    panel = GoldAnalyticsPanel(lambda: [cup(1, 'First'), cup(2, 'Second')], lambda s: s)
    try:
        panel.select_tournament(2)
        json_path, csv_path = tmp_path / 'report.json', tmp_path / 'report.csv'
        panel.export_to(json_path, 'json')
        panel.export_to(csv_path, 'csv')
        document = json.loads(json_path.read_text(encoding='utf-8'))
        assert document['schema'] == 'deadlock-hud-export' and document['version'] == 1
        assert document['overlay'] == 'tournament-analytics'
        assert document['data'] == panel.report
        assert document['data']['tournamentId'] == 'source-2'
        with csv_path.open(encoding='utf-8', newline='') as stream:
            exported = list(csv.DictReader(stream))
        assert all(row['tournament_id'] == 'source-2' for row in exported)
        assert any(row['record_type'] == 'analytics_metric' and row['metric'] == 'heroHealing'
                   and row['value'] == '0.0' and row['sample_count'] == '1' for row in exported)
        assert any(row['record_type'] == 'analytics_metric' and row['metric'] == 'heroHealing'
                   and row['value'] == '' and row['sample_count'] == '0' for row in exported)
    finally:
        panel.close()
        panel.deleteLater()


def test_provider_error_does_not_leave_an_exportable_old_report(app):
    state = [cup(1, 'Cup')]
    def provider():
        if state:
            return state
        raise OSError('Cannot read history')
    panel = GoldAnalyticsPanel(provider, lambda s: s)
    try:
        assert panel.report['matches'] == 1
        state.clear()
        panel.refresh_tournaments()
        assert panel.report is None
        assert not panel.export_buttons[0].isEnabled()
        assert 'Cannot read history' in panel.notice.text()
        assert panel.tournament.count() == 0
    finally:
        panel.close()
        panel.deleteLater()


def test_invalid_tournament_does_not_poison_healthy_selection(app):
    invalid = cup(1, 'Malformed Cup')
    invalid['matches'][0]['players'][0]['playerId'] = 'not-a-roster-player'
    panel = GoldAnalyticsPanel(lambda: [invalid, cup(2, 'Healthy Cup')], lambda s: s)
    try:
        assert panel.report is None and not panel.export_buttons[0].isEnabled()
        assert panel.select_tournament(2)
        assert panel.report['tournamentName'] == 'Healthy Cup'
        assert 'Healthy Cup' in panel.notice.text()
        assert panel.export_buttons[0].isEnabled()
    finally:
        panel.close()
        panel.deleteLater()


def test_narrow_analytics_has_explicit_category_selector(app):
    panel = GoldAnalyticsPanel(lambda: [cup(1, 'Cup')], lambda s: s)
    try:
        panel.resize(660, 520)
        panel.show()
        app.processEvents()
        assert panel.width() == 660
        assert panel.minimumSizeHint().width() <= 660
        assert panel.category_selector.isVisible()
        assert not panel.tabs.tabBar().isVisible()
        for control in (panel.tournament, panel.refresh_button, *panel.export_buttons):
            assert panel.control_row.rect().contains(control.geometry())
            assert control.width() >= control.minimumSizeHint().width()
        assert panel.category_selector.count() == len(panel.tables)
        panel.category_selector.setCurrentIndex(panel.category_selector.findData('lanes'))
        assert panel.tabs.currentWidget() is panel.tables['lanes']
        # Native tab size differs across Windows DPI and Linux styles.
        roomy = panel.wide_category_width() + 80
        panel.resize(roomy, 520)
        app.processEvents()
        assert panel.tabs.tabBar().isVisible()
        assert not panel.category_selector.isVisible()
        assert panel.tabs.currentWidget() is panel.tables['lanes']
    finally:
        panel.close()
        panel.deleteLater()


def test_actual_manager_narrow_analytics_controls_fit(app, tmp_path):
    """Exercise the real nested page, two languages, and native Qt theme."""
    from PySide6.QtCore import QPoint
    from stat_manager.stat_manager_ui import StatManagerWindow

    window = StatManagerWindow(tmp_path / 'settings.json', start_workers=False)
    try:
        window.resize(710, 760)
        window.show()
        window.open_section('analytics')
        window.analysis_tabs.setCurrentWidget(window.analytics_panel)
        for language in ('ru', 'en'):
            window.language.set_language(language)
            app.processEvents()
            panel = window.analytics_panel
            assert window.width() == 710
            assert panel.category_selector.isVisible()
            assert panel.minimumSizeHint().width() <= panel.width()
            assert all(button.isHidden() for button in panel.export_buttons)
            assert panel.overlay_export_button.isHidden()
            for control in (panel.tournament, panel.refresh_button):
                assert panel.control_row.rect().contains(control.geometry())
                assert control.width() >= control.minimumSizeHint().width()
            for control in (panel.control_row, panel.category_row, panel.tabs):
                assert panel.rect().contains(control.geometry())
            assert panel.category_selector.count() == len(panel.tables)
            panel.category_selector.setCurrentIndex(panel.category_selector.findData('lanes'))
            assert panel.tabs.currentWidget() is panel.tables['lanes']
    finally:
        window.close()
