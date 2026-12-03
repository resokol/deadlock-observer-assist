import csv
import io
import json

import pytest
from PySide6.QtWidgets import QApplication

from observer_assist.hud_export import OVERLAYS
from stat_manager.qt_settings import JsonSettings
from stat_manager.qt_manual_json import (
    ManualJsonPanel, OverlayTablesPanel, overlay_data, overlay_csv, empty_template, encoded_json,
    write_overlay_files,
)


@pytest.fixture(scope='module')
def app():
    return QApplication.instance() or QApplication([])


def sample():
    return {'sources': {'match': {'teams': []}, 'overlays': {
        name: {'matchId': '42', 'note': name, 'teams': []} for name in OVERLAYS
    }}}


def test_overlay_selection_prefers_exact_data_and_never_invents_missing_overlays():
    legacy = {'sources': {'match': {'matchId': '1'}, 'hud': {'heroes': {'historyStatus': 'ready'}}}}
    assert overlay_data(legacy) == {'stats': {'matchId': '1'}, 'hero-stats': {'historyStatus': 'ready'}}
    direct = overlay_data(sample())
    assert list(direct) == list(OVERLAYS)
    assert direct['stats']['matchId'] == '42'
    assert overlay_data({'sources': {'overlays': None}}) == {}


def test_formats_and_validation_accept_any_json_value():
    assert encoded_json('{"игрок":"Шу","data":[null,1]}', compact=True) == '{"игрок":"Шу","data":[null,1]}'.encode()
    assert b'\n' in encoded_json('{"x":1}', compact=False)
    for text in ('null', '"nickname"', '123', 'true', '[1,2]'):
        assert json.loads(encoded_json(text)) == json.loads(text)
    for text in ('', '{bad', 'NaN', '1e999', '{"x":1,"x":2}'):
        with pytest.raises(ValueError):
            encoded_json(text)
    templates = empty_template('all')
    assert list(templates) == list(OVERLAYS)
    assert len(templates['stats']['teams'][0]['players']) == 6
    assert templates['stats']['teams'][0]['players'][0]['kills'] is None
    assert templates['player-card']['player']['kda'] == [None, None, None]


def test_manual_publish_is_validated_persistent_and_independent_per_overlay(app, tmp_path):
    path = tmp_path / 'settings.json'
    settings = JsonSettings(path)
    published = {}
    urls = {}
    window = ManualJsonPanel(settings, sample, published.__setitem__, urls.get, lambda: None, lambda x, **kw: x.format(**kw))
    try:
        window.editor.setPlainText('{"a": [1,2]}')
        window.format_selector.setCurrentIndex(window.format_selector.findData('compact'))
        window.publish_document()
        assert published == {'custom': b'{"a":[1,2]}'}
        window.editor.setPlainText('{invalid')
        window.publish_document()
        assert published['custom'] == b'{"a":[1,2]}'
        window.preset_selector.setCurrentIndex(window.preset_selector.findData('player-card'))
        window.load_data()
        assert json.loads(window.editor.toPlainText())['note'] == 'player-card'
        window.publish_document()
        assert json.loads(published['player-card'])['note'] == 'player-card'
        window.preset_selector.setCurrentIndex(window.preset_selector.findData('custom'))
        assert window.editor.toPlainText() == '{invalid'
        urls['custom'] = 'http://127.0.0.1/manual-json/custom?token=test'
        window.refresh_network()
        assert window.url.text() == urls['custom']
        settings.sync()
    finally:
        window.deleteLater()
    restored = {}
    second = ManualJsonPanel(JsonSettings(path), sample, restored.__setitem__, urls.get, lambda: None, lambda x, **kw: x.format(**kw))
    try:
        assert second.editor.toPlainText() == '{invalid'
        assert restored == published
        assert second.format_selector.currentData() == 'compact'
    finally:
        second.deleteLater()


def test_csv_export_uses_gold_schema_for_all_overlay_data(tmp_path):
    source = sample()
    content = overlay_csv(source, 'all')
    rows = list(csv.DictReader(io.StringIO(content.decode('utf-8-sig'))))
    found = {row['overlay']: json.loads(row['payload_json']) for row in rows if row['record_type'] == 'overlay'}
    assert found == overlay_data(source)
    single = list(csv.DictReader(io.StringIO(overlay_csv(source, 'stats').decode('utf-8-sig'))))
    assert {row['overlay'] for row in single} == {'stats'}
    directory = write_overlay_files(tmp_path, source)
    assert {f.stem for f in directory.glob('*.csv')} == set(OVERLAYS)
    assert write_overlay_files(tmp_path, source) != directory
    with pytest.raises(ValueError):
        overlay_csv({'sources': {}}, 'stats')


def test_overlay_tables_panel_export_current_snapshot(app, tmp_path):
    window = OverlayTablesPanel(sample, lambda x, **kw: x.format(**kw))
    try:
        window.refresh()
        assert window.export_button.isEnabled()
        assert window.table.model().rowCount() == 7
        path = tmp_path / 'selected.csv'
        window.selector.setCurrentIndex(window.selector.findData('overview'))
        assert window.export_file(path)
        rows = list(csv.DictReader(io.StringIO(path.read_text(encoding='utf-8-sig'))))
        assert {row['overlay'] for row in rows} == {'overview'}
    finally:
        window.deleteLater()
