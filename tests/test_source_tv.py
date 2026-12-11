import os
from unittest.mock import Mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import pytest
from PySide6.QtCore import QProcess
from PySide6.QtWidgets import QApplication

from observer_assist.source_tv_panel import SourceTvPanel


@pytest.fixture
def app():
    return QApplication.instance() or QApplication([])


def test_sync_does_not_claim_player_data_is_available(app):
    panel = SourceTvPanel()
    try:
        panel.consume({'type': 'sync', 'delaySeconds': 23.931, 'fragmentSeconds': 3})
        assert '23,9' in panel.source_delay.text()
        assert 'ждём данные' in panel.status.text()
        assert panel.players.rowCount() == 0
    finally:
        panel.close()


def test_sync_prefers_selected_segment_gap_over_default_relay_delay(app):
    panel = SourceTvPanel()
    try:
        panel.consume({'type': 'sync', 'delaySeconds': 23.931, 'segmentLagSeconds': 0.4})
        assert '0,4' in panel.source_delay.text()
        assert '23,9' not in panel.source_delay.text()
    finally:
        panel.close()


def test_snapshot_displays_players_and_error_marks_data_unavailable(app):
    panel = SourceTvPanel()
    try:
        panel.consume({'type': 'snapshot', 'players': [
            {'name': 'Observer sample', 'team': 2, 'kills': 4, 'deaths': 1, 'assists': 9,
             'netWorth': 8200, 'health': 260, 'maxHealth': None},
        ]})
        assert panel.players.item(0, 1).text() == 'Observer sample'
        assert panel.players.item(0, 2).text() == '4 / 1 / 9'
        assert panel.players.columnCount() == 4
        panel.consume({'type': 'error', 'message': 'HTTP 404'})
        assert panel.players.rowCount() == 0
        assert '404' in panel.status.text()
    finally:
        panel.close()


def test_reader_exit_after_sync_clears_waiting_status(app):
    panel = SourceTvPanel()
    try:
        panel.consume({'type': 'sync', 'delaySeconds': 23.931})
        panel._finished(1, QProcess.ExitStatus.CrashExit)
        assert 'прервано' in panel.status.text()
        assert panel.players.rowCount() == 0
    finally:
        panel.close()


def test_new_match_id_replaces_existing_stream_after_reader_stops(app, monkeypatch):
    panel = SourceTvPanel()
    try:
        panel.consume({'type': 'snapshot', 'players': [{'name': 'Old match', 'team': 2}]})
        monkeypatch.setattr(panel.process, 'state', lambda: QProcess.ProcessState.Running)
        kill = Mock()
        start = Mock()
        monkeypatch.setattr(panel.process, 'kill', kill)
        monkeypatch.setattr(panel, '_start', start)
        panel.url.setText('140751191')
        panel.connect_button.click()
        kill.assert_called_once()
        start.assert_not_called()
        assert panel.players.rowCount() == 0
        panel._finished(1, QProcess.ExitStatus.CrashExit)
        start.assert_called_once_with('140751191')
    finally:
        panel.close()


def test_manual_match_emits_only_exact_fresh_statistics_and_recovers_after_timeout(app, monkeypatch):
    panel=SourceTvPanel()
    updates=[]
    panel.telemetry_changed.connect(updates.append)
    panel._source=panel._match_id='152367900'
    record={'type':'snapshot','matchId':'152367900','gameSeconds':946.375,
            'players':[{'team':2,'name':'Player','heroId':79,'objectiveDamage':1947,'heroHealing':310,'heroDamage':7062}]}
    try:
        panel.consume(record)
        assert updates[-1]['matchId']=='152367900' and updates[-1]['gameClock']=='15:46'
        assert updates[-1]['teams'][0]['players'][0]['objectiveDamage']==1947
        assert updates[-1]['teams'][0]['players'][0]['hero']=='Rem'
        assert updates[-1]['kdaSource']=='sourcetv' and 'nativeMatchLive' not in updates[-1]
        panel.consume({**record,'matchId':'152367901'}); assert len(updates)==1
        panel.consume({'type':'error','message':'The operation was aborted due to timeout','retryable':True})
        assert updates[-1] is None and panel.current_snapshot() is None
        panel._finished(1,QProcess.ExitStatus.NormalExit)
        assert panel.retry_timer.isActive() and panel.stop_button.isEnabled()
        start=Mock()
        monkeypatch.setattr(panel,'_start',start)
        panel._retry()
        start.assert_called_once_with('152367900')
        panel.consume({**record,'gameSeconds':945});assert panel.current_snapshot() is None
        panel.consume({**record,'gameSeconds':948})
        assert panel.current_snapshot()['gameClock']=='15:48'
        panel.stop()
        assert not panel.retry_timer.isActive() and panel.current_snapshot() is None
        panel._retry();start.assert_called_once()
    finally:panel.stop();panel.close()
