"""Focused operator workflows for the local match history."""
import json
import os
from datetime import date, timedelta

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from stat_manager.history import HistoryStore
from stat_manager.qt_history import HistoryPanel


@pytest.fixture(scope='module')
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture()
def history(tmp_path, app):
    store = HistoryStore(tmp_path / 'history.sqlite3')
    panel = HistoryPanel(store, lambda text, **values: text.format(**values))
    yield panel, store, app
    panel.result_sync.stop()
    panel.close()
    panel.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    store.close()


def add_game(store, match_id, played_date, players):
    store.record_match({
        'matchId': match_id, 'startedAt': played_date.isoformat() + 'T12:00:00',
        'final': True, 'winningSide': 2, 'durationSeconds': 600,
        'teams': [{'side': 2, 'players': players}],
    })


def test_history_operator_period_and_live_player_search(history):
    panel, store, _ = history
    today = date.today()
    add_game(store, '1', today, [{'name': 'Ada', 'accountId': 29, 'heroId': 8}])
    add_game(store, '2', today - timedelta(days=40),
             [{'name': 'Ada', 'accountId': 29, 'heroId': 8}])
    add_game(store, '3', today, [{'name': 'Ben', 'accountId': 30, 'heroId': 9}])
    panel.refresh()
    assert len(panel.matches) == 3
    panel.period.setCurrentIndex(panel.period.findData('7d'))
    assert {row['match_id'] for row in panel.matches} == {'1', '3'}
    # Text editing applies the filter automatically; SteamID64 is normalized.
    panel.filters['account_id'].setText('76561197960265757')
    QTest.qWait(420)
    assert [row['match_id'] for row in panel.matches] == ['1']
    panel.filters['start'].setText(today.isoformat())
    assert panel.period.currentData() == 'custom'
    panel.reset()
    assert panel.period.currentData() == 'all'
    assert len(panel.matches) == 3


def test_history_sort_search_and_selection_are_consistent(history, tmp_path):
    panel, store, _ = history
    add_game(store, '2', date(2026, 12, 1), [{'name': 'Ada', 'accountId': 29, 'heroId': 8}])
    add_game(store, '10', date(2026, 12, 1), [{'name': 'Ben', 'accountId': 30, 'heroId': 9}])
    panel.refresh()
    panel.tabs.setCurrentWidget(panel.match_table)
    panel.match_table.sortByColumn(0, Qt.SortOrder.AscendingOrder)
    model = panel.match_table.model()
    assert [model.index(row, 0).data() for row in range(2)] == ['2', '10']
    # Sorting must not cause an action to edit the wrong match.
    panel.match_table.setCurrentIndex(model.index(1, 0))
    assert panel.selected_match()['match_id'] == '10'
    add_game(store, '3', date(2026, 12, 1), [{'name': 'Ada', 'accountId': 29, 'heroId': 8}])
    panel.refresh()
    assert panel.selected_match()['match_id'] == '10'
    panel.table_query.setText('10')
    assert model.rowCount() == 1
    assert model.index(0, 0).data() == '10'
    # Table-only search never changes the durable DB or existing full JSON semantics.
    destination = tmp_path / 'history.json'
    panel.save_export(destination, 'json')
    assert {row['match_id'] for row in json.loads(destination.read_text())['matches']} == {'2', '3', '10'}
    panel.table_query.clear()
    assert model.rowCount() == 3


def test_history_grouped_actions_still_expose_existing_workflows(history):
    panel, _, _ = history
    assert {'Сохранить CSV…', 'Сохранить JSON…', 'URL турнира · JSON', 'URL турнира · CSV'} == {
        action.text() for action in panel.export_menu.actions() if not action.isSeparator()}
    assert {'Турнир для матчей…'} <= {
        action.text() for action in panel.tournament_menu.actions() if not action.isSeparator()}
    assert {'Синхронизация результатов HUD…', 'Обновить контекст Main', 'Повторить отправку', 'Финальные снимки HUD…', 'Промежуточные снимки HUD…'} == {
        action.text() for action in panel.sync_menu.actions() if not action.isSeparator()}
    assert next(action for action in panel.sync_menu.actions()
                if action.text() == 'Финальные снимки HUD…').isEnabled()
    assert panel.result_button.text() == 'Результат матча…'
