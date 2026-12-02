"""Observer desktop graphics: exercise the real HTTP pages in Chromium."""
import json
from copy import deepcopy

import pytest
from PySide6.QtCore import QUrl

from battle_report_cases import hud, qt_application, js, wait_for


@pytest.mark.parametrize('route', ['/stats/', '/hero-stats/', '/player-card/'])
@pytest.mark.parametrize('size', [(1280, 720), (1920, 1080), (2560, 1440), (3440, 1440)])
def test_desktop_statistics_reserve_top_and_bottom_hud(hud, route, size):
    view, page, _, server, _ = hud
    view.resize(*size)
    view.setUrl(QUrl(server.url + route + '?observer=1&preview=1'))
    wait_for(lambda: js(page, f"location.pathname === {json.dumps(route)} && Boolean(document.querySelector('main:not([hidden])'))"))
    geometry = json.loads(js(page, '''JSON.stringify((() => {
        const main = document.querySelector('main');
        const rect = main.getBoundingClientRect();
        return {top: rect.top / innerHeight, bottom: rect.bottom / innerHeight,
                visible: main.clientHeight >= main.scrollHeight - 1};
    })())'''))
    assert geometry['top'] >= .22
    assert geometry['bottom'] <= .73
    assert geometry['visible']


def test_purchase_overlay_shows_history_for_current_selected_player_and_tiers(hud, tmp_path):
    view, page, _, server, sample = hud
    catalog = {'image': 'icons-1234567890abcdef.webp', 'columns': 2, 'rows': 2,
               'abilityIcons': {'123': [0, 1]}, 'abilityNames': {'extra health': 123},
               'items': [123], 'itemTiers': {'123': 2}}
    (tmp_path / 'catalog.json').write_text(json.dumps(catalog))
    sample = deepcopy(sample)
    sample['selected']['purchaseHistory'] = [
        {'itemId': 123, 'name': 'Extra Health', 'gameSeconds': 12},
        {'name': 'Fleetfoot', 'gameSeconds': 48},
    ]
    server.telemetry = sample
    view.setUrl(QUrl(server.url + '/purchases/'))
    wait_for(lambda: js(page, "document.querySelector('main:not([hidden])')?.innerText?.includes('Fleetfoot')"))
    wait_for(lambda: js(page, "document.querySelector('main')?.innerText?.includes('T2')"))
    assert js(page, "Array.from(document.querySelectorAll('main li')).map(row => row.querySelector('time').textContent).join(',')") == '0:12,0:48'
    assert js(page, "document.querySelector('main li [role=img]').style.backgroundImage.includes('icons-1234567890abcdef.webp')")
    sample = deepcopy(sample)
    switched = sample['teams'][0]['players'][0]
    switched['purchaseHistory'] = [{'name': 'Mystic Burst', 'gameSeconds': 31}]
    sample['selected'] = {'player': switched['name']}
    server.telemetry = sample
    wait_for(lambda: js(page, "document.querySelector('main')?.innerText?.includes('Mystic Burst')"))
    assert not js(page, "document.querySelector('main').innerText.includes('Fleetfoot')")
    assert js(page, "document.querySelector('main li time').textContent") == '0:31'
    sample = deepcopy(sample)
    sample['selected'] = None
    server.telemetry = sample
    wait_for(lambda: js(page, "document.querySelector('main')?.hidden"))
