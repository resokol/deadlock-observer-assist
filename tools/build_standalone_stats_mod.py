"""Build the Mod Manager VPK using the two stock layout hooks verified in r4."""
from argparse import ArgumentParser
from pathlib import Path
from tempfile import TemporaryDirectory

from observer_assist.build_panorama_health import (ADDON_SCRIPT, MATCH_SCRIPT, OVERLAY_LAYOUT, _layout_resource,
                                                  with_postgame_reader,
                                                  read_resource, read_vpk, write_resource, write_vpk)

ROOT = Path(__file__).resolve().parents[1]
LAYOUTS = ROOT / 'release/windows/standalone-stats-layout.vpk'
MODULES = ROOT / 'observer_assist/panorama'


def build(destination):
    files = read_vpk(LAYOUTS, None)
    if set(files) != {ADDON_SCRIPT, MATCH_SCRIPT, 'panorama/layout/base_hud.vxml_c',
                      'panorama/layout/citadel_hud_and_db_overlay.vxml_c'}:
        raise ValueError('Unexpected Mod Manager layout template')
    # The full HUD hides the debug label. The data-only package must leave
    # every native panel, including this label and the minimap, as shipped.
    original = files[OVERLAY_LAYOUT]
    xml = read_resource(original)[1][b'DATA'][6:]
    hidden = b'<Label id="ClientServerDebugStats" style="opacity: 0;"'
    if xml.count(hidden) != 1:
        raise ValueError('Unexpected match identity layout')
    files[OVERLAY_LAYOUT] = _layout_resource(original, xml.replace(hidden, b'<Label id="ClientServerDebugStats"'))
    kind, blocks = read_resource(files[MATCH_SCRIPT])
    blocks[b'DATA'] = with_postgame_reader(blocks[b'DATA'])
    files[MATCH_SCRIPT] = write_resource(kind, blocks)
    kind, blocks = read_resource(files[ADDON_SCRIPT])
    source = (MODULES / 'pov_roster.js').read_text(encoding='utf-8')
    mode = 'const useHudMatchId = false;'
    if source.count(mode) != 1:
        raise ValueError('Standalone roster entry point changed')
    source = source.replace(mode, 'const useHudMatchId = true;')
    sampler = (MODULES / 'health_sampler.js').read_text(encoding='utf-8')
    graph = sampler[sampler.index('    function nativeInvestment('):sampler.index('    function playerRows(')]
    graph = graph.replace('validPanel(', 'valid(')
    # Share terminal identity checks and selected quick-buy with managed HUD.
    readers = sampler[sampler.index('    function terminalPlayers('):sampler.index('    function selectedResources(')]
    graph += readers.replace('terminalPlayers(top, identity)', 'terminalPlayers(top, identity, matchIdentity)').replace('visibleMap(', 'visible(')
    source = source.replace('    let previousFocus = null;', graph + '    let previousFocus = null;')
    script = '\n'.join([(MODULES / name).read_text(encoding='utf-8')
                        for name in ('spectator_slots.js', 'hero_state.js', 'roster_loadout.js')] + [source])
    loader = (MODULES / 'external_loader.js').read_text(encoding='utf-8')
    script = loader + '\nif (!doaLoadExternalSession()) {\n' + script + '\n}\n'
    files[ADDON_SCRIPT] = write_resource(kind, {**blocks, b'DATA':script.encode('utf-8')})
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=destination.parent) as temp:
        stage = Path(temp) / destination.name
        write_vpk(stage, files)
        if read_vpk(stage, None) != files:
            raise ValueError('Standalone statistics package failed readback')
        stage.replace(destination)


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('destination', type=Path)
    build(parser.parse_args().destination)
