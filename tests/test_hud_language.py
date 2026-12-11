import os
from pathlib import Path
from urllib.request import urlopen

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication, QComboBox

from observer_assist.hud_manager import HudManager
from observer_assist.hud_packages import HudPackages
from observer_assist.panorama_hud_mode import PanoramaTelemetryServer


def test_manager_language_switch_and_restart(tmp_path):
    app = QApplication.instance() or QApplication([])
    settings = QSettings(str(tmp_path/'manager.ini'), QSettings.Format.IniFormat)
    huds = tmp_path/'HUDs'
    manager = HudManager(settings, hud_directory=huds)
    try:
        picker = manager.findChild(QComboBox, 'languageSelector')
        assert picker.currentData() == 'ru'
        assert manager.help_button.text() == 'Помощь'
        picker.setCurrentIndex(picker.findData('en'))
        app.processEvents()
        assert manager.help_button.text() == 'Help'
        assert manager.launch_button.text() == 'Launch Deadlock'
        assert manager._sections.button(manager._tournaments_section).text() == 'Tournaments'
        assert manager.hud_library.monitor_button.text() == 'HUD monitor'
        manager._open_help()
        assert 'Steam' in manager._help_dialog.instructions.toPlainText()
        assert 'Первый запуск' not in manager._help_dialog.instructions.toPlainText()
    finally:
        manager.close()
    reopened = HudManager(settings, hud_directory=huds)
    try:
        picker = reopened.findChild(QComboBox, 'languageSelector')
        assert picker.currentData() == 'en'
        picker.setCurrentIndex(picker.findData('ru'))
        app.processEvents()
        assert reopened.launch_button.text() == 'Запустить Deadlock'
    finally:
        reopened.close()


def test_browser_locale_keeps_raw_player_names_and_switches_stock_panels(tmp_path):
    server = PanoramaTelemetryServer(port=0, packages=HudPackages(tmp_path/'library'), game_icons=tmp_path)
    try:
        def get(path):
            with urlopen(server.url+path, timeout=2) as response:
                return response.read().decode()
        assert 'lang="ru"' in get('/stats/')
        server.set_language('en')
        assert 'lang="en"' in get('/stats/')
        assert 'lang="en"' in get('/hero-stats/')
        assert 'lang="en"' in get('/player-card/')
        assert 'lang="en"' in get('/fight-recap/')
        assert 'lang="en"' in get('/hud/packages/deadlock-default/')
        server.telemetry = {'selected': {'player': 'Турниры'}, 'teams': []}
        import json
        assert json.loads(get('/doa-telemetry'))['selected']['player'] == 'Турниры'
        server.set_language('ru')
        assert 'lang="ru"' in get('/stats/')
    finally:
        server.close()
