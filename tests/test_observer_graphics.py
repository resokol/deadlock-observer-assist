from unittest.mock import Mock

from PySide6.QtWidgets import QApplication, QWidget

from observer_assist.observer_graphics import ObserverGraphics, PANELS


def test_global_graphics_switch_and_release():
    app = QApplication.instance() or QApplication([])
    owner = QWidget()
    backend = Mock()
    backend.register.return_value = True
    factory = Mock(side_effect=lambda *a, **kw: Mock())
    server = Mock(url='http://127.0.0.1:53557')
    controller = ObserverGraphics(owner, lambda: server,
                                  lambda: 'screen', backend=backend, overlay_factory=factory)
    try:
        controller.enable()
        assert backend.register.call_count == len(PANELS) + 1
        for route in PANELS:
            if route == '/purchases/':
                continue
            previous = controller.overlay
            controller.toggle(route)
            if previous:
                assert controller.overlay is previous
                previous.close.assert_not_called()
            assert controller.route == route
            assert factory.call_args.kwargs['route'] == '/hud/graphics/'
            assert factory.call_args.kwargs['preview_when_idle'] is False
            assert factory.call_args.kwargs['exclude_capture'] is False
            server.set_observer_graphic.assert_called_with(route, 'summary')
        factory.assert_called_once()
        controller.handle('refresh')
        controller.overlay.view.reload.assert_called_once()
        previous = controller.overlay
        route = controller.route
        controller.toggle(route)
        previous.close.assert_not_called()
        assert controller.overlay is None
        server.set_observer_graphic.assert_called_with(None)
        controller.toggle(route)
        assert controller.overlay is previous
        factory.assert_called_once()
    finally:
        controller.stop()
        owner.close()
    assert backend.unregister.call_count == len(PANELS) + 1
    previous.close.assert_called_once()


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
        assert len(controller.hotkeys.actions) == len(PANELS)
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


def test_purchase_history_has_its_own_global_shortcut():
    assert PANELS['/purchases/'][0] == 'Alt+5'


def test_tournament_statistics_default_is_enabled_without_eager_server(tmp_path):
    from PySide6.QtCore import QSettings
    from observer_assist.live_stats_panel import LiveStatsPanel

    app = QApplication.instance() or QApplication([])
    settings = QSettings(str(tmp_path / 'settings.ini'), QSettings.Format.IniFormat)
    start_server = Mock()
    panel = LiveStatsPanel(settings, start_server)
    try:
        assert panel.hero_history.isChecked()
        start_server.assert_not_called()
        panel.hero_history.click()
        start_server.return_value.set_hero_history_enabled.assert_called_once_with(False)
    finally:
        panel.stop()
        panel.close()



def test_fullscreen_overview_has_its_own_global_shortcut():
    assert PANELS['/overview/'][0] == 'Alt+6'


def test_configurable_hotkey_persists_and_reregisters_without_disabling_others(tmp_path):
    from PySide6.QtCore import QSettings
    app = QApplication.instance() or QApplication([])
    owner = QWidget()
    settings = QSettings(str(tmp_path / 'settings.ini'), QSettings.Format.IniFormat)
    backend = Mock()
    backend.register.return_value = True
    controller = ObserverGraphics(owner, lambda: None, lambda: '', backend=backend, settings=settings)
    try:
        controller.enable()
        controller.set_binding('/overview/', 'Ctrl+6')
        assert controller.bindings['/overview/'] == 'Ctrl+6'
        assert controller.bindings['/stats/'] == 'Alt+1'
        assert controller.bindings['refresh'] == 'Alt+R'
        reopened = ObserverGraphics(owner, lambda: None, lambda: '', backend=backend, settings=settings)
        assert reopened.configured_bindings['/overview/'] == 'Ctrl+6'
        controller.reset_bindings()
        assert controller.bindings['/overview/'] == 'Alt+6'
        assert not settings.contains('observerGraphicsBindings/overview')
    finally:
        controller.stop()
        owner.close()


def test_configurable_hotkey_rejects_invalid_duplicate_and_occupied_without_losing_previous(tmp_path):
    import pytest
    from PySide6.QtCore import QSettings
    app = QApplication.instance() or QApplication([])
    owner = QWidget()
    settings = QSettings(str(tmp_path / 'settings.ini'), QSettings.Format.IniFormat)
    backend = Mock()
    backend.register.side_effect = lambda ident, mods, key: key != ord('X')
    controller = ObserverGraphics(owner, lambda: None, lambda: '', backend=backend, settings=settings)
    try:
        previous = dict(controller.enable())
        for key in ('1', 'ALT+1', 'Ctrl+X'):
            with pytest.raises(ValueError):
                controller.set_binding('/overview/', key)
            assert controller.bindings == previous
            assert controller.configured_bindings['/overview/'] == 'Alt+6'
            assert not settings.contains('observerGraphicsBindings/overview')
    finally:
        controller.stop()
        owner.close()


def test_refresh_fallback_cannot_steal_an_explicitly_configured_shortcut(tmp_path):
    from PySide6.QtCore import QSettings
    app = QApplication.instance() or QApplication([])
    owner = QWidget()
    settings = QSettings(str(tmp_path / 'settings.ini'), QSettings.Format.IniFormat)
    backend = Mock()
    backend.register.side_effect = lambda ident, mods, key: (mods & 0xf, key) != (1, ord('R'))
    controller = ObserverGraphics(owner, lambda: None, lambda: '', backend=backend, settings=settings)
    try:
        controller.set_binding('/overview/', 'Alt+Shift+R')
        bindings = controller.enable()
        assert bindings['/overview/'] == 'Alt+Shift+R'
        assert bindings['refresh'] == 'Ctrl+Alt+R'
    finally:
        controller.stop()
        owner.close()


def test_capture_dialog_accepts_a_single_valid_pressed_combination():
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QDialog
    from observer_assist.live_stats_panel import HotkeyCaptureDialog
    app = QApplication.instance() or QApplication([])
    dialog = HotkeyCaptureDialog('Обзор команд')
    try:
        dialog.show()
        QTest.keyClick(dialog, Qt.Key.Key_6)
        assert dialog.isVisible()
        assert dialog.sequence is None
        QTest.keyClick(dialog, Qt.Key.Key_6, Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier)
        assert dialog.result() == QDialog.DialogCode.Accepted
        assert dialog.sequence == 'Ctrl+Shift+6'
    finally:
        dialog.close()


def test_ingame_key_capture_is_separate_from_windows_shortcuts(tmp_path):
    from PySide6.QtCore import QSettings, QTimer, Qt
    from PySide6.QtTest import QTest
    from observer_assist.live_stats_panel import LiveStatsPanel
    from observer_assist.observer_graphics import DEFAULT_BINDINGS
    app = QApplication.instance() or QApplication([])
    settings = QSettings(str(tmp_path / 'settings.ini'), QSettings.Format.IniFormat)
    settings.setValue('observerGraphicsEnabled', False)
    panel = LiveStatsPanel(settings, Mock())
    try:
        assert panel.ingame_hud.text().endswith('Num 0')
        def choose():
            dialog = app.activeModalWidget()
            for mods in (Qt.KeyboardModifier.NoModifier,
                         Qt.KeyboardModifier.KeypadModifier | Qt.KeyboardModifier.ControlModifier):
                QTest.keyClick(dialog, Qt.Key.Key_4, mods)
            QTest.keyClick(dialog, Qt.Key.Key_8, Qt.KeyboardModifier.KeypadModifier)
        QTimer.singleShot(0, choose)
        panel.ingame_hud.click()
        assert panel.ingame_hud.text().endswith('Num 8')
        assert settings.value('observerGraphicsBindings/ingameHud') == 'Num 8'
        assert panel.graphics.configured_bindings == DEFAULT_BINDINGS
        settings.setValue('observerGraphicsBindings/ingameHud', 'key_0')
        assert panel.graphics.ingame_hud_key == 'Num 0'
        panel._reset_hotkeys()
        assert not settings.contains('observerGraphicsBindings/ingameHud')
    finally:
        panel.stop()
        panel.close()


def test_live_stats_quick_bind_persists_the_pressed_combination(tmp_path):
    from PySide6.QtCore import QSettings, QTimer, Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QToolButton
    from observer_assist.live_stats_panel import LiveStatsPanel
    app = QApplication.instance() or QApplication([])
    settings = QSettings(str(tmp_path / 'settings.ini'), QSettings.Format.IniFormat)
    panel = LiveStatsPanel(settings, Mock())
    try:
        button = next(control for control in panel.findChildren(QToolButton)
                      if control.accessibleName() == 'Назначить горячую клавишу: Обзор команд')
        QTimer.singleShot(0, lambda: QTest.keyClick(app.activeModalWidget(), Qt.Key.Key_7, Qt.KeyboardModifier.ControlModifier))
        button.click()
        assert settings.value('observerGraphicsBindings/overview') == 'Ctrl+7'
        assert panel.graphics_buttons['/overview/'][0].text().endswith('Ctrl+7')
    finally:
        panel.stop()
        panel.close()



def test_purchase_shortcut_toggles_existing_hud_dock_without_switching_desktop_graphic():
    app = QApplication.instance() or QApplication([])
    owner = QWidget()
    server = Mock(url='http://127.0.0.1:53557')
    factory = Mock(side_effect=lambda *a, **kw: Mock())
    controller = ObserverGraphics(owner, lambda: server, lambda: '', overlay_factory=factory)
    try:
        controller.handle('/purchases/')
        assert controller.overlay is None
        factory.assert_not_called()
        server.toggle_purchase_history.assert_called_once_with()
        controller.toggle('/player-card/')
        current = controller.overlay
        controller.toggle('/purchases/')
        assert controller.overlay is current
        assert controller.route == '/player-card/'
        current.close.assert_not_called()
        factory.assert_called_once()
        assert server.toggle_purchase_history.call_count == 2
    finally:
        controller.stop()
        owner.close()


def test_live_preview_urls_are_available_without_toggling_observer_graphics(tmp_path, monkeypatch):
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QApplication
    from observer_assist.live_stats_panel import LiveStatsPanel

    app = QApplication.instance() or QApplication([])
    settings = QSettings(str(tmp_path / 'settings.ini'), QSettings.Format.IniFormat)
    start_server = Mock()
    start_server.return_value.url = 'http://127.0.0.1:53557'
    panel = LiveStatsPanel(settings, start_server)
    try:
        for route in PANELS:
            assert route in panel.preview_buttons
            panel._copy_live_preview(route)
            assert QApplication.clipboard().text() == 'http://127.0.0.1:53557' + route
        assert panel.graphics.route is None
        assert panel.graphics.overlay is None
        panel._export = Mock()
        panel._export.graphic_url.return_value = 'http://192.168.0.2:53558/stats/?token=example'
        panel._copy_live_preview('/stats/')
        assert QApplication.clipboard().text() == panel._export.graphic_url.return_value
    finally:
        panel.stop()
        panel.close()


def test_gold_analytics_binding_preserves_legacy_alt7_and_mode(tmp_path):
    from PySide6.QtCore import QSettings
    from observer_assist.live_stats_panel import LiveStatsPanel
    app = QApplication.instance() or QApplication([])
    settings = QSettings(str(tmp_path / 'gold.ini'), QSettings.Format.IniFormat)
    settings.setValue('observerGraphicsBindings/overview', 'Alt+7')
    server = Mock(url='http://127.0.0.1:53557')
    panel = LiveStatsPanel(settings, lambda: server)
    try:
        assert PANELS['/tournament-analytics/'][0] == 'Alt+7'
        assert panel.graphics.configured_bindings['/overview/'] == 'Alt+7'
        assert panel.graphics.configured_bindings['/tournament-analytics/'] != 'Alt+7'
        assert panel.analytics_mode.currentData() == 'summary'
        panel.analytics_mode.setCurrentIndex(panel.analytics_mode.findData('carousel'))
        assert settings.value('tournamentAnalyticsMode') == 'carousel'
        assert panel._live_preview_url('/tournament-analytics/').endswith('?mode=carousel')
    finally:
        panel.stop()
        panel.close()


def test_carousel_duration_is_persistent_and_updates_existing_server(tmp_path):
    from PySide6.QtCore import QSettings
    from observer_assist.live_stats_panel import LiveStatsPanel
    app = QApplication.instance() or QApplication([])
    settings = QSettings(str(tmp_path / 'carousel.ini'), QSettings.Format.IniFormat)
    bridge = Mock()
    factory = Mock(return_value=bridge)
    first = LiveStatsPanel(settings, factory)
    try:
        assert first.analytics_seconds.value() == 6
        factory.assert_not_called()
        assert not first.analytics_seconds.isEnabled()
        first.analytics_mode.setCurrentIndex(first.analytics_mode.findData('carousel'))
        assert first.analytics_seconds.isEnabled()
        first.analytics_seconds.setValue(12)
        assert settings.value('tournamentCarouselSeconds', type=int) == 12
        bridge.set_tournament_analytics_interval.assert_called_once_with(12)
    finally:
        first.stop()
        first.close()
    second = LiveStatsPanel(settings, factory)
    try:
        assert second.analytics_seconds.value() == 12
    finally:
        second.stop()
        second.close()


def test_enabled_graphics_prepares_existing_bridge_only_once():
    app = QApplication.instance() or QApplication([])
    owner = QWidget()
    owner._telemetry = Mock(url='http://127.0.0.1:53557')
    backend = Mock()
    backend.register.return_value = True
    factory = Mock(return_value=Mock())
    controller = ObserverGraphics(owner, lambda: owner._telemetry, lambda: '',
                                  backend=backend, overlay_factory=factory)
    try:
        controller.enable()
        factory.assert_called_once()
        assert controller.route is None and controller.overlay is None
        controller.prepare(owner._telemetry)
        controller.toggle('/stats/')
        factory.assert_called_once()
        controller.hide()
        factory.return_value.close.assert_not_called()
    finally:
        controller.stop()
        owner.close()
    factory.return_value.close.assert_called_once()


def test_fade_duration_persists_and_updates_live_graphics(tmp_path):
    from PySide6.QtCore import QSettings
    from observer_assist.live_stats_panel import LiveStatsPanel
    from observer_assist.observer_fade import observer_fade_ms
    app = QApplication.instance() or QApplication([])
    settings = QSettings(str(tmp_path / 'fade.ini'), QSettings.Format.IniFormat)
    bridge = Mock()
    factory = Mock(return_value=bridge)
    panel = LiveStatsPanel(settings, factory)
    try:
        assert panel.fade_enabled.isChecked()
        assert panel.fade_ms.value() == 200
        factory.assert_not_called()
        panel.fade_ms.setValue(400)
        bridge.set_observer_fade_ms.assert_called_with(400)
        panel.fade_enabled.setChecked(False)
        bridge.set_observer_fade_ms.assert_called_with(0)
        assert observer_fade_ms(settings) == 0
        assert not panel.fade_ms.isEnabled()
    finally:
        panel.stop()
        panel.close()
    second = LiveStatsPanel(settings, factory)
    try:
        assert not second.fade_enabled.isChecked()
        assert second.fade_ms.value() == 400
        second.fade_enabled.setChecked(True)
        bridge.set_observer_fade_ms.assert_called_with(400)
        second.fade_ms.setValue(0)
        assert observer_fade_ms(settings) == 0
        bridge.set_observer_fade_ms.assert_called_with(0)
    finally:
        second.stop()
        second.close()


def test_hud_stats_lan_starts_automatically_without_operator_token(tmp_path, monkeypatch):
    from PySide6.QtCore import QSettings
    from ipaddress import IPv4Interface
    from observer_assist.live_stats_panel import LiveStatsPanel
    app = QApplication.instance() or QApplication([])
    settings=QSettings(str(tmp_path/'settings.ini'),QSettings.Format.IniFormat)
    settings.setValue('statsExportToken','legacy-private-key')
    settings.setValue('observerGraphicsEnabled',False)
    monkeypatch.setattr('observer_assist.live_stats_panel.lan_interfaces',lambda:[('Loopback',IPv4Interface('127.0.0.1/8'))])
    export=Mock()
    factory=Mock(return_value=export)
    monkeypatch.setattr('observer_assist.live_stats_panel.StatsLanServer',factory)
    panel=LiveStatsPanel(settings,Mock())
    try:
        panel.start_automatic_lan()
        assert panel.share.isChecked() and factory.call_args.args[1]=='legacy-private-key'
        assert factory.call_args.kwargs['read_only_local'] is True
        assert not hasattr(panel,'stats_token')
        assert settings.value('statsExportToken')=='legacy-private-key'
    finally:panel.stop();panel.close()
