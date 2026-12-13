"""The production HTTP clients consume one HUD concurrently, in both game launch paths."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, closing
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from urllib.error import HTTPError
import os
import importlib
import importlib.util
import sys
import shutil
import subprocess

import pytest


from observer_assist.build_panorama_health import ADDON_SCRIPT, compose_sampler, read_resource, read_vpk, write_resource, write_vpk
from observer_assist.hud_match_backup import MatchBackup
from observer_assist.hud_kda import fill_kda
from observer_assist.match_stats import StatsLanServer
from observer_assist.panorama_external import SESSION_SCRIPT, build_session_pack
from observer_assist.panorama_health import PanoramaHealthLog
from observer_assist.panorama_hud_mode import PanoramaTelemetryServer
from observer_assist.pov_match_data import read_pov_snapshot
from stat_manager.history import HistoryStore
from stat_manager.hud_feed import HudReader
from stat_manager.stat_manager import MatchState, final_matches_endpoint, get_final_matches_page, get_json, panorama_endpoints
from tools.build_standalone_stats_mod import LAYOUTS, build


@pytest.fixture(scope='session')
def installed_pov_reader():
    """Optionally exercise the exact staged POV build, not a reimplemented reader."""
    location = os.environ.get('DHM_TEST_POV_PACKAGE')
    if not location:
        yield None
        return
    from PySide6.QtWidgets import QApplication
    package = Path(location)
    alias = '_installed_pov_qa'
    spec = importlib.util.spec_from_file_location(alias, package/'__init__.py',
                                                   submodule_search_locations=[str(package)])
    module = importlib.util.module_from_spec(spec)
    sys.modules[alias] = module
    spec.loader.exec_module(module)
    remote = importlib.import_module(alias+'.pov_remote')
    app = QApplication.instance() or QApplication([])
    yield remote.PovRemote


@pytest.mark.parametrize('mode', ['managed-full', 'standalone-data', 'external-full'])
@pytest.mark.parametrize('identity', ['explicit', 'hud-only'])
@pytest.mark.parametrize('read_only',[False,True])
def test_two_readers_record_the_same_spectator_matches(tmp_path, mode, identity,read_only,installed_pov_reader):
    node = shutil.which('node')
    if not node:
        pytest.skip('Node.js is required to run the native Panorama scripts')
    data = tmp_path / 'data.vpk'
    build(data)
    resources = read_vpk(LAYOUTS, None)
    kind, blocks = read_resource(resources[ADDON_SCRIPT])
    resources[ADDON_SCRIPT] = write_resource(kind, {**blocks, b'DATA': compose_sampler(False, 'off')})
    full = tmp_path / 'full.vpk'
    write_vpk(full, resources)
    if mode != 'standalone-data' and read_only:
        # Exercise the actual manager rewrite, including independent stock
        # details inside an otherwise hidden parent, in both full launch paths.
        from observer_assist.native_hud_config import rewrite_native_hud_pack
        full = rewrite_native_hud_pack(full, tmp_path/'mixed.vpk', {'elements':{
            'topBar':False, 'showRosterHealth':True, 'showClock':True,
            'health':False, 'showRegen':True, 'keepStatuses':True, 'keepModifiers':True}})
    entry = tmp_path / 'entry.js'
    entry_resource = read_vpk(full if mode == 'managed-full' else data, {ADDON_SCRIPT})[ADDON_SCRIPT]
    entry.write_bytes(read_resource(entry_resource)[1][b'DATA'])
    session = '-'
    if mode == 'external-full':
        session_pack = build_session_pack(full, tmp_path/'configured')
        session = tmp_path/'session.js'
        session.write_bytes(read_resource(read_vpk(session_pack, {SESSION_SCRIPT})[SESSION_SCRIPT])[1][b'DATA'])
    fixture = Path(__file__).parent/'fixtures'/'panorama_two_readers.cjs'
    log = tmp_path / 'console.log'
    log.touch()
    sampler = PanoramaHealthLog(log)
    with ExitStack() as resources:
        backup = resources.enter_context(MatchBackup(tmp_path/'hud.db'))
        database = resources.enter_context(closing(HistoryStore(tmp_path/'stat.db')))
        hud = resources.enter_context(closing(PanoramaTelemetryServer(port=0, match_backup=backup,
            # The fixture reuses historical match IDs with synthetic results.
            # Exercise native terminal updates, not the public metadata API.
            winner_metadata=lambda _ident: None)))
        lan = resources.enter_context(closing(StatsLanServer('127.0.0.1/8', 'test', hud.stats, port=0, read_only_local=read_only,
            pov_snapshot=hud.pov_match, all_snapshot=hud.all_stats, final_match_page=hud.final_match_page)))
        # The new POV and installed Stat use bare read-only LAN URLs.
        # Signed-mode older HUDs still work and reject the wrong key.
        assert parse_qs(urlsplit(lan.pov_url).query)==({} if read_only else {'token':['test']})
        assert bool(urlsplit(lan.url).query) is not read_only
        legacy_pov = lan.pov_url + '?token=test' if read_only else lan.pov_url
        assert isinstance(get_json(legacy_pov),dict)
        with pytest.raises(HTTPError) as rejected:
            get_json(legacy_pov.replace('token=test','token=wrong'))
        assert rejected.value.code==403
        if installed_pov_reader:
            remote = installed_pov_reader(by_position=True)
            resources.callback(remote.stop)
            assert remote.set_url(lan.pov_url)
        else:
            remote = None
        clients = resources.enter_context(ThreadPoolExecutor(2))
        stat, state = HudReader(), MatchState()
        subprocess.run([node, fixture, tmp_path, entry, session, identity], check=True)
        history = []
        for step in ('live', 'end', 'winner', 'next', 'browser'):
            mid = {'next':'150779938', 'browser':'150779939'}.get(step, '150779937')
            if step in ('next', 'browser'):
                hud.publish(None, match_id=mid)
                pending = stat.read('hud', get_json(panorama_endpoints(lan.url)['hud']))
                assert pending == {'matchId':mid, 'status':'waiting', 'teams':[]}
                assert state.update(pending) and not state.player_slots()
                positions = get_json(lan.pov_url)
                assert positions['panorama_match_id']==mid and positions['status']!='live'
            with log.open('a', encoding='utf-8') as console:
                if step == 'browser':
                    print('[HostStateManager] Host activate: Loading (dl_hideout)', file=console)
                    print(f'[HostStateManager] Host activate: Playing Broadcast (http://dist1-ord1.steamcontent.com/tv/{mid}_1448222760)', file=console)
                if step in ('live', 'next', 'browser'):
                    print('[DOA-MATCH-ID]', mid, file=console)
                console.write((tmp_path/(step + '.log')).read_text(encoding='utf-8'))
            sampler.poll()
            for final in sampler.drain_final_matches():
                hud.archive_match_final(final)
            native = sampler.telemetry()
            if step == 'live':
                rows = [dict(team=t['side'], name=p['name'], kills=p['kills'], assists=p['assists'],
                             deaths=p['deaths'], netWorth=25001+i, ultimate={'cooldown': 10 + i},
                             heroResource={'kind':'ink', 'current':0, 'maximum':100},
                             controlEffects=[dict(kind='stun', duration=2, secondsRemaining=1.5)])
                        for t in native['teams'] for i, p in enumerate(t['players'])]
                history = [dict(matchId=mid, gameSeconds=24*60+17, players=rows)]
            frame = fill_kda({**native, 'matchId':sampler.match_id}, history)
            hud.publish(frame, match_id=sampler.match_id, pov_value=sampler.pov_telemetry())
            backup.flush()
            if step in ('live', 'next', 'browser'):
                # DSM's production reader uses the atomic endpoint derived
                # from the copied (tokenless) stats URL, and may fall back to
                # the individual routes, including POV, without a key.
                routes = panorama_endpoints(lan.url)
                stats = clients.submit(get_json, routes['hud'])
                legacy = clients.submit(get_json, routes['match'])
                if remote:
                    # Exercise actual Qt URL validation, polling, response
                    # parsing, and match-change handling in installed POV.
                    from PySide6.QtTest import QTest
                    for _ in range(150):
                        if remote.snapshot and remote.snapshot.match_id == mid:
                            break
                        QTest.qWait(20)
                    pov = remote.snapshot
                    assert pov is not None
                else:
                    positions = clients.submit(get_json, lan.pov_url)
                    pov = read_pov_snapshot(positions.result(), by_position=True)
                frame = stat.read('hud', stats.result())
                assert legacy.result()['matchId']==mid
                assert get_json(routes['pov'])['panorama_match_id']==mid
                assert frame['matchId'] == pov.match_id == mid
                names = tuple(p['name'] for team in frame['teams'] for p in team['players'])
                assert names == pov.names and len(names) == 12
                assert names[0] == {'live':'Player 1', 'next':'Next player', 'browser':'Browser 1'}[step]
                if step == 'browser':
                    assert names == tuple(f'Browser {i+1}' for i in range(12))
                assert frame['gameClock'] == {'live':'24:17', 'next':'00:04', 'browser':'18:39'}[step]
                for team in frame['teams']:
                    for slot, player in enumerate(team['players']):
                        if step == 'live':
                            assert player['souls'] == (12345 if slot == 0 else 25001 + slot)
                            assert player['ultimate']['cooldown'] == 10 + slot
                            observed = mode == 'standalone-data' and team['side'] == 2 and slot == 0
                            assert player['heroResource']['current'] == (47 if observed else 0)
                            assert player['controlEffects'][0]['secondsRemaining'] == 1.5
                        else:
                            assert not {'controlEffects', 'heroResource', 'ultimate'}.intersection(player)
                        assert (player['kills'], player['deaths'], player['objectiveDamage']) == (3+slot, 0, 100*slot)
                assert state.update(frame)
                database.record_match(frame)
            finals = get_final_matches_page(final_matches_endpoint(lan.url))
            database.ingest_game_final_matches(finals['records'])
            recorded = {str(r['match_id']): r for r in database.matches(include_incomplete=True)}
            first = recorded['150779937']
            assert bool(first['final']) == (step != 'live')
            winner = 2 if identity == 'explicit' else 3
            assert first['winning_side'] == (None if step in ('live', 'end') else winner)
        assert len(recorded) == 3
        for mid in ('150779938', '150779939'):
            assert len(recorded[mid]['players']) == 12 and not recorded[mid]['final']
