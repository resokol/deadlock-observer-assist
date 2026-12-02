"""Battle Report updates must preserve editable user packages and live inspector input."""
import json
from hashlib import sha256
from pathlib import Path
from runpy import run_path
from zipfile import ZipFile

from observer_assist import hud_packages as hp

ROOT = Path(__file__).resolve().parents[1]
PRESET = ROOT / 'hud-presets' / 'battle-report'


def test_previous_110_release_is_upgraded_even_with_windows_bom_and_crlf(tmp_path, monkeypatch):
    old = {
        'hud.json': json.dumps({
            'id': 'battle-report', 'name': 'Боевая сводка', 'author': 'Deadlock HUD Manager',
            'version': '1.10.0', 'game': 'deadlock', 'variants': ['telemetry', 'center-vitals'],
        }, ensure_ascii=False).encode(),
        'index.html': b'<html><head></head><body></body></html>\n',
        'battle-report.js': b'// previous stock\n',
        'overlay.css': b'/* previous stock */\n',
    }
    monkeypatch.setattr(hp, 'STOCK_BATTLE_REPORT_110', {
        name: sha256(payload).hexdigest() for name, payload in old.items()
    }, raising=False)
    archive = tmp_path / 'battle-report.zip'
    with ZipFile(archive, 'w') as target:
        for name, payload in old.items():
            target.writestr(name, b'\xef\xbb\xbf' + payload.replace(b'\n', b'\r\n'))
        panel = (PRESET / 'panel.json').read_bytes()
        target.writestr('panel.json', panel)
    packages = hp.HudPackages(tmp_path / 'library')
    installed = packages.install(archive)
    assert installed.stock_center_vitals
    assert 'center-vitals' in installed.variants
    assert installed.version == json.loads((PRESET / 'hud.json').read_bytes())['version']
    assert installed.path.read_bytes() == archive.read_bytes()


def test_stock_copy_keeps_old_custom_archive_and_provides_latest_variant(tmp_path):
    official = tmp_path / 'official.zip'
    run_path(str(ROOT / 'hud-presets' / 'pack.py'))['pack']('battle-report', official)
    custom = tmp_path / 'custom.zip'
    with ZipFile(official) as source, ZipFile(custom, 'w') as target:
        for name in source.namelist():
            data = source.read(name)
            if name == 'hud.json':
                manifest = json.loads(data)
                manifest['version'] = '1.8.0'
                manifest['variants'].remove('center-vitals')
                data = json.dumps(manifest, ensure_ascii=False).encode()
            if name == 'overlay.css':
                data += b'\n/* MY CUSTOM CSS */'
            target.writestr(name, data)
    packages = hp.HudPackages(tmp_path / 'library')
    old = packages.install(custom)
    assert 'center-vitals' not in old.variants
    original = old.path.read_bytes()
    saved = packages.install_stock_battle_report(official)
    assert saved.id != old.id
    assert hp.is_battle_report_id(saved.id)
    assert 'center-vitals' in saved.variants
    assert 'telemetry' in saved.variants
    assert packages.asset(saved.id, 'overlay.css') == (PRESET / 'overlay.css').read_bytes()
    assert packages.get(old.id).path.read_bytes() == original
    assert packages.asset(old.id, 'overlay.css').endswith(b'/* MY CUSTOM CSS */')
    assert json.loads(packages.asset(saved.id, 'hud.json'))['id'] == saved.id
    # Never replace the separate editable copy either.
    packages.update_sources(saved.id, {'overlay.css': b'/* another edit */'},
                           expected_revision=packages.active(saved.id)['revision'])
    second = packages.install_stock_battle_report(official)
    assert second.id != saved.id
    assert packages.asset(saved.id, 'overlay.css') == b'/* another edit */'


def test_picker_creates_current_standard_copy_and_opens_live_report_explicitly(tmp_path, monkeypatch):
    from unittest.mock import Mock
    from PySide6.QtCore import QSettings
    from PySide6.QtWidgets import QApplication
    from observer_assist import hud_library

    app = QApplication.instance() or QApplication([])
    official = tmp_path / 'official.zip'
    run_path(str(ROOT / 'hud-presets' / 'pack.py'))['pack']('battle-report', official)
    custom = tmp_path / 'custom.zip'
    with ZipFile(official) as source, ZipFile(custom, 'w') as target:
        for name in source.namelist():
            payload = source.read(name)
            if name == 'hud.json':
                manifest = json.loads(payload)
                manifest['variants'].remove('center-vitals')
                payload = json.dumps(manifest, ensure_ascii=False).encode()
            target.writestr(name, payload)
    settings = QSettings(str(tmp_path / 'manager.ini'), QSettings.Format.IniFormat)
    settings.setValue('activeHud', 'battle-report')
    settings.setValue('customHud/battle-report/leftColor', '#456789')
    packages = hp.HudPackages(tmp_path / 'library')
    old = packages.install(custom)
    start_server = Mock()
    start_server.return_value.url = 'http://127.0.0.1:53557'
    inspector = Mock()
    monkeypatch.setattr(hud_library, 'TelemetryInspector', inspector)
    picker = hud_library.HudLibrary(packages, settings, start_server)
    try:
        assert picker.variants.findData('center-vitals') < 0
        assert not picker.stock_battle.isHidden()
        picker.stock_battle.click()
        current = picker.selector.currentData()
        assert current != old.id
        assert picker.variants.currentData() == 'center-vitals'
        assert packages.settings(current)['leftColor'] == '#456789'
        start_server.assert_not_called()
        picker.variants.setCurrentIndex(picker.variants.findData('telemetry'))
        inspector.assert_called_once_with(start_server.return_value.url,
                                         f'/hud/packages/{current}/?variant=telemetry', picker)
        assert not picker.live_telemetry.isHidden()
        assert not packages.get(old.id).stock_center_vitals
        assert packages.get(old.id).path.read_bytes() == custom.read_bytes()
    finally:
        picker.close()
        picker.deleteLater()
        app.processEvents()
