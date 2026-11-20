from dataclasses import replace

import cv2
import numpy as np

from observer_assist.hero_icons import HeroIcons
from observer_assist.panorama import HudFrame, Marker, Portrait, PanoramaSession
from observer_assist.profile import Profile
from observer_assist.state import ControlState


def test_minimap_icons_supply_a_shortcut_for_an_unvisited_fight(tmp_path):
    rng = np.random.default_rng(21)
    icons = {f'Hero {slot}': np.dstack((rng.integers(20, 235, (30, 30, 3), dtype=np.uint8),
                                       np.full((30, 30), 255, np.uint8))) for slot in (5, 12)}
    matcher = HeroIcons(icons)
    roster = tuple(Portrait(n, f'Player {n}', f'Hero {n}', '', '', '', '', (.1+n*.06, .05), False)
                   for n in range(1, 13))
    markers = (Marker(2, 1, .68, .4, None), Marker(3, 2, .81, .4, None))
    frame = HudFrame('sample', 'match', 10., (.8, .5, .2, .5), markers, roster)
    image = np.full((500, 500, 3), 30, np.uint8)
    for marker, slot in zip(markers, (5, 12)):
        x, y = round(marker.x*500)+3, round(marker.y*500)+3
        image[y:y+30, x:x+30] = icons[f'Hero {slot}'][:, :, :3]

    assert tuple(p.portrait for p in matcher.read(frame, lambda: image).players) == (None, None)
    assert tuple(p.portrait for p in matcher.read(replace(frame, time=10.25), lambda: image).players) == (5, 12)

    session = PanoramaSession(ControlState(), Profile(), tmp_path/'console.log', '1234567890-=')
    for t in (10.5, 10.75, 11., 11.25, 11.5):
        close = replace(markers[0], x=.755), markers[1]
        identified = matcher.read(replace(frame, time=t, players=close), lambda: None)
        events = session.engine.update(session._track(identified), t, session.profile, limit=None)
        visible = session._display_events(events, identified)
        session.frame = identified
    assert len(visible) == 1
    assert visible[0].x > .75 and visible[0].shortcut in ('5', '=')

    new_match = replace(frame, session='next')
    assert all(p.portrait is None for p in matcher.read(new_match, lambda: None).players)
