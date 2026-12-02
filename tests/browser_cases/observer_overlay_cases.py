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


def test_fullscreen_overview_has_12_live_cards_and_never_invents_loadout_or_levels(hud, tmp_path):
    view, page, _, server, sample = hud
    items = list(range(123, 135))
    (tmp_path / 'catalog.json').write_text(json.dumps({
        'image': 'icons-1234567890abcdef.webp', 'columns': 4, 'rows': 4,
        'heroIcons': {'10': [0, 0]}, 'heroNames': {}, 'heroSlots': {},
        'abilityIcons': {**{str(item): [0, 1] for item in items}, '456': [1, 0]},
        'abilityNames': {'extra health': 123},
        'items': items, 'itemTiers': {str(item): 3 for item in items},
    }))
    sample = deepcopy(sample)
    first, second, third = sample['teams'][0]['players'][:3]
    first['heroId'] = 10
    first['loadout'] = [
        *({'id': item, 'slot': index + 4} for index, item in enumerate(items)),
        {'id': 456, 'slot': 0}, {'id': 457, 'slot': 1, 'level': 2},
        {'id': 458, 'slot': 2}, {'id': 459, 'slot': 3, 'level': 0},
    ]
    first['kills'], first['deaths'], first['assists'] = 4, 2, 7
    first['estimatedInvestment'] = {'weapon': 1000, 'vitality': 2000, 'spirit': 3000}
    second.pop('level', None)
    third['loadout'] = [{'id': 456, 'slot': 0, 'level': 1}, {'id': 457, 'slot': 0, 'level': 3}]
    sample['selected'] = {'player': first['name'], 'abilitySlots': [{'key': '1', 'id': 456, 'level': 3}]}
    server.telemetry = sample
    view.setUrl(QUrl(server.url + '/overview/'))
    wait_for(lambda: js(page, "location.pathname === '/overview/' && document.querySelectorAll('.player-card').length === 12"))
    wait_for(lambda: js(page, "Boolean(document.querySelector('.player-card .tier[data-tier=\"3\"]'))"))
    assert js(page, "document.querySelector('.player-card .kda').textContent") == '4 / 2 / 7'
    assert js(page, "document.querySelector('.player-card .portrait').style.backgroundImage.includes('icons-1234567890abcdef.webp')")
    assert js(page, "document.querySelector('.player-card .ability-slot[data-level=\"3\"]') !== null")
    assert js(page, "document.querySelector('.player-card .ability-slot[data-level=\"2\"]') !== null")
    assert js(page, "document.querySelector('.player-card .ability-slot[data-level=\"0\"]') !== null")
    assert js(page, "document.querySelector('.player-card .inventory').querySelectorAll('.item-slot').length") == 12
    assert js(page, "document.querySelector('.player-card .abilities').querySelectorAll('.ability-slot').length") == 4
    # Player with no confirmed loadout or level gets unknown text, not fabricated pips/items.
    assert js(page, "document.querySelectorAll('.player-card')[1].querySelector('.inventory').textContent.trim()") == '—'
    assert js(page, "document.querySelectorAll('.player-card')[1].querySelector('.abilities').textContent.trim()") == '—'
    assert js(page, "document.querySelectorAll('.player-card')[2].querySelector('.abilities').textContent.trim()") == '—'
    assert '—' in js(page, "document.querySelectorAll('.player-card')[1].querySelector('.level').textContent")
    assert js(page, "document.querySelector('.player-card .progression').querySelectorAll('.progress-fill').length") == 3
    assert js(page, "document.querySelectorAll('.player-card')[1].querySelectorAll('.progress-fill').length") == 0
    for width, height in ((1280, 720), (1920, 1080), (2560, 1440), (3440, 1440), (1024, 768)):
        view.resize(width, height)
        from PySide6.QtTest import QTest
        QTest.qWait(60)
        geometry = json.loads(js(page, '''JSON.stringify([...document.querySelectorAll('.player-card')].map(card => {
            const rect = card.getBoundingClientRect();
            return {left: rect.left, top: rect.top, right: rect.right, bottom: rect.bottom,
                    scroll: card.scrollHeight, client: card.clientHeight, width: innerWidth, height: innerHeight};
        }))'''))
        assert all(0 <= item['left'] < item['right'] <= item['width'] + 1 and
                   0 <= item['top'] < item['bottom'] <= item['height'] + 1 and
                   item['scroll'] <= item['client'] + 1 for item in geometry), geometry


def test_purchase_tiers_have_five_distinct_badge_and_frame_colors(hud):
    view, page, _, server, sample = hud
    sample = deepcopy(sample)
    sample['selected']['purchaseHistory'] = [
        {'itemId': index + 101, 'name': 'Item ' + str(index), 'gameSeconds': index, 'tier': index}
        for index in range(1, 6)
    ]
    server.telemetry = sample
    view.setUrl(QUrl(server.url + '/purchases/'))
    wait_for(lambda: js(page, "document.querySelectorAll('.tier').length === 5"))
    colors = json.loads(js(page, '''JSON.stringify([...document.querySelectorAll('.tier')].map(badge => [
        getComputedStyle(badge).backgroundColor, getComputedStyle(badge.closest('li').querySelector('.art')).outlineColor
    ]))'''))
    assert len({entry[0] for entry in colors}) == 5
    assert len({entry[1] for entry in colors}) == 5


@pytest.mark.parametrize('package', ['deadlock-default', 'battle-report'])
def test_base_hud_inventory_tiers_color_badges_and_frames(hud, tmp_path, package):
    view, page, _, server, sample = hud
    item_ids = list(range(101, 106))
    (tmp_path / 'catalog.json').write_text(json.dumps({
        'image': 'icons-1234567890abcdef.webp', 'columns': 4, 'rows': 4,
        'heroIcons': {}, 'heroNames': {}, 'heroSlots': {},
        'abilityIcons': {str(item): [0, 1] for item in item_ids},
        'abilityNames': {f'item {index}': item for index, item in enumerate(item_ids, 1)},
        'items': item_ids, 'itemTiers': {str(item): index for index, item in enumerate(item_ids, 1)},
    }))
    sample = deepcopy(sample)
    sample['selected']['itemSlots'] = [{'id': item, 'name': f'Item {index}', 'index': index - 1}
                                      for index, item in enumerate(item_ids, 1)]
    server.telemetry = sample
    view.setUrl(QUrl(server.url + '/hud/packages/' + package + '/?tiers=1'))
    wait_for(lambda: js(page, "location.search === '?tiers=1' && document.querySelectorAll('.item-tier').length >= 5"))
    colors = json.loads(js(page, '''JSON.stringify([...document.querySelectorAll('.item-tier')].reduce((tiers, badge) => {
        tiers[badge.dataset.tier] = [getComputedStyle(badge).backgroundColor,
                                   getComputedStyle(badge.closest('li')).borderColor];
        return tiers;
    }, {}))'''))
    assert len(colors) == 5
    assert len({entry[0] for entry in colors.values()}) == 5
    assert len({entry[1] for entry in colors.values()}) == 5
