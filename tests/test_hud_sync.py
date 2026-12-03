"""LAN sync contracts, with an explicitly bound loopback server."""
import http.client
import json

import pytest

from observer_assist import hud_sync


def test_explicit_lan_addresses_only():
    for address in ['127.0.0.1', '192.168.1.2', '10.9.8.7', '172.16.0.1', '169.254.1.2']:
        assert hud_sync.lan_address(address) == address
    for address in ['0.0.0.0', '8.8.8.8', 'example.com', '::1', '224.0.0.1', 'http://192.168.1.2']:
        with pytest.raises(ValueError):
            hud_sync.lan_address(address)


def test_snapshot_copy_version_and_revision():
    store = hud_sync.SnapshotStore()
    original = {'teams': ['A', 'B']}
    store.publish(original)
    original['teams'][0] = 'changed locally'
    first = hud_sync.decode_snapshot(store.payload())
    assert first.snapshot == {'teams': ['A', 'B']}
    assert first.revision == 1
    store.publish({'teams': ['A', 'B']})
    assert hud_sync.decode_snapshot(store.payload()).revision == 1
    store.publish({'teams': ['A', 'C']})
    second = hud_sync.decode_snapshot(store.payload())
    assert second.revision == 2
    assert second.session == first.session
    assert second.snapshot == {'teams': ['A', 'C']}
    other = hud_sync.SnapshotStore()
    other.publish({'teams': ['A', 'C']})
    assert hud_sync.decode_snapshot(other.payload()).session != first.session


def test_validation_rejects_bad_envelopes_and_keeps_last_valid_state():
    store = hud_sync.SnapshotStore()
    store.publish({'title': 'valid'})
    before = store.payload()
    for bad in ([], {'value': float('nan')}, {'value': object()}, {'value': 'a' * hud_sync.MAX_PAYLOAD_BYTES}):
        with pytest.raises(ValueError):
            store.publish(bad)
        assert store.payload() == before
    valid = json.loads(before)
    for changes in ({'version': 2}, {'revision': True}, {'revision': 0}, {'session': ''}, {'snapshot': []}):
        with pytest.raises(ValueError):
            hud_sync.decode_snapshot(json.dumps({**valid, **changes}).encode('utf-8'))


def test_authenticated_server_read_only_and_explicit_stop():
    store = hud_sync.SnapshotStore()
    store.publish({'title': 'first'})
    server = hud_sync.HudSyncServer('127.0.0.1', 0, store)
    server.start()
    try:
        assert hud_sync.is_pairing_code(server.token)
        first = hud_sync.fetch_snapshot('127.0.0.1', server.port, server.token)
        assert first.snapshot == {'title': 'first'}
        with pytest.raises(hud_sync.SyncError):
            hud_sync.fetch_snapshot('127.0.0.1', server.port, 'wrong-token')
        conn = http.client.HTTPConnection('127.0.0.1', server.port, timeout=1)
        try:
            conn.request('POST', '/snapshot', body=b'{"title":"injected"}', headers={'X-Hud-Sync-Token': server.token})
            assert conn.getresponse().status == 405
        finally:
            conn.close()
        assert hud_sync.fetch_snapshot('127.0.0.1', server.port, server.token).snapshot == {'title': 'first'}
        store.publish({'title': 'second'})
        assert hud_sync.fetch_snapshot('127.0.0.1', server.port, server.token).snapshot == {'title': 'second'}
    finally:
        server.stop()
    with pytest.raises(hud_sync.SyncError):
        hud_sync.fetch_snapshot('127.0.0.1', server.port, server.token)


def test_main_can_restart_on_same_port_after_serving_requests():
    store = hud_sync.SnapshotStore()
    store.publish({'title': 'first'})
    first = hud_sync.HudSyncServer('127.0.0.1', 0, store, token='001234')
    first.start()
    try:
        assert hud_sync.fetch_snapshot('127.0.0.1', first.port, first.token).snapshot == {'title': 'first'}
    finally:
        first.stop()
    second = hud_sync.HudSyncServer('127.0.0.1', first.port, store, token='005678')
    second.start()
    try:
        assert second.token != first.token
        assert hud_sync.fetch_snapshot('127.0.0.1', second.port, second.token).snapshot == {'title': 'first'}
    finally:
        second.stop()


def test_incomplete_connection_does_not_block_other_observers_or_stop():
    import socket
    store = hud_sync.SnapshotStore()
    store.publish({'title': 'first'})
    server = hud_sync.HudSyncServer('127.0.0.1', 0, store)
    server.start()
    try:
        with socket.create_connection(('127.0.0.1', server.port), timeout=1) as slow:
            slow.sendall(b'GET /snapshot HTTP/1.1\r\n')
            assert hud_sync.fetch_snapshot('127.0.0.1', server.port, server.token).snapshot == {'title': 'first'}
            # A half-open connection must not prevent explicit shutdown.
            server.stop()
            assert slow.recv(1) == b''
    finally:
        server.stop()


def test_conditional_snapshot_is_empty_until_revision_changes():
    store = hud_sync.SnapshotStore()
    store.publish({'title': 'initial'})
    server = hud_sync.HudSyncServer('127.0.0.1', 0, store)
    server.start()
    try:
        def request(etag=None):
            conn = http.client.HTTPConnection('127.0.0.1', server.port, timeout=1)
            headers = {'X-Hud-Sync-Token': server.token}
            if etag is not None:
                headers['If-None-Match'] = etag
            try:
                conn.request('GET', '/snapshot', headers=headers)
                response = conn.getresponse()
                return response.status, response.getheader('ETag'), response.read()
            finally:
                conn.close()
        status, etag, content = request()
        assert status == 200 and etag and content
        assert request(etag) == (304, etag, b'')
        store.publish({'title': 'updated'})
        status, new_etag, content = request(etag)
        assert status == 200 and new_etag != etag and content
    finally:
        server.stop()


def test_snapshot_supports_bounded_high_resolution_logo_payload():
    store = hud_sync.SnapshotStore()
    # A tournament may have several 512px PNG data URIs. The transport must
    # not reject the combined size solely because it exceeds the old 4MiB cap.
    payload = {'teams': [{'logo': 'a' * (1024 * 1024)} for _ in range(5)]}
    store.publish(payload)
    assert hud_sync.decode_snapshot(store.payload()).snapshot == payload


def test_six_digit_pairing_codes_keep_leading_zeros_and_exclude_other_code(monkeypatch):
    numbers = iter((123, 123, 9))
    monkeypatch.setattr(hud_sync.secrets, 'randbelow', lambda upper: next(numbers))
    assert hud_sync.new_pairing_code() == '000123'
    assert hud_sync.new_pairing_code({'000123'}) == '000009'
    for invalid in ('abc123', '12345', '1234567', '１２３４５６', 123456):
        assert not hud_sync.is_pairing_code(invalid)


def test_bounded_auth_failures_are_scoped_and_expire():
    # Deterministic simulated clock, no real guessing loop/network traffic.
    now = [0.0]
    guard = hud_sync._FailedAuth(clock=lambda: now[0])
    for _ in range(guard.CLIENT_LIMIT):
        assert guard.check('read', '127.0.0.1', '999999', '001234') == 403
    assert guard.check('read', '127.0.0.1', '001234', '001234') == 429
    assert guard.check('write', '127.0.0.1', '001234', '001234') == 200
    assert guard.check('read', '192.168.1.2', '001234', '001234') == 200
    now[0] += guard.WINDOW + 1
    assert guard.check('read', '127.0.0.1', '001234', '001234') == 200


def test_http_auth_limit_and_private_client_filter(monkeypatch):
    # Lower only the local test limit so one denied request exercises HTTP 429.
    from observer_assist.tournament_result_sync import ResultClient, CONTEXT_PATH
    monkeypatch.setattr(hud_sync._FailedAuth, 'CLIENT_LIMIT', 1)
    store = hud_sync.SnapshotStore()
    store.publish({'title': 'sample'})
    server = hud_sync.HudSyncServer('127.0.0.1', 0, store, token='000123')
    server.start()
    class Service:
        def context(self):
            return {'ready': True}
    try:
        server.enable_results(Service(), token='000456')
        assert server._server.verify_request(None, ('127.0.0.1', 1))
        assert not server._server.verify_request(None, ('8.8.8.8', 1))
        with pytest.raises(hud_sync.SyncError, match='отклонил'):
            hud_sync.fetch_snapshot('127.0.0.1', server.port, '999999')
        with pytest.raises(hud_sync.SyncError, match='через минуту'):
            hud_sync.fetch_snapshot('127.0.0.1', server.port, '000123')
        client = ResultClient('127.0.0.1', server.port, '000456')
        assert client._request('GET', CONTEXT_PATH) == {'ready': True}
        with pytest.raises(ValueError, match='отклонил'):
            ResultClient('127.0.0.1', server.port, '999999')._request('GET', CONTEXT_PATH)
        with pytest.raises(ValueError, match='через минуту'):
            client._request('GET', CONTEXT_PATH)
        with pytest.raises(ValueError):
            ResultClient('127.0.0.1', server.port, 'old-code')
    finally:
        server.stop()


def test_server_wide_rate_limit_bounds_clients(monkeypatch):
    monkeypatch.setattr(hud_sync._FailedAuth, 'SERVER_LIMIT', 2)
    guard = hud_sync._FailedAuth(clock=lambda: 0)
    assert guard.check('read', '127.0.0.1', '999999', '000123') == 403
    assert guard.check('read', '192.168.1.2', '999999', '000123') == 403
    assert guard.check('read', '192.168.1.3', '000123', '000123') == 429
    assert guard.check('write', '192.168.1.3', '000456', '000456') == 200
