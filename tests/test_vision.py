import cv2
import numpy as np
from observer_assist.profile import Profile, Rect, TeamColor
from observer_assist.vision import detect


def scene():
    hsv = np.zeros((200, 200, 3), dtype=np.uint8)
    cv2.circle(hsv, (40, 60), 5, (20, 255, 255), -1)
    cv2.circle(hsv, (160, 140), 5, (100, 255, 255), -1)
    return cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)


def profile():
    return Profile(roi=Rect(0, 0, 200, 200), target_size=(200, 200),
                   teams=[TeamColor(1, 20), TeamColor(2, 100)])


def test_team_markers_detected_once_with_normalized_coordinates():
    ds = detect(scene(), profile())
    assert len(ds) == 2
    assert ds[0].team == 1
    assert abs(ds[0].x - .2) < .01
    assert abs(ds[0].y - .3) < .01
    assert ds[1].team == 2


def test_static_exclusion_and_large_map_region_do_not_become_heroes():
    p = profile()
    p.exclusions = [(0.1, 0.2, 0.2, 0.2)]
    frame = scene()
    frame[10:40, 80:140] = frame[60, 40]
    assert [d.team for d in detect(frame, p)] == [2]


def test_blank_and_wrong_size_frame_produce_no_predictions():
    assert detect(np.zeros((200, 200, 3), np.uint8), profile()) == []
    assert detect(np.zeros((100, 100, 3), np.uint8), profile()) == []


def test_hue_wraparound_recognizes_red_marker():
    p = profile()
    p.teams[0] = TeamColor(1, 1, tolerance=5)
    hsv = np.zeros((200, 200, 3), np.uint8)
    cv2.circle(hsv, (50, 50), 5, (178, 255, 255), -1)
    assert [d.team for d in detect(cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR), p)] == [1]
