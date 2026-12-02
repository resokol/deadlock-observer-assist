"""Constellation controls embedded in the native Deadlock HUD Manager window."""

import json
import os
import re
from collections import deque
from functools import wraps
from urllib.parse import urlsplit

from PySide6.QtCore import QByteArray, QSignalBlocker, QTimer, Qt, QUrl
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkProxy, QNetworkRequest
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QGridLayout, QGroupBox, QHBoxLayout,
    QLabel, QMessageBox, QPushButton, QVBoxLayout,
)


SLOTS = ('Таблица матча', 'Статистика героев', 'Карточка игрока', 'Итоги боя')
ERROR_TEXT = re.compile(r'^(?:ошибка\b|не удалось\b|error\s*:)', re.IGNORECASE)


def _endpoint(origin, token):
    parts = urlsplit(origin)
    if (parts.scheme != 'http' or parts.hostname != '127.0.0.1' or not parts.port
            or parts.username is not None or parts.password is not None
            or parts.path not in ('', '/') or parts.query or parts.fragment or not token):
        raise ValueError('Откройте Deadlock HUD Manager через Esports Tools Constellation.')
    return origin.rstrip('/') + '/command'


class GraphicsControls(QGroupBox):
    def __init__(self, manager):
        super().__init__('Графика наблюдателя', manager.hud_library)
        self.manager = manager
        self.setObjectName('constellationGraphics')
        self.ready = False
        self.last_error = None
        self.error_box = None
        self.error_queue = deque()
        self.native_errors = {}
        self.close_sequence = 0
        self.raise_sequence = 0
        self.refresh_sequence = 0
        self.queue = deque()
        self.pending = None
        self.desired = manager.settings.value('constellation/hotkeys', True, type=bool)
        self.last_display = str(manager.settings.value('constellation/display', 'primary'))
        self.token = os.environ.get('CONSTELLATION_HUD_TOKEN', '')
        try:
            self.endpoint = _endpoint(os.environ.get('CONSTELLATION_HUD_BRIDGE', ''), self.token)
        except ValueError:
            self.endpoint = None

        layout = QVBoxLayout(self)
        self.enabled = QCheckBox('Глобальные клавиши графики')
        self.enabled.toggled.connect(self.change_enabled)
        layout.addWidget(self.enabled)
        display_row = QHBoxLayout()
        label = QLabel('Экран графики')
        self.monitor = QComboBox()
        label.setBuddy(self.monitor)
        self.monitor.addItem('Основной экран', 'primary')
        self.monitor.currentIndexChanged.connect(self.change_monitor)
        display_row.addWidget(label)
        display_row.addWidget(self.monitor, 1)
        layout.addLayout(display_row)
        grid = QGridLayout()
        self.slots = []
        for slot, title in enumerate(SLOTS, 1):
            button = QPushButton(f'{title}  ·  Alt+{slot}')
            button.setCheckable(True)
            button.clicked.connect(lambda checked=False, n=slot: self.command('toggle', n))
            grid.addWidget(button, (slot-1)//2, (slot-1)%2)
            self.slots.append(button)
        self.refresh = QPushButton('Обновить HUD  ·  Alt+R')
        self.refresh.clicked.connect(lambda: self.command('refresh'))
        self.branding = QPushButton('Команды и логотипы…')
        self.branding.clicked.connect(lambda: self.command('branding'))
        grid.addWidget(self.refresh, 2, 0)
        grid.addWidget(self.branding, 2, 1)
        layout.addLayout(grid)
        self.base = QCheckBox('Основной HUD на экране графики')
        self.base.toggled.connect(lambda checked: self.command('base', checked))
        layout.addWidget(self.base)
        self.message = QLabel()
        self.message.setWordWrap(True)
        self.message.setObjectName('subtle')
        self.message.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.message)
        manager.hud_library.layout().insertWidget(0, self)
        self.paint_status({})
        self.watch_status = QTimer(self, interval=350)
        self.watch_status.timeout.connect(self.check_native_status)
        self.watch_status.start()
        if not self.endpoint:
            self.message.setText('Для подключения графики откройте менеджер через Esports Tools Constellation.')
            return

        self.network = QNetworkAccessManager(self)
        self.network.setProxy(QNetworkProxy(QNetworkProxy.ProxyType.NoProxy))
        manager.hud_library.desktop_overlay.toggled.connect(self.native_overlay_changed)
        self.poll = QTimer(self, interval=800)
        self.poll.timeout.connect(self.tick)
        self.poll.start()
        QTimer.singleShot(0, self.start)

    def present_manager(self):
        manager = self.manager
        if manager.isMinimized():
            manager.showNormal()
        manager.show()
        if not any(screen.availableGeometry().contains(manager.frameGeometry().center())
                   for screen in QApplication.screens()):
            area = QApplication.primaryScreen().availableGeometry()
            frame = manager.frameGeometry()
            frame.moveCenter(area.center())
            manager.move(frame.topLeft())
        manager.raise_()
        manager.activateWindow()

    def start(self):
        self.present_manager()
        try:
            self.manager._start_overlay_server()
        except (OSError, RuntimeError, ValueError) as exc:
            self.show_error('Графика Deadlock', str(exc))
        self.command('ready')

    def native_overlay_changed(self, checked):
        self.base.setEnabled(self.enabled.isChecked() and not checked)
        if checked and self.enabled.isChecked() and self.base.isChecked():
            self.command('base', False)

    def change_enabled(self, checked):
        self.desired = checked
        self.manager.settings.setValue('constellation/hotkeys', checked)
        self.command('enable' if checked else 'disable',
                     self.monitor.currentData() if checked else None)

    def change_monitor(self):
        self.command('monitor', self.monitor.currentData())

    def tick(self):
        if self.pending is None and not self.queue:
            self.command('status' if self.ready else 'ready')

    def command(self, action, value=None):
        if not self.endpoint:
            return
        self.queue.append((action, value))
        if self.pending is None:
            self.send_next()

    def send_next(self):
        if not self.queue:
            return
        action, value = self.queue.popleft()
        body = {'action': action}
        if value is not None:
            body['value'] = value
        request = QNetworkRequest(QUrl(self.endpoint))
        request.setTransferTimeout(8000)
        request.setAttribute(QNetworkRequest.Attribute.RedirectPolicyAttribute,
                             QNetworkRequest.RedirectPolicy.ManualRedirectPolicy)
        request.setHeader(QNetworkRequest.KnownHeaders.ContentTypeHeader, 'application/json')
        request.setRawHeader(b'Authorization', ('Bearer '+self.token).encode('ascii'))
        reply = self.network.post(request, QByteArray(json.dumps(body).encode()))
        self.pending = reply

        def finished():
            try:
                code = reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute)
                if code is None:
                    raise ValueError('Нет связи с Esports Tools Constellation.')
                payload = json.loads(bytes(reply.readAll()))
                if not isinstance(payload, dict) or code != 200:
                    raise ValueError(payload.get('error', 'Команда не выполнена.')
                                     if isinstance(payload, dict) else 'Команда не выполнена.')
                self.apply_status(action, payload)
            except (OSError, RuntimeError, ValueError) as exc:
                self.message.setText(str(exc))
                self.report_new_error(str(exc), None)
            finally:
                reply.deleteLater()
                self.pending = None
                self.send_next()
        reply.finished.connect(finished)

    def paint_status(self, state):
        active = state.get('enabled', False)
        with QSignalBlocker(self.enabled):
            self.enabled.setChecked(active)
        self.enabled.setEnabled(self.ready)
        for i, button in enumerate(self.slots, 1):
            button.setEnabled(active)
            button.setChecked(state.get('activeSlot') == i)
        self.refresh.setEnabled(active)
        self.monitor.setEnabled(self.ready)
        self.branding.setEnabled(self.ready)
        self.base.setEnabled(active and not self.manager.hud_library.desktop_overlay.isChecked())
        with QSignalBlocker(self.base):
            self.base.setChecked(bool(state.get('base')))

    def apply_status(self, action, state):
        closing = state.get('closeSequence', 0)
        if closing > self.close_sequence:
            self.close_sequence = closing
            self.present_manager()
            if not self.manager.close():
                self.command('close-cancelled')
            return
        if action == 'ready':
            self.ready = True
        displays = [('Основной экран', 'primary')] + [
            (d['label'], str(d['id'])) for d in state.get('displays', [])]
        with QSignalBlocker(self.monitor):
            if displays != [(self.monitor.itemText(i), self.monitor.itemData(i))
                            for i in range(self.monitor.count())]:
                self.monitor.clear()
                for label, key in displays:
                    self.monitor.addItem(label, key)
            idx = self.monitor.findData(str(state.get('displayId', 'primary')))
            self.monitor.setCurrentIndex(max(0, idx))
        if action == 'monitor' and not state.get('error'):
            self.last_display = self.monitor.currentData()
            self.manager.settings.setValue('constellation/display', self.last_display)
        self.paint_status(state)
        if action == 'ready' and self.desired:
            monitor = self.last_display if self.monitor.findData(self.last_display) >= 0 else 'primary'
            self.command('enable', monitor)
        elif action == 'enable' and state.get('enabled') and self.manager.hud_library.desktop_overlay.isChecked() and state.get('base'):
            self.command('base', False)

        sequence = int(state.get('raiseSequence') or 0)
        if sequence > self.raise_sequence:
            self.present_manager()
        self.raise_sequence = sequence
        refresh = int(state.get('refreshSequence') or 0)
        if refresh > self.refresh_sequence:
            hud = getattr(self.manager, '_desktop_hud', None)
            if hud is not None:
                hud.view.reload()
                hud.refresh()
        self.refresh_sequence = refresh
        error = state.get('error')
        self.message.setText(error or ('Клавиши работают поверх игры.' if state.get('enabled') else
                                       'Глобальные клавиши выключены.'))
        self.report_new_error(error, state.get('errorSequence'))

    def report_new_error(self, message, sequence):
        key = (message, sequence) if message else None
        if key and key != self.last_error:
            self.show_error('Графика Deadlock', message)
        self.last_error = key

    def show_error(self, title, text):
        box = self.error_box
        if box is not None:
            if box.text() != text and not any(item[1] == text for item in self.error_queue):
                self.error_queue.append((title, text))
            return
        box = QMessageBox(self.manager)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setStandardButtons(QMessageBox.StandardButton.Ok)
        box.setWindowModality(Qt.WindowModality.WindowModal)
        box.finished.connect(self.error_closed)
        box.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.error_box = box
        box.setWindowTitle(title)
        box.setText(text)
        box.show()
        box.adjustSize()
        screen = QApplication.screenAt(self.manager.frameGeometry().center()) or self.manager.screen()
        if screen is not None:
            box.windowHandle().setScreen(screen)
            frame = box.frameGeometry()
            frame.moveCenter(screen.availableGeometry().center())
            box.move(frame.topLeft())
        box.raise_()

    def error_closed(self):
        self.error_box = None
        if self.error_queue:
            title, text = self.error_queue.popleft()
            QTimer.singleShot(0, lambda: self.show_error(title, text))

    def check_native_status(self):
        # QLabel has no textChanged signal. Native panels update their status
        # labels directly, including asynchronous SourceTV and overlay failures.
        current = {}
        for label in self.manager.findChildren(QLabel):
            if self.isAncestorOf(label) or isinstance(label.window(), QMessageBox):
                continue
            text = label.text().strip()
            if ERROR_TEXT.match(text):
                current[label] = text
                if self.native_errors.get(label) != text:
                    title = 'Запуск Deadlock' if text.startswith('Ошибка запуска') else 'Deadlock HUD Manager'
                    self.show_error(title, text)
        self.native_errors = current

    def check_launch(self):
        label = self.manager.status
        text = label.text().strip()
        if text.startswith('Ошибка запуска'):
            self.native_errors[label] = text
            self.show_error('Запуск Deadlock', text)


def install_class(manager_class):
    if getattr(manager_class, '_constellation_graphics_class', False):
        return
    original = manager_class.__init__

    toggle_overlay = manager_class._toggle_desktop_hud
    original_close = manager_class.closeEvent

    @wraps(toggle_overlay)
    def toggle(manager, checked):
        if checked and getattr(manager, '_constellation_initializing', False):
            with QSignalBlocker(manager.hud_library.desktop_overlay):
                manager.hud_library.desktop_overlay.setChecked(False)
            return
        return toggle_overlay(manager, checked)

    @wraps(original_close)
    def close(manager, event):
        original_close(manager, event)
        if event.isAccepted():
            controls = getattr(manager, '_constellation_graphics', None)
            if controls and controls.endpoint:
                controls.poll.stop()
                QApplication.instance().quit()

    manager_class._toggle_desktop_hud = toggle
    manager_class.closeEvent = close

    @wraps(original)
    def initialize(manager, *args, **kwargs):
        manager._constellation_initializing = True
        try:
            original(manager, *args, **kwargs)
        finally:
            manager._constellation_initializing = False
        install(manager)

    manager_class.__init__ = initialize
    manager_class._constellation_graphics_class = True


def install(manager=None):
    if manager is None:
        from observer_assist.hud_manager import HudManager
        install_class(HudManager)
        return
    if hasattr(manager, '_constellation_graphics'):
        return manager._constellation_graphics
    import panorama_fix
    panorama_fix.install(manager)
    controls = GraphicsControls(manager)
    manager._constellation_graphics = controls
    # The native launch slot is already connected. It sets the actual result in
    # manager.status, including errors caught by Steam/Panorama integration.
    manager.launch_button.clicked.connect(lambda: QTimer.singleShot(0, controls.check_launch))
    return controls
