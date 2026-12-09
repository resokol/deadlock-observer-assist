"""Desktop entry point for Deadlock and its optional observer module."""

import sys
from sqlite3 import Error as SqliteError
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from tempfile import mkdtemp
from threading import Event, Thread
from queue import Empty, SimpleQueue
from time import monotonic

from PySide6.QtCore import QSettings, QSignalBlocker, QSize, QStandardPaths, QTimer, Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QAbstractSpinBox, QApplication, QBoxLayout, QButtonGroup, QCheckBox, QComboBox, QFormLayout, QFrame, QGridLayout, QGroupBox, QHBoxLayout,
    QLabel, QMenu, QMessageBox, QPushButton, QScrollArea, QSpinBox, QStackedWidget, QVBoxLayout, QWidget,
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
from .hud_theme import hud_palette, hud_stylesheet, theme_icon
from .live_stats_panel import LiveStatsPanel, saved_player_card_fields
from .observer_graphics import analytics_interval
from .observer_fade import observer_fade_ms
from .numeric_input import install_numeric_wheel_filter
from .minimap_local import LocalMinimapOverlay
from .native_hud_config import NATIVE_HUD_ELEMENTS, normalize_native_hud_options
from .panorama_health import PanoramaHealthLog
from .panorama_mount import PanoramaConflict, prepare_external_telemetry
from .panorama_hud_mode import PanoramaTelemetryServer
from .source_tv_panel import SourceTvPanel
from .win32 import set_dpi_awareness


APP_ICON = Path(__file__).with_name('assets') / 'dhm.ico'


class HudManager(QWidget):
    def __init__(self, settings=None, hud_directory=None, *, release=None):
        super().__init__()
        self.settings = settings if settings is not None else QSettings('DeadlockHUDManager', 'DeadlockHUDManager')
        self.observer_panel = None
        self._restore_after_capture = False
        self._health_log = None
        self._json_only = False
        self._json_prepare_cancel = Event()
        self._json_prepare_results = SimpleQueue()
        self._json_prepare_worker = None
        self._json_prepare_next = 0.
        self._json_prepare_timer = QTimer(self)
        self._json_prepare_timer.setInterval(500)
        self._json_prepare_timer.timeout.connect(self._check_external_panorama)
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
        self._health_timer.timeout.connect(self._poll_panorama_health)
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
        self.selective_hud = QCheckBox('Оставлять только миникарту при запуске')
        self.selective_hud.setChecked(self.settings.value('selectiveHud', False, type=bool))
        self.selective_hud.toggled.connect(self._save_hud_mode)
        launch_layout.addWidget(self.selective_hud)
        hint = QLabel('Фильтр Panorama применяется после появления миникарты в режиме наблюдателя.')
        hint.setObjectName('subtle')
        hint.setWordWrap(True)
        launch_layout.addWidget(hint)

        match_group = QGroupBox('Текущий матч')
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

        series = QGroupBox('Серия матчей')
        series_layout = QVBoxLayout(series)
        controls = QHBoxLayout()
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
        match_layout.addWidget(series)
        self.series_best_of.currentIndexChanged.connect(self._change_series)
        self._change_series()

        overview = QWidget()
        self._overview = QBoxLayout(QBoxLayout.Direction.LeftToRight, overview)
        self._overview.setContentsMargins(0, 0, 0, 0)
        self._overview.setSpacing(14)
        self._overview.setAlignment(Qt.AlignmentFlag.AlignTop)
        self._overview.addWidget(match_group, 3, Qt.AlignmentFlag.AlignTop)
        self._overview.addWidget(launch_group, 2, Qt.AlignmentFlag.AlignTop)

        self.hud_library = HudLibrary(self.hud_packages, self.settings, self._start_overlay_server)
        self.hud_library.desktop_overlay.toggled.connect(self._toggle_desktop_hud)
        self.hud_library.desktop_monitor_changed.connect(self._change_desktop_monitor)
        self.hud_library.studio_requested.connect(self._open_studio)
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
        match_layout.addWidget(database_directory_controls(self,self.database_storage,lambda value:ui_text(self,value)))
        self._match_backup_path = database_path.with_name('history.sqlite3')
        self._backup_timer = QTimer(self, interval=1000)
        self._backup_timer.timeout.connect(self._refresh_backup_status)
        self._backup_timer.start()
        self.tournament_store = TournamentStore(database_path)
        self.tournaments = TournamentPanel(self.tournament_store, self.settings,
                                           lambda: self._telemetry.tournament_match() if self._telemetry else None,
                                           recover_match=self._recover_match)
        self._series_pair = self._selected_series_pair()
        self.tournaments.changed.connect(self._tournament_changed)
        self.tournaments.dsm_history_changed.connect(self._dsm_history_changed)
        self.hud_sync = HudSyncPanel(self.settings, self._shared_hud_state, self._apply_shared_hud_state,
                                     result_service=self.tournaments.result_service)
        self.hud_sync.role_changed.connect(self._sync_role_changed)
        statistics = self._statistics_panel()
        launch_group.setTitle('Эфир · быстрые действия')
        self.operator_hud=QLabel()
        self.operator_tournament=QLabel()
        self.operator_teams=QLabel()
        self.operator_data=QLabel()
        self.operator_lan=QLabel()
        for label in (self.operator_hud,self.operator_tournament,self.operator_teams,self.operator_data,self.operator_lan):
            label.setWordWrap(True)
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setProperty('i18nUserData',True)
            launch_layout.addWidget(label)
        self.operator_teams.setObjectName('operatorMatchId')
        self.operator_data.setObjectName('subtle')
        self.operator_lan.setObjectName('subtle')
        quick=QGridLayout()
        self.operator_teams_button=QPushButton('Выбрать команды')
        self.operator_teams_button.setObjectName('primary')
        self.operator_teams_button.clicked.connect(lambda: self._open_section(self._tournaments_section))
        quick.addWidget(self.operator_teams_button,0,0,1,2)
        summary_button=QPushButton('Подключить Stat Manager по LAN…')
        summary_button.clicked.connect(lambda: self.tournaments.dsm_lan_connect.click())
        quick.addWidget(summary_button,1,0,1,2)
        graphics_button=QPushButton('Оверлеи и JSON')
        graphics_button.clicked.connect(lambda: self._open_section(self._statistics_section))
        quick.addWidget(graphics_button,2,0)
        hud_button=QPushButton('Настроить HUD')
        hud_button.clicked.connect(lambda: self._open_section(self._hud_section))
        quick.addWidget(hud_button,2,1)
        lan_button=QPushButton('Синхронизация LAN')
        lan_button.clicked.connect(lambda: self._open_section(self._sync_section))
        quick.addWidget(lan_button,3,0,1,2)
        launch_layout.addLayout(quick)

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
        self.observer_enabled = QCheckBox('Распознавание миникарты по изображению (старый эксперимент)')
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
        self.minimap_for_observer = QCheckBox('Показывать локальные метки наблюдателю')
        self.minimap_for_observer.setChecked(self.settings.value('minimapForObserver', True, type=bool))
        self.minimap_for_observer.setEnabled(self.minimap_numbers.currentData() != 'off')
        self.minimap_for_observer.toggled.connect(self._save_minimap_observer)
        observer_advanced_layout.addWidget(self.minimap_for_observer)
        self.minimap_in_broadcast = QCheckBox('Показывать метки в трансляции')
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
        self._match_section = self._add_section('Эфир', overview)
        self._tournaments_section = self._add_section('Турнир', self.tournaments)
        self._hud_section = self._add_section('OBS / vMix', self.hud_library)
        self._statistics_section = self._add_section('Данные', statistics)
        self._sync_section = self._add_section('Синхронизация LAN', self.hud_sync)
        self._observer_section = self._add_section('Наблюдатель', modules)
        self._primary_sections = (self._tournaments_section, self._match_section, self._hud_section, self._statistics_section)
        self._advanced_button = QPushButton('Настройки')
        self._advanced_button.setObjectName('section')
        menu = QMenu(self._advanced_button)
        for index in (self._sync_section, self._observer_section):
            existing = self._sections.button(index)
            action = menu.addAction(existing.text())
            action.triggered.connect(lambda checked=False, i=index: self.sections.setCurrentIndex(i))
            existing.hide()
        self._advanced_button.setMenu(menu)

        self.status = QLabel()
        self.status.setObjectName('subtle')
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.status.hide()
        available = self.screen().availableGeometry()
        self.resize(min(1180, max(600, available.width() - 48)),
                    min(760, max(370, available.height() - 64)))
        self._arrange_workspace(self.width())
        self.panorama_enabled.setChecked(self.settings.value('panoramaEnabled', False, type=bool))
        if not self.panorama_enabled.isChecked():
            self._start_panorama_log()
        self._set_work_mode(self.settings.value('hudWorkMode') == 'json')
        if not self._json_only and not self.settings.contains('workspaceOpenedV2'):
            self.sections.setCurrentIndex(self._tournaments_section)
            self._sections.button(self._tournaments_section).setChecked(True)
            self.settings.setValue('workspaceOpenedV2', True)
        self.language = LanguageController(self, self.settings)
        self._header_actions.insertWidget(1, self.language.selector)
        self.language.languageChanged.connect(self._set_language)
        self._set_language(self.language.language)
        self._refresh_operator_summary()
        self.hud_library.selector.currentIndexChanged.connect(lambda _:self._refresh_operator_summary())

    def _set_language(self, language):
        if self._telemetry:
            self._telemetry.set_language(language)
        if self._help_dialog is not None:
            self._help_dialog.set_language(language)
        self._refresh_operator_summary()

    def _build_header(self, current, release):
        header = QWidget()
        header.setObjectName('header')
        self._header_layout = QBoxLayout(QBoxLayout.Direction.LeftToRight, header)
        self._header_layout.setContentsMargins(12, 8, 12, 8)
        self._header_layout.setSpacing(12)

        left = QHBoxLayout()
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
        self.setPalette(hud_palette(theme, QApplication.palette()))
        self.setStyleSheet(hud_stylesheet(theme))
        self.light_theme.setIcon(theme_icon(theme, 'light'))
        self.dark_theme.setIcon(theme_icon(theme, 'dark'))
        self.settings.setValue('windowTheme', theme)

    def _set_work_mode(self, json_only):
        self._json_only = json_only
        (self.json_mode if json_only else self.hud_mode).setChecked(True)
        self.settings.setValue('hudWorkMode', 'json' if json_only else 'hud')
        index = self._statistics_section if json_only else self._match_section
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
        self._sync_external_panorama()

    def _sync_external_panorama(self):
        # Starting HUD Manager itself in JSON mode prepares native telemetry
        # for the next ordinary Steam/Mod Manager launch. No game restart.
        enabled = self._json_only and self.panorama_enabled.isChecked() and sys.platform == 'win32'
        self._json_prepare_cancel.set()
        self._json_prepare_timer.stop()
        self.external_panorama_status.setVisible(enabled)
        if not enabled:
            return
        self._json_prepare_cancel = Event()
        self._json_prepare_next = 0.
        self.external_panorama_status.setText(ui_text(self,'Проверяю пакет Panorama для внешнего запуска…'))
        self._json_prepare_timer.start()
        self._check_external_panorama()

    def _check_external_panorama(self):
        # Never scan filesystem / tasklist from the high-frequency telemetry
        # poll or the GUI thread. At most one preparation worker is active.
        try:
            token, ready, error = self._json_prepare_results.get_nowait()
        except Empty:
            pass
        else:
            self._json_prepare_worker = None
            if token is self._json_prepare_cancel and not token.is_set():
                if error:
                    self.external_panorama_status.setText(ui_text(self,
                        'Внешний запуск · пакет Panorama не подготовлен: {error}',error=error))
                    self._json_prepare_timer.stop()
                    return
                if ready:
                    self.external_panorama_status.setText(ui_text(self,
                        'Panorama подготовлена для запуска через Steam или Mod Manager.'))
                    self._json_prepare_timer.stop()
                    return
                self.external_panorama_status.setText(ui_text(self,
                    'Игра запущена. Пакет Panorama будет проверен после её закрытия.'))
                self._json_prepare_next = monotonic() + 3.
        if (self._json_prepare_worker is not None or self._json_prepare_cancel.is_set()
                or monotonic() < self._json_prepare_next):
            return
        token = self._json_prepare_cancel
        def work():
            try:
                ready = prepare_external_telemetry(steam.find_deadlock_citadel(),
                                                   cancelled=token.is_set)
                error = None
            except Exception as exc:
                ready,error = False,str(exc)
            self._json_prepare_results.put((token,ready,error))
        self._json_prepare_worker = Thread(target=work,daemon=True,name='JSON Panorama setup')
        self._json_prepare_worker.start()

    def _statistics_panel(self):
        sources = QGroupBox('Данные матча')
        source_layout = QVBoxLayout(sources)
        self.panorama_enabled = QCheckBox('Читать данные из Deadlock (Panorama)')
        self.panorama_enabled.toggled.connect(self._toggle_panorama_health)
        source_layout.addWidget(self.panorama_enabled)
        self.panorama_status = QLabel()
        self.panorama_status.setTextFormat(Qt.TextFormat.PlainText)
        self.panorama_status.setWordWrap(True)
        self.panorama_status.hide()
        source_layout.addWidget(self.panorama_status)
        self.external_panorama_status = QLabel()
        self.external_panorama_status.setTextFormat(Qt.TextFormat.PlainText)
        self.external_panorama_status.setWordWrap(True)
        self.external_panorama_status.hide()
        source_layout.addWidget(self.external_panorama_status)

        self.source_tv = SourceTvPanel(self)
        self.source_tv.connection_requested.connect(self.source_tv.setVisible)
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
        self._refresh_operator_summary()

    def _open_section(self, index):
        self._sections.button(index).setChecked(True)
        self.sections.setCurrentIndex(index)

    def _copy_active_match_id(self):
        if self._observed_match_id:
            QApplication.clipboard().setText(self._observed_match_id)

    def _refresh_operator_summary(self):
        if not hasattr(self,'operator_hud') or not hasattr(self,'director'):
            return
        history=self.tournaments.history
        team1,team2=history.team_name(2),history.team_name(3)
        def update(widget,text):
            if widget.text()!=text:
                widget.setText(text)
        update(self.operator_hud,ui_text(self,'Активный HUD: {name}',name=self.hud_library.selector.currentText() or '—'))
        update(self.operator_tournament,ui_text(self,'Турнир: {name}',name=history.name or '—'))
        update(self.operator_teams,f"{team1 or '—'}  ·  {team2 or '—'}")
        update(self.operator_data,self.panorama_status.text() if self.panorama_enabled.isChecked() and self.panorama_status.text()
               else ui_text(self,'Panorama: ожидание данных' if self.panorama_enabled.isChecked() else 'Panorama: отключена'))
        role={'standalone':'Автономно','main':'Main','slave':'Slave'}.get(self._sync_role,self._sync_role)
        update(self.operator_lan,ui_text(self,'Наблюдатель: {role} · JSON: {status}',role=ui_text(self,role),
               status=ui_text(self,'доступен' if self.live_stats._export is not None else 'локально')))
        self.operator_teams_button.setEnabled(True)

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
            self._telemetry.set_native_minimap_colors(self.settings.value('nativeHud/minimapColors', 'native') != 'hud')
            self._telemetry.set_player_aliases(self.hud_library.player_aliases)
            self._telemetry.set_player_card_fields(saved_player_card_fields(self.settings))
            self._telemetry.set_tournament_analytics_interval(analytics_interval(self.settings))
            self._telemetry.set_observer_fade_ms(observer_fade_ms(self.settings))
            self._telemetry.set_series(*self._series)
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

    def _tournament_changed(self):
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
        if self._telemetry:
            self._telemetry.set_tournament_history(self.tournaments.history)
        self._refresh_operator_summary()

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

    def _native_hud_controls(self):
        group = QGroupBox('Штатный HUD Deadlock')
        layout = QFormLayout(group)
        self.minimap_background = QCheckBox('Показывать фон миникарты')
        self.minimap_background.setChecked(self.settings.value('nativeHud/minimapBackground', True, type=bool))
        self.minimap_background.toggled.connect(
            lambda visible: self.settings.setValue('nativeHud/minimapBackground', visible))
        layout.addRow(self.minimap_background)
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
            'Лента событий', 'Управление наблюдателя', 'Объявления', 'Чат',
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

    def _add_section(self, title, panel):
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
        layout.addWidget(panel)
        layout.addStretch()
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
        wide = width >= 850
        self._header_layout.setDirection(QBoxLayout.Direction.LeftToRight if wide
                                         else QBoxLayout.Direction.TopToBottom)
        self._workspace.setDirection(QBoxLayout.Direction.LeftToRight if wide else QBoxLayout.Direction.TopToBottom)
        columns=1 if wide else 3
        if getattr(self,'_nav_columns',None)!=columns:
            self._nav_columns=columns
            for button in self._nav_buttons:
                self._navigation.removeWidget(button)
            for col in range(3):
                self._navigation.setColumnStretch(col,int(col<columns))
            self._navigation.removeWidget(self._advanced_button)
            visible = [self._sections.button(index) for index in self._primary_sections]
            for i,button in enumerate([*visible, self._advanced_button]):
                self._navigation.addWidget(button,i//columns,i%columns)
        self._overview.setDirection(QBoxLayout.Direction.LeftToRight if width >= 1000 else QBoxLayout.Direction.TopToBottom)
        self._statistics.setDirection(QBoxLayout.Direction.LeftToRight if width >= 1070
                                      else QBoxLayout.Direction.TopToBottom)
        self._rail.setMaximumWidth(194 if wide else 16777215)
        self._rail.setMinimumWidth(184 if wide else 0)
        self._navigation.setAlignment(Qt.AlignmentFlag.AlignTop if wide else Qt.AlignmentFlag.AlignLeft)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, '_overview'):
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
            return
        if enabled:
            try:
                self._desktop_hud = DesktopHud(self._start_overlay_server().url, self,
                                               monitor_id=self.hud_library.desktop_monitor.currentData() or '')
                self._desktop_hud.start()
                self.live_stats.graphics.raise_above_base()
            except (OSError, RuntimeError, ValueError) as exc:
                self.hud_library.desktop_overlay.setChecked(False)
                self.hud_library.show_message(f'Не удалось открыть оверлей. {exc}')
                return
        else:
            self._close_desktop_hud()
        self.settings.setValue('desktopHudEnabled', enabled)

    def _change_desktop_monitor(self, monitor):
        if self._desktop_hud is not None:
            self._desktop_hud.set_monitor(monitor)

    def _close_desktop_hud(self):
        if self._desktop_hud is not None:
            self._desktop_hud.close()
            self._desktop_hud = None

    def _launch(self):
        self.status.show()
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
        try:
            native_options = normalize_native_hud_options(native)
            if native_options is not None:
                options['native_hud'] = native_options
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

    def _toggle_panorama_health(self, enabled):
        self.settings.setValue('panoramaEnabled', enabled)
        self.panorama_status.setVisible(enabled)
        if not enabled:
            if hasattr(self,"director"):
                self.director.enabled.setChecked(False)
            self._broadcast_kda.update(None, None)
            if self._telemetry:
                self._telemetry.objective_status = {'reason': 'no-source'}
                self._telemetry.set_minimap_state(None)
                self._telemetry.telemetry = None
        self._start_panorama_log()
        self._sync_external_panorama()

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
            return
        self._poll_panorama_health()
        minimap = self.minimap_numbers.currentData() != 'off'
        self._health_timer.start(20 if enabled else 50 if minimap else 500)

    def _poll_panorama_health(self):
        enabled = self.panorama_enabled.isChecked()
        number_mode = self.minimap_numbers.currentData()
        sample = self._health_log.poll(include_telemetry=enabled, include_minimap=number_mode != 'off' or self.director.enabled.isChecked())
        match_id = self._health_log.match_id
        telemetry = pov_native = None
        if enabled:
            broadcast = self._health_log.broadcast_url
            native = self._health_log.telemetry()
            if native and match_id and not native.get('matchId'):
                native = {**native, 'matchId': str(match_id)}
            raw_pov = getattr(self._health_log,'pov_telemetry',lambda:None)()
            if isinstance(raw_pov,dict):
                pov_native = raw_pov
            if self._telemetry:
                self._telemetry.publish_pov(pov_native,match_id)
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
                self._telemetry.publish(telemetry, broadcast, match_id=match_id,pov_value=pov_native,native_value=native)
        self._refresh_local_minimap()
        self._observed_match_id=str(match_id) if match_id else None
        self.copy_match_id.setEnabled(bool(self._observed_match_id))
        match_text = ui_text(self, 'ID матча {match_id}', match_id=match_id or '—')
        if self.current_match_id.text() != match_text:
            self.current_match_id.setText(match_text)
        if not enabled:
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
                else:
                    self.panorama_status.setText(ui_text(self, 'Жду данные Panorama. Откройте матч в режиме наблюдателя и выберите игрока.'))
            return
        player, hp, maximum = sample
        description = f'Panorama · {player} · {hp} / {maximum} HP'
        if telemetry and telemetry.get('gameClock'):
            description += f' · {telemetry["gameClock"]}'
        self.panorama_status.setText(description)

    def _refresh_local_minimap(self):
        mode = self.minimap_numbers.currentData()
        markers = ()
        if self._health_log is not None and mode != 'off' and self.minimap_for_observer.isChecked():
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
        if self._help_dialog is not None:
            self._help_dialog.close()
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
        self._json_prepare_timer.stop()
        self._json_prepare_cancel.set()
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
    return app.exec()


if __name__ == '__main__':
    raise SystemExit(main())
