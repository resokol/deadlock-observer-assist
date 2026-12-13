"""Same final-only per-match DPS/KDA in the HUD, DSM and LAN exports."""
from observer_assist.tournaments import TournamentHistory,history_key
from observer_assist.tournament_analytics import tournament_analytics
from observer_assist.dsm_overlay_history import encode_history,decode_history
from stat_manager.history import HistoryStore
from stat_manager.tournament_exports import season_export_id,tournament_table
from stat_manager.export_profiles import profile_rows


def frame(mid,left,right,seconds,damage,deaths,healing,season=''):
    return {'matchId':str(mid),'final':True,'matchEnded':True,'winningSide':2 if left==1 else 3,
            'durationSeconds':seconds,'gameClock':f'{seconds//60:02d}:{seconds%60:02d}',
            'teams':[{'side':side,'players':[
                {'name':f'Player {account}','accountId':account,'heroId':1,'kills':4,'deaths':deaths,'assists':2,
                 'heroDamage':damage,'heroHealing':healing,'objectiveDamage':2000}
                for account in (team,)]} for side,team in ((2,left),(3,right))]}


def test_stage_snapshot_averages_same_as_dsm_network_and_excludes_next_round(tmp_path):
    db=HistoryStore(tmp_path/'db')
    try:
        event=db.save_tournament('Cup')
        db.save_team(event,'A',['1']);db.save_team(event,'B',['2'])
        db.record_match(frame(100,1,2,600,6000,2,1000),tournament_id=event,season='Qualification')
        db.record_match(frame(101,2,1,1200,24000,4,3000),tournament_id=event,season='Qualification')
        db.record_match(frame(102,1,2,600,90000,5,5000),tournament_id=event,season='Main')
        # Duplicate re-observation does not change phase or sample count.
        db.record_match(frame(100,1,2,600,6000,2,1000),tournament_id=event,season='Main')
        summary=next(r for r in db.summary(tournament_id=event,season='Qualification') if r['account_id']=='1')
        assert summary['avg_dps']==15 and summary['dps_samples']==2 and summary['max_dps']==20
        assert summary['avg_hero_damage']==15000 and summary['avg_healing']==2000 and summary['kda']==2
        data=decode_history(encode_history(db.tournament_analytics_data(event)[0],season='Qualification'))
        report=tournament_analytics(data)
        p=next(p for p in report['players'] if p['name']=='Player 1')
        assert report['matches']==2 and p['metrics']['heroDps']=={'value':15.0,'n':2}
        history=TournamentHistory(data)
        observed={'name':'New Nick','_accountId':1,'heroId':4}
        # An interim sample cannot enter Alt+3's tournament averages.
        checkpoint={**data['matches'][0],'id':'999','provisional':True,
            'players':[{**p,'heroDamage':900000} for p in data['matches'][0]['players']]}
        hist=TournamentHistory({**data,'matches':[*data['matches'],checkpoint]})
        row=hist.history({'teams':[{'side':3,'players':[observed]}]})[history_key(observed)]
        assert row['confirmedStats']['avgDps']==15 and row['confirmedStats']['avgHeroDamage']==15000
        assert row['confirmedStats']['avgHeroHealing']==2000 and row['confirmedStats']['kda']==2
        assert row['winRate']==1 and row['matches']==2
        # The Alt+2 row uses totals from both sides, not the mean of .75 and .60.
        assert row['confirmedStats']['kdaShare'] == 12 / 18
        assert row['confirmedStats']['kdaSamples'] == 2
        profiles=profile_rows(*tournament_table(db,season_export_id('Qualification')))
        aggregate=next(p for p in profiles if p['record_type']=='player' and p['section']=='aggregate' and p['account_id']=='1')
        assert aggregate['avg_dps']==15 and aggregate['dps_samples']==2
        assert report['records']['heroDps']['value']==20
    finally:db.close()
