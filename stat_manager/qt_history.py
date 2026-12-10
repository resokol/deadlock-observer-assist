"""Date, season, identity and hero filters for locally observed matches."""

import json
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from sqlite3 import Error as SqliteError

from PySide6.QtCore import QDate, QSignalBlocker, QSortFilterProxyModel, QTimer, Qt
from PySide6.QtWidgets import (
    QCalendarWidget, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QGridLayout,
    QGroupBox, QHBoxLayout, QLabel, QLineEdit, QMenu, QPushButton, QTabWidget, QVBoxLayout, QWidget, QInputDialog,
)

from .export_profiles import csv_text
from .history import METRICS
from .result_sync_qt import DsmResultSync
from observer_assist.i18n_qt import USER_TEXT_ROLE
from .qt_tournaments import MatchAssignmentDialog, choice, identity_choices, needs_roster_review
from .qt_widgets import TextBindings, label, options, table_view
from .source_tv import validate_match_id
from .tournament_exports import PLAYER_COLUMNS, TEAM_COLUMNS, export_id


SUMMARY_FIELDS = {
    'name': 'Игрок', 'account_id': 'Аккаунт Steam', 'matches': 'Матчи', 'wins': 'Победы',
    'win_rate': 'Процент побед', 'avg_kills': 'Убийства в среднем', 'avg_deaths': 'Смерти в среднем',
    'avg_assists': 'Ассисты в среднем', 'kda': 'KDA', 'avg_hero_damage': 'Средний урон героям',
    'max_hero_damage': 'Макс. урон героям', 'max_hero_damage_match_id': 'Match ID · урон',
    'avg_objective_damage': 'Средний урон объектам', 'avg_healing': 'Среднее лечение',
    'max_healing': 'Макс. лечение', 'max_healing_match_id': 'Match ID · лечение',
    'avg_souls_per_minute': 'Средние души в минуту',
}
MATCH_FIELDS = {
    'match_id': 'Match ID', 'played_at': 'Дата матча', 'season': 'Сезон', 'final': 'Результат',
    'winning_side': 'Победитель', 'result_source': 'Источник результата', 'duration_seconds': 'Длительность, с',
}
TOURNAMENT_MATCH_FIELDS = {'tournament': 'Турнир', 'amber_team': 'Команда Amber', 'sapphire_team': 'Команда Sapphire', 'review': 'Подтверждение'}
TEAM_FIELDS = {'name': 'Команда', 'tournament': 'Турнир', 'matches': 'Матчи', 'wins': 'Победы', 'losses': 'Поражения',
               'win_rate': 'Процент побед', 'avg_kills': 'Убийства в среднем', 'avg_deaths': 'Смерти в среднем',
               'avg_assists': 'Ассисты в среднем', 'avg_hero_damage': 'Средний урон героям',
               'avg_objective_damage': 'Средний урон объектам', 'avg_healing': 'Среднее лечение'}
FILTERS = {
    'start': ('С даты', 'ГГГГ-ММ-ДД'), 'end': ('По дату', 'ГГГГ-ММ-ДД'),
    'season': ('Сезон', 'Любой сезон'), 'account_id': ('Игрок', 'ID аккаунта Steam или ник'),
    'hero_id': ('Герой', 'Любой ID героя'),
}
TEAMS = {2: 'Amber', 3: 'Sapphire'}
RESULT_SOURCES = {'operator': 'Оператор', 'source': 'Трансляция'}
OUTCOMES = {'incomplete': ('Незавершён', None, False), 'amber': ('Победа Amber', 2, True),
            'sapphire': ('Победа Sapphire', 3, True), 'finished': ('Завершён, победитель неизвестен', None, True)}
RESULT_FIELDS = ('identity', 'account_id', 'name', 'hero_id', 'side', 'slot', 'team_name', *METRICS)
PERIODS = (
    ('all', 'За всё время'), ('today', 'Сегодня'), ('7d', 'Последние 7 дней'),
    ('30d', 'Последние 30 дней'), ('custom', 'Свой период'),
)
PLAYER_DETAIL_FIELDS = {
    'team_name': 'Команда', 'name': 'Игрок', 'account_id': 'Аккаунт Steam', 'hero_id': 'ID героя',
    'kills': 'Убийства', 'deaths': 'Смерти', 'assists': 'Ассисты', 'souls': 'Души',
    'hero_damage': 'Урон героям', 'objective_damage': 'Урон объектам', 'healing': 'Лечение',
    'souls_per_minute': 'Души в минуту',
}
SUMMARY_DISPLAY_ORDER = (
    'name', 'matches', 'wins', 'win_rate', 'kda', 'avg_hero_damage', 'avg_objective_damage',
    'avg_kills', 'avg_deaths', 'avg_assists', 'avg_healing', 'avg_souls_per_minute',
    'max_hero_damage', 'max_healing', 'account_id', 'max_hero_damage_match_id', 'max_healing_match_id',
)
TEAM_DISPLAY_ORDER = (
    'name', 'tournament', 'matches', 'wins', 'losses', 'win_rate', 'avg_hero_damage',
    'avg_objective_damage', 'avg_kills', 'avg_deaths', 'avg_assists', 'avg_healing',
)
MATCH_DISPLAY_ORDER = (
    'match_id', 'played_at', 'winning_side', 'duration_seconds', 'amber_team',
    'sapphire_team', 'tournament', 'final', 'result_source', 'season', 'review',
)
SHORT_HEADINGS = {'win_rate': 'Винрейт', 'avg_hero_damage': 'Урон героям',
                  'avg_objective_damage': 'Урон объектам', 'avg_healing': 'Лечение',
                  'avg_souls_per_minute': 'Души / мин', 'avg_kills': 'Убийства',
                  'avg_deaths': 'Смерти', 'avg_assists': 'Ассисты'}
COLUMN_WIDTHS = {'name': 158, 'played_at': 150, 'match_id': 112, 'team_names': 110,
                 'matches': 66, 'wins': 66, 'losses': 90, 'win_rate': 82, 'kda': 64,
                 'avg_kills': 98, 'avg_deaths': 90, 'avg_assists': 92,
                 'avg_hero_damage': 126, 'avg_objective_damage': 130, 'avg_healing': 106,
                 'avg_souls_per_minute': 109, 'duration_seconds': 112, 'account_id': 112}


def _sort_key(value):
    if value is None or value == '':
        return (2, '')
    try:
        number = Decimal(str(value))
        if number.is_finite():
            return (0, number)
    except InvalidOperation:
        pass
    return (1, str(value).casefold())


class HistoryTableProxy(QSortFilterProxyModel):
    """Search displayed rows and sort numeric columns numerically."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.terms = ()
        self.column_filters = {}

    def set_query(self, query):
        terms = tuple(query.casefold().split())
        if self.terms != terms:
            if hasattr(self, 'endFilterChange'):
                self.beginFilterChange()
                self.terms = terms
                self.endFilterChange(QSortFilterProxyModel.Direction.Rows)
            else:
                self.terms = terms
                self.invalidateFilter()

    def lessThan(self, left, right):
        model = self.sourceModel()
        lkey = _sort_key(model.rows[left.row()][left.column()])
        rkey = _sort_key(model.rows[right.row()][right.column()])
        if (lkey[0] == 2) != (rkey[0] == 2):
            return (lkey[0] != 2) if self.sortOrder() == Qt.SortOrder.AscendingOrder else (lkey[0] == 2)
        return lkey < rkey

    def set_column_filter(self, column, query):
        query=query.strip().casefold()
        if query:self.column_filters[column]=query
        else:self.column_filters.pop(column,None)
        self.invalidateFilter()

    def clear_column_filters(self):
        self.column_filters.clear()
        self.invalidateFilter()

    def filterAcceptsRow(self, source_row, parent):
        row=self.sourceModel().rows[source_row]
        for column,term in self.column_filters.items():
            if column>=len(row) or term not in str(row[column] if row[column] is not None else '').casefold():
                return False
        if not self.terms:
            return True
        text = ' '.join('' if cell is None else str(cell) for cell in row).casefold()
        return all(term in text for term in self.terms)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if role == Qt.ItemDataRole.TextAlignmentRole and index.isValid():
            source = self.mapToSource(index)
            value = self.sourceModel().rows[source.row()][source.column()]
            if _sort_key(value)[0] == 0:
                return Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        return super().data(index, role)


def searchable_table(parent):
    view = table_view(parent)
    source = view.model()
    proxy = HistoryTableProxy(view)
    proxy.setSourceModel(source)
    view.setModel(proxy)
    view.setSortingEnabled(True)
    return view


def column_filter_button(view,tr,parent,on_change=lambda:None):
    """Independent AND-ed column search. Sorting via the normal headers remains."""
    button=QPushButton(tr('Фильтры столбцов'))
    menu=QMenu(button)
    button.setMenu(menu)
    proxy=view.model()
    def refresh_caption():
        n=len(proxy.column_filters)
        button.setText(tr('Фильтры столбцов')+(f' ({n})' if n else ''))
        on_change()
    def choose(column):
        model=proxy.sourceModel()
        old=proxy.column_filters.get(column,'')
        query,ok=QInputDialog.getText(parent,tr('Фильтр столбца'),str(model.headers[column]),text=old)
        if ok:
            proxy.set_column_filter(column,query)
            refresh_caption()
    def reset():
        proxy.clear_column_filters();refresh_caption()
    def populate():
        menu.clear()
        for i,name in enumerate(proxy.sourceModel().headers):
            if view.isColumnHidden(i):continue
            active=proxy.column_filters.get(i)
            action=menu.addAction(f'{name} · {active}' if active else str(name))
            action.triggered.connect(lambda _=False,c=i:choose(c))
        menu.addSeparator()
        menu.addAction(tr('Сбросить фильтры столбцов'),reset)
    menu.aboutToShow.connect(populate)
    header=view.horizontalHeader()
    header.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
    def context(point):
        col=header.logicalIndexAt(point)
        if col>=0:choose(col)
    header.customContextMenuRequested.connect(context)
    button.refresh_caption=refresh_caption
    return button


def replace_rows(view, headers, rows, *, full_headers=()):
    view.model().sourceModel().replace(headers, rows, export_headers=full_headers)


def export_value(value):
    if isinstance(value, list):
        return json.dumps(value, ensure_ascii=False)
    return '' if value is None else value


class HistoryPanel(QWidget):
    def __init__(self, store, translate, parent=None, *, open_error='', configure_tournaments=None,
                 copy_tournament_url=None, show_result_config=True, current_match=lambda:None,review_match=None,
                 assignment_context=lambda: (None, None)):
        super().__init__(parent)
        self.store = store
        self.open_error = open_error
        self.t = translate
        self.texts = TextBindings(translate)
        self.error = ''
        self.result_error = ''
        self.summaries = []
        self.matches = []
        self.teams = []
        self.copy_tournament_url = copy_tournament_url
        self.assignment_context = assignment_context
        self.current_match = current_match
        self.review_match = review_match

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        self._filter_timer = QTimer(self, singleShot=True, interval=280)
        self._filter_timer.timeout.connect(self.refresh)
        group = self.texts.bind(QGroupBox(), 'Фильтры истории', 'setTitle')
        filters = QVBoxLayout(group)
        filters.setSpacing(6)
        self.filters = {}
        primary = QHBoxLayout()
        player = self._filter_field('account_id')
        player.setClearButtonEnabled(True)
        self.texts.bind(player, 'Игрок: ник, Steam Account ID или SteamID64', 'setPlaceholderText')
        primary.addWidget(player, 2)
        self.period = choice()
        self._compact_choice(self.period)
        self.texts.bind(self.period, 'Период', 'setAccessibleName')
        self._refresh_periods()
        self.period.currentIndexChanged.connect(self.period_changed)
        primary.addWidget(self.period, 1)
        self.advanced_button = self.texts.bind(QPushButton(), 'Доп. фильтры')
        self.advanced_button.setCheckable(True)

        reset = self.texts.bind(QPushButton(), 'Сбросить')
        reset.clicked.connect(self.reset)
        primary.addWidget(reset)
        detail = QWidget()
        detail_layout = QVBoxLayout(detail)
        detail_layout.addLayout(primary)
        detail.setVisible(False)
        self.advanced_button.toggled.connect(detail.setVisible)

        scope = QGridLayout()
        scope.setVerticalSpacing(3)
        self.tournament_filter = choice()
        self.team_filter = choice()
        self.opponent_filter = choice()
        for column, (caption, field) in enumerate((('Турнир', self.tournament_filter),
                                                   ('Команда', self.team_filter),
                                                   ('Соперник', self.opponent_filter))):
            self._compact_choice(field)
            name = self.texts.bind(QLabel(), caption)
            name.setBuddy(field)
            scope.addWidget(name, 0, column)
            scope.addWidget(field, 1, column)
            scope.setColumnStretch(column, 1)
        filters.addLayout(scope)
        scope.addWidget(self.advanced_button, 1, 3)
        filters.addWidget(detail)
        for column in (1, 2):
            for row in (0, 1):
                widget = scope.itemAtPosition(row,column).widget()
                widget.hide()
                self.advanced_button.toggled.connect(widget.setVisible)
        self.tournament_filter.currentIndexChanged.connect(self.scope_changed)
        self.team_filter.currentIndexChanged.connect(self.scope_changed)
        self.opponent_filter.currentIndexChanged.connect(self.refresh)

        self.advanced_filters = QWidget()
        advanced = QGridLayout(self.advanced_filters)
        advanced.setContentsMargins(0, 3, 0, 0)
        advanced.setVerticalSpacing(3)
        for column, key in enumerate(('start', 'end', 'season', 'hero_id')):
            field = self._filter_field(key)
            name = self.texts.bind(QLabel(), FILTERS[key][0])
            name.setBuddy(field)
            advanced.addWidget(name, 0, column)
            if key in ('start', 'end'):
                field.textChanged.connect(self._date_changed)
                date_row = QHBoxLayout()
                date_row.setSpacing(3)
                date_row.addWidget(field, 1)
                calendar = QPushButton('…')
                calendar.setFixedWidth(29)
                self.texts.bind(calendar, 'Выбрать дату', 'setToolTip')
                self.texts.bind(calendar, FILTERS[key][0], 'setAccessibleName')
                calendar.clicked.connect(lambda _=False, key=key: self._choose_date(key))
                date_row.addWidget(calendar)
                advanced.addLayout(date_row, 1, column)
            else:
                advanced.addWidget(field, 1, column)
            advanced.setColumnStretch(column, 1)
        self.advanced_filters.hide()
        self.advanced_button.toggled.connect(self.advanced_filters.setVisible)
        filters.addWidget(self.advanced_filters)
        layout.addWidget(group)

        actions = QHBoxLayout()
        self.incomplete = self.texts.bind(QCheckBox(), 'Незавершённые')
        self.texts.bind(self.incomplete, 'Включить незавершённые', 'setToolTip')
        self.texts.bind(self.incomplete, 'Включить незавершённые', 'setAccessibleName')
        self.incomplete.toggled.connect(self.refresh)
        actions.addWidget(self.incomplete)
        actions.addStretch(1)
        refresh = self.texts.bind(QPushButton(), 'Обновить')
        refresh.clicked.connect(self.refresh)
        actions.addWidget(refresh)
        self.result_button = self.texts.bind(QPushButton(), 'Результат матча…')
        self.result_button.clicked.connect(self.edit_result)
        self.result_button.setEnabled(self.store is not None)
        actions.addWidget(self.result_button)
        self.export_menu = self._menu_button(actions, 'Экспорт')
        self._menu_action(self.export_menu, 'Сохранить CSV…', lambda: self.choose_export('csv'))
        self._menu_action(self.export_menu, 'Сохранить JSON…', lambda: self.choose_export('json'))
        self.export_menu.addSeparator()
        self.tournament_buttons = [
            self._menu_action(self.export_menu, 'URL турнира · JSON', lambda: self.copy_tournament('json')),
            self._menu_action(self.export_menu, 'URL турнира · CSV', lambda: self.copy_tournament('csv')),
        ]
        self.tournament_menu = self._menu_button(actions, 'Турниры')
        if configure_tournaments is not None:
            self._menu_action(self.tournament_menu, 'Настройка турниров', configure_tournaments).setEnabled(self.store is not None)
        self._menu_action(self.tournament_menu, 'Турнир для матчей…', self.edit_tournament).setEnabled(self.store is not None)
        self.result_sync = DsmResultSync(self.store, self.t, self)
        self.sync_menu = self._menu_button(actions, 'HUD')
        self._menu_action(self.sync_menu, 'Финальные снимки HUD…', self.open_final_matches).setEnabled(self.store is not None)
        self._menu_action(self.sync_menu, 'Промежуточные снимки HUD…', lambda: self.open_final_matches(intermediate=True)).setEnabled(self.store is not None)
        self.sync_menu.addSeparator()
        sync_actions = []
        for caption, button in (
                ('Синхронизация результатов HUD…', self.result_sync.configure_button),
                ('Обновить контекст Main', self.result_sync.refresh_button),
                ('Повторить отправку', self.result_sync.retry_button)):
            button.hide()
            if button is self.result_sync.configure_button and not show_result_config:
                continue
            sync_actions.append((self._menu_action(self.sync_menu, caption, button.click), button))
        self.sync_menu.aboutToShow.connect(lambda: self._sync_action_states(sync_actions))
        self._sync_action_states(sync_actions)
        detail_layout.addLayout(actions)
        layout.addWidget(self.result_sync)

        search = QHBoxLayout()
        self.table_query = QLineEdit()
        self.table_query.setClearButtonEnabled(True)
        self.texts.bind(self.table_query, 'Поиск в таблице: Match ID, имя, команда', 'setPlaceholderText')
        self.texts.bind(self.table_query, 'Поиск в таблице', 'setAccessibleName')
        self.texts.bind(self.table_query, 'Поиск только в таблицах. Экспорт использует фильтры истории.', 'setToolTip')
        self.table_query.textChanged.connect(self._search_tables)
        search.addWidget(self.table_query, 1)
        self.open_match_button = self.texts.bind(QPushButton(), 'Открыть матч')
        self.open_match_button.clicked.connect(self.open_match)
        self.open_match_button.setEnabled(False)
        search.addWidget(self.open_match_button)
        self.review_button=self.texts.bind(QPushButton(),'Подтвердить матч…')
        self.review_button.clicked.connect(self.confirm_selected)
        search.addWidget(self.review_button)
        layout.addLayout(search)

        self.notice = label('', subtle=True)
        self.notice.setProperty('i18nUserData', True)
        layout.addWidget(self.notice)
        self.tabs = QTabWidget()
        self.summary_table = searchable_table(self.tabs)
        self.match_table = searchable_table(self.tabs)
        self.column_filter=column_filter_button(self.match_table,self.t,self,self._column_filter_changed)
        detail_layout.addWidget(self.column_filter)
        self.team_table = searchable_table(self.tabs)
        self._table_keys = {}
        self._table_columns = {}
        for view, caption in ((self.summary_table, 'Сводка по игрокам'), (self.match_table, 'Матчи'),
                              (self.team_table, 'Команды')):
            view.sortByColumn(0, Qt.SortOrder.AscendingOrder)
            self.tabs.addTab(view, self.t(caption))
        self.tabs.setCurrentWidget(self.match_table)
        self.match_table.sortByColumn(1, Qt.SortOrder.DescendingOrder)
        self.match_table.doubleClicked.connect(self.open_match)
        self.match_table.selectionModel().currentChanged.connect(self._update_open_match)
        self.tabs.currentChanged.connect(self._update_open_match)
        layout.addWidget(self.tabs, 1)
        self.refresh_tournaments()

    @staticmethod
    def _compact_choice(field):
        field.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        field.setMinimumContentsLength(11)

    def _filter_field(self, key):
        caption, placeholder = FILTERS[key]
        field = self.texts.bind(QLineEdit(), placeholder, 'setPlaceholderText')
        self.texts.bind(field, caption, 'setAccessibleName')
        field.returnPressed.connect(self.refresh)
        field.textChanged.connect(lambda *_: self._filter_timer.start())
        self.filters[key] = field
        return field

    def _menu_button(self, row, caption):
        button = self.texts.bind(QPushButton(), caption)
        menu = QMenu(button)
        button.setMenu(menu)
        row.addWidget(button)
        return menu

    def _menu_action(self, menu, caption, callback):
        action = self.texts.bind(menu.addAction(''), caption)
        action.triggered.connect(callback)
        return action

    @staticmethod
    def _sync_action_states(pairs):
        for action, button in pairs:
            action.setEnabled(button.isEnabled())

    def _refresh_periods(self):
        options(self.period, [(key, self.t(caption)) for key, caption in PERIODS],
                self.period.currentData() or 'all')

    def _date_changed(self):
        with QSignalBlocker(self.period):
            self.period.setCurrentIndex(self.period.findData('custom'))
        self.advanced_button.setChecked(True)

    def period_changed(self, *_):
        period = self.period.currentData()
        if period == 'custom':
            self.advanced_button.setChecked(True)
            self.refresh()
            return
        timezone = getattr(self.store, 'timezone', None)
        today = datetime.now(timezone).date() if timezone else date.today()
        days = {'today': 0, '7d': 6, '30d': 29}.get(period)
        with QSignalBlocker(self.filters['start']), QSignalBlocker(self.filters['end']):
            self.filters['start'].setText((today - timedelta(days=days)).isoformat() if days is not None else '')
            self.filters['end'].setText(today.isoformat() if days is not None else '')
        self.refresh()

    def _choose_date(self, key):
        field = self.filters[key]
        dialog = QDialog(self)
        dialog.setWindowTitle(self.t('Выбрать дату'))
        layout = QVBoxLayout(dialog)
        calendar = QCalendarWidget(dialog)
        current = QDate.fromString(field.text(), 'yyyy-MM-dd')
        if current.isValid():
            calendar.setSelectedDate(current)
        calendar.clicked.connect(dialog.accept)
        layout.addWidget(calendar)
        buttons = QDialogButtonBox()
        buttons.addButton(self.t('Применить'), QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.addButton(self.t('Отмена'), QDialogButtonBox.ButtonRole.RejectRole)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        if dialog.exec():
            field.setText(calendar.selectedDate().toString('yyyy-MM-dd'))
            self.refresh()
        dialog.deleteLater()

    def reset(self):
        for field in self.filters.values():
            with QSignalBlocker(field):
                field.clear()
        with QSignalBlocker(self.period), QSignalBlocker(self.tournament_filter), QSignalBlocker(self.incomplete):
            self.period.setCurrentIndex(self.period.findData('all'))
            self.tournament_filter.setCurrentIndex(0)
            self.incomplete.setChecked(False)
        self.table_query.clear()
        self.match_table.model().clear_column_filters()
        self.column_filter.refresh_caption()
        self.advanced_button.setChecked(False)
        self.scope_changed()

    def refresh_tournaments(self):
        events = self.store.tournaments() if self.store else []
        options(self.tournament_filter, [(None, self.t('Все турниры и обычные матчи')),
                                         (0, self.t('Обычные матчи')), *identity_choices(events)],
                self.tournament_filter.currentData())
        self.scope_changed()

    def scope_changed(self, *_):
        tournament = self.tournament_filter.currentData()
        old_team, old_opponent = self.team_filter.currentData(), self.opponent_filter.currentData()
        teams = identity_choices(self.store.tournament_teams(tournament)) if tournament and self.store else []
        options(self.team_filter, [(None, self.t('Все команды')), *teams], old_team)
        team = self.team_filter.currentData()
        opponents = [(key, name) for key, name in teams if key != team] if team else []
        options(self.opponent_filter, [(None, self.t('Все соперники')), *opponents], old_opponent)
        self.team_filter.setEnabled(bool(teams))
        self.opponent_filter.setEnabled(bool(opponents))
        for button in self.tournament_buttons:
            button.setEnabled(bool(tournament) and self.copy_tournament_url is not None)
        self.refresh()

    def refresh(self, *_):
        self._filter_timer.stop()
        filters = {key: field.text().strip() for key, field in self.filters.items() if field.text().strip()}
        filters['include_incomplete'] = self.incomplete.isChecked()
        filters.update(tournament_id=self.tournament_filter.currentData(), team_id=self.team_filter.currentData(),
                       opponent_id=self.opponent_filter.currentData())
        player = filters.get('account_id', '')
        find_player = bool(player and not player.isdecimal())
        if find_player:
            filters.pop('account_id')
        elif player and len(player) <= 20:
            number = int(player)
            account = number - 76561197960265728
            if 0 < account <= 0xffffffff:
                filters['account_id'] = str(account)
        self.summaries, self.matches, self.teams, self.error = [], [], [], ''
        if self.store is not None:
            try:
                for key in ('start', 'end'):
                    if key in filters:
                        value = date.fromisoformat(filters[key])
                        if value.isoformat() != filters[key]:
                            raise ValueError
                        filters[key] = value
            except ValueError:
                self.error = 'Введите даты в формате ГГГГ-ММ-ДД.'
            if not self.error and 'start' in filters and 'end' in filters and filters['start'] > filters['end']:
                self.error = 'Начальная дата должна быть не позже конечной.'
            if not self.error:
                try:
                    self.summaries, self.matches, self.teams = self.store.history_views(**filters)
                except (ValueError, OverflowError):
                    self.error = 'Даты выходят за поддерживаемый диапазон.'
                except SqliteError:
                    self.error = 'Не удалось открыть локальную историю.'
        else:
            self.error = 'Не удалось открыть локальную историю.'
        if find_player:
            player = player.casefold()
            self.summaries = [row for row in self.summaries if any(
                player in name.casefold() for name in (row['name'], *row['nicknames']))]
            identities = {row['identity'] for row in self.summaries}
            self.matches = [{**row, 'players': [item for item in row['players'] if item['identity'] in identities]}
                            for row in self.matches]
            self.matches = [row for row in self.matches if row['players']]
        self.render()
        return not self.error

    def render(self):
        if self.error:
            notice = self.t(self.error)
            if self.store is None and self.open_error:
                notice += f' {self.t(self.open_error)}'
        elif self.matches:
            notice = self.t('Матчей: {matches} · Игроков: {players}', matches=len(self.matches),
                            players=len(self.summaries))
            notice += ' · ' + self.t('Команд: {teams}', teams=len(self.teams))
        else:
            notice = self.t('Матчи по этим фильтрам не найдены. Сбросьте фильтры.')
        self.notice.setText(notice)
        show_tournament = bool(self.tournament_filter.currentData() or any(row['tournament_id'] for row in self.matches))
        fields = {key: SUMMARY_FIELDS[key] for key in SUMMARY_DISPLAY_ORDER}
        if show_tournament:
            fields = {'name': SUMMARY_FIELDS['name'], 'team_names': 'Команды', **fields}
        self._replace_table(self.summary_table, fields, self.summaries, 'identity',
                            (self.summary_cells(row, fields) for row in self.summaries))
        available_match_fields = {**MATCH_FIELDS, **TOURNAMENT_MATCH_FIELDS} if show_tournament else MATCH_FIELDS
        match_fields = {key: available_match_fields[key] for key in MATCH_DISPLAY_ORDER if key in available_match_fields}
        self._replace_table(self.match_table, match_fields, self.matches, 'match_id',
                            (self.history_match_cells(row, match_fields) for row in self.matches))
        team_fields = {key: TEAM_FIELDS[key] for key in TEAM_DISPLAY_ORDER}
        self._replace_table(self.team_table, team_fields, self.teams, 'team_id',
                            (self.summary_cells(row, team_fields) for row in self.teams))
        self._update_tab_counts()
        self._update_open_match()

    def _replace_table(self, view, fields, records, id_key, rows):
        model = view.model()
        current = model.mapToSource(view.currentIndex())
        old_keys = self._table_keys.get(view, ())
        selected = old_keys[current.row()] if current.isValid() and current.row() < len(old_keys) else None
        keys = tuple(record[id_key] for record in records)
        self._table_keys[view] = keys
        old_columns = self._table_columns.get(view, ())
        new_columns = tuple(fields)
        sort_key = old_columns[model.sortColumn()] if 0 <= model.sortColumn() < len(old_columns) else None
        sort_order = model.sortOrder()
        widths = {key: view.columnWidth(i) for i, key in enumerate(old_columns)}
        self._table_columns[view] = new_columns
        def heading(key, value):
            short = self.t(SHORT_HEADINGS.get(key, value))
            return f"{self.t('Ср.')} {short}" if key.startswith('avg_') and key in SHORT_HEADINGS else short

        replace_rows(view, (heading(key, value) for key, value in fields.items()), rows,
                     full_headers=(self.t(value) for value in fields.values()))
        if old_columns != new_columns:
            model.clear_column_filters()
            if view is self.match_table:self.column_filter.refresh_caption()
            for index, key in enumerate(new_columns):
                view.setColumnWidth(index, widths.get(key, COLUMN_WIDTHS.get(key, 125)))
            if sort_key not in fields:
                sort_key = 'played_at' if view is self.match_table else new_columns[0]
                sort_order = Qt.SortOrder.DescendingOrder if view is self.match_table else Qt.SortOrder.AscendingOrder
            view.sortByColumn(new_columns.index(sort_key), sort_order)
        if selected is not None and selected in keys:
            column_key = old_columns[current.column()] if 0 <= current.column() < len(old_columns) else None
            column = new_columns.index(column_key) if column_key in new_columns else 0
            source = model.sourceModel().index(keys.index(selected), column)
            index = model.mapFromSource(source)
            if index.isValid():
                view.setCurrentIndex(index)

    def _update_tab_counts(self):
        captions = ('Сводка по игрокам', 'Матчи', 'Команды')
        for index, caption in enumerate(captions):
            count = self.tabs.widget(index).model().rowCount()
            self.tabs.setTabText(index, f'{self.t(caption)} ({count})')

    def _search_tables(self, query):
        for view in (self.summary_table, self.match_table, self.team_table):
            view.model().set_query(query)
        self._update_tab_counts()
        self._update_open_match()

    def _column_filter_changed(self):
        self._update_tab_counts()
        self._update_open_match()

    def _update_open_match(self, *_):
        match=self.selected_match()
        self.open_match_button.setEnabled(match is not None)
        self.open_match_button.setVisible(match is not None)
        available=bool(self.review_match and match and match.get('final') and match.get('tournament_id'))
        self.review_button.setEnabled(available)
        self.review_button.setVisible(available)
        self.column_filter.setVisible(self.tabs.currentWidget() is self.match_table)

    def confirm_selected(self):
        match=self.selected_match()
        if self.review_match and match and match.get('final') and match.get('tournament_id'):
            self.review_match(match['match_id'])

    @staticmethod
    def summary_cells(row, fields=SUMMARY_FIELDS):
        def cell(value):
            if isinstance(value, float):
                return f'{value:.2f}'
            if isinstance(value, list):
                return ', '.join(value)
            return value

        return tuple(cell(row.get(key)) for key in fields)

    def history_match_cells(self, row, fields):
        values = {**row, 'played_at': datetime.fromtimestamp(row['played_at']).strftime('%Y-%m-%d %H:%M'),
                  'final': self.t('Завершён' if row['final'] else 'Незавершён'),
                  'winning_side': row.get('winner_team') or TEAMS.get(row['winning_side']),
                  'result_source': self.t(RESULT_SOURCES.get(row.get('result_source'), '')),
                  'review': self.t('Требует подтверждения') if needs_roster_review(row) else '—'}
        return tuple(values.get(key) for key in fields)

    def retranslate(self):
        self.texts.update()
        self._refresh_periods()
        self._update_tab_counts()
        self.result_sync.retranslate()
        self.refresh_tournaments()

    def selected_match(self):
        index = self.match_table.model().mapToSource(self.match_table.currentIndex())
        return self.matches[index.row()] if (self.tabs.currentWidget() is self.match_table and index.isValid()
                                             and index.row() < len(self.matches)) else None

    def open_match(self, *_):
        match = self.selected_match()
        if match is None:
            return
        if self.review_match and needs_roster_review(match):
            self.review_match(match['match_id'])
            return
        dialog = QDialog(self)
        dialog.setWindowTitle(f"{self.t('Матчи')} · #{match['match_id']}")
        dialog.resize(970, 530)
        layout = QVBoxLayout(dialog)
        teams = ' — '.join((match['amber_team'] or 'Amber', match['sapphire_team'] or 'Sapphire'))
        result = match.get('winner_team') or TEAMS.get(match['winning_side']) or '—'
        layout.addWidget(label(f"{teams} · {self.t('Победитель')}: {result}"))
        layout.addWidget(label(f"{self.t('Дата матча')}: {datetime.fromtimestamp(match['played_at']):%Y-%m-%d %H:%M} · "
                               f"{self.t('Длительность, с')}: {export_value(match['duration_seconds'])}", subtle=True))
        layout.addWidget(label(self.t('Состав по текущим фильтрам истории'), subtle=True))
        players = searchable_table(dialog)
        records = [{**player, 'team_name': player.get('team_name') or TEAMS.get(player.get('side'), '')}
                   for player in match['players']]
        replace_rows(players, (self.t(value) for value in PLAYER_DETAIL_FIELDS.values()),
                     (self.summary_cells(record, PLAYER_DETAIL_FIELDS) for record in records))
        players.sortByColumn(0, Qt.SortOrder.AscendingOrder)
        layout.addWidget(players, 1)
        buttons = QDialogButtonBox()
        buttons.addButton(self.t('Закрыть'), QDialogButtonBox.ButtonRole.RejectRole)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        dialog.exec()
        dialog.deleteLater()

    def open_final_matches(self, *, intermediate=False):
        """The game-confirmed archive is separate from operator tournament results."""
        if self.store is None:
            return
        dialog = QDialog(self)
        dialog.setWindowTitle(self.t('Промежуточные снимки HUD…' if intermediate else 'Финальные снимки HUD…'))
        dialog.resize(1120, 580)
        layout = QVBoxLayout(dialog)
        layout.addWidget(label(self.t(
            'Снимки, отправленные оператором во время матча. Не подтверждают победителя.' if intermediate else
            'Автоматически сохранённые финальные данные игры. Не изменяют результаты турнира.'), subtle=True))
        filters = QHBoxLayout()
        chooser = QComboBox()
        chooser.setAccessibleName(self.t('Match ID'))
        filters.addWidget(chooser, 1)
        refresh = QPushButton(self.t('Обновить'))
        filters.addWidget(refresh)
        layout.addLayout(filters)
        view = searchable_table(dialog)
        layout.addWidget(view, 1)
        notice = QLabel()
        layout.addWidget(notice)
        buttons = QDialogButtonBox()
        csv_button = buttons.addButton(self.t('Сохранить CSV…'), QDialogButtonBox.ButtonRole.ActionRole)
        json_button = buttons.addButton(self.t('Сохранить JSON…'), QDialogButtonBox.ButtonRole.ActionRole)
        buttons.addButton(self.t('Закрыть'), QDialogButtonBox.ButtonRole.RejectRole)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        records = []
        fields = ('matchId', 'observedAt', 'gameClock', 'winningSide', 'team', 'name', 'hero',
                  'kills', 'deaths', 'assists', 'souls', 'heroDamage', 'objectiveDamage', 'healing')
        captions = ('Match ID', 'Дата матча', 'Длительность', 'Победитель', 'Команда', 'Игрок', 'Герой',
                    'Убийства', 'Смерти', 'Ассисты', 'Души', 'Урон героям', 'Урон объектам', 'Лечение')

        if intermediate:
            fields = tuple(field for field in fields if field != 'winningSide')
            captions = tuple(caption for caption in captions if caption != 'Победитель')

        def selected():
            ident = chooser.currentData()
            return [record for record in records if not ident or record['matchId'] == ident]

        def table_rows():
            for record in selected():
                snapshot = record['snapshot']
                common = (record['matchId'], datetime.fromtimestamp(record['observedAt']).isoformat(sep=' ', timespec='seconds'),
                          snapshot.get('gameClock'), TEAMS.get(snapshot.get('winningSide')))
                if intermediate:
                    common = common[:-1]
                has_players = False
                for team in snapshot.get('teams', []):
                    for player in team.get('players', []):
                        if not player:
                            continue
                        has_players = True
                        yield (*common, team.get('name') or TEAMS.get(team['side']), player.get('name'),
                               player.get('hero') or player.get('heroId'), player.get('kills'), player.get('deaths'),
                               player.get('assists'), player.get('souls'), player.get('heroDamage'),
                               player.get('objectiveDamage'), player.get('healing', player.get('heroHealing')))
                if not has_players:
                    yield (*common, *([None] * (len(fields) - len(common))))

        def render():
            replace_rows(view, tuple(map(self.t, captions)), table_rows())
            csv_button.setEnabled(bool(selected()))
            json_button.setEnabled(bool(selected()))

        def reload():
            try:
                records[:] = self.store.intermediate_matches() if intermediate else self.store.final_matches()
            except SqliteError:
                notice.setText(self.t('Не удалось открыть локальную историю.'))
                return
            options(chooser, [(None, self.t('Все матчи')),
                              *((ident, '#' + ident) for ident in dict.fromkeys(r['matchId'] for r in records))], chooser.currentData())
            notice.setText(self.t('Промежуточных снимков: {count}' if intermediate else 'Финальных снимков: {count}', count=len(records)))
            render()

        def export(fmt):
            path, _ = QFileDialog.getSaveFileName(dialog, self.t('Сохранить историю'),
                                                  f'{"intermediate" if intermediate else "final"}-matches.{fmt}', f'{fmt.upper()} (*.{fmt})')
            if not path:
                return
            data = (json.dumps(selected(), ensure_ascii=False, indent=2) if fmt == 'json'
                    else csv_text(fields, table_rows()))
            try:
                Path(path).write_text(data, encoding='utf-8')
                notice.setText(self.t('История сохранена.'))
            except OSError as error:
                notice.setText(str(error))

        chooser.currentIndexChanged.connect(render)
        refresh.clicked.connect(reload)
        csv_button.clicked.connect(lambda: export('csv'))
        json_button.clicked.connect(lambda: export('json'))
        reload()
        dialog.exec()
        dialog.deleteLater()

    def edit_tournament(self, *, use_current=False):
        if self.store is None:
            return
        current_id, fallback = self.assignment_context()
        match = None if use_current else self.selected_match()
        if match is None and current_id:
            records = self.store.matches(match_id=str(current_id), include_incomplete=True)
            match = next(iter(records), {'match_id': str(current_id)})
        dialog = MatchAssignmentDialog(self, self.store, self.t, match,
                                       fallback or self.tournament_filter.currentData())
        if dialog.exec():
            self.refresh()
        dialog.deleteLater()

    def copy_tournament(self, file_format):
        tournament = self.tournament_filter.currentData()
        if not tournament or not self.copy_tournament_url:
            return
        tab = self.tabs.currentWidget()
        view = 'teams' if tab is self.team_table else 'matches' if tab is self.match_table else 'players'
        identifier = export_id(tournament, view, self.team_filter.currentData(), self.opponent_filter.currentData())
        copied = self.copy_tournament_url(identifier, file_format)
        if copied:
            self.notice.setText(self.t('Скопировано.'))
        elif copied is None:
            self.notice.setText(self.t('Откройте LAN-доступ в разделе «Экспорт», чтобы скопировать ссылку.'))
        else:
            self.notice.setText(self.t('Не удалось скопировать в буфер обмена Windows. Выделите ссылку и повторите.'))

    def edit_result(self):
        match = self.selected_match()
        choice = ''
        if match:
            choice = ('incomplete' if not match['final'] else
                      {2: 'amber', 3: 'sapphire'}.get(match['winning_side'], 'finished'))
        dialog = QDialog(self)
        dialog.setWindowTitle(self.t('Результат матча…'))
        form = QFormLayout(dialog)
        match_id = QLineEdit(match['match_id'] if match else '')
        form.addRow('Match ID', match_id)
        outcome = QComboBox()
        def update_winners(*_):
            selected = outcome.currentData() or choice
            context = self.result_sync.context
            names = {}
            if context and context['matchId'] == match_id.text().strip():
                names = {team['side']: team['name'] for team in context['teams']}
            elif match and match['match_id'] == match_id.text().strip():
                names = {2: match.get('amber_team'), 3: match.get('sapphire_team')}
            options(outcome, [('', self.t('Выберите результат')), *((key, names.get(side) or self.t(caption))
                              for key, (caption, side, _) in OUTCOMES.items())], selected)
            live=self._current_for(match_id.text().strip())
            if live and str(live.get('matchId'))==match_id.text().strip():
                outcome.addItem(self.t('Возобновить автоматическое сохранение'),'resume')
                if selected=='resume':
                    outcome.setCurrentIndex(outcome.findData('resume'))
            for key, side in (('amber', 2), ('sapphire', 3)):
                if names.get(side):
                    outcome.setItemData(outcome.findData(key), True, USER_TEXT_ROLE)
        update_winners()
        match_id.textChanged.connect(update_winners)
        form.addRow(self.t('Результат'), outcome)
        if self.result_sync.active:
            form.addRow(label(self.result_sync.notice.text(), subtle=True))
        form.addRow(label(self.t('Чтобы выбрать матч в таблице, откройте вкладку «Матчи» и включите незавершённые.'),
                          subtle=True))
        error = label('', subtle=True)
        form.addRow(error)
        buttons = QDialogButtonBox()
        buttons.addButton(self.t('Сохранить'), QDialogButtonBox.ButtonRole.AcceptRole).setObjectName('primary')
        buttons.addButton(self.t('Отмена'), QDialogButtonBox.ButtonRole.RejectRole)
        form.addRow(buttons)

        def submit():
            if self.apply_result(match_id.text(), outcome.currentData()):
                dialog.accept()
            else:
                error.setText(self.t(self.result_error))

        buttons.accepted.connect(submit)
        buttons.rejected.connect(dialog.reject)
        dialog.exec()
        dialog.deleteLater()

    def _current_for(self,match_id):
        current=self.current_match()
        rows=current if isinstance(current,(list,tuple)) else [current]
        return next((r for r in rows if isinstance(r,dict) and str(r.get('matchId'))==str(match_id)),None)

    def apply_result(self, match_id, outcome):
        try:
            match_id = validate_match_id(match_id.strip())
        except ValueError:
            self.result_error = 'Укажите числовой Match ID.'
            return False
        current=self._current_for(match_id)
        current_live=(current and str(current.get('matchId'))==match_id and
                      current.get('nativeMatchLive') is True and current.get('matchEnded') is False)
        if outcome=='resume':
            try:
                if not current_live or self.store is None:
                    raise ValueError('Нет подтверждённых данных текущего матча.')
                self.store.resume_legacy_final(match_id,current)
            except (ValueError,SqliteError) as error:
                self.result_error=str(error)
                return False
            self.result_error=''
            self.refresh()
            return True
        if current_live:
            self.result_error='Матч ещё идёт. Дождитесь подтверждённого завершения игры.'
            return False
        if outcome not in OUTCOMES:
            self.result_error = 'Выберите результат'
            return False
        _, side, final = OUTCOMES[outcome]
        try:
            changed = self.store is not None and self.result_sync.save_result(match_id, side, final)
        except ValueError as error:
            self.result_error = str(error)
            return False
        except SqliteError:
            self.result_error = 'Не удалось сохранить результат матча.'
            return False
        if not changed:
            self.result_error = 'Матч с таким ID отсутствует в локальной истории.'
            return False
        self.result_error = ''
        self.refresh()
        return True

    def save_export(self, path, file_format):
        if not self.refresh():
            return
        if file_format == 'json':
            document = json.dumps({'matches': self.matches, 'summary': self.summaries, 'teams': self.teams},
                                  ensure_ascii=False, indent=2)
        elif self.tabs.currentWidget() is self.team_table:
            document = csv_text(TEAM_COLUMNS, ([export_value(row[key]) for key in TEAM_COLUMNS] for row in self.teams))
        elif self.tabs.currentWidget() is self.match_table:
            headers = (*MATCH_FIELDS, *TOURNAMENT_MATCH_FIELDS, 'winner_team', *RESULT_FIELDS)
            records = ({**row, **player} for row in self.matches for player in row['players'])
            document = csv_text(headers, ([export_value(row.get(key)) for key in headers] for row in records))
        else:
            document = csv_text(PLAYER_COLUMNS, ([export_value(row[key]) for key in PLAYER_COLUMNS]
                                                        for row in self.summaries))
        try:
            Path(path).write_bytes(document.encode('utf-8'))
        except OSError as error:
            self.notice.setText(str(error))
            return
        self.notice.setText(self.t('История сохранена.'))

    def choose_export(self, file_format):
        suffix = file_format.upper()
        path, _ = QFileDialog.getSaveFileName(self, self.t('Сохранить историю'), f'history.{file_format}',
                                              f'{suffix} (*.{file_format})')
        if path:
            self.save_export(path, file_format)
