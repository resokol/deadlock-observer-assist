"""Map the overlay's editable semantic blocks to stock Panorama panels."""

from .hud_packages import is_battle_report_id


def replacement_groups(package):
    """Native regions may be indivisible. Link their custom sub-blocks."""
    keys={field.key for field in package.fields if field.kind=='toggle'}
    groups=[]
    def add(label,custom,native):
        present=tuple(k for k in custom if k in keys)
        if present:groups.append((label,present,native))
    if 'showMatchBar' in keys and 'showRoster' in keys:
        add('Верхняя панель и составы',('showMatchBar','showRoster'),('topBar',))
    # Every shipped full player renderer exposes a single parent switch.
    if 'showPlayer' in keys:
        add('Выбранный игрок',('showPlayer','showPlayerCard'),('health','abilities','items','stats','spectatorControls'))
    if is_battle_report_id(package.id):
        add('Здоровье и способности',('showHealth','showRegen','showStamina','showAbilities'),('health','abilities'))
        add('Предметы',('showItems','showActiveItems'),('items',))
        add('Души и уровень игрока',('showPlayerSouls','showPlayerLevel'),('stats',))
    add('Лента событий',('showEventFeed',),('killFeed',))
    if 'showObjectiveHealth' in keys:
        add('Здоровье объектов',('showObjectiveHealth',),('objectiveHealth',))
    elif 'showStructures' in keys:
        add('Здоровье объектов',('showStructures',),('objectiveHealth',))
    return groups


def native_replacements(package,values,variant=None):
    """False means the stock region is replaced; true means restore its native styling.

    A broadcast variant which lacks a block has the corresponding native block
    back even when the full package configuration keeps it visible.
    """
    groups=replacement_groups(package)
    result={}
    for _,custom,native in groups:
        visible=all(values.get(k) is not False for k in custom)
        if any(k in custom for k in ('showMatchBar','showRoster')) and variant in ('player','minimap','telemetry','center-vitals'):
            visible=False
        if 'showPlayer' in custom and variant in ('scoreboard','minimap','telemetry'):
            visible=False
        if 'showObjectiveHealth' in custom or 'showStructures' in custom:
            visible=visible and values.get('showObjectives') is not False and variant not in ('player','minimap','telemetry','center-vitals')
        for element in native:result[element]=not visible
    selected_player=values.get('showPlayer') is not False and values.get('showPlayerCard') is not False
    if not selected_player or variant in ('scoreboard','minimap','telemetry'):
        for element in ('health','abilities','items','stats','spectatorControls'):
            if element in result:result[element]=True
    if values.get('showObjectives') is False:
        result['announcements']=True
        result['objectiveHealth']=True
    return result
