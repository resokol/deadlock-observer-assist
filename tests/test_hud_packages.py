from pathlib import Path
import json
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from zipfile import ZipFile

import pytest

from observer_assist.hud_packages import DEFAULT_ID, HudPackages
from observer_assist.panorama_hud_mode import PanoramaTelemetryServer


def make_zip(path, *, version='1.0', extra=None, fields=None):
    with ZipFile(path, 'w') as archive:
        archive.writestr('hud.json', json.dumps(dict(id='event-overlay', name='Event Overlay',
                                                    author='Studio', game='deadlock', version=version,
                                                    variants=['player'])))
        archive.writestr('index.html', '<script src="assets/screen.js"></script>')
        archive.writestr('assets/screen.js', 'window.loaded = true;')
        archive.writestr('panel.json', json.dumps({'fields': fields if fields is not None else [
            {'key': 'accent', 'label': 'Accent', 'type': 'color', 'default': '#33aa99'},
            {'key': 'rows', 'label': 'Rows', 'type': 'toggle', 'default': True},
        ]}))
        if extra:
            archive.writestr(extra, 'untrusted path')
    return path


@pytest.mark.parametrize('count', [17, 64])
def test_import_supports_individual_controls_for_many_blocks(tmp_path, count):
    packages = HudPackages(tmp_path / 'installed')
    fields = [{'key': f'block{index}', 'label': f'Блок {index}', 'type': 'toggle', 'default': True}
              for index in range(count)]
    package = packages.install(make_zip(tmp_path / 'many.zip', fields=fields))
    assert len(package.fields) == count
    assert packages.settings(package.id) == {field['key']: True for field in fields}


def test_import_rejects_more_than_64_fields(tmp_path):
    fields = [{'key': f'block{index}', 'label': 'Блок', 'type': 'toggle'} for index in range(65)]
    with pytest.raises(ValueError, match='64'):
        HudPackages(tmp_path / 'installed').install(make_zip(tmp_path / 'many.zip', fields=fields))


@pytest.mark.parametrize('bounds', [
    {'min': True}, {'max': False}, {'min': 1.5}, {'max': '150'},
    {'min': -2147483649}, {'max': 2147483648}, {'min': 151, 'max': 150},
])
def test_number_field_rejects_invalid_bounds(tmp_path, bounds):
    field = {'key': 'scale', 'label': 'Масштаб', 'type': 'number', **bounds}
    with pytest.raises(ValueError, match='границ'):
        HudPackages(tmp_path / 'installed').install(make_zip(tmp_path / 'bad.zip', fields=[field]))


def test_number_field_normalizes_integer_values_and_defaults(tmp_path):
    packages = HudPackages(tmp_path / 'installed')
    package = packages.install(make_zip(tmp_path / 'scale.zip', fields=[
        {'key': 'rosterNameScale', 'label': 'Масштаб ников', 'type': 'number',
         'min': 50, 'max': 150, 'default': 100, 'group': 'Составы команд'},
        {'key': 'clampedDefault', 'label': 'Начальный масштаб', 'type': 'number',
         'min': 50, 'max': 150, 'default': 200},
        {'key': 'plainNumber', 'label': 'Число', 'type': 'number'},
        {'key': 'invalidDefault', 'label': 'Значение', 'type': 'number', 'default': True},
    ]))
    field = package.fields[0]
    assert (field.minimum, field.maximum, field.default, field.group) == (50, 150, 100, 'Составы команд')
    assert field.normalize(125) == 125
    assert field.normalize(0) == 50
    assert field.normalize(200) == 150
    for invalid in (True, False, '125', 125.0, None):
        assert field.normalize(invalid) == 100
        assert type(field.normalize(invalid)) is int
    assert packages.settings(package.id) == {
        'rosterNameScale': 100, 'clampedDefault': 150, 'plainNumber': 0, 'invalidDefault': 0,
    }


def test_reimport_merges_saved_values_with_current_schema_defaults(tmp_path):
    packages = HudPackages(tmp_path / 'installed')
    package = packages.install(make_zip(tmp_path / 'old.zip'))
    packages.set_settings(package.id, {'accent': '#12abcd', 'rows': False})
    package = packages.install(make_zip(tmp_path / 'new.zip', version='2.0', fields=[
        {'key': 'rows', 'label': 'Составы', 'type': 'toggle', 'default': True},
        {'key': 'rift', 'label': 'Разлом', 'type': 'toggle', 'default': True},
        {'key': 'rosterNameScale', 'label': 'Масштаб', 'type': 'number', 'min': 50, 'max': 150, 'default': 100},
    ]))
    assert packages.settings(package.id) == {'rows': False, 'rift': True, 'rosterNameScale': 100}
    packages.set_settings(package.id, {'rows': False, 'rift': False, 'rosterNameScale': 140})
    packages.install(make_zip(tmp_path / 'bounded.zip', version='3.0', fields=[
        {'key': 'rows', 'label': 'Составы', 'type': 'toggle', 'default': True},
        {'key': 'rosterNameScale', 'label': 'Масштаб', 'type': 'number', 'min': 50, 'max': 120, 'default': 100},
    ]))
    assert packages.settings(package.id) == {'rows': False, 'rosterNameScale': 120}


def test_reimport_updates_same_hud_and_invalid_zip_preserves_working_copy(tmp_path):
    directory = tmp_path / 'installed'
    packages = HudPackages(directory)
    first = make_zip(tmp_path / 'first.zip')
    installed = packages.install(first)
    assert installed.path == directory / 'event-overlay.zip'
    packages.activate(installed.id)
    old_revision = packages.active()['revision']

    packages.install(make_zip(tmp_path / 'update.zip', version='2.0'))
    assert packages.active()['revision'] != old_revision
    assert len(packages.all()) == 2
    reloaded = HudPackages(directory)
    assert reloaded.get(installed.id).version == '2.0'

    with pytest.raises(ValueError, match='Недопустимый файл'):
        packages.install(make_zip(tmp_path / 'invalid.zip', extra='../outside.js'))
    assert packages.get(installed.id).version == '2.0'
    assert not (tmp_path / 'outside.js').exists()
    packages.remove(installed.id)
    assert packages.active()['id'] == DEFAULT_ID
    assert HudPackages(directory).get(installed.id) is None


@pytest.mark.parametrize('path', ['C:/x.js', '/root.js', 'Assets/SCREEN.js'])
def test_disallows_absolute_and_windows_case_colliding_archive_paths(tmp_path, path):
    packages = HudPackages(tmp_path / 'installed')
    with pytest.raises(ValueError, match='Недопустимый файл'):
        packages.install(make_zip(tmp_path / 'bad.zip', extra=path))
    assert len(packages.all()) == 1


def test_exported_template_is_installable_as_its_own_hud(tmp_path):
    packages = HudPackages(tmp_path / 'installed')
    destination = tmp_path / 'starter.zip'
    packages.export_template(destination)
    installed = packages.install(destination)
    assert installed.id == 'my-deadlock-hud'
    assert installed.variants == ('scoreboard', 'player')
    assert installed.files >= {'index.html', 'overlay.js', 'overlay.css'}
    assert packages.settings(installed.id)['leftColor'] == '#f5b868'


def test_editing_package_sources_preserves_the_package_and_rejects_stale_saves(tmp_path):
    packages = HudPackages(tmp_path / 'installed')
    source = make_zip(tmp_path / 'original.zip')
    with ZipFile(source, 'a') as zip:
        zip.comment = b'External HUD'
        zip.writestr('art/', b'')
        zip.writestr('art/icon.webp', b'\x00\xfe\xff\x11')
    original = source.read_bytes()
    hud = packages.install(source)
    assert hud.source_files == ('index.html', 'assets/screen.js')
    packages.set_settings(hud.id, {'accent': '#acf989', 'rows': False})
    revision = packages.active(hud.id)['revision']

    with pytest.raises(ValueError):
        packages.update_sources(hud.id, {'hud.json': b'{}'}, expected_revision=revision)
    assert packages.active(hud.id)['revision'] == revision
    saved = packages.update_sources(hud.id, {'index.html': b'<main>hud</main>'}, expected_revision=revision)
    assert saved != revision
    assert packages.active()['id'] == DEFAULT_ID
    assert packages.active(hud.id)['revision'] == saved
    assert packages.settings(hud.id) == {'accent': '#acf989', 'rows': False}
    assert HudPackages(packages.directory).get(hud.id) == hud
    assert source.read_bytes() == original
    with ZipFile(source) as before, ZipFile(hud.path) as after:
        assert before.namelist() == after.namelist()
        assert before.comment == after.comment
        assert after.read('index.html') == b'<main>hud</main>'
        for name in set(before.namelist()) - {'index.html'}:
            assert before.read(name) == after.read(name)

    with pytest.raises(ValueError, match='изменился'):
        packages.update_sources(hud.id, {'assets/screen.js': b'window.stale = true;'}, expected_revision=revision)
    assert packages.asset(hud.id, 'assets/screen.js') == b'window.loaded = true;'


def test_live_routes_preserve_transparency_until_data_and_preview_is_explicit(tmp_path):
    packages = HudPackages(tmp_path / 'installed')
    installed = packages.install(make_zip(tmp_path / 'overlay.zip'))
    packages.activate(installed.id)
    packages.set_settings(installed.id, {'accent': '#F0FF0A', 'rows': False})
    server = PanoramaTelemetryServer(port=0, packages=packages)

    def get(path):
        with urlopen(server.url + path, timeout=2) as response:
            return response.read(), response.headers

    try:
        assert b'<iframe' in get('/hud/')[0]
        assert json.loads(get('/api/v1/huds/active')[0])['id'] == installed.id
        asset, headers = get('/hud/packages/event-overlay/assets/screen.js')
        assert b'window.loaded' in asset
        assert headers['X-Content-Type-Options'] == 'nosniff'
        state = '/api/v1/huds/event-overlay/state'
        assert json.loads(get(state)[0]) == {
            'preview': False, 'telemetry': None, 'settings': {'accent': '#f0ff0a', 'rows': False}, 'opacity': 100,
        }
        assert json.loads(get(state + '?preview=1')[0])['telemetry']['gameClock'] == '14:32'
        server.telemetry = {'version': 1, 'gameClock': '10:23'}
        assert json.loads(get(state)[0])['telemetry'] == server.telemetry
        for url in [
            Request(server.url + '/hud/', headers={'Host': 'wrong.example'}),
            server.url + '/hud/packages/event-overlay/%2e%2e/screen.js',
        ]:
            with pytest.raises(HTTPError) as error:
                urlopen(url, timeout=2)
            assert error.value.code in (403, 404)
    finally:
        server.close()


def test_purchase_history_is_opt_in_for_builtin_hud(tmp_path):
    packages = HudPackages(tmp_path / 'installed')
    assert packages.settings(DEFAULT_ID)['showPurchaseHistory'] is False
    packages.set_settings(DEFAULT_ID, {'showPurchaseHistory': True})
    assert packages.settings(DEFAULT_ID)['showPurchaseHistory'] is True


def test_stored_stock_battle_report_defaults_history_to_off_but_retains_explicit_setting(tmp_path):
    from pathlib import Path
    preset = Path(__file__).resolve().parents[1] / 'hud-presets' / 'battle-report'
    legacy = (Path(__file__).parent / 'fixtures' / 'battle-report-1.8-panel.json').read_bytes()
    source = tmp_path / 'legacy.zip'
    with ZipFile(source, 'w') as archive:
        archive.writestr('hud.json', (preset / 'hud.json').read_bytes())
        archive.writestr('index.html', (preset / 'index.html').read_bytes())
        archive.writestr('panel.json', legacy)
    packages = HudPackages(tmp_path / 'library')
    packages.install(source)
    assert packages.settings('battle-report')['showPurchaseHistory'] is False
    assert packages.settings('battle-report')['showWinEstimate'] is True
    packages.set_settings('battle-report', {'showPurchaseHistory': True})
    assert packages.settings('battle-report')['showPurchaseHistory'] is True


def test_stock_layout_upgrade_is_non_destructive_and_preserves_custom_sources(tmp_path, monkeypatch):
    from hashlib import sha256
    from observer_assist import hud_packages as hp
    preset = Path(hp.WEB_ROOT).parents[1] / 'hud-presets' / 'battle-report'
    # Independent fixture for the exact-match migration rule.
    legacy = {name: (preset / name).read_bytes().replace(b'\r\n', b'\n') for name in hp.STOCK_BATTLE_REPORT}
    legacy['hud.json'] = legacy['hud.json'].replace(b'1.15.0', b'1.8.0').replace(b',\n    "center-vitals"', b'')
    legacy['battle-report.js'] = b'// stock legacy script'
    legacy['overlay.css'] = b'/* stock legacy styles */'
    monkeypatch.setattr(hp, 'STOCK_BATTLE_REPORT', {name: sha256(data).hexdigest() for name, data in legacy.items()})
    source = tmp_path / 'stock.zip'
    with ZipFile(source, 'w') as archive:
        for name, data in legacy.items():
            archive.writestr(name, data)
        archive.writestr('panel.json', (preset / 'panel.json').read_bytes())
    packages = HudPackages(tmp_path / 'library')
    package = packages.install(source)
    assert package.stock_center_vitals and 'center-vitals' in package.variants
    assert package.path.read_bytes() == source.read_bytes()
    for name in hp.STOCK_BATTLE_REFRESH:
        assert packages.asset(package.id, name) == (preset / name).read_bytes()
    packages.set_variant(package.id, 'center-vitals')
    packages.set_settings(package.id, {'leftColor': '#332211'})
    packages.update_sources(package.id, {'index.html': legacy['index.html'] + b'<!--custom-->'},
                            expected_revision=packages.active(package.id)['revision'])
    assert packages.active(package.id)['variant'] == 'center-vitals'
    assert packages.settings(package.id)['leftColor'] == '#332211'
    assert packages.asset(package.id, 'index.html').endswith(b'<!--custom-->')
    assert not packages.get(package.id).stock_center_vitals
    assert 'center-vitals' in HudPackages(packages.directory).get(package.id).variants
    with ZipFile(source, 'w') as archive:
        for name, data in legacy.items():
            archive.writestr(name, data + b'\n/* customized */' if name == 'overlay.css' else data)
    custom = packages.install(source)
    assert not custom.stock_center_vitals and 'center-vitals' not in custom.variants
    assert packages.asset(custom.id, 'overlay.css').endswith(b'/* customized */')


def test_stock_19_refreshes_only_exact_unmodified_layout(tmp_path, monkeypatch):
    from hashlib import sha256
    from observer_assist import hud_packages as hp
    preset = hp.WEB_ROOT.parents[1] / 'hud-presets' / 'battle-report'
    legacy = {name: (preset / name).read_bytes().replace(b'\r\n', b'\n') for name in hp.STOCK_BATTLE_REPORT}
    manifest = json.loads(legacy['hud.json'])
    manifest['version'] = '1.9.0'
    legacy['hud.json'] = json.dumps(manifest).encode()
    legacy['overlay.css'] = b'/* released stock 1.9 styles */'
    monkeypatch.setattr(hp, 'STOCK_BATTLE_REPORT_19', {name: sha256(data).hexdigest() for name, data in legacy.items()}, raising=False)
    package_file = tmp_path / 'stock.zip'
    with ZipFile(package_file, 'w') as zip_file:
        for name, value in legacy.items():
            zip_file.writestr(name, value)
        zip_file.writestr('panel.json', (preset / 'panel.json').read_bytes())
    packages = HudPackages(tmp_path / 'installed')
    package = packages.install(package_file)
    assert package.stock_center_vitals
    assert package.version == json.loads((preset / 'hud.json').read_bytes())['version']
    assert packages.asset(package.id, 'overlay.css') == (preset / 'overlay.css').read_bytes()
    assert package.path.read_bytes() == package_file.read_bytes()


def test_gold_stock_package_is_current_and_recognized(tmp_path):
    from observer_assist import hud_packages as hp
    packages = HudPackages(tmp_path / 'library')
    package = packages.install_stock_battle_report()
    assert package.version == '1.15.0'
    assert package.stock_center_vitals
    assert 'center-vitals' in package.variants
    assert hp.STOCK_BATTLE_REPORT_111['hud.json'] == 'd25b19853e215a2777e29a2b06727772e6124cc2466db0183c02c978eaf43709'
    assert hp.STOCK_BATTLE_REPORT_112['hud.json'] == 'f8826d54d96c4f13832e49f0592068a55849b687986f8f0c1b5d1fab4dce836d'


@pytest.mark.parametrize('version,copy_stock', [('1.7.3', False), ('1.12.0', True), ('1.13.0', False)])
def test_real_legacy_battle_report_layouts_upgrade_without_rewriting_archive(tmp_path, version, copy_stock):
    from observer_assist import hud_packages as hp
    fixture = Path(__file__).parent / 'fixtures' / f'battle-report-{version}-sources.zip'
    library = tmp_path / 'library'
    packages = HudPackages(library)
    package = (packages.install_stock_battle_report(fixture) if copy_stock else packages.install(fixture))
    original = package.path.read_bytes()
    with ZipFile(package.path) as archive:
        assert json.loads(archive.read('hud.json'))['version'] == version
    # Reopening the library is a virtual migration, not a destructive import.
    packages = HudPackages(library)
    selected = packages.get(package.id)
    assert selected.stock_center_vitals and selected.version == '1.15.0'
    assert 'center-vitals' in selected.variants
    assert selected.path.read_bytes() == original
    for name, mirror in hp.STOCK_BATTLE_REFRESH.items():
        if name != 'hud.json':
            assert packages.asset(package.id, name) == (hp.WEB_ROOT / mirror).read_bytes()
    for name, (_, shared) in hp.STOCK_SHARED.items():
        assert packages.asset(package.id, name) == (hp.WEB_ROOT / 'default' / shared).read_bytes()
    packages.set_settings(package.id, {'leftColor': '#26abcc', 'showSeries': True})
    packages.activate(package.id)
    assert packages.active()['id'] == package.id
    assert packages.settings(package.id)['leftColor'] == '#26abcc'
    assert packages.settings(package.id)['showSeries'] is True
    assert b'data-team-plates' in packages.asset(package.id, 'index.html')


def test_stock_migration_preserves_operator_edited_shared_assets(tmp_path):
    fixture = Path(__file__).parent / 'fixtures' / 'battle-report-1.7.3-sources.zip'
    source = tmp_path / 'custom.zip'
    with ZipFile(fixture) as original, ZipFile(source, 'w') as archive:
        for name in original.namelist():
            value = original.read(name)
            archive.writestr(name, value + b'\n// custom\n' if name == 'signals.js' else value)
    packages = HudPackages(tmp_path / 'library')
    package = packages.install(source)
    assert not package.stock_center_vitals
    assert package.version == '1.7.3'
    assert packages.asset(package.id, 'signals.js').endswith(b'\n// custom\n')


def test_emd_profile_reuses_battle_report_with_independent_palette_and_settings(tmp_path):
    from runpy import run_path
    from observer_assist import hud_packages as hp
    pack = run_path(str(hp.WEB_ROOT.parents[1] / 'hud-presets' / 'pack.py'))['pack']
    packages = HudPackages(tmp_path / 'library')
    pack('battle-report', tmp_path / 'battle.zip')
    battle = packages.install(tmp_path / 'battle.zip')
    packages.activate(battle.id)
    packages.set_settings(battle.id, {'leftColor': '#123456', 'showSeries': False})

    pack('battle-report-emd', tmp_path / 'emd.zip')
    emd = packages.install(tmp_path / 'emd.zip')
    assert emd.id == 'battle-report-emd' and emd.name == 'EMD.ONE'
    assert emd.stock_center_vitals and hp.is_battle_report_id(emd.id)
    assert emd.variants == battle.variants
    assert [(f.key, f.kind, f.minimum, f.maximum) for f in emd.fields] == [
        (f.key, f.kind, f.minimum, f.maximum) for f in battle.fields]
    assert packages.settings(emd.id) == {
        **{f.key: f.default for f in battle.fields},
        'leftColor': '#8b38d5', 'rightColor': '#fba632'}
    assert packages.active()['id'] == battle.id
    assert packages.settings(battle.id)['leftColor'] == '#123456'
    for name in ('battle-report.js', 'overlay.js', 'signals.js', 'minimap.js', 'broadcast.css', 'overlay.css'):
        assert packages.asset(emd.id, name) == packages.asset(battle.id, name)
    assert b'href="emd.css"' in packages.asset(emd.id, 'index.html')
    assert packages.asset(emd.id, 'emd.css')
    packages.set_settings(emd.id, {'leftColor': '#654321', 'showSeries': True})
    packages.activate(emd.id)
    assert packages.settings(battle.id)['leftColor'] == '#123456'
    assert packages.settings(battle.id)['showSeries'] is False
    assert packages.settings(emd.id)['leftColor'] == '#654321'

    # Installed EMD archives remain editable without changing the standard HUD.
    packages.update_sources(emd.id, {'emd.css': packages.asset(emd.id, 'emd.css') + b'\n/* edited */'},
                            expected_revision=packages.active(emd.id)['revision'])
    reopened = HudPackages(packages.directory)
    assert reopened.asset(emd.id, 'emd.css').endswith(b'/* edited */')
    assert b'href="emd.css"' in reopened.asset(emd.id, 'index.html')
    assert b'href="emd.css"' not in reopened.asset(battle.id, 'index.html')


@pytest.mark.parametrize('profile', ['battle-report', 'battle-report-stock', 'battle-report-emd'])
def test_existing_026_archives_gain_logo_control_without_losing_palette_or_editing_zip(tmp_path, profile):
    from observer_assist import hud_packages as hp
    from runpy import run_path
    old = Path(__file__).parent / 'fixtures' / 'battle-report-1.14.0-sources.zip'
    packages = HudPackages(tmp_path / 'library')
    if profile == 'battle-report-stock':
        package = packages.install_stock_battle_report(old)
    elif profile == 'battle-report-emd':
        source = tmp_path / 'new-emd.zip'
        run_path(str(hp.WEB_ROOT.parents[1] / 'hud-presets' / 'pack.py'))['pack'](profile, source)
        legacy_source = tmp_path / 'old-emd.zip'
        with ZipFile(source) as newer, ZipFile(old) as older, ZipFile(legacy_source, 'w') as archive:
            for name in newer.namelist():
                raw = newer.read(name)
                if name == 'panel.json':
                    panel = json.loads(older.read(name))
                    for field in panel['fields']:
                        if field['key'] in ('leftColor', 'rightColor'):
                            field['default'] = {'leftColor': '#8b38d5', 'rightColor': '#fba632'}[field['key']]
                    raw = (json.dumps(panel, ensure_ascii=False, indent=2) + '\n').encode()
                elif name in hp.STOCK_SHARED:
                    raw = older.read(name)
                archive.writestr(name, raw)
        package = packages.install(legacy_source)
    else:
        package = packages.install(old)
    original = package.path.read_bytes()
    assert package.id == profile and package.stock_center_vitals
    assert packages.settings(profile)['teamLogoScale'] == 100
    if profile == 'battle-report-emd':
        assert (packages.settings(profile)['leftColor'], packages.settings(profile)['rightColor']) == ('#8b38d5', '#fba632')
    assert packages.asset(profile, 'overlay.js') == (hp.WEB_ROOT / 'default' / 'overlay.js').read_bytes()
    assert packages.asset(profile, 'broadcast.css') == (hp.WEB_ROOT / 'default' / 'overlay.css').read_bytes()
    assert package.path.read_bytes() == original
    packages.set_settings(profile, {'teamLogoScale': 190, 'leftColor': '#234567'})
    assert packages.settings(profile)['teamLogoScale'] == 180
    assert packages.settings(profile)['leftColor'] == '#234567'


@pytest.mark.parametrize('fixture', ['emd-theme-1.0.css', 'emd-theme-1.0-flat.css', 'emd-theme-1.0-accent.css'])
def test_exact_legacy_emd_theme_receives_current_palette_preserving_archive(tmp_path, fixture):
    from runpy import run_path
    from observer_assist import hud_packages as hp

    original = (Path(__file__).parent / 'fixtures' / fixture).read_bytes()
    assert hp._source_digest(original) in hp.STOCK_EMD_CSS_DIGESTS
    pack = run_path(str(hp.WEB_ROOT.parents[1] / 'hud-presets' / 'pack.py'))['pack']
    source = tmp_path / 'emd.zip'
    pack('battle-report-emd', source)
    current = (hp.WEB_ROOT / 'battle-report-emd.css').read_bytes()
    assert current == (hp.WEB_ROOT.parents[1] / 'hud-presets' / 'battle-report-emd' / 'emd.css').read_bytes()
    for edited in (False, True):
        old = tmp_path / f'old-{edited}.zip'
        theme = original + (b'\n/* user customized */' if edited else b'')
        with ZipFile(source) as base, ZipFile(old, 'w') as archive:
            for name in base.namelist():
                archive.writestr(name, theme if name == 'emd.css' else base.read(name))
        packages = HudPackages(tmp_path / f'installed-{edited}')
        emd = packages.install(old)
        stored = emd.path.read_bytes()
        packages.set_settings(emd.id, {'leftColor': '#123456', 'teamNameScale': 115})
        assert packages.asset(emd.id, 'emd.css') == (theme if edited else current)
        assert emd.path.read_bytes() == stored
        assert packages.settings(emd.id)['leftColor'] == '#123456'
        assert packages.settings(emd.id)['teamNameScale'] == 115


@pytest.mark.parametrize('profile', ['battle-report', 'battle-report-stock', 'battle-report-emd'])
def test_gold036_archives_refresh_stock_shared_renderer_without_reset(tmp_path, profile):
    from observer_assist import hud_packages as hp
    from runpy import run_path
    old = Path(__file__).parent / 'fixtures' / 'battle-report-1.15.0-gold036-sources.zip'
    library = HudPackages(tmp_path / 'library')
    with ZipFile(old) as prior:
        for name, (digests, _) in hp.STOCK_SHARED.items():
            assert hp._source_digest(prior.read(name)) in digests, name
    if profile == 'battle-report-stock':
        package = library.install_stock_battle_report(old)
    elif profile == 'battle-report-emd':
        source = tmp_path / 'fresh-emd.zip'
        run_path(str(hp.WEB_ROOT.parents[1] / 'hud-presets' / 'pack.py'))['pack'](profile, source)
        legacy = tmp_path / 'gold036-emd.zip'
        with ZipFile(source) as fresh, ZipFile(old) as prior, ZipFile(legacy, 'w') as target:
            for name in fresh.namelist():
                payload = prior.read(name) if name in hp.STOCK_SHARED else fresh.read(name)
                target.writestr(name, payload)
        package = library.install(legacy)
    else:
        package = library.install(old)
    assert package.stock_center_vitals
    original = package.path.read_bytes()
    library.set_settings(package.id, {'leftColor': '#654321', 'teamLogoScale': 130})
    for name, (_, shared) in hp.STOCK_SHARED.items():
        assert library.asset(package.id, name) == (hp.WEB_ROOT / 'default' / shared).read_bytes(), name
    assert package.path.read_bytes() == original
    assert library.settings(package.id)['leftColor'] == '#654321'
    assert library.settings(package.id)['teamLogoScale'] == 130


@pytest.mark.parametrize('profile', ['battle-report','battle-report-stock','battle-report-emd'])
def test_gold038_archives_refresh_health_track_without_touching_custom_primary(tmp_path, profile):
    from observer_assist import hud_packages as hp
    fixtures = Path(__file__).parent/'fixtures'
    old = fixtures/('battle-report-emd-1.0-gold038-sources.zip' if profile == 'battle-report-emd' else 'battle-report-1.15.0-gold038-sources.zip')
    library = HudPackages(tmp_path/'library')
    package = library.install_stock_battle_report(old) if profile == 'battle-report-stock' else library.install(old)
    assert package.stock_center_vitals
    original=package.path.read_bytes()
    library.set_settings(package.id, {'leftColor':'#345678','selectedNameScale':115})
    assert library.asset(package.id,'overlay.css') == (hp.WEB_ROOT/'battle-report-stock.css').read_bytes()
    assert library.asset(package.id,'overlay.js') == (hp.WEB_ROOT/'default/overlay.js').read_bytes()
    assert package.path.read_bytes() == original
    assert library.settings(package.id)['leftColor'] == '#345678'
    custom_source=tmp_path/'custom.zip'
    with ZipFile(old) as prior, ZipFile(custom_source,'w') as target:
        for name in prior.namelist():
            content=prior.read(name)
            target.writestr(name,content+b'\n/* custom HP geometry */' if name=='overlay.css' else content)
    custom_library=HudPackages(tmp_path/'custom-library')
    custom=custom_library.install_stock_battle_report(custom_source) if profile=='battle-report-stock' else custom_library.install(custom_source)
    assert not custom.stock_center_vitals
    assert custom_library.asset(custom.id,'overlay.css').endswith(b'/* custom HP geometry */')


@pytest.mark.parametrize('profile', ['battle-report', 'battle-report-stock', 'battle-report-emd'])
def test_gold040_official_archives_gain_future_shared_and_geometry_without_rewriting(tmp_path, monkeypatch, profile):
    """Gold 0.4.39/0.4.40 archives must be recognized beyond the shipped tree.

    Simulate a subsequent version changing both render assets and panel fields.
    Real released source fixtures make regressions in migration hashes observable.
    """
    from observer_assist import hud_packages as hp
    import shutil
    fixtures = Path(__file__).parent / 'fixtures'
    old = fixtures / ('battle-report-emd-1.0-gold040-sources.zip' if profile == 'battle-report-emd'
                      else 'battle-report-1.15.0-gold040-sources.zip')
    # Keep the mock source root minimal: no bundled image/font assets needed.
    web = tmp_path / 'web'
    web.mkdir()
    (web / 'default').mkdir()
    for name in (*hp.STOCK_BATTLE_REFRESH.values(), 'battle-report-emd.json',
                 'battle-report-emd.css', 'battle-report-stock-panel.json'):
        shutil.copyfile(hp.WEB_ROOT / name, web / name)
    for _, shared in hp.STOCK_SHARED.values():
        shutil.copyfile(hp.WEB_ROOT / 'default' / shared, web / 'default' / shared)
    for name in ('default/overlay.js', 'default/overlay.css', 'battle-report-stock.css', 'battle-report-emd.css'):
        target = web / name
        target.write_bytes(target.read_bytes() + b'\n/* next release */\n')
    # Verify updated definitions, not just extra fields. Existing saved values
    # must remain distinct even though both designs get the updated panel.
    panel_path = web / 'battle-report-stock-panel.json'
    panel = json.loads(panel_path.read_bytes())
    label = next(f for f in panel['fields'] if f['key'] == 'leftColor')
    label['label'] = 'Updated label'
    panel_path.write_text(json.dumps(panel, ensure_ascii=False), encoding='utf-8')
    # Installation requires the built-in default HUD manifest.
    for name in ('hud.json', 'index.html', 'panel.json'):
        if (hp.WEB_ROOT / 'default' / name).exists():
            shutil.copyfile(hp.WEB_ROOT / 'default' / name, web / 'default' / name)
    monkeypatch.setattr(hp, 'WEB_ROOT', web)
    library = HudPackages(tmp_path / 'library')
    package = library.install_stock_battle_report(old) if profile == 'battle-report-stock' else library.install(old)
    assert package.stock_center_vitals
    stored = package.path.read_bytes()
    assert library.asset(package.id, 'overlay.css').endswith(b'/* next release */\n')
    assert library.asset(package.id, 'overlay.js').endswith(b'/* next release */\n')
    assert library.asset(package.id, 'broadcast.css').endswith(b'/* next release */\n')
    if profile == 'battle-report-emd':
        assert library.asset(package.id, 'emd.css').endswith(b'/* next release */\n')
        assert library.settings(package.id)['leftColor'] == '#8b38d5'
        assert library.settings(package.id)['rightColor'] == '#fba632'
    else:
        assert library.asset(package.id, 'emd.css') is None
    assert next(f.label for f in package.fields if f.key == 'leftColor') == 'Updated label'
    library.set_settings(package.id, {'leftColor': '#012345', 'showSeries': False, 'teamLogoScale': 145})
    assert library.settings(package.id)['leftColor'] == '#012345'
    assert library.settings(package.id)['showSeries'] is False
    assert library.settings(package.id)['teamLogoScale'] == 145
    assert package.path.read_bytes() == stored
