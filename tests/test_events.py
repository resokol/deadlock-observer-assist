from observer_assist.events import EventEngine
from observer_assist.tracking import Track
from observer_assist.profile import Profile, Objective


def hero(i, team, x, y=.5, vx=0):
    return Track(i, team, x, y, vx=vx, vy=0, confidence=1, age=1, seen=0)


def settled(engine, tracks, profile=None):
    p = profile or Profile()
    engine.update(tracks, 0, p)
    return engine.update(tracks, .3, p)


def test_approaching_enemies_raise_one_event_and_id_is_stable():
    e = EventEngine()
    tracks = [hero(1, 1, .4, vx=.1), hero(2, 2, .6, vx=-.1)]
    events = settled(e, tracks)
    assert len(events) == 1
    assert events[0].kind == 'CONTACT'
    assert e.update(tracks, .4, Profile())[0].id == events[0].id


def test_diverging_groups_and_one_team_do_not_raise_events():
    assert settled(EventEngine(), [hero(1, 1, .4, vx=-.1), hero(2, 2, .6, vx=.1)]) == []
    assert settled(EventEngine(), [hero(1, 1, .4), hero(2, 1, .45)]) == []


def test_grouped_signals_merge_and_identify_possible_intercept():
    ts = [hero(1, 1, .4), hero(2, 2, .48), hero(3, 2, .49, .55)]
    events = settled(EventEngine(), ts)
    assert len(events) == 1
    assert events[0].kind == 'INTERCEPT'


def test_objective_requires_manual_definition_and_both_teams():
    p = Profile(objectives=[Objective('Центр', .5, .5)])
    ts = [hero(1, 1, .45), hero(2, 2, .55)]
    assert settled(EventEngine(), ts, p)[0].kind == 'OBJECTIVE'
    assert settled(EventEngine(), ts)[0].kind == 'CONTACT'
    assert settled(EventEngine(), ts[:1], p) == []


def test_events_expire_and_reset_clears_pending_history():
    e = EventEngine()
    ts = [hero(1, 1, .45), hero(2, 2, .55)]
    assert settled(e, ts)
    assert e.update([], 1, Profile()) == []
    e.reset()
    assert e.update(ts, 1.1, Profile()) == []


def test_at_most_three_separate_interest_areas():
    ts = []
    for i, (x,y) in enumerate([(.1,.1),(.8,.1),(.1,.8),(.8,.8)]):
        ts += [hero(i*2+1, 1, x, y), hero(i*2+2, 2, x+.04, y)]
    assert len(settled(EventEngine(), ts)) == 3


def test_unreliable_or_new_tracks_do_not_create_predictions():
    a,b = hero(1,1,.45),hero(2,2,.55)
    a.age = 0
    assert settled(EventEngine(), [a,b]) == []
