from observer_assist.tracking import Tracker
from observer_assist.vision import Detection


def test_motion_keeps_identity_and_time_jump_resets_velocity():
    tracker = Tracker()
    first = tracker.update([Detection(1, .2, .3)], 0)[0]
    moved = tracker.update([Detection(1, .24, .3)], .2)[0]
    assert moved.id == first.id
    assert .1 < moved.vx < .3
    assert moved.age >= .2
    after_jump = tracker.update([Detection(1, .25, .3)], 5)[0]
    assert after_jump.vx == 0
    assert after_jump.age == 0


def test_missing_markers_do_not_create_visible_ghosts():
    tracker = Tracker()
    tracker.update([Detection(1, .2, .3)], 0)
    assert tracker.update([], .1) == []
    assert tracker.update([], 1) == []


def test_ambiguous_crossing_suppresses_tracks_instead_of_duplicating_players():
    tracker = Tracker()
    tracker.update([Detection(1, .4, .5), Detection(1, .5, .5)], 0)
    assert tracker.update([Detection(1, .445, .5)], .1) == []


def test_reset_removes_history():
    tracker = Tracker()
    tracker.update([Detection(1, .2, .3)], 0)
    tracker.reset()
    assert tracker.update([Detection(1, .3, .3)], .2)[0].age == 0
