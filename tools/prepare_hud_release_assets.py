"""Prepare updated release assets from the user's existing 0.4.14 distribution."""
from argparse import ArgumentParser
import hashlib
import json
import re
from runpy import run_path
from pathlib import Path
import shutil
from zipfile import ZIP_DEFLATED, ZipFile

from observer_assist.build_panorama_health import ADDON_SCRIPT, MINIMAP_BACKDROP, compose_sampler, read_resource, read_vpk, write_resource, write_vpk


ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / 'observer_assist' / 'hud_web'


def prepare(app, user_assets, destination):
    for name in ('GameIcons', 'HUDs'):
        shutil.copytree(user_assets / name, destination / name, dirs_exist_ok=True)
    catalog_path = destination / 'GameIcons' / 'catalog.json'
    catalog = json.loads(catalog_path.read_text(encoding='utf8'))
    tiers = json.loads((WEB / 'item-tiers.json').read_text(encoding='utf8'))['tiers']
    catalog['itemTiers'] = {**{str(item): tiers[str(item)] for item in catalog['items'] if str(item) in tiers},
                            **catalog.get('itemTiers', {})}
    economy = json.loads((WEB / 'item-economy.json').read_text(encoding='utf8'))['itemEconomy']
    catalog['itemEconomy'] = {**{str(item): economy[str(item)] for item in catalog['items'] if str(item) in economy},
                              **catalog.get('itemEconomy', {})}
    catalog_path.write_text(json.dumps(catalog, separators=(',', ':')), encoding='utf8')

    battle = destination / 'HUDs' / 'battle-report.zip'
    staged = battle.with_suffix('.new')
    shared = {'overlay.js': 'overlay.js', 'broadcast.css': 'overlay.css', 'signals.js': 'signals.js'}
    with ZipFile(battle) as original, ZipFile(staged, 'w', compression=ZIP_DEFLATED, compresslevel=9) as output:
        for name in original.namelist():
            renderer = shared.get(name)
            if name in {'index.html', 'battle-report.js', 'overlay.css', 'panel.json', 'hud.json'}:
                content = (ROOT / 'hud-presets' / 'battle-report' / name).read_bytes()
            else:
                content = (WEB / 'default' / renderer).read_bytes() if renderer else original.read(name)
            output.writestr(name, content)
    staged.replace(battle)
    run_path(str(ROOT / "hud-presets" / "pack.py"))["pack"]("battle-report-emd", destination / "HUDs" / "battle-report-emd.zip")

    panorama = destination / 'Panorama'
    panorama.mkdir(exist_ok=True)
    packs = sorted((app / 'Panorama' / '0.4.14').glob('*.vpk'))
    if not packs:
        raise ValueError('Missing 0.4.14 Panorama VPKs')
    # This released resource matches panorama/minimap_surface.svg. Legacy variants
    # omit it, but use the same sampler after this update.
    reference = app / 'Panorama' / '0.4.14' / 'minimap-logo-fast-pause-rift-midboss.vpk'
    backdrop = read_vpk(reference, {MINIMAP_BACKDROP})[MINIMAP_BACKDROP]
    if hashlib.sha256(backdrop).hexdigest() != 'e33d81667c48caaea8114e682d3b1c7af4f13175a4c040475ab651d89f252bdd':
        raise ValueError('Unexpected minimap contour in the 0.4.14 release')
    for pack in packs:
        resources = read_vpk(pack, None)
        kind, blocks = read_resource(resources[ADDON_SCRIPT])
        previous = blocks[b'DATA']
        modes = re.findall(rb'const wantsMinimapOnly = (true|false);', previous)
        numbers = re.findall(rb"const mode = '(off|overlay|replace|local)';", previous)
        if len(modes) != 1 or len(numbers) > 1:
            raise ValueError(f'Unrecognized sampler variant: {pack.name}')
        blocks[b'DATA'] = compose_sampler(modes[0] == b'true', numbers[0].decode() if numbers else 'off')
        resources[ADDON_SCRIPT] = write_resource(kind, blocks)
        resources[MINIMAP_BACKDROP] = backdrop
        target = panorama / pack.name
        write_vpk(target, resources)
        if read_vpk(target, None) != resources:
            raise ValueError(f'Invalid generated Panorama package: {pack.name}')


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('app', type=Path, help='Extracted original app directory')
    parser.add_argument('user_assets', type=Path, help='Extracted original GameIcons and HUDs directory')
    parser.add_argument('destination', type=Path)
    args = parser.parse_args()
    prepare(args.app, args.user_assets, args.destination)
