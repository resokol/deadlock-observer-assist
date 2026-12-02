import json
import os
from pathlib import Path
from runpy import run_path
from time import monotonic
from time import time

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('QTWEBENGINE_DISABLE_SANDBOX', '1')

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QUrl
from PySide6.QtTest import QTest
from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import QApplication

from observer_assist.hud_packages import HudPackages
from observer_assist.panorama_hud_mode import PanoramaTelemetryServer


ROOT = Path(__file__).resolve().parents[2]


def wait_for(read):
    deadline = monotonic() + 8
    while monotonic() < deadline:
        if value := read():
            return value
        QTest.qWait(15)
    pytest.fail('HUD did not finish rendering')


def js(page, script):
    result = []
    page.runJavaScript(script, 0, result.append)
    wait_for(lambda: result)
    return result[0]


@pytest.fixture(scope='session')
def qt_application():
    app = QApplication.instance() or QApplication([])
    yield app
    app.processEvents()


@pytest.fixture
def hud(tmp_path, qt_application):
    app = qt_application
    archive = tmp_path / 'battle-report.zip'
    run_path(str(ROOT / 'hud-presets/pack.py'))['pack']('battle-report', archive)
    packages = HudPackages(tmp_path / 'huds')
    packages.install(archive)
    packages.activate('battle-report')
    server = PanoramaTelemetryServer(port=0, packages=packages, game_icons=tmp_path)
    sample = json.loads((ROOT / 'observer_assist/hud_web/preview.json').read_text())
    nickname = 'Начало_очень_длинного_ника_ABCDEFGHIJKLMNOPQRSTUVWXYZ_0123456789'
    for team in sample['teams']:
        for player in team['players']:
            if player['name'] == sample['selected']['player']:
                sample['selected']['player'] = nickname
                player['name'] = nickname
            player['displayName'] = nickname
    sample['selected']['displayName'] = nickname
    sample['selected'].update(invisible=True, invisibility='hidden')
    sample.update(gameClock='12:00', midBossTimer='1:05', midBossRespawnAt=785)
    server.telemetry = sample
    profile = QWebEngineProfile()
    view = QWebEngineView()
    page = QWebEnginePage(profile, view)
    view.setPage(page)
    view.resize(1920, 1080)
    view.show()
    view.setUrl(QUrl(server.url + '/hud/packages/battle-report/'))
    wait_for(lambda: js(page, "document.querySelector('#player-name')?.textContent?.startsWith('Начало')"))
    try:
        yield view, page, packages, server, sample
    finally:
        view.close()
        page.deleteLater()
        view.deleteLater()
        app.processEvents()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        profile.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        server.close()


@pytest.mark.parametrize('size', [(1280, 720), (1920, 1080), (2560, 1440)])
def test_long_player_name_stays_inside_the_identity_panel(hud, size):
    view, page, *_ = hud
    view.resize(*size)
    QTest.qWait(80)
    geometry = js(page, '''JSON.stringify((() => {
        const panel = document.querySelector('#player-details').getBoundingClientRect();
        const name = document.querySelector('#player-name').getBoundingClientRect();
        return {left: panel.left, right: panel.right, nameLeft: name.left, nameRight: name.right,
                overflow: getComputedStyle(document.querySelector('#player-name')).textOverflow};
    })())''')
    bounds = json.loads(geometry)
    assert bounds['nameLeft'] >= bounds['left'] >= 0
    assert bounds['nameRight'] <= bounds['right'] + 1
    assert bounds['overflow'] == 'ellipsis'
    starts = json.loads(js(page, '''JSON.stringify([...document.querySelectorAll('.roster .name, #player-name')].map(name => {
        const range = document.createRange();
        range.setStart(name.firstChild, 0); range.setEnd(name.firstChild, 1);
        return {glyph: range.getBoundingClientRect().left, box: name.getBoundingClientRect().left};
    }))'''))
    assert all(start['glyph'] >= start['box'] - 1 for start in starts)


def test_midboss_uses_the_latest_clock_between_roster_packets_and_stops_on_pause(hud):
    _, page, _, server, sample = hud
    wait_for(lambda: js(page, "document.querySelector('#boss-time').textContent === '1:05'"))
    sample['gameClock'] = '12:01'
    server.telemetry = sample
    wait_for(lambda: js(page, "document.querySelector('#clock').textContent === '12:01'"))
    assert js(page, "document.querySelector('#boss-time').textContent") == '1:04'
    QTest.qWait(1100)
    assert js(page, "document.querySelector('#boss-time').textContent") == '1:04'


def test_long_event_nicknames_preserve_their_beginning_inside_the_feed(hud):
    _, page, _, server, sample = hud
    sample['events'] = [{'id': 'test:kill:1', 'kind': 'kill', 'at': int(time() * 1000),
                         'actor': sample['selected']['player'], 'target': sample['teams'][0]['players'][0]['name'],
                         'actorSide': 3, 'targetSide': 2}]
    server.telemetry = sample
    wait_for(lambda: js(page, "document.querySelectorAll('.event-player-name').length === 2"))
    bounds = json.loads(js(page, '''JSON.stringify([...document.querySelectorAll('.event-player-name')].map(name => {
        const panel = document.querySelector('#event-feed').getBoundingClientRect();
        const text = document.createRange(); text.selectNodeContents(name);
        text.setEnd(name.firstChild, 1);
        return {nameLeft: name.getBoundingClientRect().left, firstLetter: text.getBoundingClientRect().left,
                left: panel.left, right: panel.right, nameRight: name.getBoundingClientRect().right};
    }))'''))
    assert all(item['firstLetter'] >= item['left'] - 1 >= -1 and item['nameRight'] <= item['right'] + 1 for item in bounds), bounds


def test_all_roster_names_share_the_configurable_font_scale(hud):
    _, page, packages, server, sample = hud
    before = js(page, "parseFloat(getComputedStyle(document.querySelector('.roster .name')).fontSize)")
    settings = packages.settings('battle-report')
    packages.set_settings('battle-report', {**settings, 'rosterNameScale': 60})
    server.telemetry = {**sample, 'gameClock': '12:01'}
    wait_for(lambda: js(page, "parseFloat(getComputedStyle(document.querySelector('.roster .name')).fontSize)") < before)
    sizes = json.loads(js(page, "JSON.stringify([...document.querySelectorAll('.roster .name')].map(n => parseFloat(getComputedStyle(n).fontSize)))"))
    assert len(sizes) == 12 and all(abs(size - before * .6) < .1 for size in sizes)


def test_bo_rift_and_midboss_can_be_hidden_independently(hud):
    _, page, packages, server, sample = hud
    settings = {**packages.settings('battle-report'), 'series': {'bestOf': 3, 'wins': [1, 0]}}
    packages.set_settings('battle-report', settings)
    # Series is normally added by the manager rather than stored in package fields.
    server._series = {'bestOf': 3, 'wins': [1, 0]}
    sample['rift'] = {'id': 'rift-test', 'phase': 'warning', 'secondsUntil': 20}
    server.telemetry = sample
    wait_for(lambda: js(page, "!document.querySelector('#series').hidden && !document.querySelector('#rift-status').hidden"))
    packages.set_settings('battle-report', {**settings, 'showSeries': False, 'showRiftTimer': False})
    server.telemetry = {**sample, 'gameClock': '12:02'}
    wait_for(lambda: js(page, "document.querySelector('#series').hidden && document.querySelector('#rift-status').hidden"))
    assert js(page, "!document.querySelector('#boss-timer').hidden") is True
    packages.set_settings('battle-report', {**settings, 'showMidBossTimer': False})
    server.telemetry = {**sample, 'gameClock': '12:03'}
    wait_for(lambda: js(page, "document.querySelector('#boss-timer').hidden"))
    assert js(page, "!document.querySelector('#series').hidden && !document.querySelector('#rift-status').hidden") is True


def test_individual_blocks_hide_without_disabling_other_sections(hud):
    _, page, packages, server, sample = hud
    controls = {
        'showTeamNames': '.team > b', 'showClock': '#clock', 'showTeamSouls': '.economy',
        'showTeamKills': '.match-kills', 'showRosterNames': '.roster .name',
        'showRosterHealth': '.roster-hp', 'showRosterKda': '.roster .record',
        'showRosterSouls': '.roster-facts', 'showPlayerCard': '#player-details',
        'showPlayerName': '#player-name', 'showPlayerHero': '#hero-name',
        'showPlayerLevel': '#player-level', 'showHealth': '#health', 'showRegen': '#regen',
        'showPlayerSouls': '.soul-counters', 'showAbilities': '.ability-dock',
        'showActiveItems': '.active-item-dock',
        'showProtection': '#player-stealth',
    }
    original = packages.settings('battle-report')
    for key, selector in controls.items():
        assert js(page, f"getComputedStyle(document.querySelector({json.dumps(selector)})).display !== 'none'"), key
        packages.set_settings('battle-report', {**original, key: False})
        server.telemetry = {**sample, 'sampledAt': int(time() * 1000)}
        wait_for(lambda: js(page, f"getComputedStyle(document.querySelector({json.dumps(selector)})).display === 'none'"))
        assert js(page, "!document.querySelector('#rosters').hidden && !document.querySelector('#player').hidden"), key
        packages.set_settings('battle-report', original)
        server.telemetry = {**sample, 'sampledAt': int(time() * 1000)}
        wait_for(lambda: js(page, f"getComputedStyle(document.querySelector({json.dumps(selector)})).display !== 'none'"))


def test_boss_notices_switch_preserves_kill_events(hud):
    _, page, packages, server, sample = hud
    now = int(time() * 1000)
    sample['midBoss'] = {'id': 'test:boss:1', 'killedAt': now, 'killedBy': 2}
    sample['events'] = [{'id': 'test:kill:1', 'kind': 'kill', 'at': now,
                         'actor': sample['selected']['player'], 'target': 'Vela', 'actorSide': 3, 'targetSide': 2}]
    server.telemetry = sample
    wait_for(lambda: js(page, "!!document.querySelector('#event-feed [data-kind=midBossKilled]')"))
    settings = packages.settings('battle-report')
    packages.set_settings('battle-report', {**settings, 'showBossNotices': False})
    server.telemetry = {**sample, 'gameClock': '12:01'}
    wait_for(lambda: js(page, "!document.querySelector('#event-feed [data-kind=midBossKilled]')"))
    assert js(page, "!!document.querySelector('#event-feed [data-kind=kill]')")


@pytest.mark.parametrize('variant', ['', 'center-vitals', 'default-hud'])
def test_live_match_extras_show_forecast_structures_mixed_claims_and_investment(hud, variant):
    from copy import deepcopy
    view, page, _, server, sample = hud
    if variant:
        package = 'deadlock-default/' if variant == 'default-hud' else 'battle-report/?variant=' + variant
        view.setUrl(QUrl(server.url + '/hud/packages/' + package))
        wait_for(lambda: js(page, "location.href.endsWith(" + json.dumps(package) + ") && !!document.querySelector('.hud-live-extras')"))
    sample = deepcopy(sample)
    for team, wealth in zip(sample['teams'], ['150k', '100k']):
        team['netWorth'] = wealth
        team['structures'] = {'guardians': [True, False, None], 'walkers': [True, True, False]}
    sample['midBoss'] = {'id': 'boss:1', 'claims': [
        {'id': 'claim:1', 'side': 2, 'player': 'A', 'at': 12345},
        {'id': 'claim:2', 'side': 3, 'player': 'B', 'at': 12346},
        {'id': 'claim:3', 'side': 2, 'player': 'C', 'at': 12347}]}
    sample['selected']['estimatedInvestment'] = {'weapon': 6000, 'vitality': 3000, 'spirit': 1000}
    QTest.qWait(1100)
    server.telemetry = sample
    wait_for(lambda: js(page, "document.querySelectorAll('.hud-claim').length === 3 && document.querySelectorAll('.hud-tower').length === 12 && !document.querySelector('.hud-outlook').hidden"))
    assert js(page, "document.querySelector('.hud-outlook').textContent.match(/^[0-9]+%[0-9]+%$/) !== null")
    assert js(page, "document.querySelector('.hud-outlook').title.includes('оценка')")
    assert js(page, "document.querySelector('.hud-investment').textContent.trim() === ''")
    assert js(page, "document.querySelector(':is(.player-name-line,.hud-name-tools) > .hud-investment') !== null")
    assert js(page, "document.querySelector('.hud-investment').title.includes('оценка')")
    assert js(page, "document.querySelector('.hud-investment .weapon').getAttribute('aria-valuenow')") == '60'
    assert js(page, "document.querySelector('.hud-investment .vitality').getAttribute('aria-valuenow')") == '30'
    assert js(page, "document.querySelectorAll('.hud-claim.hud-side-2').length") == 2
    assert js(page, "document.querySelectorAll('.hud-tower.unknown').length") == 2
    for size in [(1280,720),(1920,1080),(3440,1440)]:
        view.resize(*size)
        QTest.qWait(100)
        geometry = json.loads(js(page, '''JSON.stringify((() => {
            const boxes = {};
            for (const [key, selector] of Object.entries({
                root:'.hud-live-extras', seal:'.match-seal', outlook:'.hud-outlook', structures:'.hud-structures',
                name:'#player-name', meters:'.hud-investment', identity:':is(.player-name-line,.hud-name-tools)',
                guardian:'.hud-side-2 .hud-tower.guardians', walker:'.hud-side-2 .hud-tower.walkers',
                guardianRight:'.hud-side-3 .hud-tower.guardians', walkerRight:'.hud-side-3 .hud-tower.walkers',
            })) {
                const rect = document.querySelector(selector).getBoundingClientRect();
                boxes[key] = {left:rect.left, right:rect.right, top:rect.top, bottom:rect.bottom,
                              width:rect.width, height:rect.height};
            }
            boxes.laneTops = [...document.querySelectorAll('.hud-structure-team.hud-side-2 .hud-structure-lane')]
                .map(lane => lane.getBoundingClientRect().top);
            return {boxes, height:innerHeight};
        })())'''))
        b = geometry['boxes']
        assert b['root']['bottom'] / geometry['height'] < .23
        assert b['seal']['bottom'] / geometry['height'] < .23
        assert b['outlook']['width'] <= b['root']['width'] / 2 + 1
        assert b['structures']['width'] <= b['root']['width'] * .6 + 1
        assert b['meters']['left'] >= b['name']['right'] - 1
        assert b['meters']['right'] <= b['identity']['right'] + 1
        assert b['meters']['height'] <= b['identity']['height'] + 1
        assert b['walker']['left'] < b['guardian']['left'] < b['guardianRight']['left'] < b['walkerRight']['left']
        assert geometry['boxes']['structures']['height'] < 40
        assert len(set(b['laneTops'])) == 3


def test_compact_extras_preserve_unknown_states_and_selected_team_colors(hud):
    from copy import deepcopy
    _, page, packages, server, sample = hud
    settings = packages.settings('battle-report')
    packages.set_settings('battle-report', {**settings, 'leftColor': '#f54268', 'rightColor': '#55aaff'})
    sample = deepcopy(sample)
    sample['teams'][0]['structures'] = {'guardians': [True, False, None], 'walkers': [True, None, True], 'base': True}
    sample['teams'][1]['structures'] = {'guardians': [None, False, None], 'walkers': [None, True, False]}
    sample['selected']['estimatedInvestment'] = {'weapon': 2500}
    server.telemetry = sample
    wait_for(lambda: js(page, "document.querySelectorAll('.hud-tower').length === 14"))
    assert js(page, "document.querySelectorAll('.hud-tower.base.alive').length") == 1
    assert js(page, "document.querySelectorAll('.hud-tower.base.unknown').length") == 1
    assert js(page, "document.querySelector('.hud-tower.unknown').getAttribute('aria-label').includes('нет данных')")
    assert js(page, "document.querySelector('.hud-tower.destroyed').getAttribute('aria-label').includes('разрушен')")
    assert js(page, "getComputedStyle(document.querySelector('.hud-structure-team.hud-side-2')).color") == 'rgb(245, 66, 104)'
    assert js(page, "getComputedStyle(document.querySelector('.hud-structure-team.hud-side-3')).color") == 'rgb(85, 170, 255)'
    assert js(page, "document.querySelectorAll('.hud-investment [data-state=unknown]').length") == 3
    assert js(page, "document.querySelectorAll('.hud-investment [aria-valuenow]').length") == 0
    assert js(page, "document.querySelector('.hud-investment .weapon').title.includes('2 500')")
    original = js(page, "document.querySelector('#player-details').getBoundingClientRect().height")
    packages.set_settings('battle-report', {**settings, 'showInvestment': False})
    wait_for(lambda: js(page, "document.querySelector('.hud-investment').hidden"))
    assert js(page, "document.querySelector('#player-details').getBoundingClientRect().height") == original


def test_compact_extras_localize_tooltips_from_document_language(hud):
    from copy import deepcopy
    _, page, _, server, sample = hud
    sample = deepcopy(sample)
    sample['teams'][0]['structures'] = {'guardians': [True, False, None], 'walkers': [True, True, True]}
    sample['selected']['estimatedInvestment'] = {'weapon': 6000, 'vitality': 3000, 'spirit': 1000}
    server.telemetry = sample
    wait_for(lambda: js(page, "document.querySelector('.hud-investment').title.includes('оценка')"))
    # The language switch is reflected in the document's lang attribute;
    # even unchanged figures must receive newly localized tooltips.
    js(page, "document.documentElement.lang = 'en'; true")
    sample = deepcopy(sample)
    sample['gameClock'] = '12:01'
    server.telemetry = sample
    wait_for(lambda: js(page, "document.querySelector('.hud-investment').title.includes('Estimated value')"))
    assert js(page, "document.querySelector('.hud-investment .weapon').getAttribute('aria-valuetext').includes('6,000 souls')")
    assert js(page, "document.querySelector('.hud-tower.destroyed').title.includes('destroyed')")
    assert js(page, "document.querySelector('.hud-tower.unknown').title.includes('no data')")


def test_center_vitals_variant_moves_original_meters_above_the_unchanged_ability_bar(hud):
    view, page, packages, server, sample = hud
    sample['selected'].update(stamina=2, maxStamina=4)
    server.telemetry = sample
    wait_for(lambda: js(page, "document.querySelector('#stamina-bar').getAttribute('aria-valuenow') === '2'"))
    def bounds(url, size, meter_parent):
        view.setUrl(QUrl(url))
        # A previous document can still answer JavaScript while the next page
        # loads. Check navigation, telemetry and geometry in one DOM read.
        query = f"""JSON.stringify((() => {{
            if (location.href !== {json.dumps(url)} || innerWidth !== {size[0]} ||
                innerHeight !== {size[1]} || document.readyState !== 'complete' ||
                document.fonts.status !== 'loaded' ||
                document.querySelector('{meter_parent} #stamina-bar')?.getAttribute('aria-valuenow') !== '2')
                return null;
            const result = {{width:innerWidth}};
            for (const [key, selector] of Object.entries({{
                health:'#health', stamina:'#stamina', abilities:'.ability-dock', items:'#items', identity:'.player-line'
            }})) {{
                const rect = document.querySelector(selector)?.getBoundingClientRect();
                if (!rect || !rect.width || !rect.height) return null;
                result[key] = [rect.x, rect.y, rect.width, rect.height];
            }}
            return result;
        }})())"""
        return wait_for(lambda: json.loads(js(page, query) or 'null'))

    for size in [(1920, 1080), (1280, 720), (700, 500)]:
        view.resize(*size)
        url = server.url + f'/hud/packages/battle-report/?geometry={size[0]}'
        original = bounds(url, size, '#player-details')
        centered = bounds(url + '&variant=center-vitals', size, '.vitals-dock')
        assert centered['abilities'] == original['abilities']
        assert centered['items'] == original['items'], (original, centered)
        assert centered['identity'][0] == original['identity'][0]
        hp, stamina, abilities = (centered[k] for k in ('health', 'stamina', 'abilities'))
        for x, y, width, height in (hp, stamina):
            assert height > 0 and width > 0
            assert abs(x + width / 2 - centered['width'] / 2) < 1
        assert hp[1] + hp[3] <= stamina[1] + 1
        assert stamina[1] + stamina[3] < abilities[1]
    settings = packages.settings('battle-report')
    packages.set_settings('battle-report', {**settings, 'showHealth': False, 'showStamina': True})
    server.telemetry = {**sample, 'gameClock': '12:02'}
    wait_for(lambda: js(page, "document.querySelector('#health').getBoundingClientRect().height === 0"))
    assert js(page, "document.querySelector('#stamina').getBoundingClientRect().height > 0")
