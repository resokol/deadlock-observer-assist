import math

import pytest


def estimate(snapshot):
    from stat_manager.win_probability import win_probability
    return win_probability(snapshot)


def match(amber=10000, sapphire=10000, **extra):
    return {'status': 'live', 'teams': [
        {'side': 2, 'netWorth': amber}, {'side': 3, 'netWorth': sapphire}], **extra}


@pytest.mark.parametrize('snapshot', [None, {}, {'status': 'waiting'}, match(None, 10000),
                                      match(float('nan'), 10000), match(True, 10000),
                                      match(-1, 10000), match(0, 0), match(status='stale'),
                                      match(status='incomplete'), {'teams': [{'side': []}]}])
def test_missing_invalid_and_stale_inputs_are_unavailable(snapshot):
    result = estimate(snapshot)
    assert result['status'] == 'unavailable'
    assert result['amber'] is result['sapphire'] is None


def test_local_estimate_is_symmetric_complementary_and_labelled():
    even = estimate(match())
    ahead = estimate(match(20000, 10000))
    behind = estimate(match(10000, 20000))
    assert even['amber'] == even['sapphire'] == 50
    assert ahead['amber'] > 50 > behind['amber']
    assert ahead['amber'] == behind['sapphire']
    assert ahead['amber'] + ahead['sapphire'] == 100
    assert ahead['method'] == 'souls_heuristic_uncalibrated'


def test_k_formatted_souls_and_player_totals_are_supported():
    assert estimate(match('20k', '10,0k')) == estimate(match(20000, 10000))
    snapshot = {'status': 'live', 'teams': [
        {'side': 2, 'players': [{'souls': 2000} for _ in range(6)]},
        {'side': 3, 'players': [{'netWorth': 1000} for _ in range(6)]}]}
    assert estimate(snapshot) == estimate(match(12000, 6000))
    del snapshot['teams'][0]['players'][0]['souls']
    assert estimate(snapshot)['status'] == 'unavailable'


@pytest.mark.parametrize('values', [(float('inf'), 1), (1e300, 1), (1, 1e300)])
def test_estimate_never_leaks_nan_or_infinity(values):
    result = estimate(match(*values))
    if result['status'] == 'ready':
        assert all(math.isfinite(result[key]) and 0 < result[key] < 100 for key in ('amber', 'sapphire'))


def test_validated_upstream_probability_is_preferred_with_explicit_scale():
    result = estimate(match(winProbability={'amber': 63.2, 'sapphire': 36.8}))
    assert result == {'status': 'ready', 'method': 'upstream', 'amber': 63.2, 'sapphire': 36.8}
    assert estimate(match(winProbability={'amber': .632, 'sapphire': .368, 'unit': 'fraction'})) == result


@pytest.mark.parametrize('probability', [{'amber': 60, 'sapphire': 50}, {'amber': True, 'sapphire': 99},
                                       {'amber': float('nan'), 'sapphire': 40},
                                       {'amber': .6, 'sapphire': .4},
                                       {'amber': 60, 'sapphire': 40, 'unit': 'unknown'}])
def test_invalid_upstream_data_does_not_override_local_estimate(probability):
    assert estimate(match(winProbability=probability)) == estimate(match())


def test_final_winner_is_exact_and_live_winning_side_is_not_final():
    assert estimate(match(final=True, winningSide=2)) == {
        'status': 'final', 'method': 'result', 'amber': 100.0, 'sapphire': 0.0}
    assert estimate(match(final=True, winningSide=3))['sapphire'] == 100
    assert estimate(match(winningSide=2))['amber'] == 50
    assert estimate({'final': True, 'winningSide': 4})['status'] == 'unavailable'


def test_partial_player_totals_and_final_without_winner_are_unavailable():
    assert estimate({'status': 'live', 'teams': [
        {'side': 2, 'players': [{'souls': 1000}, {'souls': 1000}]},
        {'side': 3, 'players': [{'souls': 1000}]}]})['status'] == 'unavailable'
    assert estimate(match(final=True))['status'] == 'unavailable'
