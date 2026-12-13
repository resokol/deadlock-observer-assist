"""Tournament operator workspace; peer snapshots never write to the local store."""
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from base64 import b64decode, b64encode
from pathlib import Path

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, Signal, QSignalBlocker, QSize, QTimer, Qt
from PySide6.QtGui import QImage, QImageReader, QPainter, QPixmap
from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QGroupBox, QHBoxLayout,
                               QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem,
                               QMessageBox, QPushButton, QSpinBox, QVBoxLayout, QWidget)

from .tournaments import (LOGO_PREFIX, MAX_LOGO_BYTES, MAX_LOGO_DIMENSION, ArchivedRosterError,
                          RosterTransferError, RosterIdentityError, UnregisteredMatchPlayer, TournamentHistory,
                          DEFAULT_NICKNAME_SCALE, MIN_NICKNAME_SCALE, MAX_NICKNAME_SCALE,
                          can_import_match, import_match_issue, validate_team_logo, validate_tournament, _account, _name, _observed_account)
from .steam_profiles import lookup_steam_nickname
from .i18n_qt import USER_TEXT_ROLE, ui_text
from .tournament_result_sync import TournamentResultService
from .match_lifecycle import bound_final
from time import monotonic


def read_team_logo(path):
    """Decode a local raster logo and emit a bounded, full-resolution metadata-free PNG."""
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
    scaled = image
    if max(image.width(), image.height()) > MAX_LOGO_DIMENSION:
        scaled = image.scaled(QSize(MAX_LOGO_DIMENSION, MAX_LOGO_DIMENSION), Qt.AspectRatioMode.KeepAspectRatio,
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
    dsm_history_changed = Signal(object)
    remote_result = Signal()
    remote_failure = Signal()
    profile_result = Signal(object)
    dsm_lan_result = Signal(object)

    def __init__(self, store, settings, current_match, parent=None, *, recover_match=None, recover_final=None):
        super().__init__(parent)
        self.store, self.settings, self.current_match = store, settings, current_match
        self.recover_match = recover_match
        self.recover_final = recover_final
        self._team_recorded = set()
        self._recovered = None
        self._slave = False
        self._remote = None
        self._import_status_match = None
        self._sheet_match_probe = None
        self._auto_pending = settings.value("tournament/autoPending", {})
        if not isinstance(self._auto_pending, dict):
            self._auto_pending = {}
        self._auto_done = set(settings.value("tournament/autoDone", [], type=list))
        self._auto_retry_at = 0.0
        self._auto_saving = False
        self._profile_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix='steam-profile')
        self._profile_generation = 0
        self._profile_closed = False
        self._profile_latest = None
        self._profile_pending = set()
        self.profile_result.connect(self._apply_profile_name, Qt.ConnectionType.QueuedConnection)
        self._dsm_executor=ThreadPoolExecutor(max_workers=1,thread_name_prefix='dsm-history')
        self._dsm_generation=0
        self._dsm_pending=False
        self._dsm_closed=False
        self._dsm_url=self.settings.value('tournament/dsmHistoryUrl','',type=str)
        self._dsm_timer=QTimer(self,interval=20_000)
        self._dsm_timer.timeout.connect(self._poll_dsm_history)
        self.dsm_lan_result.connect(self._apply_dsm_lan,Qt.ConnectionType.QueuedConnection)
        self.history = TournamentHistory(None)
        self.result_service = TournamentResultService(store, self.remote_result.emit, self.remote_failure.emit)
        self.remote_result.connect(self._remote_result, Qt.ConnectionType.QueuedConnection)
        self.remote_failure.connect(self._remote_failure, Qt.ConnectionType.QueuedConnection)
        layout = QVBoxLayout(self)
        tournament = QGroupBox('Активный турнир')
        self.tournament_box = tournament
        form = QFormLayout(tournament)
        self._tournament_form=form
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        self.tournament = QComboBox()
        form.addRow('Активный турнир', self.tournament)
        self.name = QLineEdit(placeholderText='Название нового турнира')
        self.create = QPushButton('Создать турнир')
        self.create.clicked.connect(self._create)
        entry_row = QHBoxLayout()
        entry_row.addWidget(self.name, 1)
        entry_row.addWidget(self.create)
        form.addRow(entry_row)
        self._legacy_tournament_row=entry_row
        self.win_points, self.loss_points = QSpinBox(), QSpinBox()
        for field, caption in ((self.win_points, 'Очки за победу в серии'), (self.loss_points, 'Очки за поражение в серии')):
            field.setRange(-(2**31), 2**31-1)
            field.setKeyboardTracking(False)
            field.editingFinished.connect(self._save_series_points)
            form.addRow(caption, field)
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        form.addRow(self.summary)
        layout.addWidget(tournament)
        self.dsm_panel = QGroupBox('Stat Manager')
        form = QFormLayout(self.dsm_panel)
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        self.dsm_lan_connect=QPushButton('Подключить Stat Manager по LAN…')
        self.dsm_lan_connect.clicked.connect(self._configure_dsm_lan)
        form.addRow(self.dsm_lan_connect)
        self.dsm_history_load = QPushButton('Загрузить сводку DSM для Alt+2/3/7…')
        self.dsm_history_load.clicked.connect(self._load_dsm_history)
        self.dsm_history_clear = QPushButton('Вернуть локальную историю HUD')
        self.dsm_history_clear.clicked.connect(self._clear_dsm_history)
        self.dsm_history_clear.setEnabled(False)
        self.dsm_history_status = QLabel()
        self.dsm_history_status.setWordWrap(True)
        self.dsm_history_status.setTextFormat(Qt.TextFormat.PlainText)
        self.dsm_history = None
        form.addRow(self.dsm_history_load, self.dsm_history_clear)
        form.addRow(self.dsm_history_status)
        # DSM settings are mounted in Data by HUD Manager.
        layout.addWidget(self.dsm_panel)

        roster = QGroupBox('Состав активного турнира')
        self.roster_box = roster
        form = QFormLayout(roster)
        self._roster_form=form
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        self.team_name = QLineEdit(placeholderText='Название команды')
        self.add_team = QPushButton('Добавить команду')
        self.add_team.setToolTip('Восстановите удалённую команду, повторно добавив её с прежним названием.')
        self.add_team.clicked.connect(self._add_team)
        entry_row = QHBoxLayout()
        entry_row.addWidget(self.team_name, 1)
        entry_row.addWidget(self.add_team)
        form.addRow(entry_row)
        self._legacy_team_row=entry_row
        self.team = QComboBox()
        form.addRow('Команда', self.team)
        self.player_name = QLineEdit(placeholderText='Игровой ник')
        self.player_account = QLineEdit(placeholderText='Steam Account ID / SteamID64')
        self.add_player = QPushButton('Добавить игрока')
        self.add_player.setToolTip('Восстановите удалённого игрока, повторно добавив его с прежним ником и Steam ID.')
        self.add_player.clicked.connect(self._add_player)
        form.addRow('Ник', self.player_name)
        form.addRow('Steam ID', self.player_account)
        self.add_player_by_account = QPushButton('Добавить по Steam ID')
        self.add_player_by_account.setToolTip('Ник не нужен: загружается из текущего матча или публичного профиля Steam.')
        self.add_player_by_account.clicked.connect(self._add_player_by_account)
        form.addRow(self.add_player, self.add_player_by_account)
        self.players = QListWidget()
        self.players.setMinimumHeight(90)
        self.players.setMaximumHeight(180)
        form.addRow(self.players)
        self.import_players = QPushButton('Добавить игроков из текущего матча')
        self.import_players.setToolTip('Создаёт недостающие команды и добавляет текущие составы по сторонам. '
                                       'Выбранные команды сохраняются, если их составы совпадают.')
        self.import_players.clicked.connect(self._import_match)
        form.addRow(self.import_players)
        self.import_rosters = QPushButton('Импорт составов из таблицы…')
        self.import_rosters.clicked.connect(self._import_rosters)
        form.addRow(self.import_rosters)
        self.import_status = QLabel()
        self.import_status.setWordWrap(True)
        self.import_status.setTextFormat(Qt.TextFormat.PlainText)
        form.addRow(self.import_status)
        self.rename_team = QPushButton('Переименовать команду')
        self.rename_team.clicked.connect(self._rename_team)
        self.remove_team = QPushButton('Удалить команду')
        self.remove_team.clicked.connect(self._remove_team)
        form.addRow(self.rename_team, self.remove_team)
        self.logo_preview = QLabel()
        self.logo_preview.setFixedSize(48, 48)
        self.logo_preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.logo_preview.setToolTip('Логотип выбранной команды')
        logo_actions = QHBoxLayout()
        logo_actions.addWidget(self.logo_preview)
        self.upload_logo = QPushButton('Загрузить / заменить логотип')
        self.upload_logo.setToolTip('Логотип до 512 × 512; большие изображения уменьшаются с сохранением пропорций.')
        self.upload_logo.clicked.connect(self._upload_logo)
        logo_buttons = QVBoxLayout()
        logo_buttons.addWidget(self.upload_logo)
        self.clear_logo = QPushButton('Убрать логотип')
        self.clear_logo.clicked.connect(self._clear_logo)
        logo_buttons.addWidget(self.clear_logo)
        logo_actions.addLayout(logo_buttons, 1)
        form.addRow(logo_actions)
        self._legacy_logo_row=logo_actions
        self.edit_nickname = QPushButton('Изменить эфирный ник игрока')
        self.edit_nickname.setToolTip('Игровой ник и Steam ID остаются без изменений. '
                                      'Пустой эфирный ник возвращает исходное имя.')
        self.edit_nickname.clicked.connect(self._edit_nickname)
        self.remove_player = QPushButton('Удалить игрока')
        self.remove_player.clicked.connect(self._remove_player)
        form.addRow(self.edit_nickname, self.remove_player)
        self.edit_nickname_scale = QPushButton('Размер ника игрока')
        self.edit_nickname_scale.setToolTip('Масштаб только выбранного игрока в верхней панели и карточке наблюдения. '
                                            '100% — как в настройках HUD.')
        self.edit_nickname_scale.clicked.connect(self._edit_nickname_scale)
        form.addRow(self.edit_nickname_scale)
        self.profile_status = QLabel()
        self.profile_status.setWordWrap(True)
        self.profile_status.setTextFormat(Qt.TextFormat.PlainText)
        form.addRow(self.profile_status)

        match = QGroupBox('Результат текущего матча')
        form = QFormLayout(match)
        self._match_form = form
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        self.amber, self.sapphire = QComboBox(), QComboBox()
        form.addRow('Янтарные', self.amber)
        form.addRow('Сапфировые', self.sapphire)
        self.swap_sides_button=QPushButton('Поменять стороны команд')
        self.swap_sides_button.clicked.connect(self.swap_sides)
        form.addRow(self.swap_sides_button)
        self.winner = QComboBox()
        self.winner.addItem('Выберите победителя', None)
        form.addRow('Победитель', self.winner)
        self.current = QLabel('Нет данных текущего матча')
        self.current.setWordWrap(True)
        form.addRow(self.current)
        self.recover_result = QPushButton('Восстановить данные матча')
        self.recover_result.clicked.connect(self._recover)
        self.live_result = QPushButton('Вернуться к текущему матчу')
        self.live_result.clicked.connect(self._return_live)
        self.record = QPushButton('Подтвердить и сохранить результат')
        self.record.setObjectName('primary')
        self.record.clicked.connect(self._record)
        form.addRow(self.record)
        self.result_status = QLabel()
        self.result_status.setTextFormat(Qt.TextFormat.PlainText)
        self.result_status.setWordWrap(True)
        form.addRow(self.result_status)
        self.pending_attempts = QComboBox()
        self.retry_result = QPushButton('Повторить сохранение')
        self.retry_result.clicked.connect(self._retry)
        self.pending_attempts.currentIndexChanged.connect(self._refresh_result_controls)
        hint = QLabel('Результат сохранится автоматически после завершения матча. Если команды не определены, выберите стороны.')
        hint.setWordWrap(True)
        form.addRow(hint)
        self.match_box = match
        layout.addWidget(match)
        self.roster_toggle = QPushButton('Дополнительные операции с составом…')
        self.roster_toggle.setCheckable(True)
        self.roster_toggle.toggled.connect(roster.setVisible)
        layout.addWidget(self.roster_toggle)
        layout.addWidget(roster)
        roster.hide()
        self.history_toggle = QPushButton('История и обслуживание турнира…')
        self.history_toggle.setCheckable(True)
        layout.addWidget(self.history_toggle)
        history_box=QGroupBox('Сыгранные матчи')
        history_form=QFormLayout(history_box)
        history_form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        self.history_toggle.toggled.connect(history_box.setVisible)
        history_box.hide()
        layout.addWidget(history_box)
        self.matches = QListWidget()
        self.matches.setMinimumHeight(90)
        self.matches.setMaximumHeight(180)
        history_form.addRow(self.matches)
        history_form.addRow(self.recover_result,self.live_result)
        history_form.addRow(self.pending_attempts,self.retry_result)
        self.delete_result = QPushButton('Удалить выбранный матч')
        self.delete_result.clicked.connect(self._delete)
        self.matches.currentItemChanged.connect(self._refresh_result_controls)
        history_form.addRow(self.delete_result)
        self.clear_results = QPushButton('Очистить результаты турнира…')
        self.clear_results.clicked.connect(self._clear_results)
        history_form.addRow(self.clear_results)
        self.status = QLabel()
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self._editors = (self.tournament, self.name, self.create, self.win_points, self.loss_points, self.team_name, self.add_team,
                         self.player_name, self.player_account, self.add_player, self.add_player_by_account, self.amber, self.sapphire,
                         self.winner, self.swap_sides_button, self.record, self.import_players, self.import_rosters, self.rename_team,
                         self.upload_logo, self.clear_logo, self.edit_nickname, self.edit_nickname_scale,
                         self.remove_team, self.remove_player, self.recover_result,
                         self.live_result, self.pending_attempts, self.retry_result, self.delete_result, self.clear_results)
        self.tournament.currentIndexChanged.connect(self._select)
        self.team.currentIndexChanged.connect(self._show_players)
        self.players.currentItemChanged.connect(self._refresh_controls)
        self.amber.currentIndexChanged.connect(self._select_sides)
        self.sapphire.currentIndexChanged.connect(self._select_sides)
        self._timer = QTimer(self, interval=500)
        self._timer.timeout.connect(self._refresh_match)
        self._timer.start()
        self._refresh_local()
        if self._dsm_url:
            self.dsm_history_clear.setEnabled(True)
            self._dsm_timer.start()
            QTimer.singleShot(0,self._poll_dsm_history)

    def use_catalog_mode(self):
        self._tournament_form.setRowVisible(self._legacy_tournament_row,False)
        self._tournament_form.setRowVisible(self.win_points,False)
        self._tournament_form.setRowVisible(self.loss_points,False)
        for row in (self._legacy_team_row,self.player_name,self.player_account,self.add_player,
                    self.rename_team,self._legacy_logo_row,self.edit_nickname,self.edit_nickname_scale):
            self._roster_form.setRowVisible(row,False)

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
        points = (data or {}).get('seriesPoints', {'win': 3, 'loss': 0})
        for control, key in ((self.win_points, 'win'), (self.loss_points, 'loss')):
            with QSignalBlocker(control):
                control.setValue(points[key])
                control.setEnabled(bool(data) and not self._slave)
        rows = [(t['id'], t['name']) for t in data['teams'] if not t.get('archived')] if data else []
        if not self._slave:
            active = {ident for ident, _ in rows}
            for key, ident in (('amber', amber), ('sapphire', sapphire)):
                if ident and ident not in active:
                    self.settings.remove(f'tournament/{key}')
        self._fill(self.team, rows, self.team.currentData() or amber, 'Выберите команду')
        self._fill(self.amber, rows, amber, 'Выберите команду')
        self._fill(self.sapphire, rows, sapphire, 'Выберите команду')
        self.history = TournamentHistory(data, self.amber.currentData(), self.sapphire.currentData())
        self._sheet_match_probe=None
        if self.dsm_history and data and self.dsm_history['id']!=data['id'] and self.dsm_history['name']!=data['name']:
            self._reset_dsm_history()
            if self._dsm_url:
                self.dsm_history_status.setText(ui_text(self,'Выберите тот же турнир в HUD.'))
        self._refresh_winner()
        self._show_players()
        self.matches.clear()
        names = {t['id']: t['name'] for t in data['teams']} if data else {}
        for m in data['matches'] if data else []:
            winner = names[m['left' if m['winner'] == 2 else 'right']]
            item = QListWidgetItem(f"#{m['id']} · {names[m['left']]} — {names[m['right']]} · {winner}")
            item.setData(Qt.ItemDataRole.UserRole, m['id'])
            self.matches.addItem(item)
        summary = (ui_text(self, '{name} · {teams} команд · {matches} матчей',
                           name=data['name'], teams=len(rows), matches=len(data['matches'])) if data else
                   ui_text(self, 'Нет активного турнира. История игроков не отображается.'))
        if self.summary.text() != summary:
            self.summary.setText(summary)
        self._refresh_pending()
        self._refresh_match()
        self.changed.emit()

    def _select(self):
        if self._slave:
            return
        self.winner.setCurrentIndex(0)
        self._recovered = None
        self.result_status.clear()
        self.settings.setValue('tournament/active', self.tournament.currentData() or '')
        self.settings.remove('tournament/amber')
        self.settings.remove('tournament/sapphire')
        self.settings.remove('tournament/sideMatchId')
        self.import_status.clear()
        self._display(self.store.get(self.tournament.currentData()))

    def swap_sides(self):
        if self._slave:
            return
        left,right=self.amber.currentData(),self.sapphire.currentData()
        if not left or not right or left==right:
            return
        with QSignalBlocker(self.amber), QSignalBlocker(self.sapphire):
            self.amber.setCurrentIndex(self.amber.findData(right))
            self.sapphire.setCurrentIndex(self.sapphire.findData(left))
        self.winner.setCurrentIndex(0)
        self._select_sides()

    def _select_sides(self):
        if self._slave:
            return
        left, right = self.amber.currentData(), self.sapphire.currentData()
        self.settings.setValue('tournament/amber', left or '')
        self.settings.setValue('tournament/sapphire', right or '')
        live = self._recovered if self._recovered is not None else (self.current_match() or {})
        self.settings.setValue('tournament/sideMatchId', str(live.get('matchId') or ''))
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
            self.result_status.setText(ui_text(self, 'Подтверждённый результат DSM сохранён в турнире.'))

    def _remote_failure(self):
        if not self._slave:
            self._refresh_pending()
            self.result_status.setText(ui_text(self, 'Результат DSM не сохранён. Проверьте несохранённые результаты.'))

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
        player = self._selected_player()
        self.rename_team.setEnabled(available)
        self.add_player_by_account.setEnabled(available)
        self.remove_team.setEnabled(available)
        self.remove_player.setEnabled(bool(available and self._selected_player()))
        self.upload_logo.setEnabled(available)
        self.clear_logo.setEnabled(bool(available and team.get('logo')))
        self.edit_nickname.setEnabled(bool(available and player))
        self.edit_nickname_scale.setEnabled(bool(available and player))
        self.edit_nickname_scale.setText(ui_text(self, 'Размер ника: {percent}%',
                                                 percent=player.get('nicknameScale', DEFAULT_NICKNAME_SCALE))
                                        if player else ui_text(self, 'Размер ника игрока'))

    def _show_players(self):
        selected = self.players.currentItem()
        ident = selected.data(Qt.ItemDataRole.UserRole) if selected else None
        self.players.clear()
        team = self._selected_team()
        if team:
            for p in team['players']:
                if p.get('archived'):
                    continue
                display = p.get('displayName')
                label = f"{display} ({p['name']})" if display and display != p['name'] else p['name']
                item = QListWidgetItem(label + (f" · {p['accountId']}" if p['accountId'] and label != f"Steam #{p['accountId']}" else ''))
                item.setData(Qt.ItemDataRole.UserRole, p['id'])
                source = 'Импортированный состав' if p.get('rosterImported') else 'Ручная регистрация / игровой состав'
                account = str(p['accountId']) if p['accountId'] else '—'
                item.setToolTip(ui_text(self, source) + ' · Steam ID: ' + account)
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

    def _configure_dsm_lan(self):
        url,ok=QInputDialog.getText(self,ui_text(self,'Подключить Stat Manager по LAN…'),
            ui_text(self,'Вставьте полную LAN-ссылку для HUD из Stat Manager.'),text=self._dsm_url)
        if not ok:
            return
        try:
            self.set_dsm_history_url(url)
        except ValueError as error:
            self.dsm_history_status.setText(ui_text(self,str(error)))

    def set_dsm_history_url(self,url):
        from .dsm_overlay_history import validate_lan_history_url
        url=url.strip()
        validate_lan_history_url(url)
        if url!=self._dsm_url:
            self._reset_dsm_history()
        self._dsm_url=url
        self._dsm_generation+=1
        self.settings.setValue('tournament/dsmHistoryUrl',url)
        self.settings.sync()
        self.dsm_history_clear.setEnabled(True)
        self.dsm_history_status.setText(ui_text(self,'Подключение к Stat Manager…'))
        self._dsm_timer.start()
        self._poll_dsm_history()

    def _poll_dsm_history(self):
        if self._dsm_closed or not self._dsm_url or self._dsm_pending:
            return
        from .dsm_overlay_history import fetch_lan_history
        generation,url=self._dsm_generation,self._dsm_url
        self._dsm_pending=True
        future=self._dsm_executor.submit(fetch_lan_history,url)
        def finished(result):
            try:
                data,error=result.result(),''
            except ValueError as exc:
                data,error=None,str(exc)
            except Exception:
                data,error=None,'Нет связи со Stat Manager.'
            try:
                self.dsm_lan_result.emit((generation,data,error))
            except RuntimeError:
                pass
        future.add_done_callback(finished)

    def _apply_dsm_lan(self,result):
        self._dsm_pending=False
        generation,data,error=result
        if self._dsm_closed:
            return
        if generation!=self._dsm_generation or not self._dsm_url:
            if self._dsm_url:
                self._poll_dsm_history()
            return
        if error:
            text=ui_text(self,error)
            if self.dsm_history:
                text+=' · '+ui_text(self,'Последняя сводка: {count} матчей',count=len(self.dsm_history['matches']))
            self.dsm_history_status.setText(text)
            return
        if self.history.data and data['name']!=self.history.name and data['id']!=self.history.data['id']:
            self.dsm_history_status.setText(ui_text(self,'Выберите тот же турнир в HUD.'))
            return
        self._accept_dsm_history(data,lan=True)

    def _accept_dsm_history(self,data,*,lan=False):
        changed=self.dsm_history!=data
        self.dsm_history=data
        caption=ui_text(self,'{name} · {count} матчей · автообновление LAN' if lan else
                        '{name} · {count} матчей · только оверлеи',name=data['name'],count=len(data['matches']))
        self.dsm_history_status.setText(caption)
        self.dsm_history_clear.setEnabled(True)
        if changed:
            self.dsm_history_changed.emit(data)

    def _load_dsm_history(self):
        from .dsm_overlay_history import read_history
        path,_=QFileDialog.getOpenFileName(self,'Сводка DSM для оверлеев','','JSON (*.json)')
        if not path:
            return
        try:
            data=read_history(path)
        except (OSError,ValueError,TypeError,KeyError) as error:
            self.dsm_history_status.setText(str(error))
            return
        if self.history.data and data['name']!=self.history.name and data['id']!=self.history.data['id']:
            self.dsm_history_status.setText('Выберите тот же турнир в HUD.')
            return
        self._disable_dsm_lan()
        self._accept_dsm_history(data)

    def _disable_dsm_lan(self):
        self._dsm_generation+=1
        self._dsm_url=''
        self._dsm_timer.stop()
        self.settings.remove('tournament/dsmHistoryUrl')

    def _reset_dsm_history(self):
        changed=self.dsm_history is not None
        self.dsm_history=None
        self.dsm_history_status.clear()
        self.dsm_history_clear.setEnabled(bool(self._dsm_url))
        if changed:
            self.dsm_history_changed.emit(None)

    def _clear_dsm_history(self):
        self._disable_dsm_lan()
        self._reset_dsm_history()
        self.settings.sync()

    def _import_rosters(self):
        if self._slave or not self.tournament.currentData():
            self.import_status.setText('Выберите активный турнир.')
            return
        from .roster_import_qt import RosterImportDialog
        dialog=RosterImportDialog(self,existing=self.store.sheet_roster_entries(self.tournament.currentData()))
        if dialog.exec()!=QDialog.DialogCode.Accepted:
            return
        tid=self.tournament.currentData()
        try:
            result=self.store.import_rosters(tid,dialog.entries)
        except (ValueError,sqlite3.Error) as error:
            self.import_status.setText(str(error));return
        self._refresh_local()
        self.import_status.setText(f"Добавлено команд: {result['teams']} · игроков: {result['players']} · обновлено: {result['updated']}")

    def _import_match(self):
        if self._slave:
            return
        snapshot = deepcopy(self._recovered if self._recovered is not None else self.current_match())
        count, assigned = 0, (None, None)
        restored, transferred, bound = False, 0, 0
        match_id = str(snapshot.get('matchId') or '') if isinstance(snapshot, dict) else ''
        def operation():
            nonlocal count, assigned, restored, transferred, snapshot, bound
            tid = self.tournament.currentData()
            left, right = self.amber.currentData(), self.sapphire.currentData()
            # A selection persisted from a previous match must not block a
            # confirmed reversal of the same registered rosters on the map.
            if self.settings.value('tournament/sideMatchId', '', type=str) != match_id:
                known = self.store.known_match_teams(tid, snapshot, include_archived=True)
                if known is not None:
                    left, right = known
            def current_snapshot():
                current = self._recovered if self._recovered is not None else self.current_match()
                if self._slave or self.tournament.currentData() != tid or not isinstance(current, dict) or str(current.get('matchId') or '') != match_id:
                    raise ValueError('Матч или турнир изменился. Повторите импорт.')
                return deepcopy(current)
            restore_archived, plan, bindings = False, None, None
            while True:
                try:
                    left, right, count = self.store.import_match(
                        tid, snapshot, left=left, right=right, restore_archived=restore_archived,
                        confirmed_transfers=plan or None, confirmed_bindings=bindings)
                    break
                except ArchivedRosterError:
                    if restore_archived:
                        raise
                    if QMessageBox.question(self, ui_text(self, 'Восстановить состав из архива'),
                        ui_text(self, 'В текущем матче найдены архивные игроки или команды. Восстановить только совпавшие регистрации и добавить новых игроков? История и эфирные ники сохранятся.'),
                        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                        QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
                        raise ValueError('Импорт отменён. Архивные записи не изменены.')
                    restore_archived = restored = True
                except RosterTransferError:
                    if plan is not None:
                        raise
                    selection = self._confirm_roster_transfers(tid, current_snapshot(), left, right)
                    if selection is None:
                        raise ValueError('Импорт отменён. Составы не изменены.')
                    left, right, plan = selection
                    transferred = len(plan)
                    restore_archived = True
                except RosterIdentityError as error:
                    if bindings is not None:
                        raise
                    bindings = self._confirm_match_identities(error.missing, match_id)
                    if bindings is None:
                        raise ValueError('Импорт отменён. Составы не изменены.')
                    bound = len(bindings)
                # If the game or lineup changed while the operator approved
                # the plan, the store revalidates it against actual data.
                snapshot = current_snapshot()
            assigned = left, right
            self.settings.setValue('tournament/amber', left)
            self.settings.setValue('tournament/sapphire', right)
            self.settings.setValue('tournament/sideMatchId', match_id)
            self.winner.setCurrentIndex(0)
        self._import_status_match = match_id
        if self._action(operation):
            if self.team.currentData() not in assigned:
                self.team.setCurrentIndex(self.team.findData(assigned[0]))
            names = (self.amber.currentText(), self.sapphire.currentText())
            if transferred:
                text = ui_text(self, 'Перенесено игроков: {moved}. Добавлено или восстановлено: {count}. Составы: {left} — {right}.',
                               moved=transferred, count=count - transferred, left=names[0], right=names[1])
            elif restored:
                text = ui_text(self, 'Восстановлены составы: {left} — {right}. Добавлено или восстановлено игроков: {count}.',
                               left=names[0], right=names[1], count=count)
            elif count:
                text = ui_text(self, 'Добавлено игроков: {count}. Составы: {left} — {right}.',
                               count=count, left=names[0], right=names[1])
            else:
                text = ui_text(self, 'Составы уже зарегистрированы: {left} — {right}. Данные проверены.',
                               left=names[0], right=names[1])
            if bound:
                text += ' ' + ui_text(self,'Сопоставлено игроков для этого матча: {count}.',count=bound)
            if self.pending_attempts.currentData():
                text += ' ' + ui_text(self,'Теперь повторите сохранение результата в списке несохранённых матчей.')
            self.import_status.setText(text)
            self.status.setText(text)
        else:
            # The roster action lives above a long scroll area. Its failure
            # must be visible next to the clicked control, not only at bottom.
            self.import_status.setText(self.status.text())

    def _confirm_match_identities(self, missing, match_id, *, historical=False):
        dialog = QDialog(self)
        dialog.setWindowTitle(ui_text(self, 'Сопоставление игроков матча'))
        layout = QVBoxLayout(dialog)
        hint = QLabel(ui_text(self, 'Матч #{id}: восстановите исторический состав. Активные команды и текущий состав не изменятся.' if historical else
                             'Матч #{id}: Steam ID части игроков недоступны. Выберите существующую регистрацию или нового игрока. Сопоставление действует только в этом матче и не изменяет предыдущую историю.', id=match_id))
        hint.setWordWrap(True)
        layout.addWidget(hint)
        form = QFormLayout()
        choices = {}
        for row in missing:
            combo = QComboBox(dialog)
            combo.addItem(ui_text(self, 'Выберите игрока'), None)
            for player in row['players']:
                caption = player['name'] + (f" · Steam {player['accountId']}" if player.get('accountId') else '')
                combo.addItem(caption, player['id'])
            if not historical or row.get('allowNew'):
                combo.addItem(ui_text(self, 'Новый игрок в архиве' if historical else 'Новый игрок без Steam ID'), '')
            name = QLabel(row['teamName'] + ' · ' + row['name'])
            name.setTextFormat(Qt.TextFormat.PlainText)
            name.setWordWrap(True)
            form.addRow(name, combo)
            choices[row['side'],row['slot'] if historical else row['name']] = combo
        layout.addLayout(form)
        buttons = QDialogButtonBox(dialog)
        accept = buttons.addButton(ui_text(self, 'Подтвердить состав'), QDialogButtonBox.ButtonRole.AcceptRole)
        accept.setObjectName('primary')
        buttons.addButton(ui_text(self, 'Отмена'), QDialogButtonBox.ButtonRole.RejectRole)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)

        def refresh():
            values = [combo.currentData() for combo in choices.values()]
            assigned = [value for value in values if value not in (None,'')]
            accept.setEnabled(None not in values and len(assigned)==len(set(assigned)))

        for combo in choices.values():
            combo.currentIndexChanged.connect(refresh)
        refresh()
        result = ({key:combo.currentData() or None for key,combo in choices.items()}
                  if dialog.exec()==QDialog.DialogCode.Accepted and accept.isEnabled() else None)
        dialog.deleteLater()
        return result

    def _confirm_roster_transfers(self, tid, snapshot, left, right):
        data = self.store.get(tid)
        rows = [(team['id'], team['name']) for team in data['teams'] if not team.get('archived')]
        if len(rows) < 2:
            raise ValueError('Выберите две действующие команды для текущих сторон.')
        dialog = QDialog(self)
        dialog.setWindowTitle(ui_text(self, 'Подтвердить переходы игроков'))
        layout = QVBoxLayout(dialog)
        hint = QLabel(ui_text(self, 'Выберите команды текущего матча. Переносятся только совпавшие Steam ID. '
                                    'Старые матчи, результаты и эфирные ники сохраняются; архивные игроки текущего состава восстанавливаются.'))
        hint.setWordWrap(True)
        layout.addWidget(hint)
        form = QFormLayout()
        amber = QComboBox(dialog)
        sapphire = QComboBox(dialog)
        self._fill(amber, rows, left, 'Выберите команду')
        self._fill(sapphire, rows, right, 'Выберите команду')
        form.addRow(ui_text(self, 'Янтарные'), amber)
        form.addRow(ui_text(self, 'Сапфировые'), sapphire)
        layout.addLayout(form)
        preview = QLabel()
        preview.setTextFormat(Qt.TextFormat.PlainText)
        preview.setWordWrap(True)
        layout.addWidget(preview)
        buttons = QDialogButtonBox(dialog)
        accept = buttons.addButton(ui_text(self, 'Перенести игроков'), QDialogButtonBox.ButtonRole.AcceptRole)
        accept.setObjectName('primary')
        buttons.addButton(ui_text(self, 'Отмена'), QDialogButtonBox.ButtonRole.RejectRole)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        plan = None

        def refresh_plan():
            nonlocal plan
            plan = None
            accept.setEnabled(False)
            try:
                moves = self.store.plan_roster_transfers(tid, snapshot, left=amber.currentData(), right=sapphire.currentData())
            except (ValueError, OSError, sqlite3.Error) as exc:
                preview.setText(ui_text(self, str(exc)))
                return
            plan = moves
            preview.setText('\n'.join(f"{move['name']} · {move['accountId']} · {move['fromTeamName']} → {move['toTeamName']}"
                                     for move in moves))
            accept.setEnabled(True)

        amber.currentIndexChanged.connect(refresh_plan)
        sapphire.currentIndexChanged.connect(refresh_plan)
        refresh_plan()
        result = (amber.currentData(), sapphire.currentData(), plan) if (
            dialog.exec() == QDialog.DialogCode.Accepted and plan is not None) else None
        dialog.deleteLater()
        return result

    def _rename_team(self):
        team = self._selected_team()
        if self._slave or team is None:
            return
        name, accepted = QInputDialog.getText(self, ui_text(self, 'Переименовать команду'),
                                               ui_text(self, 'Новое название команды'), text=team['name'])
        if accepted:
            self._action(lambda: self.store.rename_team(self.tournament.currentData(), team['id'], name))

    def _remove_team(self):
        team = self._selected_team()
        if self._slave or team is None:
            return
        if QMessageBox.question(self, ui_text(self, 'Удалить команду'),
                                ui_text(self, 'Убрать команду «{name}» из активного состава? Сыгранные матчи сохранятся.',
                                        name=team['name']),
                                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
            return
        if self._action(lambda: self.store.remove_team(self.tournament.currentData(), team['id'])):
            self.winner.setCurrentIndex(0)

    def _remove_player(self):
        team, player = self._selected_team(), self._selected_player()
        if self._slave or team is None or player is None:
            return
        if QMessageBox.question(self, ui_text(self, 'Удалить игрока'),
                                ui_text(self, 'Убрать игрока «{name}» из активного состава? Сыгранные матчи сохранятся.',
                                        name=player.get('displayName', player['name'])),
                                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
            return
        self._action(lambda: self.store.remove_player(self.tournament.currentData(), team['id'], player['id']))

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

    def _edit_nickname_scale(self):
        team, player = self._selected_team(), self._selected_player()
        if self._slave or team is None or player is None:
            return
        tournament_id = self.tournament.currentData()
        percent, accepted = QInputDialog.getInt(
            self, ui_text(self, 'Размер ника игрока'), ui_text(self, 'Размер ника, %'),
            player.get('nicknameScale', DEFAULT_NICKNAME_SCALE), MIN_NICKNAME_SCALE, MAX_NICKNAME_SCALE, 1)
        if accepted:
            self._action(lambda: self.store.set_player_nickname_scale(tournament_id, team['id'], player['id'], percent))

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

    def _save_series_points(self):
        points = {'win': self.win_points.value(), 'loss': self.loss_points.value()}
        data = self.history.data or {}
        if data and not self._slave and points != data.get('seriesPoints'):
            self._action(lambda: self.store.set_series_points(data['id'], points['win'], points['loss']))

    def _create(self):
        def create():
            ident = self.store.create(self.name.text())
            self.settings.setValue('tournament/active', ident)
            self.settings.remove('tournament/amber')
            self.settings.remove('tournament/sapphire')
            self.settings.remove('tournament/sideMatchId')
        if self._action(create):
            self.name.clear()

    def _add_team(self):
        if self._action(lambda: self.store.add_team(self.tournament.currentData(), self.team_name.text())):
            self.team_name.clear()

    def _add_player(self):
        if self._action(lambda: self.store.add_player(self.tournament.currentData(), self.team.currentData(),
                                                     self.player_name.text(), self.player_account.text())):
            self.player_name.clear(); self.player_account.clear()

    def _add_player_by_account(self):
        if self._slave or self._profile_closed:
            return
        tid, team = self.tournament.currentData(), self.team.currentData()
        registration = []
        def add():
            account = _account(self.player_account.text().strip())
            if not account:
                raise ValueError('Укажите Steam Account ID или SteamID64.')
            names = set()
            for roster in (self.current_match() or {}).get('teams', ()):
                for observed in roster.get('players', ()):
                    if isinstance(observed, dict) and _observed_account(observed) == account:
                        try:
                            names.add(_name(observed.get('name')))
                        except ValueError:
                            pass
            nickname = next(iter(names)) if len(names) == 1 else None
            player_id = self.store.add_player_by_account(tid, team, account, nickname=nickname)
            registration.append((player_id, account))
        if not self._action(add):
            self.profile_status.setText(self.status.text())
            return
        self.player_account.clear(); self.player_name.clear()
        player_id, account = registration[0]
        player = next(p for p in self._selected_team()['players'] if p['id'] == player_id)
        key = (self._profile_generation, tid, team, player_id, account)
        self._profile_latest = key
        if player['name'] != f'Steam #{account}':
            self.profile_status.setText(ui_text(self, 'Игрок добавлен: {name}.', name=player['name']))
            return
        self.profile_status.setText(ui_text(self, 'Загружаю ник Steam…'))
        if key in self._profile_pending:
            return
        self._profile_pending.add(key)
        future = self._profile_executor.submit(lookup_steam_nickname, account)
        def completed(result):
            if self._profile_closed:
                return
            try:
                name = result.result()
            except Exception:
                name = None
            try:
                self.profile_result.emit((key, name))
            except RuntimeError:
                pass  # The operator closed the panel while the request was in flight.
        future.add_done_callback(completed)

    def _apply_profile_name(self, result):
        key, name = result
        self._profile_pending.discard(key)
        generation, tid, team, player_id, account = key
        if self._profile_closed or self._slave or generation != self._profile_generation:
            return
        try:
            changed = bool(name and self.store.resolve_account_nickname(tid, team, player_id, account, name))
        except (OSError, ValueError, sqlite3.Error):
            changed = False
        if changed:
            self._refresh_local()
        if key == self._profile_latest and tid == self.tournament.currentData() and team == self.team.currentData():
            selected = self._selected_team()
            saved = next((p['name'] for p in selected['players'] if p['id'] == player_id and not p.get('archived')), None) if selected else None
            self.profile_status.setText(ui_text(self, 'Игрок добавлен: {name}.', name=saved) if saved and saved != f'Steam #{account}' else
                ui_text(self, 'Ник Steam недоступен. ID сохранён; ник может обновиться из матча.'))

    def _refresh_result_controls(self, *_):
        active = not self._slave and self.history.data is not None
        self.swap_sides_button.setEnabled(bool(active and self.history.left and self.history.right and self.history.left!=self.history.right))
        self.retry_result.setEnabled(bool(active and self.pending_attempts.currentData()))
        self.delete_result.setEnabled(bool(active and self.matches.currentItem()))
        self.clear_results.setEnabled(bool(active and self.history.data["matches"]))
        self.recover_result.setEnabled(bool(active and self.recover_match is not None))
        self.live_result.setEnabled(bool(active and self._recovered is not None))

    def _refresh_pending(self):
        selected = self.pending_attempts.currentData()
        try:
            rows = [] if self._slave else [(p['attemptId'], f"#{p['matchId']}")
                                             for p in self.store.pending_results(self.tournament.currentData())]
        except (OSError, sqlite3.Error, ValueError):
            # A full database/disk error must not mask the primary save failure.
            rows = []
        self._fill(self.pending_attempts, rows, selected, 'Нет несохранённых результатов')
        if rows and self.pending_attempts.currentIndex() == 0:
            self.pending_attempts.setCurrentIndex(1)
        self.pending_attempts.setEnabled(bool(rows))
        self._refresh_result_controls()

    def _refresh_match(self):
        live = self.current_match() or {}
        # Identify both sides from the registered roster, regardless of import method.
        # Manual selections for this exact match always take precedence.
        if (not self._slave and self.history.data and live.get('matchId')
                and self.settings.value('tournament/sideMatchId','',type=str)!=str(live['matchId'])):
            signature=(self.history.data['id'],str(live['matchId']),tuple(
                (t.get('side'),tuple((p.get('name'),str(p.get('_accountId') or p.get('accountId') or ''))
                   for p in t.get('players',[]) if isinstance(p,dict)))
                for t in live.get('teams',[]) if isinstance(t,dict)))
            known=None
            if signature!=self._sheet_match_probe:
                self._sheet_match_probe=signature
                try:
                    known = self.store.known_match_teams(self.history.data['id'], live)
                    if not known:
                        from .broadcast_competition import active_series_sides
                        known = active_series_sides(self.history.data, live)
                except ValueError:pass
            if known:
                left,right=known
                with QSignalBlocker(self.amber),QSignalBlocker(self.sapphire):
                    self.amber.setCurrentIndex(self.amber.findData(left))
                    self.sapphire.setCurrentIndex(self.sapphire.findData(right))
                self.settings.setValue('tournament/amber',left)
                self.settings.setValue('tournament/sapphire',right)
                self.settings.setValue('tournament/sideMatchId',str(live['matchId']))
                self.history=TournamentHistory(self.history.data,left,right)
                self._refresh_winner()
                self.changed.emit()
        self.result_service.set_context(None if self._slave else self.history.data, self.history.left,
                                        self.history.right, live.get('matchId'))
        snap = self._recovered if self._recovered is not None else live
        ident = snap.get('matchId')
        if self._import_status_match is not None and str(ident or '') != self._import_status_match:
            self._import_status_match = None
            self.import_status.clear()
        template = 'Восстановленный матч #{match_id} · {clock}' if self._recovered is not None else 'ID матча {match_id} · {clock}'
        text = (ui_text(self, template, match_id=ident, clock=snap.get('gameClock') or '—')
                if ident else ui_text(self, 'Нет данных текущего матча'))
        if self.current.text() != text:
            self.current.setText(text)
        self.record.setEnabled(bool(not self._slave and self.history.data and ident and snap.get('teams')))
        problem = import_match_issue(snap)
        self.import_players.setEnabled(bool(not self._slave and self.history.data and problem is None))
        if not self._slave and self.history.data and ident and self._import_status_match is None:
            self.import_status.setText(ui_text(self,problem) if problem else '')
        self._refresh_result_controls()
        self._match_form.setRowVisible(self.winner, self._recovered is not None)
        self._match_form.setRowVisible(self.record, self._recovered is not None)
        self._auto_record(live)

    def _auto_record(self, live):
        # Only game-confirmed, match-bound outcomes may be saved without an operator.
        if self._slave or self._auto_saving:
            return
        ident = str(live.get('matchId') or '')
        if (ident and self.history.data and self.history.left and self.history.right
                and self.history.left != self.history.right
                and self.settings.value('tournament/sideMatchId','',type=str) == ident):
            key = self.history.data['id'] + ':' + ident
            prior = self._auto_pending.get(ident)
            if key not in self._auto_done and (prior is None or (isinstance(prior,(list,tuple)) and len(prior)==3 and prior[0] == self.history.data['id'])):
                context = [self.history.data['id'], self.history.left, self.history.right]
                if prior != context:
                    self._auto_pending[ident] = context
                    self.settings.setValue('tournament/autoPending', self._auto_pending)
        now = monotonic()
        ready = ident not in self._team_recorded and ident in self._auto_pending and live.get('matchEnded') is True and bound_final(live) and type(live.get('winningSide')) is int and live['winningSide'] in (2,3)
        if (now < self._auto_retry_at and not ready) or not self._auto_pending:
            return
        self._auto_retry_at = now + 5.0
        self._auto_saving = True
        try:
            for match_id, context in list(self._auto_pending.items()):
                if not isinstance(context, (tuple,list)) or len(context) != 3:
                    continue
                tid,left,right = context
                key = tid + ':' + match_id
                data = self.store.get(tid)
                if not data:
                    continue
                if key in self._auto_done or any(str(m['id'])==match_id for m in data['matches']):
                    self._auto_done.add(key)
                    self._auto_pending.pop(match_id,None)
                    continue
                final = live if ident == match_id else None
                recover = self.recover_final if final and final.get('matchEnded') is not True else self.recover_match
                if not (final and final.get('winningSide') in (2,3) and bound_final(final)) and recover is not None:
                    try:
                        final = recover(match_id)
                    except (OSError,ValueError,sqlite3.Error):
                        continue
                if (not isinstance(final,dict) or str(final.get('matchId')) != match_id
                        or final.get('matchEnded') is not True or not bound_final(final)
                        or type(final.get('winningSide')) is not int or final['winningSide'] not in (2,3)):
                    continue
                try:
                    # Record atomically, using the frozen side mapping and the
                    # exact game's final snapshot. Do not infer a missing winner.
                    self.store.record(tid,left,right,final['winningSide'],deepcopy(final))
                except UnregisteredMatchPlayer as exc:
                    # Keep retrying the complete record, without assigning a
                    # substitute's statistics to another registered player.
                    from .broadcast_competition import CompetitionCalendar
                    try:
                        changed = CompetitionCalendar(self.store).record_team_result(tid, left, right, final)
                    except (OSError, ValueError, sqlite3.Error) as error:
                        self.result_status.setText(str(error))
                        continue
                    self._team_recorded.add(match_id)
                    if changed and self.tournament.currentData() == tid:
                        self._refresh_local()
                    self.result_status.setText(str(exc))
                    continue
                except (OSError,ValueError,sqlite3.Error) as exc:
                    self.result_status.setText(str(exc))
                    continue
                self._auto_done.add(key)
                self._auto_pending.pop(match_id,None)
                if self.tournament.currentData()==tid:
                    self._record_success(match_id)
            self.settings.setValue('tournament/autoPending',self._auto_pending)
            self.settings.setValue('tournament/autoDone',sorted(self._auto_done))
        finally:
            self._auto_saving = False

    def _result_error(self, exc, attempt=None):
        message = ui_text(self, str(exc))
        if attempt is not None:
            message += '\n' + ui_text(self, 'Снимок для повторной записи: {path}',
                                        path=str(self.store.attempt_path(attempt)))
        self.result_status.setText(message)
        QMessageBox.critical(self, ui_text(self, 'Не удалось сохранить результат'), message)

    def _recover(self):
        if self._slave or self.recover_match is None:
            return
        ident, ok = QInputDialog.getText(self, ui_text(self, 'Восстановить данные матча'),
                                        ui_text(self, 'ID матча (пусто — последний сохранённый)'))
        if not ok:
            return
        try:
            snap = self.recover_match(ident.strip() or None)
            if not isinstance(snap, dict) or not snap.get('matchId') or not snap.get('teams'):
                raise ValueError('Сохранённые данные матча не найдены.')
            if ident.strip() and str(snap['matchId']) != str(int(ident.strip())):
                raise ValueError('Сохранённые данные матча не найдены.')
            self._recovered = deepcopy(snap)
            self.winner.setCurrentIndex(0)
            self._refresh_match()
        except Exception as exc:
            self._result_error(exc)

    def _return_live(self):
        self._recovered = None
        self.winner.setCurrentIndex(0)
        self._refresh_match()

    def _record(self):
        if self._slave:
            return
        attempt = None
        try:
            snap = deepcopy(self._recovered if self._recovered is not None else self.current_match() or {})
            ident, winner = snap.get('matchId'), self.winner.currentData()
            left, right, tid = self.amber.currentData(), self.sapphire.currentData(), self.tournament.currentData()
            if not ident or not winner or not left or not right or left == right:
                raise ValueError('Выберите команды, победителя и дождитесь данных матча.')
            if QMessageBox.question(self, ui_text(self, 'Записать результат'),
                                    ui_text(self, 'Подтвердить, что матч #{id} завершён и его результат верен?', id=ident)) != QMessageBox.StandardButton.Yes:
                return
            if self._slave:
                raise ValueError('Запись доступна только на Main.')
            attempt = self.store.stage_result(tid, left, right, winner, snap)
            self.store.commit_attempt(attempt)
        except Exception as exc:
            self._refresh_pending()
            self._result_error(exc, attempt)
            return
        self._record_success(ident)

    def _record_success(self, ident):
        self._refresh_local()
        self.winner.setCurrentIndex(0)
        message = ui_text(self, 'Матч #{id} сохранён в турнире.', id=ident)
        self.result_status.setText(message)
        self.status.setText(message)

    def _retry(self):
        if self._slave:
            return
        attempt = self.pending_attempts.currentData()
        if not attempt:
            return
        try:
            ident = self.store.commit_attempt(attempt)
        except ValueError as exc:
            try:
                pending = next((row for row in self.store.pending_results(self.tournament.currentData())
                                if row['attemptId']==attempt),None)
                live = self.current_match() or {}
                # Prefer the existing corrected-live-snapshot flow for THIS
                # match. Historical retry must not use the current match's
                # selected sides or move its active registrations.
                if pending is not None and str(live.get('matchId') or '') != pending['matchId']:
                    missing = self.store.pending_identity_requirements(attempt)
                    if missing and all(row['players'] or row['allowNew'] for row in missing):
                        bindings = self._confirm_match_identities(missing,pending['matchId'],historical=True)
                        if bindings is None:
                            return
                        self.store.confirm_pending_identities(attempt,bindings)
                        ident = self.store.commit_attempt(attempt)
                        self._record_success(ident)
                        return
                journal = next((row for row in self.store.pending_results(self.tournament.currentData())
                                if row['attemptId']==attempt and row.get('request') is None), None)
                if journal is None:
                    raise exc
                snapshot = self._recovered if self._recovered is not None else self.current_match()
                if not isinstance(snapshot,dict) or str(snapshot.get('matchId') or '') != journal['matchId']:
                    snapshot = self.recover_match(journal['matchId']) if self.recover_match else None
                left,right = self.amber.currentData(),self.sapphire.currentData()
                if not isinstance(snapshot,dict) or str(snapshot.get('matchId') or '') != journal['matchId'] or not left or not right or left==right:
                    raise exc
                if QMessageBox.question(self,ui_text(self,'Повторная запись результата'),
                    ui_text(self,'Использовать исправленные составы и сохранённые данные матча #{id}? Победившая сторона и исходная резервная запись останутся неизменными.',id=journal['matchId']),
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
                    return
                ident = self.store.retry_local_attempt(attempt,deepcopy(snapshot),left,right)
            except Exception as retry_error:
                self._result_error(retry_error,attempt)
                return
        except Exception as exc:
            self._result_error(exc, attempt)
            return
        self._record_success(ident)

    def _clear_results(self):
        if self._slave or not self.history.data or not self.history.data['matches']:
            return
        if QMessageBox.question(self, ui_text(self, 'Очистить результаты турнира…'),
                                ui_text(self, 'Убрать все сыгранные матчи этого турнира? Команды, составы и логотипы сохранятся. Будет создана резервная копия.'),
                                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes or self._slave:
            return
        try:
            path = self.store.clear_results(self.tournament.currentData(), confirmed=True)
        except (ValueError, OSError, sqlite3.Error) as error:
            self._result_error(error)
            return
        self._refresh_local()
        self.result_status.setText(ui_text(self, 'Результаты очищены. Резервная копия: {path}', path=str(path)))

    def _delete(self):
        if self._slave:
            return
        item = self.matches.currentItem()
        if item is None:
            return
        ident, tid = item.data(Qt.ItemDataRole.UserRole), self.tournament.currentData()
        if QMessageBox.question(self, ui_text(self, 'Удалить выбранный матч'),
                                ui_text(self, 'Удалить матч #{id} из турнира? Статистика будет пересчитана, резервные данные сохранятся.', id=ident)) != QMessageBox.StandardButton.Yes:
            return
        if self._slave:
            return
        try:
            self.store.delete_match(tid, ident)
        except Exception as exc:
            self._result_error(exc)
            return
        self._refresh_local()
        self.result_status.setText(ui_text(self, 'Матч #{id} удалён из турнира.', id=ident))

    def shared_state(self):
        return {'tournament': self.history.data, 'amber': self.history.left, 'sapphire': self.history.right}

    def set_slave(self, enabled):
        if self._slave == enabled:
            return
        self._slave = enabled
        self._profile_generation += 1
        self.profile_status.clear()
        for editor in self._editors:
            editor.setEnabled(not enabled)
        if enabled:
            self._recovered = None
            self.result_status.clear()
            self.apply_shared({'tournament': None, 'amber': None, 'sapphire': None})
        else:
            self._remote = None
            self._refresh_local()

    def apply_shared(self, state):
        if not self._slave:
            return
        data = validate_tournament(state.get('tournament'))
        amber, sapphire = state.get('amber'), state.get('sapphire')
        valid = {t['id'] for t in data['teams'] if not t.get('archived')} if data else set()
        if any(item is not None and item not in valid for item in (amber, sapphire)):
            raise ValueError('Некорректные команды Main.')
        self._remote = data
        self._fill(self.tournament, [(data['id'], data['name'])] if data else [], data['id'] if data else None,
                   'Ожидаю турнир Main')
        self._display(data, amber, sapphire)

    def stop(self):
        self._timer.stop()
        self._dsm_closed=True
        self._dsm_timer.stop()
        self._dsm_executor.shutdown(wait=False,cancel_futures=True)
        self._profile_closed = True
        self._profile_executor.shutdown(wait=False, cancel_futures=True)
        self.result_service.set_context(None, None, None, None)
