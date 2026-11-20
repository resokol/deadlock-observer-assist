import os
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
import numpy as np
import pytest
from PySide6.QtTest import QTest
from PySide6.QtCore import QRect
from PySide6.QtWidgets import QApplication, QCheckBox, QFileDialog
from observer_assist.ui import ControlPanel, CalibrationCanvas, OverlayWindow
from observer_assist.profile import Profile, Rect
from observer_assist.profile import TeamColor
from observer_assist.events import InterestEvent
from observer_assist.capture import WindowSnapshot
from observer_assist.panorama import HudFrame, Portrait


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


def test_match_id_field_is_editable_during_analysis_and_names_csv(app,tmp_path,monkeypatch):
    panel=ControlPanel(panorama_log=tmp_path/'console.log')
    panel.state.toggle_analysis()
    panel.refresh()
    assert panel.match_id_edit.isEnabled()
    QTest.keyClicks(panel.match_id_edit,'100000001x')
    assert panel.match_id_edit.text()=='100000001'

    roster=tuple(Portrait(i,'Player','Hero','1','2','3','40k',None,False) for i in range(1,9))
    panel.stats_frame=HudFrame('sample','session',100,None,(),roster)
    proposed=[]

    def save_dialog(parent,title,filename,file_filter):
        proposed.append(filename)
        return str(tmp_path/filename),file_filter

    monkeypatch.setattr(QFileDialog,'getSaveFileName',save_dialog)
    panel.export_final_stats()
    panel.match_id_edit.clear()
    panel.export_final_stats()
    assert proposed==['deadlock-100000001-last-observed.csv','deadlock-last-observed.csv']
    assert all((tmp_path/filename).is_file() for filename in proposed)
    panel.close()


def test_panorama_leaves_camera_keys_to_deadlock(app,tmp_path):
    panel=ControlPanel(panorama_log=tmp_path/'console.log')
    try:
        assert [box.text() for box in panel.findChildren(QCheckBox) if 'камеру по клавишам' in box.text()] == []
    finally:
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


def test_overlay_marks_the_projected_contact_point(app):
    overlay=OverlayWindow()
    overlay.resize(240,240)
    overlay.set_events([InterestEvent(1,'APPROACH',.65,.50,.1,3,'Прогноз сближения',
                                     frozenset({1,2}),0,1,shortcut='2',eta_seconds=2)])
    rendered=overlay.grab().toImage()
    assert rendered.pixelColor(156,120).name()=='#f6bd60'
    overlay.close()


def test_live_overlay_uses_monitor_geometry_and_shows_idle_status(app,tmp_path,monkeypatch):
    from time import monotonic
    from types import SimpleNamespace

    panel=ControlPanel(panorama_log=tmp_path/'console.log')
    game=WindowSnapshot(11,100,Rect(2560,0,1920,1080),120,True,False,'Deadlock')
    monitor=Rect(2560,0,1920,1080)
    screen=SimpleNamespace(name=lambda:'Vendor display',
                           geometry=lambda:QRect(2560,0,1536,864),devicePixelRatio=lambda:1.25)
    monkeypatch.setattr(QApplication,'screens',lambda:[screen])
    panel.api=SimpleNamespace(snapshot=lambda hwnd:game,monitor=lambda hwnd:(monitor,'\\\\.\\DISPLAY2'),
                              occluders=lambda hwnd,ignored:[])
    panel.baseline=game
    panel.capture_excluded=True
    frame=HudFrame('sample','session',100,(.75,.5,.25,.5),(),())
    session=SimpleNamespace(frame=frame,last_success=monotonic(),stats_frame=None)
    panel.worker=SimpleNamespace(session=session,stop=lambda:True)
    panel.render_panorama(True,True,[])
    assert panel.overlay.isVisible()
    assert panel.overlay.geometry().getRect()==(3712,432,384,432)
    assert not panel.overlay.grab().toImage().pixelColor(12,12).alpha()==0
    panel.render_panorama(True,False,[])
    assert not panel.overlay.isVisible()
    panel.close()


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


def test_switching_selected_window_invalidates_previous_capture_and_approval(app):
    from observer_assist.autocalibration import CalibrationResult
    profile=Profile(roi=Rect(0,0,100,100),target_size=(100,100),marker_mode='portraits',
                    teams=[TeamColor(1,20,radius=6),TeamColor(2,110,radius=6)])
    panel=ControlPanel(api=None,profile=profile)
    a=WindowSnapshot(10,20,Rect(0,0,100,100),96,True,False,'Deadlock A')
    b=WindowSnapshot(11,21,Rect(200,0,100,100),96,True,False,'Deadlock B')
    panel.windows_combo.clear();panel.windows_combo.addItem('A',a);panel.windows_combo.addItem('B',b)
    panel.baseline=a;panel.auto_result=CalibrationResult(profile,[],{},'Preview',True)
    panel.quick_confirm.setEnabled(True);panel.quick_confirm.setChecked(True)
    panel.windows_combo.setCurrentIndex(1);panel.refresh()
    assert panel.baseline is None
    assert not panel.quick_confirm.isChecked()
    assert not panel.analysis_button.isEnabled()
    panel.close()


def test_edited_portrait_profile_can_be_previewed_and_reconfirmed_without_reset(app):
    import cv2
    profile=Profile(roi=Rect(0,0,100,100),target_size=(100,100),marker_mode='portraits',
                    teams=[TeamColor(1,20,radius=8),TeamColor(2,110,radius=8)],
                    exclusions=[(.85,.85,.1,.1)])
    hsv=np.zeros((100,100,3),np.uint8)
    for x,hue in [(25,20),(75,110)]:
        cv2.circle(hsv,(x,50),8,(hue,180,200),2)
        hsv[46:54,x-4:x+4]=(5,60,160);hsv[48:51,x-3:x]=(0,0,230)
    panel=ControlPanel(api=None,profile=profile)
    panel.set_frame(cv2.cvtColor(hsv,cv2.COLOR_HSV2BGR))
    panel.calibration_changed();panel.preview()
    assert panel.auto_result is not None and panel.auto_result.plausible
    assert panel.quick_confirm.isEnabled()
    assert panel.profile.exclusions==[(.85,.85,.1,.1)]
    assert panel.profile.teams[0].hue==20
    panel.quick_confirm.setChecked(True)
    assert panel.analysis_button.isEnabled()
    panel.close()


def test_autosave_failure_does_not_leave_an_unstarted_worker(app,tmp_path,monkeypatch):
    profile=Profile(roi=Rect(0,0,100,100),target_size=(100,100),teams=[TeamColor(1,20),TeamColor(2,110)])
    panel=ControlPanel(api=None,profile=profile,config_path=tmp_path/'saved.json')
    class Api:
        def monitor(self,hwnd):return Rect(0,0,1920,1080),app.primaryScreen().name()
        def exclude_overlay(self,hwnd):return True
    panel.api=Api();panel.baseline=WindowSnapshot(10,20,Rect(0,0,100,100),96,True,False,'Deadlock')
    def denied(*_):raise OSError('no write permission')
    monkeypatch.setattr(Profile,'save',denied)
    try:
        panel.toggle_analysis()
        assert panel.worker is None
        assert not panel.state.analysis_enabled
        panel.toggle_analysis()
        assert 'join' not in panel.status.text()
    finally:
        # Only the unfixed version leaves a thread that never started.
        if panel.worker is not None and panel.worker.ident is None:panel.worker=None
        panel.close()
