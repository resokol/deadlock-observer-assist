"""Configure the HUD camera feed and remote vMix input mapping."""

import json
from ipaddress import ip_address

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QFormLayout, QGroupBox, QHBoxLayout, QHeaderView, QLabel,
    QLineEdit, QPushButton, QSpinBox, QTableWidget, QTableWidgetItem, QVBoxLayout,
)

from .panorama_hud_mode import video_origin
from .hud_switch_delay import MAX_SWITCH_DELAY_MS, SpectatorSwitchDelay
from .vmix_control import VmixPovControl, normalize_name


class VmixPovPanel(QGroupBox):
    video_changed = Signal(str, str)

    def __init__(self, settings):
        super().__init__('Камера игрока')
        self.settings = settings
        self.control = VmixPovControl(self)
        self._switches = SpectatorSwitchDelay()
        self.hud_delay_ms = self.pov_delay_ms = 0
        self.panorama_roster = ()
        self.source_tv_roster = ()
        self.manual = False
        self.source = '', 'video'
        try:
            config = json.loads(settings.value('povVmix', '{}', type=str))
        except ValueError:
            config = {}
        if not isinstance(config, dict):
            config = {}

        layout = QVBoxLayout(self)
        self.enabled = QCheckBox('Включить переключение POV в vMix')
        self.enabled.setChecked(config.get('enabled') is True)
        layout.addWidget(self.enabled)
        form = QFormLayout()
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        self.mode = QComboBox()
        self.mode.addItem('Следовать за игроком в кадре', False)
        self.mode.addItem('Выбирать игрока вручную', True)
        self.mode.setCurrentIndex(int(config.get('manual') is True))
        form.addRow('Управление POV', self.mode)
        self.address = QLineEdit(str(config.get('address', '')))
        self.address.setPlaceholderText('192.168.1.50')
        self.port = QSpinBox()
        self.port.setRange(1, 65535)
        self.port.setValue(config['port'] if type(config.get('port')) is int else 8088)
        self.target = QLineEdit(str(config.get('target', '')))
        self.target.setPlaceholderText('Например, POV')
        self.target.setToolTip('Имя, номер или GUID входа vMix, выделенного для POV.')
        self.layer = QSpinBox()
        self.layer.setRange(1, 10)
        self.layer.setValue(config['layer'] if type(config.get('layer')) is int else 1)
        self.video_url = QLineEdit(str(config.get('video', '')))
        self.video_url.setMaxLength(2048)
        self.video_url.setPlaceholderText('http://192.168.1.50:8889/pov')
        self.video_format = QComboBox()
        for label, key in (('Веб-плеер (например, WebRTC)', 'iframe'), ('Видео MP4 / WebM', 'video'), ('Поток MJPEG', 'mjpeg')):
            self.video_format.addItem(label, key)
        format_index = self.video_format.findData(config.get('format', 'iframe'))
        self.video_format.setCurrentIndex(max(0, format_index))
        self.hud_switch_delay = QSpinBox()
        self.pov_switch_delay = QSpinBox()
        for field, key in ((self.hud_switch_delay, 'hudDelayMs'), (self.pov_switch_delay, 'povDelayMs')):
            field.setRange(0, MAX_SWITCH_DELAY_MS)
            field.setSingleStep(50)
            field.setSuffix(' мс')
            value = config.get(key, 0)
            field.setValue(value if type(value) is int else 0)
        form.addRow('IP компьютера с vMix', self.address)
        form.addRow('Порт Web Controller', self.port)
        form.addRow('Вход-компоновка для POV', self.target)
        form.addRow('Слой камеры во входе', self.layer)
        form.addRow('URL видеопотока или плеера', self.video_url)
        form.addRow('Формат видео', self.video_format)
        form.addRow('Задержка смены игрока в HUD', self.hud_switch_delay)
        form.addRow('Задержка переключения POV в vMix', self.pov_switch_delay)
        layout.addLayout(form)

        self.mapping = QTableWidget(0, 2)
        self.mapping.setAccessibleName('Соответствие игроков и входов vMix')
        self.mapping.setHorizontalHeaderLabels(['Ник в Deadlock', 'Имя, GUID или номер входа камеры'])
        self.mapping.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.mapping.verticalHeader().hide()
        self.mapping.setMinimumHeight(150)
        self.mapping.setMaximumHeight(235)
        layout.addWidget(self.mapping)
        mappings = config.get('mappings')
        if isinstance(mappings, dict):
            for name, source in mappings.items():
                if isinstance(source, str):
                    self._add_row(name, source)
        if not self.mapping.rowCount():
            self._add_row()

        actions = QHBoxLayout()
        self.fill_roster = QPushButton('Подставить игроков матча')
        self.fill_roster.setEnabled(False)
        self.fill_roster.clicked.connect(self._fill_roster)
        add = QPushButton('Добавить строку')
        add.clicked.connect(lambda: self._add_row(edit=True))
        remove = QPushButton('Удалить строку')
        remove.clicked.connect(self._remove_row)
        for button in (self.fill_roster, add, remove):
            actions.addWidget(button)
        actions.addStretch()
        layout.addLayout(actions)
        apply = QPushButton('Применить настройки POV')
        apply.setObjectName('primary')
        apply.clicked.connect(lambda: self._apply(save=True))
        layout.addWidget(apply, alignment=Qt.AlignmentFlag.AlignLeft)
        manual_controls = QHBoxLayout()
        self.manual_player = QComboBox()
        self.manual_player.setAccessibleName('Игрок для ручного переключения POV')
        self.take = QPushButton('Показать POV')
        self.take.clicked.connect(lambda: self.control.observe(self.manual_player.currentText(), force=True))
        manual_controls.addWidget(self.manual_player, 1)
        manual_controls.addWidget(self.take)
        layout.addLayout(manual_controls)
        self.status = QLabel()
        self.status.setObjectName('subtle')
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.control.status.connect(self.status.setText)
        self._apply(save=False)

    def allows_video_navigation(self, url):
        source, mode = self.source
        return bool(source and mode == 'iframe' and
                    video_origin(bytes(url.toEncoded()).decode('ascii')) == video_origin(source))

    def observe(self, telemetry, match=None, *, now=None):
        state = telemetry or {}
        names = tuple(dict.fromkeys(
            member['name'] for team in state.get('teams', ()) for member in team.get('players', ())
            if isinstance(member.get('name'), str) and member['name'].strip()
        ))
        self.panorama_roster = names
        if self.manual:
            return
        self.fill_roster.setEnabled(bool(names))
        fields = self._switches.update(telemetry, match, self.pov_delay_ms, now=now)
        self.control.observe(fields.get('selected', {}).get('player'))

    def set_source_tv_roster(self, names):
        self.source_tv_roster = names
        if self.manual:
            self.fill_roster.setEnabled(bool(names))

    def _add_row(self, name='', source='', *, edit=False):
        row = self.mapping.rowCount()
        self.mapping.insertRow(row)
        for col, value in enumerate((name, source)):
            self.mapping.setItem(row, col, QTableWidgetItem(value))
        if edit:
            self.mapping.setCurrentCell(row, 0)
            self.mapping.editItem(self.mapping.item(row, 0))

    def _remove_row(self):
        row = self.mapping.currentRow()
        if row >= 0:
            self.mapping.removeRow(row)

    def _fill_roster(self):
        known = {normalize_name(self.mapping.item(row, 0).text()) for row in range(self.mapping.rowCount())}
        for name in (self.source_tv_roster if self.manual else self.panorama_roster):
            key = normalize_name(name)
            if key not in known:
                self._add_row(name)
                known.add(key)

    def _mappings(self):
        result = {}
        known = set()
        for row in range(self.mapping.rowCount()):
            name, source = (self.mapping.item(row, col).text().strip() for col in (0, 1))
            if not name and source:
                raise ValueError(f'Укажите ник для входа в строке {row + 1}.')
            if not name:
                continue
            key = normalize_name(name)
            if key in known:
                raise ValueError(f'Ник «{name}» указан несколько раз.')
            result[name] = source
            known.add(key)
        return result

    def _apply(self, *, save):
        enabled = self.enabled.isChecked()
        address = self.address.text().strip()
        target = self.target.text().strip()
        video = self.video_url.text().strip()
        media_format = self.video_format.currentData()
        try:
            if address:
                try:
                    parsed = ip_address(address)
                    if getattr(parsed, 'scope_id', None):
                        raise ValueError
                    address = str(parsed)
                except ValueError:
                    raise ValueError('Укажите IP-адрес компьютера с vMix.') from None
            if enabled and (not address or not target):
                raise ValueError('Для переключения укажите IP и вход-компоновку vMix.')
            if video and not video_origin(video):
                raise ValueError('Укажите полный HTTP или HTTPS URL видео или плеера.')
            mappings = self._mappings()
        except ValueError as exc:
            self.status.setText(str(exc))
            return

        port = self.port.value()
        layer = self.layer.value()
        self.hud_delay_ms = self.hud_switch_delay.value()
        pov_delay_ms = self.pov_switch_delay.value()
        manual = self.mode.currentData()
        if manual or self.manual or pov_delay_ms != self.pov_delay_ms:
            self._switches = SpectatorSwitchDelay()
            self.control.observe(None)
        self.manual = manual
        self.pov_delay_ms = pov_delay_ms
        self.fill_roster.setEnabled(bool(self.source_tv_roster if manual else self.panorama_roster))
        sources = {name: source for name, source in mappings.items() if source}
        previous = self.manual_player.currentText()
        self.manual_player.clear()
        self.manual_player.addItems(list(sources))
        if previous in sources:
            self.manual_player.setCurrentText(previous)
        for widget in (self.manual_player, self.take):
            widget.setVisible(manual)
            widget.setEnabled(enabled and bool(sources))
        if save:
            self.settings.setValue('povVmix', json.dumps(dict(enabled=enabled, address=address,
                                   target=target, port=port, layer=layer, video=video,
                                   format=media_format, mappings=mappings, hudDelayMs=self.hud_delay_ms,
                                   povDelayMs=self.pov_delay_ms, manual=manual), ensure_ascii=False))
        if self.source != (video, media_format):
            self.source = video, media_format
            self.video_changed.emit(*self.source)
        self.control.configure(address, port, target, layer, sources, enabled)
        if enabled and manual:
            self.status.setText('Выберите игрока и нажмите «Показать POV».' if sources else
                                'Сопоставьте игрока со входом vMix и примените настройки.')
        if not enabled:
            self.status.setText('Источник видео сохранён.' if video else 'Переключение vMix выключено.')
