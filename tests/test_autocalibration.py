from pathlib import Path
import cv2
import numpy as np
import pytest
from observer_assist.autocalibration import locate_minimap, autocalibrate


def reference():
    return cv2.imread(str(Path(__file__).parents[1]/'observer_assist/assets/minimap-reference.png'))


@pytest.mark.parametrize('scale,left,top',[(1,940,351),(.75,700,290),(1.4,1260,650)])
def test_minimap_location_recovers_translation_and_scale_with_black_bars(scale,left,top):
    mini=cv2.resize(reference(),None,fx=scale,fy=scale)
    frame=np.zeros((max(700,top+mini.shape[0]+20),max(1300,left+mini.shape[1]+20),3),np.uint8)
    frame[top:top+mini.shape[0],left:left+mini.shape[1]]=mini
    rect,details=locate_minimap(frame)
    assert abs(rect.left-left)<5 and abs(rect.top-top)<5
    assert abs(rect.width-mini.shape[1])<7 and abs(rect.height-mini.shape[0])<7
    assert details['inliers']>=10


def test_no_map_or_uniform_frame_does_not_silently_guess_position():
    with pytest.raises(ValueError,match='карт'):
        locate_minimap(np.full((591,1280,3),100,np.uint8))


def test_auto_setup_returns_preview_and_distinct_team_colors():
    mini=reference()
    frame=np.zeros((591,1280,3),np.uint8);frame[351:581,940:1155]=mini
    result=autocalibrate(frame)
    result.profile.validate()
    assert result.profile.marker_mode=='portraits'
    assert len(result.profile.teams)==2
    assert result.profile.target_size==(1280,591)
    assert result.map_details['inliers']>=10
    assert result.message


def test_original_reference_locates_second_independent_real_minimap():
    # Different match moment, different scale, no added black sidebars. Only
    # the map crop is retained; the shipped locator still uses image one.
    crop=cv2.imread(str(Path(__file__).parent/'fixtures/second-minimap.png'))
    frame=np.zeros((719,1280,3),np.uint8)
    frame[420:712,996:1278]=crop
    rect,details=locate_minimap(frame)
    assert 995<=rect.left<=1020 and 415<=rect.top<=440
    assert 245<=rect.width<=280 and 260<=rect.height<=300
    assert details['inliers']>=10
