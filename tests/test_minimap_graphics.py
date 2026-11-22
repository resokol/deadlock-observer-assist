from urllib.error import HTTPError
from urllib.request import urlopen
from zipfile import ZipFile
from unittest.mock import Mock

import cv2
import numpy as np
import pytest

from observer_assist.hud_packages import HudPackages
from observer_assist.minimap_graphics import SpectatorMinimap, recolor_minimap
from observer_assist.panorama_hud_mode import PanoramaTelemetryServer


def test_remaps_both_live_line_colors_and_leaves_neutral_pixels_and_shape():
    image = np.full((90, 90, 3), 62, dtype=np.uint8)
    image[40, 35:45] = [28, 153, 205]
    image[41, 35:45] = [104, 128, 136]
    image[48, 45:55] = [205, 71, 31]
    result = recolor_minimap(image, ('#ff0040', '#00f859'))
    assert list(result[40, 38]) == [64, 0, 255, 255]
    assert result[41, 38, 2] > 3 * int(result[41, 38, 1])
    assert list(result[48, 48]) == [89, 248, 0, 255]
    assert list(result[44, 44]) == [62, 62, 62, 255]
    assert list(result[0, 0]) == [0, 0, 0, 0]


def test_serves_palette_from_battle_report_only_when_a_match_is_available(tmp_path):
    archive = tmp_path / 'battle.zip'
    with ZipFile(archive, 'w') as package:
        package.writestr('index.html', '<html></html>')
        package.writestr('hud.json', '{"id":"battle-report","name":"Report","author":"Test","version":"1","game":"deadlock"}')
        package.writestr('panel.json', '{"fields":['
                         '{"key":"leftColor","label":"Left","type":"color","default":"#ee4411"},'
                         '{"key":"rightColor","label":"Right","type":"color","default":"#0011ff"}]}')
    library = HudPackages(tmp_path / 'library')
    library.install(archive)
    calls = []

    class Capture:
        def frame(self, match, colors):
            calls.append((match, colors))
            return b'frame'

    server = PanoramaTelemetryServer(0, library, minimap=Capture())
    try:
        url = server.url + '/hud-minimap.png'
        with pytest.raises(HTTPError) as absent:
            urlopen(url)
        assert absent.value.code == 404
        with urlopen(url + '?preview=1') as response:
            assert response.headers.get_content_type() == 'image/png'
            assert response.read(8) == b'\x89PNG\r\n\x1a\n'
        server.publish({'teams': [{'side': 2, 'players': []}]}, match_id='test-match')
        library.set_settings('battle-report', {'leftColor': '#ff0011', 'rightColor': '#4455aa'})
        with urlopen(url) as response:
            assert response.read() == b'frame'
        assert calls == [('test-match', ('#ff0011', '#4455aa'))]
    finally:
        server.close()


def test_drops_frame_when_deadlock_loses_focus():
    api = Mock()
    api.foreground_snapshot.return_value = Mock(title='Another window')
    capture = SpectatorMinimap(api)
    capture.cached = b'previous map'
    assert capture.frame('spectator-match', ('#ff0011', '#4455aa')) is None
    assert capture.cached is None
    api.occluders.assert_not_called()
