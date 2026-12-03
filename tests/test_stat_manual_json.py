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


def test_ready_blocks_append_exact_nested_data_without_replacing_draft(app, tmp_path):
    from stat_manager.qt_manual_json import ready_blocks
    source = {'version': 1, 'sources': {'match': {'matchId': '42', 'teams': [{'side': 2, 'players': [{'name': 'Ada', 'kills': 5}]}]},
              'overlays': {'fight-recap': {'events': [{'souls': 500}]}}}, 'table': [{'name': 'Ada'}]}
    blocks = ready_blocks(source)
    assert blocks[('sources', 'match', 'teams', 0, 'players', 0)] == {'name': 'Ada', 'kills': 5}
    assert blocks[('sources', 'overlays', 'fight-recap', 'events')] == [{'souls': 500}]
    assert blocks[('table',)] == source['table']
    published = {}
    panel = ManualJsonPanel(JsonSettings(tmp_path/'settings.json'), lambda: source,
        published.__setitem__, lambda _: None, lambda: None, lambda x, **kw: x.format(**kw))
    try:
        panel.editor.setPlainText('{"myTitle":"Final"}')
        assert panel.insert_block('player', blocks[('sources','match','teams',0,'players',0)])
        assert json.loads(panel.editor.toPlainText()) == {'myTitle':'Final','player':{'name':'Ada','kills':5}}
        assert not panel.insert_block('myTitle', 'Overwrite')
        assert json.loads(panel.editor.toPlainText())['myTitle'] == 'Final'
        assert not published
        panel.publish_document()
        assert json.loads(published['custom'])['player']['kills'] == 5
        panel.editor.setPlainText('[1]')
        assert panel.insert_block('', source['table'])
        assert json.loads(panel.editor.toPlainText()) == [1, [{'name':'Ada'}]]
        panel.editor.setPlainText('{bad')
        assert not panel.insert_block('wrong', 42)
        assert panel.editor.toPlainText() == '{bad'
        source['local_history'] = {'matches': [{'id': 'old'}]}
        panel.load_data()
        assert 'local_history' not in json.loads(panel.editor.toPlainText())
    finally:
        panel.close()


def test_ready_block_picker_contains_every_overlay_and_expands_actual_source_fields(app):
    from stat_manager.qt_manual_json import ReadyBlocksDialog
    source = {'version': 1, 'sources': {'match': {'teams': [{'name': 'Amber', 'players': [{'name': 'Ada', 'kills': 5}]}]}}, 'table': []}
    picker = ReadyBlocksDialog(source, lambda text, **kw: text.format(**kw))
    try:
        root = picker.tree.topLevelItem(0)
        match = root.child(0)
        match.setExpanded(True)
        teams = match.child(0)
        teams.setExpanded(True)
        team = teams.child(0)
        team.setExpanded(True)
        players = team.child(1)
        players.setExpanded(True)
        player = players.child(0)
        picker.tree.setCurrentItem(player)
        assert picker.accept_button.isEnabled()
        assert picker.selected_block() == ('match_teams_1_players_1', {'name':'Ada', 'kills':5})
        picker.key.setText('star')
        assert picker.selected_block()[0] == 'star'
        overlay_group = picker.tree.topLevelItem(picker.tree.topLevelItemCount()-1)
        assert overlay_group.childCount() == len(OVERLAYS)
        # A missing SourceTV/overlay remains a marked template, not fake live stats.
        picker.tree.setCurrentItem(overlay_group.child(1))
        assert 'шаблон' in overlay_group.child(1).text(0)
        assert picker.selected_block()[1]['status'] == 'waiting'
    finally:
        picker.close()


def test_blank_draft_accepts_ready_blocks_in_order_and_reorders(app, tmp_path):
    panel = ManualJsonPanel(JsonSettings(tmp_path/'settings.json'), sample, lambda *_: None,
                            lambda _: None, lambda: None, lambda x, **kw: x.format(**kw))
    try:
        panel.editor.setPlainText('  \n')
        assert panel.insert_block('first', {'name':'Ada'})
        assert panel.insert_block('second', [2])
        assert list(json.loads(panel.editor.toPlainText())) == ['first', 'second']
        panel.field_order.setCurrentRow(1)
        panel.move_field(-1)
        assert list(json.loads(panel.editor.toPlainText())) == ['second', 'first']
    finally:
        panel.close()


def test_published_document_updates_same_http_url_without_invalid_json(app, tmp_path):
    from PySide6.QtTest import QTest
    from urllib.request import urlopen
    from urllib.error import HTTPError
    from stat_manager.network_export import start_export
    published = {}
    server = start_export('127.0.0.1/8', 'test-secret', sample, port=0, manual_response=published.get)
    panel = ManualJsonPanel(JsonSettings(tmp_path/'settings.json'), sample, published.__setitem__,
                            server.manual_url, lambda: None, lambda x, **kw: x.format(**kw))
    try:
        panel.editor.setPlainText('{}')
        panel.publish_document()
        url = panel.url.text()
        assert json.load(urlopen(url, timeout=2)) == {}
        assert panel.insert_block('title', 'Final')
        assert panel.url.text() == url
        assert json.load(urlopen(url, timeout=2)) == {'title':'Final'}
        panel.editor.setPlainText('{"title":"Final","score":3}')
        QTest.qWait(450)
        assert json.load(urlopen(url, timeout=2)) == {'title':'Final','score':3}
        panel.editor.setPlainText('{"title":')
        QTest.qWait(450)
        assert json.load(urlopen(url, timeout=2)) == {'title':'Final','score':3}
        assert 'JSON' in panel.status.text()
        panel.editor.setPlainText('{"title":"Final","score":4}')
        panel.preset_selector.setCurrentIndex(panel.preset_selector.findData('stats'))
        assert json.load(urlopen(url, timeout=2))['score'] == 4
        with pytest.raises(HTTPError) as error:
            urlopen(url.split('?')[0], timeout=2)
        assert error.value.code == 403
    finally:
        panel.close()
        server.close()


def test_live_ready_blocks_refresh_keep_other_manual_values_and_restore_links(app, tmp_path):
    from PySide6.QtTest import QTest
    payload = {'sources': {'match': {'kills': 2, 'souls': 1000}}}
    path = tmp_path/'settings.json'
    published = {}
    def source():
        return payload
    panel = ManualJsonPanel(JsonSettings(path), source, published.__setitem__, lambda _: None,
                            lambda: None, lambda x, **kw: x.format(**kw), live_source=source)
    try:
        assert panel.insert_block('kills', 2, source_path=('sources','match','kills'))
        assert panel.insert_block('souls', 1000, source_path=('sources','match','souls'))
        assert not published
        panel.publish_document()
        payload['sources']['match']['kills'] = 3
        panel.refresh_linked()
        assert json.loads(published['custom']) == {'kills':3,'souls':1000}
        # Manual edits detach only the changed linked field. The draft is
        # intentionally not rewritten while live data is arriving.
        panel.editor.setPlainText('{"kills":99,"souls":1000,"caption":"Final"}')
        QTest.qWait(450)
        payload['sources']['match'].update(kills=4,souls=1200)
        panel.refresh_linked()
        assert json.loads(published['custom']) == {'kills':99,'souls':1200,'caption':'Final'}
        panel.settings.sync()
    finally:
        panel.close()
    restored = {}
    second = ManualJsonPanel(JsonSettings(path), source, restored.__setitem__, lambda _: None,
                             lambda: None, lambda x, **kw: x.format(**kw), live_source=source)
    try:
        payload['sources']['match']['souls'] = 1400
        second.refresh_linked()
        assert json.loads(restored['custom']) == {'kills':99,'souls':1400,'caption':'Final'}
    finally:
        second.close()


def test_ready_picker_adds_many_in_selection_order_and_live_is_explicit(app):
    from stat_manager.qt_manual_json import ReadyBlocksDialog
    payload = {'sources': {'match': {'kills': 2, 'souls': 1000}},
               'local_history': {'matches': []}}
    queued = []
    def add(key, value, path):
        queued.append((key, value, path))
        return 'OK'
    dialog = ReadyBlocksDialog(payload, lambda x, **kw: x.format(**kw), add_block=add, live=True)
    try:
        match = dialog.tree.topLevelItem(0).child(0)
        match.setExpanded(True)
        dialog.tree.setCurrentItem(match.child(0))
        assert dialog.live_checkbox.isChecked() and dialog.live_checkbox.isEnabled()
        dialog.accept_button.click()
        dialog.tree.setCurrentItem(match.child(1))
        dialog.live_checkbox.setChecked(False)
        dialog.accept_button.click()
        history = dialog.tree.topLevelItem(1)
        dialog.tree.setCurrentItem(history)
        assert not dialog.live_checkbox.isEnabled() and not dialog.live_checkbox.isChecked()
        assert queued == [('match_kills', 2, ('sources','match','kills')), ('match_souls', 1000, None)]
        assert dialog.feedback.text() == 'OK'
    finally:
        dialog.close()


def test_missing_current_field_clears_but_temporarily_disconnected_source_retains(app, tmp_path):
    payload = {'sources': {'match': {'kills': 2}}}
    publication = {}
    panel = ManualJsonPanel(JsonSettings(tmp_path/'settings.json'), lambda: payload, publication.__setitem__,
                            lambda _: None, lambda: None, lambda x, **kw: x.format(**kw), live_source=lambda: payload)
    try:
        panel.insert_block('kills', 2, source_path=('sources','match','kills'))
        panel.publish_document()
        payload['sources'].clear()
        panel.refresh_linked()
        assert json.loads(publication['custom']) == {'kills': 2}
        assert 'недоступен' in panel.status.text()
        payload['sources']['match'] = {'matchId': 'new'}
        panel.refresh_linked()
        assert json.loads(publication['custom']) == {'kills': None}
    finally:
        panel.close()


def test_link_to_whole_block_detached_from_source_mutation_and_array_reorder(app, tmp_path):
    payload = {'sources': {'match': {'first': {'kills': 2}, 'second': {'kills': 3}}}}
    publication = {}
    panel = ManualJsonPanel(JsonSettings(tmp_path/'settings.json'), lambda: payload, publication.__setitem__,
                            lambda _: None, lambda: None, lambda x, **kw: x.format(**kw), live_source=lambda: payload)
    try:
        panel.editor.setPlainText('[]')
        panel.insert_block('', payload['sources']['match']['first'], source_path=('sources','match','first'))
        panel.insert_block('', payload['sources']['match']['second'], source_path=('sources','match','second'))
        panel.publish_document()
        payload['sources']['match']['first']['kills'] = 5
        payload['sources']['match']['second']['kills'] = 6
        panel.refresh_linked()
        assert json.loads(publication['custom']) == [{'kills': 5}, {'kills': 6}]
        payload['sources'].clear()
        panel.field_order.setCurrentRow(1)
        panel.move_field(-1)
        assert json.loads(publication['custom']) == [{'kills': 6}, {'kills': 5}]
    finally:
        panel.close()


def test_pre_match_overlay_template_links_to_later_source_same_url(app, tmp_path):
    from stat_manager.qt_manual_json import ReadyBlocksDialog
    from stat_manager.network_export import start_export
    from urllib.request import urlopen
    # HUD is connected before any match; its waiting packet has no players.
    payload = {'sources': {'overlays': {'stats': {'version': 1, 'status': 'waiting', 'teams': []}}}}
    publication = {}
    server = start_export('127.0.0.1/8', 'test-secret', lambda: payload, port=0,
                          manual_response=publication.get)
    panel = ManualJsonPanel(JsonSettings(tmp_path/'settings.json'), lambda: payload,
                            publication.__setitem__, server.manual_url, lambda: None,
                            lambda x, **kw: x.format(**kw), live_source=lambda: payload)
    picker = ReadyBlocksDialog(payload, lambda x, **kw: x.format(**kw), live=True)
    try:
        group = picker.tree.topLevelItem(picker.tree.topLevelItemCount() - 1)
        item = group.child(0)
        picker.tree.setCurrentItem(item)
        assert 'шаблон' in item.text(0)
        assert picker.live_checkbox.isEnabled() and picker.live_checkbox.isChecked()
        assert picker.selected_link() == ('overlays', 'stats')
        key, template = picker.selected_block()
        assert template['teams'][0]['players'][0]['kills'] is None
        picker.live_checkbox.setChecked(False)
        assert picker.selected_link() is None
        picker.live_checkbox.setChecked(True)
        panel.insert_block(key, template, source_path=picker.selected_link())
        assert panel.insert_block('kills', None, source_path=('templates','stats','teams',0,'players',0,'kills'))
        panel.publish_document()
        url = panel.url.text()
        assert json.load(urlopen(url, timeout=2))[key]['teams'][0]['players'][0]['kills'] is None
        panel.refresh_linked()
        assert 'Ожидаем данные HUD.' in panel.status.text()
        payload['sources']['overlays']['stats'] = {'status': 'live', 'teams': [{'players':[{'kills': 8}]}]}
        panel.refresh_linked()
        assert panel.url.text() == url
        actual = json.load(urlopen(url, timeout=2))
        assert actual[key]['teams'][0]['players'][0]['kills'] == actual['kills'] == 8
        payload['sources']['overlays']['stats'] = {'status': 'waiting', 'teams': []}
        panel.refresh_linked()
        reset = json.load(urlopen(url, timeout=2))
        assert reset[key]['teams'] == [] and reset['kills'] is None
    finally:
        picker.close()
        panel.close()
        server.close()
