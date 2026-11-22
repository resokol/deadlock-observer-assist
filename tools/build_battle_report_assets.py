"""Export alternate hero portraits and English item names from installed Deadlock assets."""

from argparse import ArgumentParser
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory

import cv2
import numpy as np

from observer_assist.game_icons import (
    FIELD, LOCALIZED, METADATA_PATHS, _export, _read_tile, archive_assets, collect,
    definitions, resolve_image, string_token,
)


def english_items(citadel, item_ids):
    names = {}
    root = citadel / 'resource' / 'localization'
    for folder in ('citadel_gc_mod_names', 'citadel_mods'):
        for file in sorted((root / folder).glob('*_english.txt')):
            source = file.read_bytes()
            encoding = 'utf-16' if source.startswith((b'\xff\xfe', b'\xfe\xff')) else 'utf-8-sig'
            for entry in LOCALIZED.finditer(source.decode(encoding)):
                item_id = str(string_token(entry[1].lower().removesuffix(':n')))
                if item_id in item_ids:
                    name = re.sub(r'#\|[^|]+\|#', '', entry[2]).replace(r'\"', '"').strip()
                    if name:
                        names[item_id] = name
    return names


def add_item_fallbacks(names, abilities, item_ids):
    for token in abilities:
        if not token.startswith('upgrade_'):
            continue
        item = str(string_token(token))
        if item in item_ids:
            names.setdefault(item, token.removeprefix('upgrade_').replace('_', ' ').title())


def alternate_portraits(work, assets):
    variants = {re.sub(r'_[a-f0-9]{8}(?=\.vtex_c$)', '', path): path for path in sorted(assets, reverse=True)}
    heroes = definitions((work / 'scripts/heroes.vdata').read_text(encoding='utf-8-sig'))
    portraits = {'critical': {}, 'gloat': {}}
    playable = set()
    for name, body in heroes.items():
        match = re.search(r'^\t\tm_HeroID = (\d+)', body, re.MULTILINE)
        if not match or match[1] == '0':
            continue
        hero_id = match[1]
        if name != 'hero_targetdummy' and not re.search(r'^\t\t(?:m_bPlayerSelectable = false|m_bDisabled = true|m_bInDevelopment = true)',
                         body, re.MULTILINE):
            playable.add(hero_id)
        fields = dict(FIELD.findall(body))
        for state, images in portraits.items():
            image = resolve_image(fields.get('m_strIconHeroCard' + state.title()), assets, variants)
            if image:
                images[hero_id] = image
    return portraits, playable


def _square(tile, size):
    y_values, x_values = np.nonzero(tile[:, :, 3] > 16)
    if not len(y_values):
        return None
    top, bottom = int(y_values.min()), int(y_values.max()) + 1
    left, right = int(x_values.min()), int(x_values.max()) + 1
    edge = min(bottom - top, right - left)
    y = top + round(((bottom - top) - edge) * .18)
    x = left + ((right - left) - edge) // 2
    return cv2.resize(tile[y:y+edge, x:x+edge], (size, size), interpolation=cv2.INTER_AREA)


def portrait_sheet(portraits, work, destination):
    files = sorted(set(portraits.values()))
    if not files:
        raise RuntimeError(f'No Deadlock portraits found for {destination.name}')
    cell, columns = 80, 8
    rows = (len(files) + columns - 1) // columns
    sheet = np.zeros((rows * cell, columns * cell, 4), dtype=np.uint8)
    positions = {}
    for i, file in enumerate(files):
        tile = _read_tile(file, work, 240)
        square = _square(tile, cell) if tile is not None else None
        if square is None:
            continue
        row, column = divmod(i, columns)
        sheet[row*cell:(row+1)*cell, column*cell:(column+1)*cell] = square
        positions[file] = [column, row]
    encoded, pixels = cv2.imencode('.webp', sheet, [cv2.IMWRITE_WEBP_QUALITY, 84])
    if not encoded or len(positions) < 10:
        raise RuntimeError(f'Could not build {destination.name} from Deadlock assets')
    destination.write_bytes(pixels.tobytes())
    return {
        'heroIcons': {hero: positions[path] for hero, path in portraits.items() if path in positions},
        'columns': columns, 'rows': rows,
    }


def build(citadel, tool, destination):
    index = citadel / 'pak01_dir.vpk'
    assets = archive_assets(index)
    with TemporaryDirectory() as work_dir:
        work = Path(work_dir)
        _export(tool, index, work, METADATA_PATHS)
        _, _, catalog = collect(citadel, work, assets)
        abilities = definitions((work / 'scripts/abilities.vdata').read_text(encoding='utf-8-sig'))
        portraits, playable = alternate_portraits(work, assets)
        files = sorted({path for state in portraits.values() for path in state.values()})
        _export(tool, index, work, files)
        destination.mkdir(parents=True, exist_ok=True)
        critical = portrait_sheet(portraits['critical'], work, destination / 'critical-heroes.webp')
        gloat = portrait_sheet(portraits['gloat'], work, destination / 'gloat-heroes.webp')
    item_ids = set(catalog['items'])
    names = english_items(citadel, item_ids)
    official_names = len(names)
    add_item_fallbacks(names, abilities, item_ids)
    aliases = {name: item for name, item in catalog['abilityNames'].items() if item in names}
    if not names:
        raise RuntimeError('No English item names found in Deadlock assets')
    hero_ids = critical['heroIcons'].keys() | gloat['heroIcons'].keys()
    (destination / 'battle-assets.json').write_text(json.dumps({
        **critical, 'gloat': gloat,
        'heroNames': {name: hero for name, hero in catalog['heroNames'].items() if hero in hero_ids},
        'itemNames': names, 'itemAliases': aliases,
    }, ensure_ascii=False, separators=(',', ':')), encoding='utf-8')
    return {
        'playableHeroes': len(playable), 'playableCriticalPortraits': len(playable & critical['heroIcons'].keys()),
        'missingCriticalPortraits': sorted(playable - critical['heroIcons'].keys()),
        'playableGloatPortraits': len(playable & gloat['heroIcons'].keys()),
        'missingGloatPortraits': sorted(playable - gloat['heroIcons'].keys()),
        'itemDefinitions': len(item_ids), 'itemEnglishNames': len(names), 'officialEnglishNames': official_names,
        'localizedAliases': len(aliases),
    }


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('citadel', type=Path)
    parser.add_argument('tool', type=Path)
    parser.add_argument('destination', type=Path)
    args = parser.parse_args()
    print(json.dumps(build(args.citadel, args.tool, args.destination)))
