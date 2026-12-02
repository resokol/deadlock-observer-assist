"""Prepare updated release assets from the user's existing 0.4.14 distribution."""
from argparse import ArgumentParser
import json
from pathlib import Path
import shutil
from zipfile import ZIP_DEFLATED, ZipFile

from observer_assist.build_panorama_health import ADDON_SCRIPT, read_resource, read_vpk, write_resource, write_vpk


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
    catalog_path.write_text(json.dumps(catalog, separators=(',', ':')), encoding='utf8')

    battle = destination / 'HUDs' / 'battle-report.zip'
    staged = battle.with_suffix('.new')
    shared = {'overlay.js': 'overlay.js', 'broadcast.css': 'overlay.css'}
    with ZipFile(battle) as original, ZipFile(staged, 'w', compression=ZIP_DEFLATED, compresslevel=9) as output:
        for name in original.namelist():
            renderer = shared.get(name)
            if name == 'panel.json':
                content = (ROOT / 'hud-presets' / 'battle-report' / 'panel.json').read_bytes()
            else:
                content = (WEB / 'default' / renderer).read_bytes() if renderer else original.read(name)
            output.writestr(name, content)
    staged.replace(battle)

    panorama = destination / 'Panorama'
    panorama.mkdir(exist_ok=True)
    for pack in (app / 'Panorama' / '0.4.14').glob('*.vpk'):
        resources = read_vpk(pack, None)
        kind, blocks = read_resource(resources[ADDON_SCRIPT])
        script = blocks[b'DATA']
        if b'function updateMinimapBackdrop' not in script:
            shutil.copy2(pack, panorama / pack.name)
            continue
        start = script.index(b'    let hiddenMinimapFrame = null;')
        end = script.index(b'    function updateSpectatorMinimap', start)
        script = (script[:start] + b"    let hiddenMinimapLocation = null;\n"
                  b"    let originalMinimapLocationOpacity = '';\n\n" + script[end:])
        start = script.index(b'        // The transparent-background option')
        end = script.index(b'        const visibleLocation', start)
        script = script[:start] + b'        // Preserve the native minimap terrain and lane palette.\n' + script[end:]
        blocks[b'DATA'] = script
        resources[ADDON_SCRIPT] = write_resource(kind, blocks)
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
