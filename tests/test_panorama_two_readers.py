"""The production HTTP clients consume one HUD concurrently, in both game launch paths."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, closing
from pathlib import Path
import shutil
import subprocess

import pytest
from observer_assist.build_panorama_health import ADDON_SCRIPT, compose_sampler, read_resource, read_vpk, write_resource, write_vpk
from observer_assist.hud_match_backup import MatchBackup
from observer_assist.match_stats import StatsLanServer
from observer_assist.panorama_external import SESSION_SCRIPT, build_session_pack
from observer_assist.panorama_health import PanoramaHealthLog
from observer_assist.panorama_hud_mode import PanoramaTelemetryServer
from observer_assist.pov_match_data import read_pov_snapshot
from stat_manager.history import HistoryStore
from stat_manager.hud_feed import HudReader
from stat_manager.stat_manager import MatchState, final_matches_endpoint, get_final_matches_page, get_json
from tools.build_standalone_stats_mod import LAYOUTS, build


@pytest.mark.parametrize('mode', ['managed-full', 'standalone-data', 'external-full'])
@pytest.mark.parametrize('identity', ['explicit', 'hud-only'])
@pytest.mark.parametrize('read_only',[False,True])
def test_two_readers_record_the_same_spectator_matches(tmp_path, mode, identity,read_only):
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
        lan = resources.enter_context(closing(StatsLanServer('127.0.0.1/8', None if read_only else 'test', hud.stats, port=0, read_only_local=read_only,
            pov_snapshot=hud.pov_match, final_match_page=hud.final_match_page)))
        clients = resources.enter_context(ThreadPoolExecutor(2))
        stat, state = HudReader(), MatchState()
        subprocess.run([node, fixture, tmp_path, entry, session, identity], check=True)
        for step in ('live', 'end', 'winner', 'next'):
            mid = '150779938' if step == 'next' else '150779937'
            with log.open('a', encoding='utf-8') as console:
                if step in ('live', 'next'):
                    print('[DOA-MATCH-ID]', mid, file=console)
                console.write((tmp_path/(step + '.log')).read_text(encoding='utf-8'))
            sampler.poll()
            for final in sampler.drain_final_matches():
                hud.archive_match_final(final)
            hud.publish(sampler.telemetry(), match_id=sampler.match_id, pov_value=sampler.pov_telemetry())
            backup.flush()
            if step in ('live', 'next'):
                stats = clients.submit(get_json, lan.url)
                positions = clients.submit(get_json, lan.pov_url)
                frame = stat.read('match', stats.result())
                pov = read_pov_snapshot(positions.result(), by_position=True)
                assert frame['matchId'] == pov.match_id == mid
                names = tuple(p['name'] for team in frame['teams'] for p in team['players'])
                assert names == pov.names and len(names) == 12
                assert names[0] == ('Player 1' if step == 'live' else 'Next player')
                assert frame['gameClock'] == ('24:17' if step == 'live' else '00:04')
                for team in frame['teams']:
                    for slot, player in enumerate(team['players']):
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
        assert len(recorded) == 2 and len(recorded['150779938']['players']) == 12
