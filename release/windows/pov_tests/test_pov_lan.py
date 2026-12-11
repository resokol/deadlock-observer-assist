"""The operator sees a plain URL and can read a HUD without a LAN token."""
import json
from PySide6.QtWidgets import QLineEdit
from observer_assist.pov_remote import PovRemote
from test_vmix_control import app, fake_api, wait_for
from test_pop_roster_desk import desk


def test_bare_lan_pov_url_is_polled_and_legacy_url_still_works(app, fake_api):
    names = {str(i): f'Player {i}' for i in range(1, 13)}
    data = dict(version=1, status='live', matchId='72',
                panorama_match_id='72', panorama_slots=names, panorama_observed_slot=3)
    fake_api.answer = lambda _: (200, {}, json.dumps(data).encode())
    url = f'http://127.0.0.1:{fake_api.server_port}/api/v1/pov/match'
    remote = PovRemote(by_position=True)
    try:
        assert remote.set_url(url)
        wait_for(lambda: remote.snapshot is not None)
        assert remote.snapshot.match_id == '72'
        assert remote.snapshot.names == tuple(names.values())
        assert fake_api.requests[0] == '/api/v1/pov/match'
        assert remote.set_url(url + '?token=old-key')
        wait_for(lambda: remote.snapshot is not None)
        assert '/api/v1/pov/match?token=old-key' in fake_api.requests
    finally:
        remote.stop()


def test_address_is_visible_even_after_focus_leaves_remote_field(desk, fake_api):
    desk.source.setCurrentIndex(desk.source.findData('remote'))
    url = f'http://127.0.0.1:{fake_api.server_port}/api/v1/pov/match'
    desk.address.setText(url)
    desk.address.clearFocus()
    assert desk.address.echoMode() == QLineEdit.EchoMode.Normal
    assert desk.address.displayText() == url
