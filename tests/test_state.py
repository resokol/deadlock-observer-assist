import pytest

from observer_assist.state import ControlState


@pytest.mark.parametrize("visible", [False, True])
def test_analysis_toggle_clears_results_without_changing_visibility(visible):
    state = ControlState()
    state.overlay_visible = visible
    state.toggle_analysis()
    epoch = state.epoch
    assert state.accept_result(epoch, ["contact"])
    state.toggle_analysis()
    assert not state.analysis_enabled
    assert state.result == []
    assert state.overlay_visible is visible
    assert not state.accept_result(epoch, ["stale"])


def test_overlay_toggle_never_starts_or_stops_analysis():
    state = ControlState()
    state.toggle_overlay()
    assert not state.analysis_enabled
    state.toggle_analysis()
    state.toggle_overlay()
    assert state.analysis_enabled


def test_delayed_result_rejected_even_after_restart():
    state = ControlState()
    state.toggle_analysis()
    old = state.epoch
    state.toggle_analysis()
    state.toggle_analysis()
    assert not state.accept_result(old, ["wrong generation"])
    assert state.accept_result(state.epoch, ["fresh"])
    assert state.result == ["fresh"]


def test_profile_or_geometry_invalidation_rejects_previous_result():
    state = ControlState()
    state.toggle_analysis()
    old = state.epoch
    state.invalidate()
    assert not state.accept_result(old, ["old profile"])
    assert state.result == []
