import json
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from zipfile import ZipFile

import pytest

from observer_assist.hud_packages import DEFAULT_ID, HudPackages
from observer_assist.panorama_hud_mode import PanoramaTelemetryServer


def make_zip(path, *, version='1.0', extra=None):
    with ZipFile(path, 'w') as archive:
        archive.writestr('hud.json', json.dumps(dict(id='event-overlay', name='Event Overlay',
                                                    author='Studio', game='deadlock', version=version,
                                                    variants=['player'])))
        archive.writestr('index.html', '<script src="assets/screen.js"></script>')
        archive.writestr('assets/screen.js', 'window.loaded = true;')
        archive.writestr('panel.json', json.dumps({'fields': [
            {'key': 'accent', 'label': 'Accent', 'type': 'color', 'default': '#33aa99'},
            {'key': 'rows', 'label': 'Rows', 'type': 'toggle', 'default': True},
        ]}))
        if extra:
            archive.writestr(extra, 'untrusted path')
    return path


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
