"""Read-only tournament analytics shared by HUD Manager Gold and Stat Manager.

The data provider projects only confirmed tournament history into Gold's
stable identity schema; this page does not alter matches, teams or settings.
"""
from pathlib import Path
from sqlite3 import Error as SqliteError

from PySide6.QtCore import QIODevice, QSaveFile, Qt
from PySide6.QtWidgets import (QCheckBox,QComboBox, QFileDialog, QGridLayout, QHBoxLayout, QLabel, QInputDialog,
                               QPushButton, QSizePolicy, QTabWidget, QVBoxLayout, QWidget)

from observer_assist.hud_export import encode_export, overlay_export
from observer_assist.tournament_analytics import tournament_analytics
from .qt_widgets import label, options, table_view


WIN_RATE = ('Доля побед', 'Win rate')
PLAYER_METRICS = ('soulsPerMinute', 'heroDamage', 'heroHealing', 'killParticipation',
                  'objectiveDamage', 'heroDps','kills', 'kda', 'winRate')
METRICS = {
    'kda': ('KDA', 'KDA'),
    'winRate': WIN_RATE,
    'soulsPerMinute': ('Души/мин', 'Souls/min'),
    'heroDamage': ('Урон героям', 'Hero damage'),
    'heroDps': ('DPS героям', 'Hero DPS'),
    'heroHealing': ('Лечение героев', 'Hero healing'),
    'killParticipation': ('Участие в убийствах', 'Kill participation'),
    'objectiveDamage': ('Урон объектам', 'Objective damage'),
    'kills': ('Убийства', 'Kills'),
    'souls': ('Души', 'Souls'),
    'shortestMatch': ('Самый короткий матч', 'Shortest match'),
    'longestMatch': ('Самый длинный матч', 'Longest match'),
}
NAME = ('Игрок', 'Player')
TEAM = ('Команда', 'Team')
MATCHES = ('Матчи', 'Matches')
WINS = ('Победы', 'Wins')
LOSSES = ('Поражения', 'Losses')
HERO = ('Герой', 'Hero')
METRIC = ('Показатель', 'Metric')
VALUE = ('Значение', 'Value')
SAMPLES = ('Замеры (n)', 'Samples (n)')


TABLES = {
    'leaders': (('Лидеры по категориям', 'Category leaders'),
                (METRIC, ('Место', 'Rank'), NAME, TEAM, VALUE, SAMPLES, MATCHES)),
    'players': (('Игроки', 'Players'), (NAME, TEAM, MATCHES, WINS, *[METRICS[k] for k in PLAYER_METRICS])),
    'playerHeroes': (('Игроки и герои', 'Player heroes'), (NAME, TEAM, HERO, MATCHES, WINS, WIN_RATE)),
    'heroes': (('Выбор героев', 'Hero picks'), (HERO, ('Выборы', 'Picks'), WINS, WIN_RATE)),
    'builds': (('Наблюдаемые сборки', 'Observed builds'),
               (HERO, ('Предметы инвентаря', 'Inventory items'), ('Совпадения', 'Occurrences'), SAMPLES)),
    'teams': (('Команды', 'Teams'), (TEAM, MATCHES, WINS, LOSSES, WIN_RATE)),
    'records': (('Рекорды', 'Records'), (METRIC, NAME, TEAM, ('Match ID', 'Match ID'), VALUE, SAMPLES)),
    'lanes': (('Матчапы линий', 'Lane matchups'),
              (('Линия', 'Lane'), ('Первая пара', 'First duo'), ('Вторая пара', 'Second duo'),
               ('Победы первой пары в матче', 'Match wins: first duo'),
               ('Победы второй пары в матче', 'Match wins: second duo'), MATCHES)),
}


def _number(value):
    if value is None:
        return '—'
    if isinstance(value, float):
        return f'{value:.1f}'.removesuffix('.0')
    return str(value)


def _percent(value):
    return '—' if value is None else _number(value * 100) + '%'


def _metric(key, value):
    if key in ('killParticipation', 'winRate'):
        return _percent(value)
    if key == 'kda' and value is not None:
        return f'{value:.2f}'
    if key in ('shortestMatch', 'longestMatch'):
        if value is None:
            return '—'
        minutes, seconds = divmod(int(value), 60)
        return f'{minutes}:{seconds:02d}'
    return _number(value)


def _coverage(key, summary):
    return f"{_metric(key, summary['value'])} · n={summary['n']}"


class GoldAnalyticsPanel(QWidget):
    """Provider returns the unified local/native and imported Gold tournaments."""
    def __init__(self, provider, translate, parent=None, *, qualified_provider=None):
        super().__init__(parent)
        self.provider = provider
        self.translate = translate
        self.qualified_provider=qualified_provider
        self.report = None
        self._tournaments = {}
        self._error = ''
        self._provider_error = ''
        self.tables = {}
        self._labels = []
        self.setObjectName('goldAnalytics')
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self._bind(label('', subtle=True), (
            'Только подтверждённые матчи выбранного турнира. n — число наблюдений; — означает отсутствие данных.',
            'Confirmed matches in the selected tournament only. n = sample count; — means unavailable.')))
        self.control_row = QWidget()
        # The parent can shrink below the one-row toolbar's natural hint.
        # Reflow its controls before Qt clips buttons on high-DPI platforms.
        self.control_row.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.controls = QGridLayout(self.control_row)
        self.controls.setContentsMargins(0, 0, 0, 0)
        self.tournament_label = tournament_label = self._bind(QLabel(), ('Турнир', 'Tournament'))
        self.tournament = QComboBox()
        self.tournament.setObjectName('goldTournament')
        self.tournament.setProperty('i18nUserData', True)
        self.tournament.setMinimumContentsLength(8)
        self.tournament.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        tournament_label.setBuddy(self.tournament)
        self.refresh_button = refresh = self._bind(QPushButton(), ('Обновить', 'Refresh'))
        refresh.clicked.connect(self.refresh_tournaments)
        self.export_buttons = []
        for fmt in ('json', 'csv'):
            button = self._bind(QPushButton(), (f'Сохранить {fmt.upper()}…', f'Save {fmt.upper()}…'))
            button.clicked.connect(lambda checked=False, f=fmt: self.choose_export(f))
            self.export_buttons.append(button)
        layout.addWidget(self.control_row)
        self.qualified_only=self._bind(QCheckBox(),('Только прошедшие команды','Qualified teams only'))
        self.qualified_only.setVisible(qualified_provider is not None)
        self.qualified_only.toggled.connect(self._update_report)
        layout.addWidget(self.qualified_only)
        self.notice = label('', subtle=True)
        self.notice.setProperty('i18nUserData', True)
        layout.addWidget(self.notice)
        self.overlay_export_button = self._bind(QPushButton(), ('Сохранить сводку для HUD Alt+2/3/7…', 'Save HUD Alt+2/3/7 history…'))
        self.overlay_export_button.clicked.connect(self.choose_overlay_history)
        layout.addWidget(self.overlay_export_button)

        self.category_row = QWidget()
        selector_layout = QHBoxLayout(self.category_row)
        selector_layout.setContentsMargins(0, 0, 0, 0)
        category_label = self._bind(QLabel(), ('Раздел аналитики', 'Analytics category'))
        self.category_selector = QComboBox()
        self.category_selector.setObjectName('goldCategory')
        self.category_selector.setMinimumContentsLength(8)
        self.category_selector.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        category_label.setBuddy(self.category_selector)
        selector_layout.addWidget(category_label)
        selector_layout.addWidget(self.category_selector, 1)
        layout.addWidget(self.category_row)
        self.tabs = QTabWidget()
        # Enable Qt's small minimum-size hint but hide the entire tab bar in
        # compact mode. A tab bar is shown only when every tab fits.
        self.tabs.setUsesScrollButtons(True)
        self.tabs.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)
        for key, (caption, _) in TABLES.items():
            table = table_view(self.tabs)
            table.setObjectName('goldAnalytics_' + key)
            self.tables[key] = table
            self.tabs.addTab(table, self._t(*caption))
            self.category_selector.addItem(self._t(*caption), key)
        self.category_selector.currentIndexChanged.connect(self.tabs.setCurrentIndex)
        self.tabs.currentChanged.connect(self.category_selector.setCurrentIndex)
        self.tabs.tabBar().hide()
        # Keep detailed names and item lists readable with adjustable headers and
        # horizontal scroll rather than crushing all text into narrow columns.
        layout.addWidget(self.tabs, 1)
        self.tournament.currentIndexChanged.connect(self._update_report)
        self.refresh_tournaments()
        self.tables['builds'].setColumnWidth(1, 360)
        self.arrange_controls()
        self.arrange_categories()

    def arrange_controls(self):
        widgets = [self.tournament_label, self.tournament, self.refresh_button, *self.export_buttons]
        spacing = max(0, self.controls.horizontalSpacing())
        required = sum(widget.sizeHint().width() for widget in widgets) + 4 * spacing
        actions_required = sum(widget.sizeHint().width() for widget in widgets[2:]) + 2 * spacing
        mode = 0 if self.width() >= required else 1 if self.width() >= actions_required else 2
        if getattr(self, '_controls_mode', None) == mode:
            return
        self._controls_mode = mode
        for widget in widgets:
            self.controls.removeWidget(widget)
        for column in range(5):
            self.controls.setColumnStretch(column, 0)
        self.controls.addWidget(self.tournament_label, 0, 0)
        if mode == 1:
            # Full-width second row, rather than wasting the label column.
            self.controls.addWidget(self.tournament, 0, 1, 1, 2)
            for index, button in enumerate(widgets[2:]):
                self.controls.addWidget(button, 1, index)
                self.controls.setColumnStretch(index, 1)
        elif mode == 2:
            # Even larger platform text: put each action on a separate row.
            self.controls.addWidget(self.tournament, 0, 1)
            for index, button in enumerate(widgets[2:], 1):
                self.controls.addWidget(button, index, 0, 1, 2)
            self.controls.setColumnStretch(1, 1)
        else:
            for column, widget in enumerate(widgets[1:], 1):
                self.controls.addWidget(widget, 0, column)
            self.controls.setColumnStretch(1, 1)

    def wide_category_width(self):
        bar = self.tabs.tabBar()
        # Native DPI/style can yield larger tab minimums than text metrics.
        # Reserve margin for the selected bold tab and outer pane.
        return max(bar.sizeHint().width() + 8,
                   sum(bar.fontMetrics().horizontalAdvance(self.tabs.tabText(index)) + 36
                       for index in range(self.tabs.count())))

    def arrange_categories(self):
        compact = self.width() < self.wide_category_width()
        self.category_row.setVisible(compact)
        self.tabs.tabBar().setVisible(not compact)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.arrange_controls()
        self.arrange_categories()

    def _t(self, ru, en):
        # Use the shared translation dictionary for known strings and explicit
        # local translations for Gold-only terms. Never translate user content.
        translated = self.translate(ru)
        if translated != ru:
            return translated
        return en if self.translate('Матчи') != 'Матчи' else ru

    def _bind(self, widget, pair):
        self._labels.append((widget, pair))
        widget.setText(self._t(*pair))
        return widget

    def _hero(self, row):
        name = row.get('heroName')
        if name:
            return str(name)
        ident = row.get('hero')
        if ident is None:
            return '—'
        return (self._t('Герой', 'Hero') + f' #{ident}') if type(ident) is int else str(ident)

    def _lane(self, lane):
        caption = {1: ('Жёлтая', 'Yellow'), 4: ('Синяя', 'Blue'), 6: ('Зелёная', 'Green')}.get(lane)
        return self._t(*caption) if caption else _number(lane)

    def select_tournament(self, identifier):
        index = self.tournament.findData(identifier)
        if index < 0:
            return False
        self.tournament.setCurrentIndex(index)
        return True

    def refresh_tournaments(self, *_):
        selected = self.tournament.currentData()
        self._provider_error = ''
        try:
            tournaments = self.provider() or []
            self._tournaments = {row.get('localId', row['id']): row for row in tournaments}
        except (OSError, SqliteError, ValueError, KeyError, TypeError) as exc:
            self._provider_error = str(exc)
            self._tournaments = {}
        options(self.tournament, [(identifier, row['name']) for identifier, row in self._tournaments.items()],
                selected)
        self._update_report()

    def retranslate(self, *_):
        for widget, pair in self._labels:
            widget.setText(self._t(*pair))
        for index, (caption, _) in enumerate(TABLES.values()):
            self.tabs.setTabText(index, self._t(*caption))
        options(self.category_selector, [(key, self._t(*caption)) for key, (caption, _) in TABLES.items()],
                self.category_selector.currentData())
        self.arrange_controls()
        self.arrange_categories()
        self._render()

    def _update_report(self, *_):
        self._error = self._provider_error
        data = self._tournaments.get(self.tournament.currentData())
        try:
            if data and self.qualified_provider and self.qualified_only.isChecked():
                data=self.qualified_provider(self.tournament.currentData(),data)
            self.report = tournament_analytics(data) if data else None
        except (ValueError, KeyError, TypeError, SqliteError) as exc:
            self._error = str(exc)
            self.report = None
        self._render()

    def _rows(self, report):
        if not report:
            return {key: [] for key in TABLES}
        leaders = [(self._t(*METRICS[key]), rank, row['name'], row['teamName'], _metric(key, row['value']),
                    row['n'], row['matches'])
                   for key, ranked in report['leaders'].items() for rank, row in enumerate(ranked, 1)]
        # Missing categories remain explicit, not silently removed from the report.
        for key, ranked in report['leaders'].items():
            if not ranked:
                leaders.append((self._t(*METRICS[key]), '—', '—', '—', '—', 0, '—'))
        player_rows = [(row['name'], row['teamName'], row['matches'], row['wins'],
                        *[_coverage(key, row['metrics'][key]) for key in PLAYER_METRICS])
                       for row in report['players']]
        records = []
        for key, row in report['records'].items():
            row = row or {}
            records.append((self._t(*METRICS[key]), row.get('name', '—'), row.get('teamName', '—'),
                            row.get('matchId', '—'), _metric(key, row.get('value')), row.get('n', 0)))
        builds = [(self._hero(row), ' · '.join(item.get('name') or f"#{item['id']}" for item in row['items']),
                   row['matches'], row['samples']) for row in report['builds']]
        return {
            'leaders': leaders,
            'players': player_rows,
            'playerHeroes': [(row['name'], row['teamName'], self._hero(row), row['matches'], row['wins'],
                               _percent(row['winRate'])) for row in report['playerHeroes']],
            'heroes': [(self._hero(row), row['picks'], row['wins'], _percent(row['winRate'])) for row in report['heroes']],
            'builds': builds,
            'teams': [(row['name'], row['matches'], row['wins'], row['losses'], _percent(row['winRate']))
                      for row in report['teams']],
            'records': records,
            'lanes': [(self._lane(row['lane']), ' + '.join(map(self._hero, row['first'])),
                       ' + '.join(map(self._hero, row['second'])), row['firstWins'], row['secondWins'], row['matches'])
                      for row in report['lanes']],
        }

    def _render(self):
        rows = self._rows(self.report)
        for key, (_, headers) in TABLES.items():
            model = self.tables[key].model()
            model.replace([self._t(*pair) for pair in headers], rows[key], export_headers=[pair[1] for pair in headers])
        for button in (*self.export_buttons,self.overlay_export_button):
            button.setEnabled(self.report is not None)
        if self._error:
            self.notice.setText(self._t('Не удалось загрузить аналитику:', 'Could not load analytics:') + ' ' + self._error)
        elif self.report is None:
            self.notice.setText(self._t('Нет турниров. Создайте или импортируйте турнир.',
                                        'No tournaments. Create or import a tournament.'))
        else:
            title = self.report['tournamentName']
            self.notice.setText(title + ' · ' + (
                self._t('Нет подтверждённых матчей.', 'No confirmed matches.') if not self.report['matches'] else
                f"{self._t('Матчи', 'Matches')}: {self.report['matches']} · " +
                f"{self._t('Замеры игроков', 'Player samples')}: {self.report['playerSamples']} · " +
                f"{self._t('Замеры сборок', 'Build samples')}: {self.report['buildSamples']}"))

    def export_to(self, path, file_format):
        """Write the selected complete Gold analytics report, not only a visible tab."""
        if self.report is None:
            raise ValueError(self._t('Выберите турнир.', 'Select a tournament.'))
        document = overlay_export('tournament-analytics', self.report)
        body, _ = encode_export(document, file_format)
        target = QSaveFile(str(path))
        if not target.open(QIODevice.OpenModeFlag.WriteOnly):
            raise OSError(target.errorString())
        if target.write(body) != len(body):
            target.cancelWriting()
            raise OSError(target.errorString())
        if not target.commit():
            raise OSError(target.errorString())

    def choose_overlay_history(self):
        from observer_assist.dsm_overlay_history import encode_history
        self.refresh_tournaments()
        data=self._tournaments.get(self.tournament.currentData())
        if data is None:
            return
        seasons=sorted({m.get('season','') for m in data['matches']})
        season=None
        if any(seasons):
            options=[self._t('Весь турнир','Entire tournament')]+[s or self._t('Без сезона','Unlabelled') for s in seasons]
            selected,ok=QInputDialog.getItem(self,self._t('Этап турнира','Tournament stage'),
                self._t('Выберите сезон/этап','Select season/stage'),options,0,False)
            if not ok:
                return
            index=options.index(selected)
            season=seasons[index-1] if index else None
        path,_=QFileDialog.getSaveFileName(self,self._t('Сводка для HUD','HUD history'),'dsm-overlay-history.json','JSON (*.json)')
        if not path:
            return
        try:
            if self.qualified_provider and self.qualified_only.isChecked():
                data=self.qualified_provider(self.tournament.currentData(),data)
            body=encode_history(data,season=season)
            target=QSaveFile(path)
            if not target.open(QIODevice.OpenModeFlag.WriteOnly):
                raise OSError(target.errorString())
            if target.write(body)!=len(body):
                target.cancelWriting()
                raise OSError(target.errorString())
            if not target.commit():
                raise OSError(target.errorString())
        except (OSError,ValueError,TypeError) as exc:
            self.notice.setText(str(exc))
        else:
            self.notice.setText(self._t('Сводка сохранена:', 'History saved:')+' '+path)

    def choose_export(self, file_format):
        if self.report is None:
            return
        extension = file_format.upper()
        path, _ = QFileDialog.getSaveFileName(
            self, self._t('Сохранить аналитику турнира', 'Save tournament analytics'),
            f'tournament-analytics.{file_format}', f'{extension} (*.{file_format})')
        if not path:
            return
        target = Path(path)
        if not target.suffix:
            target = target.with_suffix('.' + file_format)
        try:
            self.export_to(target, file_format)
        except (OSError, ValueError) as exc:
            self.notice.setText(self._t('Не удалось сохранить:', 'Could not save:') + ' ' + str(exc))
        else:
            self.notice.setText(self._t('Аналитика сохранена:', 'Analytics saved:') + ' ' + str(target))
