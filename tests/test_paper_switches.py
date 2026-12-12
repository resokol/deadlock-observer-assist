"""Integration with existing Paper imports and release Panorama packs."""
from pathlib import Path
from runpy import run_path
import json
import shutil
import subprocess

from PySide6.QtWidgets import QApplication
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from observer_assist.hud_library import HudSettingsDialog, HudElementSwitch
from observer_assist.hud_packages import HudPackages
from observer_assist.hud_parts import add_stock_parts, OPTIONAL_SWITCHES
from observer_assist.hud_replacements import native_replacements

ROOT = Path(__file__).resolve().parents[1]


def test_import_paper_and_toggle_independent_parts(tmp_path):
    app = QApplication.instance() or QApplication([])
    packages = HudPackages(tmp_path/'HUDs')
    for folder in ('emd-paper', 'emd-paper-111'):
        archive = tmp_path/(folder+'.zip')
        run_path(str(ROOT/'hud-presets'/folder/'build.py'))['build'](archive)
        pkg = packages.install(archive)
    assert packages.get('battle-report-stock-8701').version == '1.1.0'
    assert pkg.version == '1.1.3'
    values = packages.settings(pkg.id)
    assert OPTIONAL_SWITCHES.keys() <= values.keys()
    dialog = HudSettingsDialog(pkg, values, None)
    try:
        assert dialog.values() == values
        for field in pkg.fields:
            if field.kind == 'toggle':
                assert isinstance(dialog._editors[field.key], HudElementSwitch)
        for key in ('showRosterHealth','showClock','showPlayerLevel','showRegen','showAbilityRanks'):
            QTest.keyClick(dialog._editors[key], Qt.Key.Key_Space)
        options = native_replacements(pkg,dialog.values())
        for key in ('showRosterHealth','showClock','showPlayerLevel','showRegen','showAbilityRanks'):
            assert options[key]
        for key in ('topBar','health','abilities','stats','showPlayerSouls','showRoster'):
            assert not options[key]
        assert packages.settings(pkg.id)==values
        assert dialog.values()['showPlayerSouls'] and dialog.values()['showTeamKills']
        dialog._editors['showRoster'].setChecked(False)
        dialog._editors['showMatchBar'].setChecked(False)
        assert native_replacements(pkg, dialog.values())['topBar']
    finally:
        dialog.close()
        dialog.deleteLater()
        app.processEvents()


def test_restore_one_detail_on_all_twelve_cards(tmp_path):
    node = shutil.which('node')
    if not node:
        import pytest
        pytest.skip('Requires Node.js')
    elements = dict(topBar=False,showRosterHealth=True,showClock=True,showRegen=True,health=False)
    script = add_stock_parts((ROOT/'observer_assist/panorama/native_hud_elements.js').read_bytes(), elements)
    js = tmp_path/'parts.cjs'
    js.write_text(script.decode()+'\nconst elements='+json.dumps(elements)+';'+"""
const assert = require('node:assert/strict');
function panel(id,children=[],classes=[],paneltype='Panel') {
    const p={id,paneltype,children,classes,IsValid:()=>true,GetParent:()=>p.parent,
        GetChild:i=>children[i],GetChildCount:()=>children.length,
        FindChildTraverse:k=>children.map(c=>c.id===k?c:c.FindChildTraverse(k)).find(Boolean),
        FindChildrenWithClassTraverse:k=>children.flatMap(c=>[
            ...(c.classes.includes(k)?[c]:[]),...c.FindChildrenWithClassTraverse(k)])};
    for (const c of children) c.parent=p;
    return p;
}
const teams=['Friendly','Enemy'].map(t=>panel('Team'+t,[panel('PlayersContainer',
  Array.from({length:6},(_,i)=>panel('TopBarPlayer'+i,[panel('HealthBar'),panel('UltimateStatus')],
     [],'CitadelHudTopBarPlayer')))]));
const top=panel('TopBar',[...teams,panel('Clock',[],['GameClock']),panel('TeamScoreFriendly')]);
const hp=panel('health_and_abilities_container',[panel('regen',[],['healthRegenContainer']),panel('hud_health_bars')]);
const hud=panel('Hud',[top,hp]);
const {show,hide}=doaNativeHudPanels(hud,null,{elements});
assert.equal(show.filter(p=>p.id==='HealthBar').length,12);
assert.equal(hide.filter(p=>p.id==='UltimateStatus').length,12);
assert.ok(!hide.includes(top) && !hide.includes(hp));
assert.ok(hide.some(p=>p.id==='hud_health_bars') && hide.some(p=>p.id==='TeamScoreFriendly'));
assert.ok(show.some(p=>p.id==='Clock') && show.some(p=>p.id==='regen'));
""",encoding='utf-8')
    subprocess.run([node,js],check=True)


def test_paper_source_launcher_reads_installed_packs_only_when_requested(tmp_path, monkeypatch):
    from observer_assist import panorama_mount as mount
    import sys
    root = tmp_path / 'Deadlock HUD Manager'
    source = root / 'Panorama' / '0.4.91'
    source.mkdir(parents=True)
    data = root / 'ModManager' / mount.STANDALONE_NAME
    data.parent.mkdir()
    data.write_bytes(b'data')
    monkeypatch.setenv('LOCALAPPDATA', str(tmp_path))
    monkeypatch.setenv('DHM_PAPER_SOURCE_ASSETS', str(root))
    normal, minimap = source / 'normal.vpk', source / 'minimap.vpk'
    normal.write_bytes(b'normal')
    assert mount.packs() == mount._cached_packs()
    minimap.write_bytes(b'minimap')
    assert mount.packs() == (normal, minimap)
    assert mount.standalone_pack() == data
    assert not mount._configured_directory().is_relative_to(root)
    monkeypatch.setattr(sys, 'frozen', True, raising=False)
    assert mount._paper_source_assets() is None


def test_switches_in_builtin_and_imported_presets(tmp_path):
    from PySide6.QtWidgets import QCheckBox

    app = QApplication.instance() or QApplication([])
    packages = HudPackages(tmp_path / 'HUDs')
    pack = run_path(str(ROOT / 'hud-presets' / 'pack.py'))['pack']
    for slug in ('amber-sapphire', 'battle-report', 'battle-report-emd', 'contour-esports'):
        archive = tmp_path / (slug + '.zip')
        pack(slug, archive)
        packages.install(archive)
    for pkg in packages.all():
        values = packages.settings(pkg.id)
        dialog = HudSettingsDialog(pkg, values, None)
        try:
            controls = dialog.findChildren(QCheckBox)
            assert controls and all(isinstance(s, HudElementSwitch) for s in controls), pkg.id
            for switch in controls:
                if switch.isEnabled():
                    initial = switch.isChecked()
                    QTest.keyClick(switch, Qt.Key.Key_Space)
                    assert switch.isChecked() != initial
                    QTest.keyClick(switch, Qt.Key.Key_Space)
            assert dialog.values() == values
        finally:
            dialog.close()
            dialog.deleteLater()
            app.processEvents()
