"""Manual JSON drafts with explicit activation, live linked blocks and overlay exports.

Only known overlay snapshots are exported as live data. Empty templates are
separate from recorded data, and edits never replace statistics or history.
"""
import json
from hashlib import sha256
from functools import lru_cache
from collections.abc import Mapping
from copy import deepcopy
from datetime import datetime
from pathlib import Path
from tempfile import mkdtemp

from PySide6.QtCore import QIODevice, QSaveFile, QSignalBlocker, QTimer, Qt
from PySide6.QtGui import QFontDatabase, QTextCursor
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QGridLayout, QHBoxLayout, QHeaderView, QLineEdit,
    QListWidget, QListWidgetItem, QPlainTextEdit, QPushButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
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
LINKS_KEY = 'manualJson/links'
PUBLICATION_FORMATS_KEY = 'manualJson/publicationFormats'
MISSING = object()
UNAVAILABLE = object()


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
    history = {**_blank_fields('matches', 'wins', 'winRate', 'avgHeroDamage', 'soulsPerMinute', 'accuracy', 'headshotRate'),
               'shotSamples': _blank_fields('accuracy', 'headshotRate')}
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


def _live_path(path):
    return (isinstance(path, (list, tuple)) and 0 < len(path) <= 100 and
            path[0] in ('sources', 'overlays', 'table', 'broadcast_tables') and
            all(isinstance(x, str) or type(x) is int and x >= 0 for x in path))


def _link_path(path):
    """A known empty overlay skeleton can be linked before data arrives."""
    if isinstance(path, (tuple, list)) and len(path) >= 2 and path[0] == 'templates' and path[1] in OVERLAYS:
        path = ('overlays', *path[1:])
    return tuple(path) if _live_path(path) else None


def _waiting_overlay(name, value):
    if not isinstance(value, Mapping):
        return True
    if name in ('stats', 'hero-stats'):
        teams = value.get('teams')
        players = any(team.get('players') for team in teams if isinstance(team, Mapping)) if isinstance(teams, list) else False
        return value.get('status') == 'waiting' and not players
    if name == 'player-card':
        return 'player' in value and value['player'] is None
    if name == 'fight-recap':
        return 'recap' in value and value['recap'] is None
    if name in ('purchases', 'overview'):
        telemetry = value.get('telemetry')
        return 'telemetry' in value and (not isinstance(telemetry, Mapping) or not telemetry.get('teams'))
    if name == 'tournament-analytics':
        return 'tournamentId' in value and value['tournamentId'] is None and not value.get('matches') and not value.get('teams')
    return False


@lru_cache(maxsize=len(OVERLAYS))
def _reference_template(name):
    # Used only for equality comparison; never exposed for editing.
    return empty_template(name)


def _is_seed_waiting(source, path, old):
    if len(path) < 2 or path[0] != 'overlays' or path[1] not in OVERLAYS:
        return False
    name = path[1]
    snapshot = overlay_data(source).get(name)
    if not _waiting_overlay(name, snapshot):
        return False
    seed = _reference_template(name)
    for key in path[2:]:
        seed = _at(seed, key)
        if seed is MISSING:
            return False
    return _digest(seed) == _digest(old)


def _at(value, key):
    if isinstance(value, Mapping) and isinstance(key, str):
        return value.get(key, MISSING)
    if isinstance(value, list) and type(key) is int and 0 <= key < len(value):
        return value[key]
    return MISSING


def resolve_live_block(payload, path):
    """Resolve only opted-in namespaces; distinguish unavailable sources."""
    if not _live_path(path):
        return MISSING
    scope, *parts = path
    value = overlay_data(payload) if scope == 'overlays' else _at(payload, scope)
    if value is MISSING:
        return UNAVAILABLE
    for index, key in enumerate(parts):
        value = _at(value, key)
        if value is MISSING:
            # A source itself has not arrived (temporary loss). When the
            # source is present but a nested field disappears, emit null.
            return UNAVAILABLE if index == 0 and scope in ('sources', 'overlays') else MISSING
    return value


def _value_bytes(value, compact=False):
    try:
        raw = json.dumps(value, ensure_ascii=False, allow_nan=False,
                         **({'separators': (',', ':')} if compact else {'indent': 2})).encode('utf-8')
    except RecursionError as error:
        raise ValueError('JSON is nested too deeply.') from error
    if len(raw) > MAX_JSON_BYTES:
        raise ValueError('JSON exceeds 32 MiB.')
    return raw


def _digest(value):
    return sha256(_value_bytes(value, compact=True)).hexdigest()


class ReadyBlocksDialog(QDialog):
    """Pick a whole source/overlay or expand it down to an individual field."""
    def __init__(self, payload, translate, parent=None, *, add_block=None, live=False):
        super().__init__(parent)
        self.t = translate
        self._add_block = add_block
        self._live = live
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
        self.live_checkbox = QCheckBox(translate('Автоматически обновлять блок из источника'))
        self.live_checkbox.setEnabled(False)
        self.live_checkbox.setVisible(live)
        layout.addWidget(self.live_checkbox)
        self.feedback = label('', subtle=True)
        self.feedback.setProperty('i18nUserData', True)
        layout.addWidget(self.feedback)
        buttons = QDialogButtonBox(self)
        if add_block is None:
            self.accept_button = buttons.addButton(translate('Добавить блок'), QDialogButtonBox.ButtonRole.AcceptRole)
            buttons.addButton(translate('Отмена'), QDialogButtonBox.ButtonRole.RejectRole)
        else:
            self.accept_button = buttons.addButton(translate('Добавить блок'), QDialogButtonBox.ButtonRole.ActionRole)
            self.accept_button.clicked.connect(self._append_selected)
            buttons.addButton(translate('Готово'), QDialogButtonBox.ButtonRole.AcceptRole)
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
            if name in snapshots and not _waiting_overlay(name, snapshots[name]):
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
        can_link = bool(entry and self._live and _link_path(entry[0]))
        self.live_checkbox.setEnabled(can_link)
        self.live_checkbox.setChecked(can_link)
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

    def selected_link(self):
        entry = self._entry(self.tree.currentItem())
        if entry and self.live_checkbox.isChecked():
            return _link_path(entry[0])
        return None

    def _append_selected(self):
        block = self.selected_block()
        if block is not None:
            self.feedback.setText(self._add_block(*block, self.selected_link()))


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
        encoded = _value_bytes(value, compact=compact)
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
    """Activate each preset once, then serve only valid edits and linked values."""
    def __init__(self, settings, source, publish, link, open_network, translate, parent=None, *, live_source=None):
        super().__init__(parent)
        self.settings, self.source, self.publish, self.link = settings, source, publish, link
        self.open_network, self.t = open_network, translate
        self.live_source = live_source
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
        self._links = self._saved_links()
        self._published_targets = {identifier: {path: target for target, (path, _) in self._links.get(identifier, {}).items()}
                                   for identifier in self._published}
        self._published_formats = settings.value(PUBLICATION_FORMATS_KEY, {}, type=dict)
        self._unavailable_links = {}
        self._waiting_templates = {}
        self._valid_docs = {}
        for identifier in MANUAL_PRESETS:
            text = self._drafts.get(identifier, self._published.get(identifier))
            if text is not None:
                try:
                    self._valid_docs[identifier] = json.loads(encoded_json(text, compact=True))
                except ValueError:
                    pass
        self.message = ('Выберите оверлей или введите собственный JSON.', {})

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        layout.addWidget(self.texts.bind(label('', subtle=True),
            'Соберите JSON из готовых блоков. После первой публикации корректные изменения обновляют ту же ссылку автоматически.'))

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

        order_header = QHBoxLayout()
        order_header.addWidget(self.texts.bind(label(''), 'Порядок блоков (сверху вниз)'), 1)
        self.order_up = self.texts.bind(QPushButton(), 'Выше ↑')
        self.order_down = self.texts.bind(QPushButton(), 'Ниже ↓')
        self.order_remove = self.texts.bind(QPushButton(), 'Убрать блок')
        self.order_up.clicked.connect(self.move_up)
        self.order_down.clicked.connect(self.move_down)
        self.order_remove.clicked.connect(self.remove_field)
        for button in (self.order_up, self.order_down, self.order_remove):
            order_header.addWidget(button)
        layout.addLayout(order_header)
        self.field_order = QListWidget()
        self.field_order.setMaximumHeight(105)
        self.texts.bind(self.field_order, 'Порядок блоков (сверху вниз)', 'setAccessibleName')
        self.field_order.currentRowChanged.connect(self._order_actions)
        layout.addWidget(self.field_order)
        layout.addWidget(self.texts.bind(label('', subtle=True),
            '↻ В сети блок обновляется автоматически; черновик не меняется. Ручная правка отключает связь только этого блока.'))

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
        self._edit_timer = QTimer(self, interval=300, singleShot=True)
        self._edit_timer.timeout.connect(self.flush_pending)
        self._live_timer = QTimer(self, interval=600)
        self._live_timer.timeout.connect(self.refresh_linked)
        self.preset_selector.currentIndexChanged.connect(self._change_preset)
        self.format_selector.currentIndexChanged.connect(self._change_format)
        self.editor.textChanged.connect(self._edited)
        self.retranslate()
        self._display_draft()
        self._update_live_timer()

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

    def _saved_links(self):
        result = {}
        if self.live_source is None:
            return result
        for identifier, entries in self.settings.value(LINKS_KEY, {}, type=dict).items():
            if identifier not in MANUAL_PRESETS or not isinstance(entries, list):
                continue
            links = {}
            for entry in entries:
                if not isinstance(entry, dict):
                    continue
                target, path, digest = (entry.get(key) for key in ('target', 'path', 'digest'))
                if (isinstance(target, str) or type(target) is int and target >= 0) and _live_path(path) and isinstance(digest, str) and len(digest) == 64:
                    links[target] = (tuple(path), digest)
            if links:
                result[identifier] = links
        return result

    def _persist_links(self):
        stored = {identifier: [{'target': key, 'path': list(path), 'digest': digest}
                               for key, (path, digest) in links.items()]
                  for identifier, links in self._links.items() if links}
        self.settings.setValue(LINKS_KEY, stored)
        self._update_live_timer()

    def _reconcile_links(self, identifier, document):
        # A manual edit affects only the linked value that actually changed.
        # The wire can contain much newer values than the static editor draft,
        # so compare against the digest of the original draft, not the wire.
        links = self._links.get(identifier, {})
        for target, (_path, digest) in list(links.items()):
            value = _at(document, target)
            if value is MISSING or _digest(value) != digest:
                del links[target]
        self._persist_links()

    def _update_live_timer(self):
        active = any(self._links.get(key) for key in self._published) and self.live_source is not None
        if active and not self._live_timer.isActive():
            self._live_timer.start()
        elif not active:
            self._live_timer.stop()

    def _with_links(self, identifier, document, source):
        links = self._links.get(identifier, {})
        unavailable = waiting = 0
        if not links or not isinstance(document, (dict, list)):
            self._unavailable_links[identifier] = unavailable
            self._waiting_templates[identifier] = waiting
            return document
        result = document.copy()
        previous = None
        for target, (path, digest) in links.items():
            old = _at(document, target)
            if old is MISSING or _digest(old) != digest:
                continue
            value = resolve_live_block(source, path)
            # A pre-match skeleton may be selected while the HUD already
            # sends an empty waiting packet. Preserve its useful shape up to
            # the first observed data. After real data, waiting/missing
            # fields follow the source normally rather than retaining stale.
            awaiting_first = False
            if _is_seed_waiting(source, path, old):
                if previous is None and identifier in self._published:
                    previous = json.loads(self._published[identifier])
                prev_target = self._published_targets.get(identifier, {}).get(path, MISSING)
                last = _at(previous, prev_target)
                if last is MISSING or _digest(last) == digest:
                    value = UNAVAILABLE
                    awaiting_first = True
            if value is UNAVAILABLE:
                if awaiting_first:
                    waiting += 1
                else:
                    unavailable += 1
                # A disconnected source retains last known publication. A
                # missing field within a current source instead becomes null.
                if identifier in self._published:
                    if previous is None:
                        previous = json.loads(self._published[identifier])
                    # Arrays may have been explicitly reordered or trimmed.
                    # Find the previous wire value by source path, not by its
                    # new index, so temporary loss never swaps player values.
                    previous_target = self._published_targets.get(identifier, {}).get(path, MISSING)
                    value = _at(previous, previous_target)
                else:
                    value = old
                if value is MISSING:
                    value = old
            elif value is MISSING:
                value = None
            result[target] = value
        self._unavailable_links[identifier] = unavailable
        self._waiting_templates[identifier] = waiting
        return result

    def _live_payload(self):
        try:
            return self.live_source() if self.live_source is not None else {}
        except (ValueError, OSError):
            return {}

    def _publish_value(self, identifier, document, *, source=None, edit=False):
        if source is None:
            source = self._live_payload() if self._links.get(identifier) else {}
        mode = self._format if edit else self._published_formats.get(identifier)
        if mode not in ('pretty', 'compact'):
            mode = 'pretty' if '\n' in self._published.get(identifier, '') else 'compact'
        try:
            raw = _value_bytes(self._with_links(identifier, document, source), compact=mode == 'compact')
            text = raw.decode('utf-8')
            if self._published.get(identifier) != text:
                self.publish(identifier, raw)
                self._published[identifier] = text
                self.settings.setValue(PUBLISHED_KEY, dict(self._published))
            self._published_targets[identifier] = {
                path: target for target, (path, _) in self._links.get(identifier, {}).items()}
            if edit:
                self._published_formats[identifier] = mode
                self.settings.setValue(PUBLICATION_FORMATS_KEY, dict(self._published_formats))
        except (OSError, ValueError) as error:
            if identifier == self._active:
                self._message('Не удалось опубликовать JSON: {error}', error=str(error))
            return False
        self._update_live_timer()
        return True

    def refresh_linked(self):
        """Refresh opted-in data only; never rewrite the editor during typing."""
        eligible = [name for name in self._published
                    if self._links.get(name) and name in self._valid_docs and
                    not (name == self._active and self._edit_timer.isActive())]
        if not eligible:
            return
        source = self._live_payload()
        for name in eligible:
            previous = self._published[name]
            if self._publish_value(name, self._valid_docs[name], source=source) and name == self._active:
                if self._unavailable_links.get(name):
                    self._message('Источник связанного блока недоступен. Сохранено последнее значение.')
                elif self._waiting_templates.get(name):
                    self._message('Шаблон готов. Ожидаем данные HUD.')
                elif previous != self._published[name] or self.message[0] in (
                        'Источник связанного блока недоступен. Сохранено последнее значение.',
                        'Шаблон готов. Ожидаем данные HUD.'):
                    self._message('Связанные данные обновлены. Ссылка не изменилась.')

    def _render_order(self, document, selected=MISSING):
        if selected is MISSING and self.field_order.currentItem():
            selected = self.field_order.currentItem().data(Qt.ItemDataRole.UserRole)
        links = self._links.get(self._active, {})
        with QSignalBlocker(self.field_order):
            self.field_order.clear()
            for target, value in _children(document):
                caption = target if isinstance(target, str) else f'[{target + 1}]'
                if target in links:
                    caption = '↻ ' + caption
                item = QListWidgetItem(caption)
                item.setData(Qt.ItemDataRole.UserRole, target)
                self.field_order.addItem(item)
                if target == selected:
                    self.field_order.setCurrentItem(item)
        if self.field_order.count() and self.field_order.currentRow() < 0:
            self.field_order.setCurrentRow(self.field_order.count() - 1)
        self._order_actions()

    def _order_actions(self, *_):
        row = self.field_order.currentRow()
        self.order_up.setEnabled(row > 0)
        self.order_down.setEnabled(0 <= row < self.field_order.count() - 1)
        self.order_remove.setEnabled(row >= 0)

    def _parse_editor(self, *, empty=False):
        text = self.editor.toPlainText()
        if empty and not text.strip():
            return {}
        try:
            return json.loads(encoded_json(text, compact=True))
        except ValueError as error:
            self._valid_docs.pop(self._active, None)
            self._render_order(None)
            source = ('Некорректный JSON. В сети остаётся последний корректный документ: {error}'
                      if self._active in self._published else 'Некорректный JSON: {error}')
            self._message(source, error=str(error))
            return MISSING

    def _accept_draft(self, document, *, reconcile=True, selected=MISSING):
        self._edit_timer.stop()
        self._valid_docs[self._active] = document
        if reconcile:
            self._reconcile_links(self._active, document)
        else:
            self._persist_links()
        self._render_order(document, selected)
        if self._active in self._published:
            if not self._publish_value(self._active, document, edit=True):
                return False
            self._message('JSON обновлён. Используйте ту же ссылку.' if self.url.text() else
                          'JSON подготовлен. Откройте LAN-доступ для получения ссылки.')
        return True

    def flush_pending(self):
        """Commit complete edits before preset switch, close, or debounce timeout."""
        self._edit_timer.stop()
        document = self._parse_editor()
        if document is not MISSING:
            self._accept_draft(document)

    def move_up(self):
        self.move_field(-1)

    def move_down(self):
        self.move_field(1)

    def move_field(self, delta):
        row = self.field_order.currentRow()
        document = self._parse_editor()
        if document is MISSING or not isinstance(document, (dict, list)):
            return
        other = row + delta
        if not (0 <= row < len(document) and 0 <= other < len(document)):
            return
        self._reconcile_links(self._active, document)
        links = self._links.get(self._active, {})
        if isinstance(document, dict):
            items = list(document.items())
            items[row], items[other] = items[other], items[row]
            selected = items[other][0]
            document = dict(items)
        else:
            document[row], document[other] = document[other], document[row]
            selected = other
            self._links[self._active] = {
                other if key == row else row if key == other else key: link
                for key, link in links.items()}
        if self._render_value(document):
            self._accept_draft(document, reconcile=False, selected=selected)

    def remove_field(self):
        row = self.field_order.currentRow()
        document = self._parse_editor()
        if document is MISSING or not isinstance(document, (dict, list)) or not 0 <= row < len(document):
            return
        self._reconcile_links(self._active, document)
        links = self._links.get(self._active, {})
        if isinstance(document, dict):
            target = list(document)[row]
            del document[target]
            links.pop(target, None)
        else:
            document.pop(row)
            self._links[self._active] = {key - 1 if key > row else key: link
                                        for key, link in links.items() if key != row}
        if self._render_value(document):
            self._accept_draft(document, reconcile=False)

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
        text = self._drafts.get(self._active, self._published.get(self._active))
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
        document = self._parse_editor()
        if document is not MISSING:
            self._valid_docs[self._active] = document
            self._render_order(document)

    def _change_preset(self, *_):
        identifier = self.preset_selector.currentData()
        if identifier not in MANUAL_PRESETS or identifier == self._active:
            return
        if self._edit_timer.isActive():
            self.flush_pending()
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
            if self._active in self._published:
                self._edit_timer.start()

    def _edited(self):
        self._remember()
        self._message('Черновик изменён. JSON проверяется…'
                      if self._active in self._published else
                      'Черновик изменён. Нажмите «Опубликовать JSON».')
        self._edit_timer.start()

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
            self._replace_editor(_value_bytes(value, compact=self._format == 'compact').decode('utf-8'))
        except ValueError as error:
            self._message('Некорректный JSON: {error}', error=str(error))
            return False
        return True

    def choose_block(self):
        def add(key, value, path):
            self.insert_block(key, value, source_path=path)
            return self.status.text()

        dialog = ReadyBlocksDialog(self.source(), self.t, self, add_block=add,
                                   live=self.live_source is not None)
        try:
            dialog.exec()
        finally:
            dialog.deleteLater()

    def insert_block(self, key, value, *, source_path=None):
        """Append a block in order; blank drafts are new JSON objects."""
        document = self._parse_editor(empty=True)
        if document is MISSING:
            return False
        self._reconcile_links(self._active, document)
        if isinstance(document, dict):
            if not isinstance(key, str) or not key.strip():
                self._message('Введите имя поля для нового блока.')
                return False
            target = key.strip()
            if target in document:
                self._message('Поле «{key}» уже существует. Выберите новое имя.', key=target)
                return False
            document[target] = deepcopy(value)
        elif isinstance(document, list):
            target = len(document)
            document.append(deepcopy(value))
        else:
            self._message('Для добавления блока используйте JSON-объект или массив.')
            return False
        if not self._render_value(document):
            return False
        canonical_path = _link_path(source_path)
        if self.live_source is not None and canonical_path is not None:
            self._links.setdefault(self._active, {})[target] = (canonical_path, _digest(value))
        if not self._accept_draft(document, reconcile=False, selected=target):
            return False
        self._message('Блок добавлен. JSON обновлён по прежней ссылке.'
                      if self._active in self._published else
                      'Блок добавлен. Для передачи в сеть нажмите «Опубликовать JSON».')
        cursor = self.editor.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        self.editor.setTextCursor(cursor)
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
            self._links.pop(self._active, None)
            if not self._accept_draft(value, reconcile=False) or self._active in self._published:
                return
            if self._active == 'all':
                self._message('Загружены данные оверлеев: {available} из {total}.', available=len(snapshots), total=len(OVERLAYS))
            else:
                self._message('Текущие данные загружены. Можно редактировать и публиковать.')

    def load_template(self):
        value = empty_template(self._active)
        if self._render_value(value):
            self._links.pop(self._active, None)
            if self._accept_draft(value, reconcile=False) and self._active not in self._published:
                self._message('Пустой шаблон. Загрузите текущие данные или заполните его вручную.')

    def format_document(self):
        document = self._parse_editor()
        if document is not MISSING and self._render_value(document):
            if self._accept_draft(document) and self._active not in self._published:
                self._message('JSON проверен и отформатирован.')

    def publish_document(self):
        self._edit_timer.stop()
        document = self._parse_editor()
        if document is MISSING:
            return
        self._valid_docs[self._active] = document
        self._reconcile_links(self._active, document)
        self._render_order(document)
        if not self._publish_value(self._active, document, edit=True):
            return
        self._remember()
        self.refresh_network()
        self._message('JSON опубликован. Ссылка готова.' if self.url.text() else
                      'JSON подготовлен. Откройте LAN-доступ для получения ссылки.')
        self._save_timer.stop()
        self._sync()

    def finish(self):
        if self._edit_timer.isActive():
            self.flush_pending()
        self._live_timer.stop()
        if self._save_timer.isActive():
            self._save_timer.stop()
            self._sync()

    def closeEvent(self, event):
        self.finish()
        super().closeEvent(event)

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
