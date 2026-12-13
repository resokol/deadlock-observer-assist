import os
from unittest.mock import Mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import pytest
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication

from observer_assist import steam
from observer_assist.spectator_camera import SpectatorCameraPanel


def test_operator_speed_persists_without_overriding_by_default(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    clipboard = Mock()
    monkeypatch.setattr(QApplication, 'clipboard', lambda: clipboard)
    settings = QSettings(str(tmp_path / 'camera.ini'), QSettings.Format.IniFormat)
    panel = SpectatorCameraPanel(settings)
    assert panel.launch_speed() is None
    assert panel.speed.value() == 600
    panel.speed.setValue(350)
    panel.enabled_box.setChecked(True)
    again = SpectatorCameraPanel(settings)
    assert again.launch_speed() == 350
    again.copy_value.click()
    clipboard.setText.assert_called_with('citadel_observer_roaming_speed 350')
    again.copy_query.click()
    clipboard.setText.assert_called_with('citadel_observer_roaming_speed')
    again.enabled_box.setChecked(False)
    assert SpectatorCameraPanel(settings).launch_speed() is None


@pytest.mark.parametrize('speed', [None, 300, 1200, True, 300.5, '300 +quit', 1201])
def test_launch_forwards_only_opt_in_numeric_observer_cvar(monkeypatch, tmp_path, speed):
    monkeypatch.setattr(steam.sys, 'platform', 'win32')
    monkeypatch.setattr(steam, 'find_steam', lambda: tmp_path / 'steam.exe')
    monkeypatch.setattr(steam, 'is_deadlock_running', lambda: False)
    monkeypatch.delenv('LOCALAPPDATA', raising=False)
    start = Mock()
    monkeypatch.setattr(steam.subprocess, 'Popen', start)
    if type(speed) is not int and speed is not None or speed == 1201:
        with pytest.raises(ValueError):
            steam.launch_deadlock(False, observer_speed=speed)
        start.assert_not_called()
        return
    steam.launch_deadlock(False, observer_speed=speed)
    args = [str(tmp_path / 'steam.exe'), '-applaunch', '1422450', '-condebug']
    if speed is not None:
        args += ['+citadel_observer_roaming_speed', str(speed)]
    start.assert_called_once_with(args, cwd=tmp_path)


def test_manager_launches_with_the_requested_camera_speed(tmp_path, monkeypatch):
    from observer_assist.hud_manager import HudManager

    app = QApplication.instance() or QApplication([])
    settings = QSettings(str(tmp_path / 'manager.ini'), QSettings.Format.IniFormat)
    launch = Mock()
    monkeypatch.setattr(steam, 'launch_deadlock', launch)
    window = HudManager(settings, hud_directory=tmp_path / 'HUDs')
    try:
        window.spectator_camera.speed.setValue(1150)
        window.spectator_camera.enabled_box.setChecked(True)
        window.launch_button.click()
        launch.assert_called_once_with(False, observer_speed=1150, panorama_health=True,
                                       native_hud={'customMinimapBackdrop': False, 'ingameHudKey': 'key_pad_0'})
        window.spectator_camera.enabled_box.setChecked(False)
        window.launch_button.click()
        launch.assert_called_with(False, panorama_health=True, native_hud={'customMinimapBackdrop': False, 'ingameHudKey': 'key_pad_0'})
    finally:
        window.close()
