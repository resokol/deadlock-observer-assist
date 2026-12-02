"""Local archive viewer and comparison-ready JSON export."""
from datetime import datetime
import json
from pathlib import Path
import sqlite3

from PySide6.QtCore import QIODevice, QSaveFile, Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QAbstractItemView, QDialog, QFileDialog, QHBoxLayout, QLabel, QPushButton,
    QTableWidget, QTableWidgetItem, QVBoxLayout,
)

from .i18n_qt import ui_text


class MatchHistoryDialog(QDialog):
    def __init__(self, backup, parent=None):
        super().__init__(parent)
        self.backup = backup
        self.setWindowTitle(ui_text(self, 'Резервная история матчей'))
        self.resize(750, 410)
        layout = QVBoxLayout(self)
        description = QLabel(ui_text(self, 'Резервная копия хранится локально без автоудаления. История не подменяет текущий матч.'))
        description.setWordWrap(True)
        layout.addWidget(description)
        path = QLabel(str(backup.path))
        path.setTextFormat(Qt.TextFormat.PlainText)
        path.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        path.setWordWrap(True)
        layout.addWidget(path)
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels([ui_text(self, label) for label in
            ('ID матча', 'Последние данные', 'Время матча', 'Игроки', 'Результат')])
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.verticalHeader().setVisible(False)
        layout.addWidget(self.table, 1)
        controls = QHBoxLayout()
        refresh = QPushButton(ui_text(self, 'Обновить историю'))
        refresh.clicked.connect(self.refresh)
        controls.addWidget(refresh)
        self.export = QPushButton(ui_text(self, 'Сохранить матч в JSON…'))
        self.export.clicked.connect(self.save_match)
        self.table.itemSelectionChanged.connect(self._selection)
        controls.addWidget(self.export)
        folder = QPushButton(ui_text(self, 'Открыть папку базы'))
        folder.clicked.connect(self.open_folder)
        controls.addWidget(folder)
        controls.addStretch(1)
        close = QPushButton(ui_text(self, 'Закрыть'))
        close.clicked.connect(self.accept)
        controls.addWidget(close)
        layout.addLayout(controls)
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.status)
        self.refresh()

    def _status(self, error=''):
        self.status.setText(error or self.backup.error or '')

    def refresh(self):
        selected = self.selected_match_id()
        try:
            rows = self.backup.matches()
        except (OSError, sqlite3.Error) as error:
            self._status(str(error))
            return
        self.table.setRowCount(len(rows))
        selected_row = None
        for index, row in enumerate(rows):
            duration = row['duration_seconds']
            if duration is None:
                clock = '—'
            else:
                minutes, seconds = divmod(int(duration), 60)
                clock = f'{minutes:02}:{seconds:02}'
            if row['final'] and row['winning_side'] in (2, 3):
                result = 'Янтарные' if row['winning_side'] == 2 else 'Сапфировые'
            else:
                result = 'Матч завершён, победитель неизвестен' if row['final'] else 'Не подтверждён'
            values = (row['match_id'], datetime.fromtimestamp(row['last_observed']).strftime('%Y-%m-%d %H:%M:%S'),
                      clock, row['players'], ui_text(self, result))
            for column, value in enumerate(values):
                self.table.setItem(index, column, QTableWidgetItem(str(value)))
            if row['match_id'] == selected:
                selected_row = index
        self.table.resizeColumnsToContents()
        if selected_row is not None:
            self.table.selectRow(selected_row)
        elif rows:
            self.table.selectRow(0)
        self._selection()
        self._status()

    def selected_match_id(self):
        item = self.table.item(self.table.currentRow(), 0)
        return item.text() if item else None

    def _selection(self):
        self.export.setEnabled(self.selected_match_id() is not None)

    def save_match(self):
        ident = self.selected_match_id()
        if not ident:
            return
        path, _ = QFileDialog.getSaveFileName(self, ui_text(self, 'Сохранить матч в JSON…'),
                                              f'HUD-match-{ident}.json', 'JSON (*.json)')
        if not path:
            return
        try:
            record = self.backup.match(ident)
            if not record:
                raise ValueError(ui_text(self, 'Матч не найден.'))
            destination = QSaveFile(str(Path(path)))
            if not destination.open(QIODevice.OpenModeFlag.WriteOnly):
                raise OSError(destination.errorString())
            payload = json.dumps(record, ensure_ascii=False, allow_nan=False, indent=2).encode('utf-8')
            if destination.write(payload) != len(payload) or not destination.commit():
                raise OSError(destination.errorString())
            self._status(ui_text(self, 'Резервная копия матча сохранена.'))
        except (OSError, sqlite3.Error, ValueError) as error:
            self._status(str(error))

    def open_folder(self):
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.backup.path.parent))):
            self._status(ui_text(self, 'Не удалось открыть папку.'))
