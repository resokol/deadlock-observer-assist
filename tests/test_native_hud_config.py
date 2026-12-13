import pytest

from observer_assist.build_panorama_health import ADDON_SCRIPT, read_resource, read_vpk, write_resource, write_vpk


def test_normalizes_only_known_boolean_options():
    from observer_assist.native_hud_config import normalize_native_hud_options

    assert normalize_native_hud_options(None) is None
    assert normalize_native_hud_options({'minimapBackground': True, 'elements': {}}) is None
    assert normalize_native_hud_options({'minimapBackground': False}) == {
        'minimapBackground': False, 'elements': {},
    }
    assert normalize_native_hud_options({'elements': {'topBar': True, 'items': False}}) == {
        'minimapBackground': True, 'elements': {'topBar': True, 'items': False},
    }
    assert normalize_native_hud_options({'nativeObjectives': True}) == {
        'minimapBackground': True, 'elements': {}, 'nativeObjectives': True}
    assert normalize_native_hud_options({'nativeObjectives': False}) is None
    assert normalize_native_hud_options({'suppressRiftAnnouncement': True}) == {
        'minimapBackground': True, 'elements': {}, 'suppressRiftAnnouncement': True}
    assert normalize_native_hud_options({'suppressRiftAnnouncement': False}) is None
    assert normalize_native_hud_options({'nativeMinimapColors': True,
                                         'minimapTeamColors': {'left': '#ABCDEF', 'right': '#123456'}}) == {
        'minimapBackground': True, 'elements': {}, 'nativeMinimapColors': True,
        'minimapTeamColors': {'left': '#abcdef', 'right': '#123456'}}
    assert normalize_native_hud_options({'nativeMinimapColors': False}) is None
    for invalid in [[], {'nativeMinimapColors': 1}, {'suppressRiftAnnouncement': 1}, {'nativeObjectives': 1}, {'minimapBackground': 0}, {'elements': []}, {'elements': {'pause': False}},
                    {'elements': {'topBar': 1}}, {'unknown': True}]:
        with pytest.raises(ValueError):
            normalize_native_hud_options(invalid)


def test_rewrites_only_the_config_marker_and_preserves_stock_resources(tmp_path):
    from observer_assist.native_hud_config import rewrite_native_hud_pack

    source = tmp_path / 'base.vpk'
    output = tmp_path / 'variants' / 'custom-native.vpk'
    other = 'panorama/layout/base_hud.vxml_c'
    scripts = {b'RERL': b'references', b'DATA': b'const nativeHudOptions = null;\n// surrounding code'}
    write_vpk(source, {ADDON_SCRIPT: write_resource(8, scripts), other: b'unchanged'})
    digest = source.read_bytes()

    assert rewrite_native_hud_pack(source, output, None) == source
    assert not output.exists()
    options = {'minimapBackground': False, 'elements': {'topBar': False},
               'minimapTeamColors': {'left': '#EFAF41', 'right': '#2470ce'}}
    assert rewrite_native_hud_pack(source, output, options) == output
    files = read_vpk(output, {ADDON_SCRIPT, other})
    assert files[other] == b'unchanged'
    kind, rewritten = read_resource(files[ADDON_SCRIPT])
    assert kind == 8
    assert rewritten == {**scripts, b'DATA': b'const nativeHudOptions = {"elements":{"topBar":false},'
                                             b'"minimapBackground":false,"minimapTeamColors":'
                                             b'{"left":"#efaf41","right":"#2470ce"}};\n// surrounding code'}
    assert source.read_bytes() == digest

    outdated = tmp_path / 'outdated.vpk'
    write_vpk(outdated, {ADDON_SCRIPT: write_resource(8, {b'DATA': b'no configuration support'}), other: b'unaudited'})
    saved = output.read_bytes()
    with pytest.raises(ValueError, match='настрой'):
        rewrite_native_hud_pack(outdated, output, options)
    assert output.read_bytes() == saved


def test_stock_frame_in_previous_pack_keeps_pov_script(tmp_path):
    from observer_assist.build_panorama_health import compose_sampler
    from observer_assist.native_hud_config import rewrite_native_hud_pack

    script = compose_sampler(False, 'off')
    old = script.replace(b' &&\n            nativeHudOptions?.customMinimapBackdrop !== false', b'')
    assert old != script
    source = tmp_path / 'old.vpk'
    target = tmp_path / 'configured.vpk'
    write_vpk(source, {ADDON_SCRIPT: write_resource(8, {b'DATA': old})})
    rewrite_native_hud_pack(source, target, {'customMinimapBackdrop': False})
    _, blocks = read_resource(read_vpk(target, {ADDON_SCRIPT})[ADDON_SCRIPT])
    assert b'const backdropEnabled = false;' in blocks[b'DATA']
    assert b'[DOA-POV-ROSTER-PART]' in blocks[b'DATA']


@pytest.mark.parametrize('numbers', [True, False])
@pytest.mark.parametrize('sight', [True, False])
def test_native_damage_and_crosshair_are_independent(tmp_path, monkeypatch, numbers, sight):
    from observer_assist import panorama_mount
    from observer_assist.build_panorama_health import STOCK_LAYOUT, compose_sampler
    from observer_assist.native_hud_config import DAMAGE_NUMBER_EFFECT, EMPTY_PARTICLE
    from observer_assist.panorama_external import build_session_pack

    monkeypatch.setattr(panorama_mount, '_configured_directory', lambda: tmp_path / 'cache')
    stock = tmp_path / 'pak01_dir.vpk'
    blank = write_resource(3, {b'DATA': b'empty particle'})
    write_vpk(stock, {EMPTY_PARTICLE: blank, 'other/stock.vpcf_c': b'unrelated'})
    source = tmp_path / 'base.vpk'
    files = {ADDON_SCRIPT: write_resource(8, {b'DATA': compose_sampler(False, 'off')}),
             STOCK_LAYOUT: write_resource(1, {b'DATA': b'layout'})}
    write_vpk(source, files)
    stock_bytes = stock.read_bytes()
    options = {'elements': {'showCrosshair': sight, 'showNativeDamageNumbers': numbers}}
    selected = panorama_mount._configure_pack(source, options, stock)
    for path in (selected, build_session_pack(selected, tmp_path / 'external')):
        result = read_vpk(path, None)
        assert result.get(DAMAGE_NUMBER_EFFECT) == (None if numbers else blank)
        assert EMPTY_PARTICLE not in result and 'other/stock.vpcf_c' not in result
        script = read_resource(result[ADDON_SCRIPT])[1][b'DATA']
        assert (b"['dot_bits', 'gun_crosshair']" in script) == (not sight)
    assert read_vpk(source, None) == files
    assert stock.read_bytes() == stock_bytes
    assert panorama_mount._configure_pack(source, None, stock) == source


def test_native_damage_requires_valid_stock_effect_only_when_hidden(tmp_path, monkeypatch):
    from observer_assist import panorama_mount
    from observer_assist.native_hud_config import EMPTY_PARTICLE

    monkeypatch.setattr(panorama_mount, '_configured_directory', lambda: tmp_path / 'cache')
    source = tmp_path / 'base.vpk'
    write_vpk(source, {ADDON_SCRIPT: write_resource(8, {b'DATA': b'const nativeHudOptions = null;'})})
    stock = tmp_path / 'pak01_dir.vpk'
    write_vpk(stock, {EMPTY_PARTICLE: b'broken'})
    with pytest.raises(ValueError, match='Цифры урона в игре'):
        panorama_mount._configure_pack(source, {'elements': {'showNativeDamageNumbers': False}}, stock)
    assert not (tmp_path / 'cache').exists()
    assert panorama_mount._configure_pack(source, {'elements': {'showNativeDamageNumbers': True}}, stock).is_file()


def test_old_windows_template_reads_dialog_names_in_both_card_readers():
    from observer_assist.build_panorama_health import with_hero_reader
    source = b"""function doaSpectatorCards(team) {}
// Independent read-only spectator roster.
function oldPov(card) { const name=playerName(card); }
function playerRows(row) { const name = labelText(firstLabel(row, 'PlayerName')); }
"""
    upgraded = with_hero_reader(source)
    assert b'const name=doaPlayerName(card);' in upgraded
    assert b'const name = doaPlayerName(row);' in upgraded
    assert upgraded.count(b'function doaPlayerName(')==1


def test_windows_template_restores_both_native_objective_paths_only_when_disabled(tmp_path):
    from observer_assist.native_hud_config import rewrite_native_hud_pack

    script = b'''const nativeHudOptions = null;
const nativeHealth = [friendly,enemy];
const desired = new Set(hide);
if (wantsMinimapOnly) for (const panel of nativeHealth) desired.add(panel);
'''
    source = tmp_path / 'old.vpk'
    write_vpk(source, {ADDON_SCRIPT:write_resource(1,{b'DATA':script})})
    for stock in (True, False):
        out = rewrite_native_hud_pack(source,tmp_path/'configured.vpk',{'elements':{'objectiveHealth':stock}})
        code = read_resource(read_vpk(out,None)[ADDON_SCRIPT])[1][b'DATA']
        assert (b'show.push(panel)' in code) is stock
        assert (b'desired.add(panel)' in code) is not stock


def test_ingame_key_allowlist_and_persistent_postgame_reader(tmp_path, monkeypatch):
    from observer_assist import panorama_mount
    from observer_assist.build_panorama_health import MATCH_SCRIPT, compose_sampler, with_postgame_reader
    from observer_assist.native_hud_config import normalize_native_hud_options
    from tools.build_standalone_stats_mod import build
    for invalid in ['0', 'key_0', 'key_pad_10', 'key_f13', 'key_pad_0;echo', True, {}]:
        with pytest.raises(ValueError):
            normalize_native_hud_options({'ingameHudKey':invalid})
    for key in ('key_pad_0','key_pad_9','key_f12'):
        assert normalize_native_hud_options({'ingameHudKey':key})['ingameHudKey'] == key

    monkeypatch.setattr(panorama_mount, '_configured_directory', lambda: tmp_path / 'cache')
    source = tmp_path / 'stock.vpk'
    write_vpk(source, {ADDON_SCRIPT: write_resource(8, {b'DATA':compose_sampler(True, 'overlay')}),
                       MATCH_SCRIPT: write_resource(8, {b'DATA': b'// legacy overlay'})})
    full = panorama_mount._configure_pack(source, {'ingameHudKey':'key_pad_0'}, None)
    unbound = panorama_mount._configure_pack(source, None, None)
    data = tmp_path / 'data.vpk'
    build(data)
    for path in (full, unbound, data):
        files = read_vpk(path, None)
        host = read_resource(files[MATCH_SCRIPT])[1][b'DATA']
        assert host.count(b'[DOA-POSTGAME-MVP]') == 1
        assert with_postgame_reader(host) == host
        main = read_resource(files[ADDON_SCRIPT])[1][b'DATA']
        assert (b'"ingameHudKey":"key_pad_0"' in main) == (path == full)
        if path == data:
            assert b'RegisterKeyBind' not in main and b'RegisterKeyBind' not in host
