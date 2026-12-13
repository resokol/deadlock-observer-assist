"""Generate an offline, searchable companion index from a verified game build."""
import argparse
import base64
import collections
import hashlib
import json
import re
import xml.etree.ElementTree as ET
from pathlib import Path
from zipfile import ZipFile

from observer_assist.hud_packages import _read_zip
from observer_assist.hud_parts import STOCK_PARTS, NATIVE_EFFECTS
from observer_assist.hud_replacements import replacement_groups

ROOT = Path(__file__).parent


def inventory(root, tree):
    files = {f['path'].split('/')[-1]:f for f in tree['tree'] if '/panorama/layout/' in f['path']}
    result = []
    for path in sorted(root.glob('*.xml')):
        data = path.read_bytes()
        source = files[path.name]
        assert hashlib.sha1(f'blob {len(data)}\0'.encode() + data).hexdigest() == source['sha'], path
        panels = []
        def walk(node, parent):
            if node.tag in ('include','styles','scripts'):
                return
            name = node.get('id') or node.get('class') or node.get('name') or node.tag
            if node.tag not in ('root','snippets'):
                panels.append(dict(tag=node.tag, parent=parent, **{k:v for k,v in node.attrib.items()
                                if k in ('id','class','src','text','name','display_location','slots','ability_slot')}))
            for child in node:
                walk(child, name)
        walk(ET.fromstring(data), '')
        result.append(dict(file=path.stem, path=source['path'], panels=panels))
    return result


def icon_data(catalog, local, hero_file):
    heroes = dict(re.findall(r'"(hero_\w+):n"\s+"([^"]+)"',hero_file.read_text('utf-8-sig')))
    rows = []
    for kind in ('hero','ability'):
        names = collections.defaultdict(list)
        for k, v in catalog[kind+'Names'].items():
            if k.isascii() or re.search('[а-я]', k):
                names[v].append(k)
        tiles = catalog[kind+'Icons']
        for key in dict.fromkeys([*tiles, *(catalog['items'] if kind == 'ability' else [])]):
            aliases = names[key]
            if kind=='hero':
                name = next((heroes[k] for k in aliases if k in heroes), None)
                group = 'Герои'
            else:
                name = local['itemNames'].get(key)
                group = 'Предметы' if key in catalog['items'] else 'Способности'
            name = name or next((k for k in aliases if k.isascii()),key)
            rows.append(dict(group=group, id=key, name=name, aliases=aliases, xy=tiles.get(key),
                             tier=catalog['itemTiers'].get(key), **catalog['itemEconomy'].get(key,{})))
    return rows


def build(args):
    package = _read_zip(args.package)
    with ZipFile(args.package) as z:
        local = json.loads(z.read('battle-assets.json'))
    stock = {k:v for _,keys,v in replacement_groups(package) for k in keys}
    stock.update(STOCK_PARTS)
    # Resolve broad stock switches to their actual game IDs for the offline viewer.
    roots = {'topBar':['TopBar'], 'health':['health_and_abilities_container'],
             'abilities':['hud_signature'], 'items':['hud_passive_items','ModsContainer','ActiveAbilitiesMenu'],
             'passiveItems':['hud_passive_items','ModsContainer'], 'activeItems':['ActiveAbilitiesMenu'],
             'stats':['hudPlayerStats','hudActivePlayerStats','gold_and_ap_container','APContainer'],
             'spectatorControls':['spectate_bar'], 'killFeed':['DataFeed'],
             'objectiveHealth':['objectives_health_friendly','objectives_health_enemy']}
    def targets(key):
        if key in STOCK_PARTS:
            return [k.lstrip('.') for k in STOCK_PARTS[key][1:]]
        return [panel for group in stock.get(key, ()) for panel in roots.get(group, [group])]

    controls = [dict(key=f.key, label=f.label, native=stock.get(f.key,()), targets=targets(f.key), default=f.default)
                for f in package.fields if f.kind=='toggle']
    for control in controls:
        if control['key'] == 'showNativeDamageNumbers':
            control['note'] = 'Штатный эффект игры, требует проверки в матче'
        elif control['key'] == 'showCrosshair':
            control['targets'] = ['crosshair', 'ability_element_gun', 'dot_bits', 'gun_crosshair']
            control['note'] = 'Прицел активного HUD. Отдельно проверять смену камеры и боезапас.'
    tree = json.loads(args.tree.read_bytes())
    layouts = inventory(args.xml,tree)
    # Legacy releases resolve a second objective panel that is absent from
    # some game revisions. Only link to actual nodes of the indexed build.
    ids = {p.get('id') for layout in layouts for p in layout['panels']}
    ids.update(cls for layout in layouts for p in layout['panels'] for cls in p.get('class', '').split())
    for control in controls:
        control['targets'] = [name for name in control['targets'] if name in ids]
        if control['native'] and not control['targets']:
            raise ValueError(f"No native target for {control['key']} in this build")
    textures = collections.defaultdict(list)
    for layout in layouts:
        for panel in layout['panels']:
            src = panel.get('src', '')
            if src.startswith('s2r://panorama/images/') and layout['file'] not in textures[src]:
                textures[src].append(layout['file'])
    catalog = json.loads((args.icons/'catalog.json').read_bytes())
    icons = icon_data(catalog,local,args.hero_file)
    map_options = {
        'nativeBackground': ['Фон миникарты', 'Вкл. или выкл.'],
        'nativeBackdrop': ['Контурная рамка миникарты', 'Доступна при включённом фоне'],
        'nativeMinimapColors': ['Цвета миникарты', 'Штатные цвета игры или цвета HUD'],
        'nativeNumbers': ['Клавиши игроков', 'Выкл., поверх портретов или вместо портретов'],
        'nativeNumbersObserver': ['Метки клавиш наблюдателю', 'При включённых клавишах игроков'],
        'nativeNumbersBroadcast': ['Метки клавиш в трансляции', 'При включённых клавишах игроков'],
        'nativeSelective': ['Оставлять только миникарту при запуске', 'Применяется при запуске в режиме «HUD и JSON»'],
    }
    source_columns = ('source', 'name', 'fields', 'note')
    lines = (ROOT / 'SOURCES.md').read_text(encoding='utf-8').splitlines()
    sources = [dict(zip(source_columns, map(str.strip, line.strip('|').split('|')), strict=True))
               for line in lines if line.startswith('| ')][1:]
    result = dict(mapOptions=map_options, sources=sources, sha=tree['sha'], version=package.version, coverage=catalog['coverage'], fingerprint=catalog['fingerprint'],
                  icons=icons, controls=controls, textures=textures, layouts=layouts, retained=NATIVE_EFFECTS,
                  columns=catalog['columns'], rows=catalog['rows'])
    data = json.dumps(result,ensure_ascii=False,separators=(',',':'))
    args.out.with_suffix('.json').write_text(data,encoding='utf-8')
    html = (ROOT/'atlas.html').read_text(encoding='utf-8').replace('/*VERSION*/',package.version).replace('/*CATALOG*/',data.replace('<',r'\u003c'))
    for tag,path in [('SPRITE',args.icons/catalog['image']),('SAMPLE',args.preview)]:
        html = html.replace('/*'+tag+'*/',base64.b64encode(path.read_bytes()).decode('ascii'))
    args.out.with_suffix('.html').write_text(html,encoding='utf-8')
    print(len(layouts),sum(len(f['panels']) for f in layouts),len(icons),len(controls),sum(bool(c['native']) for c in controls))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ('xml','tree','icons','package','hero_file','preview','out'):
        parser.add_argument(key,type=Path)
    build(parser.parse_args())
