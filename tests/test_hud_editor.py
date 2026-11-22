from base64 import b64encode
import json
from zipfile import ZipFile

import pytest

from PySide6.QtCore import QBuffer, QIODevice
from PySide6.QtGui import QImage

from observer_assist.hud_editor import _archive, _decode_project, read_layout
from observer_assist.hud_packages import HudPackages


def layout():
    return {'version': 1, 'name': 'Тестовый HUD', 'layers': [{
        'id': 'timer', 'type': 'clock', 'x': 50, 'y': 100, 'w': 250, 'h': 70,
        'size': 40, 'color': '#ffffff', 'background': '#101519',
        'opacity': 100, 'fill': 85, 'text': '', 'align': 'center',
    }]}


def test_editor_builds_an_importable_zip_and_reopens_its_layout(tmp_path):
    design = read_layout(json.dumps(layout(), ensure_ascii=False))
    archive = tmp_path / 'export.zip'
    _archive(archive, 'test-studio', design)
    packages = HudPackages(tmp_path / 'library')
    package = packages.install(archive)
    assert package.name == 'Тестовый HUD'
    assert read_layout(packages.asset(package.id, 'studio.json')) == design
    with ZipFile(archive) as content:
        assert {name for name in content.namelist()} == {
            'index.html', 'hud.json', 'studio.json', 'canvas.css', 'render.js', 'overlay.js', 'hud_code.js',
        }
    revision = packages.active(package.id)['revision']
    packages.install(archive, expected_revision=revision)
    with pytest.raises(ValueError, match='Пакет HUD изменился'):
        packages.install(archive, expected_revision=revision)


def test_editor_rejects_layers_outside_the_canvas(tmp_path):
    design = layout()
    design['layers'][0]['x'] = 1800
    with pytest.raises(ValueError, match='значение x'):
        read_layout(json.dumps(design))


def test_pov_layer_exports_its_canvas_geometry_without_the_manager_source(tmp_path):
    design = layout()
    placement = {'type': 'pov', 'x': 64, 'y': 720, 'w': 480, 'h': 270, 'opacity': 85, 'radius': 18,
                 'frameWidth': 4, 'dataX': 4, 'dataY': 6, 'dataW': 92, 'dataH': 88, 'imageFit': 'cover'}
    design['layers'][0].update(placement, povUrl='http://192.0.2.5/camera')
    archive = tmp_path / 'pov.zip'
    _archive(archive, 'camera-studio', read_layout(json.dumps(design)))
    store = HudPackages(tmp_path / 'library')
    package = store.install(archive)
    reopened = read_layout(store.asset(package.id, 'studio.json'))['layers'][0]
    assert {field: reopened[field] for field in placement} == placement
    assert b'192.0.2.5' not in store.asset(package.id, 'studio.json')


def test_rift_block_round_trips_as_an_independent_layer(tmp_path):
    design = layout()
    rift = dict(design['layers'][0], id='portal', type='rift', x=42, y=720, w=360, h=84,
                color='#f4e8ff', radius=10, opacity=80)
    design['layers'].append(rift)
    archive = tmp_path / 'rift.zip'
    _archive(archive, 'rift-studio', read_layout(json.dumps(design)))
    store = HudPackages(tmp_path / 'library')
    package = store.install(archive)
    original, reopened = read_layout(store.asset(package.id, 'studio.json'))['layers']
    assert original['type'] == 'clock'
    assert {field: reopened[field] for field in rift} == rift


def test_code_layer_round_trips_in_an_exported_hud(tmp_path):
    design = layout()
    html = '<span class="clock">{{gameClock}}</span> <b>Счёт</b>'
    css = '.clock { color: #a4e3d8; }'
    design['layers'][0].update(type='code', html=html, css=css)
    archive = tmp_path / 'code.zip'
    _archive(archive, 'code-studio', read_layout(json.dumps(design)))
    store = HudPackages(tmp_path / 'library')
    package = store.install(archive)
    layer = read_layout(store.asset(package.id, 'studio.json'))['layers'][0]
    assert (layer['html'], layer['css']) == (html, css)
    assert 'hud_code.js' in package.files


@pytest.mark.parametrize(('field', 'value'), [('html', []), ('css', ' ' * 32_001)])
def test_editor_rejects_invalid_code_fields(field, value):
    design = layout()
    design['layers'][0].update(type='code', **{field: value})
    with pytest.raises(ValueError, match='32 000'):
        read_layout(json.dumps(design))


def test_roster_card_styles_survive_editor_package_roundtrip(tmp_path):
    design = layout()
    styles = dict(rosterFrameColor='#112233', rosterFrameWidth=0, rosterFrameRadius=8,
                  rosterBackground='#223344', rosterFill=30, rosterHighlight=False, rosterShowNames=False,
                  rosterActiveFrameColor='#ffffff', rosterActiveFrameWidth=6, rosterActiveFrameRadius=2,
                  rosterActiveBackground='#334455', rosterActiveFill=100)
    design['layers'][0].update(type='roster', **styles)
    archive = tmp_path / 'roster.zip'
    _archive(archive, 'roster-studio', read_layout(json.dumps(design)))
    store = HudPackages(tmp_path / 'library')
    store.install(archive)
    reopened = read_layout(store.asset('roster-studio', 'studio.json'))['layers'][0]
    assert {name: reopened.get(name) for name in styles} == styles


def test_legacy_roster_gets_visible_highlight_when_opened():
    design = layout()
    design['layers'][0]['type'] = 'roster'
    roster = read_layout(json.dumps(design))['layers'][0]
    assert roster['rosterHighlight'] is True
    assert roster['rosterShowNames'] is True
    assert roster['rosterFrameWidth'] < roster['rosterActiveFrameWidth']
    assert roster['rosterShowHealth'] is False
    assert roster['rosterShowRejuvenator'] is True


def test_studio_supports_custom_portrait_indicators_and_resource_blocks(tmp_path):
    design = layout()
    base = design['layers'][0]
    expected = [
        dict(type='roster', rosterShowHealth=True, rosterShowUltimate=True, rosterShowRespawn=True,
             rosterShowInvisible=True, rosterShowRejuvenator=False, nameOverflow='wrap'),
        dict(type='player', playerShowRespawn=True, playerShowInvisible=True, playerShowRejuvenator=True),
        dict(type='abilities', abilitiesShowLevels=False), dict(type='items', itemsMode='passive'),
        *(dict(type=kind) for kind in ('active-items', 'stamina', 'ammo', 'insecure-souls', 'purchase', 'rift-timer', 'series')),
    ]
    design['layers'] = [dict(base, id=str(index), **fields) for index, fields in enumerate(expected)]
    archive = tmp_path / 'resources.zip'
    _archive(archive, 'studio-resources', read_layout(json.dumps(design)))
    store = HudPackages(tmp_path / 'library')
    package = store.install(archive)
    stored = read_layout(store.asset(package.id, 'studio.json'))['layers']
    for layer, fields in zip(stored, expected, strict=True):
        assert {key: layer[key] for key in fields} == fields


@pytest.mark.parametrize(('field', 'value'), [
    ('rosterFrameColor', '#11223344'),
    ('rosterFrameWidth', -1),
    ('rosterActiveFrameRadius', 65),
    ('rosterActiveFill', True),
    ('rosterHighlight', 1),
])
def test_editor_rejects_invalid_roster_card_styles(field, value):
    design = layout()
    design['layers'][0].update(type='roster', **{field: value})
    with pytest.raises(ValueError, match=field):
        read_layout(json.dumps(design))


def test_names_and_panorama_settings_survive_editor_package_roundtrip(tmp_path):
    design = layout()
    base = design['layers'][0]
    names = {'type': 'names', 'namesTeam': 'second', 'namesDirection': 'column'}
    panorama = {'type': 'panorama', 'panoramaPath': 'teams[0].players[1].kills',
                'panoramaPrefix': 'Убийства: ', 'panoramaSuffix': ' ед.'}
    design['layers'] = [dict(base, id='names', **names), dict(base, id='panorama', **panorama)]
    archive = tmp_path / 'telemetry.zip'
    _archive(archive, 'telemetry-studio', read_layout(json.dumps(design)))
    store = HudPackages(tmp_path / 'library')
    store.install(archive)
    for reopened, saved in zip(read_layout(store.asset('telemetry-studio', 'studio.json'))['layers'],
                               (names, panorama), strict=True):
        assert {name: reopened.get(name) for name in saved} == saved


@pytest.mark.parametrize('path', ['teams.0.players.0._accountId', 'selected.constructor.name',
                                 'teams[0]2.kills', 'teams[0][x]', 'teams..0.kills'])
def test_editor_rejects_invalid_panorama_paths(path):
    design = layout()
    design['layers'][0].update(type='panorama', panoramaPath=path)
    with pytest.raises(ValueError, match='путь Panorama'):
        read_layout(json.dumps(design))


def test_editor_packages_an_image_with_a_rounded_data_region_and_checks_the_input(tmp_path):
    design = layout()
    path = 'images/' + '1' * 32 + '.png'
    design['layers'][0].update(image=path, imageFit='contain', radius=20,
                               dataX=15, dataY=10, dataW=70, dataH=50)
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    frame = QImage(8, 5, QImage.Format.Format_ARGB32)
    frame.fill(0xff126460)
    assert frame.save(buffer, 'PNG')
    picture = bytes(buffer.data())
    raw = {'layout': design, 'images': {path: 'data:image/png;base64,' + b64encode(picture).decode()}}
    result, images = _decode_project(json.dumps(raw))
    assert result['layers'][0]['dataY'] == 10
    assert result['layers'][0]['radius'] == 20
    archive = tmp_path / 'image.zip'
    _archive(archive, 'image-studio', result, images)
    store = HudPackages(tmp_path / 'library')
    assert path in store.install(archive).files
    assert store.asset('image-studio', path) == picture

    raw['images'][path] = 'data:image/png;base64,VGhpcyBpcyBub3QgYSBwaWN0dXJl'
    with pytest.raises(ValueError, match='Загрузите PNG'):
        _decode_project(json.dumps(raw))
