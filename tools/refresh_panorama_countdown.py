"""Refresh only the countdown in staged release VPKs, preserving HUD variants."""

from argparse import ArgumentParser
from pathlib import Path
from tempfile import TemporaryDirectory

from observer_assist.build_panorama_health import ADDON_SCRIPT, read_resource, read_vpk, write_resource, write_vpk


START = b'    function midBossCountdown('
END = b'    function publishRoster('
CALL = b'midBossTimer: midBossCountdown(top, minimap, gameClock),'


def countdown_block(script):
    if script.count(START) != 1 or script.count(END) != 1:
        raise ValueError('Не найден единственный блок таймера Panorama.')
    start, end = script.index(START), script.index(END)
    if end <= start:
        raise ValueError('Неверный порядок функций Panorama.')
    return start, end


def refresh_pack(source, destination, sampler):
    source, destination = Path(source), Path(destination)
    if source.resolve() == destination.resolve() or destination.exists():
        raise ValueError('Сохраните новый пакет отдельно от существующего.')
    files = read_vpk(source, None)
    kind, blocks = read_resource(files[ADDON_SCRIPT])
    script = blocks[b'DATA']
    start, end = countdown_block(script)
    fresh = Path(sampler).read_bytes()
    first, last = countdown_block(fresh)
    if script.count(CALL) != 1:
        raise ValueError('Пакет не содержит ожидаемый вызов таймера.')
    script = (script[:start] + fresh[first:last] + script[end:]).replace(
        CALL, CALL + b'\n            midBossRespawnAt: bossCountdown?.deadline > bossCountdown?.clock ? bossCountdown.deadline : null,', 1)
    files[ADDON_SCRIPT] = write_resource(kind, {**blocks, b'DATA': script})
    destination.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=destination.parent, prefix='.countdown-') as directory:
        staged = Path(directory) / destination.name
        write_vpk(staged, files)
        if read_vpk(staged, None) != files:
            raise ValueError('Проверка нового пакета Panorama не пройдена.')
        staged.replace(destination)


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('destination', type=Path)
    args = parser.parse_args()
    sampler = Path(__file__).resolve().parents[1] / 'observer_assist/panorama/health_sampler.js'
    count = 0
    for pack in sorted(args.source.glob('*.vpk')):
        refresh_pack(pack, args.destination / pack.name, sampler)
        count += 1
    if not count:
        parser.error('Пакеты Panorama не найдены.')
    print(f'Refreshed and verified {count} staged Panorama packs')
