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
    view.isMinimized.return_value = False
    view.winId.return_value = 30
    timer = Mock()
    monkeypatch.setattr(hud_desktop, 'QWebEngineView', Mock(return_value=view))
    monkeypatch.setattr(hud_desktop, 'HudPage', Mock())
    monkeypatch.setattr(hud_desktop, 'QTimer', Mock(return_value=timer))
    api = Mock()
    api.overlay_needs_restore.return_value = False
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
    view.isMinimized.return_value = False
    view.winId.return_value = 31
    monkeypatch.setattr(hud_desktop, 'QWebEngineView', Mock(return_value=view))
    monkeypatch.setattr(hud_desktop, 'HudPage', Mock())
    monkeypatch.setattr(hud_desktop, 'QTimer', Mock())
    monkeypatch.setattr(hud_desktop, 'QGuiApplication', SimpleNamespace(screens=lambda: screens,
                                                                      primaryScreen=lambda: primary))
    api = Mock()
    api.overlay_needs_restore.return_value = False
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


def overlay_fixture(monkeypatch):
    """A real UI controller with fake window manager and WebEngine boundary."""
    owner = QObject()
    screen = SimpleNamespace(name=lambda: 'Display1',
                             geometry=lambda: QRect(0, 0, 1920, 1080),
                             availableGeometry=lambda: QRect(0, 0, 1920, 1040),
                             devicePixelRatio=lambda: 1)
    owner.screen = lambda: screen
    view, page = Mock(), Mock()
    view.winId.return_value = 30
    view.isVisible.return_value = False
    view.isMinimized.return_value = False
    view.show.side_effect = lambda: setattr(view.isVisible, 'return_value', True)
    view.hide.side_effect = lambda: setattr(view.isVisible, 'return_value', False)
    view.page.return_value = page
    monkeypatch.setattr(hud_desktop, 'QWebEngineView', Mock(return_value=view))
    monkeypatch.setattr(hud_desktop, 'HudPage', Mock(return_value=page))
    monkeypatch.setattr(hud_desktop, 'QTimer', Mock())
    monkeypatch.setattr(hud_desktop, 'QGuiApplication', SimpleNamespace(
        screens=lambda: [screen], primaryScreen=lambda: screen))
    api = Mock()
    api.overlay_needs_restore.return_value = False
    game = WindowSnapshot(20, 42, Rect(100, 50, 1400, 900), 96, True, False, 'Deadlock')
    api.windows.return_value = [game]
    api.snapshot.return_value = game
    api.foreground_snapshot.return_value = game
    api.monitor.return_value = Rect(0, 0, 1920, 1080), 'Display1'
    return owner, view, page, api, game


def test_minimize_alt_tab_restore_keeps_live_route_and_reactivates_without_focus(monkeypatch):
    from dataclasses import replace

    owner, view, page, api, game = overlay_fixture(monkeypatch)
    overlay = hud_desktop.DesktopHud('http://127.0.0.1:53557', owner, api=api)
    try:
        overlay.start()
        assert view.setUrl.call_args.args[0].query() == 'desktop=1'
        view.setUrl.reset_mock()
        api.reassert_overlay.reset_mock()

        api.windows.return_value = []
        api.snapshot.return_value = replace(game, minimized=True)
        api.foreground_snapshot.return_value = None
        overlay.refresh()
        view.setUrl.assert_not_called()
        assert not view.isVisible()
        api.reassert_overlay.assert_not_called()

        api.windows.return_value = [game]
        api.snapshot.return_value = game
        api.foreground_snapshot.return_value = game
        overlay.refresh()
        assert view.isVisible()
        api.reassert_overlay.assert_called_once_with(30)
        view.setUrl.assert_not_called()

        # Ordinary Alt+Tab does not make the game disappear from EnumWindows,
        # but Windows can hide or lower the transparent top-level HWND.
        api.reassert_overlay.reset_mock()
        api.foreground_snapshot.return_value = None
        overlay.refresh()
        api.foreground_snapshot.return_value = game
        overlay.refresh()
        api.reassert_overlay.assert_called_once_with(30)
        overlay.refresh()
        api.reassert_overlay.assert_called_once_with(30)
        view.activateWindow.assert_not_called()
        view.setFocus.assert_not_called()
    finally:
        overlay.close()


def test_lost_native_visibility_and_renderer_termination_recover_without_restart(monkeypatch):
    owner, view, page, api, game = overlay_fixture(monkeypatch)
    overlay = hud_desktop.DesktopHud('http://127.0.0.1:53557', owner, api=api)
    try:
        overlay.start()
        api.reassert_overlay.reset_mock()
        view.isVisible.return_value = False
        overlay.refresh()
        assert view.isVisible()
        api.reassert_overlay.assert_called_once_with(30)
        # A Chromium render process can terminate during a GPU/surface change.
        handler = page.renderProcessTerminated.connect.call_args.args[0]
        handler(None, 1)
        overlay.refresh()
        view.reload.assert_called_once()
        overlay.refresh()
        view.reload.assert_called_once()
        view.activateWindow.assert_not_called()
    finally:
        overlay.close()


def test_alt_tab_recovers_page_hidden_after_window_reactivation(monkeypatch):
    owner, view, page, api, game = overlay_fixture(monkeypatch)
    page.lifecycleState.return_value = hud_desktop.QWebEnginePage.LifecycleState.Active
    page.isVisible.return_value = True
    overlay = hud_desktop.DesktopHud('http://127.0.0.1:53557', owner, api=api)
    try:
        overlay.start()
        api.foreground_snapshot.return_value = None
        overlay.refresh()
        api.foreground_snapshot.return_value = game
        overlay.refresh()

        # A late WebEngine visibility change can leave the HWND on top with
        # no painted content, after the focus transition has been handled.
        page.lifecycleState.return_value = hud_desktop.QWebEnginePage.LifecycleState.Frozen
        page.isVisible.return_value = False
        view.update.reset_mock()
        view.setUrl.reset_mock()
        overlay.refresh()
        page.setLifecycleState.assert_called_once_with(hud_desktop.QWebEnginePage.LifecycleState.Active)
        page.setVisible.assert_called_once_with(True)
        view.update.assert_called_once()
        view.setUrl.assert_not_called()
        view.reload.assert_not_called()
        view.activateWindow.assert_not_called()
    finally:
        overlay.close()


def test_render_failure_retry_waits_while_minimized_and_restores_new_handle(monkeypatch):
    from dataclasses import replace

    owner, view, page, api, game = overlay_fixture(monkeypatch)
    now = [100.0]
    monkeypatch.setattr(hud_desktop, 'monotonic', lambda: now[0])
    overlay = hud_desktop.DesktopHud('http://127.0.0.1:53557', owner, api=api)
    try:
        overlay.start()
        handler = view.loadFinished.connect.call_args.args[0]
        handler(False)
        overlay.refresh()
        view.reload.assert_not_called()
        api.windows.return_value = []
        api.snapshot.return_value = replace(game, minimized=True)
        now[0] += 2
        overlay.refresh()
        view.reload.assert_not_called()
        view.winId.return_value = 31
        api.windows.return_value = [game]
        api.snapshot.return_value = game
        overlay.refresh()
        view.reload.assert_called_once()
        api.exclude_overlay.assert_called_with(31)
        termination_handler = page.renderProcessTerminated.connect.call_args.args[0]
        termination_handler(None, 1)
        overlay.refresh()
        view.reload.assert_called_once()
        now[0] += 1.1
        overlay.refresh()
        assert view.reload.call_count == 2
    finally:
        overlay.close()


def test_win32_reassert_overlay_never_activates_or_moves_window():
    from observer_assist.win32 import WindowsApi

    api = WindowsApi.__new__(WindowsApi)
    api.u = Mock()
    api.u.SetWindowPos.return_value = True
    assert api.reassert_overlay(30)
    hwnd, insert_after, x, y, width, height, flags = api.u.SetWindowPos.call_args.args
    assert hwnd == 30
    assert insert_after.value == hud_desktop.sys.maxsize * 2 + 1  # HWND_TOPMOST (-1)
    assert (x, y, width, height) == (0, 0, 0, 0)
    assert flags == 0x0053  # NOACTIVATE | NOSIZE | NOMOVE | SHOWWINDOW
    api.u.SetForegroundWindow.assert_not_called()


def test_native_z_order_recovers_when_focus_switch_is_missed(monkeypatch):
    owner, view, page, api, game = overlay_fixture(monkeypatch)
    overlay = hud_desktop.DesktopHud('http://127.0.0.1:53557', owner, api=api)
    try:
        overlay.start()
        api.reassert_overlay.reset_mock()
        api.overlay_needs_restore.return_value = True
        overlay.refresh()
        api.reassert_overlay.assert_called_once_with(30)
        api.overlay_needs_restore.return_value = False
        overlay.refresh()
        api.reassert_overlay.assert_called_once_with(30)
        view.reload.assert_not_called()
    finally:
        overlay.close()


def test_persistent_native_z_order_fault_does_not_raise_every_timer_tick(monkeypatch):
    owner, view, page, api, game = overlay_fixture(monkeypatch)
    now = [100.0]
    monkeypatch.setattr(hud_desktop, 'monotonic', lambda: now[0])
    overlay = hud_desktop.DesktopHud('http://127.0.0.1:53557', owner, api=api)
    try:
        overlay.start()
        api.reassert_overlay.reset_mock()
        api.overlay_needs_restore.return_value = True
        overlay.refresh()
        api.reassert_overlay.assert_called_once()
        now[0] += .35
        overlay.refresh()
        api.reassert_overlay.assert_called_once()
        now[0] += 1.3
        overlay.refresh()
        assert api.reassert_overlay.call_count == 2
        view.reload.assert_not_called()
    finally:
        overlay.close()


def test_prepared_graphical_layer_keeps_above_base_without_reloading(monkeypatch):
    owner, view, page, api, game = overlay_fixture(monkeypatch)
    now = [100.]
    monkeypatch.setattr(hud_desktop, 'monotonic', lambda: now[0])
    overlay = hud_desktop.DesktopHud('http://127.0.0.1:53557', owner, api=api,
                                     route='/hud/graphics/', preview_when_idle=False)
    try:
        overlay.start()
        overlay.set_stack_above(lambda: 40)
        api.reassert_overlay.reset_mock()
        api.overlay_needs_restore.side_effect = lambda hwnd, other: other == 40
        overlay.refresh()
        api.reassert_overlay.assert_called_once_with(30)
        now[0] += .35
        overlay.refresh()
        api.reassert_overlay.assert_called_once_with(30)
        api.overlay_needs_restore.side_effect = lambda *_: False
        now[0] += .35
        overlay.refresh()
        api.reassert_overlay.assert_called_once_with(30)
        view.reload.assert_not_called()
        view.activateWindow.assert_not_called()
    finally:
        overlay.close()


def test_desktop_display_capture_survives_focus_change_and_recreated_window(monkeypatch):
    owner, view, _, api, game = overlay_fixture(monkeypatch)
    overlay = hud_desktop.DesktopHud('http://127.0.0.1:53557', owner, api=api, exclude_capture=False)
    try:
        overlay.start()
        api.foreground_snapshot.return_value = None
        overlay.refresh()
        api.foreground_snapshot.return_value = game
        view.winId.return_value = 31
        overlay.refresh()
        overlay.reassert_layer()
        api.reassert_overlay.assert_called_with(31)
        api.exclude_overlay.assert_not_called()
        api.overlay_is_excluded.assert_not_called()
        view.activateWindow.assert_not_called()
        assert view.setUrl.call_count == 1
    finally:
        overlay.close()
