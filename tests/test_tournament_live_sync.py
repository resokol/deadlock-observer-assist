"""Gold read-only tournament sync uses existing explicit LAN link."""
import json
from argparse import Namespace
from threading import Event, Thread
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest

from observer_assist.hud_export import full_export
from observer_assist.match_stats import StatsLanServer, TOURNAMENT_SYNC_ROUTE
from observer_assist.tournaments import TournamentStore
from stat_manager import stat_manager as worker


def document(tmp_path):
    with TournamentStore(tmp_path / 'db') as store:
        tid = store.create('Gold cup')
        frame = {'matchId': '12', 'gameClock': '12:00', 'teams': [
            {'side': 2, 'players': [{'name': 'A', '_accountId': 1, 'heroId': 1}]},
            {'side': 3, 'players': [{'name': 'B', '_accountId': 2, 'heroId': 2}]},
        ]}
        left, right, _ = store.import_match(tid, frame)
        store.record(tid, left, right, 2, frame)
        return full_export(None, tournaments=[store.get(tid)])


def test_tournament_lan_opt_in_auth_no_stream_or_write(tmp_path):
    data = document(tmp_path)
    export = StatsLanServer('127.0.0.1/8', 'secret', lambda: {}, port=0,
                            tournament_snapshot=lambda: data, stream=lambda *a, **k: pytest.fail('no stream'))
    try:
        base = f'http://127.0.0.1:{export.port}' + TOURNAMENT_SYNC_ROUTE
        for suffix, expected in [('', 403), ('?token=wrong', 403), ('?token=secret&token=secret', 403),
                                 ('/events?token=secret', 404)]:
            with pytest.raises(HTTPError) as failure:
                urlopen(base + suffix, timeout=2)
            assert failure.value.code == expected
        url = base + '?token=secret&preview=1'
        with urlopen(url, timeout=2) as response:
            result = json.load(response)
            assert response.headers['Cache-Control'] == 'no-store'
            assert result == data
            assert result['current'] is None and result['history'] == []
        chosen = export.url
        assert worker.get_tournament_sync(worker.tournament_sync_endpoint(chosen)) == data
        with pytest.raises(HTTPError):
            urlopen(Request(url, data=b'{}'), timeout=2)
    finally:
        export.close()


@pytest.mark.parametrize('source,expected', [
    ('http://127.0.0.1:53557/api/v1/stats', 'http://127.0.0.1:53557/api/v1/tournament-sync'),
    ('http://192.168.1.3:53558/api/v1/stats/all?token=a%2Bb&field=x', 'http://192.168.1.3:53558/api/v1/tournament-sync?token=a%2Bb'),
    ('http://192.168.1.3:53558/api/v1/stats', 'http://192.168.1.3:53558/api/v1/tournament-sync'),
    ('192.168.1.3','http://192.168.1.3:53558/api/v1/tournament-sync'),
    ('https://example.com/api/v1/stats?token=secret', None),
    ('http://foo:bar@127.0.0.1:53557/api/v1/stats', None),
    ('http://192.168.1.3:53558/api/v1/stats?token=a&token=b', None),
])
def test_sync_url_only_existing_hud_connection(source, expected):
    assert worker.tournament_sync_endpoint(source) == expected


def test_worker_optional_source_deduplicates_and_tolerates_old_hud(tmp_path, monkeypatch):
    data = document(tmp_path)
    stop = Event()
    seen = []
    monkeypatch.setattr(worker, 'match_events', lambda *_: None)
    monkeypatch.setattr(worker, 'poll_endpoint', lambda *a, **k: None)
    def feed(_url, receive, _stopped):
        receive(HTTPError(_url, 404, 'old HUD', {}, None))
        receive(HTTPError(_url, 404, 'old HUD', {}, None))
        receive(data)
        receive(data)
        receive(full_export(None))
    monkeypatch.setattr(worker, 'poll_tournament_sync', feed)
    def observe(kind, payload):
        seen.append((kind, payload))
        if kind == 'tournament_sync_status' and payload == 'На HUD не выбран турнир.':
            stop.set()
    args = Namespace(source='http://127.0.0.1:53557/api/v1/stats', tournament_sync=True,
                     match_id=None, template=None, csv=None, sheet=None,
                     archive=tmp_path / 'frames.jsonl', hidden_king_side=3)
    thread = Thread(target=worker.run, args=(args,), kwargs={'stop': stop, 'observe': observe}, daemon=True)
    thread.start()
    try:
        assert stop.wait(3), seen
    finally:
        stop.set()
        thread.join(3)
    assert not thread.is_alive()
    assert [value for key, value in seen if key == 'tournament_sync'] == [data]
    assert len([value for key, value in seen if key == 'tournament_sync_status']) == 3
    assert not any(key == 'source_error' for key, _ in seen)
    assert not args.archive.exists()


def test_sync_rejects_private_archive_payload(tmp_path):
    data = document(tmp_path)
    assert worker.validate_tournament_sync(data) == data
    with pytest.raises(ValueError):
        worker.validate_tournament_sync({**data, 'history': [{'snapshot': {}}]})
    with pytest.raises(ValueError):
        worker.validate_tournament_sync({**data, 'current': {}})
    with pytest.raises(ValueError):
        worker.validate_tournament_sync({**data, 'tournaments': data['tournaments'] * 2})
    with pytest.raises(ValueError):
        worker.validate_tournament_sync({**data, 'rows': data['rows'] + [{'scope': 'current'}]})


def test_sync_get_never_follows_http_redirect():
    from http.server import BaseHTTPRequestHandler, HTTPServer
    paths = []
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            paths.append(self.path)
            self.send_response(302)
            self.send_header('Location', '/other?token=secret')
            self.end_headers()
        def log_message(self, *_):
            pass
    server = HTTPServer(('127.0.0.1', 0), Handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        url = f'http://127.0.0.1:{server.server_port}' + TOURNAMENT_SYNC_ROUTE + '?token=secret'
        with pytest.raises(HTTPError) as failure:
            worker.get_tournament_sync(url)
        assert failure.value.code == 302
        assert paths == [TOURNAMENT_SYNC_ROUTE + '?token=secret']
    finally:
        server.shutdown()
        server.server_close()
        thread.join(2)



def test_unchanged_gold_retries_failed_import_and_reconnect_without_manual_action(tmp_path,monkeypatch):
    data=document(tmp_path)
    stop=Event(); imported=[]; statuses=[]
    monkeypatch.setattr(worker,'match_events',lambda *_:None)
    monkeypatch.setattr(worker,'poll_endpoint',lambda *a,**k:None)
    def feed(_url,receive,_stopped):
        receive(data);receive(data);receive(data)
        receive(OSError('disconnected'));receive(data);receive(data)
        receive(full_export(None))
    monkeypatch.setattr(worker,'poll_tournament_sync',feed)
    def observe(kind,payload):
        if kind=='tournament_sync':
            imported.append(payload)
            return len(imported)>1  # temporary failed local import, then success
        if kind=='tournament_sync_status':
            statuses.append(payload)
            if payload=='На HUD не выбран турнир.':
                stop.set()
    args=Namespace(source='http://127.0.0.1:53557/api/v1/stats',tournament_sync=True,match_id=None,
                   template=None,csv=None,sheet=None,archive=tmp_path/'frames.jsonl',hidden_king_side=3)
    thread=Thread(target=worker.run,args=(args,),kwargs={'stop':stop,'observe':observe},daemon=True)
    thread.start()
    try:
        assert stop.wait(3)
    finally:
        stop.set();thread.join(3)
    assert imported==[data,data,data]
    assert 'Синхронизация турнира временно недоступна.' in statuses


def test_real_lan_collector_rejoins_same_spectator_match_and_syncs_final_and_gold(tmp_path):
    from copy import deepcopy
    from time import monotonic
    from observer_assist.hud_match_backup import MatchBackup
    from observer_assist.panorama_hud_mode import PanoramaTelemetryServer
    from observer_assist.tournaments import TournamentHistory
    from stat_manager.history import HistoryStore
    from stat_manager.history_capture import HistoryCapture
    from stat_manager.hud_import import apply_hud_import
    match_id='148037787'
    first={'gameClock':'20:00','sampledAt':1000,'teams':[
        {'side':2,'players':[{'name':'Ada','_accountId':11,'heroId':1,'kills':6,'souls':14000}]},
        {'side':3,'players':[{'name':'Ben','_accountId':22,'heroId':2,'kills':4,'souls':10000}]}
    ]}
    with TournamentStore(tmp_path/'hud-tournament.sqlite') as tournament:
        tid=tournament.create('Cup')
        left,right,_=tournament.import_match(tid,{**first,'matchId':match_id})
        backup=MatchBackup(tmp_path/'hud-history.sqlite')
        bridge=PanoramaTelemetryServer(port=0,match_backup=backup)
        lane=StatsLanServer('127.0.0.1/8','secret',bridge.stats,port=0,
                            tournament_snapshot=bridge.tournament_sync_snapshot,
                            final_match_page=bridge.final_match_page)
        dsm=HistoryStore(tmp_path/'dsm.sqlite')
        capture=HistoryCapture(dsm,season='Cup')
        stop=Event();seen=[]
        def observe(kind,value):
            seen.append((kind,value))
            if kind=='tournament_sync':
                return bool(apply_hud_import(dsm,value,live_context=True)['applied'])
            capture.observe(kind,value)
        args=Namespace(source=lane.url,tournament_sync=True,match_id=None,template=None,csv=None,sheet=None,
                       archive=tmp_path/'frames.jsonl',hidden_king_side=3,
                       final_match_sink=dsm.ingest_game_final_matches)
        thread=Thread(target=worker.run,args=(args,),kwargs={'stop':stop,'observe':observe},daemon=True)
        def wait_for(check):
            deadline=monotonic()+10
            while monotonic()<deadline:
                if check():return
                stop.wait(.025)
            pytest.fail('Automatic collector did not recover same-match data')
        try:
            bridge.set_tournament_history(TournamentHistory(tournament.get(tid),left,right))
            bridge.publish(first,match_id=match_id)
            thread.start()
            wait_for(lambda: len(dsm.matches(include_incomplete=True))==1)
            wait_for(lambda: bool(dsm.matches(include_incomplete=True)[0]['amber_team_id']))
            active=dsm.matches(include_incomplete=True)[0]
            assert active['tournament']=='Cup' and active['sapphire_team_id']
            assert {p['account_id'] for p in active['players']}=={'11','22'}
            bridge.publish(None,match_id=None)
            wait_for(lambda: any(k=='match' and isinstance(v,dict) and v.get('status')=='waiting' for k,v in seen))
            assert not dsm.matches() and dsm.final_matches()==[]
            resumed=deepcopy(first);resumed.update(gameClock='24:00',sampledAt=3000)
            resumed['teams'][0]['players'][0].update(kills=10,souls=18000)
            for team in resumed['teams']:
                for player in team['players']:player.pop('_accountId')
            bridge.publish(resumed,match_id=match_id)
            wait_for(lambda: dsm.matches(include_incomplete=True)[0]['duration_seconds']==1440)
            bridge.publish({'matchEnded':True,'gameClock':'00:00','sampledAt':4000,'teams':[]},match_id=match_id)
            backup.flush()
            wait_for(lambda: len(dsm.final_matches())==1 and len(dsm.matches())==1)
            final=dsm.final_matches()[0]['snapshot']
            assert final['winningSide'] is None and final['gameClock']=='24:00'
            assert final['teams'][0]['players'][0]['kills']==10
            assert dsm.matches()[0]['winning_side'] is None
            # Explicit confirmed winner is a separate Gold operation, re-polled
            # automatically even though the spectator had disconnected earlier.
            tournament.record(tid,left,right,2,bridge.tournament_match())
            bridge.set_tournament_history(TournamentHistory(tournament.get(tid),left,right))
            wait_for(lambda: dsm.matches()[0]['winning_side']==2)
            assert len(dsm.matches())==1 and len(dsm.matches()[0]['players'])==2
            assert dsm.matches()[0]['players'][0]['kills']==10
            assert len(dsm.final_matches())==1 and dsm.final_matches()[0]['snapshot']['winningSide'] is None
        finally:
            stop.set()
            if thread.ident:thread.join(8)
            lane.close();bridge.close();backup.close();dsm.close()
        assert not thread.is_alive()


def test_automatic_hud_final_reaches_stat_database_and_analytics(tmp_path):
    from copy import deepcopy
    from time import monotonic
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QApplication
    from observer_assist.hud_match_backup import MatchBackup
    from observer_assist.panorama_hud_mode import PanoramaTelemetryServer
    from observer_assist.tournament_panel import TournamentPanel
    from stat_manager.history import HistoryStore
    from stat_manager.history_capture import HistoryCapture
    from stat_manager.hud_import import apply_hud_import
    from observer_assist.tournament_analytics import tournament_analytics
    app=QApplication.instance() or QApplication([])
    mid='148037788'
    first={'matchId':mid,'gameClock':'10:00','sampledAt':1000,'nativeMatchLive':True,'matchEnded':False,
           'teams':[{'side':side,'players':[{'name':f'Player {side}-{i}','_accountId':100*side+i,
             'heroId':i+1,'kills':2,'deaths':1,'assists':3,'souls':6000,'heroDamage':5000,
             'heroHealing':300,'objectiveDamage':500} for i in range(6)]} for side in (2,3)]}
    with TournamentStore(tmp_path/'auto-hud.sqlite') as tournament:
        tid=tournament.create('Auto Cup')
        for team in first['teams']:
            t=tournament.add_team(tid,'Alpha' if team['side']==2 else 'Beta')
            for player in team['players']:
                tournament.add_player(tid,t,player['name'],player['_accountId'])
        backup=MatchBackup(tmp_path/'hud-history.sqlite')
        bridge=PanoramaTelemetryServer(port=0,match_backup=backup)
        settings=QSettings(str(tmp_path/'hud.ini'),QSettings.Format.IniFormat)
        settings.setValue('tournament/active',tid)
        panel=TournamentPanel(tournament,settings,bridge.tournament_match)
        panel.changed.connect(lambda:bridge.set_tournament_history(panel.history))
        bridge.set_tournament_history(panel.history)
        lane=StatsLanServer('127.0.0.1/8','test-token',bridge.stats,port=0,
                            stream=bridge.events,tournament_snapshot=bridge.tournament_sync_snapshot,
                            final_match_page=bridge.final_match_page)
        dsm=HistoryStore(tmp_path/'dsm.sqlite')
        capture=HistoryCapture(dsm,season='Cup')
        stop=Event()
        def observe(kind,value):
            if kind=='tournament_sync':
                return bool(apply_hud_import(dsm,value,live_context=True)['applied'])
            capture.observe(kind,value)
        args=Namespace(source=lane.url,tournament_sync=True,match_id=None,template=None,csv=None,sheet=None,
                       archive=tmp_path/'frames.jsonl',hidden_king_side=3,final_match_sink=dsm.ingest_game_final_matches)
        thread=Thread(target=worker.run,args=(args,),kwargs={'stop':stop,'observe':observe},daemon=True)
        def wait_for(check):
            deadline=monotonic()+10
            while monotonic()<deadline:
                app.processEvents()
                if check(): return
                stop.wait(.025)
            pytest.fail('Automatic LAN collector did not save tournament result')
        try:
            bridge.publish(first,match_id=mid)
            panel._refresh_match()
            assert panel.history.left and panel.history.right
            thread.start()
            wait_for(lambda: len(dsm.matches(include_incomplete=True))==1 and
                     dsm.matches(include_incomplete=True)[0]['amber_team_id'])
            final=deepcopy(first)
            final.update(gameClock='12:00',sampledAt=2000,matchEnded=True,nativeMatchLive=False,
                         winningSide=2,finalEvidence='native-visible-match-end',matchBinding='native-lifecycle-v2')
            bridge.publish(final,match_id=mid)
            panel._refresh_match()
            backup.flush()
            wait_for(lambda: len(dsm.matches())==1 and dsm.matches()[0]['winning_side']==2)
            wait_for(lambda: bool(dsm.tournament_analytics_data() and dsm.tournament_analytics_data()[0]['matches']))
            rows=dsm.matches()
            assert len(rows)==1 and len(rows[0]['players'])==12
            assert rows[0]['tournament']=='Auto Cup'
            report=tournament_analytics(dsm.tournament_analytics_data()[0])
            assert report['matches']==1
            assert len(tournament.get(tid)['matches'])==1
            panel._auto_retry_at=0
            panel._refresh_match()
            assert len(tournament.get(tid)['matches'])==1
        finally:
            stop.set()
            if thread.ident:thread.join(8)
            panel.stop();panel.close();lane.close();bridge.close();backup.close();dsm.close()
        assert not thread.is_alive()


def test_read_only_hud_feed_works_by_ip_without_token(tmp_path):
    data=document(tmp_path)
    export=StatsLanServer('127.0.0.1/8',None,lambda:{'matchId':'12'},port=0,
                         tournament_snapshot=lambda:data,read_only_local=True)
    try:
        assert '?' not in export.url
        assert worker.normalize_hud_source('192.168.1.3')=='http://192.168.1.3:53558/api/v1/stats'
        assert worker.get_tournament_sync(worker.tournament_sync_endpoint(export.url))==data
        assert json.load(urlopen(export.url,timeout=2))['matchId']=='12'
        # Old copied URLs survive the rollout.
        assert json.load(urlopen(export.url+'?token=old',timeout=2))['matchId']=='12'
        with pytest.raises(HTTPError) as err:
            urlopen(Request(export.url,headers={'Host':'other.invalid'}),timeout=2)
        assert err.value.code==403
        with pytest.raises(HTTPError):
            urlopen(Request(export.url,data=b'{}'),timeout=2)
    finally:export.close()
    with pytest.raises(ValueError):
        StatsLanServer('127.0.0.1/8',None,lambda:{},port=0,read_only_local=True,allow_routed_lan=True)
