"""Presentation of the incoming JSON without changing the export payload."""

import re
from decimal import Decimal

if __package__:
    from .network_export import iter_fields
else:
    from network_export import iter_fields


SOURCES = {'match': 'Матч', 'heroes': 'Герои', 'recap': 'Стычки', 'panorama': 'Panorama',
           'pov': 'Позиции HUD', 'hud': 'HUD Manager', 'overlays': 'Оверлеи HUD', 'source_tv': 'SourceTV',
           'source_tv_sync': 'SourceTV · задержка', 'table': 'Таблица'}
FIELD_NAMES = {'heroHealing': 'Отхил', 'healing': 'Лечение', 'selfHealing': 'Самолечение',
               'objectiveDamage': 'Урон объектам', 'heroDamage': 'Урон героям',
               'matchId': 'Match ID', 'gameClock': 'Время матча', 'name': 'Ник', 'hero': 'Герой',
               'heroId': 'ID героя', 'souls': 'Души', 'netWorth': 'Души', 'kills': 'Убийства',
               'deaths': 'Смерти', 'assists': 'Ассисты', 'health': 'Здоровье', 'maxHealth': 'Макс. здоровье',
               'segmentLagSeconds': 'Задержка сегмента, с', 'delaySeconds': 'Задержка SourceTV, с'}
JSON_NUMBER = re.compile(r'-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?')


def field_rows(payload):
    rows = []
    for path, player, value in iter_fields(payload):
        parts = path.split('/')
        if parts[1] == 'version':
            continue
        source = parts[2] if parts[1] == 'sources' else 'table'
        group = SOURCES.get(source, source)
        key = parts[-1]
        name = FIELD_NAMES.get(key, key)
        if player:
            name = f'{player} · {name}'
        rows.append((group, name, value, path))
    return rows


def visible_fields(rows, query='', source='', column=None, descending=False):
    terms = query.casefold().split()
    filtered = []
    for row in rows:
        if source and row[0] != source:
            continue
        if terms:
            searchable = ' '.join(row).casefold()
            if not all(term in searchable for term in terms):
                continue
        filtered.append(row)
    if column is not None:
        def sort_key(row):
            value = row[column]
            if column == 2 and JSON_NUMBER.fullmatch(value):
                return (0, Decimal(value))
            return (1, value.casefold())

        filtered.sort(key=sort_key, reverse=descending)
    return filtered


PLAYER_PATH = re.compile(r'(?:^|/)(?:teams/\d+/)?players/\d+(?:/|$)')
SOURCE_CAPTIONS = {**SOURCES, 'prediction': 'Оценка победы'}
FIELD_CAPTIONS = {**FIELD_NAMES, 'soulsPerMinute': 'Души в минуту', 'status': 'Статус', 'method': 'Метод'}


def field_records(payload):
    """Yield stable source/category keys and separate player names for the Qt browser."""
    for path, player, value in iter_fields(payload):
        parts = path.split('/')
        if parts[1] == 'version':
            continue
        source = parts[2] if parts[1] == 'sources' else 'table'
        category = 'player' if player and PLAYER_PATH.search(path) else 'global'
        key = parts[-1].replace('~1', '/').replace('~0', '~')
        yield source, category, player if category == 'player' else '', key, value, path
