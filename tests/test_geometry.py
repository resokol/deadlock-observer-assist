from observer_assist.profile import Rect
from observer_assist.capture import WindowSnapshot, SourceValidity, validate_snapshot, physical_to_logical


def test_dpi_mapping_preserves_position_relative_to_monitor():
    monitor = Rect(1920, 0, 2560, 1440)
    rect = Rect(2120, 100, 400, 200)
    for scale, want in [(1, (2120, 100, 400, 200)),
                        (1.25, (2080, 80, 320, 160)),
                        (1.5, (2053, 67, 267, 133))]:
        assert physical_to_logical(rect, monitor, (1920, 0), scale) == want


def test_source_rejects_closed_minimized_reused_or_moved_window():
    base = WindowSnapshot(10, 20, Rect(0,0,1920,1080), 96, True, False)
    roi = Rect(1600, 750, 250, 250)
    for bad in [WindowSnapshot(10,21,base.rect,96,True,False),
                WindowSnapshot(10,20,base.rect,96,True,True),
                WindowSnapshot(10,20,base.rect,96,False,False),
                WindowSnapshot(10,20,Rect(1,0,1920,1080),96,True,False),
                WindowSnapshot(10,20,base.rect,120,True,False)]:
        assert not validate_snapshot(base,bad,roi,[]).valid
    assert not validate_snapshot(base,None,roi,[]).valid


def test_covered_minimap_invalid_but_unrelated_window_and_still_scene_valid():
    s = WindowSnapshot(10,20,Rect(0,0,1920,1080),96,True,False)
    roi = Rect(1600,750,250,250)
    assert not validate_snapshot(s,s,roi,[Rect(1700,800,100,100)]).valid
    assert validate_snapshot(s,s,roi,[Rect(20,20,100,100)]).valid
    assert validate_snapshot(s,s,roi,[]).valid
