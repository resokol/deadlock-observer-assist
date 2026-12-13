from copy import deepcopy

from observer_assist.tournament_analytics import tournament_analytics


def fixture():
    return {
        'id': 'cup', 'name': 'Winter Cup',
        'teams': [
            {'id': 'A', 'name': 'Alpha', 'players': [
                {'id': 'a1', 'name': 'Ada', 'displayName': 'A.D.A'},
                {'id': 'a2', 'name': 'Axel'}]},
            {'id': 'B', 'name': 'Beta', 'players': [
                {'id': 'b1', 'name': 'Ada'}, {'id': 'b2', 'name': 'Bex'}]},
        ],
        'matches': [
            {'id': '1', 'left': 'A', 'right': 'B', 'winner': 2, 'durationSeconds': 600,
             'teamMetrics': {'2': {'kills': 8}, '3': {'kills': 4}},
             'players': [
                 {'playerId': 'a1', 'side': 2, 'hero': 1, 'heroName': 'Haze', 'lane': 1,
                  'souls': 15000, 'heroDamage': 4000, 'heroHealing': 500, 'kills': 3, 'assists': 4,
                  'objectiveDamage': 2000, 'ownedItems': [10, 20], 'purchaseHistory': [{'itemId': 10, 'name': 'Item A'}]},
                 {'playerId': 'a2', 'side': 2, 'hero': 2, 'heroName': 'Lash', 'lane': 1, 'kills': 5, 'assists': 1},
                 {'playerId': 'b1', 'side': 3, 'hero': 3, 'heroName': 'Seven', 'lane': 1,
                  'souls': 10000, 'heroDamage': 8000, 'heroHealing': 0, 'kills': 4, 'assists': 0, 'ownedItems': [40]},
                 {'playerId': 'b2', 'side': 3, 'hero': 4, 'heroName': 'Ivy', 'lane': 1, 'kills': 0},
             ]},
            {'id': '2', 'left': 'B', 'right': 'A', 'winner': 3, 'durationSeconds': 1200,
             'players': [
                 {'playerId': 'a1', 'side': 3, 'hero': 1, 'heroName': 'Haze', 'lane': 1,
                  'souls': 20000, 'heroDamage': 6000, 'ownedItems': [20,10]},
                 {'playerId': 'a2', 'side': 3, 'hero': 2, 'heroName': 'Lash', 'lane': 1},
                 {'playerId': 'b1', 'side': 2, 'hero': 3, 'heroName': 'Seven', 'lane': 1},
                 {'playerId': 'b2', 'side': 2, 'hero': 4, 'heroName': 'Ivy', 'lane': 1},
             ]},
        ],
    }


def test_only_confirmed_tournament_and_stable_identity_and_sample_counts():
    data = fixture()
    before = deepcopy(data)
    report = tournament_analytics(data)
    assert data == before
    assert report['schema'] == 1 and report['tournamentName'] == 'Winter Cup'
    assert report['matches'] == 2
    assert report['teams'][0]['id'] == 'A'
    assert report['teams'][0]['wins'] == 2 and report['teams'][0]['matches'] == 2
    players = {player['id']: player for player in report['players']}
    assert players['a1']['name'] == 'A.D.A'
    assert players['a1']['matches'] == 2 and players['b1']['matches'] == 2
    assert players['a1']['metrics']['soulsPerMinute'] == {'value': 1250.0, 'n': 2}
    assert players['a1']['metrics']['heroDamage'] == {'value': 5000.0, 'n': 2}
    assert players['a1']['metrics']['heroHealing'] == {'value': 500.0, 'n': 1}
    assert players['b1']['metrics']['heroHealing'] == {'value': 0.0, 'n': 1}
    assert players['a2']['metrics']['heroDamage'] == {'value': None, 'n': 0}
    assert players['a1']['metrics']['killParticipation'] == {'value': 0.875, 'n': 1}
    assert report['leaders']['heroDamage'][0]['id'] == 'b1'
    assert report['leaders']['heroHealing'][0]['id'] == 'a1'
    assert report['leaders']['objectiveDamage'][0]['id'] == 'a1'


def test_builds_observed_only_and_fold_sides_for_lane_matchup():
    report = tournament_analytics(fixture())
    assert report['builds'][0]['hero'] == 1
    assert report['builds'][0]['items'] == [{'id': 10, 'name': 'Item A'}, {'id': 20, 'name': None}]
    assert report['builds'][0]['matches'] == 2
    assert report['builds'][0]['samples'] == 2
    assert report['heroes'][0]['picks'] == 2
    assert report['playerHeroes'][0]['playerId'] == 'a1'
    lane = report['lanes'][0]
    assert lane['matches'] == 2
    assert lane['firstWins'] + lane['secondWins'] == 2
    assert lane['firstWins'] == 2
    assert report['records']['shortestMatch']['value'] == 600
    assert report['records']['longestMatch']['value'] == 1200
    assert report['records']['longestMatch']['n'] == 2
    assert report['records']['heroDamage']['n'] == 3


def test_empty_and_old_history_never_fabricate_metrics():
    assert tournament_analytics(None)['tournamentName'] is None
    empty = fixture()
    empty['matches'] = []
    report = tournament_analytics(empty)
    assert report['matches'] == 0 and not report['players'] and not report['builds']
    old = fixture()
    for match in old['matches']:
        match.pop('teamMetrics', None)
        for player in match['players']:
            for key in ('heroHealing', 'objectiveDamage', 'ownedItems', 'purchaseHistory'):
                player.pop(key, None)
    report = tournament_analytics(old)
    assert not report['leaders']['heroHealing'] and not report['leaders']['objectiveDamage']
    assert not report['leaders']['killParticipation']
    assert not report['builds']
    assert all(p['metrics']['heroHealing'] == {'value': None, 'n': 0} for p in report['players'])


def test_archived_entries_keep_historical_results_but_not_unused_registrations():
    data = fixture()
    report = tournament_analytics(data)
    data['teams'][0]['archived'] = True
    data['teams'][1]['players'][0]['archived'] = True
    data['teams'][1]['players'].append({'id': 'unused', 'name': 'Unused', 'archived': True})
    data['teams'].append({'id': 'retired', 'name': 'Retired', 'players': [], 'archived': True})
    assert tournament_analytics(data) == report


def test_mixed_heroes_keep_all_objective_samples_and_have_a_stable_portrait():
    data = fixture()
    data['matches'][1]['players'][0].update(hero=9, heroName='Mo', objectiveDamage=3000)
    for _ in range(2):
        row = tournament_analytics(data)['objectives'][0]
        assert row['hero'] is None and row['n'] == 2 and row['value'] == 2500
        assert row['portraitHero'] == {'hero': 9, 'heroName': 'Mo'}
        data['matches'].reverse()
    data['matches'].append({**data['matches'][0], 'id': 'another'})
    assert tournament_analytics(data)['objectives'][0]['portraitHero']['hero'] == 1


def test_kda_context_is_scoped_to_observations_and_match():
    data = fixture()
    one, two = data['matches']
    one['recordedAt'] = '2026-03-04T05:06:07Z'
    one['players'][0]['deaths'] = 0
    two['players'][0].update(hero=9, heroName='Mo', kills=4, assists=2, deaths=3)
    report = tournament_analytics(data)
    ada = next(p for p in report['players'] if p['id'] == 'a1')
    assert ada['winRate'] == 1 and ada['metrics']['kda'] == {'value': 4.5, 'n': 2}
    assert [r['id'] for r in report['leaders']['kda']] == ['a1']
    assert report['leaders']['kda'][0]['hero'] is None
    assert report['leaders']['heroHealing'][0]['heroName'] == 'Haze'
    assert report['leaders']['winRate'][0]['n'] == 2
    best = report['records']['kda']
    assert (best['value'], best['hero'], best['heroName'], best['name'], best['teamName']) == (7, 1, 'Haze', 'A.D.A', 'Alpha')
    assert [best[f] for f in ('kills','deaths','assists')] == [3,0,4]
    assert best['recordedAt'] == one['recordedAt']
    two['players'][0].update(kills=11, deaths=1, assists=14)
    record = tournament_analytics(data)['records']['kda']
    assert (record['value'], record['hero'], record['matchId']) == (25,9,two['id'])
    assert [record[f] for f in ('kills','deaths','assists')] == [11,1,14]
    del two['players'][0]['assists']
    assert tournament_analytics(data)['records']['kda'] == best | {'n':1}
    duration = report['records']['longestMatch']
    assert (duration['leftTeamName'], duration['rightTeamName'], duration['recordedAt']) == ('Beta', 'Alpha', None)


def test_build_outcomes_use_exact_inventory_denominator_and_rank_wins():
    data = fixture()
    data['matches'][1]['winner'] = 2
    data['matches'][1]['players'][2]['ownedItems'] = [80]
    data['matches'][1]['players'][0]['ownedItems'] = []
    data['teams'][0]['logo'] = 'https://example.com/image.png'
    valid_logo = ('data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJ'
                  'AAAADUlEQVR4nGNgZGL+DwABFAEG1rmmRQAAAABJRU5ErkJggg==')
    data['teams'][1]['logo'] = valid_logo
    report = tournament_analytics(data)
    assert {t['id']: t['logo'] for t in report['teams']} == {'A': None, 'B': valid_logo}
    builds = {tuple(i['id'] for i in b['items']): b for b in report['builds']}
    assert [(b['wins'], b['winRate']) for b in report['builds']] == [(1, 1), (1, 1), (0, 0)]
    assert builds[(10, 20)]['samples'] == 2 and builds[(10, 20)]['matches'] == 1
    assert builds[(40,)]['wins'] == 0
    assert report['buildSamples'] == 4


def test_hero_winrate_ranks_higher_than_popularity():
    data = fixture()
    one, two = data['matches']
    one['players'][1].update(hero=8, heroName='Mo')
    two['winner'] = 2
    report = tournament_analytics(data)
    assert report['heroes'][0]['hero'] == 8
    assert report['playerHeroes'][0]['hero'] == 8
