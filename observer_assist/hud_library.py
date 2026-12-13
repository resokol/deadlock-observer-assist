"""Qt controls for choosing, importing, and configuring browser overlays."""

import json
from pathlib import Path
from urllib.parse import urlencode

from .hud_switch import HudElementSwitch
from PySide6.QtCore import QSignalBlocker, Qt, QTimer, QUrl, Signal, QSize
from PySide6.QtGui import QColor, QDesktopServices, QIcon, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QApplication, QBoxLayout, QCheckBox, QColorDialog, QComboBox, QDialog, QDialogButtonBox, QFileDialog,
    QGroupBox, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMessageBox, QPushButton,
    QScrollArea, QSlider, QSpinBox, QTableWidget, QTableWidgetItem,
    QVBoxLayout, QWidget, QListWidget, QListWidgetItem, QTabWidget, QFormLayout,
)

from .hud_desktop import (
    OBS_CAPTURE_SIZES, ObsCaptureWindow, TelemetryInspector, screen_by_id, screen_id,
)
from .hud_nicknames import MAX_ALIASES, MAX_DISPLAY_NAME, MAX_PLAYER_NAME, clean_aliases, roster_names
from .hud_parts import STOCK_PARTS
from .hud_packages import DEFAULT_ID, is_battle_report_id
from .i18n_qt import USER_TEXT_ROLE, ui_text


class HudLibrary(QGroupBox):
    studio_requested = Signal(object)
    desktop_monitor_changed = Signal(str)
    visibility_saved = Signal()
    text_preview_changed = Signal()
    active_changed = Signal(str)

    def __init__(self, packages, settings, start_server):
        super().__init__('Кастомные HUD')
        self.packages = packages
        self.settings = settings
        self.start_server = start_server
        self.explicit_team_names = set()
        self._telemetry_inspector = None
        self._obs_capture = None
        self.nickname_scale_action = None
        try:
            self.player_aliases = clean_aliases(json.loads(settings.value('hudPlayerAliases', '{}', type=str)))
        except ValueError:
            self.player_aliases = {}
        self.setAcceptDrops(True)

        layout = QVBoxLayout(self)
        layout.setSpacing(8)
        advanced=QWidget()
        advanced_layout=QVBoxLayout(advanced)
        advanced_layout.setContentsMargins(0,0,0,0)
        advanced_layout.setSpacing(8)
        studio = QHBoxLayout()
        self.create_hud = QPushButton('Создать HUD')
        self.create_hud.setObjectName('primary')
        self.create_hud.clicked.connect(lambda: self.studio_requested.emit(None))
        self.edit_layout = QPushButton('Редактор макета HUD')
        self.edit_layout.clicked.connect(lambda: self.studio_requested.emit(self.selector.currentData()))
        studio.addWidget(self.edit_layout)
        aliases = QPushButton('Эфирные ники…')
        aliases.clicked.connect(self.edit_player_aliases)
        studio.addWidget(aliases)
        studio.addStretch()
        advanced_layout.addLayout(studio)
        picker = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self.picker_row=picker
        label = QLabel('&Активный HUD')
        self.selector = QComboBox()
        self.selector.setProperty('i18nUserData', True)
        self.selector.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.selector.setMinimumContentsLength(16)
        label.setBuddy(self.selector)
        self.selector.setAccessibleName('Активный HUD')
        # The combo remains the canonical package selector for existing callers.
        label.hide()
        self.selector.hide()
        picker.addStretch(1)
        self.import_button = QPushButton('Импорт ZIP…')
        self.import_button.clicked.connect(self._select_zip)
        picker.addWidget(self.create_hud)
        picker.addWidget(self.import_button)
        picker.insertWidget(0, QLabel('Библиотека HUD'))
        layout.addLayout(picker)
        self.cards = QListWidget()
        self.cards.setObjectName('hudCards')
        self.cards.setViewMode(QListWidget.ViewMode.IconMode)
        self.cards.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.cards.setMovement(QListWidget.Movement.Static)
        self.cards.setSpacing(10)
        self.cards.setIconSize(QSize(218,124))
        self.cards.setGridSize(QSize(240,166))
        self.cards.setMinimumHeight(178)
        self.cards.setMaximumHeight(355)
        self.cards.currentItemChanged.connect(self._select_card)
        layout.addWidget(self.cards)

        self.monitor = None
        self.monitor_pending = settings.value('showHudMonitor', True, type=bool)
        self.monitor_source = QComboBox()
        self.monitor_source.addItem('Эфирный HUD', False)
        self.monitor_source.addItem('Тестовые данные', True)
        self.monitor_source.currentIndexChanged.connect(self._refresh_monitor)
        self.monitor_button = QPushButton('Монитор HUD')
        self.monitor_button.setCheckable(True)
        self.monitor_button.toggled.connect(self._toggle_monitor)
        self.monitor_layout = QVBoxLayout();self.monitor_layout.setContentsMargins(0,0,0,0)
        self.monitor_row = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self.monitor_host=QWidget();self.monitor_host.setLayout(self.monitor_layout)
        self.monitor_hint=QLabel('Эфирный режим: до начала матча окно прозрачное. Для проверки выберите тестовые данные.')
        self.monitor_hint.setObjectName('subtle');self.monitor_hint.setWordWrap(True)
        self.monitor_host.hide()
        self.monitor_row.addWidget(self.monitor_host, 3)
        output_controls = QVBoxLayout()
        output_controls.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.monitor_row.addLayout(output_controls, 1)
        layout.addLayout(self.monitor_row)
        self.monitor_source.setCurrentIndex(1)

        actions = QBoxLayout(QBoxLayout.Direction.TopToBottom)
        self.monitor_actions = actions
        actions.addWidget(self.monitor_button)
        actions.addWidget(self.monitor_source)
        self.preview = QPushButton('Предпросмотр')
        self.preview.clicked.connect(self._preview)
        self.copy_obs = QPushButton('Копировать URL OBS / vMix')
        self.copy_obs.clicked.connect(self._copy_broadcast)
        self.edit = QPushButton('Настроить элементы…')
        self.edit.clicked.connect(self._configure)
        self.remove = QPushButton('Удалить…')
        self.remove.clicked.connect(self._remove)
        for button in (self.preview, self.edit):
            actions.addWidget(button)
        output_controls.addLayout(actions)
        self.broadcast_route = QComboBox()
        self.broadcast_route.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.broadcast_route.setMinimumContentsLength(10)
        self.broadcast_route.addItem('HUD', '/hud/')
        from .observer_graphics import PANELS
        for route, (shortcut, title) in PANELS.items():
            self.broadcast_route.addItem(f'{shortcut} / {title}', route)
        self.copy_obs.setObjectName('primary')
        output_link=QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self.output_link=output_link
        output_link.addWidget(self.broadcast_route,1)
        output_link.addWidget(self.copy_obs)
        output_controls.addLayout(output_link)
        advanced_layout.addWidget(self.remove)

        variant_row = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self.variant_row=variant_row
        self.variant_text = QLabel('Вариант')
        self.variants = QComboBox()
        self.variants.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.variants.setMinimumContentsLength(10)
        self.variants.setAccessibleName('Вариант HUD')
        self.variants.currentIndexChanged.connect(self._change_variant)
        self.variant_text.setBuddy(self.variants)
        self.variant_url = QPushButton('Ссылка варианта')
        self.variant_url.clicked.connect(self._copy_variant)
        for widget in (self.variant_text, self.variants, self.variant_url):
            variant_row.addWidget(widget)
        variant_row.addStretch()
        self.export = QPushButton('Экспорт шаблона…')
        self.export.clicked.connect(self._export_template)
        advanced_layout.addWidget(self.export)
        layout.addLayout(variant_row)
        self.live_telemetry = QPushButton('Открыть живую телеметрию')
        self.live_telemetry.setToolTip('Интерактивное окно с актуальными данными. Оверлей игры остаётся прозрачным для мыши.')
        self.live_telemetry.clicked.connect(self._show_telemetry_inspector)
        advanced_layout.addWidget(self.live_telemetry)
        self.stock_battle = QPushButton('Новая стандартная копия HUD')
        self.stock_battle.setToolTip('Добавляет актуальную Боевую сводку со всеми вариантами, не изменяя существующий HUD.')
        self.stock_battle.clicked.connect(self._install_standard_battle_report)
        advanced_layout.addWidget(self.stock_battle)

        self.obs_capture = QPushButton('Открыть HUD оверлей')
        self.obs_capture.setToolTip('В OBS добавьте «Захват окна» → Deadlock HUD — OBS Capture. Выберите современный метод захвата Windows (WGC). Прозрачность встроена; фильтры не нужны. Не сворачивайте окно.')
        self.obs_capture.clicked.connect(self._toggle_obs_capture)
        self.obs_source=QComboBox()
        self.obs_source.addItem('OBS: авто (тест → эфир)',False);self.obs_source.addItem('OBS: тестовые данные',True)
        self.obs_source.currentIndexChanged.connect(self._change_obs_source)
        capture_row = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self.capture_row=capture_row
        size_label = QLabel('Размер захвата')
        self.obs_size = QComboBox()
        self.obs_size.setAccessibleName('Размер захвата')
        for width, height in OBS_CAPTURE_SIZES:
            self.obs_size.addItem(f'{width} × {height}', f'{width}x{height}')
        self.obs_size.setCurrentIndex(max(0, self.obs_size.findData(
            settings.value('obsCapture/size', '1280x720', type=str))))
        size_label.setBuddy(self.obs_size)
        self.obs_size.currentIndexChanged.connect(self._change_obs_size)
        for widget in (size_label, self.obs_size):
            capture_row.addWidget(widget)
        capture_row.addWidget(self.obs_source)
        capture_row.addStretch()
        capture_row.addWidget(self.obs_capture)
        layout.addLayout(capture_row)

        self.desktop_overlay = HudElementSwitch('Оверлей на рабочем столе')
        self.desktop_overlay.setToolTip('Показывает HUD поверх игры. В OBS выберите «Захват экрана» для этого монитора.')

        monitor_row = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self.desktop_monitor_row=monitor_row
        monitor_row.addWidget(self.desktop_overlay)
        monitor_label = QLabel('&Экран оверлея')
        self.desktop_monitor = QComboBox()
        self.desktop_monitor.setAccessibleName('Экран оверлея')
        self.desktop_monitor.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.desktop_monitor.setMinimumContentsLength(20)
        monitor_label.setBuddy(self.desktop_monitor)
        monitor_row.addWidget(monitor_label)
        monitor_row.addWidget(self.desktop_monitor, 1)
        layout.addLayout(monitor_row)
        app = QApplication.instance()
        app.screenAdded.connect(self._refresh_monitors)
        app.screenRemoved.connect(self._refresh_monitors)
        self._refresh_monitors()
        self.desktop_monitor.currentIndexChanged.connect(self._change_monitor)

        opacity_row = QHBoxLayout()
        opacity_label = QLabel('&Непрозрачность HUD')
        self.opacity = QSlider(Qt.Orientation.Horizontal)
        self.opacity.setRange(0, 100)
        self.opacity.setPageStep(10)
        self.opacity.setAccessibleName('Непрозрачность HUD')
        opacity_label.setBuddy(self.opacity)
        self.opacity_value = QLabel()
        self.opacity_value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.opacity_value.setMinimumWidth(self.opacity_value.fontMetrics().horizontalAdvance('100 %'))
        opacity_row.addWidget(opacity_label)
        opacity_row.addWidget(self.opacity, 1)
        opacity_row.addWidget(self.opacity_value)
        layout.addLayout(opacity_row)
        self.opacity.setValue(settings.value('hudOpacity', 100, type=int))
        self.opacity.valueChanged.connect(self._change_opacity)
        self._change_opacity(self.opacity.value())

        self.package_identity = QLabel()
        self.package_identity.setProperty('i18nUserData', True)
        self.package_identity.setTextFormat(Qt.TextFormat.PlainText)
        self.package_identity.setObjectName('subtle')
        self.package_identity.setWordWrap(True)
        layout.addWidget(self.package_identity)
        self.advanced_toggle=QPushButton('Шаблоны, редактор и обслуживание…')
        self.advanced_toggle.setCheckable(True)
        self.advanced_toggle.toggled.connect(advanced.setVisible)
        advanced.hide()
        layout.addWidget(self.advanced_toggle)
        layout.addWidget(advanced)
        self.message = QLabel()
        self.message.setTextFormat(Qt.TextFormat.PlainText)
        self.message.setObjectName('subtle')
        self.message.setWordWrap(True)
        layout.addWidget(self.message)
        for package in self.packages.all():
            self._load_settings(package)
        self.selector.currentIndexChanged.connect(self._activate)
        self._refresh(settings.value('activeHud', DEFAULT_ID, type=str))
        if self.packages.unreadable:
            self.show_message('Пропущены повреждённые HUD: ' + ', '.join(self.packages.unreadable))

    def show_message(self, message, *, user_data=False):
        self.message.setProperty('i18nUserData', user_data)
        self.message.setText(message)
        self.message.setVisible(bool(message))

    def edit_player_aliases(self):
        try:
            server = self.start_server()
        except OSError:
            server = None
        names = roster_names(server.telemetry) if server is not None else ()
        dialog = PlayerAliasesDialog(names, self.player_aliases, self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        self.player_aliases = dialog.aliases
        self.settings.setValue('hudPlayerAliases', json.dumps(self.player_aliases, ensure_ascii=False))
        if server is not None:
            server.set_player_aliases(self.player_aliases)
        self.show_message('Эфирные ники сохранены.')

    def _change_opacity(self, percent):
        self.packages.opacity = percent
        self.settings.setValue('hudOpacity', percent)
        self.opacity_value.setText(f'{percent} %')

    def _refresh_monitors(self):
        selected = self.settings.value('desktopHudMonitor', '', type=str)
        chooser = self.desktop_monitor
        chooser.blockSignals(True)
        chooser.clear()
        chooser.addItem('Автоматически', '')
        screens = QApplication.screens()
        selected_screen = screen_by_id(screens, selected)
        for index, screen in enumerate(screens, start=1):
            size = screen.geometry().size()
            name = screen.model().strip() or screen.name().removeprefix('\\\\.\\')
            label = f'{index}. {name} · {size.width()} × {size.height()}'
            chooser.addItem(label, selected if screen == selected_screen else screen_id(screen))
        current = chooser.findData(selected)
        if current < 0:
            chooser.addItem('Выбранный экран отключён', selected)
            current = chooser.count() - 1
        chooser.setCurrentIndex(current)
        chooser.blockSignals(False)

    def _change_monitor(self):
        monitor = self.desktop_monitor.currentData() or ''
        self.settings.setValue('desktopHudMonitor', monitor)
        self.desktop_monitor_changed.emit(monitor)

    def _refresh(self, active):
        self.selector.blockSignals(True)
        self.selector.clear()
        for package in self.packages.all():
            # Materialize legacy defaults once for every existing HUD, before
            # edits to an active HUD can change those shared legacy settings.
            self.save_native_options(package.id,self.native_options(package.id))
            self.selector.addItem(package.name, package.id)
        index = self.selector.findData(active)
        self.selector.setCurrentIndex(max(0, index))
        self.selector.blockSignals(False)
        self._refresh_cards()
        self._activate()
        self._resize_cards()

    def _refresh_cards(self):
        if not hasattr(self, 'cards'):return
        with QSignalBlocker(self.cards):
            self.cards.clear()
            for package in self.packages.all():
                item=QListWidgetItem(package.name)
                item.setData(Qt.ItemDataRole.UserRole,package.id)
                item.setToolTip(f'{package.name} · {package.author} · {package.version}')
                picture=Path(__file__).with_name('assets')/('hud-preview-'+package.id+'.png')
                if picture.is_file():item.setIcon(QIcon(str(picture)))
                self.cards.addItem(item)
                if package.id==self.selector.currentData():self.cards.setCurrentItem(item)
    def _resize_cards(self):
        if not hasattr(self,'cards'):return
        columns=max(1,(self.cards.viewport().width()-12)//self.cards.gridSize().width())
        rows=max(1,(self.cards.count()+columns-1)//columns)
        self.cards.setFixedHeight(min(3,rows)*self.cards.gridSize().height()+24)

    def _select_card(self,item,previous):
        if item is not None:
            self.selector.setCurrentIndex(self.selector.findData(item.data(Qt.ItemDataRole.UserRole)))

    def _activate(self):
        if hasattr(self,'cards'):
            with QSignalBlocker(self.cards):
                for i in range(self.cards.count()):
                    if self.cards.item(i).data(Qt.ItemDataRole.UserRole)==self.selector.currentData():
                        self.cards.setCurrentRow(i)
                        break
        package = self.packages.get(self.selector.currentData())
        if package is None:
            return
        self.packages.activate(package.id)
        self.settings.setValue('activeHud', package.id)
        self.edit.setEnabled(bool(package.fields))
        studio = 'studio.json' in package.files
        self.edit_layout.setEnabled(studio or bool(package.source_files))
        self.edit_layout.setToolTip('Открыть визуальный редактор' if studio else
                                    'Открыть исходники HTML, CSS и JavaScript' if package.source_files else
                                    'Встроенный HUD можно экспортировать как шаблон и импортировать копию.')
        self.remove.setEnabled(not package.built_in)
        with QSignalBlocker(self.variants):
            self.variants.clear()
            self.variants.addItem('Основной', '')
            labels = {'minimap': 'Миникарта', 'center-vitals': 'Здоровье и выносливость над способностями'}
            for variant in package.variants:
                title = labels.get(variant, variant) if is_battle_report_id(package.id) else variant
                self.variants.addItem(title, variant)
                if title == variant:
                    self.variants.setItemData(self.variants.count()-1, True, USER_TEXT_ROLE)
            active = self.packages.active(package.id)
            self.variants.setCurrentIndex(max(0, self.variants.findData(active.get('variant', ''))))
        for widget in (self.variant_text, self.variants, self.variant_url):
            widget.setVisible(bool(package.variants))
        self._refresh_variant_tools()
        self.stock_battle.setVisible(is_battle_report_id(package.id))
        self.package_identity.setText(f'{package.name} · {package.version}')
        self._refresh_monitor()
        self.show_message('')
        self.active_changed.emit(package.id)


    def _change_variant(self):
        package_id = self.selector.currentData()
        variant = self.variants.currentData() or ''
        self.packages.set_variant(package_id, variant)
        self.settings.setValue(f'hudVariants/{package_id}', variant)
        self._refresh_monitor()
        self._refresh_variant_tools()
        if variant == 'telemetry' and is_battle_report_id(package_id):
            # A user deliberately chose the report. Open a normal browser
            # window, instead of consuming mouse events over the game screen.
            self._show_telemetry_inspector()

    def _refresh_variant_tools(self):
        package_id = self.selector.currentData()
        self.live_telemetry.setVisible(is_battle_report_id(package_id) and
                                       self.variants.currentData() == 'telemetry')

    def _show_telemetry_inspector(self):
        package_id = self.selector.currentData()
        package = self.packages.get(package_id)
        if not package or 'telemetry' not in package.variants:
            return
        try:
            server = self.start_server()
        except (OSError, ValueError) as exc:
            self.show_message(f'Сервер HUD недоступен. {exc}')
            return
        route = '/hud/packages/' + package_id + '/?variant=telemetry'
        if self._telemetry_inspector is None:
            self._telemetry_inspector = TelemetryInspector(server.url, route, self)
        else:
            self._telemetry_inspector.load_url(server.url, route)
        self._telemetry_inspector.show()
        self._telemetry_inspector.raise_()
        self._telemetry_inspector.activateWindow()

    def close_telemetry_inspector(self):
        if self._telemetry_inspector is not None:
            self._telemetry_inspector.close()
            self._telemetry_inspector.deleteLater()
            self._telemetry_inspector = None

    def _obs_size_value(self):
        return OBS_CAPTURE_SIZES[self.obs_size.currentIndex()]

    def _change_obs_size(self):
        self.settings.setValue('obsCapture/size', self.obs_size.currentData())
        if self._obs_capture is not None:
            self._obs_capture.set_size(self._obs_size_value())

    def _change_obs_source(self,*_):
        if self._obs_capture is not None:
            self._obs_capture.set_source(bool(self.obs_source.currentData()))

    def _toggle_obs_capture(self):
        if self._obs_capture is not None:
            self.close_obs_capture()
            return
        try:
            server = self.start_server()
        except (OSError, ValueError) as exc:
            self.show_message(f'Сервер HUD недоступен. {exc}')
            return
        capture = ObsCaptureWindow(server.url, self, size=self._obs_size_value(),
                                   preview=bool(self.obs_source.currentData()),live_available=server.hud_live_available)
        self._obs_capture = capture
        capture.closed.connect(self._obs_capture_closed)
        self.obs_capture.setText(ui_text(self, 'Закрыть HUD оверлей'))
        capture.show()
        self.show_message(ui_text(self, 'В OBS добавьте «Захват окна» → Deadlock HUD — OBS Capture. Выберите современный метод захвата Windows (WGC). Прозрачность встроена; фильтры не нужны. Не сворачивайте окно.') + (' · Тестовые данные' if self.obs_source.currentData() else ' · Ожидание матча: тестовые данные, затем автоматический переход в эфир.'))

    def _obs_capture_closed(self):
        self._obs_capture = None
        self.obs_capture.setText(ui_text(self, 'Открыть HUD оверлей'))

    def close_obs_capture(self):
        if self._obs_capture is not None:
            self._obs_capture.close()

    def _install_standard_battle_report(self):
        old_id = self.selector.currentData()
        old_settings = self.packages.settings(old_id) or {}
        try:
            package = self.packages.install_stock_battle_report()
        except (OSError, ValueError) as exc:
            self.show_message(f'Не удалось импортировать HUD. {exc}')
            return
        values = {field.key: field.normalize(old_settings.get(field.key)) for field in package.fields}
        self.packages.set_settings(package.id, values)
        for field in package.fields:
            key = field.key
            value = values[key]
            if self.settings.contains(f'customHud/{old_id}/{key}') or value != field.default:
                self.settings.setValue(f'customHud/{package.id}/{key}', value)
                if key in ('leftName', 'rightName'):
                    self.explicit_team_names.add((package.id, key))
        self.settings.setValue(f'hudVariants/{package.id}', 'center-vitals')
        self.packages.set_variant(package.id, 'center-vitals')
        self._refresh(package.id)
        self.show_message('Стандартная копия добавлена. Исходный HUD не изменён.')

    def _load_settings(self, package):
        for key in ('leftName', 'rightName'):
            if self.settings.contains(f'customHud/{package.id}/{key}'):
                self.explicit_team_names.add((package.id, key))
        variant = self.settings.value(f'hudVariants/{package.id}', '', type=str)
        self.packages.set_variant(package.id, variant if variant in package.variants else '')
        values = {
            field.key: self.settings.value(f'customHud/{package.id}/{field.key}', field.default, type=type(field.default))
            for field in package.fields
        }
        self.packages.set_settings(package.id, values)
        try:
            layout = json.loads(self.settings.value(f'hudLayouts/{package.id}', '{}', type=str))
        except ValueError:
            layout = {}
        self.packages.set_layout(package.id, layout)

    def _select_zip(self):
        filename, _ = QFileDialog.getOpenFileName(self, ui_text(self, 'Импорт HUD'), '', ui_text(self, 'Пакеты HUD (*.zip)'))
        if filename:
            self.install_package(Path(filename))

    def _export_template(self):
        filename, _ = QFileDialog.getSaveFileName(self, ui_text(self, 'Экспорт шаблона HUD'), 'deadlock-hud-template.zip',
                                                  ui_text(self, 'Пакеты HUD (*.zip)'))
        if filename:
            path = Path(filename)
            if path.suffix.lower() != '.zip':
                path = path.with_name(path.name + '.zip')
            try:
                self.packages.export_template(path)
            except OSError as exc:
                self.show_message(f'Не удалось сохранить шаблон. {exc}')
                return
            self.show_message(f'Шаблон сохранён · {path.name}')

    @staticmethod
    def _dropped_zip(event):
        urls = event.mimeData().urls()
        if len(urls) == 1 and urls[0].isLocalFile():
            path = Path(urls[0].toLocalFile())
            if path.suffix.lower() == '.zip':
                return path
        return None

    def dragEnterEvent(self, event):
        if self._dropped_zip(event):
            event.acceptProposedAction()

    def dropEvent(self, event):
        path = self._dropped_zip(event)
        if path and self.install_package(path):
            event.acceptProposedAction()

    def install_package(self, path):
        try:
            package = self.packages.install(path)
        except (OSError, ValueError) as exc:
            self.show_message(f'Не удалось импортировать HUD. {exc}')
            return False
        self._load_settings(package)
        self._refresh(package.id)
        self.show_message(f'Установлен «{package.name}» · {package.version}')
        return True

    def project_saved(self, package, activate):
        index = self.selector.findData(package.id)
        if activate or index < 0:
            self._load_settings(package)
            self._refresh(package.id if activate else self.selector.currentData())
        elif self.selector.itemText(index) != package.name:
            self.selector.setItemText(index, package.name)
        self.show_message(f'Сохранён «{package.name}»')

    def _remove(self):
        package = self.packages.get(self.selector.currentData())
        if package is None or package.built_in:
            return
        confirm = QMessageBox(self)
        confirm.setWindowTitle('Удалить HUD')
        confirm.setTextFormat(Qt.TextFormat.PlainText)
        confirm.setText(f'Удалить «{package.name}» из библиотеки менеджера?')
        confirm.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        confirm.setDefaultButton(QMessageBox.StandardButton.No)
        if confirm.exec() != QMessageBox.StandardButton.Yes:
            return
        try:
            self.packages.remove(package.id)
        except OSError as exc:
            self.show_message(f'Не удалось удалить HUD. {exc}')
            return
        self.settings.remove(f'customHud/{package.id}')
        self.settings.remove(f'hudVariants/{package.id}')
        self._refresh(DEFAULT_ID)

    def _open_url(self, path):
        try:
            server=self.start_server()
            return server.url + path if server is not None else None
        except (OSError, ValueError) as exc:
            self.show_message(f'Сервер HUD недоступен. {exc}')
            return None

    def _package_route(self, preview=False, package_id=None):
        selected = self.selector.currentData()
        query = {'package': package_id or selected}
        variant = self.variants.currentData() if query['package'] == selected else None
        if variant is not None:
            query['variant'] = variant
        if preview:
            query['preview'] = 1
        return '/hud/?' + urlencode(query)

    def _copy(self, path):
        url = self._open_url(path)
        if url:
            QApplication.clipboard().setText(url)
            self.show_message('Ссылка скопирована. Добавьте её в OBS как источник «Браузер».')

    def _copy_broadcast(self):
        route = self.broadcast_route.currentData()
        live_stats = getattr(self.window(), 'live_stats', None)
        if route != '/hud/' and live_stats is not None:
            live_stats._copy_live_preview(route)
        else:
            self._copy(route)

    def _copy_active(self):
        self._copy('/hud/')

    def _copy_variant(self):
        self._copy(self._package_route())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._arrange_monitor()
        self._resize_cards()

    def set_workspace_width(self, width):
        # The scroll area's content can be wider than its viewport because of
        # button text. Use the outer window width to break that feedback loop.
        self._workspace_width=width
        self._arrange_monitor()

    def _arrange_monitor(self):
        if hasattr(self, 'monitor_actions'):
            narrow=getattr(self,'_workspace_width',self.width())<900
            wide = not narrow and self.width() >= 700 and self.monitor is not None
            self.monitor_host.setVisible(self.monitor is not None)
            self.monitor_row.setDirection(QBoxLayout.Direction.LeftToRight if wide else QBoxLayout.Direction.TopToBottom)
            self.monitor_actions.setDirection(QBoxLayout.Direction.TopToBottom if wide or narrow else QBoxLayout.Direction.LeftToRight)
            for row in (self.picker_row,self.output_link,self.variant_row,self.capture_row,self.desktop_monitor_row):
                row.setDirection(QBoxLayout.Direction.TopToBottom if narrow else QBoxLayout.Direction.LeftToRight)

    def showEvent(self, event):
        super().showEvent(event)
        if self.monitor_pending:
            QTimer.singleShot(0, self, self._open_initial_monitor)

    def _open_initial_monitor(self):
        if self.isVisible() and self.monitor_pending:
            self.monitor_pending = False
            self.monitor_button.setChecked(True)

    def _toggle_monitor(self, enabled):
        self.monitor_pending = False
        self.settings.setValue('showHudMonitor', enabled)
        if not enabled:
            if self.monitor is not None:
                self.monitor_layout.removeWidget(self.monitor)
                self.monitor.hide()
                self.monitor.deleteLater()
                self.monitor = None
            self._arrange_monitor()
            return
        url = self._open_url(self._package_route(preview=self.monitor_source.currentData())+'&fit=1&graphics=0&poll=1')
        if not url:
            self.monitor_button.setChecked(False)
            return
        from .hud_desktop import HudMonitor, HudPage

        self.monitor = HudMonitor(self)
        self.monitor.setAccessibleName(ui_text(self, 'Монитор HUD'))
        self.monitor.setMinimumHeight(245)
        self.monitor.setPage(HudPage(url, self.monitor, operator_preview=True))
        self.monitor_layout.addWidget(self.monitor)
        self.monitor_layout.addWidget(self.monitor_hint)
        self.monitor_hint.setVisible(not self.monitor_source.currentData())
        self._arrange_monitor()
        self.monitor.setUrl(QUrl(url))

    def _refresh_monitor(self):
        if self.monitor is not None:
            self.monitor_hint.setVisible(not self.monitor_source.currentData())
            url = self._open_url(self._package_route(preview=self.monitor_source.currentData())+'&fit=1&graphics=0&poll=1')
            if url:
                self.monitor.setUrl(QUrl(url))

    def _preview(self):
        if (is_battle_report_id(self.selector.currentData()) and
                self.variants.currentData() == 'telemetry'):
            self._show_telemetry_inspector()
        else:
            self.preview_package(self.selector.currentData())

    def preview_package(self, package_id):
        url = self._open_url(self._package_route(preview=True, package_id=package_id))
        if url and not QDesktopServices.openUrl(QUrl(url)):
            self.show_message(f'Откройте предпросмотр в браузере · {url}')

    NATIVE_SETTINGS={
        'nativeBackground':('nativeHud/minimapBackground',True),
        'nativeBackdrop':('nativeHud/customMinimapBackdrop',False),
        'nativeNumbers':('minimapNumbers','off'),
        'nativeNumbersBroadcast':('minimapInBroadcast',True),
        'nativeNumbersObserver':('minimapForObserver',True),
        'nativeMinimapColors':('nativeHud/minimapColors','native'),
        'nativeSelective':('selectiveHud',False),
    }

    def native_options(self,package_id=None):
        package_id=package_id or self.selector.currentData()
        return {key:self.settings.value(f'customHud/{package_id}/{key}',self.settings.value(fallback,default,type=type(default)),type=type(default))
                for key,(fallback,default) in self.NATIVE_SETTINGS.items()}

    def save_native_options(self,package_id,values):
        for key,val in values.items():
            if key in self.NATIVE_SETTINGS:self.settings.setValue(f'customHud/{package_id}/{key}',val)

    def _configure(self):
        package = self.packages.get(self.selector.currentData())
        if package is None:
            return
        values = self.packages.settings(package.id)
        # Pin precisely the current output variant, including the empty
        # (full HUD) variant. Center-vitals is a full-screen layout with
        # moved health bars; keep its illustrative native minimap. Don't add
        # a synthetic map to isolated scoreboard/player/telemetry outputs.
        variant = self.variants.currentData() or ''
        query = {'package':package.id,'preview':1,'fit':1,'variant':variant}
        if package.id == DEFAULT_ID or is_battle_report_id(package.id):
            query['layoutEditor'] = 1
        if variant in ('','default-hud','center-vitals'):
            query['editorMinimap'] = 1
        url=self._open_url('/hud/?'+urlencode(query))
        def stage(draft):
            self.packages.set_preview_settings(package.id, draft)
            self.text_preview_changed.emit()

        form = HudSettingsDialog(package, values, self, preview_url=url, preview_changed=stage,
                                 saved_layout=self.packages.active(package.id).get('layout', {}),
                                 native_options=self.native_options(package.id),
                                 nickname_scale_action=self.nickname_scale_action)
        try:
            if form.exec() != QDialog.DialogCode.Accepted:
                return
            values = form.values()
            self.packages.set_settings(package.id, values)
            if form.layout_editor and form.layout_editor.ready:
                self.packages.set_layout(package.id, form.layout_editor.draft)
                saved = self.packages.active(package.id).get('layout', {})
                self.settings.setValue(f'hudLayouts/{package.id}', json.dumps(saved))
        finally:
            stage(None)
        self.settings.setValue(f'customHud/{package.id}/nativeReplacement',True)
        self.save_native_options(package.id,form.native_values())
        for key, value in values.items():
            self.settings.setValue(f'customHud/{package.id}/{key}', value)
            if key in ('leftName', 'rightName'):
                self.explicit_team_names.add((package.id, key))
        self.show_message('Настройки HUD сохранены.')
        self.visibility_saved.emit()


class PlayerAliasesDialog(QDialog):
    def __init__(self, names, aliases, parent):
        super().__init__(parent)
        self.setWindowTitle('Эфирные ники игроков')
        self.resize(540, 440)
        self.aliases = {}
        layout = QVBoxLayout(self)
        hint = QLabel('Укажите ник для графики. Оставьте поле пустым, чтобы показывать игровой ник.')
        hint.setWordWrap(True)
        layout.addWidget(hint)
        self.table = QTableWidget(0, 2)
        self.table.setAccessibleName('Ники игроков')
        self.table.setHorizontalHeaderLabels(['Ник в игре', 'Ник в эфире'])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.verticalHeader().hide()
        layout.addWidget(self.table)
        self._add = QPushButton('Добавить игрока')
        self._add.clicked.connect(self._new_row)
        layout.addWidget(self._add, alignment=Qt.AlignmentFlag.AlignLeft)
        self._error = QLabel()
        self._error.setWordWrap(True)
        self._error.hide()
        layout.addWidget(self._error)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Save).setText('Сохранить')
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText('Отмена')
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        for name in tuple(dict.fromkeys((*aliases, *names)))[:MAX_ALIASES]:
            self._append_row(name, aliases.get(name, ''))

    def _append_row(self, name, display):
        row = self.table.rowCount()
        self.table.insertRow(row)
        self.table.setItem(row, 0, QTableWidgetItem(name))
        self.table.setItem(row, 1, QTableWidgetItem(display))
        self._add.setEnabled(self.table.rowCount() < MAX_ALIASES)
        return row

    def _new_row(self):
        for row in range(self.table.rowCount()):
            if not self.table.item(row, 0).text().strip():
                break
        else:
            row = self._append_row('', '')
        self.table.setCurrentCell(row, 0)
        self.table.editItem(self.table.item(row, 0))

    def accept(self):
        values = {}
        for row in range(self.table.rowCount()):
            name, display = (self.table.item(row, column).text().strip() for column in (0, 1))
            if not display:
                continue
            if not name or len(name) > MAX_PLAYER_NAME or len(display) > MAX_DISPLAY_NAME or name in values:
                self.table.setCurrentCell(row, 0)
                self._error.setText(f'Укажите уникальный игровой ник и эфирный ник до {MAX_DISPLAY_NAME} символов.')
                self._error.show()
                return
            values[name] = display
        self.aliases = clean_aliases(values)
        super().accept()


class HudSettingsDialog(QDialog):
    # Stable order follows the operator's view of the screen, not the order
    # fields happen to appear in a HUD ZIP or the native replacement table.
    ELEMENT_ORDER = ('Верхняя панель', 'Составы команд', 'Центр экрана', 'Нижняя панель',
                     'Цели карты и объекты', 'События и покупки', 'Настраиваемые плашки')
    LOWER_ORDER = ('Вся нижняя панель', 'Карточка героя', 'Здоровье и выносливость',
                   'Способности и предметы', 'Души и уровень')
    FIELD_SECTIONS = {
        **dict.fromkeys(('showMatchBar','showTeamLogos','showEconomyLead','showTeamNames','showClock','showTeamSouls','showTeamKills',
                        'showTeamRejuvenators','showSeries'), ('Верхняя панель','')),
        **dict.fromkeys(('showRoster','showRespawn','showStreaks','showRosterNames','showRosterHealth','showRosterKda','showRosterSouls',
                        'showRosterUltimates','showRejuvenators'), ('Составы команд','')),
        'showPlayer': ('Нижняя панель','Вся нижняя панель'),
        'showTournament': ('Нижняя панель','Вся нижняя панель'),
        **dict.fromkeys(('showPlayerCard','showPlayerPortrait','showPlayerName','showPlayerHero'),
                        ('Нижняя панель','Карточка героя')),
        **dict.fromkeys(('showHealth','showBuffs','showUrn','showStealth','showRegen','showStamina','showProtection'),
                        ('Нижняя панель','Здоровье и выносливость')),
        **dict.fromkeys(('showAbilities','showAbilityRanks','showItemTiers','showAmmo','showItems','showActiveItems','showInvestment'),
                        ('Нижняя панель','Способности и предметы')),
        **dict.fromkeys(('showPlayerSouls','showPlayerLevel'), ('Нижняя панель','Души и уровень')),
        **dict.fromkeys(('showObjectives','showMidBossTimer','showRiftTimer','showBossResult','showRiftNotice',
                        'showBossNotices','showWinEstimate','showStructures','showRejuvenatorClaims',
                        'showObjectiveHealth'), ('Цели карты и объекты','')),
        **dict.fromkeys(('showNativeDamageNumbers','showCrosshair'), ('Центр экрана','')),
        **dict.fromkeys(('showEventFeed','showItemPurchases','showPurchaseHistory'),
                        ('События и покупки','')),
        **dict.fromkeys(('showFieldOne','labelOne','fieldOne','showFieldTwo','labelTwo','fieldTwo'),
                        ('Настраиваемые плашки','')),
    }
    APPEARANCE_SECTIONS = {
        **dict.fromkeys(('leftName','rightName','leftColor','rightColor'), 'Команды'),
        **dict.fromkeys(('rosterNameScale','selectedNameScale','teamNameScale'), 'Размеры текста'),
        'teamLogoScale': 'Логотипы команд', 'teamLogoInversion': 'Логотипы команд',
        **dict.fromkeys(('healthSegments','healthGradient'), 'Полоса HP героя'),
        **dict.fromkeys(('objectiveSegments','objectiveGradient'), 'Полосы HP объектов'),
    }

    def __init__(self, package, values, parent, *, preview_url=None, preview_changed=None,
                 native_backdrop=False, native_options=None, nickname_scale_action=None, saved_layout=None):
        super().__init__(parent)
        from .hud_replacements import replacement_groups
        self.setWindowFlag(Qt.WindowType.WindowMaximizeButtonHint, True)
        self.setWindowTitle(f'Настройки · {package.name}')
        self.layout_editor = None
        self.setMinimumWidth(440)
        self._values = {}
        self._editors = {}
        self._draft = preview_changed
        layout = QVBoxLayout(self)
        heading = QHBoxLayout()
        title=QLabel(package.name);title.setObjectName('workspaceHeading');heading.addWidget(title, 1)
        self.fullscreen = QPushButton('На весь экран · F11')
        self.fullscreen.setAutoDefault(False)
        self.fullscreen.clicked.connect(self._toggle_fullscreen)
        QShortcut('F11', self, activated=self._toggle_fullscreen)
        heading.addWidget(self.fullscreen)
        layout.addLayout(heading)
        hint=QLabel('Включено — элемент HUD. Выключено — элемент игры после перезапуска Deadlock. У строк без отметки HUD или Игра нет штатной замены.')
        hint.setObjectName('subtle');hint.setWordWrap(True);layout.addWidget(hint)
        body=QHBoxLayout()
        tabs=QTabWidget();tabs.setObjectName('workspaceTabs')
        self.tabs = tabs
        elements, appearance=QWidget(), QWidget()
        for page in (elements,appearance):page.setObjectName('scrollContent')
        element_layout, appearance_layout=QVBoxLayout(elements), QVBoxLayout(appearance)
        for host in (element_layout,appearance_layout):host.setContentsMargins(4,4,4,4)
        native_options=dict(native_options or {'nativeBackdrop':native_backdrop})
        fields={field.key:field for field in package.fields}
        replacements = {key:(label,keys) for label,keys,_ in replacement_groups(package) for key in keys}
        # Group native-replacement and individual visibility editors together
        # in the exact same visual sections; don't change their saved keys.
        by_section={}
        appearance_fields={}
        seen=set()
        for field in package.fields:
            if field.key in seen:continue
            if field.key in replacements:
                label,keys=replacements[field.key]
                seen.update(keys)
                section,sub=self.FIELD_SECTIONS.get(keys[0],(field.group or 'Элементы HUD',''))
                by_section.setdefault(section,{}).setdefault(sub,[]).append(('replacement',label,keys))
                continue
            seen.add(field.key)
            if field.key in self.APPEARANCE_SECTIONS:
                # Respect the declared grouping of unrelated imported numeric controls.
                group=self.APPEARANCE_SECTIONS[field.key]
                if field.key=='rosterNameScale' and field.group and field.group!='Размеры текста':
                    group=field.group
                appearance_fields.setdefault(group,[]).append(field)
            elif field.key in self.FIELD_SECTIONS or field.kind=='toggle':
                section,sub=self.FIELD_SECTIONS.get(field.key,(field.group or 'Элементы HUD',''))
                by_section.setdefault(section,{}).setdefault(sub,[]).append(('field',field))
            else:
                appearance_fields.setdefault(field.group or 'Оформление',[]).append(field)

        def field_editor(field, form):
            value=field.normalize(values.get(field.key))
            if field.key == 'teamLogoInversion' and field.kind == 'number' and 'paper.js' in package.files:
                self.invert_logos = []
                for bit, label in ((1, 'Инвертировать левый логотип'), (2, 'Инвертировать правый логотип')):
                    switch = HudElementSwitch(label)
                    switch.setChecked(bool(value & bit))
                    switch.toggled.connect(self._change_preview)
                    form.addWidget(switch)
                    self.invert_logos.append(switch)
                self._values[field.key] = lambda: sum(1 << i for i, switch in enumerate(self.invert_logos)
                                                       if switch.isChecked())
                self._editors[field.key] = self.invert_logos[0]
                return
            if field.kind=='toggle':
                text='Круговой индикатор башен' if field.key=='showStructures' else field.label
                editor=HudElementSwitch(text, stock=field.key in STOCK_PARTS);editor.setChecked(value)
                self._values[field.key]=editor.isChecked
                editor.toggled.connect(self._change_preview)
                form.addWidget(editor)
            else:
                if field.kind=='number':
                    editor=QSpinBox();editor.setRange(field.minimum,field.maximum);editor.setValue(value)
                    self._values[field.key]=editor.value
                    editor.valueChanged.connect(self._change_preview)
                elif field.kind=='color':
                    editor=QPushButton(value);editor.clicked.connect(lambda checked=False,button=editor:self._select_color(button))
                    self._values[field.key]=editor.text
                else:
                    editor=QLineEdit(value);editor.setMaxLength(120);self._values[field.key]=editor.text
                    editor.textChanged.connect(self._change_preview)
                label=QLabel(field.label);label.setWordWrap(True);label.setBuddy(editor)
                row=QHBoxLayout();row.addWidget(label,1);row.addWidget(editor,1)
                form.addLayout(row)
            editor.setAccessibleName(editor.text() if field.kind=='toggle' else field.label)
            self._editors[field.key]=editor

        def replacement_editor(label,keys,form):
            editor=HudElementSwitch(label, stock=True)
            editor.setChecked(all(fields[key].normalize(values.get(key)) for key in keys))
            editor.setAccessibleName(label)
            for key in keys:
                self._values[key]=editor.isChecked
                self._editors[key]=editor
            editor.toggled.connect(self._change_preview)
            form.addWidget(editor)

        def make_group(title,host):
            group=QGroupBox(title);form=QVBoxLayout(group)
            form.setSpacing(5)
            host.addWidget(group)
            return group,form
        self.element_sections={}
        order=[section for section in self.ELEMENT_ORDER if section in by_section and section!='Миникарта']
        order += [section for section in by_section if section not in order and section!='Миникарта']
        for section in order:
            group,form=make_group(section,element_layout)
            self.element_sections[section]=group
            parts=by_section[section]
            sub_order=[sub for sub in self.LOWER_ORDER if sub in parts] if section=='Нижняя панель' else []
            sub_order += [sub for sub in parts if sub not in sub_order]
            for sub in sub_order:
                if sub and sub!='Вся нижняя панель':
                    heading=QLabel(sub);heading.setStyleSheet('font-weight: 600; padding-top: 5px;')
                    form.addWidget(heading)
                for item in parts[sub]:
                    if item[0]=='replacement':replacement_editor(item[1],item[2],form)
                    else:field_editor(item[1],form)

            if section == 'Центр экрана':
                tip = QLabel('Сохраните настройки и перезапустите Deadlock из менеджера в режиме «HUD и JSON».')
                tip.setWordWrap(True)
                tip.setObjectName('subtle')
                form.addWidget(tip)

        self.native_editors={}
        minimap=QWidget();minimap.setObjectName('scrollContent')
        minimap_layout=QVBoxLayout(minimap);minimap_layout.setContentsMargins(4,4,4,4)
        map_group,map_layout=make_group('Штатная миникарта Deadlock',minimap_layout)
        for items in by_section.get('Миникарта',{}).values():
            for item in items:
                if item[0]=='replacement':replacement_editor(item[1],item[2],map_layout)
                else:field_editor(item[1],map_layout)
        map_form=QFormLayout();map_layout.addLayout(map_form)
        for key,label,default in [('nativeBackground','Фон миникарты',True),
                                  ('nativeBackdrop','Контурная рамка миникарты',False)]:
            box=HudElementSwitch(label);box.setChecked(native_options.get(key,default));self.native_editors[key]=box
            map_form.addRow(box)
        self.native_backdrop=self.native_editors['nativeBackdrop']
        for key,label,choices,default in [('nativeMinimapColors','Цвета миникарты',[('Штатные цвета игры','native'),('Цвета HUD','hud')],'native'),
                                          ('nativeNumbers','Клавиши игроков',[('Выкл.','off'),('Поверх портретов','overlay'),('Вместо портретов','replace')],'off')]:
            combo=QComboBox()
            for caption,item in choices:combo.addItem(caption,item)
            combo.setCurrentIndex(max(0,combo.findData(native_options.get(key,default))))
            self.native_editors[key]=combo;map_form.addRow(label,combo)
        for key,label,default in [('nativeNumbersObserver','Метки клавиш наблюдателю',True),
                                  ('nativeNumbersBroadcast','Метки клавиш в трансляции',True),
                                  ('nativeSelective','Оставлять только миникарту при запуске',False)]:
            box=HudElementSwitch(label);box.setChecked(native_options.get(key,default));self.native_editors[key]=box
            map_form.addRow(box)
        note=QLabel('Штатные настройки применяются при следующем запуске Deadlock. Режим «Только JSON» сохраняет штатную графику.')
        note.setWordWrap(True);note.setObjectName('subtle');map_layout.addWidget(note)
        self.native_editors['nativeBackground'].toggled.connect(self.native_backdrop.setEnabled)
        self.native_backdrop.setEnabled(self.native_editors['nativeBackground'].isChecked())
        def number_visibility(*_):
            enabled=self.native_editors['nativeNumbers'].currentData()!='off'
            for key in ('nativeNumbersObserver','nativeNumbersBroadcast'):self.native_editors[key].setEnabled(enabled)
        self.native_editors['nativeNumbers'].currentIndexChanged.connect(number_visibility)
        number_visibility()

        appearance_order=['Команды','Размеры текста','Логотипы команд','Полоса HP героя','Полосы HP объектов']
        appearance_order += [group for group in appearance_fields if group not in appearance_order]
        for group in appearance_order:
            if group not in appearance_fields and not (group=='Размеры текста' and nickname_scale_action):continue
            _,form=make_group(group,appearance_layout)
            for field in appearance_fields.get(group,[]):field_editor(field,form)
            if group=='Размеры текста' and nickname_scale_action:
                self.nickname_scale_button=QPushButton('Размер ника игрока…')
                self.nickname_scale_button.clicked.connect(lambda: nickname_scale_action(self))
                form.addWidget(self.nickname_scale_button)

        # A fixed jump control keeps the whole Elements page accessible
        # without requiring the operator to hunt through a long scrollbar.
        elements_page=QWidget();page_layout=QVBoxLayout(elements_page);page_layout.setContentsMargins(0,3,0,0)
        jump_row=QHBoxLayout();jump_row.addWidget(QLabel('Перейти к разделу:'))
        self.section_jump=QComboBox()
        for title in self.element_sections:self.section_jump.addItem(title,title)
        jump_row.addWidget(self.section_jump,1);page_layout.addLayout(jump_row)
        element_layout.addStretch()
        self.elements_scroll=QScrollArea();self.elements_scroll.setWidgetResizable(True);self.elements_scroll.setWidget(elements)
        page_layout.addWidget(self.elements_scroll,1)
        self.section_jump.currentIndexChanged.connect(lambda: self.elements_scroll.verticalScrollBar().setValue(
            self.element_sections[self.section_jump.currentData()].y()))
        self._native_summary=QLabel();self._native_summary.setObjectName('subtle');self._native_summary.setWordWrap(True)
        page_layout.addWidget(self._native_summary)
        tabs.addTab(elements_page,'Элементы')
        minimap_layout.addStretch()
        map_scroll=QScrollArea();map_scroll.setWidgetResizable(True);map_scroll.setWidget(minimap)
        tabs.addTab(map_scroll,'Миникарта')
        appearance_layout.addStretch()
        scroll=QScrollArea();scroll.setWidgetResizable(True);scroll.setWidget(appearance)
        tabs.addTab(scroll,'Оформление')
        body.addWidget(tabs,2)
        self.preview=None
        fallback=Path(__file__).with_name('assets')/('hud-preview-'+package.id+'.png')
        if preview_url or fallback.exists():
            # Never clip the trailing control column behind the preview.
            tabs.setMinimumWidth(420)
            self.setMinimumWidth(950)
        if preview_url:
            from .hud_desktop import HudMonitor, HudPage
            preview_panel=QGroupBox('Предпросмотр · тестовые данные')
            preview_layout=QVBoxLayout(preview_panel)
            tabs.setMaximumWidth(478)
            self.preview=HudMonitor(preview_panel)
            self.preview.setMaximumHeight(16777215)
            if 'layoutEditor=1' in preview_url:
                from .hud_layout import HudLayoutEditor
                self.layout_editor = HudLayoutEditor(self.preview, package, saved_layout or {})
                self.finished.connect(self.layout_editor.poll.stop)
                tabs.addTab(self.layout_editor, 'Расположение')
                tabs.currentChanged.connect(lambda _: self.layout_editor.activate(tabs.currentWidget() is self.layout_editor))
            self.preview.setPage(HudPage(preview_url,self.preview,operator_preview=True))
            self.preview.page().setBackgroundColor(QColor('#141713'))
            # The draft is sent only to this editor page after it loads.
            self.preview.loadFinished.connect(lambda ok: self._update_minimap_preview() if ok else None)
            self.preview.setUrl(QUrl(preview_url))
            preview_layout.addWidget(self.preview,1)
            body.addWidget(preview_panel,3)
        elif fallback.exists():
            preview_panel=QGroupBox('Статический предпросмотр · сервер недоступен')
            preview_layout=QVBoxLayout(preview_panel)
            picture=QLabel();picture.setAlignment(Qt.AlignmentFlag.AlignCenter)
            picture.setPixmap(QPixmap(str(fallback)).scaled(480,270,Qt.AspectRatioMode.KeepAspectRatio,Qt.TransformationMode.SmoothTransformation))
            preview_layout.addWidget(picture);preview_layout.addStretch()
            body.addWidget(preview_panel,3)
        layout.addLayout(body,1)
        controls=QDialogButtonBox(QDialogButtonBox.StandardButton.Save|QDialogButtonBox.StandardButton.Cancel)
        controls.button(QDialogButtonBox.StandardButton.Save).setText('Сохранить')
        controls.button(QDialogButtonBox.StandardButton.Save).setObjectName('primary')
        controls.button(QDialogButtonBox.StandardButton.Cancel).setText('Отмена')
        controls.accepted.connect(self.accept);controls.rejected.connect(self.reject);layout.addWidget(controls)
        self.package=package
        for control in self.native_editors.values():
            signal=control.toggled if isinstance(control,QCheckBox) else control.currentIndexChanged
            signal.connect(self._change_preview)
        self._change_preview()
        self.resize(1160 if preview_url or fallback.exists() else 520, min(760,180+26*len(package.fields)))

    def _toggle_fullscreen(self):
        if self.isFullScreen():
            self.setWindowState(self._prior_state)
            self.fullscreen.setText(ui_text(self, 'На весь экран · F11'))
        else:
            self._prior_state = self.windowState()
            self.showFullScreen()
            self.fullscreen.setText(ui_text(self, 'Выйти из полного экрана · F11'))

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape and self.isFullScreen():
            self._toggle_fullscreen()
        else:
            super().keyPressEvent(event)

    def accept(self):
        if self.layout_editor and self.layout_editor.ready:
            self.layout_editor.finish(super().accept)
        else:
            super().accept()

    def _change_preview(self,*_):
        if not hasattr(self,'package'):return
        from .hud_replacements import replacement_groups
        values=self.values()
        native=[label for label,keys,_ in replacement_groups(self.package) if any(values.get(key) is False for key in keys)]
        grouped = {k for _,keys,_ in replacement_groups(self.package) for k in keys}
        native.extend(f.label for f in self.package.fields if f.key in STOCK_PARTS and
                      f.key not in grouped and values.get(f.key) is False)
        if not self.native_backdrop.isChecked():native.append('Рамка миникарты')
        self._native_summary.setToolTip(', '.join(native))
        if len(native)>3:
            native = native[:3] + [f'+{len(native)-3}']
        self._native_summary.setText('Штатные элементы при запуске: '+(', '.join(native) or '—'))
        if self._draft:self._draft(values)
        self._update_minimap_preview()

    def _update_minimap_preview(self):
        if self.preview is None:return
        import json
        values=self.values()
        options={**self.native_values(),**{k:values[k] for k in ('leftColor','rightColor') if k in values}}
        self.preview.page().runJavaScript('window.dhmSetEditorMinimap?.('+json.dumps(options)+')')

    def _select_color(self, button):
        color = QColorDialog.getColor(QColor(button.text()), self, ui_text(self, 'Цвет HUD'))
        if color.isValid():
            button.setText(color.name())
            self._change_preview()

    def native_values(self):
        return {key:control.isChecked() if isinstance(control,QCheckBox) else control.currentData() for key,control in self.native_editors.items()}

    def values(self):
        return {key: read() for key, read in self._values.items()}
