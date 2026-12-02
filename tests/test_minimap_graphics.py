from urllib.error import HTTPError
from urllib.request import urlopen
from zipfile import ZipFile
from unittest.mock import Mock

import cv2
import numpy as np
import pytest

from observer_assist.hud_packages import HudPackages
from observer_assist.minimap_graphics import SpectatorMinimap, native_minimap
from observer_assist.panorama_hud_mode import PanoramaTelemetryServer


def test_preserves_native_colors_across_pov_changes():
    image = np.full((90, 90, 3), 62, dtype=np.uint8)
    colors = ([28, 153, 205], [43, 205, 64], [205, 71, 31], [38, 55, 140])
    for y, color in enumerate(colors, 40):
        image[y, 35:45] = color
    result = native_minimap(image)
    for y, color in enumerate(colors, 40):
        assert list(result[y, 38]) == [*color, 255]
    switched = image.copy()
    switched[40, 35:45], switched[43, 35:45] = colors[3], colors[0]
    after = native_minimap(switched)
    assert list(after[40, 38]) == [*colors[3], 255]
    assert list(after[43, 38]) == [*colors[0], 255]
    assert list(after[44, 44]) == [62, 62, 62, 255]
    assert list(after[0, 0]) == [0, 0, 0, 0]


def test_serves_native_minimap_only_when_a_match_is_available(tmp_path):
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
        def frame(self, match, perspective=None):
            calls.append((match, perspective))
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
        assert calls == [('test-match', None)]
        server.publish({'selected': {'player': 'A'}, 'teams': [
            {'side': 2, 'players': [{'name': 'A'}]}, {'side': 3, 'players': [{'name': 'B'}]}]}, match_id='test-match')
        with urlopen(url) as response:
            assert response.read() == b'frame'
        assert calls[-1] == ('test-match', 2)
        server.publish({'selected': {'player': 'B'}, 'teams': [
            {'side': 2, 'players': [{'name': 'A'}]}, {'side': 3, 'players': [{'name': 'B'}]}]}, match_id='test-match')
        with urlopen(url) as response:
            assert response.read() == b'frame'
        assert calls[-1] == ('test-match', 3)
    finally:
        server.close()


def test_drops_frame_when_deadlock_loses_focus():
    api = Mock()
    api.foreground_snapshot.return_value = Mock(title='Another window')
    capture = SpectatorMinimap(api)
    capture.cached = b'previous map'
    assert capture.frame('spectator-match') is None
    assert capture.cached is None
    api.occluders.assert_not_called()
