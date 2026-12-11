"""Build the EMD.ONE paper HUD from the maintained Battle Report package."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from runpy import run_path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile


ROOT = Path(__file__).resolve().parent
PACKAGE_ID = 'battle-report-stock-8701'


def build(destination: Path) -> None:
    with TemporaryDirectory() as temporary:
        base = Path(temporary) / 'battle-report.zip'
        run_path(str(ROOT.parent / 'pack.py'))['pack']('battle-report', base)
        with ZipFile(base) as source, ZipFile(destination, 'w', compression=ZIP_DEFLATED) as out:
            for name in source.namelist():
                value = source.read(name)
                if name == 'hud.json':
                    manifest = json.loads(value)
                    manifest.update(id=PACKAGE_ID, name='EMD.ONE · Бумажная сводка', version='1.0.0')
                    value = json.dumps(manifest, ensure_ascii=False, indent=2).encode()
                if name == 'panel.json':
                    panel = json.loads(value)
                    defaults = {'leftName': 'Команда 1', 'rightName': 'Команда 2',
                                'leftColor': '#ffac35', 'rightColor': '#a887f6'}
                    for field in panel['fields']:
                        if field['key'] in defaults:
                            field['default'] = defaults[field['key']]
                    panel['fields'].append({'key': 'tournamentCaption', 'label': 'Подпись турнира',
                                             'group': 'Оформление', 'type': 'text', 'default': ''})
                    panel['fields'].append({'key': 'showPaperMinimap', 'label': 'Декоративная рамка миникарты',
                                             'group': 'Миникарта', 'type': 'toggle', 'default': True})
                    value = json.dumps(panel, ensure_ascii=False, indent=2).encode()
                if name == 'index.html':
                    html = value.decode().replace('Боевая сводка</title>', 'EMD.ONE · Бумажная сводка</title>')
                    html = html.replace('<script defer src="/hud-client.js"></script>',
                                        '<link rel="stylesheet" href="paper.css">\n'
                                        '<script defer src="/hud-client.js"></script>')
                    value = html.encode()
                if name == 'battle-report.js':
                    script = value.decode()
                    # Reuse the stock HTML, assets, controls, and renderer. The
                    # theme paints only elements in the complete HUD variants.
                    script = "import { installPaperTheme, paintPaperTheme, paperPreview } from './paper.js';\n" + script
                    script = script.replace("if (variant === 'center-vitals') {",
                                            "if (!variant || variant === 'center-vitals') {")
                    marker = '    startBroadcast({ transform: broadcastState, afterRender: updateBroadcast, fixedLayout: true });'
                    if script.count(marker) != 1:
                        raise ValueError('Battle Report entry point changed. Review the preset integration.')
                    script = script.replace(marker, """    installPaperTheme(variant);
    startBroadcast({
        transform: state => paperPreview(broadcastState(state)),
        afterRender: (state, catalog) => {
            updateBroadcast(state, catalog);
            paintPaperTheme(state);
        },
        fixedLayout: true,
    });""")
                    value = script.encode()
                out.writestr(name, value)
            for name in ('paper.css', 'paper.js', 'parchment.png', 'newsprint.png'):
                out.write(ROOT / name, name)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('destination', type=Path)
    build(parser.parse_args().destination)
