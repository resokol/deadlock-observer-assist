"""Show the active web HUD over Deadlock or on the desktop."""

import json
import sys
from time import monotonic

from PySide6.QtCore import QSize, QEvent, QObject, QRect, QTimer, Qt, QUrl, QUrlQuery, Signal
from PySide6.QtGui import QColor, QGuiApplication
from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QVBoxLayout

from .capture import WindowSnapshot, physical_to_logical
from .win32 import WindowsApi


FLAGS = (Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint |
         Qt.WindowType.Tool | Qt.WindowType.WindowTransparentForInput |
         Qt.WindowType.WindowDoesNotAcceptFocus)


def _screen_identity(screen):
    return (screen.name().strip(), screen.manufacturer().strip(),
            screen.model().strip(), screen.serialNumber().strip())


def screen_id(screen):
    return json.dumps(_screen_identity(screen), ensure_ascii=False, separators=(',', ':'))


def screen_by_id(screens, monitor_id):
    for screen in screens:
        if screen_id(screen) == monitor_id:
            return screen
    # Windows may assign a new device name when a physical display reconnects.
    try:
        _, manufacturer, model, serial = json.loads(monitor_id)
    except (ValueError, TypeError):
        return None
    if not serial:
        return None
    matches = [screen for screen in screens if _screen_identity(screen)[1:] == (manufacturer, model, serial)]
    return matches[0] if len(matches) == 1 else None


def screen_for_monitor(screens, monitor, device_name):
    for screen in screens:
        # Windows keeps the monitor origin in physical coordinates in Qt's virtual desktop.
        origin = screen.geometry().topLeft()
        if (origin.x(), origin.y()) == (monitor.left, monitor.top):
            return screen
    return next((screen for screen in screens if screen.name().casefold() == device_name.casefold()), None)


class HudPage(QWebEnginePage):
    def __init__(self, origin, parent, *, pov_navigation=None, operator_preview=False):
        if operator_preview:
            app = QGuiApplication.instance()
            profile = getattr(app, '_hud_preview_profile', None)
            if profile is None:
                # The editor and monitor have their own connection pool.
                # Keep the off-the-record profile alive beyond their pages.
                profile = QWebEngineProfile(app)
                app._hud_preview_profile = profile
            super().__init__(profile, parent)
        else:
            super().__init__(parent)
        self.origin = QUrl(origin)
        self.pov_navigation = pov_navigation
        self.setBackgroundColor(QColor(Qt.GlobalColor.transparent))

    def acceptNavigationRequest(self, url, navigation_type, is_main_frame):
        if not is_main_frame and url == QUrl('about:srcdoc'):
            return True
        if not is_main_frame and self.pov_navigation and self.pov_navigation(url):
            return True
        return (url == QUrl('about:blank') or
                (url.scheme(), url.host(), url.port()) ==
                (self.origin.scheme(), self.origin.host(), self.origin.port()))


def _restore_web_surface(view, page, *, repaint=False):
    # WebEngine can change visibility after Qt has already restored the HWND.
    # Bring back the existing page and its live connection without navigating.
    inactive = page.lifecycleState() != QWebEnginePage.LifecycleState.Active
    hidden = not page.isVisible()
    if inactive:
        page.setLifecycleState(QWebEnginePage.LifecycleState.Active)
    if hidden:
        page.setVisible(True)
    if repaint or inactive or hidden:
        view.update()


class HudMonitor(QWebEngineView):
    """A bounded viewport; the HTML frame performs aspect fitting.

    Never change widget geometry inside resizeEvent. QtWebEngine can commit
    the earlier 30px viewport while the enclosing Qt widget grows.
    """
    def __init__(self,parent=None):
        from PySide6.QtWidgets import QSizePolicy
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Preferred)
        self.setMinimumHeight(220)
        self.setMaximumHeight(425)
        self.setZoomFactor(1.0)

    def sizeHint(self):
        return QSize(640,360)

    def minimumSizeHint(self):
        return QSize(260,220)


class TelemetryInspector(QDialog):
    """Normal interactive window. Never use the input-transparent game overlay."""
    def __init__(self, server_url, route, owner):
        super().__init__(owner)
        self.setWindowTitle('Живая телеметрия')
        self.setModal(False)
        self.resize(1120, 730)
        self.setMinimumSize(450, 320)
        self._url = ''
        layout = QVBoxLayout(self)
        self.view = QWebEngineView(self)
        page = HudPage(server_url, self.view)
        page.setBackgroundColor(QColor('#151b20'))
        self.view.setPage(page)
        layout.addWidget(self.view, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, self)
        buttons.button(QDialogButtonBox.StandardButton.Close).setText('Закрыть')
        buttons.rejected.connect(self.close)
        layout.addWidget(buttons)
        self.load_url(server_url, route)

    def load_url(self, server_url, route):
        url = server_url + route
        if url != self._url:
            self._url = url
            self.view.setUrl(QUrl(url))


OBS_CAPTURE_TITLE = 'Deadlock HUD — OBS Capture'
OBS_CAPTURE_SIZES = ((1280, 720), (1920, 1080))


class ObsCaptureWindow(QObject):
    """A normal OBS-selectable window, independent of the game overlay."""

    closed = Signal()

    def __init__(self, server_url, owner, *, size=OBS_CAPTURE_SIZES[0], preview=False, live_available=None, api=None):
        super().__init__(owner)
        self._closing = False
        self._shown = False
        self._last_stack_repair = float("-inf")
        self.api = api
        if self.api is None and sys.platform == 'win32':
            self.api = WindowsApi()
        # An independent OBS-selectable surface must never intercept the
        # operator's mouse or take focus from Deadlock. Keep a normal Window
        # (not a Tool or capture-excluded window) and its stable title/HWND.
        self.view = QWebEngineView()
        self.view.setWindowFlags(Qt.WindowType.Window | Qt.WindowType.FramelessWindowHint |
                                 Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.WindowTransparentForInput | Qt.WindowType.WindowDoesNotAcceptFocus)
        self.view.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.view.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.view.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        # Create a translucent native surface before the HWND is realized.
        # Modern OBS Windows Graphics Capture composites its alpha channel.
        self.view.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.view.setWindowTitle(OBS_CAPTURE_TITLE)
        self.view.titleChanged.connect(self._keep_title)
        self.page = HudPage(server_url, self.view)
        self.view.setPage(self.page)
        self.page.setBackgroundColor(QColor(Qt.GlobalColor.transparent))
        self.set_size(size)
        self.view.installEventFilter(self)
        self._retry = QTimer(self, interval=2000, singleShot=True)
        self._retry.timeout.connect(self._reload)
        self.page.renderProcessTerminated.connect(self._renderer_terminated)
        self.view.loadFinished.connect(self._load_finished)
        self.server_url = server_url.rstrip('/')
        self._live_available = live_available
        self._live_seen = False
        self._preview = None
        self._forced_preview = bool(preview)
        self._source_timer = None
        if live_available is not None:
            self._source_timer = QTimer(self, interval=350)
            self._source_timer.timeout.connect(self._refresh_source)
            self._source_timer.start()
        self._refresh_source()

    def set_source(self, preview=False):
        self._forced_preview = bool(preview)
        self._refresh_source()

    def _refresh_source(self):
        if self._closing:
            return
        foreground = self.api.foreground_snapshot() if self.api is not None else None
        game_active = isinstance(foreground, WindowSnapshot) and foreground.title.casefold() == 'deadlock'
        if self._live_available is not None and not self._live_seen:
            # A real game can become active before its first native packet.
            # Never paint demonstration players over its HUD.
            self._live_seen = bool(self._live_available() or game_active)
        # A topmost game can promote itself above another topmost window on
        # focus. Repair only a measured z-order loss, never activate the HUD.
        if self._shown and game_active and not self.view.isMinimized():
            show = not self.view.isVisible()
            if show:
                self.view.show()
            handle = int(self.view.winId())
            now = monotonic()
            if (self.api.overlay_needs_restore(handle, foreground.hwnd) and
                    now - self._last_stack_repair >= 1.0):
                self.api.reassert_overlay(handle)
                self._last_stack_repair = now
            _restore_web_surface(self.view, self.page, repaint=show)
        # Open the live/waiting route when the native match or game arrives.
        # Once live, a transient disconnect must not put test data on air.
        preview = self._forced_preview or (self._live_available is not None and not self._live_seen)
        if preview != self._preview:
            self._preview = preview
            self.view.setUrl(QUrl(self.server_url + '/hud/' + ('?preview=1' if preview else '')))

    def _keep_title(self, *_):
        if not self._closing:
            self.view.setWindowTitle(OBS_CAPTURE_TITLE)

    def show(self):
        if not self._closing:
            # Obtain the independent taskbar entry before showing the
            # native window, then present it once without activation.
            if self.api is not None:
                self.api.present_capture_window(int(self.view.winId()))
            self.view.show()
            self._shown = True
            if self.api is not None:
                self.api.present_capture_window(int(self.view.winId()), show=True)

    def set_size(self, size):
        if size not in OBS_CAPTURE_SIZES:
            raise ValueError('Invalid OBS capture size')
        self.view.resize(*size)

    def _renderer_terminated(self, *_):
        if not self._closing:
            self._retry.start()

    def _load_finished(self, ok):
        if not self._closing:
            if ok:
                self._retry.stop()
            else:
                self._retry.start()

    def _reload(self):
        if not self._closing:
            self.view.reload()

    def close(self):
        self._dispose()

    def _dispose(self, *, view_already_closing=False):
        if self._closing:
            return
        self._closing = True
        self._retry.stop()
        if self._source_timer is not None:
            self._source_timer.stop()
        self.view.removeEventFilter(self)
        self.view.stop()
        if not view_already_closing:
            self.view.close()
        self.view.deleteLater()
        self.closed.emit()
        self.deleteLater()

    def eventFilter(self, watched, event):
        if watched is self.view and event.type() == QEvent.Type.Close:
            self._dispose(view_already_closing=True)
        return False


class DesktopHud(QObject):
    closed = Signal()

    def __init__(self, server_url, owner, api=None, *, pov_navigation=None, monitor_id='', route='/hud/', preview_when_idle=True, exclude_capture=True, live_available=None):
        super().__init__(owner)
        self.owner = owner
        self.url = server_url + route
        self._active_hud_route = QUrl(route).path() == '/hud/'
        self.preview_when_idle = preview_when_idle
        self._live_available = live_available
        self._live_seen = False
        self.exclude_capture = exclude_capture
        self.api = api
        if self.api is None and sys.platform == 'win32':
            self.api = WindowsApi()
        self._monitor_id = monitor_id
        self._screen = None
        self._preview = None
        self._geometry = None
        self._closing = False
        self._started = False
        self._last_game = None
        self._game_foreground = False
        self._native_id = None
        self._stack_above = lambda: None
        self._last_stack_repair = float('-inf')
        self._reassert_pending = False
        self._last_native_fault_repair = float('-inf')
        self._next_reassert_retry = 0.0
        self._reload_pending = False
        self._retry_at = 0.0
        self._last_reload = float("-inf")

        self.view = QWebEngineView()
        self.view.setWindowTitle('Deadlock HUD Overlay')
        self.view.setWindowFlags(FLAGS)
        self.view.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.view.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.view.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.view.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.page = HudPage(server_url, self.view, pov_navigation=pov_navigation)
        self.view.setPage(self.page)
        self.page.renderProcessTerminated.connect(self._renderer_terminated)
        self.view.loadFinished.connect(self._load_finished)
        self.view.installEventFilter(self)
        self._timer = QTimer(self, interval=350)
        self._timer.timeout.connect(self.refresh)

    def start(self):
        self._started = True
        self.refresh()
        self._timer.start()

    def _renderer_terminated(self, *_):
        if not self._closing:
            self._reload_pending = True
            self._retry_at = max(monotonic(), self._last_reload + 1.0)

    def _load_finished(self, ok):
        if not self._closing:
            self._reload_pending = not ok
            self._retry_at = monotonic() + 1.0 if not ok else 0.0

    def _ensure_visible(self, reactivate=False):
        # Qt can hide/minimize a transparent tool window during native window
        # surface changes. Restore it without activating it or the game.
        minimized = self.view.isMinimized()
        if minimized:
            self.view.setWindowState(self.view.windowState() & ~Qt.WindowState.WindowMinimized)
        if not self.view.isVisible() or minimized or self._native_id is None:
            self.view.show()
            reactivate = True
        hwnd = int(self.view.winId())
        changed_handle = hwnd != self._native_id
        if changed_handle:
            self._native_id = hwnd
        retry_native = self._reassert_pending and monotonic() >= self._next_reassert_retry
        if self.api is not None and (reactivate or changed_handle or retry_native):
            self._reassert_pending = not self.api.reassert_overlay(hwnd)
            self._next_reassert_retry = monotonic() + 1.5
            if self.exclude_capture and (changed_handle or not self.api.overlay_is_excluded(hwnd)):
                self.api.exclude_overlay(hwnd)
        _restore_web_surface(self.view, self.page, repaint=reactivate or changed_handle)
        if self._reload_pending and monotonic() >= self._retry_at:
            # Retry only after show (not continuously while minimized); a
            # failing load schedules its next bounded retry via loadFinished.
            self._reload_pending = False
            self._last_reload = monotonic()
            self.view.reload()

    def set_stack_above(self, native_id):
        """Optional higher graphics layer: check real z-order, not every tick."""
        self._stack_above = native_id

    def reassert_layer(self):
        if self._started and not self._closing and self.view.isVisible():
            self._ensure_visible(True)

    def set_monitor(self, monitor_id):
        if monitor_id != self._monitor_id:
            self._monitor_id = monitor_id
            if self._timer.isActive():
                self.refresh()

    def close(self):
        if self._closing:
            return
        self._closing = True
        self._timer.stop()
        self.view.removeEventFilter(self)
        self.view.stop()
        self.view.close()
        self.view.deleteLater()
        self.deleteLater()

    def eventFilter(self, watched, event):
        if watched is self.view and event.type() == QEvent.Type.Close and not self._closing:
            self._timer.stop()
            self.closed.emit()
        return False

    def _game_window(self):
        if self.api is None:
            return None
        game = next((window for window in self.api.windows() if window.title.casefold() == 'deadlock'), None)
        if game is None and self._last_game is not None:
            # windows() deliberately excludes minimized and hidden windows.
            # Retain the previously observed HWND only if it is still the
            # same process and game; a closed/reused HWND means real idle.
            candidate = self.api.snapshot(self._last_game.hwnd)
            if (isinstance(candidate, WindowSnapshot) and candidate.pid == self._last_game.pid
                    and candidate.title.casefold() == 'deadlock'):
                game = candidate
        self._last_game = game
        return game

    def refresh(self):
        if self._closing:
            return
        game = self._game_window()
        # A minimization is not a match close. Preserve the live navigation,
        # screen and geometry, and don't draw the demo HUD over other apps.
        if game is not None and (game.minimized or not game.visible):
            self._game_foreground = False
            if self.view.isVisible():
                self.view.hide()
            return
        foreground = self.api.foreground_snapshot() if game is not None and self.api is not None else None
        game_foreground = game is not None and isinstance(foreground, WindowSnapshot) and foreground.hwnd == game.hwnd
        reactivate = game_foreground and not self._game_foreground
        # A rapid focus switch can happen between timer ticks. Recover actual
        # HWND visibility/z-order even if Qt's isVisible and focus are unchanged.
        if (game_foreground and self._native_id is not None
                and self.api.overlay_needs_restore(self._native_id, game.hwnd)):
            now = monotonic()
            # Some native fullscreen surfaces repeatedly reorder themselves.
            # Restore once promptly, then bound retries to avoid flashing the
            # transparent compositor surface on every 350 ms poll.
            if reactivate or now - self._last_native_fault_repair >= 1.5:
                self._last_native_fault_repair = now
                reactivate = True
        self._game_foreground = game_foreground
        screens = QGuiApplication.screens()
        preview = game is None and self.preview_when_idle
        if self.preview_when_idle and self._live_available is not None:
            if self._live_available():
                self._live_seen = True
            elif game is None:
                self._live_seen = False
            preview = not self._live_seen
        selected = None
        if self._monitor_id:
            selected = screen_by_id(screens, self._monitor_id) or QGuiApplication.primaryScreen()
        geometry = None
        if game is not None:
            # Win32 reports physical pixels. Qt expects monitor-relative logical coordinates.
            try:
                monitor, name = self.api.monitor(game.hwnd)
            except RuntimeError:
                pass
            else:
                screen = screen_for_monitor(screens, monitor, name)
                if screen is not None:
                    self._screen = screen
                    if not self._monitor_id or screen == selected:
                        origin = screen.geometry().topLeft()
                        geometry = QRect(*physical_to_logical(game.rect, monitor, (origin.x(), origin.y()),
                                                               screen.devicePixelRatio()))
        if geometry is None:
            if not self._monitor_id:
                if self._screen is None:
                    self._screen = self.owner.screen()
                if self._screen not in screens:
                    self._screen = QGuiApplication.primaryScreen()
                selected = self._screen
            if selected is not None:
                geometry = selected.availableGeometry()
        if geometry is not None and self._geometry != geometry:
            self.view.setGeometry(geometry)
            self._geometry = geometry
            reactivate = True
        if preview != self._preview:
            url = QUrl(self.url)
            query = QUrlQuery(url)
            if self._active_hud_route:
                query.addQueryItem('desktop', '1')
            if preview:
                query.addQueryItem('preview', '1')
            url.setQuery(query)
            self._reload_pending = False
            self.view.setUrl(url)
            self._preview = preview
            reactivate = True
        if self._started:
            lower = self._stack_above()
            if self.api is not None and self._native_id and lower and self.api.overlay_needs_restore(self._native_id, lower):
                now = monotonic()
                if now - self._last_stack_repair >= 0.5:
                    self._last_stack_repair = now
                    reactivate = True
            self._ensure_visible(reactivate)
