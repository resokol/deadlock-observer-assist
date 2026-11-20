import json
from ipaddress import IPv4Address
from urllib.error import HTTPError
from urllib.request import urlopen

import pytest

from observer_assist.broadcast import Broadcast, BroadcastServer, select_vmix_address
from test_panorama import append, line


def test_address_selection_uses_a_lan_address_or_loopback():
    assert select_vmix_address(['127.0.0.1', '169.254.5.8', '8.8.8.8', '192.168.20.17']) == IPv4Address('192.168.20.17')
    assert select_vmix_address(['::1', 'not-an-address']) == IPv4Address('127.0.0.1')


def test_published_scoreboard_continues_to_update_during_the_match(tmp_path):
    log = tmp_path / 'console.log'
    log.touch()
    now = [100.]
    feed = Broadcast(log, clock=lambda: now[0])
    try:
        append(log, line(now[0]))
        feed.poll('100000003', True)
        assert feed.publish('100000003')
        assert feed.snapshot('final')['live']
        now[0] += 2.5
        feed.poll('100000003', True)
        assert feed.snapshot('final')['live']
        now[0] += .25
        append(log, line(now[0]).replace(b'"kills": "10"', b'"kills": "11"').replace(b'"40k"', b'"42k"'))
        feed.poll('100000003', True)
        assert feed.snapshot('final')['teams'][0][0]['kills'] == '11'
        assert feed.snapshot('final')['teams'][0][0]['souls'] == '42k'
        now[0] += .25
        append(log, line(now[0], session='next'))
        feed.poll('100000004', True)
        published = feed.snapshot('final')
        assert not published['live'] and published['match_id'] == '100000003'
    finally:
        feed.close()


def test_browser_inputs_follow_selection_and_keep_finished_match_when_next_match_starts(tmp_path):
    log = tmp_path / 'console.log'
    log.touch()
    now = [100.]
    feed = Broadcast(log, clock=lambda: now[0])
    try:
        with BroadcastServer(feed, '127.0.0.1', 0, 'test-key') as server:
            pages = tuple(server.url(page) for page in ('player', 'final'))
            for url in pages:
                with urlopen(url) as response:
                    assert response.headers['Cache-Control'] == 'no-store'
                    assert b'overlay.js' in response.read()
            with pytest.raises(HTTPError) as unknown:
                urlopen(pages[0].replace('test-key', 'unknown'))
            assert unknown.value.code == 404

            def state(page):
                with urlopen(server.url(f'api/{page}')) as response:
                    return json.load(response)

            assert state('player') is None and state('final') is None
            append(log, line(now[0]))
            feed.poll('100000001', live_enabled=True)
            assert state('player')['player'] == 'Player 0'
            assert state('final') is None

            now[0] += 3.25
            append(log, line(now[0]))
            feed.poll('100000001', live_enabled=True)
            assert state('player') is None

            now[0] += .25
            append(log, line(now[0], state='final'))
            feed.poll('100000001', live_enabled=True)
            final = state('final')
            assert final['match_id'] == '100000001' and final['final']
            assert [len(team) for team in final['teams']] == [6, 6]

            now[0] += .25
            append(log, line(now[0], session='next'))
            feed.poll('100000002', live_enabled=True)
            assert state('final') == final
    finally:
        feed.close()
