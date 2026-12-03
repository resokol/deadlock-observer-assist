"""Tournament analytics layout on the real HUD server and Chromium."""
import json
from base64 import b64encode
import struct
import zlib

from PySide6.QtCore import QUrl
from PySide6.QtTest import QTest

from battle_report_cases import hud, qt_application, js, wait_for, wait_for_viewport, settled_layout_measure
from observer_assist.tournaments import TournamentHistory


def logo():
    def chunk(tag, content):
        return struct.pack('!I', len(content)) + tag + content + struct.pack('!I', zlib.crc32(tag + content))
    raw = (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('!2I5B', 1, 1, 8, 6, 0, 0, 0))
           + chunk(b'IDAT', zlib.compress(b'\0\xff\xa0\x32\xff')) + chunk(b'IEND', b''))
    return 'data:image/png;base64,' + b64encode(raw).decode()


def data(title='Winter Cup'):
    items = ['Extra Health', 'Active Reload', 'Aerial Mastery', 'Alchemical Fire', 'Ancient Shielding',
             'Arcane Surge', 'Arctic Blast', 'Armor Piercing Rounds', 'Backstabber', 'Basic Magazine',
             'Battle Vest', 'Berserker']
    return {
        'id': 'cup', 'name': title,
        'teams': [
            {'id': 'A', 'name': 'Alpha', 'logo': logo(), 'players': [{'id': 'a', 'name': 'Ada'}]},
            {'id': 'B', 'name': 'Beta', 'players': [{'id': 'b', 'name': 'Ben'}]},
        ],
        'matches': [{'id': '1', 'left': 'A', 'right': 'B', 'winner': 2, 'durationSeconds': 600,
                     'players': [
                         {'playerId': 'a', 'side': 2, 'hero': 1, 'heroName': 'Haze',
                          'souls': 15000, 'heroDamage': 8000, 'kills': 9, 'deaths': 2, 'assists': 5,
                          'objectiveDamage': 4000, 'ownedItems': list(range(10, 22)),
                          'purchaseHistory': [{'itemId': i, 'name': name} for i, name in enumerate(items, 10)]},
                         {'playerId': 'b', 'side': 3, 'hero': 2, 'heroName': 'Lash'}]}],
    }


def test_tournament_report_live_layout_and_empty_state(hud):
    view, page, _, server, _ = hud
    server.set_tournament_history(TournamentHistory(data()))
    view.setUrl(QUrl(server.url + '/tournament-analytics/'))
    wait_for(lambda: js(page, "document.querySelector('h1')?.textContent === 'Winter Cup'"))
    assert js(page, "document.querySelectorAll('.section').length") == 8
    assert js(page, "document.querySelector('#report').textContent.includes('Ada')")
    assert js(page, "document.querySelector('#report').textContent.includes('Винрейт команд')")
    assert js(page, "document.querySelector('#report').textContent.includes('Лучшие герои')")
    assert js(page, "document.querySelector('#report').textContent.includes('Лучшие сборки')")
    assert js(page, "document.querySelector('#report').textContent.includes('Лучший K/D/A')")
    assert js(page, "document.querySelector('#report').textContent.includes('Alpha — Beta')")
    assert js(page, "document.querySelector('.team-logo')?.src.startsWith('data:image/png;base64,')")
    wait_for(lambda: js(page, "document.documentElement.dataset.graphicReady === '1' && "
        "document.querySelectorAll('.hero-portrait[data-art]').length > 0 && document.querySelectorAll('.item[data-art]').length >= 12"))
    assert not js(page, "(/n=|игровые замеры|#1(?:\\D|$)|Совпадения инвентаря|замеров/i).test(document.querySelector('#report').textContent)")
    assert js(page, "getComputedStyle(document.querySelector('#backdrop')).backdropFilter === 'none' && !getComputedStyle(document.querySelector('#backdrop')).filter.includes('blur(')")
    for width, height in ((1280,720), (1920,1080), (3440,1440)):
        wait_for_viewport(view, page, width, height)
        size = settled_layout_measure(page, """JSON.stringify((() => {
            const board = document.querySelector('#report'), r = board.getBoundingClientRect();
            const items = [...document.querySelectorAll('.item')];
            return {viewport:[innerWidth,innerHeight,devicePixelRatio],
                width:r.width / innerWidth, height:r.height / innerHeight,
                sectionsFit:[...document.querySelectorAll('.section')].every(card =>
                    card.scrollHeight <= card.clientHeight + 1 && card.scrollWidth <= card.clientWidth + 1),
                itemsFit:items.every(item => {
                    const a=item.getBoundingClientRect(), b=item.closest('.entry').getBoundingClientRect();
                    return a.left>=b.left-1 && a.right<=b.right+1 && a.top>=b.top-1 && a.bottom<=b.bottom+1;
                }),
                count:items.length,
                minItemWidth:Math.min(...items.map(i=>i.getBoundingClientRect().width)),
                computedItemWidth:getComputedStyle(items[0]).width};
        })())""")
        assert size['viewport'][:2] == [width, height], size
        assert .84 <= size['width'] <= .86 and .84 <= size['height'] <= .86, size
        assert size['sectionsFit'] and size['itemsFit'] and size['count'] >= 12, size
        if height == 1080:
            assert size['minItemWidth'] >= 24, size
    empty = data('Next Cup')
    empty['matches'] = []
    server.set_tournament_history(TournamentHistory(empty))
    wait_for(lambda: js(page, "document.querySelector('h1')?.textContent === 'Next Cup' && !document.querySelector('#empty').hidden"))
    assert not js(page, "document.querySelector('#report').innerText.includes('Ada')")


def test_carousel_english_viewer_copy(hud):
    view, page, _, server, _ = hud
    server.set_language('en')
    server.set_tournament_history(TournamentHistory(data()))
    view.setUrl(QUrl(server.url + '/tournament-analytics/?mode=carousel'))
    wait_for(lambda: js(page, "document.querySelector('h1')?.textContent === 'Winter Cup'"))
    assert js(page, "document.documentElement.lang") == 'en'
    assert js(page, "document.querySelectorAll('.section:not([hidden])').length") == 1
    assert js(page, "document.querySelector('#report').innerText.includes('Team win rates')")
    wait_for(lambda: js(page, "document.querySelector('#report').innerText.includes('Best performance')"))
    assert not js(page, "(/n=|samples|inventory matches/i).test(document.querySelector('#report').innerText)")


def test_carousel_duration_changes_live_without_reopening(hud):
    view, page, _, server, _ = hud
    server.set_tournament_analytics_interval(60)
    server.set_tournament_history(TournamentHistory(data()))
    view.setUrl(QUrl(server.url + '/tournament-analytics/?mode=carousel'))
    wait_for(lambda: js(page, "document.querySelector('h1')?.textContent === 'Winter Cup' && document.querySelector('#slide')?.textContent === '1 / 8'"))
    server.set_tournament_analytics_interval(3)
    wait_for(lambda: js(page, "document.querySelector('#report').dataset.carouselSeconds === '3'"))
    QTest.qWait(500)
    assert js(page, "document.querySelector('#slide').textContent") == '1 / 8'
    wait_for(lambda: js(page, "document.querySelector('#slide')?.textContent === '2 / 8'"))
    server.set_tournament_analytics_interval(60)
    wait_for(lambda: js(page, "document.querySelector('#report').dataset.carouselSeconds === '60'"))
    current = js(page, "document.querySelector('#slide').textContent")
    QTest.qWait(3200)
    assert js(page, "document.querySelector('#slide').textContent") == current
    view.setUrl(QUrl(server.url + '/tournament-analytics/?mode=carousel&interval=10'))
    wait_for(lambda: js(page, "document.querySelector('#report').dataset.carouselSeconds === '10'"))
    server.set_tournament_analytics_interval(3)
    QTest.qWait(500)
    assert js(page, "document.querySelector('#report').dataset.carouselSeconds") == '10'
