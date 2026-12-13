"""Mount a manager-owned Panorama pack for one game process."""

from hashlib import sha256
import json
import logging
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

from . import panorama_search_path
from .native_hud_config import EMPTY_PARTICLE, normalize_native_hud_options, rewrite_native_hud_pack
from .panorama_outline import OUTLINE_RESOURCE, recolor_spectator_outlines


STANDALONE_NAME = 'HUD-Player-Positions-and-Stats-r15.vpk'
# Exact public previous package, for existing DMM profiles and abandoned
# manager-owned mounts even after a clean application installation.
LEGACY_STANDALONE = {'HUD-Player-Positions-and-Stats-r14.vpk':
    (41683, '28da951bb79e89648b89c26ada6c1fe27ac8386c4c1eff8ac5ecbed7a5fd103b'),
    'HUD-Player-Positions-and-Stats-r13.vpk':
    (40947, 'cc9270b00b1791c86ab7809f849e1e994dfa462078fc87fcd0f44b50b3a5c0a7'),
    'HUD-Player-Positions-and-Stats-r12.vpk':
    (35203, 'fd4f97253d36838093d9c1ffa5448f8d34b22c0237aed3b3c5c600f2f53c4719'),
    'HUD-Player-Positions-and-Stats-r11.vpk':
    (33827, 'e3affb9f790fdea3675fb0d8b9cfbcff14771bee84920761111f5b26d22be06b'),
    'HUD-Player-Positions-and-Stats-r10.vpk':
    (32643, 'f31b994b0acfaaa0f69c2253345f9221e72b638af3b30226ec18ed95c449f704'),
    'HUD-Player-Positions-and-Stats-r9.vpk':
    (31907, '20e0c6b6fc988806e9d7e0253a1be42c82e8f6a7882485e3b9f60d2be8d58923'),
    'HUD-Player-Positions-and-Stats-r8.vpk':
    (26339, 'f2759c842ee3ad192bacdd3d721de7da5c7c3c143543abb15d8e568d48de71b7'),
    'HUD-Player-Positions-and-Stats-r7.vpk':
    (22803, 'a2c8a429dbf14123444cfa850b811927250d4398fb74485fead897b3ce4c5556'),
    'HUD-Player-Positions-and-Stats-r6.vpk':
    (22259, '4d197f8922f149baf1d893f5fee98677e58e43f86d4c2f082a67ebf9b2b8aa3f')}

def legacy_standalone(path, name=None):
    try:
        size=path.stat().st_size
        return any((not name or name==ident) and size==length and sha256(path.read_bytes()).hexdigest()==digest
                   for ident,(length,digest) in LEGACY_STANDALONE.items())
    except FileNotFoundError:return False



def _paper_source_assets():
    # The source preview can read installed packs in place. Never use this
    # development launcher override in the installed application.
    if not getattr(sys, 'frozen', False) and os.environ.get('DHM_PAPER_SOURCE_ASSETS'):
        return Path(os.environ['DHM_PAPER_SOURCE_ASSETS'])
    return None


def standalone_pack():
    root = _paper_source_assets()
    local = Path(__file__).resolve().parents[1] / 'ModManager' / STANDALONE_NAME
    if root and local.is_file():
        return local
    if root and (root / 'ModManager' / STANDALONE_NAME).is_file():
        return root / 'ModManager' / STANDALONE_NAME
    if getattr(sys, 'frozen', False):
        return Path(sys.executable).parent / 'ModManager' / STANDALONE_NAME
    return _cached_packs()[0].parent / 'ModManager' / STANDALONE_NAME


NUMBER_MODES = ('overlay', 'replace', 'local')


class PanoramaConflict(RuntimeError):
    def __init__(self, path):
        super().__init__('Пакет Panorama в папке игры изменён. Новый режим не применён.')
        self.path = Path(path)


def _cached_packs():
    directory = Path(os.environ['LOCALAPPDATA']) / 'DeadlockHUDManager' / 'Panorama'
    return directory / 'normal.vpk', directory / 'minimap.vpk'


def _release_directory():
    if getattr(sys, 'frozen', False):
        return Path(sys.executable).parent / 'Panorama'
    return None


def packs():
    source = _paper_source_assets()
    if source:
        for version in ('0.4.103', '0.4.102', '0.4.101', '0.4.100', '0.4.99', '0.4.98', '0.4.97', '0.4.96', '0.4.95', '0.4.94', '0.4.93', '0.4.92', '0.4.91'):
            directory = source / 'Panorama' / version
            if (directory / 'normal.vpk').is_file() and (directory / 'minimap.vpk').is_file():
                return directory / 'normal.vpk', directory / 'minimap.vpk'
    root = _release_directory()
    if root is not None:
        from ._release_keys import RELEASE

        directory = root / RELEASE['version']
        normal = directory / 'normal.vpk'
        if normal.is_file():
            return normal, directory / 'minimap.vpk'
    return _cached_packs()


def _digest(path):
    return sha256(path.read_bytes()).digest()


def _replace(installed, source):
    with tempfile.NamedTemporaryFile(dir=installed.parent, suffix='.tmp', delete=False) as stream:
        temp = Path(stream.name)
        with source.open('rb') as payload:
            shutil.copyfileobj(payload, stream)
    try:
        os.replace(temp, installed)
    finally:
        temp.unlink(missing_ok=True)


def _seed(installed, source):
    installed.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=installed.parent, delete=False) as stream:
        temp = Path(stream.name)
    try:
        shutil.copyfile(source, temp)
        # Both operations fail if another add-on has already claimed the path.
        if sys.platform == 'win32':
            temp.rename(installed)
        else:
            os.link(temp, installed)
    except FileExistsError:
        pass
    finally:
        temp.unlink(missing_ok=True)


def _numbered_pack(path, numbers):
    return path if numbers == 'off' else path.with_stem(f'{path.stem}-{numbers}')


def _logo_pack(minimap):
    return minimap.with_stem(f'{minimap.stem}-logo')


def _fast_pack(path):
    return path.with_stem(f'{path.stem}-fast')


def _pause_pack(fast):
    return fast.with_stem(f'{fast.stem}-pause')


def _rift_pack(path):
    return path.with_stem(f'{path.stem}-rift')


def _mid_boss_pack(rift):
    return rift.with_stem(f'{rift.stem}-midboss')


def _variants(normal, minimap):
    logo = _logo_pack(minimap)
    normal_fast, logo_fast = _fast_pack(normal), _fast_pack(logo)
    pause = _pause_pack(logo_fast)
    rifts = _rift_pack(normal_fast), _rift_pack(pause)
    bases = (normal, minimap, logo, normal_fast, logo_fast, pause,
             *rifts, *(_mid_boss_pack(rift) for rift in rifts))
    return [*bases[1:], *(_numbered_pack(path, mode) for path in bases for mode in NUMBER_MODES)]


def _known_packs(current):
    sources = [current, _cached_packs()]
    root = _release_directory()
    if root is not None and root.is_dir():
        sources.extend((directory / 'normal.vpk', directory / 'minimap.vpk')
                       for directory in root.iterdir() if directory.is_dir())
    # A game launched with an older installation can leave its own pack mounted.
    standalone = standalone_pack()
    previous = standalone.parent.glob('HUD-Player-Positions-and-Stats-r[0-9]*.vpk')
    return [standalone, *previous] + [path for normal, minimap in dict.fromkeys(sources)
            for path in (normal, *_variants(normal, minimap))] + list(_configured_directory().glob('*/*.vpk'))


def _configured_directory():
    return _cached_packs()[0].parent / 'configured'


def _configure_pack(selected, options, stock_index):
    from struct import error as StructError
    from .build_panorama_health import HERO_READER_HOOK, read_resource, read_vpk

    if options is None:
        raw = selected.read_bytes()
        needs_card_reader = b'function playerRows(' in raw and b'sweepDegrees' not in raw
        needs_postgame = b'doa_match_id\0' in raw and b'function terminalPlayers(' in raw and b'[DOA-POSTGAME-MVP]' not in raw
        if not needs_card_reader and not needs_postgame and (HERO_READER_HOOK not in raw or b'function doaHeroReadings(' in raw):
            return selected
        options = {}

    empty_particle = None
    if options.get('elements', {}).get('showNativeDamageNumbers') is False:
        try:
            empty_particle = read_vpk(stock_index, {EMPTY_PARTICLE})[EMPTY_PARTICLE]
            if not read_resource(empty_particle)[1].get(b'DATA'):
                raise ValueError('Пустой блок DATA.')
        except (OSError, ValueError, StructError) as exc:
            raise ValueError('Не удалось прочитать эффект Deadlock для скрытия цифр урона. '
                             'Включите «Цифры урона в игре» или проверьте файлы игры.') from exc
    outline = None
    colors = options.get('minimapTeamColors')
    if colors:
        try:
            resource = read_vpk(stock_index, {OUTLINE_RESOURCE})[OUTLINE_RESOURCE]
            outline = recolor_spectator_outlines(resource, colors)
        except (IndexError, OSError, ValueError) as exc:
            logging.getLogger(__name__).warning('Could not apply Deadlock observer outline colors: %s', exc)
    config = b'hero-state-v12' + _digest(selected) + json.dumps(options, sort_keys=True).encode('ascii')
    fingerprint = sha256(config + (outline or b'') + (empty_particle or b'')).hexdigest()
    target = _configured_directory() / fingerprint / selected.name
    return rewrite_native_hud_pack(selected, target, options, outline=outline, empty_particle=empty_particle, upgrade_reader=True)


def _file_id(path):
    stat = path.stat()
    return f'{stat.st_ino}-{stat.st_mtime_ns}'


def restore(installed, mounted=None):
    """Remove only a recognized manager pack from this launch."""
    if installed.is_symlink() or installed.parent.is_symlink() or not installed.is_file():
        return
    name, _, expected_id = (mounted or '').partition('|')
    file_id = _file_id(installed)
    if expected_id and expected_id != file_id:
        return
    digest = _digest(installed)
    if legacy_standalone(installed,name) or any((not name or path.name == name) and path.is_file() and _digest(path) == digest
           for path in _known_packs(packs())):
        if installed.is_file() and _file_id(installed) == file_id:
            if installed.parent.name == panorama_search_path.SESSION:
                panorama_search_path.remove(installed.parent.parent)
            installed.unlink()
            if installed.parent.name == panorama_search_path.SESSION:
                try:
                    installed.parent.rmdir()
                except OSError:
                    pass


def mount(citadel, *, minimap_only=True, numbers='off', native_hud=None, external=False):
    normal, minimap = packs()
    if numbers not in ('off', *NUMBER_MODES):
        raise RuntimeError('Неизвестный режим номеров на миникарте.')
    base = _logo_pack(minimap) if minimap_only else normal
    fast = _fast_pack(base)
    preferred = _pause_pack(fast) if minimap_only else fast
    fallbacks = (fast, base, minimap) if minimap_only else (base,)
    rift = _rift_pack(preferred)
    variants = (_mid_boss_pack(rift), rift, preferred, *fallbacks)
    paths = [_numbered_pack(path, numbers) for path in variants]
    selected = next((path for path in paths if path.is_file()), paths[-1])
    if numbers != 'off' and not selected.is_file():
        raise RuntimeError('Пакет Panorama для выбранного режима номеров не установлен.')
    if not all(path.is_file() for path in (normal, selected)):
        raise RuntimeError('Установите базовый и выбранный пакеты Panorama.')
    try:
        selected = _configure_pack(selected, normalize_native_hud_options(native_hud), citadel / 'pak01_dir.vpk')
    except ValueError as exc:
        raise RuntimeError(str(exc)) from exc
    if external:
        from .panorama_external import build_session_pack
        selected = build_session_pack(selected, _configured_directory())
    return _mount_selected(citadel, normal, selected, data_only=False, external=external)


def mount_data(citadel):
    selected = standalone_pack()
    if not selected.is_file():
        if getattr(sys, 'frozen', False):
            raise RuntimeError('Не найден пакет данных Panorama в папке ModManager приложения.')
        from tools.build_standalone_stats_mod import build
        build(selected)
    return _mount_selected(citadel, selected, selected, data_only=True)


def _mount_selected(citadel, seed, selected, *, data_only, external=False):
    # A previous launch may have lost its watcher. Only a recognized pack
    # belonging to the other mode may be removed, and only before Steam starts.
    private = citadel / panorama_search_path.SESSION
    if data_only:
        restore(citadel / 'addons' / 'pak88_dir.vpk')
    other = private / ('pak88_dir.vpk' if data_only else 'pak01_dir.vpk')
    if other.is_file():
        restore(other)
    installed, search_path_change = panorama_search_path.plan(citadel, data_only=data_only, private_only=external)
    if installed.is_symlink() or installed.parent.is_symlink():
        raise PanoramaConflict(installed)
    if installed.parent.name == panorama_search_path.SESSION and installed.parent.exists():
        if any(path != installed for path in installed.parent.iterdir()):
            raise RuntimeError('Папка сессии HUD Manager содержит посторонние файлы.')
    if not installed.exists():
        _seed(installed, seed)
    installed_digest = _digest(installed)
    if not legacy_standalone(installed) and not any(path.is_file() and _digest(path) == installed_digest
               for path in _known_packs(packs())):
        raise PanoramaConflict(installed)
    _replace(installed, selected)
    mounted = selected.name + '|' + _file_id(installed)
    argv = [sys.executable]
    if getattr(sys, 'frozen', False):
        argv.append('--restore-panorama-pack')
    else:
        argv.extend(['-m', 'observer_assist.panorama_mount'])
    try:
        if search_path_change:
            panorama_search_path.replace(citadel / 'gameinfo.gi', *search_path_change)
        owner = [str(os.getpid())] if external else []
        subprocess.Popen([*argv, str(installed), mounted, *owner], creationflags=subprocess.DETACHED_PROCESS,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except (OSError, ValueError, RuntimeError):
        restore(installed, mounted)
        raise
    return installed


def _owner_alive(pid):
    import ctypes
    from ctypes import wintypes
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    process = kernel.OpenProcess(0x00100000, False, int(pid))  # SYNCHRONIZE
    if not process:
        return False
    try:
        return kernel.WaitForSingleObject(process, 0) == 258  # WAIT_TIMEOUT
    finally:
        kernel.CloseHandle(process)


def watch(installed, mounted=None, owner=None):
    from .steam import is_deadlock_running

    deadline = time.monotonic() + 90
    seen = False
    absent = 0
    failures = 0
    while True:
        try:
            if owner and (not installed.exists() or _file_id(installed) != mounted.partition('|')[2]):
                return
            running = is_deadlock_running()
        except (OSError, subprocess.SubprocessError):
            time.sleep(2)
            continue
        if running:
            seen, absent = True, 0
        else:
            absent += 1
            expired = not seen and (not _owner_alive(owner) if owner else time.monotonic() >= deadline)
            if (seen and absent >= 2) or expired:
                try:
                    restore(installed, mounted)
                    return
                except OSError:
                    failures += 1
                    if failures >= 5:
                        return
        time.sleep(2)


if __name__ == '__main__':
    watch(Path(sys.argv[1]), *sys.argv[2:])
