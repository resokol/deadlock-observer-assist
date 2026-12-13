from contextlib import closing
from observer_assist.broadcast_competition import configure_swiss,add_swiss_round,resolve_series
from observer_assist.hud_export import full_export
from stat_manager.history import HistoryStore
from stat_manager.hud_import import apply_hud_import
from stat_manager.report_exports import report_id,report_table


def test_hud_swiss_standings_and_series_export_from_live_context(tmp_path):
    tournament={'id':'swiss-cup','name':'Cup','teams':[
        {'id':'alpha','name':'Alpha','players':[]},{'id':'beta','name':'Beta','players':[]}], 'matches':[],
        'seriesPoints':{'win':3,'loss':0}}
    configure_swiss(tournament,best_of=1,qualify=3,eliminate=3,playoff_format='single',playoff_best_of=3)
    add_swiss_round(tournament,[('alpha','beta')])
    tournament['competition']['series'][0]['score']=[1,0]
    with closing(HistoryStore(tmp_path/'dsm.db')) as store:
        outcome=apply_hud_import(store,full_export(None,tournaments=[tournament]),live_context=True)
        assert outcome['applied']
        tid=store.tournaments()[0]['id']
        columns,rows=report_table(store,report_id(tid,'standings'))
        assert columns[:6]==('rank','team_name','series_played','wins','losses','points')
        assert rows[0][:6]==[1,'Alpha',1,1,0,3]
        columns,rows=report_table(store,report_id(tid,'series'))
        assert rows[0][columns.index('score_a')]==1
        assert rows[0][columns.index('winner_team')]=='Alpha'


def test_planned_hud_stage_and_bound_match_are_available_for_scoped_exports(tmp_path):
    from test_hud_import import tournament
    from stat_manager.hud_competition_reports import calendar_stages
    from stat_manager.tournament_exports import graphics_document,graphics_id
    from stat_manager.export_profiles import profile_rows
    data=tournament()
    match=data['matches'][0]
    match['season']='Round 1'
    configure_swiss(data,best_of=1,qualify=3,eliminate=3,playoff_format='single',playoff_best_of=3)
    add_swiss_round(data,[('a-id','b-id')])
    data['competition']['series'][0]['matches']=[match['id']]
    with closing(HistoryStore(tmp_path/'scope.db')) as store:
        assert apply_hud_import(store,full_export(None,tournaments=[data]))['applied']
        tid=store.tournaments()[0]['id']
        scope=calendar_stages(store,tid)
        assert 'Swiss' in scope and 'Swiss · Раунд 1' in scope
        assert scope['Swiss']=={match['id']}
        report=graphics_document(store,graphics_id(tid,season='Swiss'))
        assert report['tournament_stats']['matches']==1
        assert report['tournament_stats']['player_samples']==2
        players=profile_rows(*report_table(store,report_id(tid,'players',season='Swiss · Раунд 1')))
        assert len(players)==2
        assert any(p['account_id']=='11' and p['avg_hero_damage']==900 for p in players)


def test_last_match_series_uses_bound_map_even_with_reversed_sides(tmp_path):
    from test_hud_import import tournament
    from stat_manager.tournament_exports import graphics_document, graphics_table
    from stat_manager.export_profiles import profile_rows

    data = tournament()
    configure_swiss(data,best_of=3,qualify=3,eliminate=3,playoff_format='single',playoff_best_of=3)
    add_swiss_round(data,[('b-id','a-id')])
    series = data['competition']['series'][0]
    series.update(label='Final', score=[1, 1], matches=['123'])
    with closing(HistoryStore(tmp_path/'series.db')) as store:
        assert apply_hud_import(store,full_export(None,tournaments=[data]))['applied']
        tid = store.tournaments()[0]['id']
        doc = graphics_document(store, f'graphics-{tid}', sections=('last_match',))
        last = doc['last_match']
        assert last['series_id'] == series['id'] and last['series_title'] == 'Final'
        assert last['winner_team'] == 'A' and last['winning_side'] == 2
        assert (last['series_team_a'], last['series_score_a']) == ('B', 1)
        assert (last['series_team_b'], last['series_score_b']) == ('A', 2)
        assert last['series_winner'] == 'A' and last['best_of'] == 3
        assert last['teams'][0]['series_score_b'] == last['players'][0]['series_score_b'] == 2
        assert profile_rows(*graphics_table(doc))[0]['series_winner'] == 'A'
        # Operator credit follows B despite the side swap. The actual
        # game winner and its raw archive must not change.
        series['winnerOverrides']={'123':'b-id'}
        data['competition']['revision']=5
        assert apply_hud_import(store,full_export(None,tournaments=[data]))['applied']
        edited=graphics_document(store,f'graphics-{tid}',sections=('last_match',))['last_match']
        assert edited['winner_team']=='A' and edited['series_winner']=='B'
        assert (edited['series_score_a'],edited['series_score_b'])==(2,1)


def test_last_match_binding_before_calendar_confirmation(tmp_path):
    from test_hud_import import tournament
    from stat_manager.tournament_exports import graphics_document

    data = tournament()
    configure_swiss(data,best_of=3,qualify=3,eliminate=3,playoff_format='single',playoff_best_of=3)
    add_swiss_round(data,[('a-id','b-id')])
    series = data['competition']['series'][0]
    data['competition']['bindings']['123'] = series['id']
    with closing(HistoryStore(tmp_path/'unconfirmed.db')) as store:
        assert apply_hud_import(store,full_export(None,tournaments=[data]))['applied']
        tid = store.tournaments()[0]['id']
        last = graphics_document(store, f'graphics-{tid}')['last_match']
        assert last['series_winner'] is None and last['winner_team'] == 'A'
        assert (last['series_score_a'], last['series_score_b']) == (1, 0)


def test_bound_map_without_confirmed_roster_is_counted_once_in_calendar(tmp_path):
    from test_hud_import import tournament
    from stat_manager.hud_competition_reports import calendar_report
    from stat_manager.tournament_exports import graphics_document
    data = tournament()
    configure_swiss(data,best_of=3,qualify=3,eliminate=3,playoff_format='single',playoff_best_of=3)
    add_swiss_round(data,[('b-id','a-id')])
    series = data['competition']['series'][0]
    data['competition']['bindings']['123'] = series['id']
    match = data['matches'].pop()
    with closing(HistoryStore(tmp_path/'standin.db')) as store:
        assert apply_hud_import(store,full_export(None,tournaments=[data]))['applied']
        tid = store.tournaments()[0]['id']
        teams = {t['name']:t['id'] for t in store.team_statuses(tid)}
        store.record_match(dict(matchId='123',gameClock='30:44',final=True,winningSide=2,teams=[
            dict(side=i,players=[dict(name=str(i),heroId=i,kills=2)]) for i in (2,3)]))
        store.assign_matches(['123'],tid,amber_team_id=teams['A'],sapphire_team_id=teams['B'])
        def check():
            row=calendar_report(store,tid,None,None)[0][0]
            assert (row['score_a'],row['score_b'],row['match_ids'])==(0,1,'123')
            last=graphics_document(store,f'graphics-{tid}',sections=('last_match',))['last_match']
            assert (last['series_score_a'],last['series_score_b'])==(0,1)
        check()
        assert not store.hud_tournament_data(tid)['competition']['series'][0]['matches']
        series.update(matches=['123'],score=[0,1],mapWinners={'123':match['left']})
        data['competition']['revision']=5
        assert apply_hud_import(store,full_export(None,tournaments=[data]))['applied']
        check()


def test_hud_to_stat_sequential_series_on_same_teams_reversal_and_repeated_sync(tmp_path):
    from observer_assist.broadcast_competition import CompetitionCalendar
    from observer_assist.tournament_live_context import build_context
    from observer_assist.tournaments import TournamentStore, TournamentHistory
    from stat_manager.hud_competition_reports import calendar_report
    from stat_manager.tournament_exports import graphics_document

    with TournamentStore(tmp_path/'hud.sqlite') as hud, closing(HistoryStore(tmp_path/'stat.sqlite')) as stat:
        cup = hud.create('Cup')
        teams = {n:hud.add_team(cup,n) for n in ('A','B')}
        calendar = CompetitionCalendar(hud)
        first = calendar.add_series(cup,teams['A'],teams['B'],3,label='P1')
        second = calendar.add_series(cup,teams['A'],teams['B'],2,label='P2')
        for index, (sid, order, side, expected) in enumerate([
            (first,'BA',2,(0,1)), (first,'BA',3,(1,1)), (first,'AB',3,(1,2)),
            (second,'AB',2,(1,0)), (second,'BA',2,(1,1))
        ]):
            if index in (0,3):
                calendar.activate(cup,sid)
            mid = str(100+index)
            left,right = [teams[n] for n in order]
            assert calendar.observe(cup,mid,left,right)
            snap = dict(matchId=mid,gameClock='24:50',teams=[
                dict(side=s,players=[dict(name='Guest'+str(s),heroId=s,kills=2)]) for s in (2,3)])
            def sync():
                data=hud.get(cup)
                doc=full_export(None,tournaments=[data])
                doc['rows'].append(build_context(TournamentHistory(data,left,right),snap,mid))
                apply_hud_import(stat,doc,live_context=True)
            sync()
            tid=stat.tournaments()[0]['id']
            final=dict(snap,matchEnded=True,final=True,winningSide=side,
                       finalEvidence='native-visible-match-end',matchBinding='native-lifecycle-v2')
            stat.record_match(final)
            def check():
                last=graphics_document(stat,f'graphics-{tid}',sections=('last_match',))['last_match']
                assert last['match_id']==mid and last['series_id']==sid
                assert (last['series_score_a'], last['series_score_b']) == expected
                assert last['winner_team']==order[side-2]
                assert last['series_winner']==('B' if index==2 else None)
                assert last['best_of']==(3 if index<3 else 2)
            check()
            assert calendar.record_team_result(cup,left,right,final)
            assert not calendar.record_team_result(cup,left,right,final)
            sync()
            sync()
            check()
        rows=calendar_report(stat,tid,None,None)[0]
        assert [(r['match_ids'],r['status']) for r in rows]==[
            ('100 / 101 / 102','finished'),('103 / 104','finished')]
