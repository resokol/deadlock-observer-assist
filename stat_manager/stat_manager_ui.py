"""Qt controls and data preview for the standalone Stat Manager."""

import json
import re
import sys
from argparse import Namespace
from dataclasses import asdict, dataclass, replace
from datetime import datetime, date
from errno import EADDRINUSE
from functools import cached_property
from pathlib import Path
from queue import Empty, SimpleQueue
from secrets import token_urlsafe
from sqlite3 import Error as SqliteError
from subprocess import SubprocessError
from threading import Event, Thread
from time import monotonic, time
from types import MappingProxyType
from uuid import uuid4

from PySide6.QtCore import QIODevice, QSaveFile, QSignalBlocker, QSize, QStringListModel, Qt, QTimer
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QApplication, QBoxLayout, QButtonGroup, QCheckBox, QComboBox, QCompleter, QDialog, QFileDialog, QFormLayout, QFrame, QGridLayout,
    QGroupBox, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QMenu, QMessageBox, QPushButton, QPlainTextEdit, QSpinBox,
    QScrollArea, QSizePolicy, QStackedWidget, QTabWidget, QVBoxLayout, QWidget, QProgressBar, QTableWidget, QTableWidgetItem, QHeaderView, QAbstractItemView,
    QTreeWidget, QTreeWidgetItem,
)

from observer_assist.activation_ui import ActivationAccess
from observer_assist.database_directory import DatabaseDirectory, storage_settings, database_directory_controls
from observer_assist.companion_update_qt import CompanionUpdates
from observer_assist.hud_theme import COLORS, hud_palette, hud_stylesheet, theme_icon
from observer_assist.i18n_qt import LanguageController
from observer_assist.windows_paste import install_windows_paste

from .clipboard import copy_text
from .cloud_sync import CloudSyncEngine, load_bindings, supported_dataset
from .export_profiles import DEFAULT_PROFILE, csv_text, profile_rows, render_export
from .field_view import FIELD_CAPTIONS, SOURCE_CAPTIONS, field_records, visible_fields
from .history import HistoryStore
from .history_capture import HistoryCapture
from .named_exports import NamedDataset, export_filters, export_period, load_named_datasets
from .snapshot_archive import DEFAULT_SEGMENT_BYTES, ARCHIVE_INTERVALS
from .network_export import (
    VMIX_PLAYERS, interface_options, lan_interfaces, selected_interface, snapshot_payload, start_export, verify_export, OverlayHistoryFeed,
)
from .qt_history import HistoryPanel
from .qt_database import DatabasePanel
from .qt_gold_import import GoldImportPanel
from .qt_settings import JsonSettings, MODE_IDS, SOURCE_IDS, migrate_settings
from .qt_tournaments import needs_roster_review, choice, identity_choices
from .qt_widgets import CATEGORIES, LAYOUTS, ColumnDialog, TextBindings, column_caption, label, options, select, table_view
from .source_tv import validate_match_id
from .multi_hud import hud_urls, run_parallel, source_key, valid_frame, terminal
from .portable_backup import create_backup, restore_backup, schedule_restore, apply_restore, PENDING_RESTORE
from .final_queue import match_ids, FinalMatchQueue, FinalQueueRequests, QueueEdit, QueueRefresh
from contextlib import nullcontext
from .stat_manager import MatchState, panorama_endpoints, tournament_sync_endpoint, normalize_hud_source, run
from .table_layout import DEFAULT_COLUMNS, available_columns
from .tournament_exports import DEFAULT_GRAPHICS_SECTIONS, GRAPHICS_SECTIONS, graphics_document, graphics_id, graphics_table, match_result_context, tournament_table, export_id, season_export_id
from .win_probability import win_probability


APP_DIR = Path.home() / '.deadlock-stat-manager'
SETTINGS = APP_DIR / 'settings.json'
APP_ICON = Path(__file__).with_name('dsm.ico')
THEMES = {'light': 'Светлая тема', 'dark': 'Тёмная тема'}
PAGES = {'analytics': 'Аналитика', 'connection': 'Текущий матч', 'incoming': 'Входящие данные', 'players': 'Игроки',
         'settings': 'Настройки', 'exports': 'Экспорт', 'manual_json': 'Ручной JSON', 'database': 'База данных'}
DATABASE_TABS = {'records': 'Записи', 'history': 'История', 'import_gold': 'Импорт', 'analytics': 'Аналитика'}
EXPORT_CATEGORIES = (
    ('results','Турнир',(
        ('tournament','Результаты матчей · по Match ID'),('standings','Турнирная таблица · очки за серии'),
        ('series','Серии и техвины'),('heroes','Герои · пики и винрейт'),('records','Рекорды'),
        ('popular-heroes','Популярные герои'),('winrate-leaders','Лидеры по винрейту'),('tournament-mvp','MVP матча'),
        ('tournament-stats','Статистика турнира'),('mega-summary','Мегасводка турнира'),
        ('graphics','Графика турнира · единый JSON'))),
    ('teams','Команды',(
        ('team-results','Результаты команд · победы и поражения'),('teams-total','Команды · средние и итоги'),
        ('team-matches','Матчи команд'),('team-players','Игроки команды · средние и итоги'),
        ('team-heroes','Герои · пики и винрейт'),('team-records','Рекорды'),
        ('graphics-team','Статистика команды · единый JSON'))),
    ('players','Игроки',(
        ('players-total','Игроки · средние и итоги'),('player-matches','Показатели игроков по матчам'),
        ('player-heroes','Герои · пики и винрейт'),('player-records','Рекорды'),
        ('graphics-player','Статистика игрока · единый JSON'))),
    ('stage','Этап',(
        ('stage-matches','Результаты матчей · по Match ID'),('stage-standings','Турнирная таблица · очки за серии'),
        ('stage-series','Серии и техвины'),('stage-team-results','Результаты команд · победы и поражения'),
        ('stage-teams','Команды · средние и итоги'),('stage-players','Игроки · средние и итоги'),
        ('stage-heroes','Герои · пики и винрейт'),('stage-records','Рекорды'),
        ('graphics-stage','Статистика этапа · единый JSON'))),
    ('match','Отдельный матч',(
        ('match','Игроки · финал матча'),('match-teams','Команды · финал матча'),
        ('last-result','Итоги последнего матча'),('last-mvp','MVP последнего матча'))),
    ('broadcast','Для эфира',(
        ('hud-live','Live · игроки'),('match-live-rates','Текущие игроки · показатели в минуту'),
        ('hud-history','HUD Alt+2/3/7 · история турнира'))),
)
EXPORT_CATEGORY_MODES = {key:modes for key,_,modes in EXPORT_CATEGORIES}
EXPORT_MODE_CATEGORY = {mode:key for key,_,modes in EXPORT_CATEGORIES for mode,_ in modes}
GRAPHICS_MODES=frozenset(('graphics','graphics-team','graphics-player','graphics-stage'))
FIXED_GRAPHICS_MODES={'tournament-stats':'tournament_stats','mega-summary':'mega_summary'}
REPORT_MODE_KINDS={
    'tournament':'matches','standings':'standings','series':'series','heroes':'heroes','records':'records',
    'popular-heroes':'popular','winrate-leaders':'winrate','tournament-mvp':'mvp',
    'team-results':'teamresults','teams-total':'teams','team-matches':'matches','team-players':'players',
    'team-heroes':'heroes','team-records':'records',
    'players-total':'players','player-matches':'performances','player-heroes':'heroes','player-records':'records',
    'stage-matches':'matches','stage-standings':'standings','stage-series':'series','stage-team-results':'teamresults',
    'stage-teams':'teams','stage-players':'players','stage-heroes':'heroes','stage-records':'records',
}

FIELD_HEADERS = ('Источник', 'Показатель', 'Значение', 'Путь JSON')
HERO_HISTORY_HINTS = {
    None: 'История героев ещё не получена. Её передаёт HUD Manager.',
    'disabled': 'История героев отключена. Включите «История игроков через Deadlock API» в HUD Manager.',
    'waiting': 'История героев появится, когда HUD Manager определит аккаунты Steam и героев игроков.',
    'loading': 'HUD Manager загружает историю героев из Deadlock API…',
    'unavailable': 'Deadlock API не вернул историю героев. HUD Manager повторит запрос.',
    'ready': 'История героев получена. Пустые поля означают, что API не предоставил эти показатели.',
}
EMPTY = ('', ())
TABLE_STYLE = '''
QProgressBar { background: %(row)s; border: 0; border-radius: 4px; }
QProgressBar::chunk { background: %(accent)s; border-radius: 4px; }
QFrame#operatorCard { background: %(panel)s; border: 1px solid %(line)s; border-radius: 8px; }
QLabel#operatorValue { color: %(accent)s; font-size: 16pt; font-weight: 650; }
QLabel#operatorStatus { color: %(accent)s; font-size: 14pt; font-weight: 650; }
QLabel#operatorCardTitle { color: %(text)s; font-weight: 650; font-size: 11pt; }
QPushButton#section { padding: 8px 10px; }
QTableView { alternate-background-color: %(row)s; gridline-color: %(line)s; }
QTableView#liveMatchPlayers::item:selected { background: %(active)s; color: %(text)s; border-bottom: 1px solid %(accent)s; }
QHeaderView { padding: 0; border: 0; background: %(head)s; }
QHeaderView::section { padding: 4px 6px; }
QTabWidget::pane { border: 1px solid %(line)s; }
QTabBar::tab { background: %(row)s; color: %(text)s; border: 1px solid %(line)s; padding: 5px 10px; }
QTabBar::tab:selected { background: %(head)s; border-bottom: 2px solid %(accent)s; }
'''


@dataclass(frozen=True)
class ExportSnapshot:
    """An immutable publication shared with HTTP handler threads."""

    payload_json: str
    profiles: MappingProxyType
    players: tuple
    match_id: str | None = None
    graphics_players: tuple = ()

    @cached_property
    def encoded(self):
        return self.payload_json.encode("utf-8")

    def data(self):
        return json.loads(self.payload_json)

    def default_players(self):
        return profile_rows(*self.players)


def confirmed_result(prediction):
    return (prediction.get('status') == 'final' and prediction.get('method') == 'result'
            and (prediction.get('amber'), prediction.get('sapphire')) in ((100, 0), (0, 100)))


class StatManagerWindow(QWidget):
    def __init__(self, settings_path=None, *, start_workers=True):
        super().__init__()
        self.setObjectName('manager')
        self.setWindowIcon(QIcon(str(APP_ICON)))
        self.setMinimumSize(710, 590)
        self.resize(1120, 760)
        self.start_workers = start_workers
        self.settings = JsonSettings(settings_path if settings_path is not None else SETTINGS)
        self.directory = self.settings.path.parent
        self.profiles, self.active_id = migrate_settings(self.settings)
        self._active_profile = self.profiles[self.active_id]
        self.events = SimpleQueue()
        self.generation = 0
        self.worker = None
        self.stop_event = Event()
        self.closing = False
        self.history_dirty = False
        self._history_refresh_at = float('-inf')
        self._history_urgent = False
        self._hud_context_name = None
        self.snapshots = {'prediction': win_probability(None)}
        self.multi_selected_slot = max(1,self.settings.value('multi_selected_slot',1,type=int))
        self.multi_sources = []
        self.graphics_choices=self.settings.value('graphics_sections',{},type=dict)
        self.graphics_editing=False
        self.graphics_scope=None
        self.named_datasets = load_named_datasets(self.settings.value('named_datasets', {}, type=dict))
        self.multi_tables = {}
        self.multi_live_frames = ()
        self.parallel_active = False
        self._final_add_requests = None
        self._queue_report = {}
        self._queue_details = {}
        self._advanced_navigation = False
        self._native_match_received = float('-inf')
        self._database_live_ids = frozenset()
        self.prediction_stopped = False
        self.slots = []
        self.match_id = None
        self.base_rows = []
        self.template_table = ()
        self.template_active = False
        self.preview = ((), ())
        self.mvp = None
        self.display_match = ('Матч не получен', {})
        self.status_message = ('Укажите источник и нажмите «Подключить».', {})
        self.source_message = ('', {})
        self.lan_message = 'LAN-доступ отключён. Выберите IPv4 локальной сети.'
        self.export = None
        self.manual_documents = MappingProxyType({})
        self.lan_job = None
        self.batch_csv_job = None
        self.backup_job = None
        self.export_preview_job = None
        self.cloud_bindings=load_bindings(self.settings.value('cloud_bindings',[],type=list))
        self.cloud_engine=CloudSyncEngine()
        self.cloud_job=None
        self.cloud_statuses={}
        self.cloud_dialog=None
        self._export_preview_serial = 0
        self._export_preview_request = None
        self._export_preview_key = object()
        self._export_preview_live_at = float('-inf')
        self._export_preview_started_at = float('-inf')
        self.interface_job = None
        self.interfaces_loaded = False
        self.interface_choices = interface_options([])
        self.field_rows = ()
        self.field_sort = None
        self.field_descending = False
        self.history_store = None
        self.tournament_context = self.settings.value('capture_tournament_id',0,type=int)
        self.database_storage=DatabaseDirectory(self.settings if settings_path is not None else storage_settings('DSM'),
            self.directory, databases=('history.sqlite3',),folders=('history-backups',),archives=True)
        self.database_directory=self.database_storage.current
        try:
            restore_error=''
            if self.settings.value(PENDING_RESTORE,'',type=str):
                try:
                    apply_restore(self.settings,self.database_storage)
                except (OSError,SqliteError,ValueError) as error:
                    restore_error=str(error)
                else:
                    self.tournament_context=0
                    self.cloud_bindings=()
            self.database_directory=self.database_storage.prepare()
            if restore_error:
                self.database_storage.error='Восстановление: '+restore_error
            self.history_store = HistoryStore(self.database_directory / 'history.sqlite3')
            saved_ids=self.settings.value('final_match_ids',None,type=str)
            if saved_ids is not None:
                try:
                    active_ids=match_ids(saved_ids)
                except ValueError:
                    pass
                else:
                    self.history_store.reconcile_match_intake(active_ids)
        except (OSError, SqliteError, ValueError) as error:
            history_error = str(error)
        else:
            history_error = ''

        self.language = LanguageController(self, self.settings)
        self.t = self.language.tr
        self.texts = TextBindings(self.t)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 14)
        layout.setSpacing(12)
        layout.addWidget(self.build_header())

        self.connection_notice = self.dynamic_label()
        self.connection_notice.hide()
        layout.addWidget(self.connection_notice)
        self.gold_sync_notice = self.button('Конфликт Gold · открыть подключение', lambda: self.open_settings('Подключение'))
        self.gold_sync_notice.hide()
        layout.addWidget(self.gold_sync_notice)

        self.workspace = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self.workspace.setSpacing(14)
        layout.addLayout(self.workspace, 1)
        self.rail = QWidget()
        self.rail.setObjectName('rail')
        self.navigation = QGridLayout(self.rail)
        self.navigation.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.navigation.setContentsMargins(6, 6, 6, 6)
        self.navigation.setSpacing(4)
        self.workspace.addWidget(self.rail)
        self.sections = QStackedWidget()
        self.workspace.addWidget(self.sections, 1)
        self.section_buttons = QButtonGroup(self)
        self.section_buttons.idClicked.connect(self.sections.setCurrentIndex)
        self.page_indexes = {}

        self.settings_layout = self.add_page('settings', scrolling=True)
        self.settings_category = QComboBox()
        self.settings_layout.addWidget(self.settings_category)
        self.settings_stack = QStackedWidget()
        self.settings_layout.addWidget(self.settings_stack)
        self.settings_layout.addStretch()
        self.categories = {}
        for title in ('Подключение', 'Очередь матчей', 'Турнир и этап', 'Выгрузки', 'Инструменты экспорта', 'База данных', 'Интерфейс'):
            panel = QWidget()
            body = QVBoxLayout(panel)
            body.setAlignment(Qt.AlignmentFlag.AlignTop)
            self.categories[title] = body
            self.settings_stack.addWidget(panel)
            self.settings_category.addItem(self.t(title))
        self.settings_category.currentIndexChanged.connect(self.select_settings_category)
        self.select_settings_category(0)
        for widget in self.appearance_controls:
            self.categories['Интерфейс'].addWidget(widget)
        self.build_connection()
        self.build_players()
        self.build_exports()
        self.build_database(history_error)

        indicators = QHBoxLayout()
        indicators.setSpacing(18)
        self.match_label = self.dynamic_label()
        self.match_label.setObjectName('operatorCardTitle')
        indicators.addWidget(self.match_label)
        self.source_indicator = self.dynamic_label()
        self.source_indicator.setText(self.t('Источник · ожидание'))
        indicators.addWidget(self.source_indicator)
        self.db_indicator = self.dynamic_label()
        self.db_indicator.setText(self.t('БД · ожидание записи' if self.history_store else 'БД недоступна'))
        indicators.addWidget(self.db_indicator)
        indicators.addStretch()
        self.tournament_indicator = self.dynamic_label()
        indicators.addWidget(self.tournament_indicator)
        layout.insertLayout(1, indicators)
        self.status = self.dynamic_label()
        layout.addWidget(self.status)

        self.sections.currentChanged.connect(self.section_changed)
        self.set_theme(self.settings.value('theme', 'dark', type=str), save=False)
        self.arrange(self.width())
        if not self.settings.value('tournament_workspace_v1',False,type=bool):
            self.settings.setValue('tournament_workspace_v1',True)
            # Keep an explicitly saved legacy database tab; fresh installs
            # and other old views start on the tournament workspace.
            if self.settings.value('section','connection',type=str) not in DATABASE_TABS:
                self.settings.setValue('section','connection')
        self.open_section(self.settings.value('section', 'connection', type=str))
        self.refresh_profiles()
        self.update_network_choices()
        self.update_views()
        self.retranslate()
        self.language.languageChanged.connect(self.retranslate)
        self.timer = QTimer(self, interval=100)
        self.timer.timeout.connect(self.refresh)
        self.timer.start()
        self.cloud_timer=QTimer(self,interval=2500)
        self.cloud_timer.timeout.connect(self.cloud_sync_tick)
        if self.start_workers:
            self.cloud_timer.start()

    def restore_connection(self):
        if self.source_kind.currentData()=='panorama' or self.settings.value('resume_collection', False, type=bool):
            self.start()
        else:
            self.open_settings('Подключение')

    @property
    def active_profile(self):
        return self._active_profile

    def build_header(self):
        header = QWidget()
        header.setObjectName('header')
        self.header_layout = QBoxLayout(QBoxLayout.Direction.LeftToRight, header)
        self.header_layout.setContentsMargins(10, 7, 10, 7)
        self.header_layout.setSpacing(8)
        brand = QHBoxLayout()
        icon = QLabel()
        icon.setPixmap(self.windowIcon().pixmap(27, 27))
        brand.addWidget(icon)
        name = QLabel('Deadlock Stat Manager')
        name.setObjectName('appName')
        brand.addWidget(name)
        self.updates = CompanionUpdates('dsm', self.settings, self)
        version = self.updates.release['version']
        self.setWindowTitle(f'Deadlock Stat Manager {version}')
        version_label = QLabel(version)
        version_label.setObjectName('appVersion')
        brand.addWidget(version_label)
        brand.addStretch()
        self.header_layout.addLayout(brand, 1)

        controls = QHBoxLayout()
        controls.setSpacing(8)
        controls.addStretch()
        theme = QWidget()
        theme.setObjectName('themeSwitch')
        self.texts.bind(theme, 'Выбор темы', 'setAccessibleName')
        theme_row = QHBoxLayout(theme)
        theme_row.setContentsMargins(3, 3, 3, 3)
        theme_row.setSpacing(2)
        group = QButtonGroup(theme)
        self.theme_buttons = {}
        for value, caption in THEMES.items():
            button = self.button('', lambda _checked=False, value=value: self.set_theme(value))
            button.setObjectName('themeChoice')
            button.setCheckable(True)
            button.setFixedSize(32, 29)
            button.setIconSize(QSize(18, 18))
            self.texts.bind(button, caption, 'setToolTip')
            self.texts.bind(button, caption, 'setAccessibleName')
            group.addButton(button)
            theme_row.addWidget(button)
            self.theme_buttons[value] = button
        self.appearance_controls = (theme, self.language.selector, self.updates)
        controls.addWidget(theme)
        controls.addWidget(self.language.selector)
        controls.addWidget(self.updates)
        self.start_button = self.button('Подключить', self.start, primary=True)
        self.stop_button = self.button('Остановить', self.stop, primary=True)
        self.stop_button.hide()
        controls.addWidget(self.start_button)
        controls.addWidget(self.stop_button)
        self.header_layout.addLayout(controls)
        return header

    def add_page(self, key, *, scrolling=False, nav_caption=None):
        panel = QWidget()
        panel.setObjectName('workspace')
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(6, 4, 8, 4)
        layout.setSpacing(10)
        heading = self.texts.bind(label(''), PAGES[key])
        heading.setObjectName('workspaceHeading')
        layout.addWidget(heading)
        if scrolling:
            frame = QScrollArea()
            frame.setObjectName('workspace')
            frame.setFrameShape(QFrame.Shape.NoFrame)
            frame.setWidgetResizable(True)
            frame.setWidget(panel)
        else:
            frame = panel
        index = self.sections.addWidget(frame)
        self.page_indexes[key] = index
        button = self.texts.bind(QPushButton(), nav_caption or PAGES[key])
        button.setObjectName('section')
        button.setCheckable(True)
        self.section_buttons.addButton(button, index)
        self.navigation.addWidget(button, index, 0)
        return layout

    def open_section(self, key, *, tab=None):
        # Migrate the former top-level pages without discarding the operator's
        # last view or creating hidden phantom navigation entries.
        export_tab=None
        if key in ('players','incoming','manual_json'):
            export_tab={'players':'data','incoming':'diagnostics','manual_json':'manual'}[key]
            key='exports'
        if key == 'dashboard':
            key = 'connection'
        elif key == 'analytics' or (key == 'database' and tab == 'analytics'):
            key, tab = 'analytics', None
        elif key in DATABASE_TABS and key != 'records':
            tab, key = key, 'database'
        if key not in self.page_indexes:
            key = 'connection'
        index = self.page_indexes[key]
        self.sections.setCurrentIndex(index)
        self.section_buttons.button(index).setChecked(True)
        self.settings.setValue('section', key)
        if export_tab is not None:
            self.open_export_tool(export_tab)
        if key == 'database' and tab in self.database_tab_indexes:
            self.database_tabs.setCurrentIndex(self.database_tab_indexes[tab])
            self.settings.setValue('database_tab', tab)

    def section_changed(self, index):
        key = next(key for key, page in self.page_indexes.items() if page == index)
        self.settings.setValue('section', key)
        self.section_buttons.button(index).setChecked(True)
        if key in ('exports','settings') and self.start_workers and self.interface_job is None and len(self.interface_choices) == 1:
            self.refresh_interfaces()
        if key in ('exports','settings'):
            self.refresh_broadcast_choices()
            self.overlay_tables.refresh()
        if key == 'exports':
            self._export_tab_changed(self.export_tabs.currentIndex())
        if key == 'database':
            self.database_tab_changed(self.database_tabs.currentIndex())
        if key == 'connection':
            self.render_dashboard()
        if key == 'analytics':
            self.refresh_last_result()
            self.analytics_panel.refresh_tournaments()

    def database_tab_changed(self, index):
        key = next((key for key, value in self.database_tab_indexes.items() if value == index),None)
        if not key:
            return
        self.settings.setValue('database_tab', key)
        if self.sections.currentIndex() != self.page_indexes['database']:
            return
        if key == 'records':
            self.database_panel.refresh()
        elif key == 'history':
            self.history_panel.refresh()
        elif key == 'analytics':
            self.analytics_panel.refresh_tournaments()

    def arrange(self, width, *, force=False):
        self.workspace.setDirection(QBoxLayout.Direction.LeftToRight)
        for index, key in enumerate(('connection', 'database', 'analytics', 'exports', 'settings')):
            if key in self.page_indexes:
                button = self.section_buttons.button(self.page_indexes[key])
                self.navigation.addWidget(button, index, 0)
        self.rail.setFixedWidth(121 if width < 870 else 134)
        if hasattr(self, 'live_table'):
            self.fit_live_columns(width)

    def select_settings_category(self, index):
        self.settings_stack.setCurrentIndex(index)
        for i in range(self.settings_stack.count()):
            policy = QSizePolicy.Policy.Preferred if i == index else QSizePolicy.Policy.Ignored
            self.settings_stack.widget(i).setSizePolicy(policy, policy)
        self.settings_stack.updateGeometry()

    def open_settings(self, category):
        self.open_section('settings')
        self.settings_category.setCurrentIndex(list(self.categories).index(category))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, 'navigation'):
            self.arrange(event.size().width())

    def button(self, text, callback, *, primary=False):
        button = QPushButton()
        if text:
            self.texts.bind(button, text)
        if primary:
            button.setObjectName('primary')
        # Most action handlers take no arguments. Optional-argument methods can
        # also be invoked directly with an intended value outside the signal.
        button.clicked.connect(callback)
        return button

    @staticmethod
    def dynamic_label():
        widget = label('', subtle=True)
        widget.setProperty('i18nUserData', True)
        return widget

    def group(self, title):
        group = self.texts.bind(QGroupBox(), title, 'setTitle')
        return group, QFormLayout(group)

    def form_row(self, form, caption, field):
        name = self.texts.bind(QLabel(), caption)
        name.setBuddy(field)
        form.addRow(name, field)

    def edit_row(self, form, caption, key, *, default='', file_mode=None):
        field = QLineEdit(self.settings.value(key, default, type=str))
        field.setObjectName(key)
        self.inputs[key] = field
        widget = field
        if file_mode:
            widget = QWidget()
            row = QHBoxLayout(widget)
            row.setContentsMargins(0, 0, 0, 0)
            row.addWidget(field, 1)
            row.addWidget(self.button('Выбрать…', lambda: self.choose_file(key, file_mode)))
        self.form_row(form, caption, widget)
        return field

    def build_session_overview(self):
        self.dashboard_status = self.dynamic_label()
        self.dashboard_status.setObjectName('operatorStatus')
        self.dashboard_match = self.dynamic_label()
        self.dashboard_match.setObjectName('operatorValue')
        self.dashboard_source = self.dynamic_label()
        self.dashboard_context = self.dynamic_label()
        self.dashboard_export = self.dynamic_label()
        for widget in (self.dashboard_match, self.dashboard_status, self.dashboard_source,
                       self.dashboard_context, self.dashboard_export):
            widget.setParent(self)
            widget.hide()

    def build_live_workspace(self, layout):
        self.live_heading = self.texts.bind(label(''), '\u0422\u0435\u043a\u0443\u0449\u0438\u0435 \u0438\u0433\u0440\u043e\u043a\u0438')
        self.live_heading.setObjectName('operatorCardTitle')
        heading = QHBoxLayout()
        heading.addWidget(self.live_heading, 1)
        self.player_lookup = QLineEdit()
        self.player_lookup.setClearButtonEnabled(True)
        self.texts.bind(self.player_lookup, 'Найти игрока по нику', 'setPlaceholderText')
        self.player_lookup.setFixedWidth(180)
        self.player_lookup.textChanged.connect(self.find_live_player)
        heading.addWidget(self.player_lookup)
        layout.addLayout(heading)
        self.live_table = table_view(self)
        self.live_table.setObjectName('liveMatchPlayers')
        self.live_table.verticalHeader().setMinimumSectionSize(21)
        self.live_table.setMinimumHeight(329)
        self.live_table.verticalHeader().setDefaultSectionSize(23)
        self.live_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        self.live_table.horizontalHeader().setStretchLastSection(False)
        self.live_table.setAlternatingRowColors(True)
        layout.addWidget(self.live_table)
        self.live_player_detail = self.dynamic_label()
        self.live_player_detail.setTextFormat(Qt.TextFormat.PlainText)
        self.live_player_detail.setObjectName('operatorCardTitle')
        self.live_player_detail.hide()
        layout.addWidget(self.live_player_detail)
        self.live_table.selectionModel().currentRowChanged.connect(self._show_live_player)
        row = QHBoxLayout()
        row.addWidget(self.texts.bind(label(''), '\u0414\u0430\u043d\u043d\u044b\u0435 \u043e\u0432\u0435\u0440\u043b\u0435\u0435\u0432 HUD'))
        self.live_overlay = QComboBox()
        self.live_overlay.addItem('\u041d\u0435 \u043f\u043e\u043a\u0430\u0437\u044b\u0432\u0430\u0442\u044c', '')
        for i, key in enumerate(('stats','hero-stats','player-card','fight-recap','purchases','overview','tournament-analytics'), 1):
            self.live_overlay.addItem(f'Alt+{i}  /  {key}', key)
        row.addWidget(self.live_overlay, 1)
        self.categories['Интерфейс'].addLayout(row)
        self.live_overlay_table = table_view(self)
        self.live_overlay_table.setMinimumHeight(180)
        self.live_overlay_table.horizontalHeader().setStretchLastSection(True)
        layout.addWidget(self.live_overlay_table)
        self.live_overlay_table.hide()
        self.live_overlay.currentIndexChanged.connect(lambda *_: self.render_live_workspace())

    def find_live_player(self, query):
        query = query.strip().casefold()
        for row, values in enumerate(self.live_table.model().rows):
            if query and query in str(values[1]).casefold():
                self.live_table.selectRow(row)
                return
        self.live_table.clearSelection()
        self.live_table.setCurrentIndex(self.live_table.model().index(-1, -1))

    def _show_live_player(self, *_):
        model = self.live_table.model()
        index = self.live_table.currentIndex()
        if not index.isValid() or index.row() >= len(model.rows):
            self.live_player_detail.clear()
            self.live_player_detail.hide()
            return
        team, player, hero, kda, souls = model.rows[index.row()][:5]
        self.live_player_detail.setText(f'{player}  ·  {hero}  ·  {team}      K/D/A  {kda}      {self.t("Души")}  {souls}')
        self.live_player_detail.show()

    def render_live_workspace(self):
        from observer_assist.match_analytics import number
        from .qt_manual_json import overlay_data
        from .network_export import iter_fields, snapshot_payload
        if not hasattr(self, 'live_table'):
            return
        frame = self.snapshots.get('match') or {}
        if not frame.get('teams'):
            from .hud_feed import bundle_frame
            cached = bundle_frame(self.snapshots.get('hud'))
            if cached and cached.get('matchId') == str(frame.get('matchId') or self.match_id):
                frame = cached
        clock = str(frame.get('gameClock') or '').split(':')
        seconds = int(clock[0])*60+int(clock[1]) if len(clock)==2 and all(x.isdecimal() for x in clock) else 0
        def value(v):
            return '-' if v is None else str(v)
        def rate(v):
            n = number(v)
            return round(n*60/seconds) if n is not None and seconds > 0 else None
        rows = []
        raw_names = []
        from .hud_feed import matching_player_slot, merge_player_fields, player_values
        retained = {}
        if frame.get('matchId') and str(frame['matchId']) == str(self.match_id):
            for side, slot, known in self.slots:
                retained.setdefault(side, {})[slot] = known
        for team in frame.get('teams') or []:
            for player in team.get('players') or []:
                if not isinstance(player, dict):
                    continue
                raw_names.append(player.get('name'))
                side = team.get('side')
                candidates = retained.get(side, {})
                known = candidates.get(matching_player_slot(player, candidates))
                row = player_values(player)
                if known:
                    merge_player_fields(row, player_values(known), same_tick=True)
                souls = row.get('souls')
                kda = [row.get(k) for k in ('kills','deaths','assists')]
                damage_rate = rate(row.get('heroDamage'))
                if damage_rate is None:
                    damage_rate = row.get('damagePerMinute')
                team_name = team.get('name') or {2: 'Amber', 3: 'Sapphire'}.get(side, side)
                rows.append((value(team_name), value(player.get('displayName') or player.get('name')),
                             value(player.get('hero')), '/'.join(value(v) for v in kda),
                             value(souls), value(rate(souls)), value(damage_rate),
                             value(row.get('healing')), value(row.get('objectiveDamage'))))
        from observer_assist.pov_match_data import read_pov_snapshot
        order = read_pov_snapshot(self.snapshots.get('pov'), by_position=True)
        if (order and order.match_id and order.match_id == str(frame.get('matchId'))
                and len(set(raw_names)) == len(raw_names) == 12 and set(raw_names) == set(order.names)):
            by_name = dict(zip(raw_names, rows))
            rows = [by_name[name] for name in order.names]
        headers = ('\u041a\u043e\u043c\u0430\u043d\u0434\u0430','\u0418\u0433\u0440\u043e\u043a','\u0413\u0435\u0440\u043e\u0439','K/D/A','\u0414\u0443\u0448\u0438','\u0414\u0443\u0448\u0438/\u043c\u0438\u043d','\u0423\u0440\u043e\u043d/\u043c\u0438\u043d','\u041b\u0435\u0447\u0435\u043d\u0438\u0435','\u041e\u0431\u044a\u0435\u043a\u0442\u044b')
        self.live_table.model().replace(tuple(self.t(h) for h in headers), rows,
                                        export_headers=tuple(self.t(h) for h in headers))
        if self.player_lookup.text().strip():
            self.find_live_player(self.player_lookup.text())
        self._show_live_player()
        self.fit_live_columns(self.width())
        selected = self.live_overlay.currentData()
        self.live_overlay_table.setVisible(bool(selected))
        if selected:
            data = overlay_data(snapshot_payload(self.snapshots, []))
            fields = list(iter_fields(data[selected])) if selected in data else []
            self.live_overlay_table.model().replace(('\u041f\u043e\u043b\u0435','\u0418\u0433\u0440\u043e\u043a','\u0417\u043d\u0430\u0447\u0435\u043d\u0438\u0435'), fields)

    def fit_live_columns(self, width):
        header = self.live_table.horizontalHeader()
        compact = width < 900
        if not header.count() or getattr(self, '_compact_live_columns', None) == compact:
            return
        self._compact_live_columns = compact
        header.setSectionResizeMode(QHeaderView.ResizeMode.Fixed if compact else QHeaderView.ResizeMode.ResizeToContents)
        if compact:
            for column, pixels in ((0, 60), (3, 43), (4, 48), (5, 50), (6, 50), (7, 45), (8, 45)):
                header.resizeSection(column, pixels)
        for column in (1, 2):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.Stretch)

    def build_sync_group(self, layout):
        group, form = self.group('Синхронизация турнира')
        self.sync_group = group
        self.sync_enabled = self.texts.bind(QCheckBox(), 'Автоматически получать турнир из HUD Manager')
        self.sync_enabled.setChecked(True)
        self.settings.setValue('tournament_sync',True)
        self.sync_enabled.toggled.connect(self.sync_preference_changed)
        form.addRow(self.sync_enabled)
        self.gold_sync_message = 'Ожидание подключения к HUD Manager.'
        self.gold_sync_status = self.dynamic_label()
        self.gold_sync_report = self.dynamic_label()
        self.gold_sync_report_message = ('', {})
        form.addRow(self.gold_sync_status)
        form.addRow(self.gold_sync_report)
        form.addRow(self.texts.bind(label('', subtle=True),
            'Турнир, команды и игроки берутся из HUD автоматически. Подтверждённые матчи сохраняются без дубликатов.'))
        button = self.button('Настроить запись результатов в Main…',
                             lambda: self.history_panel.result_sync.configure())
        button.setEnabled(self.history_store is not None)
        form.addRow(button)
        form.addRow(self.texts.bind(label('', subtle=True),
            'Код DSM берётся в HUD Manager → Синхронизация наблюдателей по LAN. '
            'Это код записи результатов, не ключ выдачи JSON.'))
        layout.addWidget(group)
        group.hide()

    def build_database(self, history_error):
        layout = self.add_page('database', scrolling=True)
        self.database_tabs = QTabWidget()
        self.database_tab_indexes = {}
        self.database_panel = DatabasePanel(self.history_store, self.t, self, open_error=history_error)
        self.database_panel.changed.connect(self.database_data_changed)
        self.database_panel.current_live_match=self._current_database_matches
        self.history_panel = HistoryPanel(self.history_store, self.t, self, open_error=history_error,
                                          copy_tournament_url=self.copy_tournament_url,
                                          show_result_config=False,current_match=self._all_current_native_matches,
                                          assignment_context=lambda: (self.display_match[1].get('match'), self.tournament_context))
        self.history_panel.result_sync.set_settings(self.settings)
        self.gold_import_panel = GoldImportPanel(self.history_store, self.t, self)
        self.gold_import_panel.imported.connect(self.gold_data_changed)
        from .qt_gold_analytics import GoldAnalyticsPanel
        self.analytics_panel = GoldAnalyticsPanel(
            lambda: self.history_store.tournament_analytics_data() if self.history_store else [], self.t, self,
            qualified_provider=lambda tid,data:self.history_store.qualified_overlay_data(tid,data))
        for button in (*self.analytics_panel.export_buttons,self.analytics_panel.overlay_export_button):
            button.hide()
        self.history_panel.export_menu.menuAction().setVisible(False)
        # QMenu is attached to a button; hide that button too.
        self.history_panel.export_menu.parentWidget().hide()
        for key, widget in (('records', self.database_panel), ('history', self.history_panel),
                            ('import_gold', self.gold_import_panel)):
            content = QWidget()
            content_layout = QVBoxLayout(content)
            content_layout.setContentsMargins(8, 8, 8, 8)
            content_layout.addWidget(widget, 1)
            self.database_tab_indexes[key] = self.database_tabs.addTab(content,self.t(DATABASE_TABS[key]))
        storage_controls=database_directory_controls(self,self.database_storage,self.t)
        backup_button=self.button('Резервная копия…',lambda:None)
        backup_button.setObjectName('portableBackup')
        backup_menu=QMenu(backup_button)
        create_action=backup_menu.addAction(self.t('Создать архив БД…'),self.create_portable_backup)
        create_action.setEnabled(self.history_store is not None)
        backup_menu.addAction(self.t('Восстановить из архива…'),self.restore_portable_backup)
        cancel_restore=backup_menu.addAction(self.t('Отменить ожидающее восстановление'),self.cancel_portable_restore)
        backup_menu.aboutToShow.connect(lambda:cancel_restore.setVisible(bool(self.settings.value(PENDING_RESTORE,'',type=str))))
        backup_button.setMenu(backup_menu)
        self.backup_button=backup_button
        storage_controls.layout().itemAt(1).layout().addWidget(backup_button)
        self.categories['База данных'].addWidget(storage_controls)
        layout.addWidget(self.database_tabs,1)
        initial = self.settings.value('database_tab', 'history', type=str)
        self.database_tabs.setCurrentIndex(self.database_tab_indexes.get(initial,0))
        self.database_tabs.currentChanged.connect(self.database_tab_changed)
        analytics_layout = self.add_page('analytics', scrolling=True)
        tabs = QTabWidget()
        self.analysis_tabs = tabs
        analytics_layout.addWidget(tabs)
        summary = QWidget()
        body = QVBoxLayout(summary)
        self.last_result = self.dynamic_label()
        self.last_result.setWordWrap(True)
        self.last_result.setTextFormat(Qt.TextFormat.PlainText)
        body.addWidget(self.last_result)
        self.last_players = table_view(self)
        self.last_players.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        body.addWidget(self.last_players)
        tabs.addTab(summary, self.t('Итоги последнего матча'))
        tabs.addTab(self.analytics_panel, self.t('Аналитика турнира'))

    def refresh_last_result(self):
        match = self.history_store.latest_completed_match() if self.history_store else {}
        parts = []
        if match:
            result = match_result_context(self.history_store, match)
            parts.extend((f"Match ID {match['match_id']}", f"{self.t('Победитель')} {result['winner_team'] or '—'}"))
            if result['series_id'] is not None:
                title = result['series_title'] or self.t('Серия')
                fmt = f" BO{result['best_of']}" if result['best_of'] else ''
                parts.append(f"{title}{fmt}  {result['series_team_a']} {result['series_score_a']}"
                             f" : {result['series_score_b']} {result['series_team_b']}")
                if result['series_winner']:
                    parts.append(f"{self.t('Победитель серии')} {result['series_winner']}")
        self.last_result.setText('  ·  '.join(parts) or self.t('Нет завершённых матчей'))
        rows = [(p.get('team_name') or {2:'Amber',3:'Sapphire'}.get(p.get('side'), '—'),
                 p.get('name'), *(p.get(k) for k in ('kills','deaths','assists')))
                for p in match.get('players', ())]
        self.last_players.model().replace((self.t('Команда'), self.t('Игрок'), 'K', 'D', 'A'), rows)


    def create_portable_backup(self):
        if self.backup_job is not None or not self.history_store:
            return
        try:
            queue=match_ids(self.final_ids_edit.toPlainText())
            if not self.save_settings():
                return
            self.history_store.register_match_intake(queue,self.tournament_context,self.season_input.text())
        except (ValueError,OSError,SqliteError) as error:
            QMessageBox.warning(self,self.t('Резервная копия'),str(error))
            return
        filename,_=QFileDialog.getSaveFileName(self,self.t('Создать архив БД'),
            str(Path.home()/('DSM-'+datetime.now().strftime('%Y-%m-%d_%H-%M-%S')+'.zip')),'ZIP (*.zip)')
        if not filename:
            return
        path=Path(filename)
        if path.suffix.lower()!='.zip':
            path=path.with_suffix('.zip')
        self._portable_job('backup',lambda:create_backup(self.database_directory/'history.sqlite3',path,queue))

    def restore_portable_backup(self):
        if self.backup_job is not None:
            return
        archive,_=QFileDialog.getOpenFileName(self,self.t('Восстановить из архива'),'','ZIP (*.zip)')
        if not archive:
            return
        folder=QFileDialog.getExistingDirectory(self,self.t('Выберите отдельную пустую папку для восстановления'))
        if not folder:
            return
        try:
            target=self.database_storage.validate_target(folder)
            if target==self.database_storage.current or self.database_storage.current in target.parents:
                raise ValueError('Выберите отдельную пустую папку вне текущей базы.')
        except (OSError,ValueError) as error:
            QMessageBox.warning(self,self.t('Резервная копия'),str(error))
            return
        if QMessageBox.question(self,self.t('Восстановление БД'),
            self.t('После перезапуска будет подключена восстановленная база и её очередь Match ID. Текущая база останется нетронутой. Настройки источников и облачных выгрузок потребуется привязать заново. Продолжить?'))!=QMessageBox.StandardButton.Yes:
            return
        self._portable_job('restore',lambda:restore_backup(archive,target))

    def cancel_portable_restore(self):
        pending=self.settings.value(PENDING_RESTORE,'',type=str)
        self.settings.remove(PENDING_RESTORE)
        try:
            self.settings.sync()
        except OSError as error:
            self.settings.setValue(PENDING_RESTORE,pending)
            QMessageBox.warning(self,self.t('Резервная копия'),str(error))
            return
        self.set_status('Восстановление отменено. Файлы сохранены.')

    def _portable_job(self,kind,action):
        self.backup_button.setEnabled(False)
        self.set_status('Обработка архива БД…')
        def work():
            try: result,error=action(),None
            except Exception as exc: result,error=None,str(exc)
            self.events.put((None,'portable_backup',(kind,result,error)))
        self.backup_job=Thread(target=work,daemon=True)
        self.backup_job.start()

    def receive_portable_backup(self,kind,result,error):
        self.backup_job=None
        self.backup_button.setEnabled(True)
        if error is None and kind=='restore':
            try: schedule_restore(self.settings,result)
            except OSError as exc: error=str(exc)
        if error:
            self.set_status('Ошибка архива БД')
            QMessageBox.warning(self,self.t('Резервная копия'),error)
        elif kind=='restore':
            self.set_status('База восстановлена. Перезапустите DSM.')
            QMessageBox.information(self,self.t('Резервная копия'),self.t('Архив восстановлен. Закройте и снова запустите DSM. Исходная база не изменена.')+'\n'+str(result))
        else:
            self.set_status('Архив БД сохранён.')
            QMessageBox.information(self,self.t('Резервная копия'),str(result))

    def sync_preference_changed(self, checked):
        self.settings.setValue('tournament_sync', checked)
        if self.worker is None:
            self.gold_sync_message = ('Ожидание подключения к HUD Manager.' if checked
                                      else 'Автоматическая синхронизация отключена.')
            self.gold_sync_status.setText(self.t(self.gold_sync_message))
        self.save_settings()
        self._update_capture_mode()

    def _auto_hud_tournament(self):
        contexts=self.settings.value('hud_source_contexts',{},type=dict)
        configured=[self.inputs['source'].text(),*self.additional_sources.toPlainText().splitlines()]
        return (self.source_kind.currentData() == 'panorama' and self.sync_enabled.isChecked()
                and not any(source_key(url) in contexts for url in configured if url.strip())
                and tournament_sync_endpoint(self.inputs['source'].text().strip()) is not None)

    def _parallel_tournament_fallback(self):
        return (self.source_kind.currentData()=='panorama' and
                (bool(self.additional_sources.toPlainText().strip()) or bool(self.final_ids_edit.toPlainText().strip())))

    def _update_capture_mode(self):
        if hasattr(self,'capture_tournament') and hasattr(self,'sync_enabled'):
            # The selection is also the intake context for future Match IDs.
            # Do not hide it just because automatic HUD sync is configured.
            locked=self.worker is not None and not self.parallel_active
            self.capture_tournament.setEnabled(self.history_store is not None and not locked)
            if self.history_store is None:
                hint='Локальная база данных недоступна.'
            elif locked:
                hint='Остановите текущий сбор, чтобы изменить турнир.'
            elif self._auto_hud_tournament():
                hint='Для добавляемых Match ID используется выбранный турнир. Точный контекст HUD имеет приоритет.'
            else:
                hint=''
            self.capture_tournament.setToolTip(self.t(hint) if hint else '')
            self.capture_tournament_hint.setText(self.t(hint) if hint else '')
            self.capture_tournament_hint.setVisible(bool(hint))
            self.render_dashboard()

    def render_dashboard(self):
        if not hasattr(self, 'source_kind'):
            return
        self.dashboard_status.setText(self.t(self.status_message[0], **self.status_message[1]))
        title, values = self.display_match
        if 'clock' in values and not values['clock']:
            values = {**values, 'clock': self.t('таймер недоступен')}
        final_only=self.source_kind.currentData()=='final_ids'
        self.dashboard_match.setText(self.t('Сбор финалов по Match ID') if final_only else self.t(title, **values))
        self.dashboard_export.hide()
        self.dashboard_source.setText(self.t('Источник: {name} · Игроков: {count}',
            name=self.source_kind.currentText() or '—', count=self.live_table.model().rowCount() or len(self.slots)))
        if self._auto_hud_tournament() and (self._parallel_tournament_fallback() or self.tournament_context and not self._hud_context_name):
            context=self.t('Турнир по умолчанию: {name} · точный контекст HUD имеет приоритет',name=self.capture_tournament.currentText())
        elif self._auto_hud_tournament():
            context = self.t('Турнир HUD: {name}', name=self._hud_context_name or self.t('Ожидание данных'))
        else:
            context = self.t('Новые матчи: {name}', name=self.capture_tournament.currentText())
        self.dashboard_context.setText(context)
        if hasattr(self,'tournament_indicator'):
            self.tournament_indicator.setText(' · '.join(filter(None, (context, self.stage_context))))
        profile = self.active_profile.name
        if self.active_id == 'default' and profile == DEFAULT_PROFILE.name:
            profile = self.t(profile)
        self.dashboard_export.setText(self.t('Профиль: {name} · {status}', name=profile,
            status=self.t('LAN-доступ открыт.' if self.export else 'Сетевой доступ отключён.')))
        self.gold_sync_status.setText(self.t(self.gold_sync_message if self.sync_enabled.isChecked()
                                            or self.worker is not None else 'Автоматическая синхронизация отключена.'))
        self.gold_sync_report.setText(self.t(self.gold_sync_report_message[0], **self.gold_sync_report_message[1]))
        self.gold_sync_report.setVisible(bool(self.gold_sync_report_message[0]))

    def database_data_changed(self):
        self._queue_details.clear()
        self.render_final_queue()
        self.refresh_tournaments()
        self.history_panel.refresh()

    def gold_data_changed(self):
        self.database_data_changed()
        if self.sections.currentIndex() == self.page_indexes['analytics']:
            self.refresh_last_result()
        if self.sections.currentIndex() == self.page_indexes['database']:
            self.database_panel.refresh()

    def import_sync_gold(self, document):
        """Use the same atomic importer as manual previews, off the GUI thread."""
        from .hud_import import preview_hud_import, apply_hud_import
        if self.history_store is None or document is None:
            return None, None
        try:
            report = preview_hud_import(self.history_store, document, live_context=True)
            if not report.get('conflicts'):
                report = apply_hud_import(self.history_store, document, live_context=True)
            if report.get('applied') and document.get('tournaments'):
                report['active_tournament'] = document['tournaments'][0]['name']
            return report, None
        except (ValueError, OSError, SqliteError) as error:
            return None, str(error)

    def sync_gold(self, result):
        report, error = result
        if error is not None:
            self.gold_sync_report_message = ('Не удалось импортировать: {error}', {'error': error})
        elif report is not None:
            if report.get('conflicts'):
                self.gold_sync_report_message = ('Конфликты синхронизации: {details}', {
                    'details': '\n'.join(map(str, report['conflicts']))})
            elif report.get('applied'):
                if report.get('active_tournament'):
                    self._hud_context_name = report['active_tournament']
                skipped = len(report.get('skipped_local_matches') or ())
                counts = {'new': report.get('new_matches', 0), 'existing': report.get('existing_matches', 0)}
                if skipped:
                    self.gold_sync_report_message = ('Gold сохранён · новые: {new} · существующие: {existing} · локально пропущено: {skipped}',
                        {**counts, 'skipped': skipped})
                else:
                    self.gold_sync_report_message = ('Gold сохранён · новые матчи: {new} · существующие: {existing}', counts)
                self.gold_data_changed()
        conflict = bool(error or (report and report.get('conflicts')))
        self.gold_sync_notice.setVisible(conflict)
        self.render_dashboard()

    def build_connection(self):
        layout = self.add_page('connection', scrolling=True)
        self.inputs = {}
        self.build_session_overview()
        self.build_live_workspace(layout)

        self.connection_shortcut = self.button('Настройки подключения…', lambda: self.open_settings('Подключение'))
        layout.addWidget(self.connection_shortcut)
        controls=self.categories['Подключение']
        controls.setContentsMargins(12,12,12,12)
        controls.setSpacing(8)
        source_group, source_form = self.group('Источник данных')
        self.source_group = source_group
        self.source_kind = QComboBox()
        self.source_kind.setObjectName('sourceKind')
        self.form_row(source_form, 'Источник', self.source_kind)
        self.archive_mode = QComboBox()
        self.archive_mode.setObjectName('archiveMode')
        self.source_form=source_form
        source_form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        self.form_row(source_form, 'Архив сырых снимков', self.archive_mode)

        self.source_stack = QStackedWidget()
        self.source_stack.setSizePolicy(self.source_stack.sizePolicy().horizontalPolicy(),
                                        self.source_kind.sizePolicy().verticalPolicy())
        for source, caption, key, hint in (
                ('panorama', 'IP HUD Manager', 'source',
                 'Укажите IP компьютера с HUD Manager. Сбор и синхронизация запускаются автоматически.'),
                ('source_tv', 'Match ID', 'match_id',
                 'Подключение напрямую к трансляции SourceTV. Задержка зависит от ретрансляции.')):
            panel = QWidget()
            form = QFormLayout(panel)
            form.setContentsMargins(0, 0, 0, 0)
            self.edit_row(form, caption, key,
                          default='127.0.0.1' if source == 'panorama' else '')
            form.addRow(self.texts.bind(label('', subtle=True), hint))
            if source=='panorama':
                self.panorama_form = form
                self.lan_url_caption = form.labelForField(self.inputs['source'])
                self.inputs['source'].setPlaceholderText('192.168.1.10')
                self.additional_sources=QPlainTextEdit(self.settings.value('additional_huds','',type=str))
                self.additional_sources.setObjectName('additionalHuds')
                self.additional_sources.setMaximumHeight(100)
                self.texts.bind(self.additional_sources,'По одному IP или LAN URL на строку','setPlaceholderText')
                self.form_row(form,'Дополнительные HUD Manager',self.additional_sources)
                self.source_context_button = self.button('Турниры источников…',self.configure_source_contexts)
                form.addRow(self.source_context_button)
            self.source_stack.addWidget(panel)
        final_panel=QWidget()
        final_layout=QVBoxLayout(final_panel)
        final_layout.addWidget(self.texts.bind(label('',subtle=True),'Только завершённые матчи из официальных данных по Match ID. HUD не требуется.'))
        self.source_stack.addWidget(final_panel)
        source_form.addRow(self.source_stack)
        self.batch_panel=QWidget()
        batch_form=QFormLayout(self.batch_panel)
        batch_form.setContentsMargins(0,0,0,0)
        self.final_ids_edit=QPlainTextEdit(self.settings.value('final_match_ids','',type=str))
        self.final_ids_edit.setObjectName('finalMatchIds')
        self.final_ids_edit.setMaximumHeight(76)
        self.texts.bind(self.final_ids_edit,'Match ID через пробел или с новой строки','setPlaceholderText')
        self.form_row(batch_form,'Финалы по Match ID',self.final_ids_edit)
        self.decoder_limit=QSpinBox()
        self.decoder_limit.setObjectName('parallelDecoders')
        self.decoder_limit.setRange(0,2147483647)
        self.decoder_limit.setValue(max(0,min(2147483647,self.settings.value('parallel_decoders',0,type=int))))
        self.form_row(batch_form,'Декодеры SourceTV (0 — только API)',self.decoder_limit)
        self.batch_form=batch_form
        self.decoder_hint=self.texts.bind(label('',subtle=True),'Список ID не ограничен. Количество одновременных декодеров выбирает оператор; API проверяет финалы с паузами.')
        batch_form.addRow(self.decoder_hint)
        source_form.addRow(self.batch_panel)
        history_group, history_form = self.group('Турнир и этап')
        history_form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        self.season_input = QLineEdit(self.settings.value('season','',type=str))
        self.season_input.setObjectName('season')
        self.stage_context=self.season_input.text().strip()
        self.season_input.textChanged.connect(lambda value:setattr(self,'stage_context',value.strip()))
        self.inputs['season']=self.season_input
        self.stage_model=QStringListModel(self)
        self.stage_completer = QCompleter(self.stage_model,self)
        self.stage_completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.season_input.setCompleter(self.stage_completer)
        self._update_stage_choices()
        stage_widget=QWidget()
        stage_row=QHBoxLayout(stage_widget)
        stage_row.setContentsMargins(0,0,0,0)
        stage_row.addWidget(self.season_input,1)
        self.stage_button=self.button('Выбрать…',self._choose_stage)
        stage_row.addWidget(self.stage_button)
        self.form_row(history_form,'Этап турнира',stage_widget)
        self.texts.bind(self.season_input, 'Например: Квалификация', 'setPlaceholderText')
        self.capture_tournament = choice()
        self.capture_tournament.setEnabled(self.history_store is not None)
        self.capture_tournament.currentIndexChanged.connect(self.change_tournament_context)
        self.inputs['source'].textChanged.connect(lambda *_: self._update_capture_mode())
        self.additional_sources.textChanged.connect(self._update_capture_mode)
        self.final_ids_edit.textChanged.connect(self._update_capture_mode)
        self.final_ids_edit.textChanged.connect(self.render_final_queue)
        self.form_row(history_form, 'Турнир для новых матчей', self.capture_tournament)
        self.capture_tournament_hint=self.dynamic_label()
        self.capture_tournament_hint.setWordWrap(True)
        history_form.addRow(self.capture_tournament_hint)
        self.capture_tournament_hint.hide()
        context_actions=QHBoxLayout()
        context_actions.addWidget(self.button('Журнал турнира…',self.open_tournament_journal))

        history_form.addRow(context_actions)
        history_form.addRow(self.button('Турнир для матчей…', lambda: self.history_panel.edit_tournament(use_current=True)))
        self.categories['Турнир и этап'].addWidget(history_group)
        self.queue_panel = QWidget()
        queue_body = QVBoxLayout(self.queue_panel)
        queue_body.setContentsMargins(0, 0, 0, 0)
        self.build_queue_workspace(queue_body)
        self.categories['Очередь матчей'].addWidget(self.queue_panel)
        controls.addWidget(source_group)
        self.advanced_connection=self.texts.bind(QCheckBox(),'Расширенные настройки подключения')
        self.advanced_connection.setChecked(self.settings.value('advanced_connection',False,type=bool))
        self.advanced_connection.toggled.connect(self.show_connection_options)
        controls.addWidget(self.advanced_connection)
        self.build_sync_group(controls)
        controls.addStretch(1)

        self.source_kind.currentIndexChanged.connect(self.show_connection_options)
        self.source_kind.currentIndexChanged.connect(lambda *_: self.render_dashboard())

    def configure_source_contexts(self):
        if self.worker is not None or not self.history_store:
            return
        try:
            urls=hud_urls(self.inputs['source'].text(),self.additional_sources.toPlainText())
            if not urls:
                raise ValueError('Добавьте URL HUD Manager.')
        except ValueError as error:
            QMessageBox.warning(self,self.t('Турниры источников'),str(error))
            return
        from urllib.parse import urlsplit
        dialog=QDialog(self)
        dialog.setWindowTitle(self.t('Турниры источников'))
        dialog.resize(720, min(580,180+len(urls)*44))
        layout=QVBoxLayout(dialog)
        hint=QLabel(self.t('Назначьте отдельный турнир и необязательный этап для каждого HUD. Без назначения используется общий выбор. При отдельных назначениях автоматический импорт турнирного контекста HUD отключён.'))
        hint.setWordWrap(True)
        layout.addWidget(hint)
        table=QTableWidget(len(urls),3,dialog)
        table.setHorizontalHeaderLabels([self.t('Источник'),self.t('Турнир'),self.t('Этап')])
        table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        layout.addWidget(table,1)
        prior=self.settings.value('hud_source_contexts',{},type=dict)
        events=self.history_store.tournaments()
        rows=[]
        for row,url in enumerate(urls):
            key=source_key(url)
            address=urlsplit(url)
            item=QTableWidgetItem(f'HUD {row+1} · {address.hostname}:{address.port or 80}')
            item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            table.setItem(row,0,item)
            tournament=QComboBox()
            tournament.addItem(self.t('Общий выбор'),None)
            tournament.addItem(self.t('Обычные матчи'),0)
            for event in events:
                tournament.addItem(event['name'],event['id'])
            saved=prior.get(key)
            stage=QLineEdit()
            stage.setPlaceholderText(self.t('Необязательно'))
            if isinstance(saved,list) and len(saved)==2:
                index=tournament.findData(saved[0])
                tournament.setCurrentIndex(max(0,index))
                stage.setText(str(saved[1]))
            stage.setEnabled(tournament.currentIndex()!=0)
            tournament.currentIndexChanged.connect(lambda i,field=stage:field.setEnabled(i!=0))
            table.setCellWidget(row,1,tournament)
            table.setCellWidget(row,2,stage)
            rows.append((key,tournament,stage))
        buttons=QHBoxLayout()
        buttons.addStretch()
        save=QPushButton(self.t('Сохранить'))
        save.clicked.connect(dialog.accept)
        cancel=QPushButton(self.t('Отмена'))
        cancel.clicked.connect(dialog.reject)
        buttons.addWidget(save)
        buttons.addWidget(cancel)
        layout.addLayout(buttons)
        if dialog.exec():
            values={key:[tournament.currentData(),stage.text().strip()]
                    for key,tournament,stage in rows if tournament.currentIndex()!=0}
            self.settings.setValue('hud_source_contexts',values)
            self.save_settings()
            self._update_capture_mode()

    def build_queue_workspace(self, layout):
        self.queue_group=QGroupBox()
        self.texts.bind(self.queue_group,'Очередь матчей','setTitle')
        panel=QVBoxLayout(self.queue_group)
        self.queue_summary=self.dynamic_label()
        self.queue_summary.setObjectName('operatorStatus')
        queue_header=QHBoxLayout()
        queue_header.addWidget(self.queue_summary,1)
        self.queue_search=QLineEdit()
        self.queue_search.setObjectName('queueMatchIdSearch')
        self.queue_search.setClearButtonEnabled(True)
        self.queue_search.setMaximumWidth(215)
        self.texts.bind(self.queue_search,'Поиск по Match ID','setPlaceholderText')
        self.texts.bind(self.queue_search,'Поиск по Match ID','setAccessibleName')
        queue_header.addWidget(self.queue_search)
        self.refresh_queue_button=self.button('Обновить очередь',self.refresh_final_queue)
        queue_header.addWidget(self.refresh_queue_button)
        self._queue_refresh_at=float('-inf')
        panel.addLayout(queue_header)
        self.queue_progress=QProgressBar()
        self.queue_progress.setTextVisible(False)
        self.queue_progress.setMaximumHeight(8)
        panel.addWidget(self.queue_progress)
        self.queue_pause=self.dynamic_label()
        self.queue_pause.setWordWrap(True)
        self.queue_pause.hide()
        panel.addWidget(self.queue_pause)
        self.queue_table=QTableWidget(0,6)
        self.queue_table.setObjectName('matchQueue')
        self.queue_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.queue_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.queue_table.setAlternatingRowColors(True)
        self.queue_table.verticalHeader().hide()
        self.queue_table.verticalHeader().setDefaultSectionSize(25)
        self.queue_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        for i,width in ((0,104),(1,125),(3,68),(4,130),(5,154)):
            self.queue_table.setColumnWidth(i,width)
        self.queue_table.horizontalHeader().setSectionResizeMode(2,QHeaderView.ResizeMode.Stretch)
        self.queue_table.setMinimumHeight(120)
        panel.addWidget(self.queue_table,1)
        actions=QGridLayout()
        self.append_ids_button=self.button('Добавить Match ID…',self.append_match_ids,primary=True)
        actions.addWidget(self.append_ids_button,0,0,1,2)
        actions.addWidget(self.button('Открыть сохранённые матчи',lambda:self.open_section('database',tab='records')),1,1)
        self.queue_table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.queue_table.customContextMenuRequested.connect(self.queue_id_context_menu)
        self.queue_search.textChanged.connect(self.filter_queue_ids)
        self.queue_table.cellDoubleClicked.connect(self.open_queue_match)
        panel.addLayout(actions)
        self.queue_hint=self.dynamic_label()
        self.queue_hint.setParent(self.queue_group);self.queue_hint.hide()
        layout.addWidget(self.queue_group,1)

    def open_queue_match(self, row, _column):
        cell = self.queue_table.item(row, 0)
        if cell and self.history_store:
            matches = self.history_store.matches(match_id=cell.text())
            if matches:
                self.history_panel.show_match_details(matches[0])

    def open_tournament_journal(self):
        if not self.history_store or not self.tournament_context:
            self.source_error('Сначала выберите турнир для новых матчей.')
            return
        from .qt_series_journal import TournamentJournalDialog
        if not self.save_settings():
            return
        dialog=TournamentJournalDialog(self,self.history_store,self.tournament_context,self.t,self.season_input.text().strip())
        dialog.exec()
        if dialog.changed:
            self.database_data_changed()
        dialog.deleteLater()

    def open_tournament_analytics(self):
        self.open_section('database',tab='analytics')
        self.analytics_panel.refresh_tournaments()
        if self.tournament_context:
            self.analytics_panel.select_tournament(self.tournament_context)

    def export_tournament_overlays(self):
        self.open_section('exports')
        self.open_export_tool('data')
        self.select_broadcast_mode('hud-history')

    def copy_hud_history_link(self):
        self.export_tournament_overlays()

    def export_daily_summary(self):
        tid=self.tournament_context or self.broadcast_tournament.currentData()
        if not self.history_store or not tid:
            self.source_error('Сначала выберите турнир для новых матчей.')
            return
        today=datetime.now(self.history_store.timezone).date().isoformat()
        name=next((t['name'] for t in self.history_store.tournaments() if t['id']==tid),'—')
        value,ok=QInputDialog.getText(self,self.t('Сводка дня…'),
                                      name+' · '+self.t('Дата начала матчей (ГГГГ-ММ-ДД, местное время)'),text=today)
        if not ok:
            return
        try:
            day=date.fromisoformat(value.strip())
            from .report_exports import encode_day_archive
            body=encode_day_archive(self.history_store,tid,day)
            report=json.loads(body)
        except (OSError,ValueError,TypeError,SqliteError) as error:
            self.source_error(str(error))
            return
        path,_=QFileDialog.getSaveFileName(self,self.t('Сводка дня…'),f'dsm-day-{day.isoformat()}.json','JSON (*.json)')
        if not path:
            return
        target=QSaveFile(path)
        if not target.open(QIODevice.OpenModeFlag.WriteOnly) or target.write(body)!=len(body) or not target.commit():
            target.cancelWriting()
            self.source_error(target.errorString())
            return
        self.source_error('')
        self.set_status('Сводка дня сохранена · финалов: {count} · для HUD: {included} · проверить: {review}',
                        count=report['receivedMatchCount'],included=report['includedMatchCount'],
                        review=len(report['unassignedMatches']))

    def export_all_final_csvs(self):
        if self.batch_csv_job is not None:
            return
        if self.history_store is None:
            QMessageBox.warning(self, self.t('Все финалы отдельными CSV…'), self.t('База данных недоступна.'))
            return
        # The tournament selected on the operator page is the default;
        # an explicitly selected tournament report takes precedence.
        tid = self.tournament_context or self.broadcast_tournament.currentData()
        if self.broadcast_tournament.isVisible():
            tid = self.broadcast_tournament.currentData() or tid
        tid = tid or None
        store = self.history_store
        name = next((t['name'] for t in store.tournaments() if t['id'] == tid),
                    self.t('Все турниры'))
        directory = QFileDialog.getExistingDirectory(
            self, self.t('Папка для CSV всех финалов') + ' · ' + name)
        if not directory:
            return
        self.batch_csv_button.setEnabled(False)
        self.set_status('Выгрузка финалов в CSV…')

        def export():
            from .batch_csv import export_final_csvs
            try:
                result = export_final_csvs(store, directory, tournament_id=tid)
            except Exception as error:
                self.events.put((None, 'batch_csv', (directory, None, str(error))))
            else:
                self.events.put((None, 'batch_csv', (directory, result, '')))

        self.batch_csv_job = Thread(target=export, daemon=True)
        self.batch_csv_job.start()

    def receive_batch_csv(self, directory, result, error):
        self.batch_csv_job = None
        self.batch_csv_button.setEnabled(True)
        if self.closing:
            return
        title = self.t('Все финалы отдельными CSV…')
        if error:
            QMessageBox.warning(self, title, error)
            return
        message = self.t('Создано CSV: {saved} · уже существовали: {skipped} · ошибок: {errors}',
                         saved=result.saved, skipped=result.skipped, errors=len(result.errors))
        self.set_status('Создано CSV: {saved} · уже существовали: {skipped} · ошибок: {errors}',
                        saved=result.saved, skipped=result.skipped, errors=len(result.errors))
        details = message + '\n' + directory
        if result.errors:
            details += '\n\n' + '\n'.join(f'{mid}: {reason}' for mid, reason in result.errors[:10])
            QMessageBox.warning(self, title, details)
        else:
            QMessageBox.information(self, title, details)

    def append_match_ids(self):
        text,ok=QInputDialog.getMultiLineText(self,self.t('Добавить Match ID…'),
            self.t('Вставьте Match ID новых матчей (пробел, запятая или новая строка).'))
        if ok:
            self.add_match_ids(text)

    def add_match_ids(self,text):
        """Append only; persist before notifying the active collector."""
        if self.source_kind.currentData()=='source_tv' or self.worker is not None and not self.parallel_active:
            return False
        try:
            existing=match_ids(self.final_ids_edit.toPlainText())
            added=tuple(i for i in match_ids(text) if i not in existing)
        except ValueError as error:
            self.source_error(str(error))
            return False
        if not added:
            self.source_error('Новых Match ID нет.')
            return False
        prior=self.final_ids_edit.toPlainText()
        self.final_ids_edit.setPlainText('\n'.join((*existing,*added)))
        if not self.save_settings():
            self.final_ids_edit.setPlainText(prior)
            return False
        try:
            if self.history_store:
                self.history_store.register_match_intake(added,self.tournament_context,self.season_input.text())
        except (SqliteError,OSError,ValueError) as error:
            self.final_ids_edit.setPlainText(prior)
            self.save_settings()
            self.source_error(str(error))
            return False
        if self.worker is not None and self._final_add_requests is not None:
            self._final_add_requests.put(added)
        self.source_error('')
        self.render_final_queue()
        return True

    def filter_queue_ids(self,*_):
        query=self.queue_search.text().strip()
        visible=[]
        for row in range(self.queue_table.rowCount()):
            cell=self.queue_table.item(row,0)
            matches=bool(cell and query in cell.text())
            self.queue_table.setRowHidden(row,not matches)
            if matches:visible.append(row)
        current=self.queue_table.currentRow()
        if current>=0 and current not in visible:
            self.queue_table.clearSelection()
            self.queue_table.setCurrentCell(-1,-1)
        if query and len(visible)==1 and self.queue_table.currentRow()!=visible[0]:
            self.queue_table.selectRow(visible[0])
        self.queue_search.setToolTip(self.t('Найдено: {count} из {total}',count=len(visible),total=self.queue_table.rowCount()))

    def _selected_queue_id(self):
        row=self.queue_table.currentRow()
        item=self.queue_table.item(row,0) if row>=0 and not self.queue_table.isRowHidden(row) else None
        return item.text() if item else None

    def queue_id_context_menu(self, pos):
        # The coordinates belong to the viewport, not the previous selection.
        index=self.queue_table.indexAt(pos)
        if not index.isValid() or index.column()!=0:return
        cell=self.queue_table.item(index.row(),0)
        if cell is None:return
        ident=cell.text()
        self.queue_table.selectRow(index.row())
        menu=QMenu(self.queue_table)
        menu.setObjectName('queueMatchIdContextMenu')
        action=menu.addAction(self.t('Править Match ID…'))
        action.setObjectName('editQueuedMatchId')
        action.setEnabled(self.worker is None or self.parallel_active and self._final_add_requests is not None)
        # Freeze the ID so a live queue refresh cannot redirect the edit.
        action.triggered.connect(lambda _checked=False, old=ident:self.edit_selected_queue_id(old))
        export_menu=menu.addMenu(self.t('Экспорт CSV'))
        export_menu.setObjectName('queueMatchExportMenu')
        # A finalized match may have arrived before the queue's next report.
        try:
            saved=bool(self.history_store and self.history_store.matches(match_id=ident))
        except (OSError,SqliteError,ValueError):
            saved=False
        for view,caption in (('players','Игроки'),('teams','Команды')):
            save=export_menu.addAction(self.t(caption)+'…')
            save.setObjectName(f'save-{view}-csv')
            save.setEnabled(saved)
            save.triggered.connect(lambda _=False,mid=ident,kind=view:
                                   self.save_queued_match_export(mid,kind))
        menu.aboutToHide.connect(menu.deleteLater)
        menu.popup(self.queue_table.viewport().mapToGlobal(pos))

    def save_queued_match_export(self, match_id, view):
        """Save only the clicked match as CSV, using the compact final schema."""
        if not self.history_store or view not in ('players','teams'):
            return
        identifier=f'id-{validate_match_id(str(match_id))}-final-{view}'
        try:
            if not self.history_store.matches(match_id=match_id):
                self.set_status('Матч ещё не сохранён или не назначен турниру.')
                return
            table=tournament_table(self.history_store,identifier)
            if table is None:return
            document=csv_text(*table)
        except (OSError,SqliteError,ValueError,TypeError) as error:
            self.set_status(str(error));return
        path,_=QFileDialog.getSaveFileName(self,self.t('Сохранить CSV…'),identifier+'.csv','CSV (*.csv)')
        if path:self.save_file(path,document)

    def edit_selected_queue_id(self, old=None):
        old=old or self._selected_queue_id()
        if not old:return
        dialog=QDialog(self);dialog.setWindowTitle(self.t('Править Match ID…'));dialog.resize(510,220)
        layout=QVBoxLayout(dialog)
        layout.addWidget(label(self.t('Текущий Match ID: {match}',match=old)))
        field=QLineEdit(old)
        field.setPlaceholderText(self.t('Правильный Match ID'))
        layout.addWidget(field)
        note=label(self.t('Замена или исключение не удаляет сохранённую статистику. Остальные матчи продолжают собираться.'),subtle=True)
        layout.addWidget(note)
        error=label('',subtle=True);layout.addWidget(error)
        buttons=QHBoxLayout()
        def apply(new):
            if self.edit_queued_match(old,new):
                dialog.accept()
            else:
                message,values=self.source_message
                error.setText(self.t(message,**values))
        replace=self.button('Заменить',lambda:apply(field.text()),primary=True)
        remove=self.button('Исключить из очереди',lambda:apply(None))
        buttons.addWidget(replace);buttons.addWidget(remove)
        buttons.addWidget(self.button('Отмена',dialog.reject))
        layout.addLayout(buttons)
        field.selectAll();field.setFocus()
        dialog.exec();dialog.deleteLater()

    def edit_queued_match(self,old,new=None):
        """Change one member of the queue; don't mutate stored match results."""
        if self.worker is not None and (not self.parallel_active or self._final_add_requests is None):
            self.source_error('Правка очереди недоступна для этого источника.')
            return False
        try:
            old=validate_match_id(str(old))
            ids=match_ids(self.final_ids_edit.toPlainText())
            if old not in ids:raise ValueError('Матч больше не находится в очереди.')
            if new is not None:
                new=validate_match_id(str(new).strip())
                if new==old:
                    self.source_error('')
                    return True
        except ValueError as error:
            self.source_error(str(error));return False
        control=self._final_add_requests if self.worker is not None else None
        gate=getattr(control,'lock',None)
        prior=self.final_ids_edit.toPlainText()
        # An already queued correct ID is a merge, not a rejected correction.
        # Keep the established queue position and saved context of that ID.
        revised=[new if ident==old else ident for ident in ids
                 if ident!=old or new is not None and new not in ids]
        with gate if gate is not None else nullcontext():
            saved=bool(self.history_store and self.history_store.matches(match_id=old))
            self.final_ids_edit.setPlainText('\n'.join(revised))
            if not self.save_settings(reconcile_queue=False):
                self.final_ids_edit.setPlainText(prior)
                return False
            try:
                if self.history_store:self.history_store.revise_match_intake(old,new,self.tournament_context,self.season_input.text(),active_ids=revised)
            except (SqliteError,OSError,ValueError) as error:
                self.final_ids_edit.setPlainText(prior);self.save_settings(reconcile_queue=False);self.source_error(str(error));return False
            if control is not None:control.put(QueueEdit(old,new))
        self._queue_details.pop(old,None)
        if new:self._queue_details.pop(new,None)
        self._queue_report={**self._queue_report,'matches':[(ident,state) for ident,state in self._queue_report.get('matches',()) if ident!=old and ident!=new]}
        self.source_error('')
        self.render_final_queue()
        if new is not None:
            self.queue_table.selectRow(revised.index(new))
        elif revised:self.queue_table.selectRow(min(ids.index(old),len(revised)-1))
        self.set_status('Очередь изменена. Старый финал сохранён в базе.' if saved else 'Очередь изменена. Остальные матчи продолжают собираться.')
        return True

    def refresh_final_queue(self):
        if monotonic()-self._queue_refresh_at<2:return
        self._queue_refresh_at=monotonic()
        self._queue_details.clear()
        if self.worker is not None and self.parallel_active and self._final_add_requests is not None:
            self._final_add_requests.put(QueueRefresh())
            self.set_status('Очередь обновлена. Проверка начнётся после разрешённой паузы API.')
        elif self.worker is None:
            self._queue_report={}
            self.set_status('Очередь обновлена из базы. Для запросов API нажмите «Подключить».')
        self.render_final_queue()

    def render_final_queue(self,*_):
        if not hasattr(self,'queue_table'):
            return
        try:
            ids=match_ids(self.final_ids_edit.toPlainText())
        except ValueError:
            ids=()
            hint='Проверьте список Match ID: допускаются только номера.'
        else:
            hint=('Ожидает финала — API ещё не подтвердил завершение. Это не ошибка и не доказательство, что матч сейчас идёт.'
                  if ids else 'Вставьте Match ID и нажмите «Подключить». Для финалов HUD не требуется.')
        self.queue_hint.setText(self.t(hint))
        states=dict(self._queue_report.get('matches',()))
        status={'queued':'В очереди','checking':'Проверка','waiting':'Ожидание финала',
                'hud':'Собирается через HUD','saved':'Сохранено','protected':'Локальная запись защищена',
                'incomplete':'Неполные данные','not_found':'Нет данных API','network_error':'Нет связи',
                'api_error':'Ошибка API','rate_limited':'Лимит API','api_unavailable':'API недоступен'}
        pause_until=self._queue_report.get('pause_until',0)
        pause_http=self._queue_report.get('pause_http',0)
        if self.history_store and not pause_until:
            pause_until,pause_http=self.history_store.final_api_pause()
        paused=bool(pause_until and pause_until>time())
        rows=[]
        saved=0
        review=0
        contexts = self.history_store.match_intake_contexts(ids) if self.history_store else {}
        names = {row['id']:row['name'] for row in self.history_store.tournaments()} if self.history_store and ids else {}
        for ident in ids:
            st=states.get(ident,'queued')
            if (st=='saved' or self.worker is None and st=='queued') and ident not in self._queue_details:
                try:
                    found=self.history_store.matches(match_id=ident) if self.history_store else []
                except (OSError,SqliteError,ValueError):
                    found=[]
                self._queue_details[ident]=found[0] if found else None
            if self.worker is None and st=='queued' and self._queue_details.get(ident):
                st='saved'
            item=self._queue_details.get(ident) if st=='saved' else None
            if st=='saved' and item is None:
                st='protected'
            saved+=int(st=='saved')
            teams=(f"{item['amber_team']} — {item['sapphire_team']}" if item and item.get('amber_team') and item.get('sapphire_team')
                   else self.t('Команды не сопоставлены') if item else '—')
            winner=(item.get('winner_team') or ('Amber' if item.get('winning_side')==2 else 'Sapphire' if item.get('winning_side')==3 else '—')) if item else '—'
            needs_review=bool(item and (needs_roster_review(item) or
                                        ident in contexts and contexts[ident][0] and
                                        item.get('tournament_id')!=contexts[ident][0]))
            review+=int(needs_review)
            caption=self.t('Пауза API') if paused and st in ('queued','rate_limited','api_unavailable') else self.t(status.get(st,st))
            if needs_review:
                caption+=' · '+self.t('Проверить')
            tid,stage = contexts.get(ident,(self.tournament_context,self.season_input.text().strip()))
            context_label = ' · '.join(filter(None,(item.get('tournament') if item else names.get(tid),
                                                     item.get('season') if item else stage))) or '—'
            rows.append((ident,caption,teams,len(item['players']) if item else '—',winner,context_label))
        summary=self.t('Финалы: {saved} из {total} · осталось {remaining}',
                       saved=saved,total=len(ids),remaining=len(ids)-saved)
        if review:
            summary+=' · '+self.t('Проверить: {count}',count=review)
        self.queue_summary.setText(summary)
        if paused and saved<len(ids):
            until=datetime.fromtimestamp(pause_until,self.history_store.timezone if self.history_store else None).strftime('%d.%m %H:%M:%S')
            self.queue_pause.setText(self.t('API HTTP {code} · повтор после {time}. Обновление очереди не отменяет паузу.',code=pause_http,time=until))
            self.queue_pause.show()
        else:self.queue_pause.hide()
        self.refresh_queue_button.setEnabled(bool(ids) and (self.worker is None or self.parallel_active and self._final_add_requests is not None))
        self.queue_hint.setText(self.t(hint)+' · '+self.t('Декодеры: {count}',count=self.decoder_limit.value()))
        self.queue_summary.setToolTip(self.queue_hint.text())
        self.queue_progress.setRange(0,max(1,len(ids)))
        self.queue_progress.setValue(saved)
        self.queue_table.setHorizontalHeaderLabels([self.t(x) for x in ('Match ID','Состояние','Команды','Игроков','Победитель','Турнир и этап')])
        self.queue_table.setRowCount(len(rows))
        for r,row in enumerate(rows):
            for c,value in enumerate(row):
                cell=self.queue_table.item(r,c)
                if cell is None:
                    cell=QTableWidgetItem()
                    self.queue_table.setItem(r,c,cell)
                if cell.text()!=str(value):cell.setText(str(value))
                tip=str(value)+( '\n'+self.t('ПКМ — править Match ID') if c==0 else '')
                if cell.toolTip()!=tip:cell.setToolTip(tip)
        self.filter_queue_ids()
        if hasattr(self,'append_ids_button'):
            self.append_ids_button.setEnabled(self.worker is None or self.parallel_active)

    def add_write_export_tab(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(8, 8, 8, 8)
        self.destination_group, destination = self.group('Запись данных')
        self.destination_mode = QComboBox()
        self.destination_mode.setObjectName('destinationMode')
        self.form_row(destination, 'Выгрузка', self.destination_mode)
        self.csv_destination = QWidget()
        csv_form = QFormLayout(self.csv_destination)
        csv_form.setContentsMargins(0, 0, 0, 0)
        self.edit_row(csv_form, 'Файл для записи', 'csv',
                      default=str(Path.home() / 'Deadlock Stats.csv'), file_mode='save')
        destination.addRow(self.csv_destination)
        self.sheet_destination = QWidget()
        sheet_form = QFormLayout(self.sheet_destination)
        sheet_form.setContentsMargins(0, 0, 0, 0)
        self.edit_row(sheet_form, 'Ссылка Google Sheets', 'sheet')
        self.edit_row(sheet_form, 'Вкладка', 'tab', default='Статистика')
        self.edit_row(sheet_form, 'Сервисный аккаунт', 'credentials', file_mode='open')
        destination.addRow(self.sheet_destination)
        self.template_destination = QWidget()
        form = QFormLayout(self.template_destination)
        form.setContentsMargins(0, 0, 0, 0)
        self.edit_row(form, 'CSV-шаблон (необязательно)', 'template', file_mode='open')
        form.addRow(self.texts.bind(label('', subtle=True),
                                   'Шаблон RIO заменяет раскладку профиля в предпросмотре и записываемом файле.'))
        destination.addRow(self.template_destination)
        layout.addWidget(self.destination_group)

        layout.addStretch(1)
        self.write_export_tab = self.export_tools.addWidget(page)
        self.export_page_indexes['write']=self.write_export_tab
        self.destination_mode.currentIndexChanged.connect(self.show_connection_options)

    def show_connection_options(self, *_):
        source=self.source_kind.currentData()
        self.source_stack.setCurrentIndex({'source_tv':1,'final_ids':2}.get(source,0))
        self.inputs['source'].setVisible(source == 'panorama')
        self.lan_url_caption.setVisible(source == 'panorama')
        self.source_form.setRowVisible(self.source_stack,source!='final_ids')
        advanced=self.advanced_connection.isChecked()
        self.settings.setValue('advanced_connection',advanced)
        self.source_form.setRowVisible(self.archive_mode,advanced)
        self.batch_form.setRowVisible(self.decoder_limit,advanced or self.decoder_limit.value()>0)
        self.batch_form.setRowVisible(self.decoder_hint,advanced)
        self.panorama_form.setRowVisible(self.additional_sources, advanced or bool(self.additional_sources.toPlainText().strip()))
        self.panorama_form.setRowVisible(self.source_context_button, advanced)
        self.sync_group.hide()
        self.queue_group.setVisible(source!='source_tv')
        self.append_ids_button.setVisible(source!='source_tv')
        self.render_final_queue()

        self.batch_panel.setVisible(source=='final_ids' or source=='panorama' and (advanced or bool(self.final_ids_edit.toPlainText().strip())))
        mode = self.destination_mode.currentData()
        self.csv_destination.setVisible(mode == 'csv')
        self.sheet_destination.setVisible(mode == 'sheets')
        self.template_destination.setVisible(mode in ('csv', 'sheets'))
        self._update_capture_mode()

    def build_players(self):
        self._internal_player_panel=QWidget(self)
        self._internal_player_panel.hide()
        layout=QVBoxLayout(self._internal_player_panel)
        self.multi_selector=QComboBox()
        self.multi_selector.setObjectName('broadcastHud')
        self.multi_selector.setVisible(False)
        self.multi_selector.currentIndexChanged.connect(self.choose_parallel_source)
        self.categories['Подключение'].insertWidget(0,self.multi_selector)
        self.multi_status=self.dynamic_label()
        self.multi_status.setWordWrap(True)
        self.multi_status.hide()
        layout.addWidget(self.multi_status)
        self.final_queue_status=self.dynamic_label()
        self.final_queue_status.setWordWrap(True)
        self.final_queue_status.hide()
        layout.addWidget(self.final_queue_status)
        actions = QHBoxLayout()
        self.mvp_label = self.dynamic_label()
        actions.addWidget(self.mvp_label, 1)
        actions.addWidget(self.button('Колонки…', self.edit_columns))
        actions.addWidget(self.button('Копировать CSV', self.copy_csv))
        actions.addWidget(self.button('Сохранить CSV…', self.choose_csv))
        layout.addLayout(actions)
        self.prediction_label = self.dynamic_label()
        layout.addWidget(self.prediction_label)
        self.preview_label = self.dynamic_label()
        layout.addWidget(self.preview_label)
        self.player_table = table_view(self)
        layout.addWidget(self.player_table, 1)

    def build_incoming(self):
        self.diagnostic_panel=QWidget(self)
        layout=QVBoxLayout(self.diagnostic_panel)
        actions = QHBoxLayout()
        self.field_query = QLineEdit()
        self.texts.bind(self.field_query, 'Название, ключ, путь JSON или игрок', 'setPlaceholderText')
        self.texts.bind(self.field_query, 'Поиск', 'setAccessibleName')
        self.field_query.textChanged.connect(self.update_field_table)
        actions.addWidget(self.field_query, 1)
        actions.addWidget(self.button('Сбросить', self.reset_fields))
        layout.addLayout(actions)
        filters = QHBoxLayout()
        for key, caption in (('source', 'Источник'), ('category', 'Категория'), ('player', 'Игрок')):
            combo = QComboBox()
            combo.setProperty('i18nUserData', True)
            combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            combo.setMinimumContentsLength(11)
            self.texts.bind(combo, caption, 'setAccessibleName')
            combo.currentIndexChanged.connect(self.update_field_table)
            setattr(self, 'field_' + key, combo)
            filters.addWidget(combo, 1)
        layout.addLayout(filters)

        tools = QHBoxLayout()
        self.field_count = self.dynamic_label()
        tools.addWidget(self.field_count, 1)
        self.field_link = self.button('Копировать URL показателя', self.copy_field)
        tools.addWidget(self.field_link)
        layout.addLayout(tools)
        self.hero_history_hint = self.dynamic_label()
        layout.addWidget(self.hero_history_hint)
        self.field_table = table_view(self)
        self.field_table.horizontalHeader().setStretchLastSection(True)
        self.field_table.horizontalHeader().setSectionsClickable(True)
        self.field_table.horizontalHeader().sectionClicked.connect(self.sort_fields)
        self.field_table.selectionModel().selectionChanged.connect(self.field_selection_changed)
        layout.addWidget(self.field_table, 1)

    def build_exports(self):
        from .qt_manual_json import OverlayTablesPanel

        page = self.add_page('exports', scrolling=True)
        heading=page.takeAt(0).widget()
        heading_row=QHBoxLayout();heading_row.addWidget(heading,1)
        heading_row.addWidget(self.button('Выбрать данные…', self.choose_export_data))
        self.export_cloud_button = self.button('', self.open_cloud_sync)
        page.addLayout(heading_row)
        network, network_form = self.group('LAN-выдача')
        network_controls = QHBoxLayout()
        self.network_selector = QComboBox()
        self.network_selector.setProperty('i18nUserData', True)
        network_controls.addWidget(self.network_selector, 1)
        self.network_refresh = self.button('Обновить список', self.refresh_interfaces)
        network_controls.addWidget(self.network_refresh)
        self.lan_button = self.button('', self.toggle_export, primary=True)
        network_controls.addWidget(self.lan_button)
        network_form.addRow(network_controls)
        self.network_selector.setToolTip(self.t('Для графстанции выберите IPv4 локальной сети. Скопируйте полный URL.'))
        link_controls = QHBoxLayout()
        link_controls.addStretch(1)
        self.export_links_update = self.button('Обновить ссылки доступа', self.rotate_export_token)
        self.texts.bind(self.export_links_update,
                        'Прежние URL перестанут работать. Сначала закройте LAN-доступ.', 'setToolTip')
        link_controls.addWidget(self.export_links_update)
        self.lan_notice = self.dynamic_label()
        network_form.addRow(self.lan_notice)
        self.categories['Выгрузки'].addWidget(network)
        self.export_tabs=QTabWidget()
        self.export_tabs.tabBar().hide()
        self.export_page_indexes={}
        page.addWidget(self.export_tabs,1)
        data_page=QWidget();data_layout=QVBoxLayout(data_page)
        data_layout.setContentsMargins(9,8,9,8);data_layout.setSpacing(6)
        self.export_page_indexes['data']=self.export_tabs.addTab(data_page,self.t('Данные'))
        data_layout.addWidget(self.build_named_datasets())
        tools_page=QWidget();tools_layout=QVBoxLayout(tools_page)
        self.export_tool_selector=QComboBox(tools_page)
        self.export_tool_selector.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.export_tool_selector.setMinimumContentsLength(15)
        self.export_tool_selector.hide()
        tool_heading=QHBoxLayout()
        tool_heading.addWidget(self.button('← К выгрузкам',lambda:self.open_export_tool('data')))
        self.export_tool_heading=self.dynamic_label()
        tool_heading.addWidget(self.export_tool_heading,1)
        tools_layout.addLayout(tool_heading)
        self.export_tools=QStackedWidget();tools_layout.addWidget(self.export_tools,1)
        self.export_advanced_tab=self.export_tabs.addTab(tools_page,self.t('Дополнительно'))
        compatibility_page=QWidget();compatibility_layout=QVBoxLayout(compatibility_page)

        links, rows = self.group('Совместимость со старыми графстанциями')
        self.lan_links, self.lan_copy = {}, {}
        for key, caption, hint in (
                ('raw', 'Все источники · JSON', 'Полный JSON с вложенными данными всех источников.'),
                ('players', 'Игроки · JSON для vMix', 'Фиксированная таблица игроков для vMix и другой графики.'),
                ('json', 'Активный профиль · JSON', 'Таблица JSON с колонками, псевдонимами и раскладкой активного профиля.'),
                ('csv', 'Активный профиль · CSV', 'Таблица CSV с колонками, псевдонимами и раскладкой активного профиля.')):
            row = QHBoxLayout()
            field = QLineEdit()
            field.setReadOnly(True)
            field.setMinimumWidth(120)
            self.texts.bind(field, 'Откройте LAN-доступ для получения URL', 'setPlaceholderText')
            self.texts.bind(field, caption, 'setAccessibleName')
            self.texts.bind(field, hint, 'setToolTip')
            row.addWidget(field, 1)
            button = self.button('Копировать URL', lambda _checked=False, field=field: self.copy(field.text()))
            row.addWidget(button)
            name = self.texts.bind(QLabel(), caption)
            self.texts.bind(name, hint, 'setToolTip')
            name.setWordWrap(True)
            name.setBuddy(field)
            rows.addRow(name)
            rows.addRow(row)
            self.lan_links[key], self.lan_copy[key] = field, button
        rows.addRow(self.texts.bind(label('', subtle=True),
                                   'Скопируйте URL целиком. Ссылки дают доступ только к чтению данных; '
                                   'не публикуйте их вне доверенной локальной сети.'))
        compatibility_layout.addWidget(links)
        compatibility_layout.addLayout(link_controls)
        compatibility_layout.addStretch(1)

        tournament=QWidget()
        form=QFormLayout(tournament)
        form.setContentsMargins(0,0,0,0)
        form.setVerticalSpacing(4)
        self.broadcast_category=QComboBox()
        self.broadcast_mode=QComboBox()
        self._export_mode_by_category={}
        self._export_category_key=None
        for combo in (self.broadcast_category,self.broadcast_mode):
            combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            combo.setMinimumContentsLength(12)
            combo.setMinimumHeight(27)
        self.form_row(form,'Категория',self.broadcast_category)
        self.form_row(form,'Набор данных',self.broadcast_mode)
        self.refresh_export_categories()
        self.broadcast_tournament = QComboBox()
        self.broadcast_match = QComboBox()
        self.broadcast_season = QComboBox()
        for combo in (self.broadcast_tournament,self.broadcast_match,self.broadcast_season):
            combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            combo.setMinimumContentsLength(12)
            combo.setMinimumHeight(27)
        self.form_row(form, 'Турнир', self.broadcast_tournament)
        self.form_row(form, 'Матч', self.broadcast_match)
        self.form_row(form, 'Период / этап', self.broadcast_season)
        self.broadcast_cohort=QComboBox()
        self.broadcast_cohort.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.broadcast_cohort.setMinimumContentsLength(12)
        self.broadcast_cohort.setMinimumHeight(27)
        self.form_row(form,'Команды',self.broadcast_cohort)
        self.broadcast_player=QComboBox()
        self.broadcast_player.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.broadcast_player.setMinimumContentsLength(12)
        self.broadcast_player.setMinimumHeight(27)
        self.form_row(form,'Игроки',self.broadcast_player)
        self.broadcast_cohort.currentIndexChanged.connect(self.refresh_broadcast_players)
        self.broadcast_player.currentIndexChanged.connect(self.update_broadcast_links)
        self.graphics_panel, self.graphics_boxes = self.export_section_checkboxes(self.texts)
        for box in self.graphics_boxes.values():
            box.clicked.connect(self.graphics_selection_changed)
        form.addRow(self.graphics_panel)
        self.graphics_panel.hide()
        self.broadcast_form=form
        self.broadcast_description=self.dynamic_label()
        self.broadcast_description.setWordWrap(True)
        form.addRow(self.broadcast_description)
        self.export_selection = tournament
        self.categories['Выгрузки'].addWidget(tournament)

        self.broadcast_preview_count=self.dynamic_label()
        self.broadcast_preview_count.setWordWrap(True)
        data_layout.addWidget(self.broadcast_preview_count)
        self.broadcast_preview_table=table_view(self)
        self.broadcast_preview_table.setMinimumHeight(88)

        self.broadcast_preview_table.verticalHeader().setDefaultSectionSize(23)
        self.broadcast_preview_table.horizontalHeader().setDefaultSectionSize(118)
        data_layout.addWidget(self.broadcast_preview_table,1)
        self.broadcast_preview_timer=QTimer(self)
        self.broadcast_preview_timer.setSingleShot(True)
        self.broadcast_preview_timer.timeout.connect(self.start_broadcast_preview)

        output=QWidget()
        output_form=QFormLayout(output)
        output_form.setContentsMargins(0,0,0,0)
        output_form.setVerticalSpacing(4)
        self.broadcast_output_form=output_form
        self.export_destination=QComboBox()
        self.export_destination.setMinimumHeight(28)
        self.export_destination.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.export_destination.setMinimumContentsLength(20)
        self.form_row(output_form,'Куда отправить',self.export_destination)
        self._refresh_export_destinations()
        self.export_lan_action=self.button('Включить LAN JSON',self.toggle_export)
        output_form.addRow(self.export_lan_action)
        output_form.addRow(self.export_cloud_button)
        self.broadcast_links, self.broadcast_copy, self.broadcast_save, self.broadcast_rows = {}, {}, {}, {}
        save_row=QHBoxLayout()
        for file_format in ('csv','json'):
            save=self.button('Сохранить '+file_format.upper()+'…',
                             lambda _=False,fmt=file_format:self.save_tournament_broadcast(fmt),
                             primary=file_format=='csv')
            self.broadcast_save[file_format]=save
            if file_format=='csv':save_row.addWidget(save,1)
            else:save.hide()
        self.cloud_button=self.button('',self.open_cloud_sync)
        self.update_cloud_button()
        self.categories['Выгрузки'].addWidget(self.cloud_button)
        self.feed_preview = QComboBox()
        self.feed_preview.setAccessibleName(self.t('Предпросмотр выгрузки'))
        data_layout.insertWidget(1, self.feed_preview)
        self.export_scope_label=self.dynamic_label()
        self.export_scope_label.setWordWrap(True)
        data_layout.insertWidget(2,self.export_scope_label)
        self.refresh_preview_feeds()
        self.feed_preview.currentIndexChanged.connect(self.update_broadcast_links)
        self.feed_status = self.dynamic_label()
        data_layout.insertWidget(2, self.feed_status)
        self.feed_preview.currentIndexChanged.connect(self.render_feed_status)
        self.render_feed_status()
        output_form.addRow(save_row)
        for file_format in ('csv','json'):
            row=QHBoxLayout()
            field=QLineEdit()
            field.setReadOnly(True)
            field.setMinimumWidth(100)
            field.setObjectName('tournamentBroadcast'+file_format.upper())
            field.setAccessibleName('LAN URL '+file_format.upper())
            self.texts.bind(field,'Ссылка доступна для выделения и копирования вручную.','setToolTip')
            row.addWidget(field,1)
            copy=self.button('Копировать URL',lambda _=False,fmt=file_format:self.copy_tournament_broadcast(fmt))
            row.addWidget(copy)
            row_widget=QWidget()
            row.setContentsMargins(0,0,0,0)
            row_widget.setLayout(row)
            output_form.addRow('LAN '+file_format.upper(),row_widget)
            self.broadcast_rows[file_format]=row_widget
            self.broadcast_links[file_format]=field
            self.broadcast_copy[file_format]=copy
        data_layout.addWidget(output)
        self.broadcast_category.currentIndexChanged.connect(self.broadcast_category_changed)
        self.broadcast_mode.currentIndexChanged.connect(self.broadcast_mode_changed)
        for combo in (self.broadcast_tournament,self.broadcast_match,self.broadcast_season):
            combo.currentIndexChanged.connect(self.update_broadcast_links)
        self.broadcast_tournament.currentIndexChanged.connect(self.refresh_broadcast_scopes)
        self.broadcast_season.currentIndexChanged.connect(self.refresh_broadcast_players)
        self.export_destination.currentIndexChanged.connect(self.export_destination_changed)
        self.update_broadcast_links()
        self.batch_csv_button=self.button('Все финалы отдельными CSV…',self.export_all_final_csvs)
        self.batch_csv_button.hide()
        self.overlay_tables = OverlayTablesPanel(self._current_export_payload, self.t, self)
        self.export_page_indexes['overlays']=self.export_tools.addWidget(self.overlay_tables)
        profile_page = QWidget()
        layout = QVBoxLayout(profile_page)
        layout.setContentsMargins(8, 8, 8, 8)
        self.export_page_indexes['profiles']=self.export_tools.addWidget(profile_page)
        self.export_page_indexes['compatibility']=self.export_tools.addWidget(compatibility_page)
        self.build_incoming()
        self.export_page_indexes['diagnostics']=self.export_tools.addWidget(self.diagnostic_panel)
        from .qt_manual_json import ManualJsonPanel
        self.manual_panel=ManualJsonPanel(self.settings,self._manual_json_payload,self.publish_manual_json,
            self.manual_json_link,lambda:self.open_export_tool('data'),
            self.t,self,live_source=self._manual_live_payload)
        self.export_page_indexes['manual']=self.export_tools.addWidget(self.manual_panel)
        self.export_tabs.currentChanged.connect(self._export_tab_changed)

        group, form = self.group('Профиль выгрузки')
        self.profile_selector = QComboBox()
        self.profile_selector.setObjectName('exportProfile')
        self.profile_selector.setProperty('i18nUserData', True)
        self.profile_selector.currentIndexChanged.connect(self.profile_chosen)
        self.form_row(form, 'Профиль', self.profile_selector)
        self.layout_selector = QComboBox()
        self.layout_selector.setObjectName('exportLayout')
        self.layout_selector.currentIndexChanged.connect(self.layout_chosen)
        self.form_row(form, 'Раскладка', self.layout_selector)
        actions = QHBoxLayout()
        actions.addWidget(self.button('Добавить профиль', self.new_profile))
        actions.addWidget(self.button('Переименовать', self.prompt_rename))
        self.delete_button = self.button('Удалить профиль', self.prompt_delete)
        actions.addWidget(self.delete_button)
        actions.addWidget(self.button('Колонки…', self.edit_columns))
        actions.addStretch()
        form.addRow(actions)
        form.addRow(self.texts.bind(label('', subtle=True),
                                    'Порядок и названия колонок общие для предпросмотра, CSV и ссылок профиля.'))
        layout.addWidget(group)

        layout.addStretch(1)
        self.add_write_export_tab()
        self.export_tool_selector.currentIndexChanged.connect(self._select_export_tool)
        self._refresh_export_tools()
        self.categories['Инструменты экспорта'].addWidget(self.export_tool_selector)
        self.export_tool_selector.show()
        self.categories['Инструменты экспорта'].addWidget(self.export_tools)


    def _refresh_export_tools(self):
        options(self.export_tool_selector,[(key,self.t(caption)) for key,caption in (
             ('compatibility','Старые ссылки'),('profiles','Профили выгрузки'),('write','Запись Live-профиля'),
             ('overlays','CSV оверлеев'),('manual','Ручной JSON'),('diagnostics','Диагностика'))],
             self.export_tool_selector.currentData() or 'compatibility')
        self._select_export_tool()

    def open_export_tool(self,key):
        if key=='data':
            self.open_section('exports')
            self.export_tabs.setCurrentIndex(0)
            return
        self.export_tool_selector.setCurrentIndex(self.export_tool_selector.findData(key))
        self.open_settings('Инструменты экспорта')
        self._select_export_tool()

    def _select_export_tool(self,*_):
        key=self.export_tool_selector.currentData()
        if key not in self.export_page_indexes:return
        self.export_tools.setCurrentIndex(self.export_page_indexes[key])
        for index in range(self.export_tools.count()):
            active = index == self.export_tools.currentIndex()
            width_policy = QSizePolicy.Policy.Preferred if active else QSizePolicy.Policy.Ignored
            self.export_tools.widget(index).setSizePolicy(width_policy, QSizePolicy.Policy.Preferred)
        self.export_tools.updateGeometry()
        self.export_tool_heading.setText(self.export_tool_selector.currentText())
        self._export_tab_changed(self.export_advanced_tab)

    def _export_tab_changed(self,index):
        if index==self.export_page_indexes.get('data'):
            self.schedule_broadcast_preview(force=True)
            return
        if not hasattr(self,'export_tool_selector') or index!=self.export_advanced_tab:return
        key=self.export_tool_selector.currentData()
        if key=='overlays':self.overlay_tables.refresh()
        elif key=='diagnostics' and hasattr(self,'published'):self.refresh_incoming(self.published.data())
        elif key=='manual':self.manual_panel.refresh_network()

    def retranslate(self, *_):
        self.texts.update()
        for index, key in enumerate(self.categories):
            self.settings_category.setItemText(index, self.t(key))
        self.analysis_tabs.setTabText(0, self.t('Итоги последнего матча'))
        self.analysis_tabs.setTabText(1, self.t('Аналитика турнира'))
        options(self.source_kind, [(key, self.t(name)) for name, key in SOURCE_IDS.items()],
                self.source_kind.currentData() or self.settings.value('source_kind'))
        options(self.archive_mode, [(key,self.t(label)) for key,label in (
            ('broadcast','Эфир · каждые 5 сек'),('extended','Расширенный · каждые 2 сек'),
            ('debug','Отладочный · все кадры'))],
            self.archive_mode.currentData() or self.settings.value('archive_mode','broadcast'))
        options(self.destination_mode, [(key, self.t(name)) for name, key in MODE_IDS.items()],
                self.destination_mode.currentData() or self.settings.value('mode'))
        self.show_connection_options()
        self.refresh_profiles()
        self.update_network_choices()
        self.update_field_filters()
        self.update_field_table()
        self.render_players()
        self.refresh_tournaments(refresh_history=False)
        self.history_panel.retranslate()
        self.database_panel.retranslate()
        self.analytics_panel.retranslate()
        self.gold_import_panel.retranslate()
        self.manual_panel.retranslate()
        self.overlay_tables.retranslate()
        self.export_tabs.setTabText(0,self.t('Данные'))
        self.export_tabs.setTabText(self.export_advanced_tab,self.t('Дополнительно'))
        self._refresh_export_tools()
        self._refresh_export_destinations()
        self.update_cloud_button()
        self.render_status()
        self._update_capture_mode()
        self.render_final_queue()

    def refresh_tournaments(self, *, refresh_history=True):
        events = self.history_store.tournaments() if self.history_store else []
        options(self.capture_tournament, [(0, self.t('Обычные матчи')), *identity_choices(events)],
                self.tournament_context)
        self.change_tournament_context()
        if hasattr(self, 'broadcast_tournament'):
            options(self.broadcast_tournament, identity_choices(events),
                    self.broadcast_tournament.currentData() or self.tournament_context)
            self.refresh_broadcast_choices()
        if refresh_history:
            self.history_panel.refresh_tournaments()
        if hasattr(self, 'analytics_panel'):
            self.analytics_panel.refresh_tournaments()

    def change_tournament_context(self, *_):
        # The collector reads the value from its thread without calling a Qt widget.
        self.tournament_context = self.capture_tournament.currentData() or 0
        self.settings.setValue('capture_tournament_id', self.tournament_context)
        self._update_stage_choices()
        self.render_dashboard()
        self.render_final_queue()

    def _update_stage_choices(self):
        if not hasattr(self,'stage_completer'):
            return
        stages = [self.t(name) for name in ('Квалификация','Основной этап','Четвертьфинал','Полуфинал','Финал')]
        if self.history_store and self.tournament_context:
            stages.extend(self.history_store.tournament_stages(self.tournament_context))
        self.stage_model.setStringList(list(dict.fromkeys(s for s in stages if s)))

    def _choose_stage(self):
        self._update_stage_choices()
        values=self.stage_completer.model().stringList()
        current=self.season_input.text().strip()
        if current and current not in values:
            values.insert(0,current)
        selected,ok=QInputDialog.getItem(self,self.t('Этап турнира'),self.t('Этап турнира'),
                                        values,max(0,values.index(current) if current in values else 0),True)
        if ok:
            self.season_input.setText(selected.strip())

    def refresh_export_categories(self):
        category=self.broadcast_category.currentData() or 'results'
        options(self.broadcast_category,[(key,self.t(title)) for key,title,_ in EXPORT_CATEGORIES],category)
        self.refresh_export_modes()

    def refresh_export_modes(self):
        category=self.broadcast_category.currentData() or 'results'
        old_mode=self.broadcast_mode.currentData()
        if self._export_category_key and old_mode in EXPORT_MODE_CATEGORY:
            self._export_mode_by_category[self._export_category_key]=old_mode
        self._export_category_key=category
        modes=EXPORT_CATEGORY_MODES[category]
        preferred=self._export_mode_by_category.get(category,modes[0][0])
        options(self.broadcast_mode,[(key,self.t(title)) for key,title in modes],preferred)

    def broadcast_category_changed(self,*_):
        self.refresh_export_modes()
        self.refresh_broadcast_scopes()
        self.update_broadcast_links()

    def broadcast_mode_changed(self,*_):
        mode=self.broadcast_mode.currentData()
        if mode in EXPORT_MODE_CATEGORY:
            self._export_mode_by_category[EXPORT_MODE_CATEGORY[mode]]=mode
        self.update_broadcast_links()

    def select_broadcast_mode(self,mode):
        category=EXPORT_MODE_CATEGORY[mode]
        self.broadcast_category.setCurrentIndex(self.broadcast_category.findData(category))
        self.refresh_export_modes()
        self.broadcast_mode.setCurrentIndex(self.broadcast_mode.findData(mode))
        self.update_broadcast_links()

    def refresh_broadcast_choices(self):
        if not hasattr(self,'broadcast_match') or self.history_store is None:
            return
        matches=self.history_store.matches()
        slots=[r['slot'] for r in self.multi_sources]
        if not slots and self.source_kind.currentData()=='panorama' and self.additional_sources.toPlainText().strip():
            try:
                slots=list(range(1,len(hud_urls(self.inputs['source'].text(),self.additional_sources.toPlainText()))+1))
            except ValueError:
                pass
        try:
            queued=match_ids(self.final_ids_edit.toPlainText())
        except ValueError:
            queued=()
        choices=[('current',self.t('Текущий матч · постоянная ссылка'))]+[
            (f'hud-{slot}',self.t('HUD {slot} · постоянная ссылка',slot=slot)) for slot in slots]+[
            (f'id-{mid}',self.t('Match ID {match} · финал',match=mid)) for mid in queued]+[
            (m['match_id'],m['match_id']+' · '+(m['amber_team'] or 'Amber')+' — '+(m['sapphire_team'] or 'Sapphire'))
            for m in reversed(matches) if m['match_id'] not in queued]
        old=self.broadcast_match.currentData()
        options(self.broadcast_match,choices,old if any(v==old for v,_ in choices) else (choices[0][0] if choices else None))
        self.refresh_broadcast_scopes()
        self.refresh_export_categories()
        self.update_broadcast_links()
        self.schedule_broadcast_preview(force=True)

    def refresh_broadcast_scopes(self,*_):
        tid=self.broadcast_tournament.currentData()
        category = self.broadcast_category.currentData()
        periods, cohorts = self.broadcast_scope_choices(tid, category=category)
        options(self.broadcast_season, periods, self.broadcast_season.currentData() or 'season-all')
        options(self.broadcast_cohort, cohorts, self.broadcast_cohort.currentData() or 'all')
        self.refresh_broadcast_players()

    def broadcast_scope_choices(self, tid, *, category=None):
        matches=self.history_store.matches(tournament_id=tid) if self.history_store and tid else []
        from .hud_competition_reports import calendar_stages
        stages=list(dict.fromkeys([*(calendar_stages(self.history_store,tid) if self.history_store and tid else []),
                *(self.history_store.journal_stages(tid) if self.history_store and tid else []),
                *(m['season'] for m in matches), *([self.season_input.text().strip()] if tid==self.tournament_context and self.season_input.text().strip() else [])]))
        choices=[('season-all',self.t('Весь турнир'))]+[(season_export_id(s),s or self.t('Без сезона')) for s in stages]
        zone=self.history_store.timezone if self.history_store else None
        days=sorted({datetime.fromtimestamp(m['played_at'],zone).date() for m in matches}|{datetime.now(zone).date()},reverse=True)
        if category != 'stage':
            choices += [('day-'+d.isoformat(),d.isoformat()) for d in days]
        cohorts=[('all',self.t('Все команды'))]
        if self.history_store and tid:
            confirmed=self.history_store.confirmed_stage_cohorts(tid)
            if not any(r['qualification'] for r in confirmed):
                count=len(self.history_store.qualified_team_ids(tid))
                cohorts.append(('qualified',self.t('Прошли квалификацию ({count})',count=count)))
            cohorts.extend(('advanced:'+r['season'], self.t('Прошли этап: {stage} ({count})',
                stage=r['season'] or self.t('Без этапа'),count=len(r['team_ids']))) for r in confirmed)
            if category != 'broadcast':
                cohorts.extend((f'team:{team["id"]}',team['name']) for team in self.history_store.tournament_teams(tid))
        return choices, cohorts

    def refresh_broadcast_players(self,*_):
        tid = self.broadcast_tournament.currentData() if self.broadcast_category.currentData() == 'players' else None
        choices = self.broadcast_player_choices(tid, self.broadcast_season.currentData() or 'season-all',
                                                self.broadcast_cohort.currentData() or 'all')
        options(self.broadcast_player, choices, self.broadcast_player.currentData() or 'all')
        self.update_broadcast_links()

    def broadcast_player_choices(self, tid, period, cohort):
        # Read exact recorded identities and registered Steam accounts only.
        # Never merge different players by their nicknames.
        store=self.history_store
        players={}
        if tid and store:
            season,day=export_period(period)
            teams=store.tournament_teams(tid)
            selected=None
            if cohort.startswith('team:'):
                selected={int(cohort.split(':',1)[1])}
            elif cohort=='qualified':
                selected=store.qualified_team_ids(tid)
            elif cohort.startswith('advanced:'):
                selected=next((set(r['team_ids']) for r in store.confirmed_stage_cohorts(tid)
                               if r['season']==cohort[len('advanced:'):]),set())
            names={t['name'] for t in teams if selected is None or t['id'] in selected}
            for entry in store.sheet_roster_entries(tid):
                if entry.team in names and entry.account:
                    players[f'account:{entry.account}']=f'{entry.name} · {entry.team}'
            from .hud_competition_reports import calendar_scoped_matches
            for match in calendar_scoped_matches(store,tid,season,start=day,end=day):
                for p in match['players']:
                    if selected is not None and match['amber_team_id' if p['side']==2 else 'sapphire_team_id'] not in selected:
                        continue
                    players[p['identity']]=f"{p['name']} · {p.get('team_name') or ('Amber' if p['side']==2 else 'Sapphire')}"
        return [('all',self.t('Все игроки'))]+sorted(players.items(),key=lambda row:(row[1].casefold(),row[0]))

    def _export_selection(self):
        player = self.broadcast_player.currentData() if self.broadcast_category.currentData() == 'players' else None
        return export_filters(self.broadcast_season.currentData() or 'season-all',
                              self.broadcast_cohort.currentData() or 'all', player or 'all')

    def _graphics_identifier(self):
        tid=self.broadcast_tournament.currentData()
        if not tid:return None
        selection=self._export_selection()
        return graphics_id(tid,section=FIXED_GRAPHICS_MODES.get(self.broadcast_mode.currentData()),**selection)

    def _export_scope(self):
        return export_period(self.broadcast_season.currentData() or 'season-all')

    def render_feed_status(self, *_):
        index = self.feed_preview.currentIndex()
        bindings = [b for b in self.cloud_bindings if b.enabled]
        binding = bindings[index-1] if 0 < index <= len(bindings) else None
        self.feed_status.setVisible(binding is not None)
        if binding:
            status = self.cloud_statuses.get(binding.id)
            stamp = datetime.fromtimestamp(status.last_sync).strftime('%H:%M:%S') if status and status.last_sync else '—'
            message = status.message if status and status.state == 'error' else ''
            self.feed_status.setText(' · '.join(filter(None, (f'Google Sheets · {binding.tab}', stamp, message))))

    def refresh_preview_feeds(self):
        bindings = [(b.dataset, f'{b.tab} · {b.title}') for b in self.cloud_bindings if b.enabled]
        options(self.feed_preview, [('', self.t('Выбранный набор данных')), *bindings],
                self.feed_preview.currentData() if self.feed_preview.count() else (bindings[0][0] if bindings else ''))

    def tournament_broadcast_identifier(self):
        if (hasattr(self, 'feed_preview') and self.sections.currentIndex() == self.page_indexes['exports']
                and self.feed_preview.currentData()):
            return self.feed_preview.currentData()
        mode=self.broadcast_mode.currentData()
        if mode in ('last-result','last-mvp'):
            tournament = self.broadcast_tournament.currentData()
            key='match-latest-final-'+('mvp' if mode=='last-mvp' else 'players')
            return f'{key}-{tournament}' if tournament else key
        if mode in ('match','match-teams'):
            match_id=self.broadcast_match.currentData()
            suffix='players' if mode=='match' else 'teams'
            if match_id and match_id.startswith(('hud-','id-')):
                return match_id+'-final-'+suffix
            return 'match-'+match_id+'-final-'+suffix if match_id else None
        if mode=='match-live-rates':return 'match-live-rates'
        if mode=='hud-live':
            slot=self.broadcast_match.currentData()
            return slot+'-live-players' if slot and slot.startswith('hud-') else 'live-current' if slot=='current' else None
        tid=self.broadcast_tournament.currentData()
        if not tid:return None
        if mode in GRAPHICS_MODES or mode in FIXED_GRAPHICS_MODES:return self._graphics_identifier()
        selection=self._export_selection()
        season,day=selection['season'],selection['day']
        if mode=='hud-history':
            from observer_assist.dsm_overlay_history import lan_history_id
            # Existing HUD Alt+2/3/7 links support stage and advance cohorts.
            return lan_history_id(tid,season=season,day=day,qualified=selection['qualified'],advanced_stage=selection['advanced_stage'])
        kind=REPORT_MODE_KINDS.get(mode)
        if not kind or kind in ('series','teamresults','standings') and day is not None:return None
        from .report_exports import report_id
        return report_id(tid,kind,**selection)

    def graphics_selection_changed(self):
        if not self.graphics_editing:
            self.save_graphics_selection()

    def save_graphics_selection(self):
        if self.graphics_scope is None:return
        keys=[key for key,box in self.graphics_boxes.items() if box.isChecked()]
        choices={**self.graphics_choices,self.graphics_scope:keys}
        self.settings.setValue('graphics_sections',choices)
        try:
            self.settings.sync()
        except OSError:
            self.settings.setValue('graphics_sections',self.graphics_choices)
            self.set_status('Не удалось сохранить настройки.')
            return
        self.graphics_choices=choices
        self.schedule_broadcast_preview(force=True)

    def selected_graphics_document(self,identifier):
        return graphics_document(self.history_store,identifier,
                                 self.graphics_choices.get(identifier,DEFAULT_GRAPHICS_SECTIONS),getattr(self,'published',None))

    def export_section_checkboxes(self, texts):
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        boxes = {}
        groups = (
            ('Матч', ('live_players', 'last_match', 'mvp')),
            ('Турнир', ('standings', 'series', 'matches', 'teamresults', 'tournament_stats', 'mega_summary')),
            ('Игроки, команды и герои', ('players', 'teams', 'heroes', 'popular_heroes', 'winrate_leaders', 'records')),
        )
        for title, keys in groups:
            group = texts.bind(QGroupBox(), title, 'setTitle')
            grid = QGridLayout(group)
            for index, key in enumerate(keys):
                box = texts.bind(QCheckBox(), GRAPHICS_SECTIONS[key])
                grid.addWidget(box, index // 2, index % 2)
                boxes[key] = box
            layout.addWidget(group)
        return panel, boxes

    def build_named_datasets(self):
        group, form = self.group('Мои наборы данных')
        row = QHBoxLayout()
        self.named_dataset_selector = QComboBox()
        self.named_dataset_selector.setProperty('i18nUserData', True)
        self.named_dataset_selector.setAccessibleName(self.t('Мои наборы данных'))
        self.named_dataset_selector.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.named_dataset_selector.setMinimumContentsLength(12)
        row.addWidget(self.named_dataset_selector, 1)
        self.named_dataset_edit = self.button('Изменить…', lambda: self.edit_named_dataset(self.named_dataset_selector.currentData()))
        row.addWidget(self.named_dataset_edit)
        row.addWidget(self.button('Новый набор…', lambda: self.edit_named_dataset(), primary=True))
        form.addRow(row)
        self.named_dataset_links = {}
        for key, title in (('json', 'JSON URL'), ('api', 'API URL')):
            row = QHBoxLayout()
            field = QLineEdit()
            field.setReadOnly(True)
            field.setAccessibleName(title)
            row.addWidget(field, 1)
            button = self.button('Копировать', lambda _=False, field=field: self.copy(field.text()))
            row.addWidget(button)
            form.addRow(title, row)
            self.named_dataset_links[key] = field, button
        self.named_dataset_lan = self.button('Включить LAN-доступ', self.toggle_export)
        form.addRow(self.named_dataset_lan)
        self.named_dataset_selector.currentIndexChanged.connect(self.update_named_dataset_links)
        self.refresh_named_dataset_choices()
        return group

    def refresh_named_dataset_choices(self, selected=None):
        choices = [(key, dataset.name) for key, dataset in self.named_datasets.items()]
        options(self.named_dataset_selector, choices or [(None, self.t('Нет сохранённых наборов'))], selected)
        self.update_named_dataset_links()

    def update_named_dataset_links(self, *_):
        identifier = self.named_dataset_selector.currentData()
        urls = {}
        if identifier and self.export is not None:
            urls = {'json': self.export.profile_url(f'dataset-{identifier}'),
                    'api': self.export.dataset_url(identifier)}
        self.named_dataset_edit.setEnabled(bool(identifier))
        self.named_dataset_lan.setVisible(bool(identifier) and self.export is None)
        self.named_dataset_lan.setEnabled(self.lan_job is None)
        for key, (field, button) in self.named_dataset_links.items():
            field.setText(urls.get(key, ''))
            field.setCursorPosition(0)
            field.setPlaceholderText(self.t('Откройте LAN-доступ для получения URL' if identifier else 'Создайте набор данных'))
            button.setEnabled(key in urls)

    def edit_named_dataset(self, identifier=None):
        existing = self.named_datasets.get(identifier)
        dialog = QDialog(self)
        dialog.setWindowTitle(self.t('Изменить набор данных' if existing else 'Новый набор данных'))
        texts = TextBindings(self.t)
        layout = QVBoxLayout(dialog)
        form = QFormLayout()
        layout.addLayout(form)

        def field_row(title, field):
            caption = QLabel(self.t(title))
            caption.setBuddy(field)
            form.addRow(caption, field)

        name = QLineEdit(existing.name if existing else '')
        name.setObjectName('datasetName')
        name.setMaxLength(100)
        field_row('Название набора', name)
        tournament, period, cohort, player = (QComboBox() for _ in range(4))
        for combo, key, title in ((tournament, 'tournament', 'Турнир'), (period, 'period', 'Период / этап'),
                                  (cohort, 'cohort', 'Команды'), (player, 'player', 'Игроки')):
            combo.setObjectName('dataset_' + key)
            combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            combo.setMinimumContentsLength(16)
            field_row(title, combo)
        events = self.history_store.tournaments() if self.history_store else []
        choices = [(None, self.t('Выберите турнир')), *identity_choices(events)]
        options(tournament, choices, existing.tournament if existing else self.broadcast_tournament.currentData())

        panel, boxes = self.export_section_checkboxes(texts)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidget(panel)
        scroll.viewport().setAutoFillBackground(False)
        panel.setAutoFillBackground(False)
        scroll.setMinimumHeight(230)
        layout.addWidget(scroll, 1)
        for key, box in boxes.items():
            box.setObjectName('dataset_section_' + key)
            box.setChecked(key in (existing.sections if existing else DEFAULT_GRAPHICS_SECTIONS))
        actions = QHBoxLayout()
        actions.addStretch(1)
        save = QPushButton(self.t('Сохранить'))
        save.clicked.connect(dialog.accept)
        save.setObjectName('saveDataset')
        save.setDefault(True)
        actions.addWidget(save)
        cancel = QPushButton(self.t('Отмена'))
        cancel.clicked.connect(dialog.reject)
        actions.addWidget(cancel)
        layout.addLayout(actions)

        def validate():
            save.setEnabled(bool(name.text().strip() and tournament.currentData()
                                 and any(box.isChecked() for box in boxes.values())))

        def select_filter(combo, choices, selected, keep_missing=False):
            if keep_missing and selected not in {value for value, _ in choices}:
                choices = [*choices, (selected, self.t('Сохранённый фильтр') + ' · ' + selected)]
            options(combo, choices, selected)

        def refresh_players(selected='all', keep_missing=False):
            choices = self.broadcast_player_choices(tournament.currentData(), period.currentData(), cohort.currentData())
            select_filter(player, choices, selected, keep_missing)

        def refresh_scope(p='season-all', c='all', u='all', *, keep_missing=False):
            periods, teams = self.broadcast_scope_choices(tournament.currentData())
            select_filter(period, periods, p, keep_missing)
            select_filter(cohort, teams, c, keep_missing)
            refresh_players(u, keep_missing)
            validate()

        if existing:
            refresh_scope(existing.period, existing.cohort, existing.player, keep_missing=True)
        else:
            refresh_scope(self.broadcast_season.currentData() or 'season-all',
                          self.broadcast_cohort.currentData() or 'all',
                          (self.broadcast_player.currentData() or 'all')
                          if self.broadcast_category.currentData() == 'players' else 'all')
        tournament.currentIndexChanged.connect(lambda: refresh_scope())
        period.currentIndexChanged.connect(lambda: refresh_players(player.currentData() or 'all'))
        cohort.currentIndexChanged.connect(lambda: refresh_players(player.currentData() or 'all'))
        name.textChanged.connect(validate)
        for box in boxes.values():
            box.toggled.connect(validate)
        dialog.resize(625, 580)
        name.setFocus()
        try:
            if dialog.exec() != QDialog.DialogCode.Accepted or not save.isEnabled():
                return
            key = identifier if existing else uuid4().hex
            dataset = NamedDataset(name.text().strip(), tournament.currentData(), period.currentData(),
                                   cohort.currentData(), player.currentData(),
                                   tuple(key for key, box in boxes.items() if box.isChecked()))
            try:
                _ = dataset.scope
            except ValueError:
                self.set_status('Не удалось сохранить набор с выбранными фильтрами.')
                return
            datasets = {**self.named_datasets, key: dataset}
            old = self.settings.value('named_datasets', {})
            self.settings.setValue('named_datasets', {key: asdict(value) for key, value in datasets.items()})
            try:
                self.settings.sync()
            except OSError:
                self.settings.setValue('named_datasets', old)
                self.set_status('Не удалось сохранить настройки.')
                return
            self.named_datasets = datasets
            self.refresh_named_dataset_choices(key)
            self.set_status('Набор данных сохранён.')
        finally:
            dialog.deleteLater()

    def choose_export_data(self, *, parent=None):
        dialog = QDialog(parent or self)
        dialog.setWindowTitle(self.t('Выбрать данные…'))
        layout = QVBoxLayout(dialog)
        settings = self.categories['Выгрузки']
        index = settings.indexOf(self.export_selection)
        panels = QHBoxLayout()
        panels.setSpacing(14)
        layout.addLayout(panels, 1)

        tree = QTreeWidget(dialog)
        tree.setObjectName('exportDatasetTree')
        tree.setAccessibleName(self.t('Наборы данных'))
        tree.setHeaderHidden(True)
        tree.setUniformRowHeights(True)
        tree.setIndentation(17)
        tree.setStyleSheet('QTreeWidget#exportDatasetTree::item { min-height: 22px; }')
        tree.setMinimumWidth(255)
        current_mode = self.broadcast_mode.currentData()
        for _, name, modes in EXPORT_CATEGORIES:
            group = QTreeWidgetItem(tree, [self.t(name)])
            group.setFlags(group.flags() & ~Qt.ItemFlag.ItemIsSelectable)
            for mode, caption in modes:
                item = QTreeWidgetItem(group, [self.t(caption)])
                item.setToolTip(0, self.t(caption))
                item.setData(0, Qt.ItemDataRole.UserRole, mode)
                if mode == current_mode:
                    group.setExpanded(True)
                    tree.setCurrentItem(item)

        def choose(item, _previous):
            mode = item.data(0, Qt.ItemDataRole.UserRole) if item else None
            if mode and mode != self.broadcast_mode.currentData():
                self.select_broadcast_mode(mode)

        def toggle_group(item, _column):
            if item.childCount():
                item.setExpanded(not item.isExpanded())

        tree.currentItemChanged.connect(choose)
        tree.itemClicked.connect(toggle_group)
        panels.addWidget(tree, 2)

        filters = QScrollArea(dialog)
        filters.setWidgetResizable(True)
        filters.setFrameShape(QFrame.Shape.NoFrame)
        self.broadcast_form.setRowVisible(self.broadcast_category, False)
        self.broadcast_form.setRowVisible(self.broadcast_mode, False)
        filters.setWidget(self.export_selection)
        filters.viewport().setAutoFillBackground(False)
        self.export_selection.setAutoFillBackground(False)
        panels.addWidget(filters, 3)
        dialog.setMinimumWidth(740)
        dialog.resize(780, 520)
        done = QPushButton(self.t('Готово'))
        done.clicked.connect(dialog.accept)
        layout.addWidget(done)
        self.feed_preview.setCurrentIndex(0)
        self.graphics_editing=True
        try:
            accepted=dialog.exec() == QDialog.DialogCode.Accepted
            if accepted and self.broadcast_mode.currentData() in GRAPHICS_MODES:
                self.save_graphics_selection()
            return accepted
        finally:
            self.graphics_editing=False
            self.graphics_scope=None
            self.update_broadcast_links()
            filters.takeWidget()
            self.broadcast_form.setRowVisible(self.broadcast_category, True)
            self.broadcast_form.setRowVisible(self.broadcast_mode, True)
            settings.insertWidget(index, self.export_selection)
            self.export_selection.show()
            dialog.deleteLater()

    def _refresh_export_destinations(self):
        current=self.export_destination.currentData() or self.settings.value('export_destination','json')
        options(self.export_destination,[(key,self.t(label)) for key,label in (
            ('json','JSON по LAN'),('sheets','Онлайн-таблица (Google Sheets)'),('file','Локальный файл (CSV)'))],current)

    def export_destination_changed(self,*_):
        self.settings.setValue('export_destination',self.export_destination.currentData())
        self.update_broadcast_links()

    def update_cloud_button(self):
        count=sum(b.enabled for b in self.cloud_bindings)
        self.cloud_button.setText(self.t('Автообновление… ({count})',count=count) if count else self.t('Автообновление…'))
        self.cloud_button.setToolTip(self.t('Автоматически обновлять выбранные наборы в Google Sheets.'))
        self.export_cloud_button.setText(self.t('Настроить онлайн-таблицу… ({count})',count=count) if count else self.t('Настроить онлайн-таблицу…'))
        self.export_cloud_button.setToolTip(self.cloud_button.toolTip())

    def cloud_dataset_title(self):
        mode=self.broadcast_mode.currentData()
        parts=[self.broadcast_mode.currentText()]
        if mode in ('match','match-teams','hud-live'):
            parts.append(self.broadcast_match.currentText())
        elif mode=='match-live-rates':
            return parts[0]
        elif mode in ('last-result','last-mvp'):
            parts.append(self.broadcast_tournament.currentText())
        else:
            parts.extend((self.broadcast_tournament.currentText(),self.broadcast_season.currentText(),self.broadcast_cohort.currentText()))
            if self.broadcast_category.currentData()=='players':parts.append(self.broadcast_player.currentText())
        return ' · '.join(p for p in parts if p)

    def open_cloud_sync(self):
        from .qt_cloud_sync import CloudSyncDialog
        identifier=self.tournament_broadcast_identifier()
        title=self.cloud_dataset_title()
        defaults={'spreadsheet':self.settings.value('cloud_last_spreadsheet',self.inputs['sheet'].text(),type=str),
                  'credentials':self.settings.value('cloud_last_credentials',self.inputs['credentials'].text(),type=str),
                  'tab':('DSM - '+self.broadcast_mode.currentText())[:100]}
        if self.sections.currentIndex() == self.page_indexes['exports'] and self.feed_preview.currentData():
            enabled = [binding for binding in self.cloud_bindings if binding.enabled]
            binding = enabled[self.feed_preview.currentIndex() - 1]
            title = binding.title
            defaults.update(spreadsheet=binding.spreadsheet, credentials=binding.credentials, tab=binding.tab)
        def choose_dataset(parent):
            if self.choose_export_data(parent=parent):
                return self.tournament_broadcast_identifier(), self.cloud_dataset_title(), ('DSM - '+self.broadcast_mode.currentText())[:100]
        dialog=CloudSyncDialog(self,self.t,dataset=identifier,title=title,bindings=self.cloud_bindings,
            choose_dataset=choose_dataset,defaults=defaults,persist=self.persist_cloud_bindings,statuses=lambda:self.cloud_statuses)
        self.cloud_dialog=dialog
        dialog.exec()
        self.cloud_dialog=None
        dialog.deleteLater()

    def persist_cloud_bindings(self,bindings,defaults=None):
        # Persist only explicit operator-approved bindings. Private key contents
        # are never copied into settings; only the selected local file path.
        values={'cloud_bindings':[b.to_dict() for b in bindings]}
        if defaults:
            values.update({'cloud_last_spreadsheet':defaults['spreadsheet'],'cloud_last_credentials':defaults['credentials']})
        old={k:self.settings.value(k) for k in values}
        for k,v in values.items():self.settings.setValue(k,v)
        try:self.settings.sync()
        except OSError:
            for k,v in old.items():
                if v is None:self.settings.remove(k)
                else:self.settings.setValue(k,v)
            return False
        self.cloud_bindings=tuple(bindings)
        self.refresh_preview_feeds()
        self.render_feed_status()
        self.update_cloud_button()
        if self.start_workers:self.cloud_sync_tick()
        return True

    def cloud_sync_tick(self):
        if self.closing or self.cloud_job is not None:return
        if not self.cloud_bindings and not self.cloud_statuses:return
        bindings=self.cloud_bindings
        store=self.history_store
        tables=dict(self.multi_tables)
        if hasattr(self,'published'):
            tables['live-current']=self.published.players
            tables['match-live-rates']=self.published.profiles['match-live-rates']
        choices=dict(self.graphics_choices)
        live=getattr(self,'published',None)
        def provide(identifier):
            if identifier.startswith('graphics-'):
                return graphics_table(graphics_document(store,identifier,choices.get(identifier,DEFAULT_GRAPHICS_SECTIONS),live))
            return tables.get(identifier) if identifier in tables else tournament_table(store,identifier)
        def sync():
            try:result=self.cloud_engine.step(bindings,provide)
            except Exception:result={}
            self.events.put((None,'cloud_sync',result))
        self.cloud_job=Thread(target=sync,daemon=True)
        self.cloud_job.start()

    def receive_cloud_sync(self,statuses):
        self.cloud_job=None
        self.cloud_statuses=statuses
        if self.cloud_dialog is not None:self.cloud_dialog.refresh_status()
        self.render_feed_status()

    def export_preview_visible(self):
        return (hasattr(self,'export_tabs') and self.sections.currentIndex()==self.page_indexes.get('exports')
                and self.export_tabs.currentIndex()==self.export_page_indexes['data'])

    def schedule_broadcast_preview(self,*,force=False):
        if self.closing or not hasattr(self,'broadcast_preview_timer') or not self.export_preview_visible():
            return
        identifier=self.tournament_broadcast_identifier()
        key=(identifier,self.export_destination.currentData())
        changed=key!=self._export_preview_key
        if not changed and not force:return
        self._export_preview_key=key
        if changed:self._export_preview_serial+=1
        self._export_preview_request=(self._export_preview_serial,identifier,key[1])
        if changed:
            self.broadcast_preview_table.model().replace((),())
            self.broadcast_preview_count.setText(self.t('Загрузка предпросмотра…') if identifier else self.t('Выберите набор данных.'))
        if changed:
            self.broadcast_preview_timer.start(100)
        elif not self.broadcast_preview_timer.isActive():
            self.broadcast_preview_timer.start(int(max(100,1000*(1-monotonic()+self._export_preview_started_at))))

    def start_broadcast_preview(self):
        if self.closing or self.export_preview_job is not None or not self.export_preview_visible():
            return
        if self._export_preview_request is None:return
        serial,identifier,destination=self._export_preview_request
        self._export_preview_request=None
        self._export_preview_started_at=monotonic()
        store=self.history_store
        live_table=(self.published.players if identifier=='live-current' and hasattr(self,'published')
                    else self.published.profiles.get(identifier) if hasattr(self,'published') else None)
        def read_preview():
            from .export_preview import build_export_preview
            try:
                result=build_export_preview(store,identifier,live_table,graphics_choices=self.graphics_choices,graphics_live=getattr(self,'published',None),graphics_tabular=destination in ('file','sheets'))
            except Exception as error:
                self.events.put((None,'export_preview',(serial,None,str(error))))
            else:self.events.put((None,'export_preview',(serial,result,'')))
        self.export_preview_job=Thread(target=read_preview,daemon=True)
        self.export_preview_job.start()

    def receive_export_preview(self,serial,result,error):
        self.export_preview_job=None
        if self.closing:return
        if self._export_preview_request is not None and not self.broadcast_preview_timer.isActive():
            delay=0 if self._export_preview_request[0]!=serial else int(max(0,1000*(1-monotonic()+self._export_preview_started_at)))
            self.broadcast_preview_timer.start(delay)
        if serial!=self._export_preview_serial or not self.export_preview_visible():return
        table=self.broadcast_preview_table.model()
        if error or result is None:
            table.replace((),())
            self.broadcast_preview_count.setText(self.t('Предпросмотр недоступен: {error}',error=error))
            return
        from .export_preview import PREVIEW_LABELS
        headers=tuple(self.t(PREVIEW_LABELS.get(key,key)) for key in result.headers)
        table.replace(headers,result.rows,export_headers=result.headers)
        if not result.total:
            caption=self.t('Нет данных для выбранного набора.')
        elif result.history:
            caption=self.t('История HUD · показано {shown} из {total} матчей',shown=len(result.rows),total=result.total)
        else:
            caption=self.t('Показано {shown} из {total} строк · {columns} столбцов',shown=len(result.rows),
                           total=result.total,columns=len(result.headers))
        self.broadcast_preview_count.setText(caption)

    def save_tournament_broadcast(self, file_format):
        identifier = self.tournament_broadcast_identifier()
        if not identifier:return
        if identifier.startswith('graphics-'):
            data=self.selected_graphics_document(identifier)
            if data is None:return
            document=csv_text(*graphics_table(data)) if file_format=='csv' else json.dumps(data,ensure_ascii=False,indent=2)
        elif identifier.startswith('dsm-overlay-'):
            if file_format!='json':return
            body=OverlayHistoryFeed(lambda:self.history_store)(identifier)
            if body is None:
                self.set_status('Выберите источник итоговой статистики.')
                return
            document=body.decode('utf-8')
        else:
            table = self.published.players if identifier=='live-current' else self.published.profiles.get(identifier) or tournament_table(self.history_store, identifier)
            if table is None:
                self.set_status('Выберите источник итоговой статистики.')
                return
            document = csv_text(*table) if file_format == 'csv' else json.dumps(profile_rows(*table), ensure_ascii=False, indent=2)
        filename=identifier
        if (identifier.startswith(('report-','graphics-')) and
                (len(identifier)>100 or (self.broadcast_cohort.currentData() or '').startswith(('advanced:','team:'))
                or self.broadcast_category.currentData()=='players')):
            # Compact, readable Windows-safe filename; LAN scope IDs may be long.
            filename=self.cloud_dataset_title()
            filename=re.sub(r'[<>:"/\\|?*\x00-\x1f]', '-', filename)[:140].rstrip(' .')
        name, _ = QFileDialog.getSaveFileName(self, self.t('Сохранить '+file_format.upper()+'…'),
                                             filename+'.'+file_format, file_format.upper()+' (*.'+file_format+')')
        if name:self.save_file(name, document)

    def update_broadcast_links(self, *_):
        mode=self.broadcast_mode.currentData()
        tournament=mode not in ('match','match-teams','hud-live','last-result','last-mvp','match-live-rates')
        for combo,visible in ((self.broadcast_tournament,tournament or mode in ('last-result','last-mvp')),
                              (self.broadcast_match,not tournament and mode not in ('last-result','last-mvp','match-live-rates')),
                              (self.broadcast_season,tournament)):
            self.broadcast_form.setRowVisible(combo,visible)
        self.broadcast_form.setRowVisible(self.broadcast_cohort,tournament)
        self.broadcast_form.setRowVisible(self.broadcast_player,tournament and self.broadcast_category.currentData()=='players')
        self.graphics_panel.setVisible(mode in GRAPHICS_MODES)
        scope=self._graphics_identifier() if mode in GRAPHICS_MODES else None
        self.graphics_panel.setEnabled(bool(scope))
        if self.graphics_scope!=scope:
            self.graphics_scope=scope
            selected=self.graphics_choices.get(scope,DEFAULT_GRAPHICS_SECTIONS)
            for key,box in self.graphics_boxes.items():
                box.setChecked(key in selected)
        description={
            'graphics':'Отметьте разделы для единой ссылки LAN JSON.',
            'match':'Одна строка на игрока завершённого матча. K, D, A отдельно.',
            'match-teams':'Две строки: итоговые показатели каждой стороны матча.',
            'hud-live':'Текущие игроки выбранного HUD. Для прямого эфира.',
            'tournament':'Одна строка на Match ID. Дата, этап, команды, победитель и длительность.',
            'team-results':'Одна строка на команду: победы, поражения, техвины и итог этапа. Выберите турнир или этап, не день.',
            'players-total':'Одна строка на игрока за выбранный период: результаты и средние показатели.',
            'teams-total':'Одна строка на команду: победы, поражения и средние командные показатели.',
            'heroes':'Одна строка на героя: пики, винрейт и средние показатели.',
            'records':'Одна строка на вид рекорда: лучший результат и его Match ID.',
            'series':'Подтверждённые серии и технические победы. Выберите турнир или этап, не день.',
            'hud-history':'Специальный формат для HUD Manager Alt+2/3/7. Не для графстанции.'}
        detail=description.get(mode)
        if mode in GRAPHICS_MODES:detail=description['graphics']
        if detail is None:
            detail={'matches':description['tournament'],'teamresults':description['team-results'],
                    'players':description['players-total'],'teams':description['teams-total'],
                    'heroes':description['heroes'],'records':description['records'],'series':description['series'],
                    'standings':'Турнирная таблица выбранного этапа.',
                    'performances':'Одна строка на выступление выбранного игрока в матче.',
                    'popular':'Самые популярные герои в выбранном наборе.',
                    'winrate':'Герои с наибольшим винрейтом в выбранном наборе.',
                    'mvp':'MVP последнего завершённого матча в выбранном наборе.'}.get(REPORT_MODE_KINDS.get(mode),'')
        if mode in FIXED_GRAPHICS_MODES:
            detail='Анализ подтверждённых матчей по выбранным фильтрам; без фильтров — весь турнир.'
        if self.broadcast_category.currentData()=='stage' and self._export_scope()[0] is None:
            detail='Этап не выбран: данные за весь турнир.'
        self.broadcast_description.setText(self.t(detail))
        identifier = self.tournament_broadcast_identifier()
        destination=self.export_destination.currentData()
        history_only=bool(identifier and identifier.startswith('dsm-overlay-'))
        if hasattr(self,'export_scope_label'):
            self.export_scope_label.setText(self.cloud_dataset_title())
        self.export_cloud_button.setVisible(destination=='sheets')
        self.export_cloud_button.setEnabled(bool(identifier and supported_dataset(identifier)))
        self.export_lan_action.setVisible(destination=='json' and self.export is None)
        self.export_lan_action.setEnabled(self.lan_job is None)
        for fmt, field in self.broadcast_links.items():
            enabled=bool(identifier) and not (history_only and fmt=='csv')
            if enabled and self.export is not None and not (fmt=='csv' and identifier.startswith('graphics-')):
                if identifier=='live-current':
                    value=self.export.broadcast_url(VMIX_PLAYERS) if fmt=='json' else self.export.profile_url('default','csv')
                else:value=self.export.profile_url(identifier,fmt)
            else:value=''
            if field.text()!=value:field.setText(value);field.setCursorPosition(0)
            self.broadcast_copy[fmt].setEnabled(bool(value))
            self.broadcast_save[fmt].setEnabled(enabled)
            self.broadcast_output_form.setRowVisible(self.broadcast_rows[fmt],fmt=='json' and destination=='json' and self.export is not None)
            self.broadcast_save[fmt].setVisible(fmt=='csv' and destination=='file' and not history_only)
        self.schedule_broadcast_preview()

    def copy_tournament_broadcast(self, file_format):
        self.update_broadcast_links()
        field = self.broadcast_links[file_format]
        if not self.tournament_broadcast_identifier():
            self.set_status('Выберите источник итоговой статистики.')
        elif not field.text():
            self.set_status('Откройте LAN-доступ для получения URL')
        else:
            copied = self.copy(field.text())
            if not copied:
                field.setFocus()
                field.selectAll()
            return copied
        return False

    def copy_tournament_url(self, identifier, file_format):
        if self.export is None:
            return None
        return self.copy(self.export.profile_url(identifier, file_format))

    def set_theme(self, theme, *, save=True):
        theme = theme if theme in THEMES else 'dark'
        self.theme = theme
        self.theme_buttons[theme].setChecked(True)
        for value, button in self.theme_buttons.items():
            button.setIcon(theme_icon(theme, value))
        self.setStyleSheet(hud_stylesheet(theme) + TABLE_STYLE % COLORS[theme])
        self.setPalette(hud_palette(theme, QApplication.palette()))
        self.settings.setValue('theme', theme)
        if save:
            self.save_settings()

    def choose_file(self, key, mode):
        field = self.inputs[key]
        chooser = QFileDialog.getSaveFileName if mode == 'save' else QFileDialog.getOpenFileName
        ext = 'JSON' if key == 'credentials' else 'CSV'
        selected, _ = chooser(self, self.t('Выбрать файл'), field.text(), f'{ext} (*.{ext.lower()})')
        if selected:
            field.setText(selected)

    def save_settings(self, *, reconcile_queue=True):
        self.settings.setValue('source_kind', self.source_kind.currentData())
        self.settings.setValue('mode', self.destination_mode.currentData())
        self.settings.setValue('archive_mode', self.archive_mode.currentData() or 'broadcast')
        for key, field in self.inputs.items():
            self.settings.setValue(key, field.text())
        self.settings.setValue('additional_huds',self.additional_sources.toPlainText())
        self.settings.setValue('final_match_ids',self.final_ids_edit.toPlainText())
        self.settings.setValue('parallel_decoders',self.decoder_limit.value())
        self.settings.setValue('multi_selected_slot',self.multi_selected_slot)
        self.settings.setValue('profiles', [profile.to_dict() for profile in self.profiles.values()])
        self.settings.setValue('active_profile', self.active_id)
        try:
            self.settings.sync()
        except OSError:
            self.source_error('Не удалось сохранить настройки. Проверьте права на папку настроек DSM.')
            return False
        if reconcile_queue and self.history_store is not None:
            try:
                ids=match_ids(self.final_ids_edit.toPlainText())
            except ValueError:
                # Do not prune anything on an invalid or half-entered list.
                pass
            else:
                try:
                    self.history_store.reconcile_match_intake(ids)
                except (SqliteError,OSError) as error:
                    self.source_error('Не удалось синхронизировать очередь с БД: {error}',error=error)
                    return False
        return True

    def start(self):
        if self.worker is not None or self.closing:
            return
        mode = 'none' if self.source_kind.currentData()=='final_ids' else self.destination_mode.currentData()
        inputs = {key: field.text().strip() for key, field in self.inputs.items()}
        required = ('csv',) if mode == 'csv' else ('sheet', 'tab', 'credentials') if mode == 'sheets' else ()
        if any(not inputs[key] for key in required):
            self.open_section('exports')
            self.open_export_tool('write')
            self.source_error('Заполните настройки выбранной выгрузки.')
            return
        match_id = None
        sources=()
        ids=()
        parallel=False
        source_contexts={}
        try:
            source_kind=self.source_kind.currentData()
            if source_kind=='source_tv':
                match_id=validate_match_id(inputs['match_id'])
            else:
                if source_kind=='panorama':inputs['source']=normalize_hud_source(inputs['source'])
                ids=match_ids(self.final_ids_edit.toPlainText())
                if source_kind=='final_ids':
                    if not ids:
                        raise ValueError('Укажите хотя бы один Match ID.')
                    parallel=True
                elif self.additional_sources.toPlainText().strip() or ids or source_key(inputs['source']) in self.settings.value('hud_source_contexts',{},type=dict):
                    sources=hud_urls(inputs['source'],self.additional_sources.toPlainText())
                    if not sources:
                        raise ValueError('Вставьте URL JSON из HUD Manager.')
                    parallel=True
                    assignments=self.settings.value('hud_source_contexts',{},type=dict)
                    allowed={0,*(t['id'] for t in self.history_store.tournaments())} if self.history_store else {0}
                    for url in sources:
                        key=source_key(url)
                        if key not in assignments:
                            continue
                        binding=assignments[key]
                        if not isinstance(binding,list) or len(binding)!=2 or type(binding[0]) is not int or binding[0] not in allowed or not isinstance(binding[1],str):
                            raise ValueError('Проверьте назначения в «Турниры источников».')
                        source_contexts[key]=tuple(binding)
                else:
                    panorama_endpoints(inputs['source'])
                if parallel and self.history_store is None:
                    raise ValueError('Для параллельного сбора нужна локальная база DSM.')
        except ValueError as error:
            self.open_settings('Подключение')
            self.source_error(str(error))
            return
        if not self.save_settings():
            return

        try:
            if ids and self.history_store:
                self.history_store.register_match_intake(ids,self.tournament_context,inputs['season'])
        except (SqliteError,OSError,ValueError) as error:
            self.source_error(str(error))
            return
        template = Path(inputs['template']) if inputs['template'] and required else None
        args = Namespace(match_id=match_id, source=inputs['source'], template=template, hidden_king_side=3,
                         archive=self.database_directory / 'snapshots.jsonl', archive_limit=DEFAULT_SEGMENT_BYTES,
                         archive_interval=ARCHIVE_INTERVALS.get(self.archive_mode.currentData(),5), archive_compress=True,
                         csv=Path(inputs['csv']) if mode == 'csv' else None,
                         sheet=inputs['sheet'] if mode == 'sheets' else None,
                         tab=inputs['tab'], credentials=inputs['credentials'],
                         profile_provider=lambda: self._active_profile,
                         tournament_sync=source_kind=='panorama',
                         source_contexts=source_contexts,hud_sources=sources,final_ids=ids,parallel=parallel,decoder_limit=self.decoder_limit.value(),
                         season=inputs['season'],season_provider=lambda:self.stage_context)
        self.parallel_active=parallel
        self._final_add_requests=FinalQueueRequests() if parallel else None
        args.final_add_requests=self._final_add_requests
        self._queue_report={'matches':[(ident,'queued') for ident in ids],'decoders':0,'maximum':self.decoder_limit.value()}
        self._queue_details={}
        self.render_final_queue()
        self.multi_sources=[{'slot':slot,'matchId':None,'role':'waiting'} for slot in range(1,len(sources)+1)] if parallel else []
        self.multi_tables={}
        self.multi_live_frames=()
        self.multi_selected_slot=min(self.multi_selected_slot,max(1,len(sources)))
        self.multi_selector.setVisible(bool(self.multi_sources))
        self.multi_status.setVisible(bool(self.multi_sources))
        self.final_queue_status.setText(self.t('Ожидание финалов по Match ID…') if ids else '')
        self.final_queue_status.setVisible(bool(ids))
        self.refresh_parallel_sources()
        self.generation += 1
        self.stop_event = Event()
        self.snapshots = {'prediction': win_probability(None)}
        self._hud_context_name = None
        self._native_match_received = float('-inf')
        self.prediction_stopped = False
        self.slots, self.base_rows, self.template_table = [], [], ()
        self.match_id = self.mvp = None
        self.template_active = template is not None
        self.display_match = ('Ожидание данных', {})
        self.db_indicator.setText(self.t('БД · ожидание записи' if self.history_store else 'БД недоступна'))
        self.source_error('')
        self.set_status('Поиск трансляции SourceTV…' if match_id else
                        'Ожидание финалов по Match ID…' if not sources and ids else 'Подключение к HUD Manager…')
        self.update_views()
        if self.start_workers:
            capture = (HistoryCapture(self.history_store, season=inputs['season'], minimum_interval=1.0,
                                      tournament_provider=lambda: self.tournament_context)
                       if self.history_store and not parallel else None)
            self.worker = Thread(target=self.collect, args=(args, self.generation, self.stop_event, capture),
                                 daemon=True)
            self.set_collecting(True)
            self.worker.start()
            self.remember_collection(True)
        self.open_section('connection')

    def collect(self, args, generation, stop, capture):
        def observe(kind, value):
            if kind == 'tournament_sync':
                if not stop.is_set():
                    result=self.import_sync_gold(value)
                    self.events.put((generation, 'tournament_sync_result', result))
                    report,error=result
                    return bool(report and report.get('applied') and error is None)
                return False
            self.events.put((generation, kind, value))
            if capture is not None and kind in ('match','hud','pov','source_tv','panorama'):
                try:
                    if capture.observe(kind, value):
                        terminal = kind=='match' and isinstance(value,dict) and (value.get('final') is True or value.get('matchEnded') is True)
                        self.events.put((generation, 'history', 'final' if terminal else None))
                except (OSError, ValueError, SqliteError) as error:
                    self.events.put((generation, 'history_error', str(error)))

        try:
            # The collector opens the archive on the first observed frame.
            args.archive.parent.mkdir(parents=True, exist_ok=True)
            if self.history_store is not None:
                store = self.history_store
                args.load_saved_kda = store.saved_live_players
                def save_final(records):
                    try:
                        if store.ingest_game_final_matches(records):
                            self.events.put((generation, 'history', 'final'))
                    except (OSError, ValueError, SqliteError) as error:
                        self.events.put((generation, 'history_error', str(error)))
                        raise OSError('Final match archive write failed') from error
                args.final_match_sink = save_final
                def save_intermediate(records):
                    try:
                        if store.ingest_intermediate_matches(records):
                            self.events.put((generation, 'history', None))
                    except (OSError, ValueError, SqliteError) as error:
                        self.events.put((generation, 'history_error', str(error)))
                        raise OSError('Intermediate match archive write failed') from error
                args.intermediate_match_sink = save_intermediate
            if getattr(args,'parallel',False):
                # Use the explicit local fallback for newly captured games.
                # An exact imported HUD match context remains authoritative.
                provider=lambda: self.tournament_context
                queue=FinalMatchQueue(args.final_ids,self.history_store,observe,season=args.season,
                                      tournament_provider=provider,decoders=args.decoder_limit,
                                      add_requests=getattr(args,'final_add_requests',None),intake_pre_registered=True)
                run_parallel(args,self.history_store,stop,observe,selection=lambda:self.multi_selected_slot,
                             tournament_provider=provider,season=args.season,final_queue=queue)
            else:
                run(args, stop=stop, observe=observe)
        except Exception as error:
            message = str(error) if isinstance(error, (ValueError, ImportError)) else ''
            self.events.put((generation, 'source_error', message or
                             'Сбор прерван. Проверьте настройки источника и доступ к файлам выгрузки.'))
        finally:
            if capture is not None:
                try:
                    if capture.flush():
                        self.events.put((generation, 'history', None))
                except (OSError, ValueError, SqliteError) as error:
                    self.events.put((generation, 'history_error', str(error)))
            self.events.put((generation, 'stopped', None))

    def set_collecting(self, collecting):
        self.source_indicator.setText(self.source_kind.currentText() + ' · ' + self.t('Ожидание данных'))
        self.connection_shortcut.setVisible(not collecting)
        self.source_group.setEnabled(not collecting)
        self.inputs['source'].setEnabled(not collecting)
        self.destination_group.setEnabled(not collecting)
        self.archive_mode.setEnabled(not collecting)
        self.season_input.setEnabled(not collecting or self.parallel_active)
        self.stage_button.setEnabled(self.season_input.isEnabled())
        self.start_button.setVisible(not collecting)
        self.stop_button.setVisible(collecting)
        self.stop_button.setEnabled(collecting)
        self.sync_enabled.setEnabled(not collecting)
        self._update_capture_mode()
        self.append_ids_button.setEnabled(not collecting or self.parallel_active)
        self.render_final_queue()
        self.gold_sync_message = ('Синхронизация турнира доступна только через HUD Manager.'
                                  if collecting and self.source_kind.currentData() == 'source_tv'
                                  else 'Ожидание подключения к HUD Manager.' if self.sync_enabled.isChecked()
                                  else 'Автоматическая синхронизация отключена.')
        self.render_dashboard()

    def remember_collection(self, active):
        self.settings.setValue('resume_collection', active)
        try:
            self.settings.sync()
        except OSError as error:
            self.set_status('Не удалось сохранить настройки: {error}', error=str(error))

    def stop(self):
        self.remember_collection(False)
        self.stop_event.set()
        if self.end_prediction():
            self.update_views()
        self.stop_button.setEnabled(False)
        self.set_status('Остановка…')
        self.source_error('')

    def end_prediction(self):
        self.prediction_stopped = True
        current = self.snapshots['prediction']
        unavailable = win_probability(None)
        if current == unavailable or confirmed_result(current):
            return False
        self.snapshots['prediction'] = unavailable
        return True

    def refresh(self):
        changed = False
        for _ in range(512):
            try:
                generation, kind, value = self.events.get_nowait()
            except Empty:
                break
            if kind == 'interfaces':
                self.receive_interfaces(*value)
            elif kind == 'lan':
                self.receive_lan(*value)
            elif kind == 'batch_csv':
                self.receive_batch_csv(*value)
            elif kind == 'export_preview':
                self.receive_export_preview(*value)
            elif kind == 'cloud_sync':
                self.receive_cloud_sync(value)
            elif kind == 'portable_backup':
                self.receive_portable_backup(*value)
            elif generation == self.generation and not self.closing:
                changed |= self.receive(kind, value)
        if self.worker is not None and not self.worker.is_alive():
            self.worker.join()
            self.worker = None
            changed |= self.end_prediction()
            self.set_collecting(False)
            if self.stop_event.is_set():
                self.set_status('Сбор остановлен.')
        if self.closing:
            if self.worker is None and self.lan_job is None and self.batch_csv_job is None and self.export_preview_job is None and self.cloud_job is None and self.backup_job is None and not self.gold_import_panel.busy:
                self.close()
            return
        if changed:
            self.update_views()
        # Live status can change without a durable history write (reconnect,
        # disconnect, or a frozen stream). Refresh the visible records once
        # on that transition, including when no more events arrive.
        current = self._current_database_matches()
        current = current if isinstance(current,(list,tuple)) else [current]
        ids = frozenset(str(frame['matchId']) for frame in current if frame)
        if ids != self._database_live_ids:
            self._database_live_ids = ids
            if (self.sections.currentIndex()==self.page_indexes['database'] and
                    self.database_tabs.currentIndex()==self.database_tab_indexes['records']):
                self.history_dirty = True
        self._flush_history_refresh()

    def _flush_history_refresh(self):
        if not self.history_dirty:
            return
        if not self._history_urgent and monotonic()-self._history_refresh_at < .5:
            return
        final_changed=self._history_urgent
        self.history_dirty = self._history_urgent = False
        self._history_refresh_at = monotonic()
        if final_changed:
            # A final may resolve previously unknown rosters or correct another
            # queued match. Refresh the saved-row projection once per event
            # batch, not on each live snapshot or repeated API poll.
            self._queue_details.clear()
            self.render_final_queue()
        if self.sections.currentIndex()==self.page_indexes['exports']:
            self.refresh_broadcast_choices()
            return
        if self.sections.currentIndex() == self.page_indexes['analytics']:
            if final_changed:
                self.refresh_last_result()
                self.analytics_panel.refresh_tournaments()
            return
        if self.sections.currentIndex() != self.page_indexes['database']:
            return
        index = self.database_tabs.currentIndex()
        if index == self.database_tab_indexes['records']:
            self.database_panel.refresh()
        elif index == self.database_tab_indexes['history']:
            self.history_panel.refresh()

    def _current_native_match(self):
        # Never use a stale UI frame as evidence of current live play.
        value=self.snapshots.get('match')
        if (self.worker is not None and self.worker.is_alive() and
                monotonic()-self._native_match_received <= 5 and isinstance(value,dict) and
                value.get('nativeMatchLive') is True and value.get('matchEnded') is False and
                value.get('matchId')):
            return value
        return None

    def _current_database_matches(self):
        # The DB status is an operator-facing indication of live collection,
        # not evidence that can reopen a durable final or certify match end.
        # Explicit SourceTV in HUD Manager has no nativeMatchLive flag.
        if (self.worker is None or not self.worker.is_alive() or self.stop_event.is_set()
                or monotonic()-self._native_match_received > 5):
            return None
        if self.parallel_active:
            return self.multi_live_frames
        value = self.snapshots.get('match')
        if not isinstance(value,dict) or terminal(value):
            return None
        native = self._current_native_match()
        if native is not None:
            return native
        if (value.get('nativeMatchLive') is None and value.get('status')=='live'
                and (value.get('kdaSource')=='sourcetv' or self.source_kind.currentData()=='source_tv')
                and valid_frame(value)):
            return value
        return None

    def choose_parallel_source(self,*_):
        slot=self.multi_selector.currentData()
        if type(slot) is int:
            self.multi_selected_slot=slot

    def refresh_parallel_sources(self):
        roles={'waiting':'Ожидание','offline':'Нет сигнала','primary':'Основной','standby':'Резервный'}
        choices=[]
        tournaments={t['id']:t['name'] for t in self.history_store.tournaments()} if self.history_store else {}
        for row in self.multi_sources:
            label=f"HUD {row['slot']} · {row.get('matchId') or '—'} · {self.t(roles.get(row.get('role'),'Ожидание'))}"
            context=row.get('context')
            if context is not None:
                tid,stage=context
                label+=' · '+(tournaments.get(tid,str(tid)) if tid else self.t('Обычные матчи'))
                if stage:
                    label+=' / '+stage
            if row.get('context_conflict'):
                label+=' · '+self.t('Другой турнир/этап у сохранённого матча')
            if row.get('conflict'):
                label+=' · '+self.t('Различие данных')
            if row.get('final'):
                label+=' · '+self.t('Финал')
            choices.append((row['slot'],label))
        options(self.multi_selector,choices,self.multi_selected_slot)
        active={r.get('matchId') for r in self.multi_sources if r.get('role')=='primary' and not r.get('final')}
        self.multi_status.setText(self.t('HUD: {sources} · Матчи: {matches}',sources=len(self.multi_sources),matches=len(active)))
        self.multi_status.setVisible(bool(self.multi_sources))
        self.multi_selector.setVisible(bool(self.multi_sources))

    def _all_current_native_matches(self):
        if self.parallel_active and self.worker is not None and self.worker.is_alive() and monotonic()-self._native_match_received<=5:
            return self.multi_live_frames
        return self._current_native_match()

    def receive(self, kind, value):
        if kind=='multi_state':
            previous=[(r['slot'],r.get('matchId')) for r in self.multi_sources]
            self.multi_sources=value['sources']
            self.multi_tables=value['tables']
            self.multi_live_frames=tuple(value.get('live_frames',()))
            self._native_match_received=monotonic()
            self.refresh_parallel_sources()
            if previous!=[(r['slot'],r.get('matchId')) for r in self.multi_sources] and self.sections.currentIndex()==self.page_indexes['exports']:
                self.refresh_broadcast_choices()
            self.snapshots=value['snapshots']
            self.match_id,self.slots,self.mvp=value['match_id'],value['slots'],value['mvp']
            state=MatchState()
            for side,slot,p in self.slots:
                state.players.setdefault(side,{})[slot]=p
            self.base_rows=state.player_rows()
            self.template_table=tuple(tuple(r) for r in value.get('template_table',()))
            self.display_match=('Матч {match}',{'match':self.match_id}) if self.match_id else ('Ожидание данных',{})
            if value['sources']:
                self.source_indicator.setText(self.source_kind.currentText() + ' · ' + self.t(
                    'Подключено' if value.get('active') else 'Ожидание данных'))
                status='Данные получены.' if self.match_id else 'Ожидание данных'
                if not value.get('active') and self.match_id:
                    status='Ожидание сигнала · последние полученные данные'
                if self.status_message[0]!=status:
                    self.set_status(status)
            return True
        if kind=='final_queue':
            status={'queued':'В очереди','checking':'Проверка','waiting':'Ожидание финала','hud':'Собирается через HUD','saved':'Сохранено','protected':'Локальная запись защищена',
                    'incomplete':'Неполные данные','not_found':'Нет данных API','network_error':'Нет связи',
                    'api_error':'Ошибка API','rate_limited':'Лимит API','api_unavailable':'API недоступен'}
            rows=value['matches']
            saved=sum(st=='saved' for _,st in rows)
            pending=[(mid,st) for mid,st in rows if st!='saved']
            details=pending[:12] if pending else rows[:12]
            self._queue_report=value
            self.render_final_queue()
            self.final_queue_status.setText(self.t('Финалы по Match ID · декодеры {count}/{maximum}',count=value['decoders'],maximum=value['maximum'])+
                f' · {saved}/{len(rows)} '+self.t('Сохранено')+'\n'+' · '.join(f'{mid}: {self.t(status.get(st,st))}' for mid,st in details)+
                (f' · +{max(0,len(pending or rows)-len(details))}' if len(pending or rows)>len(details) else ''))
            self.final_queue_status.setVisible(True)
            if not self.multi_sources:
                status='Финалы сохранены.' if rows and saved==len(rows) else 'Пауза API' if value.get('pause_until',0)>time() else 'Ожидание финалов по Match ID…'
                if self.status_message[0]!=status:
                    self.set_status(status)
            return False
        if kind == 'stopped':
            return self.end_prediction()
        if kind == 'prediction' and self.prediction_stopped and not confirmed_result(value):
            return False
        if kind == 'tournament_sync_status':
            self.gold_sync_message = value
            if value == 'На HUD не выбран турнир.':
                self._hud_context_name = None
                self.render_dashboard()
            self.gold_sync_status.setText(self.t(value))
        elif kind == 'tournament_sync_result':
            self.sync_gold(value)
        elif kind == 'tournament_sync':
            # Only the importer report may reach the live GUI dispatcher.
            return False
        elif kind == 'status':
            self.set_status(value)
        elif kind == 'source_error':
            self.source_error(value)
        elif kind == 'hud_stale':
            self._native_match_received = float('-inf')
            self.source_indicator.setText(self.source_kind.currentText() + ' · ' + self.t('Ожидание данных'))
            self.set_status('Ожидание сигнала · последние полученные данные')
        elif kind == 'source_ready':
            self.source_indicator.setText(self.source_kind.currentText() + ' · ' + self.t('Подключено'))
            self.source_error('')
        elif kind == 'mvp':
            self.mvp = value
            return True
        elif kind == 'table':
            self.template_table = tuple(tuple(row) for row in value)
            return True
        elif kind == 'players':
            return False
        elif kind == 'player_slots':
            self.match_id, self.slots = value
            state = MatchState()
            for side, slot, player in self.slots:
                state.players.setdefault(side, {})[slot] = player
            self.base_rows = state.player_rows()
            return True
        elif kind in ('history', 'history_error'):
            db_status = self.t('БД · ошибка записи') if kind == 'history_error' else (
                self.t('БД · сохранено') + ' ' + datetime.now().strftime('%H:%M:%S'))
            self.db_indicator.setText(db_status)
            if kind == 'history_error':
                self.set_status('Не удалось обновить историю: {error}', error=value)
            elif (value == 'final' or self.sections.currentIndex()==self.page_indexes['exports'] or
                  self.sections.currentIndex() == self.page_indexes['database'] and
                  self.database_tabs.currentIndex() in (self.database_tab_indexes['history'],self.database_tab_indexes['records'])):
                self.history_dirty = True
                self._history_urgent |= value == 'final'
        elif kind != 'player_data':
            if kind == 'match' and isinstance(value, dict):
                previous = self.snapshots.get('match') or {}
                if value.get('matchId') and str(value['matchId']) != str(previous.get('matchId')):
                    for key in ('hud', 'heroes', 'recap', 'overlays', 'panorama', 'pov'):
                        self.snapshots.pop(key, None)
                self.source_indicator.setText(self.source_kind.currentText() + ' · ' + self.t('Подключено'))
                self._native_match_received=monotonic()
                if value.get('matchId'):
                    self.display_match = ('Матч {match}', {'match': value['matchId']})
                elif value.get('teams'):
                    self.display_match = ('Текущий матч без ID · {clock}', {
                        'clock': value.get('gameClock')})
                else:
                    self.display_match = ('Ожидание сигнала · последние полученные данные', {})
                self.set_status('Данные получены.' if any(team.get('players') for team in value.get('teams') or [])
                                else 'Ожидание данных')
            if self.snapshots.get(kind) != value:
                self.snapshots[kind] = value
                return True
        return False

    def source_error(self, message, **values):
        if message:
            self.source_indicator.setText(self.t('Источник · нет связи'))
        self.source_message = message, values
        prefix = 'Источник матча недоступен ('
        if message.startswith(prefix):
            code, separator, hint = message[len(prefix):].partition('). ')
            if separator:
                message = 'Источник матча недоступен ({code}). {hint}'
                values = {'code': self.t(code), 'hint': self.t(hint)}
        self.connection_notice.setText(self.t(message, **values))
        self.connection_notice.setVisible(bool(message))

    def set_status(self, message, **values):
        self.status_message = message, values
        self.status.setText(self.t(message, **values))
        self.render_dashboard()

    def render_status(self):
        message, values = self.status_message
        self.status.setText(self.t(message, **values))
        message, values = self.source_message
        self.source_error(message, **values)
        self.lan_notice.setText(self.t(self.lan_message))

    def update_views(self):
        tables = {identifier: self.render_profile(profile) for identifier, profile in self.profiles.items()}
        self.preview = ((self.template_table[0], self.template_table[1:]) if self.template_table else EMPTY
                        ) if self.template_active else tables[self.active_id]
        payload = snapshot_payload(self.snapshots, [self.preview[0], *self.preview[1]] if self.preview[0] else [])
        raw = json.dumps(payload, ensure_ascii=False, separators=(',', ':'))
        from .tournament_exports import live_rates_table
        current=self.snapshots.get('match') or {}
        clock=current.get('gameClock') if str(current.get('matchId'))==str(self.match_id) else None
        tables['match-live-rates']=live_rates_table(self.slots,clock)
        self.published = ExportSnapshot(raw, MappingProxyType({**tables,**self.multi_tables}), self.render_profile(DEFAULT_PROFILE),
                                        self.match_id,live_rates_table(self.slots, clock, graphics=True))
        if self.export_preview_visible() and (self.tournament_broadcast_identifier() or '').endswith(('live-current','live-players','match-live-rates')) and monotonic()-self._export_preview_live_at>=1:
            self._export_preview_live_at=monotonic()
            self.schedule_broadcast_preview(force=True)
        from .qt_manual_json import overlay_data
        available = frozenset(overlay_data(payload))
        if available != getattr(self, '_overlay_source_keys', None):
            self._overlay_source_keys = available
            if self.sections.currentIndex() == self.page_indexes['exports']:
                self.overlay_tables.refresh()
        if (self.sections.currentIndex() == self.page_indexes['settings']
                and self.settings_stack.currentWidget() is self.categories['Инструменты экспорта'].parentWidget()
                and self.export_tool_selector.currentData() == 'diagnostics'):
            self.refresh_incoming(payload)
        self.render_players()
        self.render_live_workspace()
        self.render_dashboard()

    def refresh_incoming(self, payload):
        self.field_rows = tuple(field_records(payload))
        self.update_field_filters()
        self.update_field_table()

    def render_profile(self, profile):
        headers, rows = render_export(self.snapshots, profile, self.slots, self.match_id, self.base_rows)
        return tuple(headers), tuple(tuple(row) for row in rows)

    def render_players(self):
        title, values = self.display_match
        if not values.get('clock') and 'clock' in values:
            values = {**values, 'clock': self.t('таймер недоступен')}
        self.match_label.setText(self.t(title, **values))
        if self.mvp and self.mvp[1]:
            mvp, player = self.mvp
            self.mvp_label.setText(f'{self.t(mvp)} · {player}')
        else:
            self.mvp_label.setText('')
        estimate = self.snapshots['prediction']
        method = {'upstream': 'данные источника', 'result': 'окончательный результат',
                  'souls_heuristic_uncalibrated': 'оценка по душам, без калибровки'}.get(estimate.get('method'))
        if estimate.get('amber') is not None and estimate.get('sapphire') is not None and method is not None:
            fit = self.t('Amber {amber}% · Sapphire {sapphire}% · {method}',
                         amber=f"{estimate['amber']:g}", sapphire=f"{estimate['sapphire']:g}", method=self.t(method))
            self.prediction_label.setText(f"{self.t('Оценка победы')} · {fit}")
        else:
            self.prediction_label.setText(self.t('Оценка победы недоступна'))
        if self.template_active:
            description = self.t('Шаблон RIO · профиль применяется только к ссылкам профиля.')
        else:
            description = self.t('Профиль «{profile}» · {layout}', profile=self.active_profile.name,
                                 layout=self.t(LAYOUTS[self.active_profile.layout]))
        self.preview_label.setText(description)

        headers, rows = self.preview
        labels = headers if self.template_active else self.preview_headers()
        model = self.player_table.model()
        changed_columns = headers != model.export_headers
        model.replace(labels, rows, export_headers=headers)
        if changed_columns and not self.template_active and self.active_profile.layout == 'players':
            default_widths = dict(zip(DEFAULT_COLUMNS, (94, 120, 112, 72, 40, 40, 40, 83, 90, 88)))
            for index, key in enumerate(self.active_profile.columns or DEFAULT_COLUMNS):
                width = self.fontMetrics().horizontalAdvance(labels[index]) + 24
                self.player_table.setColumnWidth(index, max(default_widths.get(key, 100), min(width, 320)))

    def preview_headers(self):
        profile = self.active_profile
        keys = profile.columns or DEFAULT_COLUMNS
        captions = {key: profile.aliases.get(key, column_caption(key, self.t)) for key in keys}
        if profile.layout == 'players':
            return tuple(captions.values())
        return (*(captions[key] for key in keys if key.startswith('global:')),
                *(f'{side}_{index}_{captions[key]}' for side in ('amber', 'sapphire')
                  for index in range(1, 7) for key in keys if not key.startswith('global:')))

    def refresh_profiles(self):
        options(self.profile_selector, [(identifier, profile.name) for identifier, profile in self.profiles.items()],
                self.active_id)
        options(self.layout_selector, [(key, self.t(caption)) for key, caption in LAYOUTS.items()],
                self.active_profile.layout)
        self.delete_button.setEnabled(self.active_id != 'default')
        self.update_lan_links()

    def profile_chosen(self, *_):
        self.set_active_profile(self.profile_selector.currentData())

    def layout_chosen(self, *_):
        layout = self.layout_selector.currentData()
        if layout and layout != self.active_profile.layout:
            try:
                self.save_profile(replace(self.active_profile, layout=layout))
            except ValueError as error:
                self.source_error(str(error))
                self.refresh_profiles()

    def set_active_profile(self, identifier):
        if identifier not in self.profiles:
            return
        self.active_id = identifier
        self._active_profile = self.profiles[identifier]
        self.refresh_profiles()
        self.update_views()
        self.save_settings()

    def save_profile(self, profile):
        self.profiles[profile.identifier] = profile
        self.set_active_profile(profile.identifier)

    def rename_profile(self, identifier, name):
        self.save_profile(replace(self.profiles[identifier], name=name))

    def delete_profile(self, identifier):
        if identifier != 'default' and identifier in self.profiles:
            del self.profiles[identifier]
            self.set_active_profile('default' if self.active_id == identifier else self.active_id)

    def prompt_profile_name(self, title, *, current=''):
        name, accepted = QInputDialog.getText(self, self.t(title), self.t('Название профиля'), text=current)
        return name.strip() if accepted else ''

    def new_profile(self):
        name = self.prompt_profile_name('Новый профиль')
        if name:
            self.save_profile(replace(self.active_profile, identifier=uuid4().hex, name=name))

    def prompt_rename(self):
        name = self.prompt_profile_name('Переименовать', current=self.active_profile.name)
        if name:
            self.rename_profile(self.active_id, name)

    def prompt_delete(self):
        if QMessageBox.question(self, self.t('Удалить профиль'),
                                self.t('Удалить профиль «{profile}»?', profile=self.active_profile.name)
                                ) == QMessageBox.StandardButton.Yes:
            self.delete_profile(self.active_id)

    def edit_columns(self):
        dialog = ColumnDialog(self, self.active_profile, available_columns(self.snapshots), self.t)
        if dialog.exec() == ColumnDialog.DialogCode.Accepted:
            self.save_profile(dialog.result_profile)
        dialog.deleteLater()

    def update_field_filters(self):
        sources = dict.fromkeys(row[0] for row in self.field_rows)
        players = sorted({row[2] for row in self.field_rows if row[2]}, key=str.casefold)
        items = [
            (self.field_source, 'Все источники', [(key, self.t(SOURCE_CAPTIONS.get(key, key))) for key in sources]),
            (self.field_category, 'Все категории', [(key, self.t(CATEGORIES[key])) for key in ('player', 'global')]),
            (self.field_player, 'Все игроки', [(player, player) for player in players]),
        ]
        for combo, caption, choices in items:
            options(combo, [('', self.t(caption)), *choices], combo.currentData())

    def sort_fields(self, column):
        self.field_descending = not self.field_descending if self.field_sort == column else False
        self.field_sort = column
        self.update_field_table()

    def update_field_table(self, *_):
        model = self.field_table.model()
        selected = self.selected_pointer()
        source, category, player = (combo.currentData() for combo in
                                    (self.field_source, self.field_category, self.field_player))
        terms = self.field_query.text().casefold().split()
        rows = []
        for row_source, row_category, owner, key, value, path in self.field_rows:
            if ((source and source != row_source) or (category and category != row_category)
                    or (player and player != owner)):
                continue
            stored = FIELD_CAPTIONS.get(key, key)
            caption = self.t(stored)
            group = self.t(SOURCE_CAPTIONS.get(row_source, row_source))
            searchable = f'{row_source} {group} {caption} {stored} {key} {owner} {value} {path}'.casefold()
            if all(term in searchable for term in terms):
                rows.append((group, f'{owner} · {caption}' if owner else caption, value, path))
        rows = visible_fields(rows, column=self.field_sort, descending=self.field_descending)
        initialize_columns = not model.headers
        model.replace((self.t(text) for text in FIELD_HEADERS), rows)
        if initialize_columns:
            for column, width in enumerate((135, 230, 115, 290)):
                self.field_table.setColumnWidth(column, width)
        if selected:
            match = next((index for index, row in enumerate(rows) if row[3] == selected), None)
            if match is not None:
                self.field_table.selectRow(match)
        self.field_count.setText(self.t('Показано {shown} из {total}', shown=len(rows), total=len(self.field_rows)))
        heroes = self.snapshots.get('heroes')
        status = heroes.get('historyStatus') if isinstance(heroes, dict) else None
        status = status if isinstance(status, str) else None
        self.hero_history_hint.setText(self.t(HERO_HISTORY_HINTS.get(status, HERO_HISTORY_HINTS[None])))
        self.field_selection_changed()

    def reset_fields(self):
        with QSignalBlocker(self.field_query):
            self.field_query.clear()
        for combo in (self.field_source, self.field_category, self.field_player):
            with QSignalBlocker(combo):
                select(combo, '')
        self.field_sort = None
        self.field_descending = False
        self.update_field_table()

    def selected_pointer(self):
        indexes = self.field_table.selectionModel().selectedRows()
        return self.field_table.model().rows[indexes[0].row()][3] if indexes else None

    def field_selection_changed(self, *_):
        self.field_link.setEnabled(bool(self.export and self.selected_pointer()))

    def copy_field(self):
        pointer = self.selected_pointer()
        if pointer and self.export is not None:
            self.copy(self.export.data_url(pointer))

    def copy(self, value):
        if not value:
            return False
        copied = copy_text(self, value)
        self.set_status('Скопировано.' if copied else 'Не удалось скопировать в буфер обмена Windows. Выделите ссылку и повторите.')
        return copied

    def copy_csv(self):
        if self.preview[0]:
            self.copy(csv_text(*self.preview))

    def copy_json(self):
        self.copy(self.raw_json())

    def raw_json(self):
        return json.dumps(self.published.data(), ensure_ascii=False, indent=2)

    def choose_csv(self):
        name = self.inputs['csv'].text()
        path, _ = QFileDialog.getSaveFileName(self, self.t('Сохранить CSV…'), name, 'CSV (*.csv)')
        if path:
            self.save_csv(path)

    def choose_json(self):
        path, _ = QFileDialog.getSaveFileName(self, self.t('Сохранить JSON…'), 'Deadlock Stats.json', 'JSON (*.json)')
        if path:
            self.save_file(path, self.raw_json())

    def save_csv(self, path):
        if self.preview[0]:
            self.save_file(path, csv_text(*self.preview))

    def save_file(self, path, document):
        try:
            Path(path).write_bytes(document.encode('utf-8'))
        except OSError as error:
            self.source_error('Не удалось записать файл: {error}', error=error)
            return
        self.set_status('Файл сохранён.')

    def refresh_interfaces(self):
        if self.interface_job is not None or self.lan_job is not None or self.export is not None:
            return
        self.network_refresh.setEnabled(False)
        self.set_lan_message('Проверяем сетевые интерфейсы…')

        def discover():
            try:
                choices, error = lan_interfaces(), ''
            except (OSError, SubprocessError, ValueError, KeyError):
                choices, error = interface_options([]), 'Не удалось прочитать сетевые интерфейсы.'
            self.events.put((None, 'interfaces', (choices, error)))

        self.interface_job = Thread(target=discover, daemon=True)
        self.interface_job.start()

    def receive_interfaces(self, choices, error):
        self.interface_job = None
        self.interface_choices = choices
        self.update_network_choices(restore_saved=not self.interfaces_loaded)
        if not error:
            self.interfaces_loaded = True
        self.network_refresh.setEnabled(self.lan_job is None and self.export is None)
        self.set_lan_message(error or ('Сетевых IPv4-адресов нет. Loopback работает на этом ПК.'
                                      if len(choices) == 1 else
                                      'Выберите интерфейс, доступный со второго ПК, и нажмите «Открыть доступ».'))

    def update_network_choices(self, *, restore_saved=False):
        saved = self.settings.value('export_address', '', type=str)
        current = self.network_selector.currentData()
        preferred = saved if restore_saved and saved else current or saved
        _, address = self.interface_choices[selected_interface(self.interface_choices, preferred)]
        choices = [(ip, f"{self.t('Этот ПК (Loopback)')} · {ip}" if ip == '127.0.0.1/8' else caption)
                   for caption, ip in self.interface_choices]
        options(self.network_selector, choices, address)

    def _current_export_payload(self):
        published = getattr(self, 'published', None)
        return published.data() if published is not None else snapshot_payload(self.snapshots, [])

    def _manual_live_payload(self):
        """Linked blocks read published in-memory snapshots; never query the DB."""
        payload = self._current_export_payload()
        published = getattr(self, 'published', None)
        if published is not None:
            payload['broadcast_tables'] = {
                'players': published.default_players(),
                'profiles': {key: profile_rows(*rows) for key, rows in published.profiles.items()},
            }
        return payload

    def _manual_json_payload(self):
        """Ready block picker includes local history only for explicit static insertion."""
        payload = self._manual_live_payload()
        if self.history_store is not None:
            try:
                players, matches, teams = self.history_store.history_views()
                payload['local_history'] = {'players': players, 'matches': matches, 'teams': teams,
                                            'tournaments': self.history_store.tournament_analytics_data()}
            except (SqliteError, ValueError, OSError):
                # Incoming/statistical blocks remain usable while history is unavailable.
                pass
        return payload

    def publish_manual_json(self, identifier, data):
        # HTTP request threads read one immutable generation of published documents.
        self.manual_documents = MappingProxyType({**self.manual_documents, identifier: bytes(data)})

    def manual_json_link(self, identifier):
        return self.export.manual_url(identifier) if self.export is not None else None

    def rotate_export_token(self):
        if self.lan_job is not None or self.export is not None:
            return
        if QMessageBox.question(self, self.t('Обновить ссылки доступа'),
                                self.t('Все прежние URL перестанут работать. Обновить ссылки и заменить их во внешних программах?'),
                                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
            return
        previous = self.settings.value('export_token', '', type=str)
        self.settings.setValue('export_token', token_urlsafe(24))
        if not self.save_settings():
            self.settings.setValue('export_token', previous)
            return
        self.update_lan_links()
        self.set_lan_message('Ссылки доступа обновлены. Откройте LAN-доступ и скопируйте новые URL.')

    def toggle_export(self):
        if self.lan_job is not None:
            return
        if self.export is not None:
            server, self.export = self.export, None
            server.close()
            self.update_lan_links()
            self.set_lan_message('Сетевой доступ отключён.')
            return
        address = self.network_selector.currentData()
        if not address:
            self.set_lan_message('Выберите сетевой интерфейс и повторите.')
            return
        token = self.settings.value('export_token', '', type=str) or token_urlsafe(24)
        self.settings.setValue('export_address', address)
        self.settings.setValue('export_token', token)
        if not self.save_settings():
            return
        self.set_lan_message('Открываем сетевой доступ…')

        def publish():
            server = None
            try:
                server = start_export(address, token, lambda: self.published.data(),
                                      encoded_snapshot=lambda: self.published.encoded,
                                      players_snapshot=lambda: self.published.default_players(),
                                      profiles_snapshot=lambda: self.published.profiles,
                                      history_profile=lambda key: tournament_table(self.history_store, key),
                                      manual_response=lambda identifier: self.manual_documents.get(identifier),
                                      graphics=self.selected_graphics_document,
                                      datasets=lambda identifier: self.named_datasets.get(identifier),
                                      dataset_document=lambda scope, sections: graphics_document(
                                          self.history_store, scope, sections, self.published),
                                      overlay_history=OverlayHistoryFeed(lambda:self.history_store))
                verify_export(server, server.broadcast_url(VMIX_PLAYERS))
                message = ''
            except (ValueError, OSError) as error:
                if server is not None:
                    server.close()
                server = None
                if isinstance(error, ValueError):
                    message = str(error)
                elif getattr(error, 'winerror', None) == 10048 or error.errno == EADDRINUSE:
                    message = 'Порт DSM 53559 занят. Закройте другую копию Stat Manager и снова откройте доступ.'
                else:
                    message = 'DSM не смог запустить выдачу JSON. Обновите список и выберите другой интерфейс.'
            self.events.put((None, 'lan', (server, message)))

        self.lan_job = Thread(target=publish, daemon=True)
        self.update_lan_links()
        self.lan_job.start()

    def receive_lan(self, server, message):
        self.lan_job = None
        if self.closing and server is not None:
            server.close()
        else:
            self.export = server
            self.set_lan_message(message or 'LAN-доступ открыт.')
            self.update_lan_links()

    def update_lan_links(self):
        server = self.export
        urls = {}
        if server is not None:
            urls = {'raw': server.data_url(), 'players': server.broadcast_url(VMIX_PLAYERS),
                    'json': server.profile_url(self.active_id), 'csv': server.profile_url(self.active_id, 'csv')}
        for key, field in self.lan_links.items():
            field.setText(urls.get(key, ''))
            field.setCursorPosition(0)
            self.lan_copy[key].setEnabled(key in urls)
        self.lan_button.setText(self.t('Закрыть доступ' if server else 'Открыть доступ'))
        self.lan_button.setEnabled(self.lan_job is None)
        self.network_selector.setEnabled(self.lan_job is None and server is None)
        self.network_refresh.setEnabled(self.lan_job is None and self.interface_job is None and server is None)
        self.export_links_update.setEnabled(self.lan_job is None and server is None and
                                            bool(self.settings.value('export_token', '', type=str)))
        self.field_selection_changed()
        self.update_broadcast_links()
        self.update_named_dataset_links()
        self.manual_panel.refresh_network()

    def set_lan_message(self, message):
        self.lan_message = message
        self.lan_notice.setText(self.t(message))
        self.render_dashboard()

    def closeEvent(self, event):
        self.closing = True
        self.broadcast_preview_timer.stop()
        self.cloud_timer.stop()
        self.stop_event.set()
        if self.end_prediction():
            self.update_views()
        if (self.worker is not None and self.worker.is_alive()) or self.lan_job is not None or self.batch_csv_job is not None or self.export_preview_job is not None or self.cloud_job is not None or self.backup_job is not None or self.gold_import_panel.busy:
            self.set_status('Остановка…')
            event.ignore()
            return
        self.timer.stop()
        self.cloud_engine.close()
        self.manual_panel.finish()
        self.save_settings()
        if self.export is not None:
            self.export.close()
            self.export = None
        self.history_panel.result_sync.stop()
        if self.history_store is not None:
            self.history_store.close()
            self.history_store = None
        super().closeEvent(event)


def main():
    app = QApplication.instance() or QApplication(sys.argv[:1])
    app.setApplicationName('Deadlock Stat Manager')
    install_windows_paste(app)
    window = StatManagerWindow()
    release = window.updates.release
    if release.get('licenseKey') and release.get('activationRequired') is not False:
        try:
            access = ActivationAccess(release, JsonSettings(APP_DIR / 'activation.json', strict=True))
            if not access.usable and not access.open_dialog(window):
                window.close()
                return 0
        except (OSError, ValueError) as error:
            QMessageBox.warning(window, window.t('Активация Deadlock Stat Manager'), window.t(str(error)))
            window.close()
            return 0
        window.updates.attach_license(access)
    window.restore_connection()
    window.show()
    return app.exec()


if __name__ == '__main__':
    raise SystemExit(main())
