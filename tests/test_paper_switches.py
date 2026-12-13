"""Integration with existing Paper imports and release Panorama packs."""
from pathlib import Path
from runpy import run_path
import json
import shutil
import subprocess

import pytest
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
    assert pkg.version == '1.1.20'
    values = packages.settings(pkg.id)
    assert OPTIONAL_SWITCHES.keys() - {'showBuffs', 'showUrn'} <= values.keys()
    assert not {'showBuffs', 'showUrn', 'showProtection'}.intersection(values)
    for option in ('keepModifiers', 'keepLeftStatus', 'keepStatuses', 'showProtection'):
        assert native_replacements(pkg,values)[option]
    from zipfile import ZipFile
    with ZipFile(archive) as paper:
        html = paper.read('index.html')
        js = paper.read('overlay.js')
        assert all(key not in html for key in (b'health-effects', b'player-buffs', b'urn-status', b'shield-status'))
        assert b'renderPlayerEffects' not in js and b'paintUrnCarrier' not in js
        assert b'Carrier unknown' not in js and b'urnDelivery' in js
        extras = paper.read('match-extras-en.js')
        assert b'Mid-Boss spawned' in extras and b'Rift opened' in extras
        assert b'spawnNotice.style.top' not in extras and b'--spawn-gap' not in paper.read('print.css')
        assert b'#boss-timer[data-spawn] > span' in paper.read('print.css')
    dialog = HudSettingsDialog(pkg, values, None)
    try:
        assert dialog.values() == values
        for mask in (1, 2, 3, 0):
            for i, button in enumerate(dialog.invert_logos):
                button.setChecked(bool(mask & (1 << i)))
            assert dialog.values()['teamLogoInversion'] == mask
        packages.set_layout(pkg.id, {'score':[5,10,120],'feed':[0,0,100],'map':[0,0,0]})
        assert packages.active(pkg.id)['layout'] == {'score':(5,10,120)}
        assert 'layout' not in packages.active('battle-report-stock-8701')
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
            center = dialog.element_sections['Центр экрана']
            assert 'showDamageMeters' not in dialog._editors
            assert values['showNativeDamageNumbers'] is True
            for key in ('showCrosshair', 'showNativeDamageNumbers'):
                assert center.isAncestorOf(dialog._editors[key])
                assert sum(f.key == key for f in pkg.fields) == 1
            for switch in controls:
                if switch.isEnabled():
                    initial = switch.isChecked()
                    QTest.keyClick(switch, Qt.Key.Key_Space)
                    assert switch.isChecked() != initial
                    QTest.keyClick(switch, Qt.Key.Key_Space)
            assert dialog.values() == values
            for sight in (True, False):
                for numbers in (True, False):
                    dialog._editors['showCrosshair'].setChecked(sight)
                    dialog._editors['showNativeDamageNumbers'].setChecked(numbers)
                    packages.set_settings(pkg.id, dialog.values())
                    saved = packages.settings(pkg.id)
                    assert saved['showNativeDamageNumbers'] == numbers
                    native = native_replacements(pkg, saved)
                    assert native.get('showCrosshair', True) == sight
                    assert native.get('showNativeDamageNumbers', True) == numbers
        finally:
            dialog.close()
            dialog.deleteLater()
            app.processEvents()


def test_sight_geometry_survives_hero_changes_without_hiding_resources(tmp_path):
    import pytest
    node = shutil.which('node')
    if not node:
        pytest.skip('Requires Node.js')
    base = ROOT / 'observer_assist/panorama'
    sampler = (base / 'health_sampler.js').read_text(encoding='utf-8')
    panels = (base / 'native_hud_elements.js').read_bytes()
    # Use the same native lifecycle harness as the pause/observer tests.
    harness = (ROOT / 'tests/panorama_pause.test.cjs').read_text(encoding='utf-8')
    harness = harness[harness.index('function panel('):harness.index("\ntest(")]
    run = tmp_path / 'sight.cjs'
    for selective in (True, False):
        for enabled in (True, False):
            elements = {'showAmmo': True, 'showStamina': True}
            if not enabled:
                elements['showCrosshair'] = False
            script = add_stock_parts(panels, elements).decode() + '\n' + sampler.replace(
                'const nativeHudOptions = null;', 'const nativeHudOptions = '+json.dumps({'elements':elements})+';'
            ).replace('const wantsMinimapOnly = false;', 'const wantsMinimapOnly = '+json.dumps(selective)+';')
            run.write_text("const vm=require('node:vm'),assert=require('node:assert/strict');\n"
                           + 'const script='+json.dumps(script)+', enabled='+json.dumps(enabled)+';\n'
                           + harness + """
const {crosshair, alive, tick}=spectatorHud([]);
let current=crosshair;
for (let hero=0;hero<2;hero++){
    const dot=panel('Dot'),lines=panel('GunGrosshair'),ammo=panel('ammo_panel');
    const gun=panel('gun',[dot,panel('gun_data',[lines,ammo])]),stamina=panel('stamina');
    const scope=panel('crosshair',[gun,stamina]);
    scope.FindChildrenWithClassTraverse=name=>({dot_bits:[dot],gun_crosshair:[lines],ability_element_charges:[stamina]})[name]||[];
    alive.replace(current,scope);
    current=scope;
    tick();
    for(const n of [dot,lines])assert.equal(n.style.opacity,enabled?'':'0.0',n.id);
    for(const n of [alive,scope,gun,ammo,stamina])assert.equal(n.style.opacity,'',n.id);
}
""", encoding='utf-8')
            subprocess.run([node, run], check=True)


def test_paper_transforms_windows_script_line_endings(tmp_path, monkeypatch):
    from zipfile import ZipFile

    read = ZipFile.read

    def windows_read(self, name, *args, **kwargs):
        data = read(self, name, *args, **kwargs)
        if isinstance(name, str) and name.endswith('.js'):
            return data.replace(b'\r\n', b'\n').replace(b'\n', b'\r\n')
        return data

    archive = tmp_path / 'paper.zip'
    with monkeypatch.context() as patch:
        patch.setattr(ZipFile, 'read', windows_read)
        run_path(str(ROOT / 'hud-presets/emd-paper-111/build.py'))['build'](archive)
    with ZipFile(archive) as hud:
        assert b"'hp-current'" in hud.read('overlay.js')
        assert b'paintMatchSurface(state);' in hud.read('paper.js')


def test_damage_toggle_preserves_native_position_nodes_only_in_selective_mode(tmp_path):
    import pytest
    node = shutil.which('node')
    if not node:
        pytest.skip('Requires Node.js')
    base = ROOT/'observer_assist/panorama'
    harness = (ROOT/'tests/panorama_pause.test.cjs').read_text(encoding='utf-8')
    harness = harness[harness.index('function panel('):harness.index("\ntest(")]
    run = tmp_path/'native.cjs'
    for selective in (True, False):
        for enabled in (True, False):
            elements = {'showNativeDamageNumbers':enabled}
            source = (base/'native_hud_elements.js').read_text() + '\n' + (base/'health_sampler.js').read_text()
            source = source.replace('const wantsMinimapOnly = false;', 'const wantsMinimapOnly = '+json.dumps(selective)+';')
            source = source.replace('const nativeHudOptions = null;', 'const nativeHudOptions = '+json.dumps({'elements':elements})+';')
            script = add_stock_parts(source.encode(), elements).decode()
            run.write_text("const vm=require('node:vm'),assert=require('node:assert/strict');\n"
                           + 'const script='+json.dumps(script)+', enabled='+json.dumps(enabled)+', selective='+json.dumps(selective)+';\n'
                           + harness + """
const {mainSibling,tick}=spectatorHud([]);
const inner=panel('UnitHealthbarInner'),lines=panel('UnitHealthbarLines'),shield=panel('UnitShieldbar');
const bar=panel('UnitHealthbar',[inner,lines]),container=panel('UnitHealthbarsContainer',[bar,shield]);
bar.className='UnitHealthbarContainer';
const status=panel('UnitStatus',[panel('InfoHealthContainer',[container])]);
const digit=panel('DamageText'),badge=panel('heroBadge'),row=panel('Instance',[digit,badge]);
digit.BHasClass=()=>false;
const impact=panel('damage_impact',[panel('damageImpactInfo',[row])]);
impact.paneltype='CitadelDamageImpact';
impact.FindChildrenWithClassTraverse=()=>[row];
row.BHasClass=()=>false;
const classes = ['bullet_damage_new','ability_damage_new','melee_damage_new','pure_damage_new','cumulative',
                 'damage','crit','luckyshot','cumulative_final','gold','healing'];
const boxes = classes.map(()=>panel('box',[panel('Value')]));
const rows = boxes.map((box,i)=>{
    const r=panel(classes[i],[box]);
    r.BHasClass=cls=>cls===classes[i] || classes[i]==='healing' && cls==='cumulative';
    return r;
});
const events=panel('HudEventIndicatorsPanel');
const other=panel('Other'),world=panel('World',[status,other,impact,events]);
mainSibling.GetParent().replace(mainSibling,world);
tick();
for (const r of rows) events.add(r);
events.FindChildrenWithClassTraverse=cls=>cls==='HudIndicatorContainer'?boxes:[];
// The first hit must be visible even before the next 200 ms HUD refresh.
if (enabled) for (const n of [world,events,rows[0]]) assert.equal(n.style.opacity,'',n.id);
tick();
if (selective && enabled) {
    for(const n of [world,status,container,bar,impact,row,digit]) assert.equal(n.style.opacity,'',n.id);
    for(const n of [inner,lines,shield,other,badge]) assert.equal(n.style.opacity,'0.0',n.id);
    for (const r of rows.slice(-2)) assert.equal(r.style.opacity,'0.0',r.id);
    assert.equal(events.style.opacity,'');
} else {
    assert.equal(world.style.opacity,selective?'0.0':'');
    assert.equal(bar.style.opacity,'');
}
for (const r of rows.slice(0,-2)) assert.equal(r.style.opacity,enabled?'':'0.0',r.id);
""",encoding='utf-8')
            subprocess.run([node,run],check=True)


@pytest.mark.parametrize('version', ['1.1.18', '1.1.19'])
def test_stock_paper_upgrade_preserves_local_scripts_and_layout(tmp_path, monkeypatch, version):
    from zipfile import ZipFile, ZIP_DEFLATED
    from observer_assist import hud_packages
    from observer_assist.hud_paper_assets import paper_match_extras

    stock = b'// older English arrival renderer\n'
    warning = "value = (current.estimated ? '≈ ' : '') + current.seconds;".encode()
    monkeypatch.setattr(hud_packages, 'STOCK_PAPER_OVERLAY', hud_packages._source_digest(warning))
    monkeypatch.setitem(hud_packages.STOCK_PAPER_EXTRAS, version, hud_packages._source_digest(stock))
    fresh = tmp_path/'paper.zip'
    run_path(str(ROOT/'hud-presets'/'emd-paper-111'/'build.py'))['build'](fresh)
    packages = HudPackages(tmp_path/'huds')
    name = 'match-extras-en.js'
    for label, script in (('stock', stock), ('custom', stock+b'// local edit\n')):
        archive = tmp_path/(label+'.zip')
        with ZipFile(fresh) as source, ZipFile(archive,'w',compression=ZIP_DEFLATED) as out:
            for filename in source.namelist():
                data = source.read(filename)
                if filename == 'hud.json':
                    data = json.dumps({**json.loads(data), 'version':version}).encode()
                if filename == name:
                    data = script
                if filename == 'overlay.js':
                    data = warning if label == 'stock' else warning+b'// local edit'
                out.writestr(filename, data)
        pkg = packages.install(archive)
        if label == 'stock':
            packages.set_layout(pkg.id, {'boss':[12,25,90], 'rift-notice':[-10,18,110]})
            assert packages.asset(pkg.id, name) == paper_match_extras()
            assert packages.asset(pkg.id, 'overlay.js') == b'value = current.seconds;'
        else:
            assert packages.asset(pkg.id, name) == script
            assert packages.asset(pkg.id, 'overlay.js') == warning+b'// local edit'
        assert pkg.path.read_bytes() == archive.read_bytes()
    pkg = packages.install(fresh)
    assert packages.active(pkg.id)['layout'] == {'boss':(12,25,90),'rift-notice':(-10,18,110)}
