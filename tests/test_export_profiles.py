import csv
import io
import json
from argparse import Namespace
from contextlib import contextmanager
from pathlib import Path
from threading import Event, Thread
from time import monotonic
from urllib.error import HTTPError
from urllib.request import urlopen

import pytest

from stat_manager import stat_manager
from stat_manager.network_export import snapshot_payload, start_export


HISTORY = 'player:heroes:/history/soulsPerMinute'
MATCH = {'matchId': '42', 'teams': [{'side': 2, 'players': [{'name': 'Игрок', 'heroId': 11}]}]}


@contextmanager
def collecting(tmp_path, monkeypatch, **settings):
    feeds = {}
    ready = Event()
    stopped = Event()

    def poll(url, receive, *_args, **_kwargs):
        feeds[url.rsplit('/', 1)[-1]] = receive
        if {'stats', 'hero-stats', 'fight-recap'} <= feeds.keys():
            ready.set()

    monkeypatch.setattr(stat_manager, 'poll_endpoint', poll)
    monkeypatch.setattr(stat_manager, 'match_events', lambda *_: None)
    destination = tmp_path / 'export.csv'
    defaults = dict(source='http://localhost:53558/api/v1/stats', match_id=None, template=None,
                    csv=destination, sheet=None, archive=tmp_path / 'frames.jsonl', hidden_king_side=3)
    observe = settings.pop('observe', None)
    args = Namespace(**(defaults | settings))
    worker = Thread(target=stat_manager.run, args=(args,), kwargs={'stop': stopped, 'observe': observe}, daemon=True)
    worker.start()
    try:
        assert ready.wait(3)
        yield feeds, destination
    finally:
        stopped.set()
        worker.join(timeout=3)
        assert not worker.is_alive()


def csv_data(body):
    return list(csv.reader(io.StringIO(body, newline='')))


def wait_for_csv(path, condition):
    deadline = monotonic() + 3
    wait = Event()
    found = None
    while monotonic() < deadline:
        if path.exists():
            with path.open(encoding='utf-8', newline='') as source:
                found = list(csv.reader(source))
            if condition(found):
                break
        wait.wait(0.02)
    return found


def assert_csv(path, expected):
    assert wait_for_csv(path, lambda found: found == expected) == expected


def test_csv_picks_up_late_hero_history_without_a_new_match_frame(tmp_path, monkeypatch):
    with collecting(tmp_path, monkeypatch, player_columns=['base:name', HISTORY]) as (feeds, path):
        feeds['stats'](MATCH)
        headings = ['Ник', 'Герои · history/soulsPerMinute']
        assert_csv(path, [headings, ['Игрок', '']])
        feeds['hero-stats']({'matchId': '42', 'teams': [{'side': 2, 'players': [
            {'name': 'Игрок', 'heroId': 11, 'history': {'soulsPerMinute': 0}},
        ]}]})
        assert_csv(path, [headings, ['Игрок', '0']])


def test_csv_reacts_to_profile_edits_without_new_player_data(tmp_path, monkeypatch):
    from stat_manager.export_profiles import ExportProfile

    current = ExportProfile('overlay', 'Overlay', ['base:name'])
    with collecting(tmp_path, monkeypatch, profile_provider=lambda: current) as (feeds, path):
        feeds['stats'](MATCH)
        assert_csv(path, [['Ник'], ['Игрок']])
        current = ExportProfile('overlay', 'Overlay', ['base:name'], aliases={'base:name': 'nickname'})
        assert_csv(path, [['nickname'], ['Игрок']])


def test_switching_to_default_clears_global_profile_without_players(tmp_path, monkeypatch):
    from stat_manager.export_profiles import ExportProfile

    profile = ExportProfile('desk', 'Desk', ['global:match:/gameClock'],
                            aliases={'global:match:/gameClock': 'clock'})
    with collecting(tmp_path, monkeypatch, profile_provider=lambda: profile) as (feeds, path):
        feeds['stats']({'matchId': '42', 'gameClock': '01:20', 'teams': []})
        assert_csv(path, [['clock'], ['01:20']])
        profile = None
        assert_csv(path, [['Команда', 'Ник', 'Герой', 'Души', 'K', 'D', 'A', 'Урон', 'Объекты', 'Лечение']])


def test_csv_template_overrides_profile_columns(tmp_path, monkeypatch):
    from stat_manager.export_profiles import ExportProfile

    profile = ExportProfile('overlay', 'Overlay', ['base:name'])
    template = Path(stat_manager.__file__).with_name('RIODEADLOCK2 - MVP.csv')
    with collecting(tmp_path, monkeypatch, template=template, profile_provider=lambda: profile) as (feeds, path):
        feeds['stats'](MATCH)
        rows = wait_for_csv(path, lambda found: len(found) >= 30)
        assert len(rows) >= 30
        assert len(rows[0]) == 25
        assert rows[0][0] == 'HIDDEN KING'
        assert rows[1][16] == 'Игрок'


def test_global_only_profile_emits_one_row_without_players():
    from stat_manager.export_profiles import ExportProfile, render_export

    snapshots = {'match': {'matchId': '42', 'score/total': [{'~wins': 0}]}}
    profile = ExportProfile('score', 'Score', ['global:match:/score~1total/0/~0wins', 'global:match:/missing'],
                            aliases={'global:match:/score~1total/0/~0wins': 'wins', 'global:match:/missing': 'missing'})

    assert render_export(snapshots, profile, [], '42', []) == (('wins', 'missing'), [(0, '')])


def test_collector_exports_global_only_profile_before_players_arrive(tmp_path, monkeypatch):
    from stat_manager.export_profiles import ExportProfile

    profile = ExportProfile('estimate', 'Estimate', ['global:prediction:/status'],
                            aliases={'global:prediction:/status': 'status'})
    with collecting(tmp_path, monkeypatch, profile_provider=lambda: profile) as (feeds, path):
        feeds['stats']({'matchId': '42', 'status': 'waiting', 'teams': []})
        assert_csv(path, [['status'], ['unavailable']])


def test_prediction_ignores_stale_and_post_final_match_frames(tmp_path, monkeypatch):
    from stat_manager.export_profiles import ExportProfile

    amber = 'global:prediction:/amber'
    marker = 'global:recap:/marker'
    profile = ExportProfile('estimate', 'Estimate', [amber, marker], aliases={amber: 'amber', marker: 'marker'})
    with collecting(tmp_path, monkeypatch, profile_provider=lambda: profile) as (feeds, path):
        live_frame = {**MATCH, 'sampledAt': 2000, 'gameClock': '20:00',
                      'winProbability': {'amber': 70, 'sapphire': 30}}
        feeds['stats'](live_frame)
        feeds['fight-recap']({'marker': 1})
        assert_csv(path, [['amber', 'marker'], ['70.0', '1']])

        stale_frame = {**live_frame, 'sampledAt': 1000, 'winProbability': {'amber': 30, 'sapphire': 70}}
        feeds['stats'](stale_frame)
        feeds['fight-recap']({'marker': 2})
        assert_csv(path, [['amber', 'marker'], ['70.0', '2']])

        waiting_frame = {'matchId': '42', 'status': 'waiting', 'gameClock': '00:00', 'teams': []}
        feeds['stats'](waiting_frame)
        feeds['fight-recap']({'marker': 3})
        assert_csv(path, [['amber', 'marker'], ['', '3']])

        feeds['stats']({**live_frame, 'final': True, 'winningSide': 2})
        feeds['fight-recap']({'marker': 4})
        assert_csv(path, [['amber', 'marker'], ['100.0', '4']])

        feeds['stats']({**live_frame, 'sampledAt': 3000})
        feeds['fight-recap']({'marker': 5})
        assert_csv(path, [['amber', 'marker'], ['100.0', '5']])

        feeds['stats'](waiting_frame)
        feeds['fight-recap']({'marker': 6})
        assert_csv(path, [['amber', 'marker'], ['100.0', '6']])

        feeds['stats'](OSError('connection closed'))
        feeds['fight-recap']({'marker': 7})
        assert_csv(path, [['amber', 'marker'], ['100.0', '7']])


@pytest.mark.parametrize(('is_final', 'live_value', 'stopped_value'),
                         [(False, '70.0', ''), (True, '100.0', '100.0')])
def test_csv_rewrites_only_provisional_prediction_on_stop(tmp_path, monkeypatch, is_final, live_value, stopped_value):
    from stat_manager.export_profiles import ExportProfile

    profile = ExportProfile('desk', 'Desk', ['base:name', 'global:prediction:/amber'],
                            aliases={'base:name': 'name', 'global:prediction:/amber': 'amber'})
    real_write = stat_manager.write_csv
    writes = []

    def write(path, rows):
        writes.append(rows)
        real_write(path, rows)

    monkeypatch.setattr(stat_manager, 'write_csv', write)
    with collecting(tmp_path, monkeypatch, profile_provider=lambda: profile) as (feeds, path):
        feeds['stats']({**MATCH, 'final': is_final, 'winningSide': 2,
                        'winProbability': {'amber': 70, 'sapphire': 30}})
        assert_csv(path, [['name', 'amber'], ['Игрок', live_value]])
        live_writes = len(writes)

    assert csv_data(path.read_text(encoding='utf-8')) == [['name', 'amber'], ['Игрок', stopped_value]]
    assert len(writes) == live_writes + (0 if is_final else 1)


def test_stop_flushes_prediction_update_pending_behind_sheet_writer_interval(tmp_path, monkeypatch):
    from stat_manager.export_profiles import ExportProfile

    profile = ExportProfile('desk', 'Desk', ['base:name', 'global:prediction:/amber'],
                            aliases={'base:name': 'name', 'global:prediction:/amber': 'amber'})
    live = [('name', 'amber'), ('Игрок', 70.0)]
    unavailable = [('name', 'amber'), ('Игрок', '')]
    written, pending = Event(), Event()
    writes = []

    def write(rows):
        writes.append(rows)
        if rows == live:
            written.set()

    def observe(kind, value):
        if kind == 'table' and value == unavailable:
            pending.set()

    monkeypatch.setattr(stat_manager, 'sheets_writer', lambda *_: write)
    with collecting(tmp_path, monkeypatch, profile_provider=lambda: profile, observe=observe,
                    csv=None, sheet='fixture', tab='Fixture', credentials=tmp_path / 'credentials.json') as (feeds, _):
        feeds['stats']({**MATCH, 'winProbability': {'amber': 70, 'sapphire': 30}})
        assert written.wait(3)
        feeds['stats'](OSError('connection closed'))
        assert pending.wait(3)

    assert writes[-2:] == [live, unavailable]
    assert writes.count(unavailable) == 1


def test_collector_waits_for_source_tv_decoder_to_finish_on_stop(tmp_path, monkeypatch):
    ready, draining, finished, release, stop, returned = (Event() for _ in range(6))

    def read_records(_match_id, _receive, stopped):
        ready.set()
        assert stopped.wait(3)
        draining.set()
        assert release.wait(3)
        finished.set()

    def collect():
        stat_manager.run(args, stop=stop)
        returned.set()

    monkeypatch.setattr(stat_manager, 'read_records', read_records)
    args = Namespace(match_id='42', template=None, archive=tmp_path / 'frames.jsonl', csv=None, sheet=None)
    worker = Thread(target=collect, daemon=True)
    worker.start()
    try:
        assert ready.wait(3)
        stop.set()
        assert draining.wait(3)
        assert not returned.wait(0.2)
    finally:
        stop.set()
        release.set()
        worker.join(3)
        assert finished.wait(3)
    assert returned.is_set()
    assert not worker.is_alive()


def test_single_row_keeps_twelve_numbered_slots_when_players_are_missing():
    from stat_manager.export_profiles import ExportProfile, render_export

    keys = ['base:kills', 'global:match:/gameClock', 'base:name']
    profile = ExportProfile('slots', 'Slots', keys, 'single_row',
                            dict(zip(keys, ('kills', 'clock', 'name'))))
    snapshots = {'match': {'gameClock': '01:20'}}
    data = [(3, 5, {'name': 'Last'}), (2, 2, {'name': 'Third'})]
    ordinary = [('Sapphire', 'Last', '', '', 5), ('Amber', 'Third', '', '', 0)]
    headers, rows = render_export(snapshots, profile, data, None, ordinary)

    assert len(headers) == 25
    assert headers[0] == 'clock'
    expected_slots = [f'{team}_{slot}_{field}' for team in ('amber', 'sapphire')
                      for slot in range(1, 7) for field in ('kills', 'name')]
    assert headers[1:] == tuple(expected_slots)
    assert rows == [('01:20', '', '', '', '', 0, 'Third', '', '', '', '', '', '',
                     '', '', '', '', '', '', '', '', '', '', 5, 'Last')]
    assert render_export(snapshots, profile, [], None, []) == (headers, [('01:20', *([''] * 24))])


def test_compacted_roster_updates_known_players_in_their_original_slots(tmp_path, monkeypatch):
    from stat_manager.export_profiles import ExportProfile

    profile = ExportProfile('slots', 'Slots', ['base:name', 'base:kills'], 'single_row',
                            {'base:name': 'name', 'base:kills': 'kills'})
    headings = [f'{team}_{slot}_{field}' for team in ('amber', 'sapphire')
                for slot in range(1, 7) for field in ('name', 'kills')]
    a, b, c = ({'name': name, 'heroId': hero, 'kills': 0} for hero, name in enumerate('ABC', 1))
    with collecting(tmp_path, monkeypatch, profile_provider=lambda: profile) as (feeds, path):
        feeds['stats']({'matchId': '43', 'teams': [{'side': 2, 'players': [a, b, c]}]})
        assert_csv(path, [headings, ['A', '0', 'B', '0', 'C', '0', *([''] * 18)]])
        feeds['stats']({'matchId': '43', 'teams': [{'side': 2, 'players': [a, {**c, 'kills': 2}]}]})
        assert_csv(path, [headings, ['A', '0', 'B', '0', 'C', '2', *([''] * 18)]])


def test_successive_partial_rosters_do_not_displace_confirmed_players(tmp_path, monkeypatch):
    from stat_manager.export_profiles import ExportProfile

    profile = ExportProfile('slots', 'Slots', ['base:name', 'base:kills'], 'single_row',
                            {'base:name': 'name', 'base:kills': 'kills'})
    headings = [f'{team}_{slot}_{field}' for team in ('amber', 'sapphire')
                for slot in range(1, 7) for field in ('name', 'kills')]
    a, b, c = ({'name': name, 'heroId': hero, 'kills': 0} for hero, name in enumerate('ABC', 1))
    with collecting(tmp_path, monkeypatch, profile_provider=lambda: profile) as (feeds, path):
        feeds['stats']({'matchId': '43', 'teams': [{'side': 2, 'players': [a, c]}]})
        assert_csv(path, [headings, ['A', '0', 'C', '0', *([''] * 20)]])
        feeds['stats']({'matchId': '43', 'teams': [{'side': 2, 'players': [b, {**c, 'kills': 1}]}]})
        assert_csv(path, [headings, ['A', '0', 'C', '1', 'B', '0', *([''] * 18)]])
        feeds['stats']({'matchId': '43', 'teams': [{'side': 2, 'players': [a, {**b, 'kills': 2}, c]}]})
        assert_csv(path, [headings, ['A', '0', 'C', '0', 'B', '2', *([''] * 18)]])


def test_partial_roster_never_claims_an_already_confirmed_slot():
    state = stat_manager.MatchState()
    roster = [{'name': name} for name in 'ABCDEF']
    assert state.update({'teams': [{'side': 2, 'players': roster}]})
    assert state.update({'teams': [{'side': 2, 'players': [{'name': 'G'}, *roster[1:3]]}]})
    assert [player['name'] for _, _, player in state.player_slots()] == list('ABCDEF')


@pytest.mark.parametrize('final_match', ['42', '43'])
def test_older_final_frame_is_archived_without_replacing_current_match(tmp_path, monkeypatch, final_match):
    from stat_manager.export_profiles import ExportProfile

    cols = ['base:name', 'global:match:/gameClock', 'global:prediction:/amber', 'global:recap:/marker']
    headings = ['name', 'clock', 'amber', 'marker']
    current = {**MATCH, 'matchId': '43', 'gameClock': '20:00', 'sampledAt': 2000,
               'winProbability': {'amber': 70, 'sapphire': 30}}
    final = {**current, 'matchId': final_match, 'gameClock': '34:00', 'sampledAt': 1000,
             'final': True, 'winningSide': 3}
    profile = ExportProfile('desk', 'Desk', cols, aliases=dict(zip(cols, headings)))
    seen = []
    with collecting(tmp_path, monkeypatch, profile_provider=lambda: profile,
                    observe=lambda kind, value: seen.append((kind, value))) as (feeds, path):
        feeds['stats'](current)
        feeds['fight-recap']({'marker': 1})
        assert_csv(path, [headings, ['Игрок', '20:00', '70.0', '1']])
        feeds['stats'](final)
        feeds['fight-recap']({'marker': 2})
        assert_csv(path, [headings, ['Игрок', '20:00', '70.0', '2']])
        assert ('match', final) not in seen
        archived = [json.loads(line) for line in (tmp_path / 'frames.jsonl').read_text(encoding='utf-8').splitlines()]
        assert {'source': 'match', 'data': final} in archived


def test_newer_match_can_first_appear_as_a_final_snapshot(tmp_path, monkeypatch):
    from stat_manager.export_profiles import ExportProfile

    cols = ['base:name', 'global:match:/matchId', 'global:prediction:/sapphire']
    headings = ['name', 'match', 'sapphire']
    profile = ExportProfile('desk', 'Desk', cols, aliases=dict(zip(cols, headings)))
    with collecting(tmp_path, monkeypatch, profile_provider=lambda: profile) as (feeds, path):
        feeds['stats']({**MATCH, 'matchId': '43', 'sampledAt': 2000,
                        'winProbability': {'amber': 70, 'sapphire': 30}})
        assert_csv(path, [headings, ['Игрок', '43', '30.0']])
        feeds['stats']({'matchId': '44', 'sampledAt': 3000, 'final': True, 'winningSide': 3,
                        'teams': [{'side': 3, 'players': [{'name': 'Winner'}]}]})
        assert_csv(path, [headings, ['Winner', '44', '100.0']])


@pytest.mark.parametrize(('current_stamp', 'final_stamp'), [(2000, None), (2000, 2000), (None, 3000)])
def test_cross_match_final_requires_a_confirmed_newer_timestamp(current_stamp, final_stamp):
    state = stat_manager.MatchState()
    assert state.update({**MATCH, 'matchId': '43', 'sampledAt': current_stamp})
    assert not state.update({**MATCH, 'matchId': '44', 'sampledAt': final_stamp, 'final': True, 'winningSide': 3})
    assert state.match_id == '43' and not state.final


def test_rejected_live_frame_does_not_announce_source_recovery(tmp_path, monkeypatch):
    from stat_manager.export_profiles import ExportProfile

    cols = ['global:prediction:/amber', 'global:recap:/marker']
    headings = ['amber', 'marker']
    live = {**MATCH, 'sampledAt': 2000, 'winProbability': {'amber': 70, 'sapphire': 30}}
    profile = ExportProfile('desk', 'Desk', cols, aliases=dict(zip(cols, headings)))
    seen = []
    with collecting(tmp_path, monkeypatch, profile_provider=lambda: profile,
                    observe=lambda kind, value: seen.append((kind, value))) as (feeds, path):
        feeds['stats'](live)
        feeds['fight-recap']({'marker': 1})
        assert_csv(path, [headings, ['70.0', '1']])
        feeds['stats'](OSError('connection closed'))
        stale = {**live, 'sampledAt': 1000}
        feeds['stats'](stale)
        feeds['fight-recap']({'marker': 2})
        assert_csv(path, [headings, ['', '2']])
        assert ('source_ready', None) not in seen
        archived = [json.loads(line) for line in (tmp_path / 'frames.jsonl').read_text(encoding='utf-8').splitlines()]
        assert {'source': 'match', 'data': stale} in archived

        feeds['stats']({**live, 'sampledAt': 3000})
        feeds['fight-recap']({'marker': 3})
        assert_csv(path, [headings, ['70.0', '3']])
        assert seen.count(('source_ready', None)) == 1


def test_waiting_new_match_clears_old_roster_and_rejects_retired_match():
    state = stat_manager.MatchState()
    assert state.update({**MATCH, 'matchId': '43', 'sampledAt': 2000})
    assert state.update({'matchId': '44', 'status': 'waiting', 'teams': []})
    assert state.match_id == '44'
    assert state.player_slots() == []
    assert not state.update({**MATCH, 'matchId': '43', 'sampledAt': 3000, 'final': True, 'winningSide': 2})
    assert not state.update({**MATCH, 'matchId': '43', 'sampledAt': 4000})


def test_same_nickname_player_fields_use_their_hero_ids():
    from stat_manager.export_profiles import ExportProfile, render_export

    first = {'name': 'Twin', 'heroId': 1}
    second = {'name': 'Twin', 'heroId': 2}
    snapshots = {'match': {'teams': [{'side': 2, 'players': [{**first, 'x': 0}, {**second, 'x': 2}]}]},
                 'heroes': {'teams': [{'side': 2, 'players': [{**second, 'x': 4}, {**first, 'x': 6}]}]}}
    columns = ['player:match:/x', 'player:heroes:/x']
    profile = ExportProfile('desk', 'Desk', columns, aliases=dict(zip(columns, ('current', 'history'))))
    ordinary = [('Amber', 'Twin'), ('Amber', 'Twin')]
    assert render_export(snapshots, profile, [(2, first), (2, second)], None, ordinary) == (
        ('current', 'history'), [(0, 6), (2, 4)])


def test_same_nickname_player_fields_prefer_account_ids():
    from stat_manager.export_profiles import ExportProfile, render_export

    first = {'name': 'Twin', 'heroId': 1, 'accountId': 101}
    second = {'name': 'Twin', 'heroId': 1, 'accountId': 102}
    snapshots = {'heroes': {'teams': [{'side': 2, 'players': [
        {**second, 'name': 'Changed', 'x': 4}, {'name': 'Twin', 'heroId': 1, '_accountId': '101', 'x': 6},
    ]}]}}
    profile = ExportProfile('desk', 'Desk', ['player:heroes:/x'], aliases={'player:heroes:/x': 'history'})
    ordinary = [('Amber', 'Twin'), ('Amber', 'Twin')]
    assert render_export(snapshots, profile, [(2, first), (2, second)], None, ordinary) == (
        ('history',), [(6,), (4,)])


def test_ambiguous_supplemental_player_value_stays_missing():
    from stat_manager.export_profiles import ExportProfile, render_export

    snapshots = {'heroes': {'teams': [{'side': 2, 'players': [{'name': 'Twin', 'x': 4}]}]}}
    profile = ExportProfile('desk', 'Desk', ['player:heroes:/x'], aliases={'player:heroes:/x': 'history'})
    players = [(2, 0, {'name': 'Twin', 'heroId': 1}), (2, 1, {'name': 'Twin', 'heroId': 2})]
    ordinary = [('Amber', 'Twin'), ('Amber', 'Twin')]

    assert render_export(snapshots, profile, players, None, ordinary) == (('history',), [('',), ('',)])


def test_history_capture_ignores_ambiguous_compacted_roster(tmp_path):
    from stat_manager.history import HistoryStore
    from stat_manager.history_capture import HistoryCapture

    store = HistoryStore(tmp_path / 'history.sqlite3')
    try:
        capture = HistoryCapture(store, season='Winter')
        capture.observe('match', {'matchId': '43', 'teams': [{'side': 2, 'players': [
            {'name': 'Same', 'heroId': 1, 'accountId': 100, 'kills': 2},
            {'name': 'Same', 'heroId': 2, 'accountId': 200, 'kills': 4},
        ]}]})
        capture.observe('match', {'matchId': '43', 'teams': [{'side': 2, 'players': [
            {'name': 'Same', 'kills': 13},
        ]}]})
        capture.observe('match', {'matchId': '43', 'final': True, 'winningSide': 2})

        players = store.matches()[0]['players']
        assert [(player['account_id'], player['kills']) for player in players] == [('100', 2), ('200', 4)]
    finally:
        store.close()


def test_full_current_roster_shape_does_not_resolve_tied_weak_player_identity():
    from stat_manager.export_profiles import ExportProfile, render_export

    known = [{'name': 'Same', 'heroId': 1}, {'name': 'Same', 'heroId': 2}]
    other = [{'name': name} for name in 'ABCD']
    current = [{'name': 'Same', 'x': 6}, {'name': 'Same', 'x': 4}, *other]
    snapshots = {'match': {'teams': [{'side': 2, 'players': current}]}}
    profile = ExportProfile('desk', 'Desk', ['player:match:/x'], aliases={'player:match:/x': 'score'})
    players = [(2, slot, player) for slot, player in enumerate([*known, *other])]
    ordinary = [('Amber', player['name']) for _, _, player in players]

    assert render_export(snapshots, profile, players, None, ordinary) == (('score',), [('',)] * 6)


def test_roster_reserves_confirmed_hero_before_same_name_partial_identity():
    state = stat_manager.MatchState()
    first = {'name': 'Twin', 'heroId': 1, 'kills': 4}
    second = {'name': 'Twin', 'heroId': 2, 'kills': 5}
    assert state.update({'teams': [{'side': 2, 'players': [first, second]}]})
    assert state.update({'teams': [{'side': 2, 'players': [{'name': 'Twin', 'kills': 7}, {**first, 'kills': 8}]}]})

    assert [(index, player['heroId'], player['kills']) for _, index, player in state.player_slots()] == [
        (0, 1, 8), (1, 2, 7),
    ]


@pytest.mark.parametrize('columns', [['bogus'], ['global:match:/score', 'bogus'],
                                     ['base:name', 'base:name'], ['global:match:/invalid~2'], []])
def test_invalid_profile_columns_do_not_change_the_export_schema(columns):
    from stat_manager.export_profiles import ExportProfile

    with pytest.raises(ValueError):
        ExportProfile.from_dict({'id': 'desk', 'name': 'Desk', 'columns': columns})


def test_legacy_column_migration_retains_the_valid_part(tmp_path, monkeypatch):
    with collecting(tmp_path, monkeypatch, player_columns=['base:name', 'bogus']) as (feeds, path):
        feeds['stats'](MATCH)
        assert_csv(path, [['Ник'], ['Игрок']])


def test_profile_renders_nonfinite_base_metric_as_blank():
    from stat_manager.export_profiles import DEFAULT_PROFILE, csv_text, profile_rows, render_export

    name = {'name': 'P'}
    table = render_export({}, DEFAULT_PROFILE, [(2, name)], None,
                          [('Amber', 'P', '', float('nan'), '', '', '', 0, '', '')])
    assert table[1][0][3] == ''
    assert csv_data(csv_text(*table))[1][3] == ''
    assert profile_rows(*table)[0]['Души'] == ''
    assert table[1][0][7] == 0


@pytest.mark.parametrize(('value', 'expected'), [([0, 1], '[0,1]'),
                                                  ({'показатель': [0, 1]}, '{"показатель":[0,1]}'),
                                                  ({'unavailable': [float('nan')]}, '')])
def test_profile_serializes_global_container_pointers_consistently(value, expected):
    from stat_manager.export_profiles import ExportProfile, csv_text, profile_rows, render_export

    profile = ExportProfile('desk', 'Desk', ['global:match:/score'], aliases={'global:match:/score': 'score'})
    table = render_export({'match': {'score': value}}, profile, [], None, [])
    assert table == (('score',), [(expected,)])
    assert csv_data(csv_text(*table)) == [['score'], [expected]]
    assert profile_rows(*table) == [{'score': expected}]


def test_csv_serialization_quotes_values_and_preserves_unicode():
    from stat_manager.export_profiles import csv_text, profile_rows

    headers = ('Имя, команда', 'Урон')
    rows = [('Игрок "А"\nпервый', 0)]

    assert csv_text(headers, rows) == '"Имя, команда",Урон\r\n"Игрок ""А""\nпервый",0\r\n'
    assert profile_rows(headers, rows) == [{'Имя, команда': 'Игрок "А"\nпервый', 'Урон': 0}]


def test_profile_settings_round_trip_without_sharing_mutable_inputs():
    from stat_manager.export_profiles import ExportProfile

    columns = ['base:name']
    aliases = {'base:name': 'Игрок'}
    profile = ExportProfile('obs_1', 'Основной', columns, 'players', aliases)
    aliases['base:name'] = 'New name'
    columns.append('base:hero')
    settings = profile.to_dict()

    assert ExportProfile.from_dict(json.loads(json.dumps(settings))) == profile
    assert profile.columns == ('base:name',)
    assert profile.aliases == {'base:name': 'Игрок'}
    settings['aliases']['base:name'] = 'New name'
    assert profile.aliases['base:name'] == 'Игрок'


@pytest.mark.parametrize('identifier', ['../overlay', 'foo/bar', 'foo\\bar', 'foo%2fbar', 'foo?x=1'])
def test_profile_rejects_ids_that_are_not_safe_segments(identifier):
    from stat_manager.export_profiles import ExportProfile

    with pytest.raises(ValueError):
        ExportProfile(identifier, 'Overlay')


def test_profile_json_and_csv_urls_use_existing_token_and_live_values():
    tables = {'desk-1': (('Игрок', 'K'), [('Студия', 0)])}
    server = start_export('127.0.0.1/8', 'local-key', lambda: snapshot_payload({}, []), port=0,
                          profiles_snapshot=lambda: tables)
    try:
        json_link = server.profile_url('desk-1')
        csv_link = server.profile_url('desk-1', 'csv')
        assert '/api/v1/exports/desk-1.json?' in json_link
        assert '/api/v1/exports/desk-1.csv?' in csv_link
        for link in (json_link, csv_link):
            with pytest.raises(HTTPError) as invalid:
                urlopen(link.replace('local-key', 'other'), timeout=2)
            assert invalid.value.code == 403
            with pytest.raises(HTTPError) as missing:
                urlopen(link.partition('?')[0], timeout=2)
            assert missing.value.code == 403
        with urlopen(json_link, timeout=2) as response:
            assert response.headers.get_content_type() == 'application/json'
            assert json.load(response) == [{'Игрок': 'Студия', 'K': 0}]
        tables = {'desk-1': (('Игрок', 'K'), [('Студия, 2', 0)])}
        with urlopen(csv_link, timeout=2) as response:
            assert response.headers.get_content_type() == 'text/csv'
            assert csv_data(response.read().decode('utf-8')) == [['Игрок', 'K'], ['Студия, 2', '0']]
        tables = {}
        with pytest.raises(HTTPError) as missing:
            urlopen(json_link, timeout=2)
        assert missing.value.code == 404
        with pytest.raises(ValueError):
            server.profile_url('../desk-1')
    finally:
        server.close()


def test_same_id_reconnect_waits_for_monotonic_clock_and_preserves_native_final():
    state=stat_manager.MatchState()
    live={'matchId':'43','gameClock':'20:00','sampledAt':1000,'teams':[{'side':2,'players':[
        {'name':'A','heroId':1,'accountId':101,'kills':8},{'name':'B','heroId':2,'kills':3}]}]}
    assert state.update(live)
    assert state.update({'status':'waiting','teams':[]})
    rewound={'matchId':'43','gameClock':'00:10','sampledAt':2000,'teams':[{'side':2,'players':[{'name':'A','heroId':1,'kills':0}]}]}
    assert not state.update(rewound)
    assert state.match_id=='43' and state.clock==1200 and len(state.player_slots())==2
    assert state.update({**rewound,'gameClock':'21:00','sampledAt':3000,'teams':[{'side':2,'players':[{'name':'A','heroId':1,'kills':9}]}]})
    assert state.player_slots()[0][2]['accountId']==101
    assert state.update({'matchId':'43','matchEnded':True,'final':True,'gameClock':'00:00','sampledAt':4000,'teams':[]})
    assert state.final and state.winner is None and state.clock==1260
    assert state.player_slots()[0][2]['kills']==9


def test_source_tv_retries_transport_failure_same_id_without_fabricating_end(monkeypatch):
    from threading import Event
    calls=[];events=[];stopped=Event()
    def reader(ident,receive,_stop):
        calls.append(ident)
        if len(calls)==1:
            receive({'type':'error','message':'connection lost'})
        else:
            receive({'type':'snapshot','gameSeconds':300,'players':[]})
            receive({'type':'end'})
    monkeypatch.setattr(stat_manager,'read_records',reader)
    stat_manager.follow_source_tv('42',events.append,stopped,retry_delay=.01)
    assert calls==['42','42']
    assert [event['type'] for event in events]==['error','snapshot','end']
    assert all('final' not in event and 'winningSide' not in event for event in events)
