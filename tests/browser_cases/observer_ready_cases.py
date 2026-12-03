"""First-frame readiness and the desktop/OBS compositor on real Chromium."""
from copy import deepcopy
from threading import Event

import pytest
from PySide6.QtCore import QUrl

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
    server.set_observer_graphic('/overview/')
    wait_for(lambda: js(page, "!preparedOverview.hidden"))
    assert js(page, "preparedOverview.contentDocument.querySelectorAll('.player-card').length === 12")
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
    assert js(page, "document.querySelector('#observer-layer').hidden && !document.querySelector('#observer-layer').hasAttribute('src')")
