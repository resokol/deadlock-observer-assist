"""JSON-backed settings shared by the Qt window and companion activation."""

import json
from pathlib import Path

from .export_profiles import DEFAULT_PROFILE, ExportProfile
from .table_layout import valid_column_keys


SOURCE_IDS = {'Panorama по LAN': 'panorama', 'SourceTV по Match ID': 'source_tv', 'Только финалы по Match ID': 'final_ids'}
MODE_IDS = {'Без записи': 'none', 'CSV': 'csv', 'Google Sheets': 'sheets'}


class JsonSettings:
    def __init__(self, path, *, strict=False):
        self.path = Path(path)
        try:
            data = json.loads(self.path.read_text(encoding='utf-8'))
            if not isinstance(data, dict):
                raise ValueError('Некорректные данные активации Stat Manager.')
        except FileNotFoundError:
            data = {}
        except (OSError, ValueError):
            if strict:
                raise
            data = {}
        self.data = data

    def value(self, key, default=None, *, type=None):
        value = self.data.get(key, default)
        return value if type is None or isinstance(value, type) else default

    def setValue(self, key, value):
        self.data[key] = value

    def remove(self, key):
        self.data.pop(key, None)

    def sync(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        staging = self.path.with_suffix('.tmp')
        staging.write_text(json.dumps(self.data, ensure_ascii=False, indent=2), encoding='utf-8')
        staging.replace(self.path)


def migrate_settings(settings):
    for key, ids, default in (('source_kind', SOURCE_IDS, 'panorama'), ('mode', MODE_IDS, 'none')):
        value = settings.value(key, '', type=str)
        settings.setValue(key, ids.get(value, value if value in ids.values() else default))
    old_channel = settings.value('update_channel', '', type=str)
    if old_channel and settings.value('release/channel') is None:
        settings.setValue('release/channel', old_channel)
    profiles = {}
    for item in settings.value('profiles', [], type=list):
        try:
            profile = ExportProfile.from_dict(item)
        except ValueError:
            continue
        profiles[profile.identifier] = profile
    if 'default' not in profiles:
        profiles = {'default': ExportProfile('default', DEFAULT_PROFILE.name,
                                              valid_column_keys(settings.value('player_columns', None, type=list))), **profiles}
    active = settings.value('active_profile', 'default', type=str)
    return profiles, active if active in profiles else 'default'
