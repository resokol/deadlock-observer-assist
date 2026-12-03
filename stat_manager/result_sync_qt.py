"""Explicit paired Main connection for the existing DSM result-confirmation workflow."""
from queue import Empty, SimpleQueue
from sqlite3 import Error as SqliteError
from threading import Thread

from PySide6.QtCore import QRegularExpression, QTimer
from PySide6.QtGui import QRegularExpressionValidator
from PySide6.QtWidgets import (QApplication, QCheckBox, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QLineEdit,
                               QPushButton, QSpinBox, QWidget)

from observer_assist.hud_sync import DEFAULT_PORT, is_pairing_code
from observer_assist.tournament_result_sync import ResultClient
from .qt_widgets import label


class DsmResultSync(QWidget):
    def __init__(self, store, translate, parent=None):
        super().__init__(parent)
        self.store, self.t = store, translate
        self.context = self.client = None
        self._settings = None
        self._pairing = {}
        self._busy = False
        self._queue = SimpleQueue()
        self._message = 'Синхронизация результатов HUD выключена.'
        self._detail = ''
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        self.configure_button = QPushButton()
        self.configure_button.clicked.connect(self.configure)
        row.addWidget(self.configure_button)
        self.refresh_button = QPushButton()
        self.refresh_button.clicked.connect(self.refresh_context)
        row.addWidget(self.refresh_button)
        self.retry_button = QPushButton()
        self.retry_button.clicked.connect(self.retry)
        row.addWidget(self.retry_button)
        self.notice = label('', subtle=True)
        self.notice.setProperty('i18nUserData', True)
        row.addWidget(self.notice, 1)
        self._timer = QTimer(self, interval=100)
        self._timer.timeout.connect(self._poll)
        self._timer.start()
        self.retranslate()

    def set_settings(self, settings):
        # Restoring a pairing only prefills the dialog; networking remains opt-in.
        self._settings = settings
        self._pairing = settings.value('result_sync_pairing', {}, type=dict)

    @property
    def active(self):
        return self.client is not None

    def stop(self):
        # The HTTP request may finish after this window closes. Its durable
        # outbox row remains unacknowledged and will be retried next session.
        self._timer.stop()
        self.context = self.client = None

    def _pending(self):
        return self.store.pending_tournament_results() if self.store is not None else []

    def _matching_pending(self):
        if self.client is None:
            return []
        return [p['request'] for p in self._pending()
                if (p['address'], p['port']) == (self.client.address, self.client.port)]

    def retranslate(self):
        self.configure_button.setText(self.t('Синхронизация результатов HUD…'))
        self.refresh_button.setText(self.t('Обновить контекст Main'))
        self.retry_button.setText(self.t('Повторить отправку'))
        self._render()

    def _render(self):
        self.configure_button.setEnabled(self.store is not None and not self._busy)
        self.refresh_button.setEnabled(self.active and not self._busy)
        try:
            count = len(self._pending())
            matching = bool(self._matching_pending())
        except SqliteError:
            count, matching = 0, False
        self.retry_button.setEnabled(matching and not self._busy)
        text = self.t(self._message)
        if self._detail:
            text += ' ' + self.t(self._detail)
        if self.context:
            c = self.context
            text += f" · {c['tournamentName']} #{c['matchId']} · {c['teams'][0]['name']} — {c['teams'][1]['name']}"
        if count:
            text += ' · ' + self.t('Ожидают отправки: {count}', count=count)
        self.notice.setText(text)

    def configure(self):
        if self._busy:
            return
        dialog = QDialog(self)
        dialog.setWindowTitle(self.t('Синхронизация результатов HUD…'))
        form = QFormLayout(dialog)
        pending = self._pending()
        saved_address = self._pairing.get('address', '')
        address = QLineEdit(self.client.address if self.active else saved_address if isinstance(saved_address, str) and saved_address
                            else pending[0]['address'] if pending else '')
        address.setPlaceholderText('192.168.1.10')
        port = QSpinBox()
        port.setRange(1024, 65535)
        saved_port = self._pairing.get('port')
        port.setValue(self.client.port if self.active else saved_port if type(saved_port) is int and 1024 <= saved_port <= 65535
                      else pending[0]['port'] if pending else DEFAULT_PORT)
        code = self._pairing.get('token', '')
        token = QLineEdit(code if is_pairing_code(code) else '')
        token.setObjectName('resultSyncCode')
        token.setEchoMode(QLineEdit.EchoMode.Password)
        token.setValidator(QRegularExpressionValidator(QRegularExpression('[0-9]{0,6}'), token))
        token.setPlaceholderText(self.t('6 цифр для DSM'))
        token_row = QHBoxLayout()
        token_row.addWidget(token, 1)
        show = QCheckBox(self.t('Показать код'))
        show.toggled.connect(lambda enabled: token.setEchoMode(QLineEdit.EchoMode.Normal if enabled else QLineEdit.EchoMode.Password))
        token_row.addWidget(show)
        copy = QPushButton(self.t('Копировать'))
        copy.clicked.connect(lambda: QApplication.clipboard().setText(token.text()) if token.text() else None)
        token_row.addWidget(copy)
        form.addRow(self.t('IPv4 компьютера Main'), address)
        form.addRow(self.t('Порт LAN'), port)
        form.addRow(self.t('Код DSM'), token_row)
        form.addRow(label(self.t('В HUD Manager запустите Main и разрешите запись результатов DSM. '
                                 'Используйте отдельный код DSM. Только доверенная LAN.'), subtle=True))
        error = label(self.t('Старый код DSM заменён. Скопируйте новый шестизначный код из Main.')
                      if code and not is_pairing_code(code) else '', subtle=True)
        form.addRow(error)
        buttons = QDialogButtonBox()
        buttons.addButton(self.t('Подключить'), QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.addButton(self.t('Отмена'), QDialogButtonBox.ButtonRole.RejectRole)
        disable = buttons.addButton(self.t('Отключить'), QDialogButtonBox.ButtonRole.ActionRole)
        form.addRow(buttons)

        def submit():
            try:
                self.connect_to(address.text().strip(), port.value(), token.text().strip())
            except ValueError as exc:
                error.setText(self.t(str(exc)))
            else:
                dialog.accept()

        def disconnect():
            self.disconnect()
            dialog.accept()

        buttons.accepted.connect(submit)
        buttons.rejected.connect(dialog.reject)
        disable.clicked.connect(disconnect)
        dialog.exec()
        dialog.deleteLater()

    def connect_to(self, address, port, token):
        if self._busy:
            raise ValueError('Дождитесь завершения текущего запроса.')
        client = ResultClient(address, port, token)
        pairing = {'address': client.address, 'port': client.port, 'token': token}
        if self._settings is not None:
            previous = self._settings.value('result_sync_pairing', {}, type=dict)
            self._settings.setValue('result_sync_pairing', pairing)
            try:
                self._settings.sync()
            except OSError:
                self._settings.setValue('result_sync_pairing', previous)
                raise ValueError('Не удалось сохранить код подключения.') from None
        self._pairing = pairing
        self.client = client
        self.refresh_context()

    def disconnect(self):
        if self._busy:
            return
        self.context = self.client = None
        self._message, self._detail = 'Синхронизация результатов HUD выключена.', ''
        self._render()

    def _run(self, operation, callback, message):
        if self._busy:
            return
        self._busy = True
        self._message, self._detail = message, ''
        self._render()
        output = self._queue

        def work():
            try:
                value = operation()
                output.put((callback, value, ''))
            except ValueError as exc:
                output.put((callback, None, str(exc)))
            except Exception:
                output.put((callback, None, 'Не удалось связаться с Main.'))

        Thread(target=work, daemon=True).start()

    def _poll(self):
        try:
            callback, value, error = self._queue.get_nowait()
        except Empty:
            return
        self._busy = False
        try:
            callback(value, error)
        except (ValueError, SqliteError):
            self._message, self._detail = 'Не удалось сохранить подтверждение Main. Повторите отправку.', ''
        self._render()

    def refresh_context(self):
        if self._busy or not self.active:
            return
        self.context = None
        self._run(self.client.context, self._context_received, 'Получение контекста Main…')

    def _context_received(self, value, error):
        self.context = value
        self._message, self._detail = ('Контекст Main получен.', '') if value else ('Контекст Main недоступен.', error)
        # A receipt may already have been committed before a network interruption.
        # Retry only the explicitly configured endpoint, using its newly supplied code.
        if self._matching_pending():
            self.retry()

    def save_result(self, match_id, side, final):
        if not self.active or not final or side not in (2, 3):
            return self.store.set_result(match_id, winning_side=side, final=final)
        if self.context is None or self.context['matchId'] != str(match_id):
            raise ValueError('ID матча в DSM не совпадает с активным матчем Main. Обновите контекст.')
        changed = self.store.set_result(match_id, winning_side=side, final=final,
                                        sync_context=self.context, sync_address=self.client.address, sync_port=self.client.port)
        if changed:
            self.retry()
            self._render()
        return changed

    def retry(self):
        if self._busy or not self.active:
            return
        requests = self._matching_pending()
        if not requests:
            self._render()
            return
        client = self.client

        def send():
            receipts, errors = [], []
            for request in requests:
                try:
                    receipts.append(client.submit(request))
                except ValueError as exc:
                    errors.append(str(exc))
            return receipts, errors

        self._run(send, self._receipt_received, 'Отправка подтверждённых результатов в Main…')

    def _receipt_received(self, value, error):
        if value is None:
            self._message, self._detail = 'Результат сохранён в DSM. Main не подтвердил запись.', error
            return
        receipts, errors = value
        for receipt in receipts:
            self.store.mark_tournament_result_synced(receipt)
        self._message, self._detail = (('Результат сохранён в DSM. Main не подтвердил запись.', errors[0]) if errors else
                                      ('Main подтвердил запись результата.', ''))
        # While an earlier result was being transmitted another operator save may
        # have queued a new result. Drain it only after a successful batch.
        if not errors and self._matching_pending():
            self.retry()
