import os
from pathlib import Path

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import pytest


def test_exact_and_parameterized_translation_preserves_user_values():
    from observer_assist.i18n import tr
    assert tr('Настройки', 'en') == 'Settings'
    assert tr('Матч {match_id}', 'en', match_id='123') == 'Match 123'
    assert tr('Ошибка запуска: {error}', 'en', error='Ник игрока / C:/Папка') == 'Launch error: Ник игрока / C:/Папка'
    assert tr('Nickname Матч', 'en') == 'Nickname Матч'
    assert tr('Настройки', 'ru') == 'Настройки'


def test_dynamic_manager_messages_preserve_paths_and_match_ids():
    from observer_assist.i18n import source_text, tr

    messages = {
        'Закройте Deadlock и запустите скачанный установщик:\nC:\\Настройки.exe':
            'Close Deadlock and run the downloaded installer:\nC:\\Настройки.exe',
        'Закройте Deadlock и запустите скачанный установщик:\n\n':
            'Close Deadlock and run the downloaded installer:\n\n',
        'Пропущены повреждённые HUD: Матч.zip': 'Skipped damaged HUD packages: Матч.zip',
        'Матч 781 · ожидаем позиции 12 игроков.': 'Match 781 · waiting for 12 player positions.',
        'Позиция 5: оригинал должен быть входом устройства захвата.':
            'Position 5: the original must be a capture device input.',
        'Удалить профиль «Матч»?': 'Delete the “Матч” profile?',
    }
    for russian, english in messages.items():
        assert tr(russian, 'en') == english
        assert source_text(english) == russian


def test_runtime_switch_preserves_user_fields_and_combo_data(tmp_path):
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QApplication, QComboBox, QLabel, QLineEdit, QPushButton, QVBoxLayout, QWidget
    from observer_assist.i18n_qt import LanguageController
    app = QApplication.instance() or QApplication([])
    window = QWidget()
    layout = QVBoxLayout(window)
    label = QLabel('Настройки')
    button = QPushButton('Подключить')
    entry = QLineEdit('Матч C:/Настройки/Игрок.csv')
    choice = QComboBox()
    choice.addItem('Показать', 'show')
    choice.addItem('Скрыть', 'hide')
    choice.setCurrentIndex(1)
    for widget in (label, button, entry, choice):
        layout.addWidget(widget)
    settings = QSettings(str(tmp_path / 'prefs.ini'), QSettings.Format.IniFormat)
    language = LanguageController(window, settings)
    language.set_language('en')
    assert label.text() == 'Settings' and button.text() == 'Connect'
    assert entry.text() == 'Матч C:/Настройки/Игрок.csv'
    assert choice.currentText() == 'Hide' and choice.currentData() == 'hide'
    language.set_language('ru')
    assert label.text() == 'Настройки' and choice.currentText() == 'Скрыть'
    assert choice.currentIndex() == 1
    assert settings.value('language') == 'ru'
    window.close()


def test_dynamic_statuses_and_new_dialogs_translate_without_touching_table_data(tmp_path):
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QApplication, QDialog, QLabel, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget
    from observer_assist.i18n_qt import LanguageController
    app = QApplication.instance() or QApplication([])
    window = QWidget()
    layout = QVBoxLayout(window)
    status = QLabel('Матч 123')
    table = QTableWidget(1, 1)
    table.setHorizontalHeaderLabels(['Игрок'])
    table.setItem(0, 0, QTableWidgetItem('Матч'))
    layout.addWidget(status)
    layout.addWidget(table)
    language = LanguageController(window, QSettings(str(tmp_path / 'p.ini'), QSettings.Format.IniFormat))
    language.set_language('en')
    assert status.text() == 'Match 123'
    assert table.horizontalHeaderItem(0).text() == 'Player'
    assert table.item(0, 0).text() == 'Матч'
    status.setText('Матч 456')
    language.retranslate()
    assert status.text() == 'Match 456'
    dialog = QDialog(window)
    dialog.setWindowTitle('Настройки')
    dialog.show()
    app.processEvents()
    language.retranslate()
    assert dialog.windowTitle() == 'Settings'
    language.set_language('ru')
    assert status.text() == 'Матч 456'
    dialog.close()
    window.close()


def test_user_named_choices_can_be_excluded_from_translation(tmp_path):
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QApplication, QComboBox, QVBoxLayout, QWidget
    from observer_assist.i18n_qt import LanguageController
    app = QApplication.instance() or QApplication([])
    window = QWidget()
    combo = QComboBox()
    combo.setProperty('i18nUserData', True)
    combo.addItem('Настройки', 'profile-id')
    QVBoxLayout(window).addWidget(combo)
    language = LanguageController(window, QSettings(str(tmp_path / 'p.ini'), QSettings.Format.IniFormat))
    language.set_language('en')
    assert combo.currentText() == 'Настройки'
    window.close()


def test_message_box_caption_and_details_translate_before_display(tmp_path):
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QApplication, QMessageBox, QWidget
    from observer_assist.i18n_qt import LanguageController

    app = QApplication.instance() or QApplication([])
    window = QWidget()
    language = LanguageController(window, QSettings(str(tmp_path / 'p.ini'), QSettings.Format.IniFormat))
    window.show()
    language.set_language('en')
    dialog = QMessageBox(window)
    dialog.setWindowTitle('Удалить HUD')
    dialog.setText('Удалить «Настройки» из библиотеки менеджера?')
    dialog.setInformativeText('Настройки HUD сохранены.')
    dialog.show()
    assert dialog.windowTitle() == 'Delete HUD'
    assert dialog.text() == 'Delete “Настройки” from the manager library?'
    assert dialog.informativeText() == 'HUD settings saved.'
    language.set_language('ru')
    assert dialog.text() == 'Удалить «Настройки» из библиотеки менеджера?'
    dialog.close()
    window.close()
    assert not language.timer.isActive()


def test_hud_language_switch_keeps_theme_selection_and_layer_values(tmp_path, monkeypatch):
    from ipaddress import IPv4Interface

    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QApplication, QComboBox
    from observer_assist import live_stats_panel
    from observer_assist.hud_manager import HudManager

    app = QApplication.instance() or QApplication([])
    settings = QSettings(str(tmp_path / 'p.ini'), QSettings.Format.IniFormat)
    settings.setValue('windowTheme', 'light')
    monkeypatch.setattr(live_stats_panel, 'lan_interfaces', lambda: [('Настройки', IPv4Interface('192.168.0.1/24'))])
    manager = HudManager(settings, tmp_path / 'huds')
    try:
        manager.hud_library.selector.setItemText(0, 'Настройки')
        manager.series_best_of.setCurrentIndex(4)
        manager.source_tv.url.setText('https://example.com/Матч')
        manager.current_match_id.setText('ID матча 64001234')
        selector = manager.findChild(QComboBox, 'languageSelector')
        assert selector is not None
        selector.setCurrentIndex(selector.findData('en'))
        assert manager.launch_button.text() == 'Launch Deadlock'
        assert manager.current_match_id.text() == 'Match ID 64001234'
        assert manager.hud_library.selector.currentText() == 'Настройки'
        assert manager.live_stats.network.currentText() == 'Настройки · 192.168.0.1'
        assert manager.hud_library.selector.accessibleName() == 'Active HUD'
        assert manager.series_best_of.currentData() == 5
        assert manager.source_tv.url.text() == 'https://example.com/Матч'
        assert manager.light_theme.isChecked()
        assert settings.value('language') == 'en'
    finally:
        manager.close()
    reopened = HudManager(settings, tmp_path / 'huds')
    try:
        assert reopened.launch_button.text() == 'Launch Deadlock'
        assert reopened.light_theme.isChecked()
        reopened.language.set_language('ru')
        assert reopened.launch_button.text() == 'Запустить Deadlock'
    finally:
        reopened.close()


def test_pov_language_patch_keeps_title_listeners_and_adds_selector(tmp_path):
    from release.windows.pov_language import patch_language_selector
    from release.windows.stage_companion import replace_once

    desk = tmp_path / 'pop_roster_desk.py'
    desk.write_text('''class RosterDesk:
    def __init__(self, settings):
        layout.addLayout(title_bar)
        self._camera_source_changed()

    @staticmethod
    def _desk_panel(title):
        pass
''', encoding='utf-8')
    patch_language_selector(desk, replace_once)
    text = desk.read_text(encoding='utf-8')
    assert 'LanguageController(self, self.settings)' in text
    assert 'title_bar.addWidget(self.language.selector)' in text
    assert text.index('self._camera_source_changed()') < text.index('LanguageController(self, self.settings)')


@pytest.mark.parametrize('product', ['dpm', 'dsm'])
def test_companion_stages_copy_the_same_language_modules(tmp_path, product):
    from observer_assist.release_security import encode
    from release.windows.stage_companion import POV_285_SHA, ROOT, stage

    archive = ROOT / '.git' / 'lfs' / 'objects' / POV_285_SHA[:2] / POV_285_SHA[2:4] / POV_285_SHA
    if product == 'dpm' and not archive.is_file():
        pytest.skip('Pinned offline POV Manager ZIP is unavailable')
    destination = tmp_path / product
    stage(product, destination, encode(bytes(32)), 'https://example.test/channel.json',
          encode(bytes([1]) * 32), 'https://activate.example.test', archive, without_activation=True)
    for name in ('i18n.py', 'i18n_qt.py'):
        relative = Path('observer_assist') / name
        assert (destination / relative).read_bytes() == (ROOT / relative).read_bytes()
    if product == 'dpm':
        desk = destination / 'observer_assist' / 'pop_roster_desk.py'
        assert 'LanguageController(self, self.settings)' in desk.read_text(encoding='utf-8')
