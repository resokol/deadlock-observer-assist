import pytest

from observer_assist.tournaments import TournamentStore
from observer_assist.tournament_result_sync import TournamentResultService, ResultClient, PendingResult
from observer_assist.hud_sync import HudSyncServer, SnapshotStore, fetch_snapshot


def frame(match='101'):
    return {'matchId': match, 'gameClock': '20:00', 'teams': [
        {'side': 2, 'players': [{'name': 'Ada', '_accountId': 1, 'heroId': 11, 'kills': 2}]},
        {'side': 3, 'players': [{'name': 'Ben', 'heroId': 22, 'kills': 3}]},
    ]}


def test_result_service_auth_context_atomic_retry_and_persist(tmp_path):
    path = tmp_path / 'cup.db'
    store = TournamentStore(path)
    tid = store.create('Cup')
    left, right = store.add_team(tid, 'Alpha'), store.add_team(tid, 'Beta')
    store.add_player(tid, left, 'Ada', '1')
    store.add_player(tid, right, 'Ben')
    changed = []
    service = TournamentResultService(store, lambda: changed.append(True))
    service.set_context(store.get(tid), left, right, '101')
    snapshots = SnapshotStore()
    snapshots.publish({'tournament': 'read-only'})
    server = HudSyncServer('127.0.0.1', 0, snapshots)
    server.start()
    try:
        server.enable_results(service)
        assert server.result_token != server.token
        client = ResultClient('127.0.0.1', server.port, server.result_token)
        with pytest.raises(ValueError):
            ResultClient('127.0.0.1', server.port, server.token).context()
        assert fetch_snapshot('127.0.0.1', server.port, server.token).snapshot == {'tournament': 'read-only'}
        context = client.context()
        assert context['tournamentId'] == tid and context['matchId'] == '101'
        assert context['teams'] == [{'side': 2, 'id': left, 'name': 'Alpha'}, {'side': 3, 'id': right, 'name': 'Beta'}]
        pending = PendingResult(tmp_path / 'pending.json')
        request = pending.prepare(client.address, client.port, context, 3, frame())
        pending = PendingResult(tmp_path / 'pending.json')
        assert pending.request == request
        with pytest.raises(ValueError):
            client.submit({**request, 'matchId': '102'})
        assert store.get(tid)['matches'] == []
        receipt = client.submit(request)
        assert receipt['matchId'] == '101' and receipt['winner'] == 3
        assert changed == [True]
        service.set_context(store.get(tid), left, right, '102')
        assert client.submit(request) == receipt
        assert changed == [True]
        with pytest.raises(ValueError):
            client.submit({**request, 'winner': 2})
        pending.acknowledge(receipt)
        assert pending.request is None
        assert len(store.get(tid)['matches']) == 1
    finally:
        server.stop()
        store.close()
    with TournamentStore(path) as reopened:
        assert reopened.get(tid)['matches'][0]['winner'] == 3
        assert reopened.confirmed_receipt(request) == receipt


def test_dsm_operator_result_and_outbox_atomic_and_retryable(tmp_path):
    from stat_manager.history import HistoryStore

    store = TournamentStore(tmp_path / 'cup.db')
    tid = store.create('Cup')
    left, right = store.add_team(tid, 'Alpha'), store.add_team(tid, 'Beta')
    store.add_player(tid, left, 'Ada', '1')
    store.add_player(tid, right, 'Ben')
    service = TournamentResultService(store, lambda: None)
    service.set_context(store.get(tid), left, right, '101')
    path = tmp_path / 'history.db'
    history = HistoryStore(path)
    history.record_match(frame())
    context = service.context()
    with pytest.raises(ValueError):
        history.set_result('101', winning_side=2, sync_context={**context, 'matchId': '102'},
                           sync_address='127.0.0.1', sync_port=8766)
    assert history.matches(include_incomplete=True)[0]['final'] == 0
    assert history.pending_tournament_results() == []
    assert history.set_result('101', winning_side=3, sync_context=context,
                              sync_address='127.0.0.1', sync_port=8766)
    assert history.matches()[0]['winning_side'] == 3
    pending = history.pending_tournament_results()[0]
    assert pending['request']['snapshot']['teams'][0]['players'][0]['_accountId'] == 1
    history.close()
    history = HistoryStore(path)
    assert history.pending_tournament_results() == [pending]
    receipt = service.submit(pending['request'])
    history.mark_tournament_result_synced(receipt)
    assert history.pending_tournament_results() == []
    assert history.tournament_result_receipt('101') == receipt
    with pytest.raises(ValueError):
        history.set_result('101', winning_side=2, sync_context=context,
                           sync_address='127.0.0.1', sync_port=8766)
    assert history.matches()[0]['winning_side'] == 3
    history.close()
    store.close()
