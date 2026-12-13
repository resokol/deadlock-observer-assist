import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from observer_assist.tournaments import TournamentStore, TournamentHistory


def frame(match='101', damage=2000):
    return {'matchId': match, 'gameClock': '20:00', 'teams': [
        {'side': 2, 'players': [{'name': 'Ada', '_accountId': 1, 'heroId': 11, 'hero': 'Haze', 'souls': '20k', 'netWorth': 20137, 'heroDamage': damage, 'kills': 2, 'deaths': 1, 'assists': 3}]},
        {'side': 3, 'players': [{'name': 'Ben', 'heroId': 22, 'hero': 'Seven', 'souls': '15k', 'heroDamage': 1000}]},
    ]}


class TournamentTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.path = Path(self.tmp.name) / 'tournaments.sqlite3'
        self.store = TournamentStore(self.path)
        self.tid = self.store.create('Cup')
        self.left = self.store.add_team(self.tid, 'Alpha')
        self.right = self.store.add_team(self.tid, 'Beta')
        self.store.add_player(self.tid, self.left, 'Ada', '1')
        self.store.add_player(self.tid, self.right, 'Ben')

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def test_record_only_confirmed_matches_and_persist(self):
        self.store.record(self.tid, self.left, self.right, 2, frame())
        self.store.record(self.tid, self.left, self.right, 3, frame('102', 4000))
        with self.assertRaises(ValueError):
            self.store.record(self.tid, self.left, self.right, 2, frame())
        other = self.store.create('Other Cup')
        self.assertEqual(self.store.get(other)['matches'], [])
        with TournamentStore(self.path) as again:
            history = TournamentHistory(again.get(self.tid))
            summary = history.history(frame())[(1, 11)]
            self.assertEqual(summary['matches'], 2)
            self.assertEqual(summary['winRate'], .5)
            self.assertEqual(summary['avgHeroDamage'], 3000)
            self.assertEqual(summary['soulsPerMinute'], 20137 / 20)
            self.assertIsNone(summary['accuracy'])

    def test_unknown_player_or_missing_id_rejected_without_writing(self):
        bad = frame()
        bad['teams'][1]['players'][0]['name'] = 'Unknown'
        with self.assertRaises(ValueError):
            self.store.record(self.tid, self.left, self.right, 2, bad)
        with self.assertRaises(ValueError):
            self.store.record(self.tid, self.left, self.right, 2, frame(None))
        self.assertEqual(self.store.get(self.tid)['matches'], [])

    def test_same_nickname_on_different_teams_resolved_by_side_for_record(self):
        third = self.store.add_team(self.tid, 'Gamma')
        self.store.add_player(self.tid, third, 'Ada', '3')
        self.store.record(self.tid, self.left, self.right, 2, frame())
        self.assertEqual(len(self.store.get(self.tid)['matches']), 1)

    def test_live_hero_statistics_never_query_public_history_for_a_tournament(self):
        from observer_assist.hero_stats import HeroStatistics
        def forbidden(*args, **kwargs):
            raise AssertionError('Public history must not be fetched')
        statistics = HeroStatistics(forbidden)
        statistics.enable_history(True)
        statistics.set_tournament_history(TournamentHistory(None))
        current = {**frame('102'), 'status': 'live', 'selected': {'player': 'Ada'}}
        self.assertEqual(statistics.state(current)['historyStatus'], 'no-tournament')
        self.store.record(self.tid, self.left, self.right, 2, frame())
        statistics.set_tournament_history(TournamentHistory(self.store.get(self.tid), self.left, self.right))
        result = statistics.state(current)
        self.assertEqual(result['tournamentName'], 'Cup')
        self.assertEqual(result['teams'][0]['players'][0]['history']['matches'], 1)
        self.assertEqual(statistics.player_card(current)['player']['history']['winRate'], 1)

    def test_history_follows_players_across_hero_changes(self):
        from observer_assist.hero_stats import HeroStatistics

        self.store.record(self.tid, self.left, self.right, 2, frame())
        second = frame('102', 4000)
        second['teams'][0]['players'][0].update(heroId=55, hero='Violet')
        second['teams'][1]['players'][0].update(heroId=66, hero='Infernus')
        self.store.record(self.tid, self.left, self.right, 3, second)

        current = {**frame('103'), 'status': 'live', 'selected': {'player': 'Ben'}}
        current['teams'][0]['players'][0].update(heroId=99, hero='Lash')
        current['teams'][1]['players'][0].update(heroId=88, hero='Pocket')
        statistics = HeroStatistics(lambda *a, **k: self.fail('Unexpected public history'))
        statistics.enable_history(True)
        statistics.set_tournament_history(TournamentHistory(self.store.get(self.tid), self.left, self.right))
        teams = statistics.state(current)['teams']
        for team in teams:
            history = team['players'][0]['history']
            self.assertEqual(history['matches'], 2)
            self.assertEqual(history['winRate'], .5)
        self.assertEqual(teams[0]['players'][0]['history']['avgHeroDamage'], 3000)
        self.assertEqual(statistics.player_card(current)['player']['history']['matches'], 2)

    def test_missing_tournament_returns_no_history(self):
        self.assertEqual(TournamentHistory(None).history(frame()), {})


if __name__ == '__main__':
    unittest.main()


def test_clear_tournament_results_keeps_rosters(tmp_path):
    with TournamentStore(tmp_path/'db') as store:
        tid=store.create('Cup')
        left=store.add_team(tid,'Alpha');right=store.add_team(tid,'Beta')
        store.add_player(tid,left,'Ada',1);store.add_player(tid,right,'Ben')
        store.record(tid,left,right,2,frame())
        before=store.get(tid)
        path=store.clear_results(tid,confirmed=True)
        assert path.is_file()
        after=store.get(tid)
        assert after['teams']==before['teams'] and not after['matches']
        store.record(tid,left,right,2,frame('102'))
        assert len(store.get(tid)['matches'])==1


def test_complete_lineup_label_is_shared_by_the_recap_without_writing_identity():
    from observer_assist.hud_nicknames import with_tournament_display_names
    teams = [dict(id=str(n),name=str(n),players=[
        dict(name=f'Alias{n}{i}',id=f'{n}{i}',accountId=10*n+i,accountOnly=True,
             displayName=f'Alias{n}{i}',gameNames=[f'Game{n}{i}']) for i in range(6)]) for n in (2,3)]
    history=TournamentHistory(dict(teams=teams,matches=[]),'2','3')
    players=[dict(side=n,players=[dict(name=f'Game{n}{i}') for i in range(6)]) for n in (2,3)]
    live=dict(teams=players,selected=dict(side=2,player='Game20'))
    named=with_tournament_display_names(live,{},history,directory={20:'Editor'})
    assert named['selected']['displayName']=='Editor'
    assert history.display_aliases(live)['Game20']=='Alias20'
    assert '_accountId' not in named['teams'][0]['players'][0]
    assert players[0]['players'][0]==dict(name='Game20')
    players[0]['players'][0]['_accountId']=999
    assert 'Game20' not in history.display_aliases(live)
    players[0]['players'][0].pop('_accountId')
    players[1]['players'][2]['name']='Game20'
    assert 'Game20' not in history.display_aliases(live)
