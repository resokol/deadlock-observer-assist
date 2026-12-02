"""Gold read-only tournament sync uses existing explicit LAN link."""
import json
from argparse import Namespace
from threading import Event, Thread
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest

from observer_assist.hud_export import full_export
from observer_assist.match_stats import StatsLanServer, TOURNAMENT_SYNC_ROUTE
from observer_assist.tournaments import TournamentStore
from stat_manager import stat_manager as worker


def document(tmp_path):
    with TournamentStore(tmp_path / 'db') as store:
        tid = store.create('Gold cup')
        frame = {'matchId': '12', 'gameClock': '12:00', 'teams': [
            {'side': 2, 'players': [{'name': 'A', '_accountId': 1, 'heroId': 1}]},
            {'side': 3, 'players': [{'name': 'B', '_accountId': 2, 'heroId': 2}]},
        ]}
        left, right, _ = store.import_match(tid, frame)
        store.record(tid, left, right, 2, frame)
        return full_export(None, tournaments=[store.get(tid)])


def test_tournament_lan_opt_in_auth_no_stream_or_write(tmp_path):
    data = document(tmp_path)
    export = StatsLanServer('127.0.0.1/8', 'secret', lambda: {}, port=0,
                            tournament_snapshot=lambda: data, stream=lambda *a, **k: pytest.fail('no stream'))
    try:
        base = f'http://127.0.0.1:{export.port}' + TOURNAMENT_SYNC_ROUTE
        for suffix, expected in [('', 403), ('?token=wrong', 403), ('?token=secret&token=secret', 403),
                                 ('/events?token=secret', 404)]:
            with pytest.raises(HTTPError) as failure:
                urlopen(base + suffix, timeout=2)
            assert failure.value.code == expected
        url = base + '?token=secret&preview=1'
        with urlopen(url, timeout=2) as response:
            result = json.load(response)
            assert response.headers['Cache-Control'] == 'no-store'
            assert result == data
            assert result['current'] is None and result['history'] == []
        chosen = export.url
        assert worker.get_tournament_sync(worker.tournament_sync_endpoint(chosen)) == data
        with pytest.raises(HTTPError):
            urlopen(Request(url, data=b'{}'), timeout=2)
    finally:
        export.close()


@pytest.mark.parametrize('source,expected', [
    ('http://127.0.0.1:53557/api/v1/stats', 'http://127.0.0.1:53557/api/v1/tournament-sync'),
    ('http://192.168.1.3:53558/api/v1/stats/all?token=a%2Bb&field=x', 'http://192.168.1.3:53558/api/v1/tournament-sync?token=a%2Bb'),
    ('http://192.168.1.3:53558/api/v1/stats', None),
    ('https://example.com/api/v1/stats?token=secret', None),
    ('http://foo:bar@127.0.0.1:53557/api/v1/stats', None),
    ('http://192.168.1.3:53558/api/v1/stats?token=a&token=b', None),
])
def test_sync_url_only_existing_hud_connection(source, expected):
    assert worker.tournament_sync_endpoint(source) == expected


def test_worker_optional_source_deduplicates_and_tolerates_old_hud(tmp_path, monkeypatch):
    data = document(tmp_path)
    stop = Event()
    seen = []
    monkeypatch.setattr(worker, 'match_events', lambda *_: None)
    monkeypatch.setattr(worker, 'poll_endpoint', lambda *a, **k: None)
    def feed(_url, receive, _stopped):
        receive(HTTPError(_url, 404, 'old HUD', {}, None))
        receive(HTTPError(_url, 404, 'old HUD', {}, None))
        receive(data)
        receive(data)
        receive(full_export(None))
    monkeypatch.setattr(worker, 'poll_tournament_sync', feed)
    def observe(kind, payload):
        seen.append((kind, payload))
        if kind == 'tournament_sync_status' and payload == 'На HUD не выбран турнир.':
            stop.set()
    args = Namespace(source='http://127.0.0.1:53557/api/v1/stats', tournament_sync=True,
                     match_id=None, template=None, csv=None, sheet=None,
                     archive=tmp_path / 'frames.jsonl', hidden_king_side=3)
    thread = Thread(target=worker.run, args=(args,), kwargs={'stop': stop, 'observe': observe}, daemon=True)
    thread.start()
    try:
        assert stop.wait(3), seen
    finally:
        stop.set()
        thread.join(3)
    assert not thread.is_alive()
    assert [value for key, value in seen if key == 'tournament_sync'] == [data]
    assert len([value for key, value in seen if key == 'tournament_sync_status']) == 3
    assert not any(key == 'source_error' for key, _ in seen)
    assert not args.archive.exists()


def test_sync_rejects_private_archive_payload(tmp_path):
    data = document(tmp_path)
    assert worker.validate_tournament_sync(data) == data
    with pytest.raises(ValueError):
        worker.validate_tournament_sync({**data, 'history': [{'snapshot': {}}]})
    with pytest.raises(ValueError):
        worker.validate_tournament_sync({**data, 'current': {}})
    with pytest.raises(ValueError):
        worker.validate_tournament_sync({**data, 'tournaments': data['tournaments'] * 2})
    with pytest.raises(ValueError):
        worker.validate_tournament_sync({**data, 'rows': data['rows'] + [{'scope': 'current'}]})


def test_sync_get_never_follows_http_redirect():
    from http.server import BaseHTTPRequestHandler, HTTPServer
    paths = []
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            paths.append(self.path)
            self.send_response(302)
            self.send_header('Location', '/other?token=secret')
            self.end_headers()
        def log_message(self, *_):
            pass
    server = HTTPServer(('127.0.0.1', 0), Handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        url = f'http://127.0.0.1:{server.server_port}' + TOURNAMENT_SYNC_ROUTE + '?token=secret'
        with pytest.raises(HTTPError) as failure:
            worker.get_tournament_sync(url)
        assert failure.value.code == 302
        assert paths == [TOURNAMENT_SYNC_ROUTE + '?token=secret']
    finally:
        server.shutdown()
        server.server_close()
        thread.join(2)

