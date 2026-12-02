"""Tournament operator workspace; peer snapshots never write to the local store."""
import sqlite3

from PySide6.QtCore import Signal, QSignalBlocker, QTimer, Qt
from PySide6.QtWidgets import (QComboBox, QFormLayout, QGroupBox, QHBoxLayout, QLabel,
                               QLineEdit, QListWidget, QMessageBox, QPushButton, QVBoxLayout, QWidget)

from .tournaments import TournamentHistory, validate_tournament
from .i18n_qt import USER_TEXT_ROLE
from .tournament_result_sync import TournamentResultService


class TournamentPanel(QWidget):
    changed = Signal()
    remote_result = Signal()

    def __init__(self, store, settings, current_match, parent=None):
        super().__init__(parent)
        self.store, self.settings, self.current_match = store, settings, current_match
        self._slave = False
        self._remote = None
        self.history = TournamentHistory(None)
        self.result_service = TournamentResultService(store, self.remote_result.emit)
        self.remote_result.connect(self._remote_result, Qt.ConnectionType.QueuedConnection)
        layout = QVBoxLayout(self)
        tournament = QGroupBox('Турнир')
        form = QFormLayout(tournament)
        self.tournament = QComboBox()
        form.addRow('Активный турнир', self.tournament)
        self.name = QLineEdit(placeholderText='Название нового турнира')
        self.create = QPushButton('Создать турнир')
        self.create.clicked.connect(self._create)
        form.addRow(self.name, self.create)
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        form.addRow(self.summary)
        layout.addWidget(tournament)

        roster = QGroupBox('Команды и составы')
        form = QFormLayout(roster)
        self.team_name = QLineEdit(placeholderText='Название команды')
        self.add_team = QPushButton('Добавить команду')
        self.add_team.clicked.connect(self._add_team)
        form.addRow(self.team_name, self.add_team)
        self.team = QComboBox()
        form.addRow('Команда', self.team)
        self.players = QListWidget()
        self.players.setMinimumHeight(90)
        self.players.setMaximumHeight(180)
        form.addRow(self.players)
        self.player_name = QLineEdit(placeholderText='Игровой ник')
        self.player_account = QLineEdit(placeholderText='Необязательно: Steam Account ID / SteamID64')
        self.add_player = QPushButton('Добавить игрока')
        self.add_player.clicked.connect(self._add_player)
        form.addRow('Ник', self.player_name)
        form.addRow('Steam ID', self.player_account)
        form.addRow(self.add_player)
        layout.addWidget(roster)

        match = QGroupBox('Результат текущего матча')
        form = QFormLayout(match)
        self.amber, self.sapphire = QComboBox(), QComboBox()
        form.addRow('Янтарные', self.amber)
        form.addRow('Сапфировые', self.sapphire)
        self.winner = QComboBox()
        self.winner.addItem('Выберите победителя', None)
        form.addRow('Победитель', self.winner)
        self.current = QLabel('Нет данных текущего матча')
        self.current.setWordWrap(True)
        form.addRow(self.current)
        self.record = QPushButton('Подтвердить и сохранить результат')
        self.record.setObjectName('primary')
        self.record.clicked.connect(self._record)
        form.addRow(self.record)
        hint = QLabel('Сохраните результат после окончания матча, пока данные ещё доступны. '
                      'Запись учитывается только в выбранном турнире. Для каждого ID — одна запись.')
        hint.setWordWrap(True)
        form.addRow(hint)
        self.matches = QListWidget()
        self.matches.setMinimumHeight(90)
        self.matches.setMaximumHeight(180)
        form.addRow('Сыгранные матчи', self.matches)
        layout.addWidget(match)
        self.status = QLabel()
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self._editors = (self.tournament, self.name, self.create, self.team_name, self.add_team,
                         self.player_name, self.player_account, self.add_player, self.amber, self.sapphire,
                         self.winner, self.record)
        self.tournament.currentIndexChanged.connect(self._select)
        self.team.currentIndexChanged.connect(self._show_players)
        self.amber.currentIndexChanged.connect(self._select_sides)
        self.sapphire.currentIndexChanged.connect(self._select_sides)
        self._timer = QTimer(self, interval=500)
        self._timer.timeout.connect(self._refresh_match)
        self._timer.start()
        self._refresh_local()

    @staticmethod
    def _fill(combo, rows, selected, placeholder):
        with QSignalBlocker(combo):
            combo.clear()
            combo.addItem(placeholder, None)
            for ident, name in rows:
                combo.addItem(name, ident)
                combo.setItemData(combo.count() - 1, True, USER_TEXT_ROLE)
            combo.setCurrentIndex(max(0, combo.findData(selected)))

    def _refresh_local(self):
        ident = self.settings.value('tournament/active', '', type=str)
        self._fill(self.tournament, self.store.list(), ident, 'Нет активного турнира')
        self._display(self.store.get(self.tournament.currentData()),
                      self.settings.value('tournament/amber', '', type=str),
                      self.settings.value('tournament/sapphire', '', type=str))

    def _display(self, data, amber=None, sapphire=None):
        rows = [(t['id'], t['name']) for t in data['teams']] if data else []
        self._fill(self.team, rows, self.team.currentData(), 'Выберите команду')
        self._fill(self.amber, rows, amber, 'Выберите команду')
        self._fill(self.sapphire, rows, sapphire, 'Выберите команду')
        self.history = TournamentHistory(data, self.amber.currentData(), self.sapphire.currentData())
        self._refresh_winner()
        self._show_players()
        self.matches.clear()
        names = dict(rows)
        for m in data['matches'] if data else []:
            winner = names[m['left' if m['winner'] == 2 else 'right']]
            self.matches.addItem(f"#{m['id']} · {names[m['left']]} — {names[m['right']]} · {winner}")
        self.summary.setText(f"{data['name']} · {len(rows)} команд · {len(data['matches'])} матчей" if data else
                             'Нет активного турнира. История игроков не отображается.')
        self._refresh_match()
        self.changed.emit()

    def _select(self):
        if self._slave:
            return
        self.winner.setCurrentIndex(0)
        self.settings.setValue('tournament/active', self.tournament.currentData() or '')
        self.settings.remove('tournament/amber')
        self.settings.remove('tournament/sapphire')
        self._display(self.store.get(self.tournament.currentData()))

    def _select_sides(self):
        if self._slave:
            return
        left, right = self.amber.currentData(), self.sapphire.currentData()
        self.settings.setValue('tournament/amber', left or '')
        self.settings.setValue('tournament/sapphire', right or '')
        self.history = TournamentHistory(self.history.data, left, right)
        self._refresh_winner()
        self._refresh_match()
        self.changed.emit()

    def _refresh_winner(self):
        selected = self.winner.currentData()
        rows = [(side, combo.currentText()) for side, combo in ((2, self.amber), (3, self.sapphire))
                if combo.currentData()]
        self._fill(self.winner, rows, selected, 'Выберите победителя')

    def _remote_result(self):
        if not self._slave:
            self._refresh_local()
            self.status.setText('Подтверждённый результат DSM сохранён в турнире.')

    def _show_players(self):
        self.players.clear()
        data = self.history.data
        for team in data['teams'] if data else []:
            if team['id'] == self.team.currentData():
                for p in team['players']:
                    self.players.addItem(p['name'] + (f" · {p['accountId']}" if p['accountId'] else ''))

    def _action(self, operation):
        if self._slave:
            return False
        try:
            operation()
        except (OSError, ValueError, sqlite3.Error) as exc:
            self.status.setText(str(exc))
            return False
        self.status.clear()
        self._refresh_local()
        return True

    def _create(self):
        def create():
            ident = self.store.create(self.name.text())
            self.settings.setValue('tournament/active', ident)
            self.settings.remove('tournament/amber')
            self.settings.remove('tournament/sapphire')
        if self._action(create):
            self.name.clear()

    def _add_team(self):
        if self._action(lambda: self.store.add_team(self.tournament.currentData(), self.team_name.text())):
            self.team_name.clear()

    def _add_player(self):
        if self._action(lambda: self.store.add_player(self.tournament.currentData(), self.team.currentData(),
                                                     self.player_name.text(), self.player_account.text())):
            self.player_name.clear(); self.player_account.clear()

    def _refresh_match(self):
        snap = self.current_match() or {}
        ident = snap.get('matchId')
        self.result_service.set_context(None if self._slave else self.history.data, self.history.left, self.history.right, ident)
        self.current.setText(f"ID матча {ident} · {snap.get('gameClock') or '—'}" if ident else 'Нет данных текущего матча')
        self.record.setEnabled(bool(not self._slave and self.history.data and ident and snap.get('teams')))

    def _record(self):
        snap = self.current_match() or {}
        ident, winner = snap.get('matchId'), self.winner.currentData()
        left, right = self.amber.currentData(), self.sapphire.currentData()
        if not ident or not winner or not left or not right or left == right:
            self.status.setText('Выберите команды, победителя и дождитесь данных матча.')
            return
        if QMessageBox.question(self, 'Записать результат',
                                f'Подтвердить, что матч #{ident} завершён и его результат верен?') != QMessageBox.StandardButton.Yes:
            return
        if self._action(lambda: self.store.record(self.tournament.currentData(), left, right, winner, snap)):
            self.winner.setCurrentIndex(0)
            self.status.setText(f'Матч #{ident} сохранён в турнире.')

    def shared_state(self):
        return {'tournament': self.history.data, 'amber': self.history.left, 'sapphire': self.history.right}

    def set_slave(self, enabled):
        if self._slave == enabled:
            return
        self._slave = enabled
        for editor in self._editors:
            editor.setEnabled(not enabled)
        if enabled:
            self.apply_shared({'tournament': None, 'amber': None, 'sapphire': None})
        else:
            self._remote = None
            self._refresh_local()

    def apply_shared(self, state):
        if not self._slave:
            return
        data = validate_tournament(state.get('tournament'))
        amber, sapphire = state.get('amber'), state.get('sapphire')
        valid = {t['id'] for t in data['teams']} if data else set()
        if any(item is not None and item not in valid for item in (amber, sapphire)):
            raise ValueError('Некорректные команды Main.')
        self._remote = data
        self._fill(self.tournament, [(data['id'], data['name'])] if data else [], data['id'] if data else None,
                   'Ожидаю турнир Main')
        self._display(data, amber, sapphire)

    def stop(self):
        self._timer.stop()
        self.result_service.set_context(None, None, None, None)
