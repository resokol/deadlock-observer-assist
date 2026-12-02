from types import SimpleNamespace
from unittest.mock import Mock

from PySide6.QtWidgets import QApplication, QWidget

from observer_assist.observer_graphics import ObserverGraphics, PANELS


def test_global_graphics_switch_and_release():
    app = QApplication.instance() or QApplication([])
    owner = QWidget()
    backend = Mock()
    backend.register.return_value = True
    factory = Mock(side_effect=lambda *a, **kw: Mock())
    controller = ObserverGraphics(owner, lambda: SimpleNamespace(url='http://127.0.0.1:53557'),
                                  lambda: 'screen', backend=backend, overlay_factory=factory)
    try:
        controller.enable()
        assert backend.register.call_count == 5
        for route in PANELS:
            previous = controller.overlay
            controller.toggle(route)
            if previous:
                previous.close.assert_called_once()
            assert controller.route == route
            assert factory.call_args.kwargs['route'] == route
            assert factory.call_args.kwargs['preview_when_idle'] is False
            assert factory.call_args.kwargs['exclude_capture'] is False
        controller.handle('refresh')
        controller.overlay.view.reload.assert_called_once()
        previous = controller.overlay
        controller.toggle('/fight-recap/')
        previous.close.assert_called_once()
        assert controller.overlay is None
    finally:
        controller.stop()
        owner.close()
    assert backend.unregister.call_count == 5


def test_occupied_refresh_uses_fallback_without_disabling_panels():
    app = QApplication.instance() or QApplication([])
    owner = QWidget()
    backend = Mock()
    # Alt+R is commonly reserved by a GPU overlay; Alt+Shift+R is available.
    backend.register.side_effect = lambda ident, mods, key: (mods & 0xF, key) != (1, ord('R'))
    controller = ObserverGraphics(owner, lambda: None, lambda: '', backend=backend)
    try:
        bindings = controller.enable()
        assert bindings == {**{route: key for route, (key, title) in PANELS.items()},
                            'refresh': 'Alt+Shift+R'}
        assert set(controller.hotkeys.actions.values()) == {*PANELS, 'refresh'}
    finally:
        controller.stop()
        owner.close()


def test_unavailable_panel_leaves_other_global_keys_registered():
    app = QApplication.instance() or QApplication([])
    owner = QWidget()
    backend = Mock()
    backend.register.side_effect = lambda ident, mods, key: key != ord('1')
    controller = ObserverGraphics(owner, lambda: None, lambda: '', backend=backend)
    try:
        bindings = controller.enable()
        assert '/stats/' not in bindings
        assert bindings['/hero-stats/'] == 'Alt+2'
        assert bindings['refresh'] == 'Alt+R'
        assert len(controller.hotkeys.actions) == 4
    finally:
        controller.stop()
        owner.close()


def test_refresh_has_second_fallback_when_both_alt_variants_are_reserved():
    app = QApplication.instance() or QApplication([])
    owner = QWidget()
    backend = Mock()
    backend.register.side_effect = lambda ident, mods, key: key != ord('R') or (mods & 0xF) == 3
    controller = ObserverGraphics(owner, lambda: None, lambda: '', backend=backend)
    try:
        assert controller.enable()['refresh'] == 'Ctrl+Alt+R'
    finally:
        controller.stop()
        owner.close()
