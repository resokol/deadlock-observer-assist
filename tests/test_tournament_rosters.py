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


def test_individual_nickname_scale_persists_by_player_identity(tmp_path):
    from copy import deepcopy
    from observer_assist.hud_nicknames import with_tournament_display_names

    path = tmp_path / 'db.sqlite'
    actual = {'matchId': '123', 'gameClock': '20:00', 'teams': [
        {'side': 2, 'players': [{'name': 'Same', 'heroId': 1, '_accountId': 101}]},
        {'side': 3, 'players': [{'name': 'Same', 'heroId': 2, '_accountId': 102}]},
    ], 'selected': {'player': 'Same', 'heroId': 2}}
    with TournamentStore(path) as db:
        tid = db.create('Cup')
        left, right, _ = db.import_match(tid, actual)
        a = db.get(tid)['teams'][0]['players'][0]['id']
        b = db.get(tid)['teams'][1]['players'][0]['id']
        db.record(tid, left, right, 2, actual)
        db.set_player_nickname(tid, left, a, 'A')
        before = db.get(tid)['matches']
        db.set_player_nickname_scale(tid, left, a, 70)
        db.set_player_nickname_scale(tid, right, b, 140)
        assert db.get(tid)['matches'] == before
    with TournamentStore(path) as db:
        data = validate_tournament(db.get(tid))
        history = TournamentHistory(data, left, right)
        # The public HUD receives names and sizes, never the private account IDs.
        public = deepcopy(actual)
        for team in public['teams']:
            team['players'][0].pop('_accountId')
        decorated = with_tournament_display_names(public, {}, history, actual)
        assert decorated['teams'][0]['players'][0]['displayName'] == 'A'
        assert [team['players'][0]['nicknameScale'] for team in decorated['teams']] == [70, 140]
        assert decorated['selected']['nicknameScale'] == 140
        assert all('_accountId' not in t['players'][0] for t in decorated['teams'])
        assert all('nicknameScale' not in t['players'][0] for t in public['teams'])
        # No identity guessing for the selected player or a different Steam account.
        public['selected'].pop('heroId')
        ambiguous = with_tournament_display_names(public, {}, history, actual)
        assert 'nicknameScale' not in ambiguous['selected']
        assert history.player_nickname_scale(2, {'name': 'Same', 'accountId': 999}) == 100
        public['teams'][0]['players'][0]['accountId'] = 999
        assert 'nicknameScale' not in with_tournament_display_names(public, {}, history, actual)['teams'][0]['players'][0]
        db.set_player_nickname_scale(tid, left, a, 100)
        assert 'nicknameScale' not in db.get(tid)['teams'][0]['players'][0]
        history = TournamentHistory(db.get(tid), right, left)
        assert history.player_nickname_scale(2, {'name': 'Changed', '_accountId': 102}) == 140
        assert history.player_nickname_scale(3, {'name': 'Same', '_accountId': 101}) == 100


@pytest.mark.parametrize('invalid', [True, 59, 151, '80', 80.0, None])
def test_individual_nickname_scale_rejects_invalid_values(tmp_path, invalid):
    with TournamentStore(tmp_path / 'db.sqlite') as db:
        tid = db.create('Cup')
        left, _, _ = db.import_match(tid, frame())
        data = db.get(tid)
        player = data['teams'][0]['players'][0]
        with pytest.raises(ValueError):
            db.set_player_nickname_scale(tid, left, player['id'], invalid)
        assert db.get(tid) == data
        player['nicknameScale'] = invalid
        with pytest.raises(ValueError):
            validate_tournament(data)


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
                      'data:image/png;base64,AAAA', png_logo(513, 1), png_logo() + 'AA'):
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


def test_removing_rosters_is_persistent_and_preserves_confirmed_match_and_analytics(tmp_path):
    from observer_assist.tournament_analytics import tournament_analytics
    path = tmp_path / 'db.sqlite'
    with TournamentStore(path) as db:
        tid = db.create('Cup')
        left, right, _ = db.import_match(tid, frame())
        db.record(tid, left, right, 2, frame())
        before = db.get(tid)
        player_id = before['teams'][0]['players'][0]['id']
        unused_id = db.add_player(tid, left, 'Unused', 999)
        db.remove_player(tid, left, unused_id)
        db.remove_player(tid, left, player_id)
        db.remove_team(tid, right)
        data = db.get(tid)
        assert data['matches'] == before['matches']
        assert validate_tournament(data) == data
        assert data['teams'][1]['archived'] is True
        assert data['teams'][0]['players'][0]['archived'] is True
        assert data['teams'][0]['players'][2]['archived'] is True
        assert TournamentHistory(data, left, right).team_name(3) is None
        assert tournament_analytics(data)['teams'][0]['matches'] == 1
        with pytest.raises(ValueError):
            db.import_match(tid, frame('102'))
        with pytest.raises(ValueError):
            db.record(tid, left, right, 2, frame('102'))
        assert db.get(tid) == data
    with TournamentStore(path) as db:
        assert db.get(tid) == data
        assert db.add_team(tid, 'Beta') == right  # explicit restore
        assert db.add_player(tid, left, 'Ada', 101) == player_id
        restored = db.get(tid)
        assert not restored['teams'][1].get('archived')
        assert not restored['teams'][0]['players'][0].get('archived')
        assert restored['matches'] == before['matches']
        assert db.import_match(tid, frame('103')) == (left, right, 0)


def test_archived_roster_cannot_be_implicitly_reactivated_or_transferred(tmp_path):
    with TournamentStore(tmp_path / 'db.sqlite') as db:
        tid = db.create('Cup')
        left, right, _ = db.import_match(tid, frame())
        player_id = db.get(tid)['teams'][0]['players'][0]['id']
        db.remove_player(tid, left, player_id)
        before = db.get(tid)
        with pytest.raises(ValueError):
            db.import_match(tid, frame('102'), left=left, right=right)
        with pytest.raises(ValueError):
            db.add_player(tid, right, 'Ada', 101)
        assert db.get(tid) == before
        different = frame('103')
        different['teams'][0]['players'][0]['name'] = 'Different'
        different['teams'][0]['players'][0]['_accountId'] = 999
        assert db.import_match(tid, different, left=left, right=right) == (left, right, 1)
        assert db.get(tid)['teams'][0]['players'][0]['archived'] is True


def test_confirmed_import_restores_only_observed_archived_roster_with_stable_ids(tmp_path):
    with TournamentStore(tmp_path / 'db.sqlite') as db:
        tid = db.create('Cup')
        left, right, _ = db.import_match(tid, frame())
        db.record(tid, left, right, 2, frame())
        before = db.get(tid)
        player_id = before['teams'][0]['players'][0]['id']
        unused = db.add_player(tid, left, 'Absent', 999)
        db.set_player_nickname(tid, left, player_id, 'On-air Ada')
        db.remove_player(tid, left, player_id)
        db.remove_player(tid, left, unused)
        db.remove_team(tid, right)
        archived = db.get(tid)
        snap = frame('102')
        snap['teams'][0]['players'][0]['name'] = 'Changed Steam name'
        snap['teams'][0]['players'].append({'name': 'New', '_accountId': 104})
        assert db.known_match_teams(tid, snap, include_archived=True) == (left, right)
        with pytest.raises(ValueError):
            db.import_match(tid, snap, left=left, right=right)
        assert db.get(tid) == archived
        assert db.import_match(tid, snap, left=left, right=right, restore_archived=True) == (left, right, 2)
        data = db.get(tid)
        assert data['matches'] == before['matches']
        assert not data['teams'][1].get('archived')
        assert data['teams'][0]['players'][0]['id'] == player_id
        assert not data['teams'][0]['players'][0].get('archived')
        assert data['teams'][0]['players'][0]['displayName'] == 'On-air Ada'
        assert data['teams'][0]['players'][2]['archived'] is True
        assert db.import_match(tid, snap, restore_archived=True) == (left, right, 0)
        assert db.get(tid) == data


def test_confirmed_archive_restore_does_not_move_players_between_teams(tmp_path):
    with TournamentStore(tmp_path / 'db.sqlite') as db:
        tid = db.create('Cup')
        left, right, _ = db.import_match(tid, frame())
        player = db.get(tid)['teams'][0]['players'][0]
        db.remove_player(tid, left, player['id'])
        before = db.get(tid)
        with pytest.raises(ValueError):
            db.import_match(tid, frame('102'), left=right, right=left, restore_archived=True)
        assert db.get(tid) == before


def test_confirmed_restore_can_reuse_unique_legacy_nickname_without_duplicating(tmp_path):
    with TournamentStore(tmp_path / 'db.sqlite') as db:
        tid = db.create('Cup')
        left, right = db.add_team(tid, 'Alpha'), db.add_team(tid, 'Beta')
        legacy = db.add_player(tid, left, 'Ada')
        db.remove_player(tid, left, legacy)
        db.add_player(tid, right, 'Ben', 102)
        assert db.import_match(tid, frame(), left=left, right=right, restore_archived=True) == (left, right, 2)
        player = db.get(tid)['teams'][0]['players'][0]
        assert player['id'] == legacy and player['accountId'] == 101 and not player.get('archived')


def test_archived_account_only_player_requires_the_actual_steam_id(tmp_path):
    with TournamentStore(tmp_path / 'db.sqlite') as db:
        tid = db.create('Cup')
        left, right = db.add_team(tid, 'Alpha'), db.add_team(tid, 'Beta')
        player_id = db.add_player_by_account(tid, left, 101, nickname='Ada')
        db.remove_player(tid, left, player_id)
        before = db.get(tid)
        missing = frame()
        missing['teams'][0]['players'][0].pop('_accountId')
        with pytest.raises(ValueError, match='Steam ID'):
            db.import_match(tid, missing, left=left, right=right, restore_archived=True)
        assert db.get(tid) == before


def test_full_resolution_512_png_and_peer_data_are_accepted(tmp_path):
    with TournamentStore(tmp_path / 'db.sqlite') as db:
        tid = db.create('Cup')
        left = db.add_team(tid, 'Alpha')
        logo = png_logo(512, 512)
        db.set_team_logo(tid, left, logo)
        data = db.get(tid)
        assert validate_tournament(data) == data
        assert TournamentHistory(data, left).team_logo(2) == logo
        with pytest.raises(ValueError):
            db.set_team_logo(tid, left, png_logo(513, 512))
        data['teams'][0]['archived'] = 'yes'
        with pytest.raises(ValueError):
            validate_tournament(data)


def test_account_only_registration_tracks_renamed_players_without_a_nickname(tmp_path):
    path = tmp_path / 'db.sqlite'
    with TournamentStore(path) as db:
        tid = db.create('Cup')
        left, right = db.add_team(tid, 'Alpha'), db.add_team(tid, 'Beta')
        player_id = db.add_player_by_account(tid, left, '76561197960265829')
        db.add_player_by_account(tid, left, '103')
        db.add_player_by_account(tid, right, '102')
        initial = db.get(tid)
        assert initial['teams'][0]['players'][0] == {
            'id': player_id, 'name': 'Steam #101', 'accountId': 101, 'accountOnly': True,
        }
        assert validate_tournament(initial) == initial
        db.set_player_nickname(tid, left, player_id, 'Broadcast Ada')
        db.record(tid, left, right, 2, frame())
        for i in range(20):
            snapshot = frame(str(102+i))
            snapshot['teams'][0]['players'][0]['name'] = f'New nickname {i}'
            assert db.import_match(tid, snapshot, left=left, right=right) == (left, right, 0)
            db.record(tid, left, right, 2, snapshot)
        data = db.get(tid)
        assert data['teams'][0]['players'][0]['name'] == 'New nickname 19'
        assert data['teams'][0]['players'][0]['id'] == player_id
        history = TournamentHistory(data, left, right)
        assert history.history(snapshot)[(101, 11)]['matches'] == 21
        assert history.player_display_name(2, snapshot['teams'][0]['players'][0]) == 'Broadcast Ada'
        assert history.player_display_name(2, {'name': 'New nickname 19'}) is None
        assert history.player_display_name(2, {'name': 'New nickname 19', '_accountId': 999}) is None
        with pytest.raises(ValueError):
            db.add_player_by_account(tid, right, '101')
        db.remove_player(tid, left, player_id)
        assert db.add_player_by_account(tid, left, '101') == player_id
        assert len(db.get(tid)['matches']) == 21
    with TournamentStore(path) as db:
        assert db.get(tid)['teams'][0]['players'][0]['accountId'] == 101


def test_delayed_public_nickname_never_overwrites_game_name_or_archived_player(tmp_path):
    with TournamentStore(tmp_path / 'db.sqlite') as db:
        tid = db.create('Cup')
        left, right = db.add_team(tid, 'Alpha'), db.add_team(tid, 'Beta')
        player = db.add_player_by_account(tid, left, 101, nickname='Live Nick')
        assert not db.resolve_account_nickname(tid, left, player, 101, 'Old Steam Name')
        assert db.get(tid)['teams'][0]['players'][0]['name'] == 'Live Nick'
        second = db.add_player_by_account(tid, right, 102)
        assert db.add_player_by_account(tid, right, '102') == second
        assert len(db.get(tid)['teams'][1]['players']) == 1
        assert not db.resolve_account_nickname(tid, right, second, 101, 'Wrong')
        db.remove_player(tid, right, second)
        assert not db.resolve_account_nickname(tid, right, second, 102, 'Delayed')


@pytest.mark.parametrize('invalid', ['', 'nickname', '0', '76561197960265728', '4294967296'])
def test_account_only_registration_rejects_invalid_ids(tmp_path, invalid):
    with TournamentStore(tmp_path / 'db.sqlite') as db:
        tid = db.create('Cup')
        team = db.add_team(tid, 'Alpha')
        with pytest.raises(ValueError):
            db.add_player_by_account(tid, team, invalid)
        assert db.get(tid)['teams'][0]['players'] == []


def test_account_only_player_is_not_duplicated_when_live_steam_id_is_missing(tmp_path):
    with TournamentStore(tmp_path / 'db.sqlite') as db:
        tid = db.create('Cup')
        left, right = db.add_team(tid, 'Alpha'), db.add_team(tid, 'Beta')
        db.add_player_by_account(tid, left, '101')
        db.add_player_by_account(tid, left, '103')
        db.add_player_by_account(tid, right, '102')
        db.record(tid, left, right, 2, frame())
        missing = frame('102')
        missing['teams'][0]['players'][0] = {'name': 'Changed again', 'heroId': 11}
        before = db.get(tid)
        with pytest.raises(ValueError):
            db.import_match(tid, missing, left=left, right=right)
        assert db.get(tid) == before


def test_missing_steam_ids_use_explicit_match_only_bindings_to_recover_pending_result(tmp_path):
    from observer_assist.tournaments import RosterIdentityError
    path = tmp_path/'tournament.sqlite'
    snapshot = frame('148037787')
    for team in snapshot['teams']:
        for player in team['players']:
            player.pop('_accountId', None); player.pop('accountId', None)
    with TournamentStore(path) as db:
        tid = db.create('Cup')
        left, right = db.add_team(tid,'Alpha'), db.add_team(tid,'Beta')
        a = db.add_player_by_account(tid,left,101)
        b = db.add_player_by_account(tid,right,102)
        before = db.get(tid)
        attempt = db.stage_result(tid,left,right,2,snapshot)
        original = db.attempt_path(attempt).read_bytes()
        with pytest.raises(ValueError):
            db.commit_attempt(attempt)
        with pytest.raises(RosterIdentityError) as error:
            db.import_match(tid,snapshot,left=left,right=right)
        assert {(r['side'],r['name']) for r in error.value.missing} == {(2,'Ada'),(2,'Cyd'),(3,'Ben')}
        assert db.get(tid)==before
        # Explicitly identify two existing accounts; explicitly register the
        # remaining participant as a new name-only player. Never inject IDs
        # into the original observed frame.
        bindings = {(2,'Ada'):a,(2,'Cyd'):None,(3,'Ben'):b}
        assert db.import_match(tid,snapshot,left=left,right=right,confirmed_bindings=bindings)==(left,right,1)
        assert db.attempt_path(attempt).read_bytes() == original
        assert all('_accountId' not in p and 'accountId' not in p for t in snapshot['teams'] for p in t['players'])
    with TournamentStore(path) as db:
        assert db.import_match(tid,snapshot,left=left,right=right) == (left,right,0)
        assert db.commit_attempt(attempt) == '148037787'
        saved = db.get(tid)
        assert {p['playerId'] for p in saved['matches'][0]['players']} >= {a,b}
        assert len(saved['matches'][0]['players'])==3
        assert db.pending_results(tid)==[]
        assert db.attempt_path(attempt).read_bytes()==original
        later = {**snapshot,'matchId':'148037788'}
        with pytest.raises(RosterIdentityError):
            db.import_match(tid,later,left=left,right=right)
        assert db.get(tid)==saved


def test_broadcast_logo_lifts_dark_mono_while_preserving_colour_and_original(tmp_path):
    from io import BytesIO
    from PIL import Image
    from observer_assist.tournaments import LOGO_PREFIX

    def logo(color):
        source = Image.new('RGBA', (4, 4))
        source.putpixel((1, 1), color)
        source.putpixel((2, 1), (*color[:3], 90))
        with BytesIO() as data:
            source.save(data, format='PNG')
            return LOGO_PREFIX + base64.b64encode(data.getvalue()).decode()

    dark, colour = logo((15, 16, 17, 255)), logo((60, 35, 91, 255))
    with TournamentStore(tmp_path / 'db.sqlite') as database:
        tid = database.create('Cup')
        left = database.add_team(tid, 'Alpha')
        right = database.add_team(tid, 'Beta')
        database.set_team_logo(tid, left, dark)
        database.set_team_logo(tid, right, colour)
        original = database.get(tid)
        history = TournamentHistory(original, left, right)
        broadcast = history.team_logo(2)
        with Image.open(BytesIO(base64.b64decode(broadcast[len(LOGO_PREFIX):]))) as picture:
            assert picture.getpixel((1, 1)) == (255, 255, 255, 255)
            assert picture.getpixel((2, 1)) == (255, 255, 255, 90)
            assert picture.getpixel((0, 0))[3] == 0
        assert history.team_logo(3) == colour
        assert database.get(tid) == original
