from contextlib import closing
from copy import deepcopy

import pytest

from stat_manager.history import HistoryStore
from stat_manager.hud_feed import HudReader
from stat_manager.multi_hud import MultiState
from stat_manager.stat_manager import panorama_endpoints


def scoreboard(clock, stamp, *, mid='151906704', measured=False):
    teams = []
    for side in (2, 3):
        players = []
        for slot in range(6):
            i = (side - 2) * 6 + slot
            player = dict(name=f'Player {i}', hero='ABRAMS', cameraSlot=i+1,
                          kills=0, deaths=0, assists=0, souls='600')
            if measured:
                player.update(kills=i, deaths=i//2, assists=i+1, heroDamage=310*i,
                              objectiveDamage=15*i, heroHealing=9*i, ownedItemIds=[800+i], souls=f'{7+i}.2k')
            players.append(player)
        teams.append(dict(side=side,players=players))
    return dict(matchId=mid, gameClock=clock, sampledAt=stamp, teams=teams,
                status='live', nativeMatchLive=True, matchEnded=False)


def test_atomic_frame_advances_the_match_and_beats_repeated_short_frame(tmp_path):
    thin = scoreboard('00:21', 21000)
    native = scoreboard('10:44', 644000, measured=True)
    mid = thin['matchId']
    with closing(HistoryStore(tmp_path/'stat.db')) as db:
        collector = MultiState(['http://127.0.0.1:53558'], db)
        collector.observe(1, thin, 0)
        collector.reconcile(0)
        collector.select(1)
        collector.auxiliary(1, mid, 'hud', {'matchId':mid, 'match':thin, 'telemetry':native}, 2)
        collector.observe(1, thin, 3)
        collector.reconcile(3)
        result = collector.publication(3)
        frame = result['snapshots']['match']
        assert frame['gameClock'] == '10:44'
        assert [p['souls'] for t in frame['teams'] for p in t['players']] == [
            slot[2]['souls'] for slot in result['slots']]
        rows = result['tables']['hud-1-live-players'][1]
        assert len(rows) == 12 and [r[4] for r in rows] == list(range(12))
        collector.matches[mid].capture.flush()
        saved = db.matches(include_incomplete=True)[0]
        assert saved['duration_seconds'] == 644
        assert sorted((p['kills'],p['hero_damage'],p['healing'],p['objective_damage'])
                      for p in saved['players']) == [(i,310*i,9*i,15*i) for i in range(12)]
        assert not collector.publication(12)['active']


def test_hud_id_binding_legacy_fields_absence_and_match_switch():
    reader = HudReader()
    primary = scoreboard('09:25',1000)
    detail = scoreboard('09:25',1000,measured=True)
    mid = primary['matchId']
    detail.pop('matchId')
    for team in detail['teams']:
        team['players'].reverse()
    result = reader.read('hud', {'matchId':mid, 'match':primary, 'telemetry':detail})
    assert result['teams'][0]['players'][1]['assists'] == 2
    assert result['teams'][0]['players'][0]['objectiveDamage'] == 0
    assert result['teams'][0]['players'][0]['ownedItemIds'] == [800]
    assert reader.read('match',primary) is None
    other = scoreboard('00:01',1001,mid='151906705')
    assert reader.read('hud', {'matchId':mid,'match':other,'telemetry':detail}) is None
    assert reader.read('match',other)['matchId'] == '151906705'
    partial = deepcopy(primary)
    partial['teams'][0]['players'][1].pop('kills')
    result = HudReader().read('hud',{'matchId':mid,'match':partial,'heroes':other})
    assert 'kills' not in result['teams'][0]['players'][1]
    assert 'healing' not in result['teams'][1]['players'][0]
    assert 'field=' not in panorama_endpoints('http://127.0.0.1/api/v1/stats/all?field=/teams&token=test')['hud']


def test_direct_hud_packet_filters_preview_duplicates_and_missing_values():
    reader = HudReader()
    primary = scoreboard('09:25',1000)
    detail = scoreboard('09:25',1000,measured=True)
    mid = primary['matchId']
    detail['teams'][0]['players'][0]['name'] = 'Player 1'
    answer = reader.read('hud', {'matchId':mid,'match':primary,'heroes':detail})
    assert 'heroDamage' not in answer['teams'][0]['players'][1]
    assert reader.read('hud', {'matchId':mid,'match':{**primary,'preview':True}}) is None
    answer = HudReader().read('hud', {'matchId':mid,'match':primary,'heroes':{**detail,'gameClock':'05:00'}})
    assert 'heroDamage' not in answer['teams'][1]['players'][1]


def test_http_hud_and_pov_share_game_while_stat_restarts(tmp_path):
    import csv
    from argparse import Namespace
    from threading import Event, Thread
    from time import monotonic

    from observer_assist.hud_kda import fill_kda
    from observer_assist.match_stats import StatsLanServer
    from observer_assist.panorama_hud_mode import PanoramaTelemetryServer
    from observer_assist.pov_match_data import read_pov_snapshot
    from stat_manager.history_capture import HistoryCapture
    from stat_manager.stat_manager import get_json, run

    mid = '151906704'
    native = scoreboard('09:25', 565000)
    native.pop('matchId')  # The JSON-only HUD knows the ID separately.
    decoder = {'matchId':mid, 'gameSeconds':564, 'players':[
        dict(team=t['side'], name=p['name'], kills=i+1, deaths=0, assists=2,
             heroDamage=710+i, heroHealing=i, objectiveDamage=40+i, ownedItems=[800+i])
        for t in native['teams'] for i,p in enumerate(t['players'])]}
    later = {**native,'gameClock':'10:44','sampledAt':644000}
    with closing(HistoryStore(tmp_path/'stat.db')) as db, closing(PanoramaTelemetryServer(port=0)) as bridge:
        with closing(StatsLanServer('127.0.0.1/8', 'demo', bridge.stats, port=0,
                                    all_snapshot=bridge.all_stats, hero_snapshot=bridge.hero_stats,
                                    pov_snapshot=bridge.pov_match)) as lan:
            def publish(frame, match, relay):
                raw = {**frame,'matchId':match}
                bridge.publish(fill_kda(raw,[relay]), match_id=match,pov_value=raw)
            def cycle(expected_id, measured, *, switch=False):
                capture = HistoryCapture(db, season='')
                parsed, failures = [], []
                def observe(kind, data):
                    capture.observe(kind,data)
                    if kind=='match':
                        parsed.append(data)
                out = tmp_path/'live.csv'
                out.unlink(missing_ok=True)
                args = Namespace(source=lan.url, template=None, archive=tmp_path/'shots.jsonl',
                                 csv=out, sheet=None, hidden_king_side=3, load_saved_kda=db.saved_live_players)
                stop=Event()
                def work():
                    try:
                        run(args, stop=stop, observe=observe)
                    except BaseException as e:
                        failures.append(e)
                thread=Thread(target=work)
                thread.start()
                try:
                    deadline = monotonic()+15
                    # The live observation and the CSV writer are separate
                    # threads. Don't stop the collector while its first write
                    # is still queued, especially on a slow Windows runner.
                    while monotonic()<deadline and (not out.exists() or not any(str(f.get('matchId'))==expected_id for f in parsed)):
                        stop.wait(.03)
                    assert out.exists(), (failures,parsed)
                    frame=next(f for f in reversed(parsed) if str(f.get('matchId'))==expected_id)
                    pov=read_pov_snapshot(get_json(panorama_endpoints(lan.url)['pov']), by_position=True)
                    assert pov.match_id==expected_id and len(pov.names)==12
                    assert list(pov.names)==[p['name'] for t in frame['teams'] for p in t['players']]
                    totals=[p.get('heroDamage') for t in frame['teams'] for p in t['players']]
                    assert totals==([710+i for side in (2,3) for i in range(6)] if measured else [None]*12)
                    if switch:
                        next_id='151906705'
                        bridge.publish(None, match_id=next_id)
                        pending_pov = get_json(panorama_endpoints(lan.url)['pov'])
                        assert pending_pov['panorama_match_id'] == next_id
                        assert pending_pov['status'] != 'live'
                        deadline=monotonic()+7
                        while monotonic()<deadline and not any(f.get('matchId')==next_id for f in parsed):
                            stop.wait(.03)
                        assert parsed[-1]['matchId']==next_id and parsed[-1]['teams']==[]
                        assert get_json(panorama_endpoints(lan.url)['match'])['matchId'] is None
                        stop.wait(2.3)  # let the identity-less short route be polled again
                        assert parsed[-1]['matchId']==next_id and parsed[-1]['teams']==[]
                        assert next_id not in {m['match_id'] for m in db.matches(include_incomplete=True)}
                        new=scoreboard('00:01',645000,mid=next_id)
                        for team in new['teams']:
                            for p in team['players']:
                                p['name']+=' new'
                        publish(new,next_id,decoder)
                        deadline=monotonic()+15
                        while monotonic()<deadline and not any(f.get('matchId')==next_id and f.get('teams') for f in parsed):
                            stop.wait(.03)
                        next_frame=next(f for f in parsed if f.get('matchId')==next_id and f.get('teams'))
                        next_pov=read_pov_snapshot(get_json(panorama_endpoints(lan.url)['pov']),by_position=True)
                        assert next_pov.match_id==next_id and all(n.endswith(' new') for n in next_pov.names)
                        assert all('heroDamage' not in p for t in next_frame['teams'] for p in t['players'])
                finally:
                    stop.set()
                    thread.join(10)
                assert not thread.is_alive() and not failures
                capture.flush()
                return list(csv.reader(out.read_text(encoding='utf-8-sig').splitlines()))

            publish(native,mid,decoder)
            rows=cycle(mid,True)
            assert len(rows)==13 and rows[1][4:]==['1','0','2','710','40','0']
            # No relay on reconnect. Keep the last actually measured totals for
            # this match; a different game starts without them.
            publish(later,mid,{**decoder,'gameSeconds':800})
            cycle(mid,True,switch=True)
            assert {m['match_id'] for m in db.matches(include_incomplete=True)}=={mid,'151906705'}


def test_objective_placeholder_recovers_from_matching_detail_and_does_not_reset():
    from stat_manager.stat_manager import MatchState
    native=scoreboard('15:46',950000)
    detail=scoreboard('15:45',949000,measured=True)
    for t in native['teams']:
        for p in t['players']:p['objectiveDamage']=0
    native['teams'][0]['players'][1]['objectiveDamage']=800
    mid=native['matchId']
    combined=HudReader().read('hud',{'matchId':mid,'match':detail,'telemetry':native})
    assert [p['objectiveDamage'] for p in combined['teams'][0]['players'][:3]]==[0,800,30]
    state=MatchState();assert state.update(combined)
    reset=scoreboard('15:47',951000)
    for t in reset['teams']:
        for p in t['players']:p['objectiveDamage']=0
    assert state.update(reset)
    assert state.players[2][2]['objectiveDamage']==30
    assert state.update({**reset,'matchId':'151906705','gameClock':'00:03'})
    assert state.players[2][2]['objectiveDamage']==0


@pytest.mark.parametrize('short_holds_old', [False, True])
def test_parallel_scheduler_recovers_new_match_from_atomic_route(tmp_path, short_holds_old):
    from argparse import Namespace
    from threading import Event, Thread
    from time import monotonic
    from urllib.parse import urlsplit
    from stat_manager.export_profiles import DEFAULT_PROFILE
    from stat_manager.multi_hud import run_parallel

    old = scoreboard('08:00', 480000)
    new = scoreboard('04:55', 775000, mid='152452425', measured=True)
    for team in new['teams']:
        for player in team['players']:
            player['name'] += ' new'
    stop, switch, roster_ready = Event(), Event(), Event()
    publications, errors = [], []
    waiting = dict(status='waiting', matchId=None, teams=[])
    args = Namespace(hud_sources=('http://127.0.0.1:53558',), template=None,
                     hidden_king_side=3, sheet=None, csv=None, archive=tmp_path/'snapshots.jsonl',
                     archive_interval=5, archive_limit=1024*1024, archive_compress=False,
                     tournament_sync=False, profile_provider=lambda:DEFAULT_PROFILE)
    def fetch(url):
        route = urlsplit(url).path
        if route == '/api/v1/stats/all':
            return ({'matchId':new['matchId'], 'match':waiting, 'telemetry':new if roster_ready.is_set() else None}
                    if switch.is_set() else {'matchId':old['matchId'], 'match':old})
        if route == '/api/v1/stats':
            return waiting if switch.is_set() and not short_holds_old else old
        return {}

    with closing(HistoryStore(tmp_path/'parallel.db')) as db:
        def collect():
            try:
                run_parallel(args, db, stop, lambda k,v:publications.append(v) if k=='multi_state' else None,
                             selection=lambda:1, tournament_provider=lambda:0, season='', fetch=fetch)
            except Exception as exc:
                errors.append(exc)
        def wait_for(mid, players=12):
            deadline = monotonic()+8
            while monotonic()<deadline and not errors:
                if publications and publications[-1]['match_id']==mid and len(publications[-1]['slots'])==players:
                    return publications[-1]
                stop.wait(.025)
            assert False, (mid, [(p['match_id'],len(p['slots'])) for p in publications], errors)
        thread = Thread(target=collect)
        thread.start()
        try:
            assert len(wait_for(old['matchId'])['slots'])==12
            switch.set()
            pending = wait_for(new['matchId'], 0)
            assert pending['snapshots']['match']['status']=='waiting' and not pending['active']
            assert new['matchId'] not in {m['match_id'] for m in db.matches(include_incomplete=True)}
            roster_ready.set()
            result = wait_for(new['matchId'])
            assert result['snapshots']['match']['gameClock']=='04:55'
            assert len(result['slots'])==12
            assert all(p['name'].endswith(' new') for _,_,p in result['slots'])
            assert [(p['heroDamage'], p['healing'], p['objectiveDamage'])
                    for _,_,p in result['slots']] == [(310*i,9*i,15*i) for i in range(12)]
        finally:
            stop.set()
            thread.join(10)
        assert not thread.is_alive() and not errors
