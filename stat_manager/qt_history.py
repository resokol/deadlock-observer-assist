"""Date, season, identity and hero filters for locally observed matches."""

import json
from datetime import date, datetime
from pathlib import Path
from sqlite3 import Error as SqliteError

from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QGridLayout, QGroupBox,
    QHBoxLayout, QLabel, QLineEdit, QPushButton, QTabWidget, QVBoxLayout, QWidget,
)

from .export_profiles import csv_text
from .history import METRICS
from .result_sync_qt import DsmResultSync
from observer_assist.i18n_qt import USER_TEXT_ROLE
from .qt_tournaments import MatchAssignmentDialog, choice, identity_choices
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
TOURNAMENT_MATCH_FIELDS = {'tournament': 'Турнир', 'amber_team': 'Команда Amber', 'sapphire_team': 'Команда Sapphire'}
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


def export_value(value):
    if isinstance(value, list):
        return json.dumps(value, ensure_ascii=False)
    return '' if value is None else value


class HistoryPanel(QWidget):
    def __init__(self, store, translate, parent=None, *, open_error='', configure_tournaments=None,
                 copy_tournament_url=None):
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

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.texts.bind(label('', subtle=True),
                                        'Локальная история наблюдений. История героев из API доступна во входящих данных.'))
        group = self.texts.bind(QGroupBox(), 'Фильтры истории', 'setTitle')
        filters = QGridLayout(group)
        self.filters = {}
        for index, (key, (caption, placeholder)) in enumerate(FILTERS.items()):
            column, row = index % 3, 2 * (index // 3)
            field = self.texts.bind(QLineEdit(), placeholder, 'setPlaceholderText')
            field.returnPressed.connect(self.refresh)
            name = self.texts.bind(QLabel(), caption)
            name.setBuddy(field)
            filters.addWidget(name, row, column)
            filters.addWidget(field, row + 1, column)
            self.filters[key] = field
        self.incomplete = self.texts.bind(QCheckBox(), 'Включить незавершённые')
        self.incomplete.toggled.connect(self.refresh)
        filters.addWidget(self.incomplete, 3, 2)
        self.tournament_filter = choice()
        self.team_filter = choice()
        self.opponent_filter = choice()
        for column, (caption, field) in enumerate((('Турнир', self.tournament_filter),
                                                   ('Команда', self.team_filter),
                                                   ('Соперник', self.opponent_filter))):
            name = self.texts.bind(QLabel(), caption)
            name.setBuddy(field)
            filters.addWidget(name, 4, column)
            filters.addWidget(field, 5, column)
        self.tournament_filter.currentIndexChanged.connect(self.scope_changed)
        self.team_filter.currentIndexChanged.connect(self.scope_changed)
        self.opponent_filter.currentIndexChanged.connect(self.refresh)
        layout.addWidget(group)
        actions = QHBoxLayout()
        for caption, action in (('Обновить', self.refresh), ('Сбросить', self.reset),
                                ('Результат матча…', self.edit_result),
                                ('Сохранить CSV…', lambda: self.choose_export('csv')),
                                ('Сохранить JSON…', lambda: self.choose_export('json'))):
            button = self.texts.bind(QPushButton(), caption)
            button.clicked.connect(action)
            actions.addWidget(button)
        actions.addStretch()
        layout.addLayout(actions)
        tournament_actions = QHBoxLayout()
        self.tournament_buttons = []
        for caption, action in (('Настройка турниров', configure_tournaments),
                                ('Турнир для матчей…', self.edit_tournament),
                                ('URL турнира · JSON', lambda: self.copy_tournament('json')),
                                ('URL турнира · CSV', lambda: self.copy_tournament('csv'))):
            if action is None:
                continue
            button = self.texts.bind(QPushButton(), caption)
            button.setEnabled(self.store is not None)
            button.clicked.connect(action)
            tournament_actions.addWidget(button)
            if caption.startswith('URL'):
                self.tournament_buttons.append(button)
        tournament_actions.addStretch()
        layout.addLayout(tournament_actions)
        self.result_sync = DsmResultSync(self.store, self.t, self)
        layout.addWidget(self.result_sync)
        self.notice = label('', subtle=True)
        self.notice.setProperty('i18nUserData', True)
        layout.addWidget(self.notice)
        self.tabs = QTabWidget()
        self.summary_table = table_view(self.tabs)
        self.match_table = table_view(self.tabs)
        self.team_table = table_view(self.tabs)
        self.tabs.addTab(self.summary_table, self.t('Сводка по игрокам'))
        self.tabs.addTab(self.match_table, self.t('Матчи'))
        self.tabs.addTab(self.team_table, self.t('Команды'))
        layout.addWidget(self.tabs, 1)
        self.refresh_tournaments()

    def reset(self):
        for field in self.filters.values():
            field.clear()
        self.tournament_filter.setCurrentIndex(0)
        self.incomplete.setChecked(False)
        self.refresh()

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
        filters = {key: field.text().strip() for key, field in self.filters.items() if field.text().strip()}
        filters['include_incomplete'] = self.incomplete.isChecked()
        filters.update(tournament_id=self.tournament_filter.currentData(), team_id=self.team_filter.currentData(),
                       opponent_id=self.opponent_filter.currentData())
        player = filters.get('account_id', '')
        find_player = bool(player and not player.isdecimal())
        if find_player:
            filters.pop('account_id')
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
        else:
            notice = self.t('Матчи по этим фильтрам не найдены. Для записи нужен Match ID.')
        self.notice.setText(notice)
        show_tournament = bool(self.tournament_filter.currentData() or any(row['tournament_id'] for row in self.matches))
        fields = {'name': SUMMARY_FIELDS['name'], 'team_names': 'Команды', **SUMMARY_FIELDS} if show_tournament else SUMMARY_FIELDS
        self.summary_table.model().replace((self.t(value) for value in fields.values()),
                                           (self.summary_cells(row, fields) for row in self.summaries))
        match_fields = {'match_id': 'Match ID', **TOURNAMENT_MATCH_FIELDS, **MATCH_FIELDS} if show_tournament else MATCH_FIELDS
        self.match_table.model().replace((self.t(value) for value in match_fields.values()),
                                         (self.match_cells(row, show_tournament) for row in self.matches))
        self.team_table.model().replace((self.t(value) for value in TEAM_FIELDS.values()),
                                        (self.summary_cells(row, TEAM_FIELDS) for row in self.teams))

    @staticmethod
    def summary_cells(row, fields=SUMMARY_FIELDS):
        def cell(value):
            if isinstance(value, float):
                return f'{value:.2f}'
            if isinstance(value, list):
                return ', '.join(value)
            return value

        return tuple(cell(row.get(key)) for key in fields)

    def match_cells(self, row, show_tournament=False):
        cells = (row['match_id'], datetime.fromtimestamp(row['played_at']).strftime('%Y-%m-%d %H:%M'),
                row['season'], self.t('Завершён' if row['final'] else 'Незавершён'),
                row.get('winner_team') or TEAMS.get(row['winning_side']), self.t(RESULT_SOURCES.get(row.get('result_source'), '')),
                row['duration_seconds'])
        return (cells[0], *(row.get(key) for key in TOURNAMENT_MATCH_FIELDS), *cells[1:]) if show_tournament else cells

    def retranslate(self):
        self.texts.update()
        self.tabs.setTabText(0, self.t('Сводка по игрокам'))
        self.tabs.setTabText(1, self.t('Матчи'))
        self.tabs.setTabText(2, self.t('Команды'))
        self.result_sync.retranslate()
        self.refresh_tournaments()

    def selected_match(self):
        index = self.match_table.currentIndex()
        return self.matches[index.row()] if self.tabs.currentWidget() is self.match_table and index.isValid() else None

    def edit_tournament(self):
        if self.store is None:
            return
        dialog = MatchAssignmentDialog(self, self.store, self.t, self.selected_match(),
                                       self.tournament_filter.currentData())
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
        if self.copy_tournament_url(identifier, file_format):
            self.notice.setText(self.t('Скопировано.'))
        else:
            self.notice.setText(self.t('Откройте LAN-доступ в разделе «Экспорт», чтобы скопировать ссылку.'))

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

    def apply_result(self, match_id, outcome):
        try:
            match_id = validate_match_id(match_id.strip())
        except ValueError:
            self.result_error = 'Укажите числовой Match ID.'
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
