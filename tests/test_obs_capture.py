import json
import os
from zipfile import ZipFile
from unittest.mock import Mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtCore import QObject, QEvent, QSettings, Qt, Signal
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import QApplication

from observer_assist import hud_desktop, hud_library
from observer_assist.hud_packages import HudPackages


def test_capture_is_a_normal_window_with_stable_title_and_live_active_route(monkeypatch):
    owner = QObject()
    view, page, retry = Mock(), Mock(), Mock()
    monkeypatch.setattr(hud_desktop, 'QWebEngineView', Mock(return_value=view))
    monkeypatch.setattr(hud_desktop, 'HudPage', Mock(return_value=page))
    monkeypatch.setattr(hud_desktop, 'QTimer', Mock(return_value=retry))
    view.winId.return_value=30
    api=Mock()
    capture = hud_desktop.ObsCaptureWindow('http://127.0.0.1:53557', owner, api=api)
    capture.show()
    assert view.setWindowTitle.call_args.args == ('Deadlock HUD — OBS Capture',)
    view.titleChanged.connect.call_args.args[0]('A dynamic imported HUD title')
    assert view.setWindowTitle.call_args.args == ('Deadlock HUD — OBS Capture',)
    flags = view.setWindowFlags.call_args.args[0]
    assert flags & Qt.WindowType.Window
    assert flags & Qt.WindowType.FramelessWindowHint
    view.setAttribute.assert_any_call(Qt.WidgetAttribute.WA_TranslucentBackground)
    assert flags & Qt.WindowType.WindowTransparentForInput
    assert flags & Qt.WindowType.WindowDoesNotAcceptFocus
    assert flags & Qt.WindowType.WindowStaysOnTopHint
    view.setAttribute.assert_any_call(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
    view.setAttribute.assert_any_call(Qt.WidgetAttribute.WA_ShowWithoutActivating)
    view.setFocusPolicy.assert_called_once_with(Qt.FocusPolicy.NoFocus)
    view.raise_.assert_not_called()
    from unittest.mock import call
    assert api.present_capture_window.call_args_list==[call(30),call(30,show=True)]
    assert (flags & Qt.WindowType.WindowType_Mask) == Qt.WindowType.Window
    url = view.setUrl.call_args.args[0]
    assert url.toString() == 'http://127.0.0.1:53557/hud/'
    assert page.setBackgroundColor.call_args.args[0].alpha() == 0
    assert view.resize.call_args.args == (1280, 720)
    view.show.assert_called_once()
    assert not hasattr(capture, 'set_background')
    capture.set_size((1920, 1080))
    assert view.resize.call_args.args == (1920, 1080)
    view.setUrl.assert_called_once()
    closed = Mock()
    capture.closed.connect(closed)
    capture.eventFilter(view, QCloseEvent())
    closed.assert_called_once()
    retry.stop.assert_called_once()
    view.stop.assert_called_once()
    view.deleteLater.assert_called_once()
    capture.close()  # repeated close is harmless
    closed.assert_called_once()


def test_capture_renderer_recovers_within_same_window(monkeypatch):
    owner = QObject()
    view, page, retry = Mock(), Mock(), Mock()
    monkeypatch.setattr(hud_desktop, 'QWebEngineView', Mock(return_value=view))
    monkeypatch.setattr(hud_desktop, 'HudPage', Mock(return_value=page))
    monkeypatch.setattr(hud_desktop, 'QTimer', Mock(return_value=retry))
    view.winId.return_value=30
    api=Mock()
    capture = hud_desktop.ObsCaptureWindow('http://127.0.0.1:53557', owner, api=api)
    capture.show()
    failed = page.renderProcessTerminated.connect.call_args.args[0]
    failed(None, 1)
    retry.start.assert_called()
    retry.timeout.connect.call_args.args[0]()
    view.reload.assert_called_once()
    assert view.setUrl.call_count == 1
    capture.close()
    view.close.assert_called_once()


def test_library_uses_one_capture_window_persists_settings_and_keeps_active_hud(monkeypatch, tmp_path):
    app = QApplication.instance() or QApplication([])
    settings = QSettings(str(tmp_path / 'manager.ini'), QSettings.Format.IniFormat)
    settings.setValue('obsCapture/background', '#ff00ff')  # legacy setting must not affect transparency
    packages = HudPackages(tmp_path / 'huds')
    alternate = tmp_path / 'capture-fixture.zip'
    with ZipFile(alternate, 'w') as archive:
        archive.writestr('hud.json', json.dumps({'id': 'capture-fixture', 'name': 'Fixture',
            'author': 'Test', 'version': '1', 'game': 'deadlock', 'variants': ['scoreboard']}))
        archive.writestr('index.html', '<html></html>')
    packages.install(alternate)
    server = Mock()
    server.return_value.url = 'http://127.0.0.1:53557'
    captures = []

    class Capture(QObject):
        closed = Signal()
        def __init__(self, url, owner, *, size, preview=False, live_available=None):
            super().__init__(owner)
            self.url, self.size = url, size
            self.initial_preview=preview
            self.live_available=live_available
            self.set_source=Mock()
            self.show = Mock()
            self.set_size = Mock()
            captures.append(self)
        def close(self):
            self.closed.emit()

    monkeypatch.setattr(hud_library, 'ObsCaptureWindow', Capture)
    library = hud_library.HudLibrary(packages, settings, server)
    try:
        assert library.obs_capture.text() == 'Открыть HUD оверлей'
        assert not hasattr(library, 'obs_background')
        assert 'WGC' in library.obs_capture.toolTip()
        library.obs_size.setCurrentIndex(library.obs_size.findData('1920x1080'))
        library.obs_capture.click()
        assert len(captures) == 1
        active = captures[-1]
        assert active.size == (1920, 1080) and active.initial_preview is False
        library.obs_source.setCurrentIndex(1)
        active.set_source.assert_called_with(True)
        library.obs_source.setCurrentIndex(0)
        active.set_source.assert_called_with(False)
        assert library.obs_capture.text() == 'Закрыть HUD оверлей'
        # The window follows shared server metadata; changing the package/variant
        # must not recreate the capture window or change the stable title/URL.
        library.selector.setCurrentIndex(library.selector.findData('capture-fixture'))
        library.variants.setCurrentIndex(library.variants.findData('scoreboard'))
        assert packages.active()['id'] == 'capture-fixture'
        assert packages.active()['variant'] == 'scoreboard'
        assert captures == [active]
        assert active.show.call_count == 1
        library.obs_size.setCurrentIndex(library.obs_size.findData('1280x720'))
        assert active.set_size.call_args.args == ((1280, 720),)
        library.obs_size.setCurrentIndex(library.obs_size.findData('1920x1080'))
        library.desktop_overlay.setChecked(True)
        library.desktop_overlay.setChecked(False)
        assert library._obs_capture is active
        active.closed.emit()  # Alt+F4 / native close
        assert library._obs_capture is None
        assert library.obs_capture.text() == 'Открыть HUD оверлей'
        library.obs_capture.click()
        assert len(captures) == 2
        library.obs_capture.click()
        assert library._obs_capture is None
        assert settings.value('obsCapture/background') == '#ff00ff'
        assert settings.value('obsCapture/size') == '1920x1080'
    finally:
        library.close_obs_capture()
        library.deleteLater()
        app.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_capture_auto_preview_switches_to_live_and_does_not_show_demo_on_dropout(monkeypatch):
    owner = QObject()
    view, page = Mock(), Mock()
    live = Mock(return_value=False)
    monkeypatch.setattr(hud_desktop, 'QWebEngineView', Mock(return_value=view))
    monkeypatch.setattr(hud_desktop, 'HudPage', Mock(return_value=page))
    monkeypatch.setattr(hud_desktop, 'QTimer', Mock(side_effect=[Mock(),Mock()]))
    capture = hud_desktop.ObsCaptureWindow('http://127.0.0.1:53557',owner,live_available=live,api=Mock())
    try:
        assert view.setUrl.call_args.args[0].query() == 'preview=1'
        live.return_value=True
        capture._refresh_source()
        assert view.setUrl.call_args.args[0].query() == ''
        count=view.setUrl.call_count
        live.return_value=False
        capture._refresh_source()
        assert view.setUrl.call_count==count
        capture.set_source(True)
        assert view.setUrl.call_args.args[0].query()=='preview=1'
        capture.set_source(False)
        assert view.setUrl.call_args.args[0].query()==''
    finally:capture.close()


def test_capture_never_places_demo_players_over_a_focused_game(monkeypatch):
    from observer_assist.capture import WindowSnapshot
    from observer_assist.profile import Rect
    owner=QObject()
    view,page,api=Mock(),Mock(),Mock()
    live=Mock(return_value=False)
    api.foreground_snapshot.return_value=None
    monkeypatch.setattr(hud_desktop,'QWebEngineView',Mock(return_value=view))
    monkeypatch.setattr(hud_desktop,'HudPage',Mock(return_value=page))
    monkeypatch.setattr(hud_desktop,'QTimer',Mock(side_effect=[Mock(),Mock()]))
    capture=hud_desktop.ObsCaptureWindow('http://127.0.0.1:53557',owner,live_available=live,api=api)
    try:
        assert view.setUrl.call_args.args[0].query()=='preview=1'
        # The first native frame may be delayed. When the game comes to the
        # foreground, switch to the transparent live/waiting route anyway.
        api.foreground_snapshot.return_value=WindowSnapshot(20,42,Rect(0,0,1920,1080),96,True,False,'Deadlock')
        capture._refresh_source()
        assert view.setUrl.call_args.args[0].query()==''
        live.return_value=True
        capture._refresh_source()
        live.return_value=False
        api.foreground_snapshot.return_value=None
        capture._refresh_source()
        assert view.setUrl.call_args.args[0].query()==''
        capture.set_source(True)  # Explicit operator-selected test output remains available.
        assert view.setUrl.call_args.args[0].query()=='preview=1'
    finally:capture.close()


def test_capture_repairs_z_order_when_topmost_game_is_activated(monkeypatch):
    from observer_assist.capture import WindowSnapshot
    from observer_assist.profile import Rect
    owner=QObject()
    view,page,api=Mock(),Mock(),Mock()
    view.winId.return_value=30
    view.isVisible.return_value=True
    view.isMinimized.return_value=False
    api.foreground_snapshot.return_value=WindowSnapshot(20,42,Rect(0,0,1920,1080),96,True,False,'Deadlock')
    api.overlay_needs_restore.return_value=False
    monkeypatch.setattr(hud_desktop,'QWebEngineView',Mock(return_value=view))
    monkeypatch.setattr(hud_desktop,'HudPage',Mock(return_value=page))
    monkeypatch.setattr(hud_desktop,'QTimer',Mock(side_effect=[Mock(),Mock()]))
    capture=hud_desktop.ObsCaptureWindow('http://127.0.0.1:53557',owner,live_available=lambda:True,api=api)
    try:
        capture.show()
        api.overlay_needs_restore.return_value=True
        capture._refresh_source()
        api.reassert_overlay.assert_called_once_with(30)
        # A later visibility change can hide the paint surface while the
        # native capture window still has the expected z-order.
        api.overlay_needs_restore.return_value = False
        page.isVisible.return_value = False
        view.setUrl.reset_mock()
        capture._refresh_source()
        page.setVisible.assert_called_once_with(True)
        view.setUrl.assert_not_called()
        view.activateWindow.assert_not_called()
        view.isMinimized.return_value=True
        capture._refresh_source()
        api.reassert_overlay.assert_called_once_with(30)
    finally:capture.close()
