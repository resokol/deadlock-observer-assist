from observer_assist.hero_stats import HeroStatistics, PLAYER_CARD_FIELDS
from observer_assist.hud_packages import HudPackages
from observer_assist.panorama_hud_mode import PanoramaTelemetryServer
from urllib.request import urlopen
import json


def test_local_card_matches_selected_player_and_persists_field_selection(tmp_path):
    bridge = PanoramaTelemetryServer(port=0, packages=HudPackages(tmp_path))
    try:
        route = '/api/v1/player-card?preview=1'
        with urlopen(bridge.url + route, timeout=2) as response:
            card = json.load(response)
        assert card['player']['name']
        assert set(card['fields']) == set(PLAYER_CARD_FIELDS)
        bridge.set_player_card_fields(['name', 'kda', 'invalid'])
        with urlopen(bridge.url + route, timeout=2) as response:
            assert json.load(response)['fields'] == ['name', 'kda']
        with urlopen(bridge.url + '/player-card/', timeout=2) as response:
            assert b'player-card.js' in response.read()
        with urlopen(bridge.url + '/api/v1/player-card/events?preview=1', timeout=2) as response:
            assert json.loads(response.readline().removeprefix(b'data: '))['fields'] == ['name', 'kda']
    finally:
        bridge.close()
