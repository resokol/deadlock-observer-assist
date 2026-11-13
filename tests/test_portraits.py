from pathlib import Path
import cv2
import numpy as np
from observer_assist.profile import Profile,Rect,TeamColor
from observer_assist.vision import detect


def portrait_profile(width=215,height=230,radius=6):
    return Profile(roi=Rect(0,0,width,height),target_size=(width,height),marker_mode='portraits',
                   teams=[TeamColor(1,20,tolerance=13,saturation_min=65,value_min=80,radius=radius),
                          TeamColor(2,112,tolerance=13,saturation_min=65,value_min=80,radius=radius)])


def test_round_textured_portrait_is_not_confused_with_empty_diamond():
    hsv=np.zeros((120,160,3),np.uint8)
    cv2.circle(hsv,(40,60),8,(20,180,200),2)
    # A varied face-like interior, without pretending it is a real hero asset.
    hsv[56:64,36:44]=(5,60,160);hsv[58:61,37:40]=(0,0,230)
    cv2.polylines(hsv,[np.array([[100,52],[108,60],[100,68],[92,60]])],True,(20,180,200),2)
    ds=detect(cv2.cvtColor(hsv,cv2.COLOR_HSV2BGR),portrait_profile(160,120,8))
    assert any(abs(d.x*160-40)<3 and abs(d.y*120-60)<3 for d in ds)
    assert not any(abs(d.x*160-100)<8 and abs(d.y*120-60)<8 for d in ds)


def test_unreliable_supplied_minimap_is_not_accepted_for_automatic_start():
    from observer_assist.autocalibration import autocalibrate
    frame=cv2.imread(str(Path(__file__).parents[1]/'observer_assist/assets/minimap-reference.png'))
    # This compressed frame is sufficient for map location, but the heuristic
    # produces too many proposals. The product must expose failure, not quietly
    # turn these into live predictions. A larger real sample is still needed.
    whole=np.zeros((591,1280,3),np.uint8);whole[351:581,940:1155]=frame
    result=autocalibrate(whole)
    assert not result.plausible
    assert 'заблокирован' in result.message
