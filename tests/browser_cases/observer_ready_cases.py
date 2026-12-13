"""First-frame readiness and the desktop/OBS compositor on real Chromium."""
import json
from copy import deepcopy
from threading import Event

import pytest
from PySide6.QtCore import QUrl
from PySide6.QtTest import QTest

from battle_report_cases import hud, qt_application, js, wait_for
from tournament_analytics_cases import data
from observer_assist.tournaments import TournamentHistory


@pytest.mark.parametrize('route', [
    '/stats/', '/hero-stats/', '/player-card/', '/fight-recap/',
    '/purchases/', '/overview/', '/tournament-analytics/',
])
def test_first_visible_frame_has_data_and_initial_art(hud, route, monkeypatch):
    view, page, _, server, sample = hud
    server.set_tournament_history(TournamentHistory(data()))
    sample = deepcopy(sample)
    sample['selected']['purchaseHistory'] = [{'name':'Extra Health','gameSeconds':10}]
    server.telemetry = sample
    allow_data, allow_art = Event(), Event()
    original_events, original_route = server.events, server._route

    def delayed_events(*args, **kwargs):
        allow_data.wait(4)
        return original_events(*args, **kwargs)

    def delayed_route(address):
        if address.path == '/hud/packages/deadlock-default/icons.json':
            allow_art.wait(4)
        return original_route(address)

    monkeypatch.setattr(server, 'events', delayed_events)
    monkeypatch.setattr(server, '_route', delayed_route)
    # Preview fight data is a known fixture; other pages use real telemetry.
    url = route + ('?preview=1' if route == '/fight-recap/' else '')
    try:
        view.setUrl(QUrl(server.url + url))
        wait_for(lambda: js(page, f"location.pathname === '{route}' && Boolean(window.DeadlockGraphic)"))
        assert js(page, "document.body.style.visibility === 'hidden' && !document.documentElement.dataset.graphicReady")
        allow_data.set()
        if route != '/player-card/':
            assert js(page, "document.body.style.visibility === 'hidden' && !document.documentElement.dataset.graphicReady")
        allow_art.set()
        wait_for(lambda: js(page, "document.documentElement.dataset.graphicReady === '1'"))
        assert js(page, "getComputedStyle(document.body).visibility === 'visible' && !document.querySelector('main').hidden")
        if route in ('/stats/', '/hero-stats/'):
            assert js(page, "document.querySelectorAll('tbody tr').length === 12")
            if route == '/stats/':
                assert js(page, "Array.from(document.querySelectorAll('th:nth-child(8)')).every(e=>e.textContent==='Player DMG')")
        elif route == '/overview/':
            assert js(page, "document.querySelectorAll('.player-card').length === 12")
        elif route == '/fight-recap/':
            assert js(page, "document.querySelectorAll('tbody tr').length > 0 && document.querySelectorAll('#events li').length > 0")
        elif route == '/player-card/':
            assert js(page, "Boolean(document.querySelector('#name').textContent)")
        elif route == '/purchases/':
            assert js(page, "document.querySelector('#history').textContent.includes('Extra Health')")
        elif route == '/tournament-analytics/':
            assert js(page, "document.querySelector('h1').textContent === 'Winter Cup' && document.querySelectorAll('.section').length === 8")
    finally:
        allow_data.set()
        allow_art.set()


def test_composite_shares_operator_selection_and_reuses_prepared_frames(hud):
    view, page, _, server, sample = hud
    terminated = []
    page.renderProcessTerminated.connect(lambda status, code: terminated.append((str(status), code)))
    view.setUrl(QUrl(server.url + '/hud/'))
    # Essential HUD navigation precedes observer prewarming by design.
    # Independently bound both stages so a cold Windows Chromium base
    # navigation does not consume the child's entire preparation budget.
    wait_for(lambda: js(page, """(() => {
        const base=document.querySelector('#overlay');
        return Boolean(base && !base.hidden && base.contentDocument?.querySelector('#clock')?.textContent === '12:00');
    })()"""))
    try:
        wait_for(lambda: js(page, """Boolean(document.querySelector('#observer-layer')?.contentDocument?.querySelector('[data-graphic="/overview/"]')
            ?.contentDocument?.documentElement?.dataset.graphicReady === '1')"""))
    except pytest.fail.Exception:
        diagnostic = js(page, """JSON.stringify((() => {
            const doc = document.querySelector('#observer-layer')?.contentDocument;
            return {url:location.href, layer:doc?.URL, readyState:doc?.readyState,
                frames:Array.from(doc?.querySelectorAll('iframe') ?? [], f => {
                    const child = f.contentDocument;
                    return {name:f.dataset.graphic, url:child?.URL, readyState:child?.readyState,
                        graphicReady:child?.documentElement?.dataset.graphicReady,
                        helper:!!f.contentWindow?.DeadlockGraphic,
                        hidden:child?.body?.style.visibility,
                        main:child?.querySelector('main')?.hidden,
                        cards:child?.querySelectorAll('.player-card').length};
                })};
        })())""")
        pytest.fail(f'Prepared overlay not ready; renderer terminated={terminated}; {diagnostic}')
    assert js(page, """(function() {
        const layer = document.querySelector('#observer-layer');
        const base = document.querySelector('#overlay');
        window.preparedOverview = layer.contentDocument.querySelector('[data-graphic="/overview/"]');
        return Number(getComputedStyle(layer).zIndex) > Number(getComputedStyle(base).zIndex === 'auto' ? 0 : getComputedStyle(base).zIndex)
            && preparedOverview.hidden && preparedOverview.contentDocument.querySelectorAll('.player-card').length === 12;
    })()""")
    QTest.qWait(100)
    # The top center contains the static clock, outside the overview board and animated portraits.
    # Pixel comparison catches a full-screen tint or browser canvas even if
    # the CSS itself contains no backdrop-filter.
    before = view.grab().toImage().copy(view.width() * 2 // 5, 0, view.width() // 5, 25)
    server.set_observer_graphic('/overview/')
    wait_for(lambda: js(page, "!preparedOverview.hidden"))
    assert js(page, "preparedOverview.contentDocument.querySelectorAll('.player-card').length === 12")
    QTest.qWait(100)
    assert view.grab().toImage().copy(view.width() * 2 // 5, 0, view.width() // 5, 25) == before
    sample = deepcopy(sample)
    sample['gameClock'] = '15:42'
    server.telemetry = sample
    wait_for(lambda: js(page, "preparedOverview.contentDocument.querySelector('#clock').textContent === '15:42'"))
    server.set_observer_graphic('/stats/')
    wait_for(lambda: js(page, """preparedOverview.hidden &&
        !document.querySelector('#observer-layer').contentDocument.querySelector('[data-graphic="/stats/"]').hidden"""))
    sample = deepcopy(sample)
    sample['gameClock'] = '15:43'
    server.telemetry = sample
    wait_for(lambda: js(page, "preparedOverview.contentDocument.querySelector('#clock').textContent === '15:43'"))
    server.set_observer_graphic('/overview/')
    wait_for(lambda: js(page, "!preparedOverview.hidden"))
    assert js(page, """preparedOverview === document.querySelector('#observer-layer').contentDocument.querySelector('[data-graphic="/overview/"]')
        && preparedOverview.contentDocument.querySelector('#clock').textContent === '15:43'""")
    server.set_observer_graphic(None)
    wait_for(lambda: js(page, "preparedOverview.hidden"))
    view.setUrl(QUrl(server.url + '/hud/?desktop=1'))
    wait_for(lambda: js(page, "location.search === '?desktop=1'"))
    wait_for(lambda:js(page, "document.querySelector('#observer-layer')?.hidden && !document.querySelector('#observer-layer').hasAttribute('src')"))


def test_obs_capture_window_renders_readable_structures_even_when_native_data_drops(hud, tmp_path):
    """Actual transparent Window Capture must not depend on a game-owned badge."""
    from runpy import run_path
    from pathlib import Path
    from PySide6.QtCore import QObject, QCoreApplication, QEvent
    from observer_assist.hud_desktop import ObsCaptureWindow
    desktop_view, desktop_page, packages, server, sample = hud
    archive = tmp_path / 'capture-emd.zip'
    run_path(str(Path(__file__).resolve().parents[2] / 'hud-presets/pack.py'))['pack']('battle-report-emd', archive)
    packages.install(archive)
    packages.activate('battle-report-emd')
    sample = deepcopy(sample)
    sample.update(matchId='123456', nativeObjectivesVisible=True)
    for team in sample['teams']:
        team['structures'] = {'guardians': [True, True, False], 'walkers': [True, True, True], 'base': True, 'titan': True}
    server.telemetry = sample
    desktop_view.resize(1280, 720)
    desktop_view.setUrl(QUrl(server.url + '/hud/?desktop=1'))
    ready = """(() => {
        const f = document.querySelector('#overlay'), d = f?.contentDocument;
        const towers = d?.querySelector('.hud-structures');
        return Boolean(f && !f.hidden && d?.title === 'EMD.ONE' && towers && !towers.hidden &&
            d.defaultView.getComputedStyle(towers).visibility === 'visible' && towers.getBoundingClientRect().height >= 50 &&
            d.querySelectorAll('.hud-tower').length >= 12);
    })()"""
    # The capture window is opened by the operator while the game HUD is
    # already running. Complete the desktop navigation before starting the
    # second WebEngine surface so we verify both live consumers, not two
    # synthetic simultaneous cold-start navigations.
    wait_for(lambda: js(desktop_page, "innerWidth === 1280 && innerHeight === 720") and js(desktop_page, ready))
    owner = QObject()
    capture = ObsCaptureWindow(server.url, owner, size=(1280, 720))
    terminated = []
    capture.page.renderProcessTerminated.connect(lambda status, code: terminated.append((str(status), code)))
    capture.show()
    try:
        try:
            wait_for(lambda: js(capture.page, "Boolean(document.querySelector('#overlay')?.contentDocument?.querySelector('.hud-tower'))"))
        except pytest.fail.Exception:
            diagnostic = js(capture.page, """JSON.stringify((()=>{const f=document.querySelector('#overlay'),d=f?.contentDocument;
                return {url:location.href, state:document.readyState, base:d?.URL, baseState:d?.readyState, hidden:f?.hidden,
                    title:d?.title, clock:d?.querySelector('#clock')?.textContent, sheets:d?.styleSheets?.length,
                    graphics:document.querySelector('#observer-layer')?.contentDocument?.readyState};})())""")
            pytest.fail(f'Capture structure data not ready; renderer terminated={terminated}; {diagnostic}')
        wait_for(lambda: js(capture.page, "!document.querySelector('#overlay').hidden"))
        assert js(capture.page, ready), js(capture.page, """JSON.stringify((() => {
            const d = document.querySelector('#overlay').contentDocument, el = d.querySelector('.hud-structures');
            return {title:d.title, width:el.getBoundingClientRect().width, height:el.getBoundingClientRect().height,
                hidden:el.hidden, visibility:d.defaultView.getComputedStyle(el).visibility, markers:d.querySelectorAll('.hud-tower').length};
        })())""")
        assert capture.page.backgroundColor().alpha() == 0
        wait_for(lambda: js(desktop_page, "innerWidth === 1280 && innerHeight === 720") and js(desktop_page, ready))
        # At the same resolution, both consumers must paint the exact same
        # structure layout and team colors, not a separate OBS approximation.
        metric = """JSON.stringify((() => {
            const d=document.querySelector('#overlay').contentDocument, panel=d.querySelector('.hud-structures');
            const r=panel.getBoundingClientRect(), css=d.defaultView.getComputedStyle(panel);
            return {diameter:Math.round(r.width), background:css.backgroundColor, border:css.borderColor,
                markers:[...panel.querySelectorAll('.hud-tower')].map(m => {
                    const b=m.getBoundingClientRect(), style=d.defaultView.getComputedStyle(m);
                    return [m.className, Math.round(b.x-r.x),Math.round(b.y-r.y),Math.round(b.width),Math.round(b.height),
                        style.backgroundColor,style.color,style.transform];
                })};
        })())"""
        assert js(capture.page, metric) == js(desktop_page, metric)
        from time import time
        selected_side = next(team['side'] for team in sample['teams']
                             if any(p['name']==sample['selected']['player'] for p in team['players']))
        target_side=5-selected_side
        marker={'player':sample['selected']['player'],'side':selected_side}
        sample.update(midBossAvailable=True,midBossHealth={'current':6300,'maximum':13000},
                      midBossSpawnedAt=int(time()*1000),
                      patronHealth={str(target_side):{'phase':1,'current':5100,'maximum':12000}})
        server.telemetry=sample
        for surface in (capture.page,desktop_page):
            wait_for(lambda:js(surface,"""(() => {
                const d=document.querySelector('#overlay').contentDocument;
                return !!d.querySelector('[data-spawn=boss]:not([hidden])') && !d.querySelector('.hud-boss-hp,.hud-boss-meter') &&
                    !d.querySelector('.hud-patron-pair');
            })()"""))
        sample=deepcopy(sample)
        sample['midBossEngagement']={**marker,'expiresAt':int(time()*1000)+3000}
        sample['gameClock']='12:02'
        server.telemetry=sample
        for surface in (capture.page,desktop_page):
            wait_for(lambda:js(surface,"""(() => {
                const d=document.querySelector('#overlay').contentDocument;
                return d.querySelector('#clock')?.textContent==='12:02' && !d.querySelector('.hud-boss-hp,.hud-boss-meter');
            })()"""))
        sample=deepcopy(sample)
        sample.pop('midBossEngagement',None)
        sample['patronEngagement']={**marker,'targetSide':target_side,'phase':1,'expiresAt':int(time()*1000)+3000}
        sample['gameClock']='12:03'
        server.telemetry=sample
        for surface in (capture.page,desktop_page):
            wait_for(lambda:js(surface,"""(() => {
                const d=document.querySelector('#overlay').contentDocument;
                return d.querySelector('#clock')?.textContent==='12:03' && !d.querySelector('.hud-boss-hp,.hud-boss-meter');
            })()"""))
        # End the encounter before measuring the unrelated Alt+6 composite.
        # Let the separate spawn announcement expire before comparing the
        # exact top-strip pixels; no custom objective HP is ever painted.
        sample=deepcopy(sample)
        sample.pop('midBossEngagement',None)
        sample.pop('patronEngagement',None)
        sample.pop('midBossSpawnedAt',None)
        server.telemetry=sample
        for surface in (capture.page,desktop_page):
            wait_for(lambda:js(surface,"""(() => {
                const d=document.querySelector('#overlay').contentDocument;
                return !d.querySelector('.hud-boss-hp,.hud-boss-meter') && !d.querySelector('[data-spawn]');
            })()"""))
        # Test the actual window capture surface, not just the standalone URL.
        wait_for(lambda: js(capture.page, "document.querySelector('#observer-layer')?.contentDocument?.querySelector('[data-graphic=\"/overview/\"]')?.contentDocument?.documentElement?.dataset.graphicReady === '1'"))
        def stable_top_pixels():
            # Two renderer surfaces and the observer iframe compositor can
            # return the previous composited frame immediately after a DOM
            # update. Compare the exact same settled pixels, never a tolerance.
            from time import monotonic
            last, since = None, None
            def ready_pixels():
                nonlocal last, since
                if not js(capture.page, "document.querySelector('#overlay')?.contentDocument?.fonts?.status==='loaded'"):
                    last, since = None, None
                    return None
                image = capture.view.grab().toImage().copy(capture.view.width()*2//5,0,capture.view.width()//5,25)
                if last is None or image != last:
                    last, since = image, monotonic()
                    return None
                return image if monotonic()-since >= .12 else None
            return wait_for(ready_pixels)
        before = stable_top_pixels()
        server.set_observer_graphic('/overview/')
        wait_for(lambda: js(capture.page, "document.querySelector('#observer-layer').contentDocument.querySelector('[data-graphic=\"/overview/\"]').hidden === false"))
        after=stable_top_pixels()
        if after != before:
            before.save(str(tmp_path/'hud-top-before.png'))
            after.save(str(tmp_path/'hud-top-after.png'))
        assert after == before
        server.set_observer_graphic(None)
        wait_for(lambda: js(capture.page, "document.querySelector('#observer-layer').contentDocument.querySelector('[data-graphic=\"/overview/\"]').hidden === true"))
        # The native widget may stop publishing while the match continues.
        # The capture must not suddenly lose the entire block as a result.
        gap = deepcopy(sample)
        gap['gameClock'] = '12:04'
        gap.pop('patronHealth',None)
        gap.pop('midBossEngagement',None)
        gap.pop('patronEngagement',None)
        for team in gap['teams']:
            team.pop('structures')
        server.telemetry = gap
        wait_for(lambda: js(capture.page, "document.querySelector('#overlay')?.contentDocument?.querySelector('#clock')?.textContent === '12:04'"))
        assert js(capture.page, ready)
        assert js(capture.page,"!document.querySelector('#overlay').contentDocument.querySelector('.hud-boss-hp,.hud-boss-meter')")
        capture.set_size((1920, 1080))
        desktop_view.resize(1920, 1080)
        wait_for(lambda: js(capture.page, "innerWidth === 1920 && innerHeight === 1080"))
        assert js(capture.page, ready)
        wait_for(lambda: js(capture.page, "document.querySelector('#overlay').contentDocument.querySelector('.hud-structures').getBoundingClientRect().height >= 68"))
        wait_for(lambda: js(desktop_page, "innerWidth === 1920 && innerHeight === 1080 && document.querySelector('#overlay').contentDocument.querySelector('#clock').textContent === '12:04'"))
        wait_for(lambda: js(desktop_page, metric) == js(capture.page, metric))
        gap=deepcopy(gap)
        gap['gameClock']='12:05'
        gap['selected']['killStreak']=4
        server.telemetry=gap
        flame_position="""(() => {
            const d=document.querySelector('#overlay').contentDocument;
            const p=d.querySelector('.roster-portrait[data-streak="4"]');
            if (!p) return null;
            const style=d.defaultView.getComputedStyle(p,'::before');
            const reduced=d.defaultView.matchMedia('(prefers-reduced-motion: reduce)').matches;
            return style.backgroundImage.includes('/hud-streak-ring.svg') &&
                style.animationName===(reduced?'none':'hud-streak-flow')
                ? JSON.stringify({reduced:reduced,position:style.backgroundPositionX}) : null;
        })()"""
        import json
        for surface in (capture.page,desktop_page):
            first=wait_for(lambda:js(surface,flame_position))
            if not json.loads(first)['reduced']:
                wait_for(lambda:(value:=js(surface,flame_position)) and value!=first)
    finally:
        capture.close()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_compositor_fades_ready_frames_and_reverses_rapid_toggles(hud):
    view, page, _, server, _ = hud
    server.set_observer_fade_ms(1000)
    view.setUrl(QUrl(server.url + '/hud/graphics/'))
    wait_for(lambda: js(page, """(() => {
        window.a = document.querySelector('[data-graphic="/overview/"]');
        window.b = document.querySelector('[data-graphic="/stats/"]');
        return a?.contentDocument?.documentElement.dataset.graphicReady === '1' &&
            b?.contentDocument?.documentElement.dataset.graphicReady === '1';
    })()"""))
    assert js(page, 'a.hidden && b.hidden')
    server.set_observer_graphic('/overview/')
    wait_for(lambda: js(page, '!a.hidden && +getComputedStyle(a).opacity > .05 && +getComputedStyle(a).opacity < .95'))
    assert js(page, "a.contentDocument.querySelectorAll('.player-card').length === 12")
    assert js(page, 'a.getBoundingClientRect().width === innerWidth && a.getBoundingClientRect().height === innerHeight')
    server.set_observer_graphic('/stats/')
    wait_for(lambda: js(page, '!b.hidden && +getComputedStyle(b).opacity > .05 && +getComputedStyle(b).opacity < .95'))
    server.set_observer_graphic('/overview/')
    wait_for(lambda: js(page, '!a.hidden && +getComputedStyle(a).opacity === 1 && b.hidden'))
    server.set_observer_graphic(None)
    wait_for(lambda: js(page, '!a.hidden && +getComputedStyle(a).opacity > .05 && +getComputedStyle(a).opacity < .95'))
    server.set_observer_graphic('/overview/')
    wait_for(lambda: js(page, '!a.hidden && +getComputedStyle(a).opacity === 1 && b.hidden'))
    server.set_observer_fade_ms(0)
    server.set_observer_graphic(None)
    wait_for(lambda: js(page, 'a.hidden && a.getAnimations().length === 0'))
    server.set_observer_graphic('/overview/')
    wait_for(lambda: js(page, '!a.hidden && +getComputedStyle(a).opacity === 1 && a.getAnimations().length === 0'))


def test_purchase_dock_fades_with_content_retained(hud):
    _, page, _, server, sample = hud
    server.set_observer_fade_ms(1000)
    sample = deepcopy(sample)
    sample['selected']['purchaseHistory'] = [{'name':'Extra Health', 'gameSeconds':120}]
    server.telemetry = sample
    assert server.toggle_purchase_history()
    wait_for(lambda: js(page, """(() => {
        window.dock = document.getElementById('purchase-history');
        return !dock.hidden && +getComputedStyle(dock).opacity > .05 && +getComputedStyle(dock).opacity < .95;
    })()"""))
    assert js(page, "dock.querySelector('time').textContent") == '2:00'
    wait_for(lambda: js(page, '+getComputedStyle(dock).opacity === 1'))
    assert not server.toggle_purchase_history()
    wait_for(lambda: js(page, '!dock.hidden && +getComputedStyle(dock).opacity > .05 && +getComputedStyle(dock).opacity < .95'))
    assert js(page, "dock.querySelector('time').textContent") == '2:00'
    assert server.toggle_purchase_history()
    wait_for(lambda: js(page, '!dock.hidden && +getComputedStyle(dock).opacity === 1'))
    assert js(page, "dock === document.getElementById('purchase-history')")
    server.set_observer_fade_ms(0)
    assert not server.toggle_purchase_history()
    wait_for(lambda: js(page, 'dock.hidden && dock.getAnimations().length === 0'))


def test_selected_cold_graphic_remains_hidden_until_ready(hud, monkeypatch):
    view, page, _, server, _ = hud
    server.set_observer_fade_ms(500)
    server.set_observer_graphic('/overview/')
    allow_art = Event()
    original_route = server._route

    def delayed_route(address):
        if address.path == '/hud/packages/deadlock-default/icons.json':
            allow_art.wait(4)
        return original_route(address)

    monkeypatch.setattr(server, '_route', delayed_route)
    try:
        view.setUrl(QUrl(server.url + '/hud/graphics/'))
        wait_for(lambda: js(page, """(() => {
            window.cold = document.querySelector('[data-graphic="/overview/"]');
            return !!cold?.contentWindow?.DeadlockGraphic;
        })()"""))
        assert js(page, "cold.hidden && !cold.contentDocument.documentElement.dataset.graphicReady")
        allow_art.set()
        wait_for(lambda: js(page, '!cold.hidden'))
        assert js(page, "cold.contentDocument.documentElement.dataset.graphicReady === '1' && cold.contentDocument.querySelectorAll('.player-card').length === 12")
    finally:
        allow_art.set()


def test_browser_capture_and_native_graphics_share_live_fade(hud):
    """The real capture window and composed browser use the same toggle as the
    spectator's native prewarmed graphics surface, not independent controls."""
    from PySide6.QtCore import QCoreApplication, QEvent
    from PySide6.QtWidgets import QWidget
    from observer_assist.hud_desktop import ObsCaptureWindow
    from observer_assist.observer_graphics import ObserverGraphics

    view, browser, _, server, _ = hud
    server.set_observer_fade_ms(1000)
    owner = QWidget()
    capture = ObsCaptureWindow(server.url, owner, size=(1280, 720))
    graphics = ObserverGraphics(owner, lambda: server, lambda: '')
    composite = """document.querySelector('#observer-layer')?.contentDocument"""
    setup = """(() => {
        const host = HOST;
        window.fadeFrame = host?.querySelector('[data-graphic="/overview/"]');
        return fadeFrame?.contentDocument?.documentElement?.dataset.graphicReady === '1'
    })()"""
    base_ready = """Boolean(document.querySelector('#overlay')?.contentDocument?.querySelector('#clock')?.textContent === '12:00')"""
    try:
        view.setUrl(QUrl(server.url + '/hud/'))
        wait_for(lambda: js(browser, base_ready))
        wait_for(lambda: js(browser, setup.replace('HOST', composite)))
        capture.show()
        wait_for(lambda: js(capture.page, base_ready))
        wait_for(lambda: js(capture.page, setup.replace('HOST', composite)))
        native = graphics.prepare(server)
        wait_for(lambda: js(native.page, setup.replace('HOST', 'document')))
        pages = (browser, capture.page, native.page)

        def alpha_test(condition):
            return all(js(page, f"""(() => {{
                const frame = fadeFrame;
                const a = +frame.ownerDocument.defaultView.getComputedStyle(frame).opacity;
                return {condition};
            }})()""") for page in pages)

        def ready():
            return alpha_test("!frame.hidden && a > .02 && a < .98 && frame.contentDocument.querySelectorAll('.player-card').length === 12")

        graphics.toggle('/overview/')
        wait_for(ready)
        wait_for(lambda: alpha_test("!frame.hidden && a === 1"))
        graphics.toggle('/overview/')
        wait_for(ready)
        wait_for(lambda: alpha_test("frame.hidden && a === 0"))
        server.set_observer_fade_ms(0)
        graphics.toggle('/overview/')
        wait_for(lambda: alpha_test("!frame.hidden && a === 1"))
        graphics.toggle('/overview/')
        wait_for(lambda: alpha_test("frame.hidden && a === 0"))
    finally:
        graphics.stop()
        capture.close()
        owner.close()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_composite_reloads_only_changed_shipped_graphic_revision(hud):
    view, page, _, server, sample = hud
    server.set_observer_fade_ms(0)
    server.set_observer_graphic('/overview/')
    view.setUrl(QUrl(server.url + '/hud/'))
    wait_for(lambda: js(page, "document.querySelector('#overlay')?.contentDocument?.querySelector('#clock')?.textContent === '12:00'"))
    wait_for(lambda: js(page, """(() => {
        const f = document.querySelector('#observer-layer')?.contentDocument?.querySelector('[data-graphic="/overview/"]');
        return !!f && !f.hidden && f.contentDocument.documentElement.dataset.graphicReady === '1';
    })()"""))
    assert js(page, """(() => {
        window.baseDoc = document.querySelector('#overlay').contentDocument;
        window.observerDoc = document.querySelector('#observer-layer').contentDocument;
        return /^[0-9a-f]{16}$/.test(new URL(observerDoc.URL).searchParams.get('v'));
    })()""")
    updated = deepcopy(sample)
    updated['gameClock'] = '12:01'
    server.telemetry = updated
    wait_for(lambda: js(page, "baseDoc.querySelector('#clock').textContent === '12:01'"))
    server.set_observer_fade_ms(100)
    QTest.qWait(350)
    assert js(page, "observerDoc === document.querySelector('#observer-layer').contentDocument")
    # Simulate the next installed release while this browser never navigates.
    server._observer_revision = 'next-release'
    wait_for(lambda: js(page, """(() => {
        const doc = document.querySelector('#observer-layer').contentDocument;
        const f = doc?.querySelector('[data-graphic="/overview/"]');
        return doc !== observerDoc && doc.URL.includes('v=next-release') && !!f && !f.hidden &&
            f.contentDocument.documentElement.dataset.graphicReady === '1' &&
            f.contentDocument.querySelector('#clock').textContent === '12:01';
    })()"""))
    assert js(page, "baseDoc === document.querySelector('#overlay').contentDocument")


def test_native_kill_log_delta_reaches_live_browser_before_next_roster(hud, tmp_path):
    """A real console packet traverses the incremental reader, receiver SSE,
    and HUD render callback without waiting for the periodic roster frame."""
    import json
    from pathlib import Path
    from time import monotonic, time_ns
    from observer_assist.panorama_health import PanoramaHealthLog
    _, page, _, server, sample = hud
    log_path = tmp_path / 'console.log'
    log_path.touch()
    reader = PanoramaHealthLog(log_path)

    def publish(kind, **payload):
        packet = {'version': 1, 'kind': kind, 'stream': 'feed-latency', **payload}
        # Use the same chunk encoding and line limit as the native sampler.
        encoded = json.dumps(packet, ensure_ascii=True, separators=(',', ':'))
        chunks = [encoded[pos:pos+650] for pos in range(0,len(encoded),650)]
        with log_path.open('a', encoding='utf-8') as log:
            for index, chunk in enumerate(chunks):
                log.write('[DOA-TELEMETRY-PART] ' + json.dumps({
                    'session':'feed-latency','sequence':sequences[kind],
                    'total':len(chunks),'index':index,'part':chunk,
                }) + '\n')
        reader.poll()
        server.publish(reader.telemetry(), match_id='123456789')

    sequences = {'roster':1,'frame':2,'world-feed-delta':3}
    publish('roster', gameClock='12:00', teams=sample['teams'])
    publish('frame', gameClock='12:00', selected=sample['selected'], sampledAt=time_ns()//1_000_000, selection=1)
    wait_for(lambda: js(page, "document.querySelector('#clock').textContent === '12:00'"))
    assert js(page, "!document.querySelector('[data-event-id=\"feed-latency:feed:1\"]')")
    started = monotonic()
    publish('world-feed-delta', events=[{'id':'feed-latency:feed:1','kind':'kill','at':time_ns()//1_000_000,
        'gameClock':'12:00','actor':sample['teams'][0]['players'][0]['name'],'actorSide':2,
        'target':sample['teams'][1]['players'][0]['name'],'targetSide':3}])
    wait_for(lambda: js(page, "Boolean(document.querySelector('[data-event-id=\"feed-latency:feed:1\"]'))"))
    elapsed_ms = round((monotonic()-started)*1000)
    print(f'Native log delta -> SSE -> rendered event: {elapsed_ms} ms')
    # The test deliberately publishes no intervening roster/frame. The
    # 750ms native roster interval cannot be a prerequisite for live kills.
    assert js(page, "document.querySelector('#clock').textContent === '12:00'")


@pytest.mark.parametrize('profile',['battle-report','battle-report-emd'])
def test_terminal_minimap_snapshot_is_shared_by_desktop_and_actual_obs_only_until_end(hud,tmp_path,profile):
    from time import time
    from pathlib import Path
    from runpy import run_path
    from PySide6.QtCore import QObject, QCoreApplication, QEvent, QTimer
    from observer_assist.hud_desktop import ObsCaptureWindow
    from observer_assist.minimap_graphics import minimap_preview
    desktop_view,page,packages,server,sample=hud
    if profile=='battle-report-emd':
        archive=tmp_path/'map-emd.zip'
        run_path(str(Path(__file__).resolve().parents[2]/'hud-presets/pack.py'))['pack'](profile,archive)
        packages.install(archive);packages.activate(profile)
    class Capture:
        def __init__(self):
            self.last=None
            self.calls=[]
        def frame(self,match,perspective=None,colors=None,*,hold=False):
            self.last=match;self.calls.append(match)
            return minimap_preview()
        def transition_frame(self,match,perspective=None,colors=None):
            return (minimap_preview(),(.78,.65,.20,.33)) if match==self.last else None
    native=Capture();server._minimap=native
    server.publish(sample,match_id='map-live')
    desktop_view.resize(1280,720)
    desktop_view.setUrl(QUrl(server.url+'/hud/?desktop=1'))
    wait_for(lambda:js(page,"innerWidth===1280 && Boolean(document.querySelector('#overlay:not([hidden])')?.contentDocument?.querySelector('#hud:not([hidden])'))"))
    owner=QObject()
    obs=ObsCaptureWindow(server.url,owner,size=(1280,720))
    obs.show()
    try:
        wait_for(lambda:js(obs.page,"Boolean(document.querySelector('#overlay:not([hidden])')?.contentDocument?.querySelector('#hud:not([hidden])'))"))
        def state(**extra):
            server.set_minimap_state({'stream':'sample-native','generation':1,'sampledAt':int(time()*1000),
                'enabled':True,'visible':True,'ended':False,**extra})
        # Native Panorama emits an updated lifecycle sample every 250ms.
        # One artificial packet expires after 1250ms, before a slower Windows
        # Chromium compositor can make its first map request. Keep the test
        # stream alive, as the game does, until the real capture is warmed.
        state()
        live_samples = QTimer()
        live_samples.setInterval(250)
        live_samples.timeout.connect(state)
        live_samples.start()
        try:
            wait_for(lambda:len(native.calls)>0)
        finally:
            live_samples.stop()
        for surface in (page,obs.page):
            assert js(surface,"document.querySelector('#terminal-minimap').hidden")
        state(visible=False,terminalUntil=int(time()*1000)+8000)
        # The native roster can already have disappeared; same match and
        # explicit terminal marker still keep the last verified map.
        server.publish(None,match_id='map-live')
        for surface in (page,obs.page):
            wait_for(lambda:js(surface,"!document.querySelector('#terminal-minimap').hidden && document.querySelector('#terminal-minimap').naturalWidth>0"))
        measure="""JSON.stringify((() => {
            const e=document.querySelector('#terminal-minimap'),r=e.getBoundingClientRect();
            return {rect:[r.x/innerWidth,r.y/innerHeight,r.width/innerWidth,r.height/innerHeight],
                image:e.getAttribute('src'),hidden:e.hidden};
        })())"""
        import json
        left=json.loads(js(page,measure));right=json.loads(js(obs.page,measure))
        assert left==right and left['hidden'] is False
        assert all(abs(a-b)<.002 for a,b in zip(left['rect'],(.78,.65,.20,.33))),left
        state(visible=False,ended=True)
        for surface in (page,obs.page):
            wait_for(lambda:js(surface,"document.querySelector('#terminal-minimap').hidden && !document.querySelector('#terminal-minimap').hasAttribute('src')"))
        # A new match cannot reuse the old map, even on a terminal status.
        server.publish(sample,match_id='map-next')
        state(generation=2,visible=False,terminalUntil=int(time()*1000)+8000)
        QTest.qWait(700)
        assert all(js(surface,"document.querySelector('#terminal-minimap').hidden") for surface in (page,obs.page))
    finally:
        obs.close()
        QCoreApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete)


@pytest.mark.parametrize('package_id,variant', [('deadlock-default',''),('battle-report','center-vitals')])
def test_open_overlay_renders_selected_variant_before_match_then_automatically_live(hud,package_id,variant):
    from types import SimpleNamespace
    from PySide6.QtCore import QObject, QCoreApplication, QEvent, Qt
    from observer_assist.capture import WindowSnapshot
    from observer_assist.hud_desktop import ObsCaptureWindow
    from observer_assist.profile import Rect
    _,_,packages,server,sample=hud
    packages.activate(package_id)
    packages.set_variant(package_id,variant)
    server.telemetry=None
    owner=QObject()
    capture=ObsCaptureWindow(server.url,owner,live_available=server.hud_live_available)
    capture.show()
    try:
        def actual_clock():
            return js(capture.page, """document.querySelector('#overlay')?.contentDocument?.querySelector('#clock')?.textContent?.trim()""")
        wait_for(lambda: js(capture.page, """Boolean(!document.querySelector('#overlay')?.hidden && document.querySelector('#overlay')?.contentDocument?.querySelector('#clock'))""") and actual_clock()=='14:32')
        assert js(capture.page, "location.search === '?preview=1'")
        assert capture.view.windowFlags() & Qt.WindowType.WindowTransparentForInput
        assert capture.view.windowFlags() & Qt.WindowType.WindowDoesNotAcceptFocus
        assert capture.view.windowFlags() & Qt.WindowType.WindowStaysOnTopHint
        if variant:
            assert js(capture.page, "document.querySelector('#overlay').src.includes('variant=center-vitals')")
        # Exact same real capture window and title remain when native data arrives.
        handle=int(capture.view.winId())
        import sys
        if sys.platform=='win32':
            from ctypes import WinDLL, wintypes, c_int, c_long
            get_style=WinDLL('user32').GetWindowLongW
            get_style.argtypes=[wintypes.HWND,c_int];get_style.restype=c_long
            style=get_style(handle,-20)
            # Actual native HWND, not just Qt's requested flags.
            assert style & 0x20, 'OBS surface must be WS_EX_TRANSPARENT'
            assert style & 0x08000000, 'OBS surface must be WS_EX_NOACTIVATE'
            assert style & 0x00040000, 'Standalone capture must have its own taskbar entry'
            assert style & 0x8, 'Capture must remain above the active game (WS_EX_TOPMOST)'
            assert not style & 0x80, 'Capture must not be a tool window'
        live=deepcopy(sample);live['gameClock']='15:43'
        server.telemetry=live
        wait_for(lambda: js(capture.page, "location.search === ''") and actual_clock()=='15:43')
        assert int(capture.view.winId())==handle
        assert capture.view.windowTitle()=='Deadlock HUD — OBS Capture'
        if variant:
            assert js(capture.page, "document.querySelector('#overlay').src.includes('variant=center-vitals')")
        # With the game back in front, a late WebEngine visibility change
        # must recover on the next poll and retain the same live document.
        original_api = capture.api
        foreground = WindowSnapshot(20, 42, Rect(0, 0, 1280, 720), 96, True, False, 'Deadlock')
        capture.api = SimpleNamespace(foreground_snapshot=lambda: foreground, overlay_needs_restore=lambda *_: False)
        try:
            page_id = js(capture.page, 'performance.timeOrigin')
            capture.page.setVisible(False)
            assert not capture.page.isVisible()
            capture._refresh_source()
            assert capture.page.isVisible()
            assert js(capture.page, 'performance.timeOrigin') == page_id
            assert actual_clock() == '15:43'
            assert int(capture.view.winId()) == handle
        finally:
            capture.api = original_api
        server.telemetry=None
        QTest.qWait(500)
        assert js(capture.page, "location.search === ''"), 'Loss of live signal must not display demo on air'
    finally:
        capture.close()
        QCoreApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete)


def test_capture_and_manager_views_share_http_connections(hud, monkeypatch, tmp_path):
    """Opening the editor with the capture on air cannot exhaust Chromium's sockets."""
    from time import monotonic, sleep
    from types import SimpleNamespace

    from PySide6.QtCore import QCoreApplication, QEvent, QObject
    from PySide6.QtWebEngineWidgets import QWebEngineView
    from observer_assist.capture import WindowSnapshot
    from observer_assist.hud_desktop import HudPage, ObsCaptureWindow
    from observer_assist.profile import Rect

    desktop, desktop_page, _, server, sample = hud
    # This fixture has no game installation. Answer the catalog request
    # successfully so Chromium can settle the window's initial requests.
    (tmp_path / 'catalog.json').write_text('{}', encoding='utf-8')
    server.publish(deepcopy(sample), match_id='152452425')
    owner = QObject()
    capture = ObsCaptureWindow(server.url, owner, live_available=server.hud_live_available)
    auxiliary = []
    streams = []
    terminated = []
    capture.page.renderProcessTerminated.connect(lambda status, code: terminated.append(('capture', str(status), code)))
    events = server.events

    def remember_stream(request, *args, **kwargs):
        streams.append(request.path)
        return events(request, *args, **kwargs)

    monkeypatch.setattr(server, 'events', remember_stream)

    def surface(page):
        return js(page, """JSON.stringify((() => {
            const frame = document.querySelector('#overlay');
            const child = frame?.contentDocument;
            return {url: location.href, source: child?.URL, hidden: frame?.hidden,
                board: child?.querySelector('#hud')?.hidden,
                clock: child?.querySelector('#clock')?.textContent};
        })())""")

    def visible_clock(page):
        state = json.loads(surface(page) or '{}')
        return state.get('clock') if state.get('hidden') is False and state.get('board') is False else None

    def pump():
        QCoreApplication.processEvents()
        sleep(0.01)  # Let the in-process Python HTTP threads serve Qt Chromium.

    def await_clock(page, clock):
        deadline = monotonic() + 25
        while monotonic() < deadline:
            if visible_clock(page) == clock:
                return
            pump()
        pytest.fail(f'Expected visible clock {clock}; {surface(page)}, SSE={streams}, terminated={terminated}')

    def advance_match(seconds):
        end = monotonic() + seconds
        tick = monotonic()
        clock = deepcopy(sample)
        elapsed = 0
        while monotonic() < end:
            if monotonic() >= tick:
                assert capture.view.isVisible() and visible_clock(capture.page), (surface(capture.page), streams, terminated)
                elapsed += 1
                clock['gameClock'] = f'12:{elapsed:02d}'
                server.publish(deepcopy(clock), match_id='152452425')
                tick += 1
            pump()
        return clock['gameClock']

    try:
        capture.show()
        # Exercise the live capture alone first, including its Windows
        # foreground-game maintenance path, past the reported ~15 seconds.
        foreground = WindowSnapshot(20, 42, Rect(0, 0, 1280, 720), 96, True, False, 'Deadlock')
        capture.api = SimpleNamespace(foreground_snapshot=lambda: foreground, overlay_needs_restore=lambda *_: False)
        await_clock(capture.page, '12:00')
        clock = advance_match(18)
        assert visible_clock(capture.page), (surface(capture.page), streams, terminated)
        await_clock(capture.page, clock)
        desktop.setUrl(QUrl(server.url + '/hud/?desktop=1'))
        await_clock(desktop_page, clock)
        for route in ('/hud/graphics/', '/hud/?fit=1&graphics=0&poll=1', '/hud/?preview=1&fit=1&editorMinimap=1'):
            view = QWebEngineView()
            page = HudPage(server.url, view, operator_preview=route.startswith('/hud/?'))
            page.renderProcessTerminated.connect(lambda status, code, name=route: terminated.append((name, str(status), code)))
            view.setPage(page)
            auxiliary.append((view, page))
            view.resize(640, 360)
            view.show()
            view.setUrl(QUrl(server.url + route))
            if route.startswith('/hud/?'):
                await_clock(page, '14:32' if 'preview=1' in route else clock)
        # Previously six active SSE streams blocked the metadata poll for
        # these pages. Let more than one failure-and-retry interval pass.
        deadline = monotonic() + 16
        while monotonic() < deadline:
            pump()
        for page in [capture.page, desktop_page, *(page for _, page in auxiliary[1:])]:
            assert visible_clock(page), (surface(page), streams, terminated)
        clock = deepcopy(sample)
        clock['gameClock'] = '15:43'
        server.publish(clock, match_id='152452425')
        for page in (capture.page, desktop_page, auxiliary[1][1]):
            await_clock(page, '15:43')
    finally:
        capture.close()
        for view, _ in auxiliary:
            view.close()
            view.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


@pytest.mark.parametrize('package_id', ['deadlock-default', 'battle-report'])
def test_desktop_display_capture_and_rejoined_camera(hud, package_id):
    """Use the actual click-through desktop window on the native Windows job."""
    import sys
    from PySide6.QtCore import QCoreApplication, QEvent
    from observer_assist.hud_desktop import DesktopHud

    owner, _, packages, server, sample = hud
    packages.activate(package_id)
    for team in sample['teams']:
        for player in team['players']:
            player.pop('displayName', None)
    sample['selected'].pop('displayName', None)
    sample.update(matchEnded=False, nativeMatchLive=True)
    mid = '153760034'
    server.publish(deepcopy(sample), match_id=mid)
    overlay = DesktopHud(server.url, owner, exclude_capture=False, live_available=server.hud_live_available)
    overlay.start()
    try:
        def visible_player():
            return js(overlay.page, """(() => {
                const child = document.querySelector('#overlay:not([hidden])')?.contentDocument;
                return child?.querySelector('#player:not([hidden]) #player-name')?.textContent?.trim();
            })()""")
        wait_for(lambda: (visible_player() or '').startswith('Начало'))
        assert js(overlay.page, "location.search === '?desktop=1'")
        def check_capture():
            if sys.platform == 'win32':
                from ctypes import byref, wintypes
                from PySide6.QtGui import QGuiApplication
                if QGuiApplication.platformName() != 'windows':
                    return
                handle = int(overlay.view.winId())
                flags = wintypes.DWORD(0xffffffff)
                assert overlay.api.u.GetWindowDisplayAffinity(handle, byref(flags))
                assert flags.value == 0, 'Display Capture needs WDA_NONE for the desktop HUD'
                style = overlay.api.u.GetWindowLongW(handle, -20)
                assert style & 0x20 and style & 0x08000000  # click-through, no activation
        check_capture()
        overlay.view.hide()
        overlay.refresh()
        overlay.reassert_layer()
        check_capture()
        server.publish(None, match_id='153767483')
        for index, name in enumerate(('AmberPlayer', 'SapphirePlayer')):
            sample['teams'][index]['players'][1]['name'] = name
            sample['selected'].update(player=name, side=index+2)
            sample.update(gameClock='6:4'+str(index+1),selection=235+index)
            server.publish(deepcopy(sample), match_id='153767483')
            wait_for(lambda: visible_player() == name)
        check_capture()
    finally:
        overlay.close()
        QCoreApplication.sendPostedEvents(None,QEvent.Type.DeferredDelete)
