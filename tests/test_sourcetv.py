from observer_assist.panorama import _parse
from observer_assist.sourcetv import merge_scores, relay_from_log
from test_panorama import line


def test_source_tv_uses_only_the_current_official_broadcast(tmp_path):
    log = tmp_path/'console.log'
    url = 'http://example.steamcontent.com/tv/100000003_200000001'
    log.write_text(f'[HostStateManager] Host activate: Playing Broadcast ({url}, 12)\n')
    assert relay_from_log(log) == (url, '100000003')
    with log.open('a') as file:
        file.write('[HostStateManager] Host activate: Idle (loopback)\n')
    assert relay_from_log(log) is None


def test_kda_is_matched_by_name_regardless_of_relay_order():
    hud = _parse(line(100))
    scores = {f'player {i}': (i, 12-i, 2*i) for i in reversed(range(12))}
    updated = merge_scores(hud, '100000003', scores)
    assert updated.match_id == '100000003'
    assert (updated.roster[2].kills, updated.roster[2].deaths, updated.roster[2].assists) == ('2','10','4')
    assert updated.roster[2].souls == hud.roster[2].souls
    scores.pop('player 2')
    assert merge_scores(hud, '100000003', scores) is hud
