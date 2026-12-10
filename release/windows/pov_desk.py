"""Apply the approved POV desk design to the pinned offline release sources."""

from pathlib import Path
from shutil import copy2


def patch_pov_desk(package, replace_once):
    for filename in ('pov_camera_controls.py', 'pov_desk_theme.py', 'pov_nickname_picker.py', 'pov_lineup_board.py'):
        copy2(Path(__file__).with_name(filename), package)
    patch_native_sources(package, replace_once)
    patch_picker(package, replace_once)
    patch_publisher(package, replace_once)
    patch_desk(package, replace_once)


def patch_native_sources(package, replace_once):
    vmix = package / 'camera_vmix.py'
    replace_once(vmix, 'def virtual_source(info, *, verified=False):', '''def capture_source(info):
    kind = info.get('type', '').casefold()
    return (kind in {'capture', 'capturedevice', 'capture device', 'decklink', 'sdi'}
            and not info.get('virtual') and 'virtual_parent' not in info)


def virtual_copy_for(info, original):
    kind = info.get('type', '').casefold()
    if capture_source(original):
        return info.get('virtual') is not False and (kind == 'virtual' or (
            kind in {'capture', 'capturedevice', 'capture device', 'decklink', 'sdi'}
            and (info.get('virtual') is True or bool(info.get('virtual_parent')))))
    return (info.get('virtual') is not False and (kind == 'virtual' or kind in _BROWSER)
            and virtual_source(info))


def virtual_source(info, *, verified=False):''')
    replace_once(vmix, "        if entry.get('virtual', '').casefold() in ('true', 'false'):\n",
                 """        current_url = entry.get('currentUrl') or entry.get('browserCurrentUrl')
        if current_url:
            inputs[guid]['browser_current_url'] = current_url
        if entry.get('virtual', '').casefold() in ('true', 'false'):
""")
    replace_once(vmix, 'def _read_state(xml):', 'def _read_state(xml, *, protected_virtuals=None):')
    replace_once(vmix, '''        if entry.get('virtual', '').casefold() == 'true' or inputs[parent]['type'].casefold() in (
                'virtual', 'output', 'preview', 'multiview'):
            unknown.add(parent)
''', '''        if entry.get('virtual', '').casefold() == 'true' or inputs[parent]['type'].casefold() in (
                'virtual', 'output', 'preview', 'multiview'):
            source = (protected_virtuals or {}).get(parent)
            if (source in inputs and inputs[parent].get('virtual_parent', source) == source):
                children[parent].add(source)
            else:
                unknown.add(parent)
''')
    sync = package / 'camera_native_sync.py'
    replace_once(sync, 'from .camera_vmix import _read_state, browser_source, virtual_source',
                 'from .camera_vmix import _read_state, browser_source, capture_source, virtual_copy_for')
    replace_once(sync, "    caption: str = ''\n", "    caption: str = ''\n    source_kind: str = 'browser'\n")
    replace_once(sync, '''        if not browser_source(orig) or row.original_guid in parents:
            raise ValueError(f'Позиция {slot}: оригинал должен быть входом Web Browser.')
        if (copy.get('virtual') is False or not virtual_source(copy)
                or copy['type'].casefold() not in ('virtual', 'browser', 'webbrowser', 'web browser')):
''', '''        if row.source_kind == 'capture':
            if not capture_source(orig) or row.original_guid in parents:
                raise ValueError(f'Позиция {slot}: оригинал должен быть входом устройства захвата.')
        elif row.source_kind != 'browser' or not browser_source(orig) or row.original_guid in parents:
            raise ValueError(f'Позиция {slot}: оригинал должен быть входом Web Browser.')
        if not virtual_copy_for(copy, orig):
''')


def patch_picker(package, replace_once):
    picker = package / 'pop_input_picker.py'
    replace_once(picker, 'from .camera_vmix import browser_source, virtual_source',
                 'from .camera_vmix import browser_source, capture_source, virtual_copy_for, virtual_source')
    replace_once(picker, '    changed = Signal()\n',
                 '    changed = Signal()\n    original_selected = Signal(int, str)\n')
    replace_once(picker, '        self.state = None\n        self.rows = []',
                 '        self.state = None\n        self.capture = False\n        self.rows = []')
    replace_once(picker, 'Выбрать входы из vMix', 'Задать вручную')
    replace_once(picker, '    def _mode_changed(self):\n',
                 '''    def set_capture(self, capture):
        if self.capture != capture:
            self.capture = capture
            self._mode_changed()

    def _mode_changed(self):
''')
    replace_once(picker, '''        self.load.setVisible(self.custom)
        self.clear_catalog()
        if self.custom:
''', '''        self.load.setVisible(self.custom or self.capture)
        self.clear_catalog()
        if self.custom or self.capture:
''')
    replace_once(picker, '        self.note.setVisible(self.custom)\n',
                 '        self.note.setVisible(self.custom or self.capture)\n')
    replace_once(picker, '        if not self.custom:\n', '        if not (self.custom or self.capture):\n')
    replace_once(picker, '''        self.key = f'popInputSelection/{host}/{port}/{preset_key}'
        try:
''', '''        if not self.custom:
            self.note.setText('Прочитаны стандартные входы vMix.')
            self.changed.emit()
            return
        group = 'popCapturePairs' if self.capture else 'popInputSelection'
        self.key = f'{group}/{host}/{port}/{preset_key}'
        try:
''')
    replace_once(picker, '''        originals = [(g, info) for g, info in inputs if browser_source(info)]
        copies = [(g, info) for g, info in inputs if info.get('virtual') is not False and virtual_source(info)
                  and info['type'].casefold() in ('virtual', 'browser', 'webbrowser', 'web browser')]
''', '''        originals = [(g, info) for g, info in inputs if browser_source(info)
                     or (self.capture and capture_source(info))]
        copies = inputs
''')
    replace_once(picker, '''            self.rows.append((original, virtual))
            self._options(original, originals)
''', '''            self.rows.append((original, virtual))
            original.setAccessibleName(f'Оригинал для позиции {i + 1}')
            virtual.setAccessibleName(f'Виртуальный вход для позиции {i + 1}')
            self._options(original, originals)
''')
    replace_once(picker, '''        options = [(g, info) for g, info in self.copy_options
                   if source and g != source and self.parents.get(g, source) == source]
''', '''        options = [(g, info) for g, info in self.copy_options
                   if source and g != source and self.parents.get(g, source) == source
                   and virtual_copy_for(info, self.state.inputs[source])]
''')
    replace_once(picker, '''        self._copies(row, '', auto=True)
        self._selection()
''', '''        self._copies(row, '', auto=True)
        self._selection()
        if self.capture:
            self.original_selected.emit(row, self.rows[row][0].currentData())
''')
    replace_once(picker, '''        self.pairs = ()
        used = {}
''', '''        self.pairs = ()
        if self.capture:
            self.settings.setValue(self.key, json.dumps(
                [[combo.currentData() for combo in row] for row in self.rows]))
        used = {}
''')



def patch_publisher(package, replace_once):
    publisher = package / 'camera_vdo_publish.py'
    replace_once(publisher, '    initial_bank: dict | None = None\n',
                 '    initial_bank: dict | None = None\n    write_guard: object = None\n    protected_virtuals: dict | None = None\n')
    replace_once(publisher, '                          placeholder=None, view_height=0):',
                 '                          placeholder=None, view_height=0, write_guard=None, protected_virtuals=None):')
    replace_once(publisher, '                       placeholder=placeholder, view_height=view_height)\n',
                 '                       placeholder=placeholder, view_height=view_height,\n                       write_guard=write_guard, protected_virtuals=protected_virtuals)\n')
    replace_once(publisher, '                state = _read_state(payload)\n',
                 '                state = _read_state(payload, protected_virtuals=batch.protected_virtuals)\n')
    replace_once(publisher, '''        elif self._current(batch, row):
            rendered = camera_page(row.page, view_height=batch.view_height)
''', '''        elif batch.write_guard is not None and not batch.write_guard(state, row, navigated):
            self._report(batch, row, 'skip', 'Не удалось подтвердить безопасное обновление входа.')
        elif self._current(batch, row):
            rendered = camera_page(row.page, view_height=batch.view_height)
''')


def patch_desk(package, replace_once):
    remote = package / 'pov_remote.py'
    replace_once(remote, '    changed = Signal(object)', '    prepared = Signal(object)\n    changed = Signal(object)')
    replace_once(remote, '        self._set_snapshot(snapshot)', '''        roster = data.get('preparedRoster') if isinstance(data, dict) else None
        self.prepared.emit(roster if isinstance(roster, list) else [])
        self._set_snapshot(snapshot)''')
    replace_once(remote, '            self._set_snapshot(None)', '            self.prepared.emit([])\n            self._set_snapshot(None)')
    replace_once(remote, '    def stop(self):', '    def stop(self):\n        self.prepared.emit([])')
    desk = package / 'pop_roster_desk.py'
    replace_once(desk, '        self.remote.changed.connect(self._read)', '''        self.prepared_roster = QLabel()
        self.prepared_roster.setTextFormat(Qt.TextFormat.PlainText)
        self.prepared_roster.setWordWrap(True)
        room_layout.insertWidget(0, self.prepared_roster)
        self.remote.prepared.connect(self._show_prepared)
        self._show_prepared([])
        self.remote.changed.connect(self._read)''')
    replace_once(desk, 'QApplication, QComboBox, QDialog, QFormLayout, QGroupBox, QHBoxLayout,',
                 'QApplication, QBoxLayout, QComboBox, QDialog, QFormLayout, QFrame, QHBoxLayout,')
    replace_once(desk, 'from .camera_vdo_publish import VdoVmixPublisher',
                 'from .camera_vdo_publish import VdoVmixPublisher, camera_page')
    replace_once(desk, 'from .ui import STYLE', '''from .pov_camera_controls import CaptureSources, PovCameraControls
from .pov_desk_theme import PovDeskNotice, PovDeskTheme
from .pov_lineup_board import LineupBoard''')
    replace_once(desk, 'class RosterDesk(QWidget):', 'class RosterDesk(PovCameraControls, QWidget):')
    replace_once(desk, """        self.setStyleSheet(STYLE + '''
            QTableWidget { background: #192229; alternate-background-color: #202c34;
                color: #edf3f5; gridline-color: #35424c; selection-background-color: #31544a; }
            QHeaderView::section { background: #26323c; color: #dae5e9; padding: 5px; border: 0; }
        ''')
        self.resize(760, 800)
""", '''        self.resize(1110, 770)
        self._published_lineup = None
        self._last_confirmed_job = None
        self._capture_available = None, set()
        self._refresh_only = False
''')
    replace_once(desk, "        self.room_window.setWindowTitle('Камеры VDO.Ninja')\n",
                 "        self.room_window.setWindowTitle('Источники камер')\n")
    replace_once(desk, '''        room_layout = QVBoxLayout(self.room_window)
        resolution_row = QHBoxLayout()
''', '''        room_layout = QVBoxLayout(self.room_window)
        self.camera_source = QComboBox()
        self.camera_source.addItem('VDO.Ninja', 'vdo')
        self.camera_source.addItem('Устройство захвата', 'capture')
        saved_camera_source = settings.value('popCameraSource', 'vdo', type=str)
        self.camera_source.setCurrentIndex(max(0, self.camera_source.findData(saved_camera_source)))
        source_row = QFormLayout()
        source_row.addRow('Тип источника', self.camera_source)
        room_layout.addLayout(source_row)
        self.vdo_options = QWidget()
        vdo_layout = QVBoxLayout(self.vdo_options)
        vdo_layout.setContentsMargins(0, 0, 0, 0)
        room_layout.addWidget(self.vdo_options)
        resolution_row = QHBoxLayout()
''')
    replace_once(desk, '        room_layout.addLayout(resolution_row)\n',
                 '        vdo_layout.addLayout(resolution_row)\n')
    replace_once(desk, '''        room_layout.addWidget(self.room_panel.room_page)
        self.room_panel.room_page.setStyleSheet(self.room_panel.styleSheet())
''', '''        vdo_layout.addWidget(self.room_panel.room_page)
''')
    replace_once(desk, '''        heading = QLabel('Состав матча')
        heading.setObjectName('title')
''', '''        heading = QLabel('Deadlock POV Manager')
        heading.setObjectName('title')
''')
    replace_once(desk, '        title_bar.addWidget(updates)\n', '''        title_bar.addWidget(updates)
        self.theme = PovDeskTheme(self, title_bar)
''')
    replace_once(desk, '''        layout.addWidget(self.source)
        row = QHBoxLayout()
''', '''        source_panel, source_layout = self._desk_panel('Источник состава')
        stage_row = QHBoxLayout()
        self.prepare_step = QPushButton('1. Подготовка камер')
        self.match_step = QPushButton('2. Текущий матч')
        for button in (self.prepare_step, self.match_step):
            button.setCheckable(True)
            stage_row.addWidget(button)
        stage_row.addStretch()
        layout.addLayout(stage_row)
        self.lineup_board = LineupBoard(self)
        self.lineup_board.setToolTip('Выберите две позиции, чтобы поменять игроков местами.')
        self.lineup_board.changed.connect(self._read)
        columns = QHBoxLayout()
        columns.addWidget(self.lineup_board, 2)
        work_area = QVBoxLayout()
        columns.addLayout(work_area, 5)
        self.prepared_names = ()

        self.match_workspace = QWidget()
        match_layout = QVBoxLayout(self.match_workspace)
        match_layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(source_panel)
        layout.addLayout(columns, 1)
        work_area.addWidget(self.match_workspace, 1)
        self.room_window.setParent(self)
        self.room_window.setWindowFlags(Qt.WindowType.Widget)
        work_area.addWidget(self.room_window, 1)
        row = QHBoxLayout()
        row.addWidget(self.source)
''')
    replace_once(desk, '        layout.addLayout(row)\n', '        source_layout.addLayout(row)\n')
    replace_once(desk, '''        layout.addWidget(self.remote_status)
        layout.addWidget(self.source_tv.status)
        self.order_info = QLabel()
''', '''        self.remote_status.setObjectName('povStatus')
        self.source_tv.status.setObjectName('povStatus')
        source_layout.addWidget(self.remote_status)
        source_layout.addWidget(self.source_tv.status)
        dashboard = QHBoxLayout()
        dashboard.setSpacing(12)
        match_layout.addLayout(dashboard, 1)
        roster, roster_layout = self._desk_panel('Состав матча')
        dashboard.addWidget(roster, 1)
        self.order_info = QLabel()
        self.order_info.setObjectName('povStatus')
''')
    replace_once(desk, '        layout.addWidget(self.order_info)\n', '''        roster_layout.addWidget(self.order_info)
        self.roster_action = PovDeskNotice()
        self.result = PovDeskNotice()
        roster_layout.addWidget(self.roster_action)
        roster_layout.addWidget(self.result)
''')
    replace_once(desk, """        self.table.setHorizontalHeaderLabels(['Позиция', 'Игрок', 'Оригинал', 'Virtual Input', 'Камера VDO'])
""", """        self.table.setAccessibleName('Состав матча')
        self.table.setHorizontalHeaderLabels(['Позиция', 'Игрок', 'Оригинал', 'Виртуальный вход', 'Камера'])
        self.table.verticalHeader().setDefaultSectionSize(30)
""")
    replace_once(desk, '''        layout.addWidget(self.table, 1)
        vmix = QGroupBox('vMix · Web Controller')
        controls = QHBoxLayout(vmix)
''', '''        vmix, vmix_layout = self._desk_panel('vMix · Web Controller')
        vmix.setMinimumWidth(278)
        vmix.setMaximumWidth(324)
        dashboard.addWidget(vmix)
        controls = QHBoxLayout()
        vmix_layout.addLayout(controls)
''')
    replace_once(desk, '''        self.preview = QPushButton('Камеры до матча')
        controls.addWidget(self.preview)
        controls.addWidget(self.apply)
        self.picker = InputPicker(settings, self.table, self.host, self.port)
        layout.addWidget(self.picker)
        layout.addWidget(vmix)
''', '''        self.preview = QPushButton('Обновить камеры')
        vmix_layout.addWidget(self.apply)
        self.lineup_board.layout().addWidget(self.preview, 9, 0, 1, 2)
        self.picker = InputPicker(settings, self.table, self.host, self.port)
        self.capture_sources = CaptureSources(self, QWidget())
        room_layout.addWidget(self.capture_sources.widget)
        roster_layout.addWidget(self.picker)
        roster_layout.addWidget(self.table, 1)
        self.room_button = QPushButton('Источники камер')
        self.room_button.clicked.connect(self._open_camera_sources)
        self.tournament_button = QPushButton('Ники игроков')
        self.tournament_button.clicked.connect(self.tournament.show)
        vmix_layout.addWidget(self.room_button)
        vmix_layout.addWidget(self.tournament_button)
''')
    replace_once(desk, '        layout.addWidget(self.preview_hint)\n',
                 "        self.preview_hint.setObjectName('povStatus')\n        vmix_layout.addWidget(self.preview_hint)\n")
    replace_once(desk, '''        backgrounds = QHBoxLayout()
        backgrounds.addWidget(self.placeholder, 1)
        backgrounds.addWidget(self.no_camera)
        layout.addLayout(backgrounds)
''', '''        placeholder_layout = self.placeholder.layout()
        placeholder_layout.setDirection(QBoxLayout.Direction.TopToBottom)
        vmix_layout.addWidget(self.placeholder)
        vmix_layout.addWidget(self.no_camera)
''')
    replace_once(desk, '''        self.result = QLabel()
        self.result.setWordWrap(True)
        self.result.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.result)

        footer = QHBoxLayout()
        self.copy = QPushButton('Копировать URL для Companion')
        self.room_button = QPushButton('Камеры VDO.Ninja…')
        self.room_button.clicked.connect(self.room_window.show)
        self.tournament_button = QPushButton('Турнирные ники…')
        self.tournament_button.clicked.connect(self.tournament.show)
''', '''        footer = QHBoxLayout()
        self.copy = QPushButton('Копировать URL для Companion')
''')
    replace_once(desk, '''        footer.addWidget(self.room_button)
        footer.addWidget(self.tournament_button)
        footer.addStretch()
        footer.addWidget(self.network_button)
        layout.addLayout(footer)
''', '''        footer.addStretch()
        roster_layout.addLayout(footer)
        vmix_layout.addWidget(self.network_button)
''')
    replace_once(desk, '        form = QFormLayout(network_panel)\n',
                 '        form = QFormLayout(network_panel)\n        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapAllRows)\n')
    replace_once(desk, '''        layout.addWidget(network_panel)
''', '''        vmix_layout.addWidget(network_panel)
        vmix_layout.addStretch()
''')
    replace_once(desk, '        layout.addWidget(self.api_status)\n',
                 "        self.api_status.setObjectName('povStatus')\n        roster_layout.addWidget(self.api_status)\n")
    replace_once(desk, '        self.picker.changed.connect(self._buttons)\n', '''        self.picker.changed.connect(self._picker_changed)
        self.picker.original_selected.connect(self.capture_sources.select_original)
        self.camera_source.currentIndexChanged.connect(self._camera_source_changed)
''')
    replace_once(desk, '''        self._source_changed()
        self._start_api()

    def _source_changed''', '''        self._source_changed()
        self._start_api()
        self._camera_source_changed()
        self.prepare_step.clicked.connect(lambda: self._set_work_step(False))
        self.match_step.clicked.connect(lambda: self._set_work_step(True))
        self._set_work_step(False)

    def _show_prepared(self, roster):
        sides = {2: [], 3: []}
        for player in roster:
            if isinstance(player, dict) and player.get('side') in sides and isinstance(player.get('name'), str):
                sides[player['side']].append(player['name'])
        self.prepared_names = tuple(name for side in sides.values() for name in (side + [''] * 6)[:6])
        names = {}
        for row in roster:
            if isinstance(row, dict) and isinstance(row.get('name'), str):
                names.setdefault(str(row.get('team') or ''), []).append(row['name'])
        self.prepared_roster.setText('\u0421\u043e\u0441\u0442\u0430\u0432 \u0438\u0437 HUD: ' + (' | '.join(team + ': ' + ', '.join(players) for team, players in names.items()) if names else '\u043e\u0436\u0438\u0434\u0430\u0435\u043c \u0442\u0443\u0440\u043d\u0438\u0440'))

        if hasattr(self, 'capture_sources') and not self.names:
            self._read()

    def _set_work_step(self, match):
        self.prepare_step.setChecked(not match)
        self.match_step.setChecked(match)
        self.room_window.setVisible(not match)
        self.match_workspace.setVisible(match)

    @staticmethod
    def _desk_panel(title):
        frame = QFrame()
        frame.setObjectName('povPanel')
        layout = QVBoxLayout(frame)
        layout.setContentsMargins(13, 12, 13, 12)
        heading = QLabel(title)
        heading.setObjectName('section')
        layout.addWidget(heading)
        return frame, layout

    def _source_changed''')
    replace_once(desk, '        if (match_id, names) != (self.match_id, self.names):', """        packet = self.remote.snapshot if self.source.currentData() == 'remote' else None
        observed = getattr(packet, 'observed', None)
        on_camera = names[observed - 1] if names and type(observed) is int and 1 <= observed <= len(names) else ''
        self.lineup_board.set_observed(on_camera, getattr(packet, 'roster', None))
        if names:
            self.lineup_board.update_source((self.connected_to, match_id, 'live'), names)
            names = self.lineup_board.order
        else:
            planned = self.prepared_names if self.connected_to and self.source.currentData() == 'remote' else ()
            self.lineup_board.update_source((self.connected_to, match_id, 'prepared'), planned)
        if self.capture_mode:
            self.capture_sources.render()
        if (match_id, names) != (self.match_id, self.names):""")
    replace_once(desk, '        busy = self.job is not None', """        busy = self.job is not None
        self.lineup_board.set_busy(busy)""")
    replace_once(desk, '        return tuple(CameraMatch(g.page, g.label) for g in guests', """        order = {name.casefold(): index for index, name in enumerate(self.lineup_board.order) if name}
        guests = sorted(guests, key=lambda guest: order.get((guest.label or '').casefold(), 12))
        return tuple(CameraMatch(g.page, g.label) for g in guests""")
    replace_once(desk, '''                    self.sync.identify_match(match_id)
            else:
''', '''                    self.sync.identify_match(match_id)
                if self._published_lineup is not None:
                    self._published_lineup.match_id = match_id
                    self._last_confirmed_job = self._current_job()[0], match_id, names
            else:
                self._published_lineup = None
                self._capture_available = None, set()
''')
    replace_once(desk, '        self._preview_button_state()\n\n    def _start_api(self):',
                 '''        self._preview_button_state()
        self._roster_action_state()

    def _roster_action_state(self):
        if self.job is not None or not self.names:
            self.roster_action.clear()
            return
        current = self._current_job()
        source = self.source.currentData(), self.address.text().strip()
        lineup = self._published_lineup
        last = self._last_confirmed_job
        if source != self.connected_to:
            message = 'Нажмите «Подключиться», чтобы загрузить состав по указанному адресу или Match ID.'
        elif self.picker.state is None and (self.capture_mode or self.picker.custom):
            message = ('Обновите список входов vMix в «Источники камер».'
                       if self.capture_mode else 'Нажмите «Обновить список», чтобы загрузить входы vMix.')
        elif not self.capture_mode and self.picker.custom and not self.picker.pairs:
            message = 'Укажите оригинал и виртуальный вход для каждой позиции.'
        elif lineup and (lineup.endpoint, lineup.match_id, lineup.names) == current:
            message = ''
        elif last is not None and last[0] == current[0] and last != current:
            message = 'Состав изменился. Нажмите «Применить к vMix».'
        else:
            message = 'Чтобы применить текущий состав, нажмите «Применить к vMix».'
        self.roster_action.setText(message)

    def _start_api(self):''')
    replace_once(desk, '        selection_ok = not self.picker.custom or bool(self.picker.pairs)\n',
                 '''        selection_ok = (self.picker.state is not None if self.capture_mode
                        else not self.picker.custom or bool(self.picker.pairs))
''')
    replace_once(desk, '        self.preview_hint.setVisible(bool(reason))\n', '''        readiness_shown = self.names and not self.job and self._published_lineup is None and not self.capture_mode
        self.preview_hint.setVisible(bool(reason) and not readiness_shown)
''')
    replace_once(desk, '''        if self.names:
            return 'Состав матча уже загружен. Нажмите «Применить к vMix», чтобы использовать его порядок.'
        if self.room_import.room is None:
            return 'Подключите комнату через «Камеры VDO.Ninja…».'
''', '''        if self.names:
            return self._refresh_unavailable()
        if self.capture_mode:
            return 'Подключите состав матча, чтобы назначить устройства захвата.'
        if self.room_import.room is None:
            return 'Подключите комнату через «Источники камер».'
''')
    replace_once(desk, """        self.preview.setToolTip(reason or 'Заполнить первые позиции вебками из VDO.Ninja.')
""", """        self.preview.setToolTip(reason or ('Добавить новые камеры на свободные позиции.'
                                          if self.names else 'Заполнить первые позиции вебками из VDO.Ninja.'))
""")
    replace_once(desk, '''    def _camera_matches(self):
        if self.room_import.fresh:
''', '''    def _camera_matches(self):
        if self.capture_mode:
            state = self.picker.state
            if state is None:
                endpoint, available = self._capture_available
                available = available if endpoint == self._current_job()[0] else set()
                return tuple(CameraMatch('', 'Без вебки · вручную', True) if name in self._manual_missing
                             else CameraMatch('', 'Проверяем входы vMix', name not in available)
                             for name in self.names)
            assignments = self.capture_sources.assignments()
            return tuple(CameraMatch('', 'Без вебки · вручную', True) if name in self._manual_missing
                         else CameraMatch('', 'Устройство захвата') if assignments.get(name, '') in state.inputs
                         else CameraMatch('', 'Без вебки', True) for name in self.names)
        if self.room_import.fresh:
''')
    replace_once(desk, '''        if self.room_import.fresh:
            self._detected_missing = {name for name, row in zip(self.names, matches)
''', '''        if self.capture_mode and self.picker.state is not None:
            self._capture_available = self._current_job()[0], {
                name for name, row in zip(self.names, matches) if not row.missing
            }
        if self.capture_mode or self.room_import.fresh:
            self._detected_missing = {name for name, row in zip(self.names, matches)
''')
    replace_once(desk, '''        else:
            names = tuple(row.label for row in self._preview_cameras()[:12])
            cameras = ('Вебка подключена',) * len(names)
''', '''        else:
            names = () if self.capture_mode else tuple(row.label for row in self._preview_cameras()[:12])
            cameras = ('Вебка подключена',) * len(names)
        if self.capture_mode:
            self.capture_sources.render()
''')
    replace_once(desk, '''    def _endpoint_changed(self, *_):
        if self._applied_missing:
''', '''    def _endpoint_changed(self, *_):
        self._published_lineup = None
        if self.capture_mode:
            self._capture_available = None, set()
        if self._applied_missing or self.capture_mode:
''')
    replace_once(desk, '''            self._show_camera_matches()

    def _mark_no_camera(self, checked):
''', '''            self._show_camera_matches()
        self._buttons()

    def _mark_no_camera(self, checked):
''')
    replace_once(desk, '''        if self.preview.isEnabled():
            matches = self._preview_cameras()[:12]
''', '''        if self.preview.isEnabled():
            if self.names:
                self._refresh_match_cameras()
                return
            matches = self._preview_cameras()[:12]
''')
    replace_once(desk, '        self._preview_job = preview\n', '''        self._preview_job = preview
        self._published_lineup = None
''')
    replace_once(desk, '''        endpoint, match, _ = self.job
        if self.picker.custom:
''', '''        if self.capture_mode:
            self._start_capture_apply()
            return
        endpoint, match, _ = self.job
        if self.picker.custom:
''')
    replace_once(desk, '            preset = self.picker.state.preset if self.picker.custom else self.setup.preset\n',
                 '            preset = self.picker.state.preset if (self.capture_mode or self.picker.custom) else self.setup.preset\n')
    replace_once(desk, '''        if not ok:
            self._done(message)
        elif not any(self._camera_pages):
''', '''        if ok:
            self._record_lineup(self.sync.receipt)
        if not ok:
            self._done(message)
        elif not any(self._camera_pages):
''')
    replace_once(desk, '            if self._room_generation is not None:\n',
                 '            if self._room_generation is not None and not self.capture_mode:\n')
    replace_once(desk, '''            if self.names[slot] in self._manual_missing:
                return page == self._placeholder_page
''', '''            if self.capture_mode or self.names[slot] in self._manual_missing:
                return page == self._placeholder_page and self._camera_matches()[slot].missing
''')
    replace_once(desk, '''        name = self.names[self._camera_slots[number]]
        if page == self._placeholder_page:
            self._applied_missing.add(name)
        else:
            self._applied_missing.discard(name)
''', '''        slot = self._camera_slots[number]
        name = self.names[slot]
        lineup = self._published_lineup
        if not self._refresh_only and page == self._placeholder_page:
            self._applied_missing.add(name)
            if lineup:
                lineup.placeholders[slot] = camera_page(page, view_height=self.vdo_resolution.currentData())
        else:
            self._applied_missing.discard(name)
            if lineup:
                lineup.placeholders.pop(slot, None)
''')
    replace_once(desk, '''        if self._preview_job:
            self._finish_apply(f'Вебки до матча:''', '''        if self._refresh_only:
            detail = f' {self._refresh_error}' if self._refresh_error else ''
            self._done(f'Новых камер: {self._uploaded}. {message}{detail}')
        elif self._preview_job:
            self._finish_apply(f'Вебки до матча:''')
    replace_once(desk, '''        self.job = None
        self._preview_job = ()
        self.peers.set_claims''', '''        self.job = None
        self._preview_job = ()
        self._refresh_only = False
        self.peers.set_claims''')

    tournament = package / 'pop_tournament.py'
    replace_once(tournament, "self.setWindowTitle('Турнирные ники')", "self.setWindowTitle('Ники игроков')")
    replace_once(tournament, 'from .hud_nicknames import normalize_name',
                 'from .hud_nicknames import normalize_name\nfrom .pov_nickname_picker import TournamentNicknamePicker')
    replace_once(tournament, '            choice = QComboBox()\n',
                 '            choice = TournamentNicknamePicker(dialog)\n')
    replace_once(tournament, "            form.addRow(f'{slot} · {name}', choice)\n",
                 "            choice.enable_search()\n            form.addRow(f'{slot} · {name}', choice)\n")
    replace_once(desk, 'Турнирные ники → Сопоставить игроков', 'Ники игроков → Сопоставить игроков')
