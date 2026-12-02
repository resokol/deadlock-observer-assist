import json
from sqlite3 import connect
from pathlib import Path
from urllib.request import urlopen

from observer_assist.hud_match_backup import MatchBackup
from observer_assist.panorama_hud_mode import PanoramaTelemetryServer
from stat_manager.history import HistoryStore


def frame(clock='10:00', sampled=1000, teams=None, **extra):
    if teams is None:
        teams = [
            {'side': 2, 'players': [
                {'name': 'Игра', '_accountId': 11, 'heroId': 9, 'kills': 4, 'deaths': 3, 'souls': '12k',
                 'heroDamage': 3200, 'heroHealing': 200, 'objectiveDamage': 500},
                {'name': 'Other', '_accountId': 12, 'heroId': 10, 'kills': 2}]},
            {'side': 3, 'players': [
                {'name': 'Opponent', '_accountId': 21, 'heroId': 11, 'kills': 5}]}]
    return {'gameClock': clock, 'sampledAt': sampled, 'teams': teams, **extra}


def test_hud_backup_is_independent_of_live_match_state_and_compatible_with_dsm(tmp_path):
    path = tmp_path / 'history.sqlite3'
    backup = MatchBackup(path)
    server = PanoramaTelemetryServer(port=0, match_backup=backup)
    try:
        server.publish(frame(), match_id='12345')
        server.publish(None, match_id=None)
        assert server.tournament_match() is None
        assert json.load(urlopen(server.url + '/api/v1/stats'))['status'] == 'waiting'
    finally:
        server.close()
        backup.close()
    with MatchBackup(path) as restored:
        result = restored.match('12345')
        assert result['snapshot']['gameClock'] == '10:00'
        assert result['match']['final'] == 0
        assert result['match']['winning_side'] is None
        assert result['players'][0]['account_id'] == '11'
        assert result['players'][0]['hero_damage'] == 3200
    dsm = HistoryStore(path)
    try:
        matches = dsm.matches(include_incomplete=True)
        assert matches[0]['match_id'] == '12345'
        assert matches[0]['players'][0]['souls'] == 12000
    finally:
        dsm.close()
    fresh = PanoramaTelemetryServer(port=0, match_backup=MatchBackup(path))
    try:
        assert fresh.telemetry is None
        assert fresh.tournament_match() is None
    finally:
        fresh.close()


def test_partial_stale_waiting_and_idless_frames_cannot_erase_saved_roster(tmp_path):
    path = tmp_path / 'history.sqlite3'
    with MatchBackup(path, interval=60) as backup:
        assert backup.observe(frame(), '12345')
        assert backup.observe(frame('11:00', 2000, [
            {'side': 2, 'players': [{'name': 'Other', '_accountId': 12, 'heroId': 10, 'kills': 3}]}]), '12345')
        # Later arrival but older game clock must not overwrite the latest meaningful stats.
        backup.observe(frame('09:00', 3000), '12345')
        backup.observe(frame('12:00', 4000, []), '12345')
        assert not backup.observe(frame(), None)
        assert not backup.observe(frame(), 'unknown')
        backup.observe(frame('00:45', 4200), '54321')
    with MatchBackup(path) as backup:
        result = backup.match('12345')
        assert result['snapshot']['gameClock'] == '11:00'
        assert [player['name'] for player in result['snapshot']['teams'][0]['players']] == ['Игра', 'Other']
        assert [player['kills'] for player in result['snapshot']['teams'][0]['players']] == [4, 3]
        assert [item['match_id'] for item in backup.matches()] == ['54321', '12345']
        backup.observe(frame('08:00', 5000), '12345')
    with MatchBackup(path) as backup:
        assert backup.match('12345')['snapshot']['gameClock'] == '11:00'


def test_explicit_result_is_persisted_without_marking_lost_match_final(tmp_path):
    with MatchBackup(tmp_path / 'history.sqlite3', interval=60) as backup:
        backup.observe(frame(), '12345')
        backup.observe(frame('20:00', 3000), '54321')
        backup.confirm_results({'12345': 3, '99999': 2})
    with MatchBackup(tmp_path / 'history.sqlite3') as backup:
        result = backup.match('12345')
        assert result['snapshot']['final'] is True
        assert result['snapshot']['winningSide'] == 3
        assert result['match']['result_source'] == 'operator'
        assert backup.match('54321')['match']['final'] == 0
        assert backup.match('99999') is None
        backup.observe(frame('12:00', 5000), '12345')
    with MatchBackup(tmp_path / 'history.sqlite3') as backup:
        assert backup.match('12345')['snapshot']['gameClock'] == '10:00'


def test_explicit_source_final_with_no_players_keeps_roster(tmp_path):
    with MatchBackup(tmp_path / 'history.sqlite3', interval=60) as backup:
        backup.observe(frame(), '12345')
        backup.observe({'final': True, 'winningSide': 2}, '12345')
    with MatchBackup(tmp_path / 'history.sqlite3') as backup:
        result = backup.match('12345')
        assert result['match']['result_source'] == 'source'
        assert result['match']['winning_side'] == 2
        assert len(result['players']) == 3
        assert result['snapshot']['gameClock'] == '10:00'


def test_backup_adds_raw_table_to_existing_history_without_losing_results(tmp_path):
    path = tmp_path / 'history.sqlite3'
    store = HistoryStore(path)
    store.record_match({**frame(final=True, winningSide=2), 'matchId': '98765'})
    store.close()
    with MatchBackup(path) as backup:
        assert backup.match('98765')['match']['winning_side'] == 2
        assert backup.match('98765')['snapshot'] is None
        backup.observe(frame(), '12345')
    store = HistoryStore(path)
    try:
        assert {row['match_id'] for row in store.matches(include_incomplete=True)} == {'98765', '12345'}
    finally:
        store.close()
    from contextlib import closing
    with closing(connect(path)) as db:
        assert db.execute('PRAGMA user_version').fetchone()[0] == 3


def test_raw_and_normalized_backup_commit_together(tmp_path):
    path = tmp_path / 'history.sqlite3'
    with MatchBackup(path, interval=60) as backup:
        backup.observe(frame(), '12345')
        backup.flush()
        # The raw JSON isn't representable. HistoryStore's normalized rows
        # must roll back too rather than diverging silently.
        invalid = frame('20:00', 3000, foo=float('nan'))
        invalid['teams'][0]['players'][0]['heroDamage'] = 99999
        backup.observe(invalid, '12345')
        backup.flush()
        assert backup.error
        record = backup.match('12345')
        assert record['snapshot']['gameClock'] == '10:00'
        assert record['match']['duration_seconds'] == 600
        assert record['players'][0]['hero_damage'] == 3200


def test_confirmed_operator_result_remains_consistent_after_restart(tmp_path):
    path = tmp_path / 'history.sqlite3'
    with MatchBackup(path, interval=60) as backup:
        backup.observe(frame(), '12345')
        backup.confirm_results({'12345': 2})
    with MatchBackup(path, interval=60) as backup:
        backup.observe(frame('20:00', 4000, final=True, winningSide=3), '12345')
        backup.flush()
        result = backup.match('12345')
        assert result['snapshot']['winningSide'] == result['match']['winning_side'] == 2
        assert result['match']['result_source'] == 'operator'


def test_history_dialog_exports_selected_match_as_comparison_json(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QApplication, QFileDialog
    from observer_assist.hud_match_history_ui import MatchHistoryDialog
    app = QApplication.instance() or QApplication([])
    with MatchBackup(tmp_path / 'history.sqlite3') as backup:
        backup.observe(frame(), '12345')
        backup.flush()
        dialog = MatchHistoryDialog(backup)
        try:
            assert dialog.selected_match_id() == '12345'
            assert dialog.export.isEnabled()
            destination = tmp_path / 'comparison.json'
            monkeypatch.setattr(QFileDialog, 'getSaveFileName', staticmethod(lambda *_: (str(destination), '')))
            dialog.save_match()
            record = json.loads(destination.read_text(encoding='utf-8'))
            assert record['snapshot']['matchId'] == '12345'
            assert record['match']['match_id'] == '12345'
            assert record['players'][0]['account_id'] == '11'
        finally:
            dialog.close()


def test_history_dialog_exports_selected_match_csv(tmp_path, monkeypatch):
    import csv
    from PySide6.QtWidgets import QApplication, QFileDialog
    from observer_assist.hud_match_history_ui import MatchHistoryDialog
    app = QApplication.instance() or QApplication([])
    with MatchBackup(tmp_path / 'history.sqlite3') as backup:
        backup.observe(frame(), '12345')
        backup.flush()
        dialog = MatchHistoryDialog(backup)
        try:
            assert dialog.export_csv.isEnabled()
            destination = tmp_path / 'comparison.csv'
            monkeypatch.setattr(QFileDialog, 'getSaveFileName', staticmethod(lambda *_: (str(destination), '')))
            dialog.save_match_csv()
            with destination.open(encoding='utf-8', newline='') as source:
                records = list(csv.DictReader(source))
            player = next(r for r in records if r['record_type'] == 'player_match' and r['account_id'] == '11')
            assert player['match_id'] == '12345' and player['hero_damage'] == '3200.0'
        finally:
            dialog.close()
