"""Fixture coverage for the standalone POV desk camera source and refresh paths."""

from urllib.parse import parse_qsl, urlsplit
from xml.etree import ElementTree as ET

import pytest

from test_camera_vdo_publish import guid
from test_camera_workflow import snapshot
from test_pop_roster_desk import desk
from test_pov_camera_match_transition import CameraPreset
from test_vmix_control import app, fake_api, wait_for


class CatalogPreset(CameraPreset):
    def xml(self):
        root = ET.fromstring(super().xml())
        ET.SubElement(root.find('outputs'), 'output', type='Output', number='1', source='Program')
        for entry in root.findall('./inputs/input'):
            if entry.get('key') in self.pages:
                entry.set('currentUrl', self.pages[entry.get('key')])
        return ET.tostring(root)


def open_room(desk):
    desk.room_import.open_url = lambda _: True
    desk.room_panel.url.setText('https://vdo.ninja/?dir=fixture')
    desk.room_panel.connect_button.click()

    def update(*guests):
        desk.room_import._accept(desk.room_import.generation, [
            dict(streamID=stream, label=nick, video='live') for stream, nick in guests
        ])

    return update


def test_refresh_changes_only_confirmed_missing_camera_off_air(desk, fake_api):
    preset = CatalogPreset()
    fake_api.answer = preset.answer
    names = [f'Player {i}' for i in range(1, 13)]
    snapshot(desk, names)
    update = open_room(desk)
    update(('existing', names[0]))
    desk.table.setCurrentCell(2, 4)
    desk.no_camera.click()
    desk.apply.click()
    wait_for(lambda: desk.job is None)
    assert 'Камеры и заглушки: 12/12' in desk.result.text(), desk.result.text()

    preset.active[2] = guid(16)  # The virtual copy of another missing camera is in use.
    order, program, prior_pages = tuple(preset.order), preset.active.copy(), preset.pages.copy()
    display_names = {key: item['title'] for key, item in preset.inputs.items()}
    preset.writes.clear()
    update(('changed-working-link', names[0]), ('new', names[1]), ('manual', names[2]), ('on-air', names[3]))
    assert desk.preview.isEnabled()
    desk.preview.click()
    wait_for(lambda: desk.job is None)

    assert 'Новых камер: 1' in desk.result.text()
    assert [row['Input'] for row in preset.navigations] == [guid(2)]
    assert dict(parse_qsl(urlsplit(preset.pages[guid(2)]).query))['view'] == 'new'
    assert all(row['Input'] == guid(2) for row in preset.writes)
    assert tuple(preset.order) == order and preset.active == program
    assert {key: item['title'] for key, item in preset.inputs.items()} == display_names
    assert {key: value for key, value in preset.pages.items() if key != guid(2)} == {
        key: value for key, value in prior_pages.items() if key != guid(2)}
    assert desk.payload['hud_slots']['2'] == names[1]
    assert desk.payload['hud_slots']['3'] == desk.payload['hud_slots']['4'] == '—'


@pytest.mark.parametrize('changed', ('page', 'order', 'preset'))
def test_refresh_does_not_write_after_unconfirmed_vmix_changes(desk, fake_api, changed):
    preset = CatalogPreset()
    fake_api.answer = preset.answer
    names = [f'Player {i}' for i in range(1, 13)]
    snapshot(desk, names)
    update = open_room(desk)
    update(('existing', names[0]))
    desk.apply.click()
    wait_for(lambda: desk.job is None)
    prior = len(preset.writes)
    if changed == 'page':
        preset.pages[guid(2)] = 'https://outside.example/upstream'
    elif changed == 'order':
        preset.order[1], preset.order[2] = preset.order[2], preset.order[1]
    else:
        preset.preset = 'A different preset'
    update(('existing', names[0]), ('new', names[1]))
    assert desk.preview.isEnabled()
    desk.preview.click()
    wait_for(lambda: desk.job is None)
    assert len(preset.writes) == prior
    assert desk.payload['hud_slots']['2'] == '—'


@pytest.mark.parametrize('manual', (False, True))
def test_capture_can_assign_existing_vmix_original_and_copy(desk, fake_api, manual, monkeypatch):
    preset = CatalogPreset()
    fake_api.answer = preset.answer
    names = [f'Player {i}' for i in range(1, 13)]
    capture, virtual = guid(26 if manual else 1), guid(27 if manual else 13)
    if manual:
        preset.order.extend((capture, virtual))
        preset.pos.update({capture: {}, virtual: {}})
    preset.inputs[capture] = dict(key=capture, type='Capture', title='DeckLink camera', virtual='False')
    preset.inputs[virtual] = dict(key=virtual, type='Capture', title='DeckLink copy', virtual='True', originalKey=capture)
    snapshot(desk, names)
    if manual:
        desk.picker.mode.setCurrentIndex(desk.picker.mode.findData(True))
    original_send = desk.picker.http.send
    pending = []
    monkeypatch.setattr(desk.picker.http, 'send', lambda *args: pending.append(args))
    desk.camera_source.setCurrentIndex(desk.camera_source.findData('capture'))
    assert len(pending) == 1 and desk.picker.state is None
    assert not desk.apply.isEnabled()
    assert 'Обновите список входов vMix в «Источники камер»' in desk.roster_action.text()
    assert set(desk.payload['hud_slots'].values()) == {'—'}
    original_send(*pending.pop())
    wait_for(lambda: desk.picker.state is not None)
    choice = desk.capture_sources.rows[0]
    assert choice.findData(capture) >= 0
    assert choice.findData(virtual) == -1
    assert choice.findData(guid(25)) == -1
    choice.setCurrentIndex(choice.findData(capture))
    if manual:
        assert tuple(combo.currentData() for combo in desk.picker.rows[0]) == (capture, virtual)
    original_order, program = tuple(preset.order), preset.active.copy()
    # A manual bank refresh starts after Apply. Preserve the verified state
    # while the asynchronous catalogue request is still in flight.
    desk.apply.click()
    wait_for(lambda: desk.job is None)
    assert '24/24' in desk.result.text(), desk.result.text()
    assert preset.inputs[capture]['title'] == names[0]
    assert preset.inputs[virtual]['title'] == names[0] + ' - Virtual'
    assert all(row['Input'] not in (capture, virtual) for row in preset.navigations)
    assert preset.active == program and tuple(preset.order) == original_order
    assert desk.payload['hud_slots']['1'] == names[0] and desk.payload['hud_slots']['2'] == '—'
    if manual:
        assert len(pending) == 1 and desk.picker.state is None
        original_send(*pending[0])
        wait_for(lambda: desk.picker.state is not None)
        assert desk.payload['hud_slots']['1'] == names[0]
    assert desk.capture_sources.assignments()[names[0]] == capture

    desk.host.setText('127.0.0.2')
    assert desk.picker.state is None
    assert set(desk.payload['hud_slots'].values()) == {'—'}


def test_pov_uses_icon_themes_and_saves_preference(desk):
    light, dark = (desk.theme.buttons.button(i) for i in (0, 1))
    assert light.accessibleName() == 'Светлая тема' and dark.accessibleName() == 'Тёмная тема'
    assert not light.text() and not dark.text()
    assert not light.icon().isNull() and not dark.icon().isNull()
    light.click()
    assert light.isChecked() and '#f8fafb' in desk.styleSheet()
    assert desk.settings.value('popDeskTheme') == 'light'
    dark.click()
    assert dark.isChecked() and '#161e26' in desk.styleSheet()


def test_tournament_nickname_search_only_offers_catalogue_matches_and_preserves_choices(desk, app, monkeypatch, tmp_path):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QDialog

    import json

    from observer_assist.pov_nickname_picker import TournamentNicknamePicker
    from observer_assist.pop_tournament import TournamentPlayer
    from test_pop_roster_desk import set_tournament_file

    path = tmp_path / 'nicknames.txt'
    path.write_text('Alpha\nAlbatross\nBravo', encoding='utf-8')
    names = ['Steam nick', *(f'Player {i}' for i in range(2, 13))]
    snapshot(desk, names)
    set_tournament_file(desk, path)
    key = desk.tournament._alias_key(str(path))
    desk.settings.setValue(key, json.dumps({'steam nick': TournamentPlayer('', 'Bravo').key}))

    def select(dialog):
        dialog.show()
        first, second, *_ = dialog.findChildren(TournamentNicknamePicker)
        assert first.currentText() == 'Bravo'
        assert second.currentText() == 'Авто по игровому нику'
        editor = first.lineEdit()
        assert editor.isReadOnly()
        QTest.mouseDClick(editor, Qt.MouseButton.LeftButton)
        assert not editor.isReadOnly()
        QTest.keyClicks(editor, 'aL')
        complete = first.completer()
        popup = complete.popup()
        wait_for(popup.isVisible)
        assert complete.completionCount() == 2
        candidates = [popup.model().index(i, 0).data() for i in range(2)]
        assert candidates == ['Albatross', 'Alpha']
        assert first.currentText() == 'aL'  # Typing has not selected a catalogue row.
        assert first.currentData() == TournamentPlayer('', 'Bravo').key
        row = popup.model().index(1, 0)
        QTest.mouseClick(popup.viewport(), Qt.MouseButton.LeftButton, pos=popup.visualRect(row).center())
        assert first.currentText() == 'Alpha' and first.currentData() == TournamentPlayer('', 'Alpha').key
        second.lineEdit().setFocus()
        QTest.keyClicks(second.lineEdit(), 'br')
        assert second.currentText() == 'br' and second.currentData() == ''
        dialog.hide()
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(QDialog, 'exec', select)
    desk.tournament.edit.click()
    assert desk.tournament.aliases(str(path)) == {'steam nick': TournamentPlayer('', 'Alpha').key}

    def cancel(dialog):
        first = dialog.findChildren(TournamentNicknamePicker)[0]
        assert first.currentText() == 'Alpha'
        first.setCurrentText('Bravo')
        return QDialog.DialogCode.Rejected

    monkeypatch.setattr(QDialog, 'exec', cancel)
    desk.tournament.edit.click()
    assert desk.tournament.aliases(str(path)) == {'steam nick': TournamentPlayer('', 'Alpha').key}
