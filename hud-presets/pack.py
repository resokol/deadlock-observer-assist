"""Build a self-contained HUD ZIP for import into Deadlock HUD Manager."""

from argparse import ArgumentParser
import json
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile


ROOT = Path(__file__).resolve().parent
SHARED_ASSETS = ('overlay.js', 'latin.woff2', 'cyrillic.woff2', 'font-license.txt')
BROADCAST_SOURCE = ROOT.parent / 'observer_assist' / 'hud_web' / 'default'


def pack(slug, destination):
    emd = slug == 'battle-report-emd'
    source = ROOT / ('battle-report' if emd else slug)
    files = {path.name: path for path in source.iterdir() if path.is_file()}
    for name in SHARED_ASSETS:
        files.setdefault(name, ROOT / 'amber-sapphire' / name)
    if slug == 'battle-report' or emd:
        for name in ('overlay.js', 'signals.js', 'icons.json', 'icons.webp'):
            files[name] = BROADCAST_SOURCE / name
        files['broadcast.css'] = BROADCAST_SOURCE / 'overlay.css'
    if emd:
        files.update({path.name: path for path in (ROOT / slug).iterdir() if path.is_file()})
        files['hud.json'] = BROADCAST_SOURCE.parent / 'battle-report-emd.json'
        if 'emd.css' not in files:
            raise ValueError('EMD stylesheet is missing')
    with ZipFile(destination, 'w', compression=ZIP_DEFLATED, compresslevel=9) as archive:
        for name, path in sorted(files.items()):
            if emd and name == 'index.html':
                archive.writestr(name, path.read_bytes().replace(
                    b'<title>' + 'Боевая сводка'.encode() + b'</title>', b'<title>EMD.ONE</title>').replace(
                    b'<link rel="stylesheet" href="overlay.css">',
                    b'<link rel="stylesheet" href="overlay.css">\n<link rel="stylesheet" href="emd.css">'))
            elif emd and name == 'panel.json':
                panel = json.loads(path.read_bytes())
                for field in panel['fields']:
                    if field['key'] in ('leftColor', 'rightColor'):
                        field['default'] = {'leftColor': '#8b38d5', 'rightColor': '#fba632'}[field['key']]
                archive.writestr(name, json.dumps(panel, ensure_ascii=False, indent=2) + '\n')
            else:
                archive.write(path, name)


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('preset', choices=sorted(['battle-report-emd', *(path.name for path in ROOT.iterdir() if (path / 'hud.json').is_file())]))
    parser.add_argument('destination', type=Path)
    args = parser.parse_args()
    pack(args.preset, args.destination)
