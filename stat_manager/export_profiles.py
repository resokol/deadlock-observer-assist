"""Render the same profile for the preview, CSV and LAN clients."""

import csv
import io
from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType

from observer_assist.match_stats import validate_profile_id

if __package__:
    from .table_layout import DEFAULT_COLUMNS, cell, column_label, display_table, valid_column_key, vmix_rows
else:
    from table_layout import DEFAULT_COLUMNS, cell, column_label, display_table, valid_column_key, vmix_rows


SLOTS = tuple((side, index, f'{team}_{index + 1}_') for side, team in ((2, 'amber'), (3, 'sapphire'))
              for index in range(6))


@dataclass(frozen=True)
class ExportProfile:
    identifier: str
    name: str
    columns: tuple[str, ...] | None = None
    layout: str = 'players'
    aliases: Mapping[str, str] | None = field(default=None, hash=False)

    def __post_init__(self):
        validate_profile_id(self.identifier)
        if not isinstance(self.name, str) or not self.name.strip():
            raise ValueError('Введите название профиля экспорта.')
        if self.layout not in ('players', 'single_row'):
            raise ValueError('Неизвестный формат таблицы профиля.')
        if self.columns is not None:
            if not isinstance(self.columns, (list, tuple)):
                raise ValueError('Колонки профиля должны быть списком.')
            if not self.columns:
                raise ValueError('Выберите хотя бы одну колонку.')
            if not all(map(valid_column_key, self.columns)) or len(set(self.columns)) != len(self.columns):
                raise ValueError('Недопустимые или повторяющиеся ключи колонок.')
            object.__setattr__(self, 'columns', tuple(self.columns))
        if self.aliases is not None and (not isinstance(self.aliases, Mapping) or any(
                not isinstance(key, str) or not isinstance(alias, str) or not alias.strip()
                for key, alias in self.aliases.items())):
            raise ValueError('Псевдонимы колонок должны быть непустыми строками.')
        object.__setattr__(self, 'aliases', MappingProxyType(dict(self.aliases or {})))
        headers = self._headers()
        if len(headers) != len(set(headers)):
            raise ValueError('Названия колонок профиля должны быть уникальными.')

    def _headers(self):
        columns = self.columns or DEFAULT_COLUMNS
        labels = {key: self.aliases[key] if key in self.aliases else column_label(key) for key in columns}
        if self.layout == 'players':
            return tuple(labels.values())
        return (*(labels[key] for key in columns if key.startswith('global:')),
                *(prefix + labels[key] for _, _, prefix in SLOTS for key in columns if not key.startswith('global:')))

    def to_dict(self):
        return {'id': self.identifier, 'name': self.name,
                'columns': list(self.columns) if self.columns is not None else None,
                'layout': self.layout, 'aliases': dict(self.aliases)}

    @classmethod
    def from_dict(cls, settings):
        if not isinstance(settings, Mapping):
            raise ValueError('Ожидаются настройки профиля экспорта.')
        return cls(settings.get('id', settings.get('identifier')), settings.get('name'), settings.get('columns'),
                   settings.get('layout', 'players'), settings.get('aliases'))


DEFAULT_PROFILE = ExportProfile('default', 'Игроки')


def render_export(snapshots, profile, player_data, match_id, ordinary_rows):
    """Resolve rows using pairs (side, player) or explicit (side, zero-based slot, player) triples."""
    columns = profile.columns or DEFAULT_COLUMNS
    headers = profile._headers()
    shared = tuple(key for key in columns if key.startswith('global:'))
    per_player = tuple(key for key in columns if not key.startswith('global:'))
    if not per_player:
        _, rows = display_table(snapshots, columns, [], match_id, [()])
        return headers, rows

    entries = list(player_data)
    if profile.layout == 'players':
        _, rows = display_table(snapshots, profile.columns, entries, match_id, ordinary_rows)
        return headers, [tuple(map(cell, row)) for row in rows]

    _, rows = display_table(snapshots, per_player, entries, match_id, ordinary_rows)
    shared_values = display_table(snapshots, shared, [], match_id, [()])[1][0] if shared else ()
    slot_values = {}
    next_slot = {2: 0, 3: 0}
    for entry, values in zip(entries, rows):
        side = entry[0]
        if side not in next_slot:
            continue
        slot = entry[1] if len(entry) == 3 else next_slot[side]
        slot_values[side, slot] = values
        next_slot[side] = max(next_slot[side], slot + 1)
    empty = ('',) * len(per_player)
    return headers, [(*shared_values, *(cell(value) for side, slot, _ in SLOTS
                                      for value in slot_values.get((side, slot), empty)))]


def export_side(side):
    """Operator-facing numbering: Amber=1, Sapphire=2; unknown is blank."""
    return {2: 1, 3: 2}.get(side)


def csv_text(headers, rows):
    output = io.StringIO(newline='')
    writer = csv.writer(output)
    writer.writerow(headers)
    writer.writerows(map(cell, row) for row in rows)
    return output.getvalue()


def profile_rows(headers, rows):
    return vmix_rows(headers, rows)
