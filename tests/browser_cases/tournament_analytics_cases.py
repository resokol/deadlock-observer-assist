"""Tournament analytics layout on the real HUD server and Chromium."""
import json

from PySide6.QtCore import QUrl
from PySide6.QtTest import QTest

from battle_report_cases import hud, qt_application, js, wait_for
from observer_assist.tournaments import TournamentHistory


def data(title='Winter Cup'):
    return {
        'id': 'cup', 'name': title,
        'teams': [
            {'id': 'A', 'name': 'Alpha', 'players': [{'id': 'a', 'name': 'Ada'}]},
            {'id': 'B', 'name': 'Beta', 'players': [{'id': 'b', 'name': 'Ben'}]},
        ],
        'matches': [{'id': '1', 'left': 'A', 'right': 'B', 'winner': 2, 'durationSeconds': 600,
                     'players': [
                         {'playerId': 'a', 'side': 2, 'hero': 1, 'heroName': 'Haze',
                          'souls': 15000, 'heroDamage': 8000, 'ownedItems': [10, 20],
                          'purchaseHistory': [{'itemId': 10, 'name': 'Extra Health'}]},
                         {'playerId': 'b', 'side': 3, 'hero': 2, 'heroName': 'Lash'}]}],
    }


def test_tournament_report_live_layout_and_empty_state(hud):
    view, page, _, server, _ = hud
    server.set_tournament_history(TournamentHistory(data()))
    view.setUrl(QUrl(server.url + '/tournament-analytics/'))
    wait_for(lambda: js(page, "document.querySelector('h1')?.textContent === 'Winter Cup'"))
    assert js(page, "document.querySelectorAll('.section').length") == 8
    assert js(page, "document.querySelector('#report').textContent.includes('Ada')")
    for width, height in ((1280,720), (1920,1080), (3440,1440)):
        view.resize(width, height)
        QTest.qWait(60)
        size = json.loads(js(page, '''JSON.stringify((() => {
            const board = document.querySelector('#report'), r = board.getBoundingClientRect();
            return [r.width / innerWidth, r.height / innerHeight,
                ...Array.from(document.querySelectorAll('.section')).map(card =>
                    card.scrollHeight <= card.clientHeight + 1 && card.scrollWidth <= card.clientWidth + 1)];
        })())'''))
        assert .84 <= size[0] <= .86 and .84 <= size[1] <= .86
        assert all(size[2:]), size
    empty = data('Next Cup')
    empty['matches'] = []
    server.set_tournament_history(TournamentHistory(empty))
    wait_for(lambda: js(page, "document.querySelector('h1')?.textContent === 'Next Cup' && !document.querySelector('#empty').hidden"))
    assert not js(page, "document.querySelector('#report').innerText.includes('Ada')")


def test_carousel_english_and_sample_counts(hud):
    view, page, _, server, _ = hud
    server.set_language('en')
    server.set_tournament_history(TournamentHistory(data()))
    view.setUrl(QUrl(server.url + '/tournament-analytics/?mode=carousel'))
    wait_for(lambda: js(page, "document.querySelector('h1')?.textContent === 'Winter Cup'"))
    assert js(page, "document.documentElement.lang") == 'en'
    assert js(page, "document.querySelectorAll('.section:not([hidden])').length") == 1
    assert js(page, "document.querySelector('#report').innerText.includes('Standings')")
    wait_for(lambda: js(page, "document.querySelector('#report').innerText.includes('Category leaders')"))
    assert js(page, "document.querySelector('#report').innerText.includes('n=1')")
