import json
import sys
from time import monotonic

import pytest
from PySide6.QtCore import QUrl
from PySide6.QtTest import QTest
from PySide6.QtWebChannel import QWebChannel
from PySide6.QtWebEngineCore import QWebEnginePage
from PySide6.QtWidgets import QApplication

from observer_assist.hud_editor import StudioPage
from observer_assist.hud_packages import HudPackages
from observer_assist.panorama_hud_mode import PanoramaTelemetryServer


def wait_for(read, message):
    deadline = monotonic() + 5
    while monotonic() < deadline:
        value = read()
        if value:
            return value
        QTest.qWait(15)
    pytest.fail(message)


def evaluate(frame, script):
    result = []
    frame.runJavaScript(script, 0, result.append)
    return wait_for(lambda: result, 'WebEngine did not return a JavaScript result')[0]


@pytest.mark.skipif(not hasattr(QWebEnginePage, 'mainFrame'), reason='Requires Qt WebEngine frame inspection')
def test_code_layer_updates_in_an_opaque_frame_without_network_or_webchannel(monkeypatch, tmp_path):
    monkeypatch.setenv('QT_QPA_PLATFORM', 'offscreen')
    if sys.platform.startswith('linux'):
        # Some test containers disallow Chromium's process sandbox. The iframe sandbox remains active.
        monkeypatch.setenv('QTWEBENGINE_DISABLE_SANDBOX', '1')
    app = QApplication.instance() or QApplication([])
    server = PanoramaTelemetryServer(port=0, packages=HudPackages(tmp_path), game_icons=tmp_path)
    requests = []
    route = server._route

    def record(address):
        requests.append(address.path)
        return route(address)

    monkeypatch.setattr(server, '_route', record)
    url = QUrl(server.url + '/hud-editor/')
    page = StudioPage(url, None)
    channel = QWebChannel(page)
    page.setWebChannel(channel)
    try:
        page.setUrl(url)
        main = page.mainFrame()
        wait_for(lambda: evaluate(main, "document.readyState === 'complete' && !!document.querySelector('#board')"),
                 'Studio page did not load')
        evaluate(main, '''void import(location.origin + '/hud-editor/render.js').then(({ render }) => {
            const block = document.createElement('div');
            document.querySelector('#board').append(block);
            window.reports = [];
            const report = detail => reports.push(detail);
            window.drawCode = (layer, data, inspect = false, editing = true) =>
                render(block, layer, data, editing, inspect ? report : undefined);
            const status = ['health', 'player', 'roster', 'names', 'panorama', 'midboss'].map(type => {
                const element = document.createElement('div');
                element.id = 'test-' + type;
                document.querySelector('#board').append(element);
                return { element, type };
            });
            window.drawMatchState = data => {
                for (const { element, type } of status) {
                    const layer = { type, panoramaPath: 'selected.displayName' };
                    render(element, layer, data, type !== 'midboss');
                }
            };
        })''')
        wait_for(lambda: evaluate(main, 'typeof drawCode') == 'function', 'HUD renderer did not load')
        assert evaluate(main, 'typeof globalThis.qt?.webChannelTransport') == 'object'
        assert evaluate(main, '''!!document.querySelector('#code-variable [value="selected.displayName"]')''') is True

        layer = {
            'type': 'code',
            'html': '''<b id="clock">{{gameClock}}</b><b id="score">{{teams.0.kills}}</b>
                <span id="player" title="{{selected.player}}">{{selected.player}}</span>
                <span id="display-name">{{selected.displayName}}</span>
                <span id="team-name">{{teams.0.players.0.displayName}}</span>
                <progress id="hp" max="{{selected.maxHp}}" value="{{selected.hp}}"
                    style="width:{{selected.hpPercent}}%"></progress>
                <b id="status-test">{{selected.lowHp}} | {{selected.killStreak}} | {{selected.killingSpree}}</b>
                <b id="missing">{{teams.0.players.0._accountId}}</b>
                <script>parent.Compromised = true; fetch('/probe/script');</script>
                <meta http-equiv="refresh" content="0;url=/probe/meta"><iframe src="/probe/frame"></iframe>
                <img src="/probe/image" onerror="fetch('/probe/error')">''',
            'css': "@import url('/probe/import'); body { background-image:url('/probe/css'); }"
                   '#clock { color:rgb(1, 2, 3); }',
        }
        telemetry = {'gameClock': '15:51', 'teams': [{'kills': 0, 'players': [{'_accountId': 42, 'name': 'Roster One'}]}],
                     'selected': {'player': '<img src=x>', 'hp': 100, 'maxHp': 200}}

        def draw(inspect=False, editing=True):
            evaluate(main, f'drawCode({json.dumps(layer)}, {json.dumps(telemetry)}, {str(inspect).lower()}, {str(editing).lower()})')

        draw()
        frame = wait_for(lambda: next(iter(main.children()), None), 'Code layer did not create its sandbox')
        clock_text = "document.querySelector('#clock')?.textContent"
        wait_for(lambda: evaluate(frame, clock_text) == '15:51', 'Bindings did not render in the sandbox')
        details = evaluate(frame, '''JSON.stringify([
            document.querySelector('#score').textContent, document.querySelector('#player').textContent,
            document.querySelector('#player').title, document.querySelector('#hp').style.width,
            document.querySelector('#missing').textContent, getComputedStyle(document.querySelector('#clock')).color,
            typeof globalThis.qt?.webChannelTransport, document.querySelector('img').hasAttribute('src'),
            document.querySelector('img').hasAttribute('onerror'),
            document.querySelectorAll('body :is(script, meta, iframe)').length,
            (() => { try { return !parent.document; } catch { return true; } })(),
        ])''')
        assert json.loads(details) == [
            '0', '<img src=x>', '<img src=x>', '50%', '—', 'rgb(1, 2, 3)', 'undefined', False, False, 0, True,
        ]
        assert evaluate(frame, "document.querySelector('#display-name').textContent") == '<img src=x>'
        assert evaluate(frame, "document.querySelector('#team-name').textContent") == 'Roster One'
        telemetry['selected']['displayName'] = '<b>Эфирный ник</b>'
        telemetry['teams'][0]['players'][0]['displayName'] = 'Игрок команды'
        draw()
        wait_for(lambda: evaluate(frame, "document.querySelector('#display-name').textContent") == '<b>Эфирный ник</b>',
                 'Selected nickname did not update')
        assert evaluate(frame, "document.querySelector('#team-name').textContent") == 'Игрок команды'
        assert not evaluate(frame, "!!document.querySelector('#display-name b')")
        assert evaluate(frame, "document.querySelector('#player').textContent") == '<img src=x>'

        studio_state = {'teams': [{'players': [{'name': 'One', 'displayName': 'Один ник'},
                                               {'name': 'Two', 'displayName': 'Один ник'}]}],
                        'selected': {'player': 'Two', 'displayName': 'Один ник'}}
        evaluate(main, f'drawMatchState({json.dumps(studio_state)})')
        assert json.loads(evaluate(main, '''JSON.stringify([
            document.querySelector('#test-player strong').textContent,
            [...document.querySelectorAll('#test-roster strong')].map(node => node.textContent),
            [...document.querySelectorAll('#test-names .studio-line')].map(node => node.textContent),
            [...document.querySelectorAll('#test-roster .studio-member')].map(node => node.classList.contains('observed')),
            document.querySelector('#test-panorama .studio-line').textContent,
        ])''')) == ['Один ник', ['Один ник', 'Один ник'], ['Один ник', 'Один ник'], [False, True], 'Один ник']
        studio_state['selected'].pop('displayName')
        for player in studio_state['teams'][0]['players']:
            player.pop('displayName')
        evaluate(main, f'drawMatchState({json.dumps(studio_state)})')
        assert evaluate(main, "document.querySelector('#test-player strong').textContent") == 'Two'
        assert evaluate(main, "document.querySelector('#test-panorama .studio-line').textContent") == 'Two'
        evaluate(frame, "globalThis.oldClock = document.querySelector('#clock')")
        telemetry['gameClock'] = '15:52'
        draw()
        wait_for(lambda: evaluate(frame, clock_text) == '15:52', 'Live update did not reach the sandbox')
        assert evaluate(frame, "globalThis.oldClock === document.querySelector('#clock')") is True
        assert not any(path.startswith('/probe/') for path in requests)

        telemetry['selected'].update(hp=20, lowHp=True, killStreak=4, killingSpree=True)
        draw()
        wait_for(lambda: evaluate(frame, "document.querySelector('#status-test').textContent") == 'true | 4 | true',
                 'Live match flags did not become available in HTML bindings')
        evaluate(main, f'drawMatchState({json.dumps(telemetry)})')
        assert evaluate(main, "document.querySelector('#test-health .studio-health').hasAttribute('data-low-hp')") is True
        assert 'Серия 4' in evaluate(main, "document.querySelector('#test-player').textContent")
        telemetry['selected'].update(lowHp=False, killingSpree=False)
        evaluate(main, f'drawMatchState({json.dumps(telemetry)})')
        assert evaluate(main, "document.querySelector('#test-health .studio-health').hasAttribute('data-low-hp')") is False
        assert 'Серия' not in evaluate(main, "document.querySelector('#test-player').textContent")

        member = telemetry['teams'][0]['players'][0]
        marker = "document.querySelector('#test-roster .hud-rejuvenator')"
        member['rejuvenator'] = 'ready'
        evaluate(main, f'drawMatchState({json.dumps(telemetry)})')
        assert evaluate(main, f'{marker}?.dataset.rejuvenator') == 'ready'
        member['rejuvenator'] = 'spent'
        evaluate(main, f'drawMatchState({json.dumps(telemetry)})')
        assert evaluate(main, f'{marker}?.dataset.rejuvenator') == 'spent'
        del member['rejuvenator']
        evaluate(main, f'drawMatchState({json.dumps(telemetry)})')
        assert evaluate(main, f'{marker} === null') is True

        kill = "document.querySelector('#test-midboss [data-objective=kill]')"
        capture = "document.querySelector('#test-midboss [data-objective=capture]')"
        accent = f"getComputedStyle({capture}).getPropertyValue('--objective-accent').trim()"
        timestamp = int(evaluate(main, 'Date.now()'))
        event = {'id': 'same-kill', 'killedBy': 2, 'killedAt': timestamp - 5100,
                 'claimedBy': 2, 'claimedAt': timestamp - 5100, 'claimId': 'pickup-one'}
        evaluate(main, f'drawMatchState({json.dumps({"midBoss": event})})')
        assert evaluate(main, f'!{kill}.hidden && !{capture}.hidden') is True
        assert evaluate(main, accent) == '#f7c780'
        wait_for(lambda: evaluate(main, f'{kill}.hidden && {capture}.hidden'), 'First pickup did not expire')

        timestamp = int(evaluate(main, 'Date.now()'))
        event.update(killedAt=timestamp, claimedBy=3, claimedAt=timestamp, claimId='pickup-two')
        evaluate(main, f'drawMatchState({json.dumps({"midBoss": event})})')
        assert evaluate(main, f'{kill}.hidden && !{capture}.hidden') is True
        assert evaluate(main, accent) == '#96cfff'

        opening = '<b class="card" title="a > b">'
        layer['html'] = ('<!-- <b class=card> -->' + opening + 'One</b>' +
                         '<script>"<b class=card>"</script>\n' + opening + 'Two</b>')
        layer['css'] = '/* .card {} */ .card { color: white; }\n@media (min-width: 0px) {\n' \
                       '   b.card { border:0; }\n} @media (min-width: 9000px) { b.card { border:1px } }'
        draw(inspect=True)
        wait_for(lambda: evaluate(frame, "document.querySelectorAll('.card').length") == 2,
                 'Preview markup did not render')
        dispatch = "document.querySelectorAll('.card')[1].dispatchEvent("
        evaluate(frame, dispatch + "new PointerEvent('pointermove', {bubbles:true}))")
        report_script = "JSON.stringify(reports.at(-1))"
        hovered = json.loads(wait_for(lambda: evaluate(main, report_script), 'Hover did not report source'))
        assert hovered['kind'] == 'hover'
        assert hovered['html'] == {'start': layer['html'].rindex(opening), 'end': layer['html'].rindex(opening) + len(opening)}
        assert hovered['css'] == {'start': layer['css'].index('b.card'), 'end': layer['css'].index('b.card') + len('b.card'),
                                  'selector': 'b.card'}
        appended = '.card[title="a > b"]'
        layer['css'] += '\n' + appended + ' { color:red; }'
        draw(inspect=True)
        wait_for(lambda: evaluate(main, 'reports.at(-1) === null'), 'CSS edit did not invalidate the old hover')
        evaluate(frame, dispatch + "new PointerEvent('pointermove', {bubbles:true}))")
        refreshed = json.loads(wait_for(lambda: evaluate(main, "JSON.stringify(reports.at(-1) || undefined)"),
                                        'Hover did not report updated CSS'))
        assert refreshed['css']['selector'] == appended

        evaluate(frame, dispatch + "new MouseEvent('click', {bubbles:true}))")
        wait_for(lambda: evaluate(main, "reports.at(-1)?.kind === 'select'"), 'Click did not identify source')
        evaluate(frame, dispatch + "new KeyboardEvent('keydown', {key:'f', ctrlKey:true, bubbles:true}))")
        wait_for(lambda: evaluate(main, "reports.at(-1)?.kind === 'find'"), 'Find shortcut did not reach the editor')
        evaluate(frame, dispatch + "new PointerEvent('pointerout', {bubbles:true}))")
        wait_for(lambda: evaluate(main, 'reports.at(-1) === null'), 'Pointer leave did not clear selection')

        draw(inspect=True, editing=False)
        assert evaluate(main, "getComputedStyle(document.querySelector('.studio-code-frame')).pointerEvents") == 'none'
        evaluate(main, 'reports.length = 0')
        evaluate(frame, dispatch + "new PointerEvent('pointermove', {bubbles:true}))")
        QTest.qWait(80)
        assert evaluate(main, 'reports.length') == 0
    finally:
        page.deleteLater()
        QTest.qWait(15)
        server.close()


@pytest.mark.skipif(not hasattr(QWebEnginePage, 'mainFrame'), reason='Requires Qt WebEngine frame inspection')
def test_studio_renders_verified_resources_portraits_and_purchase_expiry(monkeypatch, tmp_path):
    monkeypatch.setenv('QT_QPA_PLATFORM', 'offscreen')
    if sys.platform.startswith('linux'):
        monkeypatch.setenv('QTWEBENGINE_DISABLE_SANDBOX', '1')
    app = QApplication.instance() or QApplication([])
    server = PanoramaTelemetryServer(port=0, packages=HudPackages(tmp_path), game_icons=tmp_path)
    url = QUrl(server.url + '/hud-editor/')
    page = StudioPage(url, None)
    try:
        page.setUrl(url)
        main = page.mainFrame()
        wait_for(lambda: evaluate(main, "document.readyState === 'complete' && !!document.querySelector('#board')"),
                 'Studio did not open')
        evaluate(main, '''void import(location.origin + '/hud-editor/render.js').then(({ render, position }) => {
            window.signalBlocks = {};
            window.drawSignal = (type, data, props = {}) => {
                const board = document.querySelector('#board');
                if (!signalBlocks[type]) {
                    const block = document.createElement('div');
                    block.className = 'studio-block';
                    block.id = 'signal-' + type;
                    board.append(block);
                    signalBlocks[type] = block;
                }
                const block = signalBlocks[type];
                const layer = { type, x: 0, y: 0, w: 500, h: 124, color: '#ffffff', background: '#222222',
                    fill: 90, size: 22, align: 'center', opacity: 100, ...props };
                position(block, layer);
                render(block, layer, data);
            };
        })''')
        wait_for(lambda: evaluate(main, 'typeof drawSignal') == 'function', 'HUD renderer did not load')
        evaluate(main, '''
            window.demoMatch = {
                selected: { player: 'A', invisible: true, stamina: 0, maxStamina: 4, ammo: 0, maxAmmo: 12,
                    insecureSouls: 0, abilitySlots: [{key: '1', name: 'Power', level: 0}],
                    itemSlots: [{key: 'X', name: 'Active'}, {name: 'Passive', category: 'passive'}] },
                teams: [{players: [{name: 'A', displayName: 'Очень-Длинный-Эфирный-Ник-Игрока', hpPercent: 0,
                    ultimate: { unlocked: true, ready: true }, respawn: '0:12', rejuvenator: 'ready'},
                    {name: 'B'}]}],
                rift: {secondsUntil: 27, location: 'Синяя линия'},
                series: {bestOf: 3, leftWins: 0, rightWins: 1},
            };
            drawSignal('roster', demoMatch, { nameOverflow: 'wrap', rosterShowHealth: true, rosterShowUltimate: true,
                rosterShowRespawn: true, rosterShowInvisible: true, rosterShowRejuvenator: false });
            drawSignal('player', demoMatch, { playerShowRespawn: true, playerShowInvisible: true });
            drawSignal('abilities', demoMatch, { abilitiesShowLevels: true });
            drawSignal('items', demoMatch, { itemsMode: 'passive' });
            for (const type of ['active-items', 'stamina', 'ammo', 'insecure-souls', 'rift-timer', 'series']) drawSignal(type, demoMatch);
        ''')
        output = evaluate(main, '''JSON.stringify([
            signalBlocks.roster.querySelector('.studio-fill').style.width,
            !!signalBlocks.roster.querySelector('.studio-ultimate[data-ready]'),
            signalBlocks.roster.querySelector('.studio-respawn').textContent,
            signalBlocks.roster.querySelectorAll('.studio-invisible').length,
            !signalBlocks.roster.querySelector('.hud-rejuvenator'),
            signalBlocks.roster.querySelector('.studio-nickname').title,
            getComputedStyle(signalBlocks.roster.querySelector('.studio-nickname')).whiteSpace,
            signalBlocks.player.querySelector('.studio-respawn').textContent,
            signalBlocks.player.querySelector('.studio-invisible').textContent,
            signalBlocks.abilities.querySelector('.studio-ability-level').textContent,
            [...signalBlocks['active-items'].querySelectorAll('.studio-slot:not(.empty-slot)')].map(x => x.title),
            [...signalBlocks.items.querySelectorAll('.studio-slot:not(.empty-slot)')].map(x => x.title),
            signalBlocks.stamina.textContent, signalBlocks.ammo.textContent, signalBlocks['insecure-souls'].textContent,
            signalBlocks['rift-timer'].textContent, signalBlocks.series.textContent,
        ])''')
        assert json.loads(output) == [
            '0%', True, '12', 1, True, 'Очень-Длинный-Эфирный-Ник-Игрока', 'normal', '12', 'Инвиз', '0',
            ['Active'], ['Passive'], '0 / 4', '0 / 12', '0', '0:27 · Синяя линия', 'BO3 · 0–1',
        ]
        evaluate(main, '''
            drawSignal('ammo', {selected: {ammoInfinite: true}});
            drawSignal('rift-timer', {rift: {phase: 'warning', secondsUntil: 12, estimated: true}});
            drawSignal('stamina', {selected: {maxStamina: 4}});
            demoMatch.selected.itemPurchase = {id: 'one', itemId: 123, name: '<b>Предмет</b>', at: Date.now() - 4200};
            drawSignal('purchase', demoMatch);
        ''')
        assert evaluate(main, "signalBlocks.ammo.textContent === '∞'") is True
        assert evaluate(main, "signalBlocks.stamina.hidden && signalBlocks['rift-timer'].textContent === '≈ 0:12'") is True
        evaluate(main, "drawSignal('rift-timer', {rift: {phase: 'spawned', secondsUntil: 0}})")
        assert evaluate(main, "signalBlocks['rift-timer'].hidden") is True
        assert evaluate(main, "signalBlocks.purchase.textContent === 'Куплен · <b>Предмет</b>'") is True
        assert evaluate(main, "!signalBlocks.purchase.querySelector('b')") is True
        wait_for(lambda: evaluate(main, 'signalBlocks.purchase.hidden'), 'The purchase did not expire without updates')
    finally:
        page.deleteLater()
        QTest.qWait(15)
        server.close()
