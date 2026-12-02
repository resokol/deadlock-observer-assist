from observer_assist.match_analytics import player_rates, win_estimate


def test_rates_are_current_match_and_missing_data_never_zero():
    assert player_rates({'souls': '20k', 'heroDamage': 12000}, '20:00') == {'soulsPerMinute': 1000, 'damagePerMinute': 600}
    assert player_rates({'netWorth': 22500, 'souls': '20k', 'heroDamage': 0}, '15:00') == {'soulsPerMinute': 1500, 'damagePerMinute': 0}
    assert player_rates({}, '20:00') == {'soulsPerMinute': None, 'damagePerMinute': None}
    assert player_rates({'souls': 100}, '0:00')['soulsPerMinute'] is None


def test_forecast_unknown_and_equal_and_mirrored():
    def frame(a,b):
        return {'gameClock': '20:00', 'teams': [{'side':2,'netWorth':a},{'side':3,'netWorth':b}]}
    assert win_estimate(frame(None,1000)) is None
    equal = win_estimate(frame('100k','100k'))
    assert equal['left'] == equal['right'] == 50
    a,b = win_estimate(frame('150k','100k')),win_estimate(frame('100k','150k'))
    assert a['left'] > 50 and a['left'] + a['right'] == 100
    assert a['left'] == b['right'] and a['method'] == 'heuristic'


def test_forecast_uses_buildings_and_alive_only_when_verified():
    equal = {'gameClock':'30:00', 'teams':[
      {'side':2,'netWorth':100000,'players':[{'hpPercent':100}], 'structures':{'guardians':[True,True,True],'walkers':[True,True,True]}},
      {'side':3,'netWorth':100000,'players':[{'hpPercent':0}], 'structures':{'guardians':[False,True,True],'walkers':[False,True,True]}}]}
    full = win_estimate(equal)
    assert full['left'] > 50 and 'structures' in full['basis'] and 'alive' in full['basis']
    equal['teams'][1]['structures']['guardians'][0] = None
    assert 'structures' not in win_estimate(equal)['basis']


def test_claims_include_multiple_sides_and_dedupe():
    from observer_assist.panorama_health import _mid_boss_state
    data = {'id':'boss:1','killedBy':2,'claimedBy':3,'claims':[
        {'id':'orb:1','side':2,'player':'Ada','at':1000},
        {'id':'orb:2','side':3,'player':'Ben','at':2000},
        {'id':'orb:2','side':3,'player':'Ben','at':2000},
        {'id':'orb:3','side':2,'player':None,'at':None}]}
    result = _mid_boss_state(data)
    assert [c['side'] for c in result['claims']] == [2,3,2]
    assert [c['player'] for c in result['claims']] == ['Ada','Ben',None]
