from types import SimpleNamespace
from unittest.mock import Mock

from PySide6.QtCore import QObject, QRect, Qt
from PySide6.QtGui import QCloseEvent
from PySide6.QtTest import QSignalSpy

from observer_assist import hud_desktop
from observer_assist.capture import WindowSnapshot
from observer_assist.profile import Rect


def test_overlay_follows_game_at_monitor_dpi_and_keeps_preview_when_game_closes(monkeypatch):
    owner = QObject()
    primary_screen = SimpleNamespace(geometry=lambda: QRect(0, 0, 1920, 1080),
                                     availableGeometry=lambda: QRect(0, 0, 1920, 1040))
    owner.screen = Mock(return_value=primary_screen)
    view = Mock()
    view.winId.return_value = 30
    timer = Mock()
    monkeypatch.setattr(hud_desktop, 'QWebEngineView', Mock(return_value=view))
    monkeypatch.setattr(hud_desktop, 'HudPage', Mock())
    monkeypatch.setattr(hud_desktop, 'QTimer', Mock(return_value=timer))
    api = Mock()
    api.windows.return_value = []
    api.monitor.return_value = Rect(1920, 0, 2560, 1440), r'\\.\DISPLAY2'
    screen = SimpleNamespace(name=lambda: 'Monitor manufacturer label',
                             geometry=lambda: QRect(1920, 0, 1707, 960),
                             availableGeometry=lambda: QRect(1920, 0, 1707, 920),
                             devicePixelRatio=lambda: 1.5)
    screens = [primary_screen, screen]
    monkeypatch.setattr(hud_desktop, 'QGuiApplication', SimpleNamespace(screens=lambda: screens,
                                                                      primaryScreen=lambda: primary_screen))
    overlay = hud_desktop.DesktopHud('http://127.0.0.1:53557', owner, api=api)
    try:
        overlay.start()
        view.show.assert_called_once()
        flags = view.setWindowFlags.call_args.args[0]
        assert flags & Qt.WindowType.FramelessWindowHint
        assert flags & Qt.WindowType.WindowStaysOnTopHint
        assert flags & Qt.WindowType.WindowTransparentForInput
        assert flags & Qt.WindowType.WindowDoesNotAcceptFocus
        view.setAttribute.assert_any_call(Qt.WidgetAttribute.WA_TranslucentBackground)
        view.setAttribute.assert_any_call(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        view.setUrl.assert_called_once()
        assert view.setUrl.call_args.args[0].query() == 'desktop=1&preview=1'
        api.exclude_overlay.assert_called_once_with(30)

        assert view.setGeometry.call_args.args[0] == primary_screen.availableGeometry()
        owner.screen.return_value = screen
        overlay.refresh()
        assert view.setGeometry.call_args.args[0] == primary_screen.availableGeometry()
        assert view.setUrl.call_count == 1

        api.windows.return_value = [WindowSnapshot(10, 42, Rect(2070, 60, 1800, 900), 144, True, False, 'Deadlock')]
        overlay.refresh()
        assert view.setGeometry.call_args.args[0] == QRect(2020, 40, 1200, 600)
        assert view.setUrl.call_args.args[0].query() == 'desktop=1'
        overlay.refresh()
        assert view.setUrl.call_count == 2

        api.windows.return_value = [WindowSnapshot(10, 42, Rect(2220, 120, 1500, 750), 144, True, False, 'Deadlock')]
        overlay.refresh()
        assert view.setGeometry.call_args.args[0] == QRect(2120, 80, 1000, 500)
        assert view.setUrl.call_count == 2

        owner.screen.return_value = primary_screen
        api.windows.return_value = []
        overlay.refresh()
        assert view.setGeometry.call_args.args[0] == screen.availableGeometry()
        assert view.setUrl.call_args.args[0].query() == 'desktop=1&preview=1'

        other_screen = SimpleNamespace(availableGeometry=lambda: QRect(-1920, 0, 1920, 1040))
        screens[:] = [primary_screen, other_screen]
        owner.screen.return_value = other_screen
        overlay.refresh()
        assert view.setGeometry.call_args.args[0] == primary_screen.availableGeometry()
        assert view.setUrl.call_count == 3

        closed = QSignalSpy(overlay.closed)
        overlay.eventFilter(overlay.view, QCloseEvent())
        assert closed.count() == 1
    finally:
        overlay.close()
    view.close.assert_called_once()
    assert timer.stop.call_count == 2


def test_explicit_monitor_overrides_the_game_and_is_restored_after_reconnect(monkeypatch):
    def display(name, serial, left):
        return SimpleNamespace(name=lambda: name, serialNumber=lambda: serial,
                               manufacturer=lambda: 'Example', model=lambda: 'Example 1080',
                               geometry=lambda: QRect(left, 0, 1920, 1080),
                               availableGeometry=lambda: QRect(left, 0, 1920, 1040),
                               devicePixelRatio=lambda: 1)

    primary = display('Display1', 'first-monitor', 0)
    chosen = display('Display2', 'second-monitor', 1920)
    screens = [primary, chosen]
    owner = QObject()
    owner.screen = lambda: primary
    view = Mock()
    view.winId.return_value = 31
    monkeypatch.setattr(hud_desktop, 'QWebEngineView', Mock(return_value=view))
    monkeypatch.setattr(hud_desktop, 'HudPage', Mock())
    monkeypatch.setattr(hud_desktop, 'QTimer', Mock())
    monkeypatch.setattr(hud_desktop, 'QGuiApplication', SimpleNamespace(screens=lambda: screens,
                                                                      primaryScreen=lambda: primary))
    api = Mock()
    api.windows.return_value = [WindowSnapshot(20, 42, Rect(100, 50, 1400, 900), 96, True, False, 'Deadlock')]
    api.monitor.return_value = Rect(0, 0, 1920, 1080), 'Display1'

    assert hasattr(hud_desktop, 'screen_id'), 'The monitor chooser needs a stable screen identifier'
    overlay = hud_desktop.DesktopHud('http://127.0.0.1:53557', owner, api=api,
                                     monitor_id=hud_desktop.screen_id(chosen))
    try:
        overlay.start()
        assert view.setGeometry.call_args.args[0] == QRect(1920, 0, 1920, 1040)
        assert view.setUrl.call_args.args[0].query() == 'desktop=1'

        screens.remove(chosen)
        overlay.refresh()
        assert view.setGeometry.call_args.args[0] == QRect(100, 50, 1400, 900)

        # Windows can give the same physical display a new device name after reconnection.
        screens.append(display('Display3', 'second-monitor', -1920))
        overlay.refresh()
        assert view.setGeometry.call_args.args[0] == QRect(-1920, 0, 1920, 1040)

        overlay.set_monitor('')
        assert view.setGeometry.call_args.args[0] == QRect(100, 50, 1400, 900)
        assert view.setUrl.call_count == 1
    finally:
        overlay.close()
