"""Controls for the independent OBS table and the LAN statistics feed."""

from ipaddress import IPv4Interface
from secrets import token_urlsafe
from pathlib import Path
from urllib.parse import urlencode
import sys

from PySide6.QtCore import QSettings, Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtNetwork import QAbstractSocket, QNetworkInterface
from PySide6.QtWidgets import (
    QAbstractSpinBox, QApplication, QBoxLayout, QCheckBox, QComboBox, QDialog, QFileDialog, QGroupBox, QHBoxLayout, QLabel, QLineEdit, QMenu, QPushButton, QSpinBox, QToolButton, QVBoxLayout, QWidget,
)

from .broadcast_tables import BROADCAST_ROUTES, CHARACTERWORKS_QUERY
from .match_stats import StatsLanServer, is_lan_address
from .observer_graphics import ObserverGraphics, PANELS, canonical_hotkey, ANALYTICS_ROUTE, analytics_mode, analytics_interval, analytics_url
from .observer_fade import MAX_FADE_MS, observer_fade_ms, saved_fade_duration
from .tournament_analytics import CAROUSEL_MIN_SECONDS, CAROUSEL_MAX_SECONDS
from .hero_stats import PLAYER_CARD_FIELDS


def saved_player_card_fields(settings):
    stored = settings.value('playerCardFields', ','.join(PLAYER_CARD_FIELDS), type=str).split(',')
    if not settings.value('playerCardFieldsV2',False,type=bool):
        # Enable new tournament measures once while retaining old selections.
        stored += ['avgDps','avgHeroHealing','avgObjectiveDamage','historyKda']
        settings.setValue('playerCardFields',','.join(dict.fromkeys(stored)))
        settings.setValue('playerCardFieldsV2',True)
    return tuple(key for key in PLAYER_CARD_FIELDS if key in stored)


def lan_interfaces():
    result = []
    for interface in QNetworkInterface.allInterfaces():
        if not interface.flags() & QNetworkInterface.InterfaceFlag.IsUp:
            continue
        name = interface.humanReadableName()
        virtual = interface.type() not in (QNetworkInterface.InterfaceType.Ethernet,
                                           QNetworkInterface.InterfaceType.Wifi) or name.lower().startswith('vethernet')
        for entry in interface.addressEntries():
            if entry.ip().protocol() != QAbstractSocket.NetworkLayerProtocol.IPv4Protocol or entry.prefixLength() <= 0:
                continue
            address = IPv4Interface(f'{entry.ip().toString()}/{entry.prefixLength()}')
            if is_lan_address(address.ip):
                result.append((virtual, name, address))
    return [(name, address) for _, name, address in sorted(result)]


class HotkeyCaptureDialog(QDialog):
    """One chord, no text entry or extra confirmation."""
    def __init__(self, title, parent=None):
        super().__init__(parent)
        self.setWindowTitle('Назначить горячую клавишу')
        self.setModal(True)
        self.sequence = None
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(title))
        self.prompt = QLabel('Нажмите сочетание клавиш с Ctrl, Alt, Shift или Win. Esc — отмена.')
        self.prompt.setWordWrap(True)
        layout.addWidget(self.prompt)
        self.setMinimumWidth(320)

    def keyPressEvent(self, event):
        key = event.key()
        if key == Qt.Key.Key_Escape and not event.modifiers():
            self.reject()
            return
        if event.isAutoRepeat() or key in (Qt.Key.Key_Control, Qt.Key.Key_Alt, Qt.Key.Key_Shift,
                                           Qt.Key.Key_Meta, Qt.Key.Key_AltGr):
            return
        if Qt.Key.Key_F1 <= key <= Qt.Key.Key_F24:
            letter = 'F' + str(key - Qt.Key.Key_F1 + 1)
        elif Qt.Key.Key_0 <= key <= Qt.Key.Key_9 or Qt.Key.Key_A <= key <= Qt.Key.Key_Z:
            letter = chr(key)
        else:
            # Win32 virtual keys keep their letter/digit identity when Shift
            # changes the typed symbol or a non-Latin keyboard layout is active.
            native = event.nativeVirtualKey() if sys.platform == 'win32' else 0
            if 0x30 <= native <= 0x39 or 0x41 <= native <= 0x5A:
                letter = chr(native)
            else:
                self.prompt.setText('Используйте букву, цифру или F1–F24. Esc — отмена.')
                return
        mods = event.modifiers()
        parts = [name for modifier, name in (
            (Qt.KeyboardModifier.ControlModifier, 'Ctrl'), (Qt.KeyboardModifier.AltModifier, 'Alt'),
            (Qt.KeyboardModifier.ShiftModifier, 'Shift'), (Qt.KeyboardModifier.MetaModifier, 'Win'),
        ) if mods & modifier]
        try:
            self.sequence = canonical_hotkey('+'.join([*parts, letter]))
        except ValueError as error:
            self.prompt.setText(str(error) + '. Esc — отмена.')
            return
        self.accept()


class LiveStatsPanel(QGroupBox):
    def __init__(self, settings, start_server, *, owner=None, monitor=lambda: ""):
        super().__init__('Статистика матча')
        self.settings = settings
        self.start_server = start_server
        self._export = None
        self.graphics = ObserverGraphics(owner or self, start_server, monitor, settings=settings)

        data_layout = QVBoxLayout(self)
        self.graphics_panel = QGroupBox('Графика для эфира')
        layout = QVBoxLayout(self.graphics_panel)
        self.graphics_enabled = QCheckBox('Глобальные горячие клавиши')
        self.graphics_enabled.toggled.connect(self._set_graphics_enabled)
        layout.addWidget(self.graphics_enabled)
        self.graphics_buttons = {}
        self.preview_buttons = {}
        self.hotkey_change_buttons=[]
        self.hotkey_rows=[]
        self.responsive_rows=[]
        for path, (shortcut, title) in PANELS.items():
            button = QPushButton(f'{title} · {shortcut}')
            button.clicked.connect(lambda _checked=False, route=path: self.graphics.handle(route))
            self.graphics_buttons[path] = (button, title)
            self._add_hotkey_row(layout, button, path, title)
        advanced=QWidget()
        advanced_layout=QVBoxLayout(advanced)
        advanced_layout.setContentsMargins(0,0,0,0)
        mode_row = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self.responsive_rows.append(mode_row)
        mode_row.addWidget(QLabel('Режим мегасводки'))
        self.analytics_mode = QComboBox()
        self.analytics_mode.addItem('Единая сводка', 'summary')
        self.analytics_mode.addItem('Карусель', 'carousel')
        self.analytics_mode.setCurrentIndex(self.analytics_mode.findData(analytics_mode(settings)))
        self.analytics_mode.currentIndexChanged.connect(self._save_analytics_mode)
        mode_row.addWidget(self.analytics_mode, 1)
        advanced_layout.addLayout(mode_row)
        interval_row = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self.responsive_rows.append(interval_row)
        interval_row.addWidget(QLabel('Секунд на слайд'))
        self.analytics_seconds = QSpinBox()
        self.analytics_seconds.setAccessibleName('Секунд на слайд')
        self.analytics_seconds.setRange(CAROUSEL_MIN_SECONDS, CAROUSEL_MAX_SECONDS)
        self.analytics_seconds.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
        self.analytics_seconds.setValue(analytics_interval(settings))
        self.analytics_seconds.valueChanged.connect(self._save_analytics_interval)
        self.analytics_interval_controls = QWidget()
        steps = QHBoxLayout(self.analytics_interval_controls)
        steps.setContentsMargins(0, 0, 0, 0)
        steps.setSpacing(3)
        minus, plus = QPushButton('−'), QPushButton('+')
        for button, name, callback in ((minus, 'seriesMinus', self.analytics_seconds.stepDown), (plus, 'seriesPlus', self.analytics_seconds.stepUp)):
            button.setObjectName(name)
            button.setFixedWidth(32)
            button.clicked.connect(callback)
        steps.addWidget(minus)
        steps.addWidget(self.analytics_seconds, 1)
        steps.addWidget(plus)
        interval_row.addWidget(self.analytics_interval_controls, 1)
        self.analytics_interval_controls.setEnabled(self.analytics_mode.currentData() == 'carousel')
        advanced_layout.addLayout(interval_row)
        self.fade_enabled = QCheckBox('Плавное появление и скрытие')
        self.fade_enabled.setChecked(settings.value('observerFadeEnabled', True, type=bool))
        advanced_layout.addWidget(self.fade_enabled)
        fade_row = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self.responsive_rows.append(fade_row)
        fade_row.addWidget(QLabel('Длительность анимации, мс'))
        self.fade_ms = QSpinBox()
        self.fade_ms.setAccessibleName('Длительность анимации, мс')
        self.fade_ms.setRange(0, MAX_FADE_MS)
        self.fade_ms.setSingleStep(50)
        self.fade_ms.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
        self.fade_ms.setValue(saved_fade_duration(settings))
        self.fade_controls = QWidget()
        fade_steps = QHBoxLayout(self.fade_controls)
        fade_steps.setContentsMargins(0, 0, 0, 0)
        fade_steps.setSpacing(3)
        slower, faster = QPushButton('−'), QPushButton('+')
        for button, name, callback in ((slower, 'seriesMinus', self.fade_ms.stepDown), (faster, 'seriesPlus', self.fade_ms.stepUp)):
            button.setObjectName(name)
            button.setFixedWidth(32)
            button.clicked.connect(callback)
        fade_steps.addWidget(slower)
        fade_steps.addWidget(self.fade_ms, 1)
        fade_steps.addWidget(faster)
        self.fade_controls.setEnabled(self.fade_enabled.isChecked())
        fade_row.addWidget(self.fade_controls, 1)
        advanced_layout.addLayout(fade_row)
        self.fade_enabled.toggled.connect(self._save_fade_settings)
        self.fade_ms.valueChanged.connect(self._save_fade_settings)
        section = QWidget()
        fields = QVBoxLayout(section)
        fields.setContentsMargins(12, 0, 0, 0)
        self.card_fields = {}
        selected = saved_player_card_fields(settings)
        for key, title in PLAYER_CARD_FIELDS.items():
            option = QCheckBox(title)
            option.setChecked(key in selected)
            option.toggled.connect(self._save_card_fields)
            self.card_fields[key] = option
            fields.addWidget(option)
        disclosure = QToolButton()
        disclosure.setText('Поля карточки игрока')
        disclosure.setCheckable(True)
        disclosure.toggled.connect(section.setVisible)
        section.hide()
        advanced_layout.addWidget(disclosure)
        advanced_layout.addWidget(section)
        refresh = QPushButton('Обновить графику · Alt+R')
        refresh.clicked.connect(lambda: self.graphics.handle('refresh'))
        self.graphics_buttons['refresh'] = (refresh, 'Обновить графику')
        self._add_hotkey_row(layout, refresh, 'refresh', 'Обновить графику')
        reset_keys = QPushButton('Сбросить горячие клавиши')
        reset_keys.clicked.connect(self._reset_hotkeys)
        advanced_layout.addWidget(reset_keys)
        self.graphics_advanced_toggle=QPushButton('Настройки графики и горячих клавиш…')
        self.graphics_advanced_toggle.setCheckable(True)
        def show_advanced(visible):
            advanced.setVisible(visible)
            for button in self.hotkey_change_buttons:
                button.setVisible(visible)
        self.graphics_advanced_toggle.toggled.connect(show_advanced)
        layout.addWidget(self.graphics_advanced_toggle)
        layout.addWidget(advanced)
        show_advanced(False)
        self._update_graphics_labels(False)
        self._graphics_timer = QTimer(self, singleShot=True, interval=0)
        self._graphics_timer.timeout.connect(lambda: self.graphics_enabled.setChecked(
            self.settings.value('observerGraphicsEnabled', True, type=bool)))
        self._graphics_timer.start()

        layout = data_layout
        layout.addWidget(self.graphics_panel)
        self.hero_history = QCheckBox('Статистика текущего турнира')
        self.hero_history.setToolTip('Показывает статистику игроков из матчей выбранного турнира.')
        self.hero_history.toggled.connect(self._configure_history)

        access = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self.responsive_rows.append(access)
        self.share = QCheckBox('Доступ по локальной сети')
        self.network = QComboBox()
        self.network.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.network.setMinimumContentsLength(12)
        self.network.setProperty("i18nUserData", True)
        self.network.setAccessibleName('Сетевой адрес статистики')
        for name, address in lan_interfaces():
            self.network.addItem(f'{name} · {address.ip}', str(address))
        index = self.network.findData(settings.value('statsExportAddress', '', type=str))
        self.network.setCurrentIndex(max(0, index))
        access.addWidget(self.share)
        access.addWidget(self.network, 1)
        layout.addLayout(access)
        self.stats_key_controls = QWidget()
        key_layout = QVBoxLayout(self.stats_key_controls)
        key_layout.setContentsMargins(0, 0, 0, 0)
        key_caption = QLabel('Ключ статистики HUD → DSM (чтение JSON)')
        key_caption.setWordWrap(True)
        key_layout.addWidget(key_caption)
        self.stats_token = QLineEdit(readOnly=True)
        self.stats_token.setMinimumWidth(120)
        self.stats_token.setAccessibleName('Ключ статистики HUD → DSM (чтение JSON)')
        self.stats_token.setPlaceholderText('Ключ создаётся при первом открытии доступа.')
        self.stats_token.setText(settings.value('statsExportToken', '', type=str))
        key_caption.setBuddy(self.stats_token)
        key_layout.addWidget(self.stats_token)
        key_row = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self.responsive_rows.append(key_row)
        self.stats_token_copy = QPushButton('Копировать')
        self.stats_token_copy.clicked.connect(self._copy_stats_token)
        key_row.addWidget(self.stats_token_copy)
        self.stats_token_update = QPushButton('Обновить код')
        self.stats_token_update.clicked.connect(self._rotate_stats_token)
        self.stats_token_update.setToolTip('Перед обновлением отключите соответствующий доступ.')
        key_row.addWidget(self.stats_token_update)
        key_row.addStretch(1)
        key_layout.addLayout(key_row)
        self._refresh_stats_token()

        json_links = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self.responsive_rows.append(json_links)
        self.copy_json = QPushButton('Копировать URL JSON матча')
        self.copy_json.clicked.connect(lambda: self._copy_json())
        self.copy_hero_json = QPushButton('Копировать URL JSON героев')
        self.copy_hero_json.clicked.connect(lambda: self._copy_json(heroes=True))
        self.copy_pov_json = QPushButton('Копировать URL для POV Manager')
        self.copy_pov_json.clicked.connect(self._copy_pov)
        json_links.addWidget(self.copy_json)
        json_links.addWidget(self.copy_hero_json)
        layout.addLayout(json_links)
        layout.addWidget(self.copy_pov_json)
        layout.addWidget(self.stats_key_controls)

        self.broadcast_links = QPushButton('JSON для vMix / CharacterWorks')
        menu = QMenu(self.broadcast_links)
        labels = {'match': 'Матч', 'players': 'Игроки', 'lanes': 'Линии', 'loadout': 'Способности и предметы'}
        for path, table in BROADCAST_ROUTES.items():
            action = menu.addAction(labels[table])
            action.triggered.connect(lambda _checked=False, route=path: self._copy_broadcast(route))
        menu.addSeparator()
        menu.addAction('Копировать XQuery для CharacterWorks', self._copy_characterworks_query)
        self.broadcast_links.setMenu(menu)
        layout.addWidget(self.broadcast_links)
        layout.addWidget(self.hero_history)

        export_button = QPushButton('Экспорт JSON / CSV')
        export_menu = QMenu(export_button)
        for scope, label in [('all', 'Все данные'), ('tournament', 'Выбранный турнир'), ('match', 'Текущий матч'), *[(path.strip('/'), title) for path, (_, title) in PANELS.items()]]:
            category = export_menu.addMenu(label)
            for fmt in ('json', 'csv'):
                category.addAction('Сохранить ' + fmt.upper(), lambda _checked=False, s=scope, f=fmt: self._save_gold_export(s, f))
                category.addAction('Копировать URL ' + fmt.upper(), lambda _checked=False, s=scope, f=fmt: self._copy_gold_export(s, f))
        export_button.setMenu(export_menu)
        layout.addWidget(export_button)
        self.message = QLabel()
        self.message.setObjectName('subtle')
        self.message.setWordWrap(True)
        layout.addWidget(self.message)

        self.network.setVisible(False)
        self._enable_network_links(False)
        self.message.hide()
        self.share.toggled.connect(self._configure_export)
        self.network.currentIndexChanged.connect(self._configure_export)
        self.share.setChecked(settings.value('statsExportEnabled', False, type=bool))
        if settings.contains('heroHistoryEnabled'):
            self.hero_history.setChecked(settings.value('heroHistoryEnabled', type=bool))
        else:
            # The tournament default is enabled, but merely opening the UI
            # should not start the HTTP server. The bridge applies this
            # default when it first starts for another reason.
            self.hero_history.blockSignals(True)
            self.hero_history.setChecked(True)
            self.hero_history.blockSignals(False)

    def _copy_gold_export(self, scope, fmt):
        url = self._table_url('/api/v1/export?' + urlencode({'scope': scope, 'format': fmt}))
        if url:
            QApplication.clipboard().setText(url)
            self._status('URL экспорта скопирован.')

    def _save_gold_export(self, scope, fmt):
        path, _ = QFileDialog.getSaveFileName(self, 'Сохранить экспорт', f'hud-{scope}.{fmt}', fmt.upper() + f' (*.{fmt})')
        if not path:
            return
        try:
            body, _kind = self.start_server().export_data(scope, fmt)
            Path(path).write_bytes(body)
            self._status('Экспорт сохранён.')
        except (OSError, RuntimeError, ValueError) as error:
            self._status(f'Не удалось сохранить экспорт: {error}')

    def _status(self, value):
        self.message.setText(value)
        self.message.setVisible(bool(value))

    def _table_url(self, path):
        try:
            return self.start_server().url + path
        except (OSError, ValueError) as exc:
            self._status(f'Таблица недоступна. {exc}')
            return None

    def _save_card_fields(self):
        fields = [key for key, option in self.card_fields.items() if option.isChecked()]
        self.settings.setValue('playerCardFields', ','.join(fields))
        try:
            self.start_server().set_player_card_fields(fields)
        except (OSError, ValueError) as error:
            self._status(f'Графика недоступна. {error}')

    def set_workspace_width(self,width,graphics_width=None):
        direction=QBoxLayout.Direction.LeftToRight if width>=850 else QBoxLayout.Direction.TopToBottom
        for row in self.responsive_rows:row.setDirection(direction)
        direction=QBoxLayout.Direction.LeftToRight if (graphics_width or width)>=850 else QBoxLayout.Direction.TopToBottom
        for row in self.hotkey_rows:row.setDirection(direction)

    def _add_hotkey_row(self, layout, button, action, title):
        row = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self.hotkey_rows.append(row)
        row.addWidget(button, 1)
        change = QToolButton()
        change.setText('Изм.')
        change.setAccessibleName('Назначить горячую клавишу: ' + title)
        change.setToolTip('Нажмите и введите новое сочетание клавиш')
        change.clicked.connect(lambda _checked=False: self._capture_hotkey(action, title))
        row.addWidget(change)
        self.hotkey_change_buttons.append(change)
        if action in PANELS:
            preview = QToolButton()
            preview.setText('URL')
            preview.setAccessibleName('Живой предпросмотр: ' + title)
            preview.setToolTip('Открыть или скопировать URL с актуальными данными')
            menu = QMenu(preview)
            menu.addAction('Открыть живой предпросмотр', lambda: self._open_live_preview(action))
            menu.addAction('Копировать URL', lambda: self._copy_live_preview(action))
            preview.setMenu(menu)
            preview.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
            self.preview_buttons[action] = preview
            row.addWidget(preview)
        layout.addLayout(row)

    def _save_fade_settings(self, *_):
        self.fade_controls.setEnabled(self.fade_enabled.isChecked())
        self.settings.setValue('observerFadeEnabled', self.fade_enabled.isChecked())
        self.settings.setValue('observerFadeMs', self.fade_ms.value())
        self.settings.sync()
        try:
            self.start_server().set_observer_fade_ms(observer_fade_ms(self.settings))
        except (OSError, ValueError) as error:
            self._status(f'Графика недоступна. {error}')

    def _save_analytics_interval(self, seconds):
        self.settings.setValue('tournamentCarouselSeconds', seconds)
        self.settings.sync()
        try:
            self.start_server().set_tournament_analytics_interval(seconds)
        except (OSError, ValueError) as error:
            self._status(f'Графика недоступна. {error}')

    def _save_analytics_mode(self):
        self.analytics_interval_controls.setEnabled(self.analytics_mode.currentData() == 'carousel')
        self.settings.setValue('tournamentAnalyticsMode', self.analytics_mode.currentData())
        self.settings.sync()
        self.graphics.set_analytics_mode()

    def _live_preview_url(self, route):
        if route not in PANELS:
            return None
        if self._export is not None:
            return analytics_url(self._export.graphic_url(route), self.settings)
        if self.share.isChecked():
            self._status('Сетевой доступ недоступен. Проверьте выбранный интерфейс.')
            return None
        url = self._table_url(route)
        return analytics_url(url, self.settings) if url else None

    def _open_live_preview(self, route):
        url = self._live_preview_url(route)
        if url and not QDesktopServices.openUrl(QUrl(url)):
            self._status('Не удалось открыть предпросмотр. Скопируйте URL.')

    def _copy_live_preview(self, route):
        url = self._live_preview_url(route)
        if url:
            QApplication.clipboard().setText(url)
            self._status('URL живого предпросмотра скопирован.')

    def _update_graphics_labels(self, enabled):
        for route, (button, title) in self.graphics_buttons.items():
            active = self.graphics.bindings.get(route)
            configured = self.graphics.configured_bindings[route]
            button.setText(f'{title} · {active or configured}')
            button.setToolTip('Глобальные горячие клавиши выключены.' if not enabled else
                              'Горячая клавиша занята; используйте кнопку.' if not active else
                              f'Назначено {configured}; действует запасное сочетание {active}.' if configured != active else '')

    def _capture_hotkey(self, action, title):
        try:
            with self.graphics.capture_keys():
                dialog = HotkeyCaptureDialog(title, self)
                accepted = dialog.exec() == QDialog.DialogCode.Accepted
            if accepted:
                self.graphics.set_binding(action, dialog.sequence)
                self._status('Горячая клавиша сохранена.')
        except (OSError, RuntimeError, ValueError) as error:
            self._status(f'Не удалось назначить клавишу. {error}')
        finally:
            self._update_graphics_labels(self.graphics_enabled.isChecked())

    def _reset_hotkeys(self):
        try:
            self.graphics.reset_bindings()
            self._status('Восстановлены стандартные сочетания.')
        except (OSError, RuntimeError, ValueError) as error:
            self._status(f'Не удалось восстановить сочетания. {error}')
        finally:
            self._update_graphics_labels(self.graphics_enabled.isChecked())

    def set_graphics_available(self, available):
        self.graphics_panel.setEnabled(available)
        if available:
            self._graphics_timer.start()
        else:
            self._graphics_timer.stop()
            self.graphics.stop()
            self.graphics_enabled.blockSignals(True)
            self.graphics_enabled.setChecked(False)
            self.graphics_enabled.blockSignals(False)
            self._update_graphics_labels(False)

    def _set_graphics_enabled(self, enabled):
        try:
            if enabled:
                self.graphics.enable()
            else:
                self.graphics.stop()
            self._update_graphics_labels(enabled)
            self.settings.setValue('observerGraphicsEnabled', enabled)
        except (OSError, RuntimeError, ValueError) as error:
            self.graphics_enabled.blockSignals(True)
            self.graphics_enabled.setChecked(False)
            self.graphics_enabled.blockSignals(False)
            self._status(f'Горячие клавиши недоступны. {error}')

    def _enable_network_links(self, enabled):
        for button in (self.copy_json, self.copy_hero_json, self.copy_pov_json):
            button.setEnabled(enabled)

    def _configure_history(self, enabled):
        try:
            self.start_server().set_hero_history_enabled(enabled)
        except (OSError, ValueError) as exc:
            self._status(f'Статистика турнира недоступна. {exc}')
            self.hero_history.blockSignals(True)
            self.hero_history.setChecked(False)
            self.hero_history.blockSignals(False)
            enabled = False
        self.settings.setValue('heroHistoryEnabled', enabled)

    def _refresh_stats_token(self):
        self.stats_token.setText(self.settings.value('statsExportToken', '', type=str))
        self.stats_token_copy.setEnabled(bool(self.stats_token.text()))
        self.stats_token_update.setEnabled(self._export is None)

    def _copy_stats_token(self):
        if self.stats_token.text():
            QApplication.clipboard().setText(self.stats_token.text())
            self._status('Скопировано.')

    def _save_stats_token(self, token):
        previous = self.settings.value('statsExportToken', '', type=str)
        self.settings.setValue('statsExportToken', token)
        self.settings.sync()
        if self.settings.status() != QSettings.Status.NoError:
            self.settings.setValue('statsExportToken', previous)
            self._status('Не удалось сохранить код подключения.')
            return False
        self._refresh_stats_token()
        return True

    def _rotate_stats_token(self):
        if self._export is None and self._save_stats_token(token_urlsafe(24)):
            self._status('Код обновлён. Старый код больше не действует.')

    def _configure_export(self):
        self._stop_export()
        self._refresh_stats_token()
        enabled = self.share.isChecked()
        self.network.setVisible(enabled)
        self._enable_network_links(False)
        self.settings.setValue('statsExportEnabled', enabled)
        if not enabled:
            self._status('')
            return
        address = self.network.currentData()
        if not address:
            self._status('Локальный IPv4-адрес не найден.')
            return
        token = self.settings.value('statsExportToken', '', type=str)
        if not token:
            token = token_urlsafe(24)
            if not self._save_stats_token(token):
                return
        try:
            bridge = self.start_server()
            self._export = StatsLanServer(address, token, bridge.stats, hero_snapshot=bridge.hero_stats, fight_snapshot=bridge.fight_recap,
                                          assets=bridge.stats_asset, stream=bridge.events, broadcast=bridge.broadcast_stats,
                                          all_snapshot=bridge.all_stats, pov_snapshot=bridge.pov_match,
                                          player_card_snapshot=bridge.player_card, analytics_snapshot=bridge.tournament_analytics,
                                          tournament_snapshot=bridge.tournament_sync_snapshot, overlay_snapshot=bridge.overlay_snapshots,
                                          final_match_page=bridge.final_match_page,
                                          intermediate_match_page=bridge.intermediate_match_page)
        except (OSError, ValueError) as exc:
            self._status(f'Сетевой доступ недоступен. {exc}')
            return
        self.settings.setValue('statsExportAddress', address)
        self._refresh_stats_token()
        self._enable_network_links(True)
        self._status(f'На втором ПК откройте скопированный URL · {self._export.address}:{self._export.port}')

    def _copy_json(self, *, heroes=False):
        if self._export is not None:
            QApplication.clipboard().setText(self._export.hero_url if heroes else self._export.url)
            self._status('URL JSON скопирован. В нём уже есть ключ доступа.')

    def _copy_pov(self):
        if self._export is not None:
            QApplication.clipboard().setText(self._export.pov_url)
            self._status('URL для POV Manager скопирован.')

    def _copy_broadcast(self, path):
        if self._export is not None:
            url = self._export.broadcast_url(path)
            message = 'Сетевой URL для vMix и CharacterWorks скопирован.'
        elif self.share.isChecked():
            self._status('Сетевой доступ недоступен. Проверьте выбранный интерфейс.')
            return
        else:
            url = self._table_url(path)
            message = 'Локальный URL для vMix и CharacterWorks скопирован.'
        if url:
            QApplication.clipboard().setText(url)
            self._status(message)

    def _copy_characterworks_query(self):
        QApplication.clipboard().setText(CHARACTERWORKS_QUERY)
        self._status('XQuery скопирован. Вставьте его в источник XML/JSON в CharacterWorks.')

    def stop(self):
        self._graphics_timer.stop()
        self.graphics.stop()
        self._stop_export()

    def _stop_export(self):
        if self._export is not None:
            self._export.close()
            self._export = None
