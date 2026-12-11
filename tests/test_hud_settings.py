import json
import os
from zipfile import ZipFile

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import pytest
from PySide6.QtCore import QEvent, QSettings
from PySide6.QtWidgets import QApplication, QCheckBox, QDialog, QGroupBox, QLineEdit, QSpinBox

from observer_assist.hud_library import HudLibrary, HudSettingsDialog
from observer_assist.hud_packages import HudPackages


@pytest.fixture
def app():
    return QApplication.instance() or QApplication([])


def settings_package(tmp_path):
    source = tmp_path / 'controls.zip'
    with ZipFile(source, 'w') as archive:
        archive.writestr('hud.json', json.dumps({
            'id': 'settings-test', 'name': 'Настройки', 'author': 'Test', 'game': 'deadlock', 'version': '1',
        }))
        archive.writestr('index.html', '<html></html>')
        archive.writestr('panel.json', json.dumps({'fields': [
            {'key': 'legacy', 'label': 'Заголовок', 'type': 'text', 'default': 'Матч'},
            {'key': 'roster', 'label': 'Составы', 'type': 'toggle', 'default': True, 'group': 'Команды'},
            {'key': 'rosterNameScale', 'label': 'Масштаб ников', 'type': 'number',
             'default': 100, 'min': 50, 'max': 150, 'group': 'Команды'},
            {'key': 'rift', 'label': 'Разлом', 'type': 'toggle', 'default': True, 'group': 'Цели карты'},
        ]}))
    packages = HudPackages(tmp_path / 'installed')
    return packages, packages.install(source)


def test_grouped_settings_keep_legacy_fields_and_bound_numeric_editor(app, tmp_path):
    packages, package = settings_package(tmp_path)
    dialog = HudSettingsDialog(package, packages.settings(package.id), None)
    try:
        assert {'Команды', 'Цели карты'} <= {group.title() for group in dialog.findChildren(QGroupBox)}
        assert dialog._editors['legacy'].text() == 'Матч'
        editor = dialog.findChild(QSpinBox)
        assert (editor.minimum(), editor.maximum(), editor.value()) == (50, 150, 100)
        assert editor.accessibleName() == 'Масштаб ников'
        editor.setValue(300)
        dialog._editors['roster'].setChecked(False)
        assert dialog.values() == {'legacy': 'Матч', 'roster': False, 'rosterNameScale': 150, 'rift': True}
        assert type(dialog.values()['rosterNameScale']) is int
    finally:
        dialog.close()
        dialog.deleteLater()
        app.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_numeric_settings_round_trip_through_library_and_qsettings(app, tmp_path, monkeypatch):
    packages, package = settings_package(tmp_path)
    settings_path = str(tmp_path / 'manager.ini')
    settings = QSettings(settings_path, QSettings.Format.IniFormat)
    library = HudLibrary(packages, settings, lambda: None)
    library.selector.setCurrentIndex(library.selector.findData(package.id))

    def save(dialog):
        dialog.findChild(QSpinBox).setValue(125)
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(HudSettingsDialog, 'exec', save)
    try:
        library._configure()
        settings.sync()
        assert packages.settings(package.id)['rosterNameScale'] == 125
        reopened_settings = QSettings(settings_path, QSettings.Format.IniFormat)
        reloaded_packages = HudPackages(packages.directory)
        reopened = HudLibrary(reloaded_packages, reopened_settings, lambda: None)
        try:
            restored = reloaded_packages.settings(package.id)['rosterNameScale']
            assert restored == 125
            assert type(restored) is int
        finally:
            reopened.close()
            reopened.deleteLater()
    finally:
        library.close()
        library.deleteLater()
        app.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_element_preview_uses_current_variant_without_extra_minimap(app,tmp_path,monkeypatch):
    from runpy import run_path
    from urllib.parse import parse_qs,urlsplit
    from unittest.mock import Mock
    from pathlib import Path
    packages=HudPackages(tmp_path/'huds')
    archive=tmp_path/'battle-report.zip'
    run_path(str(Path(__file__).resolve().parents[1]/'hud-presets/pack.py'))['pack']('battle-report',archive)
    pkg=packages.install(archive)
    settings=QSettings(str(tmp_path/'settings.ini'),QSettings.Format.IniFormat)
    server=Mock();server.return_value.url='http://127.0.0.1:53557'
    library=HudLibrary(packages,settings,server)
    library._refresh(pkg.id)
    urls=[]
    def intercept(package,values,parent,**kwargs):
        urls.append(kwargs['preview_url'])
        return Mock(exec=lambda:QDialog.DialogCode.Rejected)
    monkeypatch.setattr('observer_assist.hud_library.HudSettingsDialog',intercept)
    try:
        for variant in ('center-vitals','scoreboard',''):
            library.variants.setCurrentIndex(library.variants.findData(variant))
            library._configure()
            query=parse_qs(urlsplit(urls[-1]).query,keep_blank_values=True)
            assert query['variant']==[variant]
            assert ('editorMinimap' in query)==(variant in ('','center-vitals'))
    finally:library.close()
