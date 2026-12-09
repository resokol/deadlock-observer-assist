"""Regression coverage for VDO camera assignments across maps in RosterDesk."""

import json
from threading import Event
from urllib.parse import parse_qsl, urlsplit

import pytest

from test_camera_vdo_publish import guid
from test_pop_roster_desk import BrowserPreset, desk
from test_vmix_control import app, fake_api, wait_for


class CameraPreset(BrowserPreset):
    def __init__(self):
        super().__init__()
        self.pages = {}

    def answer(self, path):
        command = dict(parse_qsl(urlsplit(path).query))
        if command.get('Function') == 'BrowserNavigate':
            self.pages[command['Input']] = command['Value']
        return super().answer(path)

    def streams(self):
        return [dict(parse_qsl(urlsplit(self.pages.get(guid(i), '')).query)).get('view')
                for i in range(1, 13)]


def test_roster_desk_applies_a_lineup_from_an_older_hud(desk, fake_api):
    preset = BrowserPreset()
    names = tuple(f'Player {i}' for i in range(12, 0, -1))
    packet = dict(version=1, status='live', matchId='222', panorama_match_id='222',
                  panorama_slots=dict(zip(map(str, range(1, 13)), names)))

    def answer(path):
        if urlsplit(path).path == '/api/v1/pov/match':
            return 404, {}, b''
        if urlsplit(path).path == '/api/v1/stats':
            return 200, {}, json.dumps(packet).encode()
        return preset.answer(path)

    fake_api.answer = answer
    desk.source.setCurrentIndex(desk.source.findData('remote'))
    desk.address.setText(f'http://127.0.0.1:{fake_api.server_port}/api/v1/stats?token=test')
    desk.connect_button.click()
    wait_for(lambda: desk.apply.isEnabled())
    assert desk.names == names
    desk.apply.click()
    wait_for(lambda: desk.job is None)
    assert '24/24' in desk.result.text()
    assert tuple(preset.inputs[g]['title'] for g in preset.order[:12]) == names


@pytest.mark.parametrize('lineup_changes', (False, True))
def test_panorama_update_during_apply(desk, fake_api, lineup_changes):
    preset = CameraPreset()
    packet = dict(version=1, status='waiting', panorama_match_id=None)

    first_rename = Event()
    release_rename = Event()
    pause_rename = False

    def answer(path):
        if urlsplit(path).path == '/api/v1/pov/match':
            return 200, {}, json.dumps(packet).encode()
        response = preset.answer(path)
        command = dict(parse_qsl(urlsplit(path).query))
        if pause_rename and command.get('Function') == 'SetInputName' and not first_rename.is_set():
            first_rename.set()
            release_rename.wait(4)
        return response

    fake_api.answer = answer
    desk.source.setCurrentIndex(desk.source.findData('remote'))
    desk.address.setText(f'http://127.0.0.1:{fake_api.server_port}/api/v1/pov/match?token=test')
    desk.connect_button.click()
    desk.room_import.open_url = lambda _: True
    desk.room_panel.url.setText('https://vdo.ninja/?dir=fixture')
    desk.room_panel.connect_button.click()
    guests = [dict(streamID=stream, label=name, video='live')
              for stream, name in [('one', 'Alpha'), ('two', 'Bravo'), ('three', 'Charlie')]]

    def room(*rows):
        desk.room_import._accept(desk.room_import.generation, rows)

    def match(match_id, *players):
        names = (*players, *(f'Player {i}' for i in range(5, 13)))
        packet.update(status='live', panorama_match_id=match_id,
                      panorama_slots=dict(zip(map(str, range(1, 13)), names)))
        wait_for(lambda: desk.match_id == (match_id or '') and desk.names == names)

    def titles():
        return [preset.inputs[guid(i)]['title'] for i in range(1, 5)]

    def apply():
        assert desk.apply.isEnabled()
        desk.apply.click()
        wait_for(lambda: desk.job is None)

    room(*guests)
    desk.preview.click()
    wait_for(lambda: desk.job is None)
    assert preset.streams()[:3] == ['one', 'two', 'three']

    match('222', 'Bravo', 'Player 4', 'Alpha', 'Charlie')
    apply()
    assert titles() == ['Bravo', 'Player 4', 'Alpha', 'Charlie']
    assert preset.streams()[:4] == ['two', None, 'one', 'three']
    assert urlsplit(preset.pages[guid(2)]).path == '/pov/no-camera/transparent'
    previous_titles, previous_streams = titles(), preset.streams()

    lineup = ['Charlie', 'Alpha', 'Bravo', 'Player 4']
    expected = ['three', 'one', 'two', None]
    match(None, *lineup)
    assert desk.apply.isEnabled()
    room(*guests)
    pause_rename = True
    desk.apply.click()
    try:
        wait_for(first_rename.is_set)
        if lineup_changes:
            lineup.reverse()
            expected.reverse()
        match('333', *lineup)
    finally:
        release_rename.set()
    wait_for(lambda: desk.job is None)
    if lineup_changes:
        assert titles() == previous_titles, desk.result.text()
        assert preset.streams() == previous_streams
        assert not desk.sync.has_recovery(('127.0.0.1', fake_api.server_port), preset.preset)
        pause_rename = False
        apply()

    assert titles() == lineup, desk.result.text()
    assert [preset.inputs[guid(i)]['title'] for i in range(13, 17)] == [
        f'{name} - Virtual' for name in lineup
    ]
    assert preset.streams()[:4] == expected, desk.result.text()
    missing_slot = lineup.index('Player 4') + 1
    assert desk.table.item(missing_slot - 1, 1).text() == 'Player 4'
    assert urlsplit(preset.pages[guid(missing_slot)]).path == '/pov/no-camera/transparent'
    assert len(preset.order) == 25
    assert not any(row['Function'] == 'ActiveInput' for row in preset.writes)


def test_new_panorama_map_waits_for_apply_and_keeps_the_standard_guid_pairs(desk, fake_api):
    assert desk.prepare_step.isChecked()
    desk.match_step.click()
    assert desk.match_step.isChecked()
    preset = CameraPreset()
    initial = tuple(f'Player {slot}' for slot in range(1, 13))
    next_map = initial[6:] + initial[:6]
    packet = dict(version=1, status='live', panorama_match_id='222',
                  panorama_slots=dict(zip(map(str, range(1, 13)), initial)))

    def answer(path):
        if urlsplit(path).path == '/api/v1/pov/match':
            return 200, {}, json.dumps(packet).encode()
        return preset.answer(path)

    fake_api.answer = answer
    desk.source.setCurrentIndex(desk.source.findData('remote'))
    desk.address.setText(f'http://127.0.0.1:{fake_api.server_port}/api/v1/pov/match?token=test')
    desk.connect_button.click()
    wait_for(lambda: desk.names == initial)
    desk.show()
    desk.apply.click()
    wait_for(lambda: desk.job is None)
    assert '24/24' in desk.result.text()
    assert desk.result.geometry().bottom() < desk.table.geometry().top()
    assert desk.roster_action.isHidden()
    before, program = preset.writes.copy(), preset.active.copy()
    assert tuple(preset.inputs[guid(slot)]['title'] for slot in range(1, 13)) == initial

    packet.update(panorama_match_id='333', panorama_slots=dict(zip(map(str, range(1, 13)), next_map)))
    wait_for(lambda: desk.match_id == '333' and desk.names == next_map)
    assert preset.writes == before
    assert desk.job is None and desk.apply.isEnabled()
    assert desk.roster_action.isVisible() and 'Состав изменился' in desk.roster_action.text()
    assert desk.roster_action.geometry().bottom() < desk.table.geometry().top()

    desk.refresh.click()
    wait_for(lambda: desk.match_id == '333' and desk.names == next_map)
    assert preset.writes == before and desk.apply.isEnabled()
    desk.apply.click()
    wait_for(lambda: desk.job is None)
    assert '24/24' in desk.result.text() and desk.roster_action.isHidden()
    assert tuple(preset.order) == tuple(guid(i) for i in range(1, 26))
    assert preset.active == program
    for slot, name in enumerate(next_map, 1):
        original, virtual = preset.inputs[guid(slot)], preset.inputs[guid(slot + 12)]
        assert (original['title'], virtual['title'], virtual['originalKey']) == (
            name, name + ' - Virtual', guid(slot))
    assert all(w['Function'] == 'SetInputName' for w in preset.writes[len(before):])

    desk.picker.mode.setCurrentIndex(desk.picker.mode.findData(True))
    wait_for(lambda: len(desk.picker.rows) == 12)
    desk.picker.rows[0][0].setCurrentIndex(0)
    assert not desk.apply.isEnabled()
    assert 'Укажите оригинал и виртуальный вход' in desk.roster_action.text()
    desk.address.setText(desk.address.text() + '-edited')
    assert not desk.apply.isEnabled()
    assert 'Нажмите «Подключиться»' in desk.roster_action.text()
