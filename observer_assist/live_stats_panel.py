"""Controls for the independent OBS table and the LAN statistics feed."""

from ipaddress import IPv4Interface
from secrets import token_urlsafe

from PySide6.QtCore import QTimer
from PySide6.QtNetwork import QAbstractSocket, QNetworkInterface
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QGroupBox, QHBoxLayout, QLabel, QMenu, QPushButton, QToolButton, QVBoxLayout, QWidget,
)

from .broadcast_tables import BROADCAST_ROUTES, CHARACTERWORKS_QUERY
from .match_stats import StatsLanServer, is_lan_address
from .observer_graphics import ObserverGraphics, PANELS
from .hero_stats import PLAYER_CARD_FIELDS


def saved_player_card_fields(settings):
    stored = settings.value('playerCardFields', ','.join(PLAYER_CARD_FIELDS), type=str).split(',')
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


class LiveStatsPanel(QGroupBox):
    def __init__(self, settings, start_server, *, owner=None, monitor=lambda: ""):
        super().__init__('Статистика матча')
        self.settings = settings
        self.start_server = start_server
        self._export = None
        self.graphics = ObserverGraphics(owner or self, start_server, monitor)

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel('Графика для эфира'))
        self.graphics_enabled = QCheckBox('Глобальные горячие клавиши')
        self.graphics_enabled.toggled.connect(self._set_graphics_enabled)
        layout.addWidget(self.graphics_enabled)
        self.graphics_buttons = {}
        for path, (shortcut, title) in PANELS.items():
            button = QPushButton(f'{title} · {shortcut}')
            button.clicked.connect(lambda _checked=False, route=path: self.graphics.handle(route))
            self.graphics_buttons[path] = (button, title)
            layout.addWidget(button)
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
        layout.addWidget(disclosure)
        layout.addWidget(section)
        refresh = QPushButton('Обновить графику · Alt+R')
        refresh.clicked.connect(lambda: self.graphics.handle('refresh'))
        self.graphics_buttons['refresh'] = (refresh, 'Обновить графику')
        layout.addWidget(refresh)
        self._graphics_timer = QTimer(self, singleShot=True, interval=0)
        self._graphics_timer.timeout.connect(lambda: self.graphics_enabled.setChecked(
            self.settings.value('observerGraphicsEnabled', True, type=bool)))
        self._graphics_timer.start()

        self.hero_history = QCheckBox('Статистика текущего турнира')
        self.hero_history.setToolTip('Показывает статистику игроков из матчей выбранного турнира.')
        self.hero_history.toggled.connect(self._configure_history)
        layout.addWidget(self.hero_history)

        access = QHBoxLayout()
        self.share = QCheckBox('Доступ по локальной сети')
        self.network = QComboBox()
        self.network.setAccessibleName('Сетевой адрес статистики')
        for name, address in lan_interfaces():
            self.network.addItem(f'{name} · {address.ip}', str(address))
        index = self.network.findData(settings.value('statsExportAddress', '', type=str))
        self.network.setCurrentIndex(max(0, index))
        access.addWidget(self.share)
        access.addWidget(self.network, 1)
        layout.addLayout(access)

        json_links = QHBoxLayout()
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

    def _set_graphics_enabled(self, enabled):
        try:
            bindings = self.graphics.enable() if enabled else {}
            if not enabled:
                self.graphics.stop()
            for route, (button, title) in self.graphics_buttons.items():
                key = bindings.get(route)
                button.setText(f'{title} · {key}' if key else title)
                button.setToolTip('Горячая клавиша занята; используйте кнопку.' if enabled and not key else '')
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

    def _configure_export(self):
        self._stop_export()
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
            self.settings.setValue('statsExportToken', token)
        try:
            bridge = self.start_server()
            self._export = StatsLanServer(address, token, bridge.stats, hero_snapshot=bridge.hero_stats, fight_snapshot=bridge.fight_recap,
                                          assets=bridge.stats_asset, stream=bridge.events, broadcast=bridge.broadcast_stats,
                                          all_snapshot=bridge.all_stats, pov_snapshot=bridge.pov_match,
                                          player_card_snapshot=bridge.player_card)
        except (OSError, ValueError) as exc:
            self._status(f'Сетевой доступ недоступен. {exc}')
            return
        self.settings.setValue('statsExportAddress', address)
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
