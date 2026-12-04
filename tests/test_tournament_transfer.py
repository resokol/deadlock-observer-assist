"""Explicit exact-Steam roster transfers without changing old match assignments."""
from copy import deepcopy
import os

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import pytest

from observer_assist.tournaments import TournamentStore, TournamentHistory, validate_tournament
from observer_assist.tournament_analytics import tournament_analytics
from observer_assist.hud_export import full_export, encode_export
from stat_manager.history import HistoryStore
from stat_manager.hud_import import apply_hud_import, preview_hud_import


def previous_frame():
    return {'matchId': '101', 'gameClock': '20:00', 'teams': [
        {'side': 2, 'name': 'Alpha', 'players': [
            {'name': 'Ada', '_accountId': 101, 'heroId': 1, 'heroDamage': 9000},
            {'name': 'Cyd', '_accountId': 103, 'heroId': 3}]},
        {'side': 3, 'name': 'Beta', 'players': [
            {'name': 'Ben', '_accountId': 102, 'heroId': 2, 'heroDamage': 5000}]}
    ]}


def current_frame():
    match = previous_frame()
    match['matchId'] = '102'
    a, c = match['teams'][0]['players']
    b = match['teams'][1]['players'][0]
    match['teams'][0]['players'] = [b, c]
    match['teams'][1]['players'] = [{**a, 'name': 'Ada renamed', 'heroDamage': 3000}]
    return match


def registered(store):
    tid = store.create('Cup')
    left, right, _ = store.import_match(tid, previous_frame())
    store.record(tid, left, right, 2, previous_frame())
    return tid, left, right


def person(data, account):
    return next((team, player) for team in data['teams'] for player in team['players']
                if player['accountId'] == account)


def transferred(store, tid, left, right):
    plan = store.plan_roster_transfers(tid, current_frame(), left=left, right=right)
    store.import_match(tid, current_frame(), left=left, right=right, restore_archived=True,
                       confirmed_transfers=plan)
    return plan


def test_explicit_transfer_moves_same_ids_and_preserves_confirmed_history(tmp_path):
    with TournamentStore(tmp_path / 'hud.sqlite') as store:
        tid, left, right = registered(store)
        a = person(store.get(tid), 101)[1]
        b = person(store.get(tid), 102)[1]
        old_matches = store.get(tid)['matches']
        store.set_player_nickname(tid, left, a['id'], 'On-air')
        store.remove_player(tid, left, a['id'])
        before = store.get(tid)
        with pytest.raises(ValueError):
            store.import_match(tid, current_frame(), left=left, right=right)
        with pytest.raises(ValueError):
            store.import_match(tid, current_frame(), left=left, right=right, restore_archived=True)
        assert store.get(tid) == before
        plan = transferred(store, tid, left, right)
        assert {move['accountId'] for move in plan} == {101, 102}
        data = validate_tournament(store.get(tid))
        assert data['matches'] == old_matches
        new_a_team, new_a = person(data, 101)
        new_b_team, new_b = person(data, 102)
        assert new_a_team['id'] == right and new_a['id'] == a['id'] and new_a['teamHistory'] == [left]
        assert not new_a.get('archived') and new_a['displayName'] == 'On-air'
        assert new_b_team['id'] == left and new_b['id'] == b['id'] and new_b['teamHistory'] == [right]
        assert store.import_match(tid, current_frame(), left=left, right=right) == (left, right, 0)
        assert store.get(tid) == data
        store.record(tid, left, right, 3, current_frame())
        history = TournamentHistory(store.get(tid), left, right)
        assert history.history(current_frame())[(101, 1)]['matches'] == 2
        analytics = tournament_analytics(store.get(tid))
        assert analytics['records']['heroDamage']['teamId'] == left  # old record's actual team
        assert {row['id']: row['matches'] for row in analytics['players']}[a['id']] == 2
        assert all(row['matches'] == 2 for row in analytics['teams'])
        invalid = deepcopy(store.get(tid))
        person(invalid, 101)[1].pop('teamHistory')
        with pytest.raises(ValueError):
            validate_tournament(invalid)


def test_transfer_requires_exact_accounts_and_unchanged_confirmation(tmp_path):
    with TournamentStore(tmp_path / 'hud.sqlite') as store:
        tid, left, right = registered(store)
        plan = store.plan_roster_transfers(tid, current_frame(), left=left, right=right)
        no_account = current_frame()
        no_account['teams'][0]['players'][0].pop('_accountId')
        before = store.get(tid)
        with pytest.raises(ValueError):
            store.plan_roster_transfers(tid, no_account, left=left, right=right)
        with pytest.raises(ValueError):
            store.import_match(tid, current_frame(), left=left, right=right, restore_archived=True,
                               confirmed_transfers=plan[:1])
        assert store.get(tid) == before
        transferred(store, tid, left, right)
        after = store.get(tid)
        with pytest.raises(ValueError):
            store.import_match(tid, current_frame(), left=left, right=right, restore_archived=True,
                               confirmed_transfers=plan)
        assert store.get(tid) == after


def test_transfer_rolls_back_after_a_later_roster_validation_error(tmp_path):
    with TournamentStore(tmp_path / 'hud.sqlite') as store:
        tid, left, right = registered(store)
        store.add_player(tid, left, 'Twin')
        frame = current_frame()
        frame['teams'][0]['players'][0]['name'] = 'Twin'
        frame['teams'][0]['players'].append({'name': 'Twin', '_accountId': 104})
        before = store.get(tid)
        plan = store.plan_roster_transfers(tid, frame, left=left, right=right)
        assert len(plan) == 2
        with pytest.raises(ValueError):
            store.import_match(tid, frame, left=left, right=right, restore_archived=True,
                               confirmed_transfers=plan)
        assert store.get(tid) == before


def test_pending_old_result_does_not_block_new_match_and_preserves_historical_roster(tmp_path):
    path=tmp_path/'hud.sqlite'
    with TournamentStore(path) as store:
        tid,left,right = registered(store)
        older=previous_frame()
        older['matchId']='103'
        attempt=store.stage_result(tid,left,right,2,older)
        original=store.attempt_path(attempt).read_bytes()
        prior=store.get(tid)['matches']
        ada=person(store.get(tid),101)[1]['id']
        ben=person(store.get(tid),102)[1]['id']
        transferred(store,tid,left,right)
        assert store.get(tid)['matches']==prior
        assert store.attempt_path(attempt).read_bytes()==original
        assert [a['attemptId'] for a in store.pending_results(tid)]==[attempt]
        store.record(tid,left,right,3,current_frame())
        active_rosters=store.get(tid)['teams']
        # No transfer back and no rewriting the old result; the old match
        # remains independently recoverable after saving the new one.
    with TournamentStore(path) as store:
        assert store.commit_attempt(attempt)=='103'
        data=validate_tournament(store.get(tid))
        assert data['teams']==active_rosters
        assert data['matches'][0]==prior[0]
        old=next(m for m in data['matches'] if m['id']=='103')
        assert old['left']==left and old['right']==right and old['winner']==2
        assert next(p for p in old['players'] if p['playerId']==ada)['side']==2
        assert next(p for p in old['players'] if p['playerId']==ben)['side']==3
        assert store.attempt_path(attempt).read_bytes()==original
        assert not store.pending_results(tid)
        assert store.commit_attempt(attempt)=='103'
        # Historical membership cannot authorize a newly observed match on
        # the wrong team.
        wrong=previous_frame();wrong['matchId']='104'
        with pytest.raises(ValueError):
            store.record(tid,left,right,2,wrong)


@pytest.mark.parametrize('fmt', ['json', 'csv'])
def test_dsm_accepts_annotated_transfer_and_stale_archive_does_not_revert(tmp_path, fmt):
    with TournamentStore(tmp_path / 'hud.sqlite') as hud:
        tid, left, right = registered(hud)
        original = hud.get(tid)
        transferred(hud, tid, left, right)
        hud.record(tid, left, right, 3, current_frame())
        latest = hud.get(tid)
    dsm = HistoryStore(tmp_path / 'dsm.sqlite')
    try:
        def encoded(data):
            return encode_export(full_export(None, tournaments=[data]), fmt)[0]
        assert apply_hud_import(dsm, encoded(original))['applied']
        old_match = dsm.matches()[0]
        assert preview_hud_import(dsm, encoded(latest))['conflicts'] == []
        assert apply_hud_import(dsm, encoded(latest))['applied']
        assert dsm.hud_tournament_data()[0] == latest
        matches = {m['match_id']: m for m in dsm.matches()}
        assert matches['101'] == old_match
        assert next(p for p in matches['102']['players'] if p['account_id'] == '101')['team_name'] == 'Beta'
        assert next(p for p in matches['101']['players'] if p['account_id'] == '101')['team_name'] == 'Alpha'
        assert tournament_analytics(dsm.hud_tournament_data()[0])['records']['heroDamage']['teamId'] == left
        assert apply_hud_import(dsm, encoded(original))['applied']
        assert dsm.hud_tournament_data()[0] == latest
        teams = {t['name']: set(t['accounts']) for t in dsm.tournament_teams(old_match['tournament_id'])}
        assert teams == {'Alpha': {'102', '103'}, 'Beta': {'101'}}
        wrong_account = deepcopy(latest)
        person(wrong_account, 101)[1]['accountId'] = 999
        assert not apply_hud_import(dsm, encoded(wrong_account))['applied']
        assert dsm.hud_tournament_data()[0] == latest
        branch = deepcopy(latest)
        branch['teams'].append({'id': 'third-team', 'name': 'Third', 'players': []})
        person(branch, 101)[1]['teamHistory'].append('third-team')
        assert not apply_hud_import(dsm, encoded(branch))['applied']
        assert dsm.hud_tournament_data()[0] == latest
    finally:
        dsm.close()


def test_dsm_rejects_unannotated_move_or_unrelated_local_membership(tmp_path):
    with TournamentStore(tmp_path / 'hud.sqlite') as hud:
        tid, left, right = registered(hud)
        original = hud.get(tid)
        transferred(hud, tid, left, right)
        latest = hud.get(tid)
    dsm = HistoryStore(tmp_path / 'dsm.sqlite')
    try:
        assert apply_hud_import(dsm, full_export(None, tournaments=[original]))['applied']
        unannotated = deepcopy(latest)
        unannotated['matches'] = []  # syntactically valid archive but no proof of the move
        for account in (101, 102):
            person(unannotated, account)[1].pop('teamHistory')
        assert not apply_hud_import(dsm, full_export(None, tournaments=[unannotated]))['applied']
        assert dsm.hud_tournament_data()[0] == original

        local = dsm.tournaments()[0]['id']
        alpha = next(t for t in dsm.tournament_teams(local) if t['name'] == 'Alpha')
        dsm.save_team(local, 'Alpha', ['103'], team_id=alpha['id'])
        dsm.save_team(local, 'Unrelated', ['101'])
        assert not apply_hud_import(dsm, full_export(None, tournaments=[latest]))['applied']
        assert dsm.hud_tournament_data()[0] == original
    finally:
        dsm.close()


def test_panel_requires_confirmation_and_shows_both_transfer_targets(tmp_path, monkeypatch):
    from PySide6.QtCore import QEvent, QSettings
    from PySide6.QtWidgets import QApplication, QComboBox, QDialog, QDialogButtonBox, QLabel
    from observer_assist.tournament_panel import TournamentPanel

    app = QApplication.instance() or QApplication([])
    with TournamentStore(tmp_path / 'hud.sqlite') as store:
        tid, left, right = registered(store)
        store.remove_player(tid, left, person(store.get(tid), 101)[1]['id'])
        before = store.get(tid)
        settings = QSettings(str(tmp_path / 'ui.ini'), QSettings.Format.IniFormat)
        settings.setValue('tournament/active', tid)
        panel = TournamentPanel(store, settings, current_frame)
        try:
            accepted = False

            def choose(dialog):
                fields = dialog.findChildren(QComboBox)
                assert len(fields) == 2
                fields[0].setCurrentIndex(fields[0].findData(left))
                fields[1].setCurrentIndex(fields[1].findData(right))
                preview = '\n'.join(label.text() for label in dialog.findChildren(QLabel))
                assert 'Ada renamed' in preview and '101' in preview and 'Ben' in preview and '102' in preview
                buttons = dialog.findChild(QDialogButtonBox)
                assert any(button.isEnabled() and buttons.buttonRole(button) ==
                           QDialogButtonBox.ButtonRole.AcceptRole for button in buttons.buttons())
                return QDialog.DialogCode.Accepted if accepted else QDialog.DialogCode.Rejected

            monkeypatch.setattr(QDialog, 'exec', choose)
            panel.import_players.click()
            assert store.get(tid) == before
            accepted = True
            panel.import_players.click()
            assert person(store.get(tid), 101)[0]['id'] == right
            assert panel.amber.currentData() == left and panel.sapphire.currentData() == right
            assert '2' in panel.import_status.text()
            assert store.get(tid)['matches'] == before['matches']
        finally:
            panel.stop()
            panel.close()
            panel.deleteLater()
            app.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_same_match_local_pending_result_does_not_deadlock_confirmed_team_correction(tmp_path, monkeypatch):
    # Windows can produce identical wall-clock timestamps for both receipts.
    from observer_assist import tournaments
    monkeypatch.setattr(tournaments.time, "time_ns", lambda: 1_796_380_000_000_000_000)
    with TournamentStore(tmp_path/'hud.sqlite') as store:
        tid,left,right = registered(store)
        old = previous_frame()
        old['matchId']='102'
        attempt=store.stage_result(tid,left,right,2,old)
        original=store.attempt_path(attempt).read_bytes()
        prior=store.get(tid)['matches']
        plan=store.plan_roster_transfers(tid,current_frame(),left=left,right=right)
        store.import_match(tid,current_frame(),left=left,right=right,
                           restore_archived=True,confirmed_transfers=plan)
        assert store.attempt_path(attempt).read_bytes()==original
        assert store.retry_local_attempt(attempt,current_frame(),left,right)=='102'
        data=store.get(tid)
        assert data['matches'][0]==prior[0]
        assert data['matches'][1]['id']=='102' and data['matches'][1]['winner']==2
        assert store.attempt_path(attempt).read_bytes()==original
        assert not store.pending_results(tid)
        assert store.commit_attempt(attempt)=='102'
        assert store.retry_local_attempt(attempt,current_frame(),left,right)=='102'
        assert len(store.get(tid)['matches'])==2


def test_pending_exact_archived_registration_and_team_recover_without_reactivation(tmp_path):
    with TournamentStore(tmp_path/'hud.sqlite') as store:
        tid,left,right=registered(store)
        old=previous_frame();old['matchId']='103'
        attempt=store.stage_result(tid,left,right,2,old)
        ada=person(store.get(tid),101)[1]['id']
        store.remove_player(tid,left,ada)
        store.remove_team(tid,right)
        before=store.get(tid)['teams']
        assert store.commit_attempt(attempt)=='103'
        assert store.get(tid)['teams']==before
        assert person(store.get(tid),101)[1]['archived']
        assert next(t for t in before if t['id']==right)['archived']
        with pytest.raises(ValueError):
            store.record(tid,left,right,2,{**old,'matchId':'104'})


def test_pending_network_request_receipt_is_unchanged_after_player_transfer(tmp_path):
    from observer_assist.tournament_result_sync import build_request
    path=tmp_path/'hud.sqlite'
    with TournamentStore(path) as store:
        tid,left,right=registered(store)
        old=previous_frame();old['matchId']='103'
        request=build_request({'tournamentId':tid,'matchId':'103','teams':[{'id':left},{'id':right}]},2,old)
        attempt=store.stage_result(tid,left,right,2,request['snapshot'],request=request)
        original=store.attempt_path(attempt).read_bytes()
        transferred(store,tid,left,right)
        store.record(tid,left,right,3,current_frame())
        assert store.has_pending_request(request)
    with TournamentStore(path) as store:
        assert store.commit_attempt(attempt)=='103'
        receipt=store.confirmed_receipt(request)
        assert receipt=={k:request[k] for k in ('requestId','tournamentId','matchId','left','right','winner')}
        assert store.record_confirmed_result(request)==(receipt,False)
        assert store.attempt_path(attempt).read_bytes()==original
        assert not store.pending_results(tid)


def test_unverified_old_nickname_requires_explicit_historical_mapping_not_new_roster_guess(tmp_path):
    with TournamentStore(tmp_path/'hud.sqlite') as store:
        tid,left,right=registered(store)
        old=previous_frame();old['matchId']='103';old['teams'][0]['players'][0].pop('_accountId')
        old['teams'][1]['players'][0].pop('_accountId')
        attempt=store.stage_result(tid,left,right,2,old)
        original=store.attempt_path(attempt).read_bytes()
        ada=person(store.get(tid),101)[1]['id'];ben=person(store.get(tid),102)[1]['id']
        transferred(store,tid,left,right)
        # Active roster now contains a different account with the old nick.
        store.add_player(tid,left,'Ada',999)
        before=store.get(tid)
        with pytest.raises(ValueError,match='Сопоставьте игроков'):
            store.commit_attempt(attempt)
        missing=store.pending_identity_requirements(attempt)
        assert {(r['side'],r['slot']) for r in missing}=={(2,0),(3,0)}
        assert ada in {p['id'] for p in missing[0]['players']}
        assert store.confirm_pending_identities(attempt,{(2,0):ada,(3,0):ben})==2
        assert store.commit_attempt(attempt)=='103'
        data=store.get(tid)
        assert data['teams']==before['teams']
        record=next(m for m in data['matches'] if m['id']=='103')
        assert next(p for p in record['players'] if p['side']==2 and p.get('hero')==1)['playerId']==ada
        assert store.attempt_path(attempt).read_bytes()==original


def test_malformed_older_pending_journal_does_not_block_or_get_deleted(tmp_path):
    import json
    with TournamentStore(tmp_path/'hud.sqlite') as store:
        tid,left,right=registered(store)
        old=previous_frame();old['matchId']='103'
        attempt=store.stage_result(tid,left,right,2,old)
        path=store.attempt_path(attempt)
        payload=json.loads(path.read_text(encoding='utf-8'))
        payload['snapshot']['teams']=42
        damaged=json.dumps(payload).encode()
        path.write_bytes(damaged)
        transferred(store,tid,left,right)
        assert path.read_bytes()==damaged
        assert person(store.get(tid),101)[0]['id']==right
