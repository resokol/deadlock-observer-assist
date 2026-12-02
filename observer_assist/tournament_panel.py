"""Tournament operator workspace; peer snapshots never write to the local store."""
import sqlite3
from base64 import b64decode, b64encode
from pathlib import Path

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, Signal, QSignalBlocker, QSize, QTimer, Qt
from PySide6.QtGui import QImage, QImageReader, QPainter, QPixmap
from PySide6.QtWidgets import (QComboBox, QFileDialog, QFormLayout, QGroupBox, QHBoxLayout,
                               QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem,
                               QMessageBox, QPushButton, QVBoxLayout, QWidget)

from .tournaments import (LOGO_PREFIX, MAX_LOGO_BYTES, MAX_LOGO_DIMENSION, TournamentHistory,
                          can_import_match, validate_team_logo, validate_tournament)
from .i18n_qt import USER_TEXT_ROLE, ui_text
from .tournament_result_sync import TournamentResultService


def read_team_logo(path):
    """Decode a local raster logo and emit a tiny metadata-free PNG for storage."""
    filename = Path(path)
    if filename.stat().st_size > 8 * 1024 * 1024:
        raise ValueError('Файл логотипа больше 8 МБ.')
    reader = QImageReader(str(filename))
    reader.setDecideFormatFromContent(True)
    if not reader.canRead() or bytes(reader.format()).lower() not in {b'png', b'jpeg', b'jpg', b'webp', b'bmp'}:
        raise ValueError('Выберите изображение PNG, JPEG, WEBP или BMP.')
    size = reader.size()
    if not 1 <= size.width() <= 4096 or not 1 <= size.height() <= 4096:
        raise ValueError('Размер изображения логотипа должен быть не больше 4096 × 4096.')
    reader.setAutoTransform(True)
    image = reader.read()
    if image.isNull():
        raise ValueError('Не удалось открыть логотип команды.')
    for edge in (MAX_LOGO_DIMENSION, 96, 64, 48, 32):
        scaled = image
        if max(image.width(), image.height()) > edge:
            scaled = image.scaled(QSize(edge, edge), Qt.AspectRatioMode.KeepAspectRatio,
                                  Qt.TransformationMode.SmoothTransformation)
        normalized = QImage(scaled.size(), QImage.Format.Format_RGBA8888)
        normalized.fill(Qt.GlobalColor.transparent)
        painter = QPainter(normalized)
        try:
            painter.drawImage(0, 0, scaled)
        finally:
            painter.end()
        payload = QByteArray()
        buffer = QBuffer(payload)
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        saved = normalized.save(buffer, 'PNG')
        buffer.close()
        if saved and len(payload) <= MAX_LOGO_BYTES:
            return validate_team_logo(LOGO_PREFIX + b64encode(bytes(payload)).decode('ascii'))
    raise ValueError('Не удалось подготовить компактный логотип команды.')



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
        self.import_players = QPushButton('Добавить игроков из текущего матча')
        self.import_players.setToolTip('Создаёт недостающие команды и добавляет текущие составы по сторонам. '
                                       'Выбранные команды сохраняются, если их составы совпадают.')
        self.import_players.clicked.connect(self._import_match)
        form.addRow(self.import_players)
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
        self.rename_team = QPushButton('Переименовать команду')
        self.rename_team.clicked.connect(self._rename_team)
        form.addRow(self.rename_team)
        self.logo_preview = QLabel()
        self.logo_preview.setFixedSize(48, 48)
        self.logo_preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.logo_preview.setToolTip('Логотип выбранной команды')
        logo_actions = QHBoxLayout()
        logo_actions.addWidget(self.logo_preview)
        self.upload_logo = QPushButton('Загрузить / заменить логотип')
        self.upload_logo.clicked.connect(self._upload_logo)
        logo_actions.addWidget(self.upload_logo)
        self.clear_logo = QPushButton('Убрать логотип')
        self.clear_logo.clicked.connect(self._clear_logo)
        logo_actions.addWidget(self.clear_logo)
        form.addRow(logo_actions)
        self.players = QListWidget()
        self.players.setMinimumHeight(90)
        self.players.setMaximumHeight(180)
        form.addRow(self.players)
        self.edit_nickname = QPushButton('Изменить эфирный ник игрока')
        self.edit_nickname.setToolTip('Игровой ник и Steam ID остаются без изменений. '
                                      'Пустой эфирный ник возвращает исходное имя.')
        self.edit_nickname.clicked.connect(self._edit_nickname)
        form.addRow(self.edit_nickname)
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
                         self.winner, self.record, self.import_players, self.rename_team,
                         self.upload_logo, self.clear_logo, self.edit_nickname)
        self.tournament.currentIndexChanged.connect(self._select)
        self.team.currentIndexChanged.connect(self._show_players)
        self.players.currentItemChanged.connect(self._refresh_controls)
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
            combo.addItem(ui_text(combo, placeholder), None)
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
        self._fill(self.team, rows, self.team.currentData() or amber, 'Выберите команду')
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
        summary = (ui_text(self, '{name} · {teams} команд · {matches} матчей',
                           name=data['name'], teams=len(rows), matches=len(data['matches'])) if data else
                   ui_text(self, 'Нет активного турнира. История игроков не отображается.'))
        if self.summary.text() != summary:
            self.summary.setText(summary)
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
            self.status.setText(ui_text(self, 'Подтверждённый результат DSM сохранён в турнире.'))

    def _selected_team(self):
        return next((t for t in self.history.data['teams'] if t['id'] == self.team.currentData()), None) if self.history.data else None

    def _selected_player(self):
        item = self.players.currentItem()
        team = self._selected_team()
        ident = item.data(Qt.ItemDataRole.UserRole) if item else None
        return next((p for p in team['players'] if p['id'] == ident), None) if team and ident else None

    def _refresh_controls(self, *_):
        team = self._selected_team()
        available = not self._slave and team is not None
        self.rename_team.setEnabled(available)
        self.upload_logo.setEnabled(available)
        self.clear_logo.setEnabled(bool(available and team.get('logo')))
        self.edit_nickname.setEnabled(bool(available and self._selected_player()))

    def _show_players(self):
        selected = self.players.currentItem()
        ident = selected.data(Qt.ItemDataRole.UserRole) if selected else None
        self.players.clear()
        team = self._selected_team()
        if team:
            for p in team['players']:
                display = p.get('displayName')
                label = f"{display} ({p['name']})" if display else p['name']
                item = QListWidgetItem(label + (f" · {p['accountId']}" if p['accountId'] else ''))
                item.setData(Qt.ItemDataRole.UserRole, p['id'])
                self.players.addItem(item)
                if p['id'] == ident:
                    self.players.setCurrentItem(item)
        self.logo_preview.clear()
        logo = team.get('logo') if team else None
        if logo:
            try:
                validate_team_logo(logo)
                pixmap = QPixmap()
                if pixmap.loadFromData(b64decode(logo[len(LOGO_PREFIX):]), 'PNG'):
                    self.logo_preview.setPixmap(pixmap.scaled(self.logo_preview.size(), Qt.AspectRatioMode.KeepAspectRatio,
                                                              Qt.TransformationMode.SmoothTransformation))
            except ValueError:
                pass
        self._refresh_controls()

    def _import_match(self):
        if self._slave:
            return
        snapshot = self.current_match()
        count = 0
        def operation():
            nonlocal count
            left, right, count = self.store.import_match(self.tournament.currentData(), snapshot,
                                                         left=self.amber.currentData(), right=self.sapphire.currentData())
            self.settings.setValue('tournament/amber', left)
            self.settings.setValue('tournament/sapphire', right)
            self.winner.setCurrentIndex(0)
        if self._action(operation):
            self.status.setText(ui_text(self, 'Новые игроки из матча: {count}.', count=count))

    def _rename_team(self):
        team = self._selected_team()
        if self._slave or team is None:
            return
        name, accepted = QInputDialog.getText(self, ui_text(self, 'Переименовать команду'),
                                               ui_text(self, 'Новое название команды'), text=team['name'])
        if accepted:
            self._action(lambda: self.store.rename_team(self.tournament.currentData(), team['id'], name))

    def _edit_nickname(self):
        team, player = self._selected_team(), self._selected_player()
        if self._slave or team is None or player is None:
            return
        nickname, accepted = QInputDialog.getText(self, ui_text(self, 'Изменить эфирный ник игрока'),
                                                   ui_text(self, 'Эфирный ник (пусто — исходный игровой ник)'),
                                                   text=player.get('displayName', player['name']))
        if accepted:
            self._action(lambda: self.store.set_player_nickname(self.tournament.currentData(), team['id'], player['id'],
                                                                 nickname))

    def _upload_logo(self):
        team = self._selected_team()
        if self._slave or team is None:
            return
        filename, _ = QFileDialog.getOpenFileName(self, ui_text(self, 'Логотип команды'), '',
                                                  ui_text(self, 'Изображения (*.png *.jpg *.jpeg *.webp *.bmp)'))
        if filename:
            self._action(lambda: self.store.set_team_logo(self.tournament.currentData(), team['id'], read_team_logo(filename)))

    def _clear_logo(self):
        team = self._selected_team()
        if self._slave or team is None:
            return
        self._action(lambda: self.store.set_team_logo(self.tournament.currentData(), team['id'], None))

    def _action(self, operation):
        if self._slave:
            return False
        try:
            operation()
        except (OSError, ValueError, sqlite3.Error) as exc:
            self.status.setText(ui_text(self, str(exc)))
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
        text = (ui_text(self, 'ID матча {match_id} · {clock}', match_id=ident, clock=snap.get('gameClock') or '—')
                if ident else ui_text(self, 'Нет данных текущего матча'))
        if self.current.text() != text:
            self.current.setText(text)
        self.record.setEnabled(bool(not self._slave and self.history.data and ident and snap.get('teams')))
        self.import_players.setEnabled(bool(not self._slave and self.history.data and can_import_match(snap)))

    def _record(self):
        snap = self.current_match() or {}
        ident, winner = snap.get('matchId'), self.winner.currentData()
        left, right = self.amber.currentData(), self.sapphire.currentData()
        if not ident or not winner or not left or not right or left == right:
            self.status.setText(ui_text(self, 'Выберите команды, победителя и дождитесь данных матча.'))
            return
        if QMessageBox.question(self, ui_text(self, 'Записать результат'),
                                ui_text(self, 'Подтвердить, что матч #{id} завершён и его результат верен?', id=ident)) != QMessageBox.StandardButton.Yes:
            return
        if self._action(lambda: self.store.record(self.tournament.currentData(), left, right, winner, snap)):
            self.winner.setCurrentIndex(0)
            self.status.setText(ui_text(self, 'Матч #{id} сохранён в турнире.', id=ident))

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
