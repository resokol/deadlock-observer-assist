"""Observer desktop graphics: exercise the real HTTP pages in Chromium."""
import json
from copy import deepcopy

import pytest
from PySide6.QtCore import QUrl

from battle_report_cases import hud, qt_application, js, wait_for, wait_for_viewport, settled_layout_measure


@pytest.mark.parametrize('route', ['/stats/', '/hero-stats/'])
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


def test_overview_localizes_both_team_headers_on_language_switch(hud):
    view, page, _, server, sample = hud
    sample = deepcopy(sample)
    player = sample['teams'][0]['players'][0]
    player['name'] = player['displayName'] = 'Игрок / герой'
    player['nativeInvestment'] = {'weapon': 5800, 'vitality': 3900, 'spirit': 6300}
    player['lastSeenInventory'] = {'gameSeconds': 84, 'items': []}
    server.telemetry = sample
    server.set_language('en')
    view.resize(1280, 720)
    view.setUrl(QUrl(server.url + '/overview/'))

    def read(language):
        wait_for(lambda: js(page, f"""
            document.documentElement.lang === '{language}' &&
            document.querySelectorAll('.team .player-card').length === 12
        """))
        return json.loads(js(page, """JSON.stringify([...document.querySelectorAll('.team')].map(team => ({
            columns: [...team.querySelectorAll('.column-head span')].map(el => el.textContent),
            metrics: [...team.querySelectorAll('.player-card:first-child .stats b')].map(el => el.textContent),
            name: team.querySelector('.identity h3').textContent,
            progress: team.querySelector('.progression').title,
            items: team.querySelector('.inventory').title,
        })))"""))

    english = read('en')
    assert len(english) == 2
    for team in english:
        assert team['columns'] == ['Player / Hero', 'K/D/A', 'Souls', 'Lv.', 'Damage', 'Obj.', 'Healing',
                                   'Items', 'Abilities', 'Investment']
        assert team['metrics'][-3:] == ['Hero damage', 'Objective damage', 'Healing']
    assert english[0]['name'] == 'Игрок / герой'
    assert english[0]['progress'] == 'In-game investment meters'
    assert english[0]['items'] == 'Last seen · 1:24'

    # Keep the source open, like an OBS browser source or the desktop overlay.
    server.set_language('ru')
    russian = read('ru')
    assert len(russian) == 2
    for team in russian:
        assert team['columns'] == ['Игрок / герой', 'K/D/A', 'Души', 'Ур.', 'Урон', 'Объ.', 'Хил',
                                   'Предметы', 'Способности', 'Вложения']
        assert team['metrics'][-3:] == ['Урон по игрокам', 'Урон по объектам', 'Лечение']
    assert russian[0]['name'] == english[0]['name']
    server.set_language('en')
    assert read('en') == english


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
    first.update(heroDamage=12345, objectiveDamage=2456, heroHealing=0)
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
    assert js(page, "document.querySelector('.player-card .hero-damage').textContent") == '12k'
    assert js(page, "document.querySelector('.player-card .objective-damage').textContent") == '2.5k'
    assert js(page, "document.querySelector('.player-card .hero-healing').textContent") == '0'
    assert js(page, "document.querySelector('.player-card .hero-damage').title").replace('\xa0','').replace('\u202f','').replace(' ','') == '12345'
    assert js(page, """[...document.querySelectorAll('.cards')].every(g => {
        const r=[...g.children].map(e=>e.getBoundingClientRect());
        return r.length===6 && r.every((x,i)=>!i||x.top>=r[i-1].bottom-1) &&
            r.every(x=>Math.abs(x.left-r[0].left)<=1 && Math.abs(x.width-r[0].width)<=1);
    })""")
    # Player with no confirmed loadout or level gets unknown text, not fabricated pips/items.
    assert js(page, "document.querySelectorAll('.player-card')[1].querySelector('.inventory').textContent.trim()") == '—'
    assert js(page, "document.querySelectorAll('.player-card')[1].querySelector('.abilities').textContent.trim()") == '—'
    assert js(page, "document.querySelectorAll('.player-card')[2].querySelector('.abilities').textContent.trim()") == '—'
    assert '—' in js(page, "document.querySelectorAll('.player-card')[1].querySelector('.level').textContent")
    assert js(page, "document.querySelector('.player-card .progression').querySelectorAll('.progress-fill').length") == 3
    assert js(page, "document.querySelectorAll('.player-card')[1].querySelectorAll('.progress-fill').length") == 0
    for width, height in ((1280, 720), (1920, 1080), (2560, 1440), (3440, 1440), (1024, 768)):
        wait_for_viewport(view, page, width, height)
        geometry = json.loads(js(page, '''JSON.stringify([...document.querySelectorAll('.player-card')].map(card => {
            const rect = card.getBoundingClientRect();
            return {left: rect.left, top: rect.top, right: rect.right, bottom: rect.bottom,
                    scroll: card.scrollHeight, client: card.clientHeight, width: innerWidth, height: innerHeight};
        }))'''))
        alignment = settled_layout_measure(page, """JSON.stringify((() => {
            const cards=[...document.querySelectorAll('.player-card')];
            const fields=['.portrait','.player-head','.stats','.inventory','.abilities','.progression'];
            const relative = card => fields.map(sel=>{
                const c=card.getBoundingClientRect(),r=card.querySelector(sel).getBoundingClientRect();
                return [r.left-c.left,r.top-c.top,r.width,r.height];
            }).flat();
            const first=relative(cards[0]);
            return cards.map(card=>relative(card).map((v,i)=>v-first[i]));
        })())""")
        assert all(abs(offset)<=1 for card in alignment for offset in card), alignment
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


@pytest.mark.parametrize('variant', ['', 'center-vitals'])
@pytest.mark.parametrize('size', [(1280, 720), (1920, 1080), (3440, 1440)])
def test_desktop_player_card_docks_above_actual_battle_report_player_panel(hud, size, variant):
    from PySide6.QtTest import QTest
    view, page, packages, server, sample = hud
    wait_for_viewport(view,page,*size)
    if variant:
        packages.set_variant('battle-report', variant)
        view.setUrl(QUrl(server.url + '/hud/packages/battle-report/?variant=' + variant))
        wait_for(lambda: js(page, "document.documentElement.classList.contains('center-vitals') && !document.querySelector('#player').hidden"))
    wait_for(lambda: js(page, "Boolean([...document.styleSheets].find(s=>s.href?.endsWith('/hud-match-extras.css')))") )
    player = settled_layout_measure(page, '''JSON.stringify((() => {
        const rect = document.querySelector('#player-details').getBoundingClientRect();
        return {left: rect.left, top: rect.top, right: rect.right};
    })())''')
    view.setUrl(QUrl(server.url + '/player-card/?observer=1&preview=1'))
    wait_for(lambda: js(page, "location.pathname === '/player-card/' && Boolean(document.querySelector('#card:not([hidden])'))"))
    card = json.loads(js(page, '''JSON.stringify((() => {
        const card = document.querySelector('#card');
        const rect = card.getBoundingClientRect();
        return {left: rect.left, top: rect.top, right: rect.right, bottom: rect.bottom,
                client: card.clientHeight, scroll: card.scrollHeight, height: innerHeight, width: innerWidth};
    })())'''))
    assert abs(card['left'] - player['left']) <= 3
    assert abs(card['right'] - player['right']) <= 3
    assert card['bottom'] <= player['top'] - 5
    assert player['top'] - card['bottom'] <= 30
    assert card['right'] <= card['width'] * .35
    assert card['top'] >= card['height'] * .22
    assert card['scroll'] <= card['client'] + 1


@pytest.mark.parametrize('size', [(1280, 720), (1920, 1080), (3440, 1440)])
def test_desktop_fight_recap_stays_above_minimap_even_with_all_twelve_players(hud, size):
    view, page, packages, server, sample = hud
    packages.set_settings('battle-report', {'leftName': 'Очень длинное название левой команды',
                                             'rightName': 'Очень длинное название правой команды'})
    # Use the existing recap SSE preview with its maximal two full rosters.
    recap = deepcopy(server.fight_recap(preview=True))
    for team, source in zip(recap['recap']['teams'], sample['teams']):
        team['name'] = 'Очень длинное название команды'
        team['players'] = [{**player, 'side': team['side'], 'heroDamage': 18750, 'kills': 15}
                           for player in source['players']]
    events = recap['recap']['events']
    events.append({**events[-1], 'id':'fifth', 'gameSeconds':events[-1]['gameSeconds']+1})
    server._recap_preview = recap
    wait_for_viewport(view, page, *size)
    view.setUrl(QUrl(server.url + '/fight-recap/?observer=1&preview=1'))
    wait_for(lambda: js(page, "location.pathname === '/fight-recap/' && document.querySelectorAll('tbody tr').length === 12 && document.documentElement.dataset.graphicReady === '1'"))
    assert js(page, "document.querySelectorAll('#events li').length === 5"), js(page, '''JSON.stringify((() => {
        const g=s=>{const e=document.querySelector(s),r=e.getBoundingClientRect(); return [r.width,r.height,e.scrollHeight,e.clientHeight,getComputedStyle(e).fontSize]};
        return {events:document.querySelectorAll('#events li').length, board:g('#board'), top:g('.top'),
            teams:g('#teams'),teamHead:g('.team-head'), player:g('tbody tr'),timeline:g('.timeline'),
            timelineHead:g('.timeline-head'), columns:g('.event-columns'), event:g('#events li'),viewport:[innerWidth,innerHeight]};
    })())''')
    board = json.loads(js(page, '''JSON.stringify((() => {
        const board = document.querySelector('#board');
        const rect = board.getBoundingClientRect();
        return {left: rect.left / innerWidth, top: rect.top / innerHeight, right: rect.right / innerWidth,
                bottom: rect.bottom / innerHeight, client: board.clientHeight, scroll: board.scrollHeight};
    })())'''))
    assert board['left'] >= .67
    assert board['right'] <= 1
    assert board['top'] >= .22
    assert board['bottom'] <= .66
    assert board['scroll'] <= board['client'] + 1


def test_purchase_toggle_updates_existing_battle_report_dock_without_new_page(hud):
    _, page, packages, server, sample = hud
    sample = deepcopy(sample)
    sample['selected']['purchaseHistory'] = [{'name': 'Extra Health', 'gameSeconds': 120}]
    server.telemetry = sample
    assert js(page, "document.querySelector('#purchase-history').hidden")
    assert server.toggle_purchase_history() is True
    wait_for(lambda: js(page, "!document.querySelector('#purchase-history').hidden"))
    assert js(page, "document.querySelector('#purchase-history-list time').textContent") == '2:00'
    assert js(page, "location.pathname") == '/hud/packages/battle-report/'
    assert packages.settings('battle-report')['showPurchaseHistory'] is False
    assert server.toggle_purchase_history() is False
    wait_for(lambda: js(page, "document.querySelector('#purchase-history').hidden"))


@pytest.mark.parametrize('route', ['/stats/', '/hero-stats/', '/player-card/', '/fight-recap/', '/purchases/', '/overview/'])
def test_broadcast_graphics_follow_live_hud_palette(hud, route):
    view, page, packages, server, _ = hud
    settings = packages.settings('battle-report')
    settings.update(leftColor='#f05248', rightColor='#bb49ed', leftName='Team A', rightName='Team B')
    packages.set_settings('battle-report', settings)
    view.setUrl(QUrl(server.url + route + '?preview=1'))
    wait_for(lambda: js(page, "getComputedStyle(document.documentElement).getPropertyValue('--amber').trim() === '#f05248'"))
    assert js(page, "getComputedStyle(document.documentElement).getPropertyValue('--sapphire').trim()") == '#bb49ed'
    if route in ('/stats/', '/hero-stats/', '/fight-recap/', '/overview/'):
        wait_for(lambda: js(page, "document.body.innerText.includes('Team A') && document.body.innerText.includes('Team B')"))
    settings.update(leftColor='#258944', rightColor='#6542cb')
    packages.set_settings('battle-report', settings)
    wait_for(lambda: js(page, "getComputedStyle(document.documentElement).getPropertyValue('--amber').trim() === '#258944'"))
    assert js(page, "getComputedStyle(document.documentElement).getPropertyValue('--sapphire').trim()") == '#6542cb'


def test_overview_panel_fits_all_maximum_loadouts_with_transparent_surroundings(hud, tmp_path):
    view, page, packages, server, sample = hud
    from PySide6.QtTest import QTest
    from PySide6.QtCore import QByteArray, QBuffer, QIODevice
    from PySide6.QtGui import QImage
    import random
    from base64 import b64encode
    from observer_assist.tournaments import TournamentHistory, TournamentStore
    item_ids = list(range(101, 113))
    ability_ids = list(range(201, 205))
    from pathlib import Path
    from runpy import run_path
    from shutil import copyfile
    root = Path(__file__).resolve().parents[2]
    default = root / 'observer_assist/hud_web/default'
    atlas = json.loads((default / 'icons.json').read_text())
    item_tiles = [tile for key,tile in atlas['positions'].items() if key.startswith('item-')][:12]
    ability_tiles = [tile for key,tile in atlas['positions'].items() if key.startswith('ability-')][:4]
    copyfile(default / 'icons.webp', tmp_path / 'icons-1234567890abcdef.webp')
    (tmp_path / 'catalog.json').write_text(json.dumps({
        'image': 'icons-1234567890abcdef.webp', 'columns': atlas['columns'], 'rows': atlas['rows'],
        'abilityIcons': dict(zip(map(str,item_ids + ability_ids),item_tiles+ability_tiles)),
        'abilityNames': {}, 'heroIcons': {}, 'heroNames': {},
        'items': item_ids, 'itemTiers': {str(item): 3 for item in item_ids},
    }))
    sample = deepcopy(sample)
    for team in sample['teams']:
        for player in team['players']:
            player['loadout'] = [
                *({'id': item, 'slot': index + 4} for index, item in enumerate(item_ids)),
                *({'id': ability, 'slot': index, 'level': 3} for index, ability in enumerate(ability_ids)),
            ]
            player.update(kills=12, deaths=10, assists=21, level=32, souls=24_000,
                          estimatedInvestment={'weapon': 12000, 'vitality': 12000, 'spirit': 12000})
    sample['selected'] = None
    server.telemetry = sample
    pixels = random.Random(29).randbytes(512 * 512 * 3)
    image = QImage(pixels, 512, 512, 512 * 3, QImage.Format.Format_RGB888)
    out = QByteArray()
    buffer = QBuffer(out)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    assert image.save(buffer, 'PNG')
    buffer.close()
    logo = 'data:image/png;base64,' + b64encode(bytes(out)).decode('ascii')
    assert len(logo) > 66000
    with TournamentStore(tmp_path / 'overview-tournament.sqlite3') as store:
        tournament = store.create('Overview test')
        left = store.add_team(tournament, 'Left team')
        right = store.add_team(tournament, 'Right team')
        store.set_team_logo(tournament, left, logo)
        history = TournamentHistory(store.get(tournament), left, right)
        store.set_team_logo(tournament, left, None)
        without_logo = TournamentHistory(store.get(tournament), left, right)
    server.set_tournament_history(history)
    view.setUrl(QUrl(server.url + '/overview/'))
    wait_for(lambda: js(page, '''
        location.pathname === '/overview/' &&
        document.querySelectorAll('.item-slot').length === 144 &&
        document.querySelectorAll('.ability-slot').length === 48
    '''))
    wait_for(lambda: js(page, "document.querySelector('.team[data-side=\"2\"] .team-logo')?.naturalWidth === 512"))
    assert not js(page, "Boolean(document.querySelector('.team[data-side=\"3\"] .team-logo'))")
    archive = tmp_path / 'emd.zip'
    run_path(str(root / 'hud-presets/pack.py'))['pack']('battle-report-emd',archive)
    emd = packages.install(archive)
    packages.activate(emd.id)
    wait_for(lambda: js(page, "document.documentElement.dataset.hudTheme === 'emd' && document.documentElement.dataset.graphicReady === '1'"))
    for width, height in ((1280, 720), (1920, 1080), (3440, 1440), (1024, 768)):
        wait_for_viewport(view, page, width, height)
        layout = settled_layout_measure(page, '''JSON.stringify((() => {
            const board = document.querySelector('#board');
            const panel = board.getBoundingClientRect();
            const visibleInside = (element, rect) => {
                const child = element.getBoundingClientRect();
                return child.width > 0 && child.height > 0 &&
                    child.left >= rect.left - 1 && child.right <= rect.right + 1 &&
                    child.top >= rect.top - 1 && child.bottom <= rect.bottom + 1;
            };
            const cards = [...document.querySelectorAll('.player-card')];
            return {
                width: panel.width / innerWidth, height: panel.height / innerHeight,
                centerX: (panel.left + panel.right) / (2 * innerWidth),
                centerY: (panel.top + panel.bottom) / (2 * innerHeight),
                cards: cards.length,
                horizontalTeams: (() => {
                    const teams = [...board.querySelectorAll('.team')];
                    const [a,b] = teams.map(team => team.getBoundingClientRect());
                    return teams[0].dataset.side === '2' && teams[1].dataset.side === '3' &&
                        a.bottom <= b.top + 1 && Math.abs(a.left-b.left)<=1 && Math.abs(a.right-b.right)<=1;
                })(),
                pairedRows: (() => {
                    const [l,r]=[...board.querySelectorAll('.cards')].map(e=>[...e.children]);
                    return l.every((row,i)=>Math.abs(row.getBoundingClientRect().left-r[i].getBoundingClientRect().left)<=1 &&
                        Math.abs(row.getBoundingClientRect().width-r[i].getBoundingClientRect().width)<=1);
                })(),
                summaryFits: cards.every(card => {
                    const heading=card.querySelector('.player-head').getBoundingClientRect();
                    const stats=card.querySelector('.stats').getBoundingClientRect();
                    return heading.right <= stats.left + 1 &&
                        visibleInside(card.querySelector('.portrait'), heading) &&
                        visibleInside(card.querySelector('.identity'), heading) &&
                        [...card.querySelectorAll('.stats span, .progression > div > span:not(.progress-track)')].every(
                            cell => cell.scrollWidth <= cell.clientWidth + 1);
                }),
                summaryOverflow: cards.flatMap(card=>{
                    const h=card.querySelector('.player-head').getBoundingClientRect();
                    return ['.portrait','.identity'].filter(sel=>!visibleInside(card.querySelector(sel),h)).map(sel=>{
                        const r=card.querySelector(sel).getBoundingClientRect();
                        return [sel,h.height,r.height,r.top-h.top,r.bottom-h.bottom];
                    });
                }),
                horizontalRows: [...board.querySelectorAll('.cards')].every(group => {
                    const rows = [...group.children].map(row => row.getBoundingClientRect());
                    return rows.length === 6 && rows.every((row,i) =>
                        (!i || row.top >= rows[i-1].bottom - 1) && Math.abs(row.left-rows[0].left)<=1 &&
                        Math.abs(row.right-rows[0].right)<=1);
                }),
                alignedFields: (() => {
                    const fields=['.portrait','.player-head','.stats','.inventory','.abilities','.progression'];
                    const relative = card => fields.map(sel=>{
                        const c=card.getBoundingClientRect(), r=card.querySelector(sel).getBoundingClientRect();
                        return [r.left-c.left,r.top-c.top,r.width,r.height];
                    }).flat();
                    const first = relative(cards[0]);
                    return cards.every(card => relative(card).every((v,i)=>Math.abs(v-first[i])<=1));
                })(),
                iconMin: Math.min(...[...board.querySelectorAll('.item-slot,.ability-slot')].map(el => el.getBoundingClientRect().width)),
                noHorizontalOverflow: cards.every(card => card.scrollWidth <= card.clientWidth + 1),
                logoFits: visibleInside(document.querySelector('.team-logo'), document.querySelector('.team-head').getBoundingClientRect()),
                cardsFit: cards.every(card => visibleInside(card, panel)),
                allLoadoutsFit: cards.every(card => {
                    const content = card.getBoundingClientRect();
                    return [...card.querySelectorAll('.item-slot,.ability-slot,.progression')].every(
                        element => visibleInside(element, content));
                }),
                noVerticalOverflow: cards.every(card => card.scrollHeight <= card.clientHeight + 1),
                backdrop: (() => {
                    const style = getComputedStyle(document.body);
                    return !document.querySelector('#backdrop') && style.backgroundColor === 'rgba(0, 0, 0, 0)' &&
                        style.backdropFilter === 'none' && !style.filter.includes('blur(');
                })(),
            };
        })())''')
        assert .95 <= layout['width'] <= .97 and .88 <= layout['height'] <= .90, layout
        assert abs(layout['centerX'] - .5) < .002 and abs(layout['centerY'] - .53) < .002, layout
        assert layout['logoFits'], layout
        assert layout['cards'] == 12 and layout['cardsFit'] and layout['allLoadoutsFit'] and layout['noVerticalOverflow'], layout
        assert layout['backdrop']
        assert layout['horizontalTeams'] and layout['horizontalRows'] and layout['noHorizontalOverflow'] and layout['pairedRows'] and layout['summaryFits'] and layout['alignedFields'], json.dumps(layout)
        assert layout['iconMin'] >= (30 if width >= 1920 else 20 if width >= 1280 else 15), layout
        print('overview', width, height, layout['iconMin'])
        if width in (1280, 1920):
            assert view.grab().save(str(tmp_path / f'overview-{width}.png'))
    server.set_tournament_history(without_logo)
    wait_for(lambda: js(page, "!document.querySelector('.team-logo')"))
    server.telemetry = None
    wait_for(lambda: js(page, "document.querySelector('#board').hidden"))
    assert js(page, "!document.querySelector('#backdrop')")


@pytest.mark.parametrize('route', ['/stats/', '/hero-stats/', '/player-card/', '/fight-recap/', '/purchases/', '/overview/', '/tournament-analytics/', '/tournament-analytics/?mode=carousel'])
def test_emd_theme_follows_active_profile_on_external_graphics(hud, route, tmp_path):
    from pathlib import Path
    from runpy import run_path
    from PySide6.QtTest import QTest
    view, page, packages, server, _ = hud
    archive = tmp_path / 'emd.zip'
    root = Path(__file__).resolve().parents[2]
    run_path(str(root / 'hud-presets/pack.py'))['pack']('battle-report-emd', archive)
    emd = packages.install(archive)
    packages.activate('battle-report')
    if route.startswith('/tournament-analytics/'):
        from tournament_analytics_cases import data
        from observer_assist.tournaments import TournamentHistory
        server.set_tournament_history(TournamentHistory(data('EMD.ONE CUP 2026')))
        server.set_tournament_analytics_interval(60)
    view.setUrl(QUrl(server.url + route + ('&' if '?' in route else '?') + 'preview=1'))
    wait_for(lambda: js(page, f"location.pathname === {json.dumps(route.split('?')[0])} && "
        "document.documentElement.dataset.graphicReady === '1' && "
        "!document.querySelector('main')?.hidden && !!document.querySelector('main')"))
    if route.startswith('/tournament-analytics/'):
        wait_for(lambda: js(page, "document.querySelectorAll('.section').length === 8"))
    # Capture all laid-out elements in the actual report, not merely the
    # bounding rectangle of the board. Font metrics and wrapping must be
    # invariant under the theme switch, including responsive layout.
    measure = """JSON.stringify((() => {
        const main = document.querySelector('main'), r=main.getBoundingClientRect();
        const elements=[main,...main.querySelectorAll('*')].filter(e=>{
            const g=e.getBoundingClientRect(); return g.width>0 && g.height>0 && getComputedStyle(e).visibility!=='hidden';
        });
        return {rect:[r.left,r.top,r.width,r.height],
            geometry:elements.map(e=>{const g=e.getBoundingClientRect(),c=getComputedStyle(e);return [
                e.tagName,e.id||'', ...[g.left,g.top,g.width,g.height].map(v=>Math.round(v*16)/16),
                c.fontFamily,c.fontSize,c.fontWeight,c.letterSpacing,c.lineHeight,c.display,c.position]}),
            cardsFit:[...document.querySelectorAll('.section:not([hidden]), .player-card')].every(card =>
                card.scrollHeight <= card.clientHeight + 1 && card.scrollWidth <= card.clientWidth + 1)};
    })())"""
    for width, height in ((1280, 720), (1920, 1080), (3440, 1440)):
        wait_for_viewport(view, page, width, height)
        baseline = settled_layout_measure(page, measure)
        packages.activate(emd.id)
        wait_for(lambda: js(page, "document.documentElement.dataset.hudTheme === 'emd'"))
        assert js(page, "getComputedStyle(document.documentElement).getPropertyValue('--paper').trim()") == '#ead8cd'
        assert js(page, "getComputedStyle(document.documentElement).getPropertyValue('--amber').trim()") == '#8b38d5'
        assert js(page, "getComputedStyle(document.documentElement).getPropertyValue('--emd-brand-frame').trim()") == '#9d6bcb'
        assert js(page, "getComputedStyle(document.querySelector('main')).backgroundImage") == 'none'
        assert js(page, "getComputedStyle(document.querySelector('main')).backgroundColor.startsWith('rgb(')")
        themed = settled_layout_measure(page, measure)
        assert themed['geometry'] == baseline['geometry'], (route,width,
            [(a,b) for a,b in zip(themed['geometry'],baseline['geometry']) if a != b][:5],
            len(themed['geometry']),len(baseline['geometry']))
        assert themed['cardsFit'], themed
        x,y,w,h = themed['rect']
        assert 0 <= x < x+w <= width+1 and 0 <= y < y+h <= height+1, themed
        packages.activate('battle-report')
        wait_for(lambda: js(page, "document.documentElement.dataset.hudTheme !== 'emd'"))
        assert settled_layout_measure(page, measure)['geometry'] == baseline['geometry']
        assert not js(page, "getComputedStyle(document.documentElement).getPropertyValue('--emd-brand-frame').trim()")


def test_hero_statistics_lane_overlay_has_viewer_labels_without_sample_notation(hud):
    view, page, _, server, _ = hud
    view.setUrl(QUrl(server.url + '/hero-stats/?preview=1'))
    wait_for(lambda: js(page, "!document.querySelector('#lanes').hidden && document.querySelectorAll('.matchup').length > 0"))
    assert js(page, "document.querySelector('#lanes').innerText.includes('Винрейт')")
    assert not js(page, "/(?:^|\\s)n=|\\bWR\\b/.test(document.querySelector('#lanes').innerText)")


@pytest.mark.parametrize('route', ['/stats/', '/hero-stats/'])
def test_viewer_statistics_show_real_team_logo_and_hero_portrait(hud, route, tmp_path):
    from base64 import b64encode
    from PySide6.QtCore import QByteArray, QBuffer, QIODevice
    from PySide6.QtGui import QImage
    from observer_assist.tournaments import TournamentHistory, TournamentStore
    view, page, _, server, _ = hud
    image = QImage(16, 16, QImage.Format.Format_RGBA8888)
    image.fill(0xff0080ff)
    out = QByteArray()
    buffer = QBuffer(out)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    assert image.save(buffer, 'PNG')
    buffer.close()
    logo = 'data:image/png;base64,' + b64encode(bytes(out)).decode('ascii')
    with TournamentStore(tmp_path / 'viewer-logo.sqlite3') as store:
        tournament = store.create('Viewer Cup')
        left = store.add_team(tournament, 'Left team')
        right = store.add_team(tournament, 'Right team')
        store.set_team_logo(tournament, left, logo)
        history = TournamentHistory(store.get(tournament), left, right)
        store.set_team_logo(tournament, left, None)
        no_logo = TournamentHistory(store.get(tournament), left, right)
    server.set_tournament_history(history)
    view.setUrl(QUrl(server.url + route))
    wait_for(lambda: js(page, "document.querySelector('.broadcast-team-logo')?.naturalWidth === 16"))
    assert js(page, "document.querySelectorAll('.broadcast-team-logo').length") == 1
    wait_for(lambda: js(page, "[...document.querySelectorAll('.portrait')].some(p=>p.style.backgroundImage.includes('icons.webp'))"))
    server.set_tournament_history(no_logo)
    wait_for(lambda: js(page, "!document.querySelector('.broadcast-team-logo')"))


@pytest.mark.parametrize('route', ['/stats/', '/hero-stats/', '/player-card/', '/fight-recap/',
                                  '/purchases/', '/overview/', '/tournament-analytics/',
                                  '/tournament-analytics/?mode=carousel'])
def test_broadcast_overlay_leaves_pixels_outside_its_board_unchanged(hud, route):
    """An OBS source must not dim, blur or paint the scene outside its board."""
    from PySide6.QtGui import QColor
    from PySide6.QtTest import QTest
    from tournament_analytics_cases import data
    from observer_assist.tournaments import TournamentHistory

    view, page, _, server, sample = hud
    server.set_tournament_history(TournamentHistory(data()))
    sample = deepcopy(sample)
    sample['selected']['purchaseHistory'] = [{'name':'Extra Health','gameSeconds':10}]
    server.telemetry = sample
    background = QColor('#ff00ff')
    page.setBackgroundColor(background)
    wait_for_viewport(view, page, 1280, 720)
    view.setUrl(QUrl(server.url + route + ('&' if '?' in route else '?') + 'preview=1'))
    wait_for(lambda: js(page, f"location.pathname === {json.dumps(route.split('?')[0])} && "
        "document.documentElement?.dataset.graphicReady === '1' && !document.querySelector('main').hidden"))
    QTest.qWait(100)
    frame = view.grab().toImage()
    points = json.loads(js(page, """JSON.stringify((() => {
        const r=document.querySelector('main').getBoundingClientRect();
        return [[4,4],[innerWidth-5,4],[4,innerHeight-5],[innerWidth-5,innerHeight-5],
            [Math.floor(r.left)-2,Math.round((r.top+r.bottom)/2)],
            [Math.ceil(r.right)+2,Math.round((r.top+r.bottom)/2)],
            [Math.round((r.left+r.right)/2),Math.floor(r.top)-2],
            [Math.round((r.left+r.right)/2),Math.ceil(r.bottom)+2]]
            .filter(([x,y])=>x>=0 && x<innerWidth && y>=0 && y<innerHeight &&
                (x<r.left || x>=r.right || y<r.top || y>=r.bottom));
    })())"""))
    assert len(points) >= 4
    ratio = frame.devicePixelRatio()
    for x, y in points:
        actual = frame.pixelColor(round(x*ratio), round(y*ratio))
        assert actual == background, (route, x, y, actual.name())
    assert js(page, """[...document.querySelectorAll('*')].every(e => {
        const s=getComputedStyle(e); return s.backdropFilter==='none' && !s.filter.includes('blur(') &&
            (s.boxShadow==='none' || s.boxShadow.includes('inset'));
    })""")


def test_hero_statistics_emd_masthead_rule_does_not_cross_team_colors(hud, tmp_path):
    from pathlib import Path
    from runpy import run_path
    view, page, packages, server, _ = hud
    archive = tmp_path / 'emd.zip'
    root = Path(__file__).resolve().parents[2]
    run_path(str(root / 'hud-presets/pack.py'))['pack']('battle-report-emd', archive)
    emd = packages.install(archive)
    settings = packages.settings(emd.id)
    settings.update(leftColor='#e9bd2b', rightColor='#7528bc')
    packages.set_settings(emd.id, settings)
    packages.activate(emd.id)
    view.setUrl(QUrl(server.url + '/hero-stats/?observer=1&preview=1'))
    wait_for(lambda: js(page, "document.documentElement.dataset.hudTheme === 'emd' && document.querySelectorAll('.team h2').length === 2"))
    palette = settled_layout_measure(page, """JSON.stringify((() => {
        const title=getComputedStyle(document.querySelector('.title'));
        return {rule:title.borderBottomColor, shadow:title.boxShadow,
            teams:[...document.querySelectorAll('.team h2')].map(e=>getComputedStyle(e).borderTopColor)};
    })())""")
    assert palette['rule'] == 'rgb(69, 86, 91)' and palette['shadow'] == 'none', palette
    assert palette['teams'] == ['rgb(233, 189, 43)', 'rgb(117, 40, 188)'], palette


@pytest.mark.parametrize('size',[(1280,720),(1920,1080)])
@pytest.mark.parametrize('observer',[False,True])
def test_fight_recap_outer_headers_and_timeline_chronology(hud,size,observer,tmp_path):
    from tournament_analytics_cases import logo
    from pathlib import Path
    from runpy import run_path
    view,page,packages,server,sample = hud
    emd = (size[0] == 1280) != observer
    english = size[0] == 1920
    if emd:
        source = tmp_path / 'emd.zip'
        run_path(str(Path(__file__).resolve().parents[2] / 'hud-presets/pack.py'))['pack']('battle-report-emd', source)
        packages.install(source)
        packages.activate('battle-report-emd')
    if english:
        server.set_language('en')
    recap = deepcopy(server.fight_recap(preview=True))
    recap['teamLogos']={'2':logo(),'3':logo()}
    original=recap['recap']['events']
    # Same-second distinct events stay in observed order. Include a longer
    # fight, so a height cap must explicitly indicate omitted earlier rows.
    full=[{**original[i%len(original)],'id':f'evt-{i}', 'gameSeconds':870+i//2,
           **({'assists': original[i%len(original)]['assists']} if i%2 else {})}
          for i in range(14)]
    for i,row in enumerate(full):
        if i%2 == 0:
            row.pop('assists',None)
            row['souls']=None
        else:
            actor = row['actor']
            team = next(t for t in recap['recap']['teams'] if t['side'] == actor['side'])
            row['assists'] = [p for p in team['players'] if p['name'] != actor['name']][:2]
            row['assistsComplete'] = True
    recap['recap']['events']=full
    server._recap_preview=recap
    wait_for_viewport(view,page,*size)
    view.setUrl(QUrl(server.url+'/fight-recap/?preview=1'+('&observer=1' if observer else '')))
    wait_for(lambda:js(page,"document.documentElement.dataset.graphicReady==='1' && document.querySelectorAll('.team-head .broadcast-team-logo').length===2"))
    measure = """JSON.stringify((() => {
        const board=document.getElementById('board'), r=board.getBoundingClientRect();
        const g = e=>{const b=e.getBoundingClientRect();return [b.left,b.right,b.width]};
        const headers=[...document.querySelectorAll('.team-head')].map(h=>({
            name:g(h.querySelector('.team-name')), logo:g(h.querySelector('.broadcast-team-logo')), score:g(h.querySelector('.score'))
        }));
        const events=[...document.querySelectorAll('#events li')].map(li=>{
            const [killer,victim]=li.querySelectorAll('.label'), a=li.querySelector('.assist'),
                award=li.querySelector('.award'), arrow=li.querySelector('.arrow');
            const color=e=>getComputedStyle(e).color;
            return {id:li.dataset.eventId, time:li.querySelector('time').textContent,
                assist:a.textContent, reward:award.textContent, portrait:killer.querySelector('.portrait').getBoundingClientRect().width,
                helperCount:a.querySelectorAll('.portrait').length, assistTitle:a.title,
                side:a.dataset.side, killerSide:killer.dataset.side, awardSide:award.dataset.side,
                helperColor:color(a), killerColor:color(killer), awardColor:color(award),
                position:g(killer)[1]<=g(a)[0]+.5 && g(a)[1]<=g(award)[0]+.5 &&
                    g(award)[1]<=g(arrow)[0]+.5 && g(arrow)[1]<=g(victim)[0]+.5,
                fit:[...a.querySelectorAll('.portrait')].every(p=>g(p)[0]>=g(a)[0]-.5 && g(p)[1]<=g(a)[1]+.5)};
        });
        return {headers, events, rosterHeaders:[...document.querySelectorAll('.team:first-child th')].map(e=>e.textContent),
            rosterAssists:[...document.querySelectorAll('.team td:nth-child(3)')].map(e=>e.textContent),
            count:document.querySelector('#timeline-range').textContent,
            columns:[...document.querySelectorAll('#event-columns span')].map(e=>e.textContent),
            columnFit:[...document.querySelectorAll('#event-columns span')].every(e=>e.scrollWidth<=e.clientWidth+1),
            fit:board.scrollHeight<=board.clientHeight+1 && board.scrollWidth<=board.clientWidth+1 &&
                [...document.querySelectorAll('#events li')].every(li=>li.getBoundingClientRect().bottom<=r.bottom+.5),
            viewport:[innerWidth,innerHeight], board:[r.left/innerWidth,r.top/innerHeight,r.right/innerWidth,r.bottom/innerHeight]};
    })())"""
    data=settled_layout_measure(page,measure)
    assert data['fit'],data
    assert data['rosterHeaders'][2] == ('Ast.' if english else 'Асс.'),data
    assert any(value.isdigit() for value in data['rosterAssists']),data
    left,right=data['headers']
    assert left['name'][1]<=left['logo'][0]<=left['logo'][1]<=left['score'][0],data
    assert right['score'][1]<=right['logo'][0]<=right['logo'][1]<=right['name'][0],data
    assert min(left['logo'][2],right['logo'][2])>=size[1]*.03,data
    assert len(data['events'])>=5,data
    assert [row['id'] for row in data['events']]==[row['id'] for row in full[-len(data['events']):]],data
    if len(data['events'])<len(full):
        assert str(len(data['events'])) in data['count'] and str(len(full)) in data['count'],data
    assert data['columns'] == (['Time','Killer','Assists','Souls','','Victim'] if english else
                               ['Время','Убийца','Ассисты','Души','','Жертва']), data
    assert data['columnFit'],data
    assert all(row['position'] and row['fit'] for row in data['events']),data
    assert all(row['portrait']>=size[1]*.018 for row in data['events']),data
    assert all(row['assist']=='—' and row['reward']=='—' for row in data['events'] if int(row['id'][4:])%2==0),data
    assert all(row['helperCount']==2 and row['assist'].endswith('2') and
               row['side']==row['killerSide']==row['awardSide'] and
               row['helperColor']==row['killerColor']==row['awardColor']
               for row in data['events'] if int(row['id'][4:])%2==1),json.dumps(data['events'],ensure_ascii=False)
    if observer:
        assert data['board'][0]>=.67 and data['board'][1]>=.22 and data['board'][3]<=.66,data


@pytest.mark.parametrize('emd,observer', [(False, True), (True, False)])
def test_fight_recap_first_kill_visible_on_open_without_waiting_for_second(hud, tmp_path, emd, observer):
    from pathlib import Path
    from runpy import run_path
    view, page, packages, server, sample = hud
    if emd:
        archive = tmp_path / 'emd.zip'
        run_path(str(Path(__file__).resolve().parents[2] / 'hud-presets/pack.py'))['pack']('battle-report-emd', archive)
        packages.install(archive)
        packages.activate('battle-report-emd')
    sample = deepcopy(sample)
    killer, victim = (t['players'][0]['name'] for t in sample['teams'])
    sample.update(gameClock='0:05', events=[{'id':'first', 'kind':'kill', 'gameClock':'0:05',
                  'actor':killer, 'actorSide':2, 'target':victim, 'targetSide':3}])
    server.publish(sample, match_id='12345')
    view.setUrl(QUrl(server.url + '/fight-recap/' + ('?observer=1' if observer else '')))
    wait_for(lambda:js(page, "document.documentElement.dataset.graphicReady === '1' && !document.querySelector('#board').hidden"))
    assert js(page, "document.querySelector('#events li time').textContent") == '0:05'
    assert js(page, "document.querySelector('.team th:nth-child(3)').textContent") == 'Асс.'
    assert js(page, "document.querySelector('#events li .assist').textContent") == '—'
    if emd:
        assert js(page, "document.documentElement.dataset.hudTheme") == 'emd'


def test_alt2_measured_headshots_and_precision_update_ready_table(hud, tmp_path):
    from observer_assist.hero_stats import HeroStatistics
    from observer_assist.tournaments import TournamentHistory, TournamentStore

    view, page, _, server, frame = hud
    frame = deepcopy(frame)
    frame['matchId'] = '108575009'
    frame['gameClock'] = '49:12'
    for team in frame['teams']:
        for index, player in enumerate(team['players']):
            player.update(_accountId=team['side'] * 100 + index, heroId=index + 1,
                          name=f'Player {team["side"]}-{index}')
            player.pop('displayName', None)
            player.pop('lane', None)
    with TournamentStore(tmp_path / 'precision.sqlite') as db:
        tid = db.create('Cup')
        left, right, _ = db.import_match(tid, frame)
        db.record(tid, left, right, 2, frame)
        history = TournamentHistory(db.get(tid), left, right)
    def metadata(ident):
        return {'match_info': {'match_id': int(ident), 'duration_s': 2952, 'players': [
            {'account_id': 200, 'hero_id': 1, 'team': 0, 'stats': [
                {'time_stamp_s': 2952, 'shots_hit': 1444, 'shots_missed': 828,
                 'hero_bullets_hit': 297, 'hero_bullets_hit_crit': 88},
            ]}
        ]}}
    server._hero_statistics = HeroStatistics(lambda *_a, **_kw: [], match_metadata=metadata)
    server.set_tournament_history(history)
    server.set_hero_history_enabled(True)
    frame['matchId'] = '108575010'
    server.publish(frame, match_id=frame['matchId'])
    view.setUrl(QUrl(server.url + '/hero-stats/?observer=1'))
    script = """(() => {
        const row = document.querySelector('#teams tbody tr');
        if (!row) return false;
        const cells = [...row.cells].slice(-2);
        if (!cells.every(cell => cell.textContent.includes('%'))) return false;
        return JSON.stringify(cells.map(cell => [cell.textContent, cell.title]));
    })()"""
    measured = json.loads(wait_for(lambda: js(page, script)))
    assert [value.replace(' ', '').replace('\u00a0', '') for value, _ in measured] == ['29,6%', '63,6%']
    assert all('1/1' in title for _, title in measured)
    assert js(page, "document.querySelectorAll('#teams tbody tr')[1].cells.length") == 7
    assert js(page, "document.querySelectorAll('#teams tbody tr')[1].lastElementChild.textContent") == '—'
    assert js(page, "document.querySelector('.team-rate').textContent.includes('100')")


def test_player_card_explicit_live_and_empty_tournament_fields(hud):
    view,page,packages,server,sample=hud
    from observer_assist.tournaments import TournamentHistory
    sample=deepcopy(sample)
    for team in sample['teams']:
        for player in team['players']:
            if player['name']==sample['selected']['player']:
                player.update(heroDamage=9000,heroHealing=321,objectiveDamage=1234,kills=1,deaths=1,assists=1)
    server.set_tournament_history(TournamentHistory({'id':'a'*32,'name':'Cup','teams':[],'matches':[]}))
    server.set_hero_history_enabled(True)
    server.telemetry=sample
    view.setUrl(QUrl(server.url+'/player-card/?observer=1'))
    wait_for(lambda: js(page,"location.pathname === '/player-card/' && document.querySelector('#current-healing')?.textContent==='321'"))
    assert js(page,"document.querySelector('#current-result').textContent.replace(/\\s/g,'')==='66,7%' && document.querySelector('#current-match').textContent==='In match...'")
    assert js(page,"document.querySelector('#card').firstElementChild.id==='tournament'")
    assert js(page,"!document.querySelector('#win-row').hidden && !document.querySelector('#healing-row').hidden")
    assert js(page,"document.querySelector('#wins').textContent==='—' && document.querySelector('#healing').textContent==='—'")
    assert js(page,"document.querySelector('#current-objective').textContent.replace(/\\s/g,'')==='1234'")


def test_stats_objectives_then_healing_on_both_sides(hud):
    view, page, packages, server, sample = hud
    sample = deepcopy(sample)
    for team in sample['teams']:
        team['players'][0].update(objectiveDamage=234, heroHealing=567)
    server.telemetry = sample
    view.setUrl(QUrl(server.url+'/stats/?observer=1'))
    wait_for(lambda: js(page, "location.pathname==='/stats/' && document.querySelectorAll('tbody tr').length>0"))
    assert js(page, """[...document.querySelectorAll('table.team')].length===2 &&
        [...document.querySelectorAll('table.team')].every(t =>
            t.querySelector('col:nth-last-child(2)').className==='objective' &&
            t.querySelector('col:last-child').className==='healing' &&
            t.tBodies[0].rows[0].cells[8].textContent==='234' &&
            t.tBodies[0].rows[0].cells[9].textContent==='567')""")
