"""Independent custom HUD blocks and their exact counterparts in stock Panorama."""
from .hud_packages import is_battle_report_id

def replacement_groups(package):
    keys={field.key for field in package.fields if field.kind=='toggle'}
    groups=[]
    def add(label,custom,native):
        if all(k in keys for k in custom):groups.append((label,custom,native))
    add('Верхняя панель и составы',('showMatchBar','showRoster'),('topBar',))
    add('Нижняя панель — все блоки',('showPlayer',),('health','abilities','items','stats','spectatorControls'))
    if is_battle_report_id(package.id):
        add('Карточка героя',('showPlayerCard',),('health','passiveItems','stats','spectatorControls'))
        add('Полоса здоровья',('showHealth',),('health',))
        add('Способности нижней панели',('showAbilities',),('abilities',))
        add('Инвентарь',('showItems',),('passiveItems',))
        add('Активные предметы',('showActiveItems',),('activeItems',))
        add('Души и уровень игрока',('showPlayerSouls','showPlayerLevel'),('stats',))
    add('Лента событий',('showEventFeed',),('killFeed',))
    add('Полоски HP объектов',('showObjectiveHealth',),('objectiveHealth',))
    return groups

def native_replacements(package,values,variant=None):
    groups=replacement_groups(package)
    result={}
    for _,custom,native in groups:
        visible=all(values.get(k) is not False for k in custom)
        if any(k in custom for k in ('showMatchBar','showRoster')) and variant in ('player','minimap','telemetry','center-vitals'):
            visible=False
        if 'showObjectiveHealth' in custom:
            visible=visible and values.get('showObjectives') is not False and variant not in ('player','minimap','telemetry','center-vitals')
        # An explicit hidden parent or a disabled child must restore its
        # corresponding stock panel; a later shown child cannot undo that.
        for element in native:result[element]=result.get(element,False) or not visible
    if 'showPlayer' in values:
        lower_hidden=values.get('showPlayer') is False or variant in ('scoreboard','minimap','telemetry')
        if lower_hidden:
            for element in ('health','abilities','items','passiveItems','activeItems','stats','spectatorControls'):
                if element in result:result[element]=True
        if is_battle_report_id(package.id):
            # Fine-grained item controls override the legacy combined selector.
            if 'passiveItems' in result or 'activeItems' in result:result.pop('items',None)
            if lower_hidden:
                for element in ('passiveItems','activeItems'):result[element]=True
    if values.get('showObjectives') is False:
        result['announcements']=True
        if 'showObjectiveHealth' in values:result['objectiveHealth']=True
    return result
