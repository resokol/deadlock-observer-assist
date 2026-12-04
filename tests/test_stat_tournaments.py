from stat_manager.history import HistoryStore
from stat_manager.history_capture import HistoryCapture


def frame(match_id, amber, sapphire, winner=2):
    def player(account, kills):
        return {'accountId': account, 'name': f'Player {account}', 'kills': kills,
                'deaths': 2, 'assists': 1, 'heroDamage': 500 * kills}
    return {'matchId': match_id, 'final': True, 'winningSide': winner, 'teams': [
        {'side': 2, 'players': [player(amber, 6)]}, {'side': 3, 'players': [player(sapphire, 2)]}]}


def test_tournament_summary_and_head_to_head_ignore_ordinary_matches(tmp_path):
    db = HistoryStore(tmp_path / 'history.db')
    event = db.save_tournament('December')
    x = db.save_team(event, 'X', ['100'])
    y = db.save_team(event, 'Y', ['200', '201'])
    z = db.save_team(event, 'Z', ['300'])
    db.record_match(frame('1', 100, 200), tournament_id=event)
    db.record_match(frame('2', 200, 100, winner=3), tournament_id=event)
    db.record_match(frame('3', 300, 100, winner=3), tournament_id=event)
    db.record_match(frame('4', 100, 200))
    all_players = {p['account_id']: p for p in db.summary(tournament_id=event)}
    assert {key: value['matches'] for key, value in all_players.items()} == {'100': 3, '200': 2, '300': 1}
    assert all_players['100']['team_names'] == ['X']
    pair = {'tournament_id': event, 'team_id': y, 'opponent_id': x}
    assert [m['match_id'] for m in db.matches(**pair)] == ['1', '2']
    assert [m['winner_team'] for m in db.matches(**pair)] == ['X', 'X']
    teams = {t['team_id']: t for t in db.team_summary(**pair)}
    assert teams[x]['wins'] == 2 and teams[x]['matches'] == 2
    assert teams[y]['wins'] == 0 and teams[y]['matches'] == 2
    assert z not in teams
    assert [p['account_id'] for p in db.summary(tournament_id=event, team_id=x)] == ['100']
    assert [t['team_id'] for t in db.team_summary(tournament_id=event, team_id=x)] == [x]
    assert {m['match_id'] for m in db.matches(tournament_id=0)} == {'4'}
    db.close()


def test_capture_context_applies_to_new_matches_and_bulk_corrections_persist(tmp_path):
    path = tmp_path / 'history.db'
    db = HistoryStore(path)
    event = db.save_tournament('December')
    x = db.save_team(event, 'X', ['100'])
    y = db.save_team(event, 'Y', ['200', '201'])
    context = 0
    capture = HistoryCapture(db, season='', tournament_provider=lambda: context)
    capture.observe('match', {**frame('1', 100, 200), 'final': False})
    context = event
    capture.observe('match', frame('1', 100, 200))
    capture.observe('match', frame('2', 100, 200))
    assert [m['match_id'] for m in db.matches(tournament_id=event)] == ['2']
    db.assign_matches(['1', '2'], event, amber_team_id=y, sapphire_team_id=x)
    db.record_match(frame('2', 100, 200), tournament_id=event)
    db.close()
    db = HistoryStore(path)
    assert [m['winner_team'] for m in db.matches(tournament_id=event)] == ['Y', 'Y']
    db.assign_matches(['2'], 0)
    db.record_match(frame('2', 100, 200), tournament_id=event)
    assert [m['match_id'] for m in db.matches(tournament_id=event)] == ['1']
    db.close()


def test_team_detection_waits_for_accounts_and_rejects_conflicting_roster(tmp_path):
    db = HistoryStore(tmp_path / 'history.db')
    event = db.save_tournament('December')
    x = db.save_team(event, 'X', ['100'])
    y = db.save_team(event, 'Y', ['200', '201'])
    draft = frame('1', 100, 200)
    del draft['teams'][1]['players'][0]['accountId']
    db.record_match({**draft, 'final': False}, tournament_id=event)
    assert db.matches(tournament_id=event, include_incomplete=True)[0]['sapphire_team_id'] is None
    db.record_match(frame('1', 100, 200))
    assert db.matches(tournament_id=event)[0]['sapphire_team_id'] == y
    bad = frame('2', 100, 200)
    bad['teams'][0]['players'].append({'accountId': '201', 'name': 'Extra'})
    db.record_match(bad, tournament_id=event)
    assert db.matches(tournament_id=event)[-1]['amber_team_id'] is None
    db.record_match({**frame('3', 100, 200), 'final': False}, tournament_id=event)
    bad['matchId'] = '3'
    db.record_match(bad)
    assert db.matches(tournament_id=event)[-1]['amber_team_id'] is None
    import pytest
    with pytest.raises(ValueError):
        db.save_team(event, 'Duplicate', ['100'])
    with pytest.raises(ValueError):
        db.assign_matches(['1', 'unknown'], event, amber_team_id=y, sapphire_team_id=x)
    assert db.matches(tournament_id=event)[0]['amber_team_id'] == x
    db.close()


def test_tournament_export_route_keeps_pair_and_data_family_stable(tmp_path):
    import json
    from urllib.error import HTTPError
    from urllib.request import urlopen

    import pytest
    from stat_manager.network_export import start_export
    from stat_manager.tournament_exports import export_id, tournament_table

    db = HistoryStore(tmp_path / 'history.db')
    event = db.save_tournament('December')
    x = db.save_team(event, 'X', ['100'])
    y = db.save_team(event, 'Y', ['200'])
    db.record_match(frame('1', 100, 200), tournament_id=event)
    store_lookup = lambda key: tournament_table(db, key)
    profile = export_id(event, 'teams', y, x)
    assert profile == export_id(event, 'teams', x, y)
    server = start_export('127.0.0.1/8', 'test-token', lambda: {'sources': {}}, port=0,
                          history_profile=store_lookup)
    try:
        with urlopen(server.profile_url(profile), timeout=5) as response:
            data = json.load(response)
        assert [(row['name'], row['wins']) for row in data] == [('X', 1), ('Y', 0)]
        with urlopen(server.profile_url(export_id(event, 'players'), 'csv'), timeout=5) as response:
            import csv
            from io import StringIO
            rows = list(csv.DictReader(StringIO(response.read().decode('utf-8'))))
            assert rows[0]['name'] == 'Player 100'
            assert json.loads(rows[0]['team_names']) == ['X']
        with urlopen(server.profile_url(export_id(event,'broadcast')), timeout=5) as response:
            all_rows=json.load(response)
        assert any(r['record_type']=='match_record' and r['metric']=='hero_damage' for r in all_rows)
        with urlopen(server.profile_url(export_id(event,'broadcast'),'csv'), timeout=5) as response:
            assert 'record_type,section,tournament_id' in response.read().decode('utf-8')
        with pytest.raises(HTTPError) as error:
            urlopen(server.profile_url(profile).replace('test-token', 'wrong'), timeout=5)
        assert error.value.code == 403
    finally:
        server.close()
        db.close()


def test_upgrade_from_v2_keeps_existing_games_and_can_assign_them(tmp_path):
    import sqlite3

    path = tmp_path / 'history.db'
    db = HistoryStore(path)
    db.record_match(frame('1', 100, 200), season='December')
    db.set_result('1', winning_side=3)
    db.close()
    with sqlite3.connect(path) as connection:
        for table in ('tournament_matches', 'tournament_rosters', 'tournament_teams', 'tournaments'):
            connection.execute(f'DROP TABLE {table}')
        connection.execute('PRAGMA user_version=2')
    db = HistoryStore(path)
    assert db.matches(tournament_id=0)[0]['result_source'] == 'operator'
    event = db.save_tournament('December Open')
    x = db.save_team(event, 'X', ['76561197960265828'])
    y = db.save_team(event, 'Y', ['200'])
    db.assign_matches(['1'], event)
    assert db.matches(tournament_id=event)[0]['winner_team'] == 'Y'
    assert db.matches(tournament_id=0) == []
    assert {row['team_id'] for row in db.team_summary(tournament_id=event)} == {x, y}
    db.close()

def test_unified_tournament_export_final_only_and_live_updates(tmp_path):
    from stat_manager.tournament_exports import tournament_table, export_id
    from stat_manager.export_profiles import profile_rows
    db=HistoryStore(tmp_path/'all.db')
    event=db.save_tournament('Cup')
    db.save_team(event,'X',['100']);db.save_team(event,'Y',['200'])
    db.record_match(frame('1',100,200),tournament_id=event)
    db.record_match({**frame('2',100,200),'final':False},tournament_id=event)
    db.record_match(frame('3',100,200))
    ident=export_id(event,'broadcast')
    rows=profile_rows(*tournament_table(db,ident))
    assert {r['match_id'] for r in rows if r['record_type']=='match'}=={'1'}
    assert next(r for r in rows if r['record_type']=='match_record' and r['metric']=='hero_damage')['value']==3000
    assert next(r for r in rows if r['record_type']=='player' and r['account_id']=='100')['total_kills']==6
    assert not any(r['metric']=='best_kill_streak_observed' for r in rows)
    db.record_match(frame('2',100,200),tournament_id=event)
    assert next(r for r in profile_rows(*tournament_table(db,ident)) if r['record_type']=='tournament')['matches']==2
    db.close()


def test_separate_final_and_season_broadcast_tables(tmp_path):
    from stat_manager.tournament_exports import tournament_table, season_export_id
    from stat_manager.export_profiles import profile_rows
    db=HistoryStore(tmp_path/'export.db')
    cup=db.save_tournament('Cup')
    db.save_team(cup,'Alpha',['100'])
    db.save_team(cup,'Beta',['200'])
    for ident in ('1','2'):
        db.record_match({**frame(ident,100,200),'gameClock':'20:00'},tournament_id=cup,season='Winter')
    db.record_match({**frame('3',300,400),'gameClock':'22:00'},season='Summer')
    db.record_match({**frame('4',100,200),'final':False},season='Winter')
    assert tournament_table(db,'match-4-final') is None
    match=profile_rows(*tournament_table(db,'match-1-final'))
    assert {r['match_id'] for r in match}=={'1'}
    p=next(r for r in match if r['record_type']=='match_player' and r['account_id']=='100')
    assert (p['kills'],p['deaths'],p['assists'],p['kda_text'],p['kda_ratio'])==(6,2,1,'6/2/1',3.5)
    assert type(p['kills']) is int
    season=profile_rows(*tournament_table(db,season_export_id('Winter')))
    assert next(r for r in season if r['record_type']=='season')['matches']==2
    top=next(r for r in season if r['record_type']=='player' and r['account_id']=='100')
    assert top['total_kills']==12 and top['kda_text']=='12/4/2'
    assert not any(r['account_id']=='300' for r in season)
    assert any(r['record_type']=='match_record' and r['metric']=='hero_damage' for r in season)
    assert any(r['section']=='leaders' and r['metric']=='kda' for r in season)
    db.close()


def test_final_match_compact_player_and_team_feeds_are_separate_and_integer(tmp_path, monkeypatch):
    from stat_manager.tournament_exports import tournament_table
    from stat_manager.export_profiles import profile_rows
    db=HistoryStore(tmp_path/'compact.db')
    cup=db.save_tournament('Cup')
    db.save_team(cup,'Alpha',['100'])
    db.save_team(cup,'Beta',['200'])
    f={**frame('123',100,200),'gameClock':'21:12'}
    f['teams'][0]['players'][0].update(name='Full player nickname',heroId=7,heroDamage=1234.6)
    db.record_match(f,tournament_id=cup)
    from stat_manager import tournament_exports
    monkeypatch.setattr(tournament_exports,'_rich_rows',lambda *_: iter([
        (('123','100',2,str(f['teams'][0]['players'][0]['heroId'])),
         {'accuracy':.654,'headshotRate':.123,'killParticipation':.875})]))
    players=profile_rows(*tournament_table(db,'match-123-final-players'))
    teams=profile_rows(*tournament_table(db,'match-123-final-teams'))
    assert len(players)==2 and len(teams)==2
    p=next(row for row in players if row['account_id']=='100')
    assert p['name']=='Full player nickname' and (p['kills'],p['deaths'],p['assists'])==(6,2,1)
    assert p['hero_damage']==1235 and type(p['hero_damage']) is int
    assert (p['accuracy_pct'],p['headshot_rate_pct'],p['kill_participation_pct'])==(65,12,88)
    assert 'kda_text' not in p and 'detail_json' not in p and 'record_type' not in p
    assert all(v=='' or type(v) in (int,str) for v in p.values())
    assert all(any(row[k]!='' for row in players) for k in p)
    assert 'name' not in teams[0] and 'team_name' in teams[0]
    assert tournament_table(db,'match-123-final') is not None
    db.close()


def test_permanent_final_feeds_follow_confirmed_match_and_survive_restart(tmp_path):
    from stat_manager.tournament_exports import tournament_table
    from stat_manager.export_profiles import profile_rows, csv_text
    path=tmp_path/'history.db'
    db=HistoryStore(path)
    player='match-current-final-players'
    team='match-current-final-teams'
    capture=HistoryCapture(db,season='')
    def rows(key):
        return profile_rows(*tournament_table(db,key))
    assert rows(player)==rows(team)==[]
    header=csv_text(*tournament_table(db,player)).splitlines()[0]
    first={**frame('10',100,200),'gameClock':'30:00','sampledAt':1000}
    capture.observe('match',first)
    assert {r['match_id'] for r in rows(player)}=={'10'}
    assert {r['match_id'] for r in rows(team)}=={'10'}
    capture.observe('match',{'status':'waiting','teams':[]})
    assert {r['match_id'] for r in rows(player)}=={'10'}
    capture.observe('match',{'matchId':'20','status':'waiting','teams':[]})
    assert {r['match_id'] for r in rows(player)}=={'10'}
    capture.observe('match',{**frame('20',300,400),'final':False,'winningSide':None,
                             'nativeMatchLive':True,'matchEnded':False,'gameClock':'00:05','sampledAt':2000})
    assert rows(player)==rows(team)==[]
    assert csv_text(*tournament_table(db,player)).splitlines()==[header]
    # Late historic data, even a newly imported final, does not change the current selection.
    db.record_match(frame('9',500,600))
    capture.observe('match',first)
    assert rows(player)==[]
    assert rows('match-10-final-players')
    db.close()
    db=HistoryStore(path)
    assert rows(player)==[]
    capture=HistoryCapture(db,season='')
    capture.observe('match',{**frame('20',300,400),'gameClock':'25:00','sampledAt':3000})
    assert {r['match_id'] for r in rows(player)}=={'20'}
    assert {r['match_id'] for r in rows(team)}=={'20'}
    assert csv_text(*tournament_table(db,player)).splitlines()[0]==header
    db.close()
    db=HistoryStore(path)
    assert {r['match_id'] for r in rows(player)}=={'20'}
    db.close()


def test_universal_final_recovers_existing_history_on_first_launch(tmp_path):
    from stat_manager.tournament_exports import tournament_table
    from stat_manager.export_profiles import profile_rows
    db=HistoryStore(tmp_path/'history.db')
    db.record_match(frame('1',100,200),observed_at=1000)
    assert {r['match_id'] for r in profile_rows(*tournament_table(db,'match-current-final-players'))}=={'1'}
    db.record_match({**frame('2',100,200),'final':False},observed_at=2000)
    assert profile_rows(*tournament_table(db,'match-current-final-players'))==[]
    db.close()
