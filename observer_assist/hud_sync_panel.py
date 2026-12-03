"""Explicit Main/Slave LAN controls; all manager callbacks run on the Qt thread."""

from PySide6.QtCore import QTimer, QUrl, Signal
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkInterface, QNetworkProxy, QNetworkRequest, QNetworkReply
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFormLayout, QGroupBox, QHBoxLayout, QLabel,
                               QLineEdit, QPushButton, QSpinBox, QVBoxLayout)

from .i18n_qt import ui_text
from .hud_sync import (DEFAULT_PORT, MAX_PAYLOAD_BYTES, POLL_INTERVAL, SNAPSHOT_PATH,
                       TOKEN_HEADER, HudSyncServer, SnapshotStore, decode_snapshot, lan_address)


class HudSyncPanel(QGroupBox):
    """Manage opt-in networking without sharing camera or telemetry callbacks."""

    role_changed = Signal(str)

    def __init__(self, settings, snapshot, apply, parent=None, *, result_service=None):
        super().__init__('Синхронизация наблюдателей по LAN', parent)
        self._settings = settings
        self._snapshot = snapshot
        self._apply = apply
        self._result_service = result_service
        self._role = 'standalone'
        self._store = self._server = None
        self._reply = None
        self._reply_data = bytearray()
        self._reply_too_large = False
        self._last_session = None
        self._last_revision = 0
        self._network = QNetworkAccessManager(self)
        self._network.setProxy(QNetworkProxy(QNetworkProxy.ProxyType.NoProxy))

        self._timer = QTimer(self, interval=int(POLL_INTERVAL * 1000))
        self._timer.timeout.connect(self._tick)
        self._timeout = QTimer(self, interval=2000, singleShot=True)
        self._timeout.timeout.connect(self._abort_poll)

        layout = QVBoxLayout(self)
        form = QFormLayout()
        self.role_selector = QComboBox()
        self.role_selector.addItem('Автономно', 'standalone')
        self.role_selector.addItem('Main — ведущий', 'main')
        self.role_selector.addItem('Slave — ведомый', 'slave')
        form.addRow('Роль', self.role_selector)

        self.main_address = QComboBox()
        self.main_address.addItem('Выберите локальный адрес…', None)
        addresses = {'127.0.0.1'}
        for address in QNetworkInterface.allAddresses():
            try:
                addresses.add(lan_address(address.toString()))
            except ValueError:
                continue
        for address in sorted(addresses, key=lambda item: (item.startswith('127.'), item)):
            self.main_address.addItem(address, address)
        saved_address = settings.value('hudSync/mainAddress', '', type=str)
        if self.main_address.findData(saved_address) >= 0:
            self.main_address.setCurrentIndex(self.main_address.findData(saved_address))
        form.addRow('Локальный IPv4', self.main_address)

        self.slave_address = QLineEdit(settings.value('hudSync/slaveAddress', '', type=str))
        self.slave_address.setPlaceholderText('192.168.1.10')
        form.addRow('IPv4 компьютера Main', self.slave_address)
        self.port = QSpinBox()
        self.port.setRange(1024, 65535)
        form.addRow('Порт LAN', self.port)
        self.token = QLineEdit()
        self.token.setMaxLength(128)
        self.token.setPlaceholderText('Код подключения с компьютера Main')
        form.addRow('Код подключения', self.token)
        self.results_enabled = QCheckBox('Разрешить запись результатов из DSM')
        form.addRow('Результаты турнира', self.results_enabled)
        self.result_token = QLineEdit(readOnly=True)
        self.result_token.setPlaceholderText('Отдельный код записи DSM')
        form.addRow('Код DSM', self.result_token)
        layout.addLayout(form)
        self._form = form

        buttons = QHBoxLayout()
        self.start_button = QPushButton('Запустить')
        self.stop_button = QPushButton('Отключить')
        buttons.addWidget(self.start_button)
        buttons.addWidget(self.stop_button)
        layout.addLayout(buttons)
        self.status = QLabel('Синхронизация выключена. Выберите роль и запустите вручную.')
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self._warning = QLabel('Только доверенная локальная сеть: данные и код передаются без шифрования.')
        self._warning.setWordWrap(True)
        layout.addWidget(self._warning)
        self.role_selector.currentIndexChanged.connect(self._refresh_controls)
        self.start_button.clicked.connect(self._start)
        self.stop_button.clicked.connect(self.stop)
        self.results_enabled.toggled.connect(self._toggle_results)
        self._refresh_controls()

    @property
    def role(self):
        return self._role

    def _set_status(self, text):
        # Polling is independent of the language controller's periodic refresh.
        # Publish final localized text directly; do not repaint unchanged labels.
        translated = ui_text(self, text)
        if self.status.text() != translated:
            self.status.setText(translated)

    def _set_role(self, role):
        if role != self._role:
            self._role = role
            self.role_changed.emit(role)

    def _row_visible(self, widget, visible):
        widget.setVisible(visible)
        self._form.labelForField(widget).setVisible(visible)

    def _refresh_controls(self, *_args):
        selected = self.role_selector.currentData()
        active = self.role != 'standalone'
        self.role_selector.setEnabled(not active)
        self._row_visible(self.main_address, selected == 'main')
        self._row_visible(self.slave_address, selected == 'slave')
        self._row_visible(self.port, selected != 'standalone')
        self._row_visible(self.token, selected != 'standalone')
        self._row_visible(self.results_enabled, selected == 'main' and self._result_service is not None)
        self._row_visible(self.result_token, selected == 'main' and self._result_service is not None)
        self.results_enabled.setEnabled(self.role == 'main')
        self._warning.setVisible(selected != 'standalone')
        self.token.setReadOnly(selected == 'main' or active)
        self.main_address.setEnabled(not active)
        self.slave_address.setEnabled(not active)
        self.port.setEnabled(not active)
        self.start_button.setEnabled(not active and selected != 'standalone')
        self.stop_button.setEnabled(active)
        if not active:
            self.token.clear()
            if selected != 'standalone':
                self.port.setValue(self._settings.value(f'hudSync/{selected}Port', DEFAULT_PORT, type=int))

    def _start(self):
        selected = self.role_selector.currentData()
        if self.role != 'standalone' or selected == 'standalone':
            return
        chosen_port = self.port.value()
        try:
            if selected == 'main':
                address = lan_address(self.main_address.currentData())
                store = SnapshotStore()
                store.publish(self._snapshot())
                server = HudSyncServer(address, chosen_port, store)
                server.start()
                self._store, self._server = store, server
                self.token.setText(server.token)
                self._settings.setValue('hudSync/mainAddress', address)
                self._set_status(f'Main работает: {address}:{chosen_port}. Передайте код Slave.')
            else:
                address = lan_address(self.slave_address.text())
                token = self.token.text().strip()
                if not token or any(c not in 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-' for c in token):
                    raise ValueError('Введите код подключения с компьютера Main.')
                self._settings.setValue('hudSync/slaveAddress', address)
                self._last_session, self._last_revision = None, 0
                self._set_status('Slave: подключение к Main…')
        except (OSError, ValueError):
            self._set_status('Не удалось запустить синхронизацию. Проверьте адрес, порт и код Main.')
            return
        except Exception:
            self._set_status('Не удалось подготовить данные синхронизации.')
            return
        self._settings.setValue(f'hudSync/{selected}Port', chosen_port)
        self._set_role(selected)
        self._refresh_controls()
        self._timer.start()
        if selected == 'slave':
            self._poll()

    def _toggle_results(self, enabled):
        if self._server is None or self.role != 'main' or self._result_service is None:
            self.result_token.clear()
            return
        if enabled:
            self._server.enable_results(self._result_service)
            self.result_token.setText(self._server.result_token)
        else:
            self._server.disable_results()
            self.result_token.clear()

    def _tick(self):
        if self.role == 'main':
            try:
                self._store.publish(self._snapshot())
                self._set_status(f'Main работает: {self._server.address}:{self._server.port}. Передайте код Slave.')
            except Exception:
                self._set_status('Main: не удалось обновить данные. Передаётся последний корректный снимок.')
        elif self.role == 'slave' and self._reply is None:
            self._poll()

    def _poll(self):
        address = lan_address(self.slave_address.text())
        request = QNetworkRequest(QUrl(f'http://{address}:{self.port.value()}{SNAPSHOT_PATH}'))
        request.setAttribute(QNetworkRequest.Attribute.RedirectPolicyAttribute,
                             QNetworkRequest.RedirectPolicy.ManualRedirectPolicy)
        request.setRawHeader(TOKEN_HEADER.encode('ascii'), self.token.text().strip().encode('ascii'))
        request.setRawHeader(b'Connection', b'close')
        if self._last_session is not None:
            request.setRawHeader(b'If-None-Match', f'"{self._last_session}-{self._last_revision}"'.encode('ascii'))
        self._reply_data.clear()
        self._reply_too_large = False
        reply = self._network.get(request)
        self._reply = reply
        reply.setReadBufferSize(MAX_PAYLOAD_BYTES + 1)
        reply.readyRead.connect(lambda: self._read_reply(reply))
        reply.finished.connect(lambda: self._finish_reply(reply))
        self._timeout.start()

    def _read_reply(self, reply):
        if self._reply is not reply:
            return
        self._reply_data.extend(bytes(reply.readAll()))
        if len(self._reply_data) > MAX_PAYLOAD_BYTES:
            self._reply_too_large = True
            reply.abort()

    def _abort_poll(self):
        if self._reply is not None:
            self._reply.abort()

    def _finish_reply(self, reply):
        if self._reply is not reply:
            return
        self._timeout.stop()
        self._reply = None
        self._reply_data.extend(bytes(reply.readAll()))
        status = reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute)
        if self._reply_too_large or len(self._reply_data) > MAX_PAYLOAD_BYTES:
            self._set_status('Slave: слишком большой ответ Main.')
        elif status == 304 and self._last_session is not None:
            self._set_status(f'Slave подключён к Main · версия данных {self._last_revision}.')
        elif status == 403:
            self._set_status('Slave: Main отклонил код. Проверьте код подключения.')
        elif status != 200 or reply.error() != QNetworkReply.NetworkError.NoError:
            self._set_status('Slave: Main недоступен. Сохранены последние данные; переподключение…')
        else:
            try:
                remote = decode_snapshot(bytes(self._reply_data))
                if remote.session != self._last_session or remote.revision > self._last_revision:
                    self._apply(remote.snapshot)
                    self._last_session, self._last_revision = remote.session, remote.revision
                self._set_status(f'Slave подключён к Main · версия данных {self._last_revision}.')
            except Exception:
                self._set_status('Slave: отклонены некорректные или несовместимые данные Main.')
        reply.deleteLater()
        self._reply_data.clear()

    def stop(self):
        self._timer.stop()
        self._timeout.stop()
        if self._reply is not None:
            reply, self._reply = self._reply, None
            reply.abort()
            reply.deleteLater()
        self.results_enabled.setChecked(False)
        self.result_token.clear()
        if self._server is not None:
            self._server.stop()
            self._server = self._store = None
        self._reply_data.clear()
        self._last_session, self._last_revision = None, 0
        self.token.clear()
        self._set_role('standalone')
        self.role_selector.setCurrentIndex(self.role_selector.findData('standalone'))
        self._refresh_controls()
        self._set_status('Синхронизация выключена.')

    def closeEvent(self, event):
        self.stop()
        super().closeEvent(event)
