from observer_assist.hud_switch_delay import SpectatorSwitchDelay, with_spectator_fields


def snapshot(player, selection, hp, **match_data):
    return {'selected': {'player': player, 'hp': hp, 'maxHp': 100},
            'selection': selection, **match_data}


def test_hud_and_vmix_switch_independently_on_the_same_camera_event():
    hud, pov = SpectatorSwitchDelay(), SpectatorSwitchDelay()
    first = snapshot('A', 1, 91)
    second = snapshot('B', 2, 72, gameClock='08:01', rift={'phase': 'spawned', 'id': 'event'})

    for track, delay in ((hud, 250), (pov, 700)):
        assert track.update(first, 'match', delay, now=0) == {}
        assert track.update(first, 'match', delay, now=1)['selected']['player'] == 'A'

    assert hud.update(second, 'match', 250, now=2)['selected']['player'] == 'A'
    assert pov.update(second, 'match', 700, now=2)['selected']['player'] == 'A'
    kept = with_spectator_fields(second, hud.update(second, 'match', 250, now=2.2))
    assert kept['selected']['hp'] == 91
    assert kept['selection'] == 1
    assert (kept['gameClock'], kept['rift']) == ('08:01', second['rift'])

    newest = snapshot('B', 2, 17, gameClock='08:02', rift=second['rift'])
    assert hud.update(newest, 'match', 250, now=2.3)['selected']['hp'] == 17
    assert pov.update(newest, 'match', 700, now=2.3)['selected']['player'] == 'A'
    assert pov.update(newest, 'match', 700, now=2.8)['selected']['player'] == 'B'


def test_rapid_switches_keep_their_order_and_match_loss_drops_pending_players():
    delay = SpectatorSwitchDelay()
    first = snapshot('A', 1, 100)
    second = snapshot('B', 2, 70)
    third = snapshot('A', 3, 60)
    delay.update(first, 'match', 500, now=0)
    delay.update(first, 'match', 500, now=1)
    delay.update(second, 'match', 500, now=2)
    delay.update(third, 'match', 500, now=2.2)
    assert delay.update(third, 'match', 500, now=2.55)['selected']['player'] == 'B'
    assert delay.update(third, 'match', 500, now=2.8)['selection'] == 3

    delay.update(second, 'match', 500, now=3)
    assert delay.update(None, 'match', 500, now=3.1) == {}
    assert delay.update(first, 'next match', 500, now=4) == {}
    assert delay.update(first, 'next match', 0, now=4.1)['selected']['player'] == 'A'
