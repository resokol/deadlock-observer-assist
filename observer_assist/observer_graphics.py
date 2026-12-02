"""Global operator shortcuts for existing local broadcast panels."""
import sys
from ctypes import wintypes

from PySide6.QtCore import QAbstractNativeEventFilter, QObject
from PySide6.QtWidgets import QApplication, QMessageBox

from .hotkeys import HotkeyManager
from .hud_desktop import DesktopHud
from .win32 import WindowsApi


PANELS = {
    '/stats/': ('Alt+1', 'Таблица матча'),
    '/hero-stats/': ('Alt+2', 'Статистика героев'),
    '/player-card/': ('Alt+3', 'Карточка выбранного игрока'),
    '/fight-recap/': ('Alt+4', 'Сводка боя'),
    '/purchases/': ('Alt+5', 'История покупок выбранного игрока'),
}


class GraphicsHotkeys(QAbstractNativeEventFilter):
    def __init__(self, hotkeys, action):
        super().__init__()
        self.hotkeys = hotkeys
        self.action = action

    def nativeEventFilter(self, event_type, message):
        if bytes(event_type) in (b'windows_generic_MSG', b'windows_dispatcher_MSG'):
            msg = wintypes.MSG.from_address(int(message))
            if msg.message == 0x0312 and int(msg.wParam) in self.hotkeys.actions:
                self.action(self.hotkeys.actions[int(msg.wParam)])
                return True, 0
        return False, 0


class ObserverGraphics(QObject):
    def __init__(self, owner, start_server, monitor, *, backend=None, overlay_factory=DesktopHud):
        super().__init__(owner)
        self.owner = owner
        self.start_server = start_server
        self.monitor = monitor
        self.overlay_factory = overlay_factory
        self.overlay = None
        self.route = None
        self.hotkeys = HotkeyManager(backend or WindowsApi()) if backend or sys.platform == 'win32' else None
        self.event_filter = None
        self.bindings = {}

    def enable(self):
        if self.hotkeys is None or self.event_filter is not None:
            return self.bindings
        bindings = {path: (key,) for path, (key, _) in PANELS.items()}
        bindings['refresh'] = ('Alt+R', 'Alt+Shift+R', 'Ctrl+Alt+R')
        self.bindings = self.hotkeys.register_available(bindings)
        self.event_filter = GraphicsHotkeys(self.hotkeys, self.handle)
        QApplication.instance().installNativeEventFilter(self.event_filter)
        return self.bindings

    def handle(self, action):
        try:
            if action == 'refresh':
                if self.overlay is not None:
                    self.overlay.view.reload()
                return
            self.toggle(action)
        except (OSError, RuntimeError, ValueError) as error:
            QMessageBox.warning(self.owner, 'Графика наблюдателя', str(error))

    def toggle(self, route):
        if route not in PANELS:
            raise ValueError('Неизвестная графика.')
        previous = self.route
        self.hide()
        if route == previous:
            return
        overlay = self.overlay_factory(
            self.start_server().url, self.owner, monitor_id=self.monitor(),
            route=route + '?observer=1' if route in ('/stats/', '/hero-stats/', '/player-card/') else route,
            preview_when_idle=False, exclude_capture=False,
        )
        try:
            overlay.start()
        except Exception:
            overlay.close()
            raise
        self.overlay = overlay
        self.route = route
        overlay.closed.connect(self.hide)

    def update_monitor(self, monitor_id):
        if self.overlay is not None:
            self.overlay.set_monitor(monitor_id)

    def hide(self):
        overlay, self.overlay = self.overlay, None
        self.route = None
        if overlay is not None:
            overlay.close()

    def stop(self):
        self.hide()
        if self.event_filter is not None:
            QApplication.instance().removeNativeEventFilter(self.event_filter)
            self.event_filter = None
        if self.hotkeys is not None:
            self.hotkeys.unregister()
        self.bindings = {}
