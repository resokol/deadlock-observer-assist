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
