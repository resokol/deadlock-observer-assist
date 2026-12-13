"""Keep every documented source, symbol, regression suite and shortcut reachable."""
from pathlib import Path
import re


def test_atlas_references_and_panels():
    root = Path(__file__).resolve().parents[1]
    atlas = (root / 'docs/function-atlas.md').read_text(encoding='utf-8')
    entries = re.findall(r'`([^ `]+?\.(?:py|m?js|css))(?:#(\w+))?`', atlas)
    assert len(entries) >= 30
    for path, symbol in entries:
        source = (root / path).read_text(encoding='utf-8')
        if symbol:
            assert re.search(rf'\b{symbol}\b', source), (path, symbol)
    from observer_assist.observer_graphics import PANELS
    for route, (shortcut, _) in PANELS.items():
        assert f'{shortcut} {route}' in atlas
