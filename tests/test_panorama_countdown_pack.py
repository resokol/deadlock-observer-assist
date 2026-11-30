from pathlib import Path
from runpy import run_path

import pytest

from observer_assist.build_panorama_health import ADDON_SCRIPT, read_resource, read_vpk, write_resource, write_vpk


TOOL = run_path(str(Path(__file__).resolve().parents[1] / 'tools/refresh_panorama_countdown.py'))


def test_refresh_preserves_original_pack_and_variant_options(tmp_path):
    old = (b'const wantsMinimapOnly = true;\n'
           b'    function midBossCountdown() { return "old"; }\n'
           b'    function publishRoster() { midBossTimer: midBossCountdown(top, minimap, gameClock), }\n'
           b'const mode = "local";')
    source = tmp_path / 'old.vpk'
    output = tmp_path / 'new.vpk'
    sampler = tmp_path / 'sampler.js'
    sampler.write_bytes(b'    function midBossCountdown() { return "new"; }\n    function publishRoster() {}')
    write_vpk(source, {ADDON_SCRIPT: write_resource(0, {b'DATA': old}), 'panorama/other.txt': b'preserve'})
    original = source.read_bytes()
    TOOL['refresh_pack'](source, output, sampler)
    assert source.read_bytes() == original
    files = read_vpk(output, None)
    script = read_resource(files[ADDON_SCRIPT])[1][b'DATA']
    assert b'return "new"' in script and b'return "old"' not in script
    assert script.startswith(b'const wantsMinimapOnly = true;') and script.endswith(b'const mode = "local";')
    assert b'midBossRespawnAt:' in script
    assert files['panorama/other.txt'] == b'preserve'
    with pytest.raises(ValueError):
        TOOL['refresh_pack'](source, source, sampler)
    assert source.read_bytes() == original
