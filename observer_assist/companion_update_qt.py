"""Qt update menu used by the standalone POV Manager."""

from PySide6.QtCore import QTimer, Signal
from PySide6.QtWidgets import QInputDialog, QMenu, QMessageBox, QToolButton

from .i18n import tr
from .activation_access import LeaseMonitor
from .activation_ui import ActivationAccess
from .companion_update import config_for, fetch_update
from .update_progress_qt import UpdateProgress
from .release_update import available_update, download_update, https_url, install_update


class CompanionUpdates(QToolButton):
    completed = Signal(object, object)

    def __init__(self, product, settings, window):
        super().__init__(window)
        self.release = config_for(product)
        self.settings = settings
        self.window = window
        self.progress = UpdateProgress(window)
        self.finish = None
        self.license = None
        self.setText('Программа')
        self.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        menu = QMenu(self)
        menu.addAction(f'Версия {self.release["version"]}').setEnabled(False)
        self.check = menu.addAction('Проверить обновления', self._check)
        menu.addAction('Адрес канала обновлений…', self._edit_channel)
        self.setMenu(menu)
        self.completed.connect(self._complete)

    def attach_license(self, access):
        self.license = access
        self.menu().addSeparator()
        self.license_action = self.menu().addAction('Лицензия…', lambda: access.open_dialog(self.window))
        self.detach_action = self.menu().addAction('Отвязать лицензию от этого ПК…', self._detach)
        monitor = LeaseMonitor(access)
        timer = QTimer(self, interval=2000)

        def check():
            try:
                valid = monitor.valid()
            except (OSError, ValueError) as error:
                QMessageBox.warning(self.window, 'Лицензия', str(error))
                valid = False
            if not valid:
                timer.stop()
                self.window.close()

        timer.timeout.connect(check)
        timer.start()

    def _detach(self):
        if self.finish is not None or not self.license.record:
            return
        if QMessageBox.question(self.window, 'Перенос лицензии',
                                'Отвязать приложение от этого ПК? Для переноса понадобится исходный код.') != QMessageBox.StandardButton.Yes:
            return
        identifier = self.license.record['license']
        self._start(lambda: self.license.detach(identifier), self._detached)

    def _detached(self, _confirmed):
        self.license.revoke()
        self.window.close()

    def _channel(self):
        return self.settings.value('release/channel', self.release['channel'], type=str)

    def _edit_channel(self):
        value, accepted = QInputDialog.getText(self.window, 'Обновления', 'HTTPS-адрес канала',
                                               text=self._channel())
        if not accepted:
            return
        try:
            self.settings.setValue('release/channel', https_url(value.strip()) if value.strip() else self.release['channel'])
            self.settings.sync()
        except ValueError as error:
            QMessageBox.warning(self.window, 'Обновления', str(error))

    def _check(self):
        if self.finish is not None:
            return
        if not self.release['updateKey']:
            QMessageBox.information(self.window, 'Обновления', 'Для обновления нужна установленная сборка с ключом выпуска.')
            return
        channel = self._channel()
        if not channel:
            self._edit_channel()
            channel = self._channel()
        if channel:
            self.progress.begin('check')
            self._start(lambda: available_update(channel, self.release['updateKey'], self.release['version'],
                                                 product=self.release['product']), self._offer)

    def _start(self, operation, finish):
        self.finish = finish
        self.check.setEnabled(False)
        fetch_update(operation, self.completed.emit)

    def _complete(self, result, error):
        self.progress.hide()
        finish, self.finish = self.finish, None
        self.check.setEnabled(True)
        if error:
            QMessageBox.warning(self.window, 'Обновления', str(error))
        else:
            finish(result)

    def _offer(self, release):
        if release is None:
            QMessageBox.information(self.window, 'Обновления', 'Установлена актуальная версия.')
        elif QMessageBox.question(self.window, 'Обновления',
                                  f'Скачать и установить версию {release.version}?') == QMessageBox.StandardButton.Yes:
            self.progress.begin('download', release.size)
            self._start(lambda: download_update(release, progress=self.progress.changed.emit), self._install)

    def _install(self, installer):
        self.settings.sync()
        self.progress.begin('launch')
        self._start(lambda: install_update(installer), lambda _: self.window.close())


def authorize_pov(settings):
    try:
        access = ActivationAccess(config_for('dpm'), settings)
    except (OSError, ValueError) as error:
        language = settings.value('language', 'ru', type=str)
        QMessageBox.warning(None, tr('Активация Deadlock POV Manager', language), tr(str(error), language))
        return None
    return access if access.usable or access.open_dialog() else None
