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
