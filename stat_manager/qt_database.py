"""Focused editing of durable local DSM records, never of live/export views."""
from datetime import datetime
from math import isfinite
from pathlib import Path
import re
from sqlite3 import Error as SqliteError

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QComboBox, QDialog, QDialogButtonBox, QFormLayout, QGridLayout, QHBoxLayout,
    QLabel, QLineEdit, QMessageBox, QPlainTextEdit, QPushButton, QVBoxLayout, QWidget,
)

from .history import METRICS
from .qt_history import PLAYER_DETAIL_FIELDS, MATCH_FIELDS, searchable_table, replace_rows
from .qt_widgets import TextBindings, label, options


KINDS = {
    'matches': 'Матчи',
    'players': 'Игроки матча',
    'tournaments': 'Турниры',
    'teams': 'Команды',
    'rosters': 'Составы',
    'unidentified': 'Неопознанные наблюдения',
}
COLUMNS = {
    'matches': ('match_id', 'played_at', 'outcome', 'access', 'duration_seconds', 'tournament',
                'amber_team', 'sapphire_team', 'season'),
    'players': ('match_id', 'name', 'account_id', 'access', 'team_name', 'tournament', 'side', 'hero_id', *METRICS),
    'tournaments': ('name', 'access', 'id'),
    'teams': ('name', 'tournament', 'access', 'account_count', 'id'),
    'rosters': ('account_id', 'team_name', 'access', 'tournament'),
    'unidentified': ('match_id', 'name', 'access', 'side', 'hero_id', *METRICS, 'confirmed_identity'),
}
HEADERS = {
    **MATCH_FIELDS, **PLAYER_DETAIL_FIELDS, 'name': 'Имя / название', 'tournament': 'Турнир',
    'amber_team': 'Команда Amber', 'sapphire_team': 'Команда Sapphire', 'outcome': 'Результат',
    'access': 'Доступ', 'id': 'ID', 'account_count': 'Игроков в составе', 'side': 'Сторона',
    'confirmed_identity': 'Сопоставленная запись',
}
KEYS = {
    'matches': ('match_id',), 'players': ('match_id', 'identity'), 'tournaments': ('id',),
    'teams': ('tournament_id', 'id'), 'rosters': ('tournament_id', 'team_id', 'account_id'),
    'unidentified': ('match_id', 'identity'),
}
DELETE_EFFECTS = {
    'matches': 'Матч и его локальные показатели будут удалены и не восстановятся при повторном получении данных. Исходный финальный снимок HUD и другие матчи сохранятся.',
    'players': 'Будут удалены показатели этого игрока только в выбранном матче.',
    'tournaments': 'Турнир и его составы будут удалены. Матчи сохранятся без назначения турниру.',
    'teams': 'Команда и её состав будут удалены. Матчи сохранятся, ссылки на эту команду будут сняты.',
    'rosters': 'Будет удалена только привязка аккаунта к составу команды.',
}


def record_key(kind, row):
    return tuple(row.get(key) for key in KEYS[kind])


def display_record(kind, row):
    if kind == 'matches':
        return str(row.get('match_id') or '')
    if kind in ('players', 'unidentified'):
        return f"{row.get('name') or '—'} · {row.get('match_id') or '—'}"
    if kind == 'rosters':
        return f"{row.get('account_id') or '—'} · {row.get('team_name') or '—'}"
    return str(row.get('name') or row.get('id') or '—')


def display_cell(kind, row, field, tr):
    if field == 'access':
        if row.get('hidden'):
            return tr('Скрыт локально')
        if row.get('corrected'):
            return tr('Локально исправлено')
        if row.get('localCorrection'):
            return tr('Локальная правка HUD')
        if kind == 'matches' and row.get('deleteMode') == 'hide':
            return tr('Можно скрыть')
        return tr('Можно изменять') if row.get('editable') else tr('Можно удалить') if row.get('deletable') else tr('Только чтение')
    if field == 'account_count':
        return len(row.get('accounts') or ())
    if field == 'outcome':
        if not row.get('final'):
            return tr('Незавершён')
        return tr({2: 'Победа Amber', 3: 'Победа Sapphire'}.get(row.get('winning_side'),
                  'Завершён, победитель неизвестен'))
    if field == 'side':
        return {2: 'Amber', 3: 'Sapphire'}.get(row.get(field), '')
    value = row.get(field)
    if field == 'played_at' and isinstance(value, (int, float)):
        try:
            return datetime.fromtimestamp(value).strftime('%Y-%m-%d %H:%M')
        except (ValueError, OSError, OverflowError):
            return ''
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return value if value is not None else ''


def _numeric_text(text, caption, tr):
    text = text.strip()
    if not text:
        return None
    try:
        result = float(text.replace(',', '.'))
    except ValueError:
        result = -1
    if not isfinite(result) or result < 0:
        raise ValueError(tr('Введите неотрицательное число: {field}', field=caption))
    return result


class DatabaseEditDialog(QDialog):
    """Validates only user-edited fields, leaving unknown values genuinely null."""

    def __init__(self, parent, kind, record, translate, apply):
        super().__init__(parent)
        self.kind, self.record, self.t, self.apply = kind, record, translate, apply
        self.fields = {}
        self.original = {}
        self.setWindowTitle(self.t('Изменить запись'))
        self.setMinimumWidth(460)
        layout = QVBoxLayout(self)
        identity = label(display_record(kind, record))
        identity.setWordWrap(True)
        identity.setProperty('i18nUserData', True)
        identity.setObjectName('workspaceHeading')
        layout.addWidget(identity)
        layout.addWidget(label(self.t('Перед изменением автоматически создаётся резервная копия.'), subtle=True))
        if record.get('localCorrection'):
            layout.addWidget(label(self.t('Изменения коснутся только локальной статистики DSM. Исходные данные HUD Gold сохранятся.'), subtle=True))
        form = QFormLayout()
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.ExpandingFieldsGrow)
        layout.addLayout(form)

        if kind == 'matches':
            self._line(form, 'season', 'Сезон')
            self._line(form, 'duration_seconds', 'Длительность, с', numeric=True)
            if record.get('final'):
                winner = QComboBox()
                options(winner, [(None,self.t('Неизвестен')), (2,'Amber'), (3,'Sapphire')],
                        record.get('winning_side'))
                self.fields['winning_side'] = winner
                self.original['winning_side'] = record.get('winning_side')
                form.addRow(self.t('Победитель'), winner)
            else:
                form.addRow(label(self.t('Подтвердите результат незавершённого матча во вкладке «История».'), subtle=True))
        elif kind == 'players':
            self._line(form, 'name', 'Игрок')
            self._line(form, 'account_id', 'Аккаунт Steam', readonly=bool(record.get('account_id')))
            self._line(form, 'hero_id', 'ID героя')
            if record.get('account_id'):
                form.addRow(label(self.t('Подтверждённый Steam ID нельзя заменить.'), subtle=True))
            layout.addWidget(label(self.t('Показатели матча'), subtle=True))
            metrics = QGridLayout()
            layout.addLayout(metrics)
            for index, key in enumerate(METRICS):
                caption = self.t(HEADERS[key])
                field = self._field(key, caption, numeric=True)
                name = label(caption)
                name.setBuddy(field)
                row, col = divmod(index, 2)
                metrics.addWidget(name, row*2, col)
                metrics.addWidget(field, row*2+1, col)
            metrics.setColumnStretch(0, 1)
            metrics.setColumnStretch(1, 1)
        elif kind in ('teams', 'tournaments'):
            self._line(form, 'name', 'Название')
            if kind == 'teams':
                field = QPlainTextEdit('\n'.join(str(value) for value in record.get('accounts', ())))
                field.setAccessibleName(self.t('Аккаунты состава'))
                field.setPlaceholderText(self.t('Один Steam Account ID или SteamID64 в строке'))
                field.setMinimumHeight(100)
                self.fields['accounts'] = field
                self.original['accounts'] = list(record.get('accounts') or ())
                form.addRow(self.t('Аккаунты состава'), field)
        elif kind == 'rosters':
            self._line(form, 'account_id', 'Аккаунт Steam')
        self.notice = label('', subtle=True)
        self.notice.setProperty('i18nUserData', True)
        layout.addWidget(self.notice)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Save).setText(self.t('Сохранить'))
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(self.t('Отмена'))
        buttons.accepted.connect(self.save)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _field(self, key, caption, *, numeric=False, readonly=False):
        value = self.record.get(key)
        if numeric and isinstance(value, float) and value.is_integer():
            value = int(value)
        field = QLineEdit('' if value is None else str(value))
        field.setAccessibleName(caption)
        field.setReadOnly(readonly)
        if numeric:
            field.setPlaceholderText(self.t('Неизвестно (пусто)'))
        self.fields[key] = field
        self.original[key] = value if numeric or value is None else str(value)
        return field

    def _line(self, form, key, caption, **kwargs):
        text = self.t(caption)
        field = self._field(key, text, **kwargs)
        name = label(text)
        name.setBuddy(field)
        form.addRow(name, field)

    def _changes(self):
        values = {}
        for key, widget in self.fields.items():
            if isinstance(widget, QComboBox):
                value = widget.currentData()
            elif isinstance(widget, QPlainTextEdit):
                value = [item for item in re.split(r'[,;\s]+', widget.toPlainText().strip()) if item]
            else:
                if widget.isReadOnly():
                    continue
                value = widget.text().strip()
                if key in METRICS or key == 'duration_seconds':
                    value = _numeric_text(value, self.t(HEADERS[key]), self.t)
                elif key in ('hero_id', 'account_id') and not value:
                    value = None
                elif key == 'name' and not value:
                    raise ValueError(self.t('Введите название или имя.'))
            if value != self.original[key]:
                values[key] = value
        if self.kind == 'rosters' and 'account_id' in values and not values['account_id']:
            raise ValueError(self.t('Введите Steam Account ID или SteamID64.'))
        metrics = {key: values.pop(key) for key in METRICS if key in values}
        if metrics:
            values['metrics'] = metrics
        return values

    def save(self):
        try:
            values = self._changes()
            if values:
                self.apply(self.kind, self.record, values)
        except (ValueError, OSError, SqliteError) as error:
            self.notice.setText(self.t(str(error)))
            return
        self.accept()


class DatabasePanel(QWidget):
    changed = Signal()

    def __init__(self, store, translate, parent=None, *, open_error=''):
        super().__init__(parent)
        self.store, self.t, self.open_error = store, translate, open_error
        self.texts = TextBindings(self.t)
        self.records = []
        self.last_backup = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        layout.addWidget(self.texts.bind(label('', subtle=True),
            'Локальные записи базы: выберите тип данных, найдите строку, затем измените или удалите её.'))
        filters = QHBoxLayout()
        self.kind = QComboBox()
        self.kind.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.kind.setMinimumContentsLength(16)
        self.texts.bind(self.kind, 'Тип записей', 'setAccessibleName')
        options(self.kind, [(key,self.t(caption)) for key,caption in KINDS.items()], 'matches')
        filters.addWidget(self.kind)
        self.query = QLineEdit()
        self.query.setClearButtonEnabled(True)
        self.texts.bind(self.query, 'Поиск по ID, имени, команде…', 'setPlaceholderText')
        self.texts.bind(self.query, 'Поиск по ID, имени, команде…', 'setAccessibleName')
        filters.addWidget(self.query, 1)
        self.refresh_button = self.texts.bind(QPushButton(), 'Обновить')
        self.refresh_button.clicked.connect(self.refresh)
        filters.addWidget(self.refresh_button)
        layout.addLayout(filters)
        self.count = label('', subtle=True)
        self.count.setProperty('i18nUserData', True)
        layout.addWidget(self.count)
        self.table = searchable_table(self)
        self.table.horizontalHeader().setStretchLastSection(True)
        layout.addWidget(self.table, 1)
        actions = QHBoxLayout()
        self.edit_button = self.texts.bind(QPushButton(), 'Изменить запись…')
        self.edit_button.setObjectName('primary')
        self.edit_button.clicked.connect(self.edit_selected)
        self.delete_button = self.texts.bind(QPushButton(), 'Удалить запись…')
        self.delete_button.clicked.connect(self.delete_selected)
        actions.addWidget(self.edit_button)
        actions.addWidget(self.delete_button)
        actions.addStretch()
        layout.addLayout(actions)
        self.selection_note = label('', subtle=True)
        self.selection_note.setProperty('i18nUserData', True)
        layout.addWidget(self.selection_note)
        self.notice = label('', subtle=True)
        self.notice.setProperty('i18nUserData', True)
        self.notice.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self.notice)
        self.notice.hide()
        self.backup_button = self.texts.bind(QPushButton(), 'Открыть папку резервных копий')
        self.backup_button.clicked.connect(self.open_backup_folder)
        layout.addWidget(self.backup_button, 0, Qt.AlignmentFlag.AlignLeft)
        self.backup_button.hide()
        self.kind.currentIndexChanged.connect(self._change_kind)
        self.query.textChanged.connect(self._filter)
        self.table.selectionModel().currentChanged.connect(self._selection_changed)
        self.table.doubleClicked.connect(lambda _: self.edit_selected())
        self.table.model().modelReset.connect(self._count)
        self.table.model().rowsInserted.connect(self._count)
        self.table.model().rowsRemoved.connect(self._count)
        self._selection_changed()

    def _show_notice(self, text):
        self.notice.setText(text)
        self.notice.setVisible(bool(text))
        self.notice.setToolTip(text)

    def _count(self, *_):
        visible = self.table.model().rowCount()
        self.count.setText(self.t('Записей: {visible} из {total}', visible=visible, total=len(self.records)))
        if self.records and not visible:
            self.selection_note.setText(self.t('По вашему запросу ничего не найдено.'))

    def selected_record(self):
        index = self.table.currentIndex()
        if not index.isValid():
            return None
        source = self.table.model().mapToSource(index)
        return self.records[source.row()] if 0 <= source.row() < len(self.records) else None

    def _selection_key(self):
        row = self.selected_record()
        return record_key(self.kind.currentData(), row) if row else None

    def _restore_selection(self, key):
        self.table.selectionModel().clear()
        if key is not None:
            kind = self.kind.currentData()
            for index, row in enumerate(self.records):
                if record_key(kind, row) != key:
                    continue
                source = self.table.model().sourceModel().index(index, 0)
                target = self.table.model().mapFromSource(source)
                if target.isValid():
                    self.table.setCurrentIndex(target)
                break
        self._selection_changed()

    def _selection_changed(self, *_):
        row = self.selected_record()
        allowed = bool(self.store and row and row.get('editable'))
        self.edit_button.setEnabled(allowed)
        kind = self.kind.currentData()
        deletable = bool(self.store and row and
            (row.get('deletable', row.get('editable')) if kind == 'matches' else row.get('editable')))
        restorable = bool(self.store and row and kind == 'matches' and row.get('restorable'))
        self.delete_button.setEnabled(restorable or deletable and kind in DELETE_EFFECTS)
        action = ('Восстановить в статистике…' if restorable else
                  'Скрыть из статистики…' if row and kind == 'matches' and row.get('deleteMode') == 'hide' else 'Удалить запись…')
        self.delete_button.setText(self.t(action))
        if row:
            description = display_record(self.kind.currentData(),row)
            if not allowed or row.get('localCorrection') or row.get('corrected'):
                reason = self.t(row.get('reason') or '')
            else:
                reason = self.t('Перед изменением автоматически создаётся резервная копия.')
            self.selection_note.setText(f'{description} · {reason}' if reason else description)
        else:
            self.selection_note.setText(self.t('Выберите запись в таблице.'))
        self._count()

    def _show_rows(self, key=None):
        kind = self.kind.currentData()
        columns = COLUMNS[kind]
        changed_columns = tuple(columns) != getattr(self, '_shown_columns', ())
        replace_rows(self.table, [self.t('Игрок' if field == 'name' and kind in ('players','unidentified') else HEADERS[field]) for field in columns],
                     [[display_cell(kind,row,field,self.t) for field in columns] for row in self.records])
        if changed_columns:
            self._shown_columns = tuple(columns)
            widths = {'match_id':112,'played_at':146,'outcome':135,'duration_seconds':110,
                      'name':156,'account_id':116,'access':150,'kills':90,'deaths':85,'assists':85}
            for index, field in enumerate(columns):
                self.table.setColumnWidth(index,widths.get(field,125))
        self._restore_selection(key)
        self._count()

    def refresh(self, *_):
        key = self._selection_key()
        if not self.store:
            self.records = []
            self._show_rows()
            self._show_notice(self.t('История недоступна. Изменения отключены.') +
                              (f' {self.open_error}' if self.open_error else ''))
            self.kind.setEnabled(False)
            self.query.setEnabled(False)
            self.refresh_button.setEnabled(False)
            return
        try:
            self.records = list(self.store.database_records(self.kind.currentData()))
        except (ValueError, OSError, SqliteError) as error:
            self.records = []
            self._show_notice(self.t(str(error)))
        self._show_rows(key)

    def _filter(self, query):
        key = self._selection_key()
        self.table.model().set_query(query)
        self._restore_selection(key)
        self._count()

    def _change_kind(self, *_):
        self.table.selectionModel().clear()
        self.records = []
        self.refresh()

    def retranslate(self):
        self.texts.update()
        options(self.kind, [(key,self.t(caption)) for key,caption in KINDS.items()],self.kind.currentData())
        self._show_rows(self._selection_key())

    def _team(self, row):
        team = next((item for item in self.store.database_records('teams')
                     if item['id'] == row['team_id'] and item['tournament_id'] == row['tournament_id']),None)
        if not team or not team.get('editable') or row['account_id'] not in team.get('accounts',()):
            raise ValueError(self.t('Запись больше недоступна. Обновите список.'))
        return team

    def _complete(self, result):
        self.refresh()
        path = result.get('backupPath')
        if path:
            self.last_backup = Path(path)
            self.backup_button.show()
            self._show_notice(self.t('Изменения сохранены. Резервная копия: {path}', path=str(path)))
        else:
            self._show_notice(self.t('Изменения сохранены.'))
        self.changed.emit()

    def open_backup_folder(self):
        if self.last_backup is not None:
            if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.last_backup.parent.resolve()))):
                self._show_notice(self.t('Папка резервных копий: {path}', path=str(self.last_backup.parent)))

    def apply_edit(self, kind, row, fields):
        if not row.get('editable'):
            raise ValueError(self.t('Эта запись доступна только для чтения.'))
        if kind == 'matches':
            result = self.store.edit_match(row['match_id'], **fields, confirmed=True)
        elif kind == 'players':
            result = self.store.edit_player_result(row['match_id'], row['identity'], **fields, confirmed=True)
        elif kind == 'tournaments':
            result = self.store.edit_tournament(row['id'], fields['name'], confirmed=True)
        elif kind == 'teams':
            result = self.store.edit_team(row['tournament_id'], row['id'], fields.get('name',row['name']),
                                          fields.get('accounts',row['accounts']), confirmed=True)
        elif kind == 'rosters':
            team = self._team(row)
            accounts = [fields['account_id'] if value == row['account_id'] else value for value in team['accounts']]
            result = self.store.edit_team(row['tournament_id'],row['team_id'],team['name'],accounts,confirmed=True)
        else:
            raise ValueError(self.t('Эта запись доступна только для чтения.'))
        self._complete(result)

    def edit_selected(self):
        row = self.selected_record()
        if row and row.get('editable') and self.store:
            DatabaseEditDialog(self,self.kind.currentData(),row,self.t,self.apply_edit).exec()

    def _confirm_delete(self, kind, row):
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setTextFormat(Qt.TextFormat.PlainText)
        name = display_record(kind,row)
        if kind == 'matches' and row.get('restorable'):
            title = 'Восстановить матч?'
            message = self.t('Вернуть матч {record} в статистику и экспорт?', record=name)
            effect = 'Локальная статистика матча снова будет видна в отчётах. Исходные данные Gold сохранятся.'
            action = 'Восстановить'
        elif kind == 'matches' and row.get('deleteMode') == 'hide':
            title = 'Скрыть матч?'
            message = self.t('Скрыть матч {record} из локальной статистики и экспорта?', record=name)
            effect = 'Исходный HUD Gold и архив не изменятся. Повторный импорт не вернёт матч в отчёты.'
            action = 'Скрыть'
        else:
            title = 'Удалить запись?'
            message = self.t('Удалить: {record}?', record=name)
            effect = DELETE_EFFECTS[kind]
            action = 'Удалить'
        body = self.t(effect)
        if action == 'Удалить' and row.get('localCorrection'):
            body += ' ' + self.t('Исходные данные HUD Gold сохранятся.')
        box.setWindowTitle(self.t(title))
        box.setText(message)
        box.setInformativeText(body + '\n' +
                               self.t('Перед изменением автоматически создаётся резервная копия.'))
        box.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        box.button(QMessageBox.StandardButton.Yes).setText(self.t(action))
        box.button(QMessageBox.StandardButton.No).setText(self.t('Отмена'))
        box.setDefaultButton(QMessageBox.StandardButton.No)
        box.setEscapeButton(QMessageBox.StandardButton.No)
        return box.exec() == QMessageBox.StandardButton.Yes

    def delete_selected(self):
        kind, row = self.kind.currentData(), self.selected_record()
        if not self.store or not row or kind not in DELETE_EFFECTS:
            return
        deletable = row.get('deletable', row.get('editable')) if kind == 'matches' else row.get('editable')
        restorable = kind == 'matches' and row.get('restorable')
        if not deletable and not restorable:
            return
        if not self._confirm_delete(kind,row):
            return
        try:
            if restorable:
                result = self.store.restore_hidden_match(row['match_id'],confirmed=True)
            elif kind == 'matches':
                result = self.store.delete_match(row['match_id'],confirmed=True)
            elif kind == 'players':
                result = self.store.delete_player_result(row['match_id'],row['identity'],confirmed=True)
            elif kind == 'tournaments':
                result = self.store.delete_tournament(row['id'],confirmed=True)
            elif kind == 'teams':
                result = self.store.delete_team(row['tournament_id'],row['id'],confirmed=True)
            else:
                team = self._team(row)
                accounts = [value for value in team['accounts'] if value != row['account_id']]
                result = self.store.edit_team(row['tournament_id'],row['team_id'],team['name'],accounts,confirmed=True)
        except (ValueError, OSError, SqliteError) as error:
            self._show_notice(self.t(str(error)))
            return
        self._complete(result)
