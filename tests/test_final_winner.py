from time import monotonic, sleep

from observer_assist.final_winner import FinalWinnerLookup, metadata_winner


def final(match='108575009', **values):
    return {'matchId': match, 'matchEnded': True, 'finalEvidence': 'native-visible-match-end', **values}


def response(match='108575009', **values):
    return {'match_info': {'match_id': int(match), 'duration_s': 2952, 'match_outcome': 0, 'winning_team': 0, **values}}


def until(predicate):
    deadline = monotonic() + 3
    while monotonic() < deadline:
        if predicate():
            return
        sleep(.01)
    assert predicate()


def test_metadata_winner_is_exact_and_official():
    assert metadata_winner(response(), '108575009') == 2
    assert metadata_winner(response(winning_team=1), '108575009') == 3
    for invalid in (response(match_id=7), response(winning_team=True), response(winning_team=2),
                    response(match_outcome=2), response(match_outcome=1), response(duration_s=None)):
        assert metadata_winner(invalid, '108575009') is None


def test_retry_only_for_trusted_final_match_and_do_not_mix_matches():
    calls, winners = [], []
    def fetch(ident):
        calls.append(ident)
        if len(calls) == 1:
            raise OSError('metadata not ready')
        return response(ident, winning_team=1)
    lookup = FinalWinnerLookup(fetch, lambda ident, side: winners.append((ident, side)), retry_delays=(.01, .01))
    try:
        assert not lookup.observe('108575009', {'matchEnded': False, 'finalEvidence': 'native-visible-match-end'})
        assert not lookup.observe('108575009', {'matchEnded': True})  # Old false-final data must not trigger lookup.
        assert not lookup.observe('108575009', final('108575010'))
        assert not lookup.observe('108575010', final('108575010', winningSide=2))
        assert not calls
        assert lookup.observe('108575009', final())
        lookup.observe('108575009', final())
        until(lambda: bool(winners))
        assert calls == ['108575009', '108575009']
        assert winners == [('108575009', 3)]
        assert not lookup.observe('108575009', final())
    finally:
        lookup.close()


def test_server_resolves_archive_after_next_match_starts_without_changing_live_state(tmp_path):
    from threading import Event
    from observer_assist.hud_match_backup import MatchBackup
    from observer_assist.panorama_hud_mode import PanoramaTelemetryServer
    from stat_manager.history import HistoryStore
    release = Event()
    requested = Event()
    def fetch(ident):
        assert ident == '108575009'
        requested.set()
        assert release.wait(2)
        return response(ident, winning_team=1)
    teams = [{'side': 2, 'players': [{'name': 'Ada', 'heroId': 3}]},
             {'side': 3, 'players': [{'name': 'Ben', 'heroId': 5}]}]
    backup = MatchBackup(tmp_path / 'history.sqlite', interval=0)
    dsm = HistoryStore(tmp_path / 'dsm.sqlite')
    server = PanoramaTelemetryServer(port=0, match_backup=backup, winner_metadata=fetch)
    try:
        live = {'matchId': '108575009', 'gameClock': '49:12', 'teams': teams, 'sampledAt': 1000}
        server.publish(live, match_id='108575009')
        dsm.record_match(live)
        assert dsm.matches(include_incomplete=True)[0]['final'] == 0
        server.publish(final(teams=teams, gameClock='49:12', sampledAt=2000), match_id='108575009')
        assert requested.wait(2)
        backup.flush()
        dsm.ingest_game_final_matches(backup.game_final_record('108575009')['records'])
        assert dsm.matches()[0]['final'] == 1 and dsm.matches()[0]['winning_side'] is None
        server.publish({'matchId': '108575010', 'gameClock': '00:10', 'teams': teams, 'sampledAt': 3000}, match_id='108575010')
        release.set()
        def winner_saved():
            backup.flush()
            result = backup.game_final_record('108575009')
            return result and result['records'][0]['snapshot'].get('winningSide') == 3
        until(winner_saved)
        assert server.telemetry['matchId'] == '108575010'
        assert not server.telemetry.get('matchEnded')
        assert not backup.game_final_record('108575010')
        dsm.ingest_game_final_matches(backup.game_final_record('108575009')['records'])
        rows = dsm.matches(include_incomplete=True)
        assert len(rows) == 1 and rows[0]['winning_side'] == 3 and rows[0]['final'] == 1
    finally:
        release.set()
        server.close()
        dsm.close()


def test_missing_winner_retried_from_durable_verified_final_after_restart(tmp_path):
    from observer_assist.hud_match_backup import MatchBackup
    from observer_assist.panorama_hud_mode import PanoramaTelemetryServer
    path = tmp_path / 'history.sqlite'
    teams = [{'side': 2, 'players': [{'name': 'Ada', 'heroId': 3}]},
             {'side': 3, 'players': [{'name': 'Ben', 'heroId': 5}]}]
    with MatchBackup(path, interval=0) as backup:
        backup.observe(final(teams=teams, gameClock='49:12', sampledAt=2000), '108575009')
        backup.observe({'matchEnded': True, 'gameClock': '01:00', 'teams': teams}, '108575010')
    calls = []
    def fetch(ident):
        calls.append(ident)
        return response(ident)
    backup = MatchBackup(path, interval=0)
    server = PanoramaTelemetryServer(port=0, match_backup=backup, winner_metadata=fetch)
    try:
        def winner_saved():
            backup.flush()
            return backup.game_final_record('108575009')['records'][0]['snapshot'].get('winningSide') == 2
        until(winner_saved)
        assert calls == ['108575009']
        assert backup.game_final_record('108575010')['records'][0]['snapshot'].get('winningSide') is None
    finally:
        server.close()


def test_missing_result_keeps_slow_retrying_past_initial_schedule():
    calls, winners = [], []
    def fetch(ident):
        calls.append(ident)
        if len(calls) < 5:
            raise OSError('not yet published')
        return response(ident)
    lookup = FinalWinnerLookup(fetch, lambda ident, side: winners.append((ident, side)), retry_delays=(.01,))
    try:
        lookup.observe('108575009', final())
        until(lambda: bool(winners))
        assert len(calls) == 5 and winners == [('108575009', 2)]
    finally:
        lookup.close()


def test_legacy_terminal_with_wrong_known_winner_is_reconciled_only_explicitly():
    calls, repairs, winners = [], [], []
    def fetch(ident):
        calls.append(ident)
        return response(ident, duration_s=1720, winning_team=1)
    lookup = FinalWinnerLookup(fetch, lambda ident, side: winners.append((ident, side)),
                               on_completed_metadata=lambda ident, duration, side: repairs.append((ident,duration,side)))
    try:
        assert not lookup.observe('108575010', final('108575010', winningSide=2, matchBinding='native-lifecycle-v2'), reconcile=True)
        assert not lookup.observe('108575009', {'matchEnded':True}, reconcile=True)
        assert lookup.observe('108575009', final(winningSide=2), reconcile=True)
        until(lambda: bool(repairs))
        assert calls == ['108575009'] and not winners
        assert repairs == [('108575009',1720,3)]
    finally:
        lookup.close()


def test_restarts_and_repairs_wrong_legacy_native_winner_and_duration_without_moving_current_match(tmp_path):
    from observer_assist.hud_match_backup import MatchBackup
    from observer_assist.panorama_hud_mode import PanoramaTelemetryServer
    from stat_manager.history import HistoryStore
    path = tmp_path / 'old-hud.sqlite'
    dsm = HistoryStore(tmp_path / 'old-dsm.sqlite')
    teams = [{'side': 2, 'players': [{'name': 'Ada', 'heroId': 3}]},
             {'side': 3, 'players': [{'name': 'Ben', 'heroId': 5}]}]
    with MatchBackup(path, interval=0) as backup:
        backup.observe(final(teams=teams, gameClock='28:50', winningSide=2, sampledAt=2000), '108575009')
        backup.flush()
        dsm.ingest_game_final_matches(backup.game_final_record('108575009')['records'])
    assert dsm.matches()[0]['winning_side'] == 2
    calls = []
    def fetch(ident):
        calls.append(ident)
        return response(ident, duration_s=1720, winning_team=1)
    backup = MatchBackup(path, interval=0)
    server = PanoramaTelemetryServer(port=0, match_backup=backup, winner_metadata=fetch)
    try:
        server.publish({'matchId':'108575010','gameClock':'01:05','teams':teams,'sampledAt':3000},match_id='108575010')
        until(lambda: backup.game_final_record('108575009')['records'][0]['snapshot'].get('matchBinding')=='official-match-metadata')
        dsm.ingest_game_final_matches(backup.game_final_record('108575009')['records'])
        rows = dsm.matches()
        assert len(rows)==1 and rows[0]['winning_side']==3 and rows[0]['duration_seconds']==1720
        assert server.telemetry['matchId']=='108575010' and not server.telemetry.get('matchEnded')
        assert calls==['108575009']
    finally:
        server.close()
        dsm.close()


def test_bound_terminal_late_winner_preserves_first_end_clock(tmp_path):
    from observer_assist.hud_match_backup import MatchBackup
    from observer_assist.panorama_hud_mode import PanoramaTelemetryServer
    teams = [{'side': 2, 'players': [{'name': 'Ada', 'heroId': 3}]},
             {'side': 3, 'players': [{'name': 'Ben', 'heroId': 5}]}]
    backup = MatchBackup(tmp_path/'bound.sqlite', interval=0)
    server = PanoramaTelemetryServer(port=0, match_backup=backup, winner_metadata=lambda ident: response(ident, duration_s=1720, winning_team=1))
    try:
        server.publish(final(teams=teams, gameClock='28:40', terminalGameClock='28:40', terminalSampledAt=2000,
                             matchBinding='native-lifecycle-v2', sampledAt=2000),match_id='108575009')
        def got_winner():
            backup.flush()
            result=backup.game_final_record('108575009')
            return result and result['records'][0]['snapshot'].get('winningSide')==3
        until(got_winner)
        snapshot=backup.game_final_record('108575009')['records'][0]['snapshot']
        assert snapshot['gameClock']=='28:40' and snapshot['matchBinding']=='native-lifecycle-v2'
        server._save_final_winner('108575010',2)
        assert not backup.game_final_record('108575010')
    finally:
        server.close()
