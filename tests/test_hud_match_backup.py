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
                {'name': 'Игра', '_accountId': 11, 'heroId': 9, 'kills': 4, 'deaths': 3, 'souls': '12k', 'netWorth': 12345,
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
        assert matches[0]['players'][0]['souls'] == 12345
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
        assert db.execute('PRAGMA user_version').fetchone()[0] == 7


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


def test_game_final_archive_sync_is_native_only_idempotent_and_durable(tmp_path):
    from observer_assist.match_stats import StatsLanServer
    from stat_manager.stat_manager import final_matches_endpoint, get_final_matches_page, poll_final_matches
    from urllib.error import HTTPError
    from pytest import raises

    hud_path, dsm_path = tmp_path / 'hud.sqlite3', tmp_path / 'dsm.sqlite3'
    with MatchBackup(hud_path, interval=60) as backup:
        backup.observe(frame(), '12345')
        backup.observe(frame(), '65432')
        backup.confirm_results({'65432': 3})
        backup.flush()
        assert backup.game_final_page()['records'] == []
        # A genuine game end may arrive without the roster and without winner.
        backup.observe({'matchEnded': True, 'gameClock': '11:00', 'sampledAt': 2000}, '12345')
        backup.flush()
        page = backup.game_final_page()
        assert len(page['records']) == 1
        snapshot = page['records'][0]['snapshot']
        assert snapshot['matchId'] == '12345' and snapshot['matchEnded'] is True
        assert snapshot['winningSide'] is None
        assert snapshot['teams'][0]['players'][0]['name'] == 'Игра'
        assert snapshot['gameClock'] == '11:00'
        assert backup.match('12345')['snapshot']['matchEnded'] is True
        backup.confirm_results({'12345': 3})
        backup.flush()
        assert backup.game_final_page() == page

    # The source remains available after stopping/restarting the HUD.
    with MatchBackup(hud_path, interval=60) as backup:
        def read(query):
            from observer_assist.match_stats import final_match_cursor
            return backup.game_final_page(final_match_cursor(query))
        server = StatsLanServer('127.0.0.1', 'example-token', lambda: {}, port=0, final_match_page=read)
        store = HistoryStore(dsm_path)
        try:
            url = final_matches_endpoint(server.url)
            with raises(HTTPError) as denied:
                get_final_matches_page(url.replace('example-token', 'wrong-token'))
            assert denied.value.code == 403
            page = get_final_matches_page(url)
            from threading import Event, Thread
            stopped, received = Event(), Event()
            def sink(records):
                store.save_final_matches(records)
                received.set()
            worker = Thread(target=poll_final_matches, args=(url, sink, stopped), daemon=True)
            worker.start()
            try:
                assert received.wait(5)
            finally:
                stopped.set()
                worker.join(5)
            assert len(store.final_matches()) == 1
            assert store.save_final_matches(page['records']) == 0
            assert store.matches(include_incomplete=True) == []
            cursor = page['nextCursor']
            assert get_final_matches_page(url, cursor)['records'] == []
            # An older replay cannot overwrite final data; later telemetry can enrich.
            backup.observe(frame('10:30', 3000), '12345')
            backup.flush()
            assert get_final_matches_page(url, cursor)['records'] == []
            teams = [{'side': 2, 'players': [{'name': 'Игра', '_accountId': 11, 'heroId': 9, 'kills': 7}]}]
            backup.observe(frame('11:00', 4000, teams), '12345')
            backup.flush()
            page = get_final_matches_page(url, cursor)
            assert store.save_final_matches(page['records']) == 1
            assert store.final_matches()[0]['snapshot']['winningSide'] is None
            assert store.final_matches()[0]['snapshot']['teams'][0]['players'][0]['kills'] == 7
            cursor = page['nextCursor']
            backup.observe({'matchEnded': True, 'winningSide': 2}, '12345')
            backup.flush()
            page = get_final_matches_page(url, cursor)
            assert store.save_final_matches(page['records']) == 1
            assert store.final_matches()[0]['snapshot']['winningSide'] == 2
        finally:
            server.close()
            store.close()
    restored = HistoryStore(dsm_path)
    try:
        assert len(restored.final_matches()) == 1
        assert restored.final_matches()[0]['snapshot']['winningSide'] == 2
        assert restored.matches(include_incomplete=True) == []
    finally:
        restored.close()



def test_final_collector_resets_cursor_on_archive_recreation(monkeypatch):
    from stat_manager import stat_manager as collector
    from threading import Event
    stop = Event()
    requests, saved = [], []

    def get_page(url, after):
        requests.append(after)
        ids = ['a' * 32, 'b' * 32, 'b' * 32]
        records = [] if len(requests) == 2 else [{'revision': 1}]
        return {'version': 1, 'archiveId': ids[len(requests)-1],
                'nextCursor': 1 if records else after, 'records': records}

    def save(records):
        saved.extend(records)
        if len(saved) == 2:
            stop.set()

    monkeypatch.setattr(collector, 'get_final_matches_page', get_page)
    collector.poll_final_matches('http://127.0.0.1:5000/api/v1/final-matches', save, stop)
    assert requests == [0, 1, 0]
    assert len(saved) == 2


def test_tournament_snapshot_retains_verified_roster_through_native_only_end(tmp_path):
    from observer_assist.panorama_hud_mode import PanoramaTelemetryServer
    from observer_assist.tournaments import TournamentStore
    from copy import deepcopy

    initial = frame('20:00', 1000)
    backup = MatchBackup(tmp_path/'hud-history.sqlite')
    server = PanoramaTelemetryServer(port=0, match_backup=backup)
    try:
        server.publish(initial, match_id='148037787')
        # Later native roster arrives while SourceTV is unavailable: exact same
        # players, no account IDs, then only one side and final flag.
        native = deepcopy(initial)
        native.update(gameClock='20:01', sampledAt=2000)
        for team in native['teams']:
            for player in team['players']:
                player.pop('_accountId', None)
                player['accountId'] = 0
        server.publish(native, match_id='148037787')
        current = server.tournament_match()
        assert current['teams'][0]['players'][0]['_accountId'] == 11
        server.publish({'matchEnded': True, 'gameClock':'20:02', 'sampledAt':3000,
                        'teams':[native['teams'][0]]}, match_id='148037787')
        current = server.tournament_match()
        assert current['matchEnded'] is True and len(current['teams']) == 2
        assert current['teams'][1]['players'][0]['_accountId'] == 21
        backup.flush()
        final = backup.game_final_record('148037787')['records'][0]['snapshot']
        assert final['matchEnded'] is True and final['winningSide'] is None
        assert len(final['teams']) == 2
        with TournamentStore(tmp_path/'tournaments.sqlite') as tournament:
            tid = tournament.create('Cup')
            left = tournament.add_team(tid,'A')
            right = tournament.add_team(tid,'B')
            for side, target, ids in ((2,left,[11,12]),(3,right,[21])):
                for account in ids:
                    tournament.add_player_by_account(tid,target,account)
            assert tournament.import_match(tid,current,left=left,right=right) == (left,right,0)
            attempt = tournament.stage_result(tid,left,right,2,current)
            assert tournament.commit_attempt(attempt) == '148037787'
        server.publish(native, match_id='148037788')
        assert server.tournament_match()['matchId'] == '148037788'
        assert '_accountId' not in server.tournament_match()['teams'][0]['players'][0]
    finally:
        server.close()
        backup.close()


def test_same_match_unique_hero_and_observed_slot_retains_renamed_player_not_ambiguous():
    from observer_assist.hud_match_backup import merge_tournament_observation
    from copy import deepcopy
    before=frame('10:00',1000)
    before['teams'][0]['players'][0]['portraitX']=100
    current=deepcopy(before); current['gameClock']='10:01'; current['sampledAt']=2000
    incoming=current['teams'][0]['players'][0]
    incoming.pop('_accountId')
    incoming['name']='Renamed'
    merged=merge_tournament_observation(merge_tournament_observation(None,before,'123'),current,'123')
    assert merged['teams'][0]['players'][0]['name']=='Renamed'
    assert merged['teams'][0]['players'][0]['_accountId']==11
    # A different observed slot must never inherit the account simply by hero.
    incoming['portraitX']=200
    unmatched=merge_tournament_observation(merge_tournament_observation(None,before,'123'),current,'123')
    assert all(p.get('_accountId')!=11 for t in unmatched['teams'] for p in t['players']
               if p and p['name']=='Renamed')


def test_spectator_disconnect_reentry_same_match_retains_roster_and_actual_native_final(tmp_path):
    from copy import deepcopy
    path=tmp_path/'history.sqlite'
    backup=MatchBackup(path)
    bridge=PanoramaTelemetryServer(port=0,match_backup=backup)
    try:
        initial=frame('20:00',1000)
        bridge.publish(initial,match_id='12345')
        bridge.publish(None,match_id=None)
        assert bridge.tournament_match() is None
        assert bridge.stats()['status']=='waiting' and not bridge.stats().get('final')
        backup.flush()
        assert backup.game_final_index()==[]
        # Re-entry may first produce a rewound clock and a partial native
        # scoreboard without account identity; same Match ID is not a new game.
        partial=frame('00:15',2000,[{'side':2,'players':[{'name':'Игра','heroId':9,'kills':0}]}])
        bridge.publish(partial,match_id='12345')
        recovered=bridge.tournament_match()
        assert recovered['gameClock']=='20:00'
        assert recovered['teams'][0]['players'][0]['_accountId']==11
        assert len(recovered['teams'])==2
        resumed=frame('23:00',3000,[{'side':2,'players':[{'name':'Игра','heroId':9,'kills':9}]}])
        bridge.publish(resumed,match_id='12345')
        bridge.publish({'matchEnded':True,'gameClock':'00:00','sampledAt':4000,'teams':[]},match_id='12345')
        assert bridge.stats()['matchId']=='12345' and bridge.stats()['matchEnded'] is True
        assert bridge.stats()['final'] is True and bridge.stats().get('winningSide') is None
        backup.flush()
        records=backup.game_final_page()['records']
        assert len(records)==1
        snap=records[0]['snapshot']
        assert snap['gameClock']=='23:00' and snap['winningSide'] is None
        assert snap['teams'][0]['players'][0]['kills']==9
        assert snap['teams'][0]['players'][0]['_accountId']==11
    finally:
        bridge.close();backup.close()


def test_intermediate_updates_alt2_alt7_without_final_or_duplicate_and_survives_restart(tmp_path):
    from observer_assist.tournaments import TournamentStore,TournamentHistory
    path=tmp_path/'history.sqlite'
    with TournamentStore(tmp_path/'cup.sqlite') as store:
        tid=store.create('Cup');left=store.add_team(tid,'Alpha');right=store.add_team(tid,'Beta')
        for side,team,people in ((2,left,[(11,'Игpа'),(12,'Other')]),(3,right,[(21,'Opponent')])):
            for account,name in people:store.add_player_by_account(tid,team,account)
        snap=frame('20:00',1000)
        snap['teams'][0]['players'][0].update(assists=2,heroDamage=3200)
        ctx=TournamentHistory(store.get(tid),left,right)
        backup=MatchBackup(path)
        bridge=PanoramaTelemetryServer(port=0,match_backup=backup)
        try:
            bridge.set_tournament_history(ctx)
            bridge.set_hero_history_enabled(True)
            bridge.publish(snap,match_id='148000001')
            assert bridge.tournament_analytics()['matches']==0
            assert bridge.queue_intermediate_match()
            r=bridge.tournament_analytics()
            assert r['matches']==0 and r['intermediateMatches']==1
            assert r['leaders']['heroDamage'][0]['value']==3200
            assert r['records']['heroDamage']['provisional'] is True
            assert r['records']['shortestMatch'] is None
            p=bridge.hero_stats()['teams'][0]['players'][0]['history']
            assert p['matches']==0 and p['intermediateSamples']==1 and p['avgHeroDamage']==3200 and p['winRate'] is None
            newer=frame('21:00',2000);newer['teams'][0]['players'][0]['heroDamage']=5000
            bridge.publish(newer,match_id='148000001')
            assert bridge.queue_intermediate_match()
            assert bridge.tournament_analytics()['leaders']['heroDamage'][0]['value']==5000
            assert bridge.tournament_analytics()['intermediateMatches']==1
            assert store.get(tid)['matches']==[] and not backup.game_final_page()['records']
            assert len(backup.intermediate_page()['records'])==2
        finally: bridge.close();backup.close()
        backup=MatchBackup(path);bridge=PanoramaTelemetryServer(port=0,match_backup=backup)
        try:
            bridge.set_tournament_history(ctx);bridge.set_hero_history_enabled(True)
            assert bridge.tournament_analytics()['leaders']['heroDamage'][0]['value']==5000
            bridge.publish(newer,match_id='148000001')
            final=frame('22:00',3000,matchEnded=True,winningSide=2)
            final['teams'][0]['players'][0]['heroDamage']=6500
            bridge.publish(final,match_id='148000001');backup.flush()
            assert bridge.tournament_analytics()['leaders']['heroDamage'][0]['value']==6500
            observation=bridge.tournament_match()
            store.record(tid,left,right,2,observation)
            bridge.set_tournament_history(TournamentHistory(store.get(tid),left,right))
            r=bridge.tournament_analytics()
            assert r['matches']==1 and 'intermediateMatches' not in r
            assert r['leaders']['heroDamage'][0]['value']==6500
        finally:bridge.close();backup.close()


def test_alt2_alt7_use_credited_series_final_without_changing_registration_or_score(tmp_path):
    from observer_assist.tournaments import TournamentStore,TournamentHistory
    from observer_assist.broadcast_competition import CompetitionCalendar,resolve_series
    path=tmp_path/'history.sqlite'
    with TournamentStore(tmp_path/'cup.sqlite') as store, MatchBackup(path) as backup:
        tid=store.create('Cup')
        a,b=[store.add_team(tid,n) for n in ('A','B')]
        for team,account in ((a,21),(b,11)):
            store.add_player_by_account(tid,team,account)
        cal=CompetitionCalendar(store)
        series=cal.add_series(tid,a,b,3,label='P1')
        cal.activate(tid,series)
        mid='180022'
        cal.observe(tid,mid,b,a)
        snap=frame(matchId=mid,matchEnded=True,final=True,winningSide=3,
                   finalEvidence='native-visible-match-end',matchBinding='native-lifecycle-v2')
        snap['teams'][1]['players'][0].update(heroDamage=4000,ownedItemIds=[],inventoryGameSeconds=11,
            lastSeenInventory={'gameSeconds':569,'ids':[300,401]})
        backup.observe(snap,mid)
        backup.flush()
        bridge=PanoramaTelemetryServer(port=0,match_backup=backup)
        try:
            bridge.set_tournament_history(TournamentHistory(store.get(tid),b,a))
            assert bridge.tournament_analytics()['matches']==0
            assert cal.record_team_result(tid,b,a,snap)
            saved=store.get(tid)
            from observer_assist.tournaments import series_final_history
            from observer_assist.tournament_analytics import tournament_analytics
            with MatchBackup(tmp_path/'before-archive.sqlite') as waiting:
                summary = tournament_analytics(series_final_history(TournamentHistory(saved,b,a), waiting).data)
                assert summary['matches'] == 1 and not summary['players']
                assert {r['name']:r['wins'] for r in summary['teams']} == {'A':1,'B':0}
            for _ in range(2):
                bridge.set_tournament_history(TournamentHistory(saved,b,a))
                report=bridge.tournament_analytics()
                assert report['matches']==1 and report['playerSamples']==3
                assert {r['name']:r['wins'] for r in report['teams']}=={'A':1,'B':0}
                assert report['buildSamples']==1
            bridge.set_hero_history_enabled(True)
            bridge.publish(frame(selected={'player':'Opponent','side':3}),match_id='180023')
            stats=bridge.hero_stats()['teams']
            assert stats[0]['players'][1]['history']['winRate']==0
            assert stats[1]['players'][0]['history']['avgHeroDamage']==4000
            assert stats[1]['players'][0]['history']['winRate']==1
            card = bridge.player_card()['player']
            assert card['history']['avgHeroDamage'] == report['leaders']['heroDamage'][0]['value'] == 4000
            assert card['history']['winRate'] == 1
            assert saved==store.get(tid) and saved['matches']==[]
            assert resolve_series(saved)[0]['total']==[1,0]
            store.add_player_by_account(tid,b,12)
            store.record(tid,b,a,3,snap)
            cal.merge_results(tid)
            bridge.set_tournament_history(TournamentHistory(store.get(tid),b,a))
            assert bridge.tournament_analytics()['matches']==1
            assert resolve_series(store.get(tid))[0]['total']==[1,0]
        finally:
            bridge.close()


def test_overlay_checkpoint_query_keeps_latest_per_match_even_after_many_checkpoints(tmp_path):
    path=tmp_path/'checkpoints.sqlite3'
    with MatchBackup(path) as backup:
        with connect(path) as db:
            for i in range(205):
                mid='111' if i==0 else '222'
                doc={'matchId':mid,'sampledAt':i,'overlayCheckpoint':{'tournamentId':'cup'}}
                db.execute('INSERT INTO hud_checkpoints(match_id,digest,observed_at,payload) VALUES(?,?,?,?)',
                           (mid,str(i),i,json.dumps(doc)))
        result={p['matchId']:p['sampledAt'] for p in backup.overlay_checkpoints('cup')}
        assert result=={'111':0,'222':204}
        with connect(path) as db:
            assert any('hud_checkpoint_tournament' in row[1] for row in db.execute("PRAGMA index_list('hud_checkpoints')"))


def test_clear_archive_keeps_live_and_new_matches_and_source_backup(tmp_path):
    with MatchBackup(tmp_path/'history.sqlite3') as backup:
        backup.observe(frame(matchEnded=True, winningSide=2), '123')
        backup.observe(frame(), '124')
        backup.flush()
        assert len(backup.matches()) == 2 and backup.game_final_record('123')
        result = backup.clear_history(confirmed=True, keep_match='124')
        assert Path(result['backupPath']).is_file()
        assert result['affected'] == 1
        assert [r['match_id'] for r in backup.matches()] == ['124']
        assert backup.match('123') is None and not backup.game_final_page()['records']
        assert backup.game_final_record('123') is None
        backup.observe(frame(matchEnded=True, winningSide=2), '123')
        backup.observe(frame(matchEnded=True, winningSide=3), '125')
        backup.flush()
        assert {r['match_id'] for r in backup.matches()} == {'124','125'}
        assert [r['matchId'] for r in (v['snapshot'] for v in backup.game_final_page()['records'])] == ['125']
        with connect(result['backupPath']) as db:
            assert db.execute("SELECT COUNT(*) FROM matches").fetchone()[0] == 2


def test_delayed_souls_are_timestamped_in_both_stores_and_never_promoted_to_final(tmp_path):
    from stat_manager.hud_feed import HudReader
    from stat_manager.history_capture import HistoryCapture
    from observer_assist.hud_kda import fill_kda
    mid = '153624543'
    teams = [dict(side=s,players=[dict(name=f'{s}-{i}',accountId=s*100+i,heroId=s*10+i,
             souls='4.2k',kills=0,deaths=0,assists=0) for i in range(6)]) for s in (2,3)]
    live = frame('6:36',teams=teams,matchId=mid,status='live')
    kill = dict(id='session:feed:1',kind='kill',gameClock='6:32',actor='2-0',actorSide=2,target='3-0',targetSide=3)
    live['events'] = [kill,kill]
    relay = dict(matchId=mid,gameSeconds=364.3125,players=[
        dict(**p,team=t['side'],netWorth=4217+i) for t in teams for i,p in enumerate(t['players'])])
    result = fill_kda(live,[relay])
    assert result['teams'][0]['kills'] == 1
    assert result['teams'][1]['players'][0]['deaths'] == 1
    assert result['teams'][0]['players'][0]['souls'] == '4.2k'
    assert 'lastSeenSouls' not in fill_kda(live,[dict(relay,matchId='999')])['teams'][0]['players'][0]
    with MatchBackup(tmp_path/'hud.db') as backup:
        server = PanoramaTelemetryServer(port=0, match_backup=backup)
        try:
            server.publish(result, match_id=mid)
            packet = json.load(urlopen(server.url+'/api/v1/stats/all'))
        finally:
            server.close()
    from contextlib import closing
    with closing(HistoryStore(tmp_path/'stat.db')) as store:
        feed = HudReader().read('hud',packet)
        assert HistoryCapture(store,season='').observe('match',feed)
        for file in ('hud.db','stat.db'):
            with connect(tmp_path/file) as db:
                rows = db.execute('select souls,souls_game_seconds from player_results order by identity').fetchall()
                assert rows == [(4217+i,364.3125) for i in range(6)] * 2
        store.record_match(dict(feed,final=True,matchEnded=True))
        assert not store._db.execute('select count(souls) from player_results').fetchone()[0]
