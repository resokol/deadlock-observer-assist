"""Explicit Main/Slave LAN controls; all manager callbacks run on the Qt thread."""

from time import monotonic
import json

from .hud_switch import HudElementSwitch
from PySide6.QtCore import QRegularExpression, QSettings, QTimer, QUrl, Signal
from PySide6.QtGui import QRegularExpressionValidator
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkInterface, QNetworkProxy, QNetworkRequest, QNetworkReply
from PySide6.QtWidgets import (QApplication, QComboBox, QFormLayout, QGroupBox, QHBoxLayout, QLabel,
                               QLineEdit, QPushButton, QSpinBox, QVBoxLayout, QWidget)

from .i18n_qt import ui_text
from .hud_sync import (DEFAULT_PORT, MAX_PAYLOAD_BYTES, POLL_INTERVAL, SNAPSHOT_PATH,
                       TOKEN_HEADER, HudSyncServer, SnapshotStore, decode_snapshot, lan_address,
                       is_pairing_code, new_pairing_code)


class HudSyncPanel(QGroupBox):
    """Manage opt-in HUD snapshots and ephemeral director reservations."""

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
        self._director_reply = None
        self._reply_data = bytearray()
        self._reply_too_large = False
        self._last_session = None
        self._last_revision = 0
        self._retry_after = 0.0
        self._migration_notice = False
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
        self.token.setValidator(QRegularExpressionValidator(QRegularExpression('[0-9]{0,6}'), self.token))
        self.token.setPlaceholderText('6 цифр с компьютера Main')
        self.token_row, self.token_copy, self.token_update = self._code_row(
            'Код подключения', self.token, lambda: self._rotate_code('hudSync/mainToken', self.token))
        form.addRow(self.token_row)
        self.results_enabled = HudElementSwitch('Разрешить запись результатов из DSM')
        # Keep the long, self-describing check box across both form columns.
        form.addRow(self.results_enabled)
        self.result_token = QLineEdit(readOnly=True)
        self.result_token.setPlaceholderText('6 цифр для DSM')
        self.result_token_row, self.result_token_copy, self.result_token_update = self._code_row(
            'Код DSM', self.result_token, lambda: self._rotate_code('hudSync/resultToken', self.result_token))
        form.addRow(self.result_token_row)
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
        self._code_hint = QLabel('Код подключения: чтение HUD и координация камер Slave. Код DSM: запись результатов турнира. '
                                 'Оба кода содержат 6 цифр и сохраняются; «Обновить код» аннулирует старый код. '
                                 'Перед обновлением отключите соответствующий доступ.')
        self._code_hint.setWordWrap(True)
        layout.addWidget(self._code_hint)
        self.role_selector.currentIndexChanged.connect(self._refresh_controls)
        self.start_button.clicked.connect(self._start)
        self.stop_button.clicked.connect(self.stop)
        self.results_enabled.toggled.connect(self._toggle_results)
        if any(self._settings.value(key, '', type=str) for key in ('hudSync/mainToken', 'hudSync/resultToken')):
            self._ensure_main_codes()
        self._refresh_controls()

    def _code_row(self, caption, field, update):
        row = QWidget()
        layout = QVBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        label = QLabel(caption)
        label.setWordWrap(True)
        label.setBuddy(field)
        layout.addWidget(label)
        field.setAccessibleName(caption)
        field.setMinimumWidth(120)
        layout.addWidget(field)
        actions = QHBoxLayout()
        copy = QPushButton('Копировать')
        copy.clicked.connect(lambda: self._copy_code(field))
        actions.addWidget(copy)
        rotate = QPushButton('Обновить код')
        rotate.clicked.connect(update)
        actions.addWidget(rotate)
        actions.addStretch(1)
        layout.addLayout(actions)
        return row, copy, rotate

    def _copy_code(self, field):
        if field.text():
            QApplication.clipboard().setText(field.text())
            self._set_status('Скопировано.')

    def _save_code(self, key, value):
        previous = self._settings.value(key, '', type=str)
        self._settings.setValue(key, value)
        self._settings.sync()
        if self._settings.status() != QSettings.Status.NoError:
            self._settings.setValue(key, previous)
            self._set_status('Не удалось сохранить код подключения.')
            return False
        return True

    def _ensure_main_codes(self):
        """Atomically create/migrate the pair once; never re-key valid codes."""
        keys = ('hudSync/mainToken', 'hudSync/resultToken')
        before = tuple(self._settings.value(key, '', type=str) for key in keys)
        read, write = before
        if not is_pairing_code(read):
            read = new_pairing_code({write})
        if not is_pairing_code(write) or write == read:
            write = new_pairing_code({read})
        if before == (read, write):
            return before
        for key, value in zip(keys, (read, write)):
            self._settings.setValue(key, value)
        self._settings.sync()
        if self._settings.status() != QSettings.Status.NoError:
            for key, value in zip(keys, before):
                self._settings.setValue(key, value)
            self._set_status('Не удалось сохранить код подключения.')
            return '', ''
        self._migration_notice |= any(old and old != new for old, new in zip(before, (read, write)))
        return read, write

    def _rotate_code(self, key, field):
        if self.role_selector.currentData() != 'main':
            return
        if key == 'hudSync/mainToken' and self.role != 'standalone':
            return
        if key == 'hudSync/resultToken' and self.results_enabled.isChecked():
            return
        previous = self._settings.value(key, '', type=str)
        other_key = 'hudSync/resultToken' if key == 'hudSync/mainToken' else 'hudSync/mainToken'
        other = self._settings.value(other_key, '', type=str)
        if self._save_code(key, value := new_pairing_code({previous, other})):
            field.setText(value)
            self._set_status('Код обновлён. Старый код больше не действует.')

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
        label = self._form.labelForField(widget)
        if label is not None:
            label.setVisible(visible)

    def _refresh_controls(self, *_args):
        selected = self.role_selector.currentData()
        active = self.role != 'standalone'
        self.role_selector.setEnabled(not active)
        self._row_visible(self.main_address, selected == 'main')
        self._row_visible(self.slave_address, selected == 'slave')
        self._row_visible(self.port, selected != 'standalone')
        self._row_visible(self.token_row, selected != 'standalone')
        self._row_visible(self.results_enabled, selected == 'main' and self._result_service is not None)
        self._row_visible(self.result_token_row, selected == 'main' and self._result_service is not None)
        self.results_enabled.setEnabled(self.role == 'main')
        self._warning.setVisible(selected != 'standalone')
        self._code_hint.setVisible(selected == 'main')
        self.token_update.setVisible(selected == 'main')
        self.token_update.setEnabled(not active)
        self.result_token_update.setEnabled(not self.results_enabled.isChecked())
        self.token.setReadOnly(selected == 'main' or active)
        self.main_address.setEnabled(not active)
        self.slave_address.setEnabled(not active)
        self.port.setEnabled(not active)
        self.start_button.setEnabled(not active and selected != 'standalone')
        self.stop_button.setEnabled(active)
        if not active:
            if _args:  # User changed roles; do not keep another role's warning.
                self._set_status('Синхронизация выключена. Выберите роль и запустите вручную.')
            if selected == 'main':
                read_code, write_code = self._ensure_main_codes()
                self.token.setText(read_code)
                if self._result_service is not None:
                    self.result_token.setText(write_code)
                if read_code and self._migration_notice:
                    self._set_status('Старые коды заменены на шестизначные. Переподключите Slave и DSM с новыми кодами.')
                    self._migration_notice = False
            elif selected == 'slave':
                saved = self._settings.value('hudSync/slaveToken', '', type=str)
                self.token.setText(saved if is_pairing_code(saved) else '')
                if saved and not is_pairing_code(saved):
                    self._set_status('Введите новый шестизначный код с компьютера Main.')
            else:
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
                server = HudSyncServer(address, chosen_port, store, token=self.token.text())
                server.start()
                self._store, self._server = store, server
                self.token.setText(server.token)
                self._settings.setValue('hudSync/mainAddress', address)
                self._set_status(f'Main работает: {address}:{chosen_port}. Передайте код Slave.')
            else:
                address = lan_address(self.slave_address.text())
                token = self.token.text().strip()
                if not is_pairing_code(token):
                    self._set_status('Введите новый шестизначный код с компьютера Main.')
                    return
                if not self._save_code('hudSync/slaveToken', token):
                    return
                self._settings.setValue('hudSync/slaveAddress', address)
                self._last_session, self._last_revision = None, 0
                self._retry_after = 0.0
                self._set_status('Slave: подключение к Main…')
        except (OSError, ValueError):
            self._set_status('Не удалось запустить синхронизацию. Проверьте адрес, порт и код Main.')
            return
        except Exception:
            self._set_status('Не удалось подготовить данные синхронизации.')
            return
        self._settings.setValue(f'hudSync/{selected}Port', chosen_port)
        self._settings.sync()
        self._set_role(selected)
        self._refresh_controls()
        self._timer.start()
        if selected == 'slave':
            self._poll()

    def _toggle_results(self, enabled):
        if self._server is None or self.role != 'main' or self._result_service is None:
            return
        if enabled:
            try:
                self._server.enable_results(self._result_service, token=self.result_token.text())
            except ValueError:
                self.results_enabled.blockSignals(True)
                self.results_enabled.setChecked(False)
                self.results_enabled.blockSignals(False)
                self._set_status('Код DSM недействителен. Обновите код.')
                enabled = False
        else:
            self._server.disable_results()
        self.result_token_update.setEnabled(not enabled)

    def _tick(self):
        if self.role == 'main':
            try:
                self._store.publish(self._snapshot())
                self._set_status(f'Main работает: {self._server.address}:{self._server.port}. Передайте код Slave.')
            except Exception:
                self._set_status('Main: не удалось обновить данные. Передаётся последний корректный снимок.')
        elif self.role == 'slave' and self._reply is None and monotonic() >= self._retry_after:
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
            self._retry_after = monotonic() + 5
            self._set_status('Slave: Main отклонил код. Проверьте код подключения.')
        elif status == 429:
            self._retry_after = monotonic() + 60
            self._set_status('Слишком много неверных кодов. Повторите через минуту.')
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

    def director_claim(self, value, callback):
        """Separate small asynchronous lease request; never blocks the GUI."""
        from .director_coordination import PATH
        if self.role=='main':
            callback(self._server.director_claim(value) if self._server else None)
            return
        if self.role!='slave' or self._director_reply is not None:
            return
        address=lan_address(self.slave_address.text())
        request=QNetworkRequest(QUrl(f'http://{address}:{self.port.value()}{PATH}'))
        request.setAttribute(QNetworkRequest.Attribute.RedirectPolicyAttribute,
                             QNetworkRequest.RedirectPolicy.ManualRedirectPolicy)
        request.setRawHeader(TOKEN_HEADER.encode('ascii'),self.token.text().strip().encode('ascii'))
        request.setRawHeader(b'Content-Type',b'application/json')
        request.setRawHeader(b'Connection',b'close')
        reply=self._network.post(request,json.dumps(value,ensure_ascii=False).encode('utf-8'))
        self._director_reply=reply
        reply.setReadBufferSize(32769)
        def finish():
            if self._director_reply is not reply: return
            self._director_reply=None
            result=None
            try:
                if reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute)==200 and reply.error()==QNetworkReply.NetworkError.NoError:
                    raw=bytes(reply.readAll())
                    if len(raw)<=32768: result=json.loads(raw)
            except (ValueError,TypeError): pass
            callback(result)
            reply.deleteLater()
        reply.finished.connect(finish)
        QTimer.singleShot(1000,lambda: reply.abort() if self._director_reply is reply else None)

    def stop(self):
        if self._director_reply is not None:
            reply,self._director_reply=self._director_reply,None
            reply.abort(); reply.deleteLater()
        self._timer.stop()
        self._timeout.stop()
        if self._reply is not None:
            reply, self._reply = self._reply, None
            reply.abort()
            reply.deleteLater()
        self.results_enabled.setChecked(False)
        if self._server is not None:
            self._server.stop()
            self._server = self._store = None
        self._reply_data.clear()
        self._last_session, self._last_revision = None, 0
        self._set_role('standalone')
        self._refresh_controls()
        self._set_status('Синхронизация выключена.')

    def closeEvent(self, event):
        self.stop()
        super().closeEvent(event)
