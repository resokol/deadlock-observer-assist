"""Global operator shortcuts for existing local broadcast panels."""
import sys
from ctypes import wintypes
from contextlib import contextmanager
from time import monotonic

from PySide6.QtCore import QAbstractNativeEventFilter, QObject
from PySide6.QtWidgets import QApplication, QMessageBox

from .native_hud_config import DEFAULT_HUD_KEY, INGAME_HUD_KEYS
from .observer_fade import observer_fade_ms
from .hotkeys import HotkeyManager, parse_hotkey
from .hud_desktop import DesktopHud
from .win32 import WindowsApi
from .tournament_analytics import CAROUSEL_DEFAULT_SECONDS, valid_carousel_seconds


PANELS = {
    '/stats/': ('Alt+1', 'Таблица матча'),
    '/hero-stats/': ('Alt+2', 'Статистика турнира'),
    '/player-card/': ('Alt+3', 'Карточка выбранного игрока'),
    '/fight-recap/': ('Alt+4', 'Сводка боя'),
    '/purchases/': ('Alt+5', 'Показать / скрыть покупки в HUD'),
    '/overview/': ('Alt+6', 'Обзор команд'),
    '/tournament-analytics/': ('Alt+7', 'Мегасводка турнира'),
}


DEFAULT_BINDINGS = {**{path: key for path, (key, _) in PANELS.items()}, 'refresh': 'Alt+R'}
REFRESH_FALLBACKS = ('Alt+Shift+R', 'Ctrl+Alt+R')
ANALYTICS_ROUTE = '/tournament-analytics/'

def analytics_mode(settings):
    return 'carousel' if settings is not None and settings.value('tournamentAnalyticsMode', 'summary', type=str) == 'carousel' else 'summary'

def analytics_interval(settings):
    try:
        value = settings.value('tournamentCarouselSeconds', CAROUSEL_DEFAULT_SECONDS, type=int) if settings is not None else CAROUSEL_DEFAULT_SECONDS
    except (ValueError, TypeError):
        return CAROUSEL_DEFAULT_SECONDS
    return value if valid_carousel_seconds(value) else CAROUSEL_DEFAULT_SECONDS


def analytics_url(route, settings):
    if route.startswith(ANALYTICS_ROUTE) or ('://' in route and ANALYTICS_ROUTE in route):
        if analytics_mode(settings) == 'carousel':
            return route + ('&' if '?' in route else '?') + 'mode=carousel'
    return route


def canonical_hotkey(value):
    modifiers, key = parse_hotkey(value)
    parts = [name for mask, name in ((2, 'Ctrl'), (1, 'Alt'), (4, 'Shift'), (8, 'Win')) if modifiers & mask]
    parts.append('F' + str(key - 0x70 + 1) if 0x70 <= key <= 0x87 else chr(key))
    return '+'.join(parts)


def binding_setting(action):
    return 'observerGraphicsBindings/' + action.strip('/')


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
    def __init__(self, owner, start_server, monitor, *, backend=None, overlay_factory=DesktopHud, settings=None):
        super().__init__(owner)
        self.owner = owner
        self.start_server = start_server
        self.monitor = monitor
        self.overlay_factory = overlay_factory
        self.overlay = None
        self._prepared = None
        self._bridge = None
        self.route = None
        self.hotkeys = HotkeyManager(backend or WindowsApi()) if backend or sys.platform == 'win32' else None
        self.event_filter = None
        self.bindings = {}
        self.settings = settings
        self._fade_out_until = 0.0
        self.configured_bindings = dict(DEFAULT_BINDINGS)
        if settings is not None:
            try:
                configured = {action: canonical_hotkey(settings.value(binding_setting(action), key, type=str))
                              for action, key in DEFAULT_BINDINGS.items()}
                # On upgrade, Alt+7 may already be a user's existing shortcut.
                # Assign only the new action an unused fallback rather than resetting all keys.
                other = {key for action, key in configured.items() if action != ANALYTICS_ROUTE}
                if not settings.contains(binding_setting(ANALYTICS_ROUTE)) and configured[ANALYTICS_ROUTE] in other:
                    configured[ANALYTICS_ROUTE] = next(key for key in ('Alt+Shift+7', 'Ctrl+Alt+7', 'Ctrl+Shift+7', 'Alt+F7', 'Ctrl+F7', 'Alt+F8', 'Ctrl+F8', 'Alt+F9') if key not in other)
                if len(set(configured.values())) == len(configured):
                    self.configured_bindings = configured
            except ValueError:
                pass

    def _alternatives(self, configured):
        alternatives = {action: (key,) for action, key in configured.items()}
        if configured['refresh'] == DEFAULT_BINDINGS['refresh']:
            used = set(configured.values())
            alternatives['refresh'] += tuple(key for key in REFRESH_FALLBACKS if key not in used)
        return alternatives

    def _register(self, configured):
        self.bindings = self.hotkeys.register_available(self._alternatives(configured))
        return self.bindings

    @property
    def ingame_hud_key(self):
        # A plain keypad key must reach Deadlock. Never register it as a
        # Windows hotkey or reserve a number while another app has focus.
        key = self.settings.value(binding_setting('ingameHud'), DEFAULT_HUD_KEY, type=str) if self.settings is not None else DEFAULT_HUD_KEY
        return key if key in INGAME_HUD_KEYS else DEFAULT_HUD_KEY

    def set_binding(self, action, value):
        if action == 'ingameHud':
            if value not in INGAME_HUD_KEYS:
                raise ValueError('Некорректная клавиша игрового HUD.')
            if self.settings is not None:
                self.settings.setValue(binding_setting(action), value)
                self.settings.sync()
            return self.bindings
        if action not in DEFAULT_BINDINGS:
            raise ValueError('Неизвестное действие.')
        key = canonical_hotkey(value)
        previous = self.configured_bindings
        if any(other != action and assigned == key for other, assigned in previous.items()):
            raise ValueError('Это сочетание назначено другой графике.')
        proposed = {**previous, action: key}
        if self.event_filter is not None:
            try:
                active = self._register(proposed)
                if action not in active or (key != DEFAULT_BINDINGS['refresh'] and active[action] != key):
                    raise ValueError('Сочетание занято. Выберите другое.')
            except (ValueError, OSError, RuntimeError):
                self._register(previous)
                raise
        self.configured_bindings = proposed
        if self.settings is not None:
            self.settings.setValue(binding_setting(action), key)
            self.settings.sync()
        return self.bindings

    def reset_bindings(self):
        proposed = dict(DEFAULT_BINDINGS)
        if self.event_filter is not None:
            try:
                self._register(proposed)
            except (ValueError, OSError, RuntimeError):
                self._register(self.configured_bindings)
                raise
        self.configured_bindings = proposed
        if self.settings is not None:
            self.settings.remove('observerGraphicsBindings')
            self.settings.sync()
        return self.bindings

    @contextmanager
    def capture_keys(self):
        enabled = self.event_filter is not None
        if enabled:
            self.hotkeys.unregister()
        try:
            yield
        finally:
            if enabled:
                self._register(self.configured_bindings)

    def enable(self):
        if self.hotkeys is None or self.event_filter is not None:
            return self.bindings
        self._register(self.configured_bindings)
        self.event_filter = GraphicsHotkeys(self.hotkeys, self.handle)
        QApplication.instance().installNativeEventFilter(self.event_filter)
        bridge = getattr(self.owner, '_telemetry', None)
        if bridge is not None:
            try:
                self.prepare(bridge)
            except (OSError, ValueError, RuntimeError):
                # A failed background preparation cannot disable hotkeys;
                # an operator toggle will retry and surface the error.
                pass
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

    def prepare(self, bridge):
        """Load a single transparent host once, not a cold page per keypress."""
        if self._prepared is not None and self._bridge is bridge:
            return self._prepared
        if self._prepared is not None:
            previous, self._prepared = self._prepared, None
            if self._bridge is not None:
                self._bridge.set_observer_graphic(None)
            previous.close()
        self._bridge = bridge
        overlay = self.overlay_factory(
            bridge.url, self.owner, monitor_id=self.monitor(),
            route='/hud/graphics/', preview_when_idle=False, exclude_capture=False,
        )
        try:
            overlay.start()
        except Exception:
            overlay.close()
            self._bridge = None
            raise
        self._prepared = overlay
        overlay.set_stack_above(lambda: getattr(getattr(self.owner, '_desktop_hud', None),
                                               '_native_id', None) if (self.route or monotonic() < self._fade_out_until) else None)
        overlay.closed.connect(lambda: self._prepared_closed(overlay))
        return overlay

    def _prepared_closed(self, overlay):
        if overlay is not self._prepared:
            return
        prepared, self._prepared = self._prepared, None
        if self._bridge is not None:
            self._bridge.set_observer_graphic(None)
        self.overlay = None
        self.route = None
        if prepared is not None:
            prepared.close()

    def toggle(self, route):
        if route not in PANELS:
            raise ValueError('Неизвестная графика.')
        if route == '/purchases/':
            self.start_server().toggle_purchase_history()
            return
        if route == self.route:
            self.hide()
            return
        bridge = self.start_server()
        self.overlay = self.prepare(bridge)
        self.route = route
        bridge.set_observer_graphic(route, analytics_mode(self.settings))
        self.raise_above_base()

    def raise_above_base(self):
        if self.overlay is not None:
            self.overlay.reassert_layer()
        elif self._prepared is not None and monotonic() < self._fade_out_until:
            self._prepared.reassert_layer()

    def set_analytics_mode(self):
        if self.route == ANALYTICS_ROUTE and self._bridge is not None:
            self._bridge.set_observer_graphic(self.route, analytics_mode(self.settings))

    def update_monitor(self, monitor_id):
        if self._prepared is not None:
            self._prepared.set_monitor(monitor_id)

    def hide(self):
        if self.route:
            # Keep native graphics stacked above the base during the outgoing
            # transition, including one multiplexed SSE delivery interval.
            self._fade_out_until = monotonic() + observer_fade_ms(self.settings) / 1000 + 0.3
        self.overlay = None
        self.route = None
        if self._bridge is not None:
            self._bridge.set_observer_graphic(None)

    def stop(self):
        self.hide()
        prepared, self._prepared = self._prepared, None
        self._bridge = None
        if prepared is not None:
            prepared.close()
        if self.event_filter is not None:
            QApplication.instance().removeNativeEventFilter(self.event_filter)
            self.event_filter = None
        if self.hotkeys is not None:
            self.hotkeys.unregister()
        self.bindings = {}
