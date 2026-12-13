"""Desktop entry point for Deadlock and its optional observer module."""

import sys
from sqlite3 import Error as SqliteError
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from tempfile import mkdtemp

from .hud_switch import HudElementSwitch
from PySide6.QtCore import QPointF, QSettings, QSignalBlocker, QSize, QStandardPaths, QTimer, Qt
from PySide6.QtGui import QIcon, QPainter, QTextLayout, QTextOption
from PySide6.QtWidgets import (
    QAbstractSpinBox, QApplication, QBoxLayout, QButtonGroup, QComboBox, QFormLayout, QFrame, QGridLayout, QGroupBox, QHBoxLayout,
    QLabel, QMenu, QMessageBox, QPushButton, QScrollArea, QSizePolicy, QSpinBox, QStackedWidget, QTabWidget, QVBoxLayout, QWidget,
)

from . import steam
from .__main__ import create_panel
from .hud_desktop import DesktopHud
from .hud_help import SetupHelpDialog
from .hud_kda import BroadcastKda
from .hud_match_backup import MatchBackup
from .hud_match_history_ui import MatchHistoryDialog
from .hud_library import HudLibrary
from .hud_sync_panel import HudSyncPanel
from .tournaments import TournamentStore
from .database_directory import DatabaseDirectory, storage_settings, database_directory_controls
from .tournament_panel import TournamentPanel
from .hud_packages import HudPackages
from .i18n_qt import LanguageController, ui_text
from .spectator_camera import SpectatorCameraPanel
from .director_panel import DirectorPanel
from .hud_theme import theme_icon
from .broadcast_theme import desk_palette, desk_stylesheet, desk_nav_icon
from .live_stats_panel import LiveStatsPanel, saved_player_card_fields
from .observer_graphics import analytics_interval
from .observer_fade import observer_fade_ms
from .numeric_input import install_numeric_wheel_filter
from .minimap_local import LocalMinimapOverlay
from .native_hud_config import INGAME_HUD_KEYS, NATIVE_HUD_ELEMENTS, normalize_native_hud_options
from .panorama_health import PanoramaHealthLog
from .panorama_mount import PanoramaConflict
from .panorama_hud_mode import PanoramaTelemetryServer
from .source_tv_panel import SourceTvPanel
from .win32 import set_dpi_awareness


APP_ICON = Path(__file__).with_name('assets') / 'dhm.ico'


class HeaderContextLabel(QLabel):
    """Prefer one line at natural width, but let Qt wrap at narrow widths."""
    def sizeHint(self):
        metrics = self.fontMetrics()
        return QSize(metrics.horizontalAdvance(self.text()) + 6, metrics.height())

    def minimumSizeHint(self):
        return QSize(90, self.fontMetrics().height())

    def _layout(self, width):
        text = QTextLayout(self.text(), self.font())
        options = QTextOption()
        options.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
        text.setTextOption(options)
        text.beginLayout()
        y = 0
        while (line := text.createLine()).isValid():
            line.setLineWidth(max(1, width - 2))
            line.setPosition(QPointF(0, y))
            y += line.height()
        text.endLayout()
        return text, int(y)

    def heightForWidth(self, width):
        return self._layout(width)[1]

    def paintEvent(self, event):
        # QLabel's word wrap clips long tags with no spaces.
        text, height = self._layout(self.width())
        with QPainter(self) as painter:
            painter.setPen(self.palette().windowText().color())
            text.draw(painter, QPointF(0, (self.height() - height) / 2))


class HudManager(QWidget):
    def __init__(self, settings=None, hud_directory=None, *, release=None):
        super().__init__()
        self.settings = settings if settings is not None else QSettings('DeadlockHUDManager', 'DeadlockHUDManager')
        self.observer_panel = None
        self._restore_after_capture = False
        self._health_log = None
        self._native_stats_active = False
        self._manual_source_snapshot = None
        self._closing = False
        self._json_only = False
        self._telemetry = None
        self._match_backup = None
        self._broadcast_kda = BroadcastKda(self)
        self._desktop_hud = None
        self._local_minimap = None
        self._studio = None
        self._help_dialog = None
        self._sync_role = 'standalone'
        self._local_series = None
        data_home = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.GenericDataLocation)
        self.hud_packages = HudPackages(hud_directory if hud_directory is not None else
                                        Path(data_home) / 'DeadlockHUDManager' / 'HUDs')
        self._health_timer = QTimer(self, timerType=Qt.TimerType.PreciseTimer)
        self._health_timer.timeout.connect(self._tick_panorama_log)
        if release:
            current = release[0]['version']
        else:
            try:
                current = version('deadlock-observer-assist')
            except PackageNotFoundError:
                current = ''
        current = current + ' Gold' if current in ('0.4.21', '0.4.22', '0.4.23', '0.4.24', '0.4.25', '0.4.26', '0.4.27', '0.4.28', '0.4.29', '0.4.30', '0.4.31', '0.4.32', '0.4.33', '0.4.34', '0.4.35', '0.4.36', '0.4.37', '0.4.38', '0.4.39', '0.4.40', '0.4.41', '0.4.42', '0.4.43', '0.4.44', '0.4.45', '0.4.46', '0.4.47') else current
        self.setWindowTitle(f'Deadlock HUD Manager {current}'.rstrip())
        self.setMinimumSize(600, 370)
        self.setObjectName('manager')

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 14)
        layout.setSpacing(12)
        layout.addWidget(self._build_header(current, release))
        self._set_theme('light' if self.settings.value('windowTheme') == 'light' else 'dark')

        self._workspace = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self._workspace.setSpacing(14)
        layout.addLayout(self._workspace, 1)
        self._rail = QWidget()
        self._rail.setObjectName('rail')
        self._navigation = QGridLayout(self._rail)
        self._nav_buttons = []
        self._navigation.setContentsMargins(6, 6, 6, 6)
        self._navigation.setSpacing(4)
        self._navigation.setAlignment(Qt.AlignmentFlag.AlignTop)
        self._workspace.addWidget(self._rail)
        self.sections = QStackedWidget()
        self._workspace.addWidget(self.sections, 1)
        self._sections = QButtonGroup(self)
        self._sections.idClicked.connect(self.sections.setCurrentIndex)

        launch_group = QGroupBox('Запуск игры')
        launch_layout = QVBoxLayout(launch_group)
        self.selective_hud = HudElementSwitch('Оставлять только миникарту при запуске')
        self.selective_hud.setChecked(self.settings.value('selectiveHud', False, type=bool))
        self.selective_hud.toggled.connect(self._save_hud_mode)
        launch_layout.addWidget(self.selective_hud)
        hint = QLabel('Фильтр Panorama применяется после появления миникарты в режиме наблюдателя.')
        hint.setObjectName('subtle')
        hint.setWordWrap(True)
        launch_layout.addWidget(hint)

        # Retain the internal backup and legacy series state without a second
        # set of operator controls. The match ID is moved to Данные матча.
        match_group = QGroupBox('Текущий матч', self)
        self._legacy_match_panel = match_group
        match_group.hide()
        match_layout = QVBoxLayout(match_group)
        self.current_match_id = QLabel('ID матча —')
        self.current_match_id.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.current_match_id.setObjectName('operatorMatchId')
        self._observed_match_id=None
        id_row=QHBoxLayout()
        id_row.addWidget(self.current_match_id,1)
        self.copy_match_id=QPushButton('Копировать ID')
        self.copy_match_id.setEnabled(False)
        self.copy_match_id.clicked.connect(self._copy_active_match_id)
        id_row.addWidget(self.copy_match_id)
        match_layout.addLayout(id_row)

        history_button = QPushButton('Резервная история матчей…')
        history_button.clicked.connect(self._open_match_history)
        match_layout.addWidget(history_button)
        self.intermediate_match_button = QPushButton('Отправить промежуточный результат в Stat Manager')
        self.intermediate_match_button.setToolTip(self.intermediate_match_button.text())
        self.intermediate_match_button.setText('Снимок матча для Stat Manager')
        self.intermediate_match_button.clicked.connect(self._send_intermediate_match)
        match_layout.addWidget(self.intermediate_match_button)
        self.intermediate_match_status = QLabel()
        self.intermediate_match_status.setWordWrap(True)
        self.intermediate_match_status.setTextFormat(Qt.TextFormat.PlainText)
        self.intermediate_match_status.hide()
        match_layout.addWidget(self.intermediate_match_status)
        self.final_match_export_button = QPushButton('Экспорт финала матча для Stat Manager…')
        self.final_match_export_button.setObjectName('primary')
        self.final_match_export_button.clicked.connect(self._open_final_match_export)
        match_layout.addWidget(self.final_match_export_button)
        self.match_backup_status = QLabel()
        self.match_backup_status.setTextFormat(Qt.TextFormat.PlainText)
        self.match_backup_status.setWordWrap(True)
        self.match_backup_status.hide()
        match_layout.addWidget(self.match_backup_status)

        series = QGroupBox('Серия матчей', match_group)
        series_layout = QVBoxLayout(series)
        controls = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self.series_controls=controls
        self.series_best_of = QComboBox()
        self.series_best_of.setProperty("numericSetting", True)
        for games in range(1, 10):
            self.series_best_of.addItem(f'BO{games}', games)
        self.series_best_of.setCurrentIndex(self.series_best_of.findData(
            self.settings.value('seriesBestOf', 1, type=int)))
        self.series_left_wins = QSpinBox()
        self.series_right_wins = QSpinBox()
        for control, caption, key in (
            (self.series_best_of, 'Формат', None),
            (self.series_left_wins, 'Победы слева', 'seriesLeftWins'),
            (self.series_right_wins, 'Победы справа', 'seriesRightWins'),
        ):
            field = QVBoxLayout()
            label = QLabel(caption)
            label.setBuddy(control)
            field.addWidget(label)
            if key:
                stepper = QWidget()
                steps = QHBoxLayout(stepper)
                steps.setContentsMargins(0, 0, 0, 0)
                steps.setSpacing(3)
                control.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
                for symbol, name, callback, description in (
                    ('−', 'seriesMinus', control.stepDown, 'Уменьшить'),
                    ('+', 'seriesPlus', control.stepUp, 'Увеличить'),
                ):
                    button = QPushButton(symbol)
                    button.setObjectName(name)
                    button.setAccessibleName(description + ' · ' + caption)
                    button.setFixedWidth(32)
                    button.clicked.connect(callback)
                    if name == 'seriesPlus':
                        steps.addWidget(control, 1)
                    steps.addWidget(button)
                field.addWidget(stepper)
            else:
                field.addWidget(control)
            controls.addLayout(field)
            if key:
                control.setValue(self.settings.value(key, 0, type=int))
                control.valueChanged.connect(self._change_series)
        series_layout.addLayout(controls)
        series.hide()
        self.legacy_series_controls=series
        self.series_best_of.currentIndexChanged.connect(self._change_series)
        self._change_series()

        self.hud_library = HudLibrary(self.hud_packages, self.settings, self._start_overlay_server)
        self.hud_library.desktop_overlay.toggled.connect(self._toggle_desktop_hud)
        self.hud_library.desktop_monitor_changed.connect(self._change_desktop_monitor)
        self.hud_library.studio_requested.connect(self._open_studio)
        self.hud_library.visibility_saved.connect(self._configuration_saved)
        self.hud_library.text_preview_changed.connect(self._publish_hud_settings)
        if hud_directory is not None:
            database_path = Path(hud_directory).parent / 'tournaments.sqlite3'
        elif settings is not None and settings.format() == QSettings.Format.IniFormat:
            database_path = Path(settings.fileName()).with_suffix('.tournaments.sqlite3')
        else:
            database_path = Path(data_home) / 'DeadlockHUDManager' / 'tournaments.sqlite3'
        local_settings = hud_directory is not None or (settings is not None and settings.format() == QSettings.Format.IniFormat)
        self.database_storage = DatabaseDirectory(self.settings if local_settings else storage_settings('DHM'),
            database_path.parent, databases=(database_path.name,'history.sqlite3'),
            folders=(database_path.with_suffix('.recovery').name,'history-backups'))
        self.database_directory = self.database_storage.prepare()
        database_path = self.database_directory / database_path.name
        self.database_directory_panel=database_directory_controls(self,self.database_storage,lambda value:ui_text(self,value))
        self.database_directory_panel.hide()
        self._match_backup_path = database_path.with_name('history.sqlite3')
        self._backup_timer = QTimer(self, interval=1000)
        self._backup_timer.timeout.connect(self._refresh_backup_status)
        self._backup_timer.start()
        self.tournament_store = TournamentStore(database_path)
        self.tournaments = TournamentPanel(self.tournament_store, self.settings,
                                           lambda: self._telemetry.tournament_match() if self._telemetry else None,
                                           recover_match=self._recover_match, recover_final=self._recover_final)
        self._series_pair = self._selected_series_pair()
        self.tournaments.changed.connect(self._tournament_changed)
        self.tournaments.dsm_history_changed.connect(self._dsm_history_changed)
        self.hud_sync = HudSyncPanel(self.settings, self._shared_hud_state, self._apply_shared_hud_state,
                                     result_service=self.tournaments.result_service)
        self.hud_sync.role_changed.connect(self._sync_role_changed)
        statistics = self._statistics_panel()
        match_layout.removeItem(id_row)
        self._source_layout.insertLayout(0, id_row)
        launch_group.setTitle('Запуск игры')
        # Compose the three operator workspaces from the existing controls.
        hud_workspace = QWidget()
        hud_layout = QVBoxLayout(hud_workspace)
        hud_layout.setContentsMargins(0, 0, 0, 0)
        self.minimap_appearance = self._minimap_appearance_controls()
        hud_layout.addWidget(self.hud_library)
        data_workspace = QWidget()
        data_layout = QVBoxLayout(data_workspace)
        data_layout.setContentsMargins(0, 0, 0, 0)
        data_layout.addWidget(statistics)
        self.tournaments.dsm_panel.hide()

        modules = QGroupBox('Модули')
        modules_layout = QVBoxLayout(modules)
        # The primary Observer Assist is the native telemetry director.
        # Keep the old screenshot experiment optional and unmistakably separate.
        self.director=DirectorPanel(self.settings,self.hud_sync)
        self.director.enabled.toggled.connect(self._enable_director_panorama)
        modules_layout.addWidget(self.director)
        advanced_toggle=QPushButton('Дополнительные настройки наблюдателя…')
        advanced_toggle.setCheckable(True)
        modules_layout.addWidget(advanced_toggle)
        observer_advanced=QWidget()
        observer_advanced_layout=QVBoxLayout(observer_advanced)
        observer_advanced_layout.setContentsMargins(0,0,0,0)
        advanced_toggle.toggled.connect(observer_advanced.setVisible)
        observer_advanced.hide()
        modules_layout.addWidget(observer_advanced)
        self.observer_enabled = HudElementSwitch('Распознавание миникарты по изображению (старый эксперимент)')
        self.observer_enabled.toggled.connect(self._toggle_observer)
        legacy_hint=QLabel('Не требуется для авторежиссёра. Только дополнительная диагностика изображения.')
        legacy_hint.setWordWrap(True)
        self.minimap_numbers = QComboBox()
        for text, mode in [('Выкл.', 'off'), ('Поверх портретов', 'overlay'), ('Вместо портретов', 'replace')]:
            self.minimap_numbers.addItem(text, mode)
        mode_index = self.minimap_numbers.findData(self.settings.value('minimapNumbers', 'off'))
        self.minimap_numbers.setCurrentIndex(max(0, mode_index))
        self.minimap_numbers.currentIndexChanged.connect(self._save_minimap_numbers)
        numbers_label = QLabel('Клавиши игроков на миникарте')
        numbers_label.setBuddy(self.minimap_numbers)
        observer_advanced_layout.addWidget(numbers_label)
        observer_advanced_layout.addWidget(self.minimap_numbers)
        self.minimap_for_observer = HudElementSwitch('Показывать локальные метки наблюдателю')
        self.minimap_for_observer.setChecked(self.settings.value('minimapForObserver', True, type=bool))
        self.minimap_for_observer.setEnabled(self.minimap_numbers.currentData() != 'off')
        self.minimap_for_observer.toggled.connect(self._save_minimap_observer)
        observer_advanced_layout.addWidget(self.minimap_for_observer)
        self.minimap_in_broadcast = HudElementSwitch('Показывать метки в трансляции')
        self.minimap_in_broadcast.setChecked(self.settings.value('minimapInBroadcast', True, type=bool))
        self.minimap_in_broadcast.setEnabled(self.minimap_numbers.currentData() != 'off')
        self.minimap_in_broadcast.toggled.connect(self._save_minimap_broadcast)
        observer_advanced_layout.addWidget(self.minimap_in_broadcast)
        self.minimap_numbers_hint = QLabel(
            'Локальные метки можно включать и выключать во время матча. '
            'Чтобы изменить видимость меток в трансляции, перезапустите Deadlock через менеджер. '
            'Чтобы отключить метки, которые рисует игра, выберите «Выкл.» перед перезапуском. '
            'В начале матча выберите каждого игрока один раз.'
        )
        self.minimap_numbers_hint.setObjectName('subtle')
        self.minimap_numbers_hint.setWordWrap(True)
        self.minimap_numbers_hint.setVisible(self.minimap_numbers.currentData() != 'off')
        observer_advanced_layout.addWidget(self.minimap_numbers_hint)
        self.minimap_status = QLabel()
        self.minimap_status.setTextFormat(Qt.TextFormat.PlainText)
        self.minimap_status.setWordWrap(True)
        self.minimap_status.hide()
        observer_advanced_layout.addWidget(self.minimap_status)
        observer_advanced_layout.addWidget(self._native_hud_controls())
        self.spectator_camera = SpectatorCameraPanel(self.settings)
        observer_advanced_layout.addWidget(self.spectator_camera)
        observer_advanced_layout.addWidget(self.observer_enabled)
        observer_advanced_layout.addWidget(legacy_hint)
        from .broadcast_desk import BroadcastDesk
        self.desk = BroadcastDesk(self)
        self._hud_section = self._add_section('HUD', hud_workspace)
        self._teams_section = self._add_section('Команды', self.desk.teams, stretch=True)
        self._players_section = self._add_section('Игроки', self.desk.players, stretch=True)
        calendar = QTabWidget()
        calendar.setObjectName('workspaceTabs')
        calendar.addTab(self.desk.matches, 'Календарь')
        active_match=QScrollArea()
        active_match.setWidgetResizable(True)
        active_match.setWidget(self.tournaments)
        calendar.addTab(active_match, 'В эфире')
        self.calendar_tabs=calendar
        self.tournaments.use_catalog_mode()
        self._matches_section = self._add_section('Матчи', calendar, stretch=True)
        self._tournaments_section = self._add_section('Турниры', self.desk.tournaments, stretch=True)
        self._statistics_section = self._add_section('Данные', data_workspace)
        self._sync_section = self._add_section('Синхронизация LAN', self.hud_sync)
        self._observer_section = self._add_section('Наблюдатель', modules)
        settings_page = QWidget()
        settings_layout = QVBoxLayout(settings_page)
        settings_layout.setContentsMargins(0, 0, 0, 0)
        group = QGroupBox('Подключения и устройства')
        preferences = QFormLayout(group)
        for label, description, index in (
            ('Синхронизация LAN', 'Main / Slave, связь с другими HUD Manager', self._sync_section),
            ('Наблюдатель', 'Авторежиссёр, камера и штатные элементы Deadlock', self._observer_section),
        ):
            button = QPushButton('Открыть')
            button.clicked.connect(lambda checked=False, i=index: self._open_section(i))
            heading = QLabel(label + '\n' + description)
            heading.setWordWrap(True)
            preferences.addRow(heading, button)
        settings_layout.addWidget(group)
        game = QGroupBox('Настройки игры и вывода')
        form = QFormLayout(game)
        for label, description, index in (
            ('Данные', 'Panorama, SourceTV, локальные JSON-ссылки', self._statistics_section),
            ('HUD', 'Монитор, оформление, импорт и видимость', self._hud_section),
        ):
            button=QPushButton('Открыть')
            button.clicked.connect(lambda checked=False, i=index:self._open_section(i))
            heading=QLabel(label+'\n'+description);heading.setWordWrap(True)
            form.addRow(heading,button)
        settings_layout.addWidget(game)
        self.live_stats.graphics_panel.setTitle('Горячие клавиши и графика для эфира')
        settings_layout.addWidget(self.live_stats.graphics_panel)
        # Keep the launch configuration model for per-HUD profile loading,
        # but expose its controls only through the element settings dialog.
        self.minimap_appearance.setParent(self)
        self.minimap_appearance.hide()
        self._launch_options_model = launch_group
        launch_group.setParent(self)
        launch_group.hide()
        self.hud_library.nickname_scale_action = self._edit_hud_nickname_scale
        self._settings_section = self._add_section('Настройки', settings_page)
        self._advanced_button = self._sections.button(self._settings_section)
        self._sections.button(self._sync_section).hide()
        self._sections.button(self._observer_section).hide()
        self._primary_sections = (self._hud_section, self._teams_section, self._players_section,
                                  self._matches_section, self._tournaments_section, self._statistics_section,
                                  self._settings_section)
        self._quick_button = QPushButton('Быстрый старт')
        self._quick_button.setObjectName('quickAction')
        self._quick_button.clicked.connect(self.desk.open_quick)
        self._update_nav_icons(self.settings.value('windowTheme','dark',type=str))
        self.sections.currentChanged.connect(self._refresh_section)

        self.status = QLabel()
        self.status.setObjectName('subtle')
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.status.hide()
        available = self.screen().availableGeometry()
        self.resize(min(1180, max(600, available.width() - 48)),
                    min(760, max(370, available.height() - 64)))
        self._arrange_workspace(self.width())
        self.panorama_enabled.setChecked(self.settings.value('panoramaEnabled', True, type=bool))
        if not self.panorama_enabled.isChecked():
            self._start_panorama_log()
        from .panorama_external import ExternalProfile
        self._external_profile = ExternalProfile() if sys.platform == 'win32' else None
        self._external_timer = QTimer(self, interval=5000)
        self._external_timer.timeout.connect(self._prepare_external_profile)
        if self._external_profile:
            self._external_timer.start()
        self.hud_library.active_changed.connect(self._load_hud_native_controls)
        for widget in (self.minimap_background,self.custom_minimap_backdrop,self.minimap_numbers,
                       self.minimap_colors,self.minimap_in_broadcast,self.minimap_for_observer,self.selective_hud):
            signal=widget.currentIndexChanged if isinstance(widget,QComboBox) else widget.toggled
            signal.connect(self._save_hud_native_controls)
        self._load_hud_native_controls(self.hud_library.selector.currentData())
        self._set_work_mode(self.settings.value('hudWorkMode') == 'json')
        self.language = LanguageController(self, self.settings)
        self._header_actions.insertWidget(1, self.language.selector)
        self.language.languageChanged.connect(self._set_language)
        self._set_language(self.language.language)

    def _set_language(self, language):
        self._refresh_tournament_header()
        self._set_observed_match_id(self._observed_match_id)
        self._arrange_workspace(self.width())
        if self._telemetry:
            self._telemetry.set_language(language)
        if self._help_dialog is not None:
            self._help_dialog.set_language(language)
        if hasattr(self,'desk'):
            self.desk.refresh()

    def _build_header(self, current, release):
        header = QWidget()
        header.setObjectName('header')
        layout = QVBoxLayout(header)
        layout.setContentsMargins(12, 8, 12, 8)
        layout.setSpacing(6)
        self._header_layout = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        layout.addLayout(self._header_layout)
        left = self._header_identity = QHBoxLayout()
        self.hud_mode = QPushButton('HUD и JSON')
        self.json_mode = QPushButton('Только JSON')
        left.addWidget(self._header_switch('modeSwitch', 'modeChoice', 'Режим работы HUD Manager',
                                           (self.hud_mode, self.json_mode)))
        self.hud_mode.clicked.connect(lambda: self._set_work_mode(False))
        self.json_mode.clicked.connect(lambda: self._set_work_mode(True))
        logo = QLabel()
        logo.setPixmap(QIcon(str(APP_ICON)).pixmap(QSize(30, 30)))
        left.addWidget(logo)
        title = QLabel('Deadlock HUD Manager')
        title.setObjectName('appName')
        left.addWidget(title)
        if current:
            release_version = QLabel(current)
            release_version.setObjectName('appVersion')
            left.addWidget(release_version)
        left.addStretch()
        self._header_layout.addLayout(left, 1)

        right = QHBoxLayout()
        self._header_actions = right
        right.addStretch()
        self.light_theme = QPushButton()
        self.dark_theme = QPushButton()
        for button, theme, label in ((self.light_theme, 'light', 'Светлая тема'),
                                     (self.dark_theme, 'dark', 'Тёмная тема')):
            button.setAccessibleName(label)
            button.setToolTip(label)
            button.setIconSize(QSize(18, 18))
            button.setFixedSize(32, 29)
            button.clicked.connect(lambda _checked=False, value=theme: self._set_theme(value))
        right.addWidget(self._header_switch('themeSwitch', 'themeChoice', 'Выбор темы',
                                            (self.light_theme, self.dark_theme)))
        self.help_button = QPushButton('Помощь')
        self.help_button.setAccessibleName('Помощь по первому запуску HUD Manager')
        self.help_button.setToolTip('Инструкция по настройке на новом ПК')
        self.help_button.clicked.connect(self._open_help)
        right.addWidget(self.help_button)
        if release:
            from .release_ui import ReleaseControls

            config, expiry, activation = release
            right.addWidget(ReleaseControls(config, expiry, self, activation))
        self.launch_button = QPushButton('Запустить Deadlock')
        self.launch_button.setObjectName('primary')
        self.launch_button.clicked.connect(self._launch)
        right.addWidget(self.launch_button)
        self._header_layout.addLayout(right)

        # Match context gets its own line. Long names wrap independently
        # without taking width from the mode buttons or the launch controls.
        context = QHBoxLayout()
        context.setSpacing(22)
        layout.addLayout(context)
        self.header_match_id = QLabel('ID матча —')
        self.header_tournament = HeaderContextLabel()
        self.header_matchup = HeaderContextLabel()
        for label in (self.header_match_id, self.header_tournament, self.header_matchup):
            label.setObjectName('headerMatchId')
            label.setTextFormat(Qt.TextFormat.PlainText)
            if label is self.header_match_id:
                label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            label.setProperty('i18nUserData', True)
            if label is not self.header_match_id:
                label.setWordWrap(True)
                label.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)
            context.addWidget(label)
        context.addStretch()
        return header

    def _open_help(self):
        if self._help_dialog is None:
            self._help_dialog = SetupHelpDialog(self)
        self._help_dialog.set_language(self.language.language)
        self._help_dialog.show()
        self._help_dialog.raise_()
        self._help_dialog.activateWindow()

    def _header_switch(self, name, choice, label, buttons):
        control = QWidget()
        control.setObjectName(name)
        control.setAccessibleName(label)
        layout = QHBoxLayout(control)
        layout.setContentsMargins(3, 3, 3, 3)
        layout.setSpacing(2)
        group = QButtonGroup(control)
        for button in buttons:
            button.setObjectName(choice)
            button.setCheckable(True)
            group.addButton(button)
            layout.addWidget(button)
        return control

    def _set_theme(self, theme):
        (self.light_theme if theme == 'light' else self.dark_theme).setChecked(True)
        self.setPalette(desk_palette(theme, QApplication.palette()))
        self.setStyleSheet(desk_stylesheet(theme))
        self.light_theme.setIcon(theme_icon(theme, 'light'))
        self.dark_theme.setIcon(theme_icon(theme, 'dark'))
        self.settings.setValue('windowTheme', theme)
        if hasattr(self,'_quick_button'):self._update_nav_icons(theme)

    def _update_nav_icons(self,theme):
        theme=theme if theme in ('light','dark') else 'dark'
        buttons=[self._quick_button,*(self._sections.button(i) for i in self._primary_sections)]
        for button,key in zip(buttons,('quick','hud','teams','players','calendar','tournament','data','graphics','settings')):
            button.setIcon(desk_nav_icon(theme,key))
            button.setIconSize(QSize(20,20))

    def _refresh_section(self,index):
        if index==self._teams_section:self.desk.teams.refresh()
        elif index==self._players_section:self.desk.players.refresh()
        elif index==self._tournaments_section:self.desk.tournaments.refresh()
        elif index==self._matches_section:self.desk.matches.refresh()

    def _set_work_mode(self, json_only):
        self._json_only = json_only
        self.panorama_enabled.setChecked(True)
        self.live_stats.set_graphics_available(not json_only)
        self._refresh_local_minimap()
        (self.json_mode if json_only else self.hud_mode).setChecked(True)
        self.settings.setValue('hudWorkMode', 'json' if json_only else 'hud')
        index = self._statistics_section if json_only else self._hud_section
        self._sections.button(index).setChecked(True)
        self.sections.setCurrentIndex(index)

        overlay = self.hud_library.desktop_overlay
        overlay.setEnabled(not json_only)
        self.hud_library.desktop_monitor.setEnabled(not json_only)
        if json_only:
            with QSignalBlocker(overlay):
                overlay.setChecked(False)
            self._close_desktop_hud()
        else:
            overlay.setChecked(self.settings.value('desktopHudEnabled', False, type=bool))
        self._prepare_external_profile()

    def _statistics_panel(self):
        sources = QGroupBox('Данные матча')
        source_layout = QVBoxLayout(sources)
        self._source_layout = source_layout
        self.panorama_enabled = HudElementSwitch('Читать данные из Deadlock (Panorama)')
        self.panorama_enabled.toggled.connect(self._toggle_panorama_health)
        source_layout.addWidget(self.panorama_enabled)
        self.panorama_status = QLabel()
        self.panorama_status.setTextFormat(Qt.TextFormat.PlainText)
        self.panorama_status.setWordWrap(True)
        self.panorama_status.hide()
        source_layout.addWidget(self.panorama_status)
        self.source_tv = SourceTvPanel(self)
        self.source_tv.connection_requested.connect(self.source_tv.setVisible)
        self.source_tv.telemetry_changed.connect(self._source_tv_updated)
        source_label = QLabel('Трансляция SourceTV')
        source_label.setBuddy(self.source_tv.url)
        source_layout.addWidget(source_label)
        source_layout.addWidget(self.source_tv.connection)
        self.source_tv.hide()
        source_layout.addWidget(self.source_tv)

        self.live_stats = LiveStatsPanel(self.settings, self._start_overlay_server, owner=self,
                                        monitor=lambda: self.hud_library.desktop_monitor.currentData() or "")
        self.hud_library.desktop_monitor_changed.connect(self.live_stats.graphics.update_monitor)
        statistics = QWidget()
        self._statistics = QBoxLayout(QBoxLayout.Direction.LeftToRight, statistics)
        self._statistics.setContentsMargins(0, 0, 0, 0)
        self._statistics.setSpacing(14)
        self._statistics.addWidget(sources, 2, Qt.AlignmentFlag.AlignTop)
        self._statistics.addWidget(self.live_stats, 3, Qt.AlignmentFlag.AlignTop)
        return statistics

    def _ensure_match_backup(self):
        if self._match_backup is None:
            self._match_backup = MatchBackup(self._match_backup_path)
        return self._match_backup

    def _recover_final(self, match_id):
        record = self._match_backup.game_final_record(match_id) if self._match_backup else None
        return record['records'][0]['snapshot'] if record else None

    def _recover_match(self, match_id=None):
        backup = self._ensure_match_backup()
        backup.flush()
        if match_id is None:
            # The game-confirmed final archive can survive normalized-history
            # or roster failures. Choose the latest durable observation.
            candidates = [*backup.matches(), *backup.game_final_index()]
            latest = max(candidates, key=lambda m: m.get('last_observed') or 0, default=None)
            match_id = latest['match_id'] if latest else None
        final = backup.game_final_record(match_id) if match_id else None
        if final:
            return final['records'][0]['snapshot']
        record = backup.match(match_id) if match_id else None
        return record.get('snapshot') if record else None

    def _backup_failed(self, error):
        text = ui_text(self, 'Не удалось сохранить резервную историю: {error}', error=str(error))
        if text != self.match_backup_status.text():
            self.match_backup_status.setText(text)
        self.match_backup_status.show()

    def _refresh_backup_status(self):
        if self._match_backup is not None and self._match_backup.error:
            self._backup_failed(self._match_backup.error)

    def _open_section(self, index):
        button = self._sections.button(index if index not in (self._sync_section,self._observer_section) else self._settings_section)
        button.setChecked(True)
        self.sections.setCurrentIndex(index)

    def _copy_active_match_id(self):
        if self._observed_match_id:
            QApplication.clipboard().setText(self._observed_match_id)

    def _open_match_history(self):
        self._show_match_archive(final_only=False)

    def _send_intermediate_match(self):
        try:
            if self._telemetry is None:
                raise ValueError('Нет данных текущего незавершённого матча.')
            sent = self._telemetry.queue_intermediate_match()
        except (OSError, SqliteError, ValueError) as error:
            message = ui_text(self, 'Не удалось сохранить промежуточный результат: {error}', error=str(error))
        else:
            message = ui_text(self,
                'Снимок сохранён. Stat Manager получит его при подключении по LAN.' if sent else
                'Этот снимок уже сохранён для Stat Manager.')
        self.intermediate_match_status.setText(message)
        self.intermediate_match_status.show()

    def _open_final_match_export(self):
        self._show_match_archive(final_only=True)

    def _show_match_archive(self, *, final_only):
        try:
            backup = self._ensure_match_backup()
        except (OSError, SqliteError, ValueError) as error:
            self._backup_failed(error)
            return
        def current_match_id():
            current = self._telemetry.tournament_match() if self._telemetry else None
            return current.get('matchId') if current and not current.get('matchEnded') and not current.get('final') else None
        dialog = MatchHistoryDialog(backup, self, final_only=final_only, current_match=current_match_id)
        dialog.cleared.connect(self._tournament_changed)
        dialog.exec()
        dialog.deleteLater()

    def _start_overlay_server(self):
        if self._telemetry is None:
            try:
                backup = self._ensure_match_backup()
            except (OSError, SqliteError, ValueError) as error:
                self._backup_failed(error)
                backup = None
            self._telemetry = PanoramaTelemetryServer(packages=self.hud_packages, match_backup=backup,
                                                    tournament_provider=lambda: [self.tournament_store.get(tid) for tid, _ in self.tournament_store.list()])
            self._telemetry.explicit_team_names = self.hud_library.explicit_team_names
            self._telemetry.set_language(self.settings.value('language', 'ru', type=str))
            self._telemetry.set_native_minimap_colors(self.hud_library.native_options()['nativeMinimapColors'] != 'hud')
            self._telemetry.set_player_aliases(self.hud_library.player_aliases)
            self._telemetry.set_player_card_fields(saved_player_card_fields(self.settings))
            self._telemetry.set_tournament_analytics_interval(analytics_interval(self.settings))
            self._telemetry.set_observer_fade_ms(observer_fade_ms(self.settings))
            self._telemetry.set_series(*self._series)
            self._sync_directory_names()
            self._telemetry.set_tournament_history(self.tournaments.history)
            self._telemetry.set_dsm_overlay_history(self.tournaments.dsm_history)
            if not self.settings.contains('heroHistoryEnabled'):
                self._telemetry.set_hero_history_enabled(True)
            # The game feed already exists; warm the observer graphics only
            # when the operator enabled their global shortcuts.
            if (hasattr(self, 'live_stats') and self.live_stats.graphics.event_filter is not None):
                try:
                    self.live_stats.graphics.prepare(self._telemetry)
                except (OSError, RuntimeError, ValueError) as error:
                    self.live_stats._status(f'Графика недоступна. {error}')
        return self._telemetry

    def _change_series(self):
        if self._sync_role == 'slave':
            return
        best_of = self.series_best_of.currentData() or 1
        maximum = best_of // 2 + 1
        left = min(self.series_left_wins.value(), maximum)
        right = min(self.series_right_wins.value(), maximum, best_of - left)
        with QSignalBlocker(self.series_left_wins), QSignalBlocker(self.series_right_wins):
            self.series_left_wins.setMaximum(min(maximum, best_of - right))
            self.series_right_wins.setMaximum(min(maximum, best_of - left))
            self.series_left_wins.setValue(left)
            self.series_right_wins.setValue(right)
        self._series = best_of, left, right
        for key, value in zip(('seriesBestOf', 'seriesLeftWins', 'seriesRightWins'), self._series):
            self.settings.setValue(key, value)
        if self._telemetry:
            self._telemetry.set_series(*self._series)

    def _dsm_history_changed(self, data):
        if self._telemetry:
            self._telemetry.set_dsm_overlay_history(data)

    def _selected_series_pair(self):
        data=self.tournaments.history.data
        left,right=self.tournaments.history.left,self.tournaments.history.right
        return (data['id'],left,right) if data and left and right and left!=right else None

    def _refresh_tournament_header(self):
        history = self.tournaments.history
        left, right = history.team_name(2), history.team_name(3)
        pair = f'{left} — {right}' if left and right and self._selected_series_pair() else '—'
        for label, text in (
            (self.header_tournament, ui_text(self, 'Турнир: {name}', name=history.name or '—')),
            (self.header_matchup, ui_text(self, 'Матч: {name}', name=pair)),
        ):
            label.setText(text)
            label.setToolTip(text)

    def _sync_directory_names(self):
        if self._telemetry and hasattr(self, 'desk'):
            players = () if self._sync_role == 'slave' else self.desk.directory.players()
            self._telemetry.set_directory_names(players)

    def _tournament_changed(self):
        self._refresh_tournament_header()
        if self._sync_role!='slave':
            pair=self._selected_series_pair()
            if pair is not None:
                prior=self._series_pair
                if prior is not None and prior!=pair:
                    best,left,right=self._series
                    if pair==(prior[0],prior[2],prior[1]):
                        self._show_synced_series((best,right,left))
                    else:
                        self._show_synced_series((best,0,0))
                    self._change_series()
                self._series_pair=pair
        if hasattr(self,'desk'):self.desk.process_match()
        if self._telemetry:
            self._sync_directory_names()
            self._telemetry.set_tournament_history(self.tournaments.history)

    def _shared_hud_state(self):
        return {**self.tournaments.shared_state(), 'series': list(self._series)}

    def _show_synced_series(self, series):
        best, left, right = series
        with QSignalBlocker(self.series_best_of), QSignalBlocker(self.series_left_wins), QSignalBlocker(self.series_right_wins):
            self.series_best_of.setCurrentIndex(self.series_best_of.findData(best))
            maximum = best // 2 + 1
            self.series_left_wins.setMaximum(min(maximum, best - right))
            self.series_right_wins.setMaximum(min(maximum, best - left))
            self.series_left_wins.setValue(left)
            self.series_right_wins.setValue(right)
        self._series = tuple(series)
        if self._telemetry:
            self._telemetry.set_series(*self._series)

    def _sync_role_changed(self, role):
        previous, self._sync_role = self._sync_role, role
        slave = role == 'slave'
        if slave and previous != 'slave':
            self._local_series = self._series
        self.tournaments.set_slave(slave)
        if hasattr(self,'desk'):
            self._quick_button.setEnabled(not slave)
            self.desk.refresh()
        for control in (self.series_best_of, self.series_left_wins.parentWidget(), self.series_right_wins.parentWidget()):
            control.setEnabled(not slave)
        if previous == 'slave' and not slave and self._local_series is not None:
            self._show_synced_series(self._local_series)
            self._local_series = None

    def _apply_shared_hud_state(self, state):
        if self._sync_role != 'slave':
            return
        series = state.get('series')
        if not isinstance(series, list) or len(series) != 3 or any(type(n) is not int for n in series):
            raise ValueError('Некорректный счёт серии Main.')
        best, left, right = series
        if not 1 <= best <= 9 or not 0 <= left <= best // 2 + 1 or not 0 <= right <= best // 2 + 1 or left + right > best:
            raise ValueError('Некорректный счёт серии Main.')
        self.tournaments.apply_shared(state)
        self._show_synced_series(series)

    def _edit_hud_nickname_scale(self, parent=None):
        from PySide6.QtWidgets import QDialog,QDialogButtonBox
        from .tournaments import DEFAULT_NICKNAME_SCALE, MIN_NICKNAME_SCALE, MAX_NICKNAME_SCALE
        if self.tournaments._slave:return
        tid=self.tournaments.tournament.currentData()
        tournament=self.tournament_store.get(tid)
        if not tournament:
            QMessageBox.information(parent or self,'Размер ника игрока','Сначала выберите активный турнир.');return
        dlg=QDialog(parent or self);dlg.setWindowTitle('Размер ника игрока');form=QFormLayout(dlg)
        players=QComboBox()
        for team in tournament['teams']:
            if team.get('archived'):continue
            for player in team['players']:
                if not player.get('archived'):
                    players.addItem(f"{team['name']} · {player.get('displayName') or player['name']}",(team['id'],player['id'],player.get('nicknameScale',DEFAULT_NICKNAME_SCALE)))
        if not players.count():
            QMessageBox.information(parent or self,'Размер ника игрока','В турнире нет игроков.');return
        scale=QSpinBox();scale.setRange(MIN_NICKNAME_SCALE,MAX_NICKNAME_SCALE);scale.setSuffix(' %')
        def show_working_scale(value):
            if self._telemetry is not None:
                team, player, saved = players.currentData()
                draft = (tid, team, player, value) if value != saved else None
                self._telemetry.set_nickname_scale_draft(draft)

        def current():
            with QSignalBlocker(scale):
                scale.setValue(players.currentData()[2])
            show_working_scale(scale.value())

        scale.valueChanged.connect(show_working_scale)
        players.currentIndexChanged.connect(current)
        current()
        form.addRow('Игрок',players);form.addRow('Размер',scale)
        buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Save|QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dlg.accept);buttons.rejected.connect(dlg.reject);form.addRow(buttons)
        try:
            if dlg.exec() == QDialog.DialogCode.Accepted:
                team, player, _ = players.currentData()
                self.tournaments._action(lambda: self.tournament_store.set_player_nickname_scale(tid, team, player, scale.value()))
        finally:
            if self._telemetry is not None:
                self._telemetry.set_nickname_scale_draft(None)

    def _minimap_appearance_controls(self):
        group = QGroupBox('Миникарта')
        layout = QFormLayout(group)
        self.minimap_background = HudElementSwitch('Показывать фон миникарты')
        self.minimap_background.setChecked(self.settings.value('nativeHud/minimapBackground', True, type=bool))
        self.minimap_background.toggled.connect(
            lambda visible: self.settings.setValue('nativeHud/minimapBackground', visible))
        layout.addRow(self.minimap_background)
        self.custom_minimap_backdrop = HudElementSwitch('Контурная рамка миникарты')
        self.custom_minimap_backdrop.setToolTip('Заменять штатную рамку миникарты контурным фоном')
        self.custom_minimap_backdrop.setChecked(self.settings.value('nativeHud/customMinimapBackdrop', False, type=bool))
        self.custom_minimap_backdrop.toggled.connect(
            lambda enabled: self.settings.setValue('nativeHud/customMinimapBackdrop', enabled))
        self.custom_minimap_backdrop.setEnabled(self.minimap_background.isChecked())
        self.minimap_background.toggled.connect(self.custom_minimap_backdrop.setEnabled)
        layout.addRow(self.custom_minimap_backdrop)
        return group

    def _native_hud_controls(self):
        group = QGroupBox('Штатный HUD Deadlock')
        layout = QFormLayout(group)
        self.minimap_colors = QComboBox()
        for caption, mode in (('Штатные цвета игры', 'native'), ('Цвета HUD (метки)', 'hud')):
            self.minimap_colors.addItem(caption, mode)
        self.minimap_colors.setCurrentIndex(max(0, self.minimap_colors.findData(
            self.settings.value('nativeHud/minimapColors', 'native'))))
        self.minimap_colors.currentIndexChanged.connect(self._save_minimap_colors)
        self.minimap_colors.setToolTip(
            'Палитра меток применяется при запуске Deadlock через менеджер. '
            'Линии в игре остаются штатными. Отдельная миникарта OBS использует текущие цвета HUD для распознанных линий в режиме «Цвета HUD».')
        layout.addRow('Цвета миникарты', self.minimap_colors)
        swap = QPushButton('Поменять цвета команд HUD')
        swap.setToolTip('Меняет только цвета левой и правой команды; составы, счёт и статистика не меняются.')
        swap.clicked.connect(self.swap_hud_team_colors)
        layout.addRow(swap)
        self.native_hud_elements = {}
        captions = (
            'Миникарта', 'Верхняя панель', 'Здоровье', 'Способности', 'Предметы', 'Статистика',
            'Лента событий', 'Управление наблюдателя', 'Объявления', 'Чат', 'Здоровье объектов', 'Инвентарь', 'Активные предметы',
        )
        for element, title in zip(NATIVE_HUD_ELEMENTS, captions):
            control = QComboBox()
            key = f'nativeHud/{element}'
            for label, value in (('По умолчанию', None), ('Показать', True), ('Скрыть', False)):
                control.addItem(label, value)
            control.setCurrentIndex(min(2, max(0, self.settings.value(key, 0, type=int))))
            control.currentIndexChanged.connect(lambda index, path=key: self.settings.setValue(path, index))
            self.native_hud_elements[element] = control
            layout.addRow(title, control)
        hint = QLabel('Применяется при следующем запуске Deadlock через менеджер.')
        hint.setWordWrap(True)
        layout.addRow(hint)
        return group

    def _add_section(self, title, panel, *, stretch=False):
        scroll = QScrollArea()
        scroll.setObjectName('workspace')
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidgetResizable(True)
        content = QWidget()
        content.setObjectName('workspace')
        layout = QVBoxLayout(content)
        layout.setContentsMargins(6, 4, 10, 10)
        heading = QLabel(title)
        heading.setObjectName('workspaceHeading')
        layout.addWidget(heading)
        layout.addWidget(panel, 1 if stretch else 0)
        if not stretch: layout.addStretch()
        scroll.setWidget(content)
        index = self.sections.addWidget(scroll)
        button = QPushButton(title)
        button.setObjectName('section')
        button.setCheckable(True)
        self._sections.addButton(button, index)
        self._nav_buttons.append(button)
        self._navigation.addWidget(button,index,0)
        return index

    def _arrange_workspace(self, width):
        self.hud_library.set_workspace_width(width)
        wide = width >= 900
        content_width=width-(235 if wide else 40)
        self.series_controls.setDirection(QBoxLayout.Direction.LeftToRight if content_width>=850 else QBoxLayout.Direction.TopToBottom)
        if hasattr(self,'desk'):
            for page in (self.desk.teams,self.desk.players,self.desk.matches,self.desk.tournaments):
                page.set_workspace_width(content_width)
        if hasattr(self,'live_stats'):self.live_stats.set_workspace_width(content_width if width<1300 else (content_width*3)//5,content_width)

        required = (self._header_identity.sizeHint().width() + self._header_actions.sizeHint().width()
                    + self._header_layout.spacing() + 56)
        self._header_layout.setDirection(QBoxLayout.Direction.LeftToRight if width >= required
                                         else QBoxLayout.Direction.TopToBottom)
        self._workspace.setDirection(QBoxLayout.Direction.LeftToRight if wide
                                     else QBoxLayout.Direction.TopToBottom)
        columns = 1 if wide else 3
        if getattr(self,'_nav_columns',None)!=columns:
            self._nav_columns=columns
            for button in self._nav_buttons:
                self._navigation.removeWidget(button)
            self._navigation.removeWidget(self._quick_button)
            for col in range(4):
                self._navigation.setColumnStretch(col,int(col<columns))
            buttons = [self._quick_button, *(self._sections.button(i) for i in self._primary_sections)]
            for i,button in enumerate(buttons):
                self._navigation.addWidget(button,i//columns,i%columns)
            self._rail.setMinimumWidth(172 if wide else 0)
            self._rail.setMaximumWidth(192 if wide else 16777215)
            self._navigation.setAlignment(Qt.AlignmentFlag.AlignTop)
        self._statistics.setDirection(QBoxLayout.Direction.LeftToRight if width >= 1300
                                      else QBoxLayout.Direction.TopToBottom)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, '_statistics'):
            self._arrange_workspace(event.size().width())

    def _open_studio(self, package_id):
        if self._studio and not self._studio.close():
            return
        package = self.hud_packages.get(package_id) if package_id else None
        try:
            if package and not package.built_in and 'studio.json' not in package.files:
                from .hud_source_editor import PackageSourceEditor

                self._studio = PackageSourceEditor(self.hud_library, package_id, self)
            else:
                from .hud_editor import HudEditor

                self._studio = HudEditor(self._start_overlay_server().url, self.hud_library, package_id, self)
        except (OSError, RuntimeError, ValueError) as exc:
            self.hud_library.show_message(f'Не удалось открыть редактор. {exc}')
            return
        self._studio.finished.connect(self._studio_closed)
        self._studio.show()

    def _studio_closed(self):
        self._studio = None

    def _save_hud_mode(self, enabled):
        self.settings.setValue('selectiveHud', enabled)

    def _save_minimap_colors(self):
        mode = self.minimap_colors.currentData() or 'native'
        self.settings.setValue('nativeHud/minimapColors', mode)
        if self._telemetry is not None:
            self._telemetry.set_native_minimap_colors(mode == 'native')

    def swap_hud_team_colors(self):
        active = self.hud_packages.active() or {}
        ident = active.get('id')
        colors = self.hud_packages.settings(ident) or {}
        if 'leftColor' not in colors or 'rightColor' not in colors:
            return
        values = {**colors, 'leftColor':colors['rightColor'], 'rightColor':colors['leftColor']}
        self.hud_packages.set_settings(ident, values)
        for key in ('leftColor','rightColor'):
            self.settings.setValue(f'customHud/{ident}/{key}', values[key])
        self.status.setText(ui_text(self, 'Цвета команд HUD поменяны; составы и счёт сохранены.'))

    def _save_minimap_numbers(self):
        mode = self.minimap_numbers.currentData()
        self.settings.setValue('minimapNumbers', mode)
        self.minimap_numbers_hint.setVisible(mode != 'off')
        self.minimap_for_observer.setEnabled(mode != 'off')
        self.minimap_in_broadcast.setEnabled(mode != 'off')
        self._start_panorama_log()

    def _save_minimap_observer(self, enabled):
        self.settings.setValue('minimapForObserver', enabled)
        self._refresh_local_minimap()

    def _save_minimap_broadcast(self, enabled):
        self.settings.setValue('minimapInBroadcast', enabled)

    def _toggle_desktop_hud(self, enabled):
        if enabled and self._json_only:
            with QSignalBlocker(self.hud_library.desktop_overlay):
                self.hud_library.desktop_overlay.setChecked(False)
            return False
        if enabled and self._desktop_hud is None:
            try:
                server = self._start_overlay_server()
                self._desktop_hud = DesktopHud(server.url, self, exclude_capture=False,
                                               monitor_id=self.hud_library.desktop_monitor.currentData() or '',
                                               live_available=server.hud_live_available)
                self._desktop_hud.start()
                self.live_stats.graphics.raise_above_base()
            except (OSError, RuntimeError, ValueError) as exc:
                with QSignalBlocker(self.hud_library.desktop_overlay):
                    self.hud_library.desktop_overlay.setChecked(False)
                self._close_desktop_hud()
                self.hud_library.show_message(f'Не удалось открыть оверлей. {exc}')
                return False
        elif not enabled:
            self._close_desktop_hud()
        self.settings.setValue('desktopHudEnabled', enabled)
        return True

    def _change_desktop_monitor(self, monitor):
        if self._desktop_hud is not None:
            self._desktop_hud.set_monitor(monitor)

    def _close_desktop_hud(self):
        if self._desktop_hud is not None:
            self._desktop_hud.close()
            self._desktop_hud = None

    def _full_launch_options(self):
        selective = self.selective_hud.isChecked()
        options = {}
        speed = self.spectator_camera.launch_speed()
        if speed is not None:
            options['observer_speed'] = speed
        if self.panorama_enabled.isChecked():
            options['panorama_health'] = True
        number_mode = self.minimap_numbers.currentData()
        if number_mode != 'off':
            options['minimap_numbers'] = number_mode if self.minimap_in_broadcast.isChecked() else 'local'
        elif self.director.enabled.isChecked() and self.panorama_enabled.isChecked():
            options['minimap_numbers']='local' # invisible native map calibration
        native = {
            'minimapBackground': self.minimap_background.isChecked(),
            'elements': {name: control.currentData() for name, control in self.native_hud_elements.items()
                         if control.currentIndex()},
        }
        active = self.hud_packages.active()
        contour = self.custom_minimap_backdrop.isChecked()
        if active:
            package_id = active['id']
            package = self.hud_packages.get(package_id)
            colors = self.hud_packages.settings(package_id) or {}
            if colors.get('showObjectives') is False or colors.get('showObjectiveHealth') is False:
                native['objectiveHealthEnabled']=False
            # A custom HUD or explicitly customized built-in palette governs
            # the native minimap on every managed game launch. Untouched
            # built-in defaults preserve the game's original HUD behavior.
            configured = package is not None and (self.minimap_colors.currentData() == 'hud' or not package.built_in or any(
                colors.get(field.key) != field.default or self.settings.contains(f'customHud/{package_id}/{field.key}')
                for field in package.fields if field.key in ('leftColor', 'rightColor')))
            # Suppress only the matching native rift toast, and only if
            # the desktop HUD actually supplies its replacement at launch.
            if (package is not None and (package_id == 'deadlock-default' or package.stock_center_vitals)
                    and self.hud_library.desktop_overlay.isChecked() and not self._json_only
                    and active.get('variant') not in ('player', 'telemetry', 'minimap')
                    and colors.get('showObjectives') is not False
                    and (colors.get('showRiftTimer') is not False or colors.get('showRiftNotice') is True)):
                native['suppressRiftAnnouncement'] = True
            if configured and colors.get('leftColor') and colors.get('rightColor'):
                native['minimapTeamColors'] = {'left': colors['leftColor'], 'right': colors['rightColor']}
                if self.minimap_colors.currentData() != 'hud':
                    native['nativeMinimapColors'] = True
            if package is not None and self.settings.value(f'customHud/{package_id}/nativeReplacement', False, type=bool):
                from .hud_replacements import native_replacements
                native['elements'].update(native_replacements(package, colors, active.get('variant')))
                if native['elements'].get('objectiveHealth') is True:
                    native['objectiveHealthEnabled'] = False
                contour = self.settings.value(f'customHud/{package_id}/nativeBackdrop', contour, type=bool)
        native_options = normalize_native_hud_options(native)
        if native_options or contour or selective or options.get('panorama_health') or options.get('minimap_numbers'):
            options['native_hud'] = {**(native_options or {}), 'customMinimapBackdrop': contour}
            if (not self._json_only and options.get('panorama_health')
                    and self.settings.value('observerGraphicsEnabled', True, type=bool)):
                options['native_hud']['ingameHudKey'] = INGAME_HUD_KEYS[self.live_stats.graphics.ingame_hud_key]
        return selective, options

    def _native_controls(self):
        return {
            'nativeBackground':self.minimap_background,'nativeBackdrop':self.custom_minimap_backdrop,
            'nativeNumbers':self.minimap_numbers,'nativeMinimapColors':self.minimap_colors,
            'nativeNumbersBroadcast':self.minimap_in_broadcast,'nativeNumbersObserver':self.minimap_for_observer,
            'nativeSelective':self.selective_hud,
        }

    def _load_hud_native_controls(self,ident):
        values=self.hud_library.native_options(ident)
        for key,control in self._native_controls().items():
            with QSignalBlocker(control):
                if isinstance(control,QComboBox):control.setCurrentIndex(max(0,control.findData(values[key])))
                else:control.setChecked(values[key])
        self.custom_minimap_backdrop.setEnabled(self.minimap_background.isChecked())
        mode=self.minimap_numbers.currentData()
        self.minimap_for_observer.setEnabled(mode!='off');self.minimap_in_broadcast.setEnabled(mode!='off')
        self.minimap_numbers_hint.setVisible(mode!='off')
        if self._telemetry:self._telemetry.set_native_minimap_colors(self.minimap_colors.currentData()=='native')
        self._refresh_local_minimap()

    def _save_hud_native_controls(self,*_):
        ident=self.hud_library.selector.currentData()
        if ident:
            self.hud_library.save_native_options(ident,{key:control.currentData() if isinstance(control,QComboBox)
                else control.isChecked() for key,control in self._native_controls().items()})

    def _publish_hud_settings(self):
        if self._telemetry is not None:
            self._telemetry.publish_hud_settings()

    def _configuration_saved(self):
        self._load_hud_native_controls(self.hud_library.selector.currentData())
        self._publish_hud_settings()
        self._prepare_external_profile()

    def _prepare_external_profile(self):
        if not self._external_profile:
            return
        try:
            try:
                game = steam.find_deadlock_citadel()
            except (OSError, RuntimeError):
                return
            options = None
            if not self._json_only and self.panorama_enabled.isChecked():
                selective, launch = self._full_launch_options()
                options = (selective, launch.get('minimap_numbers', 'off'), launch.get('native_hud'))
            self._external_profile.update(game, options)
        except (OSError, ValueError, RuntimeError) as exc:
            message = ui_text(self, 'Профиль Mod Manager: {error}', error=str(exc))
            if self.status.text() != message:
                self.status.setText(message)
                self.status.show()

    def _launch(self):
        self.status.show()
        if self._json_only:
            try:
                steam.launch_deadlock(False, panorama_health=self.panorama_enabled.isChecked(), data_only=True)
            except (OSError, RuntimeError, ValueError) as exc:
                self.status.setText(ui_text(self, 'Ошибка запуска: {error}', error=ui_text(self, str(exc))))
                self._launch_warning(str(exc))
                return
            self.status.setText(ui_text(self, 'Команда обычного запуска отправлена в Steam.'))
            return
        try:
            selective, options = self._full_launch_options()
            try:
                steam.launch_deadlock(selective, **options)
            except PanoramaConflict as conflict:
                if not self._launch_with_conflict(conflict.path, selective, options):
                    self.status.setText('Запуск отменён.')
                    return
                self.status.setText('Команда запуска передана Steam.')
                return
        except (OSError, RuntimeError, ValueError) as exc:
            self.status.setText(ui_text(self, 'Ошибка запуска: {error}', error=ui_text(self, str(exc))))
            self._launch_warning(str(exc))
            return

        if selective:
            self.status.setText('Запуск передан Steam. Фильтр Panorama ждёт миникарту в режиме наблюдателя.')
        else:
            self.status.setText('Команда обычного запуска отправлена в Steam.')

    def _center_box(self, box):
        screen = QApplication.screenAt(self.frameGeometry().center()) or self.screen()
        if screen is not None:
            frame = box.frameGeometry()
            frame.moveCenter(screen.availableGeometry().center())
            box.move(frame.topLeft())

    def _launch_warning(self, text):
        box = QMessageBox(QMessageBox.Icon.Warning, ui_text(self, 'Запуск Deadlock'), ui_text(self, text),
                          QMessageBox.StandardButton.Ok, self)
        QTimer.singleShot(0, lambda: self._center_box(box))
        box.exec()

    def _launch_with_conflict(self, pack, selective, options):
        box = QMessageBox(QMessageBox.Icon.Warning, 'Пакет Panorama',
                          'Игровой пакет отличается от установленных пакетов HUD Manager.', parent=self)
        box.setInformativeText('Можно сохранить копию и применить выбранный режим HUD '
                               'или запустить игру с текущим пакетом.')
        box.setDetailedText(str(pack))
        apply = box.addButton('Сохранить копию и применить режим', QMessageBox.ButtonRole.ActionRole)
        keep = box.addButton('Запустить с текущим пакетом', QMessageBox.ButtonRole.AcceptRole)
        cancel = box.addButton('Отмена', QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(keep)
        box.setEscapeButton(cancel)
        QTimer.singleShot(0, lambda: self._center_box(box))
        box.exec()
        if box.clickedButton() is keep:
            steam.launch_deadlock(False, **{k: v for k, v in options.items() if k == 'observer_speed'})
            return True
        if box.clickedButton() is not apply:
            return False
        if steam.is_deadlock_running() or not pack.is_file() or pack.is_symlink():
            raise RuntimeError('Закройте игру и проверьте файл Panorama перед заменой.')
        archive = pack.parent.parent / 'hud-panorama-backups'
        archive.mkdir(exist_ok=True)
        backup = Path(mkdtemp(prefix='pack-', dir=archive)) / pack.name
        pack.rename(backup)
        try:
            steam.launch_deadlock(selective, **options)
        except (OSError, RuntimeError, ValueError) as error:
            if not pack.exists():
                backup.rename(pack)
                raise
            raise RuntimeError(f'{error}\nПредыдущий пакет сохранён: {backup}') from error
        return True

    def _enable_director_panorama(self, enabled):
        if not enabled: return
        if self.observer_panel is not None:
            self.observer_enabled.setChecked(False)
        if not self.panorama_enabled.isChecked():
            self.panorama_enabled.setChecked(True)

    def _toggle_observer(self, enabled):
        if enabled:
            panel = create_panel()
            panel.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
            panel.closed.connect(self._observer_closed)
            panel.capture_started.connect(self._observer_capture_started)
            panel.capture_finished.connect(self._restore_after_observer_capture)
            self.observer_panel = panel
            panel.show()
        elif self.observer_panel is not None:
            self.observer_panel.close()

    def _observer_closed(self):
        self.observer_panel = None
        self.observer_enabled.setChecked(False)
        self._restore_after_observer_capture()

    def _observer_capture_started(self):
        if self.isVisible() and not self.isMinimized():
            self._restore_after_capture = True
            self.hide()

    def _restore_after_observer_capture(self):
        if self._restore_after_capture:
            self._restore_after_capture = False
            self.show()

    def _set_observed_match_id(self, match_id):
        self._observed_match_id=str(match_id) if match_id else None
        self.copy_match_id.setEnabled(bool(self._observed_match_id))
        text=ui_text(self,'ID матча {match_id}',match_id=match_id or '—')
        if self.current_match_id.text()!=text:self.current_match_id.setText(text)
        if self.header_match_id.text()!=text:self.header_match_id.setText(text)

    def _source_tv_updated(self, snapshot):
        # Explicit Match ID connection without a native spectator match is
        # a read-only data source for Stat. Panorama always takes priority;
        # SourceTV cannot supply camera positions or custom HUD graphics.
        if self._closing or self._native_stats_active:return
        if snapshot is None:
            if self._manual_source_snapshot is not None:
                self._manual_source_snapshot=None
                if self._telemetry:self._telemetry.publish(None,hud_value=None,match_id=None,pov_value=None)
                self._set_observed_match_id(None)
            return
        if snapshot is self._manual_source_snapshot:return
        try:server=self._start_overlay_server()
        except (OSError,ValueError) as error:
            self.live_stats._status(f'Сервер HUD недоступен. {error}')
            return
        self._manual_source_snapshot=snapshot
        server.publish(snapshot,hud_value=None,match_id=snapshot['matchId'],pov_value=None,native_value=None)
        self._set_observed_match_id(snapshot['matchId'])

    def _toggle_panorama_health(self, enabled):
        self.settings.setValue('panoramaEnabled', enabled)
        self.panorama_status.setVisible(enabled)
        if not enabled:
            if hasattr(self,"director"):
                self.director.enabled.setChecked(False)
            self._broadcast_kda.update(None, None)
            self._native_stats_active=False
            self._manual_source_snapshot=None
            if self._telemetry:
                self._telemetry.objective_status = {'reason': 'no-source'}
                self._telemetry.set_minimap_state(None)
                self._telemetry.telemetry = None
            if hasattr(self,'source_tv'):self._source_tv_updated(self.source_tv.current_snapshot())
        self._start_panorama_log()

    def _start_panorama_log(self):
        enabled = self.panorama_enabled.isChecked()
        if sys.platform != 'win32':
            self.panorama_status.setText('Чтение данных установленного Deadlock доступно в Windows.')
            return
        try:
            if self._health_log is None:
                self._health_log = PanoramaHealthLog(steam.find_deadlock_citadel() / 'console.log')
            if enabled:
                self._start_overlay_server()
        except (OSError, RuntimeError, ValueError) as exc:
            self.panorama_status.setText(str(exc))
            self._health_timer.start(2000)
            return
        self._poll_panorama_health()
        minimap = self.minimap_numbers.currentData() != 'off'
        self._health_timer.start(20 if enabled else 50 if minimap else 500)

    def _tick_panorama_log(self):
        if self._health_log is None or (self.panorama_enabled.isChecked() and self._telemetry is None):
            self._start_panorama_log()
        else:
            self._poll_panorama_health()

    def _poll_panorama_health(self):
        enabled = self.panorama_enabled.isChecked()
        number_mode = self.minimap_numbers.currentData()
        sample = self._health_log.poll(include_telemetry=enabled, include_minimap=number_mode != 'off' or self.director.enabled.isChecked())
        match_id = self._health_log.match_id
        telemetry = pov_native = manual = None
        if enabled:
            broadcast = self._health_log.broadcast_url
            native = self._health_log.telemetry()
            if native and match_id and not native.get('matchId'):
                native = {**native, 'matchId': str(match_id)}
            raw_pov = getattr(self._health_log,'pov_telemetry',lambda:None)()
            if isinstance(raw_pov,dict):
                pov_native = raw_pov
            self._native_stats_active=bool(native or pov_native)
            manual=None if self._native_stats_active else self.source_tv.current_snapshot()
            if self._native_stats_active:self._manual_source_snapshot=None
            if self._telemetry:
                self._telemetry.publish_pov(pov_native,match_id if self._native_stats_active else None)
            telemetry = self._broadcast_kda.update(broadcast or match_id, native)
            if hasattr(self,'director'):
                # Score from original Panorama rows, not display aliases or
                # delayed KDA overlays. Canonical selection fixes only actual
                # observed identity; raw native counters stay untouched.
                director_frame=native
                if native and telemetry and telemetry.get('selected'):
                    director_frame={**native,'selected':telemetry['selected']}
                proof=getattr(self._health_log,'director_ready',lambda:False)()
                self.director.tick(director_frame,self._broadcast_kda.history,
                                   getattr(self._health_log,'director_markers',self._health_log.minimap_markers)(),ready=proof is True,
                                   objectives=getattr(self._health_log,'director_objectives',lambda:())())
            if self._telemetry:
                # Terminal events parsed in this poll retain their own exact
                # match ID even if the live stream already switched host.
                drain=getattr(self._health_log,'drain_final_matches',None)
                if drain is not None:
                    finals=drain()
                    if isinstance(finals,list):
                        for final in finals:
                            self._telemetry.archive_match_final(final)
                self._telemetry.objective_status = self._broadcast_kda.objective_status
                self._telemetry.set_minimap_state(self._health_log.minimap_state())
                if manual is None:
                    self._manual_source_snapshot=None
                    self._telemetry.publish(telemetry, broadcast, match_id=match_id,pov_value=pov_native,native_value=native)
                    if telemetry and match_id:
                        self._broadcast_kda.restore_inventory(self._telemetry.tournament_match)
            if manual is not None:
                self._source_tv_updated(manual)
                match_id=manual['matchId']
        else:
            self._native_stats_active=False
            manual=self.source_tv.current_snapshot()
            if manual is not None:
                self._source_tv_updated(manual)
                match_id=manual['matchId']
        self._refresh_local_minimap()
        self._set_observed_match_id(match_id)
        if not enabled:
            return
        if manual is not None:
            self.panorama_status.setText(ui_text(self,'Panorama: нет активного матча. Статистика передаётся из SourceTV.'))
            return
        if sample is None:
            displayed=telemetry or pov_native or {}
            players=sum(len(t['players']) for t in displayed.get('teams') or ()
                        if isinstance(t,dict) and isinstance(t.get('players'),list))
            if players:
                description=ui_text(self,'Panorama · игроков: {count}',count=players)
                if displayed.get('gameClock'):
                    description += f' · {displayed["gameClock"]}'
                self.panorama_status.setText(description)
            else:
                pov_status=getattr(self._health_log,'pov_diagnostic',lambda:None)()
                messages={
                    'not_spectator':'Panorama POV: ожидаю режим наблюдателя.',
                    'match_ended':'Panorama POV: матч завершён.',
                    'waiting_match_id':'Panorama POV: ожидаю Match ID.',
                    'waiting_topbar':'Panorama POV: ожидаю верхнюю панель игроков.',
                    'incomplete_roster':'Panorama POV: получено игроков {count}/12.',
                    'confirming_roster':'Panorama POV: подтверждаю 12 позиций.',
                    'sampler_error':'Panorama POV: ошибка чтения игровых панелей.',
                    'live':'Panorama POV: позиции обнаружены, ожидаю данные.'}
                reason=pov_status.get('reason') if isinstance(pov_status,dict) else None
                diagnostic=getattr(self._health_log,'sampler_error',None)
                if reason in messages:
                    self.panorama_status.setText(ui_text(self,messages[reason],count=pov_status.get('players',0)))
                elif isinstance(diagnostic,str) and diagnostic:
                    self.panorama_status.setText(ui_text(self,'Ошибка Panorama: {error}',error=diagnostic))
                elif isinstance(self._health_log, PanoramaHealthLog) and self._health_log.log_mtime is None:
                    self.panorama_status.setText(ui_text(self, 'Журнал Deadlock ещё не создан. Для запуска через Mod Manager включите -condebug.'))
                else:
                    self.panorama_status.setText(ui_text(self, 'Жду данные Panorama. Откройте матч наблюдателем. При внешнем запуске проверьте мод данных в активном профиле и -condebug.'))
            return
        player, hp, maximum = sample
        description = f'Panorama · {player} · {hp} / {maximum} HP'
        if telemetry and telemetry.get('gameClock'):
            description += f' · {telemetry["gameClock"]}'
        self.panorama_status.setText(description)

    def _refresh_local_minimap(self):
        mode = 'off' if self._json_only else self.minimap_numbers.currentData()
        markers = ()
        if self._health_log is not None and mode != 'off' and self.minimap_for_observer.isChecked():
            state = self._health_log.minimap_state()
            if not isinstance(state, dict) or state.get('ingameHudVisible') is not True:
                markers = self._health_log.minimap_markers()
        message = ''
        try:
            if markers and self._local_minimap is None:
                self._local_minimap = LocalMinimapOverlay()
            if self._local_minimap is not None and not self._local_minimap.display(markers, mode):
                message = 'Windows не подтвердил исключение меток из захвата. Локальные метки скрыты.'
        except (OSError, RuntimeError) as exc:
            if self._local_minimap is not None:
                self._local_minimap.clear()
            message = f'Не удалось открыть локальные метки миникарты. {exc}'
        message = ui_text(self, message)
        if message != self.minimap_status.text():
            self.minimap_status.setText(message)
            self.minimap_status.setVisible(bool(message))

    def closeEvent(self, event):
        if self._studio and not self._studio.close():
            event.ignore()
            return
        self._closing=True
        if self._help_dialog is not None:
            self._help_dialog.close()
        self._external_timer.stop()
        if self._external_profile is not None:
            try:
                self._external_profile.close()
            except (OSError, RuntimeError, ValueError):
                pass  # The session watcher will also clean up after the game exits.
        self._restore_after_capture = False
        self.observer_enabled.setChecked(False)
        self.source_tv.stop()
        self._close_desktop_hud()
        self.hud_library.close_telemetry_inspector()
        self.hud_library.close_obs_capture()
        if self._local_minimap is not None:
            self._local_minimap.close()
        self.live_stats.stop()
        self.hud_sync.stop()
        self.tournaments.stop()
        self.tournament_store.close()
        self._health_timer.stop()
        self._backup_timer.stop()
        self._broadcast_kda.close()
        if self._telemetry:
            self._telemetry.close()
            self._telemetry = None
        if self._match_backup is not None:
            self._match_backup.close()
            self._match_backup = None
        self.source_tv.process.waitForFinished(1500)
        self.settings.sync()
        super().closeEvent(event)


def main():
    from .windows_paste import install_windows_paste

    set_dpi_awareness()
    app = QApplication(sys.argv[:1])
    install_numeric_wheel_filter(app)
    install_windows_paste(app)
    app.setWindowIcon(QIcon(str(APP_ICON)))
    settings = QSettings('DeadlockHUDManager', 'DeadlockHUDManager')
    release = None
    if getattr(sys, 'frozen', False):
        from .release_ui import activate, release_config

        activation = None
        try:
            config = release_config()
            activation_required = config.get('activationRequired') is not False
            if activation_required and config.get('activation'):
                from .activation_ui import ActivationAccess

                activation = ActivationAccess(config, settings)
        except (ImportError, OSError, ValueError) as exc:
            QMessageBox.critical(None, 'Deadlock HUD Manager', f'Конфигурация выпуска недоступна. {exc}')
            return 1
        if not activation_required:
            expiry = None
        elif activation:
            if not activation.usable and not activation.open_dialog():
                return 0
            expiry = activation.record['until']
        else:
            expiry = activate(config, settings)
            if expiry is None:
                return 0
        release = config, expiry, activation
    try:
        window = HudManager(settings, release=release)
    except (OSError,SqliteError,ValueError) as error:
        QMessageBox.critical(None,'Deadlock HUD Manager',str(error))
        return 1
    try:
        window._start_overlay_server()
    except (OSError, ValueError) as exc:
        window.hud_library.show_message(f'Сервер HUD недоступен. {exc}')
    window.show()
    window.live_stats.start_automatic_lan()
    return app.exec()


if __name__ == '__main__':
    raise SystemExit(main())
