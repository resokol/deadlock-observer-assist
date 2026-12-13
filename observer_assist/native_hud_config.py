"""Validate native HUD options and apply them to a managed Panorama pack."""

import json
import re
from pathlib import Path
from tempfile import TemporaryDirectory

from .hud_parts import PART_KEYS, add_stock_parts
from .panorama_outline import OUTLINE_RESOURCE


DAMAGE_NUMBER_EFFECT = 'particles/msg_fx/msg_damage.vpcf_c'
EMPTY_PARTICLE = 'particles/empty.vpcf_c'

NATIVE_HUD_ELEMENTS = (
    'minimap', 'topBar', 'health', 'abilities', 'items', 'stats', 'killFeed',
    'spectatorControls', 'announcements', 'chat', 'objectiveHealth', 'passiveItems', 'activeItems',
)
# Only these verified Panorama input names can enter a managed game pack.
INGAME_HUD_KEYS = {**{f'Num {n}': f'key_pad_{n}' for n in range(10)},
                   **{f'F{n}': f'key_f{n}' for n in range(1, 13)}}
DEFAULT_HUD_KEY = 'Num 0'
NATIVE_HUD_MARKER = b'const nativeHudOptions = null;'


def normalize_native_hud_options(options):
    if options is None:
        return None
    if not isinstance(options, dict) or options.keys() - {'minimapBackground', 'customMinimapBackdrop', 'elements', 'minimapTeamColors', 'nativeObjectives', 'suppressRiftAnnouncement', 'nativeMinimapColors','objectiveHealthEnabled', 'ingameHudKey'}:
        raise ValueError('Некорректные настройки игрового HUD.')
    key = options.get('ingameHudKey')
    if key is not None and key not in INGAME_HUD_KEYS.values():
        raise ValueError('Некорректная клавиша игрового HUD.')
    background = options.get('minimapBackground', True)
    custom_backdrop = options.get('customMinimapBackdrop', True)
    elements = options.get('elements', {})
    colors = options.get('minimapTeamColors')
    objectives = options.get('nativeObjectives', False)
    suppress_rift = options.get('suppressRiftAnnouncement', False)
    native_minimap_colors = options.get('nativeMinimapColors', False)
    objective_health=options.get('objectiveHealthEnabled',True)
    if (type(custom_backdrop) is not bool or type(background) is not bool or type(objectives) is not bool or type(suppress_rift) is not bool or type(native_minimap_colors) is not bool or type(objective_health) is not bool or
            not isinstance(elements, dict) or
            elements.keys() - set(NATIVE_HUD_ELEMENTS + PART_KEYS) or any(type(value) is not bool for value in elements.values())):
        raise ValueError('Некорректные настройки элементов игрового HUD.')
    if colors is not None and (not isinstance(colors, dict) or colors.keys() != {'left', 'right'} or
                               any(not isinstance(value, str) or not re.fullmatch(r'#[0-9a-fA-F]{6}', value)
                                   for value in colors.values())):
        raise ValueError('Некорректные цвета команд на миникарте.')
    if key is None and background and custom_backdrop and not elements and colors is None and not objectives and not suppress_rift and not native_minimap_colors and objective_health:
        return None
    normalized = {key: elements[key] for key in NATIVE_HUD_ELEMENTS + PART_KEYS if key in elements}
    result = {'minimapBackground': background, 'elements': normalized}
    if key is not None:
        result['ingameHudKey'] = key
    if not custom_backdrop:
        result['customMinimapBackdrop'] = False
    if not objective_health: result['objectiveHealthEnabled']=False
    if native_minimap_colors:
        result['nativeMinimapColors'] = True
    if suppress_rift:
        result['suppressRiftAnnouncement'] = True
    if objectives:
        result['nativeObjectives'] = True
    if colors is not None:
        result['minimapTeamColors'] = {side: value.lower() for side, value in colors.items()}
    return result


def _with_ingame_key(script, resources):
    """Update the corresponding blocks in prebuilt Windows graphics templates."""
    from .build_panorama_health import MATCH_SCRIPT, read_resource, write_resource

    directory = Path(__file__).parent / 'panorama'
    def section(data, source, start, end, *, source_start=None):
        first = data.index(start)
        pos = source.index(source_start or start)
        return data[:first] + source[pos:source.index(end, pos)] + data[data.index(end, first):]

    if b'function toggleIngameHud(' not in script:
        sampler = (directory / 'health_sampler.js').read_text(encoding='utf-8').encode()
        # Leave the separate POV reader and the installed camera frame hook intact.
        for start, end in ((b'function directorReady(', b'function publishFrame('),
                           (b'function terminalMinimap(', b'function sample()'),
                           (b'let hideWarning = false;', b'if (changed || now - lastRiftPacket'),
                           (b'previousHud = hud;', b'const spectating = minimap?.IsValid()')):
            script = section(script, sampler, start, end)
    if b'function remove(marker)' in script and b'function showPortraits(' not in script:
        numbers = (directory / 'minimap_numbers.js').read_text(encoding='utf-8').encode()
        script = section(script, numbers, b'function remove(marker)', b'function bind(marker, card)',
                         source_start=b'function showPortraits(')
        script = section(script, numbers, b'publishPositions(map, slots);', b'function sample()')
    if MATCH_SCRIPT in resources:
        kind, blocks = read_resource(resources[MATCH_SCRIPT])
        data = blocks[b'DATA']
        if b'const hideDefaultLogo = true;' in data and b'function defaultLogo()' in data:
            logo = (directory / 'match_id.js').read_text(encoding='utf-8').encode()
            blocks[b'DATA'] = section(data, logo, b'function defaultLogo()', b'function sample()')
            resources[MATCH_SCRIPT] = write_resource(kind, blocks)
    return script


def rewrite_native_hud_pack(source, output, options, *, outline=None, empty_particle=None, upgrade_reader=False):
    source = Path(source)
    normalized = normalize_native_hud_options(options)
    if normalized is None and not upgrade_reader:
        return source

    from .build_panorama_health import ADDON_SCRIPT, read_resource, read_vpk, write_resource, write_vpk

    output = Path(output)
    if output.resolve() == source.resolve():
        raise ValueError('Сохраните пакет с настройками игрового HUD отдельно от исходного.')
    resources = read_vpk(source, None)
    if ADDON_SCRIPT not in resources:
        raise ValueError('Пакет Panorama не поддерживает настройки игрового HUD.')
    kind, blocks = read_resource(resources[ADDON_SCRIPT])
    from .build_panorama_health import MATCH_SCRIPT, with_hero_reader, with_postgame_reader
    script = with_hero_reader(blocks.get(b'DATA', b''))
    if script.count(NATIVE_HUD_MARKER) != 1:
        raise ValueError('Пакет Panorama не поддерживает настройки игрового HUD.')
    # Previously shipped VPKs have the same contour logic with only the transparency switch.
    if normalized and normalized.get('customMinimapBackdrop') is False and b'nativeHudOptions?.customMinimapBackdrop' not in script:
        old_gate = b'const backdropEnabled = spectating && nativeHudOptions?.minimapBackground !== false;'
        if script.count(old_gate) != 1:
            raise ValueError('Пакет Panorama не поддерживает выбор штатной рамки миникарты.')
        script = script.replace(old_gate, b'const backdropEnabled = false;')
    if normalized:
        # Legacy Windows packs omit objectiveHealth from the selector map and
        # unconditionally hide the strip *after* restoring permitted children.
        # Keep the actual game visibility, including the path to both roots.
        if normalized['elements'].get('objectiveHealth') is True:
            hide = b'if (wantsMinimapOnly) for (const panel of nativeHealth) desired.add(panel);'
            hook = b'const desired = new Set(hide);'
            if script.count(hide) == script.count(hook) == 1 and b'const nativeHealth =' in script:
                script = script.replace(hide, b'')
                script = script.replace(hook, b'for (const panel of nativeHealth) if (!show.includes(panel)) show.push(panel);\n        ' + hook)
        if normalized.get('ingameHudKey'):
            script = _with_ingame_key(script, resources)
        script = add_stock_parts(script, normalized['elements'])
        body = json.dumps(normalized, separators=(',', ':'), sort_keys=True).encode('ascii')
        script = script.replace(NATIVE_HUD_MARKER, b'const nativeHudOptions = ' + body + b';', 1)
    blocks[b'DATA'] = script
    resources[ADDON_SCRIPT] = write_resource(kind, blocks)
    if MATCH_SCRIPT in resources and b'function terminalPlayers(' in script:
        kind, blocks = read_resource(resources[MATCH_SCRIPT])
        blocks[b'DATA'] = with_postgame_reader(blocks[b'DATA'])
        resources[MATCH_SCRIPT] = write_resource(kind, blocks)
    # Override only the damage effect in the temporary graphics pack. No
    # game files, cumulative damage settings or shared number textures change.
    if normalized and normalized['elements'].get('showNativeDamageNumbers') is False:
        if not empty_particle:
            raise ValueError('Не найден пустой эффект Deadlock для скрытия цифр урона.')
        resources[DAMAGE_NUMBER_EFFECT] = empty_particle
    elif normalized and normalized['elements'].get('showNativeDamageNumbers') is True:
        # Never inherit a suppression resource from an older graphics template.
        resources.pop(DAMAGE_NUMBER_EFFECT, None)
    if outline is not None:
        resources[OUTLINE_RESOURCE] = outline

    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent, prefix='.panorama-') as directory:
        staged = Path(directory) / output.name
        write_vpk(staged, resources)
        staged.replace(output)
    return output
