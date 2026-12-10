"""Windows activation and temporary offline access for an already licensed device."""

from http.client import HTTPException
from queue import SimpleQueue
from threading import Thread

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QDialog, QHBoxLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout

from . import device_key
from .activation import PRODUCT_TITLES, extract_activation_code
from .activation_access import ProductAccess, _KEY, _LEASE, expiry_label


class ActivationAccess(ProductAccess):
    def open_dialog(self, parent=None):
        dialog = ActivationDialog(self, parent)
        return dialog.exec() == QDialog.DialogCode.Accepted


class ActivationDialog(QDialog):
    def __init__(self, access, parent):
        super().__init__(parent)
        self.access = access
        self.jobs = SimpleQueue()
        self.setWindowTitle('Активация ' + PRODUCT_TITLES[access.product])
        self.setMinimumWidth(440)
        layout = QVBoxLayout(self)
        intro = QLabel('Вставьте код от администратора @dhmtoken_bot. При активации код закрепится за этой установкой.')
        intro.setWordWrap(True)
        layout.addWidget(intro)
        self.code = QLineEdit(placeholderText='Код dhma1_…')
        self.code.setAccessibleName('Код активации')
        self.code.setMaxLength(4096)
        if access.product != 'dsm':
            self.code.setEchoMode(QLineEdit.EchoMode.Password)
        self.code.returnPressed.connect(self._redeem)
        field = QHBoxLayout()
        field.addWidget(self.code, 1)
        self.paste_button = QPushButton('Вставить код')
        self.paste_button.setAutoDefault(False)
        self.paste_button.clicked.connect(self._paste_code)
        field.addWidget(self.paste_button)
        layout.addLayout(field)
        self.status = QLabel(expiry_label(access.record))
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.activate_button = QPushButton('Активировать')
        self.activate_button.clicked.connect(self._redeem)
        layout.addWidget(self.activate_button)
        self.refresh_button = QPushButton('Продлить доступ через сервер')
        self.refresh_button.setVisible(access.record is not None)
        self.refresh_button.clicked.connect(self._renew)
        layout.addWidget(self.refresh_button)
        cancel = QPushButton('Закрыть')
        cancel.clicked.connect(self.reject)
        layout.addWidget(cancel)
        self.timer = QTimer(self, interval=100)
        self.timer.timeout.connect(self._result)

    def _paste_code(self):
        try:
            code = extract_activation_code(QApplication.clipboard().text())
        except ValueError as exc:
            self.status.setText(str(exc))
            return
        self.code.setText(code)
        self.code.setFocus()
        self.status.setText('Код вставлен.')

    def _redeem(self):
        try:
            code = extract_activation_code(self.code.text())
        except ValueError as exc:
            self.status.setText(str(exc))
            return
        self.code.setText(code)
        self._start(lambda: self.access.redeem(code))

    def _renew(self):
        if self.access.record:
            license_id = self.access.record['license']
            self._start(lambda: self.access.renew(license_id))

    def _start(self, call):
        if self.timer.isActive():
            return
        self.activate_button.setEnabled(False)
        self.refresh_button.setEnabled(False)
        self.status.setText('Связываемся с сервером активации…')
        jobs = self.jobs

        def worker():
            try:
                jobs.put((call(), None))
            except (OSError, HTTPException, ValueError) as exc:
                jobs.put((None, exc))

        Thread(target=worker, daemon=True).start()
        self.timer.start()

    def _result(self):
        if self.jobs.empty():
            return
        self.timer.stop()
        result, error = self.jobs.get()
        if error:
            self.status.setText(str(error))
            self.activate_button.setEnabled(True)
            self.refresh_button.setEnabled(True)
        else:
            self.access.save(result)
            self.accept()
