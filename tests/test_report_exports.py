from contextlib import closing
from datetime import datetime,date,timezone
import json
from urllib.request import urlopen
from stat_manager.history import HistoryStore
from stat_manager.report_exports import report_id,report_table,encode_day_archive,REPORT_KINDS
from stat_manager.export_profiles import profile_rows
from stat_manager.network_export import start_export,snapshot_payload
from stat_manager.tournament_exports import tournament_table
from test_alt3_qualification_rates import frame


def test_purpose_specific_reports_and_archive(tmp_path):
    with closing(HistoryStore(tmp_path/'db',timezone='Europe/Moscow')) as db:
        cup=db.save_tournament('Cup')
        a=db.save_team(cup,'A',['1']);b=db.save_team(cup,'B',['2'])
        other=db.save_tournament('Other')
        day=date(2026,12,5)
        for mid,stage,left,right,tid,d in [(10,'Qualification',1,2,cup,5),(11,'Qualification',2,1,cup,5),
                                           (12,'Main',1,2,cup,6),(13,'Qualification',1,2,other,5)]:
            row=frame(mid,left,right,600,6030,2,1000)
            row['startedAt']=int(datetime(2026,12,d,10,tzinfo=timezone.utc).timestamp())
            db.record_match(row,tournament_id=tid,season=stage)
        db.save_series(cup,a,b,'Qualification',1,technical_winner_id=a)
        def data(kind,**scope):
            return profile_rows(*report_table(db,report_id(cup,kind,**scope)))
        rows=data('matches',season='Qualification')
        assert {r['match_id'] for r in rows}=={'10','11'}
        assert all('identity' not in r for r in rows)
        assert {r['match_id']:r['winning_side'] for r in rows}=={'10':1,'11':2}
        players=data('players',day=day)
        assert len(players)==2 and len({r['identity'] for r in players})==2
        p=next(r for r in players if r['account_id']=='1')
        assert p['matches']==2 and p['total_hero_damage']==12060 and p['avg_hero_damage']==6030
        assert p['avg_dps']==10 and p['kda_x100']==300
        assert all(not isinstance(v,float) for r in players for v in r.values())
        assert len(data('teams',day=day))==2
        assert len({r['hero_id'] for r in data('heroes',day=day)})==len(data('heroes',day=day))
        rec=data('records',day=day)
        assert len({r['metric'] for r in rec})==len(rec)
        assert all('match_id' in r for r in rec)
        assert data('series',season='Qualification')[0]['status']=='technical'
        assert report_table(db,report_id(cup,'series',day=day)) is None
        archive=json.loads(encode_day_archive(db,cup,day))
        assert archive['receivedMatchCount']==2 and len(archive['matches'])==2
        assert len(archive['matchPlayers'])==4
        assert {r['side'] for r in archive['matchPlayers']}=={1,2}
        assert len({(r['match_id'],r['identity']) for r in archive['matchPlayers']})==4
        assert len(archive['players'])==2
        server=start_export('127.0.0.1/8','test-key',lambda:snapshot_payload({},[]),port=0,
                            history_profile=lambda key:tournament_table(db,key))
        try:
            with urlopen(server.profile_url(report_id(cup,'players',day=day))) as response:
                assert json.load(response)==players
            # Old mixed endpoint remains available to already configured graphics.
            with urlopen(server.profile_url(f'tournament-{cup}-broadcast')) as response:
                assert isinstance(json.load(response),list)
        finally:server.close()


def test_qualified_reports_include_only_selected_team_performances(tmp_path):
    import csv
    from io import StringIO
    with closing(HistoryStore(tmp_path/'db',timezone='Europe/Moscow')) as db:
        cup=db.save_tournament('Cup')
        a,b,c,d=[db.save_team(cup,name,[str(i)]) for i,name in enumerate(('A','B','C','D'),1)]
        for mid,stage,left,right,damage in [(10,'Qualification',1,2,1000),
                                             (11,'Qualification',2,1,2000),
                                             (12,'Qualification',2,3,90000),
                                             (13,'Main',1,3,3000)]:
            row=frame(mid,left,right,600,damage,2,1000)
            row['startedAt']=int(datetime(2026,12,5,10,tzinfo=timezone.utc).timestamp())
            db.record_match(row,tournament_id=cup,season=stage)
        db.save_series(cup,a,b,'Qualification',1,['10'])
        db.save_series(cup,d,c,'Qualification',1,technical_winner_id=d)
        db.save_series(cup,b,c,'Qualification',1,['12'])
        db.set_team_status(cup,[a,d],'qualified')
        def data(kind,**scope):
            return profile_rows(*report_table(db,report_id(cup,kind,qualified=True,**scope)))
        rows=data('matches',season='Qualification')
        assert {r['match_id'] for r in rows}=={'10','11'}
        assert {r['amber_team'] for r in rows}=={'A','B'}
        players=data('players',season='Qualification')
        assert len(players)==1 and players[0]['account_id']=='1'
        assert players[0]['matches']==2 and players[0]['total_hero_damage']==3000
        assert players[0]['avg_hero_damage']==1500 and players[0]['wins']==2
        teams={r['name']:r for r in data('teams',season='Qualification')}
        assert set(teams)=={'A','D'}
        assert teams['A']['matches']==2 and teams['D']['matches']==0
        assert teams['D']['avg_hero_damage']==''
        heroes=data('heroes',season='Qualification')
        assert sum(r['picks'] for r in heroes)==2
        assert sum(r['wins'] for r in heroes)==2
        assert max(r['value'] for r in data('records',season='Qualification') if r['metric']=='hero_damage')==2000
        assert {r['team_a'] for r in data('series',season='Qualification')}=={'A','D'}
        assert data('players',season='Main')[0]['total_hero_damage']==3000
        assert len(data('players',day=date(2026,12,5)))==1
        assert len(data('players'))==1
        assert len(profile_rows(*report_table(db,report_id(cup,'players',season='Qualification'))))==3
        server=start_export('127.0.0.1/8','test-key',lambda:snapshot_payload({},[]),port=0,
                            history_profile=lambda key:tournament_table(db,key))
        try:
            url=server.profile_url(report_id(cup,'players',season='Qualification',qualified=True),'csv')
            with urlopen(url) as response:
                csvrows=list(csv.DictReader(StringIO(response.read().decode('utf-8-sig'))))
            assert len(csvrows)==1 and csvrows[0]['account_id']=='1'
            assert csvrows[0]['total_hero_damage']=='3000'
        finally:server.close()
        db.set_team_status(cup,[a,d],'eliminated')
        assert data('players')==[] and data('matches')==[] and data('teams')==[]


def test_stage_cohorts_are_independent_of_report_period_and_global_status(tmp_path):
    from observer_assist.dsm_overlay_history import (
        lan_history_id,parse_lan_history_scope,parse_lan_history_selection,
        stage_scope_key,fetch_lan_history)
    from stat_manager.network_export import OverlayHistoryFeed
    from observer_assist.tournament_analytics import tournament_analytics
    with closing(HistoryStore(tmp_path/'db',timezone='Europe/Moscow')) as db:
        cup=db.save_tournament('Cup')
        a,b,c,d=[db.save_team(cup,name,[str(i)]) for i,name in enumerate(('A','B','C','D'),1)]
        for mid,stage,left,right,win,day in [
                (10,'Квалификация',1,2,2,5),(11,'Квалификация',3,4,2,5),
                (12,'Основной этап',1,3,3,6)]:
            row=frame(mid,left,right,600,1000*mid,2,1000)
            row['winningSide']=win
            row['startedAt']=int(datetime(2026,12,day,10,tzinfo=timezone.utc).timestamp())
            db.record_match(row,tournament_id=cup,season=stage)
        for stage,qual in [('Квалификация',True),('Основной этап',False)]:
            preview=db.stage_result_preview(cup,stage,bo1=True,rule='undefeated',qualification=qual)
            db.confirm_stage_result(cup,preview)
        assert db.advanced_team_ids(cup,stage_scope_key('Квалификация'))=={a,c}
        assert db.advanced_team_ids(cup,stage_scope_key('Основной этап'))=={c}
        assert db.qualified_team_ids(cup)=={a,c}
        # Later status changes must not rewrite the confirmed historical cohort.
        db.set_team_status(cup,[a],'eliminated')
        def data(kind,stage,**scope):
            return profile_rows(*report_table(db,report_id(cup,kind,advanced_stage=stage,**scope)))
        previous=data('players','Основной этап',season='Квалификация')
        assert len(previous)==1 and previous[0]['account_id']=='3'
        assert previous[0]['matches']==1 and previous[0]['total_hero_damage']==11000
        assert len(data('players','Основной этап'))==1
        assert data('players','Основной этап')[0]['matches']==2
        assert {r['name'] for r in data('teams','Квалификация')}=={'A','C'}
        assert {r['match_id'] for r in data('matches','Основной этап',day=date(2026,12,5))}=={'11'}
        assert data('players','Основной этап',season='No matches yet')==[]
        assert data('teams','Unconfirmed stage')==[]
        key=lan_history_id(cup,season='Квалификация',advanced_stage='Основной этап')
        # Same stage-shaped grammar used by already installed HUD versions.
        assert parse_lan_history_scope(key)[0]==cup
        assert parse_lan_history_selection(key)==(cup,None,None,False,stage_scope_key('Основной этап'),stage_scope_key('Квалификация'))
        long_key=lan_history_id(cup,season='Д'*120,advanced_stage='Э'*120)
        assert parse_lan_history_scope(long_key)[0]==cup
        server=start_export('127.0.0.1/8','test-key',lambda:snapshot_payload({},[]),port=0,
                            history_profile=lambda key:tournament_table(db,key),
                            overlay_history=OverlayHistoryFeed(lambda:db))
        try:
            history=fetch_lan_history(server.profile_url(key))
            assert {m['id'] for m in history['matches']}=={'11'}
            assert {r['name'] for r in tournament_analytics(history)['teams']}=={'C'}
            with urlopen(server.profile_url(report_id(cup,'players',advanced_stage='Основной этап',season='Квалификация'),'csv')) as response:
                import csv
                from io import StringIO
                rows=list(csv.DictReader(StringIO(response.read().decode('utf-8-sig'))))
            assert len(rows)==1 and rows[0]['account_id']=='3'
        finally:server.close()


def test_team_results_are_one_row_per_advanced_team_with_actual_match_counts(tmp_path):
    with closing(HistoryStore(tmp_path/'db')) as db:
        cup=db.save_tournament('Cup')
        a,b,c,d,e,f=[db.save_team(cup,name,[str(i)]) for i,name in enumerate('ABCDEF',1)]
        def match(mid,stage,left,right,win):
            row=frame(mid,left,right,600,1000,2,1000)
            row['winningSide']=win
            row['startedAt']=1796460000+1000*mid
            db.record_match(row,tournament_id=cup,season=stage)
        match(10,'Qualification',1,2,2)
        match(11,'Qualification',2,1,3)
        match(12,'Qualification',3,4,2)
        match(13,'Qualification',3,4,2)
        db.save_series(cup,e,f,'Qualification',1,technical_winner_id=e)
        # Confirm 3 undefeated teams, including a team that only had a tech win.
        db.confirm_stage_result(cup,db.stage_result_preview(cup,'Qualification',bo1=True,rule='undefeated',qualification=True))
        match(20,'Main',1,3,3)
        match(21,'Main',3,1,2)
        db.save_series(cup,a,c,'Main',3,['20','21'])
        db.confirm_stage_result(cup,db.stage_result_preview(cup,'Main',rule='knockout'))
        def report(stage,cohort):
            table=report_table(db,report_id(cup,'teamresults',season=stage,advanced_stage=cohort))
            return profile_rows(*table)
        qual={r['team_name']:r for r in report('Qualification','Qualification')}
        assert set(qual)=={'A','C','E'}
        assert qual['A']['played_matches']==2 and qual['A']['wins']==2 and qual['A']['losses']==0
        assert qual['E']['wins']==0 and qual['E']['technical_wins']==1 and qual['E']['series_wins']==1
        assert all(r['stage_outcome']=='advanced' and r['result_status']=='confirmed' for r in qual.values())
        later=report('Qualification','Main')
        assert len(later)==1 and later[0]['team_name']=='C' and later[0]['wins']==2
        main=report('Main','Main')
        assert len(main)==1 and main[0]['played_matches']==2 and main[0]['wins']==2
        assert main[0]['series_wins']==1 and main[0]['series_losses']==0
        assert not any('avg_' in k for k in main[0])
        # No fake day for a technical win.
        assert report_table(db,report_id(cup,'teamresults',day=date(2026,12,5))) is None
        assert 'teamresults' not in json.loads(encode_day_archive(db,cup,date(2026,12,5)))
