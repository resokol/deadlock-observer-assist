"""Explicit, non-destructive tournament archive import for the operator."""
from pathlib import Path
from sqlite3 import Error as SqliteError
from threading import Thread

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFileDialog, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit,
    QPlainTextEdit, QPushButton, QVBoxLayout, QWidget,
)

from .qt_widgets import TextBindings, label


class GoldImportPanel(QWidget):
    imported = Signal()
    finished = Signal(object)

    def __init__(self, store, translate, parent=None):
        super().__init__(parent)
        self.store, self.t = store, translate
        self.texts = TextBindings(translate)
        self.document = self.report = None
        self.busy = False
        self.finished.connect(self.job_finished)
        self.message = ('Выберите файл Gold для предварительной проверки.', {})
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)
        description = self.texts.bind(label('', subtle=True),
            'Импорт архива HUD Manager (.json или .csv). Проверка не изменяет историю. Совпадающие матчи не дублируются, конфликты не перезаписываются.')
        layout.addWidget(description)
        self.import_final_button = self.texts.bind(QPushButton(), 'Импорт финала матча из файла…')
        self.import_final_button.clicked.connect(self.choose_final_file)
        layout.addWidget(self.import_final_button)
        file_row = QHBoxLayout()
        self.path = QLineEdit()
        self.path.setReadOnly(True)
        self.texts.bind(self.path, 'Файл Gold', 'setPlaceholderText')
        self.texts.bind(self.path, 'Файл Gold', 'setAccessibleName')
        file_row.addWidget(self.path, 1)
        self.choose_button = choose = self.texts.bind(QPushButton(), 'Выбрать…')
        choose.clicked.connect(self.choose)
        choose.setEnabled(store is not None)
        file_row.addWidget(choose)
        layout.addLayout(file_row)

        metrics = QFrame()
        metrics.setObjectName('operatorCard')
        grid = QGridLayout(metrics)
        grid.setContentsMargins(14, 14, 14, 14)
        self.values = {}
        for i, (key, caption) in enumerate((
            ('tournaments', 'Турниры'), ('teams', 'Команды'), ('players', 'Игроки'),
            ('matches', 'Матчи'), ('new_matches', 'Новые матчи'), ('existing_matches', 'Уже сохранены'),
        )):
            cell = QVBoxLayout()
            title = self.texts.bind(label('', subtle=True), caption)
            value = QLabel('—')
            value.setObjectName('operatorValue')
            cell.addWidget(title)
            cell.addWidget(value)
            grid.addLayout(cell, i // 3, i % 3)
            self.values[key] = value
        for col in range(3):
            grid.setColumnStretch(col, 1)
        layout.addWidget(metrics)
        self.status = label('', subtle=True)
        self.status.setProperty('i18nUserData', True)
        layout.addWidget(self.status)
        self.skipped_local = label('', subtle=True)
        self.skipped_local.setProperty('i18nUserData', True)
        layout.addWidget(self.skipped_local)
        self.conflicts = QPlainTextEdit()
        self.conflicts.setReadOnly(True)
        self.conflicts.setMinimumHeight(90)
        self.texts.bind(self.conflicts, 'Конфликты импорта', 'setAccessibleName')
        self.conflicts.hide()
        layout.addWidget(self.conflicts)
        action_row = QHBoxLayout()
        self.preview_button = self.texts.bind(QPushButton(), 'Проверить файл')
        self.preview_button.clicked.connect(self.preview)
        self.preview_button.setEnabled(False)
        action_row.addWidget(self.preview_button)
        action_row.addStretch()
        self.apply_button = self.texts.bind(QPushButton(), 'Импортировать')
        self.apply_button.setObjectName('primary')
        self.apply_button.clicked.connect(self.apply)
        self.apply_button.setEnabled(False)
        action_row.addWidget(self.apply_button)
        layout.addLayout(action_row)
        layout.addStretch()
        if self.store is None:
            self.message = ('История недоступна. Импорт отключён.', {})
        self.render()

    def choose(self):
        selected, _ = QFileDialog.getOpenFileName(self, self.t('Выбрать файл'), '', 'Gold (*.json *.csv)')
        if selected:
            self.select_file(selected)

    def choose_final_file(self):
        if self.busy or self.store is None:
            return
        from .qt_final_match_import import FinalMatchImportDialog
        filename, _ = QFileDialog.getOpenFileName(self.window(), self.t('Импорт финала матча из файла…'), '', 'JSON (*.json)')
        if filename:
            dialog = FinalMatchImportDialog(self.store, filename, self.t, self.window())
            dialog.exec()
            if dialog.imported:
                self.imported.emit()
            dialog.deleteLater()

    def select_file(self, filename):
        self.path.setText(str(filename))
        self.preview_button.setEnabled(self.store is not None)
        self.preview()

    def preview(self):
        if self.busy:
            return
        self.document = self.report = None
        if self.store is None or not self.path.text():
            self.render()
            return
        self.start_job('preview', Path(self.path.text()))

    def apply(self):
        if self.busy or self.document is None or not self.report or self.report.get('conflicts'):
            return
        self.start_job('apply', self.document)

    def start_job(self, operation, payload):
        self.busy = True
        self.message = ('Проверяем файл Gold…' if operation == 'preview' else 'Сохраняем Gold…', {})
        self.render()
        store = self.store

        def work():
            from .hud_import import parse_hud_import, preview_hud_import, apply_hud_import
            try:
                if operation == 'preview':
                    document = parse_hud_import(payload)
                    report = preview_hud_import(store, document)
                else:
                    document = payload
                    report = apply_hud_import(store, document)
                result = (document, report, None)
            except (ValueError, OSError, SqliteError) as error:
                result = (None, None, str(error))
            self.finished.emit((operation, result))

        Thread(target=work, daemon=True).start()

    def job_finished(self, result):
        operation, (document, report, error) = result
        self.busy = False
        if error is not None:
            self.document = None
            self.report = None
            self.message = ('Не удалось проверить файл: {error}' if operation == 'preview' else
                            'Не удалось импортировать: {error}', {'error': error})
        else:
            self.document, self.report = document, report
            self.message = self.report_message(report)
            if report.get('applied'):
                self.document = None
                self.imported.emit()
        self.render()

    @staticmethod
    def report_message(report):
        if report.get('conflicts'):
            return ('Обнаружены конфликты. Изменения не внесены.', {})
        if report.get('applied'):
            return ('Импорт завершён. История обновлена.', {})
        return ('Проверка завершена. Для сохранения нажмите «Импортировать».', {})

    def render(self):
        for key, value in self.values.items():
            value.setText(str(self.report.get(key, 0)) if self.report is not None else '—')
        conflicts = self.report.get('conflicts', []) if self.report else []
        self.conflicts.setPlainText('\n'.join(map(str, conflicts)))
        self.conflicts.setVisible(bool(conflicts))
        self.status.setText(self.t(self.message[0], **self.message[1]))
        skipped = self.report.get('skipped_local_matches', []) if self.report else []
        self.skipped_local.setText(self.t('Локальные решения сохранены · пропущено матчей: {count}', count=len(skipped)) if skipped else '')
        self.skipped_local.setToolTip(', '.join(str(row.get('match_id', '')) for row in skipped))
        self.skipped_local.setVisible(bool(skipped))
        self.choose_button.setEnabled(not self.busy and self.store is not None)
        self.import_final_button.setEnabled(not self.busy and self.store is not None)
        self.preview_button.setEnabled(not self.busy and bool(self.path.text()) and self.store is not None)
        self.apply_button.setEnabled(not self.busy and self.document is not None and self.report is not None and not conflicts)

    def retranslate(self):
        self.texts.update()
        self.render()
