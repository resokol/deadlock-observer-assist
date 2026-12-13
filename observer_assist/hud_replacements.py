"""Independent custom HUD blocks and their exact counterparts in stock Panorama."""
from .hud_parts import STOCK_PARTS, NATIVE_EFFECTS
from .hud_packages import is_battle_report_id

def replacement_groups(package):
    keys={field.key for field in package.fields if field.kind=='toggle'}
    groups=[]
    def add(label,custom,native):
        if all(k in keys for k in custom):groups.append((label,custom,native))
    add('Табло матча', ('showMatchBar',), ('topBar',))
    add('Составы команд', ('showRoster',), ('showRoster',))
    add('Нижняя панель — все блоки',('showPlayer',),('health','abilities','items','stats','spectatorControls'))
    if is_battle_report_id(package.id):
        card = ('spectatorControls',) if 'showAbilityRanks' in keys else (
            'health','passiveItems','stats','spectatorControls')
        add('Карточка героя',('showPlayerCard',),card)
        add('Полоса здоровья',('showHealth',),('health',))
        add('Способности нижней панели',('showAbilities',),('abilities',))
        add('Инвентарь',('showItems',),('passiveItems',))
        add('Активные предметы',('showActiveItems',),('activeItems',))
        add('Души игрока', ('showPlayerSouls',), ('showPlayerSouls',))
        add('Уровень игрока', ('showPlayerLevel',), ('showPlayerLevel',))
    add('Лента событий',('showEventFeed',),('killFeed',))
    add('Полоски HP объектов',('showObjectiveHealth',),('objectiveHealth',))
    return groups

def native_replacements(package,values,variant=None):
    groups=replacement_groups(package)
    result={}
    for _,custom,native in groups:
        visible=all(values.get(k) is not False for k in custom)
        if any(k in custom for k in ('showMatchBar','showRoster')) and variant in ('player','minimap','telemetry'):
            visible=False
        if 'showObjectiveHealth' in custom:
            visible=visible and values.get('showObjectives') is not False and variant not in ('player','minimap','telemetry')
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
    # A full native top bar also contains the two rosters. For a mixed
    # selection restore only the explicitly requested branches.
    if 'topBar' in result:
        full_top = variant in ('player', 'minimap', 'telemetry') or (
            values.get('showMatchBar') is False and values.get('showRoster') is False)
        result['topBar'] = full_top
        if not full_top and values.get('showMatchBar') is False:
            for key in ('showClock', 'showTeamSouls', 'showTeamKills', 'showTeamRejuvenators',
                        'showStructures', 'showMidBossTimer', 'showRiftTimer'):
                result[key] = True
    if 'showEventFeed' in values and variant in ('player','minimap','telemetry'):
        result['killFeed'] = True
    if values.get('showCrosshair') is False:
        result['showCrosshair'] = False
    if 'showNativeDamageNumbers' in values:
        result['showNativeDamageNumbers'] = values['showNativeDamageNumbers'] is True
    for key in STOCK_PARTS:
        if values.get(key) is False:
            result[key] = True
    # Paper 1.1.17 removed the effects dock. Use the actual installed
    # package schema, not a stale toggle from an earlier import.
    if package.id == 'battle-report-stock-8703' and not any(f.key == 'showProtection' for f in package.fields):
        result['showProtection'] = True
    if 'showAbilityRanks' in values:
        result.update(dict.fromkeys(NATIVE_EFFECTS, True))
    return result
