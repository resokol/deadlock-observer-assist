"""Shared table, translation and editor controls for the Qt workspace."""

from PySide6.QtCore import QAbstractTableModel, QEvent, QModelIndex, QObject, QSignalBlocker, QTimer, Qt
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QDialog, QDialogButtonBox, QGridLayout, QHBoxLayout, QHeaderView,
    QLabel, QLineEdit, QListWidget, QListWidgetItem, QPushButton, QTableView, QVBoxLayout,
)

from .export_profiles import ExportProfile
from .field_view import FIELD_CAPTIONS, SOURCE_CAPTIONS
from .table_layout import DEFAULT_COLUMNS, DEFAULT_LABELS, column_label


CATEGORIES = {'base': 'Основные', 'player': 'Игроки', 'global': 'Общие данные'}
LAYOUTS = {'players': 'Строка на игрока', 'single_row': 'Одна строка на матч'}


class TextBindings:
    def __init__(self, translate):
        self.translate = translate
        self.controls = []

    def bind(self, widget, source, setter='setText'):
        write = getattr(widget, setter)
        self.controls.append((write, source))
        write(self.translate(source))
        return widget

    def update(self):
        for write, source in self.controls:
            write(self.translate(source))


def select(combo, value):
    index = combo.findData(value)
    combo.setCurrentIndex(index if index >= 0 else 0)


def _replace_options(combo, choices, current):
    with QSignalBlocker(combo):
        combo.clear()
        for identifier, caption in choices:
            combo.addItem(caption, identifier)
        select(combo, current)


class _DeferredOptions(QObject):
    """Never reset a live popup model under the mouse or keyboard."""
    def __init__(self, combo):
        super().__init__(combo)
        self.combo = combo
        self.pending = None
        combo.view().installEventFilter(self)

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Type.Hide and self.pending is not None:
            QTimer.singleShot(0, self, self.apply)
        return False

    def apply(self):
        if self.pending is None or self.combo.view().isVisible():
            return
        choices, self.pending = self.pending, None
        current = self.combo.currentData()
        _replace_options(self.combo, choices, current)
        if self.combo.currentData() != current:
            self.combo.currentIndexChanged.emit(self.combo.currentIndex())


def options(combo, choices, current=None):
    choices = tuple(choices)
    old = tuple((combo.itemData(i), combo.itemText(i)) for i in range(combo.count()))
    deferred = getattr(combo, '_deferred_options', None)
    if old == choices:
        if deferred is not None:
            deferred.pending = None
        if not combo.view().isVisible() and combo.currentData() != current:
            with QSignalBlocker(combo):
                select(combo, current)
        return
    if combo.view().isVisible():
        if deferred is None:
            combo._deferred_options = deferred = _DeferredOptions(combo)
        deferred.pending = choices
        return
    if deferred is not None:
        deferred.pending = None
    _replace_options(combo, choices, current)


def label(text, *, subtle=False):
    widget = QLabel(text)
    widget.setTextFormat(Qt.TextFormat.PlainText)
    if subtle:
        widget.setObjectName('subtle')
        widget.setWordWrap(True)
    return widget


def column_caption(key, translate):
    if key in DEFAULT_LABELS:
        return translate(DEFAULT_LABELS[key])
    category, source, pointer = key.split(':', 2)
    root, _, branch = source.partition('/')
    group = translate(SOURCE_CAPTIONS.get(root, root))
    if branch:
        group += '/' + branch
    field = FIELD_CAPTIONS.get(pointer.rsplit('/', 1)[-1])
    display = f'{translate(field)} ({pointer[1:]})' if field else pointer[1:]
    prefix = f"{translate('Общие данные')} · " if category == 'global' else ''
    return f'{prefix}{group} · {display}'


class TableModel(QAbstractTableModel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.headers = ()
        self.rows = ()
        self.export_headers = ()

    def replace(self, headers, rows, *, export_headers=()):
        state = tuple(headers), tuple(tuple(row) for row in rows), tuple(export_headers)
        if state == (self.headers, self.rows, self.export_headers):
            return
        new_headers, new_rows, new_export_headers = state
        if (new_headers == self.headers and new_export_headers == self.export_headers
                and len(new_rows) == len(self.rows)):
            old_rows, self.rows = self.rows, new_rows
            for row, (before, after) in enumerate(zip(old_rows, new_rows)):
                if before != after and self.headers:
                    self.dataChanged.emit(self.index(row, 0), self.index(row, len(self.headers)-1),
                                          [Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.ToolTipRole])
            return
        self.beginResetModel()
        self.headers, self.rows, self.export_headers = state
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.headers)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        row = self.rows[index.row()]
        if index.column() >= len(row):
            return ''
        value = row[index.column()]
        if role == Qt.ItemDataRole.DisplayRole or role == Qt.ItemDataRole.ToolTipRole:
            return '' if value is None else str(value)
        return None

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if orientation != Qt.Orientation.Horizontal:
            return super().headerData(section, orientation, role)
        if role == Qt.ItemDataRole.DisplayRole and section < len(self.headers):
            return self.headers[section]
        if role == Qt.ItemDataRole.ToolTipRole and section < len(self.export_headers):
            return self.export_headers[section]
        return None


def table_view(parent):
    view = QTableView(parent)
    view.setModel(TableModel(view))
    view.setAlternatingRowColors(True)
    view.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    view.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    view.setTextElideMode(Qt.TextElideMode.ElideRight)
    view.verticalHeader().hide()
    view.verticalHeader().setDefaultSectionSize(28)
    view.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
    view.horizontalHeader().setDefaultSectionSize(125)
    return view


class ColumnDialog(QDialog):
    def __init__(self, parent, profile, catalog, translate):
        super().__init__(parent)
        self.setWindowTitle(translate('Колонки профиля'))
        self.resize(790, 560)
        self.profile = profile
        self.catalog = dict(catalog)
        self.t = translate
        self.aliases = dict(profile.aliases)
        self.result_profile = None

        layout = QVBoxLayout(self)
        filters = QHBoxLayout()
        self.query = QLineEdit()
        self.query.setPlaceholderText(self.t('Название, ключ или путь JSON'))
        self.query.textChanged.connect(self.filter_catalog)
        filters.addWidget(self.query, 1)
        self.category = QComboBox()
        options(self.category, [('', self.t('Все категории')),
                                *((key, self.t(value)) for key, value in CATEGORIES.items())], '')
        self.category.currentIndexChanged.connect(self.filter_catalog)
        filters.addWidget(self.category)
        layout.addLayout(filters)
        columns = QGridLayout()
        columns.setColumnStretch(0, 1)
        columns.setColumnStretch(2, 1)
        layout.addLayout(columns, 1)
        columns.addWidget(label(self.t('Доступные колонки')), 0, 0)
        columns.addWidget(label(self.t('Выбранные колонки')), 0, 2)
        self.available = QListWidget()
        self.available.itemDoubleClicked.connect(self.add_column)
        columns.addWidget(self.available, 1, 0)
        self.selected = QListWidget()
        self.selected.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.selected.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.selected.itemDoubleClicked.connect(self.remove_column)
        self.selected.currentItemChanged.connect(self.show_alias)
        columns.addWidget(self.selected, 1, 2)

        actions = QVBoxLayout()
        actions.addStretch()
        for text, callback in (('Добавить →', self.add_column), ('← Убрать', self.remove_column),
                               ('Выше', lambda: self.move_column(-1)), ('Ниже', lambda: self.move_column(1))):
            button = QPushButton(self.t(text))
            button.clicked.connect(callback)
            actions.addWidget(button)
        actions.addStretch()
        columns.addLayout(actions, 1, 1)

        self.alias = QLineEdit()
        self.alias.setPlaceholderText(self.t('Заголовок выбранной колонки в экспорте'))
        self.alias.textEdited.connect(self.edit_alias)
        columns.addWidget(label(self.t('Псевдоним')), 2, 1)
        columns.addWidget(self.alias, 2, 2)
        self.pointer = QLineEdit()
        self.pointer.setPlaceholderText('/sources/match/gameClock')
        self.pointer.returnPressed.connect(self.add_pointer)
        pointer_row = QHBoxLayout()
        pointer_row.addWidget(self.pointer, 1)
        add_pointer = QPushButton(self.t('Добавить путь JSON'))
        add_pointer.clicked.connect(self.add_pointer)
        pointer_row.addWidget(add_pointer)
        layout.addLayout(pointer_row)

        self.error = label('', subtle=True)
        layout.addWidget(self.error)
        buttons = QDialogButtonBox()
        save = buttons.addButton(self.t('Сохранить'), QDialogButtonBox.ButtonRole.AcceptRole)
        save.setObjectName('primary')
        buttons.addButton(self.t('Отмена'), QDialogButtonBox.ButtonRole.RejectRole)
        buttons.accepted.connect(self.accept_profile)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        for key in profile.columns or DEFAULT_COLUMNS:
            self.append_column(key)
        self.selected.setCurrentRow(0)
        self.filter_catalog()

    @staticmethod
    def item_key(item):
        return item.data(Qt.ItemDataRole.UserRole)

    def item(self, key, *, alias=False):
        display = column_caption(key, self.t)
        if alias and key in self.aliases:
            display = f'{display}  →  {self.aliases[key]}'
        item = QListWidgetItem(display)
        item.setData(Qt.ItemDataRole.UserRole, key)
        item.setToolTip(f'{column_label(key)}\n{key}')
        return item

    def selected_keys(self):
        return [self.item_key(self.selected.item(index)) for index in range(self.selected.count())]

    def filter_catalog(self):
        terms = self.query.text().casefold().split()
        category = self.category.currentData()
        selected = set(self.selected_keys())
        self.available.clear()
        for key in self.catalog:
            if key in selected or category and not key.startswith(category + ':'):
                continue
            searchable = f'{key} {column_caption(key, self.t)} {column_label(key)}'.casefold()
            if all(term in searchable for term in terms):
                self.available.addItem(self.item(key))
        if self.available.count():
            self.available.setCurrentRow(0)

    def append_column(self, key):
        self.selected.addItem(self.item(key, alias=True))

    def add_column(self, *_):
        item = self.available.currentItem()
        if item is not None:
            self.append_column(self.item_key(item))
            self.selected.setCurrentRow(self.selected.count() - 1)
            self.filter_catalog()

    def add_pointer(self):
        path = self.pointer.text().strip()
        empty, prefix, source, pointer = path.split('/', 3) if path.count('/') >= 3 else ('', '', '', '')
        if empty or prefix != 'sources' or not source or ':' in source or not pointer:
            self.error.setText(self.t('Укажите путь вида /sources/источник/показатель.'))
            return
        key = f'global:{source}:/{pointer}'
        self.catalog[key] = column_label(key)
        keys = self.selected_keys()
        if key not in keys:
            self.append_column(key)
        self.selected.setCurrentRow((keys + [key]).index(key))
        self.pointer.clear()
        self.error.clear()
        self.filter_catalog()

    def remove_column(self, *_):
        index = self.selected.currentRow()
        if index >= 0:
            self.selected.takeItem(index)
            self.filter_catalog()

    def move_column(self, offset):
        current = self.selected.currentRow()
        destination = current + offset
        if current >= 0 and 0 <= destination < self.selected.count():
            self.selected.insertItem(destination, self.selected.takeItem(current))
            self.selected.setCurrentRow(destination)

    def show_alias(self, current, _previous):
        self.alias.setEnabled(current is not None)
        self.alias.setText(self.aliases.get(self.item_key(current), '') if current else '')

    def edit_alias(self, text):
        item = self.selected.currentItem()
        if item is None:
            return
        key = self.item_key(item)
        if text.strip():
            self.aliases[key] = text
        else:
            self.aliases.pop(key, None)
        item.setText(self.item(key, alias=True).text())

    def accept_profile(self):
        keys = self.selected_keys()
        if not keys:
            self.error.setText(self.t('Выберите хотя бы одну колонку.'))
            return
        try:
            self.result_profile = ExportProfile(self.profile.identifier, self.profile.name, keys, self.profile.layout,
                                                {key: self.aliases[key] for key in keys if key in self.aliases})
        except ValueError as error:
            self.error.setText(self.t(str(error)))
            return
        self.accept()
