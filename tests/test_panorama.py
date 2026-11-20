import csv
import json
from dataclasses import replace

from observer_assist.events import InterestEvent
from observer_assist.panorama import PanoramaLog, PanoramaSession, _parse, export_stats
from observer_assist.profile import Objective, Profile, Rect
from observer_assist.state import ControlState


def line(timestamp, state='sample', *, session='test'):
    roster = [
        {'player': f'Player {i}', 'hero': f'Hero {i}', 'point': [.1 + i * .05, .05],
         'kills': '10', 'deaths': '2', 'assists': '3', 'souls': '40k', 'selected': i == 0}
        for i in range(12)
    ]
    data = {'version': 1, 'session': session, 'state': state, 'time': round(timestamp * 1000),
            'map': [.8, .6, .19, .38], 'roster': roster, 'players': [
                {'id': 1, 'team': 1, 'x': .4, 'y': .4, 'portrait': 1},
                {'id': 2, 'team': 2, 'x': .5, 'y': .4, 'portrait': 2},
            ]}
    return ('[PanoramaScript] [ObserverTelemetry] ' + json.dumps(data) + '\n').encode()


def append(path, data):
    with path.open('ab') as file:
        file.write(data)


def test_tails_only_new_complete_lines(tmp_path):
    path = tmp_path / 'console.log'
    path.write_bytes(line(100))
    reader = PanoramaLog(path)
    assert reader.read() is None
    data = line(100.25)
    append(path, data[:-3])
    assert reader.read() is None
    append(path, data[-3:])
    assert reader.read().time == 100.25
    assert reader.read() is None
    reader.close()


def test_placeholder_kda_is_unknown_but_official_scoreboard_zeros_are_valid():
    prefix, data = line(100, state='final').split(b'[ObserverTelemetry] ')
    packet = json.loads(data)
    for row in packet['roster']:
        row.update(kills='0', deaths='0', assists='0')

    def frame():
        return _parse(prefix+b'[ObserverTelemetry] '+json.dumps(packet).encode())

    observed = frame()
    assert observed.has_stats() and observed.roster[0].souls == '40k'
    assert observed.roster[0].kills == observed.roster[0].deaths == observed.roster[0].assists == ''

    packet.update(source='scoreboard', match_id='100000005')
    official = frame()
    assert official.match_id == '100000005'
    assert official.roster[0].kills == official.roster[0].deaths == official.roster[0].assists == '0'


def test_reads_complete_positions_when_ranked_roster_is_truncated(tmp_path):
    path = tmp_path / 'console.log'
    path.touch()
    reader = PanoramaLog(path)
    first = line(100.25).split(b'"roster"')[0]
    # The legacy wire protocol emits the map and player positions before the roster.
    frame_data = json.loads(line(100.25).split(b'[ObserverTelemetry] ')[1])
    ordered = {key: frame_data[key] for key in ('version','session','state','time','map','players','roster')}
    row = first.split(b'{',1)[0] + json.dumps(ordered,separators=(',',':')).encode()
    split_at = row.index(b'"roster"') + len(b'"roster":[')
    append(path,row[:split_at] + b'{"player":"cut off' + row[:split_at])
    recovered = reader.read()
    assert recovered.time == 100.25
    assert len(recovered.players) == 2
    assert recovered.bounds == (.8,.6,.19,.38)
    assert recovered.roster == ()
    assert all(player.portrait is None for player in recovered.players)
    reader.close()


def test_reassembles_full_ranked_frame_across_reads(tmp_path):
    path = tmp_path / 'console.log'
    path.touch()
    reader = PanoramaLog(path)
    prefix, body = line(100).split(b'{',1)
    sample = json.loads(b'{' + body)
    sample['roster'][11]['player'] = 'Название игрока'
    encoded = json.dumps(sample,ensure_ascii=True)
    parts = [encoded[i:i+600] for i in range(0,len(encoded),600)]
    for index,part in enumerate(parts):
        packet = {'version':2,'session':'test','sequence':1,'index':index,'total':len(parts),'part':part}
        append(path,prefix + json.dumps(packet).encode() + b'\n')
        frame = reader.read()
        if index < len(parts)-1:
            assert frame is None
    assert frame.roster[11].player == 'Название игрока'
    assert frame.players[0].portrait == 1
    reader.close()


def test_panorama_events_have_shortcuts_and_map_geometry_and_clear_when_stale(tmp_path):
    path = tmp_path / 'console.log'
    path.touch()
    state = ControlState()
    state.toggle_analysis()
    clock = [100.]
    session = PanoramaSession(state, Profile(), path, ('1', '2'), clock=lambda: clock[0])
    session.tick(0)
    for index in range(1, 5):
        clock[0] += .25
        append(path, line(clock[0]))
        session.tick(index * .25)
    assert session.frame.desktop_map(Rect(10, 20, 1000, 500)) == Rect(810, 320, 190, 190)
    assert state.snapshot()[3][0].shortcut == '1'
    assert session.frame.roster[0].selected
    session.tick(2.1)
    assert not state.snapshot()[3]
    assert session.frame is None
    session.close()


def test_panorama_shows_only_numbered_zones_and_debounces_short_gaps(tmp_path):
    session = PanoramaSession(ControlState(),Profile(),tmp_path/'console.log',('1','2'))
    frame = _parse(line(100))
    event = InterestEvent(1,'CONTACT',.45,.4,.06,2,'contact',frozenset({1,2}),100,100,
                          focus_members=frozenset({1,2}))
    assert session._display_events([event],frame) == []
    bound = replace(frame,time=100.5)
    mature = replace(event,last_seen=bound.time)
    no_bindings = replace(bound,players=tuple(replace(player,portrait=None) for player in bound.players))
    assert session._display_events([mature],no_bindings) == []
    assert session._display_events([mature],bound)[0].shortcut == '1'
    assert session._display_events([],replace(bound,time=101.0))[0].shortcut == '1'
    assert session._display_events([],replace(bound,time=101.5)) == []


def test_large_position_jump_drops_velocity_instead_of_forecasting_a_teleport(tmp_path):
    path = tmp_path / 'console.log'
    path.touch()
    reader = PanoramaLog(path)
    session = PanoramaSession(ControlState(), Profile(), path, ())
    append(path, line(100))
    first = reader.read()
    session._track(first)
    session.frame = first
    append(path, line(100.25).replace(b'"x": 0.4', b'"x": 0.08'))
    after = reader.read()
    jumped, other = session._track(after)
    assert (jumped.x, jumped.vx, jumped.age) == (.08, 0, 0)
    assert other.age == .25
    reader.close()


def test_panorama_aligns_calibrated_objectives_to_the_native_map(tmp_path):
    path = tmp_path / 'console.log'
    path.touch()
    reader = PanoramaLog(path)
    append(path, line(100))
    frame = reader.read()
    profile = Profile(roi=Rect(820,305,150,175), target_size=(1000,500),
                      objectives=[Objective('Центр',1/3,.4)])
    session = PanoramaSession(ControlState(), profile, path, ())
    target, = session._event_profile(frame).objectives
    assert target.x == 70/190
    assert target.y == 75/190
    profile.roi = Rect(0,0,150,175)
    assert session._event_profile(frame).objectives == []
    reader.close()
def test_final_statistics_survive_hud_close_and_export_as_csv(tmp_path):
    path = tmp_path / 'console.log'
    path.touch()
    state = ControlState()
    state.toggle_analysis()
    session = PanoramaSession(state, Profile(), path, (), clock=lambda: 100)
    session.tick(0)
    append(path, line(100, state='final'))
    session.tick(.1)
    append(path, line(100, state='waiting_for_observer'))
    session.tick(.2)
    file = tmp_path / 'final.csv'
    export_stats(file, session.final_roster)
    with file.open(encoding='utf-8-sig', newline='') as stream:
        rows = list(csv.DictReader(stream))
    assert len(rows) == 12
    assert rows[0] == {'portrait': '1', 'player': 'Player 0', 'hero': 'Hero 0',
                       'kills': '10', 'deaths': '2', 'assists': '3', 'souls': '40k'}
    session.close()


def test_keeps_a_complete_last_snapshot_when_broadcast_ends_without_final_stats(tmp_path):
    path = tmp_path / 'console.log'
    path.touch()
    state = ControlState()
    state.toggle_analysis()
    session = PanoramaSession(state, Profile(), path, (), clock=lambda: 100)
    session.tick(0)
    append(path, line(99.8) + line(100, state='waiting_for_observer'))
    session.tick(.1)
    assert session.stats_frame.state == 'sample'
    assert session.stats_frame.time == 99.8
    assert len(session.stats_frame.roster) == 12
    assert session.final_roster == ()
    assert session.frame is None
    session.close()


def test_parser_remaps_a_shortcut_when_hud_order_differs_from_screen_order():
    raw = line(100)
    _, payload = raw.split(b'[ObserverTelemetry] ')
    data = json.loads(payload)
    data['roster'][0]['point'],data['roster'][1]['point'] = data['roster'][1]['point'],data['roster'][0]['point']
    frame = _parse(b'[PanoramaScript] [ObserverTelemetry] ' + json.dumps(data).encode())
    assert frame.roster[0].player == 'Player 1'
    assert frame.players[0].portrait == 2
