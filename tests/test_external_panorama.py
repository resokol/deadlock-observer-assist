from unittest.mock import Mock
import pytest
from observer_assist import panorama_mount, panorama_search_path, steam
from observer_assist.build_panorama_health import ADDON_SCRIPT, OVERLAY_LAYOUT, read_resource, read_vpk, write_resource, write_vpk
from tools.build_standalone_stats_mod import LAYOUTS, build


def test_external_profile_prepares_visual_resources_only_in_full_mode(tmp_path, monkeypatch):
    game = tmp_path / 'citadel'
    game.mkdir()
    original = b'GameInfo { FileSystem { SearchPaths { Game citadel/addons/profile_default Mod citadel Write citadel Game citadel Game core } } }'
    config = game / 'gameinfo.gi'
    config.write_bytes(original)
    profile = game / 'addons' / 'profile_default'
    profile.mkdir(parents=True)
    mod = profile / 'pak01_dir.vpk'
    build(mod)
    initial_mod = mod.read_bytes()
    files = read_vpk(LAYOUTS, None)
    kind, blocks = read_resource(files[ADDON_SCRIPT])
    full = b'const nativeHudOptions = null; const root = $.GetContextPanel(); const custom = nativeHudOptions?.customMinimapBackdrop;'
    files[ADDON_SCRIPT] = write_resource(kind, {**blocks,b'DATA':full})
    pack = tmp_path / 'normal.vpk'
    write_vpk(pack, files)
    monkeypatch.setenv('LOCALAPPDATA', str(tmp_path))
    monkeypatch.setattr(panorama_mount, 'packs', lambda: (pack, tmp_path / 'minimap.vpk'))
    monkeypatch.setattr(panorama_mount.subprocess, 'Popen', Mock())
    monkeypatch.setattr(panorama_mount.subprocess, 'DETACHED_PROCESS', 8, raising=False)
    running = Mock(return_value=False)
    monkeypatch.setattr(steam, 'is_deadlock_running', running)
    from observer_assist.panorama_external import ExternalProfile
    session = ExternalProfile()
    session.update(game, None)
    assert config.read_bytes() == original and not list(game.rglob('pak88_dir.vpk'))
    options = (False, 'off', {'customMinimapBackdrop':False, 'elements':{'chat':False}})
    session.update(game, options)
    mounted, = game.rglob('pak88_dir.vpk')
    assert panorama_search_path.BEGIN in config.read_bytes()
    prepared = read_vpk(mounted,None)
    resource = read_resource(prepared['panorama/layout/dhm_external_session.vxml_c'])[1][b'DATA']
    assert b's2r://panorama/scripts/dhm_external_sampler.vts_c' in resource
    full = read_resource(prepared['panorama/scripts/dhm_external_sampler.vts_c'])[1][b'DATA']
    assert b'"customMinimapBackdrop":false' in full and b'DhmExternalLoader' in full
    previous_id = panorama_mount._file_id(mounted)
    session.update(game, options)
    assert panorama_mount._file_id(mounted) == previous_id
    config.write_bytes(original)  # An external profile refresh can reset the game search paths.
    session.update(game, options)
    assert panorama_search_path.BEGIN in config.read_bytes()
    running.return_value = True
    session.update(game, None)
    assert mounted.is_file()
    running.return_value = False
    session.update(game, None)
    assert config.read_bytes() == original
    assert not mounted.exists()
    assert mod.read_bytes() == initial_mod


def test_stock_game_opening_manager_does_not_prepare_external_files(tmp_path,monkeypatch):
    from observer_assist.panorama_external import ExternalProfile
    game = tmp_path/'citadel'
    game.mkdir()
    config=game/'gameinfo.gi'
    config.write_text('GameInfo { FileSystem { SearchPaths { Game citadel } } }')
    monkeypatch.setattr(steam,'is_deadlock_running',lambda: pytest.fail('unnecessary game lookup'))
    ExternalProfile().update(game,(False,'off',None))
    assert list(game.iterdir()) == [config]


def test_first_external_launch_recognizes_installed_r6_before_dmm_writes_gameinfo(tmp_path, monkeypatch):
    from observer_assist.panorama_external import has_staged_data_mod
    folder = tmp_path / 'addons2' / 'profile_default'
    folder.mkdir(parents=True)
    shipped = tmp_path / 'shipped.vpk'
    build(shipped)
    monkeypatch.setattr(panorama_mount, 'standalone_pack', lambda: shipped)
    candidate = folder / 'pak02_dir.vpk'
    candidate.write_bytes(b'x' * shipped.stat().st_size)
    assert not has_staged_data_mod(tmp_path)
    candidate.write_bytes(shipped.read_bytes())
    assert has_staged_data_mod(tmp_path)

def test_previous_standalone_package_detected_without_changing_mod_profile(tmp_path,monkeypatch):
    from hashlib import sha256
    from observer_assist.panorama_external import has_staged_data_mod
    folder=tmp_path/'addons2'/'profile_default';folder.mkdir(parents=True)
    shipped=tmp_path/'r7.vpk';build(shipped)
    monkeypatch.setattr(panorama_mount,'standalone_pack',lambda:shipped)
    old=b'previous known standalone package'
    monkeypatch.setattr(panorama_mount,'LEGACY_STANDALONE',{'r6.vpk':(len(old),sha256(old).hexdigest())})
    candidate=folder/'pak02_dir.vpk';candidate.write_bytes(old)
    assert has_staged_data_mod(tmp_path) and candidate.read_bytes()==old
    candidate.write_bytes(b'x'*len(old));assert not has_staged_data_mod(tmp_path)
