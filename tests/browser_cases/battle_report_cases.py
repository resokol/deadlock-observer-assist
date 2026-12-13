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


def wait_for_viewport(view, page, width, height):
    """QWidget.resize returns before the Chromium renderer receives its viewport."""
    view.resize(width, height)
    wait_for(lambda: js(page, f"innerWidth === {width} && innerHeight === {height}"))


def settled_layout_measure(page, script):
    """Measure after web fonts finish and layout is stable, rather than a sleep.

    Geometry regressions still compare exact computed metrics; this merely
    prevents comparing the fallback-font or pre-resize frame to the final one.
    """
    # QWebEngine may deliver the previous document's callback while a
    # navigation is committing. Establish readiness on the current document
    # on every poll, including the shared styles inserted by the HUD client.
    # Do not retain a one-shot promise across a document replacement.
    wait_for(lambda: js(page, """(() => {
        if (!document.body || document.readyState !== 'complete') return false;
        const variant = new URLSearchParams(location.search).get('variant');
        if (document.querySelector('#hud')?.hidden === true && !['telemetry', 'minimap'].includes(variant)) return false;
        if ([...document.querySelectorAll('link[rel=stylesheet]')].some(link => !link.sheet)) return false;
        document.body.getBoundingClientRect();
        return document.fonts.status === 'loaded';
    })()"""))
    previous = None
    since = None

    def stable():
        nonlocal previous, since
        value = js(page, script)
        if not value:
            previous = since = None
            return None
        if value != previous:
            previous, since = value, monotonic()
            return None
        return value if monotonic() - since >= .12 else None

    return json.loads(wait_for(stable))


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
    assert js(page, "document.querySelector('#boss-timer').hidden")
    sample['gameClock'] = '12:04'  # 61 seconds: no countdown yet
    server.telemetry = sample
    wait_for(lambda: js(page, "document.querySelector('#clock').textContent === '12:04'"))
    assert js(page, "document.querySelector('#boss-timer').hidden")
    sample['gameClock'] = '12:05'  # Exactly one minute.
    server.telemetry = sample
    wait_for(lambda: js(page, "!document.querySelector('#boss-timer').hidden && document.querySelector('#boss-time').textContent === '1:00'"))
    sample['gameClock'] = '12:06'
    server.telemetry = sample
    wait_for(lambda: js(page, "document.querySelector('#clock').textContent === '12:06' && document.querySelector('#boss-time').textContent === '0:59'"))
    QTest.qWait(1100)
    assert js(page, "document.querySelector('#boss-time').textContent") == '0:59'



def test_midboss_timer_stays_hidden_on_match_results(hud):
    _, page, _, server, sample = hud
    sample['gameClock'] = '12:05'
    server.telemetry = sample
    wait_for(lambda: js(page, "!document.querySelector('#boss-timer').hidden"))
    server.telemetry = {**sample, 'matchEnded': True, 'gameClock': '5:10',
                        'midBossTimer': '3:50', 'midBossRespawnAt': 540}
    wait_for(lambda: js(page, "document.querySelector('#clock').textContent === '5:10'"))
    assert js(page, "document.querySelector('#boss-timer').hidden") is True
    server.telemetry = {**sample, 'matchEnded': True, 'gameClock': '5:11',
                        'midBossTimer': '3:49', 'midBossRespawnAt': 540}
    wait_for(lambda: js(page, "document.querySelector('#clock').textContent === '5:11'"))
    assert js(page, "document.querySelector('#boss-timer').hidden && document.querySelector('#objectives').hidden") is True
    QTest.qWait(1000)
    assert js(page, "document.querySelector('#boss-timer').hidden") is True
    server.telemetry = {**sample, 'matchEnded': False}
    wait_for(lambda: js(page, "!document.querySelector('#boss-timer').hidden"))


def test_long_kill_nicknames_fit_inside_the_feed_without_ellipsis(hud):
    view, page, _, server, sample = hud
    wait_for_viewport(view, page, 600, 480)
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
                unclipped:name.scrollWidth<=name.clientWidth+1 && name.scrollHeight<=name.clientHeight+1 &&
                    getComputedStyle(name).textOverflow!=='ellipsis',
                left: panel.left, right: panel.right, nameRight: name.getBoundingClientRect().right};
    }))'''))
    assert all(item['unclipped'] and item['firstLetter'] >= item['left'] - 1 >= -1 and item['nameRight'] <= item['right'] + 1 for item in bounds), bounds


@pytest.mark.parametrize('profile', ['battle-report', 'battle-report-emd'])
def test_single_actor_objective_badge_fits_nickname_and_remains_right_aligned(hud, profile, tmp_path):
    view, page, packages, server, sample = hud
    if profile != 'battle-report':
        server.set_language('en')
        archive = tmp_path / 'event-emd.zip'
        run_path(str(ROOT / 'hud-presets/pack.py'))['pack'](profile, archive)
        packages.install(archive)
        packages.activate(profile)
        view.setUrl(QUrl(server.url + '/hud/packages/' + profile + '/'))
        wait_for(lambda: js(page, "document.title === 'EMD.ONE' && !!document.querySelector('#event-feed')"))
    known = sample['teams'][0]['players'][0]
    known['displayName'] = 'Neo'
    for width, height in ((600, 480), (1280, 720), (1920, 1080), (3440, 1440)):
        wait_for_viewport(view, page, width, height)
        stamp = int(time() * 1000)
        sample['events'] = [
            {'id': f'urn-short:{width}', 'kind': 'urnPickup', 'at': stamp, 'actor': 'WISASTER', 'actorSide': 2},
            {'id': f'urn-known:{width}', 'kind': 'urnPickup', 'at': stamp - 1, 'actor': known['name'], 'actorSide': 2},
            {'id': f'urn-long:{width}', 'kind': 'urnDelivery', 'at': stamp - 2, 'actor': 'Very_long_player_name_' * 5, 'actorSide': 2, 'souls': 12905, 'durationSeconds': 76},
        ]
        server.telemetry = sample
        wait_for(lambda: js(page, f"!!document.querySelector('[data-event-id=\"urn-long:{width}\"]') && Array.from(document.styleSheets).some(s=>s.href?.endsWith('hud-match-extras.css'))"))
        rows = settled_layout_measure(page, """JSON.stringify([...document.querySelectorAll('#event-feed [data-kind^=urn]')].map(row => {
            const name=row.querySelector('.event-player-name'), badge=row.querySelector('.event-player');
            const box=name.getBoundingClientRect(), r=badge.getBoundingClientRect(), tag=row.querySelector('.event-objective').getBoundingClientRect();
            const label=row.querySelector('.event-label').getBoundingClientRect(), feed=document.querySelector('#event-feed').getBoundingClientRect();
            const range=document.createRange(); range.selectNodeContents(name);
            const awards=row.querySelector('.event-awards');
            const awardsBox=awards?.getBoundingClientRect();
            const css=getComputedStyle(name), padding=parseFloat(css.paddingLeft)+parseFloat(css.paddingRight);
            return {id:row.dataset.eventId, nameWidth:box.width, textWidth:range.getBoundingClientRect().width, padding,
                clipped:name.scrollWidth>name.clientWidth+1 || name.scrollHeight>name.clientHeight+1,
                awards:awards?.textContent, fullAwards:!awards || (awards.scrollWidth <= awards.clientWidth+1 &&
                    awards.scrollHeight <= awards.clientHeight+1 && awardsBox.left>=tag.left-1 && awardsBox.right<=tag.right+1), left:r.left, right:r.right, tagLeft:tag.left, tagRight:tag.right,
                labelLeft:label.left, labelRight:label.right, feedLeft:feed.left, feedRight:feed.right};
        }))""")
        assert len(rows) == 3, rows
        for row in rows:
            assert row['left'] >= row['feedLeft'] - 1 and row['right'] <= row['feedRight'] + 1
            assert abs(row['tagRight'] - row['feedRight']) <= 1, row
            assert row['labelLeft'] >= row['tagLeft'] - 1 and row['labelRight'] <= row['tagRight'] + 1, row
            if 'urn-long' in row['id']:
                assert not row['clipped'] and row['nameWidth'] > row['padding'], row
                duration = '76 с в пути' if profile == 'battle-report' else '76 s in transit'
                assert row['fullAwards'] and duration in row['awards'], row
            else:
                assert not row['clipped'] and abs(row['nameWidth'] - row['textWidth'] - row['padding']) <= 2, row


def test_native_urn_carrier_survives_log_and_public_hud_and_clears_on_drop(hud, tmp_path):
    import cv2
    import numpy as np
    from observer_assist.panorama_health import PanoramaHealthLog

    _, page, _, server, sample = hud
    path = tmp_path / 'console.log'
    path.touch()
    reader = PanoramaHealthLog(path)
    player = next(p for team in sample['teams'] for p in team['players']
                  if p['name'] == sample['selected']['player'])

    def publish(held):
        if held:
            player['carryingUrn'] = True
            player['urnCarriedSeconds'] = 76
        else:
            player.pop('carryingUrn', None)
            player.pop('urnCarriedSeconds', None)
        with path.open('a') as log:
            for packet in [dict(kind='roster', teams=sample['teams']),
                           dict(kind='frame', selected=sample['selected'])]:
                log.write('[DOA-TELEMETRY] ' + json.dumps(dict(
                    version=1, stream='urn-test', gameClock='12:00', selection=1,
                    sampledAt=int(time() * 1000), **packet)) + '\n')
        reader.poll()
        state = reader.telemetry()
        assert bool(next(p for t in state['teams'] for p in t['players']
                         if p['name'] == player['name']).get('carryingUrn')) == held
        server.publish(state)

    publish(True)
    wait_for(lambda: js(page, "document.querySelectorAll('.urn-carrier').length === 1 && document.querySelector('#urn-status .effect-value')?.textContent==='1:16'"))
    # Before local game art is exported the verified carrier has a textual badge.
    assert js(page, "document.querySelector('.urn-carrier').textContent") == 'Урна'
    sheet = 'icons-0000000000000001.webp'
    cv2.imwrite(str(tmp_path / sheet), np.full((16, 16, 4), 255, np.uint8))
    (tmp_path / 'catalog.json').write_text(json.dumps(dict(image=sheet, columns=1, rows=1,
        fingerprint='carrier-test', items=[], heroNames={}, heroIcons={}, abilityIcons={}, urnIcon=[0, 0])))
    wait_for(lambda: js(page, "document.querySelectorAll('.urn-carrier .art.has-art').length === 1"))
    assert js(page, "document.querySelector('.urn-glyph').style.backgroundImage.includes('icons-0000000000000001.webp')")
    js(page,"window.lastEffectError=null;window.addEventListener('error',e=>window.lastEffectError=e.error?.stack||e.message)")
    publish(False)
    try:
        wait_for(lambda: js(page, "!document.querySelector('.urn-carrier') && document.querySelector('#urn-status').hidden"))
    except pytest.fail.Exception:
        pytest.fail(str(js(page,"JSON.stringify({error:window.lastEffectError,urn:document.querySelector('#urn-status').outerHTML,roster:document.querySelector('.urn-carrier')?.outerHTML})")))


def test_all_roster_names_share_the_configurable_font_scale(hud):
    _, page, packages, server, sample = hud
    # The adaptive fit uses the selected percent as an upper limit. Short
    # names still follow the exact scale; long names can shrink/wrap.
    server.set_player_aliases({sample['selected']['player']: 'Neo'})
    wait_for(lambda: js(page, "document.querySelector('.roster .observed .name')?.textContent === 'Neo'"))
    before = json.loads(js(page, "JSON.stringify([...document.querySelectorAll('.roster .name')].map(n => parseFloat(getComputedStyle(n).fontSize)))"))
    settings = packages.settings('battle-report')
    packages.set_settings('battle-report', {**settings, 'rosterNameScale': 60})
    server.telemetry = {**sample, 'gameClock': '12:01'}
    wait_for(lambda: js(page, "getComputedStyle(document.documentElement).getPropertyValue('--roster-name-scale').trim() === '0.6'"))
    sizes = json.loads(js(page, "JSON.stringify([...document.querySelectorAll('.roster .name')].map(n => parseFloat(getComputedStyle(n).fontSize)))"))
    assert len(sizes) == 12 and all(abs(size - original * .6) < .1 for size, original in zip(sizes, before))


def test_bo_rift_and_midboss_can_be_hidden_independently(hud):
    _, page, packages, server, sample = hud
    settings = packages.settings('battle-report')
    packages.set_settings('battle-report', settings)
    # Series is normally added by the manager rather than stored in package fields.
    server.set_series(3, 1, 0)
    sample['midBossRespawnAt'] = 775
    sample['rift'] = {'id': 'rift-test', 'phase': 'warning', 'secondsUntil': 20}
    server.telemetry = sample
    wait_for(lambda: js(page, "document.querySelectorAll('.team-series:not([hidden])').length === 2 && document.querySelector('#rift-warning').hidden"))
    sample['rift']['secondsUntil'] = 15
    server.telemetry = sample
    wait_for(lambda: js(page, "document.querySelectorAll('.team-series:not([hidden])').length === 2 && !document.querySelector('#rift-warning').hidden && document.querySelector('#rift-status').hidden"))
    packages.set_settings('battle-report', {**settings, 'showSeries': False, 'showRiftTimer': False})
    server.telemetry = {**sample, 'gameClock': '12:02'}
    wait_for(lambda: js(page, "document.querySelectorAll('.team-series:not([hidden])').length === 0 && document.querySelector('#rift-warning').hidden && document.querySelector('#rift-status').hidden"))
    assert js(page, "!document.querySelector('#boss-timer').hidden") is True
    packages.set_settings('battle-report', {**settings, 'showMidBossTimer': False})
    server.telemetry = {**sample, 'gameClock': '12:03'}
    wait_for(lambda: js(page, "document.querySelector('#boss-timer').hidden"))
    assert js(page, "document.querySelectorAll('.team-series:not([hidden])').length === 2 && !document.querySelector('#rift-warning').hidden && document.querySelector('#rift-status').hidden") is True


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
    now = int(time() * 1000)
    sample['sampledAt'] = now
    sample['midBoss'] = {'id': 'boss:1', 'claims': [
        {'id': 'claim:1', 'side': 2, 'player': 'A', 'at': now-20},
        {'id': 'claim:2', 'side': 3, 'player': 'B', 'at': now-10},
        {'id': 'claim:3', 'side': 2, 'player': 'C', 'at': now}]}
    sample['selected']['estimatedInvestment'] = {'weapon': 6000, 'vitality': 3000, 'spirit': 1000}
    QTest.qWait(1100)
    server.telemetry = sample
    wait_for(lambda: js(page, "document.querySelectorAll('.hud-claim').length === 3 && document.querySelectorAll('.hud-tower').length === 16 && !document.querySelector('.hud-outlook').hidden"))
    assert js(page, "document.querySelector('.hud-outlook-row').textContent.match(/^[0-9]+%[0-9]+%$/) !== null")
    assert js(page, "document.querySelector('.hud-outlook-label').textContent.includes('Прогноз победы')")
    assert js(page, "document.querySelector('.hud-outlook').title.includes('оценка')")
    assert js(page, "document.querySelector('.hud-investment').textContent.trim() === ''")
    assert js(page, "document.querySelector('.player-line > .hud-investment') !== null")
    assert js(page, "document.querySelector('.hud-investment').title.includes('оценка')")
    assert js(page, "document.querySelector('.hud-investment .weapon').getAttribute('aria-valuenow')") == '60'
    assert js(page, "document.querySelector('.hud-investment .vitality').getAttribute('aria-valuenow')") == '30'
    native=deepcopy(sample)
    native['selected']['nativeInvestment']={'weapon':3700,'vitality':0,'spirit':9100}
    server.telemetry=native
    wait_for(lambda:js(page,"document.querySelector('.hud-investment .weapon').getAttribute('aria-valuenow')==='37'"))
    assert js(page,"document.querySelector('.hud-investment .vitality').getAttribute('aria-valuenow')==='0'")
    assert js(page,"document.querySelector('.hud-investment .spirit').getAttribute('aria-valuenow')==='91'")
    server.telemetry=sample

    assert js(page, "document.querySelectorAll('.hud-claim.hud-side-2').length") == 2
    assert js(page, "document.querySelectorAll('#event-feed > .hud-claims').length") == 1
    assert js(page, "document.querySelector('.hud-live-extras .hud-claims') === null")
    assert js(page, "document.querySelectorAll('.hud-tower.unknown').length") == 6
    for size in [(1280,720),(1920,1080),(3440,1440)]:
        wait_for_viewport(view, page, *size)
        geometry = settled_layout_measure(page, '''JSON.stringify((() => {
            const boxes = {};
            for (const [key, selector] of Object.entries({
                root:'.hud-live-extras', seal:'.match-seal', outlook:'.hud-outlook', structures:'.hud-structures',
                name:'#player-name', meters:'.hud-investment', identity:'.player-line',
                guardian:'.hud-side-2 .hud-tower.guardians', walker:'.hud-side-2 .hud-tower.walkers',
                guardianRight:'.hud-side-3 .hud-tower.guardians', walkerRight:'.hud-side-3 .hud-tower.walkers',
            })) {
                const rect = document.querySelector(selector).getBoundingClientRect();
                boxes[key] = {left:rect.left, right:rect.right, top:rect.top, bottom:rect.bottom,
                              width:rect.width, height:rect.height};
            }
            boxes.laneTops = [...document.querySelectorAll('.hud-structure-team.hud-side-2 .hud-structure-lane')]
                .map(lane => lane.getBoundingClientRect().left);
            return {boxes, height:innerHeight};
        })())''')
        b = geometry['boxes']
        assert b['root']['bottom'] / geometry['height'] < .23
        # The restored readable BR badge can push the separate objectives
        # strip slightly further down; its own extras stay within 23%.
        seal_cap = .23 if variant == 'default-hud' else .28
        assert b['seal']['bottom'] / geometry['height'] < seal_cap, (variant, size, geometry)
        assert abs(b['outlook']['width'] - b['root']['width'] * .85) <= 2
        assert b['structures']['width'] <= b['root']['width'] * .6 + 1
        assert b['meters']['left'] >= b['name']['right'] - 1
        # Qt/Chromium transforms can differ by a few 1e-5 CSS pixels.
        assert -.25 <= b['identity']['right'] - b['meters']['right'] <= 14
        assert 22 <= b['meters']['height'] <= b['identity']['height'] + 1
        assert b['meters']['width'] >= 27
        assert b['walkerRight']['top'] < b['guardianRight']['top'] < b['guardian']['top'] < b['walker']['top']
        assert abs(b['structures']['height'] - b['structures']['width']) < 1
        assert len(set(b['laneTops'])) == 3


def test_compact_extras_preserve_unknown_states_and_selected_team_colors(hud):
    from copy import deepcopy
    _, page, packages, server, sample = hud
    settings = packages.settings('battle-report')
    packages.set_settings('battle-report', {**settings, 'leftColor': '#f54268', 'rightColor': '#55aaff'})
    sample = deepcopy(sample)
    sample['teams'][0]['structures'] = {'guardians': [True, False, None], 'walkers': [True, None, True], 'base': True, 'titan': True}
    sample['teams'][1]['structures'] = {'guardians': [None, False, None], 'walkers': [None, True, False], 'titan': False}
    sample['selected']['estimatedInvestment'] = {'weapon': 2500}
    server.telemetry = sample
    wait_for(lambda: js(page, "document.querySelectorAll('.hud-tower').length === 16"))
    assert js(page, "document.querySelectorAll('.hud-tower.titan.alive').length") == 1
    assert js(page, "document.querySelectorAll('.hud-tower.titan.destroyed').length") == 1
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


def test_center_vitals_variant_moves_thick_health_above_unchanged_ability_bar_without_duplicate_stamina(hud):
    view, page, packages, server, sample = hud
    sample['selected'].update(stamina=2, maxStamina=4)
    server.telemetry = sample

    def bounds(url, size, meter_parent):
        view.setUrl(QUrl(url))
        query = f'''JSON.stringify((() => {{
            if (location.href !== {json.dumps(url)} || innerWidth !== {size[0]} ||
                innerHeight !== {size[1]} || document.readyState !== 'complete' ||
                document.fonts.status !== 'loaded' ||
                !document.querySelector('{meter_parent} #health-bar')?.hasAttribute('aria-valuenow'))
                return null;
            const result = {{width:innerWidth}};
            for (const [key, selector] of Object.entries({{
                health:'#health', healthBar:'#health-bar', abilities:'.ability-dock', items:'#items', identity:'.player-line'
            }})) {{
                const rect = document.querySelector(selector)?.getBoundingClientRect();
                if (!rect || !rect.width || !rect.height) return null;
                result[key] = [rect.x, rect.y, rect.width, rect.height];
            }}
            result.staminaHidden = document.querySelector('#stamina').getBoundingClientRect().height === 0;
            return result;
        }})())'''
        return wait_for(lambda: json.loads(js(page, query) or 'null'))

    for size in [(1920, 1080), (1280, 720), (700, 500)]:
        view.resize(*size)
        url = server.url + f'/hud/packages/battle-report/?geometry={size[0]}'
        original = bounds(url, size, '#player-details')
        centered = bounds(url + '&variant=center-vitals', size, '.vitals-dock')
        # Preserve the geometry to subpixel accuracy, not binary floating
        # equality after Chromium's 0.9 transform.
        assert centered['abilities'] == pytest.approx(original['abilities'], abs=.25)
        assert centered['items'] == pytest.approx(original['items'], abs=.25), (original, centered)
        assert centered['identity'][0] == pytest.approx(original['identity'][0], abs=.25)
        assert original['staminaHidden'] and centered['staminaHidden']
        hp, abilities = (centered[k] for k in ('health', 'abilities'))
        x, y, width, height = hp
        assert height > 0 and width > 0
        assert abs(x + width / 2 - centered['width'] / 2) < 1
        assert hp[1] + hp[3] < abilities[1]
        assert centered['healthBar'][3] >= (14 if size[0] >= 1280 else 10)
    settings = packages.settings('battle-report')
    packages.set_settings('battle-report', {**settings, 'showHealth': False, 'showStamina': True})
    server.telemetry = {**sample, 'gameClock': '12:02'}
    wait_for(lambda: js(page, "document.querySelector('#health').getBoundingClientRect().height === 0"))
    assert js(page, "document.querySelector('#stamina').getBoundingClientRect().height === 0")


@pytest.mark.parametrize('profile', ['battle-report', 'battle-report-emd'])
def test_selected_health_reports_only_recent_verified_damage_without_duplicate_stamina(hud, tmp_path, profile):
    from copy import deepcopy
    view, page, packages, server, sample = hud
    if profile == 'battle-report-emd':
        archive = tmp_path/'emd-health.zip'
        run_path(str(ROOT/'hud-presets/pack.py'))['pack'](profile, archive)
        packages.install(archive)
        packages.activate(profile)
    sample = deepcopy(sample)
    source_at = int(time()*1000)
    sequence = 0
    sample.update(matchId='health-trail', selection=1, gameClock='12:01', sampledAt=source_at)
    sample['selected'].update(hp=1000, maxHp=1000, hpPercent=100, stamina=3, maxStamina=5, regen='+9.400')
    server.telemetry = sample
    target_url = server.url + f'/hud/packages/{profile}/?health-test=1'
    view.setUrl(QUrl(target_url))
    wait_for(lambda: js(page, f"location.href === {json.dumps(target_url)} && document.readyState === 'complete' && "
        "document.querySelector('#health-bar')?.getAttribute('aria-valuenow') === '1000' && "
        "document.querySelector('#regen')?.textContent === '+9.400'"))
    def update(hp, maximum=1000, **telemetry):
        nonlocal sample, source_at, sequence
        sample = deepcopy(sample)
        # Model the Panorama sampler's actual monotonic source times. A
        # Windows resize or slow test host must not create a fictitious
        # 1.5s hole in the source data. Require a unique rendered reading
        # even if HP is unchanged so an older DOM cannot satisfy the wait.
        source_at = telemetry.pop('sampledAt', source_at + 100)
        sequence += 1
        marker = f'+{9.4 + sequence / 1000:.3f}'
        sample.update(telemetry, sampledAt=source_at)
        sample['selected'].update(hp=hp, maxHp=maximum, hpPercent=None, regen=marker)
        server.telemetry = sample
        wait_for(lambda: js(page, f"document.querySelector('#health-bar')?.getAttribute('aria-valuenow') === '{hp}' && "
            f"document.querySelector('#regen')?.textContent === {json.dumps(marker)}"))
    query = "document.querySelector('#health-bar')"
    no_trail = lambda: js(page, f"!{query}.hasAttribute('data-recent-loss')")
    assert no_trail()
    assert js(page, "document.querySelector('#stamina').getBoundingClientRect().height === 0")
    for width,height in ((1280,720),(1920,1080)):
        wait_for_viewport(view,page,width,height)
        update(1000)
        if width == 1280 and profile == 'battle-report':
            QTest.qWait(1900)  # A slow host must not invent a missing source sample.
        original = js(page, "document.querySelector('#player-details').getBoundingClientRect().height")
        update(650)
        wait_for(lambda: js(page, query + ".hasAttribute('data-recent-loss')"))
        assert js(page, query + ".style.getPropertyValue('--health-loss-from')") == '65%'
        assert js(page, query + ".style.getPropertyValue('--health-loss-to')") == '100%'
        assert js(page, "document.querySelector('#health-fill').style.width") == '65%'
        assert js(page, "document.querySelector('#health-bar').getBoundingClientRect().height") >= 14
        assert js(page, "parseFloat(getComputedStyle(document.querySelector('#health-bar'),'::before').width)>0")
        assert js(page, "document.querySelector('#player-details').getBoundingClientRect().height") == original
        QTest.qWait(150)
        assert view.grab().save(str(tmp_path/f'health-{profile}-{width}.png'))
        wait_for(no_trail)
        update(500)
        wait_for(lambda: js(page, query + ".hasAttribute('data-recent-loss')"))
        update(750)
        assert no_trail()
        assert js(page, query + ".style.getPropertyValue('--health-loss-to')") == ''
    update(500, selection=2)
    assert no_trail()
    assert js(page, query + ".style.getPropertyValue('--health-loss-to')") == ''
    update(0)
    assert no_trail()
    update(900)
    assert no_trail()
    update(800, maximum=1200)
    assert no_trail()
    update(600, maximum=1200, gameClock='11:59')
    assert no_trail()
    now = max(source_at+100, int(time()*1000))
    update(1200, maximum=1200, sampledAt=now)
    update(800, maximum=1200, sampledAt=now+2000)
    assert no_trail()
    sample = deepcopy(sample)
    sample['selected'].update(hp=None,maxHp=None,hpPercent=None)
    server.telemetry = sample
    wait_for(lambda: js(page, "document.querySelector('#health').hidden"))
    update(500, maximum=1200)
    assert no_trail()


def test_total_souls_use_exact_player_net_worth_and_hold_only_current_camera(hud):
    from copy import deepcopy
    _, page, _, server, sample = hud
    sample = deepcopy(sample)
    sample['selection'] = 1
    name = sample['selected']['player']
    sample['selected']['side'] = 3
    target = next(p for p in sample['teams'][1]['players'] if p['name'] == name)
    sample['teams'][0]['players'][0].update(name=name, souls='99k')
    target.update(souls='—', netWorth=12530)
    server.telemetry = sample
    shown = "document.querySelector('#total-souls-value').textContent.replace(/\\s/g, '')"
    wait_for(lambda: js(page, shown) == '12530')
    target.pop('netWorth')
    server.telemetry = deepcopy(sample)
    QTest.qWait(200)
    assert js(page, shown) == '12530'
    target['netWorth'] = 0
    server.telemetry = deepcopy(sample)
    wait_for(lambda: js(page, shown) == '0')
    target.pop('netWorth')
    sample['selection'] = 2
    server.telemetry = deepcopy(sample)
    wait_for(lambda: js(page, shown) == '—')


@pytest.mark.parametrize('package_id,variant', [
    ('battle-report', ''), ('battle-report', 'center-vitals'), ('deadlock-default', ''),
])
def test_independent_name_scales_and_bounded_team_logos(hud, package_id, variant, monkeypatch):
    view, page, packages, server, sample = hud
    if package_id != 'battle-report' or variant:
        path = f'/hud/packages/{package_id}/' + (f'?variant={variant}' if variant else '')
        view.setUrl(QUrl(server.url + path))
        wait_for(lambda: js(page, f"location.pathname === '/hud/packages/{package_id}/' && new URLSearchParams(location.search).get('variant') === {json.dumps(variant or None)} && document.querySelector('#player-name')?.textContent?.startsWith('Начало')"))
    # A PNG encoded by the same Qt image stack that the manager's import dialog uses.
    from base64 import b64encode
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice
    from PySide6.QtGui import QImage
    image = QImage(12, 12, QImage.Format.Format_ARGB32)
    image.fill(0xFF00FF00)
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    assert image.save(buffer, 'PNG')
    buffer.close()
    logo = 'data:image/png;base64,' + b64encode(bytes(data)).decode('ascii')
    settings = packages.settings(package_id)
    assert all(settings.get(key) == 100 for key in ('rosterNameScale', 'selectedNameScale', 'teamNameScale'))
    # Inject only the server's trusted logo fields without storing them as user-editable text settings.
    read_settings = packages.settings
    logos = {'leftLogo': logo, 'rightLogo': 'https://example.invalid/logo.png'}
    monkeypatch.setattr(packages, 'settings', lambda package, **kwargs: {**read_settings(package, **kwargs), **logos})
    alias = 'Neo'
    server.set_player_aliases({sample['selected']['player']: alias})
    selected = "#player-name"
    team = "#left-name"
    roster = ".roster .name"
    sizes_script = f"JSON.stringify([{', '.join(f'parseFloat(getComputedStyle(document.querySelector({json.dumps(selector)})).fontSize)' for selector in (selected, team, roster))}])"
    wait_for(lambda: js(page, f"document.querySelector('#player-name').textContent === {json.dumps(alias)}"))
    assert js(page, f"document.querySelector('.roster .observed .name')?.textContent === {json.dumps(alias)}") is True
    wait_for(lambda: js(page, "document.querySelector('.team.left img.team-logo')?.naturalWidth === 12"))
    assert js(page, "!!document.querySelector('.team.right img.team-logo:not([hidden])')") is False
    assert js(page, "document.querySelector('.team.left .team-emblem')?.hidden ?? true") is True
    for size in ((1280, 720), (1920, 1080), (3440, 1440)):
        view.resize(*size)
        QTest.qWait(100)
        packages.set_settings(package_id, {**settings, 'leftName': 'AAA', 'rightName': 'BBB'})
        wait_for(lambda: js(page, "getComputedStyle(document.documentElement).getPropertyValue('--selected-name-scale').trim() === '1'"))
        before = json.loads(js(page, sizes_script))
        packages.set_settings(package_id, {**settings, 'selectedNameScale': 150, 'teamNameScale': 125,
                                            'rosterNameScale': 60, 'leftName': 'AAA', 'rightName': 'BBB'})
        wait_for(lambda: js(page, "getComputedStyle(document.documentElement).getPropertyValue('--selected-name-scale').trim() === '1.5'"))
        after = json.loads(js(page, sizes_script))
        # The selected nickname obeys its independent maximum but may be
        # constrained by the fixed header height above hero/health labels.
        assert 1.2 < after[0] / before[0] <= 1.53, (before, after)
        assert all(abs(new / old - ratio) < .03 for old, new, ratio in zip(before[1:], after[1:], (1.25, .6))), (before, after)
        packages.set_settings(package_id, {**settings, 'selectedNameScale': 150, 'teamNameScale': 150,
                                            'rosterNameScale': 150, 'leftName': 'ЛЕВАЯ КОМАНДА С ОЧЕНЬ ДЛИННЫМ НАЗВАНИЕМ',
                                            'rightName': 'ПРАВАЯ КОМАНДА С ОЧЕНЬ ДЛИННЫМ НАЗВАНИЕМ'})
        wait_for(lambda: js(page, "getComputedStyle(document.documentElement).getPropertyValue('--roster-name-scale').trim() === '1.5'"))
        bounds = json.loads(js(page, """JSON.stringify([...document.querySelectorAll('.team b, .team-logo:not([hidden]), .roster .name, #player-name')].map(n => {
            const r = n.getBoundingClientRect();
            const p = n.closest('.team, .roster li, .player-identity').getBoundingClientRect();
            return {left:r.left, right:r.right, top:r.top, bottom:r.bottom, pLeft:p.left, pRight:p.right, pTop:p.top, pBottom:p.bottom};
        }))"""))
        assert all(n['left'] >= n['pLeft'] - 1 and n['right'] <= n['pRight'] + 1 and
                   n['top'] >= n['pTop'] - 1 and n['bottom'] <= n['pBottom'] + 1 for n in bounds), bounds
    logos.clear()
    packages.set_settings(package_id, settings)
    wait_for(lambda: js(page, "document.querySelector('.team.left img.team-logo')?.hidden"))
    assert js(page, "document.querySelector('.team.left img.team-logo')?.hasAttribute('src')") is False


def test_live_telemetry_inspector_preserves_expansion_and_scroll_across_updates(hud):
    from copy import deepcopy
    from PySide6.QtCore import QPoint, QPointF, Qt
    from PySide6.QtGui import QWheelEvent
    from observer_assist.hud_desktop import TelemetryInspector

    _, _, _, server, sample = hud
    sample = deepcopy(sample)
    sample['selected']['debugFields'] = {f'field{i}': i for i in range(150)}
    team = sample['teams'][0]
    for index, player in enumerate(team['players']):
        player['displayName'] = f'Player {index}'
    server.telemetry = sample
    inspector = TelemetryInspector(server.url, '/hud/packages/battle-report/?variant=telemetry', None)
    inspector.resize(900, 560)
    inspector.show()
    try:
        assert not inspector.windowFlags() & Qt.WindowType.WindowTransparentForInput
        assert not inspector.view.testAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        page = inspector.view.page()
        wait_for(lambda: js(page, "document.querySelector('#report-player [data-path=\\\"selected.debugFields.field149\\\"]') !== null"))
        # Send a real wheel event to Chromium's focus proxy, rather than
        # manipulating the page only via JavaScript.
        inspector.view.setFocus()
        target = inspector.view.focusProxy() or inspector.view
        point = QPoint(180, 160)
        wheel = QWheelEvent(QPointF(point), QPointF(target.mapToGlobal(point)), QPoint(), QPoint(0, -240),
                            Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
                            Qt.ScrollPhase.NoScrollPhase, False)
        QApplication.sendEvent(target, wheel)
        wait_for(lambda: js(page, "document.getElementById('report').scrollTop > 0"))
        geometry = js(page, """(() => {
            const report = document.getElementById('report');
            const first = document.querySelector('#report-left details');
            first.open = true;
            report.scrollTop = 350;
            return JSON.stringify([report.scrollTop, report.scrollHeight, report.clientHeight]);
        })()""")
        geometry = json.loads(geometry)
        assert geometry[0] > 0 and geometry[1] > geometry[2]
        wait_for(lambda: js(page, "!!document.querySelector('#report-left details[open] dl')"))
        updated = deepcopy(sample)
        updated['gameClock'] = '12:34'
        server.set_player_aliases({updated['teams'][0]['players'][0]['name']: 'Renamed'})
        updated['teams'][0]['players'].reverse()
        server.telemetry = updated
        wait_for(lambda: js(page, "document.querySelector('#report-match [data-path=gameClock] dd')?.textContent === '12:34'"))
        assert js(page, "document.querySelector('#report-left details[open] summary')?.textContent.startsWith('Renamed')")
        assert abs(js(page, "document.getElementById('report').scrollTop") - geometry[0]) <= 2
        server.telemetry = None
        wait_for(lambda: js(page, "!document.getElementById('report-empty').hidden"))
        server.telemetry = updated
        wait_for(lambda: js(page, "document.getElementById('report-empty').hidden"))
        assert js(page, "document.querySelector('#report-left details[open] summary')?.textContent.startsWith('Renamed')")
        assert abs(js(page, "document.getElementById('report').scrollTop") - geometry[0]) <= 2
        assert js(page, "document.querySelector('#report-player [data-path=\\\"selected.debugFields.field149\\\"]') !== null")
    finally:
        inspector.close()
        inspector.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


@pytest.mark.parametrize('package_id,variant', [
    ('battle-report-stock-8703', ''), ('deadlock-default', ''), ('battle-report', ''), ('battle-report', 'center-vitals'), ('battle-report-emd', ''),
])
def test_player_nickname_size_changes_only_that_player_and_follows_selection(hud, package_id, variant, tmp_path):
    from copy import deepcopy
    from observer_assist.tournaments import TournamentHistory, TournamentStore

    view, page, packages, server, sample = hud
    if package_id == 'battle-report-emd':
        archive = tmp_path / 'emd-nicknames.zip'
        run_path(str(ROOT / 'hud-presets/pack.py'))['pack'](package_id, archive)
        packages.install(archive)
    elif package_id == 'battle-report-stock-8703':
        archive = tmp_path / 'paper.zip'
        run_path(str(ROOT / 'hud-presets/emd-paper-111/build.py'))['build'](archive)
        packages.install(archive)
    frame = deepcopy(sample)
    frame['matchId'] = '12345'
    names = ('Ada', 'Ben')
    for team in frame['teams']:
        for index, player in enumerate(team['players']):
            player.pop('displayName', None)
            player['_accountId'] = team['side'] * 100 + index
            player['name'] = names[index] if team['side'] == 2 and index < 2 else f"P{team['side']}{index}"
    first, second = frame['teams'][0]['players'][:2]
    frame['selected'].update(player=first['name'], side=2, heroId=first.get('heroId'))
    frame['selected'].pop('displayName', None)
    with TournamentStore(tmp_path / 'size-test.sqlite') as db:
        tid = db.create('Cup')
        left, right, _ = db.import_match(tid, frame)
        a, b = db.get(tid)['teams'][0]['players'][:2]
        server.set_tournament_history(TournamentHistory(db.get(tid), left, right))
        server.publish(frame, match_id='12345')
        view.setUrl(QUrl(server.url + f'/hud/packages/{package_id}/' + (f'?variant={variant}' if variant else '')))
        wait_for(lambda: js(page, "document.querySelector('#player-name')?.textContent === 'Ada'"))
        script = """(() => {
            const roster = [...document.querySelectorAll('#left-roster .name')];
            const pick = name => roster.find(n => n.textContent === name);
            const names = [pick('Ada'), pick('Ben'), pick('P22'), document.querySelector('#player-name')];
            if (names.some(n => !n)) return null;
            return JSON.stringify(names.map(n => parseFloat(getComputedStyle(n.querySelector('.name > span') || n).fontSize)));
        })()"""
        def nickname_below(index, threshold):
            raw = js(page, script)
            values = json.loads(raw) if raw else None
            return values is not None and values[index] < threshold

        before = settled_layout_measure(page, script)
        server.set_nickname_scale_draft((tid, left, a['id'], 70))
        wait_for(lambda: nickname_below(0, before[0] * .75))
        live = settled_layout_measure(page, script)
        assert live[0] == pytest.approx(before[0] * .7, rel=.03)
        assert live[1] == pytest.approx(before[1], rel=.03)
        server.set_nickname_scale_draft(None)
        wait_for(lambda: (raw := js(page, script)) and json.loads(raw)[0] > before[0] * .95)
        db.set_player_nickname_scale(tid, left, a['id'], 60)
        db.set_player_nickname_scale(tid, left, b['id'], 140)
        server.set_tournament_history(TournamentHistory(db.get(tid), left, right))
        wait_for(lambda: nickname_below(0, before[0] * .7))
        after = settled_layout_measure(page, script)
        assert after[0] == pytest.approx(before[0] * .6, rel=.03)
        assert after[1] == pytest.approx(before[1] * 1.4, rel=.03)
        assert after[2] == pytest.approx(before[2], rel=.03)
        assert after[3] == pytest.approx(before[3] * .6, rel=.05)

        frame['selected'].update(player=second['name'], side=2, heroId=second.get('heroId'))
        server.publish(frame, match_id='12345')
        wait_for(lambda: js(page, "document.querySelector('#player-name')?.textContent === 'Ben'"))
        assert settled_layout_measure(page, script)[3] > after[3] * 1.5
        db.set_player_nickname_scale(tid, left, b['id'], 100)
        server.set_tournament_history(TournamentHistory(db.get(tid), left, right))
        wait_for(lambda: nickname_below(1, before[1] * 1.1))
        reset = settled_layout_measure(page, script)
        assert reset[1] == pytest.approx(before[1], rel=.03)
        assert reset[3] == pytest.approx(before[3], rel=.05)


def test_claims_expire_from_their_confirmed_time_and_preserve_the_full_nickname(hud):
    from copy import deepcopy
    _, page, _, server, sample = hud
    sample = deepcopy(sample)
    nickname = 'Long tournament nickname ABCDEFGHIJKLMNOPQRSTUVWXYZ'
    now = int(time() * 1000)
    sample['sampledAt'] = now
    sample['midBoss'] = {'id':'boss:claim', 'claims':[
        {'id':'claim:recent','side':2,'player':nickname,'at':now - 7400}]}
    server.telemetry = sample
    wait_for(lambda: js(page, "document.querySelector('#event-feed .hud-claim b')?.textContent"))
    assert js(page, "document.querySelector('.hud-claim b').textContent") == nickname
    assert js(page, "getComputedStyle(document.querySelector('.hud-claim b')).textOverflow") != 'ellipsis'
    # Neither repeated frames nor a frozen replay clock renew the claim.
    wait_for(lambda: js(page, "document.querySelector('.hud-claims') === null"))
    server.telemetry = {**sample, 'sampledAt': int(time() * 1000)}
    QTest.qWait(200)
    assert js(page, "document.querySelector('.hud-claims') === null")


@pytest.mark.parametrize('variant', ['', 'center-vitals'])
def test_fresh_confirmed_purchase_notice_is_above_player_panel_not_history(hud, variant):
    from copy import deepcopy
    view, page, packages, server, sample = hud
    if variant:
        view.setUrl(QUrl(server.url + '/hud/packages/battle-report/?variant=' + variant))
        wait_for(lambda: js(page, "location.search.includes('center-vitals') && !!document.querySelector('#player-name')?.textContent"))
    sample = deepcopy(sample)
    settings = packages.settings('battle-report')
    packages.set_settings('battle-report', {**settings,'showPurchaseHistory':False,'showItemPurchases':True})
    sample['selected']['purchaseHistory'] = [{'id':'old','name':'Extra Health','gameSeconds':698}]
    server.telemetry = sample
    QTest.qWait(150)
    purchase = {'id':'recent','name':'Extra Spirit','gameSeconds':715}
    sample['selected']['purchaseHistory'].append(purchase)
    sample['gameClock'] = '12:01'
    server.telemetry = deepcopy(sample)
    wait_for(lambda: js(page, "!document.querySelector('#purchase').hidden"))
    assert js(page, "document.querySelector('#purchase-name').textContent") == 'Extra Spirit'
    assert js(page, "document.querySelector('#purchase-history').hidden")
    assert js(page, "document.querySelector('#purchase').getBoundingClientRect().bottom < document.querySelector('#player-name').getBoundingClientRect().top")
    assert abs(js(page, "document.querySelector('#purchase').getBoundingClientRect().left-document.querySelector('#player-details').getBoundingClientRect().left")) <= 2
    # Switching away hides the old notification, and switching back cannot replay it.
    switched = deepcopy(sample)
    switched['selected']['player'] = next(p['name'] for t in switched['teams'] for p in t['players'] if p['name'] != sample['selected']['player'])
    switched['selected']['purchaseHistory'] = []
    server.telemetry = switched
    wait_for(lambda: js(page, "document.querySelector('#purchase').hidden"))
    server.telemetry = sample
    QTest.qWait(200)
    assert js(page, "document.querySelector('#purchase').hidden")


def test_adaptive_names_keep_realistic_long_nicknames_visible_at_720p(hud):
    view, page, packages, server, sample = hud
    view.resize(1280, 720)
    long_name = 'ЛунныйРыцарьЗеро'
    team_name = 'Турнирная команда Аврора'
    server.set_player_aliases({sample['selected']['player']: long_name})
    settings = packages.settings('battle-report')
    packages.set_settings('battle-report', {**settings, 'rosterNameScale': 150, 'selectedNameScale': 150,
                                            'teamNameScale': 150, 'leftName': team_name})
    wait_for(lambda: js(page, f"document.querySelector('.roster .observed .name')?.textContent === {json.dumps(long_name)} && document.querySelector('#left-name')?.textContent === {json.dumps(team_name)}"))
    QTest.qWait(100)
    sizes = json.loads(js(page, """JSON.stringify(['.roster .observed .name', '#player-name', '#left-name'].map(selector => {
        const n = document.querySelector(selector);
        return {text:n.textContent, title:n.title, font:parseFloat(getComputedStyle(n).fontSize),
                width:n.clientWidth, contentWidth:n.scrollWidth, height:n.clientHeight, contentHeight:n.scrollHeight};
    }))"""))
    assert sizes[0]['title'] == sizes[1]['title'] == long_name
    assert sizes[2]['title'] == team_name
    assert all(n['font'] >= 8 and n['contentWidth'] <= n['width'] + 1 and
               n['contentHeight'] <= n['height'] + 1 for n in sizes), sizes


def test_insecure_souls_persist_through_partial_frame_but_clear_on_camera_change(hud):
    from copy import deepcopy
    _, page, _, server, sample = hud
    sample = deepcopy(sample)
    sample['selection'] = 1
    sample['selected']['insecureSouls'] = 986
    server.telemetry = sample
    wait_for(lambda: js(page, "!document.querySelector('#insecure').hidden && document.querySelector('#insecure-value').textContent === '986'"))
    next_frame = deepcopy(sample)
    del next_frame['selected']['insecureSouls']
    server.telemetry = next_frame
    QTest.qWait(200)
    assert js(page, "!document.querySelector('#insecure').hidden && document.querySelector('#insecure-value').textContent === '986'")
    next_frame['selected']['insecureSouls'] = 0
    server.telemetry = deepcopy(next_frame)
    wait_for(lambda: js(page, "document.querySelector('#insecure-value').textContent === '0'"))
    del next_frame['selected']['insecureSouls']
    next_frame['selection'] = 2
    server.telemetry = next_frame
    wait_for(lambda: js(page, "document.querySelector('#insecure').hidden"))


@pytest.mark.parametrize('package_id,variant', [
    ('battle-report', ''), ('battle-report', 'center-vitals'), ('deadlock-default', ''),
])
def test_segmented_series_and_high_resolution_inner_logos(hud, package_id, variant, monkeypatch):
    from base64 import b64encode
    import random
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice
    from PySide6.QtGui import QImage

    view, page, packages, server, sample = hud
    path = f'/hud/packages/{package_id}/' + (f'?variant={variant}' if variant else '')
    if package_id != 'battle-report' or variant:
        view.setUrl(QUrl(server.url + path))
        wait_for(lambda: js(page, f"location.pathname === '/hud/packages/{package_id}/' && document.querySelector('#left-name')?.textContent !== ''"))

    # Real noisy 512px PNG exercises the new bounded data-URI limit, not only
    # natural dimensions of a tiny solid-color compressed image.
    pixels = random.Random(73).randbytes(512 * 512 * 3)
    image = QImage(pixels, 512, 512, 512 * 3, QImage.Format.Format_RGB888)
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    assert image.save(buffer, 'PNG')
    buffer.close()
    logo = 'data:image/png;base64,' + b64encode(bytes(data)).decode('ascii')
    assert 66000 < len(logo) < 1572886
    read_settings = packages.settings
    monkeypatch.setattr(packages, 'settings', lambda package, **kwargs: {
        **read_settings(package, **kwargs), 'leftLogo': logo, 'rightLogo': logo})
    settings = read_settings(package_id)
    packages.set_settings(package_id, {**settings, 'leftName': 'COLLECTIVE', 'rightName': 'SAPPHIRE'})
    for best_of, left, right in ((1, 0, 0), (2, 1, 1), (3, 1, 1), (3, 2, 1), (5, 2, 1), (7, 3, 3), (9, 4, 3)):
        server.set_series(best_of, left, right)
        wait_for(lambda: js(page, f"""(() => {{
            const bars = [...document.querySelectorAll('.team-series:not([hidden])')];
            return bars.length === 2 &&
                bars.every(el => el.querySelectorAll('.series-segment').length === {best_of // 2 + 1}) &&
                bars[0].querySelectorAll('.series-segment[data-won]').length === {left} &&
                bars[1].querySelectorAll('.series-segment[data-won]').length === {right};
        }})()"""))
    assert js(page, "getComputedStyle(document.querySelector('#series')).display === 'none'") is True
    wait_for(lambda: js(page, "[...document.querySelectorAll('.team-logo')].length === 2 && [...document.querySelectorAll('.team-logo')].every(n => n.naturalWidth === 512)"))
    for width, height in ((1280, 720), (1920, 1080), (3440, 1440)):
        view.resize(width, height)
        QTest.qWait(60)
        results = json.loads(js(page, """JSON.stringify([...document.querySelectorAll('.team')].map(team => {
            const plate = team.getBoundingClientRect(), name = team.querySelector('b').getBoundingClientRect(),
                logo = team.querySelector('.team-logo').getBoundingClientRect(), bar = team.querySelector('.team-series').getBoundingClientRect();
            const canvas = r => r.left >= plate.left - 1 && r.right <= plate.right + 1 && r.top >= plate.top - 1 && r.bottom <= plate.bottom + 1;
            const won = team.querySelector('.series-segment[data-won]');
            const accent = getComputedStyle(team).getPropertyValue('--accent').trim();
            const firstRoster = document.querySelector('.roster.' + (team.classList.contains('left') ? 'left' : 'right')).getBoundingClientRect();
            return {width:plate.width, name:canvas(name), logo:canvas(logo), bar:canvas(bar),
              below:bar.top >= Math.max(name.bottom, logo.bottom) - 1,
              innerLogo:team.classList.contains('left') ? logo.left >= name.right - 1 : logo.right <= name.left + 1,
              positive:[...team.querySelectorAll('.series-segment')].every(n => n.getBoundingClientRect().width > 0),
              fill:!!won && getComputedStyle(won).backgroundColor !== getComputedStyle(team.querySelector('.series-segment:not([data-won])')).backgroundColor,
              noRosterOverlap:bar.bottom <= firstRoster.top + 1 || plate.right <= firstRoster.left + 1 || plate.left >= firstRoster.right - 1};
        }))"""))
        assert len(results) == 2 and all(all(v for k, v in row.items() if k != 'width') for row in results), results

    # Hiding the series must leave the names and artwork intact.
    packages.set_settings(package_id, {**settings, 'showSeries': False})
    server.telemetry = {**sample, 'gameClock': '12:09'}
    wait_for(lambda: js(page, "[...document.querySelectorAll('.team-series')].every(n => n.hidden)"))
    assert js(page, "[...document.querySelectorAll('.team-logo')].every(n => !n.hidden)") is True


@pytest.mark.parametrize('version,copy_stock', [('1.7.3', False), ('1.12.0', True)])
def test_legacy_stock_archives_render_the_graphic_series_after_upgrade(hud, tmp_path, version, copy_stock):
    from zipfile import ZIP_DEFLATED, ZipFile

    view, page, packages, server, _ = hud
    # Exact released historical sources; all remaining fonts, icons, assets
    # and scripts are byte-identical to the current packed HUD.
    fixture = ROOT / 'tests/fixtures' / f'battle-report-{version}-sources.zip'
    old_zip = tmp_path / f'old-{version}.zip'
    with ZipFile(packages.get('battle-report').path) as base, ZipFile(fixture) as legacy, \
            ZipFile(old_zip, 'w', compression=ZIP_DEFLATED) as target:
        for name in base.namelist():
            target.writestr(name, legacy.read(name) if name in legacy.namelist() else base.read(name))
    package = (packages.install_stock_battle_report(old_zip) if copy_stock else packages.install(old_zip))
    original = package.path.read_bytes()
    packages.activate(package.id)
    packages.set_settings(package.id, {'leftName': 'COLLECTIVE', 'rightName': 'CHALLENGERS',
                                       'leftColor': '#26abcc', 'rightColor': '#f0b359', 'showSeries': True})
    assert package.version == '1.15.0'
    assert package.path.read_bytes() == original
    assert packages.active()['id'] == package.id
    server.set_series(3, 2, 0)
    loaded = []
    view.loadFinished.connect(loaded.append)
    view.setUrl(QUrl(server.url + f'/hud/packages/{package.id}/'))
    wait_for(lambda: loaded)
    view.loadFinished.disconnect(loaded.append)
    assert loaded[-1]
    wait_for(lambda: js(page, """(() => {
        const bars = [...document.querySelectorAll('.team-series:not([hidden])')];
        return bars.length === 2 && bars.every(b => b.getBoundingClientRect().height > 0)
          && bars.every(b => b.querySelectorAll('.series-segment').length === 2)
          && bars[0].querySelectorAll('.series-segment[data-won]').length === 2
          && bars[1].querySelectorAll('.series-segment[data-won]').length === 0;
    })()"""))
    assert js(page, "getComputedStyle(document.querySelector('#series')).display === 'none'") is True
    assert js(page, "getComputedStyle(document.querySelector('.left .series-segment[data-won]')).backgroundColor") == 'rgb(38, 171, 204)'
    assert view.grab().save(str(tmp_path / f'legacy-{version}-graphic-series.png'))


@pytest.mark.parametrize('package_id,expect_graphic', [('battle-report', True), ('custom-live-layout', False)])
def test_compatible_legacy_dom_uses_graphic_series_without_replacing_custom_source(hud, tmp_path, package_id, expect_graphic):
    from zipfile import ZIP_DEFLATED, ZipFile

    view, page, packages, server, _ = hud
    fixture = ROOT / 'tests/fixtures/battle-report-1.12.0-sources.zip'
    source = tmp_path / f'{package_id}.zip'
    custom_rule = b'\n/* operator layout */\n.team { border-top-width: 3px; }\n'
    with ZipFile(packages.get('battle-report').path) as base, ZipFile(fixture) as legacy, \
            ZipFile(source, 'w', compression=ZIP_DEFLATED) as target:
        for name in base.namelist():
            value = legacy.read(name) if name in legacy.namelist() else base.read(name)
            if name == 'overlay.css':
                value += custom_rule
            elif name == 'index.html':
                value = value.replace(b'<header class="matchbar">', b'<header class="matchbar" data-operator-edit>')
            elif name == 'hud.json':
                value = json.dumps({**json.loads(value), 'id': package_id}).encode()
            elif package_id != 'battle-report' and name in ('overlay.js', 'broadcast.css', 'signals.js'):
                # Use the current shared renderer also for the unrelated custom
                # HUD; its identical DOM must not be opted into the new style.
                value = base.read(name)
            target.writestr(name, value)
    package = packages.install(source)
    assert not package.stock_center_vitals
    assert package.version == '1.12.0'
    assert packages.asset(package.id, 'overlay.css').endswith(custom_rule)
    assert b'data-operator-edit' in packages.asset(package.id, 'index.html')
    packages.activate(package.id)
    server.set_series(3, 2, 0)
    loaded = []
    view.loadFinished.connect(loaded.append)
    view.setUrl(QUrl(server.url + f'/hud/packages/{package.id}/'))
    wait_for(lambda: loaded)
    view.loadFinished.disconnect(loaded.append)
    assert loaded[-1]
    if expect_graphic:
        wait_for(lambda: js(page, """document.querySelector('.matchbar[data-legacy-team-plates][data-operator-edit]') !== null
            && document.querySelectorAll('.team-series:not([hidden]) .series-segment').length === 4
            && document.querySelectorAll('.team-series:not([hidden]) .series-segment[data-won]').length === 2
            && document.querySelector('#series').hidden"""))
        assert js(page, "[...document.querySelectorAll('.series-segment')].every(e => e.getBoundingClientRect().width > 0 && e.getBoundingClientRect().height > 0)") is True
        assert view.grab().save(str(tmp_path / 'legacy-custom-graphic-series.png'))
    else:
        wait_for(lambda: js(page, "!document.querySelector('#series')?.hidden && document.querySelector('#series')?.textContent === 'BO3 · 2–0'"))
        assert js(page, "document.querySelector('.matchbar[data-team-plates]') === null") is True


def test_live_overlay_does_not_blink_during_repeated_short_panorama_gaps(hud, tmp_path, monkeypatch):
    """Exercise the real reader/server/Chromium chain, not just DOM helpers."""
    import observer_assist.panorama_health as health
    from observer_assist.panorama_health import PanoramaHealthLog

    _, page, _, server, sample = hud
    now = [100.0]
    monkeypatch.setattr(health.time, 'monotonic', lambda: now[0])
    path = tmp_path / 'console.log'
    path.touch()
    reader = PanoramaHealthLog(path)

    def append(kind, **fields):
        packet = dict(version=1, kind=kind, stream='stable-match', **fields)
        with path.open('a', encoding='utf-8') as log:
            log.write('[DOA-TELEMETRY] ' + json.dumps(packet) + '\n')
        reader.poll()

    def publish():
        reader.poll()
        server.publish(reader.telemetry(), match_id='123')

    def send_live(clock):
        append('roster', gameClock=clock, teams=sample['teams'],
               midBossTimer='1:05', midBossRespawnAt=785)
        append('frame', gameClock=clock, selection=1, selected=sample['selected'])
        publish()
        wait_for(lambda: js(page, f"document.querySelector('#clock').textContent === '{clock}'"))
        assert js(page, "!document.querySelector('#hud').hidden && !document.querySelector('#player').hidden")

    send_live('12:00')
    for clock in ('12:03', '12:06', '12:09'):
        for elapsed in (0.75, 0.65, 0.65):
            now[0] += elapsed
            # Objective heartbeats are not a replacement for a full roster/frame.
            append('midboss', midBoss=None)
            publish()
            QTest.qWait(100)
            assert js(page, "!document.querySelector('#hud').hidden && !document.querySelector('#player').hidden && document.querySelectorAll('.roster li').length === 12")
        now[0] += .15
        send_live(clock)

    # A sustained outage is not an excuse to keep showing stale match data.
    now[0] += 3.2
    publish()
    wait_for(lambda: js(page, "document.querySelector('#hud').hidden"))
    send_live('12:13')

    # A genuine game exit must still remove the overlay immediately.
    with path.open('a', encoding='utf-8') as log:
        log.write('[HostStateManager] Host activate: Loading (dl_hideout)\n')
    reader.poll()
    server.publish(reader.telemetry(), match_id=None)
    wait_for(lambda: js(page, "document.querySelector('#hud').hidden"))


def test_active_overlay_retains_rendered_iframe_on_repeated_metadata_failures(hud, monkeypatch):
    _, page, _, server, sample = hud
    page.setUrl(QUrl(server.url + '/hud/?package=battle-report&desktop=1'))
    ready = """(() => {
        const frame = document.querySelector('#overlay');
        return !!(frame && !frame.hidden && frame.contentDocument?.querySelector('#clock')?.textContent === '12:00');
    })()"""
    wait_for(lambda: js(page, ready))
    assert js(page, "(window.testLiveFrame = document.querySelector('#overlay')) !== null")
    route = server._route
    failing = [True]
    failures = [0]

    def flaky(address):
        if failing[0] and address.path == '/api/v1/huds/active':
            failures[0] += 1
            return None
        return route(address)

    monkeypatch.setattr(server, '_route', flaky)
    wait_for(lambda: failures[0] >= 3)
    assert js(page, ready)
    assert js(page, "document.querySelector('#overlay') === window.testLiveFrame")
    failing[0] = False
    server.telemetry = {**sample, 'gameClock': '12:30'}
    wait_for(lambda: js(page, """(() => {
        const frame = document.querySelector('#overlay');
        return frame === window.testLiveFrame && !frame.hidden &&
            frame.contentDocument?.querySelector('#clock')?.textContent === '12:30';
    })()"""))


def test_emd_live_hud_has_themed_blocks_and_preserves_data_and_visibility(hud, tmp_path):
    view, page, packages, server, _ = hud
    expected = js(page, "JSON.stringify(['#clock','#left-worth','#right-worth','#player-name'].map(s=>document.querySelector(s).textContent))")
    archive = tmp_path / 'emd.zip'
    run_path(str(ROOT / 'hud-presets/pack.py'))['pack']('battle-report-emd', archive)
    emd = packages.install(archive)
    packages.activate(emd.id)
    view.setUrl(QUrl(server.url + '/hud/packages/battle-report-emd/'))
    wait_for(lambda: js(page, "document.title === 'EMD.ONE' && document.querySelector('#player-name')?.textContent?.startsWith('Начало')"))
    assert js(page, "JSON.stringify(['#clock','#left-worth','#right-worth','#player-name'].map(s=>document.querySelector(s).textContent))") == expected
    assert js(page, "Array.from(document.styleSheets).some(s=>s.href?.endsWith('/emd.css') && s.cssRules.length>0)")
    assert js(page, """(() => {const paint=getComputedStyle(document.querySelector('.team.left'));
        return paint.backgroundColor === 'rgb(25, 36, 39)' &&
            paint.backgroundImage.includes('linear-gradient') &&
            !paint.backgroundImage.includes('repeating-') && !paint.backgroundImage.includes('radial-gradient');
    })()""")
    assert js(page, "getComputedStyle(document.documentElement).getPropertyValue('--left').trim()") == '#8b38d5'
    settings = packages.settings(emd.id)
    settings.update(showPlayerCard=False, leftColor='#123456')
    packages.set_settings(emd.id, settings)
    wait_for(lambda: js(page, "getComputedStyle(document.querySelector('#player-details')).display === 'none'"))
    assert js(page, "getComputedStyle(document.documentElement).getPropertyValue('--left').trim()") == '#123456'
    # Switching back does not affect the existing Battle Report profile.
    packages.activate('battle-report')
    view.setUrl(QUrl(server.url + '/hud/packages/battle-report/'))
    wait_for(lambda: js(page, "document.title !== 'EMD.ONE' && document.querySelector('#player-name')?.textContent?.startsWith('Начало')"))
    assert js(page, "getComputedStyle(document.querySelector('#player-details')).display !== 'none'")


@pytest.mark.parametrize('variant', ['scoreboard', 'player', 'telemetry', 'minimap', 'center-vitals'])
def test_emd_variants_keep_battle_report_layout_and_all_named_views(hud, variant, tmp_path):
    view, page, packages, server, _ = hud
    archive = tmp_path / 'emd.zip'
    run_path(str(ROOT / 'hud-presets/pack.py'))['pack']('battle-report-emd', archive)
    emd = packages.install(archive)
    packages.activate(emd.id)
    view.setUrl(QUrl(server.url + '/hud/packages/battle-report-emd/?preview=1&variant=' + variant))
    wait_for(lambda: js(page, "document.title === 'EMD.ONE'"))
    ready = {
        'scoreboard': "!document.querySelector('#scoreboard').hidden && document.querySelector('#clock').textContent !== '—'",
        'player': "!document.querySelector('#player').hidden && document.querySelector('#player-name').textContent.length > 0",
        'telemetry': "!document.querySelector('#report').hidden && document.querySelectorAll('#report-match dl>div').length > 0",
        'minimap': "!document.querySelector('#custom-minimap').hidden",
        'center-vitals': "!document.querySelector('#player').hidden && !!document.querySelector('.vitals-dock #health')",
    }[variant]
    wait_for(lambda: js(page, ready))
    assert js(page, "Array.from(document.styleSheets).some(s => s.href?.endsWith('/emd.css') && s.cssRules.length > 0)")
    if variant == 'scoreboard':
        assert js(page, "document.querySelector('#player').hidden")
    elif variant == 'player':
        assert js(page, "document.querySelector('#scoreboard').hidden")
    elif variant in ('telemetry', 'minimap'):
        assert js(page, "document.querySelector('#hud').hidden")
    assert js(page, "getComputedStyle(document.body).backgroundColor") == 'rgba(0, 0, 0, 0)'


@pytest.mark.parametrize('package_id', ['deadlock-default', 'battle-report', 'battle-report-emd'])
def test_team_logo_scale_preserves_both_team_labels_and_series(hud, package_id, tmp_path, monkeypatch):
    from base64 import b64encode
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice
    from PySide6.QtGui import QImage

    view, page, packages, server, _ = hud
    if package_id == 'battle-report-emd':
        archive = tmp_path / 'emd.zip'
        run_path(str(ROOT / 'hud-presets/pack.py'))['pack'](package_id, archive)
        packages.install(archive)
    packages.activate(package_id)
    loaded = []
    page.loadFinished.connect(loaded.append)
    view.setUrl(QUrl(server.url + f'/hud/packages/{package_id}/'))
    wait_for(lambda: loaded and loaded[-1])
    wait_for(lambda: js(page, f"location.pathname === '/hud/packages/{package_id}/' && document.querySelector('#player-name')?.textContent?.startsWith('Начало')"))
    image = QImage(96, 96, QImage.Format.Format_ARGB32)
    image.fill(0xFF96DAEC)
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    assert image.save(buffer, 'PNG')
    buffer.close()
    logo = 'data:image/png;base64,' + b64encode(bytes(data)).decode('ascii')
    read_settings = packages.settings
    monkeypatch.setattr(packages, 'settings', lambda package, **kwargs: {**read_settings(package, **kwargs), 'leftLogo': logo, 'rightLogo': logo})
    settings = read_settings(package_id)
    assert settings['teamLogoScale'] == 100
    settings.update(leftName='COLLECTIVE', rightName='CHALLENGERS', teamNameScale=150, showSeries=True)
    server.set_series(3, 2, 0)
    measure = """JSON.stringify([...document.querySelectorAll('[data-team-plates] .team')].map(t => {
        const plate = t.getBoundingClientRect(), n = t.querySelector('b').getBoundingClientRect(),
          l = t.querySelector('img.team-logo').getBoundingClientRect(), s = t.querySelector('.team-series').getBoundingClientRect();
        return {size:parseFloat(getComputedStyle(t.querySelector('img.team-logo')).width),
            inside: l.left >= plate.left - 1 && l.right <= plate.right + 1 && n.left >= plate.left - 1 && n.right <= plate.right + 1,
            nameWidth:n.width, intersects: l.left < n.right - 1 && l.right > n.left + 1,
            above:s.top >= Math.max(n.bottom, l.bottom) - 1, segments:t.querySelector('.team-series').childElementCount};
    }))"""
    for viewport in ((1280, 720), (1920, 1080), (3440, 1440)):
        wait_for_viewport(view, page, *viewport)
        widths = []
        for scale in (50, 100, 180):
            packages.set_settings(package_id, {**settings, 'teamLogoScale': scale})
            wait_for(lambda: js(page, f"getComputedStyle(document.documentElement).getPropertyValue('--team-logo-scale').trim() === {json.dumps(str(scale / 100).removesuffix('.0'))} && document.querySelectorAll('img.team-logo:not([hidden])').length === 2 && document.querySelectorAll('.team-series .series-segment').length === 4"))
            results = settled_layout_measure(page, measure)
            assert len(results) == 2
            assert all(r['inside'] and not r['intersects'] and r['above'] and r['nameWidth'] >= 35 and r['segments'] == 2 for r in results), (viewport, scale, results)
            widths.append([r['size'] for r in results])
        assert all(a < b < c for a,b,c in zip(*widths)), (viewport, widths)
        assert all(c >= b * 1.2 for b,c in zip(widths[1], widths[2])), (viewport, widths)


@pytest.mark.parametrize('native', [False, True])
def test_forecast_and_towers_have_visible_gap_only_when_both_present(hud, native):
    from copy import deepcopy
    view, page, packages, server, sample = hud
    sample = deepcopy(sample)
    for team in sample['teams']:
        team['structures'] = {'guardians': [True, True, False], 'walkers': [True, True, True]}
    sample.update(nativeObjectivesVisible=native, winEstimate={'left': 60, 'right': 40, 'method': 'heuristic'})
    if native:
        view.setUrl(QUrl(server.url + '/hud/packages/battle-report/?desktop=1'))
        wait_for(lambda: js(page, "new URLSearchParams(location.search).has('desktop') && document.querySelector('#player-name')?.textContent?.startsWith('Начало')"))
    server.telemetry = sample
    # attach() deliberately hides the parent until its dynamic stylesheet
    # loads; the unpainted children themselves are not yet hidden. Wait for
    # the actual visible layout, not simply the initial child attributes.
    ready = f"""(() => {{
        const root = document.querySelector('.hud-live-extras');
        const outlook = document.querySelector('.hud-outlook');
        const towers = document.querySelector('.hud-structures');
        return root && !root.hidden && outlook && !outlook.hidden && towers && !towers.hidden
          && outlook.querySelector('.hud-outlook-row') !== null
          && getComputedStyle(towers).visibility === 'visible' &&
          towers.querySelectorAll('.hud-tower').length === 16
          && [root, outlook, towers].every(el => el.getBoundingClientRect().height > 0);
    }})()"""
    wait_for(lambda: js(page, ready))
    for viewport in ((1280,720), (1920,1080)):
        view.resize(*viewport)
        wait_for(lambda: js(page, f"innerWidth === {viewport[0]} && innerHeight === {viewport[1]} && {ready}"))
        spacing = js(page, "document.querySelector('.hud-structures').getBoundingClientRect().top - document.querySelector('.hud-outlook').getBoundingClientRect().bottom")
        assert js(page, "document.querySelector('.hud-live-extras').firstElementChild.classList.contains('hud-outlook')")
        assert spacing >= 6, (native, viewport, spacing)
    settings = packages.settings('battle-report')
    packages.set_settings('battle-report', {**settings, 'showStructures': False})
    wait_for(lambda: js(page, "document.querySelector('.hud-structures').hidden"))
    assert js(page, "getComputedStyle(document.querySelector('.hud-structures')).marginTop") == '0px'
    packages.set_settings('battle-report', {**settings, 'showStructures': True, 'showWinEstimate': False})
    wait_for(lambda: js(page, "document.querySelector('.hud-outlook').hidden && !document.querySelector('.hud-structures').hidden"))
    assert js(page, "getComputedStyle(document.querySelector('.hud-structures')).marginTop") == '0px'


def test_killfeed_order_stays_stable_when_packets_shuffle_and_rejuvenator_is_one_card(hud):
    from copy import deepcopy
    _, page, _, server, sample = hud
    sample = deepcopy(sample)
    now = int(time()*1000)
    sample.update(gameClock='12:01', sampledAt=now, matchId='chronology')
    native_a = {'id':'native:feed:9','kind':'kill','at':now-300,'gameClock':'12:00','actor':'A','actorSide':2,'target':'B','targetSide':3}
    native_b = {**native_a,'id':'native:feed:10','actor':'C','target':'D'}
    relay = {**native_a,'id':'relay:kill:1:0','at':now-500,'gameSeconds':720.5,'actor':'E','target':'F'}
    late = {**relay,'id':'late:kill:1:0','at':now-1800,'gameSeconds':719.2}
    ids = "JSON.stringify([...document.querySelectorAll('#event-feed > li')].map(row => row.dataset.eventId))"
    expected = [relay['id'],native_b['id'],native_a['id']]
    sample['events'] = [native_a,native_b,relay]
    server.telemetry = deepcopy(sample)
    wait_for(lambda: json.loads(js(page,ids)) == expected)
    sample['events'] = [native_b,{**relay,'at':now+300},native_a,native_b]
    server.telemetry = deepcopy(sample)
    QTest.qWait(250)
    assert json.loads(js(page,ids)) == expected
    sample['midBoss'] = {'id':'boss:m','claims':[
        {'id':'claim:2','side':3,'player':'Y','at':now-200},
        {'id':'claim:1','side':2,'player':'X','at':now-250}]}
    sample['events'] = [late,native_a,relay,native_b]
    server.telemetry = deepcopy(sample)
    final = ['rejuvenator-group:claim:2',*expected,late['id']]
    wait_for(lambda: json.loads(js(page,ids)) == final)
    assert js(page,"document.querySelectorAll('#event-feed .hud-claims').length") == 1
    assert json.loads(js(page,"JSON.stringify([...document.querySelectorAll('#event-feed .hud-claim b')].map(x=>x.textContent))")) == ['X','Y']
    sample['midBoss']['claims'].reverse()
    sample['events'].reverse()
    server.telemetry = deepcopy(sample)
    QTest.qWait(250)
    assert json.loads(js(page,ids)) == final


@pytest.mark.parametrize('package_id', ['battle-report','battle-report-emd'])
@pytest.mark.parametrize('variant', ['', 'center-vitals'])
def test_shields_use_circular_icons_and_keep_values_in_both_player_layouts(hud, package_id, variant, tmp_path):
    view, page, packages, server, _ = hud
    if package_id == 'battle-report-emd':
        archive = tmp_path / 'emd-shields.zip'
        run_path(str(ROOT / 'hud-presets/pack.py'))['pack'](package_id, archive)
        packages.install(archive)
    packages.activate(package_id)
    settings = packages.settings(package_id)
    settings['showProtection'] = True
    packages.set_settings(package_id, settings)
    view.setUrl(QUrl(server.url + f'/hud/packages/{package_id}/?preview=1&variant={variant}'))
    wait_for(lambda: js(page, """!document.querySelector('#shield-status')?.hidden &&
        document.querySelectorAll('#shield-status > div').length === 2 &&
        Array.from(document.styleSheets).some(s => s.href?.endsWith('hud-match-extras.css'))"""))
    if variant:
        assert js(page, "!!document.querySelector('.vitals-dock #health')")
    for width, height in ((1280, 720), (1920, 1080)):
        view.resize(width, height)
        QTest.qWait(60)
        measure = json.loads(js(page, """JSON.stringify((() => {
            const root = document.querySelector('#shield-status'), bounds = document.querySelector('#health-effects').getBoundingClientRect();
            return Array.from(root.children).map(row => {
                const ring = row.querySelector('dt'), num = row.querySelector('dd');
                const r = ring.getBoundingClientRect(), n = num.getBoundingClientRect();
                return {above:bounds.bottom<=document.getElementById('health-bar').getBoundingClientRect().top+1 && !document.querySelector('#health').contains(root),
                    key: row.dataset.shield, radius:getComputedStyle(ring).borderRadius,
                    color:getComputedStyle(ring).color, width:r.width, height:r.height,
                    text:num.textContent, label:ring.getAttribute('aria-label'),
                    transparent:getComputedStyle(root).backgroundColor === 'rgba(0, 0, 0, 0)' &&
                        getComputedStyle(root).backgroundImage === 'none',
                    fit:n.top >= r.bottom - 1 && r.left >= bounds.left - 1 &&
                        n.right <= bounds.right+1 && n.bottom <= bounds.bottom+1 &&
                        r.bottom <= bounds.bottom+1};
            });
        })())"""))
        assert {row['key']: row['text'] for row in measure} == {'bulletShield':'190','techShield':'125'}
        assert measure[0]['color'] != measure[1]['color']
        assert all(row['radius'] == '50%' and row['width'] >= 18 and
                   abs(row['width'] - row['height']) <= 1 and row['fit'] and
                   row['transparent'] and row['above'] and row['label'] for row in measure), measure
    settings['showProtection'] = False
    packages.set_settings(package_id, settings)
    wait_for(lambda: js(page, "document.querySelector('#shield-status').hidden && getComputedStyle(document.querySelector('#shield-status')).display === 'none'"))


@pytest.mark.parametrize('profile', ['battle-report', 'battle-report-emd', 'battle-report-stock'])
def test_battle_team_plates_reach_safe_edges_without_moving_rosters(hud, profile, tmp_path):
    view, page, packages, server, _ = hud
    if profile == 'battle-report-emd':
        archive = tmp_path / 'edge-emd.zip'
        run_path(str(ROOT / 'hud-presets/pack.py'))['pack'](profile, archive)
        packages.install(archive)
    elif profile == 'battle-report-stock':
        legacy = ROOT / 'tests' / 'fixtures' / 'battle-report-1.14.0-sources.zip'
        assert packages.install_stock_battle_report(legacy).id == profile
    packages.activate(profile)
    server.set_series(3, 1, 2)
    # The fixture's stock profile is already loaded. Its old DOM can match
    # the series predicate while the explicit same-URL navigation is pending.
    loaded = []
    page.loadFinished.connect(loaded.append)
    view.setUrl(QUrl(server.url + f'/hud/packages/{profile}/'))
    wait_for(lambda: loaded and loaded[-1])
    wait_for(lambda: js(page, f"location.pathname === '/hud/packages/{profile}/' && " +
        """document.querySelectorAll('[data-team-plates] .team .series-segment').length === 4
        && Array.from(document.styleSheets).some(s=>s.href?.endsWith('hud-match-extras.css'))"""))
    for width, height in ((1280,720), (1920,1080), (3440,1440)):
        wait_for_viewport(view, page, width, height)
        measure = settled_layout_measure(page, """JSON.stringify((() => {
            const box = selector => document.querySelector(selector).getBoundingClientRect();
            const board = box('.scoreboard'), left = box('.team.left'), right = box('.team.right');
            const leftRoster = box('#left-roster'), rightRoster = box('#right-roster');
            const seal = box('.match-seal');
            const gap = parseFloat(getComputedStyle(document.querySelector('.scoreboard')).columnGap);
            const barInside = [...document.querySelectorAll('[data-team-plates] .team')].every(team => {
                const plate = team.getBoundingClientRect(), series = team.querySelector('.team-series').getBoundingClientRect();
                return series.left >= plate.left && series.right <= plate.right && series.height > 0;
            });
            return {leftEdge:left.left,rightEdge:innerWidth-right.right,
                leftWidth:left.width,rightWidth:right.width, boardWidth:board.width/innerWidth,
                innerGaps:[leftRoster.left-left.right, seal.left-leftRoster.right,
                    rightRoster.left-seal.right, right.left-rightRoster.right],
                gap, barInside};
        })())""")
        assert 5 <= measure['leftEdge'] <= 15 and 5 <= measure['rightEdge'] <= 15, (width, measure)
        assert abs(measure['leftEdge']-measure['rightEdge']) <= 1
        assert abs(measure['leftWidth']-measure['rightWidth']) <= 1
        assert abs(measure['boardWidth']-.96041667) <= .001
        assert all(abs(g-measure['gap']) <= 1 for g in measure['innerGaps']), (width, measure)
        assert measure['barInside']


@pytest.mark.parametrize('variant', ['', 'center-vitals', 'telemetry'])
def test_emd_paint_layer_preserves_stock_geometry_and_font_metrics(hud, variant, tmp_path):
    view, page, packages, server, _ = hud
    archive = tmp_path / 'emd-geometry.zip'
    run_path(str(ROOT / 'hud-presets/pack.py'))['pack']('battle-report-emd', archive)
    emd = packages.install(archive)
    packages.activate(emd.id)
    view.setUrl(QUrl(server.url + '/hud/packages/battle-report-emd/?preview=1&variant=' + variant))
    wait_for(lambda: js(page, "document.title === 'EMD.ONE' && "
        "Array.from(document.styleSheets).some(s=>s.href?.endsWith('/emd.css')) && " +
        ("!document.querySelector('#report').hidden && document.querySelectorAll('.report-pane dl>div').length>0"
        if variant == 'telemetry' else
        "!document.querySelector('#player').hidden && document.querySelector('#player-name').textContent.length>0 && "
        "Array.from(document.styleSheets).some(s=>s.href?.endsWith('hud-match-extras.css'))")))
    measure = """JSON.stringify([...document.querySelectorAll(
        '#scoreboard,.team,.team b,.match-seal,#clock,.roster,.roster li,.roster .name,.player,.player-line,.player-name-line,'
        +'#health,#stamina,.vitals-dock,#shield-status,.purchase-stack,#item-slots,#abilities,'
        +'#report,.report-head,.report-head h1,.report-pane,.report-pane h2,.report-filter,.report-pane dl>div'
    )].filter(e=>e.getBoundingClientRect().width>0 && e.getBoundingClientRect().height>0).map(e=>{
        const r=e.getBoundingClientRect(), c=getComputedStyle(e);
        const clock=e.id==='clock';
        return [e.id||e.className,...[clock?null:r.left,r.top,clock?null:r.width,r.height].map(v=>v===null?null:Math.round(v*16)/16),
            c.fontFamily,c.fontSize,c.fontWeight,c.letterSpacing,c.lineHeight,clock?null:c.position,c.display];
    }))"""
    for width, height in ((1280,720),(1920,1080),(3440,1440)):
        wait_for_viewport(view, page, width, height)
        js(page, "Array.from(document.styleSheets).find(s=>s.href?.endsWith('/emd.css')).disabled=true")
        baseline = settled_layout_measure(page, measure)
        js(page, "Array.from(document.styleSheets).find(s=>s.href?.endsWith('/emd.css')).disabled=false")
        themed = settled_layout_measure(page, measure)
        assert themed == baseline, (variant,width,
            [(a,b) for a,b in zip(themed,baseline) if a != b][:5],len(themed),len(baseline))
        assert js(page, "getComputedStyle(document.documentElement).getPropertyValue('--surface').trim()") == '#192427'
        # Effects now float on their own transparent strip. The actual
        # player information panels still retain the opaque EMD surface.
        visible = '#report' if variant == 'telemetry' else '#player-details'
        if variant == '' and js(page, "!!document.querySelector('#player-details > #health-effects:not([hidden])')"):
            assert js(page, "getComputedStyle(document.querySelector('#health-effects')).backgroundColor === 'rgba(0, 0, 0, 0)'")
            visible = '#player-details > .player-line'
        assert js(page, f"getComputedStyle(document.querySelector('{visible}')).backgroundColor.startsWith('rgb(')")



@pytest.mark.parametrize('profile', ['battle-report', 'battle-report-emd'])
def test_desktop_structure_badge_is_readable_and_survives_native_flag_and_partial_samples(hud, profile, tmp_path):
    from copy import deepcopy
    view, page, packages, server, sample = hud
    if profile == 'battle-report-emd':
        archive = tmp_path / 'emd-towers.zip'
        run_path(str(ROOT / 'hud-presets/pack.py'))['pack'](profile, archive)
        packages.install(archive)
    packages.activate(profile)
    view.setUrl(QUrl(server.url + f'/hud/packages/{profile}/?desktop=1'))
    wait_for(lambda: js(page, f"location.pathname === '/hud/packages/{profile}/' && "
        "new URLSearchParams(location.search).get('desktop') === '1' && !!document.querySelector('.hud-live-extras')"))
    sample = deepcopy(sample)
    for team in sample['teams']:
        team.pop('structures', None)
    server.telemetry = sample
    wait_for(lambda: js(page, "document.querySelector('.hud-structures[data-unknown]')?.textContent === '—' && "
        "!document.querySelector('.hud-structures').hidden"))
    for team in sample['teams']:
        team['structures'] = {'guardians': [True, True, False], 'walkers': [True, True, True],
                              'base': True, 'titan': True}
    sample.update(nativeObjectivesVisible=True, winEstimate={'left': 60, 'right': 40, 'method': 'heuristic'})
    server.telemetry = sample
    wait_for(lambda: js(page, "document.querySelectorAll('.hud-tower').length === 16 && "
        "getComputedStyle(document.querySelector('.hud-structures')).visibility === 'visible'"))
    for width, height in ((1280,720),(1920,1080),(3440,1440)):
        wait_for_viewport(view, page, width, height)
        geometry = settled_layout_measure(page, """JSON.stringify((() => {
            const badge=document.querySelector('.hud-structures'), r=badge.getBoundingClientRect();
            const mark=badge.querySelector('.hud-tower.guardians').getBoundingClientRect();
            const side = n=>badge.querySelector('.hud-structure-team.hud-side-'+n);
            const box=(e,sel)=>e.querySelector(sel).getBoundingClientRect();
            const lanes=n=>[...side(n).querySelectorAll('.hud-structure-lane')].map(e=>({
                walker:box(e,'.walkers'), guardian:box(e,'.guardians')}));
            const first=lanes(3), second=lanes(2);
            const topBase=box(side(3),'.hud-tower.base'), bottomBase=box(side(2),'.hud-tower.base');
            const topTitan=box(side(3),'.hud-tower.titan'), bottomTitan=box(side(2),'.hud-tower.titan');
            const cx=b=>b.left+b.width/2, cy=b=>b.top+b.height/2;
            const ry=b=>(cy(b)-r.top)/r.height;
            const slant=rows=>[cx(rows[0].walker)-cx(rows[0].guardian),
                cx(rows[2].guardian)-cx(rows[2].walker)];
            const ySpread=(rows,key)=>Math.max(...rows.map(e=>cy(e[key])))-Math.min(...rows.map(e=>cy(e[key])));
            const transform=new DOMMatrixReadOnly(getComputedStyle(badge.querySelector('.hud-tower.guardians')).transform);
            const destroyed=badge.querySelector('.hud-tower.destroyed'), dp=getComputedStyle(destroyed);
            const correctOrientation=badge.querySelector('.hud-structure-team').classList.contains('hud-side-3') &&
                getComputedStyle(side(3)).color===getComputedStyle(document.querySelector('.hud-side-3')).color;
            const paint=getComputedStyle(badge);
            const score=document.querySelector('.match-score').getBoundingClientRect();
            const kills=document.querySelector('.match-kills').getBoundingClientRect();
            const outlook=document.querySelector('.hud-outlook').getBoundingClientRect();
            return {width:r.width,height:r.height,killsWidth:kills.width,marker:mark.width,above:score.bottom<=outlook.top && outlook.bottom<=r.top,
                gap:r.top-outlook.bottom,visible:paint.visibility,
                background:paint.backgroundColor,border:paint.borderTopColor,shadow:paint.boxShadow,
                square:transform.a===1 && transform.d===1 && transform.b===0 && transform.c===0,
                slant:[...slant(first),...slant(second)],
                sameY:[ySpread(first,'walker'),ySpread(first,'guardian'),
                    ySpread(second,'walker'),ySpread(second,'guardian')],
                midGap:Math.min(...second.map(e=>e.guardian.top))-Math.max(...first.map(e=>e.guardian.bottom)),
                homePositions:[ry(topBase),ry(topTitan),ry(first[1].walker),ry(first[1].guardian),
                    ry(second[1].guardian),ry(second[1].walker),ry(bottomTitan),ry(bottomBase)],
                baseWidth:topBase.width,baseHeight:topBase.height,correctOrientation,
                homeNotOverlapping:topBase.bottom<topTitan.top &&
                    topTitan.bottom<Math.min(...first.map(e=>e.walker.top)) &&
                    bottomTitan.top>Math.max(...second.map(e=>e.walker.bottom)) &&
                    bottomBase.top>bottomTitan.bottom,
                destroyedDark:dp.borderTopColor==='rgba(0, 0, 0, 0)' && dp.backgroundColor!=='rgba(0, 0, 0, 0)' &&
                    getComputedStyle(destroyed,'::after').content==='none',
                basesAlive:badge.querySelectorAll('.hud-tower.base.alive,.hud-tower.titan.alive').length===4,
                fit:[...badge.querySelectorAll('.hud-tower')].every(t=>{
                    const m=t.getBoundingClientRect();
                    return m.left>=r.left && m.right<=r.right && m.top>=r.top && m.bottom<=r.bottom;
                })};
        })())""")
        assert abs(geometry['width']-geometry['height']) <= 1, geometry
        assert geometry['width'] >= (72 if height >= 1080 else 55), geometry
        # Reference circle is ~0.8 of the combined kill boxes. At 720p
        # the 55px readability floor may approach, but never exceed, them.
        assert .70 <= geometry['width']/geometry['killsWidth'] <= .95, geometry
        assert .055 <= geometry['marker']/geometry['width'] <= .09, geometry
        assert geometry['square'] and geometry['shadow'] == 'none', geometry
        assert geometry['background'].startswith('rgba('), geometry
        assert geometry['border'] == 'rgba(0, 0, 0, 0)', geometry
        assert all(.03 <= v/geometry['width'] <= .05 for v in geometry['slant']), geometry
        assert all(v <= 1 for v in geometry['sameY']), geometry
        assert geometry['midGap']/geometry['width'] >= .02, geometry
        # User's original reference positions, expressed as proportions of the
        # actual rendered circle rather than monitor/photo pixels.
        target = [.13,.24,.35,.46,.54,.65,.76,.87]
        assert all(abs(a-b) <= .025 for a,b in zip(geometry['homePositions'],target)), geometry
        assert .20 <= geometry['baseWidth']/geometry['width'] <= .24, geometry
        assert geometry['baseHeight'] < geometry['marker'] and geometry['homeNotOverlapping'], geometry
        assert geometry['correctOrientation'] and geometry['destroyedDark'] and geometry['basesAlive'], geometry
        assert geometry['gap'] >= 6 and geometry['above'] and geometry['fit'], geometry
        assert geometry['visible'] == 'visible'
        if height == 1080:
            assert view.grab().save(str(tmp_path / f'{profile}-structures.png'))
    # A one-sided or missing packet never removes the layout and never
    # invents a live/dead value for an unobserved tower.
    partial = deepcopy(sample)
    partial['nativeObjectivesVisible'] = False
    partial['gameClock'] = '12:01'
    for team in partial['teams']:
        team.pop('structures', None)
    server.telemetry = partial
    wait_for(lambda: js(page, "document.querySelectorAll('.hud-tower.unknown').length === 16 && "
        "!document.querySelector('.hud-structures').hidden"))
    partial['gameClock'] = '12:02'
    partial['nativeObjectivesVisible'] = True
    server.telemetry = partial
    QTest.qWait(250)
    assert js(page, "getComputedStyle(document.querySelector('.hud-structures')).visibility") == 'visible'
    settings = packages.settings(profile)
    packages.set_settings(profile, {**settings, 'showStructures': False})
    wait_for(lambda: js(page, "document.querySelector('.hud-structures').hidden"))


def test_emd_clock_branding_stays_inside_the_trapezoid_for_long_times(hud, tmp_path):
    from copy import deepcopy
    view, page, packages, server, sample = hud
    archive = tmp_path / 'emd-clock.zip'
    run_path(str(ROOT / 'hud-presets/pack.py'))['pack']('battle-report-emd', archive)
    emd = packages.install(archive)
    packages.activate(emd.id)
    view.setUrl(QUrl(server.url + '/hud/packages/battle-report-emd/'))
    wait_for(lambda: js(page, "document.title === 'EMD.ONE' && "
        "document.querySelector('#clock')?.textContent === '12:00' && "
        "Array.from(document.styleSheets).some(s=>s.href?.endsWith('/emd.css'))"))
    measure = """JSON.stringify((() => {
        const clock=document.querySelector('#clock'), c=clock.getBoundingClientRect();
        const regular=getComputedStyle(clock), logo=getComputedStyle(clock,'::before'), label=getComputedStyle(clock,'::after');
        const score=document.querySelector('.match-score').getBoundingClientRect();
        const kills=document.querySelector('.match-kills').getBoundingClientRect();
        const range=document.createRange(); range.selectNodeContents(clock);
        const digits=range.getBoundingClientRect();
        const logoLeft=parseFloat(logo.left), logoWidth=parseFloat(logo.width);
        const labelRight=parseFloat(label.right), labelWidth=parseFloat(label.width);
        // The full trapezoid cut is excluded from both branding margins.
        const cut=parseFloat(regular.paddingLeft)-parseFloat(regular.fontSize)*1.24;
        const canvas=document.createElement('canvas').getContext('2d');
        canvas.font=label.fontWeight+' '+label.fontSize+' '+label.fontFamily;
        return {text:clock.textContent, content:label.content, logoImage:logo.backgroundImage,
            width:c.width,height:c.height,font:regular.font,fontSize:regular.fontSize,
            left:logoLeft,right:labelRight,logoWidth,labelWidth,cut,killsWidth:kills.width,
            logoSafe:logoLeft>=cut-.5 && c.left+logoLeft+logoWidth<digits.left+.5,
            labelSafe:labelRight>=cut-.5 && c.right-labelRight-labelWidth>digits.right-.5,
            labelTextFits:canvas.measureText('EMD.ONE').width<=labelWidth+.5,
            verticalFit:parseFloat(logo.height)<=c.height && parseFloat(label.height)<=c.height,
            centred:Math.abs((digits.left+digits.right)/2-(score.left+score.right)/2)<=1,
            scoreSafe:c.left>=score.left && c.right<=score.right};
    })())"""
    for width,height in ((1280,720),(1920,1080),(3440,1440)):
        wait_for_viewport(view,page,width,height)
        for game_clock in ('12:00','120:59'):
            updated=deepcopy(sample)
            updated['gameClock']=game_clock
            server.telemetry=updated
            wait_for(lambda: js(page, f"document.querySelector('#clock').textContent === {json.dumps(game_clock)}"))
            themed=settled_layout_measure(page,measure)
            assert themed['content'].replace('\\a ', ' ').replace('\\A ', ' ').replace('\\n',' ').strip('"') == 'EMD.ONE CUP', themed
            assert 'emd-mark.svg' in themed['logoImage'], themed
            assert all(themed[key] for key in ('logoSafe','labelSafe','labelTextFits','verticalFit','centred','scoreSafe')), json.dumps(themed)
            if game_clock == '12:00':
                assert themed['width']/themed['killsWidth'] <= 1.7, themed
            if width==1920 and game_clock=='120:59':
                assert view.grab().save(str(tmp_path/'emd-clock-branding.png'))
            js(page,"Array.from(document.styleSheets).find(s=>s.href?.endsWith('/emd.css')).disabled=true")
            original=settled_layout_measure(page,measure)
            assert themed['height']==original['height'] and themed['font']==original['font'], (themed,original)
            js(page,"Array.from(document.styleSheets).find(s=>s.href?.endsWith('/emd.css')).disabled=false")


@pytest.mark.parametrize('profile', ['battle-report', 'battle-report-emd'])
@pytest.mark.parametrize('width,height', [(1280, 720), (1920, 1080)])
@pytest.mark.parametrize('variant', ['', 'center-vitals'])
def test_bridge_powerup_badges_above_selected_hp_without_roster_changes(hud, width, height, profile, variant, tmp_path):
    view, page, packages, server, sample = hud
    if profile == 'battle-report-emd':
        archive = tmp_path / 'emd.zip'
        run_path(str(ROOT / 'hud-presets/pack.py'))['pack'](profile, archive)
        packages.install(archive);packages.activate(profile)
    view.setUrl(QUrl(server.url+'/hud/packages/'+profile+'/?variant='+variant))
    wait_for(lambda: js(page, f"location.search.includes('variant={variant}') && document.title === {json.dumps('EMD.ONE' if profile=='battle-report-emd' else 'Боевая сводка')} && !!document.querySelector('#hud:not([hidden]) .roster li.observed')"))
    if variant: wait_for(lambda:js(page,"!!document.querySelector('.vitals-dock #health')"))
    wait_for_viewport(view,page,width,height)
    selected=sample['selected']
    selected.update(bulletShield=[{'text':'190'}],techShield=[{'text':'125'}],killStreak=4)
    player=next(p for t in sample['teams'] for p in t['players'] if p['name']==selected['player'])
    other=next(p for t in sample['teams'] for p in t['players'] if p is not player)
    other['bridgeBuffs']=[{'kind':'movement','secondsRemaining':55}]
    server.telemetry=sample
    wait_for(lambda:js(page,"document.querySelector('#shield-status').children.length===2 && !!document.querySelector('.roster-portrait[data-streak=\"4\"]')"))
    assert js(page,"document.querySelector('#player-buffs').hidden && !document.querySelector('.roster .hud-bridge-buff')")
    sizes="JSON.stringify([...document.querySelectorAll('.roster li')].map(e=>{const r=e.getBoundingClientRect();return [r.x,r.y,r.width,r.height]}))"
    before=settled_layout_measure(page,sizes)
    player['carryingUrn']=True; player['urnCarriedSeconds']=43
    player['bridgeBuffs']=[{'kind':'gun','secondsRemaining':98},{'kind':'casting','secondsRemaining':12.1},
        {'kind':'movement','secondsRemaining':22},{'kind':'survival','secondsRemaining':30},
        {'kind':'unknown','secondsRemaining':99},{'kind':'gun','secondsRemaining':0}]
    server.telemetry=sample
    wait_for(lambda:js(page,"document.querySelectorAll('#player-buffs .hud-bridge-buff').length===4"))
    assert settled_layout_measure(page,sizes)==before
    geometry=json.loads(js(page,"""JSON.stringify((()=>{
        const h=document.querySelector('#health-effects'), hp=document.querySelector('#health-bar').getBoundingClientRect(),
              hr=h.getBoundingClientRect(), flame=getComputedStyle(document.querySelector('.roster-portrait[data-streak]'),'::before');
        return {buffs:[...document.querySelectorAll('#player-buffs .hud-bridge-buff')].map(e=>{
            const r=e.getBoundingClientRect();return {name:e.querySelector('.effect-ring').getAttribute('aria-label'),
                time:e.querySelector('.hud-bridge-time').textContent,above:r.bottom<=hp.top,inside:r.left>=hr.left && r.right<=hr.right && r.top>=hr.top,
                overflow:e.scrollWidth>e.clientWidth+1,
                centered:(()=>{const ring=e.querySelector('.effect-ring').getBoundingClientRect(),svg=e.querySelector('svg').getBoundingClientRect();
                    return Math.abs((ring.left+ring.right-svg.left-svg.right)/2)<1 && Math.abs((ring.top+ring.bottom-svg.top-svg.bottom)/2)<1;})()};}),
            shield:[...document.querySelectorAll('#shield-status > div')].every(e=>e.getBoundingClientRect().bottom<=hp.top),
            hpInside:document.querySelector('#health-bar').contains(document.querySelector('#health-value')) && document.querySelector('#health-bar').contains(document.querySelector('#regen')) && !document.querySelector('#health').contains(h),
            hpCentered:Math.abs((hp.left+hp.right)/2-(()=>{const r=document.querySelector('#health-value').getBoundingClientRect();return (r.left+r.right)/2})())<=1, duplicates:!!document.querySelector('.roster .hud-bridge-buff,.roster .roster-shield'),
            flame:flame.backgroundImage.includes('/hud-streak-ring.svg'), mask:flame.maskImage,
            animation:flame.animationName};
    })())"""))
    assert [x['name'] for x in geometry['buffs']]==['Weapon','Spirit','Speed','Health']
    assert [x['time'] for x in geometry['buffs']]==['98s','13s','22s','30s']
    assert all(x['above'] and x['inside'] and x['centered'] and not x['overflow'] for x in geometry['buffs']),geometry
    assert geometry['shield'] and geometry['hpInside'] and geometry['hpCentered'] and not geometry['duplicates'],geometry
    # Measure the actual path geometry (not just SVG container dimensions)
    # against the outer circle center, including CSS scale.
    centers=json.loads(js(page,"""JSON.stringify([...document.querySelectorAll('#health-effects .effect-ring svg')].map(svg=>{
        const circle=svg.querySelector('.effect-outline'), glyph=svg.querySelector('.effect-glyph');
        const point=(node,x,y)=>new DOMPoint(x,y).matrixTransform(node.getScreenCTM());
        const box=glyph.getBBox(), center=point(glyph,box.x+box.width/2,box.y+box.height/2);
        const origin=point(circle,circle.cx.baseVal.value,circle.cy.baseVal.value);
        return {kind:glyph.dataset.kind,dx:center.x-origin.x,dy:center.y-origin.y};
    }))"""))
    assert len(centers)==7 and all(abs(c['dx'])<0.15 and abs(c['dy'])<0.15 for c in centers), centers
    assert js(page,"document.querySelector('#urn-status .effect-value')?.textContent==='0:43'")
    assert geometry['flame'] and geometry['mask']=='none' and geometry['animation']=='hud-streak-flow',geometry
    QTest.qWait(350)
    assert view.grab().save(str(tmp_path/f'player-buff-effects-{width}-{variant or "normal"}.png'))
    selected['player']=other['name'];selected['killStreak']=0
    selected.pop('bulletShield');selected.pop('techShield');server.telemetry=sample
    wait_for(lambda:js(page,"document.querySelector('#player-buffs .hud-bridge-time')?.textContent==='55s' && document.querySelectorAll('#player-buffs .hud-bridge-buff').length===1"))
    other.pop('bridgeBuffs');server.telemetry=sample
    wait_for(lambda:js(page,"document.querySelector('#player-buffs').hidden && !document.querySelector('#player-buffs .hud-bridge-buff')"))


@pytest.mark.parametrize('profile', ['battle-report', 'battle-report-emd'])
def test_killfeed_angled_connected_badges_outward_art_and_confirmed_extras(hud, profile, tmp_path):
    from copy import deepcopy
    view, page, packages, server, original = hud
    if profile == 'battle-report-emd':
        archive = tmp_path/'killfeed-emd.zip'
        run_path(str(ROOT/'hud-presets/pack.py'))['pack'](profile, archive)
        packages.install(archive)
        packages.activate(profile)
        view.setUrl(QUrl(server.url + '/hud/packages/' + profile + '/'))
        wait_for(lambda: js(page, "document.title === 'EMD.ONE' && !!document.querySelector('#event-feed')"))
    sample = deepcopy(original)
    actor, assist, *_ = sample['teams'][0]['players']
    victim = sample['teams'][1]['players'][0]
    actor['name'] = actor['displayName'] = 'Killer with an exceptionally long nickname'
    assist['displayName'] = 'Helper'
    victim['name'] = victim['displayName'] = 'Очень_длинный_ник_жертвы_ABCDEFGHIJKLMNOPQRSTUVWXYZ_0123456789'
    for width, height in ((1280,720), (1920,1080), (600,480)):
        wait_for_viewport(view,page,width,height)
        stamp = int(time()*1000)
        sample['events'] = [
            {'id': f'kill-verified:{width}', 'kind':'kill','at':stamp,'actor':actor['name'],'actorSide':2,
             'target':victim['name'],'targetSide':3,'souls':1250,
             'assists':[{'name':assist['name'],'side':2,'heroId':assist.get('heroId') or 11}]},
            {'id': f'kill-unknown:{width}', 'kind':'kill','at':stamp-3,'actor':actor['name'],'actorSide':2,
             'target':victim['name'],'targetSide':3},
            {'id': f'kill-world:{width}', 'kind':'kill','at':stamp-6,'target':victim['name'],'targetSide':3},
            {'id': f'urn:{width}', 'kind':'urnDelivery','at':stamp-9,'actor':assist['name'],'actorSide':2,
             'souls':7100,'durationSeconds':63},
        ]
        server.telemetry = deepcopy(sample)
        wait_for(lambda: js(page, f"document.querySelectorAll('#event-feed > li').length === 4 && !!document.querySelector('[data-event-id=\"kill-verified:{width}\"]')"))
        measure = settled_layout_measure(page, """JSON.stringify((() => {
            const row=(prefix)=>[...document.querySelectorAll('#event-feed > li')].find(e=>e.dataset.eventId.startsWith(prefix));
            const verified=row('kill-verified:'), unknown=row('kill-unknown:'), world=row('kill-world:'), urn=row('urn:');
            const killer=verified.querySelector('.event-player[data-role=killer]'), victim=verified.querySelector('.event-player[data-role=victim]');
            if(!killer || !victim) return {missingRoles:true};
            const rect=e=>e.getBoundingClientRect(), css=e=>getComputedStyle(e);
            const name=e=>e.querySelector('.event-player-name'), art=e=>e.querySelector('.art');
            const feed=rect(document.querySelector('#event-feed')), reward=verified.querySelector('.kill-reward'),
                extras=verified.querySelector('.kill-extras'), assists=[...verified.querySelectorAll('.kill-assist')];
            return {killerSide:killer.dataset.side, victimSide:victim.dataset.side, killerLeft:rect(art(killer)).right <= rect(name(killer)).left+1,
                victimRight:rect(art(victim)).left >= rect(name(victim)).right-1, rightAligned:Math.abs(rect(victim).right-feed.right)<=1,
                killerClip:css(name(killer)).clipPath, victimClip:css(name(victim)).clipPath, connectorClip:css(verified.querySelector('.event-arrow')).clipPath,
                nameFit:[name(killer), name(victim)].every(e=>e.scrollWidth<=e.clientWidth+1&&e.scrollHeight<=e.clientHeight+1&&css(e).textOverflow!=='ellipsis'),
                victimText:name(victim).textContent,killerText:name(killer).textContent,
                extrasUnder:rect(extras).top>=rect(killer).bottom-1&&rect(extras).right<=rect(killer).right+1&&rect(extras).left>=rect(killer).left-1,
                reward:reward?.textContent, assists:assists.map(e=>({round:css(e).borderRadius,width:rect(e).width,
                    known:e.classList.contains('has-art')})), portraitWidth:rect(art(killer)).width,
                unknownExtras:!!unknown.querySelector('.kill-extras'), worldKiller:!!world.querySelector('[data-role=killer]'),
                worldVictim:!!world.querySelector('[data-role=victim]'), worldExtras:!!world.querySelector('.kill-extras'),
                objective:urn.querySelector('.event-awards')?.textContent,
                noBlur:[verified,killer,victim,extras].every(e=>css(e).filter==='none'&&css(e).backdropFilter==='none')};
        })())""")
        if width in (1280,1920):
            view.grab().save(str(tmp_path/f'{profile}-{width}x{height}.png'))
        assert not measure.get('missingRoles'), measure
        assert measure['killerSide'] == '2' and measure['victimSide'] == '3'
        assert measure['killerLeft'] and measure['victimRight'] and measure['rightAligned'], measure
        assert all(measure[key] != 'none' for key in ('killerClip','victimClip','connectorClip')), measure
        assert measure['nameFit'] and measure['killerText'] == actor['displayName'] and measure['victimText'] == victim['displayName'], measure
        assert measure['extrasUnder'] and '250' in measure['reward'], measure
        assert len(measure['assists']) == 1 and measure['assists'][0]['known'] and measure['assists'][0]['round']=='50%', measure
        assert 0 < measure['assists'][0]['width'] < measure['portraitWidth'], measure
        assert not measure['unknownExtras'] and not measure['worldKiller'] and measure['worldVictim'] and not measure['worldExtras'], measure
        assert '63 с в пути' in measure['objective'] and measure['noBlur'], measure


def test_mid_boss_hp_and_witnessed_spawn_banners(hud):
    _, page, _, server, sample = hud
    side = next(t['side'] for t in sample['teams'] if any(p['name']==sample['selected']['player'] for p in t['players']))
    marker={'player':sample['selected']['player'],'side':side,'expiresAt':int(time()*1000)+3000}
    server.telemetry={**sample,'midBossAvailable':True,'midBossHealth':{'current':6200,'maximum':13000},
                      'midBossEngagement':marker,'midBossSpawnedAt':int(time()*1000)}
    wait_for(lambda:js(page,"!!document.querySelector('#boss-timer[data-spawn=boss]:not([hidden])')"))
    assert js(page,"document.querySelector('#boss-time').textContent.includes('Появился Мид-босс')")
    assert js(page,"getComputedStyle(document.querySelector('#boss-time')).textTransform==='uppercase'")
    assert js(page,"!!document.querySelector('.hud-objective-meter[data-kind=midboss]')")
    server.telemetry={**sample,'rift':{'id':'game:spawn:1','phase':'warning','secondsUntil':10}}
    wait_for(lambda:js(page,"!document.querySelector('#rift-warning').hidden"))
    assert js(page,"getComputedStyle(document.querySelector('#rift-warning')).textTransform==='uppercase'")
    server.telemetry={**sample,'rift':{'id':'game:spawn:1','phase':'spawned','spawnedAt':int(time()*1000)}}
    wait_for(lambda:js(page,"document.querySelector('#rift-warning[data-spawn=rift]')?.textContent === 'Рифт открыт'"))
    assert js(page,"!document.querySelector('#rift-warning').hidden && document.querySelector('#rift-status').hidden")
    server.telemetry={**sample,'matchEnded':True}
    wait_for(lambda:js(page,"!document.querySelector('[data-spawn]')"))


@pytest.mark.parametrize('profile',['battle-report','battle-report-emd'])
def test_custom_objective_hp_only_during_verified_combat(hud,tmp_path,profile):
    from copy import deepcopy
    view,page,packages,server,sample=hud
    if profile=='battle-report-emd':
        archive=tmp_path/'native-objective-emd.zip'
        run_path(str(ROOT/'hud-presets/pack.py'))['pack'](profile,archive)
        packages.install(archive);packages.activate(profile)
    sample=deepcopy(sample)
    for team in sample['teams']:
        team['structures']={'base':True,'titan':True,'guardians':[False,True,True],'walkers':[False,True,True]}
    sample.update(gameClock='24:35',matchId='native-objectives',midBossAvailable=True)
    side=next(t['side'] for t in sample['teams'] if any(p['name']==sample['selected']['player'] for p in t['players']))
    sample['selection']=31
    marker={'player':sample['selected']['player'],'side':side,'selection':31}
    target=5-side
    server.telemetry=sample
    view.setUrl(QUrl(server.url+f'/hud/packages/{profile}/?native-objectives=1'))
    wait_for(lambda:js(page,"location.search.includes('native-objectives=1') && Boolean(document.querySelector('.hud-structures:not([hidden])'))"))
    layout="""JSON.stringify([...document.querySelectorAll('.match-seal,.hud-outlook,.hud-structures')].map(el=>{
      const r=el.getBoundingClientRect();return [r.x,r.y,r.width,r.height]
    }))"""
    for i,(width,height) in enumerate(((1280,720),(1920,1080),(3440,1440))):
        wait_for_viewport(view,page,width,height)
        before=settled_layout_measure(page,layout)
        now=int(time()*1000)
        server.telemetry={**sample,'gameClock':f'24:{36+i}', 'objectiveBars':[], 'objectiveFrame':True, 'midBossHealth':{'current':6200,'maximum':13000},
                          'midBossEngagement':{**marker,'expiresAt':now+3000},
                          'patronHealth':{str(target):{'phase':1,'current':6100,'maximum':10000}},
                          'patronEngagement':{**marker,'targetSide':target,'phase':1,'expiresAt':now+3000}}
        wait_for(lambda:js(page,f"document.querySelector('#clock').textContent==='24:{36+i}'"))
        assert js(page,"document.querySelectorAll('.hud-objective-meter').length===1")
        assert js(page,"document.querySelector('.hud-objective-meter[data-kind=patron]').getBoundingClientRect().height < document.querySelector('.health-bar').getBoundingClientRect().height")
        assert settled_layout_measure(page,layout)==before
    # No browser-only HP recreation even when a native overlay is unavailable.
    assert 'midBossEngagement' in server.telemetry and 'patronEngagement' in server.telemetry
    # Production regression: a fresh native objective frame with an empty
    # array must still allow a confirmed relay contact and exact HP.
    for kind in ('guardian','walker','midboss'):
        now=int(time()*1000)
        extra={'midBossHealth':{'current':480,'maximum':600},'midBossEngagement':{**marker,'expiresAt':now+3000}} if kind=='midboss' else {
            'structureEngagement':{**marker,'kind':kind,'targetSide':target,'target':123,'expiresAt':now+3000},
            'structureHealth':{'kind':kind,'side':target,'target':123,'current':480,'maximum':600}}
        server.telemetry={**sample,'objectiveFrame':True,'objectiveBars':[],'objectiveSelection':31,**extra}
        wait_for(lambda:js(page,f"document.querySelector('.hud-objective-meter[data-kind={kind}]')?.getAttribute('aria-valuenow')==='80'"))
        assert js(page,"document.querySelector('.hud-objective-value').textContent.includes('480 / 600 HP')")
    # A Shrine now has a dedicated row. Other structures and the Mid
    # Boss still defer to the active Patron, as before.
    server.telemetry={**sample, 'objectiveSelection':31,'objectiveBars':[
        {'kind':'walker','side':target,'percent':84},
        {'kind':'patron','side':target,'phase':1,'percent':26,'damaged':True},
        {'kind':'shield','side':target,'percent':55},
        {'kind':'midboss','percent':71}]}
    wait_for(lambda:js(page,"document.querySelectorAll('.hud-objective-meter').length===2 && document.querySelector('.hud-objective-meter').getAttribute('aria-valuenow')==='26'"))
    assert js(page,"document.querySelector('.hud-objective-meter:last-child').dataset.kind==='shield'")
    packages.set_settings(profile,{**packages.settings(profile),
        'healthSegments':False,'healthGradient':False,'objectiveSegments':False,'objectiveGradient':False})
    wait_for(lambda:js(page,"document.documentElement.hasAttribute('data-objective-segments-off') && document.documentElement.hasAttribute('data-health-segments-off')"))
    assert js(page,"getComputedStyle(document.querySelector('.health-bar'),'::after').display==='none' && getComputedStyle(document.querySelector('.hud-objective-meter'),'::after').display==='none'")
    server.telemetry={**sample,'objectiveBars':[{'kind':'patron','side':target,'phase':1,'percent':26}]}
    wait_for(lambda:js(page,"document.querySelector('.hud-objective-meter')?.dataset.kind==='patron'"))
    server.telemetry={**sample,'objectiveBars':[{'kind':'guardian','side':target,'percent':57}], 'objectiveFrame':True}
    wait_for(lambda:js(page,"document.querySelector('.hud-objective-meter')?.dataset.kind==='guardian'"))
    # A legacy sampler flag cannot suppress a valid custom HP measurement.
    server.telemetry={**sample,'nativeObjectiveHealthFallback':True,'objectiveBars':[{'kind':'guardian','side':target,'percent':48}]}
    wait_for(lambda:js(page,"document.querySelector('.hud-objective-meter[data-kind=guardian]')?.getAttribute('aria-valuenow')==='48'"))
    server.telemetry={**sample,'objectiveBars':[{'kind':'patron','side':target,'phase':1,'percent':26}]}
    wait_for(lambda:js(page,"document.querySelector('.hud-objective-meter')?.dataset.kind==='patron'"))
    # A held sample must not destroy the existing animated HP track.
    server.telemetry={**sample,'frameHeld':True,'objectiveBars':[]}
    QTest.qWait(180)
    assert js(page,"!document.querySelector('.hud-objective-meters').hidden")
    server.telemetry={**sample,'objectiveBars':[{'kind':'patron','side':target,'phase':1,'percent':26}]}
    QTest.qWait(180)
    server.telemetry={**sample,'objectiveBars':[]}
    QTest.qWait(180)
    assert js(page,"!document.querySelector('.hud-objective-meters').hidden")
    wait_for(lambda:js(page,"document.querySelector('.hud-objective-meters').hidden"))
    server.telemetry={**sample,'selection':32,'objectiveSelection':31,'objectiveBars':[{'kind':'patron','side':target,'phase':1,'percent':26}]}
    wait_for(lambda:js(page,"document.querySelector('.hud-objective-meters').hidden"))


@pytest.mark.parametrize('profile',['battle-report','battle-report-emd'])
def test_streak_ring_continuously_changes_outer_contour(hud,tmp_path,profile):
    view,page,packages,server,sample=hud
    if profile=='battle-report-emd':
        archive=tmp_path/'flame-emd.zip'
        run_path(str(ROOT/'hud-presets/pack.py'))['pack'](profile,archive)
        packages.install(archive);packages.activate(profile)
    sample['selected']['killStreak']=4
    server.telemetry=sample
    view.setUrl(QUrl(server.url+f'/hud/packages/{profile}/?animated-ring=1'))
    wait_for(lambda:js(page,"location.search.includes('animated-ring=1') && !!document.querySelector('.roster-portrait[data-streak=\"4\"]')"))
    wait_for_viewport(view,page,1920,1080)
    js(page,"window.ringLoaded=false; const icon=new Image(); icon.onload=()=>window.ringLoaded=icon.naturalWidth===6400; icon.src='/hud-streak-ring.svg';")
    wait_for(lambda:js(page,"window.ringLoaded===true"))
    assert js(page, "getComputedStyle(document.querySelector('.roster-portrait[data-streak] > .art'),'::after').boxShadow === 'none'")
    position="getComputedStyle(document.querySelector('.roster-portrait[data-streak]'),'::before').backgroundPositionX"
    first=js(page,position)
    wait_for(lambda:js(page,position)!=first)
    selector=".roster-portrait[data-streak]"
    # Freeze two exact sprite frames and compare real pixels, not just
    # animation declarations. The portrait geometry and counter stay fixed.
    js(page,"window.ringStyle=document.createElement('style'); document.head.append(window.ringStyle)")
    def frame(percent):
        js(page,f"window.ringStyle.textContent='#hud :is(.roster-portrait,.player-portrait)[data-streak]::before {{ animation:none !important; background-position-x:{percent}% !important; }}'")
        QTest.qWait(200)
        rect=json.loads(js(page,f"""JSON.stringify((()=>{{const r=document.querySelector('{selector}').getBoundingClientRect();
                    return [Math.max(0,Math.floor(r.x-6)),Math.max(0,Math.floor(r.y-6)),Math.ceil(r.width+12),Math.ceil(r.height+12)]}})())"""))
        return view.grab().toImage().copy(*rect)
    a=frame(0);b=frame(100*9/31)
    assert a!=b and a.size()==b.size()
    a.save(str(tmp_path/f'streak-{profile}-frame0.png'));b.save(str(tmp_path/f'streak-{profile}-frame9.png'))
    js(page,"window.ringStyle.remove()")
    sample['selected']['killStreak']=0
    server.telemetry=sample
    wait_for(lambda:js(page,"!document.querySelector('.roster-portrait[data-streak=\"4\"]')"))


@pytest.mark.parametrize('profile', ['battle-report', 'battle-report-emd'])
def test_recorded_combat_reaches_custom_objective_hp(hud, tmp_path, profile):
    from observer_assist.hud_kda import fill_kda
    view,page,packages,server,sample=hud
    if profile=='battle-report-emd':
        archive=tmp_path/'recorded-emd.zip'
        run_path(str(ROOT/'hud-presets/pack.py'))['pack'](profile,archive)
        packages.install(archive);packages.activate(profile)
    server.telemetry=sample
    view.setUrl(QUrl(server.url+f'/hud/packages/{profile}/?recorded-native=1'))
    wait_for(lambda:js(page,"location.search.includes('recorded-native=1') && !!document.querySelector('.hud-live-extras')"))
    name='IlluminatiHottie☁'
    for kind,tick,hit,clock,hp in (
        ('midboss',121126,1817.515625,'30:18',13000), ('patron',178396,2712.359375,'45:13',18500)):
        native={'matchId':'108575009','teams':[{'side':2,'players':[{'name':name}]},
                  {'side':3,'players':[{'name':'Taffyko'}]}], 'selection':7,'selected':{'player':name},
                  'sampledAt':int(time()*1000),'gameClock':clock}
        row={'name':name,'team':2,'heroId':52}
        relay={'gameSeconds':hit,'matchId':'108575009','tick':tick,'players':[row]}
        if kind=='midboss':
            row['midBossHitAt']=hit;relay['midBossHealth']={'current':hp,'maximum':hp}
        else:
            row['patronHit']={'seconds':hit,'targetSide':3,'phase':0}
            relay['patronHealth']={'3':{'phase':0,'current':hp,'maximum':hp}}
        combat=fill_kda(native,[relay]);server.telemetry=combat
        assert ('midBossEngagement' if kind=='midboss' else 'patronEngagement') in combat
        wait_for(lambda:js(page,f"document.querySelector('#clock').textContent==='{clock}'"))
        wait_for(lambda:js(page,f"!!document.querySelector('.hud-objective-meter[data-kind={kind}]')"))
        assert js(page,"document.querySelectorAll('.hud-objective-meter').length===1")


@pytest.mark.parametrize('profile',['battle-report','battle-report-emd'])
def test_pvp_hits_never_draw_over_native_numbers(hud,tmp_path,profile):
    view,page,packages,server,sample=hud
    if profile=='battle-report-emd':
        archive=tmp_path/'damage-hits-emd.zip'
        run_path(str(ROOT/'hud-presets/pack.py'))['pack'](profile,archive)
        packages.install(archive);packages.activate(profile)
    from copy import deepcopy
    sample=deepcopy(sample)
    sample['selected'].update(damageReading={'source':'panorama','gameSeconds':720,
                            'hits':[{'id':1,'gameSeconds':720,'amount':165}]},
                            bulletShield=[{'text':'190'}],techShield=[{'text':'125'}])
    server.telemetry=sample
    for variant in ('','center-vitals'):
        view.setUrl(QUrl(server.url+f'/hud/packages/{profile}/?variant={variant}&damage-hits=1'))
        wait_for(lambda:js(page,f"location.pathname.includes('{profile}') && new URLSearchParams(location.search).get('variant')==='{variant}' && document.querySelectorAll('#shield-status .effect-ring').length===2"))
        assert js(page,"!document.querySelector('#damage-effects')")
        for width,height in ((1280,720),(1920,1080)):
            wait_for_viewport(view,page,width,height)
            assert js(page,"Math.abs((document.querySelector('#center-effects').getBoundingClientRect().left+document.querySelector('#center-effects').getBoundingClientRect().right-document.querySelector('#health-bar').getBoundingClientRect().left-document.querySelector('#health-bar').getBoundingClientRect().right)/2)<2")
        for index, source in enumerate(('panorama', 'sourcetv'), 2):
            # Even legacy readers that send hit events cannot add a second layer.
            sample['selected']['damageReading'] = {'source':source, 'gameSeconds':720,
                'hits':[{'id':index, 'gameSeconds':720, 'amount':246, 'critical':True}]}
            sample['selected']['bulletShield'][0]['text'] = str(190 + index)
            server.telemetry = deepcopy(sample)
            wait_for(lambda:js(page,f"document.querySelector('#shield-status')?.textContent.includes('{190+index}')"))
            assert js(page,"!document.querySelector('#damage-hit-popup') && !document.body.textContent.includes('246 CRIT')")


@pytest.mark.parametrize('profile',['battle-report','battle-report-emd'])
def test_bottom_docks_expand_to_safe_edges_and_leave_minimap_clear(hud,tmp_path,profile):
    view,page,packages,server,sample=hud
    if profile=='battle-report-emd':
        archive=tmp_path/'wide-bottom-emd.zip'
        run_path(str(ROOT/'hud-presets/pack.py'))['pack'](profile,archive)
        packages.install(archive);packages.activate(profile)
    view.setUrl(QUrl(server.url+f'/hud/packages/{profile}/?variant=center-vitals&wide-bottom=1'))
    wait_for(lambda:js(page,f"location.pathname.includes('{profile}') && document.documentElement.classList.contains('center-vitals') && !document.querySelector('#health').hidden"))
    for width,height in ((1280,720),(1920,1080),(3440,1440)):
        wait_for_viewport(view,page,width,height)
        bounds=settled_layout_measure(page,"""JSON.stringify((()=>{
            const box=s=>document.querySelector(s).getBoundingClientRect();
            const left=box('#player-details'),top=box('.team.left'),hp=box('#health-bar'),
                ability=box('.ability-dock'),items=box('.active-item-dock');
            const leftItems=[...document.querySelectorAll('#item-slots li')].map(e=>e.getBoundingClientRect());
            const rightItems=[...document.querySelectorAll('#active-item-slots li')].map(e=>e.getBoundingClientRect());
            const bag=box('#items');
            const insets=[leftItems[0].left-bag.left,bag.right-leftItems[5].right];
            return {left:left.left,top:top.left,bottom:innerHeight-left.bottom,
                hpWidth:hp.width,hpMid:(hp.left+hp.right)/2,ability:ability.width,
                leftEnd:left.right,activeEnd:items.right,activeStart:items.left,abilityEnd:ability.right,
                insets,rightGap:rightItems[1].left-rightItems[0].right,
                leftGap:leftItems[1].left-leftItems[0].right};
        })())""")
        assert abs(bounds['left']-bounds['top'])<=2 and 5<=bounds['bottom']<=16,bounds
        assert bounds['hpWidth']>=width*.18 and abs(bounds['hpMid']-width/2)<=1,bounds
        assert bounds['leftEnd']<width/2-bounds['ability']/2 and bounds['activeStart']>=bounds['abilityEnd'],bounds
        assert bounds['activeEnd']<=width-height*.28+1,bounds
        assert all(2<=gap<=8 for gap in bounds['insets']),bounds
        assert 2<=bounds['leftGap']<=6,bounds


@pytest.mark.parametrize('package_id', ['battle-report','battle-report-emd'])
def test_live_partial_native_ability_counts_survive_relay(hud, tmp_path, package_id):
    view,page,packages,server,sample=hud
    if package_id == 'battle-report-emd':
        archive=tmp_path/'counts-emd.zip'
        run_path(str(ROOT/'hud-presets/pack.py'))['pack'](package_id,archive)
        packages.install(archive)
    packages.activate(package_id)
    (tmp_path/'catalog.json').write_text(json.dumps({
        'image':'icons-1234567890abcdef.webp','columns':4,'rows':4,
        'heroIcons':{},'heroNames':{},'heroSlots':{},'abilityIcons':{'123':[0,0]},
        'abilityNames':{},'items':[],'itemTiers':{}
    }))
    sample['selected']['abilitySlots']=[{'key':'2','name':'Power','stacks':7,'charges':0,'level':2}]
    sample['selected']['loadout']=[{'id':123,'slot':1}, {'id':456,'slot':2}]
    server.telemetry=sample
    # The fixture already displays battle-report. Wait for the new document
    # before asserting against the live frame, even when the package is unchanged.
    view.setUrl(QUrl(server.url+'/hud/packages/'+package_id+'/?ability-counts=1'))
    wait_for(lambda: js(page, "location.search === '?ability-counts=1' && document.querySelector('#ability-slots .ability-stacks:not([hidden])')?.textContent?.includes('7')"))
    assert js(page, "document.querySelector('#ability-slots .ability-charges:not([hidden])')?.textContent") == '0'
    assert js(page, "document.querySelector('#ability-slots .ability-stacks:not([hidden])').getBoundingClientRect().width > 0")
    sample['selected']['abilitySlots'][0].update(stacks=8,charges=1)
    server.telemetry=sample
    wait_for(lambda: js(page, "document.querySelector('#ability-slots .ability-stacks:not([hidden])')?.textContent?.includes('8')"))
    assert js(page, "document.querySelector('#ability-slots .ability-charges:not([hidden])')?.textContent") == '1'


@pytest.mark.parametrize('package_id', ['battle-report','battle-report-emd'])
def test_native_active_slots_with_missing_key_labels_remain_in_active_dock(hud,tmp_path,package_id):
    view,page,packages,server,sample=hud
    if package_id=='battle-report-emd':
        archive=tmp_path/'active-emd.zip'
        run_path(str(ROOT/'hud-presets/pack.py'))['pack'](package_id,archive)
        packages.install(archive)
    packages.activate(package_id)
    names=['Warp Stone','Metal Skin','Silence Glyph','Refresher']
    sample['selected']['itemSlots']=[{'index':i,'key':None,'name':name,'cooldown':i+1} for i,name in enumerate(names)]
    sample['selected']['passiveItemSlots']=[{'name':'Extra Health','key':None}]
    sample['selected'].pop('loadout',None)
    sample['selected'].pop('ownedItemIds',None)
    server.telemetry=sample
    view.setUrl(QUrl(server.url+'/hud/packages/'+package_id+'/'))
    wait_for(lambda: js(page, "document.querySelectorAll('#active-item-slots li[title]').length===4 && document.querySelectorAll('#active-item-slots li')[1]?.title === 'Metal Skin'"))
    assert json.loads(js(page, "JSON.stringify([...document.querySelectorAll('#active-item-slots li')].map(el=>el.title))"))==names
    assert js(page,"document.querySelectorAll('#item-slots li[title]').length")>=1
    sample['selected']['itemSlots'][1]={'index':1,'key':None,'empty':True}
    server.telemetry=sample
    wait_for(lambda: js(page,"document.querySelectorAll('#active-item-slots li[title]').length===3"))
    assert js(page,"document.querySelectorAll('#active-item-slots li')[1].title")==''


def test_paper_investment_sectors_and_simultaneous_events(hud, tmp_path):
    from copy import deepcopy

    view, page, packages, server, sample = hud
    archive = tmp_path / 'paper.zip'
    run_path(str(ROOT / 'hud-presets/emd-paper-111/build.py'))['build'](archive)
    package = packages.install(archive)
    packages.activate(package.id)
    packages.set_settings(package.id, dict(packages.settings(package.id), showItemPurchases=True,
                                           showRejuvenatorClaims=True, showTeamLogos=True))
    sample = deepcopy(sample)
    hero = sample['selected']
    hero['nativeInvestment'] = dict(weapon=10000, vitality=5000, spirit=9999)
    hero['purchaseHistory'] = [dict(id='old', name='Extra Health', gameSeconds=698)]
    hero['quickBuy'] = dict(name='Extra Spirit')
    server.toggle_purchase_history()
    server.telemetry = deepcopy(sample)
    view.setUrl(QUrl(server.url + '/hud/packages/' + package.id + '/'))
    wait_for(lambda: js(page, "!!document.querySelector('#hud.emd-paper .hud-investment-cell[data-complete]')"))
    assert js(page, """(() => {
        const cells = [...document.querySelectorAll('.hud-investment-cell')];
        return cells.length === 3 && cells.every((cell, i) => {
            const track = cell.querySelector('.hud-investment-track');
            const mask = getComputedStyle(track).maskImage;
            return !track.childElementCount && cell.hasAttribute('data-complete') === (i === 0)
                && track.style.getPropertyValue('--progress') === ['100%', '50%', '99.99%'][i]
                && mask.includes('radial-gradient') && mask.includes('repeating-conic-gradient');
        });
    })()""")
    now = int(time() * 1000)
    assert js(page, "document.querySelector('#purchase-history-list .quick-buy time')?.textContent === ''")
    hero['purchaseHistory'].append(dict(id='recent', name='Extra Spirit', gameSeconds=720))
    sample['events']=[dict(kind='kill',id='first',firstBlood=True,actor='A',actorSide=2,
                           target='B',targetSide=3,at=now,gameSeconds=721)]
    hero.pop('nativeInvestment')
    hero['estimatedInvestment'] = dict(weapon=1500, vitality=0, spirit=0)
    sample.update(gameClock='12:01', sampledAt=now, midBoss={
        'id': 'boss:1', 'killedBy': 2, 'killedAt': now - 1200,
        'claims': [dict(id=f'claim:{i}', player=name, side=2 + i % 2, at=now - 800 + i * 100)
                   for i, name in enumerate(('cantsaymeow', 'wisaster', 'Nortax'))],
    })
    server.telemetry = deepcopy(sample)
    wait_for(lambda: js(page, """document.querySelectorAll('#event-feed .hud-claim').length === 3 &&
        !!document.querySelector('#purchase:not([hidden])') && !!document.querySelector('[data-kind="midBossKilled"]')"""))
    assert js(page, """(() => {
        const rect = selector => document.querySelector(selector).getBoundingClientRect();
        const boss = rect('[data-kind="midBossKilled"]'), claims = rect('.hud-claims');
        if (!document.querySelector('.kill-event.first-blood .first-blood-label') ||
            document.querySelector('#purchase-history-list .quick-buy') ||
            document.querySelectorAll('#purchase-history-list li').length > 3 ||
            Math.abs(rect('#purchase-history').bottom - rect('.player').bottom) > 1) return false;
        return !document.querySelector('.hud-investment-cell[data-complete]') && !document.querySelector('.hud-investment-track[style]')
            && rect('#purchase').bottom < rect('.player-line').top
            && (boss.bottom < claims.top || claims.bottom < boss.top)
            && [...document.querySelectorAll('.hud-claim b')].every(e => e.offsetHeight <= 18 && e.scrollWidth <= e.clientWidth)
            && [...document.querySelectorAll('[data-team-plates] .team')].every(e =>
                parseFloat(getComputedStyle(e, '::after').width) >= 54);
    })()""")


def test_paper_score_frame_follows_prediction_and_totals_stay_level(hud, tmp_path):
    from copy import deepcopy

    view, page, packages, server, sample = hud
    archive = tmp_path / 'paper.zip'
    run_path(str(ROOT / 'hud-presets/emd-paper-111/build.py'))['build'](archive)
    pkg = packages.install(archive)
    packages.activate(pkg.id)
    settings = packages.settings(pkg.id)
    view.setUrl(QUrl(server.url + '/hud/packages/' + pkg.id + '/'))
    wait_for(lambda: js(page, "!!document.querySelector('#hud.emd-paper #paper-economy-lead')"))
    baseline = None
    for i, (prediction, towers, left, right) in enumerate((
        (False, False, 259, 273), (False, True, 273, 259),
        (True, True, 266, 266), (True, False, 259, 273),
    )):
        packages.set_settings(pkg.id, dict(settings, showWinEstimate=prediction, showStructures=towers))
        data = deepcopy(sample)
        data.update(gameClock=f'38:5{i}', winEstimate=dict(method='heuristic', left=44, right=56, basis=['time']))
        for team, worth in zip(data['teams'], (left, right)):
            team['netWorth'] = f'{worth}k'
        server.telemetry = data
        wait_for(lambda: js(page, f"""document.querySelector('#clock')?.textContent === '38:5{i}'
            && document.querySelector('.hud-outlook')?.hidden === {json.dumps(not prediction)}
            && document.querySelector('.hud-structures')?.hidden === {json.dumps(not towers)}"""))
        layout = settled_layout_measure(page, """(() => {
            const get = selector => document.querySelector(selector);
            const lead = get('#paper-economy-lead'), seal = get('.match-seal'), ring = get('.hud-structures');
            const totals = [get('#left-worth'), get('#right-worth')].map(e => e.getBoundingClientRect().top);
            return JSON.stringify([seal.offsetHeight, totals, lead.hidden ? null : lead.dataset.side,
                ring.hidden ? null : ring.offsetParent.offsetTop + ring.offsetTop - seal.offsetHeight,
                getComputedStyle(ring).backgroundImage.includes('url(')]);
        })()""")
        height, totals, side, ring_offset, engraved = layout
        assert height == (139 if prediction else 100)
        if baseline is None:
            baseline = totals[0]
        assert totals == [baseline, baseline]
        assert side == (None if left == right else '2' if left > right else '3')
        if towers:
            assert ring_offset == -10 and engraved


def test_paper_ready_ultimate_has_a_minimal_eye_and_keeps_cooldowns(hud, tmp_path):
    view, page, packages, server, _ = hud
    archive = tmp_path / 'paper.zip'
    run_path(str(ROOT / 'hud-presets/emd-paper-111/build.py'))['build'](archive)
    pkg = packages.install(archive)
    packages.activate(pkg.id)
    view.setUrl(QUrl(server.url + '/hud/packages/' + pkg.id + '/?preview=1'))
    wait_for(lambda: js(page, """!!document.querySelector('#hud.emd-paper .roster-ultimate[data-state="ready"]')"""))
    assert js(page, """(() => {
        const markers = [...document.querySelectorAll('.roster-ultimate')];
        return markers.length === 11 && !document.querySelector('#right-roster li:nth-child(2) .roster-ultimate')
            && markers.some(e => e.textContent === '28s') && markers.every(e => {
                const ready = e.dataset.state === 'ready';
                const eye = getComputedStyle(e, '::after');
                return eye.backgroundImage.includes('ultimate-eye.svg') === ready
                    && (!ready || (!e.textContent && e.getAttribute('aria-label').includes('ready')
                        && eye.display === 'block' && eye.filter === 'none' && e.offsetWidth === 48));
            });
    })()""")


def test_paper_wide_rosters_stay_fixed_when_names_change(hud, tmp_path):
    from copy import deepcopy

    view, page, packages, server, sample = hud
    archive = tmp_path / 'paper.zip'
    run_path(str(ROOT / 'hud-presets/emd-paper-111/build.py'))['build'](archive)
    pkg = packages.install(archive)
    packages.activate(pkg.id)
    data = deepcopy(sample)
    names = ['64Fox', 'ищу горничную 1с', 'Amberok', 'Calico’s Cat', 'wisaster', 'Werkom',
             'Anubis', 'hzzzzzzzzzzz', 'cantsaymeow', 'Пузырик (tw/Puz)', 'Nortax', 'magnificent deadlock']
    players = [player for team in data['teams'] for player in team['players']]
    for player, name in zip(players, names, strict=True):
        player.pop('displayName', None)
        player['name'] = name
    data['selected'].pop('displayName', None)
    data['selected']['player'] = names[0]
    server.telemetry = deepcopy(data)
    view.setUrl(QUrl(server.url + '/hud/packages/' + pkg.id + '/'))
    wait_for(lambda: js(page, "document.querySelectorAll('#hud.emd-paper .roster .name > span').length === 12"))
    measure = """(() => {
        const rect = el => [el.offsetLeft, el.offsetTop, el.offsetWidth, el.offsetHeight];
        const rows = [...document.querySelectorAll('.roster li')];
        if (rows.length !== 12 || !rows.every(e=>e.querySelector('.name > span'))) return null;
        return JSON.stringify({
            cards:rows.map(rect),
            fixed:[...document.querySelectorAll('.match-seal,.roster,.roster-portrait,.name,.record,.roster-facts')].map(rect),
            labels:rows.map(e => e.querySelector('.name').textContent),
            fits:rows.every(e => {
                const slot=e.querySelector('.name'), box=slot.getBoundingClientRect();
                const text=slot.firstElementChild.getBoundingClientRect();
                return text.width <= box.width && text.height <= box.height &&
                    Math.abs(text.x+text.right-box.x-box.right)<1 && Math.abs(text.y+text.bottom-box.y-box.bottom)<1;
            })
        });
    })()"""
    before = settled_layout_measure(page, measure)
    assert before['fits'] and all(card[2:] == [92, 174] for card in before['cards'])
    assert before['labels'][7:9] == names[7:9]
    assert before['labels'][11] == 'magnificent\ndeadlock'
    assert [s.replace('\n', ' ') for s in before['labels']] == names
    for i, player in enumerate(players):
        player['name'] = f'Q{i}' if i % 2 else 'WW' * 40 + str(i)
    data['selected']['player'] = players[0]['name']
    data['gameClock'] = '12:02'
    server.telemetry = deepcopy(data)
    wait_for(lambda: js(page, "document.querySelector('.roster .name')?.textContent.endsWith('…')"))
    after = settled_layout_measure(page, measure)
    assert after['fits'] and before['cards'] == after['cards'] and before['fixed'] == after['fixed']


@pytest.mark.parametrize('profile', ['deadlock-default', 'battle-report', 'paper'])
def test_spawn_announcements_use_their_own_countdown_positions(hud, tmp_path, profile):
    view, page, packages, server, sample = hud
    if profile == 'paper':
        archive = tmp_path/'paper.zip'
        run_path(str(ROOT/'hud-presets'/'emd-paper-111'/'build.py'))['build'](archive)
        profile = packages.install(archive).id
    packages.activate(profile)
    server.set_language('en')
    initial = {**sample, 'gameClock':'9:55', 'midBossTimer':'0:05', 'midBossRespawnAt':600,
               'rift':{'id':'g:r1', 'phase':'warning', 'secondsUntil':5, 'estimated':True}}
    server.telemetry = initial
    # The fixture already displays Battle Report. Its old document may
    # consume the new telemetry before navigation commits, even for Paper.
    # Require the requested document and a rendered countdown in both nodes.
    url = server.url + '/hud/packages/' + profile + '/?case=spawn'
    view.setUrl(QUrl(url))
    boss = '.hud-boss-clock' if profile == 'deadlock-default' else '#boss-timer'
    script = """JSON.stringify([%s,'#rift-warning'].map(selector => {
        const node = document.querySelector(selector);
        if (!node || !node.getClientRects().length) return null;
        const r = node.getBoundingClientRect(), style = getComputedStyle(node);
        return {x:r.x+r.width/2,y:r.y+r.height/2, text:node.innerText.trim(), height:r.height,
                glow:style.filter.includes('drop-shadow') || style.boxShadow !== 'none'};
    }))""" % json.dumps(boss)
    wait_for(lambda: js(page, f"location.href === {json.dumps(url)} && "
                              "document.documentElement.lang === 'en' && "
                              "document.querySelector('#clock')?.textContent.trim() === '9:55' && "
                              "document.querySelector('#rift-warning:not([hidden])')?.innerText.includes('5') && "
                              f"document.querySelector('{boss}:not([hidden])')?.innerText.includes('0:') && "
                              "!!document.querySelector('link[href=\"/hud-match-extras.css\"]')?.sheet"))
    before = settled_layout_measure(page,script)
    assert all(before), before
    assert before[1]['text'] == 'RIFT APPEARS IN 5 S', before
    stamp = int(time()*1000)
    spawned = {**initial, 'gameClock':'10:00','midBossTimer':None,'midBossRespawnAt':None,
               'midBossAvailable':True,'midBossSpawnedAt':stamp,
               'rift':{'id':'g:r1','phase':'spawned','spawnedAt':stamp}}
    server.telemetry = spawned
    try:
        wait_for(lambda: js(page, "document.querySelectorAll('[data-spawn]:not([hidden])').length === 2"))
    except pytest.fail.Exception:
        status = js(page, """JSON.stringify({url:location.href, time:Date.now(),
            frame:document.documentElement.dataset.hudFrameAt, clock:document.querySelector('#clock')?.textContent,
            nodes:[...document.querySelectorAll('#boss-timer, .hud-boss-clock, #rift-warning')].map(e=>e.outerHTML)})""")
        pytest.fail(f'Both spawn announcements expected at {stamp}, renderer reported {status}')
    after = json.loads(js(page, script))
    assert [r['text'] for r in after] == ['MID-BOSS SPAWNED','RIFT OPENED'], after
    assert all(r['glow'] for r in after)
    for start, finish in zip(before, after):
        assert abs(start['x'] - finish['x']) <= 1 and abs(start['y'] - finish['y']) <= 1, (before,after)
    # Older messages time out without the next roster. The same stamps
    # cannot replay them, and a later countdown regains the usual paint.
    wait_for(lambda: js(page,"!document.querySelector('[data-spawn]')"))
    server.telemetry = {**spawned, 'gameClock':'10:04'}
    wait_for(lambda:js(page,"document.querySelector('#clock').textContent.trim()==='10:04'"))
    assert not js(page,"!!document.querySelector('[data-spawn],.hud-spawn-notice:not([hidden])')")
    server.telemetry = {**initial,'rift':{'id':'g:r2','phase':'warning','secondsUntil':12}}
    wait_for(lambda:js(page,"document.querySelector('#rift-warning:not([hidden])')?.textContent.includes('12')"))
    assert not js(page,"!!document.querySelector('[data-spawn]')")


@pytest.mark.parametrize('profile', ['deadlock-default', 'battle-report', 'paper'])
def test_timed_boss_and_patron_health_with_independent_shrine(hud, tmp_path, profile):
    view, page, packages, server, sample = hud
    if profile == 'paper':
        archive = tmp_path / 'paper.zip'
        run_path(str(ROOT / 'hud-presets/emd-paper-111/build.py'))['build'](archive)
        profile = packages.install(archive).id
    packages.activate(profile)
    server.set_language('en')
    url = server.url + '/hud/packages/' + profile + '/?case=objective-health'
    view.setUrl(QUrl(url))
    wait_for(lambda: js(page, f"location.href === {json.dumps(url)} && "
                              "document.querySelector('#clock')?.textContent === '12:00' && "
                              "!!document.querySelector('link[href=\"/hud-match-extras.css\"]')?.sheet"))
    # Advance only the renderer's wall clock. The timer must also run when
    # no new game frame or interaction arrives.
    base = int(time()*1000)
    js(page, f"window.testNow = {base}; Date.now = () => window.testNow")
    step = 0

    def send(ms, **fields):
        nonlocal step
        step += 1
        clock = f'27:{step:02d}'
        js(page, f"window.testNow = {base+ms}")
        server.telemetry = {**sample, 'matchId':'153785496', 'gameClock':clock, 'sampledAt':base+ms,
                            'selection':7, 'midBossAvailable':True, 'objectiveBars':[], **fields}
        wait_for(lambda: js(page, f"document.querySelector('#clock').textContent === '{clock}'"))

    def bars():
        return json.loads(js(page, """JSON.stringify([...document.querySelectorAll(
            '.hud-objective-meters:not([hidden]) .hud-objective-meter')].filter(e=>e.getClientRects().length)
            .map(e=>[e.dataset.kind,e.dataset.side,e.innerText.replace(/\\s+/g,' ')]))"""))

    def kinds():
        return [(kind,side) for kind,side,_ in bars()]

    king = {'2':{'phase':0,'current':11008,'maximum':13750}}
    send(0, patronHealth=king)
    assert kinds() == [('patron','2')]
    send(6000, patronHealth=king, selection=8)
    send(9999, patronHealth={'2':{'phase':0,'current':11200,'maximum':14000}})
    assert kinds() == [('patron','2')]
    send(10000, patronHealth=king)
    assert not bars(), 'A partial reading and a changed maximum are not new damage'
    send(11000, patronHealth={'2':{'phase':0,'percent':81}})
    assert not bars()
    send(12000, patronHealth=king)
    assert not bars(), 'Switching HP sources must not fake a hit'
    # Sub-percent damage, fresh frame with a repeated native on_damaged
    # flag, two teams, and a shrine in the same game.
    king['2']['current'] -= 1
    queen = {'kind':'patron','side':3,'phase':1,'percent':97,'basisPoints':9704,'damaged':True}
    send(13000, patronHealth=king, objectiveBars=[queen])
    assert kinds() == [('patron','2'),('patron','3')]
    assert '1/2' in bars()[0][2] and '2/2' in bars()[1][2]
    send(16000, patronHealth=king, objectiveBars=[{**queen,'basisPoints':9703}])
    send(23000, patronHealth=king, objectiveBars=[{**queen,'basisPoints':9703}])
    assert kinds() == [('patron','3')]
    send(26000, patronHealth=king, objectiveBars=[{**queen,'basisPoints':9703}])
    assert not bars()
    shrine = {'kind':'shield','side':3,'percent':28,'basisPoints':2812,'damaged':True}
    king['2']['current'] -= 1
    send(27000, patronHealth=king, objectiveBars=[shrine])
    assert kinds() == [('patron','2'),('shield','3')]
    assert 'SHRINE' in bars()[1][2] and '28%' in bars()[1][2]
    if profile == 'deadlock-default':
        assert js(page, """document.querySelector('.hud-objective-meters').getBoundingClientRect().top >=
                           document.querySelector('#rosters').getBoundingClientRect().bottom""")
    send(27500, objectiveBars=[shrine, {**shrine,'side':2,'percent':38,'basisPoints':3800}])
    assert kinds() == [('shield','2'),('shield','3')]
    assert '38%' in bars()[0][2] and '28%' in bars()[1][2]
    send(28000, patronHealth={'2':{'phase':2,'unavailable':True}}, objectiveBars=[shrine])
    assert kinds() == [('shield','3')]
    send(29000, patronHealth={'2':{'phase':1,'percent':100}})
    assert kinds() == [('patron','2')] and '2/2' in bars()[0][2]
    send(30000, patronHealth={'2':{'phase':1,'unavailable':True}})
    assert not bars()
    boss = {'kind':'midboss','percent':75,'basisPoints':7500,'damaged':True}
    send(31000, objectiveBars=[boss])
    send(40000, objectiveBars=[boss])
    assert kinds() == [('midboss','')]
    js(page, f"window.testNow = {base+41000}")
    wait_for(lambda: not bars())
    send(42000, objectiveBars=[boss])
    assert not bars()
    send(43000, objectiveBars=[{**boss,'basisPoints':7499}])
    assert kinds() == [('midboss','')]
    send(43100, midBossAvailable=False)
    assert not bars()
    side = next(t['side'] for t in sample['teams'] if any(
        p['name']==sample['selected']['player'] for p in t['players']))
    contact = {'midBossHealth':{'current':6200,'maximum':13000},
               'midBossEngagement':{'player':sample['selected']['player'],'side':side,
                                    'selection':7,'expiresAt':base+46200}}
    send(43200, **contact)
    assert kinds() == [('midboss','')]
    send(46500, **contact)
    assert kinds() == [('midboss','')], 'The 3s contact is shorter than the HP timeout'
    send(47000, **contact, selection=8)
    assert not bars(), 'Discard selected-player HP as soon as the camera changes'
    send(54000, **contact)
    assert not bars()
    send(55000, matchId='153785497', patronHealth=king)
    assert kinds() == [('patron','2')]
    send(55100, matchId='153785497', matchEnded=True, patronHealth=king)
    assert not bars()
