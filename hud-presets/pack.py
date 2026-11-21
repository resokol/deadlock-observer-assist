"""Build a self-contained HUD ZIP for import into Deadlock HUD Manager."""

from argparse import ArgumentParser
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile


ROOT = Path(__file__).resolve().parent
SHARED_ASSETS = ('overlay.js', 'latin.woff2', 'cyrillic.woff2', 'font-license.txt')


def pack(slug, destination):
    source = ROOT / slug
    files = {path.name: path for path in source.iterdir() if path.is_file()}
    for name in SHARED_ASSETS:
        files.setdefault(name, ROOT / 'amber-sapphire' / name)
    with ZipFile(destination, 'w', compression=ZIP_DEFLATED, compresslevel=9) as archive:
        for name, path in sorted(files.items()):
            archive.write(path, name)


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('preset', choices=sorted(path.name for path in ROOT.iterdir() if (path / 'hud.json').is_file()))
    parser.add_argument('destination', type=Path)
    args = parser.parse_args()
    pack(args.preset, args.destination)
