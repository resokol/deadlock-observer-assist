"""Text scale controls are separate, visible and persistable in stock layouts."""
from pathlib import Path
from runpy import run_path

from PySide6.QtWidgets import QApplication, QGroupBox, QSpinBox

from observer_assist.hud_library import HudSettingsDialog
from observer_assist.hud_packages import DEFAULT_ID, HudPackages
from observer_assist.i18n import tr


def test_stock_visual_scales_have_same_group_defaults_bounds_and_translations(tmp_path):
    root = Path(__file__).resolve().parents[1]
    archive = tmp_path / 'battle-report.zip'
    run_path(str(root / 'hud-presets/pack.py'))['pack']('battle-report', archive)
    packages = HudPackages(tmp_path / 'huds')
    packages.install(archive)
    app = QApplication.instance() or QApplication([])
    keys = ['rosterNameScale', 'selectedNameScale', 'teamNameScale']
    for package_id in (DEFAULT_ID, 'battle-report'):
        package = packages.get(package_id)
        defs = [field for field in package.fields if field.key in keys]
        assert [field.key for field in defs] == keys
        assert all(field.group == 'Размеры текста' and field.default == 100 and
                   field.minimum == 50 and field.maximum == 150 for field in defs)
        dialog = HudSettingsDialog(package, packages.settings(package_id), None)
        group = next(group for group in dialog.findChildren(QGroupBox) if group.title() == 'Размеры текста')
        spins = group.findChildren(QSpinBox)
        assert len(spins) == 3
        assert tr(group.title(), 'en') == 'Text sizes'
        assert [tr(spin.accessibleName(), 'en') for spin in spins] == [
            'Roster nickname size, %', 'Selected player nickname size, %', 'Team name size, %']
        for editor, new_value in zip(spins, (60, 150, 125)):
            editor.setValue(new_value)
        packages.set_settings(package_id, dialog.values())
        assert [packages.settings(package_id)[key] for key in keys] == [60, 150, 125]
        dialog.close()
        dialog.deleteLater()
        app.processEvents()


def test_team_logo_scale_is_bounded_translated_and_profile_specific(tmp_path):
    root = Path(__file__).resolve().parents[1]
    pack = run_path(str(root / 'hud-presets/pack.py'))['pack']
    packages = HudPackages(tmp_path / 'huds')
    for slug in ('battle-report', 'battle-report-emd'):
        archive = tmp_path / (slug + '.zip')
        pack(slug, archive)
        packages.install(archive)
    app = QApplication.instance() or QApplication([])
    for package_id, value in ((DEFAULT_ID, 50), ('battle-report', 180), ('battle-report-emd', 137)):
        package = packages.get(package_id)
        field = next(field for field in package.fields if field.key == 'teamLogoScale')
        assert (field.kind, field.default, field.minimum, field.maximum) == ('number', 100, 50, 180)
        assert tr(field.label, 'en') == 'Team logo size, %'
        assert packages.settings(package_id)['teamLogoScale'] == 100
        dialog = HudSettingsDialog(package, packages.settings(package_id), None)
        spin = next(spin for spin in dialog.findChildren(QSpinBox) if spin.accessibleName() == field.label)
        spin.setValue(value)
        packages.set_settings(package_id, dialog.values())
        dialog.close()
        dialog.deleteLater()
        app.processEvents()
    assert [packages.settings(p)['teamLogoScale'] for p in (DEFAULT_ID, 'battle-report', 'battle-report-emd')] == [50, 180, 137]
