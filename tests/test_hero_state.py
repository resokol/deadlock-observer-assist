from copy import deepcopy

import pytest

from observer_assist.hud_kda import fill_kda
from observer_assist.hero_state import with_hero_state


def sample():
    frame = {'matchId':'152452425', 'gameClock':'02:00',
             'teams':[{'side':2,'players':[{'name':'one','heroId':19,'ultimate':{'unlocked':True,'ready':False}}]}],
             'selected':{'player':'one','side':2}}
    source = {'matchId':'152452425', 'gameSeconds':119.5,
              'players':[{'team':2,'name':'one','heroId':19,'ultimate':{'cooldown':5},
                          'heroResource':{'kind':'rage','current':80,'maximum':100},
                          'controlEffects':[{'kind':'stun','duration':1,'secondsRemaining':0.5},
                                            {'kind':'sleep','duration':3,'secondsRemaining':2},
                                            {'kind':'blind'}]}]}
    return frame, source


def test_native_timer_and_zero_resource_win_and_expired_disable_is_removed():
    frame, source = sample()
    frame['selected'].update(ultimate={'cooldown':8},heroResource={'kind':'rage','current':0,'maximum':100})
    before = deepcopy(frame)
    data = fill_kda(frame,[source])
    player = data['teams'][0]['players'][0]
    assert player['heroResource']['current'] == 0
    assert player['ultimate'] == {'unlocked':True,'ready':False,'cooldown':8,'source':'panorama'}
    assert player['controlEffects'] == data['selected']['controlEffects'] == [
        {'kind':'sleep','duration':3,'secondsRemaining':1.5,'source':'sourcetv'},
        {'kind':'blind','source':'sourcetv'}]
    assert frame == before
    assert fill_kda(frame,[])['teams'][0]['players'][0]['ultimate']['cooldown'] == 8


@pytest.mark.parametrize('change', ['stale','future','wrongMatch','missingMatch','wrongHero','wrongSide',
                                    'wrongAccount','duplicate','held','paused','final'])
def test_unverified_or_old_player_observations_are_never_reused(change):
    frame, source = sample()
    row = source['players'][0]
    if change == 'stale': source['gameSeconds'] = 117
    if change == 'future': source['gameSeconds'] = 120.01
    if change == 'wrongMatch': source['matchId'] = '152452426'
    if change == 'missingMatch': frame.pop('matchId')
    if change == 'wrongHero': row['heroId'] = 64
    if change == 'wrongSide': row['team'] = 3
    if change == 'wrongAccount':
        row['accountId'] = 200
        frame['teams'][0]['players'][0]['_accountId'] = 201
    if change == 'duplicate': source['players'].append(dict(row))
    if change == 'held': frame['frameHeld'] = True
    if change == 'paused': frame['paused'] = True
    if change == 'final': frame['matchEnded'] = True
    assert with_hero_state(frame,source,120) is frame


def test_timers_respect_ready_locked_stopped_and_camera_change():
    frame, source = sample()
    player = frame['teams'][0]['players'][0]
    for flags in ({'ready':True},{'unlocked':False}):
        player['ultimate'] = flags
        assert 'cooldown' not in with_hero_state(frame,source,120)['teams'][0]['players'][0]['ultimate']
    player.pop('ultimate')
    assert with_hero_state(frame,source,120)['selected']['ultimate']['cooldown'] == 4.5
    source['players'][0]['ultimate']['stopped'] = True
    frame['cameraSwitching'] = True
    data = with_hero_state(frame,source,120)
    assert data['selected'] == frame['selected']
    assert data['teams'][0]['players'][0]['ultimate']['cooldown'] == 5
