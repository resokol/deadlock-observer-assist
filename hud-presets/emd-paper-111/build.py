"""Build the EMD.ONE Paper 1.1.17 HUD from Paper 1.1.0 as a separate import."""
from argparse import ArgumentParser
import json
from pathlib import Path
from runpy import run_path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

from observer_assist.hud_web_language import localize
from observer_assist.hud_parts import OPTIONAL_SWITCHES


ROOT = Path(__file__).resolve().parent
NAME = 'EMD.ONE · Paper 1.1.17'
PACKAGE_ID = 'battle-report-stock-8703'


def replace_once(text, old, new):
    if text.count(old) != 1:
        raise ValueError(f'The EMD.ONE base changed around {old!r}')
    return text.replace(old, new)


def english(data, kind):
    return localize(data.encode(), kind, 'en').decode()


def panel_data(data):
    panel = json.loads(data)
    panel['paperSwitches'] = [key for key in OPTIONAL_SWITCHES if key not in ('showBuffs', 'showUrn')]
    # Reuse the slot of the obsolete, ignored damage meter. One bit per side
    # keeps the ZIP readable by managers with a 64-field panel schema.
    panel['fields'] = [f for f in panel['fields'] if f['key'] not in ('showDamageMeters', 'showProtection')]
    panel['fields'].append(dict(key='teamLogoInversion', group='Логотипы команд',
                                label='Инверсия лого (0 — нет, 1 — слева, 2 — справа, 3 — оба)',
                                type='number', min=0, max=3, default=0))
    defaults = {'leftName': 'TEAM 1', 'rightName': 'TEAM 2'}
    for field in panel['fields']:
        key = field['key']
        if key in defaults:
            field['default'] = defaults[key]
        elif key == 'showPaperMinimap':
            field['label'] = 'Миникарта в окне захвата'
    panel['fields'].append(dict(key='showTeamLogos', label='Логотипы команд', group='Верхняя панель',
                                type='toggle', default=True))
    return json.dumps(panel, ensure_ascii=False, indent=2)


def html_data(data):
    html = english(data, 'text/html').replace('lang="en" data-custom-entry', 'lang="ru" data-custom-entry')
    # The host injects its own language watcher. The broadcast surface has
    # English copy in both of the manager's interface languages.
    html = html.replace('<script defer src="/hud-language-watch.js"></script>', '')
    html = replace_once(html, '<body>', '<body lang="en">')
    html = html.replace('EMD.ONE · Бумажная сводка', NAME)
    for side in ('left', 'right'):
        badge = f'<i class="team-rejuvenator" id="{side}-rejuvenator" hidden></i>'
        html = replace_once(html, badge, '')
        html = replace_once(html, '<div class="match-seal">', '<div class="match-seal">' + badge)
    html = replace_once(html, '<div><dt>Total souls</dt><dd id="total-souls-value">—</dd></div>',
                        '<div><dt>Available</dt><dd id="available-souls">—</dd></div>')
    # Shield amounts, carried-urn timer and buffs stay with the native renderer.
    start = html.index('<div id="health-effects"')
    html = html[:start] + html[html.index('<div id="health" hidden>', start):]
    html = replace_once(html, '<div class="utility-dock"></div>',
                        '<div class="utility-dock"></div><div id="ammo" hidden>AMMO <b id="ammo-value"></b></div>')
    return replace_once(html, '<link rel="stylesheet" href="paper.css">',
                        '<link rel="stylesheet" href="paper.css">\n'
                        '<link rel="stylesheet" href="print.css">')


def overlay_data(data):
    data = replace_once(data, "from '/hud-match-extras.js'", "from './match-extras-en.js'")
    data = replace_once(
        data, """    node('health-value').textContent = exact ? quantity.format(health.value) + ' / ' + quantity.format(max) + ' HP' :
        quantity.format(health.value) + ' % HP';""",
        """    const value = node('health-value');
    const current = quantity.format(health.value);
    const scale = exact ? ' / ' + quantity.format(max) + ' HP' : '% HP';
    if (value.textContent !== current + scale) {
        value.replaceChildren(element('strong', 'hp-current', current), element('span', 'hp-scale', scale));
    }""",
    )
    data = replace_once(data, "    const locked = unlocked === false || level === 0;", """    const locked = unlocked === false || level === 0;
    if (locked || !(unlocked === true || level > 0 || ready === true || cooldown > 0)) return null;""")
    data = replace_once(data, "const indicator = element('span', 'roster-ultimate', remaining ? String(remaining) : '');",
                        """const indicator = element('span', 'roster-ultimate', available ? '' :
        remaining ? remaining + 's' : '–');
    if (!available && !remaining && Number.isFinite(ultimate.sweepDegrees)) {
        indicator.classList.add('ultimate-sweep');
        indicator.style.setProperty('--sweep', ultimate.sweepDegrees + 'deg');
        indicator.textContent = '';
    }""")
    data = replace_once(data, "showHistory && history.length > 0", "showHistory")
    data = replace_once(data, "    renderPurchaseHistory(history, catalog, showHistory,", """    const queue = selected.quickBuy;
    const queuedId = itemId(queue, catalog, battleAssets?.itemAliases);
    const queued = queue && (queuedId || queue.name) &&
        ![...history,...bag].some(slot => slot && !slot.empty && (
            (queuedId && String(itemId(slot,catalog,battleAssets?.itemAliases)) === String(queuedId)) ||
            (queue.name && localizedKey(slot.name) === localizedKey(queue.name))));
    const recent = queued ? [{...queue,itemId:queuedId,queued:true},...history] : history;
    renderPurchaseHistory(recent.slice(0,3), catalog, showHistory,""")
    data = replace_once(data, "        row.title = time + ' · ' + caption;", """        row.classList.toggle('quick-buy',Boolean(item.queued));
        row.title = item.queued ? caption : time + ' · ' + caption;""")
    data = replace_once(data, "element('time', '', time), element('span', 'purchase-item-name', caption)",
                        "element('time', '', item.queued ? '' : time), element('span', 'purchase-item-name', caption)")
    data = replace_once(data, "            row.classList.add('kill-event');", """            row.classList.add('kill-event');
            if (event.firstBlood === true) {
                row.classList.add('first-blood');
                row.append(element('strong','first-blood-label','First Blood'));
                row.setAttribute('aria-label','First Blood · ' + row.title);
            }""")
    data = replace_once(data, "    const list = node('purchase-history-list');", """    const list = node('purchase-history-list');
    list.toggleAttribute('data-empty', !items.length);""")
    data = replace_once(data, "            row.append(names);", """            row.append(names);
            if (event.kind === 'urnPickup' || event.kind === 'urnDelivery') {
                const awards = names.querySelector('.event-awards');
                if (awards) row.append(awards);
            }""")
    for side in ('left','right'):
        data = replace_once(data, f"catalog, settings.{side}Logo);",
                            f"catalog, settings.showTeamLogos === false ? null : settings.{side}Logo);")
    # nameSpace already excludes the nameplate padding reserved for the logo.
    data = replace_once(data, '    let height = Infinity;', "    let height = kind === 'team' ? 44 : Infinity;")
    # The narrower team banner wraps at spaces before breaking words.
    data = replace_once(data, "        let count = 1, current = '';", r"""        if (kind === 'team' && /\s/.test(text)) {
            const words = text.trim().split(/\s+/);
            for (let i=1; i<words.length; i++) {
                if (measure(words.slice(0,i).join(' ')) <= width &&
                    measure(words.slice(i).join(' ')) <= width) return 2;
            }
            return Infinity;
        }
        let count = 1, current = '';""")
    data = "import { fitPaperNames } from './roster-names.js';\n" + data
    data = replace_once(data, "for (const name of document.querySelectorAll('.roster .name')) fitPlayerName(name, 'roster');",
                        "fitPaperNames();")
    data = replace_once(data, "import { renderPlayerEffects } from '/hud-player-effects.js';", '')
    data = replace_once(data, '        renderPlayerEffects(state);', '')
    # Keep the feed glyph, not a second carrier icon on either portrait.
    start = data.index('function paintUrnCarrier(')
    data = data[:start] + data[data.index('function rosterHealth(', start):]
    data = replace_once(data, '    paintUrnCarrier(frame, player.carryingUrn, catalog);', '')
    data = replace_once(data, "        paintUrnCarrier(frame, !node('health-effects') && player.carryingUrn, catalog);", '')
    data = english(data, 'application/javascript')
    return replace_once(data, "event.kind==='urnDelivery' && !event.actor && !event.teamName ? label+' · '+'Carrier unknown' : label", "label")


def paper_data(data):
    data = replace_once(data, 'insecureSouls:318,', 'insecureSouls:318, spendableSouls:1234,')
    data = "import { installMatchSurface, paintMatchSurface, installArcReadout } from './surface.js';\n" + data
    data = replace_once(data, "    get('insecure-value').closest('dd').previousElementSibling.textContent = 'Незащ. души';",
                        "    get('insecure-value').closest('dd').previousElementSibling.textContent = 'Unsecured';")
    data = replace_once(data, """    get('left-worth').after(lead);
}""", """    get('left-worth').after(lead);
    installMatchSurface(hud, map);
}""")
    data = replace_once(data, "cooldown: [12, 0, 23, 21][index], level: 1,", "cooldown: [12, 0, 23, 21][index], level: [3, 2, 1, 0][index],")
    data = replace_once(data, 'nativeInvestment: {weapon:7200, vitality:4800, spirit:5700}',
                        'nativeInvestment: {weapon:10000, vitality:4800, spirit:10000}')
    data = replace_once(data, "['empty dreams', 'Ivy'", "['magnificent deadlock', 'Ivy'")
    data = replace_once(data, '    const sample = state.telemetry.selected;', '''    const sample = state.telemetry.selected;
    teams[0].kills = 13;
    teams[1].kills = 3;
    teams[1].players[1].ultimate = {unlocked:false};
    teams[0].players[3].ultimate.cooldown = 28;''')
    data = replace_once(data, 'function drawHealth(health) {', 'let syncArcReadout;\nfunction drawHealth(health) {')
    data = replace_once(data, '    trace(398, left, right);', """    const radius = 398;
    syncArcReadout ??= installArcReadout(arc, centerX, centerY, radius, left, right);
    syncArcReadout();
    trace(radius, left, right);""")
    data = replace_once(data, "    context.lineWidth = 1.4;", '''
    if (get('hud').hasAttribute('data-ticks') && maximum > 0) {
        const step = maximum <= 2000 ? 100 : maximum <= 5000 ? 250 : 500;
        context.lineWidth = 1.5;
        context.strokeStyle = '#0a252592';
        for (let n = 1; n * step < maximum && n < 60; n++) {
            const a = left + (right-left)*n*step/maximum;
            context.beginPath();
            for (const r of [382, n%5 ? 390 : 395])
                context.lineTo(centerX+Math.cos(a)*r,centerY+Math.sin(a)*r);
            context.stroke();
        }
    }
    context.lineWidth = 1.4;''')
    data = replace_once(data, "context.strokeStyle = progress <= .25 ? '#ea6572' : '#9fe5ca';",
                         "context.strokeStyle = health?.lowHp || progress <= .25 ? '#e45e66' : get('hud').hasAttribute('data-gradient') && progress <= .5 ? '#e9b05e' : '#56be98';")

    data = replace_once(data, 'export function paintPaperTheme(state) {\n',
                        'export function paintPaperTheme(state) {\n    paintMatchSurface(state);\n')
    data, marker, _ = data.partition('    map.hidden = state.settings?.showPaperMinimap')
    if not marker:
        raise ValueError('The EMD.ONE minimap hook changed')
    data += '}\n'
    data = replace_once(data, 'const canvasHeight = 110;', 'const canvasHeight = 124;')

    return english(data, 'application/javascript')


def build(destination):
    with TemporaryDirectory() as temporary:
        package = Path(temporary) / 'emd-paper.zip'
        run_path(str(ROOT.parent / 'emd-paper' / 'build.py'))['build'](package)
        with ZipFile(package) as source, ZipFile(destination, 'w', compression=ZIP_DEFLATED) as out:
            for name in source.namelist():
                if name == 'map-preview.png':
                    continue
                data = source.read(name)
                if name.endswith('.js'):
                    data = data.replace(b'\r\n', b'\n')
                if name == 'hud.json':
                    manifest = json.loads(data)
                    manifest.update(id=PACKAGE_ID, name=NAME, version='1.1.17')
                    data = json.dumps(manifest, ensure_ascii=False, indent=2).encode()
                elif name == 'panel.json':
                    data = panel_data(data).encode()
                elif name == 'index.html':
                    data = html_data(data.decode()).encode()
                elif name == 'overlay.js':
                    data = overlay_data(data.decode()).encode()
                elif name == 'paper.js':
                    data = paper_data(data.decode()).encode()
                elif name == 'battle-report.js':
                    script = replace_once(data.decode(), "'MatchBar', 'TeamNames',", "'MatchBar', 'TeamLogos', 'TeamNames',")
                    script = replace_once(script, "vitals.append(node('health-effects'), node('health'), node('stamina'));",
                                          "vitals.append(node('health'), node('stamina'));")
                    script = replace_once(script, "fillFacts(node('protection'), settings.showProtection",
                                          "fillFacts(node('protection'), settings.showStealth")
                    script = replace_once(script, "    node('total-souls-value').textContent = display(observedTotalSouls(state.telemetry, observed));", "")
                    script = english(script, 'application/javascript')
                    script = replace_once(script, 'function broadcastState(input) {', """function broadcastState(input) {
    const settings = input.settings ?? {};
    if (settings.leftName === 'Янтарные' || settings.rightName === 'Сапфировые') {
        input = {...input, settings:{...settings,
            leftName:settings.leftName === 'Янтарные' ? 'AMBER' : settings.leftName,
            rightName:settings.rightName === 'Сапфировые' ? 'SAPPHIRE' : settings.rightName}};
    }""")
                    data = script.encode()
                elif name == 'overlay.css':
                    css = replace_once(data.decode(), 'html[data-hide-protection] :is(#shield-status, #protection, #player-stealth),',
                                       '')
                    data = replace_once(css,
                        'html[data-hide-playercard] :is(#player-details, .vitals-dock),',
                        'html[data-hide-playercard] .player-line,').encode()
                elif name == 'paper.css':
                    # Keep the engraved tower ring above the stock theme even
                    # when the prediction preceding it is hidden.
                    data = replace_once(data.decode(), '.hud-outlook:not([hidden]) + .hud-structures',
                                        '.match-seal .hud-structures').encode()
                elif name == 'engraving.js':
                    # Preserve the three outer engraved outlines. Move the internal
                    # dividers away from the clock, scores and changing numbers.
                    # Remove the forecast band from the lower contour only. The
                    # clock, vertical separators and top shoulders keep their scale.
                    s = replace_once(data.decode(), 'function matchFrame() {',
                                     'function matchFrame(compact = false) {')
                    s = replace_once(s, 'const width = 356, height = 121;',
                                     'const width = 356, height = compact ? 87 : 121;')
                    s = replace_once(s, '[6,99],[1,99]];',
                                     '[6,99],[1,99]].map(([x,y]) => [x, compact && y >= 99 ? y - 34 : y]);')
                    s = replace_once(s, 'seal: matchFrame(),',
                                     "seal: matchFrame(),\n        'seal-compact': matchFrame(true),")
                    start = s.index('        polygon(context, [[124,69]')
                    end = s.index('        polygon(context, [[10,70]', start)
                    s = s[:start] + """        for (const x of [115,241])
            polygon(context, [[x,29],[x,62]], {stroke:'#84785f',close:false});
        if (compact) return;
""" + s[end:]
                    data = s.encode()
                out.writestr(name, data)
            for name in ('print.css', 'surface.js', 'roster-names.js', 'ultimate-eye.svg'):
                out.write(ROOT / name, name)
            extras = (ROOT.parents[1] / 'observer_assist' / 'hud_web' / 'match-extras.js').read_text(encoding='utf-8')
            extras = replace_once(extras, "const english = () => /^en(?:-|$)/i.test(document.documentElement.lang);",
                                  'const english = () => true;')
            extras = replace_once(extras, "const notices = node('scoreboard')?.querySelector('.match-notices') || node('scoreboard');",
                                  "const notices = seal.querySelector('.paper-objectives') || seal;")
            extras = replace_once(extras, "    seal.append(objectiveMeter);", "    notices.prepend(objectiveMeter);")
            extras = extras[:extras.index('    const meterBottom=')] + extras[extras.index('    const text = [...displayed.keys()]'):]
            # The stock fallback is a share of the build cost. Only the native meter
            # measures progress toward a complete ring.
            extras = replace_once(extras, "        const fill = element('i');\n", '')
            extras = replace_once(extras, """        fill.style.height = (percent ?? (partial ? Math.round(100 * minimum / lowerTotal) : 0)) + '%';
        track.append(fill);""", """        const progress = native[index];
        if (progress === 10000) cell.setAttribute('data-complete', '');
        if (progress !== null) track.style.setProperty('--progress', progress / 100 + '%');""")
            extras = extras.replace("Math.round(percent)+'%'", "percent+'%'")
            extras = replace_once(extras, """: (english() ? 'Rift opened' : 'Рифт открыт')).join(' · ');""",
                                  r""": (english() ? 'Rift opened' : 'Рифт открыт')).join('\n');""")
            out.writestr('match-extras-en.js', extras.encode())


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('destination', type=Path)
    build(parser.parse_args().destination)
