"""Language changes keep the published roster and live desk inputs intact."""

from test_camera_workflow import snapshot
from test_pop_roster_desk import desk
from test_pov_desk_refresh import open_room
from test_vmix_control import app, fake_api


def test_switch_preserves_roster_camera_names_network_and_unsaved_input(desk):
    names = ['Без вебки', 'Настройки', *(f'Player {i}' for i in range(3, 13))]
    snapshot(desk, names)
    show_guests = open_room(desk)
    show_guests(('camera-one', names[0]), ('camera-two', names[1]))
    desk.table.setCurrentCell(1, 4)
    desk.no_camera.click()
    desk.theme.buttons.button(0).click()
    desk.address.setText('https://example.com/Матч')
    payload = desk.payload
    server = desk.server

    desk.language.selector.setCurrentIndex(desk.language.selector.findData('en'))

    assert desk.table.horizontalHeaderItem(1).text() == 'Player'
    assert desk.table.item(0, 1).text() == 'Без вебки'
    assert desk.table.item(0, 4).text() == 'Без вебки'
    assert desk.table.item(1, 4).text() == 'No camera · manual'
    aliases = desk.room_panel.alias_guest
    assert aliases.itemText(aliases.findData('camera-two')) == 'Настройки · camera-two'
    assert desk.address.text() == 'https://example.com/Матч'
    assert desk.room_window.windowTitle() == 'Camera sources'
    assert desk.theme.buttons.button(0).isChecked()
    assert desk.table.currentRow() == 1
    assert desk.payload is payload and desk.server is server
    assert desk.settings.value('language') == 'en'

    desk.language.set_language('ru')
    assert desk.table.item(1, 4).text() == 'Без вебки · вручную'
    assert desk.room_window.windowTitle() == 'Источники камер'
