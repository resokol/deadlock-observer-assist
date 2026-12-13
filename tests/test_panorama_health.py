import json
import time

from observer_assist.panorama_health import PanoramaHealthLog, parse_health_line, parse_telemetry_line


def test_match_metadata_updates_independently_of_health_and_clears_on_transition(tmp_path):
    log = tmp_path / 'console.log'
    log.write_text('[HostStateManager] Host activate: Playing Broadcast '
                   '(http://dist1-ord1.steamcontent.com/tv/141283358_1448222760)\n')
    reader = PanoramaHealthLog(log)
    assert reader.match_id == '141283358'
    with log.open('a') as stream:
        stream.write('[HostStateManager] Host activate: Loading (dl_hideout)\n')
    reader.poll(include_telemetry=False)
    assert reader.match_id is None
    with log.open('a') as stream:
        stream.write('[DOA-MATCH-ID] 141283359\n')
        stream.write('[DOA-HEALTH] {"player":"p","hp":99,"maxHp":120}\n')
    assert reader.poll(include_telemetry=False) is None
    assert reader.match_id == '141283359'
    assert PanoramaHealthLog(log).match_id == '141283359'
    with log.open('a') as stream:
        stream.write('[DOA-MATCH-ID] \n')
    reader.poll(include_telemetry=False)
    assert reader.match_id is None
    assert PanoramaHealthLog(log).match_id is None


def test_accepts_bounded_native_hp_and_filters_other_log_lines():
    assert parse_health_line('[Console] damage 691') is None
    assert parse_health_line('[Panorama] [DOA-HEALTH] {"player":"p","hp":691,"maxHp":1259}') == ('p', 691, 1259)
    assert parse_health_line('[DOA-HEALTH] {"player":"p","hp":true,"maxHp":1259}') is None
    assert parse_health_line('[DOA-HEALTH] {"player":"","hp":691,"maxHp":1259}') is None


def test_tail_ignores_previous_session_and_expires_if_panorama_stops(tmp_path, monkeypatch):
    timestamp = 100.0
    monkeypatch.setattr(time, 'monotonic', lambda: timestamp)
    log = tmp_path / 'console.log'
    log.write_text('[DOA-HEALTH] {"player":"old","hp":80,"maxHp":100}\n')
    reader = PanoramaHealthLog(log)
    assert reader.poll() is None
    with log.open('a') as stream:
        stream.write('[DOA-HEALTH] {"player":"new","hp":691,')
    assert reader.poll() is None
    with log.open('a') as stream:
        stream.write('"maxHp":1259}\n')
    assert reader.poll() == ('new', 691, 1259)
    timestamp += 2
    assert reader.poll() is None


def test_minimap_samples_are_local_and_clear_on_transition_or_expiry(tmp_path, monkeypatch):
    from observer_assist.panorama_health import MinimapMarker

    now = 1_700_000_000.0
    monkeypatch.setattr(time, 'time_ns', lambda: round(now * 1_000_000_000))
    log = tmp_path / 'console.log'
    log.touch()
    reader = PanoramaHealthLog(log)
    valid = ['7', 1, 8932, 6716, 175, 220]

    def append(markers, at=None):
        packet = dict(version=1, at=round(now * 1000) if at is None else at, markers=markers)
        with log.open('a') as stream:
            stream.write('[DOA-MINIMAP-LOCAL] ' + json.dumps(packet) + '\n')
        reader.poll(include_telemetry=False, include_minimap=True)

    append([valid], at=round(now * 1000) - 2000)
    assert not reader.minimap_markers()
    append([valid, valid])
    assert not reader.minimap_markers()
    append([valid])
    assert reader.minimap_markers() == (MinimapMarker(*valid),)
    assert reader.telemetry() is None

    append([])
    assert not reader.minimap_markers()

    append([valid])
    now += 1
    assert not reader.minimap_markers()

    append([valid])
    with log.open('a') as stream:
        stream.write('[HostStateManager] Host activate: Loading (dl_hideout)\n')
    reader.poll(include_telemetry=False, include_minimap=True)
    assert not reader.minimap_markers()


def test_telemetry_keeps_native_strings_and_does_not_invent_missing_fields():
    line = '[PanoramaScript] [DOA-TELEMETRY] {"version":1,"gameClock":"12:30","teams":[{"side":2,"players":[]}]}'
    snapshot = parse_telemetry_line(line)
    assert snapshot['gameClock'] == '12:30'
    assert 'selected' not in snapshot
    assert parse_telemetry_line('[DOA-TELEMETRY] {"version":5}') is None


def test_rift_does_not_require_a_selected_player_and_expires_or_clears_on_host_change(tmp_path, monkeypatch):
    now = 10.0
    monkeypatch.setattr(time, 'monotonic', lambda: now)
    path = tmp_path / 'console.log'
    path.touch()
    reader = PanoramaHealthLog(path)

    def append(rift):
        packet = dict(version=1, kind='rift', stream='match', rift=rift)
        with path.open('a') as log:
            log.write('[DOA-TELEMETRY] ' + json.dumps(packet) + '\n')
        reader.poll()
        return reader.telemetry()

    warning = dict(id='match:1', phase='warning', spawnedAt=None, gameClock='12:13')
    spawned = {**warning, 'phase': 'spawned', 'spawnedAt': 1_700_000_000_000}
    assert append(warning)['rift'] == warning
    snapshot = append(spawned)
    assert snapshot['rift'] == spawned
    assert snapshot['selected'] == {}
    assert append(None) is None

    assert append(spawned)['rift'] == spawned
    now += 2
    assert reader.telemetry() is None

    assert append(spawned)['rift'] == spawned
    with path.open('a') as log:
        log.write('[HostStateManager] Host activate: Loading (dl_hideout)\n')
    reader.poll()
    assert reader.telemetry() is None


def test_midboss_separates_kill_and_claim_and_keeps_roster_in_free_camera(tmp_path, monkeypatch):
    now = 10.0
    monkeypatch.setattr(time, 'monotonic', lambda: now)
    path = tmp_path / 'console.log'
    path.touch()
    reader = PanoramaHealthLog(path)

    def append(kind, **fields):
        with path.open('a') as log:
            log.write('[DOA-TELEMETRY] ' + json.dumps(dict(version=1, kind=kind, stream='match', **fields)) + '\n')
        reader.poll()
        return reader.telemetry()

    objective = dict(id='match:boss:1', killedBy=2, killedAt=1_800_000_000_000,
                     claimedBy=3, claimedAt=1_800_000_004_000)
    roster = [{'side': 3, 'players': [{'name': 'Vela', 'rejuvenator': 'ready'},
                                     {'name': 'Noct', 'rejuvenator': 'spent'}]}]
    assert append('midboss', midBoss={**objective, 'killedBy': True}) is None
    assert append('midboss', midBoss=objective)['midBoss'] == objective
    split = {**objective, 'claimedBy': 2, 'claimedAt': 1_800_000_005_000, 'claimId': 'match:claim:2'}
    assert append('midboss', midBoss=split)['midBoss'] == split
    state = append('roster', teams=roster, gameClock='14:02')
    assert state['selected'] == {} and state['teams'] == roster
    assert state['gameClock'] == '14:02'
    now += 3.1
    assert reader.telemetry() is None
    assert append('midboss', midBoss=objective)['teams'] == []
    assert append('midboss', midBoss=None) is None

    assert append('midboss', midBoss=objective)['midBoss'] == objective
    with path.open('a') as log:
        log.write('[HostStateManager] Host activate: Loading (dl_hideout)\n')
    reader.poll()
    assert reader.telemetry() is None


def test_native_objective_visibility_follows_the_current_roster_only(tmp_path):
    path = tmp_path / 'console.log'
    path.touch()
    reader = PanoramaHealthLog(path)

    def roster(**fields):
        packet = dict(version=1, kind='roster', stream='match', gameClock='03:00', teams=[], **fields)
        with path.open('a') as stream:
            stream.write('[DOA-TELEMETRY] ' + json.dumps(packet) + '\n')
        reader.poll()
        return reader.telemetry()

    assert roster(nativeObjectivesVisible=True)['nativeObjectivesVisible'] is True
    assert 'nativeObjectivesVisible' not in roster(nativeObjectivesVisible='true')
    assert 'nativeObjectivesVisible' not in roster()


def test_telemetry_is_published_only_after_all_log_parts_arrive(tmp_path):
    log = tmp_path / 'console.log'
    log.touch()
    reader = PanoramaHealthLog(log)
    data = {'version': 1, 'gameClock': '12:30', 'players': ['Observer'] * 12}
    payload = json.dumps(data)
    for index, part in enumerate([payload[:80], payload[80:]]):
        record = dict(session='test', sequence=4, index=index, total=2, part=part)
        with log.open('a') as stream:
            stream.write('[DOA-TELEMETRY-PART] ' + json.dumps(record) + '\n')
        reader.poll()
        assert reader.telemetry() == (data if index == 1 else None)


def test_verified_feed_and_objective_timers_survive_free_camera_and_clear_on_new_match(tmp_path):
    path = tmp_path / 'console.log'
    path.touch()
    reader = PanoramaHealthLog(path)

    def append(kind, **fields):
        with path.open('a') as log:
            log.write('[DOA-TELEMETRY] ' + json.dumps(dict(version=1, kind=kind, stream='test', **fields)) + '\n')
        reader.poll()

    events = [{'id': 'test:feed:1', 'kind': 'kill', 'at': 1800000000000, 'actor': 'A', 'target': 'B', 'souls': 120},
              {'id': 'test:feed:2', 'kind': 'urnDelivery', 'at': 1800000001000, 'actor': None, 'souls': None}]
    append('roster', teams=[], gameClock='12:00', midBossTimer='1:05', midBossRespawnAt=785)
    append('world-feed', events=events)
    append('rift', rift={'id': 'test:rift:1', 'phase': 'warning', 'secondsUntil': 11, 'estimated': True})
    state = reader.telemetry()
    assert state['selected'] == {} and state['midBossTimer'] == '1:05'
    assert state['midBossRespawnAt'] == 785
    assert state['events'] == [events[0], {key: val for key, val in events[1].items() if val is not None}]
    assert state['rift']['secondsUntil'] == 11 and state['rift']['estimated'] is True

    append('frame', gameClock='12:01', selected={'player': 'A', 'hp': 50, 'maxHp': 100})
    assert reader.telemetry()['midBossRespawnAt'] == 785
    assert reader.telemetry()['gameClock'] == '12:01'
    append('frame', gameClock='10:00', selected={'player': 'A', 'hp': 50, 'maxHp': 100})
    assert reader.telemetry()['midBossRespawnAt'] is None
    assert reader.telemetry()['midBossTimer'] is None
    append('roster', teams=[], gameClock='10:00', midBossTimer='0:30', midBossRespawnAt=630)
    assert reader.telemetry()['midBossRespawnAt'] == 630
    append('roster', teams=[], gameClock='12:01', midBossTimer=None, midBossRespawnAt=None)
    assert reader.telemetry()['midBossRespawnAt'] is None

    path.write_text('[HostStateManager] Host activate: Loading (dl_hideout)\n')
    reader.poll()
    assert reader.telemetry() is None


def test_fast_camera_frame_replaces_health_and_loadout_together(tmp_path, monkeypatch):
    now = 1.0
    monkeypatch.setattr(time, 'monotonic', lambda: now)
    path = tmp_path / 'console.log'
    path.touch()
    reader = PanoramaHealthLog(path)

    def capture(kind, **fields):
        packet = dict(version=1, kind=kind, stream='match', **fields)
        with path.open('a') as log:
            log.write('[DOA-TELEMETRY] ' + json.dumps(packet) + '\n')
        return reader.poll(), reader.telemetry()

    capture('roster', teams=[{'side': 2, 'players': []}],
            details={'player': 'A', 'selection': 1, 'items': [{'text': 'old item'}]})
    capture('frame', selection=1, gameClock='05:10', sampledAt=1000,
            selected={'player': 'A', 'hp': 99, 'maxHp': 100, 'abilitySlots': [{'cooldown': 22}]})
    now += .05
    hp, latest = capture('frame', selection=2, gameClock='05:10', sampledAt=1050,
                         selected={'player': 'B', 'hp': 37, 'maxHp': 90,
                                   'abilitySlots': [{'cooldown': 5}], 'itemSlots': [{'cooldown': 9}]})
    assert hp == ('B', 37, 90)
    assert latest['teams'] == [{'side': 2, 'players': []}]
    assert latest['sampledAt'] == 1050
    assert latest['selected'] == {
        'player': 'B', 'hp': 37, 'maxHp': 90, 'abilities': [], 'items': [],
        'abilitySlots': [{'cooldown': 5}], 'itemSlots': [{'cooldown': 9}],
    }
    assert capture('frame', selection=2, gameClock='05:10', sampledAt=1100, selected=None) == (None, None)


def test_respawn_advances_on_game_seconds_and_reconciles_native_values(tmp_path, monkeypatch):
    now = 1.0
    monkeypatch.setattr(time, 'monotonic', lambda: now)
    path = tmp_path / 'console.log'
    path.touch()
    reader = PanoramaHealthLog(path)

    def send(kind, **fields):
        packet = dict(version=1, kind=kind, stream='match', **fields)
        with path.open('a') as log:
            log.write('[DOA-TELEMETRY] ' + json.dumps(packet) + '\n')
        reader.poll()

    def roster(amber, sapphire):
        send('roster', teams=[
            {'side': 2, 'players': [{'name': 'A', 'hero': 'Ivy', 'respawn': amber}]},
            {'side': 3, 'players': [{'name': 'A', 'hero': 'Haze', 'respawn': sapphire}]},
        ])

    def frame(clock):
        send('frame', gameClock=clock, selected={'player': 'A', 'hp': 1, 'maxHp': 100})

    def countdowns():
        return [team['players'][0]['respawn'] for team in reader.telemetry()['teams']]

    roster('16', '5')
    frame('9:24')
    assert countdowns() == ['16', '5']

    frame('9:25')
    assert countdowns() == ['15', '4']
    roster('16', '4')
    assert countdowns() == ['15', '4']

    now += 3  # The game clock can stay still indefinitely while Panorama is live.
    frame('9:25')
    assert countdowns() == ['15', '4']

    frame('9:26')
    assert countdowns() == ['14', '3']
    roster('10', '12')
    assert countdowns() == ['10', '12']
    frame('9:27')
    assert countdowns() == ['9', '11']
    roster('0', '11')
    assert countdowns() == ['0', '11']
    frame('9:28')
    assert countdowns() == ['0', '10']
    frame('9:37')
    roster('0', '1')
    assert countdowns() == ['0', '1']
    frame('9:38')
    roster('0', '1')
    assert countdowns() == ['0', None]
    frame('9:40')
    roster('0', '1')
    assert countdowns() == ['0', None]
    roster('0', '0')
    assert countdowns() == ['0', '0']

    frame('8:59')
    roster('5', '0')
    frame('9:00')
    assert countdowns() == ['4', '0']


def test_camera_hold_covers_a_half_second_switch_but_never_renews_itself(tmp_path, monkeypatch):
    now = 100.0
    monkeypatch.setattr(time, 'monotonic', lambda: now)
    log = tmp_path / 'console.log'
    log.touch()
    reader = PanoramaHealthLog(log)

    def capture(kind, **fields):
        with log.open('a') as output:
            packet = dict(version=1, kind=kind, stream='match', **fields)
            output.write('[DOA-TELEMETRY] ' + json.dumps(packet) + '\n')
        reader.poll()
        return reader.telemetry()

    capture('roster', teams=[{'side': 2, 'players': [{'name': 'A'}, {'name': 'B'}]}])
    selection = {'player': 'A', 'hp': 99, 'maxHp': 100, 'abilitySlots': [{'cooldown': 22}]}
    first = capture('frame', selection=1, gameClock='05:10', sampledAt=1000, selected=selection)
    now += .24
    capture('frame', selection=1, gameClock='05:10', sampledAt=1240, selected=None, switching=True)
    now += .5
    assert reader.telemetry() == {**first, 'cameraSwitching': True}
    capture('frame', selection=1, gameClock='05:10', sampledAt=1740, selected=None, switching=True)
    now += .16
    assert reader.telemetry() is None
    capture('frame', selection=1, gameClock='05:10', sampledAt=1900, selected=None, switching=True)
    assert reader.telemetry() is None
    second = capture('frame', selection=2, gameClock='05:11', sampledAt=1901,
                     selected={'player': 'B', 'hp': 37, 'maxHp': 90, 'abilitySlots': [{'cooldown': 5}]})
    assert second['selected']['player'] == 'B'
    assert second['selected']['abilitySlots'] == [{'cooldown': 5}]

    capture('frame', selection=2, gameClock='05:11', sampledAt=1910, selected=None, switching=True)
    with log.open('a') as output:
        output.write('[HostStateManager] Host activate: Loading (dl_hideout)\n')
    reader.poll()
    assert reader.telemetry() is None


def test_soul_readings_survive_partial_packets_but_not_camera_changes_or_rewinds(tmp_path):
    reader = PanoramaHealthLog(tmp_path / 'console.log')

    def roster(clock, souls, name='Shy', stream='match'):
        reader._accept(dict(kind='roster', stream=stream, gameClock=clock, teams=[
            {'side': 2, 'players': [{'name': name, 'hero': 'REM', 'souls': souls}]},
        ]), time.monotonic())

    def frame(clock, selection, name='Shy', stream='match', **extra):
        reader._accept(dict(kind='frame', stream=stream, selection=selection, gameClock=clock,
                            selected={'player': name, 'hp': 123, 'maxHp': 200, **extra}), time.monotonic())
        return reader.telemetry()

    roster('18:00', '12.5k')
    frame('18:00', 1, insecureSouls=1720)
    roster('18:01', None)
    partial = frame('18:01', 1)
    assert partial['selected']['insecureSouls'] == 1720
    assert partial['teams'][0]['players'][0]['souls'] == '12.5k'
    assert frame('18:02', 1, insecureSouls=0)['selected']['insecureSouls'] == 0
    assert 'insecureSouls' not in frame('18:02', 2)['selected']
    frame('18:02', 2, insecureSouls=580)
    assert 'insecureSouls' not in frame('17:55', 2)['selected']
    roster('17:55', None)
    assert reader.telemetry()['teams'][0]['players'][0]['souls'] is None
    roster('17:56', '10k')
    roster('17:57', None, name='Other')
    switched = frame('17:57', 3, name='Other')
    assert switched['teams'][0]['players'][0]['souls'] is None
    assert 'insecureSouls' not in switched['selected']
    roster('17:57', None, name='Other', stream='new-match')
    assert 'insecureSouls' not in frame('17:57', 3, name='Other', stream='new-match')['selected']


def test_finished_match_clears_boss_deadline_despite_stale_roster(tmp_path):
    path = tmp_path / 'console.log'
    path.touch()
    reader = PanoramaHealthLog(path)

    def append(kind, stream='match', **fields):
        with path.open('a') as log:
            log.write('[DOA-TELEMETRY] ' + json.dumps(dict(version=1, kind=kind, stream=stream, **fields)) + '\n')
        reader.poll()

    append('roster', teams=[], gameClock='26:00', midBossTimer='2:00', midBossRespawnAt=1680)
    append('frame', gameClock='26:01', matchEnded=True, selected={'player': 'A', 'hp': 50, 'maxHp': 100})
    assert reader.telemetry()['matchEnded'] is True
    assert reader.telemetry()['midBossTimer'] is None
    append('roster', teams=[], gameClock='5:10', matchEnded=True, midBossTimer='3:50', midBossRespawnAt=540)
    assert reader.telemetry()['midBossRespawnAt'] is None
    append('roster', stream='next', teams=[], gameClock='1:00', matchEnded=False, midBossTimer='8:00', midBossRespawnAt=540)
    assert reader.telemetry()['midBossTimer'] == '8:00'
    assert reader.telemetry().get('matchEnded') is not True


def test_fight_log_gaps_keep_measured_snapshot_but_never_leak_into_next_match(tmp_path, monkeypatch):
    now = 100.0
    monkeypatch.setattr(time, 'monotonic', lambda: now)
    log = tmp_path / 'console.log'
    log.touch()
    reader = PanoramaHealthLog(log)

    def write(kind, **fields):
        with log.open('a') as output:
            packet = dict(version=1, kind=kind, stream='match', **fields)
            output.write('[DOA-TELEMETRY] ' + json.dumps(packet) + '\n')
        reader.poll()

    teams = [{'side': 2, 'players': [{'name': 'A'}, {'name': 'B'}]}]
    for index, gap in enumerate((.7, 1.1, 1.5, .9, 1.4)):
        clock = f'12:{index:02d}'
        write('roster', gameClock=clock, teams=teams)
        write('frame', gameClock=clock, selection=1, sampledAt=int(now * 1000),
              selected={'player': 'A', 'hp': 80 - index, 'maxHp': 100})
        sample = reader.telemetry()
        now += gap
        assert reader.poll() is not None
        held = reader.telemetry()
        assert held['teams'] == teams and held['selected'] == sample['selected']
        assert held['sampledAt'] == sample['sampledAt'], 'a held sample must not get a fresh timestamp'
    # Roster continues while the selected HP label is unmeasurable.
    now += 1.2
    write('roster', gameClock='12:07', teams=teams)
    assert reader.telemetry()['teams'] == teams
    assert reader.telemetry()['selected'] == {}
    # Objective-only messages do not extend the life of a roster.
    now += 3.1
    objective = {'id': 'm:1', 'phase': 'warning', 'spawnedAt': None, 'gameClock': '12:10'}
    write('rift', rift=objective)
    assert reader.telemetry()['teams'] == []
    write('roster', gameClock='12:12', teams=teams)
    write('frame', gameClock='12:12', selection=2, sampledAt=int(now * 1000),
          selected={'player': 'B', 'hp': 22, 'maxHp': 100})
    assert reader.telemetry()['selected']['player'] == 'B'
    write('frame', gameClock='12:13', selection=2, selected=None)
    assert reader.telemetry()['selected'] == {}, 'confirmed free camera clears immediately'
    with log.open('a') as output:
        output.write('[HostStateManager] Host activate: Loading (dl_hideout)\n')
    reader.poll()
    assert reader.telemetry() is None


def test_real_match_id_change_clears_held_data_even_without_host_log(tmp_path, monkeypatch):
    now = 100.0
    monkeypatch.setattr(time, 'monotonic', lambda: now)
    log = tmp_path / 'console.log'
    log.touch()
    reader = PanoramaHealthLog(log)
    with log.open('a') as output:
        output.write('[DOA-MATCH-ID] 147587077\n')
        for kind, fields in [('roster', {'teams': [{'side': 2,'players': [{'name': 'A'}]}]}),
                             ('frame', {'selection': 1, 'selected': {'player': 'A', 'hp': 50, 'maxHp': 100}})]:
            output.write('[DOA-TELEMETRY] ' + json.dumps(dict(version=1, kind=kind, stream='same-hud', gameClock='10:30', **fields)) + '\n')
    reader.poll()
    assert reader.telemetry()['selected']['player'] == 'A'
    now += .8
    with log.open('a') as output:
        output.write('[DOA-MATCH-ID] 147587078\n')
    reader.poll()
    assert reader.match_id == '147587078'
    assert reader.telemetry() is None


def test_partial_soul_values_survive_a_real_poll_roundtrip(tmp_path, monkeypatch):
    now = 100.0
    monkeypatch.setattr(time, 'monotonic', lambda: now)
    log = tmp_path / 'console.log'
    log.touch()
    reader = PanoramaHealthLog(log)
    def append(kind, **fields):
        with log.open('a') as output:
            output.write('[DOA-TELEMETRY] ' + json.dumps(dict(version=1, kind=kind, stream='m', gameClock='10:00', **fields)) + '\n')
        reader.poll()
    append('roster', teams=[{'side': 2, 'players': [{'name': 'A','souls':'10k'}]}])
    append('frame', selection=1, selected={'player':'A','hp':25,'maxHp':100,'insecureSouls':0})
    now += .25
    append('roster', teams=[{'side':2, 'players':[{'name':'A','souls':None}]}])
    append('frame', selection=1, selected={'player':'A','hp':24,'maxHp':100})
    assert reader.telemetry()['selected']['insecureSouls'] == 0
    assert reader.telemetry()['teams'][0]['players'][0]['souls'] == '10k'


def test_transient_missing_native_id_does_not_reset_active_match(tmp_path, monkeypatch):
    now = 100.
    monkeypatch.setattr(time, 'monotonic', lambda: now)
    path = tmp_path / 'console.log'
    path.touch()
    reader = PanoramaHealthLog(path)
    with path.open('a') as output:
        output.write('[DOA-MATCH-ID] 147587077\n')
        for kind, fields in [('roster', {'teams': [{'side': 2,'players': [{'name':'A'}]}]}),
                             ('frame', {'selection': 1,'selected':{'player':'A','hp':33,'maxHp':100}})]:
            output.write('[DOA-TELEMETRY] ' + json.dumps(dict(version=1, kind=kind, stream='m', gameClock='12:00', **fields)) + '\n')
    reader.poll()
    now += .5
    with path.open('a') as output:
        output.write('[DOA-MATCH-ID] \n')
    reader.poll()
    assert reader.match_id == '147587077'
    assert reader.telemetry()['selected']['player'] == 'A'
    now += 3.1
    assert reader.poll() is None
    assert reader.match_id is None and reader.telemetry() is None


def test_transient_console_sharing_error_does_not_discard_fresh_observation(tmp_path, monkeypatch):
    from pathlib import Path
    now = 100.
    monkeypatch.setattr(time, 'monotonic', lambda: now)
    path = tmp_path / 'console.log'
    path.touch()
    reader = PanoramaHealthLog(path)
    with path.open('a') as output:
        output.write('[DOA-MATCH-ID] 147587077\n')
        for kind, fields in [('roster', {'teams': [{'side':2,'players': [{'name':'A'}]}]}),
                             ('frame', {'selection':1, 'selected': {'player':'A','hp':34,'maxHp':100}})]:
            output.write('[DOA-TELEMETRY] ' + json.dumps(dict(version=1, kind=kind, stream='m', gameClock='12:01', **fields)) + '\n')
    reader.poll()
    original_stat = Path.stat
    def unavailable(self, *args, **kwargs):
        if self == path:
            raise PermissionError('temporary console sharing violation')
        return original_stat(self, *args, **kwargs)
    with monkeypatch.context() as permissions:
        permissions.setattr(Path, 'stat', unavailable)
        now += 1.2
        assert reader.poll() == ('A',34,100)
        assert reader.telemetry()['selected']['hp'] == 34
        now += 3.1
        assert reader.poll() is None and reader.telemetry() is None
    path.unlink()
    assert reader.poll() is None and reader.match_id is None


def test_roster_terminal_flag_survives_missing_clock_and_health(tmp_path):
    path = tmp_path / 'console.log'
    path.touch()
    reader = PanoramaHealthLog(path)
    with path.open('a') as log:
        log.write('[DOA-TELEMETRY] ' + json.dumps({
            'version': 1, 'kind': 'roster', 'stream': 'finished',
            'gameClock': None, 'teams': [], 'matchEnded': True}) + '\n')
    reader.poll()
    assert reader.telemetry()['matchEnded'] is True
    assert reader.telemetry()['midBossTimer'] is None



def test_native_end_signal_without_any_topbar_or_health(tmp_path):
    path = tmp_path / 'console.log'
    path.touch()
    reader = PanoramaHealthLog(path)
    def append(packet):
        with path.open('a') as log:
            log.write('[DOA-TELEMETRY] ' + json.dumps({'version': 1, 'stream': 'same', **packet}) + '\n')
        reader.poll()
    append({'kind': 'match-end', 'matchEnded': True, 'sampledAt': 1000})
    assert reader.telemetry()['matchEnded'] is True
    assert reader.telemetry()['teams'] == []
    append({'kind': 'roster', 'matchEnded': False, 'gameClock': '1:00', 'teams': []})
    assert reader.telemetry().get('matchEnded') is not True


def test_world_feed_delta_upserts_one_event_and_preserves_other_confirmed_rows(tmp_path):
    path = tmp_path / 'console.log'
    path.touch()
    reader = PanoramaHealthLog(path)
    a = {'id':'sampler:feed:1','kind':'kill','at':1800000000000,'actor':'A','target':'B'}
    b = {'id':'sampler:feed:2','kind':'kill','at':1800000000050,'actor':'C','target':'D'}

    def append(kind, events):
        with path.open('a') as log:
            log.write('[DOA-TELEMETRY] ' + json.dumps(dict(version=1, kind=kind, stream='sampler', events=events)) + '\n')
        reader.poll()

    append('world-feed', [a])
    append('world-feed-delta', [b])
    assert reader.telemetry()['events'] == [a,b]
    append('world-feed-delta', [{**a,'at':a['at']+1,'souls':123}])
    assert reader.telemetry()['events'] == [{**a,'souls':123},b]
    append('world-feed', [])
    assert not reader.telemetry()


def test_urn_delivery_uses_recent_held_marker_across_native_retransmits(tmp_path):
    path = tmp_path / 'console.log'
    path.touch()
    reader = PanoramaHealthLog(path)

    def send(kind, **fields):
        with path.open('a') as log:
            sample = dict(version=1, kind=kind, stream='game', matchLifecycle=1)
            log.write('[DOA-TELEMETRY] ' + json.dumps({**sample, **fields}) + '\n')
        reader.poll()
        return (reader.telemetry() or {}).get('events', [])

    # The 31:47 broadcast had an unnamed, teamless delivery 196 ms
    # after the 52 s uninterrupted holder reading. A prior owner died.
    holder = dict(name='Carrier B', carryingUrn=True, urnCarriedSeconds=52)
    roster = dict(gameClock='31:47', sampledAt=1797180194982, matchEnded=False,
                  teams=[dict(side=2, players=[holder])])
    pickup = dict(kind='urnPickup', id='game:feed:30', at=1797180143001,
                  gameClock='30:55', actor='Carrier B', actorSide=2)
    death = dict(kind='kill', id='game:feed:31', at=1797180144100,
                 gameClock='30:56', target='Carrier A', targetSide=3)
    delivery = dict(kind='urnDelivery', id='game:feed:32', at=1797180195178, gameClock='31:47')
    send('world-feed', events=[pickup, death])
    send('roster', **roster)
    confirmed = dict(delivery, actor='Carrier B', actorSide=2, durationSeconds=52)
    assert send('world-feed-delta', events=[delivery])[-1] == confirmed
    send('roster', teams=[], gameClock='31:48', sampledAt=1797180195732)
    assert send('world-feed', events=[pickup, death, delivery]) == [pickup, death, confirmed]
    assert send('world-feed-delta', events=[dict(delivery, souls=800)])[-1] == dict(confirmed, souls=800)
    # A late explicit actor from the row supersedes inferred details.
    actual = dict(delivery, actor='Another', actorSide=3, souls=800)
    assert send('world-feed-delta', events=[actual])[-1] == actual
    send('world-feed', events=[])
    for patch in (dict(sampledAt=delivery['at']-2000), dict(gameClock='31:42'),
                  dict(gameClock='31:48'), dict(matchEnded=True),
                  dict(teams=[dict(side=2, players=[holder, holder])]),
                  dict(teams=[dict(side=2, players=[dict(holder, urnCarriedSeconds=None)])])):
        send('roster', **{**roster, **patch})
        assert send('world-feed', events=[delivery]) == [delivery]
        send('world-feed', events=[])
    send('roster', **roster)
    for conflict in (dict(delivery, actorSide=3), dict(delivery, actor='Another')):
        assert send('world-feed', events=[conflict]) == [conflict]
        send('world-feed', events=[])
    for conflict in (dict(death, target='Carrier B', targetSide=2), dict(pickup, actor='Another')):
        assert send('world-feed', events=[dict(conflict, at=delivery['at']-50), delivery])[-1] == delivery
    assert send('world-feed', events=[delivery]) == [confirmed]
    assert send('world-feed', stream='another', events=[delivery]) == [delivery]

    # New samplers can resolve the marker between roster ticks. The inferred
    # name is private to the journal and can be superseded by a late label.
    inferred = dict(confirmed, actorFromMarker=True)
    assert send('world-feed-delta', events=[inferred])[-1] == confirmed
    assert send('world-feed-delta', events=[actual])[-1] == actual
    assert send('world-feed-delta', events=[inferred])[-1] == actual

    send('match-end', matchEnded=True, sampledAt=delivery['at']+100,
         finalEvidence='native-visible-match-end')
    teardown = dict(delivery, id='game:feed:33', at=delivery['at']+2000)
    assert send('world-feed-delta', events=[teardown]) == [actual]
    assert send('world-feed', events=[actual,teardown]) == [actual]


def test_native_patron_health_follows_current_roster_and_validates_stage(tmp_path, monkeypatch):
    import observer_assist.panorama_health as ph
    path=tmp_path/'console.log'
    path.touch()
    ticks=[100.0]
    monkeypatch.setattr(ph.time,'monotonic',lambda:ticks[0])
    reader=PanoramaHealthLog(path)
    def append(kind,**fields):
        with path.open('a') as f:
            f.write('[DOA-TELEMETRY] '+json.dumps(dict(version=1,kind=kind,stream='test',**fields))+'\n')
        reader.poll()
        return reader.telemetry()
    valid={'2':{'phase':0,'percent':60,'patron':'king'},'3':{'phase':1,'percent':25,'patron':'archmother'},'4':{'phase':1,'percent':55}}
    state=append('roster',gameClock='12:00',teams=[],patronHealth=valid)
    assert state['patronHealth']=={'2':valid['2'],'3':valid['3']}
    blocked={'2':{'phase':2,'percent':99},'3':{'phase':1,'percent':-1}}
    state=append('roster',gameClock='12:01',teams=[],patronHealth=blocked)
    assert state['patronHealth']=={'2':{'phase':2,'unavailable':True},'3':{'phase':1}}
    state=append('roster',gameClock='12:02',teams=[],patronHealth=valid)
    assert 'patronHealth' in state
    ticks[0]+=3.1
    assert not reader.telemetry() or 'patronHealth' not in reader.telemetry()
    state=append('roster',gameClock='12:03',teams=[],patronHealth=valid,matchEnded=True)
    assert 'patronHealth' not in state
    state=append('roster',gameClock='1:00',teams=[],matchEnded=False)
    assert 'patronHealth' not in state


def test_minimap_lifecycle_packet_is_independent_of_roster_and_clears_at_native_end(tmp_path,monkeypatch):
    import observer_assist.panorama_health as ph
    path=tmp_path/'console.log';path.touch()
    tick=[10.]
    wall=[100000]
    monkeypatch.setattr(ph.time,'monotonic',lambda:tick[0])
    monkeypatch.setattr(ph.time,'time_ns',lambda:wall[0]*1_000_000)
    reader=PanoramaHealthLog(path)
    def append(kind,**fields):
        with path.open('a') as log:
            log.write('[DOA-TELEMETRY] '+json.dumps(dict(version=1,kind=kind,stream='live',sampledAt=wall[0],**fields))+'\n')
        reader.poll()
    append('minimap-state',generation=1,enabled=True,visible=True,ended=False)
    assert reader.minimap_state()['visible']
    assert reader.telemetry() is None
    wall[0]+=500;tick[0]+=.5
    append('minimap-state',generation=1,enabled=True,visible=False,ended=False,terminalUntil=wall[0]+8000)
    assert reader.minimap_state()['terminalUntil']==wall[0]+8000
    tick[0]+=4;wall[0]+=4000
    assert reader.minimap_state()['visible'] is False
    append('match-end',matchEnded=True)
    assert reader.minimap_state()['ended'] is True
    assert 'terminalUntil' not in reader.minimap_state()
    tick[0]+=9;wall[0]+=9000
    assert reader.minimap_state() is None


def test_ingame_hud_is_transient_and_does_not_depend_on_minimap_visibility(tmp_path, monkeypatch):
    import observer_assist.panorama_health as ph
    path = tmp_path / 'console.log'
    path.touch()
    tick = [1.]
    monkeypatch.setattr(ph.time, 'monotonic', lambda: tick[0])
    monkeypatch.setattr(ph.time, 'time_ns', lambda: 100000 * 1_000_000)
    reader = PanoramaHealthLog(path)
    def submit(**fields):
        packet = dict(version=1, stream='s', kind='minimap-state', sampledAt=100000,
                      generation=2, enabled=False, visible=False, ended=False, ingameHudVisible=True)
        with path.open('a') as log:
            log.write('[DOA-TELEMETRY] ' + json.dumps({**packet, **fields}) + '\n')
        reader.poll()
        return (reader.minimap_state() or {}).get('ingameHudVisible')
    assert submit(sampledAt=98000) is None
    assert submit(ingameHudVisible='true') is None
    assert submit() is True
    assert submit(generation=1, ingameHudVisible=False) is True
    assert submit(ingameHudVisible=False) is None
    assert submit() is True
    assert submit(kind='match-end', matchEnded=True) is None
    assert submit(generation=3) is True
    tick[0] += 2
    assert reader.minimap_state() is None


def test_visible_terminal_winner_and_verified_live_roster_propagate(tmp_path):
    path=tmp_path/'console.log';path.touch();reader=PanoramaHealthLog(path)
    def append(kind, **values):
        with path.open('a') as log:
            log.write('[DOA-TELEMETRY] '+json.dumps({'version':1,'stream':'s','kind':kind,**values})+'\n')
        reader.poll()
    append('roster',gameClock='10:00',sampledAt=1000,matchEnded=False,nativeMatchLive=True,
           teams=[{'side':2,'players':[{'name':'A','heroId':1}]}])
    assert reader.telemetry()['nativeMatchLive'] is True
    assert reader.telemetry()['sampledAt']==1000
    append('match-end',sampledAt=2000,matchEnded=True,finalEvidence='native-visible-match-end')
    assert reader.telemetry()['finalEvidence']=='native-visible-match-end'
    assert reader.telemetry().get('winningSide') is None
    assert reader.telemetry().get('nativeMatchLive') is not True
    append('match-end',sampledAt=2200,matchEnded=True,finalEvidence='native-visible-match-end',winningSide=3)
    assert reader.telemetry()['winningSide']==3
    append('match-end',sampledAt=2300,matchEnded=True,finalEvidence='native-visible-match-end',winningSide=2)
    assert reader.telemetry()['winningSide']==3


def test_new_exact_native_id_supersedes_stale_broadcast_and_clears_terminal(tmp_path):
    path=tmp_path/'console.log'
    path.write_text('[HostStateManager] Host activate: Playing Broadcast (http://dist1-ord1.steamcontent.com/tv/141283358_1448222760)\n')
    reader=PanoramaHealthLog(path)
    assert reader.match_id=='141283358'
    with path.open('a') as log:
        log.write('[DOA-TELEMETRY] '+json.dumps({'version':1,'stream':'old','kind':'match-end','matchEnded':True,'sampledAt':1000,
                                               'finalEvidence':'native-visible-match-end','winningSide':2})+'\n')
    reader.poll();assert reader.telemetry()['matchEnded'] is True
    with path.open('a') as log: log.write('[DOA-MATCH-ID] 141283359\n')
    reader.poll()
    assert reader.match_id=='141283359' and reader.broadcast_url is None and reader.telemetry() is None
    assert PanoramaHealthLog(path).match_id=='141283359'


def test_native_dead_camera_without_health_remains_director_ready(tmp_path):
    log=tmp_path/'console.log'
    log.write_text('')
    reader=PanoramaHealthLog(log)
    reader.poll()
    packets=[dict(kind='roster',teams=[{'side':2,'players':[{'name':'A','hpPercent':0,'respawn':'15'}]},
                                      {'side':3,'players':[{'name':'B','hpPercent':100}]}],
                  nativeMatchLive=True,matchEnded=False),
             dict(kind='frame',selection=1,directorReady=True,selected={'player':'A','side':2,'dead':True})]
    with log.open('a') as f:
        for p in packets:
            f.write('[DOA-TELEMETRY] '+json.dumps(dict(version=1,stream='live',gameClock='5:10',sampledAt=1000,**p))+'\n')
    reader.poll()
    assert reader.director_ready()
    assert reader.telemetry()['selected']['dead'] is True
    assert 'hp' not in reader.telemetry()['selected']


def test_objective_bars_use_fast_frame_over_roster_and_explicit_empty(tmp_path):
    reader=PanoramaHealthLog(tmp_path/'console.log')
    def accept(kind, **extra):
        reader._accept(dict(version=1,kind=kind,stream='test',gameClock='10:00',**extra), time.monotonic())
        return reader.telemetry()
    old={'kind':'midboss','percent':80,'basisPoints':8000,'damaged':True}
    new={'kind':'midboss','percent':79,'basisPoints':7949,'damaged':True}
    accept('roster',teams=[],objectiveBars=[old],objectiveSelection=1)
    selected={'player':'A','hp':80,'maxHp':100}
    state=accept('frame',selected=selected,selection=1,objectiveBars=[new],objectiveSelection=1)
    assert state['objectiveBars']==[new] and state['objectiveFrame'] is True
    state=accept('roster',teams=[],objectiveBars=[old],objectiveSelection=1)
    assert state['objectiveBars']==[new]
    state=accept('frame',selected=selected,selection=1,objectiveBars=[],objectiveSelection=1)
    assert state['objectiveBars']==[]


def test_sampler_error_exposed_until_new_sampler_loads(tmp_path):
    path=tmp_path/'console.log'
    path.touch()
    reader=PanoramaHealthLog(path)
    with path.open('a') as log:
        log.write('[DOA-PANORAMA] sampler diagnostic: TypeError: bad panel\n')
    reader.poll()
    assert reader.sampler_error=='TypeError: bad panel'
    with path.open('a') as log:
        log.write('[DOA-PANORAMA] sampler loaded\n')
    reader.poll()
    assert reader.sampler_error is None
