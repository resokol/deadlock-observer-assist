"""Manual, explicitly published JSON drafts and local HUD overlay table exports.

Only known overlay snapshots are exported as live data. Empty templates are
separate from recorded data, and edits never replace statistics or history.
"""
import json
from collections.abc import Mapping
from datetime import datetime
from pathlib import Path
from tempfile import mkdtemp

from PySide6.QtCore import QIODevice, QSaveFile, QSignalBlocker, QTimer, Qt
from PySide6.QtGui import QFontDatabase, QTextCursor
from PySide6.QtWidgets import (
    QApplication, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QGridLayout, QHBoxLayout, QHeaderView, QLineEdit,
    QPlainTextEdit, QPushButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)

from observer_assist.hero_stats import PLAYER_CARD_FIELDS
from observer_assist.hud_export import OVERLAYS, encode_export, overlay_export
from observer_assist.match_stats import match_stats
from observer_assist.tournament_analytics import tournament_analytics
from .qt_widgets import TextBindings, label, options, table_view
from .field_view import FIELD_CAPTIONS, SOURCE_CAPTIONS


OVERLAY_CAPTIONS = {
    'stats': 'Таблица матча',
    'hero-stats': 'Статистика героев',
    'player-card': 'Карточка выбранного игрока',
    'fight-recap': 'Сводка боя',
    'purchases': 'История покупок',
    'overview': 'Обзор команд',
    'tournament-analytics': 'Мегасводка турнира',
}
MANUAL_PRESETS = ('custom', 'all', *OVERLAYS)
MAX_JSON_BYTES = 32 * 1024 * 1024
DRAFT_KEY = 'manualJson/drafts'
PUBLISHED_KEY = 'manualJson/published'
PRESET_KEY = 'manualJson/preset'
FORMAT_KEY = 'manualJson/format'


def overlay_caption(identifier, translate):
    return f'Alt+{OVERLAYS.index(identifier) + 1} · {translate(OVERLAY_CAPTIONS[identifier])}'


def overlay_choices(translate, *, custom=False):
    return ([('custom', translate('Свободный JSON'))] if custom else []) + [
        ('all', translate('Все оверлеи (Alt+1–7)')),
        *((identifier, overlay_caption(identifier, translate)) for identifier in OVERLAYS),
    ]


def overlay_data(payload):
    """Project the exact received overlay values, with narrow old-HUD fallbacks."""
    sources = payload.get('sources') if isinstance(payload, dict) else None
    if not isinstance(sources, dict):
        return {}
    direct = sources.get('overlays')
    direct = direct if isinstance(direct, dict) else {}
    hud = sources.get('hud')
    hud = hud if isinstance(hud, dict) else {}
    # Older HUDs already send these overlay-specific schemas. Never synthesize
    # a Player Card, Purchase History or tournament result from a roster.
    legacy = {
        'stats': (sources.get('match'), hud.get('match')),
        'hero-stats': (sources.get('heroes'), hud.get('heroes')),
        'fight-recap': (sources.get('recap'), hud.get('fightRecap')),
    }
    result = {}
    for identifier in OVERLAYS:
        for value in (direct.get(identifier), *legacy.get(identifier, ())):
            if isinstance(value, dict):
                result[identifier] = value
                break
    return result


def _blank_fields(*keys):
    return dict.fromkeys(keys)


def _blank_teams(player, *team_fields):
    # Known game side/slot structure only. No invented names or statistics.
    from copy import deepcopy
    return [{'side': side, **_blank_fields('name', *team_fields),
             'players': [deepcopy(player) for _ in range(6)]} for side in (2, 3)]


def empty_template(identifier):
    """Editable, pre-match field skeletons; every unknown value is null."""
    if identifier == 'custom':
        return {}
    if identifier == 'all':
        return {name: empty_template(name) for name in OVERLAYS}
    basic = _blank_fields('name', 'displayName', 'hero', 'heroId', 'souls', 'kills', 'deaths',
                          'assists', 'heroDamage', 'objectiveDamage', 'heroHealing', 'level')
    history = _blank_fields('matches', 'wins', 'winRate', 'avgHeroDamage', 'soulsPerMinute')
    if identifier == 'stats':
        return {**match_stats(None), 'teams': _blank_teams(basic, 'netWorth', 'kills')}
    if identifier == 'hero-stats':
        player = {**_blank_fields('name', 'displayName', 'hero', 'heroId', 'lane', 'rank', 'heroDamage'),
                  'history': history}
        return {'version': 1, 'status': 'waiting', 'matchId': None, 'gameClock': None,
                'historyStatus': 'waiting', 'teams': _blank_teams(player), 'lanes': []}
    if identifier == 'player-card':
        return {'preview': False, 'historyStatus': 'waiting', 'fields': list(PLAYER_CARD_FIELDS),
                'player': {**_blank_fields('name', 'side', 'hero', 'rank'), 'kda': [None]*3,
                           'history': history}}
    if identifier == 'fight-recap':
        return {'version': 1, 'status': 'waiting', 'matchId': None,
                'recap': {**_blank_fields('id', 'firstKillSeconds', 'lastKillSeconds', 'windowStartSeconds',
                                         'windowEndSeconds', 'phase', 'winnerSide'),
                          'teams': _blank_teams(_blank_fields('side', 'name', 'hero', 'heroId',
                                          'kills', 'deaths', 'assists', 'heroDamage'), 'kills', 'soulsFromKills'),
                          'events': [{'id': None, 'gameSeconds': None,
                                      'actor': _blank_fields('side','name','hero','heroId'),
                                      'target': _blank_fields('side','name','hero','heroId'), 'souls': None}]}}
    if identifier in ('purchases', 'overview'):
        selected = {**_blank_fields('player', 'hero', 'hp', 'maxHp', 'souls', 'unsecuredSouls'),
                    'purchaseHistory': [_blank_fields('itemId','name','gameSeconds','tier')],
                    'abilitySlots': [], 'itemSlots': [], 'items': []}
        teams = _blank_teams({**basic, 'loadout': []}, 'netWorth', 'kills')
        return {'telemetry': {'version': 1, 'gameClock': None, 'teams': teams, 'selected': selected},
                'match': empty_template('stats'), 'panel': identifier}
    if identifier == 'tournament-analytics':
        return tournament_analytics(None)
    raise ValueError('Unknown overlay.')


def _children(value):
    if isinstance(value, Mapping):
        return value.items()
    if isinstance(value, list):
        return enumerate(value)
    return ()


def ready_blocks(payload):
    """Exact available blocks, including nested objects, arrays and fields.

    A path uses actual JSON keys and numeric array indices. No data is
    fabricated or inferred; empty objects, null and zero are valid blocks.
    """
    if not isinstance(payload, Mapping):
        return {}
    result = {}
    pending = [((), payload)]
    while pending:
        path, value = pending.pop()
        if path:
            result[path] = value
        pending.extend(((*path, key), child) for key, child in reversed(list(_children(value))))
    return result


class ReadyBlocksDialog(QDialog):
    """Pick a whole source/overlay or expand it down to an individual field."""
    def __init__(self, payload, translate, parent=None):
        super().__init__(parent)
        self.t = translate
        self.setWindowTitle(translate('Добавить готовый блок JSON'))
        self.resize(630, 500)
        self._values = {}
        layout = QVBoxLayout(self)
        layout.addWidget(label(translate('Выберите готовый блок или раскройте его до нужного поля. В черновик попадёт выбранное значение.'), subtle=True))
        self.tree = QTreeWidget(self)
        self.tree.setHeaderLabels([translate('Блок / поле'), translate('Данные')])
        self.tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.tree.header().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.tree.setAccessibleName(translate('Готовые блоки данных'))
        layout.addWidget(self.tree, 1)
        self.key = QLineEdit(self)
        self.key.setPlaceholderText(translate('Имя поля в вашем JSON'))
        self.key.setAccessibleName(translate('Имя поля в вашем JSON'))
        layout.addWidget(self.key)
        self.preview = QPlainTextEdit(self, readOnly=True)
        self.preview.setMaximumHeight(95)
        self.preview.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        self.preview.setAccessibleName(translate('Предпросмотр блока'))
        layout.addWidget(self.preview)
        buttons = QDialogButtonBox(self)
        self.accept_button = buttons.addButton(translate('Добавить блок'), QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.addButton(translate('Отмена'), QDialogButtonBox.ButtonRole.RejectRole)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.tree.itemExpanded.connect(self._expand)
        self.tree.currentItemChanged.connect(self._selected)
        self.accept_button.setEnabled(False)
        sources = payload.get('sources') if isinstance(payload, Mapping) else None
        if isinstance(sources, Mapping):
            incoming = self._add(self.tree, ('sources',), sources, translate('Текущие входящие данные'))
            for key, value in sources.items():
                caption = translate(SOURCE_CAPTIONS.get(key, key))
                self._add(incoming, ('sources', key), value, caption)
            incoming.setExpanded(True)
        if isinstance(payload, Mapping):
            for key, value in payload.items():
                if key != 'sources':
                    self._add(self.tree, (key,), value, translate({'table':'Таблица', 'broadcast_tables':'Эфирные таблицы', 'local_history':'Локальная история'}.get(key, str(key))))
        overlays = QTreeWidgetItem(self.tree, [translate('Готовые оверлеи (Alt+1–7)')])
        snapshots = overlay_data(payload)
        for name in OVERLAYS:
            if name in snapshots:
                self._add(overlays, ('overlays', name), snapshots[name], overlay_caption(name, translate))
            else:
                self._add(overlays, ('templates', name), empty_template(name),
                          overlay_caption(name, translate) + ' · ' + translate('шаблон'))
        overlays.setExpanded(True)

    def _add(self, parent, path, value, caption=None):
        if isinstance(value, Mapping):
            summary = self.t('Полей: {count}', count=len(value))
        elif isinstance(value, list):
            summary = self.t('Элементов: {count}', count=len(value))
        else:
            summary = json.dumps(value, ensure_ascii=False)[:95]
        raw_name = str(path[-1])
        translated = self.t(FIELD_CAPTIONS.get(raw_name, raw_name))
        name = caption if caption is not None else (f'{translated} · {raw_name}' if translated != raw_name else raw_name)
        if isinstance(path[-1], int):
            label_value = value.get('displayName') or value.get('name') if isinstance(value, Mapping) else None
            name = f'[{path[-1] + 1}]' + (f' · {label_value}' if isinstance(label_value, str) else '')
        item = QTreeWidgetItem(parent, [name, summary])
        identity = len(self._values) + 1
        item.setData(0, Qt.ItemDataRole.UserRole, identity)
        self._values[identity] = (path, value)
        if isinstance(value, (Mapping, list)) and value:
            item.setChildIndicatorPolicy(QTreeWidgetItem.ChildIndicatorPolicy.ShowIndicator)
        return item

    def _entry(self, item):
        return self._values.get(item.data(0, Qt.ItemDataRole.UserRole)) if item else None

    def _expand(self, item):
        entry = self._entry(item)
        if entry and item.childCount() == 0:
            path, value = entry
            for key, child in _children(value):
                self._add(item, (*path, key), child)

    def _selected(self, item, _previous=None):
        entry = self._entry(item)
        self.accept_button.setEnabled(entry is not None)
        if not entry:
            self.key.clear()
            self.preview.clear()
            return
        path, value = entry
        # The top-level source/overlay is a useful default key. Nested fields
        # get a path-based key, so adding two players does not overwrite one.
        useful = path[1:] if len(path) > 1 and path[0] in ('sources', 'overlays', 'templates') else path
        self.key.setText('_'.join(str(x + 1) if isinstance(x, int) else str(x) for x in useful))
        self.preview.setPlainText(json.dumps(value, ensure_ascii=False, indent=2)[:4000])

    def selected_block(self):
        entry = self._entry(self.tree.currentItem())
        return (self.key.text().strip(), entry[1]) if entry else None


def _json_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('Duplicate JSON key.')
        result[key] = value
    return result


def _invalid_constant(value):
    raise ValueError('Non-finite JSON number.')


def encoded_json(text, *, compact=False):
    """Strictly validate JSON, including scalars; return immutable wire bytes."""
    if not isinstance(text, str) or len(text.encode('utf-8')) > MAX_JSON_BYTES:
        raise ValueError('JSON exceeds 32 MiB.')
    try:
        value = json.loads(text, object_pairs_hook=_json_pairs, parse_constant=_invalid_constant)
        encoded = json.dumps(value, ensure_ascii=False, allow_nan=False,
                             **({'separators': (',', ':')} if compact else {'indent': 2})).encode('utf-8')
    except RecursionError as error:
        raise ValueError('JSON is nested too deeply.') from error
    if len(encoded) > MAX_JSON_BYTES:
        raise ValueError('JSON exceeds 32 MiB.')
    return encoded


def overlay_csv(payload, identifier):
    """Return a versioned, formula-safe Gold CSV; one column identifies scope."""
    snapshots = overlay_data(payload)
    if identifier == 'all':
        selected = snapshots.items()
    elif identifier in OVERLAYS and identifier in snapshots:
        selected = ((identifier, snapshots[identifier]),)
    else:
        raise ValueError('No data for this overlay.')
    rows = []
    for name, value in selected:
        rows.extend(overlay_export(name, value)['rows'])
    if not rows:
        raise ValueError('No overlay data.')
    csv, _ = encode_export({'rows': rows}, 'csv')
    # Excel detects UTF-8 correctly; the shared Gold importer accepts the BOM.
    return b'\xef\xbb\xbf' + csv


def write_overlay_files(directory, payload):
    """Never overwrite an earlier export; all available overlays get own files."""
    snapshots = overlay_data(payload)
    if not snapshots:
        raise ValueError('No overlay data.')
    content = {name: overlay_csv(payload, name) for name in snapshots}
    stamp = datetime.now().strftime('%Y%m%d-%H%M%S')
    folder = Path(mkdtemp(prefix=f'Deadlock-overlays-{stamp}-', dir=str(directory)))
    try:
        for name, csv in content.items():
            with (folder / f'{name}.csv').open('xb') as output:
                output.write(csv)
    except OSError:
        # The new folder is ours exclusively. Don't leave partial data and
        # never remove anything beyond files we attempted to write.
        for name in content:
            try:
                (folder / f'{name}.csv').unlink(missing_ok=True)
            except OSError:
                pass
        try:
            folder.rmdir()
        except OSError:
            pass
        raise
    return folder


def _write_atomic(path, data):
    output = QSaveFile(str(path))
    if not output.open(QIODevice.OpenModeFlag.WriteOnly):
        raise OSError(output.errorString())
    if output.write(data) != len(data):
        output.cancelWriting()
        raise OSError(output.errorString())
    if not output.commit():
        raise OSError(output.errorString())


class ManualJsonPanel(QWidget):
    """Explicitly publish each preset's last validated document, not the draft."""
    def __init__(self, settings, source, publish, link, open_network, translate, parent=None):
        super().__init__(parent)
        self.settings, self.source, self.publish, self.link = settings, source, publish, link
        self.open_network, self.t = open_network, translate
        self.texts = TextBindings(translate)
        self._drafts = self._saved_texts(DRAFT_KEY)
        self._published = {}
        for identifier, text in self._saved_texts(PUBLISHED_KEY).items():
            try:
                encoded_json(text, compact=True)
                raw = text.encode('utf-8')
                self.publish(identifier, raw)
            except (ValueError, OSError):
                continue
            self._published[identifier] = text
        self._active = settings.value(PRESET_KEY, 'custom', type=str)
        if self._active not in MANUAL_PRESETS:
            self._active = 'custom'
        self._format = settings.value(FORMAT_KEY, 'pretty', type=str)
        if self._format not in ('pretty', 'compact'):
            self._format = 'pretty'
        self.message = ('Выберите оверлей или введите собственный JSON.', {})

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        layout.addWidget(self.texts.bind(label('', subtle=True),
            'Соберите JSON из готовых блоков или отредактируйте вручную. В сети остаётся только опубликованный документ.'))

        bar = QGridLayout()
        bar.setColumnStretch(0, 1)
        self.preset_selector = QComboBox()
        self.preset_selector.setProperty('i18nUserData', True)
        self.preset_selector.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.preset_selector.setMinimumContentsLength(14)
        self.texts.bind(self.preset_selector, 'Набор JSON', 'setAccessibleName')
        bar.addWidget(self.preset_selector, 0, 0)
        self.load_button = self.texts.bind(QPushButton(), 'Загрузить данные HUD')
        self.load_button.clicked.connect(self.load_data)
        bar.addWidget(self.load_button, 0, 1)
        self.template_button = self.texts.bind(QPushButton(), 'Пустой шаблон')
        self.template_button.clicked.connect(self.load_template)
        bar.addWidget(self.template_button, 0, 2)
        self.blocks_button = self.texts.bind(QPushButton(), 'Добавить готовый блок…')
        self.blocks_button.clicked.connect(self.choose_block)
        bar.addWidget(self.blocks_button, 2, 0, 1, 3)
        self.format_selector = QComboBox()
        self.format_selector.setProperty('i18nUserData', True)
        self.texts.bind(self.format_selector, 'Формат JSON', 'setAccessibleName')
        bar.addWidget(self.format_selector, 1, 0)
        self.format_button = self.texts.bind(QPushButton(), 'Форматировать JSON')
        self.format_button.clicked.connect(self.format_document)
        bar.addWidget(self.format_button, 1, 1)
        self.publish_button = self.texts.bind(QPushButton(), 'Опубликовать JSON')
        self.publish_button.setObjectName('primary')
        self.publish_button.clicked.connect(self.publish_document)
        bar.addWidget(self.publish_button, 1, 2)
        layout.addLayout(bar)

        self.editor = QPlainTextEdit()
        self.editor.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        self.editor.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.editor.setMinimumHeight(150)
        self.texts.bind(self.editor, 'Редактор JSON', 'setAccessibleName')
        layout.addWidget(self.editor, 1)
        self.status = label('', subtle=True)
        self.status.setProperty('i18nUserData', True)
        layout.addWidget(self.status)

        footer = QHBoxLayout()
        self.url = QLineEdit(readOnly=True)
        self.texts.bind(self.url, 'URL опубликованного JSON', 'setAccessibleName')
        self.texts.bind(self.url, 'URL появится после публикации и открытия LAN-доступа', 'setPlaceholderText')
        footer.addWidget(self.url, 1)
        self.copy_button = self.texts.bind(QPushButton(), 'Копировать URL')
        self.copy_button.clicked.connect(self.copy_url)
        footer.addWidget(self.copy_button)
        self.network_button = self.texts.bind(QPushButton(), 'Настроить LAN')
        self.network_button.clicked.connect(self.open_network)
        footer.addWidget(self.network_button)
        layout.addLayout(footer)

        self._save_timer = QTimer(self, interval=750, singleShot=True)
        self._save_timer.timeout.connect(self._sync)
        self.preset_selector.currentIndexChanged.connect(self._change_preset)
        self.format_selector.currentIndexChanged.connect(self._change_format)
        self.editor.textChanged.connect(self._edited)
        self.retranslate()
        self._display_draft()

    def _saved_texts(self, key):
        stored = self.settings.value(key, {}, type=dict)
        result = {}
        for identifier, text in stored.items():
            if identifier not in MANUAL_PRESETS or not isinstance(text, str):
                continue
            try:
                if len(text.encode('utf-8')) <= MAX_JSON_BYTES:
                    result[identifier] = text
            except UnicodeError:
                continue
        return result

    def _sync(self):
        try:
            self.settings.sync()
        except OSError:
            self._message('Не удалось сохранить черновик JSON на диск.')

    def _remember(self):
        # In-memory settings are updated immediately, so closing the manager
        # before the debounce timer fires still preserves the latest edit.
        text = self.editor.toPlainText()
        self.settings.setValue(PRESET_KEY, self._active)
        self.settings.setValue(FORMAT_KEY, self._format)
        try:
            if len(text.encode('utf-8')) > MAX_JSON_BYTES:
                return
        except UnicodeError:
            return
        self._drafts[self._active] = text
        self.settings.setValue(DRAFT_KEY, dict(self._drafts))
        self._save_timer.start()

    def _message(self, source, **values):
        self.message = source, values
        rendered = self.t(source, **values)
        if self.status.text() != rendered:
            self.status.setText(rendered)

    def _display_draft(self):
        text = self._drafts.get(self._active)
        has_draft = text is not None
        if text is None:
            text = json.dumps(empty_template(self._active), ensure_ascii=False, indent=2)
        with QSignalBlocker(self.editor):
            self.editor.setPlainText(text)
        if has_draft:
            self._message('Черновик восстановлен.')
        else:
            self._message('Пустой шаблон. Загрузите текущие данные или заполните его вручную.')
        self.refresh_network()

    def _change_preset(self, *_):
        identifier = self.preset_selector.currentData()
        if identifier not in MANUAL_PRESETS or identifier == self._active:
            return
        self._remember()
        self._active = identifier
        self.settings.setValue(PRESET_KEY, identifier)
        self._display_draft()
        self._save_timer.start()

    def _change_format(self, *_):
        choice = self.format_selector.currentData()
        if choice in ('compact', 'pretty'):
            self._format = choice
            self.settings.setValue(FORMAT_KEY, choice)
            self._save_timer.start()

    def _edited(self):
        self._remember()
        self._message('Черновик изменён. В сети остаётся последний опубликованный JSON.'
                      if self._active in self._published else
                      'Черновик изменён. Нажмите «Опубликовать JSON».')

    def _replace_editor(self, text):
        # A load/template/format operation remains undoable; no lost draft if
        # the operator accidentally clicks the wrong button.
        cursor = self.editor.textCursor()
        cursor.beginEditBlock()
        cursor.select(QTextCursor.SelectionType.Document)
        cursor.insertText(text)
        cursor.endEditBlock()
        cursor.movePosition(QTextCursor.MoveOperation.Start)
        self.editor.setTextCursor(cursor)

    def _render_value(self, value):
        try:
            text = json.dumps(value, ensure_ascii=False, allow_nan=False,
                              indent=2 if self._format == 'pretty' else None,
                              separators=(',', ':') if self._format == 'compact' else None)
            if len(text.encode('utf-8')) > MAX_JSON_BYTES:
                raise ValueError('JSON exceeds 32 MiB.')
            self._replace_editor(text)
        except (ValueError, RecursionError) as error:
            self._message('Некорректный JSON: {error}', error=str(error))
            return False
        return True

    def choose_block(self):
        dialog = ReadyBlocksDialog(self.source(), self.t, self)
        try:
            if dialog.exec() == QDialog.DialogCode.Accepted:
                block = dialog.selected_block()
                if block is not None:
                    self.insert_block(*block)
        finally:
            dialog.deleteLater()

    def insert_block(self, key, value):
        """Add one exact value to a draft, never publishing or overwriting."""
        raw = self._validated()
        if raw is None:
            return False
        document = json.loads(raw)
        if isinstance(document, dict):
            if not isinstance(key, str) or not key.strip():
                self._message('Введите имя поля для нового блока.')
                return False
            key = key.strip()
            if key in document:
                self._message('Поле «{key}» уже существует. Выберите новое имя.', key=key)
                return False
            document[key] = value
        elif isinstance(document, list):
            document.append(value)
        else:
            self._message('Для добавления блока используйте JSON-объект или массив.')
            return False
        if not self._render_value(document):
            return False
        self._message('Блок добавлен. Для передачи в сеть нажмите «Опубликовать JSON».')
        return True

    def load_data(self):
        payload = self.source()
        snapshots = overlay_data(payload)
        if self._active == 'custom':
            # Loading HUD data still means live sources/table, not the entire
            # local database. Extra ready blocks are explicit operator choices.
            value = {key: payload[key] for key in ('version', 'sources', 'table') if key in payload} if isinstance(payload, dict) and payload.get('sources') else None
        elif self._active == 'all':
            value = snapshots or None
        else:
            value = snapshots.get(self._active)
        if value is None:
            self._message('Данные этого оверлея ещё не получены. Используйте пустой шаблон или подключите HUD.')
            return
        if self._render_value(value):
            if self._active == 'all':
                self._message('Загружены данные оверлеев: {available} из {total}.', available=len(snapshots), total=len(OVERLAYS))
            else:
                self._message('Текущие данные загружены. Можно редактировать и публиковать.')

    def load_template(self):
        if self._render_value(empty_template(self._active)):
            self._message('Пустой шаблон. Загрузите текущие данные или заполните его вручную.')

    def _validated(self):
        try:
            return encoded_json(self.editor.toPlainText(), compact=self._format == 'compact')
        except ValueError as error:
            self._message('Некорректный JSON: {error}', error=str(error))
            return None

    def format_document(self):
        raw = self._validated()
        if raw is not None:
            self._replace_editor(raw.decode('utf-8'))
            self._message('JSON проверен и отформатирован.')

    def publish_document(self):
        raw = self._validated()
        if raw is None:
            return
        try:
            self.publish(self._active, raw)
        except (OSError, ValueError) as error:
            self._message('Не удалось опубликовать JSON: {error}', error=str(error))
            return
        self._published[self._active] = raw.decode('utf-8')
        self.settings.setValue(PUBLISHED_KEY, dict(self._published))
        self._remember()
        self.refresh_network()
        self._message('JSON опубликован. Ссылка готова.' if self.url.text() else
                      'JSON подготовлен. Откройте LAN-доступ для получения ссылки.')
        self._save_timer.stop()
        self._sync()

    def refresh_network(self):
        link = self.link(self._active)
        url = link if self._active in self._published and link else ''
        if self.url.text() != url:
            self.url.setText(url)
            self.url.setCursorPosition(0)
        self.copy_button.setEnabled(bool(url))
        self.network_button.setVisible(not bool(link))
        if self.message[0] in ('JSON опубликован. Ссылка готова.',
                                'JSON подготовлен. Откройте LAN-доступ для получения ссылки.'):
            self._message('JSON опубликован. Ссылка готова.' if url else
                          'JSON подготовлен. Откройте LAN-доступ для получения ссылки.')

    def copy_url(self):
        if self.url.text():
            QApplication.clipboard().setText(self.url.text())
            self._message('Скопировано.')

    def retranslate(self):
        self.texts.update()
        options(self.preset_selector, overlay_choices(self.t, custom=True), self._active)
        options(self.format_selector, [('pretty', self.t('Многострочный JSON')),
                                       ('compact', self.t('JSON в одну строку'))], self._format)
        self._message(self.message[0], **self.message[1])
        self.refresh_network()


class OverlayTablesPanel(QWidget):
    """One-click refresh and local CSV, selected or all, using Gold row schemas."""
    def __init__(self, source, translate, parent=None):
        super().__init__(parent)
        self.source, self.t = source, translate
        self.texts = TextBindings(translate)
        self.message = ('', {})
        self._available = {}
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        layout.addWidget(self.texts.bind(label('', subtle=True),
            'Сохраните текущие данные HUD в таблицу CSV. Один общий файл или отдельный файл для каждого доступного оверлея.'))
        actions = QHBoxLayout()
        self.selector = QComboBox()
        self.selector.setProperty('i18nUserData', True)
        self.selector.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.selector.setMinimumContentsLength(12)
        self.texts.bind(self.selector, 'Оверлей', 'setAccessibleName')
        self.selector.currentIndexChanged.connect(self._update_actions)
        actions.addWidget(self.selector, 1)
        self.refresh_button = self.texts.bind(QPushButton(), 'Обновить')
        self.refresh_button.clicked.connect(self.refresh)
        actions.addWidget(self.refresh_button)
        layout.addLayout(actions)
        self.table = table_view(self)
        self.table.horizontalHeader().setStretchLastSection(False)
        self.table.clicked.connect(lambda index: self.selector.setCurrentIndex(
            self.selector.findData(OVERLAYS[index.row()])) if index.isValid() else None)
        layout.addWidget(self.table, 1)
        self.status = label('', subtle=True)
        self.status.setProperty('i18nUserData', True)
        layout.addWidget(self.status)
        buttons = QHBoxLayout()
        self.export_button = self.texts.bind(QPushButton(), 'Сохранить CSV…')
        self.export_button.setObjectName('primary')
        self.export_button.clicked.connect(self.choose_file)
        buttons.addWidget(self.export_button)
        self.export_all_button = self.texts.bind(QPushButton(), 'Все отдельными CSV…')
        self.export_all_button.clicked.connect(self.choose_directory)
        buttons.addWidget(self.export_all_button)
        buttons.addStretch(1)
        layout.addLayout(buttons)
        self.retranslate()
        self.refresh()

    def _update_actions(self, *_):
        selected = self.selector.currentData()
        self.export_button.setEnabled(bool(self._available) if selected == 'all' else selected in self._available)
        self.export_all_button.setEnabled(bool(self._available))

    def _message(self, source, **values):
        self.message = source, values
        self.status.setText(self.t(source, **values))

    def _render(self):
        rows = [(overlay_caption(name, self.t),
                 self.t('Доступно') if name in self._available else self.t('Нет источника'),
                 self._available.get(name, '—')) for name in OVERLAYS]
        self.table.model().replace(tuple(self.t(value) for value in ('Оверлей', 'Статус', 'Строки CSV')), rows)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self._update_actions()

    def _set_snapshot(self, payload):
        self._available = {name: len(overlay_export(name, value)['rows'])
                           for name, value in overlay_data(payload).items()}
        self._render()
        self._message('Доступно оверлеев: {available} из {total}.', available=len(self._available), total=len(OVERLAYS))

    def refresh(self):
        self._set_snapshot(self.source())

    def choose_file(self):
        selected = self.selector.currentData()
        name = f'Deadlock-{selected}-overlays.csv' if selected == 'all' else f'Deadlock-{selected}.csv'
        path, _ = QFileDialog.getSaveFileName(self, self.t('Сохранить CSV…'), name, 'CSV (*.csv)')
        if path:
            self.export_file(path)

    def export_file(self, path):
        payload = self.source()
        self._set_snapshot(payload)
        try:
            content = overlay_csv(payload, self.selector.currentData())
            _write_atomic(path, content)
        except (ValueError, OSError) as error:
            self._message('Не удалось сохранить экспорт: {error}', error=str(error))
            return False
        self._message('Файл сохранён: {path}', path=str(path))
        return True

    def choose_directory(self):
        path = QFileDialog.getExistingDirectory(self, self.t('Выбрать папку'))
        if path:
            self.export_directory(path)

    def export_directory(self, path):
        payload = self.source()
        self._set_snapshot(payload)
        try:
            folder = write_overlay_files(path, payload)
        except (ValueError, OSError) as error:
            self._message('Не удалось сохранить экспорт: {error}', error=str(error))
            return False
        self._message('Таблицы сохранены: {path}', path=str(folder))
        return True

    def retranslate(self):
        self.texts.update()
        selected = self.selector.currentData() or 'all'
        options(self.selector, overlay_choices(self.t), selected)
        self._render()
        self._message(self.message[0], **self.message[1])
