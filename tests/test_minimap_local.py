import os
from types import SimpleNamespace
from unittest.mock import Mock

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

from PySide6.QtCore import QRect
from PySide6.QtWidgets import QApplication

from observer_assist.capture import WindowSnapshot
from observer_assist.panorama_health import MinimapMarker
from observer_assist.profile import Rect


def test_local_overlay_requires_capture_exclusion_and_focused_deadlock(monkeypatch):
    from observer_assist import minimap_local

    app = QApplication.instance() or QApplication([])
    game = WindowSnapshot(10, 42, Rect(300, 200, 1200, 900), 144, True, False, 'Deadlock')
    screen = SimpleNamespace(geometry=lambda: QRect(0, 0, 1280, 720), devicePixelRatio=lambda: 1.5)
    monkeypatch.setattr(minimap_local, 'screen_for_monitor', lambda *args: screen)
    api = SimpleNamespace(foreground_snapshot=Mock(return_value=game),
                          monitor=Mock(return_value=(Rect(0, 0, 1920, 1080), 'monitor')),
                          overlay_is_excluded=Mock(return_value=False),
                          exclude_overlay=Mock(return_value=False))
    overlay = minimap_local.LocalMinimapOverlay(api=api)
    markers = (MinimapMarker('7', 1, 9000, 8000, 175, 200),)
    try:
        assert not overlay.display(markers, 'overlay')
        assert not overlay.isVisible()

        def confirm_exclusion(hwnd):
            assert not overlay.isVisible()
            api.overlay_is_excluded.return_value = True
            return True

        api.exclude_overlay.side_effect = confirm_exclusion
        assert overlay.display(markers, 'replace')
        app.processEvents()
        assert overlay.isVisible()
        assert overlay.geometry() == QRect(200, 133, 800, 600)

        api.overlay_is_excluded.return_value = False
        api.exclude_overlay.side_effect = None
        assert not overlay.display(markers, 'overlay')
        assert not overlay.isVisible()

        api.exclude_overlay.side_effect = confirm_exclusion
        assert overlay.display(markers, 'replace')
        assert overlay.isVisible()
        api.foreground_snapshot.return_value = None
        assert overlay.display(markers, 'replace')
        assert not overlay.isVisible()
    finally:
        overlay.close()
