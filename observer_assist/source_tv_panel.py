"""SourceTV connection and decoded roster in the manager."""

import json
from pathlib import Path
import re
from shutil import which
from time import monotonic, time_ns
from math import isfinite
from urllib.parse import urlsplit

from PySide6.QtCore import QProcess, QTimer, Signal
from PySide6.QtWidgets import (
    QAbstractItemView, QHBoxLayout, QLabel, QLineEdit, QPushButton, QTableWidget,
    QTableWidgetItem, QVBoxLayout, QWidget,
)


def _source_tv_directory():
    source = Path(__file__).resolve().parent / 'source_tv'
    if (source / 'node_modules' / '@deademx' / 'deadlock').is_dir():
        return source
    from .panorama_mount import _paper_source_assets
    assets = _paper_source_assets()
    if assets:
        installed = assets / '_internal' / 'observer_assist' / 'source_tv'
        if ((installed / 'node.exe').is_file() and (installed / 'reader.mjs').is_file()
                and (installed / 'node_modules' / '@deademx' / 'deadlock').is_dir()):
            return installed
    return source


SOURCE_TV = _source_tv_directory()


def _display(value):
    return '—' if value is None else str(value)


def node_executable():
    bundled = SOURCE_TV / 'node.exe'
    return str(bundled) if bundled.is_file() else which('node')


class SourceTvPanel(QWidget):
    connection_requested = Signal(bool)
    telemetry_changed = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._last_snapshot = None
        self._stopping = False
        self._terminal_record = False
        self._pending_source = None
        self._match_id = None
        self._source = None
        self._snapshot = None
        self._last_game_seconds = None
        self._retryable = False
        self._retry_attempt = 0
        self.retry_timer = QTimer(self, singleShot=True)
        self.retry_timer.timeout.connect(self._retry)
        self.process = QProcess(self)
        self.process.readyReadStandardOutput.connect(self._read_output)
        self.process.readyReadStandardError.connect(self.process.readAllStandardError)
        self.process.finished.connect(self._finished)
        self.process.errorOccurred.connect(self._process_error)
        self.timer = QTimer(self, interval=1000)
        self.timer.timeout.connect(self._update_age)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.connection = QWidget()
        controls = QVBoxLayout(self.connection)
        controls.setContentsMargins(0, 0, 0, 0)
        self.url = QLineEdit(placeholderText='ID матча или URL SourceTV')
        self.url.setAccessibleName('ID матча или URL SourceTV')
        self.connect_button = QPushButton('Подключить')
        self.connect_button.clicked.connect(self._connect_or_switch)
        self.url.returnPressed.connect(self._connect_or_switch)
        self.stop_button = QPushButton('Отключить')
        self.stop_button.setEnabled(False)
        self.stop_button.clicked.connect(self.stop)
        controls.addWidget(self.url)
        actions = QHBoxLayout()
        actions.addWidget(self.connect_button)
        actions.addWidget(self.stop_button)
        controls.addLayout(actions)
        layout.addWidget(self.connection)
        self.status = QLabel('Введите ID текущего матча или адрес трансляции.')
        self.status.setWordWrap(True)
        self.source_delay = QLabel()
        self.age = QLabel()
        layout.addWidget(self.status)
        layout.addWidget(self.source_delay)
        layout.addWidget(self.age)

        self.players = QTableWidget(0, 4)
        self.players.setHorizontalHeaderLabels(['Команда', 'Игрок', 'K / D / A', 'Стоимость сборки'])
        self.players.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.players.verticalHeader().hide()
        self.players.horizontalHeader().setStretchLastSection(True)
        self.players.setColumnWidth(0, 75)
        self.players.setColumnWidth(1, 160)
        self.players.setColumnWidth(3, 128)
        layout.addWidget(self.players)

    def _connect_or_switch(self):
        self.connection_requested.emit(True)
        source = self.url.text().strip()
        try:
            url = urlsplit(source)
            valid = bool(re.fullmatch(r'[0-9]{1,20}', source) or (url.scheme in ('http', 'https') and url.hostname))
        except ValueError:
            valid = False
        if not valid:
            self.status.setText('Введите числовой ID матча или HTTP(S) URL трансляции.')
            return
        self.retry_timer.stop()
        self._retry_attempt = 0
        self._last_game_seconds = None
        self._source = source
        if self.process.state() != QProcess.ProcessState.NotRunning:
            self._pending_source = source
            self._stopping = True
            self._clear_players()
            self.source_delay.clear()
            self.status.setText('Переключаю источник SourceTV…')
            self.process.kill()
            return
        self._start(source)

    def _start(self, source):
        self._source = source
        node = node_executable()
        if not node:
            self.status.setText('Для модуля SourceTV нужен Node.js 22 или новее.')
            return
        if not (SOURCE_TV / 'node_modules' / '@deademx' / 'deadlock').is_dir():
            self.status.setText('Установите парсер по инструкции в README и повторите подключение.')
            return
        self._stopping = False
        self._terminal_record = False
        self._retryable = False
        self._clear_players()
        self.source_delay.clear()
        match = re.search(r'/([0-9]{1,20})(?:_[0-9]+)?/?(?:sync)?$',urlsplit(source).path)
        self._match_id = source if source.isascii() and source.isdecimal() else match[1] if match else None
        if self._match_id:
            self.status.setText(f'Ищу трансляцию матча {self._match_id}…')
        else:
            self.status.setText('Подключаюсь к SourceTV…')
        self.connect_button.setText('Переключить')
        self.stop_button.setEnabled(True)
        self.process.start(node, [str(SOURCE_TV / 'reader.mjs'), source])

    def _read_output(self):
        while self.process.canReadLine():
            line = bytes(self.process.readLine())
            if self._stopping:
                continue
            try:
                record = json.loads(line)
            except ValueError:
                continue
            self.consume(record)

    def consume(self, record):
        kind = record.get('type')
        if kind == 'sync':
            segment_lag = record.get('segmentLagSeconds')
            seconds = record.get('delaySeconds') if segment_lag is None else segment_lag
            label = 'Задержка по данным SourceTV' if segment_lag is None else 'Отставание от последнего тика SourceTV'
            delay = '—' if seconds is None else f'{seconds:.1f} с'.replace('.', ',')
            self.source_delay.setText(f'{label} · {delay}')
            if self._last_snapshot is None:
                self.status.setText('Трансляция найдена, ждём данные игроков.')
        elif kind == 'snapshot':
            rows = record.get('players')
            if not isinstance(rows,list) or not rows or len(rows)>12 or any(not isinstance(p,dict) for p in rows):
                return
            mid=str(record.get('matchId') or '')
            valid_id=bool(re.fullmatch(r'[1-9][0-9]{0,19}',mid))
            if self._match_id and valid_id and mid!=self._match_id:return
            seconds=record.get('gameSeconds')
            valid_clock=type(seconds) in (int,float) and isfinite(seconds) and seconds>=0
            if valid_id and valid_clock:
                if self._last_game_seconds is not None and seconds<self._last_game_seconds:return
                self._match_id=mid
                self._last_game_seconds=seconds
            self._retry_attempt=0
            self.players.setRowCount(len(rows))
            for index, player in enumerate(rows):
                kda = ' / '.join(_display(player.get(key)) for key in ('kills', 'deaths', 'assists'))
                values = (player.get('team'), player.get('name') or None, kda, player.get('netWorth'))
                for column, value in enumerate(values):
                    self.players.setItem(index, column, QTableWidgetItem(_display(value)))
            self._last_snapshot = monotonic()
            if valid_id and valid_clock and self._source and all(
                    p.get('team') in (2,3) and isinstance(p.get('name'),str) and p['name'].strip() for p in rows
                    ) and all(sum(p['team']==side for p in rows)<=6 for side in (2,3)):
                from stat_manager.source_tv import match_snapshot
                snapshot=match_snapshot(mid,record)
                # SourceTV has measured counters, but no native camera slots.
                # It must never impersonate an active native Panorama match.
                for team in snapshot['teams']:
                    for row in team['players']:
                        account=row.pop('accountId',None)
                        if account:row['_accountId']=account
                self._snapshot={**snapshot,'sampledAt':time_ns()//1_000_000,'kdaSource':'sourcetv'}
                self.telemetry_changed.emit(self._snapshot)
            match = f'Матч {self._match_id} · ' if self._match_id else ''
            self.status.setText(f'{match}Получены данные игроков · {len(rows)}')
            self._update_age()
            if not self.timer.isActive():
                self.timer.start()
        elif kind in ('error', 'end'):
            self._terminal_record = True
            self._retryable = kind=='error' and record.get('retryable') is True
            self._clear_players()
            self.status.setText(record.get('message') or 'Поток SourceTV завершён.')

    def _update_age(self):
        if self._last_snapshot is None:
            return
        seconds = round(monotonic() - self._last_snapshot)
        self.age.setText(f'С последнего обновления · {seconds} с')
        if seconds >= 10:
            self.status.setText('Данные игроков не обновляются.')
            self._clear_snapshot()

    def current_snapshot(self):
        if self._last_snapshot is None or monotonic()-self._last_snapshot>=10:return None
        return self._snapshot

    def _clear_snapshot(self):
        if self._snapshot is not None:
            self._snapshot=None
            self.telemetry_changed.emit(None)

    def _clear_players(self):
        self._clear_snapshot()
        self._last_snapshot = None
        self.players.setRowCount(0)
        self.timer.stop()
        self.age.clear()

    def stop(self):
        self.retry_timer.stop()
        self._source = None
        self._last_game_seconds = None
        self._stopping = True
        self._pending_source = None
        self._match_id = None
        self._clear_players()
        self.source_delay.clear()
        self.status.setText('SourceTV отключён.')
        if self.process.state() != QProcess.ProcessState.NotRunning:
            self.process.kill()
        else:self._reset_controls()

    def _reset_controls(self):
        self.connect_button.setText('Подключить')
        self.stop_button.setEnabled(False)

    def _finished(self, exit_code, exit_status):
        self._read_output()
        self._reset_controls()
        if self._pending_source is not None:
            source, self._pending_source = self._pending_source, None
            self._start(source)
            return
        if self._stopping:return
        if self._source and (self._retryable or not self._terminal_record and exit_code) and self._retry_attempt<5:
            delay=(2,4,8,15,30)[self._retry_attempt]
            self._retry_attempt+=1
            self._clear_players()
            self.status.setText(f'Связь с SourceTV прервана. Повторное подключение через {delay} с…')
            self.connect_button.setText('Переключить')
            self.stop_button.setEnabled(True)
            self.retry_timer.start(delay*1000)
            return
        if self._terminal_record:return
        self._clear_players()
        if exit_code or exit_status == QProcess.ExitStatus.CrashExit:
            self.status.setText('Чтение SourceTV прервано. Проверьте поток и повторите подключение.')
        else:
            self.status.setText('Поток SourceTV завершён.')

    def _retry(self):
        if self._source and not self._stopping and self.process.state()==QProcess.ProcessState.NotRunning:
            self._start(self._source)

    def _process_error(self, error):
        if error == QProcess.ProcessError.FailedToStart:
            self._pending_source = None
            self._source=None
            self.retry_timer.stop()
            self._reset_controls()
            self.status.setText('Не удалось запустить Node.js.')
