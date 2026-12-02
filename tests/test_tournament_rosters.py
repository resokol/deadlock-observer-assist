import base64
import struct
import zlib

import pytest

from observer_assist.tournaments import TournamentHistory, TournamentStore, validate_tournament


def frame(match='101'):
    return {'matchId': match, 'gameClock': '20:00', 'teams': [
        {'side': 2, 'name': 'Alpha', 'players': [
            {'name': 'Ada', '_accountId': 101, 'heroId': 11, 'heroDamage': 2000},
            {'name': 'Cyd', 'accountId': 103, 'heroId': 13},
        ]},
        {'side': 3, 'name': 'Beta', 'players': [
            {'name': 'Ben', '_accountId': '76561197960265830', 'heroId': 22, 'heroDamage': 1000},
        ]},
    ]}


def png_logo(width=1, height=1):
    def chunk(tag, content):
        return struct.pack('!I', len(content)) + tag + content + struct.pack('!I', zlib.crc32(tag + content))
    data = b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('!2I5B', width, height, 8, 6, 0, 0, 0))
    data += chunk(b'IDAT', zlib.compress((b'\0' + b'\x01\x02\x03\xff' * width) * height)) + chunk(b'IEND', b'')
    return 'data:image/png;base64,' + base64.b64encode(data).decode()


def test_import_creates_teams_deduplicates_and_assigns_by_account(tmp_path):
    with TournamentStore(tmp_path / 'db.sqlite') as db:
        tid = db.create('Cup')
        left, right, count = db.import_match(tid, frame())
        assert count == 3
        data = db.get(tid)
        assert [t['name'] for t in data['teams']] == ['Alpha', 'Beta']
        assert [p['accountId'] for p in data['teams'][0]['players']] == [101, 103]
        assert data['teams'][1]['players'][0]['accountId'] == 102
        assert db.import_match(tid, frame()) == (left, right, 0)
        assert db.get(tid) == data
        swapped = frame('102')
        swapped['teams'][0]['side'], swapped['teams'][1]['side'] = 3, 2
        assert db.import_match(tid, swapped) == (right, left, 0)
        assert db.get(tid) == data


def test_team_and_nickname_edits_preserve_results_and_resolve_renamed_steam_identity(tmp_path):
    database = tmp_path / 'db.sqlite'
    with TournamentStore(database) as db:
        tid = db.create('Cup')
        left, right, _ = db.import_match(tid, frame())
        db.record(tid, left, right, 2, frame())
        original_player = db.get(tid)['teams'][0]['players'][0]
        player_id = original_player['id']
        db.rename_team(tid, left, 'A Team')
        db.set_player_nickname(tid, left, player_id, 'On-air Ada')
        db.set_team_logo(tid, left, png_logo())
        renamed = frame('102')
        renamed['teams'][0]['players'][0]['name'] = 'Ada new Steam name'
        assert db.import_match(tid, renamed, left=left, right=right) == (left, right, 0)
        db.record(tid, left, right, 3, renamed)
    with TournamentStore(database) as again:
        data = again.get(tid)
        player = data['teams'][0]['players'][0]
        assert player['id'] == player_id and player['name'] == 'Ada'
        assert len(data['matches']) == 2
        history = TournamentHistory(validate_tournament(data), left, right)
        assert history.team_name(2) == 'A Team'
        assert history.team_logo(2) == png_logo()
        assert history.player_display_name(2, renamed['teams'][0]['players'][0]) == 'On-air Ada'
        assert history.player_display_name(2, {'name': 'Ada new Steam name'}) == 'On-air Ada'
        assert history.display_aliases(renamed)['Ada new Steam name'] == 'On-air Ada'
        assert history.history(renamed)[(101, 11)]['matches'] == 2
        again.set_team_logo(tid, left, None)
        again.set_player_nickname(tid, left, player_id, '')
        reset = TournamentHistory(again.get(tid), left, right)
        assert reset.team_logo(2) is None
        assert reset.player_display_name(2, {'name': 'Ada'}) is None


def test_import_conflict_rejects_without_moving_or_partially_writing(tmp_path):
    with TournamentStore(tmp_path / 'db.sqlite') as db:
        tid = db.create('Cup')
        left, right, _ = db.import_match(tid, frame())
        before = db.get(tid)
        invalid = frame('102')
        invalid['teams'][1]['players'][0]['_accountId'] = 101
        with pytest.raises(ValueError):
            db.import_match(tid, invalid, left=left, right=right)
        assert db.get(tid) == before
        with pytest.raises(ValueError):
            db.import_match(tid, frame('103'), left=right, right=left)
        assert db.get(tid) == before
        with pytest.raises(ValueError):
            db.rename_team(tid, left, 'Beta')
        assert db.get(tid) == before


def test_ambiguous_names_without_account_are_not_merged_or_aliased(tmp_path):
    with TournamentStore(tmp_path / 'db.sqlite') as db:
        tid = db.create('Cup')
        a, b = db.add_team(tid, 'First'), db.add_team(tid, 'Second')
        p = db.add_player(tid, a, 'Same', 100)
        db.add_player(tid, b, 'Same', 200)
        db.set_player_nickname(tid, a, p, 'Alias')
        before = db.get(tid)
        match = frame()
        match['teams'][0]['players'][0] = {'name': 'Same'}
        with pytest.raises(ValueError):
            db.import_match(tid, match)
        assert db.get(tid) == before
        history = TournamentHistory(before, a, b)
        assert history.display_aliases({'teams': [{'side': 2, 'players': [{'name': 'Same'}]},
                                                  {'side': 3, 'players': [{'name': 'Same'}]}]}) == {}
        assert history.player_display_name(2, {'name': 'Same'}) == 'Alias'


def test_team_logo_rejects_malformed_oversize_non_png_and_invalid_peer_payload(tmp_path):
    with TournamentStore(tmp_path / 'db.sqlite') as db:
        tid = db.create('Cup')
        a = db.add_team(tid, 'Alpha')
        for value in ('https://example.invalid/team.png', 'data:image/svg+xml;base64,AAAA',
                      'data:image/png;base64,AAAA', png_logo(129, 1), png_logo() + 'AA'):
            with pytest.raises(ValueError):
                db.set_team_logo(tid, a, value)
        assert 'logo' not in db.get(tid)['teams'][0]
        db.set_team_logo(tid, a, png_logo())
        good = db.get(tid)
        assert validate_tournament(good) == good
        good['teams'][0]['logo'] = 'data:image/png;base64,' + 'A' * 22000
        with pytest.raises(ValueError):
            validate_tournament(good)


def test_name_only_registration_is_not_arbitrarily_bound_to_one_of_two_accounts(tmp_path):
    with TournamentStore(tmp_path / 'db.sqlite') as db:
        tid = db.create('Cup')
        left, right = db.add_team(tid, 'Alpha'), db.add_team(tid, 'Beta')
        db.add_player(tid, left, 'Twin')
        snap = frame()
        snap['teams'][0]['players'] = [{'name': 'Twin', '_accountId': 200},
                                       {'name': 'Twin', '_accountId': 201}]
        before = db.get(tid)
        with pytest.raises(ValueError):
            db.import_match(tid, snap, left=left, right=right)
        assert db.get(tid) == before


def test_import_unknown_steam_id_and_missing_names_is_idempotent(tmp_path):
    with TournamentStore(tmp_path / 'db.sqlite') as db:
        tid = db.create('Cup')
        snap = frame()
        snap['teams'][0].pop('name')
        snap['teams'][1].pop('name')
        snap['teams'][0]['players'][0]['_accountId'] = 0
        left, right, _ = db.import_match(tid, snap)
        original = db.get(tid)
        assert original['teams'][0]['players'][0]['accountId'] is None
        assert db.import_match(tid, snap) == (left, right, 0)
        snap['teams'][0]['players'][0]['_accountId'] = 101
        assert db.import_match(tid, snap) == (left, right, 0)
        assert db.get(tid)['teams'][0]['players'][0]['accountId'] == 101
        assert db.get(tid)['teams'][0]['players'][0]['id'] == original['teams'][0]['players'][0]['id']
        before = db.get(tid)
        with pytest.raises(ValueError):
            db.import_match(tid, {'matchId': '123', 'teams': None})
        assert db.get(tid) == before
