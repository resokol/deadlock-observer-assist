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
