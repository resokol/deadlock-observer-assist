"""POV source selection and scoped updates for an already-applied vMix lineup."""

import json
from dataclasses import dataclass
from hashlib import sha256

from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtWidgets import QComboBox, QLabel, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout

from .camera_native_recovery import safe_title, title_matches
from .camera_native_sync import NativePair, check_native_layout
from .camera_vmix import browser_source, capture_source, virtual_copy_for


@dataclass
class PublishedLineup:
    """A verified layout and only the placeholder pages this desk actually opened."""

    endpoint: tuple
    preset: str
    names: tuple
    match_id: str
    pairs: tuple
    numbers: tuple
    manual: bool
    placeholders: dict


class CaptureSources:
    def __init__(self, desk, parent):
        self.desk = desk
        self.widget = parent
        layout = QVBoxLayout(parent)
        layout.setContentsMargins(0, 0, 0, 0)
        hint = QLabel('Выберите для каждого игрока вход устройства захвата, уже добавленный в vMix.')
        hint.setWordWrap(True)
        layout.addWidget(hint)
        load = QPushButton('Обновить список входов')
        load.clicked.connect(desk.picker.fetch)
        layout.addWidget(load)
        self.status = QLabel()
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.table = QTableWidget(12, 3)
        self.table.setAccessibleName('Назначение устройств захвата')
        self.table.setHorizontalHeaderLabels(['Позиция', 'Игрок', 'Вход vMix'])
        self.table.verticalHeader().hide()
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.rows = []
        for row in range(12):
            self.table.setItem(row, 0, QTableWidgetItem(str(row + 1)))
            self.table.setItem(row, 1, QTableWidgetItem('—'))
            combo = QComboBox()
            combo.setAccessibleName(f'Устройство захвата для позиции {row + 1}')
            combo.currentIndexChanged.connect(lambda _, index=row: self._save(index))
            self.table.setCellWidget(row, 2, combo)
            self.rows.append(combo)
        layout.addWidget(self.table)
        self._identity = None
        self._picker_layout = None

    def _key(self):
        picker = self.desk.picker
        if picker.state is None:
            return None
        host, port = picker.endpoint
        preset = sha256(picker.state.preset.encode()).hexdigest()
        return f'popCaptureSelection/{host}/{port}/{preset}'

    def assignments(self):
        key = self._key()
        if key is None:
            return {}
        try:
            values = json.loads(self.desk.settings.value(key, '{}', type=str))
        except (TypeError, ValueError):
            return {}
        return ({key: guid for key, guid in values.items() if isinstance(guid, str)}
                if isinstance(values, dict) else {})

    def render(self):
        desk, picker = self.desk, self.desk.picker
        state = picker.state
        inputs = tuple((g, info['number'], safe_title(info['title'])) for g, info in
                       sorted(state.inputs.items(), key=lambda item: item[1]['number']) if capture_source(info)) if state else ()
        names, key = desk.names or desk.lineup_board.order, self._key()
        saved = self.assignments()
        identity = names, key, inputs, tuple(sorted(saved.items()))
        self.status.setText(picker.note.text() if not state else
                            'Сначала подключите состав матча.' if not names else
                            'Выберите входы для игроков.' if inputs else
                            'Устройства захвата в пресете vMix не найдены.')
        self._reflect_assignments(names, saved)
        if identity == self._identity:
            return
        self._identity = identity
        for row, combo in enumerate(self.rows):
            name = names[row] if row < len(names) else ''
            self.table.item(row, 1).setText(name or '—')
            with QSignalBlocker(combo):
                combo.clear()
                combo.addItem('Без камеры', '')
                for guid, number, title in inputs:
                    combo.addItem(f'{number} · {title if isinstance(title, str) else "Устройство захвата"}', guid)
                previous = saved.get(name, '')
                if previous and combo.findData(previous) < 0:
                    combo.addItem('Сохранённый вход отсутствует', previous)
                combo.setCurrentIndex(max(0, combo.findData(previous)))
                combo.setEnabled(bool(state and name))

    def _reflect_assignments(self, names, saved):
        picker = self.desk.picker
        if not (picker.capture and picker.custom and picker.rows):
            self._picker_layout = None
            return
        identity = (picker.rows[0][0], names)
        if identity == self._picker_layout:
            return
        self._picker_layout = identity
        previous = {source.currentData(): copy.currentData() for source, copy in picker.rows}
        changed = False
        for row, name in enumerate(names):
            original, _ = picker.rows[row]
            current = original.currentData()
            target = saved.get(name, '')
            if not target and not capture_source(picker.state.inputs.get(current, {})):
                continue
            with QSignalBlocker(original):
                original.setCurrentIndex(max(0, original.findData(target)))
            picker._copies(row, previous.get(target, ''), auto=not previous.get(target))
            changed = True
        if changed:
            picker._selection()

    def select_original(self, row, guid):
        picker = self.desk.picker
        if not (picker.capture and picker.state):
            return
        self._store(row, guid if capture_source(picker.state.inputs.get(guid, {})) else '')

    def _save(self, row):
        guid = self.rows[row].currentData()
        self._picker_layout = None
        self._store(row, guid)

    def _store(self, row, guid):
        desk = self.desk
        key = self._key()
        names = desk.names or desk.lineup_board.order
        if key is None or row >= len(names) or not names[row] or desk.job is not None:
            return
        saved = self.assignments()
        name = names[row]
        if guid:
            saved[name] = guid
        else:
            saved.pop(name, None)
        desk.settings.setValue(key, json.dumps(saved, ensure_ascii=False))
        desk.settings.sync()
        desk._show_camera_matches()
        desk._buttons()


class PovCameraControls:
    @property
    def capture_mode(self):
        return self.camera_source.currentData() == 'capture'

    def _camera_source_changed(self, *_):
        self.settings.setValue('popCameraSource', self.camera_source.currentData())
        self._published_lineup = None
        self._capture_available = None, set()
        self._applied_missing.clear()
        self._detected_missing.clear()
        self.vdo_options.setVisible(not self.capture_mode)
        self.capture_sources.widget.setVisible(self.capture_mode)
        self.picker.set_capture(self.capture_mode)
        self._show_camera_matches()
        self._buttons()

    def _open_camera_sources(self):
        if self.capture_mode:
            self.picker.fetch()
        if hasattr(self, '_set_work_step'):
            self._set_work_step(False)
            self.show()
        else:
            self.room_window.show()

    def _picker_changed(self):
        if self.capture_mode:
            self.capture_sources.render()
            self._show_camera_matches()
        self._buttons()

    def _capture_pairs(self, titles):
        picker = self.picker
        state = picker.state
        if state is None:
            raise ValueError('Обновите список входов vMix в «Источники камер».')
        assignments = self.capture_sources.assignments()
        numbers = {info['number']: guid for guid, info in state.inputs.items()}
        used = set()
        pairs = []
        for slot, (name, title) in enumerate(zip(self.names, titles), 1):
            manual = tuple(combo.currentData() for combo in picker.rows[slot - 1]) if picker.custom else ()
            source = assignments.get(name, '') if name not in self._manual_missing else ''
            if source and not capture_source(state.inputs.get(source, {})):
                raise ValueError(f'Позиция {slot}: выбранный вход захвата исчез. Обновите назначение.')
            if not source:
                source = manual[0] if manual else numbers.get(slot, '')
                if not browser_source(state.inputs.get(source, {})):
                    raise ValueError(f'Позиция {slot}: для игрока без камеры выберите пару с оригиналом Web Browser.')
            if not picker.custom:
                if numbers.get(slot) != source:
                    raise ValueError(f'Позиция {slot}: выберите «Задать вручную», если оригинал стоит под другим номером.')
                copy = numbers.get(slot + 12, '')
                verified = False
            elif manual and manual[0] == source and manual[1]:
                copy, verified = manual[1], True
            else:
                known = [guid for guid, parent in picker.parents.items()
                         if parent == source and virtual_copy_for(state.inputs[guid], state.inputs[source])]
                if len(known) != 1:
                    raise ValueError(f'Позиция {slot}: укажите оригинал и его виртуальную копию в составе матча.')
                copy, verified = known[0], False
            if not copy or source in used or copy in used:
                raise ValueError(f'Позиция {slot}: проверьте виртуальную копию и повторяющиеся входы.')
            used.update((source, copy))
            pairs.append(NativePair(source, copy, title, operator_verified=verified,
                                    source_kind='capture' if capture_source(state.inputs[source]) else 'browser'))
        check_native_layout(state, picker.parents, pairs, selected_inputs=picker.custom)
        return tuple(pairs)

    def _start_capture_apply(self):
        try:
            pairs = self._capture_pairs(self._titles)
        except ValueError as exc:
            self._done(str(exc))
            return
        endpoint, match_id, _ = self.job
        preset = self.picker.state.preset
        if not self._expected_preset(preset):
            self._done('Пресет vMix изменился. Обновите список входов.')
            return
        if self.sync.has_recovery(endpoint, preset):
            self.recovering = True
            if not self.sync.recover(endpoint, preset, validate=self._valid_vmix) and self.job:
                self.recovering = False
                self._done('Проверьте журнал восстановления vMix.')
            return
        self.result.setText('Проверяем назначения источников захвата в vMix…')
        self.sync.start(endpoint, preset, pairs, match_id=match_id, selected_inputs=self.picker.custom,
                        fixed_slots=not self.picker.custom, validate=self._valid, validate_recovery=self._valid_vmix)

    def _record_lineup(self, receipt):
        if self._preview_job or not self._valid() or receipt is None:
            return
        pairs = self.sync.pairs
        self._last_confirmed_job = self._current_job()
        self._published_lineup = PublishedLineup(
            receipt.endpoint, receipt.preset, self.names, self.match_id, pairs,
            tuple((self.sync.numbers[row.original_guid], self.sync.numbers[row.virtual_guid]) for row in pairs),
            self.picker.custom, {})

    def _refresh_candidates(self):
        lineup = self._published_lineup
        if not lineup or (lineup.endpoint, lineup.match_id, lineup.names) != self._current_job():
            return {}
        if lineup.manual != self.picker.custom:
            return {}
        if lineup.manual and self.picker.pairs != tuple((p.original_guid, p.virtual_guid) for p in lineup.pairs):
            return {}
        live = {row.page for row in self._preview_cameras()}
        return {slot: match.page for slot, match in enumerate(self._camera_matches())
                if slot in lineup.placeholders and self.names[slot] not in self._manual_missing and match.page in live}

    def _refresh_unavailable(self):
        if self.capture_mode:
            return 'В режиме захвата видео поступает в уже назначенные входы vMix.'
        lineup = self._published_lineup
        if not lineup or (lineup.endpoint, lineup.match_id, lineup.names) != self._current_job():
            return 'Состав матча уже загружен. Сначала нажмите «Применить к vMix».'
        if not self.room_import.fresh:
            return 'Ждём свежий список гостей VDO.Ninja.'
        if not self._refresh_candidates():
            return 'Нет новых камер для свободных позиций.'
        return ''

    def _refresh_match_cameras(self):
        candidates = self._refresh_candidates()
        if not candidates:
            return
        lineup = self._published_lineup
        self.job = self._current_job()
        self._refresh_only = True
        self._refresh_error = ''
        self.peers.set_claims(lineup.endpoint, (), sorting=True)
        self._camera_slots = {lineup.numbers[slot][0]: slot for slot in candidates}
        generation = self.room_import.generation
        height = self.vdo_resolution.currentData()
        self._buttons()

        def current(page, _title, number):
            return (self._valid() and self.room_import.generation == generation
                    and self._refresh_candidates().get(self._camera_slots[number]) == page)

        def resolve(preset, browsers):
            if preset != lineup.preset:
                self._refresh_error = 'Пресет vMix изменился.'
                return None
            if any(browsers.get(number) != lineup.pairs[slot].original_guid for number, slot in self._camera_slots.items()):
                self._refresh_error = 'Позиции входов в vMix изменились.'
                return None
            return [(candidates[slot], lineup.pairs[slot].display_name, number)
                    for number, slot in self._camera_slots.items() if current(candidates[slot], '', number)] or None

        def guard(state, row, navigated):
            slot = self._camera_slots[row.number]
            try:
                parents = {g: info['virtual_parent'] for g, info in state.inputs.items() if 'virtual_parent' in info}
                check_native_layout(state, parents, lineup.pairs, selected_inputs=lineup.manual)
                for pair, numbers in zip(lineup.pairs, lineup.numbers):
                    original, virtual = state.inputs[pair.original_guid], state.inputs[pair.virtual_guid]
                    if (original['number'], virtual['number']) != numbers:
                        raise ValueError('Позиции входов в vMix изменились.')
                    if (pair.original_guid != row.guid or not navigated) and original['title'] != pair.display_name:
                        raise ValueError('Названия оригиналов в vMix изменились.')
                    if not title_matches(virtual['title'], pair.display_name + ' - Virtual', virtual=True):
                        raise ValueError('Названия виртуальных входов в vMix изменились.')
                pair = lineup.pairs[slot]
                if (not state.protection_known or row.guid in state.protected or pair.virtual_guid in state.protected):
                    raise ValueError('Вход используется в эфире или Web Controller не подтвердил состояние выходов.')
                if not navigated:
                    placeholder = lineup.placeholders.get(slot)
                    observed = state.inputs[row.guid].get('browser_current_url')
                    if not placeholder or (observed and observed != placeholder) or not self.camera_publisher.page_acknowledged(
                            lineup.endpoint, lineup.preset, row.guid, placeholder):
                        raise ValueError('Не удалось подтвердить, что вход ещё показывает заглушку.')
            except ValueError as exc:
                self._refresh_error = str(exc)
                return False
            return True

        self.result.setText('Добавляем новые камеры на свободные позиции…')
        if not self.camera_publisher.start_preparation(
                *lineup.endpoint, resolve=resolve, validate=current, fixed_bank=False, view_height=height,
                write_guard=guard,
                protected_virtuals={pair.virtual_guid: pair.original_guid for pair in lineup.pairs}):
            self._done('Не удалось проверить входы vMix.')
