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
