import pytest
from observer_assist.profile import Profile, Rect, TeamColor


def calibrated():
    return Profile(roi=Rect(0, 0, 200, 200), target_size=(200, 200),
                   teams=[TeamColor(1, 20), TeamColor(2, 100)])


def test_profile_round_trip(tmp_path):
    p = calibrated()
    path = tmp_path / 'profile.json'
    p.save(path)
    assert Profile.load(path) == p


@pytest.mark.parametrize('field,value', [('fps', 0), ('fps', 61), ('dpi', 0),
                                       ('overlay_key', 'Ctrl+Alt+F10')])
def test_invalid_profile_rejected(field, value):
    p = calibrated()
    setattr(p, field, value)
    with pytest.raises(ValueError):
        p.validate()


def test_invalid_roi_and_missing_team_calibration_rejected():
    p = calibrated()
    p.roi = Rect(180, 0, 30, 40)
    with pytest.raises(ValueError): p.validate()
    p = calibrated()
    p.teams = []
    with pytest.raises(ValueError): p.validate()


def test_bad_json_gives_actionable_error(tmp_path):
    path = tmp_path / 'broken.json'
    path.write_text('{bad')
    with pytest.raises(ValueError, match='профил'):
        Profile.load(path)
