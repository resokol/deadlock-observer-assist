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
                     'teamMetrics': {'2':{'kills':20}},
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
    assert js(page, "document.querySelector('#report').textContent.split('Лучший K/D/A').length") == 2
    assert js(page, "document.querySelector('[data-category=records]').textContent.includes('9/2/5')")
    assert js(page, "document.querySelector('[data-category=leaders]').textContent.includes('Участие в убийствах')")
    assert js(page, "document.querySelector('[data-category=leaders] .value strong').textContent") == '70%'
    assert js(page, "document.querySelector('#report').textContent.includes('Alpha — Beta')")
    assert js(page, "document.querySelector('.team-logo')?.src.startsWith('data:image/png;base64,')")
    wait_for(lambda: js(page, "document.documentElement.dataset.graphicReady === '1' && "
        "document.querySelectorAll('.hero-portrait[data-art]').length > 0 && document.querySelectorAll('.item[data-art]').length >= 12"))
    assert not js(page, "(/n=|игровые замеры|#1(?:\\D|$)|Совпадения инвентаря|замеров/i).test(document.querySelector('#report').textContent)")
    assert js(page, "!document.querySelector('#backdrop') && getComputedStyle(document.body).backgroundColor === 'rgba(0, 0, 0, 0)'")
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
    assert js(page, "document.querySelector('#report').textContent.split('Best K/D/A').length") == 2
    assert js(page, "document.querySelector('[data-category=records]').textContent.includes('9/2/5')")
    assert js(page, "document.querySelector('[data-category=leaders]').textContent.split('Kill participation').length") == 2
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


def dense_data():
    fixture = data('EMD.ONE CUP 2026')
    example = fixture['matches'][0]['players'][0]
    heroes = ('Haze', 'Lash', 'Bebop', 'Warden', 'McGinnis', 'Seven', 'Ivy', 'Infernus',
              'Abrams', 'Silver', 'Paige', 'Dynamo', 'Lady Geist', 'Kelvin', 'Wraith',
              'Vindicta', 'Yamato', 'Paradox', 'Victor', 'Calico', 'Shiv', 'Holliday',
              'Mo and Krill', 'Drifter')
    fixture['teams'] = []
    fixture['matches'] = []
    for index, name in enumerate(('Collective', 'ABRAHAMS', 'Leviathan', 'EMD Legion')):
        roster = [{'id': f'p{index}-{slot}', 'name': f'Player_{index}_{slot}'} for slot in range(6)]
        fixture['teams'].append({'id': str(index), 'name': name, 'logo': logo(), 'players': roster})
    for game in range(2):
        players = []
        for side_index in range(2):
            team_index = game * 2 + side_index
            for slot, player in enumerate(fixture['teams'][team_index]['players']):
                hero_index = team_index * 6 + slot
                players.append({**example, 'playerId': player['id'], 'side': 2 + side_index,
                                'hero': hero_index + 1, 'heroName': heroes[hero_index],
                                'lane': (1, 4, 6)[slot // 2]})
        fixture['matches'].append({'id': str(game+1), 'left': str(game*2), 'right': str(game*2+1),
                                   'winner': 2, 'durationSeconds': 1500+game*100, 'players': players})
    return fixture


def test_alt7_full_summary_art_is_readable_at_broadcast_sizes(hud, tmp_path):
    """All 3 full 12-item builds, standings and lane portraits fit at 720p."""
    from runpy import run_path
    from pathlib import Path
    view, page, packages, server, _ = hud
    archive = tmp_path / 'emd.zip'
    root = Path(__file__).resolve().parents[2]
    run_path(str(root / 'hud-presets/pack.py'))['pack']('battle-report-emd', archive)
    installed = packages.install(archive)
    packages.activate(installed.id)
    server.set_tournament_history(TournamentHistory(dense_data()))
    view.setUrl(QUrl(server.url + '/tournament-analytics/'))
    wait_for(lambda: js(page, "document.documentElement.dataset.graphicReady === '1' && "
        "document.documentElement.dataset.hudTheme === 'emd' && document.querySelectorAll('.item[data-art]').length === 36"))
    for width, height in ((1280, 720), (1920, 1080), (3440, 1440)):
        wait_for_viewport(view, page, width, height)
        measured = settled_layout_measure(page, """JSON.stringify((() => {
            const all = selector => [...document.querySelectorAll(selector)];
            const min = selector => Math.min(...all(selector).map(e => e.getBoundingClientRect().width));
            const fit = selector => all(selector).every(e => {
                const a=e.getBoundingClientRect(), p=e.closest('.entry').getBoundingClientRect();
                return a.left>=p.left-1 && a.right<=p.right+1 && a.top>=p.top-1 && a.bottom<=p.bottom+1;
            });
            return {portraits:min('.entry:not(.build-entry) > .identity > .hero-portrait'),
                logos:min('.team-logo'), items:min('.item'), buildPortraits:min('.build-entry .hero-portrait'),
                lanePortraits:min('.lane-pair .hero-portrait'), itemCount:all('.item').length,
                teams:all('[data-category=teams] .entry').length, builds:all('.build-entry').length,
                lanes:all('[data-category=lanes] .entry').length, sections:all('.section').length,
                fit:fit('.hero-portrait,.team-logo,.item,.identity-copy,.value') &&
                    all('.section').every(card => card.scrollHeight <= card.clientHeight+1 &&
                        card.scrollWidth <= card.clientWidth+1) &&
                    all('.entry').every(row => row.scrollHeight <= row.clientHeight+1)};
        })())""")
        view.grab().save(str(tmp_path / f'alt7-{width}x{height}.png'))
        assert measured['itemCount'] == 36 and measured['teams'] == 4 and measured['builds'] == 3 and measured['lanes'] == 3 and measured['sections'] == 8, measured
        assert measured['portraits'] >= height * .055 and measured['logos'] >= height * .055, measured
        assert measured['buildPortraits'] >= height * .052 and measured['items'] >= height * .035, measured
        assert measured['lanePortraits'] >= height * .029, measured
        assert measured['fit'], measured


def test_alt7_carousel_full_build_strip_and_lane_art_remain_visible(hud, tmp_path):
    view, page, _, server, _ = hud
    server.set_tournament_history(TournamentHistory(dense_data()))
    server.set_tournament_analytics_interval(60)
    view.setUrl(QUrl(server.url + '/tournament-analytics/?mode=carousel'))
    wait_for(lambda: js(page, "document.documentElement.dataset.graphicReady === '1' && "
        "document.querySelectorAll('.item[data-art]').length === 96"))
    for width, height in ((1280,720), (1920,1080), (3440,1440)):
        wait_for_viewport(view, page, width, height)
        # Exercise the same slide-selection function used by the carousel timer.
        for slide, section in ((0,'teams'), (4,'builds'), (7,'lanes')):
            js(page, f"slideIndex={slide};showSlide();")
            measured = settled_layout_measure(page, """JSON.stringify((() => {
                const card = document.querySelector('.section:not([hidden])');
                const all = selector => [...card.querySelectorAll(selector)];
                const min = selector => Math.min(...all(selector).map(e => e.getBoundingClientRect().width));
                const fit = selector => all(selector).every(e => {
                    const a=e.getBoundingClientRect(), p=e.closest('.entry').getBoundingClientRect();
                    return a.left>=p.left-1 && a.right<=p.right+1 && a.top>=p.top-1 && a.bottom<=p.bottom+1;
                });
                return {category:card.dataset.category, rows:all('.entry').length,
                    logos:min('.team-logo'), items:min('.item'), portraits:min('.hero-portrait'), count:all('.item').length,
                    fit:fit('.hero-portrait,.team-logo,.item,.identity-copy,.value') &&
                        card.scrollHeight<=card.clientHeight+1 && card.scrollWidth<=card.clientWidth+1 &&
                        all('.entry').every(e=>e.scrollHeight<=e.clientHeight+1)};
            })())""")
            assert measured['category'] == section and measured['fit'], measured
            if section == 'teams':
                assert measured['rows'] == 4 and measured['logos'] >= height*.060, measured
            elif section == 'builds':
                assert measured['count'] == 96 and measured['rows'] == 8, measured
                assert measured['items'] >= height*.050 and measured['portraits'] >= height*.058, measured
                view.grab().save(str(tmp_path/f'alt7-carousel-builds-{width}x{height}.png'))
            else:
                assert measured['rows'] == 6 and measured['portraits'] >= height*.032, measured
