from urllib.error import HTTPError
from urllib.request import urlopen
from zipfile import ZipFile
from unittest.mock import Mock

import cv2
import numpy as np
import pytest

from observer_assist.hud_packages import HudPackages
from observer_assist.minimap_graphics import SpectatorMinimap, native_minimap, minimap_preview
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
    library.activate('battle-report')
    calls = []

    class Capture:
        def frame(self, match, perspective=None, colors=None):
            calls.append((match, perspective, colors))
            return b'frame'

    server = PanoramaTelemetryServer(0, library, minimap=Capture())
    try:
        url = server.url + '/hud-minimap.png'
        with pytest.raises(HTTPError) as absent:
            urlopen(url)
        assert absent.value.code == 404
        with urlopen(url + '?preview=1') as response:
            assert response.headers.get_content_type() == 'image/png'
            assert response.read() == minimap_preview()
        server.publish({'teams': [{'side': 2, 'players': []}]}, match_id='test-match')
        library.set_settings('battle-report', {'leftColor': '#ff0011', 'rightColor': '#4455aa'})
        with urlopen(url) as response:
            assert response.read() == b'frame'
        assert calls == [('test-match', None, None)]
        server.set_native_minimap_colors(False)
        server.publish({'selected': {'player': 'A'}, 'teams': [
            {'side': 2, 'players': [{'name': 'A'}]}, {'side': 3, 'players': [{'name': 'B'}]}]}, match_id='test-match')
        with urlopen(url) as response:
            assert response.read() == b'frame'
        assert calls[-1] == ('test-match', 2, ('#ff0011', '#4455aa'))
        server.publish({'selected': {'player': 'B'}, 'teams': [
            {'side': 2, 'players': [{'name': 'A'}]}, {'side': 3, 'players': [{'name': 'B'}]}]}, match_id='test-match')
        with urlopen(url) as response:
            assert response.read() == b'frame'
        assert calls[-1] == ('test-match', 3, ('#ff0011', '#4455aa'))
        # The same OBS source stays open when the operator switches HUDs or rejoins.
        library.activate('deadlock-default')
        library.set_settings('deadlock-default', {'leftColor': '#ab0080', 'rightColor': '#00c030'})
        server.publish({'teams': [{'side': 2, 'players': []}]}, match_id='next-match')
        with urlopen(url) as response:
            assert response.read() == b'frame'
        assert calls[-1] == ('next-match', None, ('#ab0080', '#00c030'))
        library.set_settings('deadlock-default', {'leftColor': '#120034', 'rightColor': '#456780'})
        with urlopen(url) as response:
            assert response.read() == b'frame'
        assert calls[-1] == ('next-match', None, ('#120034', '#456780'))
        server.set_native_minimap_colors(True)
        with urlopen(url) as response:
            assert response.read() == b'frame'
        assert calls[-1] == ('next-match', None, None)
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


@pytest.mark.parametrize('fixture', ['reference', 'second'])
def test_team_rails_in_actual_captured_maps_keep_portraits_symbols_and_terrain(fixture):
    from pathlib import Path
    from observer_assist.autocalibration import REFERENCE, locate_minimap

    path = REFERENCE if fixture == 'reference' else Path(__file__).parent / 'fixtures' / 'second-minimap.png'
    full = cv2.imread(str(path))
    rect, _ = locate_minimap(full)
    image = full[rect.top:rect.top + rect.height, rect.left:rect.left + rect.width]
    native = native_minimap(image)
    result = native_minimap(image, ('#00ff00', '#ff00ff'))
    changed = np.any(result != native, axis=2)
    assert 180 < changed.sum() < .025 * changed.size
    colors = result[changed, :3]
    assert np.count_nonzero((colors[:, 1] > 0) & (colors[:, 0] == 0)) > 60  # amber to green
    assert np.count_nonzero((colors[:, 1] == 0) & (colors[:, 0] > 0)) > 60  # blue to magenta
    assert np.array_equal(result[:, :, 3], native[:, :, 3])
    # Base crests, held objective diamonds, center and hero portraits visible in each fixture.
    untouched = [(117, 25), (93, 210), (95, 54), (45, 164), (105, 117), (67, 109)]
    untouched.extend([(30, 130), (44, 114)] if fixture == 'reference' else [(40, 146), (98, 96)])
    for x, y in untouched:
        cx, cy = round(x * rect.width / 215), round(y * rect.height / 230)
        assert not changed[cy-2:cy+3, cx-2:cx+3].any()


def test_team_tint_uses_live_chroma_and_yields_to_unknown_pov_or_map():
    from observer_assist.autocalibration import REFERENCE

    image = cv2.imread(str(REFERENCE))
    palette = ('#00ff00', '#ff00ff')
    # Change one actual upper branch's blue rail to amber while preserving its shape and brightness.
    alternate = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)
    upper = alternate[46:66, 65:105]
    blue = (upper[:, :, 0] >= 104) & (upper[:, :, 0] <= 125)
    upper[:, :, 0][blue] = 22
    changed = cv2.cvtColor(alternate, cv2.COLOR_HSV2BGR)
    colored = native_minimap(changed, palette)[46:66, 65:105, :3]
    assert np.count_nonzero(blue & (colored[:, :, 0] == 0) & (colored[:, :, 1] > 40)) > 5
    # POV-specific third lane colors cannot safely identify team ownership.
    for y, x, color in [(36, 112, (0, 255, 0)), (53, 73, (240, 0, 200))]:
        pov = image.copy()
        cv2.line(pov, (x, y), (x + (14 if x == 73 else 0), y + (0 if x == 73 else 10)), color, 3)
        assert np.array_equal(native_minimap(pov, palette), native_minimap(pov))
    unknown = np.roll(image, 38, axis=1)
    assert np.array_equal(native_minimap(unknown, palette), native_minimap(unknown))


def test_verified_minimap_frame_is_held_only_for_bounded_same_foreground_match(monkeypatch):
    from observer_assist import minimap_graphics as mg
    from observer_assist.capture import WindowSnapshot
    from observer_assist.profile import Rect
    api=Mock()
    game=WindowSnapshot(10,20,Rect(0,0,1280,720),96,True,False,'Deadlock')
    api.foreground_snapshot.return_value=game
    api.occluders.return_value=[]
    capture=SpectatorMinimap(api)
    ticks=[10.]
    monkeypatch.setattr(mg,'monotonic',lambda:ticks[0])
    import mss
    from contextlib import nullcontext
    monkeypatch.setattr(mss,'mss',lambda:nullcontext(object()))
    monkeypatch.setattr(mg,'locate_minimap',lambda region:(Rect(10,10,215,230),None))
    monkeypatch.setattr(capture,'_grab',lambda source,rect: np.zeros((rect.height,rect.width,3),np.uint8))
    monkeypatch.setattr(mg,'_map_edges',lambda pixels: np.ones(pixels.shape[:2],np.uint8))
    live=capture.frame('match-a',2,hold=False)
    assert live
    ticks[0]+=.5
    monkeypatch.setattr(mg,'_map_edges',lambda pixels: np.zeros(pixels.shape[:2],np.uint8))
    assert capture.frame('match-a',None,hold=True)==live
    assert capture.frame('match-a',2,hold=False) is None
    ticks[0]+=8.1
    assert capture.frame('match-a',2,hold=True) is None
    assert capture.frame('match-b',2,hold=True) is None
    api.foreground_snapshot.return_value=WindowSnapshot(11,20,game.rect,96,True,False,'Another window')
    assert capture.frame('match-a',2,hold=True) is None


def test_terminal_minimap_endpoint_warms_live_and_never_serves_after_end_or_new_match(tmp_path):
    from time import time
    from runpy import run_path
    from pathlib import Path
    from urllib.parse import urlsplit
    root=Path(__file__).resolve().parents[1]
    archive=tmp_path/'battle.zip'
    run_path(str(root/'hud-presets/pack.py'))['pack']('battle-report',archive)
    library=HudPackages(tmp_path/'library')
    library.install(archive);library.activate('battle-report')
    class Capture:
        def __init__(self):
            self.last=None;self.calls=[]
        def frame(self,match,perspective=None,colors=None,*,hold=False):
            self.calls.append((match,perspective,hold))
            self.last=match
            return b'confirmed-frame'
        def transition_frame(self,match,perspective=None,colors=None):
            self.calls.append((match,perspective,'held'))
            return (b'confirmed-frame',(0.8,0.7,.18,.29)) if match==self.last else None
    capture=Capture()
    server=PanoramaTelemetryServer(0,library,minimap=capture)
    try:
        url=urlsplit('/hud-minimap-transition')
        snapshot={'teams':[{'side':2,'players':[{'name':'A'}]}],'selected':{'player':'A'}}
        server.publish(snapshot,match_id='match-a')
        now=int(time()*1000)
        state={'stream':'verified','generation':1,'sampledAt':now,'enabled':True,'visible':True,'ended':False}
        server.set_minimap_state(state)
        import json
        assert not json.loads(server._route(url)[0]).get('image')
        assert capture.calls[-1][-1] is False
        server.set_minimap_state({**state,'visible':False,'terminalUntil':now+8000})
        frame=json.loads(server._route(url)[0])
        assert frame['image'].startswith('data:image/png;base64,') and frame['rect']==[.8,.7,.18,.29]
        # Roster may disappear during terminal animation; explicit native
        # status still identifies the same match and bounded cached crop.
        server.publish(None,match_id='match-a')
        assert json.loads(server._route(url)[0])['image']==frame['image']
        server.set_minimap_state({**state,'visible':False,'ended':True})
        assert not json.loads(server._route(url)[0]).get('image')
        server.publish(snapshot,match_id='match-b')
        server.set_minimap_state({**state,'generation':2,'visible':False,'terminalUntil':now+8000})
        assert not json.loads(server._route(url)[0]).get('image')
    finally:
        server.close()
