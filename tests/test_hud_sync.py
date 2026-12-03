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
        assert len(server.token) >= 24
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
    first = hud_sync.HudSyncServer('127.0.0.1', 0, store)
    first.start()
    try:
        assert hud_sync.fetch_snapshot('127.0.0.1', first.port, first.token).snapshot == {'title': 'first'}
    finally:
        first.stop()
    second = hud_sync.HudSyncServer('127.0.0.1', first.port, store)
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
