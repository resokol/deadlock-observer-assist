from datetime import datetime, timezone

import pytest


def store(path):
    from stat_manager.history import HistoryStore
    return HistoryStore(path, timezone='Europe/Moscow')


def frame(identifier='10', *, final=True, players=None, winner=2):
    return {'matchId': identifier, 'final': final, 'winningSide': winner, 'gameClock': '20:00',
            'teams': [{'side': 2, 'players': players or [
                {'accountId': 100, 'name': 'Player', 'heroId': 7, 'kills': 6, 'deaths': 2,
                 'assists': 4, 'heroDamage': 20000, 'healing': 1000, 'souls': 24000}]}]}


def test_reopen_and_repeated_live_updates_do_not_duplicate_matches(tmp_path):
    path = tmp_path / 'history.sqlite3'
    db = store(path)
    db.record_match(frame(final=False), observed_at='2026-11-20T12:00:00+03:00', season='Autumn')
    db.record_match(frame(), observed_at='2026-11-20T12:20:00+03:00', season='Autumn')
    db.record_match(frame(), observed_at='2026-11-20T12:21:00+03:00', season='Autumn')
    db.close()
    db = store(path)
    result = db.summary()[0]
    assert result['account_id'] == '100' and result['matches'] == 1 and result['wins'] == 1
    assert result['kda'] == 5 and result['avg_kills'] == 6
    assert result['avg_souls_per_minute'] == 1200
    assert len(db.matches(season='Autumn')) == 1
    db.close()


def test_same_nickname_different_accounts_and_renamed_account_are_distinct(tmp_path):
    db = store(tmp_path / 'history.db')
    db.record_match(frame(players=[{'accountId': 100, 'name': 'same', 'heroId': 7},
                                   {'accountId': 200, 'name': 'same', 'heroId': 8}]))
    db.record_match(frame('11', players=[{'accountId': 100, 'name': 'renamed', 'heroId': 7}]))
    rows = {row['account_id']: row for row in db.summary()}
    assert len(rows) == 2
    assert rows['100']['matches'] == 2 and rows['200']['matches'] == 1
    assert rows['100']['name'] == 'renamed'
    assert set(rows['100']['nicknames']) == {'same', 'renamed'}
    db.close()


def test_unknown_identity_does_not_merge_between_matches_and_can_be_resolved(tmp_path):
    db = store(tmp_path / 'history.db')
    unknown = [{'name': 'same', 'heroId': 7}]
    db.record_match(frame(players=unknown))
    db.record_match(frame('11', players=unknown))
    assert len(db.summary()) == 2
    db.record_match(frame(players=[{**unknown[0], 'accountId': 100}]))
    rows = db.summary()
    assert len(rows) == 2 and sum(row['matches'] for row in rows) == 2
    assert db.summary(account_id='100')[0]['matches'] == 1
    db.close()


def test_inclusive_calendar_dates_season_and_finality(tmp_path):
    db = store(tmp_path / 'history.db')
    db.record_match(frame('1'), season='S1', observed_at='2026-11-19T21:00:00Z')
    db.record_match(frame('2'), season='S1', observed_at='2026-11-20T20:59:59Z')
    db.record_match(frame('3'), season='S2', observed_at='2026-11-20T21:00:00Z')
    db.record_match(frame('4', final=False), season='S1', observed_at='2026-11-20T12:00:00Z')
    assert db.summary(start='2026-11-20', end='2026-11-20', season='S1')[0]['matches'] == 2
    assert db.summary(start='2026-11-20', end='2026-11-20', season='S1', include_incomplete=True)[0]['matches'] == 3
    assert db.summary(season='S2')[0]['matches'] == 1
    assert db.summary(hero_id=8) == []
    with pytest.raises(ValueError):
        db.summary(start='2026-11-22', end='2026-11-20')
    db.close()


def test_unknown_metrics_excluded_and_records_reference_source_match(tmp_path):
    db = store(tmp_path / 'history.db')
    db.record_match(frame('1', players=[{'accountId': 100, 'name': 'p', 'heroDamage': 0,
                                       'healing': 2000, 'kills': 0, 'deaths': 0, 'assists': 0}]))
    db.record_match(frame('2', players=[{'accountId': 100, 'name': 'p', 'heroDamage': 30000,
                                       'healing': None, 'kills': 10, 'deaths': 2, 'assists': 4}]))
    db.record_match(frame('3', winner=3, players=[{'accountId': 100, 'name': 'p',
                                                'heroDamage': None, 'healing': 1000}]))
    row = db.summary()[0]
    assert row['matches'] == 3 and row['wins'] == 2
    assert row['avg_hero_damage'] == 15000 and row['hero_damage_samples'] == 2
    assert row['avg_healing'] == 1500 and row['healing_samples'] == 2
    assert row['max_hero_damage'] == 30000 and row['max_hero_damage_match_id'] == '2'
    assert row['max_healing'] == 2000 and row['max_healing_match_id'] == '1'
    assert row['avg_kills'] == 5 and row['kda'] == 7
    db.close()


def test_final_result_cannot_regress_to_delayed_live_frame(tmp_path):
    db = store(tmp_path / 'history.db')
    db.record_match(frame())
    db.record_match(frame(final=False, players=[{'accountId': 100, 'name': 'Player', 'kills': 1}]))
    assert db.summary()[0]['avg_kills'] == 6
    assert db.summary()[0]['wins'] == 1
    db.close()


def test_final_frame_missing_account_id_keeps_previously_confirmed_identity(tmp_path):
    db = store(tmp_path / 'history.db')
    db.record_match(frame(final=False))
    db.record_match(frame(players=[{'name': 'Player', 'heroId': 7, 'kills': 8}]))
    row = db.summary(account_id=100)[0]
    assert row['matches'] == 1 and row['avg_kills'] == 8
    assert row['avg_hero_damage'] == 20000
    db.close()


def test_partial_roster_with_known_ids_does_not_replace_other_player(tmp_path):
    db = store(tmp_path / 'history.db')
    db.record_match(frame(final=False, players=[
        {'accountId': 100, 'name': 'A', 'heroId': 7, 'kills': 2},
        {'accountId': 200, 'name': 'B', 'heroId': 8, 'kills': 4}]))
    db.record_match(frame(players=[{'accountId': 200, 'name': 'B', 'kills': 6}]))
    rows = {row['account_id']: row for row in db.summary()}
    assert set(rows) == {'100', '200'}
    assert rows['100']['avg_kills'] == 2 and rows['200']['avg_kills'] == 6
    assert db.summary(hero_id=8)[0]['account_id'] == '200'
    db.close()


def test_new_account_in_same_slot_does_not_inherit_prior_hero_or_metrics(tmp_path):
    db = store(tmp_path / 'history.db')
    db.record_match(frame(final=False))
    db.record_match(frame(players=[{'accountId': 200, 'name': 'Other'}]))
    assert db.summary(account_id=200)[0]['avg_hero_damage'] is None
    assert db.summary(account_id=200, hero_id=7) == []
    db.close()


def test_late_identity_resolution_keeps_unknown_players_prior_metrics(tmp_path):
    db = store(tmp_path / 'history.db')
    db.record_match(frame(final=False, players=[{'name': 'A', 'heroId': 7, 'kills': 3}]))
    db.record_match(frame(players=[{'accountId': 100, 'name': 'A', 'heroId': 7}]))
    assert len(db.summary()) == 1
    assert db.summary(account_id=100)[0]['avg_kills'] == 3
    db.close()


def test_duplicate_names_without_hero_do_not_transfer_metrics_to_wrong_known_account(tmp_path):
    db = store(tmp_path / 'history.db')
    db.record_match(frame(final=False, players=[
        {'accountId': 100, 'name': 'Same', 'heroId': 1, 'kills': 2},
        {'accountId': 200, 'name': 'Same', 'heroId': 2, 'kills': 4}]))
    db.record_match(frame(players=[{'name': 'Same', 'kills': 13}]))
    assert db.summary(account_id=100)[0]['avg_kills'] == 2
    assert db.summary(account_id=200)[0]['avg_kills'] == 4
    db.close()


def test_late_account_identity_preserves_earlier_known_hero(tmp_path):
    db = store(tmp_path / 'history.db')
    db.record_match(frame(final=False, players=[{'name': 'A', 'heroId': 7, 'kills': 3}]))
    db.record_match(frame(players=[{'accountId': 100, 'name': 'A'}]))
    assert db.summary(account_id=100, hero_id=7)[0]['avg_kills'] == 3
    db.close()


def test_result_only_snapshot_finalizes_existing_players(tmp_path):
    db = store(tmp_path / 'history.db')
    db.record_match(frame(final=False))
    assert db.summary() == []
    db.record_match({'matchId': '10', 'final': True, 'winningSide': 2, 'teams': []})
    assert db.summary()[0]['wins'] == 1
    db.close()


def test_delayed_final_cannot_change_statistics_or_calendar_date(tmp_path):
    db = store(tmp_path / 'history.db')
    db.record_match({**frame(), 'sampledAt': 2000}, observed_at='2026-11-20T12:00:00+03:00')
    db.record_match({**frame(players=[{'accountId': 100, 'name': 'Player', 'kills': 1}]),
                     'sampledAt': 1000}, observed_at='2026-11-19T12:00:00+03:00')
    rows = db.summary(start='2026-11-20', end='2026-11-20')
    assert rows[0]['avg_kills'] == 6
    assert db.summary(end='2026-11-19') == []
    db.close()


def test_two_connections_do_not_let_older_write_overwrite_newer_stats(tmp_path):
    from threading import Event, Thread
    db = store(tmp_path / 'history.db')
    other = store(tmp_path / 'history.db')
    db.record_match(frame(final=False), observed_at=1000)
    guard_read, newer_started, newer_done = Event(), Event(), Event()
    original = db._db

    class Cursor:
        def __init__(self, cursor):
            self.cursor = cursor

        def fetchone(self):
            value = self.cursor.fetchone()
            guard_read.set()
            assert newer_started.wait(1)
            newer_done.wait(.1)
            return value

    class Connection:
        def __enter__(self):
            original.__enter__()
            return self

        def __exit__(self, *args):
            return original.__exit__(*args)

        def execute(self, sql, params=()):
            cursor = original.execute(sql, params)
            return Cursor(cursor) if sql.startswith('SELECT final, winning_side, result_source, duration_seconds, sampled_at') else cursor

    db._db = Connection()
    errors = []

    def newer():
        try:
            assert guard_read.wait(1)
            newer_started.set()
            other.record_match(frame(players=[{'accountId': 100, 'name': 'Player', 'kills': 10}]),
                               observed_at=3000)
        except Exception as error:
            errors.append(error)
        finally:
            newer_done.set()

    worker = Thread(target=newer)
    worker.start()
    db.record_match(frame(players=[{'accountId': 100, 'name': 'Player', 'kills': 5}]), observed_at=2000)
    worker.join(2)
    assert not worker.is_alive() and not errors
    assert other.summary()[0]['avg_kills'] == 10
    db._db = original
    db.close()
    other.close()


def test_result_only_final_metadata_does_not_need_a_newer_live_sample(tmp_path):
    db = store(tmp_path / 'history.db')
    db.record_match({**frame(final=False), 'sampledAt': 2000})
    db.record_match({'matchId': '10', 'final': True, 'winningSide': 2, 'sampledAt': 1000})
    assert db.summary()[0]['wins'] == 1 and db.summary()[0]['avg_kills'] == 6
    db.close()


def test_operator_can_confirm_correct_and_reopen_a_result(tmp_path):
    db = store(tmp_path / 'history.db')
    db.record_match(frame(final=False))
    assert db.summary() == []
    assert db.set_result('10', winning_side=2)
    assert db.summary()[0]['wins'] == 1
    assert db.matches()[0]['result_source'] == 'operator'
    db.record_match(frame(final=False, players=[{'accountId': 100, 'name': 'Player', 'kills': 1}]))
    assert db.summary()[0]['avg_kills'] == 6
    assert db.set_result('10', winning_side=3)
    assert db.summary()[0]['wins'] == 0
    assert db.set_result('10', final=False)
    assert db.summary() == []
    assert db.matches(include_incomplete=True)[0]['winning_side'] is None
    assert not db.set_result('missing')
    with pytest.raises(ValueError):
        db.set_result('10', winning_side=5)
    db.close()


def test_capture_preserves_operator_outcome_and_provenance_across_source_finals(tmp_path):
    from stat_manager.history_capture import HistoryCapture
    db = store(tmp_path / 'history.db')
    capture = HistoryCapture(db, season='S1')
    capture.observe('match', frame(final=False))
    db.set_result('10', winning_side=2)
    capture.observe('match', {'matchId': '10', 'final': True, 'teams': []})
    result = db.matches()[0]
    assert result['winning_side'] == 2 and result['result_source'] == 'operator'
    db.set_result('10', winning_side=3)
    capture.observe('match', {**frame(), 'sampledAt': 3000})
    result = db.matches()[0]
    assert result['winning_side'] == 3 and result['result_source'] == 'operator'
    assert db.summary()[0]['wins'] == 0
    db.close()


def test_version_one_database_migrates_without_losing_results(tmp_path):
    import sqlite3
    path = tmp_path / 'history.db'
    db = store(path)
    db.record_match(frame())
    db.close()
    with sqlite3.connect(path) as connection:
        connection.execute('ALTER TABLE matches DROP COLUMN result_source')
        connection.execute('PRAGMA user_version=1')
    db = store(path)
    assert db.summary()[0]['avg_kills'] == 6
    assert db.matches()[0]['result_source'] == 'source'
    db.close()


def test_newer_schema_is_not_downgraded(tmp_path):
    import sqlite3
    path = tmp_path / 'history.db'
    with sqlite3.connect(path) as connection:
        connection.execute('PRAGMA user_version=99')
    with pytest.raises(ValueError, match='newer'):
        store(path)
    with sqlite3.connect(path) as connection:
        assert connection.execute('PRAGMA user_version').fetchone()[0] == 99


def test_invalid_match_and_unbounded_numeric_values_are_not_recorded_as_real_stats(tmp_path):
    db = store(tmp_path / 'history.db')
    assert db.record_match({'teams': []}) == 0
    db.record_match(frame(players=[{'accountId': 100, 'name': 'p', 'heroDamage': float('inf'),
                                   'healing': True, 'kills': -1}]))
    row = db.summary()[0]
    assert row['avg_hero_damage'] is row['avg_healing'] is row['avg_kills'] is None
    db.close()


def test_same_match_reconnect_does_not_regress_after_dsm_restart(tmp_path):
    path=tmp_path/'history.db'
    db=store(path)
    active=frame(final=False);active['sampledAt']=1000
    db.record_match(active)
    db.close()
    db=store(path)
    stale=frame(final=False,players=[{'accountId':100,'name':'Player','heroId':7,'kills':0,'souls':0}])
    stale.update(gameClock='00:30',sampledAt=2000)
    assert db.record_match(stale)==0
    saved=db.matches(include_incomplete=True)[0]
    assert saved['duration_seconds']==1200 and saved['players'][0]['kills']==6
    # Actual native terminal flag marks completion but reset labels must not
    # overwrite the previous meaningful match clock/metrics or invent winner.
    db.record_match({'matchId':'10','matchEnded':True,'final':True,'gameClock':'00:00','sampledAt':3000,'teams':[]})
    saved=db.matches()[0]
    assert saved['winning_side'] is None and saved['duration_seconds']==1200
    assert saved['players'][0]['kills']==6
    db.close()


def test_durable_game_final_ingest_recovers_offline_match_without_touching_current_or_local_changes(tmp_path):
    from stat_manager.history_capture import HistoryCapture
    db=store(tmp_path/'history.db')
    capture=HistoryCapture(db,season='Cup')
    capture.observe('match',{**frame('10',final=False),'sampledAt':1000})
    capture.observe('match',{**frame('20',final=False),'sampledAt':2000})
    assert capture.state.match_id=='20' and not db.matches()
    # The collector missed the native end of match 10. No need to switch the
    # active stream away from 20 to ingest an exact-ID archived final.
    terminal={**frame('10',winner=None,players=[{'accountId':100,'name':'Player','heroId':7,'kills':12}]),
              'matchEnded':True,'gameClock':'24:00','sampledAt':1500}
    from time import time
    record={'revision':1,'observedAt':time()+1,'snapshot':terminal}
    assert db.ingest_game_final_matches([record])
    assert capture.state.match_id=='20' and capture.state.final is False
    assert db.matches()[0]['match_id']=='10' and db.matches()[0]['winning_side'] is None
    assert db.matches()[0]['duration_seconds']==1440 and db.matches()[0]['players'][0]['kills']==12
    assert db.matches()[0]['players'][0]['souls']==24000  # omitted metrics preserved
    # Repeated durable archive page is harmless; confirmed report remains once.
    db.ingest_game_final_matches([record])
    assert len(db.matches())==len(db.final_matches())==1
    db.set_result('10',winning_side=3)
    db.ingest_game_final_matches([{**record,'revision':2,'observedAt':record['observedAt']+1,
                                  'snapshot':{**terminal,'winningSide':2}}])
    assert db.matches()[0]['winning_side']==3 and db.final_matches()[0]['snapshot']['winningSide']==2
    db.close()


def test_terminal_reset_does_not_erase_kda_or_add_duplicate_slot(tmp_path):
    db=store(tmp_path/'history.db')
    db.record_match(frame(final=False))
    db.record_match(frame(players=[{'name':'Anonymous ending label','kills':0,'deaths':0,'assists':0}]))
    assert len(db.matches()[0]['players'])==1
    db.record_match(frame(players=[{'accountId':100,'name':'Player','heroId':7,'kills':0,'deaths':0,'assists':0}]))
    p=db.matches()[0]['players'][0]
    assert (p['kills'],p['deaths'],p['assists'])==(6,2,4)
    db.close()


def test_history_capture_coalesces_live_writes_but_flushes_latest_and_final(tmp_path):
    from stat_manager.history_capture import HistoryCapture
    db=store(tmp_path/'history.db')
    capture=HistoryCapture(db,season='S1',minimum_interval=60)
    first=frame(final=False)
    capture.observe('match',first)
    second={**frame(final=False),'sampledAt':2000,'gameClock':'20:01'}
    second['teams'][0]['players'][0]['kills']=7
    assert not capture.observe('match',second)
    assert db.matches(include_incomplete=True)[0]['players'][0]['kills']==6
    assert capture.flush()
    assert db.matches(include_incomplete=True)[0]['players'][0]['kills']==7
    final={**second,'final':True,'winningSide':2,'sampledAt':3000}
    assert capture.observe('match',final)
    assert db.matches()[0]['winning_side']==2
    db.close()


def test_objective_damage_survives_automatic_zero_and_new_match_starts_at_zero(tmp_path):
    db=store(tmp_path/'objectives.db')
    player={'accountId':123,'name':'Player','heroId':79,'objectiveDamage':1947}
    try:
        db.record_match(frame('152367900',final=False,players=[player]))
        db.record_match(frame('152367900',final=False,players=[{**player,'objectiveDamage':0}]))
        db.record_match(frame('152367900',final=True,players=[{**player,'objectiveDamage':0}]))
        db.record_match(frame('152367901',final=False,players=[{**player,'objectiveDamage':0}]))
        result={r['match_id']:r for r in db.matches(include_incomplete=True)}
        assert result['152367900']['players'][0]['objective_damage']==1947
        assert result['152367901']['players'][0]['objective_damage']==0
    finally:db.close()


def test_investment_and_build_details_survive_restart_and_partial_updates(tmp_path):
    from contextlib import closing
    from observer_assist.tournaments import confirmed_player_extras
    path = tmp_path/'stat.db'
    data = frame(final=False,winner=None)
    row = data['teams'][0]['players'][0]
    row.update(ownedItemIds=[14,27],nativeInvestment=dict(weapon=10000,vitality=0,spirit=3300),
               estimatedInvestment=dict(weapon=6400,vitality=0,spirit=1600),
               abilitySlots=[dict(index=3,level=2)],purchaseHistory=[dict(id='buy',itemId=27,gameSeconds=1199)],
               loadout=[dict(id=14,slot=4)])
    expected = confirmed_player_extras(row)
    with closing(store(path)) as db:
        db.record_match(data)
        db.record_match(frame(final=False,winner=None))
    with closing(store(path)) as db:
        _, teams = db.saved_live_players('10')
        recorded = teams[2][0]
        assert recorded['ownedItemIds']==[14,27]
        for key in ('nativeInvestment','estimatedInvestment','abilitySlots','purchaseHistory','loadout'):
            assert recorded[key]==expected[key]
            assert db.matches(include_incomplete=True)[0]['players'][0][key]==expected[key]


def test_live_full_roster_detaches_only_warmup_placeholders(tmp_path):
    db = store(tmp_path/'history.db')
    db.record_match(frame(final=False, players=[dict(name='last',heroId=20,kills=0,souls=600)]))
    rows = [dict(side=s,players=[dict(name='last' if i==5 and s==2 else f'p{s}-{i}',
            heroId=s*10+i+1,accountId=s*100+i,souls='2k') for i in range(6)]) for s in (2,3)]
    db.record_match(dict(frame(final=False),teams=rows))
    assert db._db.execute('select count(*) from player_results').fetchone()[0]==12
    archived = db.unidentified_results('10')
    assert len(archived)==1 and archived[0]['player']['souls']==600
    db.close()


def test_capture_resumes_live_map_after_spectator_returns(tmp_path):
    from stat_manager.history_capture import HistoryCapture
    db = store(tmp_path / 'history.sqlite3')
    capture = HistoryCapture(db, season='')
    def live(mid, clock, stamp):
        return dict(frame(mid,final=False,winner=None), gameClock=clock, sampledAt=stamp,
                    matchBinding='native-lifecycle-v2',nativeMatchLive=True,matchEnded=False,status='live')
    first = live('153689658','11:49',1000)
    other = live('153688630','13:26',2000)
    back = live('153689658','16:43',3000)
    assert capture.observe('match',first)
    assert capture.observe('match',other)
    for invalid in (dict(back,sampledAt=1500),dict(back,gameClock='11:48'),dict(back,nativeMatchLive=False),
                    dict(back,matchBinding=None),dict(back,final=True),dict(back,teams=[])):
        assert not capture.observe('match',invalid)
        assert capture.state.match_id==other['matchId']
    stale = dict(back,teams=[dict(side=2,players=[dict(name='placeholder',heroId=2)])])
    oversized = dict(back, teams=[dict(side=2, players=back['teams'][0]['players']*7)])
    for invalid in (stale, oversized):
        assert not capture.observe('match',invalid)
        assert capture.state.match_id == other['matchId']
    assert capture.observe('match',back)
    assert capture.state.match_id==first['matchId']
    assert capture.state.clock==1003
    saved = {r['match_id']: r['duration_seconds'] for r in db.matches(include_incomplete=True)}
    assert saved == {'153689658':1003, '153688630':806}
    assert not capture.observe('match',other)
    db.close()
