import os
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
import numpy as np
import pytest
from PySide6.QtWidgets import QApplication
from observer_assist.ui import ControlPanel, CalibrationCanvas, OverlayWindow
from observer_assist.profile import Profile, Rect
from observer_assist.profile import TeamColor
from observer_assist.events import InterestEvent
from observer_assist.capture import WindowSnapshot


@pytest.fixture(scope='module')
def app():
    return QApplication.instance() or QApplication([])


def test_panel_buttons_control_real_state_independently_without_game(app):
    panel=ControlPanel(api=None)
    assert not panel.state.analysis_enabled
    old=panel.state.overlay_visible
    panel.overlay_button.click()
    assert panel.state.overlay_visible is not old
    assert not panel.state.analysis_enabled
    panel.analysis_button.click()
    assert not panel.state.analysis_enabled
    assert panel.status.text()
    panel.close()


def test_canvas_maps_scaled_image_and_overlay_can_render_events(app,tmp_path):
    p=Profile(roi=Rect(20,20,60,60),target_size=(100,100))
    canvas=CalibrationCanvas(p)
    canvas.resize(600,400)
    canvas.set_image(np.zeros((100,100,3),np.uint8))
    assert canvas.image_point(300,200)==(50,50)
    assert canvas.image_point(5,100) is None
    overlay=OverlayWindow()
    overlay.resize(300,300)
    overlay.set_events([InterestEvent(1,'CONTACT',.5,.5,.1,3,'Возможный контакт',frozenset({1,2}),0,1)])
    assert overlay.grab().save(str(tmp_path/'overlay.png'))
    overlay.close()


def test_stop_button_updates_status_and_clears_visible_events(app):
    panel=ControlPanel(api=None)
    panel.state.toggle_analysis()
    panel.status.setText('Анализ работает')
    panel.analysis_button.click()
    assert not panel.state.analysis_enabled
    assert 'выключен' in panel.status.text().lower()
    assert panel.overlay.events==[]
    panel.close()


def test_source_picker_excludes_own_process_before_selecting_game(app):
    own=WindowSnapshot(10,os.getpid(),Rect(0,0,1160,850),96,True,False,'Deadlock Observer Assist')
    game=WindowSnapshot(11,os.getpid()+100,Rect(0,0,1920,1080),96,True,False,'Deadlock')
    class Api:
        def windows(self):return [own,game]
    panel=ControlPanel(api=None);panel.api=Api();panel.refresh_windows()
    assert panel.windows_combo.count()==1
    assert panel.windows_combo.currentData().hwnd==11
    panel.windows_combo.clear();panel.windows_combo.addItem('Old own window',own)
    panel.capture_window()
    assert panel.baseline is None
    assert 'собственное' in panel.status.text().lower()
    panel.close()


def test_simple_start_is_default_and_advanced_controls_are_optional(app):
    panel=ControlPanel(api=None)
    assert panel.tabs.currentWidget() is panel.quick_page
    assert not panel.tabs.isTabVisible(1)
    assert not panel.tabs.isTabVisible(2)
    panel.advanced_button.click()
    assert panel.tabs.isTabVisible(1)
    assert panel.tabs.currentWidget() is panel.calibration_page
    panel.advanced_button.click()
    assert panel.tabs.currentWidget() is panel.quick_page
    panel.close()


def test_failed_auto_calibration_never_enables_analysis(app):
    panel=ControlPanel(api=None)
    panel.set_frame(np.zeros((591,1280,3),np.uint8))
    panel.run_auto_setup()
    assert not panel.state.analysis_enabled
    assert not panel.analysis_button.isEnabled()
    assert 'карт' in panel.quick_status.text().lower()
    panel.close()


def test_confirmed_auto_settings_save_locally_and_new_frame_invalidates_confirmation(app,tmp_path):
    from observer_assist.autocalibration import CalibrationResult
    path=tmp_path/'saved.json'
    profile=Profile(roi=Rect(0,0,100,100),target_size=(100,100),teams=[TeamColor(1,20),TeamColor(2,110)])
    panel=ControlPanel(api=None,profile=profile,config_path=path)
    panel.auto_attempted=True
    panel.auto_result=CalibrationResult(profile,[],{},'Preview',True)
    panel.quick_confirm.setEnabled(True)
    assert not path.exists()
    panel.quick_confirm.setChecked(True)
    assert Profile.load(path)==profile
    panel.set_frame(np.zeros((100,100,3),np.uint8));panel.refresh()
    assert not panel.quick_confirm.isChecked()
    assert not panel.analysis_button.isEnabled()
    assert panel.auto_result is None
    panel.close()


@pytest.mark.parametrize('change',['color','region'])
def test_adjusting_automatic_profile_requires_a_new_check(app,change):
    from observer_assist.autocalibration import CalibrationResult
    profile=Profile(roi=Rect(0,0,100,100),target_size=(100,100),marker_mode='portraits',
                    teams=[TeamColor(1,20,radius=6),TeamColor(2,110,radius=6)])
    panel=ControlPanel(api=None,profile=profile)
    panel.auto_attempted=True;panel.auto_result=CalibrationResult(profile,[],{},'Preview',True)
    panel.quick_confirm.setEnabled(True);panel.quick_confirm.setChecked(True)
    if change=='color':panel.set_team_field(1,'hue',25)
    else:panel.calibration_changed()
    panel.refresh()
    assert not panel.analysis_button.isEnabled()
    assert not panel.quick_confirm.isChecked()
    panel.close()
